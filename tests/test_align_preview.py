"""Planning an alignment in the side view (gui/popup/side_view.py with
gui/popup/align_panel.py): what it shows before anything is written.

The series is made up, with images: "default" jumps at two sections, images and
traces together. tests/test_align_object.py tells what the command writes.
"""

import json
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle, QTextEdit, QWidget
from test_align_object import check, copyOf, groups, jumps, keep, keptCopies, tforms
from test_lazy_sections import _kept, _stubbed
from test_side_view import (  # noqa: F401
    contents,
    cutDone,
    fileReads,
    grabbed,
    holdReads,
    insertSection,
    pickUp,
    putBack,
    savePNG,
    settle,
    started,
    # these run here too, with the buttons that `armed` gives below
    test_a_click_without_a_press_acts,
    test_a_press_of_a_screen_reader_ends_as_one_of_the_mouse_does,
    test_a_press_that_ended_does_not_let_go_for_a_screen_reader,
    test_a_press_ends_when_its_button_is_hidden,
    test_a_press_gives_the_keyboard_back_to_the_field,
    test_a_press_that_ended_stays_ended_when_the_pointer_comes_back,
    test_a_screen_reader_does_not_let_go_of_a_later_press,
    wait,
)
from test_store_open import store_root, switch_on  # noqa: F401

from PyReconstruct.modules.backend.view import side_view as sv
from PyReconstruct.modules.datatypes import Series, Trace, Transform, lazy_sections

pytestmark = pytest.mark.gui

MAG = 0.041                                # few samples fall on the border of two pixels
SIZE = 300                                 # pixels: 12.3 um
SECTIONS = 24
JUMPS = {8: (0.5, 0.0), 16: (0.1, -0.4)}  # in "default", from that section on
ON = range(1, 23)                          # the sections "d1" is traced on
SHOWN = 12                                 # the section the field shows


def picture(n):
    """Tissue that differs along both cuts, and a little from section to section."""
    x, y = np.meshgrid(np.arange(SIZE) * MAG, (SIZE - 1 - np.arange(SIZE)) * MAG)
    tissue = 110 + 40 * np.sin(2.1 * x + 1.3 * y + n / 9) + 30 * np.cos(1.7 * y - 0.6 * x)
    tissue[(abs(x - 4) < 1) & (abs(y - 6) < 1)] = 220
    return tissue.astype(np.uint8)


@pytest.fixture
def series_jser(qapp, tmp_path):
    folder = tmp_path / "stack"
    folder.mkdir()
    files = [str(folder / f"s{n}.png") for n in range(SECTIONS)]
    for n, file in enumerate(files):
        savePNG(file, picture(n))
    series = Series.new(files, "PLAN", MAG, 0.05)
    x = y = 0
    for n in range(SECTIONS):
        x, y = x + JUMPS.get(n, (0, 0))[0], y + JUMPS.get(n, (0, 0))[1]
        section = series.loadSection(n)
        section.tforms["default"] = Transform([1, 0, x, 0, 1, y])
        for name, dx in (("d1", 0), ("d2", 3)):
            if name == "d1" and n not in ON:
                continue
            trace = Trace(name, (255, 220, 0))
            trace.points = [(3 + dx, 5), (5 + dx, 5), (5 + dx, 7), (3 + dx, 7)]
            trace.closed = True
            section.addTrace(trace, log_event=False)
        section.save()
    series.code = "PLAN"
    series.window = [2, 4, 4, 4]
    series.save()
    path = folder / "PLAN.jser"
    series.saveJser(str(path))
    series.close()
    return path


@pytest.fixture
def window(main_window, monkeypatch):
    """The main window with "d1" selected. It keeps a list of what the side
    view reads: (section, the alignments)."""
    from PyReconstruct.modules.gui.popup import side_view as gui
    real, main_window.read = gui.readRows, []

    def reading(source, cuts):
        main_window.read.append((source.n, *sorted({cut.alignment for cut in cuts})))
        return real(source, cuts)

    monkeypatch.setattr(gui, "readRows", reading)
    main_window.changeSection(SHOWN)
    pick(main_window)
    yield main_window
    if main_window.side_view is not None:
        main_window.side_view.cancel()


@pytest.fixture
def view(window):
    """The side view with an alignment around "d1" planned, at rest."""
    window.alignobject_act.trigger()
    settle(window.side_view)
    window.read.clear()
    return window.side_view


def pick(window, name="d1"):
    section = window.field.section
    section.selected_traces = [section.contours[name][0]]


def press(button):
    QTest.mouseClick(button, Qt.LeftButton)


def shown(view, column=1):
    """What the pictures of a column show: values, where there is an image,
    and the marks."""
    pictures = [view.pictures[column, axis] for axis in (sv.ALONG_X, sv.ALONG_Y)]
    rows = [row for picture in pictures for row in picture.rows]
    assert None not in rows
    return (
        np.array([row.values for row in rows]), np.array([row.inside for row in rows]),
        [mark for picture in pictures for mark in picture.marks],
    )


def same(a, b):
    """True if two columns show the same. A sample on the border of two pixels
    can fall to either, for the last digits of a transform."""
    off = np.abs(a[0].astype(int) - b[0])[a[1] & b[1]]
    return (
        np.array_equal(a[1], b[1]) and off.max() <= 10 and np.count_nonzero(off) < off.size / 100
        and all(m == pytest.approx(m0, abs=1e-6) for m, m0 in zip(a[2], b[2], strict=True))
    )


def select(view, i):
    items = view.align.jump_list
    items.setCurrentItem(items.topLevelItem(i))


def preview():
    from PyReconstruct.modules.gui.popup.side_view import PREVIEW
    return PREVIEW


## -------------------------------------------------------------------- the start

def test_the_button_plans_around_the_object_shown(window):
    window.sideview_act.trigger()
    view = window.side_view
    settle(view)
    place = {key[1]: cut.center for key, cut in view.cuts.items()}
    assert view.align_button.isEnabled() and view.align_button.text() == "Align around d1…"
    window.changeSection(18)
    pick(window, "d2")  # what is selected does not matter here
    press(view.align_button)
    settle(view)
    assert view.align.obj_name == "d1" and view.align_title.text() == "Align around d1"
    assert view.align.isVisible() and view.align_button.isHidden()
    assert {key[1]: cut.center for key, cut in view.cuts.items()} == place  # the same place
    assert view.align.stay_box.currentText() == "Sections 16 to 23"  # with the section in the field


def test_the_button_is_off_without_an_object(window):
    window.field.deselectAllTraces()
    window.sideview_act.trigger()
    assert not window.side_view.align_button.isEnabled()


def test_the_menu_takes_the_object_shown_when_nothing_is_selected(window, main_window_dialogs):
    """A click on a row, to look at a jump, clears the selection."""
    window.sideview_act.trigger()
    window.side_view.goToSection(16)
    assert not window.field.section.selected_traces
    window.alignobject_act.trigger()
    assert window.side_view.align.obj_name == "d1" and not main_window_dialogs.notices
    # not that of a panel nobody sees
    window.side_view.close()
    window.alignobject_act.trigger()
    assert window.side_view.align is None and "Select a trace" in str(main_window_dialogs.notices)


def test_the_command_again_keeps_what_was_chosen(view, window):
    check(view.align, 0, False)
    plan = view.align
    pick(window)
    window.alignobject_act.trigger()
    assert view.align is plan and not jumps(plan)[0][3]
    pick(window, "d2")
    window.alignobject_act.trigger()
    assert view.align is not plan and view.align.obj_name == view.name == "d2"
    # and a side view of something else ends it
    pick(window)
    window.sideview_act.trigger()
    assert view.align is None and view.name == "d1"


@pytest.mark.parametrize("set_for, source", [("d2", "default"), ("d1", "fit"), (None, "fit")])
def test_it_does_not_copy_an_alignment_made_for_another_object(window, set_for, source):
    """Its shifts would come along unseen."""
    window.series.addAlignment("fit", "default")
    window.createContextMenus()
    window.changeAlignment("fit", overwrite=True)
    for name in ("d1", "d2"):
        window.series.setAttr(name, "alignment", "fit" if name == set_for else "default")
    pick(window)
    window.alignobject_act.trigger()
    assert window.side_view.align.source() == window.side_view.left.currentData() == source


def test_the_columns_are_before_and_preview(view):
    heads = (view.before_label, view.preview_label)
    assert [head.text() for head in heads] == ["Before", "Preview"]
    assert all(head.isVisible() for head in heads) and view.left.isVisible() and view.right.isHidden()
    view.align.cancel_button.click()
    assert not any(head.isVisible() for head in heads) and view.right.isVisible()
    assert view.align_button.isVisible() and view.align_title.isHidden()


## ------------------------------------------------------------------ the preview

@pytest.mark.parametrize("stays", [0, 1, 2])
@pytest.mark.parametrize("even", [False, True])
def test_the_preview_is_what_the_new_alignment_gives(view, window, stays, even):
    plan = view.align
    keep(plan, stays)
    plan.even_box.setChecked(even)
    settle(view)
    before, planned = shown(view, 0), shown(view)
    assert not same(before, planned)
    assert sum(bool(marks) for marks in planned[2]) >= len(ON)
    press(plan.make_button)
    settle(view)
    assert view.align is None and view.right.currentData() == "d1"
    assert view.cuts[1, sv.ALONG_X].alignment == "d1"
    assert same(shown(view), planned) and same(shown(view, 0), before)


def stored(series):
    """What each section's file has, or is to have once it is filled."""
    found = {}
    for n, name in series.sections.items():
        stub = lazy_sections.workingSection(series, n)
        found[n] = stub[1]() if stub is not None else json.loads(Path(series.getwdir(), name).read_bytes())
    return found


@pytest.mark.parametrize("end", ["cancel", "close", "a click that is refused"])
@pytest.mark.parametrize("unsaved", [False, True])
def test_planning_makes_no_alignment_and_changes_no_section(window, unsaved, end):
    """From before the panel opens. Opening it writes the edits made before
    to the working files, and nothing else."""
    series, folder = window.series, os.path.dirname(window.series.filepath)
    if unsaved:
        move(window)  # the first one copies the alignment to every section
        window.saveAllData()
    files, sections, names = contents(folder, window.field), stored(series), series.alignmentNames()
    if unsaved:
        move(window)
        pick(window)
        sections[SHOWN] = json.loads(json.dumps(window.field.section.getDict()))
    # what a save writes now is all that opening it may write
    expected = json.loads(json.dumps(series.getDict())) if unsaved else None
    options = {name: series.getOption(name) for name in series.qsettings_defaults}
    selected = list(window.field.section.selected_traces)
    undos = window.field.series_states.canUndo()
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    check(view.align, 0, False)
    keep(view.align, 1)
    view.align.even_box.setChecked(True)
    assert all(preview() not in s.tforms for s in view._heldSections())
    if end == "cancel":
        view.align.cancel_button.click()
    elif end == "close":
        view.close()
    else:
        window.makeAlignment()  # before the preview is read
    settle(view)
    now = contents(folder, window.field)
    changed = {os.path.basename(f) for f in files.keys() | now.keys() if files.get(f) != now.get(f)}
    assert changed - {"PLAN.ser"} == ({"PLAN.12"} if unsaved else set()) and (unsaved or not changed)
    if unsaved:
        assert json.loads(Path(series.filepath).read_bytes()) == expected
    assert {name: series.getOption(name) for name in options} == options
    assert len(selected) == 1 and window.field.section.selected_traces == selected
    assert stored(series) == sections and series.alignmentNames() == names and series.alignment == "default"
    assert series.modified == unsaved and window.field.series_states.canUndo() == undos


@pytest.fixture
def kept(series_jser, switch_on):  # noqa: F811
    """The series in its local store, so that the next open fills each
    section's file when it is read first."""
    _kept(series_jser)


def test_planning_fills_the_files_of_sections_with_what_they_have(kept, window):
    series, before = window.series, stored(window.series)
    assert len(_stubbed(series)) > 10
    window.alignobject_act.trigger()
    settle(window.side_view)
    window.side_view.align.cancel_button.click()
    assert stored(series) == before and not series.modified


def test_a_choice_shows_at_once_and_exactly_when_read(view, window, monkeypatch):
    check(view.align, 1, False)
    settle(view)
    window.read.clear()
    before = shown(view)
    gate = holdReads(monkeypatch)
    try:
        check(view.align, 1, True)  # up and down, so the other cut goes through other tissue
        slid = shown(view)
        assert not window.read and not same(slid, before)
        QTest.qWait(300)
        assert same(shown(view), slid)  # until it is read
    finally:
        gate.set()
    settle(view)
    exact = shown(view)
    assert not same(exact, slid)
    assert exact[2] == slid[2]  # the marks were right at once
    view.redraw_button.click()
    settle(view)
    assert same(shown(view), exact)
    # and the row along the jump was near enough to judge by
    rows = slice(SECTIONS + 16, None)
    both = exact[1][rows] & slid[1][rows]
    assert abs(exact[0][rows].astype(int) - slid[0][rows])[both].mean() < 10 < (
        abs(exact[0][rows].astype(int) - before[0][rows])[both].mean()
    )


def test_only_the_rows_that_move_are_read(view, window):
    check(view.align, 0, False)
    settle(view)
    assert sorted(window.read) == [(n, preview()) for n in range(8)]


def test_what_stays_in_place_reads_nothing(view, window):
    pictures, shifts = shown(view), view.align.shifts()
    keep(view.align, 0)
    assert view.align.shifts() != shifts
    settle(view)
    assert window.read == [] and same(shown(view), pictures)
    # also the group with the section the cuts were placed on moved
    check(view.align, 1, False)
    settle(view)
    assert sorted(window.read) == [(n, preview()) for n in range(16, SECTIONS)]


def test_a_choice_taken_back_is_exact_again(view, window):
    pictures = shown(view)
    check(view.align, 0, False)
    check(view.align, 0, True)
    settle(view)
    assert same(shown(view), pictures)
    assert sorted(window.read) == [(n, preview()) for n in range(8)]


