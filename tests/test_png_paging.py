"""Page through distinct PNGs without reading skipped frames."""
import json
from pathlib import Path
import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from PyReconstruct.modules.backend.view import image_layer
from test_section_steps_draw_last import START, keys, window  # noqa: F401

pytestmark = pytest.mark.gui
LIMIT = json.loads(Path(__file__).with_name("png_paging.json").read_text())


@pytest.fixture
def pngs(window, tmp_path, monkeypatch):  # noqa: F811  (fixture)
    series = window.series
    series.src_dir = str(tmp_path)
    slot = image_layer._ReadAhead()
    monkeypatch.setattr(image_layer, "_READ_AHEAD", slot)
    back = image_layer._ReadAhead()
    monkeypatch.setattr(image_layer, "_READ_BACK", back, raising=False)
    original = series.loadSection
    for n in range(START - 16, START):
        image = QImage(32, 24, QImage.Format_RGB32)
        image.fill(0xff000000 | n)
        assert image.save(str(tmp_path / f"{n}.png"))
        series.data["sections"][n]["src"] = f"{n}.png"

    def load(n, *args, **kwargs):
        section = original(n, *args, **kwargs)
        section.src = f"{n}.png"
        return section

    monkeypatch.setattr(series, "loadSection", load)
    calls = []

    class CountImage(QImage):
        def __init__(self, *args):
            super().__init__(*args)
            if args and isinstance(args[0], str):
                calls.append((Path(args[0]).name, threading.current_thread()))

    monkeypatch.setattr(image_layer, "QImage", CountImage)
    yield window, calls
    for reader in (slot, back):
        reader.drop()
        worker = reader._worker
        if worker is not None:
            worker.join(5)
            assert not worker.is_alive()


def test_queued_png_reads(pngs):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    field = mw.field
    assert mw.changes == list(range(START - 1, START - 16, -1))
    assert field.section.n == START - 15
    assert field.section_layer.image.pixelColor(0, 0).blue() == START - 15
    reads = [name for name, thread in calls if thread is threading.main_thread()]
    assert len(reads) <= LIMIT["gui_reads"], reads
    assert [name for name, _ in calls if name != f"{START - 16}.png"] == [f"{START - 15}.png"]
    mw.flickerSections()
    assert field.section.n == START - 14
    assert field.section_layer.image.pixelColor(0, 0).blue() == START - 14


def test_single_step_uses_warm_png(pngs):
    mw, calls = pngs
    field = mw.field
    slot = image_layer._READ_AHEAD
    field.readAheadImage(-1)
    with slot._cond:
        assert slot._cond.wait_for(lambda: slot._result is not None, 5)
    keys(mw, Qt.Key_PageDown, 1)
    mw.drawPending()
    assert field.section_layer.image.pixelColor(0, 0).blue() == START - 1
    readers = [thread for name, thread in calls if name == f"{START - 1}.png"]
    assert len(readers) == 1 and readers[0] is not threading.main_thread()


def test_blend_reads_both_pngs(pngs):
    mw, calls = pngs
    field = mw.field
    field.blend_sections = True
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    assert field.section_layer.image.pixelColor(0, 0).blue() == START - 3
    assert field.b_section_layer.image.pixelColor(0, 0).blue() == START - 2
    assert not any(name == f"{START - 1}.png" for name, _ in calls)


@pytest.mark.parametrize("corrupt", [False, True])
def test_missing_png_does_not_show_previous_image(pngs, tmp_path, corrupt):
    mw, _ = pngs
    target = tmp_path / f"{START - 3}.png"
    if corrupt:
        target.write_bytes(b"bad png")
    else:
        target.unlink()
    keys(mw, Qt.Key_PageDown, 3)
    assert mw.field.imageBounds() is None
    mw.drawPending()
    assert not mw.field.section_layer.image_found
    assert mw.field.section_layer.image.isNull()
    assert not mw.field.view_stale
    mw.flickerSections()
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == START - 2


@pytest.mark.parametrize("direction", [Qt.Key_PageUp, Qt.Key_PageDown])
def test_settled_step_uses_the_ready_png(pngs, qtbot, direction):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    previous = START - 14
    following = START - 16
    expected = previous if direction == Qt.Key_PageUp else following

    def both_ready():
        return {f"{previous}.png", f"{following}.png"} <= {
            name for name, thread in calls if thread is not threading.main_thread()
        }

    qtbot.waitUntil(both_ready, timeout=5000)
    keys(mw, direction, 1)
    mw.drawPending()
    assert mw.field.section.n == expected
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == expected
    readers = [thread for name, thread in calls if name == f"{expected}.png"]
    assert len(readers) == 1
    assert readers.count(threading.main_thread()) <= LIMIT["settled_gui_reads"]


def test_replaced_previous_png_wins_after_a_burst(pngs, qtbot, tmp_path):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    previous = START - 14
    filename = f"{previous}.png"
    qtbot.waitUntil(lambda: any(name == filename for name, _ in calls), timeout=5000)
    image = QImage(32, 24, QImage.Format_RGB32)
    image.fill(0xff0000fe)
    assert image.save(str(tmp_path / "replacement.png"))
    (tmp_path / "replacement.png").replace(tmp_path / filename)
    keys(mw, Qt.Key_PageUp, 1)
    mw.drawPending()
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == 254


def test_another_step_cancels_the_pending_read(pngs):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    keys(mw, Qt.Key_PageDown, 1)
    mw.drawPending()
    assert mw.field.section.n == START - 16
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == START - 16
    assert not mw.field.image_back_timer.isActive()
    assert not any(name == f"{START - 14}.png" for name, _ in calls)


def test_close_drops_both_ready_images(pngs, qtbot):
    mw, _ = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    slots = image_layer._READ_AHEAD, image_layer._READ_BACK
    qtbot.waitUntil(lambda: all(slot._result is not None for slot in slots), timeout=5000)
    mw.series.modified = False
    assert mw.close()
    assert all(slot._wanted is None and slot._result is None for slot in slots)
