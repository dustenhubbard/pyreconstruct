"""The vesicle map over the field, on one key.

A model's vesicle signal sits in a zarr beside a place file. View > Vesicle map
> Choose map... opens one, and M shows and hides it. It is read away from the
GUI thread, block by block, and the label says what the map cannot show.
"""
import json
import shutil
import threading
import zipfile

import pytest
import zarr
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from PyReconstruct.modules.backend.autoseg import vesicle_map
from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.main import vesicle_map_view

pytestmark = pytest.mark.gui

SIZE = 64  # of a block here, and the map is 3 blocks high and 4 wide
MAG = 0.01  # field units per map pixel
LEFT, BOTTOM = 1.0, 2.0  # of the map in the field


class Maps:
    """Makes small maps and opens them in a window as a user does."""

    def __init__(self, window, folder, monkeypatch):
        self.window, self.field, self.folder = window, window.field, folder
        self.view = window.field.vesicle_map
        self.told, self.picked = [], None
        monkeypatch.setattr(vesicle_map_view, "notify", self.told.append)
        monkeypatch.setattr(
            vesicle_map_view.FileDialog, "get", lambda *a, **k: self.picked
        )
        self.numbers = sorted(window.series.sections)

    def make(self, name="ves", change=lambda prob: None, place=None, zipped=True):
        """A map with the signal 200 on each section, and its place file."""
        sections = self.numbers
        fp = self.folder / f"{name}.zarr"
        prob = zarr.open_group(str(fp), mode="w").create_dataset(
            "prob", shape=(len(sections), 3 * SIZE, 4 * SIZE), chunks=(2, SIZE, SIZE),
            dtype="u1", fill_value=0, dimension_separator="/",
        )
        prob[:] = 200
        change(prob)
        facts = {
            "version": 1, "series": "MADEUP", "shape": list(prob.shape),
            "window": [LEFT, BOTTOM, 4 * SIZE * MAG, 3 * SIZE * MAG],
            "sections": sections, "true_mag": MAG,
            "alignment": {str(n): self.tform(n) for n in sections},
            **(place or {}),
        }
        (self.folder / f"{name}.zarr.place.json").write_text(json.dumps(facts))
        if not zipped:
            return fp
        with zipfile.ZipFile(f"{fp}.zip", "w", zipfile.ZIP_STORED) as z:
            for file in sorted(p for p in fp.rglob("*") if p.is_file()):
                z.write(file, file.relative_to(fp).as_posix())
        shutil.rmtree(fp)
        return self.folder / f"{name}.zarr.zip"

    def tform(self, n):
        series = self.window.series
        return series.data["sections"][n]["tforms"][series.alignment].getList()

    def look(self, x=0, y=0, zoom=2):
        """Put map column x and row y at the top left, `zoom` screen pixels per
        map pixel."""
        w, h = self.field.pixmap_dim
        high = h * MAG / zoom
        top = BOTTOM + (3 * SIZE - y) * MAG
        self.field.series.window = [LEFT + x * MAG, top - high, w * MAG / zoom, high]
        self.field.generateView()

    def choose(self, fp):
        self.picked = str(fp)
        self.window.choosevesiclemap_act.trigger()

    def wait(self, qtbot):
        qtbot.waitUntil(lambda: "Loading" not in self.label(), timeout=5000)

    def label(self):
        hint = self.view.hint
        return "" if hint.isHidden() else hint.text()

    def orange(self, x, y):
        """How much more red than blue the screen has at a pixel: the signal."""
        color = self.field.field_pixmap.toImage().pixelColor(x, y)
        return color.red() - color.blue()

    def striped(self, x, y):
        """Whether a gray stripe crosses the 16 screen pixels right of one."""
        image = self.field.field_pixmap.toImage()
        colors = [image.pixelColor(x + i, y) for i in range(16)]
        return len({c.red() for c in colors}) > 1 and all(c.red() == c.blue() for c in colors)


