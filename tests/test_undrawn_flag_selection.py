"""Entering focus mode or hiding all traces deselects flags.

The field draws flags only while the trace layer is shown, focus mode is off
and the Show flags choice allows the flag, and only the flags of the section
it shows. Five routes used to select, or keep selected, a flag the field was
not drawing: entering focus mode kept selected flags, Find and the Flag list
selected a flag focus mode hides, a click in focus mode picked a flag at its
undrawn spot, a click pressed on one section and released after a page picked
the flag left behind, and Toggle hide all kept selected flags. The next arrow
key then moved the hidden flag with the visible selection, and Save kept the
move. A drag carrying a flag, then H or X before the release, deselected the
flag mid-drag and moved only the trace; the drag now goes back whole. A
press on the selection before its drag started did the same on its next
move; the press is now ignored. A press on another trace of the same object,
then X, dragged both traces away from the flag the X deselected; that press
now stays a click or a lasso.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: pointer clicks select, the real X, Page Up, Page Down and
arrow keys act, and the Flag list is double-clicked. Whether the flag is drawn
is read from what the trace layer draws, and the saved .jser is read back from
disk and reopened. Flag selection and paging cover both display choices. The
z-trace and drag cases use All flags.
"""
import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Trace

import test_hidden_flag_cached_section as cached
from test_hidden_flag_cached_section import (
    FLAG, TRACE, ZTRACE, _click, _file_flag_x, _key, _save_and_read, _setup,
)
import test_drag_across_sections as dragging

# the flags each trace layer drew in its last render
drawn = cached.drawn
# what `notify` would have shown from the field widget modules
field_notices = dragging.field_notices

pytestmark = pytest.mark.gui

SHOWN = ["all", "unresolved"]


def _prepare(window, settings, shown):
    """A trace and a flag, both selected by clicks. With "unresolved" the
    flag is unresolved and the display shows only unresolved flags."""
    field = window.field
    n, trace, flag = _setup(window, settings, "trace")
    if shown == "unresolved":
        flag.resolved = False
        settings.setOption("show_flags", "unresolved")
        field.generateView()
    assert [f.name for f in field.section.selected_flags] == [FLAG]
    return n, trace, flag


def _deselect_flag(field):
    """Click the flag again, which deselects it and keeps the trace."""
    _click(field, (3, 7))
    assert field.section.selected_flags == []
    assert [t.name for t in field.section.selected_traces] == [TRACE]


def _focus(window, drawn):
    field = window.field
    drawn.clear()
    _key(Qt.Key_X)
    assert field.focus_mode == TRACE
    assert FLAG not in drawn.get(field.section_layer, [])


def _double_click_flag_row(window):
    """Open the Flag list and double-click the flag's row, as a user does."""
    field = window.field
    field.openList("flag")
    widget = field.table_manager.tables["flag"][-1]
    if not widget.show_resolved:
        # the list's own "Display resolved flags", as a user turns it on
        widget.toggleDisplayResolved()
    row = next(i for i, f in enumerate(widget.displayed_flags) if f.name == FLAG)
    rect = widget.table.visualItemRect(widget.table.item(row, 0))
    assert rect.isValid()
    viewport = widget.table.viewport()
    pos = rect.center()
    QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, pos)
    QApplication.processEvents()
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()


def _arrow_save_reopen(window, n, flag_x=3, trace_x=2.1, flags_selected=()):
    """Right Arrow, Save, reopen; the flag and trace are where expected on
    disk and after the reopen. Then the flags that were selected before the
    arrow are `flags_selected`: checked last, so a failure shows the move."""
    selected = [f.name for f in window.field.section.selected_flags]
    _key(Qt.Key_Right)
    doc, (saved_flag_x, saved_trace_x, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(flag_x)
    assert saved_flag_x == pytest.approx(flag_x)
    if trace_x is not None:
        assert saved_trace_x == pytest.approx(trace_x)
    assert selected == list(flags_selected)


@pytest.mark.parametrize("shown", SHOWN)
def test_entering_focus_mode_deselects_flags(
    main_window, local_series_settings, drawn, shown
):
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)

    _focus(window, drawn)
    assert [t.name for t in field.section.selected_traces] == [TRACE]

    _arrow_save_reopen(window, n)


