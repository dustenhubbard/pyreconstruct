"""Focus mode selects the focused object on a section the field kept loaded.

The field keeps the section it last left as its B section. Paging back to it,
or flickering to it, swaps it in instead of reading it again, and the swap
used to bring back whatever was selected there before: another object, or a
z-trace or flag. The next Right Arrow could move a trace outside the view
or a point or flag hidden by focus mode, and Save kept the move. Focus
mode now selects the focused object's traces on that section and nothing
else, as it already did on a section read from disk.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series, with the real Page Up, Page Down, / (flicker), X and
Right Arrow keys, then Save and reopen.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Trace, Ztrace
from PyReconstruct.modules.gui.main import field_widget_4_data

pytestmark = pytest.mark.gui

FOCUS = "cached_focus"
OTHER = "cached_other"
FOCUS_SQUARE = [(100, 300), (200, 300), (200, 200), (100, 200)]
OTHER_SQUARE = [(400, 300), (500, 300), (500, 200), (400, 200)]


def _add(section, name, points):
    trace = Trace(name, (0, 255, 0), True)
    trace.points = list(points)
    section.addTrace(trace, log_event=False)


def _points(section, name):
    return [[tuple(p) for p in t.points] for t in section.tracesAsList() if t.name == name]


def _flat(traces):
    return [c for points in traces for p in points for c in p]


def _key(window, key):
    """A key press on the widget with the keyboard focus, as a user's."""
    target = QApplication.focusWidget()
    assert target is window.field
    QTest.keyClick(target, key)
    QApplication.processEvents()


def _leave_and_focus(window, cached_selection):
    """Select on this section, Page Up, focus the object there with X.

    cached_selection is what stays selected on the section left: "other"
    (another object, a z-trace point and a flag) or "none".
    """
    field = window.field
    series = window.series
    cached = field.section.n
    _add(field.section, FOCUS, FOCUS_SQUARE)
    _add(field.section, OTHER, OTHER_SQUARE)
    for name in (FOCUS, OTHER):
        series.setAttr(name, "locked", False)
    flag = Flag("cached", 7.0, 8.0, cached, (255, 255, 0))
    field.section.addFlag(flag, log_event=False)
    ztrace = series.ztraces["cached"] = Ztrace("cached", (255, 0, 0), [(5.0, 6.0, cached)])
    field.section.deselectAllTraces()
    if cached_selection == "other":
        field.section.selected_traces = [
            t for t in field.section.tracesAsList() if t.name == OTHER
        ]
        field.section.selected_ztraces = [(ztrace, 0)]
        field.section.selected_flags = [flag]
    field.saveState()                       # as drawing them would

    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()
    _key(window, Qt.Key_PageUp)
    shown = field.section.n
    assert shown != cached and field.b_section.n == cached

    _add(field.section, FOCUS, FOCUS_SQUARE)
    field.section.selected_traces = [
        t for t in field.section.tracesAsList() if t.name == FOCUS
    ]
    field.saveState()
    window.checkActions()
    _key(window, Qt.Key_X)
    assert field.focus_mode == FOCUS and field.b_section.n == cached
    return cached, shown, flag, ztrace


@pytest.mark.parametrize("cached_selection", ["other", "none"])
@pytest.mark.parametrize("key", [Qt.Key_PageDown, Qt.Key_Slash], ids=["page-down", "flicker"])
def test_back_to_the_cached_section_selects_the_focused_object(
    main_window, local_series_settings, key, cached_selection
):
    window = main_window
    local_series_settings(window).setOption("show_ztraces", True)
    field = window.field
    cached, shown, flag, ztrace = _leave_and_focus(window, cached_selection)

    _key(window, key)

    assert field.section.n == window.series.current_section == cached
    assert field.b_section.n == shown
    focused = [t for t in field.section.tracesAsList() if t.name == FOCUS]
    assert field.section.selected_traces == focused != []
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []
    focus_before = _points(field.section, FOCUS)
    other_before = _points(field.section, OTHER)

    _key(window, Qt.Key_Right)

    focus_moved = _points(field.section, FOCUS)
    assert focus_moved != focus_before
    assert _points(field.section, OTHER) == other_before
    assert ztrace.points == [(5.0, 6.0, cached)]
    assert (flag.x, flag.y) == (7.0, 8.0)

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _points(field.section, FOCUS) == focus_before
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _points(field.section, FOCUS) == focus_moved

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    reopened = window.series
    saved = reopened.loadSection(cached)
    assert _flat(_points(saved, FOCUS)) == pytest.approx(_flat(focus_moved))
    assert _points(saved, OTHER) == other_before
    (saved_flag,) = [f for f in saved.flags if f.name == "cached"]
    assert (saved_flag.x, saved_flag.y) == (7.0, 8.0)
    assert [tuple(p) for p in reopened.ztraces["cached"].points] == [(5.0, 6.0, cached)]


