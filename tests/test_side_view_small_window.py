"""The side view where there is little room for it: one cut at a time while an
alignment is planned, and what it says of what is hidden or off.

The series is that of tests/test_align_preview.py: "default" jumps left and
right at section 8, and most of all up and down at section 16.
"""

import time

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle
from test_align_object import check, copyOf, jumps
from test_align_preview import (  # noqa: F401
    SECTIONS,
    pick,
    place,
    press,
    same,
    select,
    series_jser,
    shown,
    view,
    window,
)
from test_side_view import holdReads, settle

from PyReconstruct.modules.backend.view import side_view as sv
from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.popup.align_panel import SteadyBar

pytestmark = pytest.mark.gui

CUTS = (sv.ALONG_X, sv.ALONG_Y)
SMALL, LARGE = (1100, 620), (1100, 1000)


def rest(view):  # noqa: F811
    """Wait until the panel keeps its layout: a height follows a width, and a
    bar its height, each a turn of the events later."""
    def layout():
        parts = [view.area, view.scroll.viewport(), *view.pictures.values()]
        return [(part.size(), part.isVisible()) for part in parts] + [view.scroll.verticalScrollBar().maximum()]

    end, last, same_for = time.monotonic() + 10, None, 0
    while same_for < 10:
        assert time.monotonic() < end, "the layout did not come to rest"
        QApplication.processEvents()
        now = layout()
        same_for = same_for + 1 if now == last and not view.jump_timer.isActive() else 0
        last = now


def resize(window, size):  # noqa: F811
    window.resize(*size)
    rest(window.side_view)
    assert (window.width(), window.height()) == size


def cutsShown(view):  # noqa: F811
    """The cuts that are shown, each with both its pictures and its numbers."""
    found = []
    for axis in CUTS:
        parts = [view.pictures[0, axis], view.pictures[1, axis], view.gutters[axis]]
        assert len({part.isVisible() for part in parts}) == 1
        if parts[0].isVisible():
            found.append(axis)
    alone = len(found) == 1
    assert view.chooser.isVisible() == alone
    assert [axis for axis in CUTS if view.choosers[axis].isChecked()] == (found if alone else [])
    assert all(view.titles[axis].isVisible() != alone for axis in CUTS)
    return found


def whole(view, axis):  # noqa: F811
    """True if a cut is in view from end to end, with nothing to scroll."""
    picture, area = view.pictures[0, axis], view.scroll.viewport()
    top = picture.mapTo(area, QPoint(0, 0)).y()
    return top >= 0 and top + picture.height() <= area.height() and view.scroll.verticalScrollBar().maximum() == 0


## ------------------------------------------------------------ one cut at a time

def test_a_small_window_shows_the_whole_cut_of_the_selected_jump(view, window):  # noqa: F811
    resize(window, SMALL)
    assert cutsShown(view) == [sv.ALONG_X]  # also before one is selected
    for i, axis in ((1, sv.ALONG_Y), (0, sv.ALONG_X), (1, sv.ALONG_Y)):
        select(view, i)
        settle(view)
        rest(view)
        assert cutsShown(view) == [axis] and whole(view, axis)
        # as high as there is room for
        picture = view.pictures[0, axis]
        assert 0 <= view.scroll.viewport().height() - picture.height() <= 2
        assert picture.height() > picture.leastHeight()
        assert picture.width() == view.pictures[1, axis].width()


def test_where_both_fit_both_are_shown(view, window):  # noqa: F811
    resize(window, LARGE)
    for i in (0, 1):
        select(view, i)
        settle(view)
        rest(view)
        assert cutsShown(view) == list(CUTS) and all(whole(view, axis) for axis in CUTS)


def test_it_shows_both_again_once_nothing_is_planned(view, window):  # noqa: F811
    resize(window, SMALL)
    select(view, 1)
    assert cutsShown(view) == [sv.ALONG_Y]
    view.align.cancel_button.click()
    settle(view)
    assert view.align is None
    rest(view)
    parts = [*view.titles.values(), *view.gutters.values(), *(view.pictures[0, axis] for axis in CUTS)]
    assert all(part.isVisible() for part in parts) and view.chooser.isHidden()
    # rows too high for the panel change nothing there
    view.stretch.setCurrentIndex(view.stretch.findData(20))
    rest(view)
    assert view.scroll.verticalScrollBar().maximum() > 0 and all(part.isVisible() for part in parts)


