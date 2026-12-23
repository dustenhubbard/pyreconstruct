"""nearestClearSpot against the plain rule it follows."""

import random

import pytest
from PySide6.QtCore import QRectF

from PyReconstruct.modules.gui.palette.mouse_palette import boxSpots, nearestClearSpot


def first_nearest_clear(x, y, w, h, obstacles, area, gap):
    """The rule written out: every spot in order of distance, the first clear one."""
    reach = gap - 0.5
    for cx, cy in sorted(boxSpots(x, y, w, h, obstacles, area, gap),
                         key=lambda p: (p[0] - x)**2 + (p[1] - y)**2):
        if all(cx <= r.left() - reach - w or cx >= r.right() + reach
               or cy <= r.top() - reach - h or cy >= r.bottom() + reach for r in obstacles):
            return cx, cy
    return None


@pytest.mark.parametrize("whole", [True, False], ids=["whole pixels", "fractions"])
def test_the_nearest_clear_spot_is_the_first_one_by_distance(whole):
    rng = random.Random(20261222)

    def number(low, high):
        return float(rng.randint(low, high)) if whole else rng.uniform(low, high)

    found = 0
    for _ in range(6000):
        area = QRectF(number(0, 40), number(0, 40), number(60, 400), number(60, 400))
        obstacles = [QRectF(number(0, 300), number(0, 300), number(1, 200), number(1, 200))
                     for _ in range(rng.randint(0, 4))]
        box = number(-20, 420), number(-20, 420), number(1, 220), number(1, 220)
        gap = rng.choice((10, 0))
        spot = nearestClearSpot(*box, obstacles, area, gap)
        assert spot == first_nearest_clear(*box, obstacles, area, gap), (box, obstacles, area, gap)
        found += spot is not None
    # both answers come up often enough to compare
    assert 1000 < found < 5900


def test_of_two_spots_at_the_same_distance_the_first_listed_is_taken():
    area = QRectF(0, 0, 100, 100)
    obstacles = [QRectF(40, 40, 20, 20)]
    # centered on the obstacle, so left, right, above and below are equally
    # near; the box's own column is listed first, and above comes before below
    assert nearestClearSpot(45, 45, 10, 10, obstacles, area, 0) == (45, 30)


def test_a_box_with_no_clear_spot_gets_none():
    area = QRectF(0, 0, 100, 100)
    assert nearestClearSpot(10, 10, 50, 50, [QRectF(20, 20, 60, 60)], area, 0) is None
