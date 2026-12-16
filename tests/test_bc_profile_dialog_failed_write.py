"""Brightness/Contrast Profiles records Undo only for the sections it wrote.

The dialog's edit rewrites the profiles of every section it changes. It put
each section in the Undo step before writing the section's file, so a write
that failed left a step for a change the file never got, and the step it
began with cleared Redo even when no section was written. A section now goes
in the step once its file has the new profiles, and an edit that stops before
writing any section leaves Undo and Redo as they were.

A failure after the first write that renames or deletes the displayed
profile takes it from the sections written. The series then displays a
profile every section has, and Undo and Redo switch back and forth.

A directory in place of a section's temporary file makes its write fail before
the file is replaced; a pass hook that raises fails after it is replaced.
"""
import contextlib
import json
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog

from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

pytestmark = pytest.mark.gui

PROFILES = "brightness_contrast_profiles"
ORIGINAL = "default"
TONE = "tone"
# the section the fixture displays
SHOWN = 52
# a profile only the sections from LATE_FROM on have, so deleting it leaves
# every earlier section unchanged; LATER displays one of them
LATE = "late"
LATE_FROM, LATER = 60, 70
# a section well after the displayed one; the field does not hold it, so
# only the dialog's edit writes it
FAR = 100
# a section after FAR, which a pass that stops at FAR does not reach
BEYOND = 150


@pytest.fixture
def profiles(series_jser):
    """Every section has original and tone; those from LATE_FROM on have late."""
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            assert row["current_section"] == SHOWN
            continue
        snum = int(key.rsplit(".", 1)[1])
        row.pop("brightness", None)
        row.pop("contrast", None)
        row[PROFILES] = {ORIGINAL: [0, 0], TONE: [snum % 25, -12]}
        if snum >= LATE_FROM:
            row[PROFILES][LATE] = [3, 3]
    series_jser.write_text(json.dumps(data))


def _pairs(profiles):
    return [(k, tuple(v)) for k, v in profiles.items()]


def _files(series):
    """Every section file's profiles, read from the file."""
    folder = Path(series.getwdir())
    return {
        n: _pairs(json.loads((folder / f).read_bytes())[PROFILES])
        for n, f in series.sections.items()
    }


def _cache(series):
    return {n: _pairs(d["bc_profiles"]) for n, d in series.data["sections"].items()}


def _saved(series):
    """Every section's profiles as the saved .jser has them."""
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {s: _pairs(row[PROFILES]) for s, row in enumerate(rows)}


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


def _dialog(monkeypatch, *steps, typed=()):
    """Run Brightness/Contrast Profiles through its own buttons.

    Each step is (button, profile to select first or None); typed answers the
    name boxes in order. OK is pressed after the last step.
    """
    answers = list(typed)

    def get_text(*args, **kwargs):
        return answers.pop(0), True

    def run(dialog):
        with monkeypatch.context() as patch:
            patch.setattr(QInputDialog, "getText", get_text)
            for button, profile in steps:
                dialog.table.clearSelection()
                if profile is not None:
                    row = next(
                        r for r in range(dialog.table.rowCount())
                        if dialog.table.item(r, 0).data(Qt.UserRole) == profile
                    )
                    dialog.table.selectRow(row)
                getattr(dialog, button)()
        dialog.table.clearSelection()
        assert not answers
        return (None, dialog.table.pdict), True

    monkeypatch.setattr(BCProfilesDialog, "exec", run)


@contextlib.contextmanager
def _blocked(series, snum):
    """The section's write fails before its file is replaced."""
    block = Path(series.loadSection(snum).filepath + ".tmp")
    block.mkdir()
    try:
        yield block
    finally:
        block.rmdir()


def _stop_after_writing(monkeypatch, series, snum):
    """The pass hook raises once the section's file is replaced."""
    real = series._pass_write_hook

    def hook(section):
        real(section)
        if section.n == snum:
            raise RuntimeError(f"stopped after writing section {snum}")

    monkeypatch.setattr(series, "_pass_write_hook", hook)


def _apply(files, edit):
    """What the sections' profiles are after an edit, applied to each."""
    return {n: edit(n, profiles) for n, profiles in files.items()}


def _added(name):
    return lambda n, p: p + [(name, dict(p)[ORIGINAL])]


