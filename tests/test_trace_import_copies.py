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
window = rollback_gui.window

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


def _copies(made):
    """The folders of copies among those made: an open of a series makes
    folders with the same call."""
    return [
        folder for folder in made
        if os.path.basename(folder).startswith(trace_import_rollback.COPIES_PREFIX)
    ]


def _where(folder):
    """How the error ends when it names the folder of copies: by its own
    name, short whatever the path, and where it is, with its full path and
    why the import stopped left to the report."""
    return (
        f"from before the import {{verb}} in the folder "
        f"{os.path.basename(folder)}, beside the series file. The report below "
        f"gives that folder's full path and why the import stopped."
    )


def _unconfirmed(numbers, folder):
    """The error when PyReconstruct could not confirm that the sections are
    back: what they may hold, and the folder their files from before the
    import are in, by name; it claims nothing about what they do hold, and
    neither the folder's path nor the copy's own error is in it."""
    if isinstance(numbers, int):
        return (
            f"PyReconstruct could not confirm that section {numbers} is back as "
            f"it was. It may still hold changes the import made, including "
            f"traces it removed, and saving now may keep them. Its file "
            + _where(folder).format(verb="is")
        )
    return (
        f"PyReconstruct could not confirm that sections {numbers} are back as "
        f"they were. They may still hold changes the import made, including "
        f"traces it removed, and saving now may keep them. Their files "
        + _where(folder).format(verb="are")
    )


def _unconfirmed_of_many(numbers, folder):
    """The error when PyReconstruct could not confirm that more sections are
    back than it names: the first five, and how many more, which the report
    lists."""
    shown = ", ".join(str(snum) for snum in numbers[:5])
    return (
        f"PyReconstruct could not confirm that {len(numbers)} sections are back "
        f"as they were ({shown} and {len(numbers) - 5} more, all listed in the "
        f"report). They may still hold changes the import made, including "
        f"traces it removed, and saving now may keep them. Their files "
        + _where(folder).format(verb="are")
    )


def _assert_unconfirmed(error, said, stopped):
    """The error says `said`, and only that; the copy's own error, which
    names the folder's full path, comes first in the report."""
    assert str(error) == said
    assert error.__notes__[0] == stopped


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


@pytest.mark.gui
@pytest.mark.parametrize("persistent", [False, True], ids=["room again", "still full"])
def test_a_copy_that_fails_part_way_says_what_is_still_changed(
        qapp, pair, made, monkeypatch, tmp_path, persistent):
    """The series' volume fills as the import copies section 1, after it
    imported into section 0. Putting section 0 back writes a new file beside
    it, which needs room too.

    With room again by then, section 0 goes back, and the error says so. With
    the volume still full, section 0 cannot go back: the error says, before
    any Save, that PyReconstruct could not confirm section 0 is back, that
    saving may keep the import's changes, and where its file from before the
    import is, and the report has the same. The error window, opened by the
    real error hook, shows that summary, and the report. Then room comes
    back, and a Save keeps what the error said it may. (A second import in
    the same session: test_each_import_left_unconfirmed_opens_its_own_error_window.
    The window's starting size:
    test_the_window_shows_what_saving_may_keep_and_where_the_files_are_at_its_size.)"""
    import builtins

    from PySide6.QtWidgets import QLabel, QPlainTextEdit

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

    # what the window shows, through the real hook and error window (only
    # its modal loop skipped): the summary, then the report
    shown = []

    def shown_not_waited_for(dialog):
        shown.append((
            dialog.findChild(QLabel).text(),
            dialog.findChild(QPlainTextEdit).toPlainText(),
        ))
        return 0

    with monkeypatch.context() as hook:
        hook.delenv("PYRECON_UNATTENDED", raising=False)
        hook.setattr(errors, "_reported_signatures", set())
        hook.setattr(errors.ErrorReportDialog, "exec", shown_not_waited_for)
        hook.setattr(logging_setup, "log_file_path", lambda: tmp_path / "error.log")
        hook.setattr(sys, "__excepthook__", lambda *exc: None)
        errors.customExcepthook(OSError, error, error.__traceback__)
    (summary, report), = shown
    assert report == build_error_report_from_exception(error)
    assert html.escape(str(error)) in summary

    if persistent:
        assert len(denied) >= 2, "the copy and the write putting section 0 back"
        _assert_unconfirmed(error, _unconfirmed(0, folder), stopped)
        assert stopped in report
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
        assert "The sections it had imported into are back as they were." in summary
        assert "could not confirm" not in summary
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


