"""Section files written on first need after an open from the local store (lazy_sections.py).

An open from the store writes a stub for each section the store holds as its
working file, and the first load of a section writes its file. Everything a
series does after that open must give the bytes it gives when every section
file is written at open, so most of these run the same steps both ways and
compare the files and the .jser.
"""
import contextlib
import hashlib
import io
import json
import os
import random
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tarfile
import threading
from pathlib import Path

import numpy as np
import pytest

from PyReconstruct.modules.constants import fast_dumps, fast_loads
from PyReconstruct.modules.datatypes import lazy_sections, local_stores, store_open, store_save
from PyReconstruct.modules.datatypes.hybrid_store import HybridStore, storePaths
from PyReconstruct.modules.datatypes.series import SeriesSaveError
from PyReconstruct.modules.datatypes.series_data import SeriesData

from test_hybrid_store import PARITY, SERIES_FILES, _edge_series, _keyed, full_field_series, legacy_series
from test_hybrid_store import store_root  # noqa: F401  (fixture)
from test_store_open import (
    SOURCES, _NoDialog, _built_sections, _copy, _getters, _open, _today, rich_series,
)
from test_store_open import notes, switch_on  # noqa: F401  (fixture)
# one minute for every history line, so the lazy and eager runs log the same time
from test_store_save import log_clock  # noqa: F401  (fixture)


def _kept(src):
    """src after a first open that keeps it in its store."""
    _open(src).close()
    return src


def _eager(m):
    """The eager arm: an open from the store that writes every section file."""
    m.setattr(lazy_sections, "stubs", lambda held: {})


def _stubbed(series) -> set:
    wdir = series.getwdir()
    return {
        snum for snum, name in series.sections.items()
        if Path(wdir, name).read_bytes().startswith(lazy_sections.MAGIC)
    }


def _fills(m) -> list:
    """A list that gets the path of every stub filled from now on."""
    filled = []
    real = lazy_sections.fill

    def counting(fp, *a, **k):
        done = real(fp, *a, **k)
        if done:
            filled.append(fp)
        return done

    m.setattr(lazy_sections, "fill", counting)
    return filled


def _keyed_series(folder) -> Path:
    """The parity series with two rows carrying saved ids, in both fill-mode spellings."""
    doc = json.loads(PARITY.read_bytes())
    snum = next(i for i, s in enumerate(doc["sections"]) if s and "dendrite01" in s["contours"])
    rows = doc["sections"][snum]["contours"]["dendrite01"]
    rows[0] = _keyed(rows[0], "zzSTORE0001", "fill_mode")
    rows[1] = _keyed(rows[1], "zzSTORE0002", "mode")
    fp = Path(folder) / "ids.jser"
    fp.write_text(json.dumps(doc))
    return fp


LOAD_SOURCES = {
    **SOURCES,
    "keyed-rows": _keyed_series,
    "int-coordinate": lambda folder: _edge_series(folder, "coordinate", "int-2^63-1", False),
}


@pytest.fixture(params=sorted(LOAD_SOURCES))
def load_src(request, tmp_path):
    folder = tmp_path / "src"
    folder.mkdir()
    return LOAD_SOURCES[request.param](folder)


def _edit(series):
    """One edit: a trace deleted from the first section with traces, saved to its file."""
    for snum in sorted(series.sections):
        section = series.loadSection(snum)
        traces = [t for c in section.contours.values() for t in c]
        if traces:
            section.deleteTraces([traces[0]])
            section.save()
            return snum
    raise AssertionError("no section has a trace")


def _crash(series):
    """What a crash leaves: the working folder, and a store no process holds."""
    store_save.release(series)
    series.leave_open = True
    series.close()


class _Quiet:
    """A notifier that answers yes and keeps what it was told."""

    def __init__(self):
        self.told = []

    def confirm(self, *a, **k):
        return True

    def notify(self, message, *a, **k):
        self.told.append(message)
        return True


# ---------------------------------------------------------------------------
# the reopen writes stubs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("make", [
    *(lambda folder, p=p: _copy(p, folder) for p in SERIES_FILES),
    legacy_series, full_field_series, lambda folder: rich_series(folder, partial=False),
], ids=[p.stem for p in SERIES_FILES] + ["legacy", "fields", "rich"])
def test_a_reopen_writes_a_stub_for_every_section_and_no_section_json(make, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    src = _kept(make(tmp_path))
    built = _built_sections(monkeypatch)
    series = _open(src, notifier=_NoDialog())
    try:
        assert built == []
        wdir = series.getwdir()
        assert _stubbed(series) == set(series.sections)
        assert sorted(os.listdir(wdir)) == sorted(
            [*series.sections.values(), f"{series.name}.ser", "existing_log.csv", lazy_sections.MARKER]
        )
        db_fp = storePaths(str(src))[0]
        for snum, name in series.sections.items():
            fp = Path(wdir, name)
            assert fp.stat().st_size < 1024
            stub = lazy_sections.readStub(str(fp))
            assert stub["snum"] == snum and stub["store"] == os.path.basename(db_fp)
            assert len(bytes.fromhex(stub["key"])) == 32
        # the object list, from the stored numbers, equals a full refresh
        from_store = _getters(series.data)
        refreshed = SeriesData(series)
        refreshed.refresh(show_progress=False)
        assert from_store == _getters(refreshed)
    finally:
        series.close()
    assert notes == []


def test_a_section_the_store_holds_otherwise_than_its_file_is_written_at_reopen(tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "s"))
    snum = 1
    store = HybridStore.forJser(str(src))
    try:
        store.con.execute("UPDATE section_key SET as_working=0 WHERE snum=?", (snum,))
    finally:
        store.close()
    expected = _today(src, tmp_path, monkeypatch)["files"]
    series = _open(src)
    try:
        assert _stubbed(series) == set(series.sections) - {snum}
        name = series.sections[snum]
        assert Path(series.getwdir(), name).read_bytes() == expected[name]
    finally:
        series.close()


# ---------------------------------------------------------------------------
# a load fills its own section, as the eager open wrote it
# ---------------------------------------------------------------------------

def _ids(section) -> list:
    return [
        (name, section.traceID(t)) for name, contour in section.contours.items() for t in contour
    ] + [section.trace_ids_trusted]


def test_a_load_fills_only_its_section_with_the_eager_bytes_and_ids(load_src, tmp_path, switch_on, monkeypatch):  # noqa: F811
    expected = _today(load_src, tmp_path, monkeypatch)["files"]
    with monkeypatch.context() as m:
        m.delenv(store_open.ENV_SWITCH)
        today = _open(_copy(load_src, tmp_path / "today-ids"))
    _kept(load_src)
    series = _open(load_src)
    try:
        wdir = series.getwdir()
        for snum in sorted(series.sections):
            name = series.sections[snum]
            key = lazy_sections.readStub(os.path.join(wdir, name))["key"]
            before = _stubbed(series)
            section = series.loadSection(snum)
            assert before - _stubbed(series) == {snum}
            data = Path(wdir, name).read_bytes()
            assert data == expected[name]
            assert hashlib.sha256(data).hexdigest() == key
            assert _ids(section) == _ids(today.loadSection(snum))
        assert lazy_sections.MARKER not in os.listdir(wdir)
    finally:
        series.close()
        today.close()


# ---------------------------------------------------------------------------
# Save, close and backup write the eager bytes, and fill nothing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [store_save.MODE_STORE, store_save.MODE_JSER])
def test_one_edit_saved_and_closed_writes_the_eager_bytes_and_fills_nothing(mode, tmp_path, switch_on, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store_save.ENV_MODE, mode)

    def run(sub, lazy):
        fp = _kept(_copy(PARITY, tmp_path / sub))
        with monkeypatch.context() as m:
            if not lazy:
                _eager(m)
            series = _open(fp)
            if lazy:
                assert _stubbed(series) == set(series.sections)
            _edit(series)
            filled = _fills(m)
            if not series.saveToStore():
                series.saveJser()
            saved = fp.read_bytes()
            backup = tmp_path / sub / "backup.jser"
            series.saveJser(str(backup))
            fills = list(filled)
            series.close()
        return saved, fp.read_bytes(), backup.read_bytes(), fills

    lazy = run("lazy", True)
    eager = run("eager", False)
    assert lazy[3] == []
    assert lazy[:3] == eager[:3]


@pytest.mark.parametrize("changed", [False, True], ids=["as-saved", "changed-in-the-store"])
def test_a_save_loads_a_stubbed_section_only_when_the_store_s_bytes_are_not_its_file(
    changed, tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_JSER)
    fp = _saved_by_this_app(tmp_path)
    expected = fp.read_bytes()
    series = _open(fp)
    try:
        assert _stubbed(series) == set(series.sections)
        if changed:
            _tamper_store(fp, 1)
        # nothing to copy from, as after an open that updated the sections
        series._jser_splice_index = None
        loaded = []
        real = lazy_sections.sectionBytes
        monkeypatch.setattr(
            lazy_sections, "sectionBytes",
            lambda stub, *a: loaded.append(stub["snum"]) or real(stub, *a),
        )
        out = tmp_path / "out.jser"
        series.saveJser(str(out))
        assert loaded == ([1] if changed else [])
        assert fast_loads(out.read_bytes())["sections"] == fast_loads(expected)["sections"]
        assert out.read_bytes().partition(b'],"series":')[0] == expected.partition(b'],"series":')[0]
    finally:
        _crash(series)


def test_a_save_refuses_a_store_section_unlocked_since_the_open_as_a_load_does(
    tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """A stub's file holds the section with its alignment locked, so a stub
    that names the store's unlocked bytes names no file an open would write."""
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_JSER)
    series = _open(_saved_by_this_app(tmp_path), notifier=_Quiet())
    try:
        store = series._local_store.store
        header = fast_loads(store.con.execute("SELECT header FROM section WHERE snum=1").fetchone()[0])
        header["align_locked"] = False
        store.con.execute("UPDATE section SET header=? WHERE snum=1", (fast_dumps(header),))
        stub_fp = str(Path(series.getwdir()) / series.sections[1])
        stub = lazy_sections.readStub(stub_fp)
        key = hashlib.sha256(fast_dumps(store.readSection(1))).hexdigest()
        lazy_sections.writeStub(stub_fp, dict(stub, key=key))
        series._jser_splice_index = None
        out = tmp_path / "out.jser"
        with pytest.raises(SeriesSaveError):
            series.saveJser(str(out))
        assert not out.exists()
    finally:
        _crash(series)


# ---------------------------------------------------------------------------
# Save As
# ---------------------------------------------------------------------------

