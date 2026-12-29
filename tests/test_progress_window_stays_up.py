"""The progress window of a pass over the sections, or of a save, stays up
until its work ends (QtProgressReporter without Cancel).

Escape used to hide it while the work went on, and its close button hid it for
a moment. The commands behind it then ran in the middle of the work: Undo took
back half of a flag edit, and a file opened from the Finder replaced the
series.

A window from getProgbar alone can be hidden, as before: two of its callers
leave it up after some errors, and it would then block the program for good.
"""
import io
import os
import sys
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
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
    # the work it is for has begun
    reporter.set_progress(0)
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
    read, seen = lazy_sections.workingSection, []

    def second(*args):
        # the first is read before the first progress update
        seen.append(args)
        return read(*args) if len(seen) == 1 else stop()

    m.setattr(lazy_sections, "workingSection", second)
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
        sectionNumbers=lambda: snums, seriesData=dict, logText=str, readSection=stop,
    )
    m.setattr(store_save, "heldStore", lambda series: SimpleNamespace(store=store))
    m.setattr(store_save, "_keys", lambda store: {n: ("key",) for n in snums})
    m.setattr(store_save, "keysCurrent", lambda store: False)
    m.setattr(store_save, "_noteWriting", lambda *a, **k: None)
    m.setattr(module, "_atomicWrite", lambda fp, write: write(io.BytesIO()))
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


# --- the window goes when Ctrl+C or an error stops the reporter itself --------

def _no_window_left(qapp, bar):
    return not bar.isVisible() and qapp.activeModalWidget() is None


def _once(m, owner, name, error, when=lambda *args: True):
    """Raise the error the next time the method is called with such arguments."""
    real, raised = getattr(owner, name), []

    def method(*args, **kwargs):
        if not raised and when(*args):
            raised.append(True)
            raise error
        return real(*args, **kwargs)

    m.setattr(owner, name, method)
    return raised


@pytest.mark.parametrize("error", [KeyboardInterrupt, MemoryError])
def test_an_interrupted_last_update_takes_it_down(
        qapp, parent, real_series, monkeypatch, error):
    real_series.setProgressReporter(QtProgressReporter)
    with monkeypatch.context() as m, pytest.raises(error):
        _once(m, QtProgressReporter, "note_progress", error,
              lambda reporter, percent: percent == 100)
        for _ in real_series.enumerateSections():
            bar = qapp.activeModalWidget()
    assert _no_window_left(qapp, bar)
    assert not real_series.sectionPassRunning()


def test_an_error_in_the_time_estimate_as_a_pass_is_closed_takes_it_down(
        qapp, parent, real_series, monkeypatch):
    real_series.setProgressReporter(QtProgressReporter)
    sections = real_series.enumerateSections()
    next(sections)
    bar = qapp.activeModalWidget()
    with monkeypatch.context() as m, pytest.raises(MemoryError, match="estimate"):
        _once(m, QtProgressReporter, "eta_text", MemoryError("estimate"))
        sections.close()
    assert _no_window_left(qapp, bar)


def test_an_interrupted_finish_takes_it_down(qapp, reporter, monkeypatch):
    bar = qapp.activeModalWidget()
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        _once(m, QtProgressReporter, "set_progress", KeyboardInterrupt)
        reporter.finish()
    assert _no_window_left(qapp, bar)


@pytest.mark.parametrize("way", DISMISS)
def test_one_no_work_has_begun_for_can_be_hidden(qapp, parent, real_series, way):
    """Ctrl+C before the caller has the reporter: nothing will finish it."""
    class Interrupted(QtProgressReporter):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            raise KeyboardInterrupt

    real_series.setProgressReporter(Interrupted)
    with pytest.raises(KeyboardInterrupt):
        next(real_series.enumerateSections())
    bar = qapp.activeModalWidget()
    try:
        DISMISS[way](bar)
        assert _no_window_left(qapp, bar)
    finally:
        bar.hide()