def _stopped_at(snum, folder, reason):
    """How keep()'s error starts when the copy of a later section fails."""
    return (
        f"The import stopped before section {snum}: PyReconstruct could not "
        f"copy section {snum} into {folder} ({reason}). It copies each section "
        f"there before importing into it, so that a failed import can be undone."
    )


def test_an_import_that_removed_traces_it_could_not_put_back_says_they_may_be_gone(
        pair, made, monkeypatch, tmp_path):
    """The other series deleted MINE, and the import, checking the shared
    history, takes that deletion to section 0 here. The copy of section 1
    then has no room, and neither has the write putting section 0 back.
    Section 0 has lost a trace, not gained one: the error says it may hold
    changes the import made, including traces it removed, and that saving
    may keep them, and names the file from before the import. The report
    names it too, the copy is that file, and a Save keeps section 0 without
    MINE, with no import in the history."""
    import PyReconstruct.modules.datatypes.series as series_module
    from PyReconstruct.modules.backend.func.error_report import build_error_report_from_exception
    from tests.test_trace_import_rollback import MINE, _shared_history

    here, _, path = pair
    other, _ = _shared_history(here, tmp_path, (MINE, "delete"), None)
    first = here.presentSection(0)
    with open(first, "rb") as f:
        original = f.read()
    reason = os.strerror(errno.ENOSPC)
    copyfile = shutil.copyfile
    write = series_module._atomicWrite

    def no_room_for_1(src, dst, *args, **kwargs):
        if _copies(made) and os.path.abspath(dst) == os.path.join(_copies(made)[0], "1"):
            raise OSError(errno.ENOSPC, reason, dst)
        return copyfile(src, dst, *args, **kwargs)

    def no_room_to_put_back(fp, data):
        if callable(data):
            raise OSError(errno.ENOSPC, reason, fp)
        return write(fp, data)

    try:
        with monkeypatch.context() as full, pytest.raises(OSError) as raised:
            full.setattr(trace_import_rollback.shutil, "copyfile", no_room_for_1)
            full.setattr(series_module, "_atomicWrite", no_room_to_put_back)
            here.importTraces(other, check_history=True)
    finally:
        other.close()

    folder, = _copies(made)
    _assert_unconfirmed(raised.value, _unconfirmed(0, folder), _stopped_at(1, folder, reason))
    assert (
        "The import could not put back these sections; their files from "
        f"before the import are in {folder}: 0"
    ) in build_error_report_from_exception(raised.value)
    with open(first, "rb") as f:
        assert f.read() != original, "section 0 holds the import's change"
    with open(os.path.join(folder, "0"), "rb") as f:
        assert f.read() == original
    assert sorted(os.listdir(folder)) == ["0"]

    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert MINE not in found[0], "the import removed MINE, and a Save kept that"
    assert found[0] == {IMPORTED: 1}
    assert found[1] == BEFORE[1] and found[2] == BEFORE[2]
    assert not logged
    shutil.rmtree(folder)


@needs_folder_permissions
def test_a_section_left_as_it_was_whose_copy_cannot_be_read_is_not_said_to_be_changed(
        pair, made, monkeypatch):
    """An import whose filter matches no object keeps a copy of sections 0
    and 1 and changes neither. As it copies section 2 its folder of copies
    turns unreadable: the copy of section 2 fails, and so does reading the
    copies of 0 and 1 to compare. PyReconstruct cannot confirm they are back,
    and says only that: not that they hold the import. Their files are
    unchanged, and a Save keeps them as they were."""
    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    copyfile = shutil.copyfile

    def unreadable(src, dst, *args, **kwargs):
        if made and os.path.abspath(dst) == os.path.join(made[0], "2"):
            os.chmod(made[0], 0)
        return copyfile(src, dst, *args, **kwargs)

    try:
        with monkeypatch.context() as m, pytest.raises(OSError) as raised:
            m.setattr(trace_import_rollback.shutil, "copyfile", unreadable)
            here.importTraces(other, regex_filters=["^matches nothing$"], check_history=False)
    finally:
        if made:
            os.chmod(made[0], stat.S_IRWXU)

    folder = made[0]
    reason = os.strerror(errno.EACCES)
    _assert_unconfirmed(
        raised.value, _unconfirmed('0 and 1', folder), _stopped_at(2, folder, reason))
    assert "holds the imported" not in str(raised.value)
    _assert_as_before(here, before, files)
    for snum in (0, 1):
        with open(os.path.join(folder, str(snum)), "rb") as kept, \
                open(here.presentSection(snum), "rb") as section:
            assert kept.read() == section.read()
    here.saveJser(path, close=True)
    assert _reopened(path) == (BEFORE, False)
    assert _saved(path) == content
    shutil.rmtree(folder)


