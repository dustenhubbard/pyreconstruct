"""The progress window of a pass over the sections, or of a save, stays up
until its work ends (QtProgressReporter without Cancel).

Escape used to hide it while the work went on, and its close button hid it for
a moment. The commands behind it then ran in the middle of the work: Undo took
back half of a flag edit, and a file opened from the Finder replaced the
series.

A window from getProgbar alone can be hidden, as before: two of its callers
leave it up after some errors, and it would then block the program for good.
"""
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, Qt, QTimer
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

@pytest.fixture
def reporter(parent):
    reporter = QtProgressReporter("Working...", cancel=False)
    yield reporter
    reporter.finish()


@pytest.mark.parametrize("way", DISMISS)
def test_without_cancel_it_stays_and_blocks_until_the_work_ends(qapp, reporter, way):
    bar = qapp.activeModalWidget()
    DISMISS[way](bar)
    qapp.processEvents()
    assert bar.isVisible()
    assert qapp.activeModalWidget() is bar
    assert not reporter.was_canceled()
    reporter.set_progress(50)
    assert bar.isVisible()
    reporter.finish()
    assert not bar.isVisible()
    assert qapp.activeModalWidget() is None


@pytest.mark.parametrize("maximum", [0, 100])
@pytest.mark.parametrize("way", DISMISS)
def test_one_from_getprogbar_alone_can_be_hidden(qapp, parent, way, maximum):
    """As for a pip install, which has no time limit: if pip hangs, the user
    can still save."""
    bar = utils.getProgbar("Working...", cancel=False, maximum=maximum)
    try:
        DISMISS[way](bar)
        qapp.processEvents()
        assert not bar.isVisible()
        assert qapp.activeModalWidget() is None
    finally:
        bar.close()


@pytest.mark.parametrize("way", DISMISS)
def test_with_cancel_it_goes_and_the_work_is_canceled(qapp, parent, way):
    reporter = QtProgressReporter("Working...")
    bar = qapp.activeModalWidget()
    try:
        DISMISS[way](bar)
        qapp.processEvents()
        assert not bar.isVisible()
        assert reporter.was_canceled()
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


class Stopped(Exception):
    pass


def _save(series, m, stop, tmp_path):
    from PyReconstruct.modules.datatypes import lazy_sections
    m.setattr(lazy_sections, "workingSection", stop)
    series.saveJser(str(tmp_path / "saved.jser"))


def _save_to_store(series, m, stop, tmp_path):
    from PyReconstruct.modules.datatypes import store_save
    m.setattr(store_save, "savesToStoreOnly", lambda series: True)
    m.setattr(series, "_jserTail", stop)
    series.saveToStore()


def _write_store(series, m, stop, tmp_path):
    from PyReconstruct.modules.datatypes import series as module
    from PyReconstruct.modules.datatypes import store_save
    snums = sorted(series.sections)
    store = SimpleNamespace(
        sectionNumbers=lambda: snums, seriesData=dict, logText=str,
    )
    m.setattr(store_save, "heldStore", lambda series: SimpleNamespace(store=store))
    m.setattr(store_save, "_keys", lambda store: {n: ("key",) for n in snums})
    m.setattr(store_save, "keysCurrent", lambda store: False)
    m.setattr(store_save, "_noteWriting", lambda *a, **k: None)
    m.setattr(module, "_atomicWrite", stop)
    store_save.writeJser(series)


def _match_brightness(series, m, stop, tmp_path):
    from PyReconstruct.modules.backend.view import optimize_bc
    m.setattr(optimize_bc, "_imageSource", lambda section: section.n)
    m.setattr(optimize_bc, "_levelsWithoutBlack", lambda source: np.ones(256))
    m.setattr(optimize_bc, "_closestSetting", stop)
    optimize_bc.uniformSeriesBC(series, "matched")


def _write_meshes(series, m, stop, tmp_path):
    from PyReconstruct.modules.backend.volume import export_volumes
    m.setattr(export_volumes, "get_3D_meshes", lambda *a, **k: {"object": SimpleNamespace(smoothing="")})
    m.setattr(export_volumes, "mesh_export_name", stop)
    export_volumes.export3DObjects(series, ["object"], str(tmp_path), "stl")


def _measure_meshes(series, m, stop, tmp_path):
    from PyReconstruct.modules.backend.volume import export_volumes

    class Meshes(dict):
        __missing__ = stop

    m.setattr(export_volumes, "get_3D_meshes", lambda *a, **k: Meshes())
    export_volumes.export3DData(series, ["object"], str(tmp_path / "data.csv"))


