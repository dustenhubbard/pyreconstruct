"""The Object List has what the section file has after the first `Undo` there.

That `Undo` puts the whole section back, so it also takes back what a script
changed without an undo step. The series data was measured again only for the
objects the step changed: the list then named an object the file no longer had,
and `Delete` left the traces it did not know of in the file.
"""
import json

import numpy as np
import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series
from PyReconstruct.modules.datatypes.trace import Trace
from tests import test_section_list_matches_files as from_store
from tests import test_trace_import_rollback_gui as rollback
from tests.test_undo_object_followups import _draw, _object, _object_list

window, store, stubbed = rollback.window, rollback.store, from_store.stubbed
pytestmark = pytest.mark.gui

SNUM, OTHER_SNUM = 43, 44
START = {"AA": [1.0], "BB": [2.0, 3.0], "CC": [4.0]}


def _trace(name, at):
    trace = Trace(name, (0, 0, 255))
    trace.points = [(at, 1.0), (at + 1, 1.0), (at + 1, 2.0)]
    return trace


@pytest.fixture
def series(store, real_series):
    real_series.setProgressReporter(NullProgressReporter)
    for snum in (SNUM, OTHER_SNUM):
        _start(real_series.loadSection(snum))
    return real_series


def _start(section):
    for name, places in START.items():
        for at in places:
            section.addTrace(_trace(name, at))
    section.save()


def _file(series, snum=SNUM):
    """{name: its rows} in the section file."""
    with open(series.loadSection(snum).filepath, encoding="utf-8") as f:
        return {n: rows for n, rows in json.load(f)["contours"].items() if rows}


def _listed(series, snum=SNUM):
    """{name: what the series data has of each trace} on the section."""
    return {
        name: [(t.length, t.centroid, t.hidden, t.color, sorted(t.tags)) for t in obj.traces[snum]]
        for name, obj in series.data["objects"].items() if snum in obj.traces
    }


def _check(series, expected, snum=SNUM):
    """The file is as expected, and the list is what an open of it reads."""
    assert _file(series, snum) == expected
    listed = _listed(series, snum)
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert _file(opened, snum) == expected
        assert _listed(opened, snum) == listed


def _to(section, old, new, count=None):
    section.editTraceAttributes(list(section.contours[old])[:count], new, None, None, None)


def _smooth(section):
    for trace in section.contours["BB"]:
        section.setTraceGeometry(trace, [*trace.points, (trace.points[0][0], 1.5)])


SCRIPTS = {
    "rename": lambda section: _to(section, "BB", "DD"),
    "split": lambda section: _to(section, "BB", "BB_1", 1),
    "into the step's object": lambda section: _to(section, "BB", "AA"),
    "delete": lambda section: section.deleteTraces(list(section.contours["BB"])),
    "add": lambda section: section.addTrace(_trace("DD", 7.0)),
    "smooth": _smooth,
}


class Steps:
    """Undo steps on a section, and scripts that change it without one."""

    def __init__(self, series):
        self.series, self.states = series, SeriesStates(series)
        series.current_section = SNUM
        self.section = series.loadSection(SNUM)
        self.states[self.section]

    def reload(self):
        self.section.save()
        self.section = self.series.loadSection(SNUM)

    def draw(self, name):
        self.section.addTrace(_trace(name, 9.0))
        self.states.commitSection(self.section)
        self.reload()

    def script(self, change, told=True):
        """told: False if the series data is not brought up to date."""
        change(self.section)
        self.section.save(update_series_data=told)
        self.section = self.series.loadSection(SNUM)

    def undo(self, redo=False):
        assert self.states.canUndo(redo=redo)[1]
        step = self.states.undoSection(self.section, redo=redo)
        listed = _listed(self.series)
        self.reload()
        return step.objects, listed


@pytest.mark.parametrize("change", SCRIPTS)
@pytest.mark.parametrize("told", [True, False], ids=["told", "not told"])
@pytest.mark.parametrize("before", [True, False], ids=["before the step", "after it"])
def test_the_list_follows_the_first_undo(series, change, told, before):
    first, steps = _file(series), Steps(series)
    if before:
        steps.script(SCRIPTS[change], told)
    steps.draw("AA")
    if not before:
        steps.script(SCRIPTS[change], told)
    now = _file(series)
    changed = {n for n in first | now if first.get(n) != now.get(n)}
    updated, listed = steps.undo()
    assert updated == changed  # the rows of the list to draw again
    assert listed == _listed(series)  # right before the save too
    _check(series, first)

    series.deleteObjects(sorted(_listed(series)))
    _check(series, {})


