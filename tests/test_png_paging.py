"""Page through distinct PNGs without reading skipped frames."""
import gc
import json
from pathlib import Path
import sys
import threading
import weakref

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.backend.view import image_layer
from PyReconstruct.modules.gui.main.field_widget_5_mouse import STAMP
from test_section_renumber_unsaved import open_section_table, select_section
from test_lasso_ends_on_tool_change_and_pinch import _add_square
from test_section_steps_draw_last import (  # noqa: F401
    START, keys, post_call, traces_saved, window)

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
    broken.clear()

    class CountImage(QImage):
        def __init__(self, *args):
            if args and isinstance(args[0], str) and args[0] in broken:
                raise OSError("read failure")
            super().__init__(*args)
            if args and isinstance(args[0], str):
                calls.append((Path(args[0]).name, threading.current_thread()))

    monkeypatch.setattr(image_layer, "QImage", CountImage)
    yield window, calls
    slot.drop()
    for worker in readers():
        worker.join(5)
        assert not worker.is_alive()


broken = set()  # paths whose read raises


def readers():
    return [t for t in threading.enumerate() if t.name == "image-read-ahead"]


def wait_for_reads(qtbot, calls, *sections):
    """Wait until other threads have read these sections and kept the images."""
    names = {f"{n}.png" for n in sections}
    qtbot.waitUntil(lambda: names <= {
        name for name, thread in calls if thread is not threading.main_thread()
    } and not readers(), timeout=5000)


@pytest.fixture
def errors(window, monkeypatch):  # noqa: F811  (fixture)
    """Each error reported, with the section on the screen at that time."""
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, *_: seen.append(
        (kind, None if window.field.view_stale else window.drawn[-1])))
    return seen


@pytest.fixture
def held_read(monkeypatch):
    """Hold the background read of one file: (names to hold, started, release)."""
    names, started, release = set(), threading.Event(), threading.Event()
    real = image_layer._ReadAhead._read

    def read(path):
        if Path(path).name in names:
            started.set()
            release.wait(10)
        return real(path)

    monkeypatch.setattr(image_layer._ReadAhead, "_read", staticmethod(read))
    yield names, started, release
    release.set()


@pytest.fixture
def waits(monkeypatch):
    """Each wait for a background read of a B image. It ends at once, so a
    draw that waits fails the test instead of hanging it."""
    seen = []
    real = image_layer._ReadAhead.__init__

    def init(slot):
        real(slot)

        def wait(timeout=None):
            seen.append(Path(slot._wanted).name)
            slot.drop()
        slot._cond.wait = wait

    monkeypatch.setattr(image_layer._ReadAhead, "__init__", init)
    return seen


@pytest.fixture
def interrupted(monkeypatch):
    """Sections whose image loads are interrupted, as by Ctrl+C."""
    names = set()
    real = image_layer._PixelView

    def pixels(image):
        n = image.pixelColor(0, 0).blue()
        if n in names:
            raise KeyboardInterrupt
        return real(image)

    monkeypatch.setattr(image_layer, "_PixelView", pixels)
    return names


def assert_shows(mw, n):
    """The field, the lists and the status bar are on section n, drawn."""
    field = mw.field
    assert (field.section.n, field.section_layer.section.n, field.table_manager.section.n,
            mw.series.current_section, mw.drawn[-1]) == (n,) * 5
    assert not field.view_stale
    assert field.status_list[0] == f"Section: {n}"


def click(mw):
    QTest.mouseClick(mw.field, Qt.LeftButton, pos=mw.field.rect().center())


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


def test_a_queued_step_back_reads_nothing_until_the_draw(pngs):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 3)
    keys(mw, Qt.Key_PageUp, 1)
    assert not calls
    mw.drawPending()
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == START - 2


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
    wait_for_reads(qtbot, calls, previous, following)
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
    wait_for_reads(qtbot, calls, previous)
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


def test_close_drops_the_ready_image_and_a_late_read_is_harmless(pngs, qtbot):
    mw, _ = pngs
    keys(mw, Qt.Key_PageDown, 15)
    mw.drawPending()
    slot = image_layer._READ_AHEAD
    with slot._cond:
        assert slot._cond.wait_for(lambda: slot._result is not None, 5)
    mw.series.modified = False
    assert mw.close()
    assert slot._wanted is None and slot._result is None
    qtbot.waitUntil(lambda: not mw.field.image_back_timer.isActive() and not readers())


