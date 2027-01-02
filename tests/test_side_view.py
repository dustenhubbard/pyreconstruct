"""The side view: cuts down through the stack (backend/view/side_view.py) and
the window that shows them (gui/popup/side_view.py).

The series is made up. Every image is black with a 2 um square at the object
and a 1 um square 3.5 um to its right, drawn at the same pixels on every
section, so a transform alone decides where a square's edges land in a cut.
"""

import gc
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import weakref
from types import SimpleNamespace

import numpy as np
import pytest
import zarr
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QAccessible, QColor, QFont, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabBar
from shiboken6 import getCppPointer

from PyReconstruct.modules.backend.view import side_view as sv
from PyReconstruct.modules.datatypes import Section, Series, Trace, Transform
from PyReconstruct.modules.datatypes.trace_id import sectionFileDigest
from PyReconstruct.modules.gui.main import field_widget_4_data
from PyReconstruct.modules.gui.popup import side_view as gui

pytestmark = pytest.mark.gui

MAG = 0.02
SIZE = 600                # pixels: 12 um
OBJECT = (4.0, 6.0)       # field point the squares are placed around
SECTIONS = 7
WIDTH = 10.0
COLUMN = WIDTH / sv.COLUMNS
MOVED_X, MOVED_Y = 2, 4   # the sections "default" has out of place
STEP_X, STEP_Y = 0.5, -0.3


def picture():
    """The image: rows from the top, as a file holds them."""
    x = (np.arange(SIZE) + 0.5) * MAG
    y = (SIZE - np.arange(SIZE) - 0.5) * MAG
    near = (abs(x - 4) < 1)[None, :] & (abs(y - 6) < 1)[:, None]
    far = (abs(x - 7.5) < 0.5)[None, :] & (abs(y - 6) < 0.5)[:, None]
    return np.where(near | far, 200, 40).astype(np.uint8)


def savePNG(path, pixels):
    pixels = np.ascontiguousarray(pixels)
    h, w = pixels.shape
    assert QImage(pixels.data, w, h, w, QImage.Format.Format_Grayscale8).save(str(path))


def about(scale):
    """A scaling that keeps the object's center where it is."""
    x, y = OBJECT
    return Transform([scale, 0, x * (1 - scale), 0, scale, y * (1 - scale)])


@pytest.fixture
def made_up(qapp, tmp_path):
    """The series, as (path of its .jser). "default" is off by a known step on
    two sections; "local" is right at the object and wrong away from it."""
    folder = tmp_path / "stack"
    folder.mkdir()
    files = []
    for i in range(SECTIONS):
        files.append(str(folder / f"s{i}.png"))
        savePNG(files[-1], picture())
    series = Series.new(files, "SIDEV", MAG, 0.05)
    for n in range(SECTIONS):
        section = series.loadSection(n)
        dx = STEP_X if n == MOVED_X else 0
        dy = STEP_Y if n == MOVED_Y else 0
        section.tforms["default"] = Transform([1, 0, dx, 0, 1, dy])
        section.tforms["local"] = about(1 + 0.1 * (n % 2))
        trace = Trace("d1", (255, 220, 0))
        trace.points = [(3, 5), (5, 5), (5, 7), (3, 7)]
        trace.closed = True
        section.addTrace(trace, log_event=False)
        section.save()
    series.setAttr("d1", "alignment", "local")
    series.code = "SIDEV"
    series.window = [2, 4, 4, 4]
    series.save()
    path = folder / "SIDEV.jser"
    series.saveJser(str(path))
    series.close()
    return path


@pytest.fixture
def series(made_up):
    s = Series.openJser(str(made_up))
    yield s
    s.modified = False
    s.close()


def cut(alignment="default", axis=sv.ALONG_X, center=OBJECT, width=WIDTH):
    return sv.Cut(alignment, center, axis, width)


def edges(row):
    """Where a row turns bright or dark, in microns from the cut's center."""
    bright = row.values > 120
    at = np.flatnonzero(bright[1:] != bright[:-1]) + 1
    return at * COLUMN - WIDTH / 2


def rowsOf(series, *cuts):
    return {n: sv.readRows(source, list(cuts)) for n, source in sv.sectionSources(series).items()}


## ------------------------------------------------------------------ geometry

def test_a_jump_shows_in_its_own_cut_by_its_own_amount(series):
    rows = rowsOf(series, cut(axis=sv.ALONG_X), cut(axis=sv.ALONG_Y))
    for n, (x_row, y_row) in rows.items():
        dx = STEP_X if n == MOVED_X else 0
        dy = STEP_Y if n == MOVED_Y else 0
        assert edges(x_row) == pytest.approx([-1 + dx, 1 + dx, 3 + dx, 4 + dx], abs=1.5 * COLUMN)
        assert edges(y_row) == pytest.approx([-1 + dy, 1 + dy], abs=1.5 * COLUMN)


def test_a_local_alignment_is_good_at_the_object_and_bad_far_from_it(series):
    rows = rowsOf(series, cut("local"), cut("default"))
    local = np.array([edges(r[0]) for r in rows.values()])
    full = np.array([edges(r[1]) for n, r in rows.items() if n != MOVED_X])
    # the object's own edges, then those of the square 3.5 um away
    assert np.ptp(local[:, :2], axis=0) == pytest.approx([0.1, 0.1], abs=2 * COLUMN)
    assert np.ptp(local[:, 2:], axis=0) == pytest.approx([0.3, 0.4], abs=2 * COLUMN)
    assert np.ptp(full, axis=0) == pytest.approx([0, 0, 0, 0], abs=1e-9)


def test_a_rotated_transform_is_followed(series):
    source = sv.sectionSources(series)[0]
    x, y = OBJECT
    source.tforms["turned"] = Transform([0, -1, x + y, 1, 0, y - x])  # a quarter turn about the object
    x_row, y_row = sv.readRows(source, [cut("turned", sv.ALONG_X), cut("turned", sv.ALONG_Y)])
    assert edges(x_row) == pytest.approx([-1, 1], abs=1.5 * COLUMN)
    assert edges(y_row) == pytest.approx([-1, 1, 3, 4], abs=1.5 * COLUMN)


def test_sections_of_another_size_and_pixel_size_line_up(series):
    source = sv.sectionSources(series)[1]
    savePNG(os.path.join(source.src_dir, source.src), picture()[::2, ::2])
    source.mag = 2 * MAG
    row, = sv.readRows(source, [cut()])
    assert edges(row) == pytest.approx([-1, 1, 3, 4], abs=3 * COLUMN)


def test_a_zarr_gives_the_rows_the_image_files_give(series, tmp_path):
    plain = rowsOf(series, cut(), cut(axis=sv.ALONG_Y), cut("local"))
    folder = str(tmp_path / "images.zarr")
    group = zarr.open_group(folder, mode="w")
    for scale in (1, 2, 4):
        for n in range(SECTIONS):
            group.create_dataset(f"scale_{scale}/s{n}.png", data=picture()[::scale, ::scale])
    series.src_dir = folder
    for n, rows in rowsOf(series, cut(), cut(axis=sv.ALONG_Y), cut("local")).items():
        for a, b in zip(plain[n], rows):
            assert edges(a) == pytest.approx(edges(b), abs=1.5 * COLUMN)


def test_the_marks_are_where_the_trace_crosses_the_line():
    # a U: the line at y = 0 meets both arms, not the trace's far left and right
    u = np.array([(-2, -3), (2, -3), (1.5, 1), (1, 1), (1, -2), (-1, -2), (-1, 1), (-1.5, 1)], float)
    line = cut(center=(0, 0))
    found = sv.crossings([(u, True)], Transform.identity(), line)
    assert found == pytest.approx([-1.625, -1, 1, 1.625])
    moved = sv.crossings([(u, True)], Transform([1, 0, 0.25, 0, 1, 0]), line)
    assert moved == pytest.approx([v + 0.25 for v in found])
    # an open trace has no edge from its last point to its first
    assert sv.crossings([(u[:3], False)], Transform.identity(), line) == pytest.approx([1.625])
    # the other cut crosses the base twice; past the width nothing is marked
    assert sv.crossings([(u, True)], Transform.identity(), cut(axis=sv.ALONG_Y, center=(0, 0))) == [-3, -2]
    assert sv.crossings([(u, True)], Transform.identity(), cut(center=(0, 0), width=2.5)) == [-1, 1]


def test_a_corner_on_the_line_is_marked_once():
    diamond = np.array([(-1, 0), (0, 1), (1, 0), (0, -1)], float)
    assert sv.crossings([(diamond, True)], Transform.identity(), cut(center=(0, 0))) == [-1, 1]


## ---------------------------------------------------------------------- gaps

def test_a_section_without_an_image_or_a_transform_is_a_gap(series):
    os.remove(os.path.join(series.src_dir, "s1.png"))
    with open(os.path.join(series.src_dir, "s3.png"), "wb") as f:
        f.write(b"not an image")
    sources = sv.sectionSources(series)
    del sources[5].tforms["local"]
    rows = {n: sv.readRows(s, [cut("default"), cut("local")]) for n, s in sources.items()}
    for n in (1, 3):
        assert [r.problem for r in rows[n]] == [sv.NO_IMAGE] * 2
        assert not rows[n][0].inside.any()
    assert rows[5][0].inside.any() and not rows[5][1].inside.any()
    assert rows[5][1].problem == 'no transform in "local"'
    assert all(r.problem == "" for n in (0, 2, 4, 6) for r in rows[n])


def test_a_transform_that_cannot_be_inverted_is_a_gap(series):
    source = sv.sectionSources(series)[0]
    source.tforms["flat"] = Transform([1, 1, 0, 1, 1, 0])
    flat, good = sv.readRows(source, [cut("flat"), cut()])
    assert "image not read" in flat.problem and good.inside.any()


def test_past_the_image_is_a_gap_and_not_black(series):
    source = sv.sectionSources(series)[0]
    row, off = sv.readRows(source, [cut(), cut(center=(100, 100))])
    # the image starts 4 um left of the object
    assert np.flatnonzero(row.inside)[0] == pytest.approx(60, abs=1)
    assert off.problem == sv.OFF_IMAGE and not off.inside.any()


def test_a_row_is_the_average_across_the_band(series, tmp_path):
    # stripes one pixel wide along the cut: any one line is all dark or all bright
    lines = np.indices((SIZE, SIZE))
    for axis, stripes in ((sv.ALONG_X, lines[0]), (sv.ALONG_Y, lines[1])):
        savePNG(tmp_path / "stripes.png", (stripes % 2 * 200).astype(np.uint8))
        source = sv.sectionSources(series)[0]
        source.src_dir, source.src = str(tmp_path), "stripes.png"
        row, = sv.readRows(source, [cut(axis=axis, width=6.0)])
        assert row.inside.all() and np.ptp(row.values) == 0
        assert 60 < row.values[0] < 140


def test_a_section_with_malformed_brightness_is_a_gap_of_its_own(series):
    series.data["sections"][6]["bc_profiles"] = {"default": [5]}
    rows = rowsOf(series, cut())
    assert rows[6][0].problem == sv.BAD_BC and not rows[6][0].inside.any()
    assert all(rows[n][0].inside.any() for n in range(6))


def test_images_are_decoded_within_the_memory_limit(series):
    source = sv.sectionSources(series)[0]
    assert sv.imageBytes(source) == SIZE * SIZE * 4
    source.src_dir += "/images.zarr"
    assert sv.imageBytes(source) == 0
    source.src_dir = "nowhere"
    assert sv.imageBytes(source) == 0
    memory = sv.ImageMemory(10)
    entered = []

    def take(size):
        with memory.hold(size):
            entered.append(size)

    with memory.hold(4):
        with memory.hold(6):
            waiting = threading.Thread(target=take, args=(99,))
            waiting.start()
            waiting.join(0.1)
            assert entered == []
    waiting.join(10)
    assert entered == [99] and memory.used == 0


@pytest.mark.parametrize("name", ["Grayscale8", "Grayscale16", "RGB32", "ARGB32", "RGBA64", "RGBA32FPx4"])
def test_no_image_takes_more_memory_than_is_kept_for_it(series, tmp_path, monkeypatch, name):
    path = str(tmp_path / "a.tif")
    image = QImage(64, 64, getattr(QImage.Format, f"Format_{name}"))
    image.fill(QColor(120, 30, 80, 100))
    assert image.save(path)
    assert QImage(path).depth() == image.depth()
    source = sv.sectionSources(series)[0]
    source.src_dir, source.src = str(tmp_path), "a.tif"
    # the file's image and all that is made from it, as if none went before the end
    made, convert = [QImage(path).sizeInBytes()], QImage.convertToFormat

    def counted(self, *args):
        result = convert(self, *args)
        made.append(result.sizeInBytes())
        return result

    section = sv._Section(source)
    monkeypatch.setattr(QImage, "convertToFormat", counted)
    assert sv.ImageLayer(section, section.series).image_found
    assert sum(made) <= sv.imageBytes(source)


## ------------------------------------------------------------------ the data

def contents(folder, field=None):
    """Every file under a folder. With a field: but for the file that says its
    series is in use, which it replaces every few seconds (markTime)."""
    found = {}
    mark = field and os.path.join(field.series.getwdir(), field.time)
    for root, _, files in os.walk(folder):
        for name in files:
            path = os.path.join(root, name)
            if path == mark:
                continue
            with open(path, "rb") as f:
                found[path] = hashlib.sha256(f.read()).hexdigest()
    return found


def test_reading_leaves_the_series_and_its_files_alone(series):
    folder = os.path.dirname(series.jser_fp)
    before, window = contents(folder), list(series.window)
    for n in series.sections:
        assert len(sv.objectOutlines(series, n, "d1")) == 1
    rowsOf(series, cut(), cut("local"))
    assert contents(folder) == before
    assert series.window == window and not series.modified


def test_the_sections_in_the_field_are_read_from_memory(series):
    section = series.loadSection(3)
    section.tforms["default"] = Transform([1, 0, 2, 0, 1, 0])
    section.removeTrace(section.contours["d1"][0], log_event=False)
    sources = sv.sectionSources(series, [section])
    assert sources[3].tforms["default"].tform[2] == 2
    assert sv.sectionSources(series)[3].tforms["default"].tform[2] == 0
    assert sv.objectOutlines(series, 3, "d1", [section]) == []
    assert len(sv.objectOutlines(series, 3, "d1")) == 1


## ---------------------------------------------------------------- the window

@pytest.fixture
def series_jser(made_up):
    """What `main_window` opens, in these tests."""
    return made_up


def wait(window, seconds=20):
    end = time.monotonic() + seconds
    while window.waiting and (window.paused or not window.stopped.is_set()):
        assert time.monotonic() < end, "the side view did not finish"
        QTest.qWait(5)


def settle(window, seconds=20):
    """Let the panel notice what changed, and read it."""
    end = time.monotonic() + seconds
    while window.update_timer.isActive() or window.redraw_timer.isActive() or not window.stopped.is_set():
        assert time.monotonic() < end, "the side view did not settle"
        QTest.qWait(5)


def started(window, seconds=20):
    """Wait until rows are to be read."""
    end = time.monotonic() + seconds
    while not window.waiting:
        assert time.monotonic() < end, (
            f"no read started: update timer {window.update_timer.isActive()}, "
            f"redraw timer {window.redraw_timer.isActive()}, paused {window.paused}"
        )
        QTest.qWait(5)


def allSent(window):
    """Wait until the threads have sent every row. None is shown before the
    events are let in."""
    together = threading.Barrier(gui.MAX_READERS)
    for thread in [window.readers.submit(together.wait) for _ in range(gui.MAX_READERS)]:
        thread.result(20)


def allRead(window):
    return all(row is not None for picture in window.pictures.values() for row in picture.rows)


def holdReads(monkeypatch):
    """Hold the reading threads until the event this gives is set. No time
    limit, so set it in a `finally`."""
    gate = threading.Event()
    real = gui.readRows

    def held(source, cuts):
        gate.wait()
        return real(source, cuts)

    monkeypatch.setattr(gui, "readRows", held)
    return gate


@pytest.fixture
def opened(main_window):
    main_window.changeSection(3)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.sideview_act.trigger()
    wait(main_window.side_view)
    yield main_window.side_view
    main_window.side_view.cancel()


def test_it_opens_on_the_shown_alignment_beside_the_objects_own(opened):
    assert opened.left.currentData() == "default"
    assert opened.right.currentData() == "local"
    assert opened.windowTitle() == "Side view: d1"
    assert (opened.first.value(), opened.last.value()) == (0, SECTIONS - 1)
    assert opened.right.currentText() == "local (set for this object)"
    assert [title.text() for title in opened.titles.values()] == ["Left–right cut", "Up–down cut"]
    assert "default: along x, at y = 6.00 µm" in opened.titles[sv.ALONG_X].toolTip()
    assert "local: along y, at x = 4.00 µm" in opened.titles[sv.ALONG_Y].toolTip()
    for picture in opened.pictures.values():
        assert all(row.inside.any() for row in picture.rows)


