"""Page Up, Page Down and wheel steps that queue up draw only the last section.

Drawing a section takes long enough that keys and wheel notches queue up
behind it. Each one used to change the section and draw it in full, so a held
key or a fast wheel left the view seconds behind the last input. Each step
still changes the section at once, all of it but the drawing; one short timer
draws once the steps stop for a moment, or after the longest wait in a burst
that goes on. Any other key, a click, a drop, a pan or a zoom draws first. While a trace is dragged or an alignment recorded, each
step draws at once, as before.

Driven against a real `MainWindow` on the fixture series, with the real
Page Up and Page Down shortcuts and wheel events sent over the field. Input
sent with no event loop pass between stands for input that queued.
"""
import json
import time

import pytest
from PySide6.QtCore import QEvent, QMetaObject, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Transform
from test_drag_across_sections import _visible_trace, field_notices  # noqa: F401
from test_lasso_ends_on_tool_change_and_pinch import _add_square

pytestmark = pytest.mark.gui

START = 52  # the fixture series opens here, with sections 0 to 197


@pytest.fixture
def window(main_window, qtbot, local_series_settings):
    local_series_settings(main_window)
    main_window.show()
    qtbot.waitExposed(main_window)
    main_window.field.setFocus()
    QApplication.processEvents()
    assert main_window.series.current_section == START
    changes, drawn = [], []
    real = main_window.changeSection
    real_view = main_window.field.generateView

    def counted(section_num=None, save=True):
        changes.append(section_num)
        return real(section_num, save)

    def drawing(*args, **kwargs):
        drawn.append(main_window.field.section.n)
        return real_view(*args, **kwargs)

    main_window.changeSection = counted
    main_window.field.generateView = drawing
    main_window.changes = changes
    main_window.drawn = drawn
    return main_window


@pytest.fixture
def long_waits(window, monkeypatch):
    """Longer waits before a draw, so a slow computer can't run them out.

    They are multiplied: a wait of zero stays zero and still fails the test.
    """
    for wait in ("DRAW_QUIET_MS", "DRAW_MAX_WAIT"):
        monkeypatch.setattr(type(window), wait, getattr(window, wait) * 50)


def keys(window, key, count):
    """Press key count times with no event loop pass between, as queued keys."""
    target = QApplication.focusWidget()
    assert target is window.field
    for _ in range(count):
        QTest.keyClick(target, key)


def wheel(window, notches):
    """Queue mouse wheel notches over the field.

    `QTest.wheelEvent` runs the event loop after each event, so it cannot
    queue them; posted events are all read before a timer fires.
    """
    pos = QPointF(window.field.geometry().center())
    for n in notches:
        QApplication.postEvent(window, QWheelEvent(
            pos, QPointF(window.mapToGlobal(pos)), QPoint(0, 0), QPoint(0, 120 * n),
            Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        ))


