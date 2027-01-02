"""A pointer drag interrupted by a section change must not lose the drag.

Issue #108, "Stamp Moving to a Different Section", reports the gesture from the
user's end: hold a stamp, page to another section, and the release does nothing.
"I can hold it on a new section but not release it."

What the code does. A pointer drag is a three-event gesture. `pointerMove`
decides a drag has started, appends the carried traces to
`section.temp_hide` and starts drawing them under the cursor instead;
`pointerRelease` commits it with `section.translateTraces`. Nothing tied that
pair to one section. Page a section with the button held (the scroll wheel pages
sections, so this is one flick away) and:

  * `changeSection` empties the NEW section's `selected_traces`, so the
    translate at release had nothing to act on and moved nothing, silently;
  * `pointerRelease` cleared `temp_hide` on the section then on screen, not the
    one the drag came off, so the source section kept the dragged traces hidden;
  * a temp-hidden trace is left out of `traces_in_view`
    (`TraceLayer.generateTraceLayer`), and `getTrace` hit-tests against
    `traces_in_view`, so on returning to that section the traces were invisible
    AND unclickable until it was reloaded from disk. Work that looks deleted.

The fix ends the drag when the field changes under it, restores the traces on
the section they came off, and says so. Two routes, one per test below:
`endPendingEvents` catches it as the section changes, which covers every route
through `MainWindow.changeSection`; the check in `pointerRelease` is the
invariant behind that, for the callers that reach `FieldWidget.changeSection`
directly (`moveTo`, from the 3D scene).

What is deliberately NOT here: dropping the traces onto the new section, which
is the feature #108 asks for. That needs a decision about what the gesture
should mean (a move across sections is data leaving one section for another, and
the wheel makes it reachable by accident), and it is queued behind that
question. These tests pin the half that needs no decision: the drag never
evaporates in silence.

Driven against a real `MainWindow`, a real `FieldWidget` and a real
`TraceLayer`, over a writable copy of the fixture series.
"""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

from test_lasso_ends_on_tool_change_and_pinch import (
    FakeGestureEvent, FakePinch, _add_square,
)

pytestmark = pytest.mark.gui

# An object on sections 52-56 of the fixture series. 52 is the section the
# window opens on.
OBJ = "d03p14"
NEXT_SECTION = 53

CANCELLED = (
    "The traces you were dragging were put back.\n"
    "A drag has to end on the section it started on."
)


class FakeMouseEvent:
    """The accessors the pointer handlers read off a mouse event.

    A stub rather than a `QMouseEvent`: the constructor these handlers were
    written against is deprecated in PySide6 6.5.2 and building one adds a
    warning per call for no gain.
    """

    def __init__(self, x, y):
        self._x = x
        self._y = y

    def x(self):
        return self._x

    def y(self):
        return self._y

    def modifiers(self):
        from PySide6.QtCore import Qt

        return Qt.NoModifier


@pytest.fixture
def field_notices(monkeypatch):
    """Record what `notify` would have shown from the field widget modules.

    Both copies: `field_widget_5_mouse` raises the cancellation, and
    `field_widget_2_trace` raises the lock refusal. Each module does
    `from ... import notify`, binding the function in its own namespace, so
    patching the helper at its source would miss both.

    Required, not merely convenient: offscreen, `notify` falls through to a
    console branch ending in `input()`, which raises `EOFError` under pytest's
    capture and hangs under `-s`.
    """
    from PyReconstruct.modules.gui.main import (
        field_widget_2_trace,
        field_widget_5_mouse,
    )

    notices = []
    for module in (field_widget_2_trace, field_widget_5_mouse):
        monkeypatch.setattr(
            module, "notify", lambda message, *a, **kw: notices.append(message)
        )
    return notices


def _visible_trace(field):
    """Return a trace of OBJ that is currently drawn in the field.

    Picked out of `traces_in_view` rather than by index, so the visibility
    assertions below are about the drag and not about where the window happens
    to be looking.
    """
    field.generateView(update=False)
    for trace in field.section_layer.traces_in_view:
        if trace.name == OBJ:
            return trace
    pytest.fail(f"no trace of {OBJ} is in view on section {field.section.n}")


