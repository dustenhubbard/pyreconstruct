"""Undo and redo put a section's contours back in its columnar store too.

`Section.replaceContours` puts contours back, and `Section.restoreTransforms`
the transforms. Each test here reads the store or the drawing's cached bounds
right after a step, before any save could rebuild the store.
"""

import pytest

from PyReconstruct.modules.backend.func.state_manager import SectionStates
from PyReconstruct.modules.backend.view.trace_layer import TraceLayer
from PyReconstruct.modules.datatypes import Contour, Section, Trace, Transform
from PyReconstruct.modules.datatypes.columnar_store import SectionColumns
from PyReconstruct.modules.datatypes.section import ColumnarDualWriteMismatch


def _trace(name, x=0.0):
    trace = Trace(name, (0, 255, 0), True)
    trace.points = [(x, 0.0), (x + 1.0, 0.0), (x + 1.0, 1.0)]
    return trace


@pytest.fixture
def section(real_series):
    """A section holding b (two traces), a and c, in that order."""
    section = real_series.loadSection(0)
    assert not section.contours, "fixture section 0 changed"
    for name, x in (("b", 1.0), ("a", 2.0), ("c", 3.0), ("b", 4.0)):
        section.addTrace(_trace(name, x), log_event=False)
    # the first undo state is a copy of the file
    section.save()
    section.clearTracking()
    return section


@pytest.fixture
def states(section, real_series):
    return SectionStates(section, real_series)


@pytest.fixture
def no_resync(monkeypatch):
    def refuse(self):
        raise AssertionError("an undo or a redo called the repair")

    def turnOn():
        monkeypatch.setattr(Section, "resyncColumnarStore", refuse)

    return turnOn


def _ids(section):
    return {t: section._columns.getID(row) for t, row in section._column_rows.items()}


def _inStep(section):
    """The store holds the section's traces, values and order of names."""
    section._assertColumnsMatchObjectModel("the step")
    assert section._columns.contourNamesInInsertionOrder() == [
        name for name, contour in section.contours.items() if len(contour)
    ]


def _state(section):
    """What a step that fails must leave alone."""
    return (
        section.contours, list(section.contours.items()),
        [t for c in section.contours.values() for t in c],
        section._columns, section._columns.generation,
        section._column_rows, dict(section._column_rows),
    )


# --------------------------------------------------------------------------- #
# Section.replaceContours                                                      #
# --------------------------------------------------------------------------- #
def test_a_replaced_name_keeps_its_place_and_a_new_one_goes_last(section):
    a, new = _trace("a", 9.0), _trace("new", 8.0)

    section.replaceContours({"new": Contour("new", [new]), "a": Contour("a", [a])})

    assert list(section.contours) == ["b", "a", "c", "new"]
    assert section.contours["a"].getTraces() == [a]
    _inStep(section)


def test_only_the_replaced_traces_get_a_new_id(section):
    before = _ids(section)
    old = section.contours["a"][0]

    section.replaceContours({"a": section.contours["a"].copy()})

    after = _ids(section)
    new = section.contours["a"][0]
    assert new is not old and old not in after
    assert after[new] not in before.values()
    assert {t: i for t, i in after.items() if t is not new} == {
        t: i for t, i in before.items() if t is not old
    }


def test_replacing_the_whole_leaves_out_every_other_name(section):
    section.replaceContours({"b": section.contours["b"]}, whole=True)

    assert list(section.contours) == ["b"]
    assert len(section._columns) == 2
    _inStep(section)


def test_replacing_the_whole_takes_the_names_and_the_order_given(section):
    new = Contour("new", [_trace("new", 8.0)])

    section.replaceContours(
        {"new": new, "a": section.contours["a"], "b": section.contours["b"]}, whole=True
    )

    assert list(section.contours) == ["new", "a", "b"]
    assert len(section._columns) == 4
    _inStep(section)


def test_replacing_every_contour_with_none_empties_the_store(section):
    generation = section._columns.generation

    section.replaceContours({}, whole=True)

    assert section.contours == {} and len(section._columns) == 0
    assert section._columns.generation > generation


@pytest.mark.parametrize("whole", [False, True])
def test_a_store_that_cannot_be_built_changes_nothing(section, monkeypatch, whole):
    before = _state(section)
    # the last contour's rows are the ones that do not add up, so the build
    # has gone through the others by then
    real = SectionColumns.rowsForContour
    monkeypatch.setattr(
        SectionColumns, "rowsForContour",
        lambda self, name: real(self, name)[:-1] if name == "c" else real(self, name),
    )

    with pytest.raises(ColumnarDualWriteMismatch, match="building the store"):
        section.replaceContours(
            {name: contour.copy() for name, contour in section.contours.items()},
            whole=whole,
        )
    monkeypatch.undo()

    after = _state(section)
    assert after == before
    assert after[0] is before[0] and after[3] is before[3] and after[5] is before[5]
    # and the section takes the next edit
    section.removeTrace(section.contours["b"][0], log_event=False)
    _inStep(section)