@pytest.mark.parametrize("shown", SHOWN)
@pytest.mark.parametrize("route", ["find", "list"])
def test_finding_a_flag_in_focus_mode_selects_nothing(
    main_window, local_series_settings, drawn, shown, route
):
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)
    _deselect_flag(field)
    _focus(window, drawn)

    if route == "find":
        window.setToFlag(flag)
    else:
        _double_click_flag_row(window)
    assert field.section.n == n
    assert field.focus_mode == TRACE
    assert [t.name for t in field.section.selected_traces] == [TRACE]

    _arrow_save_reopen(window, n)


@pytest.mark.parametrize("shown", SHOWN)
def test_a_click_in_focus_mode_selects_no_flag(
    main_window, local_series_settings, drawn, shown
):
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)
    _deselect_flag(field)
    _focus(window, drawn)

    _click(field, (3, 7))

    _arrow_save_reopen(window, n)


@pytest.mark.parametrize("shown", SHOWN)
@pytest.mark.parametrize("where", ["displayed", "held"])
def test_hide_all_keeps_hidden_flags_still(
    main_window, local_series_settings, drawn, shown, where
):
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)

    if where == "held":
        _key(Qt.Key_PageUp)
        assert field.section.n != n and field.b_section.n == n
    window.hideall_act.trigger()
    QApplication.processEvents()
    assert field.hide_trace_layer
    if where == "held":
        _key(Qt.Key_PageDown)
    assert field.section.n == n

    # the visible-before-toggle trace keeps its existing behavior
    _arrow_save_reopen(window, n, trace_x=None)


@pytest.mark.parametrize("shown", SHOWN)
def test_find_with_the_layer_hidden_selects_nothing(
    main_window, local_series_settings, drawn, shown
):
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)
    _deselect_flag(field)
    window.hideall_act.trigger()
    QApplication.processEvents()
    assert field.hide_trace_layer

    window.setToFlag(flag)

    _arrow_save_reopen(window, n, trace_x=None)


@pytest.mark.parametrize("route", ["focus", "hide"])
def test_a_hidden_ztrace_point_does_not_move(
    main_window, local_series_settings, drawn, route
):
    """Focus mode and the hidden layer draw no z-traces either: a selected
    z-trace point does not move with the visible selection."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    _click(field, (4, 6))
    assert [z.name for z, _ in field.section.selected_ztraces] == [ZTRACE]

    if route == "focus":
        _focus(window, drawn)
    else:
        window.hideall_act.trigger()
        QApplication.processEvents()
        assert field.hide_trace_layer
    selected = list(field.section.selected_ztraces)

    _key(Qt.Key_Right)
    _, (_, _, z_x) = _save_and_read(window, n)
    assert z_x == pytest.approx(4.0)
    assert selected == []


@pytest.mark.parametrize("shown", SHOWN)
@pytest.mark.parametrize("before", ["nothing", "focus", "hide"])
def test_a_drawn_flag_still_selects_and_moves(
    main_window, local_series_settings, drawn, shown, before
):
    """Control: a flag the field draws is selected by a click and moves,
    also after leaving focus mode or showing the layer again."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)
    if before == "focus":
        _key(Qt.Key_X)
        _key(Qt.Key_X)
        assert not field.focus_mode
    elif before == "hide":
        window.hideall_act.trigger()
        window.hideall_act.trigger()
        QApplication.processEvents()
        assert not field.hide_trace_layer

    field.section.deselectAllTraces()
    drawn.clear()
    field.generateView()
    assert FLAG in drawn[field.section_layer]
    _click(field, (3, 7))
    _click(field, (2, 3))
    _arrow_save_reopen(window, n, flag_x=3.1, flags_selected=[FLAG])


def _undo_steps(field):
    return len(field.series_states[field.section].undo_states)


