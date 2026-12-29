"""Section files written on first need after an open from the local store.

An open from the store (store_open.py) writes the series file and the log
into the working folder, and for each section the store holds as its working
file, a stub in place of the section file. The stub is small: a first line
`MAGIC`, then one JSON object naming the sha256 of the bytes the section file
will hold (`key`), the store that holds them, and where they sit in the .jser
the store was imported from (`range`, or null).

`Series.presentSection` is the one way a section file is read: it fills a
stub first. The fill reads the section from the store through a read-only
connection of its own (so it works on any thread), and checks its sha256
against the stub's key. On a mismatch it reads the key's range from the .jser
(the series' splice index in a session, the stub's range after a crash) and
checks that. Only bytes with that sha256 are ever written, then put over the
stub in one replace. When no source matches, `SectionUnavailable` (an
OSError) is raised, the stub stays, and nothing is written: a load fails as
for an unreadable file, and a Save that writes the .jser refuses as it does
for one. A Save into the store alone takes a stub's key without reading it.
A .jser written from the store takes a section the store does not hold as
its key names the same way, from its working file or the .jser
(`savedBytes`).

Save does not write a section it leaves unchanged: `workingSection` gives a
stub's key, and its bytes from a checked source when the writer must encode
the section. A pass over the series a Save needs first (measuring sections
again after an alignment changed) loads the sections it reads, and so fills
them. Save As, a renumbering, and letting go of the store fill first
(`Series.presentAllSections`), since nothing else backs a stub once the store
is let go; when a fill fails, the store is kept.

The folder holds `MARKER` while it may hold stubs, so a resumed folder is
filled before a series is built from it (`presentFolder`). A real section
file is never turned back into a stub. The first line is not JSON, so an
older build or another tool reading the folder fails loudly on a stub rather
than reading a series short a section.
"""

import json
import os
import re
import secrets
import sqlite3
import stat
import threading
import weakref
from datetime import datetime, timezone
from pathlib import Path

from PyReconstruct.modules.constants import fast_dumps, fast_loads
from PyReconstruct.modules.constants.jser_splice import section_digest

from .hybrid_store import HybridStore, storeRoot

MAGIC = b"PYRECON-LAZY-SECTION 1\n"
## In a working folder that may hold stubs; no numeric extension, so no scan
## takes it for a section
MARKER = "lazy-sections.json"
## A fill writes `.fill-<6 hex>.tmp` beside the stub, short whatever the
## series name, and made new each time (never an existing file opened)
FILL_TEMP = re.compile(r"\.fill-[0-9a-f]{6}\.tmp")
## the temp name earlier builds of this change wrote, `<section file>.fill.tmp`
OLD_FILL_SUFFIX = ".fill.tmp"
## meta: the working folders an open from this store wrote stubs into (JSON list)
META_FOLDERS = "lazy_folders"


class SectionUnavailable(OSError):
    """No source holds the bytes a stub names."""


class NotRegular(SectionUnavailable):
    """What a path names is not a regular file (_readRegular)."""


class FolderHeld(SectionUnavailable):
    """A stub in a working folder could not be filled, and a series open in
    this process works in that folder (`held` is HELD) or may (MAYBE: a
    folder could not be compared with it). The folder stays at its path.
    Reads as the SectionUnavailable it was raised from.
    """

    def __init__(self, cause : SectionUnavailable, held : str):
        super().__init__(str(cause))
        self.held = held


## ---------------------------------------------------------------------------
## the open: which sections get a stub
## ---------------------------------------------------------------------------

def stubs(held) -> dict:
    """snum -> stub (dict) for each section an open from `held` need not write.

    Only a section whose stored bytes are its working file (`as_working`),
    which an open writes back as it is (`opens_alike`), and whose alignment is
    stored locked, as the open writes it: its file is then the stored bytes,
    whose sha256 is the stored key.
    """
    from . import store_open, store_save

    store = held.store
    try:
        # keys of an older import do not name the rows (store_save.keysCurrent):
        # every section is written in full
        if not store_save.keysCurrent(store):
            return {}
        keys = store_save._keys(store)
        index = held.spliceIndex()
        base = {
            "store": os.path.basename(store.db_fp),
            "imported_utc": store.meta("imported_utc"),
            "jser_sha256": store.meta(store_open.META_SHA),
        }
        headers = list(store_open._headers(store))
    except (OSError, sqlite3.Error) as e:
        store_open._raiseIfBug(e)
        raise store_open.StoreUnavailable(str(e)) from e
    ranges = index.ranges if index is not None else {}
    out = {}
    for snum, header in headers:
        key = keys.get(snum)
        if key is None or not (key[1] and key[2]) or header.get("align_locked") is not True:
            continue
        hit = ranges.get(key[0])
        out[snum] = dict(base, snum=snum, key=key[0].hex(), range=None if hit is None else list(hit[:2]))
    return out


