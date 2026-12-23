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
(Series.fitBCProfile). The B section of a blend is drawn with a profile it has
(Section.shownBC), and the section list leaves blank a section without the
displayed profile. The refusal itself still enables Undo and the prompt to
save, with the section list open or sections blended.
"""
import errno
import json
import sys
from pathlib import Path

import pytest

from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.section import usableBCValue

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
    # and the view was drawn again with no error of its own
    assert not getattr(raised.value, "__notes__", None)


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


def _column(main_window, header):
    """The open section list's cells under header, by section number."""
    widget = main_window.field.table_manager.tables["section"][-1]
    table = widget.table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    col = headers.index(header)
    return {
        int(table.item(row, 0).text().split()[0]): table.item(row, col).text()
        for row in range(table.rowCount())
    }


def _value(series, snum, profile, header):
    pair = dict(_files(series)[snum]).get(profile)
    return "" if pair is None else str(pair[header == "Contrast"])


@pytest.mark.parametrize("header", ["Brightness", "Contrast"])
def test_a_refused_rename_with_the_section_list_open_can_be_undone_and_saved(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch, header,
):
    """With the section list open, the refusal still enables Undo and asks to
    save on close, and the list shows each section's value for the displayed
    profile, or nothing on a section without it."""
    series, field = main_window.series, main_window.field
    columns = series.getOption("section_columns")
    series.setOption(
        "section_columns", [(k, k in ("Section", header)) for k, _ in columns]
    )
    field.table_manager.newTable("section")
    main_window.saveToJser(notify=False)
    assert not series.modified and not main_window.undo_act.isEnabled()

    # the write error is raised, not a KeyError from the list
    _rename_refused_at_far(main_window, monkeypatch)
    assert series.modified and main_window.undo_act.isEnabled()
    _shows(main_window, "bright")
    cells = _column(main_window, header)
    for snum in (SHOWN, BEYOND):
        assert cells[snum] == _value(series, snum, "bright", header)
    assert cells[BEYOND] == ""

    # closing asks to save, and Cancel keeps the series open
    main_window_dialogs.save_response = "cancel"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1
    assert not series.closed and series.modified

    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, TONE)
    cells = _column(main_window, header)
    for snum in (SHOWN, BEYOND):
        assert cells[snum] == _value(series, snum, TONE, header) != ""

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, "bright")
    cells = _column(main_window, header)
    assert cells[SHOWN] == _value(series, SHOWN, "bright", header) != ""
    assert cells[BEYOND] == ""

    # paged to a section without bright, the list follows the profile shown
    main_window.changeSection(BEYOND)
    assert recorded_excepthook == []
    _shows(main_window, TONE)
    cells = _column(main_window, header)
    assert cells[BEYOND] == _value(series, BEYOND, TONE, header) != ""
    assert cells[SHOWN] == ""


def _list_with(main_window, headers):
    """Open a section list showing only these optional columns."""
    series = main_window.series
    series.setOption(
        "section_columns",
        [(k, k in headers) for k, _ in series.getOption("section_columns")],
    )
    main_window.field.table_manager.newTable("section")
    return main_window.field.table_manager.tables["section"][-1].table


