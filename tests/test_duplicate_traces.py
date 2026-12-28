"""One scan for duplicate traces, and combining what it finds.

`Series ▸ Clean up ▸ Duplicates...` replaces two items: one deleted same-name
duplicates with no list to check first, the other listed cross-name pairs. Now
`Series.findDuplicateTraces` finds overlapping traces whether the names match
or not and reports one group per structure, however many times it was traced.
`Series.combineDuplicateTraces` then combines the groups the user chose a name
for: one trace under that name survives, carrying the tags of the others, and
the rest are deleted. Or every trace of the group takes that name, and none is
deleted.

What is pinned here:

  * one group per structure: same name, two names, and three tracings are each
    one group, never a pair per overlap
  * a group chains, and its ratio is the lowest of the pairs that joined it,
    which two of its traces can fall below
  * different shapes, neighbors, and open against closed are never grouped
  * the threshold is honored, and the fast path agrees with comparing every
    pair through `Trace.overlaps`, across names and within one
  * the scan changes nothing, and leaves locked objects out unless asked
  * combining keeps one trace under the chosen name with every tag of the
    group, deletes the rest, is one undo step, and reaches the disk
  * a group with no name chosen, or a name not its own, is never combined
  * a group that would delete a trace of a locked object is left whole
  * a group whose traces changed since the scan is left whole, never half done
  * the field layer saves first, refreshes every name, and says why a row was
    not combined, suggesting a locked name to keep only when keeping it works
  * a typed name (#1272): one trace under it keeps the most detailed trace of
    the row, renamed; "All traces, renamed" deletes nothing; each is one undo
    step across sections; the name is normalized and joins an object of that
    name; a locked source or target refuses the row; and the series reports
    where each trace left its contour, so the list can shift its rows
  * one merged outline (#1272): the traces become one outline within the
    measured tolerance of their union, with every tag and the donor's
    attributes, in one undo step across sections; keeping the originals
    leaves them byte-equal and needs a name new to the row; an open trace,
    mixed sign, or an outline off the union refuses the row and leaves it
    untouched; and a combine that changes nothing leaves the series
    unmodified (#1280)

Runs against the real shapes1.jser fixture with synthetic traces layered on, the
same way tests/test_data_cleanup.py does.
"""
import os
import shutil

import numpy as np
import pytest

FIXTURE = os.path.join(
    os.path.dirname(__file__), "..", "dev", "assets",
    "checker", "files", "shapes1.jser",
)

SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


def _load_series(tmp_path):
    if not os.path.exists(FIXTURE):
        pytest.skip("fixture shapes1.jser not found")
    fp = str(tmp_path / "shapes1.jser")
    shutil.copyfile(FIXTURE, fp)

    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication(["test"])
    from PyReconstruct.modules.datatypes.series import Series
    from PyReconstruct.modules.datatypes.series_data import SeriesData
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    series = Series.openJser(fp)
    sd = SeriesData(series)
    sd.refresh()
    series.data = sd
    series.setProgressReporter(NullProgressReporter)
    return series


def _template_trace(section):
    for cname in section.contours:
        for trace in section.contours[cname]:
            if trace.closed and len(trace.points) >= 3:
                return trace
    pytest.skip("no closed trace in fixture section")


def _make(section, name, points, closed=True, tags=None):
    t = _template_trace(section).copy()
    t.name = name
    t.points = list(points)
    t.closed = closed
    t.tags = set(tags or ())
    section.addTrace(t, log_event=False)
    return t


def _snums_with_closed(series):
    found = []
    for snum in sorted(series.sections):
        section = series.loadSection(snum)
        if any(
            trace.closed and len(trace.points) >= 3
            for cname in section.contours
            for trace in section.contours[cname]
        ):
            found.append(snum)
    if not found:
        pytest.skip("no closed trace anywhere in fixture")
    return found


def _snum_with_closed(series):
    return _snums_with_closed(series)[0]


def _seed(series, traces, snum=None):
    """Add (name, points, tags) traces to one section; return its number."""
    snum = _snum_with_closed(series) if snum is None else snum
    section = series.loadSection(snum)
    for name, points, tags in traces:
        _make(section, name, points, tags=tags)
    section.save()
    return snum


def _count(series, snum, name):
    return len(series.loadSection(snum).contours.get(name, []))


def _tags(series, snum, name):
    """The tags of each trace of an object, in contour order."""
    return [
        sorted(t.tags) for t in series.loadSection(snum).contours.get(name, [])
    ]


def _shape(group):
    """A group as the sorted names of its members, one per trace."""
    return tuple(sorted(m["name"] for m in group["members"]))


def _shapes(groups):
    return {_shape(g) for g in groups}


def _only(groups, *names):
    """The one group whose members are exactly these names."""
    wanted = tuple(sorted(names))
    matches = [g for g in groups if _shape(g) == wanted]
    assert len(matches) == 1, f"no single group {wanted}: {_shapes(groups)}"
    return matches[0]


def _shifted(points, dx, dy=0.0):
    return [(x + dx, y + dy) for x, y in points]


def _states(series):
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates
    return SeriesStates(series)


# ---------------------------------------------------------------------------
# the scan: one group per structure
# ---------------------------------------------------------------------------

def test_same_name_duplicates_are_one_group(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("DUPE", SQUARE, ()), ("DUPE", SQUARE, ())])

    groups = series.findDuplicateTraces(0.95)

    group = _only(groups, "DUPE", "DUPE")
    assert group["section"] == snum
    assert group["names"] == ["DUPE"]
    assert group["count"] == 2


def test_duplicates_under_two_names_are_one_group(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("TRACER_A", SQUARE, ()), ("TRACER_B", SQUARE, ())])

    group = _only(series.findDuplicateTraces(0.95), "TRACER_A", "TRACER_B")

    assert group["names"] == ["TRACER_A", "TRACER_B"]
    assert group["section"] == snum
    assert group["ratio"] == 1.0  # same points


def test_a_structure_traced_three_times_is_one_group(tmp_path):
    """Three tracings make three overlapping pairs and still one row."""
    series = _load_series(tmp_path)
    _seed(series, [
        ("A", SQUARE, ()),
        ("B", SQUARE, ()),
        ("C", _shifted(SQUARE, 0.2), ()),
    ])

    groups = series.findDuplicateTraces(0.95)

    assert _shapes(groups) == {("A", "B", "C")}
    assert _only(groups, "A", "B", "C")["count"] == 3


def test_a_chained_group_reports_its_lowest_joining_pair(tmp_path):
    """A over B and B over C is one group though A and C fall short, and the
    ratio is the lower of A-B and B-C, not A-C. The Duplicates help text says
    exactly this about the Overlap column; change one, change the other."""
    threshold = 0.95
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ()),
        ("B", _shifted(SQUARE, 0.2), ()),
        ("C", _shifted(SQUARE, 0.4), ()),
    ])
    section = series.loadSection(snum)
    a, b, c = (section.contours[name][0] for name in ("A", "B", "C"))
    ab = a.getOverlapRatio(b, section.mag)
    bc = b.getOverlapRatio(c, section.mag)
    ac = a.getOverlapRatio(c, section.mag)
    assert min(ab, bc) > threshold > ac, "premise: a chain, not a clique"

    group = _only(series.findDuplicateTraces(threshold), "A", "B", "C")

    assert group["ratio"] == pytest.approx(min(ab, bc))
    assert group["ratio"] > ac


def test_both_kinds_of_duplicate_land_in_one_group(tmp_path):
    """`A` twice and `B` once over one structure: one group, three traces."""
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("A", SQUARE, ()), ("B", SQUARE, ())])

    group = _only(series.findDuplicateTraces(0.95), "A", "A", "B")

    assert group["names"] == ["A", "B"]
    assert group["count"] == 3


def test_two_structures_on_one_section_are_two_groups(tmp_path):
    series = _load_series(tmp_path)
    far = _shifted(SQUARE, 200.0, 200.0)
    _seed(series, [
        ("A", SQUARE, ()), ("B", SQUARE, ()),
        ("C", far, ()), ("C", far, ()),
    ])

    assert _shapes(series.findDuplicateTraces(0.95)) == {
        ("A", "B"), ("C", "C"),
    }