@pytest.mark.parametrize("shown", SHOWN)
@pytest.mark.parametrize("undo", [False, True])
def test_a_click_released_on_another_section_selects_no_flag(
    main_window, local_series_settings, drawn, shown, undo
):
    """A left press on a flag, Page Up, then the release: the flag belongs to
    the section left behind, which the field no longer draws. Selecting it on
    the new section let the next arrow key move it, with the new section's
    transform, and Undo there could not take the move back."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), shown)
    _deselect_flag(field)

    # a selected trace on the next section, so the arrow key moves something
    _key(Qt.Key_PageUp)
    other_n = field.section.n
    assert other_n != n
    assert field.section.flags == []
    other = Trace("otherTrace", (255, 0, 0), True)
    other.points = list(trace.points)
    field.section.addTrace(other, log_event=False)
    field.saveState()
    field.generateView()
    _click(field, (2, 3))
    assert [t.name for t in field.section.selected_traces] == ["otherTrace"]
    _key(Qt.Key_PageDown)
    assert field.section.n == n

    p = field.section_layer.pointToPix((3, 7), qpoint=True)
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
    _key(Qt.Key_PageUp)
    assert field.section.n == other_n
    assert FLAG not in drawn[field.section_layer]
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, p)
    selected = [f.name for f in field.section.selected_flags]

    _key(Qt.Key_Right)
    if undo:
        field.undoState()
    _key(Qt.Key_PageDown)
    assert field.section.n == n

    doc, (saved_flag_x, _, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert saved_flag_x == pytest.approx(3)
    (moved,) = [
        t for t in window.series.loadSection(other_n).tracesAsList()
        if t.name == "otherTrace"
    ]
    assert moved.points[0][0] == pytest.approx(2 if undo else 2.1)
    assert selected == []


@pytest.mark.parametrize("ztrace", [False, True])
@pytest.mark.parametrize("keys", ["H", "H twice", "X"])
def test_hiding_or_focusing_during_a_drag_puts_it_back(
    main_window, local_series_settings, drawn, field_notices, keys, ztrace
):
    """A drag carrying a trace, a flag and maybe a z-trace point, then H, H
    twice or X before the release. Each deselects the flag and the z-trace
    point, and the release used to move only what was left: the trace went
    and the flag stayed. The whole drag is put back instead, nothing moves,
    and the rest of the press is ignored."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    if ztrace:
        _click(field, (4, 6))
        assert [z.name for z, _ in field.section.selected_ztraces] == [ZTRACE]
    steps = _undo_steps(field)

    p = field.section_layer.pointToPix((2, 3), qpoint=True)
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
    QTest.mouseMove(field, p + QPoint(20, 0))
    QTest.mouseMove(field, p + QPoint(40, 0))
    assert field.is_moving_trace and field.moving_flags
    assert bool(field.moving_points) == ztrace

    if keys == "X":
        _key(Qt.Key_X)
        assert field.focus_mode == TRACE
    else:
        _key(Qt.Key_H)
        if keys == "H twice":
            _key(Qt.Key_H)
        assert field.hide_trace_layer == (keys == "H")
    assert not field.is_moving_trace
    assert field.moving_flags == [] and field.moving_points == []
    assert field.section.temp_hide == []
    assert field_notices == [
        "The selection you were dragging was put back.\n"
        + ("Entering focus mode" if keys == "X" else "Hiding all traces")
        + " ends a drag."
    ]

    # the rest of the press does not start another drag
    QTest.mouseMove(field, p + QPoint(60, 0))
    assert not field.is_moving_trace
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, p + QPoint(60, 0))
    assert _undo_steps(field) == steps
    assert len(field_notices) == 1

    doc, xyz = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert xyz == (3, 2, 4.0)