def post_keys(window, *keys_, modifiers=Qt.NoModifier):
    """Queue key presses on the field, as the OS queue holds them."""
    for key in keys_:
        for kind in (QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.postEvent(window.field, QKeyEvent(kind, key, modifiers))


def post_call(obj, slot):
    """Queue a click or a menu command behind the input already queued."""
    assert QMetaObject.invokeMethod(obj, slot, Qt.QueuedConnection)


def run_queue():
    """Read the queued input, then wait for any draw it left waiting."""
    QApplication.processEvents()
    QApplication.processEvents()
    wait_for_draw()


def wait_for_draw():
    """Wait for a draw a section step left waiting, as a user would."""
    deadline = time.monotonic() + 5
    for widget in QApplication.topLevelWidgets():
        timer = getattr(widget, "_draw_timer", None)
        while timer is not None and timer.isActive():
            assert time.monotonic() < deadline
            QTest.qWait(10)


def select_a_trace(window):
    section = window.field.section
    count = len(section.tracesAsList())
    section.selected_traces = [section.tracesAsList()[0]]
    return count


def traces_saved(window, section_num):
    return len(window.series.loadSection(section_num).tracesAsList())


def mouse(field, kind, pos, button, held):
    return QMouseEvent(kind, pos, QPointF(field.mapToGlobal(pos)),
                       button, held, Qt.NoModifier)


# -- one draw for the steps that queued ------------------------------------

def test_queued_page_up_keys_draw_only_the_last_section(window):
    keys(window, Qt.Key_PageUp, 5)
    # each step changed the section at once
    assert window.series.current_section == START + 5
    assert window.changes == [START + n for n in range(1, 6)]
    assert window.drawn == []
    run_queue()
    assert window.drawn == [START + 5]
    assert not window.field.view_stale


def test_queued_page_down_keys_draw_only_the_last_section(window):
    keys(window, Qt.Key_PageDown, 4)
    run_queue()
    assert window.changes == [START - n for n in range(1, 5)]
    assert window.drawn == [START - 4]


def test_queued_wheel_notches_draw_only_the_last_section(window):
    wheel(window, [1, 1, 1, 1, 1, 1])
    run_queue()
    assert window.series.current_section == START + 6
    assert window.changes == [START + n for n in range(1, 7)]
    assert window.drawn == [START + 6]


def test_queued_wheel_and_keys_add_up(window):
    wheel(window, [1, 1, -1])
    post_keys(window, Qt.Key_PageUp, Qt.Key_PageUp)
    run_queue()
    assert window.changes == [START + 1, START + 2, START + 1, START + 2, START + 3]
    assert window.drawn == [START + 3]


def test_keypad_page_up_keys_join_like_page_up(window):
    post_keys(window, *[Qt.Key_PageUp] * 4, modifiers=Qt.KeypadModifier)
    run_queue()
    assert window.changes == [START + n for n in range(1, 5)]
    assert window.drawn == [START + 4]


def test_steps_a_moment_apart_still_draw_only_the_last_section(window, long_waits):
    # on macOS the OS hands a held key's presses over one event loop pass
    # apart, so a timer that fired on the first free pass drew each of them
    for _ in range(3):
        keys(window, Qt.Key_PageUp, 1)
        QApplication.processEvents()
    assert window.drawn == []
    run_queue()
    assert window.drawn == [START + 3]


def test_a_burst_that_goes_on_still_draws_on_the_way(window, long_waits, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.main.main_window.monotonic", lambda: clock[0])
    keys(window, Qt.Key_PageUp, 1)
    clock[0] += window.DRAW_MAX_WAIT
    keys(window, Qt.Key_PageUp, 1)
    # the longest wait is up: the draw comes before any more steps
    QApplication.processEvents()
    assert window.drawn == [START + 2]
    keys(window, Qt.Key_PageUp, 1)
    QApplication.processEvents()
    assert window.drawn == [START + 2]
    run_queue()
    assert window.drawn == [START + 2, START + 3]


def test_each_step_with_time_between_draws_its_section(window):
    for n in (1, 2, 3):
        keys(window, Qt.Key_PageUp, 1)
        run_queue()
    assert window.changes == [START + 1, START + 2, START + 3]
    assert window.drawn == [START + 1, START + 2, START + 3]


def test_steps_past_the_last_section_stop_there_before_coming_back(window):
    last = max(window.series.sections)
    window.changeSection(last)
    window.changes.clear()
    window.drawn.clear()
    keys(window, Qt.Key_PageUp, 3)
    keys(window, Qt.Key_PageDown, 2)
    run_queue()
    assert window.changes == [last - 1, last - 2]
    assert window.drawn == [last - 2]


def test_steps_back_to_the_start_draw_the_start(window):
    keys(window, Qt.Key_PageUp, 2)
    keys(window, Qt.Key_PageDown, 2)
    run_queue()
    assert window.series.current_section == START
    assert window.changes == [START + 1, START + 2, START + 1, START]
    assert window.drawn == [START]


def test_a_change_from_elsewhere_draws_at_once(window):
    keys(window, Qt.Key_PageUp, 3)
    window.changeSection(10)
    assert window.drawn == [10]
    run_queue()
    assert window.drawn == [10]


def test_the_next_image_is_read_ahead_once_after_the_draw(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window.field, "readAheadImage", calls.append)
    keys(window, Qt.Key_PageUp, 3)
    assert calls == []
    run_queue()
    assert calls == [1]


# -- the gap between the change and the draw -------------------------------

def test_a_click_behind_a_step_finds_the_section_moved_to_drawn(window):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    seen = []
    real_press = field.mousePressEvent

    def press(event):
        seen.append((field.view_stale, list(window.drawn)))
        return real_press(event)

    field.mousePressEvent = press
    pos = QPointF(5, 5)
    QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton))
    assert window.drawn == [START + 1]
    assert not field.view_stale
    if seen:  # PySide calls an override set on the instance
        assert seen == [(False, [START + 1])]
    QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonRelease, pos, Qt.LeftButton, Qt.NoButton))
    run_queue()
    assert window.drawn == [START + 1]


