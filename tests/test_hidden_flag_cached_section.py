"""Hiding flags keeps a hidden flag still on the section the field holds back.

The field keeps the section it last left as its B section. Choosing No flags
(or Only unresolved flags) in the palette's flag dialog used to clear the
selected flags on the displayed section only, and the same choice in
Options cleared none. A selected flag stayed selected while hidden: on the
held section after paging back to it, or (from Options) on the displayed
one, an arrow key moved it with the visible selection, and Save kept the
move. Both dialogs now deselect flags on both sections.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: pointer clicks select, and the real Page Up, Page Down and
arrow keys move. The palette's flag dialog is answered by clicking its radio
button and its OK button. The Options path runs `allOptions` with
`QDialog.exec` replaced: the replacement clicks the radio in the Options
window and calls its `accept`, as OK does. Whether the flag is shown is read
from what the trace layer draws (`TraceLayer._drawFlag`), and the saved .jser
is read back from disk and reopened.
"""
import json

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QRadioButton

from PyReconstruct.modules.backend.view.trace_layer import TraceLayer
from PyReconstruct.modules.datatypes import Flag, Trace, Ztrace
from PyReconstruct.modules.gui.dialog import QuickDialog
from test_section_steps_draw_last import wait_for_draw

pytestmark = pytest.mark.gui

TRACE = "hiddenFlagTrace"
FLAG = "hiddenFlag"
ZTRACE = "hiddenFlagZ"
RADIO = {"none": "No flags", "unresolved": "Only unresolved flags", "all": "All flags"}

# the real QuickDialog.get, before the main_window fixture replaces it
_REAL_GET = QuickDialog.get


@pytest.fixture
def drawn(monkeypatch):
    """The flag names each trace layer drew in its last render."""
    renders = {}
    generate = TraceLayer.generateTraceLayer
    draw = TraceLayer._drawFlag

    def generate_traced(self, *args, **kwargs):
        renders[self] = []
        return generate(self, *args, **kwargs)

    def draw_traced(self, pixmap, flag, *args, **kwargs):
        renders[self].append(flag.name)
        return draw(self, pixmap, flag, *args, **kwargs)

    monkeypatch.setattr(TraceLayer, "generateTraceLayer", generate_traced)
    monkeypatch.setattr(TraceLayer, "_drawFlag", draw_traced)
    return renders


def _key(key):
    """A key press on the widget with the keyboard focus, as a user's."""
    target = QApplication.focusWidget()
    QTest.keyClick(target, key)
    QApplication.processEvents()
    wait_for_draw()  # a page key draws once the keys stop


def _click(field, xy):
    p = field.section_layer.pointToPix(xy, qpoint=True)
    assert field.rect().contains(p)
    QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, p)
    QApplication.processEvents()


def _choose_flags(window, monkeypatch, shown, dialog="palette"):
    """Open the flag dialog, click the radio for `shown`, press OK.

    dialog: "palette" (the palette's flag button) or "options" (Options...).
    """
    if dialog == "options":
        def run(d):
            if hasattr(d, "all_widgets"):   # the Options window itself
                widget = d.all_widgets["show_flags"]
                radio = next(r for r in widget.findChildren(QRadioButton)
                             if r.text() == RADIO[shown])
                radio.click()
                d.accept()
                return d.result()
            return QDialog.Accepted
        with monkeypatch.context() as patch:
            patch.setattr(QDialog, "exec", run)
            window.allOptions()
        window.activateWindow()
        window.field.setFocus()
        QApplication.processEvents()
        assert window.series.getOption("show_flags") == shown
        return

    def answer():
        dialog = QApplication.activeModalWidget()
        try:
            radio = next(r for r in dialog.findChildren(QRadioButton)
                         if r.text() == RADIO[shown])
            radio.click()
            ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
            QTest.mouseClick(ok, Qt.LeftButton)
        except Exception:
            dialog.reject()
            raise

    with monkeypatch.context() as patch:
        patch.setattr(QuickDialog, "get", staticmethod(_REAL_GET))
        QTimer.singleShot(0, answer)
        window.mouse_palette.modifyFlag()
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    assert window.series.getOption("show_flags") == shown


