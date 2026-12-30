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
# and when single sections are evened out: a bend that comes back every 11
# sections keeps half its size, every 20 sections nine tenths
STIFF_EVEN = 10.0
# and when the sizes of the steps found are measured: a tight bend next to a
# step counts less toward it
STIFF_SIZE = 3.0
# a step is at least this many times what a single section is off by
OVER_NOISE = 4.0
# and at least this part of the least step has to show between the two sections
# alone, against the course of the few on both sides: a bend shows far less
SUDDEN = 0.5
# where this part of all outlines overlaps, no other place is as good
SNUG = 0.8
# or else the object can lie where it overlaps this part as much as at best
AS_GOOD = 0.4
# between two places for it the overlap falls by this part
DIP = 0.03
# how far from it, in pixels, its match is compared, and how much of the match
# has to be gone there
EDGE = 3
FLAT = 0.002
# across this many pixels an object is compared with itself on the next section
PIXELS = 192


# the object is not traced on the sections between, where it can have bent
GAP = "after a gap"
# more than one outline can be the one the object goes on with
BRANCH = "at a branch"


@dataclass
class Step:
    """A jump of the object."""
    after: int       # index of the last traced section before it
    shift: tuple     # (x, y): how far everything after it is out of place
    doubt: str = ""  # why it may be none: GAP, BRANCH or nothing

    @property
    def size(self) -> float:
        return float(np.hypot(*self.shift))


def outlineShift(a : list, b : list) -> tuple:
    """How far an object moves between two sections: the shift that lays its
    outlines on one over those on the other best. Unlike the distance between
    their centers, a spine that starts or ends moves it little.

        Params:
            a (list): (points, closed) outlines on the first section, in microns
            b (list): the same object on the second
        Returns:
            (tuple): x and y from a to b, and False if they can also lie on
                one another in another way
    """
    boxes = [
        (points.min(axis=0), points.max(axis=0))
        for points in (np.vstack([p for p, _ in outlines]) for outlines in (a, b))
    ]
    middles = [(low + high) / 2 for low, high in boxes]
    # twice the object's own span, as the comparison wraps around at the edge
    pixel = max(float(np.max(high - low)) for low, high in boxes) * 2 / PIXELS
    if not np.isfinite(pixel) or pixel <= 0:
        return middles[1] - middles[0], True
    seen, area = [], 0.0
    for outlines, middle in zip((a, b), middles):
        picture = np.zeros((PIXELS, PIXELS), np.float32)
        for points, closed in outlines:
            # sixteenths of a pixel, as cv2 takes them
            at = np.round(((points - middle) / pixel + PIXELS / 2) * 16).astype(np.int32)
            if closed and len(at) > 2:
                cv2.fillPoly(picture, [at], 1.0, shift=4)
            else:
                cv2.polylines(picture, [at], closed, 1.0, shift=4)
        picture = cv2.GaussianBlur(picture, (0, 0), 2.0)
        area = max(area, float((picture ** 2).sum()))
        seen.append(np.fft.rfft2(picture))
    match = np.fft.irfft2(np.conj(seen[0]) * seen[1], (PIXELS, PIXELS))
    between = middles[1] - middles[0]
    peaks = np.argwhere(
        (match == cv2.dilate(match, np.ones((3, 3), np.uint8))) & (match >= AS_GOOD * match.max())
    )
    heights = match[tuple(peaks.T)]
    # where a branch starts or ends, the object can overlap as well with the
    # branch lying on its shaft. Most sections are close to their place, so of
    # the places for it, the one that moves it least is taken.
    moves = np.hypot(*(between + pixel * _offCenter(peaks[:, ::-1])).T)
    snug = heights.max() >= SNUG * area
    first = heights.argmax() if snug else moves.argmin()
    # one place can have many peaks: no dip lies between them
    ways = np.linspace(0, 1, 25)[:, None, None] * _offCenter(peaks - peaks[first])
    ways = np.round(peaks[first] + ways).astype(int) % PIXELS
    lowest = match[ways[..., 0], ways[..., 1]].min(axis=0)
    here = lowest >= (1 - DIP) * np.minimum(heights, heights[first])
    sure = bool(snug or here.all())
    peaks, height = peaks[here], heights[here].max()
    # the object on itself fits edge to edge, and the match falls off at once
    # on all sides
    around = sum(np.roll(match, by, axis) for by in (-EDGE, EDGE) for axis in (0, 1)) / 4
    falls = (match - around)[tuple(peaks.T)]
    if falls.max() < FLAT * height:
        # it lies anywhere inside the other, which grew or shrank: in the middle
        return between + pixel * _offCenter(peaks[:, ::-1]).mean(axis=0), sure
    row, column = peaks[falls.argmax()]
    found = []
    for line, i in ((match[row], column), (match[:, column], row)):
        before, top, after = line[i - 1], line[i], line[(i + 1) % PIXELS]
        bend = before - 2 * top + after
        part = (before - after) / (2 * bend) if bend else 0.0
        found.append(_offCenter(i) + part)
    return between + np.array(found) * pixel, sure


