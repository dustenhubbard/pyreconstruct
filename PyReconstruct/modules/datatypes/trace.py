import math
import re
import weakref
from array import array
from itertools import chain
from operator import is_
from typing import Optional, Union
from xml.sax.saxutils import escape

import numpy as np

from .lazy_points import LazyPoints
from .transform import Transform
from .points import Points

from PyReconstruct.modules.calc import centroid, distance, feret
from PyReconstruct.modules.constants import blank_palette_contour, exportText
from PyReconstruct.modules.constants.fast_json import orjson_dumps, orjson_fragment
from PyReconstruct.modules.calc import point_list_2_pix

from PyReconstruct.modules.datatypes_legacy import (
    Contour as XMLContour,
    Transform as XMLTransform
)


def _xmlIsNegative(points : list, xml_tform : XMLTransform = None) -> bool:
    """Return True if Reconstruct reads closed contour points as negative.

    Reconstruct finds a contour's area after applying the contour's transform,
    so a mirrored transform reverses which way the points run. A flat trace is
    never negative, whatever its transform. Under an affine transform the sign
    comes from the raw points and the determinant of the linear part, so
    rounding cannot give a trace a sign it does not have. A polynomial
    transform can fold, so the direction can differ along one trace; there the
    sign comes from the transformed points, the way Reconstruct reads them.
    """
    def signed_area(pts):
        total = 0
        for i in range(len(pts)):
            x1, y1 = pts[i-1]
            x2, y2 = pts[i]
            total += (x2 - x1) * (y2 + y1)
        return total

    area = signed_area(points)
    if area == 0:
        return False
    if xml_tform is None:
        return area > 0
    if xml_tform.isAffine():
        negative = area > 0
        x, y = xml_tform.xcoef, xml_tform.ycoef
        if x[1] * y[2] - x[2] * y[1] < 0:
            negative = not negative
        return negative
    return signed_area(xml_tform.transformPoints(points)) > 0


def normalizeObjectName(value : str) -> str:
    """Return ``value`` with whitespace and commas collapsed to underscores.

    Object names are written into the log as its fourth comma-space-delimited
    field (``Log.__str__`` / ``Log.fromStr``), so a comma in a name shifts every
    field after it and the entry no longer parses. That is what this exists to
    prevent. ``Section.updateJSON`` applies the same rule to the contour keys of
    a file written before the rule existed, so the two must agree; they are one
    function so they cannot drift.
    """
    value = value.strip()
    return "_".join(value.split()).replace(",", "_")


def copyObjDefaults(defaults):
    """A deep enough copy of a palette item's object defaults, or None.

    The shape is {"groups": [str], "user_columns": {str: str}}; anything empty
    collapses to None so "no defaults" has one spelling.
    """
    if not defaults:
        return None
    groups = list(defaults.get("groups") or [])
    columns = dict(defaults.get("user_columns") or {})
    if not groups and not columns:
        return None
    out = {}
    if groups:
        out["groups"] = groups
    if columns:
        out["user_columns"] = columns
    return out


def _ownList(value):
    """A new list with the same items if ``value`` is a list, else ``value``."""
    return list(value) if isinstance(value, list) else value


# x * 1e7 is within |x * 1e7| * 2**-53 of its exact value, so a product
# farther than this from a half rounds to the integer the exact value does
_TIE_MARGIN = 2.0 ** -50


def roundedCoordinates(points) -> tuple:
    """The x and y lists of points, each value exactly round(v, 7).

    Saving a section rounds every point, and round() one value at a time was
    most of a save. Here a trace is rounded as one array: rint(v * 1e7) gives
    the integer round() would reach, unless v * 1e7 lies next to a half, and
    dividing that integer by 1e7 gives the nearest float to it, as round()
    does. A value next to a half, or too large or not finite, goes through
    round(); so does a trace with any value that is not a float, since
    round() keeps an int an int.

        Params:
            points (list): (x, y) pairs
        Returns:
            (tuple): the list of x values and the list of y values
    """
    rounded = _roundedFloatPairs(points)
    if rounded is None:
        return [round(p[0], 7) for p in points], [round(p[1], 7) for p in points]
    return rounded


def _roundedFloatPairs(points):
    """roundedCoordinates of points that are all pairs of floats, else None."""
    if not points:
        return [], []
    values = list(chain.from_iterable(points))
    if set(map(len, points)) != {2} or set(map(type, values)) != {float}:
        return None
    # a huge or non-finite value overflows or is invalid here; it goes
    # through round() below, so numpy has nothing to warn about
    with np.errstate(over="ignore", invalid="ignore"):
        scaled = np.array(values) * 1e7
        exact = (
            (np.abs(scaled) < 2.0 ** 52) &
            (np.abs(scaled - np.floor(scaled) - 0.5) > np.abs(scaled) * _TIE_MARGIN)
        )
        rounded = (np.rint(scaled) / 1e7).tolist()
    for i in np.flatnonzero(~exact).tolist():
        rounded[i] = round(values[i], 7)
    return rounded[0::2], rounded[1::2]


# the types of value whose object cannot change, so it is always written the same
_FIXED_TYPES = frozenset((int, float, bool, str))


# trace -> (its points as they were, rounded x, rounded y), see _roundedPoints
_ROUNDED : "weakref.WeakKeyDictionary[Trace, tuple]" = weakref.WeakKeyDictionary()


