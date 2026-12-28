"""Save, close and export a series through its local store, behind the switch.

Works only for a series whose open came from its store or kept one
(store_open.py). With PYRECON_HYBRID_STORE off a series holds no store, so the
checks Save, close and the File menu make here find none and return. That open
hands the store to the series, which holds it (and its lock) until it closes,
so no other window writes the store meanwhile.

Two ways to save, picked by `saveMode` (an internal value, not a setting):

  * ``store`` (the default): Save writes the store alone. The .jser is
    written from the store when the series closes, or by File > Export
    series > To .jser now, and only when the store is ahead of it. The
    automatic backup is made then, not at Save.
  * ``jser``: Save writes the .jser as today. Then the store takes the
    sections whose working files changed, the series and the log, and records
    the new file's sha256 and splice index, so the next open comes from the
    store.

The store holds each section as an open of the .jser just saved writes it
(an open migrates every section it reads: Section.updateJSON, and gives a
section with no mag the one its other sections use: seriesMag). For nearly
every section that is its working file, byte for byte. A store-only Save
keeps only sections for which it is, so the .jser written from the store is
the file today's Save writes from the working folder, and it splices the same
way: a section is keyed by the sha256 of its working file's bytes, as
`JserSplice` keys it.

The object-list numbers of a section that changed are measured again from its
saved file, as a full open of the new .jser measures them, alignments
replayed in section order (store_open._Alignments). So are the numbers of a
section that did not change but whose objects a full open would now measure
in another transform (a fixed alignment changed or was cleared).

When the store cannot hold a Save exactly (a section an open would migrate
again, a working file that changed while it was saved, a store that cannot
be written), it gives up its claim on the .jser, so the next open is today's
and keeps the store again, and the series lets go of it. A store-only Save
then writes the .jser as today instead, so no Save is ever lost to the store.
"""

import hashlib
import os
import sqlite3

import numpy as np

from PyReconstruct.modules.constants import fast_loads, fast_dumps
from PyReconstruct.modules.constants.jser_splice import KeyedSection, section_digest

## Picks how Save writes: "jser" or "store" (tests and benchmarks; no setting)
ENV_MODE = "PYRECON_HYBRID_STORE_SAVE"
MODE_JSER = "jser"
MODE_STORE = "store"
DEFAULT_MODE = MODE_STORE

## One row per saved section: the sha256 of the working file's bytes it was
## stored from; whether the stored section is what an open of a .jser holding
## those bytes writes (`opens_alike`); and whether it is those bytes
## (`as_working`)
KEYS_SCHEMA = """
CREATE TABLE IF NOT EXISTS section_key(
    snum INTEGER PRIMARY KEY,
    key BLOB NOT NULL,
    opens_alike INTEGER NOT NULL,
    as_working INTEGER NOT NULL
)
"""

## meta: the import and the .jser (imported_utc and jser_sha256) the
## section_key rows were recorded for, written with them. A build that
## imports without keeping keys changes both and leaves this, so keys of an
## older import are never taken for its rows
META_KEYS_FOR = "keys_for"
## meta: "1" while the store holds a Save the .jser lacks (hybrid_store.py)
META_DIRTY = "dirty"
## meta: when the store last took a Save the .jser lacks (UTC)
META_SAVED = "saved_utc"
## meta: the sha256 of the .jser `writeJser` is writing, kept from just before
## the file is put in place until the store records it (store_recovery.py).
## A failed write and every later Save drop it: it names one Save's .jser
META_WRITING = "writing_sha256"
## meta: with META_WRITING, when that .jser has a section taken from another
## source than the store (`writeJser`): its sha256 again, else absent. The
## store's own row is not that section, so recovery gives up the store's
## claim on that file rather than record it (store_recovery.finishWrite)
META_REPAIRED = "repaired_sha256"
## meta: the .jser a store with no .jser of its own was written out to
## (store_recovery.py); a later Save drops it
META_WRITTEN_OUT = "written_out"


class NotKept(Exception):
    """The store cannot hold this Save exactly."""


def saveMode() -> str:
    """How Save writes with the store on: MODE_STORE unless ENV_MODE says "jser"."""
    return MODE_JSER if os.environ.get(ENV_MODE) == MODE_JSER else DEFAULT_MODE


## ---------------------------------------------------------------------------
## the store a series holds
## ---------------------------------------------------------------------------

def attach(series, held):
    """Give the series the store its open came from or kept (a StoreForOpen)."""
    series._local_store = held


def heldStore(series):
    """The StoreForOpen the series holds, or None."""
    return getattr(series, "_local_store", None)


