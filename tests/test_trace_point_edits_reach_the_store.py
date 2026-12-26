"""Every edit of a trace's points reaches the section's store.

The draw cull and the hover lookup read each trace's bounds from the
section's columnar store, keyed on the store's generation. A point edit that
leaves the store as it was, with the same point count, keeps the old box
until the next save: the draw can drop a trace that moved onto the screen,
and the hover can miss it. So every operation that changes the points of a
trace a section holds must move the store with it, through a Section method
or through resyncColumnarStore().

test_section_columnar_dual_write.py scans the source for a new direct edit
site. The tests here drive the operations the application has, in three
groups, each checked with the instrument its path allows:

- Section methods, a merge, and the field's smoothing, undo and redo act on
  a section the test holds. After each, the store must match the object
  model, its generation must have moved, and a trace layer's bounds must be
  the bounds of the live points.
- Series methods (smoothing an object, the self-crossing repair, copying
  traces to sections) load and save each section themselves, and the save
  rebuilds the store and reports any drift it finds. After each, no drift
  report may appear and the reloaded points must show the edit. Smoothing an
  object must also need no resyncColumnarStore() before a save.
- A planted direct edit shows that the store check, the generation and the
  cached bounds each see it, that resyncColumnarStore() clears it, and that
  a save reports it and leaves a current store.
"""

import json
from pathlib import Path

import numpy as np
import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.backend.view.trace_layer import TraceLayer, pointBounds
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes.section import (
    ColumnarDualWriteMismatch,
    Section,
)


# the save's report of a store that an edit outside Section left behind
DRIFT = "outside Section without calling resyncColumnarStore()"

SQUARE = [(0.5, 0.5), (1.5, 0.5), (1.5, 1.5), (0.5, 1.5)]
# a closed outline that crosses itself: the self-crossing repair accepts it
SPIKED_SQUARE = [
    (0.0, 0.0), (10.0, 0.0), (10.0, 10.0),
    (5.0, 10.0), (5.0, 10.5), (5.0, 10.0),
    (0.0, 10.0),
]
# an object of the fixture series with traces on more than one section
OBJECT = "d03p12"


def _busiest(series):
    sections = [series.loadSection(n) for n in sorted(series.sections)]
    populated = [s for s in sections if s.contours]
    assert populated, "the fixture series has no populated section"
    return max(populated, key=lambda s: len(s.tracesAsList()))


def _firstTrace(section):
    name = sorted(section.contours, key=str)[0]
    return section.contours[name][0]


def _points(trace):
    return [tuple(p) for p in trace.points]


def _aTrace(name, points=SQUARE):
    trace = Trace(name, (11, 22, 33), closed=True)
    trace.points = list(points)
    return trace


def _warmLayer(section, series):
    """A trace layer whose bounds cache already holds this section's store."""
    layer = TraceLayer(section, series)
    layer._rawBounds(section.tracesAsList())
    return layer


def _storeIsCurrent(section, layer, generation, operation):
    """The store holds the object model, its generation moved, the bounds are live."""
    section._assertColumnsMatchObjectModel(operation)
    assert section._columns.generation > generation, (
        f"{operation} changed trace points and left the store generation at "
        f"{generation}: every generation-keyed cache still holds the old points"
    )
    traces = section.tracesAsList()
    bounds = layer._rawBounds(traces)
    expected = np.array([pointBounds(t.points) for t in traces])
    assert np.array_equal(bounds, expected, equal_nan=True), (
        f"after {operation} the trace layer's bounds are not the live points' bounds"
    )


@pytest.fixture
def section(real_series):
    section = _busiest(real_series)
    assert section._columns is not None
    return section


@pytest.fixture
def layer(section, real_series):
    return _warmLayer(section, real_series)


# --- edits through Section ---------------------------------------------------

def _translate(section, trace):
    section.addSelectedTrace(trace)
    section.translateTraces(0.25, -0.5)


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(_translate, id="translateTraces"),
        pytest.param(lambda s, t: s.editTraceRadius([t], 0.9), id="editTraceRadius"),
        pytest.param(lambda s, t: s.editTraceShape([t], SQUARE), id="editTraceShape"),
        pytest.param(lambda s, t: s.setMag(s.mag * 2), id="setMag"),
        pytest.param(
            lambda s, t: s.setTraceGeometry(t, [(x + 0.3, y) for x, y in t.points]),
            id="setTraceGeometry",
        ),
        pytest.param(
            lambda s, t: s.setTraceGeometry(t, [*t.points, (0.25, 0.75)]),
            id="setTraceGeometry-one-more-point",
        ),
    ],
)
def test_a_section_edit_moves_the_store_and_the_bounds(section, layer, operation):
    trace = _firstTrace(section)
    before = _points(trace)
    generation = section._columns.generation

    operation(section, trace)

    assert _points(trace) != before, "the operation did not move the points"
    assert trace in section.contours[trace.name].getTraces()
    _storeIsCurrent(section, layer, generation, "a Section edit")