def test_another_key_behind_a_step_draws_first(window):
    keys(window, Qt.Key_PageUp, 2)
    QTest.keyClick(window.field, Qt.Key_Escape)
    assert window.drawn == [START + 2]
    run_queue()
    assert window.drawn == [START + 2]


def paint_text(field):
    pixmap = QPixmap(field.size())
    painter = QPainter(pixmap)
    try:
        field.paintText(painter)
    finally:
        painter.end()


def test_a_paint_before_the_draw_picks_no_trace_off_the_old_picture(window, monkeypatch):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    picks = []
    layer = field.section_layer
    real_pick = layer.getTrace
    monkeypatch.setattr(layer, "getTrace", lambda *a: picks.append(a) or real_pick(*a))
    # the screen still shows the section left: nothing on it is named
    paint_text(field)
    assert picks == []
    run_queue()
    # drawn: a paint names what is under the mouse again
    picks.clear()
    paint_text(field)
    assert len(picks) == 1


def test_the_layer_converts_points_before_the_draw(window):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    layer = field.section_layer
    # an edge pan while tracing and a knife cut read these before any draw
    assert layer.scaling == field.scaling
    assert tuple(layer.pixmap_dim) == tuple(field.pixmap_dim)
    trace = field.section.tracesAsList()[0]
    assert layer.traceToPix(trace)


def test_a_label_overlay_reads_the_section_moved_to_before_the_draw(window, monkeypatch):
    class Overlay:
        section = None

        def generateZarrLayer(self, section, *args):
            self.section = section
            return None

        def getID(self, *args):
            return None

    overlay = Overlay()
    monkeypatch.setattr(window.field, "zarr_layer", overlay)
    keys(window, Qt.Key_PageUp, 1)
    assert window.field.view_stale
    # Shuffle colors reads the labels present on the overlay's section
    assert overlay.section is window.field.section


def test_save_view_after_a_step_exports_the_section_moved_to(window):
    keys(window, Qt.Key_PageUp, 1)
    window.saveFieldView()
    assert window.drawn == [START + 1]
    assert not window.field.view_stale


def test_the_input_filter_goes_once_the_section_is_drawn(window, monkeypatch):
    keys(window, Qt.Key_PageUp, 1)
    run_queue()
    assert window.drawn == [START + 1]
    asked = []
    monkeypatch.setattr(window, "drawPending", lambda: asked.append(1))
    QTest.keyClick(window.field, Qt.Key_Escape)
    QTest.mouseClick(window.field, Qt.LeftButton, pos=QPoint(5, 5))
    assert asked == []


def test_a_zoom_behind_a_step_starts_from_the_section_moved_to(window):
    keys(window, Qt.Key_PageUp, 1)
    window.field.panzoomPress(10, 10)
    assert window.drawn == [START + 1]
    assert not window.field.view_stale


def test_a_draw_asked_without_the_image_after_a_step_draws_it_all(window, monkeypatch):
    asked = []
    layer_draw = type(window.field.section_layer).generateView

    def spy(self, *args, **kwargs):
        asked.append((kwargs["generate_image"], kwargs["generate_traces"]))
        return layer_draw(self, *args, **kwargs)

    monkeypatch.setattr(type(window.field.section_layer), "generateView", spy)
    keys(window, Qt.Key_PageUp, 1)
    window.field.generateView(generate_image=False, generate_traces=False)
    assert asked == [(True, True)]
    assert not window.field.view_stale


def test_undo_and_redo_follow_each_step_at_once(window):
    select_a_trace(window)
    QTest.keyClick(window.field, Qt.Key_Delete)
    assert window.undo_act.isEnabled()
    keys(window, Qt.Key_PageUp, 1)
    # the section moved to has no history: Undo is off before the draw
    assert not window.undo_act.isEnabled()
    keys(window, Qt.Key_PageDown, 1)
    assert window.undo_act.isEnabled()


def test_a_step_past_the_first_section_leaves_undo_and_redo_off(window):
    first = min(window.series.sections)
    window.changeSection(first)
    assert not window.undo_act.isEnabled()
    keys(window, Qt.Key_PageDown, 1)
    assert not window.undo_act.isEnabled()
    assert not window.redo_act.isEnabled()


def test_delete_queued_behind_a_wheel_notch_keeps_the_section_left(window):
    count = select_a_trace(window)
    wheel(window, [1])
    post_keys(window, Qt.Key_Delete)
    run_queue()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count


