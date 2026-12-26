"""Showing or hiding a group from the Groups menu keeps selected the traces
the field still draws, and no others.

An arrow key moves the selection, or the whole section when nothing is
selected. A trace on screen that lost its selection stayed behind, and one
that kept it out of sight moved unseen. Show all draws every trace, so there
a group's toggle deselects nothing. The section kept for paging back follows
the same rule as the one shown.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Ztrace
from tests.test_focus_entry_hidden_trace import (
    _click,
    _key,
    _min_xs,
    _show_all_setup,
)

pytestmark = pytest.mark.gui

NAMES = ("prior", "target", "other")  # target is hidden on its own
GROUP = "toggled"


@pytest.fixture
def window(main_window, local_series_settings):
    """The three traces on the first two sections, the second one shown."""
    window = main_window
    series = local_series_settings(window)
    first, second = sorted(series.sections)[:2]
    window.changeSection(first)
    _show_all_setup(window, series)
    window.changeSection(second)
    _show_all_setup(window, series)
    assert (window.field.section.n, window.field.b_section.n) == (second, first)
    return window


def _group(window, *names):
    """Put the objects in the group, shown, and return its menu action."""
    series = window.series
    for name in names:
        series.object_groups.add(group=GROUP, obj=name)
    series.groups_visibility[GROUP] = True
    window.createMenuBar()
    return getattr(window, f"{GROUP}_viz_act")


def _select(section, *names):
    section.selected_traces = [section.contours[n][0] for n in names]


def _selected(section):
    return sorted(t.name for t in section.selected_traces)


def _drawn_and_selected(window):
    """The selection on the section shown, which must be what is drawn."""
    field = window.field
    assert field.drawnTraces(field.section.selected_traces) == field.section.selected_traces
    return _selected(field.section)


def _moved(before, after):
    return {n for n in NAMES if after[n] != before[n]}


@pytest.mark.parametrize("grouped", ["other", "prior", "target"])
def test_under_show_all_an_arrow_key_moves_the_whole_selection(window, grouped):
    """Hiding, then showing, a group: the selected object's or another's."""
    field, series = window.field, window.series
    action = _group(window, grouped)
    n = field.section.n
    _key(window, Qt.Key_A)
    assert field.show_all_traces
    _click(window, 2)
    _click(window, 5)
    before = _min_xs(field.section, NAMES)

    for shown in (False, True):
        action.trigger()
        assert series.groups_visibility[GROUP] is shown
        assert _drawn_and_selected(window) == ["prior", "target"]
        start = _min_xs(field.section, NAMES)
        _key(window, Qt.Key_Right)
        assert _moved(start, _min_xs(field.section, NAMES)) == {"prior", "target"}

    moved = _min_xs(field.section, NAMES)
    assert _moved(before, moved) == {"prior", "target"}
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    assert _min_xs(window.series.loadSection(n), NAMES) == moved


def test_the_hidden_group_is_deselected_on_both_sections_when_show_all_ends(window):
    field = window.field
    action = _group(window, "other")
    here, there = field.section.n, field.b_section.n
    _key(window, Qt.Key_A)
    for section in (field.section, field.b_section):
        _select(section, *NAMES)

    action.trigger()

    assert _selected(field.section) == _selected(field.b_section) == sorted(NAMES)
    window.changeSection(there)
    assert _drawn_and_selected(window) == sorted(NAMES)
    window.changeSection(here)
    _key(window, Qt.Key_A)
    assert not field.show_all_traces
    assert _drawn_and_selected(window) == ["prior"]
    window.changeSection(there)
    assert _drawn_and_selected(window) == ["prior"]


def test_without_show_all_only_drawn_traces_stay_selected_on_both_sections(window):
    """Select all takes the trace hidden on its own too."""
    field = window.field
    action = _group(window, "other")
    there = field.b_section.n
    for section in (field.section, field.b_section):
        _select(section, *NAMES)

    action.trigger()

    assert _drawn_and_selected(window) == ["prior"]
    window.changeSection(there)
    assert _drawn_and_selected(window) == ["prior"]
    # shown again, it is not selected again
    action.trigger()
    assert _drawn_and_selected(window) == ["prior"]


@pytest.mark.parametrize("show_all", [False, True], ids=["normal", "show all"])
def test_in_the_roi_box_only_drawn_traces_stay_selected(window, show_all):
    """`other` is outside the box on both sections."""
    field = window.field
    action = _group(window, "prior")
    there = field.b_section.n
    if show_all:
        _key(window, Qt.Key_A)
    field.roi_box_center = field.section.tform.map(4, 3.5)
    field.roi_box_size, field.roi_box_on = (6, 4), True
    for section in (field.section, field.b_section):
        _select(section, *NAMES)
    field.generateView()
    assert _selected(field.section) == ["prior", "target"]
    drawn = ["prior", "target"] if show_all else []

    action.trigger()

    assert _drawn_and_selected(window) == drawn
    window.changeSection(there)
    assert _drawn_and_selected(window) == drawn


def test_flags_and_z_trace_points_stay_selected(window):
    field, series = window.field, window.series
    section = field.section
    action = _group(window, "other")
    ztrace = Ztrace("grouped_z", (0, 255, 0), [(3, 6, section.n), (4, 6, section.n)])
    series.ztraces["grouped_z"] = ztrace
    flag = Flag("flag", 4, 6, section.n, (255, 0, 0))
    section.addFlag(flag)
    section.selected_ztraces, section.selected_flags = [(ztrace, 0)], [flag]

    for _ in range(2):
        action.trigger()
        assert section.selected_ztraces == [(ztrace, 0)]
        assert section.selected_flags == [flag]


@pytest.mark.parametrize("show_all", [False, True], ids=["normal", "show all"])
def test_in_focus_mode_only_drawn_traces_stay_selected(window, show_all):
    """The focused object's own group is hidden, then shown."""
    field = window.field
    action = _group(window, "prior")
    there = field.b_section.n
    _click(window, 2)
    _key(window, Qt.Key_X)
    if show_all:
        _key(window, Qt.Key_A)
    assert field.focus_mode == "prior"

    action.trigger()
    assert _drawn_and_selected(window) == (["prior"] if show_all else [])
    action.trigger()
    selected = _drawn_and_selected(window)

    if show_all:
        assert selected == ["prior"]
        before, tform = _min_xs(field.section, NAMES), field.section.tform.getList()
        _key(window, Qt.Key_Right)
        assert _moved(before, _min_xs(field.section, NAMES)) == {"prior"}
        assert field.section.tform.getList() == tform
    window.changeSection(there)
    assert _drawn_and_selected(window) == ["prior"]


