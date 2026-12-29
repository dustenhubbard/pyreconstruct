"""An edit from the Flag List or the Object List that stops partway.

A command adds its undo step, which clears Redo, before it reads or writes
anything. When it failed after that, Redo was gone and Undo had a step that
did nothing. When it failed with some sections written, the step was right but
the series was not marked as modified, so closing it dropped the change
without asking.

Driven with a real window, the real lists and their own menu actions. Only the
dialogs are answered, and one read or write is made to fail.
"""
import sys

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Section, Series
from tests import test_list_undo_after_renumbering as lists
from tests.test_list_undo_after_renumbering import (
    COLUMN,
    COMMANDS,
    GROUP,
    OBJECT,
    OBJECT_COMMANDS,
    _add_flags,
    _change_sections,
    _object_state,
    _open,
    _rows,
    _select,
    _undo_redo,
)

pytestmark = pytest.mark.gui

window = lists.window
edited = lists.edited

CHANGES = pytest.mark.parametrize("change", ["none", "insert"])
# the section shown, and the sections with a flag, before an insert
SHOWN, SECTIONS = 9, (5, 7)


class Stopped(OSError):
    pass


@pytest.fixture
def errors(window, monkeypatch):
    """What reached the window's error report."""
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
    return raised


def _start(window, gui_dialogs, change, flags, kind="flag"):
    """Flags on file, a list, a saved series, and a flag of its own to redo.

        Returns:
            (tuple): the list, and how far the change moved the sections
    """
    _add_flags(window, flags)
    shift = _change_sections(window, gui_dialogs, "insert") if change == "insert" else 0
    window.changeSection(SHOWN + shift)
    table = _open(window, kind)
    if kind == "flag":
        table.displayresolved_act.trigger()
    window.saveToJser()
    window.field.placeFlag("to_redo", 5, 5, (255, 0, 0), "")
    window.undo_act.trigger()
    window.saveAllData()
    window.seriesModified(False)
    assert _undo_redo(window) == (False, True)
    return table, shift


def _fail_read(window, m, snum):
    load = window.series.loadSection

    def failing(n, *args, **kwargs):
        if n == snum:
            # as a progress update can, while the step is in the history
            window.checkActions()
            _stop(n)
        return load(n, *args, **kwargs)

    m.setattr(window.series, "loadSection", failing)


def _fail_save(m, snum, writes=False):
    save = Section.save

    def failing(section, *args, **kwargs):
        if section.n == snum:
            if writes:
                save(section, *args, **kwargs)
            _stop(section.n)
        return save(section, *args, **kwargs)

    m.setattr(Section, "save", failing)


def _fail_after_replace(m, snum):
    """Stop a save once the file is replaced and before the pass is told."""
    record = Section._recordSavedTraceIDs

    def failing(section, *args, **kwargs):
        if section.n == snum:
            _stop(snum)
        return record(section, *args, **kwargs)

    m.setattr(Section, "_recordSavedTraceIDs", failing)


def _stop(snum):
    raise Stopped(snum)


def _resolved(series, shift=0):
    """{flag name: resolved} as the section files have it."""
    return {
        f.name: f.resolved
        for n in SECTIONS for f in series.loadSection(n + shift).flags
    }


def _redo_brings_the_flag(window):
    window.redo_act.trigger()
    return "to_redo" in [f.name for f in window.field.section.flags]


FLAGS = [(5, "a", False), (7, "b", False)]


@CHANGES
@pytest.mark.parametrize("fault", ["read", "save", "unchanged first"])
def test_a_resolution_that_writes_nothing_keeps_redo(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, fault, change):
    flags = [(5, "a", fault == "unchanged first"), (7, "b", False)]
    table, shift = _start(window, gui_dialogs, change, flags)
    before, rows = _resolved(window.series, shift), _rows(table)
    failing = shift + (7 if fault == "unchanged first" else 5)
    _select(table, ["a", "b"])
    with monkeypatch.context() as m:
        if fault == "save":
            _fail_save(m, failing)
        else:
            _fail_read(window, m, failing)
        table.resolve_act.trigger()

    (error,) = errors
    assert type(error) is Stopped and error.args == (failing,)
    assert _resolved(window.series, shift) == before
    assert _rows(table) == rows
    assert not window.series.modified
    assert window.field.series_states.undos == []
    assert _undo_redo(window) == (False, True)
    assert _redo_brings_the_flag(window)


