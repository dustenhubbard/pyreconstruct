"""Page Up, Page Down and wheel steps that queue up make one section change.

Loading and drawing a section takes long enough that keys and wheel notches
queue up behind it. Each one used to change the section and draw it in full,
so a held key or a fast wheel left the view seconds behind the last input.
Now a step sets where to go, and a zero timer moves there once the queued
input is read.

Driven against a real `MainWindow` on the fixture series, with the real
Page Up and Page Down shortcuts and wheel events sent over the field. Input
sent with no event loop pass between stands for input that queued.
"""
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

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
    changes = []
    real = main_window.changeSection

    def counted(section_num=None, save=True):
        changes.append(section_num)
        return real(section_num, save)

    main_window.changeSection = counted
    main_window.changes = changes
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


def settle(window, qtbot, section):
    qtbot.waitUntil(lambda: window.series.current_section == section, timeout=2000)
    QApplication.processEvents()


def test_queued_page_up_keys_make_one_change(window, qtbot):
    keys(window, Qt.Key_PageUp, 5)
    settle(window, qtbot, START + 5)
    assert window.changes == [START + 5]


def test_queued_page_down_keys_make_one_change(window, qtbot):
    keys(window, Qt.Key_PageDown, 4)
    settle(window, qtbot, START - 4)
    assert window.changes == [START - 4]


def test_queued_wheel_notches_make_one_change(window, qtbot):
    wheel(window, [1, 1, 1, 1, 1, 1])
    settle(window, qtbot, START + 6)
    assert window.changes == [START + 6]


def test_queued_wheel_and_keys_add_up(window, qtbot):
    wheel(window, [1, 1, -1])
    keys(window, Qt.Key_PageUp, 2)
    settle(window, qtbot, START + 3)
    assert window.changes == [START + 3]


def test_each_step_waits_for_the_last_change(window, qtbot):
    """Steps with an event loop pass between move one at a time, as before."""
    for n in (1, 2, 3):
        keys(window, Qt.Key_PageUp, 1)
        settle(window, qtbot, START + n)
    assert window.changes == [START + 1, START + 2, START + 3]


def test_steps_past_the_last_section_stop_there_before_coming_back(window, qtbot):
    last = max(window.series.sections)
    window.changeSection(last)
    window.changes.clear()
    keys(window, Qt.Key_PageUp, 3)
    keys(window, Qt.Key_PageDown, 2)
    settle(window, qtbot, last - 2)
    assert window.changes == [last - 2]


def test_steps_back_to_the_start_change_nothing(window, qtbot):
    keys(window, Qt.Key_PageUp, 2)
    keys(window, Qt.Key_PageDown, 2)
    qtbot.wait(50)
    assert window.series.current_section == START
    assert window.changes == []


def test_a_change_from_elsewhere_drops_queued_steps(window, qtbot):
    keys(window, Qt.Key_PageUp, 3)
    window.changeSection(10)
    qtbot.wait(50)
    assert window.series.current_section == 10
    assert window.changes == [10]
