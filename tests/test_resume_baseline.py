"""A working folder resumed after a failed close keeps the .jser another writer changed.

A close writes the .jser and then cannot remove the working folder (a file
held open), and PyReconstruct quits. Another writer changes the .jser. The
next open resumes the folder with no store to check the file against, and its
Save used to replace the other writer's file. The folder keeps a record of
the .jser it was opened from or last wrote (working_baseline.py), and a Save
with no store checks the file against it.
"""
import errno
import hashlib
import os

import pytest

from PyReconstruct.modules.constants import fast_loads
from PyReconstruct.modules.datatypes import store_open, store_save, working_baseline
from PyReconstruct.modules.datatypes.series import SeriesSaveError

from test_hybrid_store import PARITY, store_root  # noqa: F401  (fixture)
from test_store_conflict import _saved
from test_store_open import _Asked, _copy, _open, switch_on  # noqa: F401  (fixture)
from test_store_save import store_mode  # noqa: F401  (fixture)
from test_store_save_gui import kept  # noqa: F401  (fixture)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _record(series):
    """The record of the folder, less the folder it names."""
    with open(working_baseline.recordPath(series), "rb") as f:
        doc = fast_loads(f.read())
    assert doc.pop("folder") == os.path.abspath(series.hidden_dir)
    return doc


def _thickness(path):
    return fast_loads(path.read_bytes())["sections"][0]["thickness"]


def _edit(series, thickness):
    section = series.loadSection(0)
    section.thickness = thickness
    section.save()


def _failed_close(series, monkeypatch):
    """A close whose working folder cannot be moved aside (a file held open)."""
    rename = os.rename

    def locked(src, dst):
        if str(src) == series.hidden_dir:
            raise PermissionError(errno.EACCES, "working folder in use")
        return rename(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "rename", locked)
        with pytest.raises(PermissionError):
            series.close()
    assert not series.closed and os.path.isdir(series.hidden_dir)


def _crash(series):
    """PyReconstruct quits: the folder stays, and the store's lock goes."""
    store_save.release(series)


def _resume(path, monkeypatch, store=True):
    """Open the .jser again: the working folder is resumed, as after a crash."""
    with monkeypatch.context() as m:
        if not store:
            # the store cannot be had (another program has it, say)
            m.setattr(store_open.StoreForOpen, "attempt", staticmethod(lambda fp: None))
        resumed = _open(path, _Asked())
    assert resumed.leave_open  # resumed, not unpacked
    resumed.leave_open = False
    notices = _Asked()
    resumed.setNotifier(notices)
    return resumed, notices


def _replace_fails(m, path):
    """Every replace of the .jser fails, as on a disk that stops."""
    replace = os.replace

    def stopped(src, dst):
        if str(dst) == str(path):
            raise OSError(errno.EIO, "stopped")
        return replace(src, dst)

    m.setattr(os, "replace", stopped)


def _recovered(tmp_path):
    return sorted(tmp_path.glob("s recovered *.jser"))