def test_a_delete_command_queued_behind_a_step_keeps_the_section_left(window):
    count = select_a_trace(window)
    wheel(window, [1])
    post_call(window.delete_act, "trigger")
    run_queue()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count


def test_undo_after_a_step_acts_on_the_section_moved_to(window):
    count = select_a_trace(window)
    QTest.keyClick(window.field, Qt.Key_Delete)
    keys(window, Qt.Key_PageUp, 1)
    window.undo()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count - 1


def test_palette_arrow_counts_from_a_step(window):
    wheel(window, [1])
    post_call(window.mouse_palette.up_bttn, "click")
    run_queue()
    assert window.series.current_section == START + 2


def test_flicker_after_two_steps_returns_to_the_section_passed(window):
    keys(window, Qt.Key_PageUp, 2)
    window.flicker_act.trigger()
    run_queue()
    assert window.series.current_section == START + 1
    assert window.drawn[-1] == START + 1
    assert not window.field.view_stale


def test_an_edit_from_code_behind_a_step_acts_on_the_section_moved_to(window):
    keys(window, Qt.Key_PageUp, 1)
    select_a_trace(window)
    window.field.makeNegative()
    window.saveAllData()
    negative = [t.negative for t in window.series.loadSection(START).tracesAsList()]
    assert not any(negative)
    negative = [t.negative for t in window.series.loadSection(START + 1).tracesAsList()]
    assert negative.count(True) == 1


def test_a_series_transition_draws_a_waiting_section_after_it(window):
    keys(window, Qt.Key_PageUp, 1)
    with window.seriesTransition():
        window.nextsection_act.trigger()
        run_queue()
        assert window.drawn == []
    run_queue()
    assert window.series.current_section == START + 1
    assert window.drawn == [START + 1]


def test_close_reaches_its_save_prompt_before_a_waiting_draw(window, monkeypatch):
    order = []
    real_view = window.field.generateView
    monkeypatch.setattr(window.field, "generateView",
                        lambda *a, **k: order.append("draw") or real_view(*a, **k))
    monkeypatch.setattr(window, "saveToJser",
                        lambda *a, **k: order.append("prompt") or "cancel")
    keys(window, Qt.Key_PageUp, 1)
    assert window.field.view_stale
    # a draw that raised here (a damaged image or label chunk) used to skip
    # the prompt and close a modified series; Cancel keeps the window
    assert window.close() is False
    assert order == ["prompt"]
    assert window.isVisible()
    run_queue()
    assert order == ["prompt", "draw"]


def test_closing_with_a_waiting_draw_closes_cleanly(window, qtbot):
    window.series.modified = window.series.unsaved_series_data = False
    with qtbot.captureExceptions() as errors:
        wheel(window, [1])
        post_call(window, "close")
        run_queue()
        run_queue()
    assert errors == []
    assert window.series.closed


# -- steps that draw at once, as before ------------------------------------

def test_a_wheel_notch_during_a_trace_drag_cancels_the_drag_as_before(
        window, field_notices):  # noqa: F811
    field = window.field
    trace = _visible_trace(field)
    field.section.addSelectedTrace(trace)
    before = list(trace.points)
    start = QPointF(*field.section_layer.traceToPix(trace)[0])
    end = start + QPointF(40, 30)
    QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton))
    QApplication.sendEvent(field, mouse(field, QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton))
    assert field.is_moving_trace
    wheel(window, [1])
    QApplication.postEvent(field, mouse(field, QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton))
    run_queue()
    assert window.series.current_section == START + 1
    assert len(field_notices) == 1
    saved = window.series.loadSection(START).contours[trace.name].getTraces()
    assert any(t.points == before for t in saved)


def test_wheel_steps_while_recording_an_alignment_draw_each_section(window):
    field = window.field
    field.profile_adjustments["alignment", window.series.alignment] = window.series.alignment
    field.section.align_locked = False
    before = {}
    for n in (START + 1, START + 2):
        section = window.series.loadSection(n)
        section.align_locked = False
        section.save()
        before[n] = section.tform.copy()
    window.startpt_act.trigger()
    assert field.propagate_tform
    shift = Transform([1, 0, 2, 0, 1, 0])
    field.changeTform(shift * field.section.tform)
    window.drawn.clear()
    wheel(window, [1, 1])
    run_queue()
    assert window.series.current_section == START + 2
    assert START + 1 in window.drawn
    window.endpt_act.trigger()
    window.saveAllData()
    for n in (START + 1, START + 2):
        assert window.series.loadSection(n).tform.equals(shift * before[n])