def test_a_refused_rename_blanks_the_list_where_the_displayed_profile_went(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """Refused with section 150 displayed: the series still displays tone,
    which the sections the rename wrote no longer have, and the list leaves
    their Brightness and Contrast blank, as a list opened afterward does."""
    series = main_window.series
    main_window.changeSection(BEYOND)
    _list_with(main_window, ("Brightness", "Contrast"))
    _rename_refused_at_far(main_window, monkeypatch)
    assert recorded_excepthook == []
    _shows(main_window, TONE)
    assert series.modified and main_window.undo_act.isEnabled()

    for header in ("Brightness", "Contrast"):
        cells = _column(main_window, header)
        assert cells[SHOWN] == cells[SHOWN - 1] == ""
        assert cells[BEYOND] == _value(series, BEYOND, TONE, header) != ""
        main_window.field.table_manager.newTable("section")
        assert _column(main_window, header) == cells

    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    for header in ("Brightness", "Contrast"):
        assert _column(main_window, header)[SHOWN] == _value(series, SHOWN, TONE, header) != ""


@pytest.mark.parametrize("headers", [("Brightness", "Contrast"), ()])
def test_paging_across_the_split_updates_the_list_in_one_pass(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch, headers,
):
    """A page that changes the displayed profile reads each row of the list
    once and sizes its columns once; a list without the Brightness and
    Contrast columns is left alone."""
    table = _list_with(main_window, headers)
    _rename_refused_at_far(main_window, monkeypatch)
    main_window.changeSection(SHOWN - 1)
    reads, resizes = [], []
    item, resize = table.item, table.resizeColumnsToContents
    monkeypatch.setattr(table, "item", lambda r, c: reads.append((r, c)) or item(r, c))
    monkeypatch.setattr(table, "resizeColumnsToContents", lambda: resizes.append(1) or resize())

    for snum, name in ((BEYOND, TONE), (BEYOND + 1, TONE), (SHOWN, "bright")):
        reads.clear()
        resizes.clear()
        main_window.changeSection(snum)
        assert recorded_excepthook == []
        assert main_window.series.bc_profile == name
        if headers and snum != BEYOND + 1:
            assert len(reads) <= table.rowCount()
            assert len(resizes) == 1
        else:
            assert reads == [] and resizes == []
    if headers:
        for header in headers:
            assert _column(main_window, header)[SHOWN] == _value(
                main_window.series, SHOWN, "bright", header
            ) != ""
            assert _column(main_window, header)[BEYOND] == ""


def _images(main_window, tmp_path):
    """Give sections SHOWN and BEYOND real images, either side of the split."""
    from PIL import Image

    series = main_window.series
    series.src_dir = str(tmp_path)
    for snum in (SHOWN, BEYOND):
        Image.new("L", (64, 64), 80).save(series.loadSection(snum).src_fp, format="PNG")


def _drawn_with_its_own_profile(series, layer):
    """The layer's image, brightness and contrast included, is the one drawn
    with the section's only profile displayed, and differs from the image
    drawn without brightness and contrast."""
    import numpy as np

    section = layer.section
    (name, pair), = section.bc_profiles.items()
    assert tuple(pair) != (0, 0)
    mag, tform = section.mag, section.tform
    corners = [tform.map(x * mag, y * mag) for x, y in layer.base_corners]
    xs, ys = [x for x, _ in corners], [y for _, y in corners]
    window = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
    saved = series.window, series.bc_profile
    try:
        got = layer.generateImageArray((64, 64), window, bc=True)
        plain = layer.generateImageArray((64, 64), window, bc=False)
        series.bc_profile = name
        want = layer.generateImageArray((64, 64), window, bc=True)
    finally:
        series.window, series.bc_profile = saved
    assert np.array_equal(got, want)
    assert not np.array_equal(got, plain)


def _blended(main_window, a, b):
    """Both sections are drawn, each with a profile it has."""
    field = main_window.field
    assert field.blend_sections
    assert (field.section.n, field.b_section.n) == (a, b)
    assert field.section_layer.image_found and field.b_section_layer.image_found
    assert main_window.series.bc_profile in field.section.bc_profiles
    before = (main_window.series.bc_profile, str(field.b_section.bc_profiles))
    for layer in (field.section_layer, field.b_section_layer):
        _drawn_with_its_own_profile(main_window.series, layer)
    # drawing wrote no profile and left the displayed one
    assert before == (main_window.series.bc_profile, str(field.b_section.bc_profiles))


def test_a_refused_rename_while_blending_can_be_undone_and_saved(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch, tmp_path,
):
    """Blending 52 (written) over 150 (not reached) at the refusal: both are
    drawn, Undo is enabled and closing asks to save."""
    series, field = main_window.series, main_window.field
    _images(main_window, tmp_path)
    main_window.changeSection(BEYOND)
    main_window.changeSection(SHOWN)
    field.reloadImage()
    main_window.blend_act.trigger()
    _blended(main_window, SHOWN, BEYOND)
    main_window.saveToJser(notify=False)
    assert not series.modified

    _rename_refused_at_far(main_window, monkeypatch)
    assert recorded_excepthook == []
    assert series.modified and main_window.undo_act.isEnabled()
    _blended(main_window, SHOWN, BEYOND)
    _shows(main_window, "bright")
    assert list(field.b_section.bc_profiles) == [TONE]

    main_window_dialogs.save_response = "cancel"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1
    assert not series.closed


def test_redo_while_blending_draws_both_sections(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch, tmp_path,
):
    """Redo on 150 blended with 52: each layer is drawn with a profile its
    section has, and the A/B swap shows the other one, with no error."""
    series, field = main_window.series, main_window.field
    _images(main_window, tmp_path)
    field.reloadImage()
    _rename_refused_at_far(main_window, monkeypatch)
    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    main_window.changeSection(BEYOND)
    main_window.blend_act.trigger()
    _blended(main_window, BEYOND, SHOWN)
    assert recorded_excepthook == []

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _blended(main_window, BEYOND, SHOWN)
    _shows(main_window, TONE)
    assert list(field.b_section.bc_profiles) == ["bright"]

    main_window.flickerSections()
    assert recorded_excepthook == []
    _blended(main_window, SHOWN, BEYOND)
    _shows(main_window, "bright")
    # neither the drawing nor the swap wrote a profile
    assert [k for k, _ in _files(series)[SHOWN]] == ["bright"]
    assert [k for k, _ in _files(series)[BEYOND]] == [TONE]

    series = _reopen(main_window)
    assert recorded_excepthook == []
    _shows(main_window, "bright")



def test_a_refused_rename_is_marked_even_if_drawing_the_view_again_fails(
    tone_only, main_window, main_window_dialogs, monkeypatch,
):
    """The change is recorded before the view is drawn again, and the write
    error is the one raised, with a note naming the drawing failure."""
    series, field = main_window.series, main_window.field
    main_window.saveToJser(notify=False)
    assert not series.modified and not main_window.undo_act.isEnabled()
    marked = []

    def fails(*args, **kwargs):
        # already marked when the view is drawn again
        marked.append((series.modified, main_window.undo_act.isEnabled()))
        raise RuntimeError("drawing failed")

    monkeypatch.setattr(field, "generateView", fails)
    _dialog(monkeypatch, "renameProfile", ["bright"])
    with monkeypatch.context() as patch, _fault(
        patch, series.loadSection(FAR).filepath, when="before"
    ) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error
    assert any("drawing failed" in note for note in raised.value.__notes__)
    assert marked == [(True, True)]
    assert series.modified and main_window.undo_act.isEnabled()
    main_window_dialogs.save_response = "cancel"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1


## The rename replaced section FAR's file, but the read-back that confirms it
## failed: Section.save put back the series data's names, so FAR is not in the
## undo step and the series data says it still has tone while its file has
## bright. Undo and Redo then picked the displayed profile from the series
## data, and Redo on FAR displayed tone over a section with only bright
## (KeyError). Each series Undo and Redo reads such a file again, and the
## field fits the displayed profile to the section it reads.

def _read_back_fails(main_window, monkeypatch, problem):
    """Rename tone to bright; FAR's file is replaced, and reading it back is
    refused while the save checks it ("recovers": the lock clears)."""
    series = main_window.series
    _dialog(monkeypatch, "renameProfile", ["bright"])
    refusals, error = {
        "locked": (9, None),
        "io": (2, OSError(errno.EIO, "Input/output error")),
        "recovers": (2, None),
    }[problem]
    with monkeypatch.context() as patch, _fault(
        patch, series.loadSection(FAR).filepath, when="after",
        refusals=refusals, read_error=error,
    ) as fault:
        with pytest.raises(OSError) as raised:
            main_window.changeBCProfiles()
    assert raised.value is fault.error
    assert dict(_files(series)[FAR]).keys() == {"bright"}
    confirmed = problem == "recovers"
    assert ("bright" in series.data["sections"][FAR]["bc_profiles"]) is confirmed


def _list_matches_files(main_window):
    """Each section's cells hold its file's values for the displayed
    profile, or nothing on a section without it."""
    series = main_window.series
    for header in ("Brightness", "Contrast"):
        cells = _column(main_window, header)
        for snum in (SHOWN, FAR, BEYOND):
            assert cells[snum] == _value(series, snum, series.bc_profile, header), (header, snum)


@pytest.mark.parametrize("problem", ["locked", "io", "recovers", "unreadable at replay"])
def test_redo_after_a_rename_whose_read_back_failed(
    tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch, problem,
):
    series = main_window.series
    _list_with(main_window, ("Brightness", "Contrast"))
    _read_back_fails(main_window, monkeypatch, "locked" if problem.endswith("replay") else problem)
    if problem.endswith("replay"):
        # the file still cannot be read when Undo and Redo look at it again;
        # the field reads it when it displays it
        real = Series._fileBCProfileNames

        def unreadable(s, snum):
            if snum == FAR:
                raise PermissionError(errno.EACCES, "Permission denied")
            return real(s, snum)

        monkeypatch.setattr(Series, "_fileBCProfileNames", staticmethod(unreadable))
    replay = not problem.endswith("replay")

    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, TONE)
    if replay:
        _list_matches_files(main_window)

    main_window.changeSection(FAR)
    assert recorded_excepthook == []
    _shows(main_window, TONE if problem == "recovers" else "bright")
    if replay:
        _list_matches_files(main_window)

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, "bright")
    _list_matches_files(main_window)

    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, TONE if problem == "recovers" else "bright")
    _list_matches_files(main_window)
    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, "bright")
    for snum in (SHOWN, BEYOND):
        main_window.changeSection(snum)
        assert recorded_excepthook == []
        _shows(main_window, "bright" if snum == SHOWN else TONE)
        _list_matches_files(main_window)