class Trace():

    # Declared on the class rather than as `self.fill_mode : ... = ...` in
    # `__init__`. The reason is convention, not speed: there is no per-instance
    # default logic for the type to hang off, so it belongs where a reader
    # looking for the shape of a `Trace` will find it.
    #
    # Said explicitly because an earlier version of this comment claimed
    # otherwise, and the claim was wrong: the inline form costs nothing either.
    # PEP 526 evaluates a complex-target annotation only in module or class
    # scope, so inside a function body `self.x : T = v` does not evaluate `T`
    # at all -- the bytecode is LOAD_CONST / LOAD_FAST / STORE_ATTR, with no
    # annotation in it. The two forms measure the same `Trace(...)` cost. Write
    # whichever reads better; do not avoid the inline form for performance.
    fill_mode : tuple[str, ...] | list[str]

    def __init__(self, name : str, color : tuple[int, ...] | list[int], closed=True):
        """Create a Trace object.

        ``color`` and ``fill_mode`` admit a ``list`` as well as a ``tuple``,
        because a list is not a mistake here -- it is the shape a file-loaded
        trace has. ``fromList`` assigns both verbatim from parsed JSON, where a
        JSON array decodes to a ``list``, and ``fromXMLObj`` builds ``color`` as
        a list too. Nothing normalizes either one afterwards, and nothing
        should: ``getList`` writes the value straight back out, and
        ``convertMode`` accepts ``tuple`` or ``list`` by an explicit runtime
        check. Annotating them ``tuple`` alone said the round trip through a
        ``.jser`` was a type error, which is the wrong way round -- the tuple
        literals in this file are the special case, not the list.

        Named as the two containers that occur, and not as ``Sequence``,
        because ``str`` satisfies ``Sequence[str]`` and ``bytes`` satisfies
        ``Sequence[int]``. Under the wider annotation ``trace.fill_mode =
        "solid"`` and a ``bytes`` color both type-check silently, which is the
        classic widening footgun and is not a trade this needed to make: the
        union reports exactly the same mypy total as ``Sequence`` did.
        ``tests/test_trace_color_fill_mode_types.py`` pins both.

            Params:
                name (str): the name of the trace
                color (tuple[int, ...] | list[int]): the color of the trace: (R, G, B) 0-255
                closed (bool): True if trace is closed
        """
        self.name       = name
        self.color      = color
        self.closed     = closed
        self.negative   = False
        self.points     = []
        self.hidden     = False
        self.tags       = set()
        self.fill_mode  = ("none", "none")
        # Palette items only (fork #419): what a NEW object drawn from this
        # item starts with, {"groups": [...], "user_columns": {col: value}}.
        # None everywhere else. Not part of getList/fromList: a section row
        # never carries it, and the palette stores it beside the trace rows
        # (Series.palette_obj_defaults), so an older build reading the file
        # sees only the rows it knows.
        self.obj_defaults = None
    
    @property
    def name(self):
        return self._name

    @name.setter
    def name(self, value):
        """Replace whitespace and commas with underscores."""
        
        assert (value is None or type(value) is str)

        if value is not None:

            value = normalizeObjectName(value)

        self._name = value
    
    def copy(self):
        """Create a copy of the trace object.

        Every field is named here. This used to be ``copy_trace.__dict__ =
        self.__dict__.copy()`` followed by the two container copies below, which
        meant the method knew nothing about what a trace holds: it cloned
        whatever happened to be in the instance dict. That works only for as
        long as a trace *has* an instance dict holding exactly its fields, and it
        silently carried across any attribute something else had stuck on the
        object. Naming the fields makes the copy state what it copies, and makes
        adding a field to ``__init__`` without extending ``copy`` a visible
        omission rather than something that keeps working by accident.

        The depth per field:

          * ``color`` and ``fill_mode`` are tuples when a trace is built in
            memory but come back off disk as lists (see ``__init__``). A list
            gets a new list of the same values, so an in-place edit of one
            trace's color or fill mode never reaches the other (palette import
            and palette paste both hand out copies). A tuple, or a ``None``
            color, is immutable and is shared as is; the type never changes.
          * ``points`` and ``tags`` get their own list and set -- the two
            explicit ``.copy()`` calls that were already here. The copy owns its
            containers; the point tuples inside the list and the tag strings
            inside the set are shared, as before. A trace owning its own tags set
            is an invariant the rest of the codebase relies on; see
            ``tests/test_trace_tags_aliasing.py``.

            Returns:
                (Trace): a copy of the object
        """

        copy_trace = Trace("", [0,0,0])

        ## _name rather than name: the property setter normalizes the value and
        ## asserts its type, and ``self._name`` has already been through both.
        ## Assigning through the property would re-run them on the way out of a
        ## copy, which the dict copy never did.
        copy_trace._name     = self._name

        copy_trace.color     = _ownList(self.color)
        copy_trace.closed    = self.closed
        copy_trace.negative  = self.negative
        copy_trace.hidden    = self.hidden
        copy_trace.fill_mode = _ownList(self.fill_mode)

        copy_trace.points    = self.points.copy()
        copy_trace.tags      = self.tags.copy()

        # its own dict and containers, so editing a palette item's defaults
        # never reaches the tracing copy already handed to the field
        copy_trace.obj_defaults = copyObjDefaults(self.obj_defaults)

        return copy_trace
    
    def add(self, point : tuple):
        """Add a point to the trace.
        
            Params:
                point (tuple): a coordinate pair
        """
        self.points.append(point)
    
    def asPixels(self, mag: float, img_height: int, subpix: bool=False):
        """Return points as a list of (x, y) pixels on an image."""

        return point_list_2_pix(self.points, mag, img_height, subpix)

    def isSameTrace(self, other) -> bool:
        """Check if traces have the same name, color, and points.
        
            Params:
                other (Trace): the trace to compare
            Returns:
                (bool) whether or not the traces are the same
        """
        if self.name != other.name:
            return False
        if self.color != other.color:
            return False
        if self.points != other.points:
            return False
        return True

    ## How far apart, per axis, two corresponding points may sit and still count
    ## as the same point. Named because a caller that wants to skip a pair of
    ## traces cheaply has to allow for it: two traces can match point for point
    ## under this tolerance while their bounding boxes do not touch, so a
    ## bounding-box test that rules a pair out has to be slack by this much or it
    ## will rule out pairs that pointsMatch accepts. Real data has such pairs;
    ## see Series._duplicatePairs.
    POINTS_MATCH_TOLERANCE = 1e-2

    ## How far apart two *open* traces may sit and still count as the same curve.
    ## Open traces are compared curve-to-curve rather than by enclosed area (see
    ## getOverlapRatio), and that comparison needs a distance tolerance.
    ##
    ## The tolerance is a fraction of the shorter trace's arc length, BOUNDED AT
    ## BOTH ENDS by an absolute distance in image pixels. The fraction on its own
    ## has the right shape -- a longer structure is clicked more coarsely, so the
    ## discrepancy between two tracings of it grows with its length -- but it is
    ## unbounded in both directions, and both ends are wrong on real data. Both
    ## numbers below are from the reporting user's own series (mag 0.002045
    ## um/pixel, 3,974 open traces):
    ##
    ##   * Unbounded above, it stops being a tolerance. The 95th-percentile open
    ##     trace is 6,846 px long, so 2% of it is 137 px. At that tolerance two
    ##     unrelated structures 10 px apart lie within tolerance of each other
    ##     everywhere, the ratio saturates at exactly 1.0, and the pair is
    ##     collapsed at every threshold the import dialog can produce -- including
    ##     1.0, which ratioIsOverlap reads as "demand an exact match".
    ##   * Unbounded below, it misses the smallest duplicates. Her shortest
    ##     genuine duplicate pair is a 29 px arc whose two tracings differ by
    ##     0.72 px at worst. 2% of 29 px is 0.58 px, so the pair scored 0.
    ##
    ## So the bounds are absolute distances, in image pixels, converted through
    ## the section's magnification. Every production call site has a section in
    ## scope and passes it (see getOverlapRatio's ``mag`` parameter, and note that
    ## a call site which omits it raises rather than silently reverting to the
    ## unbounded fraction).
    OPEN_TRACE_MATCH_FRACTION = 0.02

    ## The floor. One image pixel: two tracings of one structure cannot
    ## meaningfully be closer than the image they were drawn on can resolve, so
    ## anything below a pixel is a tolerance of zero in disguise. This is what
    ## catches the 29 px pair above.
    OPEN_TRACE_MATCH_MIN_PIXELS = 1.0

    ## The ceiling. Five image pixels, which is deliberately the same distance
    ## POINTS_MATCH_TOLERANCE already stands for: 1e-2 series units is 4.89 px on
    ## her series, and that is the distance this codebase has always been willing
    ## to call "the same point". Two curves further apart than the tolerance under
    ## which two points count as identical should not count as one curve.
    ##
    ## Measured over the 594 distinct same-name same-section open pairs in her
    ## series (the complete population an import can ask about), split by a
    ## metric-independent ground truth -- the symmetric point-to-segment deviation
    ## between the two polylines -- at 2 px:
    ##
    ##   * all 264 pairs that are one annotation are detected at the import
    ##     default of 0.95, where origin/main detected 0 of them
    ##   * none of the 330 pairs that are different structures is collapsed, at
    ##     any threshold the import dialog can produce (0.90 through 0.999) or at
    ##     1.0
    ##
    ## Those two hold anywhere from a 2 px ceiling upward, so her real pairs do not
    ## pick the number out of that range on their own; what does is the two limits
    ## above. 5 px is the largest value that still refuses the constructed case --
    ## two different structures 10 px apart along a 6,846 px trace -- while
    ## staying at the point-match distance rather than below it, and it leaves the
    ## fraction in charge for every trace shorter than 250 px, which is 78% of the
    ## open traces in her series.
    OPEN_TRACE_MATCH_MAX_PIXELS = 5.0

    ## Ceiling on how many arc-length samples either open trace is reduced to in
    ## _openCurveRatio. The sampling it asks for is four per tolerance band, so the
    ## cap binds once a trace is longer than 256 tolerances -- about 1,280 px at
    ## the 5 px ceiling, which is the top few percent of real traces. It bounds the
    ## cost of the distance comparison there, and it is not a sensitive number:
    ## measured over the 1,188 real open pairs in the reporting user's series,
    ## every verdict is identical from a cap of 256 up to 16,384 and no ratio moves
    ## by more than 0.0032, while the scan time varies from 103 ms to 186 ms.
    _OPEN_CURVE_MAX_SAMPLES = 1024

    def pointsMatch(self, other) -> bool:
        """Check if two traces are the same point sequence, within a tolerance.

        The cheap half of overlaps(): equal point counts and every pair of
        corresponding points within POINTS_MATCH_TOLERANCE in both axes. Settled
        without measuring any area, which is what lets overlaps() answer for
        shapes that have no area to measure (see getOverlapRatio's zero-area
        note).

            Params:
                other (Trace): the trace to compare
            Returns:
                (bool): whether the two point sequences coincide
        """
        if len(self.points) != len(other.points):
            return False
        tol = self.POINTS_MATCH_TOLERANCE
        for (x1, y1), (x2, y2) in zip(self.points, other.points):
            if abs(x1-x2) > tol or abs(y1-y2) > tol:
                return False
        return True

    @staticmethod
    def ratioIsOverlap(r : float, threshold : float) -> bool:
        """Apply the overlap threshold to an already-measured overlap ratio.

        Split out of overlaps() so a caller that needs the ratio itself (to
        report it, say) can measure once and still reach the same verdict
        overlaps() would. The threshold is exclusive below 1, and a threshold of
        exactly 1 demands an exact ratio of 1.

            Params:
                r (float): an overlap ratio, as returned by getOverlapRatio
                threshold (float): the threshold overlap ratio (exclusive)
            Returns:
                (bool): whether that ratio counts as overlapping
        """
        ## bool(), not the comparison itself: getOverlapRatio divides two
        ## numpy sums, so the comparison yields numpy.bool_ and callers that
        ## assert `is True` would fail on it. overlaps() has always returned a
        ## plain bool here and tests hold it to that.
        if threshold < 1:
            return bool(r > threshold)
        return bool(threshold == r == 1)

    def overlaps(self, other, threshold=0.99, mag=None, open_curve=True):
        """Check if trace points overlap.

        ``mag`` and ``open_curve`` are passed straight through to
        getOverlapRatio. See there: ``mag`` is required for a pair of open traces
        and ignored otherwise, and ``open_curve=False`` measures an open pair by
        enclosed area instead, which needs no ``mag``.

            Params:
                other (Trace): the trace to compare
                threshold (float): the threshold overlap ratio to define overlapping (exclusive)
                mag (float): the section's magnification (Section.mag); required
                    if both traces are open and open_curve is True
                open_curve (bool): whether an open pair is compared
                    curve-to-curve; False asks for the area comparison instead
            Returns:
                (bool): whether or not trace traces overlap
        """
        if self.closed != other.closed:
            return False

        # compare points directly
        if self.pointsMatch(other):
            return True

        # compare amount of overlap
        return self.ratioIsOverlap(
            self.getOverlapRatio(other, mag, open_curve), threshold
        )

    def setHidden(self, hidden=True):
        """Set whether the trace is hidden.
        
            Params:
                hidden (bool): whether the trace is hidden
        """
        self.hidden = hidden
    
    def addTag(self, tag : str):
        """Set the tag for the trace:
            
            Params:
                tag (str): the tag for the trace
        """
        self.tags.add(tag)

    def getList(self, include_name=True) -> list:
        """Return the trace data as a list.

            Params:
                include_name (bool): True if name should be included in the list
            Returns:
                (list) list containing the trace data
        """
        x, y = self._roundedPoints()
        
        l = []
        if include_name:
            l.append(self.name)
        
        l += [
            x, 
            y, 
            self.color,
            self.closed,
            self.negative,
            self.hidden,
            self.fill_mode,
            # tags is a set in memory: sort it so identical content serializes
            # to identical bytes across processes (canonical ordering)
            sorted(self.tags, key=str)
        ]

        return l
    
    def _roundedPoints(self) -> tuple:
        """roundedCoordinates of the trace's points, reused while they are
        the same point objects.

        Once a series has an edit, every section change saves the section it
        leaves and the B section, and the B section was saved one step
        before as the section left; rounding the points is most of a save.
        The rounded values are kept beside the point tuples they came from,
        and used again only when the points list holds the very same tuple
        objects in the same order. A tuple of two floats cannot change, so
        the same objects round to the same values. A list with any other
        object, a moved or replaced point included, is rounded again. Points
        are kept only when every one is a tuple of two floats, and the values
        as arrays of doubles, which hold the same floats in a third of the
        memory of lists (about 15 MB for a DW09 section of 560,000 points).

            Returns:
                (tuple): new lists of the rounded x and y values
        """
        points = self.points
        kept = _ROUNDED.get(self)
        if kept is not None:
            source, x, y = kept
            if len(source) == len(points) and all(map(is_, source, points)):
                return x.tolist(), y.tolist()
        rounded = _roundedFloatPairs(points)
        if rounded is None or not points or set(map(type, points)) != {tuple}:
            _ROUNDED.pop(self, None)
            return roundedCoordinates(points) if rounded is None else rounded
        x, y = rounded
        _ROUNDED[self] = (tuple(points), array("d", x), array("d", y))
        return x, y

    def keptRow(self, kept : Optional[tuple] = None) -> tuple:
        """The trace's row to write, reused while the trace is made of the
        same objects.

        A row is kept only when nothing it was made from can change in place:
        the points are tuples of two floats, and the name, the flags, the tags
        and each value of the color and the fill mode are exactly int, float,
        bool or str. It is used again only while the trace holds those very
        objects. Equal is not enough: 1 and True, or 0.0 and -0.0, are equal
        and are written differently. Only the types are compared, never a
        value of another class, whose own code would answer.

            Params:
                kept (tuple): what this gave to keep for the trace before, or
                    None
            Returns:
                (tuple): the row, and what to keep for the next save. That is
                    `kept` itself if it still holds, or else the points, the
                    other values, the tags and the row's JSON, ready to place
                    in a document (orjson_fragment). For a trace whose row
                    cannot be kept: getList(include_name=False), and None
            Raises:
                Exception: whatever orjson raises for a value it refuses
        """
        if kept is not None:
            values = self._rowValues()
            was_points, was_values, was_tags, written = kept
            if (values is not None
                    and len(was_points) == len(self.points)
                    and len(was_values) == len(values)
                    and all(map(is_, was_values, values))
                    and was_tags == self.tags
                    and all(map(is_, was_points, self.points))):
                return written, kept
        row = self.getList(include_name=False)
        # held only when every point is a tuple of two floats
        rounded = _ROUNDED.get(self)
        if rounded is None:
            return row, None
        values = self._rowValues()
        if values is None or not _FIXED_TYPES.issuperset(map(type, values)):
            return row, None
        written = orjson_fragment(orjson_dumps(row))
        return written, (rounded[0], values, frozenset(self.tags), written)

    def _rowValues(self) -> Optional[tuple]:
        """The values of the trace's row but its points and its tags, or None
        if the trace or what holds its values is of a class of its own."""
        points, color, fill_mode, tags = self.points, self.color, self.fill_mode, self.tags
        if not (type(self) is Trace
                and (type(points) is list or type(points) is LazyPoints)
                and (type(color) is list or type(color) is tuple)
                and (type(fill_mode) is list or type(fill_mode) is tuple)
                and type(tags) is set
                and all([type(tag) is str for tag in tags])):
            return None
        return (self._name, self.closed, self.negative, self.hidden,
                len(color), *color, *fill_mode)

    def getXMLObj(self, xml_image_tform : XMLTransform = None, legacy_format : bool = False):
        """Returns the trace data as an XML object.
            Params:
                xml_image_tform (XMLTransform): the xml image transform object
            Returns:
                (XMLContour) the trace as an xml contour object or (Str)
        """
        # 0-255 in, 0-1 out. Built as a new list rather than divided in place,
        # which is the same arithmetic on the same values and is what
        # `Ztrace.getXMLObj` already does for the identical conversion: the
        # in-place form wrote floats back into a list of ints, so the list's
        # element type changed under it halfway through the loop.
        border_color = [c / 255 for c in self.color]

        # lxml encodes the name strictly, so a lone surrogate goes as text
        xml_contour = XMLContour(
            name = exportText(self.name),
            comment = "",
            hidden = self.hidden,
            closed = self.closed,
            simplified = False,
            mode = convertMode(self.fill_mode),
            border = border_color,
            fill = border_color,
            points = self.points,
            transform = xml_image_tform
        )

        # Reconstruct has no negative flag: a closed contour is negative when
        # its points run clockwise once its transform is applied, which is
        # what fromXMLObj checks on import. So the points go out in the
        # direction that matches the flag, however they were drawn. Reversing
        # every negative trace flipped one whose points already ran clockwise,
        # like a hole imported from XML. A mirrored transform reverses the
        # direction, so _xmlIsNegative reads the raw points together with the
        # sign of the transform's determinant.
        if self.closed and _xmlIsNegative(self.points, xml_image_tform) != bool(self.negative):
            xml_contour.points.reverse()

        if legacy_format:

            # get scaling to modify the radius of the trace (for palette traces)
            r_scaling = getLegacyRadius(self) / self.getRadius()
            
            xml_text = blank_palette_contour

            border = [xmlColorChannel(c) for c in self.color]
            border = f'{border[0]} {border[1]} {border[2]}'

            fill = [xmlColorChannel(c) for c in self.color]
            fill = f'{fill[0]} {fill[1]} {fill[2]}'

            xml_points = ''
            for pt in xml_contour.points:
                x, y = pt[0] * r_scaling, pt[1] * r_scaling  # modify radius for palette trace
                formatted_point = f'{x} {y}, '
                xml_points += formatted_point

            ## Deal with brackets in trace palette names (not allowable in legacy Reconstruct)
            if re.search(r"<|\{", xml_contour.name):
                xml_contour.name = re.sub(r"[<>{}]", "", xml_contour.name)

            ## The name goes into XML text that is parsed next, so an & or a
            ## quote in it must be written as an entity
            xml_contour.name = escape(xml_contour.name, {'"': "&quot;"})
            
            xml_text = xml_text.replace("[NAME]", xml_contour.name)
            xml_text = xml_text.replace("[CLOSED]", str(bool(xml_contour.closed)).lower())
            xml_text = xml_text.replace("[BORDER]", border)
            xml_text = xml_text.replace("[FILL]", fill)
            xml_text = xml_text.replace("[MODE]", str(xml_contour.mode))
            xml_text = xml_text.replace("[POINTS]", xml_points)
            
            return xml_text
        
        else:
            
            return xml_contour
    
    @staticmethod
    def fromList(l : list, name : str = None, points=None):
        """Create a trace object from a list.

        Two row shapes are accepted, told apart by length, because the two
        places traces are stored on disk differ in whether the name is part of
        the row:

          * **8 fields** -- ``getList(include_name=False)``. Section contours
            are stored keyed by contour name, so the name is not repeated in
            every row; the caller must supply ``name``.
          * **9 fields** -- ``getList(include_name=True)``, name first. Palette
            traces and undo-state baselines are stored as flat lists, so each
            row carries its own name.

        A 9-field row is self-naming even when ``name`` is passed. That is
        deliberate and load-bearing: ``FieldState.getContours`` reads
        name-bearing rows while also passing the contour name it keyed them
        under, and the embedded name is the authoritative one.

            Params:
                l (list): the list trace data, 8 or 9 fields as above
                name (str): the name of the trace; required for an 8-field row,
                            ignored for a 9-field one
                points: the trace's points, already built over the row's x
                        and y lists (`LazyPoints`), or None to build them here
            Returns:
                (Trace) a Trace object constructed from the list data
        """

        # Read the name without consuming it. This used to be `l.pop(0)`,
        # which mutated the caller's list: a 9-field row handed in twice
        # raised ValueError the second time, because the first call had left
        # it 8 fields long with `x` where the name belonged. One call site had
        # already grown a defensive `.copy()` to work around it:
        # `Series.getDefaultPaletteTraces`, which iterates the module-level
        # `default_traces` constant and would otherwise destroy it on first
        # use, permanently, for the rest of the process. Parsing a row is a
        # read; callers should not have to know that it wasn't.
        if name is None or len(l) == 9:
            name, *fields = l
        else:
            fields = l

        (
            x,
            y,
            color,
            closed,
            negative,
            hidden,
            fill_mode,
            tags
        ) = tuple(fields)

        new_trace = Trace(name.strip(), color, closed)  # strip trace name
        new_trace.negative = negative
        new_trace.points = list(zip(x, y)) if points is None else points
        new_trace.hidden = hidden
        new_trace.fill_mode = fill_mode
        new_trace.tags = set(tags)

        return new_trace
    
    @staticmethod
    def fromXMLObj(xml_trace : XMLContour, xml_image_tform : XMLTransform = None):
        """Create a trace from an xml contour object.
        
            Params:
                xml_trace (XMLContour): the xml contour object
                xml_image_tform (XMLTransform): the xml image transform object
            Returns:
                (Trace) the trace object
        """
        # get basic attributes
        name = xml_trace.name
        color = list(xml_trace.border)
        for i in range(len(color)):
            color[i] = int(color[i] * 255)
        closed = xml_trace.closed
        points = xml_trace.points.copy()
        negative = bool(closed) and _xmlIsNegative(xml_trace.points, xml_trace.transform)
        if negative:
            points = points[::-1]
        new_trace = Trace(name, color, closed)

        # get the transform
        if xml_trace.transform is not None:
            points = xml_trace.transform.transformPoints(points)
        if xml_image_tform is not None:
            points = xml_image_tform.inverseTransformPoints(points)
        
        new_trace.points = points
        new_trace.fill_mode = convertMode(xml_trace.mode)
        new_trace.negative = negative
        # palette contours carry no hidden attribute, so None is shown
        new_trace.hidden = bool(xml_trace.hidden)
        
        return new_trace

    def getBounds(self, tform : Transform = None) -> tuple:
        """Get the most extreme coordinates for the trace.
        
            Params:
                tform (Transform): optional parameter to find extremeties of transformed trace
            Returns:
                (float) min x value
                (float) min y value
                (float) max x value
                (float) max y value
        """
        if tform is not None:
            points = tform.map(self.points)
        else:
            points = self.points.copy()

        xmin = xmax = points[0][0]  # BUG: Should this be 'points' and not 'self.points'?
        ymin = ymax = points[0][1]
        
        for x, y in points[1:]:
            if x < xmin: xmin = x
            elif x > xmax: xmax = x
            if y < ymin: ymin = y
            elif y > ymax: ymax = y
        
        return xmin, ymin, xmax, ymax
    
    def getMidpoint(self, tform : Transform = None) -> tuple:
        """Get the midpoint of the trace (avg of extremes).
        
            Params:
                tform (Transform): transform to apply to calculation
            Returns:
                (tuple) x, y of midpoint
        """
        xmin, ymin, xmax, ymax = self.getBounds(tform)
        return (xmin + xmax) / 2, (ymin + ymax) / 2

    def getCentroid(self, tform : Transform = None) -> tuple:
        """Get the centroid of the trace.
        
            Params:
                tform (Transform)"""
        c = centroid(self.points)
        if tform:
            return tform.map(*c)
        else:
            return c
    
    def getRadius(self, tform : Transform = None) -> float:
        """Get the distance from the centroid of the trace to its farthest point.
        
            Params:
                tform (Transform): the transform to apply to the points
            Returns:
                (float): the radius of the trace
        """
        points = self.points.copy()
        if tform:
            points = tform.map(points)
        cx, cy = centroid(points)
        r = max([distance(cx, cy, x, y) for x, y in points])
        return r

    def getFeret(self, tform : Transform = None) -> tuple:
        """Get min and max Feret diameters.

            Params:
                tform (Transform): the transform to apply to the points
            Returns:
                (tuple): the min and max Feret diameters (0, 0 if not closed)
        """

        if not self.closed:  # no feret diameter for open traces
            
            return (0,0)

        else:
        
            points = self.points.copy()
        
            if tform:
                points = tform.map(points)
            
            return feret(points)

    def centerAtOrigin(self):
        """Centers the trace at the origin (ignores transformations)."""
        cx, cy = centroid(self.points)
        self.points = [(x-cx, y-cy) for x,y in self.points]

    def resize(self, new_radius : float, tform : Transform = None):
        """Resize a trace beased on its radius
        
            Params:
                new_radius (float): the new radius for the trace
                tform (Transform): the transform to apply to the radius
        """
        points = self.points.copy()

        # apply the forward transform if applicable
        if tform:
            points = tform.map(points)
        
        # calculate constants
        cx, cy = centroid(points)
        r = max([distance(cx, cy, x, y) for x, y in points])
        scale_factor = new_radius / r

        # center trace at origin and apply scale factor
        points = [
            (
                scale_factor*(x-cx) + cx, 
                scale_factor*(y-cy) + cy
            )
            for x, y in points
        ]

        # apply the reverse transform if applicable
        if tform:
            points = tform.map(points, inverted=True)
                
        self.points = points

    def reshape(self, new_points : float, tform : Transform = None):
        """Resize a trace beased on its radius
        
            Params:
                new_points (float): the new points for the trace
                tform (Transform): the transform to apply the shape
        """
        r = self.getRadius(tform)
        xc, yc = self.getCentroid()

        self.points = new_points
        self.resize(r)
        # apply reverse transform if applicable
        if tform:
            self.points = tform.getLinear().map(self.points, inverted=True)

        self.points = [(x + xc, y + yc) for x, y in self.points]
    
    def getStretched(self, w : float, h : float):
        """Get the trace stretched to a specific w and h.
        
            Params:
                w (float): the width of the resulting trace
                h (float): the height of the resulting trace
            Returns:
                (Trace): the resulting trace
        """
        new_trace = self.copy()

        # get constants
        cx, cy = centroid(new_trace.points)
        xmin, ymin, xmax, ymax = self.getBounds()

        # get scale factors
        scale_x = w / (xmax - xmin)
        scale_y = h / (ymax - ymin)

        # center trace at origin and apply scale factor
        new_trace.points = [
            (
                scale_x*(x-cx) + cx, 
                scale_y*(y-cy) + cy
            )
            for x, y in new_trace.points
        ]
        
        return new_trace
    
    def magScale(self, prev_mag : float, new_mag : float):
        """Scale the trace to magnification changes.
        
            Params:
                prev_mag (float): the previous magnification
                new_mag (float): the new magnification
        """
        for i, p in enumerate(self.points):
            x, y = p
            x *= new_mag / prev_mag
            y *= new_mag / prev_mag
            self.points[i] = (x, y)

    def mergeTags(self, other):
        """Merge the tags of two traces.
        
            Params:
                other (Trace): the trace to merge tags with
        """
        self.tags = self.tags.union(other.tags)
    
    @staticmethod
    def openCurveTolerance(mag, len_a, len_b, fraction=None):
        """The distance two open curves may sit apart and still count as one.

        ``OPEN_TRACE_MATCH_FRACTION`` of the shorter arc length, clamped to
        between ``OPEN_TRACE_MATCH_MIN_PIXELS`` and
        ``OPEN_TRACE_MATCH_MAX_PIXELS`` image pixels. See the comments on those
        three constants for why each of the three parts is there and what the
        numbers were measured against.

        Split out of _openCurveRatio so a caller reporting to a human can say
        what tolerance a ratio was measured at, and so a test can assert the
        clamp directly rather than inferring it from a ratio.

            Params:
                mag (float): the section's magnification, series units per image
                    pixel (Section.mag)
                len_a (float): the first curve's arc length, in series units
                len_b (float): the second curve's arc length, in series units
                fraction (float): override for OPEN_TRACE_MATCH_FRACTION
            Returns:
                (float): the tolerance, in series units
        """
        if fraction is None:
            fraction = Trace.OPEN_TRACE_MATCH_FRACTION
        d = fraction * min(len_a, len_b)
        floor = Trace.OPEN_TRACE_MATCH_MIN_PIXELS * mag
        ceiling = Trace.OPEN_TRACE_MATCH_MAX_PIXELS * mag
        ## min() first: a series whose pixels are so coarse that the floor is
        ## above the ceiling is a contradiction in the constants, not in the
        ## data, and clamping in this order keeps the floor authoritative.
        return max(min(d, ceiling), floor)

    @staticmethod
    def _openCurveRatio(pts1, pts2, mag, fraction=None):
        """How much of two open polylines lie on top of each other, in [0, 1].

        The open-trace half of getOverlapRatio. Both polylines are resampled at
        uniform arc-length spacing, and each resampled point is measured against
        the *segments* of the other polyline, so the answer depends on where the
        curves lie and not on how many points were clicked along them. Returns

            min(fraction of A within d of B, fraction of B within d of A)

        with ``d = openCurveTolerance(mag, arc length A, arc length B)``.

        The min of the two directions makes it symmetric and conservative: a
        short trace lying along part of a long one scores about the length ratio
        rather than 1, so a trace covering half of another is not called a
        duplicate of it. Because it compares point sets and not paired-up points,
        it is also indifferent to which direction each trace was drawn in, and a
        trace redrawn end-to-start still reads as a duplicate.

        **Two open traces that merely touch or cross score a small nonzero
        ratio**, about ``d`` over the shorter arc length, because the tolerance is
        a disc of radius d around each curve and a transversal crossing passes
        through it. That is far below any threshold the import dialog can ask for
        (0.9 at the lowest), but a caller passing ``threshold=0`` -- meaning "do
        these overlap at all" -- would read it as an overlap where the area metric
        read a crossing pair of open traces as no overlap whatever. Bounding d
        shrinks that ratio and cannot make it zero: no coverage measure taken at a
        positive tolerance can. **That is why the two call sites which do pass zero
        opt out of this measure entirely** (Section.tracesWithoutCounterpart and
        the keep_below loop in Section.importTraces, via ``open_curve=False``): the
        question they ask is not the one this measure answers. It is also why
        degenerate two-point traces no longer score exactly 0 for the callers that
        do use it, the way the area path made them (#167).

            Params:
                pts1 (list): the first trace's points
                pts2 (list): the second trace's points
                mag (float): the section's magnification, which sets the absolute
                    bounds on the tolerance (see openCurveTolerance)
                fraction (float): tolerance as a fraction of the shorter arc
                    length, before the bounds are applied; defaults to
                    OPEN_TRACE_MATCH_FRACTION
            Returns:
                (float): the overlap ratio, in [0, 1]
        """
        a = np.asarray(pts1, dtype=float)
        b = np.asarray(pts2, dtype=float)

        ## A single point has no curve to compare. As with the zero-area case
        ## below, identical traces are already settled by pointsMatch in
        ## overlaps(), which never asks for a ratio.
        if len(a) < 2 or len(b) < 2:
            return 0

        def arc_length(p):
            return float(np.hypot(np.diff(p[:, 0]), np.diff(p[:, 1])).sum())

        len_a, len_b = arc_length(a), arc_length(b)

        ## Every point in the same place: no length to take a fraction of, so no
        ## tolerance to measure against. Mirrors the zero-area guard.
        if len_a <= 0 or len_b <= 0:
            return 0

        d = Trace.openCurveTolerance(mag, len_a, len_b, fraction)

        def resample(p, spacing):
            """Points at uniform arc-length spacing along the polyline p."""
            steps = np.hypot(np.diff(p[:, 0]), np.diff(p[:, 1]))
            travelled = np.concatenate([[0.0], np.cumsum(steps)])
            total = travelled[-1]
            ## Capped so a pair of wildly mismatched lengths cannot blow up the
            ## comparison. Hitting the cap coarsens the sampling of the longer
            ## trace, which can only lower its measured fraction -- and a pair
            ## that far apart in length is not a duplicate at any threshold.
            count = int(min(
                Trace._OPEN_CURVE_MAX_SAMPLES,
                max(2, int(np.ceil(total / spacing)) + 1),
            ))
            at = np.linspace(0.0, total, count)
            return np.column_stack([
                np.interp(at, travelled, p[:, 0]),
                np.interp(at, travelled, p[:, 1]),
            ])

        def fraction_within(samples, polyline):
            """Fraction of `samples` within d of any segment of `polyline`."""
            starts = polyline[:-1]
            ends = polyline[1:]
            seg = ends - starts                          # (S, 2)
            rel = samples[:, None, :] - starts[None, :, :]   # (N, S, 2)
            seg_sq = np.einsum("sj,sj->s", seg, seg)     # (S,)
            along = np.einsum("nsj,sj->ns", rel, seg)    # (N, S)
            ## Zero-length segments (repeated points) project to their start
            ## point, which is the right answer and avoids dividing by zero.
            safe = np.where(seg_sq > 0, seg_sq, 1.0)
            t = np.clip(np.where(seg_sq > 0, along / safe, 0.0), 0.0, 1.0)
            offset = rel - t[:, :, None] * seg[None, :, :]
            nearest = np.sqrt(np.einsum("nsj,nsj->ns", offset, offset)).min(axis=1)
            return float(np.mean(nearest <= d))

        ## Sampled finer than the tolerance so that a curve cannot slip between
        ## samples: the gap contributes at most a quarter of d to the distance.
        spacing = d / 4
        return min(
            fraction_within(resample(a, spacing), b),
            fraction_within(resample(b, spacing), a),
        )

    def getOverlapRatio(self, other, mag=None, open_curve=True):
        """Get the amount of intersection between two traces.

        Closed traces are compared by area: both are rasterized and the ratio is
        the intersection over the union.

        Open traces cannot be, and comparing them that way is what made
        duplicate open lines undetectable. Rasterizing an open trace fills the
        region between the polyline and the straight chord from its last point
        back to its first, so the shape being measured is a sliver whose form is
        governed by the trace's own wiggle rather than by where the curve
        actually lies. Two independent tracings of one structure have independent
        wiggle, so their slivers disagree even when the curves sit on top of each
        other: two near-straight profiles differing by 0.08% in length measured
        an area ratio of 0.19. Lowering the threshold cannot fix that, because
        the quantity being measured is not the one the user is asking about. Open
        traces are therefore compared curve-to-curve by _openCurveRatio, which
        returns the same 0-to-1 ratio, so the user-facing overlap threshold keeps
        its meaning and ratioIsOverlap is unchanged.

        A pair with one open and one closed trace keeps the area comparison.
        Trace.overlaps and Series._duplicatePairs both refuse such a pair before
        asking for a ratio, so this only affects a direct caller.

        ``mag`` is the section's magnification and is **required for an open
        pair**: it converts the bounds on the curve tolerance from image pixels
        into series units (see OPEN_TRACE_MATCH_FRACTION). It is not optional in
        any meaningful sense -- omitting it raises rather than falling back to an
        unbounded tolerance, because an unbounded tolerance saturates at 1.0 for
        long traces and collapses unrelated structures at every threshold, which
        is precisely the failure the bounds exist to prevent. Closed pairs never
        look at it. Every production caller has a section in scope:
        Section.importTraces passes ``self.mag`` down through
        Contour.importTraces and tracesWithoutCounterpart (and reconciles the two
        series' magnifications with Trace.magScale before it does), and the
        series-level duplicate scan (Series.findDuplicateTraces) passes
        ``section.mag`` from the section it is walking.

        ``open_curve=False`` sends an open pair down the area path instead, byte
        for byte as it was before the curve metric existed, and needs no ``mag``.
        It is not a fallback and not a preference: it exists because two callers
        ask ``overlaps(threshold=0)``, which is the question "do these two traces
        overlap at all" rather than "are these two traces the same trace". The
        curve metric was designed and measured for the second question, at the
        import dialog's own thresholds, and ``ratioIsOverlap(r, 0)`` reduces to
        ``r > 0``, which accepts the small positive ratio any two curves that meet
        produce. Both those callers can delete a trace on the answer, so they keep
        the answer they have always given. The reasoning is written out at
        Section.tracesWithoutCounterpart, which is one of them.

            Params:
                other (Trace): the trace to compare against
                mag (float): the section's magnification, series units per image
                    pixel; required if both traces are open and open_curve is True
                open_curve (bool): whether an open pair is compared
                    curve-to-curve; False asks for the area comparison instead
            Returns:
                (float): the overlap ratio, in [0, 1]
        """
        if open_curve and not self.closed and not other.closed:
            if mag is None:
                raise ValueError(
                    "getOverlapRatio needs the section's mag to compare two "
                    "open traces: the curve tolerance is bounded in image "
                    "pixels. Pass mag=section.mag."
                )
            return self._openCurveRatio(self.points, other.points, mag)

        xmin1, ymin1, xmax1, ymax1 = self.getBounds()
        xmin2, ymin2, xmax2, ymax2 = other.getBounds()

        # if the shapes don't remotely intersect, ignore
        if (
            xmax1 < xmin2 or xmax2 < xmin1 or
            ymax1 < ymin2 or ymax2 < ymin1):
            return 0
        
        pts1 = np.array(self.points)
        pts2 = np.array(other.points)
        
        # calculate a scaling factor
        xmin, xmax = min(xmin1, xmin2), max(xmax1, xmax2)
        ymin, ymax = min(ymin1, ymin2), max(ymax1, ymax2)
        initial_area = (xmax-xmin) * (ymax-ymin)

        # The combined bounding box collapses when both traces sit on the same
        # vertical or the same horizontal line: a single point and a vertical
        # run through it, two collinear segments, and so on. Traces like this
        # are real -- smooth() already skips sub-three-point "pixel dust" --
        # and there is no box to rasterize into, so no area to compare. Two
        # such traces cannot overlap by area, and identical ones are already
        # settled by the point-by-point comparison in overlaps(), which never
        # asks for a ratio. Answer 0 rather than dividing by zero.
        if initial_area == 0:
            return 0

        scale_factor = (1e4 / initial_area) ** 0.5

        # scale the points
        pts1 = np.round(pts1 * scale_factor).astype(int)
        pts2 = np.round(pts2 * scale_factor).astype(int)
        xmin = round(xmin * scale_factor)
        xmax = round(xmax * scale_factor)
        ymin = round(ymin * scale_factor)
        ymax = round(ymax * scale_factor)

        # translate the points
        pts1[:,0] -= xmin
        pts1[:,1] -= ymin
        pts2[:,0] -= xmin
        pts2[:,1] -= ymin

        # generate the polygons
        from skimage.draw import polygon  # deferred: skimage is slow to import
        r1, c1 = polygon(pts1[:,1], pts1[:,0])
        r2, c2 = polygon(pts2[:,1], pts2[:,0])
        mask1 = np.zeros(shape=(ymax-ymin+1, xmax-xmin+1), dtype=bool)
        mask2 = np.zeros(shape=(ymax-ymin+1, xmax-xmin+1), dtype=bool)
        mask1[r1, c1] = True
        mask2[r2, c2] = True

        # get the union and intersect areas
        union_area = np.sum(np.logical_or(mask1, mask2))
        intersect_area = np.sum(np.logical_and(mask1, mask2))

        return intersect_area / union_area

    def smooth(self, window: int, spacing: Union[int, float]) -> bool:
        """Smooth trace in place.

        Malformed traces with too few points to smooth (e.g. "pixel dust"
        artifacts) are left untouched, and so are traces so small that
        smoothing would leave fewer points than a valid trace needs.

            Returns:
                (bool): True if the trace was smoothed, False if it was
                    skipped for having too few points or for being too small
        """

        smoothed = self.smoothedPoints(window, spacing)

        if smoothed is None:

            return False

        self.points = smoothed

        return True

    def smoothedPoints(
        self, window: int, spacing: Union[int, float]
    ) -> Optional[list]:
        """The points smoothing would give this trace. The trace is not changed.

        For a trace that a section holds: pass the result to
        Section.setTraceGeometry, which writes the trace and its row together.

            Returns:
                (list): the new points, or None for a trace that smoothing
                    skips; see `smooth`
        """

        if len(self.points) < 3:

            return None

        unsmoothed = Points(self.points, self.closed)

        smoothed = unsmoothed.interp_rolling_average(
            spacing, window, as_int=False
        )

        if not smoothed:

            return None

        if smoothed[0] == smoothed[-1]:

            smoothed = smoothed[:-1]

        # A trace smaller than the interpolation spacing comes back as one
        # or two points. Storing that would leave a closed trace with no
        # area, and it would be dropped on the next save. A closed trace
        # only a little larger, four or five spacings around, can come back as
        # three points: a thin triangle that no longer resembles the shape
        # that was drawn. Keep the original points in both cases and report
        # the trace as skipped. A closed trace drawn with three points may
        # still smooth to three.
        min_points = min(4, len(self.points)) if self.closed else 2

        if len(smoothed) < min_points:

            return None

        return smoothed

    @staticmethod
    def get_scale_bar():
        """Return a scale bar trace object."""

        ## Initialize trace
        scale_bar_trace = Trace("scale_bar", color=(0, 0, 0))

        ## Add attrs
        scale_bar_trace.points = [
            (0, 0), (0, 0.2), (2, 0.2), (2, 0)
        ]
        scale_bar_trace.fill_mode = ("solid", "always")

        return scale_bar_trace