def _renamed(old, new):
    return lambda n, p: [(new if k == old else k, v) for k, v in p]


def _deleted(name):
    return lambda n, p: [(k, v) for k, v in p if k != name]


def _prior(main_window, monkeypatch, kind):
    """A prior edit: a profile dialog edit or a trace deletion, undone so
    there is something to redo, or a profile dialog edit left to undo."""
    field = main_window.field
    if kind == "section-redo":
        field.selectAllTraces()
        assert field.section.selected_traces
        field.deleteTraces()
    else:
        _dialog(monkeypatch, ("newProfile", None), typed=["prior"])
        main_window.changeBCProfiles()
        assert all("prior" in dict(p) for p in _files(main_window.series).values())
    if kind != "undo":
        main_window.undo()


def _check_prior(main_window, kind, traces):
    """Undo and Redo still take back and bring back the prior edit, and
    leave the series as it was."""
    series = main_window.series
    files = _files(series)
    if kind == "undo":
        main_window.undo()
        assert _files(series) == _apply(files, _deleted("prior"))
        main_window.undo(redo=True)
    else:
        main_window.undo(redo=True)
        if kind == "series-redo":
            assert _files(series) == _apply(files, _added("prior"))
        else:
            assert sum(len(c) for c in main_window.field.section.contours.values()) == 0
        main_window.undo()
    assert _files(series) == files
    assert sum(len(c) for c in main_window.field.section.contours.values()) == traces


FAILED_FIRST = {
    # shown, blocked: the first section is the first one written
    "first": ([("newProfile", None)], ["new"], _added("new"), SHOWN, 0),
    # every section before LATE_FROM is left as it is, unwritten
    "after-unchanged": ([("removeProfiles", LATE)], [], _deleted(LATE), LATER, LATE_FROM),
}


@pytest.mark.parametrize("prior", ["series-redo", "section-redo", "undo"])
@pytest.mark.parametrize("case", list(FAILED_FIRST))
def test_a_failed_first_write_leaves_undo_and_redo_intact(
    profiles, main_window, main_window_dialogs, monkeypatch, case, prior,
):
    steps, typed, edit, shown, blocked = FAILED_FIRST[case]
    if shown != SHOWN:
        main_window.changeSection(shown)
    series, field = main_window.series, main_window.field
    assert series.current_section == shown and series.bc_profile == ORIGINAL
    # the field holds neither copy of the section whose write fails
    assert blocked not in (field.section.n, getattr(field.b_section, "n", None))
    traces = sum(len(c) for c in field.section.contours.values())
    assert traces

    _prior(main_window, monkeypatch, prior)
    states = main_window.field.series_states
    undos, redos = list(states.undos), list(states.redos)
    renames = [list(state.renames) for state in undos]
    section_redos = {n: list(states[n].redo_states) for n in series.sections}
    assert {"series-redo": redos, "section-redo": section_redos[shown], "undo": undos}[prior]
    files, cache = _files(series), _cache(series)
    assert cache == files
    logs = len(series.log_set.all_logs)
    main_window.seriesModified(False)
    actions = main_window.undo_act, main_window.redo_act
    enabled = [action.isEnabled() for action in actions]

    _dialog(monkeypatch, *steps, typed=typed)
    with _blocked(series, blocked) as block:
        with pytest.raises(IsADirectoryError) as failure:
            main_window.changeBCProfiles()
    # the failure itself reaches the user, as it was raised
    assert failure.value.filename == str(block)
    assert not series.modified
    assert [action.isEnabled() for action in actions] == enabled

    assert _files(series) == files
    assert _cache(series) == files
    assert states.undos == undos and all(a is b for a, b in zip(states.undos, undos))
    assert [state.renames for state in states.undos] == renames
    assert states.redos == redos and all(a is b for a, b in zip(states.redos, redos))
    assert {n: states[n].redo_states for n in series.sections} == section_redos
    assert len(series.log_set.all_logs) == logs
    assert series.bc_profile == ORIGINAL

    # write access back: Undo and Redo still do what they did before
    _check_prior(main_window, prior, traces)

    # the edit goes through on a retry, and undoes and redoes whole
    _dialog(monkeypatch, *steps, typed=typed)
    main_window.changeBCProfiles()
    edited = _apply(files, edit)
    assert _files(series) == edited
    assert _cache(series) == edited
    main_window.undo()
    assert _files(series) == files
    main_window.undo(redo=True)
    assert _files(series) == edited

    field, series = _reopen(main_window)
    assert _saved(series) == edited
    assert _files(series) == edited
    assert series.bc_profile == ORIGINAL


