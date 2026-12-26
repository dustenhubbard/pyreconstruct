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


# The ROI box draws only the traces inside it. The last selected trace can be
# a hidden one inside the box whose only shown sibling is outside it. Focus
# mode then has nothing it draws to select: it must refuse, as with Hide all,
# rather than start with nothing selected and the previous object on the
# clipboard. Select all leaves a hidden trace out, so the test adds it.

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
    if inside == "hidden":
        assert not any(t.hidden for t in section.selected_traces)
        section.selected_traces.append(section.contours["z"][0])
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
        # whole selection, as it does without X; a Cmd+click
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


# X switches to the Pointer tool, which finishes a trace still being drawn.
# Its automatic merge deletes the traces it joins and adds the merged one;
# without merging, the new trace is one more of the object's outlines.
# Focus mode has to select the traces on the section after that: a deleted
# trace left selected stopped Right Arrow partway, and Save kept the
# partial move; a new outline left out did not move.

SQUARES = [1, 4, 5]   # the third overlaps the second


def _draw(window, name, x, finish, y=6):
    """Draw a 1.5 µm square at (x, y) with the Closed Trace tool, in clicks.
    A right-click finishes it; otherwise it is left being drawn."""
    field = window.field
    window.mouse_palette.activateModeButton("Closed Trace")
    field.setTracingTrace(Trace(name, (0, 255, 0), True))
    for point in [(x, y), (x + 1.5, y), (x + 1.5, y + 1.5), (x, y + 1.5)]:
        pos = field.section_layer.pointToPix(point, qpoint=True)
        assert field.rect().contains(pos)
        QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, pos)
    if finish:
        QTest.mouseClick(field, Qt.RightButton, Qt.NoModifier, pos)
    QApplication.processEvents()


def _min_xs(section, names):
    """Each named object's traces as sorted lowest x, by name."""
    return {
        name: sorted(round(min(p[0] for p in t.points), 4)
                     for t in section.contours[name])
        for name in names if name in section.contours
    }


def _disk_min_xs(fp, n, names):
    """The same, read from the saved series file: a "sections" list, or the
    older layout, one key per section ending in ".<n>"."""
    import json

    with open(fp) as f:
        data = json.load(f)
    if "sections" in data:
        contours = data["sections"][n]["contours"]
    else:
        (contours,) = [
            v["contours"] for k, v in data.items() if k.rsplit(".", 1)[-1] == str(n)
        ]
    return {
        name: sorted(round(min(row[0]), 4) for row in contours[name])
        for name in names if name in contours
    }


