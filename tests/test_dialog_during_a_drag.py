"""A dialog that opens while a mouse button is held can take its release.

The drag ends when the dialog opens, and the next click is a fresh one. What is
made with clicks goes on: a line, a z-trace, a host link. The mouse events go in
at the window, where a dialog really blocks them, and the dialogs are real.
"""

import json

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox,
    QProgressDialog,
)

from PyReconstruct.modules.gui.main.field_widget_5_mouse import POINTER, ROI_BOX

import test_drag_across_sections as drags
from test_drag_across_sections import CORNERS, _alone_on_52, _key

two_sections, field_notices = drags.two_sections, drags.field_notices
pytestmark = pytest.mark.gui

getText = QInputDialog.getText  # two_sections replaces it
L, R, M, BACK = Qt.LeftButton, Qt.RightButton, Qt.MiddleButton, Qt.BackButton


class Mouse:
    """The user's mouse, over the main window."""

    def __init__(self, window):
        self.window, self.field = window, window.field

    def _at(self, xy):
        return self.field.mapTo(self.window, QPoint(*xy))

    def press(self, xy, button=L):
        QTest.mousePress(self.window.windowHandle(), button, Qt.NoModifier, self._at(xy))

    def move(self, *points):
        self.field.click_time = 0  # past the time of a click
        for xy in points:
            QTest.mouseMove(self.window.windowHandle(), self._at(xy))
            QApplication.processEvents()

    def release(self, xy, button=L):
        QTest.mouseRelease(self.window.windowHandle(), button, Qt.NoModifier, self._at(xy))

    def click(self, xy, button=L):
        self.press(xy, button)
        self.release(xy, button)


def _while_open(show, during=lambda: None):
    """Show a window, do something with it open, and close it with Escape."""
    seen, over = [], []

    def act():
        top = QApplication.activeModalWidget() or QApplication.activePopupWidget()
        if top is None and not over:  # not open yet
            QTimer.singleShot(10, act)
        if top is None:
            return
        seen.append(top)
        try:
            during()
        finally:
            top.close() if isinstance(top, QProgressDialog) else QTest.keyClick(
                top, Qt.Key_Escape
            )

    QTimer.singleShot(0, act)
    show()
    QApplication.processEvents()
    over.append(1)
    assert len(seen) == 1
    assert QApplication.activeModalWidget() is None


def _go_to_section(window, monkeypatch, during=lambda: None):
    monkeypatch.setattr(QInputDialog, "getText", getText)
    _while_open(lambda: _key(window, Qt.Key_G, Qt.ControlModifier), during)


def _message(window):
    return QMessageBox(
        QMessageBox.Information, "Notice", "A notice", QMessageBox.Ok, window
    ).exec


@pytest.fixture(autouse=True)
def buttons_up(two_sections):
    """A test that fails leaves no button down for the next one."""
    yield
    for button in (L, R, M):
        if QApplication.mouseButtons() & button:
            Mouse(two_sections).release((5, 5), button)


@pytest.fixture
def menus(two_sections, monkeypatch):
    opened = []
    monkeypatch.setattr(two_sections.field_menu, "exec", lambda *a: opened.append(a))
    return opened


@pytest.fixture
def steps(two_sections, monkeypatch):
    """The undo steps made since the fixture."""
    field, made, save = two_sections.field, [], two_sections.field.saveState
    monkeypatch.setattr(field, "saveState", lambda *a, **k: (made.append(1), save(*a, **k)))
    return made


def _drag(window, mouse, end=(176, 155)):
    """Drag the selected trace of CORNERS, and keep the button down."""
    field = window.field
    trace = field.section.contours["ringed"][0]
    field.deselectAllTraces()
    field.selectTrace(trace)
    mouse.press((140, 140))
    mouse.move(end)
    assert field.is_moving_trace and trace in field.section.temp_hide
    return trace


