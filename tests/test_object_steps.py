"""Where an object jumps between sections (calc/object_steps.py)."""

import numpy as np
import pytest

from PyReconstruct.modules.calc.object_steps import CHANGE, GAP, ObjectPath, Step, outlineShift


def blob(x=0.0, y=0.0, r=0.5):
    angle = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    return np.column_stack([x + r * np.cos(angle), y + 0.7 * r * np.sin(angle)]), True


def bends(count=100):
    """The course of an object that winds: 1.5 um to each side in x, and a
    slow drift in y."""
    i = np.arange(count)
    return np.column_stack([1.5 * np.sin(i / 12), 0.02 * i])


def pathOf(points, places=None):
    return ObjectPath(list(range(len(points))) if places is None else places, np.diff(points, axis=0))


def shift(a, b):
    """The shift alone, not whether it can be another."""
    return outlineShift(a, b)[0]


def followed(outlines):
    """The path of an object with these outlines on each section."""
    moves = [outlineShift(a, b) for a, b in zip(outlines, outlines[1:])]
    return ObjectPath(
        list(range(len(outlines))), [move for move, _ in moves],
        unsure=[i for i, (_, sure) in enumerate(moves) if not sure],
    )


def broken(points, jumps):
    """The points, with everything from each section on moved by its jump."""
    points = points.copy()
    for section, jump in jumps.items():
        points[section:] += jump
    return points


@pytest.mark.parametrize("by", [(0.4, -0.25), (0.013, 0.0), (6.0, 3.0)])
def test_the_shift_between_two_outlines(by):
    found, sure = outlineShift([blob()], [blob(*by)])
    assert found == pytest.approx(by, abs=0.005) and sure


def test_a_spine_that_starts_hardly_moves_the_object():
    """Its middle is off by 0.3 um, the shaft by nothing."""
    spine = np.array([(0.4, -0.05), (1.1, -0.05), (1.1, 0.05), (0.4, 0.05)]), True
    assert np.hypot(*shift([blob()], [blob(), spine])) < 0.02


def test_a_line_and_a_single_shape_of_no_size():
    line = np.array([(0, 0), (1, 0.5), (2, 0)], float)
    assert shift([(line, False)], [(line + (0.3, 0.1), False)]) == pytest.approx((0.3, 0.1), abs=0.02)
    dot = np.zeros((3, 2))
    assert shift([(dot, True)], [(dot + 1, True)]) == pytest.approx((1, 1))


def test_bends_are_not_steps():
    path = pathOf(bends())
    assert path.findSteps(0.2) == []
    assert not path.shifts([], (0, 99)).any()


@pytest.mark.parametrize("size, back_after", [(0.3, 10), (0.5, 15), (0.3, 20), (0.8, 30), (1.5, 30), (2, 40)])
def test_a_wave_is_no_step_and_a_jump_on_it_is_one(size, back_after):
    """However fast the object winds, down to 0.3 um on one section."""
    i = np.arange(120)
    wave = np.column_stack([size * np.sin(i * 2 * np.pi / back_after), 0 * i])
    path = pathOf(wave)
    assert path.findSteps(path.leastStep(0.2)) == []
    if back_after < 20:
        return  # so rough from section to section that a jump has to be larger
    path = pathOf(broken(wave, {63: (0.5, 0)}))
    step, = path.findSteps(path.leastStep(0.2))
    assert step.after + 1 == 63 and step.shift == pytest.approx((0.5, 0), abs=0.1)


@pytest.mark.parametrize("away, r", [
    (2, 0.6), (3, 1.2), (1.3, 0.6), (0.6, 0.15), (2, 0.51), (2, 0.5), (2, 0.49), (-2, 0.51),
])
@pytest.mark.parametrize("jump", [0, 0.5])
def test_a_branch_beside_the_shaft_does_not_move_it(away, r, jump):
    """The shaft fits into the branch as well as onto itself."""
    def outlines(n):
        x = jump * (n >= 60)
        return [blob(x)] + [blob(x + away, r=r)] * (45 <= n < 70)

    path = followed([outlines(n) for n in range(120)])
    steps = path.findSteps(0.2)
    assert [(step.after + 1, step.doubt) for step in steps] == ([(60, "")] if jump else [])
    assert np.ptp(path.without(steps), axis=0) == pytest.approx((0, 0), abs=0.03)


