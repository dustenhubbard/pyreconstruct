"""The vesicle map in a later session: M opens the one this person chose before.

The choice is in the settings of the person's account, not in the series file.
Sections can change between two sessions, and a saved series opens with new
file numbers, so the map's images are known again by folder, name and pixel
size, and its files by their size and time.
"""
# ruff: noqa: F811  (a test takes the imported fixtures by name)
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path, PureWindowsPath

import pytest
import zarr
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import series as series_module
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

    def reopen(section=5, save=True, fp=series_jser):
        if save:
            window.saveToJser()
        window.series.modified = False
        window.openSeries(jser_fp=str(other if fp != other else series_jser))
        window.openSeries(jser_fp=str(fp), query_prev=False)
        assert window.series.jser_fp == str(fp)
        stack.field.hide_image, stack.field.hide_trace_layer = False, True
        window.changeSection(section)
        assert stack.view.map is None and stack.color() == 0 and stack.label() == ""
        assert not window.vesiclemap_act.isChecked()

    reopen.copy = other
    return reopen


def another_stack(maps, folder):
    """A folder with images of the same names, each with its light and dark changed."""
    folder.mkdir()
    for fp in Path(maps.window.series.src_dir).glob("*.png"):
        image = QImage(str(fp))
        image.invertPixels()
        assert image.save(str(folder / fp.name))
    return folder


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


def test_a_section_keeps_its_color_when_another_gets_its_image_name_later(stack, later):
    series = stack.window.series
    stack.window.setImageNames(series, {n: f"s{n}.png" if n != 4 else "s5.png" for n in stack.numbers})
    later()
    press_m(stack)
    assert stack.color() > 50
    stack.window.changeSection(4)
    assert refused(stack, 4)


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
    assert ("cannot reach it. Connect its drive" in told) == (gone != "place file")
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
    '{"map": "x", "stamp": null, "folder": "", "images": {}}', "[" * 100000,
], ids=lambda text: text[:60])
def test_a_damaged_setting_is_no_map(stack, later, damaged):
    later()
    series = stack.window.series
    series._settingsStore().set_value(series.code, VESICLE_MAP_KEY, damaged)
    press_m(stack)
    told, = stack.told
    assert told.startswith("No vesicle map is open.") and "Choose map..." in told
    assert kept(stack) == damaged


@pytest.mark.parametrize("when", ["before the save", "after the opening", "with the map open"])
def test_the_same_names_in_another_folder_have_no_color(stack, later, tmp_path, when):
    series, folder = stack.window.series, Path(stack.window.series.src_dir)
    other = str(another_stack(stack, tmp_path / "other stack"))
    if when == "before the save":
        stack.window.changeSrcDir(other)
    later()
    if when != "after the opening":
        press_m(stack)
    stack.window.changeSrcDir(other)
    if when == "after the opening":
        press_m(stack)
    assert refused(stack, 5) and not stack.told
    stack.window.changeSrcDir(str(folder))  # the images it was chosen for
    assert stack.color() > 50
    stack.window.changeSrcDir(other)
    stack.choose(stack.fp)  # the user says that it fits these
    assert stack.color() > 50 and stack.window.series is not series


def use_folder(maps, folder):
    """The series names its image folder in these words."""
    maps.window.series.src_dir = folder
    maps.window.seriesModified(True)
    maps.field.reloadImage()
    assert maps.field.section_layer.image_found


def light(maps):
    """How light a point of the field's image is, in the file that was read."""
    image = maps.field.section_layer.image
    return int(image[5, 5]) if maps.field.section_layer.is_zarr_file else image.pixelColor(5, 5).value()