@CHANGES
@pytest.mark.parametrize("fault", ["read", "save", "after the write", "replaced"])
def test_a_resolution_that_stops_partway_keeps_what_it_wrote(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, fault, change):
    table, shift = _start(window, gui_dialogs, change, FLAGS)
    failing = shift + (7 if fault in ("read", "save") else 5)
    _select(table, ["a", "b"])
    with monkeypatch.context() as m:
        if fault == "read":
            _fail_read(window, m, failing)
        elif fault == "replaced":
            _fail_after_replace(m, failing)
        else:
            _fail_save(m, failing, writes=fault == "after the write")
        table.resolve_act.trigger()

    (error,) = errors
    assert type(error) is Stopped and error.args == (failing,)
    assert _resolved(window.series, shift) == {"a": True, "b": False}
    assert [r[1:] for r in _rows(table)] == [("a", True), ("b", False)]
    assert window.series.modified
    (step,) = window.field.series_states.undos
    assert set(step.undo_lens) == {5 + shift}
    assert _undo_redo(window) == (True, False)
    window.undo_act.trigger()
    assert _resolved(window.series, shift) == {"a": False, "b": False}
    window.redo_act.trigger()
    assert _resolved(window.series, shift) == {"a": True, "b": False}


@CHANGES
@pytest.mark.parametrize("fault", ["read", "after the write", "replaced"])
def test_closing_after_a_resolution_that_stopped_asks_to_save(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, fault, change):
    table, shift = _start(window, gui_dialogs, change, FLAGS)
    _select(table, ["a", "b"])
    with monkeypatch.context() as m:
        if fault == "read":
            _fail_read(window, m, 7 + shift)
        elif fault == "replaced":
            _fail_after_replace(m, 5 + shift)
        else:
            _fail_save(m, 5 + shift, writes=True)
        table.resolve_act.trigger()
    assert len(errors) == 1

    series, path, asked = window.series, window.series.jser_fp, []
    from PyReconstruct.modules.gui.main import main_window
    monkeypatch.setattr(main_window, "saveNotify", lambda *a: asked.append(1) or "yes")
    window.close()
    assert asked == [1]
    assert series.closed
    reopened = Series.openJser(path, progress=NullProgressReporter)
    try:
        assert _resolved(reopened, shift) == {"a": True, "b": False}
    finally:
        reopened.close()


@pytest.mark.parametrize("stopped", [True, False], ids=["stopped", "finished"])
def test_a_refresh_that_fails_does_not_lose_the_change(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, stopped):
    """The error shown is the first one."""
    table, _ = _start(window, gui_dialogs, "none", FLAGS)
    _select(table, ["a", "b"])

    def refuse():
        raise RuntimeError("refresh")

    with monkeypatch.context() as m:
        m.setattr(window.field, "reload", refuse)
        if stopped:
            _fail_read(window, m, 7)
        table.resolve_act.trigger()
    (error,) = errors
    assert type(error) is (Stopped if stopped else RuntimeError)
    assert _resolved(window.series) == {"a": True, "b": not stopped}
    assert window.series.modified
    assert _undo_redo(window) == (True, False)


def test_a_series_opened_during_the_pass_is_left_alone(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, tmp_path):
    table, _ = _start(window, gui_dialogs, "none", FLAGS)
    other = tmp_path / "other.jser"
    window.series.saveJser(str(other))
    _select(table, ["a", "b"])
    save, reloads = Section.save, []

    def open_other(section, *args, **kwargs):
        save(section, *args, **kwargs)
        if section.n == 5 and not reloads:
            reloads.append("opened")
            window.openSeries(jser_fp=str(other), query_prev=False)
            reload = window.field.reload
            m.setattr(window.field, "reload",
                      lambda *a, **k: (reloads.append("reload"), reload(*a, **k)))

    with monkeypatch.context() as m:
        m.setattr(Section, "save", open_other)
        table.resolve_act.trigger()

    assert len(errors) == 1
    assert window.series.jser_fp == str(other)
    assert reloads == ["opened"]
    assert not window.series.modified
    assert window.field.series_states.undos == []
    assert _undo_redo(window) == (False, False)
    assert _resolved(window.series) == {"a": False, "b": False}


# --- the other commands that add their step first -----------------------------

def _run(window, monkeypatch, gui_dialogs, table, command, shift, writes):
    """Run a command that stops before (writes False) or after its change."""
    series = window.series
    with monkeypatch.context() as m:
        if command in COMMANDS:
            _select(table, ["a"])
            if writes == "replaced":
                _fail_after_replace(m, 5 + shift)
            elif writes:
                _fail_save(m, 5 + shift, writes=True)
            else:
                _fail_read(window, m, 5 + shift)
            getattr(table, COMMANDS[command]).trigger()
            return

        def stop(*args, **kwargs):
            _stop(command)

        if writes:
            m.setattr(table.manager, "updateObjects", stop)
            m.setattr(table.manager, "updateObjCols", stop)
            m.setattr(window.field, "deselectAllTraces", stop)
        else:
            m.setattr(series, "setAttr", stop)
            m.setattr(series, "removeUserCol", stop)
            m.setattr(type(series.object_groups), "renameGroup", stop)
            m.setattr(type(series.object_groups), "removeGroup", stop)
        try:
            OBJECT_COMMANDS[command](table, gui_dialogs)
        except Stopped as error:
            sys.excepthook(type(error), error, None)


