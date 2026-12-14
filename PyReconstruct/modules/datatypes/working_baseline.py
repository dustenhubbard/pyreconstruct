"""The .jser a working folder is in step with, recorded beside the stores, behind the switch.

With the local store on (store_open.enabled), a Save of the series' own .jser
checks first that the file on disk is still the one the store holds
(store_save.GuardedWrite). A series that holds no store had nothing to check
against: a close that wrote the .jser and then could not remove the working
folder, the folder resumed after a crash, an open whose store could not be
used. A Save then replaced a .jser that another writer had changed.

So each working folder has a record: the folder, its .jser's path, and the
sha256 of the bytes the folder was opened from or last wrote there. With no
store held, a Save of that .jser goes through the same check against the
record, so a changed file is refused, or kept beside at a close, as with a
store.

The record follows every write of the .jser, from the folder or from the
store. A write notes the sha256 of the file it is about to put in place
(`noteWriting`) before the replace, and records it after (`record`), so a
crash between the two leaves both digests, and either is the folder's own.
Notes are kept until a write is recorded: a write that fails takes back only
its own (`dropWriting`), so the file an earlier crash left in place stays the
folder's own. An unreadable record names nothing, and nothing matches it: a
Save is refused, and a close keeps its Save beside the file. The record is
never taken from the .jser as it is at a resume: a changed file would pass as
the folder's own.

Nothing is checked when the switch was off at the open, or for a folder with
no record (one made before the record existed, or with the switch off): those
save as before. The open decides once (`follow`), where it already reads the
switch: a Save or a close never reads it again, so a script that opens a
series headless and loads Qt later never reaches the stored settings. The record names the .jser's path, so after Save As the moved folder
has none until the first write of the new file.

Where: one small file per working folder in `FOLDER` under the store folder
(hybrid_store.storeRoot), named for the folder's path, never in the working
folder itself. The working folder stays what today's open writes, file for
file, and a record on this computer's disk survives a crash with the folder.
A close that removes the folder removes its record (`forget`). A record of a
folder that is gone (Save As, unsaved work discarded) stays until an open
makes a folder there again and records anew; it is tiny and names nothing
else. It is written with its own temp file and rename, not the .jser save's
replace, so nothing that watches a .jser write sees it.
"""

import hashlib
import os
import tempfile

from PyReconstruct.modules.constants import fast_dumps, fast_loads

## the folder of records, under the store folder
FOLDER = "working-folders"

## what `_read` returns for a record that cannot be read: it names no file,
## and nothing matches it
_UNREADABLE: dict[str, object] = {}

## set on a series an open or a resume made with the switch on
_FOLLOWED = "_working_baseline"


def follow(series):
    """At an open or a resume with the switch on: the series keeps a record."""
    setattr(series, _FOLLOWED, True)


def _on(series) -> bool:
    return getattr(series, _FOLLOWED, False) is True


def _norm(fp : str) -> str:
    return os.path.normcase(os.path.abspath(fp))


def _same(a : str, b : str) -> bool:
    return _norm(a) == _norm(b)


def recordPath(series) -> str:
    """The file that holds the record of the series' working folder."""
    from .hybrid_store import storeRoot

    key = hashlib.sha256(os.fsencode(_norm(series.hidden_dir))).hexdigest()[:16]
    return os.path.join(storeRoot(), FOLDER, f"{key}.json")


def kept(series) -> bool:
    """True when the series keeps a record: it was opened with the switch
    on, and it has a .jser and a working folder."""
    return (
        _on(series) and bool(getattr(series, "jser_fp", None))
        and bool(getattr(series, "hidden_dir", None)) and os.path.isdir(series.hidden_dir)
    )


def _read(series):
    """The record as a dict, None when there is none (or it is another
    folder's), `_UNREADABLE` when there is one that cannot be read."""
    try:
        with open(recordPath(series), "rb") as f:
            doc = fast_loads(f.read())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return _UNREADABLE
    if not isinstance(doc, dict) or not all(isinstance(doc.get(k), str) for k in ("folder", "jser")):
        return _UNREADABLE
    if not _same(doc["folder"], series.hidden_dir):
        return None
    return doc