def test_a_shaft_that_varies_is_followed_beside_a_branch():
    """Its width changes by up to a fifth where the branch begins or ends."""
    rng = np.random.default_rng(1)
    angle = np.linspace(0, 2 * np.pi, 60, endpoint=False)

    def shape(x, y, r):
        waves = sum(rng.normal() * np.cos(k * angle + rng.uniform(0, 6)) for k in (2, 3, 4))
        r = r * (1 + 0.06 * waves)
        return np.column_stack([x + r * np.cos(angle), y + r * np.sin(angle)]), True

    for _ in range(200):
        r, to = 0.5 * rng.uniform(0.4, 1.6), rng.uniform(0, 2 * np.pi)
        away = rng.uniform(1.05, 3) * (0.5 + r)
        alone = [shape(0, 0, 0.5)]
        both = [shape(0, 0, 0.5 * rng.uniform(0.8, 1.2)), shape(away * np.cos(to), away * np.sin(to), r)]
        for a, b in ((alone, both), (both, alone)):
            assert np.hypot(*shift(a, b)) < 0.15


@pytest.mark.parametrize("wider, r", [(0.8, 0.5), (0.7, 0.7), (1.0, 1.0), (0.42, 0.5), (0.35, 0.5)])
def test_a_shaft_that_widens_or_narrows_at_a_branch_does_not_move(wider, r):
    """The branch fits the old shaft better than the new shaft does."""
    for a, b in ((0, 1), (1, 0)):
        outlines = [[blob()]], [[blob(r=wider), blob(2.5, r=r)]]
        found, sure = outlineShift(outlines[a][0], outlines[b][0])
        assert found == pytest.approx((0, 0), abs=0.05) and not sure


def test_a_thin_branch_where_the_shaft_was_is_not_the_shaft():
    found, sure = outlineShift([blob()], [blob(1.3), blob(-0.1, r=0.27)])
    assert found == pytest.approx((1.3, 0), abs=0.02) and not sure


@pytest.mark.parametrize("narrow, away, points, joined", [
    (0.35, 0.9, 100, False), (0.35, -0.9, 100, False), (0.4, 1.0, 80, False), (0.29, 1.0, 80, False),
    (0.2, 0.8, 80, False), (0.35, 0.9, 100, True), (0.35, -0.9, 100, True), (0.4, 1.0, 80, True),
])
def test_a_shaft_that_narrows_close_to_a_branch_is_in_doubt(narrow, away, points, joined):
    """Its outline lies better on the branch than on the narrow shaft. The two
    can be traced as one outline as well."""
    angle = np.linspace(0, 2 * np.pi, points, endpoint=False)

    def circle(x, r):
        return np.column_stack([x + r * np.cos(angle), r * np.sin(angle)]), True

    both = [circle(0, narrow), circle(away, 0.5)]
    if joined:
        both = [(np.vstack([both[0][0], both[1][0]]), True)]
    path = followed([[circle(0, 0.5)]] * 15 + [both] * 15 + [[circle(0, 0.5)]] * 15)
    steps = path.findSteps(0.2)
    assert [step.doubt for step in steps] == [CHANGE] * len(steps)


def test_an_outline_that_changes_a_little_is_no_reason_for_doubt():
    found, sure = outlineShift([blob()], [blob(0.5, r=0.54)])
    assert found == pytest.approx((0.5, 0), abs=0.03) and sure


def test_a_step_where_the_object_can_go_on_two_ways_is_in_doubt():
    """It jumps where a branch about as wide begins."""
    steps = followed(
        [[blob()]] * 20 + [[blob(0.5), blob(2.5, r=0.51)]] * 20
    ).findSteps(0.2)
    assert [(step.after + 1, step.doubt) for step in steps] == [(20, CHANGE)]
    assert steps[0].shift == pytest.approx((0.5, 0), abs=0.02)


@pytest.mark.parametrize("r", [1.0, 1.5])
def test_an_object_that_swells_or_shrinks_does_not_move(r):
    assert shift([blob()], [blob(r=r)]) == pytest.approx((0, 0), abs=0.02)
    assert shift([blob(r=r)], [blob(0.2)]) == pytest.approx((0.2, 0), abs=0.03)


def test_no_step_is_smaller_than_the_least():
    flat = np.zeros((80, 2))
    steps = pathOf(broken(flat, {40: (0.17, 0), 41: (0.5, 0), 42: (-0.5, 0)})).findSteps(0.2)
    assert [step.after + 1 for step in steps] == [41, 42]
    assert all(step.size >= 0.2 for step in steps)


def test_each_jump_is_found_where_it_is_and_by_how_much():
    jumps = {20: (0.45, 0.0), 21: (-0.45, 0.1), 60: (0.0, -0.3)}
    steps = pathOf(broken(bends(), jumps)).findSteps(0.2)
    assert [step.after + 1 for step in steps] == [20, 21, 60]
    for step, jump in zip(steps, jumps.values()):
        assert step.shift == pytest.approx(jump, abs=0.03)
        assert step.size == pytest.approx(np.hypot(*jump), abs=0.03)


