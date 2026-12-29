"""Undo and Redo reach what the lists changed after the sections changed.

Inserting, deleting or reordering sections starts a new undo history. The
lists kept the history from when they were opened, so an edit made from the
Flag List or the Object List after that could not be undone. The new history
also had no start for the section shown, so the first edit there raised.

Also here: an edit from the Flag List on a section with no history yet, and
Mark resolved on a flag that already is, which is not an edit.

Driven with a real window, the real lists and their own menu actions, and the
main window's Undo and Redo. Only the dialogs are answered here.
"""
import sys

import pytest
from PySide6.QtCore import Qt

from PyReconstruct.modules.datatypes import Flag, Section
from tests import test_trace_import_rollback_gui as rollback
from tests.test_section_renumber_unsaved import (
    open_section_table,
    select_section,
    tag_sections,
)
from tests.test_undo_object_followups import _draw, _traces

pytestmark = pytest.mark.gui

# the window on a quiet progress reporter
window = rollback.window

# the sections with a flag, before the change: shown in the field, and not
SHOWN, OTHER = 3, 5
FLAGS = {SHOWN: "on_shown", OTHER: "on_other"}
OBJECT = "d03p12"
GROUP, COLUMN = "undo_group", "undo_column"


@pytest.fixture(autouse=True)
def errors(window, monkeypatch):
    """Fail on what a menu action raised. The window's own hook opens an error
    box, which nothing here would close."""
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
    yield
    assert raised == []


def _add_flags(window, flags):
    """Put (section, name, resolved) flags on file and show SHOWN."""
    for snum, name, resolved in flags:
        section = window.series.loadSection(snum)
        section.addFlag(Flag(name, 1, 1, snum, (255, 0, 0), resolved=resolved))
        section.save()
    window.changeSection(SHOWN)
    window.field.reload()


def _open(window, kind):
    window.field.openList(kind)
    return window.field.table_manager.tables[kind][-1]


def _select(table, names):
    """Select the rows of the Flag List with these flag names."""
    table.table.clearSelection()
    mode = table.table.selectionMode()
    table.table.setSelectionMode(table.table.SelectionMode.MultiSelection)
    for row, flag in enumerate(table.displayed_flags):
        if flag.name in names:
            table.table.selectRow(row)
    table.table.setSelectionMode(mode)
    assert {f.name for f in table.getSelected()} == set(names)


def _on_file(window, near=9):
    """{section: its flags} on the first few sections, as saved."""
    window.saveAllData()
    return {
        n: [f.getList() for f in window.series.loadSection(n).flags]
        for n in sorted(window.series.sections)[:near]
    }


def _rows(table):
    return sorted((f.snum, f.name, f.resolved) for f in table.displayed_flags)


def _undo_redo(window):
    return window.undo_act.isEnabled(), window.redo_act.isEnabled()


def _prepare(window, change):
    """What a change needs before any list is opened."""
    if change == "reorder":
        # a gap at section 0, and no section locked
        window.changeSection(9)
        window.series.deleteSections([0])
        window.field.clearStates()
        tag_sections(window)
        window.field.reload()


def _change_sections(window, gui_dialogs, change):
    """Change the sections from the Section List, as its menu does."""
    sections = open_section_table(window)
    if change == "insert":
        select_section(sections, 1)
        gui_dialogs.responses.append((["", 1, 0.00254, 0.05], True))
        sections.insertabove_act.trigger()
        return 1
    if change == "delete":
        select_section(sections, 1)
        sections.delete_act.trigger()
        return 0
    sections.reordersections_act.trigger()
    return -1


@pytest.fixture
def edited(monkeypatch):
    """Answer the flag dialog with a new name, color and comment."""
    import PyReconstruct.modules.gui.table.flag as module

    monkeypatch.setattr(module.FlagDialog, "exec", lambda self: (
        ("renamed", (0, 255, 0), [], "looked at", False), True,
    ))


COMMANDS = {
    "edit": "editattribtues_act",
    "resolve": "resolve_act",
    "delete": "delete_act",
    "delete by name": "deletematchname_act",
}


def _check_undo_and_redo(window, dialogs, table, command, name):
    """Run a Flag List command, then undo and redo it from the main window."""
    before, rows = _on_file(window), _rows(table)
    _select(table, [name])
    getattr(table, COMMANDS[command]).trigger()
    after, new_rows = _on_file(window), _rows(table)
    assert after != before and new_rows != rows
    assert window.undo_act.isEnabled()
    assert not window.redo_act.isEnabled()

    dialogs.linked_undo_responses = ["all", "all"]
    window.undo_act.trigger()
    assert _on_file(window) == before
    assert _rows(table) == rows
    assert window.redo_act.isEnabled()

    window.redo_act.trigger()
    assert _on_file(window) == after
    assert _rows(table) == new_rows
    assert _undo_redo(window) == (True, False)