@pytest.mark.parametrize("work", [
    _save, _save_to_store, _write_store, _match_brightness, _write_meshes, _measure_meshes,
])
def test_the_other_work_takes_it_down_after_an_error(
        qapp, parent, real_series, monkeypatch, tmp_path, work):
    """Everything besides a pass that shows one."""
    real_series.setProgressReporter(QtProgressReporter)
    bars = []

    def stop(*args, **kwargs):
        bars.append(qapp.activeModalWidget())
        DISMISS["Escape"](bars[0])
        assert bars[0].isVisible()
        raise Stopped

    with monkeypatch.context() as m, pytest.raises(Stopped):
        work(real_series, m, stop, tmp_path)
    assert len(bars) == 1
    assert not bars[0].isVisible()
    assert qapp.activeModalWidget() is None


def test_a_question_over_it_can_be_answered(qapp, parent, reporter):
    bar = qapp.activeModalWidget()
    seen = []

    def answer():
        box = qapp.activeModalWidget()
        seen.append(type(box))
        QTest.mouseClick(box.button(QMessageBox.Yes), Qt.LeftButton)

    QTimer.singleShot(0, answer)
    assert QMessageBox.question(parent, "Exit", "Save?") == QMessageBox.Yes
    QTimer.singleShot(0, lambda: QTest.keyClick(qapp.activeModalWidget(), Qt.Key_Escape))
    assert QMessageBox.question(parent, "Exit", "Save?") == QMessageBox.No
    assert seen == [QMessageBox]
    assert qapp.activeModalWidget() is bar


def test_a_finished_one_does_not_keep_the_app_from_quitting(qapp, reporter):
    bar = qapp.activeModalWidget()
    reporter.finish()
    assert not bar.isVisible()
    assert bar.windowHandle().close()


# --- work without a reporter that leaves its window up after an error --------

def _propagate(window, m):
    """No memory for the Undo copy."""
    from PyReconstruct.modules.backend.func.state_manager import SeriesState

    def stop(*args):
        raise Stopped

    shown, *after = sorted(window.series.sections)[-3:]
    window.changeSection(shown)
    for n in (shown, *after):
        section = window.series.loadSection(n)
        section.align_locked = False
        section.save()
    field = window.field
    field.reload()
    field.setPropagationMode(True)
    field.translateTform(3, 4)
    m.setattr(SeriesState, "getSeriesAttributes", staticmethod(stop))
    field.propagateTo(True)


def _no_worker(m):
    from PyReconstruct.modules.backend.threading.threading import ThreadPool

    def stop(*args):
        raise Stopped

    m.setattr(ThreadPool, "start", stop)


def _run_a_job(window, m):
    from PyReconstruct.modules.backend.threading.threading import ThreadPoolProgBar
    _no_worker(m)
    pool = ThreadPoolProgBar()
    pool.createWorker(lambda: None)
    pool.startAll("Working...")


def _check_for_updates(window, m):
    from PyReconstruct.modules.gui.main import main_window
    _no_worker(m)
    m.setattr(main_window, "getProgbar", utils.getProgbar)
    m.setattr(main_window, "install_kind", lambda: "frozen")
    window.checkForUpdates()


@pytest.mark.parametrize("work", [_propagate, _run_a_job, _check_for_updates])
def test_the_program_can_be_closed_after_work_that_could_not_start(
        window, qapp, main_window_dialogs, monkeypatch, work):
    window.show()
    monkeypatch.setattr(utils, "mainwindow", window)
    with monkeypatch.context() as m, pytest.raises(Stopped):
        work(window, m)
    bar = qapp.activeModalWidget()
    try:
        DISMISS["Escape"](bar)
        assert not bar.isVisible()
        assert qapp.activeModalWidget() is None
        assert window.windowHandle().close()
        assert not window.isVisible()
        assert window.series.closed
    finally:
        bar.close()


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


# --- an error after a section was written, and a close right after it --------

def _start_mixed(window, gui_dialogs, change):
    """A saved series, all three flags selected. The first is resolved, so
    the pass has shown progress before the section it writes first."""
    _add_flags(window, [(5, "5", True), (7, "7", False), (9, "9", False)])
    shift = _change_sections(window, gui_dialogs, "insert") if change == "insert" else 0
    # none of the three
    window.changeSection(16)
    table = _open(window, "flag")
    table.displayresolved_act.trigger()
    window.saveToJser()
    window.field.placeFlag("to_redo", 5, 5, (255, 0, 0), "")
    window.undo_act.trigger()
    window.saveAllData()
    window.seriesModified(False)
    assert _undo_redo(window) == (False, True)
    _select(table, ["5", "7", "9"])
    return table, shift


