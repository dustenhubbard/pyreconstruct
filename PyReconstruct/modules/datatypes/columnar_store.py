r"""A columnar store for one section's traces, behind the Qt-free core seam.

Phase 1 of the columnar-sections work. This module is a **parallel
representation of the traces, and it has readers but does not supply the saved
geometry**. Every loaded `Section` carries a `SectionColumns` as
`section._columns`, and `Trace`/`Contour`/`Section` are unchanged.
`self.contours` is still what gets saved: the contours give the saved
geometry, so no byte of any `.jser` changes, and with keyed rows on
`Section.getDict` takes the persisted trace ids from the store. `Section` also
reads the store to carry ids across a rebuild, to keep its trace-to-row map,
and for its drift and mutation checks. The
readers that build user-facing data are:

  * SVG export, `svg_conversion.py`, through `ContourView`;
  * `SeriesData.addOpenedSection`, for a section given as a `Section`, which
    passes `read_store=True` to `SeriesData.updateSection`, so the series pass
    reads its traces through `TraceView` and `SectionColumns.getCoordinates`.
    `SeriesData.refresh` and `Series.openJser` both go through it;
  * the trace layer, `backend/view/trace_layer.py`: `_rawBounds` reads each
    trace's bounds for the draw's culling and for hover (`findClosest`), and
    `_fieldPoints` reads the points it draws. `_rawBounds` caches the bounds
    for one store `generation`; `_fieldPoints` keeps no cache and reads the
    row map and coordinates on every draw. Both take a trace's own points
    when its row is missing or has another point count.

An open does not always build a store. Both first open and resume read most
sections as `SectionRows` (`section_rows.py`): raw rows measured straight into
the series data, with no `Section` and no `SectionColumns`. Only a section
with a row the store reads its own way is built as a `Section` there.

The `SeriesData.updateSection` calls that leave `read_store` at its default of
False read `self.contours` when they read traces at all; the ones in
`field_widget_4_data.py` pass no traces. The parity tests keep the layout, the
tracking and the identity plumbing argued against running code.

The drawing and hover readers read the store between saves. A trace edited
outside `Section` and not yet repaired with `Section.resyncColumnarStore` can
draw or hover from a stale row, and a later save does not change what was
read before it.

WHAT PARITY MEANS HERE, AND WHICH SIDE OF THE ROUNDING THIS SITS ON
-------------------------------------------------------------------
`Trace.getList` writes coordinates as `round(p[0], 7)`, while `trace.points`
in memory is unrounded. Every parity argument that compares a store against a
`getList` round-trip is therefore comparing two lossy things and can pass while
proving nothing.

**This store holds the unrounded in-memory float64 value.** It is on the
in-memory side of the rounding, not the serialized side, and the parity tests
are written against `trace.points` rather than against `trace.getList()`. A
consequence worth stating because it is easy to read the wrong way round: a
store built from a section and then materialized back is bit-identical to the
section, while a section written through `getList` and read back through
`fromList` is not.

LAYOUT, AND WHAT IS DELIBERATELY NOT DECIDED
--------------------------------------------
Attribute rows are **append-only** and a contour is a **per-contour index of row
numbers**, not a slice. That is the behavior-preserving shape: `addTrace` is an
append today and stays one, so nothing here performs a mid-array insert. Row
numbers are never reused; a removed row is tombstoned and its index retires with
it, which is what lets the index and any future op log refer to a row by number.
Within-contour order is preserved, because it is semantically significant:
`Contour.importTraces` walks `self[i]` against `other[i]` positionally and stops
at the first non-overlap, so a layout that reordered a contour would change
import behavior on real data.

BETWEEN-CONTOUR ORDER: TWO ENUMERATORS, AND WHY BOTH
-----------------------------------------------------
Within-contour order is the paragraph above. *Between*-contour order is a
second question and, until the ordering decision below, the store could only
answer it one way.

`contourNames()` answers in **canonical sorted order**, which is the order
`Section.getDict` writes a section file in and the order `Section.updateJSON`
canonicalizes a loaded one into. `Section.contours` -- the object model, a
plain `dict` -- answers in **insertion order**: the order the contour names
were first encountered. A freshly loaded section's two answers agree, because
the load path sorts. They diverge the moment a session creates an object whose
name does not sort last, which is one `addTrace` away, and the divergence is
user-visible for anything paint- or display-order-sensitive: a consumer flipped
onto `contourNames()` would silently repaint the section in a different order
from the one the object model would have given it.

That was measured against a real section, where it blocked the first attempt
to move a consumer (`svg_conversion.py`) onto the store, and **the answer, as
of 2026-08-06, is a second enumerator rather than a changed first one.**
`contourNames()` keeps its sorted contract -- it is the file's order
and callers may depend on it -- and `contourNamesInInsertionOrder()` answers
the other question. The two enumerate exactly the same names; only the order
differs.

THE INDEX'S KEY ORDER IS THE INSERTION ORDER, AND THAT IS NOW LOAD-BEARING
--------------------------------------------------------------------------
No second structure holds it. `_index` is a `dict`, its keys are the contour
names, and a `dict` preserves the order its keys were first inserted in -- the
same language guarantee `Section.contours` itself runs on. Every live mutation
path already kept the two in step, and it did so by accident of shape rather
than by design, which is worth stating because it is the reason the fix is
this small:

  * `appendRow` reaches the index through `setdefault`, so a name new to the
    store lands at the tail, exactly as `Section.addTrace`'s
    `self.contours[trace.name] = Contour(...)` does;
  * `removeRow` empties a name's row list and **does not delete the key**,
    exactly as `Section.removeTrace`'s `Contour.remove` leaves an empty
    `Contour` under its key -- so re-creating an object keeps its original
    position on both sides rather than moving it to the tail;
  * `forgetContour` deletes the key of an emptied name, as
    `Section.removeContour` deletes the contour, so re-creating that object
    puts it at the tail on both sides;
  * `setAttribute(row, "name", ...)` removes from the old key and
    `setdefault`s the new one, so a rename into a name the section has never
    held appends on both sides.

The one path that did **not** keep them in step was `fromSection`, which walked
`sorted(section.contours, key=str)` and therefore built every rebuilt store's
index in sorted key order regardless of what the section's own order was. That
mattered more than it sounds: every `save()` rebuilt the store, so a session's
insertion order was erased several times a second. `fromSection` now seeds the
index's keys from `section.contours` before it appends anything -- see the
method -- which fixes the key ORDER without moving a single row NUMBER.

The empty-name asymmetry that follows is deliberate and invisible: seeding
creates a key for a contour the section holds empty, which `fromSection` would
previously not have created at all. Both enumerators filter on `if rows`, so
neither reports it, and every other reader of the index (`rowsForContour`,
`materializeContours`, `removeRow`, `reorderContour`) already treats a missing
key and an empty one identically.

**Coordinates live in one array per trace.** The backing is
`SegmentedCoordinates` -- one `(n, 2)` float64 array per row, insert and delete
O(1), a row's array is its own, and nothing aliases. It is the pole that
preserves today's complexity on every path, and it is now the decided one
rather than a default: the open question (one array per section
versus one per trace) was settled after the paired undo-snapshot measurement
found the per-section `PackedCoordinates` backing 0.32% dearer on the workload
it was hypothesized to win (its per-row header amortization needs several rows
per store, and ~90% of undo snapshots hold one), and after the open-pass
profile split (geometry 68%, construction 15.4%) came in on the per-trace
side. The losing backing was deleted rather than kept as an option, since
carrying it was unreleased scope, and the
store stays layout-blind behind the same five-method backing interface
(`append` / `get` / `set` / `release` / `freeze`), so a future whole-section
layout, if a measurement ever earns one, arrives as a new backing rather than a
rewrite. The interface was six methods until `totalPoints` went with the class
that consumed it: `PackedCoordinates.deadPoints` was its only call site
anywhere in the tree, and applying the unreleased-scope principle to one and
not the other would have been inconsistent.

Coordinates are **float64**, not float32. float32 carries about 7 significant
decimal digits in total while `getList` promises 7 decimal *places*, so a
coordinate with more than one digit before the point cannot survive the round
trip, and the dtype would become format-adjacent.

Attribute strings are **not interned**. Object names are already shared per
section today, because `Section.__init__` passes one dict key object to every
`Trace.fromList` in a contour, so interning names would buy approximately
nothing over the status quo; and the distinct-name and distinct-tag counts that
would justify a table for tags do not exist yet. `name` and `tags` therefore stay
Python objects in object-dtype columns.

Two attribute columns are numeric anyway, and one of them needs a fallback:

* `color` is a `uint8` `(rows, 3)` array.
* `fill_mode` is a `uint8` code over `FILL_MODE_CODES`, the nine pairs
  `convertMode` produces. A `.jser` can carry a pair outside that vocabulary,
  because `Trace.fromList` assigns `fill_mode` verbatim from the file, so an
  unknown pair goes into `_fill_mode_overflow` under its row number instead of
  raising a `KeyError` on open. Nothing is lost and nothing throws.

THE GENERATION COUNTER IS AN ADDITION, NOT A REPLACEMENT
--------------------------------------------------------
`Section.added_traces` / `removed_traces` / `modified_contours` have five
distinct consumer roles and four of them need **which names changed**, not
whether anything changed: the table manager's `updateObjects`, `series_data`,
dirty/save detection, `gui/table/section.py`'s `updateObjects` call, and
`SectionStates.addState`, which uses `section.getAllModifiedNames()` as the
**scope of the undo snapshot**. A scalar cannot answer any of those. So this
store carries the counter *beside* equivalent name tracking, and
`getAllModifiedNames()` is reproduced with the same contract.

The counter's lifetime is the part that is easy to get wrong, and getting it
wrong reproduces an existing bug in a new costume. The current stale-render
family exists because two mechanisms have different lifetimes: the tracking
lists, which the table manager empties through `clearTracking()`, and the render
cache, which does not know that happened. So:

**`clearTracking()` empties the name sets and does NOT touch the counter.** The
counter is monotonic and is never reset by anything. A cache stores the value it
was built at and compares.

A transform change bumps the counter, through `noteTransformChange()`. This is
not optional: an alignment change rewrites every trace's rendered geometry while
every section file stays byte-identical, and a generation counter that did not
move on it would reproduce a measured bug class in a new place.

MUTATION ENTRY POINTS
---------------------
Enumerated here so that an operation log can be attached at these points later
without a second call-site sweep. There are seven, and they are the only methods
that bump the generation:

    appendRow(...)              a trace enters the section
    removeRow(row)              a trace leaves it
    setCoordinates(row, points) its geometry is replaced
    setAttribute(row, ...)      one of its scalar attributes is replaced
    setTags(row, tags)          its tag set is replaced
    reorderContour(name, rows)  one contour's rows are put in a new order
    noteTransformChange()       the section's alignment moved

The seventh is the newest and is the only one that changes **no row at all**.
It exists because the order it rearranges was already rearrangeable, and by an
accident rather than by a decision: `setAttribute(row, "name", ...)` appends the
row at the end of its destination contour, so renaming a row away to a scratch
name and back is a move-to-end primitive, and n-1 of those realize any
permutation with no row renumbered, no row tombstoned and no held `TraceView`
invalidated. What that round trip could not do is stay quiet: the scratch name
landed in `_modified_contours` and came back out of `getAllModifiedNames()`,
which is the scope of an undo snapshot and, since the dual write went always-on,
is read in production. `reorderContour` is the same capability expressed
directly, so the tracking sets see one real contour name and nothing else.

IDENTITY, AND THE TWO CARRY RULES THAT ARE NOT IMPLEMENTED
----------------------------------------------------------
Each row has an `id` column, **in memory only**. The issuer is injected rather
than imported, so this module has no opinion about how an id is minted:
`datatypes/trace_id.py` is the intended production issuer (a frozen `tid-v1`
derivation for traces that already exist, opaque 64-bit random ids from a
series-global index for traces created afterward), and a test can pass a
deterministic stub instead.

The carry rules are implemented as two store operations, deliberately named for
the question they answer rather than for the object-model method they correspond
to, because no object-model method is being changed:

* `copyRow(row)` **keeps** the id. This is the `editTraceAttributes` shape --
  remove, copy, mutate an attribute, add -- and it is the operation that would
  make such an edit come out the same trace.
* `duplicateRow(row)` **issues** a new id. This is the duplicate-object and
  copy-traces-to-sections shape: a new annotation that happens to start as a
  copy of an old one.

**Neither has a production caller outside this module, and that is not a
footnote.** The primitives were built and never connected:
`git grep -n "copyRow(\|duplicateRow(" -- 'PyReconstruct/*.py'` finds every hit
in this file. `Section.editTraceAttributes` does `removeTrace` /
`Trace.copy()` / mutate / `addTrace`, and `addTrace` reaches
`_dualWriteAppend`, which calls `appendRow` with **no `trace_id=` and no
`foreign_id=`** -- the "nothing is passed, so mint one" arm of the three below.
`copyRow` is never on that path. So on the shipped build an attribute edit and
a rename each **re-identify** the trace, in memory, with no save anywhere near
it: the opposite of what an implemented `copyRow` would do. That was measured
rather than reasoned about, and it is pinned as the code behaves rather than as
this design reads, by
`tests/test_trace_id_stability_harness.py::test_an_attribute_edit_moves_the_id_because_copyrow_is_not_wired`,
its rename twin, and `::test_the_carry_primitives_have_no_production_caller` --
the three that go red together the day the wiring lands.

The paragraph below is why the primitives are shaped the way they are, and it
holds whenever they are wired; it is not a description of what the application
does today.

`copy()` keeping and `duplicate()` issuing is the asymmetry that matters: a
missed duplication site under this arrangement produces a **collision**, which
an issuer's index can refuse and report, while the alternative (drop on copy,
re-attach explicitly) makes a missed site produce a trace with **no** id, which a
merge cannot place and nothing detects.

THE THREE WAYS A ROW ACQUIRES AN ID, AND WHY THEY ARE THREE
------------------------------------------------------------
`appendRow` takes two mutually exclusive id parameters rather than one, and the
distinction between them is the whole of how ids survive a rebuild and an
import. An id can arrive from three
places, and conflating any two of them is a bug that looks like working code:

* **nothing is passed** -- the row is a new annotation. The injected issuer
  mints one (`issue()`), which registers it in the issuer's index on the way
  out. No issuer means no id, which happens only in tests (a hand-assembled
  store, or a section whose stand-in series has no issuer): every `Section`
  built from a file injects its series' issuer.
* **`trace_id=` -- this series already owns this id.** It is carried verbatim
  and the issuer is not consulted, because consulting it would be asking
  whether an id the issuer itself handed out is free, and the answer is
  always no. Two callers are in this case: `copyRow`, where a remove/copy/
  mutate/add attribute edit must come out the same annotation, and
  `fromSection`'s `carried_ids`, where a rebuild re-appends a trace the
  outgoing store already held a row for. **Running either through `adopt()`
  would report a clash against itself** -- the id is in `_taken` precisely
  because this series put it there -- and a spurious clash report is worse
  than no report, because it trains a reader to ignore the real ones.
* **`foreign_id=` -- this id came from outside this series.** Another series'
  store, most sharply a sibling series that derived the identical id from a
  shared ancestor file. This one goes through `TraceIDIssuer.adopt(id, name)`,
  which is the operation `trace_id.py` documents for exactly this ("an id that
  arrived from a file or from another series") and which had no production
  caller before `foreign_id=` existed.

`trace_id.py`'s recorded collision policy is "at load and at merge -- detect
and report by name, never silently adopt and never silently reissue", and
until `foreign_id=` existed, `_resolveID` did the first of the two forbidden
things: it accepted a carried id verbatim, unregistered, so the issuer's index
could later hand the same id out again. `foreign_id=` closes that. What
`adopt()` cannot do is resolve the clash it detects -- it returns `False` and
stops -- so the store must decide, and **the rule is: issue a fresh local id
for the clashing row
only, and report it.** That is
technically a reissue, which the policy names as forbidden; the policy forbids
*silent* reissuing, and this one is reported through both channels below, so it
satisfies the policy's intent rather than its letter. The three rejected
answers and why: raising turns
a merge conflict into a mid-import exception, against the grain of an import
path that flags conflicts and continues; keeping the duplicate leaves two live
rows sharing one identity; storing `None` produces the trace this module's own
docstring calls the worse failure, one a merge cannot place and nothing
detects.

**A reissue is reported twice, on purpose.** `foreign_id_reissues` is the
complete machine-readable record, for a caller that wants to tell the user in
its own vocabulary; and each reissue also prints to stderr, capped at
`FOREIGN_ID_REPORT_LIMIT`. The print is not redundant with the record, and
`issuer.collisions` is the evidence: it has been the designed by-name clash
channel from the start and has had **zero readers** in the application for
its entire life. A record nobody reads is the silent case the policy forbids, so the
non-silence cannot be left to a future caller remembering to look. The cap
follows the save-time drift report's (`section.DRIFT_REPORT_LIMIT`) and exists
for the same reason: the report lands in
the per-user log file through the stdout/stderr tee, that file rotates at 2 MB,
and a common-ancestor merge clashes on every non-overlapping trace rather than
on a rare one -- so an uncapped report would evict the history somebody opened
the log to read.

THE ONE VIEW IN THIS MODULE, AND WHAT IT DELIBERATELY IS NOT
------------------------------------------------------------
`TraceView` reads and writes one row through a `Trace`-shaped surface: the
eight fields `Trace.__init__` assigns, each getter a direct call into the row
readers above and each setter a direct call into one of the three per-row
mutation entry points listed under MUTATION ENTRY POINTS. It adds no entry
point of its own, so the counter, the modified-name tracking and the rename
reindex all happen exactly once, in the store, on the path they already took.

It is **not** a cached, identity-stable shim. It has no identity map and
no invalidation, because whether a shim should cache is still open and a view
that quietly cached would answer it by accident. The write path does not change
that: a view still holds no value, so a write through one view is visible to
every other view of the row on the next read, with nothing to invalidate.

It lives here, beside the store, rather than in a module of its own so that it
carries no import of anything and stays inside the graph
`test_datatypes_import_graph_is_qt_free` proves Qt-free -- which a module
nothing imports would sit outside of, the gap `trace_id.py`'s export note
records. Two readers use it: SVG export, through `ContourView`, and the
series-open pass in `series_data.py`, which reads one row at a time.

**Two rows of the carry table are not implemented, on purpose.** Split-object
traces, where one drawn geometry is redistributed under new `_{n}` names, and
palette traces, which are templates rather than annotations and may want no id at
all, are semantics rather than mechanics. They are left undecided, and
`copyRow` / `duplicateRow` do not cover them: a caller reaching for either case
finds nothing here rather than an invented answer.
"""