def writeStub(fp : str, stub : dict):
    with open(fp, "wb") as f:
        f.write(MAGIC + json.dumps(stub, sort_keys=True).encode("ascii"))


def writeMarker(folder : str, store_name : str):
    with open(os.path.join(folder, MARKER), "w", encoding="ascii") as f:
        f.write(json.dumps({"version": 1, "store": store_name}))


def recordFolder(held, folder : str):
    """Note in the store the working folder that will hold its stubs.

    Cleanup reads the list (`needsStore`), so it keeps the store whatever
    path the folder was opened by: an alias of the .jser, or a `.<name>-2`
    folder beside it. A listed folder whose marker is gone is dropped.
    """
    from . import store_open

    store = held.store
    try:
        listed = json.loads(store.meta(META_FOLDERS) or "[]")
        kept = [f for f in listed if f != folder and _mayExist(os.path.join(f, MARKER))]
        store.setMeta(META_FOLDERS, json.dumps(kept + [os.path.abspath(folder)]))
    except (OSError, sqlite3.Error) as e:
        store_open._raiseIfBug(e)
        raise store_open.StoreUnavailable(str(e)) from e


def needsStore(meta : dict, store_name : str) -> bool:
    """True when a working folder the store recorded may hold stubs filled from it.

    `meta` is the store's meta table. Cleanup keeps such a store
    (local_stores.removeIfClean): its stubs need it. A record or a folder
    that cannot be read keeps it too.
    """
    try:
        folders = json.loads(meta.get(META_FOLDERS) or "[]")
    except ValueError:
        return True
    return any(_mayHoldStubsOf(folder, store_name) for folder in folders)


def _mayExist(path : str) -> bool:
    """False only when path is surely not there; a folder that cannot be
    searched (no permission, a disk error) may hold it."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def _mayHoldStubsOf(folder : str, store_name : str) -> bool:
    """True when the folder's marker names the store, or cannot be read."""
    marker = os.path.join(folder, MARKER)
    if not _mayExist(marker):
        return False
    try:
        return json.loads(_readRegular(marker, 4096)).get("store") == store_name
    except (OSError, ValueError, AttributeError, RecursionError):
        return True


## the series of this process whose working folder may hold stubs (attach)
_ATTACHED : "weakref.WeakSet" = weakref.WeakSet()


def attach(series, snums):
    """The series' working folder holds stubs for `snums`."""
    series._lazy = set(snums)
    series._lazy_lock = threading.Lock()
    _ATTACHED.add(series)


def detach(series):
    """The open that built `series` failed or was canceled: it works in no
    folder, so it never keeps one in place (`heldOpen`)."""
    _ATTACHED.discard(series)


## what heldOpen finds
HELD = "held"  # a series open in this process works in the folder
MAYBE = "maybe"  # one may: its folder could not be compared with it


def heldOpen(folder : str):
    """HELD or MAYBE when a series open in this process may work in
    `folder`, else None.

    Another open of the same .jser resumes that folder (Series.openJser) and
    fills its stubs as a resume after a crash does (`presentFolder`). It must
    not move that series' folder aside when a stub cannot be filled. The
    series counts while it is open, with stubs left or not (it may have
    filled the last one meanwhile), and a folder that cannot be compared
    with its own may be it (MAYBE, unless another series is proven HELD).
    """
    found = None
    for series in list(_ATTACHED):
        if series.closed:
            continue
        try:
            if os.path.samefile(series.getwdir(), folder):
                return HELD
        except OSError:
            found = MAYBE
    return found


## ---------------------------------------------------------------------------
## reading a stub, and filling it
## ---------------------------------------------------------------------------

## What a stub may hold: anything else is a stub that cannot be read
STUB_MAX_BYTES = 64 << 10
SNUM_LIMIT = 1 << 31
OFFSET_LIMIT = (1 << 63) - 1
_STORE_NAME = re.compile(r"[0-9a-f]{16}\.v[0-9]+\.pyrstore")
_KEY = re.compile(r"[0-9a-f]{64}")


