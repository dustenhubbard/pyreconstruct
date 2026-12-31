"""The side view: cuts down through the stack (backend/view/side_view.py) and
the window that shows them (gui/popup/side_view.py).

The series is made up. Every image is black with a 2 um square at the object
and a 1 um square 3.5 um to its right, drawn at the same pixels on every
section, so a transform alone decides where a square's edges land in a cut.
"""

import gc
import hashlib
import os
import shutil
import sys
import threading
import time
import weakref

import numpy as np
import pytest
import zarr
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabBar
from shiboken6 import getCppPointer

from PyReconstruct.modules.backend.view import side_view as sv
from PyReconstruct.modules.datatypes import Section, Series, Trace, Transform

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

def contents(folder):
    found = {}
    for root, _, files in os.walk(folder):
        for name in files:
            path = os.path.join(root, name)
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
    while window.waiting and not window.stopped.is_set():
        assert time.monotonic() < end, "the side view did not finish"
        QTest.qWait(5)


def holdReads(monkeypatch):
    """Hold the reading threads until the event this gives is set. No time
    limit, so set it in a `finally`."""
    from PyReconstruct.modules.gui.popup import side_view as gui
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


def test_it_opens_on_the_object_beside_the_shown_alignment(opened):
    assert opened.left.currentData() == "local"
    assert opened.right.currentData() == "default"
    assert opened.windowTitle() == "Side view: d1"
    assert (opened.first.value(), opened.last.value()) == (0, SECTIONS - 1)
    titles = {key: title.text() for key, title in opened.titles.items()}
    assert opened.left.currentText() == "local (this object's)"
    assert titles[0, sv.ALONG_X] == "local: along x, at y = 6.00 µm"
    assert titles[1, sv.ALONG_Y] == "default: along y, at x = 4.00 µm"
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
    assert opened.stretch.currentText() == "Fill"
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
    assert picture.stretched() == ""
    assert picture.height() - picture.AXIS == pytest.approx(50 / WIDTH * picture.pictureWidth(), abs=1)