def test_a_choice_while_it_reads_is_not_lost(view, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        view.redraw_button.click()
        check(view.align, 0, False)
        check(view.align, 1, False)
        QTest.qWait(300)
        view.update_timer.stop()
    finally:
        gate.set()
    wait(view)
    # nothing moves now, and no row shows the plan before
    assert view.align.moving() == 0 and same(shown(view), shown(view, 0))
    view.update_timer.start()
    settle(view)
    assert same(shown(view), shown(view, 0))


def test_a_read_that_is_canceled_leaves_the_pictures_before(view, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        check(view.align, 0, False)
        started(view)
        view.cancel_button.click()
    finally:
        gate.set()
    settle(view)
    shown(view, 0)  # all there
    rows = view.pictures[1, sv.ALONG_X].rows
    assert [row is None for row in rows] == [n < 8 for n in range(SECTIONS)]


def test_another_alignment_to_copy(window):
    window.series.addAlignment("older", "default")
    section = window.series.loadSection(5)
    section.tforms["older"] = Transform([1, 0, 0.2, 0, 1, 0])
    section.save()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    copyOf(view.align, "older")
    settle(view)
    assert view.align.source() == "older" and view.cuts[0, sv.ALONG_X].alignment == "older"
    assert view.pictures[0, sv.ALONG_X].marks[5] == pytest.approx(
        [m + 0.2 for m in view.pictures[0, sv.ALONG_X].marks[4]]
    )
    assert '"older" does not change' in view.align.what.text()


## ------------------------------------------------------------- on the pictures

@pytest.fixture
def drawn(qapp):
    """A gray picture by itself, of 60 sections with 10 pixels each."""
    from PyReconstruct.modules.gui.popup.side_view import CutPicture, SectionNumbers
    picture = CutPicture()
    picture.resize(300, 100)
    picture.setStretch(None)
    picture.setRoom(600)
    picture.setCut(sv.Cut("default", (0, 0), sv.ALONG_X, 10.0), list(range(60)), [0.05] * 60)
    for i in range(60):
        picture.setRow(i, sv.Row(np.full(sv.COLUMNS, 220, np.uint8), np.ones(sv.COLUMNS, bool), ""), [])
    picture.gutter = SectionNumbers()
    picture.gutter.setPicture(picture)
    picture.gutter.resize(picture.gutter.width(), picture.height())
    return picture


def dark(picture, n, columns=slice(0, 200)):
    """How much of the line above a section is dark, and how many pixels
    high it is."""
    top = round(picture.AXIS + picture.edges[n] * picture.rowScale())
    around = grabbed(picture)[top - 5:top + 5, columns].max(axis=2) < 150
    return around.any(axis=0).mean(), around.sum(axis=0).max()


def test_each_jump_has_its_line_and_its_size(drawn):
    from PyReconstruct.modules.gui.popup.align_panel import Jump
    plain = grabbed(drawn)
    drawn.setJumps([Jump(10, 0.45, True, False), Jump(30, 0.38, False, False), Jump(50, 0.21, True, True)])
    solid, dashed, selected = (dark(drawn, n) for n in (10, 30, 50))
    assert solid[0] == 1 and selected[0] == 1 and 0.4 < dashed[0] < 0.9
    assert selected[1] > solid[1] == dashed[1]
    # the label: dark with light words for a jump to remove, light for one that is kept
    # just above the words, and as far in as the label goes with any font
    label = (slice(-6, -4), slice(280, 292))
    shades = []
    for n in (10, 30):
        y = round(drawn.AXIS + drawn.edges[n] * drawn.rowScale())
        shades.append(np.median(grabbed(drawn)[y + label[0].start:y + label[0].stop, label[1]]))
    assert shades[0] < 60 and shades[1] > 200
    drawn.setJumps([])
    assert np.array_equal(grabbed(drawn), plain)


def test_with_many_jumps_only_the_selected_one_goes_across(drawn):
    from PyReconstruct.modules.gui.popup.align_panel import Jump
    drawn.setJumps([Jump(6 * i, 0.3, True, i == 4) for i in range(1, 9)])
    assert dark(drawn, 6)[0] == dark(drawn, 24)[0] == 1
    drawn.setJumps([Jump(6 * i, 0.3, True, i == 4) for i in range(1, 10)])
    assert dark(drawn, 6)[0] == 0 and dark(drawn, 24)[0] == 1
    assert dark(drawn, 6, slice(290, 300))[0] == 1  # a short one at the edge


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("crowded", [False, True])
@pytest.mark.parametrize("wide", [116, 300])
@pytest.mark.parametrize("size, words", [(1000.5, "1000.50"), (1234.56, "1234.56"), (2e60, "2e+60")])
def test_a_large_size_fits_in_its_label(drawn, monkeypatch, size, words, wide, crowded, selected):
    from PySide6.QtGui import QPainter

    from PyReconstruct.modules.gui.popup.align_panel import Jump
    drawn.resize(wide, drawn.height())
    steps = [Jump(20, size, True, selected)]
    if crowded:
        steps = [Jump(19, 0.31, True, False), *steps, Jump(21, size + 1, True, False), Jump(22, 0.34, True, False)]
    labels, draw = [], QPainter.drawText

    def drawing(painter, where, *args):
        if len(args) == 2:
            labels.append((args[-1], where, painter.fontMetrics().horizontalAdvance(args[-1])))
        return draw(painter, where, *args)

    monkeypatch.setattr(QPainter, "drawText", drawing)
    drawn.setJumps(steps)
    grabbed(drawn)
    boxes = [box for _, box, _ in labels]
    assert all(box.width() >= width and drawn.rect().contains(box.toRect()) for _, box, width in labels)
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[:i])
    assert len(labels) > 1 if crowded else len(labels) == 1
    if selected or not crowded:
        assert labels[0][0] == words and boxes[0].right() == wide - 2


@pytest.mark.parametrize("jumps, selected", [
    (count, i) for count in (7, 8) for i in (None, 0, count // 2, count - 1)
])
@pytest.mark.parametrize("wide", [116, 300])
def test_the_sizes_of_jumps_in_a_row_stay_in_the_picture(drawn, monkeypatch, wide, jumps, selected):
    """Sections next to each other, in a panel as narrow as it gets."""
    from PySide6.QtGui import QPainter

    from PyReconstruct.modules.gui.popup.align_panel import Jump
    drawn.setCut(sv.Cut("default", (0, 0), sv.ALONG_X, 10.0), list(range(60)), [0.05] * 60)
    drawn.setRoom(240)
    drawn.resize(wide, drawn.height())
    words, draw = {}, QPainter.drawText

    def drawing(painter, where, *args):
        if str(args[-1]).startswith("0.") and len(args) == 2:
            words[args[-1]] = where.toRect()
        return draw(painter, where, *args)

    steps = [Jump(20 + i, 0.31 + i / 100, True, i == selected) for i in range(jumps)]
    monkeypatch.setattr(QPainter, "drawText", drawing)
    drawn.setJumps(steps)
    picture = grabbed(drawn)
    assert drawn.width() == wide and words
    boxes = list(words.values())
    assert all(drawn.rect().contains(box) for box in boxes)
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[:i])
    assert len(words) == jumps if wide == 300 else 3 <= len(words) < jumps
    if selected is not None:
        size = f"{steps[selected].size:.2f}"
        # it is the one at the right, and it is seen: without it the picture differs there
        box = words[size]
        assert box.right() > wide - 6
        monkeypatch.setattr(
            QPainter, "drawText", lambda p, where, *args: None if args[-1] == size else draw(p, where, *args),
        )
        changed = (grabbed(drawn) != picture).any(axis=2)
        assert changed[box.top():box.bottom() + 1, box.left():box.right() + 1].sum() > 20
        assert changed.sum() == changed[box.top():box.bottom() + 1, box.left():box.right() + 1].sum()


def test_the_lines_are_on_the_pictures_before_and_follow_the_list(view):
    def lines(column):
        return [(j.section, j.removed, j.selected) for j in view.pictures[column, sv.ALONG_Y].jumps]

    assert lines(0) == [(8, True, False), (16, True, False)] and lines(1) == []
    check(view.align, 0, False)
    select(view, 1)
    assert lines(0) == [(8, False, False), (16, True, True)]
    view.align.cancel_button.click()
    assert lines(0) == []


def test_a_bar_is_beside_the_sections_that_stay(drawn):
    plain = grabbed(drawn.gutter)
    drawn.gutter.setKept((20, 29))
    lit = (grabbed(drawn.gutter) != plain).any(axis=(1, 2))
    top, bottom = (drawn.AXIS + drawn.edges[i] * drawn.rowScale() for i in (20, 30))
    at = np.flatnonzero(lit)
    assert (at[0], at[-1]) == pytest.approx((top, bottom), abs=3) and lit[at[0]:at[-1] + 1].all()


def test_a_click_on_the_numbers_keeps_their_sections_in_place(view, window):
    gutter = view.gutters[sv.ALONG_X]
    assert view.align.stay_box.currentText() == "Sections 8 to 15" and gutter.kept == (8, 15)
    at = QPointF(4, gutter.picture.rowMiddles()[20])
    gutter.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, at, at, Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    assert view.status.text() == "Click to keep sections 16 to 23 in place."
    QTest.mouseClick(gutter, Qt.LeftButton, pos=at.toPoint())
    assert view.align.stay_box.currentText() == "Sections 16 to 23"
    assert {g.kept for g in view.gutters.values()} == {(16, 23)}
    assert window.field.section.n == SHOWN  # it did not go there
    assert view.align.shifts()[20] == (0, 0) and view.align.shifts()[10] != (0, 0)
    view.align.cancel_button.click()
    assert gutter.kept is None
    QTest.qWait(20)  # the pictures are higher now
    QTest.mouseClick(gutter, Qt.LeftButton, pos=QPointF(4, gutter.picture.rowMiddles()[20]).toPoint())
    assert window.field.section.n == 20


## ----------------------------------------------------------------- the list

def test_a_jump_that_is_selected_shows_in_the_field(view, window):
    window.resize(1100, 600)
    window.activateWindow()
    view.stretch.setCurrentIndex(view.stretch.count() - 1)  # high rows, so that it has to scroll
    settle(view)
    view.scroll.verticalScrollBar().setValue(0)
    view.align.jump_list.setFocus()
    select(view, 1)
    assert window.field.section.n == 16
    assert window.focusWidget() is view.align.jump_list
    # it goes up and down, so it is the lower cut that shows it
    picture = view.pictures[0, sv.ALONG_Y]
    y = picture.mapTo(view.scroll.viewport(), QPointF(0, picture.rowMiddles()[16]).toPoint()).y()
    assert 0 <= y <= view.scroll.viewport().height()


def test_a_jump_outside_the_pictures_says_so(view, window):
    assert not any("not in the picture" in words for _, _, words, _ in jumps(view.align))
    view.first.setValue(10)
    settle(view)
    assert [words for _, _, words, _ in jumps(view.align)] == ["left–right, not in the picture", "up–down"]
    assert len(view.align.shifts()) == SECTIONS  # they move all the same


def test_the_keys_of_the_list_stay_in_the_list(view, window, qapp):
    """The arrow keys and the space are shortcuts of the window as well."""
    window.activateWindow()
    qapp.processEvents()
    window.field.unlockSection()
    settle(view)
    items = view.align.jump_list
    items.setFocus()
    select(view, 0)
    window.field.unlockSection()
    before, blend = tforms(window.series), window.field.blend_sections
    QTest.keyClick(items, Qt.Key_Down)
    assert view.align.selected() == 16 and window.field.section.n == 16
    QTest.keyClick(items, Qt.Key_Space)
    assert [on for *_, on in jumps(view.align)] == [True, False]
    view.align.name_box.setFocus()
    QTest.keyClick(view.align.name_box, Qt.Key_Left)
    view.align.even_box.setFocus()
    view.align.more_button.setChecked(True)
    QTest.keyClick(view.align.even_box, Qt.Key_Space)
    assert view.align.even_box.isChecked()
    window.saveAllData()
    assert tforms(window.series) == before and window.field.blend_sections == blend
    # a row of the pictures gives the keys back to the field
    view.goToSection(5)
    window.field.unlockSection()
    QTest.keyClick(window.field, Qt.Key_Right)
    assert window.field.section.tform.getList()[2] > before[5]["default"][2]


def straighten(window):
    """Take the first jump out."""
    for n in range(8, SECTIONS):
        section = window.series.loadSection(n)
        x = section.tforms["default"].getList()
        section.tforms["default"] = Transform([1, 0, x[2] - 0.5, 0, 1, x[5]])
        section.save()
    window.field.reload()


def test_more_options_are_closed_until_they_are_needed(window):
    straighten(window)  # one jump is left
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    assert view.align.least_box.value() == 0.2 and view.align.more.isHidden()
    view.align.cancel_button.click()
    # single sections off by enough to pass for jumps
    rng = np.random.default_rng(2)
    for n in ON:
        section = window.series.loadSection(n)
        dx, dy = rng.normal(0, 0.08, 2)
        a = section.tforms["default"].getList()
        section.tforms["default"] = Transform([1, 0, a[2] + dx, 0, 1, a[5] + dy])
        section.save()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    plan = view.align
    assert plan.least_box.value() > 0.2 and plan.more.isVisible()
    assert 50 < off(plan) < 200 and plan.even_note.isVisible()


def place(window, places):
    """Give each section its place in "default"."""
    for n in range(SECTIONS):
        section = window.series.loadSection(n)
        x, y = places(n)
        section.tforms["default"] = Transform([1, 0, x, 0, 1, y])
        section.save()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    return window.side_view.align


def off(plan):
    return int(plan.off_label.text().split("about ")[1].split()[0])


def test_more_options_stay_closed_when_nothing_is_wrong(window):
    """They would say that single sections are off by about 0 nm."""
    plan = place(window, lambda n: (0, 0))
    assert jumps(plan) == [] and off(plan) == 0
    assert plan.more.isHidden() and plan.jump_list.isHidden()
    assert plan.what.text() == (
        'No jumps of 0.20 µm or more in "default". '
        "Under More options, try a smaller jump, or move single sections."
    )
    assert not plan.make_button.isEnabled()


def test_more_options_stay_closed_when_only_the_jump_is_large(window):
    """It makes the smallest jump larger, but single sections are hardly off."""
    moves = np.random.default_rng(2).normal(0, 0.04, (SECTIONS, 2))
    plan = place(window, lambda n: moves[n] + (0.5 * (n > 11), 0))
    assert len(jumps(plan)) == 1 and plan.least_box.value() > 0.2
    assert off(plan) < 50 and plan.more.isHidden()


def test_more_options_open_for_single_sections_without_a_jump(window):
    rng = np.random.default_rng(4)
    moves = rng.normal(0, 0.06, (SECTIONS, 2))
    plan = place(window, lambda n: moves[n])
    assert jumps(plan) == [] and off(plan) > 50 and plan.more.isVisible()
    # and once closed they stay closed
    plan.more_button.click()
    window.field.unlockSection()
    window.field.translate(0.01, 0)
    settle(window.side_view)
    assert plan.more.isHidden()


def test_an_object_on_few_sections_has_no_jumps_to_find(window):
    for n in ON:
        if n > 3:
            section = window.series.loadSection(n)
            section.removeTrace(section.contours["d1"][0], log_event=False)
            section.save()
    window.field.reload()
    window.changeSection(2)
    pick(window)
    window.alignobject_act.trigger()
    plan = window.side_view.align
    assert plan.what.text() == "d1 is traced on 3 sections. PyReconstruct needs 4 or more to find jumps."
    plan.even_box.setChecked(True)
    assert plan.moving() == 0 and not plan.make_button.isEnabled()


## ------------------------------------------------------- the series meanwhile

def test_it_asks_to_save_first_only_while_something_is_unsaved(view, window):
    window.seriesModified(False)
    assert view.align.save_note.isHidden()
    window.seriesModified(True)
    assert view.align.save_note.isVisible()
    assert view.align.save_note.text() == "Save the series first to protect unsaved work."
    window.seriesModified(False)
    window.series.modified = True  # as most of the series' own methods do
    window.field.generateView()
    settle(view)
    assert view.align.save_note.isVisible()


def test_an_edit_is_planned_with_and_the_choices_stay(view, window):
    plan = view.align
    check(plan, 0, False)
    plan.name_box.setText("mine")
    window.changeSection(20)
    window.field.unlockSection()
    settle(view)
    window.read.clear()
    window.field.translate(0.15, 0)
    settle(view)
    assert view.align is plan and plan.name() == "mine"
    assert [(sections, on) for sections, _, _, on in jumps(plan)][:2] == [
        ("Sections 7 → 8", False), ("Sections 15 → 16", True),
    ]
    assert {n for n, *_ in window.read} >= {20}
    assert view.pictures[0, sv.ALONG_X].marks[20][0] == pytest.approx(
        view.pictures[0, sv.ALONG_X].marks[19][0] + 0.15
    )
    window.field.undoState()
    settle(view)
    assert [(sections, on) for sections, _, _, on in jumps(plan)] == [
        ("Sections 7 → 8", False), ("Sections 15 → 16", True),
    ]
    # nothing changed in all, so what is planned can be made
    press(plan.make_button)
    assert window.series.alignment == "mine"


def test_traces_deleted_meanwhile_count(view, window):
    for n in (16, 17, 18, 19):
        window.changeSection(n)
        pick(window)
        window.field.deleteTraces()
    settle(view)
    assert jumps(view.align)[1][0] == "Sections 15 → 20"
    assert jumps(view.align)[1][2:] == ("may be a bend: no traces between", False)


def test_sections_renumbered_meanwhile_take_the_choices_along(view, window):
    check(view.align, 0, False)
    keep(view.align, 1)
    insertSection(window, 2)
    settle(view)
    assert [(sections, on) for sections, _, _, on in jumps(view.align)] == [
        ("Sections 8 → 9", False), ("Sections 16 → 17", True),
    ]
    assert view.align.stay_box.currentText() == "Sections 17 to 24"
    assert groups(view.align) == ["Sections 0 to 16", "Sections 17 to 24"]


def test_a_change_the_preview_did_not_show_is_not_written(view, window):
    """Moved and made within a moment: the preview has not caught up."""
    window.field.unlockSection()
    settle(view)
    window.field.translate(0.05, 0)
    assert view.update_timer.isActive()
    press(view.align.make_button)
    assert window.series.alignment == "default" and "d1" not in window.series.alignmentNames()
    settle(view)
    assert view.message == "The series changed. Check the preview, then click Make alignment again."
    press(view.align.make_button)
    assert window.series.alignment == "d1"


def test_another_click_while_it_is_made_does_nothing(view, window, monkeypatch):
    from PyReconstruct.modules.datatypes import moved_alignment
    add, made = moved_alignment.addMovedAlignment, []

    def adding(*args):
        made.append(view.align.make_button.isEnabled())
        if len(made) == 1:
            window.makeAlignment()
        return add(*args)

    monkeypatch.setattr(moved_alignment, "addMovedAlignment", adding)
    press(view.align.make_button)
    assert made == [False] and window.series.alignment == "d1"


def test_what_was_made_is_said_until_something_else_is_done(view, window):
    press(view.align.make_button)
    settle(view)
    said = 'Made alignment "d1". The field shows it now. To go back, choose Edit ▸ Undo.'
    assert view.message == said and view.warning.isHidden() and view.message_label.isVisible()
    assert view.keys_row.isVisible()  # how to move one section
    window.field.generateView()
    settle(view)
    assert view.message == said
    view.goToSection(4)
    assert view.message == ""


@pytest.mark.parametrize("change", ["a page", "a section", "a held key", "a trace", "another alignment", "no change"])
def test_it_says_that_undo_takes_it_back_only_while_it_does(view, window, change):
    press(view.align.make_button)
    settle(view)
    field, said = window.field, view.message
    assert said.startswith("Made alignment")
    if change == "a page":
        window.changeSection(3)
    elif change in ("a section", "a held key"):
        field.unlockSection()
        assert view.message == said
        field.translate(0.1, 0)
        if change == "a held key":
            field.translate(0.1, 0)
            assert view.message == ""  # before it is let go
    elif change == "a trace":
        pick(window)
        field.translate(0.1, 0)
    elif change == "another alignment":
        window.changeAlignment("default")
    kept = change in ("a page", "no change")
    settle(view)
    assert view.message == (said if kept else "")
    if kept:
        window.undo()
        settle(view)
        assert "d1" not in window.series.alignmentNames() and view.message == ""


@pytest.mark.parametrize("pause", [0, 400])
@pytest.mark.parametrize("n", [7, SHOWN])
def test_a_trace_put_back_by_a_cut_is_planned_with_again(view, window, n, pause):
    """Also when its section leaves the field at once. The first is beside a
    jump, which is another one without it."""
    window.changeSection(n)
    check(view.align, 0, False)
    settle(view)
    before = jumps(view.align), groups(view.align), view.align.what.text(), view.align.shifts()
    pictures = [shown(view, column) for column in (0, 1)]
    pickUp(window)
    settle(view)
    assert n not in view.align.outlines
    putBack(window)
    QTest.qWait(pause)
    for other in (n + 3, n + 4):
        window.changeSection(other)
    settle(view)
    assert n in view.align.outlines
    assert (jumps(view.align), groups(view.align), view.align.what.text(), view.align.shifts()) == before
    assert all(same(shown(view, column), pictures[column]) for column in (0, 1))


def test_after_an_undo_it_does_not_say_it_was_made(view, window):
    press(view.align.make_button)
    settle(view)
    window.undo()
    settle(view)
    assert "Made" not in view.message and "d1" not in window.series.alignmentNames()


@pytest.mark.parametrize("end", ["close the panel", "close the series", "save as"])
def test_the_plan_ends_with_what_it_was_made_for(view, window, end, tmp_path, monkeypatch):
    if end == "close the panel":
        view.close()
        pick(window)
        window.sideview_act.trigger()
        settle(view)
        assert view.right.isVisible() and preview() not in {c.alignment for c in view.cuts.values()}
    elif end == "close the series":
        window.series.modified = False
        window._releaseClosedSeries()
        assert view.isHidden()
    else:
        from PyReconstruct.modules.gui.main.main_window import FileDialog
        monkeypatch.setattr(FileDialog, "get", lambda *a, **k: str(tmp_path / "RENAMED.jser"))
        window.saveAsToJser()
    assert view.align is None and view.align_title.isHidden()
    assert all(picture.jumps == [] for picture in view.pictures.values())


## --------------------------------------- what it is made from is of one moment

def shapes(view, n):
    """The object on a section: what is planned with, and what is drawn."""
    return [[points.tolist() for points, _ in found] for found in (view.align.outlines[n], view.drawn[n].outlines)]


def turned(window, wide, high):
    """Give the object another shape with the same length, area and center."""
    field = window.field
    trace = field.section.contours["d1"][0]
    field.section.removeTrace(trace)
    trace.points = [(4 - wide, 6 - high), (4 + wide, 6 - high), (4 + wide, 6 + high), (4 - wide, 6 + high)]
    field.section.addTrace(trace)
    field.saveState()
    field.generateView()


def test_a_shape_with_the_same_measures_is_planned_with(view, window):
    window.changeSection(6)
    turned(window, 2, 1)
    settle(view)
    wide = shapes(view, 6)
    assert wide[0] == wide[1] and wide[0][0][0] == [2, 5]
    turned(window, 1, 2)
    settle(view)
    high = shapes(view, 6)
    assert high[0] == high[1] and high[0][0][0] == [3, 4]
    window.field.undoState()
    settle(view)
    assert shapes(view, 6) == wide
    # and a file, of a section that is not held
    turned(window, 1, 2)
    window.changeSection(12)
    window.changeSection(13)
    settle(view)
    assert shapes(view, 6) == high
    press(view.align.make_button)
    assert window.series.alignment == "d1"


def test_an_edit_made_during_a_read_is_planned_with(view, window, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        view.redraw_button.click()
        window.changeSection(5)
        turned(window, 2, 1)
    finally:
        gate.set()
    settle(view)
    planned, drawn = shapes(view, 5)
    assert planned == drawn and planned[0][0] == [2, 5]
    press(view.align.make_button)
    assert window.series.alignment == "d1"


def test_no_file_is_read_for_a_plan_that_has_not_changed(view, window, fileReads):  # noqa: F811
    check(view.align, 0, False)
    keep(view.align, 1)
    view.align.even_box.setChecked(True)
    settle(view)
    for n in (4, 5, 20):
        window.changeSection(n)
        settle(view)
    window.series.data.refresh()  # measures every trace again
    view.redraw_button.click()
    settle(view)
    assert fileReads == []


def test_nothing_is_planned_or_made_while_the_series_is_busy(view, window, main_window_dialogs, fileReads):  # noqa: F811
    plan, series = view.align, window.series
    window.changeSection(5)
    turned(window, 2, 1)
    before = tforms(series)
    fileReads.clear()
    said = []

    def let(click):
        """Click at the second section of a pass."""
        said.clear()
        main_window_dialogs.notices.clear()
        for i, _ in enumerate(series.enumerateSections(show_progress=False)):
            if i == 1:
                click()
                said.append(str(main_window_dialogs.notices))
                assert view._busy()
                QTest.qWait(300)
                assert fileReads == []

    let(lambda: press(plan.make_button))
    assert "still busy" in said[0] and tforms(series) == before and view.align is plan
    settle(view)
    # the pictures of the plan go when the series is ready
    view.redraw_button.click()
    fileReads.clear()

    def end():
        plan.cancel_button.click()
        assert view.align is None and view.cancel_button.isHidden()

    let(end)
    settle(view)
    assert preview() not in {cut.alignment for cut in view.cuts.values()}
    fileReads.clear()
    let(lambda: press(view.align_button))
    assert "still busy" in said[0] and view.align is None


def test_behind_another_tab_the_plan_waits(view, window, fileReads):  # noqa: F811
    window.changeSection(20)
    window.field.unlockSection()
    window.field.openList(list_type="object")
    objects = window.field.table_manager.tables["object"][0]
    window.tabifyDockWidget(objects, view)
    view.raise_()
    QTest.qWait(50)
    settle(view)
    fileReads.clear()
    planned = view.align.transforms[20]["default"].getList()
    objects.raise_()
    QTest.qWait(50)
    window.field.translate(0.15, 0)
    QTest.qWait(400)
    assert view.align.transforms[20]["default"].getList() == planned and fileReads == []
    view.raise_()
    settle(view)
    assert view.align.transforms[20]["default"].getList()[2] == pytest.approx(planned[2] + 0.15)


@pytest.mark.parametrize("then", ["make", "keep"])
def test_a_choice_goes_to_its_section_right_after_they_are_renumbered(view, window, then):
    """Before the panel has looked again."""
    plan = view.align
    check(plan, 0, False)
    keep(plan, 1)
    select(view, 1)
    settle(view)
    insertSection(window, 2)
    if then == "make":
        press(plan.make_button)
        assert window.series.alignment == "default"
        stay = "Sections 17 to 24"
    else:
        gutter = view.gutters[sv.ALONG_X]
        assert gutter.describe(15) == "Click to keep sections 0 to 15 in place."
        gutter.clicked.emit(15)  # the row's number until it is drawn again
        stay = "Sections 0 to 16"
    settle(view)
    assert [(sections, on) for sections, _, _, on in jumps(plan)] == [
        ("Sections 8 → 9", False), ("Sections 16 → 17", True),
    ]
    assert plan.stay_box.currentText() == stay and plan.selected() == 17


def test_after_cancel_the_plan_is_of_what_is_drawn(view, window, monkeypatch):
    plan = view.align
    window.series.addAlignment("older", "default")
    settle(view)
    first = plan.least_box.value()
    plan.least_box.setValue(0.45)
    settle(view)
    gate = holdReads(monkeypatch)
    try:
        view.redraw_button.click()
        copyOf(plan, "older")
        assert plan.source() == "older" and plan.least_box.value() == first < 0.45
        view.cancel_button.click()
        assert plan.source() == view.left.currentData() == "default"
        assert plan.least_box.value() == 0.45 and len(jumps(plan)) == 1
        QTest.qWait(400)
        assert view.cuts[0, sv.ALONG_X].alignment == "default"
    finally:
        gate.set()
    copyOf(plan, "older")
    copyOf(plan, "default")
    assert plan.least_box.value() == 0.45


def test_the_row_of_the_selected_jump_stays_in_view(view, window, qapp):
    def seen(n):
        view.scroll.widget().layout().activate()
        QApplication.processEvents()
        picture = view.pictures[0, view.jump_axis]
        row = picture.mapTo(view.scroll.viewport(), QPointF(0, picture.rowMiddles()[picture.numbers.index(n)]))
        return 0 <= row.y() <= view.scroll.viewport().height()

    window.resize(1300, 1000)
    QTest.qWait(50)
    select(view, 1)  # goes up and down most, so the lower picture shows it
    settle(view)
    assert view.jump_axis == sv.ALONG_Y and seen(16)
    for size in ((1300, 640), (1300, 1000), (1000, 600)):
        window.resize(*size)
        QTest.qWait(50)
        assert view.scroll.verticalScrollBar().maximum() > 0 or size[1] == 1000
        assert seen(16), size
    # one that is not selected does not hold the pictures
    view.align.jump_list.setCurrentItem(None)
    view.scroll.verticalScrollBar().setValue(0)
    window.resize(1000, 620)
    QTest.qWait(50)
    assert view.scroll.verticalScrollBar().value() == 0


## ------------------------------------------------- the plan alone decides it

@pytest.mark.parametrize("n", [3, SHOWN, 20])
def test_the_new_alignment_is_cut_where_its_preview_was(view, window, n):
    """Also when the section that the cuts were placed on is moved first."""
    window.changeSection(n)
    window.field.deselectAllTraces()
    window.field.unlockSection()
    was = window.field.section.tform.getList()
    window.field.translate(0.3, 0.2)
    assert window.field.section.tform.getList() != was
    keep(view.align, 0)
    settle(view)
    before, planned = shown(view, 0), shown(view)
    press(view.align.make_button)
    settle(view)
    assert view.cuts[1, sv.ALONG_X].alignment == "d1"
    assert same(shown(view), planned) and same(shown(view, 0), before)
    view.redraw_button.click()
    settle(view)
    assert same(shown(view), planned)
    for redo in (False, True):
        window.field.seriesUndo(redo=redo)
        settle(view)
    assert view.cuts[1, sv.ALONG_X].alignment == "d1" and same(shown(view), planned)


@pytest.mark.parametrize("by", ["mouse", "pointer out and back"])
@pytest.mark.parametrize("change", [
    "nothing", "another", "another and back", "what stays", "a new name", "an edit", "a page",
])
def test_make_does_nothing_if_the_plan_changed_while_it_was_held(view, window, by, change):
    plan, button = view.align, view.align.make_button
    window.field.unlockSection()
    settle(view)
    QTest.mousePress(button, Qt.LeftButton)
    if change.startswith("another"):
        check(plan, 0, False)
        if change == "another and back":
            check(plan, 0, True)
    elif change == "what stays":
        window.read.clear()
        keep(plan, 0)  # the pictures show this plan as well
        assert view.planSeen()[0] and button.isEnabled()
    elif change == "a new name":
        plan.name_box.setText("other")
    elif change == "an edit":
        window.field.translate(0.1, 0)
        settle(view)
    elif change == "a page":
        window.changeSection(3)
        settle(view)
    if by == "pointer out and back":
        QTest.mouseMove(button, button.rect().bottomRight() + QPoint(9, 9))
        QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.LeftButton)
    made = {"d1", "other"} & set(window.series.alignmentNames())
    # a page changes nothing in the plan
    assert made == ({"d1"} if change in ("nothing", "a page") else set())
    if not made:
        settle(view)
        assert change != "what stays" or not window.read
        press(button)
        assert {"d1", "other"} & set(window.series.alignmentNames()) == {plan.name()}


@pytest.mark.parametrize("planning", [True, False])
@pytest.mark.parametrize("to", ["inside", "outside"])
def test_space_is_for_the_field_while_a_button_of_the_plan_is_held(view, window, planning, to):
    if not planning:
        view.align.cancel_button.click()
        settle(view)
    button = view.align.make_button if planning else view.align_button
    window.activateWindow()
    window.field.setFocus()
    QTest.qWait(1)
    blended = []
    window.blend_act.triggered.connect(lambda: blended.append(1))
    outside = QPoint(-30, 5)
    QTest.mousePress(button, Qt.LeftButton)
    QTest.mouseMove(button, outside)
    assert QApplication.focusWidget() is window.field
    QTest.keyClick(window.field, Qt.Key_Space)
    assert blended == [1]
    if to == "inside":
        QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.LeftButton, pos=outside if to == "outside" else QPoint())
    acted = "d1" in window.series.alignmentNames() if planning else view.align is not None
    assert acted == (to == "inside")