def _resolve_and_close(window, qapp, m, table, snum, fault):
    """Resolve the flags, with an error at section snum, and close the window
    at the pass's next progress update: its last one, after an error.

        Returns:
            (list): what the close found: the text of the progress window, and
                whether the series was marked
    """
    from PyReconstruct.modules.datatypes import Section
    series, found, scheduled = window.series, [], []

    def close_soon():
        if not scheduled:
            scheduled.append(True)
            QTimer.singleShot(0, close)

    def close():
        found.append((qapp.activeModalWidget().labelText(), series.modified))
        window.close()

    def stop_at(owner, name):
        real = getattr(owner, name)

        def stopping(section, *args, **kwargs):
            if section.n == snum:
                close_soon()
                raise Stopped(name)
            return real(section, *args, **kwargs)

        m.setattr(owner, name, stopping)

    if fault == "not written":
        stop_at(Section, "save")
    if fault in ("replaced", "replaced, hook"):
        stop_at(Section, "_recordSavedTraceIDs")
    if fault in ("hook", "replaced, hook"):
        stop_at(series, "_pass_write_hook")
    if fault == "none":
        update = table.manager.updateFlags

        def updated(section):
            if section.n == snum:
                close_soon()
            update(section)

        m.setattr(table.manager, "updateFlags", updated)
    table.resolve_act.trigger()
    return found


FAULTS = ["replaced", "hook", "replaced, hook"]


@pytest.mark.parametrize("change", ["none", "insert"])
@pytest.mark.parametrize("fault", [*FAULTS, "not written", "none"])
def test_closing_as_a_failed_flag_edit_ends_asks_to_save(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch,
        fault, change):
    from PyReconstruct.modules.gui.main import main_window
    window.show()
    table, shift = _start_mixed(window, gui_dialogs, change)
    series, path, asked = window.series, window.series.jser_fp, []
    monkeypatch.setattr(main_window, "saveNotify", lambda *a: asked.append(1) or "yes")
    series.setProgressReporter(QtProgressReporter)
    # without an error the last update follows the last section
    snum = shift + (9 if fault == "none" else 7)
    with monkeypatch.context() as m:
        found = _resolve_and_close(window, qapp, m, table, snum, fault)

    wrote = fault != "not written"
    assert found == [("Modifying flag(s)...", wrote)]
    assert len(errors) == (fault != "none")
    assert asked == [1] * wrote
    assert series.closed
    reopened = Series.openJser(path, progress=NullProgressReporter)
    try:
        resolved = [reopened.loadSection(n + shift).flags[0].resolved for n in (5, 7, 9)]
        assert resolved == [True, wrote, fault == "none"]
    finally:
        reopened.close()


@pytest.mark.parametrize("change", ["none", "insert"])
@pytest.mark.parametrize("fault", [*FAULTS, "not written"])
def test_a_close_that_is_canceled_there_leaves_undo_and_redo_right(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch,
        fault, change):
    from PyReconstruct.modules.gui.main import main_window
    window.show()
    table, shift = _start_mixed(window, gui_dialogs, change)
    series, wrote = window.series, fault != "not written"
    monkeypatch.setattr(main_window, "saveNotify", lambda *a: "cancel")
    series.setProgressReporter(QtProgressReporter)
    with monkeypatch.context() as m:
        if not wrote:
            # nothing would ask
            m.setattr(window, "close", lambda: None)
        _resolve_and_close(window, qapp, m, table, 7 + shift, fault)

    # the first error is the one shown
    (error,) = errors
    assert error.args == ({
        "not written": "save", "hook": "_pass_write_hook",
    }.get(fault, "_recordSavedTraceIDs"),)
    assert not series.closed
    assert series.modified == wrote

    def resolved():
        return [series.loadSection(n + shift).flags[0].resolved for n in (5, 7, 9)]

    assert resolved() == [True, wrote, False]
    assert _undo_redo(window) == (wrote, not wrote)
    states = window.field.series_states
    if not wrote:
        assert states.undos == []
        window.redo_act.trigger()
        assert "to_redo" in [f.name for f in window.field.section.flags]
        return
    (step,) = states.undos
    assert set(step.undo_lens) == {7 + shift}
    # recorded once: one Undo takes it back and leaves nothing
    assert len(states[7 + shift].undo_states) == 1
    window.undo_act.trigger()
    assert resolved() == [True, False, False]
    assert _undo_redo(window) == (False, True)
    window.redo_act.trigger()
    assert resolved() == [True, True, False]
