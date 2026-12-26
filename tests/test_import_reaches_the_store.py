"""An import leaves both sections' columnar stores in step with their traces.

`Section.importTraces` merges on copies of the contours, then replaces those of
both sections with `Section.replaceContours`. The section gets the merge. The
other one keeps its own traces, scaled to this magnification. `save` rebuilds
the store, so these tests read the stores before it, and the tests of an import
that fails check that it never got to `save`.
"""

import pytest

from PyReconstruct.modules.datatypes import Contour, Section, Trace


def _trace(name, x=0.0, tag=None, size=1.0):
    trace = Trace(name, (0, 255, 0), True)
    trace.points = [(x, 0.0), (x + size, 0.0), (x + size, size), (x, size)]
    if tag:
        trace.addTag(tag)
    return trace


def _fill(section, traces):
    assert not section.contours, "fixture section 0 changed"
    for trace in traces:
        section.addTrace(trace, log_event=False)
    section.clearTracking()
    return section


@pytest.fixture
def section(real_series):
    """A section holding b (two traces), a and c, in that order."""
    return _fill(real_series.loadSection(0), [
        _trace("b", 10.0), _trace("a", 20.0), _trace("c", 30.0), _trace("b", 40.0),
    ])


@pytest.fixture
def other(section, real_series):
    """The section it imports: twice the magnification, so half the size here.

    Its a is the same trace with a tag, its b another one, and new is a name
    that only it has.
    """
    other = _fill(real_series.loadSection(0), [
        _trace("new", 100.0, size=2.0), _trace("b", 120.0, size=2.0),
        _trace("a", 40.0, tag="theirs", size=2.0),
    ])
    other.mag = section.mag * 2
    return other


@pytest.fixture
def at_save(monkeypatch):
    """Check a section's store when it is saved, and list the ids it has then."""
    seen = []

    def save(self, *args, **kwargs):
        _inStep(self)
        seen.append(_ids(self))

    monkeypatch.setattr(Section, "save", save)
    return seen


def _ids(section):
    return {t: section._columns.getID(row) for t, row in section._column_rows.items()}


def _inStep(section):
    """The store holds the section's traces, values and order of names."""
    section._assertColumnsMatchObjectModel("the import")
    assert section._columns.contourNamesInInsertionOrder() == [
        name for name, contour in section.contours.items() if len(contour)
    ]


def _state(section):
    """What an import that fails must leave alone."""
    return (
        section.contours, list(section.contours.items()),
        [(name, c.getTraces()) for name, c in section.contours.items()],
        section._columns, section._columns.generation,
        section._column_rows, dict(section._column_rows),
    )


def test_both_stores_are_in_step_before_the_save(section, other, at_save):
    ours, theirs = _ids(section), _ids(other)
    generations = section._columns.generation, other._columns.generation

    section.importTraces(other)

    assert len(at_save) == 1, "the import saves its own section, once"
    _inStep(other)
    assert section._columns.generation > generations[0]
    assert other._columns.generation > generations[1]
    # their traces were brought to this section's magnification
    assert other.contours["new"][0].points[0] == (50.0, 0.0)
    assert list(section.contours) == ["b", "a", "c", "new"]
    assert [len(c) for c in section.contours.values()] == [3, 1, 1, 1]
    assert section.contours["a"][0].tags == {"theirs"}

    # a trace the section had keeps its id, and one it takes gets a new one
    after = at_save[0]
    assert {t: after[t] for t in ours} == ours
    taken = set(after) - set(ours)
    assert taken == {section.contours["new"][0], section.contours["b"][2]}
    assert not {after[t] for t in taken} & {*ours.values(), *theirs.values()}
    # the section the traces came from keeps the ids of its own
    assert _ids(other) == theirs


class _TheirsChanged:
    """Histories in which only the other series changed its traces."""

    complete_match, last_shared_index = False, 0

    def getModifiedSinceDiverge(self, name, snum):
        return False, True

    def getRemovedSinceDiverge(self, name, snum):
        return False, True


def test_a_contour_taken_whole_is_not_shared_with_the_other_section(section, other, at_save):
    section.importTraces(other, histories=_TheirsChanged())

    assert list(section.contours) == ["b", "a", "new"], "they removed c"
    assert section.contours["b"].getTraces() == other.contours["b"].getTraces()
    trace = section.contours["b"][0]
    section.removeTrace(trace, log_event=False)
    assert other.contours["b"].getTraces() == [trace]
    _inStep(section)
    _inStep(other)


def test_a_merge_that_stops_keeps_the_contours_and_the_store(section, other, at_save, monkeypatch):
    # the names come in set order: stop after the last, whichever it is
    names, merged = {*section.contours, *other.contours}, set()
    merge = Contour.importTraces

    def stopsAfterTheLast(self, *args, **kwargs):
        conflicts = merge(self, *args, **kwargs)
        merged.add(self.name)
        if merged == names:
            raise RuntimeError("stopped")
        return conflicts

    monkeypatch.setattr(Contour, "importTraces", stopsAfterTheLast)
    before = _state(section), _state(other)

    with pytest.raises(RuntimeError, match="stopped"):
        section.importTraces(other)

    assert merged == names and not at_save
    assert (_state(section), _state(other)) == before


@pytest.mark.parametrize("which", ["section", "other"])
def test_a_store_that_cannot_be_built_leaves_the_section_as_it_was(
    section, other, at_save, monkeypatch, which
):
    fails = {"section": section, "other": other}[which]
    build = Section._rebuildColumnarStore

    def rebuild(self):
        if self is fails:
            raise RuntimeError("no store")
        build(self)

    monkeypatch.setattr(Section, "_rebuildColumnarStore", rebuild)
    before = _state(section)

    with pytest.raises(RuntimeError, match="no store"):
        section.importTraces(other)

    assert not at_save
    assert _state(section) == before
