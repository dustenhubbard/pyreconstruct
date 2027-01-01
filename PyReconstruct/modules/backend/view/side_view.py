"""Cuts down through the stack, one row of image per section.

A cut is a plane in the field, along x or along y, through one point. Each
section gives it one row: a thin band of the section's image along the plane,
drawn with an alignment's transform and averaged across the band. Sections that
line up give shapes that run smoothly from row to row; one that is out of place
steps sideways.

Everything here reads. The images are drawn by ImageLayer, the field's own
sampler, so a row holds what the field shows there, but on stand-ins for the
series and section (`_Series`, `_Section`): ImageLayer keeps the window it draws
on the series it is given, which for the open series is the user's view.
"""

import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field, replace

import numpy as np
from PySide6.QtGui import QImage, QImageReader

from PyReconstruct.modules.calc import centroid
from PyReconstruct.modules.constants import fast_loads
from PyReconstruct.modules.datatypes import Section, Transform
from PyReconstruct.modules.datatypes import lazy_sections
from PyReconstruct.modules.datatypes.trace import normalizeObjectName, roundedCoordinates

from .image_layer import ImageLayer

ALONG_X, ALONG_Y = 0, 1

# image values across one row
COLUMNS = 600
# microns averaged across the plane, against pixel noise
BAND = 0.12
# most image samples averaged into one value, along the row and across it
MAX_ALONG, MAX_ACROSS = 4, 32

MAX_READERS = 4
# memory the images being decoded at once may take together
READER_BYTES = 2_000_000_000
# most memory a pixel takes in the formats that ImageLayer draws as they are or
# brings down to 8-bit gray, and in any other: read at up to 32 bits a channel,
# with two 8-bit copies and one at 16 bits on the way to them
BYTES_PER_PIXEL, BYTES_PER_DEEP_PIXEL = 4, 32
SHALLOW = (
    QImage.Format.Format_Grayscale8,
    QImage.Format.Format_Grayscale16,
    QImage.Format.Format_Indexed8,
    QImage.Format.Format_RGB32,
    QImage.Format.Format_ARGB32,
    QImage.Format.Format_ARGB32_Premultiplied,
)

NO_IMAGE = "no image"
OFF_IMAGE = "outside the image"
BAD_BC = "its brightness and contrast could not be read"


@dataclass
class SectionSource:
    """What a cut needs of one section, copied so any thread may read it."""
    n : int
    src_dir : str
    src : str
    mag : float
    thickness : float
    tforms : dict
    bc : tuple


@dataclass(frozen=True)
class Cut:
    """One picture: an alignment, the point the plane goes through, its
    direction and how many microns of it to show."""
    alignment : str
    center : tuple
    axis : int
    width : float


@dataclass
class Row:
    """One section's row of a cut: gray values, which of them hold image, and
    why there are none when there are none."""
    values : np.ndarray = field(default_factory=lambda: np.zeros(COLUMNS, np.uint8))
    inside : np.ndarray = field(default_factory=lambda: np.zeros(COLUMNS, bool))
    problem : str = ""


class _Series:
    """The part of a series that ImageLayer reads, with a window of its own."""

    def __init__(self, src_dir : str):
        self.src_dir = src_dir
        self.window = None


class _Section:
    """The part of a section that ImageLayer reads, in one alignment at a time."""

    src_fp = Section.src_fp
    zarr_key = Section.zarr_key
    zarr_scales = Section.zarr_scales
    zarr_flat = Section.zarr_flat
    zarrPath = Section.zarrPath

    tform = None  # of the row being read (readRows)

    def __init__(self, source : SectionSource):
        self.series = _Series(source.src_dir)
        self.src = source.src
        self.mag = source.mag
        self.bc = source.bc

    def shownBC(self) -> tuple:
        return self.bc


def sectionSources(series, live=(), numbers=None) -> dict:
    """The sources of sections, by number. For the GUI thread.

        Params:
            series (Series): the open series
            live (iterable): the sections the field holds, whose transforms
                may be newer than the series data
            numbers (iterable): the sections, or None for every one
    """
    held = {}
    for section in live:
        held.setdefault(section.n, [section])
    return {n: sectionSource(series, n, held.get(n, ())) for n in sorted(series.sections if numbers is None else numbers)}


def sectionSource(series, n : int, live=()) -> SectionSource:
    """One section's source (see sectionSources)."""
    for section in live:
        if section.n == n:
            return SectionSource(
                n, series.src_dir, section.src, section.mag,
                section.thickness, dict(section.tforms),
                _shownBC(series, section.bc_profiles),
            )
    return rowSource(series, n, series.data["sections"][n])


def rowSource(series, n : int, data : dict) -> SectionSource:
    """A section's source from its row of the series data, or from one like it
    (ReadSections.images)."""
    return SectionSource(
        n, series.src_dir, data["src"], data["mag"], data["thickness"],
        dict(data["tforms"]), _shownBC(series, data["bc_profiles"]),
    )


