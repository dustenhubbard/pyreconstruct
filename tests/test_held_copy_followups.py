"""Three paths that changed a held copy, or data only a failed import had.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays shown as a held copy that refuses every
change (test_trace_import_rollback_gui.py). Unlock current section changed its
lock, a visit to an import-conflict flag changed its traces' visibility, and
the Object List offered, and Lock saved an attribute for, an object only the
failed import had. Each is driven through the real window, under both store
settings, and saved and opened on its own; each has a control on a section
that reads.
"""
import shutil

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series
from tests import test_trace_import_rollback_gui as rollback
from tests.test_trace_import_rollback_gui import (
    IMPORTED,
    LATER,
    MINE,
    _draw,
    _held,
    _held_copy,
    _notice,
    _on_mine,
    _read_again,
    _saved,
    _state,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui

CONFLICT = f"import-conflict_{MINE}"


def _reopened(window, tmp_path, label, read):
    """Save, then read(opened) from a copy of the .jser opened on its own."""
    series = window.series
    window.save_act.trigger()
    assert not series.modified and window._writeStoreSave(closing=True)
    copy = shutil.copyfile(series.jser_fp, tmp_path / f"{label}.jser")
    with Series.openJser(str(copy), progress=NullProgressReporter) as opened:
        return read(opened)


# Unlock current section


def _locked(window):
    """Save, then the lock in the first section's file. Read from the file:
    every section locks when a series opens (Series.openJser)."""
    import json
    import os

    series = window.series
    window.save_act.trigger()
    assert not series.modified
    first = sorted(series.sections)[0]
    with open(os.path.join(series.getwdir(), series.sections[first]), "rb") as f:
        return json.load(f)["align_locked"]


def test_unlock_current_section_on_a_held_copy_is_refused(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """Unlock current section on a held copy says why and changes nothing:
    the copy, the series data and the undo record. Save raises nothing, and
    saved and opened on its own, the series is as before. Read again, Unlock
    works and Save writes it to the section's file."""
    series = window.series
    first = sorted(series.sections)[0]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    assert window.field.section.align_locked
    before = _state(window)

    window.unlocksection_act.trigger()

    assert held_notices == [_notice(first)]
    assert window.field.section.align_locked
    assert series.data["sections"][first]["locked"]
    assert _state(window) == before
    assert _saved(window, tmp_path, "refused") == held
    assert _locked(window) is True
    assert raised[1:] == []

    # the control: read again, the same action unlocks and is saved
    _read_again(window, unreadable)
    window.unlocksection_act.trigger()
    assert held_notices == [_notice(first)]
    assert not window.field.section.align_locked
    assert not series.data["sections"][first]["locked"]
    assert _locked(window) is False
    assert raised[1:] == []


# A visit to an import-conflict flag


def _conflict_flag(window):
    """An import-conflict flag for MINE on the first section, saved."""
    x, y = _on_mine(window)
    window.field.placeFlag(CONFLICT, x + 80, y + 80, (255, 0, 0), "")
    window.save_act.trigger()


def _visit(window):
    first = sorted(window.series.sections)[0]
    flag = next(f for f in window.series.data["sections"][first]["flags"]
                if f.name == CONFLICT)
    window.setToFlag(flag)
    assert window.field.section.n == first


def _hidden(window):
    """{name: [hidden of each trace]} on the section shown."""
    return {
        name: [t.hidden for t in traces]
        for name, traces in window.field.section.contours.items()
    }


def _saved_hidden(window, tmp_path, label):
    first, second = sorted(window.series.sections)[:2]

    def read(opened):
        return {
            snum: sorted((t.name, t.hidden) for t in opened.loadSection(snum).tracesAsList())
            for snum in (first, second)
        }

    return _reopened(window, tmp_path, label, read)


def test_visiting_a_conflict_flag_on_a_held_copy_changes_no_trace(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """The visit goes to the flag and hides nothing on the held copy. A
    trace drawn on another section after it saves with no refusal, and the
    held section opens as it was."""
    series = window.series
    first, second = sorted(series.sections)[:2]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, _conflict_flag)
    assert IMPORTED in _held(window)[first]
    before = _state(window)
    shown = _hidden(window)
    view = list(series.window)

    _visit(window)

    assert series.window != view
    assert _hidden(window) == shown
    assert _state(window) == before
    assert held_notices == []

    # a change on a section that reads, then Save: nothing refused
    window.changeSection(second)
    _draw(window, LATER, offset=0.6)
    saved = _saved_hidden(window, tmp_path, "visited")
    assert raised[1:] == []
    assert all(not hidden for _, hidden in saved[first])
    assert (LATER, False) in saved[second]
    assert IMPORTED not in [name for name, _ in saved[first]]


def test_visiting_a_conflict_flag_on_a_section_that_reads_hides_the_rest(
        store, window, main_window_dialogs, held_notices, tmp_path):
    """The control: on a section that reads, the visit shows the conflict
    object alone, and Save raises nothing."""
    first = sorted(window.series.sections)[0]
    window.changeSection(first)
    _draw(window, MINE)
    _draw(window, LATER, offset=0.6)
    _conflict_flag(window)

    _visit(window)

    hidden = _hidden(window)
    assert hidden[MINE] == [False]
    assert all(all(h) for name, h in hidden.items() if name != MINE)
    saved = _saved_hidden(window, tmp_path, "control")
    assert (MINE, False) in saved[first]
    assert held_notices == []


# The Object List after a failed import


def _list(window, monkeypatch, names):
    """The Object List, open and focused, with names selected."""
    field = window.field
    table = field.table_manager.tables["object"][-1]
    monkeypatch.setattr(field.table_manager, "hasFocus", lambda: table)
    monkeypatch.setattr(table, "getSelected", lambda: list(names))
    return table


def _listed(table, name):
    return table.model.rowOf(name)[1]


def _attrs(window, tmp_path, label):
    return _reopened(window, tmp_path, label, lambda s: {
        n: s.obj_attrs.get(n, {}).get("locked") for n in (IMPORTED, MINE)
    })


@pytest.mark.parametrize("when", ["held", "read again"])
def test_the_object_list_offers_nothing_only_the_failed_import_had(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path, when):
    """The series data and the Object List, open since before the import or
    opened after it, have no row for the import's object, and Lock on its
    name changes nothing: no attribute, no undo step, no change to save.
    Lock on an object the series has still locks it."""
    series = window.series
    first = sorted(series.sections)[0]
    window.field.openList("object")
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    if when == "read again":
        _read_again(window, unreadable)
    assert IMPORTED in _held(window)[first] or when == "read again"

    assert IMPORTED not in series.data["objects"]
    assert MINE in series.data["objects"]
    assert not _listed(window.field.table_manager.tables["object"][0], IMPORTED)
    window.field.openList("object")
    table = _list(window, monkeypatch, [IMPORTED])
    assert not _listed(table, IMPORTED) and _listed(table, MINE)

    undos = list(window.field.series_states.undos)
    window.field.lockObjects()
    assert "locked" not in series.obj_attrs.get(IMPORTED, {})
    assert list(window.field.series_states.undos) == undos
    assert not series.modified
    assert _attrs(window, tmp_path, "ghost") == {IMPORTED: None, MINE: None}

    # the control: an object the series has
    _list(window, monkeypatch, [MINE])
    window.field.lockObjects()
    assert series.obj_attrs[MINE]["locked"] is True
    assert _attrs(window, tmp_path, "locked") == {IMPORTED: None, MINE: True}
    assert raised[1:] == []
    assert held_notices == []


# Object commands from the field after a failed import
#
# The held copy still shows the import's trace, and the field's object menu
# acts on the selected traces, not the Object List. A command there on a name
# only the failed import had is refused before it records anything.


def _menu_action(window, name):
    """An object menu action of the field, as the right-click menu has it."""
    return next(getattr(o, name) for o in (window, window.field) if hasattr(o, name))


def _select_in_field(window, names):
    field = window.field
    field.section.selected_traces = [
        t for n in names for t in field.section.contours[n]]
    assert field.table_manager.hasFocus() is None


def _recorded(window, tmp_path, label):
    """Save, then from a copy opened on its own: IMPORTED's and MINE's
    curation, lock and user columns, and the history lines naming each."""
    def read(opened):
        history = opened.getFullHistory()
        return {
            n: (opened.obj_attrs.get(n, {}).get("curation"),
                opened.obj_attrs.get(n, {}).get("locked"),
                opened.obj_attrs.get(n, {}).get("user_columns"),
                [log.event for log in history.all_logs if log.obj_name == n])
            for n in (IMPORTED, MINE)
        }
    return _reopened(window, tmp_path, label, read)


FIELD_COMMANDS = {
    "Curated": "curated_act",
    "Needs curation": "needscuration_act",
    "Blank": "blankcurate_act",
    "Lock": "lockobj_act",
}


@pytest.mark.parametrize("selection", [[IMPORTED], [IMPORTED, MINE]],
                         ids=["imported only", "with an object the series has"])
@pytest.mark.parametrize("command", list(FIELD_COMMANDS))
def test_a_field_object_command_on_a_name_only_the_failed_import_had_is_refused(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        command, selection):
    """Selected in the field on the held copy, the import's trace takes no
    object command: it says why, records no attribute, undo step or history
    line, and leaves nothing to save. Saved and opened on its own, the
    series is as a Save just before it left it."""
    series = window.series
    first = sorted(series.sections)[0]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    assert IMPORTED not in series.data["objects"]
    _select_in_field(window, selection)
    before = _state(window)
    undos = list(window.field.series_states.undos)

    _menu_action(window, FIELD_COMMANDS[command]).trigger()

    assert IMPORTED not in series.obj_attrs
    assert list(window.field.series_states.undos) == undos
    assert _state(window) == before
    assert not series.modified
    assert _saved(window, tmp_path, "refused") == held
    assert IMPORTED not in held["attrs"]
    assert IMPORTED not in held["history"]
    assert held_notices == [_notice(first)]
    assert raised[1:] == []


def test_curated_from_the_field_on_an_object_the_series_has_still_records(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """The control on the same held copy: Curated on a trace of an object
    the series has records its curation and says nothing."""
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    _select_in_field(window, [MINE])

    _menu_action(window, "curated_act").trigger()

    assert held_notices == []
    assert window.series.obj_attrs[MINE]["curation"][0] is True
    recorded = _recorded(window, tmp_path, "field")
    assert recorded[MINE][0][0] is True
    assert recorded[IMPORTED] == (None, None, None, [])
    assert raised[1:] == []


def test_curated_from_the_object_list_on_an_object_the_series_has_still_records(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """The Object List path on the held copy, unchanged: Curated on an
    object the series has records its curation."""
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    window.field.openList("object")
    _list(window, monkeypatch, [MINE])

    window.field.bulkCurate("Curated")

    assert held_notices == []
    recorded = _recorded(window, tmp_path, "list")
    assert recorded[MINE][0][0] is True
    assert recorded[IMPORTED] == (None, None, None, [])
    assert raised[1:] == []