@pytest.mark.parametrize("draw", ["timer", "click", "key"])
@pytest.mark.parametrize("fails", ["read", "pixels"])
def test_a_read_that_raises_shows_the_section_without_its_image(
        pngs, errors, qtbot, tmp_path, monkeypatch, fails, draw):
    mw, _ = pngs
    field = mw.field
    field.setMouseMode(STAMP)
    before = field.field_pixmap.toImage()
    n = START - 1
    count, old_count = traces_saved(mw, n), traces_saved(mw, START)
    if fails == "read":
        broken.add(str(tmp_path / f"{n}.png"))
    else:
        real = image_layer._PixelView

        def pixels(image):
            if image.pixelColor(0, 0).blue() == n:
                raise MemoryError("pixels")
            return real(image)

        monkeypatch.setattr(image_layer, "_PixelView", pixels)
    keys(mw, Qt.Key_PageDown, 1)
    if draw == "click":
        click(mw)
    elif draw == "key":
        QTest.keyClick(field, Qt.Key_Shift)
    qtbot.waitUntil(lambda: bool(errors))
    QTest.qWait(20)
    assert errors == [(OSError if fails == "read" else MemoryError, n)]
    assert_shows(mw, n)
    assert field.field_pixmap.toImage() != before
    layer = field.section_layer
    assert not layer.image_found and layer.image.isNull()
    assert not {"bw", "bh", "base_corners", "_draw_image", "_pixels"} & set(vars(layer))
    assert field.imageBounds() is None
    # the click that came before the draw stamped nothing, and held no button
    mw.saveAllData()
    assert (traces_saved(mw, n), traces_saved(mw, START)) == (count, old_count)
    assert not field.lclick
    click(mw)
    mw.saveAllData()
    assert (traces_saved(mw, n), traces_saved(mw, START)) == (count + 1, old_count)
    assert len(errors) == 1


@pytest.mark.parametrize("blend", [False, True])
def test_a_b_section_read_that_raises_shows_it_without_its_image(
        pngs, errors, qtbot, tmp_path, blend):
    mw, _ = pngs
    field = mw.field
    field.blend_sections = blend
    b = START - 2
    broken.add(str(tmp_path / f"{b}.png"))
    field.setMouseMode(STAMP)
    keys(mw, Qt.Key_PageDown, 3)
    shown = START - 3
    count = traces_saved(mw, shown)
    if blend:
        click(mw)
        mw.saveAllData()
        assert not field.lclick and traces_saved(mw, shown) == count
    else:
        mw.drawPending()
        assert not errors
        mw.flickerSections()
        shown = b
    qtbot.waitUntil(lambda: bool(errors))
    QTest.qWait(20)
    assert errors == [(OSError, shown)]
    assert_shows(mw, shown)
    layers = {field.section.n: field.section_layer, field.b_section.n: field.b_section_layer}
    assert not layers[b].image_found
    assert layers[START - 3].image.pixelColor(0, 0).blue() == START - 3
    count = traces_saved(mw, shown)
    click(mw)
    mw.saveAllData()
    assert traces_saved(mw, shown) == count + 1


def test_a_jump_whose_read_raises_stays_on_the_section(pngs, tmp_path):
    mw, _ = pngs
    broken.add(str(tmp_path / f"{START - 5}.png"))
    with pytest.raises(OSError):
        mw.changeSection(START - 5)
    assert mw.field.section.n == mw.field.section_layer.section.n == START
    assert mw.series.current_section == START and mw.field.b_section is None


def test_a_b_image_loaded_before_the_pause_is_not_read_again(pngs, qtbot):
    mw, calls = pngs
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    mw.field.blend_sections = True
    mw.field.generateView()
    qtbot.waitUntil(lambda: not mw.field.image_back_timer.isActive() and not readers())
    assert [name for name, _ in calls].count(f"{START - 2}.png") == 1


