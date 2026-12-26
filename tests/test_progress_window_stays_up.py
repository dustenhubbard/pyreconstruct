"""A progress window without Cancel stays up until its work ends.

Escape used to hide it while the work went on, and its close button hid it for
a moment. The commands behind it then ran in the middle of the work: Undo took back half
of a flag edit, and a file opened from the Finder replaced the series.
"""
import sys
import threading

import pytest
from PySide6.QtCore import QEvent, QMetaObject, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox, QWidget

from PyReconstruct.modules.backend.progress import (
    NullProgressReporter,
    QtProgressReporter,
)
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.gui.utils import utils
from tests import test_list_undo_after_renumbering as lists
from tests.test_finder_open_during_transition import finder as finder
from tests.test_list_undo_after_renumbering import (
    _add_flags,
    _change_sections,
    _open,
    _select,
    _undo_redo,
)

pytestmark = pytest.mark.gui

window = lists.window

# as a user does, and the system for the close button
DISMISS = {
    "Escape": lambda bar: QTest.keyClick(bar, Qt.Key_Escape),
    "close button": lambda bar: bar.windowHandle().close(),
}


@pytest.fixture
def parent(qtbot, monkeypatch):
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    monkeypatch.setattr(utils, "mainwindow", widget)
    return widget


# --- the window itself -------------------------------------------------------

@pytest.mark.parametrize("maximum", [0, 100])
@pytest.mark.parametrize("way", DISMISS)
def test_without_cancel_it_stays_and_blocks_until_closed(qapp, parent, way, maximum):
    bar = utils.getProgbar("Working...", cancel=False, maximum=maximum)
    try:
        DISMISS[way](bar)
        qapp.processEvents()
        assert bar.isVisible()
        assert qapp.activeModalWidget() is bar
        assert not bar.wasCanceled()
        if maximum:
            bar.setValue(50)
            assert bar.isVisible()
    finally:
        bar.close()
    assert not bar.isVisible()
    assert qapp.activeModalWidget() is None


def test_one_for_pip_can_be_hidden(qapp, parent, monkeypatch):
    """pip has no time limit. If it hangs, the user can still save."""
    from PyReconstruct.modules.backend.imports import mod_imports

    seen = []

    def hide_it():
        bar = qapp.activeModalWidget()
        DISMISS["Escape"](bar)
        seen.append(bar.isVisible())
        started.set()

    started = threading.Event()

    def pip(*args, **kwargs):
        QMetaObject.invokeMethod(call, "start", Qt.QueuedConnection)
        assert started.wait(10)
        return "installed"

    call = QTimer(singleShot=True, interval=0)
    call.timeout.connect(hide_it)
    monkeypatch.setattr(utils, "user_is_present", lambda: True)
    monkeypatch.setattr(mod_imports.subprocess, "run", pip)
    assert mod_imports._run_pip(["pip", "install", "x"]) == "installed"
    assert seen == [False]
    assert qapp.activeModalWidget() is None


@pytest.mark.parametrize("way", DISMISS)
def test_with_cancel_it_goes_and_the_work_is_canceled(qapp, parent, way):
    bar = utils.getProgbar("Working...")
    try:
        DISMISS[way](bar)
        qapp.processEvents()
        assert not bar.isVisible()
        assert bar.wasCanceled()
    finally:
        bar.close()


@pytest.mark.parametrize("way", DISMISS)
@pytest.mark.parametrize("fails", [False, True], ids=["finishes", "fails"])
def test_a_pass_takes_it_down_however_it_ends(qapp, parent, real_series, way, fails):
    real_series.setProgressReporter(QtProgressReporter)
    bars = []

    def go():
        for i, _ in enumerate(real_series.enumerateSections()):
            if i == 0:
                bars.append(qapp.activeModalWidget())
                DISMISS[way](bars[0])
            assert bars[0].isVisible()
            if fails and i == 1:
                raise OSError("read")

    if fails:
        with pytest.raises(OSError, match="read"):
            go()
    else:
        go()
    assert not bars[0].isVisible()
    assert qapp.activeModalWidget() is None


def test_a_question_over_it_can_be_answered(qapp, parent):
    bar = utils.getProgbar("Working...", cancel=False)
    seen = []

    def answer():
        box = qapp.activeModalWidget()
        seen.append(type(box))
        QTest.mouseClick(box.button(QMessageBox.Yes), Qt.LeftButton)

    try:
        QTimer.singleShot(0, answer)
        assert QMessageBox.question(parent, "Exit", "Save?") == QMessageBox.Yes
        QTimer.singleShot(0, lambda: QTest.keyClick(qapp.activeModalWidget(), Qt.Key_Escape))
        assert QMessageBox.question(parent, "Exit", "Save?") == QMessageBox.No
        assert seen == [QMessageBox]
        assert qapp.activeModalWidget() is bar
    finally:
        bar.close()