def test_a_section_that_cannot_be_read_leaves_undo_and_redo_intact(
    profiles, main_window, main_window_dialogs, monkeypatch,
):
    """Any failure before the first write, not only a failed write."""
    main_window.changeSection(LATER)
    series = main_window.series
    _prior(main_window, monkeypatch, "series-redo")
    states = main_window.field.series_states
    undos, redos = list(states.undos), list(states.redos)
    assert redos
    files = _files(series)
    # a section before the first one the edit changes, unreadable
    unreadable = Path(series.getwdir()) / series.sections[10]
    good = unreadable.read_bytes()
    unreadable.write_bytes(b"{not json")

    _dialog(monkeypatch, ("removeProfiles", LATE))
    try:
        with pytest.raises(ValueError):
            main_window.changeBCProfiles()
    finally:
        unreadable.write_bytes(good)

    assert _files(series) == files
    assert states.undos == undos
    assert states.redos == redos and all(a is b for a, b in zip(states.redos, redos))
    main_window.undo(redo=True)
    assert _files(series) == _apply(files, _added("prior"))
    main_window.undo()
    assert _files(series) == files


STOPPED = {
    # FAR's write fails: the sections before it were written
    "before-replace": lambda n: n < FAR,
    # FAR's file is replaced, then the pass stops
    "after-replace": lambda n: n <= FAR,
    # the first section's file is replaced, then the pass stops
    "first-after-replace": lambda n: n == 0,
}


@pytest.mark.parametrize("when", list(STOPPED))
def test_a_later_failure_records_only_the_written_sections(
    profiles, main_window, main_window_dialogs, monkeypatch, when,
):
    series = main_window.series
    states = main_window.field.series_states
    files = _files(series)
    undos = len(states.undos)
    main_window.seriesModified(False)
    assert not main_window.undo_act.isEnabled()
    _dialog(monkeypatch, ("renameProfile", TONE), typed=["bright"])
    written = {n for n in series.sections if STOPPED[when](n)}

    if when == "before-replace":
        with _blocked(series, FAR):
            with pytest.raises(IsADirectoryError):
                main_window.changeBCProfiles()
    else:
        with monkeypatch.context() as patch:
            _stop_after_writing(patch, series, FAR if when == "after-replace" else 0)
            with pytest.raises(RuntimeError, match="stopped after writing"):
                main_window.changeBCProfiles()

    renamed = _renamed(TONE, "bright")
    partial = {n: renamed(n, p) if n in written else p for n, p in files.items()}
    assert _files(series) == partial
    assert _cache(series) == partial
    assert len(states.undos) == undos + 1
    assert set(states.undos[-1].bc_profiles) == written
    assert states.redos == []

    # Before paging or making another edit, the Edit menu must already
    # offer Undo. Calling undo() directly bypasses a disabled action.
    assert main_window.undo_act.isEnabled()
    assert not main_window.redo_act.isEnabled()
    assert series.modified and main_window.windowTitle().endswith("*")
    main_window.undo_act.trigger()
    assert _files(series) == files
    assert _cache(series) == files
    assert main_window.redo_act.isEnabled()
    main_window.redo_act.trigger()
    assert _files(series) == partial
    main_window.undo()
    assert _files(series) == files

    field, series = _reopen(main_window)
    assert _saved(series) == files
    assert _files(series) == files
    assert series.bc_profile == ORIGINAL