def convertMode(arg):
    """Translate between Reconstruct and PyReconstruct fill modes."""
    if type(arg) is int:
        fill_mode = [None, None]
        if abs(arg) == 11:
            fill_mode = ("none", "none")
        else:
            if abs(arg) == 13:
                fill_mode[0] = "solid"
            elif abs(arg) == 9 or abs(arg) == 15:
                fill_mode[0] = "transparent"
            if arg < 0:
                fill_mode[1] = "unselected"
            else:
                fill_mode[1] = "selected"
        return tuple(fill_mode)
    elif type(arg) is tuple or type(arg) is list:
        if arg[0] == "none":
            mode = 11
        else:
            if arg[0] == "transparent":
                mode = 9
            else:
                # "solid", and the None style that the int branch above gives
                # any Reconstruct mode other than 9, 11, 13 and 15. The field
                # draws a None style at full opacity, so it goes out as solid.
                mode = 13
            # Reconstruct keeps the fill condition only as the sign of the
            # mode: positive fills a selected trace, negative an unselected
            # one. The sign matches TraceLayer.drawTrace, which fills a trace
            # only while it is unselected unless its condition is "selected"
            # or "always", so "none" goes out negative like "unselected".
            # "always" has no form of its own and goes out as selected.
            if arg[1] not in ("selected", "always"):
                mode *= -1
        return mode