def imageKey(source : SectionSource) -> tuple:
    """What a section's rows show, but for where: they stay as they are while
    this and placeKey do. Numbers, as a transform can be changed in place."""
    return source.src_dir, source.src, source.mag, source.bc


def placeKey(source : SectionSource, alignments) -> tuple:
    """Where these alignments put a section (see imageKey)."""
    tforms = (source.tforms.get(a) for a in alignments)
    return tuple(None if t is None else tuple(t.getList()) for t in tforms)


def movedSource(source : SectionSource, alignment : str, name : str, shift : tuple) -> SectionSource:
    """The section with one alignment more, copied from another and moved: what
    addMovedAlignment would write, without writing it.

        Params:
            source (SectionSource): the section
            alignment (str): the alignment to copy, which it has
            name (str): what to call the new one
            shift (tuple): x and y, microns
    """
    a, b, c, d, e, f = source.tforms[alignment].getList()
    moved = Transform([a, b, c + shift[0], d, e, f + shift[1]])
    return replace(source, tforms={**source.tforms, name: moved})


def slidRow(row : Row, by : float, width : float) -> Row:
    """A row moved along its cut by some microns, to show until the moved
    section is read. It cannot show what a move across the cut brings in.

        Params:
            row (Row): the row as it was read
            by (float): how far, in microns
            width (float): how much of the cut a row shows, in microns
    """
    columns = round(by / width * COLUMNS)
    slid = Row(problem=row.problem)
    if abs(columns) < COLUMNS:
        to = slice(max(0, columns), COLUMNS + min(0, columns))
        at = slice(max(0, -columns), COLUMNS + min(0, -columns))
        slid.values[to], slid.inside[to] = row.values[at], row.inside[at]
    return slid


def _shownBC(series, profiles : dict):
    """The brightness and contrast a section is drawn with, or None if the
    file holds something else there: that section alone is then a gap."""
    try:
        b, c = profiles[series.shownBCProfile(profiles)]
    except (KeyError, TypeError, ValueError):
        return None
    return b, c


def readRows(source : SectionSource, cuts : list) -> list:
    """One section's row of each cut. Safe on any thread, and never raises: a
    section that gives no image is a gap that names its reason.

        Params:
            source (SectionSource): the section
            cuts (list): the Cuts
        Returns:
            (list): a Row for each cut
    """
    if source.bc is None:
        return [Row(problem=BAD_BC) for _ in cuts]
    stand_in = _Section(source)  # for the image layer
    try:
        layer = ImageLayer(stand_in, stand_in.series)
        found = layer.image_found
    except Exception as e:
        return [Row(problem=f"image not read: {e}") for _ in cuts]
    if not found:
        return [Row(problem=NO_IMAGE) for _ in cuts]
    rows = []
    for cut in cuts:
        tform = source.tforms.get(cut.alignment)
        if tform is None:
            rows.append(Row(problem=f'no transform in "{cut.alignment}"'))
            continue
        try:
            a, b, c, d, e, f = tform.getList()
            x, y = fromCenter((c, f), cut.center)
            stand_in.tform = Transform([a, b, x, d, e, y])
            rows.append(_readRow(layer, stand_in.mag, replace(cut, center=(0.0, 0.0))))
        except Exception as e:
            rows.append(Row(problem=f"image not read: {e}"))
    return rows


def fromCenter(place : tuple, center : tuple) -> tuple:
    """A place measured from a cut's center, to the millionth of a micron. A
    section and a cut that moved together then give the same samples: the last
    digits of their sums would put a sample on the border of two pixels in
    either."""
    return tuple(round(v - at, 6) for v, at in zip(place, center))


def _readRow(layer : ImageLayer, mag : float, cut : Cut) -> Row:
    column = cut.width / COLUMNS
    along = min(MAX_ALONG, max(1, round(column / mag)))
    across = min(MAX_ACROSS, max(1, round(BAND * along / column)))
    x, y = cut.center
    if cut.axis == ALONG_X:
        dim = (COLUMNS * along, across)
        window = [x - cut.width / 2, y - BAND / 2, cut.width, BAND]
    else:
        dim = (across, COLUMNS * along)
        window = [x - BAND / 2, y - cut.width / 2, BAND, cut.width]
    # as a band of rows: brightness and contrast then go on image pixels only
    image = layer.generateImageArray(dim, window, rows=(0, dim[1]))
    inside = _sampledMask(layer.sampled, image.shape)
    if cut.axis == ALONG_Y:
        # the image's top row is its highest y; a cut runs from low to high
        image, inside = image[::-1].T, inside[::-1].T
    image, inside = (np.reshape(a, (across, COLUMNS, along)) for a in (image, inside))
    count = inside.sum(axis=(0, 2))
    total = (image * inside).sum(axis=(0, 2), dtype=np.int64)
    values = np.round(total / np.maximum(count, 1)).astype(np.uint8)
    return Row(values, count > 0, "" if count.any() else OFF_IMAGE)


