"""`Undo` and `Redo` leave alone what was written without an undo step.

The first `Undo` on a section put back a copy of the whole section, made when
it was first seen. Labels imported later were not in it, so one drawing and
one `Undo` removed them, and `Redo` brought back only the drawing. A section
with nothing to undo now gets a new copy when its file holds something else,
and a label import that added a trace ends the undo history, as an older step
would go back to before it.
"""
import os
import shutil
import sys

import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.func.state_manager import FieldState, SectionStates, SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Section, Series, Transform
from PyReconstruct.modules.gui.dialog import FlagDialog
from tests import test_trace_import_rollback_gui as rollback
from tests import test_undo_delete_restores_object as deletes
from tests import test_zarr_label_import_grid as grid
from tests.test_first_undo_object_list import (
    OTHER_SNUM, SCRIPTS, SNUM, _away, _file, _listed, _start)
from tests.test_undo_object_followups import _delete as _delete_traces
from tests.test_undo_object_followups import _draw, _object_list, _traces

window, store, imports = rollback.window, rollback.store, grid.imports
full_object = deletes.full_object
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


def test_the_time_of_a_transform_put_back_without_a_step_stays(seen):
    """The matrix is the one the copy has; only the time it changed is new."""
    window = seen
    section = window.series.loadSection(SNUM)
    old = section.tform.copy()
    section.tform = Transform([1, 0, 0.5, 0, 1, 0.25])
    section.tform = old
    section.save()
    first = section.tform_changed
    assert first and section.tform.equals(old)
    window.changeSection(SNUM)
    _draw(window, "later")
    window.undo()
    window.saveAllData()
    assert window.series.loadSection(SNUM).tform_changed == first


# --------------------------------------------------------------------------
# what still goes back
# --------------------------------------------------------------------------

@pytest.mark.parametrize("damaged", [
    None, '{"contours": ', "[]", '{"contours": {"BB": [null]}}', '{"contours": {"BB": null}}',
], ids=["gone", "cut off", "a list", "an empty row", "no rows"])
def test_a_section_whose_copy_is_lost_gets_a_new_one(seen, damaged):
    window, first = seen, _file(seen.series)
    window.changeSection(SNUM)  # found equal to its copy
    _away(window)
    copy = window.field.series_states[SNUM].current_state.contours_fp
    if damaged:
        with open(copy, "w", encoding="utf-8") as f:
            f.write(damaged)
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


def test_a_section_that_differs_in_hiding_alone_is_compared_once(seen, monkeypatch):
    """Comparing a large section at every move to it is slow. An edit made
    since is still seen."""
    window, read, contours = seen, [], FieldState.getContours
    section = window.series.loadSection(SNUM)
    for trace in section.contours["BB"]:
        trace.setHidden(True)
    section.save()
    monkeypatch.setattr(
        FieldState, "getContours", lambda state: read.append(state) or contours(state))
    for expected in (1, 1):
        window.changeSection(SNUM)
        _away(window)
        assert len(read) == expected
    first = _edit(window, "add")
    window.changeSection(SNUM)
    assert len(read) == 2
    _draw(window, "later")
    window.undo()
    assert _written(window) == first


# --------------------------------------------------------------------------
# the Flag List
# --------------------------------------------------------------------------

def _flag_list(window, monkeypatch):
    """Open the Flag List. What it returns edits the flag `before` there, as
    double-clicking its row does."""
    field = window.field
    field.openList("flag")
    table = field.table_manager.tables["flag"][0]
    monkeypatch.setattr(FlagDialog, "exec", lambda self: (
        ("after", (0, 255, 0), [], "", False), True))

    def edit():
        rows = [i for i, f in enumerate(table.displayed_flags) if f.name == "before"]
        assert len(rows) == 1
        table.table.selectRow(rows[0])
        table.editFlag()
    return edit


def _flags(series, snum=SNUM):
    return [f.name for f in series.loadSection(snum).flags][-1:]


def _placed(window):
    """A flag on a section that is shown before it is edited."""
    section = window.series.loadSection(SNUM)
    section.addFlag(Flag("before", 1, 1, SNUM, (255, 0, 0)))
    section.save()
    window.changeSection(SNUM)


def test_a_flag_edited_in_its_list_goes_back(seen, monkeypatch):
    """The list hands the history a section it has changed already."""
    window = seen
    _placed(window)
    _away(window)
    window.changeSection(SNUM)
    _flag_list(window, monkeypatch)()
    assert _flags(window.series) == ["after"]
    window.undo()
    window.saveAllData()
    assert _flags(window.series) == ["before"]


