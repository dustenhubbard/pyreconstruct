"""Removing a whole contour drops its traces, their rows and its name.

`Section.removeContour` is what the commands that delete whole contours call.
A name deleted from `section.contours` alone kept its place in the columnar
store: the object drawn again on that section was last in one and still first
in the other, and a save did not repair it. These tests read the store before
a save, or after it on the section that was saved.
"""

import pytest

from PyReconstruct.modules.backend.func.state_manager import SectionStates
from PyReconstruct.modules.datatypes import Section, Trace
from PyReconstruct.modules.datatypes.columnar_store import SectionColumns


def _trace(name, x=0.0):
    trace = Trace(name, (0, 255, 0), True)
    trace.points = [(x, 0.0), (x + 1.0, 0.0), (x + 1.0, 1.0), (x, 1.0)]
    return trace


@pytest.fixture
def section(real_series):
    """A saved section holding b (two traces), a and c, in that order."""
    section = real_series.loadSection(0)
    assert not section.contours, "fixture section 0 changed"
    for name, x in (("b", 1.0), ("a", 2.0), ("c", 3.0), ("b", 4.0)):
        section.addTrace(_trace(name, x), log_event=False)
    section.save()
    section.clearTracking()
    return section


@pytest.fixture
def log(real_series, monkeypatch):
    """The history entries made, as (object, section, event)."""
    entries, add = [], real_series.addLog

    def addLog(*args, **kwargs):
        entries.append(args)
        return add(*args, **kwargs)

    monkeypatch.setattr(real_series, "addLog", addLog)
    return entries


@pytest.fixture
def saved(monkeypatch):
    """Check the store of each section as it is saved, and keep the section."""
    sections, save = {}, Section.save

    def checked(self, *args, **kwargs):
        _inStep(self)
        sections[self.n] = self
        return save(self, *args, **kwargs)

    monkeypatch.setattr(Section, "save", checked)
    return sections


def _ids(section):
    return {t: section._columns.getID(row) for t, row in section._column_rows.items()}


def _inStep(section):
    """The store holds the section's traces, values and order of names."""
    section._assertColumnsMatchObjectModel("the removal")
    assert section._columns.contourNamesInInsertionOrder() == [
        name for name, contour in section.contours.items() if len(contour)
    ]


# --------------------------------------------------------------------------- #
# Section.removeContour                                                        #
# --------------------------------------------------------------------------- #
def test_the_traces_their_rows_and_the_name_are_gone(section, log):
    ids, gone = _ids(section), section.contours["b"].getTraces()
    generation = section._columns.generation

    assert section.removeContour("b") is True

    assert list(section.contours) == ["a", "c"]
    assert section._columns.rowsForContour("b") == []
    assert section._columns.generation > generation
    assert section.removed_traces == gone
    assert section.getAllModifiedNames() == {"b"}
    assert log == [("b", 0, "Delete trace(s)")] * 2
    # the traces left keep their ids
    assert _ids(section) == {t: i for t, i in ids.items() if t not in gone}
    _inStep(section)


def test_a_name_the_section_does_not_hold_changes_nothing(section, log):
    generation = section._columns.generation

    assert section.removeContour("other") is False

    assert list(section.contours) == ["b", "a", "c"]
    assert section._columns.generation == generation
    assert not section.getAllModifiedNames() and not log


def test_the_history_can_be_left_alone(section, log):
    section.removeContour("b", log_event=False)

    assert not log
    assert section.getAllModifiedNames() == {"b"}


def test_a_removed_object_drawn_again_goes_last_in_both(section):
    section.removeContour("b")
    section.addTrace(_trace("b", 9.0))

    assert list(section.contours) == ["a", "c", "b"]
    _inStep(section)
    section.save()
    _inStep(section)


def test_a_contour_emptied_before_loses_its_place_too(section):
    section.deleteTraces(section.contours["b"].getTraces())
    assert list(section.contours) == ["b", "a", "c"], "an emptied contour keeps its place"

    assert section.removeContour("b") is True
    section.addTrace(_trace("b", 9.0))

    assert list(section.contours) == ["a", "c", "b"]
    _inStep(section)


def test_a_name_with_rows_left_keeps_its_place_in_the_store():
    """A live row whose name is gone from the index could not be removed."""
    store = SectionColumns(1)
    rows = [
        store.appendRow(name=name, points=[(0.0, 0.0), (1.0, 1.0)], color=[1, 2, 3])
        for name in ("b", "a")
    ]

    store.forgetContour("b")
    assert store.contourNamesInInsertionOrder() == ["b", "a"]
    store.removeRow(rows[0])
    store.forgetContour("b")
    store.forgetContour("never there")
    store.appendRow(name="b", points=[(0.0, 0.0), (1.0, 1.0)], color=[1, 2, 3])
    assert store.contourNamesInInsertionOrder() == ["a", "b"]


def test_a_removal_counts_the_traces_twice(section, monkeypatch):
    """Not after each trace: see tests/test_section_one_edit_count_check.py."""
    for x in range(5):
        section.addTrace(_trace("b", x), log_event=False)
    calls, count = [], Section._assertLiveCountMatches

    def counted(self, operation):
        calls.append(operation)
        return count(self, operation)

    monkeypatch.setattr(Section, "_assertLiveCountMatches", counted)
    section.removeContour("b")
    assert len(calls) == 2


def test_undo_and_redo_of_a_removal(section, real_series):
    states = SectionStates(section, real_series)
    points = [t.points for t in section.contours["b"]]

    section.removeContour("b")
    states.addState(section, real_series)
    states.undoState(section, real_series)
    assert [t.points for t in section.contours["b"]] == points
    _inStep(section)

    states.redoState(section, real_series)
    assert not len(section.contours.get("b", ()))
    _inStep(section)


# --------------------------------------------------------------------------- #
# the commands                                                                 #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("command", [
    lambda series: series.deleteObjects(["b", "a"]),
    lambda series: series.deleteTracesFromSections(["b", "a"], [0]),
], ids=["delete objects", "delete from sections"])
def test_an_object_drawn_again_after_a_delete_goes_last_in_both(
        section, real_series, saved, command):
    command(real_series)

    held = saved[0]
    assert list(held.contours) == ["c"]
    held.addTrace(_trace("b", 9.0))
    held.addTrace(_trace("a", 9.0))
    assert list(held.contours) == ["c", "b", "a"]
    _inStep(held)
