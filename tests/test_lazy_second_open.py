"""A second, independent open of a .jser already open in this process (lazy_sections.py).

`Series.openJser` on a .jser whose working folder exists resumes that folder
(Import from series, or the 3D scene, choosing the open series' own file).
When the series open on it came from the local store, the folder holds its
stubs, and the resume fills them all (`presentFolder`): its Series reads
every section to list the objects. These show that the fill writes only the
bytes each stub names, so what the first open then does (page, save, close,
reopen) is byte for byte what one open alone does; and that a stub no source
holds fails the second open, rather than moving the first's folder aside as
for a folder a crash left.
"""
import errno
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

import pytest

from PyReconstruct.modules.datatypes import lazy_sections, local_stores, store_save
from PyReconstruct.modules.datatypes.hybrid_store import storePaths
from PyReconstruct.modules.datatypes.series import Series, SeriesOpenError

from test_hybrid_store import PARITY, SERIES_FILES
from test_hybrid_store import store_root  # noqa: F401  (fixture)
from test_store_open import _copy, _open
from test_store_open import switch_on  # noqa: F401  (fixture)
from test_store_save import log_clock  # noqa: F401  (fixture)
from test_lazy_sections import BAD_STUBS, _Quiet, _crash, _edit, _kept, _stubbed


def _folder(series) -> dict:
    """name -> bytes of every file in the series' working folder."""
    wdir = series.getwdir()
    return {name: Path(wdir, name).read_bytes() for name in sorted(os.listdir(wdir))}


## meta that holds a time or a path, which differ between two runs in two folders
TIMED_META = {
    "created_utc", "opened_utc", "imported_utc", "saved_utc", "jser_mtime_ns", "jser_path",
    "open_stats", lazy_sections.META_FOLDERS,
}


def _metaValue(key, value):
    """A meta value without the time or the file identity two runs differ by."""
    if isinstance(value, bytes):
        value = value.decode()
    if key == "keys_for" and value:
        return value.split(" ", 1)[1]  # "<UTC> <sha256>"
    if key == "open_splice" and value:
        doc = json.loads(value)
        doc.pop("stat_key", None)  # the file's inode and times
        return doc
    return value