def test_a_click_on_a_title_holds_until_another_jump_is_selected(view, window):  # noqa: F811
    resize(window, SMALL)
    window.activateWindow()
    view.align.jump_list.setFocus()
    select(view, 1)
    settle(view)
    window.read.clear()
    press(view.choosers[sv.ALONG_X])
    assert cutsShown(view) == [sv.ALONG_X]
    press(view.choosers[sv.ALONG_X])  # a second click does not take it away
    assert view.focusWidget() is view.align.jump_list  # the keys stay there
    settle(view)
    assert window.read == [] and cutsShown(view) == [sv.ALONG_X]
    # nothing else brings the other one back
    for size in (LARGE, (1000, 600), SMALL):
        resize(window, size)
    check(view.align, 1, False)
    view.redraw_button.click()
    settle(view)
    view.width_um.setValue(8)
    view.cancel()  # before it is redrawn, which puts the controls back
    settle(view)
    assert view.width_um.value() == 10 and cutsShown(view) == [sv.ALONG_X]
    select(view, 0)
    select(view, 1)
    assert cutsShown(view) == [sv.ALONG_Y]


def test_the_other_cut_is_one_key_away(view, window):  # noqa: F811
    resize(window, SMALL)
    window.activateWindow()
    view.left.setFocus(Qt.TabFocusReason)
    for axis in CUTS:
        QTest.keyClick(view.focusWidget(), Qt.Key_Tab)
        assert view.focusWidget() is view.choosers[axis]
    QTest.keyClick(view.choosers[sv.ALONG_Y], Qt.Key_Space)
    assert cutsShown(view) == [sv.ALONG_Y]


def test_the_size_alone_decides_if_one_is_shown(view, window):  # noqa: F811
    """Not what was shown before, so it cannot go back and forth."""
    select(view, 1)
    settle(view)
    window.read.clear()
    heights = list(range(600, 1001, 20))
    found = {}
    for order in (heights, heights[::-1]):
        for high in order:
            resize(window, (1100, high))
            # and it is at rest
            before = cutsShown(view)
            rest(view)
            assert cutsShown(view) == before
            found.setdefault(high, []).append(len(before))
    assert all(a == b for a, b in found.values())
    counts = [found[high][0] for high in heights]
    assert counts == sorted(counts) and set(counts) == {1, 2}  # one change on the way
    assert window.read == []


def test_a_cut_that_is_not_shown_is_read_and_counts(view, window, monkeypatch):  # noqa: F811
    resize(window, LARGE)
    check(view.align, 1, False)
    settle(view)
    large = shown(view, 0), shown(view)
    check(view.align, 1, True)
    settle(view)
    resize(window, SMALL)
    assert cutsShown(view) == [sv.ALONG_X]
    gate = holdReads(monkeypatch)
    try:
        check(view.align, 1, False)
        assert not view.align.make_button.isEnabled()
    finally:
        gate.set()
    settle(view)
    assert all(same(now, then) for now, then in zip((shown(view, 0), shown(view)), large))
    assert view.align.make_button.isEnabled()
    # a row that only the hidden cut lacks holds the button
    view.got[1, sv.ALONG_Y][3] = None
    view._tellSeen()
    assert not view.align.make_button.isEnabled()
    # its jumps are marked as well
    assert view.pictures[0, sv.ALONG_Y].jumps == view.pictures[0, sv.ALONG_X].jumps != []


def test_rows_of_a_set_height_scroll_to_the_jump_in_the_one_cut(view, window):  # noqa: F811
    resize(window, SMALL)
    view.stretch.setCurrentIndex(view.stretch.findData(20))
    select(view, 1)
    settle(view)
    rest(view)

    def seen(axis):
        picture, area = view.pictures[0, axis], view.scroll.viewport()
        y = picture.mapTo(area, QPoint(0, round(picture.rowMiddles()[16]))).y()
        return 0 <= y <= area.height()

    assert cutsShown(view) == [sv.ALONG_Y] and view.scroll.verticalScrollBar().maximum() > 0
    assert seen(sv.ALONG_Y)
    view.scroll.verticalScrollBar().setValue(0)
    press(view.choosers[sv.ALONG_X])
    rest(view)
    assert cutsShown(view) == [sv.ALONG_X] and seen(sv.ALONG_X)
    assert view.chooser.visibleRegion().boundingRect().height() == view.chooser.height()  # it does not scroll


