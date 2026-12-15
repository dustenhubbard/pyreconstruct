"""A section write that raises after the file was replaced.

A network share can report an error for a rename it carried out, and Ctrl+C
can land just as the rename returns. Section.save put back the series data's
brightness/contrast profiles on any error, so the series data and Preserve
Profile's undo step left out a profile the file had: Undo left it on disk, and
a held section's next save took it off without a word. Now the file is read
back after a write that raised. If it has the new bytes, the save is finished
as after any write and the error is raised after it.

The faults are made in-process: the real replace runs and then an error is
raised ("after"), or the error is raised in place of the replace ("before"),
which is the control. No network volume is used.
"""
import errno
import json
import os
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.datatypes import section as section_module
from PyReconstruct.modules.datatypes.section import Section

PROFILES = "brightness_contrast_profiles"
NAME = "original (backup)"


def _ambiguous():
    return OSError(errno.EIO, "Input/output error")


@contextmanager
def _failing_replace(path, when, error):
    """Raise error at the first replace of the file at path.

    when: "after" runs the real replace first, "before" leaves the file alone.
    """
    real = atomic_io.replace_with_retry
    hits = []

    def replace(src, dst, *args, **kwargs):
        if not hits and os.path.abspath(dst) == os.path.abspath(path):
            hits.append(dst)
            if when == "after":
                real(src, dst, *args, **kwargs)
            raise error
        return real(src, dst, *args, **kwargs)

    atomic_io.replace_with_retry = replace
    try:
        yield hits
    finally:
        atomic_io.replace_with_retry = real


def _has(series, name=NAME):
    """The sections whose file, and whose series data, list the profile."""
    on_file = [n for n in sorted(series.sections) if name in series.loadSection(n).bc_profiles]
    cached = [n for n in sorted(series.sections) if name in series.data["sections"][n]["bc_profiles"]]
    return on_file, cached


def _recorded(field):
    """The sections with a profile change in any series undo step."""
    return sorted({n for state in field.series_states.undos for n in state.bc_profiles})


def _saved(series, name=NAME):
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return [n for n, row in enumerate(rows) if name in (row[PROFILES] or {})]


# ---------------------------------------------------------------------------
# Preserve Profile, the route the user takes: a brightness change on a profile
# not yet preserved, answered "No" (a backup).
# ---------------------------------------------------------------------------

@pytest.mark.gui
@pytest.mark.parametrize("when", ["after", "before"])
@pytest.mark.parametrize("error", [_ambiguous, KeyboardInterrupt], ids=["oserror", "interrupt"])
@pytest.mark.parametrize("where", ["first", "later", "held"])
def test_preserve_profile_keeps_a_section_written_before_its_error(
    main_window, main_window_dialogs, where, error, when,
):
    field, series = main_window.field, main_window.series
    numbers = sorted(series.sections)
    held = field.section.n
    hit = {"first": numbers[0], "later": 60, "held": held}[where]
    assert hit != held or where == "held"

    # an earlier edit on the held section, with its own undo
    trace = field.section.tracesAsList()[0]
    traces = len(field.section.tracesAsList())
    field.section.selected_traces = [trace]
    field.deleteTraces()
    main_window.saveAllData()
    assert len(series.loadSection(held).tracesAsList()) == traces - 1

    main_window_dialogs.message_box_response = QMessageBox.No
    error = error()
    path = series.loadSection(hit).filepath
    with _failing_replace(path, when, error) as hits:
        with pytest.raises(type(error)) as raised:
            field.setBrightness(25)
    assert hits and raised.value is error

    written = [n for n in numbers if n < hit or (n == hit and when == "after")]
    assert _has(series) == (written, written)
    assert _recorded(field) == written
    assert (NAME in field.section.bc_profiles) == (held in written)

    # the held sections are saved as the field has them
    main_window.saveAllData()
    assert _has(series) == (written, written)

    if written:
        main_window.undo()
        assert _has(series) == ([], [])
        assert len(series.loadSection(held).tracesAsList()) == traces - 1
        main_window.undo(redo=True)
        assert _has(series) == (written, written)
        main_window.undo()
        assert _has(series) == ([], [])

        # the earlier edit's undo and redo (a section undo reaches the file
        # at the next save)
        main_window.undo()
        main_window.saveAllData()
        assert len(series.loadSection(held).tracesAsList()) == traces
        main_window.undo(redo=True)
        main_window.saveAllData()
        assert len(series.loadSection(held).tracesAsList()) == traces - 1

    # a retry gets the same name, on every section
    field.setBrightness(25)
    assert _has(series) == (numbers, numbers)
    assert field.section.brightness == 25

    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    field, series = main_window.field, main_window.series
    assert _saved(series) == numbers
    assert _has(series) == (numbers, numbers)
    assert field.section.brightness == 25
    assert len(series.loadSection(held).tracesAsList()) == traces - 1


# ---------------------------------------------------------------------------
# Section.save itself: which errors put the series data back.
# ---------------------------------------------------------------------------

@pytest.fixture
def edited(real_series):
    """A section with a new profile, not yet saved, and its file's bytes."""
    series = real_series
    section = series.loadSection(sorted(series.sections)[1])
    before = Path(section.filepath).read_bytes()
    cached = series.data["sections"][section.n]["bc_profiles"]
    section.bc_profiles = {**section.bc_profiles, NAME: [1, 2]}
    return series, section, before, cached


def _count(monkeypatch, name):
    """Record the calls to a Section method. Only methods the save had before
    this fix are counted, so the controls below also run against it."""
    calls = []
    real = getattr(Section, name)

    def counted(self, *args, **kwargs):
        calls.append(args)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Section, name, counted)
    return calls


