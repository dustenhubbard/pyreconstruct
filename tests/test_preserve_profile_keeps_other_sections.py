"""Preserve Profile keeps the profiles each section already has.

Only the displayed profile has to be on every section; sections may differ in
the others. The backup (No) and the copy (Yes) used to rebuild every section's
profiles from the displayed section's names, so a profile only another section
had was dropped, and a proposed name another section already used replaced
that section's values. The new profile is now added to each section's own
profiles, under a name no section uses or shows.
"""
import json
from pathlib import Path

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from PyReconstruct.modules.datatypes.series import Series
from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

pytestmark = pytest.mark.gui

PROFILES = "brightness_contrast_profiles"
ORIGINAL = "default"
REFUSAL = ("New Profile", "Enter a new, nonempty profile name.")

# Two sections near the displayed one (52 in the fixture), each with its own
# profiles as a file can have them. A's extra profile comes before original.
# "taken" adds, on B only, the names Preserve Profile would propose; "alias"
# adds a profile named "original", which the lists show as "original (2)".
A, B, PLAIN = 50, 60, 70
# "hidden" gives the first section, alone, a backup and a profile of its own.
FIRST = 0
EXTRA = {
    "sparse": {A: {"only-a": [5, 6], ORIGINAL: [11, 12]},
               B: {ORIGINAL: [-3, 4], "only-b": [7, 8]}},
    "taken": {A: {"only-a": [5, 6], ORIGINAL: [11, 12]},
              B: {ORIGINAL: [-3, 4], "only-b": [7, 8],
                  "original (backup)": [9, 9], "original (copy)": [8, 8]}},
    "alias": {A: {"only-a": [5, 6], ORIGINAL: [11, 12]},
              B: {ORIGINAL: [-3, 4], "original": [4, 4]}},
    "hidden": {FIRST: {ORIGINAL: [11, 12], "original (backup)": [87, -36],
                       "only-first": [5, 6]}},
}


@pytest.fixture(params=["sparse", "taken"])
def layout(request, series_jser):
    return _write(series_jser, request.param)


@pytest.fixture
def sparse(series_jser):
    return _write(series_jser, "sparse")


@pytest.fixture
def taken(series_jser):
    return _write(series_jser, "taken")


@pytest.fixture
def alias(series_jser):
    return _write(series_jser, "alias")


@pytest.fixture
def hidden(series_jser):
    return _write(series_jser, "hidden")


def _write(series_jser, layout):
    data = json.loads(series_jser.read_text())
    rows = {int(k.rsplit(".", 1)[1]): row for k, row in data.items() if not k.endswith(".ser")}
    for snum, profiles in EXTRA[layout].items():
        row = rows[snum]
        row.pop("brightness", None)
        row.pop("contrast", None)
        row[PROFILES] = profiles
    series_jser.write_text(json.dumps(data))
    return layout


def _value(value):
    return tuple(value) if isinstance(value, (list, tuple)) else value


def _maps(series, snums):
    """Sections' profiles as (name, value) pairs, in order."""
    return {
        s: [(k, _value(v)) for k, v in series.loadSection(s).bc_profiles.items()]
        for s in snums
    }


def _saved(series, snums):
    """The same, as the saved .jser has them."""
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {s: [(k, _value(v)) for k, v in rows[s][PROFILES].items()] for s in snums}


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


def _ask(monkeypatch, typed=None):
    """Answer the New Profile name box: the proposed name, or one typed in."""
    proposed = []

    def get_text(*args, text="", **kwargs):
        proposed.append(text)
        return (text if typed is None else typed), True

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    return proposed


@pytest.mark.parametrize("answer", [QMessageBox.No, QMessageBox.Yes], ids=["backup", "copy"])
def test_preserve_profile_keeps_every_sections_profiles(
    layout, main_window, main_window_dialogs, monkeypatch, answer,
):
    field, series = main_window.field, main_window.series
    shown = series.current_section
    snums = [shown, A, B, PLAIN]
    assert shown not in snums[1:]
    before = _maps(series, snums)
    contrast = field.section.contrast
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch)
    suffix = "copy" if answer == QMessageBox.Yes else "backup"
    name = f"original ({suffix} 2)" if layout == "taken" else f"original ({suffix})"

    field.setBrightness(34)
    main_window.saveAllData()

    if answer == QMessageBox.Yes:
        assert proposed == [name]
        assert series.bc_profile == name
    else:
        assert series.bc_profile == ORIGINAL
    assert field.section.brightness == 34
    after = _maps(series, snums)
    for s in snums:
        start = dict(before[s])
        if s == shown and answer == QMessageBox.No:
            start[ORIGINAL] = (34, contrast)
        new_value = (34, contrast) if s == shown and answer == QMessageBox.Yes else dict(before[s])[ORIGINAL]
        assert after[s] == [*start.items(), (name, new_value)], s

    # Undo takes back the new profile alone, on every section; redo puts it
    # back where it was
    main_window.undo()
    undone = _maps(series, snums)
    assert [k for k, _ in undone[shown]] == [k for k, _ in before[shown]]
    for s in (A, B, PLAIN):
        assert undone[s] == before[s], s
    main_window.undo(redo=True)
    assert _maps(series, snums) == after

    field, series = _reopen(main_window)
    assert _saved(series, snums) == after
    assert _maps(series, snums) == after