@pytest.fixture(params=["Make alignment", "Align around d1…"])
def armed(view, window, request):
    """What the tests of a button's press ask for (test_side_view.armed), of
    the two buttons here."""
    making = request.param == "Make alignment"
    if not making:
        view.align.cancel_button.click()
        settle(view)
    button = view.align.make_button if making else view.align_button
    assert button.text() == request.param
    window.activateWindow()
    window.field.setFocus()
    QTest.qWait(10)
    return view, button, lambda: "d1" in window.series.alignmentNames() if making else view.align is not None


def test_tab_and_space_start_a_button(armed, window):
    panel, button, acted = armed
    panel.options_button.setFocus()
    reached = []
    while QApplication.focusWidget() is not button:
        assert QApplication.focusWidget() not in reached
        reached.append(QApplication.focusWidget())
        QTest.keyClick(reached[-1], Qt.Key_Tab)
    blended = []
    window.blend_act.triggered.connect(lambda: blended.append(1))
    for key in (Qt.Key_Return, Qt.Key_Enter):
        QTest.keyClick(button, key)
    assert not acted()
    QTest.keyClick(button, Qt.Key_Space)
    assert acted() and not blended


@pytest.mark.parametrize("end", ["what it is for changes", "the button is hidden", "the keyboard goes elsewhere"])
def test_a_press_of_space_ends_as_one_of_the_mouse_does(armed, window, end):
    _, button, acted = armed
    button.setFocus()
    QTest.keyPress(button, Qt.Key_Space)
    assert button.isDown()
    if end == "what it is for changes":
        button.drop()
    elif end == "the button is hidden":
        button.hide()
        button.show()
        button.setFocus()
    else:
        window.field.setFocus()
        button.setFocus()
    # the key repeats while it is held
    for event in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.KeyPress):
        QApplication.sendEvent(button, QKeyEvent(event, Qt.Key_Space, Qt.NoModifier, " ", True))
    QTest.keyRelease(button, Qt.Key_Space)
    assert not acted() and not button.isDown()
    QTest.keyClick(button, Qt.Key_Space)
    assert acted()


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_enter_in_the_name_box_makes_nothing(view, window, key):
    window.activateWindow()
    view.align.name_box.setFocus()
    QTest.keyClicks(view.align.name_box, "x")
    QTest.keyClick(view.align.name_box, key)
    assert view.align.name() == "d1x" and view.align.make_button.isEnabled()
    assert window.series.alignmentNames() == view.align.everywhere() - {preview()}


