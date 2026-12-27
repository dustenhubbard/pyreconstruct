"""`Undo` and `Redo` leave alone what was written without an undo step.

The first `Undo` on a section put back a copy of the whole section, made when
it was first seen. Labels imported later were not in it, so one drawing and
one `Undo` removed them, and `Redo` brought back only the drawing. A section
with nothing to undo now gets a new copy when its file holds something else,
and a label import ends the undo history, as an older step would go back to
before it.
"""
import os
import shutil

import pytest

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series, Transform
from PyReconstruct.modules.gui.dialog import FlagDialog
from tests import test_trace_import_rollback_gui as rollback
from tests import test_zarr_label_import_grid as grid
from tests.test_first_undo_object_list import (
    OTHER_SNUM, SCRIPTS, SNUM, _away, _file, _listed, _start)
from tests.test_undo_object_followups import _draw, _object_list

window, store, imports = rollback.window, rollback.store, grid.imports
pytestmark = pytest.mark.gui

LABEL = "autoseg_7"


@pytest.fixture
def seen(store, window, main_window_dialogs):
    """Both sections were shown, so each has the copy its first undo needs."""
    for snum in (SNUM, OTHER_SNUM):
        _start(window.series.loadSection(snum))
        window.changeSection(snum)
    _away(window)
    main_window_dialogs.linked_undo_responses = ["all"] * 9
    return window


def _written(window, snum=SNUM):
    """What the file has once saved, which the list has to match."""
    window.saveAllData()
    rows = _file(window.series, snum)
    listed = _listed(window.series, snum)
    assert {n: len(r) for n, r in rows.items()} == {n: len(t) for n, t in listed.items()}
    return rows


def _delete(window, monkeypatch, name):
    """Delete from the Object List, on every section."""
    _object_list(window, monkeypatch, [name])
    window.field.deleteObjects()


def _check_reopened(window, expected, snum=SNUM):
    window.saveAllData()
    window.series.saveJser()
    with Series.openJser(window.series.jser_fp, progress=NullProgressReporter) as opened:
        assert _file(opened, snum) == expected


# --------------------------------------------------------------------------
# Import labels
# --------------------------------------------------------------------------

def _import(window, dialogs, fp, route):
    if route == "menu":
        grid._menu_import(window, dialogs, fp, ["labels_x"])
        return
    layer = grid._show_labels(window, fp, "labels_x")
    if route == "every label":
        window.zarr_palette.bttn.click()
    else:
        layer.selected_ids = [7]
        window.importLabels()


@pytest.mark.parametrize("earlier", [None, "drawing", "undone drawing", "series"])
@pytest.mark.parametrize("snum", [SNUM, OTHER_SNUM], ids=["shown", "another section"])
@pytest.mark.parametrize("route", ["menu", "every label", "selected labels"])
def test_no_undo_or_redo_removes_a_label(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, snum, earlier
):
    window = seen
    window.changeSection(snum)
    if earlier in ("drawing", "undone drawing"):
        _draw(window, "earlier")
        if earlier == "undone drawing":
            window.undo()
    elif earlier == "series":
        _delete(window, monkeypatch, "BB")
        assert window.undo_act.isEnabled()
    window.changeSection(SNUM)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, snum), route)
    assert imports == [("labels_x", snum)]
    first = _written(window, snum)
    assert len(first[LABEL]) == 1

    window.changeSection(snum)
    assert not window.undo_act.isEnabled() and not window.redo_act.isEnabled()
    window.undo()
    window.undo(redo=True)
    assert _written(window, snum) == first
    _draw(window, "later")
    drawn = _written(window, snum)
    assert drawn == {**first, "later": drawn["later"]}
    for redo, expected in ((False, first), (True, drawn), (False, first)):
        window.undo(redo=redo)
        assert _written(window, snum) == expected
    _check_reopened(window, first, snum)


def test_the_lists_take_part_in_the_history_after_an_import(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """An open list keeps the history it was opened with."""
    window, field = seen, seen.field
    window.changeSection(SNUM)
    table = _object_list(window, monkeypatch, [LABEL])
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), "menu")
    first = _written(window)
    assert table.series_states is field.series_states
    field.deleteObjects()
    assert LABEL not in _written(window)
    window.undo()
    assert _written(window) == first


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_that_stopped_leaves_no_step_from_before_it(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route
):
    """The labels of this section are written, then the import fails."""
    window, run = seen, conversions.importSection

    def stopped(*args, **kwargs):
        run(*args, **kwargs)
        raise OSError("disk error")
    monkeypatch.setattr(conversions, "importSection", stopped)
    window.changeSection(SNUM)
    _draw(window, "earlier")
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    first = _written(window)
    assert LABEL in first
    window.undo()
    assert _written(window) == first


def test_an_import_of_a_missing_group_keeps_the_history(
    seen, main_window_dialogs, imports, tmp_path
):
    window = seen
    window.changeSection(SNUM)
    first = _written(window)
    _draw(window, "earlier")
    fp = grid._zarr(tmp_path, SNUM)
    grid._show_labels(window, fp, "labels_x")
    shutil.rmtree(os.path.join(fp, "labels_x"))
    window.importLabels(all=True)
    assert imports == []
    window.undo()
    assert _written(window) == first


# --------------------------------------------------------------------------
# any other edit without an undo step
# --------------------------------------------------------------------------


def _move(section):
    section.selected_traces = list(section.contours["BB"])
    section.translateTraces(0.25, 0.5)
    section.selected_traces = []


EDITS = {**SCRIPTS, "move": _move}


