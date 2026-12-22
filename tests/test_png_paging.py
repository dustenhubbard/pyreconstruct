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
    slot.drop()
    worker = slot._worker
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