def focused():
    """What has the keyboard, once a window is active again."""
    end = time.monotonic() + 5
    while QApplication.focusWidget() is None:
        assert time.monotonic() < end
        QTest.qWait(5)
    return QApplication.focusWidget()


def test_the_keyboard_stays_in_the_panel(view, window, monkeypatch):
    """A button that is pressed with Space goes away, or is off for a while."""
    window.activateWindow()
    view.align.cancel_button.setFocus()
    assert focused() is view.align.cancel_button
    QTest.keyClick(view.align.cancel_button, Qt.Key_Space)
    assert view.align is None and focused() is view.align_button
    QTest.keyClick(view.align_button, Qt.Key_Space)
    assert focused() is view.align.jump_list
    plan = view.align
    settle(view)
    plan.make_button.setFocus()
    with monkeypatch.context() as patch:
        patch.setattr(view, "planFits", lambda read: False)
        press(plan.make_button)
        window.activateWindow()
        assert view.align is plan and focused() is window.field
        plan.make_button.setFocus()
        QTest.keyClick(plan.make_button, Qt.Key_Space)
    assert view.align is plan and focused() is plan.make_button
    QTest.keyClick(plan.make_button, Qt.Key_Space)
    assert window.series.alignment == "d1" and focused() is window.field


def test_it_plans_around_the_object_the_button_named_when_it_went_down(view, window):
    view.align.cancel_button.click()
    settle(view)
    section = window.field.section
    other = Trace("other", (0, 0, 0))
    other.points, other.closed = [(1, 1), (2, 1), (2, 2)], True
    section.addTrace(other)
    button = view.align_button
    QTest.mousePress(button, Qt.LeftButton)
    section.selected_traces = [other]
    window.sideview_act.trigger()
    assert button.text() == "Align around other…"
    QTest.mouseMove(button, QPoint(-30, 5))
    QTest.mouseMove(button, button.rect().center())
    QTest.mouseRelease(button, Qt.LeftButton)
    assert view.align is None
    press(button)
    assert view.align.obj_name == "other"


def test_a_jump_is_not_checked_if_the_list_changed_while_it_was_held(view):
    """Another jump can be in the row by then."""
    jump_list = view.align.jump_list
    item = jump_list.topLevelItem(0)
    box = jump_list.visualItemRect(item).center()
    box.setX(jump_list.visualItemRect(item).left() + 8)
    QTest.mouseClick(jump_list.viewport(), Qt.LeftButton, pos=box)
    assert [checked for *_, checked in jumps(view.align)] == [False, True]
    QTest.mousePress(jump_list.viewport(), Qt.LeftButton, pos=box)
    view.align.least_box.setValue(0.45)  # one jump is left, in that row
    before = jumps(view.align)
    QTest.mouseRelease(jump_list.viewport(), Qt.LeftButton, pos=box)
    assert jumps(view.align) == before


def test_a_number_keeps_the_sections_it_named_when_it_was_pressed(view):
    gutter = view.gutters[sv.ALONG_X]
    y = {n: y for n, y, _ in gutter.shownNumbers()}[SHOWN]
    at = gutter.rect().topLeft() + QPointF(gutter.width() / 2, y).toPoint()
    assert view.align.stay_box.currentText() == "Sections 8 to 15"
    keep(view.align, 0)
    QTest.mousePress(gutter, Qt.LeftButton, pos=at)
    check(view.align, 1, False)  # now 8 to 23 are one group
    QTest.mouseRelease(gutter, Qt.LeftButton, pos=at)
    assert view.align.stay_box.currentText() == "Sections 0 to 7"
    QTest.mouseClick(gutter, Qt.LeftButton, pos=at)
    assert view.align.stay_box.currentText() == "Sections 8 to 23"


def test_a_canceled_row_stays_out_of_another_plan(view, monkeypatch):
    """A slid row would look as if it had been read."""
    gate = holdReads(monkeypatch)
    try:
        check(view.align, 0, False)
        started(view)
        view.cancel_button.click()
        check(view.align, 0, True)
    finally:
        gate.set()
    settle(view)
    rows = view.pictures[1, sv.ALONG_X].rows
    assert [row is None for row in rows] == [n < 8 for n in range(SECTIONS)]
    assert view.message.startswith("Stopped: 8 of 8 sections")
    view.redraw_button.click()
    settle(view)
    shown(view)
    assert view.message == ""


@pytest.mark.parametrize("seed", range(6))
def test_any_choices_and_edits_leave_what_a_redraw_draws(view, window, seed):
    from random import Random
    draw = Random(seed)
    plan, field = view.align, window.field
    window.series.addAlignment("older", "default")
    field.reload()  # as the command does
    pick(window)

    def chooseJump():
        if plan.steps:
            check(plan, draw.randrange(len(plan.steps)), draw.random() < 0.5)

    def keepGroup():
        keep(plan, draw.randrange(len(plan.groups)))

    def moveSingles():
        plan.even_box.setChecked(not plan.even_box.isChecked())

    def chooseLeast():
        plan.least_box.setValue(draw.choice((0.2, 0.45)))

    def chooseCopied():
        copyOf(plan, view.left.itemData(draw.randrange(view.left.count())))

    def moveSection():
        window.changeSection(draw.choice((3, SHOWN, 20)))
        field.unlockSection()
        field.translate(draw.choice((-0.1, 0.2)), 0)

    def moveTrace():
        if "d1" in field.section.contours:
            pick(window)
            field.translate(draw.choice((-0.1, 0.1)), 0)
            field.deselectAllTraces()

    def cutTrace():
        if field.section.contours.get("d1") and not field.is_scissoring:
            pickUp(window)
            if draw.random() < 0.7:
                settle(view)
            draw.choice((putBack, putBack, cutDone))(window)
            for _ in range(draw.choice((0, 2))):
                window.changeSection(draw.randrange(SECTIONS))

    def undo():
        field.undoState(redo=draw.random() < 0.4)

    def addSection():
        if len(window.series.sections) == SECTIONS:
            insertSection(window, draw.choice((0, 10)))

    steps = [
        chooseJump, chooseJump, keepGroup, moveSingles, chooseLeast, chooseCopied,
        moveSection, moveTrace, cutTrace, cutTrace, undo, undo, addSection,
    ]
    done = []
    for _ in range(2):
        for _ in range(10):
            step = draw.choice(steps)
            step()
            done.append(step.__name__)
            QTest.qWait(draw.choice((0, 0, 1, 20, 300)))
        settle(view)
        left = [shown(view, column) for column in (0, 1)], jumps(plan), groups(plan), plan.what.text(), view.message
        cuts = dict(view.cuts)
        view.redraw_button.click()
        settle(view)
        assert view.cuts == cuts, done
        for column in (0, 1):
            now = shown(view, column)
            assert all(np.array_equal(a, b) for a, b in zip(now[:2], left[0][column])), done
            # a save rounds the points
            assert all(m == pytest.approx(m0, abs=1e-6) for m, m0 in zip(now[2], left[0][column][2], strict=True)), done
        assert (jumps(plan), groups(plan), plan.what.text(), view.message) == left[1:], done


## ------------------------------------------------ files that changed outside

EDITS = {
    "a transform": lambda data: data["tforms"]["default"].__setitem__(2, data["tforms"]["default"][2] + 0.6),
    "a trace": lambda data: data["contours"].update(outside=data["contours"]["d2"]),
}


def changeFile(path, edit):
    """Change a file as another program does, and give what it has then."""
    data = json.loads(Path(path).read_bytes())
    edit(data)
    Path(path).write_text(json.dumps(data))
    return Path(path).read_bytes()


def move(window, by=0.04):
    """Move the section in the field, in memory alone."""
    window.field.deselectAllTraces()
    window.field.unlockSection()
    window.field.translate(by, 0)


@pytest.mark.parametrize("what", EDITS)
@pytest.mark.parametrize("edited, changed", [(13, 13), (12, 12), (13, 12), (12, 13)])
def test_make_does_not_write_over_a_file_changed_outside(view, window, main_window_dialogs, edited, changed, what):
    """With unsaved edits on the current section, 13, or on the one before."""
    series, field = window.series, window.field
    window.changeSection(13)
    if edited == 12:
        window.flickerSections()
    move(window)
    planned = field.section.tform.getList()
    if edited == 12:
        window.flickerSections()
    assert (field.section.n, field.b_section.n) == (13, 12)
    settle(view)
    path = series.presentSection(changed)
    theirs = changeFile(path, EDITS[what])
    press(view.align.make_button)
    assert Path(path).read_bytes() == theirs
    assert "d1" not in series.alignmentNames() and view.align is not None
    held = {section.n: section for section in (field.section, field.b_section)}
    assert held[edited].tform.getList() == planned and series.modified
    assert main_window_dialogs.notices == [warning(series)]
    # a save of the window's edits lets it go on
    window.saveToJser()
    settle(view)
    press(view.align.make_button)
    assert series.alignment == "d1"
    assert series.loadSection(edited).tforms["default"].getList() == planned


@pytest.mark.parametrize("unsaved", [True, False])
def test_make_does_not_write_over_a_series_file_changed_outside(view, window, main_window_dialogs, unsaved):
    if unsaved:
        move(window)
        settle(view)
    path = window.series.filepath
    theirs = changeFile(path, lambda data: data.update(window=[1, 2, 3, 4]))
    press(view.align.make_button)
    assert Path(path).read_bytes() == theirs and "d1" not in window.series.alignmentNames()
    assert main_window_dialogs.notices == [warning(window.series)]


NOT_MADE = "PyReconstruct did not make the alignment."
MADE = 'PyReconstruct made the alignment "d1", but the changed files may not have it.'
INCOMPLETE = 'The new alignment "d1" may be incomplete.'


def warning(series, result=NOT_MADE, error=False) -> str:
    """The one message of a change by another program, or of an error, in full."""
    text = (
        f"An error stopped PyReconstruct. {result} Another program may have changed files of this series.\n\n"
        if error else f"Another program changed files of this series. {result}\n\n"
    ) + (
        "Before you do anything else in PyReconstruct, copy this whole folder to a different place:\n"
        f"{series.getwdir()}\n\n"
        "If you go to a different section, save or close, PyReconstruct can replace or delete files there.\n\n"
        "Your latest edits may not all be in that folder or in this window. Check them."
    )
    copies = list(Path(series.getwdir()).parent.glob(".import-copies-*"))
    if copies:
        folder, = copies
        text = text.replace(NOT_MADE, f"{NOT_MADE} Some section files may still have it.")
        text += f"\n\nPyReconstruct kept copies of some section files in {folder.name}, beside that folder."
    return text


