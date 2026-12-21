"""Where a trace import keeps its copies of the sections it changes.

A trace import copies each section file before it changes it, so that a
failure part way can put the series back (TraceImportRollback). The copies
went to the system temporary folder: with that folder full or read-only, an
import that had room beside the series failed at its first section. They now
go in a folder of their own beside the series' working folder, on the same
volume as the files they copy, where nothing that lists, saves or packs the
working folder sees them.

Each case runs with the system temporary folder unusable, read-only or full,
under both store settings, and ends with a Save and the .jser opened again.
"""
import errno
import os
import shutil
import stat
import sys
import tempfile

import pytest

from PyReconstruct.modules.datatypes import trace_import_rollback
from tests import test_trace_import_rollback as rollback
from tests import test_trace_import_rollback_gui as rollback_gui
from tests.test_trace_import_rollback import (
    BEFORE,
    BEGIN,
    IMPORTED,
    _assert_as_before,
    _content,
    _files,
    _read_fails_at,
    _reopened,
    _saved,
    _state,
)

# the rollback tests' fixtures: here and the other series, and the window's
# store setting, each under both store settings
pair = rollback.pair
store = rollback_gui.store

CAN_LOCK_FOLDERS = os.name != "nt" and getattr(os, "geteuid", lambda: 1)() != 0
needs_folder_permissions = pytest.mark.skipif(
    not CAN_LOCK_FOLDERS,
    reason="a folder's write permission does not stop this user writing in it",
)


@pytest.fixture(params=["read-only", "full"])
def temp_unusable(request, tmp_path, monkeypatch):
    """Make the system temporary folder unusable for the test, as a folder
    that cannot be written (read-only) or that has no room (full: each copy
    into it fails with ENOSPC). Returns the folder."""
    if request.param == "read-only" and not CAN_LOCK_FOLDERS:
        pytest.skip("a folder's write permission does not stop this user writing in it")
    temp = tmp_path / "system-temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("TMPDIR", str(temp))
    if request.param == "read-only":
        temp.chmod(stat.S_IRUSR | stat.S_IXUSR)
    else:
        copyfile = shutil.copyfile

        def no_room(src, dst, *args, **kwargs):
            if os.path.commonpath([os.path.abspath(dst), str(temp)]) == str(temp):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), dst)
            return copyfile(src, dst, *args, **kwargs)

        monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", no_room)
    yield temp
    temp.chmod(stat.S_IRWXU)


@pytest.fixture
def made(monkeypatch):
    """Each folder the import makes for its copies, in order."""
    folders = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp

    def recording(*args, **kwargs):
        folders.append(mkdtemp(*args, **kwargs))
        return folders[-1]

    monkeypatch.setattr(trace_import_rollback.tempfile, "mkdtemp", recording)
    return folders


def _beside(series):
    """The entries of the folder that holds the series' working folder."""
    return sorted(os.listdir(os.path.dirname(series.getwdir())))


def _assert_copies_beside(series, folder):
    """The folder is beside the working folder, on its volume, and in no
    folder the series lists, saves or packs."""
    wdir = series.getwdir()
    assert os.path.dirname(folder) == os.path.dirname(wdir)
    assert os.stat(os.path.dirname(folder)).st_dev == os.stat(wdir).st_dev
    assert os.path.commonpath([folder, wdir]) != wdir
    assert os.path.basename(folder) not in os.listdir(wdir)


def test_an_import_works_when_the_temp_folder_cannot_hold_copies(pair, temp_unusable, made):
    """The issue's case: the import has room beside the series and none in
    the system temporary folder. It completes, and removes its copies."""
    here, other, path = pair
    beside, names = _beside(here), sorted(os.listdir(here.getwdir()))

    here.importTraces(other, check_history=False)

    assert len(made) == 1
    _assert_copies_beside(here, made[0])
    assert not os.path.exists(made[0])
    assert _beside(here) == beside
    assert sorted(os.listdir(here.getwdir())) == names
    assert os.listdir(temp_unusable) == []
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert all(found[snum].get(IMPORTED) for snum in found)
    assert logged


def test_a_failed_import_puts_back_every_section_when_the_temp_folder_cannot_hold_copies(
        pair, temp_unusable, made):
    """Stopped at section 2, the import puts sections 0 and 1 back byte for
    byte from the copies beside the series, and removes them."""
    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    beside = _beside(here)

    with _read_fails_at(other, 2), pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False)

    _assert_as_before(here, before, files)
    assert _content(here) == content
    assert len(made) == 1
    _assert_copies_beside(here, made[0])
    assert not os.path.exists(made[0])
    assert _beside(here) == beside
    assert os.listdir(temp_unusable) == []
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged
    assert _saved(path) == content


