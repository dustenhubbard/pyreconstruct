"""Entering focus mode with X selects only what focus mode draws.

X selects the focused object's traces on the section shown. It used to
select every trace with that name, a hidden one too, so the next Right
Arrow moved a trace nobody could see and Save kept the move. A flag or
z-trace point selected before X must not move either: focus mode draws
neither.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: real clicks select a trace, a flag and a z-trace point,
then the real X and Right Arrow keys, Undo, Redo, Save and reopen.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Trace, Ztrace

pytestmark = pytest.mark.gui

NAME = "entry_focus"


def _add(section, x, hidden):
    trace = Trace(NAME, (0, 255, 0), True)
    trace.points = [(x, 3), (x + 1, 3), (x + 1, 4), (x, 4)]
    trace.hidden = hidden
    section.addTrace(trace, log_event=False)
    return trace


def _state(section):
    """Each trace's (hidden, first x), the flag and the z-trace points."""
    traces = sorted(
        (t.hidden, round(t.points[0][0], 6))
        for t in section.tracesAsList() if t.name == NAME
    )
    flags = [(round(f.x, 6), round(f.y, 6)) for f in section.flags if f.name == "entry"]
    zpoints = [tuple(round(c, 6) for c in p) for p in section.series.ztraces["entry"].points]
    return traces, flags, zpoints


def _key(window, key):
    """A key press on the widget with the keyboard focus, as a user's."""
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is window.field
    QTest.keyClick(window.field, key)
    QApplication.processEvents()


def test_x_then_nudge_moves_the_visible_traces_only(main_window, local_series_settings):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    series.setOption("show_ztraces", True)
    series.setOption("show_flags", "all")
    section = field.section
    n = section.n
    series.ztraces["entry"] = Ztrace("entry", (255, 0, 0), [(5, 5, n)])
    section.addFlag(Flag("entry", 3, 7, n, (255, 255, 0)), log_event=False)
    _add(section, 2, False)
    _add(section, 9, False)     # a visible sibling: focus mode selects it
    _add(section, 7, True)      # hidden: focus mode must leave it alone
    series.setAttr(NAME, "locked", False)
    section.deselectAllTraces()
    field.saveState()

    window.activateWindow()
    window.mouse_palette.activateModeButton("Pointer")
    field.setFocus()
    QApplication.processEvents()
    x, y = section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()
    # the flag, the z-trace point and the visible trace at x = 2, by click
    for point in [(3, 7), (5, 5), (2, 3)]:
        pos = field.section_layer.pointToPix(point, qpoint=True)
        assert field.rect().contains(pos)
        QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, pos)
        QApplication.processEvents()
    assert [len(section.selected_traces), len(section.selected_flags),
            len(section.selected_ztraces)] == [1, 1, 1]
    window.checkActions()

    _key(window, Qt.Key_X)

    assert field.focus_mode == NAME
    before = _state(section)
    assert before == ([(False, 2), (False, 9), (True, 7)], [(3, 7)], [(5, 5, n)])

    _key(window, Qt.Key_Right)

    moved = _state(section)
    assert moved == ([(False, 2.1), (False, 9.1), (True, 7)], [(3, 7)], [(5, 5, n)])

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _state(field.section) == before
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _state(field.section) == moved

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    assert _state(window.series.loadSection(n)) == moved


# Toggle show all (A) draws hidden traces, and a click selects one. Focus
# mode then has to keep that trace: an empty selection would leave the
# previous focused object on the clipboard, so a Cmd+click (Ctrl+click on
# Windows/Linux) renames a trace into it, and Right Arrow moves the section.

@pytest.fixture
def field_notices(monkeypatch):
    """What the field's focus and trace commands would tell the user.

    `notify` in that module has no window to show offscreen and waits for
    input, so a refusal would stall the test rather than fail it.
    """
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    notices = []
    monkeypatch.setattr(field_widget_2_trace, "notify", notices.append)
    return notices


def _named(section, names):
    """Each trace of these objects as (name, first x)."""
    return sorted(
        (t.name, round(t.points[0][0], 6))
        for t in section.tracesAsList() if t.name in names
    )


def _show_all_setup(window, series):
    field = window.field
    section = field.section
    section.align_locked = False
    section.deselectAllTraces()
    for name, x in [("prior", 2), ("target", 5), ("other", 8)]:
        trace = Trace(name, (0, 255, 0), True)
        trace.points = [(x, 3), (x + 1, 3), (x + 1, 4), (x, 4)]
        trace.hidden = name == "target"   # no unhidden sibling
        section.addTrace(trace, log_event=False)
        series.setAttr(name, "locked", False)
    field.saveState()
    window.activateWindow()
    window.mouse_palette.activateModeButton("Pointer")
    field.setFocus()
    QApplication.processEvents()
    x, y = section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()