def test_each_member_carries_what_combining_needs(tmp_path):
    """A member names its trace by index, signature and saved identity."""
    from PyReconstruct.modules.datatypes.series import Series
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])

    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    section = series.loadSection(snum)
    for member in group["members"]:
        assert member["section"] == snum
        assert member["points"] == 4
        assert member["area"] > 0
        assert member["lookalikes"] == 1
        assert member["lookalike_ordinal"] == 0
        trace = section.contours[member["name"]][member["index"]]
        assert Series._traceMatchesSignature(trace, member["match"])
    assert group["location"] == group["members"][0]["location"]


def test_identical_traces_under_one_name_are_counted(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [
        ("A", SQUARE, ("same",)),
        ("A", SQUARE, ("same",)),
        ("A", SQUARE, ("tagged differently",)),
    ])

    group = _only(series.findDuplicateTraces(0.95), "A", "A", "A")

    members = sorted(group["members"], key=lambda m: m["index"])
    assert [m["lookalikes"] for m in members] == [2, 2, 1]
    assert [m["lookalike_ordinal"] for m in members] == [0, 1, 0]


def test_nearly_identical_shapes_are_found(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("B", _shifted(SQUARE, 1.0), ())])

    groups = series.findDuplicateTraces(0.5)

    assert _shapes(groups) == {("A", "B")}
    assert 0.5 < groups[0]["ratio"] < 1.0


def test_different_shapes_are_not_grouped(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [
        ("SMALL", SQUARE, ()),
        ("FAR", _shifted(SQUARE, 500.0, 500.0), ()),
        # overlapping, under the same name and under another, but far bigger
        ("BIG", [(0, 0), (40, 0), (40, 40), (0, 40)], ()),
        ("SMALL", [(0, 0), (30, 0), (30, 30), (0, 30)], ()),
    ])

    # the fixture's own traces are not duplicates of these
    names = {"SMALL", "FAR", "BIG"}
    assert not [
        g for g in series.findDuplicateTraces(0.95) if set(g["names"]) & names
    ]


def test_partially_overlapping_neighbors_are_not_grouped(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [
        ("LEFT", SQUARE, ()), ("RIGHT", _shifted(SQUARE, 9.5), ()),
        ("LEFT", _shifted(SQUARE, 9.5), ()),
    ])

    assert ("LEFT", "RIGHT") in _shapes(series.findDuplicateTraces(0.95))
    assert ("LEFT", "LEFT") not in _shapes(series.findDuplicateTraces(0.95))


def test_threshold_is_honored(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("A", _shifted(SQUARE, 1.0), ())])

    section = series.loadSection(snum)
    a, b = section.contours["A"][0], section.contours["A"][1]
    ratio = a.getOverlapRatio(b)
    assert 0 < ratio < 1, "premise: the pair overlaps partially"

    assert ("A", "A") not in _shapes(
        series.findDuplicateTraces(min(ratio * 1.01, 0.999))
    )
    assert ("A", "A") in _shapes(series.findDuplicateTraces(ratio * 0.99))


def test_open_and_closed_traces_never_group(tmp_path):
    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    _make(section, "SHAPE", SQUARE, closed=True)
    _make(section, "SHAPE", list(SQUARE), closed=False)
    section.save()

    assert ("SHAPE", "SHAPE") not in _shapes(series.findDuplicateTraces(0.95))


def test_distinct_collinear_traces_are_not_grouped_and_do_not_raise(tmp_path):
    """Two different traces on one line have no area and are not duplicates."""
    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    _make(section, "DUST", [(0, 0), (0, 10)], closed=False)
    _make(section, "DUST", [(0, 2), (0, 8)], closed=False)
    _make(section, "SPECK", [(4, 0), (4, 4), (4, 8)])
    _make(section, "SPECK", [(4, 1), (4, 3), (4, 9)])
    section.save()

    shapes = _shapes(series.findDuplicateTraces(0.95))
    assert ("DUST", "DUST") not in shapes
    assert ("SPECK", "SPECK") not in shapes


def test_identical_collinear_traces_are_grouped(tmp_path):
    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    line = [(0, 0), (0, 5), (0, 10)]
    _make(section, "LINE_A", line, closed=False)
    _make(section, "LINE_B", list(line), closed=False)
    _make(section, "LINE_C", [(0, 20), (0, 24), (0, 30)], closed=False)
    section.save()

    assert ("LINE_A", "LINE_B") in _shapes(series.findDuplicateTraces(0.95))
    assert not any(
        "LINE_C" in g["names"] for g in series.findDuplicateTraces(0.95)
    )


def test_matching_within_tolerance_with_disjoint_boxes_is_found(tmp_path):
    """Boxes that miss each other by less than the point tolerance still group."""
    from PyReconstruct.modules.datatypes.trace import Trace
    gap = Trace.POINTS_MATCH_TOLERANCE * 0.6

    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    line = [(17.7051743, 18.4915389), (17.707118, 18.4895568)]
    _make(section, "NEAR", line, closed=False)
    _make(section, "NEAR", _shifted(line, gap * 0.2, gap), closed=False)
    section.save()

    section = series.loadSection(snum)
    a, b = section.contours["NEAR"][0], section.contours["NEAR"][1]
    assert a.pointsMatch(b) is True, "premise: inside the point tolerance"
    assert a.getBounds()[3] < b.getBounds()[1], "premise: disjoint in y"

    assert ("NEAR", "NEAR") in _shapes(series.findDuplicateTraces(0.95))


def test_an_open_pair_under_one_name_is_found(tmp_path):
    """Near-straight open profiles 0.3% apart in length, under one name."""
    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    t = np.linspace(0, 1, 30)
    a = list(zip((0.25 * t).tolist(), (0.05 + 0.001 * np.sin(3 * t)).tolist()))
    u = np.linspace(0, 1, 23)
    b = list(zip((0.2508 * u).tolist(),
                 (0.0502 + 0.001 * np.sin(3 * u)).tolist()))
    _make(section, "CFA", a, closed=False)
    _make(section, "CFA", b, closed=False)
    section.save()

    assert ("CFA", "CFA") in _shapes(series.findDuplicateTraces(0.95))


# ---------------------------------------------------------------------------
# the scan changes nothing, and the lock
# ---------------------------------------------------------------------------

def test_the_scan_never_modifies_the_series(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("A", SQUARE, ()),
                          ("B", SQUARE, ())])

    before = {
        c: len(t) for c, t in series.loadSection(snum).contours.items()
    }
    series.findDuplicateTraces(0.01)
    after = {
        c: len(t) for c, t in series.loadSection(snum).contours.items()
    }
    assert after == before


def test_locked_objects_are_left_out_unless_asked(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ()), ("B", SQUARE, ())])
    series.setAttr("B", "locked", True)

    assert not [
        g for g in series.findDuplicateTraces(0.95) if "B" in g["names"]
    ]
    assert ("A", "B", "B") in _shapes(
        series.findDuplicateTraces(0.95, include_locked=True)
    )


# ---------------------------------------------------------------------------
# the fast path finds exactly what brute force finds
# ---------------------------------------------------------------------------

def _brute_force(section, series, threshold):
    """Groups from every unordered pair, straight into Trace.overlaps."""
    flat = []
    for cname in section.contours:
        if series.getAttr(cname, "locked"):
            continue
        for index, trace in enumerate(section.contours[cname]):
            if trace.points:
                flat.append(((cname, index), trace))
    parent = {key: key for key, _ in flat}

    def find(key):
        while parent[key] != key:
            key = parent[key]
        return key

    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            (akey, atrace), (bkey, btrace) = flat[i], flat[j]
            if atrace.overlaps(btrace, threshold=threshold, mag=section.mag):
                parent[find(bkey)] = find(akey)
    groups = {}
    for key, _ in flat:
        groups.setdefault(find(key), []).append(key)
    return {
        tuple(sorted(groups[root])) for root in groups if len(groups[root]) > 1
    }


