"""An edit of many traces counts the section's traces twice, not at every trace.

The count walks every contour. Run after each trace added or removed, it made
a recolor of every trace on a dense section grow with the square of the trace
count: 1.5 s for 4,400 traces. It now runs before the edit's first change and
at its end. When the store and the section already hold different numbers of
traces, the edit must be refused with every trace still there, and a single
add or remove must still check at once.
"""
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.constants.fast_json import fast_dumps
from PyReconstruct.modules.datatypes.flag import Flag
from PyReconstruct.modules.datatypes.section import (
    ColumnarDualWriteMismatch,
    Section,
)
from PyReconstruct.modules.datatypes.trace import Trace

SQUARE = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]


def _trace(name, shift=0.0):
    trace = Trace(name, (255, 0, 0))
    trace.points = [(x + shift, y) for x, y in SQUARE]
    return trace


@pytest.fixture
def section(real_series):
    section = real_series.loadSection(sorted(real_series.sections)[0])
    for i in range(6):
        section.addTrace(_trace(f"one_edit_{i // 2}", i), log_event=False)
    return section


def _mine(section):
    return [t for t in section.tracesAsList() if t.name.startswith("one_edit_")]


def _translate(section, traces):
    section.selected_traces = list(traces)
    section.translateTraces(0.5, 0.25)


COMMANDS = {
    "recolor": lambda s, t: s.editTraceAttributes(t, None, (1, 2, 3), None, None),
    "rename": lambda s, t: s.editTraceAttributes(t, "one_edit_new", None, None, None),
    "radius": lambda s, t: s.editTraceRadius(t, 2.0),
    "shape": lambda s, t: s.editTraceShape(t, SQUARE),
    "negative": lambda s, t: s.makeNegative(t),
    "delete": lambda s, t: s.deleteTraces(t),
    "translate": _translate,
}


@pytest.fixture
def checks(monkeypatch):
    calls = []
    real = Section._assertLiveCountMatches

    def counted(self, operation):
        calls.append(operation)
        return real(self, operation)
    monkeypatch.setattr(Section, "_assertLiveCountMatches", counted)
    return calls


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_checks_the_count_twice(section, checks, command):
    COMMANDS[command](section, _mine(section))
    assert len(checks) == 2
    section._assertColumnsMatchObjectModel(command)


@pytest.mark.parametrize("command", COMMANDS)
def test_a_command_writes_what_checking_every_trace_wrote(
        real_series, command, monkeypatch):
    def run(every_trace):
        section = real_series.loadSection(sorted(real_series.sections)[0])
        for i in range(6):
            section.addTrace(_trace(f"one_edit_{i // 2}", i), log_event=False)
        method = COMMANDS[command]
        if every_trace:
            # the undecorated methods, which check at each trace
            for name in ("editTraceAttributes", "editTraceRadius",
                         "editTraceShape", "makeNegative", "deleteTraces",
                         "translateTraces"):
                monkeypatch.setattr(
                    Section, name, getattr(Section, name).__wrapped__)
        method(section, _mine(section))
        return fast_dumps(section.getDict()), section.getAllModifiedNames()
    once = run(False)
    assert run(True) == once


def test_a_single_add_or_remove_checks_at_once(section, checks):
    trace = _trace("one_edit_single")
    section.addTrace(trace)
    section.removeTrace(trace)
    assert checks == ["addTrace", "removeTrace"]


def _held(section):
    """Everything an edit can change on a section."""
    return (
        fast_dumps(section.getDict()),
        [id(t) for t in section.tracesAsList()],
        [id(t) for t in section.selected_traces],
        len(section.added_traces), len(section.removed_traces),
        [str(l) for l in section.series.log_set.all_logs],
        len(section._columns), len(section._column_rows),
    )


@pytest.mark.parametrize("command", COMMANDS)
def test_a_count_already_wrong_refuses_the_command_with_nothing_changed(
        real_series, section, command):
    section.save()
    section.selected_traces = _mine(section)
    traces = _mine(section)
    # a contour edited outside Section: the store does not hold this trace
    section.contours[traces[0].name].traces.append(_trace(traces[0].name))
    before = _held(section)
    with pytest.raises(ColumnarDualWriteMismatch, match="live row"):
        COMMANDS[command](section, traces)
    assert _held(section) == before
    assert not section._in_one_edit and section._edit_rows is None

    # the next save keeps every trace, repairs the store, and edits run again
    section.save()
    reopened = real_series.loadSection(section.n)
    assert len(_mine(reopened)) == len(traces) + 1
    assert fast_dumps(reopened.getDict()) == before[0]
    COMMANDS[command](section, traces)
    section._assertColumnsMatchObjectModel(command)


def test_a_refused_delete_keeps_the_traces_and_adds_no_undo_step(
        real_series, section):
    section.save()
    section = real_series.loadSection(section.n)
    states = SeriesStates(real_series)
    state = states[section]
    traces = _mine(section)
    section.contours[traces[0].name].traces.append(_trace(traces[0].name))
    for name in ("one_edit_0", "one_edit_1", "one_edit_2"):
        real_series.addLog(name, section.n, "Modify trace(s)")
    history = [str(l) for l in real_series.log_set.all_logs]
    on_disk = Path(section.filepath).read_bytes()

    with pytest.raises(ColumnarDualWriteMismatch, match="live row"):
        section.deleteTraces(traces)
    assert Path(section.filepath).read_bytes() == on_disk
    assert len(state.undo_states) == 0
    section.save()
    assert [str(l) for l in real_series.log_set.all_logs] == history
    names = [t.name for t in _mine(real_series.loadSection(section.n))]
    assert sorted(names) == ["one_edit_0"] * 3 + ["one_edit_1"] * 2 + ["one_edit_2"] * 2