@pytest.mark.parametrize("opened", ["before", "after"])
@pytest.mark.parametrize("snum", [SNUM, OTHER_SNUM], ids=["same section", "another section"])
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_a_flag_edited_after_an_import_goes_back(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, snum, opened
):
    """The flag is on a section shown before the import and not since."""
    window = seen
    _placed(window)
    _away(window)
    if opened == "before":
        edit = _flag_list(window, monkeypatch)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, snum), route)
    if opened == "after":
        edit = _flag_list(window, monkeypatch)
    first = _written(window, snum)
    assert LABEL in first
    edit()
    assert _flags(window.series) == ["after"]
    for redo, name in ((False, "before"), (True, "after"), (False, "before")):
        window.undo(redo=redo)
        window.saveAllData()
        assert _flags(window.series) == [name]
    _check_reopened(window, first, snum)
    with Series.openJser(window.series.jser_fp, progress=NullProgressReporter) as opened_again:
        assert _flags(opened_again) == ["before"]


# --------------------------------------------------------------------------
# an import that fails
# --------------------------------------------------------------------------

def _damaged(fp, z=0):
    """Damage the one stored chunk of a section's labels."""
    chunk = os.path.join(fp, "labels_x", f"{z}.0.0")
    assert os.path.isfile(chunk)
    with open(chunk, "wb") as f:
        f.write(b"no chunk")
    return fp


def _two(tmp_path, blank=None):
    """Label 7 on both sections, or on all but the slice `blank`."""
    zg = zarr.open_group(str(tmp_path / "two.zarr"), mode="w")
    raw = zg.create_dataset("raw", shape=(2, 100, 100), dtype=np.uint8)
    raw.attrs.update({
        "voxel_size": [50, 4, 4], "offset": [0, 0, 0], "true_mag": 0.004,
        "window": [0, 0, 0.4, 0.4], "sections": [SNUM, OTHER_SNUM],
        "alignment": {str(n): Transform.identity().getList() for n in (SNUM, OTHER_SNUM)},
    })
    labels = zg.create_dataset(
        "labels_x", shape=(2, 100, 100), chunks=(1, 50, 50), dtype=np.uint64)
    labels[:, 20:40, 20:40] = 7
    if blank is not None:
        labels[blank] = 0
    labels.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})
    return str(tmp_path / "two.zarr")


def _bytes(series, snum):
    with open(os.path.join(series.getwdir(), series.sections[snum]), "rb") as f:
        return f.read()


@pytest.mark.parametrize("route, how", [
    (route, how) for route in ("menu", "every label") for how in (
        "blank", "specks", "damaged chunk", "worker")
] + [("menu", "a file out of reach"), ("menu", "no such group"), ("selected labels", "no such label")])
def test_an_import_that_adds_nothing_keeps_the_history(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, how
):
    """Section 62 was never saved, so a save would change its file."""
    window, series = seen, seen.series
    fp = grid._zarr(tmp_path, 62, at=(20, 22) if how == "specks" else (20, 40))
    labels = zarr.open_group(fp, mode="a")["labels_x"]
    if how == "blank":
        labels[:] = 0
    elif how == "no such label":
        labels[:] = 8 * (labels[:] > 0)
    elif how in ("damaged chunk", "a file out of reach"):
        _damaged(fp)
    elif how == "worker":
        def failed(*args, **kwargs):
            raise OSError("not started")
        monkeypatch.setattr(conversions, "importSection", failed)
    window.changeSection(SNUM)
    first = _written(window)
    _draw(window, "earlier")
    drawn = _written(window)
    _away(window)  # the overlay would show an error for the damaged labels
    untouched, away = _bytes(series, 62), series.loadSection(63).filepath
    if how == "a file out of reach":
        os.rename(away, away + ".away")
    if how == "no such group":
        shutil.move(os.path.join(fp, "labels_x"), str(tmp_path / "labels_x"))
    _import(window, main_window_dialogs, fp, route)
    if how == "a file out of reach":
        os.rename(away + ".away", away)
    assert _bytes(series, 62) == untouched
    window.changeSection(SNUM)
    assert _written(window) == drawn
    assert window.undo_act.isEnabled()
    for redo, expected in ((False, first), (True, drawn), (False, first)):
        window.undo(redo=redo)
        assert _written(window) == expected