@pytest.mark.parametrize("where", [SHOWN, OTHER], ids=["shown", "other"])
@pytest.mark.parametrize("opened", ["before", "after"])
@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize("change", ["insert", "reorder"])
def test_a_flag_list_edit_is_undone_after_the_sections_change(
        window, gui_dialogs, main_window_dialogs, edited,
        change, command, opened, where):
    _prepare(window, change)
    _add_flags(window, [(n, name, False) for n, name in FLAGS.items()])
    # a step from before the change, which must not come back
    window.field.placeFlag("placed", 5, 5, (255, 0, 0), "")
    assert window.undo_act.isEnabled()

    table = _open(window, "flag") if opened == "before" else None
    shift = _change_sections(window, gui_dialogs, change)
    assert gui_dialogs.notices == []
    assert window.field.section.n == SHOWN + shift
    assert _undo_redo(window) == (False, False)
    if table is None:
        table = _open(window, "flag")
    assert _rows(table) == [
        (SHOWN + shift, "on_shown", False),
        (SHOWN + shift, "placed", False),
        (OTHER + shift, "on_other", False),
    ]

    _check_undo_and_redo(
        window, main_window_dialogs, table, command, FLAGS[where]
    )
    main_window_dialogs.linked_undo_responses = ["all"]
    window.undo_act.trigger()
    # nothing from before the change is left to undo
    assert not window.undo_act.isEnabled()


def test_a_flag_list_edit_is_undone_after_a_section_is_deleted(
        window, gui_dialogs, main_window_dialogs):
    _prepare(window, "delete")
    tag_sections(window)
    _add_flags(window, [(n, name, False) for n, name in FLAGS.items()])
    table = _open(window, "flag")
    _change_sections(window, gui_dialogs, "delete")
    assert 1 not in window.series.sections
    _check_undo_and_redo(
        window, main_window_dialogs, table, "delete", FLAGS[OTHER]
    )


@pytest.mark.parametrize("command", COMMANDS)
def test_a_flag_on_the_inserted_section_is_edited_and_undone(
        window, gui_dialogs, main_window_dialogs, edited, command):
    _add_flags(window, [(n, name, False) for n, name in FLAGS.items()])
    table = _open(window, "flag")
    _change_sections(window, gui_dialogs, "insert")
    section = window.series.loadSection(1)
    assert section.src == "no-image"
    section.addFlag(Flag("on_new", 1, 1, 1, (255, 0, 0)))
    section.save()
    table.refresh_act.trigger()

    _check_undo_and_redo(window, main_window_dialogs, table, command, "on_new")


@pytest.mark.parametrize("command", COMMANDS)
def test_a_flag_on_a_section_not_visited_is_edited_and_undone(
        window, main_window_dialogs, edited, command):
    """With no section inserted or renumbered."""
    _add_flags(window, [(n, name, False) for n, name in FLAGS.items()])
    table = _open(window, "flag")
    _check_undo_and_redo(
        window, main_window_dialogs, table, command, FLAGS[OTHER]
    )


# --- the Object List's own commands ------------------------------------------

def _check_box(table, header, state):
    model = table.model
    index = model.index(
        model.rowOf(OBJECT)[0], table.horizontal_headers.index(header)
    )
    model.setData(index, state, Qt.CheckStateRole)


def _object_state(series):
    groups = series.object_groups
    return (
        bool(series.getAttr(OBJECT, "locked")),
        series.getAttr(OBJECT, "curation"),
        {g: sorted(groups.getGroupObjects(g)) for g in groups.getGroupList()},
        dict(series.user_columns),
    )


OBJECT_COMMANDS = {
    "Locked box": lambda t, d: _check_box(t, "Locked", Qt.CheckState.Checked),
    "CR box": lambda t, d: _check_box(t, "CR", Qt.CheckState.Checked),
    "Rename group": lambda t, d: (
        d.responses.append(([GROUP, "renamed"], True)),
        t.renamegroup_act.trigger(),
    ),
    "Delete group": lambda t, d: (
        d.responses.append(([GROUP], True)), t.deletegroup_act.trigger(),
    ),
    "Delete categorical column": lambda t, d: (
        d.responses.append(([COLUMN], True)), t.removecolumn_act.trigger(),
    ),
}


@pytest.mark.parametrize("command", OBJECT_COMMANDS)
@pytest.mark.parametrize("change", ["insert", "reorder"])
def test_an_object_list_edit_is_undone_after_the_sections_change(
        window, gui_dialogs, main_window_dialogs, local_series_settings,
        change, command):
    series = local_series_settings(window)
    _prepare(window, change)
    window.changeSection(SHOWN)
    series.setAttr(OBJECT, "locked", False)
    series.object_groups.add(GROUP, OBJECT)
    series.addUserCol(COLUMN, ["a", "b"])
    series.setOption("object_columns", [
        (name, True) for name, _ in series.getOption("object_columns")
    ])
    _change_sections(window, gui_dialogs, change)
    table = _open(window, "object")
    assert _undo_redo(window) == (False, False)

    before = _object_state(series)
    OBJECT_COMMANDS[command](table, gui_dialogs)
    after = _object_state(series)
    assert after != before
    assert _undo_redo(window) == (True, False)
    window.undo_act.trigger()
    assert _object_state(series) == before
    assert _undo_redo(window) == (False, True)
    window.redo_act.trigger()
    assert _object_state(series) == after


# --- the Trace List: edits on the section shown -------------------------------