def guardsJser(series) -> bool:
    """A failed close can leave the series open without its store, and a
    working folder resumed after a crash may not take it: the folder's record
    of its .jser is checked then (working_baseline.py)."""
    from . import working_baseline

    return (
        heldStore(series) is not None or bool(getattr(series, "_recovered_jser", None))
        or working_baseline.expected(series) is not None
    )


def release(series):
    """Let go of the series' store, if it holds one."""
    held = heldStore(series)
    if held is not None:
        series._local_store = None
        held.close()


def savesToStoreOnly(series) -> bool:
    """True when Save writes the series' store and not its .jser."""
    return heldStore(series) is not None and saveMode() == MODE_STORE


def ahead(series) -> bool:
    """True when the series' store holds a Save its .jser lacks."""
    held = heldStore(series)
    if held is None:
        return False
    try:
        return held.store.meta(META_DIRTY) == "1"
    except sqlite3.Error as e:
        _raiseIfBug(e)
        # the store cannot say: the .jser is written, as a Save would
        return True


def closing(series):
    """Before the series closes: write its .jser if the store is ahead, let go of it.

    A write that fails raises, and the series keeps its store and its working
    folder, so nothing it saved is lost.
    """
    if heldStore(series) is None:
        return
    if ahead(series):
        writeJser(series, recover=True)
    release(series)


## ---------------------------------------------------------------------------
## keys
## ---------------------------------------------------------------------------

def openedSection(raw : bytes, snum : int, section_data=None, missing_mag=None):
    """The section an open of a .jser that holds these working-file bytes writes.

    What Series._unpackJser does to a section it reads from a .jser, but for
    locking its alignment (an open from the store does that too). None when
    that open would rename objects: it renames them in the series too.

        Params:
            section_data (dict): `raw` already parsed, changed here; or None
            missing_mag (float): for a section with no mag, the one that open
                gives it, from the other sections of the .jser (seriesMag);
                None leaves Section.updateJSON's default
    """
    from .section import Section, hasMag

    if section_data is None:
        section_data = fast_loads(raw)
    fill = missing_mag is not None and isinstance(section_data, dict) and not hasMag(section_data)
    stored_ids : dict = {}
    if Section.updateJSON(section_data, snum, stored_ids=stored_ids):
        return None
    if stored_ids:
        Section.reattachTraceIDs(section_data, stored_ids)
    if fill:
        # after updateJSON, as that open sets it
        section_data["mag"] = missing_mag
    return section_data


def opensAlike(raw : bytes, snum : int, section_data=None) -> bool:
    """True when an open of a .jser holding a working file writes it back as it is."""
    opened = openedSection(raw, snum, section_data)
    return opened is not None and fast_dumps(opened) == raw


def recordKeys(store, keys : dict):
    """Keep each section's key, as `keys` gives it (snum -> (key, opens alike)).

    The import stores each working file as it is. Called inside its last
    transaction (store_open.importOpened).
    """
    store.con.execute(KEYS_SCHEMA)
    store.con.execute("DELETE FROM section_key")
    store.con.executemany(
        "INSERT INTO section_key(snum, key, opens_alike, as_working) VALUES (?, ?, ?, 1)",
        [(snum, key, int(alike)) for snum, (key, alike) in sorted(keys.items())],
    )
    noteKeys(store)


def _keysFor(store):
    from . import store_open

    imported, digest = store.meta("imported_utc"), store.meta(store_open.META_SHA)
    return None if imported is None or digest is None else f"{imported} {digest}"


def noteKeys(store):
    """Record that the section keys name the rows of this import and .jser
    (META_KEYS_FOR), in the transaction that records the keys."""
    store.setMeta(META_KEYS_FOR, _keysFor(store))


def recordJserSha(store, digest):
    """Record the sha256 of the .jser the store now holds. Keys current
    before stay current; keys that were not stay so."""
    from . import store_open

    current = keysCurrent(store)
    store.setMeta(store_open.META_SHA, digest)
    if current:
        noteKeys(store)


def keysCurrent(store) -> bool:
    """True when the store's section keys name the sections it holds (META_KEYS_FOR)."""
    current = _keysFor(store)
    return current is not None and store.meta(META_KEYS_FOR) == current


def _keys(store) -> dict:
    """snum -> (key, opens alike, as working), for every saved section."""
    store.con.execute(KEYS_SCHEMA)
    return {
        snum: (bytes(key), bool(alike), bool(working))
        for snum, key, alike, working in store.con.execute(
            "SELECT snum, key, opens_alike, as_working FROM section_key"
        )
    }


## ---------------------------------------------------------------------------
## Save
## ---------------------------------------------------------------------------