def test_it_goes_with_the_work_if_nothing_finished_it(
        qapp, parent, real_series, monkeypatch):
    """Ctrl+C on the way to finish(), in the program's event loop. A question
    asked during the work has a loop of its own and leaves it up."""
    from PyReconstruct.modules.datatypes.series import SeriesIterator
    real_series.setProgressReporter(QtProgressReporter)
    loop, bars, up = QEventLoop(), [], []

    def ask():
        box = QMessageBox(parent)
        QTimer.singleShot(20, box.reject)
        box.exec()

    def work():
        with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
            _once(m, SeriesIterator, "finishProgress", KeyboardInterrupt)
            for _ in real_series.enumerateSections():
                bars.append(qapp.activeModalWidget())
                if len(bars) == 1:
                    ask()
                DISMISS["Escape"](bars[0])
                up.append(bars[0].isVisible())
        # as after an interrupted last update
        bars[0].show()

    def run():
        try:
            work()
        finally:
            # after the work, however long it took: the loop has to wait once
            QTimer.singleShot(100, loop.quit)

    QTimer.singleShot(0, run)
    loop.exec()
    try:
        assert len(up) == len(real_series.sections) and all(up)
        assert _no_window_left(qapp, bars[0])
    finally:
        bars[0].hide()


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
    from PyReconstruct.modules.backend.func import atomic_io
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

    def fail_replace(carried_out, new_time):
        """The disk reports the replace as failed."""
        real, target = atomic_io.replace_with_retry, os.path.join(
            series.getwdir(), series.sections[snum])

        def replace(source, path, *args, **kwargs):
            if path != target or scheduled:
                return real(source, path, *args, **kwargs)
            if carried_out:
                real(source, path, *args, **kwargs)
            if new_time:
                os.utime(path, (1, 1))
            close_soon()
            raise Stopped("replace")

        m.setattr(atomic_io, "replace_with_retry", replace)

    if fault == "not written":
        stop_at(Section, "save")
    if fault.startswith("reported") or fault == "refused":
        fail_replace(fault != "refused", "new time" in fault)
    if fault in ("replaced", "replaced, hook"):
        stop_at(Section, "_recordSavedTraceIDs")
    if fault in ("hook", "replaced, hook", "reported, new time, hook"):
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


FAULTS = [
    "replaced", "hook", "replaced, hook",
    # the replace, by a disk that carried it out. A new time makes the file
    # look like another one.
    "reported", "reported, new time", "reported, new time, hook",
]
NOT_WRITTEN = ["not written", "refused"]


@pytest.mark.parametrize("change", ["none", "insert"])
@pytest.mark.parametrize("fault", [*FAULTS, *NOT_WRITTEN, "none"])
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

    wrote = fault not in NOT_WRITTEN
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
@pytest.mark.parametrize("fault", [*FAULTS, *NOT_WRITTEN])
def test_a_close_that_is_canceled_there_leaves_undo_and_redo_right(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch,
        fault, change):
    from PyReconstruct.modules.gui.main import main_window
    window.show()
    table, shift = _start_mixed(window, gui_dialogs, change)
    series, wrote = window.series, fault not in NOT_WRITTEN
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
        "replaced": "_recordSavedTraceIDs", "replaced, hook": "_recordSavedTraceIDs",
    }.get(fault, "replace"),)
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


@pytest.mark.parametrize("fault", ["replaced", "hook", "reported", "reported, new time"])
def test_the_field_is_told_once_of_a_section_written_before_an_error(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch, fault):
    window.show()
    table, _ = _start_mixed(window, gui_dialogs, "none")
    series, told = window.series, []
    series.setProgressReporter(QtProgressReporter)
    with monkeypatch.context() as m:
        m.setattr(window, "close", lambda: None)
        real = series._pass_write_hook

        def hook(section):
            told.append(section.n)
            if fault == "hook":
                raise Stopped("hook")
            real(section)

        m.setattr(series, "_pass_write_hook", hook)
        if fault == "hook":
            table.resolve_act.trigger()
        else:
            _resolve_and_close(window, qapp, m, table, 7, fault)
    assert len(errors) == 1
    assert told == [7]
    assert series.modified


