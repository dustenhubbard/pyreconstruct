"""Brightness/Contrast Profiles changes only the profiles it lists.

The dialog lists the displayed section's profiles, and sections may differ
in the others. Adding, renaming or removing a profile used to rebuild every
section's profiles from the displayed section's names, so a profile only
another section had was dropped, and a new name another section already
used replaced that section's values. Each section now keeps its other
profiles, their values and their order, and a name a section already has or
shows is refused before anything is written.
"""
import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog

from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

pytestmark = pytest.mark.gui

PROFILES = "brightness_contrast_profiles"
ORIGINAL = "default"
TONE = "tone"

# A has a profile of its own before original; B has one after the others and
# a profile named "original", which the lists show as "original (2)". FIRST is
# held by the field as the flickered-away section. PLAIN has only the shared
# profiles.
FIRST, A, B, PLAIN = 0, 50, 60, 70
OWN = {
    FIRST: {ORIGINAL: [1, 1], TONE: [0, -12], "only-first": [5, 6]},
    A: {"only-a": [5, 6], ORIGINAL: [11, 12], TONE: [0, -12]},
    B: {ORIGINAL: [-3, 4], TONE: [10, -12], "only-b": [7, 8], "original": [4, 4]},
}


@pytest.fixture
def sparse(series_jser):
    """Every section has original and tone; three have profiles of their own."""
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            continue
        snum = int(key.rsplit(".", 1)[1])
        row.pop("brightness", None)
        row.pop("contrast", None)
        row[PROFILES] = OWN.get(snum, {ORIGINAL: [0, 0], TONE: [snum % 25, -12]})
    series_jser.write_text(json.dumps(data))


def _maps(series, snums):
    """Sections' profiles as (name, value) pairs, in order."""
    return {
        s: [(k, tuple(v)) for k, v in series.loadSection(s).bc_profiles.items()]
        for s in snums
    }


def _saved(series):
    """Every section's profiles as the saved .jser has them."""
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {s: [(k, tuple(v)) for k, v in row[PROFILES].items()] for s, row in enumerate(rows)}


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


def _hold_first(main_window):
    """Show the first section and flicker back: the field holds both."""
    main_window.changeSection(FIRST)
    main_window.flickerSections()
    field = main_window.field
    assert field.b_section.n == FIRST and field.section.n != FIRST
    return field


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


def _edit(profiles, action):
    """What one section's profiles should be after the action."""
    if action == "add":
        out = list(profiles)
        if ORIGINAL in dict(profiles):
            out.append(("new", dict(profiles)[ORIGINAL]))
        return out
    if action == "rename":
        return [("bright" if k == TONE else k, v) for k, v in profiles]
    return [(k, v) for k, v in profiles if k != TONE]


ACTIONS = {
    "add": ([("newProfile", None)], ["new"]),
    "rename": ([("renameProfile", TONE)], ["bright"]),
    "delete": ([("removeProfiles", TONE)], []),
}
LOGGED = {
    "add": f"Create brightness/contrast profile new from {ORIGINAL}",
    "rename": f"Rename brightness/contrast profile {TONE} to bright",
    "delete": f"Delete brightness/contrast profile {TONE}",
}