def xmlColorChannel(c) -> float:
    """Return a 0-255 color channel as the 0-1 value a .ser stores.

    A .ser keeps palette and z-trace colors to three decimals, and the import
    reads a channel back as int(v * 255), which truncates. So c / 255 rounded
    to three places can come back one lower: 76 is 0.298, and 0.298 * 255 is
    75.99. This is the smallest three place value at or above c / 255. It is
    less than 0.001 above, so it reads back as c whether a reader truncates or
    rounds.
    """
    return math.ceil(c * 1000 / 255) / 1000


def getLegacyRadius(trace : Trace):
    """Get the legacy radius for a palette trace."""
    legacy_radii = {
        "circle": 6.324555320336759,
        "star": 5.656854249492381,
        "triangle": 7.333333,
        "cross": 9.899494936611665,
        "square": 14.485601376004034,
        "diamond": 7,
        "curved_arrow": 12.952950706944307,
        "plus": 12.649110640673518,
        "straight_arrow": 16.646921637347848
    }
    l = len(trace.points)
    if l == 3:
        trace_type = "triangle"
    elif l == 4:
        trace_type = "diamond"
    elif l == 7:
        trace_type = "straight_arrow"
    elif l == 8:
        trace_type = "circle"
    elif l == 10:
        trace_type = "square"
    elif l == 16:
        trace_type = "star"
    elif l == 12:
        # three possibilities for length 12
        x, y = trace.points[0]
        if x < 0 and y > 0:
            if abs(abs(x) - abs(y) < 1e-6):
                trace_type = "cross"
            else:
                trace_type = "plus"
        else:
            trace_type = "curved_arrow"
    else:
        return 8
    
    return legacy_radii[trace_type]