def test_redo_reads_again_a_file_undo_could_not_read(
    tone_only, main_window, recorded_excepthook, monkeypatch,
):
    """FAR, off screen, is still unreadable when Undo reads it again and
    readable by Redo: Redo reads it, and the list shows its file's values."""
    series, field = main_window.series, main_window.field
    _list_with(main_window, ("Brightness", "Contrast"))
    _read_back_fails(main_window, monkeypatch, "locked")
    real = Series._fileBCProfileNames
    refused = []

    def unreadable(s, snum):
        if snum == FAR:
            refused.append(snum)
            raise PermissionError(errno.EACCES, "Permission denied")
        return real(s, snum)

    with monkeypatch.context() as patch:
        patch.setattr(Series, "_fileBCProfileNames", staticmethod(unreadable))
        main_window.undo_act.trigger()
    assert refused and recorded_excepthook == []
    assert FAR not in (field.section.n, getattr(field.b_section, "n", None))

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    _shows(main_window, "bright")
    _list_matches_files(main_window)


## A section file can hold a profile value other than a pair, a number or
## null; Undo and Redo keep it as stored (test_bc_undo_keeps_later_edits).
## Reading the displayed or the B section back after an edit compared every
## value as a pair and raised TypeError: a successful edit left Undo off and
## closed without a save prompt, and after a refused rename Undo left Redo
## off. Values are compared as Undo compares them.

