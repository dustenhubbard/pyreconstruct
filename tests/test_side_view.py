"""The side view: cuts down through the stack (backend/view/side_view.py) and
the window that shows them (gui/popup/side_view.py).

The series is made up. Every image is black with a 2 um square at the object
and a 1 um square 3.5 um to its right, drawn at the same pixels on every
section, so a transform alone decides where a square's edges land in a cut.
"""

import hashlib
import os
import threading
import time

import numpy as np
import pytest
import zarr
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.backend.view import side_view as sv
from PyReconstruct.modules.datatypes import Series, Trace, Transform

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


def test_both_cuts_go_through_the_same_place_in_the_tissue(series):
    sources = sv.sectionSources(series)
    point = lambda n: OBJECT
    x, y = OBJECT
    assert sv.cutCenter(sources, "default", MOVED_X, point) == pytest.approx((x + STEP_X, y))
    assert sv.cutCenter(sources, "local", MOVED_X, point) == pytest.approx(OBJECT)
    # the section has no such transform: the nearest one that has it
    del sources[MOVED_X].tforms["default"]
    assert sv.cutCenter(sources, "default", MOVED_X, point) == pytest.approx(OBJECT)
    assert sv.cutCenter(sources, "gone", MOVED_X, point) is None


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
    assert titles[0, sv.ALONG_X] == "local (this object's alignment): cut along x, at y = 6.00 µm"
    assert titles[1, sv.ALONG_Y] == "default: cut along y, at x = 4.00 µm"
    for picture in opened.pictures.values():
        assert all(row.inside.any() for row in picture.rows)


def test_the_marks_sit_on_the_edges_in_the_image(opened):
    for picture in opened.pictures.values():
        for row, marks in zip(picture.rows, picture.marks):
            assert edges(row)[:2] == pytest.approx(marks, abs=2 * COLUMN)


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
    opened.stretch.setCurrentIndex(opened.stretch.findData(10))
    opened.resize(opened.width(), 380)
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


def moveFirst(main_window, dy):
    """Move the object's first trace on the shown section, select none, and
    give the trace back: a move changes the order."""
    section = main_window.field.section
    section.selected_traces = [moved] = [section.contours["d1"][0]]
    section.translateTraces(0, dy)
    main_window.field.saveState()
    section.selected_traces = []
    return moved


def pageAway(main_window):
    """Far enough for section 3 to be read again, and back."""
    for n in (5, 6, 3):
        main_window.changeSection(n)


def redrawn(window):
    """Where the cuts go through after Redraw, along y, in "default"."""
    window.redraw_button.click()
    wait(window)
    return window.cuts[1, sv.ALONG_X].center[1]


def answered(window):
    """The same, with the click made after the window's question was read."""
    end = time.monotonic() + 10
    while not window._questionRead():
        assert time.monotonic() < end, "the question did not come on screen"
        QTest.qWait(10)
    return redrawn(window)


def test_redraw_follows_the_trace(opened, main_window):
    addNear(main_window, 0.5)
    moveFirst(main_window, 2)     # past the other one, which is now nearer to the old place
    assert redrawn(opened) == pytest.approx(8)
    assert -1 in np.round(opened.pictures[1, sv.ALONG_X].marks[3], 6)


ASKED = 'The traces of "d1" on section 3 changed, so the cuts stay where they were.'


def test_the_place_stays_through_undo_redo_and_paging(opened, main_window):
    field = main_window.field
    addNear(main_window, 3)
    redrawn(opened)
    moveFirst(main_window, 4)     # to 10, past the other at 9
    assert redrawn(opened) == pytest.approx(10)
    field.undoState()
    assert redrawn(opened) == pytest.approx(10)
    assert opened.message.startswith(ASKED)
    field.undoState(redo=True)
    assert redrawn(opened) == pytest.approx(10)
    assert ASKED not in opened.message
    main_window.changeSection(5)
    main_window.changeSection(6)
    assert redrawn(opened) == pytest.approx(10)
    main_window.changeSection(3)
    assert redrawn(opened) == pytest.approx(10)
    assert ASKED not in opened.message
    section = field.section
    section.selected_traces = [trace] = [t for t in section.contours["d1"] if t.getCentroid()[1] > 9.5]
    section.translateTraces(0, -3)
    assert redrawn(opened) == pytest.approx(10)
    assert opened.message.startswith(ASKED)
    assert answered(opened) == pytest.approx(7)
    assert opened.trace is trace and ASKED not in opened.message