@pytest.mark.parametrize("case", [
    "merge-pending", "merge-finished", "separate-pending", "separate-finished",
    "other-object-pending",
])
def test_x_while_drawing_focuses_the_traces_left_after_the_draw(
    main_window, local_series_settings, field_notices, case
):
    import sys

    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    series.setOption("trace_mode", "poly")
    series.setOption("auto_merge", case.startswith("merge"))
    series.setOption("auto_merge_selected_only", True)
    series.setAttr("square", "locked", False)
    section = field.section
    n = section.n
    names = ("square", "prior", "other", "target")

    # a previous focus on another object, which puts it on the clipboard
    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    assert field.clipboard[0].name == "prior"
    if case == "other-object-pending":
        # prior stays selected while a trace of another object is drawn
        _draw(window, "square", SQUARES[0], finish=False)
        count = 1
    else:
        _click(window, 2)
        assert not section.selected_traces
        _draw(window, "square", SQUARES[0], finish=True)
        _draw(window, "square", SQUARES[1], finish=True)
        _draw(window, "square", SQUARES[2], finish=case.endswith("finished"))
        count = 2 if case.startswith("merge") else 3
    assert field.is_line_tracing == case.endswith("pending")
    window.checkActions()
    assert window.focus_act.isEnabled()

    errors = []
    previous_hook = sys.excepthook
    sys.excepthook = lambda kind, value, tb: errors.append(repr(value))
    try:
        _key(window, Qt.Key_X)

        live = section.contours["square"].getTraces()
        entry = (
            field.focus_mode,
            field.is_line_tracing,
            len(live),
            # every selected trace is on the section, and every one of the
            # object's traces there is selected
            sorted(map(id, section.selected_traces)) == sorted(map(id, live)),
            [t.name for t in field.clipboard],
            list(field_notices),
        )
        before = _min_xs(section, names)

        _key(window, Qt.Key_Right)
        moved = _min_xs(section, names)

        window.undo_act.trigger()
        QApplication.processEvents()
        undone = _min_xs(field.section, names)
        window.redo_act.trigger()
        QApplication.processEvents()
        redone = _min_xs(field.section, names)
    finally:
        sys.excepthook = previous_hook

    fp = window.series.jser_fp
    assert window.saveToJser(notify=False) != "cancel"
    window.openSeries(jser_fp=fp, query_prev=False)
    QApplication.processEvents()
    # read after the reopen: with the local store on, Save writes the store
    # and the .jser is written when the series closes
    disk = _disk_min_xs(fp, n, names)
    reopened = _min_xs(window.series.loadSection(n), names)

    expected = dict(before)
    expected["square"] = [round(x + 0.1, 4) for x in before["square"]]
    assert errors == []
    assert entry == ("square", False, count, True, ["square"] * count, [])
    assert (moved, undone, redone) == (expected, before, expected)
    assert disk == reopened == expected


def test_x_inside_a_field_operation_copies_only_the_traces_in_the_roi_box(
    roi_mode_shown, main_window, local_series_settings, field_notices
):
    from test_roi_box import _turn_on

    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    section = field.section
    _square(section, "prior", 25, False)   # outside the box
    field.saveState()
    _turn_on(window, QApplication.instance(), (9, 4), section.tform.map(5, 3))
    window.mouse_palette.activateModeButton("Pointer")
    assert [field.inRoiBox(t) for t in section.contours["prior"]] == [True, False]
    _click(window, 2)

    # no redraw drops the trace outside the box until the operation ends
    with field.fieldOperation():
        _key(window, Qt.Key_X)
        inside = (
            field.focus_mode,
            [round(t.points[0][0], 6) for t in section.selected_traces],
            len(field.clipboard),
        )

    assert inside == ("prior", [2], 1)
    assert [round(t.points[0][0], 6) for t in section.selected_traces] == [2]
    assert len(field.clipboard) == 1


# The second refusal. X finishes the drawing first, and what the drawing
# leaves selected can be a trace focus mode does not draw. With "Only merge
# selected traces" off, a drawing over a hidden trace merges into it, and the
# merged trace keeps its hidden bit and is selected. A box that follows an
# object moves when the drawing ends, away from the traces selected before.
# X then refuses, and the selection keeps only the traces the field draws,
# inside the box: the next Right Arrow moved the hidden outline with the
# visible one, and Save kept it.

def _geometry(section, names):
    """Each trace of these objects as (name, hidden, points), sorted."""
    return sorted(
        (t.name, t.hidden, tuple((round(x, 4), round(y, 4)) for x, y in t.points))
        for t in section.tracesAsList() if t.name in names
    )


def _nudged(section, names, moved, dx=0.1):
    """`_geometry` once the traces in `moved` (by identity) go dx to the
    right in field coordinates, as Right Arrow moves them."""
    tform = section.tform
    ids = {id(t) for t in moved}
    rows = []
    for t in section.tracesAsList():
        if t.name not in names:
            continue
        points = t.points
        if id(t) in ids:
            points = [
                tform.map(fx + dx, fy, inverted=True)
                for fx, fy in tform.map(points)
            ]
        rows.append((
            t.name, t.hidden,
            tuple((round(x, 4), round(y, 4)) for x, y in points),
        ))
    return sorted(rows)