@pytest.mark.parametrize("threshold", [0.99, 0.95, 0.8, 0.5, 0.2])
def test_fast_path_agrees_with_brute_force(tmp_path, threshold):
    """The sweep and the ratio ceiling skip only pairs that would not have hit.

    A crowd of shapes at graded separations, half of them sharing a name, is
    grouped both ways at five thresholds, member for member.
    """
    series = _load_series(tmp_path)
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    for i, dx in enumerate([0.0, 0.005, 0.2, 1.0, 2.5, 5.0, 8.0, 11.0, 30.0]):
        _make(section, f"ROW_{i % 2}", _shifted(SQUARE, dx))
    for i, side in enumerate([9.0, 10.0, 10.5, 20.0]):
        _make(section, f"SIZE_{i}",
              [(0, 0), (side, 0), (side, side), (0, side)])
    for i, dy in enumerate([0.0, 0.3, 40.0]):
        _make(section, "COL", _shifted(SQUARE, 0.0, dy))
    _make(section, "LINE_A", [(0, 0), (0, 5), (0, 10)], closed=False)
    _make(section, "LINE_B", [(0, 0), (0, 5), (0, 10)], closed=False)
    section.save()

    section = series.loadSection(snum)
    expected = _brute_force(section, series, threshold)
    got = {
        tuple(sorted((m["name"], m["index"]) for m in g["members"]))
        for g in series.findDuplicateTraces(threshold)
        if g["section"] == snum
    }
    assert got == expected


# ---------------------------------------------------------------------------
# combining
# ---------------------------------------------------------------------------

def test_combining_keeps_the_chosen_name_with_every_tag(tmp_path):
    """The done-when line: one trace is left, with the tags of the others."""
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("a",)),
        ("B", SQUARE, ("b",)),
        ("C", SQUARE, ("c", "shared")),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B", "C")

    applied = series.combineDuplicateTraces(
        [(group, "B")], series_states=_states(series)
    )

    assert applied == [(group, "B")]
    assert _count(series, snum, "A") == 0
    assert _count(series, snum, "C") == 0
    assert _tags(series, snum, "B") == [["a", "b", "c", "shared"]]


def test_combining_a_same_name_group_leaves_one_trace(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("DUPE", SQUARE, ("one",)),
        ("DUPE", SQUARE, ("two",)),
        ("DUPE", _shifted(SQUARE, 0.2), ()),
    ])
    group = _only(series.findDuplicateTraces(0.95), "DUPE", "DUPE", "DUPE")

    series.combineDuplicateTraces([(group, "DUPE")])

    assert _tags(series, snum, "DUPE") == [["one", "two"]]


def test_the_most_detailed_trace_of_the_chosen_name_is_kept(tmp_path):
    """Two traces of `A` in one group: the one with more points survives."""
    detailed = [(0, 0), (5, 0), (10, 0), (10, 5), (10, 10), (0, 10)]
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("rough",)),
        ("A", detailed, ("careful",)),
        ("B", SQUARE, ("b",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "A", "B")

    series.combineDuplicateTraces([(group, "A")])

    left = series.loadSection(snum).contours["A"]
    assert len(left) == 1
    assert len(left[0].points) == len(detailed)
    assert sorted(left[0].tags) == ["b", "careful", "rough"]


def test_combining_is_one_undo_step(tmp_path):
    """Two groups on two sections combine, and one undo puts both back."""
    series = _load_series(tmp_path)
    snums = _snums_with_closed(series)
    if len(snums) < 2:
        pytest.skip("fixture has one section with closed traces")
    first = _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))],
                  snums[0])
    second = _seed(series, [("C", SQUARE, ("c1",)), ("C", SQUARE, ("c2",))],
                   snums[1])
    groups = series.findDuplicateTraces(0.95)
    ab = _only(groups, "A", "B")
    cc = _only(groups, "C", "C")

    states = _states(series)
    applied = series.combineDuplicateTraces(
        [(ab, "A"), (cc, "C")], series_states=states
    )
    assert len(applied) == 2
    assert len(states.undos) == 1
    assert _tags(series, first, "A") == [["a", "b"]]
    assert _count(series, first, "B") == 0
    assert _tags(series, second, "C") == [["c1", "c2"]]

    states.undoState()

    assert _tags(series, first, "A") == [["a"]]
    assert _tags(series, first, "B") == [["b"]]
    assert _tags(series, second, "C") == [["c1"], ["c2"]]


def test_the_object_list_sees_the_combined_tags(tmp_path):
    """The series data behind the Object List's tags column is refreshed for
    the kept object, whose trace changed only in its tags."""
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    series.combineDuplicateTraces([(group, "A")])

    assert series.data.getTags("A") == {"a", "b"}


def test_undo_and_redo_after_an_earlier_edit_on_the_section(tmp_path):
    """With an earlier edit on the section, undo restores only the contours
    the combine changed, so the kept contour has to be among them."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    states = _states(series)
    far = _shifted(SQUARE, 300.0, 300.0)
    for _snum, section in series.enumerateSections(
        series_states=states, section_numbers=[snum]
    ):
        _make(section, "EARLIER", far)
        section.save()

    series.combineDuplicateTraces([(group, "A")], series_states=states)
    assert _tags(series, snum, "A") == [["a", "b"]]

    states.undoState()
    assert _tags(series, snum, "A") == [["a"]]
    assert _tags(series, snum, "B") == [["b"]]
    assert _count(series, snum, "EARLIER") == 1

    states.undoState(redo=True)
    assert _tags(series, snum, "A") == [["a", "b"]]
    assert _count(series, snum, "B") == 0


def test_combined_tags_reach_the_disk(tmp_path):
    """Read back after a fresh open, so the tags are the saved bytes."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("A", SQUARE, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "A")

    series.combineDuplicateTraces([(group, "A")])

    from PyReconstruct.modules.datatypes.section import Section
    fresh = Section(snum, series)
    assert [sorted(t.tags) for t in fresh.contours["A"]] == [["a", "b"]]


def test_a_group_with_no_name_chosen_is_never_combined(tmp_path):
    """No name, an empty one, or one that is only spaces (which normalizes to
    empty). A name new to the row was refused here too until a typed name
    could be combined under (#1272)."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    for mode in series.COMBINE_MODES:
        assert series.combineDuplicateTraces([(group, None)], mode) == []
        assert series.combineDuplicateTraces([(group, "")], mode) == []
        assert series.combineDuplicateTraces([(group, "  \t ")], mode) == []

    assert _count(series, snum, "A") == 1
    assert _count(series, snum, "B") == 1


def test_only_the_chosen_groups_of_a_batch_are_combined(tmp_path):
    series = _load_series(tmp_path)
    far = _shifted(SQUARE, 200.0, 200.0)
    snum = _seed(series, [
        ("A", SQUARE, ()), ("B", SQUARE, ()),
        ("C", far, ()), ("D", far, ()),
    ])
    groups = series.findDuplicateTraces(0.95)
    ab, cd = _only(groups, "A", "B"), _only(groups, "C", "D")

    applied = series.combineDuplicateTraces([(ab, None), (cd, "D")])

    assert applied == [(cd, "D")]
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)
    assert (_count(series, snum, "C"), _count(series, snum, "D")) == (0, 1)


def test_a_locked_object_never_loses_a_trace(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )

    assert series.combineDuplicateTraces([(group, "A")]) == []
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)


def test_a_locked_object_can_be_the_one_kept(tmp_path):
    """Keeping a locked trace deletes only unlocked ones, so it goes ahead."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )

    assert series.combineDuplicateTraces([(group, "B")]) == [(group, "B")]
    assert _count(series, snum, "A") == 0
    assert _tags(series, snum, "B") == [["a", "b"]]


