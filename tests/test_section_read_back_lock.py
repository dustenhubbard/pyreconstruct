"""A replaced section file whose read-back is refused by a lock that clears.

A section write can raise after its file was replaced, and Section.save reads
the file back to find out. A read refused by a transient lock (antivirus, a
sync client, a network share) counted as "not replaced": the series data kept
the old profiles, the profile dialog left the section out of its Undo step,
and Undo left the new profile on that file alone. Paging there then raised
KeyError and a retry was refused, because the file already had the name.

The read-back now retries the locks the replace itself retries, with the same
backoff. A file it can read is checked; one that stays locked, holds other
bytes or fails to read for another reason still counts as not replaced, and
the write's own error is raised in every case.

The field reads the sections it holds again as the pass writes them. If that
read is refused, the held copy is the pass's own, which has what the file
has, so Save or a section change afterwards writes the change again instead of
the copy from before it.

The faults are made in-process: the real replace runs and then an error is
raised, and opening the section file through the section module is refused
a given number of times. No network volume is used.
"""
import errno
import json
import os
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.datatypes import section as section_module
from PyReconstruct.modules.datatypes.section import Section
from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

PROFILES = "brightness_contrast_profiles"
NAME = "original (backup)"
ORIGINAL = "default"
TONE = "tone"
# the section the main_window fixture displays, and one it does not hold
SHOWN = 52
FAR = 100
# the backoff atomic_io.replace_with_retry waits between its five attempts
BACKOFF = [0.1, 0.2, 0.4, 0.8]


def _ambiguous():
    return OSError(errno.EIO, "Input/output error")


@contextmanager
def _fault(monkeypatch, path, when="after", refusals=0, read_error=None, other=None):
    """Raise at the first replace of the file at path.

    when: "after" runs the real replace first, "before" leaves the file alone.
    refusals: how many opens of the file through the section module are then
    refused (PermissionError, a lock); read_error raises that in their place.
    other: bytes another writer puts in the file after the replace.
    """
    real = atomic_io.replace_with_retry
    target = str(Path(path).resolve())
    state = SimpleNamespace(error=_ambiguous(), hits=0, refused=0, armed=False, slept=[])

    def refusing_open(file, *args, **kwargs):
        if (
            state.armed and isinstance(file, (str, os.PathLike))
            and str(Path(file).resolve()) == target and state.refused < refusals
        ):
            state.refused += 1
            raise read_error or PermissionError(errno.EACCES, "Permission denied", str(file))
        return open(file, *args, **kwargs)

    def replace(src, dst, *args, **kwargs):
        if not state.hits and str(Path(dst).resolve()) == target:
            state.hits += 1
            if when == "after":
                real(src, dst, *args, **kwargs)
            if other is not None:
                Path(dst).write_bytes(other)
            state.armed = True
            raise state.error
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(atomic_io, "replace_with_retry", replace)
    monkeypatch.setattr(section_module, "open", refusing_open, raising=False)
    # the backoff is recorded, not waited out
    monkeypatch.setattr(atomic_io, "time", SimpleNamespace(sleep=state.slept.append))
    yield state


# ---------------------------------------------------------------------------
# Section.save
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


def _finished(monkeypatch):
    calls = []
    real = Section._recordSavedTraceIDs

    def counted(self, *args, **kwargs):
        calls.append(args)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Section, "_recordSavedTraceIDs", counted)
    return calls


@pytest.mark.parametrize("refusals", [1, 2, 5])
def test_a_replaced_file_read_once_the_lock_clears_finishes_the_save(edited, monkeypatch, refusals):
    series, section, before, cached = edited
    finished = _finished(monkeypatch)
    with _fault(monkeypatch, section.filepath, refusals=refusals) as fault:
        with pytest.raises(OSError) as raised:
            section.save()

    assert raised.value is fault.error
    assert fault.refused == refusals
    # the check, then the retried read: it waits only after a refusal of its own
    assert fault.slept == BACKOFF[:refusals - 1]
    written = Path(section.filepath).read_bytes()
    assert NAME in json.loads(written)[PROFILES]
    assert finished == [(written,)]
    assert NAME in series.data["sections"][section.n]["bc_profiles"]