def test_the_marks_sit_on_the_edges_in_the_image(opened):
    for picture in opened.pictures.values():
        for row, marks in zip(picture.rows, picture.marks):
            assert edges(row)[:2] == pytest.approx(marks, abs=2 * COLUMN)


def test_it_is_docked_at_the_right_with_most_of_the_width_left_to_the_field(main_window):
    main_window.resize(1440, 860)
    main_window.openSideView()
    opened = main_window.side_view
    wait(opened)
    assert not opened.isFloating() and opened.isVisible()
    assert main_window.dockWidgetArea(opened) == Qt.RightDockWidgetArea
    assert opened.width() < main_window.field.width()
    left = main_window.field.mapTo(main_window, QPoint(0, 0)).x()
    assert opened.x() >= left + main_window.field.width()


def test_the_rows_fill_the_panel_and_follow_its_height(opened, main_window):
    """No empty space under the cuts, and nothing to scroll."""
    assert opened.stretch.currentText().startswith("Fit panel")
    heights = []
    for height in (900, 700):
        main_window.resize(main_window.width(), height)
        QTest.qWait(50)
        lowest = opened.pictures[0, sv.ALONG_Y]
        end = lowest.mapTo(opened.scroll.viewport(), QPoint(0, lowest.height())).y()
        assert 0 <= opened.scroll.viewport().height() - end < 20
        assert opened.scroll.verticalScrollBar().maximum() == 0
        heights.append(lowest.height())
    assert heights[0] > heights[1]


def test_both_alignments_fit_however_narrow_the_panel(opened, main_window):
    main_window.resizeDocks([opened], [50], Qt.Horizontal)
    QTest.qWait(50)
    view = opened.scroll.viewport()
    right = opened.pictures[1, sv.ALONG_X]
    assert right.mapTo(view, QPoint(right.width(), 0)).x() <= view.width()


def test_many_rows_keep_a_height_that_can_be_clicked(qapp):
    from PyReconstruct.modules.gui.popup.side_view import LEAST_ROW, CutPicture
    picture = CutPicture()
    picture.resize(300, 100)
    picture.setStretch(None)
    picture.setRoom(200)
    picture.setCut(cut(), list(range(100)), [0.05] * 100)
    assert picture.height() - picture.AXIS == LEAST_ROW * 100
    # and thick sections are never drawn flatter than to scale
    picture.setCut(cut(), list(range(100)), [0.5] * 100)
    assert picture.fitTimes() == ""
    assert picture.height() - picture.AXIS == pytest.approx(50 / WIDTH * picture.pictureWidth(), abs=1)


def test_an_arrow_points_at_the_section_the_field_shows(opened, main_window):
    def pointed():
        return {picture.current for picture in opened.pictures.values()}

    def arrowRow(gutter):
        """The row the arrow's tip is at, read from the drawn numbers."""
        color = gutter.palette().windowText().color()
        image = gutter.grab().toImage()
        ratio = image.devicePixelRatio()
        x = int((gutter.ARROW - 7) * ratio)
        ys = [y for y in range(image.height()) if image.pixelColor(x, y) == color]
        # the numbers and their ticks leave this column alone but for the arrow
        assert max(ys) - min(ys) < 14 * ratio
        return gutter.picture.rowAt(np.mean(ys) / ratio)

    assert pointed() == {3}
    main_window.changeSection(5)
    assert pointed() == {5}
    assert [arrowRow(gutter) for gutter in opened.gutters.values()] == [5, 5]
    opened.last.setValue(4)
    opened.redraw()
    wait(opened)
    assert pointed() == {None}


def test_a_click_on_a_row_gives_the_keys_back_to_the_field(opened, main_window, monkeypatch):
    """Without it the arrow keys would go on changing a number in the panel."""
    given = []
    monkeypatch.setattr(main_window.field, "setFocus", lambda: given.append(True))
    opened.goToSection(5)
    assert given == [True]


def test_closed_from_its_tab_beside_a_list_and_opened_again(opened, main_window):
    main_window.field.openList(list_type="object")
    objects = main_window.field.table_manager.tables["object"][0]
    main_window.tabifyDockWidget(objects, opened)
    opened.raise_()
    QTest.qWait(50)
    bar = next(
        b for b in main_window.findChildren(QTabBar) if b.count() == 2 and b.parent() is main_window
    )
    index = next(i for i in range(2) if bar.tabText(i) == opened.windowTitle())
    close = bar.tabButton(index, QTabBar.RightSide) or bar.tabButton(index, QTabBar.LeftSide)
    assert close is not None  # a click on None ends the process
    QTest.mouseClick(close, Qt.LeftButton)
    QTest.qWait(50)
    assert opened.isHidden()
    assert objects.isVisible() and objects.titleBarWidget() is None
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    assert opened.isVisible() and main_window.side_view is opened


def test_the_menu_of_panels_does_not_list_it(opened, main_window):
    """It would come back with the place it had in the series before."""
    main_window.field.openList(list_type="object")
    menu = main_window.createPopupMenu()
    shown = [action.text() for action in menu.actions() if action.isVisible()]
    assert shown and opened.windowTitle() not in shown


def test_the_arrow_after_the_series_is_saved_under_another_name(opened, main_window, tmp_path, monkeypatch):
    from PyReconstruct.modules.gui.main.main_window import FileDialog
    monkeypatch.setattr(FileDialog, "get", lambda *a, **k: str(tmp_path / "RENAMED.jser"))
    main_window.saveAsToJser()
    assert main_window.series.sections[4] == "RENAMED.4"
    opened.goToSection(4)
    assert {picture.current for picture in opened.pictures.values()} == {4}


def test_a_thin_section_has_a_row_to_click(qapp):
    from PyReconstruct.modules.gui.popup.side_view import CutPicture
    picture = CutPicture()
    picture.resize(200, 100)
    picture.setRoom(200)
    picture.setStretch(None)
    for last in (0.05, 0.005):
        picture.setCut(cut(), list(range(100)), [0.05] * 99 + [last])
        rows = {picture.rowAt(y) for y in range(picture.AXIS, picture.height())}
        assert rows >= set(range(100)), last


def test_a_number_left_in_a_box_does_not_read_after_closing(opened, main_window):
    main_window.activateWindow()
    opened.first.setFocus()
    opened.first.selectAll()
    QTest.keyClicks(opened.first, "2")
    main_window.series.modified = False
    main_window._releaseClosedSeries()
    opened.redrawSoon()  # as the box does when closing takes the focus from it
    QTest.qWait(400)
    assert not opened.redraw_timer.isActive()
    assert opened.isHidden() and not opened.sources


def test_a_click_on_a_row_goes_to_its_section(opened, main_window):
    picture = opened.pictures[1, sv.ALONG_X]
    y = picture.AXIS + (5 + 0.5) * 0.05 * picture.rowScale()
    QTest.mouseClick(picture, Qt.LeftButton, Qt.NoModifier, QPoint(200, round(y)))
    assert main_window.field.section.n == 5
    # the scale above the rows is not a row
    QTest.mouseClick(picture, Qt.LeftButton, Qt.NoModifier, QPoint(200, 3))
    assert main_window.field.section.n == 5


@pytest.mark.parametrize("ratio", [1, 1.25, 1.5, 1.75, 2])
def test_a_click_goes_to_the_row_that_is_drawn_there(opened, monkeypatch, ratio):
    """In the whole window, where a picture can start between two lines of the
    screen, at every line that shows."""
    from PyReconstruct.modules.gui.popup.side_view import CutPicture
    monkeypatch.setattr(CutPicture, "devicePixelRatioF", lambda self: ratio)
    opened.marks.setChecked(False)
    opened.stretch.setCurrentIndex(opened.stretch.findData(20))
    opened.setFloating(True)
    opened.resize(640, 380)
    bar, view = opened.scroll.verticalScrollBar(), opened.scroll.viewport()
    end = time.monotonic() + 10
    while bar.maximum() < 20:
        assert time.monotonic() < end, "there is nothing to scroll"
        QTest.qWait(5)
    top = view.mapTo(opened, QPoint(0, 0)).y()
    clicked, seen, starts = [], set(), set()
    for picture in opened.pictures.values():
        picture.clicked.disconnect()
        picture.clicked.connect(clicked.append)
        picture.setCurrent(None)  # its line would hide the row
        for i in range(SECTIONS):
            picture.setRow(i, sv.Row(np.full(sv.COLUMNS, 20 * (i + 1), np.uint8), np.ones(sv.COLUMNS, bool)), [])
    for at in {0, 1, 2, 3, bar.maximum() // 2, bar.maximum()}:
        bar.setValue(at)
        image = QImage(round(opened.width() * ratio), round(opened.height() * ratio), QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(ratio)
        opened.render(image)
        for picture in opened.pictures.values():
            origin = picture.mapTo(opened, QPoint(0, 0))
            starts.add((origin.y() + picture.AXIS) * ratio % 1)
            first = max(origin.y() + picture.AXIS, top) * ratio
            end = min(origin.y() + picture.height(), top + view.height()) * ratio
            for line in range(int(first) + 1, int(end) - 1):
                drawn = image.pixelColor(int((origin.x() + 100) * ratio), line).red() // 20 - 1
                y = line / ratio - origin.y()
                clicked.clear()
                where = QPointF(100, y)
                for kind, held in ((QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.NoButton)):
                    QApplication.sendEvent(picture, QMouseEvent(
                        kind, where, picture.mapToGlobal(where), Qt.LeftButton, held, Qt.NoModifier,
                    ))
                assert clicked == [drawn], (at, line)
                assert f"Section {drawn}," in picture.describe(100, y)
                seen.add(drawn)
    assert seen == set(range(SECTIONS))
    assert ratio in (1, 2) or len(starts) > 1


def test_a_click_does_not_go_on_while_a_transform_is_recorded(opened, main_window):
    main_window.field.setPropagationMode(True)
    opened.goToSection(5)
    assert main_window.field.section.n == 3
    assert "End propagation recording first" in opened.message
    main_window.field.setPropagationMode(False)
    opened.goToSection(5)
    assert main_window.field.section.n == 5


def addNear(main_window, away):
    """Give the object a second trace on the shown section."""
    section = main_window.field.section
    other = section.contours["d1"][0].copy()
    other.points = [(x, y + away) for x, y in other.points]
    section.addTrace(other, log_event=False)
    main_window.field.saveState()


def pageAway(main_window):
    """Far enough for section 3 to be read again, and back."""
    for n in (5, 6, 3):
        main_window.changeSection(n)


def redrawn(window):
    window.redraw_button.click()
    wait(window)


def centers(window):
    return {key: cut.center for key, cut in window.cuts.items()}


def allAt(window, place):
    return len(window.cuts) == 4 and all(c == pytest.approx(place) for c in centers(window).values())


def move(field, trace, dy):
    field.section.selected_traces = [trace]
    field.section.translateTraces(0, dy)


def delete(field, trace):
    field.section.selected_traces = [trace]
    field.section.deleteTraces()


def rename(field, trace):
    field.section.editTraceAttributes([trace], "other", None, None, None)


def swap(field, first, second):
    move(field, first, 3)
    move(field, second, -3)


EDITS = {
    "move": lambda field, first, second: move(field, first, 2),
    "delete": lambda field, first, second: delete(field, first),
    "rename": lambda field, first, second: rename(field, first),
    "swap": swap,
    "delete both": lambda field, first, second: (delete(field, first), delete(field, second)),
}


@pytest.mark.parametrize("paged", [False, True])
@pytest.mark.parametrize("edit", list(EDITS))
def test_redraw_reads_again_and_never_moves_the_cuts(opened, main_window, edit, paged):
    field = main_window.field
    addNear(main_window, 3)
    redrawn(opened)
    place = centers(opened)
    assert allAt(opened, OBJECT)
    if paged:
        pageAway(main_window)
    first, second = sorted(field.section.contours["d1"], key=lambda t: t.getCentroid()[1])
    EDITS[edit](field, first, second)
    field.saveState()

    def check():
        traces = list(field.section.contours.get("d1", ()))
        for selected in ([], traces[:1], traces[-1:]):
            field.section.selected_traces = selected
            redrawn(opened)
            assert centers(opened) == place
            assert opened.message == ""
            assert opened.hint == "Click a row to go to that section. Hatched: no image there."
        # the marks are where the traces are now
        for (column, axis), picture in opened.pictures.items():
            across = 1 - axis
            crossed = sum(low < OBJECT[across] < high for low, high in (t.getBounds()[across::2] for t in traces))
            assert len(picture.marks[3]) == 2 * crossed

    check()
    field.undoState()
    check()
    field.undoState(redo=True)
    check()


def test_only_choosing_side_view_again_moves_the_cuts(opened, main_window):
    field = main_window.field
    move(field, field.section.contours["d1"][0], 4)
    redrawn(opened)
    button, clicks = opened.redraw_button, []
    button.clicked.connect(lambda: clicks.append(centers(opened)))
    QTest.mousePress(button, Qt.LeftButton)
    QTest.qWait(QApplication.doubleClickInterval() + 50)
    QTest.mouseRelease(button, Qt.LeftButton)
    assert len(clicks) == 1 and allAt(opened, OBJECT)
    # a double click: Qt sends the second press as one of its own kind
    QTest.mouseClick(button, Qt.LeftButton)
    assert len(clicks) == 2 and allAt(opened, OBJECT)
    QTest.mouseDClick(button, Qt.LeftButton)
    QTest.mouseRelease(button, Qt.LeftButton)
    assert len(clicks) == 3 and allAt(opened, OBJECT)
    opened.width_um.setValue(8)
    end = time.monotonic() + 10
    while opened.redraw_timer.isActive() or opened.waiting:
        assert time.monotonic() < end, "it was not drawn again"
        QTest.qWait(10)
    assert opened.cuts[1, sv.ALONG_X].width == 8 and allAt(opened, OBJECT)
    opened.redraw()               # one read replaces another
    opened.redraw()
    assert allAt(opened, OBJECT)
    opened.cancel_button.click()
    assert opened.message.startswith("Canceled") and allAt(opened, OBJECT)
    main_window.sideview_act.trigger()
    wait(opened)
    assert opened.cuts[0, sv.ALONG_X].center == pytest.approx((4, 10))


def test_a_redraw_never_moves_the_cuts(main_window):
    x, y = OBJECT
    main_window.changeSection(MOVED_X)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    assert window.cuts[1, sv.ALONG_X].center == pytest.approx((x, y))
    assert window.cuts[0, sv.ALONG_X].center == pytest.approx((x + STEP_X, y))
    # nor does its own section when it is moved: its row alone changes
    section.tforms["default"] = Transform([1, 0, 1, 0, 1, 2])
    redrawn(window)
    assert window.cuts[0, sv.ALONG_X].center == pytest.approx((x + STEP_X, y))
    main_window.openSideView()
    wait(window)
    assert window.cuts[0, sv.ALONG_X].center == pytest.approx((x + 1, y + 2))


@pytest.mark.parametrize("selected", [False, True])
def test_a_new_pixel_size_keeps_the_place(main_window, selected):
    main_window.changeSection(MOVED_X)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]] if selected else []
    x, y = section.tform.map(*OBJECT)
    main_window.series.window = [x - 2, y - 2, 4, 4]
    main_window.openSideView()
    window = main_window.side_view
    window.right.setCurrentIndex(window.right.findData("local"))
    window.left.setCurrentIndex(window.left.findData("default"))
    redrawn(window)
    main_window.saveAllData()

    def check(mag):
        ratio = mag / MAG
        assert window.sources[MOVED_X].mag == pytest.approx(mag)
        assert window.cuts[0, sv.ALONG_X].center == pytest.approx((x * ratio, y * ratio))
        for key, picture in window.pictures.items():
            # the square the cuts were centered on, where the image has it
            assert edges(picture.rows[MOVED_X])[:2] == pytest.approx([e * ratio for e in square[key]], abs=3 * COLUMN)

    square = {key: edges(picture.rows[MOVED_X])[:2] for key, picture in window.pictures.items()}
    assert all(low < -0.9 and high > 0.9 for low, high in square.values())
    check(MAG)
    main_window.field.setMag(1.3 * MAG)
    redrawn(window)
    check(1.3 * MAG)
    main_window.field.seriesUndo()
    redrawn(window)
    check(MAG)
    main_window.field.seriesUndo(redo=True)
    redrawn(window)
    check(1.3 * MAG)