def test_an_undo_stopped_part_way_keeps_its_copies_beside_the_series(
        pair, temp_unusable, made, monkeypatch):
    """A section that cannot go back keeps its copy, beside the working
    folder, and the error says where. A Save neither packs nor removes the
    copies, and the .jser holds the series' own sections only."""
    import PyReconstruct.modules.datatypes.series as series_module

    here, other, path = pair
    files = _files(here)
    write = series_module._atomicWrite

    def refuses(fp, data):
        if callable(data):
            raise OSError("injected restore failure")
        return write(fp, data)

    monkeypatch.setattr(series_module, "_atomicWrite", refuses)
    with _read_fails_at(other, 2), pytest.raises(OSError, match="injected section read") as raised:
        here.importTraces(other, check_history=False)
    monkeypatch.setattr(series_module, "_atomicWrite", write)

    notes = "\n".join(getattr(raised.value, "__notes__", []))
    assert len(made) == 1
    folder = made[0]
    _assert_copies_beside(here, folder)
    assert (
        "The import could not put back these sections; their files from "
        f"before the import are in {folder}: 0, 1"
    ) in notes
    kept = {}
    for snum in (0, 1):
        with open(os.path.join(folder, str(snum)), "rb") as f:
            kept[snum] = f.read()
        assert _digest(kept[snum]) == files[here.sections[snum]], "the copy is the file from before"
    assert os.listdir(temp_unusable) == []

    here.saveJser(path, close=True)
    assert sorted(os.listdir(folder)) == ["0", "1"]
    for snum in (0, 1):
        with open(os.path.join(folder, str(snum)), "rb") as f:
            assert f.read() == kept[snum]
    found, _logged = _reopened(path)
    assert sorted(found) == [0, 1, 2]


def _digest(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("at", [0, 1], ids=["first section", "second section"])
def test_a_copy_that_cannot_be_made_stops_the_import_and_says_where(pair, made, monkeypatch, at):
    """The series' own volume is full: the copy of a section fails. The
    import stops before changing that section, puts back any before it, and
    its error is a plain sentence that names the folder and says what
    changed. Nothing is left beside the series."""
    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    beside = _beside(here)
    copyfile = shutil.copyfile
    tried = []

    def full(src, dst, *args, **kwargs):
        if made and os.path.dirname(os.path.abspath(dst)) == made[0]:
            tried.append(dst)
            if len(tried) > at:
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), dst)
        return copyfile(src, dst, *args, **kwargs)

    monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", full)
    with pytest.raises(OSError) as raised:
        here.importTraces(other, check_history=False)

    folder = made[0]
    reason = os.strerror(errno.ENOSPC)
    if at == 0:
        expected = (
            f"The import changed nothing: PyReconstruct could not copy section 0 "
            f"into {folder} ({reason}). It copies each section there before "
            f"importing into it, so that a failed import can be undone."
        )
    else:
        expected = (
            f"The import stopped before section 1, and the sections it had "
            f"imported into are put back: PyReconstruct could not copy section 1 "
            f"into {folder} ({reason}). It copies each section there before "
            f"importing into it, so that a failed import can be undone."
        )
    assert str(raised.value) == expected
    assert isinstance(raised.value.__cause__, OSError)
    assert raised.value.__cause__.errno == errno.ENOSPC
    assert raised.value.errno == errno.ENOSPC
    _assert_as_before(here, before, files)
    assert _content(here) == content
    assert not os.path.exists(folder)
    assert _beside(here) == beside
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged


@needs_folder_permissions
def test_a_folder_for_the_copies_that_cannot_be_made_stops_the_import(pair, made):
    """The folder that holds the working folder cannot be written: no folder
    for the copies can be made there. The import changes nothing, and says
    which folder it could not write."""
    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    parent = os.path.dirname(here.getwdir())
    beside = _beside(here)

    os.chmod(parent, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(OSError) as raised:
            here.importTraces(other, check_history=False)
    finally:
        os.chmod(parent, stat.S_IRWXU)

    reason = os.strerror(errno.EACCES)
    assert str(raised.value) == (
        f"The import changed nothing: PyReconstruct could not make a folder in "
        f"{parent} to copy the sections into ({reason}). It copies each section "
        f"there before importing into it, so that a failed import can be undone."
    )
    assert made == []
    _assert_as_before(here, before, files)
    assert _content(here) == content
    assert _beside(here) == beside
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged


@pytest.mark.gui
def test_the_window_imports_when_the_temp_folder_cannot_hold_copies(
        store, main_window, main_window_dialogs, monkeypatch, tmp_path, temp_unusable):
    """Series > Import series data > From another series, through the real
    menu action, with the system temporary folder unusable: the import is
    successful, and a Save keeps it."""
    from PyReconstruct.modules.backend.progress import NullProgressReporter
    from PyReconstruct.modules.datatypes import Series
    from tests.test_trace_import_rollback_gui import (
        IMPORTED as GUI_IMPORTED,
        _choose,
        _other_series,
    )

    window = main_window
    window.series.setProgressReporter(NullProgressReporter)
    try:
        path = _other_series(window, tmp_path)
        raised = []
        monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
        beside = _beside(window.series)
        _choose(monkeypatch, path)
        window.importfromseries_act.trigger()

        assert raised == []
        assert "Import successful." in str(main_window_dialogs.notices)
        assert _beside(window.series) == beside
        window.saveAllData()
        for snum in window.series.sections:
            assert GUI_IMPORTED in window.series.loadSection(snum).contours
        series = window.series
        window.save_act.trigger()
        # with the store on, the .jser is written at close
        assert not series.modified and window._writeStoreSave(closing=True)
        copy = shutil.copyfile(window.series.jser_fp, tmp_path / "saved.jser")
        with Series.openJser(str(copy), progress=NullProgressReporter) as opened:
            for snum in opened.sections:
                assert GUI_IMPORTED in opened.loadSection(snum).contours
            assert BEGIN in str(opened.getFullHistory())
    finally:
        window.series.setProgressReporter(None)
