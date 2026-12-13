"""Undoing a brightness/contrast profile step keeps later edits in other profiles.

Brightness and contrast edits (the keys, the sliders) make no undo step. A
series step that rewrote the profiles used to record each section's whole
`bc_profiles` map and put all of it back on undo, so a later edit in a profile
the step never touched was lost:

* Optimize (`uniformSeriesBC`): after Optimize and a brightness change in
  original, one undo took back uniform and the original change with it.
* The Preserve Profile backup (answering No): after the backup and five
  presses of the brightness key, one undo removed the backup and put the
  section's brightness back from 3 to -2.

The series state now records only the profiles a step adds, removes or
changes (`SeriesState.recordBCProfiles`), and the undo and redo exchange those
alone.
"""
import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.view.optimize_bc import uniformSeriesBC
from PyReconstruct.modules.datatypes import Transform

UNIFORM = "uniform"
ORIGINAL = "default"
BACKUP = "original (backup)"


def _image(mean, std, seed=0):
    rng = np.random.default_rng(seed)
    a = cv2.GaussianBlur(rng.normal(0, 1, (96, 96)), (0, 0), 4)
    a = mean + std * (a - a.mean()) / a.std()
    return np.clip(np.round(a), 1, 255).astype(np.uint8)


def _give_images(series, folder):
    """Give every section a generated image that differs from its neighbors."""
    folder.mkdir()
    series.src_dir = str(folder)
    for i, snum in enumerate(sorted(series.sections)):
        name = f"img{snum}.png"
        cv2.imwrite(str(folder / name), _image(60 + 25 * (i % 5), 15 + 5 * (i % 3), seed=i))
        section = series.loadSection(snum)
        section.src = name
        section.tform = Transform.identity()
        section.save()


def _profiles(series):
    return {
        s: {k: tuple(v) for k, v in series.loadSection(s).bc_profiles.items()}
        for s in series.sections
    }


def _edit(series, snum, profile, values):
    """What a brightness key or slider does: change one profile, no undo step."""
    section = series.loadSection(snum)
    section.bc_profiles[profile] = values
    section.save()


@pytest.fixture
def imaged(real_series, tmp_path):
    _give_images(real_series, tmp_path / "images")
    snums = sorted(real_series.sections)
    return real_series, snums[0], snums[-1]


# --- Optimize -------------------------------------------------------------------


def test_undoing_optimize_keeps_a_later_change_in_original(imaged):
    """The issue's finish line, at the undo machinery."""
    series, first, last = imaged
    states = SeriesStates(series)
    before = _profiles(series)

    uniformSeriesBC(series, series_states=states, switch=True)
    optimized = _profiles(series)
    _edit(series, first, ORIGINAL, (7, -4))

    states.undoState()

    after_undo = _profiles(series)
    assert all(UNIFORM not in p for p in after_undo.values())
    assert after_undo[first][ORIGINAL] == (7, -4), "the later change must stay"
    assert after_undo[last] == before[last]
    assert series.bc_profile == ORIGINAL

    # a change made between the undo and the redo stays too
    _edit(series, last, ORIGINAL, (-9, 12))
    states.undoState(redo=True)

    after_redo = _profiles(series)
    assert series.bc_profile == UNIFORM
    for snum in series.sections:
        assert after_redo[snum][UNIFORM] == optimized[snum][UNIFORM]
    assert after_redo[first][ORIGINAL] == (7, -4)
    assert after_redo[last][ORIGINAL] == (-9, 12)


def test_undoing_optimize_over_an_existing_uniform_puts_its_values_back(imaged):
    series, first, last = imaged
    for snum in series.sections:
        _edit(series, snum, UNIFORM, (3, 3))
    states = SeriesStates(series)

    uniformSeriesBC(series, series_states=states, switch=True)
    optimized = _profiles(series)
    assert any(p[UNIFORM] != (3, 3) for p in optimized.values())
    _edit(series, first, ORIGINAL, (7, -4))

    states.undoState()

    after_undo = _profiles(series)
    assert all(p[UNIFORM] == (3, 3) for p in after_undo.values())
    assert after_undo[first][ORIGINAL] == (7, -4)

    states.undoState(redo=True)
    after_redo = _profiles(series)
    assert {s: p[UNIFORM] for s, p in after_redo.items()} == {
        s: p[UNIFORM] for s, p in optimized.items()
    }
    assert after_redo[first][ORIGINAL] == (7, -4)


def test_redo_brings_back_a_change_made_in_uniform_before_the_undo(imaged):
    """Redo puts back uniform as it was when undone, the user's change included."""
    series, first, last = imaged
    states = SeriesStates(series)

    uniformSeriesBC(series, series_states=states, switch=True)
    _edit(series, first, UNIFORM, (55, 44))

    states.undoState()
    assert UNIFORM not in series.loadSection(first).bc_profiles
    states.undoState(redo=True)

    assert tuple(series.loadSection(first).bc_profiles[UNIFORM]) == (55, 44)


def test_optimize_records_only_the_uniform_profile(imaged):
    series, first, last = imaged
    section = series.loadSection(first)
    section.bc_profiles["mine"] = (1, 2)
    section.save()
    states = SeriesStates(series)

    uniformSeriesBC(series, series_states=states, switch=True)

    recorded = states.undos[-1].bc_profiles
    assert set(recorded) == set(series.sections)
    assert all(set(names) == {UNIFORM} for names in recorded.values())
    assert all(value is None for names in recorded.values() for value in names.values())