@pytest.mark.parametrize("begun", [False, True])
def test_a_read_that_the_pixel_size_changes_under_has_the_new_one(opened, main_window, monkeypatch, begun):
    """It stops at the first row that a thread takes during the change. If each
    thread had begun a row before the change, no row stops it: they come with
    the old size, and every row is read again."""
    main_window.saveAllData()
    pause, paused = opened._pause, []
    monkeypatch.setattr(opened, "_pause", lambda: (
        paused.append(all(row is None for picture in opened.pictures.values() for row in picture.rows)), pause(),
    ))
    go, rows = threading.Event(), threading.Semaphore(0)
    if begun:
        read = gui.readRows
        monkeypatch.setattr(gui, "readRows", lambda *row: (rows.release(), go.wait(), read(*row))[-1])
    else:
        busy, change = opened._busy, Section.setMag

        def asked():
            now = busy()
            if threading.current_thread() is not threading.main_thread():
                rows.release()
            return now

        def changing(section, mag):
            if not go.is_set():
                go.set()
                assert rows.acquire(timeout=20)  # by now a thread took a row
            change(section, mag)

        monkeypatch.setattr(opened, "_busy", asked)
        monkeypatch.setattr(Section, "setMag", changing)
        for _ in range(gui.MAX_READERS):
            opened.readers.submit(go.wait)
    try:
        opened.redraw()
        if begun:
            assert all([rows.acquire(timeout=20) for _ in range(gui.MAX_READERS)])
        main_window.field.setMag(1.5 * MAG)
    finally:
        go.set()
    settle(opened)
    # stopped once, and with not one row of the old size
    assert paused == ([] if begun else [True])
    assert allAt(opened, [1.5 * v for v in OBJECT]) and allRead(opened)
    assert opened.message == ""


def test_a_row_waits_while_the_lists_refresh(opened, main_window, monkeypatch):
    errors = []                   # not in an error box, which would wait for a click
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    opened.redraw()
    allSent(opened)  # every row is sent, none is shown yet
    data = main_window.series.data.data
    index, data["sections"] = data["sections"], {}
    QTest.qWait(100)
    data["sections"] = index
    assert not errors and len(opened.waiting) == SECTIONS
    wait(opened)
    assert all(row is not None for row in opened.pictures[0, sv.ALONG_X].rows)


@pytest.fixture
def watched(opened, monkeypatch):
    """The window, with every redraw that starts to read, and every error."""
    opened.errors, opened.reads = [], []
    monkeypatch.setattr(sys, "excepthook", lambda *error: opened.errors.append(error))
    start = opened._startReading
    monkeypatch.setattr(opened, "_startReading", lambda *a, **k: (opened.reads.append(1), start(*a, **k)))
    return opened


def drawnOnce(window):
    """Let the redraw that waits come, and check that it is the only one."""
    end = time.monotonic() + 20
    while window.redraw_timer.isActive():
        assert time.monotonic() < end, "the redraw still waits"
        QTest.qWait(5)
    wait(window)
    QTest.qWait(50)
    assert not window.errors and window.reads == [1]


@pytest.mark.parametrize("asked", ["a control", "Redraw"])
def test_a_redraw_waits_while_the_lists_refresh(watched, main_window, asked):
    watched.width_um.setValue(8)
    if asked == "Redraw":
        watched.redraw_timer.stop()
        QTimer.singleShot(0, watched.redraw_button.click)
    else:
        watched.redraw_timer.start(0)  # due once the progress window lets it in
    main_window.field.table_manager.refresh()
    assert not watched.errors and not watched.reads
    drawnOnce(watched)
    assert (watched.left.currentData(), watched.right.currentData()) == ("default", "local")
    assert allAt(watched, OBJECT) and all(c.width == 8 for c in watched.cuts.values())
    assert all(row is not None for picture in watched.pictures.values() for row in picture.rows)


def test_a_redraw_waits_while_the_pixel_size_changes(watched, main_window):
    before = {key: [edges(row)[:2] for row in p.rows] for key, p in watched.pictures.items()}
    main_window.saveAllData()
    watched.last.setValue(5)
    watched.redraw_timer.start(0)
    main_window.field.setMag(1.5 * MAG)
    drawnOnce(watched)
    assert [source.mag for source in watched.sources.values()] == pytest.approx([1.5 * MAG] * 6)
    for key, picture in watched.pictures.items():
        assert picture.numbers == [0, 1, 2, 3, 4, 5]
        for row, old in zip(picture.rows, before[key]):
            assert edges(row)[:2] == pytest.approx(1.5 * old, abs=3 * COLUMN)


def test_a_redraw_comes_after_a_pass_that_fails(watched, main_window, monkeypatch):
    real = Section.setMag

    def fails(section, mag):
        if section.n == 4:
            raise OSError("no space left")
        real(section, mag)

    monkeypatch.setattr(Section, "setMag", fails)
    main_window.saveAllData()
    watched.redraw_timer.start(0)
    with pytest.raises(OSError, match="no space left"):
        main_window.field.setMag(1.5 * MAG)
    drawnOnce(watched)
    now = main_window.series.data["sections"]
    mags = {n: source.mag for n, source in watched.sources.items()}
    assert mags == {n: now[n]["mag"] for n in now} and len(set(mags.values())) == 2


@pytest.mark.parametrize("end", ["Cancel", "close", "close the series"])
def test_a_redraw_that_waits_for_a_pass_can_be_dropped(watched, main_window, end):
    watched.redraw_timer.start(0)
    main_window.field.table_manager.refresh()
    assert watched.redraw_timer.isActive()
    if end == "Cancel":
        watched.cancel_button.click()
    elif end == "close":
        watched.close()
    else:
        main_window.series.modified = False
        main_window._releaseClosedSeries()
    QTest.qWait(100)
    assert not watched.redraw_timer.isActive()
    assert not watched.errors and not watched.reads


def test_an_alignment_without_the_section_is_not_cut_elsewhere(opened, main_window):
    del main_window.field.section.tforms["local"]
    redrawn(opened)
    assert set(opened.cuts) == {(0, sv.ALONG_X), (0, sv.ALONG_Y)}
    assert opened.message == '"local" has no transform on section 3.'
    assert opened.pictures[1, sv.ALONG_X].numbers == []
    assert opened.cuts[0, sv.ALONG_X].center == pytest.approx(OBJECT)


@pytest.mark.parametrize("selected", [False, True])
def test_with_its_section_deleted_it_asks_to_be_opened_again(main_window, selected):
    main_window.changeSection(3)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]] if selected else []
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    for n in (5, 6):              # the field holds the one before too
        main_window.changeSection(n)
    main_window.saveAllData()
    window.series.deleteSections([3])
    window.series.data.refresh()
    main_window.field.reload(clear_states=True)
    for first in (0, 1):
        window.first.setValue(first)
        redrawn(window)
        assert not window.cuts and window.pictures[0, sv.ALONG_X].numbers == []
        assert window.message == (
            "The section the cuts went through is no longer in the series. "
            "Select a trace and choose Side view again."
        )
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    wait(window)
    assert window.cuts and "no longer" not in window.message


def test_redraw_after_the_last_section_shown_is_deleted(opened, main_window):
    opened.first.setValue(SECTIONS - 1)
    redrawn(opened)
    assert opened.pictures[1, sv.ALONG_X].numbers == [SECTIONS - 1]
    main_window.saveAllData()
    opened.series.deleteSections([SECTIONS - 1])
    opened.series.data.refresh()
    redrawn(opened)
    assert opened.pictures[1, sv.ALONG_X].numbers == [SECTIONS - 2]


@pytest.mark.parametrize("change", ["delete", "rename"])
def test_redraw_says_when_the_object_is_gone(opened, main_window, change):
    main_window.saveAllData()
    if change == "delete":
        opened.series.deleteObjects(["d1"])
    else:
        opened.series.editObjectAttributes(["d1"], name="other")
    main_window.field.reload()
    opened.redraw()
    wait(opened)
    assert allAt(opened, OBJECT)
    assert not any(any(picture.marks) for picture in opened.pictures.values())
    gone = '"d1" is no longer in the series, so it is not marked.'
    assert opened.message == gone
    # also after a canceled read, and after the pointer was on a row
    opened.redraw()
    opened.cancel_button.click()
    assert opened.message == f"{gone} Canceled: {SECTIONS} of {SECTIONS} sections were not read."
    picture = opened.pictures[1, sv.ALONG_X]
    picture.hovered.emit("Section 3")
    assert opened.status.text() == "Section 3"
    assert opened.message_label.text() == opened.message and not opened.warning.isHidden()
    picture.hovered.emit("")
    assert opened.status.text() == opened.hint
    # and it goes once another trace is chosen
    main_window.field.section.selected_traces = []
    main_window.openSideView()
    wait(opened)
    assert "d1" not in opened.message


def insertSection(main_window, at):
    """As the Section list does it."""
    main_window.saveAllData()
    renumbered = main_window.series.insertSection(at, "blank.png", MAG, 0.05)
    main_window.series.data.refresh()
    main_window.field.reload(clear_states=True)
    return renumbered


def test_rows_follow_their_section_when_sections_are_renumbered(opened, main_window):
    insertSection(main_window, 2)
    opened.goToSection(5)
    assert main_window.field.section.src == "s5.png"
    assert "This row is section 6 now" in opened.message
    opened.redraw()
    wait(opened)
    assert opened.near == 4 and opened.sources[4].src == "s3.png"
    assert opened.cuts[1, sv.ALONG_X].center == pytest.approx(OBJECT)
    opened.goToSection(6)
    assert main_window.field.section.src == "s5.png"
    main_window.saveAllData()
    opened.series.deleteSections([1])
    opened.goToSection(1)
    assert "Section 1 is no longer in the series" in opened.message


def test_a_read_stops_when_the_sections_are_renumbered(opened, main_window):
    opened.redraw()
    insertSection(main_window, 0)
    while not opened.paused:
        QTest.qWait(1)
    # no row has the traces of the section that has its number now
    assert not any(row for picture in opened.pictures.values() for row in picture.rows)
    settle(opened)
    picture = opened.pictures[1, sv.ALONG_X]
    assert picture.numbers == list(range(1, SECTIONS + 1)) and opened.files == main_window.series.sections
    assert all(row.inside.any() for row in picture.rows)


@pytest.mark.parametrize("mark_due", [False, True])
def test_the_window_changes_nothing(main_window, monkeypatch, mark_due):
    main_window.changeSection(3)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.saveAllData()
    series, folder = main_window.series, os.path.dirname(main_window.series.jser_fp)
    def middle():
        x, y, w, h = series.window
        return x + w / 2, y + h / 2
    shown = middle()
    state = (series.alignment, series.modified, section.isModified())
    before = contents(folder, main_window.field)
    main_window.openSideView()
    window = main_window.side_view
    if mark_due:
        # the field says again that the series is in use, a few seconds later
        later, was = str(round(time.time()) + 5), main_window.field.time
        monkeypatch.setattr(field_widget_4_data, "time", SimpleNamespace(time=lambda: int(later)))
        main_window.field.markTime()
        there = os.listdir(series.getwdir())
        assert window.waiting and later in there and was not in there
    wait(window)
    window.width_um.setValue(4)
    window.right.setCurrentIndex(window.right.findData("no-alignment"))
    window.stretch.setCurrentIndex(3)
    window.redraw()
    wait(window)
    assert contents(folder, main_window.field) == before
    assert (series.alignment, series.modified, section.isModified()) == state
    # the field is narrower beside the panel, as beside a list
    assert middle() == pytest.approx(shown)


def test_the_height_can_be_to_scale_and_its_box_says_how_high_it_is_else(opened, main_window):
    picture = opened.pictures[0, sv.ALONG_X]
    to_scale = SECTIONS * 0.05 / WIDTH * picture.pictureWidth()
    times = (picture.height() - picture.AXIS) / to_scale
    assert opened.stretch.itemText(0) == f"Fit panel ({times:.1f}×)"
    main_window.resize(main_window.width(), 600)
    QTest.qWait(50)
    assert opened.stretch.itemText(0) != f"Fit panel ({times:.1f}×)"
    opened.stretch.setCurrentIndex(opened.stretch.findText("To scale"))
    assert picture.height() - picture.AXIS == pytest.approx(to_scale, abs=1)
    opened.stretch.setCurrentIndex(opened.stretch.findData(5))
    assert picture.height() - picture.AXIS == pytest.approx(5 * to_scale, abs=1)


def test_one_alignment_alone(opened):
    opened.right.setCurrentIndex(0)
    opened.redraw()
    wait(opened)
    assert set(opened.cuts) == {(0, sv.ALONG_X), (0, sv.ALONG_Y)}
    assert opened.pictures[1, sv.ALONG_X].isHidden()


def test_with_nothing_selected_it_cuts_the_middle_of_the_view(main_window):
    main_window.changeSection(MOVED_X)
    main_window.series.window = [2, 4, 4, 4]
    main_window.field.section.selected_traces = []
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    assert window.name is None and not window.marks.isEnabled()
    assert window.left.currentData() == "default" and window.right.currentData() is None
    assert window.cuts[0, sv.ALONG_X].center == pytest.approx((4, 6))
    assert all(marks == [] for marks in window.pictures[0, sv.ALONG_X].marks)


def test_an_alignment_the_series_lost_is_named_and_not_used(main_window):
    main_window.series.setAttr("d1", "alignment", "deleted one")
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    assert window.left.currentData() == "default"
    assert '"deleted one" is not in the series' in window.message


def test_cancel_stops_and_late_rows_are_dropped(opened, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        opened.redraw()
        assert not opened.cancel_button.isHidden()
        opened.cancel_button.click()
        assert opened.message == f"Canceled: {SECTIONS} of {SECTIONS} sections were not read."
        assert opened.cancel_button.isHidden()
    finally:
        gate.set()
    QTest.qWait(50)
    assert all(row is None for row in opened.pictures[0, sv.ALONG_X].rows)
    opened.redraw()
    wait(opened)
    assert all(row is not None for row in opened.pictures[0, sv.ALONG_X].rows)


def test_cancel_also_drops_a_redraw_that_waits(opened):
    opened.redraw()
    opened.width_um.setValue(6)
    assert opened.redraw_timer.isActive()
    opened.cancel_button.click()
    assert not opened.redraw_timer.isActive()


def test_a_read_under_way_counts_for_the_next_redraw(opened, monkeypatch):
    gate, lock, now, most = threading.Event(), threading.Lock(), [0], [0]
    real = gui.readRows

    def held(source, cuts):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        gate.wait(10)
        try:
            return real(source, cuts)
        finally:
            with lock:
                now[0] -= 1

    monkeypatch.setattr(gui, "readRows", held)
    monkeypatch.setattr(gui, "IMAGE_MEMORY", sv.ImageMemory(1))
    try:
        for _ in range(3):
            opened.redraw()
            end = time.monotonic() + 10
            while not now[0]:
                assert time.monotonic() < end, "no read began"
                QTest.qWait(5)
        QTest.qWait(50)
        assert now == [1]
    finally:
        gate.set()
    wait(opened)
    assert most == [1]
    assert all(row is not None for row in opened.pictures[0, sv.ALONG_X].rows)


def test_rows_already_sent_when_it_is_canceled_are_dropped(opened):
    opened.redraw()
    allSent(opened)  # every row is sent, none is shown yet
    opened.cancel()
    QTest.qWait(50)
    assert all(row is None for row in opened.pictures[0, sv.ALONG_X].rows)
    assert len(opened.waiting) == SECTIONS


def test_it_closes_with_its_series(opened, main_window):
    opened.redraw()
    main_window.series.modified = False
    main_window._releaseClosedSeries()
    assert opened.isHidden() and opened.stopped.is_set()
    assert opened.sources == {} and opened.pictures[0, sv.ALONG_X].numbers == []


@pytest.mark.parametrize("beside", ["side view", "list"])
def test_tabs_let_go_of_a_closed_series_and_work_in_the_next(main_window, tmp_path, beside):
    """Qt keeps the empty tab bar, and what its signals were connected to held
    the closed series in memory."""
    window = main_window
    other = str(tmp_path / "other.jser")
    shutil.copyfile(window.series.jser_fp, other)

    def settle():
        QTest.qWait(50)
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()

    def tabs():
        window.field.openList(list_type="object")
        objects = window.field.table_manager.tables["object"][0]
        if beside == "list":
            window.field.openList(list_type="trace")
            second = window.field.table_manager.tables["trace"][0]
        else:
            window.openSideView()
            second = window.side_view
            window.tabifyDockWidget(objects, second)
            second.raise_()
        settle()
        return objects, second

    def close(dock):
        bar = next(
            b for b in window.findChildren(QTabBar) if b.count() == 2 and b.parent() is window
        )
        index = next(i for i in range(2) if bar.tabData(i) == getCppPointer(dock)[0])
        button = bar.tabButton(index, QTabBar.RightSide) or bar.tabButton(index, QTabBar.LeftSide)
        assert button is not None
        QTest.mouseClick(button, Qt.LeftButton)

    tabs()
    closed = weakref.ref(window.series)
    window.series.modified = False
    window.openSeries(jser_fp=other)
    settle()
    assert closed() is None

    objects, second = tabs()
    close(second)
    assert not second.isVisible() and objects.isVisible()


## --------------------------------------------------------------- how it reads

def grabbed(widget):
    """A widget as drawn: rows of (red, green, blue), a pixel each."""
    image = widget.grab().toImage().convertToFormat(QImage.Format_RGB32)
    ratio = image.devicePixelRatio()
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)
    step = int(ratio)
    return pixels[::step, :image.width():step, 2::-1].astype(int)