def _start_drag(field, trace):
    """Press on `trace` and move, exactly as a user starts a drag.

    Returns the pixel point pressed. The trace is selected first because that is
    what makes `pointerMove` read the gesture as a move rather than a lasso, and
    because it is what the user has just done.
    """
    field.section.selected_traces.clear()
    field.section.addSelectedTrace(trace)
    assert field.section.selected_traces == [trace]

    pix_x, pix_y = field.section_layer.traceToPix(trace)[0]

    field.lclick = True
    field.single_click = True
    field.pointerPress(FakeMouseEvent(pix_x, pix_y))
    assert field.selected_trace is trace, "the press did not land on the trace"

    # past the single-click window, which is what tells `pointerMove` this is a
    # drag and not a click
    field.single_click = False
    field.click_time = 0
    field.pointerMove(FakeMouseEvent(pix_x + 30, pix_y + 20))

    # asserted in terms that hold before the fix as well, so that a test built
    # on this helper fails on its own subject rather than in here
    assert field.is_moving_trace is True
    assert trace in field.section.temp_hide

    return pix_x, pix_y


def test_dragged_traces_leave_the_view_while_carried(main_window, main_window_dialogs, field_notices):
    """The premise, stated once: a carried trace is hidden and unclickable.

    Not the bug. This is the mechanism the bug rode on, and every visibility
    assertion below depends on it being true.
    """
    field = main_window.field
    trace = _visible_trace(field)

    _start_drag(field, trace)

    field.generateView(update=False)
    assert trace not in field.section_layer.traces_in_view
    assert field_notices == []


def test_paging_a_section_mid_drag_ends_the_drag_and_says_so(
    main_window, main_window_dialogs, field_notices
):
    """The reported gesture. Paging with the button held must not go silent."""
    window = main_window
    field = window.field
    source = field.section
    assert source.n == 52

    trace = _visible_trace(field)
    points_before = [tuple(p) for p in trace.points]
    _start_drag(field, trace)

    # page a section the way the wheel does: MainWindow.changeSection, which
    # calls endPendingEvents first
    window.changeSection(NEXT_SECTION)
    assert field.section.n == NEXT_SECTION

    # the user was told rather than left guessing
    assert field_notices == [CANCELLED]

    # the traces came back on the section they came off
    assert source.temp_hide == []
    assert [tuple(p) for p in trace.points] == points_before
    assert trace in source.contours[OBJ].getTraces()

    # and the drag is over
    assert field.is_moving_trace is False
    assert field.moving_section is None

    # and the release that follows is a no-op rather than a second surprise
    field.pointerRelease(FakeMouseEvent(400, 300))
    assert [tuple(p) for p in trace.points] == points_before
    assert field_notices == [CANCELLED]


def test_the_source_section_is_drawable_again_after_paging_mid_drag(
    main_window, main_window_dialogs, field_notices
):
    """Come back to the section dragged from: the traces are still there.

    This is the half that read as deleted work. `temp_hide` is not persisted, so
    nothing was ever lost on disk, but the section stays cached as `b_section`
    and `changeSection` reuses that object rather than reloading it, so the
    stale `temp_hide` survived the round trip.
    """
    window = main_window
    field = window.field
    source = field.section

    trace = _visible_trace(field)
    _start_drag(field, trace)

    window.changeSection(NEXT_SECTION)
    window.changeSection(52)

    assert field.section is source, "section 52 was reloaded; the premise changed"
    assert trace in field.section_layer.traces_in_view
    assert field.section_layer.getTrace(
        *field.section_layer.traceToPix(trace)[0]
    ) == (trace, "trace")


def test_release_after_a_direct_section_change_restores_rather_than_commits(
    main_window, main_window_dialogs, field_notices
):
    """The invariant at the commit, for the callers that skip endPendingEvents.

    `FieldWidget.changeSection` on its own, which is what `moveTo` from the 3D
    scene calls. The release is the first code to notice, and it must refuse
    there rather than translate a selection that belongs to another section.
    """
    field = main_window.field
    source = field.section

    trace = _visible_trace(field)
    points_before = [tuple(p) for p in trace.points]
    _start_drag(field, trace)

    field.changeSection(NEXT_SECTION)          # no endPendingEvents on this path
    assert field.is_moving_trace is True       # the drag is still live
    assert field.section.n == NEXT_SECTION

    landed = field.section
    landed_before = {
        name: [[tuple(p) for p in t.points] for t in contour.getTraces()]
        for name, contour in landed.contours.items()
    }

    field.pointerRelease(FakeMouseEvent(400, 300))

    assert field_notices == [CANCELLED]
    assert field.is_moving_trace is False

    # nothing moved, on either section
    assert [tuple(p) for p in trace.points] == points_before
    assert source.temp_hide == []
    assert {
        name: [[tuple(p) for p in t.points] for t in contour.getTraces()]
        for name, contour in landed.contours.items()
    } == landed_before