def _click(window, x, modifier=Qt.NoModifier):
    field = window.field
    pos = field.section_layer.pointToPix((x, 3), qpoint=True)
    assert field.rect().contains(pos)
    QTest.mouseClick(field, Qt.LeftButton, modifier, pos)
    QApplication.processEvents()
    window.checkActions()


@pytest.mark.parametrize("edit", ["incorporate", "nudge"])
def test_x_on_a_trace_shown_by_show_all_edits_that_object(
    main_window, local_series_settings, field_notices, edit
):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    section = field.section
    n = section.n
    names = ("prior", "target", "other")

    # a previous focus on another object, which puts it on the clipboard
    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    assert not field.focus_mode
    assert field.clipboard[0].name == "prior"

    _click(window, 2)
    _key(window, Qt.Key_A)
    assert field.show_all_traces
    _click(window, 5)
    assert [t.name for t in section.selected_traces] == ["target"]

    _key(window, Qt.Key_X)

    entry = (
        field.focus_mode,
        [t.name for t in section.selected_traces],
        field.clipboard[0].name,
        list(field_notices),
    )
    shift = section.tform.getList()[2]

    if edit == "incorporate":
        _click(window, 8, Qt.ControlModifier)
        expected = [("prior", 2), ("target", 5), ("target", 8)]
    else:
        _key(window, Qt.Key_Right)
        expected = [("other", 8), ("prior", 2), ("target", 5.1)]

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    reopened = window.series.loadSection(n)
    assert (
        _named(reopened, names), round(reopened.tform.getList()[2] - shift, 6)
    ) == (expected, 0)
    assert entry == ("target", ["target"], "target", [])


def test_ending_show_all_deselects_what_it_stops_drawing(
    main_window, local_series_settings, field_notices
):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    section = field.section
    series.object_groups.add(group="masked", obj="other")
    series.groups_visibility["masked"] = True
    window.toggleGroupViz("masked")   # reloads the section
    section = field.section
    assert "other" in section.groupHiddenNames()

    _key(window, Qt.Key_A)
    assert field.show_all_traces
    for x in (2, 5, 8):
        _click(window, x)
    assert sorted(t.name for t in section.selected_traces) == [
        "other", "prior", "target"]

    _key(window, Qt.Key_A)

    assert not field.show_all_traces
    assert [t.name for t in section.selected_traces] == ["prior"]


def test_x_is_refused_when_none_of_the_object_is_drawn(
    main_window, local_series_settings, field_notices
):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    section = field.section

    # Hide all (H) keeps a selected trace that is not hidden
    _click(window, 2)
    _key(window, Qt.Key_H)
    assert field.hide_trace_layer
    assert [t.name for t in section.selected_traces] == ["prior"]

    _key(window, Qt.Key_X)

    assert not field.focus_mode
    assert len(field_notices) == 1


# The ROI box draws only the traces inside it. Select all also selects
# hidden traces, so the last selected trace can be a hidden one inside the
# box whose only shown sibling is outside it. Focus mode then has nothing it
# draws to select: it must refuse, as with Hide all, rather than start with
# nothing selected and the previous object on the clipboard.

def _square(section, name, x, hidden):
    trace = Trace(name, (255, 0, 0), True)
    trace.points = [(x, 3), (x + 0.5, 3), (x + 0.5, 4), (x, 4)]
    trace.hidden = hidden
    section.addTrace(trace, log_event=False)
    return trace


def _saved(window, n, names):
    """Save, reopen, and give each named trace as (name, first x, hidden)
    with the section's x translation."""
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    section = window.series.loadSection(n)
    traces = sorted(
        (t.name, round(t.points[0][0], 6), t.hidden)
        for t in section.tracesAsList() if t.name in names
    )
    return traces, round(section.tform.getList()[2], 6)


@pytest.fixture
def roi_mode_shown(monkeypatch):
    """ROI mode is hidden unless PYRECON_ROI_MODE=1; set before the window."""
    monkeypatch.setenv("PYRECON_ROI_MODE", "1")