def _setup(window, settings, control):
    """A visible trace, a resolved flag and a z-trace point on one section,
    with the flag and the control (the trace or the z-trace point) selected
    by pointer clicks."""
    field = window.field
    series = window.series
    n = field.section.n
    settings.setOption("show_flags", "all")
    settings.setOption("show_ztraces", True)
    series.setAttr(TRACE, "locked", False)
    trace = Trace(TRACE, (255, 0, 0), True)
    trace.points = [(2, 3), (3, 3), (3, 4), (2, 4)]
    field.section.addTrace(trace, log_event=False)
    # resolved, so that Only unresolved flags hides it too
    flag = Flag(FLAG, 3, 7, n, (255, 255, 0), resolved=True)
    field.section.addFlag(flag, log_event=False)
    series.ztraces[ZTRACE] = Ztrace(ZTRACE, (0, 0, 255), [(4.0, 6.0, n)])
    field.section.deselectAllTraces()
    field.saveState()

    window.activateWindow()
    window.mouse_palette.activateModeButton("Pointer")
    field.setFocus()
    QApplication.processEvents()
    x, y = field.section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()

    _click(field, (3, 7))
    _click(field, (2, 3) if control == "trace" else (4, 6))
    assert [f.name for f in field.section.selected_flags] == [FLAG]
    if control == "trace":
        assert [t.name for t in field.section.selected_traces] == [TRACE]
    else:
        assert [z.name for z, _ in field.section.selected_ztraces] == [ZTRACE]
    return n, trace, flag


def _save_and_read(window, n):
    """Save, then read the flag, trace and z-trace point from the saved file,
    and from a reopen of it.

    The file is read after the reopen: with the local store on, Save keeps the
    edits in the store and closing the series writes them to the .jser."""
    assert window.saveToJser(notify=False) != "cancel"
    jser_fp = window.series.jser_fp
    window.openSeries(jser_fp=jser_fp, query_prev=False)
    QApplication.processEvents()
    with open(jser_fp, "rb") as f:
        doc = json.loads(f.read())
    reopened = window.series
    section = reopened.loadSection(n)
    (flag,) = [f for f in section.flags if f.name == FLAG]
    (trace,) = [t for t in section.tracesAsList() if t.name == TRACE]
    (zpoint,) = reopened.ztraces[ZTRACE].points
    return doc, (round(flag.x, 4), round(trace.points[0][0], 4), round(zpoint[0], 4))


def _file_flag_x(doc, n):
    """The flag's x in section n of the saved .jser, read without the app's
    reader. A flag row is [id, name, x, y, ...]."""
    rows = [row for row in doc["sections"][n]["flags"] if row[1] == FLAG]
    assert len(rows) == 1, rows
    return rows[0][2]


CONTROLS = {
    # control: (key, expected trace x, expected z-trace point x)
    "trace": (Qt.Key_Right, 2.1, 4.0),
    "ztrace": (Qt.Key_Left, 2.0, 3.9),
}


@pytest.mark.parametrize("shown", ["none", "unresolved"])
@pytest.mark.parametrize("control", ["trace", "ztrace"])
@pytest.mark.parametrize("where", ["held", "displayed"])
@pytest.mark.parametrize("dialog", ["palette", "options"])
def test_a_hidden_flag_does_not_move(
    main_window, local_series_settings, monkeypatch, drawn,
    shown, control, where, dialog
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _setup(window, settings, control)
    # the flag is on the screen before it is hidden
    assert FLAG in drawn[field.section_layer]

    if where == "held":
        _key(Qt.Key_PageUp)
        assert field.section.n != n and field.b_section.n == n
    drawn.clear()   # only renders from the choice on count below
    _choose_flags(window, monkeypatch, shown, dialog)
    if where == "held":
        _key(Qt.Key_PageDown)
    assert field.section.n == n
    # section n was drawn again after the choice, without the flag
    assert field.section_layer in drawn
    assert FLAG not in drawn[field.section_layer]
    assert field.section.selected_flags == []

    key, trace_x, z_x = CONTROLS[control]
    _key(key)

    doc, (flag_x, saved_trace_x, saved_z_x) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert flag_x == pytest.approx(3)
    assert saved_trace_x == pytest.approx(trace_x)
    assert saved_z_x == pytest.approx(z_x)


@pytest.mark.parametrize("where", ["held", "displayed"])
def test_a_visible_selection_still_moves(
    main_window, local_series_settings, monkeypatch, where
):
    """Control: with All flags the flag and trace stay selectable and move."""
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _setup(window, settings, "trace")
    if where == "held":
        _key(Qt.Key_PageUp)
        _key(Qt.Key_PageDown)
    else:
        # All flags was already chosen: an unchanged OK keeps the selection
        _choose_flags(window, monkeypatch, "all")
        assert [f.name for f in field.section.selected_flags] == [FLAG]
        assert [t.name for t in field.section.selected_traces] == [TRACE]
    assert field.section.n == n

    # select again, as a user does after a visibility change
    field.section.deselectAllTraces()
    _click(field, (3, 7))
    _click(field, (2, 3))
    _key(Qt.Key_Right)

    doc, (flag_x, trace_x, z_x) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3.1)
    assert flag_x == pytest.approx(3.1)
    assert trace_x == pytest.approx(2.1)
    assert z_x == pytest.approx(4.0)