def test_in_focus_mode_a_cleared_selection_stays_cleared(window):
    """Another object's group is hidden, then shown. The arrow key still
    moves the section, not the focused object."""
    field, series = window.field, window.series
    action = _group(window, "other")
    n = field.section.n
    _click(window, 2)
    _key(window, Qt.Key_X)
    QTest.keyClick(field, Qt.Key_D, Qt.ControlModifier)
    QApplication.processEvents()
    assert field.focus_mode == "prior" and _selected(field.section) == []
    before, tform = _min_xs(field.section, NAMES), field.section.tform.getList()

    for shown in (False, True):
        action.trigger()
        assert series.groups_visibility[GROUP] is shown
        assert _selected(field.section) == []
    _key(window, Qt.Key_Right)

    moved = field.section.tform.getList()
    assert moved != tform and _min_xs(field.section, NAMES) == before
    window.undo_act.trigger()
    assert field.section.tform.getList() == tform
    assert _min_xs(field.section, NAMES) == before
    _key(window, Qt.Key_Right)
    assert field.section.tform.getList() == moved
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    section = window.series.loadSection(n)
    assert section.tform.getList() == moved
    assert _min_xs(section, NAMES) == before


def test_in_focus_mode_another_group_leaves_the_selection_alone(window):
    """Here one of the focused object's two traces."""
    field = window.field
    action = _group(window, "other")
    second = field.section.contours["prior"][0].copy()
    second.points = [(x, y + 3) for x, y in second.points]
    field.section.addTrace(second, log_event=False)
    _click(window, 2)
    _key(window, Qt.Key_X)
    assert len(field.section.selected_traces) == 2
    field.section.selected_traces = [second]

    action.trigger()

    assert field.section.selected_traces == [second]