def test_a_step_back_does_not_wait_for_another_file(pngs, waits, qtbot, held_read):
    mw, calls = pngs
    field = mw.field
    names, started, release = held_read
    names.add(f"{START - 2}.png")
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    qtbot.waitUntil(started.is_set)
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    qtbot.waitUntil(lambda: not field.image_back_timer.isActive())
    keys(mw, Qt.Key_PageUp, 1)
    mw.drawPending()
    assert not waits
    assert field.section_layer.image.pixelColor(0, 0).blue() == START - 5
    # and no second read back began behind the slow one
    assert [thread for name, thread in calls if name == f"{START - 5}.png"] == [
        threading.main_thread()]
    # once that read is over, the next pause reads back again
    release.set()
    wait_for_reads(qtbot, calls, START - 2)
    keys(mw, Qt.Key_PageDown, 4)
    mw.drawPending()
    wait_for_reads(qtbot, calls, START - 8)


@pytest.mark.parametrize("move", ["step", "flicker", "blend"])
@pytest.mark.parametrize("read", ["stalled", "replaced", "refused"])
def test_no_draw_waits_for_the_previous_png(
        pngs, errors, waits, qtbot, tmp_path, monkeypatch, held_read, read, move):
    mw, calls = pngs
    field = mw.field
    b = pixel = START - 2
    names, started, _ = held_read
    names.add(f"{b}.png")
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    if read == "refused":
        # the read ahead is done, and no event has started the read of B yet
        slot = image_layer._READ_AHEAD
        with slot._cond:
            assert slot._cond.wait_for(lambda: slot._result is not None, 30)
        start = threading.Thread.start
        refused = []

        def refuse(thread):
            if thread.name == "image-read-ahead":
                refused.append(thread)
                raise RuntimeError("can't start new thread")
            start(thread)

        monkeypatch.setattr(threading.Thread, "start", refuse)
        qtbot.waitUntil(lambda: bool(refused))
        assert field.b_section_layer.read_back is None
    else:
        qtbot.waitUntil(started.is_set)
    if read == "replaced":
        pixel = 254
        image = QImage(32, 24, QImage.Format_RGB32)
        image.fill(0xff000000 | pixel)
        assert image.save(str(tmp_path / "replacement.png"))
        (tmp_path / "replacement.png").replace(tmp_path / f"{b}.png")
    if move == "step":
        keys(mw, Qt.Key_PageUp, 1)
        mw.drawPending()
    elif move == "flicker":
        mw.flickerSections()
    else:
        field.toggleBlend()
    assert not waits and not errors
    layer = field.b_section_layer if move == "blend" else field.section_layer
    assert layer.section.n == b and layer.image.pixelColor(0, 0).blue() == pixel
    assert [thread for name, thread in calls if name == f"{b}.png"] == [threading.main_thread()]


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("fails", ["A", "B"])
def test_a_queued_undo_is_finished_when_the_read_raises(
        pngs, errors, interrupted, qtbot, tmp_path, fails, error):
    mw, _ = pngs
    field = mw.field
    n = START - 3
    mw.changeSection(n)
    count = len(field.section.tracesAsList())
    _add_square(field, "undone", 20, 20, 60, 60)
    field.saveState()
    mw.saveToJser()
    mw.changeSection(START)
    mw.series.modified = False
    field.blend_sections = fails == "B"
    bad = n if fails == "A" else n + 1
    if error is OSError:
        broken.add(str(tmp_path / f"{bad}.png"))
    else:
        interrupted.add(bad)
    for _ in range(3):
        mw.stepSection(down=True)
    post_call(mw.undo_act, "trigger")
    qtbot.waitUntil(lambda: bool(errors))
    QTest.qWait(20)
    assert errors == [(error, n)]
    assert_shows(mw, n)
    assert len(field.section.tracesAsList()) == count
    # so closing asks to save, and the file gets what the field shows
    assert mw.series.modified
    broken.clear()
    interrupted.clear()
    mw.saveToJser()
    mw.openSeries(jser_fp=str(mw.series.jser_fp), query_prev=True)
    assert traces_saved(mw, n) == count


def test_a_reported_read_error_does_not_end_a_command_that_reads_events(pngs, errors, tmp_path):
    mw, _ = pngs
    n = START - 1
    broken.add(str(tmp_path / f"{n}.png"))
    keys(mw, Qt.Key_PageDown, 1)
    mw.field.generateView()
    # as a progress window does between two sections of a save
    QApplication.processEvents()
    assert errors == [(OSError, n)]
    keys(mw, Qt.Key_PageDown, 1)
    mw.drawPending()  # and the next draw does not report it again