def _sampledMask(sampled, shape : tuple) -> np.ndarray:
    """ImageLayer.sampled (None, a box, or a mask) as a mask."""
    if isinstance(sampled, np.ndarray):
        return sampled
    mask = np.zeros(shape, bool)
    if sampled is not None:
        y0, y1, x0, x1 = sampled
        mask[y0:y1, x0:x1] = True
    return mask


def imageBytes(source : SectionSource) -> int:
    """The memory a section's image takes while its row is read: an image file
    is decoded whole, a zarr gives only the part that is asked for."""
    if source.src_dir.endswith("zarr"):
        return 0
    reader = QImageReader(os.path.join(source.src_dir, source.src))
    if not reader.canRead():
        return 0
    size = reader.size()
    if not size.isValid():
        return READER_BYTES  # not said before it is decoded: read it alone
    shallow = reader.imageFormat() in SHALLOW
    return size.width() * size.height() * (BYTES_PER_PIXEL if shallow else BYTES_PER_DEEP_PIXEL)


class ImageMemory:
    """Keeps the images being decoded at once within a number of bytes, across
    every reading thread. One image larger than that is read alone."""

    def __init__(self, total : int):
        self.total = total
        self.used = 0
        self._changed = threading.Condition()

    @contextmanager
    def hold(self, size : int):
        """Wait until there is room for size bytes, and keep them until the
        end of the block."""
        size = min(size, self.total)
        with self._changed:
            self._changed.wait_for(lambda: self.used + size <= self.total)
            self.used += size
        try:
            yield
        finally:
            with self._changed:
                self.used -= size
                self._changed.notify_all()


IMAGE_MEMORY = ImageMemory(READER_BYTES)


def objectOutlines(series, n : int, name : str, live=()) -> list:
    """An object's traces on one section, as (points, closed) pairs with the
    points as its file has them or a save writes them, before any transform.

    Reads the section's working file, or the source a stub names, and writes
    neither. For the GUI thread, which is the one that writes those files.

        Params:
            series (Series): the open series
            n (int): the section number
            name (str): the object
            live (iterable): the sections the field holds, read from memory
        Raises:
            OSError, ValueError: the section's file cannot be read
    """
    for section in live:
        if section.n == n:
            return [
                (np.column_stack(roundedCoordinates(trace.points)).astype(float), trace.closed)
                for trace in section.contours.get(name, ())
            ]
    stub = lazy_sections.workingSection(series, n)
    if stub is not None:
        data = stub[1]()
    else:
        with open(os.path.join(series.getwdir(), series.sections[n]), "rb") as f:
            data = fast_loads(f.read())
    Section.updateJSON(data, n)
    return outlinesIn(data, name)


def outlinesIn(data : dict, name : str) -> list:
    """An object's traces in a section's JSON data (see objectOutlines)."""
    outlines = []
    for key, rows in data["contours"].items():
        if normalizeObjectName(key) != name:
            continue
        for row in rows:
            xs, ys, _, closed = row[:4]
            if len(xs) > 1:
                outlines.append((np.column_stack([xs, ys]).astype(float), bool(closed)))
    return outlines


def outlineCenter(outlines : list):
    """The middle of the trace that spans the most, or None with no trace."""
    if not outlines:
        return None
    points, closed = max(outlines, key=lambda o: np.prod(np.ptp(o[0], axis=0)))
    if closed and len(points) > 2:
        x, y = centroid(points.tolist())
        if np.isfinite((x, y)).all():
            return float(x), float(y)
    low, high = points.min(axis=0), points.max(axis=0)
    return tuple(float(v) for v in (low + high) / 2)


def crossings(outlines : list, tform : Transform, cut : Cut) -> list:
    """Where the outlines cross a cut's line on one section.

        Params:
            outlines (list): (points, closed) pairs, before any transform
            tform (Transform): the section's transform in the cut's alignment
            cut (Cut): the cut
        Returns:
            (list): microns from the cut's center, in order, for each place
                an edge crosses the line within the cut's width
    """
    found = []
    for points, closed in outlines:
        points = tform.mapPointsArray(points)
        if closed and len(points) > 2:
            points = np.vstack([points, points[:1]])
        across = points[:, 1 - cut.axis] - cut.center[1 - cut.axis]
        along = points[:, cut.axis] - cut.center[cut.axis]
        a, b = across[:-1], across[1:]
        # one end counts as on the line's far side, so a corner that sits on
        # the line is crossed once
        hit = (a < 0) != (b < 0)
        t = a[hit] / (a[hit] - b[hit])
        found.extend(along[:-1][hit] + t * (along[1:][hit] - along[:-1][hit]))
    return sorted(float(v) for v in found if abs(v) <= cut.width / 2)
