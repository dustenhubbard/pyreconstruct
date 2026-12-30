"""Where an object jumps sideways from one section to the next, and the shifts
that take the jumps out.

An object runs through the stack along a path of its own, with bends that are
real. A section that sits in the wrong place adds a jump, and every section
after it carries the jump too. So the path is read as a smooth path plus steps:
a step that stands out from the sections around it is taken for a jump, and the
sections between two steps are a run that lines up already. Shifting whole runs
takes out the jumps and leaves the bends inside each run as they are.

All steps are fitted together. Taken out one at a time, the small errors of
each would add up, and the object would wander off.
"""

from dataclasses import dataclass

import cv2
import numpy as np

# how stiff the smooth path is when steps are looked for: it follows bends of
# about 15 sections and longer
STIFF = 30.0
# and when single sections are evened out: bends of 11 sections keep half their
# size, longer ones nearly all of it
STIFF_EVEN = 10.0
# a step is at least this many times what a single section is off by
OVER_NOISE = 4.0
# across this many pixels an object is compared with itself on the next section
PIXELS = 192


@dataclass
class Step:
    """A jump of the object."""
    after: int       # index of the last traced section before it
    shift: tuple     # (x, y): how far everything after it is out of place

    @property
    def size(self) -> float:
        return float(np.hypot(*self.shift))


def outlineShift(a : list, b : list) -> np.ndarray:
    """How far an object moves between two sections: the shift that lays its
    outlines on one over those on the other best. Unlike the distance between
    their centers, a spine that starts or ends moves it little.

        Params:
            a (list): (points, closed) outlines on the first section, in microns
            b (list): the same object on the second
        Returns:
            (np.ndarray): x and y, from a to b
    """
    boxes = [
        (points.min(axis=0), points.max(axis=0))
        for points in (np.vstack([p for p, _ in outlines]) for outlines in (a, b))
    ]
    middles = [(low + high) / 2 for low, high in boxes]
    # twice the object's own span, as the comparison wraps around at the edge
    pixel = max(float(np.max(high - low)) for low, high in boxes) * 2 / PIXELS
    if not np.isfinite(pixel) or pixel <= 0:
        return middles[1] - middles[0]
    seen = []
    for outlines, middle in zip((a, b), middles):
        picture = np.zeros((PIXELS, PIXELS), np.float32)
        for points, closed in outlines:
            # sixteenths of a pixel, as cv2 takes them
            at = np.round(((points - middle) / pixel + PIXELS / 2) * 16).astype(np.int32)
            if closed and len(at) > 2:
                cv2.fillPoly(picture, [at], 1.0, shift=4)
            else:
                cv2.polylines(picture, [at], closed, 1.0, shift=4)
        seen.append(np.fft.rfft2(cv2.GaussianBlur(picture, (0, 0), 2.0)))
    match = np.fft.irfft2(np.conj(seen[0]) * seen[1], (PIXELS, PIXELS))
    row, column = np.unravel_index(match.argmax(), match.shape)
    found = []
    for line, i in ((match[row], column), (match[:, column], row)):
        before, top, after = line[i - 1], line[i], line[(i + 1) % PIXELS]
        bend = before - 2 * top + after
        part = (before - after) / (2 * bend) if bend else 0.0
        found.append((i + PIXELS // 2) % PIXELS - PIXELS // 2 + part)
    return middles[1] - middles[0] + np.array(found) * pixel


class ObjectPath:
    """An object's path through the sections it is traced on."""

    def __init__(self, places : list, moves : list):
        """
            Params:
                places (list): the traced sections' places in the stack, rising.
                    Untraced sections between them leave gaps in it.
                moves (list): the object's shift from each to the next
        """
        self.places = np.asarray(places, int) - places[0]
        self.points = np.vstack([np.zeros((1, 2)), np.cumsum(np.reshape(moves, (-1, 2)), axis=0)])
        self.count = len(self.places)

    def _smoother(self, stiff : float) -> np.ndarray:
        """The matrix that takes points to the smooth path at those points."""
        span = self.places[-1] + 1
        bends = np.zeros((max(span - 2, 0), span))
        i = np.arange(len(bends))
        bends[i, i], bends[i, i + 1], bends[i, i + 2] = 1, -2, 1
        system = stiff * bends.T @ bends
        system[self.places, self.places] += 1
        traced = np.zeros((span, self.count))
        traced[self.places, np.arange(self.count)] = 1
        return np.linalg.solve(system, traced)[self.places]

    def findSteps(self, least : float) -> list:
        """The steps of at least this many microns, in stack order."""
        if self.count < 4:
            # too few sections to tell a step from the object's own course
            return []
        rough = np.eye(self.count) - self._smoother(STIFF)
        # a column for each place a step can be: 1 from the next section on
        steps = np.tril(np.ones((self.count, self.count)))[:, 1:]
        seen = rough @ steps
        shared = steps.T @ seen
        wanted = seen.T @ self.points
        weight = shared.diagonal().copy()
        possible = weight > 1e-6
        weight[~possible] = 1

        def fit(on):
            block = shared[np.ix_(on, on)]
            # a hair of give, for steps so close that they can stand in for
            # each other
            return np.linalg.solve(block + 1e-9 * np.eye(len(on)), wanted[on])

        on, shifts = [], np.zeros((0, 2))
        while True:
            pull = wanted - shared[:, on] @ shifts
            gain = (pull ** 2).sum(axis=1) / weight
            gain[~possible | (np.hypot(*(pull / weight[:, None]).T) < least)] = 0
            best = int(gain.argmax())
            if not gain[best]:
                break
            possible[best] = False  # tried once, whether it holds or not
            on.append(best)
            shifts = fit(on)
            # beside the new one, an earlier step can turn out to be none
            while len(on) and (sizes := np.hypot(*shifts.T)).min() < least * 0.8:
                on.pop(int(sizes.argmin()))
                shifts = fit(on) if on else np.zeros((0, 2))
        return [Step(i, (float(x), float(y))) for i, (x, y) in sorted(zip(on, shifts))]

    def without(self, steps : list) -> np.ndarray:
        """The points with these steps taken out, the first point kept."""
        points = self.points.copy()
        for step in steps:
            points[step.after + 1:] -= step.shift
        return points

    def unevenness(self, steps : list) -> float:
        """How far a single section is typically off, beside these steps."""
        points = self.without(steps)
        return float(np.median(np.hypot(*(points - self._smoother(STIFF) @ points).T)))

    def leastStep(self, least : float) -> float:
        """The least step to look for: this one, or a larger one when single
        sections are off by so much that they would pass for steps."""
        return max(least, OVER_NOISE * self.unevenness([]))

    def shifts(self, steps : list, stay : tuple, even=False) -> np.ndarray:
        """How far to move each traced section to take the steps out.

            Params:
                steps (list): the steps to take out
                stay (tuple): first and last index of the run that stays
                even (bool): also bring each section onto the smooth path. The
                    run that stays then keeps its place on the whole.
            Returns:
                (np.ndarray): x and y for each traced section
        """
        points = self.without(steps)
        if even:
            points = self._smoother(STIFF_EVEN) @ points
        moved = points - self.points
        run = slice(stay[0], stay[1] + 1)
        moved -= moved[run].mean(axis=0)
        if not even:
            moved[run] = 0  # and not a rounding error
        return moved