import operator
import sys
import weakref
from itertools import chain

import numpy as np

from .contour import Contour
from .lazy_points import LazyPoints
from .trace import Trace, normalizeObjectName


## How many foreign-id clashes are printed for one store before the rest are
## left to `foreign_id_reissues` alone. Matches `section.DRIFT_REPORT_LIMIT`
## and exists for the same reason: the report is teed into a per-user log file
## that rotates at 2 MB, and a common-ancestor merge clashes on every
## non-overlapping trace, so an uncapped report evicts the log it is written
## to. The RECORD is never capped -- only the printing is.
FOREIGN_ID_REPORT_LIMIT = 20


## The nine `fill_mode` pairs `convertMode` produces, frozen as a code table so
## the column can be a `uint8`. A pair outside this table is not an error: see
## `_fill_mode_overflow` and the module docstring.
FILL_MODE_STYLES = ("none", "solid", "transparent")
FILL_MODE_CONDITIONS = ("none", "selected", "unselected")
FILL_MODE_CODES = {
    (style, condition): i * len(FILL_MODE_CONDITIONS) + j
    for i, style in enumerate(FILL_MODE_STYLES)
    for j, condition in enumerate(FILL_MODE_CONDITIONS)
}
FILL_MODE_BY_CODE = {code: pair for pair, code in FILL_MODE_CODES.items()}

## The code a row carries when its `fill_mode` is not in the table above. The
## pair itself is kept in `_fill_mode_overflow`.
FILL_MODE_OVERFLOW = 255

## The scalar attributes a row holds, in the order `Trace.getList` writes them.
## `locked` is deliberately absent: it is not a `Trace` attribute at all but a
## per-object-name series attribute read as `series.getAttr(name, "locked")`, so a
## column here would be a denormalized copy of series state with no source of
## truth. `negative` is deliberately present: it is a real per-trace attribute
## and is serialized, so a column set without it could not round-trip a file.
BOOL_ATTRIBUTES = ("closed", "negative", "hidden")


class SegmentedCoordinates():
    """One `(n, 2)` float64 array per row.

    Insert and delete are O(1) and a row's coordinates are its own, so nothing
    aliases and no caller can write into another row's memory. This is the
    decided backing; the module docstring records how it was decided and what
    interface a future alternative would have to satisfy.
    """

    def __init__(self):
        self._arrays = []

    def __len__(self):
        return len(self._arrays)

    def append(self, points) -> int:
        """Store a new row's coordinates and return its row number."""
        self._arrays.append(_asCoordinateArray(points))
        return len(self._arrays) - 1

    def get(self, row: int) -> np.ndarray:
        """The row's `(n, 2)` float64 array. A view, not a copy."""
        array = self._arrays[row]
        if array is None:
            raise IndexError(f"row {row} has been removed")
        return array

    def set(self, row: int, points):
        """Replace the row's coordinates, at any length."""
        if self._arrays[row] is None:
            raise IndexError(f"row {row} has been removed")
        self._arrays[row] = _asCoordinateArray(points)

    def release(self, row: int):
        """Drop the row's coordinates. The row number is not reused."""
        self._arrays[row] = None

    def freeze(self):
        """Nothing to release: each row's array is allocated at its exact size."""
        return


def _asCoordinateArray(points) -> np.ndarray:
    """Coerce a point sequence to a fresh `(n, 2)` float64 array.

    float64 and not `float`, explicitly, so the dtype is a decision in the source
    rather than a platform default. An empty sequence gives a `(0, 2)` array
    rather than a `(0,)` one, so every row has the same shape contract.

    **Always a copy**, including when the input is already a float64 array. That
    costs a copy on every write and removes an entire failure class: `np.asarray`
    of an array returns the same memory, so a row copied from another row would
    share its coordinates, and a later in-place write to one would silently
    change the other. Silent aliasing between two owners of the same points is a
    data-loss shape, not a performance shape, so the copy is not negotiable here.

    A list of tuple or list pairs (a trace's own points, which every save's
    rebuild reads) is read as one flat list of numbers: numpy converts each
    value just as it does inside the pairs, but skips working out the shape of
    every pair, about 1.5 times faster on DW09. A flat result that is not one
    number per coordinate (a value that is itself a sequence) goes through
    `np.array` over the pairs as before, and so does any failure, so a bad
    point is refused exactly as it was.
    """
    if type(points) is LazyPoints:
        array = points.loadedArray()
        if array is not None:
            return array.copy()
    if isinstance(points, list) and points:
        try:
            if (set(map(type, points)) <= {tuple, list}
                    and set(map(len, points)) == {2}):
                array = np.array(
                    list(chain.from_iterable(points)), dtype=np.float64
                )
                if array.shape == (2 * len(points),):
                    array.shape = (len(points), 2)
                    return array
        except Exception:
            pass
    array = np.array(points, dtype=np.float64)
    if array.size == 0:
        return np.empty((0, 2), dtype=np.float64)
    if array.ndim != 2 or array.shape[1] != 2:
        raise ValueError(
            f"coordinates must be a sequence of (x, y) pairs, got shape "
            f"{array.shape}"
        )
    return array


# trace -> (its points as they were, their (n, 2) array, whether the points
# were found to be tuples of numbers), see _traceCoordinates
_HELD_COORDINATES : "weakref.WeakKeyDictionary[Trace, tuple]" = (
    weakref.WeakKeyDictionary()
)