# --------------------------------------------------------------------------- #
# Section.restoreTransforms                                                    #
# --------------------------------------------------------------------------- #
def test_restoring_the_transforms_moves_the_generation_and_no_row(section):
    tforms = section.tforms.copy()
    tforms["default"] = Transform([1.0, 0.0, 7.0, 0.0, 1.0, 8.0])
    rows, generation = dict(section._column_rows), section._columns.generation

    section.restoreTransforms(tforms, {"default": "then"})

    assert section.tforms is tforms
    assert section.tform_changed == {"default": "then"}
    assert section._column_rows == rows
    assert section._columns.generation > generation


# --------------------------------------------------------------------------- #
# undo and redo                                                                #
# --------------------------------------------------------------------------- #
def _bounds(layer, section):
    return [tuple(b) for b in layer._rawBounds(section.tracesAsList())]


def _drawnRight(layer, section):
    """The bounds the drawing takes from the store are the traces' own."""
    assert _bounds(layer, section) == [t.getBounds() for t in section.tracesAsList()]


def _move(section, name, x):
    """Move a contour's first trace: same number of points, new bounds."""
    section.selected_traces = [section.contours[name][0]]
    section.translateTraces(x, 0.0, log_event=False)
    section.selected_traces = []


@pytest.mark.parametrize("edits", [1, 3], ids=["to the first state", "to a later state"])
def test_the_drawing_and_the_store_follow_each_undo_and_redo(
    section, states, real_series, no_resync, edits
):
    layer = TraceLayer(section, real_series)
    seen = [_bounds(layer, section)]
    for k in range(edits):
        _move(section, "abc"[k], 10.0 * (k + 1))
        states.addState(section, real_series)
        section.clearTracking()
        seen.append(_bounds(layer, section))
    assert len({tuple(sorted(s)) for s in seen}) == edits + 1
    no_resync()

    for step, back in (
        [(states.undoState, k) for k in reversed(range(edits))]
        + [(states.redoState, k + 1) for k in range(edits)]
    ):
        step(section, real_series)
        _inStep(section)
        _drawnRight(layer, section)
        assert sorted(_bounds(layer, section)) == sorted(seen[back])


def test_undo_and_redo_of_a_deleted_object_keep_the_order_of_names(
    section, states, real_series, no_resync
):
    for name in ("a", "b"):
        for trace in section.contours[name].getTraces():
            section.removeTrace(trace, log_event=False)
        states.addState(section, real_series)
        section.clearTracking()
    no_resync()

    def held():
        return [(name, len(contour)) for name, contour in section.contours.items()]

    states.undoState(section, real_series)
    assert held() == [("b", 2), ("a", 0), ("c", 1)]
    _inStep(section)
    # the first state is a copy of the file, which has its names sorted
    states.undoState(section, real_series)
    assert held() == [("a", 1), ("b", 2), ("c", 1)]
    _inStep(section)
    states.redoState(section, real_series)
    assert held() == [("a", 0), ("b", 2), ("c", 1)]
    _inStep(section)


def test_the_save_after_an_undo_finds_nothing_to_report(
    section, states, real_series, capsys
):
    _move(section, "a", 5.0)
    states.addState(section, real_series)
    states.undoState(section, real_series)
    store = section._columns

    section.save()

    assert "the columnar store" not in capsys.readouterr().err
    assert section._columns is store


@pytest.mark.parametrize("edits", [1, 2], ids=["to the first state", "to a later state"])
def test_a_step_whose_store_cannot_be_built_can_be_taken_again(
    section, states, real_series, monkeypatch, edits
):
    """The step stops before the section or the undo stacks change."""
    for k in range(edits):
        _move(section, "ab"[k], 5.0)
        states.addState(section, real_series)
        section.clearTracking()

    for step, back in ((states.undoState, 1), (states.redoState, 0)):
        before = _state(section)
        stacks = list(states.undo_states), list(states.redo_states)
        current = states.current_state
        monkeypatch.setattr(SectionColumns, "rowsForContour", lambda self, name: [])
        with pytest.raises(ColumnarDualWriteMismatch, match="building the store"):
            step(section, real_series)
        monkeypatch.undo()
        assert _state(section) == before
        assert (states.undo_states, states.redo_states) == stacks
        assert states.current_state is current

        step(section, real_series)
        _inStep(section)
        assert len(states.redo_states) == back