def leaveMark(path):
    """Change a file as another program does."""
    if str(path).endswith(".ser"):
        return changeFile(path, lambda data: data.update(window=[1, 2, 3, 4]))
    return changeFile(path, EDITS["a trace"])


def twoEdited(window):
    """Leave unsaved edits on the section in the field, 13, and the one before,
    and give what Make alignment saves: {name: (path, what holds it)}."""
    window.changeSection(13)
    window.flickerSections()
    move(window)
    window.flickerSections()
    move(window)
    field, series = window.field, window.series
    assert (field.section.n, field.b_section.n) == (13, 12)
    return {
        "13": (series.presentSection(13), field.section), "12": (series.presentSection(12), field.b_section),
        "series": (series.filepath, series),
    }


def beforeReplacing(monkeypatch, path, do):
    """Do something once the next file to go to this path is ready."""
    from PyReconstruct.modules.backend.func import atomic_io
    checked, waits = atomic_io.replace_with_retry, [True]

    def ready(src, dst, *args, **how):
        if waits and dst == path:
            waits.clear()
            do()
        return checked(src, dst, *args, **how)

    monkeypatch.setattr(atomic_io, "replace_with_retry", ready)
    return waits


@pytest.mark.parametrize("changed", ["13", "12", "series"])
@pytest.mark.parametrize("while_saving", ["13", "12", "series"])
def test_a_file_changed_during_the_save_is_not_replaced(
    view, window, main_window_dialogs, monkeypatch, while_saving, changed,
):
    """Each of the files that the save writes, while it writes each of them."""
    files, series = twoEdited(window), window.series
    settle(view)
    planned = {n: files[n][1].tform.getList() for n in ("13", "12")}
    theirs = []
    path = files[changed][0]
    waits = beforeReplacing(monkeypatch, files[while_saving][0], lambda: theirs.append(leaveMark(path)))
    press(view.align.make_button)
    assert not waits and [Path(path).read_bytes()] == theirs
    assert "d1" not in series.alignmentNames() and view.align is not None and series.modified
    assert {n: files[n][1].tform.getList() for n in planned} == planned
    assert main_window_dialogs.notices == [warning(series)]
    assert not any("before_replace" in vars(part) for _, part in files.values())
    window.saveToJser()
    settle(view)
    press(view.align.make_button)
    assert series.alignment == "d1" and len(main_window_dialogs.notices) == 1
    assert {n: series.loadSection(int(n)).tforms["default"].getList() for n in planned} == planned


def test_a_series_file_changed_while_the_sections_are_written_takes_the_alignment_back(
    view, window, main_window_dialogs, monkeypatch,
):
    from PyReconstruct.modules.datatypes.moved_alignment import RealignRollback
    move(window)
    settle(view)
    series, write, theirs = window.series, RealignRollback.write, []
    names = series.alignmentNames()

    def writing(self, section):
        write(self, section)
        if section.n == 5:
            theirs.append(leaveMark(series.filepath))

    monkeypatch.setattr(RealignRollback, "write", writing)
    press(view.align.make_button)
    assert [Path(series.filepath).read_bytes()] == theirs
    assert series.alignmentNames() == names and series.alignment == "default"
    assert all("d1" not in section["tforms"] for section in stored(series).values())
    assert main_window_dialogs.notices == [warning(series)]
    monkeypatch.setattr(RealignRollback, "write", write)
    window.saveToJser()
    settle(view)
    press(view.align.make_button)
    assert series.alignment == "d1"


@pytest.mark.parametrize("changed", ["section", "series"])
def test_the_last_save_of_a_new_alignment_replaces_no_changed_file(
    view, window, main_window_dialogs, monkeypatch, changed,
):
    """The field shows the alignment by then, so it stays."""
    move(window)
    settle(view)
    series, save, theirs = window.series, window.saveAllData, []
    path = series.presentSection(SHOWN) if changed == "section" else series.filepath

    def saving():
        if series.alignment == "d1" and not theirs:
            theirs.append(leaveMark(path))
        save()

    monkeypatch.setattr(window, "saveAllData", saving)
    press(view.align.make_button)
    assert [Path(path).read_bytes()] == theirs and series.alignment == "d1" and series.modified
    assert main_window_dialogs.notices == [warning(series, MADE)]


@pytest.mark.parametrize("then", ["save", "close"])
@pytest.mark.parametrize("changed", [
    ["12"], ["13", "12"], ["series"], ["series", "13", "12"],
], ids=" ".join)
@pytest.mark.parametrize("unsaved", [True, False])
def test_who_copies_the_folder_loses_no_change(
    view, window, main_window_dialogs, monkeypatch, tmp_path, unsaved, changed, then,
):
    series = window.series
    if unsaved:
        files = twoEdited(window)
    else:
        window.changeSection(13)
        files = {
            **{n: (series.presentSection(int(n)), None) for n in ("13", "12")}, "series": (series.filepath, series),
        }
    settle(view)
    planned = window.field.section.tform.getList()
    theirs = {os.path.basename(files[name][0]): leaveMark(files[name][0]) for name in changed}
    press(view.align.make_button)
    if not unsaved and "series" not in changed:
        # nothing here to keep, so what the files have is taken
        assert series.alignment == "d1" and not main_window_dialogs.notices
        assert all("outside" in series.loadSection(int(n)).contours for n in changed)
        return
    assert main_window_dialogs.notices == [warning(series)]
    folder = series.getwdir()
    assert {name: Path(folder, name).read_bytes() for name in theirs} == theirs
    if then == "save":
        window.saveToJser()
        assert not any(Path(folder, name).read_bytes() == data for name, data in theirs.items())
        settle(view)
        press(view.align.make_button)
        assert series.alignment == "d1" and len(main_window_dialogs.notices) == 1
        assert series.loadSection(13).tforms["default"].getList() == planned
    else:
        from PyReconstruct.modules.gui.main import main_window as module
        monkeypatch.setattr(module, "saveNotify", lambda: "no")
        jser = Path(series.jser_fp).read_bytes()
        window.saveToJser(notify=True, close=True)
        assert not os.path.exists(folder) and Path(series.jser_fp).read_bytes() == jser


def corner(section, name="d2"):
    return section.contours[name][0].points[0][0]


def moveOther(window):
    """Move a trace of "d2", which the plan does not use, in memory alone."""
    pick(window, "d2")
    window.field.translate(0.2, 0)
    window.field.deselectAllTraces()


def stopOnce(monkeypatch, window, after, do):
    """Do something once, after the alignment is written to this section."""
    from PyReconstruct.modules.datatypes.moved_alignment import RealignRollback
    write, waits = RealignRollback.write, [True]

    def writing(self, section):
        write(self, section)
        if waits and section.n == after:
            waits.clear()
            do()

    monkeypatch.setattr(RealignRollback, "write", writing)
    return waits


# the sections that another program changes, and after which one is written
WHERE = {
    "not open": ([21], 17),
    "open": ([SHOWN], 5),
    "open and already written": ([SHOWN], 17),
    "already written": ([8], 17),
    "more than five": ([3, 4, 5, 6, 7, 8, 9, 21], 17),
    "no section": ([], 17),
}


@pytest.mark.parametrize("then", ["save", "close"])
@pytest.mark.parametrize("where, with_series", [
    (where, with_series) for where in WHERE for with_series in (False, True) if WHERE[where][0] or with_series
])
def test_the_copy_that_the_message_asks_for_has_every_change(
    view, window, main_window_dialogs, monkeypatch, tmp_path, where, with_series, then,
):
    """Whatever stopped the command. Sections 8 and 12 have edits, which the
    version of the other program has not."""
    from PyReconstruct.modules.gui.main import main_window as module
    series, (sections, after) = window.series, WHERE[where]
    paths = {n: Path(series.presentSection(n)) for n in sections}
    before = {n: path.read_bytes() for n, path in paths.items()}
    for n in (8, SHOWN):
        window.changeSection(n)
        moveOther(window)
    settle(view)
    theirs = {}

    def change():
        for n, path in paths.items():
            path.write_bytes(before[n])
            theirs[path.name] = leaveMark(path)
        if with_series:
            theirs["PLAN.ser"] = leaveMark(series.filepath)

    waits = stopOnce(monkeypatch, window, after, change)
    press(view.align.make_button)
    settle(view)
    assert not waits and "d1" not in series.alignmentNames()
    assert main_window_dialogs.notices == [warning(series)]
    copy = shutil.copytree(series.getwdir(), tmp_path / "copy")
    assert {name: (copy / name).read_bytes() for name in theirs} == theirs
    # what a save replaces, and the edits that the window has no more
    lost = {name for name in theirs if name == "PLAN.ser" or (where, name) == ("open", f"PLAN.{SHOWN}")}
    mine = {n: data for kept in keptCopies(series).values() for n, data in kept.items()}
    assert set(mine) == {n for n in sections if n <= after and where != "open"}
    edited = {8, SHOWN} - set(mine)
    jser = series.jser_fp
    if then == "save":
        window.saveToJser()
        settle(view)
        press(view.align.make_button)
        settle(view)
        assert series.alignment == "d1" and len(main_window_dialogs.notices) == 1
        window.saveToJser(close=True)
    else:
        monkeypatch.setattr(module, "saveNotify", main_window_dialogs.saveNotify)
        folder = series.getwdir()
        window.saveToJser(notify=True, close=True)
        assert main_window_dialogs.save_prompts == 1 and not os.path.exists(folder)
        edited = set()
    with Series.openJser(jser) as opened:
        assert (opened.alignment == "d1") == (then == "save")
        for n in {8, SHOWN}:
            assert corner(opened.loadSection(n)) == pytest.approx(6.2 if n in edited else 6)
        for n, path in paths.items():
            kept = then == "save" and path.name not in lost
            assert ("outside" in opened.loadSection(n).contours) == kept
    assert all(json.loads(mine[n])["contours"]["d2"][0][0][0] == pytest.approx(6.2) for n in mine if n in (8, SHOWN))


@pytest.mark.parametrize("then", ["save", "close"])
@pytest.mark.parametrize("late", ["a section", "a section and the series file", "a section, as the switch ends", "an error"])
def test_a_change_during_the_switch_is_in_the_copy_too(
    view, window, main_window_dialogs, monkeypatch, tmp_path, late, then,
):
    """The alignment is made by then. With an error, section 20 is as it was
    before the alignment, which the switch does not find in it."""
    from PyReconstruct.modules.gui.main import main_window as module
    series, save, switch = window.series, window.saveAllData, window.changeAlignment
    path, theirs = Path(series.presentSection(20)), {}
    before = path.read_bytes()

    def change():
        if late == "an error":
            path.write_bytes(before)
        theirs["PLAN.20"] = leaveMark(path)
        if "series" in late:
            theirs["PLAN.ser"] = leaveMark(series.filepath)

    def saving():
        if series.alignment == "d1" and not theirs:
            change()
        save()

    def switching(*args, **how):
        switch(*args, **how)
        if how.get("overwrite"):  # not for the menus, which come first
            change()

    if late.endswith("ends"):
        monkeypatch.setattr(window, "changeAlignment", switching)
    else:
        monkeypatch.setattr(window, "saveAllData", saving)
    if late == "an error":
        with pytest.raises(KeyError):
            window.makeAlignment()
    else:
        window.makeAlignment()
    assert main_window_dialogs.notices == [
        warning(series, INCOMPLETE, error=True) if late == "an error" else warning(series, MADE)
    ]
    assert series.modified
    copy, jser = shutil.copytree(series.getwdir(), tmp_path / "copy"), series.jser_fp
    assert {name: (copy / name).read_bytes() for name in theirs} == theirs
    monkeypatch.setattr(window, "saveAllData", save)
    monkeypatch.setattr(module, "saveNotify", main_window_dialogs.saveNotify)
    main_window_dialogs.save_response = "yes" if then == "save" else "no"
    window.saveToJser(notify=True, close=True)
    assert main_window_dialogs.save_prompts == 1
    # the file itself: with a section that has no "d1", the series does not open
    saved = json.loads(Path(jser).read_bytes())["sections"][20]
    assert ("outside" in saved["contours"]) == (then == "save")
    assert ("d1" in saved["tforms"]) == (then == "save" and late != "an error")


ERRORS = [
    "first check", "save", "reading", "later check", "writing", "putting back", "menus", "switch", "last check",
]


@pytest.mark.parametrize("changed", [None, "the series file", "an open section", "a section not open"])
@pytest.mark.parametrize("where", ERRORS)
def test_each_error_has_the_message(view, window, main_window_dialogs, monkeypatch, tmp_path, where, changed):
    """Also if nothing was changed: what the files hold is not known then. A
    change that comes with the error is in the copy of the folder, whatever
    the program knows of it."""
    from PyReconstruct.modules.datatypes import moved_alignment, trace_import_rollback
    moveOther(window)
    settle(view)
    series, theirs = window.series, []
    path = {
        None: None, "the series file": series.filepath, "an open section": series.presentSection(SHOWN),
        "a section not open": series.presentSection(3),
    }[changed]

    def fails(*args, **how):
        if path is not None and not theirs:
            theirs.append(leaveMark(path))
        raise OSError("No space left on device")

    target, name = {
        "first check": (window, "_refuseOutsideChange"),
        "save": (window, "saveAllData"),
        "reading": (moved_alignment, "ReadSections"),
        "later check": (view, "planFits"),
        "writing": (moved_alignment.RealignRollback, "write"),
        "putting back": (trace_import_rollback, "_atomicCopy"),
        "menus": (window, "createContextMenus"),
        "switch": (window.field, "changeAlignment"),
        "last check": (window, "_changedSinceMade"),
    }[where]
    monkeypatch.setattr(target, name, fails)
    if where == "putting back":
        write = moved_alignment.RealignRollback.write

        def writing(self, section):
            if section.n == 15:
                raise OSError("No space left on device")
            write(self, section)

        monkeypatch.setattr(moved_alignment.RealignRollback, "write", writing)
    with pytest.raises(OSError, match="No space"):
        window.makeAlignment()
    made = where in ("menus", "switch", "last check")
    assert main_window_dialogs.notices == [warning(series, INCOMPLETE if made else NOT_MADE, error=True)]
    assert series.modified  # so that a close asks first
    if path is not None:
        copy = shutil.copytree(series.getwdir(), tmp_path / "copy")
        assert [(copy / Path(path).name).read_bytes()] == theirs


def brokenOnce(monkeypatch, target, name, when=lambda *args: True):
    """Let a step fail the first time that this is so, after it is done, and
    give the error."""
    does, error, left = getattr(target, name), RuntimeError(f"{name} failed"), [True]

    def fails(*args, **how):
        value = does(*args, **how)
        if left and when(*args):
            left.clear()
            raise error
        return value

    monkeypatch.setattr(target, name, fails)
    return error


