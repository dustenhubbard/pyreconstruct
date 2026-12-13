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
alone. It keeps the order of the names as well, and the values exactly as the
file had them, so a value in a profile the step leaves alone (a number or a
null where a pair belongs) neither stops the step part way through the
sections nor goes missing on undo.
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.view.optimize_bc import uniformSeriesBC
from PyReconstruct.modules.datatypes import Series, Transform
from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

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
    for change in recorded.values():
        assert change.touched == [UNIFORM]
        # uniform did not exist before: recorded as absent, with no value
        assert UNIFORM not in change.names
        assert change.values == {}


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


# --- values kept as the file has them, and the order of the names ----------------

PROFILES = "brightness_contrast_profiles"
LETTERS = ["A", "B", "C", "D", "E"]
# what the last section holds in profile A: a pair, and two values a file can
# hold where a pair belongs
STORED = [[1, 0], 17, None]


def _value(value):
    """A list and a tuple with the same items are the same pair."""
    return tuple(value) if isinstance(value, (list, tuple)) else value


def _maps(series):
    """Each section's profiles as (name, value) pairs, in order."""
    return {
        s: [(k, _value(v)) for k, v in series.loadSection(s).bc_profiles.items()]
        for s in series.sections
    }


def _saved(series):
    """Each section's profiles as the saved .jser has them, in file order."""
    series.saveJser()
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {
        n: [(k, _value(v)) for k, v in row[PROFILES].items()]
        for n, row in enumerate(rows)
        if row
    }


def _set(pairs, **values):
    """pairs with some values replaced, keeping the order."""
    return [(k, values.get(k, v)) for k, v in pairs]


@pytest.fixture(params=STORED, ids=["pair", "number", "null"])
def profiled_jser(series_jser, request):
    """Profiles A to E on every section, written to the file before it opens.

    The last section's A holds the parameter, as a file can have it.
    """
    data = json.loads(series_jser.read_text())
    keys = sorted(
        (k for k in data if not k.endswith(".ser")),
        key=lambda k: int(k.rsplit(".", 1)[1]),
    )
    for i, key in enumerate(keys):
        row = data[key]
        if PROFILES not in row:
            row[PROFILES] = {ORIGINAL: [row.pop("brightness"), row.pop("contrast")]}
        row[PROFILES].update({name: [i % 7, j] for j, name in enumerate(LETTERS)})
    data[keys[-1]][PROFILES]["A"] = request.param
    series_jser.write_text(json.dumps(data))
    return _value(request.param)


@pytest.fixture
def profiled(profiled_jser, series_jser):
    series = Series.openJser(str(series_jser))
    assert dict(_maps(series)[max(series.sections)])["A"] == profiled_jser
    yield series
    series.close()


def test_undoing_a_delete_puts_every_profile_back_as_it_was(profiled):
    series = profiled
    before = _maps(series)
    states = SeriesStates(series)

    series.modifyBCProfiles({ORIGINAL: ORIGINAL} | dict.fromkeys(LETTERS), states)
    deleted = _maps(series)
    assert all([k for k, _ in m] == [ORIGINAL] for m in deleted.values())

    states.undoState()
    assert _maps(series) == before
    assert set(series.bc_profiles) == {ORIGINAL, *LETTERS}

    states.undoState(redo=True)
    assert _maps(series) == deleted

    states.undoState()
    assert _saved(series) == before


def test_undo_and_redo_keep_the_order_of_the_profiles(profiled):
    """Names come back between the ones that stayed, and later edits stay."""
    series = profiled
    first, last = min(series.sections), max(series.sections)
    before = _maps(series)
    states = SeriesStates(series)

    # remove B and D, rename C, keep the rest where they are
    series.modifyBCProfiles(
        {ORIGINAL: ORIGINAL, "A": "A", "renamed": "C", "E": "E"}, states
    )
    changed = _maps(series)
    assert all(
        [k for k, _ in m] == [ORIGINAL, "A", "renamed", "E"] for m in changed.values()
    )
    _edit(series, first, "A", (40, 41))

    states.undoState()
    expected = dict(before)
    expected[first] = _set(before[first], A=(40, 41))
    assert _maps(series) == expected

    _edit(series, first, "E", (50, 51))
    states.undoState(redo=True)
    redone = dict(changed)
    redone[first] = _set(changed[first], A=(40, 41), E=(50, 51))
    assert _maps(series) == redone
    assert dict(redone[last])["A"] == dict(before[last])["A"]

    states.undoState()
    expected[first] = _set(before[first], A=(40, 41), E=(50, 51))
    assert _saved(series) == expected


