"""The vesicle map in a later session: M opens the one this person chose before.

The choice is in the settings of the person's account, not in the series file.
Sections can change between two sessions, and a saved series opens with new
file numbers, so the map's images are known again by name and pixel size.
"""
# ruff: noqa: F811  (a test takes the imported fixtures by name)
import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes.series import VESICLE_MAP_KEY
from tests.test_side_view import made_up, series_jser  # noqa: F401  (fixtures)
from tests.test_vesicle_map import maps  # noqa: F401  (fixture)
from tests.test_vesicle_map_images import (  # noqa: F401  (fixture)
    WINDOW, calibrate, insert, refused, stack,
)

pytestmark = pytest.mark.gui


@pytest.fixture
def later(stack, series_jser, tmp_path):
    """Save, open another series, then this one again as a later session does."""
    window = stack.window
    other = tmp_path / "other" / "OTHER.jser"
    other.parent.mkdir()
    shutil.copy(series_jser, other)

    def reopen(section=5, save=True):
        if save:
            window.saveToJser()
        window.series.modified = False
        window.openSeries(jser_fp=str(other))
        window.openSeries(jser_fp=str(series_jser), query_prev=False)
        assert window.series.jser_fp == str(series_jser)
        stack.field.hide_image, stack.field.hide_trace_layer = False, True
        window.changeSection(section)
        assert stack.view.map is None and stack.color() == 0 and stack.label() == ""
        assert not window.vesiclemap_act.isChecked()

    return reopen


def press_m(maps):
    maps.window.activateWindow()  # the progress window of a save was the active one
    QApplication.processEvents()
    QTest.keyClick(maps.window, Qt.Key_M)
    assert not maps.errors


def kept(maps):
    series = maps.window.series
    return series._settingsStore().value(series.code, VESICLE_MAP_KEY, str)


def test_m_opens_the_map_of_the_session_before(stack, later):
    before = stack.color()
    later()
    press_m(stack)
    assert stack.color() == before > 50 and not stack.told
    assert stack.window.vesiclemap_act.isChecked() and "No color" not in stack.label()
    press_m(stack)
    assert stack.color() == 0
    press_m(stack)
    assert stack.color() == before


def test_the_choice_is_not_in_the_series(stack, series_jser):
    series = stack.window.series
    assert not series.modified and str(stack.fp) in kept(stack)
    stack.window.saveToJser()
    assert b"ves.zarr" not in series_jser.read_bytes()
    assert VESICLE_MAP_KEY.encode() not in series_jser.read_bytes()


def test_the_map_chosen_last_is_the_one_that_opens(stack, later):
    low = stack.make(name="low", change=lambda prob: prob.__setitem__(slice(None), 120), place={"window": WINDOW})
    stack.choose(low)
    faint = stack.color()
    stack.choose(stack.folder / "ves.zarr.place.json")  # the zip's place file
    strong = stack.color()
    (stack.folder / "none.zip").write_bytes(b"")
    stack.choose(stack.folder / "none.zip")  # refused: it changes nothing
    assert stack.told.pop() and 0 < faint < strong
    later()
    press_m(stack)
    assert stack.color() == strong


@pytest.mark.parametrize("save", [True, False])
def test_a_section_inserted_after_the_choice_has_no_color_later(stack, later, gui_dialogs, save):
    insert(stack, gui_dialogs, 5)
    later(section=6, save=save)
    press_m(stack)
    if not save:  # the sections are as they were
        assert stack.color() > 50
        return
    assert stack.field.section.src == "s5.png" and refused(stack, 6)
    stack.window.changeSection(3)
    assert stack.color() > 50
    # until the map is chosen for them as they are now, and that is remembered
    stack.window.changeSection(6)
    stack.choose(stack.fp)
    assert stack.color() > 50
    later(section=6)
    press_m(stack)
    assert stack.color() > 50


@pytest.mark.parametrize("name", ["", "same.png"])
def test_sections_that_share_an_image_name_have_no_color_later(stack, later, gui_dialogs, name):
    series = stack.window.series
    stack.window.setImageNames(series, {n: name if n > 3 else f"s{n}.png" for n in stack.numbers})
    stack.choose(stack.fp)
    assert stack.color() > 50
    insert(stack, gui_dialogs, 5)
    later(section=6)
    press_m(stack)
    assert refused(stack, 6)
    stack.window.changeSection(3)
    assert stack.color() > 50


@pytest.mark.parametrize("name", ["", "no-image"])
def test_a_new_section_with_no_image_is_not_the_old_one(stack, later, gui_dialogs, name):
    window = stack.window

    def rename():
        window.setImageNames(window.series, {
            n: name if n == 5 else window.series.data["sections"][n]["src"] for n in window.series.sections
        })

    rename()
    stack.choose(stack.fp)
    assert stack.color() > 50
    insert(stack, gui_dialogs, 5)
    rename()  # the new one has no image too
    later()
    press_m(stack)
    assert refused(stack, 5)


