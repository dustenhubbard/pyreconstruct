"""A flag edit pressed on one section and released on another changes nothing.

The flag dialog opens on the release of a right-press on a flag. With Only
unresolved flags showing, a user selects an unresolved flag and a trace,
right-presses the flag, keeps the button down, presses Page Up, releases,
checks Resolved and presses OK. The edit used to change the flag on the first
section while the deselect looked at the section now showing, so the flag
was hidden but still selected there. After Page Down and Right Arrow, Save
kept the hidden flag moved. A flag edit now applies only to a flag on the
section showing: a release on another section opens no dialog and records no
edit, on either section.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series, with separate mouse press and release events, the real
Page Up and Page Down keys and the real Right Arrow. The saved .jser is read
back from disk and reopened.
"""
import json

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

import test_hidden_flag_cached_section as cached
from test_hidden_flag_cached_section import FLAG, TRACE, _key
from test_resolve_hidden_flag import _select_unresolved

# the flags each trace layer drew in its last render
drawn = cached.drawn

pytestmark = pytest.mark.gui


def _answer(button, opened):
    """Check Resolved in the flag dialog, if one opened, and press `button`."""
    def answer():
        dialog = QApplication.activeModalWidget()
        if dialog is None or dialog.windowTitle() != "Flag":
            return
        opened.append(True)
        try:
            dialog.resolved.click()
            box = dialog.findChild(QDialogButtonBox)
            QTest.mouseClick(box.button(button), Qt.LeftButton)
        except Exception:
            dialog.reject()
            raise
    QTimer.singleShot(0, answer)


def _focus(window):
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()


def _saved(window, n):
    """Save, reopen, and read the flag and trace from disk and the reopen."""
    assert window.saveToJser(notify=False) != "cancel"
    path = window.series.jser_fp
    window.openSeries(jser_fp=path, query_prev=False)
    QApplication.processEvents()
    with open(path, "rb") as stream:
        doc = json.load(stream)
    (row,) = [r for r in doc["sections"][n]["flags"] if r[1] == FLAG]
    section = window.series.loadSection(n)
    (flag,) = [f for f in section.flags if f.name == FLAG]
    (trace,) = [t for t in section.tracesAsList() if t.name == TRACE]
    return row, flag, round(trace.points[0][0], 4)


@pytest.mark.parametrize("button", ["ok", "cancel"])
def test_a_flag_edit_released_on_another_section_changes_nothing(
    main_window, local_series_settings, drawn, button
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _select_unresolved(window, settings, "unresolved")
    source = field.section
    states = window.field.series_states
    undo_len = len(states[n].undo_states)

    p = field.section_layer.pointToPix((3, 7), qpoint=True)
    QTest.mousePress(field, Qt.RightButton, Qt.NoModifier, p)
    _key(Qt.Key_PageUp)
    assert field.section is not source and field.b_section is source
    other = field.section.n
    other_len = len(states[other].undo_states)

    opened = []
    _answer(
        QDialogButtonBox.Ok if button == "ok" else QDialogButtonBox.Cancel,
        opened,
    )
    QTest.mouseRelease(field, Qt.RightButton, Qt.NoModifier, p)
    _focus(window)

    resolved = flag.resolved
    undone = (len(states[n].undo_states) - undo_len,
              len(states[other].undo_states) - other_len)

    _key(Qt.Key_PageDown)
    assert field.section is source
    shown = FLAG in drawn[field.section_layer]
    selected = flag in source.selected_flags
    _key(Qt.Key_Right)
    row, saved, trace_x = _saved(window, n)
    assert trace_x == pytest.approx(2.1)
    # what used to fail: a flag hidden from view is never saved moved
    assert shown or row[2] == pytest.approx(3), (
        f"hidden flag saved at x {row[2]}, resolved {row[-1]}, "
        f"selected {selected}"
    )

    # no dialog and no edit, on either section
    assert opened == []
    assert not resolved
    assert undone == (0, 0)
    # so the flag is still shown and selected, and moved with the trace in view
    assert shown and selected
    assert row[-1] is False and not saved.resolved
    assert row[2] == pytest.approx(3.1)
    assert saved.x == pytest.approx(3.1)

def test_a_flag_resolved_on_its_own_section_is_deselected(
    main_window, local_series_settings, drawn
):
    """Control: press and release on one section still edits and deselects."""
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _select_unresolved(window, settings, "unresolved")
    states = field.series_states
    undo_len = len(states[n].undo_states)

    opened = []
    _answer(QDialogButtonBox.Ok, opened)
    p = field.section_layer.pointToPix((3, 7), qpoint=True)
    QTest.mousePress(field, Qt.RightButton, Qt.NoModifier, p)
    QTest.mouseRelease(field, Qt.RightButton, Qt.NoModifier, p)
    _focus(window)

    assert opened == [True]
    assert flag.resolved
    assert len(states[n].undo_states) == undo_len + 1
    assert field.section.selected_flags == []
    assert FLAG not in drawn[field.section_layer]

    _key(Qt.Key_Right)
    row, saved, trace_x = _saved(window, n)
    assert row[-1] is True and saved.resolved
    assert row[2] == pytest.approx(3)
    assert saved.x == pytest.approx(3)
    assert trace_x == pytest.approx(2.1)