def readStub(fp : str):
    """The stub at fp, or None when fp is a section file.

    Every field is checked against what an open writes: the section number,
    the same as the file's, below SNUM_LIMIT; the key, a sha256 in hex; the
    store, a store's file name; the range, null or a start and a length that
    end within OFFSET_LIMIT.

        Raises:
            SectionUnavailable: the file starts as a stub but the rest cannot
                be read as one
    """
    data = _readRegular(fp, len(MAGIC) + STUB_MAX_BYTES + 1)
    if not data.startswith(MAGIC):
        return None
    body = data[len(MAGIC):]
    try:
        stub = json.loads(body) if len(body) <= STUB_MAX_BYTES else None
    except (ValueError, RecursionError):
        stub = None
    if not _validStub(stub, fp):
        raise SectionUnavailable(f"{os.path.basename(fp)} is a stub that cannot be read")
    return stub


def _readRegular(fp : str, limit=None) -> bytes:
    """Up to `limit` bytes of fp (None: the whole file), refused unless it is
    a regular file.

    Opened without blocking and checked on the open file, so a pipe, a
    device or a folder in its place (or a link to one) is refused, never
    waited on. A link to a regular file is read: a fill replaces the link
    itself, not what it points to.

        Raises:
            SectionUnavailable: fp cannot be opened or read; NotRegular
                when it is not a regular file
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(fp, flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise NotRegular(f"{os.path.basename(fp)} is not a regular file")
            chunks, left = [], st.st_size + 1 if limit is None else limit
            while left > 0:
                chunk = os.read(fd, left)
                if not chunk:
                    break
                chunks.append(chunk)
                left -= len(chunk)
            return b"".join(chunks)
        finally:
            os.close(fd)
    except SectionUnavailable:
        raise
    except OSError as e:
        raise SectionUnavailable(f"{os.path.basename(fp)} could not be read ({e})") from e


def _isCount(value, limit : int) -> bool:
    return type(value) is int and 0 <= value < limit


def _validStub(stub, fp : str) -> bool:
    if type(stub) is not dict:
        return False
    snum, key, store, rng = (stub.get(k) for k in ("snum", "key", "store", "range"))
    ext = fp.rpartition(".")[2]
    if not (_isCount(snum, SNUM_LIMIT) and ext.isdigit() and ext.isascii() and int(ext) == snum):
        return False
    if not (type(key) is str and _KEY.fullmatch(key)):
        return False
    if not (type(store) is str and _STORE_NAME.fullmatch(store)):
        return False
    if rng is None:
        return True
    return (
        type(rng) is list and len(rng) == 2
        and _isCount(rng[0], OFFSET_LIMIT) and _isCount(rng[1], OFFSET_LIMIT)
        and rng[0] + rng[1] <= OFFSET_LIMIT
    )


class _Reader(HybridStore):
    """A store opened read-only, without its lock, usable on any thread."""

    def __init__(self, db_fp : str):
        self.db_fp = db_fp
        self.work_dir = ""
        self._lock_fd = None
        self.con = None  # type: ignore[assignment]
        if not os.path.isfile(db_fp):
            raise FileNotFoundError(db_fp)
        # with no WAL beside it, no connection has it open and its file holds
        # every commit: read that file alone, making no side file
        query = "?mode=ro" if os.path.exists(db_fp + "-wal") else "?mode=ro&immutable=1"
        self.con = sqlite3.connect(
            Path(os.path.abspath(db_fp)).as_uri() + query, uri=True, check_same_thread=False,
        )


def _fileBytes(reader : _Reader, snum : int) -> bytes:
    section_data = reader.readSectionEncoded(snum)
    section_data["align_locked"] = True
    return fast_dumps(section_data)


def _filePart(reader : _Reader, snum : int):
    """`_fileBytes` as the .jser holds them, or None (`HybridStore.sectionPart`)."""
    return reader.sectionPart(snum, locked=True)


def _fromStore(stub : dict, read=_fileBytes):
    """The section's file bytes from the store, or None if they cannot be read.

        Params:
            read (callable): (reader, snum) -> the bytes
    """
    from .store_open import _raiseIfBug

    reader = None
    try:
        reader = _Reader(os.path.join(storeRoot(), stub["store"]))
        return read(reader, stub["snum"])
    except (OSError, sqlite3.Error) as e:
        _raiseIfBug(e)
        return None
    except (TypeError, ValueError):
        return None  # a row that does not read back: the .jser is tried next
    finally:
        if reader is not None:
            reader.close()


def _fromRange(path : str, rng) -> "bytes | None":
    if not path or rng is None:
        return None
    offset, length = rng[0], rng[1]
    try:
        with open(path, "rb") as f:
            # a range past the file's end holds no section
            if offset + length > os.fstat(f.fileno()).st_size:
                return None
            f.seek(offset)
            data = f.read(length)
    except OSError:
        return None
    return data if len(data) == length else None


def sectionBytes(stub : dict, jser_fp : str = "", index=None) -> bytes:
    """The bytes the stub names: from the store, else the .jser; checked by sha256.

        Params:
            jser_fp (str): the .jser the stub's range is read from
            index (SpliceIndex): the series' splice index, tried before the
                stub's own range
        Raises:
            SectionUnavailable: no source holds bytes with the stub's sha256
    """
    key = bytes.fromhex(stub["key"])
    candidates = [lambda: _fromStore(stub)]
    if index is not None and key in index.ranges:
        candidates.append(lambda: _fromRange(index.path, index.ranges[key][:2]))
    candidates.append(lambda: _fromRange(jser_fp, stub.get("range")))
    data = checkedBytes(key, candidates)
    if data is None:
        raise SectionUnavailable(
            f"section {stub['snum']} is in neither the local store nor the .jser as it was saved"
        )
    return data


def checkedBytes(key : bytes, reads) -> "bytes | None":
    """The bytes of the first of `reads` whose sha256 is `key`, or None.

        Params:
            reads (iterable): callables, each returning bytes or None
    """
    for read in reads:
        data = read()
        if data is not None and section_digest(data) == key:
            return data
    return None


def savedBytes(series, snum : int, key : bytes, indexes=()) -> "bytes | None":
    """Section snum's bytes with sha256 `key`, from a source other than the
    store: its working file, else its range in a .jser (`indexes`, splice
    indexes tried in order whatever the file's stat). None when none holds them.
    """
    def working():
        fname = series.sections.get(snum)
        if fname is None:
            return None
        try:
            return _readRegular(os.path.join(series.getwdir(), fname))
        except SectionUnavailable:
            return None

    def inJser(index):
        return lambda: _fromRange(index.path, index.ranges[key][:2])

    candidates = [working]
    candidates += [inJser(index) for index in indexes if index is not None and key in index.ranges]
    return checkedBytes(key, candidates)


def fill(fp : str, jser_fp : str = "", index=None) -> "tuple | None":
    """Put the section file in place of the stub at fp, and give the state of
    the file written (store_open.fileIdentity). None if fp is no stub."""
    from PyReconstruct.modules.backend.func import atomic_io
    from .store_open import fileIdentity

    stub = readStub(fp)
    if stub is None:
        return None
    data = sectionBytes(stub, jser_fp, index)
    folder = os.path.dirname(fp)
    while True:
        tmp = os.path.join(folder, f".fill-{secrets.token_hex(3)}.tmp")
        try:
            # "x": a new file, never one already there
            f = open(tmp, "xb")
            break
        except FileExistsError:
            continue
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # once closed: Windows can set the modification time then
        written = fileIdentity(os.stat(tmp))
        atomic_io.replace_with_retry(tmp, fp)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return written


## ---------------------------------------------------------------------------
## the series
## ---------------------------------------------------------------------------

def present(series, snum : int, fp : str):
    """Fill section snum's stub, if it is one (Series.presentSection)."""
    with series._lazy_lock:
        if snum not in series._lazy:
            return
        data = getattr(series, "data", None)
        stub = None if data is None else data.fileState(snum)
        written = fill(fp, series.jser_fp, getattr(series, "_jser_splice_index", None))
        if data is not None and written is not None:
            data.fileFilled(snum, stub, written)
        series._lazy.discard(snum)
        # a stub Delete took out stays, and a series file may still name it
        if not series._lazy and not series._stub_left:
            # the folder holds no stub now: cleanup need not keep the store for it
            try:
                os.remove(os.path.join(os.path.dirname(fp), MARKER))
            except FileNotFoundError:
                pass


def workingSection(series, snum : int):
    """(key, loader, encoded) for a stubbed section, as Save reads a working
    file; else None.

    The loader returns the section dict from the stub's source, unwritten.
    `encoded` returns the store's bytes for the .jser, not yet checked against
    the key, or None (`KeyedSection.encoded`).
    """
    if snum not in series._lazy:
        return None
    fp = os.path.join(series.getwdir(), series.sections[snum])
    stub = readStub(fp)
    if stub is None:
        return None
    jser_fp, index = series.jser_fp, getattr(series, "_jser_splice_index", None)
    return (
        bytes.fromhex(stub["key"]),
        lambda: fast_loads(sectionBytes(stub, jser_fp, index)),
        lambda: _fromStore(stub, _filePart),
    )


## ---------------------------------------------------------------------------
## a working folder found at open (resume)
## ---------------------------------------------------------------------------

def presentFolder(folder : str, jser_fp : str, notifier=None, ser_fp=None) -> bool:
    """Fill every stub in a working folder before a series is built from it.

    True when the folder holds no stub now. False when a stub could not be
    filled: the folder is renamed aside whole and the user told where, so
    the .jser opens instead; nothing is deleted. A folder a series open in
    this process may work in (`heldOpen`) is never moved: FolderHeld is
    raised from the stub's SectionUnavailable, and the folder stays at its
    path, the stubs filled before it holding the bytes they named.

    `ser_fp` is the series file the resume builds its series from: only
    its map says which files are sections. When the folder or that file
    cannot be read, or its map cannot be used, section_map.MapUnread is
    raised as it is: nothing is filled, and the folder stays at its path.
    """
    if not _mayExist(os.path.join(folder, MARKER)):
        return True
    try:
        _fillFolder(folder, jser_fp, ser_fp)
    except SectionUnavailable as e:
        held = heldOpen(folder)
        if held:
            raise FolderHeld(e, held) from e
        aside = f"{folder}.lazy-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        os.rename(folder, aside)
        _tell(notifier, (
            f"PyReconstruct could not finish the unsaved work of "
            f"{os.path.basename(jser_fp)} ({e}), so it opens the saved file. "
            f"The unsaved work is unchanged in:\n{aside}"
        ))
        return False
    return True


def _fillFolder(folder : str, jser_fp : str, ser_fp=None):
    """Fill the stub of every section in a folder, then remove its marker
    and any fill left over.

    With a section map, the sections are the files it names; with none,
    every numbered file. The map is read once, from `ser_fp`; with none
    given (a folder another path left, fillRecorded), from the folder's one
    series file.

        Raises:
            SectionUnavailable: a stub no source holds; the folder is as it was,
                less the stubs filled before it
            section_map.MapUnread: the folder or the series file could not
                be read, or its map cannot be used, which the open of that
                folder refuses too; or no series file was given and the
                folder holds more than one. Nothing is filled or removed
    """
    from .section_map import MAP_UNREADABLE, MapUnread, sectionFiles
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        problem = MAP_UNREADABLE.format(ser=os.path.basename(ser_fp)) if ser_fp else f"{folder} could not be read"
        raise MapUnread(problem, False, str(e)) from e
    if ser_fp is None:
        sers = [name for name in names if name.endswith(".ser")]
        if len(sers) > 1:
            # which map its stubs follow cannot be told: it is not guessed
            raise MapUnread(f"{folder} holds more than one series file ({', '.join(sers)})", False)
        ser_fp = os.path.join(folder, sers[0]) if sers else None
    mapped = sectionFiles(ser_fp) if ser_fp else None
    if mapped is not None:
        sections = sorted(mapped.values())
    else:
        # no map: every numbered file is the section of its number
        sections = []
        for name in names:
            stem, _, ext = name.rpartition(".")
            if stem and ext.isnumeric():
                sections.append(name)
    for name in sections:
        fill(os.path.join(folder, name), jser_fp)
    for name in os.listdir(folder):
        if FILL_TEMP.fullmatch(name) or name.endswith(OLD_FILL_SUFFIX) or name == MARKER:
            try:
                os.remove(os.path.join(folder, name))
            except FileNotFoundError:
                pass


def fillRecorded(held):
    """Fill the stubs of every working folder the store recorded, before a
    session that takes the store can write it.

    A folder left by a crash, opened by another path to the same .jser (a
    link, a `.<name>-2` folder), still names rows a Save or a close in this
    session would replace. The store's lock is held, so no other session is
    using it.

        Raises:
            StoreUnavailable: a stub no source holds, or a series file
                there that cannot be read, a section map that cannot be used
                (the open of that folder refuses it), or more than one series
                file; that folder is left as it is, and the store is not
                used, so nothing replaces its rows
    """
    from . import store_open

    store = held.store
    try:
        folders = json.loads(store.meta(META_FOLDERS) or "[]")
    except (ValueError, sqlite3.Error) as e:
        if isinstance(e, sqlite3.Error):
            store_open._raiseIfBug(e)
        raise store_open.StoreUnavailable(f"its record of working folders could not be read ({e})") from e
    name = os.path.basename(store.db_fp)
    for folder in folders:
        if not _mayHoldStubsOf(folder, name):
            continue
        try:
            _fillFolder(folder, held.jser_fp)
        except OSError as e:
            raise store_open.StoreUnavailable(
                f"the working folder {folder} still needs it, and not every section could be written out ({e})"
            ) from e


def _tell(notifier, message : str):
    from .store_open import log_note
    from .series import _default_notifier

    log_note(message.replace("\n", " "))
    (notifier or _default_notifier()).notify(message)