@pytest.fixture
def drawn(qapp):
    """A picture by itself: 60 sections, 12 pixels each."""
    from PyReconstruct.modules.gui.popup.side_view import CutPicture, SectionNumbers
    picture = CutPicture()
    picture.resize(300, 100)
    picture.setStretch(None)
    picture.setRoom(720)
    picture.setCut(cut(), list(range(100, 160)), [0.05] * 60)
    picture.gutter = SectionNumbers()
    picture.gutter.setPicture(picture)
    picture.gutter.resize(picture.gutter.width(), picture.height())
    return picture


def whole(gray, inside=True):
    values = np.full(sv.COLUMNS, gray, np.uint8)
    return sv.Row(values, np.full(sv.COLUMNS, inside), "")


def test_the_options_are_closed_at_first_and_stay_as_they_were_left(opened, main_window):
    assert opened.options.isHidden() and opened.options_button.text() == "View options"
    QTest.mouseClick(opened.options_button, Qt.LeftButton)
    assert opened.options.isVisible()
    for box in (opened.first, opened.last, opened.width_um, opened.stretch, opened.marks, opened.redraw_button):
        assert opened.options.isAncestorOf(box)
    opened.close()
    main_window.openSideView()
    assert opened.options.isVisible()
    QTest.mouseClick(opened.options_button, Qt.LeftButton)
    assert opened.options.isHidden()


def test_each_box_is_on_top_of_its_own_pictures(opened, main_window):
    main_window.resize(1440, 860)
    QTest.qWait(50)
    for column, box in enumerate((opened.left, opened.right)):
        picture = opened.pictures[column, sv.ALONG_X]
        assert box.mapTo(opened, QPoint(0, 0)).x() == picture.mapTo(opened, QPoint(0, 0)).x()
        assert box.width() == picture.width()


def test_with_the_objects_own_alignment_in_the_field_default_is_before_it(main_window):
    main_window.changeAlignment("local")
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    assert (window.left.currentData(), window.right.currentData()) == ("default", "local")


def test_the_numbers_are_round_and_the_current_one_is_always_there(drawn):
    gutter = drawn.gutter

    def numbers():
        return [n for n, *_ in gutter.shownNumbers()]

    high = gutter.fontMetrics().height()  # the numbers go as close as the font lets them
    drawn.setRoom(64 * high)
    gutter.resize(gutter.width(), drawn.height())
    assert numbers() == list(range(100, 160, 2))
    drawn.setRoom(24 * high)
    gutter.resize(gutter.width(), drawn.height())
    assert numbers() == list(range(100, 160, 5))
    drawn.setCurrent(133)
    # 135 would touch it, and is left out
    assert numbers() == [100, 105, 110, 115, 120, 125, 130, 133, 140, 145, 150, 155]
    drawn.setCurrent(135)
    assert numbers() == list(range(100, 160, 5))
    heights = [y for _, y, _ in gutter.shownNumbers()]
    assert min(np.diff(heights)) >= high
    clicked = []
    gutter.clicked.connect(clicked.append)
    for n, y, _ in gutter.shownNumbers():
        QTest.mouseClick(gutter, Qt.LeftButton, pos=QPoint(20, round(y)))
        assert clicked.pop() == n


@pytest.mark.parametrize("numbers, last, current, room", [
    (range(100, 200), 0.001, 199, 0),    # the current one, at a thin row
    (range(101, 201), 0.05, 150, 400),   # a round one, at rows of four lines
])
def test_a_click_on_a_number_goes_to_the_section_it_names(drawn, numbers, last, current, room):
    """Wherever it is printed: the last one is moved up to be whole."""
    gutter = drawn.gutter
    drawn.setCut(cut(), list(numbers), [0.05] * 99 + [last])
    drawn.setRoom(room)
    gutter.resize(gutter.width(), drawn.height())
    drawn.setCurrent(current)
    clicked, hovered = [], []
    gutter.clicked.connect(clicked.append)
    gutter.hovered.connect(hovered.append)
    shown = gutter.shownNumbers()
    assert shown[-1][0] == numbers[-1] and shown[-1][1] < shown[-1][2]
    half = gutter.fontMetrics().height() // 2 - 1
    for n, y, row in shown:
        for x in (2, gutter.ARROW + 4, gutter.width() - gutter.TICK - 2):
            for dy in (-half, 0, half):
                at = QPoint(x, round(y) + dy)
                point = QPointF(at)
                QApplication.sendEvent(gutter, QMouseEvent(
                    QEvent.MouseMove, point, gutter.mapToGlobal(point), Qt.NoButton, Qt.NoButton, Qt.NoModifier,
                ))
                QTest.mouseClick(gutter, Qt.LeftButton, pos=at)
                assert clicked.pop() == n, (at, y, row)
                assert hovered[-1] == f"Section {n}"
    # the line at the edge is at the row itself, and between numbers there are rows
    middles = drawn.rowMiddles()
    for i in (0, 47, 98):
        QTest.mouseClick(gutter, Qt.LeftButton, pos=QPoint(gutter.width() - 3, int(middles[i])))
        assert clicked.pop() == numbers[i]


def test_a_click_needs_the_same_section_where_it_was_pressed(drawn):
    gutter, clicked = drawn.gutter, []
    drawn.clicked.connect(clicked.append)
    gutter.clicked.connect(clicked.append)
    middles = drawn.rowMiddles()
    # the row ends 6 lines below its middle
    at, near, far = (QPoint(3, int(y)) for y in (middles[20] + 4, middles[20] + 8, middles[40]))
    assert drawn.rowAt(near.y()) == 21
    for widget in (drawn, gutter):
        QTest.mousePress(widget, Qt.LeftButton, pos=at)
        QTest.mouseRelease(widget, Qt.LeftButton, pos=near)
        assert clicked == [drawn.numbers[20]]
        clicked.clear()
        QTest.mousePress(widget, Qt.LeftButton, pos=at)
        QTest.mouseRelease(widget, Qt.LeftButton, pos=far)
        QTest.mousePress(widget, Qt.LeftButton, pos=at)
        drawn.setCut(cut(), [n + 1 for n in drawn.numbers], [0.05] * len(drawn.numbers))
        QTest.mouseRelease(widget, Qt.LeftButton, pos=at)
        QTest.mousePress(widget, Qt.RightButton, pos=at)
        QTest.mouseRelease(widget, Qt.RightButton, pos=at)
        assert clicked == []


def test_the_current_number_is_bold(drawn, monkeypatch):
    gutter = drawn.gutter
    dark = (gutter.palette().windowText().color().lightness() < 128)

    def ink(n):
        """How much is written on the line of a number, past the arrow's lane."""
        y = {number: middle for number, middle, _ in gutter.shownNumbers()}[n]
        part = grabbed(gutter)[int(y) - 6:int(y) + 7, gutter.ARROW + 1:gutter.width() - 5].mean()
        return -part if dark else part

    drawn.setCurrent(120)
    plain = ink(140)
    drawn.setCurrent(140)
    assert ink(140) > plain


def test_a_line_crosses_every_picture_at_the_current_section(drawn):
    for i in range(60):
        drawn.setRow(i, whole(100), [])
    before = grabbed(drawn)
    drawn.setCurrent(130)
    changed = (grabbed(drawn) != before).any(axis=2)
    lines = np.flatnonzero(changed.any(axis=1))
    assert changed[lines].all() and 1 <= len(lines) <= 3
    assert {drawn.rowAt(y) for y in lines} == {30}


def test_no_image_and_not_read_look_unlike_tissue_and_each_other(drawn):
    drawn.setRow(0, whole(90), [])
    drawn.setRow(1, whole(0, inside=False), [])
    pixels = grabbed(drawn)

    def row(i):
        y = round(drawn.rowMiddles()[i])
        return pixels[y - 5:y + 5].reshape(-1, 3)

    tissue, gap, unread = row(0), row(1), row(2)
    assert np.ptp(tissue, axis=0).max() == 0
    # both have a pattern, that a print in gray keeps
    assert np.ptp(gap.mean(axis=1)) > 40 and np.ptp(unread.mean(axis=1)) > 40
    assert drawn.hasGap()
    # lines join corner to corner, dots stand alone
    def across(i):
        y = round(drawn.rowMiddles()[i])
        lines = pixels[y - 5:y + 4].mean(axis=2)
        return (lines > lines.min() + 30).any(axis=1)
    assert across(1).all() and not across(2).all()
    drawn.setRow(1, whole(90), [])
    assert not drawn.hasGap()


@pytest.mark.parametrize("color", [(255, 255, 0), (40, 0, 90)])
def test_a_mark_shows_on_any_gray(drawn, color):
    drawn.setMarkColor(QColor(*color))
    for gray in range(0, 256, 15):
        drawn.setRow(5, whole(gray), [0.0])
        y = round(drawn.rowMiddles()[5])
        around = grabbed(drawn)[y, 140:160].mean(axis=1)
        assert abs(around - gray).max() > 60


def test_the_hint_names_the_hatch_only_when_there_is_one(opened):
    assert opened.hint.endswith("Hatched: no image there.")
    opened.width_um.setValue(4)
    opened.redraw()
    wait(opened)
    assert opened.hint == opened.status.text() == "Click a row to go to that section."


def test_an_empty_range_says_what_to_change(opened, main_window):
    main_window.saveAllData()
    main_window.series.deleteSections([1, 2])
    opened.near, opened.near_file = 3, main_window.series.sections[3]
    opened._setRange(1, 2)
    opened.redraw()
    assert opened.message == "No sections in this range. Change Sections under View options."
    assert not opened.warning.isHidden() and opened.hint == ""


## ------------------------------------------------------------ never out of date

@pytest.fixture
def followed(opened, main_window, monkeypatch):
    """The panel at rest, with the sections it reads from then on."""
    settle(opened)
    opened.read = []
    real = gui.readRows
    monkeypatch.setattr(gui, "readRows", lambda source, cuts: (opened.read.append(source.n), real(source, cuts))[1])
    main_window.field.deselectAllTraces()
    unlock(main_window, 3)
    settle(opened)
    assert opened.read == []
    return opened


def unlock(main_window, n):
    """Show a section with its transform free to move. A series opens with
    every one locked."""
    main_window.changeSection(n)
    main_window.field.unlockSection()


def test_a_moved_section_is_read_again_and_no_other(followed, main_window):
    unlock(main_window, 5)
    settle(followed)
    assert followed.read == []
    before = edges(followed.pictures[0, sv.ALONG_X].rows[5])
    place = centers(followed)
    for _ in range(4):  # the arrow keys, held
        main_window.field.translate(0.1, 0)
    assert followed.read == [] and followed.update_timer.isActive()
    settle(followed)
    assert followed.read == [5]
    picture = followed.pictures[0, sv.ALONG_X]
    assert edges(picture.rows[5]) == pytest.approx(before + 0.4, abs=1.5 * COLUMN)
    assert picture.marks[5] == pytest.approx([-0.6, 1.4])
    # it was moved in the field's alignment alone
    assert followed.pictures[1, sv.ALONG_X].marks[5] == pytest.approx([-1.1, 1.1])
    assert centers(followed) == place and followed.progress.isHidden()
    for _ in range(4):
        main_window.field.undoState()
    settle(followed)
    assert followed.read == [5, 5] and picture.marks[5] == pytest.approx([-1, 1])


def test_the_section_of_the_cuts_moves_in_the_picture_too(followed, main_window):
    main_window.field.translate(0.5, 0)
    settle(followed)
    assert followed.read == [3] and allAt(followed, OBJECT)
    assert followed.pictures[0, sv.ALONG_X].marks[3] == pytest.approx([-0.5, 1.5])


def test_a_moved_trace_moves_its_marks_and_no_image_is_read(followed, main_window):
    field = main_window.field
    field.section.selected_traces = [field.section.contours["d1"][0]]
    field.translate(0.25, 0)
    settle(followed)
    assert followed.read == []
    assert followed.pictures[0, sv.ALONG_X].marks[3] == pytest.approx([-0.75, 1.25])
    field.undoState()
    settle(followed)
    assert followed.pictures[0, sv.ALONG_X].marks[3] == pytest.approx([-1, 1])


def test_a_new_brightness_is_drawn(followed, main_window):
    before = followed.pictures[0, sv.ALONG_X].rows[3].values.max()
    main_window.field.setBrightness(40)
    settle(followed)
    assert followed.read == [3]
    assert followed.pictures[0, sv.ALONG_X].rows[3].values.max() > before


def test_many_moved_sections_are_all_read_again(followed, main_window):
    series = main_window.series
    main_window.saveAllData()
    for n in (4, 5, 6):
        section = series.loadSection(n)
        section.tforms["default"] = Transform([1, 0, 0.3, 0, 1, 0])
        section.save()
    main_window.field.reload()
    settle(followed)
    assert sorted(followed.read) == [4, 5, 6]


def test_an_alignment_undone_and_done_again(followed, main_window):
    """The box gives way to another alignment, and takes the first one back."""
    series, field = main_window.series, main_window.field
    main_window.saveAllData()
    names = sorted(series.alignmentNames())
    series.modifyAlignments({**{a: a for a in names}, "moved": "default"}, field.series_states)
    field.reload()
    settle(followed)
    assert followed.right.findData("moved") > 0 and followed.read == []
    followed.right.setCurrentIndex(followed.right.findData("moved"))
    settle(followed)
    assert followed.cuts[1, sv.ALONG_X].alignment == "moved"
    field.seriesUndo()
    settle(followed)
    assert followed.right.findData("moved") == -1
    assert followed.cuts[1, sv.ALONG_X].alignment == "local"
    assert allRead(followed) and followed.message == ""
    field.seriesUndo(redo=True)
    settle(followed)
    assert followed.cuts[1, sv.ALONG_X].alignment == "moved"
    assert allRead(followed) and followed.message == ""


def test_renumbered_and_deleted_sections_are_followed(followed, main_window):
    insertSection(main_window, 2)
    settle(followed)
    picture = followed.pictures[1, sv.ALONG_X]
    assert picture.numbers == list(range(SECTIONS + 1)) and followed.near == 4
    assert picture.current == main_window.field.section.n
    assert picture.marks[2] == [] and picture.marks[4]
    main_window.saveAllData()
    main_window.series.deleteSections([1])
    main_window.field.reload(clear_states=True)
    settle(followed)
    assert 1 not in picture.numbers and picture.numbers[-1] == SECTIONS


def test_a_new_pixel_size_is_drawn_at_once(followed, main_window):
    main_window.saveAllData()
    main_window.field.setMag(1.5 * MAG)
    settle(followed)
    assert allAt(followed, [1.5 * v for v in OBJECT]) and allRead(followed)


def test_a_new_pixel_size_of_one_section_moves_the_place(followed, main_window):
    """The cuts go through a pixel of that section."""
    main_window.field.section.setMag(1.5 * MAG)
    main_window.field.saveState()
    main_window.field.generateView()
    settle(followed)
    assert followed.cuts[0, sv.ALONG_X].center == pytest.approx([1.5 * v for v in OBJECT])
    assert followed.sources[3].mag == pytest.approx(1.5 * MAG) and allRead(followed)


def test_a_new_thickness_makes_the_rows_higher(followed, main_window):
    picture = followed.pictures[0, sv.ALONG_X]
    assert picture.edges[-1] == pytest.approx(SECTIONS * 0.05)
    main_window.field.section.thickness = 0.1
    main_window.field.generateView()
    settle(followed)
    assert picture.edges[-1] == pytest.approx((SECTIONS + 1) * 0.05) and allRead(followed)
    # its row alone is twice as high, in each picture, and the images stay
    for shown in followed.pictures.values():
        assert np.diff(shown.edges) == pytest.approx([0.05] * 3 + [0.1] + [0.05] * (SECTIONS - 4))
    assert followed.read == [] and followed.sources[3].thickness == 0.1
    followed.first.setValue(2)
    settle(followed)
    assert picture.edges[-1] == pytest.approx((SECTIONS - 1) * 0.05)


def test_a_new_thickness_changes_the_scale_that_is_named(followed, main_window):
    main_window.resize(1100, 700)
    QTest.qWait(50)
    settle(followed)
    before, gutter = followed.stretch.itemText(0), followed.gutters[sv.ALONG_X]
    rows = [row for _, _, row in gutter.shownNumbers()]
    for section in (main_window.field.section, main_window.field.b_section):
        section.thickness = 1.0
    main_window.field.generateView()
    settle(followed)
    assert followed.stretch.itemText(0) not in (before, "Fit panel")
    assert [row for _, _, row in gutter.shownNumbers()] != rows and followed.read == []