@pytest.mark.parametrize("paged", [False, True])
def test_a_copy_left_in_the_old_place_is_not_taken_for_the_trace(opened, main_window, paged):
    field = main_window.field
    addNear(main_window, 0)
    field.section.contours["d1"][1].tags = {"copy"}
    redrawn(opened)
    moveFirst(main_window, 4)
    assert redrawn(opened) == pytest.approx(10)
    if paged:
        pageAway(main_window)
        assert redrawn(opened) == pytest.approx(10)
        assert ASKED not in opened.message
    field.section.selected_traces = [t for t in field.section.contours["d1"] if not t.tags]
    field.section.deleteTraces()
    field.saveState()
    left, = field.section.contours["d1"]
    assert left.tags == {"copy"} and not field.section.selected_traces
    for _ in range(2):
        assert redrawn(opened) == pytest.approx(10)
        assert opened.trace is not left and opened.message.startswith(ASKED)


@pytest.mark.parametrize("paged", [False, True])
def test_a_trace_that_took_the_place_of_the_first_is_not_followed(opened, main_window, paged):
    field = main_window.field
    first, = field.section.contours["d1"]
    addNear(main_window, 3)
    other, = (t for t in field.section.contours["d1"] if t is not first)
    first.tags, other.tags = {"first"}, {"other"}
    field.saveState()
    assert redrawn(opened) == pytest.approx(6)
    # back in the same order, each where the other one was
    for trace, dy in ((first, 4), (other, -3), (first, -1)):
        field.section.selected_traces = [trace]
        field.section.translateTraces(0, dy)
    field.section.selected_traces = []
    field.saveState()
    if not paged:
        assert redrawn(opened) == pytest.approx(9)
        assert opened.trace is first
        return
    pageAway(main_window)
    assert redrawn(opened) == pytest.approx(6)
    other, = (t for t in field.section.contours["d1"] if t.tags == {"other"})
    assert opened.trace is not other
    field.section.selected_traces = [other]
    field.section.translateTraces(0, -2)
    field.section.selected_traces = []
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED)


def loseTrace(main_window, paged):
    """Leave the object with one changed trace that the window does not know,
    selected for something else."""
    field = main_window.field
    if paged:
        pageAway(main_window)
        trace, = field.section.contours["d1"]
    else:
        addNear(main_window, 0)
        first, trace = field.section.contours["d1"]
        field.section.selected_traces = [first]
        field.section.deleteTraces()
    field.section.selected_traces = [trace]
    field.section.translateTraces(0, 4)
    field.saveState()
    return trace


@pytest.mark.parametrize("paged", [False, True])
def test_cancel_neither_answers_nor_hides_the_question(opened, main_window, paged):
    trace = loseTrace(main_window, paged)
    opened.redraw_button.click()
    opened.cancel_button.click()
    assert opened.message.startswith(ASKED) and "Canceled: 7 of 7" in opened.message
    assert redrawn(opened) == pytest.approx(6)      # clicked before it was on screen
    assert opened.message.startswith(ASKED)
    assert answered(opened) == pytest.approx(10)
    assert opened.trace is trace and ASKED not in opened.message


@pytest.mark.parametrize("canceled", [False, True])
@pytest.mark.parametrize("paged", [False, True])
def test_a_changed_control_does_not_answer_the_question(opened, main_window, paged, canceled):
    trace = loseTrace(main_window, paged)
    opened.redraw_button.click()
    if canceled:
        opened.cancel_button.click()
    for width in (8, 9):
        opened.width_um.setValue(width)
        end = time.monotonic() + 10
        while opened.redraw_timer.isActive() or opened.waiting or not opened._questionRead():
            assert time.monotonic() < end, "it was not drawn again"
            QTest.qWait(10)
        assert opened.cuts[1, sv.ALONG_X].width == width
        assert opened.cuts[1, sv.ALONG_X].center[1] == pytest.approx(6)
        assert opened.trace is not trace and opened.message.startswith(ASKED)
    opened.redraw()               # one read replaces another
    opened.redraw()
    wait(opened)
    assert opened.cuts[1, sv.ALONG_X].center[1] == pytest.approx(6)
    assert answered(opened) == pytest.approx(10)


def test_a_double_click_does_not_answer_its_own_question(opened, main_window, monkeypatch):
    monkeypatch.setattr(QApplication, "doubleClickInterval", lambda: 60_000)
    loseTrace(main_window, True)
    assert redrawn(opened) == pytest.approx(6)
    end = time.monotonic() + 10
    while opened.asked_at is None:
        assert time.monotonic() < end, "the question did not come on screen"
        QTest.qWait(5)
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED)


def test_other_messages_keep_the_question(opened, main_window):
    loseTrace(main_window, True)
    redrawn(opened)
    main_window.field.propagate_tform = True
    try:
        opened.goToSection(5)
    finally:
        main_window.field.propagate_tform = False
    assert opened.message.startswith(ASKED) and "End propagation recording first" in opened.message
    # opened anew, on the middle of the view, there is no trace to ask about
    main_window.field.section.selected_traces = []
    main_window.openSideView()
    wait(opened)
    assert ASKED not in opened.message and opened.asked_at is None


