"""Undo, Redo and paging display a brightness/contrast profile the section has.

A profile rename refused part way leaves the new name on the sections already
written only. The status bar on one of them still offers that name, and
picking it before Undo had the Redo step restore it as the displayed profile.
Paged to a section the rename never reached, Redo then raised KeyError: the
section has no profile of that name.

After a series Undo or Redo the series displays a profile every section has
when there is one, the way a failed profile edit and opening a series already
do (Series._repointBCProfile): the profile restored if every section has it,
else the default profile, else the first one every section has. When the
sections share none (the rename split the only profile they shared), the
series displays one the displayed section has, from the refusal on, and
paging to a section that lacks it moves to one that section has
(Series.fitBCProfile).
"""
import json
import sys

import pytest

from test_section_read_back_lock import (
    FAR, ORIGINAL, PROFILES, SHOWN, TONE, _dialog, _displays, _fault, _files,
    _pairs, _saved,
)
from test_section_read_back_lock import profiles  # noqa: F401  (fixture)

# every section has default and tone
pytestmark = pytest.mark.usefixtures("profiles")

# a section past the one the rename was refused at, which keeps tone
BEYOND = 150


@pytest.fixture
def tone_only(request, series_jser):
    """Every section has tone and no other profile, and the series displays it:
    a valid series with no default profile (docs/JSER_FORMAT.md asks only
    that every section has the displayed one)."""
    request.getfixturevalue("profiles")  # default and tone first
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            row["current_brightness_contrast_profile"] = TONE
        else:
            del row[PROFILES][ORIGINAL]
    series_jser.write_text(json.dumps(data))


def _reopen(main_window):
    """Save, open the saved series again, and fill the working files the
    hybrid store leaves as stubs so the test reads them as sections (_files
    parses each working file)."""
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    main_window.series.presentAllSections()
    return main_window.series


def _shows(main_window, profile):
    """The series displays profile, the displayed section has it with its
    file's values, and the palette and status bar show it. The B section is
    not checked: when the sections share no profile it may lack this one, and
    it is read again when paged to."""
    series, field = main_window.series, main_window.field
    assert series.bc_profile == profile
    values = dict(_files(series)[field.section.n])[profile]
    assert _pairs(field.section.bc_profiles) == _files(series)[field.section.n]
    assert (field.section.brightness, field.section.contrast) == values
    palette = [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]
    assert palette == [str(v) for v in values]
    # the status bar is written again on the next mouse move (paintEvent)
    field.updateStatusBar()
    assert field.status_list[2] == f"B/C Profile: {profile}"


@pytest.fixture
def recorded_excepthook(monkeypatch):
    """Record what customExcepthook would report, without its modal dialog,
    which offscreen Qt never dismisses (test_alignment_menu_after_import)."""
    seen = []
    monkeypatch.setattr(
        sys, "excepthook", lambda exctype, value, tb: seen.append(
            (exctype.__name__, str(value))
        )
    )
    return seen


def _pick(main_window, name):
    """Pick a profile from the status bar menu, as a user does."""
    menu = main_window.quickSwitchBCProfile()
    next(a for a in menu.actions() if a.text() == name).trigger()
    menu.close()


def _rename_refused_at_far(main_window, monkeypatch):
    """Rename tone to bright; the write of section FAR is refused."""
    series = main_window.series
    _dialog(monkeypatch, "renameProfile", ["bright"])
    with monkeypatch.context() as patch, _fault(
        patch, series.loadSection(FAR).filepath, when="before"
    ) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error