def _traceCoordinates(trace, carried=None) -> "np.ndarray | list":
    """A trace's points as an `(n, 2)` float64 array, reused while they are
    the same point objects.

    A save can rebuild the section's store from its traces, and once a series
    has an edit every section change saves the section it leaves, and the B
    section if one is open. Most of their traces have not changed since the
    store was last built; converting their points is most of a rebuild. The
    array is kept beside the point objects it came from and used again only
    when the trace's points list holds the very same objects in the same
    order, and every one is a tuple whose values are floats or ints: such a
    tuple cannot change, so the same objects give the
    same array. A list with any other object, a moved or replaced point
    included, is converted again. The types are checked at the first reuse
    rather than when the array is kept, which a section load does for every
    trace: an object's type does not change, so the check holds just the same,
    and paging with no edit, which never saves, does not pay for it. The kept
    array is read-only; the caller must copy it, as `appendRow` does.

        Params:
            trace (Trace): the trace
            carried (np.ndarray): a new array known to hold the trace's points
                (`coordinatesFromRow` over the lists they were read from), or
                None. It is kept as it is, so the caller must not use it again.
        Returns:
            (np.ndarray): the trace's coordinates, or its points themselves
                when they are not a list (for `appendRow` to convert or refuse)
    """
    points = trace.points
    if type(points) is LazyPoints:
        ## Points as loaded hold the array the load read from the file's own
        ## lists; it is theirs until their first change (`lazy_points.py`),
        ## so nothing is kept here for them.
        array = points.loadedArray()
        if array is not None:
            _HELD_COORDINATES.pop(trace, None)
            return array
    kept = _HELD_COORDINATES.get(trace)
    if kept is not None:
        source, array, checked = kept
        if len(source) == len(points) and all(map(operator.is_, source, points)):
            if checked:
                return array
            if (set(map(type, source)) == {tuple}
                    and set(map(type, chain.from_iterable(source))) <= {float, int}):
                _HELD_COORDINATES[trace] = (source, array, True)
                return array
    if not isinstance(points, list) or not points:
        _HELD_COORDINATES.pop(trace, None)
        return points if carried is None else carried
    array = _asCoordinateArray(points) if carried is None else carried
    array.flags.writeable = False
    _HELD_COORDINATES[trace] = (tuple(points), array, False)
    return array


def heldCoordinates(trace) -> "np.ndarray | None":
    """The read-only array `_traceCoordinates` last gave for a trace, or None.

    Only for a caller that knows the points have not changed since then.
    """
    if type(trace.points) is LazyPoints:
        array = trace.points.loadedArray()
        if array is not None:
            return array
    kept = _HELD_COORDINATES.get(trace)
    return None if kept is None else kept[1]


def coordinatesFromRow(x, y):
    """A stored row's x and y lists as an `(n, 2)` float64 array, or None.

    The same values `_asCoordinateArray(list(zip(x, y)))` gives, without
    building a tuple per point: numpy reads a flat list of numbers about four
    times faster than a list of pairs. `Section.__init__` uses it so that a
    loaded section's store is filled from the file's own lists rather than from
    the traces' point lists.

    None when an axis is not a list, when the two lists differ in length
    (`zip` would cut the longer one), or when numpy cannot convert a value. The
    caller then uses the trace's points, so a defective row is read, or fails,
    exactly as before. The list check matters: numpy reads a string axis such
    as `"123"` as one number for the whole column, where `zip` reads it one
    character at a time.

        Params:
            x (list): the row's x coordinates
            y (list): the row's y coordinates
        Returns:
            (np.ndarray): a new `(n, 2)` float64 array, or None
    """
    if type(x) is not list or type(y) is not list:
        return None
    try:
        if len(x) != len(y):
            return None
        array = np.empty((len(x), 2), dtype=np.float64)
        array[:, 0] = x
        array[:, 1] = y
    except (TypeError, ValueError, OverflowError):
        return None
    return array


class _NumericColumn():
    """One attribute column, grown by amortized doubling.

    `np.append` and `np.vstack` reallocate and copy the whole column on every
    call, so building a store row by row through either is O(rows**2) in the
    section's trace count. That is invisible on a small fixture and quadratic on
    a real autoseg section, which is the shape of defect a parity test on a
    200-trace series would never show. Capacity doubles instead.
    """

    INITIAL_CAPACITY = 64

    def __init__(self, dtype, width=None):
        self._width = width
        shape = (self.INITIAL_CAPACITY,) if width is None else (self.INITIAL_CAPACITY, width)
        self._array = np.empty(shape, dtype=dtype)
        self._used = 0

    def __len__(self):
        return self._used

    def append(self, value):
        if self._used == len(self._array):
            shape = list(self._array.shape)
            shape[0] = max(self.INITIAL_CAPACITY, shape[0] * 2)
            grown = np.empty(tuple(shape), dtype=self._array.dtype)
            grown[:self._used] = self._array[:self._used]
            self._array = grown
        self._array[self._used] = value
        self._used += 1

    def __getitem__(self, row):
        if not 0 <= row < self._used:
            raise IndexError(f"row {row} is outside the column")
        return self._array[row]

    def __setitem__(self, row, value):
        if not 0 <= row < self._used:
            raise IndexError(f"row {row} is outside the column")
        self._array[row] = value

    @property
    def values(self) -> np.ndarray:
        """The live prefix of the column. A view, so the capacity slack behind
        `_used` is never visible to a caller."""
        return self._array[:self._used]

    def freeze(self):
        """Release the growth slack. See `SectionColumns.freeze`."""
        if self._used != len(self._array):
            self._array = self._array[:self._used].copy()