def saved(series, keys : dict, tail : dict, digest, index):
    """After Save wrote the series' own .jser: the store takes what it wrote.

        Params:
            series (Series): the series just saved
            keys (dict): section number -> the sha256 of the working file the
                save wrote for it
            tail (dict): the series and log the save wrote
            digest (str): the sha256 of the file written, or None when the
                write could not hash it (then the file is hashed here)
            index (SpliceIndex): the new file's splice index, or None
    """
    from . import store_open

    held = heldStore(series)
    if held is None:
        return
    try:
        if digest is None:
            digest = store_open.jserDigest(series.jser_fp)
        _commit(series, held, keys, tail, (digest, index))
    except (NotKept, store_open.StoreUnavailable, OSError, sqlite3.Error) as e:
        _raiseIfBug(e)
        _giveUp(series, held, e)


def saveToStore(series, keys : dict, tail : dict) -> bool:
    """A store-only Save. False when the store could not take it, and is as it was.

    On False nothing the user saved is lost: the working folder holds it, and
    the caller writes the .jser as today (`saved` then lets go of a store that
    still cannot keep it).
    """
    from . import store_open

    held = heldStore(series)
    if held is None:
        return False
    try:
        _commit(series, held, keys, tail, None)
        return True
    except (NotKept, store_open.StoreUnavailable, OSError, sqlite3.Error) as e:
        _raiseIfBug(e)
        store_open.log_note(f"Saved to {os.path.basename(series.jser_fp)}, not the local store: {e}")
        return False


def _raiseIfBug(err : Exception):
    from .store_open import _raiseIfBug as raise_if_bug
    raise_if_bug(err)


def _giveUp(series, held, err : Exception):
    """The store gives up its claim on the .jser and the series lets go of it.

    Called only once the .jser holds the Save, so nothing in the store is
    ahead of it. The next open is today's, and keeps the store again. The
    series keeps the store while a stub it backs could not be filled.
    """
    from . import store_open

    store_open.log_note(f"Local store not kept in step with {os.path.basename(series.jser_fp)}: {err}")
    try:
        dropClaim(held.store)
    except sqlite3.Error as e:
        _raiseIfBug(e)
        # left as it was, and its hash still names the last .jser it held:
        # an open reads it only for that file's bytes
    if fillStubs(series):
        release(series)


def dropClaim(store):
    """In one transaction: the store holds no .jser and no Save one lacks.

    The next open imports the .jser again. A .jser it was writing is in
    place, or none is.

        Raises:
            sqlite3.Error: the store could not be written; it is as it was
    """
    from . import store_open

    with store_open._transaction(store):
        store.setMeta(store_open.META_SHA, None)
        store.setMeta(store_open.META_STATS, None)
        store.setMeta(META_DIRTY, 0)
        store.setMeta(META_WRITING, None)
        store.setMeta(META_REPAIRED, None)


def fillStubs(series) -> bool:
    """Before the series lets go of its store mid-session: fill its stubs
    (lazy_sections.py). False when one could not be filled, noted in the log:
    the caller keeps the store, which still backs the rest."""
    from . import store_open

    try:
        series.presentAllSections()
        return True
    except OSError as e:
        store_open.log_note(
            f"Local store kept for {os.path.basename(series.jser_fp)}: not every section "
            f"could be written out from it ({e})"
        )
        return False