def test_a_drag_that_stays_on_one_section_still_moves_the_traces(
    main_window, main_window_dialogs, field_notices
):
    """The guardrail. The ordinary drag is untouched by any of the above."""
    field = main_window.field
    trace = _visible_trace(field)
    points_before = [tuple(p) for p in trace.points]

    pix_x, pix_y = _start_drag(field, trace)
    field.pointerRelease(FakeMouseEvent(pix_x + 30, pix_y + 20))

    assert [tuple(p) for p in trace.points] != points_before
    assert field.is_moving_trace is False
    assert field.section.temp_hide == []
    assert field_notices == []
    assert trace in field.section_layer.traces_in_view


# A Pointer lasso held while its section changes. The real events of a user, on
# two sections that both have a trace called "ringed" inside CORNERS.

CORNERS = [(100, 100), (200, 100), (200, 200), (100, 200)]


def _mouse(field, kind, xy, held=True, modifiers=Qt.NoModifier):
    """Send one real mouse event to the field, with the left button down or up."""
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    pos = QPointF(*xy)
    QApplication.sendEvent(field, QMouseEvent(
        kind, pos, QPointF(field.mapToGlobal(pos)), button,
        Qt.LeftButton if held else Qt.NoButton, modifiers,
    ))


def _press(field, xy, *moves):
    _mouse(field, QEvent.MouseButtonPress, xy)
    if moves:
        field.click_time = 0  # past the time of a click
    for move in moves:
        _mouse(field, QEvent.MouseMove, move)


def _release(field, xy):
    _mouse(field, QEvent.MouseButtonRelease, xy, held=False)


def _key(window, key, modifiers=Qt.NoModifier):
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    QTest.keyClick(window.field, key, modifiers)


def _wheel(window):
    pos = QPointF(window.field.geometry().center())
    QApplication.sendEvent(window, QWheelEvent(
        pos, QPointF(window.mapToGlobal(pos)), QPoint(0, 0), QPoint(0, 120),
        Qt.LeftButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    ))


# what a user can do with the button still down
CHANGES = {
    "wheel": _wheel,
    "page up": lambda window: _key(window, Qt.Key_PageUp),
    "page down": lambda window: _key(window, Qt.Key_PageDown),
    "typed in": lambda window: _key(window, Qt.Key_G, Qt.ControlModifier),
    "from a list": lambda window: window.changeSection(NEXT_SECTION),
    "flicker": lambda window: _key(window, Qt.Key_Slash),
    "undo": lambda window: _key(window, Qt.Key_Z, Qt.ControlModifier),
    "redo": lambda window: _key(window, Qt.Key_Y, Qt.ControlModifier),
    "reload": lambda window: window.field.reload(),
}
SAME_SECTION = ("undo", "redo", "reload")


@pytest.fixture
def two_sections(main_window, monkeypatch, local_series_settings):
    """The window, with a trace in CORNERS on section 52 and its neighbors."""
    window, field = main_window, main_window.field
    local_series_settings(window)
    window.show()
    window.usepointer_act.trigger()
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *a, **kw: (str(NEXT_SECTION), True)
    )
    for n in (51, NEXT_SECTION, 52):
        window.changeSection(n)
        _add_square(field, "ringed", 140, 140, 160, 160)
        field.saveState()
    # a step to undo, and one to redo
    for color in ((1, 2, 3), (4, 5, 6)):
        field.section.editTraceAttributes(
            [field.section.contours["ringed"][0]], None, color, None, None
        )
        field.saveState()
    window.undo()
    field.section.save()
    return window