@pytest.fixture
def maps(main_window, tmp_path, monkeypatch):
    main_window.series.alignment = "default"
    main_window.field.hide_image = True  # black: only the map has color
    main_window.field.hide_trace_layer = True
    main_window.show()
    made = Maps(main_window, tmp_path, monkeypatch)
    made.look()
    yield made
    made.view.clear()


@pytest.mark.parametrize("pick", ["zip", "folder", "place file"])
def test_a_chosen_map_shows_at_its_place(maps, qtbot, pick):
    def change(prob):
        prob[:] = 0
        prob[:, 100, 150] = 255  # one map pixel
    fp = maps.make(change=change, zipped=pick != "folder")
    maps.look(x=140, y=90, zoom=10)
    maps.choose(maps.folder / "ves.zarr.place.json" if pick == "place file" else fp)
    maps.wait(qtbot)
    # map pixel (150, 100) is 10 pixels right of and under the top left
    assert maps.orange(105, 105) > 100
    for x, y in ((98, 105), (112, 105), (105, 98), (105, 112)):
        assert maps.orange(x, y) == 0
    assert maps.label().startswith("Vesicle map of MADEUP. Press M to hide it.")
    assert not maps.told


def test_m_shows_and_hides_the_map(maps, qtbot):
    maps.choose(maps.make())
    maps.wait(qtbot)
    assert maps.orange(20, 200) > 50 and maps.window.vesiclemap_act.isChecked()
    QTest.keyClick(maps.window, Qt.Key_M)
    assert maps.orange(20, 200) == 0 and maps.label() == ""
    assert not maps.window.vesiclemap_act.isChecked()
    QTest.keyClick(maps.window, Qt.Key_M)
    assert maps.orange(20, 200) > 50
    maps.window.fieldvesiclemap_act.trigger()  # the field menu's row
    assert maps.orange(20, 200) == 0


def test_m_with_no_map_says_how_to_open_one(maps, monkeypatch):
    monkeypatch.setattr(
        vesicle_map_view.FileDialog, "get", lambda *a, **k: pytest.fail("a dialog opened")
    )
    QTest.keyClick(maps.window, Qt.Key_M)
    assert len(maps.told) == 1 and "Choose map..." in maps.told[0]
    assert not maps.window.vesiclemap_act.isChecked() and maps.label() == ""


def test_the_field_does_not_wait_for_a_slow_read(maps, qtbot, monkeypatch):
    go, readers = threading.Event(), set()
    read = vesicle_map._Zip.read

    def slow(self, name):
        if not name.endswith(".zarray"):
            readers.add(threading.current_thread())
            go.wait(5)
        return read(self, name)
    monkeypatch.setattr(vesicle_map._Zip, "read", slow)
    maps.choose(maps.make())
    assert "Loading..." in maps.label() and maps.orange(20, 200) == 0
    go.set()
    maps.wait(qtbot)
    assert maps.orange(20, 200) > 50
    assert threading.main_thread() not in readers
    assert 1 < len(readers) <= vesicle_map.READERS


def test_stripes_show_where_there_is_no_map_and_not_where_the_signal_is_low(maps, qtbot):
    def change(prob):
        prob[:] = 0
        (maps.folder / "ves.zarr" / "prob" / "0" / "0" / "1").unlink()
    maps.field.changeSection(maps.numbers[0])
    maps.choose(maps.make(change=change))
    maps.look(zoom=4)
    maps.wait(qtbot)
    row = 200  # under the label; the blocks are 256 screen pixels here
    assert not maps.striped(100, row)  # a block with no signal
    assert maps.striped(300, row)  # no block
    assert "Gray stripes: no map here." in maps.label()
    assert "tissue" not in maps.label()
    maps.look(x=10, y=80, zoom=16)
    maps.wait(qtbot)
    assert "stripes" not in maps.label()
    maps.look(x=-20, zoom=8)  # left of the map
    maps.wait(qtbot)
    assert maps.striped(100, row) and not maps.striped(200, row)