@pytest.mark.parametrize("fault_kind", ["stays locked", "read error", "other bytes", "before the replace"])
def test_a_file_that_cannot_be_checked_still_puts_the_profiles_back(edited, monkeypatch, fault_kind):
    """No proof the file has the new bytes: the series data goes back, and
    the write's own error is raised."""
    series, section, before, cached = edited
    finished = _finished(monkeypatch)
    other = before + b" "
    kwargs = {
        # the check and all five attempts refused
        "stays locked": dict(refusals=6),
        # an error that is not a lock, on every read
        "read error": dict(refusals=6, read_error=OSError(errno.EIO, "read failed")),
        "other bytes": dict(refusals=1, other=other),
        "before the replace": dict(when="before", refusals=1),
    }[fault_kind]
    with _fault(monkeypatch, section.filepath, **kwargs) as fault:
        with pytest.raises(OSError) as raised:
            section.save()

    assert raised.value is fault.error
    assert finished == []
    assert series.data["sections"][section.n]["bc_profiles"] is cached
    on_file = Path(section.filepath).read_bytes()
    if fault_kind == "stays locked":
        assert fault.refused == 6 and fault.slept == BACKOFF
        assert NAME in json.loads(on_file)[PROFILES]
    elif fault_kind == "read error":
        # the check and one read: an error that is not a lock is not retried
        assert fault.refused == 2 and fault.slept == []
        assert NAME in json.loads(on_file)[PROFILES]
    else:
        # the check finds another size without opening the file; the read
        # after it is refused once, waits once and then finds other bytes
        assert fault.refused == 1 and fault.slept == BACKOFF[:1]
        assert on_file == (other if fault_kind == "other bytes" else before)


def test_call_with_retry_retries_only_locks():
    slept = []
    calls = []

    def flaky(errors):
        def call():
            calls.append(1)
            if errors:
                raise errors.pop(0)
            return "done"
        return call

    locked = PermissionError(errno.EACCES, "locked")
    assert atomic_io.call_with_retry(flaky([locked, locked]), _sleep=slept.append) == "done"
    assert slept == BACKOFF[:2] and len(calls) == 3

    slept.clear()
    calls.clear()
    other = OSError(errno.EIO, "io")
    with pytest.raises(OSError) as raised:
        atomic_io.call_with_retry(flaky([other]), _sleep=slept.append)
    assert raised.value is other and slept == [] and len(calls) == 1

    slept.clear()
    calls.clear()
    errors = [PermissionError(errno.EACCES, str(n)) for n in range(5)]
    last = errors[-1]
    with pytest.raises(PermissionError) as raised:
        atomic_io.call_with_retry(flaky(errors), _sleep=slept.append)
    assert raised.value is last and slept == BACKOFF and len(calls) == 5


# ---------------------------------------------------------------------------
# Brightness/Contrast Profiles: Undo, Redo, paging, retry, reopen
# ---------------------------------------------------------------------------

@pytest.fixture
def profiles(series_jser):
    """Every section has default and tone."""
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            assert row["current_section"] == SHOWN
            continue
        snum = int(key.rsplit(".", 1)[1])
        row.pop("brightness", None)
        row.pop("contrast", None)
        row[PROFILES] = {ORIGINAL: [0, 0], TONE: [snum % 25, -12]}
    series_jser.write_text(json.dumps(data))


def _pairs(profiles):
    return [(k, tuple(v)) for k, v in profiles.items()]


def _files(series):
    folder = Path(series.getwdir())
    return {
        n: _pairs(json.loads((folder / f).read_bytes())[PROFILES])
        for n, f in series.sections.items()
    }


def _cache(series):
    return {n: _pairs(d["bc_profiles"]) for n, d in series.data["sections"].items()}


def _saved(series):
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {s: _pairs(row[PROFILES]) for s, row in enumerate(rows)}


def _dialog(monkeypatch, button, typed=()):
    """Run Brightness/Contrast Profiles: select tone, press button, OK."""
    answers = list(typed)

    def run(dialog):
        with monkeypatch.context() as patch:
            patch.setattr(QInputDialog, "getText", lambda *a, **k: (answers.pop(0), True))
            dialog.table.clearSelection()
            row = next(
                r for r in range(dialog.table.rowCount())
                if dialog.table.item(r, 0).data(Qt.UserRole) == TONE
            )
            dialog.table.selectRow(row)
            getattr(dialog, button)()
        dialog.table.clearSelection()
        assert not answers
        return (None, dialog.table.pdict), True

    monkeypatch.setattr(BCProfilesDialog, "exec", run)


def _displays(main_window, profile):
    """The series displays profile, each held section has it with its file's
    values, and the palette shows the displayed section's."""
    series, field = main_window.series, main_window.field
    assert series.bc_profile == profile
    files = _files(series)
    for section in (field.section, field.b_section):
        if section is None:
            continue
        assert _pairs(section.bc_profiles) == files[section.n]
        assert (section.brightness, section.contrast) == dict(files[section.n])[profile]
    palette = [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]
    assert palette == [str(v) for v in dict(files[field.section.n])[profile]]


EDITS = {
    "rename": ("renameProfile", ["bright"], lambda p: [("bright" if k == TONE else k, v) for k, v in p]),
    "delete": ("removeProfiles", [], lambda p: [(k, v) for k, v in p if k != TONE]),
}


