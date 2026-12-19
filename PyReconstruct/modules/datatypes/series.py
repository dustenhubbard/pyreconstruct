import os
import sys
import csv
import errno
import gc
import hashlib
import uuid
import re
import json
import shutil
import secrets
import stat
import subprocess
import tempfile
import weakref
from datetime import datetime, timezone
from contextlib import contextmanager
from copy import copy, deepcopy
from pathlib import Path
from math import hypot, isfinite
from typing import Optional, Union

from .log import LogSet, LogSetPair, LOG_READ_ERRORS, LOG_WRITE_ERRORS
from .ztrace import Ztrace
from .section import Section, hasMag, seriesMag
from .section_rows import OpenCanceled, ParallelLoader, UnpackFeeder, openLoader
from .trace import Trace, normalizeObjectName, copyObjDefaults
from .trace_id import TraceIDIssuer
from .transform import Transform
from .obj_group_dict import ObjGroupDict
from .tag_sets import TagSets
from .series_data import SeriesData
from .objects import Objects
from .default_settings import default_settings, default_series_settings
from .host_tree import HostTree
from .filters import passesFilters
from . import collector, lazy_sections, local_stores, store_open, store_recovery, store_save, working_baseline

from PyReconstruct.modules.calc import centroid, traceGeometry

from PyReconstruct.modules.constants import (
    createHiddenDir,
    removeSeriesFiles,
    createNewSeriesDir,
    welcome_series_dir,
    getDateTime,
    fast_loads,
    fast_dumps,
    write_jser,
    JserSplice,
    KeyedSection,
    OpenedJserIndex,
    SpliceIndex,
    section_digest,
    canon_keys_inplace,
    JSER_SCHEMA_VERSION,
    SERIES_KEYS,
    default_traces,
    EXPORT_ERRORS,
)
from PyReconstruct.modules.constants.settings_domain import comparable_option, in_user_action
from PyReconstruct.modules.constants.jser_scan import (
    FileChanged,
    NotStreamable,
    check_unchanged,
    read_range,
    scan_jser,
)


class SeriesOpenError(Exception):
    """Raised when a file cannot be opened as a series (corrupt or not a jser)."""


class SeriesSaveError(Exception):
    """Raised when a series cannot be written without losing a section.

    Always raised before the existing .jser is replaced, so it is still the
    last good copy when this reaches the caller.
    """


class SeriesOptionError(Exception):
    """Raised when an option read from the series file has the wrong shape."""


class SeriesUnsettledError(SeriesOpenError):
    """Raised when a working folder cannot be opened: a reorder stopped in it.

    Reorder sections and Insert section write a record of every file they
    move before the first rename (Series._recordMoves). While the working
    folder holds that record, a section number there can hold another
    section's file, so no series is built from it. `unsettled` says which
    sections are not confirmed under their own numbers.
    """

    def __init__(self, message : str, unsettled : "_Unsettled"):
        super().__init__(message)
        self.unsettled = unsettled


class SeriesClosedError(FileNotFoundError):
    """Raised when a section pass reaches a section of a closed series.

    A progress dialog runs the event loop on each update, so another series
    can open under any pass that shows one (a .jser opened from the Finder
    reaches the window there), and opening it closes this series and deletes
    its working files. The pass stops before it reads the next section
    instead of failing on the missing file, or reading files the series that
    replaced it now owns. A FileNotFoundError still, so a caller that handles
    that one handles this the same.

    Not quiet: a pass that writes may have saved some sections and not the
    rest, so the app's exception hook reports it like any other error. A
    pass with series data to write after its last section (writes_after)
    stops at the last update too, after every section is done. Only
    a caller that loses nothing by stopping (the read-only pixel-dust and
    Duplicates scans in MainWindow) catches it and ends without a word.
    """


## what a series undo or redo is doing, for the notice of a save it skips
## ("this series is <why>"; see Series.seriesStep)
UNDO_STEP = "in the middle of an undo or redo"


def _checkColumnsOption(option_name : str, value):
    """Raise if a ``*_columns`` option is not a list of (name, shown) pairs.

    The table widgets do ``dict(columns)`` and ``for name, shown in columns``
    straight off the stored value, so a malformed one does not fail here: it
    fails several frames later with ``dictionary update sequence element #0 has
    length 1; 2 is required`` or ``'dict' object has no attribute 'append'``,
    neither of which names the option, the file, or the fix. These options are
    written verbatim into the .jser, and the .jser is meant to be hand-editable,
    so a typo in one is a shape a user can actually produce.

    Checking the shape rather than only the type is the point. A flat
    ``["Thickness", "Locked"]`` passes ``type(value) is list`` and still crashes
    ``dict(columns)``, so a type-only check would move the error message without
    covering the case.

    Pairs are compared loosely: in memory they are tuples, and a jser round-trip
    turns every one of them into a list.

        Params:
            option_name (str): the name of the option being read
            value: the stored value to check
        Raises:
            SeriesOptionError: if `value` is not a list of (name, shown) pairs
    """
    def _bad(problem : str):
        shown = repr(value)
        if len(shown) > 200:
            shown = shown[:200] + "..."
        raise SeriesOptionError(
            f'The series option "{option_name}" is malformed, so the list that '
            f"uses it cannot be built.\n\n"
            f"Expected a list of [column name, shown] pairs, for example "
            f'[["Thickness", true], ["Locked", false]].\n'
            f"Problem: {problem}.\n"
            f"Value: {shown}\n\n"
            f'Fix or delete the "{option_name}" entry under "options" in the '
            f"series file. Deleting it restores the built-in default."
        )

    if not isinstance(value, list):
        _bad(f"the value is a {type(value).__name__}, not a list")
    for i, pair in enumerate(value):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            _bad(f"entry {i} is not a [column name, shown] pair")
        if not isinstance(pair[0], str):
            _bad(
                f"entry {i} has a {type(pair[0]).__name__} where the column "
                f"name should be"
            )
        if not isinstance(pair[1], bool):
            _bad(f"entry {i} needs true or false for shown")


#: The data lists whose column choices are stored in the series, one option
#: each. A column added to one of their defaults reaches an older series
#: through `addMissingColumns`, which `Series.updateJSON` runs on load.
LIST_COLUMN_OPTIONS = (
    "object_columns",
    "trace_columns",
    "section_columns",
    "ztrace_columns",
    "flag_columns",
)

#: The column options each person keeps for a series (fork #1347): the five
#: list column sets and the hover display. The .jser keeps its own value of
#: each as the series default, which an older PyReconstruct reads and a new
#: recipient starts from. A person's own choice is kept in the settings store
#: of their OS account, per series code, under PERSONAL_COLUMNS_PREFIX and the
#: option name, as JSON. Reads take it first, then the file value, then the
#: app default.
PERSONAL_COLUMN_OPTIONS = LIST_COLUMN_OPTIONS + ("hover_columns",)
PERSONAL_COLUMNS_PREFIX = "personal_columns/"

#: Where this person's copy of the series' autoseg labels zarr is (fork
#: #1348). The .jser names the zarr folder on the computer that set it; on
#: another computer that folder is usually missing. The copy found here is
#: kept in the settings store of their OS account, per series code, as JSON
#: {"zarr": saved folder, "group": saved group, "local": folder here}. It
#: applies only while the .jser still names that same folder and group.
LOCAL_AUTOSEG_LABELS_KEY = "autoseg_labels_local"


def addMissingColumns(columns : list, defaults : list) -> bool:
    """Append each default column that `columns` lacks, in place.

    The one rule for a list-column option written before a default existed:
    the missing column goes at the end with its default shown value, and
    every stored column keeps its place and its shown/hidden choice. Names
    already present are left alone, so running it again adds nothing, and a
    column that is not a default (an object list's own user column) stays.

        Params:
            columns (list): the stored (name, shown) pairs, updated in place
            defaults (list): the option's default (name, shown) pairs
        Returns:
            (bool): True if a column was added
    """
    present = {name for name, _ in columns}
    added = False
    for name, shown in defaults:
        if name not in present:
            columns.append((name, shown))
            present.add(name)
            added = True
    return added
def contourNameCollisions(jser_data : dict) -> dict:
    """Find the object names a load would fold together, without loading.

    ``Section.updateJSON`` normalizes a contour key that contains whitespace or
    a comma, and appends its traces to whatever contour already holds the
    normalized name. Two names that differ only in those characters therefore
    become one object, and the second one's identity is gone: its groups, its
    comment, its curation status and its hosts are all keyed by the name that no
    longer exists.

    Reported over the whole file rather than per section, because two names can
    collide across sections without ever meeting inside one, and the series data
    they orphan is series-wide either way.

        Params:
            jser_data (dict): the parsed jser
        Returns:
            (dict): merged name -> the sorted source names folded into it, for
                every name with more than one source. A name that is merely
                renamed (one source) is not a collision and is not listed.
    """
    sources = {}
    for section_data in jser_data.get("sections") or []:
        if not section_data:
            continue
        for cname in (section_data.get("contours") or {}):
            sources.setdefault(normalizeObjectName(cname), set()).add(cname)
    return {
        merged: sorted(names, key=str)
        for merged, names in sources.items()
        if len(names) > 1
    }


def contourMergeWarning(collisions : dict) -> str:
    """The text shown before a load folds distinct objects together.

    Separate from the load so it can be read and tested without one, and so the
    caller decides how to surface it.
    """
    lines = [
        "This series has object names that differ only in spaces or commas.",
        "",
        "Object names cannot hold either character, so opening the series "
        "converts them to underscores. Where that produces a name another "
        "object already has, the two become one object. Their traces are all "
        "kept, but only one set of groups, comments, curation and hosts "
        "survives the merge.",
        "",
    ]
    for merged in sorted(collisions, key=str):
        names = ", ".join(repr(n) for n in collisions[merged])
        lines.append(f"    {names} -> {merged!r}")
    lines += [
        "",
        "Cancel to leave the file untouched, then rename the objects in a copy "
        "if you want to keep them apart.",
    ]
    return "\n".join(lines)


def applyContourRenames(series_data : dict, renames : dict, collisions : dict):
    """Repoint the series' object references after contours have been renamed.

    ``Section.updateJSON`` renames the contour keys but only ever sees one
    section. Everything a series knows *about* an object -- its group
    memberships, its ``obj_attrs`` entry (comment, curation, alignment, user
    column values, last user, 3D settings) and its place in the host tree -- is
    keyed by name in the series file, and was left behind pointing at a name no
    section holds any more. Renaming a contour and dropping all of that is
    silent data loss on a plain open, with no collision needed.

    Where several names merged onto one, only one attribute set can survive.
    The winner is the source that already had the merged name if there is one
    (it was not renamed, so nothing about it should change), otherwise the first
    in sorted order. Groups and hosts are unioned instead, since membership is
    additive and a union can only ever keep more. Attribute keys the winner does
    not have are filled from the losers in sorted order: that never overrides
    the winner and it is strictly better than discarding them.

    Three structures, not four: the top-level ``log`` is also keyed by object
    name -- the fourth ``", "``-delimited field of every row -- and is
    deliberately left pointing at the old name. So a renamed object's history
    stays under its old name, and a legacy row whose name holds ``", "`` still
    fails to parse on open, which is the very case the normalization exists to
    prevent. Both were true before this function existed; it neither causes nor
    worsens them. The reason it is not fixed here is that repointing rewrites
    recorded *history* rather than metadata, and that the rows most in need of
    it are exactly the ones ``Log.fromStr`` cannot find the object name in by
    field index -- the shifted fields are why they fail -- so it wants a
    substring reconstruction with its own ambiguity rules, not the field swap
    below. Long form in ``tests/test_contour_name_collision.py``'s module
    docstring.

    (Updates ``series_data`` in place.)

        Params:
            series_data (dict): the series JSON, after ``Series.updateJSON``
            renames (dict): old name -> new name, aggregated over all sections
            collisions (dict): merged name -> sorted source names
    """
    if not renames:
        return

    # merged name -> the sources it takes attributes from, winner first
    order = {}
    for old, new in renames.items():
        order.setdefault(new, [])
    for merged, names in collisions.items():
        if merged not in order:
            continue
        winner = merged if merged in names else names[0]
        order[merged] = [winner] + [n for n in names if n != winner]
    for old, new in sorted(renames.items(), key=lambda kv: str(kv[0])):
        if not order[new]:
            order[new] = [old]

    obj_attrs = series_data.get("obj_attrs")
    if isinstance(obj_attrs, dict):
        for merged, names in sorted(order.items(), key=lambda kv: str(kv[0])):
            merged_attrs = {}
            for name in names:
                source = obj_attrs.get(name)
                if not isinstance(source, dict):
                    continue
                for key, value in source.items():
                    if key not in merged_attrs:
                        merged_attrs[key] = value
            for name in names:
                if name != merged:
                    obj_attrs.pop(name, None)
            if merged_attrs:
                obj_attrs[merged] = merged_attrs

    groups = series_data.get("object_groups")
    if isinstance(groups, dict):
        for group, members in groups.items():
            if not isinstance(members, list):
                continue
            renamed = [renames.get(m, m) for m in members]
            # dedupe, preserving the file's order: two members of one group can
            # merge onto the same name
            seen = set()
            groups[group] = [
                m for m in renamed if not (m in seen or seen.add(m))
            ]

    host_tree = series_data.get("host_tree")
    if isinstance(host_tree, dict):
        rebuilt = {}
        for obj_name, hosts in host_tree.items():
            if isinstance(hosts, str):
                hosts = [hosts]  # one host as a bare string, as HostTree.add reads it
            if not isinstance(hosts, list):
                rebuilt[obj_name] = hosts  # shape this code does not know: keep
                continue
            target = renames.get(obj_name, obj_name)
            merged_hosts = rebuilt.setdefault(target, [])
            for host in hosts:
                host = renames.get(host, host)
                # a merge can make an object its own host; that is a cycle the
                # host tree rejects, so drop it rather than write it out
                if host != target and host not in merged_hosts:
                    merged_hosts.append(host)
        host_tree.clear()
        host_tree.update({k: v for k, v in rebuilt.items() if v})



#: Module-local override, kept for callers that set it directly. Leave it None
#: and the default resolves through `settings_store.default_settings_store()`,
#: which is the one process-wide cache. Setting it can only make isolation
#: tighter, never looser, so it cannot reopen the seam closed below.
_SETTINGS_STORE = None


_EMPTY_LOG = "Date, Time, User, Obj, Sections, Event"


class _WholeJser:
    """A .jser parsed whole, as openJser unpacks it (see _StreamedJser).

    Hands each section over once and forgets it, so the document is not kept
    alive through the series build that follows the unpack.
    """

    ## the sha256 of the bytes read, when the read was asked to hash them
    sha256 : Optional[str] = None

    def __init__(self, jser_data : dict):
        self._jser_data = jser_data
        self._sections = jser_data["sections"]
        self.series = jser_data["series"]
        self.log = jser_data["log"]

    def collisionInput(self) -> dict:
        return self._jser_data

    def sectionCount(self) -> int:
        return sum(1 for sdata in self._sections if sdata)

    def sections(self):
        """Yield (section number, section data, None) for every slot that is not null.

        The third item is where the section sits in the file (see
        _StreamedJser); a whole read does not know it.
        """
        self._jser_data = None
        for snum in range(len(self._sections)):
            section_data = self._sections[snum]
            if section_data is None:
                continue
            self._sections[snum] = None
            yield snum, section_data, None

    def unchangedStat(self):
        """None: a whole read records no ranges for the splice index."""
        return None

    def close(self):
        pass


class _StreamedJser:
    """A .jser read one section at a time, through the index `scan_jser` builds.

    Parsing a whole .jser holds every section's decoded data at once: 10.3 GB
    for a 1.4 GB series. This decodes one section's byte range when openJser
    asks for it, so the open holds one section, the series and the log. Each
    section decodes through `fast_loads` exactly as the whole file would, so
    the hidden copy it writes is byte for byte the one a whole-file read writes.

    The open asks about merged names between the scan and the reads, so the
    file can change on disk in between. Every range is checked against the
    scan's checksum as it is read, and the size and modification time once
    more after the last one: a changed file fails the open (see `_changed`)
    rather than open as a mix of two versions.

    One difference, on a file no build writes: `fast_loads` retries with the
    stdlib parser when orjson refuses a value, and a whole-file read retries
    the whole file. Here only the refused section is retried. The two parsers
    agree on every value but an integer past 64 bits, which orjson reads as a
    float (see fast_json), so a file holding both such an integer and a value
    orjson refuses, in different sections, can unpack that integer differently.
    """

    ## the sha256 of the bytes the scan read, when the open was asked to hash them
    sha256 : Optional[str] = None

    def __init__(self, f, index):
        self._f = f
        self._index = index
        self.series = index.series
        self.log = index.log if index.has_log else _EMPTY_LOG

    @classmethod
    def open(cls, fp : str, hasher=None):
        """Index the file at `fp`; raises NotStreamable if scan_jser cannot.

        `hasher` (a hashlib object) is passed to scan_jser and `sha256` set
        from it: the digest of the bytes every section is checked against.
        """
        f = open(fp, "rb")
        try:
            source = cls(f, scan_jser(f, hasher))
            if hasher is not None:
                source.sha256 = hasher.hexdigest()
            return source
        except FileChanged as e:
            f.close()
            raise _changed(fp) from e
        except BaseException:
            f.close()
            raise

    def collisionInput(self) -> dict:
        """The contour names as contourNameCollisions reads them, no traces."""
        names, self._index.names = self._index.names, None
        return {"sections": [
            None if n is None else {"contours": n} for n in names
        ]}

    def sectionCount(self) -> int:
        return sum(1 for r in self._index.sections if r is not None)

    def sections(self):
        """Yield (section number, section data, (offset, bytes)) for every slot that is not null.

        The third item is the section's offset in the file and its bytes
        there, for the splice index (see OpenedJserIndex).
        """
        for snum, byte_range in enumerate(self._index.sections):
            if byte_range is None:
                continue
            try:
                raw = read_range(self._f, byte_range)
                section_data = fast_loads(raw)
            except FileChanged as e:
                raise _changed(self._f.name) from e
            except ValueError as e:
                raise SeriesOpenError(
                    f"{os.path.basename(self._f.name)} is not a valid series "
                    f"file (the file is corrupt or is not JSON)."
                ) from e
            yield snum, section_data, (byte_range[0], raw)
            section_data = raw = None
        try:
            check_unchanged(self._f, self._index)
        except FileChanged as e:
            raise _changed(self._f.name) from e

    def unchangedStat(self):
        """The file's stat if it is still the size and mtime the scan read, else None.

        Called after the last section is read. The inode and device come
        from the open handle, so they are the file the ranges were read from.
        """
        st = os.fstat(self._f.fileno())
        if (st.st_size, st.st_mtime_ns) != self._index.stamp:
            return None
        return st

    def close(self):
        self._f.close()


def _zarrAbove(folder : str) -> Optional[str]:
    """The nearest zarr that is folder or holds it, or None.

    A zarr is a folder whose name ends in "zarr", which is the test the image
    readers apply to src_dir. The letters inside a longer name (zarr-test,
    images.zarr.bak) do not make a zarr.
    """
    path = folder
    while True:
        if os.path.basename(path).endswith("zarr"):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def _setAside(folder : str) -> str:
    """Rename `folder` to a free name beside it and return that name.

    For openJser, which replaces a working folder that has no .ser and must
    be able to put it back. `createHiddenDir` would empty it in place, and it
    stops at a subfolder after deleting the files around it; this refuses a
    folder holding a subfolder before touching anything instead.
    """
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                raise OSError(
                    errno.ENOTEMPTY,
                    f"{folder} holds a folder ({entry.name}), so it was not replaced",
                )
    parent = os.path.dirname(folder)
    while True:
        aside = os.path.join(parent, f".opening-{secrets.token_hex(4)}.old")
        if not os.path.lexists(aside):
            break
    os.rename(folder, aside)
    return aside


def _closingDir(hidden_dir : str) -> str:
    """A free `.closing-<hex>` name beside a working folder, for Series.close.

    Short, since the series' own name may already be as long as a folder
    name can be. Never an existing path, so never the folder itself.
    """
    parent = os.path.dirname(hidden_dir)
    while True:
        closing_dir = os.path.join(parent, f".closing-{secrets.token_hex(4)}")
        if not os.path.lexists(closing_dir):
            return closing_dir


def _holdsSeriesFile(folder : str) -> bool:
    """True if `folder` is a dot folder with a `.ser` directly in it."""
    if not os.path.basename(folder).startswith("."):
        return False
    try:
        with os.scandir(folder) as entries:
            return any(
                e.name.lower().endswith(".ser") and e.is_file() for e in entries
            )
    except (OSError, ValueError):
        return False


def _insideWorkingFolder(folder : str) -> bool:
    """True if `folder` is, or is inside, a series' working folder.

    A working folder is a `.<name>` folder holding a `.ser`. A close deletes
    the whole folder (Series.close), so nothing a user asks PyReconstruct to
    keep, a backup folder above all, may be in one. Checked as written and
    with its links resolved: a link from outside into a working folder
    reaches files the close deletes, and a link from inside one is a path the
    close removes. A path that cannot be read (missing, or a NUL in it) is
    not inside one as far as this can tell; the caller reports it.
    """
    if not folder:
        return False
    paths = {os.path.abspath(folder)}
    try:
        paths.add(os.path.realpath(folder))
    except ValueError:
        pass  # a NUL in the path: reported by the caller
    for path in paths:
        while True:
            if _holdsSeriesFile(path):
                return True
            parent = os.path.dirname(path)
            if parent == path:
                break
            path = parent
    return False


def _putBack(aside : str, folder : str) -> bool:
    """Rename a folder set aside by `_setAside` back to where it was.

    Returns False if the rename fails. The files are then still whole under
    the set-aside name, and openJser keeps that folder and says where it is
    (see `_notPutBack`).
    """
    try:
        os.rename(aside, folder)
    except OSError:
        return False
    return True


def _notPutBack(fp : str, folder : str, aside : str, failure) -> SeriesOpenError:
    """The error for an open that ended without putting `folder` back.

    `failure` is the exception that stopped the open, or None for a cancel.
    """
    name = os.path.basename(fp)
    if failure is None:
        first = f"The open of {name} was canceled."
    else:
        first = f"PyReconstruct could not open {name} ({failure})."
    return SeriesOpenError(
        f"{first}\n\nPyReconstruct also could not put the folder {folder} "
        f"back. Its files are unchanged in:\n{aside}"
    )


def _deleteSetAside(aside : str):
    """Delete a set-aside folder once the open that replaced it is done.

    It holds only files (`_setAside` checked). One that cannot be removed is
    left where it is rather than failing an open that has succeeded.
    """
    try:
        for name in os.listdir(aside):
            os.remove(os.path.join(aside, name))
        os.rmdir(aside)
    except OSError:
        pass


def _changed(fp : str) -> SeriesOpenError:
    """The error for a .jser that changed on disk while it was being opened."""
    return SeriesOpenError(
        f"{os.path.basename(fp)} changed while it was being opened, so it "
        f"was not opened. Open it again."
    )


def _default_settings_store():
    """Resolve the default settings store for a `Series` with none injected.

    Delegates to `settings_store.default_settings_store()` rather than keeping
    a second cache of its own. That matters for more than tidiness: this
    function is what `Series.getOption`/`setOption` fall back on, so while it
    cached separately, `set_default_settings_store()` -- the sanctioned way to
    redirect settings away from the real `KHLab/PyReconstruct` QSettings
    domain -- closed only the store that `constants.getdatetime` uses and left
    every `getOption` call resolving the real one. A caller that redirected
    settings the documented way still got a half-open seam, and the half that
    worked looked like proof that it had worked.

    `Series.getOption` writes the default back when a key is absent, so a
    *read* through the missed half was a write: reading `series.user` stored
    `get_username()` into the real domain, which is how the developer's own
    username was overwritten once already.

    Behavior is unchanged for the shipped application: with no override
    installed the delegate lazily creates the same `QSettingsStore`. The Qt
    import stays deferred (`settings_store` imports `QSettings` inside
    `QSettingsStore._settings`), so resolving the default still pulls in no Qt.
    """
    if _SETTINGS_STORE is not None:
        return _SETTINGS_STORE
    from PyReconstruct.modules.backend.settings_store import (
        default_settings_store
    )
    return default_settings_store()


_PROGRESS_REPORTER_FACTORY = None


def _default_progress_reporter_factory():
    """Lazily resolve and cache the default Qt-backed ProgressReporter factory.

    Imported lazily so that this module does not pull in Qt just to resolve the
    default; behavior for GUI callers is identical to direct getProgbar use. The
    factory is a callable ``(text, cancel) -> ProgressReporter`` (the
    QtProgressReporter class), invoked fresh per operation.
    """
    global _PROGRESS_REPORTER_FACTORY
    if _PROGRESS_REPORTER_FACTORY is None:
        from PyReconstruct.modules.backend.progress import QtProgressReporter
        _PROGRESS_REPORTER_FACTORY = QtProgressReporter
    return _PROGRESS_REPORTER_FACTORY


def _openingText(name: str) -> str:
    """The progress text while a series opens, naming the series.

    An open runs one of two passes: `openJser` unpacking the .jser, or the
    series-data pass in `Series.__init__` that a recovered or already-unpacked
    working folder takes instead. Both say this, with the name the window
    title shows once the series is open.
    """
    return f"Opening {name}..."


@contextmanager
def _collectorPaused():
    """Keep the cyclic garbage collector off while a series opens.

    An open makes millions of objects that live on (the series data) or die
    by reference count (each section's decoded rows). The series itself holds
    cycles, but it stays live; the temporary section data is freed by
    reference counting, and an open of every test series, by either section
    path, left no unreachable cyclic garbage while the series stayed open.
    Left on, the collector walked the growing heap again and again,
    16.8 s of an 82 s first open of a 550,000-trace series. Reference
    counting still frees everything as before. Used as a decorator too.
    """
    was_on = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_on:
            gc.enable()


_NOTIFIER = None


def _default_notifier():
    """Lazily create and cache the default Qt-backed notifier.

    Imported lazily so that this module does not pull in Qt/GUI just to resolve
    the default; behavior for GUI callers is identical to the previous inline
    notify()/QApplication guard.
    """
    global _NOTIFIER
    if _NOTIFIER is None:
        from PyReconstruct.modules.backend.notifier import QtNotifier
        _NOTIFIER = QtNotifier()
    return _NOTIFIER


def _atomicWrite(fp : str, data):
    """Write bytes to a file atomically.

    Writes to a temp file in the same directory, flushes and fsyncs it, then
    os.replace()s it over the destination so a crash, power loss, or full disk
    mid-write can never leave a truncated file behind.

    Every call gets its own temp file, ``.save-<6 hex>.tmp`` in the same
    folder, created exclusively. With one shared ``<fp>.tmp``, a second write
    that started while the first was still streaming (a save delivered by the
    progress dialog's event processing) replaced the destination with that
    shared file, and the first write went on writing into what was now the
    user's file. The name leaves out the destination's own name on purpose:
    ``<fp>.tmp`` plus any unique tail is longer than ``<fp>.tmp``, and a series
    name that fit the old name would no longer fit the 255 character limit.

    Existing files keep their permissions. A new file gets the usual
    0o666-less-umask permissions.

    `data` may also be a callable that writes into the open temp file, so a
    caller can stream a file too large to build in memory first. Anything it
    raises removes the temp file and leaves the destination as it was.

        Params:
            fp (str): the destination filepath
            data (bytes or callable): the bytes to write, or a function taking
                the open binary file and writing the contents into it
    """
    try:
        mode = stat.S_IMODE(os.stat(fp).st_mode)
    except FileNotFoundError:
        mode = None

    def opener(path, flags):
        # Windows rejects read-only destinations. Keep the temp writable so
        # failure cleanup can delete it without changing either file's mode.
        return os.open(path, flags, 0o666 if mode is None or os.name == "nt" else mode)

    folder = os.path.dirname(fp)
    while True:
        tmp_fp = os.path.join(folder, f".save-{secrets.token_hex(3)}.tmp")
        try:
            # "x" is O_EXCL; POSIX replacements are restricted from creation.
            f = open(tmp_fp, "xb", opener=opener)
            break
        except FileExistsError:
            continue  # another write's temp file, or a crashed one; not ours
    try:
        with f:
            if mode is not None and os.name == "posix":
                # Restore bits masked by umask without resolving the path again.
                os.fchmod(f.fileno(), mode)
            if callable(data):
                data(f)
            else:
                f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # retry a transiently-locked replace (Windows AV/indexer/sync) so a
        # background save doesn't fail spuriously; real errors still propagate
        from PyReconstruct.modules.backend.func.atomic_io import replace_with_retry
        # A streaming writer can check the destination before replacing it.
        replace = getattr(data, "replaceDestination", replace_with_retry)
        replace(tmp_fp, fp)
    except BaseException:
        # best-effort cleanup of the temp file; the destination is untouched.
        # Not only on OSError: a streaming writer can stop for any reason (a
        # section it cannot read, an encoding error), and its half-written temp
        # file must not be left beside the series.
        try:
            if os.path.isfile(tmp_fp):
                os.remove(tmp_fp)
        except OSError:
            pass
        raise


def _sweepStaleSaveTemps(*folders):
    """Remove abandoned atomic-save files after a successful open.

    The 10 minute modification-time margin leaves recent files alone because
    another save may still be writing them. Age is a conservative heuristic,
    not a guarantee that a writer paused longer than the margin is inactive.
    """
    cutoff = datetime.now(timezone.utc).timestamp() - 10 * 60
    for folder in folders:
        try:
            with os.scandir(folder or os.curdir) as entries:
                for entry in entries:
                    if not re.fullmatch(r"\.save-[0-9a-f]{6}\.tmp", entry.name):
                        continue
                    try:
                        if (
                            entry.is_file(follow_symlinks=False)
                            and entry.stat(follow_symlinks=False).st_mtime < cutoff
                        ):
                            os.remove(entry.path)
                    except OSError:
                        pass  # locked, vanished, or otherwise inaccessible
        except OSError:
            pass  # best-effort cleanup must never prevent opening a series


## ---------------------------------------------------------------------------
## The record of a reorder (Reorder sections, Insert section)
##
## Before the first rename, the working folder gets REORDER_RECORD: every
## section of the index, each file that will move with the three names its
## move uses (its own, a temporary one, its new one), and a lookup of every
## file from just before. A series is unsettled while its working folder holds
## that record, and every write of it is refused (Series.reorderUnsettled); the
## guard is on from before Insert section writes its new file, or a reorder its
## record, until the record is gone. _settle puts each file it can locate back
## under its own name, and removes the record only once every file of the
## index shows there. A file is located only when exactly one of its names
## shows that very file: the same device, inode number, size and modification
## time. Nothing is ever renamed because it is the only file left, and no
## rename replaces a file (_renameNoReplace).
##
## One series at a time owns an operation (_Operation): it locks
## _RECORD_LOCK in the working folder (_FolderLock) before it writes anything,
## and lets go only once the record is removed, when the operation stops, when
## the series closes, or when its process ends (the system lets go then). An
## open settles a record only while it holds that lock itself, so a record
## whose owner may still be running is never undone, and only the owner may
## remove its record.
## ---------------------------------------------------------------------------

REORDER_RECORD = "reorder-record.json"

#: The file a series locks in its working folder while it reorders or
#: inserts a section, or while an open settles the folder (_FolderLock). It
#: stays in the folder and holds nothing.
_RECORD_LOCK = "reorder-record.lock"

#: The version of REORDER_RECORD this code writes and reads.
_RECORD_VERSION = 2

#: How fresh a timer file in a working folder has to be for the series to
#: count as open in a window (the same rule as MainWindow._seriesHolder).
_HEARTBEAT_SECONDS = 7

#: The ending of the name Insert section writes its new section's file under,
#: after `<series>.<number>`: the name does not end in a section number, so no
#: open takes the file for a section before it is moved to its own number.
_INSERTED_ENDING = ".insert"

#: The label of a record whose operation could not be read.
_EITHER_LABEL = "Reorder sections or Insert section"


def isTimerName(name : str) -> bool:
    """True for the name of a window's timer file (FieldWidget.markTime):
    ASCII digits only, the epoch second it was written."""
    return name.isascii() and name.isdigit()


def _number(text : str) -> Optional[int]:
    """The section number a name ends in, written as PyReconstruct writes it
    (ASCII digits, no leading zero), or None."""
    if re.fullmatch(r"0|[1-9][0-9]*", text):
        return int(text)
    return None


def _taken(path : str) -> Optional[bool]:
    """True if something has this name (a broken link too), False if nothing
    does, None if the lookup failed. os.path.lexists says False for a failed
    lookup as well, so it cannot tell a free name from one it could not check.
    """
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None
    return True


def _lookup(result : os.stat_result) -> tuple:
    """The four numbers of an os.lstat result that _shows compares."""
    return (result.st_dev, result.st_ino, result.st_size, result.st_mtime_ns)


def _removeCreated(path : str, made : tuple, data : bytes) -> bool:
    """Remove the file Insert section created, only if it is still at `path`:
    the same device and inode number (`made`, none on a drive that gives no
    inode numbers) and the bytes it wrote. True once nothing has the name."""
    try:
        with open(path, "rb") as f:
            mine = (
                made[1] != 0 and _lookup(os.fstat(f.fileno()))[:2] == made
                and f.read() == data
            )
        if mine:
            os.remove(path)
    except OSError:
        pass
    return _taken(path) is False


def _isCreated(path : str, created : Optional[tuple], lookup : tuple) -> bool:
    """True if `path` still has the file Insert section created, as it wrote
    it: `created` is what Section.new returned (its device and inode number,
    and the bytes it wrote), `lookup` a lookup of `path` just before. The file
    opened now must have that device and inode number, the lookup's too where
    it gives one, the lookup's size, and exactly those bytes."""
    if created is None:
        return False
    made, data = created
    try:
        with open(path, "rb") as f:
            now = _lookup(os.fstat(f.fileno()))
            return (
                now[:2] == tuple(made)
                and (not lookup[1] or tuple(lookup[:2]) == now[:2])
                and now[2] == lookup[2] == len(data)
                and f.read() == data
            )
    except OSError:
        return False


def _shows(lookup : tuple, path : str) -> Optional[bool]:
    """Whether a lookup of this name now shows the file `lookup` was taken of:
    the same device, inode number, size and modification time.

    False when nothing has the name, or what has it is another file. None
    when it cannot tell: the lookup failed, or the file system gives no inode
    numbers (`lookup` has none), so a file there may or may not be it.
    """
    try:
        now = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    if not lookup[1]:
        return None
    return _lookup(now) == tuple(lookup)


def _platformNoReplace():
    """The system's rename that refuses an existing target, or None.

    Linux has renameat2 with RENAME_NOREPLACE and macOS renamex_np with
    RENAME_EXCL. The function returned renames and returns True, raises
    the OSError of the rename (FileExistsError when the target is taken), or
    returns False when this file system does not offer it.
    """
    import ctypes
    import sys

    if not (sys.platform.startswith("linux") or sys.platform == "darwin"):
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
    except (OSError, TypeError):
        return None
    if sys.platform.startswith("linux"):
        call = getattr(libc, "renameat2", None)
        if call is None:
            return None
        call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        call.restype = ctypes.c_int

        def rename(src, dst):
            # AT_FDCWD (-100) for both folders, RENAME_NOREPLACE (1)
            return call(-100, os.fsencode(src), -100, os.fsencode(dst), 1)
    elif sys.platform == "darwin":
        call = getattr(libc, "renamex_np", None)
        if call is None:
            return None
        call.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        call.restype = ctypes.c_int

        def rename(src, dst):
            # RENAME_EXCL (0x4)
            return call(os.fsencode(src), os.fsencode(dst), 0x4)
    else:
        return None
    unsupported = {
        errno.EINVAL, errno.ENOSYS, getattr(errno, "ENOTSUP", errno.EINVAL),
        getattr(errno, "EOPNOTSUPP", errno.EINVAL),
    }

    def noReplace(src, dst) -> bool:
        if rename(src, dst) == 0:
            return True
        err = ctypes.get_errno()
        if err in unsupported:
            return False
        raise OSError(err, os.strerror(err), src, None, dst)

    return noReplace


_NO_REPLACE = _platformNoReplace()


def _renameNoReplace(src : str, dst : str):
    """Rename src to dst, never over a file that has the name dst.

    On Linux and macOS the system refuses a taken target in the rename itself
    (_platformNoReplace). On Windows os.rename never replaces a file. Where
    the file system offers neither (some network shares), the file gets dst
    as a second name (os.link, which refuses a taken name too), then loses
    src. If that cannot be done either, this file is not renamed: an OSError
    names it. A stop between the two steps leaves the file under both names, which
    no lookup locates (_MovedFile.located), so it stays where it is.

        Raises:
            FileExistsError: dst is taken; nothing was renamed
            OSError: the rename failed, or this file system has no rename
                that refuses a taken name
    """
    if _NO_REPLACE is not None:
        if _NO_REPLACE(src, dst):
            return
    elif os.name == "nt":
        os.rename(src, dst)
        return
    try:
        os.link(src, dst)
    except FileExistsError:
        raise
    except OSError as e:
        raise OSError(
            e.errno,
            "PyReconstruct could not move this file without risking a "
            f"replacement, so it stayed where it was ({e.strerror or e})",
            src, None, dst,
        ) from e
    os.remove(src)


#: The working folders this process has locked (_FolderLock), by the lock
#: file's path: a second series of this process is refused even where the
#: system's lock would let one process lock a file twice
_LOCKED : "weakref.WeakValueDictionary[str, _FolderLock]" = weakref.WeakValueDictionary()


class _FolderLock:
    """An exclusive lock on _RECORD_LOCK in one working folder.

    The system lets go of it when its process ends, so a lock that cannot be
    taken means another series or process may be changing the section files
    now; one that can be taken means none is. Take only ever tries once and
    never waits.
    """

    def __init__(self, fd : int, path : str, key : str):
        self.fd : Optional[int] = fd
        self.path = path
        self.key = key
        self.file = _lookup(os.fstat(fd))[:2]

    @classmethod
    def take(cls, folder : str, create : bool = True) -> "_FolderLock":
        """Lock the folder's lock file, made if `create` and missing.

            Raises:
                BlockingIOError: another series or process holds it
                FileNotFoundError: there is no lock file, and `create` is off
                OSError: it could not be made or locked, so whether another
                    holds it is unknown
        """
        path = os.path.join(folder, _RECORD_LOCK)
        key = os.path.normcase(os.path.realpath(path))
        if key in _LOCKED:
            raise BlockingIOError(errno.EAGAIN, "another series has the working folder", path)
        flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0), 0o644)
        try:
            if sys.platform == "win32":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except OSError as e:
                    # Windows does not say whether another holds it
                    raise BlockingIOError(errno.EAGAIN, str(e), path) from e
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            lock = cls(fd, path, key)
        except BaseException:
            os.close(fd)
            raise
        _LOCKED[key] = lock
        return lock

    def holds(self) -> bool:
        """True while it is locked and its file is still the one in the folder."""
        if self.fd is None:
            return False
        try:
            return _lookup(os.stat(self.path))[:2] == self.file
        except OSError:
            return False

    def release(self):
        """Let go of it. Safe to call again."""
        fd, self.fd = self.fd, None
        if fd is None:
            return
        if _LOCKED.get(self.key) is self:
            del _LOCKED[self.key]
        try:
            if sys.platform == "win32":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            os.close(fd)  # the system lets go of the lock with its last handle

    def __del__(self):
        try:
            self.release()
        except Exception:
            pass


def _lockBusy(folder : str) -> Optional[str]:
    """Why a series or process may be changing this folder's section files
    now (its lock is held, or could not be checked), or None. Takes and lets
    go of the lock; makes no lock file."""
    try:
        _FolderLock.take(folder, create=False).release()
    except FileNotFoundError:
        return None  # an owner makes the file before anything else
    except BlockingIOError:
        return _IN_USE
    except OSError as e:
        return f"{_UNCHECKED} {e}"
    return None


#: Why an open, a Close or an operation leaves a working folder alone
_IN_USE = (
    "This series is open in another window or script, and it is reordering "
    "or inserting a section there."
)
_UNCHECKED = (
    "PyReconstruct could not check whether another window or script is "
    "reordering or inserting a section in this series:"
)


class _Operation:
    """One Reorder sections or Insert section of a series, from before it
    writes anything until its record is removed, it stops, or the series
    closes (Series._beginOperation, Series._endOperation). While it lasts the
    series holds the folder's lock, and its own writes are refused."""

    def __init__(self, label : str, lock : _FolderLock):
        self.label = label
        self.lock = lock
        self.record : Optional["_ReorderRecord"] = None  # once it is on disk


class _MovedFile:
    """One section file in a reorder record that moves."""

    def __init__(self, section : int, names : tuple, lookup : tuple, inserted : bool):
        self.section = section
        self.own, self.temp, self.new = names
        self.names = names
        self.lookup = lookup
        self.inserted = inserted

    @property
    def target(self) -> int:
        """The number it moves to."""
        return int(self.new.rsplit(".", 1)[1])

    def located(self, folder : str) -> Optional[str]:
        """The one name a lookup shows this file under, or None: under none,
        under more than one, or a lookup of one of its names could not tell."""
        shown = []
        for name in dict.fromkeys(self.names):
            seen = _shows(self.lookup, os.path.join(folder, name))
            if seen is None:
                return None
            if seen:
                shown.append(name)
        return shown[0] if len(shown) == 1 else None

    def gone(self, folder : str, owned : set) -> bool:
        """For Insert's new file: True once nothing is under its own or
        temporary name, and its new name is free, or is the own name of a
        file of the index (`owned`) and a lookup shows another file there."""
        new = os.path.join(folder, self.new)
        return (
            _taken(os.path.join(folder, self.own)) is False
            and _taken(os.path.join(folder, self.temp)) is False
            and (
                _shows(self.lookup, new) is False if self.new in owned
                else _taken(new) is False
            )
        )

    def describe(self, folder : str) -> str:
        """The section, and the names that may hold its file."""
        held = [
            name for name in dict.fromkeys(self.names)
            if _taken(os.path.join(folder, name)) is not False
        ]
        who = "the new section" if self.inserted else f"section {self.section}"
        return f"{who} ({' or '.join(held) if held else 'not found'})"


class _KeptFile:
    """A section file in a reorder record that keeps its name."""

    def __init__(self, section : int, name : str, lookup : tuple):
        self.section = section
        self.name = name
        self.lookup = lookup

    def there(self, folder : str) -> bool:
        """True if a lookup shows this very file under its name."""
        return _shows(self.lookup, os.path.join(folder, self.name)) is True

    def describe(self, folder : str) -> str:
        held = _taken(os.path.join(folder, self.name)) is not False
        return f"section {self.section} ({self.name if held else 'not found'})"


class _ReorderRecord:
    """A reorder's record (REORDER_RECORD), checked whole when it is read."""

    OPERATIONS = {"reorder": "Reorder sections", "insert": "Insert section"}

    def __init__(self, operation : str, files : list, kept : list):
        self.operation = operation
        self.files = files  # _MovedFile, each file that moves
        self.kept = kept  # _KeptFile, every other section of the index

    @property
    def label(self) -> str:
        return self.OPERATIONS[self.operation]

    def dumps(self) -> bytes:
        return json.dumps({
            "version": _RECORD_VERSION,
            "operation": self.operation,
            "files": [
                {
                    "section": f.section,
                    "names": list(f.names),
                    "lookup": list(f.lookup),
                    "inserted": f.inserted,
                }
                for f in self.files
            ],
            "kept": [
                {"section": k.section, "name": k.name, "lookup": list(k.lookup)}
                for k in self.kept
            ],
        }, indent=1).encode()

    @classmethod
    def read(cls, folder : str) -> "_ReorderRecord":
        """The record in this folder. Raises OSError if it cannot be read and
        ValueError if it is not a record of a possible Reorder sections or
        Insert section: every key, name and number, and how they relate."""
        with open(os.path.join(folder, REORDER_RECORD), "rb") as f:
            raw = f.read()
        try:
            record = cls._parse(raw)
        except ValueError:
            raise
        except Exception as e:
            # a shape the checks did not expect (a list where a name goes)
            raise ValueError(
                f"{REORDER_RECORD} is not a reorder record ({type(e).__name__})"
            ) from e
        record._check()
        return record

    @classmethod
    def _parse(cls, raw : bytes) -> "_ReorderRecord":
        data = json.loads(raw)

        def number(value) -> bool:
            return type(value) is int and value >= 0

        def plain(name) -> bool:
            if not (
                isinstance(name, str) and name not in ("", ".", "..")
                and os.path.basename(name) == name
                and not any(c in name for c in "/\\\0")
            ):
                return False
            try:
                os.fsencode(name)  # a name the file system cannot take
            except UnicodeError:
                return False
            return True

        def lookup(value) -> bool:
            return isinstance(value, list) and len(value) == 4 and all(number(n) for n in value)

        def ownName(name : str, section : int, ending : str = "") -> bool:
            # "<prefix>.<section><ending>", with a prefix
            suffix = f".{section}{ending}"
            return name.endswith(suffix) and len(name) > len(suffix)

        if not (
            isinstance(data, dict)
            and set(data) == {"version", "operation", "files", "kept"}
            and type(data["version"]) is int and data["version"] == _RECORD_VERSION
            and isinstance(data["operation"], str) and data["operation"] in cls.OPERATIONS
            and isinstance(data["files"], list) and data["files"]
            and isinstance(data["kept"], list)
        ):
            raise ValueError(f"{REORDER_RECORD} is not a reorder record")
        files = []
        for entry in data["files"]:
            if not (
                isinstance(entry, dict)
                and set(entry) == {"section", "names", "lookup", "inserted"}
                and number(entry["section"])
                and isinstance(entry["names"], list) and len(entry["names"]) == 3
                and all(plain(n) for n in entry["names"])
                and lookup(entry["lookup"])
                and type(entry["inserted"]) is bool
            ):
                raise ValueError(f"{REORDER_RECORD} has an entry not as written")
            own, temp, new = entry["names"]
            prefix, _, ending = new.rpartition(".")
            if not (
                temp == new + ".temp" and prefix and _number(ending) is not None
                and own not in (new, temp)
                and ownName(own, entry["section"], _INSERTED_ENDING if entry["inserted"] else "")
            ):
                raise ValueError(f"{REORDER_RECORD} has names not as written")
            files.append(_MovedFile(
                entry["section"], (own, temp, new), tuple(entry["lookup"]), entry["inserted"]
            ))
        kept = []
        for entry in data["kept"]:
            if not (
                isinstance(entry, dict)
                and set(entry) == {"section", "name", "lookup"}
                and number(entry["section"])
                and plain(entry["name"]) and ownName(entry["name"], entry["section"])
                and lookup(entry["lookup"])
            ):
                raise ValueError(f"{REORDER_RECORD} has an entry not as written")
            kept.append(_KeptFile(entry["section"], entry["name"], tuple(entry["lookup"])))
        return cls(data["operation"], files, kept)

    def _check(self):
        """Raise ValueError unless this is a possible Reorder sections or
        Insert section: each section, name and file once, every new name and
        every kept name `<series>.<number>` with one series name, no two
        sections sent to one number, and an insert that only makes room for
        its new section."""
        moved = [f for f in self.files if not f.inserted]
        inserted = [f for f in self.files if f.inserted]
        index = [f.section for f in moved] + [k.section for k in self.kept]
        kept_names = {k.name for k in self.kept}
        # a lookup is of one file: two entries cannot show the same one
        # (a drive with no inode numbers gives none to compare)
        files = [tuple(e.lookup[:2]) for e in self.files + self.kept if e.lookup[1]]
        if (
            not index
            or len(set(index)) != len(index)
            or any(len({getattr(f, n) for f in self.files}) != len(self.files) for n in ("own", "temp", "new"))
            or len(kept_names) != len(self.kept)
            or kept_names & {n for f in self.files for n in f.names}
            or len(set(files)) != len(files)
        ):
            raise ValueError(f"{REORDER_RECORD} names a section or a file twice")
        prefixes = {f.new.rpartition(".")[0] for f in self.files}
        if len(prefixes) != 1 or any(
            k.name != f"{next(iter(prefixes))}.{k.section}" for k in self.kept
        ):
            raise ValueError(f"{REORDER_RECORD} has new names for more than one series")
        final = {f.section: f.target for f in moved}
        final.update({k.section: k.section for k in self.kept})
        targets = list(final.values()) + [f.target for f in inserted]
        if len(set(targets)) != len(targets):
            raise ValueError(f"{REORDER_RECORD} sends two sections to one number")
        if self.operation == "reorder":
            if inserted:
                raise ValueError(f"{REORDER_RECORD} has a new section in a reorder")
            return
        if len(inserted) != 1 or inserted[0].section != max(index) + 1:
            raise ValueError(f"{REORDER_RECORD} does not name one new section after the last")
        at = inserted[0].target
        shift = at in final
        if any(final[n] != (n + 1 if shift and n >= at else n) for n in final):
            raise ValueError(f"{REORDER_RECORD} is not an insert at section {at}")


class _Unsettled:
    """Why a series is unsettled, for its messages: the operation that
    stopped, and what is not confirmed under its own number, or the problem
    with its record. `in_use` when another window may have the folder."""

    def __init__(self, label : str, unconfirmed : list, problem : Optional[str] = None, in_use : bool = False, running : bool = False, back : bool = False):
        self.label = label
        self.unconfirmed = unconfirmed  # descriptions, from _MovedFile.describe
        self.problem = problem  # the record could not be read or removed
        self.in_use = in_use
        self.running = running  # the reorder has not finished or stopped yet
        self.back = back  # every file is back; only the record is left

    def explain(self) -> str:
        """The sentence the messages give for it."""
        if self.unconfirmed:
            return f"Not confirmed: {', '.join(self.unconfirmed)}."
        text = self.problem or f"The working folder still holds {REORDER_RECORD}."
        return text if text.endswith(".") else text + "."


def _running(label : str) -> _Unsettled:
    """The guard while a reorder runs, until it settles or finishes."""
    return _Unsettled(label, [], f"{label} has not finished.", running=True)


def _settle(folder : str, record : _ReorderRecord) -> Optional[_Unsettled]:
    """Put back under its own name every file of the record a lookup locates,
    and remove the record once every file of the index shows there and no
    file is under a number that no section had.

    Holds no state of its own, so running it again is always safe. Pass 1
    renames each located file from a numbered name that is not its own to its
    temporary name, pass 2 each one from its temporary name to its own. Each
    rename needs a free target and never replaces a file (_renameNoReplace);
    one that raises leaves the file for the last look to find. Insert's new
    file is deleted where it is located, and the record names no other file
    that lookup could show (_ReorderRecord._check). A file no lookup locates
    is left where it is.

        Returns:
            None once every file is back and the record is gone, otherwise
            what is not confirmed
    """
    def path(name):
        return os.path.join(folder, name)

    def rename(src, dst):
        if _taken(path(dst)) is not False:
            return
        try:
            _renameNoReplace(path(src), path(dst))
        except OSError:
            pass

    for f in record.files:
        where = f.located(folder)
        if where is None:
            continue
        if f.inserted:
            try:
                os.remove(path(where))
            except OSError:
                pass
        elif where == f.new:
            rename(f.new, f.temp)
    for f in record.files:
        if not f.inserted and f.located(folder) == f.temp:
            rename(f.temp, f.own)

    # a number no section had before must be free again: a file there would
    # be read as a section at the next open
    owned = {f.own for f in record.files if not f.inserted} | {k.name for k in record.kept}
    unconfirmed = []
    for f in record.files:
        if f.inserted:
            if not f.gone(folder, owned):
                unconfirmed.append(f.describe(folder))
        elif f.located(folder) != f.own:
            unconfirmed.append(f.describe(folder))
        elif f.new not in owned and _taken(path(f.new)) is not False:
            unconfirmed.append(f"{f.new} (a file PyReconstruct did not expect there)")
    unconfirmed += [k.describe(folder) for k in record.kept if not k.there(folder)]
    if unconfirmed:
        return _Unsettled(record.label, unconfirmed)
    try:
        os.remove(path(REORDER_RECORD))
    except FileNotFoundError:
        pass
    except OSError as e:
        return _Unsettled(
            record.label, [],
            "Every section file is back under its own number, but PyReconstruct "
            f"could not remove {REORDER_RECORD} from the working folder: {e}",
            back=True,
        )
    return None


def unsettledStopText(unsettled : _Unsettled, jser_fp : str, hidden_dir : str) -> str:
    """What the window says when a reorder stops and cannot be settled, and
    the series closes (MainWindow.closeUnsettledSeries)."""
    if jser_fp:
        saved = f"The file saved last is unchanged:\n{jser_fp}"
    else:
        saved = (
            "This series has not been saved yet, so the working folder is its "
            "only copy."
        )
    if unsettled.unconfirmed:
        stopped = (
            f"{unsettled.label} stopped, and PyReconstruct could not confirm that "
            "every section file is back under its own number."
        )
    else:
        stopped = f"{unsettled.label} stopped."
    if unsettled.back:
        why = (
            f"PyReconstruct will not save this series from its working folder "
            f"while {REORDER_RECORD} is there."
        )
    else:
        why = (
            "A section number could now hold another section's file, so "
            "PyReconstruct will not save this series from its working folder."
        )
    return (
        f"{stopped}\n\n{unsettled.explain()}\n\n"
        f"{why} The series will close. {saved}\n\n"
        "The working folder is kept and is checked again the next time this "
        f"series is opened:\n{hidden_dir}"
    )


def unsettledOpenText(unsettled : _Unsettled, aside : str) -> str:
    """What the window asks at an open while the working folder is still
    unsettled (MainWindow._recoverUnsavedSeries)."""
    return (
        f"The last time this series was open, {unsettled.label} stopped. "
        "PyReconstruct still cannot confirm that every section file in the "
        "working folder is under its own number, so the unsaved version cannot "
        f"be opened.\n\n{unsettled.explain()}\n\n"
        "Open the series as it was last saved? The working folder will be "
        f"moved to:\n{aside}"
    )


def _nameMax(folder : str) -> int:
    """The longest file name, in bytes, the file system of this folder takes."""
    try:
        return os.pathconf(folder, "PC_NAME_MAX")
    except (AttributeError, OSError, ValueError):
        return 255


def unsettledAside(hidden_dir : str) -> str:
    """A free name beside an unsettled working folder, to move it to:
    `.<series>.unsettled-<local date and time>`, the series name shortened to
    fit the file system's longest name. PyReconstruct never removes it.

        Raises:
            OSError: no free name could be found, or a lookup could not tell
    """
    parent, base = os.path.split(hidden_dir)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    limit = _nameMax(parent or os.curdir)
    for n in range(1, 100):
        ending = f".unsettled-{stamp}" + (f"-{n}" if n > 1 else "")
        name = base
        while name and len(os.fsencode(name + ending)) > limit:
            name = name[:-1]
        aside = os.path.join(parent, name + ending)
        held = _taken(aside)
        if held is False:
            return aside
        if held is None:
            raise OSError(
                errno.EIO, "a name beside the working folder could not be checked", aside
            )
    raise FileExistsError(errno.EEXIST, "no free name beside the working folder", aside)


def _openElsewhere(folder : str) -> Optional[str]:
    """Why a window may have this working folder open, or None if none does:
    its timer file is younger than _HEARTBEAT_SECONDS (FieldWidget.markTime),
    or the folder could not be listed to tell."""
    import time
    try:
        names = os.listdir(folder)
    except OSError as e:
        return (
            "PyReconstruct could not read the working folder to check whether "
            f"another window has this series open: {e}"
        )
    if any(
        isTimerName(name) and round(time.time()) - int(name) <= _HEARTBEAT_SECONDS
        for name in names
    ):
        return "This series is open in another window, and a reorder there has not finished."
    return None


def holdsReorderRecord(folder : str) -> bool:
    """True if the working folder holds a reorder's record, or a lookup of
    it could not tell."""
    return _taken(os.path.join(folder, REORDER_RECORD)) is not False


def _recordLabel(folder : str) -> str:
    """The operation the record in this folder names, for a message about a
    record that is not checked whole; _EITHER_LABEL if it cannot be read."""
    try:
        with open(os.path.join(folder, REORDER_RECORD), "rb") as f:
            return _ReorderRecord.OPERATIONS[json.loads(f.read())["operation"]]
    except Exception:
        return _EITHER_LABEL


def settleWorkingFolder(folder : str) -> Optional[_Unsettled]:
    """Settle a working folder before a series is built from it.

    Nothing to do without a record, unless another series or process holds
    the folder's lock (in_use: it is about to write one). With one, nothing
    changes while a window
    may have the folder open (_openElsewhere), or while another series or
    process holds its lock or the lock cannot be taken (_FolderLock): the
    result is `in_use`. Otherwise _settle runs, under the lock. A record that cannot be read, or that is not a
    record of a possible reorder, changes nothing: the folder stays unsettled.

        Returns:
            None if the folder holds no record, or no longer does
    """
    if not holdsReorderRecord(folder):
        # an operation that has not written its record yet holds the lock
        busy = _lockBusy(folder)
        return None if busy is None else _Unsettled(_EITHER_LABEL, [], busy, in_use=True)
    elsewhere = _openElsewhere(folder)
    if elsewhere is not None:
        return _Unsettled(_recordLabel(folder), [], elsewhere, in_use=True)
    try:
        lock = _FolderLock.take(folder)
    except BlockingIOError:
        return _Unsettled(_recordLabel(folder), [], _IN_USE, in_use=True)
    except OSError as e:
        return _Unsettled(_recordLabel(folder), [], f"{_UNCHECKED} {e}", in_use=True)
    try:
        # read under the lock: the owner may have removed it meanwhile
        if not holdsReorderRecord(folder):
            return None
        try:
            record = _ReorderRecord.read(folder)
        except (OSError, ValueError) as e:
            return _Unsettled(
                _recordLabel(folder), [],
                f"PyReconstruct could not read its record of the section numbers, "
                f"{REORDER_RECORD}: {e}",
            )
        return _settle(folder, record)
    finally:
        lock.release()


def renamedSeriesFile(filename : str, old_name : str, new_name : str) -> str:
    """The filename with its series-name PREFIX swapped, else unchanged.

    Section files are named "<series name>.<section number>" (plus the
    "<series name>.ser" index). A plain str.replace also rewrote the numeric
    suffix wherever the old name's text occurred in it: Save-As a series
    named "5" turned file "5.55" into "6.66" (section silently renumbered)
    and collided with the real "5.66", overwriting one section outright
    (found 2026-08-28). Only the prefix before the LAST dot is compared and
    swapped, and only for section-number or .ser suffixes.
    """
    stem, sep, suffix = filename.rpartition(".")
    if sep and stem == old_name and (suffix.isdigit() or suffix == "ser"):
        return f"{new_name}.{suffix}"
    return filename


class _FolderNotRestored(OSError):
    """A working folder move failed, and undoing it failed too.

    `__cause__` is the error that stopped the move; `folder` is where the
    working folder is now.
    """

    def __init__(self, err : OSError, folder : str):
        super().__init__(str(err))
        self.folder = folder


def _moveWorkingFolder(old_dir : str, new_dir : str, old_name : str, new_name : str) -> bool:
    """Move a series' working folder to new_dir and rename its files for new_name.

    A step that fails undoes the steps before it, so the folder is back at
    old_dir under its old names, and the error is raised. When an undo fails
    too, _FolderNotRestored says where the folder is. A folder that cannot be
    renamed into place (another drive) is copied there, and old_dir is left
    for the caller to remove once the series names the copy; a failed copy is
    removed when it can be, and old_dir is never touched.

        Params:
            old_dir (str): the series' working folder
            new_dir (str): where it goes; may be old_dir itself (Save As onto
                the current path)
            old_name (str): the series name its files carry
            new_name (str): the series name they get
        Returns:
            (bool): True if the folder was copied rather than moved
        Raises:
            _FolderNotRestored: a step failed, and so did undoing it
    """
    from PyReconstruct.modules.backend.func.atomic_io import replace_with_retry
    from .section_read_ahead import READ_AHEAD

    READ_AHEAD.stop()

    # Save-As onto the current path: the hidden dir is already in place --
    # moving it onto itself would fail (or nest it), so just rename files
    same_dir = _sameFolder(old_dir, new_dir)
    moved = copied = False
    renamed = []
    try:
        if not same_dir:
            # clear any stale hidden dir at the destination: a move would
            # otherwise nest the old dir inside it, orphaning every filepath
            if os.path.isdir(new_dir):
                removeSeriesFiles(new_dir)
                shutil.rmtree(new_dir)
            try:
                os.rename(old_dir, new_dir)
                moved = True
            except OSError:
                # another drive: copy, keeping the original until the series
                # names the copy. Not into the folder itself.
                if _isInside(new_dir, old_dir):
                    raise
                os.mkdir(new_dir)
                copied = True
                try:
                    shutil.copytree(old_dir, new_dir, symlinks=True, dirs_exist_ok=True)
                except shutil.Error as e:
                    # copytree lists every file it could not copy; one says why
                    errors = e.args[0] if e.args else None
                    if isinstance(errors, list) and errors:
                        raise OSError(errors[0][-1]) from e
                    raise

        ## Manually hide dir if Windows
        if os.name == "nt":
            subprocess.check_call(["attrib", "+H", new_dir])

        ## Rename all files (prefix-only: see renamedSeriesFile)
        for f in os.listdir(new_dir):
            new_f = renamedSeriesFile(f, old_name, new_name)
            if new_f != f:
                src = os.path.join(new_dir, f)
                dst = os.path.join(new_dir, new_f)
                os.rename(src, dst)
                renamed.append((src, dst))
    except BaseException as e:
        if copied:
            # the original was never touched; the copy is only in the way,
            # and a part that cannot be removed is left
            try:
                removeSeriesFiles(new_dir)
                shutil.rmtree(new_dir)
            except OSError:
                pass
            raise
        try:
            for src, dst in reversed(renamed):
                replace_with_retry(dst, src)
            if moved:
                replace_with_retry(new_dir, old_dir)
        except OSError as undo:
            raise _FolderNotRestored(undo, new_dir if moved else old_dir) from e
        raise
    return copied


class _Moved:
    """What Series._moveTo changed, so a failed Save As can put it back."""

    def __init__(self, series, section, b_section, old_name, new_name, old_dir, new_dir, copied):
        self.series = series
        self.old_name, self.new_name = old_name, new_name
        self.old_dir, self.new_dir = old_dir, new_dir
        self.copied = copied
        self.store = store_save.heldStore(series)
        self.jser_fp = series.jser_fp
        self.recovered = series._recovered_jser
        self._paths = (series.hidden_dir, series.filepath, dict(series.sections))
        self._loaded = [(s, s.filepath) for s in (section, b_section) if s]

    def restore(self):
        """Point the series and its loaded sections back, and give it its store."""
        series = self.series
        series.name = self.old_name
        series.jser_fp = self.jser_fp
        series._recovered_jser = self.recovered
        series.hidden_dir, series.filepath, series.sections = self._paths
        for section, fp in self._loaded:
            section.filepath = fp
        if self.store is not None:
            store_save.attach(series, self.store)

    def settle(self, folder : str):
        """Point the series at the working folder where a failed undo left it.

        A move back can stop part way, with some files under the old series
        name and some under the new one. Each file is found under whichever
        name it has. At the old folder the series is back at its old .jser,
        with its store; anywhere else it stays at the new path, and its store,
        keyed by the old one, is released.
        """
        series = self.series
        # one folder under two spellings (a Save As that only changes the
        # name's capitalization, on a disk that ignores case) is the old one
        at_old = folder == self.old_dir or _sameFolder(folder, self.old_dir)
        if at_old:
            folder = self.old_dir
            self.restore()
        else:
            if self.store is not None:
                store_save.attach(series, self.store)
                store_save.release(series)
        try:
            names = set(os.listdir(folder))
        except OSError:
            names = set()

        def found(fp):
            old_f = os.path.basename(fp)
            new_f = renamedSeriesFile(old_f, self.old_name, self.new_name)
            if old_f in names and (at_old or new_f not in names):
                return os.path.join(folder, old_f)
            if new_f in names or not at_old:
                return os.path.join(folder, new_f)
            return os.path.join(folder, old_f)

        hidden_dir, filepath, sections = self._paths
        series.hidden_dir = folder
        series.filepath = found(filepath)
        series.sections = {
            snum: os.path.basename(found(fname)) for snum, fname in sections.items()
        }
        for section, fp in self._loaded:
            section.filepath = found(fp)

        # an open after a crash resumes a working folder only by its
        # "<name>.ser" (Series.openJser), and replaces any other
        # A name that differs only in case can be the same file: it is left
        # as it is, and never removed as the old copy.
        ser = os.path.join(folder, f"{series.name}.ser")
        found_ser = series.filepath
        if found_ser != ser and _isSameFile(found_ser, ser) is not True:
            series.filepath = ser
            series._save_notice_held = True
            try:
                series.save()
            except OSError:
                series.filepath = found_ser
            else:
                if _isSameFile(found_ser, ser) is False:
                    try:
                        os.remove(found_ser)
                    except OSError:
                        pass
            finally:
                series._save_notice_held = False


def _isSameFile(a : str, b : str) -> Optional[bool]:
    """True if a and b are one file, False if two, None if that cannot be told."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return None


def _sameFolder(a : str, b : str) -> bool:
    """True if a and b are one existing folder (another case of one name, a link)."""
    return os.path.isdir(a) and os.path.isdir(b) and os.path.samefile(a, b)


def _isInside(path : str, folder : str) -> bool:
    """True if path is folder or anything in it."""
    path, folder = os.path.abspath(path), os.path.abspath(folder)
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False  # another drive (Windows)


class Series():
    
    qsettings_defaults = default_settings.copy()
    qsettings_series_defaults = default_series_settings.copy()

    ## The pixel-dust threshold Clean up offers first (px^2, see
    ## findPixelDustTraces). The label import skips an outline at or below it,
    ## so an import writes no trace that this scan would then remove.
    PIXEL_DUST_DEFAULT_PX = 10.0

    ## The section numbers whose working file is still a stub (lazy_sections.py)
    _lazy : "set | frozenset" = frozenset()
    ## The mag a section whose working file has none takes, once read (missingMag)
    _missing_mag : Optional[float] = None
    ## The guard (reorderUnsettled), besides the record on disk: the
    ## operation this series runs, from before it writes anything until its
    ## record is removed, it stops or the series closes (_Operation); and why
    ## an operation of this series stopped and left its record
    _operation : Optional[_Operation] = None
    _reorder_unsettled : Optional[_Unsettled] = None
    ## The name of the timer file the window that has this series writes
    ## (FieldWidget.markTime); None for a series a script opened
    heartbeat : Optional[str] = None

    def __init__(self, filepath : str, sections : dict, get_series_data=True):
        """Load the series file.

        (This function is not used to open a JSER file.)
        
            Params:
                filepath (str): the filepath for the series JSON file
                sections (dict): section basename for each section
                get_series_data (bool): True if series data should be loaded
        """
        self.filepath = filepath
        self.sections = sections
        self.name = os.path.basename(self.filepath)[:-4]

        ## The series' one trace-id issuer. One per series because uniqueness
        ## is series-global (`trace_id.py`), and it lives HERE rather than on
        ## any store because a store's lifetime is one build: before this,
        ## `Section._rebuildColumnarStore` took its issuer from the OUTGOING
        ## store, and the first build has no outgoing store, so the chain was
        ## never seeded and every trace in every shipped session carried no id
        ## at all. Assigned before anything below can load a section --
        ## `self.data.refresh()` walks every section on the `openJser` fast
        ## path -- and both `openJser` entry paths (the hidden-directory fast
        ## path and the full .jser unpack) construct their Series through this
        ## method, so both are seeded. Ids reach memory only; no byte of any
        ## .jser changes.
        self.trace_id_issuer = TraceIDIssuer()

        with open(filepath, "rb") as f:
            series_data = fast_loads(f.read())

        Series.updateJSON(series_data)

        self.jser_fp = ""
        self._recovered_jser = None
        self.hidden_dir = os.path.dirname(self.filepath)
        self.modified = False
        ## True when the series' own data holds a change that is not a user
        ## edit (the series code set at open) and the .jser lacks it: the
        ## .jser is written at close without asking, and no section is
        ## rewritten for it. Cleared by any save of the .jser or the store.
        self.unsaved_series_data = False

        self.current_section = series_data["current_section"]
        self.src_dir = series_data["src_dir"]
        self.screen_mag = 0  # default value for screen mag (will be calculated when generateView called)
        self.window = series_data["window"]
        self.palette_traces = dict((
            (name, [Trace.fromList(trace) for trace in palette_group])
            for name, palette_group in series_data["palette_traces"].items()
        ))
        # object defaults per palette item (fork #419), stored as a parallel
        # list per palette so the trace rows keep the shape older builds read
        for name, defaults in series_data.get("palette_obj_defaults", {}).items():
            traces = self.palette_traces.get(name, [])
            for trace, d in zip(traces, defaults):
                trace.obj_defaults = copyObjDefaults(d)
        self.palette_index = series_data["palette_index"]
        # a header-only palette CSV import saved a palette with no buttons,
        # and a file holding one crashed when that palette was shown
        self.dropEmptyPalettes()
        # a palette CSV import could save an index past the end of the new
        # palette, and such a file could not be opened (fork #530)
        self.clampPaletteIndex()

        self.ztraces = series_data["ztraces"]
        for name in self.ztraces:
            self.ztraces[name] = Ztrace.fromDict(name, self.ztraces[name])

        self.alignment = series_data["alignment"]
        
        self.object_groups = ObjGroupDict(self, "objects", series_data["object_groups"])
        self.groups_visibility = self.initGroupViz()
        # group -> the visibility it had when an undo or redo last emptied
        # it; not saved (see dropEmptiedGroups in state_manager)
        self.emptied_group_viz = {}

        self.ztrace_groups = ObjGroupDict(self, "ztraces", series_data["ztrace_groups"])

        self.obj_attrs = series_data["obj_attrs"]
        self.ztrace_attrs = series_data["ztrace_attrs"]

        self.bc_profile = series_data["current_brightness_contrast_profile"]

        # default settings
        self.modified_ztraces = set()
        self.modified_objects = set()
        self.leave_open = False
        # set by close(); a section pass stops on it (SeriesClosedError)
        self.closed = False

        # possible zarr overlay
        self.zarr_overlay_fp = None
        self.zarr_overlay_group = None

        self.options = series_data["options"]

        # possible existing log set
        if "log_set" in series_data:
            self.log_set = LogSet.fromList(series_data["log_set"])
        else:
            self.log_set = LogSet()

        # keep track of relevant overall series data
        self.data = SeriesData(self)
        if get_series_data:
            if self.isWelcomeSeries():
                # The welcome series PyReconstruct opens at launch is one
                # bundled section with no traces, read in well under a
                # millisecond. Its bar only flashed "Loading series data..."
                # before the user had chosen any series, so it gets none.
                self.data.refresh(show_progress=False)
            else:
                with _collectorPaused():
                    self.data.refresh(message=_openingText(self.name), from_rows=True)
            self._repointBCProfile()

        # objects for non-GUI users
        self.objects = Objects(self)

        # editors list
        self.editors = set(series_data["editors"])
        if not self.isWelcomeSeries() and not self.editors:
            self.editors = self.getEditorsFromHistory()

        # series code
        self.code = series_data["code"]

        # user-defined columns
        self.user_columns = series_data["user_columns"]
        # button values changed by the last custom column edit (for undo)
        self.palette_column_changes = []

        # tag sets: the vocabularies behind the tags dropdown
        self.tag_sets = TagSets(series_data["tag_sets"])

        # host tree
        self.host_tree = HostTree(series_data["host_tree"], self)

        ## Group visibility
        self.groups_visibility = self.initGroupViz()
        self.emptied_group_viz = {}

    def __enter__(self):
        
        return self

    def __exit__(self, exc_type, exc_value, tb):

        self.close()

        return False  # propagate any exception from the with-block
    
    ## OPENING, LOADING, AND MOVING THE JSER FILE
    @staticmethod
    def _readJserForOpen(fp : str, notifier, hashed : bool = False):
        """Read, migrate and validate a .jser for openJser.

        Everything openJser does before the hidden directory exists, so the
        caller can hold one progress dialog over it. Returns (source,
        contour-name collisions), or (None, None) when the user declined the
        contour-name merge. The source hands openJser the series, the log and
        the sections one at a time (see `_StreamedJser`); the caller closes it.
        With `hashed`, the source's `sha256` is the digest of the bytes it
        decodes (the local store keeps it, store_open.py).
        """
        try:
            source = _StreamedJser.open(fp, hashlib.sha256()) if hashed else _StreamedJser.open(fp)
        except NotStreamable:
            # Not the shape the scan reads: a legacy layout, an unknown key, or
            # a file that is not JSON. Read it whole, as every open used to.
            if hashed:
                hasher = hashlib.sha256()
                source = _WholeJser(Series._readWholeJser(fp, hasher))
                source.sha256 = hasher.hexdigest()
            else:
                source = _WholeJser(Series._readWholeJser(fp))

        # Distinct objects about to become one object. Asked BEFORE the hidden
        # directory exists, so declining leaves the file exactly as it was.
        try:
            collisions = contourNameCollisions(source.collisionInput())
            if collisions:
                asker = notifier if notifier is not None else _default_notifier()
                if asker.confirm(contourMergeWarning(collisions)) is False:
                    source.close()
                    return None, None
        except BaseException:
            source.close()
            raise

        return source, collisions

    @staticmethod
    def _readWholeJser(fp : str, hasher=None) -> dict:
        """Parse a whole .jser into one document, updating old layouts.

        The open's fallback for any file `scan_jser` does not read; every shape
        the reader has ever accepted opens through here.
        """
        # load json
        try:
            with open(fp, "rb") as f:
                raw = f.read()
            if hasher is not None:
                hasher.update(raw)  # the bytes decoded below, nothing else
            jser_data = fast_loads(raw)
            del raw
        except ValueError as e:
            raise SeriesOpenError(
                f"{os.path.basename(fp)} is not a valid series file "
                f"(the file is corrupt or is not JSON)."
            ) from e

        if not isinstance(jser_data, dict):
            raise SeriesOpenError(
                f"{os.path.basename(fp)} is not a valid series file "
                f"(unexpected file structure)."
            )

        # UPDATE FROM OLD JSER FORMATS
        updated_jser_data = {}
        sections_dict = {}
        if "sections" not in jser_data and "series" not in jser_data:
            # gather the sections and section numbers
            for key in jser_data:
                # key could just be the extension OR the name + extension
                if "." in key:
                    ext = key[key.rfind(".")+1:]
                else:
                    ext = key
                # check if section or series data
                if ext.isnumeric():
                    snum = int(ext)
                    sections_dict[snum] = jser_data[key]
                else:
                    updated_jser_data["series"] = jser_data[key]
            if not sections_dict or "series" not in updated_jser_data:
                raise SeriesOpenError(
                    f"{os.path.basename(fp)} is not a valid series file "
                    f"(no series or section data found)."
                )
            # organize the sections in a list
            sections_list = [None] * (max(sections_dict.keys())+1)
            for snum, sdata in sections_dict.items():
                sections_list[snum] = sdata
            updated_jser_data["sections"] = sections_list
            # replace data
            jser_data = updated_jser_data

        # validate the overall structure before extracting anything
        if (
            not isinstance(jser_data.get("series"), dict) or
            not isinstance(jser_data.get("sections"), list) or
            not any(s is not None for s in jser_data["sections"])
        ):
            raise SeriesOpenError(
                f"{os.path.basename(fp)} is not a valid series file "
                f"(missing series or section data)."
            )

        # UPDATE TO INCLUDE A LOG
        if "log" not in jser_data:
            jser_data["log"] = _EMPTY_LOG

        return jser_data

    @staticmethod
    def openJser(fp : str, progress=None, notifier=None):
        """Process the file containing all section and series information.

            Params:
                fp (str): the filepath to the jser
                progress: an optional ProgressReporter factory (callable
                    (text, cancel) -> ProgressReporter); defaults to the
                    Qt-backed reporter. Headless callers may pass
                    NullProgressReporter.
                notifier: an optional Notifier used to ask before folding
                    distinct objects together (see contourNameCollisions);
                    defaults to the Qt-backed notifier, which asks nothing when
                    no GUI is up and the load proceeds as before.
            Returns:
                (Series): the series object created from the jser, or None if
                    the user declined the object merge
        """
        use_store = store_open.enabled()
        if not use_store:
            # one look for this series' local store: work in it is named
            local_stores.noteWorkAtOpen(fp, notifier)

        # check for existing hidden folder
        sdir = os.path.dirname(fp)
        sname = os.path.basename(fp)
        sname = sname[:sname.rfind(".")]
        hidden_dir = os.path.join(sdir, f".{sname}")
        ser_filepath = os.path.join(hidden_dir, f"{sname}.ser")
        # first, whatever a lookup of the folder says: a folder that is not
        # there holds no record, and one that cannot be checked is refused
        Series.settleOrRefuse(hidden_dir, fp)
        if (
            os.path.isdir(hidden_dir) and os.path.isfile(ser_filepath)
            # a stub left in it is filled first; one that cannot be sets it aside
            and lazy_sections.presentFolder(hidden_dir, fp, notifier)
        ):
            # gather sections
            sections = {}
            for f in os.listdir(hidden_dir):
                if "." not in f:
                    continue
                ext = f[f.rfind(".")+1:]
                if ext.isnumeric():
                    snum = int(ext)
                    sections[snum] = f
            series = Series(ser_filepath, sections)
            series.jser_fp = fp
            series.leave_open = True
            # with the store switch on, the series takes its local store
            if store_open.enabled():
                store_recovery.resumed(series, notifier)
            return series

        # with the store switch on, through the local store (store_open.py)
        if use_store:
            return store_open.openJser(fp, progress, notifier)
        return Series._unpackJser(fp, progress, notifier)[0]

    @staticmethod
    def settleOrRefuse(hidden_dir : str, fp : str):
        """Settle a working folder before a series is built from it, or refuse.

        Nothing happens when it holds no reorder record. Otherwise
        settleWorkingFolder runs, and a folder it cannot settle, or one a
        window may have open, is not opened.

            Raises:
                SeriesUnsettledError: the folder is still unsettled
        """
        unsettled = settleWorkingFolder(hidden_dir)
        if unsettled is None:
            return
        if unsettled.in_use:
            raise SeriesUnsettledError(
                f"{unsettled.problem} Nothing in its working folder was "
                f"changed:\n{hidden_dir}",
                unsettled,
            )
        raise SeriesUnsettledError(
            f"The last time this series was open, {unsettled.label} stopped. "
            "PyReconstruct still cannot confirm that every section file in "
            "the working folder is under its own number, so the unsaved "
            f"version cannot be opened.\n\n{unsettled.explain()}\n\n"
            f"The file saved last is unchanged:\n{fp}\n\n"
            f"The working folder is:\n{hidden_dir}",
            unsettled,
        )

    @staticmethod
    @_collectorPaused()
    def _unpackJser(fp : str, progress=None, notifier=None, store=None, hashed=False, baseline=False):
        """openJser with no working folder to resume: write one, and build the series.

            Params:
                fp, progress, notifier: as openJser
                store (StoreForOpen): read the sections, the series, the log
                    and the object list's numbers from this store instead of
                    from the .jser (store_open.py); None reads the .jser
                hashed (bool): hash the bytes read from the .jser
                baseline (bool): the switch is on: the working folder records
                    the bytes it was opened from (working_baseline.py)
            Returns:
                (Series, dict, str): the series, or None if the user declined
                    the object merge or cancelled; the contour-name collisions
                    the open merged; and with `hashed`, the sha256 of the bytes
                    the open decoded, else None
        """
        sdir = os.path.dirname(fp)
        sname = os.path.basename(fp)
        sname = sname[:sname.rfind(".")]
        hidden_dir = os.path.join(sdir, f".{sname}")

        # The progress dialog exists BEFORE the file is read. Reading and
        # parsing a large series off a lab file server took seconds with
        # nothing on screen (the 249 MB, 99,207-trace report of September
        # 2026); the bar itself only appears after Qt's minimum duration, so a
        # small local file still opens without a flash.
        factory = progress if progress is not None else _default_progress_reporter_factory()
        reporter = factory(text=_openingText(sname))
        try:
            if store is not None:
                source, collisions = store.source(), {}
            else:
                source, collisions = (
                    Series._readJserForOpen(fp, notifier, True) if hashed or baseline
                    else Series._readJserForOpen(fp, notifier)
                )
        except BaseException:
            reporter.finish()
            raise
        if source is None:
            reporter.finish()
            return None, None, None

        progress = 0
        final_value = source.sectionCount()
        if store is None:
            final_value *= 2  # for loading section data
        final_value += 2  # unpacking series and log

        # Unpack into a new folder of our own beside the file, and touch the
        # hidden directory only once every section has been read and written.
        # A section is decoded only here, so a corrupt one, or a file changed
        # on disk since the scan, is found partway through; by then the hidden
        # directory would already be emptied (createHiddenDir), and whatever
        # it held was lost to an open that then failed. Reading the file whole
        # never had that gap, because it failed before creating anything.
        # The name leaves out the series name: a name as long as the system
        # allows leaves no room to add to it.
        try:
            work_dir = tempfile.mkdtemp(prefix=".opening-", suffix=".tmp", dir=sdir)
        except BaseException:
            source.close()
            reporter.finish()
            raise
        placed = False  # True once hidden_dir is the folder this open made
        aside = None  # the folder that was at hidden_dir, kept until the open is done
        opened = False  # True once the series is built
        failure = None  # the exception that stopped the open, if one did
        # a large series' sections go to worker processes as they are
        # written, so the build's reads overlap the unpack (section_rows.py)
        feeder = None

        # The .ser file is written LAST as the completion sentinel: both
        # recovery scans (the fast path above and the GUI's unsaved-work
        # prompt) require it, so a cancelled or crashed open can never leave
        # a partial hidden dir that is later mistaken for unsaved work.
        # On any cancel or exception, remove what this open made entirely.
        try:
            # extract JSON section data, one section at a time: the source
            # never holds more than the section in hand (see _StreamedJser)
            #
            # The open also records where each section sits in the file, when
            # the file holds exactly the working file's bytes, so the first
            # save can copy those sections instead of encoding them (see
            # OpenedJserIndex in jser_splice.py).
            sections = {}
            renames = {}
            opened_index = OpenedJserIndex(fp)
            # from the store, a section it holds as its file gets a stub,
            # filled on first need (lazy_sections.py)
            stubs = lazy_sections.stubs(store) if store is not None else {}
            for snum, stub in stubs.items():
                sections[snum] = filename = sname + "." + str(snum)
                lazy_sections.writeStub(os.path.join(work_dir, filename), stub)
                progress += 1
            if stubs:
                lazy_sections.writeMarker(work_dir, next(iter(stubs.values()))["store"])
                source.skip = set(stubs)
            if store is None:
                # the workers start before updateJSON runs, so they take the
                # alignment it gives a series without one; it adds no
                # object alignment
                alignment = source.series.get("alignment", Series.getEmptyDict()["alignment"])
                feeder = UnpackFeeder(
                    source.sectionCount(),
                    ParallelLoader.seriesAlignments(alignment, source.series.get("obj_attrs", {})),
                    reporter.canceled_while_waiting,
                )
            def unpack(snum, section_data, found, feed=True):
                """Migrate and write one section. True when the open is canceled.

                feed=False writes it without handing it to the workers, for a
                section whose mag is filled in once every section is read.
                """
                nonlocal progress
                filename = sname + "." + str(snum)
                section_fp = os.path.join(work_dir, filename)

                # update any missing attributes; collect the contour renames so
                # the series data can follow them below
                #
                # `stored_ids` is the trace ids the file's own keyed rows carry,
                # and re-attaching them is not an optimization -- it is the
                # difference between a persisted id existing and not. The rows
                # the object model reads come from THIS hidden copy, never from
                # the `.jser` directly, and `updateJSON` converts a keyed row to
                # the positional shape. Without the line below the id is decoded
                # here and then written out of existence one statement later, so
                # `Section.__init__` has nothing to adopt no matter what it
                # does. Measured on a hand-keyed fixture before it was added:
                # every row reached the store carrying a derived id and not the
                # one the file named.
                #
                # Empty, and therefore a no-op, for every positional file --
                # which is every file any shipped build has ever written.
                stored_ids = {}
                if store is None:  # a store holds its sections migrated already
                    renames.update(Section.updateJSON(
                        section_data, snum, stored_ids=stored_ids
                    ))
                if stored_ids:
                    Section.reattachTraceIDs(section_data, stored_ids)

                # Every section locks on open, and the stored value is ignored
                # on purpose -- this is the intended behavior, not an oversight,
                # so please do not "fix" it. Opening a file protects its
                # alignments; honoring a stored False would remove that
                # protection for the one case it exists to cover. The asymmetry
                # with the hidden-dir fast path above is deliberate in the same
                # way: that path resumes a live working directory rather than
                # opening a file, so re-locking there would silently discard a
                # lock the user cleared mid-session. Pinned by
                # tests/test_bc_profiles_and_section_lock.py, finding 2, which
                # covers both halves.
                section_data["align_locked"] = True

                # gather the section numbers and section filenames
                sections[snum] = filename

                data = opened_index.working(section_data, found)
                with open(section_fp, "wb") as out:
                    out.write(data)
                if feeder is not None and feed:
                    feeder.wrote(snum, data)
                # drop it now, not when the loop rebinds the name: that is
                # after the next section is decoded, so two would be alive
                section_data = found = data = None

                progress += 1
                reporter.set_progress(progress/final_value * 100)
                return reporter.was_canceled()

            # A section saved with no calibration takes the one the others
            # use (seriesMag); one that has a mag keeps it. It is written as
            # it is read, like the rest, and its mag is set once all are read.
            mags = []
            no_mag = []
            for snum, section_data, found in source.sections():
                filled = store is None and not hasMag(section_data)
                if filled:
                    no_mag.append(snum)
                    found = None
                elif store is None:
                    mags.append(section_data["mag"])
                canceled = unpack(snum, section_data, found, feed=not filled)
                section_data = found = None
                if canceled:
                    return None, None, None
            missing_mag = seriesMag(mags)
            for snum in no_mag:
                # no progress step here, so let a Cancel click land
                if reporter.canceled_while_waiting():
                    return None, None, None
                section_fp = os.path.join(work_dir, sections[snum])
                with open(section_fp, "rb") as src:
                    section_data = fast_loads(src.read())
                section_data["mag"] = missing_mag
                data = opened_index.working(section_data, None)
                with open(section_fp, "wb") as out:
                    out.write(data)
                if feeder is not None:
                    feeder.wrote(snum, data)
                section_data = data = None
            if no_mag and reporter.canceled_while_waiting():
                return None, None, None
            # every section is out: let go of the file before the long build
            if store is not None:
                splice_index = store.spliceIndex()
            else:
                splice_index = opened_index.finish(source.unchangedStat())
            source.close()

            # Extract the existing log. Copied through byte for byte: the
            # contour renames collected above are NOT applied to its object-name
            # field, deliberately -- see `applyContourRenames` for why.
            log_str = source.log
            existing_log_fp = os.path.join(work_dir, "existing_log.csv")
            with open(existing_log_fp, "w", encoding="utf-8", errors=LOG_WRITE_ERRORS) as f:
                f.write(log_str)
            if reporter.was_canceled():
                return None, None, None
            progress += 1
            reporter.set_progress(progress/final_value * 100)

            # extract JSON series data (LAST: the .ser is the completion sentinel)
            series_data = source.series
            # add empty log_set for opening/saving purposes
            series_data["log_set"] = []
            Series.updateJSON(series_data)
            # Carry the contour renames above into everything the series keys by
            # object name except the log, above. Runs after updateJSON, which is
            # what folds the legacy curation / last_user / 3D_modes maps into
            # obj_attrs.
            applyContourRenames(series_data, renames, collisions)
            series_name = sname + ".ser"
            with open(os.path.join(work_dir, series_name), "wb") as out:
                out.write(fast_dumps(series_data))
            if reporter.was_canceled():
                return None, None, None

            # Everything is read and written: now the hidden directory. A .ser
            # in it that is not this file's (the fast path above takes this
            # file's) means the folder is the working folder of a different
            # series, so it is left alone and the file goes into a folder of
            # its own. Any other folder there is replaced, as it always was,
            # but not emptied in place: it is renamed aside whole, and only
            # deleted once the series is built. A failed move or build, or a
            # cancel, renames it back (see the finally below), so at every
            # point either its files or a complete new copy exist. If that
            # rename fails, the set-aside folder is kept and the error names
            # it. The .ser moves last, as it was written last.
            if os.path.isdir(hidden_dir) and any(
                f.endswith(".ser") for f in os.listdir(hidden_dir)
            ):
                hidden_dir = createNewSeriesDir(sdir, sname)
            else:
                if os.path.isdir(hidden_dir):
                    aside = _setAside(hidden_dir)
                hidden_dir = createHiddenDir(sdir, sname)
            placed = True
            if stubs:
                # before any stub is in place, so cleanup keeps the store
                lazy_sections.recordFolder(store, hidden_dir)
            for name in sorted(os.listdir(work_dir), key=lambda n: n == series_name):
                os.replace(
                    os.path.join(work_dir, name), os.path.join(hidden_dir, name)
                )
            os.rmdir(work_dir)
            series_fp = os.path.join(hidden_dir, series_name)
            progress += 1
            reporter.set_progress(progress/final_value * 100)

            # create the series
            series = Series(series_fp, sections, get_series_data=False)
            series.jser_fp = fp
            series._jser_splice_index = splice_index
            if stubs:
                lazy_sections.attach(series, stubs)

            # gather the series data
            if store is not None:
                store.fillSeriesData(series)
            else:
                try:
                    with openLoader(series, reporter.canceled_while_waiting, feeder) as load:
                        for snum, section in series.enumerateSections(show_progress=False, load=load):
                            series.data.addOpenedSection(section)
                            if reporter.was_canceled():
                                return None, None, None
                            progress += 1
                            reporter.set_progress(progress/final_value * 100)
                except OpenCanceled:
                    return None, None, None
            # the series data is complete here, as after the refresh in
            # __init__: a displayed profile no section has is repointed now
            series._repointBCProfile()
            if baseline:
                working_baseline.follow(series)
                working_baseline.record(
                    series, source.sha256 if store is None else working_baseline.heldSha(store)
                )
            opened = True

        except BaseException as e:
            failure = e
            raise

        finally:
            # every worker has exited before anything is removed
            if feeder is not None:
                feeder.close()
            # gone already on success; on a cancel or failure, what was unpacked
            shutil.rmtree(work_dir, ignore_errors=True)
            kept = None  # a set-aside folder that could not be put back
            if not opened:
                # a cancel or a failure: remove what this open made, and put
                # back what it set aside
                if placed:
                    try:
                        removeSeriesFiles(hidden_dir)
                    except OSError:
                        # its .ser stays, so it stays whole: a full copy of
                        # the file, never a .ser offered with sections gone
                        pass
                    else:
                        shutil.rmtree(hidden_dir, ignore_errors=True)
                if aside is not None and not _putBack(aside, os.path.join(sdir, f".{sname}")):
                    kept = aside
            elif aside is not None:
                _deleteSetAside(aside)
            source.close()
            # The dialog closes only at 100%, which a failure never reaches:
            # the raise above used to leave the window-modal "Opening
            # <name>..." dialog standing behind the error that follows it
            # (found 2026-08-28) -- the same shape saveJser's finally already
            # fixes. Cancel returns pass through here too; finishing a
            # reporter twice is harmless.
            reporter.finish()
            if kept is not None:
                # replaces the cancel, or the error on its way out (kept as
                # its context): the user has to learn where the files are
                raise _notPutBack(fp, os.path.join(sdir, f".{sname}"), kept, failure)

        _sweepStaleSaveTemps(sdir, hidden_dir)
        return series, collisions, (source.sha256 if store is None and hashed else None)

    def saveJser(self, save_fp : str = None, close : bool = False, *, recover_conflict=False):
        """Save the jser file, refusing a second save while one is running.

        A save updates its progress dialog section by section, and showing that
        progress lets Qt deliver queued events, so a second save (a shortcut, a
        menu action, an autosave) can start inside the first. Two saves of one
        series at once have nothing to gain and every way to collide, so the
        second is refused with a notice, writes nothing, and raises. The
        notice promises nothing about the first save: if the refusal's
        exception reaches it, it stops like any failed save and keeps the old
        file. The GUI checks `jserSaveRunning` before it gets here, so in the
        app the refusal is the notice alone.
        Nothing in the app queues saves, so refusing is the whole fix.
        A save while a series undo or redo, or a change to the profiles or
        alignments, is rewriting the sections is refused the same way (see
        `seriesStep`): it would write the sections out of step with each
        other or with the series attributes.
        See `_saveJser` for what a save does.

            Params:
                save_fp (str): the optional override filepath to save the jser file
                close (bool): True if series should be closed after saving
                recover_conflict (bool): the window will close after this Save.
                    As with close=True, save a conflicting local copy separately.
            Returns:
                The separate file's path on a conflict at close, otherwise None.
            Raises:
                SeriesSaveError: if another save of this series is running, if
                    a series step is running (see seriesStep), or if the series
                    cannot be written without losing a section. The existing
                    .jser is not replaced in any of these cases.
        """
        target = self.jser_fp if not save_fp else save_fp
        self.refuseUnsettledWrite(target)
        if self.jserSaveRunning():
            raise self.refuseNestedSave(target)
        if self.seriesStepRunning():
            raise self.refuseSaveDuringStep(target)
        self._jser_save_running = True
        try:
            recovered = self._saveJser(save_fp, close, recover_conflict=recover_conflict)
            if not save_fp or save_fp == self.jser_fp:
                self.unsaved_series_data = False
            return recovered
        finally:
            self._jser_save_running = False

    def jserSaveRunning(self) -> bool:
        """True while `saveJser` is writing this series."""
        return getattr(self, "_jser_save_running", False)

    def refuseNestedSave(self, target : str) -> SeriesSaveError:
        """Tell the user a save was skipped because one is running.

        Shows the message and returns the error for the caller to raise. The
        GUI's save, close and backup paths call it themselves, before anything
        is written or closed, and return without raising: raised from a menu
        action, the error reaches the exception hook, which opens the
        error-report window anyway. Save As also calls it before moving the
        series, since a move followed by a refused save would leave the series
        pointing at a path with no file.

        The message is a plain notice, not the "Save failed" report window. A
        skipped save is expected and nothing failed, so there is nothing to
        report.

            Params:
                target (str): the path the skipped save would have written
            Returns:
                (SeriesSaveError) the error, not raised
        """
        return self._refuseSkippedSave("already being saved", target)

    def refuseSaveDuringStep(self, target : str) -> SeriesSaveError:
        """Tell the user a save was skipped because a series step is running.

        As refuseNestedSave: the notice, and the error for the caller to
        raise. The GUI's save, close, open and backup paths call it before
        anything is written, asked or closed, and return without raising, so
        the step goes on and finishes on the series it began on (see
        seriesStep).

            Params:
                target (str): the path the skipped save would have written
            Returns:
                (SeriesSaveError) the error, not raised
        """
        return self._refuseSkippedSave(self._series_step or UNDO_STEP, target)

    def _refuseSkippedSave(self, why : str, target : str) -> SeriesSaveError:
        """Show the notice for a skipped save and return its error, not raised.

            Params:
                why (str): what the series is busy with, in the user's terms
                target (str): the path the skipped save would have written
        """
        err = SeriesSaveError(f"this series is {why}, so this save was skipped.")
        message = f"Save skipped: this series is {why}."
        if target:
            message += f"\n\nThis save wrote nothing to:\n{target}"
        try:
            shown = self._notifier().notify(message)
        except Exception:
            shown = False  # the notice must never stop the refusal
        if not shown:
            print(message)
        return err

    def _saveJser(self, save_fp : str = None, close : bool = False, *, recover_conflict=False):
        """Save the jser file. Only `saveJser` calls this.

        The section set written is `self.sections`, the series' index, and not
        the hidden directory's listing. The two can disagree, and when they do
        the index is right: a numbered file with no entry in `self.sections` is
        not part of the series, and the writer used to put it back.

        Deleting a section made exactly that disagreement, through ordinary GUI
        use and with no error anywhere. `deleteSections` removes the file and the
        index entry, but the field is still holding the deleted `Section` object
        (`changeSection` parks it in `field.b_section` via `swapABsections`), and
        `MainWindow.saveAllData` writes `b_section`'s file back into the hidden
        dir on every save, `recreateTables` included, inside the delete action
        itself. `Section.save` now declines to rewrite a section the series no
        longer has, so the stale file is not usually created in the first place;
        this loop is the part that has to hold whatever the hidden dir contains.
        Reading from the listing had three outcomes, all of them bad:

          * an interior section came back on the next open, with the z-trace
            points that crossed it gone (`deleteSections` repointed the z-traces)
            and a "Delete section" line in the log that did not stick
          * the highest-numbered section raised `IndexError` out of
            `jser_data["sections"][int(ext)] = ...`, because the stale file's
            extension was past the end of a list sized from `self.sections`.
            Only `OSError` was caught, so the save crashed, the progress dialog
            was left on screen, and, since the stale file stayed where it was,
            **every later save failed the same way**
          * a section file missing from the hidden dir was written as `null`,
            the save reported success, and the atomic write replaced the last
            good .jser with one short a section

        Both disagreements now refuse, before the existing .jser is replaced,
        rather than write a .jser that is missing a section. A missing file is
        caught before anything is written. An unreadable one is found while the
        sections stream into the temp file, and that temp file is removed. A missing or unreadable section
        file means the data is already gone from the working copy that was being
        edited, so no save can preserve it, and refusing costs nothing that
        proceeding would have saved: every section file that does exist stays in
        the hidden dir and is recovered on the next open, and the previous .jser
        still holds the missing section, which is a real recovery route that a
        successful save would have destroyed. Proceeding loses a section for
        good; refusing loses an afternoon at worst, and only if the user gives up
        on the recovery route.

            Params:
                save_fp (str): the optional override filepath to save the jser file
                close (bool): True if series should be closed after saving
            Raises:
                SeriesSaveError: if the series cannot be written without losing a
                    section. Any temp file is removed and the existing .jser is
                    not replaced, so it is still the last good copy.
        """
        self.save()

        jser_fp = self.jser_fp if not save_fp else save_fp
        snums = self._refuseUnsaveable(jser_fp)

        reporter = self._progressReporterFactory()(
            text="Saving series...",
            cancel=False
        )
        # finish() in a finally: an exception used to leave the progress dialog
        # on screen with no way to dismiss it.
        try:
            final_value = len(snums) + 2  # the sections, the .ser, the log

            # Sized from the index, and every index below comes from the same
            # dict, so a section number can no longer be out of range. A slot
            # with no section is written as null.
            slots = [None] * (snums[-1] + 1)
            for snum in snums:
                slots[snum] = snum

            # each section's key, and the series and log written, for the
            # series' local store (store_save.py)
            keys = {}
            written = {}

            # The document is written as it is read, one section at a time
            # (fork #437). Only the section being written is in memory, never
            # every section plus the joined bytes. write_jser may call both of
            # these more than once; see its comment in jser_format.py.
            def sections():
                progress = 0
                for snum in slots:
                    if snum is None:
                        yield None
                        continue
                    progress += 1
                    try:
                        # a stub: its key, and its bytes only if encoded
                        stubbed = lazy_sections.workingSection(self, snum)
                    except OSError as e:
                        refuseUnreadable(snum, e)
                    if stubbed is not None:
                        reporter.set_progress(progress/final_value * 100)
                        keys[snum] = stubbed[0]
                        yield KeyedSection(
                            stubbed[0],
                            lambda load=stubbed[1], snum=snum: loadStub(load, snum)
                        )
                        continue
                    fp = os.path.join(self.hidden_dir, self.sections[snum])
                    try:
                        with open(fp, "rb") as f:
                            raw = f.read()
                    except OSError as e:
                        refuseUnreadable(snum, e)

                    reporter.set_progress(progress/final_value * 100)
                    keys[snum] = key = section_digest(raw)
                    # parsed only if this section is encoded, not copied
                    yield KeyedSection(
                        key,
                        lambda raw=raw, snum=snum: parseSection(raw, snum)
                    )
                    del raw

            def parseSection(raw, snum):
                try:
                    return fast_loads(raw)
                except ValueError as e:
                    refuseUnreadable(snum, e)

            def loadStub(load, snum):
                try:
                    return load()
                except (OSError, ValueError) as e:
                    refuseUnreadable(snum, e)

            def refuseUnreadable(snum, e):
                # Same reasoning as a missing file: refuse rather than write
                # the section out as null. The temp file is removed and the
                # existing .jser is not touched.
                self._refuseSave(
                    jser_fp,
                    f"the working file for section {snum} could not be read "
                    f"({e}). Saving now would write a series without it."
                )

            def tail():
                written["tail"] = self._jserTail(
                    lambda step: reporter.set_progress((len(snums) + step)/final_value * 100)
                )
                return written["tail"]

            # Minified, with canonical ordering applied. Ordering is what makes
            # two saves of the same content byte-identical and it costs nothing.
            # The structural pretty printer is opt-in via PYRECON_JSER_PRETTY=1
            # for when a human is going to read the diff. Either way the bytes
            # are exactly what dumps_jser returns for the same document.
            #
            # A section whose working file is unchanged since the last save is
            # copied from the file that save wrote (see jser_splice.py). The
            # index is checked against the file on disk first, and every
            # copied range against its digest; any doubt makes a full write.
            index : Optional[SpliceIndex] = getattr(self, "_jser_splice_index", None)
            if index is not None and not index.matchesDisk():
                index = None
            splice = JserSplice(index)
            # the series' own file, with a local store: hashed as it is written
            own = jser_fp == self.jser_fp
            # the working folder's record of its .jser (working_baseline.py)
            baseline = own and working_baseline.kept(self)
            hasher = store_save.JserHasher() if own and (store_save.heldStore(self) or baseline) else None
            # the sha256 of the file this write puts in place, and whether
            # this write added its note (an earlier one is not its to take back)
            new_digest = None
            noted = False
            try:
                # atomic: the previous .jser stays intact until the new one is complete
                def write(f):
                    nonlocal new_digest, noted
                    write_jser(hasher.wrap(f) if hasher else f, sections, tail, splice=splice)
                    if baseline:
                        new_digest = hasher.digest() or working_baseline.digestOf(f)
                        noted = working_baseline.noteWriting(self, new_digest)

                try:
                    if not own or not store_save.guardsJser(self):
                        _atomicWrite(jser_fp, write)
                    else:
                        guarded = store_save.GuardedWrite(self, write, close or recover_conflict)
                        _atomicWrite(jser_fp, guarded)
                        if guarded.recovered:
                            # the file at jser_fp is another writer's: the
                            # record still names the folder's last one
                            if baseline:
                                working_baseline.dropWriting(self, new_digest, noted)
                            if close:
                                self.close()
                            return guarded.recovered
                except BaseException:
                    if baseline:
                        working_baseline.dropWriting(self, new_digest, noted)
                    raise
            except OSError as e:
                self._saveFailed(jser_fp, e)
                raise
            if baseline:
                working_baseline.record(self, new_digest)
            # A save to another path (a backup) leaves the index on the
            # series' own file, which that save did not touch.
            if own:
                self._jser_splice_index = splice.indexFor(jser_fp)
            if hasher is not None:
                # the store takes what was written (store_save.py)
                store_save.saved(
                    self, keys, written["tail"], hasher.digest(), self._jser_splice_index
                )

            if close:
                self.close()
        finally:
            reporter.finish()

    def saveToStore(self) -> bool:
        """Save into the series' local store alone, when that is how it saves.

        With the store switch on and Save writing the store only
        (store_save.py), this is Save: the working folder's sections, series
        and log go into the store, and the .jser is written from it when the
        series closes. Refused as `saveJser` refuses.

            Returns:
                (bool): True when the store holds this Save. False when this
                    series saves its .jser, or the store could not take this
                    Save; nothing was lost, and the caller saves the .jser
            Raises:
                SeriesSaveError: as saveJser
        """
        self.refuseUnsettledWrite(self.jser_fp)
        if not store_save.savesToStoreOnly(self):
            return False
        if self.jserSaveRunning():
            raise self.refuseNestedSave(self.jser_fp)
        if self.seriesStepRunning():
            raise self.refuseSaveDuringStep(self.jser_fp)
        self._jser_save_running = True
        try:
            self.save()
            snums = self._refuseUnsaveable(self.jser_fp)
            reporter = self._progressReporterFactory()(text="Saving series...", cancel=False)
            try:
                final_value = len(snums) + 2
                keys = {}
                for i, snum in enumerate(snums):
                    fp = os.path.join(self.hidden_dir, self.sections[snum])
                    try:
                        stubbed = lazy_sections.workingSection(self, snum)
                        if stubbed is not None:
                            keys[snum] = stubbed[0]  # a stub: its key, unread
                        else:
                            with open(fp, "rb") as f:
                                keys[snum] = section_digest(f.read())
                    except OSError as e:
                        self._refuseSave(
                            self.jser_fp,
                            f"the working file for section {snum} could not be read "
                            f"({e}). Saving now would write a series without it."
                        )
                    reporter.set_progress((i + 1)/final_value * 100)
                tail = self._jserTail(
                    lambda step: reporter.set_progress((len(snums) + step)/final_value * 100)
                )
                stored = store_save.saveToStore(self, keys, tail)
                if stored:
                    self.unsaved_series_data = False
                return stored
            finally:
                reporter.finish()
        finally:
            self._jser_save_running = False

    def _refuseUnsaveable(self, jser_fp : str) -> list:
        """The section numbers to save, or a refusal when a save would lose one.

        Pre-flight, before the reporter exists and before a single byte is
        written: cheap stats, and a refusal here leaves no dialog and no
        half-written document.

            Raises:
                SeriesSaveError: no sections, or a working file is missing
        """
        snums = sorted(self.sections)
        if not snums:
            self._refuseSave(
                jser_fp,
                "the series has no sections. A .jser with no sections cannot be "
                "reopened, so writing one would replace the existing file with "
                "an unopenable one."
            )

        missing = [
            snum for snum in snums
            if not os.path.isfile(os.path.join(self.hidden_dir, self.sections[snum]))
        ]
        if missing:
            self._refuseSave(
                jser_fp,
                f"the working file for section(s) {missing} is gone from\n"
                f"{self.hidden_dir}\n\n"
                "Saving now would write a series without them. The sections are "
                "still in the existing file, so copy it somewhere safe before "
                "doing anything else."
            )
        return snums

    def _jserTail(self, progress=None) -> dict:
        """The .jser's series and log, as a save writes them after the sections.

            Params:
                progress (callable): called with 1 once the series is read,
                    and 2 once the log is
        """
        if progress is None:
            progress = lambda step: None
        # the series file itself (self.filepath is the .ser in the hidden dir)
        with open(self.filepath, "rb") as f:
            filedata = fast_loads(f.read())
        # `log_set` is the hidden dir's working accumulator, not part of the
        # .jser: its rows are flattened into the "log" text a few lines down
        # and `openJser` overwrites the key with [] on the way back in, so a
        # copy in the series dict would be dead weight at best. Removed
        # unconditionally. It used to be `if filedata.get("log_set")`, a
        # truthiness test standing in for an existence test, which skipped
        # the removal for a present-but-empty log set and wrote `"log_set":
        # []` into the file. No content was ever lost -- the removal is not
        # what carries the rows out -- but the key's presence tracked
        # session activity rather than series content, so save, reopen, save
        # was not byte-idempotent for any series that logged an event.
        filedata.pop("log_set", None)
        # add the log_set string to the log
        log = ""
        log_set_str = str(self.log_set)
        if log_set_str:
            log += "\n" + log_set_str
        progress(1)

        # The series history: this session's entries appended to everything
        # the file already carried, written as one string under "log".
        #
        # The .jser audit filed this as "one unbounded escaped string ...
        # growing monotonically until exported". It does grow monotonically,
        # and that is DELIBERATELY LEFT AS IS, for two measured reasons.
        #
        # It is slow. On a real 276-section series, one simulated hour of
        # dense tracing (600 edits, the same workload as the undo-stack
        # measurement) adds 25.0-46.3 KB, the range spanning full LogSet
        # coalescing to none. Per hour that is ~1/85th of what the undo
        # stacks take in memory over the same hour, and the dataset's own
        # four months of real work by a real user amount to 60,379 B -- one
        # eighth of one percent of the 51 MB file.
        #
        # And it is already rotatable. LogSet.exportLogHistory offloads
        # entries older than N days to an external CSV and rewrites
        # existing_log.csv with the remainder; the GUI exposes it as
        # MainWindow.exportLog. So the audit's own "until exported" names a
        # feature, not a gap.
        #
        # Truncating it here instead would discard user history, which is
        # the one thing this string must not do: LogSet is the series-level
        # record and a superset of the per-trace history field. If the rate
        # ever needs revisiting, measure it -- do not cap it silently.
        # See measurements/log_string_growth.py in the notes repo.
        existing_log_fp = os.path.join(self.hidden_dir, "existing_log.csv")
        if os.path.isfile(existing_log_fp):
            with open(existing_log_fp, "r", encoding="utf-8", errors=LOG_READ_ERRORS) as f:
                existing_log = ""
                for line in f.readlines():
                    if line.strip():
                        existing_log += line
            log = existing_log + log
        progress(2)

        # Canonical series key order. The .ser in the hidden dir is
        # written from Series.getDict (already canonical), so this only
        # matters for a series object that reached this point by some
        # other route.
        canon_keys_inplace(filedata, SERIES_KEYS)

        return {"series": filedata, "log": log}

    def _refuseSave(self, jser_fp : str, reason : str):
        """Tell the user why the save is not happening, then raise.

        Mirrors the OSError path in saveJser: the same "existing file was left
        unchanged" wording, through the same injectable notifier, and then the
        exception, so the caller does not go on to mark the series saved.

            Params:
                jser_fp (str): the filepath that was not written
                reason (str): what stopped the save, in the user's terms
            Raises:
                SeriesSaveError: always
        """
        err = SeriesSaveError(reason)
        self._saveFailed(jser_fp, err)
        raise err

    def move(self, new_jser_fp : str, section : Section = None, b_section : Section = None):
        """Move/rename the series to its jser filepath.
        
            Params:
                new_jser_fp (str): the new location for the series
                section (Section): the section file being used (in GUI)
                b_section (Section): the secondary section file being used (in GUI)
            Raises:
                SeriesSaveError: a section could not be written out of the
                    local store, the old .jser could not be written from it,
                    or the working folder could not be moved or its files
                    renamed; the user was told, and the series is still open
                    at its old path with its store, unless undoing a move
                    failed too, when the notice says where the working folder is
            """
        self._finishMove(self._moveTo(new_jser_fp, section, b_section))

    def saveAs(self, new_jser_fp : str, section : Optional[Section] = None, b_section : Optional[Section] = None):
        """Move the series to new_jser_fp, as move does, and write its .jser there.

        A .jser that cannot be written there moves the series back: it is open
        from its old .jser, which holds the last Save, with its store and its
        working folder, which holds the changes since. A series never saved
        goes back to its working folder with no .jser. When the working folder
        cannot be moved back, the series uses it where it is, finding each file
        under the old or the new name, and the notice says where the folder is
        and where the last Save is.

            Params:
                new_jser_fp (str): the new location for the series
                section (Section): the section file being used (in GUI)
                b_section (Section): the secondary section file being used (in GUI)
            Raises:
                SeriesSaveError: as move, or the .jser could not be written;
                    the user was told
        """
        moved = self._moveTo(new_jser_fp, section, b_section)
        # one notice for a failed write, once the series is back where it was
        self._save_notice_held = True
        try:
            self.saveJser()
        except (OSError, SeriesSaveError) as e:
            self._save_notice_held = False
            self._undoMove(moved, e)
        finally:
            self._save_notice_held = False
        self._finishMove(moved)

    def _moveTo(self, new_jser_fp : str, section : Optional[Section] = None, b_section : Optional[Section] = None) -> "_Moved":
        """Move the working folder to new_jser_fp and point the series at it.

        The series lets go of its store, which is keyed by the old path, but
        the store is not closed, and a copied working folder's original is
        not removed: _finishMove does both, and _undoMove puts the series back.

            Returns:
                (_Moved): what the move changed
            Raises:
                SeriesSaveError: as move
        """
        self.refuseUnsettledWrite(new_jser_fp)
        # the local store is keyed by the old path: it writes the old file if
        # it holds a Save that file lacks, and the series lets go of it once
        # it has moved. Its stubs are filled first, since nothing backs them
        # after that. A stub that cannot be filled (SectionUnavailable) stops
        # the move before anything moves: the series stays open at its old
        # path, with its store and working folder
        try:
            self.presentAllSections()
        except OSError as e:
            self._refuseSave(self.jser_fp, f"{e}, so the series was not moved")
        if store_save.ahead(self):
            try:
                store_save.writeJser(self, recover=True)
            except OSError as e:
                # writeJser told the user; the old .jser is as it was
                raise SeriesSaveError(str(e)) from e

        if self._recovered_jser and (new_jser_fp == self.jser_fp or _isSameFile(new_jser_fp, self.jser_fp)):
            store_save.refuseConflict(self)

        ## Move/Rename hidden directory
        old_name = self.name
        new_name = os.path.basename(new_jser_fp)
        new_name = new_name[:new_name.rfind(".")]

        old_hidden_dir = os.path.dirname(self.filepath)

        new_hidden_dir = os.path.join(
            os.path.dirname(new_jser_fp),
            "." + new_name
        )

        try:
            copied = _moveWorkingFolder(old_hidden_dir, new_hidden_dir, old_name, new_name)
        except _FolderNotRestored as e:
            err = SeriesSaveError(str(e.__cause__))
            self._surfaceSaveError(new_jser_fp, err, (
                f"Save failed: {err}\n\n"
                f"The working folder could not be moved back ({e}). "
                f"It is at:\n{e.folder}"
            ))
            raise err from e
        except (OSError, subprocess.CalledProcessError) as e:
            err = SeriesSaveError(f"{e}, so the series was not moved")
            self._surfaceSaveError(new_jser_fp, err, (
                f"Save failed: {err}\n\n"
                f"It is still open from:\n{self.jser_fp}"
            ))
            raise err from e

        moved = _Moved(
            self, section, b_section, old_name, new_name,
            old_hidden_dir, new_hidden_dir, copied,
        )
        
        ## Rename series
        self.rename(new_name)

        ## Update filepaths in series and section files
        ## (prefix-only, the same rename the files on disk just got: a plain
        ## str.replace sent section 11 of a series named "1" to "2.22")
        self.jser_fp = new_jser_fp
        self._recovered_jser = None
        self.hidden_dir = new_hidden_dir

        def renamed(fp):
            return os.path.join(
                new_hidden_dir,
                renamedSeriesFile(os.path.basename(fp), old_name, new_name)
            )

        self.filepath = renamed(self.filepath)

        ## Update loaded sections in GUI
        if section:
            section.filepath = renamed(section.filepath)

        if b_section:
            b_section.filepath = renamed(b_section.filepath)

        store_save.attach(self, None)
        return moved

    def _finishMove(self, moved : "_Moved"):
        """Close the store the series let go of, and remove a copied folder's original."""
        if moved.store is not None:
            store_save.attach(self, moved.store)
            store_save.release(self)
        if moved.copied:
            # the series names the copy now; the original is only in the way
            try:
                removeSeriesFiles(moved.old_dir)
                shutil.rmtree(moved.old_dir)
            except OSError:
                pass

    def _undoMove(self, moved : "_Moved", err : Exception):
        """Put the series back where _moveTo found it, tell the user, and raise.

            Params:
                moved (_Moved): what the move changed
                err (Exception): what stopped the save after the move
            Raises:
                SeriesSaveError: always
        """
        new_jser_fp = self.jser_fp
        if isinstance(err, SeriesSaveError):
            save_err, cause = err, err.__cause__
        else:
            save_err, cause = SeriesSaveError(str(err)), err
        if moved.recovered or moved.jser_fp:
            last_save = f"The last Save is in:\n{moved.recovered or moved.jser_fp}"
        else:
            last_save = "It has not been saved yet."
        try:
            if moved.copied:
                # the original was never touched; the copy is only in the way,
                # and a part that cannot be removed is left
                try:
                    removeSeriesFiles(moved.new_dir)
                    shutil.rmtree(moved.new_dir)
                except OSError:
                    pass
            elif os.path.lexists(moved.old_dir) and not _sameFolder(moved.old_dir, moved.new_dir):
                # something is at the old path now, and moving back would
                # clear it
                raise FileExistsError(
                    errno.EEXIST, os.strerror(errno.EEXIST), moved.old_dir
                )
            elif (
                _moveWorkingFolder(moved.new_dir, moved.old_dir, moved.new_name, moved.old_name)
                and not _sameFolder(moved.new_dir, moved.old_dir)
            ):
                # moved back as a copy; the folder at the new path is in the way
                try:
                    removeSeriesFiles(moved.new_dir)
                    shutil.rmtree(moved.new_dir)
                except OSError:
                    pass
        except (OSError, subprocess.CalledProcessError) as undo:
            # the folder is where the undo left it, possibly with files under
            # both names; the series uses it there
            folder = undo.folder if isinstance(undo, _FolderNotRestored) else moved.new_dir
            moved.settle(folder)
            self._surfaceSaveError(new_jser_fp, err, (
                f"Save failed: {err}\n\n"
                f"The working folder could not be moved back ({undo}). "
                f"It is at:\n{folder}\n\n"
                f"{last_save}"
            ))
            raise save_err from cause
        moved.restore()
        if new_jser_fp == self.jser_fp:
            self._surfaceSaveError(new_jser_fp, err)
        else:
            if moved.jser_fp:
                where = f"It is still open from:\n{self.jser_fp}\nwith its working folder at:"
            else:
                where = "It has not been saved yet. Its working folder is:"
            self._surfaceSaveError(new_jser_fp, err, (
                f"Save failed: {err}\n\n"
                f"The series was not saved to:\n{new_jser_fp}\n\n"
                f"{where}\n{self.hidden_dir}"
            ))
        raise save_err from cause
    
    def refuseClosedWrite(self, fp : str):
        """Raise SeriesClosedError for a write to a working file of a closed series.

        A close moves the working folder aside and deletes it, and no open
        offers it back. Anything written under the old path now would be
        lost.
        """
        raise SeriesClosedError(
            f"Series {self.name} is closed, so {os.path.basename(fp)} was "
            f"not written."
        )

    def close(self):
        """Move the hidden directory of the series aside, then delete it.

        A local store that holds a Save the .jser lacks writes the .jser first
        (store_save.py). If that fails it raises, and nothing is removed.

        An unsettled series (reorderUnsettled) writes nothing, its .jser
        included, and always closes: its store is let go of with any Save the
        .jser lacks still in it, which the next open offers (store_recovery),
        and its working folder is kept for the next open to settle, whatever
        any other lookup of it says. So is a folder whose lock another series
        or process holds, or whose lock cannot be checked (_lockBusy). A
        series already closed returns at once.
        """
        if self.closed:
            # closed already: the folder may be another series' by now
            return
        unsettled = self._unsettledState()
        if unsettled is None and not (self.isWelcomeSeries() or self.leave_open):
            # another series or process may be renumbering the files now
            busy = _lockBusy(self.hidden_dir)
            if busy is not None:
                unsettled = _Unsettled(_EITHER_LABEL, [], busy, in_use=True)
        # an operation of this series ends here, and lets go of the folder
        self._endOperation()
        if unsettled is None:
            store_save.closing(self)
        else:
            try:
                store_save.release(self)
            except Exception as e:
                local_stores.log_note(
                    f"Closing {self.name} could not let go of its local store: {e}"
                )
        collector.restore(self)
        from .section_read_ahead import READ_AHEAD
        READ_AHEAD.stop()

        if self.isWelcomeSeries() or self.leave_open:
            # closed even so: a series left open for the one replacing it in
            # the same hidden dir must not go on editing that one's files
            self.closed = True
            return

        if unsettled is not None:
            # A section number in the working folder can hold another
            # section's file, and the record says which file is which: the
            # folder stays, and the next open settles it (settleOrRefuse).
            # This window's own timer file goes, so that open does not take
            # it for a window. Closing it again changes nothing.
            self.closed = True
            reason = unsettled.problem if unsettled.in_use else f"{unsettled.label} stopped there"
            local_stores.log_note(
                f"Closing {self.name} kept its working folder at "
                f"{self.hidden_dir}: {reason}"
            )
            if self.heartbeat is not None and isTimerName(self.heartbeat):
                try:
                    os.remove(os.path.join(self.hidden_dir, self.heartbeat))
                except OSError:
                    pass
            return

        if os.path.isdir(self.hidden_dir):
            # The working folder is the series' own, whole, so it goes in one
            # rename to a free name beside it before anything is deleted. A
            # rename that fails (on Windows, a working file another program
            # holds open) raises with every file in place and the series
            # still open, so it stays usable in the window. Deleting the
            # files in place could stop with some sections gone.
            closing_dir = _closingDir(self.hidden_dir)
            # the folder's record of its .jser, named while the folder is at
            # its path: an open may make a new folder there once it is moved
            # (working_baseline.py)
            record = working_baseline.retiring(self)
            os.rename(self.hidden_dir, closing_dir)

            # Nothing the series reads is under its name now, so it is closed
            # whatever the delete does. A folder the delete leaves behind (a
            # held file) is a retired copy: no open offers it as unsaved work,
            # nothing is written into it, and nothing in PyReconstruct removes
            # it later, so the log names it for the user.
            self.closed = True
            # the folder's record of its .jser goes with it
            working_baseline.forget(self, record)
            shutil.rmtree(closing_dir, ignore_errors=True)
            if os.path.lexists(closing_dir):
                local_stores.log_note(
                    f"Closing {self.name} left its old working folder at {closing_dir}"
                )

        self.closed = True
    
    @staticmethod
    def updateJSON(series_data : dict):
        """Add missing attributes to the series JSON.

        (Updates the dictionary in place)
        
            Params:
                series_data (dict): the JSON data to update
        """
        empty_series = Series.getEmptyDict()
        for key in empty_series:
            if key not in series_data:
                series_data[key] = empty_series[key]
        for key in empty_series["options"]:
            if key not in series_data["options"]:
                series_data["options"][key] = empty_series["options"][key]
        for key in list(series_data["options"].keys()):
            if key not in empty_series["options"]:
                del series_data["options"][key]

        # backfill list columns added since the file was written, so the
        # settings dialog and the lists agree before any list opens. A
        # malformed value is left for getOption to report by name.
        for key in PERSONAL_COLUMN_OPTIONS:
            columns = series_data["options"][key]
            # A file can use 0/1 or spell out a boolean. In particular the
            # string "false" must not turn a column on. Keep other damage
            # intact so getOption can report it or a personal layout mask it.
            if isinstance(columns, list):
                for i, row in enumerate(columns):
                    if not isinstance(row, (list, tuple)) or len(row) != 2:
                        continue
                    name, shown = row
                    if type(shown) is int and shown in (0, 1):
                        columns[i] = [name, bool(shown)]
                    elif shown in ("true", "false"):
                        columns[i] = [name, shown == "true"]
            try:
                _checkColumnsOption(key, columns)
            except SeriesOptionError:
                continue
            if key in LIST_COLUMN_OPTIONS:
                addMissingColumns(columns, empty_series["options"][key])

        # check for backup_dir key
        if "backup_dir" in series_data:
            del series_data["backup_dir"]
        
        # check the ztraces
        if type(series_data["ztraces"]) is list:
            ztraces_dict = {}
            for ztrace in series_data["ztraces"]:
                # check for missing color attribute
                if "color" not in ztrace:
                    ztrace["color"] = (255, 255, 0)
                # convert to dictionary format
                name = ztrace["name"]
                ztraces_dict[name] = {}
                del(ztrace["name"])
                ztraces_dict[name] = ztrace
            series_data["ztraces"] = ztraces_dict
        
        # check the traces (convert dicts to lists) if old format of trace palette (single trace palette)
        if type(series_data["palette_traces"]) is list:
            for i, trace in enumerate(series_data["palette_traces"]):
                if type(trace) is dict:
                    trace = [
                        trace["name"],
                        trace["x"],
                        trace["y"],
                        trace["color"],
                        trace["closed"],
                        trace["negative"],
                        trace["hidden"],
                        trace["mode"],
                        trace["tags"],
                    ]
                    series_data["palette_traces"][i] = trace
                # remove history from trace if it exists
                elif len(trace) == 10:
                    trace.pop()
                # check for trace mode
                if type(trace[7]) is not list:
                    trace[7] = ["none", "none"]

        # check for palette reformatting
        if "current_trace" in series_data:
            del(series_data["current_trace"])
            series_data["palette_traces"] = {"palette1": series_data["palette_traces"]}
            series_data["palette_index"] = ["palette1", 0]
        
        # check the window
        window = series_data["window"]
        if window[2] == 0:  # width
            window[2] = 1
        if window[3] == 0:  # height
            window[3] = 1
        
        # check for separate obj attrs
        if "obj_attrs" not in series_data:
            series_data["obj_attrs"] = {}
        obj_attrs = series_data["obj_attrs"]
        if "object_3D_modes" in series_data:
            for obj_name, modes in series_data["object_3D_modes"].items():
                if obj_name not in obj_attrs:
                    obj_attrs[obj_name] = {}
                obj_attrs[obj_name]["3D_modes"] = modes
        if "last_user" in series_data:
            for obj_name, last_user in series_data["last_user"].items():
                if obj_name not in obj_attrs:
                    obj_attrs[obj_name] = {}
                obj_attrs[obj_name]["last_user"] = last_user
        if "curation" in series_data:
            for obj_name, curation in series_data["curation"].items():
                if obj_name not in obj_attrs:
                    obj_attrs[obj_name] = {}
                if "curation" not in obj_attrs[obj_name]:  # do not overwrite existing curation
                    obj_attrs[obj_name]["curation"] = curation
        
        # check for brightnes_contrast profile
        if "current_brightness_contrast_profile" not in series_data:
            series_data["current_brightness_contrast_profile"] = "default"
        
        # check for splitting 3D modes
        for name, data in series_data["obj_attrs"].items():
            if "3D_modes" in data:
                data["3D_mode"] = data["3D_modes"][0]
                data["3D_opacity"] = data["3D_modes"][1]
                del(data["3D_modes"])
        
        # check for editors list
        if "editors" not in series_data:
            series_data["editors"] = []

        # schema_version: TOLERATED WHEN ABSENT, AND ABSENT IS THE COMMON CASE.
        #
        # Stamped rather than read, and the difference matters. Everything above
        # this line IS the migration to the shape this build understands, so the
        # value written here is a true statement about the dict that leaves this
        # function whatever the file claimed -- including a file that claimed
        # nothing, which is every file written before this key existed and,
        # importantly, every file whose last writer was an older build. An older
        # build rebuilds the series object from its own model on save
        # (`docs/JSER_FORMAT.md` divergence 1) and its `Series.getDict` has never
        # heard of this key, so it deletes the field and leaves every row it
        # wrote untouched. Measured against the shipped v1.21.0 reader and pinned
        # in `tests/test_jser_schema_version.py`.
        #
        # The consequence is the reason nothing below reads it: absence is not
        # evidence of an old document, so ABSENCE CANNOT BE DISPATCHED ON, and
        # neither can presence -- row shape is per row and one document may
        # legitimately hold both shapes. Per-row shape detection stays
        # authoritative. See `JSER_SCHEMA_VERSION` for the whole argument.
        #
        # Not added to `getEmptyDict` on purpose, which would have got the
        # absent case for free through the back-fill loop at the top: the
        # back-fill preserves a value that is already there, so a file carrying
        # some other build's number would keep it in memory and this build's
        # in-memory document would then be labelled with a claim that is not
        # about it.
        series_data["schema_version"] = JSER_SCHEMA_VERSION

        # Canonical key order, last, once every migration above has finished
        # adding and deleting keys. Both this dict and its options bag back-fill
        # missing keys at the tail, so provenance leaked into the byte layout.
        # The options bag has no independent writer order -- it is passed through
        # by reference from here to Series.getDict -- so the empty-dict template
        # defines its canonical order. Rebuilt in place: callers keep references.
        canon_keys_inplace(series_data["options"], tuple(empty_series["options"]))
        canon_keys_inplace(series_data, SERIES_KEYS)

    def getDict(self) -> dict:
        """Convert series object into a dictionary.

        Emits `schema_version` as the first key, and **that field is a hint for
        whoever reads the file next, never a dispatch key for a reader.** Two
        independent reasons, both of which a caller has to know before trusting
        it (the full argument is on `JSER_SCHEMA_VERSION`):

        - **An older build deletes it.** The series object is rebuilt from the
          in-memory model on every save -- `docs/JSER_FORMAT.md` divergence 1,
          "sections pass through opaquely; the series object does not" -- and no
          build before this one writes the key. So a build older than this one
          opens a file carrying `schema_version`, ignores it, and silently drops
          it on the first save **while leaving every row it wrote exactly as it
          found them**. Measured against the shipped v1.21.0 reader and pinned as
          a test expectation in `tests/test_jser_schema_version.py`. A file with
          no `schema_version` therefore says nothing about its age or its shape.
        - **It could not describe the rows anyway.** Row shape is per row: every
          shipped reader back to v1.19.0 accepts a positional trace row and a
          keyed one in the same contour, so one document can hold both. Per-row
          shape detection stays authoritative.

        What it is good for is the part that survives: an external consumer -- a
        converter, an archive checker, a script reading `.jser` without
        PyReconstruct -- gets a positive statement of the schema the last writer
        intended, when there is one. Present means "written by a build that
        stamps this". Absent means "no claim", not "old".

            Returns:
                (dict): all of the compiled section data
        """
        d = {}

        d["schema_version"] = JSER_SCHEMA_VERSION

        d["current_section"] = self.current_section
        d["src_dir"] = self.src_dir
        d["window"] = self.window
        
        d["palette_traces"] = dict((
            (name, [trace.getList() for trace in palette_group])
            for name, palette_group in self.palette_traces.items()
        ))
        d["palette_index"] = self.palette_index
        # written only when some item carries defaults, so a series that never
        # used them serializes exactly as before
        palette_obj_defaults = dict(
            (name, [trace.obj_defaults for trace in palette_group])
            for name, palette_group in self.palette_traces.items()
            if any(trace.obj_defaults for trace in palette_group)
        )
        if palette_obj_defaults:
            d["palette_obj_defaults"] = palette_obj_defaults

        d["ztraces"] = {}
        for name in self.ztraces:
            d["ztraces"][name] = self.ztraces[name].getDict()
            
        d["alignment"] = self.alignment
        d["object_groups"] = self.object_groups.getGroupDict()
        d["ztrace_groups"] = self.ztrace_groups.getGroupDict()

        d["obj_attrs"] = self.obj_attrs
        d["ztrace_attrs"] = self.ztrace_attrs

        d["current_brightness_contrast_profile"] = self.bc_profile

        # ADDED SINCE JAN 25TH
        d["options"] = self.options

        d["log_set"] = self.log_set.getList()

        # editors is a set in memory: sort it so identical content serializes to
        # identical bytes across processes (canonical ordering)
        d["editors"] = sorted(self.editors, key=str)
        d["code"] = self.code
        d["user_columns"] = self.user_columns
        d["host_tree"] = self.host_tree.getDict()
        d["tag_sets"] = self.tag_sets.getDict()

        return d
    
    @staticmethod
    def getEmptyDict() -> dict:
        """Get an empty dictionary for a series object.
        
            Returns:
                (dict): the empty series dictionary
        """
        series_data = {}
        
        # series_data["sections"] = {}  # section_number : section_filename
        series_data["current_section"] = 0  # last section left off
        series_data["src_dir"] = ""  # the directory of the images
        series_data["window"] = [0, 0, 1, 1] # x, y, w, h of reconstruct window in field coordinates
        series_data["palette_traces"] = {
            "palette1": [t.getList(include_name=True) for t in Series.getDefaultPaletteTraces()]
        }
        series_data["palette_index"] = ["palette1", 0]
        series_data["ztraces"] = []
        series_data["alignment"] = "default"
        series_data["object_groups"] = {}
        series_data["ztrace_groups"] = {}
        series_data["current_brightness_contrast_profile"] = "default"

        # ADDED SINCE JAN 25TH

        series_data["options"] = {
            # table columns (default display)
            # note: "static" columns are *always* displayed and are not included here.
            # See gui/table/trace.py for static cols
            # MFO = modifiable from options
            "object_columns": list({  # MFO
                
                "Range"        : True,
                "Count"        : False,
                "Flat area"    : False,
                "Volume"       : False,
                "Radius"       : False,
                "Host"         : True,
                "Superhosts"   : False,
                "Groups"       : True,
                "Trace tags"   : False,
                "Locked"       : True,
                "Last user"    : True,
                "Curate"         : False,
                "Alignment"      : False,
                "Comment"        : True,
                "Configuration"  : False,
                "3D"             : True
                
            }.items()),
            
            "trace_columns": list({  # MFO
                
                "Index"        : False,
                "Tags"         : True,
                "Hidden"       : True,
                "Closed"       : True,
                "Length"       : True,
                "Area"         : True,
                "Radius"       : True,
                "Centroid"     : False,
                "Feret"        : False,
                
            }.items()),
            
            "flag_columns": list({  # MFO
                
                "Section"      : True,
                "Color"        : True,
                "Flag"         : True,
                "Resolved"     : False,
                "Last Comment" : True
                
            }.items()),
            
            "section_columns": list({  # MFO
                
                "Thickness"    : True,
                "Locked"       : True,
                "Brightness"   : True,
                "Contrast"     : True,
                "Image Source" : True,
                "Comment"      : False,
                "Alignment changed": False,
                "Autoseg labels": False,
                "Autoseg skipped": False

            }.items()),
            
            "ztrace_columns": list({  # MFO
                
                "Start"        : True,
                "End"          : True,
                "Distance"     : True,
                "Groups"       : True,
                "Alignment"    : True
                
            }.items()),

            # distances
            "small_dist"       : 0.01,  # MFO
            "med_dist"         : 0.1,  # MFO
            "big_dist"         : 1,  # MFO

            # Last-used autosegmentation job parameters, kept so the train,
            # predict and segment dialogs open on the values the previous run
            # used. Audited twice for "stale parameters are never pruned" and
            # left alone both times, so the reasoning is recorded here rather
            # than re-derived a third time, and pinned by
            # tests/test_autoseg_options_retained.py:
            #
            #  - Reuse is the feature, not the defect. The three dialogs read
            #    this bag only to prefill their fields.
            #  - It cannot grow without bound. The three writers set a fixed
            #    17 keys between them, all scalars or short lists, so a fully
            #    populated bag is about 400 bytes and stays that size.
            #  - Nothing writes those today. Every caller has been commented
            #    out since 2024 ("AUTOSEG FUNCTIONS TEMPORARILY REMOVED" in
            #    gui/main/main_window.py), so a current session adds nothing.
            #
            # One key here is live and separate from those: `labels_source`,
            # the Section list's Autoseg labels column source, which a labels
            # import sets (see Series.autosegLabelsSource).
            #
            # Pruning it would therefore save a few hundred bytes in old files
            # and throw away the parameters the dialogs want back on the day
            # autosegmentation is restored.
            #
            # One note for whoever restores it: the commented callers mutate
            # `series.options["autoseg"]` in place rather than going through
            # `setOption`. That only works while `getOption` hands back the
            # stored dict itself, which is exactly the aliasing the copy-on-read
            # work is closing, so restore it with a `setOption` call.
            "autoseg"          : {},
            # Which object data the field's hover pop-up shows, and in what
            # order. Ported from upstream 267c2625 (Michael, #100), which
            # relies on this being a REGISTERED series option: setOption
            # silently ignores an unknown name here, so without this entry
            # the user's choice would never persist. Defaults match the
            # pre-port hover content: everything except Name (the trace's
            # name is already in the field) and Section Range.
            "hover_columns": [  # MFO
                ("Name", False),
                ("Host", True),
                ("Section Range", False),
                ("Comment", True),
                ("Object Alignment", True),
                ("Object Groups", True),
                ("Trace Tags", True),
            ],

        }

        series_data["obj_attrs"] = {}
        series_data["ztrace_attrs"] = {}

        series_data["editors"] = []
        series_data["code"] = ""
        series_data["user_columns"] = {}
        series_data["host_tree"] = {}
        series_data["tag_sets"] = {}

        return series_data
    
    @staticmethod
    def new(image_locations : list, series_name : str, mag : float, thickness : float):
        """Create a new blank series.
        
            Params:
                image_locations (list): the paths for each image
                series_name (str): user-entered series name
                mag (float): the microns per pixel for the series
                thickness (float): the section thickness
            Returns:
                (Series): the newly created series object
        """
        try:
            
            wdir = os.path.dirname(image_locations[0])
            
            src_dir = _zarrAbove(wdir)

            if src_dir:  # create series next to zarr if necessary
                
                wdir = os.path.dirname(src_dir)
                
            else:
                
                src_dir = wdir
                
            hidden_dir = createNewSeriesDir(wdir, series_name)
            
        except PermissionError:
            
            print(
                "Series cannot be created adjacent to images due "
                "to user not having proper permissions. Creating "
                "in home folder instead."
            )
            
            if os.name == "nt":
                
                wdir = os.environ.get("HOMEPATH")
                
            else:
                
                wdir = os.environ.get("HOME")
                
            hidden_dir = createNewSeriesDir(wdir, series_name)

        series_data = Series.getEmptyDict()
        series_data["src_dir"] = src_dir  # img dir
        sections = {}

        for i, _ in enumerate(image_locations):
            sections[i] = series_name + "." + str(i)

        series_fp = os.path.join(hidden_dir, series_name + ".ser")
        
        with open(series_fp, "w") as series_file:
            series_file.write(json.dumps(series_data, indent=2))
        
        ## Create section files (.number files)
        for i, img in enumerate(image_locations):
            Section.new(series_name, i, img, mag, thickness, hidden_dir)

        ## Create empty existing_log.csv file
        existing_log_path = os.path.join(hidden_dir, "existing_log.csv")
        with open(existing_log_path, "w", encoding="utf-8") as f:
            f.write("Date, Time, User, Obj, Sections, Event")

        ## Create series object
        series = Series(series_fp, sections)
        
        # save the jser file
        # series.jser_fp = os.path.join(
        #     wdir,
        #     f"{series_name}.jser"
        # )
        # series.saveJser()

        ## Create initial log
        series.addLog(None, None, "Create series")
        
        return series
    
    def isWelcomeSeries(self) -> bool:
        """Return True if self is the welcome series.
        
            Returns:
                (bool): True if this series is the wolcome series
        """
        try:
            if os.path.samefile(self.filepath, os.path.join(welcome_series_dir, "welcome.ser")):
                return True
            else:
                return False
            
        except FileNotFoundError:
            return False
        
    def save(self):
        """Save file into json."""
        if self.isWelcomeSeries():
            return
        if self.closed:
            self.refuseClosedWrite(self.filepath)
        self.refuseUnsettledWrite(self.filepath)

        d = self.getDict()
        try:
            # internal hidden working file -- write compact bytes atomically
            _atomicWrite(self.filepath, fast_dumps(d))
        except OSError as e:
            self._saveFailed(self.filepath, e)
            raise

    def getwdir(self) -> str:
        """Get the working directory of the series.
        
            Returns:
                (str): the directory containing the series
        """
        return os.path.dirname(self.filepath)

    def presentSection(self, snum : int) -> str:
        """The path of a section's working file, filled from the store first if
        it is a stub (lazy_sections.py). Safe on any thread.

            Raises:
                SectionUnavailable (OSError): the stub's bytes are in neither
                    the store nor the .jser; nothing was written
        """
        fp = os.path.join(self.getwdir(), self.sections[snum])
        if snum in self._lazy:
            lazy_sections.present(self, snum, fp)
        return fp

    def presentAllSections(self):
        """Fill every stub in the working folder (presentSection)."""
        for snum in sorted(self._lazy):
            self.presentSection(snum)

    def missingMag(self) -> float:
        """The mag for a section whose working file has none: the one the
        other sections use (seriesMag), as an open of a .jser gives it.

        Read from the working files of the sections that have a mag, in
        section order, the first time a section with none is read, and kept
        for the series: every section with none takes the same value, and no
        file is written. A stub (lazy_sections.py) is read from its source
        without filling it, and a section that cannot be read is passed over;
        its own load says why.
        """
        if self._missing_mag is None:
            mags = []
            for snum in sorted(self.sections):
                try:
                    stubbed = lazy_sections.workingSection(self, snum)
                    if stubbed is not None:
                        section_data = stubbed[1]()
                    else:
                        with open(os.path.join(self.getwdir(), self.sections[snum]), "rb") as f:
                            section_data = fast_loads(f.read())
                except (OSError, ValueError, RecursionError):
                    continue
                if isinstance(section_data, dict) and hasMag(section_data):
                    mags.append(section_data["mag"])
                section_data = None
            self._missing_mag = seriesMag(mags)
        return self._missing_mag

    def fillMissingMag(self, section_data):
        """Give section data read from a working file with no mag missingMag."""
        if isinstance(section_data, dict) and not hasMag(section_data):
            section_data["mag"] = self.missingMag()

    def loadSection(self, section_num : int) -> Section:
        """Load a section object.
        
            Params:
                section_num (int): the section number
            Returns:
                (Section): the section
        """
        section = Section(section_num, self)
        return section
    
    def enumerateSections(self, show_progress : bool = True, message : str = "Loading series data...", series_states=None, breakable=True, section_numbers=None, eta=True, writes_after=False, load=None):
        """Allow iteration through the sections.

        Proper use in a for loop: for snum, section in series.enumerateSections():

            Params:
                show_progress (bool): True if progress should be displayed
                message (str): the message to display by the progress bar
                series_states (dict): section number : SectionStates object (use with GUI for undo/redo)
                breakable (bool): True if sereis state is breakable
                section_numbers (iterable): if given, only iterate these section
                    numbers (used to avoid loading every section for operations
                    that only touch a few objects)
                eta (bool): show a time estimate on the progress bar once enough
                    of the pass has run to make one (every operation's bar
                    carries one; the series-open pass in SeriesData.refresh
                    opts out)
                writes_after (bool): True if the caller writes series data
                    after the last section (object attributes, the series
                    file): a series closed at the last progress update then
                    stops the pass with SeriesClosedError, as at the others
                load (callable): `load(series, snum)` gives what is yielded
                    for each section in place of `loadSection(snum)`. The
                    series open passes `loadForOpen` (section_rows.py).
            Returns:
                (generator): yielding (section number, Section) pairs
        """
        iterator = SeriesIterator(
            self, show_progress, message, series_states, breakable,
            section_numbers, eta=eta, writes_after=writes_after, load=load,
        )
        ## A generator around the iterator, for the finally alone. The
        ## iterator's window-modal progress dialog has no cancel button and
        ## closes only at 100%, which it reached only on natural exhaustion:
        ## a loop body that raised, or a caller that broke out early, left
        ## the dialog up permanently, blocking the whole window with
        ## force-quit as the only exit (found 2026-08-28). Abandoning a
        ## generator closes it (GeneratorExit), so the finally runs on every
        ## road out: exhaustion, break, and an exception in the body.
        self._running_passes = self._running_passes + (iterator,)
        try:
            yield from iterator
        finally:
            self._running_passes = tuple(
                p for p in self._running_passes if p is not iterator
            )
            try:
                iterator.recordWritten()
            finally:
                iterator.finishProgress()

    ## The passes enumerateSections is running on this series, innermost
    ## last, and the callable told of each section file one of them writes
    ## (see setPassWriteHook).
    _running_passes: tuple["SeriesIterator", ...] = ()
    _pass_write_hook = None

    def sectionPassRunning(self) -> bool:
        """True while enumerateSections is going through this series."""
        return bool(self._running_passes)

    ## What the series step running on this series is doing, in the user's
    ## terms, or None (see seriesStep); saveJser refuses meanwhile
    _series_step = None

    def seriesStepRunning(self) -> bool:
        """True while a series step is rewriting this series' sections."""
        return self._series_step is not None

    @contextmanager
    def seriesStep(self, why : str = UNDO_STEP):
        """Mark a series step as running while it rewrites the sections.

        A series undo or redo (SeriesStates.undoState) restores and writes
        its sections one by one, and puts the series attributes back only
        after the last one. Its progress dialog runs the event loop on every
        update, where a .jser opened from the Finder asks to save this
        series. A save there wrote the restored sections with the series
        attributes from before the step: undoing a brightness/contrast
        profile rename saved sections carrying the old name under a series
        file still naming the new one, and the series raised KeyError when it
        was opened again (see _repointBCProfile). Changing the profiles or
        the alignments (modifyBCProfiles, modifyAlignments) rewrites every
        section the same way, and a save part-way wrote sections that
        disagreed about which profiles or alignments exist.
        saveJser refuses while this is set, and the GUI's save, close, open
        and backup paths check it first and skip with a notice, so the step
        finishes on the series it began on. A step inside another leaves the
        outer one marked when it ends.

            Params:
                why (str): what the step is doing, for the notice ("this
                    series is <why>")
        """
        outer = self._series_step
        self._series_step = why
        try:
            yield
        finally:
            self._series_step = outer

    def setPassWriteHook(self, hook):
        """Call hook(section) after a pass over the section files writes one.

        A pass loads and writes its own copies of the sections. The field
        keeps the copies it loaded before, of the section shown and the
        flickered-away one, and every save writes those back
        (MainWindow.saveAllData). A save during the pass, or after a pass
        that stopped part-way, would put back what the pass changed, so the
        field refreshes its copies from each file as it is written. A .jser
        opened from the Finder at a progress update saves this series that
        way, before the pass ends.

            Params:
                hook (callable): called with the Section just written, or
                    None to stop
        """
        self._pass_write_hook = hook

    def passWroteSection(self, section):
        """Tell the running pass, and the hook, that a section was written.

        Called by Section.save after every write; does nothing outside a
        pass. If the hook raises, the pass stops there, and the section's
        change is still added to the undo history (see enumerateSections).

            Params:
                section (Section): the section just written
        """
        if not self._running_passes:
            return
        self._running_passes[-1].sectionWritten(section)
        if self._pass_write_hook is not None:
            self._pass_write_hook(section)

    def getObjectSections(self, obj_names) -> set:
        """Return the set of section numbers that contain any of the objects.

        Uses the in-memory object index (data["objects"][name].traces is keyed
        by section number) so callers can restrict a series-wide pass to only
        the sections that actually contain the targeted objects.

            Params:
                obj_names (iterable): the object names to look up
            Returns:
                (set): the section numbers containing any of the objects
        """
        snums = set()
        for name in obj_names:
            obj_data = self.data["objects"].get(name)
            if obj_data:
                snums.update(obj_data.traces.keys())
        return snums

    def _forEachObjectSection(self, obj_names, message, edit, series_states=None, eta=True, writes_after=False):
        """Run an edit on every section a set of objects appears on.

        The loop the bulk object operations all need: visit only the sections
        holding the objects (never the whole series), let the caller change
        what it likes, and save the section if and only if it changed. Seven
        of them wrote this out by hand, which is how `hideAllTraces` came to
        be missing its `self.modified = True` for a while.

        The `edit` callback owns everything section-specific, including
        deciding whether anything changed -- returning a falsy value skips the
        save, exactly as the hand-written `if traces:`/`if modified:` guards
        did. Logging and `self.modified` stay with the public methods, because
        they vary (per-object vs series-wide, `log_event`-gated or not) and
        because several of them log before the loop rather than after.

            Params:
                obj_names (list): the objects the operation applies to
                message (str): the progress bar message
                edit (callable): called with each Section; returns True if
                    that section was modified and should be saved
                series_states (dict): optional dict for GUI undo states
                writes_after (bool): True if the caller logs after the loop
                    (see enumerateSections)
        """
        for snum, section in self.enumerateSections(
            message=message,
            series_states=series_states,
            section_numbers=self.getObjectSections(obj_names),
            eta=eta,
            writes_after=writes_after,
        ):
            if edit(section):
                section.save()

    def remapStoredAlignments(self, alignment_dict : dict):
        """Follow renames and clear deletes in stored alignment attributes.

        Objects and z-traces may pin themselves to a named alignment. Renaming
        or deleting that alignment used to leave the attribute naming something
        that no longer existed anywhere in the series, because the tform rewrite
        in ``modifyAlignments`` only ever touched the sections and the
        series-wide current alignment.

        A name that survives is left alone. A name that became exactly one new
        name is followed, which is what preserves the intent across a rename:
        clearing instead would silently drop a z-trace back to the series
        alignment while the alignment it asked for still existed under a new
        name. A name that was deleted, or that ambiguously fed several new
        names, is cleared, since there is no honest single answer.

        A name that never existed is cleared too, so a series already carrying a
        dangling attribute from an older save is repaired by any alignment edit.

            Params:
                alignment_dict (dict): as passed to modifyAlignments, mapping
                    each resulting alignment name to the old name it comes from
                    (None for a deletion)
        """
        surviving = {
            new_a for new_a, old_a in alignment_dict.items() if old_a is not None
        }
        for attrs, is_ztrace in ((self.obj_attrs, False), (self.ztrace_attrs, True)):
            for name in list(attrs.keys()):
                stored = attrs.get(name, {}).get("alignment")
                if stored is None or stored in surviving:
                    continue
                renamed_to = [
                    new_a for new_a, old_a in alignment_dict.items()
                    if old_a == stored and new_a in surviving
                ]
                self.setAttr(
                    name,
                    "alignment",
                    renamed_to[0] if len(renamed_to) == 1 else None,
                    ztrace=is_ztrace,
                )

    def modifyAlignments(self, alignment_dict : dict, series_states=None, log_event=True):
        """Modify the series's alignment.

        Accepts input from dialog. Note: Do not use this method outside of
        the user interface.
        
            Params:
                alignment_dict (dict): returned from the alignment dialog
                series_states (dict): optional dict of undo states for GUI
                log_event (bool): True if event should be logged
        """
        # change the current alignment if necessary
        if self.alignment != "no-alignment" and alignment_dict[self.alignment] is None:
            self.alignment = "no-alignment"

        # A .jser save part-way would write sections that disagree about
        # which alignments exist, and the window raised opening that file:
        # the series refuses such a save while the loop runs.
        with self.seriesStep("in the middle of changing its alignments"):
            for i, (snum, section) in enumerate(self.enumerateSections(
                message="Modifying alignments...",
                series_states=series_states,
                breakable=False,
                writes_after=log_event,
            )):
                if i == 0:
                    # and carry the per-object and per-ztrace alignment
                    # attributes across, or they keep naming an alignment this
                    # rewrite is about to remove. Not before the loop: the
                    # series undo state is saved when the first section comes
                    # out, and it has to hold the attributes from before the
                    # remap for undo to restore them
                    self.remapStoredAlignments(alignment_dict)
                old_tforms = section.tforms.copy()
                old_stamps = dict(section.tform_changed or {})
                new_tforms = {}
                new_stamps = {}
                for new_a, old_a in alignment_dict.items():
                    if old_a is None or old_a not in old_tforms:
                        continue
                    else:
                        new_tforms[new_a] = old_tforms[old_a]
                        # the change time goes with the matrix: a rename
                        # moves it, a copy copies it, a delete drops it
                        if old_a in old_stamps:
                            new_stamps[new_a] = old_stamps[old_a]
                section.tforms = new_tforms
                section.tform_changed = new_stamps
                section.save()
        
        if log_event:
            for new_a, old_a in alignment_dict.items():
                if new_a == old_a:
                    continue
                if old_a is None and new_a in old_tforms and new_a not in alignment_dict.values():
                    self.addLog(None, None, f"Delete alignment {new_a}")
                elif old_a == self.alignment:
                    self.addLog(None, None, f"Create alignment {new_a} from {old_a}")
                elif old_a in old_tforms and new_a not in old_tforms:
                    self.addLog(None, None, f"Rename alignment {old_a} to {new_a}")

    def addAlignment(self, name : str, source : str, series_states=None, log_event=True):
        """Add an alignment to every section, copied from another.

        Each section keeps its own alignments, their transforms, change times
        and order, and gets the new one after them: its own transform of the
        source and the time that one last changed. A section that lacks the
        source is left as it is. Rebuilding every section from one section's
        names (modifyAlignments) drops an alignment only other sections have,
        such as the ones a section inserted later lacks.

        The caller picks the name from the series data, which a section file
        changed outside the open series does not match. So every section
        file's names are read first, and if any section already has the name,
        nothing is written and no undo state or log is added: the sections
        whose files list other names than the series data get their files'
        alignments in the series data, so the next name picked is free, and
        the sections with the name are returned.

            Params:
                name (str): the new alignment
                source (str): the alignment whose transform each section copies
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if event should be logged
            Returns:
                (list): the sections that already had the name, in order;
                    empty when the alignment was added
        """
        # one series step, as in modifyAlignments
        with self.seriesStep("in the middle of changing its alignments"):
            # the names alone, without building each Section
            on_file = dict(self.enumerateSections(
                message="Checking alignments...",
                writes_after=True,
                load=Series._fileAlignmentNames,
            ))
            taken = [snum for snum, keys in on_file.items() if name in keys]
            if taken:
                for snum, keys in on_file.items():
                    if set(keys) != set(self.data["sections"][snum]["tforms"]):
                        self.data["sections"][snum]["tforms"] = self.loadSection(snum).tforms.copy()
                return taken

            # every name some section has survives, so an object or z-trace
            # pinned to one only other sections have keeps it, and one pinned
            # to a name no section has is still cleared (remapStoredAlignments)
            names = {key: key for keys in on_file.values() for key in keys}
            names[name] = source
            for i, (snum, section) in enumerate(self.enumerateSections(
                message="Modifying alignments...",
                series_states=series_states,
                breakable=False,
                writes_after=log_event,
            )):
                if i == 0:
                    # inside the loop, as in modifyAlignments: the series undo
                    # state is saved when the first section comes out
                    self.remapStoredAlignments(names)
                tforms = section.tforms
                if name in tforms:
                    # The file changed after the check above. Left as it is:
                    # the sections already written keep the new alignment and
                    # their undo state.
                    self.data["sections"][snum]["tforms"] = tforms.copy()
                    taken.append(snum)
                    continue
                if source not in tforms:
                    continue
                # after the section's own alignments
                section.setAlignmentTransform(name, tforms[source].copy())
                # the change time goes with the matrix, as a copy in
                # modifyAlignments does, not the time of this copy
                stamps = dict(section.tform_changed or {})
                stamps.pop(name, None)
                if source in stamps:
                    stamps[name] = stamps[source]
                section.tform_changed = stamps
                section.save()

        if log_event:
            self.addLog(None, None, f"Create alignment {name} from {source}")
        return taken

    @staticmethod
    def _fileAlignmentNames(series, snum : int) -> list:
        """The alignment names a section file loads with.

        Reads the file without building the Section: the transforms' keys,
        and "no-alignment", which every loaded section has.

            Params:
                series (Series): the series
                snum (int): the section number
        """
        # a stub is filled first, as loadSection does (lazy_sections.py)
        with open(series.presentSection(snum), "rb") as f:
            data = fast_loads(f.read())
        tforms = data.get("tforms")
        names = list(tforms) if isinstance(tforms, dict) else []
        if "no-alignment" not in names:
            names.insert(0, "no-alignment")
        return names

    def modifyBCProfiles(self, profiles_dict : dict, series_states=None, log_event=True):
        """Modify the series's brightness/contrast profiles.

        Accepts input from dialog. Note: Do not use this method outside of
        the user interface.

        Sections need not list the same inactive profiles. The dialog lists
        the displayed section's profiles, so only the profiles it lists are
        removed or renamed, and each section keeps its other profiles, their
        values and their order. A renamed profile keeps its place; a new one
        goes after the others, on each section that has its source.

        A section whose file already has a name the edit gives a profile is
        left as it is (Series.takenBCProfileNames checks the files first).

        A section goes in the undo step once its file has the new profiles. If
        a write fails before any section is written, Undo and Redo stay as
        they were. If it fails later, a rename or deletion of the displayed
        profile has taken that profile from the sections written, and the
        series displays one every section has (_repointBCProfile).

            Params:
                profiles_dict (dict): returned from the bc_profiles dialog:
                    new name : the profile it copies, the name itself if
                    unchanged, or None if removed. A listed profile missing
                    from it is removed.
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if event should be logged
            Returns:
                (list): the sections left as they were because their file
                    already had a name the edit gives a profile; empty when
                    the edit was made everywhere
        """
        # The dialog lists the displayed section's profiles. Only a listed
        # profile maps to itself or to None, and only a listed one is copied.
        shown = set(self.data["sections"].get(self.current_section, {}).get("bc_profiles", ()))
        shown.update(new_p for new_p, old_p in profiles_dict.items() if old_p in (None, new_p))
        shown.update(old_p for old_p in profiles_dict.values() if old_p is not None)
        edit = Series.bcProfileEdit(profiles_dict, shown)
        gone, renamed, added = edit
        created = [*renamed.values(), *(new_p for new_p, _ in added)]
        taken: list[int] = []

        # A write that fails before any section is written leaves Undo and
        # Redo as they were: the series state the pass adds, which clears
        # Redo, is taken back (SeriesStates.withdrawState).
        kept = None if series_states is None else series_states.keepRedo()

        # breakable=False: renaming or deleting a profile rewrites bc_profiles on
        # every section that has it, so the undo has to be all-or-nothing rather
        # than dissolvable into per-section undos.
        # A .jser save part-way would write sections that disagree about
        # which profiles exist, under a series file naming the displayed
        # profile from before the change: the series refuses such a save
        # while the loop runs. The caller points bc_profile at the renamed
        # profile after this returns, with no event loop turn in between.
        try:
            with self.seriesStep(
                "in the middle of changing its brightness/contrast profiles"
            ):
                for snum, section in self.enumerateSections(
                    message="Modifying brightness/contrast profiles...",
                    series_states=series_states,
                    breakable=False,
                    writes_after=log_event,
                ):
                    old_profiles = section.bc_profiles.copy()
                    if any(name in old_profiles and name not in gone for name in created):
                        # The file gained the name after the check. Left as it
                        # is, so its own profile of that name keeps its values.
                        self.data["sections"][snum]["bc_profiles"] = old_profiles.copy()
                        taken.append(snum)
                        continue
                    new_profiles = Series.editedBCProfiles(old_profiles, edit)
                    if list(new_profiles.items()) == list(old_profiles.items()):
                        continue
                    section.bc_profiles = new_profiles
                    cached = self.data["sections"][snum]["bc_profiles"]
                    try:
                        section.save()
                    finally:
                        # Section.save gives the series data the profiles it
                        # writes, and puts back the same map if the write
                        # fails. A hook can raise after the write, and then
                        # the file has the new profiles.
                        # SeriesIterator records a per-section undo only when
                        # a section reports modified traces, transforms or
                        # flags, and bc_profiles is none of those, so hand the
                        # change to the series state here. It keeps the order
                        # of the names and the values of only the profiles
                        # added, removed or changed, so the undo of a copy or
                        # backup leaves later edits in the others.
                        if (
                            series_states is not None
                            and self.data["sections"][snum]["bc_profiles"] is not cached
                        ):
                            series_states.recordBCProfiles(snum, old_profiles, new_profiles)
        except BaseException:
            if kept is not None:
                series_states.withdrawState(kept)
            # The undo step keeps the profile displayed before the edit, so
            # Undo displays it again and Redo displays the one set here.
            self._repointBCProfile()
            raise

        if log_event:
            for new_p, old_p in profiles_dict.items():
                if new_p == old_p:
                    continue
                if old_p is None and new_p in shown and new_p not in profiles_dict.values():
                    self.addLog(None, None, f"Delete brightness/contrast profile {new_p}")
                # against the CURRENT PROFILE, not self.alignment: the branch
                # was copied from modifyAlignments with its comparand intact,
                # so profile creation was essentially never logged as such and
                # the history misrecorded it (found 2026-08-28)
                elif old_p == self.bc_profile:
                    self.addLog(None, None, f"Create brightness/contrast profile {new_p} from {old_p}")
                elif old_p in shown and new_p not in shown:
                    self.addLog(None, None, f"Rename brightness/contrast profile {old_p} to {new_p}")
        return taken

    @staticmethod
    def bcProfileEdit(profiles_dict : dict, shown) -> tuple:
        """What the profile dialog's edit does to the profiles it listed.

            Params:
                profiles_dict (dict): returned from the bc_profiles dialog
                    (Series.modifyBCProfiles)
                shown (iterable): the profiles the dialog listed
            Returns:
                (set): the listed profiles whose name goes, removed or renamed
                (dict): old name : new name, for each renamed profile
                (list): (new name, source) for each profile added
        """
        gone = {name for name in shown if profiles_dict.get(name) != name}
        renamed, added = {}, []
        for new_p, old_p in profiles_dict.items():
            if old_p is None or new_p == old_p:
                continue
            if old_p in gone and old_p not in renamed:
                renamed[old_p] = new_p
            else:
                added.append((new_p, old_p))
        return gone, renamed, added

    @staticmethod
    def editedBCProfiles(profiles : dict, edit : tuple) -> dict:
        """A section's brightness/contrast profiles after the dialog's edit.

        Profiles the dialog did not list keep their names, values and order.
        A renamed profile keeps its place; a new one goes after the others,
        copied from its source, if the section has the source.

            Params:
                profiles (dict): the section's profiles
                edit (tuple): from Series.bcProfileEdit
            Returns:
                (dict): the new profiles
        """
        gone, renamed, added = edit
        edited = {}
        for name, value in profiles.items():
            if name in renamed:
                edited[renamed[name]] = value
            elif name not in gone:
                edited[name] = value
        for new_p, old_p in added:
            if old_p in profiles:
                edited[new_p] = deepcopy(profiles[old_p])
        return edited

    def takenBCProfileNames(self, profiles_dict : dict, shown, name_taken=None) -> list:
        """The names the profile dialog's edit gives that a section already has.

        The dialog checks names against the displayed section only. Every
        section file's names are read, without building each Section. If a
        name is taken, the sections whose files list other names than the
        series data get their files' profiles in the series data, as in
        Series.addBCProfile. Nothing is written.

            Params:
                profiles_dict (dict): returned from the bc_profiles dialog
                    (Series.modifyBCProfiles)
                shown (iterable): the profiles the dialog listed
                name_taken (callable): name_taken(name, keys) is True if a
                    section with these profile keys cannot take the name. By
                    default, a name is taken when it is one of the keys.
            Returns:
                (list): (section number, name) for each name a section has,
                    in section order; empty when every name is free
        """
        if name_taken is None:
            def name_taken(name, keys):
                return name in keys
        gone, renamed, added = Series.bcProfileEdit(profiles_dict, set(shown))
        created = [*renamed.values(), *(new_p for new_p, _ in added)]
        if not created:
            return []
        with self.seriesStep(
            "in the middle of changing its brightness/contrast profiles"
        ):
            on_file = dict(self.enumerateSections(
                message="Checking brightness/contrast profiles...",
                writes_after=True,
                load=Series._fileBCProfileNames,
            ))
        taken: list[tuple[int, str]] = []
        for snum, keys in on_file.items():
            kept = [key for key in keys if key not in gone]
            taken.extend((snum, name) for name in created if name_taken(name, kept))
        if taken:
            self.cacheFileBCProfiles(on_file, on_file)
        return taken

    def addBCProfile(self, name : str, source : str, series_states=None, log_event=True, name_taken=None, keep=None):
        """Add a brightness/contrast profile to every section, copied from another.

        Sections need not list the same inactive profiles, so each section
        keeps its own profiles, values and order, and gets the new one after
        them. A section that lacks the source is left as it is. Rebuilding
        every section from one section's names would drop a profile only
        other sections have.

        The caller picks the name from the series data, which a section file
        changed outside the open series does not match. So every section
        file's names are read first, and if any section already has the name,
        nothing is written and no undo state or log is added: the sections
        whose files list other names than the series data get their files'
        profiles in the series data, so the next name picked is free, and the
        sections with the name are returned.

        A section in keep also has the profiles of keep that its file lost,
        after the file's own: the name may not be one of them, and they are
        written with the new profile. A section that lacks the source then
        gets them alone.

        A section goes in the undo step once its file has the new profile. If
        a write fails before any section is written, Undo and Redo stay as
        they were.

            Params:
                name (str): the new profile
                source (str): the profile whose values each section copies
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if event should be logged
                name_taken (callable): name_taken(name, keys) is True if a
                    section with these profile keys cannot take the name. By
                    default, a name is taken when it is one of the keys.
                keep (dict): section number : the profiles the GUI holds for
                    that section, which a file changed outside the open series
                    can have lost
            Returns:
                (list): the sections that already had the name, in order;
                    empty when the profile was added
        """
        if name_taken is None:
            def name_taken(name, keys):
                return name in keys
        keep = {} if keep is None else keep

        def kept(snum, profiles):
            # the profiles, then the ones only keep has
            lost = {k: v for k, v in keep.get(snum, {}).items() if k not in profiles}
            return {**profiles, **lost} if lost else profiles

        # one series step, as in modifyBCProfiles
        with self.seriesStep(
            "in the middle of changing its brightness/contrast profiles"
        ):
            # the names alone, without building each Section
            on_file = dict(self.enumerateSections(
                message="Checking brightness/contrast profiles...",
                writes_after=True,
                load=Series._fileBCProfileNames,
            ))
            taken = [
                snum for snum, keys in on_file.items()
                if name_taken(name, [*keys, *(k for k in keep.get(snum, ()) if k not in keys)])
            ]
            if taken:
                self.cacheFileBCProfiles(on_file, on_file)
                return taken

            # A write that fails before any section is written leaves Undo and
            # Redo as they were: the series state the pass adds, which clears
            # Redo, is taken back (SeriesStates.withdrawState).
            kept_redo = None if series_states is None else series_states.keepRedo()
            try:
                for snum, section in self.enumerateSections(
                    message="Modifying brightness/contrast profiles...",
                    series_states=series_states,
                    breakable=False,
                    writes_after=log_event,
                ):
                    profiles = section.bc_profiles
                    old_profiles = kept(snum, profiles)
                    if name_taken(name, old_profiles):
                        # The file changed after the check above. Left as it is:
                        # the sections already written keep the new profile and
                        # their undo state.
                        self.data["sections"][snum]["bc_profiles"] = old_profiles.copy()
                        taken.append(snum)
                        continue
                    new_profiles = old_profiles.copy()
                    if source in old_profiles:
                        new_profiles[name] = deepcopy(old_profiles[source])
                    elif old_profiles is profiles:
                        continue
                    section.bc_profiles = new_profiles
                    try:
                        section.save()
                    finally:
                        # Section.save leaves the series data with the profiles
                        # it wrote, or puts back the ones from before a write that
                        # failed. A hook can raise after the write.
                        # bc_profiles trips none of SeriesIterator's trackers.
                        if series_states is not None and name in self.data["sections"][snum]["bc_profiles"]:
                            series_states.recordBCProfiles(snum, old_profiles, new_profiles)
            except BaseException:
                if kept_redo is not None:
                    series_states.withdrawState(kept_redo)
                raise

        if log_event:
            self.addLog(None, None, f"Create brightness/contrast profile {name} from {source}")
        return taken

    def cacheFileBCProfiles(self, snums, on_file=None):
        """Give the series data the brightness/contrast profiles these section files have.

        A section file changed outside the open series can list other profile
        names than the series data. Such a section gets its file's profiles
        in the series data, so the next name picked is free. Nothing is
        written.

            Params:
                snums (iterable): the section numbers
                on_file (dict): section number : the profile names its file
                    has, if already read (Series._fileBCProfileNames)
        """
        for snum in snums:
            keys = on_file[snum] if on_file is not None else Series._fileBCProfileNames(self, snum)
            if set(keys) != set(self.data["sections"][snum]["bc_profiles"]):
                profiles = self.loadSection(snum).bc_profiles
                self.data["sections"][snum]["bc_profiles"] = profiles.copy()

    @staticmethod
    def _fileBCProfileNames(series, snum : int) -> list:
        """The brightness/contrast profile names a section file loads with.

        Reads the file without building the Section: the profiles' keys, and
        "default" where Section.updateJSON adds it to a file with no profiles
        or with the brightness and contrast of an older version.

            Params:
                series (Series): the series
                snum (int): the section number
        """
        # a stub is filled first, as loadSection does (lazy_sections.py)
        with open(series.presentSection(snum), "rb") as f:
            data = fast_loads(f.read())
        profiles = data.get("brightness_contrast_profiles")
        names = list(profiles) if isinstance(profiles, dict) else []
        missing = "brightness_contrast_profiles" not in data
        legacy = "brightness" in data and "contrast" in data
        if "default" not in names and (missing or legacy):
            names.append("default")
        return names

    def getZValues(self):
        """Return z-coordinates for each section.

        Notes: This method is primarily for 3D use.
        
            Returns:
                (dict): section number : z-value
        """
        zvals = {}
        z = 0
        for snum in sorted(self.sections.keys()):
            t = self.data["sections"][snum]["thickness"]
            z += t
            zvals[snum] = z
        
        return zvals
    
    def createZtrace(
            self,
            obj_name : str,
            cross_sectioned : bool = True,
            z_points : list = None,
            ztrace_color : tuple[int, ...] | list[int] = (0, 0, 0),
            log_event=True
    ):
        """Create a ztrace from an existing object in the series.

        ``ztrace_color`` moves with ``Ztrace.__init__``'s ``color``, which it is
        passed straight into below. The z-tracing path in
        ``FieldWidgetMouse.ztoolRelease`` calls this with
        ``ztrace_color=self.tracing_trace.color``, and a file-loaded trace's
        color is a ``list`` -- so a ``tuple``-only annotation here would go on
        rejecting a live caller even after ``Ztrace`` itself was corrected. See
        ``Ztrace.__init__`` for why the union names its two containers rather
        than saying ``Sequence[int]``.

            Params:
                obj_name (str): the name of the object to create the ztrace from
                cross_sectioned (bool): True if one ztrace point per section, False if multiple per section
                z_points (list): points provided if creating ztrace from field
                ztrace_color (tuple[int, ...] | list[int]): color of ztrace to display in field
                log_event (bool): True if event should be logged
        """
        # A fresh list per call: a shared mutable default would let the points
        # generated for one object leak into the next from-object ztrace.
        if z_points is None:
            z_points = []

        # capture this BEFORE the from-object branch below fills z_points --
        # the alignment decision at the end must not see the mutated list
        from_object = not z_points

        if from_object:  # append name with "_zlen" if creating from obj
            ztrace_name = f"{obj_name}_zlen"
        else:  # use tracing_trace name
            ztrace_name = obj_name

        ## Remove existing ztrace with same name
        
        if ztrace_name in self.ztraces:
            del(self.ztraces[ztrace_name])
            if log_event: self.addLog(ztrace_name, None, "Updated ztrace")

        if from_object:  # generate points from already traced object if none provided

            ## If create on midpoints, make one point per section

            if cross_sectioned:

                for snum, section in self.enumerateSections(
                    message="Creating ztrace...",
                    writes_after=True,
                ):

                    if obj_name in section.contours:

                        contour = section.contours[obj_name]
                        p = (*contour.getMidpoint(), snum)
                        z_points.append(p)

            ## Otherwise, make points by trace history by section. Each trace gets
            ## its own point, ztrace points made in chronological order of trace
            ## history. (Accomodates obliquely and longitudinally sectioned objects.

            else:

                for snum, section in self.enumerateSections(
                    message="Creating ztrace...",
                    writes_after=True,
                ):

                    if obj_name in section.contours:

                        contour = section.contours[obj_name]

                        for trace in contour:
                            # get the midpoint
                            p = (*trace.getMidpoint(), snum)
                            z_points.append(p)

        self.ztraces[ztrace_name] = Ztrace(
            ztrace_name,
            ztrace_color,
            z_points
        )

        ## Assign alignement to ztrace
        if from_object:  # use obj alignment
            alignment = self.getAttr(obj_name, "alignment")
        else:  # use current alignment
            alignment = self.alignment

        self.setAttr(ztrace_name, "alignment", alignment, ztrace=True)

        ## Set modified and log event
        
        self.modified_ztraces.add(ztrace_name)

        if log_event:
            self.addLog(ztrace_name, None, "Create ztrace")

        self.modified = True
    
    def editZtraceAttributes(self, name : str, new_name : str, new_color : tuple[int, ...] | list[int], log_event=True):
        """Edit the name and color of a ztrace.

        ``new_color`` moves with ``Ztrace.__init__``'s ``color``, which it is
        assigned to below. Its one caller, ``FieldWidgetTrace``'s method of the
        same name, seeds a ``ColorButton`` with the ztrace's current color and
        reads the button back, and the button
        returns that same object untouched unless the user actually picks a new
        one -- so on a file-loaded ztrace, whose color is a ``list``, the value
        arriving here is a list. See ``Ztrace.__init__`` for why the union names
        its two containers rather than saying ``Sequence[int]``.

            Params:
                name (str): the original ztrace name
                new_name (str): the new name
                new_color (tuple[int, ...] | list[int]): the new color
                log_event (bool): True if event should be logged
        """
        # modify the ztrace data
        ztrace = self.ztraces[name]
        if new_name:
            ztrace.name = new_name
            if new_name != name:  # if renamed
                del(self.ztraces[name])
                self.ztraces[new_name] = ztrace
                # update group data
                groups = self.ztrace_groups.getObjectGroups(name)
                for g in groups:
                    self.ztrace_groups.add(g, new_name)
                self.ztrace_groups.removeObject(name)
        if new_color:
            ztrace.color = new_color
        
        self.modified = True
        self.modified_ztraces.add(name)
        self.modified_ztraces.add(new_name)
        
        if log_event:
            if new_name != name:
                self.addLog(name, None, f"Rename ztrace to {new_name}")
                self.addLog(new_name, None, f"Create ztrace from {name}")
            else:
                self.addLog(name, None, "Modify ztrace")
    
    def smoothZtraces(self, names : list, smooth : int, newztrace : bool, log_event=True):
        """Smooth a set of ztraces.
        
            Params:
                names (list): the names of the ztraces to smooth
                smooth (int): the smoothing factor
                newztrace (bool): False if ztrace should be overwritten
        """
        ## Smooth ztraces
        for name in names:

            
            
            ## Create new ztrace if requested
            if newztrace:
                
                ztrace = self.ztraces[name].copy()
                ztrace_align = self.getAttr(name, "alignment", ztrace=True)
                
                new_name = f"{ztrace.name}_smooth{smooth}"

                ztrace.name = new_name
                self.ztraces[new_name] = ztrace
                self.setAttr(new_name, "alignment", ztrace_align, ztrace=True)
                
            else:
                
                ztrace = self.ztraces[name]
                
            ztrace.smooth(self, smooth)
            
            self.modified_ztraces.add(ztrace.name)
        
            if log_event:
                self.addLog(name, None, "Smooth ztrace")

    def deleteZtraces(self, names : list, log_event=True):
        """Delete a list of ztraces:
            Params:
                names (list): the names of the ztraces
        """
        for name in names:
            del(self.ztraces[name])
            self.modified_ztraces.add(name)
            self.ztrace_groups.removeObject(name)

            if log_event:
                self.addLog(name, None, "Delete ztrace")
        
    def rename(self, new_name : str):
        """Rename the series.
        
            Params:
                new_name (str): the new name for the series
        """
        old_name = self.name
        for snum in self.sections:
            sname = self.sections[snum]
            # prefix-only, matching the on-disk renames (see renamedSeriesFile)
            self.sections[snum] = renamedSeriesFile(sname, old_name, new_name)
        self.name = new_name

    #### Series-wide trace functions ###############################################################
    
    def deleteObjects(self, obj_names : list, series_states=None) -> dict:
        """Delete object(s) from the series.

        An object with traces is deleted by the save of its last section
        (SeriesData.updateSection). One with no traces that the series still
        keeps (its sections were deleted, an import emptied it) has no
        section to save, so it is deleted here: its attributes, groups and
        host links go, and the name's next traces are a new object.

            Params:
                obj_names (list): the objects to delete
                series_states (dict): for use with GUI states
            Returns:
                (dict): group -> its visibility, for each group the delete
                    emptied and dropped (the caller rebuilds the Groups menu)
        """
        traceless = [
            name for name in obj_names
            if name not in self.data["objects"] and self._keepsObject(name)
        ]
        groups_before = set(self.object_groups.getGroupList())

        def edit(section):
            modified = False
            for obj_name in obj_names:
                if obj_name in section.contours:
                    # Iterate a COPY: removeTrace removes from the very list
                    # being walked, and walking it live skips every other
                    # trace. The skipped ones died anyway (the del below), but
                    # the columnar store never heard, and the end-of-section
                    # resync that repaired it came too late for a multi-object
                    # delete: the guard fired on the NEXT object's first
                    # removal, mid-edit, on the same section (a user's
                    # report, 2026-08-28, deleting every object on beta-3).
                    # With every trace routed through removeTrace the store
                    # keeps step by itself and no resync is needed at all.
                    for trace in list(section.contours[obj_name]):
                        section.removeTrace(trace)
                    del(section.contours[obj_name])
                    modified = True
            return modified  # deleting object will automatically be logged

        self._forEachObjectSection(
            obj_names, "Deleting object(s)...", edit, series_states,
            writes_after=bool(traceless),
        )

        for name in traceless:
            self.addLog(name, None, "Delete object")
            self.host_tree.deleteKept(name)
            self.removeObjAttrs(name)
        self.modified = True

        return self._dropEmptiedGroupViz(groups_before)

    def _keepsObject(self, name : str) -> bool:
        """True if the series keeps anything for an object name: attributes,
        a group, or host links."""
        return bool(
            name in self.obj_attrs
            or self.object_groups.getObjectGroups(name)
            or self.host_tree.keptIds(name)
        )

    def _dropEmptiedGroupViz(self, groups_before) -> dict:
        """Drop the visibility entry of each group an action emptied.

        `View` > `Groups` lists groups from these entries, so an emptied group
        kept its row. A series undo of the action gives the group back the
        value it had (SeriesState.applySeriesAttributes), and
        `emptied_group_viz` keeps it for a section undo that brings the group
        back (dropEmptiedGroups in state_manager does the same for section
        steps).

            Params:
                groups_before (iterable): the groups before the action
            Returns:
                (dict): group -> its visibility, for each entry dropped
        """
        emptied = set(groups_before) - set(self.object_groups.getGroupList())
        dropped = {
            group: self.groups_visibility.pop(group)
            for group in emptied if group in self.groups_visibility
        }
        self.emptied_group_viz.update(dropped)
        return dropped

    def copyObjectNames(self, obj_names : list) -> list:
        """The object names `copyObjects` would write its traces into.

        `copyObjects` invents its destination rather than asking for one, so the
        destination is not visible to a caller until the copy has happened.
        Split out so the lock check below, the return value, and the field can
        all name the same objects from one place.

            Params:
                obj_names (list): the objects that would be copied
            Returns:
                (list): the destination name for each, in the same order
        """
        return [f"{obj_name}_copy" for obj_name in obj_names]

    def lockedDestinations(self, names) -> list:
        """The locked objects among the names an operation would write into.

        The datatype counterpart to the field's lock checks. Those read the
        objects a selection is in now, so they cover an operation that names its
        destination. `copyObjects` and `splitObject` generate one instead, and a
        generated name can land on an object that already exists: `_copy` on a
        second copy of the same object, `_NN` on any series that already numbers
        objects that way. Neither generator looks for a free name, so the traces
        go into whatever is already there, and when that object is locked the
        operation adds traces to it. Adding traces is precisely what lock
        exists to prevent.

        Keyed on the destination name alone, so it stays inside the rule that
        locking guards quantitative data and never selection, color or
        visibility.

            Params:
                names (iterable): the object names that would receive traces
            Returns:
                (list): those that are locked, in order, without duplicates
        """
        return [
            name for name in dict.fromkeys(names)
            if self.getAttr(name, "locked")
        ]

    def copyObjects(self, obj_names: list, series_states=None, log_event=True) -> list:
        """Copy object(s) from the series

        Refuses outright if any generated destination is locked, and refuses the
        whole call rather than the offending object: one locked destination
        stops everything, which is the all-or-nothing shape the field's
        `refuseLockedTraces` and `object_function` already use, so a caller
        cannot end up with half a copy applied.

            Params:
                obj_names (list): the objects to delete
                series_states (dict): for use with GUI states
            Returns:
                (list): the names of the copies, empty if the copy was refused
        """
        copy_names = self.copyObjectNames(obj_names)

        if self.lockedDestinations(copy_names):
            return []

        if log_event:

            for obj_name in obj_names:
                self.addLog(obj_name, None, f"Create copy {obj_name}_copy")

        for snum, section in self.enumerateSections(
                message="Copying object(s)...",
                series_states=series_states,
                section_numbers=self.getObjectSections(obj_names),
                writes_after=True,
        ):

            modified = False

            for obj_name in obj_names:

                if obj_name in section.contours:

                    traces = section.contours[obj_name].getTraces()
                    copy_name = f"{obj_name}_copy"
                    
                    for trace in traces:

                        copy_trace = trace.copy()
                        copy_trace.name = copy_name
                        section.addTrace(copy_trace, log_event=False)

                    modified = True

            if modified:
                section.save()

        ## Assign object attrs to copies
        cleared = self.objects.copyObjAttrs(zip(obj_names, copy_names))

        ## The sections were recorded before the copies had hosts
        if series_states is not None:
            series_states.recordLinksMade(cleared)

        self.modified = True

        return copy_names

    def copyTracesToSections(self, traces : list, section_numbers, series_states=None, log_event=True):
        """Copy traces into multiple sections at the same field (x, y) location.

        The traces' points must be given in FIELD (not SCREEN) coordinates.
        Each target section stores the points through its own inverse
        transform, so the traces land at the identical field x-y on every
        section regardless of how each section is aligned.

        An alignment lock protects a section's transform, not its trace
        content, so traces are copied onto every chosen section regardless of
        its lock status (just as traces can be drawn on a locked section).

            Params:
                traces (list): the traces to copy, points in field coordinates
                section_numbers (iterable): the target section numbers
                series_states (dict): section number : SectionStates (GUI undo)
                log_event (bool): True if the trace creation should be logged
            Returns:
                (tuple): (list of section numbers that received the traces,
                          list of section numbers skipped because their
                          transform is not invertible)
        """
        copied_to = []
        skipped = []

        for snum, section in self.enumerateSections(
            message="Copying traces to sections...",
            series_states=series_states,
            section_numbers=section_numbers
        ):
            # obtain this section's inverse transform ONCE; a singular
            # (non-invertible) transform cannot place the trace, so skip the
            # section rather than crash or store garbage points
            try:
                inv_tform = section.tform.inverted()
            except Exception:
                skipped.append(snum)
                continue

            for trace in traces:
                new_trace = trace.copy()
                # re-project the shared field coordinates through this section's
                # own inverse transform so the trace occupies the same field x-y
                new_trace.points = [inv_tform.map(*p) for p in trace.points]
                section.addTrace(new_trace, log_event=log_event)

            section.save()
            copied_to.append(snum)

        if copied_to:
            self.modified = True

        return copied_to, skipped

    def deleteTracesFromSections(self, names, section_numbers, series_states=None):
        """Delete every trace with one of the given names from the chosen sections only.

        The twin of ``copyTracesToSections`` (fork issue #422): a trace or stamp
        misplaced on a subset of sections can be removed from just those, where
        ``deleteObjects`` would take it off every section. Only the chosen sections
        that hold one of the names are loaded, so a wide range over a large series
        costs no more than the sections that change.

        The object lock is checked by the caller (the field's ``trace_function``),
        the same as every other trace edit.

            Params:
                names (iterable): the trace (object) names to delete
                section_numbers (iterable): the sections to delete them from
                series_states (dict): section number : SectionStates (GUI undo)
            Returns:
                (tuple): (sorted list of section numbers a trace was deleted from,
                          sorted list of chosen sections that held none of the names)
        """
        names = set(names)
        chosen = set(section_numbers)
        holding = chosen & self.getObjectSections(names)
        deleted_from = []

        for snum, section in self.enumerateSections(
            message="Deleting trace(s) from sections...",
            series_states=series_states,
            section_numbers=sorted(holding)
        ):
            modified = False
            for name in names:
                if name in section.contours:
                    # a copy of the list: removeTrace edits the list being walked
                    # (see deleteObjects)
                    for trace in list(section.contours[name]):
                        section.removeTrace(trace)
                    del(section.contours[name])
                    modified = True
            if modified:
                section.save()
                deleted_from.append(snum)

        if deleted_from:
            self.modified = True

        return sorted(deleted_from), sorted(chosen - set(deleted_from))

    def deleteAllTraces(self, trace_name : str, tags : set = None, series_states=None):
        """Delete all traces with a certain name and tag set.
        
            Params:
                trace_name (str): the name of the traces to delete
                tags (set): the tags to check to delete
        """
        def edit(section):
            if trace_name not in section.contours:
                return False
            contour = section.contours[trace_name]
            to_del = []
            for trace in contour:
                if (
                    (tags is not None and trace.tags == tags) or
                    (tags is None)
                ):
                    to_del.append(trace)
            for trace in to_del:
                section.removeTrace(trace)
            return bool(to_del)

        self._forEachObjectSection(
            [trace_name], "Deleting trace(s)...", edit, series_states
        )
        self.modified = True
    
    def editObjectAttributes(
            self, 
            obj_names : list, 
            name : str = None, 
            color : tuple = None, 
            tags : set = None, 
            mode : tuple = None, 
            sections : list = None, 
            series_states=None,
            add_tags : bool = True,
            log_event=True,
            tag_choices : dict = None):
        """Edit the attributes of objects.
        
            Params:
                obj_names (list): the names of the objects to rename
                name (str): the new name for the objects
                color (tuple): the new color for the objects
                tags (set): the tags for the traces of the objects. None leaves
                    every trace's own tags untouched, as for name/color/mode.
                mode (tuple): the display mode to set for the traces
                section (list): the section numbers to modify the object on (default: all)
                series_states: the series states as store in the GUI
                add_tags (bool): True if `tags` should be added to each trace's
                    existing tags, False if it should REPLACE them. Only a
                    replacement can remove a tag, so a caller that shows the
                    user the current tags and takes back an edited set must pass
                    False. Additive is the default because a caller working on a
                    selection whose tags it never displayed cannot ask for a
                    replacement without discarding tags the user never saw.
                log_event (bool): True if event should be logged
                tag_choices (dict): the attribute dialog's pick-one answers,
                    passed through to Section.editTraceAttributes
        """
        ## Preemptively create log
        if log_event:
            for obj_name in obj_names:
                if name and obj_name != name:
                    self.addLog(obj_name, None, f"Rename object to {name}")
                    self.addLog(name, None, f"Create trace(s) from {obj_name}")
                else:
                    self.addLog(obj_name, None, "Modify object")
        
        ## A rename limited to some sections leaves each object that has
        ## traces elsewhere in place, and that object keeps its hosts and
        ## travelers (renameObjAttrs)
        kept = set()
        if name and sections is not None:
            for obj_name in obj_names:
                if self.getObjectSections([obj_name]) - set(sections):
                    kept.add(obj_name)

        ## An object renamed off its last trace loses its old name's
        ## attributes and groups when that section is saved
        ## (SeriesData.updateSection). One with no traces has no section to
        ## save, so the full rename clears the old name after the move.
        traceless = []
        if name:
            traceless = [
                obj_name for obj_name in obj_names
                if obj_name != name and obj_name not in kept
                and obj_name not in self.data["objects"]
            ]

        ## Modify object on every section
        attrs_migrated = False
        section_numbers = self.getObjectSections(obj_names)
        for snum, section in self.enumerateSections(
            message="Modifying object(s)...",
            series_states=series_states,
            section_numbers=section_numbers,
            # an object with no traces has its attrs moved after the loop
            writes_after=bool(name) and not any(
                n in self.sections for n in section_numbers
            ),
        ):

            ## Move object attrs

            ## Note why this must be done once inside the loop: the loop
            ## initiates series_state data collection, and renaming must happen
            ## after the series state collection; however, it must also happen
            ## before the object is fully deleted.
            
            if name and not attrs_migrated:
                
                for obj_name in obj_names:

                    if obj_name != name:
                        self.renameObjAttrs(
                            obj_name, name, keep_old=obj_name in kept
                        )
                        
                attrs_migrated = True
            
            if sections is not None and snum not in sections:  # None = all sections
                continue

            traces = []
            
            for obj_name in obj_names:
                
                if obj_name in section.contours:
                    traces += section.contours[obj_name].getTraces()
                    
            if traces:
                
                section.editTraceAttributes(
                    traces, name, color, tags, mode, add_tags=add_tags, log_event=False,
                    tag_choices=tag_choices,
                )
                
                ## Gather new traces
                if name:
                    traces = section.contours[name].getTraces()
                    
                else:
                    traces = []
                    for obj_name in obj_names:
                        if obj_name in section.contours:
                            traces += section.contours[obj_name].getTraces()

                section.save()

        ## Migrate attrs even if no sections were iterated (e.g. an object with
        ## no traces): the loop above does this on its first iteration, so this
        ## only fires when the loop did not run.
        if name and not attrs_migrated:
            for obj_name in obj_names:
                if obj_name != name:
                    self.renameObjAttrs(
                        obj_name, name, keep_old=obj_name in kept
                    )
            attrs_migrated = True

        for obj_name in traceless:
            self.removeObjAttrs(obj_name)

        self.modified = True

    def smoothObject(self, obj_names: list, series_states=None, log_event=True) -> list:
        """Smooth all traces belonging to an object.

        Malformed traces with too few points to smooth (e.g. "pixel dust"
        artifacts) and traces too small to survive smoothing are skipped
        rather than smoothed, and left as they were.

            Returns:
                (list): one record per skipped trace, each a dict with keys
                    "name" (object name), "section" (section number),
                    "points" (point count), "index" (the trace's position
                    within the contour on that section, used to focus the
                    field on that exact trace), "location" ((x, y) of the
                    first point, or None when the trace has no points),
                    "reason" (why it was skipped) and "match" (a
                    {"color", "points"} signature used to re-find and delete
                    the trace later). Empty when nothing was skipped.
        """

        # each object smooths with its own window (getSmoothWindow), so two
        # objects in one call can use two values
        windows = {name: self.getSmoothWindow(name) for name in obj_names}

        if log_event:

            for obj_name in obj_names:

                self.addLog(obj_name, None, f"Smooth {obj_name} traces")

        malformed = []

        for snum, section in self.enumerateSections(
                message="Smoothing traces...",
                series_states=series_states,
                section_numbers=self.getObjectSections(obj_names)
        ):

            section_modified = False
            section_start = len(malformed)

            for obj_name in obj_names:

                obj = section.contours.get(obj_name)

                if obj:

                    smoothed_any = False

                    for index, trace in enumerate(obj.traces):

                        if trace.smooth(window=windows[obj_name], spacing=0.004):

                            smoothed_any = True

                        else:

                            num_points = len(trace.points)

                            malformed.append({
                                "name": obj_name,
                                "section": snum,
                                # position within the contour, so the dialog can
                                # frame this exact trace (findTrace) on go-to
                                "index": index,
                                "points": num_points,
                                "location": (
                                    tuple(round(c, 4) for c in trace.points[0])
                                    if num_points else None
                                ),
                                # Trace.smooth only returns falsy for these two
                                # reasons, distinguishable by the point count:
                                # too few points to start with, or a trace so
                                # small that smoothing would collapse it.
                                "reason": (
                                    "Fewer than 3 points"
                                    if num_points < 3
                                    else "Too small to smooth"
                                ),
                                # signature used to re-find this exact trace at
                                # delete time (sections are reloaded fresh from
                                # disk). points are rounded to the 7 decimals
                                # save() writes, so the match survives a reload.
                                "match": {
                                    "color": trace.color,
                                    "points": [
                                        (round(x, 7), round(y, 7))
                                        for x, y in trace.points
                                    ],
                                },
                            })

                    if smoothed_any:

                        section.modified_contours.add(obj_name)
                        section_modified = True

            # counted once the section is smoothed: a skipped trace and its
            # lookalikes keep their points, so the count is the scan-time one
            self._recordLookalikes(section, malformed[section_start:])

            # only re-serialize sections that actually changed (previously every
            # section was saved, recomputing its full geometry index each time)
            if section_modified:

                # `Trace.smooth` rewrote `points` in place on traces the section
                # already holds, from outside `Section`, so no dual-write hook
                # saw it and the store still carries the unsmoothed points.
                # Without this rebuild the drifted rows survive until
                # something notices: the `section.save()` on the next line
                # rebuilds the store and writes the drift to the log, and
                # the user's next edit to one of these traces raises
                # `ColumnarDualWriteMismatch` in their face. Once per section
                # rather than once per contour: `resyncColumnarStore` rebuilds
                # the whole section's store either way, and `section_modified` is
                # true exactly when some contour set `smoothed_any`.
                section.resyncColumnarStore()

                section.save()

                self.modified = True

        return malformed

    def deleteMalformedTraces(self, records : list, series_states=None, message="Deleting malformed contours...", ambiguous : list = None) -> list:
        """Delete specific malformed traces reported by smoothObject.

        Also used by the data clean-up operations (pixel-dust / empty traces),
        which produce records with the same schema (name, section, match); pass
        a different ``message`` so the progress bar reads sensibly.

        Each record must carry the keys produced by smoothObject — in
        particular "name", "section" and "match" (a {"color", "points"}
        signature), and normally "index". Because sections are reloaded fresh
        from disk, the trace is re-found rather than held by identity: the
        trace at the recorded "index" when it still matches the signature by
        color and 7-decimal-rounded points, otherwise the one unclaimed trace
        that matches (see _resolveRecordedTraces). The index is what tells
        identical traces under one name apart; matching the signature alone
        deleted the first of them, whichever the record named. A record whose
        trace can no longer be found (e.g. it was edited or re-smoothed in the
        meantime) is skipped and left out of the returned list. So is a record
        whose index no longer fits and whose signature fits more than one
        trace: nothing is deleted for it rather than a guess.

            Params:
                records (list): malformed-contour records to delete
                series_states: the series states as stored in the GUI (undo)
                ambiguous (list): optional; receives each record skipped
                    because more than one trace could be the one it names
            Returns:
                (list): the records whose trace was found and deleted
        """
        ## Group records by section so each section is loaded and saved once
        by_section = {}
        for record in records:
            by_section.setdefault(record["section"], []).append(record)

        if not by_section:
            return []

        deleted = []
        # section_numbers: only the sections the records name. Without it a
        # single-trace delete loaded every section in the series from disk
        # (found 2026-08-28); _forEachObjectSection set the precedent.
        for snum, section in self.enumerateSections(
            message=message,
            series_states=series_states,
            section_numbers=sorted(by_section)
        ):
            section_records = by_section.get(snum, [])
            found, unsure = self._resolveRecordedTraces(
                section, section_records
            )
            if ambiguous is not None:
                ambiguous.extend(unsure)
            # remove only after every record is resolved: the recorded indexes
            # all describe the contour as it stands before this delete
            removed = set()
            for record in section_records:
                trace = found.get(id(record))
                if trace is None:
                    continue
                if id(trace) not in removed:
                    section.removeTrace(trace)
                    removed.add(id(trace))
                deleted.append(record)
            if removed:
                section.save()

        if deleted:
            self.modified = True
        return deleted

    @classmethod
    def _resolveRecordedTraces(cls, section, records : list) -> tuple:
        """Find the trace each clean-up record names on a loaded section.

        A record names its trace by position ("index") and by its color and
        points ("match"). The position decides between identical traces under
        one name, which the signature alone cannot tell apart, so the trace at
        the recorded index is used when it still matches the signature.

        Otherwise (an edit since the scan moved it, or a record with no index)
        the signature has to find it alone, and it is only trusted when it is
        unambiguous: exactly one matching trace that no other record has
        claimed. When more than one fits, the record is set aside and nothing
        is deleted for it, because deleting the wrong one of two identical
        traces is the failure this exists to prevent.

        An index that still lands on a matching trace can be stale too: with
        identical traces b0, b1 and b2, deleting b0 elsewhere puts b2 where b1
        was, and deleting an unrelated trace earlier in the contour shifts
        every index after it. So a record from a scan that counted its
        lookalikes resolves by that count instead of by index (see
        _resolveByLookalikes), counting as lookalikes only traces whose saved
        data is the same in every field. A record with no "lookalikes" keeps
        the index.

        Before any of that, a record whose scan noted the trace's id
        ("trace_id") is resolved by that id, when the section's ids are the
        ones this session saved it with (Section.trace_ids_trusted), a trace
        under its name still holds it, and it still has the content the scan
        saw. This tells identical traces apart whatever was saved in between.
        Otherwise, as when the trace was undone back or the file was changed
        outside this session, the record falls through to the rules above.

        Records that name the same target resolve together, so one trace is
        deleted once however many rows name it: the same name, index and
        signature share a trace, and a record with no index shares the trace
        of an indexed record with its name and signature.

            Returns:
                (tuple): (found, ambiguous). found maps id(record) -> trace for
                    the records that were found; ambiguous lists the records
                    set aside because more than one trace could be theirs
        """
        found = {}
        ambiguous = []
        claimed = set()
        by_target = {}
        unsure_targets = set()
        unresolved = []
        identities = {}  # name -> each trace's identity, read once
        by_id : dict = {}  # name -> {trace id: trace}, read once
        id_claimed = {}  # id(trace) -> the target that found it by id
        for record in records:
            contour = section.contours.get(record["name"])
            if not contour:
                continue
            target = cls._recordTarget(record)
            trace = cls._resolveByID(section, contour, record, by_id)
            if trace is not None:
                found[id(record)] = trace
                claimed.add(id(trace))
                id_claimed[id(trace)] = target
                by_target.setdefault(target, trace)
                continue
            if record.get("identity") is not None and \
                    record["name"] not in identities:
                identities[record["name"]] = [
                    cls._traceIdentity(t) for t in contour
                ]
            counted = cls._resolveByLookalikes(
                contour, record, identities.get(record["name"])
            )
            if counted is not None:
                outcome, trace = counted
                if outcome == "ambiguous":
                    ambiguous.append(record)
                    unsure_targets.add(target)
                elif id_claimed.get(id(trace), target) != target:
                    # another row found this trace by its id
                    ambiguous.append(record)
                    unsure_targets.add(target)
                elif outcome == "found":
                    found[id(record)] = trace
                    claimed.add(id(trace))
                    by_target.setdefault(target, trace)
                continue  # "missing": nothing left to delete
            index = target[1]
            if index is not None and 0 <= index < len(contour):
                trace = contour[index]
                if cls._traceMatchesSignature(trace, record["match"]):
                    found[id(record)] = trace
                    claimed.add(id(trace))
                    by_target.setdefault(target, trace)
                    continue
            unresolved.append((record, contour, target))

        for record, contour, target in unresolved:
            name, index, signature = target
            trace = by_target.get(target)
            if trace is None and index is None:
                trace = next(
                    (t for (n, _i, sig), t in by_target.items()
                     if n == name and sig == signature),
                    None,
                )
            if trace is not None:
                found[id(record)] = trace
                continue
            if target in unsure_targets:
                ambiguous.append(record)
                continue
            matches = [
                t for t in contour
                if id(t) not in claimed
                and cls._traceMatchesSignature(t, record["match"])
            ]
            if len(matches) == 1:
                found[id(record)] = matches[0]
                claimed.add(id(matches[0]))
                by_target[target] = matches[0]
            elif matches:
                ambiguous.append(record)
                unsure_targets.add(target)
        return found, ambiguous

    @classmethod
    def _resolveByID(cls, section, contour, record, by_id):
        """The trace holding the record's "trace_id", if its content is the same.

        The content is the record's "identity" (every saved field) when the
        scan placed it, else its "match" signature. ``by_id`` caches each
        contour's {id: trace} by name.

            Returns:
                (Trace): the trace, or None to resolve the record without its id
        """
        trace_id = record.get("trace_id")
        if not isinstance(trace_id, str) or \
                not getattr(section, "trace_ids_trusted", False):
            return None
        name = record["name"]
        if name not in by_id:
            by_id[name] = {section.traceID(t): t for t in contour}
        trace = by_id[name].get(trace_id)
        if trace is None:
            return None
        identity = record.get("identity")
        if identity is not None:
            if cls._traceIdentity(trace) != cls._freeze(identity):
                return None
        elif not cls._traceMatchesSignature(trace, record["match"]):
            return None
        return trace

    @classmethod
    def _recordTarget(cls, record) -> tuple:
        """(name, index or None, signature) naming a record's trace, hashable."""
        index = record.get("index")
        if isinstance(index, bool) or not isinstance(index, int):
            index = None
        return (record["name"], index, cls._signatureKey(record["match"]))

    @classmethod
    def _resolveByLookalikes(cls, contour, record, identities=None):
        """Resolve a record by the fully identical traces its scan counted.

        A record from a scan carries "identity" (every saved field of its
        trace), "lookalikes" (how many traces under its name had that
        identity) and "lookalike_ordinal" (its place among them, from 0). If
        the count is unchanged, the trace is the one at that place among the
        matches now, whatever its index. If the count changed and either count
        is above 1, any of them could be the one the record named, so it is set
        aside. A trace that was the only one of its kind and still is, is the
        trace. ``identities`` optionally holds each trace's identity, in
        contour order, so a batch reads each contour once.

            Returns:
                None when the record carries no count (resolve by index), or
                ("found", trace), ("ambiguous", None) or ("missing", None)
        """
        recorded = record.get("lookalikes")
        identity = record.get("identity")
        if identity is None or isinstance(recorded, bool) or \
                not isinstance(recorded, int):
            return None
        if identities is None:
            identities = [cls._traceIdentity(t) for t in contour]
        identity = cls._freeze(identity)
        matches = [t for t, i in zip(contour, identities) if i == identity]
        if not matches:
            return ("missing", None)
        if len(matches) != recorded:
            return ("ambiguous", None)
        if recorded == 1:
            return ("found", matches[0])
        ordinal = record.get("lookalike_ordinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or \
                not 0 <= ordinal < len(matches):
            return ("ambiguous", None)
        return ("found", matches[ordinal])

    @staticmethod
    def _signatureKey(match) -> tuple:
        """A record's {"color", "points"} signature as a hashable key."""
        return (
            tuple(match["color"]),
            tuple(tuple(point) for point in match["points"]),
        )

    @classmethod
    def _recordLookalikes(cls, section, records : list):
        """Record each record's trace in full, and its fully identical traces.

        Sets "identity" (every saved field of the trace but its name, from
        Trace.getList: points, color, closed, negative, hidden, fill mode and
        tags), "lookalikes" (how many traces under that name on the section
        have that identity, the record's own included), "lookalike_ordinal"
        (its place among them, from 0) and "trace_id" (the trace's id this
        session, which _resolveByID tries first). Traces that differ in anything saved
        are not lookalikes, so each is found as the only match wherever it
        moved; the place only chooses between traces whose data is the same.
        At delete time a changed count sets the record aside (see
        _resolveByLookalikes). Each contour is read once per scan.
        """
        positions = {}

        def place(name, index):
            entry = positions.get(name)
            if entry is None:
                contour = list(section.contours.get(name, []))
                identities = [cls._traceIdentity(t) for t in contour]
                by_identity = {}
                for i, identity in enumerate(identities):
                    by_identity.setdefault(identity, []).append(i)
                entry = (contour, identities, by_identity)
                positions[name] = entry
            contour, identities, by_identity = entry
            if not isinstance(index, int) or not 0 <= index < len(identities):
                return None
            identity = identities[index]
            indexes = by_identity[identity]
            return (identity, len(indexes), indexes.index(index),
                    section.traceID(contour[index]))

        for record in records:
            placed = place(record["name"], record.get("index"))
            if placed is None:
                continue
            (record["identity"],
             record["lookalikes"],
             record["lookalike_ordinal"],
             trace_id) = placed
            if trace_id is not None:
                record["trace_id"] = trace_id

    @classmethod
    def _traceIdentity(cls, trace) -> tuple:
        """Every saved field of a trace but its name, as a hashable key."""
        return cls._freeze(trace.getList(include_name=False))

    @classmethod
    def _freeze(cls, value):
        """Lists and tuples, nested, as tuples, so the value can be a key."""
        if isinstance(value, (list, tuple)):
            return tuple(cls._freeze(v) for v in value)
        return value

    @staticmethod
    def _traceMatchesSignature(trace, signature) -> bool:
        """Whether a trace matches a malformed record's signature.

        Compares color and points; points are rounded to 7 decimals (the
        precision save() writes to disk) so a signature captured before save
        still matches the trace once it is reloaded.
        """
        if trace.color != signature["color"]:
            return False
        points = trace.points
        if len(points) != len(signature["points"]):
            return False
        for (x, y), (sx, sy) in zip(points, signature["points"]):
            if round(x, 7) != sx or round(y, 7) != sy:
                return False
        return True

    @staticmethod
    def _cleanupRecord(obj_name, snum, index, trace, reason, area=None,
                       area_px=None) -> dict:
        """Build a clean-up candidate record.

        Uses the same schema smoothObject produces (so the records can be
        deleted with deleteMalformedTraces and shown in the review dialog): a
        "match" signature of color + 7-decimal-rounded points re-finds the exact
        trace after the section is reloaded from disk. An optional pixel area
        (px^2) and physical area (um^2) are carried for display in the
        pixel-dust review list.
        """
        num_points = len(trace.points)
        record = {
            "name": obj_name,
            "section": snum,
            "index": index,
            "points": num_points,
            "location": (
                tuple(round(c, 4) for c in trace.points[0])
                if num_points else None
            ),
            "reason": reason,
            "match": {
                "color": trace.color,
                "points": [
                    (round(x, 7), round(y, 7)) for x, y in trace.points
                ],
            },
        }
        if area is not None:
            record["area"] = area
        if area_px is not None:
            record["area_px"] = area_px
        return record

    @staticmethod
    def _traceArea(trace, tform) -> float:
        """Physical area (um^2) of a trace, matching the object/trace tables.

        Mirrors TraceData: map the points through the section transform, then
        run the shared traceGeometry math. Open traces have no enclosed area.
        """
        if not trace.closed or len(trace.points) < 3:
            return 0.0
        pts = tform.mapPointsArray(trace.points)
        if not len(pts):
            return 0.0
        _, area, _, _ = traceGeometry(pts, True)
        return abs(area)

    @staticmethod
    def isPixelDust(area : float, mag : float, threshold_px : float) -> bool:
        """True when an area (um^2) is at or below ``threshold_px`` pixels of
        ``mag`` um per pixel. The pixel-dust scan and the label import both
        decide by this, so an import skips exactly what the scan would find."""
        return area <= threshold_px * mag ** 2

    def findPixelDustTraces(self, threshold_px : float, include_locked=False) -> list:
        """Find tiny "pixel-dust" traces at or below an area threshold in PIXELS.

        The threshold is expressed in pixels (px^2) so "pixel dust" means
        literally "smaller than N pixels on its own image". Because a section's
        magnification (``section.mag``, um/px) sets how big a pixel is, the
        physical cutoff is derived PER SECTION: a pixel-area threshold of
        ``threshold_px`` becomes ``threshold_px * section.mag ** 2`` um^2 on that
        section. A trace's physical area (um^2, computed the same way the
        object/trace tables report it) is compared against that per-section
        cutoff, so the same px threshold adapts to each section's scale.

        A candidate is a CLOSED trace whose physical area is greater than zero
        and at or below the per-section cutoff. Zero-area / degenerate traces are
        left to findEmptyTraces so the two operations stay disjoint. Open traces
        (lines) have no enclosed area and are never pixel dust. Locked objects
        are skipped unless ``include_locked`` is True. This only scans; nothing
        is modified. Use deleteMalformedTraces to remove the chosen records.

            Params:
                threshold_px (float): the maximum area in pixels (px^2), inclusive
                include_locked (bool): True to also consider locked objects
            Returns:
                (list): candidate records (see _cleanupRecord); each carries both
                    the pixel area ("area_px") and its physical area ("area", um^2)
        """
        candidates = []
        for snum, section in self.enumerateSections(
            message="Scanning for pixel-dust traces...",
        ):
            section_start = len(candidates)
            tform = section.tform
            mag2 = section.mag ** 2  # (um/px)^2, this section's pixel scale
            for cname in section.contours:
                if not include_locked and self.getAttr(cname, "locked"):
                    continue
                for index, trace in enumerate(section.contours[cname]):
                    if not trace.closed or len(trace.points) < 3:
                        continue
                    area = self._traceArea(trace, tform)
                    if area > 0 and Series.isPixelDust(area, section.mag, threshold_px):
                        area_px = area / mag2 if mag2 else 0.0
                        candidates.append(self._cleanupRecord(
                            cname, snum, index, trace,
                            reason=(
                                f"Area {area_px:.6g} px^2 (<= {threshold_px:.6g}); "
                                f"{area:.6g} um^2"
                            ),
                            area=area,
                            area_px=area_px,
                        ))
            self._recordLookalikes(section, candidates[section_start:])
        return candidates

    def findSelfCrossingTraces(self, max_discard_ratio=0.05) -> list:
        """Find closed traces whose outline crosses itself.

        Autoseg produces these (often a one-pixel spike doubling back), and a
        crossed outline blocks the scalpel. Each candidate record carries
        ``repairable``: True when repair_self_crossing accepts it under the
        safety ratio, False when the crossing separates real loops and only
        the scissors should touch it. Locked objects are skipped, matching the
        other clean-up scans. Scans only; use repairSelfCrossingTraces to
        apply.
        """
        from PyReconstruct.modules.calc import repair_self_crossing
        from shapely.geometry import Polygon as _Polygon

        candidates = []
        for snum, section in self.enumerateSections(
            message="Scanning for self-crossing traces...",
        ):
            section_start = len(candidates)
            for cname in section.contours:
                if self.getAttr(cname, "locked"):
                    continue
                for index, trace in enumerate(section.contours[cname]):
                    if not trace.closed or len(trace.points) < 3:
                        continue
                    if _Polygon(trace.points).is_valid:
                        continue
                    repaired = repair_self_crossing(
                        trace.points, max_discard_ratio
                    )
                    record = Series._cleanupRecord(
                        cname, snum, index, trace,
                        "Outline crosses itself",
                    )
                    record["repairable"] = repaired is not None
                    candidates.append(record)
            self._recordLookalikes(section, candidates[section_start:])
        return candidates

    def repairSelfCrossingTraces(self, records : list, series_states=None,
                                 max_discard_ratio=0.05,
                                 message="Repairing self-crossing traces...",
                                 ambiguous : list = None) -> list:
        """Repair the repairable records from findSelfCrossingTraces.

        Mirrors deleteMalformedTraces: sections are reloaded and each record's
        trace is re-found the same way (_resolveRecordedTraces: its recorded
        index, and the count of traces whose saved data is the same as it in
        every field and its place among them), so the repair lands on the
        trace the record names and not on the first trace of the same color
        and points. The repair is recomputed at apply time so an edit made
        since the scan cannot be clobbered (an unmatched or no-longer-
        repairable trace is skipped and left out of the returned list). The
        repaired trace replaces the original through removeTrace/addTrace, in
        the original's place in its contour, so logs and tracking see an
        ordinary edit and undo restores the original.

            Params:
                ambiguous (list): optional; receives each record skipped
                    because more than one trace could be the one it names
        """
        from PyReconstruct.modules.calc import repair_self_crossing

        by_section = {}
        for record in records:
            if record.get("repairable"):
                by_section.setdefault(record["section"], []).append(record)
        if not by_section:
            return []

        repaired_records = []
        # section_numbers, for the same reason deleteMalformedTraces passes
        # it: a one-trace repair must not load the whole series
        for snum, section in self.enumerateSections(
            message=message,
            series_states=series_states,
            section_numbers=sorted(by_section)
        ):
            section_records = by_section.get(snum, [])
            found, unsure = self._resolveRecordedTraces(
                section, section_records
            )
            if ambiguous is not None:
                ambiguous.extend(unsure)
            # replace only after every record is resolved: the recorded
            # indexes all describe the contour as it stands before the repair
            done = {}  # id(original trace) -> repaired or not
            for record in section_records:
                trace = found.get(id(record))
                if trace is None:
                    continue
                if id(trace) not in done:
                    new_points = repair_self_crossing(
                        trace.points, max_discard_ratio
                    )
                    if new_points is not None:
                        index = section.contours[trace.name].index(trace)
                        new_trace = trace.copy()
                        new_trace.points = new_points
                        section.removeTrace(trace)
                        section.addTrace(new_trace, index=index)
                    done[id(trace)] = new_points is not None
                if done[id(trace)]:
                    repaired_records.append(record)
            if any(done.values()):
                section.save()

        if repaired_records:
            self.modified = True
        return repaired_records

    def findEmptyTraces(self, include_locked=False) -> list:
        """Find empty / degenerate traces (no meaningful geometry).

        A trace is empty when it encloses/spans nothing: no points, a closed
        trace with zero area (fewer than 3 points or fully collinear/coincident
        points), or an open trace with zero length (all points coincident).
        These are unambiguous to remove. Locked objects are skipped unless
        ``include_locked`` is True. Scans only; use deleteMalformedTraces to
        remove the chosen records.

            Params:
                include_locked (bool): True to also consider locked objects
            Returns:
                (list): candidate records (see _cleanupRecord)
        """
        candidates = []
        for snum, section in self.enumerateSections(
            message="Scanning for empty traces...",
        ):
            section_start = len(candidates)
            tform = section.tform
            for cname in section.contours:
                if not include_locked and self.getAttr(cname, "locked"):
                    continue
                for index, trace in enumerate(section.contours[cname]):
                    npts = len(trace.points)
                    if npts == 0:
                        reason = "No points"
                    elif trace.closed:
                        if self._traceArea(trace, tform) == 0:
                            reason = "Closed trace enclosing zero area"
                        else:
                            continue
                    else:
                        length, _, _, _ = traceGeometry(
                            tform.mapPointsArray(trace.points), False
                        )
                        if length == 0:
                            reason = "Open trace of zero length"
                        else:
                            continue
                    candidates.append(self._cleanupRecord(
                        cname, snum, index, trace, reason=reason,
                    ))
            self._recordLookalikes(section, candidates[section_start:])
        return candidates

    ## A pair of traces is only worth measuring an overlap ratio for if that
    ## ratio could possibly clear the threshold. _duplicatePairs proves a
    ## ceiling on the ratio from quantities it already has, and skips the pair
    ## when the ceiling falls this far below the threshold. The ceiling bounds
    ## the ratio of the true geometry; getOverlapRatio measures a rasterized
    ## approximation of it, which can read slightly high, so the ceiling is not
    ## applied at the threshold itself. Measured over the 2,465 pairs of
    ## bounding-box-overlapping differently-named traces on the densest section
    ## of a real 161,767-trace autoseg series, the rasterized ratio exceeded the
    ## ceiling by at most 0.008; 0.05 is six times that.
    _OVERLAP_CEILING_MARGIN = 0.05

    @classmethod
    def _duplicatePairs(cls, entries : list, threshold : float, mag : float = None):
        """Yield every pair of traces on a section that overlap.

        ``entries`` is one tuple per trace,
        ``(xmin, ymin, xmax, ymax, area, name, index, trace)``, where the bounds
        and area are in the trace's own untransformed coordinates (the space
        Trace.getOverlapRatio works in). Yields
        ``(entry_a, entry_b, ratio, points_match)`` per overlapping pair, ``a``
        before ``b`` in (name, index) order so the output does not depend on
        which order the section's contours were walked in.

        Duplicates can sit under one name or under two, so every trace on the
        section is compared with every other, and a dense autosegmented section
        has enough traces that measuring an overlap ratio for each of those
        pairs is not viable:
        Trace.getOverlapRatio rasterizes both polygons, which costs about 3 ms a
        pair. Two filters keep the number of ratios measured proportional to the
        number of traces rather than to its square:

          1. **An x-sorted sweep.** Entries are sorted by ``xmin``, so once a
             later entry starts to the right of where the current one ends, no
             remaining entry can touch it and the inner loop stops. Pairs whose
             bounding boxes are disjoint are therefore never even enumerated,
             and Trace.getOverlapRatio would have answered 0 for all of them.
          2. **A ceiling on the ratio, for closed pairs.** A closed pair's
             overlap ratio is an intersection-over-union of areas, so it is at
             most ``min(box_intersection, area_a, area_b) / max(area_a, area_b)``:
             the shapes cannot share more than the overlap of their bounding
             boxes, nor more than the smaller of them, and their union is at
             least the larger of them. Two traces of the same structure have
             nearly the same area and nearly the same bounding box, which puts
             that ceiling near 1; two neighboring autosegmented traces whose
             boxes merely touch put it near 0. **Open pairs are exempt**, because
             their ratio is not an area ratio at all -- see the comment at the
             ceiling itself, and Trace.getOverlapRatio.

        One limit worth naming, since the sweep decides what can be found at all:
        every bounding-box test here is slack by Trace.POINTS_MATCH_TOLERANCE
        (1e-2), which covers the point-match case exactly. An open pair is
        measured against Trace.openCurveTolerance instead, which is at most
        ``Trace.OPEN_TRACE_MATCH_MAX_PIXELS * mag``, so the two agree whenever
        ``mag`` is at or below 2e-3 series units per pixel -- and on a coarser
        section the open tolerance can exceed the slack, leaving a pair that sits
        within tolerance while its boxes miss by more than the slack unenumerated.
        Widening the sweep to cover it needs a bound over every entry, which would
        loosen the termination test for every pair on the section and give back
        the sweep's whole benefit, so it is deliberately not done. Such a pair is
        nearly disjoint and would score low anyway. (Before the tolerance was
        bounded this gap opened at an arc length of about 0.5 regardless of mag,
        which on a real series meant most of the long traces on it.)

        Point-for-point matches are settled before either filter can reach them,
        because a trace with no area at all (a straight line, say) is still a
        duplicate of an identical copy of itself, and both filters reason about
        areas. That mirrors Trace.overlaps, which also answers on points first.

        **Every bounding-box test here is slack by Trace's point-match
        tolerance**, and it has to be. Two traces can match point for point
        within that tolerance while their bounding boxes do not quite touch, so a
        strict box test throws away pairs that Trace.overlaps calls duplicates.
        That is not hypothetical: on the densest section of a real 161,767-trace
        autoseg series it is the one and only pair on the section, two two-point
        traces 0.006 apart in y. A brute-force comparison of all 833,000 pairs
        found it and a strict sweep did not.

            Params:
                entries (list): per-trace tuples, described above
                threshold (float): the overlap ratio above which two traces
                    count as duplicates, as in Trace.overlaps
                mag (float): the section's magnification, passed on to
                    Trace.getOverlapRatio, which requires it for an open pair
            Yields:
                (tuple): (entry_a, entry_b, ratio, points_match)
        """
        ## sorted by xmin so the inner loop can stop rather than run to the end
        entries = sorted(entries, key=lambda e: e[0])
        ceiling_floor = threshold - cls._OVERLAP_CEILING_MARGIN
        tol = Trace.POINTS_MATCH_TOLERANCE
        n = len(entries)
        for i in range(n):
            a = entries[i]
            axmin, aymin, axmax, aymax, aarea, aname, aindex, atrace = a
            for j in range(i + 1, n):
                b = entries[j]
                bxmin, bymin, bxmax, bymax, barea, bname, bindex, btrace = b
                if bxmin > axmax + tol:
                    break  # sorted by xmin: nothing further can reach a
                if atrace.closed != btrace.closed:
                    continue  # as in Trace.overlaps
                if aymax + tol < bymin or bymax + tol < aymin:
                    continue  # boxes overlap in x but not in y

                ## first, second: the pair in a stable order for the caller
                if (aname, aindex) <= (bname, bindex):
                    first, second = a, b
                else:
                    first, second = b, a

                if atrace.pointsMatch(btrace):
                    yield first, second, 1.0, True
                    continue

                ## the ceiling (see the docstring). Both areas zero means there
                ## is nothing to reason about, and getOverlapRatio answers 0 for
                ## that case rather than dividing by a collapsed bounding box.
                ## The box overlap is clamped at zero because the tests above are
                ## slack by the point-match tolerance, so a pair whose boxes miss
                ## each other by less than that reaches here.
                ##
                ## Only for closed pairs. The ceiling bounds an
                ## intersection-over-union of areas, which is what
                ## getOverlapRatio measures for closed traces and precisely what
                ## it does not measure for open ones: an open pair is compared
                ## curve-to-curve, and the "area" of an open trace is the sliver
                ## between the polyline and its own closing chord, a quantity
                ## with no bearing on whether the two curves coincide. Applying
                ## the ceiling to open pairs discards real duplicates before they
                ## are ever measured -- two near-straight profiles 0.28% apart in
                ## length, the reported case, ceiling at 0.63 and were dropped at
                ## a 0.95 threshold. Open pairs are filtered by the sweep and the
                ## bounding-box tests above and then measured; _openCurveRatio is
                ## several times cheaper than rasterizing, so the pairs that now
                ## reach it cost less each than the closed pairs always did.
                larger = aarea if aarea > barea else barea
                if larger > 0 and atrace.closed:
                    box_intersection = max(
                        0.0,
                        min(axmax, bxmax) - max(axmin, bxmin)
                    ) * max(
                        0.0,
                        min(aymax, bymax) - max(aymin, bymin)
                    )
                    ceiling = min(box_intersection, aarea, barea) / larger
                    if ceiling <= ceiling_floor:
                        continue

                ratio = atrace.getOverlapRatio(btrace, mag)
                if Trace.ratioIsOverlap(ratio, threshold):
                    yield first, second, ratio, False

    def findDuplicateTraces(self, threshold : float,
                            include_locked=False) -> list:
        """Find traces that duplicate each other, grouped by structure.

        One scan for both kinds of duplicate: a structure traced twice under
        one name, and a structure traced under two names, which is what two
        people tracing it produce. Every trace on a section is compared with
        every other (see _duplicatePairs), and the overlapping pairs are
        joined into groups: a structure traced three times is one group of
        three, not three pairs. The joining is transitive, so A over B and B
        over C is one group even if A and C fall just short of each other.

        This scan modifies nothing. Which name to keep is a question about the
        data, so combineDuplicateTraces only acts on a name the caller picks.
        Locked objects are skipped unless ``include_locked`` is True, matching
        findPixelDustTraces and findEmptyTraces; even then, combining never
        deletes a trace of a locked object (see combineDuplicateTraces).

        Overlap is decided as Trace.overlaps decides it: an identical point
        sequence, or an overlap ratio above ``threshold``.

            Params:
                threshold (float): the overlap ratio above which two traces
                    count as duplicates
                include_locked (bool): True to also consider locked objects
            Returns:
                (list): one dict per group, in section order: "section";
                    "members", one record per trace (see _cleanupRecord, with
                    the lookalike count of _recordLookalikes), in (name,
                    index) order; "names", the distinct object names, sorted;
                    "count", the number of traces; "ratio", the lowest overlap
                    ratio among the pairs that joined the group (1.0 for a
                    point-for-point match); and "location", the first
                    member's
        """
        groups = []
        for snum, section in self.enumerateSections(
            message="Scanning for duplicate traces...",
        ):
            tform = section.tform
            entries = []
            for cname in section.contours:
                if not include_locked and self.getAttr(cname, "locked"):
                    continue
                for index, trace in enumerate(section.contours[cname]):
                    if not trace.points:
                        continue  # nothing to compare; findEmptyTraces' business
                    xmin, ymin, xmax, ymax = trace.getBounds()
                    ## the untransformed polygon area, in the same coordinates
                    ## getOverlapRatio rasterizes, for the ceiling in
                    ## _duplicatePairs. Not the physical area: that is measured
                    ## through the section transform, below, for the traces
                    ## that end up in a group.
                    _, area, _, _ = traceGeometry(trace.points, True)
                    entries.append(
                        (xmin, ymin, xmax, ymax, abs(area), cname, index, trace)
                    )

            ## union-find over (name, index): each overlapping pair is an edge
            ## and each group is a connected component
            parent = {}

            def find(key):
                parent.setdefault(key, key)
                while parent[key] != key:
                    parent[key] = parent[parent[key]]
                    key = parent[key]
                return key

            traces = {}
            edges = []
            for first, second, ratio, _points_match in self._duplicatePairs(
                entries, threshold, section.mag
            ):
                fkey, skey = (first[5], first[6]), (second[5], second[6])
                traces[fkey], traces[skey] = first[7], second[7]
                froot, sroot = find(fkey), find(skey)
                if froot != sroot:
                    parent[sroot] = froot
                edges.append((fkey, ratio))
            if not edges:
                continue

            keys_by_root = {}
            for key in traces:
                keys_by_root.setdefault(find(key), []).append(key)
            lowest = {}
            for key, ratio in edges:
                root = find(key)
                lowest[root] = min(lowest.get(root, ratio), ratio)

            section_groups = []
            all_members = []
            for root, keys in keys_by_root.items():
                keys.sort()
                members = [
                    self._cleanupRecord(
                        name, snum, index, traces[(name, index)], reason="",
                        area=self._traceArea(traces[(name, index)], tform),
                    )
                    for name, index in keys
                ]
                all_members.extend(members)
                section_groups.append({
                    "section": snum,
                    "members": members,
                    "names": sorted({m["name"] for m in members}),
                    "count": len(members),
                    "ratio": float(lowest[root]),
                    "location": members[0]["location"],
                })
            self._recordLookalikes(section, all_members)
            section_groups.sort(
                key=lambda g: (g["members"][0]["name"], g["members"][0]["index"])
            )
            groups.extend(section_groups)

        return groups

    ## what combining a duplicates row does (combineDuplicateTraces' mode)
    COMBINE_ONE_TRACE = "one trace"  # keep one trace, delete the others
    COMBINE_RENAME_ALL = "rename all"  # rename every trace, delete none
    COMBINE_MERGED = "merged"  # one merged outline in place of the traces
    COMBINE_MERGED_KEEP = "merged, keep originals"  # the outline beside them
    COMBINE_MODES = (
        COMBINE_ONE_TRACE, COMBINE_RENAME_ALL, COMBINE_MERGED,
        COMBINE_MERGED_KEEP,
    )

    @staticmethod
    def duplicateKeptMember(members : list, keep : str):
        """The member of a duplicate group that combining under ``keep`` keeps.

        A name can hold more than one trace of the group (a structure traced
        twice under one name), so the name alone does not pick a trace. The
        one with the most points is kept, as the most detailed tracing, then
        the first in its contour.

        A name none of the members has (one typed into the list) picks from
        the whole group by the same rule, and the object name breaks a tie
        left between two contours. That member gives the trace kept its
        color, tags and points, and is renamed to ``keep``.

            Params:
                members (list): the group's member records
                keep (str): the object name chosen
            Returns:
                (dict): the member record kept, or None for a group with no
                    members
        """
        candidates = [m for m in members if m["name"] == keep] or list(members)
        if not candidates:
            return None
        return min(
            candidates, key=lambda m: (-m["points"], m["index"], m["name"])
        )

    @classmethod
    def duplicateCombinePlan(cls, group : dict, name : str,
                             mode : str = COMBINE_ONE_TRACE):
        """What combining a duplicate group under a name would change.

        Reads nothing but the group, so the list and the field layer can ask
        before the series does. The name is normalized as every object name
        is (normalizeObjectName); a name that normalizes to nothing plans
        nothing.

        With COMBINE_ONE_TRACE, one member is kept (duplicateKeptMember) and
        every other member is removed; the one kept is renamed when its name
        is not the target. With COMBINE_RENAME_ALL nothing is removed, and
        every member not already under the target is renamed. With
        COMBINE_MERGED every member is removed and one merged outline is
        added under the target, its attributes from the "donor"
        (duplicateKeptMember). COMBINE_MERGED_KEEP removes nothing and adds
        the outline beside the members, so it needs a target new to the row:
        under one of the row's own names the outline would duplicate a trace
        it was made from, and the plan is None.

            Params:
                group (dict): a group from findDuplicateTraces
                name (str): the object name the row combines under
                mode (str): one of COMBINE_MODES
            Returns:
                (dict): "target", the normalized name; "kept", the member
                    kept (None but with COMBINE_ONE_TRACE); "removed", the
                    members deleted; "renamed", the members whose traces
                    take the target name; "merged", True when a merged
                    outline is added; "donor", the member that outline takes
                    its attributes from (None unless merged). None when the
                    name is empty, the mode unknown, or the originals are
                    kept under a name the row already has.
        """
        target = normalizeObjectName(name or "")
        if not target or mode not in cls.COMBINE_MODES:
            return None
        members = group["members"]
        merged = mode in (cls.COMBINE_MERGED, cls.COMBINE_MERGED_KEEP)
        kept = donor = None
        if mode == cls.COMBINE_ONE_TRACE:
            kept = cls.duplicateKeptMember(members, target)
            removed = [m for m in members if m is not kept]
            renamed = [kept] if kept["name"] != target else []
        elif mode == cls.COMBINE_RENAME_ALL:
            removed = []
            renamed = [m for m in members if m["name"] != target]
        else:
            if mode == cls.COMBINE_MERGED_KEEP and target in group["names"]:
                return None
            donor = cls.duplicateKeptMember(members, target)
            removed = [] if mode == cls.COMBINE_MERGED_KEEP else list(members)
            renamed = []
        return {
            "target": target,
            "kept": kept,
            "removed": removed,
            "renamed": renamed,
            "merged": merged,
            "donor": donor,
        }

    @staticmethod
    def duplicatePlanChanges(plan : dict) -> bool:
        """True if carrying out a combine plan changes a trace.

        A rename-all row whose traces all have the name already changes
        nothing; every other plan deletes, renames or adds a trace.
        """
        return bool(plan["removed"] or plan["renamed"] or plan["merged"])

    def duplicateCombineLocks(self, plan : dict) -> dict:
        """The locked objects a combine plan would change, by how.

        A lock guards trace data, so a combine may not delete a trace of a
        locked object, rename one away from it, or add one to it. Keeping a
        locked trace under its own name only adds tags to it, which leaves
        its measurements as they were, so that is allowed.

            Params:
                plan (dict): from duplicateCombinePlan
            Returns:
                (dict): "delete", "rename" and "add", each a sorted list of
                    the locked object names that way; all three empty when
                    the plan may go ahead
        """
        def locked(name):
            return bool(self.getAttr(name, "locked"))

        target = plan["target"]
        return {
            "delete": sorted(
                {m["name"] for m in plan["removed"] if locked(m["name"])}
            ),
            "rename": sorted(
                {m["name"] for m in plan["renamed"] if locked(m["name"])}
            ),
            "add": (
                [target]
                if (plan["renamed"] or plan["merged"]) and locked(target)
                else []
            ),
        }

    def combineDuplicateTraces(self, choices : list,
                               mode : str = COMBINE_ONE_TRACE,
                               series_states=None, log_event=True,
                               ambiguous : list | None = None,
                               removed : list | None = None,
                               refused : list | None = None) -> list:
        """Combine each chosen duplicate group under the name chosen for it.

        Each choice is a ``(group, name)`` tuple: ``group`` from
        findDuplicateTraces and ``name`` the object name to combine under,
        one of the group's own "names" or a new one. The name is normalized
        (see duplicateCombinePlan). ``mode`` says what combining does:

          * COMBINE_ONE_TRACE: one trace survives (see duplicateKeptMember)
            and takes the tags of every other trace in the group; the others
            are deleted. The survivor is renamed when its name is not
            ``name``.
          * COMBINE_RENAME_ALL: every trace of the group is renamed to
            ``name`` and none is deleted. Each keeps its own color and tags.
          * COMBINE_MERGED: the traces are joined into one outline under
            ``name`` (see _mergedDuplicateTrace), with the tags of all of
            them and the other attributes of the plan's donor, and are
            deleted.
          * COMBINE_MERGED_KEEP: the same outline is added, and the traces
            stay as they are, under their own names. ``name`` must be new to
            the group (see duplicateCombinePlan).

        **A merge is checked before anything is deleted.** A merged-outline
        group with an open trace, positive and negative traces together, or
        no single outline within calc.grid.MERGE_UNION_TOLERANCE of the
        traces' union is left whole, and goes into ``refused`` with the
        reason. The other modes accept open traces.

        A rename goes through Section.editTraceAttributes, as a rename in the
        field does, so it is logged and the section's store sees it. The
        renamed trace moves to the end of its new contour.

        **Nothing is inferred.** A choice whose name is empty or None is
        skipped.

        **A locked object never changes here.** A group that would delete a
        trace of a locked object, rename one away from it, or add one to it
        is skipped whole (see duplicateCombineLocks). Keeping a locked trace
        under its own name is allowed: only its tags change.

        **A group is combined whole or not at all.** Sections are loaded fresh,
        so each member is re-found the way deleteMalformedTraces re-finds a
        record (see _resolveRecordedTraces). If any member of a group cannot be
        found, or more than one trace could be it, the group is left alone;
        the members set aside for the second reason go into ``ambiguous``.

        All the chosen groups are combined in one pass of enumerateSections,
        so they are one undo step. A section whose rows change nothing (every
        trace already under the name) is checked outside that pass, so a
        combine that changes nothing records no undo step and leaves the redo
        history as it was.

            Params:
                choices (list): (group, name) tuples, described above
                mode (str): one of COMBINE_MODES
                series_states (dict): optional dict of undo states for GUI
                log_event (bool): True if events should be logged
                ambiguous (list): optional; receives each member record set
                    aside because more than one trace could be it
                removed (list): optional; receives a (section, name, index)
                    tuple for each trace that left its contour, deleted or
                    renamed away, with its index in that contour before the
                    combine. A list made before the combine can shift its own
                    indexes by these.
                refused (list): optional; receives a (choice, reason) tuple
                    for each merged-outline choice left whole because its
                    traces did not merge, one of the calc.grid MERGE_*
                    reasons
            Returns:
                (list): the (group, name) tuples that were combined
        """
        plans : dict[int, list] = {}
        for choice in choices:
            group, name = choice
            plan = self.duplicateCombinePlan(group, name, mode)
            if plan is None:
                continue  # no name given: never guess which name is right
            if any(self.duplicateCombineLocks(plan).values()):
                continue  # a quantitative change to a locked object
            plans.setdefault(group["section"], []).append((choice, plan))

        ## a row on a section deleted since the scan is stale: leave it out,
        ## as the pass below would, before anything loads that section
        plans = {s: p for s, p in plans.items() if s in self.sections}
        if not plans:
            return []

        ## each merge is tried before the pass, so a section whose every
        ## merge is refused can stay out of it (see ``active`` below)
        merge_refused = {}
        for snum, section_plans in plans.items():
            merging = [(c, p) for c, p in section_plans if p["merged"]]
            if not merging:
                continue
            section = self.loadSection(snum)
            found, _unsure = self._resolveRecordedTraces(
                section, [m for c, _p in merging for m in c[0]["members"]]
            )
            for choice, plan in merging:
                members = choice[0]["members"]
                if any(id(m) not in found for m in members):
                    continue  # the pass finds it changed and leaves it
                _trace, reason = self._mergedDuplicateTrace(
                    section, [found[id(m)] for m in members],
                    found[id(plan["donor"])], plan["target"],
                )
                if reason is not None:
                    merge_refused[id(choice)] = reason

        combined = []

        def combineInSection(snum, section):
            section_plans = plans.get(snum, [])
            records = [
                member
                for choice, _plan in section_plans
                for member in choice[0]["members"]
            ]
            found, unsure = self._resolveRecordedTraces(section, records)
            if ambiguous is not None:
                ambiguous.extend(unsure)

            ## each trace's place in its contour before anything here moves
            ## it, for ``removed``
            positions = {}
            for cname in {r["name"] for r in records}:
                for i, trace in enumerate(section.contours.get(cname, [])):
                    positions[id(trace)] = i

            used = set()
            tag_changed = set()
            changed = False
            for choice, plan in section_plans:
                members = choice[0]["members"]
                if any(id(m) not in found for m in members):
                    continue  # changed since the scan: leave the group whole
                traces = [found[id(m)] for m in members]
                ids = {id(t) for t in traces}
                if len(ids) != len(traces) or ids & used:
                    continue  # two members on one trace: never guess
                used |= ids
                target = plan["target"]

                if id(choice) in merge_refused:
                    if refused is not None:
                        refused.append((choice, merge_refused[id(choice)]))
                    continue
                if plan["merged"]:
                    new_trace, reason = self._mergedDuplicateTrace(
                        section, traces, found[id(plan["donor"])], target,
                    )
                    if new_trace is None:
                        if refused is not None:
                            refused.append((choice, reason))
                        continue
                    ## the outline exists before any trace goes
                    for member in plan["removed"]:
                        trace = found[id(member)]
                        if removed is not None:
                            removed.append(
                                (snum, trace.name, positions[id(trace)])
                            )
                        section.removeTrace(trace, log_event=log_event)
                        if log_event:
                            self.addLog(
                                trace.name, snum,
                                "Combine duplicate traces "
                                f"(merged into '{target}')",
                            )
                    section.addTrace(new_trace, log_event=log_event)
                    changed = True
                    combined.append(choice)
                    continue

                to_rename = [found[id(m)] for m in plan["renamed"]]
                ## the tags the renamed traces take: their own, unless the
                ## one-trace combine renames the trace it keeps, which takes
                ## the tags of the whole group with it
                new_tags = None
                if plan["kept"] is not None:
                    kept_trace = found[id(plan["kept"])]
                    if to_rename:
                        new_tags = set(kept_trace.tags)
                    for member in plan["removed"]:
                        trace = found[id(member)]
                        if to_rename:
                            new_tags |= trace.tags
                        else:
                            kept_trace.mergeTags(trace)
                        if removed is not None:
                            removed.append(
                                (snum, trace.name, positions[id(trace)])
                            )
                        section.removeTrace(trace, log_event=log_event)
                        if log_event:
                            self.addLog(
                                trace.name, snum,
                                f"Combine duplicate traces (kept '{target}')",
                            )
                    if not to_rename:
                        tag_changed.add(kept_trace.name)
                    changed = changed or bool(plan["removed"])

                if to_rename:
                    if removed is not None:
                        removed.extend(
                            (snum, trace.name, positions[id(trace)])
                            for trace in to_rename
                        )
                    ## a rename through the section, as the field's own: the
                    ## trace is replaced by a renamed copy, which the store
                    ## and the log both see
                    section.editTraceAttributes(
                        to_rename, target, None, new_tags, None,
                        log_event=log_event,
                    )
                    changed = True
                combined.append(choice)

            if changed:
                ## mergeTags rewrote the kept traces' tags in place, outside
                ## Section: name their contours as modified so the undo state
                ## records them, and rebuild the columnar store, which no hook
                ## told about the new tags (see Section.resyncColumnarStore)
                section.modified_contours.update(tag_changed)
                section.resyncColumnarStore()
                # here, not after the pass: a series opened at a later
                # progress update closes this one, and asks to save it only
                # if it is marked modified. Before the save, which can stop
                # the pass (see Series.passWroteSection)
                self.modified = True
                section.save()


        ## a section whose rows would change nothing, or whose every merge
        ## was refused, is checked without an undo state: entering
        ## enumerateSections with series_states records one even when nothing
        ## changes, and that clears the redo history
        active = sorted(
            snum for snum, section_plans in plans.items()
            if any(
                self.duplicatePlanChanges(plan)
                and id(choice) not in merge_refused
                for choice, plan in section_plans
            )
        )
        for snum in sorted(set(plans) - set(active)):
            combineInSection(snum, self.loadSection(snum))
        if active:
            for snum, section in self.enumerateSections(
                message="Combining duplicate traces...",
                series_states=series_states,
                section_numbers=active,
            ):
                combineInSection(snum, section)

        return combined

    def _mergedDuplicateTrace(self, section : Section, traces : list,
                              donor : Trace, name : str):
        """The one outline that joins a duplicate group's traces.

        The traces are mapped through the section's transform and merged on
        the image's grid, as a merge in the field is (calc.grid
        mergeOneOutline), and the outline is mapped back. It is accepted only
        as exactly one outline within MERGE_UNION_TOLERANCE of the traces'
        true union. The new trace copies the donor's color, fill mode and
        sign, takes ``name``, and carries the tags of every trace. Nothing in
        the section changes here.

            Params:
                section (Section): the section the traces are on
                traces (list): the group's traces
                donor (Trace): the trace whose attributes the outline takes
                name (str): the outline's object name
            Returns:
                (tuple): (trace, None), the new trace not yet in the
                    section, or (None, reason) with one of the calc.grid
                    MERGE_* reasons
        """
        from PyReconstruct.modules.calc.grid import (
            MERGE_MIXED_SIGN, MERGE_OPEN, mergeOneOutline,
        )

        if any(not trace.closed for trace in traces):
            return None, MERGE_OPEN
        if len({bool(trace.negative) for trace in traces}) > 1:
            return None, MERGE_MIXED_SIGN
        tform = section.tform
        outline, reason = mergeOneOutline(
            [tform.mapPointsArray(trace.points).tolist() for trace in traces],
            section.mag,
        )
        if outline is None:
            return None, reason
        merged = donor.copy()
        merged.name = name
        merged.closed = True
        merged.points = tform.map(outline, inverted=True)
        merged.tags = set().union(*(trace.tags for trace in traces))
        return merged, None

    def editObjectRadius(self, obj_names : list, new_rad : float, series_states=None):
        """Change the radii of all traces of an object.
        
            Params:
                obj_names (list): the names of objects to modify
                new_rad (float): the new radius for the traces of the object
                series_states (dict): optional dict for GUI undo states
        """
        def edit(section):
            traces = []
            for name in obj_names:
                if name in section.contours:
                    traces += section.contours[name].getTraces()
            if not traces:
                return False
            section.editTraceRadius(traces, new_rad)
            return True

        self._forEachObjectSection(
            obj_names, "Modifying radii...", edit, series_states
        )

        self.modified = True
    
    def editObjectShape(self, obj_names : list, new_shape : list, series_states=None):
        """Change the shape of all traces of an object.
        
            Params:
                obj_names (list): the names of objects to modify
                new_shape (list): the new shape for the traces of the object
                series_states (dict): optional dict for GUI undo states
        """
        def edit(section):
            traces = []
            for name in obj_names:
                if name in section.contours:
                    traces += section.contours[name].getTraces()
            if not traces:
                return False
            section.editTraceShape(traces, new_shape)
            return True

        self._forEachObjectSection(
            obj_names, "Modifying shapes...", edit, series_states
        )

        self.modified = True
    
    def listObjects(self):
        """List all objects in a series."""

        series_data = self.data.data
        objs = list(series_data["objects"].keys())
        objs.sort()

        return objs

    def removeAllTraceTags(self, obj_names : list, series_states=None, log_event=True):
        """Remove all tags from all traces on a set of objects.
        
            Params:
                obj_names (list): a list of object names
                series_states (dict): optional dict for GUI undo states
                log_event (bool): True if event should be logged
        """
        def edit(section):
            traces = []
            for obj_name in obj_names:
                if obj_name in section.contours:
                    traces += section.contours[obj_name].getTraces()
            if not traces:
                return False
            section.editTraceAttributes(
                traces,
                name=None,
                color=None,
                tags=set(),
                mode=None, 
                log_event=False
            )
            return True

        self._forEachObjectSection(
            obj_names, "Removing trace tags...", edit, series_states,
            writes_after=log_event,
        )

        if log_event:
            for name in obj_names:
                self.addLog(name, None, "Remove all trace tags")

        self.modified = True

    def reapplyAutosegColors(self, obj_names : list, series_states=None, log_event=True):
        """Recolor objects using the CURRENT palette and seed.

        Presented to the user as "Reapply custom color palette to existing objects..." (context menus)
        and "Recolor all objects from palette..." (View menu). Renamed from
        "autoseg colors" on 2026-08-12 because the mapping below covers any
        name; the method keeps its historical name.

        Lets a user reapply today's palette (colorblind-safe default or a custom
        one) to objects imported before the palette existed -- their old colors
        were baked in at import time and never update on their own.

        Each object's color is resolved from its name: an unmodified autoseg
        name ("autoseg_<id>") recovers its label id and gets exactly the color a
        fresh import would assign; any other name falls back to a stable hash of
        the name (see ``palette_color_for_name``). The color is written through
        the same per-section ``editTraceAttributes`` path every other bulk
        attribute edit uses, so it is one undoable operation and the field/lists
        refresh correctly.

            Params:
                obj_names (list): the names of objects to recolor
                series_states (dict): optional dict for GUI undo states
                log_event (bool): True if the event should be logged
        """
        from PyReconstruct.modules.backend.autoseg.palette import (
            DEFAULT_AUTOSEG_PALETTE,
            palette_color_for_name,
        )

        ## Resolve the palette + seed once (empty override -> curated default),
        ## then the per-object color once -- these do not vary by section.
        palette = self.getOption("autoseg_color_palette") or DEFAULT_AUTOSEG_PALETTE
        color_seed = self.getOption("autoseg_color_seed") or 0
        color_map = {
            name: palette_color_for_name(name, palette, color_seed)
            for name in obj_names
        }

        def edit(section):
            modified = False
            for obj_name in obj_names:
                if obj_name in section.contours:
                    traces = section.contours[obj_name].getTraces()
                    if traces:
                        section.editTraceAttributes(
                            traces,
                            name=None,
                            color=color_map[obj_name],
                            tags=None,
                            mode=None,
                            log_event=False
                        )
                        modified = True
            return modified

        ## Touch only the sections the selected objects appear on.
        self._forEachObjectSection(
            obj_names, "Reapplying custom color palette...", edit, series_states,
            eta=True,   # the first bar with a time estimate (2026-09-14); every operation bar has one since fork #421
            writes_after=log_event,
        )

        if log_event:
            for name in obj_names:
                self.addLog(name, None, "Reapply custom color palette")

        self.modified = True

    def hideObjects(self, obj_names : list, hide=True, series_states=None, log_event=True):
        """Hide all traces of a set of objects throughout the series.
        
            Params:
                obj_names (list): the names of objects to hide
                hide (bool): True if object should be hidden
                series_states (dict): optional dict for GUI undo states
                log_event (bool): True if event should be logged
        """
        def edit(section):
            modified = False
            for name in obj_names:
                if name in section.contours:
                    contour = section.contours[name]
                    for trace in contour:
                        trace.setHidden(hide)
                        modified = True
                    section.modified_contours.add(name)
            if modified:
                # `setHidden` writes the trace in place, from outside `Section`,
                # so no dual-write hook saw it and the columnar store still
                # holds the old flag. Rebuild from the result. Not optional --
                # `Section.save()` would rebuild the store anyway and log the
                # drift, but the user's next edit to one of these traces
                # raises `ColumnarDualWriteMismatch` in their face first.
                section.resyncColumnarStore()
            return modified

        self._forEachObjectSection(
            obj_names,
            "Hiding object(s)..." if hide else "Unhiding object(s)...",
            edit,
            series_states,
            writes_after=log_event,
        )

        if log_event:
            for name in obj_names:
                event = f"{'Hide' if hide else 'Unhide'} object"
                self.addLog(name, None, event)
        
        self.modified = True

    def snapshotObjectVisibility(self, obj_names) -> dict:
        """Record the hidden flags of a set of objects, series-wide.

        Read straight out of the in-memory object index
        (``data["objects"][name].traces``, keyed by section number, each
        ``TraceData`` carrying the ``hidden`` of the trace at that index in the
        section's contour), which ``Section.save`` keeps current. So this costs
        no section loads and is cheap enough to run in front of an isolate.

        PER TRACE, not per object, because that is the only granularity the data
        has: there is no object-level ``hidden`` attribute anywhere -- the flag
        lives on ``Trace.hidden``, and ``hideObjects`` writes the same value onto
        every trace of the contour. An object-level snapshot would therefore be
        lossy for a contour whose traces were hidden individually (the trace
        menu's ``Hide selected traces`` does exactly that), and restoring it
        would unhide traces the user hid by hand.

            Params:
                obj_names (iterable): the object names to record
            Returns:
                (dict): {object name: {section number: [hidden, ...]}}, the list
                    indexed the same way the section's contour is
        """
        snapshot = {}
        for name in obj_names:
            obj_data = self.data["objects"].get(name)
            if obj_data is None:
                continue
            snapshot[name] = {
                snum: [t.hidden for t in traces]
                for snum, traces in obj_data.traces.items()
            }
        return snapshot

    def restoreObjectVisibility(self, snapshot : dict, series_states=None, log_event=True):
        """Put back the hidden flags recorded by snapshotObjectVisibility.

        Only the sections the snapshot mentions are loaded, and only contours
        whose flags actually differ are written, so a restore that changes
        nothing costs no section writes and records no per-section undo.

        Traces are matched by their index in the contour, the same way
        ``TraceData`` resolves a table row back to a trace. If a contour's length
        changed since the snapshot (traces added or deleted in between) the
        overlap is restored and the rest is left as it is: a stale index would
        otherwise hide the wrong trace.

        No lock check, deliberately. Locking guards edits and quantification,
        not visibility, so a locked object's traces are restored like any other's
        -- the same rule ``hideObjects`` and ``hideOtherObjects`` follow.

            Params:
                snapshot (dict): as returned by snapshotObjectVisibility
                series_states (dict): optional dict for GUI undo states
                log_event (bool): True if event should be logged
            Returns:
                (bool): True if any trace's hidden flag was changed
        """
        if not snapshot:
            return False

        section_numbers = set()
        for by_section in snapshot.values():
            section_numbers.update(by_section.keys())
        if not section_numbers:
            return False

        changed_any = False
        for snum, section in self.enumerateSections(
            message="Restoring visibility...",
            series_states=series_states,
            section_numbers=section_numbers,
            writes_after=log_event,
        ):
            modified = False
            for name, by_section in snapshot.items():
                flags = by_section.get(snum)
                if not flags or name not in section.contours:
                    continue
                contour = section.contours[name]
                contour_modified = False
                for i, hidden in enumerate(flags[:len(contour)]):
                    if contour[i].hidden != hidden:
                        contour[i].setHidden(hidden)
                        contour_modified = True
                if contour_modified:
                    section.modified_contours.add(name)
                    modified = True
            if modified:
                # In-place `setHidden` from outside `Section`; see hideObjects.
                section.resyncColumnarStore()
                section.save()
                changed_any = True

        if log_event and changed_any:
            for name in snapshot:
                self.addLog(name, None, "Restore previous visibility")

        if changed_any:
            self.modified = True

        return changed_any

    def hideAllTraces(self, hidden=True, series_states=None, log_event=True):
        """Hide all traces in the entire series.
        
            Params:
                hidden (bool): True if traces are to be hidden
                series_states (dict): optional dict for GUI undo states
                log_event (bool): True if event should be logged
        """
        for snum, section in self.enumerateSections(
            message="Hiding traces..." if hidden else "Unhiding traces...",
            series_states=series_states,
            writes_after=log_event,
        ):
            for trace in section.tracesAsList():
                trace.setHidden(hidden)
            for name in section.contours:
                section.modified_contours.add(name)
            # In-place `setHidden` from outside `Section`; see hideObjects.
            section.resyncColumnarStore()
            section.save()
        
        if log_event:
            self.addLog(None, None, f"{'Hide' if hidden else 'Unhide'} all traces in series")

        self.modified = True

    def importObjectGroups(self, other, regex_filters=[], group_filters=[]):
        """Import the object groups from another series.
        
            Params:
                other (Series): the other series
                regex_filters (list): the regex filters for the objects to include
        """
        self.object_groups.merge(other.object_groups, regex_filters, group_filters)
    
    def importZtraceGroups(self, other, regex_filters=[]):
        """Import the ztrace groups from another series.
        
            Params:
                other (Series): the other series
                regex_filters (list): the regex filters for the ztraces to include
        """
        self.ztrace_groups.merge(other.ztrace_groups, regex_filters)
    
    def importHostTree(self, other, regex_filters=[], restrict_to=[]):
        """Import the host tree from another series.
        
            Params:
                other (Series): the other series
                regex_filters (list): regex filters for objects
                group_filters (list): group filters for objects
        """
            
        self.host_tree.merge(other.host_tree, regex_filters, restrict_to)
    
    def importUserCols(self, other, regex_filters=[], restrict_to=[]):
        """Import user columns."""
        # import the user columns
        merged_user_columns = updateDictLists(
            self.user_columns,
            other.user_columns
        )
        if self.user_columns != merged_user_columns:
            self.user_columns = merged_user_columns

        # import the user column object attributes
        for obj_name, obj_data in other.obj_attrs.items():

            if restrict_to and obj_name not in restrict_to:
                continue
            
            if obj_name not in self.data["objects"]:
                continue

            # check regex filters
            if not passesFilters(obj_name, regex_filters):
                continue

            if "user_columns" in obj_data:
                other_uc = obj_data["user_columns"]
                if obj_name not in self.obj_attrs:
                    self.obj_attrs[obj_name] = {}
                if "user_columns" not in self.obj_attrs[obj_name]:
                    self.obj_attrs[obj_name]["user_columns"] = {}
                self_uc = self.obj_attrs[obj_name]["user_columns"]

                for name, value in other_uc.items():
                    if name not in self_uc:
                        ## if the current series has a user_column setting already, do not override it
                        ## is there a better way to handle this?
                        self_uc[name] = value
    
    def importTagSets(self, other, log_event=True):
        """Import the tag sets from another series.

        A set on both sides keeps this series' mode and gains the other's
        values; a set only on the other side is copied whole. Nothing is
        removed. See TagSets.merge.

            Params:
                other (Series): the other series
        """
        if self.tag_sets.merge(other.tag_sets) and log_event:
            self.addLog(None, None, "Import tag sets from another series")

    def addTagSet(self, name : str, mode : str, tags : list, descriptions : dict = None, log_event=True) -> bool:
        """Add a tag set to the series. False if the name is taken or unusable."""
        added = self.tag_sets.add(name, mode, tags, descriptions)
        if added and log_event:
            self.addLog(None, None, f"Add tag set {name.strip()}")
        return added

    def editTagSet(self, name : str, new_name : str = None, mode : str = None,
                   tags : list = None, descriptions : dict = None, log_event=True) -> bool:
        """Edit a tag set. Arguments left None keep their value. False if refused."""
        edited = self.tag_sets.edit(name, new_name, mode, tags, descriptions)
        if edited and log_event:
            shown = name if not new_name or new_name.strip() == name else f"{name} as {new_name.strip()}"
            self.addLog(None, None, f"Edit tag set {shown}")
        return edited

    def removeTagSet(self, name : str, log_event=True) -> bool:
        """Remove a tag set. The tags already on traces are untouched."""
        removed = self.tag_sets.remove(name)
        if removed and log_event:
            self.addLog(None, None, f"Delete tag set {name}")
        return removed

    def importObjAttrs(self, other, regex_filters=[], restrict_to=[]):
        """Import the object attributes from another series.
        
            Params:
                other (Series): the other series
                regex_filters (list): the regex filters for the objects to include
        """

        for obj_name, obj_data in other.obj_attrs.items():

            if restrict_to and obj_name not in restrict_to:
                continue
            
            if obj_name not in self.data["objects"]:
                continue

            # check regex filters
            if not passesFilters(obj_name, regex_filters):
                continue

            for attr_name, attr_value in obj_data.items():
                # skip user column data
                if attr_name == "user_columns":
                    continue
                if attr_name == "curation_by" and "curation" in obj_data:
                    continue  # imported with the status it belongs to

                if obj_name not in self.obj_attrs:
                    self.obj_attrs[obj_name] = {}
                
                if attr_name == "curation":
                    if "curation" in self.obj_attrs[obj_name]:
                        self_date = self.obj_attrs[obj_name]["curation"][-1]
                        if attr_value[-1] < self_date:
                            continue
                    self.obj_attrs[obj_name]["curation"] = attr_value
                    # The assigner follows the winning status, including a
                    # first import or a legacy status with no assigner.
                    self.obj_attrs[obj_name]["curation_by"] = obj_data.get("curation_by")
                elif attr_name not in self.obj_attrs[obj_name]:
                    self.obj_attrs[obj_name][attr_name] = attr_value
    
    def importTraces(
            self,
            other, 
            srange : tuple = None, 
            regex_filters : list = [],
            group_filters : list = [],
            threshold : float = 0.95, 
            flag_conflicts : bool = True,
            check_history : bool = True,
            import_obj_attrs : bool = True,
            keep_above : str = "self",
            keep_below : str = "",
            series_states=None,
            log_event=True):
        """Import all the traces from another series.
        
            Params:
                other (Series): the series to import from
                srange (tuple): the range of sections to include in import (exclusive; None for every section)
                regex_filters (list): regex filters for objects
                group_filters (list): group filters for objects
                threshold (float): the overlap threshold
                remove_old_overlaps (bool): True if old traces overlapping new traces should be removed
                flag_conflicts (bool): True if conflicts should be flagged
                check_history (bool): True if history should be checked
                import_obj_attrs (bool): True if object attributes should all be imported
                keep_above (str): the series that is favored for functional duplicates (above the overlap threshold; "self", "other", or "")
                keep_below (str): the series that is favored in the case of a conflict (overlap not reaching the threshold; "self", "other", or "")
                series_states (dict): optional dict of undo states for GUI
                log_event (bool): True if event should be logged
        """
        # # ensure that the two series have the same sections
        # if sorted(list(self.sections.keys())) != sorted(list(other.sections.keys())):
        #     return
        
        ## Get current date and time for tagging
        d, t = getDateTime()
        dt_str = d + "-" + t

        histories = LogSetPair(
            self.getFullHistory(),
            other.getFullHistory()
        )

        ## Supress logging for object creation.
        ##
        ## This must be restored even if the import raises: leaving it set turns
        ## off object create/delete logging for the REST OF THE SESSION, and the
        ## resulting holes in the log then corrupt the divergence detection of
        ## every later import. A crash part way through a merge is bad enough
        ## without it silently making the next merge unsafe too.
        self.data.supress_logging = True

        try:
            for snum, section in self.enumerateSections(
                message="Importing traces...",
                series_states=series_states,
                writes_after=True,
            ):
                ## Skip if section not requested or does not exist in other series
                in_srange = srange is None or snum in range(*srange)
                skip = not in_srange or snum not in other.sections

                if skip:
                    continue

                o_section = other.loadSection(snum)  # other section
                histories_param = histories if check_history else None  # skip history if checking is not requested

                section.importTraces(
                    o_section,
                    regex_filters,
                    group_filters,
                    threshold,
                    flag_conflicts,
                    histories_param,
                    keep_above,
                    keep_below,
                    dt_str
                )
        finally:
            ## Un-supress logging for object creation
            self.data.supress_logging = False

        ## Restrict object if with group filters
        restrict_to = []  # empty = no additional restrictions
        
        if group_filters:

            other_groups = other.object_groups.getGroupDict()
            
            for gf in group_filters:
                restrict_to += other_groups[gf]

        ## Import ALL object attributes
        if import_obj_attrs:
            
            self.importObjectGroups(other, regex_filters, group_filters)
            self.importHostTree(other, regex_filters, restrict_to)
            self.importObjAttrs(other, regex_filters, restrict_to)
            self.importUserCols(other, regex_filters, restrict_to)
            self.importTagSets(other)

            ## The sections were recorded before the links came in
            if series_states is not None:
                series_states.recordLinksMade()

        ## Import history
        if log_event:
            
            self.addLog(None, None, "Begin importing traces from another series")

            histories.importLogs(
                self,
                traces=True,
                ztraces=False,
                srange=srange,
                regex_filters=regex_filters
            )
            
            self.addLog(None, None, "Finish importing traces from another series")
        
        self.save()
    
    def importZtraces(self, other, regex_filters : list = [], import_attrs : bool = True, series_states=None, log_event=True):
        """Import all the ztraces from another series.
        
            Params:
                other (Series): the series to import from
                regex_filters (list): the filters for the objects to import
                import_attrs (bool): True if ztrace attrs (groups) should be imported
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if event should be logged
        """
        if series_states:
            series_states.addState()
        
        # gather the mismatched calibrations
        cal_conversions = {}
        for snum in self.sections:
            if snum not in other.sections:
                continue
            s_mag = self.data["sections"][snum]["mag"]
            o_mag = other.data["sections"][snum]["mag"]
            if abs(o_mag - s_mag) > 1e-8:
                cal_conversions[snum] = (o_mag, s_mag)

        
        for o_zname, o_ztrace in other.ztraces.items():
            if not passesFilters(o_zname, regex_filters):
                continue

            # check to ensure all sections included
            sections_check = True
            for x, y, snum in o_ztrace.points:
                if snum not in self.sections:
                    sections_check = False
                    break
            if not sections_check:
                print(f"Skipping {o_zname}: includes sections not in this series.")
                continue

            # modify the ztrace scaling if necessary
            for snum, (o_mag, s_mag) in cal_conversions.items():
                o_ztrace.magScale(snum, o_mag, s_mag)

            # do not replace existing ztraces
            if o_zname not in self.ztraces:
                self.ztraces[o_zname] = o_ztrace.copy()
            # add a new ztrace if same name but dont overlap
            elif not self.ztraces[o_zname].overlaps(o_ztrace):
                n = 1
                while (f"{o_zname}-imported-{n}") in self.ztraces:
                    n += 1
                self.ztraces[f"{o_zname}-imported-{n}"] = o_ztrace.copy()
        
        # import the group data
        if import_attrs:
            self.importZtraceGroups(other, regex_filters)
        
        if log_event:
            # import the history
            histories = LogSetPair(
                self.getFullHistory(),
                other.getFullHistory()
            )
            self.addLog(None, None, "Begin importing ztraces from another series")
            histories.importLogs(
                self,
                traces=False,
                ztraces=True,
                regex_filters=regex_filters
            )
            self.addLog(None, None, "Finish importing ztraces from another series")
        
        self.save()
    
    def importTransforms(self, other, import_as : list, series_states=None, log_event=True):
        """Import transforms from another series.
        
            Params:
                other (series): the series to import transforms from
                import_as (list): the list of (alignment to import, name for alignment in current series)
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if the event should be logged
        """
        # Which target names already exist, read before the loop. Section.save()
        # feeds section.tforms back into series.data (Series.alignments reads
        # that), so after the first save every imported name looks pre-existing
        # and the create/replace split would come out empty. Both GUI callers
        # already evaluate self.alignments to build the dialog, so reading it
        # here adds no failure mode of its own.
        existing_alignments = set(self.alignments)

        # breakable=False: this rewrites section.tforms on every section, so the
        # undo has to be all-or-nothing. A breakable series state can be
        # dissolved into per-section undos (SeriesStates.undoSection), which
        # would leave the imported alignment present on some sections and absent
        # on others -- a state the Series.alignments property rejects outright.
        for s_snum, s_section in self.enumerateSections(
            message="Importing alignments...",
            series_states=series_states,
            breakable=False,
            writes_after=True,
        ):
            if s_snum in other.sections:
                o_section = other.loadSection(s_snum)
                mags_match = abs(o_section.mag - s_section.mag) <= 1e-8
                for alignment, new_name in import_as:
                    if not mags_match:
                        o_section.tforms[alignment].magScale(o_section.mag, s_section.mag)
                    s_section.setAlignmentTransform(
                        new_name, o_section.tforms[alignment].copy()
                    )
            else:  # write blank if section not in other series
                for alignment, new_name in import_as:
                    s_section.setAlignmentTransform(new_name, Transform.identity())
            s_section.save()

        # Logged after the loop, not before: enumerateSections can raise partway
        # through (a section that will not load), and a log line claiming an
        # import that did not finish is worse than no line at all.
        if log_event:
            # Target names, not source names. The log describes this series, and
            # a source name the user renamed on the way in names an alignment
            # that does not exist here. The two are the same name on every
            # import that does not rename, which is the common case.
            created = [new_name for _, new_name in import_as
                       if new_name not in existing_alignments]
            replaced = [new_name for _, new_name in import_as
                        if new_name in existing_alignments]
            if created:
                created_str = " ".join(created)
                self.addLog(None, None, f"Import alignments {created_str} from another series")
            if replaced:
                replaced_str = " ".join(replaced)
                self.addLog(None, None, f"Update alignments {replaced_str} from another series")

        self.save()
    
    def importBC(self, other, import_as : list, log_event=True):
        """Import brightness/contrast profiles from another series.
        
            Params:
                other (series): the series to import transforms from
                import_as (list): the list of (profile to import, name for profile in current series)
                log_event (bool): True if the event should be logged
        """
        for s_snum, s_section in self.enumerateSections(
            message="Importing brightness/contrast profiles...",
            writes_after=True,
        ):
            if s_snum in other.sections:
                o_section = other.loadSection(s_snum)
                for profile, new_name in import_as:
                    s_section.bc_profiles[new_name] = o_section.bc_profiles[profile].copy()
            else:  # write blank b/c if section not in other series
                for profile, new_name in import_as:
                    s_section.bc_profiles[new_name] = (0, 0)
            s_section.save()

        if log_event:
            profiles_str = " ".join(p[0] for p in import_as)
            self.addLog(None, None, f"Import brightness-contrast profiles {profiles_str} from another series")

        self.save()
    
    def importPalettes(self, other, import_as, log_event=True):
        """Import the palettes from another series.
        
            Params:
                other (Series): the series to import from
                import_as (list): the list of (palette to import, name for palette in current series)
                log_event (bool): True if event should be logged
        """
        for palette, new_name in import_as:
            # own copies of the other series' buttons, so nothing is shared
            # with it, and object defaults cleaned to this series' columns
            trace_list = []
            for trace in other.palette_traces[palette]:
                copied = trace.copy()
                copied.obj_defaults = self.cleanObjDefaults(copied.obj_defaults)
                trace_list.append(copied)
            self.palette_traces[new_name] = trace_list
            self.forgetPaletteToken(new_name)
        
        if log_event:
            palettes_str = " ".join(p[0] for p in import_as)
            self.addLog(None, None, f"Import palettes {palettes_str} from another series")
        
        # an imported palette may be shorter than the selected button number
        self.clampPaletteIndex()
        self.save()
    
    def importFlags(self, other, srange, series_states=None, log_event=True):
        """Import flags from another series.
        
            Params:
                other (Series): the series to import from
                srange (tuple): the range of sections to import from
                series_states (SeriesStates): the series undo states from the GUI
                log_event (bool): True if event should be logged
        """
        for snum, section in self.enumerateSections(
            message="Importing flags...",
            series_states=series_states,
            writes_after=log_event,
        ):
            if snum not in other.sections:  # skip if section does not exist in other series
                continue
            if snum not in range(*srange):  # skip if not in requested section range
                continue

            new_flag_pool = section.flags.copy()
            o_section = other.loadSection(snum)  # sending section
            mags_match = abs(o_section.mag - section.mag) <= 1e-8

            for o_flag in o_section.flags:
                # adjust the flag to match magnification if necessary
                if not mags_match:
                    o_flag.magScale(o_section.mag, section.mag)
                eq_found = False
                for s_flag in section.flags:
                    if s_flag.equals(o_flag):
                        eq_found = True
                        # if two of the same found, use one with more comments
                        # otherwise, just keep the self flag
                        slen = len(s_flag.comments)
                        olen = len(o_flag.comments)
                        if olen > slen:
                            new_flag_pool.append(o_flag)
                            new_flag_pool.remove(s_flag)
                            section.flags_modified = True
                        break
                if not eq_found:
                    new_flag_pool.append(o_flag)
                    section.flags_modified = True

            if section.flags_modified:
                section.flags = new_flag_pool
                section.save()
        
        if log_event:
            self.addLog(None, None, "Import flags from another series")

    @staticmethod
    def getDefaultPaletteTraces() -> list:
        """Return the default palette trace list.
        
            Returns:
                (list): the list of the default palette traces
        """
        # two rows of the same ten shapes, each button its own trace: a
        # button edit changes its trace in place, so a list repeated with
        # `* 2` made buttons 0-9 and 10-19 the same objects, and editing one
        # changed its pair. deepcopy, so no trace shares its color or fill
        # list with the other row or with default_traces.
        return [
            Trace.fromList(deepcopy(l))
            for _ in range(2)
            for l in default_traces
        ]
    
    def getRecentSegGroup(self) -> str:
        """Return the most recent segmentation group name.
        
            Returns:
                (str): the name of the most recent segmentation group
        """
        g = None
        for group in self.object_groups.getGroupList():
            if group.startswith("seg_") and (
                g is None or group > g
            ):
                g = group
        return g
    
    def logTransformChange(self, snum : int, alignment : Optional[str] = None):
        """Log a change to one section's transform, naming the alignment.

            Params:
                snum (int): the section whose transform changed
                alignment (str): the alignment changed; the current one if
                    not given
        """
        alignment = alignment or self.alignment
        self.addLog(None, snum, f"Modify transform (alignment {alignment})")

    def addLog(self, obj_name : Optional[str], snum : Optional[int], event : str):
        """Add a log to the log set.

            Params:
                obj_name (str): the name of the modified object, or None when
                    the event is on no single object
                snum (int): the section number of the event, or None for
                    an event on the whole series
                event (str): the description of the event
        """
        self.log_set.addLog(self.user, obj_name, snum, event)

        # update the user data
        if obj_name:
            self.setAttr(obj_name, "last_user", self.user)
            self.editors.add(self.user)
    
    def getFullHistory(self, skip_corrupt : bool = False) -> LogSet:
        """Get all the logs for the series.

            Params:
                skip_corrupt (bool): True to drop the rows that will not parse
                    and keep the rest (the dropped rows land in the returned
                    set's skipped_rows); False, the default, to raise on the
                    first one. LogSet.fromList says which a caller wants.
            Returns:
                (LogSet): the object containing the full history
        """
        csv_fp = os.path.join(self.hidden_dir, "existing_log.csv")
        with open(csv_fp, "r", encoding="utf-8", errors=LOG_READ_ERRORS) as f:
            log_list = f.readlines()[1:]
        full_hist = LogSet.fromList(log_list, skip_corrupt=skip_corrupt)
        for log in self.log_set.all_logs:
            full_hist.addExistingLog(log)
        
        return full_hist

    def setCuration(self, names : list, cr_status : str, assign_to : str = ""):
        """Set the curation status for a set of objects.

        The status itself stays the historical 3-tuple
        ``(curated, user, date)`` -- three call sites and every shipped build
        strict-unpack it, so its shape is load-bearing. WHO SET the status is
        recorded beside it under the ``curation_by`` attribute, which older
        builds simply never read. The assigner needs no parameter: it is this
        series' user, the same identity every log line already carries, which
        is also what lets updateCurationFromHistory restore it from the log
        author for series rebuilt from history.

            Params:
                names (list): the object names to mark as curated
                cr_status(str): the curation state to set
                assign_to (str): the user to assign to if Needs Curation
        """
        for name in names:
            if cr_status == "":
                self.setAttr(name, "curation", None)
                self.setAttr(name, "curation_by", None)
                self.log_set.removeCuration(name)
            elif cr_status == "Needs curation":
                self.setAttr(name, "curation", (False, assign_to, getDateTime()[0]))
                self.setAttr(name, "curation_by", self.user)
                # record the assignee in the log event so that
                # updateCurationFromHistory can restore it (older logs carry
                # the bare event and restore with no assignee)
                if assign_to:
                    event = f"Mark as needs curation (assigned to {assign_to})"
                else:
                    event = "Mark as needs curation"
                self.addLog(name, None, event)
            elif cr_status == "Curated":
                self.setAttr(name, "curation", (True, self.user, getDateTime()[0]))
                self.setAttr(name, "curation_by", self.user)
                self.addLog(name, None, "Mark as curated")
    
    def reorderUnsettled(self) -> bool:
        """True while an operation of this series runs (until
        saveAfterRenumbering removes its record), once one stopped and left
        its record, and while its working folder holds a reorder's record.

        The record goes on disk before the first rename, and only
        saveAfterRenumbering removes it, once the caller is done with the
        new numbers (the Section list, once the field has them). A section
        number in the folder can hold another section's file until then, so
        every write of the series is refused (refuseUnsettledWrite), whatever
        step a signal stops. A series with neither looks the record up on
        disk (one lookup, no read), so every series open on the folder sees
        it, and a lookup that fails counts as a record.
        """
        return self._unsettledState() is not None

    def _unsettledState(self) -> Optional[_Unsettled]:
        """Why the series is unsettled (reorderUnsettled), or None."""
        if self._reorder_unsettled is not None:
            return self._reorder_unsettled
        if self._operation is not None:
            return _running(self._operation.label)
        if not self.hidden_dir:
            return None
        try:
            os.lstat(os.path.join(self.hidden_dir, REORDER_RECORD))
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as e:
            return _Unsettled(
                _EITHER_LABEL, [],
                f"PyReconstruct could not check the working folder for {REORDER_RECORD}: {e}",
            )
        return _Unsettled(
            _recordLabel(self.hidden_dir), [],
            f"The working folder still holds {REORDER_RECORD}.",
        )

    def reorderStoppedText(self) -> tuple:
        """The title and text of the notice that closes an unsettled series
        (MainWindow.closeUnsettledSeries)."""
        op = self._operation
        if self._reorder_unsettled is None and op is not None and op.record is not None:
            # stopped before the caller was done: the files of its record
            unsettled = _Unsettled(op.label, [f.describe(self.hidden_dir) for f in op.record.files])
        else:
            unsettled = self._unsettledState() or _Unsettled(
                _EITHER_LABEL, [], f"The working folder still holds {REORDER_RECORD}."
            )
        return (
            f"{unsettled.label} stopped",
            unsettledStopText(unsettled, self.jser_fp, self.hidden_dir),
        )

    def refuseUnsettledWrite(self, fp : str, what : str = "Save"):
        """Raise SeriesSaveError if the series is unsettled (reorderUnsettled).

        The first check of every write of the series: Section.save and
        Series.save (the field, a section switch and Save's own flush), Save,
        backup, export and the store (saveJser, saveToStore), Save As and move
        (_moveTo), and Reorder sections, Insert section and Delete sections.

            Params:
                fp (str): what the write would have written
                what (str): the write, in the user's terms
        """
        unsettled = self._unsettledState()
        if unsettled is None:
            return
        if unsettled.unconfirmed:
            why = (
                f"{unsettled.label} stopped earlier and these sections are not "
                f"confirmed under their own numbers: {', '.join(unsettled.unconfirmed)}."
            )
        elif unsettled.running:
            why = f"{unsettled.label} has not finished."
        else:
            why = f"{unsettled.label} stopped earlier. {unsettled.explain()}"
        raise SeriesSaveError(f"{what} skipped. {why} Nothing was written to {fp}.")

    def reorderSections(self, d : dict = None, log_event=True, save=True):
        """Reorder the sections.

        Each section file that changes number moves to a temporary name, then
        to its new number. Before the first rename, the working folder gets a
        record of every section file (_recordMoves); if it cannot be written,
        no file moves. From then until saveAfterRenumbering removes the record
        the series is unsettled (reorderUnsettled): every write of it is
        refused. If a rename fails or is interrupted, _settle puts back every
        file a lookup locates, and the error says so when every one is back.
        A stop after the last rename is not settled in place. When it cannot
        confirm that every file is back, the series stays unsettled, and the
        next open settles the folder again.

            Params:
                d (dict): old_snum : new_snum for every section
                log_event (bool): True if event should be logged
                save (bool): remove the record and write the series file
                    afterward (saveAfterRenumbering). A caller with more to
                    update after the renumbering (Insert section, the Section
                    list's field) passes False and calls saveAfterRenumbering()
                    once it is done: until then the record stays, so a stop
                    before that update is done leaves the series unsettled.
            Returns:
                (dict): the old_snum : new_snum map that was applied
        """
        self.refuseUnsettledWrite(self.hidden_dir, "Reorder sections")
        return self._reorderSections(d, log_event, save)

    def _reorderSections(self, d : Optional[dict], log_event : bool, save : bool, inserted : Optional[int] = None, created : Optional[tuple] = None) -> dict:
        """reorderSections; `inserted` is the number Insert section gave its
        new section, in the operation it began before it wrote that file, and
        `created` what Section.new returned for that file."""
        label = "Reorder sections" if inserted is None else "Insert section"
        if not d:
            d = dict(tuple((snum, i) for i, snum in enumerate(sorted(self.sections))))

        # Check the whole map before any file moves. A map that skips a
        # section would drop it from the index, and two sections sent to one
        # number would rename one file over the other.
        if set(d) != set(self.sections):
            raise ValueError(
                f"reorder map must name every section: {sorted(self.sections)}"
            )
        if len(set(d.values())) != len(d):
            raise ValueError("reorder map sends two sections to one number")

        # Remap the z-trace points first, so nothing can raise once files
        # move. A point on a section the series no longer has (an older
        # release could save one after a failed delete) is dropped, as
        # deleteSections drops the points on the sections it removes.
        ztrace_points = {
            name: [(pt[0], pt[1], d[pt[2]]) for pt in ztrace.points if pt[2] in d]
            for name, ztrace in self.ztraces.items()
        }
        sections = {snum: f"{self.name}.{snum}" for snum in sorted(d.values())}

        # a stub names its section's number: filled before it is renamed
        for old_snum, new_snum in d.items():
            if old_snum != new_snum:
                self.presentSection(old_snum)

        from .section_read_ahead import READ_AHEAD
        READ_AHEAD.stop()

        # The guard is on from here: while the operation lasts (_Operation),
        # and while a record it leaves is on disk. A signal between any two
        # steps leaves every write refused while a record is in the folder.
        owner = self._operation is None
        record = None
        try:
            # inside the try: a signal before it leaves no operation and
            # nothing done, one after it is handled below
            if owner:
                self._beginOperation(label)
            record = self._recordMoves(d, inserted, label, created)
            if record is not None:
                self._moveFiles(record, label)

            # every rename returned: the z-traces, the index and the current
            # section. The record stays until saveAfterRenumbering.
            for name, pts in ztrace_points.items():
                self.ztraces[name].points = pts
            self.sections = sections
            # each object's traces keep their id under the new numbers
            self.data.object_ids.renumber(d)
            self.current_section = d[self.current_section]
        except BaseException as exc:
            # an operation that never began changed nothing of this series
            if self._operation is not None and self._reorder_unsettled is None:
                self._reorder_unsettled = self._leftUnsettled(label, record)
                if self._reorder_unsettled is not None:
                    exc.add_note(
                        f"{label} could not confirm that every section file is "
                        f"back under its own number. {self._reorder_unsettled.explain()}"
                    )
            if owner:
                self._endOperation()
            raise
        if owner and record is None:
            # no file moved: nothing to remove
            self._endOperation()

        if log_event:
            self.addLog(None, None, label)

        if save:
            self.saveAfterRenumbering()
        return d

    def _leftUnsettled(self, label : str, record : Optional[_ReorderRecord]) -> Optional[_Unsettled]:
        """What a reorder that stopped between its steps leaves: unsettled
        while the working folder holds a record, or a lookup cannot tell,
        otherwise settled. A stop after the last rename is not put back in
        place: the next open settles the folder back to the numbers the
        series file has."""
        folder = self.hidden_dir
        if _taken(os.path.join(folder, REORDER_RECORD)) is False:
            return None
        if record is None:
            return _Unsettled(label, [], f"The working folder still holds {REORDER_RECORD}.")
        return _Unsettled(label, [f.describe(folder) for f in record.files])

    def _recordMoves(self, d : dict, inserted : Optional[int], label : str, created : Optional[tuple] = None) -> Optional[_ReorderRecord]:
        """Check every section file, and write the record.

        A file moves when its name changes: one already under its new number
        stays where it is, and the record keeps a lookup of it too. Nothing
        moves unless every file of the index is where the index says, and no
        temporary name, no new number that no file of the index has, nor the
        record's name, is taken: a file under a temporary name can be the
        only copy of a section, and one under a new number is not the
        series' own. Insert section's new file must still be the one it
        created, with the bytes it wrote (`created`, _isCreated): the record's
        lookup of it is the one checked against them.

            Returns:
                (_ReorderRecord): the record written; None if no file moves
            Raises:
                FileNotFoundError, FileExistsError, OSError: nothing moved
        """
        moving = {
            old: new for old, new in d.items()
            if self.sections[old] != f"{self.name}.{new}"
        }
        if not moving:
            return None
        folder = self.hidden_dir
        found = {}
        missing = []
        unchecked = []
        for old in d:
            try:
                found[old] = _lookup(os.lstat(os.path.join(folder, self.sections[old])))
            except FileNotFoundError:
                missing.append(self.sections[old])
            except OSError as e:
                unchecked.append(f"{self.sections[old]} ({e.strerror or e})")
        if missing:
            raise FileNotFoundError(
                f"{label} changed no files; these section files are "
                f"missing: {', '.join(missing)}"
            )
        if unchecked:
            raise OSError(
                f"{label} changed no files; these section files could not be "
                f"checked: {', '.join(unchecked)}"
            )
        if inserted is not None and not _isCreated(
            os.path.join(folder, self.sections[inserted]), created, found[inserted]
        ):
            raise FileExistsError(
                f"{label} changed no files; {self.sections[inserted]} in the "
                "series folder is not the file it wrote"
            )
        index_names = set(self.sections.values())
        names = [f"{self.name}.{new}.temp" for new in moving.values()] + [
            f"{self.name}.{new}" for new in moving.values()
            if f"{self.name}.{new}" not in index_names
        ] + [REORDER_RECORD]
        held = {n: _taken(os.path.join(folder, n)) for n in names}
        taken = [n for n in names if held[n]]
        if taken:
            raise FileExistsError(
                f"{label} changed no files; these names are already in "
                f"the series folder: {', '.join(taken)}"
            )
        unknown = [n for n in names if held[n] is None]
        if unknown:
            raise OSError(
                f"{label} changed no files; these names in the series folder "
                f"could not be checked: {', '.join(unknown)}"
            )
        record = _ReorderRecord(
            "reorder" if inserted is None else "insert",
            [
                _MovedFile(
                    old,
                    (self.sections[old], f"{self.name}.{new}.temp", f"{self.name}.{new}"),
                    found[old],
                    old == inserted,
                )
                for old, new in moving.items()
            ],
            [
                _KeptFile(old, self.sections[old], found[old])
                for old in d if old not in moving
            ],
        )
        try:
            _atomicWrite(os.path.join(folder, REORDER_RECORD), record.dumps())
        except BaseException as e:
            # nothing has moved: settled again once no record is left
            self._reorder_unsettled = self._removeRecord(label)
            if isinstance(e, Exception):
                raise OSError(
                    f"{label} changed no files. PyReconstruct could not write its "
                    f"record of the section numbers to the working folder: {e}"
                ) from e
            raise
        if self._operation is not None:
            self._operation.record = record
        return record

    def _moveFiles(self, record : _ReorderRecord, label : str):
        """Rename the record's files: each to its temporary name, then each to
        its new number, never over a file (_renameNoReplace). If anything
        raises, _settle puts back what it can locate, the guard says what is
        left, and the error is raised."""
        folder = self.hidden_dir
        moves = [(f.own, f.temp) for f in record.files] + [(f.temp, f.new) for f in record.files]
        started = False
        try:
            for src, dst in moves:
                # never rename onto a file, nor onto a name a lookup cannot
                # check: its lookup error is raised
                try:
                    os.lstat(os.path.join(folder, dst))
                except FileNotFoundError:
                    pass
                else:
                    raise FileExistsError(
                        f"{label} stopped: {dst} is already in the series folder"
                    )
                started = True
                try:
                    _renameNoReplace(os.path.join(folder, src), os.path.join(folder, dst))
                except FileExistsError as e:
                    raise FileExistsError(
                        f"{label} stopped: {dst} is already in the series folder"
                    ) from e
        except BaseException as exc:
            if not started:
                # no rename ran: every file is where it was
                unsettled = self._removeRecord(label)
            else:
                try:
                    unsettled = _settle(folder, record)
                except Exception:
                    unsettled = _Unsettled(label, [f.describe(folder) for f in record.files])
            self._reorder_unsettled = unsettled
            if unsettled is None:
                # Insert section says what became of its new file itself,
                # once it has looked (insertSection)
                exc.add_note(
                    f"{label} changed nothing. Every section file is back "
                    "under its own number."
                )
            elif unsettled.unconfirmed:
                exc.add_note(
                    f"{label} could not confirm that every section file is back "
                    f"under its own number. {unsettled.explain()}"
                )
            else:
                exc.add_note(f"{label} stopped. {unsettled.explain()}")
            raise

    def _beginOperation(self, label : str):
        """Begin an operation (_Operation): lock the working folder for it.

            Raises:
                BlockingIOError: another series or process holds the lock;
                    nothing changed
                OSError: the lock could not be taken; nothing changed
        """
        try:
            lock = _FolderLock.take(self.hidden_dir)
        except BlockingIOError as e:
            raise BlockingIOError(f"{label} changed no files. {_IN_USE}") from e
        except OSError as e:
            raise OSError(
                f"{label} changed no files. PyReconstruct could not lock the "
                f"working folder for it: {e}"
            ) from e
        self._operation = _Operation(label, lock)

    def _endOperation(self):
        """End this series' operation, if any, and let go of the folder's
        lock. Whatever it left on disk stays, for an open to settle."""
        op, self._operation = self._operation, None
        if op is not None:
            op.lock.release()

    def _removeRecord(self, label : str) -> Optional[_Unsettled]:
        """Remove the record from the working folder. None once it is gone."""
        try:
            os.remove(os.path.join(self.hidden_dir, REORDER_RECORD))
        except FileNotFoundError:
            pass
        except OSError as e:
            return _Unsettled(
                label, [],
                f"PyReconstruct could not remove {REORDER_RECORD} from the working folder: {e}",
            )
        return None

    def saveAfterRenumbering(self):
        """Write the series file after the section files changed.

        The working folder is what a crash leaves to recover: its section files
        changed at once, so the series file is written now too, and its
        z-traces match the sections that are there. A failure here does not
        undo the change that succeeded: save() has already shown "Save failed",
        and the next Save writes the series file again.

        A delete can take the current section with it. The file then names the
        first section left, the one the Section list moves to next, while
        current_section itself stays as it was until the caller moves the field
        off the deleted section.

        After Reorder sections or Insert section, its record is removed first,
        and the operation ends (_endOperation): the caller is done with the
        new numbers. Only the series whose operation wrote the record removes
        it, and only while it still holds the folder's lock. If it no longer
        does, or the record cannot be removed, the series stays unsettled and
        an OSError says so. A stop before the record is gone leaves the
        operation as it was, so this can be called again. A record left by a
        stopped operation, or by another series, stays.
        """
        if self.closed:
            # an operation it ran ended when it closed, and its record stays
            self.refuseClosedWrite(self.filepath)
        op = self._operation
        if op is not None:
            if op.record is not None and not op.lock.holds():
                self._reorder_unsettled = _Unsettled(
                    op.label, [],
                    "PyReconstruct could not confirm that this series still "
                    f"had its working folder to itself, so {REORDER_RECORD} "
                    "stays there.",
                )
                self._endOperation()
                raise OSError(self._reorder_unsettled.problem)
            try:
                unsettled = None
                if op.record is not None:
                    unsettled = self._removeRecord(op.label)
                if unsettled is None:
                    self._endOperation()
            except BaseException:
                # a stop as the record goes: the operation is over once the
                # record is gone, and goes on while it is there
                record = os.path.join(self.hidden_dir, REORDER_RECORD)
                if self._operation is op and (op.record is None or _taken(record) is False):
                    self._endOperation()
                raise
            if unsettled is not None:
                self._reorder_unsettled = unsettled
                self._endOperation()
                raise OSError(unsettled.problem)
        current = self.current_section
        if current not in self.sections:
            self.current_section = min(self.sections)
        try:
            self.save()
        except OSError:
            pass
        finally:
            self.current_section = current

    def insertSection(self, index : int, src : str, mag : float, thickness : float, log_event=True, save=True):
        """Create a new section.

        The series is unsettled (reorderUnsettled) from before the new
        section's file is written until the reorder that makes room for it is
        done. The file is written only where no file is, under a name that
        does not end in a section number (`<series>.<next number>.insert`), so
        no open takes it for a section, and the reorder moves it to `index`
        with the files it renumbers (see reorderSections). If that stops, the
        new file is removed: before the reorder's record is written, here,
        only if a lookup shows the very file this insert created, with the
        bytes it wrote; after, by _settle, only where a lookup locates it. A
        file this insert did not create is never removed.

            Params:
                index (int): the index of the new section
                src (str): the path to the image for the new section
                mag (float): the mag of the new section
                thickness (float): the thickness of the new section
                log_event (bool): True if event should be logged
                save (bool): write the series file afterward (see
                    reorderSections)
            Returns:
                (dict): the old_snum : new_snum map for the sections that were
                    already in the series
        """
        self.refuseUnsettledWrite(self.hidden_dir, "Insert section")
        if index < 0:
            raise ValueError(f"Section number cannot be negative: {index}")

        # create the new section object
        max_snum = max(self.sections.keys()) + 1
        new_name = f"{self.name}.{max_snum}"
        provisional_name = new_name + _INSERTED_ENDING
        new_fp = os.path.join(self.hidden_dir, provisional_name)
        # the device and inode number of the file this insert created, and
        # the bytes it wrote, as Section.new returns them: set only once that
        # file exists, and never read back from the folder
        created = None
        try:
            # the operation begins before the new file exists (see
            # _reorderSections): the folder's lock, and the guard
            self._beginOperation("Insert section")
            for name in (new_name, provisional_name):
                held = _taken(os.path.join(self.hidden_dir, name))
                if held is None:
                    raise OSError(
                        f"Insert section changed no files; {name} in the series "
                        "folder could not be checked"
                    )
                if held:
                    raise FileExistsError(
                        f"Insert section changed no files; {name} is already in "
                        "the series folder"
                    )
            # written only where no file is (exclusive)
            created = Section.new(
                self.name,
                max_snum,
                src,
                mag,
                thickness,
                self.hidden_dir,
                filename=provisional_name,
            )
            self.sections[max_snum] = provisional_name

            # reorder the sections
            if index in self.sections:
                reorder = dict(
                    (n, n + 1 if n >= index else n) for n in self.sections
                )
            else:
                reorder = dict((n, n) for n in self.sections)
            reorder[max_snum] = index
            # saved below, once the insert is done: an interrupt while saving
            # must not look like a failed reorder and undo the renumbering
            self._reorderSections(
                reorder, log_event=False, save=False, inserted=max_snum, created=created,
            )
        except BaseException as exc:
            # The index still names the new file only until the reorder has
            # renumbered it; after that, max_snum is an existing section.
            if self.sections.get(max_snum) == provisional_name:
                del self.sections[max_snum]
            # While a record is left every file stays where it is: the next
            # open settles it. Otherwise no file moved, or every one is back
            # and _settle removed the new file. One still under its own name
            # is removed only if it is the very file this insert created.
            if (
                created is not None and self._reorder_unsettled is None
                and _taken(os.path.join(self.hidden_dir, REORDER_RECORD)) is False
            ):
                if _removeCreated(new_fp, *created):
                    exc.add_note("The new section was removed.")
                else:
                    exc.add_note(
                        f"A file is left at {new_fp}. It is not part of the "
                        "series, and Insert section will not start while that "
                        "name is taken."
                    )
            self._endOperation()
            raise

        if log_event:
            self.addLog(None, None, "Insert section")

        if save:
            self.saveAfterRenumbering()
        del reorder[max_snum]
        return reorder

    def getAttr(self, name : str, attr_name : str, ztrace=False):
        """Get the attributes for an object in the series.
        
            Params:
                obj_name (str): the name of the object
                attr_name (str): the name of the attribute to get
            Returns:
                the request attribute
        """
        if ztrace:
            attrs = self.ztrace_attrs
        else:
            attrs = self.obj_attrs
        
        if not name in attrs or attr_name not in attrs[name]:
            # return defaults if not set
            if attr_name == "3D_mode":
                return "surface"
            if attr_name == "3D_opacity":
                return 1
            elif attr_name == "last_user":
                return ""
            elif attr_name == "curation":
                return None
            elif attr_name == "comment":
                return ""
            elif attr_name == "alignment":
                return None
            elif attr_name == "locked":
                return False
            elif attr_name == "user_columns":
                return {}
            else:
                return
        else:
            return attrs[name][attr_name]

    def getSmoothWindow(self, name : str) -> int:
        """Get the rolling average window that smooths an object's traces.

        The object's own value (obj_attrs "smooth_window", set from the
        object list's `Edit attributes of traces...`) when it has one, otherwise the
        series option `roll_window`. A value an object does not carry means
        "follow the series option", so the key is left out rather than
        written as the option's number, and the option can still change it.

            Params:
                name (str): the name of the object
            Returns:
                (int): the window, in points spaced along the trace
        """
        window = self.getAttr(name, "smooth_window")
        if isinstance(window, int) and not isinstance(window, bool) and window > 0:
            return window
        return self.getOption("roll_window")

    def setAttr(self, name : str, attr_name : str, value, ztrace=False):
        """Set the attributes for an object in the series.
        
            Params:
                obj_name (str): the name of the object
                attr_name (str): the name of the attribute to set
                value: the value to set for the attributes
        """
        if ztrace:
            attrs = self.ztrace_attrs
        else:
            attrs = self.obj_attrs
        
        if name not in attrs:
            attrs[name] = {}
        attrs[name][attr_name] = value
        if value is None:
            del(attrs[name][attr_name])
            if not attrs[name]:
                del(attrs[name])
    
    def removeObjAttrs(self, name : str):
        """Delete all attrs associated with an object name.

        (Automatically called when object is deleted.)
        
            Params:
                name (str): the name of the object
        """
        # object groups
        self.object_groups.removeObject(name)

        # obj_attrs
        #
        # pop, not del: this is the only one of the three cleanups here that
        # required the name to be present. ObjGroupDict.removeObject reaches
        # getObjectGroups, which returns an empty set for a name it does not
        # know, HostTree.removeObject returns early on one, and the sibling
        # renameObjAttrs guards with `if old_name in self.obj_attrs`. A del also
        # sits *between* the other two, so a missing entry did not fail cleanly:
        # it left object_groups stripped, host_tree untouched, and a KeyError
        # propagating out of Section.save().
        #
        # The invariant that made the del safe is still an invariant, and
        # tests/test_remove_obj_attrs_guard.py pins it rather than leaving it to
        # an incidental KeyError. The caller for an object with traces,
        # SeriesData.updateSection, calls addLog(obj_name, None, "Delete
        # object") on the line above, and
        # addLog writes setAttr(obj_name, "last_user", self.user), which creates
        # obj_attrs[obj_name]. That holds only while obj_name is truthy and
        # series.user is not None; neither is checked at the call site.
        self.obj_attrs.pop(name, None)

        # object host
        self.host_tree.removeObject(name)

    def renameObjAttrs(self, old_name, new_name, keep_old=False):
        """Change the attibutes for an object that was renamed.

        (Automatically called when object is renamed.)
        
            Params:
                old_name (str): the original name of the object
                new_name (str): the new name for the object
                keep_old (bool): True if the old object keeps traces on other
                    sections, so it keeps its hosts and travelers too
        """
        # if new_name in self.data["objects"]:
        #     return  # do not overwrite if object exists
        
        # object groups
        groups = self.object_groups.getObjectGroups(old_name)
        for group in groups:
            self.object_groups.add(group, new_name)
        
        # import the object attributes
        if old_name in self.obj_attrs:
            if new_name not in self.obj_attrs:
                self.obj_attrs[new_name] = {}

            # find non-existing attributes and import them in; copy each
            # value, since a rename on only some sections leaves the old
            # object in place and the two must not share a mutable value
            # (user_columns is a dict)
            old_attrs = self.obj_attrs[old_name]
            new_attrs = self.obj_attrs[new_name]
            for attr, value in old_attrs.items():
                if attr not in new_attrs:
                    new_attrs[attr] = deepcopy(value)
            
            # find non-existing user columns and import them in
            if "user_columns" in old_attrs:
                if "user_columns" not in new_attrs:
                    new_attrs["user_columns"] = {}
                old_cols = old_attrs["user_columns"]
                new_cols = new_attrs["user_columns"]
                for col_name, opt in old_cols.items():
                    if col_name not in new_cols:
                        new_cols[col_name] = opt

            ## No wholesale copy here. One stood for years -- it predated the
            ## merge loops above and made them dead code: renaming B onto an
            ## existing A (the routine way to merge two objects) replaced A's
            ## whole attribute dict with B's, so A's comment, curation, lock,
            ## alignment pin, and user-column values were silently lost. The
            ## loops above ARE the rename: everything A lacks comes across,
            ## and everything A already says about itself wins (found
            ## 2026-08-28).

        # rename obj hosts
        self.host_tree.renameObject(old_name, new_name, keep_old=keep_old)
    
    def getAlignments(self) -> list:
        """Return a list of alignment names."""
        snum = list(self.sections.keys())[0]  # grab valid section number
        sec_data = self.data["sections"]
        anames = list(sec_data[snum]["tforms"].keys())
        return anames

    def updateCurationFromHistory(self):
        """Update curation status of all objects from the history."""
        full_hist = self.getFullHistory().all_logs

        marked_objs = set()
        for log in reversed(full_hist):
            name = log.obj_name
            if not name or name in marked_objs:
                continue

            if "Mark as curated" in log.event:
                if name not in self.obj_attrs:
                    self.obj_attrs[name] = {}
                if "curation" not in self.obj_attrs[name] or not self.obj_attrs[name]["curation"][0]:  # overwrite if at previous step in curation flow
                    self.obj_attrs[name]["curation"] = (True, log.user, log.date)
                    # the log author is who set the status
                    self.obj_attrs[name]["curation_by"] = log.user
                marked_objs.add(name)
            elif "Mark as needs curation" in log.event:
                if name not in self.obj_attrs:
                    self.obj_attrs[name] = {}
                if "curation" not in self.obj_attrs[name]:
                    # recover the assignee that setCuration records in the
                    # event text; logs from before the assignee was recorded
                    # carry the bare event and restore with no assignee
                    m = re.fullmatch(
                        r"Mark as needs curation \(assigned to (.+)\)",
                        log.event
                    )
                    assign_to = m.group(1) if m else ""
                    self.obj_attrs[name]["curation"] = (False, assign_to, log.date)
                    # the log author is who set the status
                    self.obj_attrs[name]["curation_by"] = log.user
                marked_objs.add(name)
    
    def _settingsStore(self):
        """Return the SettingsStore backing this series' settings.

        Defaults to a lazily-created QSettings-backed store (behavior identical
        to the previous direct QSettings use); a caller or test may inject a
        different store via setSettingsStore().
        """
        store = getattr(self, "_settings_store", None)
        if store is None:
            store = _default_settings_store()
        return store

    def setSettingsStore(self, store):
        """Inject a SettingsStore for this series (e.g. headless use or tests).

        Pass None to fall back to the default QSettings-backed store.
        """
        self._settings_store = store
        self._local_autoseg_labels = None

    def _progressReporterFactory(self):
        """Return the ProgressReporter factory backing this series' progress.

        Defaults to the lazily-resolved Qt-backed factory (behavior identical
        to the previous direct getProgbar use); a caller or test may inject a
        different factory (e.g. NullProgressReporter) via setProgressReporter().
        """
        factory = getattr(self, "_progress_reporter_factory", None)
        if factory is None:
            factory = _default_progress_reporter_factory()
        return factory

    def setProgressReporter(self, factory):
        """Inject a ProgressReporter factory for this series (headless/tests).

        ``factory`` is a callable ``(text, cancel) -> ProgressReporter`` (e.g.
        the NullProgressReporter class). Pass None to fall back to the default
        Qt-backed reporter.
        """
        self._progress_reporter_factory = factory

    def _notifier(self):
        """Return the Notifier backing this series' user notifications.

        Defaults to a lazily-created Qt-backed notifier (behavior identical to
        the previous inline notify()/QApplication guard); a caller or test may
        inject a different notifier (e.g. NullNotifier) via setNotifier().
        """
        notifier = getattr(self, "_notifier_impl", None)
        if notifier is None:
            notifier = _default_notifier()
        return notifier

    def _saveFailed(self, fp : str, err : Exception):
        """Show the usual 'Save failed' notice, unless Series.saveAs gives its own."""
        if not getattr(self, "_save_notice_held", False):
            self._surfaceSaveError(fp, err)

    def setNotifier(self, notifier):
        """Inject a Notifier for this series (e.g. headless use or tests).

        Pass None to fall back to the default Qt-backed notifier.
        """
        self._notifier_impl = notifier

    def _surfaceSaveError(self, fp : str, err : Exception, message : str = None):
        """Show a 'Save failed' message to the user (best-effort, headless-safe).

            Params:
                fp (str): the filepath that failed to save
                err (Exception): the error that occurred
                message (str): text to show instead of the usual 'Save failed'
        """
        if message is None:
            message = (
                f"Save failed: {err}\n\n"
                f"The existing file was left unchanged:\n{fp}"
            )
        try:
            from PyReconstruct.modules.backend.func.error_report import (
                build_error_report_from_exception,
            )
            report = build_error_report_from_exception(err)
        except Exception:
            report = message  # report builder must never mask the real error
        try:
            if self._notifier().notify_error(message, report):
                return
        except Exception:
            pass  # never let the notification itself mask the real error
        # headless: don't block on a dialog/input -- just report it
        print(message)

    @staticmethod
    def _fromDefaults(defaults : dict, option_name : str):
        """Return a value out of a class-level defaults dict, never by reference.

        `qsettings_defaults` and `qsettings_series_defaults` are shallow copies
        of the dicts in `default_settings.py`, so a list or dict value in one of
        them is a single object shared by every Series in the process. Five
        entries are mutable containers (`pointer`, `grid`, `flag_color`,
        `autoseg_color_palette`, `recently_opened_series`), and a caller that
        mutates what it was handed rewrites the shipped default for everyone
        else: `addToRecentSeries` does exactly that, with `remove`, `insert` and
        `pop` on the list it got back.

        Shallow is enough. Every mutable default is a flat list of scalars.
        """
        value = defaults[option_name]
        return copy(value) if isinstance(value, (list, dict)) else value

    def getOption(self, option_name : str, get_default=False, *, write_default=True):
        """Get an option from the series (or computer)

            Params:
                option_name (str): the name of the option
                get_default (bool): True if only default should be returned
                write_default (bool): when the option is not stored, store its
                    default as well as return it; False returns the default and
                    leaves the store as it is
        """
        ## A person's own columns come before the file's
        if option_name in PERSONAL_COLUMN_OPTIONS and not get_default:
            personal = self._personalColumns(option_name)
            if personal is not None:
                return personal

        ## Check for internal series option first
        if option_name in self.options:
            
            if get_default:
                opt = Series.getEmptyDict()["options"][option_name]
            else:
                raw = self.options[option_name]
                opt = copy(raw) if isinstance(raw, (list, dict)) else raw
                if "_columns" in option_name:
                    # All five *_columns options live here, so the check at the
                    # bottom of this method never ran for any of them: this
                    # branch returns first. Kept in both places so that an option
                    # moved to the settings store later stays covered.
                    #
                    # The check reads `opt`, the copy, not `self.options[...]`.
                    # Same shape either way today, but the copy is what the caller
                    # receives, so it is the thing worth validating.
                    _checkColumnsOption(option_name, opt)

            return opt

        ## Get sane settings and defaults
        if option_name in Series.qsettings_series_defaults:

            if self.isWelcomeSeries():  # return defaults if accessing series setting
                return Series._fromDefaults(
                    Series.qsettings_series_defaults, option_name
                )

            scope_code = self.code
            defaults = Series.qsettings_series_defaults

        elif option_name in Series.qsettings_defaults:

            scope_code = None
            defaults = Series.qsettings_defaults

        else:

            return None

        store = self._settingsStore()

        ## Get the option
        if get_default:
            return Series._fromDefaults(defaults, option_name)
        elif store.contains(scope_code, option_name):
            option_type = type(defaults[option_name])
            option = store.value(
                scope_code,
                option_name,
                str if option_type in (dict, list, tuple) else option_type
            )
            if option_type in (dict, list, tuple):
                option = json.loads(option)
        else:
            option = Series._fromDefaults(defaults, option_name)
            if write_default and store.may_save_defaults(scope_code):
                self.setOption(option_name, option)

        ## CHECKS FOR UPDATES

        ## Check for disallowing laplacian smoothing
        if option_name == "3D_smoothing" and option == "laplacian":
            option = "humphrey"
            self.setOption(option_name, option)

        ## Check for tables
        if "_columns" in option_name:
            _checkColumnsOption(option_name, option)

        return option
                    
    def setOption(self, option_name : str, value):
        """Set an option
        
            Params:
                options_name (str): the name of the option
                value: the value to set the option as
        """
        # a person's own columns: a choice they make, and the automatic
        # updates (a new user column) of a choice already made
        if option_name in PERSONAL_COLUMN_OPTIONS:
            _checkColumnsOption(option_name, value)
            if self._setPersonalColumns(option_name, value):
                return

        # check for internal series option first
        if option_name in self.options:
            # an option kept in the .jser reaches it only through a save, and
            # closing an unmodified series saves nothing (fork #1346): a
            # change the user made marks the series modified; one a list
            # makes by itself as it opens does not
            if in_user_action() and (
                comparable_option(self.options[option_name]) != comparable_option(value)
            ):
                self.modified = True
            self.options[option_name] = value
            return
        
        # convert format if necessary
        value_type = type(value)
        if value_type in (dict, list, tuple):
            value = json.dumps(value)
        
        # get the proper scope
        if option_name in Series.qsettings_series_defaults:
            if self.isWelcomeSeries():
                return  # prevent setting for the welcome series
            scope_code = self.code
        elif option_name in Series.qsettings_defaults:
            scope_code = None
        else:
            return

        self._settingsStore().set_value(scope_code, option_name, value)

    def _personalColumnsScope(self):
        """The series code that keys this person's own columns, or None.

        The welcome series and a series with no code keep none: their column
        options are the file's.
        """
        code = getattr(self, "code", None)
        if not code:
            return None
        if getattr(self, "filepath", None) and self.isWelcomeSeries():
            return None
        return code

    def _columnSetting(self, code, option_name):
        """Read a personal choice before filtering out absent user columns."""
        if not code:
            return None
        store = self._settingsStore()
        key = PERSONAL_COLUMNS_PREFIX + option_name
        return store.value(code, key, str) if store.contains(code, key) else None

    def personalColumnsSnapshot(self):
        """Include hidden and even damaged choices that a reset would remove."""
        code = self._personalColumnsScope()
        return {name: self._columnSetting(code, name) for name in PERSONAL_COLUMN_OPTIONS}

    def _storedColumns(self, code, option_name):
        raw = self._columnSetting(code, option_name)
        if raw is None:
            return None
        try:
            value = json.loads(raw)
            _checkColumnsOption(option_name, value)
            return [tuple(pair) for pair in value]
        except (TypeError, ValueError, SeriesOptionError):
            return None

    def _personalColumns(self, option_name : str):
        """This person's own value of a column option, or None.

        A stored value that does not parse, or is not a list of (name, shown)
        pairs, is ignored rather than repaired: reading never writes. Columns
        added to the defaults since it was stored are appended, as a load does
        for the file value, and the Object list's own columns follow the
        series' user columns, as the list does when it opens.
        """
        value = self._storedColumns(self._personalColumnsScope(), option_name)
        if value is None:
            return None
        if option_name in LIST_COLUMN_OPTIONS:
            defaults = Series.getEmptyDict()["options"][option_name]
            addMissingColumns(value, defaults)
            if option_name == "object_columns":
                value = self.objectColumnsWithUserColumns(value, defaults)
        return value

    def objectColumnsWithUserColumns(self, columns, defaults=None):
        """Match the user columns to the series without changing other choices."""
        if defaults is None:
            defaults = self.getOption("object_columns", get_default=True)
        user_columns = getattr(self, "user_columns", {})
        names = dict(defaults).keys() | user_columns.keys()
        result = [pair for pair in columns if pair[0] in names]
        addMissingColumns(result, [(name, True) for name in user_columns])
        return result

    def syncSharedObjectColumns(self):
        """Apply user column additions and removals to the file's own layout."""
        columns = self.options["object_columns"]
        try:
            _checkColumnsOption("object_columns", columns)
        except SeriesOptionError:
            return  # a personal layout may be masking a damaged file value
        updated = self.objectColumnsWithUserColumns(columns)
        if updated != columns:
            self.options["object_columns"] = updated

    def restoreUserColumnLayout(self, previous_names, saved):
        """Undo only the user columns changed by the step, preserving later choices."""
        current = self.options["object_columns"]
        try:
            _checkColumnsOption("object_columns", current)
            _checkColumnsOption("object_columns", saved)
        except SeriesOptionError:
            # A valid personal layout may hide damage in either file snapshot.
            # Leave the file layout untouched while undoing the underlying data.
            return
        builtins = dict(self.getOption("object_columns", get_default=True))
        names = self.user_columns.keys()
        removed = previous_names - names - builtins.keys()
        restored = names - previous_names - builtins.keys()
        columns = [row for row in current if row[0] not in removed]
        for index, row in enumerate(saved):
            if row[0] in restored and row[0] not in dict(columns):
                columns.insert(index, row)
        self.options["object_columns"] = columns

    def _setPersonalColumns(self, option_name : str, value) -> bool:
        """Store a column choice as this person's own. False: the file's.

        A user's choice becomes their own. An automatic update (the Object
        list adding a new user column) changes their own value only
        when they have one; otherwise it goes to the file as before. A value
        equal to the one shown stores nothing, so accepting a dialog without
        an edit leaves no personal value behind.
        """
        code = self._personalColumnsScope()
        if code is None:
            return False
        current = self._personalColumns(option_name)
        if current is None and not in_user_action():
            return False
        if current is None:
            try:
                current = self.getOption(option_name)
            except SeriesOptionError:
                current = None
        if comparable_option(current) == comparable_option(value):
            return True
        if option_name == "object_columns":
            # A column absent from this copy may return on Undo or in another
            # copy. Keep its position and visibility through unrelated edits.
            value = list(value)
            present = dict(value)
            for index, row in enumerate(self._storedColumns(code, option_name) or []):
                if row[0] not in present:
                    value.insert(index, row)
        store = self._settingsStore()
        store.set_value(code, PERSONAL_COLUMNS_PREFIX + option_name, json.dumps(value))
        return True

    def hasPersonalColumns(self) -> bool:
        """True when this person keeps columns of their own for this series."""
        return any(
            self._personalColumns(name) is not None
            for name in PERSONAL_COLUMN_OPTIONS
        )

    def clearPersonalColumns(self) -> bool:
        """Show the series file's columns again, on this computer.

        Removes this person's own list and hover columns for this series
        code. Returns True when there were any.
        """
        code = self._personalColumnsScope()
        if code is None:
            return False
        store = self._settingsStore()
        removed = False
        for name in PERSONAL_COLUMN_OPTIONS:
            key = PERSONAL_COLUMNS_PREFIX + name
            if store.contains(code, key):
                store.remove(code, key)
                removed = True
        return removed

    def validateSharedColumns(self, code=None):
        """Check the file choices a reset or a switch to code would expose."""
        if getattr(self, "filepath", None) and self.isWelcomeSeries():
            code = None
        for name in PERSONAL_COLUMN_OPTIONS:
            if self._storedColumns(code, name) is None:
                _checkColumnsOption(name, self.options.get(name))

    def columnLayout(self):
        """Take a snapshot of all six effective choices for confirmation."""
        return {name: self.getOption(name) for name in PERSONAL_COLUMN_OPTIONS}

    def setColumnsAsSeriesDefault(self, layout=None) -> bool:
        """Write the list and hover columns shown now into the series file.

        They become what a person without columns of their own sees, and
        what an older PyReconstruct shows. The series is marked modified, so
        the change is saved through the normal save. Returns True when the
        file's columns changed.
        """
        if layout is None:
            layout = self.columnLayout()
        changed = False
        for name, value in layout.items():
            if comparable_option(self.options.get(name)) != comparable_option(value):
                self.options[name] = value
                changed = True
        if changed:
            self.modified = True
        return changed

    def autosegLabelsSource(self):
        """The zarr and labels group saved in the series, or None.

        The Section list uses autosegLabelsReadSource to check for a local
        copy of this source.

        Kept under ``labels_source`` in the ``autoseg`` option. Only
        top-level options are pruned, so a build that does not know the key
        keeps it.
        """
        opts = self.options.get("autoseg")
        source = opts.get("labels_source") if isinstance(opts, dict) else None
        if not isinstance(source, dict):
            return None
        fp, group = source.get("zarr"), source.get("group")
        if not (isinstance(fp, str) and fp and isinstance(group, str) and group):
            return None
        return fp, group

    def setAutosegLabelsSource(self, fp : str, group : str):
        """Save the zarr and labels group in the series.

        Saving the same pair leaves a local copy in use on this computer.

            Params:
                fp (str): the zarr folder
                group (str): the labels array in it
        """
        opts = self.options.get("autoseg")
        opts = dict(opts) if isinstance(opts, dict) else {}
        opts["labels_source"] = {"zarr": fp, "group": group}
        self.options["autoseg"] = opts
        self.modified = True

    def canKeepLocalAutosegLabels(self) -> bool:
        """True if this series can keep a copy of its labels zarr on this computer.

        The copy is kept per series code, so the welcome series and a series
        with no code keep none.
        """
        return self._personalColumnsScope() is not None

    def autosegLabelsLocalFolder(self):
        """This computer's copy of the saved labels zarr, or None.

        Only a copy picked for the zarr folder and group the series names
        now counts. A stored value that does not parse, or that was picked
        for another folder or group, is ignored and left as it is: reading
        never writes. The Section list asks for every cell, so the answer
        is cached by series code and saved source. Calling setSettingsStore
        or refreshing the list clears the cache.
        """
        source = self.autosegLabelsSource()
        if source is None:
            return None
        key = (getattr(self, "code", None), source)
        kept = getattr(self, "_local_autoseg_labels", None)
        if kept is not None and kept[0] == key:
            return kept[1]
        local = None
        code = self._personalColumnsScope()
        if code is not None:
            store = self._settingsStore()
            if store.contains(code, LOCAL_AUTOSEG_LABELS_KEY):
                try:
                    stored = json.loads(
                        store.value(code, LOCAL_AUTOSEG_LABELS_KEY, str)
                    )
                except (TypeError, ValueError):
                    stored = None
                if (
                    isinstance(stored, dict)
                    and (stored.get("zarr"), stored.get("group")) == source
                    and isinstance(stored.get("local"), str)
                    and stored["local"]
                ):
                    local = stored["local"]
        self._local_autoseg_labels = (key, local)
        return local

    def autosegLabelsReadSource(self):
        """The zarr and labels group the Autoseg labels column reads, or None.

        The copy on this computer when one was picked for the saved source,
        otherwise the saved folder. The group is always the saved one.
        """
        source = self.autosegLabelsSource()
        if source is None:
            return None
        local = self.autosegLabelsLocalFolder()
        return source if local is None else (local, source[1])

    def setAutosegLabelsLocalFolder(self, fp : str) -> bool:
        """Use fp as this computer's copy of the saved labels zarr.

        Kept for this series code and this saved folder and group, in the
        settings store of this OS account. The series file and its modified
        flag are left alone. Returns False when there is no saved source or
        the series keeps no local copy (see canKeepLocalAutosegLabels).
        """
        source = self.autosegLabelsSource()
        code = self._personalColumnsScope()
        if source is None or code is None:
            return False
        value = {"zarr": source[0], "group": source[1], "local": fp}
        self._settingsStore().set_value(
            code, LOCAL_AUTOSEG_LABELS_KEY, json.dumps(value)
        )
        self._local_autoseg_labels = None
        return True

    def clearAutosegLabelsLocalFolder(self) -> bool:
        """Read the saved labels folder again, on this computer.

        Removes the copy kept for this series code and the saved source.
        Returns False, and writes nothing, when there is none. The store is
        read again first: another window with this series code may have
        located a copy for another saved folder or group since this one read
        it, and that copy stays.
        """
        self._local_autoseg_labels = None
        if self.autosegLabelsLocalFolder() is None:
            return False
        self._settingsStore().remove(
            self._personalColumnsScope(), LOCAL_AUTOSEG_LABELS_KEY
        )
        self._local_autoseg_labels = None
        return True

    def forgetLocalAutosegLabels(self):
        """Read the copy of the labels zarr from the settings store again."""
        self._local_autoseg_labels = None

    @property
    def user(self):
        return self.getOption("username")

    @user.setter
    def user(self, value):
        self.setOption("username", value)
    
    @property
    def avg_mag(self):
        return self.data.getAvgMag()

    @property
    def avg_thickness(self):
         return self.data.getAvgThickness()

    def exportTracePaletteCSV(self, fp : str, palette_name : str = None):
        """Export the trace palette as a CSV file.
        
            Params:
                fp (str): the filepath for the CSV file
                palette_name (str): the name of the palette to export (default: current palette)
        """
        if palette_name is None:
            palette_name = self.palette_index[0]
        
        with open(fp, "w", newline="", encoding="utf-8", errors=EXPORT_ERRORS) as f:
            writer = csv.writer(f)
            writer.writerow(["Name", "Color", "Fill", "TagsJSON", "X", "Y"])
            for trace in self.palette_traces[palette_name]:
                writer.writerow([
                    trace.name,
                    " ".join(str(n) for n in trace.color),
                    " ".join(trace.fill_mode),
                    json.dumps(sorted(trace.tags)),
                    " ".join(str(x) for x, y in trace.points),
                    " ".join(str(y) for x, y in trace.points),
                ])
    
    def dropEmptyPalettes(self):
        """Remove every palette that has no buttons.

        A palette with no buttons has nothing to select. If no palette is
        left, the default palette is added as `palette1`.
        """
        for name in [n for n, p in self.palette_traces.items() if not p]:
            del self.palette_traces[name]
            self.forgetPaletteToken(name)
        if not self.palette_traces:
            self.palette_traces["palette1"] = Series.getDefaultPaletteTraces()

    def clampPaletteIndex(self):
        """Point palette_index at a palette and a button that exist.

        An unknown palette name falls back to the first palette, and a button
        number outside that palette falls back to 0. The list is changed in
        place, so anything holding it sees the change.
        """
        g, i = self.palette_index
        if g not in self.palette_traces and self.palette_traces:
            g = next(iter(self.palette_traces))
        palette = self.palette_traces.get(g, [])
        if type(i) is not int or not 0 <= i < len(palette):
            i = 0
        self.palette_index[:] = [g, i]

    def importTracePaletteCSV(self, fp : str, palette_name : str = None):
        """Import the trace palette from a CSV file.
        
            Params:
                fp (str): the path to the CSV file
                palette_name (str): the name for the new palette (default: overwrite current)
            Returns:
                (bool): False if the file has no palette rows (nothing is imported)
        """
        if palette_name is None:
            palette_name = self.palette_index[0]
        
        # errors="replace": a palette CSV exported by an older build on a
        # non-UTF-8 locale is decoded leniently rather than crashing the import
        # (mirrors getFullHistory's log reader); new exports are always UTF-8.
        trace_list = []
        with open(fp, "r", newline="", encoding="utf-8", errors="replace") as f:
            reader = csv.reader(f, strict=True)
            header_lines = 0
            field_limit = csv.field_size_limit()
            try:
                csv.field_size_limit(max(field_limit, os.fstat(f.fileno()).st_size))
                header = next(reader, [])
                json_tags = len(header) == 6 and header[3] == "TagsJSON"
                header_lines = reader.line_num
                # Legacy exports wrote quotes literally, without CSV escaping.
                reader = csv.reader(
                    f, strict=True,
                    quoting=csv.QUOTE_MINIMAL if json_tags else csv.QUOTE_NONE,
                )
                for row in reader:
                    if not row or (len(row) == 1 and not row[0].strip()):
                        continue
                    if len(row) != 6:
                        raise ValueError("Expected six columns.")
                    name, color_text, fill_text, tags_text, x_text, y_text = row
                    color = tuple(int(n) for n in color_text.split())
                    if len(color) != 3 or not all(0 <= n <= 255 for n in color):
                        raise ValueError("Expected three RGB color values from 0 to 255.")
                    fill = tuple(fill_text.split())
                    if (
                        len(fill) != 2
                        or fill[0] not in ("none", "transparent", "solid")
                        or fill[1] not in ("none", "selected", "unselected", "always")
                    ):
                        raise ValueError("Expected a valid fill mode and condition.")
                    tags = json.loads(tags_text) if json_tags else tags_text.split()
                    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                        raise ValueError("Tags must be a list of strings.")
                    x = [float(n) for n in x_text.split()]
                    y = [float(n) for n in y_text.split()]
                    if not x or len(x) != len(y) or not all(isfinite(n) for n in x + y):
                        raise ValueError("Expected matching, finite X and Y coordinates.")

                    t = Trace(name, color)
                    t.fill_mode = fill
                    t.tags = set(tags)
                    t.points = list(zip(x, y))
                    # The palette editor scales each shape to radius 1, then
                    # divides it by its farthest point from the centroid. Both
                    # steps round, so points that coincide, or nearly, can pass
                    # the radius check and still leave nothing to divide by:
                    # try the editor's steps on a copy.
                    try:
                        radius = t.getRadius()
                        usable = (
                            len(set(t.points)) > 1
                            and isfinite(radius) and radius > 0 and isfinite(1 / radius)
                        )
                        if usable:
                            unit = t.copy()
                            unit.resize(1)
                            cx, cy = centroid(unit.points)
                            span = max(hypot(px - cx, py - cy) for px, py in unit.points)
                            usable = isfinite(span) and span > 0
                    except (OverflowError, ZeroDivisionError):
                        usable = False
                    if not usable:
                        raise ValueError("Expected points that span a finite, nonzero stamp radius.")
                    trace_list.append(t)
            except (ValueError, csv.Error) as exc:
                line = header_lines + reader.line_num
                raise ValueError(f"Invalid palette CSV at line {line}: {exc}") from exc
            finally:
                csv.field_size_limit(field_limit)
        
        # an empty palette has no button to select
        if not trace_list:
            return False
        
        self.palette_traces[palette_name] = trace_list
        self.forgetPaletteToken(palette_name)
        return True

    def exportObjectsCSV(self, output_fp: Union[str, Path]="", notify: bool=False) -> None:
        """Export all object data as CSV file."""

        self.objects.exportCSV(str(output_fp))

        if notify:

            print(f"CSV exported to: {str(output_fp)}")

    def exportZtracesCSV(self, output_fp: Union[str, Path]="", notify:bool=False) -> None:
        """Export all z-trace data as CSV file."""

        sep = "|"

        out_str = f"series{sep}ztrace{sep}start{sep}end{sep}length\n"

        for _, z in self.ztraces.items():

            start = z.getStart()
            end = z.getEnd()
            z_len = round(z.getDistance(self), 5)
            
            out_str += f"{self.code}{sep}{z.name}{sep}{start}{sep}{end}{sep}{z_len}\n"

        if output_fp:

            with open(str(output_fp), "w", errors=EXPORT_ERRORS) as f:
                f.write(out_str)

        if notify:

            print(f"CSV exported to {str(output_fp)}")

    def getEditorsFromHistory(self):
        """Get the set of editors from the history of the series.

            Returns:
                (set): the usernames named by the rows that could be read

        A row that will not parse costs only itself. This is a union over the
        rows, so one bad row says nothing about the others, and abandoning the
        file on it -- what the bare `except: return set()` here used to do --
        took every OTHER user's well-formed entry with it and left the series
        claiming they had never edited it. One legacy object name holding the
        ", " Log.fromStr splits on is enough to trigger that, and __init__
        calls this exactly when the stored editors list is empty, so the empty
        set it returned was then stored as the answer.

        Failing to read the file at all is the different case and still yields
        an empty set: there are no other rows to keep.
        """
        editors = set()
        try:
            ls = self.getFullHistory(skip_corrupt=True)
        except OSError:
            print("ERROR: cannot read history. Skipping editors update...")
            return set()
        if ls.skipped_rows:
            print(
                f"WARNING: {len(ls.skipped_rows)} unreadable history row(s) "
                "skipped; editors from the remaining rows were kept."
            )
        for l in ls.all_logs:
            if l.user:
                editors.add(l.user)
        return editors

    def usesBackupDefaults(self) -> bool:
        """Return True if this series takes its backup folder and auto-backup
        from the user's defaults (`default_backup_dir`, `default_autobackup`)
        instead of settings of its own (`backup_dir`, `autobackup`).

        The Backup Settings dialog records the choice per series under
        `backup_use_defaults`. A series it has never saved has no such key,
        and its own stored values cannot answer either: getOption stores the
        default (off, no folder) the first time it reads one, so "never set
        up" and "set to off with no folder" look the same. A series with a
        folder or with auto-backup on was set up by someone and keeps its
        own; any other series had no backups and takes the defaults.

        The key is read here and written by setBackupUsesDefaults, never
        through getOption: getOption would store a default for it, and one
        default cannot be right for both kinds of series above.
        """
        if not self.isWelcomeSeries():
            store = self._settingsStore()
            if store.contains(self.code, "backup_use_defaults"):
                return bool(store.value(self.code, "backup_use_defaults", bool))
        return not (self.getOption("autobackup") or self.getOption("backup_dir"))

    def setBackupUsesDefaults(self, value : bool):
        """Record whether this series uses the user's backup defaults."""
        if self.isWelcomeSeries():
            return
        self._settingsStore().set_value(self.code, "backup_use_defaults", bool(value))

    def backupFolderName(self) -> str:
        """Return this series' code as a safe folder name.

        The code is whatever was typed in the series code dialog, so path
        separators become "_", and so does every dot in a code made only of
        dots: "." or ".." would name the folder itself or its parent. On
        Windows ":" becomes "_" too, since a folder name there cannot hold
        one. Elsewhere a colon is a valid folder name and stays, so a code
        such as "C:ABC" keeps the folder v1.24.0 gave it.
        """
        code = (self.code or self.name).replace("/", "_").replace("\\", "_")
        if os.path.sep == "\\":
            code = code.replace(":", "_")
        if not code.strip("."):
            code = "_" * max(len(code), 1)
        return code

    def expandBackupFolder(self, folder : str) -> str:
        """Replace {series} in a folder with this series' code."""
        return folder.replace("{series}", self.backupFolderName())

    @staticmethod
    def splitSeriesFolderTemplate(folder : str) -> tuple:
        """Split a default folder that ends in {series} into (base, True).

        The Backup Settings checkbox for a subfolder per series stands for a
        stored folder ending in {series}, the form v1.24.0 reads, so v1.24.0
        sharing these settings resolves the same folder. The one exception is
        a series code with ":" on Windows, where v1.24.0's folder cannot be
        made (see backupFolderName). Any other folder comes back as
        (folder, False).
        """
        token = "{series}"
        trimmed = folder.rstrip("/\\")
        if trimmed.endswith(token):
            base = trimmed[:-len(token)]
            if base[-1:] in ("/", "\\") and token not in base:
                stripped = base.rstrip("/\\")
                # keep the separator of a root such as "/" or "C:\"
                if stripped and not stripped.endswith(":"):
                    base = stripped
                return base, True
        return folder, False

    @staticmethod
    def joinSeriesFolderTemplate(base : str, series_folder : bool) -> str:
        """Return the default folder to store for a base folder and the box.

        The inverse of splitSeriesFolderTemplate. A base that already holds
        {series} is stored as it is, so the code is never added twice.
        """
        if not base or not series_folder or "{series}" in base:
            return base
        sep = "\\" if "\\" in base and "/" not in base else "/"
        if base[-1] in ("/", "\\"):
            return base + "{series}"
        return base + sep + "{series}"

    def autobackupOn(self) -> bool:
        """Return True if this series backs up on every save."""
        if self.usesBackupDefaults():
            return bool(self.getOption("default_autobackup"))
        return bool(self.getOption("autobackup"))

    def backupFolder(self, create : bool = False) -> str:
        """Return the backup folder in effect for this series ("" if none).

            Params:
                create (bool): make the folder if it comes from the default
                    folder, `{series}` names part of it, and the part before
                    `{series}` exists. A folder the user picked whole is never
                    created: a missing one is reported, as before.
        """
        if not self.usesBackupDefaults():
            folder = self.getOption("backup_dir")
            # a close deletes a working folder whole, backups in it included
            return "" if _insideWorkingFolder(folder) else folder
        template = self.getOption("default_backup_dir")
        folder = self.expandBackupFolder(template)
        if _insideWorkingFolder(folder):
            return ""
        i = template.find("{series}")
        if create and i != -1 and not os.path.isdir(folder):
            if os.path.isdir(os.path.dirname(template[:i])):
                try:
                    os.makedirs(folder, exist_ok=True)
                except (OSError, ValueError):
                    # reported by the caller as a missing folder; ValueError
                    # is a NUL in the series code
                    pass
        return folder

    @staticmethod
    def backupFileName(parts : list, delimiter : str) -> str:
        """The backup file name, without ".jser", made from its name parts.

        Backup Settings shows its example with this too, so the example is the
        name the backup gets.

            Params:
                parts (list): the name parts, in order
                delimiter (str): the text between parts and in place of spaces
        """
        fname = delimiter.join(s.strip() for s in parts)
        fname = delimiter.join(fname.split())
        # Every part is text from a series file or a settings field, so a
        # separator would put the file in another folder, and an absolute
        # code would make os.path.join drop the backup folder. ":" goes
        # too: on Windows "C:" starts a drive and any other colon writes an
        # alternate data stream.
        return fname.replace("/", "_").replace("\\", "_").replace(":", "_")

    def getBackupPath(self, comment : str = "", check_existing : bool = True):
        """Get the file path for a backup file for this series.
        
            Params:
                comment (str): an optional comment to add to the end of the filename.
                check_existing (bool): check for existing file and append numbers if exists
        """
        fname_list = []

        if self.getOption("backup_prefix"):
            s = self.getOption("backup_prefix_str")
            if s: fname_list.append(s)

        if self.getOption("backup_series"):
            fname_list.append(self.code)

        if self.getOption("backup_filename"):
            fname_list.append(self.name)
        
        if self.getOption("utc"):
            now = datetime.now(timezone.utc).replace(tzinfo=None)
        else:
            now = datetime.now()

        if self.getOption("backup_date"):
            date = now.strftime(self.getOption("backup_date_str"))
            fname_list.append(date)
        
        if self.getOption("backup_time"):
            time = now.strftime(self.getOption("backup_time_str"))
            fname_list.append(time)
        
        if self.getOption("backup_user"):
            fname_list.append(self.user)

        if self.getOption("backup_suffix"):
            s = self.getOption("backup_suffix_str")
            if s: fname_list.append(s)
        
        if comment:
            fname_list.append(comment)
        
        fname = Series.backupFileName(
            fname_list, self.getOption("backup_delimiter")
        )

        folder = self.backupFolder()
        fp = os.path.join(folder, fname)

        if check_existing and os.path.isfile(f"{fp}.jser"):
            n = 1
            while os.path.isfile(f"{fp}-{n:02d}.jser"):
                n += 1
            fp = f"{fp}-{n:02d}.jser"
        else:
            fp += ".jser"

        return fp
    
    def addUserCol(self, col_name : str, opts : list, log_event=True):
        """Add a user-defined column to the series.
        
            Params:
                col_name (str): the name of the column to add
                opts (list): the possible strings to put into the column
        """
        col_name = col_name.replace(" ", "_")
        for i, opt in enumerate(opts):
            opts[i] = opt.replace(" ", "_")
        
        # refuse to add if already exists
        if col_name in self.user_columns:
            return
        
        self.user_columns[col_name] = opts
        
        if log_event:
            self.addLog(None, None, f"Add user column {col_name}")
    
    def removeUserCol(self, col_name : str, log_event=True):
        """Remove a user-defined column.
        
            Params:
                col_name (str): the name of the column to remove
        """
        # reset first, so undo reverses only what this call changed
        self.palette_column_changes = []
        if col_name in self.user_columns:
            del(self.user_columns[col_name])

        # iterate through all object attributes and remove the column data
        for attrs in self.obj_attrs.values():
            if "user_columns" in attrs and col_name in attrs["user_columns"]:
                del(attrs["user_columns"][col_name])
        # a palette button's saved value for a deleted column goes with it
        for button, columns in list(self._paletteColumnDefaults()):
            if col_name in columns:
                self._notePaletteChange(button, (col_name, columns[col_name]), None)
                del columns[col_name]
                self._dropEmptyPaletteDefaults(button)
        
        if log_event:
            self.addLog(None, None, f"Delete user column {col_name}")
        
    def cleanObjDefaults(self, defaults):
        """A palette button's object defaults, keeping only custom column
        values this series can hold: a column it has, and one of that
        column's options. Groups are kept; drawing creates a missing group.

        A button imported from another series can carry values for columns
        this series lacks. They were never applied, but a later column renamed
        to the same name would take them over, with no undo to reverse it
        (fork #480 review)."""
        defaults = copyObjDefaults(defaults)
        if not defaults or not defaults.get("user_columns"):
            return defaults
        defaults["user_columns"] = {
            col: value for col, value in defaults["user_columns"].items()
            if value in self.user_columns.get(col, [])
        }
        return copyObjDefaults(defaults)

    def paletteToken(self, name : str) -> str:
        """An in-memory identity for the palette now called ``name``.

        It follows a palette through a tab rename and changes when a palette
        is created or replaced, so undo can tell the palette it edited from a
        new one that took its name. Never saved to the file.
        """
        tokens = self.__dict__.setdefault("palette_tokens", {})
        if name not in tokens:
            tokens[name] = uuid.uuid4().hex
        return tokens[name]

    def forgetPaletteToken(self, name : str):
        """Called when the palette under ``name`` is replaced."""
        self.__dict__.setdefault("palette_tokens", {}).pop(name, None)

    def _paletteColumnDefaults(self):
        """Every palette button's saved custom-column values (fork #419), as
        the dicts to edit in place, with the button's place in the palette."""
        for name, palette in self.palette_traces.items():
            for index, trace in enumerate(palette):
                defaults = getattr(trace, "obj_defaults", None)
                if defaults and defaults.get("user_columns"):
                    yield (name, index, trace), defaults["user_columns"]

    def _dropEmptyPaletteDefaults(self, button):
        _, _, trace = button
        trace.obj_defaults = copyObjDefaults(trace.obj_defaults)

    def _notePaletteChange(self, button, before, after):
        """Remember one button value a column edit changed, for undo.

        Kept by the button's place (palette name, index), not the Trace
        object: the palette editor and paste-to-button both put new Trace
        objects in place of the old ones, and undo must still find the button.
        ``before`` and ``after`` are (column, value) pairs, ``after`` None for
        a value removed. The GUI hands the list to the undo state right after
        the edit (SeriesStates.recordPaletteChanges), so undo reverses exactly
        these values and nothing else on the buttons.
        """
        name, index, _ = button
        self.palette_column_changes.append((self.paletteToken(name), index, before, after))

    def editUserCol(self, col_name : str, new_name : str, new_opts : list, log_event=True):
        """Edit a user-defined column.
        
            Params:
                col_name (str): the original name of the column
                new_name (str): the new name for the column
                new_opts (list): the new options for the column
        """
        # reset first, so a refused edit leaves nothing for undo to reverse
        self.palette_column_changes = []
        new_name = new_name.replace(" ", "_")
        for i, opt in enumerate(new_opts):
            new_opts[i] = opt.replace(" ", "_")

        # refuse to edit if column does not exist or if new name already exists
        if col_name not in self.user_columns:
            return
        if new_name != col_name and new_name in self.user_columns:
            return
        
        if col_name != new_name:
            # rename the column in the user_columns dict
            self.user_columns[new_name] = self.user_columns[col_name]
            del(self.user_columns[col_name])
            # rename the column in all obj attrs
            for attrs in self.obj_attrs.values():
                if "user_columns" in attrs and col_name in attrs["user_columns"]:
                    attrs["user_columns"][new_name] = attrs["user_columns"][col_name]
                    del(attrs["user_columns"][col_name])
            # and in every palette button's saved values, so a rename does not
            # quietly drop them
            for button, columns in list(self._paletteColumnDefaults()):
                if col_name in columns:
                    value = columns.pop(col_name)
                    # carry only a value that is still an option; a stale one
                    # would otherwise come back if the option is added again
                    if value in self.user_columns[new_name]:
                        columns[new_name] = value
                        self._notePaletteChange(button, (col_name, value), (new_name, value))
                    else:
                        self._notePaletteChange(button, (col_name, value), None)
                    self._dropEmptyPaletteDefaults(button)
        col_name = new_name

        if self.user_columns[col_name] != new_opts:
            # replace the options in the user_columns dict
            self.user_columns[col_name] = new_opts
            # remove old options from all obj attrs
            for attrs in self.obj_attrs.values():
                if "user_columns" in attrs and col_name in attrs["user_columns"]:
                    if attrs["user_columns"][col_name] not in new_opts:
                        del(attrs["user_columns"][col_name])
            # and from palette buttons, by the same rule: a value that is no
            # longer an option is cleared everywhere
            for button, columns in list(self._paletteColumnDefaults()):
                if col_name in columns and columns[col_name] not in new_opts:
                    self._notePaletteChange(button, (col_name, columns[col_name]), None)
                    del columns[col_name]
                    self._dropEmptyPaletteDefaults(button)
        
        if log_event:
            self.addLog(None, None, f"Edit user column {new_name}")
    
    def getUserColAttr(self, obj_name : str, col_name : str):
        """Get the user-defined column attribute of an object.

            Params:
                obj_name (str): the name of the object
                col_name (str): the name of the user-defined column
        """
        column_data = self.getAttr(obj_name, "user_columns")
        if col_name not in column_data:
            return None
        else:
            return column_data[col_name]
    
    def setUserColAttr(self, obj_name : str, col_name : str, value : str):
        """Set the user defined column attribute of an object.
        
            Params:
                obj_name (str): the name of the object
                col_name (str): the column of the object
                value (str): the value to set the object column attribute
        """
        value = value.replace(" ", "_")
        column_data = self.getAttr(obj_name, "user_columns")
        if value:
            column_data[col_name] = value
        elif not value and col_name in column_data:
            del(column_data[col_name])
        self.setAttr(obj_name, "user_columns", column_data)
    
    def exportUserColsText(self, out_fp : str):
        """Export the user columns to a text file."""
        s = ""
        for col_name, opts in self.user_columns.items():
            s += f"{col_name}: {', '.join(opts)}\n"
        with open(out_fp, "w", encoding="utf-8") as f:
            f.write(s)
    
    def importUserColsText(self, fp : str):
        """Import user columns from a text file."""
        # FORMAT:
        # name: option, option, option
        # name: option, option, option
        new_columns = {}
        # errors="replace": tolerate a user-columns file exported by an older
        # build under a non-UTF-8 locale instead of failing the import.
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        for line in lines:
            line = line.strip()
            # skip blank lines:
            if not line:
                continue
            try:
                col_name, opts_str = tuple(line.split(": "))
                col_name = col_name.replace(" ", "_")
                opts = opts_str.split(", ")
                opts = [opt.replace(" ", "_") for opt in opts]
                new_columns[col_name] = opts
            except:
                raise Exception("Incorrect user columns text formatting.")
        
        # update the user columns
        for col_name, opts in new_columns.items():
            if col_name not in self.user_columns:
                self.user_columns[col_name] = opts
    
    def deleteSections(self, section_numbers : list, log_event=True, save=True):
        """Delete sections in the series.

            Params:
                section_numbers (list): the section numbers to delete. Repeats
                    are collapsed; a number the series does not have raises
                    KeyError, and asking for every section raises ValueError,
                    both before anything is deleted.
                log_event (bool): True if the deletions should be logged
                save (bool): write the series file afterward (see
                    reorderSections)
        """
        # Normalize and validate the whole request before deleting anything.
        #
        # Every pass of the loop below removes a file and an index entry, and the
        # z-trace repointing only runs once the loop has finished, so a raise
        # part-way through leaves a series that is half deleted: section files
        # gone, z-traces still carrying points on sections that no longer exist,
        # and no route back, because the caller has already accepted the
        # no-undo warning and saved. A repeated section number produced exactly
        # that, since the second copy reached self.sections[snum] after the first
        # had removed it. Measured on a 5-section series, deleteSections([2, 2]):
        # KeyError, s.2 deleted, and all four z-traces left with a point on
        # section 2.
        #
        # Repeats are the caller's normal failure mode rather than a hypothetical
        # one: the section list is a multi-column, cell-selectable table, so a
        # selected row yielded the same section number once per column until
        # DataTable.selectedRows started de-duplicating by row. That fix belongs
        # where it is, but the caller is not the right place for this operation's
        # atomicity to live.
        self.refuseUnsettledWrite(self.hidden_dir, "Delete sections")
        snums = list(dict.fromkeys(section_numbers))
        missing = [snum for snum in snums if snum not in self.sections]
        if missing:
            raise KeyError(
                f"cannot delete section(s) {missing}: not in this series"
            )
        # A series with no sections cannot be saved or reopened, and the files
        # are gone once the loop below runs, so refuse before touching any.
        if snums and len(snums) == len(self.sections):
            raise ValueError("cannot delete every section in the series")

        from .section_read_ahead import READ_AHEAD
        READ_AHEAD.stop()

        # Read every file first. If a removal fails, the files already removed
        # are written back from these bytes (a stub's own bytes, for a stub),
        # and the index, object ids, log and z-traces are not touched: they
        # change only once every file is gone.
        wdir = self.getwdir()
        paths = {snum: os.path.join(wdir, self.sections[snum]) for snum in snums}
        kept = {}
        for snum, fp in paths.items():
            with open(fp, "rb") as f:
                kept[snum] = f.read()
        tried = []
        try:
            for snum in snums:
                # noted before the removal, so an interrupt right after it
                # still puts the file back
                tried.append(snum)
                os.remove(paths[snum])
        except BaseException as exc:
            lost = []
            for snum in tried:
                if os.path.lexists(paths[snum]):
                    continue  # never removed
                try:
                    _atomicWrite(paths[snum], kept[snum])
                except OSError:
                    lost.append(os.path.basename(paths[snum]))
            if lost:
                exc.add_note(
                    "Delete sections could not put these section files back: "
                    + ", ".join(lost)
                )
            raise

        for snum in snums:
            if snum in self._lazy:
                lazy_sections.forget(self, snum)  # it was a stub
            # delete link to file
            del(self.sections[snum])
            # and the object ids of its traces
            self.data.object_ids.dropSection(snum)
            if log_event:
                self.addLog(None, snum, "Delete section")

        # remove ztrace links to sections
        deleted = set(snums)
        for ztrace in self.ztraces.values():
            pts = []
            for pt in ztrace.points:
                if pt[2] not in deleted:
                    pts.append(pt)
            ztrace.points = pts

        if save:
            self.saveAfterRenumbering()

    def splitObjectNames(self, name : str) -> list:
        """The object names `splitObject` would write its traces into.

        Numbered `_1`..`_N` over the object's trace count, zero-padded to that
        count's width, which is exactly how the split loop below names them: it
        reads the same `data.getCount(name)` for its padding and walks the same
        1..N, so the two cannot drift apart.

            Params:
                name (str): the object that would be split
            Returns:
                (list): the destination names, empty if the object has no traces
        """
        count = self.data.getCount(name)

        if not count:  # None for an unknown object, 0 for an empty one
            return []

        digits = len(str(count))

        return [f"{name}_{n:0{digits}d}" for n in range(1, count + 1)]

    def splitObject(self, name : str, series_states=None, log_event=True):
        """Split an object into one object per trace.

        Refuses outright if any generated destination is locked. All-or-nothing
        for the same reason as `copyObjects`: a split is one operation, and
        splitting all of it but the traces that collide would be worse than not
        splitting at all.

            Params:
                name (str): the name of the object to split
            Returns:
                (set): the names of the new objects, empty if refused
        """
        if self.lockedDestinations(self.splitObjectNames(name)):
            return set()

        n = 1
        digits = len(str(self.data.getCount(name)))
        new_names = set()

        ## Get original obj attrs
        alignment, obj_groups, host = self.objects.getSourceAttrs(name)

        for snum, section in self.enumerateSections(
            message="Splitting object...",
            series_states=series_states,
            section_numbers=self.getObjectSections([name]),
            writes_after=True,
        ):
            if name in section.contours:
                traces = section.contours[name].getTraces()
                for trace in traces:
                    section.removeTrace(trace, log_event=False)
                    trace = trace.copy()
                    trace.name = f"{trace.name}_{n:0{digits}d}"
                    new_names.add(trace.name)  # keep track of all the new object names
                    section.addTrace(trace, log_event=False)
                    n += 1
                section.save()

        ## Assign original attrs to new objects
        cleared = self.objects.assignCopyAttrs({
            obj: (alignment, obj_groups, host) for obj in new_names
        })

        ## The sections were recorded before the new objects had hosts
        if series_states is not None:
            series_states.recordLinksMade(cleared)
        
        if log_event:
            self.addLog(name, None, "Split into individual objects per trace")
        
        # Drop the source's obj_attrs entry if the split emptied the object.
        #
        # The split leaves no traces under the source name, so the last
        # section.save() above reaches SeriesData.updateSection, which drops the
        # object from data["objects"] and calls removeObjAttrs(name) to clear its
        # group membership, its obj_attrs entry and its host_tree entry. addLog
        # then writes setAttr(name, "last_user", user), which re-creates
        # obj_attrs[name] *after* that cleanup, keyed on an object that no longer
        # exists. obj_attrs is serialized into the .jser, so the entry outlives
        # the session, accumulates one key per split, and re-attaches stale
        # provenance to any object later given this name.
        #
        # The log cannot simply be moved above the loop instead: updateSection
        # emits a "Delete object" log for the emptied source, and LogSet.addLog
        # drops every earlier log for that object name, so logging first would
        # lose the split event itself.
        #
        # deleteAllTraces and deleteObjects both end with a clean obj_attrs (the
        # same "Delete object" log is written by updateSection immediately before
        # removeObjAttrs, so their stamp is the one that gets cleared). A split
        # empties an object the same way and should leave the same nothing.
        if name not in self.data["objects"]:
            self.obj_attrs.pop(name, None)

        return new_names

    def setObjHosts(self, obj_names : list, host_names : list):
        """Set the host for object(s).
        
            Params:
                obj_names (list): the names of the objects with hosts to set
                host_name (list): the name of the host to set
        """
        # ensure that hosts exist
        for n in host_names:
            if n not in self.data["objects"]:
                raise Exception("Host object does not exist.")
        
        # check to ensure that objects are not hosts of each other
        for hn in host_names:
            if bool(set(obj_names) & set(self.getObjHosts(hn, traverse=True))):  # if any intersection exists between the two
                raise Exception("Objects cannot be hosts of each other.")

        for obj_name in obj_names:
            self.host_tree.clearHosts(obj_name)
            self.host_tree.add(obj_name, host_names.copy())
    
    def getObjHosts(self, obj_name : str, traverse=False, only_secondary=False):
        """Get the host(s) for an object.
        
            Params:
                obj_name (str): the name of the object to retreive the hosts for
                traverse (bool): True if all hosts should be returned
                only_secondary (bool): True if only secondary hosts should be included in the traverse
        """
        return self.host_tree.getHosts(obj_name, traverse, only_secondary)
    
    def clearObjHosts(self, obj_names : list):
        """Clear the host for object(s).
        
            Params:
                obj_names (list): the names of the objects whose hosts should be cleared
        """
        for obj_name in obj_names:
            self.host_tree.clearHosts(obj_name)
    
    def clearTracking(self):
        """Clear the tracking of modified ztraces and modified objects."""
        self.modified_ztraces = set()
        self.modified_objects = set()

    def initGroupViz(self) -> dict:
        """Get initial group visibility."""

        groups = self.object_groups.getGroupList()

        if not groups:
            
            return {}
        
        else:
            
            return {group: True for group in groups}

    def alignmentNames(self) -> set:
        """Every alignment name a section has.

        Series.alignments raises when the sections disagree, as they do after
        a section is inserted into a series with more than one alignment
        (Section.new gives it "default" alone). An alignment backup or copy
        keeps each section's own alignments (addAlignment), so the window's
        alignment menu and its series undo read the names here.
        """
        names = set()
        for section_data in self.data["sections"].values():
            names.update(section_data["tforms"])
        return names

    def sectionsWithoutAlignment(self, name : str) -> list:
        """The sections that lack an alignment, in order.

        A name in alignmentNames is taken, for a new name and for an
        object's pin, but the series can show it only when every section
        has it: the field and the lists read each section's transform in
        the series alignment. "no-alignment" is on every section.

            Params:
                name (str): the alignment
        """
        if name == "no-alignment":
            return []
        return sorted(
            snum for snum, section_data in self.data["sections"].items()
            if name not in section_data["tforms"]
        )

    @property
    def alignments(self):
        """Return the possible alignments for the series."""
        section_data_list = list(self.data["sections"].values())
        alignments = set(section_data_list[0]["tforms"].keys())
        for section_data in section_data_list[1:]:
            a = set(section_data["tforms"].keys())
            if alignments != a:
                raise Exception("Sections have differently named alignments.")
        return alignments
    
    @property
    def bc_profiles(self):
        """Return the possible brightness/contrast profiles for the series."""
        section_data_list = list(self.data["sections"].values())
        bc_profiles = set(section_data_list[0]["bc_profiles"].keys())
        for section_data in section_data_list[1:]:
            p = set(section_data["bc_profiles"].keys())
            if bc_profiles != p:
                raise Exception("Sections have differently named brightness/contrast profiles.")
        return bc_profiles

    def _repointBCProfile(self):
        """Point the displayed brightness/contrast profile at one every section has.

        Section.brightness and Section.contrast index bc_profiles by
        series.bc_profile, so a series whose sections lack that profile raises
        KeyError as soon as the field shows a section. A series saved while a
        profile rename was being undone was in that state: the sections had
        their old profile names back and the series file still named the new
        one. Such a save is refused now (seriesStep); a series already saved
        that way opens on the default profile, or on the first profile every
        section has. Sections that share no profile are left as they are: no
        name fits them all, and the error that follows names the one held.
        Called once the series data holds every section (__init__, openJser).
        """
        profiles = [
            set(d["bc_profiles"]) for d in self.data["sections"].values()
        ]
        if not profiles:
            return
        common = set.intersection(*profiles)
        if self.bc_profile in common or not common:
            return
        self.bc_profile = "default" if "default" in common else sorted(common)[0]

    
class SeriesIterator():

    def __init__(self, series : Series, show_progress : bool, message : str, series_states, breakable=True, section_numbers=None, eta=True, writes_after=False, load=None):
        """Create the series iterator object.

            Params:
                series (Series): the series object
                show_progress (bool): show progress dialog if True
                message (str): the message to show
                series_states (dict): section number : SectionStates (for use with GUI)
                breakable (bool): True if series state is breakable
                section_numbers (iterable): if given, restrict iteration to
                    these section numbers
                writes_after (bool): stop at the last progress update too
                    if the series closed (see Series.enumerateSections)

                load (callable): see Series.enumerateSections
        """
        self.series = series
        self.section = None
        # True once the loop body saves the section it was given
        self.written = False
        self.show_progress = show_progress
        self.message = message
        self.series_states = series_states
        self.section_subset = None if section_numbers is None else set(section_numbers)
        self.eta = eta
        self.writes_after = writes_after
        self.load = load
        if self.series_states is not None:
            self.series_states.addState(breakable)

    def __iter__(self):
        """Allow the user to iterate through the sections."""
        if self.section_subset is None:
            self.section_numbers = sorted(list(self.series.sections.keys()))
        else:
            # restrict to the requested subset (intersected with existing sections)
            self.section_numbers = sorted(
                n for n in self.section_subset if n in self.series.sections
            )
        self.sni = 0
        if self.show_progress:
            factory = self.series._progressReporterFactory()
            if self.eta:
                # every operation bar since fork #421 (the recolor was the
                # first, 2026-09-14); a factory that predates the flag still
                # works, without one
                try:
                    self.reporter = factory(text=self.message, cancel=False, eta=True)
                except TypeError:
                    self.reporter = factory(text=self.message, cancel=False)
            else:
                self.reporter = factory(text=self.message, cancel=False)
        return self
    
    def __next__(self):
        """Return the next section."""
        # update the series states of the previous section if requested
        self._recordSection()

        if self.sni < len(self.section_numbers):
            if self.show_progress:
                    self.reporter.set_progress(self.sni / len(self.section_numbers) * 100)
            # the progress update above, or the loop body, ran the event
            # loop, where another series can open and close this one
            if self.series.closed:
                done = self.sni
                total = len(self.section_numbers)
                raise SeriesClosedError(
                    f"Series {self.series.name} was closed while this ran: "
                    f"{self.message} It stopped part-way, after {done} of "
                    f"{total} sections."
                )
            snum = self.section_numbers[self.sni]
            if self.load is None:
                self.section = self.series.loadSection(snum)
            else:
                self.section = self.load(self.series, snum)
            self.sni += 1

            # check if states have been initialized
            if self.series_states:
                self.series_states[self.section]
            
            return snum, self.section
        
        else:
            if self.show_progress:
                # self.sni == len(self.section_numbers) here, so the fraction
                # is always 1 -- except for an empty subset (e.g. every
                # requested section was invalid), where it would be 0/0
                self.reporter.set_progress(100)
            # the last update, or the last section's loop body, ran the event
            # loop too. A pass that writes series data after its sections
            # would write it to a closed series and end as if it finished
            if self.writes_after and self.series.closed:
                total = len(self.section_numbers)
                raise SeriesClosedError(
                    f"Series {self.series.name} was closed while this ran: "
                    f"{self.message} It stopped part-way, after all {total} "
                    "sections and before the series data that goes with them."
                )
            raise StopIteration

    def _recordSection(self):
        """Add the last section's change to the undo history, once."""
        section, self.section = self.section, None
        self.written = False
        if self.series_states and section and section.isModified():
            self.series_states[section.n].addState(section, self.series)
            self.series_states.addSectionUndo(section.n)

    def sectionWritten(self, section):
        """Note that the loop body saved the section it was given."""
        if section is self.section:
            self.written = True

    def recordWritten(self):
        """Add the undo state of a section the pass wrote and stopped on.

        A loop body that raised or broke out after saving its section never
        reaches the __next__ that adds it. A change that was not written is
        left out: undo would put back a state the file never had.
        """
        if self.written:
            self._recordSection()

    def finishProgress(self):
        """Close the progress dialog, however the iteration ended.

        Idempotent, and called by enumerateSections' finally: the dialog is
        window-modal with no cancel button and closes only at 100%, so an
        iteration abandoned partway (a raise in the loop body, an early
        break) used to leave it blocking the window forever. Finishing an
        already-finished reporter just sets 100 again, which is harmless.
        """
        reporter = getattr(self, "reporter", None)
        if self.show_progress and reporter is not None:
            reporter.finish()
            self.reporter = None


def updateDictLists(d1 : dict, d2 : dict):
    """In the cases where two dictionaries have values as lists, combine the two lists for each value.

    Deduplication preserves first-seen order (d1's values, then d2's additions):
    these lists are the option sets shown for user-defined columns, so a stable
    order matters, and set() iteration order is not stable across processes.
    """
    d = deepcopy(d1)
    for k, l in d2.items():
        if k not in d:
            d[k] = []
        # d[k] + l, minus duplicates -- NOT set(l), which would discard d1's
        # values entirely for any key present in both dicts
        seen = set()
        d[k] = [v for v in d[k] + l if not (v in seen or seen.add(v))]
    return d