def test_nothing_is_compared_while_hidden_or_while_the_series_is_busy(followed, main_window, monkeypatch):
    compared = []
    real = sv.sectionSource
    monkeypatch.setattr(sv, "sectionSource", lambda *a, **k: (compared.append(a[1]), real(*a, **k))[1])
    for flag in ("sectionPassRunning", "seriesStepRunning", "jserSaveRunning"):
        with monkeypatch.context() as patch:
            patch.setattr(type(main_window.series), flag, lambda self: True)
            main_window.field.translate(0.1, 0)
            QTest.qWait(400)
            assert compared == followed.read == [] and followed.update_timer.isActive()
    settle(followed)
    assert followed.read == [3]
    compared.clear()
    main_window.field.translate(0.1, 0)
    followed.hide()  # as behind another panel's tab, with the timer started
    QTest.qWait(400)
    assert compared == [] and followed.read == [3]
    # and it is right when it is opened again
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    settle(followed)
    assert followed.cuts[0, sv.ALONG_X].center == pytest.approx((4.4, 6)) and allRead(followed)


def test_a_redraw_of_the_field_only_starts_the_timer(followed, main_window, monkeypatch):
    monkeypatch.setattr(sv, "sectionSource", lambda *a: pytest.fail("compared in the field's redraw"))
    main_window.field.generateView()
    assert followed.update_timer.isActive() and followed.update_timer.interval() == 250
    followed.update_timer.stop()