@pytest.mark.parametrize("other", ["damaged", "blank"])
@pytest.mark.parametrize("without", [0, 1])
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_that_adds_to_one_of_two_sections_starts_the_history_over(
    seen, main_window_dialogs, imports, tmp_path, route, without, other
):
    window, series, snums = seen, seen.series, (SNUM, OTHER_SNUM)
    fp = _two(tmp_path, without if other == "blank" else None)
    if other == "damaged":
        _damaged(fp, without)
    window.changeSection(SNUM)
    _draw(window, "earlier")
    _away(window)
    # what a save would put in the current form
    with open(series.loadSection(snums[without]).filepath, "ab") as f:
        f.write(b" ")
    untouched = _bytes(series, snums[without])
    _import(window, main_window_dialogs, fp, route)
    assert _bytes(series, snums[without]) == untouched
    window.changeSection(SNUM)
    first = {n: _written(window, n) for n in snums}
    assert [LABEL in rows for rows in first.values()] == [bool(without), not without]
    assert not window.undo_act.isEnabled()
    _draw(window, "later")
    window.undo()
    assert {n: _written(window, n) for n in first} == first


def test_a_label_save_that_fails_starts_the_history_over(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """It can have written the file before it failed."""
    window, save = seen, Section.save
    _draw(window, "earlier")

    def fails(section, *args, **kwargs):
        if LABEL in section.contours:
            raise OSError("disk full")
        return save(section, *args, **kwargs)
    monkeypatch.setattr(Section, "save", fails)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), "menu")
    assert LABEL not in _file(window.series)
    assert not window.undo_act.isEnabled()


@pytest.mark.parametrize("route", ["menu", "selected labels"])
def test_an_import_that_raises_starts_the_history_over(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route
):
    window, run = seen, conversions.ThreadPoolProgBar.startAll

    def raises(pool, *args):
        run(pool, *args)
        raise RuntimeError("no window")
    monkeypatch.setattr(conversions.ThreadPoolProgBar, "startAll", raises)
    window.changeSection(OTHER_SNUM)
    _draw(window, "earlier")
    _away(window)
    with pytest.raises(RuntimeError, match="no window"):
        _import(window, main_window_dialogs, grid._zarr(tmp_path, OTHER_SNUM), route)
    window.changeSection(OTHER_SNUM)
    first = _written(window, OTHER_SNUM)
    assert LABEL in first
    _draw(window, "later")
    window.undo()
    assert _written(window, OTHER_SNUM) == first
    window.undo()
    assert _written(window, OTHER_SNUM) == first


@pytest.mark.parametrize("earlier", [False, True], ids=["no step", "after a step"])
@pytest.mark.parametrize("unreadable", [SNUM, OTHER_SNUM], ids=["the B section", "the section"])
@pytest.mark.parametrize("route", ["menu", "selected labels"])
def test_drawing_after_a_failed_reload_of_an_import_goes_back(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, unreadable, earlier
):
    """The import went well, then one of the two sections held can't be read."""
    window, load = seen, seen.series.loadSection
    window.changeSection(SNUM)
    window.changeSection(OTHER_SNUM)
    assert window.field.b_section.n == SNUM
    if earlier:
        _draw(window, "earlier")
        window.field.placeFlag("earlier", 50, 60, (255, 0, 0), "")
    labeled = OTHER_SNUM if unreadable == SNUM else 61

    def failing(snum):
        if snum == unreadable and imports:
            raise OSError("not readable")
        return load(snum)
    with monkeypatch.context() as m:
        m.setattr(window.series, "loadSection", failing)
        with pytest.raises(OSError, match="not readable"):
            _import(window, main_window_dialogs, grid._zarr(tmp_path, labeled), route)
    first = {n: _file(window.series, n) for n in (SNUM, OTHER_SNUM, labeled)}
    assert LABEL in first[labeled] and ("earlier" in first[OTHER_SNUM]) is earlier
    ids = dict(window.series.data.object_ids.placed)
    _draw(window, "later")
    drawn = _written(window, OTHER_SNUM)
    assert drawn == {**first[OTHER_SNUM], "later": drawn["later"]}
    for redo, expected in ((False, first[OTHER_SNUM]), (True, drawn), (False, first[OTHER_SNUM])):
        window.undo(redo=redo)
        assert _written(window, OTHER_SNUM) == expected
    if earlier:  # the object comes back with the id it had
        _delete_traces(window, _traces(window, "earlier"))
        assert "earlier" not in _written(window, OTHER_SNUM)
        window.undo()
    window.undo()  # no step from before the import is left
    assert {n: _written(window, n) for n in first} == first
    assert ("earlier" in _flags(window.series, OTHER_SNUM)) is earlier
    assert window.series.data.object_ids.placed == ids


