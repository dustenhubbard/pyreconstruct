"""An edit of many traces checks the section's trace count once, at its end.

The check walks every contour. Run after each trace added or removed, it made
a recolor of every trace on a dense section grow with the square of the trace
count: 1.5 s for 4,400 traces. The commands below must still raise when the
store and the section stop holding the same number of traces, and a single
add or remove must still check at once.
"""
import pytest

from PyReconstruct.modules.constants.fast_json import fast_dumps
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
def test_a_command_checks_the_count_once(section, checks, command):
    COMMANDS[command](section, _mine(section))
    assert len(checks) == 1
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


@pytest.mark.parametrize("command", COMMANDS)
def test_a_trace_slipped_past_the_store_is_caught_by_the_command(section, command):
    # a contour edited outside Section: the store does not hold this trace
    traces = _mine(section)
    section.contours[traces[0].name].traces.append(_trace(traces[0].name))
    with pytest.raises(ColumnarDualWriteMismatch, match="live row"):
        COMMANDS[command](section, traces)
    assert not section._in_one_edit


def test_a_command_that_raises_keeps_its_error_and_the_next_edit_checks(
        section, checks, monkeypatch):
    traces = _mine(section)

    def fail(self, *args):
        raise RuntimeError("no radius")
    with monkeypatch.context() as patch:
        patch.setattr(Trace, "resize", fail)
        with pytest.raises(RuntimeError, match="no radius"):
            section.editTraceRadius(traces, 2.0)
    assert checks == []
    section.addTrace(_trace("one_edit_after"))
    assert checks == ["addTrace"]


@pytest.mark.parametrize("command", [
    lambda s, n: s.deleteObjects([f"one_edit_{i}" for i in range(3)]),
    lambda s, n: s.deleteTracesFromSections([f"one_edit_{i}" for i in range(3)], [n]),
    lambda s, n: s.deleteAllTraces("one_edit_1"),
    lambda s, n: s.copyObjects([f"one_edit_{i}" for i in range(3)]),
    lambda s, n: s.copyTracesToSections([_trace("new", i) for i in range(4)], [n]),
])
def test_a_series_command_checks_each_section_once(section, checks, command):
    section.save()
    checks.clear()
    command(section.series, section.n)
    assert len(checks) == 1
    section.series.loadSection(section.n)._assertColumnsMatchObjectModel("reload")


def test_edits_inside_an_edit_are_checked_at_the_end_of_the_outer_one(section, checks):
    traces = _mine(section)
    with section.oneEdit("outer"):
        section.makeNegative(traces)
        section.deleteTraces(traces[:2])
        assert checks == []
    assert checks == ["outer"]


def test_a_section_without_a_store_edits_as_before():
    section = Section.__new__(Section)
    trace = _trace("bare")
    section.contours, section.selected_traces = {}, []
    section.added_traces, section.removed_traces = [], []
    section.addTrace(trace, log_event=False)
    section.makeNegative([trace], log_event=False)
    assert trace.negative