@pytest.mark.parametrize("second", ["the panel", "the menus", "both"])
def test_a_second_error_hides_neither_the_message_nor_the_first(view, window, main_window_dialogs, monkeypatch, second):
    from PyReconstruct.modules.datatypes import moved_alignment
    moveOther(window)
    settle(view)
    first = OSError("No space left on device")

    def fails(*args):
        if second != "the panel":
            brokenOnce(monkeypatch, window, "seriesModified")
        raise first

    monkeypatch.setattr(moved_alignment.RealignRollback, "write", fails)
    if second != "the menus":
        brokenOnce(monkeypatch, view.align, "setWorking", lambda on: not on)
    with pytest.raises(OSError) as raised:
        window.makeAlignment()
    assert raised.value is first
    assert main_window_dialogs.notices == [warning(window.series, error=True)]
    assert not view.align.working and window.series.modified


@pytest.mark.parametrize("step, result", [
    ("_refuseWhileBusy", NOT_MADE), ("name", NOT_MADE), ("source", NOT_MADE), ("working", NOT_MADE),
    ("idle", INCOMPLETE),
])
def test_an_error_around_the_work_has_the_message_too(view, window, main_window_dialogs, monkeypatch, step, result):
    """And it says what there is of the alignment, and the panel can be used."""
    moveOther(window)
    settle(view)
    plan, series = view.align, window.series
    if step in ("working", "idle"):
        error = brokenOnce(monkeypatch, plan, "setWorking", lambda on: on == (step == "working"))
    else:
        error = brokenOnce(monkeypatch, window if step.startswith("_") else plan, step)
    with pytest.raises(RuntimeError) as raised:
        window.makeAlignment()
    assert raised.value is error and not plan.working
    assert main_window_dialogs.notices == [warning(series, result, error=True)]
    assert all(("d1" in series.loadSection(n).tforms) == (step == "idle") for n in series.sections)


def test_an_error_after_the_message_does_not_show_it_again(view, window, main_window_dialogs, monkeypatch):
    moveOther(window)
    settle(view)
    save = window.saveAllData

    def saving():
        save()
        leaveMark(window.series.filepath)

    monkeypatch.setattr(window, "saveAllData", saving)
    error = brokenOnce(monkeypatch, view.align, "setWorking", lambda on: not on)
    with pytest.raises(RuntimeError) as raised:
        window.makeAlignment()
    assert raised.value is error and not view.align.working
    assert main_window_dialogs.notices == [warning(window.series)]
    # the next click is a new one
    with pytest.raises(OSError):
        monkeypatch.setattr(window, "saveAllData", lambda: (_ for _ in ()).throw(OSError("again")))
        monkeypatch.setattr(window, "_refuseOutsideChange", lambda *args: False)
        window.makeAlignment()
    assert main_window_dialogs.notices[1:] == [warning(window.series, error=True)]


@pytest.mark.parametrize("fails", [
    (), ("the focus",), ("the menus",), ("the menus", "the focus"), ("the box",), ("the menus", "the box"),
])
def test_an_error_near_the_message_shows_it_once_and_hides_no_first_error(view, window, monkeypatch, fails):
    """The real message, when a save found a change. What fails is the window
    before it, the message itself, or the focus after OK."""
    from PyReconstruct.modules.gui.main import main_window as module
    from PyReconstruct.modules.gui.utils import utils
    monkeypatch.setattr(module, "notify", utils.notify)
    moveOther(window)
    settle(view)
    boxes, errors = [], {}
    save = window.saveAllData

    def saving():
        save()
        leaveMark(window.series.filepath)

    def box(parent, title, text, *buttons):
        if "the box" in fails and "the box" not in errors:
            errors["the box"] = RuntimeError("the box")
            raise errors["the box"]
        boxes.append(text)
        if "the focus" in fails:
            errors["the focus"] = brokenOnce(monkeypatch, window, "activateWindow")

    monkeypatch.setattr(window, "saveAllData", saving)
    monkeypatch.setattr(utils, "user_is_present", lambda: True)
    monkeypatch.setattr(utils, "mainwindow", window)
    monkeypatch.setattr(QMessageBox, "information", box)
    if "the menus" in fails:
        errors["the menus"] = brokenOnce(monkeypatch, window, "seriesModified")
    if fails:
        with pytest.raises(RuntimeError) as raised:
            window.makeAlignment()
        assert raised.value is errors[fails[0]]
    else:
        window.makeAlignment()
    # one that did not show comes after all
    assert boxes == [warning(window.series, error="the box" in fails)]
    assert not view.align.working and window.series.modified


@pytest.mark.parametrize("present", [True, False])
def test_a_notice_says_that_it_was_seen_before_the_steps_after_it(monkeypatch, capsys, present):
    from PyReconstruct.modules.gui.utils import utils
    done = []

    def step(name):
        return lambda *args: done.append(name)

    monkeypatch.setattr(utils, "user_is_present", lambda: present)
    monkeypatch.setattr(utils, "is_unattended", lambda: False)
    monkeypatch.setattr(utils, "mainwindow", SimpleNamespace(activateWindow=step("after")))
    monkeypatch.setattr(QMessageBox, "information", step("box"))
    monkeypatch.setattr("builtins.input", step("after"))
    utils.notify("text", shown=step("shown"))
    assert done == (["box"] if present else []) + ["shown", "after"]
    assert capsys.readouterr().out == ("" if present else "text\n")
    if not present:
        utils.notify("text", details="more")
        assert capsys.readouterr().out == "text\nmore\n"


@pytest.mark.parametrize("fails", ["the changed file", "a different file"])
def test_a_change_that_the_save_found_has_the_message_if_a_file_does_not_read_next(
    view, window, main_window_dialogs, monkeypatch, fails,
):
    from PyReconstruct.modules.datatypes import trace_id
    moveOther(window)
    settle(view)
    series, save, theirs = window.series, window.saveAllData, []
    path = series.filepath
    locked = path if fails == "the changed file" else series.presentSection(SHOWN)
    beforeReplacing(monkeypatch, path, lambda: theirs.append(leaveMark(path)))

    def opening(file, *args, **how):
        if str(file) == locked:
            raise PermissionError(13, "Permission denied")
        return open(file, *args, **how)

    def saving(*args, **how):
        save(*args, **how)
        monkeypatch.setattr(trace_id, "open", opening, raising=False)

    monkeypatch.setattr(window, "saveAllData", saving)
    with pytest.raises(PermissionError):
        window.makeAlignment()
    assert [Path(path).read_bytes()] == theirs
    assert main_window_dialogs.notices == [warning(series, error=True)] and series.modified


@pytest.mark.parametrize("stop", [
    "a transform", "an open section", "its file does not read", "it is gone", "it does not read later", "a full disk",
    "it is not taken back",
])
def test_the_message_shows_for_each_stop_by_another_program(view, window, main_window_dialogs, monkeypatch, stop):
    from PyReconstruct.modules.datatypes import trace_import_rollback
    from PyReconstruct.modules.datatypes.moved_alignment import RealignRollback, _Changed
    series, path, error = window.series, Path(window.series.presentSection(3)), None
    if stop == "a transform":
        changeFile(path, EDITS[stop])
    elif stop == "an open section":
        moveOther(window)
        settle(view)
        leaveMark(series.presentSection(SHOWN))
    elif stop == "its file does not read":
        error = ValueError
        path.write_bytes(b"{")
    elif stop == "it is gone":
        error = FileNotFoundError
        path.unlink()
    elif stop == "it does not read later":
        error = ValueError
        monkeypatch.setattr(view, "planFits", lambda read: path.write_bytes(b"{"))
    else:
        full, write = stop == "a full disk", RealignRollback.write
        error = OSError if full else _Changed

        def noSpace(*args, **how):
            raise OSError("No space left on device")

        def writing(self, section):
            if section.n == 15:
                # section 8 is that program's then, or section 20 stops it
                # and the written ones do not go back
                leaveMark(series.presentSection(8 if full else 20))
                if full:
                    noSpace()
                monkeypatch.setattr(trace_import_rollback, "_atomicCopy", noSpace)
            write(self, section)

        monkeypatch.setattr(RealignRollback, "write", writing)
    if error is None:
        window.makeAlignment()
    else:
        with pytest.raises(error):
            window.makeAlignment()
    assert main_window_dialogs.notices == [warning(series, error=error is not None)]
    assert series.modified and series.alignment == "default"
    assert ("kept copies" in warning(series)) == (stop in ("a full disk", "it is not taken back"))


@pytest.mark.parametrize("error", [False, True])
@pytest.mark.parametrize("name, times", [
    ("a folder name of forty characters or so", 24), ("MWM-LONGITUDINAL", 54), ("MWM-LONGITUDINAL", 240),
    # names that take a line each, in a path that is not so long
    ("W" * 15, 27), ("W" * 15, 60), ("W" * 25 + " x", 24), ("W" * 198, 3), ("i" * 40, 48), ("\u6f22" * 12, 60),
])
def test_the_message_fits_on_a_low_screen(window, monkeypatch, error, name, times):
    """800 pixels high, with paths as long as macOS has them, and longer. Show
    Details has the whole path, and fits too."""
    from PyReconstruct.modules.gui.main import main_window as module
    said, folder = [], "/Users/" + "/".join([name] * times)
    monkeypatch.setattr(module, "notify", lambda text, details="", **how: said.extend((text, details)))
    monkeypatch.setattr(window.series, "getwdir", lambda: f"{folder}/.PLAN")
    read = SimpleNamespace(rollback=SimpleNamespace(kept=f"{folder}/.import-copies-abcdefgh"))
    window._tellOfOutside(read, error=error)
    text, details = said
    # both ends of it, to find it
    first, last = text.split("\n\n")[1].split("\n")[1].split("…")
    assert f"{folder}/.PLAN".startswith(first) and f"{folder}/.PLAN".endswith(last)
    assert min(len(first), len(last)) > 60
    assert details == f"{folder}/.PLAN" and "Choose Show Details" in text
    box = QMessageBox(QMessageBox.Information, "PyReconstruct", text, QMessageBox.Ok)
    box.setDetailedText(details)
    box.show()
    button, screen = box.button(QMessageBox.Ok), box.screen().availableGeometry()
    for height in (640, 740):
        assert box.height() <= height
        assert screen.contains(QRect(button.mapToGlobal(QPoint(0, 0)), button.size()))
        press(next(other for other in box.buttons() if other is not button))
    box.close()


def test_two_long_folders_with_the_same_ends_are_told_apart(window, monkeypatch):
    """In the real notice: the same text, and each its own whole path, which
    can be copied from it."""
    from PyReconstruct.modules.gui.main import main_window as module
    from PyReconstruct.modules.gui.utils import utils
    seen, half = [], "A_FOLDER_OF_THE_STUDY/" * 14
    paths = [f"/{half}Animal-{n}/{half}.PLAN" for n in (1, 2)]

    def look():
        box = QApplication.activeModalWidget()
        press(next(button for button in box.buttons() if button is not box.button(QMessageBox.Ok)))
        whole = box.findChild(QTextEdit)
        whole.selectAll()
        whole.copy()
        seen.append((box.text(), QApplication.clipboard().text()))
        press(box.button(QMessageBox.Ok))

    monkeypatch.setattr(module, "notify", utils.notify)
    monkeypatch.setattr(utils, "user_is_present", lambda: True)
    monkeypatch.setattr(utils, "mainwindow", window)
    for path in paths:
        monkeypatch.setattr(window.series, "getwdir", lambda: path)
        window.told_of_outside = False
        QTimer.singleShot(0, look)
        window._tellOfOutside()
        assert window.told_of_outside
    assert seen[0][0] == seen[1][0] and [copied for _, copied in seen] == paths


def test_a_path_that_is_not_long_is_whole(window):
    for path in ("/a", "C:/Users/someone/Documents/series/.PLAN", "/" + "a folder name/" * 18):
        assert window._endsOfPath(path) == path


def test_a_save_a_page_turn_and_a_close_look_at_no_more_files(window, monkeypatch):
    """Two looks for each of the two sections in the field, whatever the
    number of sections in the series."""
    data, looked = type(window.series.data), []
    look = data.fileState
    monkeypatch.setattr(data, "fileState", lambda self, n: looked.append(n) or look(self, n))

    def looks(do):
        looked.clear()
        do()
        return sorted(looked)

    window.changeSection(13)
    move(window)
    assert looks(window.saveToJser) == [12, 12, 13, 13]
    move(window)
    assert looks(lambda: window.changeSection(12)) == [12, 12, 13, 13]
    window.saveToJser()
    assert looks(lambda: window.saveToJser(notify=True, close=True)) == []


@pytest.mark.parametrize("fails", [False, True])
def test_a_guard_in_a_guard_gives_back_the_outer_one(window, fails):
    series = window.series
    theirs = leaveMark(series.filepath)
    with window._keepingOutside() as refused:
        try:
            with window._keepingOutside():
                window._saveFile(series)
                if fails:
                    raise OSError
        except OSError:
            pass
        window._saveFile(series)
        assert Path(series.filepath).read_bytes() == theirs and refused == [series, series]
    assert window.refused is None
    window._saveFile(series)
    assert Path(series.filepath).read_bytes() != theirs


@pytest.mark.parametrize("fails", [False, True])
def test_a_save_in_a_save_gives_back_the_outer_check(window, monkeypatch, fails):
    series, save, calls = window.series, window.series.save, []
    theirs = leaveMark(series.filepath)

    def saving():
        calls.append(series.before_replace)
        if len(calls) == 2:
            if fails:
                raise OSError
            return
        try:
            window._saveFile(series)
        except OSError:
            pass
        calls.append(series.before_replace)
        save()

    monkeypatch.setattr(series, "save", saving)
    with window._keepingOutside() as refused:
        window._saveFile(series)
    assert calls == [series.keepOutside] * 3 and refused == [series]
    assert Path(series.filepath).read_bytes() == theirs and "before_replace" not in vars(series)


@pytest.mark.parametrize("back", [False, True], ids=["it stays changed", "it is put back"])
@pytest.mark.parametrize("changed", ["13", "12", "series"])
@pytest.mark.parametrize("save", ["first", "last"])
def test_a_file_that_a_save_left_out_counts_whatever_it_has_later(
    view, window, main_window_dialogs, monkeypatch, save, changed, back,
):
    """Another program changes a file as the save begins, and can put back
    what was there when it ends."""
    series, field = window.series, window.field
    window.changeSection(13)
    window.flickerSections()
    moveOther(window)
    window.flickerSections()
    moveOther(window)
    settle(view)
    edited = {section.n: corner(section) for section in (field.section, field.b_section)}
    assert edited == pytest.approx({13: 6.2, 12: 6.2})
    path = series.filepath if changed == "series" else series.presentSection(int(changed))
    saving, theirs = window.saveAllData, []

    def meanwhile():
        # the first save of the click, or the last, with the alignment shown
        if theirs or (series.alignment == "d1") != (save == "last"):
            return saving()
        had = Path(path).read_bytes()
        theirs.append(leaveMark(path))
        saving()
        assert [Path(path).read_bytes()] == theirs
        if back:
            theirs[0] = had
            Path(path).write_bytes(had)

    monkeypatch.setattr(window, "saveAllData", meanwhile)
    press(view.align.make_button)
    settle(view)
    assert [Path(path).read_bytes()] == theirs and series.modified
    assert main_window_dialogs.notices == [warning(series, NOT_MADE if save == "first" else MADE)]
    assert {section.n: corner(section) for section in (field.section, field.b_section)} == edited
    if save == "first":
        assert "d1" not in series.alignmentNames()
        window.saveToJser()
        settle(view)
        press(view.align.make_button)
        settle(view)
    assert series.alignment == "d1" and len(main_window_dialogs.notices) == 1
    jser = series.jser_fp
    window.saveToJser(close=True)
    with Series.openJser(jser) as opened:
        assert opened.alignment == "d1" and opened.getAttr("d1", "alignment") == "d1"
        assert {n: corner(opened.loadSection(n)) for n in edited} == edited
        assert all("d1" in opened.loadSection(n).tforms for n in opened.sections)