def _disk_geometry(fp, n, names):
    """`_geometry` read from the saved series file (see `_disk_min_xs`)."""
    import json

    with open(fp) as f:
        data = json.load(f)
    if "sections" in data:
        contours = data["sections"][n]["contours"]
    else:
        (contours,) = [
            v["contours"] for k, v in data.items() if k.rsplit(".", 1)[-1] == str(n)
        ]
    return sorted(
        (name, row[5], tuple((round(x, 4), round(y, 4)) for x, y in zip(row[0], row[1])))
        for name in names if name in contours
        for row in contours[name]
    )


def _x_then_right(window, names):
    """Press X, then Right Arrow, Undo, Redo, Save and reopen.

    Checks that Right Arrow moves the selection X left, or the section
    when nothing is selected, and that Undo, Redo, the saved file and the
    reopened series agree. Returns what X left, read right after it: Undo
    and reopening replace the trace objects.
    """
    import sys

    field = window.field
    section = field.section
    n = section.n
    palette = window.mouse_palette
    undo_states = lambda: len(field.series_states[n].undo_states)
    tx = lambda s: round(s.tform.getList()[2], 6)
    steps = undo_states()
    errors = []
    previous_hook = sys.excepthook
    sys.excepthook = lambda kind, value, tb: errors.append(repr(value))
    try:
        _key(window, Qt.Key_X)
        selected = list(section.selected_traces)
        entry = {
            "focus": field.focus_mode,
            "tool": [m for m, (b, _, _) in palette.mode_buttons.items()
                     if b.isChecked()],
            "drawing": field.is_line_tracing,
            "steps": undo_states() - steps,
            "clipboard": [(t.name, t.points) for t in field.clipboard],
        }
        left = {
            "selected": selected,
            "entry": entry,
            # the selection as copying it would give it, in field coordinates
            "copy": [(t.name, section.tform.map(t.points)) for t in selected],
            "traces": {name: list(section.contours[name]) for name in names
                       if name in section.contours},
            "in box": {id(t) for t in section.tracesAsList() if field.inRoiBox(t)},
        }
        after_x = (_geometry(section, names), tx(section))
        if selected:
            expected = (_nudged(section, names, selected), after_x[1])
        else:
            # nothing selected: Right Arrow moves the section. Its first
            # transform change in a series asks about preserving the
            # alignment profile; answered here, as for the rest of the series
            field.profile_adjustments["alignment", window.series.alignment] = (
                window.series.alignment
            )
            expected = (after_x[0], round(after_x[1] + 0.1, 6))
        left["after x"], left["expected"] = after_x, expected

        _key(window, Qt.Key_Right)
        moved = (_geometry(section, names), tx(section))
        window.undo_act.trigger()
        QApplication.processEvents()
        undone = (_geometry(field.section, names), tx(field.section))
        window.redo_act.trigger()
        QApplication.processEvents()
        redone = (_geometry(field.section, names), tx(field.section))
    finally:
        sys.excepthook = previous_hook

    fp = window.series.jser_fp
    assert window.saveToJser(notify=False) != "cancel"
    window.openSeries(jser_fp=fp, query_prev=False)
    QApplication.processEvents()
    # read after the reopen: with the local store on, Save writes the store
    # and the .jser is written when the series closes
    reopened_section = window.series.loadSection(n)
    reopened = (_geometry(reopened_section, names), tx(reopened_section))
    disk = _disk_geometry(fp, n, names)
    assert errors == []
    assert (moved, undone, redone) == (expected, after_x, expected)
    assert (disk, reopened) == (expected[0], expected)
    return left


REFUSAL = [
    "None of this object's traces are shown, so focus mode has nothing to "
    "select."
]