@pytest.mark.parametrize("edit, hit, active", [
    ("rename", FAR, True),
    ("rename", FAR, False),
    ("rename", SHOWN, True),
    ("rename", 0, True),
    ("rename", 0, False),
    ("delete", FAR, True),
    ("delete", SHOWN, False),
])
def test_the_profile_dialog_steps_a_section_read_once_the_lock_clears(
    profiles, main_window, main_window_dialogs, monkeypatch, edit, hit, active,
):
    series, field = main_window.series, main_window.field
    if active:
        field.changeBCProfile(TONE)
    shown = series.bc_profile
    states = field.series_states
    files = _files(series)
    main_window.seriesModified(False)
    button, typed, edited = EDITS[edit]
    _dialog(monkeypatch, button, typed)

    with _fault(monkeypatch, series.loadSection(hit).filepath, refusals=1) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error and fault.refused == 1

    # the section at the fault is written, in the series data and in the step
    written = {n for n in series.sections if n <= hit}
    partial = {n: edited(p) if n in written else p for n, p in files.items()}
    assert _files(series) == partial
    assert _cache(series) == partial
    assert len(states.undos) == 1
    assert set(states.undos[-1].bc_profiles) == written
    # a rename or deletion of the displayed profile took it from the written
    # sections: the default is displayed
    _displays(main_window, ORIGINAL)
    assert main_window.undo_act.isEnabled()
    assert series.modified and main_window.windowTitle().endswith("*")

    main_window.undo_act.trigger()
    assert _files(series) == files
    _displays(main_window, shown)
    main_window.redo_act.trigger()
    assert _files(series) == partial
    _displays(main_window, ORIGINAL)
    main_window.undo_act.trigger()
    assert _files(series) == files
    for snum in (SHOWN + 1, FAR, 0, SHOWN):
        main_window.changeSection(snum)
        _displays(main_window, shown)

    # the retry is not refused and changes every section
    _dialog(monkeypatch, button, typed)
    main_window.changeBCProfiles()
    assert _files(series) == {n: edited(p) for n, p in files.items()}
    main_window.undo_act.trigger()
    assert _files(series) == files

    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    series = main_window.series
    assert _saved(series) == files
    assert _files(series) == files
    _displays(main_window, shown)


def test_the_profile_dialog_assumes_nothing_of_a_file_that_stays_locked(
    profiles, main_window, main_window_dialogs, monkeypatch,
):
    """The control: no proof, so the section stays out of the series data
    and the step, and the write's own error is raised."""
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    states = field.series_states
    files = _files(series)
    button, typed, edited = EDITS["rename"]
    _dialog(monkeypatch, button, typed)

    with _fault(monkeypatch, series.loadSection(FAR).filepath, refusals=6) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error and fault.slept == BACKOFF

    assert _cache(series)[FAR] == files[FAR]
    assert set(states.undos[-1].bc_profiles) == {n for n in series.sections if n < FAR}


# ---------------------------------------------------------------------------
# Preserve Profile: the held section's backup and its Redo
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("hit", [0, SHOWN, FAR])
def test_preserve_profile_steps_a_section_read_once_the_lock_clears(
    main_window, main_window_dialogs, monkeypatch, hit,
):
    field, series = main_window.field, main_window.series
    numbers = sorted(series.sections)
    assert field.section.n == SHOWN
    profile = series.bc_profile
    start = _files(series)
    main_window_dialogs.message_box_response = QMessageBox.No

    with _fault(monkeypatch, series.loadSection(hit).filepath, refusals=1) as fault:
        with pytest.raises(OSError) as raised:
            field.setBrightness(25)
    assert raised.value is fault.error and fault.refused == 1

    written = [n for n in numbers if n <= hit]
    partial = _files(series)
    assert [n for n in numbers if NAME in dict(partial[n])] == written
    assert _cache(series) == partial
    assert sorted(field.series_states.undos[-1].bc_profiles) == written
    # the held section carries what its file has, so its next save keeps it
    assert _pairs(field.section.bc_profiles) == partial[SHOWN]

    main_window.saveAllData()
    assert _files(series) == partial
    main_window.undo()
    assert _files(series) == start
    main_window.undo(redo=True)
    assert _files(series) == partial
    assert _pairs(field.section.bc_profiles) == partial[SHOWN]

    # Save and a fresh open directly after Redo
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    series = main_window.series
    assert _saved(series) == partial
    assert _files(series) == partial
    assert series.bc_profile == profile


# ---------------------------------------------------------------------------
# A held section whose file cannot be read again after the pass writes it
# ---------------------------------------------------------------------------

