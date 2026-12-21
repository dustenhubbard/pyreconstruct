"""Resolving a selected flag in the field under Only unresolved flags deselects it.

With Only unresolved flags showing, a user selects an unresolved flag and a
trace, right-clicks the flag, checks Resolved and presses OK. The flag
disappears from the field. It used to stay selected while hidden, so the next
arrow key moved it with the trace, and Save kept the move. An accepted edit
now drops the flag from the selection when the display hides it; a visible
flag stays selected.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: pointer clicks select, a right-click opens the flag
dialog, its Resolved box and OK or Cancel button are clicked, and the real
Right Arrow moves. Whether the flag is shown is read from what the trace layer
draws, and the saved .jser is read back from disk and reopened.
"""
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

import test_hidden_flag_cached_section as cached
from test_hidden_flag_cached_section import (
    FLAG, _click, _file_flag_x, _key, _save_and_read, _setup,
)

# the flags each trace layer drew in its last render
drawn = cached.drawn

pytestmark = pytest.mark.gui


def _edit_flag(window, button):
    """Right-click the selected flag, check Resolved, press `button`."""
    field = window.field

    def answer():
        dialog = QApplication.activeModalWidget()
        try:
            dialog.resolved.click()
            box = dialog.findChild(QDialogButtonBox)
            QTest.mouseClick(box.button(button), Qt.LeftButton)
        except Exception:
            dialog.reject()
            raise

    QTimer.singleShot(0, answer)
    p = field.section_layer.pointToPix((3, 7), qpoint=True)
    QTest.mouseClick(field, Qt.RightButton, Qt.NoModifier, p)
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()


def _select_unresolved(window, settings, shown):
    """An unresolved flag and a trace, both selected, with `shown` flags."""
    field = window.field
    n, trace, flag = _setup(window, settings, "trace")
    field.section.deselectAllTraces()
    flag.resolved = False
    settings.setOption("show_flags", shown)
    field.saveState()
    field.generateView()
    _click(field, (3, 7))
    _click(field, (2, 3))
    assert field.section.selected_flags == [flag]
    assert field.section.selected_traces == [trace]
    return n, trace, flag


def test_a_flag_resolved_while_hidden_is_deselected(
    main_window, local_series_settings, drawn
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _select_unresolved(window, settings, "unresolved")
    assert FLAG in drawn[field.section_layer]

    drawn.clear()
    _edit_flag(window, QDialogButtonBox.Ok)
    assert flag.resolved
    assert FLAG not in drawn[field.section_layer]
    assert field.section.selected_flags == []
    assert field.section.selected_traces == [trace]

    _key(Qt.Key_Right)
    doc, (flag_x, trace_x, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert flag_x == pytest.approx(3)
    assert trace_x == pytest.approx(2.1)


def test_cancel_keeps_the_selection(main_window, local_series_settings):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _select_unresolved(window, settings, "unresolved")

    _edit_flag(window, QDialogButtonBox.Cancel)
    assert not flag.resolved
    assert field.section.selected_flags == [flag]
    assert field.section.selected_traces == [trace]

    _key(Qt.Key_Right)
    doc, (flag_x, trace_x, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3.1)
    assert flag_x == pytest.approx(3.1)
    assert trace_x == pytest.approx(2.1)


def test_a_flag_resolved_under_all_flags_stays_selected(
    main_window, local_series_settings, drawn
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _select_unresolved(window, settings, "all")

    drawn.clear()
    _edit_flag(window, QDialogButtonBox.Ok)
    assert flag.resolved
    assert FLAG in drawn[field.section_layer]
    assert field.section.selected_flags == [flag]
    assert field.section.selected_traces == [trace]

    _key(Qt.Key_Right)
    doc, (flag_x, trace_x, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3.1)
    assert flag_x == pytest.approx(3.1)
    assert trace_x == pytest.approx(2.1)