@pytest.mark.parametrize("fault", [*NOT_WRITTEN, "reported, new time"])
def test_a_section_an_outer_pass_wrote_does_not_count(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch, fault):
    """The flag edit runs inside another pass that has saved the section."""
    window.show()
    table, _ = _start_mixed(window, gui_dialogs, "none")
    series, wrote = window.series, fault not in NOT_WRITTEN
    series.setProgressReporter(QtProgressReporter)
    for _, section in series.enumerateSections(show_progress=False, section_numbers=[7]):
        section.save()
        (outer,) = series._running_passes
        assert outer.written
        with monkeypatch.context() as m:
            m.setattr(window, "close", lambda: None)
            found = _resolve_and_close(window, qapp, m, table, 7, fault)
        assert outer.written

    assert found == [("Modifying flag(s)...", wrote)]
    assert len(errors) == 1
    assert series.modified == wrote
    assert series.loadSection(7).flags[0].resolved == wrote
    assert _undo_redo(window) == (wrote, not wrote)


# --- the field's own copies of a section written before Ctrl+C --------------

@pytest.mark.parametrize("how", ["yes", "cancel", "restart"])
@pytest.mark.parametrize("held", ["shown", "B"])
@pytest.mark.parametrize("at", ["hook", "refresh"])
def test_a_close_after_an_interrupted_refresh_keeps_the_flag(
        window, qapp, gui_dialogs, main_window_dialogs, errors, monkeypatch,
        at, held, how):
    """The field has the section, shown or as the B section, and Ctrl+C comes
    before it took what the pass wrote. A close saves the field first."""
    from PyReconstruct.modules.gui.main import main_window
    window.show()
    table, _ = _start_mixed(window, gui_dialogs, "none")
    window.changeSection(7)
    if held == "B":
        window.changeSection(16)
    _select(table, ["5", "7", "9"])
    series, path, asked = window.series, window.series.jser_fp, []

    def ask(*args):
        asked.append(series.loadSection(7).flags[0].resolved)
        return "cancel" if how == "cancel" else "yes"

    def close():
        if how == "restart":
            # an update from source that ends now; its window was hidden
            window._onSourceUpdateDone(QWidget())
        else:
            window.close()

    monkeypatch.setattr(main_window, "saveNotify", ask)
    monkeypatch.setattr(main_window.os, "system", lambda *args: 0)
    series.setProgressReporter(QtProgressReporter)

    def interrupt(*args):
        if not series.sectionPassRunning():
            return False
        QTimer.singleShot(0, close)
        return True

    with monkeypatch.context() as m:
        if at == "hook":
            raised = _once(m, series, "_pass_write_hook", KeyboardInterrupt, interrupt)
        else:
            raised = _once(m, window.field, "roiDataChanged", KeyboardInterrupt, interrupt)
        table.resolve_act.trigger()

    assert raised == [True]
    assert [type(e) for e in errors] == [KeyboardInterrupt]
    assert asked == [True]
    assert qapp.activeModalWidget() is None
    if how != "cancel":
        assert series.closed
        reopened = Series.openJser(path, progress=NullProgressReporter)
        try:
            assert reopened.loadSection(7).flags[0].resolved
        finally:
            reopened.close()
        return
    assert not series.closed and series.modified
    window.saveAllData()
    assert series.loadSection(7).flags[0].resolved
    if held == "shown":
        main_window_dialogs.linked_undo_responses = ["all", "all"]
    window.undo_act.trigger()
    assert not series.loadSection(7).flags[0].resolved
    window.redo_act.trigger()
    assert series.loadSection(7).flags[0].resolved


@pytest.mark.parametrize("held", ["shown", "B"])
def test_the_field_has_what_any_pass_wrote_if_its_refresh_is_interrupted(
        window, main_window_dialogs, monkeypatch, held):
    window.changeSection(7)
    if held == "B":
        window.changeSection(16)
    field, series = window.field, window.series
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        _once(m, field, "roiDataChanged", KeyboardInterrupt)
        for _, section in series.enumerateSections(
                show_progress=False, section_numbers=[7]):
            section.thickness = 0.123
            section.save()
    copy, layer = (
        (field.section, field.section_layer) if held == "shown"
        else (field.b_section, field.b_section_layer)
    )
    assert copy.n == 7 and copy.thickness == 0.123
    assert layer.section is copy