@pytest.mark.parametrize("action", list(ACTIONS))
def test_profile_dialog_keeps_each_sections_other_profiles(
    sparse, main_window, main_window_dialogs, monkeypatch, action,
):
    field = _hold_first(main_window)
    series = main_window.series
    shown = series.current_section
    snums = [shown, FIRST, A, B, PLAIN]
    assert shown not in snums[1:]
    before = _maps(series, snums)
    every_before = {s: [(k, tuple(v)) for k, v in series.data["sections"][s]["bc_profiles"].items()] for s in series.sections}
    expected = {s: _edit(m, action) for s, m in before.items()}
    steps, typed = ACTIONS[action]
    _dialog(monkeypatch, *steps, typed=typed)
    undos = len(field.series_states.undos)
    logs = []
    add_log = series.addLog
    monkeypatch.setattr(series, "addLog", lambda *args: (logs.append(args[2]), add_log(*args)))

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == []
    assert logs == [LOGGED[action]]
    assert _maps(series, snums) == expected
    # the field's copies of both held sections are the files'
    assert [(k, tuple(v)) for k, v in field.section.bc_profiles.items()] == expected[shown]
    assert [(k, tuple(v)) for k, v in field.b_section.bc_profiles.items()] == expected[FIRST]
    assert len(field.series_states.undos) == undos + 1
    assert series.bc_profile == ORIGINAL
    assert field.section.brightness == 0

    main_window.undo()
    assert _maps(series, snums) == before
    main_window.undo(redo=True)
    assert _maps(series, snums) == expected

    field, series = _reopen(main_window)
    saved = _saved(series)
    assert saved == {s: _edit(m, action) for s, m in every_before.items()}
    assert _maps(series, snums) == expected
    # each section can be shown with the selected profile
    for snum in (A, B, FIRST):
        main_window.changeSection(snum)
        assert field.section.brightness == dict(expected[snum])[ORIGINAL][0]


