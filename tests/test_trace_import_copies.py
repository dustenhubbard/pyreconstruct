"""Where a trace import keeps its copies of the sections it changes.

A trace import copies each section file before it changes it, so that a
failure part way can put the series back (TraceImportRollback). The copies
went to the system temporary folder: with that folder full or read-only, an
import that had room beside the series failed at its first section. They now
go in a folder of their own beside the series' working folder, on the same
volume as the files they copy, where nothing that lists, saves or packs the
working folder sees them.

The cases that take temp_unusable run with the system temporary folder
read-only or full. Each case runs under both store settings, and most end
with a Save and the .jser opened again.
"""
import errno
import html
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
    wdir = os.path.realpath(series.getwdir())
    assert os.path.samefile(os.path.dirname(folder), os.path.dirname(wdir))
    assert os.stat(os.path.dirname(folder)).st_dev == os.stat(wdir).st_dev
    assert os.path.commonpath([os.path.realpath(folder), wdir]) != wdir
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
            f"The import stopped before section 1: PyReconstruct could not copy "
            f"section 1 into {folder} ({reason}). It copies each section there "
            f"before importing into it, so that a failed import can be undone. "
            f"The sections it had imported into are back as they were."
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


@pytest.mark.parametrize("persistent", [False, True], ids=["room again", "still full"])
def test_a_copy_that_fails_part_way_says_what_is_still_changed(
        pair, made, monkeypatch, tmp_path, persistent):
    """The series' volume fills as the import copies section 1, after it
    imported into section 0. Putting section 0 back writes a new file beside
    it, which needs room too.

    With room again by then, section 0 goes back, and the error says so. With
    the volume still full, section 0 cannot go back: the error the window
    shows says, before any Save, that section 0 still holds the imported
    traces and where its file from before the import is, and the report has
    the same. Then room comes back, and a Save keeps what the error said."""
    import builtins

    from PyReconstruct.modules.backend.func import logging_setup
    from PyReconstruct.modules.backend.func.error_report import build_error_report_from_exception
    from PyReconstruct.modules.gui.utils import errors

    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    first = here.presentSection(0)
    with open(first, "rb") as f:
        original = f.read()
    volume = os.path.dirname(here.getwdir())
    real_open = builtins.open
    denied = []

    def no_room(file, mode="r", *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and any(c in mode for c in "wxa+"):
            where = os.path.abspath(file)
            copy_of_1 = bool(made) and where == os.path.join(made[0], "1")
            on_volume = os.path.commonpath([where, volume]) == volume
            if copy_of_1 or (persistent and denied and on_volume):
                denied.append(where)
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), file)
        return real_open(file, mode, *args, **kwargs)

    with monkeypatch.context() as full, pytest.raises(OSError) as raised:
        full.setattr(builtins, "open", no_room)
        here.importTraces(other, check_history=False)

    error = raised.value
    folder = made[0]
    reason = os.strerror(errno.ENOSPC)
    stopped = (
        f"The import stopped before section 1: PyReconstruct could not copy "
        f"section 1 into {folder} ({reason}). It copies each section there "
        f"before importing into it, so that a failed import can be undone."
    )
    assert error.errno == errno.ENOSPC
    assert error.__cause__.errno == errno.ENOSPC

    # what the window shows: the summary, then the report
    shown = []
    monkeypatch.setattr(sys, "__excepthook__", lambda *exc: None)
    monkeypatch.setattr(logging_setup, "log_file_path", lambda: tmp_path / "log.txt")
    monkeypatch.setattr(errors, "show_error_report", lambda *args, **kwargs: shown.append(args))
    errors.customExcepthook(OSError, error, error.__traceback__)
    summary, report = shown[0]
    assert report == build_error_report_from_exception(error)

    if persistent:
        assert len(denied) >= 2, "the copy and the write putting section 0 back"
        assert str(error) == (
            f"{stopped} Section 0 could not be put back and still holds the "
            f"imported traces: a Save now keeps them. Its file from before "
            f"the import is in {folder}."
        )
        assert "could not be put back" in summary
        assert html.escape(folder) in summary
        assert (
            "The import could not put back these sections; their files from "
            f"before the import are in {folder}: 0"
        ) in report
        with open(first, "rb") as f:
            assert f.read() != original, "section 0 holds the import"
        with open(os.path.join(folder, "0"), "rb") as f:
            assert f.read() == original
        assert sorted(os.listdir(folder)) == ["0"]
    else:
        assert len(denied) == 1
        assert str(error) == (
            f"{stopped} The sections it had imported into are back as they were."
        )
        assert "back as they were" in summary
        assert "could not" not in summary.replace(
            f"could not copy section 1 into {html.escape(folder)}", "")
        assert "could not put back" not in report
        with open(first, "rb") as f:
            assert f.read() == original
        _assert_as_before(here, before, files)
        assert _content(here) == content
        assert not os.path.exists(folder)

    # room again: a Save keeps what the error said
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert not logged
    if persistent:
        assert found[0][IMPORTED] == 2
        assert found[1] == BEFORE[1] and found[2] == BEFORE[2]
        shutil.rmtree(folder)
    else:
        assert found == BEFORE
        assert _saved(path) == content