def test_an_edit_stops_at_the_trace_that_put_the_store_out_of_step(section, checks):
    traces = _mine(section)
    with pytest.raises(ColumnarDualWriteMismatch, match="this edit should have left"):
        with section.oneEdit("outer"):
            section.removeTrace(traces[0])
            section.addTrace(traces[1])  # already on the section
            section.removeTrace(traces[2])
    assert traces[2] in section.contours[traces[2].name].traces
    assert len(checks) == 1


def test_an_edit_of_no_trace_counts_nothing(section, checks):
    flag = Flag("one_edit_flag", 1, 1, section.n, (255, 0, 0))
    section.addFlag(flag)
    assert section.deleteTraces([]) is False
    section.selected_traces, section.selected_flags = [], [flag]
    section.translateTraces(0.5, 0.25)
    assert section.deleteTraces() is True
    assert flag not in section.flags
    assert checks == []


def test_a_command_that_raises_keeps_its_error_and_the_next_edit_checks(
        section, checks, monkeypatch):
    traces = _mine(section)

    def fail(self, *args):
        raise RuntimeError("no radius")
    with monkeypatch.context() as patch:
        patch.setattr(Trace, "resize", fail)
        with pytest.raises(RuntimeError, match="no radius"):
            section.editTraceRadius(traces, 2.0)
    assert checks == ["an edit made before this removeTrace"]
    section.addTrace(_trace("one_edit_after"))
    assert checks[1:] == ["addTrace"]


@pytest.mark.parametrize("command", [
    lambda s, n: s.deleteObjects([f"one_edit_{i}" for i in range(3)]),
    lambda s, n: s.deleteTracesFromSections([f"one_edit_{i}" for i in range(3)], [n]),
    lambda s, n: s.deleteAllTraces("one_edit_1"),
    lambda s, n: s.copyObjects([f"one_edit_{i}" for i in range(3)]),
    lambda s, n: s.copyTracesToSections([_trace("new", i) for i in range(4)], [n]),
])
def test_a_series_command_checks_each_section_twice(section, checks, command):
    for i in range(3):  # more traces of one object than the two checks
        section.addTrace(_trace("one_edit_1", 10 + i), log_event=False)
    section.save()
    checks.clear()
    command(section.series, section.n)
    assert len(checks) == 2
    section.series.loadSection(section.n)._assertColumnsMatchObjectModel("reload")


def test_edits_inside_an_edit_join_the_outer_one(section, checks):
    traces = _mine(section)
    with section.oneEdit("outer"):
        section.makeNegative(traces)
        section.deleteTraces(traces[:2])
        assert checks == ["an edit made before this removeTrace"]
    assert checks[1:] == ["outer"]


@pytest.mark.parametrize("imported", [0, 2])
def test_an_import_inside_an_edit_starts_the_count_again(
        real_series, section, checks, imported):
    other = real_series.loadSection(sorted(real_series.sections)[1])
    for i in range(imported):
        other.addTrace(_trace(f"foreign_{i}", 20 + i), log_event=False)
    traces = _mine(section)
    held = len(section.tracesAsList())
    checks.clear()
    with section.oneEdit("outer"):
        section.removeTrace(traces[0])
        section.importTraces(
            other, regex_filters=["^foreign_[0-9]$"], flag_conflicts=False)
        section.addTrace(_trace("one_edit_end"))
        section.removeTrace(traces[1])
    assert len(section.tracesAsList()) == held - 1 + imported
    assert checks == [
        "an edit made before this removeTrace",
        "an edit made before this addTrace",
        "outer",
    ]
    section._assertColumnsMatchObjectModel("outer")


def test_a_rebuild_inside_an_edit_does_not_hide_a_wrong_count(section):
    traces = _mine(section)
    with pytest.raises(ColumnarDualWriteMismatch, match="live row"):
        with section.oneEdit("outer"):
            section.removeTrace(traces[0])
            section.resyncColumnarStore()
            section.contours[traces[1].name].traces.append(_trace(traces[1].name))
            section.removeTrace(traces[1])
    assert traces[1] in section.contours[traces[1].name].traces


def test_an_edit_that_ends_without_a_store_counts_nothing(section, checks):
    with section.oneEdit("outer"):
        section.removeTrace(_mine(section)[0])
        section._columns = None
    assert checks == ["an edit made before this removeTrace"]
    section.resyncColumnarStore()
    section._assertColumnsMatchObjectModel("outer")


def test_a_section_without_a_store_edits_as_before():
    section = Section.__new__(Section)
    trace = _trace("bare")
    section.contours, section.selected_traces = {}, []
    section.added_traces, section.removed_traces = [], []
    section.addTrace(trace, log_event=False)
    section.makeNegative([trace], log_event=False)
    assert trace.negative
