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
    """The record of the folder, less the folder it names, with the .jser it
    names spelled as the series spells it when it is that entry."""
    with open(working_baseline.recordPath(series), "rb") as f:
        doc = fast_loads(f.read())
    assert os.path.samefile(doc.pop("folder"), series.hidden_dir)
    if os.path.lexists(doc["jser"]) and os.path.samestat(os.lstat(doc["jser"]), os.lstat(series.jser_fp)):
        doc["jser"] = series.jser_fp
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
        m.setattr(working_baseline, "dropWriting", lambda *args: None)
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
            record = working_baseline.recordPath(series)
            assert not record.startswith(series.hidden_dir + os.sep)
        finally:
            series.close()
        # the close removed the folder, and its record
        assert not os.path.exists(record)
        assert not os.listdir(os.path.dirname(record))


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


## ---------------------------------------------------------------------------
## round two: spellings, retries, an older store, a close that overlaps an open
## ---------------------------------------------------------------------------

def _linked(tmp_path):
    """(real folder, a link to it): two spellings of one folder."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    return real, link


@pytest.mark.parametrize("first, again", [
    ("real", "real"), ("real", "link"), ("link", "real"), ("link", "link"),
])
def test_every_spelling_of_the_folder_finds_its_record(
    first, again, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    real, link = _linked(tmp_path)
    folders = {"real": real, "link": link}
    path, series, other = _saved(folders[first])
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    record = working_baseline.recordPath(series)
    _crash(series)
    path.write_bytes(other)
    resumed, _ = _resume(folders[again] / path.name, monkeypatch, store=False)
    try:
        assert os.path.samefile(resumed.hidden_dir, series.hidden_dir)
        assert working_baseline.recordPath(resumed) == record
        assert store_save.guardsJser(resumed)
        _edit(resumed, 0.3)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert (real / path.name).read_bytes() == other
        recovered = resumed.saveJser(close=True)
    finally:
        if not resumed.closed:
            resumed.close()
    assert (real / path.name).read_bytes() == other
    assert _thickness(type(path)(recovered)) == 0.3
    # the close removed the record by its one name
    assert not os.path.exists(record)


def _case_blind(folder):
    probe = folder / "Case-Probe"
    probe.mkdir()
    try:
        return (folder / "case-probe").exists()
    finally:
        probe.rmdir()


def test_a_case_spelling_of_the_folder_finds_its_record(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    if not _case_blind(tmp_path):
        pytest.skip("this disk tells names apart by case")
    folder = tmp_path / "Data"
    folder.mkdir()
    path, series, other = _saved(folder)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    record = working_baseline.recordPath(series)
    _crash(series)
    path.write_bytes(other)
    resumed, _ = _resume(tmp_path / "DATA" / "s.jser", monkeypatch, store=False)
    try:
        assert working_baseline.recordPath(resumed) == record
        _edit(resumed, 0.3)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert path.read_bytes() == other
    finally:
        resumed.close()


def test_a_linked_jser_is_replaced_as_a_file(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """A replace puts the new file in the link's place and leaves its target:
    the record names the link's entry, not the target."""
    target_folder = tmp_path / "elsewhere"
    target_folder.mkdir()
    target, series, other = _saved(target_folder)
    series.close()
    folder = tmp_path / "work"
    folder.mkdir()
    path = folder / "s.jser"
    path.symlink_to(target)
    series = _open(path)
    series.setNotifier(_Asked())
    try:
        assert _record(series)["jser"] == str(path)
        _edit(series, 0.3)
        series.saveJser()
        # the link's entry is a file now; the file it named is as it was
        assert path.is_file() and not path.is_symlink()
        assert _thickness(target) == 0.2 and _thickness(path) == 0.3
        assert _record(series) == {"jser": str(path), "sha256": _sha(path)}
        path.write_bytes(other)
        _edit(series, 0.35)
        with pytest.raises(SeriesSaveError):
            series.saveJser()
        assert path.read_bytes() == other
    finally:
        series.close()


