"""Points unchanged since the load are saved without being rounded again.

A save rounds every point to 7 places. The file a save wrote holds rounded
values, so for a trace nobody touched the rounding only gave the file's own
values back, and it was most of the time a recolor or a tag edit took on a
dense section. `markRounded` finds those traces for a whole section at once.
What is written must stay byte for byte what rounding every point gives.
"""
import math
import random

import numpy as np
import pytest

from PyReconstruct.modules.constants.fast_json import fast_dumps
from PyReconstruct.modules.datatypes import trace as trace_module
from PyReconstruct.modules.datatypes.columnar_store import coordinatesFromRow
from PyReconstruct.modules.datatypes.lazy_points import LazyPoints, markRounded
from PyReconstruct.modules.datatypes.trace import Trace, roundedCoordinates


def _loaded(x, y):
    trace = Trace("loaded", (255, 0, 0))
    trace.points = LazyPoints.fromRow(x, y, coordinatesFromRow(x, y))
    return trace


def _axis(rng, n):
    return [round(rng.uniform(-60, 60), 7) for _ in range(n)]


def _rounding_every_point(trace):
    return fast_dumps(list(roundedCoordinates(list(trace.points))))


def _written(trace):
    markRounded([trace.points])
    return fast_dumps(trace.getList(include_name=False)[:2])


@pytest.fixture
def rounds(monkeypatch):
    calls = []
    real = trace_module._roundedFloatPairs

    def counted(points):
        calls.append(len(points))
        return real(points)
    monkeypatch.setattr(trace_module, "_roundedFloatPairs", counted)
    return calls


def test_rounded_points_are_written_without_rounding_or_reading_them(rounds):
    rng = random.Random(1)
    trace = _loaded(_axis(rng, 50), _axis(rng, 50))
    written = _written(trace)
    assert trace.points.pending
    assert rounds == []
    assert written == _rounding_every_point(trace)
    # once something has read the points they are rounded, the first time only
    assert not trace.points.pending
    rounds.clear()
    assert _written(trace) == written
    assert _written(trace) == written
    assert rounds == [50]


@pytest.mark.parametrize("value", [
    0.123456789, 1 / 3, -1e-9, 5e-8, 1.00000005, 7, -3, True, 2 ** 40,
    1e9 + 0.12345678, 1e12, 1e300, -0.0, 0.0, 2.0,
    math.nan, math.inf, -math.inf,
])
@pytest.mark.parametrize("axis", [0, 1])
@pytest.mark.parametrize("read_first", [False, True])
def test_any_value_is_written_as_rounding_writes_it(value, axis, read_first):
    row = [[0.5, 1.25, 2.0], [3.5, 4.25, 5.0]]
    row[axis][1] = value
    trace = _loaded(*row)
    if read_first:
        markRounded([trace.points])
        list(trace.points)
    assert _written(trace) == _rounding_every_point(trace)


def test_one_trace_that_needs_rounding_does_not_change_its_neighbors(rounds):
    rng = random.Random(2)
    traces = [_loaded(_axis(rng, n), _axis(rng, n)) for n in (1, 7, 3, 40, 2)]
    raw = [rng.random() for _ in range(5)]
    traces.insert(2, _loaded(raw, list(raw)))
    markRounded(trace.points for trace in traces)
    rows = [fast_dumps(trace.getList(include_name=False)[:2]) for trace in traces]
    assert rounds == [5]
    assert rows == [_rounding_every_point(trace) for trace in traces]


def test_the_lists_written_are_not_the_traces_own():
    trace = _loaded([0.5, 1.5], [2.5, 3.5])
    markRounded([trace.points])
    for _ in range(3):
        x, y = trace.getList(include_name=False)[:2]
        assert (x, y) == ([0.5, 1.5], [2.5, 3.5])
        x[0] = 99.0
        y.append(99.0)
    assert trace.points.pending
    assert trace.points == [(0.5, 2.5), (1.5, 3.5)]