@pytest.mark.parametrize("first_move", [0, 2])
@pytest.mark.parametrize("keys", ["H", "H twice", "X"])
def test_hiding_or_focusing_before_a_drag_starts_ignores_the_press(
    main_window, local_series_settings, drawn, field_notices, keys, first_move
):
    """A press on a trace selected with a flag and a z-trace point, no move or
    one inside the click tolerance, then H, H twice or X before the drag
    starts. The key deselects the flag and the z-trace point, and the next
    move used to start a drag from the old press that carried only the trace.
    The press is ignored instead: nothing moves and there is no notice, since
    no drag was under way."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    _click(field, (4, 6))
    assert [z.name for z, _ in field.section.selected_ztraces] == [ZTRACE]
    steps = _undo_steps(field)

    p = field.section_layer.pointToPix((2, 3), qpoint=True)
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
    if first_move:
        QTest.mouseMove(field, p + QPoint(first_move, 0))
    assert field.selected_trace is trace
    assert field.pointer_press_recorded and not field.is_moving_trace

    if keys == "X":
        _key(Qt.Key_X)
        assert field.focus_mode == TRACE
    else:
        _key(Qt.Key_H)
        if keys == "H twice":
            _key(Qt.Key_H)
        assert field.hide_trace_layer == (keys == "H")
    assert field.section.selected_flags == []
    assert field.section.selected_ztraces == []
    pending = field.pointer_press_recorded

    QTest.mouseMove(field, p + QPoint(40, 0))
    moving = field.is_moving_trace
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, p + QPoint(40, 0))
    added_steps = _undo_steps(field) - steps

    # the saved positions first, so a failure shows what moved
    doc, xyz = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert xyz == (3, 2, 4.0)
    assert (pending, moving, added_steps) == (False, False, 0)
    assert field_notices == []


@pytest.mark.parametrize("gesture", ["lasso", "zoom"])
@pytest.mark.parametrize("keys", ["H", "H twice", "X"])
def test_a_lasso_or_zoom_under_way_is_left_to_finish(
    main_window, local_series_settings, drawn, field_notices, keys, gesture
):
    """H, H twice or X during a lasso, or during a right-button zoom in
    Pan/Zoom, with a trace, a flag and a z-trace point selected. Neither
    gesture carries the selection, so the key leaves the lasso to finish at
    its release. The zoom finishes too, except that X switches to the
    pointer, which ended a zoom before this change as well. Nothing moves."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    _click(field, (4, 6))
    steps = _undo_steps(field)
    if gesture == "zoom":
        window.mouse_palette.activateModeButton("Pan/Zoom")
    view = list(window.series.window)

    button = Qt.RightButton if gesture == "zoom" else Qt.LeftButton
    p = field.section_layer.pointToPix((6, 5), qpoint=True)
    QTest.mousePress(field, button, Qt.NoModifier, p)
    QTest.mouseMove(field, p + QPoint(20, 15))
    QTest.mouseMove(field, p + QPoint(35, 25))
    if gesture == "lasso":
        assert field.is_selecting_traces and field.pointer_press_recorded
    else:
        assert field.is_panzooming

    if keys == "X":
        _key(Qt.Key_X)
        assert field.focus_mode == TRACE
    else:
        _key(Qt.Key_H)
        if keys == "H twice":
            _key(Qt.Key_H)
    if gesture == "lasso":
        assert field.is_selecting_traces and field.pointer_press_recorded
        assert not field.press_dropped
    else:
        assert field.is_panzooming == (keys != "X")
        assert field.press_dropped == (keys == "X")

    q = p + QPoint(50, 35)
    QTest.mouseMove(field, q)
    QTest.mouseRelease(field, button, Qt.NoModifier, q)
    assert not field.is_selecting_traces and not field.is_panzooming
    assert not field.is_moving_trace and field.current_trace == []
    if gesture == "zoom" and keys != "X":
        assert list(window.series.window) != view
    assert _undo_steps(field) == steps
    assert field_notices == []

    doc, xyz = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert xyz == (3, 2, 4.0)


def _second_trace(field, name=TRACE):
    """A second, unselected trace at (5, 3) to (6, 4): of the same object by
    default, so focus mode adds it to the selection."""
    other = Trace(name, (255, 0, 0), True)
    other.points = [(5, 3), (6, 3), (6, 4), (5, 4)]
    field.section.addTrace(other, log_event=False)
    field.saveState()
    field.generateView()
    return other


def _save_reopen_positions(window, n, names=(TRACE,)):
    """Save and reopen. The flag's x in the saved file and after the reopen,
    the first x of each trace named in `names`, sorted, and the z-trace
    point's x."""
    assert window.saveToJser(notify=False) != "cancel"
    jser_fp = window.series.jser_fp
    window.openSeries(jser_fp=jser_fp, query_prev=False)
    QApplication.processEvents()
    with open(jser_fp, "rb") as f:
        doc = json.loads(f.read())
    section = window.series.loadSection(n)
    (flag,) = [f for f in section.flags if f.name == FLAG]
    traces = sorted(
        round(t.points[0][0], 4) for t in section.tracesAsList()
        if t.name in names
    )
    (zpoint,) = window.series.ztraces[ZTRACE].points
    return (
        round(_file_flag_x(doc, n), 4), round(flag.x, 4), traces,
        round(zpoint[0], 4),
    )