def test_renaming_the_displayed_profile_keeps_each_sections_other_profiles(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    field = _hold_first(main_window)
    series = main_window.series
    main_window.switchBCProfileFromStatusBar(TONE)
    shown = series.current_section
    snums = [shown, FIRST, A, B, PLAIN]
    before = _maps(series, snums)
    _dialog(monkeypatch, ("renameProfile", TONE), typed=["bright"])

    main_window.changeBCProfiles()

    assert series.bc_profile == "bright"
    assert _maps(series, snums) == {s: _edit(m, "rename") for s, m in before.items()}
    assert field.section.brightness == shown % 25
    main_window.undo()
    assert _maps(series, snums) == before
    main_window.undo(redo=True)
    field, series = _reopen(main_window)
    assert series.bc_profile == "bright"
    assert _maps(series, snums) == {s: _edit(m, "rename") for s, m in before.items()}


@pytest.mark.parametrize("button", ["newProfile", "renameProfile"])
@pytest.mark.parametrize(
    "name, snum",
    [("only-b", B), ("only-a", A), ("only-first", FIRST), ("original (2)", B)],
    ids=["other", "first-in-order", "flickered", "alias"],
)
def test_profile_dialog_refuses_a_name_another_section_has(
    sparse, main_window, main_window_dialogs, monkeypatch, button, name, snum,
):
    field = _hold_first(main_window)
    series = main_window.series
    snums = [series.current_section, FIRST, A, B, PLAIN]
    before = _maps(series, snums)
    files = {s: Path(series.loadSection(s).filepath).read_bytes() for s in snums}
    undos = len(field.series_states.undos)
    logs = []
    monkeypatch.setattr(series, "addLog", lambda *args: logs.append(args))
    _dialog(monkeypatch, (button, TONE if button == "renameProfile" else None), typed=[name])

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == [(
        "Brightness/Contrast Profiles",
        f'Section {snum} already has a profile named "{name}", so the profiles were not changed.',
    )]
    assert _maps(series, snums) == before
    assert {s: Path(series.loadSection(s).filepath).read_bytes() for s in snums} == files
    assert len(field.series_states.undos) == undos
    assert logs == []
    assert series.bc_profile == ORIGINAL
    field, series = _reopen(main_window)
    assert _maps(series, snums) == before


def test_a_new_name_removed_again_leaves_a_profile_of_that_name_alone(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    """The dialog does not list only-b, so adding and removing it is no edit."""
    field = main_window.field
    series = main_window.series
    snums = [series.current_section, A, B]
    before = _maps(series, snums)
    undos = len(field.series_states.undos)
    _dialog(
        monkeypatch,
        ("newProfile", None), ("removeProfiles", "only-b"),
        ("newProfile", None), ("renameProfile", "spare"), ("removeProfiles", "only-a"),
        typed=["only-b", "spare", "only-a"],
    )

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == []
    assert _maps(series, snums) == before
    assert len(field.series_states.undos) == undos


def test_copy_from_a_profile_only_the_shown_section_has(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    main_window.changeSection(B)
    main_window.field.changeBCProfile("only-b")
    series = main_window.series
    assert series.bc_profile == "only-b"
    expected = _maps(series, series.sections)
    expected[B].append(("fresh", dict(expected[B])["only-b"]))
    _dialog(monkeypatch, ("newProfile", None), typed=["fresh"])

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == []
    assert _maps(series, series.sections) == expected
    _, reopened = _reopen(main_window)
    assert _saved(reopened) == expected
    assert _maps(reopened, reopened.sections) == expected


def test_removing_a_local_profile_records_only_the_changed_section(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    main_window.changeSection(B)
    states = main_window.field.series_states
    record = states.recordBCProfiles
    recorded = []

    def record_change(snum, before, after):
        recorded.append(snum)
        return record(snum, before, after)

    monkeypatch.setattr(states, "recordBCProfiles", record_change)
    series = main_window.series
    before = _maps(series, series.sections)
    expected = dict(before)
    expected[B] = [pair for pair in before[B] if pair[0] != "only-b"]
    _dialog(monkeypatch, ("removeProfiles", "only-b"))

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == []
    assert recorded == [B]
    assert _maps(series, series.sections) == expected
    main_window.undo()
    assert _maps(series, series.sections) == before
    main_window.undo(redo=True)
    assert _maps(series, series.sections) == expected


def test_a_removed_profile_added_again_copies_the_displayed_one(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    field = main_window.field
    series = main_window.series
    snums = [series.current_section, A, B, PLAIN]
    before = _maps(series, snums)
    _dialog(monkeypatch, ("removeProfiles", TONE), ("newProfile", None), typed=[TONE])

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == []
    expected = {
        s: [(k, v) for k, v in m if k != TONE] + [(TONE, dict(m)[ORIGINAL])]
        for s, m in before.items()
    }
    assert _maps(series, snums) == expected
    main_window.undo()
    assert _maps(series, snums) == before


def test_cancel_and_an_unchanged_list_write_nothing(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    field = main_window.field
    series = main_window.series
    snums = [series.current_section, A, B]
    before = _maps(series, snums)
    files = {s: Path(series.loadSection(s).filepath).stat().st_mtime_ns for s in snums}
    undos = len(field.series_states.undos)

    monkeypatch.setattr(BCProfilesDialog, "exec", lambda dialog: (None, False))
    main_window.changeBCProfiles()
    _dialog(monkeypatch)
    main_window.changeBCProfiles()

    assert _maps(series, snums) == before
    assert {s: Path(series.loadSection(s).filepath).stat().st_mtime_ns for s in snums} == files
    assert len(field.series_states.undos) == undos
    assert main_window_dialogs.message_boxes == []


def test_a_file_that_gains_the_name_after_the_check_keeps_its_profile(
    sparse, main_window, main_window_dialogs, monkeypatch,
):
    """The check reads every file first; a file can still change before its write."""
    field = main_window.field
    series = main_window.series
    snums = [series.current_section, A, B, PLAIN]
    before = _maps(series, snums)
    monkeypatch.setattr(type(series), "takenBCProfileNames", lambda *args, **kwargs: [])
    _dialog(monkeypatch, ("renameProfile", TONE), typed=["only-b"])

    main_window.changeBCProfiles()

    assert main_window_dialogs.message_boxes == [(
        "Brightness/Contrast Profiles",
        f"Section {B} already has a profile with a new name, so its profiles were not changed.",
    )]
    after = _maps(series, snums)
    assert after[B] == before[B]
    for snum in (series.current_section, A, PLAIN):
        assert after[snum] == [("only-b" if k == TONE else k, v) for k, v in before[snum]]
    assert field.section.brightness == 0
    main_window.undo()
    assert _maps(series, snums) == before
