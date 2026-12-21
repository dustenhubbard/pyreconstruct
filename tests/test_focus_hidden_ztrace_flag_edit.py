"""In focus mode a click never selects a z-trace point, and a right-click never
edits a flag, that the field is not drawing.

Focus mode (X) draws no z-traces and no flags. A click at a hidden z-trace
point's spot still selected the point, and the next arrow key moved it with
the focused traces: Save kept the move. A right-click at a hidden flag's spot
still opened the flag's edit dialog, which could resolve or rename it. Both
now follow the field's rule for what it draws.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: pointer clicks select, the real X and arrow keys act, and
the saved .jser is read back from disk and reopened.
"""
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

import test_hidden_flag_cached_section as cached
from test_hidden_flag_cached_section import (
    FLAG, TRACE, ZTRACE, _click, _file_flag_x, _key, _save_and_read, _setup,
)

# the flags each trace layer drew in its last render
drawn = cached.drawn

pytestmark = pytest.mark.gui


def _right_click(window, xy):
    """Right-click at `xy`. Any dialog or menu that opens is recorded, and a
    flag dialog is answered by checking Resolved and pressing OK, as a user
    changing the flag does. Returns what opened."""
    field = window.field
    opened = []

    def answer():
        dialog = QApplication.activeModalWidget()
        popup = QApplication.activePopupWidget()
        if dialog is not None:
            opened.append(type(dialog).__name__)
            try:
                dialog.resolved.click()
                box = dialog.findChild(QDialogButtonBox)
                QTest.mouseClick(box.button(QDialogButtonBox.Ok), Qt.LeftButton)
            except Exception:
                dialog.reject()
        elif popup is not None:
            opened.append("menu")
            popup.close()

    QTimer.singleShot(0, answer)
    p = field.section_layer.pointToPix(xy, qpoint=True)
    QTest.mouseClick(field, Qt.RightButton, Qt.NoModifier, p)
    QApplication.processEvents()
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()
    return opened


def _reopened_flag(window, n):
    (flag,) = [f for f in window.series.loadSection(n).flags if f.name == FLAG]
    return flag


def test_a_focus_click_does_not_select_a_hidden_ztrace_point(
    main_window, local_series_settings, drawn
):
    window = main_window
    field = window.field
    n, trace, flag = _setup(window, local_series_settings(window), "trace")

    _key(Qt.Key_X)
    assert field.focus_mode == TRACE
    assert FLAG not in drawn[field.section_layer]

    _click(field, (4, 6))  # the z-trace point's spot
    selected = list(field.section.selected_ztraces)
    _key(Qt.Key_Right)  # moves the focused trace only

    doc, (flag_x, trace_x, z_x) = _save_and_read(window, n)
    print("saved flag, trace, z x:", (flag_x, trace_x, z_x))
    assert _file_flag_x(doc, n) == 3
    assert (flag_x, trace_x, z_x) == (3, 2.1, 4.0)
    assert selected == []


def test_a_drawn_ztrace_point_still_selects_and_moves(
    main_window, local_series_settings
):
    window = main_window
    field = window.field
    n, trace, flag = _setup(window, local_series_settings(window), "ztrace")
    _click(field, (3, 7))  # deselect the flag; the z-trace point stays
    assert [z.name for z, _ in field.section.selected_ztraces] == [ZTRACE]

    _key(Qt.Key_Right)
    doc, xyz = _save_and_read(window, n)
    assert xyz == (3, 2, 4.1)


@pytest.mark.parametrize("hidden_by", ["focus", "show_flags"])
def test_a_right_click_does_not_edit_a_hidden_flag(
    main_window, local_series_settings, drawn, hidden_by
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _setup(window, settings, "trace")  # flag is resolved
    assert flag.resolved

    if hidden_by == "focus":
        _key(Qt.Key_X)
        assert field.focus_mode == TRACE
    else:
        # Only unresolved flags hides this resolved flag
        settings.setOption("show_flags", "unresolved")
        field.section.selected_flags = []
        field.generateView()
    assert FLAG not in drawn[field.section_layer]

    opened = _right_click(window, (3, 7))
    assert "FlagDialog" not in opened
    assert flag.resolved

    doc, xyz = _save_and_read(window, n)
    assert _reopened_flag(window, n).resolved
    assert xyz[0] == 3


def test_a_drawn_flag_right_click_still_opens_its_dialog(
    main_window, local_series_settings, drawn
):
    window = main_window
    field = window.field
    n, trace, flag = _setup(window, local_series_settings(window), "trace")
    assert FLAG in drawn[field.section_layer]

    opened = _right_click(window, (3, 7))
    assert opened == ["FlagDialog"]
    assert not flag.resolved  # Resolved was unchecked in the dialog

    _save_and_read(window, n)
    assert not _reopened_flag(window, n).resolved


# A press saves the item it hit and the release selects it. Hiding z-traces
# or paging between the two left the release selecting the saved point,
# though the field no longer draws it: the arrow key then moved it unseen
# (for a page, through the new section's transform). "undone" repeats the
# key so the point is drawn again at the release: it still selects and moves.
DURING_PRESS = {
    # case: (keys pressed while the button is held, point drawn at release)
    "hide z-traces": ([Qt.Key_F8], False),
    "page up": ([Qt.Key_PageUp], False),
    "hide and show z-traces": ([Qt.Key_F8, Qt.Key_F8], True),
    "page up and back": ([Qt.Key_PageUp, Qt.Key_PageDown], True),
}


@pytest.mark.parametrize("case", list(DURING_PRESS))
def test_a_release_selects_a_ztrace_point_only_if_still_drawn(
    main_window, local_series_settings, case
):
    window = main_window
    field = window.field
    keys, drawn_at_release = DURING_PRESS[case]
    n, trace, flag = _setup(window, local_series_settings(window), "trace")
    # Show z-traces has no default key; F8 is a test binding to the action
    window.toggleztraces_act.setShortcut("F8")
    field.section.deselectAllTraces()
    field.generateView(generate_image=False)

    p = field.section_layer.pointToPix((4, 6), qpoint=True)  # the point
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, p)
    for key in keys:
        _key(key)
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, p)
    QApplication.processEvents()
    selected = [(z.name, z.points[i][2]) for z, i in field.section.selected_ztraces]
    on, shown = field.section.n, window.series.getOption("show_ztraces")
    if selected:
        _key(Qt.Key_Right)  # moves what is selected
    if on != n:
        _key(Qt.Key_PageDown)

    doc, (flag_x, trace_x, z_x) = _save_and_read(window, n)
    print("release", case, (on, shown), selected, "saved x:", z_x)
    file_x = doc["series"]["ztraces"][ZTRACE]["points"][0][0]
    if drawn_at_release:
        assert (on, shown) == (n, True)
        assert selected == [(ZTRACE, n)]
        assert (file_x, z_x) == (4.1, 4.1)
    else:
        assert selected == []
        assert (file_x, z_x) == (4.0, 4.0)