def _record_write_fails(m):
    """The record cannot be written after a replace: its note can."""
    write = working_baseline._write

    def full(series, doc):
        if "writing" in doc:
            return write(series, doc)
        raise OSError(errno.ENOSPC, "no room for the record")

    m.setattr(working_baseline, "_write", full)


@pytest.mark.parametrize("retry", ["same bytes", "other bytes"])
def test_a_failed_retry_keeps_a_note_it_did_not_add(retry, tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    _crash(series)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        _edit(resumed, 0.3)
        with monkeypatch.context() as m:
            _record_write_fails(m)
            resumed.saveJser()
        written = _sha(path)
        assert written in _record(resumed)["writing"]
        if retry == "other bytes":
            _edit(resumed, 0.31)
        with monkeypatch.context() as m:
            _replace_fails(m, path)
            with pytest.raises(OSError):
                resumed.saveJser()
        # the note of the write that is on disk stays
        assert _sha(path) == written and written in _record(resumed)["writing"]
        _edit(resumed, 0.35)
        resumed.saveJser()
        assert _thickness(path) == 0.35
        assert _record(resumed) == {"jser": str(path), "sha256": _sha(path)}
        # and a real change is still refused
        path.write_bytes(other)
        _edit(resumed, 0.4)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert path.read_bytes() == other
    finally:
        resumed.close()


def test_a_failed_store_retry_keeps_a_note_it_did_not_add(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """The same through the store's write of the .jser (a close, Save As)."""
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    try:
        assert store_save.heldStore(series) is not None and store_save.ahead(series)
        with monkeypatch.context() as m:
            _record_write_fails(m)
            store_save.writeJser(series)
        written = _sha(path)
        assert _thickness(path) == 0.2 and written in _record(series)["writing"]
        with monkeypatch.context() as m:
            _replace_fails(m, path)
            with pytest.raises(OSError):
                store_save.writeJser(series)
        assert _sha(path) == written and written in _record(series)["writing"]
    finally:
        _crash(series)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        _edit(resumed, 0.35)
        resumed.saveJser()
        assert _thickness(path) == 0.35
        path.write_bytes(other)
        _edit(resumed, 0.4)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert path.read_bytes() == other
    finally:
        resumed.close()


@pytest.mark.parametrize("store", [True, False])
def test_an_older_store_does_not_overrule_the_folder(store, tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """The folder wrote the .jser after the store did; another writer puts the
    store's .jser back. The store holds that file, the folder's record does not."""
    path, series, _ = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    snapshot = path.read_bytes()
    _edit(series, 0.3)
    series.saveJser()
    assert _thickness(path) == 0.3
    _failed_close(series, monkeypatch)
    path.write_bytes(snapshot)
    resumed, notices = _resume(path, monkeypatch, store=store)
    try:
        assert store_save.heldStore(resumed) is None
        assert resumed.loadSection(0).thickness == 0.3
        _edit(resumed, 0.35)
        assert not resumed.saveToStore()
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        recovered = resumed.saveJser(close=True)
    finally:
        if not resumed.closed:
            resumed.close()
    assert path.read_bytes() == snapshot
    assert _thickness(type(path)(recovered)) == 0.35
    # the store, which holds only that .jser, opens it as before
    again = _open(path, _Asked())
    try:
        assert store_save.heldStore(again) is not None
        assert again.loadSection(0).thickness == 0.2
    finally:
        again.close()


def test_an_older_store_s_own_save_is_kept_aside(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """As above, with a Save in the store the .jser lacks: it is kept aside."""
    from PyReconstruct.modules.datatypes import store_recovery

    path, series, _ = _saved(tmp_path)  # 0.2 in the store, not in the .jser
    snapshot = path.read_bytes()
    _crash(series)
    first, _ = _resume(path, monkeypatch, store=False)
    _edit(first, 0.3)
    first.saveJser()  # the folder writes the .jser without the store
    assert _thickness(path) == 0.3
    first.leave_open = True
    first.close()
    path.write_bytes(snapshot)  # another writer puts back the store's .jser
    told = _Asked()
    resumed = _open(path, told)
    assert resumed.leave_open
    resumed.leave_open = False
    resumed.setNotifier(_Asked())
    try:
        assert store_save.heldStore(resumed) is None
        set_aside, = store_recovery.setAsideStores(str(path))
        assert any(set_aside in t and "kept aside" in t for t in told.told)
        _edit(resumed, 0.35)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        recovered = resumed.saveJser(close=True)
    finally:
        if not resumed.closed:
            resumed.close()
    assert path.read_bytes() == snapshot
    assert _thickness(type(path)(recovered)) == 0.35
    # the store's Save is in the set-aside file, untouched, and still listed
    assert store_recovery.setAsideStores(str(path)) == [set_aside]


def test_a_store_that_agrees_with_the_record_is_taken(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """The control: the store holds the .jser the folder last wrote."""
    path, series, _ = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    _crash(series)
    resumed, notices = _resume(path, monkeypatch, store=True)
    try:
        assert store_save.heldStore(resumed) is not None
        _edit(resumed, 0.3)
        assert resumed.saveToStore()
    finally:
        resumed.close()
    assert not [t for t in notices.told if "kept aside" in t]


@pytest.mark.parametrize("overlap", [False, True])
def test_a_close_never_removes_the_next_folder_s_record(overlap, tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """An open makes a new folder at the path while a close that moved the old
    one aside has not yet removed its record."""
    path, old, outside = _saved(tmp_path)
    old.setNotifier(_Asked())
    hidden = old.hidden_dir
    sessions = []

    def fresh():
        new = _open(path, _Asked())
        new.setNotifier(_Asked())
        assert store_save.heldStore(new) is not None
        assert working_baseline.expected(new) == {_sha(path)}
        sessions.append(new)

    rename = os.rename

    def then_open(src, dst):
        rename(src, dst)
        if str(src) == hidden:
            fresh()

    if overlap:
        with monkeypatch.context() as m:
            m.setattr(os, "rename", then_open)
            old.close()
    else:
        old.close()
        fresh()
    new, = sessions
    record = working_baseline.recordPath(new)
    assert os.path.isfile(record)
    _failed_close(new, monkeypatch)
    path.write_bytes(outside)
    resumed, _ = _resume(path, monkeypatch, store=True)
    try:
        assert store_save.heldStore(resumed) is None
        _edit(resumed, 0.3)
        recovered = resumed.saveJser(close=True)
    finally:
        if not resumed.closed:
            resumed.close()
    assert path.read_bytes() == outside
    assert _thickness(type(path)(recovered)) == 0.3


def test_a_folder_that_takes_another_number_finds_its_record(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """A disk mounted again can give the folder another file number: its
    record is the only one at its path, and the next write renames it."""
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    record = working_baseline.recordPath(series)
    _crash(series)
    # <path key>.<folder number>.json, for another number
    key, number, ext = os.path.basename(record).rsplit(".", 2)
    os.rename(record, os.path.join(os.path.dirname(record), f"{key}.{int(number) + 1}.{ext}"))
    path.write_bytes(other)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        _edit(resumed, 0.3)
        with pytest.raises(SeriesSaveError):
            resumed.saveJser()
        assert path.read_bytes() == other
    finally:
        resumed.close()


def test_a_record_gone_during_the_save_still_guards_it(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    """The guard chosen as the save began stands if the record goes before the replace."""
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    _failed_close(series, monkeypatch)
    _crash(series)
    path.write_bytes(other)
    resumed, _ = _resume(path, monkeypatch, store=False)
    try:
        record = working_baseline.recordPath(resumed)
        check = store_save.GuardedWrite._check

        def gone_then_check(self):
            if os.path.exists(record):
                os.remove(record)
            return check(self)

        _edit(resumed, 0.3)
        with monkeypatch.context() as m:
            m.setattr(store_save.GuardedWrite, "_check", gone_then_check)
            with pytest.raises(SeriesSaveError):
                resumed.saveJser()
        assert path.read_bytes() == other
    finally:
        resumed.close()