@pytest.mark.parametrize("change", [
    lambda p: p.__setitem__(1, (p[1][0] + 1e-7, p[1][1])),
    lambda p: p.__setitem__(1, (p[1][0] + 1e-9, p[1][1])),
    lambda p: p.__setitem__(slice(0, 2), [p[1], p[0]]),
    lambda p: p.__delitem__(0),
    lambda p: p.append((1 / 3, 2 / 3)),
    lambda p: p.extend([(1 / 3, 2 / 3)]),
    lambda p: p.insert(0, (1 / 3, 2 / 3)),
    lambda p: p.pop(),
    lambda p: p.remove(p[2]),
    lambda p: p.reverse(),
    lambda p: p.sort(),
    lambda p: p.clear(),
    lambda p: p.__iadd__([(1 / 3, 2 / 3)]),
    lambda p: p.__imul__(2),
])
@pytest.mark.parametrize("saved_before", [False, True])
def test_a_point_changed_in_place_is_what_the_save_writes(change, saved_before):
    rng = random.Random(3)
    trace = _loaded(_axis(rng, 6), _axis(rng, 6))
    if saved_before:
        _written(trace)
    before = list(trace.points)
    change(trace.points)
    assert trace.points != before
    assert _written(trace) == _rounding_every_point(trace)


def test_a_loaded_section_saves_the_bytes_rounding_every_point_gives(
        real_series, monkeypatch, rounds):
    rng = random.Random(4)
    for n in sorted(real_series.sections):
        section = real_series.loadSection(n)
        traces = section.tracesAsList()
        unrounded = [t for t in traces if any(
            round(v, 7) != v or type(v) is not float
            for point in list(t.points) for v in point
        )]
        section = real_series.loadSection(n)
        rounds.clear()
        section.getDict()
        assert len(rounds) == len(unrounded)
        # move one point of some traces, below and above the rounding
        for trace in rng.sample(section.tracesAsList(), min(3, len(traces))):
            x, y = trace.points[0]
            trace.points[0] = (x + rng.choice([1e-9, 0.25]), y)
        saved = fast_dumps(section.getDict())
        with monkeypatch.context() as patch:
            patch.setattr(
                Trace, "_roundedPoints",
                lambda t: roundedCoordinates(list(t.points)),
            )
            assert fast_dumps(section.getDict()) == saved


def _retype(points):
    np.asarray(points, dtype=float).dtype = np.int64


def _reshape(points):
    np.asarray(points, dtype=float).shape = (2, len(points))


def _write(points):
    array = np.asarray(points, dtype=float)
    array.setflags(write=True)
    array[:] = 1 / 3


# what a script can do to the points without a method of LazyPoints running
PAST_THE_CLASS = {
    "retype": _retype,
    "reshape": _reshape,
    "write": _write,
    "list.reverse": list.reverse,
    "list.append": lambda points: list.append(points, (0.25, 1 / 3)),
    "reverse": lambda points: points.reverse(),
}


@pytest.mark.parametrize("read", [False, True])
@pytest.mark.parametrize("saved_before", [False, True])
@pytest.mark.parametrize("change", PAST_THE_CLASS)
def test_a_save_writes_the_points_the_trace_holds(change, saved_before, read):
    rng = random.Random(5)
    trace = _loaded(_axis(rng, 6), _axis(rng, 6))
    if saved_before:
        _written(trace)
    if read:
        list(trace.points)
    PAST_THE_CLASS[change](trace.points)
    first, second = _written(trace), _written(trace)
    assert first == second == _rounding_every_point(trace)


def test_a_changed_array_does_not_pass_points_off_as_rounded():
    trace = _loaded([1 / 3, 0.5], [2 / 3, 1.5])
    array = np.asarray(trace.points, dtype=float)
    array.setflags(write=True)
    array[:] = 0.5  # rounded, unlike the points
    assert trace.points.pending
    assert _written(trace) == fast_dumps([[0.3333333, 0.5], [0.6666667, 1.5]])


@pytest.mark.parametrize("change", PAST_THE_CLASS)
def test_the_points_the_trace_holds_are_there_after_reopening(real_series, change):
    n = sorted(real_series.sections)[0]
    section = real_series.loadSection(n)
    trace = Trace("reopened", (255, 0, 0))
    trace.points = [(1.0, 4.0), (2.0, 5.0), (3.0, 6.5)]
    section.addTrace(trace)
    section.save()

    section = real_series.loadSection(n)
    section.save()
    points = section.contours["reopened"][0].points
    list(points)
    PAST_THE_CLASS[change](points)
    held = list(points)
    try:
        section.save()
    except ValueError:
        # the array was reshaped: the file is written, the store is not rebuilt
        assert change == "reshape"
    reopened = list(real_series.loadSection(n).contours["reopened"][0].points)
    assert reopened == [(round(x, 7), round(y, 7)) for x, y in held]
