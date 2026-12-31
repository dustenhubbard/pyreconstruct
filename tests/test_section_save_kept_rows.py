"""``Section.save`` keeps the rows it wrote and the store it checked, and does
the slow work again only for the traces that changed.

Every save still looks at every trace. The file it writes, the store it leaves
and the ids it records must be the ones a save that starts from nothing gives,
however a trace was changed. A save that fails or is stopped part-way keeps
nothing, and once its file is written the deletes and the field's copies follow it.
"""
import copy
import random
from types import SimpleNamespace

import numpy as np
import pytest

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.func.state_manager import SectionStates
from PyReconstruct.modules.constants import fast_dumps
from PyReconstruct.modules.datatypes import columnar_store
from PyReconstruct.modules.datatypes import section as section_module
from PyReconstruct.modules.datatypes.columnar_store import SectionColumns
from PyReconstruct.modules.datatypes.contour import Contour
from PyReconstruct.modules.datatypes.flag import Flag
from PyReconstruct.modules.datatypes.section import Section, _storeDrift
from PyReconstruct.modules.datatypes.series_data import SeriesData
from PyReconstruct.modules.datatypes.trace import Trace
from PyReconstruct.modules.datatypes.trace_id import sectionFileDigest
from PyReconstruct.modules.gui.main.field_widget_1_base import FieldWidgetBase

TRACES = 40


def _trace(name, i):
    trace = Trace(name, [i, 2, 3])
    trace.points = [(i + 0.25, 1.0), (i + 1.5, 0.0), (i + 1.0, 2.125)]
    trace.fill_mode = ["none", "none"]
    return trace


