"""Undo or Redo never displays a brightness/contrast profile a section lacks.

A profile rename refused part way leaves the new name on the sections already
written only. The status bar on one of them still offers that name, and
picking it before Undo had the Redo step restore it as the displayed profile.
Paged to a section the rename never reached, Redo then raised KeyError: the
section has no profile of that name.

Undo and Redo now point the series at a profile every section has, the way a
failed profile edit and opening a series already do (Series._repointBCProfile):
the default profile, or the first one every section has.
"""
import sys

import pytest

from test_section_read_back_lock import (
    FAR, ORIGINAL, SHOWN, TONE, _dialog, _displays, _fault, _files, _saved,
)
from test_section_read_back_lock import profiles  # noqa: F401  (fixture)

# every section has default and tone
pytestmark = pytest.mark.usefixtures("profiles")

# a section past the one the rename was refused at, which keeps tone
BEYOND = 150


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

    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    series = main_window.series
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

    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    series = main_window.series
    assert _saved(series) == files
    _displays(main_window, "bright")