def test_undo_after_a_later_failure_keeps_an_edit_on_a_section_not_written(
    profiles, main_window, main_window_dialogs, monkeypatch,
):
    """The step holds no value of the section whose write failed.

    The displayed profile is renamed and the displayed section's write fails,
    so the profile shown stays on that section and can still be edited.
    """
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    assert series.bc_profile == TONE
    shown_tone = tuple(series.loadSection(SHOWN).bc_profiles[TONE])
    _dialog(monkeypatch, ("renameProfile", TONE), typed=["bright"])
    with _blocked(series, SHOWN):
        with pytest.raises(IsADirectoryError):
            main_window.changeBCProfiles()
    # the dialog's edit ran: the sections before the displayed one have the name
    assert all("bright" in dict(p) for n, p in _files(series).items() if n < SHOWN)
    # those sections lost tone, so the series displays the default profile
    assert series.bc_profile == ORIGINAL
    assert TONE in field.section.bc_profiles

    # The user displays tone again on this section, which kept it, and
    # makes a later brightness edit there, with the profile
    # already adjusted in this open series (no Preserve Profile question).
    # Brightness edits make no undo step.
    field.changeBCProfile(TONE)
    field.profile_adjustments["bc", TONE] = ORIGINAL
    field.setBrightness(40)
    main_window.saveAllData()
    edited = (40, shown_tone[1])
    assert edited != shown_tone
    assert tuple(series.loadSection(SHOWN).bc_profiles[TONE]) == edited

    main_window.undo()
    assert tuple(series.loadSection(SHOWN).bc_profiles[TONE]) == edited
    assert all(TONE in dict(p) and "bright" not in dict(p) for p in _files(series).values())
    field, series = _reopen(main_window)
    assert series.bc_profile == TONE
    assert dict(_saved(series)[SHOWN])[TONE] == edited
    assert field.section.brightness == 40


def test_a_written_edit_still_ends_redo(
    profiles, main_window, main_window_dialogs, monkeypatch,
):
    """The control: an edit that writes its sections clears Redo, as before."""
    series = main_window.series
    _prior(main_window, monkeypatch, "series-redo")
    states = main_window.field.series_states
    assert states.redos
    files = _files(series)

    _dialog(monkeypatch, ("renameProfile", TONE), typed=["bright"])
    main_window.changeBCProfiles()

    renamed = _apply(files, _renamed(TONE, "bright"))
    assert _files(series) == renamed
    assert set(states.undos[-1].bc_profiles) == set(series.sections)
    assert states.redos == []
    main_window.undo()
    assert _files(series) == files
    main_window.undo(redo=True)
    field, series = _reopen(main_window)
    assert _saved(series) == renamed


EDITS = {
    # the dialog's buttons, the names typed, and what the edit does to a
    # section's profiles
    "rename": ([("renameProfile", TONE)], ["bright"], _renamed(TONE, "bright")),
    "delete": ([("removeProfiles", TONE)], [], _deleted(TONE)),
}


def _displays(main_window, profile):
    """The series displays profile, and each held section has it with the
    values its file has. The palette shows the displayed section's."""
    series, field = main_window.series, main_window.field
    assert series.bc_profile == profile
    files = _files(series)
    for section in (field.section, field.b_section):
        if section is None:
            continue
        assert _pairs(section.bc_profiles) == files[section.n]
        assert (section.brightness, section.contrast) == dict(files[section.n])[profile]
    shown = dict(files[field.section.n])[profile]
    palette = [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]
    assert palette == [str(v) for v in shown]


