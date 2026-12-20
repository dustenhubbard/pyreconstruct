"""Page Up, Page Down and wheel steps that queue up draw only the last section.

Drawing a section takes long enough that keys and wheel notches queue up
behind it. Each one used to change the section and draw it in full, so a held
key or a fast wheel left the view seconds behind the last input. Now steps
are kept, and a zero timer makes them in order once the queued input is read:
each is the same section change as before, and only the last section is
drawn. Any other input queued behind the steps (a key, a click, an edit, a
menu command, Close, an open) makes them first, so it acts on the section
moved to. While a trace is dragged or an alignment recorded, each step moves
and draws at once, as before.

Driven against a real `MainWindow` on the fixture series, with the real
Page Up and Page Down shortcuts and wheel events sent over the field. Input
sent with no event loop pass between stands for input that queued.
"""
import shutil

import pytest
from PySide6.QtCore import QEvent, QMetaObject, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Trace, Transform
from PyReconstruct.modules.gui.main.field_widget_5_mouse import OPENTRACE
from test_drag_across_sections import _visible_trace, field_notices  # noqa: F401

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


def keys(window, key, count):
    """Press key count times with no event loop pass between, as queued keys."""
    target = QApplication.focusWidget()
    assert target is window.field
    for _ in range(count):
        QTest.keyClick(target, key)