@pytest.mark.parametrize("case", [
    "beside-prior", "alone", "selected-only", "show-all",
])
def test_x_after_a_drawing_merges_into_a_hidden_trace(
    main_window, local_series_settings, field_notices, case
):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)   # target at 5 is hidden, unselected
    series.setOption("trace_mode", "poly")
    series.setOption("auto_merge", True)
    series.setOption("auto_merge_selected_only", case == "selected-only")
    section = field.section
    names = ("prior", "target", "other")

    # a previous focus on another object, which puts it on the clipboard
    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    assert not field.focus_mode
    donor = [(t.name, t.points) for t in field.clipboard]
    assert [name for name, _ in donor] == ["prior"]
    (prior,) = section.contours["prior"]
    (hidden,) = section.contours["target"]
    if case == "alone":
        # the only selected trace is a shown one of the object, which the
        # drawing merges away with the hidden one
        _click(window, 2)
        shown = _square(section, "target", 6.5, False)
        field.saveState()
        field.generateView()
        _click(window, 6.75)
        assert section.selected_traces == [shown]
    else:
        assert section.selected_traces == [prior]
    if case == "show-all":
        _key(window, Qt.Key_A)
        assert field.show_all_traces

    # over the hidden trace (and the shown one), left being drawn
    _draw(window, "target", 5.5, finish=False, y=3)
    window.checkActions()
    assert field.is_line_tracing and window.focus_act.isEnabled()

    left = _x_then_right(window, names)

    live = left["traces"]["target"]
    selected = [id(t) for t in left["selected"]]
    target_rows = lambda rows: [row for row in rows if row[0] == "target"]
    if case in ("beside-prior", "alone"):
        # merged into the hidden trace: one outline, hidden, not drawn
        assert hidden not in live and len(live) == 1 and live[0].hidden
        assert selected == ([id(prior)] if case == "beside-prior" else [])
        assert left["entry"] == {
            "focus": False, "tool": ["Pointer"], "drawing": False,
            "steps": 1, "clipboard": donor,
        }
        assert field_notices == REFUSAL
        # the merged outline stays where the drawing left it
        assert target_rows(left["expected"][0]) == target_rows(left["after x"][0])
    else:
        if case == "selected-only":
            # not merged: the drawing is a second, shown outline
            assert hidden in live and len(live) == 2
            focused = [t for t in live if t is not hidden]
        else:
            # merged, and drawn while Toggle show all is on
            assert hidden not in live and len(live) == 1
            focused = live
        assert selected == [id(t) for t in focused]
        assert left["entry"] == {
            "focus": "target", "tool": ["Pointer"], "drawing": False,
            "steps": 1, "clipboard": left["copy"],
        }
        assert field_notices == []


@pytest.mark.parametrize("sibling", [False, True])
def test_x_after_a_drawing_moves_a_following_roi_box(
    roi_mode_shown, main_window, main_window_dialogs, local_series_settings,
    field_notices, sibling
):
    from test_roi_follow import _follow

    window = main_window
    window.main_window_dialogs = main_window_dialogs
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    series.setOption("trace_mode", "poly")
    series.setOption("auto_merge", False)
    section = field.section
    names = ("prior", "target", "other")

    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    donor = [(t.name, t.points) for t in field.clipboard]
    assert [name for name, _ in donor] == ["prior"]
    (first,) = section.contours["prior"]
    if sibling:
        # never selected, where the box goes once the drawing at x = 7 ends
        middle = Trace("prior", (0, 255, 0), True)
        middle.points = [(4.8, 4.8), (5.3, 4.8), (5.3, 5.8), (4.8, 5.8)]
        section.addTrace(middle, log_event=False)
        field.saveState()
        field.generateView()
    assert section.selected_traces == [first]
    _follow(window, "prior", size=(2, 1.9))
    _draw(window, "prior", 7, finish=False)
    window.checkActions()
    assert field.is_line_tracing and window.focus_act.isEnabled()

    left = _x_then_right(window, names)

    live = left["traces"]["prior"]
    assert len(live) == (3 if sibling else 2)
    inside = [t for t in live if id(t) in left["in box"]]
    selected = [id(t) for t in left["selected"]]
    if sibling:
        assert inside == [middle] and selected == [id(middle)]
        assert left["entry"] == {
            "focus": "prior", "tool": ["Pointer"], "drawing": False,
            "steps": 1, "clipboard": left["copy"],
        }
        assert field_notices == []
    else:
        # the box left both outlines: nothing is selected, and Right Arrow
        # moved the section, not a trace
        assert inside == [] and selected == []
        assert left["entry"] == {
            "focus": False, "tool": ["Pointer"], "drawing": False,
            "steps": 1, "clipboard": donor,
        }
        assert field_notices == REFUSAL
        assert left["expected"][0] == left["after x"][0]
        assert left["expected"][1] != left["after x"][1]