def test_each_deleted_trace_is_logged(tmp_path):
    """Logged as a deletion, so an import knows the trace was removed on
    purpose, and as a combine naming the trace kept. `A` keeps a trace
    elsewhere so its rows are not folded into "Delete object"."""
    from PyReconstruct.modules.datatypes.log import REMOVAL_EVENTS
    far = _shifted(SQUARE, 300.0, 300.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", far, ()), ("A", SQUARE, ()), ("B", SQUARE, ()),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    before = len(series.log_set.all_logs)

    series.combineDuplicateTraces([(group, "B")])

    new = series.log_set.all_logs[before:]
    events = {(log.obj_name, log.event) for log in new}
    assert ("A", "Delete trace(s)") in events
    assert "Delete trace(s)" in REMOVAL_EVENTS
    assert ("A", "Combine duplicate traces (kept 'B')") in events
    assert not any(
        log.obj_name == "B" and log.event == "Delete trace(s)" for log in new
    )
    assert all(
        log.section_ranges == [(snum, snum)]
        for log in new if log.obj_name == "A"
    )


def test_nothing_is_logged_when_nothing_was_combined(tmp_path):
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    before = len(series.log_set.all_logs)

    series.combineDuplicateTraces([(group, None)])

    assert len(series.log_set.all_logs) == before


# ---------------------------------------------------------------------------
# an open pair, all the way through combining
#
# The scan compares an open pair curve-to-curve, which needs the section's
# magnification, and getOverlapRatio raises rather than guess one. Combining
# works from the members the scan recorded and never measures anything, which
# is tested here rather than read: a comparison without a mag would raise
# in the middle of a combine.
# ---------------------------------------------------------------------------

OPEN_LINE = [(0.0, 0.0), (2.0, 0.1), (4.0, 0.0), (6.0, 0.1), (8.0, 0.0)]

## the same path at twice the density: every added point sits on a segment of
## OPEN_LINE, so the curves coincide while the point sequences differ
OPEN_LINE_DENSE = [(0.0, 0.0), (1.0, 0.05), (2.0, 0.1), (3.0, 0.05),
                   (4.0, 0.0), (5.0, 0.05), (6.0, 0.1), (7.0, 0.05),
                   (8.0, 0.0)]


def _one_open_group(series):
    """One open path traced twice under two names, at two point densities, so
    the pair is measured rather than matched point for point."""
    from PyReconstruct.modules.datatypes.trace import Trace
    snum = _snum_with_closed(series)
    section = series.loadSection(snum)
    _make(section, "OPEN_A", OPEN_LINE, closed=False)
    _make(section, "OPEN_B", OPEN_LINE_DENSE, closed=False)
    section.save()

    a, b = section.contours["OPEN_A"][0], section.contours["OPEN_B"][0]
    assert not a.pointsMatch(b), "premise: the pair must be MEASURED"
    assert Trace.ratioIsOverlap(a.getOverlapRatio(b, section.mag), 0.95)

    return snum, _only(series.findDuplicateTraces(0.95), "OPEN_A", "OPEN_B")


def test_an_open_group_is_found_and_combined(tmp_path):
    series = _load_series(tmp_path)
    snum, group = _one_open_group(series)

    assert series.combineDuplicateTraces(
        [(group, "OPEN_B")], series_states=_states(series)
    ) == [(group, "OPEN_B")]
    assert _count(series, snum, "OPEN_A") == 0
    assert _count(series, snum, "OPEN_B") == 1


def test_combining_never_measures_an_overlap(tmp_path, monkeypatch):
    from PyReconstruct.modules.datatypes.trace import Trace
    series = _load_series(tmp_path)
    snum, group = _one_open_group(series)

    def boom(*args, **kwargs):
        raise AssertionError("combining must not measure an overlap")

    monkeypatch.setattr(Trace, "getOverlapRatio", boom)

    assert series.combineDuplicateTraces([(group, "OPEN_A")]) == [
        (group, "OPEN_A")
    ]
    assert _count(series, snum, "OPEN_B") == 0


# ---------------------------------------------------------------------------
# the two Trace answers the scan relies on
# ---------------------------------------------------------------------------

def test_overlaps_still_answers_with_a_plain_bool():
    """getOverlapRatio returns a numpy float; overlaps() must not leak that."""
    from PyReconstruct.modules.datatypes.trace import Trace
    a = Trace("a", (0, 0, 0))
    a.points = list(SQUARE)
    a.closed = True
    b = Trace("b", (0, 0, 0))
    b.points = _shifted(SQUARE, 1.0)
    b.closed = True

    assert a.overlaps(b, threshold=0.5) is True
    assert a.overlaps(b, threshold=0.99) is False
    assert Trace.ratioIsOverlap(a.getOverlapRatio(b), 0.5) is True


def test_points_match_is_the_tolerance_overlaps_always_used():
    """pointsMatch keeps overlaps()' 1e-2 per-axis tolerance and length check."""
    from PyReconstruct.modules.datatypes.trace import Trace
    a = Trace("a", (0, 0, 0))
    a.points = list(SQUARE)
    b = Trace("b", (0, 0, 0))
    b.points = _shifted(SQUARE, 0.009)
    c = Trace("c", (0, 0, 0))
    c.points = _shifted(SQUARE, 0.011)
    d = Trace("d", (0, 0, 0))
    d.points = list(SQUARE) + [(0, 5)]

    assert a.pointsMatch(b) is True     # inside the tolerance
    assert a.pointsMatch(c) is False    # outside it
    assert a.pointsMatch(d) is False    # different point count
    assert a.pointsMatch(a) is True


# ---------------------------------------------------------------------------
# an edit after the scan: a group is combined whole or not at all
# ---------------------------------------------------------------------------

def _remove_first(series, snum, name):
    """An outside edit: delete the first trace of an object after the scan."""
    section = series.loadSection(snum)
    section.removeTrace(section.contours[name][0], log_event=False)
    section.save()


def test_a_member_deleted_after_the_scan_leaves_the_group_whole(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("a",)), ("B", SQUARE, ("b",)), ("C", SQUARE, ("c",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B", "C")
    _remove_first(series, snum, "C")

    ambiguous = []
    assert series.combineDuplicateTraces(
        [(group, "A")], ambiguous=ambiguous
    ) == []
    assert ambiguous == []
    assert _tags(series, snum, "A") == [["a"]]
    assert _tags(series, snum, "B") == [["b"]]


def test_identical_traces_that_changed_count_leave_the_group_whole(tmp_path):
    """Three identical `B` traces, one deleted after the scan: which two are
    left cannot be told apart, so nothing is combined and the traces are
    reported."""
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("a",)),
        ("B", SQUARE, ("same",)),
        ("B", SQUARE, ("same",)),
        ("B", SQUARE, ("same",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B", "B", "B")
    _remove_first(series, snum, "B")

    ambiguous = []
    assert series.combineDuplicateTraces(
        [(group, "A")], ambiguous=ambiguous
    ) == []
    assert ambiguous and all(m["name"] == "B" for m in ambiguous)
    assert _tags(series, snum, "A") == [["a"]]
    assert _tags(series, snum, "B") == [["same"], ["same"]]


def test_a_member_that_moved_but_is_unique_is_still_found(tmp_path):
    """An unrelated trace of `B` before the member is deleted, so the index
    shifts; the member is the only one with its saved data, so it is found."""
    far = _shifted(SQUARE, 300.0, 300.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("B", far, ("elsewhere",)),
        ("A", SQUARE, ("a",)),
        ("B", SQUARE, ("b",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    _remove_first(series, snum, "B")

    assert series.combineDuplicateTraces([(group, "A")]) == [(group, "A")]
    assert _count(series, snum, "B") == 0
    assert _tags(series, snum, "A") == [["a", "b"]]


def test_the_second_of_two_identical_kept_traces_is_the_one_kept(tmp_path):
    """Identical traces keep their own tags apart: the trace kept is the one
    the group names, by its place among its lookalikes."""
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("first",)),
        ("A", SQUARE, ("second",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "A")

    series.combineDuplicateTraces([(group, "A")])

    assert _tags(series, snum, "A") == [["first", "second"]]


# ---------------------------------------------------------------------------
# the field layer: FieldWidgetObject.combineDuplicateTraces
# ---------------------------------------------------------------------------

class _StubField:
    def __init__(self, series):
        from types import SimpleNamespace
        self.series = series
        self.series_states = _states(series)
        # no section loaded, so the combine has no copy to reload
        self.section = self.b_section = None
        self.updated = []
        self.reloaded = 0
        self.saved = 0
        self.modified = []
        self.table_manager = SimpleNamespace(
            updateObjects=lambda names: self.updated.append(set(names))
        )
        self.mainwindow = SimpleNamespace(
            saveAllData=self._save,
            seriesModified=lambda *a: self.modified.append(a),
        )

    def _save(self):
        self.saved += 1

    def reload(self):
        self.reloaded += 1


def _field(monkeypatch):
    from PyReconstruct.modules.gui.main import field_widget_3_object as mod
    notices = []
    monkeypatch.setattr(
        mod, "notify", lambda message, *a, **k: notices.append(message)
    )
    return mod, notices


def test_the_field_layer_combines_and_refreshes(tmp_path, monkeypatch):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    mod, notices = _field(monkeypatch)
    field = _StubField(series)

    applied = mod.FieldWidgetObject.combineDuplicateTraces(
        field, [(group, "A")]
    )

    assert applied == [(group, "A")]
    assert field.saved == 1
    assert field.updated == [{"A", "B"}]
    assert field.reloaded == 1
    assert field.modified
    assert notices == []
    assert len(field.series_states.undos) == 1
    assert _tags(series, snum, "A") == [["a", "b"]]


def test_the_field_layer_names_a_locked_object_it_refused(tmp_path,
                                                         monkeypatch):
    series = _load_series(tmp_path)
    far = _shifted(SQUARE, 200.0, 200.0)
    snum = _seed(series, [
        ("A", SQUARE, ()), ("B", SQUARE, ()),
        ("C", far, ()), ("D", far, ()),
    ])
    series.setAttr("B", "locked", True)
    groups = series.findDuplicateTraces(0.95, include_locked=True)
    ab, cd = _only(groups, "A", "B"), _only(groups, "C", "D")
    mod, notices = _field(monkeypatch)

    applied = mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(ab, "A"), (cd, "C")]
    )

    assert applied == [(cd, "C")]
    assert notices == [
        "PyReconstruct did not combine 1 row because it would delete traces "
        "of a locked object:\n\n  B\n\nUnlock it, or keep its name, and "
        "combine again."
    ]
    assert _count(series, snum, "B") == 1


def test_a_row_of_one_locked_name_is_told_only_to_unlock(tmp_path,
                                                         monkeypatch):
    """Both traces are the locked object's, so keeping its name, already
    picked, still deletes one of them. Only unlocking lets the row combine."""
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ()), ("A", _shifted(SQUARE, 0.2), ()),
    ])
    series.setAttr("A", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "A"
    )
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(group, "A")]
    ) == []
    assert notices == [
        "PyReconstruct did not combine 1 row because it would delete traces "
        "of a locked object:\n\n  A\n\nUnlock it and combine again."
    ]
    assert _count(series, snum, "A") == 2