def test_new_points_keep_the_trace_its_row_and_its_id(section):
    trace = _firstTrace(section)
    store, rows = section._columns, section._columns.rowsForContour(trace.name)
    ids = [section.traceID(t) for t in section.tracesAsList()]
    section.clearTracking()

    section.setTraceGeometry(trace, list(SQUARE))

    assert trace.points == SQUARE
    assert section._columns is store
    assert store.rowsForContour(trace.name) == rows
    assert store.getPoints(rows[0]) == SQUARE
    assert [section.traceID(t) for t in section.tracesAsList()] == ids
    assert section.getAllModifiedNames() == {trace.name}


def test_a_merge_from_another_magnification_moves_both_stores(real_series, section, layer):
    """importTraces scales the donor's traces in place before it compares them."""
    donor = real_series.loadSection(section.n)
    donor.addTrace(_aTrace("merged_in"), log_event=False)
    donor.mag = section.mag * 2
    donor_layer = _warmLayer(donor, real_series)
    donor_before = {id(t): _points(t) for t in donor.tracesAsList()}
    keeper_generation = section._columns.generation
    donor_generation = donor._columns.generation

    section.importTraces(donor)

    assert any(
        _points(t) != donor_before[id(t)]
        for t in donor.tracesAsList() if id(t) in donor_before
    ), "the donor's points were not scaled"
    _storeIsCurrent(section, layer, keeper_generation, "importTraces on the keeper")
    _storeIsCurrent(donor, donor_layer, donor_generation, "importTraces on the donor")


# --- edits through Series, which save each section they touch ---------------
#
# These load their own Section objects and save them before returning, so the
# generation and bounds of a section the test holds say nothing about them.
# The save rebuilds the store and prints DRIFT when the store it replaces had
# fallen behind the object model: a missing store update on any of these
# paths shows up there.

def test_smoothing_an_object_leaves_no_drift_for_the_save_to_find(real_series, capsys):
    numbers = sorted(real_series.getObjectSections([OBJECT]))
    assert numbers
    before = {
        n: [_points(t) for t in real_series.loadSection(n).contours[OBJECT]]
        for n in numbers
    }

    real_series.smoothObject([OBJECT], log_event=False)

    assert DRIFT not in capsys.readouterr().err
    after = {
        n: [_points(t) for t in real_series.loadSection(n).contours[OBJECT]]
        for n in numbers
    }
    assert after != before, "smoothing did not move the points"


def test_smoothing_an_object_needs_no_resync_before_the_save(real_series, monkeypatch):
    saved, rebuilt = [], []
    save, resync = Section.save, Section.resyncColumnarStore

    def checkedSave(self, *args, **kwargs):
        self._assertColumnsMatchObjectModel("smoothing, before the save")
        assert self.getAllModifiedNames() == {OBJECT}
        saved.append(self.n)
        return save(self, *args, **kwargs)

    def countedResync(self):
        if self._columns is not None:  # the first build is not a repair
            rebuilt.append(self.n)
        return resync(self)

    monkeypatch.setattr(Section, "save", checkedSave)
    monkeypatch.setattr(Section, "resyncColumnarStore", countedResync)
    real_series.smoothObject([OBJECT], log_event=False)

    assert sorted(saved) == sorted(real_series.getObjectSections([OBJECT]))
    assert rebuilt == []


def test_undo_and_redo_of_smoothing_an_object_give_back_the_same_files(real_series):
    def files():
        return {
            n: Path(real_series.loadSection(n).filepath).read_bytes()
            for n in sorted(real_series.sections)
        }

    # the fixture's files are in an older form, which any first save rewrites
    for n in real_series.sections:
        real_series.loadSection(n).save()
    states = SeriesStates(real_series)
    before = files()

    real_series.smoothObject([OBJECT], states, log_event=False)
    after = files()
    assert after != before

    states.undoState()
    assert files() == before
    states.undoState(redo=True)
    assert files() == after