def _pans(window, mouse, button):
    """This button's drag moves the view."""
    before = window.series.window[0]
    mouse.press((120, 220), button)
    mouse.move((150, 220))
    mouse.release((150, 220), button)
    assert window.series.window[0] != before


@pytest.mark.parametrize("seen", [True, False], ids=["let go", "still reported"])
@pytest.mark.parametrize("button", [L, R, M, BACK], ids=lambda b: b.name)
def test_the_click_after_a_dialog_moves_no_dragged_trace(
    two_sections, field_notices, menus, steps, monkeypatch, button, seen
):
    """Qt can go on reporting the left button, when the dialog got its release."""
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    trace = _drag(window, mouse)
    points = list(trace.points)
    _go_to_section(
        window, monkeypatch, lambda: seen and mouse.release((176, 155))
    )

    # back in its place at once, without a click or a move
    assert field.section.temp_hide == [] and trace in field.section_layer.traces_in_view
    assert not field.is_moving_trace and field.section.n == 52

    mouse.click((176, 155), button)
    assert len(menus) == (button == R)
    if button == L:
        # a click selects, and a drag of what is selected moves it
        assert trace.points == points and steps == []
        _drag(window, mouse)
        mouse.release((176, 155))
        assert trace.points != points and len(steps) == 1
        return
    if not seen:
        mouse.release((176, 155))
    _pans(window, mouse, M)

    assert trace.points == points and steps == [] and field_notices == []
    path, xs_ys = window.series.jser_fp, trace.getList(include_name=False)[:2]
    assert window.saveToJser(notify=False) != "cancel"
    window.openSeries(jser_fp=path, query_prev=False)
    with open(path) as file:
        in_file = json.load(file)["sections"][52]["contours"]["ringed"][0]
    reopened = window.series.loadSection(52).contours["ringed"][0]
    assert in_file[:2] == reopened.getList(include_name=False)[:2] == xs_ys


def test_a_dialog_ends_a_lasso_and_its_pan_at_the_edge(
    two_sections, field_notices, monkeypatch
):
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    mouse.press(CORNERS[0])
    mouse.move(*CORNERS, (field.width() - 1, 200))
    timer = field.mouse_boundary_timer
    assert field.is_selecting_traces and timer.isActive()
    _go_to_section(
        window, monkeypatch, lambda: mouse.release((field.width() - 1, 200))
    )

    view = list(window.series.window)
    assert not timer.isActive() and field.mouse_boundary_timer is None
    QTest.qWait(250)
    assert window.series.window == view
    assert field.current_trace == [] == field.section.selected_traces

    mouse.press(CORNERS[0])
    mouse.move(*CORNERS[1:], CORNERS[0])
    assert set(field.current_trace) == set(CORNERS)
    mouse.release(CORNERS[0])
    assert [t.name for t in field.section.selected_traces] == ["ringed"]
    assert field_notices == []


def _windows(window):
    def native():
        dialog = QDialog(window)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)  # as the system's own are
        dialog.exec()

    def progress():
        dialog = QProgressDialog("Working", "Cancel", 0, 9, window)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.show()
        QTest.qWait(50)

    return {
        "message": _message(window),
        "no parent": _message(None),
        "file window": lambda: QFileDialog.getOpenFileName(window),
        "native": native,
        "progress": progress,
    }


@pytest.mark.parametrize("kind", ["message", "no parent", "file window", "native", "progress"])
def test_any_dialog_ends_the_drag_with_no_second_one(
    two_sections, field_notices, steps, kind
):
    """Also one a timer or a worker opens."""
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    trace = _drag(window, mouse)
    points = list(trace.points)
    _while_open(_windows(window)[kind])

    # the button is still down: what comes of it does nothing
    mouse.move((190, 170))
    assert not field.is_moving_trace and field.current_trace == []
    mouse.release((190, 170))
    assert trace.points == points and field.section.temp_hide == []
    assert steps == field_notices == []
    _drag(window, mouse)
    mouse.release((176, 155))
    assert trace.points != points