def test_the_map_fits_when_the_file_numbers_are_not_the_section_numbers(stack, gui_dialogs):
    insert(stack, gui_dialogs, 5)
    stack.window.changeSection(6)
    stack.choose(stack.fp)
    before = stack.color()
    stack.field.createField(stack.window.series)  # opened from its working files
    stack.field.hide_image, stack.field.hide_trace_layer = False, True
    press_m(stack)
    assert stack.color() == before > 50


def test_a_calibration_between_two_sessions_takes_the_color_off(stack, later, monkeypatch):
    calibrate(stack, monkeypatch, 0.04)
    later()
    press_m(stack)
    assert refused(stack, 5)
    calibrate(stack, monkeypatch, 0.02)
    assert stack.color() > 50


def test_a_change_after_the_map_opens_again_is_seen(stack, later, gui_dialogs):
    later()
    press_m(stack)
    assert stack.color() > 50
    insert(stack, gui_dialogs, 5)
    assert refused(stack, 6)


def test_a_section_that_another_program_changed_between_sessions_has_no_color(stack, later):
    later()
    series = stack.window.series
    series.loadSection(3)  # with the store on, its working file is filled only now
    fp = Path(series.getwdir()) / series.sections[3]
    fp.write_text(json.dumps({**json.loads(fp.read_text()), "mag": 0.04}))
    press_m(stack)
    assert stack.color() > 50
    stack.window.changeSection(3)
    assert refused(stack, 3)


@pytest.mark.parametrize("gone", ["map", "folder", "place file"])
def test_a_map_that_is_away_says_where_it_was(stack, later, gone):
    drive, away = stack.folder / "drive", stack.folder / "away"
    drive.mkdir()
    place = drive / "ves.zarr.place.json"
    shutil.move(stack.folder / place.name, place)
    fp = shutil.move(stack.fp, drive / stack.fp.name)
    stack.choose(fp)
    later()
    moved = {"map": fp, "folder": drive, "place file": place}[gone]
    shutil.move(moved, away)
    press_m(stack)
    told, = stack.told
    assert str(fp) in told and "View > Vesicle map > Choose map..." in told
    assert ("connect the drive" in told) == (gone != "place file")
    assert ("ves.zarr.place.json" in told) == (gone == "place file")
    assert stack.view.map is None and stack.label() == ""
    assert not stack.window.vesiclemap_act.isChecked()
    shutil.move(away, moved)  # the drive is back
    press_m(stack)
    assert stack.color() > 50 and len(stack.told) == 1


@pytest.mark.parametrize("code", ["", "OTHER"])
def test_a_map_is_remembered_for_its_series_code_only(stack, later, code):
    stack.window.series.code = code
    assert stack.window.series.rememberedVesicleMap() is None
    press_m(stack)
    press_m(stack)
    assert stack.color() > 50  # the map that is open stays
    stack.choose(stack.fp)
    assert (stack.window.series.rememberedVesicleMap() is None) == (code == "")
    assert not stack.told


@pytest.mark.parametrize("damaged", [
    "", "{", "[]", "null", "7", '{"map": "x"}', '{"images": {}}', '{"map": "x", "images": []}',
    '{"map": "x", "images": {"5": 1}}', '{"map": "x", "images": {"5": ["s5.png"]}}',
    '{"map": "x", "images": {"five": ["s5.png", 0.02]}}',
])
def test_a_damaged_setting_is_no_map(stack, later, damaged):
    later()
    series = stack.window.series
    series._settingsStore().set_value(series.code, VESICLE_MAP_KEY, damaged)
    press_m(stack)
    told, = stack.told
    assert told.startswith("No vesicle map is open.") and "Choose map..." in told
    assert kept(stack) == damaged


def test_opening_a_series_reads_no_map(stack, later, monkeypatch):
    from PyReconstruct.modules.gui.main import vesicle_map_view
    opened = vesicle_map_view.VesicleMap
    monkeypatch.setattr(vesicle_map_view, "VesicleMap", lambda *a: pytest.fail("the map was opened"))
    later()
    monkeypatch.setattr(vesicle_map_view, "VesicleMap", opened)
    press_m(stack)
    assert stack.color() > 50


def test_the_setting_holds_what_tells_the_images_apart(stack):
    value = json.loads(kept(stack))
    assert value["map"] == str(stack.fp)
    assert value["images"] == {str(n): [f"s{n}.png", 0.02] for n in stack.numbers}