# -- a draw that fails --------------------------------------------------------

def test_a_draw_that_fails_before_a_key_is_reported_and_left_waiting(window, monkeypatch):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale

    def broken(*args, **kwargs):
        raise OSError("damaged image")

    monkeypatch.setattr(field.section_layer, "generateView", broken)
    reported = []
    monkeypatch.setattr("sys.excepthook", lambda *exc: reported.append(exc[0]))
    QTest.keyClick(field, Qt.Key_Escape)
    # the error window shows, as when the draw fails inside the step
    assert reported == [OSError]
    # and the picture is not taken for the section moved to
    assert field.view_stale
    run_queue()
    assert reported == [OSError]


def test_a_new_series_keeps_no_paging_direction_from_the_last(window, monkeypatch):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    calls = []
    monkeypatch.setattr(field, "readAheadImage", calls.append)
    field.createField(window.series)
    assert not field.view_stale
    field.generateView()
    assert calls == []


def test_a_press_whose_draw_fails_is_dropped_so_its_release_holds_nothing(window, monkeypatch):
    field = window.field
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    layer = field.section_layer
    real_draw = layer.generateView
    failures = []

    def broken_once(*args, **kwargs):
        if not failures:
            failures.append(1)
            raise OSError("damaged image")
        return real_draw(*args, **kwargs)

    monkeypatch.setattr(layer, "generateView", broken_once)
    pos = QPointF(field.rect().center())

    def error_window(*exc):
        # the error window's own event loop reads the release first
        QApplication.postEvent(field, mouse(field, QEvent.MouseButtonRelease, pos, Qt.MiddleButton, Qt.NoButton))
        QApplication.processEvents()

    monkeypatch.setattr("sys.excepthook", error_window)
    QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonPress, pos, Qt.MiddleButton, Qt.MiddleButton))
    assert failures == [1]
    assert not field.mclick
    # the very next wheel notch pages
    wheel(window, [1])
    run_queue()
    assert window.series.current_section == START + 2


def free_spot(window, sections):
    """A point of the field where no trace is picked on any of these sections."""
    field = window.field
    free = None
    for n in sections:
        window.changeSection(n)
        layer = field.section_layer
        here = {(x, y) for x in range(60, field.width() - 60, 30)
                for y in range(60, field.height() - 100, 30)
                if layer.getTrace(x, y)[0] is None}
        free = here if free is None else free & here
    assert free
    return min(free)


@pytest.mark.parametrize("release", ["in the error window", "after it"])
def test_a_right_click_cancel_whose_draw_fails_links_no_host(window, monkeypatch, release):
    field = window.field
    x, y = free_spot(window, (START + 1, START))
    window.changeSection(START + 1)
    _add_square(field, "parent", x - 20, y, x + 20, y + 40)
    window.changeSection(START)
    _add_square(field, "child", x - 20, y, x + 20, y + 40)
    window.mouse_palette.activateModeButton("Host")
    field.setFocus()
    pos = QPoint(x, y)  # on both squares' top edge
    QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, pos)
    assert field.hosted_trace.name == "child"
    keys(window, Qt.Key_PageUp, 1)
    assert field.view_stale
    layer = field.section_layer
    real_draw = layer.generateView
    failures = []

    def broken_once(*args, **kwargs):
        if not failures:
            failures.append(1)
            raise OSError("damaged image")
        return real_draw(*args, **kwargs)

    monkeypatch.setattr(layer, "generateView", broken_once)
    right = QPointF(pos)

    def let_go():
        QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonRelease, right, Qt.RightButton, Qt.NoButton))

    shown = []

    def error_window(*exc):
        shown.append(1)
        if release == "in the error window":
            let_go()

    monkeypatch.setattr("sys.excepthook", error_window)
    # a right-click on the parent, to cancel the link
    QApplication.sendEvent(field, mouse(field, QEvent.MouseButtonPress, right, Qt.RightButton, Qt.RightButton))
    if release == "after it":
        let_go()
    run_queue()
    assert shown == [1]
    assert window.series.getObjHosts("child") == []
    # and none in the saved file
    assert window.saveToJser(notify=False) != "cancel"
    jser_fp = window.series.jser_fp
    window.openSeries(jser_fp=jser_fp, query_prev=False)
    QApplication.processEvents()
    with open(jser_fp, "rb") as f:
        doc = json.loads(f.read())
    assert "child" not in doc["series"]["host_tree"]