class SectionColumns():
    """One section's traces as append-only rows with a per-contour index.

    Read the module docstring first: the layout decision and how it was made,
    what parity means, and why the generation counter sits beside the name
    tracking rather than replacing it.
    """

    ## The object-dtype columns and the index, declared here rather than as
    ## annotated assignments in `__init__`. The reason is convention, not speed:
    ## none of the six has per-instance default logic for a type to hang off, so
    ## declaring them together puts the shape of a row in one block instead of
    ## scattering it down the constructor.
    ##
    ## An earlier version of this comment said the inline form pays an
    ## annotation evaluation on every instantiation and put a percentage on it.
    ## That was wrong. PEP 526 evaluates a complex-target annotation only in
    ## module or class scope, so `self.x : T = v` inside `__init__` never
    ## evaluates `T`; the two forms measure the same `SectionColumns(...)` cost.
    ## See `Trace.fill_mode` in `trace.py` for the same note.
    ##
    ## `_fill_mode_overflow` is deliberately not `dict[int, tuple[str, str]]`:
    ## the reason it exists is that the pair came out of a `.jser` unvalidated,
    ## so naming its element type would claim a check nothing performs.
    ## `_ids` is `None` where the store has no issuer, which happens only in
    ## tests; `TraceIDIssuer.issue` returns `str`.
    _names : list[str]
    _fill_mode_overflow : dict[int, tuple]
    _tags : list[frozenset[str]]
    _ids : list[str | None]
    _live : list[bool]
    _index : dict[str, list[int]]

    def __init__(self, section_number: int, coordinates=None, id_issuer=None,
                 generation: int = 0):
        """Create an empty store for one section.

            Params:
                section_number (int): the section these rows sit on
                coordinates: the coordinate backing. Defaults to
                    `SegmentedCoordinates`, the decided backing; anything
                    satisfying the same five-method interface may be injected.
                id_issuer: anything with an `issue()` returning a fresh id.
                    `datatypes/trace_id.TraceIDIssuer` is the production
                    issuer, and every `Section` built from a file
                    injects its series' own. `None` means rows carry no id,
                    which happens only in tests.
                    An `adopt(id, name) -> bool` is required as well, but ONLY
                    of an issuer whose store is passed a `foreign_id`; the
                    duck type widens for the callers that use the new feature
                    and not for the rest, which is why the parity suite's
                    `issue`-only `StubIssuer` is still a valid stand-in.
                generation (int): the count this store's monotonic generation
                    resumes from. Defaults to 0, a store with no history. The
                    one caller that passes anything else is
                    `Section._rebuildColumnarStore`, which throws a store away
                    and builds a replacement -- an undo, a redo, an import, an
                    object deletion. The counter is documented above as
                    monotonic and never reset by anything, and a replacement
                    restarting at 0 would hand every cache a generation below
                    the one it already holds, so every cache would conclude it
                    was current: the stale-render bug class the counter exists
                    to prevent, arriving through the repair rather than the
                    fault. Under the test-only gate nothing rebuilt a store
                    outside a test and nothing read the counter at all, so this
                    could not bite; always-on plus a consumer makes it live.
        """
        self.section_number = section_number
        self._coordinates = coordinates if coordinates is not None else SegmentedCoordinates()
        self._id_issuer = id_issuer

        self._names = []
        self._colors = _NumericColumn(np.uint8, width=3)
        self._bools = {name: _NumericColumn(bool) for name in BOOL_ATTRIBUTES}
        self._fill_modes = _NumericColumn(np.uint8)
        ## row -> the pair the file carried, for a pair outside FILL_MODE_CODES.
        self._fill_mode_overflow = {}
        self._tags = []
        self._ids = []
        self._live = []
        self._live_count = 0
        ## Every foreign id this store refused and replaced. See the module
        ## docstring: complete and uncapped, unlike the printed report.
        self._foreign_id_reissues = []

        ## The per-contour index: name -> [row, ...] in within-contour order.
        ## Its KEY order is the between-contour insertion order, and that is a
        ## contract rather than an artifact -- `contourNamesInInsertionOrder`
        ## reads it and nothing else holds it. See the module docstring.
        self._index = {}

        self._generation = generation
        self.clearTracking()

    # --- construction from the object model ---------------------------------

    @classmethod
    def fromSection(cls, section, coordinates=None, id_issuer=None,
                    generation: int = 0, carried_ids=None,
                    carried_coordinates=None):
        """Build a store from a `Section`, in the section's own contour order.

        Duck-typed on `.n` and `.contours` rather than importing `Section`, which
        keeps this module out of that import cycle and lets a test hand over a
        stand-in. Contours are walked in `sorted(..., key=str)`, the canonical
        order `Section.getDict` writes, and each contour's traces in their own
        list order, which is semantically significant.

        THE ROWS ARE APPENDED SORTED; THE INDEX'S KEYS ARE SEEDED UNSORTED
        ------------------------------------------------------------------
        Those are two different orders and this method now sets both, because
        the store answers two different questions with them.

        The append walk stays `sorted(..., key=str)`. Row numbers come out of
        that walk, `Section._rebuildColumnarStore` correlates every `Trace` to
        a row through it, and the store's own arity check reads it back -- so
        changing it would renumber every row on every section at every save to
        buy an ordering that does not need renumbering at all.

        What does need to change is the index's KEY order, which is the only
        place between-contour order lives (module docstring). Sorting the
        append walk sorted the keys with it, so every rebuild -- and that
        included every `save()` -- threw away the section's own contour order
        and replaced it with the file's. Seeding the keys from
        `section.contours` first, in the section's order, and then appending in
        sorted order gives both: `setdefault` in `appendRow` finds every key
        already present and appends to it rather than creating it, so the seed
        order survives the walk and not one row number moves.

        Seeded through `normalizeObjectName`, which is what `appendRow` writes
        its keys through. Without it a section key that has not been normalized
        would seed a phantom key the rows never land in, and the row-carrying
        key would then be created by the walk in sorted position -- the exact
        divergence the seeding exists to remove, reintroduced on the names most
        likely to be mishandled elsewhere.

        THIS METHOD IS EVERY REBUILD, WHICH IS WHY IT CARRIES IDS
        ---------------------------------------------------------
        It used to append every row with no id at all, so the issuer minted
        a fresh one for each -- and since `Section.resyncColumnarStore` reaches
        this from fourteen call sites and `save()` rebuilds the store on every
        save, an id was re-minted for every trace on a section several
        times a second. An id is a birth certificate: re-minting one turns "the
        same trace, edited" into "a different trace" to anything that later
        merges, which is the one property `trace_id.py` says a merge cannot
        lose. It also leaked the outgoing id into the issuer's taken-set, so a
        long session's index filled with ids no row held. (A save now leaves
        the rebuild out when it can tell that the store is right without one,
        `Section._checkFewRows`.)

        `carried_ids` is how a caller says which traces already have one. It is
        keyed on the `Trace` OBJECT, not on a name or a row number, because
        that is the only stable correlation available: `Trace` carries no id
        attribute of its own, so the id lives in the outgoing store and is tied
        to the trace through the outgoing row map. `Trace` defines neither
        `__eq__` nor `__hash__`, so the dict is an identity map, the same
        identity `Section._column_rows` already runs on.

            Params:
                section: anything with `.n` and `.contours` (name -> iterable of
                    traces)
                generation (int): forwarded to `__init__`; see the note there on
                    why a rebuilt store must not restart the counter at 0
                carried_ids (dict): `{Trace: id}` for traces that already hold
                    an id THIS series issued. A trace absent from it is a trace
                    with no id yet -- genuinely new, or arriving from an import
                    -- and the issuer mints one. These are carried verbatim and
                    are deliberately NOT run through `adopt()`; see the module
                    docstring on why re-adopting an id the issuer itself handed
                    out reports a clash against itself.
                carried_coordinates (dict): `{Trace: (n, 2) array}` for traces
                    whose coordinates were already read into an array, as
                    `Section.__init__` does from the file's rows
                    (`coordinatesFromRow`). The array must hold the trace's
                    points; it is copied in, as any row's coordinates are, and
                    kept for the next build (`_traceCoordinates`), so the
                    caller must not use it again. A trace absent from it is
                    read from its points.
            Returns:
                (SectionColumns): a store holding every trace of the section
        """
        store = cls(section.n, coordinates=coordinates, id_issuer=id_issuer,
                    generation=generation)
        ## Before the first row: fix the index's key order to the section's own
        ## contour order. See this method's docstring for why this is separate
        ## from, and does not disturb, the sorted append walk below.
        store._seedContourOrder(section.contours)
        ## One carried id can be spent once, and `spent` holds the ID rather
        ## than the trace it came from, because the id is what must not be
        ## handed out twice. Two ways one id reaches two rows: a `Trace` object
        ## sitting in two contour lists at once, so an identity map is looked up
        ## twice; or two DISTINCT traces mapped to the same id in `carried_ids`,
        ## which a map keyed on trace identity cannot see at all. Both end in
        ## two live rows sharing one id -- precisely the duplicate this whole
        ## change exists to prevent, arriving through the fix rather than the
        ## fault, and invisible to the issuer because a carried id is never
        ## offered to `adopt()`. The second row falls through to the issuer
        ## instead. (`None in spent` is False, so the `is not None` test is
        ## needed only before adding.)
        spent = set()
        for name in sorted(section.contours, key=str):
            for trace in section.contours[name]:
                trace_id = None
                if carried_ids is not None:
                    trace_id = carried_ids.get(trace)
                    if trace_id in spent:
                        trace_id = None
                    elif trace_id is not None:
                        spent.add(trace_id)
                carried = None
                if carried_coordinates is not None:
                    carried = carried_coordinates.get(trace)
                store.appendRow(
                    name=trace.name,
                    points=_traceCoordinates(trace, carried),
                    color=trace.color,
                    closed=trace.closed,
                    negative=trace.negative,
                    hidden=trace.hidden,
                    fill_mode=trace.fill_mode,
                    tags=trace.tags,
                    trace_id=trace_id,
                )
        store.clearTracking()
        return store

    # --- reading ------------------------------------------------------------

    def __len__(self):
        """The number of live rows."""
        return self._live_count

    @property
    def generation(self) -> int:
        """Monotonic, bumped by every mutation, never reset by anything."""
        return self._generation

    @property
    def rowCount(self) -> int:
        """Rows ever appended, live or tombstoned. Row numbers are never reused,
        so this is also the next row number."""
        return len(self._live)

    def isLive(self, row: int) -> bool:
        return bool(self._live[row])

    def contourNames(self) -> list:
        """Live contour names, in canonical sorted order.

        The order `Section.getDict` writes a section file in. **Not** the order
        `Section.contours` iterates in once a session has created an object;
        `contourNamesInInsertionOrder` is that one, and the module docstring
        says which question each answers.
        """
        return sorted(
            (name for name, rows in self._index.items() if rows), key=str
        )

    def contourNamesInInsertionOrder(self) -> list:
        """Live contour names, in the order `Section.contours` iterates them.

        The same names `contourNames()` returns -- exactly, as a set -- in the
        order the contours were first created rather than sorted. This is the
        enumerator for a consumer whose output depends on the order contours
        come out in: paint order, display order, anything positional. Reading
        `contourNames()` for those would repaint a section in a different order
        from the one the object model gives it as soon as a session creates an
        object whose name does not sort last.

        It reads the index's key order and holds nothing of its own; the module
        docstring is where that invariant is stated and where the mutation
        paths that maintain it are enumerated.

        A contour the section holds but has emptied is absent, exactly as it is
        from `contourNames()`. `Section.contours` keeps such a key -- an empty
        `Contour` -- so this is a subsequence of `list(section.contours)` rather
        than an equal list whenever a section holds an emptied contour. The two
        enumerators agreeing on membership is worth more here than either
        agreeing with the object model on a contour with nothing to paint.
        """
        return [name for name, rows in self._index.items() if rows]

    def rowsForContour(self, name: str) -> list:
        """The contour's row numbers, in within-contour order."""
        return list(self._index.get(normalizeObjectName(name), ()))

    def getName(self, row: int) -> str:
        return self._names[row]

    def getCoordinates(self, row: int) -> np.ndarray:
        """The row's `(n, 2)` float64 array of unrounded in-memory coordinates."""
        self._requireLive(row)
        return self._coordinates.get(row)

    def getPoints(self, row: int) -> list:
        """The row's coordinates as a list of `(x, y)` float tuples.

        The shape `Trace.points` has, so a caller comparing against the object
        model does not have to know the store holds an array.
        """
        return [(float(x), float(y)) for x, y in self.getCoordinates(row)]

    def getColor(self, row: int) -> list:
        """The row's color as a 3-element list of `int`.

        A list of `int` and not a tuple of `numpy.uint8`, deliberately: a
        file-loaded trace's `color` is a `list` of `int` (`Trace.fromList`
        assigns it verbatim from parsed JSON), and a `numpy` scalar is not
        JSON-serializable, so a tuple of `uint8` reaching `getList` would break a
        save.
        """
        self._requireLive(row)
        return [int(v) for v in self._colors[row]]

    def getFlag(self, row: int, attribute: str) -> bool:
        """One of `closed`, `negative`, `hidden`, as a Python `bool`.

        A Python `bool` and not a `numpy.bool_`: `numpy.bool_` compares equal but
        is not JSON-serializable, so one reaching `Trace.getList` would fail at
        `json.dump` rather than at the assignment.
        """
        self._requireLive(row)
        return bool(self._bools[attribute][row])

    def getFillMode(self, row: int) -> list:
        """The row's `fill_mode` as a 2-element list of `str`.

        A list, matching what a file-loaded trace carries: `Section.updateJSON`
        writes `["none", "none"]` and `Trace.fromList` assigns it verbatim.
        """
        self._requireLive(row)
        code = int(self._fill_modes[row])
        if code == FILL_MODE_OVERFLOW:
            return list(self._fill_mode_overflow[row])
        return list(FILL_MODE_BY_CODE[code])

    def getTags(self, row: int) -> set:
        """A fresh `set` of the row's tags.

        Fresh rather than the stored object, so nothing can mutate the column
        through a value it was handed. The column holds a `frozenset`.
        """
        self._requireLive(row)
        return set(self._tags[row])

    def getID(self, row: int):
        """The row's id, or `None` if the store was built without an issuer."""
        return self._ids[row]

    @property
    def id_issuer(self):
        """The injected issuer, or `None`.

        Public so that a rebuild can hand the replacement store the SAME
        issuer rather than reaching into a private attribute. That matters
        more than it reads: the issuer owns the series' id index, so a
        replacement store built with a fresh one -- or with none, which is
        what `Section._rebuildColumnarStore` once did -- discards every
        id on the section and every record of which ids are spoken for.
        """
        return self._id_issuer

    @property
    def foreign_id_reissues(self) -> tuple:
        """Every foreign id this store refused, as (row, foreign, fresh, name).

        Complete and never capped, unlike the printed report. This is the
        channel a caller with its own user-facing conflict vocabulary should
        read -- an import that wants to say "3 traces arrived under ids this
        series already uses" says it from here.

        SCOPED TO THIS STORE'S LIFETIME, so read it before the next
        `resyncColumnarStore()` or `save()`. A rebuild replaces the store
        wholesale and does not carry this record across -- deliberately, since
        the tuple's row number is meaningless once rows have been renumbered.
        That matters because the resync that erases it tends to sit on the last
        line of the method that produced it. The channels that DO outlive a
        rebuild are `id_issuer.collisions` (the issuer is carried across) and
        the printed warning, which `backend/func/logging_setup.py` tees into the
        per-user log file.
        """
        return tuple(self._foreign_id_reissues)

    def freeze(self):
        """Release every column's growth slack. For a store that will not grow.

        The columns grow by amortized doubling, so a store holding two rows can
        hold buffers for sixty-four. That slack is the right trade while a
        store is being built and the wrong one the moment a store is a
        **snapshot**: a snapshot is immutable after construction, and an undo
        state that over-allocated its columns five times over would be
        measured as costing five times what it costs.

        Found while adapting the undo-growth harness, where the slack would have
        dominated the figure the measurement exists to produce. Not a mutation: no
        value changes, so the generation counter does not move. Appending after a
        `freeze()` is allowed and simply grows the columns again.
        """
        self._colors.freeze()
        for column in self._bools.values():
            column.freeze()
        self._fill_modes.freeze()
        self._coordinates.freeze()

    # --- the columns themselves ----------------------------------------------
    #
    # Exposed because numeric columns are the point of the layout: a whole-section
    # pass over one attribute is what a per-trace attribute read cannot be. Views
    # over the live prefix, so the growth slack behind them is never visible.

    @property
    def colorColumn(self) -> np.ndarray:
        """The `(rows, 3)` `uint8` color column, tombstoned rows included."""
        return self._colors.values

    def flagColumn(self, attribute: str) -> np.ndarray:
        """One of the `bool` columns: `closed`, `negative` or `hidden`."""
        return self._bools[attribute].values

    @property
    def fillModeColumn(self) -> np.ndarray:
        """The `uint8` `fill_mode` code column. `FILL_MODE_OVERFLOW` marks a row
        whose pair was outside the vocabulary and is held in the overflow map."""
        return self._fill_modes.values

    @property
    def coordinateBacking(self):
        """The coordinate backing, so a caller can ask which one it got."""
        return self._coordinates

    # --- materialization back into the object model --------------------------

    def materializeTrace(self, row: int) -> Trace:
        """Build a real `Trace` from a row.

        Not a view. This method builds none: a view's identity is load-bearing
        in the render path (three membership `set()`s of `Trace` objects and a
        `trace not in contour` staleness guard, all running on CPython object
        identity because `Trace` defines neither `__eq__` nor `__hash__`), and
        deciding what identity a view has is a separate question from whether the
        columns hold the right bytes. This method exists so the columns can be
        checked against the object model, not so that anything can be replaced.
        """
        self._requireLive(row)
        trace = Trace(self._names[row], self.getColor(row), self.getFlag(row, "closed"))
        trace.negative = self.getFlag(row, "negative")
        trace.points = self.getPoints(row)
        trace.hidden = self.getFlag(row, "hidden")
        trace.fill_mode = self.getFillMode(row)
        trace.tags = self.getTags(row)
        return trace

    def materializeContours(self) -> dict:
        """Rebuild `{name: Contour}`, the shape `Section.contours` has.

        Built through `Contour(name, traces)`, the checking constructor, so a
        name that did not survive the round trip fails here rather than later.
        """
        contours = {}
        for name in self.contourNames():
            traces = [self.materializeTrace(row) for row in self._index[name]]
            contours[name] = Contour(name, traces)
        return contours

    # --- the six mutation entry points --------------------------------------

    def appendRow(self, name: str, points, color, closed=True, negative=False,
                  hidden=False, fill_mode=("none", "none"), tags=(),
                  trace_id=None, foreign_id=None) -> int:
        """Add a trace's row. An append, never an insert.

        Read the module docstring's "THE THREE WAYS A ROW ACQUIRES AN ID"
        before choosing between the two id parameters. They are not
        interchangeable and passing the wrong one is silent.

            Params:
                name (str): the trace's name, which is also its contour's key.
                    Written through `normalizeObjectName`, the same function
                    `Trace.name`'s setter runs, so a name entering the store
                    cannot diverge from one entering a `Trace`.
                trace_id: an id THIS series already owns, carried in verbatim.
                    The issuer is not consulted, because it issued this id in
                    the first place. `None` asks the injected issuer for a
                    fresh one, and means no id when there is no issuer.
                foreign_id: an id from OUTSIDE this series -- another series'
                    store, or a file. Registered with the injected issuer
                    through `adopt()` before it is accepted. If the issuer
                    refuses it (the id is already spoken for here), a fresh
                    local id is issued for this row instead and the clash is
                    recorded in `foreign_id_reissues` and printed. Requires an
                    issuer: an id cannot be registered with nothing, and
                    accepting it unregistered is exactly the silent adoption
                    registration exists to remove.
            Returns:
                (int): the new row number
        """
        if trace_id is not None and foreign_id is not None:
            raise ValueError(
                "appendRow takes trace_id OR foreign_id, not both: "
                f"{trace_id!r} and {foreign_id!r}. trace_id means this series "
                "already owns the id and it is carried verbatim; foreign_id "
                "means it arrived from another series and must be registered "
                "with the local issuer first. Passing both asks for one id to "
                "be two different things."
            )
        if foreign_id is not None and self._id_issuer is None:
            raise ValueError(
                f"a foreign id ({foreign_id!r}) was carried into a store with "
                "no id issuer, so there is nothing to register it with and no "
                "way to notice it clashing with an id this series already "
                "holds. Storing it anyway would be a silent adoption; "
                "pass trace_id instead if the id is genuinely this series' own."
            )
        name = normalizeObjectName(name)
        ## Resolved BEFORE the first column is written, and deliberately so.
        ## `_resolveID`'s foreign arm reaches `adopt()`, whose first statement
        ## rejects a malformed id by raising -- a third raising path, alongside
        ## the two guards above, and the only one that can be reached with
        ## untrusted input, since `foreign_id` exists to accept ids from outside
        ## this series. Resolving after the columns were appended left the store
        ## at mismatched arity: `_names` and the coordinate backing had advanced
        ## while `_ids` had not, and because the assertion below compares the
        ## two columns that BOTH advanced, the next append passed and every
        ## later row's id was off by one. The prospective row number is
        ## `len(self._names)`, which the assertion below then confirms is the
        ## row the backing actually produced.
        ##
        ## The tradeoff, stated rather than left implicit, and it has two
        ## halves. On the clash-and-reissue path `adopt()` appends to the
        ## issuer's `collisions` and `_resolveID` then appends to
        ## `_foreign_id_reissues` and prints, so should a LATER line here raise,
        ## those records would describe a row that was never appended. On the
        ## SUCCESS path, which reports nothing at all, `adopt()` has already
        ## added the id to the issuer's `taken` -- so a later raise here strands
        ## a registration no row holds, and an identical retry of the same
        ## append then clashes against its own failed attempt, loses the foreign
        ## id to a reissue, and warns about a trace that does not exist. Both
        ## are strictly narrower than what this replaces -- a stranded
        ## registration and a spurious entry, on a parameter with no production
        ## caller yet, against silent id corruption in every row of the store.
        new_id = self._resolveID(trace_id, foreign_id, name, len(self._names))
        row = self._coordinates.append(points)
        assert row == len(self._names), (
            "the coordinate backing and the attribute columns have drifted out "
            f"of step: backing gave row {row}, columns hold {len(self._names)}"
        )
        self._names.append(name)
        self._colors.append(_asColorRow(color))
        for attribute, value in (("closed", closed), ("negative", negative),
                                 ("hidden", hidden)):
            self._bools[attribute].append(bool(value))
        self._fill_modes.append(self._encodeFillMode(row, fill_mode))
        self._tags.append(frozenset(tags))
        self._ids.append(new_id)
        self._live.append(True)
        self._live_count += 1

        self._index.setdefault(name, []).append(row)

        self._added_rows.append(row)
        self._bump()
        return row

    def removeRow(self, row: int):
        """Tombstone a row. Its row number retires with it and is not reused."""
        self._requireLive(row)
        name = self._names[row]
        self._index[name].remove(row)
        self._live[row] = False
        self._live_count -= 1
        self._coordinates.release(row)
        self._removed_rows.append(row)
        self._bump()

    def forgetContour(self, name: str):
        """Drop the place an emptied contour keeps in the insertion order.

        No row changes and no reader sees a difference until a row is appended
        under the name, which then goes last. So there is nothing to track and
        no generation to move. A name that still has rows keeps its place.
        """
        name = normalizeObjectName(name)
        if not self._index.get(name):
            self._index.pop(name, None)

    def setCoordinates(self, row: int, points):
        """Replace a row's geometry, at any length."""
        self._requireLive(row)
        self._coordinates.set(row, points)
        self._modified_contours.add(self._names[row])
        self._bump()

    def setAttribute(self, row: int, attribute: str, value):
        """Replace one scalar attribute: `name`, `color`, `fill_mode`, or one of
        `closed` / `negative` / `hidden`.

        A rename moves the row between contour indices and keeps its position at
        the end of the destination, which is what `removeTrace` followed by
        `addTrace` does today.
        """
        self._requireLive(row)
        if attribute == "name":
            value = normalizeObjectName(value)
            old = self._names[row]
            if value != old:
                self._index[old].remove(row)
                self._index.setdefault(value, []).append(row)
                self._names[row] = value
                self._modified_contours.add(old)
                self._modified_contours.add(value)
            self._bump()
            return
        if attribute == "color":
            self._colors[row] = _asColorRow(value)
        elif attribute == "fill_mode":
            self._fill_modes[row] = self._encodeFillMode(row, value)
        elif attribute in BOOL_ATTRIBUTES:
            self._bools[attribute][row] = bool(value)
        else:
            raise KeyError(
                f"{attribute!r} is not a scalar attribute. setAttribute takes "
                f"name, color, fill_mode and {', '.join(BOOL_ATTRIBUTES)}; "
                f"for tags, use setTags."
            )
        self._modified_contours.add(self._names[row])
        self._bump()

    def setTags(self, row: int, tags):
        """Replace a row's tag set."""
        self._requireLive(row)
        self._tags[row] = frozenset(tags)
        self._modified_contours.add(self._names[row])
        self._bump()

    def reorderContour(self, name: str, rows):
        """Put one contour's rows in a new within-contour order.

        The store's purpose-built reorder entry point. Nothing is renumbered,
        nothing is tombstoned, no coordinate array moves and no held
        `TraceView` is touched: this rebinds one list of row numbers in the
        index, which is the only place within-contour order is held.

            Params:
                name (str): the contour to reorder. Normalized on the way in,
                    through the same `normalizeObjectName` `appendRow` and
                    `rowsForContour` run, so a caller cannot reorder `"a b"`
                    while the rows are indexed under `"a_b"`.
                rows: the contour's row numbers in the order it should now hold
                    them. Must be a permutation of exactly the rows it holds
                    now -- see below.
            Raises:
                ValueError: `rows` is not a permutation of the contour's
                    current rows, or holds an element that is not an integer
                    row number.

        WHY A WHOLE-ORDER ARGUMENT RATHER THAN A MOVE OR A SWAP
        -------------------------------------------------------
        The shape follows the consumer that asks for this. `Contour.importTraces`
        ends with `self.traces = traces`, where `traces` is built as [matched
        duplicates, positionally] + rem_s + rem_o -- a whole new order, computed
        in one pass and rebound in one statement. A `moveRowWithinContour(name,
        row, position)` would make that caller drive a loop of moves to
        reconstruct an order it already had in its hand, and each move would
        bump the generation, so the port's cost would scale with the
        permutation's distance from the identity rather than with the contour.
        The whole-order form is also the one the index can satisfy in a single
        rebind, because the index *is* a list of row numbers per contour: the
        argument and the representation are the same shape. A move or a swap
        remains one line on top of this for a caller that wants one, and neither
        is built here, because building the convenience before its caller exists
        is the unreleased scope this module has removed twice already.

        THE PERMUTATION CHECK IS NOT DEFENSIVE PADDING
        ----------------------------------------------
        Four ways to get it wrong, and each corrupts silently rather than
        loudly. A `rows` missing one of the contour's rows drops that row out of
        the index while leaving it **live** and named for this contour, so it
        vanishes from `contourNames()`'s contour and from every view, while
        `len(store)` still counts it and `save()` still holds it. A `rows`
        holding a row of a *different* contour puts that row in this contour's
        index without changing `_names[row]`, so the row would answer one name
        and be indexed under another -- and `removeRow`, which looks the row's
        name up to find the index to take it out of, would then fail to find it.
        A `rows` with a duplicate makes one row appear twice in a contour that
        holds it once. Those three are caught by comparing sorted row lists,
        which also settles liveness for free: `removeRow` takes a row out of the
        index as it tombstones it, so a row that is in the index is live, and a
        permutation of the index is a list of live rows.

        The fourth is the one a sorted comparison cannot catch, because it is a
        comparison of *values*: `2.0 == 2`, so a `rows` holding `float` or
        `numpy.float64` elements is a valid permutation by value and is stored
        verbatim. Nothing complains -- the contour is marked modified and the
        store reads as healthy -- until `materializeContours()` subscripts a
        list with a float and raises a bare `TypeError` naming neither this
        contour nor this call. numpy is a hard dependency here and an order
        computed through it can carry float dtype, so this is a reachable input
        rather than a contrived one. Each element is therefore coerced
        through `operator.index`, the integer-index protocol itself, which is
        the discriminator that gets this exactly right: `isinstance(row, int)`
        would reject `numpy.int64`, which every other row-number path in this
        store accepts and which must keep working.

        WHAT THE TRACKING DOES, AND WHY IT IS ONE NAME AND NOT NONE
        -----------------------------------------------------------
        A reorder marks the contour modified, and marks nothing else. It is
        tempting to argue that it should mark nothing at all, since no trace's
        attributes and no trace's geometry change, and every derived per-trace
        quantity is exactly what it was. That argument is wrong on the two
        consumers that matter. Within-contour order is **serialized**: a
        contour's traces are written in list order, so a reordered contour is a
        different section file and dirty/save detection has to see it. And
        `SectionStates.addState` takes `getAllModifiedNames()` as the **scope of
        the undo snapshot**, so a reorder outside that scope would be a change
        the user could not undo.

        The no-op case follows `setAttribute`'s own precedent rather than
        inventing a rule: a rename to the name a row already has bumps the
        generation and adds nothing to the tracking sets. So does a reorder to
        the order the contour already holds. The bump is unconditional because a
        caller reached a mutation entry point and a generation is cheap; the
        tracking is conditional because a name in the undo scope is not.
        """
        name = normalizeObjectName(name)
        current = self._index.get(name, [])
        ## Every element through the integer-index protocol, not a value or a
        ## type check. `operator.index` is the same discriminator a list
        ## subscript runs, so it accepts exactly what the index can hold --
        ## `int`, `bool` and `numpy.int64`/`numpy.uint8` -- and rejects `float`
        ## and `numpy.float64`, which a value comparison cannot do because
        ## `2.0 == 2`. It also normalizes: what lands in `_index` is an exact
        ## `int` whatever integral type the caller computed its order in.
        ordered = []
        for row in rows:
            try:
                ordered.append(operator.index(row))
            except TypeError as error:
                raise ValueError(
                    f"reorderContour needs integer row numbers for contour "
                    f"{name!r}: {row!r} is a {type(row).__name__}, which cannot "
                    f"index a contour's row list"
                ) from error
        if sorted(ordered) != sorted(current):
            raise ValueError(
                f"reorderContour needs a permutation of contour {name!r}'s own "
                f"rows: it holds {list(current)} and was given {ordered}"
            )
        ## A copy, not the caller's list: an index aliased to a list the caller
        ## still holds could be reordered again later without passing through
        ## this method at all, which is the entry point's whole point.
        if ordered != current:
            self._index[name] = ordered
            self._modified_contours.add(name)
        self._bump()

    def noteTransformChange(self):
        """Record that the section's alignment moved.

        Not optional and not cosmetic. An alignment change rewrites every
        trace's rendered geometry while every section file stays byte-identical,
        so a counter that did not move here would let a cache keyed on it serve
        stale geometry, which is a measured bug class rather than a hypothetical
        one. No row changes, so no name enters the modified set.
        """
        self._bump()

    # --- identity carry rules -----------------------------------------------

    def copyRow(self, row: int) -> int:
        """Append a copy of a row that **keeps** its id: the same trace, edited.

        This is the `Section.editTraceAttributes` shape, where an attribute edit
        or a rename is implemented as remove, copy, mutate, add. The result is
        the same annotation and must carry the same id.

        Split-object and palette traces are NOT this operation, and are not
        implemented anywhere in this module. See the module docstring.
        """
        return self._copy(row, trace_id=self._ids[row])

    def duplicateRow(self, row: int) -> int:
        """Append a copy of a row that **issues** a new id: a new trace.

        This is the duplicate-object and copy-traces-to-sections shape. A missed
        call site here produces an id collision, which the issuer's index refuses
        and reports; the alternative arrangement would produce a trace with no
        id, which nothing detects and a merge cannot place.
        """
        return self._copy(row, trace_id=None)

    def _copy(self, row: int, trace_id) -> int:
        self._requireLive(row)
        return self.appendRow(
            name=self._names[row],
            points=self.getCoordinates(row),
            color=self.getColor(row),
            closed=self.getFlag(row, "closed"),
            negative=self.getFlag(row, "negative"),
            hidden=self.getFlag(row, "hidden"),
            fill_mode=self.getFillMode(row),
            tags=self._tags[row],
            trace_id=trace_id,
        )

    # --- tracking, beside the counter ---------------------------------------

    @property
    def added_rows(self) -> list:
        return list(self._added_rows)

    @property
    def removed_rows(self) -> list:
        return list(self._removed_rows)

    @property
    def modified_contours(self) -> set:
        return set(self._modified_contours)

    def getAllModifiedNames(self) -> set:
        """The names of every trace added, removed or modified since the last
        `clearTracking()`.

        The same contract as `Section.getAllModifiedNames`, which four consumer
        roles need and a scalar counter cannot answer, including
        `SectionStates.addState`, which uses it as the scope of the undo
        snapshot.
        """
        names = {self._names[row] for row in self._added_rows}
        names |= {self._names[row] for row in self._removed_rows}
        names |= set(self._modified_contours)
        return names

    def clearTracking(self):
        """Empty the name tracking. **Does not touch the generation counter.**

        The counter's independence from this call is the point. The existing
        stale-render family is caused by exactly this asymmetry going unnoticed:
        the table manager empties the tracking lists and the render cache does
        not know it happened. A counter reset here would reproduce that bug in a
        new place.
        """
        self._added_rows = []
        self._removed_rows = []
        self._modified_contours = set()

    # --- internals -----------------------------------------------------------

    def _bump(self):
        self._generation += 1

    def _seedContourOrder(self, names):
        """Create the index's keys, in `names` order, holding no rows yet.

        The one thing that fixes between-contour order without touching a row.
        Called by `fromSection` before it appends anything, so that the sorted
        append walk finds every key already present and `setdefault` extends it
        instead of creating it in sorted position.

        Idempotent and additive: `setdefault` never rebinds an existing key, so
        a name already in the index keeps both its rows and its position, and a
        name seeded here that no row ever lands in stays an empty list --
        indistinguishable from the contour `removeRow` empties, which both
        enumerators and every index reader already handle.

            Params:
                names: the contour names, in the order they should enumerate
                    in. `Section.contours` itself is the intended argument;
                    iterating a `dict` gives its keys in that order.
        """
        for name in names:
            self._index.setdefault(normalizeObjectName(name), [])

    def _requireLive(self, row: int):
        if not self._live[row]:
            raise IndexError(f"row {row} has been removed")

    def _resolveID(self, trace_id, foreign_id, name, row):
        """Decide the id for a row being appended. See the module docstring.

        The three arms are the three ways a row acquires an id, and the middle
        one is the one with a real choice in it: what to do when a foreign id
        clashes (reissue locally and report, rather than raise or keep it).
        """
        ## This series' own id, carried in. Not registered again: it is in the
        ## issuer's index already, put there when it was first issued, so
        ## `adopt` would report a clash against itself.
        if trace_id is not None:
            return trace_id

        ## An id from another series. Registered, or replaced and reported.
        if foreign_id is not None:
            if self._id_issuer.adopt(foreign_id, name):
                return foreign_id
            fresh = self._id_issuer.issue()
            self._foreign_id_reissues.append((row, foreign_id, fresh, name))
            self._reportForeignIDReissue(row, foreign_id, fresh, name)
            return fresh

        if self._id_issuer is None:
            return None
        return self._id_issuer.issue()

    def _reportForeignIDReissue(self, row, foreign_id, fresh, name):
        """Print one clash, or the line that says printing has stopped.

        stderr and `print`, matching `Section._warnAboutTheStore`, and for its
        reason: `backend/func/logging_setup.py` tees both standard streams into
        the per-user log file that Help > View log file shows and that a bug
        report carries, and this tree has no logging framework. A warning
        nobody can retrieve would not be a signal.
        """
        seen = len(self._foreign_id_reissues)
        if seen > FOREIGN_ID_REPORT_LIMIT:
            return
        if seen == FOREIGN_ID_REPORT_LIMIT:
            print(
                f"WARNING: section {self.section_number} has now had "
                f"{FOREIGN_ID_REPORT_LIMIT} imported trace ids clash with ids "
                f"it already holds. Further clashes on this section are "
                f"recorded in the store's foreign_id_reissues but will not be "
                f"printed, so that this report cannot evict the log it is "
                f"written to.",
                file=sys.stderr,
            )
            return
        print(
            f"WARNING: the imported trace {name!r} on section "
            f"{self.section_number} carried the id {foreign_id!r}, which a "
            f"trace already in this series holds. Both are being kept, so the "
            f"imported one was given a new id {fresh!r} (row {row}) to tell "
            f"them apart. This is the expected shape when two series descend "
            f"from one original file and have both been edited since; the "
            f"imported trace's link back to its original is what was lost, "
            f"not the trace.",
            file=sys.stderr,
        )

    def _encodeFillMode(self, row: int, fill_mode) -> int:
        pair = tuple(fill_mode)
        code = FILL_MODE_CODES.get(pair)
        if code is None:
            self._fill_mode_overflow[row] = pair
            return FILL_MODE_OVERFLOW
        self._fill_mode_overflow.pop(row, None)
        return code