def test_the_runs_move_and_the_bends_in_them_stay():
    real = bends()
    path = pathOf(broken(real, {30: (0.5, 0.2), 70: (-0.3, 0.4)}))
    steps = path.findSteps(0.2)
    moved = path.shifts(steps, (30, 69))
    # one shift for a whole run, none for the run that stays
    for start, end in ((0, 30), (30, 70), (70, 100)):
        assert np.ptp(moved[start:end], axis=0) == pytest.approx((0, 0), abs=1e-9)
    assert not moved[30:70].any()
    after = path.points + moved
    assert after - after[40] == pytest.approx(real - real[40], abs=0.05)


def test_a_step_that_is_not_taken_out_stays():
    path = pathOf(broken(bends(), {30: (0.5, 0.0), 70: (0.0, 0.6)}))
    first, second = path.findSteps(0.2)
    moved = path.shifts([first], (0, 29))
    assert moved[30:] == pytest.approx(np.full((70, 2), (-0.5, 0.0)), abs=0.03)


def test_an_object_off_on_every_section_does_not_wander_away():
    """Taking each step out alone adds up their errors, to over 1 um here."""
    rng = np.random.default_rng(4)
    real = bends(200)
    for _ in range(5):
        path = pathOf(broken(real, {60: (0.7, 0.0), 140: (0.0, -0.8)}) + rng.normal(0, 0.06, real.shape))
        steps = path.findSteps(path.leastStep(0.2))
        after = path.points + path.shifts(steps, (60, 139))
        off = after - after.mean(axis=0) - (real - real.mean(axis=0))
        assert np.quantile(np.hypot(*off.T), 0.95) < 0.35


def test_evening_out_takes_the_jitter_and_leaves_the_bends():
    rng = np.random.default_rng(2)
    real = bends()
    path = pathOf(real + rng.normal(0, 0.03, real.shape))
    assert path.findSteps(path.leastStep(0.2)) == []
    moved = path.shifts([], (0, 99), even=True)
    assert moved.mean(axis=0) == pytest.approx((0, 0), abs=1e-9)
    before, after = (
        np.median(np.hypot(*np.diff(points - (real - real[0]), axis=0).T))
        for points in (path.points, path.points + moved)
    )
    assert after < before / 3
    # 3 um from side to side, as before
    assert np.ptp((path.points + moved)[:, 0]) == pytest.approx(np.ptp(real[:, 0]), abs=0.1)


def test_evening_out_leaves_a_step_that_is_kept():
    rng = np.random.default_rng(5)
    path = pathOf(broken(bends(), {30: (0.5, 0.0), 70: (0.0, 0.6)}) + rng.normal(0, 0.02, (100, 2)))
    kept, taken = path.findSteps(0.2)
    after = path.points + path.shifts([taken], (0, 69), even=True, kept=[kept])
    course = after - bends()
    assert course[30:70].mean(axis=0) - course[:30].mean(axis=0) == pytest.approx((0.5, 0), abs=0.04)
    assert after[30] - after[29] == pytest.approx((0.5, 0), abs=0.15)
    assert np.hypot(*(course[70:].mean(axis=0) - course[30:70].mean(axis=0))) < 0.04


def test_sections_without_the_object_are_not_a_step():
    """It moves 0.12 um a section, so 0.6 um over the five it is not on."""
    points = np.column_stack([0.12 * np.arange(40), np.zeros(40)])
    places = [i for i in range(40) if not 15 <= i < 19]
    assert pathOf(points[places], places).findSteps(0.2) == []
    points[25:, 1] += 0.5
    steps = pathOf(points[places], places).findSteps(0.2)
    assert [(places[step.after + 1], step.doubt) for step in steps] == [(25, "")]


@pytest.mark.parametrize("jump", [0, -0.8])
def test_a_step_across_sections_without_the_object_is_in_doubt(jump):
    """It can have bent there, as this wave does."""
    i = np.arange(120)
    points = np.column_stack([0.3 * np.sin((i - 10) * np.pi / 10) + jump * (i >= 64), 0 * i])
    places = [n for n in i if not 60 <= n < 64]
    steps = pathOf(points[places], places).findSteps(0.2)
    assert [(places[step.after + 1], step.doubt) for step in steps] == [(64, GAP)]


@pytest.mark.parametrize("count", [1, 2, 3])
def test_too_few_sections_have_no_steps(count):
    path = pathOf(np.arange(count * 2.0).reshape(-1, 2))
    assert path.findSteps(0.2) == [] and path.leastStep(0.2) >= 0.2
    assert np.isfinite(path.shifts([], (0, count - 1), even=True)).all()


def test_the_least_step_follows_what_single_sections_are_off_by():
    rng = np.random.default_rng(3)
    assert pathOf(bends()).leastStep(0.2) == 0.2
    assert 0.3 < pathOf(bends() + rng.normal(0, 0.1, (100, 2))).leastStep(0.2) < 1
    assert Step(3, (0.3, 0.4)).size == pytest.approx(0.5)