@pytest.mark.parametrize("command", ["Delete", "Hidden box"])
@pytest.mark.parametrize("change", ["insert", "reorder", "delete"])
def test_a_trace_list_edit_is_undone_after_the_sections_change(
        window, gui_dialogs, monkeypatch, change, command):
    """The section shown was not opened again since the change."""
    _prepare(window, change)
    if change == "delete":
        tag_sections(window)
    window.changeSection(SHOWN)
    _draw(window, "drawn")
    table = _open(window, "trace")
    _change_sections(window, gui_dialogs, change)
    # the field acts on the rows of the list that has the focus
    monkeypatch.setattr(
        window.field.table_manager, "hasFocus", lambda: table
    )
    assert _undo_redo(window) == (False, False)
    (row,) = [
        r for r in range(table.table.rowCount())
        if table.table.item(r, 0).text() == "drawn"
    ]

    def hidden():
        return [t.hidden for t in _traces(window, "drawn")]

    assert hidden() == [False]
    if command == "Delete":
        table.table.selectRow(row)
        table.backspace()
        after = []
    else:
        column = table.horizontal_headers.index("Hidden")
        table.table.item(row, column).setCheckState(Qt.CheckState.Checked)
        after = [True]
    assert hidden() == after
    assert _undo_redo(window) == (True, False)
    window.undo_act.trigger()
    assert hidden() == [False]
    assert _undo_redo(window) == (False, True)
    window.redo_act.trigger()
    assert hidden() == after


@pytest.mark.parametrize("shown", [1, 2], ids=["deleted", "kept"])
def test_deleting_sections_leaves_a_section_that_can_be_edited(
        window, gui_dialogs, shown):
    _prepare(window, "delete")
    tag_sections(window)
    window.changeSection(shown)
    _change_sections(window, gui_dialogs, "delete")
    assert window.field.section.n == (0 if shown == 1 else shown)
    _draw(window, "drawn")
    assert _undo_redo(window) == (True, False)
    window.undo_act.trigger()
    assert _traces(window, "drawn") == []


# --- a flag marked as it already is ------------------------------------------

@pytest.fixture
def saves(monkeypatch):
    """The numbers of the sections saved."""
    seen = []
    save = Section.save

    def counting(self, *args, **kwargs):
        seen.append(self.n)
        return save(self, *args, **kwargs)

    monkeypatch.setattr(Section, "save", counting)
    return seen


def _steps(states):
    return len(states.undos), {
        n: len(states[n].undo_states) for n in states if states[n].undo_states
    }


@pytest.mark.parametrize("resolved", [True, False], ids=["resolved", "unresolved"])
def test_marking_flags_as_they_are_changes_nothing(
        window, main_window_dialogs, saves, resolved):
    _add_flags(window, [
        (SHOWN, "one", resolved), (OTHER, "two", resolved), (7, "extra", resolved),
    ])
    table = _open(window, "flag")
    table.displayresolved_act.trigger()
    # an edit taken back, so there is something to redo
    _select(table, ["extra"])
    table.delete_act.trigger()
    deleted = _on_file(window)
    window.undo_act.trigger()
    before, rows = _on_file(window), _rows(table)
    assert _undo_redo(window) == (False, True)
    states = window.field.series_states
    steps = _steps(states)
    window.seriesModified(False)
    saves.clear()

    _select(table, ["one", "two"])
    (table.resolve_act if resolved else table.unresolved_act).trigger()

    assert saves == []
    assert not window.series.modified
    assert _steps(states) == steps
    assert _undo_redo(window) == (False, True)
    assert _on_file(window) == before and _rows(table) == rows
    window.redo_act.trigger()
    assert _on_file(window) == deleted


@pytest.mark.parametrize("resolved", [True, False], ids=["resolved", "unresolved"])
def test_a_mixed_selection_adds_a_step_only_where_a_flag_changed(
        window, main_window_dialogs, saves, resolved):
    _add_flags(window, [
        (SHOWN, "as_is", resolved),
        (OTHER, "both_as_is", resolved), (OTHER, "both_changed", not resolved),
        (7, "changed", not resolved),
    ])
    table = _open(window, "flag")
    table.displayresolved_act.trigger()
    before, rows = _on_file(window), _rows(table)
    states = window.field.series_states
    window.seriesModified(False)
    saves.clear()

    _select(table, ["as_is", "both_as_is", "both_changed", "changed"])
    (table.resolve_act if resolved else table.unresolved_act).trigger()

    assert saves == [OTHER, 7]
    assert window.series.modified
    assert _steps(states) == (1, {OTHER: 1, 7: 1})
    assert set(states.undos[-1].undo_lens) == {OTHER, 7}
    assert {r[2] for r in _rows(table)} == {resolved}
    # a flag left as it was gets no comment
    comments = {
        f[1]: len(f[5]) for flags in _on_file(window).values() for f in flags
    }
    assert comments == {"as_is": 0, "both_as_is": 0, "both_changed": 1, "changed": 1}

    window.undo_act.trigger()
    assert _on_file(window) == before and _rows(table) == rows
    assert _undo_redo(window) == (False, True)