def test_the_list_loses_a_name_it_was_not_told_of(series):
    """Another script had taken the name away again: the section is the same
    before and after `Undo`, and only the list still has it."""
    first, steps = _file(series), Steps(series)
    steps.script(SCRIPTS["add"])
    steps.script(lambda section: _to(section, "DD", "AA"), told=False)
    steps.draw("AA")
    _, listed = steps.undo()
    assert "DD" not in listed
    _check(series, first)


def test_a_shift_the_file_does_not_have_is_no_change(series):
    """The file rounds points, so only the step's object is measured again."""
    steps = Steps(series)
    steps.draw("AA")
    for trace in steps.section.contours["BB"]:
        trace.points = [(x + 1e-12, y) for x, y in trace.points]
    updated, _ = steps.undo()
    assert updated == {"AA"}


@pytest.mark.parametrize("move", [0, 0.5], ids=["same points", "moved"])
def test_points_that_are_arrays(series, move):
    """A script may give a trace NumPy pairs, which `==` can't compare."""
    first, steps = _file(series), Steps(series)
    steps.draw("AA")
    trace = steps.section.contours["BB"][0]
    steps.section.setTraceGeometry(trace, list(np.array(trace.points) + move))
    steps.section.clearTracking()
    updated, _ = steps.undo()
    assert updated == ({"AA", "BB"} if move else {"AA"})
    states = steps.states[SNUM]
    assert (len(states.undo_states), len(states.redo_states)) == (0, 1)
    _check(series, first)


def test_only_changed_names_are_measured(stubbed):
    """Right after an open from the store no object has its trace data built."""
    steps = Steps(stubbed)
    steps.draw("AA")
    steps.script(lambda section: section.addTrace(_trace("DD", 7.0)))
    objects = stubbed.data["objects"]
    waiting = {name for name, obj in objects.items() if obj.columnRows() is not None}
    assert waiting, "fixture premise"
    steps.states.undoSection(steps.section)  # Steps.undo reads every trace
    assert "DD" not in objects
    assert {n for n in waiting if objects[n].columnRows() is None} == set()


def test_the_count_on_a_section(stubbed):
    counts = {n: {s: o.countOn(s) for s in stubbed.sections}
              for n, o in stubbed.data["objects"].items() if o.columnRows() is not None}
    assert counts, "fixture premise"
    for name, count in counts.items():
        traces = stubbed.data["objects"][name].traces
        assert count == {s: len(traces.get(s, ())) for s in stubbed.sections}
        assert count == {s: stubbed.data["objects"][name].countOn(s) for s in stubbed.sections}


def test_undo_of_a_drawing_deletes_the_object_it_made(series):
    steps = Steps(series)
    steps.draw("DD")
    series.setAttr("DD", "comment", "gone with it")
    steps.undo()
    assert "DD" not in series.obj_attrs and "DD" not in series.data["objects"]


def test_a_trace_a_script_moved_is_there_after_two_redos(series):
    first, steps = _file(series), Steps(series)
    steps.draw("AA")
    steps.draw("CC")
    steps.undo()
    steps.script(lambda section: _to(section, "BB", "CC"))
    steps.undo()
    assert _file(series) == first
    steps.undo(redo=True)
    steps.undo(redo=True)
    assert _file(series)["BB"] == first["BB"]


def test_the_history_names_only_the_steps_object(series):
    steps = Steps(series)
    steps.draw("AA")
    steps.script(SCRIPTS["rename"])
    logs = lambda: [(log.obj_name, log.event) for log in series.getFullHistory().all_logs]
    before = len(logs())
    steps.undo()
    assert logs()[before:] == [("AA", "Modify trace(s)")]


@pytest.mark.parametrize("snums", [[SNUM], [SNUM, OTHER_SNUM]], ids=["last trace", "more left"])
def test_a_renamed_object_keeps_what_it_carried(series, snums):
    """A rename moves these to the new name. `Undo` on a section deletes none,
    also when the object has no trace left."""
    if len(snums) == 1:
        section = series.loadSection(OTHER_SNUM)
        section.deleteTraces(list(section.contours["BB"]))
        section.save()
    steps = Steps(series)
    steps.draw("AA")
    pin = next(a for a in series.alignments if a != series.alignment)
    for name, value in (("comment", "keep"), ("3D_mode", "spheres"), ("alignment", pin)):
        series.setAttr("BB", name, value)
    series.object_groups.add("g", "BB")
    series.setObjHosts(["BB"], ["CC"])
    series.editObjectAttributes(["BB"], name="DD")
    steps.section = series.loadSection(SNUM)
    carried = _object(series, "DD")
    assert (carried["groups"], carried["hosts"]) == (["g"], ["CC"])
    assert carried["attrs"].items() >= {"comment": "keep", "alignment": pin}.items()
    steps.undo()
    assert _object(series, "DD") == carried
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert _object(opened, "DD") == carried


