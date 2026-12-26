"""Hiding and showing across the series writes each section's store directly.

`Series.hideObjects`, `restoreObjectVisibility` and `hideAllTraces` change
traces through `Section.setTraceAttribute`, which writes the trace, its row in
the columnar store and `modified_contours` together. They used to write the
trace alone and rebuild the store after it.

The store is checked at the start of each `Section.save`, before the save
rebuilds it: that is what drawing, hover and export would have read.
"""

import json
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.section import Section


@pytest.fixture
def series(real_series):
    """The real series with, on its first section that has traces, a contour of
    three or more, of which the second is hidden."""
    snum = next(
        n for n in sorted(real_series.sections)
        if real_series.loadSection(n).tracesAsList()
    )
    section = real_series.loadSection(snum)
    name = sorted(section.contours, key=str)[-1]
    source = section.contours[name][0]
    while len(section.contours[name]) < 3:
        section.addTrace(source.copy(), log_event=False)
    section.hideTraces([section.contours[name][1]], True, log_event=False)
    section.save()
    # the fixture's files are in an older form, which any first save rewrites
    for n in real_series.sections:
        real_series.loadSection(n).save()
    real_series.edited = (snum, name)
    return real_series


def _state(section) -> list:
    """Every trace: contour, place, id and saved row, in contour order."""
    return [
        (name, i, section.traceID(trace), trace.getList())
        for name, contour in section.contours.items()
        for i, trace in enumerate(contour)
    ]


def _withoutHidden(state) -> list:
    """`_state` with the one value these commands change left out."""
    out = []
    for name, i, trace_id, row in state:
        row = list(row)
        del row[6]
        out.append((name, i, trace_id, row))
    return out


def _seriesState(series) -> dict:
    return {n: _state(series.loadSection(n)) for n in sorted(series.sections)}


def _files(series) -> dict:
    out = {}
    for n in sorted(series.sections):
        with open(series.loadSection(n).filepath, "rb") as f:
            out[n] = f.read()
    return out


@pytest.fixture
def saves(series, monkeypatch):
    """What each section saved held, and the store rebuilds asked for.

    Each save compares the store with the traces before it writes. The repair
    is counted and still runs, except that a first build is not a repair.
    """
    seen = {"saved": [], "repairs": 0}
    save, resync = Section.save, Section.resyncColumnarStore

    def checkedSave(self, *args, **kwargs):
        self._assertColumnsMatchObjectModel("the edit, before the save")
        assert self._columns.contourNamesInInsertionOrder() == [
            name for name, contour in self.contours.items() if len(contour)
        ]
        seen["saved"].append(self.n)
        return save(self, *args, **kwargs)

    def countedResync(self):
        if self._columns is not None:
            seen["repairs"] += 1
        return resync(self)

    monkeypatch.setattr(Section, "save", checkedSave)
    monkeypatch.setattr(Section, "resyncColumnarStore", countedResync)
    return seen


def _hideObject(series, states=None):
    series.hideObjects([series.edited[1]], True, states, log_event=False)


def _showObject(series, states=None):
    series.hideObjects([series.edited[1]], False, states, log_event=False)


def _hideAll(series, states=None):
    series.hideAllTraces(True, states, log_event=False)


def _restore(series, states=None):
    """Put back the opposite of what every trace of the object has now."""
    name = series.edited[1]
    snapshot = series.snapshotObjectVisibility([name])
    flipped = {
        name: {n: [not h for h in flags] for n, flags in snapshot[name].items()}
    }
    assert series.restoreObjectVisibility(flipped, states, log_event=False)


COMMANDS = [
    pytest.param(_hideObject, id="hideObjects"),
    pytest.param(_showObject, id="hideObjects-show"),
    pytest.param(_restore, id="restoreObjectVisibility"),
    pytest.param(_hideAll, id="hideAllTraces"),
]


@pytest.mark.parametrize("command", COMMANDS)
def test_the_store_holds_the_new_flags_without_a_rebuild(series, saves, command):
    before = _seriesState(series)

    command(series)

    assert saves["saved"], "the command changed no section"
    assert saves["repairs"] == 0
    after = _seriesState(series)
    assert after != before
    # the ids, the places, the contour order and every other value are as they were
    assert {n: _withoutHidden(s) for n, s in after.items()} == {
        n: _withoutHidden(s) for n, s in before.items()
    }


def test_each_command_sets_the_flags_it_names(series):
    snum, name = series.edited

    def flags():
        return [t.hidden for t in series.loadSection(snum).contours[name]][:3]

    assert flags() == [False, True, False]
    _restore(series)
    assert flags() == [True, False, True]
    _hideObject(series)
    assert flags() == [True, True, True]
    _showObject(series)
    assert flags() == [False, False, False]
    _hideAll(series)
    assert all(
        t.hidden for n in series.sections for t in series.loadSection(n).tracesAsList()
    )