def test_out_of_focus_mode_the_cached_section_keeps_its_selection(main_window):
    """Without focus mode, paging back keeps the cached section's selection,
    as before: only focus mode chooses the selection for the user."""
    window = main_window
    field = window.field
    cached = field.section.n
    _add(field.section, OTHER, OTHER_SQUARE)
    other = [t for t in field.section.tracesAsList() if t.name == OTHER]
    field.section.selected_traces = list(other)
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()

    _key(window, Qt.Key_PageUp)
    assert field.section.selected_traces == []     # a section read from disk
    _key(window, Qt.Key_PageDown)

    assert field.section.n == cached and not field.focus_mode
    assert field.section.selected_traces == other


@pytest.mark.parametrize("hidden_by", ["toggle", "group_name", "loaded_traces"])
def test_paging_back_does_not_select_the_focused_object_in_a_hidden_group(
    main_window, hidden_by, monkeypatch
):
    """Hiding a group while in focus mode must keep its traces out of a nudge."""
    window = main_window
    field = window.field
    series = window.series
    cached = field.section.n
    _add(field.section, FOCUS, FOCUS_SQUARE)
    series.setAttr(FOCUS, "locked", False)
    group = "focus_group"
    series.object_groups.add(group=group, obj=FOCUS)
    series.groups_visibility[group] = True
    field.section.deselectAllTraces()
    field.section.selected_traces = [
        t for t in field.section.tracesAsList() if t.name == FOCUS
    ]
    field.saveState()
    window.checkActions()
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()
    before = _points(field.section, FOCUS)
    _key(window, Qt.Key_X)
    assert field.focus_mode == FOCUS

    if hidden_by == "toggle":
        window.toggleGroupViz(group)
        QApplication.processEvents()
        field.setFocus()
        QApplication.processEvents()
    _key(window, Qt.Key_PageUp)
    held = field.b_section
    assert field.section.n != cached and held.n == cached

    # The normal toggle refreshes both sections. Also exercise the two
    # ways the renderer can hide a trace independently on a cached section.
    traces = [t for t in held.tracesAsList() if t.name == FOCUS]
    assert len(traces) == 1
    if hidden_by == "group_name":
        series.groups_visibility[group] = False
        assert traces[0] not in held.traces_group_hide
    elif hidden_by == "loaded_traces":
        held.traces_group_hide.extend(traces)
    assert (FOCUS in held.groupHiddenNames()) == (hidden_by != "loaded_traces")

    _key(window, Qt.Key_PageDown)
    assert field.section.n == cached and field.focus_mode == FOCUS
    field.generateView()
    assert not field.section_layer.trace_visibile_p(traces[0])
    selected = list(field.section.selected_traces)
    # With no trace selected, Right tries to move the locked section.
    # Record the notice here so it does not wait for input.
    notices = []
    before_tform = field.section.tform.copy()
    with monkeypatch.context() as patch:
        patch.setattr(field_widget_4_data, "notify", notices.append)
        _key(window, Qt.Key_Right)
    after_tform = field.section.tform.copy()

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    QApplication.processEvents()
    assert _points(window.series.loadSection(cached), FOCUS) == before
    assert selected == []
    assert len(notices) == 1 and notices[0].startswith("Unlock the section")
    assert after_tform.equals(before_tform)