def test_a_section_outside_the_map_says_so(maps, qtbot):
    first, second = maps.numbers[:2]
    maps.field.changeSection(first)
    maps.choose(maps.make(place={"sections": [n + 1000 if n == second else n for n in maps.numbers]}))
    maps.wait(qtbot)
    maps.field.changeSection(second)
    assert f"Section {second} is not in the map." in maps.label()
    assert maps.orange(20, 200) == 0 and "out of place" not in maps.label()


@pytest.mark.parametrize("saved", ["another", "none"])
def test_another_alignment_shows_the_notice(maps, qtbot, saved):
    n = maps.field.section.n
    maps.choose(maps.make())
    maps.wait(qtbot)
    assert "out of place" not in maps.label()
    if saved == "another":
        tform = maps.field.section.tform.getList()
        tform[2] += 0.02
        maps.field.unlockSection()
        maps.field.changeTform(Transform(tform))
    else:
        maps.choose(maps.make("other", place={"alignment": {}}))
    found = {"another": "a different alignment", "none": "no alignment"}[saved]
    assert maps.label().endswith(
        f"Section {n}: the map can be out of place.\nThe map has {found} for this section."
    )
    maps.wait(qtbot)
    assert maps.orange(20, 200) > 50  # the map stays


def test_far_out_nothing_is_read(maps, qtbot, monkeypatch):
    names = []
    read = vesicle_map._Zip.read
    monkeypatch.setattr(
        vesicle_map._Zip, "read", lambda self, name: names.append(name) or read(self, name)
    )
    maps.look(zoom=1 / 4.1)
    maps.choose(maps.make())
    assert "Zoom in to see the map." in maps.label()
    assert names == ["prob/.zarray"]
    maps.look(zoom=1 / 3.9)
    assert "Zoom in" not in maps.label()
    maps.wait(qtbot)
    assert maps.orange(20, 20) > 50


def test_a_view_with_more_blocks_than_are_kept_is_not_read(maps, monkeypatch):
    monkeypatch.setattr(vesicle_map, "KEPT_BYTES", 11 * 2 * SIZE ** 2)  # of 12
    maps.choose(maps.make())
    assert "Zoom in to see the map." in maps.label() and not maps.view.map.blocks


def test_the_next_sections_are_read_early_and_old_blocks_go(maps, qtbot, monkeypatch):
    monkeypatch.setattr(vesicle_map, "KEPT_BYTES", 24 * 2 * SIZE ** 2)  # two views
    maps.field.changeSection(maps.numbers[0])
    maps.choose(maps.make())
    blocks = maps.view.map.blocks

    def depths():
        return {z for z, _, _ in blocks}
    qtbot.waitUntil(lambda: len(blocks) == 24 and depths() == {0, 1}, timeout=5000)
    maps.field.changeSection(maps.numbers[2])  # the next blocks: here at once
    assert "Loading" not in maps.label() and maps.orange(20, 200) > 50
    if len(maps.numbers) > 4:
        qtbot.waitUntil(lambda: depths() == {1, 2}, timeout=5000)
        assert len(blocks) == 24


def test_a_failed_read_is_said_and_tried_again(maps, qtbot, monkeypatch):
    read, broken = vesicle_map._Zip.read, [True]

    def fail(self, name):
        if broken[0] and name.endswith("/0/0"):
            raise OSError("the drive is gone")
        return read(self, name)
    monkeypatch.setattr(vesicle_map._Zip, "read", fail)
    maps.choose(maps.make())
    maps.wait(qtbot)
    assert "cannot be read" in maps.label()
    assert not maps.striped(10, 50)
    broken[0] = False
    maps.view.toggle()
    maps.view.toggle()
    maps.wait(qtbot)
    assert "cannot be read" not in maps.label() and maps.orange(20, 50) > 50


def test_a_drive_that_is_gone_is_not_a_map_with_holes(maps, qtbot):
    fp = maps.make(zipped=False)
    maps.look(zoom=1 / 4.1)  # opened, and nothing read yet
    maps.choose(fp)
    fp.rename(fp.with_name("gone"))
    maps.look()
    maps.wait(qtbot)
    assert "cannot be read" in maps.label() and not maps.striped(10, 50)