def _commit(series, held, keys : dict, tail : dict, written):
    """Fold a Save from the working folder into the store, in one transaction.

        Params:
            written: (sha256, SpliceIndex) of the .jser the Save wrote, or
                None for a store-only Save
        Raises:
            NotKept: the store cannot hold this Save exactly; nothing changed
    """
    from . import store_open
    from .hybrid_store import packSection
    from .section import hasMag

    store = held.store
    wdir = series.getwdir()
    stored_keys = _keys(store)
    if not _statsComplete(store) or set(stored_keys) != set(store.sectionNumbers()):
        raise NotKept("the store does not hold every section's numbers and key")

    # the sections the store must take: a working file that changed, or one
    # the store does not hold as the next open writes it
    changed = {}
    # snum -> the mag of each working file read here; None for one with no
    # mag, which an open of the .jser gives the other sections' (seriesMag)
    mags : dict = {}
    # snum -> (raw, key unchanged) of each working file with no mag, set once
    # every section's mag is known
    no_mag : dict = {}
    for snum in sorted(series.sections):
        stored = stored_keys.get(snum)
        unchanged = alike = False
        if stored is not None and stored[0] == keys[snum]:
            unchanged = True
            _, alike, working = stored
            if alike and working:
                # its stored bytes are its working file, so it has a mag:
                # every stored section has one
                continue
            if written is None:
                # held as an open writes it, so the .jser written from it
                # would not be today's
                raise NotKept(f"section {snum} is not held as it is saved")
        with open(os.path.join(wdir, series.sections[snum]), "rb") as f:
            raw = f.read()
        if section_digest(raw) != keys[snum]:
            raise NotKept(f"the working file of section {snum} changed while it was saved")
        try:
            section_data = fast_loads(raw)
        except ValueError as e:
            raise NotKept(f"the working file of section {snum} could not be read ({e})") from e
        if isinstance(section_data, dict):
            if not hasMag(section_data):
                mags[snum] = None
                no_mag[snum] = (raw, unchanged)
                continue
            mags[snum] = section_data["mag"]
        if unchanged and alike:
            # held as an open of the .jser writes it
            continue
        try:
            opened = openedSection(raw, snum, section_data)
        except ValueError as e:
            raise NotKept(f"the working file of section {snum} could not be read ({e})") from e
        if opened is None:
            raise NotKept(f"an open would rename objects in section {snum}")
        data = fast_dumps(opened)
        if written is None and data != raw:
            raise NotKept(f"an open would write section {snum} otherwise than it is saved")
        changed[snum] = (opened, data, data == raw)
    if no_mag:
        # held with the mag an open of the .jser this Save writes gives it,
        # worked out again at every Save: another section's mag may change
        stored_mags = _storedMags(store)
        missing_mag = _jserMag(series, mags, stored_mags)
        for snum, (raw, unchanged) in no_mag.items():
            if written is None:
                raise NotKept(f"an open would write section {snum} otherwise than it is saved")
            if unchanged and stored_keys[snum][1] and stored_mags.get(snum) == missing_mag:
                continue
            try:
                opened = openedSection(raw, snum, missing_mag=missing_mag)
            except ValueError as e:
                raise NotKept(f"the working file of section {snum} could not be read ({e})") from e
            if opened is None:
                raise NotKept(f"an open would rename objects in section {snum}")
            changed[snum] = (opened, fast_dumps(opened), False)
        changed = dict(sorted(changed.items()))
    dropped = sorted(set(stored_keys) - set(series.sections))

    series_bytes = fast_dumps(tail["series"])
    if fast_dumps(fast_loads(series_bytes)) != series_bytes:
        raise NotKept("the series does not read back as it was written")
    with store_open._transaction(store):
        # a .jser a close was writing holds an earlier Save than this one
        store.setMeta(META_WRITING, None)
        old_series = _opened(store.seriesData())
        new_series = _opened(fast_loads(series_bytes))
        content_changed = bool(changed or dropped) or fast_dumps(old_series) != fast_dumps(new_series)
        stats = _remeasure(series, store, changed, old_series, new_series)
        for snum in dropped:
            store._dropSection(snum)
            store.con.execute("DELETE FROM section_stats WHERE snum=?", (snum,))
            store.con.execute("DELETE FROM section_key WHERE snum=?", (snum,))
        for snum, (opened, data, as_working) in changed.items():
            header, exact, rows = packSection(snum, opened)
            store.con.execute("DELETE FROM trace WHERE snum=?", (snum,))
            store.con.execute(
                "INSERT OR REPLACE INTO section(snum, header, exact) VALUES (?, ?, ?)",
                (snum, header, exact),
            )
            store.con.executemany(
                f"INSERT INTO trace({_trace_cols()}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows
            )
            # read back as an open from the store reads it
            if fast_dumps(store.readSection(snum)) != data:
                raise NotKept(f"section {snum} does not read back from the store as it was stored")
            store.con.execute(
                "INSERT OR REPLACE INTO section_key(snum, key, opens_alike, as_working)"
                " VALUES (?, ?, 1, ?)",
                (snum, keys[snum], int(as_working)),
            )
        for snum, row in stats.items():
            store.con.execute(
                f"INSERT OR REPLACE INTO section_stats(snum, {store_open.STATS_COLS})"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (snum, *row),
            )
        # the series as the .jser holds it, so the .jser written from the
        # store is today's; an open migrates it as it migrates the .jser's
        store.con.execute("INSERT OR REPLACE INTO series(id, data) VALUES (1, ?)", (series_bytes,))
        if tail["log"] != store.logText():
            content_changed = True
            store.setLogText(tail["log"])
        if written is not None:
            digest, index = written
            store.recordJser(series.jser_fp)
            recordJserSha(store, digest)
            store.setMeta(store_open.META_SPLICE, store_open._spliceMeta(_asOpened(index, store)))
            store.setMeta(META_DIRTY, 0)
        elif content_changed:
            store.setMeta(META_DIRTY, 1)
            store.setMeta(META_SAVED, _now())
            store.setMeta(META_WRITTEN_OUT, None)


def _storedMags(store) -> dict:
    """snum -> the mag of each section the store holds, as saved."""
    from . import store_open

    return {snum: header.get("mag") for snum, header in store_open._headers(store)}