class CheckedColumns():
    """A store's columns as they were when its rows were known to match the
    section's traces.

    `changedRows` compares the store with this copy, so it sees a row changed
    by any route: the store's own entry points, a write into a column view or
    into a row's coordinate array. Coordinates are not copied: each row has
    the read-only array its trace's points were read into (`heldCoordinates`).

    A drag retires a row for each trace at every step, so a store can hold far
    more removed rows than live ones. The numeric columns are compared whole,
    the tags and the coordinates only for the live rows.
    """

    def __init__(self, columns: SectionColumns, held: dict):
        """Copy the columns.

            Params:
                columns (SectionColumns): the store, just checked
                held (dict): `{row: (its tags, its coordinates)}` for every
                    live row. The tags are the store's own frozenset, and the
                    coordinates are a read-only array or None. A row with None
                    always counts as changed
        """
        self._store = weakref.ref(columns)
        self._numbers = [column.copy() for column in self._numericColumns(columns)]
        self._held = held

    @classmethod
    def ofTraces(cls, columns: SectionColumns, rows):
        """The copy for a store whose every row was just checked by a rebuild.

            Params:
                columns (SectionColumns): the store
                rows (dict): `{Trace: row}` for the section's traces
        """
        return cls(columns, {
            row: (columns._tags[row], heldCoordinates(trace)) for trace, row in rows.items()
        })

    def withRows(self, columns: SectionColumns, rows, checked: dict):
        """The copy for the same store once some rows were checked again.

            Params:
                columns (SectionColumns): the store
                rows (dict): `{Trace: row}` for the section's traces
                checked (dict): `{row: Trace}` for the rows checked, which are
                    all that `changedRows` gave and every new row
        """
        held = {row: self._held[row] for row in rows.values() if row not in checked}
        for row, trace in checked.items():
            _traceCoordinates(trace)
            held[row] = columns._tags[row], heldCoordinates(trace)
        return CheckedColumns(columns, held)

    def isOf(self, columns: SectionColumns) -> bool:
        """True if this is a copy of that very store, not of one it replaced."""
        return self._store() is columns

    @staticmethod
    def _numericColumns(columns: SectionColumns) -> list:
        return [columns.colorColumn, columns.fillModeColumn,
                *(columns.flagColumn(name) for name in BOOL_ATTRIBUTES)]

    def changedRows(self, columns: SectionColumns, live) -> set:
        """The rows that may no longer hold what they held at the check.

        A new row is among them, and so is a row whose fill mode is kept
        outside its column. Removed rows may be. A row's name is left out: its
        place in the store's index says it, and the section compares that with
        its contours.

            Params:
                columns (SectionColumns): the store
                live (iterable): its live rows
        """
        rows = set(np.flatnonzero(columns.fillModeColumn == FILL_MODE_OVERFLOW).tolist())
        for was, now in zip(self._numbers, self._numericColumns(columns)):
            differs = now[:len(was)] != was
            if differs.any():
                rows.update(np.nonzero(differs)[0].tolist())
        for row in live:
            tags, held = self._held.get(row, (None, None))
            now = columns.getCoordinates(row)
            # the same bytes read as another type or shape are other points
            if (held is None or tags is not columns._tags[row]
                    or held.dtype != now.dtype or held.shape != now.shape
                    or held.tobytes() != now.tobytes()):
                rows.add(row)
        return rows