@pytest.mark.parametrize("wrong, says", [
    ("no place file", "There is no bad.zarr.place.json beside the map."),
    ("another size", "another size"),
    ("no sections", "another size"),
    ("a broken place file", "The place file cannot be read"),
    ("no array", "no prob array"),
    ("not a zip", "The map cannot be read"),
    ("a compressed zip", "compressed"),
    ("no map", "There is no bad.zarr.zip beside this place file."),
])
def test_a_map_that_cannot_be_placed_is_refused(maps, qtbot, wrong, says):
    good = maps.make()
    maps.choose(good)
    maps.wait(qtbot)
    kept = maps.view.map
    place = {"another size": {"shape": [1, 2, 3]}, "no sections": {"sections": []}}.get(wrong)
    fp = maps.make("bad", place=place)
    beside = maps.folder / "bad.zarr.place.json"
    if wrong == "no place file":
        beside.unlink()
    elif wrong == "a broken place file":
        beside.write_text("{}")
    elif wrong == "not a zip":
        fp.write_bytes(b"text")
    elif wrong == "no map":
        fp.unlink()
        fp = beside
    elif wrong in ("no array", "a compressed zip"):
        with zipfile.ZipFile(fp, "w", zipfile.ZIP_DEFLATED if "compressed" in wrong else 0) as z:
            z.writestr("other/.zarray", "{}" * 50)
    maps.choose(fp)
    assert len(maps.told) == 1 and says in maps.told[0]
    assert maps.view.map is kept and maps.view.shown  # the one before stays


@pytest.mark.parametrize("cancelled", [True, False])
def test_the_keys_work_right_after_the_file_window(maps, monkeypatch, cancelled):
    fp = "" if cancelled else maps.make()
    active = []
    monkeypatch.setattr(maps.window, "activateWindow", lambda: active.append(1))
    maps.choose(fp)
    assert active and not maps.told
    assert (maps.view.map is None) is cancelled  # a cancelled choice changes nothing


def test_a_block_that_comes_during_a_pan_waits_for_its_end(maps, qtbot):
    maps.choose(maps.make())
    maps.wait(qtbot)
    draws, generate = [], maps.field.generateView
    maps.field.generateView = lambda *a, **k: (draws.append(1), generate(*a, **k))
    maps.field.is_panzooming = True
    maps.view.arrived.emit()
    QTest.qWait(3 * vesicle_map_view.REDRAW_MS)
    assert not draws
    maps.field.is_panzooming = False
    qtbot.waitUntil(lambda: bool(draws), timeout=2000)


def test_an_opened_series_starts_on_the_plain_image(maps, qtbot):
    series = maps.window.series
    before = json.dumps(series.getDict(), default=str)
    maps.choose(maps.make())
    maps.wait(qtbot)
    after = json.dumps(series.getDict(), default=str)
    assert after == before and not series.modified  # nothing goes in the file
    maps.field.createField(series)
    assert maps.view.map is None and maps.label() == ""
    assert not maps.window.vesiclemap_act.isChecked()


def test_closing_the_window_stops_the_reading(maps, monkeypatch):
    go, read = threading.Event(), vesicle_map._Zip.read
    monkeypatch.setattr(
        vesicle_map._Zip, "read",
        lambda self, name: (name.endswith(".zarray") or go.wait(5)) and read(self, name),
    )
    maps.choose(maps.make())
    chosen, told = maps.view.map, []
    chosen.arrived = lambda: told.append(1)
    maps.window.series.modified = False
    maps.window.close()
    go.set()
    for thread in threading.enumerate():
        if thread.name == "vesicle-map":
            thread.join(5)
    assert not chosen.readers and not told  # nothing reaches a closed window
    assert len(chosen.blocks) <= vesicle_map.READERS  # only what was under way