@pytest.mark.parametrize("kind", ["menu", "not modal"])
def test_a_window_that_blocks_nothing_leaves_the_drag(two_sections, kind):
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    trace = _drag(window, mouse)
    points = list(trace.points)
    if kind == "menu":
        menu = QMenu(window)
        menu.addAction("Something")
        _while_open(lambda: menu.exec(window.mapToGlobal(QPoint(5, 5))))
    else:
        dialog = QDialog(window)
        dialog.show()
        QApplication.processEvents()
        dialog.close()
    assert field.is_moving_trace
    mouse.release((176, 155))
    assert trace.points != points


@pytest.mark.parametrize("held", [False, True], ids=["between clicks", "mid-click"])
@pytest.mark.parametrize("tool", ["Closed Trace", "Open Trace", "Ztool", "Host"])
def test_what_is_made_with_clicks_goes_on(two_sections, monkeypatch, tool, held):
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    _alone_on_52(window)
    window.series.setOption("trace_mode", "poly")
    window.mouse_palette.activateModeButton(tool)
    traces = len(field.section.tracesAsList())
    clicks = [(140, 140)] if tool == "Host" else CORNERS[:3]
    for xy in clicks[:-1]:
        mouse.click(xy)
    mouse.press(clicks[-1])
    if not held or tool == "Host":  # Host takes its trace at the release
        mouse.release(clicks[-1])
    if held and tool == "Host":
        mouse.press((240, 140))
    line, timer = list(field.current_trace), field.mouse_boundary_timer
    assert line
    _while_open(_message(window))
    if held:
        mouse.release(clicks[-1])

    assert field.current_trace == line and field.mouse_boundary_timer is timer
    if tool == "Host":
        mouse.click((240, 140))
        assert window.series.getObjHosts("ringed") == ["alone"]
        return
    mouse.click(CORNERS[3])
    assert len(field.current_trace) == 4
    ztraces = len(window.series.ztraces)
    mouse.click(CORNERS[3], R)
    assert not field.is_line_tracing and field.mouse_boundary_timer is None
    if tool == "Ztool":
        assert len(window.series.ztraces) == ztraces + 1
    else:
        assert len(field.section.tracesAsList()) == traces + 1


@pytest.mark.parametrize("tool", [
    "Closed Trace", "Open Trace", "Knife", "Stamp", "ROI mode", "Pan/Zoom", "middle",
    "Host", "Shift", "flag",
])
def test_a_held_tool_leaves_nothing(two_sections, steps, monkeypatch, tool):
    """Neither the late release nor the next moves finish it."""
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    window.series.setOption("trace_mode", "scribble")
    field.selectTrace(field.section.contours["ringed"][0])
    button, start = L, (140, 140)
    if tool == "middle":
        button = M
    elif tool == "flag":
        button, edited = R, []
        field.edit_flag_event.triggered.connect(lambda: edited.append(1))
        monkeypatch.setattr(field.section_layer, "getTrace", lambda *a: (None, "flag"))
    elif tool != "Shift":
        # the ROI tool's button can be off the palette
        field.setMouseMode(ROI_BOX) if tool == "ROI mode" else (
            window.mouse_palette.activateModeButton(tool))
        assert field.mouse_mode != POINTER
    traces, view = len(field.section.tracesAsList()), list(window.series.window)
    picture = field.field_pixmap.toImage()
    if tool == "Shift":
        QTest.mousePress(
            window.windowHandle(), L, Qt.ShiftModifier, mouse._at(CORNERS[0])
        )
        assert field.outside_drag
    else:
        mouse.press(start, button)
    if tool != "flag":
        mouse.move(*CORNERS[:3])
    drawn = []
    with monkeypatch.context() as patch:
        patch.setattr(field, "update", lambda *a: drawn.append(field.current_trace))
        _while_open(_message(window))
    assert drawn and drawn[-1] == []
    assert not (field.lclick or field.mclick or field.rclick)
    if tool in ("middle", "Pan/Zoom"):
        assert field.field_pixmap.toImage() == picture

    mouse.move((180, 180), (210, 150))
    mouse.release((210, 150), button)
    if tool == "flag":  # nor does the next click open what the first was for
        mouse.click((210, 150))
        assert edited == []
    assert field.current_trace == [] and field.mouse_boundary_timer is None
    assert field.hosted_trace is None
    assert field.roi_box_drag_start is None and not field.roi_box_on
    assert not field.is_panzooming and window.series.window == view
    assert len(field.section.tracesAsList()) == traces and steps == []
    assert len(field.section.selected_traces) == 1