@contextmanager
def _refused_reload(monkeypatch, path):
    """Refuse the first read of the section file at path once its bytes change.

    The pass writes the file, and the field's read of it right after is
    refused (a lock), so the held copy cannot be read again.
    """
    from PyReconstruct.modules.datatypes import section_read_ahead as reader

    target = str(Path(path).resolve())
    before = Path(path).read_bytes()
    state = SimpleNamespace(
        error=PermissionError(errno.EACCES, "Permission denied", str(path)), refused=0,
    )

    def refusing_open(file, *args, **kwargs):
        if (
            not state.refused and isinstance(file, (str, os.PathLike))
            and str(Path(file).resolve()) == target
            and Path(file).read_bytes() != before
        ):
            state.refused += 1
            raise state.error
        return open(file, *args, **kwargs)

    monkeypatch.setattr(reader, "open", refusing_open, raising=False)
    yield state


def _hold(main_window, held):
    """Display SHOWN, holding SHOWN + 1 as the flickered-away section; give
    the held section the fault, and mark the series clean."""
    main_window.changeSection(SHOWN + 1)
    main_window.changeSection(SHOWN)
    field = main_window.field
    assert (field.section.n, field.b_section.n) == (SHOWN, SHOWN + 1)
    main_window.seriesModified(False)
    copy = field.section if held == "shown" else field.b_section
    return copy.n


def _held_copy(main_window, snum):
    field = main_window.field
    return field.section if field.section.n == snum else field.b_section


@pytest.mark.parametrize("then", ["save", "page"])
@pytest.mark.parametrize("held", ["shown", "flickered"])
@pytest.mark.parametrize("edit, active", [("rename", True), ("delete", False)])
def test_the_profile_dialog_keeps_a_written_section_whose_reload_is_refused(
    profiles, main_window, main_window_dialogs, monkeypatch, edit, active, held, then,
):
    """The file has the new profiles, but the held copy could not be read
    again: Save and a section change write the new profiles, not the copy
    from before the edit."""
    series, field = main_window.series, main_window.field
    if active:
        field.changeBCProfile(TONE)
    hit = _hold(main_window, held)
    files = _files(series)
    button, typed, edited = EDITS[edit]
    _dialog(monkeypatch, button, typed)
    path = Path(series.getwdir()) / series.sections[hit]

    with monkeypatch.context() as patch, _refused_reload(patch, path) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error and fault.refused == 1

    written = {n for n in series.sections if n <= hit}
    partial = {n: edited(p) if n in written else p for n, p in files.items()}
    assert _files(series) == partial
    assert _cache(series) == partial
    assert set(field.series_states.undos[-1].bc_profiles) == written
    # the held copy has what its file has
    assert _pairs(_held_copy(main_window, hit).bc_profiles) == partial[hit]
    assert series.modified and main_window.undo_act.isEnabled()

    if then == "save":
        main_window.saveToJser(notify=False)
        assert _saved(series) == partial
        main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
        series = main_window.series
        assert _files(series) == partial
        assert _pairs(main_window.field.section.bc_profiles) == partial[SHOWN]
    else:
        # paging away saves both held copies first
        main_window.changeSection(FAR)
        assert _files(series) == partial
        assert _cache(series) == partial
        main_window.changeSection(hit)
        assert _pairs(main_window.field.section.bc_profiles) == partial[hit]
        main_window.undo_act.trigger()
        assert _files(series) == files


@pytest.mark.parametrize("then", ["save", "page"])
@pytest.mark.parametrize("held", ["shown", "flickered"])
def test_preserve_profile_keeps_a_written_section_whose_reload_is_refused(
    main_window, main_window_dialogs, monkeypatch, held, then,
):
    series, field = main_window.series, main_window.field
    hit = _hold(main_window, held)
    start = _files(series)
    main_window_dialogs.message_box_response = QMessageBox.No
    path = Path(series.getwdir()) / series.sections[hit]

    with monkeypatch.context() as patch, _refused_reload(patch, path) as fault:
        with pytest.raises(OSError) as raised:
            field.setBrightness(25)
    assert raised.value is fault.error and fault.refused == 1

    numbers = sorted(series.sections)
    written = [n for n in numbers if n <= hit]
    partial = _files(series)
    assert [n for n in numbers if NAME in dict(partial[n])] == written
    assert _cache(series) == partial
    assert _pairs(_held_copy(main_window, hit).bc_profiles) == partial[hit]

    if then == "save":
        main_window.saveToJser(notify=False)
        assert _saved(series) == partial
        main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
        assert _files(main_window.series) == partial
    else:
        main_window.changeSection(FAR)
        assert _files(series) == partial
        assert _cache(series) == partial
        main_window.undo()
        assert _files(series) == start