class TraceView():
    """One row of a `SectionColumns`, read and written through a `Trace`-shaped
    surface.

    Uncached. `SeriesData.updateSection` reads it when `read_store` is set. Each
    of the eight properties below is a direct call into the store's existing
    row readers on the way out and into one of its existing mutation entry
    points on the way in; nothing is remembered between calls. A `TraceView`
    is therefore free to construct, free to discard, and free to construct
    again for the same row.

    THE EIGHT FIELDS, AND WHY EXACTLY EIGHT
    ---------------------------------------
    `Trace.__init__` assigns eight attributes -- `name` (through the property
    that runs `normalizeObjectName`), `color`, `closed`, `negative`, `points`,
    `hidden`, `tags`, `fill_mode` -- and `SectionColumns` carries a column for
    each. Those eight are the whole surface here.

    `Trace`'s geometry methods (`getBounds`, `getMidpoint`, `getCentroid`,
    `getRadius`, `getFeret`, ...) are deliberately absent. They belong to a
    separate piece of work -- a batched whole-section pass
    over the coordinate column, which is the thing the layout exists for -- and
    reimplementing them one trace at a time here would prejudge that work by
    shipping the per-trace shape it is meant to replace.

    NO CACHE, AND THAT IS THE POINT RATHER THAN AN OMISSION
    ------------------------------------------------------
    The alternative is a *cached, identity-stable* view, and its cost --
    exactly the object-per-trace cost the store exists to remove -- is still an
    open question. Nothing here presupposes an answer: this class has no
    identity map, no weak-value table and no generation-counter invalidation,
    because it holds no state that could go stale. Two views of one row are two
    objects that compare unequal under `is`. `ContourView.index` and
    `__contains__` ask a different question of them -- `row`, which is equal --
    and that is exactly why they could be built without settling the caching
    one: a row number is stable whether or not any object is. Whatever the
    caching question is decided to be, it is decided against a view that
    already provably reads and writes the right bytes.

    The write path is what makes that absence worth restating rather than
    assuming. A *cached* view would have to answer "who invalidates the other
    views of this row?" the moment one of them was written through. This one
    does not have the question: a write lands in the column, and every other
    view of that row reads the column on its next access. Write-invalidation is
    therefore not deferred here, it is absent, in the same way and for the same
    reason read-invalidation is.

    THE WRITE PATH, AND WHY IT ADDS NO ENTRY POINT
    ----------------------------------------------
    Each of the eight setters is one call into a mutation entry point the store
    already had -- `setAttribute` for the six scalars, `setTags` for `tags`,
    `setCoordinates` for `points` -- and does nothing else. No validation, no
    coercion, no counter arithmetic, no tracking. That is the whole design:

      * the generation counter bumps exactly once per write, in the store,
        because the store is what bumps it;
      * `_modified_contours` records the write, because the store records it;
      * a rename reindexes the row between contours, because `setAttribute`
        reindexes it;
      * a write to a tombstoned row raises `IndexError`, because
        `_requireLive` raises it.

    A setter that did any of those itself would be a second implementation of a
    rule the store owns, and the two would drift. The same argument the liveness
    note below makes, applied to the write direction.

    Assignment is still the only way in. `__slots__` covers every name the eight
    properties do not, so `view.color = ...` raises rather than landing as an
    instance attribute that would shadow the column and read back convincingly,
    and `row` stays read-only because a view that could be repointed at another
    row is a different object, not a written one.

    NAME VALIDATION IS THE STORE'S TOO, AND THE DIVERGENCE IS DELIBERATE
    -------------------------------------------------------------------
    `Trace.name`'s setter does two things: `assert (value is None or
    type(value) is str)`, then `normalizeObjectName(value)`. `setAttribute`
    does the second and not the first, so `view.name = ...` inherits exactly
    that. Measured, both sides:

        value              Trace.name =        view.name =
        " a,b "            "a_b"               "a_b"          <- agree
        None               None                AttributeError
        5                  AssertionError      AttributeError
        str subclass       AssertionError      "a_b"

    The row that matters agrees. Normalization is the half with a correctness
    consequence -- a comma in a name shifts every field of the log entry that
    carries it and the entry stops parsing -- and the store runs it, in
    `setAttribute` and in `appendRow` alike, through the same function
    `Trace.name` calls.

    The three disagreements are all in the `assert`, and it is not replicated
    here, for three reasons. It is a debug-time type guard that `python -O`
    strips, so a view that copied it would match `Trace` in some runs and not
    others -- a *conditionally* divergent answer, which is worse than a
    consistently delegated one. `None` is the only value `Trace` accepts and
    this refuses, and the refusal is not the view's to lift: `_names` is a list
    of `str` that `_index` keys on and `contourNames()` sorts, so the store has
    no representation for a nameless row, and an assert here permitting `None`
    would hand it to the same `AttributeError` one frame later. And the store
    being the sole authority on what a name may be is the property that keeps a
    name written through the store from diverging from one written through a
    `Trace`, which is what the whole normalization arrangement exists for.

    Pinned as a table in the parity suite, so it reads as a decision to revisit
    when a consumer needs `Trace`'s exact type-error behavior, not as an
    oversight.

    LIVENESS IS THE STORE'S, NOT THIS CLASS'S
    -----------------------------------------
    A view over a tombstoned row behaves exactly as the store's own readers do,
    which is not uniformly: `getName` answers for a dead row while the other
    seven raise `IndexError` through `_requireLive`. That asymmetry is
    `SectionColumns`', it is pinned by a test rather than papered over here, and
    a view that added a liveness check of its own would be a second, divergent
    answer to a question the store already answers.
    """

    ## Two slots, so a name the class has no property for cannot land as an
    ## instance attribute on a class whose whole contract is that it does not
    ## hold values. This matters MORE now that the eight fields accept writes,
    ## not less: `view.color = ...` under a plain class would silently create
    ## an attribute and then read back convincingly, which is precisely the
    ## failure a write-through view must not have.
    __slots__ = ("_columns", "_row")

    def __init__(self, columns: SectionColumns, row: int):
        """View one row of one store.

        Neither argument is validated and the row is not required to be live:
        construction touches no column, so a view is as cheap as a tuple, and
        the store raises on the read rather than the constructor -- the same
        moment it would for a direct `getColor(row)` call.

            Params:
                columns (SectionColumns): the store holding the row
                row (int): the row number, which never changes and is never
                    reused once its row is removed
        """
        self._columns = columns
        self._row = row

    def __repr__(self) -> str:
        ## `getName` and not a live-row read: a repr that raised on a removed
        ## row would break a debugger session at the moment it was most needed.
        return f"<TraceView row {self._row} of {self._columns.getName(self._row)!r}>"

    @property
    def row(self) -> int:
        """The row this view reads. Not a `Trace` field; here because a view
        with no way to say which row it is cannot be usefully debugged."""
        return self._row

    # --- the eight fields ----------------------------------------------------
    #
    # Getter: one row reader. Setter: one mutation entry point. Six of the eight
    # are `setAttribute` under their own name, which is why they read as
    # repetition -- the store's dispatch is the single place that knows which
    # column an attribute lives in, and a per-field mapping here would be a
    # second copy of it.

    @property
    def name(self) -> str:
        return self._columns.getName(self._row)

    @name.setter
    def name(self, value):
        ## Normalization and the rename reindex are `setAttribute`'s; see the
        ## class docstring for why the `type(value) is str` assertion is not.
        self._columns.setAttribute(self._row, "name", value)

    @property
    def color(self) -> list:
        return self._columns.getColor(self._row)

    @color.setter
    def color(self, value):
        self._columns.setAttribute(self._row, "color", value)

    @property
    def closed(self) -> bool:
        return self._columns.getFlag(self._row, "closed")

    @closed.setter
    def closed(self, value):
        self._columns.setAttribute(self._row, "closed", value)

    @property
    def negative(self) -> bool:
        return self._columns.getFlag(self._row, "negative")

    @negative.setter
    def negative(self, value):
        self._columns.setAttribute(self._row, "negative", value)

    @property
    def points(self) -> list:
        return self._columns.getPoints(self._row)

    @points.setter
    def points(self, value):
        ## The one field whose write is not `setAttribute`: coordinates are a
        ## ragged backing, not a column, and `setCoordinates` is the entry point
        ## that owns replacing a row's geometry at any length.
        self._columns.setCoordinates(self._row, value)

    @property
    def hidden(self) -> bool:
        return self._columns.getFlag(self._row, "hidden")

    @hidden.setter
    def hidden(self, value):
        self._columns.setAttribute(self._row, "hidden", value)

    @property
    def tags(self) -> set:
        return self._columns.getTags(self._row)

    @tags.setter
    def tags(self, value):
        ## `setTags` and not `setAttribute`: the tag column holds a `frozenset`
        ## per row and `setAttribute` refuses `"tags"` by design, so the store
        ## has one place that does the freezing.
        self._columns.setTags(self._row, value)

    @property
    def fill_mode(self) -> list:
        return self._columns.getFillMode(self._row)

    @fill_mode.setter
    def fill_mode(self, value):
        self._columns.setAttribute(self._row, "fill_mode", value)