def test_the_button_let_go_after_another_click_starts_no_link(two_sections, menus):
    """Host acts on any release, so this one must not reach it."""
    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    window.mouse_palette.activateModeButton("Host")
    mouse.press((140, 140))
    _while_open(_message(window))
    mouse.click((120, 220), R)
    assert len(menus) == 1
    mouse.release((140, 140))
    assert field.hosted_trace is None and field.current_trace == []


@pytest.mark.parametrize("gesture", ["refused drag", "Flag", "Stamp", "Knife", "merge"])
def test_a_dialog_of_the_gesture_itself_does_not_end_it(
    two_sections, monkeypatch, gesture
):
    """It opens at the release, and the gesture finishes after it."""
    from PyReconstruct.modules.gui.dialog import QuickDialog

    window, field, mouse = two_sections, two_sections.field, Mouse(two_sections)
    ask = lambda: _while_open(_message(window))  # noqa: E731
    trace = field.section.contours["ringed"][0]
    points, traces = list(trace.points), len(field.section.tracesAsList())
    if gesture == "refused drag":
        monkeypatch.setattr(field, "refuseLockedTraces", lambda *a: (ask(), True)[1])
        _drag(window, mouse)
        mouse.release((176, 155))
        assert trace.points == points and field.section.temp_hide == []
    elif gesture == "Flag":
        window.mouse_palette.activateModeButton(gesture)
        monkeypatch.setattr(QuickDialog, "get", staticmethod(
            lambda *a, **k: (ask(), (("mine", (1, 2, 3), ""), True))[1]
        ))
        mouse.click((120, 220))
        assert [f.name for f in field.section.flags] == ["mine"]
    elif gesture == "merge":
        # a new trace over its own object is merged into it after the dialog
        window.series.setOption("trace_mode", "scribble")
        window.series.setOption("auto_merge", True)
        window.series.setOption("auto_merge_selected_only", False)
        window.mouse_palette.activateModeButton("Closed Trace")
        field.setTracingTrace(trace)
        draw = field.newTrace
        monkeypatch.setattr(field, "newTrace", lambda *a, **k: (draw(*a, **k), ask()))
        mouse.press((150, 150))
        mouse.move((190, 150), (190, 190), (150, 190))
        mouse.release((150, 190))
        assert len(field.section.contours["ringed"]) == 1
        assert field.section.contours["ringed"][0].points != points
    else:
        name = {"Stamp": "placeStamp", "Knife": "cutTrace"}[gesture]
        act = getattr(field, name)
        monkeypatch.setattr(field, name, lambda *a: (ask(), act(*a))[1])
        window.mouse_palette.activateModeButton(gesture)
        field.selectTrace(trace)
        mouse.press((150, 120))
        mouse.move((150, 130), (150, 150), (150, 180))
        mouse.release((150, 180))
        assert len(field.section.tracesAsList()) == traces + 1
    # the next click is a fresh one
    window.usepointer_act.trigger()
    field.deselectAllTraces()
    _pans(window, mouse, M)
    assert not (field.press_dropped or field.lclick or field.mclick)