def test_a_section_put_back_before_an_error_is_not_said_to_hold_the_import(
        pair, made, monkeypatch):
    """The copy of section 1 has no room. Putting section 0 back replaces
    its file with the original, and then the replace reports an error. The
    file is back, but PyReconstruct cannot know that from an error: it says
    it could not confirm section 0, and does not say what it holds. A Save
    keeps the original."""
    here, other, path = pair
    first = here.presentSection(0)
    with open(first, "rb") as f:
        original = f.read()
    reason = os.strerror(errno.ENOSPC)
    copyfile, replace = shutil.copyfile, os.replace
    full = []

    def no_room_for_1(src, dst, *args, **kwargs):
        if made and os.path.abspath(dst) == os.path.join(made[0], "1"):
            full.append(dst)
            raise OSError(errno.ENOSPC, reason, dst)
        return copyfile(src, dst, *args, **kwargs)

    def replaced_then_error(src, dst, *args, **kwargs):
        replace(src, dst, *args, **kwargs)
        if full and os.path.abspath(dst) == os.path.abspath(first):
            raise OSError(errno.EIO, os.strerror(errno.EIO), dst)

    with monkeypatch.context() as late, pytest.raises(OSError) as raised:
        late.setattr(trace_import_rollback.shutil, "copyfile", no_room_for_1)
        late.setattr(os, "replace", replaced_then_error)
        here.importTraces(other, check_history=False)

    folder = made[0]
    _assert_unconfirmed(raised.value, _unconfirmed(0, folder), _stopped_at(1, folder, reason))
    with open(first, "rb") as f:
        assert f.read() == original, "the file went back before the error"
    with open(os.path.join(folder, "0"), "rb") as f:
        assert f.read() == original
    here.saveJser(path, close=True)
    assert _reopened(path) == (BEFORE, False)
    shutil.rmtree(folder)


## a trace only the second file in the window test has
SECOND = "second_file_square"