@pytest.mark.parametrize("change", ["rename", "delete"])
def test_a_name_that_comes_back_is_not_a_new_object(series, change):
    """It gets no history line, last editor or alignment of its own, as those
    of a renamed object went to the new name and those of a deleted one went."""
    section = series.loadSection(OTHER_SNUM)
    section.deleteTraces(list(section.contours["BB"]))
    section.save()
    steps = Steps(series)
    steps.draw("AA")
    if change == "rename":
        series.editObjectAttributes(["BB"], name="DD")
        steps.section = series.loadSection(SNUM)
    else:
        steps.script(SCRIPTS["delete"])

    def about(s):
        logs = [log.event for log in s.getFullHistory().all_logs if log.obj_name == "BB"]
        return logs, s.obj_attrs.get("BB", {})
    before = about(series)
    assert not before[1].get("alignment")
    steps.undo()
    assert "BB" in series.data["objects"]
    assert about(series) == before
    assert steps.undo(redo=True)[0] == {"AA"}  # and only by the undo
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert about(opened) == before


def test_the_list_after_undo_of_an_object_command(series):
    """The command's step is the first on two sections that are not open."""
    first, states = {n: _file(series, n) for n in (SNUM, OTHER_SNUM)}, SeriesStates(series)
    series.editObjectAttributes(["AA"], color=(9, 8, 7), series_states=states)
    for snum, change in ((SNUM, "rename"), (OTHER_SNUM, "into the step's object")):
        section = series.loadSection(snum)
        SCRIPTS[change](section)
        section.save()
    states.undoState()
    for snum, expected in first.items():
        _check(series, expected, snum)


def _away(window):
    """Two other sections, so that a script can change this one."""
    for snum in (60, 61):
        window.changeSection(snum)


@pytest.mark.parametrize("snums", [[SNUM], [SNUM, OTHER_SNUM]], ids=["here only", "elsewhere too"])
def test_undo_of_a_transform_in_the_window(window, main_window_dialogs, qapp, snums):
    """A transform redraws every row, but the name that goes is in no contour."""
    series, field = window.series, window.field
    _away(window)
    for snum in snums:
        section = series.loadSection(snum)
        section.align_locked = False
        section.addTrace(_trace("BB", 2.0))
        section.save()
    window.changeSection(SNUM)
    field.translateTform(0.1, 0.2)
    field.clearStates()
    states = field.series_states[field.section]
    field.translateTform(0.25, 0.5)
    window.saveAllData()
    assert len(states.undo_states) == 1, "fixture premise"
    _away(window)
    section = series.loadSection(SNUM)
    SCRIPTS["rename"](section)
    section.save()
    window.changeSection(SNUM)
    for table in ("object", "trace"):
        field.openList(table)

    def cells(table):
        model = field.table_manager.tables[table][0].table.model()
        names = [model.data(model.index(row, 0)) for row in range(model.rowCount())]
        return [name for name in names if name not in others]
    others = set(series.data["objects"]) - {"BB", "DD"}
    assert "DD" in cells("object") and cells("trace") == ["DD"]
    window.undo()
    qapp.processEvents()
    assert cells("object") == cells("trace") == ["BB"]


def test_undo_in_the_window(store, window, main_window_dialogs, monkeypatch):
    """The rows of the list, a visit to an import-conflict flag, and Delete."""
    series, field = window.series, window.field
    _away(window)
    _start(series.loadSection(SNUM))
    window.changeSection(SNUM)
    first = _file(series)
    window.setToFlag(Flag("import-conflict_CC", 1, 1, SNUM, (255, 0, 0)))
    _draw(window, "AA")
    window.saveAllData()
    _away(window)
    section = series.loadSection(SNUM)
    SCRIPTS["rename"](section)
    section.save()
    window.changeSection(SNUM)
    table = _object_list(window, monkeypatch, ["BB"])
    window.undo()
    assert {n: table.model.rowOf(n)[1] for n in ("BB", "DD")} == {"BB": True, "DD": False}
    window.saveAllData()
    _check(series, first)
    field.deleteObjects()
    window.saveAllData()
    _check(series, {n: rows for n, rows in first.items() if n != "BB"})