def test_keeping_a_name_is_offered_only_when_every_refused_row_can_use_it(
        tmp_path, monkeypatch):
    """`A` alone is locked in its row, so keeping `A` would save that row. The
    other row holds two locked traces, `B` and `C`, and keeping either name
    deletes the other, so the notice says to unlock."""
    series = _load_series(tmp_path)
    far = _shifted(SQUARE, 200.0, 200.0)
    snum = _seed(series, [
        ("A", SQUARE, ()), ("X", SQUARE, ()),
        ("B", far, ()), ("C", far, ()), ("Y", far, ()),
    ])
    for name in ("A", "B", "C"):
        series.setAttr(name, "locked", True)
    groups = series.findDuplicateTraces(0.95, include_locked=True)
    ax, bcy = _only(groups, "A", "X"), _only(groups, "B", "C", "Y")
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(ax, "X"), (bcy, "B")]
    ) == []
    assert notices == [
        "PyReconstruct did not combine 2 rows because they would delete "
        "traces of locked objects:\n\n  A\n  C\n\nUnlock them and combine "
        "again."
    ]
    assert [_count(series, snum, n) for n in "ABCXY"] == [1, 1, 1, 1, 1]


def test_the_field_layer_says_a_row_changed_since_the_scan(tmp_path,
                                                          monkeypatch):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    _remove_first(series, snum, "B")
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(group, "A")]
    ) == []
    assert notices == [
        "PyReconstruct did not combine 1 row. Its traces changed after the "
        "scan. Run the scan again to list them as they are now."
    ]


def test_the_field_layer_reports_identical_traces_it_cannot_tell_apart(
        tmp_path, monkeypatch):
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ()),
        ("B", SQUARE, ("same",)),
        ("B", SQUARE, ("same",)),
        ("B", SQUARE, ("same",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B", "B", "B")
    _remove_first(series, snum, "B")
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(group, "A")]
    ) == []
    assert len(notices) == 1
    assert notices[0].startswith("PyReconstruct did not combine ")
    assert f"  B on section {snum}" in notices[0]


# ---------------------------------------------------------------------------
# a typed name, and "All traces, renamed" (#1272)
#
# The list's Name cell takes a name none of the row's traces has, and its
# "Combine into" picks one of two modes: keep one trace (the combine above),
# or give every trace the name and delete none.
# ---------------------------------------------------------------------------

DETAILED = [(0, 0), (5, 0), (10, 0), (10, 5), (10, 10), (0, 10)]


def _points(series, snum, name):
    """The points of each trace of an object, in contour order."""
    return [
        [tuple(p) for p in t.points]
        for t in series.loadSection(snum).contours.get(name, [])
    ]


def _two_sections(series):
    snums = _snums_with_closed(series)
    if len(snums) < 2:
        pytest.skip("fixture has one section with closed traces")
    return snums[0], snums[1]


def test_one_trace_under_a_typed_name_and_undo_across_sections(tmp_path):
    """A name new to the row: the most detailed trace of the whole row is
    kept, renamed, with every tag; one undo puts both sections back."""
    series = _load_series(tmp_path)
    first, second = _two_sections(series)
    _seed(series, [("A", DETAILED, ("a",)), ("B", SQUARE, ("b",))], first)
    _seed(series, [("C", SQUARE, ("c1",)), ("C", DETAILED, ("c2",))], second)
    groups = series.findDuplicateTraces(0.95)
    ab, cc = _only(groups, "A", "B"), _only(groups, "C", "C")
    before = {
        (snum, name): _points(series, snum, name)
        for snum, name in [(first, "A"), (first, "B"), (second, "C")]
    }

    states = _states(series)
    removed = []
    applied = series.combineDuplicateTraces(
        [(ab, "NEW"), (cc, "NEW")], series.COMBINE_ONE_TRACE,
        series_states=states, removed=removed,
    )

    assert len(applied) == 2
    assert len(states.undos) == 1
    for snum, tags in [(first, ["a", "b"]), (second, ["c1", "c2"])]:
        assert _tags(series, snum, "NEW") == [tags]
        assert _points(series, snum, "NEW") == [list(map(tuple, DETAILED))]
    assert [_count(series, first, n) for n in "AB"] == [0, 0]
    assert _count(series, second, "C") == 0
    assert sorted(removed) == sorted([
        (first, "A", 0), (first, "B", 0), (second, "C", 0), (second, "C", 1),
    ])

    states.undoState()

    for (snum, name), points in before.items():
        assert _points(series, snum, name) == points
    assert _count(series, first, "NEW") == 0
    assert _count(series, second, "NEW") == 0
    assert _tags(series, first, "A") == [["a"]]
    assert _tags(series, second, "C") == [["c1"], ["c2"]]


def test_all_traces_renamed_and_undo_across_sections(tmp_path):
    """Nothing is deleted: every trace takes the name and keeps its own points
    and tags. One undo restores the names and counts on both sections."""
    series = _load_series(tmp_path)
    first, second = _two_sections(series)
    _seed(series, [("A", DETAILED, ("a",)), ("B", SQUARE, ("b",))], first)
    _seed(series, [("C", SQUARE, ("c",)), ("D", SQUARE, ("d",))], second)
    groups = series.findDuplicateTraces(0.95)
    ab, cd = _only(groups, "A", "B"), _only(groups, "C", "D")
    before = {
        (snum, name): _points(series, snum, name)
        for snum, name in [(first, "A"), (first, "B"),
                           (second, "C"), (second, "D")]
    }

    states = _states(series)
    removed = []
    applied = series.combineDuplicateTraces(
        [(ab, "NEW"), (cd, "C")], series.COMBINE_RENAME_ALL,
        series_states=states, removed=removed,
    )

    assert len(applied) == 2
    assert len(states.undos) == 1
    assert _count(series, first, "NEW") == 2
    assert sorted(map(sorted, _tags(series, first, "NEW"))) == [["a"], ["b"]]
    assert sorted(_points(series, first, "NEW")) == sorted(
        before[(first, "A")] + before[(first, "B")]
    )
    assert [_count(series, first, n) for n in "AB"] == [0, 0]
    # one of the row's own names: only the other trace is renamed
    assert _tags(series, second, "C") == [["c"], ["d"]]
    assert _count(series, second, "D") == 0
    assert sorted(removed) == sorted([
        (first, "A", 0), (first, "B", 0), (second, "D", 0),
    ])

    states.undoState()

    for (snum, name), points in before.items():
        assert _points(series, snum, name) == points
    assert _count(series, first, "NEW") == 0
    assert _tags(series, second, "C") == [["c"]]
    assert _tags(series, second, "D") == [["d"]]

    states.undoState(redo=True)
    assert _count(series, first, "NEW") == 2
    assert _count(series, second, "C") == 2