def test_redo_on_a_section_without_the_picked_profile(
    main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    _rename_refused_at_far(main_window, monkeypatch)
    files = _files(series)
    assert "bright" in dict(files[SHOWN]) and "bright" not in dict(files[BEYOND])

    # the status bar on section 52 offers bright, which only part has
    _pick(main_window, "bright")
    _displays(main_window, "bright")

    main_window.undo_act.trigger()
    _displays(main_window, TONE)
    main_window.changeSection(BEYOND)
    main_window.redo_act.trigger()
    assert recorded_excepthook == []

    # Redo gives back the partial rename, and the series displays the
    # profile every section has instead of one section 150 lacks
    assert _files(series) == files
    _displays(main_window, ORIGINAL)
    # Undo again puts tone back everywhere, and Redo again falls back again
    main_window.undo_act.trigger()
    _displays(main_window, TONE)
    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _displays(main_window, ORIGINAL)
    for snum in (SHOWN, FAR, BEYOND):
        main_window.changeSection(snum)
        _displays(main_window, ORIGINAL)

    series = _reopen(main_window)
    assert _saved(series) == files
    _displays(main_window, ORIGINAL)
    main_window.changeSection(BEYOND)
    _displays(main_window, ORIGINAL)


def test_redo_keeps_a_picked_profile_every_section_has(
    main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """The control: the full rename, so Redo restores the picked profile."""
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    _dialog(monkeypatch, "renameProfile", ["bright"])
    main_window.changeBCProfiles()
    files = _files(series)
    assert all("bright" in dict(p) for p in files.values())

    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    _displays(main_window, TONE)
    main_window.changeSection(BEYOND)
    main_window.redo_act.trigger()

    assert recorded_excepthook == []
    assert _files(series) == files
    _displays(main_window, "bright")

    series = _reopen(main_window)
    assert _saved(series) == files
    _displays(main_window, "bright")


def test_redo_on_the_section_with_the_picked_profile_keeps_a_shared_one(
    main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """Redo on section 52, which has bright, still displays the profile every
    section has: displaying bright there would raise on the next page to a
    section the rename never reached."""
    series, field = main_window.series, main_window.field
    field.changeBCProfile(TONE)
    _rename_refused_at_far(main_window, monkeypatch)
    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    _displays(main_window, TONE)

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    assert field.section.n == SHOWN
    _displays(main_window, ORIGINAL)
    main_window.changeSection(BEYOND)
    assert recorded_excepthook == []
    _displays(main_window, ORIGINAL)


def test_redo_when_the_sections_share_no_profile(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """The rename refused at 100 splits tone, the only profile: the sections
    before 100 have bright, the rest tone. Each section displays its own."""
    series, field = main_window.series, main_window.field
    _shows(main_window, TONE)
    _rename_refused_at_far(main_window, monkeypatch)
    files = _files(series)
    assert [k for k, _ in files[SHOWN]] == ["bright"]
    assert [k for k, _ in files[BEYOND]] == [TONE]
    # section 52 was written: it shows the only profile it has now
    _shows(main_window, "bright")

    _pick(main_window, "bright")
    _shows(main_window, "bright")
    main_window.undo_act.trigger()
    _shows(main_window, TONE)
    main_window.changeSection(BEYOND)
    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    assert _files(series) == files
    _shows(main_window, TONE)

    # back to 52 (the B section) and on to 51 (read from its file)
    for snum, name in ((SHOWN, "bright"), (SHOWN - 1, "bright"), (BEYOND, TONE)):
        main_window.changeSection(snum)
        assert recorded_excepthook == []
        assert field.section.n == snum
        _shows(main_window, name)

    series = _reopen(main_window)
    assert recorded_excepthook == []
    assert _saved(series) == files
    assert field.section.n == BEYOND
    _shows(main_window, TONE)
    main_window.changeSection(SHOWN)
    assert recorded_excepthook == []
    _shows(main_window, "bright")


def test_redo_on_a_split_series_keeps_a_profile_the_section_has(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """The same split, Redo on section 52: bright, which 52 has, stays."""
    series, field = main_window.series, main_window.field
    _rename_refused_at_far(main_window, monkeypatch)
    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    _shows(main_window, TONE)

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, "bright")
    main_window.changeSection(BEYOND)
    assert recorded_excepthook == []
    _shows(main_window, TONE)