@pytest.mark.parametrize("edit, when, shown, prior", [
    ("rename", "before-replace", SHOWN, "clean"),
    ("rename", "after-replace", SHOWN, "clean"),
    ("rename", "first-after-replace", SHOWN, "clean"),
    ("rename", "before-replace", BEYOND, "clean"),
    ("rename", "before-replace", SHOWN, "edited"),
    ("delete", "before-replace", SHOWN, "clean"),
    ("delete", "after-replace", BEYOND, "clean"),
    ("delete", "before-replace", BEYOND, "edited"),
])
def test_a_later_failure_on_the_displayed_profile_displays_one_every_section_has(
    profiles, main_window, main_window_dialogs, monkeypatch, edit, when, shown, prior,
):
    """The written sections lost the displayed profile. The series displays
    the default profile, as one opened in that state does, and Undo and Redo
    switch between it and the profile displayed before the edit."""
    if shown != SHOWN:
        main_window.changeSection(shown)
    series, field = main_window.series, main_window.field
    if prior == "edited":
        _prior(main_window, monkeypatch, "undo")
    field.changeBCProfile(TONE)
    states = field.series_states
    files = _files(series)
    undos = len(states.undos)
    if prior == "clean":
        main_window.seriesModified(False)
    steps, typed, edited = EDITS[edit]
    _dialog(monkeypatch, *steps, typed=typed)
    written = {n for n in series.sections if STOPPED[when](n)}
    # an error raised in an action reaches this hook in place of the
    # error window
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, tb: errors.append(error))

    if when == "before-replace":
        with _blocked(series, FAR):
            with pytest.raises(IsADirectoryError):
                main_window.changeBCProfiles()
    else:
        with monkeypatch.context() as patch:
            _stop_after_writing(patch, series, FAR if when == "after-replace" else 0)
            with pytest.raises(RuntimeError, match="stopped after writing"):
                main_window.changeBCProfiles()

    partial = {n: edited(n, p) if n in written else p for n, p in files.items()}
    assert _files(series) == partial
    assert _cache(series) == partial
    assert len(states.undos) == undos + 1
    assert set(states.undos[-1].bc_profiles) == written
    _displays(main_window, ORIGINAL)
    assert main_window.undo_act.isEnabled()
    assert series.modified and main_window.windowTitle().endswith("*")

    # Undo, Redo and Undo again from the Edit menu, with nothing between
    main_window.undo_act.trigger()
    assert _files(series) == files
    _displays(main_window, TONE)
    main_window.redo_act.trigger()
    assert _files(series) == partial
    _displays(main_window, ORIGINAL)
    assert main_window.undo_act.isEnabled()
    main_window.undo_act.trigger()
    assert _files(series) == files
    _displays(main_window, TONE)
    if prior == "edited":
        # the prior edit is next
        main_window.undo_act.trigger()
        assert _files(series) == _apply(files, _deleted("prior"))
        main_window.redo_act.trigger()
        assert _files(series) == files
        _displays(main_window, TONE)

    # with the partial edit back: a written section, one the pass did not
    # reach, and the one shown at the failure
    main_window.redo_act.trigger()
    for snum in (min(written), BEYOND + 1, shown):
        main_window.changeSection(snum)
        _displays(main_window, ORIGINAL)

    # A brightness edit, with the profile already adjusted in this open
    # series, changes the displayed profile alone
    field = main_window.field
    field.profile_adjustments["bc", ORIGINAL] = ORIGINAL
    field.setBrightness(40)
    main_window.saveAllData()
    changed = {n: list(p) for n, p in partial.items()}
    changed[shown] = [(k, (40, v[1]) if k == ORIGINAL else v) for k, v in changed[shown]]
    assert _files(series) == changed

    # Undo puts back the profiles the edit took and keeps the brightness
    main_window.undo_act.trigger()
    undone = {n: list(p) for n, p in files.items()}
    undone[shown] = [(k, (40, v[1]) if k == ORIGINAL else v) for k, v in undone[shown]]
    assert _files(series) == undone
    _displays(main_window, TONE)
    assert errors == []

    field, series = _reopen(main_window)
    assert _saved(series) == undone
    assert _files(series) == undone
    assert series.bc_profile == TONE
    _displays(main_window, TONE)


@pytest.mark.parametrize("edit", list(EDITS))
def test_a_failed_first_write_keeps_the_displayed_profile(
    profiles, main_window, main_window_dialogs, monkeypatch, edit,
):
    """Nothing was written, so the displayed profile stays, and a retry
    displays the renamed profile, or the default for a deletion."""
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    states = field.series_states
    files = _files(series)
    main_window.seriesModified(False)
    enabled = [main_window.undo_act.isEnabled(), main_window.redo_act.isEnabled()]
    steps, typed, edited = EDITS[edit]
    _dialog(monkeypatch, *steps, typed=typed)
    with _blocked(series, 0):
        with pytest.raises(IsADirectoryError):
            main_window.changeBCProfiles()
    assert _files(series) == files
    assert states.undos == []
    _displays(main_window, TONE)
    assert not series.modified
    assert [main_window.undo_act.isEnabled(), main_window.redo_act.isEnabled()] == enabled

    _dialog(monkeypatch, *steps, typed=typed)
    main_window.changeBCProfiles()
    assert _files(series) == _apply(files, edited)
    _displays(main_window, "bright" if edit == "rename" else ORIGINAL)
    main_window.undo_act.trigger()
    assert _files(series) == files
    _displays(main_window, TONE)