def test_a_trace_selected_for_something_else_is_not_followed(opened, main_window):
    field = main_window.field
    addNear(main_window, 3)
    redrawn(opened)
    pageAway(main_window)
    other = field.section.contours["d1"][1]
    field.section.selected_traces = [other]
    assert redrawn(opened) == pytest.approx(6)
    pageAway(main_window)
    other = field.section.contours["d1"][1]
    field.section.selected_traces = [other]
    field.section.translateTraces(0, 1)
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED)
    assert answered(opened) == pytest.approx(10)  # selected still, after it asked


@pytest.mark.parametrize("others", [0, 1])
def test_redraw_asks_when_the_trace_changed_out_of_sight(opened, main_window, others):
    field = main_window.field
    if others:
        addNear(main_window, 3)
        redrawn(opened)
    pageAway(main_window)
    moved = moveFirst(main_window, 4)
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED) and "more" not in opened.message
    field.section.selected_traces = [moved]
    assert answered(opened) == pytest.approx(10)
    assert ASKED not in opened.message
    field.section.selected_traces = []
    assert redrawn(opened) == pytest.approx(10)
    field.undoState()
    assert redrawn(opened) == pytest.approx(10)
    assert opened.message.startswith(ASKED)


@pytest.mark.parametrize("between", [False, True])
@pytest.mark.parametrize("change", ["delete", "rename"])
def test_the_trace_that_is_left_is_not_taken_for_the_one_that_went(opened, main_window, change, between):
    field = main_window.field
    first = field.section.contours["d1"][0]
    addNear(main_window, 3)
    if between:
        redrawn(opened)
    field.section.selected_traces = [first]
    if change == "delete":
        field.section.deleteTraces()
    else:
        field.section.editTraceAttributes([first], "other", None, None, None)
    field.saveState()
    assert len(field.section.contours["d1"]) == 1
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED)
    field.undoState()
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED) != between


def test_traces_that_changed_places_are_not_mixed_up(opened, main_window):
    field = main_window.field
    first, = field.section.contours["d1"]
    addNear(main_window, 3)
    other, = (t for t in field.section.contours["d1"] if t is not first)
    redrawn(opened)
    for trace, dy in ((first, 3), (other, -3)):
        field.section.selected_traces = [trace]
        field.section.translateTraces(0, dy)
    field.section.selected_traces = []
    field.saveState()
    assert redrawn(opened) == pytest.approx(9)
    field.undoState()
    assert redrawn(opened) == pytest.approx(9)
    assert opened.message.startswith(ASKED)


def test_of_two_equal_outlines_none_is_picked(opened, main_window):
    field = main_window.field
    addNear(main_window, 0)
    second = field.section.contours["d1"][1]
    second.tags = {"started here"}
    field.saveState()
    field.section.selected_traces = [second]
    main_window.openSideView()
    wait(opened)
    pageAway(main_window)
    assert redrawn(opened) == pytest.approx(6)
    assert ASKED not in opened.message
    plain, = (t for t in field.section.contours["d1"] if not t.tags)
    tagged, = (t for t in field.section.contours["d1"] if t.tags)
    field.section.selected_traces = [plain]
    field.section.translateTraces(0, 3)
    field.section.selected_traces = []
    assert redrawn(opened) == pytest.approx(6)
    assert opened.message.startswith(ASKED)
    field.section.selected_traces = [tagged]
    assert answered(opened) == pytest.approx(6)
    assert opened.trace is tagged and ASKED not in opened.message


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
    assert not opened.cuts and opened.pictures[1, sv.ALONG_X].numbers == []
    assert opened.message.startswith('"d1" is no longer in the series.')


def test_with_the_trace_gone_from_its_section_the_nearest_one_is_used(opened, main_window):
    section = main_window.field.section
    section.removeTrace(section.contours["d1"][0], log_event=False)
    opened.redraw()
    wait(opened)
    # section 2, where "default" is off by the step in x
    assert opened.cuts[1, sv.ALONG_X].center == pytest.approx((4 + STEP_X, 6))
    assert opened.message.startswith('No trace of "d1" was found on the section you started from')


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
    state = (list(series.window), series.alignment, series.modified, section.isModified())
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
    assert (list(series.window), series.alignment, series.modified, section.isModified()) == state


def test_the_height_is_to_scale_and_says_when_it_is_not(opened):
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
    assert set(notes) == {"Height stretched 5×"}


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
    from PyReconstruct.modules.gui.popup import side_view as gui
    gate = threading.Event()
    real = gui.readRows

    def held(source, cuts):
        gate.wait(10)
        return real(source, cuts)

    monkeypatch.setattr(gui, "readRows", held)
    opened.redraw()
    try:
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