def test_x_refused_inside_a_field_operation_keeps_the_box_rule(
    roi_mode_shown, main_window, local_series_settings, field_notices
):
    # inside a field operation a redraw still draws, but leaves dropping the
    # traces outside the box until the operation ends: the refusal has to
    from test_roi_box import _turn_on

    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)
    series.setOption("trace_mode", "poly")
    series.setOption("auto_merge", False)
    series.setAttr("q", "locked", False)
    section = field.section
    (prior,) = section.contours["prior"]

    _click(window, 2)
    _key(window, Qt.Key_X)
    _key(window, Qt.Key_X)
    donor = [(t.name, t.points) for t in field.clipboard]
    _turn_on(window, QApplication.instance(), (9, 4), section.tform.map(5, 3))
    window.mouse_palette.activateModeButton("Pointer")
    assert field.inRoiBox(prior) and section.selected_traces == [prior]
    _draw(window, "q", 4, finish=False)   # above the box
    window.checkActions()
    assert field.is_line_tracing and window.focus_act.isEnabled()

    with field.fieldOperation():
        _key(window, Qt.Key_X)
        inside = (
            field.focus_mode,
            [id(t) for t in section.selected_traces],
            [(t.name, t.points) for t in field.clipboard],
            list(field_notices),
        )

    (q,) = section.contours["q"]
    assert not field.inRoiBox(q)
    assert inside == (False, [id(prior)], donor, REFUSAL)
    assert section.selected_traces == [prior]


def test_x_refused_after_a_drawing_drops_a_deleted_trace(
    main_window, local_series_settings, field_notices, monkeypatch
):
    # Backspace while the Pointer button is down deletes the pressed trace,
    # and the release selects it again although it is off the section
    window = main_window
    field = window.field
    series = local_series_settings(window)
    _show_all_setup(window, series)   # target at 5 is hidden, unselected
    series.setOption("trace_mode", "poly")
    series.setOption("auto_merge", True)
    series.setOption("auto_merge_selected_only", False)
    section = field.section
    (gone,) = section.contours["prior"]
    (other,) = section.contours["other"]
    on_section = lambda trace: any(t is trace for t in section.tracesAsList())
    # a release that counts as a click, however slow the run
    monkeypatch.setattr(field, "max_click_time", 3600)

    _click(window, 2)
    assert [id(t) for t in section.selected_traces] == [id(gone)]
    pos = field.section_layer.pointToPix((2, 3), qpoint=True)
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, pos)
    _key(window, Qt.Key_Backspace)
    assert not on_section(gone) and section.selected_traces == []
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, pos)
    QApplication.processEvents()
    _click(window, 8)

    # over the hidden trace, left being drawn
    _draw(window, "target", 5.5, finish=False, y=3)
    window.checkActions()
    assert field.is_line_tracing and window.focus_act.isEnabled()
    assert not on_section(gone) and on_section(other)
    assert [id(t) for t in section.selected_traces] == [id(gone), id(other)]
    assert not field.focus_mode and field_notices == []

    _key(window, Qt.Key_X)

    assert not field.is_line_tracing and not field.focus_mode
    assert field_notices == REFUSAL
    assert not on_section(gone) and on_section(other)
    assert [id(t) for t in section.selected_traces] == [id(other)]