ODD = "unused"


@pytest.fixture(
    params=[(SHOWN, 17), (SHOWN, None), (BEYOND, 17), (BEYOND, None)],
    ids=["A number", "A null", "B number", "B null"],
)
def odd(request, series_jser):
    """One section's file has a profile whose value is not a pair: the
    displayed section (A) or BEYOND, held as the B section."""
    request.getfixturevalue("profiles")
    snum, value = request.param
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(f".{snum}"):
            row[PROFILES][ODD] = value
    series_jser.write_text(json.dumps(data))
    return request.param


def _stored(series, snum):
    """A section file's profiles, as stored."""
    with open(series.presentSection(snum), "rb") as f:
        return json.loads(f.read())[PROFILES]


def _hold_beyond(main_window):
    """Page to BEYOND and back, so BEYOND is the B section."""
    main_window.changeSection(BEYOND)
    main_window.changeSection(SHOWN)
    assert main_window.field.b_section.n == BEYOND


def _odd_kept(main_window, odd):
    """The series displays a profile with its file's values, and the odd value
    is still in the file and the series data as stored."""
    series, section = main_window.series, main_window.field.section
    pair = _stored(series, section.n)[series.bc_profile]
    assert [section.brightness, section.contrast] == list(pair)
    palette = [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]
    assert palette == [str(v) for v in pair]
    snum, value = odd
    assert _stored(series, snum)[ODD] == value
    assert series.data["sections"][snum]["bc_profiles"][ODD] == value


def _renamed(main_window, name):
    """The displayed section has name, its file's profiles in order, and the
    series still displays the default profile every section has."""
    series, section = main_window.series, main_window.field.section
    assert series.bc_profile == ORIGINAL
    assert list(section.bc_profiles) == list(_stored(series, section.n))
    assert name in section.bc_profiles