def test_a_later_adjustment_on_another_section_keeps_its_profiles(
    layout, main_window, main_window_dialogs,
):
    """Save, reopen, page to a section with its own profile and adjust it."""
    field, series = main_window.field, main_window.series
    main_window_dialogs.message_box_response = QMessageBox.No
    field.setBrightness(34)
    field, series = _reopen(main_window)
    first = "original (backup 2)" if layout == "taken" else "original (backup)"
    second = "original (backup 3)" if layout == "taken" else "original (backup 2)"
    before = _maps(series, [A, B])

    main_window.changeSection(A)
    field.setBrightness(-20)
    main_window.saveToJser(notify=False)

    saved = _saved(series, [A, B])
    assert saved[A] == [("only-a", (5, 6)), (ORIGINAL, (-20, 12)), (first, (11, 12)), (second, (11, 12))]
    assert saved[B] == [*before[B], (second, (-3, 4))]


@pytest.mark.parametrize("typed", ["only-b", "original (backup)", " original (copy) "])
def test_a_typed_name_another_section_has_is_refused(
    taken, main_window, main_window_dialogs, monkeypatch, typed,
):
    field, series = main_window.field, main_window.series
    snums = [series.current_section, A, B, PLAIN]
    before = _maps(series, snums)
    brightness = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, typed)

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert field.section.brightness == brightness
    assert series.bc_profile == ORIGINAL
    assert _maps(series, snums) == before


def test_a_typed_name_shown_on_another_section_is_refused(
    alias, main_window, main_window_dialogs, monkeypatch,
):
    """Another section's "original" is listed as "original (2)"."""
    field, series = main_window.field, main_window.series
    snums = [series.current_section, A, B]
    before = _maps(series, snums)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, "original (2)")

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert _maps(series, snums) == before


@pytest.mark.parametrize("where", [A, B], ids=["separate", "together"])
def test_a_copy_name_depends_on_the_labels_shown_on_each_section(
    alias, main_window, main_window_dialogs, monkeypatch, where,
):
    """Only show "original (3)" if "original" and "original (2)" occur together."""
    series = main_window.series
    section = series.loadSection(where)
    section.bc_profiles["original (2)"] = [8, 9]
    section.save()
    field, series = _reopen(main_window)
    snums = [series.current_section, A, B]
    before = _maps(series, snums)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    name = "original (3)"
    _ask(monkeypatch, name)

    field.setBrightness(41)

    if where == B:
        assert main_window_dialogs.message_boxes[-1] == REFUSAL
        assert series.bc_profile == ORIGINAL
        assert _maps(series, snums) == before
    else:
        assert series.bc_profile == name
        assert field.section.brightness == 41
        field, series = _reopen(main_window)
        assert series.bc_profile == name
        assert field.section.brightness == 41
        saved = _saved(series, snums)
        for n in (A, B):
            assert saved[n] == before[n] + [(name, dict(before[n])[ORIGINAL])]


@pytest.mark.parametrize("answer", [QMessageBox.Yes, QMessageBox.No], ids=["copy", "backup"])
def test_retry_after_a_failed_first_write_uses_the_same_name(
    main_window, main_window_dialogs, monkeypatch, answer,
):
    series = main_window.series
    first = min(series.sections)
    name = "fresh" if answer == QMessageBox.Yes else "original (backup)"
    main_window_dialogs.message_box_response = answer
    _ask(monkeypatch, name)

    # A directory in place of the temporary file stops the real write even
    # when the test account can write to a read-only directory.
    block = Path(series.loadSection(first).filepath + ".tmp")
    block.mkdir()
    try:
        with pytest.raises(OSError):
            main_window.field.setBrightness(25)
    finally:
        block.rmdir()
    assert name not in series.loadSection(first).bc_profiles
    assert name not in series.data["sections"][first]["bc_profiles"]
    assert all(first not in state.bc_profiles for state in main_window.field.series_states.undos)

    main_window.field.setBrightness(25)
    field, series = _reopen(main_window)
    assert series.bc_profile == (name if answer == QMessageBox.Yes else ORIGINAL)
    assert field.section.brightness == 25
    assert all(name in series.loadSection(n).bc_profiles for n in series.sections)


@pytest.mark.parametrize("after_write", [False, True], ids=["second-write", "first-hook"])
def test_a_partial_copy_keeps_only_the_written_sections_in_the_cache_and_undo(
    main_window, main_window_dialogs, monkeypatch, after_write,
):
    field, series = main_window.field, main_window.series
    first, second = sorted(series.sections)[:2]
    name = "fresh"
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, name)

    def stop_after_write(section):
        if section.n == first:
            raise RuntimeError("stopped after writing the first section")

    if after_write:
        with monkeypatch.context() as patch:
            patch.setattr(series, "_pass_write_hook", stop_after_write)
            with pytest.raises(RuntimeError, match="stopped after writing"):
                field.setBrightness(25)
    else:
        block = Path(series.loadSection(second).filepath + ".tmp")
        block.mkdir()
        try:
            with pytest.raises(OSError):
                field.setBrightness(25)
        finally:
            block.rmdir()

    assert set(field.series_states.undos[-1].bc_profiles) == {first}
    for n in (first, second):
        assert (name in series.loadSection(n).bc_profiles) == (n == first)
        assert (name in series.data["sections"][n]["bc_profiles"]) == (n == first)
    field.setBrightness(25)
    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert series.bc_profile == ORIGINAL
    main_window.undo()
    assert name not in series.loadSection(first).bc_profiles
    assert name not in series.data["sections"][first]["bc_profiles"]


