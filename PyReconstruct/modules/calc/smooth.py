"""Per-section shifts that smooth an object in 3D along a z-trace.

A z-trace through an object's midpoints zigzags where sections sit at the wrong
offsets, and its smoothed copy says where each section should sit. The smoothed
point minus the raw point is the section's shift. A shift moves a whole section,
so no contour changes shape or area.
"""

import numpy as np


def _sectionMeans(points : list) -> dict:
    """The mean (x, y) of the points on each section.

        Params:
            points (list): (x, y, section number) points
        Returns:
            (dict): section number : (x, y)
    """
    by_section: dict = {}
    for x, y, snum in points:
        by_section.setdefault(snum, []).append((x, y))
    return {snum: np.mean(pts, axis=0) for snum, pts in by_section.items()}


def sectionShifts(raw : list, smoothed : list, section_numbers) -> dict:
    """The smoothed-minus-raw shift of each section.

    Points are matched by section number. A z-trace with several points on a
    section counts as their mean there. A section only one of the z-traces, or
    neither, has a point on takes the shift interpolated between its nearest
    neighbors, and past the ends the shift of the last section both have.

        Params:
            raw (list): (x, y, section number) points in field coordinates
            smoothed (list): the same for the smoothed z-trace
            section_numbers (iterable): the sections to give a shift
        Returns:
            (dict): section number : (dx, dy); empty if the z-traces have no
                section in common
    """
    raw_means, smoothed_means = _sectionMeans(raw), _sectionMeans(smoothed)
    shared = sorted(raw_means.keys() & smoothed_means.keys())
    if not shared:
        return {}
    section_numbers = list(section_numbers)
    known = np.array([smoothed_means[snum] - raw_means[snum] for snum in shared])
    dx, dy = (np.interp(section_numbers, shared, known[:, i]).tolist() for i in (0, 1))
    return dict(zip(section_numbers, zip(dx, dy)))