@pytest.mark.parametrize("command", COMMANDS)
def test_undo_and_redo_give_back_the_same_files(series, command):
    states = SeriesStates(series)
    before = _files(series)

    command(series, states)
    after = _files(series)
    assert after != before

    states.undoState()
    assert _files(series) == before
    states.undoState(redo=True)
    assert _files(series) == after


def test_the_edited_trace_keeps_its_row_and_its_id(series):
    snum, name = series.edited
    section = series.loadSection(snum)
    store = section._columns
    trace = section.contours[name][0]
    rows, trace_id = store.rowsForContour(name), section.traceID(trace)
    generation = store.generation
    section.clearTracking()

    section.setTraceAttribute(trace, "hidden", True)
    section.setTraceAttribute(trace, "closed", not trace.closed)
    section.setTraceAttribute(trace, "tags", {"new", "tags"})

    assert section._columns is store
    assert store.generation > generation
    assert store.rowsForContour(name) == rows
    assert section.traceID(trace) == trace_id
    assert section.getAllModifiedNames() == {name}
    assert store.getFlag(rows[0], "hidden") is True
    assert store.getFlag(rows[0], "closed") is trace.closed
    assert trace.tags == store.getTags(rows[0]) == {"new", "tags"}
    section._assertColumnsMatchObjectModel("setTraceAttribute")

    # mark=False writes both copies and names no contour
    section.clearTracking()
    section.setTraceAttribute(trace, "hidden", False, mark=False)
    assert trace.hidden is store.getFlag(rows[0], "hidden") is False
    assert section.getAllModifiedNames() == set()


def test_an_emptied_contour_is_still_named_as_modified(series, monkeypatch):
    """hideObjects and hideAllTraces mark the contours they were asked for,
    one with no traces left included."""
    snum, name = series.edited
    marked = []
    load = type(series).loadSection

    def withAnEmptyContour(self, n):
        section = load(self, n)
        if n == snum:
            for trace in list(section.contours[name]):
                section.removeTrace(trace, log_event=False)
            section.clearTracking()
            marked.append(section)
        return section

    monkeypatch.setattr(type(series), "loadSection", withAnEmptyContour)
    monkeypatch.setattr(Section, "save", lambda self, *a, **k: None)
    _hideObject(series)
    _hideAll(series)
    assert len(marked) == 2
    for section in marked:
        assert name in section.modified_contours


## A file can hold values the format does not name, and opening keeps them. The
## store cannot hold a fractional color, so that row differs from its trace
## before any edit, and a null flag is not the same as no flag given.
ODD_NAME = "dendrite01"


@pytest.fixture
def openWith(tmp_path):
    """Open a series whose section 1 has one odd value on the object's first
    trace, which is visible there and on section 0."""
    opened = []

    def _open(column, value):
        data = json.loads(
            (Path(__file__).parent / "fixtures" / "parity_series.jser").read_text()
        )
        rows = [data["sections"][n]["contours"][ODD_NAME][0] for n in (0, 1)]
        for row in rows:
            row[5] = False
        rows[1][column] = value
        path = tmp_path / "odd.jser"
        path.write_text(json.dumps(data))
        series = Series.openJser(str(path))
        series.setSettingsStore(DictSettingsStore())
        opened.append(series)
        return series

    yield _open
    for series in opened:
        series.close()


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(lambda s: s.hideObjects([ODD_NAME], True), id="hideObjects"),
        pytest.param(lambda s: s.hideAllTraces(True), id="hideAllTraces"),
        pytest.param(
            lambda s: s.restoreObjectVisibility({ODD_NAME: {0: [True], 1: [True]}}),
            id="restoreObjectVisibility",
        ),
    ],
)
def test_a_fractional_color_does_not_stop_the_command_partway(openWith, command):
    series = openWith(2, [1.5, 2, 3])

    command(series)

    traces = [series.loadSection(n).contours[ODD_NAME][0] for n in (0, 1)]
    assert [t.hidden for t in traces] == [True, True]
    assert list(traces[1].color) == [1.5, 2, 3]


def test_a_null_flag_comes_back_as_it_was(openWith):
    series = openWith(5, None)
    series.loadSection(1).save()  # the snapshot then reads the flag as saved
    snapshot = series.snapshotObjectVisibility([ODD_NAME])
    assert snapshot[ODD_NAME][1][0] is None

    series.hideObjects([ODD_NAME], True)
    assert series.restoreObjectVisibility(snapshot)

    assert series.loadSection(1).contours[ODD_NAME][0].hidden is None
    assert series.snapshotObjectVisibility([ODD_NAME]) == snapshot