def _counts(window):
    """The traces of the field's two sections."""
    field = window.field
    return {s.n: len(s.tracesAsList()) for s in (field.section, field.b_section)}


def _nothing_happened(window):
    """No lasso is left and nothing is selected, so Delete removes nothing."""
    field = window.field
    assert (field.current_trace, field.is_selecting_traces) == ([], False)
    assert field.mouse_boundary_timer is None
    assert field.section.selected_traces == field.b_section.selected_traces == []
    before = _counts(window)
    _key(window, Qt.Key_Delete)
    assert _counts(window) == before


def _next_lasso_works(window):
    """The next lasso takes the trace in it, with only its own points, and
    Delete removes that one."""
    field = window.field
    own = [(130, 130), (170, 130), (170, 170), (130, 170)]
    _press(field, own[0], *own)
    assert set(field.current_trace) == set(own)
    _release(field, own[-1])
    assert [t.name for t in field.section.selected_traces] == ["ringed"]
    before = len(field.section.tracesAsList())
    _key(window, Qt.Key_Delete)
    assert len(field.section.tracesAsList()) == before - 1


@pytest.mark.parametrize("change", CHANGES)
def test_a_lasso_ends_with_its_section(two_sections, field_notices, change):
    window, field = two_sections, two_sections.field
    first = field.section
    _press(field, CORNERS[0], *CORNERS)
    timer = field.mouse_boundary_timer
    assert field.is_selecting_traces and timer.isActive()

    CHANGES[change](window)
    assert (field.section.n == 52) == (change in SAME_SECTION)
    # the outline is gone at once, and the moves to come start no other
    assert field.current_trace == [] and not timer.isActive()
    for xy in CORNERS:
        _mouse(field, QEvent.MouseMove, xy)
    assert field.current_trace == []
    _release(field, CORNERS[-1])

    assert first.selected_traces == []
    _nothing_happened(window)
    _next_lasso_works(window)
    assert field_notices == []


@pytest.mark.parametrize("shape", ["trace", "rect"])
@pytest.mark.parametrize("change", ["wheel", "undo", "reload"])
@pytest.mark.parametrize("before", ["an empty press", "small moves", "a drag"])
def test_an_older_press_starts_no_lasso(
    two_sections, field_notices, monkeypatch, before, change, shape
):
    """A press from before the change goes around nothing after it, neither
    with more moves nor with the release alone."""
    window, field = two_sections, two_sections.field
    window.series.setOption("pointer", [shape, "inc"])
    monkeypatch.setattr(field, "max_click_time", 1000)  # a click till told otherwise
    if before == "a drag":
        field.selectTrace(field.section.contours["ringed"][0])
        _press(field, (140, 140), (150, 150))
    else:
        _press(field, (138, 138))
        for xy in ((139, 139), (142, 142)) if before == "small moves" else ():
            _mouse(field, QEvent.MouseMove, xy)
    assert field.is_moving_trace == (before == "a drag")
    assert not field.is_selecting_traces

    CHANGES[change](window)
    monkeypatch.setattr(field, "max_click_time", 0)
    for end in ((134, 134), (180, 180)):
        _mouse(field, QEvent.MouseMove, end)
        assert not field.is_selecting_traces and field.current_trace == []
    _release(field, (181, 181))

    if before == "a drag":  # put back, and still selected on its own section
        field.b_section.selected_traces = []
    _nothing_happened(window)
    window.series.setOption("pointer", ["trace", "inc"])
    _next_lasso_works(window)