def _fail_profile_dialog_write(main_window, monkeypatch):
    """Add "new" in Brightness/Contrast Profiles while the first section's write fails."""
    series = main_window.series

    def add(dialog):
        dialog.table.addProfile("new")
        return (None, dialog.table.pdict), True

    before = series.loadSection(FIRST).bc_profiles
    block = Path(series.loadSection(FIRST).filepath + ".tmp")
    block.mkdir()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(BCProfilesDialog, "exec", add)
            with pytest.raises(OSError):
                main_window.changeBCProfiles()
    finally:
        block.rmdir()
    assert series.loadSection(FIRST).bc_profiles == before
    assert series.data["sections"][FIRST]["bc_profiles"] == before


@pytest.mark.parametrize("typed", ["only-first", "original (backup)"])
def test_a_failed_profile_dialog_write_still_refuses_a_name_only_its_section_has(
    hidden, main_window, main_window_dialogs, monkeypatch, typed,
):
    field, series = main_window.field, main_window.series
    _fail_profile_dialog_write(main_window, monkeypatch)
    before = _maps(series, [FIRST, series.current_section])
    brightness = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, typed)

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert field.section.brightness == brightness
    assert series.bc_profile == ORIGINAL
    assert _maps(series, [FIRST, series.current_section]) == before


@pytest.mark.parametrize("answer", [QMessageBox.No, QMessageBox.Yes], ids=["backup", "copy"])
def test_preserve_profile_after_a_failed_profile_dialog_write(
    hidden, main_window, main_window_dialogs, monkeypatch, answer,
):
    """The name the dialog could not write is free; the first section's backup is not."""
    field, series = main_window.field, main_window.series
    _fail_profile_dialog_write(main_window, monkeypatch)
    first = dict(series.loadSection(FIRST).bc_profiles)
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch, "new" if answer == QMessageBox.Yes else None)
    name = "new" if answer == QMessageBox.Yes else "original (backup 2)"

    field.setBrightness(34)

    assert proposed == (["original (copy)"] if answer == QMessageBox.Yes else [])
    assert series.bc_profile == (name if answer == QMessageBox.Yes else ORIGINAL)
    assert all(name in series.loadSection(n).bc_profiles for n in series.sections)
    added = dict(series.loadSection(FIRST).bc_profiles)
    assert added == {**first, name: first[ORIGINAL]}

    # a later edit on the first section, in the profile now shown
    main_window.changeSection(FIRST)
    field = main_window.field
    field.setBrightness(-20)
    shown = name if answer == QMessageBox.Yes else ORIGINAL
    edited = {**added, shown: [-20, added[shown][1]]}
    main_window.saveAllData()
    assert dict(series.loadSection(FIRST).bc_profiles) == edited

    # Undo takes back the new profile alone, and redo puts it back
    main_window.undo()
    undone = dict(series.loadSection(FIRST).bc_profiles)
    assert undone == {k: v for k, v in edited.items() if k != name}
    assert undone["original (backup)"] == [87, -36]
    main_window.undo(redo=True)
    assert dict(series.loadSection(FIRST).bc_profiles) == edited

    field, series = _reopen(main_window)
    saved = _saved(series, [FIRST])[FIRST]
    assert saved == [(k, _value(v)) for k, v in edited.items()]
    assert dict(series.loadSection(FIRST).bc_profiles) == edited


def _give_file_a_profile(series, snum, name, value):
    """Add a profile to a section file behind the open series' back."""
    path = Path(series.getwdir()) / series.sections[snum]
    data = json.loads(path.read_bytes())
    profiles = data[PROFILES]
    assert name not in profiles
    profiles[name] = value
    path.write_text(json.dumps(data))
    assert name not in series.data["sections"][snum]["bc_profiles"]


def _section_files(series):
    return {n: (Path(series.getwdir()) / f).read_bytes() for n, f in series.sections.items()}


def _saved_rows(series):
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return rows if isinstance(rows, list) else [rows[k] for k in sorted(rows, key=int)]


def _late(series, where):
    return min(series.sections) if where == "first" else max(series.sections)