def test_an_edit_with_an_odd_value_on_a_held_section_asks_to_save(
    odd, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    series = main_window.series
    _hold_beyond(main_window)
    main_window.saveToJser(notify=False)
    assert not series.modified and not main_window.undo_act.isEnabled()

    _dialog(monkeypatch, "renameProfile", ["bright"])
    main_window.bcprofiles_act.trigger()
    assert recorded_excepthook == []
    assert series.modified and main_window.undo_act.isEnabled()
    _renamed(main_window, "bright")
    _odd_kept(main_window, odd)

    main_window_dialogs.save_response = "cancel"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1
    assert not series.closed and series.modified

    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    assert main_window.redo_act.isEnabled()
    _renamed(main_window, TONE)
    _odd_kept(main_window, odd)

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    assert main_window.undo_act.isEnabled()
    _renamed(main_window, "bright")
    _odd_kept(main_window, odd)


def test_a_refused_rename_with_an_odd_value_on_a_held_section_can_be_undone_and_redone(
    odd, main_window, recorded_excepthook, monkeypatch,
):
    series = main_window.series
    _hold_beyond(main_window)
    _rename_refused_at_far(main_window, monkeypatch)
    assert series.modified and main_window.undo_act.isEnabled()

    main_window.undo_act.trigger()
    assert recorded_excepthook == []
    assert main_window.redo_act.isEnabled()
    _renamed(main_window, TONE)
    _odd_kept(main_window, odd)

    main_window.redo_act.trigger()
    assert recorded_excepthook == []
    assert main_window.undo_act.isEnabled()
    _renamed(main_window, "bright")
    _odd_kept(main_window, odd)


## A file may hold a profile whose value is not a (brightness, contrast) pair
## of numbers (docs/JSER_FORMAT.md asks for one), and the app keeps it as it
## is. When the sections share no profile, the fallback picked one by name
## only, so such a profile could be displayed even when the section had a
## pair: Redo then raised in the palette after the sections and the undo
## history had moved, and before the series was marked modified, and Close
## after a Save just before Redo discarded the redone edit without asking. The
## fallback now picks a profile whose value can be drawn, and the series is
## marked modified as soon as the step has moved.

EXTRA_VALUES = {
    "number": 17, "null": None, "text": "17", "nested": [[0], [1]], "pair": [7, 2],
    # pairs of numbers past the palette's -100 to 100: one too large for a
    # float, one the slider overflowed on, one just past the bound
    "huge": [10**309, 0], "large": [10**17, 0], "over": [0, -101],
    # the bound itself is a pair that can be drawn
    "bound": [100, -100],
}
USABLE = ("pair", "bound")


@pytest.fixture(
    params=[
        (where, name, kind)
        for where in ("B", "every")
        for name in ("backup", "unused")
        for kind in EXTRA_VALUES
    ],
    ids=lambda p: "-".join(p),
)
def extra(request, tone_only, series_jser):
    """tone_only, and one more profile, never displayed, on BEYOND or on every
    section: named to sort before tone (backup) or after it (unused)."""
    where, name, kind = request.param
    value = EXTRA_VALUES[kind]
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            continue
        if where == "every" or key.endswith(f".{BEYOND}"):
            row[PROFILES][name] = value
    series_jser.write_text(json.dumps(data))
    return where, name, value


def _jser_profiles(path, snum):
    """A section's profiles as a saved .jser holds them."""
    return json.loads(Path(path).read_text())["sections"][snum][PROFILES]


def test_redo_after_a_save_on_a_split_series_with_an_extra_profile_asks_to_save(
    extra, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """The rename of tone, refused at FAR, splits it: before FAR bright, from
    FAR on tone. Undo, page to BEYOND, Save, Redo, then Close: the redone
    rename is drawn with a pair BEYOND has, the save prompt appears, and the
    saved series has it."""
    where, name, value = extra
    series, field = main_window.series, main_window.field
    _rename_refused_at_far(main_window, monkeypatch)
    _pick(main_window, "bright")
    main_window.undo_act.trigger()
    main_window.changeSection(BEYOND)
    main_window.saveToJser(notify=False)
    assert recorded_excepthook == []
    assert not series.modified and main_window.redo_act.isEnabled()
    assert set(_stored(series, SHOWN)) == ({TONE, name} if where == "every" else {TONE})

    main_window.redo_act.trigger()
    # what Redo left, checked after Close so a failure shows what was lost
    errors = list(recorded_excepthook)
    marked = (series.modified, main_window.undo_act.isEnabled())
    on_shown = set(_stored(series, SHOWN))
    # a pair is displayed: the extra one only when it is a pair and sorts first
    # (BEYOND) or is the one every section has (every); else tone
    usable = value in [EXTRA_VALUES[kind] for kind in USABLE]
    if usable and (where == "every" or name < TONE):
        shown = name
    else:
        shown = TONE
    displayed = series.bc_profile
    pair = _stored(series, BEYOND).get(displayed)
    palette = [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]
    kept = _stored(series, BEYOND)[name]

    jser = series.jser_fp
    main_window_dialogs.save_response = "yes"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1
    assert series.closed
    assert "bright" in _jser_profiles(jser, SHOWN)
    assert TONE not in _jser_profiles(jser, SHOWN)
    assert _jser_profiles(jser, BEYOND)[name] == value

    assert errors == []
    assert marked == (True, True)
    assert on_shown == ({"bright", name} if where == "every" else {"bright"})
    assert displayed == shown
    assert palette == [str(v) for v in pair]
    assert kept == value

    # open it again: the redone rename is there, and each section draws
    main_window.openSeries(jser_fp=jser, query_prev=False)
    assert recorded_excepthook == []
    series = main_window.series
    series.presentAllSections()
    assert "bright" in _stored(series, SHOWN) and TONE not in _stored(series, SHOWN)
    for snum in (SHOWN, BEYOND):
        main_window.changeSection(snum)
        assert recorded_excepthook == []
        section = main_window.field.section
        assert usable or series.bc_profile != name
        assert [section.brightness, section.contrast] == list(
            _stored(series, snum)[series.bc_profile]
        )


@pytest.mark.parametrize("fails", ["profile", "palette", "view"])
def test_a_redo_is_marked_even_if_drawing_it_fails(
    fails, tone_only, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """A redo that has moved the sections and the history is marked modified
    and turns Undo on before the palette or the view is drawn: a failure there
    no longer lets Close skip the save prompt."""
    series, field = main_window.series, main_window.field
    _dialog(monkeypatch, "renameProfile", ["bright"])
    main_window.changeBCProfiles()
    main_window.undo_act.trigger()
    main_window.saveToJser(notify=False)
    assert not series.modified and main_window.redo_act.isEnabled()
    marked = []

    def broken(*args, **kwargs):
        marked.append((series.modified, main_window.undo_act.isEnabled()))
        raise RuntimeError("drawing failed")

    with monkeypatch.context() as patch:
        if fails == "profile":
            patch.setattr(series, "fitBCProfile", broken)
        elif fails == "palette":
            patch.setattr(main_window.mouse_palette, "updateBC", broken)
        else:
            patch.setattr(field, "generateView", broken)
        main_window.redo_act.trigger()
    after = (series.modified, main_window.undo_act.isEnabled())

    jser = series.jser_fp
    main_window_dialogs.save_response = "yes"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1 and series.closed
    assert list(_jser_profiles(jser, SHOWN)) == ["bright"]
    assert recorded_excepthook == [("RuntimeError", "drawing failed")]
    assert marked[:1] == [(True, True)]
    assert after == (True, True)


## A profile can be a pair on one section and malformed on another. Picked
## automatically where it is a pair, it was kept by name on the other one: the
## section list raised during Redo, and paging there after reopening raised in
## the palette, though that section has a pair under another name.

MIXED = "spare"


@pytest.fixture
def mixed(tone_only, series_jser):
    """tone_only, and spare: a pair on BEYOND, a number on SHOWN."""
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(f".{BEYOND}"):
            row[PROFILES][MIXED] = [5, 0]
        elif key.endswith(f".{SHOWN}"):
            row[PROFILES][MIXED] = 17
    series_jser.write_text(json.dumps(data))


def _palette(main_window):
    return [button.text() for button, _ in main_window.mouse_palette.bc_widgets[:2]]


def _draws_a_pair(main_window, snum, profile):
    """Paged to snum, the section displays profile with its stored pair."""
    main_window.changeSection(snum)
    series, section = main_window.series, main_window.field.section
    pair = _stored(series, snum)[profile]
    assert series.bc_profile == profile
    assert [section.brightness, section.contrast] == list(pair)
    assert _palette(main_window) == [str(v) for v in pair]


@pytest.mark.parametrize("listed", [True, False], ids=["list", "no-list"])
def test_a_profile_malformed_on_another_section_is_not_displayed_there(
    listed, mixed, main_window, main_window_dialogs, recorded_excepthook, monkeypatch,
):
    """The rename of tone, refused at FAR, leaves SHOWN with bright and spare:
    17, and BEYOND with tone and spare: [5, 0]. Undo, page to BEYOND, Save,
    Redo: BEYOND displays spare, its first pair by name, and SHOWN displays
    bright, the one pair it has, in the list, when paged to, and after Close
    and reopening. The files keep spare as it was."""
    series = main_window.series
    if listed:
        _list_with(main_window, ("Brightness", "Contrast"))
    _rename_refused_at_far(main_window, monkeypatch)
    assert recorded_excepthook == []
    assert series.bc_profile == "bright"
    main_window.undo_act.trigger()
    main_window.changeSection(BEYOND)
    main_window.saveToJser(notify=False)
    assert recorded_excepthook == []
    assert not series.modified and main_window.redo_act.isEnabled()

    main_window.redo_act.trigger()
    errors = list(recorded_excepthook)
    marked = (series.modified, main_window.undo_act.isEnabled())
    displayed = series.bc_profile
    cells = (
        [_column(main_window, h) for h in ("Brightness", "Contrast")]
        if listed else None
    )
    on_shown = _stored(series, SHOWN)

    jser = series.jser_fp
    main_window_dialogs.save_response = "yes"
    main_window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1 and series.closed
    assert _jser_profiles(jser, SHOWN) == {"bright": [2, -12], MIXED: 17}
    assert _jser_profiles(jser, BEYOND)[MIXED] == [5, 0]

    assert errors == []
    assert marked == (True, True)
    assert displayed == MIXED
    assert on_shown[MIXED] == 17 and "bright" in on_shown
    if listed:
        brightness, contrast = cells
        assert (brightness[SHOWN], contrast[SHOWN]) == ("", "")
        assert (brightness[BEYOND], contrast[BEYOND]) == ("5", "0")

    # open it again, then page to each section: each draws a pair it has
    main_window.openSeries(jser_fp=jser, query_prev=False)
    series = main_window.series
    series.presentAllSections()
    if listed:
        _list_with(main_window, ("Brightness", "Contrast"))
    assert recorded_excepthook == []
    _draws_a_pair(main_window, SHOWN, "bright")
    if listed:
        assert _column(main_window, "Brightness")[SHOWN] == "2"
        assert _column(main_window, "Contrast")[BEYOND] == ""
    _draws_a_pair(main_window, BEYOND, MIXED)
    if listed:
        assert _column(main_window, "Contrast")[BEYOND] == "0"
        assert _column(main_window, "Brightness")[SHOWN] == ""
    assert recorded_excepthook == []
    assert _stored(series, SHOWN)[MIXED] == 17
    assert _stored(series, BEYOND)[MIXED] == [5, 0]


@pytest.mark.parametrize(
    "value, usable",
    [
        ([0, 0], True), ((3, -4), True), ([100, -100], True), ([-100, 100], True),
        ([0.5, -2.5], True),
        ([101, 0], False), ([0, -101], False), ([100.5, 0], False),
        ([10**17, 0], False), ([10**309, 0], False), ([0, -10**309], False),
        ([float("nan"), 0], False), ([0, float("inf")], False),
        ([True, 0], False), (["1", 0], False), ([None, 0], False),
        ([0], False), ([0, 0, 0], False), ([], False), ([[0], [1]], False),
        (17, False), (None, False), ("00", False), ({"b": 0, "c": 0}, False),
    ],
)
def test_a_usable_value_is_a_pair_of_numbers_the_palette_can_set(value, usable):
    """usableBCValue compares without converting, so an int too large for a
    float is refused rather than raising."""
    assert usableBCValue(value) is usable