def test_a_canceled_row_is_not_read_until_it_is_asked_for(followed, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        followed.redraw()
        followed.cancel_button.click()
    finally:
        gate.set()
    settle(followed)
    assert not any(row for picture in followed.pictures.values() for row in picture.rows)
    assert followed.message.startswith("Canceled")
    redrawn(followed)
    assert allRead(followed) and followed.message == ""


def test_a_message_about_something_else_stays(followed, main_window):
    followed._say("This row is section 4 now.")
    main_window.field.translate(0.1, 0)
    settle(followed)
    assert followed.read == [3] and followed.message == "This row is section 4 now."


def test_an_object_past_the_rows_is_found_without_its_file(followed, main_window, fileReads):
    """Each time the panel looks, so this must cost nothing."""
    main_window.saveAllData()
    series = main_window.series
    for n in (0, 1, 2):
        section = series.loadSection(n)
        for trace in list(section.contours["d1"]):
            section.removeTrace(trace)
        section.save()
    main_window.field.reload()
    main_window.changeSection(5)
    main_window.changeSection(6)
    followed.first.setValue(0)
    followed.last.setValue(2)
    settle(followed)
    assert followed.pictures[0, sv.ALONG_X].numbers == [0, 1, 2] and followed.message == ""
    fileReads.clear()
    followed.fieldChanged()
    settle(followed)
    assert fileReads == []


def test_a_page_turned_beside_the_panel_leaves_every_file_alone(followed, main_window):
    main_window.saveAllData()
    before = contents(os.path.dirname(main_window.series.filepath), main_window.field)
    for n in (4, 5, 4, 3, 2):
        followed.goToSection(n)
        settle(followed)
    after = contents(os.path.dirname(main_window.series.filepath), main_window.field)
    changed = {os.path.basename(p) for p in before if p in after and before[p] != after[p]}
    assert not {name for name in changed if name.rsplit(".", 1)[-1].isdigit()}
    assert followed.read == []


def test_what_the_panel_does_by_itself_writes_nothing(followed, main_window, monkeypatch):
    """Its timers too: they run where no command does."""
    from PySide6.QtCore import QSettings
    main_window.changeAlignment("local")
    settle(followed)
    series, field = main_window.series, main_window.field
    series.saveJser()
    main_window.saveAllData()
    series.modified = series.unsaved_series_data = False
    written = []
    real = QSettings.setValue
    monkeypatch.setattr(QSettings, "setValue", lambda self, key, *a: (written.append(key), real(self, key, *a))[1])
    held = [s for s in (field.section, field.b_section) if s is not None]
    state = [(s.n, s.isModified(), s.align_locked, s.getDict()) for s in held]
    folder = os.path.dirname(series.jser_fp)
    before = contents(folder, field)
    followed.fieldChanged()
    settle(followed)
    followed.redraw()
    settle(followed)
    followed.width_um.setValue(4)
    settle(followed)
    followed.right.setCurrentIndex(followed.right.findData("no-alignment"))
    settle(followed)
    assert len(followed.read) == 3 * SECTIONS
    assert (series.modified, series.unsaved_series_data) == (False, False)
    assert [(s.n, s.isModified(), s.align_locked, s.getDict()) for s in held] == state
    assert [s for s in (field.section, field.b_section) if s is not None] == held
    assert contents(folder, field) == before and written == []


def rectangle(main_window, wide, high):
    """Give the object this shape around its center, as an edit does."""
    field = main_window.field
    trace = field.section.contours["d1"][0]
    field.section.removeTrace(trace)
    (x, y), w, h = OBJECT, wide / 2, high / 2
    trace.points = [(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)]
    field.section.addTrace(trace)
    field.saveState()
    field.generateView()


def test_a_shape_with_the_same_measures_moves_the_marks(followed, main_window):
    """A turned rectangle: its length, area, radius and center are the same."""
    main_window.changeSection(6)
    marks = followed.pictures[0, sv.ALONG_X].marks

    def measured():
        return [
            (t.closed, t.length, t.area, t.radius, t.centroid)
            for t in main_window.series.data.getTraceData("d1", 6)
        ]

    rectangle(main_window, 4, 2)
    settle(followed)
    assert marks[6] == pytest.approx([-2, 2])
    before = measured()
    rectangle(main_window, 2, 4)
    assert measured() == before
    settle(followed)
    assert marks[6] == pytest.approx([-1, 1])
    main_window.field.undoState()
    settle(followed)
    assert marks[6] == pytest.approx([-2, 2]) and followed.read == []


def test_a_shape_changed_in_every_file_moves_the_marks(followed, main_window):
    """The same, on sections that the field does not hold."""
    series, field = main_window.series, main_window.field
    marks = followed.pictures[0, sv.ALONG_X].marks
    main_window.saveAllData()
    x, y = OBJECT
    for w, h in ((2, 1), (1, 2)):
        for n in (0, 5, 6):
            section = series.loadSection(n)
            trace = section.contours["d1"][0]
            section.removeTrace(trace)
            trace.points = [(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)]
            section.addTrace(trace)
            section.save()
        field.reload()
        settle(followed)
        assert [marks[n] for n in (0, 5, 6)] == [pytest.approx([-w, w])] * 3
    assert followed.read == []


@pytest.mark.parametrize("n, dx", [(5, 0.25), (6, 0.5)])
def test_an_edit_made_during_a_read_is_drawn(followed, main_window, monkeypatch, n, dx):
    """On a section that the field did not hold when the read began, so its
    file does not have the edit yet."""
    field = main_window.field
    gate = holdReads(monkeypatch)
    try:
        followed.redraw()
        main_window.changeSection(n)
        field.section.selected_traces = [field.section.contours["d1"][0]]
        field.translate(dx, 0)
    finally:
        gate.set()
    settle(followed)
    marks = followed.pictures[0, sv.ALONG_X].marks
    assert marks[n] == pytest.approx([dx - 1, dx + 1])
    redrawn(followed)
    assert marks is not followed.pictures[0, sv.ALONG_X].marks
    assert followed.pictures[0, sv.ALONG_X].marks[n] == pytest.approx([dx - 1, dx + 1])


@pytest.mark.parametrize("paged", ["later", "at once"])
def test_a_copy_that_is_not_saved_gives_way_to_its_file(followed, main_window, paged):
    """A failed import put the file back, and the field still has the shape
    that the import wrote."""
    series, field = main_window.series, main_window.field
    marks = followed.pictures[0, sv.ALONG_X].marks
    main_window.changeSection(5)
    main_window.saveAllData()
    path = os.path.join(series.getwdir(), series.sections[5])
    with open(path, "rb") as f:
        before = f.read()
    rectangle(main_window, 4, 2)
    main_window.saveAllData()
    with open(path, "rb") as f:
        written = f.read()
    assert written != before
    with open(path, "wb") as f:
        f.write(before)
    series.markSectionPutBack(5, sectionFileDigest(written))
    field.generateView()
    settle(followed)
    if paged == "at once":
        redrawn(followed)  # and nothing was compared since
    marks = followed.pictures[0, sv.ALONG_X].marks
    assert marks[5] == pytest.approx([-2, 2])
    main_window.changeSection(2)
    main_window.changeSection(1)
    settle(followed)
    assert marks[5] == pytest.approx([-1, 1])


def letIn(panel):
    """What a progress bar does between two steps: rows that came are shown."""
    QApplication.sendPostedEvents(panel, QEvent.MetaCall)


@pytest.fixture
def fileReads(monkeypatch):
    """The sections whose outlines are read from their files."""
    asked = []
    real = gui.objectOutlines

    def watched(series, n, name, live=()):
        if not any(section.n == n for section in live):
            asked.append(n)
        return real(series, n, name, live)

    monkeypatch.setattr(gui, "objectOutlines", watched)
    return asked


def test_no_file_is_read_again_that_has_not_changed(followed, main_window, fileReads):
    """Neither for a page, which saves, nor when the lists are refreshed,
    which measures every trace again."""
    main_window.changeSection(0)
    unlock(main_window, 1)
    main_window.field.translate(0.1, 0)  # from the first edit on, every page saves
    redrawn(followed)
    settle(followed)
    fileReads.clear()
    for n in (3, 4, 5, 6, 5, 4):
        main_window.changeSection(n)
    settle(followed)
    assert fileReads == []
    before = followed._measured(2)
    main_window.series.data.refresh(show_progress=False)
    followed.fieldChanged()
    settle(followed)
    assert followed._measured(2)[0] is not before[0]
    # but for the two that were in the field at the redraw
    assert set(fileReads) <= {0, 1}
    fileReads.clear()
    followed.fieldChanged()
    settle(followed)
    assert fileReads == []


@pytest.mark.parametrize("task", ["save", "pass"])
@pytest.mark.parametrize("then", ["go on", "Cancel", "close"])
def test_no_file_is_read_while_the_series_is_saved_or_changed(followed, main_window, fileReads, task, then):
    series, during = main_window.series, []
    main_window.changeSection(5)
    main_window.changeSection(6)  # so the first sections are in files alone
    main_window.saveAllData()
    followed.redraw()
    allSent(followed)  # every row is sent, none is shown yet
    fileReads.clear()

    def step():
        letIn(followed)
        if then == "Cancel":
            followed.cancel_button.click()
        elif then == "close":
            followed.close()
        QTest.qWait(60)
        during.append(len(fileReads))

    if task == "save":
        class Reporter:
            def __init__(self, *args, **kwargs):
                pass

            def set_progress(self, value):
                step()

            def finish(self):
                pass

        series.setProgressReporter(Reporter)
        series.saveJser()
    else:
        for _ in series.enumerateSections(show_progress=False):
            step()
    assert during and set(during) == {0}
    if then == "go on":
        assert len(followed.waiting) == SECTIONS and followed.message == ""
        settle(followed)
        assert allRead(followed) and len(set(fileReads)) == SECTIONS - 2
        assert followed.pictures[0, sv.ALONG_X].marks[6] == pytest.approx([-1, 1])
    else:
        QTest.qWait(200)
        assert fileReads == []
        assert not any(row for picture in followed.pictures.values() for row in picture.rows)


def test_behind_another_tab_nothing_is_read_until_it_is_seen(followed, main_window, monkeypatch):
    main_window.field.openList(list_type="object")
    objects = main_window.field.table_manager.tables["object"][0]
    main_window.tabifyDockWidget(objects, followed)
    followed.raise_()
    QTest.qWait(50)
    settle(followed)
    compared = []
    real = sv.sectionSource
    monkeypatch.setattr(sv, "sectionSource", lambda *a, **k: (compared.append(a[1]), real(*a, **k))[1])
    objects.raise_()
    QTest.qWait(50)
    assert followed.isVisible() and followed.visibleRegion().isEmpty()
    main_window.field.translate(0.25, 0)
    QTest.qWait(400)
    assert compared == followed.read == [] and not followed.update_timer.isActive()
    followed.raise_()
    settle(followed)
    assert followed.read == [3]
    assert followed.pictures[0, sv.ALONG_X].marks[3] == pytest.approx([-0.75, 1.25])
    # and a redraw that was asked for waits as well
    followed.width_um.setValue(6)
    objects.raise_()
    QTest.qWait(400)
    assert followed.read == [3]
    followed.raise_()
    settle(followed)
    assert len(followed.read) == 1 + SECTIONS and followed.cuts[0, sv.ALONG_X].width == 6


@pytest.fixture
def covered(followed, main_window):
    """The panel in tabs with the object list, and what covers it with that."""
    main_window.field.openList(list_type="object")
    objects = main_window.field.table_manager.tables["object"][0]
    main_window.tabifyDockWidget(objects, followed)
    followed.raise_()
    QTest.qWait(50)
    settle(followed)

    def cover():
        objects.raise_()
        QTest.qWait(50)
        assert followed.isVisible() and followed.visibleRegion().isEmpty()

    return cover


@pytest.mark.parametrize("before", [0, 3, SECTIONS])
def test_a_read_waits_behind_another_tab(followed, main_window, covered, fileReads, monkeypatch, before):
    """It is covered once so many images are read. It goes on when it is seen,
    with what it does not show yet."""
    main_window.saveAllData()
    turns, real = threading.Semaphore(before), gui.readRows
    monkeypatch.setattr(gui, "readRows", lambda *a: (turns.acquire(), real(*a))[1])
    try:
        followed.redraw()
        if before == SECTIONS:
            allSent(followed)  # and none is shown yet
        else:
            end = time.monotonic() + 20
            while len(followed.waiting) > SECTIONS - before:
                assert time.monotonic() < end, "the first rows did not come"
                QTest.qWait(1)
        fileReads.clear()
        left = len(followed.waiting)
        covered()
        followed.read.clear()
    finally:
        turns.release(100)
    allSent(followed)
    QTest.qWait(400)
    assert fileReads == [] and len(followed.waiting) == left > 0
    # each thread ends the image it is at, and starts no other
    assert len(followed.read) <= gui.MAX_READERS
    assert not followed.progress.isHidden() and not followed.cancel_button.isHidden()
    followed.read.clear()
    followed.raise_()
    settle(followed)
    assert len(followed.read) == left and allRead(followed) and followed.message == ""
    assert followed.progress.isHidden()
    assertAsRedrawn(followed)


def test_a_redraw_that_waits_reads_every_row(followed, main_window, covered, monkeypatch):
    """It was asked for while the series was busy, and then the panel was covered."""
    with monkeypatch.context() as patch:
        patch.setattr(type(main_window.series), "seriesStepRunning", lambda self: True)
        followed.redraw_button.click()
        QTest.qWait(300)
        assert followed.read == [] and followed.redraw_timer.isActive()
        covered()
    QTest.qWait(300)
    assert followed.read == [] and not followed.redraw_timer.isActive()
    followed.raise_()
    settle(followed)
    assert sorted(followed.read) == list(range(SECTIONS))


def test_a_read_that_goes_on_is_one_read(followed, main_window, covered, monkeypatch):
    """Its bar and its Cancel count all of it."""
    turns, real = threading.Semaphore(3), gui.readRows
    monkeypatch.setattr(gui, "readRows", lambda *a: (turns.acquire(), real(*a))[1])
    try:
        followed.redraw()
        while len(followed.waiting) > SECTIONS - 3:
            QTest.qWait(1)
        covered()
        followed.raise_()
        while followed.paused:
            QTest.qWait(5)
        assert not followed.progress.isHidden()
        assert (followed.progress.value(), followed.progress.maximum()) == (3, SECTIONS)
        followed.cancel_button.click()
    finally:
        turns.release(100)
    assert followed.message == f"Canceled: {SECTIONS - 3} of {SECTIONS} sections were not read."


def test_a_read_with_nothing_left_ends(followed, main_window, covered, monkeypatch):
    """What it was for is undone while it waits."""
    main_window.field.translate(0.1, 0)  # the first one also writes a backup in every file
    settle(followed)
    monkeypatch.setattr(gui, "READ_QUIETLY", 0)
    gate = holdReads(monkeypatch)
    try:
        main_window.field.translate(0.1, 0)
        while not followed.waiting:
            QTest.qWait(5)
        assert not followed.progress.isHidden()
        covered()
        main_window.field.undoState()
    finally:
        gate.set()
    allSent(followed)
    followed.read.clear()
    followed.raise_()
    settle(followed)
    assert followed.read == [] and followed.progress.isHidden() and followed.cancel_button.isHidden()
    assertAsRedrawn(followed)


def test_an_image_that_waited_for_memory_is_not_read_during_a_save(followed, main_window, monkeypatch):
    monkeypatch.setattr(gui, "IMAGE_MEMORY", sv.ImageMemory(1))  # one at a time
    gate, started = threading.Event(), []
    monkeypatch.setattr(gui, "readRows", lambda *a, real=gui.readRows: (started.append(1), gate.wait(), real(*a))[2])
    try:
        followed.redraw()
        while not started:
            QTest.qWait(1)
        QTest.qWait(50)
        with monkeypatch.context() as patch:
            patch.setattr(type(main_window.series), "jserSaveRunning", lambda self: True)
            gate.set()
            allSent(followed)
            assert started == [1]
    finally:
        gate.set()
    settle(followed)
    assert allRead(followed)


def test_a_cancel_with_nothing_to_cancel_drops_no_edit(followed, main_window):
    main_window.field.translate(0.1, 0)
    followed.cancel()
    settle(followed)
    assert followed.read == [3] and followed.message == ""


def test_a_row_that_was_sent_does_not_go_to_a_section_that_is_gone(followed, main_window):
    followed.redraw()
    allSent(followed)
    file = main_window.series.sections.pop(3)
    letIn(followed)
    assert followed.paused and followed.pictures[0, sv.ALONG_X].rows[3] is None
    main_window.series.sections[3] = file
    settle(followed)
    assert allRead(followed)


def test_a_cancel_does_not_look_for_the_object_in_data_half_done(followed, main_window, monkeypatch):
    looked = []
    monkeypatch.setattr(followed, "_isTraced", lambda: looked.append(followed._busy()) or True)
    followed.redraw()
    with monkeypatch.context() as patch:
        patch.setattr(type(main_window.series), "seriesStepRunning", lambda self: True)
        followed.cancel_button.click()
        assert followed.message.startswith("Canceled") and looked == []
    settle(followed)
    assert followed.message.startswith("Canceled") and True not in looked


def test_a_read_that_waits_can_be_canceled(followed, main_window, covered, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        followed.redraw()
        covered()
    finally:
        gate.set()
    followed.raise_()
    followed.cancel_button.click()
    settle(followed)
    assert followed.message == f"Canceled: {SECTIONS} of {SECTIONS} sections were not read."
    assert not any(row for picture in followed.pictures.values() for row in picture.rows)
    # a new pixel size draws them all, so that is no longer true
    main_window.saveAllData()
    main_window.field.setMag(1.5 * MAG)
    settle(followed)
    assert allRead(followed) and followed.message == ""


@pytest.mark.parametrize("flag", ["jserSaveRunning", "sectionPassRunning", "seriesStepRunning"])
def test_no_image_is_opened_while_the_series_is_saved_or_changed(followed, main_window, monkeypatch, flag):
    """A thread gets to a row long after it was asked for."""
    opened = []
    real = gui.imageBytes
    monkeypatch.setattr(gui, "imageBytes", lambda source: (opened.append(source.n), real(source))[1])
    gate = holdReads(monkeypatch)
    try:
        followed.redraw()
        end = time.monotonic() + 20
        while len(opened) < gui.MAX_READERS:
            assert time.monotonic() < end, "the threads did not start"
            QTest.qWait(1)
        with monkeypatch.context() as patch:
            patch.setattr(type(main_window.series), flag, lambda self: True)
            gate.set()
            allSent(followed)
            QTest.qWait(400)
            assert len(opened) == gui.MAX_READERS and len(followed.waiting) == SECTIONS
    finally:
        gate.set()
    settle(followed)
    assert sorted(set(opened)) == list(range(SECTIONS)) and allRead(followed)
    assertAsRedrawn(followed)


@pytest.mark.parametrize("control", ["right", "none", "left", "range", "width"])
def test_after_cancel_the_controls_say_what_is_drawn(followed, main_window, monkeypatch, control):
    def controls():
        boxes = (followed.first, followed.last, followed.width_um)
        return followed.left.currentData(), followed.right.currentData(), *(box.value() for box in boxes)

    main_window.field.translate(0.1, 0)  # the first one also writes a backup in every file
    settle(followed)
    before = controls()
    drawn = {key: picture.pixels.copy() for key, picture in followed.pictures.items()}
    gate = holdReads(monkeypatch)
    try:
        main_window.field.translate(0.1, 0)
        followed.readChanged()
        assert not followed.stopped.is_set()
        if control == "right":
            followed.right.setCurrentIndex(followed.right.findData("no-alignment"))
        elif control == "none":
            followed.right.setCurrentIndex(0)
        elif control == "left":
            followed.left.setCurrentIndex(followed.left.findData("no-alignment"))
        elif control == "range":
            followed.first.setValue(2)
        else:
            followed.width_um.setValue(5)
        assert controls() != before and followed.redraw_timer.isActive()
        followed.cancel()
    finally:
        gate.set()
    assert controls() == before
    settle(followed)
    assert controls() == before and followed.wanted == ["default", "local"]
    for key, picture in followed.pictures.items():
        # the row that was being read, in the alignment that was moved
        assert [i for i in range(SECTIONS) if (picture.pixels[i] != drawn[key][i]).any()] == [3] * (key[0] == 0)
        assert followed.cuts[key].alignment == before[key[0]]


def test_another_place_drops_the_rows_of_the_one_before(followed, main_window, monkeypatch):
    """The series is busy, so the new place is not drawn yet."""
    section = main_window.field.section
    other = section.contours["d1"][0].copy()
    other.name = "other"
    section.addTrace(other, log_event=False)
    main_window.field.saveState()
    settle(followed)
    followed.redraw()
    allSent(followed)
    section.selected_traces = [other]
    with monkeypatch.context() as patch:
        patch.setattr(type(main_window.series), "seriesStepRunning", lambda self: True)
        main_window.openSideView()
        assert followed.name == "other" and followed.redraw_timer.isActive()
    QTest.qWait(100)
    assert followed.stopped.is_set() and followed.redraw_timer.isActive()
    assert not any(row for picture in followed.pictures.values() for row in picture.rows)


## --------------------------------------------- the state alone decides the picture

def shownNow(window):
    """All that the panel shows, to compare with what a redraw shows."""
    pictures = {}
    for key, picture in window.pictures.items():
        pictures[key] = (
            picture.cut and (picture.cut.alignment, *np.round(picture.cut.center, 9), picture.cut.width),
            list(picture.numbers), np.round(picture.edges, 9).tolist(), hashlib.sha256(picture.pixels).hexdigest(),
            [np.round(marks, 6).tolist() for marks in picture.marks], picture.current, picture.isVisibleTo(window),
        )
    boxes = [
        ([box.itemText(i) for i in range(box.count())], box.currentText()) for box in (window.left, window.right)
    ]
    labels = window.message, window.hint, window.stretch.itemText(0), said(window), window.keys_row.isHidden()
    gutters = [gutter.shownNumbers() for gutter in window.gutters.values()]
    return pictures, boxes, (window.first.value(), window.last.value()), labels, gutters


def assertAsRedrawn(window):
    settle(window)
    left = shownNow(window)
    redrawn(window)
    settle(window)
    for one, other in zip(left, shownNow(window)):
        assert one == other


def setTforms(main_window, name, tforms):
    """Give sections their transform in an alignment, or none, in the files."""
    main_window.saveAllData()
    for n, tform in tforms.items():
        section = main_window.series.loadSection(n)
        if tform is None:
            section.tforms.pop(name, None)
        else:
            section.tforms[name] = tform
        section.save()
    main_window.field.reload()


def test_a_column_comes_back_with_its_transform(followed, main_window):
    """Every other section has it all the time, so the names stay the same."""
    before = shownNow(followed)
    tform = main_window.series.loadSection(3).tforms["local"].copy()
    setTforms(main_window, "local", {3: None})
    settle(followed)
    assert set(followed.cuts) == {(0, sv.ALONG_X), (0, sv.ALONG_Y)}
    assert followed.message == '"local" has no transform on section 3.'
    assertAsRedrawn(followed)
    setTforms(main_window, "local", {3: tform})
    settle(followed)
    assert len(followed.cuts) == 4 and followed.message == ""
    assert shownNow(followed)[0] == before[0]
    assertAsRedrawn(followed)


def test_an_alignment_replaced_in_the_dialog_is_drawn(followed, main_window, monkeypatch):
    """Removed and added again under its name, then undone and done again."""
    from PyReconstruct.modules.gui.main.main_window import AlignmentDialog
    default = {n: main_window.series.loadSection(n).tforms["default"].copy() for n in range(SECTIONS)}
    setTforms(main_window, "local", {**default, 3: None})
    redrawn(followed)
    main_window.changeSection(5)

    def replace(dialog):
        dialog.table.removeAlignment("local")
        dialog.table.addAlignment("local")
        return ("default", dialog.table.adict), True

    monkeypatch.setattr(AlignmentDialog, "exec", replace)
    main_window.modifyAlignments()
    settle(followed)
    assert len(followed.cuts) == 4 and followed.message == ""
    assertAsRedrawn(followed)
    for redo, cuts in ((False, 2), (True, 4)):
        main_window.field.seriesUndo(redo=redo)
        settle(followed)
        assert len(followed.cuts) == cuts
        assertAsRedrawn(followed)


def test_the_cut_of_a_moved_section_is_back_with_its_transform(followed, main_window):
    """Where it was, not where the moved section puts the place."""
    main_window.changeAlignment("local")
    main_window.field.unlockSection()
    main_window.field.translate(0.4, 0)
    settle(followed)
    assert allAt(followed, OBJECT)
    main_window.changeAlignment("default")
    main_window.saveAllData()
    tform = main_window.series.loadSection(3).tforms["local"].copy()
    setTforms(main_window, "local", {3: None})
    settle(followed)
    setTforms(main_window, "local", {3: tform})
    settle(followed)
    assert allAt(followed, OBJECT)


def test_a_new_alignment_is_cut_where_it_was_when_it_came(followed, main_window):
    """Also if its section moves in it before the panel looks."""
    default = {n: main_window.series.loadSection(n).tforms["default"].copy() for n in range(SECTIONS)}
    setTforms(main_window, "made", default)
    main_window.createContextMenus()
    main_window.changeAlignment("made")
    main_window.field.unlockSection()
    main_window.field.translate(0.4, 0)
    settle(followed)
    followed.left.setCurrentIndex(followed.left.findData("made"))
    settle(followed)
    assert allAt(followed, OBJECT)


@pytest.mark.parametrize("pause", [0, 400])
def test_another_alignment_under_an_old_name_is_cut_where_it_puts_the_place(followed, main_window, pause):
    """One that was removed for good is not taken for the one that is back
    after an undo."""
    moved = {n: Transform([1, 0, 2, 0, 1, 1]) for n in range(SECTIONS)}
    old = {n: main_window.series.loadSection(n).tforms["local"].copy() for n in range(SECTIONS)}
    x, y = OBJECT
    for tforms, place in ((moved, (x + 2, y + 1)), (old, (x, y))):
        setTforms(main_window, "local", dict.fromkeys(range(SECTIONS)))
        QTest.qWait(pause)
        setTforms(main_window, "local", tforms)
        settle(followed)
        assert followed.cuts[1, sv.ALONG_X].center == pytest.approx(place)
        assertAsRedrawn(followed)


@pytest.mark.parametrize("pause", [0, 400])
def test_two_sections_moved_together_or_apart_leave_the_cuts(followed, main_window, pause):
    before = centers(followed)
    for n, dx in ((3, 0.5), (5, 0.3)):
        unlock(main_window, n)
        main_window.field.translate(dx, 0)
        QTest.qWait(pause)
    settle(followed)
    assert centers(followed) == before and sorted(followed.read) == [3, 5]
    marks = followed.pictures[0, sv.ALONG_X].marks
    assert marks[3] == pytest.approx([-0.5, 1.5]) and marks[5] == pytest.approx([-0.7, 1.3])
    assertAsRedrawn(followed)


def test_a_new_pixel_size_of_another_section_reads_its_row_alone(followed, main_window):
    before = centers(followed)
    main_window.changeSection(5)
    main_window.field.section.setMag(1.5 * MAG)
    main_window.field.saveState()
    main_window.field.generateView()
    settle(followed)
    assert followed.read == [5] and centers(followed) == before
    assertAsRedrawn(followed)


def test_the_range_keeps_its_sections_when_they_are_renumbered(followed, main_window):
    """Also when a redraw comes before the panel has looked."""
    followed.first.setValue(1)
    followed.last.setValue(5)
    settle(followed)
    insertSection(main_window, 0)
    assert (followed.first.value(), followed.last.value()) == (2, 6)
    redrawn(followed)
    assert followed.pictures[0, sv.ALONG_X].numbers == [2, 3, 4, 5, 6]
    assertAsRedrawn(followed)


def test_a_choice_that_is_gone_is_back_with_its_alignment(followed, main_window):
    """The other box can be used meanwhile."""
    old = {n: main_window.series.loadSection(n).tforms["local"].copy() for n in range(SECTIONS)}
    setTforms(main_window, "local", dict.fromkeys(range(SECTIONS)))
    settle(followed)
    assert followed.right.currentData() != "local"
    followed.left.setCurrentIndex(followed.left.findData("no-alignment"))
    settle(followed)
    setTforms(main_window, "local", old)
    settle(followed)
    assert (followed.left.currentData(), followed.right.currentData()) == ("no-alignment", "local")
    assertAsRedrawn(followed)


def test_a_number_half_typed_in_the_range_stays(followed, main_window):
    line = followed.last.lineEdit()
    followed.options_button.click()
    main_window.field.translate(0.1, 0)
    line.setText("12")
    settle(followed)
    assert followed.read == [3] and line.text() == "12"


def test_an_open_list_of_alignments_is_left_alone(followed, main_window):
    main_window.field.translate(0.1, 0)  # the first one makes a backup, a new name
    settle(followed)
    followed.read.clear()
    made_again = []
    for box in (followed.left, followed.right):
        box.model().rowsRemoved.connect(lambda *_: made_again.append(1))
        box.model().modelReset.connect(lambda *_: made_again.append(1))
    main_window.field.translate(0.1, 0)
    settle(followed)
    redrawn(followed)
    assert len(followed.read) == 1 + SECTIONS and made_again == []


def test_sections_are_given_in_any_iterable(series):
    held = [series.loadSection(n) for n in (2, 5)]
    for section in held:
        section.mag = 0.5
    listed, once = sv.sectionSources(series, held), sv.sectionSources(series, (s for s in held))
    assert listed == once and [once[n].mag for n in (2, 3, 5)] == [0.5, MAG, 0.5]


def pickUp(main_window):
    """Take the object's trace up with the Scissors. On a side of the square,
    where no other trace is as near."""
    field = main_window.field
    trace = field.section.contours["d1"][0]
    main_window.mouse_palette.activateModeButton("Scissors")
    field.repaint()  # a click finds only what is painted
    x, y = (round(v) for v in np.mean(field.section_layer.traceToPix(trace)[:2], axis=0))
    QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    assert field.heldTraces() == [trace] and trace not in list(field.section.contours["d1"])
    field.deactivateMouseBoundaryTimer()  # near an edge the view would move on and on
    return trace


def putBack(main_window):
    """Back out of the cut with Backspace."""
    field = main_window.field
    main_window.activateWindow()
    field.setFocus()
    QTest.qWait(1)
    while field.is_scissoring:
        QTest.keyClick(field, Qt.Key_Backspace)


def cutDone(main_window):
    main_window.field.lineRelease(override=True)  # as a right-click does


def cutDoneUnseen(main_window):
    """With the traces hidden, where the trace goes back as it was."""
    main_window.field.toggleHideAllTraces()
    if main_window.field.is_scissoring:
        cutDone(main_window)
    main_window.field.toggleHideAllTraces()


@pytest.mark.parametrize("pause", [0, 400])
@pytest.mark.parametrize("end", [
    putBack, cutDone, cutDoneUnseen, lambda window: window.saveAllData(), lambda window: window.undo(),
    lambda window: None,  # the page ends it
], ids=["Backspace", "done", "done unseen", "a save", "Undo", "a page"])
def test_a_trace_is_back_in_its_row_however_its_cut_ends(followed, main_window, end, pause):
    field = main_window.field
    trace = pickUp(main_window)
    settle(followed)
    assert not any(picture.marks[3] for picture in followed.pictures.values())
    end(main_window)
    if end is putBack:
        assert field.section.contours["d1"][0] is trace
    QTest.qWait(pause)
    for _ in range(2):
        main_window.activateWindow()
        field.setFocus()
        QTest.keyClick(field, Qt.Key_PageUp)
    assert 3 not in (field.section.n, field.b_section.n)
    settle(followed)
    assert all(picture.marks[3] for picture in followed.pictures.values())
    assertAsRedrawn(followed)


def test_a_trace_that_is_dragged_stays_in_its_row(followed, main_window):
    """The field hides it for as long, and the section keeps it."""
    field = main_window.field
    trace = field.section.contours["d1"][0]
    main_window.mouse_palette.activateModeButton("Pointer")
    field.section.selected_traces = [trace]
    field.generateView()
    settle(followed)
    before = [picture.marks[3] for picture in followed.pictures.values()]
    x, y = (round(v) for v in np.mean(field.section_layer.traceToPix(trace)[:2], axis=0))
    QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
    QTest.mouseMove(field, QPoint(x + 30, y))
    assert field.is_moving_trace and trace in field.section.temp_hide
    followed.redraw()
    settle(followed)
    assert [picture.marks[3] for picture in followed.pictures.values()] == before
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, QPoint(x + 30, y))
    assert not field.is_moving_trace
    settle(followed)
    assert [picture.marks[3] for picture in followed.pictures.values()] != before
    assertAsRedrawn(followed)


def test_a_trace_put_back_before_the_next_look_is_in_its_row(followed, main_window):
    """A redraw reads the rows while the trace is out, and the cut ends before
    the panel compares them."""
    pickUp(main_window)
    followed.redraw()
    wait(followed)
    assert followed.update_timer.isActive()
    assert not any(picture.marks[3] for picture in followed.pictures.values())
    main_window.saveAllData()
    main_window.changeSection(4)
    main_window.changeSection(5)
    settle(followed)
    assert all(picture.marks[3] for picture in followed.pictures.values())


def test_a_section_file_that_cannot_be_read_is_read_once(followed, main_window, fileReads):
    path = os.path.join(main_window.series.getwdir(), main_window.series.sections[6])
    with open(path, "w") as f:
        f.write("{")
    fileReads.clear()
    followed.redraw()
    settle(followed)
    QTest.qWait(600)  # twice what it waits before it looks again
    assert followed.drawn[6].problem and fileReads.count(6) == 1


@pytest.mark.parametrize("seed", range(12))
def test_any_edits_leave_what_a_redraw_draws(followed, main_window, seed):
    """In any order and at any speed, with Undo and Redo between them. The
    cuts stay where they were chosen."""
    from random import Random
    draw = Random(seed)
    field, series = main_window.field, main_window.series
    saved = {}

    def turnPage():
        n = draw.randrange(SECTIONS)
        if series.alignment in series.data["sections"][n]["tforms"]:  # the field needs it
            main_window.changeSection(n)

    def moveSection():
        if series.alignment == "no-alignment":
            return  # it cannot move there
        field.deselectAllTraces()
        field.unlockSection()
        for _ in range(draw.randint(1, 3)):
            field.translate(draw.choice((-0.2, 0.1, 0.3)), draw.choice((-0.1, 0, 0.2)))

    def moveTrace():
        traces = list(field.section.contours["d1"]) if "d1" in field.section.contours else []
        if traces:
            field.section.selected_traces = traces[:1]
            field.translate(draw.choice((-0.2, 0.2)), 0)
            field.deselectAllTraces()

    def cutTrace():
        if "d1" in field.section.contours and len(field.section.contours["d1"]) and not field.is_scissoring:
            pickUp(main_window)
            if draw.random() < 0.7:
                settle(followed)
            draw.choice((putBack, putBack, cutDone, cutDoneUnseen, lambda window: None))(main_window)
            for _ in range(draw.choice((0, 2))):
                turnPage()

    def brighten():
        field.setBrightness(draw.choice((-20, 0, 30)))

    def undo():
        field.undoState(redo=draw.random() < 0.4)

    def changeAlignment():
        everywhere = set.intersection(*(set(data["tforms"]) for data in series.data["sections"].values()))
        main_window.changeAlignment(draw.choice(sorted(everywhere)))

    def addAlignment():
        name = f"made{draw.randrange(2)}"
        names = sorted(series.alignmentNames())
        if name not in names:
            main_window.saveAllData()
            source = draw.choice([a for a in ("default", "local") if a in names])
            series.modifyAlignments({**{a: a for a in names}, name: source}, field.series_states)
            main_window.createContextMenus()
            main_window.changeAlignment(series.alignment, overwrite=True)

    def undoSeries():
        field.seriesUndo(redo=draw.random() < 0.4)

    def dropTransform():
        """In some of the files, as a file from elsewhere can have it."""
        n = draw.choice((followed.near, 5))
        if n in saved:
            setTforms(main_window, "local", {n: saved.pop(n)})
        else:
            main_window.saveAllData()
            saved[n] = series.loadSection(n).tforms.get("local")
            setTforms(main_window, "local", {n: None})

    def resizeSection():
        field.section.setMag(draw.choice((MAG, 1.5 * MAG)))
        field.saveState()
        field.generateView()

    def thicken():
        field.section.thickness = draw.choice((0.05, 0.08))
        field.saveState()
        field.generateView()

    def addSection():
        if len(series.sections) < SECTIONS + 2:
            insertSection(main_window, draw.choice((0, 4, max(series.sections) + 1)))

    def save():
        main_window.saveAllData()
        series.saveJser()

    def choose():
        box = draw.choice((followed.left, followed.right))
        box.setCurrentIndex(draw.randrange(box.count()))

    def chooseRange():
        followed.first.setValue(draw.randrange(0, 3))
        followed.last.setValue(draw.randrange(3, SECTIONS))

    steps = [
        turnPage, turnPage, moveSection, moveSection, moveTrace, cutTrace, cutTrace, brighten,
        undo, undo, changeAlignment, addAlignment, undoSeries, dropTransform, resizeSection, thicken, addSection, save, choose, chooseRange,
    ]
    done = []
    for _ in range(2):
        for _ in range(15):
            step = draw.choice(steps)
            if step is dropTransform and series.alignment == "local":
                continue
            step()
            done.append(step.__name__)
            QTest.qWait(draw.choice((0, 0, 0, 1, 20, 300)))
        if draw.random() < 0.7:  # or a trace can still be held
            field.endPendingEvents()
        settle(followed)
        mag = followed.sources[followed.near].mag
        for cut in followed.cuts.values():
            if cut.alignment == "default":
                assert cut.center == pytest.approx([v / MAG * mag for v in OBJECT]), done
        assertAsRedrawn(followed)


## ------------------------------------------------------------- the arrow keys

@pytest.fixture
def aligned(followed, main_window):
    """The field in the object's own alignment, as for a move by hand."""
    main_window.changeAlignment("local")
    unlock(main_window, 4)
    settle(followed)
    return followed


def said(window):
    """(what the arrow keys do, the button beside it)."""
    buttons = [b.text() for b in (window.unlock_button, window.deselect_button) if not b.isHidden()]
    return window.keys_label.text(), *buttons


MOVES = "Arrow keys move section 4, image and traces together."


def test_it_says_what_the_arrow_keys_do_in_the_objects_own_alignment(followed, main_window):
    assert followed.keys_row.isHidden()
    main_window.changeAlignment("local")
    unlock(main_window, 4)
    settle(followed)
    assert followed.keys_row.isVisible() and said(followed) == (MOVES,)
    followed.right.setCurrentIndex(0)
    followed.left.setCurrentIndex(followed.left.findData("default"))
    settle(followed)
    assert followed.keys_row.isHidden()


def test_a_locked_section_is_unlocked_beside_the_message(aligned, main_window):
    section = main_window.field.section
    section.align_locked = True
    main_window.field.generateView()
    settle(aligned)
    assert said(aligned) == ("Section 4 is locked.", "Unlock section")
    QTest.mouseClick(aligned.unlock_button, Qt.LeftButton)
    assert not section.align_locked and said(aligned) == (MOVES,)
    assert main_window.series.data["sections"][4]["locked"] is False
    main_window.field.translate(0.1, 0)
    settle(aligned)
    assert aligned.read == [4]


def test_unlocked_from_the_menu_it_says_so_too(aligned, main_window):
    main_window.field.section.align_locked = True
    main_window.field.generateView()
    settle(aligned)
    main_window.field.unlockSection()
    settle(aligned)
    assert said(aligned) == (MOVES,)


def test_selected_traces_are_what_the_arrow_keys_move(aligned, main_window):
    field = main_window.field
    field.section.align_locked = True  # a selected trace moves all the same
    field.section.selected_traces = [field.section.contours["d1"][0]]
    field.generateView()
    settle(aligned)
    assert said(aligned) == ("Arrow keys move the selected traces.", "Deselect traces")
    field.toggleHideAllTraces()
    settle(aligned)
    # nothing is deselected while the traces are hidden, so no button says it
    assert said(aligned) == ("Arrow keys move the selected traces. Show the traces to deselect them.",)
    field.toggleHideAllTraces()
    settle(aligned)
    QTest.mouseClick(aligned.deselect_button, Qt.LeftButton)
    assert field.section.selected_traces == []
    assert said(aligned) == ("Section 4 is locked.", "Unlock section")


@pytest.fixture(params=[1, 1.5])
def font_scale(qapp, request):
    font = qapp.font()
    scaled = QFont(font)
    scaled.setPointSizeF(font.pointSizeF() * request.param)
    qapp.setFont(scaled)
    yield
    qapp.setFont(font)


def test_a_page_does_not_move_the_pictures_when_a_button_comes(font_scale, aligned, main_window):
    QTest.qWait(20)
    heights = {aligned.scroll.height()}
    main_window.field.section.align_locked = True
    main_window.field.generateView()
    settle(aligned)
    QTest.qWait(20)
    heights.add(aligned.scroll.height())
    aligned.redraw()
    QTest.qWait(1)
    heights.add(aligned.scroll.height())
    assert len(heights) == 1


def test_the_line_follows_the_field_at_once(aligned, main_window, monkeypatch):
    """Also while the images are read, which can take long."""
    main_window.changeSection(5)
    gate = holdReads(monkeypatch)
    try:
        aligned.redraw()
        assert said(aligned) == ("Section 5 is locked.", "Unlock section")
        aligned.goToSection(6)
        assert said(aligned) == ("Section 6 is locked.", "Unlock section")
        QTest.mouseClick(aligned.unlock_button, Qt.LeftButton)
        locks = {n: main_window.series.data["sections"][n]["locked"] for n in (5, 6)}
        assert locks == {5: True, 6: False}
        assert said(aligned) == ("Arrow keys move section 6, image and traces together.",)
        section = main_window.field.section
        section.selected_traces = [section.contours["d1"][0]]
        main_window.field.generateView()
        assert said(aligned) == ("Arrow keys move the selected traces.", "Deselect traces")
    finally:
        gate.set()
    settle(aligned)


def test_a_button_acts_only_on_what_its_line_names(aligned, main_window, monkeypatch):
    field = main_window.field
    main_window.changeSection(5)
    five = field.section
    assert said(aligned) == ("Section 5 is locked.", "Unlock section")
    # the field has gone on, and its redraw has not told the panel yet
    with monkeypatch.context() as patch:
        patch.setattr(field, "tellSideView", lambda: None)
        main_window.changeSection(6)
    six = field.section
    QTest.mouseClick(aligned.unlock_button, Qt.LeftButton)
    assert five.align_locked and six.align_locked
    assert said(aligned) == ("Section 6 is locked.", "Unlock section")
    QTest.mouseClick(aligned.unlock_button, Qt.LeftButton)
    assert five.align_locked and not six.align_locked
    # and the same with another selection
    six.selected_traces = [six.contours["d1"][0]]
    field.generateView()
    other = Trace("other", (0, 0, 0))
    other.points, other.closed = [(1, 1), (2, 1), (2, 2)], True
    six.addTrace(other)
    six.selected_traces = [other]
    QTest.mouseClick(aligned.deselect_button, Qt.LeftButton)
    assert six.selected_traces == [other]
    QTest.mouseClick(aligned.deselect_button, Qt.LeftButton)
    assert six.selected_traces == []


@pytest.mark.parametrize("change", ["nothing", "another", "another and back", "no line"])
@pytest.mark.parametrize("which", ["unlock", "deselect"])
def test_a_button_does_nothing_if_its_line_changed_while_it_was_held(aligned, main_window, change, which):
    field = main_window.field
    main_window.changeSection(5)
    section = field.section
    if which == "unlock":
        button = aligned.unlock_button

        def another():
            main_window.changeSection(6)

        def back():
            main_window.changeSection(5)
    else:
        button = aligned.deselect_button
        first = section.contours["d1"][0]
        other = Trace("other", (0, 0, 0))
        other.points, other.closed = [(1, 1), (2, 1), (2, 2)], True
        section.addTrace(other)

        def select(*traces):
            section.selected_traces = list(traces)
            field.generateView()

        def another():
            select(first, other)

        def back():
            select(first)

        back()
    line = said(aligned)
    QTest.mousePress(button, Qt.LeftButton)
    if change == "no line":
        main_window.changeAlignment("default")
        assert aligned.keys_row.isHidden()
    elif change != "nothing":
        another()
        if change == "another and back":
            back()
            assert said(aligned) == line
    held, selected = field.section, list(field.section.selected_traces)
    QTest.mouseRelease(button, Qt.LeftButton)
    if which == "unlock":
        assert held.align_locked == (change != "nothing")
    else:
        assert held.selected_traces == ([] if change == "nothing" else selected)
    # and the next press acts again
    if change == "no line":
        main_window.changeAlignment("local")
    if change != "nothing":
        held = field.section
        if which == "deselect" and change == "no line":
            back()
        QTest.mouseClick(button, Qt.LeftButton)
        assert not (held.align_locked if which == "unlock" else held.selected_traces)


@pytest.fixture(params=["unlock", "deselect"])
def held(aligned, main_window, request):
    """(a button beside the line, what changes what the line names, True if
    the button has acted), with the focus in the field."""
    field = main_window.field
    main_window.changeSection(5)
    trace = field.section.contours["d1"][0]
    other = Trace("other", (0, 0, 0))
    other.points, other.closed = [(1, 1), (2, 1), (2, 2)], True
    field.section.addTrace(other)
    main_window.activateWindow()
    field.setFocus()

    def select(*traces):
        field.section.selected_traces = list(traces)
        field.generateView()

    if request.param == "unlock":
        return aligned.unlock_button, lambda: main_window.changeSection(6), lambda: not field.section.align_locked
    select(other)
    return aligned.deselect_button, lambda: select(other, trace), lambda: not field.section.selected_traces


OUTSIDE = QPoint(-30, 5)


@pytest.mark.parametrize("to", ["inside", "outside"])
def test_a_button_acts_when_it_is_let_go_inside(held, to):
    button, _, acted = held
    QTest.mousePress(button, Qt.LeftButton)
    QTest.mouseMove(button, OUTSIDE)
    if to == "inside":
        QTest.mouseMove(button, button.rect().center())
    assert not acted()
    QTest.mouseRelease(button, Qt.LeftButton, pos=OUTSIDE if to == "outside" else QPoint())
    assert acted() == (to == "inside")


@pytest.mark.parametrize("hidden", [False, True])
def test_a_press_is_dead_once_its_line_changed(held, hidden):
    """Also when the pointer leaves the button and comes back, which Qt calls
    another press, and when the button was away for a while."""
    button, change, acted = held
    QTest.mousePress(button, Qt.LeftButton)
    change()
    if hidden:
        button.hide()
        button.show()
    QTest.mouseMove(button, OUTSIDE)
    QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.LeftButton)
    assert not acted()
    QTest.mouseClick(button, Qt.LeftButton)
    assert acted()