@pytest.mark.gui
def test_each_import_left_unconfirmed_opens_its_own_error_window(
        store, window, made, tmp_path, monkeypatch):
    """Series > Import series data > From another series, four times in one
    session, through the real menu action and the real error hook, with each
    error window built and only its modal loop skipped:

    1. the first copy is refused: the import changed nothing, and its window
       says a repeat goes to the log;
    2. the copy of the second section has no room, nor has the write putting
       the first back: a window says PyReconstruct could not confirm the
       first section is back, and names this import's folder;
    3. the same again from a second file, with a trace of its own and a new
       folder: its own window, naming that folder, though the error comes
       from the same line as 1 and 2;
    4. the first copy refused again: a repeat of 1, which goes to the log
       only, as any repeated fault does.

    Then Save and open the .jser again: the first section holds both
    imports, as the windows said it may, and the history neither. The folder
    from 2 holds the section's file from before it."""
    import builtins

    from PySide6.QtWidgets import QLabel, QPlainTextEdit

    from PyReconstruct.modules.backend.func import logging_setup
    from PyReconstruct.modules.backend.progress import NullProgressReporter
    from PyReconstruct.modules.datatypes import Series
    from PyReconstruct.modules.datatypes.trace import Trace
    from PyReconstruct.modules.gui.utils import errors
    from tests.test_undo_object_followups import _square
    from tests.test_trace_import_rollback_gui import (
        BEGIN as GUI_BEGIN,
        IMPORTED as GUI_IMPORTED,
        _choose,
        _opened,
        _other_series,
    )

    first_file = _other_series(window, tmp_path)
    # a second file with a trace of its own, so that an import from it after
    # one from the first still changes the section
    second_file = shutil.copyfile(first_file, tmp_path / "again.jser")
    with Series.openJser(str(second_file), progress=NullProgressReporter) as second:
        for snum in second.sections:
            section = second.loadSection(snum)
            trace = Trace(SECOND, (0, 255, 0), True)
            trace.points = _square(second, 0.3)
            section.addTrace(trace)
            section.save()
        second.saveJser(str(second_file))
    a, b = sorted(window.series.sections)[:2]
    shown = []

    def shown_not_waited_for(dialog):
        shown.append((
            dialog.findChild(QLabel).text(),
            dialog.findChild(QPlainTextEdit).toPlainText(),
        ))
        return 0

    log = tmp_path / "error.log"
    monkeypatch.delenv("PYRECON_UNATTENDED", raising=False)
    monkeypatch.setattr(errors, "_reported_signatures", set())
    monkeypatch.setattr(errors.ErrorReportDialog, "exec", shown_not_waited_for)
    monkeypatch.setattr(logging_setup, "log_file_path", lambda: log)
    monkeypatch.setattr(sys, "__excepthook__", lambda *exc: None)
    monkeypatch.setattr(sys, "excepthook", errors.customExcepthook)
    real_open = builtins.open
    repeat = "instead of opening another window"

    def attempt(source, fault):
        full = []
        earlier = len(_copies(made))

        def failing(file, mode="r", *args, **kwargs):
            if isinstance(file, (str, os.PathLike)):
                where = os.path.abspath(file)
                ours = _copies(made)[earlier:]
                if ours and os.path.dirname(where) == ours[0] and "w" in mode:
                    if fault == "refused":
                        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), file)
                    if os.path.basename(where) == str(b):
                        full.append(where)
                        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), file)
                if full and "x" in mode:
                    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), file)
            return real_open(file, mode, *args, **kwargs)

        with monkeypatch.context() as m:
            _choose(m, source)
            m.setattr(builtins, "open", failing)
            window.importfromseries_act.trigger()
        assert len(_copies(made)) == earlier + 1
        return _copies(made)[-1]

    attempt(first_file, "refused")
    assert len(shown) == 1
    assert "The import changed nothing" in shown[0][0]
    assert repeat in shown[0][0]

    window.saveAllData()
    with open(window.series.presentSection(a), "rb") as f:
        original = f.read()

    folders = []
    for source in (first_file, second_file):
        folders.append(attempt(source, "full"))
        summary, report = shown[-1]
        assert len(shown) == len(folders) + 1, "each unconfirmed import opens its window"
        assert html.escape(_unconfirmed(a, folders[-1])) in summary
        assert repeat not in summary
        assert (
            "The import could not put back these sections; their files from "
            f"before the import are in {folders[-1]}: {a}"
        ) in report
    assert folders[0] != folders[1]

    attempt(second_file, "refused")
    assert len(shown) == 3, "a repeat of an error that changed nothing goes to the log"
    assert log.read_text().count("The import changed nothing") == 2

    with open(os.path.join(folders[0], str(a)), "rb") as f:
        assert f.read() == original
    window.save_act.trigger()
    assert window._writeStoreSave(closing=True)
    names, history, _ = _opened(window.series, tmp_path, "saved")
    assert GUI_IMPORTED in names[a] and SECOND in names[a]
    assert GUI_IMPORTED not in names[b] and SECOND not in names[b]
    assert GUI_BEGIN not in history
    for folder in folders:
        shutil.rmtree(folder)


@pytest.fixture(params=["store off", "store on"])
def store_setting(request, monkeypatch):
    """Each case under both store settings."""
    from PyReconstruct.modules.datatypes import store_open
    monkeypatch.setenv(store_open.ENV_SWITCH, "1" if request.param == "store on" else "0")


## a long error with no space to break it at: the copy's own error, which
## the window's summary leaves to the report
LONG_REASON = "No_space_left_on_the_shared_lab_volume_" * 60


def _long_folder(root, form):
    """A folder deep enough that its path passes 900 characters, as a series
    many folders down on a lab volume can be: folders named with spaces, or
    with none, which the window cannot break a line at."""
    folder = root
    while len(str(folder)) < 900:
        if form == "spaces":
            name = f"a folder {len(folder.parts):02d} on a shared lab volume"
        else:
            name = f"2026_12_21_SECTION_RECONSTRUCTION_SERIES_BATCH_{len(folder.parts):03d}"
        folder = folder / name
    folder.mkdir(parents=True)
    return folder