@pytest.mark.parametrize("before_x", ["no move", "2 px", "lasso"])
def test_focusing_on_a_press_outside_the_selection_moves_nothing(
    main_window, local_series_settings, drawn, field_notices, before_x
):
    """A trace, its flag and a z-trace point selected, then a press on a
    second, unselected trace of the same object. X before the press moves,
    after a 2 px move, or during the lasso the press started. Focus mode
    adds the second trace to the selection and deselects the flag and the
    point, and the rest of the press used to drag both traces away from
    them. The press was not on the selection, so it stays a click or a
    lasso: nothing moves, and a lasso finishes at the release."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    _click(field, (4, 6))
    other = _second_trace(field)
    assert other not in field.section.selected_traces
    steps = _undo_steps(field)

    p = field.section_layer.pointToPix((5, 3), qpoint=True)
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
    assert field.selected_trace is other
    if before_x == "2 px":
        QTest.mouseMove(field, p + QPoint(2, 0))
    elif before_x == "lasso":
        QTest.mouseMove(field, p + QPoint(20, 0))
        assert field.is_selecting_traces
    _key(Qt.Key_X)
    assert field.focus_mode == TRACE
    assert other in field.section.selected_traces

    q = p + QPoint(50, 0)
    QTest.mouseMove(field, q)
    moving = field.is_moving_trace
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, q)
    after = (
        moving, field.is_moving_trace, field.is_selecting_traces,
        field.mouse_boundary_timer, field.current_trace,
        _undo_steps(field) - steps,
    )

    # the saved positions first, so a failure shows what moved
    assert _save_reopen_positions(window, n) == (3, 3, [2, 5], 4.0)
    assert after == (False, False, False, None, [], 0)
    assert field_notices == []


@pytest.mark.parametrize(
    "control", ["click", "selected drag", "lasso", "other object"]
)
def test_presses_focus_does_not_touch_still_work(
    main_window, local_series_settings, drawn, field_notices, control
):
    """Controls for the test above. A click on the second trace selects it.
    A drag started on the selection moves the trace, its flag and the
    z-trace point together. A lasso started on the second trace finishes
    without moving anything. X over a trace of another object leaves the
    press a lasso, as before."""
    window = main_window
    field = window.field
    n, trace, flag = _prepare(window, local_series_settings(window), "all")
    _click(field, (4, 6))
    name = "elsewhere" if control == "other object" else TRACE
    other = _second_trace(field, name)
    steps = _undo_steps(field)

    start = (2, 3) if control == "selected drag" else (5, 3)
    p = field.section_layer.pointToPix(start, qpoint=True)
    if control == "click":
        QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, p)
        QApplication.processEvents()
        assert other in field.section.selected_traces
        assert trace in field.section.selected_traces
        q = p
    else:
        QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(field, p + QPoint(20, 0))
        if control == "selected drag":
            assert field.is_moving_trace
        else:
            assert field.is_selecting_traces
        if control == "other object":
            _key(Qt.Key_X)
            assert field.focus_mode == TRACE
            assert other not in field.section.selected_traces
        q = p + QPoint(50, 0)
        QTest.mouseMove(field, q)
        QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, q)
    after = (
        field.is_moving_trace, field.is_selecting_traces,
        field.current_trace, _undo_steps(field) - steps,
    )

    positions = _save_reopen_positions(window, n, (TRACE, "elsewhere"))
    if control == "selected drag":
        dx = positions[2][0] - 2
        assert dx > 0.5
        assert positions == (
            pytest.approx(3 + dx), pytest.approx(3 + dx),
            [pytest.approx(2 + dx), 5], pytest.approx(4 + dx),
        )
        assert after == (False, False, [], 1)
    else:
        assert positions == (3, 3, [2, 5], 4.0)
        assert after == (False, False, [], 0)
    assert field_notices == []