@pytest.mark.parametrize("to", ["inside", "outside"])
def test_space_is_for_the_field_while_a_button_is_held(held, aligned, main_window, to):
    """A press that is taken back by leaving the button stays taken back, in
    the file too."""
    button, _, acted = held
    main_window.saveAllData()
    blended = []
    main_window.blend_act.triggered.connect(lambda: blended.append(1))
    QTest.mousePress(button, Qt.LeftButton)
    QTest.mouseMove(button, OUTSIDE)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Space)
    assert blended == [1] and not acted()
    if to == "inside":
        QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.LeftButton, pos=OUTSIDE if to == "outside" else QPoint())
    assert acted() == (to == "inside")
    if button is aligned.unlock_button:
        main_window.saveAllData()
        series = main_window.series
        with open(os.path.join(series.getwdir(), series.sections[5])) as f:
            assert json.load(f)["align_locked"] == (to == "outside")


@pytest.mark.parametrize("key", [Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter])
def test_no_key_presses_a_button(held, main_window, key):
    button, _, acted = held
    QTest.mouseMove(button, button.rect().center())
    QTest.mousePress(button, Qt.LeftButton)
    QTest.mouseRelease(button, Qt.LeftButton, pos=OUTSIDE)
    assert QApplication.focusWidget() is main_window.field
    QTest.keyClick(QApplication.focusWidget(), key)
    assert not acted()