def _jserMag(series, mags : dict, stored_mags : dict) -> float:
    """The mag an open of the .jser a Save writes gives a section with none.

    seriesMag of the mags of its other sections in section order, as
    Series._unpackJser reads them: `mags` for the working files a Save read
    (None for one with no mag), the stored mag for each other section, whose
    stored bytes are its working file (`_commit`).
    """
    from .section import seriesMag

    found = []
    for snum in sorted(series.sections):
        mag = mags[snum] if snum in mags else stored_mags.get(snum)
        if mag is not None:
            found.append(mag)
    return seriesMag(found)


def _asOpened(index, store):
    """The splice index an open of the file just written records.

    That open records a section only where the file holds the working file
    it writes (jser_splice.OpenedJserIndex), so not one it writes otherwise:
    one the store holds otherwise than it was saved, or one whose alignment
    is unlocked, since every open locks it.
    """
    if index is None:
        return None
    from . import store_open
    from PyReconstruct.modules.constants.jser_splice import SpliceIndex

    locked = {snum for snum, h in store_open._headers(store) if h["align_locked"] is True}
    kept = {
        key for snum, (key, alike, working) in _keys(store).items()
        if working and snum in locked
    }
    ranges = {key: r for key, r in index.ranges.items() if key in kept}
    return SpliceIndex(index.path, index.stat_key, ranges) if ranges else None


def _statsComplete(store) -> bool:
    """True when the store holds the numbers of every section, from its last import on."""
    from . import store_open

    if store.meta(store_open.META_STATS) != store.meta("imported_utc"):
        return False
    stored = {r[0] for r in store.con.execute("SELECT snum FROM section_stats")}
    return stored == set(store.sectionNumbers())


def _trace_cols() -> str:
    from .hybrid_store import TRACE_COLS
    return TRACE_COLS


def _now() -> str:
    from .hybrid_store import _now as now
    return now()


def _opened(series_data : dict) -> dict:
    """The series an open writes for these series data (Series._unpackJser)."""
    from .series import Series

    series_data["log_set"] = []
    Series.updateJSON(series_data)
    return series_data


## ---------------------------------------------------------------------------
## the object-list numbers
## ---------------------------------------------------------------------------

def _remeasure(series, store, changed : dict, old_series : dict, new_series : dict) -> dict:
    """The stored numbers of every section a full open of the Save would measure anew.

    Both opens are replayed in section order: the one the store's numbers
    came from, and the one of this Save. A section that changed is measured;
    so is one that did not but whose objects the new open measures in
    another transform.

        Returns:
            (dict): section number -> its section_stats row, less the number
    """
    from . import store_open

    old_al = store_open._Alignments(old_series["alignment"], old_series["obj_attrs"])
    new_al = store_open._Alignments(new_series["alignment"], new_series["obj_attrs"])
    headers = dict(store_open._headers(store))
    traced = {
        snum: np.unique(np.frombuffer(cpos, dtype="<i4")).tolist()
        for snum, cpos in store.con.execute("SELECT snum, cpos FROM section_stats")
    }
    rows = {}
    for snum in sorted(set(headers) | set(series.sections)):
        old_keys = {}
        tforms = None
        if snum in headers:
            h = headers[snum]
            tforms = store_open._transforms(h)
            for p in traced[snum]:
                old_keys[h["contours"][p]] = old_al.of(h["contours"][p], tforms)
        if snum not in series.sections:
            continue
        if snum in changed:
            opened = changed[snum][0]
            header = {"contours": list(opened["contours"]), "tforms": opened["tforms"]}
        else:
            # a section the store holds: its header was read above
            assert tforms is not None
            lists = {a: t.getList() for a, t in tforms.items()}
            if all(lists[key] == lists[new_al.of(name, tforms)] for name, key in old_keys.items()):
                continue
            header = headers[snum]
        rows[snum] = _measure(series, snum, header, new_al)
    return rows


class _AsOpened():

    def __init__(self, alignments, tforms):
        """What ObjectData.addTrace asks of a series, answered as a full open would.

        A full open of the .jser starts from its series' alignments and clears
        a fixed one that a section lacks; `alignments` replays that (see
        store_open._Alignments), so the live series is never asked or changed.
        """
        self.alignment = alignments.default
        self._alignments = alignments
        self._tforms = tforms

    def getAttr(self, name : str, attr : str):
        return self._alignments.of(name, self._tforms)

    def setAttr(self, name : str, attr : str, value):
        raise AssertionError("the replay chose an alignment the section lacks")