class ContourView():
    """One contour of a `SectionColumns`, read through a `Contour`-shaped
    surface. The **read half** only.

    A `Contour` is a thin wrapper around `list[Trace]` plus the name every trace
    in it shares. The store already holds both halves -- `rowsForContour(name)`
    is that list, in within-contour order, and the name is the key it is
    indexed under -- so this class is the container protocol over the index and
    nothing more. Each element it hands back is a `TraceView` over the
    corresponding row, so a walk over a contour is a walk over rows and no
    `Trace` is built anywhere on the path.

    Uncached, for the same reasons `TraceView` is: the row-reading methods
    below each make a fresh `rowsForContour` call, and nothing is remembered
    between calls. `__init__` and `name` only hold the store and the
    normalized name.
    SVG export reads it.

    WHAT IS HERE, AND THE ONE PROPERTY A PORT OF `importTraces` WILL NEED
    ---------------------------------------------------------------------
    `Contour` defines `__init__`, `__iter__`, `__getitem__`, `__len__`,
    `__add__`, and the methods `append`, `remove`, `index`, `isEmpty`,
    `getTraces`, `copy`, `getBounds`, `getMidpoint`, `importTraces`. Of those,
    six are read-only *and* buildable out of what the store and `TraceView`
    already expose: `__iter__`, `__getitem__`, `__len__`, `isEmpty`,
    `getTraces` and `index` -- the last of which arrived later and brought
    `__contains__` with it, since they are one question. They are what this
    class carries, plus `name`.

    `__getitem__` on a slice returns a **bare `list`**, exactly as
    `Contour.__getitem__` does -- it is `self.traces[index]` there, and
    `list.__getitem__` with a slice returns a `list`, never a `Contour` and
    never a view. That is not an incidental detail. `Contour.importTraces`
    takes `rem_s_traces = self[i:]` and then calls `.copy()`, `.pop(found_i)`
    and `.remove(o_trace)` on it and finally `+`-concatenates it, all of which
    require a real, mutable, independent `list`. A slice that returned another
    view would break a port of `importTraces` in a way no type
    annotation would catch, so the parity suite pins `type(...) is list`
    against a real `Contour` rather than asserting a shape.

    Every index and type error is the row list's own: `__getitem__` indexes
    `rowsForContour`'s list first and wraps afterwards, so `view[10]` raises
    `IndexError` and `view["x"]` raises `TypeError` with the same messages
    `Contour` gives, without this class deciding what an index may be.

    IDENTITY IS ANSWERED BY ROW, WHICH NEEDS NO CACHE AND NO `__eq__`
    -----------------------------------------------------------------
    `Contour` defines no `__contains__` and no `__eq__`, so `trace in contour`
    and `contour.index(trace)` both fall through to `Trace`'s inherited `==`,
    which is CPython object identity. Every route to an element of a view builds
    a *fresh* `TraceView`, so no object a caller holds is ever `is`-equal to an
    element -- measured over all six access routes on every contour of the real
    fixture series, zero hits. An earlier version read that as "identity has no
    answer here" and left both methods absent.

    That reading was too strong. There is a third
    route, and it is mechanical: **match on the row**. `TraceView.row` is
    already public, already read-only, and is already the row's identity. Two
    views of one row of one store name the same trace whether or not they are
    `is`-equal, and that is what `index` and `__contains__` answer here. The
    route caches nothing and defines no `__eq__` over trace ids: membership and
    `index` compare the store and the row. It is observationally what a cached
    view would give -- a cache handing out one object per row makes `is` mean
    exactly "same row of the same store" -- but with no live-view map, which is
    the cost a cached view would have to justify. **So this route does not
    depend on whether a cache should exist: it builds none.**

    The divergence from `Contour` that this does *not* erase, and that the
    parity suite pins so it stays visible: **a materialized `Trace` is still
    never a member.** `materializeTrace` builds an object outside the store,
    holding no row, so it has no answer here and gets `False` / `ValueError`
    rather than a guess. Three more non-members, all deliberate and all pinned:
    a `TraceView` over a *different store*, one over a *different contour* of
    this store, and one over a row this contour has since removed.

    The `ValueError` message is this class's own (`"... is not in contour
    'axon'"`) rather than `list.index`'s `"... is not in list"`. Message parity
    is unattainable here for a reason that is not a shortcut: the repr in it is
    a `TraceView`'s, never the `Trace`'s that `Contour` would have printed, so a
    string copied from `list` would be a more misleading answer, not a more
    faithful one. `__getitem__`'s `IndexError` and `TypeError` still come from
    the row list verbatim, because those *can* be identical.

    WHAT IS DELIBERATELY ABSENT, AND WHY EACH ONE IS ABSENT
    ------------------------------------------------------
    *Mutation*, so `append` and `remove` are not here: this is the read half by
    construction, and the store's own entry points (`appendRow`, `removeRow`)
    are what a write half would route to.

    `remove` needs its own paragraph now, because the row route above makes it
    *mechanically* buildable -- `removeRow(row)` once the row is known is three
    lines -- and it is still not built. Two reasons, and the second is the
    load-bearing one.

    First, read-only is this class's shipped contract, not an accident of how
    far the work got, and widening it is the write half's call.

    Second, and independent of that: it would not be the same operation.
    `Contour.remove(trace)` *detaches* an object that stays alive and is often
    re-added a line later. Its only production callers are `Section.removeTrace`
    and `Section.importTraces`, and six of `removeTrace`'s own twelve callers --
    `Section.editTraceAttributes`, `Section.editTraceRadius`,
    `Section.editTraceShape`, `Section.makeNegative`, `Section.translateTraces`
    and `Series.splitObject` -- go on using the removed object afterwards
    (remove / mutate / add it back, or remove / `.copy()` / add the copy, as
    `splitObject` does). The other six mean the removal: `Section.deleteTraces`,
    `Section.removeContour` and, in `series.py`, `deleteAllTraces`,
    `deleteMalformedTraces`, `combineDuplicateTraces` and
    `repairSelfCrossingTraces`, the last two of which add a new trace in its
    place. The count is
    package-wide -- `section.py` and `series.py` both -- and an AST walk in the
    tests holds it there. `removeRow` tombstones: the row number retires for
    good and every `TraceView` over it raises from then on, so the *mutate* step
    of that pattern would have nothing left to write through. A
    `ContourView.remove` would therefore be a differently-shaped
    operation wearing `Contour.remove`'s name, which is the failure this class
    exists to avoid. That is a finding for the write half to answer, and it is
    pinned by a test rather than left here as prose.

    *`__add__`*, because it builds a `Contour` holding both operands' trace
    lists, and a contour spanning two stores is not a thing the row index can
    represent. *`copy()`*, because a whole-object clone is a separate question
    and its callers are the undo snapshots, which are a separate piece of work.

    *`getBounds` and `getMidpoint`*, and this one is a genuine gap rather than
    a category exclusion. Both exist on `Contour` and both are called on real
    contours in production (`autoseg/conversions.py` for the bounds,
    `Series.createZtrace` for the midpoint). Both are implemented by delegating
    to `trace.getBounds(tform)` once per trace -- and `TraceView` deliberately
    does not carry `getBounds`, because the geometry family belongs to separate
    work (a batched whole-section pass over the coordinate column) and
    reimplementing it one trace at a time would prejudge that work. Building
    them here would mean either adding geometry to `TraceView` or writing the
    same per-trace loop one class further out; both prejudge the same decision,
    so both wait for the batched pass.

    *The `traces` attribute itself*, because it is not a read-only surface. On a
    `Contour` it is the live list, and code that holds it can append to it --
    the tree holds three rebinds of it. Handing out a fresh list under that
    name would make `contour.traces.append(...)` a silent no-op. `getTraces()`,
    which returns a copy on a `Contour` too and is what the production readers
    actually call, is here instead.

    THE IDENTITY OPS ARE BUILT; `importTraces` IS NOT
    -------------------------------------------------
    The identity ops are above and are built. The import is not, and the reasons
    are each measured and each pinned by a test in
    `tests/test_columnar_store_parity.py` that fails the day its blocker lifts.

    An earlier draft of this docstring asserted that identity through a view
    "can never match", that the only two ways out were cached views and
    equality over trace ids (rejected), and that there was **no third option
    that is merely mechanical**. That was wrong: the row route above is the
    third option, it needs neither, and it was run against all 221 contours of
    the real fixture series. The blockers below are what survives of that
    claim.

      1. *A `Trace` a caller holds is still not a member, and `remove` is still
         absent.* Identity by row answers for `TraceView`s (above) and answers
         `False` for everything else, which is the honest answer and is pinned
         on every contour of the real series rather than assumed. What is not
         built is `remove`, for the two reasons in the mutation paragraph above
         -- the read-only contract, and the fact that `Contour.remove` detaches
         while `removeRow` tombstones.

      2. *`Contour.importTraces` calls `overlaps` and `mergeTags` on its
         elements.* `TraceView` carries neither, each for a reason that predates
         this class: `overlaps` is the geometry family, deferred to the batched
         coordinate pass, and `mergeTags` is outside the eight fields
         `Trace.__init__` assigns.

      3. ~~*The store can express the reordered list `importTraces` rebinds,
         but not cleanly.*~~ **No longer a blocker. Answered by a purpose-built
         entry point: `SectionColumns.reorderContour(name, rows)`.**
         `importTraces` ends `self.traces = traces`, where `traces` is in a
         **different order** from the contour it replaces, and the store had no
         purpose-built way to say so: `appendRow` is "an append, never an
         insert" and `removeRow` retires the row number for good. It could
         nonetheless express the reorder, by an accident of `setAttribute(row,
         "name", ...)` appending a renamed row at the **end** of its
         destination -- so a rename away to a scratch name and back was a
         move-to-end primitive, and n−1 of those realized any permutation, with
         no row renumbered, no row tombstoned and no held `TraceView`
         invalidated. The residue was smaller and dirtier than a capability
         gap: the scratch name **leaked into `modified_contours` and
         `getAllModifiedNames`**, which the dual write consumes as the scope of
         an undo snapshot. That is answered with an entry point rather than
         with a tolerance, and **the round trip is retired rather than kept
         beside it**: it survives in the parity suite only as the measurement
         that says the two routes reach the same order and only one of them
         stays quiet. What still blocks the port is 2 and 4 below, not the
         rebind.

      4. PARTLY LIFTED. *The rebound list may hold the other contour's own
         `Trace` objects*, and in production `other` is a contour of a
         different section of a different series with a different store.
         `Section.importTraces` then calls `Contour.remove` on exactly those
         objects, by identity. How a foreign trace's id is carried into this
         store now has an answer: `appendRow(foreign_id=...)` registers the id
         with the local issuer and reissues-and-reports on a clash, so there is
         now a defined operation for a foreign row's id where there was none.
         What that does NOT lift is the rest of this item -- a port still has
         to decide which store the adopted trace's row belongs to and what
         happens to its row in the other store -- and nothing in the tree
         threads a foreign id through yet, so the mechanism is reachable only
         by direct call. What still blocks the port is 1 and 2 above, plus that
         unthreaded half.

    CACHING AND IDENTITY ARE TWO QUESTIONS, AND ONLY ONE IS OPEN
    ------------------------------------------------------------
    Whether views over the store should be cached -- and if so, whether that
    cache is a permanent compatibility layer or scaffolding to be removed -- is
    still open. It is not a precondition for this class. A cache is one way to
    make two reads of one row come back as the same object, and so one way to
    express identity; the row route above is another, and it holds nothing that
    could go stale. So "is a cache permanent" and "may a view express identity
    in store terms" are separate questions, and this class answers only the
    second: yes, by row, with no cache.

    What also ports is the container mechanics, and they are pinned rather
    than assumed: the bare `list` a slice returns, its iterator type, and its
    `IndexError`/`TypeError` message strings, all re-verified against real
    `Contour`s on the real series.
    """

    ## Same two-slot discipline as `TraceView`, and for the same reason: a
    ## class whose contract is that it holds no values must not let a
    ## misspelled name land as an instance attribute and read back
    ## convincingly.
    __slots__ = ("_columns", "_name")

    def __init__(self, columns: SectionColumns, name: str):
        """View one contour of one store.

        The name is normalized on the way in, through the same
        `normalizeObjectName` that `appendRow` runs and that `Trace.name`'s
        setter runs. Not validation -- normalization -- and it closes a trap
        rather than adding a rule: `rowsForContour` normalizes its argument
        anyway, so a view that kept the raw name would look up rows under
        `"a_b"` while reporting its own name as `"a b"`. For the intended
        construction, from a name `contourNames()` handed out, it is a no-op.

        Nothing else is validated and the contour is not required to exist: a
        name with no rows behaves exactly as an empty `Contour` does, which is
        also what the store has to say about it, since a contour with no rows
        has no entry in the index.

            Params:
                columns (SectionColumns): the store holding the rows
                name (str): the contour's name, which is also its index key
        """
        self._columns = columns
        self._name = normalizeObjectName(name)

    def __repr__(self) -> str:
        return f"<ContourView {self._name!r} of {len(self)} row(s)>"

    @property
    def name(self) -> str:
        """The contour's name. Read-only: a view that could be renamed would be
        pointed at a different contour, not a written one -- the same reason
        `TraceView.row` is read-only."""
        return self._name

    def __iter__(self):
        """Iterate the contour's rows, as `TraceView`s, in within-contour order.

        A `list_iterator`, matching `Contour.__iter__`'s own return type
        exactly, over a snapshot of the row list. The snapshot is not a choice
        this class makes: `rowsForContour` already returns a fresh list, so
        there is no live sequence to iterate lazily over.
        """
        return iter([TraceView(self._columns, row)
                     for row in self._columns.rowsForContour(self._name)])

    def __getitem__(self, index):
        """Index or slice the contour.

        An `int` gives one `TraceView`; a slice gives a **bare `list`** of them,
        which is what `Contour.__getitem__` gives and what `importTraces` needs.
        See the class docstring.
        """
        ## Index the row list first, so every IndexError and TypeError is the
        ## list's own and this class decides nothing about what an index is.
        selected = self._columns.rowsForContour(self._name)[index]
        if isinstance(index, slice):
            return [TraceView(self._columns, row) for row in selected]
        return TraceView(self._columns, selected)

    def __len__(self):
        """The number of rows the contour holds."""
        return len(self._columns.rowsForContour(self._name))

    # --- identity, by row ----------------------------------------------------
    #
    # See the class docstring for why the row is the right question and why
    # object identity is the wrong one. The two methods are one question asked
    # twice, so they share `_rowOf` rather than one calling the other: `index`
    # needs the row list it matched against anyway, and building it twice would
    # be two `rowsForContour` calls where one is honest.

    def __contains__(self, candidate) -> bool:
        """True when `candidate` views a row this contour holds.

        `Contour` has no `__contains__` at all, so `trace in contour` falls back
        to `__iter__` plus `==` -- which, `Trace` defining no `__eq__`, is object
        identity. This answers the same question the only way a view can: by row.
        Anything that is not a `TraceView` over this store gets `False`,
        including a `Trace` this store materialized.
        """
        rows = self._columns.rowsForContour(self._name)
        return self._rowOf(candidate, rows) is not None

    def index(self, candidate) -> int:
        """The within-contour position of the row `candidate` views.

        `Contour.index` is `list.index`, so it raises `ValueError` for a trace it
        does not hold; so does this, with a message naming the contour rather
        than "list" (the class docstring says why exact message parity is the
        wrong target here, unlike for `__getitem__`).
        """
        rows = self._columns.rowsForContour(self._name)
        row = self._rowOf(candidate, rows)
        if row is None:
            raise ValueError(
                f"{candidate!r} is not in contour {self._name!r}"
            )
        return rows.index(row)

    def _rowOf(self, candidate, rows):
        """The row `candidate` names in THIS contour of THIS store, or `None`.

        Four ways to get `None`, and each is a real case rather than defensive
        padding: not a `TraceView` at all (a materialized `Trace`, most often),
        a view over a different store, a view over a different contour of this
        store, and a view over a row this contour no longer holds -- which
        covers a removed row, since `removeRow` takes the row out of the index.
        """
        if not isinstance(candidate, TraceView):
            return None
        if candidate._columns is not self._columns:
            return None
        row = candidate.row
        return row if row in rows else None

    def isEmpty(self) -> bool:
        """True when the contour holds no rows."""
        return not self._columns.rowsForContour(self._name)

    def getTraces(self) -> list:
        """The contour's rows as a fresh `list` of `TraceView`s.

        A copy, as `Contour.getTraces` returns `self.traces.copy()`, so a caller
        that mutates the list it was handed does not reach the index behind it.
        """
        return [TraceView(self._columns, row)
                for row in self._columns.rowsForContour(self._name)]


def _asColorRow(color) -> np.ndarray:
    array = np.asarray(color, dtype=np.uint8)
    if array.shape != (3,):
        raise ValueError(f"a color is three 0-255 components, got {color!r}")
    return array
