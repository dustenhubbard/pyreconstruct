"""Stable trace identity: the frozen derivation, the base62 codec, the issuer.

Phase 1 of the columnar-sections work needs a trace to have a name that is not
"section number plus contour name plus position in a list". This module is that
name's plumbing and nothing else. **No id in this module reaches disk.** The
columnar store carries an id column in memory; `Trace.getList` is untouched, so
no `.jser` byte changes. An id that is not persisted is not yet an identity --
that is a deliberate scoping decision, recorded in the wave-B write-up, and the
id becomes an identity only when the approved keyed-row format lands.

WHY THIS IS NOT `make_unique_id()`
----------------------------------
`backend/func/utils.make_unique_id()` returns `uuid.uuid4().int` and already
means "transient Qt row id" at two call sites (`gui/table/copy_table_widget.py`
and `gui/table/object_model.py`, both setting `self.id` on a widget or a model
row that lives for one process). One helper meaning both a process-lifetime GUI
handle and a durable annotation identity is how the two get confused, so trace
identity gets its own named issuer here.

WHY TWO SCHEMES, AND WHICH APPLIES WHEN
---------------------------------------
`Flag` already ships this pair and the reason is written in first person in
`Flag.deriveID`'s docstring: a *random* id assigned by a migration is stable
only once the file is saved and only within that one copy, so two people who
each opened the same legacy file held the same flag under two ids and importing
one into the other stacked a duplicate on every flag. So:

* **traces that already exist** get a **derived** id -- a function of their own
  stored content, so two independent opens of one file agree without a save;
* **traces created from now on** get an **opaque random** id, because identity
  must survive an edit and a content hash does not.

A derived id is *meant* to be a **birth certificate, not a content address**:
the same trace, edited, should keep the name it was born with, because if it
does not then "the same trace, edited" is indistinguishable from "a different
trace", which is the one property a merge cannot lose.

WHAT ACTUALLY HAPPENS WHILE NO ID IS PERSISTED, AND WHY
------------------------------------------------------
**A re-derived id MOVES when the row's content moves, and that is inherent to
this slice rather than a defect in it.** Measured on
`dev/assets/checker/files/class_series.jser`, section 40, contour `d03sp12`:
edit one trace's geometry, `Section.save(update_series_data=False)`,
`Series.loadSection` again, and that trace's id goes `7amtgBJpcOV` ->
`bxheJxBqeYH` while its untouched neighbour keeps `pfw3sYRSS9B` and the
superseded id stays spoken for in the issuer's taken-set. A plain reload with no
edit is stable -- `TraceIDIssuer.deriveForSection` answers unchanged content
from its own record rather than re-hashing it -- so what moves an id is a change
of content, not a reload.

The two properties wanted here are not simultaneously reachable without
persistence. "Two processes agree on every id with no save between them" forces
the id to be a pure function of the row's stored content; a pure function of
content necessarily takes a different value when the content changes. Nothing in
this module writes a byte, so between two loads an id has nowhere to live except
the content it is derived from, and the birth-certificate half arrives only when
ids are **persisted and read back** instead of re-derived -- the approved
keyed-row format, not this slice. Keying the record on position
(`(section, contour, index)`) would survive an in-place edit but would
mass-reassign every id after an insert or delete earlier in the contour, which
is worse; content is the better of the two available keys.

Until then: an id survives a reload, a scroll and a save of unchanged content,
and does not survive an edit of the row it names.

Within one session a load has more than re-derivation:
`TraceIDIssuer.recordSaved` keeps the ids each section file was last saved
with, and a load of those same bytes gets them back before anything is
derived. So in a session an id survives a save and a load whatever the row's
content, as long as the trace held it when the section was saved (an edit
that replaces the trace, as `editTraceAttributes` does, gives it a new one).
A section file changed by anything else gets no ids back for the rest of the
session (`TraceIDIssuer.restoreForSection`). The measurement above is what a
new session sees.

THE FROZEN DERIVATION -- `tid-v1`
---------------------------------
Written down before it was implemented, and frozen: changing any line of this
paragraph re-identifies every legacy trace in every series, silently, and there
is no migration back. A new scheme gets a new version string and both stay in
the code.

    version string   "tid-v1"  (`TRACE_ID_VERSION`), included IN the hashed
                     payload, so a future "tid-v2" cannot collide with a v1 id
                     derived from identical content.

    inputs           `[TRACE_ID_VERSION, section_number, contour_name, row]`
                     where `row` is the trace's **stored 8-field row**, exactly
                     as `Trace.getList(include_name=False)` produces it:
                     `[x, y, color, closed, negative, hidden, fill_mode, tags]`
                     with coordinates already rounded to 7 decimal places and
                     tags already sorted. The stored row is used rather than the
                     in-memory attributes precisely because it is canonical:
                     two opens of one file produce byte-identical rows, and the
                     tag set's iteration order -- which is not stable across
                     processes -- has been replaced by a sorted list. Handing
                     this function the in-memory `tags` **set** instead is the
                     mistake this paragraph exists to prevent, and since the
                     serialization below carries no `default=`, that mistake now
                     raises `TypeError` rather than hashing one process's
                     iteration order.

    salt             an integer counted up from 0, prepended to the payload as
                     `f"{salt}\\x00{payload}"`. Salting resolves a genuine
                     duplicate: two traces on one section can share a contour, a
                     color and a point list, and they still need two ids.

    serialization    `json.dumps(inputs, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True)`. `ensure_ascii` keeps the bytes
                     independent of any locale; `separators` removes the
                     whitespace `json` would otherwise vary. There is
                     deliberately **no `default=`**: a row carrying a type
                     `json` cannot encode raises `TypeError` rather than
                     degrading to that value's `str`. `Flag.deriveID` does pass
                     `default=str`, and that divergence is the point --- a
                     stringified value is only as stable as its `__str__`, so
                     the hatch admits process-dependent bytes (a `set`'s
                     iteration order, an object's `repr` memory address) into a
                     digest declared frozen, silently. The refusal does not
                     overshoot, but the bar is NOT "what the save path
                     accepts": the real save writes `fast_dumps`
                     (`Section.save`, and every leaf of the `.jser` writer),
                     which is orjson-first with a stdlib fallback, and orjson
                     natively encodes values this recipe refuses (`datetime`,
                     `date`, `time`, `UUID`, a dataclass). The bar is that no
                     live producer emits such a value --- `Trace.getList`
                     writes only JSON-native types --- and an orjson-native
                     value does not survive a save/load round trip as itself:
                     it is read back as a JSON string, which derives fine. So
                     no row persisted in any real `.jser` can present one at
                     migration time, and no persisted trace's id moves.

    hash             `hashlib.blake2b(payload_bytes, digest_size=8)`, i.e. 64
                     bits, read big-endian as an unsigned integer.

    encoding         base62 over `TRACE_ID_ALPHABET` (A-Z, then a-z, then 0-9),
                     **least-significant digit first**, fixed width
                     `TRACE_ID_LENGTH` = 11 characters. Least-significant-first
                     is the convention `Flag.deriveID` already uses; matching it
                     means a trace id and a flag id are read the same way. 11
                     characters because 62**11 > 2**64 > 62**10.

`TRACE_ID_ALPHABET` is a frozen copy of `flag.possible_chars` rather than an
import of it, because the derivation cannot depend on a constant another module
is free to reorder -- reordering it would change every derived id. The two are
pinned equal by a test, so a change to either is reported rather than silently
absorbed.

WIDTH, SCOPE AND COLLISION POLICY
---------------------------------
**64 random bits, base62, series-global.** At the largest dataset on record
(8,676,366 traces) a 6-character flag-width id expects ~663 collisions drawn
series-globally; 64 bits expects 2.0e-6 at that scale. Uniqueness is enforced
**across the series**, not per section as flags do it, because a merge crosses
sections and files.

Collision policy, and the two halves are deliberately different:

* **at issue** -- refuse and reissue. `TraceIDIssuer.issue` draws again until
  the id is not spoken for. It owns the series' id index, so this is a set
  lookup.
* **at load and at merge** -- detect and **report by name**, never silently
  adopt and never silently reissue. `TraceIDIssuer.adopt` returns `False` and
  records the clash in `collisions`; reissuing at load is exactly the recorded
  flag failure, and adopting quietly is how a merge loses an edit.

WHAT THIS MODULE DELIBERATELY DOES NOT DO
-----------------------------------------
* It does not touch `Trace`, `Contour` or `Section`. No `Trace.copy()` change
  and no new `Trace.duplicate()`: the carry rules live in the columnar store,
  which is where a row's id is actually held.
* It decides nothing about **split-object** traces (`Series` split, renamed
  `_{n}`) or **palette** traces. Those two rows of the carry table are
  semantics still to be decided, and they are unimplemented on purpose.
* It writes no byte to disk.
"""