@pytest.fixture
def section(real_series):
    """A section of 40 plain traces on 20 objects, saved twice."""
    n = sorted(real_series.sections)[1]
    held = real_series.loadSection(n)
    held.replaceContours({
        f"obj{i:02d}": Contour(f"obj{i:02d}", [_trace(f"obj{i:02d}", 2 * i + j) for j in range(2)])
        for i in range(TRACES // 2)
    }, whole=True)
    _save(held)
    _save(held)
    return held


def _save(section):
    section.save(update_series_data=False)


def _file(section):
    with open(section.filepath, "rb") as f:
        return f.read()


def _checkSaved(section, ids_known=True):
    """The file, the store and the ids are what a save from nothing gives.

    With `ids_known` False no ids are recorded for the file: they are derived
    at each load, as for a file changed by something else.
    """
    data = _file(section)
    assert data == fast_dumps(section.getDict())
    fresh = SectionColumns.fromSection(section)
    fresh_rows = {
        trace: row for name in section.contours
        for trace, row in zip(section.contours[name], fresh.rowsForContour(name))
    }
    assert _storeDrift(section._columns, section._column_rows, fresh, fresh_rows) == []
    known, saved, _ = section.series.trace_id_issuer.sectionRecord(section.n)[0]
    assert known == sectionFileDigest(data)
    if not ids_known:
        assert not isinstance(saved, tuple)
        return
    digest, ids = saved
    assert digest == sectionFileDigest(data)
    assert ids == {
        name: [section.traceID(trace) for trace in section.contours[name]]
        for name in section.contours if not section.contours[name].isEmpty()
    }


@pytest.fixture
def work(monkeypatch):
    """What a save did: "row" for a row written, "check" for a row of the
    store compared, "build" for the store rebuilt, "hash" for the digest."""
    done = []

    def count(owner, name, label):
        real = getattr(owner, name)

        def counted(*args, **kwargs):
            done.append(label)
            return real(*args, **kwargs)
        monkeypatch.setattr(owner, name, counted)

    count(Trace, "getList", "row")
    count(SectionColumns, "materializeTrace", "check")
    count(Section, "_rebuildColumnarStore", "build")
    count(section_module, "sectionFileDigest", "hash")
    return done


def _did(work, *labels):
    return {label: work.count(label) for label in labels or ("row", "check", "build", "hash")}


# --- what a save leaves out -------------------------------------------------

def test_a_save_with_no_change_writes_no_row_and_rebuilds_nothing(section, work):
    _save(section)
    assert _did(work) == {"row": 0, "check": 0, "build": 0, "hash": 0}
    _checkSaved(section)


def test_one_changed_trace_is_written_and_checked_alone(section, work):
    section.hideTraces([section.contours["obj03"][1]], log_event=False)
    work.clear()
    _save(section)
    assert _did(work) == {"row": 1, "check": 1, "build": 0, "hash": 1}
    _checkSaved(section)


@pytest.mark.parametrize("changed, checked, built", [(4, 4, 0), (5, 0, 1)])
def test_more_than_a_tenth_of_the_traces_rebuilds_the_store(section, work, changed, checked, built):
    section.hideTraces(section.tracesAsList()[:changed], log_event=False)
    work.clear()
    _save(section)
    assert _did(work, "row", "check", "build") == {"row": changed, "check": checked, "build": built}
    _checkSaved(section)


def test_the_store_is_not_compared_when_the_traces_alone_need_a_rebuild(section, monkeypatch):
    compared = []
    monkeypatch.setattr(columnar_store.CheckedColumns, "changedRows", lambda *args: compared.append(args))
    section.hideTraces(section.tracesAsList()[:5], log_event=False)
    _save(section)
    assert compared == []


@pytest.mark.parametrize("changed, checked, built", [(4, 4, 0), (5, 0, 1)])
def test_rows_only_the_store_changed_count_towards_the_tenth(section, work, changed, checked, built):
    traces = section.tracesAsList()[:changed]
    for trace in traces:
        section.setTraceAttribute(trace, "tags", {"tag"})
    _save(section)
    for trace in traces:
        # the same tags again: the trace's row stays, the store's is new
        section.setTraceAttribute(trace, "tags", {"tag"}, check=False)
    work.clear()
    _save(section)
    assert _did(work, "row", "check", "build") == {"row": 0, "check": checked, "build": built}
    _checkSaved(section)


def test_a_save_after_a_rebuild_keeps_what_the_rebuild_made_sure_of(section, work):
    section.replaceContours(copy.copy(section.contours), whole=True)
    _save(section)
    work.clear()
    _save(section)
    assert _did(work) == {"row": 0, "check": 0, "build": 0, "hash": 0}
    _checkSaved(section)


def test_a_save_that_writes_nothing_still_finishes_deletes(section, monkeypatch):
    calls = []
    monkeypatch.setattr(section.series.data, "finishDeletes", calls.append)
    _save(section)
    assert calls == [section]


# --- changes no method of Section is told about -----------------------------

class Label(str):
    """A str of another class: equal to the plain one, written as it likes."""
    written = "a"

    def __str__(self):
        return self.written


def _setPoint(trace, point):
    trace.points[1] = point


CHANGES = {
    "a point replaced": lambda s, t: _setPoint(t, (7.0, 0.0)),
    "a point below the rounding": lambda s, t: _setPoint(t, (t.points[1][0] + 1e-10, 0.0)),
    "a point of minus zero": lambda s, t: _setPoint(t, (t.points[1][0], -0.0)),
    "a point of ints": lambda s, t: _setPoint(t, (3, 0)),
    "a point of numpy floats": lambda s, t: _setPoint(t, (np.float64(7.0), 0.0)),
    "a point that is a list": lambda s, t: _setPoint(t, [7.0, 0.0]),
    "a point added": lambda s, t: t.points.append((9.0, 9.0)),
    "a point removed": lambda s, t: t.points.pop(),
    "the points reversed": lambda s, t: t.points.reverse(),
    "new points": lambda s, t: setattr(t, "points", [(1.0, 1.0), (2.0, 2.0)]),
    "the color in place": lambda s, t: t.color.__setitem__(1, 77),
    "the color as floats": lambda s, t: setattr(t, "color", [float(c) for c in t.color]),
    "the color as a tuple": lambda s, t: setattr(t, "color", tuple(t.color)),
    "the fill in place": lambda s, t: t.fill_mode.__setitem__(0, "solid"),
    "a fill no menu gives": lambda s, t: setattr(t, "fill_mode", ("solid", "always")),
    "hidden": lambda s, t: setattr(t, "hidden", True),
    "hidden as 0": lambda s, t: setattr(t, "hidden", 0),
    "open": lambda s, t: setattr(t, "closed", False),
    "closed as 1": lambda s, t: setattr(t, "closed", 1),
    "negative": lambda s, t: setattr(t, "negative", True),
    "a tag added in place": lambda s, t: t.tags.add("tag"),
    "a tag that is a number": lambda s, t: t.tags.add(5),
    "a tag of another class": lambda s, t: t.tags.add(Label("a")),
    "the traces swapped": lambda s, t: s.contours[t.name].traces.reverse(),
    "the trace taken off": lambda s, t: s.contours[t.name].traces.remove(t),
    "the trace added": lambda s, t: s.contours[t.name].traces.append(_trace(t.name, 90)),
    "the contour copied": lambda s, t: s.contours.__setitem__(t.name, s.contours[t.name].copy()),
    "the contour gone": lambda s, t: s.contours.pop(t.name),
    "the comment": lambda s, t: setattr(s, "comment", "a note"),
    "the mag": lambda s, t: setattr(s, "mag", s.mag * 2),
    "a flag": lambda s, t: s.flags.append(Flag("flag", s.n, 0, 0, (1, 2, 3))),
    "the contours in another order": lambda s, t: s.contours.__setitem__(t.name, s.contours.pop(t.name)),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_change_made_by_a_script_is_saved(section, change, capsys):
    trace = section.contours["obj05"][0]
    change(section, trace)
    for _ in range(3):
        _save(section)
        _checkSaved(section)


def test_the_object_renamed_outside_the_section_is_reported_at_every_save(section, capsys):
    section.contours["obj05b"] = section.contours.pop("obj05")
    for _ in range(2):
        _save(section)
        assert "could not be rebuilt" in capsys.readouterr().err
        assert _file(section) == fast_dumps(section.getDict())
        record = section.series.trace_id_issuer.sectionRecord(section.n)[0]
        assert record[0] == sectionFileDigest(_file(section))
    section.contours["obj05"] = section.contours.pop("obj05b")
    _save(section)
    _checkSaved(section)


def test_a_trace_renamed_outside_the_section_is_reported(section, capsys):
    # the file has the contour's name, so its bytes stay the same
    section.contours["obj05"][0].name = "other"
    _save(section)
    assert "could not be rebuilt" in capsys.readouterr().err


def test_a_point_that_can_change_in_place_is_always_checked(section):
    trace = section.contours["obj05"][0]
    trace.points[1] = [7.0, 0.0]
    for x in (8.0, 9.0, 9.0 + 1e-10):
        _save(section)
        trace.points[1][0] = x
        _save(section)
        _checkSaved(section)


def test_a_flag_that_can_change_in_place_is_always_written_again(section):
    trace = section.contours["obj05"][0]
    trace.hidden = [1]
    section.resyncColumnarStore()
    _save(section)
    trace.hidden[0] = 2
    _save(section)
    _checkSaved(section)


def test_a_tag_whose_text_changes_is_written_again(section):
    label = Label("a")
    trace, other = section.contours["obj05"]
    trace.tags = {label, "b"}
    section.resyncColumnarStore()
    _save(section)
    label.written = "z"
    _save(section)
    _checkSaved(section)


def test_a_tag_of_another_class_does_not_pass_for_the_kept_one(section):
    trace = section.contours["obj05"][0]
    trace.tags = {"a", "b"}
    section.resyncColumnarStore()
    _save(section)
    label = Label("a")
    label.written = "z"
    trace.tags = {label, "b"}
    _save(section)
    _checkSaved(section)


def test_a_trace_of_another_class_is_always_written_again(section):
    class Counting(Trace):
        saves = 0

        def getList(self, include_name=True):
            row = super().getList(include_name)
            row[2] = [self.saves, 0, 0]
            return row

    trace = _trace("obj05", 50)
    trace.__class__ = Counting
    section.addTrace(trace, log_event=False)
    for Counting.saves in range(3):
        _save(section)
        assert _file(section) == fast_dumps(section.getDict())


def test_every_value_a_row_holds_counts():
    # a new attribute in Trace.getList has to be in Trace.keptRow too
    changes = {"_name": "other", "color": [9, 9, 9], "closed": False, "negative": True, "hidden": True,
               "points": [(5.0, 5.0)], "tags": {"t"}, "fill_mode": ["solid", "none"]}
    trace = _trace("obj", 1)
    assert set(vars(trace)) - {"obj_defaults"} == set(changes)
    row, kept = trace.keptRow()
    assert trace.keptRow(kept) == (row, kept)
    for attribute, value in changes.items():
        changed = trace.copy()
        assert changed.keptRow(kept)[1] is kept
        setattr(changed, attribute, value)
        assert changed.keptRow(kept)[1] is not kept, attribute


class Shown(list):
    """A list of another class, which can show other items than it holds."""

    def __iter__(self):
        return iter([(9.0, 9.0)] * len(self))


@pytest.mark.parametrize("values", [
    {"color": [1, 2], "fill_mode": [3, *"ab"]},
    {"fill_mode": "ab"},
    {"fill_mode": list("a")},
    {"fill_mode": list("abc")},
    {"tags": frozenset()},
    {"tags": ["a"]},
], ids=["a value moved from the color to the fill", "a fill that is one text",
        "a shorter fill", "a longer fill",
        "tags that are no set", "tags in a list"])
def test_the_same_values_held_another_way_count(values):
    trace = _trace("obj", 1)
    trace.fill_mode = list("ab")
    _, kept = trace.keptRow()
    for attribute, value in values.items():
        setattr(trace, attribute, value)
    assert trace.keptRow(kept)[1] is not kept


def test_points_of_another_class_are_not_kept():
    trace = _trace("obj", 1)
    _, kept = trace.keptRow()
    trace.points = Shown(trace.points)
    assert trace.keptRow(kept) == (trace.getList(include_name=False), None)


@pytest.mark.parametrize("points", [[(1, 2), (3, 4)], [[1.0, 2.0], [3.0, 4.0]]], ids=["whole numbers", "lists"])
def test_a_row_that_cannot_be_kept_is_made_once_a_save(section, work, points):
    section.contours["obj05"][0].points = points
    section.resyncColumnarStore()
    for _ in range(2):
        work.clear()
        _save(section)
        assert _did(work, "row") == {"row": 1}
        _checkSaved(section)


def test_a_section_with_no_row_to_keep_keeps_nothing(section):
    for trace in section.tracesAsList():
        trace.points = [(int(x), int(y)) for x, y in trace.points]
    section.resyncColumnarStore()
    for _ in range(2):
        _save(section)
        assert section._kept is None
        _checkSaved(section)


# --- the store changed, by its writers or around them -----------------------

STORE_CHANGES = {
    "hidden there and shown on the trace": lambda s, t, row: (
        s.hideTraces([t], log_event=False), t.setHidden(False)),
    "a column view": lambda s, t, row: s._columns.flagColumn("negative").__setitem__(row, True),
    "the color view": lambda s, t, row: s._columns.colorColumn.__setitem__((row, 1), 99),
    "the fill mode view": lambda s, t, row: s._columns.fillModeColumn.__setitem__(row, 4),
    "a coordinate array": lambda s, t, row: s._columns.getCoordinates(row).__setitem__((0, 0), 99.0),
    "the same bytes as whole numbers": lambda s, t, row: setattr(s._columns.getCoordinates(row), "dtype", np.int64),
    "the same bytes in another order": lambda s, t, row: setattr(s._columns.getCoordinates(row), "dtype", ">f8"),
    "coordinates": lambda s, t, row: s._columns.setCoordinates(row, [(0.0, 0.0)]),
    "tags": lambda s, t, row: s._columns.setTags(row, {"store"}),
    "a name": lambda s, t, row: s._columns.setAttribute(row, "name", "elsewhere"),
    "the order": lambda s, t, row: s._columns.reorderContour(
        t.name, s._columns.rowsForContour(t.name)[::-1]),
    "a row removed": lambda s, t, row: s._columns.removeRow(row),
    "a row too many": lambda s, t, row: s._columns.copyRow(row),
}


@pytest.mark.parametrize("change", STORE_CHANGES.values(), ids=STORE_CHANGES)
def test_a_store_that_moved_away_from_its_traces_is_put_right(section, change, capsys):
    trace = section.contours["obj05"][0]
    before = _file(section)
    change(section, trace, section._column_rows[trace])
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    assert _file(section) == before
    _checkSaved(section)


def test_the_same_bytes_in_another_shape_are_other_points(section):
    checked, columns = section._kept.checked, section._columns
    row = section._column_rows[section.contours["obj05"][0]]
    assert row not in checked.changedRows(columns, [row])
    columns.getCoordinates(row).shape = (2, 3)
    assert row in checked.changedRows(columns, [row])


def test_a_fill_mode_the_store_keeps_outside_its_column_is_put_right(section, capsys):
    trace = section.contours["obj05"][0]
    section.removeTrace(trace, log_event=False)
    trace.fill_mode = ("solid", "always")
    section.addTrace(trace, log_event=False)
    _save(section)
    section._columns.setAttribute(section._column_rows[trace], "fill_mode", ("solid", "never"))
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


def test_a_store_changed_and_changed_back_is_left_alone(section):
    trace = section.contours["obj05"][0]
    store, generation = section._columns, section._columns.generation
    section.hideTraces([trace], log_event=False)
    section.hideTraces([trace], hide=False, log_event=False)
    _save(section)
    assert section._columns is store and store.generation == generation + 2
    _checkSaved(section)


def test_a_trace_taken_off_and_put_back_is_recorded_with_its_new_id(section):
    trace = section.contours["obj05"][1]
    was, before = section.traceID(trace), _file(section)
    section.removeTrace(trace, log_event=False)
    section.addTrace(trace, log_event=False)
    assert section.traceID(trace) != was
    _save(section)
    assert _file(section) == before
    _checkSaved(section)


def test_a_trace_put_back_and_then_changed_outside_is_checked(section, capsys):
    # the trace is as it was at the last save, and its new row is not
    trace = section.contours["obj05"][1]
    section.removeTrace(trace, log_event=False)
    trace.hidden = True
    section.addTrace(trace, log_event=False)
    trace.hidden = False
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


def test_a_new_store_is_never_taken_for_the_one_that_was_checked(section, capsys):
    # the new store's rows read as the old one's did, but belong to the other
    # trace of the two
    one, two = section.contours["obj05"]
    two.color, two.points = list(one.color), list(one.points)
    one.hidden = True
    section.resyncColumnarStore()
    _save(section)
    assert section._kept.checked.isOf(section._columns)
    section.contours["obj05"].traces.reverse()
    one.hidden, two.hidden = False, True
    section.resyncColumnarStore()
    assert not section._kept.checked.isOf(section._columns)
    one.hidden, two.hidden = True, False
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


# --- a trace's row built between two saves by something else ----------------

def test_a_row_built_for_another_reader_does_not_hide_the_change(section):
    trace = section.contours["obj05"][0]
    trace.hidden = True
    trace.points[1] = (8.0, 8.0)
    section.getDict()
    trace.copy().getList()
    _save(section)
    _checkSaved(section)


# --- a document orjson refuses ----------------------------------------------

@pytest.mark.parametrize("refuse, accept", [
    (lambda s: setattr(s.contours["obj05"][0], "tags", {"\ud800"}),
     lambda s: setattr(s.contours["obj05"][0], "tags", set())),
    (lambda s: setattr(s.contours["obj05"][0], "hidden", 2 ** 70),
     lambda s: setattr(s.contours["obj05"][0], "hidden", False)),
    (lambda s: s.flags.append(Flag("\ud800", s.n, 0, 0, (1, 2, 3))), lambda s: s.flags.pop()),
], ids=["a tag", "a flag's value", "the rest of the section"])
def test_a_refused_value_beside_kept_rows_writes_the_whole_section_as_before(
        section, refuse, accept):
    refuse(section)
    _save(section)
    data = _file(section)
    assert data == fast_dumps(section.getDict())
    assert b'"contours": {' in data
    accept(section)
    for _ in range(2):
        _save(section)
        assert b'"contours":{' in _file(section)
        _checkSaved(section)


def test_a_value_no_writer_takes_still_raises_and_keeps_the_file(section):
    before = _file(section)
    section.comment = object()
    with pytest.raises(TypeError):
        _save(section)
    assert _file(section) == before and section._kept is None


def test_rows_written_with_ids_are_not_kept(section, monkeypatch):
    monkeypatch.setenv("PYRECON_JSER_KEYED_ROWS", "1")
    section.contours["obj05"][0].hidden = True
    _save(section)
    _checkSaved(section)
    assert b'"id"' in _file(section)
    monkeypatch.delenv("PYRECON_JSER_KEYED_ROWS")
    section.contours["obj05"][0].hidden = False
    _save(section)
    _checkSaved(section)


# --- a save that fails or is stopped ----------------------------------------

def _stopReplace(monkeypatch, when, error):
    real = atomic_io.replace_with_retry

    def replace(*args, **kwargs):
        if when == "after":
            real(*args, **kwargs)
        raise error
    monkeypatch.setattr(atomic_io, "replace_with_retry", replace)


def _failStep(name, owner=Section, after=False):
    """A step of the save that raises, before or after its work."""
    def fail(patch, error=KeyboardInterrupt):
        real, failed = getattr(owner, name), []

        def stopped(self, *args):
            if after:
                real(self, *args)
            failed.append(name)
            raise error
        patch.setattr(owner, name, stopped)
        return failed
    return fail


STOPS = {
    "refused before the replace": lambda m: _stopReplace(m, "before", OSError(28, "No space left")),
    "refused after the replace": lambda m: _stopReplace(m, "after", OSError(5, "I/O error")),
    "stopped before the replace": lambda m: _stopReplace(m, "before", KeyboardInterrupt()),
    "stopped after the replace": lambda m: _stopReplace(m, "after", KeyboardInterrupt()),
    "stopped before the write": _failStep("_writeFile"),
    "stopped before the store check": _failStep("_rebuildColumnarStoreForSave"),
    "stopped after the store check": _failStep("_rebuildColumnarStoreForSave", after=True),
    "stopped at the few rows": _failStep("_checkFewRows"),
    "stopped in the rebuild": _failStep("_rebuildColumnarStore", after=True),
    "stopped at the ids": _failStep("_recordSavedTraceIDs"),
    "stopped at the deletes": _failStep("_noteWritten"),
}


@pytest.mark.parametrize("changed", [1, 30])
@pytest.mark.parametrize("stop", STOPS.values(), ids=STOPS)
def test_the_save_after_a_stopped_one_sees_every_change_since(section, monkeypatch, stop, changed, capsys):
    # each trace is left hidden in the store and shown again on the trace, or
    # the other way round, so that only the store can tell
    traces = section.tracesAsList()
    for trace in traces[:changed]:
        section.setTraceAttribute(trace, "hidden", True)
    section.setTraceGeometry(traces[-1], [(55.0, 55.0), (56.0, 57.0)])
    if stop is STOPS["stopped in the rebuild"]:
        # a store the few rows do not settle, so the rebuild is reached
        traces[-2].hidden = True
    with monkeypatch.context() as patch, pytest.raises((OSError, KeyboardInterrupt)):
        stop(patch)
        _save(section)
    assert section._kept is None and section._finishing is None
    for trace in traces[:changed]:
        trace.hidden = False
    _save(section)
    _checkSaved(section)
    _save(section)
    _checkSaved(section)


@pytest.mark.parametrize("error", [OSError(28, "No space left"), KeyboardInterrupt()], ids=["refused", "stopped"])
def test_a_write_that_did_not_reach_the_file_keeps_nothing(section, monkeypatch, error, work):
    before = _file(section)
    trace = section.contours["obj05"][0]
    trace.points[0] = (55.0, 55.0)
    with monkeypatch.context() as patch, pytest.raises(type(error)):
        _stopReplace(patch, "before", error)
        _save(section)
    assert _file(section) == before and section._kept is None
    work.clear()
    _save(section)
    assert _did(work, "row", "build") == {"row": TRACES, "build": 1}
    _checkSaved(section)


@pytest.mark.parametrize("error", [OSError(5, "I/O error"), KeyboardInterrupt()], ids=["error", "stopped"])
def test_a_write_that_reached_the_file_is_finished_and_keeps_nothing(section, monkeypatch, error, work):
    trace = section.contours["obj05"][0]
    section.setTraceGeometry(trace, [(55.0, 55.0), (56.0, 57.0)])
    with monkeypatch.context() as patch, pytest.raises(type(error)):
        _stopReplace(patch, "after", error)
        _save(section)
    _checkSaved(section)
    work.clear()
    _save(section)
    assert _did(work) == {"row": TRACES, "check": 0, "build": 1, "hash": 1}
    _checkSaved(section)


@pytest.mark.parametrize("changed", [1, 30])
def test_a_save_with_no_memory_for_what_it_keeps_goes_on_without(section, monkeypatch, changed, work):
    section.hideTraces(section.tracesAsList()[:changed], log_event=False)
    with monkeypatch.context() as patch:
        failed = _failSnapshot(patch, MemoryError())
        _save(section)
    assert failed
    assert section._kept is None
    _checkSaved(section)
    work.clear()
    _save(section)
    assert _did(work, "row", "build") == {"row": TRACES, "build": 1}
    _checkSaved(section)


def _failSnapshot(patch, error):
    """The copy of the store's columns cannot be made. Gives the times it was tried."""
    failed = []

    def fail(*args):
        failed.append(args)
        raise error
    patch.setattr(columnar_store.CheckedColumns, "__init__", fail)
    return failed


# --- the section changed while its file is put in place ---------------------

@pytest.mark.parametrize("change, back", [
    (lambda s, t: s.setTraceGeometry(t, [(9.0, 9.0), (8.0, 8.0), (7.0, 7.0)]),
     lambda t, was: setattr(t, "points", was)),
    (lambda s, t: s.setTraceAttribute(t, "hidden", True), lambda t, was: setattr(t, "hidden", False)),
], ids=["points", "hidden"])
def test_an_edit_while_the_file_is_put_in_place_is_not_taken_for_the_row_written(
        section, change, back, capsys):
    trace = section.contours["obj05"][0]
    was = trace.points
    section.comment = "a new file"
    section.before_replace = lambda: change(section, trace)
    _save(section)
    del section.before_replace
    # taken back on the trace alone: the store still has the edit
    back(trace, was)
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


def test_a_trace_changed_alone_while_the_file_is_put_in_place_keeps_nothing(section, capsys):
    trace = section.contours["obj05"][0]
    # the store has the change already, so the check finds the two the same
    section.setTraceAttribute(trace, "hidden", True)
    trace.hidden = False
    section.comment = "a new file"
    section.before_replace = lambda: setattr(trace, "hidden", True)
    _save(section)
    del section.before_replace
    trace.hidden = False
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


@pytest.mark.parametrize("changed, hide", [
    (0, lambda s, t: s.setTraceAttribute(t, "hidden", True)),
    (30, lambda s, t: s.setTraceAttribute(t, "hidden", True)),
    (30, lambda s, t: setattr(t, "hidden", True)),
], ids=["few rows", "all rows", "all rows, the trace alone"])
def test_an_edit_after_its_row_was_made_is_not_taken_for_that_row(section, changed, hide, capsys):
    trace = section.contours["obj00"][0]

    class Editing(Trace):
        """Its row is made after that of the trace, which it then hides."""
        def getList(self, include_name=True):
            hide(section, trace)
            return super().getList(include_name)

    last = section.contours["obj19"][1]
    last.__class__ = Editing
    section.hideTraces(section.tracesAsList()[1:changed], log_event=False)
    _save(section)
    last.__class__ = Trace
    # taken back on the trace alone: the store still has the edit
    trace.hidden = False
    capsys.readouterr()
    _save(section)
    assert "had drifted" in capsys.readouterr().err
    _checkSaved(section)


def test_a_save_with_an_edit_after_its_first_row_checks_the_whole_store(section, capsys):
    trace, other = section.contours["obj00"]

    class Editing(Trace):
        """Hides two traces whose rows are made, one of them on its own."""
        def getList(self, include_name=True):
            section.setTraceAttribute(trace, "hidden", True)
            other.hidden = True
            return super().getList(include_name)

    section.contours["obj19"][1].__class__ = Editing
    _save(section)
    # that save says so itself: the next one is not needed to find it
    assert "had drifted" in capsys.readouterr().err
    assert section._columns.getFlag(section.traceRows()[other], "hidden")


@pytest.mark.parametrize("changed, editor, edited", [
    (0, ("obj19", 1), ("obj00", 0)),
    (30, ("obj00", 0), ("obj19", 1)),
], ids=["few rows", "all rows"])
def test_an_edit_while_the_store_is_checked_is_not_taken_for_the_row_written(
        section, changed, editor, edited, capsys):
    trace = section.contours[edited[0]][edited[1]]
    during = []

    class Editing(Trace):
        """Once its row is made, hides the trace when its name is next read,
        which is when the store is checked."""
        armed = False

        def getList(self, include_name=True):
            row = super().getList(include_name)
            self.armed = True
            return row

        @property
        def name(self):
            if self.armed:
                self.armed = False
                during.append(section._finishing)
                section.setTraceAttribute(trace, "hidden", True)
            return self._name

    editing = section.contours[editor[0]][editor[1]]
    section.hideTraces(section.tracesAsList()[1:changed], log_event=False)
    capsys.readouterr()
    editing.__class__ = Editing
    _save(section)
    editing.__class__ = Trace
    # the edit came after the save first looked for one, and the check passed
    assert len(during) == 1 and during[0].checked is not None
    assert "had drifted" not in capsys.readouterr().err
    # taken back on the trace alone: the store still has the edit
    trace.hidden = False
    _save(section)
    assert capsys.readouterr().err.count("had drifted") == 1
    _checkSaved(section)
    for _ in range(2):
        _save(section)
        _checkSaved(section)
    assert "had drifted" not in capsys.readouterr().err


# --- a pass over the sections that is stopped once its file is written ------

def _fieldHolding(series, n):
    """The parts of a field that holds a copy of a section and hears of a pass."""
    class Field:
        holdPassCopy = FieldWidgetBase.holdPassCopy
        refreshPassWrite = FieldWidgetBase.refreshPassWrite

        def roiDataChanged(self):
            pass

    field = Field()
    field.series, field.section, field.b_section = series, series.loadSection(n), None
    field.section_layer = SimpleNamespace(section=field.section)
    field.table_manager = SimpleNamespace(changeSection=lambda section: None)
    series.setPassWriteHook(field.refreshPassWrite)
    return field


@pytest.mark.parametrize("error", [MemoryError(), KeyboardInterrupt()], ids=["no memory", "stopped"])
@pytest.mark.parametrize("fail", [
    _failStep("fileHolds", SeriesData), _failStep("_rebuildColumnarStore"), _failSnapshot,
    _failStep("_recordSavedTraceIDs"),
], ids=["the note of the file", "the store", "what is kept", "the ids"])
@pytest.mark.parametrize("few", [False, True], ids=["all rows", "few rows"])
def test_an_object_a_pass_deleted_does_not_come_back_with_the_fields_copy(
        section, real_series, monkeypatch, few, fail, error, capsys):
    n = section.n
    section.save()
    field = _fieldHolding(real_series, n)
    raised = None
    try:
        for _, passed in real_series.enumerateSections(show_progress=False, section_numbers=[n]):
            if few:
                passed.save()
                assert passed._kept is not None
            passed.removeContour("obj05")
            # and one row for the save to check
            passed.hideTraces([passed.contours["obj06"][0]])
            if few and fail is not _failSnapshot:
                # a store the few rows do not settle, so the rebuild is reached
                passed.contours["obj07"][0].hidden = True
            with monkeypatch.context() as patch:
                failed = fail(patch, error)
                passed.save()
    except (MemoryError, KeyboardInterrupt) as stopped:
        raised = stopped
    assert failed
    # an error of what is only kept for speed is none of the save's
    assert raised is (None if fail is _failSnapshot and type(error) is MemoryError else error)
    assert field.section is not section and "obj05" not in field.section.contours
    assert (n, "obj05") not in real_series.data.unwritten
    assert "obj05" not in real_series.data["objects"]
    field.section.save()
    assert b'"obj05"' not in _file(field.section)
    # a save stopped before it recorded the ids is one the issuer never heard of
    _checkSaved(field.section, ids_known=raised is None)


# --- many edits in a row ----------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
def test_random_edits_undo_and_stopped_saves_always_save_as_from_nothing(
        section, real_series, monkeypatch, seed, capsys):
    rng = random.Random(seed)
    states = SectionStates(section, real_series)
    scripts = list(CHANGES.values())
    stops = list(STOPS.values())

    def edit(what):
        traces = section.tracesAsList()
        some = rng.sample(traces, rng.choice([1, 2, len(traces) // 2]))
        if what == "hide":
            section.hideTraces(some, hide=rng.random() < 0.5)
        elif what == "delete":
            section.deleteTraces(some[:2])
        elif what == "move":
            for trace in some:
                section.setTraceGeometry(trace, [(x + 1.0, y) for x, y in trace.points])
        elif what == "add":
            section.addTrace(_trace(rng.choice(traces).name, rng.randrange(200)))
        elif what == "rename":
            section.editTraceAttributes(some, f"obj{rng.randrange(20):02d}", None, None, (None, None))
        states.addState(section, real_series)

    stopped = 0
    for _ in range(45):
        what = rng.choice(["hide", "delete", "move", "add", "rename", "undo", "redo", "script", "stop", "none"])
        if what == "undo" and states.undo_states:
            states.undoState(section, real_series)
        elif what == "redo" and states.redo_states:
            states.redoState(section, real_series)
        elif what == "script":
            trace = rng.choice(section.tracesAsList())
            rng.choice(scripts)(section, trace)
            if rng.random() < 0.5:
                _save(section)
            section.resyncColumnarStore()
        elif what == "stop":
            edit("hide")
            with monkeypatch.context() as patch:
                rng.choice(stops)(patch)
                try:
                    _save(section)
                except (OSError, KeyboardInterrupt):
                    stopped += 1
                    continue
            # this save never came to that step, so it is one like any other
            _checkSaved(section)
        elif what in ("hide", "delete", "move", "add", "rename"):
            edit(what)
        _save(section)
        _checkSaved(section)
    assert stopped