@pytest.mark.parametrize("start", ["the same", "another"])
@pytest.mark.parametrize("folder", ["images", "./images/", "", "link/../../images", "full path"])
def test_an_image_folder_without_its_full_path_has_no_color_later(
        stack, later, tmp_path, monkeypatch, folder, start):
    starts, images = [tmp_path / "start 1", tmp_path / "start 2"], stack.window.series.src_dir
    for at, source in zip(starts, (images, another_stack(stack, tmp_path / "others"))):
        at.mkdir()
        inside = at if folder == "" else at / "images"
        if folder.startswith("link"):  # the link leads into the collection of this start folder
            inside = at / "collection" / "images"
            (at / "collection" / "a" / "b").mkdir(parents=True)
            os.symlink(at / "collection" / "a" / "b", at / "link")
        shutil.copytree(source, inside, dirs_exist_ok=True)
    full = folder == "full path"
    monkeypatch.chdir(starts[0])
    use_folder(stack, str(starts[0] / "images") if full else folder)
    stack.choose(stack.fp)
    before = light(stack)
    assert stack.color() > 50
    monkeypatch.chdir(starts[start == "another"])
    written = stack.window.series.src_dir
    for _ in range(2):
        later()
        assert stack.window.series.src_dir == written and stack.field.section_layer.image_found
        assert (light(stack) == before) == (full or start == "the same")
        press_m(stack)
        assert stack.color() > 50 if full else refused(stack, 5)
        assert not stack.told
        stack.choose(stack.fp)  # for this session
        assert stack.color() > 50


@pytest.mark.parametrize("folder", ["images", "full path"])
def test_a_choice_kept_by_a_test_version_is_not_used(stack, later, tmp_path, monkeypatch, folder):
    """They kept a folder without its full path, or took a link out of it: these are other images."""
    others = another_stack(stack, tmp_path / "images")
    monkeypatch.chdir(tmp_path)
    use_folder(stack, str(others) if folder == "full path" else folder)
    series, old = stack.window.series, {**json.loads(kept(stack)), "folder": stack.window.series.src_dir}
    assert len(old["images"]) == len(stack.numbers)
    series._settingsStore().set_value(series.code, VESICLE_MAP_KEY, "")
    series._settingsStore().set_value(series.code, "vesicle_map", json.dumps(old))
    later()
    press_m(stack)
    told, = stack.told
    assert told.startswith("No vesicle map is open.") and stack.color() == 0


@pytest.mark.parametrize("folder, full", [
    ("C:\\images", True), ("C:/images", True), ("\\\\nas\\share\\images", True),
    ("\\images", False), ("/images", False), ("C:images", False), ("images", False), ("", False),
])
def test_a_windows_folder_without_its_drive_is_not_a_full_path(stack, monkeypatch, folder, full):
    """It is on the drive that the app started from. Windows' rule, on each system."""
    series, images = stack.window.series, {5: ("s5.png", 0.02)}
    monkeypatch.setattr(series_module, "Path", PureWindowsPath)
    monkeypatch.setattr(series, "src_dir", folder)
    series.rememberVesicleMap("map.zip", [1, 2], images)
    value = json.loads(kept(stack))
    assert value["map"] == "map.zip" and value["folder"] == folder
    assert value["images"] == ({"5": ["s5.png", 0.02]} if full else {})


@pytest.mark.parametrize("when", ["later", "with the map open"])
def test_a_link_before_two_dots_is_not_taken_out_of_the_folder(stack, later, tmp_path, when):
    others = another_stack(stack, tmp_path / "images")
    (tmp_path / "collection" / "a").mkdir(parents=True)
    shutil.copytree(stack.window.series.src_dir, tmp_path / "collection" / "images")
    os.symlink(tmp_path / "collection" / "a", tmp_path / "link")
    folder = os.path.join(tmp_path, "link", "..", "images")
    assert os.path.abspath(folder) == str(others) and not os.path.samefile(folder, others)
    use_folder(stack, folder)
    stack.choose(stack.fp)
    before = light(stack)
    later()
    press_m(stack)
    assert stack.color() > 50 and light(stack) == before
    if when == "later":
        later()
    stack.window.changeSrcDir(str(others))
    if when == "later":
        press_m(stack)
    assert light(stack) != before and refused(stack, 5)
    stack.choose(stack.fp)
    assert stack.color() > 50