import hashlib
import json
import secrets
import sys

try:
    import meteorjson as orjson
    _HAVE_ORJSON = True
except ImportError:  # pragma: no cover - meteorjson is a listed dependency
    orjson = None
    _HAVE_ORJSON = False


## The version string of the derivation below. It is part of the hashed payload.
## Changing the derivation means adding a version, not editing this one.
TRACE_ID_VERSION = "tid-v1"

## Frozen. See the module docstring: a copy of `flag.possible_chars` rather than
## an import, because a derived id must not move when another module reorders a
## constant. `tests/test_trace_id_issuer.py` pins the two equal.
TRACE_ID_ALPHABET = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
)

## 64 bits, per the width decision. 62**11 = 5.2e19 > 2**64 = 1.8e19 > 62**10.
TRACE_ID_BITS = 64
TRACE_ID_LENGTH = 11

## How many salts a derivation tries before giving up. `Flag.deriveID` has no
## cap; this module raises, because a random id produced by a migration is the
## failure `Flag.deriveID`'s own docstring records. Reaching the limit means
## blake2b collided 1000 times on one input, which is not a case to paper over.
DERIVATION_MAX_SALT = 1000


def canonicalJSON(obj) -> str:
    """The frozen tid-v1 serialization of `obj`, as fast as it can be made.

    The contract is `json.dumps(obj, sort_keys=True, separators=(",", ":"),
    ensure_ascii=True)`, byte for byte, because the bytes are what gets hashed.
    orjson produces the same bytes for everything a trace row holds, with
    three known exceptions, all detectable from its output: a non-ASCII
    character (json escapes it as \\uXXXX, orjson emits it raw, so the
    ASCII decode fails), the DEL character 0x7f (json escapes it, orjson
    does not), and a float below 1e-4 (json writes 1e-05 or 4.9e-08, orjson
    writes 0.00001 or 4.9e-8: a decimal form starting "0.0000", or an
    exponent without the zero padding; every such output carries "e-" or
    "0.0000"). Positive exponents agree (1e+16, 1.5e+300), checked over
    200,000 random floats from 1e-30 to 1e30 and every ASCII character. Any
    such case, or anything orjson refuses, falls back to json. Measured on a
    99,207-trace series: 3.5 s of json.dumps became 0.24 s, and every one of
    the 99,207 strings was identical.
    """
    if _HAVE_ORJSON:
        try:
            out = orjson.dumps(obj, option=orjson.OPT_SORT_KEYS).decode("ascii")
        except (TypeError, ValueError):
            out = None
        else:
            if "e-" in out or "0.0000" in out or "\x7f" in out:
                out = None
        if out is not None:
            return out
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def encodeTraceID(n: int) -> str:
    """Render a non-negative integer as a fixed-width base62 trace id.

    Least-significant digit first, `TRACE_ID_LENGTH` characters, zero-padded
    with the alphabet's first character. Frozen; see the module docstring.

        Params:
            n (int): the value to encode, 0 <= n < 62**TRACE_ID_LENGTH
        Returns:
            (str): an 11-character id
    """
    if n < 0:
        raise ValueError(f"trace id value must be non-negative, got {n}")
    limit = len(TRACE_ID_ALPHABET) ** TRACE_ID_LENGTH
    if n >= limit:
        raise ValueError(
            f"trace id value {n} does not fit in {TRACE_ID_LENGTH} base62 digits"
        )
    out = []
    for _ in range(TRACE_ID_LENGTH):
        n, i = divmod(n, len(TRACE_ID_ALPHABET))
        out.append(TRACE_ID_ALPHABET[i])
    return "".join(out)