def _measure(series, snum : int, header : dict, alignments) -> tuple:
    """One saved section's numbers, measured from its working file as a full open does.

    The open loads the section and measures every trace from its columnar
    store (SeriesData.updateSection with read_store), each object in its
    alignment; this does the same with the replayed alignments. `header` is
    the section as stored, whose contour order the numbers follow.
    """
    from . import store_open
    from .section import Section
    from .columnar_store import TraceView
    from .series_data import ObjectData

    section = Section(snum, series)
    as_opened = _AsOpened(alignments, section.tforms)
    columns = section._columns
    # a Section built from its file always has its columns (Section.__init__)
    assert columns is not None
    objects : dict = {}
    for name in section.contours:
        for row in columns.rowsForContour(name):
            obj = objects.setdefault(name, ObjectData())
            obj.addTrace(TraceView(columns, row), section, as_opened, columns.getCoordinates(row))
    try:
        return store_open._statsRow(objects, alignments, snum, header)
    except store_open._NotMeasuredAlike as e:
        raise NotKept(str(e)) from e


## ---------------------------------------------------------------------------
## the .jser from the store
## ---------------------------------------------------------------------------

class JserHasher():

    def __init__(self):
        """The sha256 of what a .jser write puts in its file, as it writes it.

        `write_jser` may start over from the top of the file (seek to 0 and
        truncate); that starts the hash over. Any other move leaves no digest.
        """
        self._h = hashlib.sha256()
        self._ok = True

    def wrap(self, f):
        return _HashingFile(f, self)

    def digest(self):
        """The hex digest, or None if the write moved in a way it cannot follow."""
        return self._h.hexdigest() if self._ok else None


class _HashingFile():

    def __init__(self, f, hasher : JserHasher):
        self._f = f
        self._hasher = hasher

    def write(self, data):
        self._hasher._h.update(data)
        return self._f.write(data)

    def tell(self):
        return self._f.tell()

    def seek(self, pos, whence=0):
        if (pos, whence) == (0, 0):
            self._hasher._h = hashlib.sha256()
        else:
            self._hasher._ok = False
        return self._f.seek(pos, whence)

    def truncate(self, size=None):
        if (self._f.tell() if size is None else size) != 0:
            self._hasher._ok = False
        return self._f.truncate(size)

    def __getattr__(self, name):
        # anything else the writer does is not followed
        self._hasher._ok = False
        return getattr(self._f, name)


class _ChangedOnDisk(Exception):
    """The series no longer matches the file it was opened from or last wrote."""


class _MissingOnDisk(Exception):
    """The original name is free, so create the file without replacing anything."""


def refuseConflict(series):
    series._refuseSave(series.jser_fp, "The file changed on disk. Use Save as... to save your changes separately.")


class GuardedWrite:
    """Check the file after streaming and syncing, just before each replace.

    Only a close or a move can leave the local version under another name.
    An explicit export or an ordinary Save must report that it did not
    update the requested file and keep the series open.
    """

    def __init__(self, series, write, recover):
        from . import working_baseline

        self.series = series
        self.write = write
        self.recover = recover
        self.recovered = None
        # the folder's record as the save began, with no store: a record that
        # goes during the save still guards it (working_baseline.py)
        self.baseline = None if heldStore(series) is not None else working_baseline.expected(series)

    def __call__(self, f):
        self.write(f)

    def _check(self):
        from . import store_open, working_baseline

        fp = self.series.jser_fp
        if self.series._recovered_jser:
            raise _ChangedOnDisk
        try:
            held = heldStore(self.series)
            if held is not None:
                expected = held.store.meta(store_open.META_SHA)
                if expected is None:
                    # _giveUp can keep the store to back stubs after it drops its claim.
                    return
                expected = {expected}
            else:
                # no store: the working folder's record of its .jser, or the
                # one the save began with if it is gone
                expected = working_baseline.expected(self.series)
                if expected is None:
                    expected = self.baseline
                if expected is None:
                    return
            try:
                os.lstat(fp)  # a dangling symlink is still an occupied name
            except FileNotFoundError:
                raise _MissingOnDisk
            actual = store_open.jserDigest(fp)
        except (sqlite3.Error, OSError, store_open.StoreUnavailable) as e:
            _raiseIfBug(e)
            self.series._refuseSave(fp, f"PyReconstruct could not check the file on disk ({e}).")
        if actual not in expected:
            raise _ChangedOnDisk

    def _replace(self, tmp, fp):
        from . import store_recovery
        from PyReconstruct.modules.backend.func.atomic_io import replace_with_retry

        try:
            replace_with_retry(tmp, fp, before_replace=self._check)
        except _MissingOnDisk:
            try:
                store_recovery._publishNew(tmp, fp)
            except FileExistsError:
                # Another writer recreated the original after the check.
                raise _ChangedOnDisk
            if os.path.exists(tmp):
                os.remove(tmp)

    def replaceDestination(self, tmp, fp):
        from . import store_recovery

        try:
            self._replace(tmp, fp)
        except _ChangedOnDisk:
            if not self.recover:
                refuseConflict(self.series)
            self.recovered = store_recovery.keepConflict(tmp, fp)
            # A failed move or close leaves this series open. Remember the
            # conflict even after the store loses its hash or is released.
            self.series._recovered_jser = self.recovered
            if os.path.exists(tmp):
                os.remove(tmp)
            # The recovered file holds the Save. The store must never serve
            # these rows for either the old or the new bytes at fp.
            try:
                held = heldStore(self.series)
                if held is not None:
                    dropClaim(held.store)
            except sqlite3.Error as e:
                _raiseIfBug(e)
                self.series._refuseSave(fp, f"Changes saved in {self.recovered}. The local copy could not be updated ({e}).")
            store_recovery.tell(self.series._notifier(), (
                f"{os.path.basename(fp)} changed on disk. PyReconstruct left it unchanged "
                f"and saved your changes in:\n{self.recovered}"
            ))