@pytest.mark.parametrize("change_before_close", [False, True])
def test_a_resumed_save_keeps_the_file_another_writer_changed(
    change_before_close, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    opened = _sha(path)
    assert _record(series) == {"jser": str(path), "sha256": opened}
    if change_before_close:
        path.write_bytes(other)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    if change_before_close:
        # the close kept its Save beside the changed file
        first, = _recovered(tmp_path)
        assert _thickness(first) == 0.2
        assert _record(series)["sha256"] == opened
    else:
        # the close wrote the .jser, and the folder records it
        assert _record(series) == {"jser": str(path), "sha256": _sha(path)}
        written = _sha(path)
        path.write_bytes(other)
    _crash(series)
    resumed, notices = _resume(path, monkeypatch)
    try:
        assert store_save.heldStore(resumed) is None
        assert resumed.loadSection(0).thickness == 0.2
        # not taken from the changed file
        assert _sha(path) not in working_baseline.expected(resumed)
        assert working_baseline.expected(resumed) == {opened if change_before_close else written}
        _edit(resumed, 0.3)
        assert not resumed.saveToStore()
        with pytest.raises(SeriesSaveError, match=r"Save as\.\.\."):
            resumed.saveJser()
        assert path.read_bytes() == other
        assert not list(tmp_path.glob(".save-*.tmp"))
        # a close keeps the Save beside it, as with a store
        kept_fp = resumed.saveJser(close=True)
        assert resumed.closed and not os.path.exists(resumed.hidden_dir)
    finally:
        if not resumed.closed:
            resumed.close()
    assert path.read_bytes() == other
    assert kept_fp in map(str, _recovered(tmp_path))
    assert _thickness(type(path)(kept_fp)) == 0.3
    assert len(_recovered(tmp_path)) == (2 if change_before_close else 1)
    assert any("changed on disk" in t for t in notices.told)


def test_save_as_after_a_refusal_then_a_second_save(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    path.write_bytes(other)
    _crash(series)
    resumed, _ = _resume(path, monkeypatch)
    new = tmp_path / "local.jser"
    try:
        _edit(resumed, 0.3)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        resumed.saveAs(str(new))
        assert _thickness(new) == 0.3
        assert _record(resumed) == {"jser": str(new), "sha256": _sha(new)}
        _edit(resumed, 0.35)
        resumed.saveJser()
        assert _thickness(new) == 0.35
        assert _record(resumed) == {"jser": str(new), "sha256": _sha(new)}
        # the new file is guarded the same way
        new.write_bytes(other)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert new.read_bytes() == other
    finally:
        resumed.close()
    assert path.read_bytes() == other


@pytest.mark.parametrize("store", [True, False])
def test_an_unchanged_file_resumes_and_saves(store, tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    _crash(series)
    resumed, notices = _resume(path, monkeypatch, store=store)
    try:
        assert (store_save.heldStore(resumed) is not None) == store
        for thickness in (0.3, 0.35):
            _edit(resumed, thickness)
            if not resumed.saveToStore():
                resumed.saveJser()
            if not store:
                assert _thickness(path) == thickness
                assert _record(resumed) == {"jser": str(path), "sha256": _sha(path)}
        if not store:
            # a later change is refused all the same
            path.write_bytes(other)
            _edit(resumed, 0.4)
            with pytest.raises(SeriesSaveError):
                resumed.saveJser()
            assert path.read_bytes() == other
    finally:
        resumed.close()
    if store:
        assert _thickness(path) == 0.35
    assert not _recovered(tmp_path)
    assert not [t for t in notices.told if "changed on disk" in t]


def test_a_save_in_the_session_after_a_failed_close(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    assert store_save.heldStore(series) is None
    path.write_bytes(other)
    _edit(series, 0.3)
    with pytest.raises(SeriesSaveError):
        series.saveJser()
    assert path.read_bytes() == other
    recovered = series.saveJser(close=True)
    assert series.closed
    assert path.read_bytes() == other
    assert _thickness(type(path)(recovered)) == 0.3


@pytest.mark.parametrize("crash", ["before replace", "after replace"])
def test_a_crash_around_the_record(crash, tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    _crash(series)
    resumed, _ = _resume(path, monkeypatch, store=False)
    _edit(resumed, 0.3)
    before = _sha(path)
    with monkeypatch.context() as m:
        # the process stops: nothing after the crash runs
        m.setattr(working_baseline, "dropWriting", lambda series, digest: None)
        m.setattr(working_baseline, "record", lambda series, digest: None)
        if crash == "before replace":
            _replace_fails(m, path)
            with pytest.raises(OSError):
                resumed.saveJser()
            assert _sha(path) == before
        else:
            resumed.saveJser()
            assert _thickness(path) == 0.3
    doc = _record(resumed)
    noted, = doc["writing"]
    assert doc["sha256"] == before and noted != before
    if crash == "after replace":
        assert noted == _sha(path)
    resumed.leave_open = True
    resumed.close()
    # resumed again: either file is the folder's own
    again, notices = _resume(path, monkeypatch, store=False)
    try:
        _edit(again, 0.35)
        # a write that fails takes back its own note only
        with monkeypatch.context() as m:
            _replace_fails(m, path)
            with pytest.raises(OSError):
                again.saveJser()
        assert _record(again) == doc
        again.saveJser()
        assert _thickness(path) == 0.35
        assert _record(again) == {"jser": str(path), "sha256": _sha(path)}
        path.write_bytes(other)
        with pytest.raises(SeriesSaveError):
            again.saveJser()
        assert path.read_bytes() == other
    finally:
        again.close()


@pytest.mark.parametrize("changed, fail_note", [(True, False), (True, True), (False, False)])
def test_the_previous_record_survives_if_the_record_write_fails(
    changed, fail_note, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    write = working_baseline._write
    failed = []

    def full(series, doc):
        if "writing" in doc and not fail_note:
            return write(series, doc)
        failed.append("writing" in doc)
        raise OSError(errno.ENOSPC, "no room for the record")

    with monkeypatch.context() as m:
        m.setattr(working_baseline, "_write", full)
        _failed_close(series, monkeypatch)
    assert failed == ([True, False] if fail_note else [False])
    assert _thickness(path) == 0.2
    _crash(series)
    if changed:
        path.write_bytes(other)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        _edit(resumed, 0.3)
        if changed:
            with pytest.raises(SeriesSaveError):
                resumed.saveJser()
            assert path.read_bytes() == other
            recovered = resumed.saveJser(close=True)
            assert path.read_bytes() == other
            assert _thickness(type(path)(recovered)) == 0.3
        else:
            # The note made before replacement still identifies our own write.
            resumed.saveJser()
            assert _thickness(path) == 0.3
            assert _record(resumed) == {"jser": str(path), "sha256": _sha(path)}
    finally:
        if not resumed.closed:
            resumed.close()


def test_a_folder_with_no_record_saves_as_before(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """A folder made before the record existed: nothing to check, as before."""
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    os.remove(working_baseline.recordPath(series))
    path.write_bytes(other)
    _crash(series)
    resumed, _ = _resume(path, monkeypatch)
    try:
        # the resume does not take one from the changed file
        assert working_baseline.expected(resumed) is None
        assert not os.path.exists(working_baseline.recordPath(resumed))
        _edit(resumed, 0.3)
        resumed.saveJser()
        assert _thickness(path) == 0.3
        assert _record(resumed) == {"jser": str(path), "sha256": _sha(path)}
    finally:
        resumed.close()


def test_an_unreadable_record_matches_nothing(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    with open(working_baseline.recordPath(series), "wb") as f:
        f.write(b"{not json")
    _crash(series)
    before = path.read_bytes()
    # with the store, its own check decides (the file is unchanged)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        _edit(resumed, 0.3)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert path.read_bytes() == before
        recovered = resumed.saveJser(close=True)
    finally:
        if not resumed.closed:
            resumed.close()
    assert path.read_bytes() == before
    assert _thickness(type(path)(recovered)) == 0.3


def test_the_record_follows_each_open(tmp_path, switch_on, store_mode):  # noqa: F811
    path = _copy(PARITY, tmp_path / "s")
    for _ in range(2):  # the first open imports the .jser; the second comes from the store
        series = _open(path)
        try:
            assert _record(series) == {"jser": str(path), "sha256": _sha(path)}
            # kept beside the stores, not in the working folder
            assert not working_baseline.recordPath(series).startswith(series.hidden_dir + os.sep)
        finally:
            series.close()
        # the close removed the folder, and its record
        assert not os.path.exists(working_baseline.recordPath(series))


def test_no_record_with_the_switch_off(tmp_path, store_root, monkeypatch):  # noqa: F811
    monkeypatch.setenv(store_open.ENV_SWITCH, "0")
    path = _copy(PARITY, tmp_path / "s")
    series = _open(path)
    try:
        record = working_baseline.recordPath(series)
        assert not os.path.exists(record)
        _edit(series, 0.3)
        series.saveJser()
        assert not os.path.exists(record)
        assert not store_save.guardsJser(series)
    finally:
        series.close()


def test_a_save_and_a_close_never_read_the_setting(tmp_path, store_root, monkeypatch):  # noqa: F811
    # with the switch unset the setting decides, and reading it opens the
    # stored settings: a script that opens a series headless and loads Qt
    # later must not reach them (crop_zarr.py in test_crop_zarr_cli.py)
    from PyReconstruct.modules.datatypes import local_stores

    reads = []
    monkeypatch.setattr(local_stores, "settingOn", lambda: reads.append(1) or False)
    monkeypatch.delenv(store_open.ENV_SWITCH, raising=False)
    series = _open(_copy(PARITY, tmp_path / "off"))
    try:
        del reads[:]
        _edit(series, 0.3)
        series.saveJser()
        assert not os.path.exists(working_baseline.recordPath(series))
    finally:
        series.close()
    assert reads == []

    # the open decides: a series opened with the switch on keeps its record
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")
    path = _copy(PARITY, tmp_path / "on")
    series = _open(path)
    try:
        monkeypatch.delenv(store_open.ENV_SWITCH)
        _edit(series, 0.3)
        series.saveJser()
        assert _record(series)["sha256"] == _sha(path)
        record = working_baseline.recordPath(series)
    finally:
        series.close()
    assert reads == [] and not os.path.exists(record)


@pytest.mark.gui
def test_the_window_resumes_and_keeps_the_other_writer_s_file(
    kept, main_window_dialogs, store_mode, monkeypatch,  # noqa: F811
):
    from PyReconstruct.modules.gui.main import main_window as mw
    from test_store_save_gui import _backups, _move_a_trace, _opened_as_today, _saved_in_the_store, _window

    window = _window(kept)
    window.series.setNotifier(_Asked())
    snum, saved = _saved_in_the_store(window)
    rename = os.rename

    def locked(src, dst):
        if str(src) == window.series.hidden_dir:
            raise PermissionError("working folder in use")
        return rename(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "rename", locked)
        assert not window.close()
    # the .jser holds the Save; PyReconstruct quits without removing the folder
    _opened_as_today(kept, snum, saved, monkeypatch)
    store_save.release(window.series)
    window.series.leave_open = True
    window.series.modified = False
    assert window.close()
    other = kept.read_bytes() + b" "
    kept.write_bytes(other)

    monkeypatch.setattr(mw, "unsavedNotify", lambda: True)
    # the first window's timer file would say the series is still open
    monkeypatch.setattr(mw.MainWindow, "_seriesHolder", staticmethod(lambda folder: None))
    window = _window(kept)
    try:
        backups = _backups(window)
        window.series.setNotifier(_Asked())
        assert store_save.heldStore(window.series) is None
        _, latest = _move_a_trace(window)
        assert window.saveToJser() == "cancel"
        assert kept.read_bytes() == other and window.series.modified
        main_window_dialogs.save_response = "yes"
        assert window.close()
    finally:
        if not window.series.closed:
            window.close()
    assert kept.read_bytes() == other and not backups
    recovered, = kept.parent.glob(f"{kept.stem} recovered *.jser")
    _opened_as_today(recovered, snum, latest, monkeypatch)