@pytest.mark.parametrize("n", [12, 13])
def test_a_file_changed_between_the_save_and_the_read_keeps_the_edits(
    view, window, main_window_dialogs, monkeypatch, n,
):
    """What Make alignment reads has the change then, and not the edit."""
    from PyReconstruct.modules.datatypes.moved_alignment import ReadSections
    window.changeSection(13)
    moveOther(window)
    settle(view)
    series, read, path = window.series, ReadSections.__init__, window.series.presentSection(n)
    theirs = []

    def reading(self, *args):
        theirs.append(leaveMark(path))
        read(self, *args)

    monkeypatch.setattr(ReadSections, "__init__", reading)
    press(view.align.make_button)
    assert [Path(path).read_bytes()] == theirs and "d1" not in series.alignmentNames()
    assert corner(window.field.section) == pytest.approx(6.2)
    assert main_window_dialogs.notices == [warning(series)]


@pytest.mark.parametrize("back", [False, True], ids=["it stays changed", "it is put back"])
@pytest.mark.parametrize("stopped_by", ["series", 20])
@pytest.mark.parametrize("n", [8, SHOWN])
def test_the_message_says_where_an_edit_is_that_the_window_dropped(
    view, window, main_window_dialogs, monkeypatch, n, stopped_by, back,
):
    """One file changes while the alignment is written, and that of a section
    with an edit while it is taken back."""
    from PyReconstruct.modules.datatypes.moved_alignment import RealignRollback
    series, field = window.series, window.field
    path = Path(series.presentSection(n))
    before = path.read_bytes()
    window.changeSection(n)
    moveOther(window)
    window.changeSection(SHOWN)
    settle(view)
    stop = Path(series.filepath if stopped_by == "series" else series.presentSection(stopped_by))
    had, write, restore = [], RealignRollback.write, RealignRollback.restore

    def writing(self, section):
        write(self, section)
        if section.n == 15:
            had.append(stop.read_bytes())
            leaveMark(stop)

    def restoring(self, error):
        path.write_bytes(before)
        leaveMark(path)
        restore(self, error)
        if back:
            stop.write_bytes(had[0])

    monkeypatch.setattr(RealignRollback, "write", writing)
    monkeypatch.setattr(RealignRollback, "restore", restoring)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "default" and "d1" not in series.alignmentNames()
    said, = main_window_dialogs.notices
    assert said == warning(series)
    # the window has what that program left
    window.changeSection(n)
    assert "outside" in field.section.contours and corner(field.section) == 6
    # and with the file in the folder that it names, the edit is there again
    folder = Path(series.getwdir()).parent / said.split("section files in ")[1].split(",")[0]
    path.write_bytes((folder / str(n)).read_bytes())
    field.reload()
    assert corner(field.section) == pytest.approx(6.2) and "outside" not in field.section.contours
    monkeypatch.setattr(RealignRollback, "write", write)
    monkeypatch.setattr(RealignRollback, "restore", restore)
    window.saveToJser()
    settle(view)
    press(view.align.make_button)
    assert series.alignment == "d1" and corner(series.loadSection(n)) == pytest.approx(6.2)


@pytest.mark.parametrize("back", [False, True], ids=["it stays changed", "it is put back"])
@pytest.mark.parametrize("n", [12, 13])
def test_a_held_section_changed_before_its_turn_keeps_its_edit(
    view, window, main_window_dialogs, monkeypatch, n, back,
):
    """The edit was saved, and that program replaced the file before the
    alignment came to it. Nobody has a copy then but this window."""
    from PyReconstruct.modules.datatypes.moved_alignment import RealignRollback
    window.changeSection(13)
    if n == 12:
        window.flickerSections()
    moveOther(window)
    if n == 12:
        window.flickerSections()
    settle(view)
    series, field, write, path = window.series, window.field, RealignRollback.write, window.series.presentSection(n)

    def writing(self, section):
        write(self, section)
        if section.n == 5:
            leaveMark(path)

    monkeypatch.setattr(RealignRollback, "write", writing)
    press(view.align.make_button)
    settle(view)
    held = {section.n: section for section in (field.section, field.b_section)}
    assert main_window_dialogs.notices == [warning(series)]
    assert corner(held[n]) == pytest.approx(6.2) and "d1" not in series.alignmentNames()
    monkeypatch.setattr(RealignRollback, "write", write)
    if back:
        changeFile(path, lambda data: data["contours"].pop("outside"))
    window.saveToJser()
    settle(view)
    press(view.align.make_button)
    assert series.alignment == "d1" and corner(series.loadSection(n)) == pytest.approx(6.2)


@pytest.mark.parametrize("n", [12, 13])
def test_a_held_section_with_nothing_unsaved_is_read_again(view, window, main_window_dialogs, n):
    window.changeSection(13)
    settle(view)
    assert not window.series.modified
    path = window.series.presentSection(n)
    changeFile(path, EDITS["a trace"])
    press(view.align.make_button)
    settle(view)
    assert window.series.alignment == "d1" and main_window_dialogs.notices == []
    assert "outside" in window.series.loadSection(n).contours


@pytest.mark.parametrize("n", [3, SHOWN])
def test_a_change_put_back_right_after_a_section_was_read_is_not_written(
    view, window, main_window_dialogs, monkeypatch, n,
):
    """The file is as it was when the alignment comes to it. What was read
    from it for the new one is not."""
    from PyReconstruct.modules.datatypes.moved_alignment import ReadSections, RealignRollback
    series, write, changed = window.series, RealignRollback.write, ReadSections.changed
    moveOther(window)
    settle(view)
    path, had = Path(series.presentSection(n)), []

    def writing(self, section):
        write(self, section)
        if section.n == n - 1 and not had:
            had.append(path.read_bytes())
            leaveMark(path)

    def putBack(self, m):
        if m == n and len(had) == 1:
            path.write_bytes(had[0])
            had.append(None)
        return changed(self, m)

    if n == 3:
        series.data.read_from[n] = None  # as when its row may lack an object
    monkeypatch.setattr(RealignRollback, "write", writing)
    monkeypatch.setattr(ReadSections, "changed", putBack)
    press(view.align.make_button)
    settle(view)
    assert len(had) == 2 and path.read_bytes() == had[0] and "d1" not in series.alignmentNames()
    assert main_window_dialogs.notices == [warning(series)]
    assert corner(window.field.section) == pytest.approx(6.2)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1" and "outside" not in series.loadSection(n).contours
    assert corner(series.loadSection(SHOWN)) == pytest.approx(6.2)


@pytest.mark.parametrize("n", [12, 13])
@pytest.mark.parametrize("axis, moves", [(sv.ALONG_X, [0.1, 0.1]), (sv.ALONG_Y, [0.1] * 7)])
def test_an_edge_that_a_save_puts_on_the_cut_has_the_marks_that_it_gets(view, window, axis, moves, n):
    """An edge at 5.8 that is moved by 0.1 twice is a little less than 6, where
    the cut goes, until the save."""
    window.changeSection(13)
    if n == 12:
        window.flickerSections()
    field, across, end = window.field, 1 - axis, (4.5, 6)[1 - axis]
    assert field.section.n == n
    # a little wide of the middle of the object, with its edge before the cut
    edge = end - sum(moves)
    trace = [(-0.6, edge - 0.4), (0.2, edge - 0.4), (0, edge), (-0.4, edge)]
    middle = (4.5, 6)[axis]
    points = [(middle + a, b) if axis == sv.ALONG_X else (b, middle + a) for a, b in trace]
    field.deselectAllTraces()
    field.newTrace(points, field.section.contours["d1"][0], points_as_pix=False, reduce_points=False)
    field.saveState()
    for by in moves:
        field.translate(*((0, by) if axis == sv.ALONG_X else (by, 0)))
    if n == 12:
        window.flickerSections()
    settle(view)
    view.redraw_button.click()
    settle(view)
    held = {section.n: section for section in (field.section, field.b_section)}[n]
    edge = held.contours["d1"][-1].points[2][across]
    assert edge < round(edge, 7) == end - (0.5 if axis == sv.ALONG_Y else 0)
    planned = shown(view)
    press(view.align.make_button)
    settle(view)
    assert window.series.alignment == "d1"
    made = shown(view)
    view.redraw_button.click()
    settle(view)
    for now in (made, shown(view)):
        assert all(len(a) == len(b) and a == pytest.approx(b, abs=1e-6) for a, b in zip(now[2], planned[2], strict=True))
        assert same(now, planned)


IMAGE_EDITS = {
    "pixel size": lambda data: data.update(mag=data["mag"] * 1.25),
    "image": lambda data: data.update(src="s22.png"),
    "thickness": lambda data: data.update(thickness=data["thickness"] * 2),
    "brightness": lambda data: data.update(brightness_contrast_profiles={"default": [40, 0]}),
}


@pytest.mark.parametrize("n", [3, SHOWN])
@pytest.mark.parametrize("what", [*IMAGE_EDITS, "a transform"])
def test_after_a_change_outside_the_second_click_makes_what_is_shown(view, window, n, what):
    """Of a section in the field, or of one that is not."""
    before, high = shown(view, 0), view.pictures[1, 0].edges.copy()
    path = window.series.presentSection(n)
    changeFile(path, {**IMAGE_EDITS, **EDITS}[what])
    press(view.align.make_button)
    assert "d1" not in window.series.alignmentNames()
    settle(view)
    assert view.message == "The series changed. Check the preview, then click Make alignment again."
    planned = shown(view)
    assert not same(before, shown(view, 0)) or not np.array_equal(high, view.pictures[1, 0].edges)
    press(view.align.make_button)
    settle(view)
    assert window.series.alignment == "d1" and same(shown(view), planned)


@pytest.mark.parametrize("place, value", [(0, True), (4, True), (1, False), (3, False)])
def test_a_source_that_is_no_transform_by_the_click_is_not_copied(view, window, place, value):
    """Python takes true for 1, and false for 0, which it had."""
    n, plan = 19, view.align
    assert plan.source() == "default"
    changeFile(window.series.presentSection(n), lambda data: data["tforms"]["default"].__setitem__(place, value))
    for _ in range(2):
        press(plan.make_button)
        settle(view)
        assert "default" not in plan.everywhere() and plan.source() == "no-alignment"
        assert all("d1" not in section["tforms"] for section in stored(window.series).values())


def test_a_change_outside_that_the_preview_does_not_show_is_kept(view, window):
    changeFile(window.series.presentSection(3), EDITS["a trace"])
    press(view.align.make_button)
    assert window.series.alignment == "d1" and "outside" in window.series.loadSection(3).contours


## ------------------------------------------------- made only when it was shown

@pytest.mark.parametrize("change", ["a jump", "another alignment", "the width"])
def test_make_waits_for_the_preview_of_the_plan(window, monkeypatch, change):
    window.series.addAlignment("older", "default")
    section = window.series.loadSection(5)
    section.tforms["older"] = Transform([1, 0, 0.1, 0, 1, 0])
    section.save()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    check(view.align, 1, False)
    settle(view)
    button = view.align.make_button
    assert button.isEnabled()
    gate = holdReads(monkeypatch)
    try:
        if change == "a jump":
            check(view.align, 1, True)
        elif change == "another alignment":
            copyOf(view.align, "older")
        else:
            view.width_um.setValue(6)
        for _ in range(2):  # at once, and while the rows are read
            assert not button.isEnabled()
            press(button)
            window.makeAlignment()
            assert "d1" not in window.series.alignmentNames()
            QTest.qWait(400)
        assert view.waiting
    finally:
        gate.set()
    settle(view)
    planned = shown(view)
    assert button.isEnabled()
    press(button)
    settle(view)
    assert window.series.alignment == "d1" and same(shown(view), planned)


def test_make_is_off_after_a_read_that_was_stopped(view, window, monkeypatch):
    gate = holdReads(monkeypatch)
    try:
        view.redraw_button.click()
        assert view.cancel_button.text() == "Stop reading" and view.align.cancel_button.text() == "Cancel"
        press(view.cancel_button)
    finally:
        gate.set()
    settle(view)
    plan = view.align
    assert plan is not None and not plan.make_button.isEnabled()
    assert plan.what.text() == (
        "The preview is not complete. To read the other sections, click Redraw under View options."
    )
    window.makeAlignment()
    assert "d1" not in window.series.alignmentNames()
    view.redraw_button.click()
    settle(view)
    assert plan.what.text().startswith("16 of 24 sections will move") and plan.make_button.isEnabled()
    press(plan.make_button)
    settle(view)
    assert window.series.alignment == "d1" and view.cancel_button.text() == "Cancel"


def test_make_is_off_without_a_cut(view, window):
    for n in (14, 15):
        window.changeSection(n)
    window.saveAllData()
    window.series.deleteSections([SHOWN])
    window.series.data.refresh()
    window.field.reload(clear_states=True)
    settle(view)
    plan = view.align
    assert not view.cuts and not plan.make_button.isEnabled()
    assert plan.what.text() == "There is no preview. Select a trace of d1, then choose Side view again."
    window.makeAlignment()
    assert "d1" not in window.series.alignmentNames()
    pick(window)
    window.sideview_act.trigger()
    settle(view)
    assert view.align is plan and plan.make_button.isEnabled()


def test_the_keyboard_waits_for_the_preview_with_the_button(view, window):
    window.activateWindow()
    button = view.align.make_button
    button.setFocus()
    assert focused() is button
    view.redraw()
    assert not button.isEnabled() and focused() is view.align  # and not the next button
    settle(view)
    assert focused() is button
    changeFile(window.series.presentSection(3), EDITS["a transform"])
    QTest.keyClick(button, Qt.Key_Space)
    # at once: the preview can be there before a window is active again
    assert not button.isEnabled() and window.focusWidget() is view.align
    settle(view)
    assert focused() is button
    QTest.keyClick(button, Qt.Key_Space)
    assert window.series.alignment == "d1"