@pytest.mark.parametrize("then", ["nothing", "focus mode", "hide and show", "pinch"])
def test_a_press_held_away_and_back_still_ends_like_any_other(
    two_sections, monkeypatch, then
):
    """It clicks on its own section, unless something that ends a press comes
    between: then the release neither selects, deselects nor splits."""
    window, field = two_sections, two_sections.field
    monkeypatch.setattr(field, "max_click_time", 1000)
    on_selection = then in ("focus mode", "hide and show")
    if on_selection:
        field.selectTrace(field.section.contours["ringed"][0])
    _press(field, (140, 140))
    _key(window, Qt.Key_PageUp)
    _key(window, Qt.Key_PageDown)
    assert field.section.n == 52

    if then == "focus mode":
        _key(window, Qt.Key_X)
        assert field.focus_mode
    elif then == "hide and show":
        for hidden in (True, False):
            _key(window, Qt.Key_H)
            assert field.hide_trace_layer == hidden
    elif then == "pinch":
        for state in ("GestureStarted", "GestureUpdated", "GestureFinished"):
            field.gestureEvent(FakeGestureEvent(
                FakePinch(getattr(Qt.GestureState, state), 140, 140, 1.0)
            ))
    _mouse(
        field, QEvent.MouseButtonRelease, (140, 140), held=False,
        modifiers=Qt.ControlModifier if then == "focus mode" else Qt.NoModifier,
    )
    selected = [t.name for t in field.section.selected_traces]
    assert selected == ([] if then == "pinch" else ["ringed"])
    assert "ringed_split" not in field.section.contours


@pytest.mark.parametrize("change", ["undo", "reload"])
def test_a_shift_press_still_ends_whole(two_sections, monkeypatch, change):
    """Its release is no click either."""
    window, field = two_sections, two_sections.field
    monkeypatch.setattr(field, "max_click_time", 1000)
    _mouse(field, QEvent.MouseButtonPress, (140, 140), modifiers=Qt.ShiftModifier)
    assert field.outside_drag and field.selected_trace
    CHANGES[change](window)
    _release(field, (140, 140))
    assert field.section.selected_traces == []


def test_delete_takes_the_selection_while_a_press_is_held(two_sections, monkeypatch):
    """Small moves before the change don't make Delete think of a line."""
    window, field = two_sections, two_sections.field
    window.changeSection(NEXT_SECTION)
    field.selectTrace(field.section.contours["ringed"][0])
    window.changeSection(52)
    monkeypatch.setattr(field, "max_click_time", 1000)
    _press(field, (100, 100))
    for xy in ((101, 100), (102, 100)):
        _mouse(field, QEvent.MouseMove, xy)

    window.flickerSections()
    assert [t.name for t in field.section.selected_traces] == ["ringed"]
    before = len(field.section.tracesAsList())
    _key(window, Qt.Key_Delete)
    assert len(field.section.tracesAsList()) == before - 1


@pytest.mark.parametrize("shape", ["trace", "rect"])
@pytest.mark.parametrize("meanwhile", ["nothing", "Pointer again", "palette"])
def test_a_lasso_on_one_section_still_selects(two_sections, shape, meanwhile):
    window, field = two_sections, two_sections.field
    window.series.setOption("pointer", [shape, "exc"])
    _press(field, CORNERS[0], *CORNERS[:3])
    points = list(field.current_trace)

    if meanwhile == "Pointer again":
        _key(window, Qt.Key_P)
    elif meanwhile == "palette":
        window.changeTracingTrace(window.series.palette_traces["palette1"][1])
    assert field.current_trace == points and field.is_selecting_traces
    if shape == "trace":
        _mouse(field, QEvent.MouseMove, CORNERS[3])
    _release(field, CORNERS[3] if shape == "trace" else CORNERS[2])

    assert [t.name for t in field.section.selected_traces] == ["ringed"]
    assert field.mouse_boundary_timer is None


def _alone_on_52(window):
    """A trace on section 52 whose object has none on the next ones."""
    _add_square(window.field, "alone", 240, 140, 260, 160)
    window.field.saveState()
    return window.field.section.contours["alone"][0]


@pytest.mark.parametrize("name", ["ringed", "alone"])
@pytest.mark.parametrize("change", [c for c in CHANGES if c not in ("undo", "redo")])
def test_a_click_held_over_a_change_selects_nothing_unseen(
    two_sections, monkeypatch, change, name
):
    window, field = two_sections, two_sections.field
    monkeypatch.setattr(field, "max_click_time", 1000)
    first, trace = field.section, _alone_on_52(window)
    if name == "ringed":
        trace = first.contours["ringed"][0]
    at = tuple(field.section_layer.traceToPix(trace)[0])
    _press(field, at)
    assert field.selected_trace is trace
    CHANGES[change](window)
    _release(field, at)

    assert first.selected_traces == field.section.selected_traces == []
    before = len(first.tracesAsList()), len(field.section.tracesAsList())
    _key(window, Qt.Key_Delete)
    assert (len(first.tracesAsList()), len(field.section.tracesAsList())) == before