def test_a_backup_is_made_and_undone_on_every_section(profiled):
    """Preserve Profile, No, with another profile holding a value as the file has it."""
    series = profiled
    first = min(series.sections)
    before = _maps(series)
    states = SeriesStates(series)

    mapping = {p: p for p in [ORIGINAL, *LETTERS]}
    mapping[BACKUP] = ORIGINAL
    series.modifyBCProfiles(mapping, states)
    backed_up = _maps(series)
    assert all(m == before[s] + [(BACKUP, dict(before[s])[ORIGINAL])] for s, m in backed_up.items())
    _edit(series, first, ORIGINAL, (3, 0))

    states.undoState()
    expected = dict(before)
    expected[first] = _set(before[first], **{ORIGINAL: (3, 0)})
    assert _maps(series) == expected

    states.undoState(redo=True)
    backed_up[first] = _set(backed_up[first], **{ORIGINAL: (3, 0)})
    assert _maps(series) == backed_up
    assert _saved(series) == backed_up


def test_optimize_writes_and_undoes_every_section(profiled, tmp_path):
    series = profiled
    _give_images(series, tmp_path / "images")
    first = min(series.sections)
    before = _maps(series)
    states = SeriesStates(series)

    uniformSeriesBC(series, series_states=states, switch=True)
    optimized = _maps(series)
    assert all([k for k, _ in m] == [ORIGINAL, *LETTERS, UNIFORM] for m in optimized.values())
    assert all(m[:-1] == before[s] for s, m in optimized.items())
    _edit(series, first, "B", (60, 61))

    states.undoState()
    expected = dict(before)
    expected[first] = _set(before[first], B=(60, 61))
    assert _maps(series) == expected
    assert series.bc_profile == ORIGINAL

    states.undoState(redo=True)
    optimized[first] = _set(optimized[first], B=(60, 61))
    assert _maps(series) == optimized
    assert _saved(series) == optimized


# --- the same, through the real window ------------------------------------------


@pytest.fixture
def raised(main_window):
    """Exceptions the window's actions raise, kept here.

    An action fired with trigger() hands its exception to the window's
    excepthook, which opens a modal error window. Recorded instead, the test
    fails rather than waits on that window.
    """
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda exctype, value, tb: errors.append(value)
    yield errors
    sys.excepthook = hook


@pytest.mark.gui
def test_backup_in_the_window_with_a_value_as_the_file_has_it(
    profiled_jser, main_window, main_window_dialogs, raised
):
    """The reported run, with profile A in the last section holding the parameter."""
    field, series = main_window.field, main_window.series
    snum, last = series.current_section, max(series.sections)
    start = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.No

    for _ in range(5):
        main_window.incbr_act.trigger()
    assert raised == []
    assert field.section.brightness == start + 5
    assert all(BACKUP in m for m in map(dict, _maps(series).values()))

    main_window.undo()
    assert BACKUP not in series.bc_profiles
    assert field.section.brightness == start + 5

    main_window.undo(redo=True)
    field, series = _reopen(main_window)
    reopened = _maps(series)
    assert all([k for k, _ in m] == [ORIGINAL, *LETTERS, BACKUP] for m in reopened.values())
    assert dict(reopened[snum])[BACKUP][0] == start
    assert dict(reopened[snum])[ORIGINAL][0] == start + 5
    assert dict(reopened[last])["A"] == profiled_jser


@pytest.mark.gui
def test_profile_dialog_delete_undo_in_the_window(
    profiled_jser, main_window, monkeypatch
):
    """Remove B and D in Brightness/Contrast Profiles, undo, redo, undo, reopen."""
    def remove(dialog):
        for name in ("B", "D"):
            dialog.table.removeProfile(name)
        return (None, dialog.table.pdict), True

    monkeypatch.setattr(BCProfilesDialog, "exec", remove)
    series = main_window.series
    last = max(series.sections)
    before = _maps(series)

    main_window.changeBCProfiles()
    # the dialog writes the names in its own (sorted) order; undo puts back
    # the order the file had, and redo the order the dialog wrote
    deleted = _maps(series)
    assert set(series.bc_profiles) == {ORIGINAL, "A", "C", "E"}
    main_window.undo()
    assert _maps(series) == before
    main_window.undo(redo=True)
    assert _maps(series) == deleted
    main_window.undo()

    field, series = _reopen(main_window)
    assert _maps(series) == before
    assert dict(_maps(series)[last])["A"] == profiled_jser