def test_a_finished_one_does_not_keep_the_app_from_quitting(qapp, parent):
    bar = utils.getProgbar("Working...", cancel=False)
    bar.setValue(100)
    assert not bar.isVisible()
    assert bar.windowHandle().close()


# --- a flag edit behind it ---------------------------------------------------

SECTIONS = (5, 7, 9, 11, 13)


def _resolved(series, shift):
    return [n for n in SECTIONS if series.loadSection(n + shift).flags[0].resolved]


@pytest.fixture
def errors(window, monkeypatch):
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
    return raised


def _start(window, gui_dialogs, change):
    """A saved series with a flag on each of SECTIONS, all selected."""
    _add_flags(window, [(n, str(n), False) for n in SECTIONS])
    shift = _change_sections(window, gui_dialogs, "insert") if change == "insert" else 0
    table = _open(window, "flag")
    window.saveToJser()
    assert not window.series.modified
    _select(table, [str(n) for n in SECTIONS])
    return table, shift


def _undo_by_shortcut(window):
    window.activateWindow()
    window.setFocus()
    QTest.qWait(1)
    QTest.keySequence(window, window.undo_act.shortcut())


def _undo_by_menu(window):
    # to the native window, so that a modal window blocks it
    bar, menu = window.menuBar(), window.editmenu
    point = bar.mapTo(window, bar.actionGeometry(menu.menuAction()).center())
    QTest.mouseClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, point)
    if menu.isVisible():
        QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier,
                         menu.actionGeometry(window.undo_act).center())
        menu.close()


@pytest.mark.parametrize("change", ["none", "insert"])
@pytest.mark.parametrize("way", ["shortcut", "menu", "Finder", "quit"])
def test_nothing_gets_in_after_escape_during_a_flag_edit(
        window, qapp, gui_dialogs, main_window_dialogs, finder, errors,
        monkeypatch, tmp_path, way, change):
    window.show()
    table, shift = _start(window, gui_dialogs, change)
    series, other = window.series, str(tmp_path / "other.jser")
    series.saveJser(other)
    seen = []

    def interrupt():
        if way == "Finder":
            finder(other)
        elif way == "menu":
            _undo_by_menu(window)
        elif way == "quit":
            # as macOS sends it from the Dock, or as it logs out
            qapp.sendEvent(qapp, QEvent(QEvent.Quit))
        else:
            _undo_by_shortcut(window)
        seen.append(len(_resolved(series, shift)))

    update = table.manager.updateFlags

    def at_section(section=None):
        update(section)
        if section is None:
            return
        if section.n == 5 + shift:
            QTimer.singleShot(0, lambda: DISMISS["Escape"](qapp.activeModalWidget()))
        if section.n == 9 + shift:
            assert series.modified
            QTimer.singleShot(0, interrupt)

    series.setProgressReporter(QtProgressReporter)
    with monkeypatch.context() as m:
        m.setattr(table.manager, "updateFlags", at_section)
        table.resolve_act.trigger()

    assert errors == []
    # it came in the middle of the edit
    assert len(seen) == 1 and 3 <= seen[0] < len(SECTIONS)
    assert qapp.activeModalWidget() is None
    assert window.series is series and not series.closed
    assert any(other in n for n in main_window_dialogs.notices) == (way == "Finder")
    assert _resolved(series, shift) == list(SECTIONS)
    assert series.modified
    (step,) = window.field.series_states.undos
    assert set(step.undo_lens) == {n + shift for n in SECTIONS}
    main_window_dialogs.linked_undo_responses = ["all", "all"]
    window.undo_act.trigger()
    assert _resolved(series, shift) == []
    window.redo_act.trigger()
    assert _resolved(series, shift) == list(SECTIONS)
    assert _undo_redo(window) == (True, False)


@pytest.mark.parametrize("change", ["none", "insert"])
@pytest.mark.parametrize("percent, written", [(40, SECTIONS[:2]), (100, SECTIONS)])
def test_closing_during_a_flag_edit_asks_to_save_what_is_written(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch,
        percent, written, change):
    """The system can close the window behind the progress window."""
    from PyReconstruct.modules.gui.main import main_window

    table, shift = _start(window, gui_dialogs, change)
    series, path, asked = window.series, window.series.jser_fp, []
    monkeypatch.setattr(main_window, "saveNotify", lambda *a: asked.append(1) or "yes")

    class Closing(NullProgressReporter):
        def set_progress(self, value):
            if self.text.startswith("Modifying") and value == percent and not asked:
                window.close()

    series.setProgressReporter(Closing)
    table.resolve_act.trigger()

    assert asked == [1]
    assert series.closed
    assert len(errors) == (percent < 100)
    reopened = Series.openJser(path, progress=NullProgressReporter)
    try:
        assert _resolved(reopened, shift) == list(written)
    finally:
        reopened.close()