@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("click", ["split", "add"])
def test_a_focus_edit_held_over_a_change(two_sections, monkeypatch, back, click):
    """It edits the trace on its own section, and nothing on another."""
    window, field = two_sections, two_sections.field
    monkeypatch.setattr(field, "max_click_time", 1000)
    first, alone = field.section, _alone_on_52(window)
    field.selectTrace(alone if click == "split" else first.contours["ringed"][0])
    _key(window, Qt.Key_X)
    assert field.focus_mode
    at = tuple(field.section_layer.traceToPix(alone)[0])
    _press(field, at)
    _key(window, Qt.Key_PageUp)
    if back:
        _key(window, Qt.Key_PageDown)
    other = field.b_section if back else field.section
    before = {name: len(c) for name, c in other.contours.items() if len(c)}
    _mouse(field, QEvent.MouseButtonRelease, at, held=False, modifiers=Qt.ControlModifier)

    after = {name: len(c) for name, c in other.contours.items() if len(c)}
    assert after == before
    renamed = not first.contours["alone"].getTraces()
    assert renamed == back
    if back:
        assert len(first.contours["alone_split" if click == "split" else "ringed"]) == (
            1 if click == "split" else 2
        )


def test_a_drag_whose_change_is_refused_goes_on(two_sections, monkeypatch):
    """It follows the mouse, and the release drops the trace there."""
    window, field = two_sections, two_sections.field
    trace = field.section.contours["ringed"][0]
    points = list(trace.points)
    field.selectTrace(trace)
    _press(field, (140, 140), (150, 150))
    with monkeypatch.context() as patch:
        patch.setattr(window, "_series_transition", True)
        field.changeSection(NEXT_SECTION)
    assert field.section.n == 52 and field.is_moving_trace

    drawn = []
    with monkeypatch.context() as patch:
        patch.setattr(field, "update", lambda *a: drawn.append(a))
        _mouse(field, QEvent.MouseMove, (170, 165))
    assert drawn
    _release(field, (170, 165))
    assert trace.points != points and not field.section.temp_hide


SIDE = Qt.MouseButton.XButton1


def _side(field, kind, xy, left=True):
    """Press or let go of a side button, with the left one down or up."""
    buttons = Qt.LeftButton if left else Qt.NoButton
    if kind == QEvent.MouseButtonPress:
        buttons |= SIDE
    pos = QPointF(*xy)
    QApplication.sendEvent(field, QMouseEvent(
        kind, pos, QPointF(field.mapToGlobal(pos)), SIDE, buttons, Qt.NoModifier,
    ))


@pytest.mark.parametrize("first_up", ["left", "side"])
@pytest.mark.parametrize("order", ["side, wheel", "wheel, side", "side, wheel, wheel"])
def test_a_side_button_leaves_no_pan_at_the_edge(two_sections, order, first_up):
    window, field = two_sections, two_sections.field
    _press(field, CORNERS[0], *CORNERS)
    timer = field.mouse_boundary_timer
    for step in order.split(", "):
        if step == "side":
            _side(field, QEvent.MouseButtonPress, CORNERS[-1])
        else:
            _wheel(window)
    if first_up == "side":
        _side(field, QEvent.MouseButtonRelease, CORNERS[-1])
        _release(field, CORNERS[-1])
    else:
        pos = QPointF(*CORNERS[-1])
        QApplication.sendEvent(field, QMouseEvent(
            QEvent.MouseButtonRelease, pos, QPointF(field.mapToGlobal(pos)),
            Qt.LeftButton, SIDE, Qt.NoModifier,
        ))
        _side(field, QEvent.MouseButtonRelease, CORNERS[-1], left=False)
    assert not timer.isActive()
    _nothing_happened(window)