def test_a_section_out_of_reach_while_the_history_starts_over_keeps_its_labels(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """It is not on the screen, and its labels and a trace drawn before the
    import came after the copy it had."""
    window, series, load = seen, seen.series, seen.series.loadSection
    window.changeSection(SNUM)
    _draw(window, "earlier")
    window.field.placeFlag("before", 50, 60, (255, 0, 0), "")
    window.saveAllData()
    _away(window)
    edit = _flag_list(window, monkeypatch)
    run, lost = conversions.ThreadPoolProgBar.startAll, []

    def run_and_lose(pool, *args):
        done = run(pool, *args)
        lost.append(SNUM)
        return done

    def failing(snum):
        if snum in lost:
            raise OSError("not readable")
        return load(snum)
    with monkeypatch.context() as m:
        m.setattr(series, "loadSection", failing)
        m.setattr(conversions.ThreadPoolProgBar, "startAll", run_and_lose)
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), "menu")
    first = _file(series)
    assert LABEL in first and "earlier" in first
    assert not window.field.series_states[SNUM].initialized
    edit()
    window.undo()
    assert _written(window) == first
    window.changeSection(SNUM)
    _draw(window, "later")
    window.undo()
    assert _written(window) == first


def _draw_and_go_back(window):
    """On the section shown: a drawing has its undo step, whatever came before."""
    snum = window.field.section.n
    first = _written(window, snum)
    _draw(window, "later")
    drawn = _written(window, snum)
    assert drawn == {**first, "later": drawn["later"]}
    for redo, expected in ((False, first), (True, drawn), (False, first)):
        window.undo(redo=redo)
        assert _written(window, snum) == expected


@pytest.mark.parametrize("earlier", [False, True], ids=["no step", "after a step"])
@pytest.mark.parametrize("what", ["the folder", "the section", "the B section", "damaged"])
@pytest.mark.parametrize("route", ["menu", "selected labels"])
def test_drawing_after_the_files_were_out_of_reach_goes_back(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, what, earlier
):
    """The import went well. Then the files of the sections held, their copies
    too, are gone or damaged while the history starts over, and come back."""
    window, series = seen, seen.series
    window.changeSection(SNUM)
    window.changeSection(OTHER_SNUM)
    if earlier:
        _draw(window, "earlier")
        window.saveAllData()
    folder, copies = series.getwdir(), series.hidden_dir
    if what == "the folder":
        gone = [folder]
    else:
        name = series.sections[SNUM if what == "the B section" else OTHER_SNUM]
        gone = [os.path.join(folder, name), os.path.join(copies, name + ".s0")]
    run = conversions.ThreadPoolProgBar.startAll

    def run_and_lose(pool, *args):
        done = run(pool, *args)
        for path in gone:
            os.rename(path, path + ".gone")
            if what == "damaged":
                with open(path, "w") as f:
                    f.write("{")
        return done
    with monkeypatch.context() as m:
        m.setattr(conversions.ThreadPoolProgBar, "startAll", run_and_lose)
        with pytest.raises((OSError, ValueError)):
            _import(window, main_window_dialogs, grid._zarr(tmp_path, 62), route)
    for path in gone:
        os.replace(path + ".gone", path)
    states = window.field.series_states
    assert states[SNUM].initialized and states[OTHER_SNUM].initialized
    assert states.undos == states[OTHER_SNUM].undo_states == []
    assert ("earlier" in _file(series, OTHER_SNUM)) is earlier
    _draw_and_go_back(window)
    window.undo()  # no step from before the import is left
    assert ("earlier" in _written(window, OTHER_SNUM)) is earlier
    window.changeSection(SNUM)
    _draw_and_go_back(window)
    assert len(_file(series, 62)[LABEL]) == 1


def test_drawing_after_an_import_goes_back_with_one_section_shown_so_far(
    store, window, main_window_dialogs, imports, tmp_path
):
    snum = window.field.section.n
    assert window.field.b_section is None
    _import(window, main_window_dialogs, grid._zarr(tmp_path, snum), "menu")
    assert LABEL in _written(window, snum)
    _draw_and_go_back(window)


def test_an_interrupt_while_the_history_starts_over_leaves_drawing_as_it_was(
    seen, main_window_dialogs, imports, tmp_path
):
    """Ctrl+C at each line of it in turn."""
    window, series = seen, seen.series
    window.changeSection(SNUM)
    window.changeSection(OTHER_SNUM)
    fp, code = grid._zarr(tmp_path, 62), SeriesStates.startOver.__code__
    stopped = 0
    while True:
        line = 0

        def stop(frame, event, arg):
            nonlocal line
            if frame.f_code is not code:
                return None
            if event == "line":
                line += 1
                if line > stopped:
                    raise KeyboardInterrupt
            return stop
        _draw(window, "earlier")
        before = sys.gettrace()
        sys.settrace(stop)
        try:
            _import(window, main_window_dialogs, fp, "menu")
        except KeyboardInterrupt:
            pass
        else:
            break
        finally:
            sys.settrace(before)
        stopped += 1
        assert len(_file(series, 62)[LABEL]) == stopped
        for snum in (window.field.b_section.n, window.field.section.n):
            assert window.field.series_states[snum].initialized
        _draw_and_go_back(window)
    assert stopped > 10
    assert not window.undo_act.isEnabled()