def test_a_fractional_color_does_not_stop_smoothing_partway(tmp_path):
    """The store keeps a color as whole numbers, so a file color of 1.5 leaves
    a row that differs from its trace before any edit. Smoothing goes on."""
    name = "dendrite01"
    data = json.loads(
        (Path(__file__).parent / "fixtures" / "parity_series.jser").read_text()
    )
    for n in (0, 1):
        row = data["sections"][n]["contours"][name][0]
        row[0], row[1] = [1, 2, 2, 1], [1, 1, 2, 2]
        row[2] = [1.5, 2, 3]
    path = tmp_path / "odd.jser"
    path.write_text(json.dumps(data))
    series = Series.openJser(str(path))
    series.setSettingsStore(DictSettingsStore())
    try:
        series.smoothObject([name], log_event=False)
        for n in (0, 1):
            trace = series.loadSection(n).contours[name][0]
            assert len(trace.points) > 4, f"section {n} was not smoothed"
            assert list(trace.color) == [1.5, 2, 3]
    finally:
        series.close()


def test_repairing_a_self_crossing_trace_leaves_no_drift(real_series, section, capsys):
    section.addTrace(_aTrace("crossed", SPIKED_SQUARE), log_event=False)
    section.save()
    records = [
        r for r in real_series.findSelfCrossingTraces()
        if r["name"] == "crossed" and r["section"] == section.n
    ]
    assert records and records[0]["repairable"]
    capsys.readouterr()

    repaired = real_series.repairSelfCrossingTraces(records)

    assert repaired == records
    assert DRIFT not in capsys.readouterr().err
    reloaded = real_series.loadSection(section.n).contours["crossed"][0]
    assert _points(reloaded) != SPIKED_SQUARE


def test_copying_traces_to_sections_leaves_no_drift(real_series, section, capsys):
    targets = {n for n in real_series.sections if n != section.n}
    assert targets

    copied_to, skipped = real_series.copyTracesToSections(
        [_aTrace("copied")], targets, log_event=False
    )

    assert sorted(copied_to) == sorted(targets) and skipped == []
    assert DRIFT not in capsys.readouterr().err
    for n in targets:
        target = real_series.loadSection(n)
        copied = target.contours["copied"].getTraces()
        assert len(copied) == 1
        # each copy sits at the source's field position: its points, mapped
        # through its own section's transform, are the points given
        in_field = [target.tform.map(*p) for p in copied[0].points]
        assert np.allclose(in_field, SQUARE, atol=1e-9), n


# --- edits through the field ------------------------------------------------

@pytest.mark.gui
def test_smoothing_the_selection_in_the_field(main_window):
    field = main_window.field
    section = field.section
    layer = field.section_layer
    traces = [t for t in section.tracesAsList() if len(t.points) >= 6][:3]
    assert traces
    for trace in traces:
        section.addSelectedTrace(trace)
    layer._rawBounds(section.tracesAsList())
    before = [_points(t) for t in traces]
    generation = section._columns.generation

    # trace_function hands the selection to the method
    field.smoothTraces()

    assert [_points(t) for t in traces] != before, "smoothing did not move the points"
    _storeIsCurrent(section, layer, generation, "smoothTraces")


@pytest.mark.gui
def test_smoothing_names_a_trace_too_small_to_smooth(main_window, monkeypatch):
    """The skipped trace keeps its points and is still named as modified, and
    a color the store cannot hold does not stop the command before it."""
    field = main_window.field
    section = field.section
    fits, tiny = _aTrace("fits"), _aTrace("tiny", [(x / 500, y / 500) for x, y in SQUARE])
    fits.color = (1.5, 2, 3)
    section.addTrace(tiny, log_event=False)
    section.contours["fits"] = type(section.contours["tiny"])("fits", [fits])
    section.resyncColumnarStore()
    field.saveState()
    before = _points(tiny)
    named = []
    save_state = field.saveState

    def namesThenSave(*args, **kwargs):
        named.append(set(section.getAllModifiedNames()))
        return save_state(*args, **kwargs)

    monkeypatch.setattr(field, "saveState", namesThenSave)
    section.selected_traces = [fits, tiny]
    field.smoothTraces()

    assert named[0] == {"fits", "tiny"}
    assert _points(tiny) == before
    assert _points(fits) != SQUARE
    row = section._columns.rowsForContour("fits")[0]
    assert section._columns.getPoints(row) == _points(fits)