def _edit(window, change, snum=SNUM):
    section = window.series.loadSection(snum)
    EDITS[change](section)
    section.save()
    return _file(window.series, snum)


def _there_and_back(window, first):
    """`Undo` to the first state, `Redo`, and `Undo` again."""
    after = _written(window)
    assert after != first
    for redo, expected in ((False, first), (True, after), (False, first)):
        window.undo(redo=redo)
        assert _written(window) == expected
    _check_reopened(window, first)


@pytest.mark.parametrize("command", [None, {"name": "EE"}, {"color": (9, 8, 7)}],
                         ids=["delete", "rename", "color"])
@pytest.mark.parametrize("change", EDITS)
def test_an_edit_without_a_step_stays_after_a_series_command(
    seen, monkeypatch, change, command
):
    before = _file(seen.series)
    first = _edit(seen, change)
    assert first != before
    if command is None:
        _delete(seen, monkeypatch, "CC")
    else:
        states = seen.field.series_states
        seen.series.editObjectAttributes(["CC"], series_states=states, **command)
        seen.field.reload()
    _there_and_back(seen, first)


@pytest.mark.parametrize("how", ["reload", "go there", "flicker"])
def test_an_edit_without_a_step_stays_after_a_drawing(seen, how):
    window, field = seen, seen.field
    if how != "go there":
        window.changeSection(SNUM)
    if how == "flicker":
        window.changeSection(OTHER_SNUM)
    first = _edit(window, "rename")
    if how == "go there":
        window.changeSection(SNUM)
    else:
        field.reload()
    if how == "flicker":
        window.flickerSections()
    assert field.section.n == SNUM
    _draw(window, "later")
    _there_and_back(window, first)


@pytest.mark.parametrize("then", ["Redo", "a new drawing"])
@pytest.mark.parametrize("change", ["add", "delete", "move"])
def test_an_edit_made_after_an_undo_stays(seen, change, then):
    """`Redo` still waits when the edit is made."""
    window = seen
    window.changeSection(SNUM)
    _draw(window, "earlier")
    window.undo()
    _written(window)
    _away(window)
    first = _edit(window, change)
    window.changeSection(SNUM)
    if then == "Redo":
        window.undo(redo=True)
        drawn = _written(window)
        assert drawn == {**first, "earlier": drawn["earlier"]}
    else:
        _draw(window, "later")
    window.undo()
    assert _written(window) == first


def test_an_edit_without_a_step_stays_after_a_calibration(seen):
    first = _edit(seen, "add")
    seen.field.setMag(seen.field.section.mag * 2)
    seen.undo()
    assert _written(seen) == first


@pytest.mark.parametrize("what", ["transform", "flag"])
def test_a_transform_or_a_flag_without_a_step_stays(seen, what):
    window = seen
    section = window.series.loadSection(SNUM)
    if what == "transform":
        section.tform = Transform([1, 0, 0.5, 0, 1, 0.25])
    else:
        section.addFlag(Flag("later", 1, 1, SNUM, (255, 0, 0)))
    section.save()

    def held():
        window.saveAllData()
        q = window.series.loadSection(SNUM)
        return q.tform.getList(), q.tform_changed, [f.getList() for f in q.flags]
    first = held()
    window.changeSection(SNUM)
    _draw(window, "later")
    window.undo()
    assert held() == first


# --------------------------------------------------------------------------
# what still goes back
# --------------------------------------------------------------------------

@pytest.mark.parametrize("damaged", [False, True], ids=["gone", "damaged"])
def test_a_section_whose_copy_is_lost_gets_a_new_one(seen, damaged):
    window, first = seen, _file(seen.series)
    copy = window.field.series_states[SNUM].current_state.contours_fp
    if damaged:
        with open(copy, "w", encoding="utf-8") as f:
            f.write('{"contours": ')
    else:
        os.remove(copy)
    window.changeSection(SNUM)
    _draw(window, "later")
    window.undo()
    assert _written(window) == first


def test_undo_shows_again_what_a_visit_to_a_conflict_hid(seen):
    """Going to an import conflict hides the other traces, without a step."""
    window = seen
    flag = Flag("import-conflict_BB", 1, 1, SNUM, (255, 0, 0))
    section = window.series.loadSection(SNUM)
    section.addFlag(flag)
    section.save()
    window.changeSection(SNUM)
    hidden = lambda: {n for n, c in window.field.section.contours.items() for t in c if t.hidden}
    assert not hidden()
    window.field.findFlag(flag)
    window.seriesModified(True)  # as after any edit elsewhere
    window.saveAllData()
    _away(window)
    window.changeSection(SNUM)
    assert hidden() and "BB" not in hidden()
    _draw(window, "later")
    window.undo()
    assert not hidden()



def test_a_flag_edited_in_its_list_goes_back(seen, monkeypatch):
    """The list hands the history a section it has changed already."""
    window, field = seen, seen.field
    window.changeSection(SNUM)
    field.placeFlag("before", 50, 60, (255, 0, 0), "")
    window.saveAllData()
    field.clearStates()
    field.series_states[field.section]
    field.openList("flag")
    table = field.table_manager.tables["flag"][0]
    table.series_states = field.series_states
    flag = field.section.flags[-1]
    monkeypatch.setattr(table, "getSelected", lambda single=False: flag if single else [flag])
    monkeypatch.setattr(FlagDialog, "exec", lambda self: (
        ("after", (0, 255, 0), list(flag.comments), "", False), True))
    names = lambda: [f.name for f in window.series.loadSection(SNUM).flags][-1:]
    table.editFlag()
    assert names() == ["after"]
    window.undo()
    window.saveAllData()
    assert names() == ["before"]