def test_another_alignment_to_copy_can_turn_the_selected_jump(window):  # noqa: F811
    window.series.addAlignment("older", "default")
    for n in range(SECTIONS):
        section = window.series.loadSection(n)
        section.tforms["older"] = Transform([1, 0, 0.5 * (n >= 16), 0, 1, 0])
        section.save()
    window.field.reload()
    pick(window)
    window.alignobject_act.trigger()
    view = window.side_view  # noqa: F811
    resize(window, SMALL)
    select(view, 1)
    settle(view)
    assert cutsShown(view) == [sv.ALONG_Y]
    copyOf(view.align, "older")
    settle(view)
    assert view.align.selected() == 16 and cutsShown(view) == [sv.ALONG_X]


## -------------------------------------------------------- what it says is hidden

def test_it_says_which_jumps_are_not_listed(view):  # noqa: F811
    plan = view.align
    assert plan.more.isHidden() and plan.least_note.isVisible()
    assert plan.least_note.text() == "Jumps under 0.30 µm are not listed."  # what it was raised to
    plan.least_box.setValue(0.2)
    assert plan.least_note.isHidden()
    plan.least_box.setValue(0.45)
    assert len(jumps(plan)) == 1 and plan.more.isHidden()
    assert plan.least_note.isVisible() and plan.least_note.text() == "Jumps under 0.45 µm are not listed."
    plan.least_box.setValue(0.1)
    assert plan.least_note.isHidden()


def test_it_says_so_when_the_jumps_themselves_raise_it(window):  # noqa: F811
    """More options then stays closed, so its box is not in view."""
    moves = np.random.default_rng(2).normal(0, 0.04, (SECTIONS, 2))
    plan = place(window, lambda n: moves[n] + (0.5 * (n > 11), 0))
    least = plan.least_box.value()
    assert least > 0.2 and plan.more.isHidden()
    assert plan.least_note.isVisible() and plan.least_note.text() == f"Jumps under {least:.2f} µm are not listed."


def test_the_button_that_is_off_says_what_turns_it_on(window):  # noqa: F811
    window.field.deselectAllTraces()
    window.sideview_act.trigger()
    view = window.side_view  # noqa: F811
    button = view.align_button
    assert not button.isEnabled()
    assert button.toolTip() == "This side view shows no object. Select a trace, then choose Side view again."
    pick(window)
    assert not button.isEnabled()  # that alone is not enough
    window.sideview_act.trigger()
    assert button.isEnabled() and button.toolTip().startswith("Plan an alignment")
    window.field.deselectAllTraces()
    window.sideview_act.trigger()
    assert not button.isEnabled() and button.toolTip().startswith("This side view shows no object.")


def test_the_bar_of_the_pictures_is_seen_whenever_they_do_not_fit(view, window):  # noqa: F811
    bar = view.scroll.verticalScrollBar()
    resize(window, LARGE)
    wide = view.scroll.viewport().width()

    def drawn():
        """True if the bar differs from what is behind it."""
        picture = view.scroll.grab().toImage()
        ratio = picture.devicePixelRatio()
        x = round((view.scroll.width() - bar.width() / 2) * ratio)
        return len({picture.pixel(x, y) for y in range(picture.height())}) > 1

    assert isinstance(bar.style(), SteadyBar)  # only some desktops hide a bar
    assert not bar.style().styleHint(QStyle.SH_ScrollBar_Transient, None, bar)
    assert bar.maximum() == 0 and not drawn()  # an empty strip
    resize(window, SMALL)
    view.stretch.setCurrentIndex(view.stretch.findData(20))
    rest(view)
    assert bar.maximum() > 0 and bar.isVisible() and drawn()
    assert view.scroll.viewport().width() == wide  # the pictures keep their width
