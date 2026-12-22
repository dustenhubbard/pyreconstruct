"""A trace import whose own write fails says what saving may keep.

A trace import writes each section of the series as it goes, then the series
file. When one of those writes fails (a full disk), the import stops with that
write's error and puts back the sections it changed. Putting a section back
writes a new file beside it, which can fail on the same full disk. The error
window then has to say, before the user can Save, which sections may still
hold the import and where their files from before it are: that is the only
warning a Save would keep the import with no entry in the history. Its own
text said only the write's error, and the sections were in the report.

Each case runs under both store settings, and ends with a Save and the .jser
opened again.
"""
import errno
import html
import os
import shutil
import sys
from unittest.mock import patch

import pytest

import PyReconstruct.modules.datatypes.series as series_module
from PyReconstruct.modules.datatypes.section import Section
from tests import test_trace_import_copies as copies
from tests import test_trace_import_rollback as rollback
from tests.test_trace_import_rollback import (
    BEFORE,
    IMPORTED,
    _assert_as_before,
    _content,
    _files,
    _reopened,
    _saved,
    _state,
)

# here and the other series, under both store settings; each folder the
# import makes for its copies
pair = rollback.pair
made = copies.made

# where the import's own write fails, and the sections whose put-back then
# fails too: every section the import changed before it stopped
WHERE = {
    "section 1": [0],
    "series file": [0, 1, 2],
}

# what the failed write raises: a full disk, whose error names the file it
# could not write, or an error that is not an OSError
FAULTS = {
    "full disk": lambda path: OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path),
    "not an OSError": lambda path: ValueError(f"injected: could not write {path}"),
}


def _as_raised(error):
    """What the report must keep of an error: its type, arguments, OS error
    number, reason and file, and its text."""
    return (
        type(error),
        error.args,
        getattr(error, "errno", None),
        getattr(error, "strerror", None),
        getattr(error, "filename", None),
        str(error),
    )


def _import_failing(here, other, where, fault, putting_back_fails):
    """Import from other, with the write at `where` failing with `fault`,
    and with each write putting a section back failing on a full disk if
    `putting_back_fails`. Returns the import's error and what it was when
    the write raised it, before putting the sections back could touch it."""
    write_section, write = Section._writeFile, series_module._atomicWrite
    failed = []

    def failing(path):
        error = fault(path)
        failed.append((error, _as_raised(error)))
        return error

    def section_write(section, data):
        if where == "section 1" and section.series is here and section.n == 1:
            raise failing(section.filepath + ".tmp")
        return write_section(section, data)

    def atomic_write(fp, data):
        if where == "series file" and fp == here.filepath:
            raise failing(fp)
        # restore() writes each section back from its copy with a callable
        if putting_back_fails and failed and callable(data):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), fp)
        return write(fp, data)

    with (
        patch.object(Section, "_writeFile", section_write),
        patch.object(series_module, "_atomicWrite", atomic_write),
        pytest.raises((OSError, ValueError)) as raised,
    ):
        here.importTraces(other, check_history=False)
    (injected, as_raised), = failed
    assert raised.value is injected, "the import raises the write's own error"
    return raised.value, as_raised


def _window(error, monkeypatch, tmp_path):
    """What the error window shows for the error, opened by the real error
    hook with only its modal loop skipped: (summary, report)."""
    from PySide6.QtWidgets import QLabel, QPlainTextEdit

    from PyReconstruct.modules.backend.func import logging_setup
    from PyReconstruct.modules.gui.utils import errors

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
        errors.customExcepthook(type(error), error, error.__traceback__)
    (summary, report), = shown
    return summary, report


@pytest.mark.gui
@pytest.mark.parametrize("fault", list(FAULTS))
@pytest.mark.parametrize("where", list(WHERE))
def test_a_failed_write_says_which_sections_may_still_hold_the_import(
        qapp, pair, made, monkeypatch, tmp_path, where, fault):
    """The import's own write fails after it changed a section, and putting
    that section back fails too. The window says, before any Save, that
    PyReconstruct could not confirm the section is back, that saving may
    keep the import's changes, and the folder its file from before the
    import is in, in the words of a copy that could not be made
    (test_trace_import_copies). The report keeps the write's own error and
    every section. Then a Save keeps what the window said it may, and the
    folder holds each section's file from before the import."""
    here, other, path = pair
    files = _files(here)
    error, as_raised = _import_failing(
        here, other, where, FAULTS[fault], putting_back_fails=True)
    own = as_raised[-1]
    left = WHERE[where]
    folder, = copies._copies(made)

    summary, report = _window(error, monkeypatch, tmp_path)
    if len(left) == 1:
        said = copies._unconfirmed(left[0], folder)
    else:
        said = copies._unconfirmed(
            ", ".join(str(snum) for snum in left[:-1]) + f" and {left[-1]}", folder,
        )
    assert html.escape(said) in summary
    assert os.path.dirname(folder) not in html.unescape(summary), "no path in the summary"
    assert own not in html.unescape(summary), "the write's own error is in the report"
    assert "If this error happens again" not in summary
    # the error is the write's own, as it was raised: its type, OS error
    # number, reason and file, and the report keeps its text
    assert _as_raised(error) == as_raised
    assert own in report
    assert (
        "The import could not put back these sections; their files from "
        f"before the import are in {folder}: " + ", ".join(str(snum) for snum in left)
    ) in report

    assert sorted(os.listdir(folder)) == [str(snum) for snum in left]
    for snum in left:
        with open(os.path.join(folder, str(snum)), "rb") as f:
            assert copies._digest(f.read()) == files[here.sections[snum]]

    # room again: a Save keeps what the window said it may
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert not logged
    assert found[0][IMPORTED] == 2, "section 0 holds the import"
    for snum in set(BEFORE) - set(left):
        assert found[snum] == BEFORE[snum]
    shutil.rmtree(folder)


@pytest.mark.gui
@pytest.mark.parametrize("fault", list(FAULTS))
@pytest.mark.parametrize("where", list(WHERE))
def test_a_failed_write_whose_sections_go_back_keeps_its_message(
        qapp, pair, made, monkeypatch, tmp_path, where, fault):
    """The same failed write, with room to put the sections back: every
    section goes back, and the window shows the write's own error as it
    did, with no word of what saving may keep. A Save keeps none of the
    import."""
    here, other, path = pair
    before, files, content = _state(here), _files(here), _content(here)
    error, as_raised = _import_failing(
        here, other, where, FAULTS[fault], putting_back_fails=False)
    assert _as_raised(error) == as_raised

    summary, report = _window(error, monkeypatch, tmp_path)
    assert as_raised[-1] in report
    assert f"<b>An error occurred:</b><br><br>{html.escape(str(error))}" in summary
    assert "If this error happens again" in summary
    assert "could not confirm" not in summary
    assert "could not put back" not in report
    assert not copies._copies(made) or not os.path.exists(made[-1])

    _assert_as_before(here, before, files)
    here.saveJser(path, close=True)
    assert _reopened(path) == (BEFORE, False)
    assert _saved(path) == content


def test_an_import_that_works_is_unchanged(pair, made):
    """An import with no failure imports, logs, and leaves no copies."""
    here, other, path = pair
    here.importTraces(other, check_history=False)
    assert all(not os.path.exists(folder) for folder in made)
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert logged
    assert found[0][IMPORTED] == 2
    assert all(found[snum][IMPORTED] == 1 for snum in (1, 2))