@CHANGES
@pytest.mark.parametrize("command, writes", [
    *((c, w) for c in [*COMMANDS, *OBJECT_COMMANDS] for w in (False, True)),
    *((c, "replaced") for c in COMMANDS),
])
def test_a_command_that_stops_leaves_undo_and_redo_right(
        window, gui_dialogs, main_window_dialogs, edited, errors, monkeypatch,
        local_series_settings, command, writes, change):
    series = local_series_settings(window)
    flags = command in COMMANDS
    if not flags:
        series.setAttr(OBJECT, "locked", False)
        series.object_groups.add(GROUP, OBJECT)
        series.addUserCol(COLUMN, ["a", "b"])
        series.setOption("object_columns", [
            (name, True) for name, _ in series.getOption("object_columns")
        ])
    table, shift = _start(
        window, gui_dialogs, change, [(5, "a", False), (7, "other", False)],
        "flag" if flags else "object",
    )

    def state():
        if not flags:
            return _object_state(series)
        return [f.getList() for f in series.loadSection(5 + shift).flags]

    before = state()
    _run(window, monkeypatch, gui_dialogs, table, command, shift, writes)
    assert [type(e) for e in errors] == [Stopped]
    changed = bool(writes)
    assert (state() != before) == changed
    assert series.modified == changed
    assert _undo_redo(window) == (changed, not changed)
    if writes:
        window.undo_act.trigger()
        assert state() == before
    else:
        assert window.field.series_states.undos == []
        assert _redo_brings_the_flag(window)


@CHANGES
def test_a_flag_no_longer_in_the_file_leaves_redo(
        window, gui_dialogs, main_window_dialogs, errors, change):
    """Its row goes from the list. Nothing else changes."""
    table, shift = _start(window, gui_dialogs, change, FLAGS)
    section = window.series.loadSection(5 + shift)
    section.removeFlag(section.flags[0])
    section.save()
    assert ("a", False) in [r[1:] for r in _rows(table)]
    _select(table, ["a"])
    table.delete_act.trigger()

    assert errors == []
    assert [r[1:] for r in _rows(table)] == [("b", False)]
    assert not window.series.modified
    assert window.field.series_states.undos == []
    assert _undo_redo(window) == (False, True)
    assert _redo_brings_the_flag(window)


@pytest.fixture
def column_on_button(window, gui_dialogs, local_series_settings):
    """A categorical column that the current palette button has a value for.

        Returns:
            (tuple): the button, its value, and the open Object List
    """
    series = local_series_settings(window)
    series.addUserCol(COLUMN, ["a", "b"])
    name, index = series.palette_index
    button = series.palette_traces[name][index]
    value = {"user_columns": {COLUMN: "a"}}
    button.obj_defaults = {"user_columns": {COLUMN: "a"}}
    window.changeTracingTrace(button)
    table, _ = _start(window, gui_dialogs, "none", [], "object")
    return button, value, table


def test_a_column_delete_that_stops_at_its_log_entry_keeps_the_button_value(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, column_on_button):
    button, value, table = column_on_button
    series, field = window.series, window.field

    def defaults():
        return button.obj_defaults, field.tracing_trace.obj_defaults

    assert defaults() == (value, value)
    with monkeypatch.context() as m:
        m.setattr(series, "addLog", lambda *a, **k: _stop("log"))
        OBJECT_COMMANDS["Delete categorical column"](table, gui_dialogs)

    assert [type(e) for e in errors] == [Stopped]
    assert COLUMN not in series.user_columns
    assert defaults() == (None, None)
    assert series.modified
    window.undo_act.trigger()
    assert COLUMN in series.user_columns
    assert defaults() == (value, value)
    window.redo_act.trigger()
    assert COLUMN not in series.user_columns
    assert defaults() == (None, None)


def test_a_column_delete_that_changes_nothing_records_no_earlier_change(
        window, gui_dialogs, main_window_dialogs, errors, monkeypatch, column_on_button):
    button, value, table = column_on_button
    series = window.series
    # what an earlier column edit left behind
    series.addUserCol("earlier", ["x"])
    button.obj_defaults["user_columns"]["earlier"] = "x"
    series.removeUserCol("earlier")
    assert series.palette_column_changes
    with monkeypatch.context() as m:
        m.setattr(series, "removeUserCol", lambda *a, **k: _stop("column"))
        OBJECT_COMMANDS["Delete categorical column"](table, gui_dialogs)

    assert [type(e) for e in errors] == [Stopped]
    assert button.obj_defaults == value
    assert window.field.series_states.undos == []
    assert _undo_redo(window) == (False, True)