@pytest.mark.parametrize("edit", ["nudge", "incorporate"])
@pytest.mark.parametrize("inside", ["hidden", "shown"])
def test_x_after_select_all_with_the_roi_box_edits_only_a_drawn_trace(
    roi_mode_shown, main_window, local_series_settings, field_notices, inside, edit
):
    from test_roi_box import _turn_on

    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    section = field.section
    n = section.n
    names = ("prior", "target", "other", "z")
    _square(section, "z", 3.5, inside == "hidden")   # inside the box
    _square(section, "z", 25, False)                 # outside it
    series.setAttr("z", "locked", False)
    field.saveState()
    field.generateView()
    shift = round(section.tform.getList()[2], 6)

    # a previous focus on another object, which puts it on the clipboard
    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    assert field.clipboard[0].name == "prior"
    _click(window, 2)

    _turn_on(window, QApplication.instance(), (9, 4), section.tform.map(5, 3))
    window.mouse_palette.activateModeButton("Pointer")
    assert field.roiBox()
    assert [field.inRoiBox(t) for t in section.contours["z"]] == [True, False]
    field.setFocus()
    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
    QApplication.processEvents()
    window.checkActions()
    assert not field.hide_trace_layer and not field.show_all_traces
    last = section.selected_traces[-1]
    assert (last.name, last.hidden) == ("z", inside == "hidden")
    selected = {id(t) for t in section.selected_traces}
    before = sorted(
        (t.name, round(t.points[0][0], 6), t.hidden, id(t) in selected)
        for t in section.tracesAsList() if t.name in names
    )

    _key(window, Qt.Key_X)

    entry = (
        field.focus_mode,
        field.clipboard[0].name,
        len(field_notices),
        {id(t) for t in section.selected_traces} == selected,
        sorted((t.name, round(t.points[0][0], 6)) for t in section.selected_traces),
    )
    if edit == "incorporate":
        _click(window, 8, Qt.ControlModifier)
    else:
        _key(window, Qt.Key_Right)

    if inside == "hidden":
        # X is refused and changes nothing. Right Arrow then moves the
        # selection Select all made, as it does without X; a Cmd+click
        # (Ctrl+click on Windows/Linux) only deselects.
        step = 0.1 if edit == "nudge" else 0
        expected = sorted(
            (name, round(x + (step if sel else 0), 6), hidden)
            for name, x, hidden, sel in before
        )
        expected_entry = (False, "prior", 1, True)
    else:
        # the shown trace inside the box is focused and edited alone
        if edit == "nudge":
            expected = [("other", 8, False), ("prior", 2, False),
                        ("target", 5, True), ("z", 3.6, False), ("z", 25, False)]
        else:
            expected = [("prior", 2, False), ("target", 5, True),
                        ("z", 3.5, False), ("z", 8, False), ("z", 25, False)]
        expected_entry = ("z", "z", 0, False, [("z", 3.5)])

    assert _saved(window, n, names) == (expected, shift)
    assert entry[:len(expected_entry)] == expected_entry


# Paging in focus mode with Toggle show all on selects the hidden traces it
# shows, on the section the field keeps loaded beside this one too. Ending
# Show all, by A or by Hide all (H), must deselect them there as well: after
# focus mode ends, going back to that section swaps its selection back in,
# and the next arrow key would move a hidden trace.

@pytest.mark.parametrize("path", ["page", "flicker", "hide_all"])
def test_ending_show_all_deselects_hidden_traces_on_the_held_section(
    main_window, local_series_settings, field_notices, path
):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)   # target at 5 is hidden on this section
    section = field.section
    n = section.n
    names = ("prior", "target", "other")
    _square(section, "target", 7, False)   # its shown sibling here
    field.saveState()
    field.generateView()
    shift = round(section.tform.getList()[2], 6)

    # a previous focus on another object, which puts it on the clipboard
    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    assert field.clipboard[0].name == "prior"
    _click(window, 2)
    assert not field.section.selected_traces

    _key(window, Qt.Key_PageUp)
    assert field.section.n != n
    _square(field.section, "target", 5, False)
    field.saveState()
    field.generateView()
    _click(window, 5)
    _key(window, Qt.Key_X)
    assert field.focus_mode == "target"
    _key(window, Qt.Key_A)
    _key(window, Qt.Key_PageDown)
    assert field.section.n == n
    assert sorted((t.name, t.hidden) for t in field.section.selected_traces) == [
        ("target", False), ("target", True)]
    _key(window, Qt.Key_PageUp)

    if path == "hide_all":
        _key(window, Qt.Key_H)
        assert not field.show_all_traces
        _key(window, Qt.Key_H)
    else:
        _key(window, Qt.Key_A)
    assert not field.show_all_traces and not field.hide_trace_layer
    _key(window, Qt.Key_X)
    assert not field.focus_mode
    _key(window, Qt.Key_Slash if path == "flicker" else Qt.Key_PageDown)
    assert field.section.n == n
    back = sorted((t.name, round(t.points[0][0], 6), t.hidden)
                  for t in field.section.selected_traces)

    _key(window, Qt.Key_Right)

    # the shown sibling stays selected and moves; the hidden one stays put
    assert _saved(window, n, names) == (
        [("other", 8, False), ("prior", 2, False),
         ("target", 5, True), ("target", 7.1, False)],
        shift,
    )
    assert back == [("target", 7, False)]