@pytest.mark.parametrize("where", ["first", "last"])
@pytest.mark.parametrize("answer", [QMessageBox.No, QMessageBox.Yes], ids=["backup", "copy"])
def test_a_name_a_section_file_has_unannounced_changes_no_section(
    main_window, main_window_dialogs, monkeypatch, answer, where,
):
    """A section file given the proposed name after the series opened.

    The adjustment is refused before any section is written: every section
    file, the saved .jser, the undo history, the log and the displayed
    profile stay as they were. Asked again, a free name goes on every section.
    """
    field, series = main_window.field, main_window.series
    shown = series.current_section
    late = _late(series, where)
    assert late != shown
    suffix = "copy" if answer == QMessageBox.Yes else "backup"
    occupied = f"original ({suffix})"
    _give_file_a_profile(series, late, occupied, [87, -36])
    main_window.saveToJser(notify=False)
    saved = _saved_rows(series)
    files = _section_files(series)
    before = _maps(series, series.sections)
    cache = {n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items()}
    undos = len(field.series_states.undos)
    logs = len(series.log_set.all_logs)
    brightness, contrast = field.section.brightness, field.section.contrast
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch)

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {late} already has a profile named "{occupied}", '
        "so the adjustment was not made.",
    )
    assert proposed == ([occupied] if answer == QMessageBox.Yes else [])
    assert field.section.brightness == brightness
    assert series.bc_profile == ORIGINAL
    assert _section_files(series) == files
    assert len(field.series_states.undos) == undos
    assert len(series.log_set.all_logs) == logs
    # the series data now lists the late section's names, and only those changed
    assert series.data["sections"][late]["bc_profiles"] == series.loadSection(late).bc_profiles
    assert {n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items() if n != late} == {
        n: v for n, v in cache.items() if n != late
    }
    main_window.saveToJser(notify=False)
    assert _saved_rows(series) == saved

    # asked again, it proposes a name free on every section
    name = f"original ({suffix} 2)"
    field.setBrightness(34)
    main_window.saveAllData()

    assert proposed[1:] == ([name] if answer == QMessageBox.Yes else [])
    assert series.bc_profile == (name if answer == QMessageBox.Yes else ORIGINAL)
    assert field.section.brightness == 34
    after = _maps(series, series.sections)
    for n in series.sections:
        start = dict(before[n])
        if n == shown and answer == QMessageBox.No:
            start[ORIGINAL] = (34, contrast)
        new_value = (34, contrast) if n == shown and answer == QMessageBox.Yes else dict(before[n])[ORIGINAL]
        assert after[n] == [*start.items(), (name, new_value)], n
    assert dict(after[late])[occupied] == (87, -36)

    field, series = _reopen(main_window)
    assert _maps(series, series.sections) == after
    assert _saved(series, [late])[late] == after[late]


def test_a_name_a_file_gains_after_the_check_is_still_not_claimed(
    main_window, main_window_dialogs, monkeypatch,
):
    """The last file gains the name between the check and its write.

    That section keeps its own value. The sections written before it keep
    the new profile, the held ones too, and one Undo takes it off them all.
    """
    field, series = main_window.field, main_window.series
    late, backup = max(series.sections), "original (backup)"
    _give_file_a_profile(series, late, backup, [87, -36])
    read = Series._fileBCProfileNames

    def before_the_change(series, snum):
        return [k for k in read(series, snum) if k != backup]

    monkeypatch.setattr(Series, "_fileBCProfileNames", staticmethod(before_the_change))
    brightness = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.No

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {late} already has a profile named "{backup}", '
        "so the adjustment was not made.",
    )
    assert field.section.brightness == brightness
    # the field's held copies were refreshed as they were written, so a
    # later save keeps the profile
    assert backup in main_window.field.section.bc_profiles
    written = [n for n in series.sections if n != late]
    main_window.saveAllData()
    assert all(backup in series.loadSection(n).bc_profiles for n in written)
    assert series.loadSection(late).bc_profiles[backup] == [87, -36]
    main_window.undo()
    assert all(backup not in series.loadSection(n).bc_profiles for n in written)
    assert series.loadSection(late).bc_profiles[backup] == [87, -36]


def test_a_name_a_section_file_shows_unannounced_is_refused(
    main_window, main_window_dialogs, monkeypatch,
):
    """A profile named "original", added to the last file, is shown there as "original (2)"."""
    field, series = main_window.field, main_window.series
    late = max(series.sections)
    _give_file_a_profile(series, late, "original", [87, -36])
    files = _section_files(series)
    undos = len(field.series_states.undos)
    brightness = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, "original (2)")

    field.setBrightness(34)

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {late} already has a profile named "original (2)", '
        "so the adjustment was not made.",
    )
    assert field.section.brightness == brightness
    assert series.bc_profile == ORIGINAL
    assert _section_files(series) == files
    assert len(field.series_states.undos) == undos

    # now the series data lists it, so the name is refused before anything
    field.setBrightness(34)
    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert _section_files(series) == files


def _hold_first(main_window):
    """Show the first section and flicker back: the field holds both."""
    main_window.changeSection(FIRST)
    main_window.flickerSections()
    field = main_window.field
    assert field.b_section.n == FIRST and field.section.n != FIRST
    return field


def _names(maps):
    return {n: [k for k, v in m] for n, m in maps.items()}