@pytest.mark.gui
@pytest.mark.parametrize("count, every, path, reason", [
    (2, 1, None, None),
    (600, 1, None, None),
    (150, 4, "spaces", None),
    (1, 1, "spaces", None),
    (150, 4, "unbroken", None),
    (1, 1, "unbroken", None),
    (2, 1, None, LONG_REASON),
], ids=[
    "two sections", "600 sections",
    "sparse sections, long path with spaces", "one section, long path with spaces",
    "sparse sections, long path without spaces", "one section, long path without spaces",
    "long unbroken error",
])
def test_the_window_shows_what_saving_may_keep_and_where_the_files_are_at_its_size(
        qapp, store_setting, made, tmp_path, monkeypatch, count, every, path, reason):
    """The other series has a trace on `count` sections, every `every`th,
    and the volume fills as the import copies the section after them, and
    stays full: none of those sections can go back. The error window opens
    at its starting size, 720 by 480, and shows its summary in a label with
    no scroll bar. That summary must show, at that size and on the screen,
    that saving may keep the import's changes, the name of the folder the
    files from before the import are in, and that the report gives the rest:
    the whole summary fits, and the window does not grow, however long the
    folder's path or the copy's own error. Neither is in the summary; the
    report below it has both, and lists every section. The folder holds each
    section's file from before the import, and a Save, once there is room,
    keeps the import's traces, as the window said it may."""
    import builtins

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QLabel, QPlainTextEdit

    from PyReconstruct.modules.backend.func import logging_setup
    from PyReconstruct.modules.backend.progress import NullProgressReporter
    from PyReconstruct.modules.datatypes import Series
    from PyReconstruct.modules.gui.utils import errors
    from tests.test_trace_import_rollback import _draw

    home = _long_folder(tmp_path / "volume", path) if path else tmp_path
    changed = [snum for snum in range(count * every) if snum % every == 0]
    last = count * every
    images = [str(tmp_path / f"{n}.png") for n in range(last + 1)]
    for name in ("here", "other"):
        series = Series.new(images, name, 1, 1)
        series.setProgressReporter(NullProgressReporter)
        if name == "other":
            for snum in changed:
                _draw(series, snum, IMPORTED)
        series.saveJser(str(home / f"{name}.jser"), close=True)
    jser = str(home / "here.jser")
    here = Series.openJser(jser, progress=NullProgressReporter)
    other = Series.openJser(str(home / "other.jser"), progress=NullProgressReporter)
    here.setProgressReporter(NullProgressReporter)
    originals = {}
    for snum in changed:
        with open(here.presentSection(snum), "rb") as f:
            originals[snum] = f.read()

    real_open = builtins.open
    full = []
    why = reason or os.strerror(errno.ENOSPC)

    def no_room(file, mode="r", *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and any(c in mode for c in "wxa+"):
            where = os.path.abspath(file)
            copies = os.path.basename(os.path.dirname(where))
            last_copy = copies.startswith(trace_import_rollback.COPIES_PREFIX) and (
                os.path.basename(where) == str(last))
            if last_copy or (full and os.path.commonpath([where, str(tmp_path)]) == str(tmp_path)):
                full.append(where)
                raise OSError(errno.ENOSPC, why if last_copy else os.strerror(errno.ENOSPC), file)
        return real_open(file, mode, *args, **kwargs)

    try:
        with monkeypatch.context() as m, pytest.raises(OSError) as raised:
            m.setattr(builtins, "open", no_room)
            here.importTraces(other, check_history=False)
    finally:
        other.close()
    error = raised.value
    folder = _copies(made)[-1]
    name = os.path.basename(folder)
    stopped = _stopped_at(last, folder, why)
    if path:
        assert len(folder) > 900
    if count == 1:
        _assert_unconfirmed(error, _unconfirmed(changed[0], folder), stopped)
    elif count == 2:
        _assert_unconfirmed(error, _unconfirmed("0 and 1", folder), stopped)
    else:
        _assert_unconfirmed(error, _unconfirmed_of_many(changed, folder), stopped)
    # beside the series file, as the error says, with either store setting
    assert os.path.samefile(os.path.dirname(folder), os.path.dirname(jser))
    assert sorted(int(name) for name in os.listdir(folder)) == changed
    for snum in changed:
        with open(os.path.join(folder, str(snum)), "rb") as f:
            assert f.read() == originals[snum]

    seen = {}
    execute = errors.ErrorReportDialog.exec

    def look_at_its_size(dialog):
        def look():
            try:
                label = dialog.findChild(QLabel)
                text = label.text()
                base = label.grab().toImage()

                def painted(part):
                    """Whether any of `part` is drawn: recolor it alone and
                    compare what the label draws."""
                    if part not in text:
                        return None
                    label.setText(text.replace(part, f'<span style="color:#ff00ff">{part}</span>'))
                    try:
                        return label.grab().toImage() != base
                    finally:
                        label.setText(text)

                seen.update(
                    size=(dialog.width(), dialog.height()),
                    screen=dialog.screen().availableGeometry().width(),
                    summary=text,
                    report=dialog.findChild(QPlainTextEdit).toPlainText(),
                    fits=label.heightForWidth(label.width()) <= label.height(),
                    save=painted("saving now may keep them"),
                    files=painted("from before the import"),
                    folder=painted(html.escape(name) + ", beside the series file"),
                    report_named=painted("The report below gives"),
                )
            finally:
                dialog.accept()

        QTimer.singleShot(0, look)
        return execute(dialog)

    monkeypatch.delenv("PYRECON_UNATTENDED", raising=False)
    monkeypatch.setattr(errors, "_reported_signatures", set())
    monkeypatch.setattr(errors.ErrorReportDialog, "exec", look_at_its_size)
    monkeypatch.setattr(logging_setup, "log_file_path", lambda: tmp_path / "error.log")
    monkeypatch.setattr(sys, "__excepthook__", lambda *exc: None)
    errors.customExcepthook(type(error), error, error.__traceback__)

    assert seen["size"] == (720, 480), "the window keeps its starting size"
    assert seen["size"][0] <= seen["screen"], "the window fits on the screen"
    assert seen["save"] and seen["files"] and seen["folder"] and seen["report_named"], (
        "what saving may keep, which files, the folder's name and where the rest is "
        "are drawn at 720 by 480")
    assert seen["fits"], "the whole summary is drawn at 720 by 480"
    summary = seen["summary"]
    assert summary.index("saving now may keep them") < summary.index(html.escape(name))
    assert html.escape(name) in summary.split("The report below")[0]
    assert os.path.dirname(folder) not in html.unescape(summary), "no path in the summary"
    assert why not in html.unescape(summary), "the copy's own error is in the report"
    assert "The import stopped" not in summary
    report = seen["report"]
    assert stopped in report
    assert (
        "The import could not put back these sections; their files from before "
        f"the import are in {folder}: " + ", ".join(str(snum) for snum in changed)
    ) in report
    assert report.index("PyReconstruct could not confirm") < report.index(stopped)

    # room again: a Save keeps what the window said it may
    here.saveJser(jser, close=True)
    found, logged = _reopened(jser)
    assert found == {snum: {IMPORTED: 1} if snum in changed else {} for snum in range(last + 1)}
    assert not logged
    shutil.rmtree(folder)


def _link(link, target):
    """Make link a folder link to target, or skip where that is not allowed."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"cannot make a folder link here: {error}")


def test_a_path_through_a_link_and_up_puts_the_copies_beside_the_working_folder(
        pair, made, tmp_path):
    """A section file reached as shortcut/images/../<working folder's
    name>/<file>, where shortcut/images links to images, beside the working
    folder. Up from the link is the folder that holds the working folder; up
    from the path as written is shortcut, which here cannot be written. The
    copies go beside the working folder.

    The section is given to the rollback directly: from Python 3.12 an open
    by such a path names its own temporary folder by the shortened path."""
    from types import SimpleNamespace

    from PyReconstruct.modules.datatypes.trace_import_rollback import TraceImportRollback

    here, _, _ = pair
    wdir = os.path.realpath(here.getwdir())
    parent = os.path.dirname(wdir)
    os.mkdir(os.path.join(parent, "images"))
    shortcut = os.path.join(parent, "shortcut")
    os.mkdir(shortcut)
    _link(os.path.join(shortcut, "images"), os.path.join(parent, "images"))
    filename = os.path.basename(here.presentSection(0))
    aliased = os.path.join(shortcut, "images", "..", os.path.basename(wdir), filename)
    assert os.path.samefile(aliased, here.presentSection(0))

    if CAN_LOCK_FOLDERS:
        os.chmod(shortcut, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with TraceImportRollback(here) as undo:
            undo.keep(SimpleNamespace(n=0, filepath=aliased, contours={}))
            assert os.path.samefile(os.path.dirname(undo.folder), parent)
            with open(os.path.join(undo.folder, "0"), "rb") as kept, \
                    open(here.presentSection(0), "rb") as section:
                assert kept.read() == section.read()
    finally:
        os.chmod(shortcut, stat.S_IRWXU)
    assert sorted(os.listdir(shortcut)) == ["images"]
    assert len(made) == 1 and not os.path.exists(made[0])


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