def writeJser(series, *, recover=False):
    """Write the series' .jser from its store's last Save, then record it.

    With recover, a changed destination leaves the Save in a new .jser and
    returns its path. Otherwise a conflict refuses the write.

    The bytes are what today's Save writes for the working folder of that
    Save, and the sections the last .jser holds are copied from it (the
    splice index the store keeps). An automatic backup is the caller's.

    A section whose bytes in the store are not the ones its key names
    (`unlikeTheirKeys`) is written from its working file, or from its range
    in the .jser, when those bytes have that sha256, as a stub is filled
    (lazy_sections.py). The store then gives up its claim on the .jser, so
    the next open reads the .jser and keeps it again. Keys of an older import
    (`keysCurrent`) name no row: every section is written as the store holds
    it, as `store_recovery.exportStore` writes it.

        Raises:
            SeriesSaveError: if the store cannot be read, a section in it
                is not the one its key names and no other source holds it,
                or another save of this series is running. The .jser is not
                replaced.
            OSError: if the file cannot be written. The .jser is not replaced.
    """
    from . import lazy_sections, store_open, working_baseline
    from .series import _atomicWrite
    from PyReconstruct.modules.constants.jser_format import write_jser
    from PyReconstruct.modules.constants.jser_splice import JserSplice, SpliceIndex

    held = heldStore(series)
    store = held.store
    jser_fp = series.jser_fp
    if series.jserSaveRunning():
        raise series.refuseNestedSave(jser_fp)
    try:
        snums = store.sectionNumbers()
        keys = _keys(store)
        current = keysCurrent(store)
        series_data = store.seriesData()
        log = store.logText()
        index = held.spliceIndex() if current else None
    except (sqlite3.Error, store_open.StoreUnavailable) as e:
        _raiseIfBug(e)
        series._refuseSave(jser_fp, f"the local store could not be read ({e}).")
    if not snums or set(keys) != set(snums):
        series._refuseSave(jser_fp, "the local store does not hold every section of the series.")
    expected = {n: keys[n][0] if current else None for n in snums}

    slots = [None] * (snums[-1] + 1)
    for snum in snums:
        slots[snum] = snum

    reporter = series._progressReporterFactory()(text="Saving series...", cancel=False)
    series._jser_save_running = True
    # snum -> its saved bytes from a source other than the store
    repaired : dict = {}
    try:
        def sections():
            for i, snum in enumerate(slots):
                if snum is None:
                    yield None
                    continue
                reporter.set_progress(i / len(slots) * 100)
                # the store's own bytes, when the key names them
                direct = current and keys[snum][2] and snum not in repaired
                yield KeyedSection(
                    keys[snum][0],
                    lambda snum=snum: readSection(snum),
                    (lambda snum=snum: fromStore(store.sectionPart, snum)) if direct else None,
                )

        def readSection(snum):
            if snum in repaired:
                return fast_loads(repaired[snum])
            return fromStore(store.readSection, snum)

        def fromStore(read, snum):
            try:
                return read(snum)
            except sqlite3.Error as e:
                _raiseIfBug(e)
                series._refuseSave(jser_fp, f"section {snum} could not be read from the local store ({e}).")

        def tail():
            return {"series": series_data, "log": log}

        def repairs(changed):
            # the ranges of the last .jser, read only where their bytes hash right
            try:
                indexes = [held.spliceIndex(any_stat=True)]
            except store_open.StoreUnavailable:
                indexes = []
            indexes.append(getattr(series, "_jser_splice_index", None))
            found = {}
            for snum in changed:
                data = lazy_sections.savedBytes(series, snum, expected[snum], indexes)
                if data is None:
                    return None
                found[snum] = data
            return found

        if index is not None and not index.matchesDisk():
            index = None
        written = {}

        def attempt(f, index):
            f.seek(0)
            f.truncate()
            written["splice"] = splice = JserSplice(index)
            written["hasher"] = hasher = JserHasher()
            write_jser(hasher.wrap(f), sections, tail, splice=splice)
            return unlikeTheirKeys(expected, splice, readSection)

        def write(f):
            changed = attempt(f, index)
            if changed:
                found = repairs(changed)
                if found is not None:
                    repaired.update(found)
                    # written from the bytes found, not copied
                    copied = None
                    if index is not None:
                        found_keys = {expected[n] for n in found}
                        copied = SpliceIndex(index.path, index.stat_key, {
                            k: r for k, r in index.ranges.items() if k not in found_keys
                        })
                    changed = attempt(f, copied)
            if changed:
                series._refuseSave(jser_fp, (
                    f"section {changed[0]} in the local store is not the section "
                    f"that was saved: it changed outside PyReconstruct. The working "
                    f"folder and the local store are kept as they are."
                ))
            # before the file is put in place: a crash after that, before the
            # record below, leaves a .jser the next open knows as this one
            digest = written["hasher"].digest()
            if digest is not None:
                _noteWriting(store, digest, repaired=bool(repaired))
            # and the working folder's record of its .jser (working_baseline.py)
            if working_baseline.kept(series):
                written["digest"] = digest or working_baseline.digestOf(f)
                written["noted"] = working_baseline.noteWriting(series, written["digest"])

        try:
            guarded = GuardedWrite(series, write, recover)
            _atomicWrite(jser_fp, guarded)
            if guarded.recovered:
                # the file at jser_fp is another writer's
                working_baseline.dropWriting(series, written.get("digest"), written.get("noted", False))
                return guarded.recovered
        except BaseException as e:
            # no .jser was put in place: nothing may be known as this one
            _noteWriting(store, None)
            working_baseline.dropWriting(series, written.get("digest"), written.get("noted", False))
            if isinstance(e, OSError):
                series._surfaceSaveError(jser_fp, e)
            raise
        working_baseline.record(series, written.get("digest"))
        # a layout keyed by keys of an older import would name other bytes
        new_index = written["splice"].indexFor(jser_fp) if current else None
        series._jser_splice_index = new_index
        if repaired:
            _giveUp(series, held, NotKept(
                f"section {min(repaired)} in it is not the section that was saved; "
                f"the .jser was written from the saved section"
            ))
            return
        digest = written["hasher"].digest()
        try:
            if digest is None:
                digest = store_open.jserDigest(jser_fp)
            with store_open._transaction(store):
                store.recordJser(jser_fp)
                recordJserSha(store, digest)
                store.setMeta(store_open.META_SPLICE, store_open._spliceMeta(_asOpened(new_index, store)))
                store.setMeta(META_WRITING, None)
                store.setMeta(META_DIRTY, 0)
        except (store_open.StoreUnavailable, OSError, sqlite3.Error) as e:
            # the .jser holds the Save: only the store's record of it failed
            _raiseIfBug(e)
            _giveUp(series, held, e)
    finally:
        series._jser_save_running = False
        reporter.finish()