@pytest.mark.parametrize("where", ["shown", "flickered", "other"])
@pytest.mark.parametrize("answer", [QMessageBox.No, QMessageBox.Yes], ids=["backup", "copy"])
def test_a_refused_name_on_a_held_section_survives_unlock_and_save(
    main_window, main_window_dialogs, monkeypatch, answer, where,
):
    """The proposed name is given to a section file the field read before.

    The field's copies of the shown and flickered-away sections are written
    on the next save. After the refusal they have the file's profile too, so
    Unlock and Save keep it, and asked again, a free name goes on every
    section beside it. A section the field does not hold is the control.
    """
    field = _hold_first(main_window)
    series = main_window.series
    snum = {"shown": field.section.n, "flickered": FIRST, "other": max(series.sections)}[where]
    suffix = "copy" if answer == QMessageBox.Yes else "backup"
    occupied = f"original ({suffix})"
    _give_file_a_profile(series, snum, occupied, [45, -9])
    main_window.saveToJser(notify=False)
    assert _saved_rows(series)[snum][PROFILES][occupied] == [45, -9]
    before = _maps(series, series.sections)
    files = _section_files(series)
    states = field.series_states

    def history():
        return (
            len(states.undos), len(states.redos), len(series.log_set.all_logs),
            dict(field.profile_adjustments), series.bc_profile,
            field.section.brightness, field.section.contrast,
        )

    start = history()
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch)

    main_window.incbr_act.trigger()

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {snum} already has a profile named "{occupied}", '
        "so the adjustment was not made.",
    )
    assert proposed == ([occupied] if answer == QMessageBox.Yes else [])
    assert _section_files(series) == files
    assert history() == start
    # the held copies, their series data and their files list the same profiles
    for held in (field.section, field.b_section):
        assert [(k, _value(v)) for k, v in held.bc_profiles.items()] == before[held.n]
        assert series.data["sections"][held.n]["bc_profiles"] == held.bc_profiles

    main_window.unlocksection_act.trigger()
    assert not field.section.align_locked
    main_window.saveToJser(notify=False)
    assert _maps(series, series.sections) == before
    assert _saved(series, [snum])[snum] == before[snum]

    # asked again, a free name goes on every section, after the file's profile
    name = f"original ({suffix} 2)"
    main_window.incbr_act.trigger()
    main_window.saveAllData()
    assert proposed[1:] == ([name] if answer == QMessageBox.Yes else [])
    assert series.bc_profile == (name if answer == QMessageBox.Yes else ORIGINAL)
    after = _maps(series, series.sections)
    assert _names(after) == {n: names + [name] for n, names in _names(before).items()}
    assert dict(after[snum])[occupied] == (45, -9)

    main_window.undo()
    main_window.saveAllData()
    undone = _maps(series, series.sections)
    assert _names(undone) == _names(before)
    assert dict(undone[snum])[occupied] == (45, -9)
    main_window.undo(redo=True)
    main_window.saveAllData()
    assert _maps(series, series.sections) == after

    field, series = _reopen(main_window)
    assert _maps(series, series.sections) == after


def test_a_refused_name_a_held_section_file_shows_survives_unlock_and_save(
    main_window, main_window_dialogs, monkeypatch,
):
    """The flickered-away section's file gains "original", shown as "original (2)"."""
    field = _hold_first(main_window)
    series = main_window.series
    _give_file_a_profile(series, FIRST, "original", [87, -36])
    before = _maps(series, series.sections)
    files = _section_files(series)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, "original (2)")

    main_window.incbr_act.trigger()

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {FIRST} already has a profile named "original (2)", '
        "so the adjustment was not made.",
    )
    assert _section_files(series) == files
    assert field.b_section.bc_profiles["original"] == [87, -36]
    # the field lists it now, so the name is refused before anything
    main_window.incbr_act.trigger()
    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert _section_files(series) == files

    main_window.unlocksection_act.trigger()
    field, series = _reopen(main_window)
    assert _maps(series, series.sections) == before


def test_a_refused_held_section_keeps_a_profile_its_file_lost(
    hidden, main_window, main_window_dialogs, monkeypatch,
):
    """The flickered-away section's file loses "only-first" and gains the proposed name.

    The held section keeps "only-first" after the file's profiles, and its
    series data lists the same, so a typed "only-first" is still refused
    rather than copied over that section's value.
    """
    field = _hold_first(main_window)
    series = main_window.series
    path = Path(series.getwdir()) / series.sections[FIRST]
    data = json.loads(path.read_bytes())
    del data[PROFILES]["only-first"]
    data[PROFILES]["original (copy)"] = [45, -9]
    path.write_text(json.dumps(data))
    files = _section_files(series)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch)

    main_window.incbr_act.trigger()

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {FIRST} already has a profile named "original (copy)", '
        "so the adjustment was not made.",
    )
    held = field.b_section.bc_profiles
    assert list(held) == [ORIGINAL, "original (backup)", "original (copy)", "only-first"]
    assert held["original (copy)"] == [45, -9] and held["only-first"] == [5, 6]
    assert series.data["sections"][FIRST]["bc_profiles"] == held

    _ask(monkeypatch, "only-first")
    for _ in range(2):
        main_window.incbr_act.trigger()
        assert main_window_dialogs.message_boxes[-1] == REFUSAL
        assert _section_files(series) == files
        assert series.data["sections"][FIRST]["bc_profiles"] == held

    # a free name goes on every section, and the held value stays
    _ask(monkeypatch, "free")
    main_window.incbr_act.trigger()
    assert series.bc_profile == "free"
    main_window.saveAllData()
    after = _maps(series, [FIRST])[FIRST]
    assert [k for k, v in after] == [ORIGINAL, "original (backup)", "original (copy)", "only-first", "free"]
    assert dict(after)["only-first"] == (5, 6)
    field, series = _reopen(main_window)
    assert _maps(series, [FIRST])[FIRST] == after