def test_an_arrow_points_at_the_section_the_field_shows(opened, main_window):
    from PyReconstruct.modules.gui.popup.side_view import CutPicture
    def pointed():
        return {picture.current for picture in opened.pictures.values()}

    def arrowRow(picture):
        """The row the arrow's tip is at, read from the drawn picture."""
        color = picture.palette().windowText().color()
        image = picture.grab().toImage()
        ratio = image.devicePixelRatio()
        x = int((CutPicture.GUTTER - 7) * ratio)
        ys = [y for y in range(image.height()) if image.pixelColor(x, y) == color]
        # the numbers and their ticks leave this column alone but for the arrow
        assert max(ys) - min(ys) < 14 * ratio
        return picture.rowAt(np.mean(ys) / ratio)

    assert pointed() == {3}
    main_window.changeSection(5)
    assert pointed() == {5}
    assert arrowRow(opened.pictures[0, sv.ALONG_X]) == 5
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
                QApplication.sendEvent(picture, QMouseEvent(
                    QEvent.MouseButtonRelease, where, picture.mapToGlobal(where),
                    Qt.LeftButton, Qt.NoButton, Qt.NoModifier,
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
            assert opened.message == "Click a row to go to that section. Blue: no image there."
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
    assert opened.cuts[1, sv.ALONG_X].center == pytest.approx((4, 10))


def test_the_cuts_stay_at_one_place_in_the_tissue(main_window):
    x, y = OBJECT
    main_window.changeSection(MOVED_X)
    section = main_window.field.section
    section.selected_traces = [section.contours["d1"][0]]
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    assert window.cuts[0, sv.ALONG_X].center == pytest.approx((x, y))
    assert window.cuts[1, sv.ALONG_X].center == pytest.approx((x + STEP_X, y))
    # its transform moves the tissue, and the place with it
    section.tforms["default"] = Transform([1, 0, 1, 0, 1, 2])
    redrawn(window)
    assert window.cuts[1, sv.ALONG_X].center == pytest.approx((x + 1, y + 2))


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


def test_a_read_stops_when_the_pixel_size_changes(opened, main_window, monkeypatch):
    main_window.saveAllData()
    gate = holdReads(monkeypatch)
    try:
        opened.redraw()
        main_window.field.setMag(1.5 * MAG)
    finally:
        gate.set()
    wait(opened)
    assert opened.message == "The pixel size changed. Click Redraw."
    assert all(row is None for picture in opened.pictures.values() for row in picture.rows)
    redrawn(opened)
    assert allAt(opened, [1.5 * v for v in OBJECT])


def test_a_row_waits_while_the_lists_refresh(opened, main_window, monkeypatch):
    errors = []                   # not in an error box, which would wait for a click
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    opened.redraw()
    opened.readers.shutdown(wait=True)  # every row is sent, none is shown yet
    data = main_window.series.data.data
    index, data["sections"] = data["sections"], {}
    QTest.qWait(100)
    data["sections"] = index
    assert not errors and opened.waiting == SECTIONS
    wait(opened)
    assert all(row is not None for row in opened.pictures[0, sv.ALONG_X].rows)


@pytest.fixture
def watched(opened, monkeypatch):
    """The window, with every redraw that starts to read, and every error."""
    opened.errors, opened.reads = [], []
    monkeypatch.setattr(sys, "excepthook", lambda *error: opened.errors.append(error))
    start = opened._startReading
    monkeypatch.setattr(opened, "_startReading", lambda: (opened.reads.append(1), start()))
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
    assert (watched.left.currentData(), watched.right.currentData()) == ("local", "default")
    assert allAt(watched, OBJECT) and all(c.width == 8 for c in watched.cuts.values())
    assert all(row is not None for picture in watched.pictures.values() for row in picture.rows)


def test_a_redraw_waits_while_the_pixel_size_changes(watched, main_window):
    before = {key: [edges(row)[:2] for row in p.rows] for key, p in watched.pictures.items()}
    main_window.saveAllData()
    watched.last.setValue(5)
    watched.redraw_timer.start(0)
    main_window.field.setMag(1.5 * MAG)
    drawnOnce(watched)
    assert [source.mag for source in watched.sources.values()] == pytest.approx([1.5 * MAG] * SECTIONS)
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
    assert watched.mags == {n: now[n]["mag"] for n in now} and len(set(watched.mags.values())) == 2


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
    assert set(opened.cuts) == {(1, sv.ALONG_X), (1, sv.ALONG_Y)}
    assert opened.titles[0, sv.ALONG_X].text() == "local: no transform on section 3"
    assert opened.pictures[0, sv.ALONG_X].numbers == []
    assert opened.cuts[1, sv.ALONG_X].center == pytest.approx(OBJECT)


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
    gone = '"d1" is no longer in the series, so it is not marked. '
    assert opened.message.startswith(gone)
    # also after a canceled read, and after the pointer was on a row
    opened.redraw()
    opened.cancel_button.click()
    assert opened.message == f"{gone}Canceled: {SECTIONS} of {SECTIONS} sections were not read."
    picture = opened.pictures[1, sv.ALONG_X]
    picture.hovered.emit("Section 3")
    assert opened.status.text() == "Section 3"
    picture.hovered.emit("")
    assert opened.status.text() == opened.message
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
    wait(opened)
    assert opened.message == "The sections were renumbered. Click Redraw."
    opened.redraw()
    wait(opened)
    picture = opened.pictures[1, sv.ALONG_X]
    assert picture.numbers[:2] == [0, 1] and opened.files == main_window.series.sections
    assert picture.rows[0].problem == sv.NO_IMAGE and picture.rows[1].inside.any()


def test_the_window_changes_nothing(main_window):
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
    before = contents(folder)
    main_window.openSideView()
    window = main_window.side_view
    wait(window)
    window.width_um.setValue(4)
    window.right.setCurrentIndex(window.right.findData("no-alignment"))
    window.stretch.setCurrentIndex(3)
    window.redraw()
    wait(window)
    assert contents(folder) == before
    assert (series.alignment, series.modified, section.isModified()) == state
    # the field is narrower beside the panel, as beside a list
    assert middle() == pytest.approx(shown)


def test_the_height_can_be_to_scale_and_says_when_it_is_not(opened):
    opened.stretch.setCurrentIndex(opened.stretch.findText("To scale"))
    picture = opened.pictures[0, sv.ALONG_X]
    to_scale = SECTIONS * 0.05 / WIDTH * picture.pictureWidth()
    assert picture.height() - picture.AXIS == pytest.approx(to_scale, abs=1)
    notes = []
    for each in opened.pictures.values():
        each.paintNote = lambda painter, text: notes.append(text)
    opened.grab()
    assert notes == []
    opened.stretch.setCurrentIndex(opened.stretch.findData(5))
    assert picture.height() - picture.AXIS == pytest.approx(5 * to_scale, abs=1)
    opened.grab()
    assert set(notes) == {"Height 5×"}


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
    from PyReconstruct.modules.gui.popup import side_view as gui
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
    opened.readers.shutdown(wait=True)  # every row is sent, none is shown yet
    opened.cancel()
    QTest.qWait(50)
    assert all(row is None for row in opened.pictures[0, sv.ALONG_X].rows)
    assert opened.waiting == SECTIONS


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