def decodeTraceID(trace_id: str) -> int:
    """Recover the integer a trace id encodes.

    The inverse of `encodeTraceID`, and the reason the encoding is testable
    rather than merely plausible.

        Params:
            trace_id (str): an id produced by `encodeTraceID`
        Returns:
            (int): the encoded value
    """
    if not isinstance(trace_id, str):
        raise ValueError(f"a trace id must be a string, got {trace_id!r}")
    if len(trace_id) != TRACE_ID_LENGTH:
        raise ValueError(
            f"a trace id is {TRACE_ID_LENGTH} characters, got {len(trace_id)}: "
            f"{trace_id!r}"
        )
    n = 0
    for ch in reversed(trace_id):
        i = TRACE_ID_ALPHABET.find(ch)
        if i < 0:
            raise ValueError(f"{ch!r} is not a base62 trace-id character")
        n = n * len(TRACE_ID_ALPHABET) + i
    return n


def deriveTraceID(section_number: int, contour_name: str, row: list,
                  taken=(), row_json: str = None) -> str:
    """Derive a trace's id from its own stored content. Frozen as `tid-v1`.

    For traces that already exist when a series first acquires ids: the result
    is the same in every process that reads the same file, with no save
    required. See the module docstring for the frozen inputs.

    **A re-derivation moves a trace's id when the trace's content has moved.**
    The id is a pure function of the row, so an edit, a save and a reload derive
    a new one and leave the superseded id spoken for in `taken`. Unchanged
    content is not re-hashed at all -- `TraceIDIssuer.deriveForSection` answers a
    repeated derivation from its own record -- so a reload of an untouched
    section is stable, and only a content change moves an id. Stability ACROSS an
    edit is not achievable by deriving: it needs the id to be persisted and read
    back, which is the keyed-row format and not this slice. The module docstring
    records why the two properties cannot both hold here.

        Params:
            section_number (int): the section the trace sits on
            contour_name (str): the contour's name (the dict key, i.e. the
                trace's own name)
            row (list): the trace's stored 8-field row, as
                `Trace.getList(include_name=False)` produces it
            taken (iterable): ids already spoken for in this SERIES, so a
                derived id never displaces one. A `set` or `frozenset` is
                membership-tested in place; any other iterable is copied into
                one first (see below).
            row_json (str): the row's canonicalJSON, when the caller already
                has it. deriveForSection builds it for its own record and
                hands it in, so the row is serialized once per load, not
                twice. The payload assembled from it is byte-identical to the
                one built from the row: a canonical JSON list is its
                elements' canonical JSON joined by commas.
        Returns:
            (str): the derived id, `TRACE_ID_LENGTH` base62 characters
    """
    ## Normalize only when the caller did not already hand us a hashed
    ## container. This function never mutates `taken` -- it only tests
    ## membership -- so testing the caller's own set directly is equivalent, and
    ## copying it is not: `deriveForSection` passes the SERIES-wide index once
    ## per trace, so an unconditional `set(taken)` copies n ids n times and
    ## makes migrating a series quadratic in its own trace count -- measured
    ## 0.888 s at 16k traces and projected ~91 s at the 161,767-trace dataset on
    ## record, against a flat ~3 us/trace once the copy is conditional (ledger
    ## row TID.derive.section32k). The branch cannot move an id for any `taken`
    ## that honors set semantics: `x in some_set` and `x in set(some_set)` agree
    ## whenever the container's membership test agrees with its own elements.
    ## A `set` SUBCLASS whose `__contains__` contradicts what it iterates is the
    ## one input the two arms answer differently -- it is not a container of ids
    ## under this parameter's documented contract, no producer of one exists in
    ## this codebase, and the boundary is documented here rather than guarded
    ## against.
    ##
    ## The copy is kept for every other iterable rather than dropped, because
    ## `taken` is documented as an *iterable* and a one-shot one must not be
    ## consumed by the membership tests: `x in generator` advances it, so the
    ## salt loop's second probe would see an exhausted iterator, find nothing
    ## taken, and hand back an id the caller already holds.
    if not isinstance(taken, (set, frozenset)):
        taken = set(taken)
    if row_json is None:
        payload = canonicalJSON([TRACE_ID_VERSION, section_number, contour_name, row])
    else:
        payload = _derivationPayload(section_number, contour_name, row_json)
    for salt in range(DERIVATION_MAX_SALT):
        trace_id = _saltedID(payload, salt)
        if trace_id not in taken:
            return trace_id
    raise RuntimeError(
        f"{DERIVATION_MAX_SALT} derivations of a trace id on section "
        f"{section_number}, contour {contour_name!r} all collided. Falling back "
        f"to a random id here would reintroduce the failure Flag.deriveID "
        f"documents, so this raises instead."
    )


