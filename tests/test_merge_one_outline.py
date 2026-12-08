"""A merge that replaces its traces unseen gives one outline on the union.

The duplicates list's "One merged outline" (#1272) deletes the traces it
merges with no one looking at the result, so calc.grid.mergeOneOutline accepts
a merge only as exactly one outline within MERGE_UNION_TOLERANCE of the
traces' true union, and otherwise says why it refused. What is pinned here:

  * overlapping traces give one outline on their union
  * the distance is in grid cells, so a small trace and a large one are held
    to the same bound
  * traces that do not touch, a hole the merge would fill, and an outline cut
    short are each refused with their own reason
"""
import pytest

from PyReconstruct.modules.calc import grid

MAG = 0.002  # field units per image pixel, about the lab's series


def _square(x0, y0, side):
    return [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side),
            (x0, y0 + side)]


@pytest.mark.parametrize("side", [0.05, 1.0, 20.0])
def test_overlapping_traces_give_one_outline_on_their_union(side):
    traces = [_square(0, 0, side), _square(side * 0.1, 0, side)]

    outline, reason = grid.mergeOneOutline(traces, MAG)

    assert reason is None
    distance = grid.mergeUnionDistance(traces, outline, MAG)
    assert distance <= grid.MERGE_UNION_TOLERANCE
    union_area = side * side * 1.1
    xs = [x for x, _ in outline]
    ys = [y for _, y in outline]
    assert (max(xs) - min(xs)) * (max(ys) - min(ys)) == pytest.approx(
        union_area, rel=0.05
    )


def test_traces_that_do_not_touch_are_refused():
    traces = [_square(0, 0, 1.0), _square(5, 5, 1.0)]
    assert grid.mergeOneOutline(traces, MAG) == (None, grid.MERGE_SEVERAL)


def test_a_hole_between_the_traces_is_refused():
    left = [(0, 0), (6, 0), (6, 2), (2, 2), (2, 8), (6, 8), (6, 10), (0, 10)]
    right = [(4, 0), (10, 0), (10, 10), (4, 10), (4, 8), (8, 8), (8, 2),
             (4, 2)]
    assert grid.mergeOneOutline([left, right], 0.05) == (
        None, grid.MERGE_DIFFERS,
    )


def test_an_outline_cut_short_is_measured_off_the_union():
    traces = [_square(0, 0, 1.0)]
    full = _square(0, 0, 1.0)
    short = _square(0, 0, 0.9)

    assert grid.mergeUnionDistance(traces, full, MAG) == pytest.approx(0)
    # 0.19 of the area lost, over an outline of 4 and a cell of MAG / 4
    assert grid.mergeUnionDistance(traces, short, MAG) == pytest.approx(
        (1 - 0.81) / (4 * MAG / grid.MERGE_SUPERSAMPLE)
    )


def test_a_loss_the_grid_refuses_is_passed_on(monkeypatch):
    def loses(field_traces, mag):
        raise grid.MergeLosesArea(mag, mag)

    monkeypatch.setattr(grid, "mergeTracesInField", loses)
    assert grid.mergeOneOutline([_square(0, 0, 1.0)], MAG) == (
        None, grid.MERGE_LOSES_AREA,
    )


def test_a_merge_that_leaves_no_outline_is_refused(monkeypatch):
    monkeypatch.setattr(grid, "mergeTracesInField", lambda traces, mag: [])
    assert grid.mergeOneOutline([_square(0, 0, 1.0)], MAG) == (
        None, grid.MERGE_NO_OUTLINE,
    )