# --- the Preserve Profile backup and the profile dialog --------------------------


def test_undoing_a_backup_keeps_later_changes_in_the_backed_up_profile(real_series):
    """What prepareProfileAdjustment does on No, then the brightness key."""
    series = real_series
    snum = min(series.sections)
    _edit(series, snum, ORIGINAL, (-2, 0))
    before = _profiles(series)
    states = SeriesStates(series)

    mapping = {p: p for p in series.loadSection(snum).bc_profiles}
    mapping[BACKUP] = ORIGINAL
    series.modifyBCProfiles(mapping, states)
    _edit(series, snum, ORIGINAL, (3, 0))

    states.undoState()

    assert BACKUP not in series.bc_profiles
    assert tuple(series.loadSection(snum).bc_profiles[ORIGINAL]) == (3, 0)

    states.undoState(redo=True)

    assert tuple(series.loadSection(snum).bc_profiles[BACKUP]) == (-2, 0)
    assert tuple(series.loadSection(snum).bc_profiles[ORIGINAL]) == (3, 0)
    others = {s: p for s, p in _profiles(series).items() if s != snum}
    assert all(p[BACKUP] == before[s][ORIGINAL] for s, p in others.items())


def test_undoing_a_delete_keeps_later_changes_in_the_other_profiles(real_series):
    series = real_series
    for snum in series.sections:
        _edit(series, snum, "extra", (10, 20))
    snum = min(series.sections)
    states = SeriesStates(series)

    series.modifyBCProfiles({ORIGINAL: ORIGINAL, "extra": None}, series_states=states)
    _edit(series, snum, ORIGINAL, (8, 8))
    states.undoState()

    profiles = _profiles(series)
    assert all(p["extra"] == (10, 20) for p in profiles.values())
    assert profiles[snum][ORIGINAL] == (8, 8)

    states.undoState(redo=True)
    assert "extra" not in series.bc_profiles
    assert tuple(series.loadSection(snum).bc_profiles[ORIGINAL]) == (8, 8)


def test_an_identity_rewrite_records_nothing(real_series):
    """Only what a step adds, removes or changes is kept."""
    series = real_series
    states = SeriesStates(series)

    series.modifyBCProfiles({ORIGINAL: ORIGINAL}, series_states=states)

    assert states.undos[-1].bc_profiles == {}


# --- the real window --------------------------------------------------------------


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


@pytest.mark.gui
def test_backup_undo_keeps_the_brightness_key_presses(main_window, main_window_dialogs):
    """The reported run: backup through No, five presses, one undo."""
    field, series = main_window.field, main_window.series
    snum = series.current_section
    contrast = field.section.contrast
    _edit(series, snum, ORIGINAL, (-2, contrast))
    field.reload()
    assert field.section.brightness == -2
    main_window_dialogs.message_box_response = QMessageBox.No

    for _ in range(5):
        main_window.incbr_act.trigger()
    assert field.section.brightness == 3
    assert tuple(field.section.bc_profiles[BACKUP]) == (-2, contrast)

    main_window.undo()

    assert BACKUP not in field.section.bc_profiles
    assert field.section.brightness == 3, "undo must keep the key presses"
    assert series.bc_profile == ORIGINAL

    main_window.undo(redo=True)
    assert tuple(field.section.bc_profiles[BACKUP]) == (-2, contrast)
    assert field.section.brightness == 3

    field, series = _reopen(main_window)
    section = series.loadSection(snum)
    assert tuple(section.bc_profiles[BACKUP]) == (-2, contrast)
    assert tuple(section.bc_profiles[ORIGINAL]) == (3, contrast)


@pytest.mark.gui
def test_optimize_undo_keeps_a_change_in_original(main_window, main_window_dialogs, tmp_path):
    """Optimize, switch to original, press the brightness key, undo once."""
    field, series = main_window.field, main_window.series
    _give_images(series, tmp_path / "images")
    snum = series.current_section
    field.reload()
    main_window_dialogs.message_box_response = QMessageBox.No
    # the first change in original makes its backup, a step of its own
    main_window.incbr_act.trigger()
    start, contrast = field.section.brightness, field.section.contrast
    assert BACKUP in field.section.bc_profiles

    main_window.optimizeBC()
    assert series.bc_profile == UNIFORM
    uniform = tuple(field.section.bc_profiles[UNIFORM])
    field.changeBCProfile(ORIGINAL)
    for _ in range(4):
        main_window.incbr_act.trigger()
    assert field.section.brightness == start + 4

    main_window.undo()

    assert UNIFORM not in field.section.bc_profiles
    assert UNIFORM not in series.bc_profiles
    assert series.bc_profile == ORIGINAL
    assert field.section.brightness == start + 4
    assert BACKUP in field.section.bc_profiles, "one undo takes back Optimize only"

    # redo keeps the profile shown when it was undone, as for any series step
    main_window.undo(redo=True)
    assert tuple(field.section.bc_profiles[UNIFORM]) == uniform
    assert series.bc_profile == ORIGINAL
    assert field.section.brightness == start + 4

    field, series = _reopen(main_window)
    section = series.loadSection(snum)
    assert tuple(section.bc_profiles[UNIFORM]) == uniform
    assert tuple(section.bc_profiles[ORIGINAL]) == (start + 4, contrast)
    assert BACKUP in section.bc_profiles