def test_save_as_fills_every_stub_before_the_store_is_let_go(tmp_path, switch_on, monkeypatch):  # noqa: F811

    def run(sub, lazy):
        fp = _kept(_copy(PARITY, tmp_path / sub))
        old = fp.read_bytes()
        new = tmp_path / sub / "elsewhere" / "renamed.jser"
        new.parent.mkdir()
        with monkeypatch.context() as m:
            if not lazy:
                _eager(m)
            series = _open(fp)
            stubs_at_release = []
            real_release = store_save.release

            def release(s):
                stubs_at_release.append(_stubbed(s))
                real_release(s)

            m.setattr(store_save, "release", release)
            series.move(str(new))
            series.saveJser()
            assert stubs_at_release == [set()]
            assert not series._lazy and _stubbed(series) == set()
            series.close()
        assert fp.read_bytes() == old
        return new.read_bytes()

    assert run("lazy", True) == run("eager", False)


# ---------------------------------------------------------------------------
# renumbering
# ---------------------------------------------------------------------------

def test_insert_reorder_and_delete_then_save_write_the_eager_bytes(tmp_path, switch_on, monkeypatch):  # noqa: F811

    def run(sub, lazy):
        fp = _kept(_copy(SERIES_FILES[1], tmp_path / sub))
        with monkeypatch.context() as m:
            if not lazy:
                _eager(m)
            series = _open(fp)
            snums = sorted(series.sections)
            src = series.loadSection(snums[0]).src
            series.insertSection(snums[len(snums) // 2], src, 0.00254, 0.05)
            snums = sorted(series.sections)
            # a section below the insert: not renumbered, so still a stub
            if lazy:
                assert snums[1] in series._lazy
            series.deleteSections([snums[1]])
            snums = sorted(series.sections)
            swap = {s: s for s in snums}
            swap[snums[1]], swap[snums[2]] = snums[2], snums[1]
            series.reorderSections(swap)
            if not series.saveToStore():
                series.saveJser()
            series.close()
        return fp.read_bytes()

    assert run("lazy", True) == run("eager", False)


# ---------------------------------------------------------------------------
# worker threads
# ---------------------------------------------------------------------------

def test_stubs_fill_on_worker_threads(tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = SERIES_FILES[1]
    expected = _today(src, tmp_path, monkeypatch)["files"]
    fp = _kept(_copy(src, tmp_path / "s"))
    series = _open(fp)
    errors = []
    try:
        def load(snum):
            try:
                series.loadSection(snum)
            except BaseException as e:  # noqa: BLE001  (reported below)
                errors.append(e)

        # every section, each from two threads at once
        threads = [threading.Thread(target=load, args=(s,)) for s in sorted(series.sections) * 2]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        wdir = series.getwdir()
        assert {n: Path(wdir, n).read_bytes() for n in series.sections.values()} == {
            n: expected[n] for n in series.sections.values()
        }
        assert not list(Path(wdir).glob(".fill-*.tmp"))
    finally:
        series.close()


def test_a_zarr_export_and_a_labels_import_give_the_eager_output(qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    zarr = pytest.importorskip("zarr")
    from PyReconstruct.modules.backend.autoseg import conversions

    def run(sub, lazy):
        fp = _kept(_copy(PARITY, tmp_path / sub))
        with monkeypatch.context() as m:
            if not lazy:
                _eager(m)
            series = _open(fp)
            try:
                snums = sorted(series.sections)
                out = conversions.seriesToZarr(
                    series, snums, 0.01, [0.0, 0.0, 0.5, 0.5], data_fp=str(tmp_path / sub / "out.zarr"),
                )
                assert out is not None
                group = "lazy_test"
                for name in list(series.data.objects):
                    series.object_groups.add(group, name)
                assert conversions.seriesToLabels(series, out, group=group, img_mag=0.01)
                if lazy:
                    # the import on a fresh lazy reopen, every section a stub
                    series.close()
                    series = _open(fp)
                    assert _stubbed(series) == set(series.sections)
                assert conversions.labelsToObjects(series, out, f"labels_{group}")
                series.presentAllSections()
                wdir = series.getwdir()
                files = {n: Path(wdir, n).read_bytes() for n in series.sections.values()}
                data = zarr.open(out, "r")
                arrays = {k: np.asarray(data[k]).tobytes() for k in sorted(data.array_keys())}
            finally:
                series.close()
        return files, arrays

    lazy = run("lazy", True)
    eager = run("eager", False)
    assert lazy[1] == eager[1]
    assert lazy[0] == eager[0]


# ---------------------------------------------------------------------------
# a store copy that no longer matches its stub
# ---------------------------------------------------------------------------

def _tamper_store(fp, snum):
    """Change section snum in the store, behind the series' back."""
    db_fp = storePaths(str(fp))[0]
    con = sqlite3.connect(db_fp, isolation_level=None)
    try:
        con.execute("PRAGMA busy_timeout=5000")
        (header,) = con.execute("SELECT header FROM section WHERE snum=?", (snum,)).fetchone()
        doc = fast_loads(header)
        doc["thickness"] = 0.123
        con.execute("UPDATE section SET header=? WHERE snum=?", (fast_dumps(doc), snum))
    finally:
        con.close()


def _saved_by_this_app(tmp_path):
    """A kept series whose .jser this app wrote, so its stubs carry a range."""
    fp = _copy(PARITY, tmp_path / "s")
    series = _open(fp)
    series.saveJser()
    series.close()
    return fp


def test_a_stub_whose_store_copy_changed_fills_from_the_jser(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _saved_by_this_app(tmp_path)
    expected = _today(fp, tmp_path, monkeypatch)["files"]
    series = _open(fp)
    try:
        snum = 1
        name = series.sections[snum]
        assert lazy_sections.readStub(os.path.join(series.getwdir(), name))["range"] is not None
        _tamper_store(fp, snum)
        series.loadSection(snum)
        assert Path(series.getwdir(), name).read_bytes() == expected[name]
    finally:
        series.close()


def test_a_stub_no_source_matches_is_kept_and_a_save_of_the_jser_refuses(tmp_path, switch_on, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_JSER)
    fp = _saved_by_this_app(tmp_path)
    series = _open(fp)
    series.setNotifier(_Quiet())
    try:
        snum = 1
        stub_fp = Path(series.getwdir(), series.sections[snum])
        stub_bytes = stub_fp.read_bytes()
        offset, length = lazy_sections.readStub(str(stub_fp))["range"]
        _tamper_store(fp, snum)
        # the .jser's bytes at that range change too
        with open(fp, "r+b") as f:
            f.seek(offset + length // 2)
            byte = f.read(1)
            f.seek(offset + length // 2)
            f.write(b"0" if byte != b"0" else b"1")
        jser_bytes = fp.read_bytes()
        with pytest.raises(lazy_sections.SectionUnavailable):
            series.loadSection(snum)
        assert stub_fp.read_bytes() == stub_bytes
        assert not list(Path(series.getwdir()).glob(".fill-*.tmp"))
        with pytest.raises(SeriesSaveError):
            series.saveJser()
        assert fp.read_bytes() == jser_bytes
    finally:
        _crash(series)


# ---------------------------------------------------------------------------
# a resumed folder
# ---------------------------------------------------------------------------

def test_a_crashed_lazy_folder_is_filled_and_resumed_with_the_switch_off(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    expected = _today(fp, tmp_path, monkeypatch)["files"]
    series = _open(fp)
    edited = _edit(series)
    series.save()
    edited_name = series.sections[edited]
    edited_bytes = Path(series.getwdir(), edited_name).read_bytes()
    wdir = series.getwdir()
    _crash(series)
    monkeypatch.delenv(store_open.ENV_SWITCH)
    resumed = _open(fp, notifier=_NoDialog())
    try:
        assert resumed.getwdir() == wdir
        files = {n: Path(wdir, n).read_bytes() for n in resumed.sections.values()}
        assert files.pop(edited_name) == edited_bytes
        assert files == {n: expected[n] for n in files}
        assert lazy_sections.MARKER not in os.listdir(wdir)
        for snum in resumed.sections:
            resumed.loadSection(snum)
    finally:
        resumed.close()


def test_a_crashed_lazy_folder_no_source_matches_is_set_aside_whole(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    wdir = Path(series.getwdir())
    _crash(series)
    before = {p.name: p.read_bytes() for p in wdir.iterdir()}
    # the store gone, and the stubs name no range of the .jser
    for p in Path(switch_on).iterdir():
        if p.is_file():
            p.unlink()
    asker = _Quiet()
    monkeypatch.delenv(store_open.ENV_SWITCH)
    opened = _open(fp, notifier=asker)
    try:
        assert opened.getwdir() == str(wdir)
        assert _stubbed(opened) == set()
    finally:
        opened.close()
    aside = [p for p in wdir.parent.iterdir() if p.name.startswith(f"{wdir.name}.lazy-")]
    assert len(aside) == 1
    assert {p.name: p.read_bytes() for p in aside[0].iterdir()} == before
    assert len(asker.told) == 1 and str(aside[0]) in asker.told[0]


# ---------------------------------------------------------------------------
# an older build given a lazy folder
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[1]

_OLD_BUILD_DRIVER = '''\
"""Take up a working folder as this build does, then Save its .jser."""
import json, os, sys, traceback

# v1.24.0 imports orjson. Without it, Save rewrites the .ser with stdlib
# spacing before it encounters the stub. Supply the patched compact writer
# under the old name only in this child process.
import meteorjson
sys.modules["orjson"] = meteorjson

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6 import QtCore


class _NoSettings:
    """Keeps this process away from the real settings."""

    def __init__(self, *a, **k):
        raise RuntimeError("QSettings is blocked here")


QtCore.QSettings = _NoSettings

import PyReconstruct
from PyReconstruct.modules.backend.settings_store import DictSettingsStore, set_default_settings_store
from PyReconstruct.modules.constants import fast_json
from PyReconstruct.modules.datatypes.series import Series

assert fast_json.orjson is meteorjson
set_default_settings_store(DictSettingsStore())
jser_fp, result_fp = sys.argv[1], sys.argv[2]
stem = os.path.splitext(os.path.basename(jser_fp))[0]
wdir = os.path.join(os.path.dirname(jser_fp), "." + stem)
got = {"package": PyReconstruct.__file__}


def attempt(key, step):
    """got[key]: None when the step finished, else what stopped it."""
    got[key] = None
    try:
        step()
    except Exception as e:
        got[key] = {
            "error": type(e).__name__, "value_error": isinstance(e, ValueError),
            "text": str(e)[:300], "trace": traceback.format_exc()[-1500:],
        }


# opening the .jser, or answering yes to its unsaved work, builds a Series from the
# folder listing and reads every section
attempt("open", lambda: Series.openJser(jser_fp))

# a Series from the same listing that has read no section, then a Save
def save():
    sections = {}
    for name in os.listdir(wdir):
        ext = name.rsplit(".", 1)[-1]
        if "." in name and ext.isnumeric():
            sections[int(ext)] = name
    series = Series(os.path.join(wdir, stem + ".ser"), sections, get_series_data=False)
    series.jser_fp = jser_fp
    series.saveJser()


attempt("save", save)
with open(result_fp, "w", encoding="utf-8") as f:
    json.dump(got, f)
'''


def _extract(tag, tmp_path) -> Path:
    """`git archive` of a tag, or a skip saying why."""
    proc = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", tag], capture_output=True)
    if proc.returncode != 0:
        pytest.skip(f"cannot git archive {tag}: {proc.stderr.decode('utf-8', 'replace')[:200]}")
    dest = tmp_path / f"build-{tag}"
    dest.mkdir()
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
        try:
            archive.extractall(dest, filter="data")
        except TypeError:  # pragma: no cover - Python < 3.12
            archive.extractall(dest)
    return dest


def _files(folder) -> dict:
    return {p.name: p.read_bytes() for p in Path(folder).iterdir()}


@pytest.mark.parametrize("tag", ["v1.24.0"])
def test_an_older_build_given_a_lazy_folder_writes_no_jser(tag, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """v1.24.0 reads each section file as JSON: it cannot open the folder, and its Save refuses."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    _edit(series)
    wdir = series.getwdir()
    assert _stubbed(series)
    _crash(series)
    jser, folder = fp.read_bytes(), _files(wdir)

    build = _extract(tag, tmp_path)
    (build / "_driver.py").write_text(_OLD_BUILD_DRIVER, encoding="utf-8")
    result = tmp_path / "result.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYRECON_")}
    proc = subprocess.run(
        [sys.executable, "_driver.py", str(fp), str(result)],
        cwd=str(build), env=env, capture_output=True, timeout=300,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-2000:]
    got = json.loads(result.read_bytes())
    assert str(build) in got["package"]
    # the open stops at a stub, read as JSON
    assert got["open"] and got["open"]["value_error"], got["open"]
    # the Save refuses at a stub
    assert got["save"] and got["save"]["error"] == "SeriesSaveError", got["save"]
    assert "could not be read" in got["save"]["text"], got["save"]
    assert fp.read_bytes() == jser
    assert _files(wdir) == folder


# ---------------------------------------------------------------------------
# cleanup, and letting go of the store
# ---------------------------------------------------------------------------

def test_cleanup_keeps_a_clean_store_a_folder_s_stubs_need(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    _crash(series)
    root = local_stores.storeFolder()
    name = os.path.basename(storePaths(str(fp))[0])
    state = local_stores.removeIfClean(root, name)
    assert not state.clean and state.why == local_stores.STUBS
    assert os.path.isfile(os.path.join(root, name))
    # once the folder holds no stub, the same store is clean
    shutil.rmtree(Path(fp).parent / f".{Path(fp).stem}")
    assert local_stores.removeIfClean(root, name).clean


@pytest.mark.parametrize("how", ["give-up", "turn-off"])
def test_letting_go_of_the_store_mid_session_fills_every_stub_first(how, tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    try:
        stubs_at_release = []
        real_release = store_save.release

        def release(s):
            stubs_at_release.append(_stubbed(s))
            real_release(s)

        monkeypatch.setattr(store_save, "release", release)
        if how == "give-up":
            store_save._giveUp(series, store_save.heldStore(series), OSError("a test"))
        else:
            local_stores.turnOff(series)
        assert stubs_at_release == [set()]
        assert store_save.heldStore(series) is None
        assert not series._lazy
    finally:
        series.close()


def _remove_if_clean(fp):
    root = local_stores.storeFolder()
    name = os.path.basename(storePaths(str(fp))[0])
    return local_stores.removeIfClean(root, name), os.path.join(root, name)


def test_cleanup_keeps_the_store_of_a_folder_opened_through_a_link(tmp_path, switch_on, monkeypatch):  # noqa: F811
    real = _copy(PARITY, tmp_path / "real")
    (tmp_path / "alias").mkdir()
    alias = tmp_path / "alias" / "linked.jser"
    alias.symlink_to(real)
    _kept(alias)
    series = _open(alias)
    edited = _edit(series)
    series.save()
    wdir = Path(series.getwdir())
    assert wdir.parent == alias.parent and _stubbed(series)
    edited_bytes = (wdir / series.sections[edited]).read_bytes()
    _crash(series)
    state, db_fp = _remove_if_clean(real)
    assert not state.clean and state.why == local_stores.STUBS
    assert os.path.isfile(db_fp)
    # the resume finds every section, the edit with them
    monkeypatch.delenv(store_open.ENV_SWITCH)
    resumed = _open(alias, notifier=_NoDialog())
    try:
        assert Path(resumed.getwdir()) == wdir and _stubbed(resumed) == set()
        assert (wdir / resumed.sections[edited]).read_bytes() == edited_bytes
    finally:
        resumed.close()


def test_cleanup_keeps_the_store_of_a_folder_beside_another_series_folder(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    # the usual folder belongs to another series, so the open writes into .<name>-2
    usual = fp.parent / f".{fp.stem}"
    usual.mkdir()
    (usual / "other.ser").write_text("{}")
    series = _open(fp)
    wdir = Path(series.getwdir())
    assert wdir != usual and _stubbed(series)
    _crash(series)
    state, db_fp = _remove_if_clean(fp)
    assert not state.clean and state.why == local_stores.STUBS
    assert os.path.isfile(db_fp)
    # once that folder holds no stub, the store is clean
    shutil.rmtree(wdir)
    assert _remove_if_clean(fp)[0].clean


@pytest.mark.parametrize("how", ["give-up", "turn-off"])
def test_a_fill_that_fails_keeps_the_store_and_says_so(how, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    try:
        def full(*a, **k):
            raise OSError(28, "No space left on device")

        with monkeypatch.context() as m:
            m.setattr(lazy_sections, "sectionBytes", full)
            if how == "give-up":
                store_save._giveUp(series, store_save.heldStore(series), OSError("a test"))
            else:
                report = local_stores.turnOff(series)
                assert report.kept == [str(fp)]
                assert str(fp) in local_stores.turnOffText(report)
        assert store_save.heldStore(series) is not None
        assert _stubbed(series) == set(series.sections)
        assert any("not every section" in n for n in notes)
    finally:
        series.close()


def _left_by_a_link(src, tmp_path):
    """A folder opened through a link to src, one section edited, left as a crash leaves it."""
    alias = tmp_path / "alias.jser"
    alias.symlink_to(src)
    first = _open(alias)
    section = first.loadSection(0)
    section.thickness = 0.321
    section.save()
    first.save()
    folder = Path(first.getwdir())
    stubbed = _stubbed(first)
    _crash(first)
    return alias, folder, stubbed


@pytest.mark.parametrize("ranges", [False, True], ids=["no-ranges", "ranges"])
def test_a_session_by_another_path_leaves_a_crashed_folder_whole(ranges, tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = _saved_by_this_app(tmp_path) if ranges else _kept(_copy(PARITY, tmp_path / "original"))
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    assert stubbed
    # a session on the file itself saves over a section the folder had as a stub
    second = _open(src)
    assert store_save.heldStore(second) is not None
    section = second.loadSection(1)
    section.thickness = 0.456
    section.save()
    assert second.saveToStore()
    second.close()
    asker = _Quiet()
    resumed = _open(alias, notifier=asker)
    try:
        assert Path(resumed.getwdir()) == folder and asker.told == []
        assert resumed.loadSection(0).thickness == 0.321
        assert resumed.loadSection(1).thickness != 0.456
    finally:
        resumed.close()


def test_a_crashed_folder_by_another_path_no_source_matches_keeps_the_store_unused(tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "original"))
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    snum = min(stubbed)
    _tamper_store(src, snum)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    second = _open(src)
    try:
        # opened as today, from the .jser, and the store is not taken
        assert store_save.heldStore(second) is None and _stubbed(second) == set()
        assert any(str(folder) in n for n in notes)
    finally:
        second.close()
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


@pytest.mark.parametrize("short", ["first", "last"])
def test_a_folder_by_another_path_whose_map_cannot_be_used_keeps_the_store_unused(short, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    """A folder renumbered through a link, left by a crash with stubs, its
    series file then naming the map twice, the shorter map first or last.
    The open of that path refuses it (section_map.problemIn). An open of the
    file itself fills nothing and removes nothing there: it does not take the
    store, and its Save does not reach the rows the stubs name. With the
    series file put back, the folder resumes with every section."""
    from PyReconstruct.modules.datatypes import section_map

    src = _kept(_copy(PARITY, tmp_path / "original"))
    alias = tmp_path / "alias.jser"
    alias.symlink_to(src)
    first = _open(alias)
    first.reorderSections()
    ser = Path(first.filepath)
    folder = ser.parent
    stubbed = _stubbed(first)
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    _crash(first)
    assert stubbed and (folder / lazy_sections.MARKER).exists()
    raw = ser.read_text()
    second_map = '"section_files":{"0":0,"1":1}'
    if short == "first":
        ser.write_text("{" + second_map + "," + raw[raw.index("{") + 1:])
    else:
        ser.write_text(raw[:raw.rindex("}")] + "," + second_map + "}")
    assert section_map.problemIn(str(ser)) == section_map.MAP_UNREADABLE.format(ser=ser.name)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    second = _open(src)
    try:
        assert store_save.heldStore(second) is None
        assert any(str(folder) in n for n in notes)
        section = second.loadSection(2)
        section.thickness = 0.456
        section.save()
        assert not second.saveToStore()
        second.saveJser()
    finally:
        second.close()
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    ser.write_text(raw)
    resumed = _open(alias, notifier=_Quiet())
    try:
        assert Path(resumed.getwdir()) == folder
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
    finally:
        resumed.close()


def test_deleting_the_last_stub_keeps_the_store_until_close(tmp_path, switch_on):  # noqa: F811
    """The deleted section's stub stays in the folder until Close, and so
    does the marker that keeps its store; Close lets cleanup remove it."""
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    for snum in sorted(series.sections)[:-1]:
        series.loadSection(snum)
    series.deleteSections([max(series.sections)])
    assert not series._lazy
    assert os.path.exists(os.path.join(series.getwdir(), lazy_sections.MARKER))
    series.close()
    state, db_fp = _remove_if_clean(fp)
    assert state.clean and not os.path.exists(db_fp)


BAD_STUBS = {
    "truncated": lazy_sections.MAGIC + b"{",
    "bad-key": lazy_sections.MAGIC + b'{"snum": 1, "key": "zz", "store": "x.v1.pyrstore", "range": null}',
    "store-path": lazy_sections.MAGIC + b'{"snum": 1, "key": "' + b"00" * 32 + b'", "store": "../x", "range": null}',
}


@pytest.mark.parametrize("bad", sorted(BAD_STUBS))
def test_a_bad_stub_in_a_folder_by_another_path_does_not_stop_the_open(bad, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "original"))
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    (folder / f"{alias.stem}.1").write_bytes(BAD_STUBS[bad])
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    second = _open(src)
    try:
        # opened from the .jser, the store not taken, the folder as it was
        assert store_save.heldStore(second) is None
        assert second.loadSection(0).thickness == 0.05
        assert any(str(folder) in n for n in notes)
    finally:
        second.close()
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before


@pytest.mark.parametrize("bad", sorted(BAD_STUBS))
def test_a_bad_stub_in_this_session_fails_its_load_and_a_save(bad, tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    series.setNotifier(_Quiet())
    try:
        stub_fp = Path(series.getwdir(), series.sections[1])
        stub_fp.write_bytes(BAD_STUBS[bad])
        with pytest.raises(lazy_sections.SectionUnavailable):
            series.loadSection(1)
        assert stub_fp.read_bytes() == BAD_STUBS[bad]
        with pytest.raises(SeriesSaveError):
            series.saveToStore()
        with pytest.raises(SeriesSaveError):
            series.saveJser()
    finally:
        _crash(series)


def test_a_bad_stub_in_a_resumed_folder_sets_it_aside_whole(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    wdir = Path(series.getwdir())
    _crash(series)
    # the first stub, so none is filled before it
    Path(wdir, f"{fp.stem}.0").write_bytes(BAD_STUBS["truncated"])
    before = {p.name: p.read_bytes() for p in wdir.iterdir()}
    asker = _Quiet()
    opened = _open(fp, notifier=asker)
    try:
        # a fresh open of the .jser, every section of it readable
        for snum in opened.sections:
            opened.loadSection(snum)
    finally:
        opened.close()
    aside = [p for p in wdir.parent.iterdir() if p.name.startswith(f"{wdir.name}.lazy-")]
    assert len(aside) == 1 and {p.name: p.read_bytes() for p in aside[0].iterdir()} == before
    assert len(asker.told) == 1


def _damaged_stubs(valid : dict) -> list:
    """(name, bytes) for many stubs that keep the first line and damage the rest.

    Every field missing, or set to a wrong type, a huge, negative or boundary
    value; bodies that are not an object; and random bytes. Some values are
    still valid for their field (a stub may stay readable): what a caller
    must never do is fail with anything but a refusal.
    """
    values = [
        None, True, False, 0, 1, -1, 2**31 - 1, 2**31, 2**63 - 1, 2**63, 2**64, -(2**63), 10**100,
        1.5, float("nan"), float("inf"), "", "1", "x", "0" * 64, "zz" * 32, "AB" * 32, "../x", "/abs",
        ".", "..", [], [0], [0, 1], [0, 1, 2], [-1, 1], [1, -1], [2**63, 1], [0, 2**63], [2**64, 1],
        [0, 2**64], [2**63 - 1, 1], [2**62, 2**62], ["0", "1"], [True, 1], [1.0, 1], {}, {"a": 1},
    ]
    cases = []
    for field in ("snum", "key", "store", "range"):
        cases.append((f"{field}-missing", {k: v for k, v in valid.items() if k != field}))
        cases += [(f"{field}={v!r}"[:60], {**valid, field: v}) for v in values]
    # the store gone, so the range is what the fill reads
    gone = {**valid, "store": "0" * 16 + ".v1.pyrstore"}
    cases += [(f"no-store-range={v!r}"[:60], {**gone, "range": v}) for v in values]
    cases += [("no-store-range-past-end", {**gone, "range": [0, 2**62]})]
    cases = [(name, json.dumps(doc).encode()) for name, doc in cases]
    cases += [
        ("list", b"[]"), ("number", b"1"), ("null", b"null"), ("string", b'"x"'), ("empty", b""),
        ("open-brace", b"{"), ("not-utf-8", b"\xff\xfe{}"), ("deep", b"[" * 200_000),
        ("too-long", json.dumps({**valid, "pad": "x" * 70_000}).encode()),
    ]
    rng = random.Random(329)
    cases += [(f"random-{i}", rng.randbytes(rng.randint(0, 300))) for i in range(40)]
    return [(name, lazy_sections.MAGIC + body) for name, body in cases]


def _snapshot_dirs(*dirs):
    """The files directly in each folder (a store makes its .work folder again)."""
    return {d: {p.name: p.read_bytes() for p in d.iterdir() if p.is_file()} for d in dirs}


def _restore_dirs(snapshot):
    for d, files in snapshot.items():
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        for name, data in files.items():
            (d / name).write_bytes(data)


def test_damaged_stubs_in_a_folder_by_another_path_never_stop_the_open(tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "original"))
    eager = _today(src, tmp_path, monkeypatch)["files"][f"{src.stem}.1"]
    alias, folder, _ = _left_by_a_link(src, tmp_path)
    stub_fp = folder / f"{alias.stem}.1"
    pristine = _snapshot_dirs(folder, Path(switch_on))
    saved = src.read_bytes()
    wrong = []
    for name, data in _damaged_stubs(lazy_sections.readStub(str(stub_fp))):
        _restore_dirs(pristine)
        stub_fp.write_bytes(data)
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        try:
            second = _open(src)
        except BaseException as e:  # noqa: BLE001  (named below)
            wrong.append((name, repr(e)))
            continue
        try:
            if store_save.heldStore(second) is None:
                ok = {p.name: p.read_bytes() for p in folder.iterdir()} == before
            else:
                ok = stub_fp.read_bytes() == eager and lazy_sections.MARKER not in os.listdir(folder)
            ok = ok and second.loadSection(0).thickness == 0.05 and src.read_bytes() == saved
        finally:
            second.close()
        if not ok:
            wrong.append((name, "folder or .jser changed"))
    assert wrong == []


def test_damaged_stubs_in_this_session_fail_only_their_load(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    eager = _today(fp, tmp_path, monkeypatch)["files"][f"{fp.stem}.1"]
    series = _open(fp)
    stub_fp = Path(series.getwdir(), series.sections[1])
    valid = lazy_sections.readStub(str(stub_fp))
    series.close()
    wrong = []
    for name, data in _damaged_stubs(valid):
        series = _open(fp)
        try:
            stub_fp.write_bytes(data)
            try:
                series.loadSection(1)
                ok = stub_fp.read_bytes() == eager
            except lazy_sections.SectionUnavailable:
                ok = stub_fp.read_bytes() == data
            except BaseException as e:  # noqa: BLE001  (named below)
                ok = repr(e)
        finally:
            series.close()
        if ok is not True:
            wrong.append((name, ok))
    assert wrong == []


def test_damaged_stubs_in_a_resumed_folder_set_it_aside_or_resume_whole(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    eager = _today(fp, tmp_path, monkeypatch)["files"][f"{fp.stem}.0"]
    series = _open(fp)
    wdir = Path(series.getwdir())
    stub_fp = wdir / series.sections[0]
    valid = lazy_sections.readStub(str(stub_fp))
    _crash(series)
    pristine = _snapshot_dirs(wdir, Path(switch_on))
    monkeypatch.delenv(store_open.ENV_SWITCH)
    wrong = []
    for name, data in _damaged_stubs(valid):
        _restore_dirs(pristine)
        for aside in wdir.parent.glob(f"{wdir.name}.lazy-*"):
            shutil.rmtree(aside)
        stub_fp.write_bytes(data)
        before = {p.name: p.read_bytes() for p in wdir.iterdir()}
        asker = _Quiet()
        try:
            opened = _open(fp, notifier=asker)
        except BaseException as e:  # noqa: BLE001  (named below)
            wrong.append((name, repr(e)))
            continue
        try:
            aside = list(wdir.parent.glob(f"{wdir.name}.lazy-*"))
            if aside:
                ok = len(aside) == 1 and {p.name: p.read_bytes() for p in aside[0].iterdir()} == before
            else:
                ok = Path(opened.getwdir()) == wdir and stub_fp.read_bytes() == eager
        finally:
            opened.close()
        if not ok:
            wrong.append((name, "set aside changed, or resumed with other bytes"))
    assert wrong == []


class _Hung(BaseException):
    pass


@contextlib.contextmanager
def _deadline(seconds=10):
    """Fail the test, rather than hang it, if the block blocks."""
    def hung(*a):
        raise _Hung(f"blocked for {seconds} s")
    previous = signal.signal(signal.SIGALRM, hung)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def _place_not_a_file(path, kind, tmp_path):
    """Put a pipe, a link to one, a folder, or a link to a device at path."""
    path.unlink()
    if kind == "fifo":
        os.mkfifo(path)
    elif kind == "link-to-fifo":
        target = tmp_path / f"pipe-{path.name}"
        os.mkfifo(target)
        path.symlink_to(target)
    elif kind == "folder":
        path.mkdir()
    else:
        path.symlink_to(os.devnull)


def _entries(folder) -> dict:
    """Each entry of a folder: a regular file's bytes, else what kind it is."""
    out = {}
    for p in Path(folder).iterdir():
        mode = os.lstat(p).st_mode
        out[p.name] = (
            p.read_bytes() if stat.S_ISREG(mode)
            else ("link", os.readlink(p)) if stat.S_ISLNK(mode)
            else "fifo" if stat.S_ISFIFO(mode) else "folder"
        )
    return out


NOT_A_FILE = ["fifo", "link-to-fifo", "folder", "link-to-device"]
needs_fifo = pytest.mark.skipif(not hasattr(os, "mkfifo") or os.name == "nt",
                                reason="named pipes, links and SIGALRM are POSIX")


@needs_fifo
@pytest.mark.parametrize("kind", NOT_A_FILE)
def test_a_stub_that_is_not_a_file_in_a_folder_by_another_path_never_blocks_the_open(kind, tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "original"))
    alias, folder, _ = _left_by_a_link(src, tmp_path)
    _place_not_a_file(folder / f"{alias.stem}.1", kind, tmp_path)
    before = _entries(folder)
    with _deadline():
        second = _open(src)
    try:
        assert store_save.heldStore(second) is None
        assert second.loadSection(0).thickness == 0.05
    finally:
        second.close()
    assert _entries(folder) == before


@needs_fifo
@pytest.mark.parametrize("kind", NOT_A_FILE)
def test_a_stub_that_is_not_a_file_in_this_session_fails_its_load_without_blocking(kind, tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    try:
        stub_fp = Path(series.getwdir(), series.sections[1])
        _place_not_a_file(stub_fp, kind, tmp_path)
        before = _entries(series.getwdir())
        with _deadline(), pytest.raises(lazy_sections.SectionUnavailable):
            series.loadSection(1)
        assert _entries(series.getwdir()) == before
    finally:
        _crash(series)


@needs_fifo
@pytest.mark.parametrize("kind", NOT_A_FILE)
def test_a_stub_that_is_not_a_file_in_a_resumed_folder_sets_it_aside_without_blocking(kind, tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    wdir = Path(series.getwdir())
    _crash(series)
    _place_not_a_file(wdir / f"{fp.stem}.0", kind, tmp_path)
    before = _entries(wdir)
    with _deadline():
        opened = _open(fp, notifier=_Quiet())
    opened.close()
    aside = list(wdir.parent.glob(f"{wdir.name}.lazy-*"))
    assert len(aside) == 1 and _entries(aside[0]) == before


@pytest.mark.skipif(os.name == "nt", reason="a 246 character name passes MAX_PATH")
def test_a_series_name_as_long_as_main_allows_fills_its_sections(tmp_path, switch_on, monkeypatch):  # noqa: F811
    folder = tmp_path / "s"
    folder.mkdir()
    fp = folder / f"{'n' * 246}.jser"
    shutil.copyfile(PARITY, fp)
    expected = _today(fp, tmp_path, monkeypatch)["files"]
    _kept(fp)
    series = _open(fp)
    try:
        assert _stubbed(series) == set(series.sections)
        for snum, name in series.sections.items():
            series.loadSection(snum)
            assert Path(series.getwdir(), name).read_bytes() == expected[name]
        assert not [n for n in os.listdir(series.getwdir()) if n.endswith(".tmp")]
    finally:
        series.close()


def test_a_resume_removes_fill_temps_of_either_name(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    wdir = Path(series.getwdir())
    _crash(series)
    (wdir / ".fill-0a1b2c.tmp").write_bytes(b"half a section")
    (wdir / f"{fp.stem}.1.fill.tmp").write_bytes(b"half a section")
    resumed = _open(fp, notifier=_NoDialog())
    try:
        assert Path(resumed.getwdir()) == wdir and _stubbed(resumed) == set()
        assert not [n for n in os.listdir(wdir) if n.endswith(".tmp")]
    finally:
        resumed.close()


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="chmod 0 does not stop Windows or root from searching a folder")
@pytest.mark.parametrize("path_kind", ["canonical", "link"])
def test_cleanup_keeps_the_store_of_a_folder_it_cannot_search(path_kind, tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = _kept(_copy(PARITY, tmp_path / "original"))
    opened_by = src
    if path_kind == "link":
        opened_by = tmp_path / "alias.jser"
        opened_by.symlink_to(src)
    first = _open(opened_by)
    section = first.loadSection(0)
    section.thickness = 0.321
    section.save()
    first.save()
    folder = Path(first.getwdir())
    _crash(first)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    folder.chmod(0)
    try:
        state, db_fp = _remove_if_clean(src)
    finally:
        folder.chmod(0o700)
    assert not state.clean and state.why == local_stores.STUBS and os.path.isfile(db_fp)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    resumed = _open(opened_by, notifier=_NoDialog())
    try:
        assert resumed.loadSection(0).thickness == 0.321
    finally:
        resumed.close()


# --- Delete of a stub, stopped anywhere: one numbering, whole ----------------

@pytest.mark.parametrize("stubs_left", [1, 2])
@pytest.mark.parametrize("stop", ["before_the_write", "in_the_write", "after_the_commit"])
def test_delete_of_a_stub_reopens_one_numbering_whole(tmp_path, switch_on, monkeypatch, stubs_left, stop):  # noqa: F811
    """Delete the last section while it is still a stub, with one or two
    stubs left, and stop before the series file is written, during that
    write, or after it. The reopen is the old numbering or the new one, and
    every section in it reads."""
    from PyReconstruct.modules.datatypes import series as series_module

    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    snums = sorted(series.sections)
    for snum in snums[:-stubs_left]:
        series.loadSection(snum)
    assert len(series._lazy) == stubs_left
    last = max(series.sections)
    if stop == "before_the_write":
        series.deleteSections([last], save=False)
    elif stop == "in_the_write":
        def interrupted(fp_, data):
            raise KeyboardInterrupt
        with monkeypatch.context() as m:
            m.setattr(series_module, "_atomicWrite", interrupted)
            with pytest.raises(KeyboardInterrupt):
                series.deleteSections([last])
    else:
        series.deleteSections([last])
    _crash(series)
    reopened = _open(fp, notifier=_Quiet())
    try:
        expected = snums[:-1] if stop == "after_the_commit" else snums
        assert sorted(reopened.sections) == expected
        for snum in expected:
            reopened.loadSection(snum)
    finally:
        reopened.close()


@pytest.mark.parametrize("damage", ["unmapped_folder", "file_named_twice"])
def test_a_map_that_cannot_be_used_refuses_the_open_before_any_stub_is_filled(tmp_path, switch_on, damage):  # noqa: F811
    """openJser refuses a bad map before it fills a stub or moves anything:
    every file in the working folder keeps its bytes."""
    from PyReconstruct.modules.datatypes.series import SectionMapError

    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    if damage == "file_named_twice":
        series.reorderSections()
    ser = Path(series.filepath)
    folder = ser.parent
    data = json.loads(ser.read_bytes())
    if damage == "unmapped_folder":
        data["section_files"] = {"0": 777, "1": 1, "2": 2}
    else:
        data["section_files"]["2"] = data["section_files"]["1"]
    ser.write_text(json.dumps(data))
    _crash(series)
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    assert lazy_sections.MARKER in before
    with pytest.raises(SectionMapError):
        _open(fp, notifier=_Quiet())
    assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before


@pytest.mark.parametrize("publish", ["not_written", "write_failed"])
def test_a_delete_whose_series_file_is_not_written_keeps_the_marker_for_its_stub(tmp_path, switch_on, monkeypatch, publish):  # noqa: F811
    """Delete a stub, and the series file is not written (save=False) or its
    write fails. Filling every other stub then leaves the marker, since the
    series file still names the deleted stub: a crash and a fresh open give
    the old numbering, and every section reads."""
    from PyReconstruct.modules.datatypes import series as series_module

    fp = _kept(_copy(PARITY, tmp_path / "s"))
    series = _open(fp)
    snums = sorted(series.sections)
    series.loadSection(snums[0])
    if publish == "not_written":
        series.deleteSections([snums[-1]], save=False)
    else:
        with monkeypatch.context() as m:
            m.setattr(series_module, "_atomicWrite", lambda *a: (_ for _ in ()).throw(OSError(28, "full")))
            m.setattr(series, "_saveFailed", lambda *a: None)
            series.deleteSections([snums[-1]])
    series.presentAllSections()
    _crash(series)
    reopened = _open(fp, notifier=_Quiet())
    try:
        assert sorted(reopened.sections) == snums
        for snum in snums:
            reopened.loadSection(snum)
    finally:
        reopened.close()


class _StopIn:
    """Raises KeyboardInterrupt at the at-th line run in Delete's own steps."""

    NAMES = {"deleteSections", "_switchNumbers", "forget"}

    def __init__(self, at=None):
        self.at, self.count, self.fired = at, 0, False

    def __call__(self, frame, event, arg):
        return self.local if frame.f_code.co_name in self.NAMES else None

    def local(self, frame, event, arg):
        if event == "line" and not self.fired:
            self.count += 1
            if self.count == self.at:
                self.fired = True
                raise KeyboardInterrupt
        return self.local


def _delete_a_stub(fp, tracer):
    series = _open(fp)
    previous = sys.gettrace()
    sys.settrace(tracer)
    try:
        series.deleteSections([1])
    except KeyboardInterrupt:
        pass
    finally:
        sys.settrace(previous)
    return series


def test_an_interrupted_delete_leaves_no_stub_number_the_series_lacks(tmp_path, switch_on):  # noqa: F811
    """Stop Delete of a stubbed section at each of its lines. The stubs the
    series counts are always sections it has, so filling every stub (as Save
    As does) and Save As itself still work."""
    fp = _kept(_copy(PARITY, tmp_path / "count"))
    counter = _StopIn()
    _delete_a_stub(fp, counter).close()
    assert counter.count > 5
    for at in range(1, counter.count + 1):
        fp = _kept(_copy(PARITY, tmp_path / f"at{at}"))
        stop = _StopIn(at)
        series = _delete_a_stub(fp, stop)
        try:
            assert stop.fired
            assert not series._lazy - set(series.sections), at
            series.save()
            series.saveAs(str(fp.parent / "moved.jser"))
        finally:
            series.close()


# ---------------------------------------------------------------------------
# the fill reads only the folder's own series file, once (section_map.sectionFiles)
# ---------------------------------------------------------------------------

def _edited_and_left(src, renumber=False):
    """src opened, section 0 edited, renumbered or saved, left as a crash leaves it."""
    first = _open(src)
    section = first.loadSection(0)
    section.thickness = 0.321
    section.save()
    if renumber:
        first.reorderSections()
    else:
        first.save()
    folder = Path(first.getwdir())
    stubbed = _stubbed(first)
    _crash(first)
    return folder, stubbed


def _moved_aside(folder) -> list:
    return list(folder.parent.glob(f"{folder.name}.lazy-*"))


@pytest.mark.parametrize("spare", ["bad_map", pytest.param("fifo", marks=needs_fifo)])
def test_a_second_series_file_in_a_resumed_folder_leaves_the_resume_alone(spare, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A folder left by a crash with stubs and an edit in section 0, then a
    second series file put beside its own: one whose map names a file the
    folder lacks, or a named pipe. The resume reads only its own series
    file: it resumes the folder in place, tells nothing and never waits on
    the pipe. A store Save from it, and the next open, keep every section."""
    src = _kept(_copy(PARITY, tmp_path / "original"))
    folder, stubbed = _edited_and_left(src)
    assert stubbed
    if spare == "fifo":
        os.mkfifo(folder / "other.ser")
    else:
        (folder / "other.ser").write_text('{"section_files":{"0":77}}')
    asker = _Quiet()
    with _deadline() if spare == "fifo" else contextlib.nullcontext():
        resumed = _open(src, notifier=asker)
    try:
        assert Path(resumed.getwdir()) == folder and asker.told == []
        assert not _moved_aside(folder)
        assert resumed.loadSection(0).thickness == 0.321
        section = resumed.loadSection(2)
        section.thickness = 0.456
        section.save()
        assert resumed.saveToStore()
    finally:
        _crash(resumed)
    with _deadline() if spare == "fifo" else contextlib.nullcontext():
        again = _open(src, notifier=_Quiet())
    try:
        assert Path(again.getwdir()) == folder and not _moved_aside(folder)
        assert (again.loadSection(0).thickness, again.loadSection(2).thickness) == (0.321, 0.456)
        for snum in sorted(again.sections):
            again.loadSection(snum)
    finally:
        again.close()


def test_a_resume_whose_fill_cannot_read_the_map_leaves_the_folder_in_place(tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with stubs and an edit. The open's
    check of its map passes, then the fill's read of it fails (the folder
    cannot be listed once). The open is refused and the folder stays where
    it is, byte for byte. An open by another path then takes the store and
    saves; the next open of the file resumes the folder with the edit."""
    from PyReconstruct.modules.datatypes import section_map
    from PyReconstruct.modules.datatypes.series import SeriesOpenError

    src = _kept(_copy(PARITY, tmp_path / "original"))
    folder, stubbed = _edited_and_left(src, renumber=True)
    assert 2 in stubbed
    before = _entries(folder)
    real, calls = section_map.listing, []

    def fails_second(path):
        calls.append(path)
        if len(calls) == 2:
            raise OSError(5, "Input/output error")
        return real(path)

    monkeypatch.setattr(section_map, "listing", fails_second)
    asker = _Quiet()
    with pytest.raises(SeriesOpenError):
        _open(src, notifier=asker)
    monkeypatch.setattr(section_map, "listing", real)
    assert len(calls) == 2 and asker.told == []
    assert _entries(folder) == before and not _moved_aside(folder)
    alias = tmp_path / "alias.jser"
    alias.symlink_to(src)
    other = _open(alias)
    try:
        section = other.loadSection(2)
        section.thickness = 0.456
        section.save()
        other.saveToStore()
    finally:
        other.close()
    resumed = _open(src, notifier=_Quiet())
    try:
        assert Path(resumed.getwdir()) == folder
        assert resumed.loadSection(0).thickness == 0.321
        for snum in sorted(resumed.sections):
            resumed.loadSection(snum)
    finally:
        resumed.close()


unreadable_by_mode = pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="a file's mode does not stop its owner reading it here",
)


@pytest.mark.parametrize("failure", ["read_fails_once", pytest.param("unreadable", marks=unreadable_by_mode)])
def test_a_folder_by_another_path_whose_series_file_cannot_be_read_keeps_the_store_unused(failure, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    """A folder opened through a link, left by a crash with stubs, its map
    naming one file for two sections. Its series file is read once and that
    read fails, or it cannot be read at all: an open of the file itself
    takes that for neither a missing map nor a usable one. It fills and
    removes nothing there and does not take the store, so its Save does not
    reach the rows the stubs name. With the series file readable again and
    its own bytes back, the folder resumes with every section."""
    from PyReconstruct.modules.datatypes import section_map

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    assert 2 in stubbed
    ser = folder / f"{alias.stem}.ser"
    raw = ser.read_bytes()
    data = json.loads(raw)
    data[section_map.KEY] = {"0": 0, "1": 1, "2": 1}
    ser.write_text(json.dumps(data))
    before = _entries(folder)
    if failure == "read_fails_once":
        real, calls = section_map.decode, []

        def fails_once(payload):
            if payload == before[ser.name]:
                calls.append(payload)
                if len(calls) == 1:
                    raise OSError(5, "Input/output error")
            return real(payload)

        monkeypatch.setattr(section_map, "decode", fails_once)
    else:
        ser.chmod(0)
    try:
        second = _open(src)
        try:
            assert store_save.heldStore(second) is None
            assert any(str(folder) in n for n in notes)
            section = second.loadSection(2)
            section.thickness = 0.456
            section.save()
            assert not second.saveToStore()
        finally:
            second.close()
    finally:
        ser.chmod(0o644)
        if failure == "read_fails_once":
            monkeypatch.setattr(section_map, "decode", real)
    assert _entries(folder) == before
    ser.write_bytes(raw)
    resumed = _open(alias, notifier=_Quiet())
    try:
        assert Path(resumed.getwdir()) == folder
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
    finally:
        resumed.close()


@needs_fifo
def test_a_series_pipe_beside_a_folder_s_own_by_another_path_never_blocks_the_open(tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    """A folder opened through a link, left by a crash with stubs, with a
    named pipe ending .ser put beside its series file. An open of the file
    itself never waits on the pipe; with two series files there it cannot
    tell which map the stubs follow, so it fills nothing there and does not
    take the store. With the pipe gone the folder resumes with its edit."""
    src = _kept(_copy(PARITY, tmp_path / "original"))
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    assert stubbed
    os.mkfifo(folder / "spare.ser")
    before = _entries(folder)
    with _deadline():
        second = _open(src)
    try:
        assert store_save.heldStore(second) is None
        assert second.loadSection(0).thickness == 0.05
    finally:
        second.close()
    assert _entries(folder) == before
    (folder / "spare.ser").unlink()
    resumed = _open(alias, notifier=_Quiet())
    try:
        assert Path(resumed.getwdir()) == folder
        assert resumed.loadSection(0).thickness == 0.321
    finally:
        resumed.close()


# ---------------------------------------------------------------------------
# the window resumes by the series' own file; a failed read or marker check
# keeps the folder, its marker and the store's rows
# ---------------------------------------------------------------------------

def _listed(m, folder, name, first):
    """os.listdir of folder gives `name` first or last; any other path as it is."""
    real, where = os.listdir, os.path.realpath(folder)

    def listing(path="."):
        names = real(path)
        if isinstance(path, (str, os.PathLike)) and os.path.realpath(path) == where and name in names:
            names = [n for n in names if n != name]
            names = [name, *names] if first else [*names, name]
        return names

    m.setattr(os, "listdir", listing)


def _by_the_window(src, told, spare=None, first=False):
    """The window's open of src (MainWindow._acquireSeries), answering yes to
    the unsaved-work question and keeping each notice in `told`."""
    from PyReconstruct.modules.gui.main import main_window as mw

    with pytest.MonkeyPatch.context() as m:
        m.setattr(mw, "unsavedNotify", lambda *a, **k: True)
        m.setattr(mw, "notify", told.append)
        if spare:
            _listed(m, src.parent / f".{src.stem}", spare, first)
        window = mw.MainWindow.__new__(mw.MainWindow)
        window.series = object()  # not the first open: no exit
        return window._acquireSeries(str(src)), mw._OPEN_ABORTED


def _save(series, switch):
    """Save as the window does: to the store when the series holds it, else the .jser."""
    assert (store_save.heldStore(series) is not None) == (switch == "1")
    if switch == "1":
        assert series.saveToStore()
    else:
        series.saveJser()


STORE_SWITCH = pytest.mark.parametrize("switch", ["0", "1"], ids=["store_off", "store_on"])


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("spare_listed", ["first", "last"])
def test_the_window_resumes_by_the_series_own_file_with_a_spare_listed_either_way(spare_listed, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A folder left by a crash with stubs and an edit in section 0, then a
    spare series file beside its own, with a usable map that names only
    files 0 and 1, listed before or after the series' own file. The window
    resumes from the series' own file, never the spare: every section is
    there and filled. A Save, a second stop and a second resume through the
    window, the spare still there, keep both edits and every section."""
    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    folder, stubbed = _edited_and_left(src)
    assert 2 in stubbed
    own = folder / f"{src.stem}.ser"
    spare = {**json.loads(own.read_bytes()), "section_files": {"0": 0, "1": 1}}
    (folder / "spare.ser").write_text(json.dumps(spare))
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    told = []
    resumed, _ = _by_the_window(src, told, "spare.ser", spare_listed == "first")
    try:
        assert told == [] and os.path.samefile(resumed.filepath, own)
        assert sorted(resumed.sections) == sorted(srcs)
        assert _stubbed(resumed) == set() and not (folder / lazy_sections.MARKER).exists()
        assert resumed.loadSection(0).thickness == 0.321
        section = resumed.loadSection(2)
        section.thickness = 0.456
        section.save()
        _save(resumed, switch)
    finally:
        _crash(resumed)
    again, _ = _by_the_window(src, told, "spare.ser", spare_listed == "first")
    try:
        assert told == [] and os.path.samefile(again.filepath, own)
        assert {n: again.loadSection(n).src for n in sorted(again.sections)} == srcs
        assert (again.loadSection(0).thickness, again.loadSection(2).thickness) == (0.321, 0.456)
    finally:
        again.close()


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("failure", ["own_missing", "read_fails", "marker_unlisted"])
def test_the_window_keeps_a_folder_whose_own_series_file_it_cannot_use(failure, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with stubs and an edit, then: its
    series file gone with a copy under another name beside it (which series
    the folder holds cannot be told); a read of its series file that fails
    once the file is open; or a failed check for a file with the marker's
    number, one that is not the marker being there. The window refuses with
    the map notice, opens nothing and leaves the folder, its marker and the
    store's rows as they were. Put right, the next open through the window
    resumes the folder with the edit and every section."""
    from PyReconstruct.modules.datatypes import section_map
    from PyReconstruct.modules.datatypes.series import SectionMapError

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    folder, stubbed = _edited_and_left(src, renumber=True)
    assert 2 in stubbed and (folder / lazy_sections.MARKER).exists()
    own = folder / f"{src.stem}.ser"
    stubs = {p.name: lazy_sections.readStub(str(p)) for p in folder.iterdir() if p.suffix[1:].isdigit()}
    stubs = {name: stub for name, stub in stubs.items() if stub}
    assert stubs
    collision = folder / f"bad.{section_map.MARKER_NUMBER}"
    if failure == "own_missing":
        own.rename(folder / "copy.ser")
    elif failure == "marker_unlisted":
        collision.write_bytes(b"{}")
    before = _entries(folder)
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    told = []
    with pytest.MonkeyPatch.context() as m:
        if failure == "read_fails":
            real_read = os.read

            def gone_after_open(fd, n):
                if os.path.samefile(fd, own):
                    raise FileNotFoundError(2, "injected: gone after open")
                return real_read(fd, n)

            m.setattr(os, "read", gone_after_open)
        elif failure == "marker_unlisted":
            real_find = section_map.findMarker

            def unlisted(path):
                if os.path.realpath(path) == os.path.realpath(folder):
                    raise OSError(5, "injected: cannot list")
                return real_find(path)

            m.setattr(section_map, "findMarker", unlisted)
        result, aborted = _by_the_window(src, told)
    hidden = os.path.join(os.path.dirname(str(src)), f".{src.stem}")
    problem = section_map.MAP_UNREADABLE.format(ser=own.name)
    assert result is aborted
    assert told == [str(SectionMapError(problem, hidden))]
    assert _entries(folder) == before and (folder / lazy_sections.MARKER).exists()
    for stub in stubs.values():
        lazy_sections.sectionBytes(stub, str(src))
    if failure == "own_missing":
        (folder / "copy.ser").rename(own)
    elif failure == "marker_unlisted":
        collision.unlink()
    resumed, _ = _by_the_window(src, told)
    try:
        assert len(told) == 1 and os.path.samefile(resumed.filepath, own)
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
    finally:
        resumed.close()


@pytest.mark.parametrize("failure", ["dangling", "gone_after_open", "marker_unlisted"])
def test_a_folder_by_another_path_whose_listed_series_file_fails_keeps_the_store_unused(failure, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    """A folder opened through a link, left by a crash with stubs. Its listed
    series file is a link to nothing, or is gone once it is open; or a check
    for a file with the marker's number fails, one that is not the marker
    being there. An open of the file itself takes none of these for a
    folder with no map: it fills and removes nothing there and does not take
    the store, so its Save does not reach the rows the stubs name. Put
    right, the folder resumes with its edit and every section."""
    from PyReconstruct.modules.datatypes import section_map

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    alias, folder, stubbed = _left_by_a_link(src, tmp_path)
    assert 2 in stubbed
    ser = folder / f"{alias.stem}.ser"
    raw = ser.read_bytes()
    stub = lazy_sections.readStub(str(folder / f"{alias.stem}.2"))
    assert stub
    collision = folder / f"bad.{section_map.MARKER_NUMBER}"
    if failure == "dangling":
        ser.unlink()
        ser.symlink_to("missing.ser")
    elif failure == "marker_unlisted":
        collision.write_bytes(b"{}")
    before = _entries(folder)
    with pytest.MonkeyPatch.context() as m:
        if failure == "gone_after_open":
            real_read = os.read

            def gone_after_open(fd, n):
                if os.path.samefile(fd, ser):
                    raise FileNotFoundError(2, "injected: gone after open")
                return real_read(fd, n)

            m.setattr(os, "read", gone_after_open)
        elif failure == "marker_unlisted":
            real_find = section_map.findMarker

            def unlisted(path):
                if os.path.realpath(path) == os.path.realpath(folder):
                    raise OSError(5, "injected: cannot list")
                return real_find(path)

            m.setattr(section_map, "findMarker", unlisted)
        second = _open(src)
    try:
        assert store_save.heldStore(second) is None
        assert any(str(folder) in n for n in notes)
        section = second.loadSection(2)
        section.thickness = 0.456
        section.save()
        assert not second.saveToStore()
    finally:
        second.close()
    assert _entries(folder) == before and (folder / lazy_sections.MARKER).exists()
    lazy_sections.sectionBytes(stub, str(src))
    if failure == "dangling":
        ser.unlink()
        ser.write_bytes(raw)
    elif failure == "marker_unlisted":
        collision.unlink()
    resumed = _open(alias, notifier=_Quiet())
    try:
        assert Path(resumed.getwdir()) == folder
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
    finally:
        resumed.close()


# ---------------------------------------------------------------------------
# the window keeps the series file's own path, whatever else names that file;
# a listed series file it cannot read or check refuses before it asks
# ---------------------------------------------------------------------------

def _tells_case(folder) -> bool:
    """True when the file system at folder keeps names that differ only in case apart."""
    probe = Path(folder) / "case-probe"
    probe.write_bytes(b"")
    try:
        return not (Path(folder) / "CASE-PROBE").exists()
    finally:
        probe.unlink()


def _save_as_the_window(series, switch):
    """Save as the window's Save does: to the store when the series holds it
    and the store takes this Save, else the .jser."""
    assert (store_save.heldStore(series) is not None) == (switch == "1")
    if not series.saveToStore():
        series.saveJser()


def _operate(series, operation) -> dict:
    """Insert a section at 1 or reverse the order; the {number: image} it leaves."""
    if operation == "insert":
        series.insertSection(1, "new.tif", 0.001, 0.28)
    else:
        order = sorted(series.sections)
        series.reorderSections(dict(zip(order, reversed(order))))
    return {n: series.loadSection(n).src for n in sorted(series.sections)}


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("listed", ["first", "last"])
@pytest.mark.parametrize("link", ["hard", "symbolic"])
@pytest.mark.parametrize("operation", ["insert", "reorder"])
def test_the_window_keeps_the_series_own_path_beside_a_name_differing_in_case(operation, link, listed, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with stubs and an edit, on a file
    system that tells case apart, with a hard or symbolic link to its series
    file under the same name in capitals, listed before or after it. The
    window resumes from the series' own path, an Insert or a Reorder and a
    Save write that path, and after a second stop the window resumes it
    again with the new section list. A Save, a close and an open of the
    saved series give that list too."""
    if not _tells_case(tmp_path):
        pytest.skip("needs a file system that tells case apart")
    src = _kept(_copy(PARITY, tmp_path / "original"))
    folder, stubbed = _edited_and_left(src, renumber=True)
    assert 2 in stubbed
    own = folder / f"{src.stem}.ser"
    alias = folder / f"{src.stem.upper()}.ser"
    assert alias.name != own.name
    if link == "hard":
        os.link(own, alias)
    else:
        alias.symlink_to(own.name)
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    told = []
    resumed, _ = _by_the_window(src, told, alias.name, listed == "first")
    try:
        assert told == [] and resumed.filepath == str(own)
        expected = _operate(resumed, operation)
        edited = next(n for n in sorted(resumed.sections) if resumed.loadSection(n).thickness == 0.321)
        _save_as_the_window(resumed, switch)
        assert {int(k) for k in json.loads(own.read_bytes())["section_files"]} == set(expected)
    finally:
        _crash(resumed)
    again, _ = _by_the_window(src, told, alias.name, listed == "first")
    try:
        assert told == []
        assert {n: again.loadSection(n).src for n in sorted(again.sections)} == expected
        assert again.loadSection(edited).thickness == 0.321
        assert again.filepath == str(own)
        _save_as_the_window(again, switch)
    finally:
        again.close()
    reopened = _open(src)
    try:
        assert {n: reopened.loadSection(n).src for n in sorted(reopened.sections)} == expected
        assert reopened.loadSection(edited).thickness == 0.321
    finally:
        reopened.close()


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("operation", ["insert", "reorder"])
def test_the_window_keeps_the_series_own_path_where_the_file_system_ignores_case(operation, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash, on a file system that ignores
    case, whose series file is listed in capitals. The window resumes from
    the path it asked for, and an Insert or a Reorder, a Save, a second stop
    and a second resume keep the new section list."""
    if _tells_case(tmp_path):
        pytest.skip("needs a file system that ignores case")
    src = _kept(_copy(PARITY, tmp_path / "original"))
    folder, stubbed = _edited_and_left(src, renumber=True)
    assert 2 in stubbed
    own = folder / f"{src.stem}.ser"
    own.rename(folder / f"{src.stem.upper()}.ser")
    assert f"{src.stem.upper()}.ser" in os.listdir(folder)
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    told = []
    resumed, _ = _by_the_window(src, told)
    try:
        assert told == [] and resumed.filepath == str(own)
        expected = _operate(resumed, operation)
        _save_as_the_window(resumed, switch)
    finally:
        _crash(resumed)
    again, _ = _by_the_window(src, told)
    try:
        assert told == [] and again.filepath == str(own)
        assert {n: again.loadSection(n).src for n in sorted(again.sections)} == expected
    finally:
        again.close()


def _by_the_window_asking(src, told, asked):
    """The window's open of src, keeping each notice in `told` and each
    question it asks in `asked` (yes to the unsaved-work question, Cancel to
    the map's)."""
    from PyReconstruct.modules.gui.main import main_window as mw

    with pytest.MonkeyPatch.context() as m:
        m.setattr(mw, "unsavedNotify", lambda *a, **k: asked.append("unsaved") or True)
        m.setattr(mw, "sectionMapNotify", lambda *a, **k: asked.append("map") or False)
        m.setattr(mw, "notify", told.append)
        window = mw.MainWindow.__new__(mw.MainWindow)
        window.series = object()  # not the first open: no exit
        return window._acquireSeries(str(src)), mw._OPEN_ABORTED


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("folder_kind", ["eager", "lazy"])
@pytest.mark.parametrize("failure", ["read_once", "read_always", "marker_once", "marker_always", "dangling"])
def test_the_window_refuses_a_listed_series_file_it_cannot_read_or_check_before_it_asks(failure, folder_kind, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with an edit, every section file
    written or with stubs, whose listed series file fails its read once or
    every time, whose folder cannot be checked for a file with the marker's
    number once or every time, or whose series file is a link to nothing.
    The window shows the map notice, asks nothing, opens nothing and leaves
    every entry of the folder, its marker and the store's rows as they were.
    Put right, the next open through the window resumes the folder with the
    edit and every section."""
    from PyReconstruct.modules.datatypes import section_map
    from PyReconstruct.modules.datatypes.series import SectionMapError

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    with pytest.MonkeyPatch.context() as m:
        if folder_kind == "eager":
            _eager(m)
        folder, stubbed = _edited_and_left(src, renumber=True)
    lazy = (folder / lazy_sections.MARKER).exists()
    assert lazy == (folder_kind == "lazy") and bool(stubbed) == lazy
    own = folder / f"{src.stem}.ser"
    raw = own.read_bytes()
    assert "section_files" in json.loads(raw)
    stubs = {p.name: lazy_sections.readStub(str(p)) for p in folder.iterdir() if p.suffix[1:].isdigit()}
    stubs = {name: stub for name, stub in stubs.items() if stub}
    if failure == "dangling":
        own.unlink()
        own.symlink_to("missing.ser")
    before = _entries(folder)
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    told, asked, faults = [], [], []
    with pytest.MonkeyPatch.context() as m:
        if failure.startswith("read"):
            real_read = os.read

            def failing_read(fd, n):
                if os.path.samefile(fd, own) and (failure == "read_always" or not faults):
                    faults.append(fd)
                    raise OSError(5, "injected: cannot read")
                return real_read(fd, n)

            m.setattr(os, "read", failing_read)
        elif failure.startswith("marker"):
            real_find = section_map.findMarker

            def unchecked(path):
                if os.path.realpath(path) == os.path.realpath(folder) and (failure == "marker_always" or not faults):
                    faults.append(path)
                    raise OSError(5, "injected: cannot list")
                return real_find(path)

            m.setattr(section_map, "findMarker", unchecked)
        result, aborted = _by_the_window_asking(src, told, asked)
    hidden = os.path.join(os.path.dirname(str(src)), f".{src.stem}")
    problem = section_map.MAP_UNREADABLE.format(ser=own.name)
    assert failure == "dangling" or faults
    assert result is aborted and asked == []
    assert told == [str(SectionMapError(problem, hidden))]
    assert _entries(folder) == before and (folder / lazy_sections.MARKER).exists() == lazy
    for stub in stubs.values():
        lazy_sections.sectionBytes(stub, str(src))
    if failure == "dangling":
        own.unlink()
        own.write_bytes(raw)
    resumed, _ = _by_the_window_asking(src, told, asked)
    try:
        assert len(told) == 1 and asked == ["unsaved"] and resumed.filepath == str(own)
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
    finally:
        resumed.close()


@pytest.mark.gui
@STORE_SWITCH
@pytest.mark.parametrize("folder_kind", ["eager", "lazy"])
@pytest.mark.parametrize("failure", ["once", "always", "unreadable"])
def test_the_window_refuses_a_folder_whose_marker_it_cannot_read_before_it_asks(failure, folder_kind, switch, qapp, tmp_path, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with an edit, every section file
    written or with stubs, whose marker (the file with the marker's number)
    fails its own read once or every time, or cannot be opened. Whether it is
    the marker cannot be told, so it is never taken for another file with
    that number: the window shows the existing notice, asks nothing (no
    Open last saved), moves nothing aside, and leaves every entry of the
    folder, the marker and every stub's source as they were. A second open
    while the fault lasts does the same. Put right, the window resumes the
    folder, and an edit to a section that had a stub, a Save, a close and
    an open of the saved series keep both edits and every section."""
    from PyReconstruct.modules.datatypes import section_map
    from PyReconstruct.modules.datatypes.series import SectionMapError

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    with pytest.MonkeyPatch.context() as m:
        if folder_kind == "eager":
            _eager(m)
        folder, stubbed = _edited_and_left(src, renumber=True)
    lazy = (folder / lazy_sections.MARKER).exists()
    assert lazy == (folder_kind == "lazy") and bool(stubbed) == lazy
    own = folder / f"{src.stem}.ser"
    marker = folder / f"{src.stem}.{section_map.MARKER_NUMBER}"
    assert section_map.findMarker(str(folder)) == str(marker)
    stubs = {p.name: lazy_sections.readStub(str(p)) for p in folder.iterdir() if p.suffix[1:].isdigit()}
    stubs = {name: stub for name, stub in stubs.items() if stub}
    before = _entries(folder)
    mode = stat.S_IMODE(os.stat(marker).st_mode)
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    hidden = os.path.join(os.path.dirname(str(src)), f".{src.stem}")
    notice = str(SectionMapError(section_map.MAP_UNREADABLE.format(ser=own.name), hidden))

    def beside():
        return sorted(p.name for p in folder.parent.iterdir() if p.name.startswith(f"{folder.name}."))

    told, asked, faults = [], [], []
    with pytest.MonkeyPatch.context() as m:
        if failure == "unreadable":
            marker.chmod(0)
            if os.access(marker, os.R_OK):
                marker.chmod(mode)
                pytest.skip("a file with no permissions is still read here")
        else:
            real_read = os.read

            def failing_read(fd, n):
                if os.path.samefile(fd, marker) and (failure == "always" or not faults):
                    faults.append(fd)
                    raise OSError(5, "injected: cannot read")
                return real_read(fd, n)

            m.setattr(os, "read", failing_read)
        try:
            result, aborted = _by_the_window_asking(src, told, asked)
            assert failure == "unreadable" or faults
            assert result is aborted and asked == [] and told == [notice]
            assert beside() == [] and sorted(os.listdir(folder)) == sorted(before)
            if failure != "once":
                # the fault lasts: a second open refuses the same way
                again, _ = _by_the_window_asking(src, told, asked)
                assert again is aborted and asked == [] and told == [notice, notice]
                assert beside() == [] and sorted(os.listdir(folder)) == sorted(before)
        finally:
            marker.chmod(mode)
    assert _entries(folder) == before and (folder / lazy_sections.MARKER).exists() == lazy
    assert section_map.findMarker(str(folder)) == str(marker)
    for stub in stubs.values():
        lazy_sections.sectionBytes(stub, str(src))
    told.clear()
    resumed, _ = _by_the_window_asking(src, told, asked)
    try:
        assert told == [] and asked[-1:] == ["unsaved"] and resumed.filepath == str(own)
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
        section = resumed.loadSection(2)
        section.thickness = 0.654
        section.save()
        _save_as_the_window(resumed, switch)
    finally:
        resumed.close()
    assert not folder.exists() and beside() == []
    reopened = _open(src)
    try:
        assert {n: reopened.loadSection(n).src for n in sorted(reopened.sections)} == srcs
        assert reopened.loadSection(0).thickness == 0.321
        assert reopened.loadSection(2).thickness == 0.654
    finally:
        reopened.close()


def _tree(root) -> dict:
    """Every file under root, by its path from root: its bytes."""
    root = Path(root)
    if not root.exists():
        return {}
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _modes(folder) -> dict:
    return {p.name: stat.S_IMODE(os.lstat(p).st_mode) for p in Path(folder).iterdir()}


def _readable_again(parent, modes):
    """Each entry of every folder in parent, put back to its mode in modes
    (a folder set aside included), read and write for the owner if new."""
    for p in Path(parent).rglob("*"):
        if not p.is_symlink():
            os.chmod(p, modes.get(p.name, 0o755 if p.is_dir() else 0o644))


def _unreadable_stub(folder) -> Path:
    """The last section file in a folder that is a stub, made unreadable."""
    stub = max(
        (p for p in Path(folder).iterdir() if p.suffix[1:].isdigit() and lazy_sections.readStub(str(p))),
        key=lambda p: int(p.suffix[1:]),
    )
    stub.chmod(0)
    return stub


@STORE_SWITCH
@pytest.mark.parametrize(("folder_kind", "stub"), [
    ("eager", "no_stub"), ("lazy", "stubs_readable"), ("lazy", "stub_unreadable"),
], ids=["eager", "lazy", "lazy-stub_unreadable"])
@pytest.mark.parametrize("failure", ["read_once", "read_always", "open_once", "open_always", "unreadable"])
def test_an_open_refuses_a_folder_whose_marker_it_cannot_read_before_it_fills(failure, folder_kind, stub, switch, tmp_path, store_root, switch_on, monkeypatch):  # noqa: F811
    """A renumbered folder left by a crash with an edit, every section file
    written or with stubs (one of them unreadable, or none), opened by
    Series.openJser itself while the renumbering marker (the file with the
    marker's number) fails its own read or open, the first time only or
    every time, or cannot be opened at all. Whether it is the marker cannot
    be told, so the open refuses with the map notice before it fills, moves
    or replaces anything: the folder, both markers, every stub, the store
    and the saved series stay as they were, and nothing is told or set
    aside. Put right, an open resumes the folder with the edit; a second
    edit, a Save, a close and an open of the saved series keep both."""
    from PyReconstruct.modules.datatypes import section_map
    from PyReconstruct.modules.datatypes.series import SectionMapError

    src = _kept(_copy(PARITY, tmp_path / "original"))
    srcs = {n: s["src"] for n, s in enumerate(json.loads(src.read_bytes())["sections"])}
    with pytest.MonkeyPatch.context() as m:
        if folder_kind == "eager":
            _eager(m)
        folder, stubbed = _edited_and_left(src, renumber=True)
    lazy = (folder / lazy_sections.MARKER).exists()
    assert lazy == (folder_kind == "lazy") and bool(stubbed) == lazy
    own = folder / f"{src.stem}.ser"
    marker = folder / f"{src.stem}.{section_map.MARKER_NUMBER}"
    assert section_map.findMarker(str(folder)) == str(marker)
    stubs = {p.name: lazy_sections.readStub(str(p)) for p in folder.iterdir() if p.suffix[1:].isdigit()}
    stubs = {name: s for name, s in stubs.items() if s}
    before, modes = _entries(folder), _modes(folder)
    markers = {marker.name: marker.read_bytes()}
    if lazy:
        markers[lazy_sections.MARKER] = (folder / lazy_sections.MARKER).read_bytes()
    saved, stored = src.read_bytes(), _tree(store_root)
    beside = sorted(os.listdir(folder.parent))
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    problem = section_map.MAP_UNREADABLE.format(ser=own.name)
    asker, faults = _Quiet(), []
    with pytest.MonkeyPatch.context() as m:
        try:
            if stub == "stub_unreadable":
                bad = _unreadable_stub(folder)
                if os.access(bad, os.R_OK):
                    pytest.skip("a file with no permissions is still read here")
            if failure == "unreadable":
                marker.chmod(0)
                if os.access(marker, os.R_OK):
                    pytest.skip("a file with no permissions is still read here")
            elif failure.startswith("read"):
                real_read = os.read

                def failing_read(fd, n):
                    if os.path.samefile(fd, marker) and (failure == "read_always" or not faults):
                        faults.append(fd)
                        raise OSError(5, "injected: cannot read")
                    return real_read(fd, n)

                m.setattr(os, "read", failing_read)
            else:
                real_open = os.open

                def failing_open(path, *a, **k):
                    if str(path) == str(marker) and (failure == "open_always" or not faults):
                        faults.append(path)
                        raise PermissionError(13, "injected: cannot open")
                    return real_open(path, *a, **k)

                m.setattr(os, "open", failing_open)
            tries = 1 if failure.endswith("once") else 2
            for _ in range(tries):
                with pytest.raises(SectionMapError) as refused:
                    _open(src, notifier=asker)
                assert refused.value.problem == problem
                assert failure == "unreadable" or faults
                assert asker.told == [] and sorted(os.listdir(folder.parent)) == beside
                assert sorted(os.listdir(folder)) == sorted(before)
            if failure.endswith("once"):
                assert len(faults) == 1
        finally:
            _readable_again(folder.parent, modes)
    assert _entries(folder) == before and _modes(folder) == modes
    assert {name: (folder / name).read_bytes() for name in markers} == markers
    assert (folder / lazy_sections.MARKER).exists() == lazy
    assert section_map.findMarker(str(folder)) == str(marker)
    assert src.read_bytes() == saved and _tree(store_root) == stored
    assert sorted(os.listdir(folder.parent)) == beside
    for s in stubs.values():
        lazy_sections.sectionBytes(s, str(src))
    resumed = _open(src, notifier=asker)
    try:
        assert resumed.filepath == str(own)
        assert resumed.loadSection(0).thickness == 0.321
        assert {n: resumed.loadSection(n).src for n in sorted(resumed.sections)} == srcs
        section = resumed.loadSection(2)
        section.thickness = 0.654
        section.save()
        _save_as_the_window(resumed, switch)
    finally:
        # a resume by openJser leaves its folder at close (leave_open)
        resumed.close()
    for last in ("folder", "saved"):
        reopened = _open(src)
        try:
            assert {n: reopened.loadSection(n).src for n in sorted(reopened.sections)} == srcs
            assert reopened.loadSection(0).thickness == 0.321
            assert reopened.loadSection(2).thickness == 0.654
            # then closed for good: the next open reads the saved series
            reopened.leave_open = False
        finally:
            reopened.close()
        assert not folder.exists() and _moved_aside(folder) == []


@STORE_SWITCH
def test_an_open_sets_aside_a_folder_with_an_unreadable_stub_and_a_readable_marker(switch, tmp_path, store_root, switch_on, monkeypatch):  # noqa: F811
    """The control for the test above: a renumbered lazy folder left by a
    crash with an edit, one stub unreadable and the marker readable. The
    open fills what it can, sets the folder aside whole, says where, and
    opens the saved series, as it did before the marker read refused."""
    from PyReconstruct.modules.datatypes import section_map

    src = _kept(_copy(PARITY, tmp_path / "original"))
    folder, stubbed = _edited_and_left(src, renumber=True)
    assert stubbed and (folder / lazy_sections.MARKER).exists()
    marker = folder / f"{src.stem}.{section_map.MARKER_NUMBER}"
    text = marker.read_bytes()
    monkeypatch.setenv(store_open.ENV_SWITCH, switch)
    modes = _modes(folder)
    bad = _unreadable_stub(folder)
    try:
        if os.access(bad, os.R_OK):
            pytest.skip("a file with no permissions is still read here")
        asker = _Quiet()
        opened = _open(src, notifier=asker)
    finally:
        _readable_again(folder.parent, modes)
    aside = _moved_aside(folder)
    try:
        assert len(aside) == 1
        assert len(asker.told) == 1 and str(aside[0]) in asker.told[0]
        assert (aside[0] / marker.name).read_bytes() == text
        assert (aside[0] / lazy_sections.MARKER).exists()
        assert opened.loadSection(0).thickness != 0.321
    finally:
        _crash(opened)
