"""The Object List has what the section file has after the first `Undo` there.

That `Undo` puts the whole section back, so it also takes back what a script
changed without an undo step. The series data was measured again only for the
objects the step changed: the list then named an object the file no longer had,
and `Delete` left the traces it did not know of in the file.
"""
import json

import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series
from PyReconstruct.modules.datatypes.trace import Trace
from tests import test_trace_import_rollback_gui as rollback
from tests.test_undo_object_followups import _draw, _object, _object_list

window, store = rollback.window, rollback.store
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
    steps = Steps(series)
    steps.script(SCRIPTS["add"])
    steps.script(lambda section: _to(section, "DD", "AA"), told=False)
    steps.draw("AA")
    _, listed = steps.undo()
    assert "DD" not in listed
    _check(series, _file(series))


def test_a_shift_the_file_does_not_have_is_no_change(series):
    """The file rounds points, so only the step's object is measured again."""
    steps = Steps(series)
    steps.draw("AA")
    for trace in steps.section.contours["BB"]:
        trace.points = [(x + 1e-12, y) for x, y in trace.points]
    updated, _ = steps.undo()
    assert updated == {"AA"}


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


def test_undo_in_the_window(store, window, main_window_dialogs, monkeypatch):
    """The rows of the list, a visit to an import-conflict flag, and Delete."""
    series, field = window.series, window.field
    for snum in (60, 61):
        window.changeSection(snum)
    _start(series.loadSection(SNUM))
    window.changeSection(SNUM)
    first = _file(series)
    window.setToFlag(Flag("import-conflict_CC", 1, 1, SNUM, (255, 0, 0)))
    _draw(window, "AA")
    window.saveAllData()
    for snum in (60, 61):
        window.changeSection(snum)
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