def _derivationPayload(section_number: int, contour_name: str, row_json: str) -> str:
    """The tid-v1 payload, from the row's canonicalJSON: the bytes
    `canonicalJSON([TRACE_ID_VERSION, section_number, contour_name, row])`
    gives, since a canonical JSON list is its elements' joined by commas."""
    return "[%s,%s,%s,%s]" % (
        canonicalJSON(TRACE_ID_VERSION), canonicalJSON(section_number),
        canonicalJSON(contour_name), row_json,
    )


def _saltedID(payload: str, salt: int) -> str:
    """The id `deriveTraceID` tries at `salt`."""
    digest = hashlib.blake2b(
        f"{salt}\x00{payload}".encode("utf-8"),
        digest_size=TRACE_ID_BITS // 8,
    ).digest()
    return encodeTraceID(int.from_bytes(digest, "big"))


def firstDerivedID(section_number: int, contour_name: str, row_json: str) -> str:
    """The id `deriveTraceID` gives a row when no id is taken (salt 0).

    A worker process of a series open works this out with no issuer, and
    `TraceIDIssuer.deriveForSection` takes it when it is free in the series
    (`first_ids`), which is the id `deriveTraceID` would have returned.
    """
    return _saltedID(_derivationPayload(section_number, contour_name, row_json), 0)