@pytest.mark.parametrize("when", ["later", "with the map open"])
@pytest.mark.parametrize("folder", [".", "full path/"])
def test_a_folder_read_as_a_zarr_has_other_images_than_its_loose_files(
        stack, later, tmp_path, monkeypatch, folder, when):
    mixed = tmp_path / "mixed.zarr"
    shutil.copytree(stack.window.series.src_dir, mixed)
    for scale in (1, 2):
        for n in stack.numbers:
            image = QImage(str(mixed / f"s{n}.png"))
            shape = image.height() // scale, image.width() // scale
            zarr.open_group(str(mixed), mode="a").create_dataset(f"scale_{scale}/s{n}.png", shape=shape, dtype="u1")[:] = 77
    monkeypatch.chdir(mixed)
    use_folder(stack, folder.replace("full path", str(mixed)))
    stack.choose(stack.fp)
    before = light(stack)
    assert stack.color() > 50 and not stack.field.section_layer.is_zarr_file
    if when == "later":
        later()
    stack.window.changeSrcDir(str(mixed))
    assert stack.field.section_layer.is_zarr_file and light(stack) == 77 != before
    if when == "later":
        press_m(stack)
    assert refused(stack, 5)
    stack.choose(stack.fp)
    assert stack.color() > 50
    later()
    press_m(stack)
    assert stack.color() > 50


@pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps the folder that a program runs in")
def test_the_map_shows_and_opens_after_the_start_folder_is_deleted(stack, tmp_path, monkeypatch):
    start = tmp_path / "start"
    start.mkdir()
    shutil.copytree(stack.window.series.src_dir, tmp_path / "images")
    monkeypatch.chdir(start)
    use_folder(stack, "../images")
    stack.choose(stack.fp)
    start.rmdir()
    with pytest.raises(OSError):
        os.getcwd()
    assert stack.color() > 50
    stack.choose(stack.fp)
    assert stack.color() > 50 and not stack.errors and not stack.told


@pytest.mark.parametrize("images", ["the same", "others"])
def test_a_copy_of_the_series_with_the_same_code(stack, later, tmp_path, images):
    later(fp=later.copy)
    if images == "others":
        stack.window.changeSrcDir(str(another_stack(stack, tmp_path / "other stack")))
    press_m(stack)
    assert stack.color() > 50 if images == "the same" else refused(stack, 5)


@pytest.mark.parametrize("changed", ["nothing", "map", "place file", "time"])
def test_another_map_at_the_same_place_is_not_opened(stack, later, changed):
    later()
    place = stack.folder / "ves.zarr.place.json"
    if changed == "map":
        beside = place.read_bytes(), os.stat(place)
        stack.make(place={"window": WINDOW})  # the same size, with another signal
        place.write_bytes(beside[0])
        os.utime(place, ns=(beside[1].st_atime_ns, beside[1].st_mtime_ns))
    elif changed == "place file":
        place.write_text(place.read_text().replace("3,", "3.1,", 1))
    elif changed == "time":
        os.utime(stack.fp, ns=(0, os.stat(stack.fp).st_mtime_ns + 10 ** 9))
    press_m(stack)
    if changed == "nothing":
        assert stack.color() > 50 and not stack.told
        return
    told, = stack.told
    assert "The map or its place file changed after you chose it." in told and "Choose map..." in told
    assert stack.view.map is None and stack.color() == 0
    assert not stack.window.vesiclemap_act.isChecked()
    stack.choose(stack.fp)
    later()
    press_m(stack)
    assert stack.color() > 50 and len(stack.told) == 1