def _put_back(series, section, before, cached):
    """The file is as it was, and the series data has the same map back."""
    assert Path(section.filepath).read_bytes() == before
    assert series.data["sections"][section.n]["bc_profiles"] is cached


def _kept(series, section):
    """The file has the new profile, and so does the series data."""
    assert NAME in json.loads(Path(section.filepath).read_bytes())[PROFILES]
    assert NAME in series.data["sections"][section.n]["bc_profiles"]


@pytest.mark.parametrize("stage", ["getDict", "serialize"])
def test_an_error_before_the_write_puts_the_profiles_back_without_reading_the_file(
    edited, monkeypatch, stage,
):
    series, section, before, cached = edited
    read = _count(monkeypatch, "_fileHolds")
    error = RuntimeError(stage)

    def fail(*args, **kwargs):
        raise error

    if stage == "getDict":
        monkeypatch.setattr(section, "getDict", fail)
    else:
        monkeypatch.setattr(section_module, "fast_dumps", fail)
    with pytest.raises(RuntimeError) as raised:
        section.save()

    assert raised.value is error
    assert read == []
    _put_back(series, section, before, cached)


@pytest.mark.parametrize("error", [_ambiguous, KeyboardInterrupt], ids=["oserror", "interrupt"])
def test_a_write_that_fails_before_the_replace_puts_the_profiles_back(edited, monkeypatch, error):
    series, section, before, cached = edited
    finished = _count(monkeypatch, "_recordSavedTraceIDs")
    error = error()
    with _failing_replace(section.filepath, "before", error):
        with pytest.raises(type(error)) as raised:
            section.save()

    assert raised.value is error
    assert finished == []
    _put_back(series, section, before, cached)


@pytest.mark.parametrize("error", [_ambiguous, KeyboardInterrupt], ids=["oserror", "interrupt"])
def test_a_write_that_raises_after_the_replace_finishes_the_save(edited, monkeypatch, error):
    series, section, before, cached = edited
    finished = _count(monkeypatch, "_recordSavedTraceIDs")
    error = error()
    with _failing_replace(section.filepath, "after", error):
        with pytest.raises(type(error)) as raised:
            section.save()

    assert raised.value is error
    assert finished == [(Path(section.filepath).read_bytes(),)]
    _kept(series, section)
    assert not Path(section.filepath + ".tmp").exists()

    # saved again, with nothing changed: no write
    writes = _count(monkeypatch, "_writeFile")
    section.save()
    assert writes == []
    _kept(series, section)


@pytest.mark.parametrize("file", ["unreadable", "other bytes", "read error"])
def test_a_file_that_cannot_be_checked_after_the_error_puts_the_profiles_back(
    edited, monkeypatch, file,
):
    """Without proof the file has the new bytes, the series data goes back as before."""
    series, section, before, cached = edited
    finished = _count(monkeypatch, "_recordSavedTraceIDs")
    error = _ambiguous()
    path = Path(section.filepath)
    real = atomic_io.replace_with_retry
    other = before + b" "

    def replace(src, dst, *args, **kwargs):
        real(src, dst, *args, **kwargs)
        if file == "unreadable":
            def refused(*args, **kwargs):
                raise PermissionError(errno.EACCES, "Permission denied")
            monkeypatch.setattr(section_module, "open", refused, raising=False)
        elif file == "other bytes":
            path.write_bytes(other)
        else:
            def broken(self, data):
                raise MemoryError("read back")
            monkeypatch.setattr(Section, "_fileHolds", broken)
        raise error

    monkeypatch.setattr(atomic_io, "replace_with_retry", replace)
    with pytest.raises(OSError) as raised:
        section.save()

    assert raised.value is error
    assert finished == []
    assert series.data["sections"][section.n]["bc_profiles"] is cached
    if file == "other bytes":
        assert path.read_bytes() == other


def test_a_pass_sees_a_section_written_before_its_error(real_series):
    """The pass counts the section as written, and its write hook is told."""
    series = real_series
    snum = sorted(series.sections)[1]
    told = []
    series.setPassWriteHook(
        lambda section: told.append((section.n, series._running_passes[-1].written))
    )
    error = _ambiguous()
    with _failing_replace(series.loadSection(snum).filepath, "after", error):
        with pytest.raises(OSError) as raised:
            for n, section in series.enumerateSections(show_progress=False, section_numbers=[snum]):
                section.bc_profiles = {**section.bc_profiles, NAME: [1, 2]}
                section.save()

    assert raised.value is error
    assert told == [(snum, True)]
    assert NAME in series.data["sections"][snum]["bc_profiles"]


def test_the_write_error_is_raised_when_the_hook_after_it_raises(edited, monkeypatch):
    series, section, before, cached = edited
    error = _ambiguous()
    late = RuntimeError("hook")

    def hook(section):
        raise late

    monkeypatch.setattr(series, "passWroteSection", hook)
    with _failing_replace(section.filepath, "after", error):
        with pytest.raises(OSError) as raised:
            section.save()

    assert raised.value is error
    assert raised.value.__context__ is late
    _kept(series, section)


def test_a_hook_error_after_an_ordinary_write_is_raised_as_before(edited, monkeypatch):
    series, section, before, cached = edited
    late = RuntimeError("hook")

    def hook(section):
        raise late

    monkeypatch.setattr(series, "passWroteSection", hook)
    with pytest.raises(RuntimeError) as raised:
        section.save()

    assert raised.value is late
    _kept(series, section)


def test_an_ordinary_save_finishes_once(edited, monkeypatch):
    series, section, before, cached = edited
    finished = _count(monkeypatch, "_recordSavedTraceIDs")
    read = _count(monkeypatch, "_fileHolds")
    section.save()

    assert finished == [(Path(section.filepath).read_bytes(),)]
    # the check before the write, and no read back
    assert len(read) == 1
    _kept(series, section)