def _applies(series, doc) -> bool:
    return doc is _UNREADABLE or _same(doc["jser"], series.jser_fp)


def expected(series):
    """The sha256s the series' .jser may have for a Save to replace it.

        Returns:
            (set or None): None when nothing is checked: the switch was off,
                or the folder has no record of this .jser. An empty set when
                the record cannot be read: nothing is the folder's own.
    """
    if not kept(series):
        return None
    doc = _read(series)
    if doc is None or not _applies(series, doc):
        return None
    if doc is _UNREADABLE:
        return set()
    return {d for d in (doc.get("sha256"), *_notes(doc)) if isinstance(d, str)}


def _notes(doc) -> list:
    """The digests of writes noted and not yet recorded or taken back."""
    notes = doc.get("writing")
    return list(notes) if isinstance(notes, list) else []


def _write(series, doc):
    """Put the record in place whole: a temp file beside it, synced, then renamed."""
    fp = recordPath(series)
    folder = os.path.dirname(fp)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".record-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(fast_dumps(doc))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, fp)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _noteFailure(series, err : Exception):
    from . import store_open
    store_open.log_note(
        f"Working folder of {os.path.basename(series.jser_fp)} did not record its .jser ({err})"
    )


def record(series, digest):
    """After a write put the series' .jser in place: the folder is in step with it.

    `digest` is the sha256 of what was written, or of what an open read.
    If the write fails, keep the previous record. It may already name the
    new bytes in a note. Even without that note, refusing Save is safer
    than replacing another writer's file without checking it.
    """
    if not kept(series):
        return
    try:
        if digest is None:
            raise ValueError("the file's bytes were not hashed")
        _write(series, {
            "folder": os.path.abspath(series.hidden_dir),
            "jser": os.path.abspath(series.jser_fp),
            "sha256": digest,
        })
    except (OSError, ValueError) as e:
        _noteFailure(series, e)


def noteWriting(series, digest):
    """Before a write puts the series' .jser in place: its sha256 is the
    folder's own too, until `record` or `dropWriting`.

    Only a record of this .jser is noted: with none, nothing is checked
    either way. A note that cannot be written leaves the record as it was,
    and the write goes on.
    """
    if not kept(series) or digest is None:
        return
    doc = _read(series)
    if doc is None or doc is _UNREADABLE or not _applies(series, doc):
        return
    notes = _notes(doc)
    if digest in notes:
        return
    try:
        _write(series, {**doc, "writing": notes + [digest]})
    except OSError as e:
        _noteFailure(series, e)


def dropWriting(series, digest):
    """After a write that did not put the series' .jser in place: take back
    its note, and only its own."""
    if not kept(series) or digest is None:
        return
    doc = _read(series)
    if doc is None or doc is _UNREADABLE or digest not in _notes(doc):
        return
    try:
        _write(series, {**doc, "writing": [d for d in _notes(doc) if d != digest]})
    except OSError as e:
        _noteFailure(series, e)


def forget(series):
    """After a close removed the working folder: remove its record."""
    if not _on(series):
        return
    try:
        os.remove(recordPath(series))
    except FileNotFoundError:
        pass
    except OSError as e:
        # a record of a folder that is gone names nothing
        _noteFailure(series, e)


def heldSha(held):
    """The sha256 of the .jser a store an open came from holds, or None if
    it cannot say (the open from it checked the file has those bytes)."""
    import sqlite3
    from . import store_open

    try:
        return held.store.meta(store_open.META_SHA)
    except sqlite3.Error as e:
        store_open._raiseIfBug(e)
        return None


def digestOf(f) -> str:
    """The sha256 of a temp file a write has just filled, read back from its path."""
    f.flush()
    h = hashlib.sha256()
    with open(f.name, "rb") as r:
        while chunk := r.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()