class TraceIDIssuer():
    """The series' id index: issues new ids, adopts read ones, derives legacy.

    One issuer per series, because uniqueness is series-global. It is the only
    thing that knows which ids are spoken for, which is what makes
    refuse-and-reissue a set lookup rather than a scan.
    """

    def __init__(self, taken=(), bits_source=None):
        """Create an issuer.

            Params:
                taken (iterable): ids already in use in this series
                bits_source (callable): returns `TRACE_ID_BITS` random bits as
                    an int. Defaults to `secrets.randbits`, which is the right
                    source for an identity; tests inject a deterministic one.
        """
        self._taken = set(taken)
        self._bits_source = bits_source or (lambda: secrets.randbits(TRACE_ID_BITS))
        self._collisions = []
        ## Every id this issuer has DERIVED, keyed on the derivation's own
        ## inputs: (section number, contour name, the row's canonical JSON),
        ## valued with the ids in within-contour occurrence order (a list,
        ## because two byte-identical rows in one contour are two traces and
        ## hold two ids). See `deriveForSection` for why re-derivation must
        ## answer from this record rather than from `_taken`.
        self._derivations = {}
        ## The same record for ids ADOPTED off a file's own rows, keyed and
        ## valued identically. `adoptForSection` needs it for the reason
        ## `deriveForSection` needs its own: `Series.loadSection` builds a fresh
        ## `Section` every call, so one section's rows are re-read again and
        ## again in a session, and the second read of a row whose id was adopted
        ## on the first would find that id in `_taken` and report the trace as
        ## clashing with itself.
        self._adoptions = {}
        ## Ids a file offered that could not be decoded, as (id, name) pairs.
        self._malformed = []
        ## The ids each section file was last written with by this session:
        ## {section number: (digest of the bytes written, {contour name:
        ## [id per row, in row order]})}. See `recordSaved`.
        self._saved = {}
        ## The digest of each section file as this session last read or
        ## wrote it, and the sections whose file has since been changed by
        ## something else. See `restoreForSection`.
        self._known = {}
        self._changed_outside = set()
        ## The ids `deriveForSection` last gave each section file, by the
        ## file's digest: {section number: (digest, (id, ...))}, the ids in
        ## the derivation's own walk order. See `deriveForSection`.
        self._derived_files = {}

    @property
    def taken(self) -> frozenset:
        """The ids spoken for in this series."""
        return frozenset(self._taken)

    @property
    def collisions(self) -> tuple:
        """Every clash seen at load or merge, as (id, name) pairs.

        Reported by name rather than resolved, per the acceptance bar: anything
        that needed a rule to resolve is told to the user.
        """
        return tuple(self._collisions)

    @property
    def malformed(self) -> tuple:
        """Every unreadable id a file offered, as (id, name) pairs.

        Separate from `collisions` because the two are different faults with
        different causes: a collision means two traces claim one identity, which
        is a merge hazard; a malformed id means the bytes in the file are not an
        id at all, which is a hand-edited or foreign file.

        Kept rather than raised, and this is the deliberate half. `adopt` calls
        `decodeTraceID`, which rejects a malformed id loudly, and letting that
        reach the caller would make a single bad character in a single row turn
        a whole series into a file that cannot be opened. The row's id is
        discarded, an id is derived for the trace instead exactly as for a row
        that carried none, and the fault is recorded here. Every trace still
        loads; nothing is silently believed.
        """
        return tuple(self._malformed)

    def issue(self) -> str:
        """Issue a fresh opaque id for a trace being created now.

        Refuse-and-reissue: draws again while the drawn id is spoken for. At 64
        bits against any real series that loop does not run twice, but the index
        exists anyway and checking it is free.

            Returns:
                (str): an id no other trace in this series holds
        """
        for _ in range(DERIVATION_MAX_SALT):
            trace_id = encodeTraceID(self._bits_source())
            if trace_id not in self._taken:
                self._taken.add(trace_id)
                return trace_id
        raise RuntimeError(
            f"{DERIVATION_MAX_SALT} draws of a {TRACE_ID_BITS}-bit trace id all "
            f"landed on an id already in use; the id source is not random."
        )

    def adopt(self, trace_id: str, name: str) -> bool:
        """Register an id that arrived from a file or from another series.

        Detect and report, never silently reissue and never silently adopt: a
        second claim on one id is recorded in `collisions` and refused. The
        caller decides what to tell the user; this method's contract is only
        that the clash cannot pass unnoticed.

            Params:
                trace_id (str): the id read in
                name (str): the object name to report the clash under
            Returns:
                (bool): True if the id was free and is now registered
        """
        decodeTraceID(trace_id)  # rejects a malformed id loudly
        if trace_id in self._taken:
            self._collisions.append((trace_id, name))
            return False
        self._taken.add(trace_id)
        return True

    def adoptForSection(
            self, section_number: int, contours: dict, stored_ids: dict,
            row_jsons=None,
        ) -> dict:
        """Adopt the ids a section file stored on its own rows.

        The counterpart of `deriveForSection` and deliberately its mirror image:
        derivation invents an identity for a row that has none, adoption honors
        one the file already asserts. A row is only ever handled by one of them,
        which is why the caller runs this FIRST and passes the rows it adopted
        to `deriveForSection`'s `skip`.

        The order matters and getting it wrong is not subtle. An id written by
        this build is the id this build DERIVES for that row, so deriving first
        would put the row's own id into `_taken` and `adopt` would then report
        every single row of a file as clashing with itself.

        REPEATED LOADS MUST NOT REPORT A ROW AS CLASHING WITH ITSELF
        -----------------------------------------------------------
        Same trap `deriveForSection` documents at length, same shape, same fix.
        `Series.loadSection` constructs a fresh `Section` on every call, so the
        rows of one section reach this method many times in a session. A naive
        implementation adopts on the first pass, finds the id in `_taken` on the
        second, and records a collision against a trace that is simply being
        re-read. So every adoption is recorded against the derivation's own key
        -- (section number, contour name, the row's canonical JSON) -- and a
        repeat request for the same content and the same id is answered from the
        record without consulting `_taken`.

        The key is the row's canonical JSON and not its index, so re-reading a
        section after an unrelated contour gained or lost a trace still matches.
        A row whose CONTENT changed misses the record and is adopted fresh,
        which is correct: the file is asserting that id for that content now.

            Params:
                section_number (int): the section these contours sit on
                contours (dict): {contour name: [positional 8-field row, ...]},
                    the shape `Section.updateJSON` leaves behind
                stored_ids (dict): {(contour name, index): id} lifted off the
                    file's keyed rows. Rows absent from it carried no id.
                row_jsons (list): each row's canonicalJSON in this method's
                    walk order (sorted contour names, then rows), worked out
                    already (by a worker process of a series open), or None
            Returns:
                (dict): {(contour name, index): id} for every row whose stored
                    id was accepted. A row whose id clashed or could not be
                    decoded is ABSENT, and the caller derives for it instead;
                    the fault is in `collisions` or in `malformed`.
        """
        out = {}
        if not stored_ids:
            return out
        ## Within-call occurrence count per key, so the k-th byte-identical row
        ## of a contour matches the k-th recorded adoption.
        occurrence = {}
        position = -1
        for cname in sorted(contours, key=str):
            for i, row in enumerate(contours[cname]):
                position += 1
                trace_id = stored_ids.get((cname, i))
                if trace_id is None:
                    continue
                row_json = canonicalJSON(row) if row_jsons is None else row_jsons[position]
                key = (section_number, cname, row_json)
                k = occurrence.get(key, 0)
                occurrence[key] = k + 1
                recorded = self._adoptions.setdefault(key, [])
                if k < len(recorded) and recorded[k] == trace_id:
                    ## This row, this content, this id, already adopted on an
                    ## earlier load. Not a clash.
                    out[(cname, i)] = trace_id
                    continue
                try:
                    accepted = self.adopt(trace_id, cname)
                except ValueError:
                    ## Not an id at all. Recorded and dropped rather than
                    ## raised -- see the `malformed` property for why a file
                    ## must still open.
                    self._malformed.append((trace_id, cname))
                    continue
                if not accepted:
                    print(
                        f"WARNING: Duplicate stored trace ID {trace_id!r} for "
                        f"{cname!r} on section {section_number}, trace {i + 1}; "
                        "a replacement ID will be derived.",
                        file=sys.stderr,
                    )
                    continue
                while len(recorded) <= k:
                    recorded.append(None)
                recorded[k] = trace_id
                out[(cname, i)] = trace_id
        return out

    def deriveForSection(
            self, section_number: int, contours: dict, skip=(), digest=None,
            row_jsons=None, first_ids=None,
        ) -> dict:
        """Derive ids for every trace of one section, deterministically.

        Sorted iteration over contour names -- `sorted(contours, key=str)`, the
        same canonical order `Section.getDict` writes -- so the salt a duplicate
        row receives does not depend on dict insertion order, and two opens of
        one file agree. The `taken` set is the SERIES', not the section's, so a
        derived id cannot collide with one already issued on another section.

        RE-DERIVATION IS ANSWERED FROM THE ISSUER'S OWN RECORD, NOT RE-HASHED
        ---------------------------------------------------------------------
        `Series.loadSection` constructs a fresh `Section` object on every call
        -- there is no cache -- so one section's rows reach this method again
        and again within a single session. Deriving them naively each time
        would be a disaster in slow motion: the first load registers every
        salt-0 id in `_taken`, so the second load of the *byte-identical*
        content finds each id spoken for, salt-bumps past it, and hands every
        trace on the section a DIFFERENT id -- a birth certificate reissued by
        a scroll -- while `_taken` grows by a section's worth of orphans per
        load. So every id this issuer derives is recorded against the
        derivation's own inputs, and a repeated request for the same inputs
        returns the same answer without consulting `_taken` at all. The frozen
        `tid-v1` recipe is untouched: fresh content still hashes exactly as
        the module docstring specifies, and two independent processes agree
        because their first derivations run identically. Content that CHANGED
        between loads (an edited row, after a save rewrote the section file)
        misses the record and derives fresh, which is correct: with nothing
        persisted yet, a changed row is indistinguishable from a new trace.
        The superseded ids stay in `_taken` -- an id once handed out is spoken
        for, per the module's collision policy -- so the record's growth is
        bounded by the distinct row contents seen, not by the load count.

        WHAT THE RECORD COSTS
        ---------------------
        The key retains each row's full canonical JSON for the life of the
        `Series`, which is close to a second in-memory copy of the series' whole
        uncompressed row payload: measured on the 276-section, 125,218-row
        dataset, 125,218 keys retaining 49,736,142 characters (47.4 MiB, 53.3 MiB
        counting `str` overhead) against a 50.6 MB `.jser`. Bounded by distinct
        contents rather than by load count is not the same as bounded: an
        EDITING session grows it, because every edited version of a row that
        reaches the section file and is then reloaded adds a permanent key
        holding that version's JSON, and nothing evicts. The record becomes
        droppable once an id is persisted and can simply be read back.

        THE SAME FILE AGAIN SKIPS THE WALK
        ----------------------------------
        Answering from the record still serializes every row to find its key,
        about 0.1 s a section on DW09, and paging reloads the same files over
        and over (the series-open pass has already loaded each one once). So
        when the caller passes the file's `digest` and nothing is skipped, the
        ids are also kept per section, in walk order, and a later call with the
        same digest returns them without the walk. That is the answer the walk
        would give: the same digest is the same bytes, so the same rows, and
        each key's record is only ever appended to, so positions 0..k-1 of a
        key still hold the ids the first walk read or wrote there. One entry
        per section, replaced by the next file seen, holding references to
        strings the record already holds.

            Params:
                section_number (int): the section these contours sit on
                contours (dict): {contour name: [stored 8-field row, ...]}, the
                    shape `Section.getDict()["contours"]` has
                skip (container): (contour name, index) pairs NOT to derive for,
                    because the file already asserted an id for them and
                    `adoptForSection` accepted it. Such a row is absent from the
                    result. Deriving for it anyway would be worse than wasteful:
                    the derived id would be registered in `_taken` beside the
                    adopted one, so the row would burn two identities and every
                    later derivation on the series would salt past a value no
                    trace holds.
                digest (bytes): `sectionFileDigest` of the file `contours`
                    was read from, or None. Only used when `skip` is empty.
                row_jsons (list): each row's canonicalJSON in the walk order
                    (sorted contour names, then rows, skipped rows included),
                    worked out already by a worker process of a series open,
                    or None to serialize here
                first_ids (list): with `row_jsons`, each row's
                    `firstDerivedID` in the same order. Taken when it is free,
                    which is what `deriveTraceID` returns then; when it is
                    taken, `deriveTraceID` salts past it as without it.
            Returns:
                (dict): {(contour name, index within contour): id}
        """
        names = sorted(contours, key=str)
        if digest is not None and not skip:
            known = self._derived_files.get(section_number)
            if known is not None and known[0] == digest:
                ids = known[1]
                if len(ids) == sum(len(contours[cname]) for cname in names):
                    out = {}
                    position = 0
                    for cname in names:
                        for i in range(len(contours[cname])):
                            out[(cname, i)] = ids[position]
                            position += 1
                    return out
        out = {}
        ## Within-call occurrence count per derivation key, so the k-th
        ## byte-identical row of a contour maps to the k-th recorded id.
        occurrence = {}
        position = -1
        for cname in names:
            for i, row in enumerate(contours[cname]):
                position += 1
                if (cname, i) in skip:
                    continue
                ## The same canonical serialization the derivation itself uses
                ## (and the same refusal: a row carrying a type json cannot
                ## encode raises TypeError here, exactly as deriveTraceID
                ## would).
                row_json = canonicalJSON(row) if row_jsons is None else row_jsons[position]
                key = (section_number, cname, row_json)
                k = occurrence.get(key, 0)
                occurrence[key] = k + 1
                recorded = self._derivations.setdefault(key, [])
                if k < len(recorded):
                    trace_id = recorded[k]
                else:
                    if first_ids is not None and first_ids[position] not in self._taken:
                        trace_id = first_ids[position]
                    else:
                        trace_id = deriveTraceID(
                            section_number, cname, row, self._taken, row_json=row_json
                        )
                    self._taken.add(trace_id)
                    recorded.append(trace_id)
                out[(cname, i)] = trace_id
        if digest is not None and not skip:
            self._derived_files[section_number] = (digest, tuple(out.values()))
        return out

    def recordSaved(self, section_number: int, digest, ids_by_contour) -> None:
        """Remember the ids a section file was just written with.

        The working copy stores positional rows with no ids, so a section
        loaded again would otherwise get its ids by derivation, which hands
        identical rows their ids in row order and gives an edited row a new
        one. A clean-up row that noted a trace's id at its scan could then not
        find that trace after a save in between. This record lets
        `restoreForSection` give the same rows their same ids back, for as
        long as this issuer lives: one session.

        A later save of the section replaces the record, so it holds one entry
        per section and one id per saved row, each id a reference to a string
        the store already holds.

            Params:
                section_number (int): the section written
                digest (bytes): `sectionFileDigest` of the bytes written
                ids_by_contour (dict): {contour name: [id, ...]} in the row
                    order written, or None when the save could not name every
                    row's id
        """
        self._known[section_number] = digest
        if ids_by_contour is None or section_number in self._changed_outside:
            self._saved.pop(section_number, None)
        else:
            self._saved[section_number] = (digest, ids_by_contour)

    def restoreForSection(
            self, section_number: int, digest, contours: dict
        ):
        """The ids a section file was last saved with, if it is that file.

        Called on every load. A file whose bytes are not the ones this
        session last read or wrote was changed by something else, and from
        then on, for the rest of the session, the section gets no ids back:
        ids derived after an outside change are handed out by row order, so
        an identical survivor of a deleted trace can wear the deleted trace's
        id, and a saved record built from such ids would carry the mistake
        on. Only ids given back here are proof of which trace is which.

            Params:
                section_number (int): the section loaded
                digest (bytes): `sectionFileDigest` of the bytes read
                contours (dict): {contour name: [stored row, ...]}, as
                    `Section.updateJSON` left them
            Returns:
                (dict): {(contour name, index): id} for every row, or None
                    when this session did not write these exact bytes, the
                    file was changed outside it, or the rows no longer line
                    up with the ones written
        """
        known = self._known.get(section_number)
        if known is not None and known != digest:
            self._changed_outside.add(section_number)
            self._saved.pop(section_number, None)
        self._known[section_number] = digest
        saved = self._saved.get(section_number)
        if saved is None or saved[0] != digest:
            return None
        ids_by_contour = saved[1]
        if set(ids_by_contour) != {c for c in contours if contours[c]}:
            return None
        out = {}
        for cname, ids in ids_by_contour.items():
            if len(ids) != len(contours[cname]):
                return None
            for i, trace_id in enumerate(ids):
                out[(cname, i)] = trace_id
        return out

    def sectionRecord(self, section_number: int) -> tuple:
        """What this issuer holds for one section file, for
        `putBackSectionRecord`: the digest last read or written, the ids it
        was saved with, the ids last derived for it, and whether it was
        changed outside this session."""
        return (
            tuple(
                record.get(section_number, _NONE)
                for record in (self._known, self._saved, self._derived_files)
            ),
            section_number in self._changed_outside,
        )

    def putBackSectionRecord(self, section_number: int, record: tuple) -> None:
        """Put back what `sectionRecord` gave for a section whose file was
        put back to the bytes it had then (a failed trace import), so its
        next load gives its traces the ids they had and is not taken for a
        change made outside this session."""
        values, changed_outside = record
        for kept, value in zip((self._known, self._saved, self._derived_files), values):
            if value is _NONE:
                kept.pop(section_number, None)
            else:
                kept[section_number] = value
        if changed_outside:
            self._changed_outside.add(section_number)
        else:
            self._changed_outside.discard(section_number)


## No entry for a section, in TraceIDIssuer.sectionRecord
_NONE = object()


def sectionFileDigest(data: bytes) -> bytes:
    """A digest of a section file's bytes, for `TraceIDIssuer.recordSaved`."""
    return hashlib.blake2b(data, digest_size=16).digest()


class ChangedOutside(Exception):
    """A file was not replaced, as another program changed it."""


def changedOutside(path: str, digest: "bytes | None") -> bool:
    """True if a working file no longer has the bytes with this digest. Not if
    the file is gone: a save then replaces nothing."""
    try:
        with open(path, "rb") as f:
            return digest is not None and sectionFileDigest(f.read()) != digest
    except FileNotFoundError:
        return False