@pytest.mark.parametrize("replaced", ["zip", "place file"])
def test_a_replacement_with_the_same_size_and_time_is_not_seen(stack, later, replaced):
    files = stack.fp, stack.folder / "ves.zarr.place.json"
    color, place, stats = stack.color(), files[1].read_text(), [os.stat(fp) for fp in files]
    later()
    if replaced == "zip":
        stack.make(change=lambda prob: prob.__setitem__(slice(None), 120), place={"window": WINDOW})
        with zipfile.ZipFile(files[0], "a") as z:
            z.comment = b" " * (stats[0].st_size - os.stat(files[0]).st_size)
    else:  # sections 3 and 5 changed places
        place = json.loads(place)
        place["sections"] = [{3: 5, 5: 3}.get(n, n) for n in place["sections"]]
        place = json.dumps(place)
    files[1].write_text(place)
    for fp, old in zip(files, stats):
        os.utime(fp, ns=(old.st_atime_ns, old.st_mtime_ns))
        assert os.stat(fp).st_size == old.st_size
    press_m(stack)
    assert 0 < stack.color() != color and not stack.told


@pytest.mark.parametrize("replaced", ["an image", "a block of a map folder"])
def test_what_the_guide_says_is_not_seen(stack, later, replaced):
    if replaced == "an image":
        fp = Path(stack.window.series.src_dir) / "s5.png"
        image = QImage(str(fp))
        image.invertPixels()
        later()
        assert image.save(str(fp))
        stack.field.reloadImage()
    else:
        fp = stack.make(name="dir", change=stack.signal, place={"window": WINDOW}, zipped=False)
        stack.choose(fp)
        later()
        zarr.open(str(fp), mode="r+")["prob"][:] = 255
    press_m(stack)
    assert stack.color() > 50 and not stack.told


@pytest.mark.parametrize("name", ["", "s4.png"])
def test_the_label_is_true_for_a_section_that_did_not_change(stack, later, name):
    series = stack.window.series
    stack.window.setImageNames(series, {n: f"s{n}.png" if n != 5 else name for n in stack.numbers})
    stack.choose(stack.fp)
    later()
    press_m(stack)
    assert refused(stack, 5) and "another image" not in stack.label()
    stack.window.changeSection(3)
    assert stack.color() > 50


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs a folder that it may not search")
@pytest.mark.parametrize("closed", ["folder", "map", "place file"])
def test_a_map_that_may_not_be_read_is_not_called_missing(stack, later, closed):
    drive = stack.folder / "drive"
    drive.mkdir()
    place = shutil.move(stack.folder / "ves.zarr.place.json", drive / "ves.zarr.place.json")
    fp = shutil.move(stack.fp, drive / stack.fp.name)
    stack.choose(fp)
    later()
    shut = {"folder": drive, "map": fp, "place file": place}[closed]
    mode = os.stat(shut).st_mode
    os.chmod(shut, 0)
    try:
        press_m(stack)
    finally:
        os.chmod(shut, mode)
    told, = stack.told
    assert str(fp) in told and "PyReconstruct cannot reach it." in told and "check the folder permissions" in told
    assert "no ves.zarr.place.json" not in told and "not there" not in told
    press_m(stack)
    assert stack.color() > 50 and len(stack.told) == 1


def test_a_series_with_no_code_does_not_read_the_settings_of_all_series(stack, later):
    later()
    series = stack.window.series
    series._settingsStore().set_value(None, VESICLE_MAP_KEY, kept(stack))
    series.code = ""
    press_m(stack)
    told, = stack.told
    assert told.startswith("No vesicle map is open.")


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
    assert value["map"] == str(stack.fp) and value["folder"] == stack.window.series.src_dir
    files = [os.stat(fp) for fp in (stack.fp, stack.folder / "ves.zarr.place.json")]
    assert value["stamp"] == [n for file in files for n in (file.st_size, file.st_mtime_ns)]
    assert value["images"] == {str(n): [f"s{n}.png", 0.02] for n in stack.numbers}