@pytest.mark.parametrize("command", ["blend", "flicker"])
def test_an_interrupted_command_is_finished(pngs, errors, interrupted, qtbot, command):
    mw, _ = pngs
    field = mw.field
    field.setMouseMode(STAMP)
    n, b = START - 3, START - 2
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    counts = {m: traces_saved(mw, m) for m in (n, b)}
    interrupted.add(b)
    if command == "blend":
        field.toggleBlend()
        shown, layer = n, field.b_section_layer
        assert field.blend_sections
    else:
        mw.flickerSections()
        shown, layer = b, field.section_layer
    assert not layer.image_found and layer.image.isNull()
    qtbot.waitUntil(lambda: bool(errors))
    assert errors == [(KeyboardInterrupt, shown)]
    assert_shows(mw, shown)
    click(mw)
    mw.saveAllData()
    counts[shown] += 1
    assert {m: traces_saved(mw, m) for m in (n, b)} == counts
    # opened again, the section has its image
    interrupted.clear()
    if command == "flicker":
        mw.flickerSections()
    mw.flickerSections()
    assert_shows(mw, b)
    assert field.section_layer.image.pixelColor(0, 0).blue() == b
    assert len(errors) == 1


@pytest.mark.parametrize("back", ["queued", "flicker", "jump"])
@pytest.mark.parametrize("away", [1, 2])  # one step away it is still loaded, as the B section
@pytest.mark.parametrize("draw", ["timer", "click", "sampler"])
def test_an_interrupted_draw_shows_the_section_without_its_image(
        pngs, errors, interrupted, qtbot, draw, away, back):
    mw, _ = pngs
    field = mw.field
    field.setMouseMode(STAMP)
    n = START - 3
    count, old_count = traces_saved(mw, n), traces_saved(mw, START)
    keys(mw, Qt.Key_PageDown, 3)
    interrupted.add(n)
    if draw == "click":
        click(mw)
    elif draw == "sampler":
        assert field.imageBounds() is None
    qtbot.waitUntil(lambda: bool(errors) and not field.view_stale)
    # the click behind the read is dropped, as after any other error
    assert [kind for kind, _ in errors] == [
        InterruptedError if draw != "sampler" else KeyboardInterrupt]
    assert_shows(mw, n)
    assert not field.section_layer.image_found and field.section_layer.image.isNull()
    mw.saveAllData()
    assert (traces_saved(mw, n), traces_saved(mw, START)) == (count, old_count)
    assert not field.lclick
    click(mw)
    mw.saveAllData()
    assert (traces_saved(mw, n), traces_saved(mw, START)) == (count + 1, old_count)
    # opened again, the section has its image
    interrupted.clear()
    keys(mw, Qt.Key_PageDown, away)
    mw.drawPending()
    if back == "queued":
        keys(mw, Qt.Key_PageUp, away)
        mw.drawPending()
    elif back == "flicker" and away == 1:
        mw.flickerSections()
    else:
        mw.changeSection(n)
    assert_shows(mw, n)
    assert field.section_layer.image.pixelColor(0, 0).blue() == n
    assert len(errors) == 1


def test_a_failed_image_is_read_again_each_time_until_it_loads(pngs, errors, tmp_path):
    mw, calls = pngs
    n = START - 3
    path = str(tmp_path / f"{n}.png")

    def step(key):
        mw.stepSection(down=key == Qt.Key_PageDown)
        QApplication.processEvents()  # an error the step kept
        try:
            mw.drawPending()
        except OSError as error:
            errors.append((type(error), mw.drawn[-1]))

    broken.add(path)
    for key in [Qt.Key_PageDown] * 3 + [Qt.Key_PageDown, Qt.Key_PageUp]:
        step(key)
    # still unreadable: the step back is made all the same
    assert_shows(mw, n)
    assert not mw.field.section_layer.image_found
    assert [kind for kind, _ in errors] == [OSError] * 2
    broken.clear()
    for _ in range(2):
        step(Qt.Key_PageDown)
        step(Qt.Key_PageUp)
        assert_shows(mw, n)
        assert mw.field.section_layer.image.pixelColor(0, 0).blue() == n
    assert [name for name, _ in calls].count(f"{n}.png") == 1
    assert len(errors) == 2