@pytest.mark.gui
@pytest.mark.parametrize("gone_first", [True, False])
def test_smoothing_leaves_out_a_deleted_trace_still_in_the_selection(
    main_window, monkeypatch, gone_first
):
    """Deleting a trace while the mouse button is down on it can leave it in the
    selection. The other selected traces are smoothed, and one undo takes only
    that back."""
    window = main_window
    field = window.field
    section = field.section
    gone, live = _aTrace("gone"), _aTrace("live")
    for trace in (gone, live):
        section.addTrace(trace, log_event=False)
    field.saveState()
    section.selected_traces = [gone]
    field.deleteTraces()
    logged = []
    monkeypatch.setattr(window.series, "addLog", lambda *a: logged.append(a))

    section.selected_traces = [gone, live] if gone_first else [live, gone]
    window.smoothSelection()

    smoothed = _points(live)
    assert len(smoothed) > len(SQUARE)
    assert _points(gone) == SQUARE
    assert logged == [("live", section.n, "Smoothed trace(s)")]
    section._assertColumnsMatchObjectModel("smoothTraces")

    window.undo()
    assert _points(section.contours["live"][0]) == SQUARE
    assert not section.contours.get("gone")
    window.undo(redo=True)
    assert _points(section.contours["live"][0]) == smoothed
    window.undo()

    window.saveToJser()
    with Series.openJser(window.series.jser_fp) as reopened:
        saved = reopened.loadSection(section.n)
        assert _points(saved.contours["live"][0]) == SQUARE
        assert "gone" not in saved.contours


@pytest.mark.gui
def test_smoothing_only_traces_the_section_does_not_hold_changes_nothing(
    main_window, monkeypatch
):
    """Changing the section while the mouse button is down on a trace can put it
    in the next section's selection."""
    window = main_window
    field = window.field
    before = field.section
    trace = _aTrace("elsewhere")
    before.addTrace(trace, log_event=False)
    field.saveState()
    window.changeSection(next(n for n in sorted(window.series.sections) if n != before.n))
    section = field.section
    assert section is not before
    held = [(t.name, _points(t)) for t in section.tracesAsList()]
    logged, states = [], []
    monkeypatch.setattr(window.series, "addLog", lambda *a: logged.append(a))
    monkeypatch.setattr(field, "saveState", lambda *a, **k: states.append(a))

    section.selected_traces = [trace]
    window.smoothSelection()

    assert _points(trace) == SQUARE
    assert [(t.name, _points(t)) for t in section.tracesAsList()] == held
    assert section.getAllModifiedNames() == set()
    assert logged == [] and states == []


@pytest.mark.gui
def test_undo_and_redo_of_a_move(main_window):
    field = main_window.field
    section = field.section
    layer = field.section_layer
    trace = _firstTrace(section)
    name, original = trace.name, _points(trace)
    section.addSelectedTrace(trace)
    field.translate(0.25, -0.5)
    moved = _points(section.contours[name][0])
    assert moved != original
    layer._rawBounds(section.tracesAsList())

    generation = section._columns.generation
    field.undoState()
    assert _points(section.contours[name][0]) == original
    _storeIsCurrent(section, layer, generation, "undo")

    generation = section._columns.generation
    field.undoState(redo=True)
    assert _points(section.contours[name][0]) == moved
    _storeIsCurrent(section, layer, generation, "redo")


# --- the checks above fire on a direct edit ---------------------------------

def _editInPlace(trace):
    """Move every point outside Section, keeping the point count."""
    for i, (x, y) in enumerate(trace.points):
        trace.points[i] = (x + 0.3, y)


def test_a_direct_edit_fails_each_check_until_the_store_is_resynced(section, layer):
    trace = _firstTrace(section)
    generation = section._columns.generation
    stale = layer._rawBounds([trace])[0].copy()

    _editInPlace(trace)

    with pytest.raises(ColumnarDualWriteMismatch):
        section._assertColumnsMatchObjectModel("a direct edit")
    assert section._columns.generation == generation
    # the same point count, so the layer trusts its cached box: the old one
    assert np.array_equal(layer._rawBounds([trace])[0], stale)
    assert not np.array_equal(stale, pointBounds(trace.points))

    section.resyncColumnarStore()

    _storeIsCurrent(section, layer, generation, "resyncColumnarStore")


def test_the_save_reports_a_direct_edit_and_leaves_a_current_store(section, layer, capsys):
    generation = section._columns.generation
    _editInPlace(_firstTrace(section))

    section.save()

    assert DRIFT in capsys.readouterr().err
    _storeIsCurrent(section, layer, generation, "save")