def test_the_button_gets_the_keyboard_if_the_preview_is_read_behind_another_window(view, window, monkeypatch):
    """A notice, or the window of another program."""
    window.activateWindow()
    button, other = view.align.make_button, QWidget()
    button.setFocus()
    assert focused() is button
    changeFile(window.series.presentSection(3), EDITS["a transform"])
    gate = holdReads(monkeypatch)
    try:
        QTest.keyClick(button, Qt.Key_Space)
        other.show()
        other.activateWindow()
        while QApplication.activeWindow() is not other:
            QTest.qWait(5)
    finally:
        gate.set()
    settle(view)
    assert button.isEnabled()
    other.close()
    window.activateWindow()
    assert focused() is button


def test_a_choice_is_of_both_sections_of_its_jump(view, window):
    plan = view.align
    check(plan, 1, False)
    check(plan, 1, True)
    window.changeSection(16)
    pick(window)
    window.field.deleteTraces()
    settle(view)
    assert jumps(plan)[1][::2] == ("Sections 15 → 17", "may be a bend: no traces between")
    assert not jumps(plan)[1][3] and plan.shifts()[17] == (0, 0)
    check(plan, 1, True)
    window.field.undoState()
    settle(view)
    check(plan, 1, False)
    window.field.undoState(redo=True)
    settle(view)
    assert jumps(plan)[1][0] == "Sections 15 → 17" and jumps(plan)[1][3]
    window.field.undoState()
    settle(view)
    assert jumps(plan)[1][0] == "Sections 15 → 16" and not jumps(plan)[1][3]


def reshape(window, n):
    """Make the object much smaller on a section."""
    window.changeSection(n)
    section = window.field.section
    trace = section.contours["d1"][0]
    section.removeTrace(trace)
    x, y = np.mean(np.array(list(trace.points), float), axis=0)
    trace.points = [(x - 0.1, y - 0.1), (x + 0.1, y - 0.1), (x + 0.1, y + 0.1), (x - 0.1, y + 0.1)]
    section.addTrace(trace)
    window.field.saveState()


def deleteTrace(window, n):
    window.changeSection(n)
    pick(window)
    window.field.deleteTraces()


DOUBTS = {
    "a section in the gap": lambda window: insertSection(window, 16),
    "the outline before": lambda window: reshape(window, 15),
    "the outline after": lambda window: reshape(window, 16),
    "no trace before": lambda window: deleteTrace(window, 15),
    "no trace after": lambda window: deleteTrace(window, 16),
}


def planAgain(view):
    """What a plan that starts now has."""
    view.align.cancel_button.click()
    view.align_button.click()
    settle(view)
    return jumps(view.align), view.align.shifts()


@pytest.mark.parametrize("edit", DOUBTS)
def test_a_jump_that_was_checked_is_clear_once_it_may_be_a_bend(view, window, edit):
    """It was checked while nothing said so."""
    plan = view.align
    keep(plan, 0)
    check(plan, 1, False)
    check(plan, 1, True)
    was = jumps(plan)[1]
    DOUBTS[edit](window)
    settle(view)
    assert jumps(plan)[1][2].startswith("may be a bend") and not jumps(plan)[1][3]
    now = jumps(plan), plan.shifts()
    if edit != "a section in the gap":  # which Undo leaves in
        window.field.undoState()
        settle(view)
        assert jumps(plan)[1] == was and was[3]
        window.field.undoState(redo=True)
        settle(view)
        assert (jumps(plan), plan.shifts()) == now
    # checked with the doubt in sight, it stays checked
    check(plan, 1, True)
    window.changeSection(3)
    window.field.unlockSection()
    window.field.translate(0.01, 0)
    settle(view)
    assert jumps(plan)[1][3]
    check(plan, 1, False)
    settle(view)
    window.changeSection(5)  # where the new plan starts as this one did
    keep(plan, 0)
    now = jumps(plan), plan.shifts()
    assert planAgain(view) == now


def test_a_jump_that_was_checked_for_one_doubt_is_clear_for_another(view, window):
    plan = view.align
    reshape(window, 16)
    settle(view)
    check(plan, 1, True)
    assert jumps(plan)[1][2] == "may be a bend: the outline changes"
    insertSection(window, 16)
    settle(view)
    assert jumps(plan)[1][::3] == ("Sections 15 → 17", False)
    assert jumps(plan)[1][2] == "may be a bend: no traces between"


def test_a_jump_that_was_cleared_stays_clear_without_the_doubt(view, window):
    plan = view.align
    reshape(window, 16)
    settle(view)
    check(plan, 1, True)
    check(plan, 1, False)
    window.field.undoState()
    settle(view)
    assert jumps(plan)[1][2] == "up–down" and not jumps(plan)[1][3]


def test_a_trace_added_in_a_gap_is_planned_as_in_a_new_plan(view, window):
    plan = view.align
    deleteTrace(window, 16)
    settle(view)
    check(plan, 1, True)
    window.field.undoState()
    settle(view)
    window.changeSection(5)
    keep(plan, 0)
    now = jumps(plan), plan.shifts()
    assert now[0][1][0] == "Sections 15 → 16" and now[0][1][3] and planAgain(view) == now


@pytest.mark.parametrize("axis", [0, 1], ids=["x", "y"])
@pytest.mark.parametrize("off", [5e-7, -5e-7])
@pytest.mark.parametrize("which", [range(0, SECTIONS, SECTIONS - 1), range(1, SECTIONS, 2)], ids=["ends", "odd"])
def test_samples_half_a_digit_off_fall_alike_in_preview_and_result(window, axis, off, which):
    """Some sections are off by half of the last digit that counts. Every
    other pixel is black, and each sample can be on the border of two."""
    series = window.series
    for n in series.sections:
        section = series.loadSection(n)
        matrix = section.tforms["default"].getList()
        matrix[2 + 3 * axis] += off * (n in which)
        section.tforms["default"] = Transform(matrix)
        section.mag = 0.04
        section.save()
        savePNG(section.src_fp, (np.indices((SIZE, SIZE))[1 - axis] % 2 * 255).astype(np.uint8))
    series.data.refresh()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    keep(view.align, 0)
    settle(view)
    planned = shown(view)
    press(view.align.make_button)
    settle(view)
    now = shown(view)
    assert series.alignment == "d1" and same(now, planned)
    assert np.array_equal(now[0], planned[0]) and np.array_equal(now[1], planned[1])


def marks(view):
    return [mark for axis in (sv.ALONG_X, sv.ALONG_Y) for mark in view.pictures[1, axis].marks]


@pytest.mark.parametrize("axis", [0, 1], ids=["x", "y"])
@pytest.mark.parametrize("off", [0, 4e-7, -4e-7, 2e-16])
@pytest.mark.parametrize("stays", [0, 1])
def test_an_edge_that_grazes_the_cut_is_marked_alike_in_preview_and_result(window, axis, off, stays):
    """The cuts go through (4.5, 6) in "default", and an edge of "d1" lies
    there on section 11, or next to it by less than the samples can show."""
    series = window.series
    data = json.loads(Path(series.presentSection(11)).read_bytes())
    trace = json.loads(json.dumps(data["contours"]["d1"][0]))
    there = (4.5, 6.0)[1 - axis]
    along, across = [3.1, 3.9, 3.7, 3.3], [there - 0.4, there - 0.4, there, there]
    trace[0], trace[1] = (along, across) if axis == 0 else (across, along)
    data["contours"]["d1"].append(trace)
    x, y = data["tforms"]["default"][2::3]
    trace[axis] = [v - (x, y)[axis] for v in trace[axis]]
    trace[1 - axis] = [v - (x, y)[1 - axis] for v in trace[1 - axis]]
    data["tforms"]["default"][5 - 3 * axis] += off
    Path(series.presentSection(11)).write_text(json.dumps(data))
    series.data.refresh()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    assert view.cuts[0, axis].center == pytest.approx((4.5, 6.0))
    for i in (1 - stays, stays):  # each choice moves all sections, or none of these
        keep(view.align, i)
        at_once = marks(view)
        settle(view)
        assert marks(view) == at_once
    planned, drawn = shown(view), marks(view)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1" and same(shown(view), planned)
    assert marks(view) == drawn
    view.redraw()
    settle(view)
    assert marks(view) == drawn


@pytest.mark.parametrize("value", [True, False])
@pytest.mark.parametrize("place", range(6))
def test_an_alignment_with_true_or_false_for_a_number_cannot_be_copied(window, value, place):
    from PyReconstruct.modules.datatypes.moved_alignment import ReadSections
    series = window.series
    for name in ("other", "valid"):
        series.addAlignment(name, "default")
    changeFile(series.presentSection(19), lambda data: data["tforms"]["other"].__setitem__(place, value))
    changeFile(series.presentSection(19), lambda data: data["tforms"]["valid"].__setitem__(place, int(value)))
    series.data.refresh()
    window.field.reload()
    pick(window)
    assert ReadSections(series, "d1").everywhere() == {"no-alignment", "default", "valid"}
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    assert view.left.findData("other") < 0 and view.left.findData("valid") >= 0
    if place not in (2, 5):  # the others can turn the image to nothing
        return
    copyOf(view.align, "valid")
    settle(view)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1"
    made = json.loads(Path(series.presentSection(19)).read_bytes())["tforms"]["d1"]
    assert not any(isinstance(number, bool) for number in made)


@pytest.mark.parametrize("bad", [[1, 0, 0, 0, 1], [1, 0, 0, 0, 1, 0, 0]], ids=["five numbers", "seven"])
def test_a_bad_transform_of_the_selected_section_stops_no_other_plan(window, bad):
    """Of an alignment that is not in use. The cuts are placed on this section
    in each alignment that it has."""
    series = window.series
    series.addAlignment("other", "default")
    changeFile(series.presentSection(SHOWN), lambda data: data["tforms"].update(other=bad))
    series.data.refresh()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    assert view.align.source() == "default" and view.left.findData("other") < 0 and not view.problems
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1"
    # and to look at, it is named as what it is
    view.right.setCurrentIndex(view.right.findData("other"))
    settle(view)
    assert view.message == f'"other" has no usable transform on section {SHOWN}.'


@pytest.mark.parametrize("n", [0, 16], ids=["not traced there", "traced there"])
def test_an_alignment_with_a_bad_transform_cannot_be_copied(window, n):
    """A section's file can have one of five numbers. The plan goes on from
    another alignment, and every row is read."""
    series = window.series

    def write(bad):
        for m in series.sections:
            with open(series.loadSection(m).filepath, "r+") as f:
                data = json.load(f)
                data["tforms"]["other"] = data["tforms"]["default"][:5 if bad and m == n else 6]
                f.seek(0)
                f.truncate()
                json.dump(data, f)
        series.data.refresh()
        window.field.reload()
        pick(window)

    write(False)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    view.left.setCurrentIndex(view.left.findData("other"))
    settle(view)
    assert view.align.source() == "other"
    write(True)
    view.redraw()
    settle(view)
    assert view.align.source() == "default" and view.left.findData("other") < 0
    assert all(row is not None and not row.problem for picture in view.pictures.values() for row in picture.rows)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1"


@pytest.mark.parametrize("matrix", [(1, 0, 0, 1), (-1, 0, 0, 1), (0, -1, 1, 0)], ids=["plain", "flipped", "turned"])
def test_samples_between_two_pixels_fall_alike_in_preview_and_result(window, matrix):
    """With round numbers, every sample can be on the border of two pixels."""
    a, b, d, e = matrix
    series = window.series
    for n in series.sections:
        section = series.loadSection(n)
        x, y = section.tforms["default"].getList()[2::3]
        section.tforms["default"] = Transform([a, b, x + 8 * (a < 0) + 10 * (b < 0), d, e, y])
        section.mag = 0.04
        section.save()
        savePNG(section.src_fp, (np.indices((SIZE, SIZE)).sum(axis=0) // 2 % 2 * 255).astype(np.uint8))
    series.data.refresh()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view
    settle(view)
    keep(view.align, 0)
    settle(view)
    before, planned = shown(view, 0), shown(view)
    press(view.align.make_button)
    settle(view)
    assert series.alignment == "d1"
    assert same(shown(view), planned) and same(shown(view, 0), before)


## ------------------------------------------------------------- what it says

def test_the_small_window_shows_the_caution_about_bends(view, window):
    plan = view.align
    move(window)
    window.resize(1100, 700)
    view.options_button.click()
    plan.more_button.click()
    settle(view)
    QTest.qWait(50)

    def seen(part):
        return part.visibleRegion().boundingRect().height() == part.height() >= max(
            part.minimumSizeHint().height(), part.heightForWidth(part.width()),
        )

    assert window.height() == 700
    assert all(seen(part) for part in (plan.least_box, plan.even_box, plan.even_note))
    assert all(seen(part) for part in (plan.make_button, plan.cancel_button, plan.what))
    plan.choices.ensureWidgetVisible(plan.jump_list)
    assert plan.jump_list.visibleRegion().boundingRect().height() == plan.jump_list.height()
    window.resize(1100, 1)  # as low as it goes
    QTest.qWait(50)
    assert plan.choices.height() >= plan.more.height()


@pytest.mark.parametrize("first", ["view", "more"])
def test_an_open_group_is_in_view_in_a_small_window(view, window, first):
    """Whichever was opened first."""
    plan, bar = view.align, view.align.choices.verticalScrollBar()
    move(window)
    window.resize(1100, 672)  # and the title bar
    settle(view)
    buttons = [view.options_button, plan.more_button]
    for button in buttons if first == "view" else buttons[::-1]:
        button.click()
        QTest.qWait(50)
        for group in (view.options, plan.more):
            if group.isVisibleTo(view):
                assert group.visibleRegion().boundingRect().height() == group.height()
        # what is not in view can be seen to be there
        assert bar.isVisible() == (plan.choices.height() < plan.choices.widget().height()) == (bar.maximum() > 0)
        assert bar.style() is plan.choices.steady  # only some desktops hide it
        assert not bar.style().styleHint(QStyle.SH_ScrollBar_Transient, None, bar)
    assert bar.isVisible()


def test_the_wheel_over_a_box_scrolls_and_changes_nothing(view):
    plan = view.align
    boxes = plan.stay_box, plan.least_box
    was = plan.stay_box.currentIndex(), plan.least_box.value()
    for box in boxes:
        at = QPointF(box.rect().center())
        event = QWheelEvent(
            at, box.mapToGlobal(at), QPoint(), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
        )
        QApplication.sendEvent(box, event)
    assert (plan.stay_box.currentIndex(), plan.least_box.value()) == was


def test_what_it_says_of_the_group_that_stays(view):
    plan = view.align
    told = plan.stay_label.text, plan.stay_box.toolTip, lambda: view._describeGroup(17)
    assert told[0]() == "Keep in place" and told[1]().startswith("These sections do not move.")
    assert told[2]() == "Click to keep sections 16 to 23 in place."
    plan.even_box.setChecked(True)
    assert told[0]() == "Keep in place on average"
    assert told[1]().startswith("These sections stay in place on average. Each can move a little.")
    assert told[2]() == "Click to keep sections 16 to 23 in place on average."