def _rows(fp) -> dict:
    """What the .jser's store holds: section keys and section rows, by table."""
    db_fp = storePaths(str(fp))[0]
    if not os.path.exists(db_fp):
        return {}
    # read-only and without the store's lock: the series may hold it
    con = sqlite3.connect(Path(db_fp).as_uri() + "?mode=ro", uri=True)
    try:
        out = {}
        for (table,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall():
            if table == "meta":
                # times and the recorded folders; the folders are compared by name below
                out[table] = sorted(
                    repr((k, _metaValue(k, v))) for k, v in con.execute("SELECT * FROM meta").fetchall()
                    if k not in TIMED_META
                )
                continue
            out[table] = sorted(map(repr, con.execute(f"SELECT * FROM {table}").fetchall()))
        folders = con.execute(
            "SELECT value FROM meta WHERE key=?", (lazy_sections.META_FOLDERS,)
        ).fetchone()
        out["lazy_folders"] = [os.path.basename(f) for f in json.loads(folders[0] if folders and folders[0] else "[]")]
        return out
    finally:
        con.close()


def _run(fp, second, mode : str, monkeypatch, tmp_path):
    """Open fp; with `second`, open it again ("closed": and close that copy at
    once; "kept": keep it, page one section in it, write a .jser from it, and
    close it last). Then edit, Save, page every section and close the first.

    Returns what a test compares between runs.
    """
    monkeypatch.setenv(store_save.ENV_MODE, mode)
    series = _open(fp)
    stubs_before = _stubbed(series)
    folder_before = _folder(series)
    other = other_jser = None
    if second:
        other = _open(fp)
        assert other.getwdir() == series.getwdir()
        if second == "closed":
            other.close()
        else:
            other.loadSection(min(other.sections))
            other_jser = tmp_path / f"{fp.parent.name}-second.jser"
            other.saveJser(str(other_jser))
        assert os.path.isdir(series.getwdir())
    stubs_after = _stubbed(series)
    folder_after = _folder(series)
    edited = _edit(series)
    # Save before paging: one open alone still has the other sections as
    # stubs here; after a second open its resume has filled them
    if not series.saveToStore():
        series.saveJser()
    saved = fp.read_bytes()
    rows_saved = _rows(fp)
    # paging: every section loads, from its file or its stub
    loaded = {
        snum: sorted((name, len(c)) for name, c in series.loadSection(snum).contours.items())
        for snum in sorted(series.sections)
    }
    if other is not None and second == "kept":
        other.close()
    series.close()
    closed = fp.read_bytes()
    rows = _rows(fp)
    # reopen: every section as the Save left it
    again = _open(fp)
    try:
        for snum in sorted(again.sections):
            again.loadSection(snum)
        reopened = _folder(again)
    finally:
        again.close()
    return {
        "stubs_before": stubs_before,
        "stubs_after": stubs_after,
        "folder_before": folder_before,
        "folder_after": folder_after,
        "edited": edited,
        "loaded": loaded,
        "saved": saved,
        "rows_saved": rows_saved,
        "closed": closed,
        "rows": rows,
        "reopened": reopened,
        "other_jser": other_jser,
    }


SRC = [PARITY, SERIES_FILES[1]]
IDS = [p.stem for p in SRC]


@pytest.mark.parametrize("src", SRC, ids=IDS)
def test_a_second_open_fills_the_first_opens_stubs_with_the_bytes_they_name(src, tmp_path, switch_on, monkeypatch):  # noqa: F811
    # control: one open that pages every section, so fills every stub itself
    fp = _kept(_copy(src, tmp_path / "control"))
    one = _open(fp)
    try:
        for snum in sorted(one.sections):
            one.loadSection(snum)
        assert not one._lazy and _stubbed(one) == set()
        paged = _folder(one)
    finally:
        one.close()
    fp = _kept(_copy(src, tmp_path / "twice"))
    first = _open(fp)
    try:
        wdir = first.getwdir()
        assert _stubbed(first) == set(first.sections)
        assert lazy_sections.MARKER in os.listdir(wdir)
        keys = {
            snum: lazy_sections.readStub(os.path.join(wdir, name))["key"]
            for snum, name in first.sections.items()
        }
        second = _open(fp)
        try:
            assert second.getwdir() == wdir
            # every stub filled, the marker gone: the folder the control's paging leaves
            assert _stubbed(first) == set()
            assert _folder(first) == paged
            for snum, name in first.sections.items():
                assert hashlib.sha256(Path(wdir, name).read_bytes()).hexdigest() == keys[snum]
            # the first open still lists them; its loads find files, and write nothing
            assert first._lazy == set(first.sections)
        finally:
            second.close()
        filled = []
        real = lazy_sections.fill
        monkeypatch.setattr(
            lazy_sections, "fill", lambda fp_, *a, **k: real(fp_, *a, **k) and (filled.append(fp_) or True)
        )
        for snum in sorted(first.sections):
            first.loadSection(snum)
        assert filled == [] and not first._lazy
        assert _folder(first) == paged
    finally:
        first.close()


@pytest.mark.parametrize("second", ["closed", "kept"])
@pytest.mark.parametrize("mode", [store_save.MODE_STORE, store_save.MODE_JSER])
@pytest.mark.parametrize("src", SRC, ids=IDS)
def test_the_first_open_saves_and_reopens_the_same_bytes_with_or_without_a_second_open(
    src, mode, second, tmp_path, switch_on, log_clock, monkeypatch,  # noqa: F811
):
    control = _run(_kept(_copy(src, tmp_path / "control")), None, mode, monkeypatch, tmp_path)
    twice = _run(_kept(_copy(src, tmp_path / "twice")), second, mode, monkeypatch, tmp_path)
    assert control["stubs_before"] == twice["stubs_before"] != set()
    assert control["stubs_after"] == control["stubs_before"]
    # the second open filled every stub of the first
    assert twice["stubs_after"] == set()
    for k in ("edited", "loaded", "saved", "closed", "reopened"):
        assert control[k] == twice[k], k
    for k in ("rows_saved", "rows"):
        assert set(control[k]) == set(twice[k]), k
        for table in control[k]:
            a, b = control[k][table], twice[k][table]
            assert a == b, (k, table, sorted(set(a) - set(b)), sorted(set(b) - set(a)))


@pytest.mark.parametrize("src", SRC, ids=IDS)
def test_the_second_open_writes_the_jser_one_open_writes(src, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A .jser written from the second open, whose resume filled every stub,
    is the one a single open writes from its stubs, and reopens to the same
    sections."""
    fp = _kept(_copy(src, tmp_path / "control"))
    one = _open(fp)
    try:
        expected = tmp_path / "one.jser"
        one.saveJser(str(expected))
    finally:
        one.close()
    fp = _kept(_copy(src, tmp_path / "twice"))
    first = _open(fp)
    try:
        stubs = _stubbed(first)
        second = _open(fp)
        try:
            got = tmp_path / "second.jser"
            second.saveJser(str(got))
        finally:
            second.close()
        assert _stubbed(first) == set() and stubs
    finally:
        first.close()
    assert got.read_bytes() == expected.read_bytes()
    sections = []
    for path in (expected, got):
        copy = _copy(path, tmp_path / f"reopen-{path.stem}")
        series = _open(copy)
        try:
            sections.append({
                snum: sorted((n, len(c)) for n, c in series.loadSection(snum).contours.items())
                for snum in sorted(series.sections)
            })
        finally:
            series.close()
    assert sections[0] == sections[1]


def test_a_stub_no_source_holds_fails_the_second_open_and_never_moves_the_first_opens_folder(
    tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """Before the fix the second open set the first's live folder aside,
    unpacked a new one at its path from the .jser, and its close deleted
    that: the first open was left with no working folder."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    first = _open(fp)
    wdir = first.getwdir()
    try:
        before = _folder(first)

        def refuse(stub, *a, **k):
            raise lazy_sections.SectionUnavailable(f"section {stub['snum']} is in no source (test)")

        with monkeypatch.context() as m:
            m.setattr(lazy_sections, "sectionBytes", refuse)
            with pytest.raises(SeriesOpenError, match=_proven(fp)) as raised:
                _open(fp)
        assert isinstance(raised.value.__cause__, lazy_sections.SectionUnavailable)
        # nothing moved, nothing written
        assert sorted(os.listdir(fp.parent)) == [f".{fp.stem}", fp.name]
        assert _folder(first) == before
        # the first goes on: it pages, saves and closes as one open does
        for snum in sorted(first.sections):
            first.loadSection(snum)
        _edit(first)
        if not first.saveToStore():
            first.saveJser()
    finally:
        first.close()
    assert sorted(os.listdir(fp.parent)) == [fp.name]
    again = _open(fp)
    again.close()


def test_a_folder_a_crash_left_is_still_filled_at_resume(tmp_path, switch_on, monkeypatch):  # noqa: F811
    """No series open on it: the resume fills every stub first, as before."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    first = _open(fp)
    stubs = _stubbed(first)
    assert stubs
    store_save.release(first)  # what a crash leaves: no process holds the store
    first.leave_open = True
    first.close()
    assert not lazy_sections.heldOpen(first.getwdir())
    again = _open(fp)
    try:
        assert _stubbed(again) == set() and not again._lazy
        assert lazy_sections.MARKER not in os.listdir(again.getwdir())
    finally:
        again.close()


def _refuse(stub, *a, **k):
    raise lazy_sections.SectionUnavailable(f"section {stub['snum']} is in no source (test)")


def _proven(fp) -> str:
    """The refusal when the open series is proven to work in the folder."""
    return (
        rf"^{re.escape(fp.name)} is already open, and this second copy could not be "
        r"opened: section \d+ is in no source \(test\)\. The open series is unchanged\.$"
    )


def _unknown(fp) -> str:
    """The refusal when the open series' folder could not be compared."""
    return (
        rf"^{re.escape(fp.name)} could not be opened: section \d+ is in no source "
        r"\(test\)\. PyReconstruct could not check whether a series it has open uses "
        r"this file's working folder, so it left the folder in place\.$"
    )


def _goesOn(first, fp):
    """The first open pages, saves and closes as one open does; the .jser reopens."""
    for snum in sorted(first.sections):
        first.loadSection(snum)
    _edit(first)
    if not first.saveToStore():
        first.saveJser()
    first.close()
    assert sorted(os.listdir(fp.parent)) == [fp.name]
    again = _open(fp)
    try:
        for snum in sorted(again.sections):
            again.loadSection(snum)
    finally:
        again.close()


@pytest.mark.parametrize("fault", ["link gone", "stat error"])
def test_a_second_open_that_cannot_tell_the_folders_apart_never_moves_the_first_opens_folder(
    fault, tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """When the open series' folder cannot be compared with the one the second
    open resumes, they may be one folder: the second open fails, as for one
    that is. Before the fix the failed comparison counted as "not the same",
    and the first open's folder was set aside."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    link = tmp_path / "link"
    if fault == "link gone":
        # the first open through a link to the folder, which then goes away
        link.symlink_to(fp.parent, target_is_directory=True)
        first = _open(link / fp.name)
    else:
        first = _open(fp)
    wdir = Path(first.getwdir())
    assert os.path.samefile(wdir, fp.parent / wdir.name)
    try:
        before = _folder(first)
        with monkeypatch.context() as m:
            m.setattr(lazy_sections, "sectionBytes", _refuse)
            if fault == "link gone":
                link.rename(tmp_path / "away")
            else:
                real = os.path.samefile

                def samefile(a, b):
                    if Path(a).name == Path(b).name == wdir.name:
                        raise OSError(errno.EIO, "I/O error")
                    return real(a, b)

                m.setattr(os.path, "samefile", samefile)
            try:
                with pytest.raises(SeriesOpenError, match=_unknown(fp)) as raised:
                    _open(fp, _Quiet())
                assert "already open" not in str(raised.value)
            finally:
                if fault == "link gone":
                    (tmp_path / "away").rename(link)
        assert sorted(os.listdir(fp.parent)) == [f".{fp.stem}", fp.name]
        assert _folder(first) == before
        _goesOn(first, fp)
    finally:
        if not first.closed:
            first.close()


def test_a_first_open_that_pages_its_last_stub_during_a_failed_second_open_keeps_its_folder(
    tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """The first open fills its last stub between the second open's failed
    fill and its check: an open series with no stub left still works in the
    folder, so it is not moved aside. Before the fix only a series with stubs
    left counted."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    first = _open(fp)
    wdir = Path(first.getwdir())
    try:
        keys = {
            name: lazy_sections.readStub(str(wdir / name))["key"]
            for name in first.sections.values()
        }
        real = lazy_sections.sectionBytes
        paged = []

        def race(stub, *a, **k):
            # the first open pages every section with the real reader, then
            # the second open's fill fails
            with monkeypatch.context() as m:
                m.setattr(lazy_sections, "sectionBytes", real)
                for snum in sorted(first.sections):
                    first.loadSection(snum)
            paged.append(not first._lazy and not (wdir / lazy_sections.MARKER).exists())
            raise lazy_sections.SectionUnavailable(f"section {stub['snum']} is in no source (test)")

        with monkeypatch.context() as m:
            m.setattr(lazy_sections, "sectionBytes", race)
            with pytest.raises(SeriesOpenError, match=_proven(fp)):
                _open(fp, _Quiet())
        # the first had no stub left when the second open checked
        assert paged == [True]
        assert sorted(os.listdir(fp.parent)) == [f".{fp.stem}", fp.name]
        for name, key in keys.items():
            assert hashlib.sha256((wdir / name).read_bytes()).hexdigest() == key
        _goesOn(first, fp)
    finally:
        if not first.closed:
            first.close()


def test_a_folder_a_crash_left_is_set_aside_while_another_series_is_open(tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A series open in this process does not keep another .jser's crashed
    folder in place: a stub there that cannot be filled sets it aside whole,
    and the .jser opens, as with no series open."""
    live_fp = _kept(_copy(PARITY, tmp_path / "live"))
    live = _open(live_fp)
    try:
        live_before = _folder(live)
        assert live._lazy
        fp = _kept(_copy(PARITY, tmp_path / "crashed"))
        crashed = _open(fp)
        wdir = Path(crashed.getwdir())
        _crash(crashed)
        # the first stub, so none is filled before it
        Path(wdir, f"{fp.stem}.0").write_bytes(BAD_STUBS["truncated"])
        before = {p.name: p.read_bytes() for p in wdir.iterdir()}
        asker = _Quiet()
        opened = _open(fp, notifier=asker)
        try:
            for snum in opened.sections:
                opened.loadSection(snum)
        finally:
            opened.close()
        aside = [p for p in wdir.parent.iterdir() if p.name.startswith(f"{wdir.name}.lazy-")]
        assert len(aside) == 1 and {p.name: p.read_bytes() for p in aside[0].iterdir()} == before
        assert len(asker.told) == 1 and str(aside[0]) in asker.told[0]
        # the open series is untouched
        assert _folder(live) == live_before
    finally:
        live.close()


def test_an_open_that_failed_part_way_keeps_no_crash_folder_in_place(tmp_path, switch_on, monkeypatch):  # noqa: F811
    """An open of another .jser fails after its Series is built: its folder is
    removed, but the Series lives on (here kept; in the app until garbage
    collection). It is not an open series, so it never keeps a crash folder
    in place. Before the fix it stayed registered, its missing folder could
    not be compared, and the crash folder's .jser was refused as open."""
    other_fp = _kept(_copy(PARITY, tmp_path / "other"))
    built = []

    def fail(self):
        built.append(self)
        raise RuntimeError("stopped part way (test)")

    with monkeypatch.context() as m:
        m.setattr(Series, "_repointBCProfile", fail)
        with pytest.raises(RuntimeError, match="stopped part way"):
            _open(other_fp)
    # the failed Series, kept alive, is not closed and has no folder
    [failed] = built
    assert not failed.closed and failed._lazy
    assert not os.path.exists(failed.getwdir())

    fp = _kept(_copy(PARITY, tmp_path / "crashed"))
    crashed = _open(fp)
    wdir = Path(crashed.getwdir())
    _crash(crashed)
    # the first stub, so none is filled before it
    Path(wdir, f"{fp.stem}.0").write_bytes(BAD_STUBS["truncated"])
    before = {p.name: p.read_bytes() for p in wdir.iterdir()}
    asker = _Quiet()
    opened = _open(fp, notifier=asker)
    try:
        for snum in opened.sections:
            opened.loadSection(snum)
    finally:
        opened.close()
    aside = [p for p in wdir.parent.iterdir() if p.name.startswith(f"{wdir.name}.lazy-")]
    assert len(aside) == 1 and {p.name: p.read_bytes() for p in aside[0].iterdir()} == before
    assert len(asker.told) == 1 and str(aside[0]) in asker.told[0]
    assert built == [failed]  # still alive to the end


def test_with_the_store_off_a_second_open_writes_nothing(tmp_path, store_root, monkeypatch):  # noqa: F811
    """No store, no stubs: the second open resumes the folder as it always did."""
    monkeypatch.delenv(local_stores.ENV_SWITCH, raising=False)
    fp = _copy(PARITY, tmp_path / "s")
    first = _open(fp)
    try:
        assert not first._lazy and _stubbed(first) == set()
        before = _folder(first)
        second = _open(fp)
        try:
            assert second.getwdir() == first.getwdir() and not second._lazy
            assert _folder(first) == before
        finally:
            second.close()
        assert _folder(first) == before
    finally:
        first.close()