def test_a_section_the_import_left_as_it_was_is_not_named(pair, made, monkeypatch):
    """An import whose filter matches no object keeps a copy of each section
    and changes none. The volume fills as it copies section 2, and stays
    full. Sections 0 and 1 hold what they held, so nothing needs writing to
    put them back: the error says they are back, and none is named as still
    holding imported traces."""
    import builtins

    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    volume = os.path.dirname(here.getwdir())
    real_open = builtins.open
    denied = []

    def no_room(file, mode="r", *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and any(c in mode for c in "wxa+"):
            where = os.path.abspath(file)
            copy_of_2 = bool(made) and where == os.path.join(made[0], "2")
            if copy_of_2 or (denied and os.path.commonpath([where, volume]) == volume):
                denied.append(where)
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), file)
        return real_open(file, mode, *args, **kwargs)

    with monkeypatch.context() as full, pytest.raises(OSError) as raised:
        full.setattr(builtins, "open", no_room)
        here.importTraces(other, regex_filters=["^matches nothing$"], check_history=False)

    folder = made[0]
    assert denied == [os.path.join(folder, "2")]
    assert str(raised.value) == (
        f"The import stopped before section 2: PyReconstruct could not copy "
        f"section 2 into {folder} ({os.strerror(errno.ENOSPC)}). It copies each "
        f"section there before importing into it, so that a failed import can "
        f"be undone. The sections it had imported into are back as they were."
    )
    assert "could not put back" not in "\n".join(getattr(raised.value, "__notes__", []))
    _assert_as_before(here, before, files)
    assert _content(here) == content
    assert not os.path.exists(folder)
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged


def _link(link, target):
    """Make link a folder link to target, or skip where that is not allowed."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"cannot make a folder link here: {error}")


def test_a_path_through_a_link_and_up_puts_the_copies_beside_the_working_folder(
        pair, made, tmp_path):
    """The series is opened as shortcut/images/../here.jser, where
    shortcut/images links to images, beside here.jser. Up from the link is
    the folder that holds here.jser and its working folder; up from the
    path as written is shortcut, which here cannot be written. The copies
    go beside the working folder, and the import works."""
    from PyReconstruct.modules.backend.progress import NullProgressReporter
    from PyReconstruct.modules.datatypes import Series

    here, other, path = pair
    here.close()
    (tmp_path / "images").mkdir()
    shortcut = tmp_path / "shortcut"
    shortcut.mkdir()
    _link(shortcut / "images", tmp_path / "images")
    aliased = str(shortcut / "images" / ".." / "here.jser")
    assert os.path.samefile(aliased, path)

    opened = Series.openJser(aliased, progress=NullProgressReporter)
    try:
        opened.setProgressReporter(NullProgressReporter)
        wdir = opened.getwdir()
        if CAN_LOCK_FOLDERS:
            shortcut.chmod(stat.S_IRUSR | stat.S_IXUSR)
        try:
            opened.importTraces(other, check_history=False)
        finally:
            shortcut.chmod(stat.S_IRWXU)
        # the open made its own folder too, before the import
        copies = [
            folder for folder in made
            if os.path.basename(folder).startswith(trace_import_rollback.COPIES_PREFIX)
        ]
        assert len(copies) == 1
        assert os.path.samefile(os.path.dirname(copies[0]), tmp_path)
        assert os.path.samefile(
            os.path.dirname(copies[0]), os.path.dirname(os.path.realpath(wdir)))
        assert not os.path.exists(copies[0])
        assert sorted(os.listdir(shortcut)) == ["images"]
        for snum in opened.sections:
            assert IMPORTED in opened.loadSection(snum).contours
        assert BEGIN in str(opened.getFullHistory())
    finally:
        opened.close()


def test_a_link_in_the_working_folder_does_not_put_the_copies_in_it(pair, made, tmp_path):
    """A section file reached through a link in the working folder and up
    from it, <working folder>/jump/../<working folder's name>/<file>, where
    jump links to a folder beside the working folder: the file is the
    section's own. Up from the path as written is the working folder
    itself; the copies go beside it, not in it."""
    from types import SimpleNamespace

    from PyReconstruct.modules.datatypes.trace_import_rollback import TraceImportRollback

    here, _, _ = pair
    wdir = os.path.realpath(here.getwdir())
    (tmp_path / "images").mkdir()
    _link(os.path.join(wdir, "jump"), tmp_path / "images")
    filename = os.path.basename(here.presentSection(0))
    aliased = os.path.join(wdir, "jump", "..", os.path.basename(wdir), filename)
    assert os.path.samefile(aliased, here.presentSection(0))

    try:
        with TraceImportRollback(here) as undo:
            undo.keep(SimpleNamespace(n=0, filepath=aliased, contours={}))
            assert os.path.samefile(os.path.dirname(undo.folder), os.path.dirname(wdir))
            assert os.path.commonpath([os.path.realpath(undo.folder), wdir]) != wdir
            with open(os.path.join(undo.folder, "0"), "rb") as kept, \
                    open(here.presentSection(0), "rb") as section:
                assert kept.read() == section.read()
    finally:
        os.remove(os.path.join(wdir, "jump"))
    assert len(made) == 1 and not os.path.exists(made[0])