@pytest.mark.parametrize("unlocked", [False, True], ids=["saved", "unlocked-first"])
@pytest.mark.parametrize("typed", ["elsewhere", "original (2)"], ids=["name", "alias"])
@pytest.mark.parametrize("where", ["shown", "flickered", "other"])
def test_a_typed_name_a_third_section_has_keeps_a_held_files_profile(
    main_window, main_window_dialogs, monkeypatch, where, typed, unlocked,
):
    """A held section's file gains a name the series data lists on a third section.

    The typed name is refused from the series data alone, before Preserve
    Profile reads any file for the copy. The held sections get their files'
    profiles all the same, so Unlock and Save keep the file's profile, and a
    free name typed next goes on every section beside it. The refusal writes
    nothing. A section the field does not hold is the control; "unlocked-first"
    has unsaved changes before the file changes.
    """
    field = _hold_first(main_window)
    series = main_window.series
    third = max(series.sections)
    snum = {"shown": field.section.n, "flickered": FIRST, "other": third - 1}[where]
    # a profile named "original" is shown, on its section, as "original (2)"
    known = series.loadSection(third)
    known.bc_profiles["original" if typed == "original (2)" else typed] = [7, 8]
    known.save()
    if unlocked:
        main_window.unlocksection_act.trigger()
        assert series.modified
    _give_file_a_profile(series, snum, typed, [45, -9])
    if not unlocked:
        main_window.saveToJser(notify=False)
        assert _saved_rows(series)[snum][PROFILES][typed] == [45, -9]
        assert not series.modified
    before = _maps(series, series.sections)
    files = _section_files(series)
    held_numbers = {field.section.n, field.b_section.n}
    others = {
        n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items()
        if n not in held_numbers
    }
    states = field.series_states

    def history():
        return (
            len(states.undos), len(states.redos), len(series.log_set.all_logs),
            dict(field.profile_adjustments), series.bc_profile,
            field.section.brightness, field.section.contrast,
        )

    start = history()
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, typed)

    main_window.incbr_act.trigger()

    assert main_window_dialogs.message_boxes[-1] == REFUSAL
    assert _section_files(series) == files
    assert history() == start
    # the held copies, their series data and their files list the same
    # profiles; the series data of the other sections is as it was
    for held in (field.section, field.b_section):
        assert [(k, _value(v)) for k, v in held.bc_profiles.items()] == before[held.n]
        assert series.data["sections"][held.n]["bc_profiles"] == held.bc_profiles
    assert {n: series.data["sections"][n]["bc_profiles"] for n in others} == others

    main_window.unlocksection_act.trigger()
    main_window.saveToJser(notify=False)
    assert _maps(series, series.sections) == before
    assert _saved(series, [snum])[snum] == before[snum]

    # a free name typed next goes on every section, after the file's profile
    _ask(monkeypatch, "free")
    main_window.incbr_act.trigger()
    main_window.saveAllData()
    assert series.bc_profile == "free"
    after = _maps(series, series.sections)
    assert _names(after) == {n: names + ["free"] for n, names in _names(before).items()}
    assert dict(after[snum])[typed] == (45, -9)

    field, series = _reopen(main_window)
    assert _maps(series, series.sections) == after


@pytest.mark.parametrize("typed", ["   ", None], ids=["blank", "cancel"])
def test_a_blank_or_canceled_name_reads_no_section_file(
    main_window, main_window_dialogs, monkeypatch, typed,
):
    """Only a typed name that is taken has the held sections' files read."""
    field = _hold_first(main_window)
    series = main_window.series
    files = _section_files(series)
    cache = {n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items()}
    reads = []
    read = Series._fileBCProfileNames

    def spy(series, snum):
        reads.append(snum)
        return read(series, snum)

    monkeypatch.setattr(Series, "_fileBCProfileNames", staticmethod(spy))
    monkeypatch.setattr(
        QInputDialog, "getText", lambda *args, **kwargs: (typed or "", typed is not None),
    )
    boxes = len(main_window_dialogs.message_boxes)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    brightness = field.section.brightness

    main_window.incbr_act.trigger()

    assert reads == []
    expected = [REFUSAL] if typed else []
    assert main_window_dialogs.message_boxes[boxes + 1:] == expected
    assert field.section.brightness == brightness
    assert _section_files(series) == files
    assert {n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items()} == cache


# The shown section, and the section the field does not hold
SHOWN = 52
WHERE = {"shown": SHOWN, "flickered": FIRST, "other": PLAIN}
LOST = [28, -7]