def _offCenter(at):
    """Pixels of the match as a shift: past the half they count backward."""
    return (at + PIXELS // 2) % PIXELS - PIXELS // 2


class ObjectPath:
    """An object's path through the sections it is traced on."""

    def __init__(self, places : list, moves : list, unsure=()):
        """
            Params:
                places (list): the traced sections' places in the stack, rising.
                    Untraced sections between them leave gaps in it.
                moves (list): the object's shift from each to the next
                unsure (iterable): the indices of the moves that can also
                    have been others
        """
        self.places = np.asarray(places, int) - places[0]
        self.points = np.vstack([np.zeros((1, 2)), np.cumsum(np.reshape(moves, (-1, 2)), axis=0)])
        self.count = len(self.places)
        self.doubts = {i: BRANCH for i in unsure}
        self.doubts.update((int(i), GAP) for i in np.nonzero(np.diff(self.places) > 1)[0])
        self._smoothers : dict = {}

    def _smoother(self, stiff : float) -> np.ndarray:
        """The matrix that takes points to the smooth path at those points."""
        if stiff not in self._smoothers:
            self._smoothers[stiff] = self._makeSmoother(stiff)
        return self._smoothers[stiff]

    def _makeSmoother(self, stiff : float) -> np.ndarray:
        span = self.places[-1] + 1
        bends = np.zeros((max(span - 2, 0), span))
        i = np.arange(len(bends))
        bends[i, i], bends[i, i + 1], bends[i, i + 2] = 1, -2, 1
        system = stiff * bends.T @ bends
        system[self.places, self.places] += 1
        traced = np.zeros((span, self.count))
        traced[self.places, np.arange(self.count)] = 1
        return np.linalg.solve(system, traced)[self.places]

    def _suddenness(self) -> np.ndarray:
        """How far each move is from what the moves around it make likely:
        the middle one of the three before it and the three after it."""
        gaps = np.diff(self.places)[:, None]
        course = np.diff(self.points, axis=0) / gaps
        likely = [
            np.median(np.delete(course[max(0, i - 3):i + 4], min(i, 3), axis=0), axis=0)
            for i in range(len(course))
        ]
        return (course - likely) * gaps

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
        possible &= np.hypot(*self._suddenness().T) >= SUDDEN * least

        on: list[int] = []
        shifts = np.zeros((0, 2))
        while True:
            pull = wanted - shared[:, on] @ shifts
            gain = (pull ** 2).sum(axis=1) / weight
            gain[~possible | (np.hypot(*(pull / weight[:, None]).T) < least)] = 0
            best = int(gain.argmax())
            if not gain[best]:
                break
            possible[best] = False  # tried once, whether it holds or not
            # beside the new one, an earlier step can turn out to be none
            on, shifts = self._fit(steps, seen, on + [best], least)
        seen = steps - self._smoother(STIFF_SIZE) @ steps
        on, shifts = self._fit(steps, seen, on, least)
        return [
            Step(i, (float(x), float(y)), self.doubts.get(i, "")) for i, (x, y) in sorted(zip(on, shifts))
        ]

    def _fit(self, steps : np.ndarray, seen : np.ndarray, on : list, least : float) -> tuple:
        """Measure steps together, and drop those that are less than the least
        beside the others, the smallest first.

            Params:
                steps (np.ndarray): a column for each place a step can be
                seen (np.ndarray): what is left of each beside a smooth path
                on (list): the columns to measure
                least (float): the least step, in microns
            Returns:
                (tuple): the columns that stay, and their x and y
        """
        while on:
            # a hair of give, for steps so close that they can stand in for
            # each other
            shifts = np.linalg.solve(
                steps[:, on].T @ seen[:, on] + 1e-9 * np.eye(len(on)), seen[:, on].T @ self.points,
            )
            sizes = np.hypot(*shifts.T)
            if sizes.min() >= least:
                return on, shifts
            on = [column for i, column in enumerate(on) if i != sizes.argmin()]
        return [], np.zeros((0, 2))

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

    def shifts(self, steps : list, stay : tuple, even=False, kept=()) -> np.ndarray:
        """How far to move each traced section to take the steps out.

            Params:
                steps (list): the steps to take out
                stay (tuple): first and last index of the run that stays
                even (bool): also bring each section onto the smooth path. The
                    run that stays then keeps its place on the whole.
                kept (iterable): the steps that are the object's own. Evening
                    out leaves them the size they are.
            Returns:
                (np.ndarray): x and y for each traced section
        """
        points = self.without(steps)
        if even:
            bare = self.without([*steps, *kept])
            points += self._smoother(STIFF_EVEN) @ bare - bare
        moved = points - self.points
        run = slice(stay[0], stay[1] + 1)
        moved -= moved[run].mean(axis=0)
        if not even:
            moved[run] = 0  # and not a rounding error
        return moved