def unlikeTheirKeys(expected : dict, splice, read) -> list:
    """The sections a .jser write just wrote whose bytes are not the ones their key names.

    A Save keeps a section's key, the sha256 of its working file, and skips
    its row while the key is unchanged, so a row changed outside the app
    under its key is found only here. The minified write hashed every section
    as it encoded or copied it (the splice layout), so this costs nothing.
    Any other form (pretty, or the stdlib writer) records no layout, and each
    section is read again (`read`) and encoded once more.

        Params:
            expected (dict): snum -> the key its bytes must have, or None
                for a section that is not checked, in the order written
            splice (JserSplice): the write's splice
            read (callable): snum -> the section dict, as the write read it
    """
    layout = splice.layout
    if layout is not None and len(layout) == len(expected):
        return [
            snum for (snum, key), (_, _, _, digest) in zip(expected.items(), layout)
            if key is not None and digest != key
        ]
    return [
        snum for snum, key in expected.items()
        if key is not None and section_digest(fast_dumps(read(snum))) != key
    ]


def _noteWriting(store, digest, repaired=False):
    """Keep the sha256 of the .jser about to be put in place (META_WRITING),
    or drop it (None). `repaired`: that .jser has a section the store does not
    hold as saved (META_REPAIRED).

    Only crash recovery reads it, so a store that cannot take it is noted in
    the log and the write goes on: without it, a crash in that gap sets the
    store aside rather than finishing its record (store_recovery.py).
    """
    from . import store_open

    try:
        with store_open._transaction(store):
            store.setMeta(META_WRITING, digest)
            store.setMeta(META_REPAIRED, digest if repaired else None)
    except sqlite3.Error as e:
        _raiseIfBug(e)
        store_open.log_note(f"Local store did not note the .jser it is writing: {e}")