def wheel(window, notches):
    """Queue mouse wheel notches over the field.

    `QTest.wheelEvent` runs the event loop after each event, so it cannot
    queue them; posted events are all read before a zero timer fires.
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
    QApplication.processEvents()
    QApplication.processEvents()


def select_a_trace(window):
    section = window.field.section
    count = len(section.tracesAsList())
    section.selected_traces = [section.tracesAsList()[0]]
    return count


def traces_saved(window, section_num):
    return len(window.series.loadSection(section_num).tracesAsList())


def settle(window, qtbot, section):
    qtbot.waitUntil(lambda: window.series.current_section == section, timeout=2000)
    QApplication.processEvents()


def test_queued_page_up_keys_draw_only_the_last_section(window, qtbot):
    keys(window, Qt.Key_PageUp, 5)
    settle(window, qtbot, START + 5)
    assert window.changes == [START + n for n in range(1, 6)]
    assert window.drawn == [START + 5]


def test_queued_page_down_keys_draw_only_the_last_section(window, qtbot):
    keys(window, Qt.Key_PageDown, 4)
    settle(window, qtbot, START - 4)
    assert window.changes == [START - n for n in range(1, 5)]
    assert window.drawn == [START - 4]


def test_queued_wheel_notches_draw_only_the_last_section(window, qtbot):
    wheel(window, [1, 1, 1, 1, 1, 1])
    settle(window, qtbot, START + 6)
    assert window.changes == [START + n for n in range(1, 7)]
    assert window.drawn == [START + 6]


def test_queued_wheel_and_keys_add_up(window, qtbot):
    # posted, so the keys queue behind the notches in the order sent
    wheel(window, [1, 1, -1])
    post_keys(window, Qt.Key_PageUp, Qt.Key_PageUp)
    settle(window, qtbot, START + 3)
    assert window.changes == [START + 1, START + 2, START + 1, START + 2, START + 3]
    assert window.drawn == [START + 3]


def test_each_step_waits_for_the_last_change(window, qtbot):
    """Steps with an event loop pass between move one at a time, as before."""
    for n in (1, 2, 3):
        keys(window, Qt.Key_PageUp, 1)
        settle(window, qtbot, START + n)
    assert window.changes == [START + 1, START + 2, START + 3]
    assert window.drawn == [START + 1, START + 2, START + 3]


def test_steps_past_the_last_section_stop_there_before_coming_back(window, qtbot):
    last = max(window.series.sections)
    window.changeSection(last)
    window.changes.clear()
    window.drawn.clear()
    keys(window, Qt.Key_PageUp, 3)
    keys(window, Qt.Key_PageDown, 2)
    settle(window, qtbot, last - 2)
    assert window.changes == [last - 1, last - 2]
    assert window.drawn == [last - 2]


def test_steps_back_to_the_start_visit_each_section_and_draw_the_start(window, qtbot):
    keys(window, Qt.Key_PageUp, 2)
    keys(window, Qt.Key_PageDown, 2)
    qtbot.wait(50)
    assert window.series.current_section == START
    assert window.changes == [START + 1, START + 2, START + 1, START]
    assert window.drawn == [START]


def test_a_change_from_elsewhere_drops_queued_steps(window, qtbot):
    keys(window, Qt.Key_PageUp, 3)
    window.changeSection(10)
    qtbot.wait(50)
    assert window.series.current_section == 10
    assert window.changes == [10]
    assert window.drawn == [10]


def test_delete_queued_behind_a_wheel_notch_keeps_the_section_left(window, qtbot):
    count = select_a_trace(window)
    wheel(window, [1])
    post_keys(window, Qt.Key_Delete)
    run_queue()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count


def test_delete_queued_behind_page_up_keeps_the_section_left(window, qtbot):
    count = select_a_trace(window)
    post_keys(window, Qt.Key_PageUp, Qt.Key_Delete)
    run_queue()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count


def test_undo_after_a_queued_step_acts_on_the_section_moved_to(window, qtbot):
    count = select_a_trace(window)
    QTest.keyClick(window.field, Qt.Key_Delete)
    assert len(window.field.section.tracesAsList()) == count - 1
    keys(window, Qt.Key_PageUp, 1)
    window.undo()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count - 1


def test_palette_arrow_counts_from_a_queued_step(window, qtbot):
    wheel(window, [1])
    post_call(window.mouse_palette.up_bttn, "click")
    run_queue()
    assert window.series.current_section == START + 2


def test_flicker_after_a_queued_step_returns_to_the_section_left(window, qtbot):
    wheel(window, [1])
    post_call(window.flicker_act, "trigger")
    run_queue()
    assert window.series.current_section == START


def test_closing_with_a_queued_step_moves_first_and_closes_cleanly(window, qtbot):
    window.series.modified = window.series.unsaved_series_data = False
    with qtbot.captureExceptions() as errors:
        wheel(window, [1])
        post_call(window, "close")
        run_queue()
    assert errors == []
    assert window.series.closed
    assert window.series.current_section == START + 1


def test_a_step_during_an_open_or_quit_changes_nothing_as_before(window, qtbot):
    with window.seriesTransition():
        window.nextsection_act.trigger()
    run_queue()
    assert window.series.current_section == START


def test_a_series_opened_behind_a_queued_step_opens_where_it_was(
        window, qtbot, series_jser):
    other_jser = series_jser.with_name("other.jser")
    shutil.copy(series_jser, other_jser)
    other = type(window.series).openJser(str(other_jser))
    window.nextsection_act.trigger()
    window.openSeries(series_obj=other, query_prev=False)
    run_queue()
    assert window.series is other
    assert other.current_section == START


def test_keypad_page_up_keys_join_like_page_up(window, qtbot):
    post_keys(window, *[Qt.Key_PageUp] * 4, modifiers=Qt.KeypadModifier)
    run_queue()
    settle(window, qtbot, START + 4)
    assert window.changes == [START + n for n in range(1, 5)]
    assert window.drawn == [START + 4]


def test_a_delete_command_queued_behind_a_step_keeps_the_section_left(window, qtbot):
    count = select_a_trace(window)
    wheel(window, [1])
    post_call(window.delete_act, "trigger")
    run_queue()
    assert window.series.current_section == START + 1
    assert traces_saved(window, START) == count


def test_a_wheel_notch_during_a_trace_drag_cancels_the_drag_as_before(
        window, field_notices):  # noqa: F811
    field = window.field
    trace = _visible_trace(field)
    field.section.addSelectedTrace(trace)
    before = list(trace.points)
    start = QPointF(*field.section_layer.traceToPix(trace)[0])
    end = start + QPointF(40, 30)

    def mouse(kind, pos, button, held):
        return QMouseEvent(kind, pos, QPointF(field.mapToGlobal(pos)),
                           button, held, Qt.NoModifier)

    QApplication.sendEvent(field, mouse(QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton))
    QApplication.sendEvent(field, mouse(QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton))
    assert field.is_moving_trace
    wheel(window, [1])
    QApplication.postEvent(field, mouse(QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton))
    run_queue()
    assert window.series.current_section == START + 1
    assert len(field_notices) == 1
    saved = window.series.loadSection(START).contours[trace.name].getTraces()
    assert any(t.points == before for t in saved)


def test_wheel_steps_while_recording_an_alignment_shift_each_section(window, qtbot):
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
    wheel(window, [1, 1])
    run_queue()
    assert window.series.current_section == START + 2
    window.endpt_act.trigger()
    window.saveAllData()
    for n in (START + 1, START + 2):
        assert window.series.loadSection(n).tform.equals(shift * before[n])


def test_two_page_downs_back_to_a_selection_left_then_delete_keep_its_traces(window, qtbot):
    count = select_a_trace(window)
    window.changeSection(START + 2)
    assert not window.field.section.selected_traces
    keys(window, Qt.Key_PageDown, 2)
    QTest.keyClick(window.field, Qt.Key_Delete)
    QApplication.processEvents()
    assert window.series.current_section == START
    window.saveAllData()
    assert traces_saved(window, START) == count


def test_a_paste_command_queued_behind_a_step_lands_on_the_section_moved_to(window, qtbot):
    count, after = traces_saved(window, START), traces_saved(window, START + 1)
    select_a_trace(window)
    window.field.copy()
    window.field.section.selected_traces = []
    window.checkActions()
    assert window.paste_act.isEnabled()
    wheel(window, [1])
    post_call(window.paste_act, "trigger")
    run_queue()
    assert window.series.current_section == START + 1
    window.saveAllData()
    assert traces_saved(window, START) == count
    assert traces_saved(window, START + 1) == after + 1


def test_steps_out_and_back_with_a_line_open_end_the_line_as_before(window, qtbot):
    field = window.field
    window.series.setOption("trace_mode", "poly")
    field.setMouseMode(OPENTRACE)
    field.tracing_trace = Trace("openline", (255, 0, 255))
    for x, y in [(120, 120), (200, 150), (270, 110)]:
        QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    assert len(field.current_trace) == 3
    keys(window, Qt.Key_PageUp, 1)
    keys(window, Qt.Key_PageDown, 1)
    QApplication.processEvents()
    assert window.series.current_section == START
    assert not field.current_trace
    window.saveAllData()
    assert "openline" in window.series.loadSection(START).contours


def test_flicker_after_two_queued_steps_returns_to_the_section_passed(window, qtbot):
    wheel(window, [1, 1])
    post_call(window.flicker_act, "trigger")
    run_queue()
    assert window.series.current_section == START + 1


def test_an_object_list_row_left_behind_two_queued_steps_is_not_deleted(window, qtbot):
    field = window.field
    trace = field.section.tracesAsList()[0]
    window.series.setAttr(trace.name, "locked", False)
    field.selectTrace(trace)
    window.selectedobjectlist_act.trigger()
    table = field.table_manager.tables["object"][-1]
    table.table.setFocus()
    QApplication.processEvents()
    table.table.selectRow(0)
    assert table.getSelected() == [trace.name]
    # out and back: the section passed has nothing selected, so the row goes
    window.nextsection_act.trigger()
    window.prevsection_act.trigger()
    run_queue()
    assert window.series.current_section == START
    assert not table.getSelected()
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Delete)
    QApplication.processEvents()
    window.saveAllData()
    assert trace.name in window.series.loadSection(START).contours


def test_a_nudge_queued_behind_a_step_moves_the_section_moved_to(window, qtbot):
    field = window.field
    field.profile_adjustments["alignment", window.series.alignment] = window.series.alignment
    field.section.align_locked = False
    other = window.series.loadSection(START + 1)
    other.align_locked = False
    other.save()
    before = [window.series.loadSection(n).tform for n in (START, START + 1)]
    right = next(a for a in window.actions() if a.shortcut().toString() == "Right")
    wheel(window, [1])
    post_call(right, "trigger")
    run_queue()
    assert window.series.current_section == START + 1
    window.saveAllData()
    after = [window.series.loadSection(n).tform for n in (START, START + 1)]
    assert after[0].equals(before[0])
    assert not after[1].equals(before[1])


def test_undo_from_code_behind_a_step_back_to_its_history_takes_it_back(window, qtbot):
    count = select_a_trace(window)
    QTest.keyClick(window.field, Qt.Key_Delete)
    assert window.undo_act.isEnabled()
    window.changeSection(START + 1)
    QApplication.processEvents()
    assert not window.undo_act.isEnabled()
    window.prevsection_act.trigger()
    window.undo_act.trigger()
    run_queue()
    assert window.series.current_section == START
    window.saveAllData()
    assert traces_saved(window, START) == count


def test_undo_from_code_behind_a_step_to_no_history_does_nothing(window, qtbot):
    count = traces_saved(window, START + 1)
    window.nextsection_act.trigger()
    window.undo_act.trigger()
    window.redo_act.trigger()
    run_queue()
    assert window.series.current_section == START + 1
    assert not window.undo_act.isEnabled() and not window.redo_act.isEnabled()
    window.saveAllData()
    assert traces_saved(window, START + 1) == count


def test_a_save_from_code_behind_a_step_saves_the_section_moved_to(window, qtbot, tmp_path):
    from PyReconstruct.modules.datatypes import Series

    wheel(window, [1])
    QApplication.sendPostedEvents(window, QEvent.Wheel)
    assert window.saveToJser() != "cancel"
    assert window.series.current_section == START + 1
    path = tmp_path / "check.jser"
    shutil.copyfile(window.series.jser_fp, path)
    with Series.openJser(str(path)) as saved:
        assert saved.current_section == START + 1


def test_a_step_past_the_first_section_leaves_undo_and_redo_off(window, qtbot):
    window.changeSection(0)
    QApplication.processEvents()
    assert not window.undo_act.isEnabled() and not window.redo_act.isEnabled()
    keys(window, Qt.Key_PageDown, 1)
    run_queue()
    assert window.series.current_section == 0
    assert not window.undo_act.isEnabled() and not window.redo_act.isEnabled()