@pytest.fixture
def lost(series_jser, where, kept):
    """The `where` section alone has a profile named `kept`, at LOST."""
    data = json.loads(series_jser.read_text())
    snum = WHERE[where]
    row = next(row for k, row in data.items() if k.endswith(f".{snum}"))
    row.pop("brightness", None)
    row.pop("contrast", None)
    row[PROFILES] = {ORIGINAL: [0, 0], kept: LOST}
    series_jser.write_text(json.dumps(data))
    return snum


def _lose(series, snum, name):
    """Remove a profile from a section file behind the open series' back."""
    path = Path(series.getwdir()) / series.sections[snum]
    data = json.loads(path.read_bytes())
    del data[PROFILES][name]
    path.write_text(json.dumps(data))


def _pairs(profiles):
    return [(k, _value(v)) for k, v in profiles.items()]


def _held_and_lost(main_window, snum, kept, unlock):
    """Hold the first section, save, maybe Unlock, then remove `kept` from snum's file.

    Returns the sections' profiles as the open series should keep them: a
    held section keeps the profile its file lost, after the file's own.
    """
    field = _hold_first(main_window)
    series = main_window.series
    assert field.section.n == SHOWN
    main_window.saveToJser(notify=False)
    assert _saved_rows(series)[snum][PROFILES][kept] == LOST
    if unlock:
        main_window.unlocksection_act.trigger()
        assert series.modified
    else:
        assert not series.modified
    _lose(series, snum, kept)
    expected = _maps(series, series.sections)
    if snum in (field.section.n, field.b_section.n):
        expected[snum] = [*expected[snum], (kept, tuple(LOST))]
    return field, series, expected


def _check_through_reopen(main_window, snum, kept, expected, name):
    """name went on every section after the profiles expected, through Undo, Redo and reopen."""
    series = main_window.series
    main_window.saveAllData()
    after = _maps(series, series.sections)
    assert _names(after) == {n: names + [name] for n, names in _names(expected).items()}
    # the shown section's values move with the adjustment
    for n in series.sections:
        if n != SHOWN:
            assert after[n] == [*expected[n], (name, dict(expected[n])[ORIGINAL])], n
    if name != kept:
        assert dict(after[snum]).get(kept) == dict(expected[snum]).get(kept)
    main_window.saveToJser(notify=False)
    assert _saved(series, [snum])[snum] == after[snum]

    main_window.undo()
    main_window.saveAllData()
    undone = _maps(series, series.sections)
    assert _names(undone) == _names(expected)
    assert {n: m for n, m in undone.items() if n != SHOWN} == {
        n: m for n, m in expected.items() if n != SHOWN
    }
    assert dict(undone[snum]).get(kept) == dict(expected[snum]).get(kept)
    main_window.undo(redo=True)
    main_window.saveAllData()
    assert _maps(series, series.sections) == after

    field, series = _reopen(main_window)
    assert _maps(series, series.sections) == after
    return after


@pytest.mark.parametrize("entry", ["clean", "dirty"])
@pytest.mark.parametrize("kept, typed", [("local", "local"), ("original", "original (2)")], ids=["name", "alias"])
@pytest.mark.parametrize("where", ["shown", "flickered", "other"])
def test_a_repeated_name_keeps_a_held_profile_its_file_lost(
    lost, main_window, main_window_dialogs, monkeypatch, where, kept, typed, entry,
):
    """A held section's file loses a profile, and its name is typed again and again.

    Each request is refused, with nothing written and no history, with or
    without unsaved changes. The held copies and their series data keep the
    profile, so the name stays taken. A free name typed next goes on every
    section after it, without a save first, and Save, Undo, Redo and reopen
    keep its value. The section the field does not hold is the control: its
    file is the only copy, so the profile is gone.
    """
    snum = lost
    field, series, expected = _held_and_lost(main_window, snum, kept, entry == "dirty")
    files = _section_files(series)
    held = {s.n: _pairs(s.bc_profiles) for s in (field.section, field.b_section)}
    cache = {n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items()}
    states = field.series_states

    def history():
        return (
            len(states.undos), len(states.redos), len(series.log_set.all_logs),
            dict(field.profile_adjustments), series.bc_profile, series.modified,
            field.section.brightness, field.section.contrast,
        )

    start = history()
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, typed)

    for _ in range(3):
        boxes = len(main_window_dialogs.message_boxes)
        main_window.incbr_act.trigger()
        assert main_window_dialogs.message_boxes[boxes + 1:] == [REFUSAL]
        assert _section_files(series) == files
        assert history() == start
        for section in (field.section, field.b_section):
            assert _pairs(section.bc_profiles) == held[section.n]
            assert series.data["sections"][section.n]["bc_profiles"] == section.bc_profiles
        assert {
            n: dict(d["bc_profiles"]) for n, d in series.data["sections"].items() if n not in held
        } == {n: v for n, v in cache.items() if n not in held}

    _ask(monkeypatch, "free")
    main_window.incbr_act.trigger()
    assert main_window_dialogs.message_boxes[-1][0] == "Preserve Profile"
    assert series.bc_profile == "free"
    _check_through_reopen(main_window, snum, kept, expected, "free")