@pytest.mark.parametrize("which", ["unlock", "deselect"])
def test_a_double_click_is_one_click(aligned, main_window, which):
    """Where another button comes in the place of the first, it is not pressed:
    a locked section stays locked when its traces are deselected."""
    field = main_window.field
    main_window.changeSection(5)
    if which == "deselect":
        field.section.selected_traces = [field.section.contours["d1"][0]]
        field.generateView()
    QTest.qWait(1)
    button = aligned.unlock_button if which == "unlock" else aligned.deselect_button
    window = aligned.window()
    at = button.mapTo(window, button.rect().center())
    QTest.mouseDClick(window.windowHandle(), Qt.LeftButton, Qt.NoModifier, at)
    assert field.section.selected_traces == []
    assert field.section.align_locked == (which == "deselect")
    if which == "deselect":
        assert said(aligned) == ("Section 5 is locked.", "Unlock section")
        QTest.mouseClick(aligned.unlock_button, Qt.LeftButton)
        assert not field.section.align_locked


@pytest.fixture(params=["Unlock section", "Deselect traces"])
def armed(aligned, main_window, request):
    """(the side view, a button there that acts on what it names, True if it
    has acted), with the focus in the field."""
    main_window.changeSection(5)
    section = main_window.field.section
    if request.param == "Deselect traces":
        section.selected_traces = [section.contours["d1"][0]]
        main_window.field.generateView()
    button, acted = {
        "Unlock section": (aligned.unlock_button, lambda: not section.align_locked),
        "Deselect traces": (aligned.deselect_button, lambda: not section.selected_traces),
    }[request.param]
    assert button.text() == request.param and not acted()
    main_window.activateWindow()
    main_window.field.setFocus()
    QTest.qWait(10)
    return aligned, button, acted


@pytest.mark.parametrize("hidden", ["the button", "what is around it", "the side view"])
@pytest.mark.parametrize("shown_again", [False, True])
def test_a_press_ends_when_its_button_is_hidden(armed, main_window, hidden, shown_again):
    panel, button, acted = armed
    window = main_window.windowHandle()
    at = button.mapTo(main_window, button.rect().center())
    assert main_window.childAt(at) is button
    part = {"the button": button, "what is around it": button.parentWidget(), "the side view": panel}[hidden]
    QTest.mousePress(window, Qt.LeftButton, Qt.NoModifier, at)
    assert button.isDown()
    part.hide()
    if shown_again:
        part.show()
        QTest.qWait(1)
    QTest.mouseRelease(window, Qt.LeftButton, Qt.NoModifier, at)
    assert not acted() and not button.isDown()
    part.show()
    settle(panel)
    QTest.mouseClick(button, Qt.LeftButton)
    assert acted()


@pytest.mark.parametrize("end", ["what it is for changes", "the button is hidden", "the side view is hidden"])
def test_a_press_that_ended_stays_ended_when_the_pointer_comes_back(armed, end):
    panel, button, acted = armed
    QTest.mousePress(button, Qt.LeftButton)
    if end == "what it is for changes":
        button.drop()
    else:
        part = button if end == "the button is hidden" else panel
        part.hide()
        part.show()
    QTest.mouseMove(button, OUTSIDE)
    QTest.mouseMove(button, button.rect().center())
    assert not button.isDown()
    QTest.mouseRelease(button, Qt.LeftButton)
    assert not acted()
    QTest.mouseClick(button, Qt.LeftButton)
    assert acted()


@pytest.mark.parametrize("before", ["nothing", "taken back", "ended", "ended and never let go"])
@pytest.mark.parametrize("by", ["click()", "a screen reader"])
def test_a_click_without_a_press_acts(armed, before, by):
    """Whatever became of the last press."""
    panel, button, acted = armed
    if before != "nothing":
        QTest.mousePress(button, Qt.LeftButton)
        if before != "taken back":
            button.drop()
        if before != "ended and never let go":
            QTest.mouseRelease(button, Qt.LeftButton, pos=OUTSIDE)
    assert not acted()
    if by == "click()":
        button.click()
    else:
        reader = QAccessible.queryAccessibleInterface(button).actionInterface()
        reader.doAction(reader.pressAction())
        end = time.monotonic() + 5
        while not acted():  # it lets go by itself
            assert time.monotonic() < end
            QTest.qWait(5)
    assert acted()
    if before == "ended and never let go":
        QTest.mouseRelease(panel, Qt.LeftButton)  # for the tests after this one


@pytest.mark.parametrize("end", ["what it is for changes", "the panel is hidden", "the button is off"])
def test_a_press_of_a_screen_reader_ends_as_one_of_the_mouse_does(armed, end):
    """It lets go of the button a moment later, by itself."""
    panel, button, acted = armed
    reader = QAccessible.queryAccessibleInterface(button).actionInterface()
    reader.doAction(reader.pressAction())
    assert button.isDown()
    if end == "what it is for changes":
        button.drop()
    elif end == "the panel is hidden":
        panel.hide()
    else:
        button.setEnabled(False)
    QTest.qWait(250)
    assert not acted() and not button.isDown()
    panel.show()
    button.setEnabled(True)
    reader.doAction(reader.pressAction())
    end = time.monotonic() + 5
    while not acted():
        assert time.monotonic() < end
        QTest.qWait(5)


@pytest.mark.parametrize("by", ["mouse", "space"])
@pytest.mark.parametrize("ended", [True, False], ids=["ended", "not ended"])
def test_a_screen_reader_does_not_let_go_of_a_later_press(armed, by, ended):
    """Its press lasts a moment, and another can begin in it."""
    _, button, acted = armed
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    button.setFocus()
    reader = QAccessible.queryAccessibleInterface(button).actionInterface()
    for let_go in (False, True):
        reader.doAction(reader.pressAction())
        if ended:
            button.drop()
        if by == "mouse":
            QTest.mousePress(button, Qt.LeftButton)
        else:
            QTest.keyPress(button, Qt.Key_Space)
        QTest.qWait(250)
        assert button.isDown() and not clicks and not acted()
        if not let_go:
            button.drop()
        if by == "mouse":
            QTest.mouseRelease(button, Qt.LeftButton)
        else:
            QTest.keyRelease(button, Qt.Key_Space)
        assert clicks == [1] * let_go and bool(acted()) == let_go


@pytest.mark.parametrize("by", ["mouse", "space"])
def test_a_press_that_ended_does_not_let_go_for_a_screen_reader(armed, by):
    """The other way round."""
    _, button, acted = armed
    clicks = []
    button.clicked.connect(lambda: clicks.append(1))
    button.setFocus()
    if by == "mouse":
        QTest.mousePress(button, Qt.LeftButton)
    else:
        QTest.keyPress(button, Qt.Key_Space)
    button.drop()
    reader = QAccessible.queryAccessibleInterface(button).actionInterface()
    reader.doAction(reader.pressAction())
    if by == "mouse":
        QTest.mouseRelease(button, Qt.LeftButton)
    else:
        QTest.keyRelease(button, Qt.Key_Space)
    assert button.isDown() and not clicks
    QTest.qWait(250)
    assert clicks == [1] and acted()


def test_a_button_that_the_line_does_not_offer_does_nothing(aligned, main_window):
    """A screen reader lets go of a button a moment after it pressed it."""
    section = main_window.field.section
    section.align_locked, section.selected_traces = True, [section.contours["d1"][0]]
    main_window.field.generateView()
    assert said(aligned) == ("Arrow keys move the selected traces.", "Deselect traces")
    aligned.unlock_button.click()
    assert section.align_locked


def test_the_tab_key_passes_by_the_buttons_of_the_line(armed, main_window):
    panel, button, _ = armed
    panel.options_button.setFocus()
    reached = []
    while QApplication.focusWidget() not in reached:
        reached.append(QApplication.focusWidget())
        QTest.keyClick(reached[-1], Qt.Key_Tab)
    assert panel.left in reached and button not in reached


@pytest.fixture
def counted(main_window):
    """(a button by itself, a list that gets an item with each click)."""
    from PyReconstruct.modules.gui.popup.armed_button import ArmedButton
    button, clicks = ArmedButton("Do it", main_window.field), []
    button.clicked.connect(lambda: clicks.append(1))
    return button, clicks


def test_the_second_press_of_a_double_click_does_nothing(counted):
    button, clicks = counted
    QTest.mouseClick(button, Qt.LeftButton)
    QTest.mouseDClick(button, Qt.LeftButton)  # only the second press, as Qt tells of it
    QTest.mouseRelease(button, Qt.LeftButton)
    assert clicks == [1]
    QTest.mouseClick(button, Qt.LeftButton)
    assert clicks == [1, 1]


@pytest.mark.parametrize("ended", [False, True])
def test_another_mouse_button_changes_nothing_for_a_press(counted, ended):
    button, clicks = counted
    QTest.mousePress(button, Qt.LeftButton)
    if ended:
        button.drop()
    QTest.mousePress(button, Qt.RightButton)
    QTest.mouseMove(button, OUTSIDE)
    QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.RightButton)
    QTest.mouseRelease(button, Qt.LeftButton)
    assert clicks == ([] if ended else [1])


def test_a_press_gives_the_keyboard_back_to_the_field(armed, main_window):
    """A box for a section number had it."""
    panel, button, acted = armed
    panel.options_button.click()
    QTest.qWait(10)
    QTest.mouseClick(panel.first, Qt.LeftButton, pos=QPoint(8, panel.first.height() // 2))
    assert panel.first.hasFocus()
    blended = []
    main_window.blend_act.triggered.connect(lambda: blended.append(1))
    QTest.mousePress(button, Qt.LeftButton)
    QTest.mouseMove(button, OUTSIDE)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key_Space)
    assert blended == [1]
    QTest.mouseRelease(button, Qt.LeftButton, pos=OUTSIDE)
    assert not acted()


@pytest.mark.parametrize("paged", [False, True])
def test_the_line_follows_the_columns_before_they_are_read(aligned, main_window, monkeypatch, paged):
    if paged:
        main_window.changeSection(5)
    line = said(aligned)
    own = aligned.right.currentIndex()
    gate = holdReads(monkeypatch)
    try:
        for index, shown in ((0, False), (own, True)):
            aligned.right.setCurrentIndex(index)
            end = time.monotonic() + 5
            while (aligned.columns[1] is not None) != shown:
                assert time.monotonic() < end
                QTest.qWait(5)
            assert len(aligned.waiting) or not shown
            assert aligned.keys_row.isVisible() == shown
        assert said(aligned) == line
    finally:
        gate.set()
    settle(aligned)


def test_it_does_not_promise_what_the_field_refuses(aligned, main_window, monkeypatch):
    from PyReconstruct.modules.gui.main import field_widget_2_trace as traces
    field, series, refused = main_window.field, main_window.series, []
    monkeypatch.setattr(traces, "notify", refused.append)
    section = field.section
    trace = section.contours["d1"][0]
    series.setAttr("d1", "locked", True)
    # the section moves all the same
    field.generateView()
    assert said(aligned) == (MOVES,)
    section.selected_traces = [trace]
    field.generateView()
    assert said(aligned) == ("A selected trace is in a locked object and cannot move.", "Deselect traces")
    before = list(trace.points)
    field.translate(0.1, 0)
    assert trace.points == before and len(refused) == 1
    QTest.mouseClick(aligned.deselect_button, Qt.LeftButton)
    assert section.selected_traces == [] and said(aligned) == (MOVES,)
    # a copy that could not be read again takes no edit
    series.markSectionPutBack(4, None)
    field.generateView()
    cannot = "Section 4 cannot be edited until it is read again. Go to two other sections, then back."
    assert said(aligned) == (cannot,)
    place = section.tform.getList()
    field.translate(0.1, 0)
    assert section.tform.getList() == place and len(refused) == 2
    section.align_locked = True
    section.selected_traces = [trace]
    field.generateView()
    assert said(aligned) == (cannot,)
    # as it says
    for n in (1, 0, 4):
        main_window.changeSection(n)
    assert not field.section.predatesPutBack()
    assert said(aligned) != (cannot,)


## ------------------------------------------------------------ what it costs

@pytest.mark.parametrize("behind", [False, True])
def test_a_redraw_of_the_field_reads_no_transform(followed, main_window, covered, monkeypatch, behind):
    """But for a new alignment, which is cut where it is when it comes."""
    if behind:
        covered()
    section, asked = main_window.field.section, []
    for name in section.tforms:
        monkeypatch.setattr(section.tforms[name], "getList", lambda: asked.append(1))
        monkeypatch.setattr(section.tforms[name], "map", lambda *a, **k: asked.append(1))
    for _ in range(3):
        main_window.field.tellSideView()
    assert asked == []
    monkeypatch.undo()
    section.tforms["new"] = Transform([1, 0, 0.5, 0, 1, 0])
    main_window.field.tellSideView()
    section.tforms["new"] = Transform([1, 0, 3, 0, 1, 0])
    main_window.field.tellSideView()
    place = [v / MAG for v in OBJECT]
    assert followed.pins["new"][0] == pytest.approx((place[0] + 0.5 / MAG, place[1]))
    del section.tforms["new"]


def test_the_numbers_work_out_the_height_of_the_rows_once(drawn, monkeypatch):
    asked = []
    real = type(drawn).fitScale
    monkeypatch.setattr(type(drawn), "fitScale", lambda self: (asked.append(1), real(self))[1])
    drawn.gutter.grab()
    assert len(asked) == 1
    asked.clear()
    drawn.setCurrent(130)
    drawn.gutter.grab()
    assert len(asked) == 1


def test_the_numbers_are_drawn_again_only_for_another_section(followed, main_window, monkeypatch):
    painted = []
    for gutter in followed.gutters.values():
        monkeypatch.setattr(gutter, "update", lambda *a: painted.append(1))
    main_window.field.generateView()
    settle(followed)
    assert painted == []
    main_window.changeSection(5)
    assert len(painted) == 2


@pytest.mark.parametrize("last", [0.05, 0.001])
def test_the_number_of_the_last_row_is_whole(drawn, last):
    """However thin the row is that it stands beside."""
    gutter = drawn.gutter
    drawn.setCut(cut(), list(range(100, 200)), [0.05] * 99 + [last])
    gutter.resize(gutter.width(), drawn.height())
    ground = grabbed(gutter)[2, -8]
    half = gutter.fontMetrics().height() / 2

    def ink(n, lane):
        """How high the number of section n is written, or its arrow drawn."""
        drawn.setCurrent(n)
        y = next(y for number, y, _ in gutter.shownNumbers() if number == n)
        lines = (grabbed(gutter)[:, lane] != ground).any(axis=2).any(axis=1)
        return lines[max(0, round(y - half)):].sum() if n == 199 else lines[round(y - half):round(y + half)].sum()

    # digits are as high as each other, so a number cut short is less high
    for lane in (slice(gutter.ARROW + 1, gutter.width() - 5), slice(0, gutter.ARROW)):
        assert ink(199, lane) >= ink(144, lane) > 5
    drawn.setCurrent(199)
    shown = [y for _, y, _ in gutter.shownNumbers()]
    assert min(np.diff(shown)) >= gutter.fontMetrics().height()
    assert drawn.rowAt(gutter.shownNumbers()[-1][2]) == 99


## ----------------------------------------------------- what cannot be read

@pytest.mark.parametrize("why", ["five numbers", "no number", "the memory it takes", "the reader"])
def test_a_row_that_cannot_be_read_says_so_and_the_others_are_shown(aligned, main_window, monkeypatch, why):
    """Nothing waits for it, and a Redraw reads it once it can."""
    from PyReconstruct.modules.gui.popup import side_view as gui
    from PyReconstruct.modules.gui.utils import errors
    monkeypatch.setattr(errors, "show_error_report", lambda *args, **kwargs: None)  # it would wait for a click
    window, n = aligned, main_window.field.section.n
    bad = next(i for i, m in enumerate(window.numbers) if m != n and window.drawn[m].outlines)
    section, right = window.numbers[bad], window.left.currentData()
    real = {name: getattr(gui, name) for name in ("sectionSources", "imageBytes", "readRows")}

    def sources(*args):
        found = real["sectionSources"](*args)
        matrix = found[section].tforms[right].getList()
        found[section].tforms[right] = Transform(matrix[:5] if why == "five numbers" else [*matrix[:5], None])
        return found

    def failing(name):
        def read(source, *args):
            if source.n == section:
                raise MemoryError("too large")
            return real[name](source, *args)
        return read

    if why in ("five numbers", "no number"):
        monkeypatch.setattr(gui, "sectionSources", sources)
    else:
        name = "imageBytes" if why == "the memory it takes" else "readRows"
        monkeypatch.setattr(gui, name, failing(name))
    window.redraw()
    settle(window)
    for picture in (window.pictures[0, axis] for axis in (sv.ALONG_X, sv.ALONG_Y)):
        assert [i for i, row in enumerate(picture.rows) if row.problem.startswith("image not read")] == [bad]
    for name, was in real.items():
        monkeypatch.setattr(gui, name, was)
    window.redraw()
    settle(window)
    assert not any(row.problem for row in window.pictures[0, sv.ALONG_X].rows)