def test_a_second_interrupt_leaves_no_half_loaded_image(pngs, errors, interrupted, monkeypatch):
    """Stop the load, then stop each line that cleans up after it."""
    mw, _ = pngs
    field = mw.field
    stopped = 0
    code = type(field.section_layer).loadImage.__code__
    for line in range(1, 40):
        keys(mw, Qt.Key_PageDown, 3)
        mw.drawPending()
        b = field.b_section.n
        interrupted.add(b)
        seen = []

        def trace(frame, event, _):
            if frame.f_code is not code or frame.f_locals["self"].section.n != b:
                return None
            if event == "line" and "error" in frame.f_locals:
                seen.append(frame.f_lineno)
                if len(seen) == line:
                    raise KeyboardInterrupt
            return trace

        sys.settrace(trace)
        try:
            field.toggleBlend()
        except KeyboardInterrupt:
            pass
        finally:
            sys.settrace(None)
        interrupted.clear()
        field.generateView()
        field.blend_sections = False
        mw.changeSection(START)
        if len(seen) < line:
            break
        stopped += 1
    assert stopped > 5
    QApplication.processEvents()  # the reports
    assert {kind for kind, _ in errors} == {KeyboardInterrupt}


@pytest.mark.parametrize("when", ["undrawn", "waiting", "reading", "ready"])
def test_deleting_the_b_section_frees_its_image(
        pngs, errors, qtbot, gui_dialogs, monkeypatch, held_read, when):
    mw, calls = pngs
    field = mw.field
    names, started, release = held_read
    b = START - 2
    images = []
    held = image_layer._ReadAhead._read

    def read(path):
        result = held(path)
        if Path(path).name == f"{b}.png":
            images.append(weakref.ref(result[1]))
        return result

    monkeypatch.setattr(image_layer._ReadAhead, "_read", staticmethod(read))
    if when == "reading":
        names.add(f"{b}.png")
    # only an unlocked section can be deleted
    section = mw.series.loadSection(b)
    section.align_locked = False
    section.save()
    mw.series.data.refresh()
    table = open_section_table(mw)
    for _ in range(3):  # the list has the keyboard focus
        mw.stepSection(down=True)
    if when != "undrawn":
        mw.drawPending()
    if when == "ready":
        wait_for_reads(qtbot, calls, b)
        assert images[0]() is not None
    elif when == "reading":
        qtbot.waitUntil(started.is_set)
    elif when == "waiting":
        assert field.image_back_timer.isActive()
    select_section(table, b)
    table.deleteSections()
    assert b not in mw.series.sections and field.b_section_layer is None
    if when == "undrawn":
        field.view_stale = True  # the list can also be rebuilt before the draw
        mw.drawPending()
    release.set()
    qtbot.waitUntil(lambda: not field.image_back_timer.isActive() and not readers())
    gc.collect()
    assert not errors
    assert len(images) == (when in ("reading", "ready"))
    assert all(image() is None for image in images)


def test_a_new_source_frees_the_image_read_for_the_old_one(pngs, qtbot, monkeypatch):
    mw, calls = pngs
    images = []
    real = image_layer._ReadAhead._read

    def read(path):
        result = real(path)
        if Path(path).name == f"{START - 2}.png":
            images.append(weakref.ref(result[1]))
        return result

    monkeypatch.setattr(image_layer._ReadAhead, "_read", staticmethod(read))
    keys(mw, Qt.Key_PageDown, 3)
    mw.drawPending()
    wait_for_reads(qtbot, calls, START - 2)
    mw.field.b_section.src = f"{START - 9}.png"
    keys(mw, Qt.Key_PageUp, 1)
    mw.drawPending()
    assert mw.field.section_layer.image.pixelColor(0, 0).blue() == START - 9
    gc.collect()
    assert images[0]() is None


@pytest.mark.parametrize("source", ["zarr", "tif"])
def test_only_a_png_waits_for_the_draw(pngs, tmp_path, monkeypatch, source):
    mw, calls = pngs
    if source == "zarr":
        mw.series.src_dir = str(tmp_path / "images.zarr")
    else:
        load = mw.series.loadSection

        def tif(n, *args, **kwargs):
            section = load(n, *args, **kwargs)
            section.src = f"{n}.tif"
            return section

        monkeypatch.setattr(mw.series, "loadSection", tif)
    keys(mw, Qt.Key_PageDown, 1)
    assert mw.field.view_stale
    # the menus read the file type before the draw
    assert mw.field.section_layer.is_zarr_file == (source == "zarr")
    assert [name for name, _ in calls] == ([] if source == "zarr" else [f"{START - 1}.tif"])