@pytest.mark.parametrize("tool", [
    "lasso", "drag", "Closed Trace", "Open Trace", "Knife", "Stamp", "ROI mode",
])
def test_a_side_button_does_not_touch_a_drag(two_sections, field_notices, tool):
    """What the left button draws or carries goes on from where it was."""
    window, field = two_sections, two_sections.field
    window.series.setOption("trace_mode", "scribble")
    if tool == "ROI mode":  # its button can be off the palette
        from PyReconstruct.modules.gui.main.field_widget_5_mouse import ROI_BOX
        field.setMouseMode(ROI_BOX)
    elif tool not in ("lasso", "drag"):
        window.mouse_palette.activateModeButton(tool)
    start = CORNERS[0]
    if tool == "drag":
        field.selectTrace(field.section.contours["ringed"][0])
        start = (140, 140)
    _press(field, start, *CORNERS)

    def state():
        return (
            list(field.current_trace), field.clicked_x, field.clicked_y,
            field.is_selecting_traces, field.is_moving_trace, field.is_drawing_rad,
            field.roi_box_drag_start, field.roi_box_drag_end,
            len(field.section.temp_hide), field.isSingleClicking(),
        )

    before = state()
    assert (field.roi_box_drag_start is not None) == (tool == "ROI mode")
    _side(field, QEvent.MouseButtonPress, (180, 190))
    _side(field, QEvent.MouseButtonRelease, (180, 190))
    assert state() == before
    _release(field, CORNERS[-1])
    if tool == "lasso":
        assert [t.name for t in field.section.selected_traces] == ["ringed"]
    assert field.section.temp_hide == [] and field.mouse_boundary_timer is None


@pytest.mark.parametrize("held", [True, False], ids=["both held", "right alone"])
def test_a_right_press_does_not_end_a_trace_drag(two_sections, monkeypatch, held):
    """A tablet can report its barrel button alone. No menu opens, and the
    release drops the trace where it is."""
    window, field = two_sections, two_sections.field
    menus = []
    monkeypatch.setattr(window.field_menu, "exec", lambda *a: menus.append(a))
    trace = field.section.contours["ringed"][0]
    points = list(trace.points)
    field.selectTrace(trace)
    _press(field, (140, 140), (160, 155))
    pos = QPointF(160, 155)
    for kind, down in (
        (QEvent.MouseButtonPress, Qt.RightButton), (QEvent.MouseButtonRelease, Qt.NoButton),
    ):
        QApplication.sendEvent(field, QMouseEvent(
            kind, pos, QPointF(field.mapToGlobal(pos)), Qt.RightButton,
            down | Qt.LeftButton if held or not down else down, Qt.NoModifier,
        ))
    _mouse(field, QEvent.MouseMove, (170, 165))
    _release(field, (170, 165))
    assert menus == [] and field.section.temp_hide == [] and not field.is_moving_trace
    assert trace.points != points


@pytest.mark.parametrize("then", ["a click", "a lasso"])
def test_a_press_after_a_lost_release_starts_clean(two_sections, then):
    """A dialog opened with the button down can take the release with it."""
    window, field = two_sections, two_sections.field
    _press(field, CORNERS[0], *CORNERS)
    _mouse(field, QEvent.MouseMove, (300, 300), held=False)
    if then == "a lasso":
        _next_lasso_works(window)
    else:
        _press(field, CORNERS[0])
        _release(field, CORNERS[0])
        assert field.section.selected_traces == [] == field.current_trace
    assert field.mouse_boundary_timer is None


@pytest.mark.parametrize("tool", ["Closed Trace", "Open Trace", "Ztool"])
def test_a_series_opened_in_a_line_stops_the_pan_at_the_edge(two_sections, tool):
    """And leaves none of its points."""
    window, field = two_sections, two_sections.field
    window.series.setOption("trace_mode", "poly")
    window.mouse_palette.activateModeButton(tool)
    for xy in CORNERS[:2]:
        _press(field, xy)
        _release(field, xy)
    timer = field.mouse_boundary_timer
    assert field.is_line_tracing and timer.isActive() and len(field.current_trace) == 2

    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    assert not timer.isActive() and field.mouse_boundary_timer is None
    assert field.current_trace == []


def test_a_series_opened_in_a_lasso_stops_the_pan_at_the_edge(two_sections):
    window, field = two_sections, two_sections.field
    _press(field, CORNERS[0], *CORNERS)
    timer = field.mouse_boundary_timer
    assert timer.isActive()

    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)

    assert not timer.isActive() and field.mouse_boundary_timer is None
    _release(field, CORNERS[-1])
    assert (field.current_trace, field.section.selected_traces) == ([], [])