@pytest.mark.parametrize("error", [KeyboardInterrupt, MemoryError], ids=["an interrupt", "a failed copy"])
def test_a_deleted_object_comes_back_whole_if_the_history_did_not_start_over(
    store, window, main_window_dialogs, imports, tmp_path, monkeypatch, full_object, error
):
    """The error comes once the first copy is made, or instead of it. The old
    steps are still there, and so is all they need: links, and that the group
    two deletes emptied was hidden."""
    series, name, group = window.series, deletes.NAME, deletes.GROUP
    home, away = window.field.section.n, 60
    window.changeSection(away)
    _draw(window, "second", {"groups": [group]})
    series.groups_visibility[group] = False
    for snum, gone in ((home, name), (away, "second")):
        window.changeSection(snum)
        _delete_traces(window, _traces(window, gone))
    window.changeSection(home)
    initialize = SectionStates.initialize

    def fails(states, *args, **kwargs):
        if error is KeyboardInterrupt or not kwargs.get("in_memory"):
            initialize(states, *args, **kwargs)
        if kwargs.get("in_memory"):
            raise error
    with monkeypatch.context() as m:
        m.setattr(SectionStates, "initialize", fails)
        with pytest.raises(error):
            _import(window, main_window_dialogs, grid._zarr(tmp_path, 62), "selected labels")
    assert LABEL in _file(series, 62) and name not in series.data["objects"]
    window.undo()
    assert deletes._object(series) == full_object
    assert series.groups_visibility[group] is False
    window.saveAllData()
    series.saveJser(str(tmp_path / "saved.jser"))
    with Series.openJser(str(tmp_path / "saved.jser"), progress=NullProgressReporter) as opened:
        assert deletes._object(opened) == full_object

    # an import that does start over leaves none of it behind
    states, other = window.field.series_states, full_object["hosts"][0]
    main_window_dialogs.linked_undo_responses = ["all"]
    for gone in (name, other):
        series.deleteObjects([gone], states)
    window.field.reload()
    window.undo()
    assert states.undos and states.redos and series.emptied_group_viz
    _import(window, main_window_dialogs, grid._zarr(tmp_path, 62, name="again.zarr"), "selected labels")
    assert states.undos == states.redos == [] and series.emptied_group_viz == {}
    assert not window.undo_act.isEnabled() and not window.redo_act.isEnabled()
    tree = series.host_tree
    assert all(tree._visible(oid) for edge in tree._edges for oid in edge)


@pytest.mark.parametrize("import_fails", [True, False])
@pytest.mark.parametrize("route", ["menu", "selected labels"])
def test_an_import_shows_its_own_error_before_that_of_the_history(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, import_fails
):
    window, run = seen, conversions.ThreadPoolProgBar.startAll

    def runs(pool, *args):
        done = run(pool, *args)
        if import_fails:
            raise RuntimeError("the import")
        return done

    def fails(*args):
        raise RuntimeError("the history")
    monkeypatch.setattr(conversions.ThreadPoolProgBar, "startAll", runs)
    monkeypatch.setattr(SeriesStates, "startOver", fails)
    with pytest.raises(RuntimeError, match="the import" if import_fails else "the history"):
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)


@pytest.mark.parametrize("damaged", [True, False], ids=["damaged chunk", "labels written"])
def test_only_a_written_section_counts_after_an_open_from_the_store(
    seen, store, main_window_dialogs, imports, tmp_path, damaged
):
    """The import is the first to read the section, whose file is a stub."""
    if store == "store off":
        pytest.skip("only an open from the store writes stubs")
    window, path = seen, str(tmp_path / "again.jser")
    window.saveAllData()
    window.series.saveJser(path)
    Series.openJser(path, progress=NullProgressReporter).close()
    window.openSeries(jser_fp=path, query_prev=False)
    assert SNUM in window.series._lazy
    _away(window)
    _draw(window, "earlier")
    fp = grid._zarr(tmp_path, SNUM)
    _import(window, main_window_dialogs, _damaged(fp) if damaged else fp, "menu")
    assert SNUM not in window.series._lazy
    assert (LABEL in _file(window.series, SNUM)) is not damaged
    assert window.undo_act.isEnabled() is damaged
