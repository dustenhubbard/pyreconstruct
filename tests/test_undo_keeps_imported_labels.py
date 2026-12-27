"""`Undo` and `Redo` leave alone what was written without an undo step.

The first `Undo` on a section put back a copy of the whole section, made when
it was first seen. Labels imported later were not in it, so one drawing and
one `Undo` removed them, and `Redo` brought back only the drawing. A section
with nothing to undo now gets a new copy when its file holds something else,
and a label import that changed a section ends the undo history, as an older step
would go back to before it.
"""
import os
import shutil

import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.func.state_manager import FieldState
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series, Transform
from PyReconstruct.modules.gui.dialog import FlagDialog
from tests import test_trace_import_rollback_gui as rollback
from tests import test_zarr_label_import_grid as grid
from tests.test_first_undo_object_list import (
    OTHER_SNUM, SCRIPTS, SNUM, _away, _file, _listed, _start)
from tests.test_undo_object_followups import _delete as _delete_traces
from tests.test_undo_object_followups import _draw, _object_list, _traces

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


def _two(tmp_path):
    """Label 7 on both sections."""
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
    labels.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})
    return str(tmp_path / "two.zarr")


@pytest.mark.parametrize("how", ["damaged chunk", "worker"])
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_that_wrote_nothing_keeps_the_history(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch, route, how
):
    window, fp = seen, grid._zarr(tmp_path, SNUM)
    if how == "damaged chunk":
        _damaged(fp)
    else:
        def failed(*args, **kwargs):
            raise OSError("not started")
        monkeypatch.setattr(conversions, "importSection", failed)
    window.changeSection(SNUM)
    first = _written(window)
    _draw(window, "earlier")
    drawn = _written(window)
    _away(window)  # the overlay would show an error for the damaged labels
    _import(window, main_window_dialogs, fp, route)
    window.changeSection(SNUM)
    assert _written(window) == drawn
    assert window.undo_act.isEnabled()
    for redo, expected in ((False, first), (True, drawn), (False, first)):
        window.undo(redo=redo)
        assert _written(window) == expected


def test_a_section_file_that_cannot_be_told_starts_the_history_over(
    seen, main_window_dialogs, imports, tmp_path
):
    """The import wrote nothing, but one file could not be looked at."""
    window, series = seen, seen.series
    _draw(window, "earlier")
    away = series.loadSection(62).filepath
    os.rename(away, away + ".away")
    _import(window, main_window_dialogs, _damaged(grid._zarr(tmp_path, SNUM)), "menu")
    os.rename(away + ".away", away)
    assert LABEL not in _file(series)
    assert not window.undo_act.isEnabled()


@pytest.mark.parametrize("damaged", [0, 1])
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_that_wrote_one_of_two_sections_starts_the_history_over(
    seen, main_window_dialogs, imports, tmp_path, route, damaged
):
    window, fp = seen, _damaged(_two(tmp_path), damaged)
    window.changeSection(SNUM)
    _draw(window, "earlier")
    _away(window)
    _import(window, main_window_dialogs, fp, route)
    window.changeSection(SNUM)
    first = {n: _written(window, n) for n in (SNUM, OTHER_SNUM)}
    assert [LABEL in rows for rows in first.values()] == [bool(damaged), not damaged]
    assert not window.undo_act.isEnabled()
    _draw(window, "later")
    window.undo()
    assert {n: _written(window, n) for n in first} == first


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


def test_a_section_that_cannot_be_read_and_has_no_copy_does_not_stop_the_rest(
    seen, main_window_dialogs, imports, tmp_path, monkeypatch
):
    window, load = seen, seen.series.loadSection
    window.changeSection(OTHER_SNUM)
    os.remove(window.field.series_states[60].current_state.contours_fp)

    def failing(snum):
        if snum == 60 and imports:
            raise OSError("not readable")
        return load(snum)
    with monkeypatch.context() as m:
        m.setattr(window.series, "loadSection", failing)
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), "menu")
    first = _written(window)
    window.changeSection(60)
    window.changeSection(SNUM)
    _draw(window, "later")
    window.undo()
    assert _written(window) == first and LABEL in first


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