def test_a_typed_name_is_normalized_like_every_object_name(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    applied = series.combineDuplicateTraces(
        [(group, "  d01 ax, 02 ")], series.COMBINE_RENAME_ALL
    )

    assert applied == [(group, "  d01 ax, 02 ")]
    assert _count(series, snum, "d01_ax__02") == 2


def test_a_typed_name_already_in_the_series_takes_the_traces(tmp_path):
    """The row's traces join the object of that name elsewhere on the
    section, and the object list sees them there."""
    far = _shifted(SQUARE, 300.0, 300.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("D", far, ("d",)), ("A", SQUARE, ("a",)), ("B", SQUARE, ("b",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    series.combineDuplicateTraces([(group, "D")], series.COMBINE_RENAME_ALL)

    assert _tags(series, snum, "D") == [["d"], ["a"], ["b"]]
    assert "A" not in series.data["objects"]
    assert "B" not in series.data["objects"]
    assert series.data.getCount("D") == 3


def test_a_renamed_trace_reaches_the_disk_and_the_log(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("B", SQUARE, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    before = len(series.log_set.all_logs)

    series.combineDuplicateTraces([(group, "NEW")], series.COMBINE_RENAME_ALL)

    from PyReconstruct.modules.datatypes.section import Section
    fresh = Section(snum, series)
    assert sorted(sorted(t.tags) for t in fresh.contours["NEW"]) == [
        ["a"], ["b"],
    ]
    assert not fresh.contours.get("A") and not fresh.contours.get("B")
    events = {
        (log.obj_name, log.event) for log in series.log_set.all_logs[before:]
    }
    # logged as a rename is, which the log folds into object events when the
    # name's last trace on the section goes
    for source in ("A", "B"):
        assert any(
            name == "NEW" and event.endswith(f" from {source}")
            for name, event in events
        ), events


def test_the_attribute_donor_is_the_most_points_then_the_lowest_index():
    from PyReconstruct.modules.datatypes.series import Series

    def member(name, index, points):
        return {"name": name, "index": index, "points": points}

    few, many = member("A", 0, 4), member("B", 3, 9)
    assert Series.duplicateKeptMember([few, many], "NEW") is many
    early, late = member("B", 1, 4), member("A", 2, 4)
    assert Series.duplicateKeptMember([late, early], "NEW") is early
    # a name of the row still picks among its own traces only
    assert Series.duplicateKeptMember([few, many], "A") is few


def test_a_renamed_kept_trace_of_a_locked_object_refuses_the_row(tmp_path):
    """One trace under a typed name renames the trace it keeps, so a locked
    donor refuses the row, as a locked trace to delete does."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", DETAILED, ()), ("B", SQUARE, ())])
    series.setAttr("A", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )

    assert series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_ONE_TRACE
    ) == []
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)
    assert _count(series, snum, "NEW") == 0


def test_a_rename_all_that_changes_nothing_keeps_the_redo_history(tmp_path):
    """Every trace already under the name: the row counts as combined, but no
    undo step is recorded, so an edit undone before it can still be redone."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("A", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "A")
    states = _states(series)
    far = _shifted(SQUARE, 300.0, 300.0)
    for _snum, section in series.enumerateSections(
        series_states=states, section_numbers=[snum]
    ):
        _make(section, "EARLIER", far)
        section.save()
    states.undoState()
    assert (len(states.undos), len(states.redos)) == (0, 1)
    before = series.modified

    assert series.combineDuplicateTraces(
        [(group, "A")], series.COMBINE_RENAME_ALL, series_states=states
    ) == [(group, "A")]

    assert (len(states.undos), len(states.redos)) == (0, 1)
    assert _count(series, snum, "A") == 2
    assert series.modified == before
    states.undoState(redo=True)
    assert _count(series, snum, "EARLIER") == 1


def test_a_stale_row_that_would_change_nothing_is_not_counted(tmp_path):
    """The no-change check still re-finds each trace: a row whose trace was
    deleted after the scan is left in the list."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("A", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "A")
    section = series.loadSection(snum)
    section.removeTrace(section.contours["A"][1], log_event=False)
    section.save()

    assert series.combineDuplicateTraces(
        [(group, "A")], series.COMBINE_RENAME_ALL
    ) == []


@pytest.mark.parametrize("mode, name", [
    ("one trace", "NEW"), ("rename all", "NEW"), ("rename all", "A"),
    ("merged", "NEW"), ("merged keep", "NEW"),
])
def test_a_row_on_a_section_deleted_since_the_scan_is_left_alone(tmp_path, mode, name):
    """Every mode, the merged ones and a rename that changes nothing
    included, skips a row whose section is gone and still combines the rest."""
    series = _load_series(tmp_path)
    other = "A" if name == "A" else "B"  # "A": every trace already named
    gone = _seed(series, [("A", SQUARE, ()), (other, SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", other)
    series.deleteSections([gone], log_event=False)
    assert gone not in series.sections

    mode = {
        "one trace": series.COMBINE_ONE_TRACE,
        "rename all": series.COMBINE_RENAME_ALL,
        "merged": series.COMBINE_MERGED,
        "merged keep": series.COMBINE_MERGED_KEEP,
    }[mode]
    assert series.combineDuplicateTraces([(group, name)], mode) == []


def test_a_locked_source_refuses_a_rename_all_row(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )

    assert series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_RENAME_ALL
    ) == []
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)
    # the locked name as the target: only A is renamed, into a locked object
    assert series.combineDuplicateTraces(
        [(group, "B")], series.COMBINE_RENAME_ALL
    ) == []
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)


def test_a_locked_target_elsewhere_refuses_the_row_in_every_mode(tmp_path):
    far = _shifted(SQUARE, 300.0, 300.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("D", far, ()), ("A", SQUARE, ()), ("B", SQUARE, ()),
    ])
    series.setAttr("D", "locked", True)
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    for mode in series.COMBINE_MODES:
        assert series.combineDuplicateTraces([(group, "D")], mode) == []
    assert [_count(series, snum, n) for n in "ABD"] == [1, 1, 1]


def test_rename_all_still_combines_an_open_group(tmp_path):
    """Open traces are refused only by the merged outline."""
    series = _load_series(tmp_path)
    snum, group = _one_open_group(series)

    applied = series.combineDuplicateTraces(
        [(group, "OPEN")], series.COMBINE_RENAME_ALL
    )

    assert applied == [(group, "OPEN")]
    assert _count(series, snum, "OPEN") == 2


def test_a_member_deleted_after_the_scan_leaves_a_rename_all_row_whole(
        tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", SQUARE, ("a",)), ("B", SQUARE, ("b",)), ("C", SQUARE, ("c",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B", "C")
    _remove_first(series, snum, "C")

    assert series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_RENAME_ALL
    ) == []
    assert _count(series, snum, "NEW") == 0
    assert (_count(series, snum, "A"), _count(series, snum, "B")) == (1, 1)


def test_removed_names_each_trace_by_its_place_before_the_combine(tmp_path):
    """`A` holds an unrelated trace before the row's, so the row's `A` was
    `A`[1]; a later row's member `A`[2] then moves up by one, which is what
    the list shifts its rows by."""
    far = _shifted(SQUARE, 300.0, 300.0)
    farther = _shifted(SQUARE, 600.0, 600.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", far, ()), ("A", SQUARE, ()), ("B", SQUARE, ()),
        ("A", farther, ()), ("C", farther, ()),
    ])
    groups = series.findDuplicateTraces(0.95)
    ab, ac = _only(groups, "A", "B"), _only(groups, "A", "C")
    assert [m["index"] for m in ac["members"] if m["name"] == "A"] == [2]

    removed = []
    series.combineDuplicateTraces(
        [(ab, "B")], series.COMBINE_RENAME_ALL, removed=removed
    )

    assert removed == [(snum, "A", 1)]
    # the later row's A, shifted as the list shifts it, is the farther square
    assert _points(series, snum, "A")[1] == [
        tuple(p) for p in farther
    ]


def test_the_field_layer_refreshes_the_typed_name(tmp_path, monkeypatch):
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    mod, notices = _field(monkeypatch)
    field = _StubField(series)
    removed = []

    applied = mod.FieldWidgetObject.combineDuplicateTraces(
        field, [(group, "NEW")], series.COMBINE_RENAME_ALL, removed
    )

    assert applied == [(group, "NEW")]
    assert field.updated == [{"A", "B", "NEW"}]
    assert len(removed) == 2
    assert notices == []


def test_the_field_layer_says_a_rename_would_change_a_locked_object(
        tmp_path, monkeypatch):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", SQUARE, ())])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(group, "NEW")], series.COMBINE_RENAME_ALL
    ) == []
    assert notices == [
        "PyReconstruct did not combine 1 row because it would change a "
        "locked object:\n\n  B\n\nCombining never deletes or renames a trace "
        "of a locked object, and never adds one to it. Unlock it and combine "
        "again."
    ]
    assert _count(series, snum, "B") == 1


# ---------------------------------------------------------------------------
# one merged outline, and keeping the originals (#1272)
# ---------------------------------------------------------------------------

# overlaps SQUARE by 10 / 10.2 of its area, so the two group at 0.95
NUDGED = _shifted(SQUARE, 0.2)


def _traces(series, snum, name):
    return list(series.loadSection(snum).contours.get(name, []))


def _union_distance(series, snum, name, members):
    """How far the one trace under ``name`` sits from the members' union,
    in grid cells (see calc.grid.mergeUnionDistance)."""
    from PyReconstruct.modules.calc.grid import mergeUnionDistance
    section = series.loadSection(snum)
    (merged,) = section.contours[name]
    tform = section.tform
    return mergeUnionDistance(
        [tform.mapPointsArray(points).tolist() for points in members],
        tform.mapPointsArray(merged.points).tolist(),
        section.mag,
    )


def test_one_merged_outline_and_undo_across_sections(tmp_path):
    """Each row becomes one trace under the name, within the tolerance of
    the true union, with every tag of the row and the donor's color; the
    traces it was made from are gone. One undo puts both sections back, and
    redo brings the outlines back."""
    from PyReconstruct.modules.calc.grid import MERGE_UNION_TOLERANCE
    series = _load_series(tmp_path)
    first, second = _two_sections(series)
    _seed(series, [("A", DETAILED, ("a",)), ("B", NUDGED, ("b",))], first)
    _seed(series, [("C", SQUARE, ("c1",)), ("C", NUDGED, ("c2",))], second)
    section = series.loadSection(first)
    section.contours["A"][0].color = (1, 2, 3)  # the donor: most points
    section.save()
    groups = series.findDuplicateTraces(0.95)
    ab, cc = _only(groups, "A", "B"), _only(groups, "C", "C")
    before = {
        (snum, name): _points(series, snum, name)
        for snum, name in [(first, "A"), (first, "B"), (second, "C")]
    }

    states = _states(series)
    removed, refused = [], []
    applied = series.combineDuplicateTraces(
        [(ab, "NEW"), (cc, "C")], series.COMBINE_MERGED,
        series_states=states, removed=removed, refused=refused,
    )

    assert applied == [(ab, "NEW"), (cc, "C")]
    assert refused == []
    assert len(states.undos) == 1
    assert [_count(series, first, n) for n in ("A", "B", "NEW")] == [0, 0, 1]
    assert _count(series, second, "C") == 1
    assert _tags(series, first, "NEW") == [["a", "b"]]
    assert _tags(series, second, "C") == [["c1", "c2"]]
    (merged,) = _traces(series, first, "NEW")
    assert tuple(merged.color) == (1, 2, 3)
    assert merged.closed
    for snum, name, members in [
        (first, "NEW", [DETAILED, NUDGED]), (second, "C", [SQUARE, NUDGED]),
    ]:
        assert _union_distance(series, snum, name, members) <= (
            MERGE_UNION_TOLERANCE
        )
    assert sorted(removed) == sorted([
        (first, "A", 0), (first, "B", 0), (second, "C", 0), (second, "C", 1),
    ])

    states.undoState()

    for (snum, name), points in before.items():
        assert _points(series, snum, name) == points
    assert _count(series, first, "NEW") == 0
    assert _tags(series, first, "A") == [["a"]]
    assert _tags(series, second, "C") == [["c1"], ["c2"]]

    states.undoState(redo=True)
    assert _count(series, first, "NEW") == 1
    assert _count(series, second, "C") == 1


def test_the_merged_outline_reaches_the_disk_and_the_log(tmp_path):
    """Each trace merged is logged as a deletion and as a combine naming the
    outline, and the outline as a new trace. `A` keeps a trace elsewhere so
    its rows are not folded into "Delete object"."""
    far = _shifted(SQUARE, 300.0, 300.0)
    series = _load_series(tmp_path)
    snum = _seed(series, [
        ("A", far, ()), ("A", SQUARE, ("a",)), ("B", NUDGED, ("b",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    before = len(series.log_set.all_logs)

    series.combineDuplicateTraces([(group, "NEW")], series.COMBINE_MERGED)

    from PyReconstruct.modules.datatypes.section import Section
    fresh = Section(snum, series)
    assert [sorted(t.tags) for t in fresh.contours["NEW"]] == [["a", "b"]]
    assert len(fresh.contours["A"]) == 1 and not fresh.contours.get("B")
    events = {
        (log.obj_name, log.event) for log in series.log_set.all_logs[before:]
    }
    assert ("A", "Delete trace(s)") in events
    assert ("A", "Combine duplicate traces (merged into 'NEW')") in events
    # the outline is the object's first trace, which the log folds
    assert ("NEW", "Create object") in events


def test_keeping_the_originals_leaves_them_byte_equal(tmp_path):
    """The outline is added under a name new to the row; every trace it was
    made from keeps its name, points, tags and color. Undo takes the outline
    away and nothing else."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ("a",)), ("B", NUDGED, ("b",))])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    section = series.loadSection(snum)
    before = {
        name: [t.getList() for t in section.contours[name]] for name in "AB"
    }
    states = _states(series)
    removed = []

    applied = series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_MERGED_KEEP,
        series_states=states, removed=removed,
    )

    assert applied == [(group, "NEW")]
    assert removed == []
    section = series.loadSection(snum)
    assert {
        name: [t.getList() for t in section.contours[name]] for name in "AB"
    } == before
    assert _tags(series, snum, "NEW") == [["a", "b"]]

    states.undoState()
    assert _count(series, snum, "NEW") == 0
    section = series.loadSection(snum)
    assert {
        name: [t.getList() for t in section.contours[name]] for name in "AB"
    } == before


def test_keeping_the_originals_needs_a_name_new_to_the_row(tmp_path):
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")

    assert series.duplicateCombinePlan(
        group, "A", series.COMBINE_MERGED_KEEP
    ) is None
    assert series.combineDuplicateTraces(
        [(group, "A")], series.COMBINE_MERGED_KEEP
    ) == []
    assert [_count(series, snum, n) for n in "AB"] == [1, 1]


def _merge_refused(series, snum, group, mode=None):
    """Combine one row as a merged outline; assert it is left as it was and
    return the reason it was refused."""
    mode = mode or series.COMBINE_MERGED
    section = series.loadSection(snum)
    before = {
        name: [t.getList() for t in section.contours.get(name, [])]
        for name in set(group["names"]) | {"NEW"}
    }
    states = _states(series)
    refused = []

    assert series.combineDuplicateTraces(
        [(group, "NEW")], mode, series_states=states, refused=refused,
    ) == []

    section = series.loadSection(snum)
    assert {
        name: [t.getList() for t in section.contours.get(name, [])]
        for name in before
    } == before
    assert len(states.undos) == 0
    assert not series.modified
    assert [choice for choice, _reason in refused] == [(group, "NEW")]
    return refused[0][1]


def test_an_open_trace_refuses_the_merged_outline(tmp_path):
    from PyReconstruct.modules.calc.grid import MERGE_OPEN
    series = _load_series(tmp_path)
    snum, group = _one_open_group(series)
    series.modified = False
    assert _merge_refused(series, snum, group) == MERGE_OPEN


def test_mixed_sign_refuses_the_merged_outline(tmp_path):
    from PyReconstruct.modules.calc.grid import MERGE_MIXED_SIGN
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    section = series.loadSection(snum)
    section.contours["B"][0].negative = True
    section.resyncColumnarStore()
    section.save()
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    series.modified = False
    assert _merge_refused(series, snum, group) == MERGE_MIXED_SIGN


# two C shapes that close into a ring: the union has a hole the merged
# outline fills, so the outline covers far more than the traces do. Away from
# the fixture's own traces, which a scan this loose would join to them.
LEFT_C = _shifted(
    [(0, 0), (6, 0), (6, 2), (2, 2), (2, 8), (6, 8), (6, 10), (0, 10)],
    500.0, 500.0,
)
RIGHT_C = _shifted(
    [(4, 0), (10, 0), (10, 10), (4, 10), (4, 8), (8, 8), (8, 2), (4, 2)],
    500.0, 500.0,
)


def test_an_outline_that_fills_a_hole_refuses_the_row(tmp_path):
    from PyReconstruct.modules.calc.grid import MERGE_DIFFERS
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", LEFT_C, ()), ("B", RIGHT_C, ())])
    group = _only(series.findDuplicateTraces(0.01), "A", "B")
    series.modified = False
    assert _merge_refused(series, snum, group) == MERGE_DIFFERS


def test_an_outline_that_loses_area_beyond_the_tolerance_refuses_the_row(
        tmp_path, monkeypatch):
    """The grid merge returns one outline, but one that falls short of the
    union by more than the tolerance (here, a tenth of the square shaved off
    one side): the row is left untouched rather than losing that area."""
    from PyReconstruct.modules.calc import grid
    real = grid.mergeTracesInField

    def shaved(field_traces, mag):
        (outline,) = real(field_traces, mag)
        xs = [x for x, _ in outline]
        cut = max(xs) - (max(xs) - min(xs)) * 0.1
        return [[(min(x, cut), y) for x, y in outline]]

    monkeypatch.setattr(grid, "mergeTracesInField", shaved)
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    series.modified = False
    assert _merge_refused(series, snum, group) == grid.MERGE_DIFFERS


def test_a_merge_that_would_lose_most_of_a_trace_refuses_the_row(
        tmp_path, monkeypatch):
    from PyReconstruct.modules.calc import grid

    def loses(field_traces, mag):
        raise grid.MergeLosesArea(mag, mag)

    monkeypatch.setattr(grid, "mergeTracesInField", loses)
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "B")
    series.modified = False
    assert _merge_refused(series, snum, group) == grid.MERGE_LOSES_AREA


def test_a_merged_outline_refuses_a_row_with_a_locked_member(tmp_path):
    """The merged outline deletes every trace of the row, so a locked member
    refuses it. Keeping the originals deletes none, so it may go ahead."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )

    assert series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_MERGED
    ) == []
    assert [_count(series, snum, n) for n in ("A", "B", "NEW")] == [1, 1, 0]

    assert series.combineDuplicateTraces(
        [(group, "NEW")], series.COMBINE_MERGED_KEEP
    ) == [(group, "NEW")]
    assert [_count(series, snum, n) for n in ("A", "B", "NEW")] == [1, 1, 1]


def test_the_field_layer_merges_and_names_the_rows_it_refused(
        tmp_path, monkeypatch):
    series = _load_series(tmp_path)
    first, second = _two_sections(series)
    _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())], first)
    _seed(series, [("C", LEFT_C, ()), ("D", RIGHT_C, ())], second)
    ab = _only(series.findDuplicateTraces(0.95), "A", "B")
    cd = _only(series.findDuplicateTraces(0.01), "C", "D")
    mod, notices = _field(monkeypatch)
    field = _StubField(series)

    applied = mod.FieldWidgetObject.combineDuplicateTraces(
        field, [(ab, "NEW"), (cd, "NEW")], series.COMBINE_MERGED
    )

    assert applied == [(ab, "NEW")]
    assert field.updated == [{"A", "B", "NEW"}]
    assert notices == [
        "PyReconstruct did not merge 1 row. Its traces are as they were."
        "\n\n  1 row with a merged outline that would not match the traces' "
        "combined area\n\n“One trace, the most detailed” and “All traces, "
        "renamed” can still combine these rows."
    ]
    assert [_count(series, second, n) for n in "CD"] == [1, 1]


def test_a_combine_that_changes_nothing_leaves_the_series_unmodified(
        tmp_path, monkeypatch):
    """#1280: every trace already has the name, so the row is combined (and
    the list prunes it) but nothing is refreshed or marked modified."""
    series = _load_series(tmp_path)
    _seed(series, [("A", SQUARE, ()), ("A", SQUARE, ())])
    group = _only(series.findDuplicateTraces(0.95), "A", "A")
    mod, notices = _field(monkeypatch)
    field = _StubField(series)
    series.modified = False

    applied = mod.FieldWidgetObject.combineDuplicateTraces(
        field, [(group, "A")], series.COMBINE_RENAME_ALL
    )

    assert applied == [(group, "A")]
    assert field.modified == []
    assert field.updated == []
    assert field.reloaded == 0
    assert not series.modified
    assert notices == []


def test_a_merged_row_with_a_locked_trace_is_told_only_to_unlock(
        tmp_path, monkeypatch):
    """The merged outline deletes every trace of the row whatever its name,
    so keeping the locked object's name would not help."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", SQUARE, ()), ("B", NUDGED, ())])
    series.setAttr("B", "locked", True)
    group = _only(
        series.findDuplicateTraces(0.95, include_locked=True), "A", "B"
    )
    mod, notices = _field(monkeypatch)

    assert mod.FieldWidgetObject.combineDuplicateTraces(
        _StubField(series), [(group, "A")], series.COMBINE_MERGED
    ) == []
    assert notices == [
        "PyReconstruct did not combine 1 row because it would delete traces "
        "of a locked object:\n\n  B\n\nUnlock it and combine again."
    ]
    assert [_count(series, snum, n) for n in "AB"] == [1, 1]


# ---------------------------------------------------------------------------
# the section's columnar store
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode, name", [
    ("COMBINE_ONE_TRACE", "A"),
    ("COMBINE_ONE_TRACE", "NEW"),
    ("COMBINE_RENAME_ALL", "NEW"),
    ("COMBINE_MERGED", "A"),
    ("COMBINE_MERGED", "NEW"),
    ("COMBINE_MERGED_KEEP", "NEW"),
])
def test_a_combine_keeps_the_store_equal_without_a_rebuild(
        tmp_path, monkeypatch, mode, name):
    """Checked as the save starts, before the save rebuilds the store."""
    from PyReconstruct.modules.datatypes.section import Section

    series = _load_series(tmp_path)
    _seed(series, [
        ("A", DETAILED, ("a",)), ("B", SQUARE, ("b",)), ("A", NUDGED, ("c",)),
    ])
    group = _only(series.findDuplicateTraces(0.95), "A", "A", "B")
    saved, rebuilds = [], []
    save, resync = Section.save, Section.resyncColumnarStore

    def checked_save(self, *args, **kwargs):
        self._assertColumnsMatchObjectModel("the combine, before its save")
        assert self._columns.contourNamesInInsertionOrder() == [
            n for n, contour in self.contours.items() if len(contour)
        ]
        saved.append(self.n)
        return save(self, *args, **kwargs)

    def counted_resync(self):
        if self._columns is not None:  # a first build is not a repair
            rebuilds.append(self.n)
        return resync(self)

    monkeypatch.setattr(Section, "save", checked_save)
    monkeypatch.setattr(Section, "resyncColumnarStore", counted_resync)

    assert series.combineDuplicateTraces(
        [(group, name)], getattr(series, mode)
    ) == [(group, name)]

    assert saved == [group["section"]]
    assert rebuilds == []


def test_a_fractional_color_does_not_stop_a_combine(tmp_path):
    """The store holds the color as whole numbers, so the kept trace's row
    differs from the trace before the combine."""
    series = _load_series(tmp_path)
    snum = _seed(series, [("A", DETAILED, ("a",)), ("A", SQUARE, ("b",))])
    section = series.loadSection(snum)
    section.contours["A"][0].color = (1.5, 2, 3)
    section.save()
    group = _only(series.findDuplicateTraces(0.95), "A", "A")

    assert series.combineDuplicateTraces([(group, "A")]) == [(group, "A")]

    (kept,) = series.loadSection(snum).contours["A"]
    assert tuple(kept.color) == (1.5, 2, 3)
    assert kept.tags == {"a", "b"}