@pytest.mark.parametrize("prior", ["none", "refused", "file"])
@pytest.mark.parametrize(
    "answer, kept",
    [(QMessageBox.No, "original (backup)"), (QMessageBox.Yes, "original (copy)")],
    ids=["backup", "copy"],
)
@pytest.mark.parametrize("where", ["shown", "flickered", "other"])
def test_a_proposed_name_skips_a_held_profile_its_file_lost(
    lost, main_window, main_window_dialogs, monkeypatch, where, answer, kept, prior,
):
    """The proposed backup or copy name is the one a held section's file lost.

    The proposal skips it, as it does any name the open series lists, and
    the held section keeps its value when the backup or copy is written,
    though nothing was saved first. "refused" types the name first, and
    "file" a name another section's file gained, and the name the file lost
    stays taken after either refusal. The section the field does not hold is
    the control: its file is the only copy, so the profile is gone, and once
    a file-specific refusal has read that file the name is free.
    """
    suffix = "copy" if answer == QMessageBox.Yes else "backup"
    snum = lost
    field, series, expected = _held_and_lost(main_window, snum, kept, False)
    if prior != "none":
        typed = kept if prior == "refused" else "elsewhere"
        if prior == "file":
            last = max(series.sections)
            _give_file_a_profile(series, last, typed, [7, 8])
            expected[last] = [*expected[last], (typed, (7, 8))]
        files = _section_files(series)
        main_window_dialogs.message_box_response = QMessageBox.Yes
        _ask(monkeypatch, typed)
        main_window.incbr_act.trigger()
        assert main_window_dialogs.message_boxes[-1] == (REFUSAL if prior == "refused" else (
            "New Profile",
            f'Section {last} already has a profile named "{typed}", '
            "so the adjustment was not made.",
        ))
        assert _section_files(series) == files
        assert not series.modified
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch)
    # a file-specific refusal reads every file, and no section holds that profile now
    name = kept if (where, prior) == ("other", "file") else f"original ({suffix} 2)"

    main_window.incbr_act.trigger()

    assert proposed == ([name] if answer == QMessageBox.Yes else [])
    assert series.bc_profile == (name if answer == QMessageBox.Yes else ORIGINAL)
    _check_through_reopen(main_window, snum, kept, expected, name)


def test_a_section_in_keep_keeps_the_profiles_its_file_lost(sparse, main_window):
    """Series.addBCProfile with the profiles a held copy has.

    The name may not be one of them. Written, they come after the file's own,
    with the new profile, or alone on a section without the source.
    """
    series = main_window.series
    files = _section_files(series)
    keep = {
        A: {**series.loadSection(A).bc_profiles, "held-a": [1, 2]},
        B: {**series.loadSection(B).bc_profiles, "held-b": [3, 4]},
    }

    assert series.addBCProfile("held-b", ORIGINAL, log_event=False, keep=keep) == [B]
    assert _section_files(series) == files

    assert series.addBCProfile("from-only-a", "only-a", log_event=False, keep=keep) == []
    assert _maps(series, [A, B]) == {
        A: [("only-a", (5, 6)), (ORIGINAL, (11, 12)), ("held-a", (1, 2)), ("from-only-a", (5, 6))],
        B: [(ORIGINAL, (-3, 4)), ("only-b", (7, 8)), ("held-b", (3, 4))],
    }
    assert {n: b for n, b in _section_files(series).items() if n not in (A, B)} == {
        n: b for n, b in files.items() if n not in (A, B)
    }


def test_a_section_without_the_source_is_left_as_it_is(sparse, main_window):
    """Only sections that have the source profile get the copy."""
    series = main_window.series
    added = series.addBCProfile("from-only-a", "only-a", log_event=False)

    assert added == []
    for n in series.sections:
        profiles = series.loadSection(n).bc_profiles
        assert ("from-only-a" in profiles) == (n == A), n
    assert series.loadSection(A).bc_profiles["from-only-a"] == [5, 6]


def test_cancel_changes_no_section(layout, main_window, main_window_dialogs):
    field, series = main_window.field, main_window.series
    snums = [series.current_section, A, B]
    before = _maps(series, snums)
    brightness = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.Cancel

    field.setBrightness(34)

    assert field.section.brightness == brightness
    assert _maps(series, snums) == before


def test_profile_dialog_still_deletes_a_backup_everywhere(
    main_window, main_window_dialogs, monkeypatch,
):
    """Deleting a profile in Brightness/Contrast Profiles is a deliberate edit."""
    field, series = main_window.field, main_window.series
    main_window_dialogs.message_box_response = QMessageBox.No
    field.setBrightness(34)
    main_window.saveAllData()
    backup = "original (backup)"
    snums = [series.current_section, A, B]
    backed_up = _maps(series, snums)
    assert all(backup in dict(m) for m in backed_up.values())

    def remove(dialog):
        dialog.table.removeProfile(backup)
        return (None, dialog.table.pdict), True

    monkeypatch.setattr(BCProfilesDialog, "exec", remove)
    main_window.changeBCProfiles()

    assert all(backup not in dict(m) for m in _maps(series, snums).values())
    assert series.bc_profiles == {ORIGINAL}
    main_window.undo()
    assert _maps(series, snums) == backed_up
    main_window.undo(redo=True)
    field, series = _reopen(main_window)
    assert series.bc_profiles == {ORIGINAL}
    assert field.section.brightness == 34
