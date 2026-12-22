"""The Z-trace list goes to a z-trace's first or last point.

A double-click on a row goes to the first point of the z-trace under the
pointer, and Find > Go to first point and Go to last point go to the first or
last point of the selected z-trace. The first point is on the z-trace's lowest
section (the Start column) and the last on its highest (the End column),
whichever way the z-trace was drawn. The field changes section through the
main window, centers the view on the point mapped by that section's transform,
and selects the point where it draws it. In focus mode, which draws no
z-traces, the focused object's traces on that section are selected, on a
section the field kept loaded too, and the next nudge moves them, not the
hidden point or another object. A double-click goes nowhere unless it lands
on a cell. An empty name is a z-trace like any other.

Driven against a real `MainWindow`, `FieldWidget` and `ZtraceTableWidget` over
a writable copy of the fixture series, with real double-clicks on the list.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Trace, Transform, Ztrace
from PyReconstruct.modules.gui.table import ztrace as ztrace_module

pytestmark = pytest.mark.gui

NONIDENTITY = Transform([0.8, -0.3, 4.0, 0.25, 1.1, -2.5])
SQUARE = [(100, 300), (200, 300), (200, 200), (100, 200)]
DRAWN = "ztrace_find_keeps_edits"


def _sections(window):
    """Three sections the window is not on, in order."""
    series = window.series
    others = [n for n in sorted(series.sections) if n != series.current_section]
    return others[1], others[4], others[7]


def _add_ztraces(window):
    """The z-traces the tests go to, by name, on sections a < b < c."""
    a, b, c = _sections(window)
    ztraces = {
        "up": [(10.0, 11.0, a), (12.0, 13.0, b), (14.0, 15.0, c)],
        # drawn from the highest section down
        "down": [(20.0, 21.0, c), (22.0, 23.0, b), (24.0, 25.0, a)],
        # two points on its first section and two on its last
        "multi": [
            (31.0, 32.0, b), (30.0, 30.5, a), (33.0, 34.0, a),
            (35.0, 36.0, c), (37.0, 38.0, c), (39.0, 40.0, b),
        ],
        "single": [(41.0, 42.0, b)],
    }
    for name, points in ztraces.items():
        window.series.ztraces[name] = Ztrace(name, (255, 0, 0), list(points))
    return a, b, c


def _open_list(window):
    window.field.openList("ztrace")
    QApplication.processEvents()
    return window.field.table_manager.tables["ztrace"][-1]


def _row(widget, name):
    for r in range(widget.table.rowCount()):
        if widget.table.item(r, 0).text() == name:
            return r
    raise AssertionError(f"{name} is not listed")


def _bare_double_click(widget, pos):
    """The double-click event alone, then the release that ends it.

    QTest.mouseDClick leaves the button down in QApplication.mouseButtons().
    Left there, it outlives the test: a list floated later in the same worker
    waits for that release before it takes its saved size.
    """
    viewport = widget.table.viewport()
    QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, pos)
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, pos)
    QApplication.processEvents()
    assert QApplication.mouseButtons() == Qt.NoButton


def _double_click_at(widget, pos):
    """A user's double-click: a click, then the second press that Qt reports
    as a double-click. QTest.mouseDClick alone sends no first click, so the
    row under the pointer would not be selected first."""
    QTest.mouseClick(widget.table.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
    _bare_double_click(widget, pos)


def _double_click_row(widget, row):
    rect = widget.table.visualItemRect(widget.table.item(row, 0))
    assert rect.isValid()
    _double_click_at(widget, rect.center())


def _double_click_name(widget, name):
    _double_click_row(widget, _row(widget, name))


def _select(widget, *names):
    widget.table.clearSelection()
    for name in names:
        r = _row(widget, name)
        for c in range(widget.table.columnCount()):
            widget.table.item(r, c).setSelected(True)
    assert sorted(widget.getSelected()) == sorted(names)


def _assert_framed(window, fx, fy):
    """The view is centered on (fx, fy) at the Find size.

    generateView fits the window to the field's shape, keeping its center,
    so one side is the Find size and the other is at least that.
    """
    _, _, side_w, side_h = window.field.pointFindWindow(fx, fy)
    wx, wy, ww, wh = window.series.window
    assert (wx + ww / 2, wy + wh / 2) == pytest.approx((fx, fy))
    assert ww == pytest.approx(side_w) or wh == pytest.approx(side_h)
    assert ww >= side_w * (1 - 1e-9) and wh >= side_h * (1 - 1e-9)


def _assert_at(window, ztrace, index):
    """The field is on the point's section, centered on it, with it selected."""
    field = window.field
    x, y, snum = ztrace.points[index]
    assert window.series.current_section == snum
    assert field.section.n == snum
    fx, fy = field.section.tform.map(x, y)
    _assert_framed(window, fx, fy)
    assert field.section.selected_ztraces == [(ztrace, index)]
    assert field.section.selected_traces == []


@pytest.fixture
def ztrace_list(main_window, gui_dialogs):
    sections = _add_ztraces(main_window)
    widget = _open_list(main_window)
    return main_window, widget, sections


# --- the point a Find goes to -------------------------------------------------

@pytest.mark.parametrize(
    "points, first, last",
    [
        ([(0, 0, 3), (0, 0, 4), (0, 0, 5)], 0, 2),
        ([(0, 0, 5), (0, 0, 4), (0, 0, 3)], 2, 0),
        ([(0, 0, 4), (0, 0, 3), (0, 0, 3), (0, 0, 5), (0, 0, 5), (0, 0, 4)], 1, 4),
        ([(0, 0, 7)], 0, 0),
        ([(0, 0, 5), (0, 0, 3), (0, 0, 5), (0, 0, 3)], 1, 2),
    ],
    ids=["drawn_up", "drawn_down", "two_on_each_end", "single", "zigzag"],
)
def test_end_point_index(points, first, last):
    assert ztrace_module.endPointIndex(points) == first
    assert ztrace_module.endPointIndex(points, last=True) == last


def test_end_point_index_of_no_points_is_none():
    assert ztrace_module.endPointIndex([]) is None
    assert ztrace_module.endPointIndex([], last=True) is None


# --- the menu ------------------------------------------------------------------

def test_find_menu_has_first_and_last_point(ztrace_list):
    _, widget, _ = ztrace_list
    titles = [a.text() for a in widget.menubar.actions()]
    assert titles == ["List", "Filter", "Find"]
    assert [a.text() for a in widget.findmenu.actions()] == [
        "Go to first point",
        "Go to last point",
    ]


# --- double-click --------------------------------------------------------------

def test_double_click_goes_to_the_first_point(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    start = window.series.current_section
    assert start not in (a, b, c)

    _double_click_name(widget, "up")

    _assert_at(window, window.series.ztraces["up"], 0)


def test_double_click_on_a_ztrace_drawn_down_goes_to_its_start(ztrace_list):
    window, widget, (a, b, c) = ztrace_list

    _double_click_name(widget, "down")

    down = window.series.ztraces["down"]
    _assert_at(window, down, 2)
    assert window.series.current_section == a == down.getStart()


def test_double_click_goes_to_the_row_under_the_pointer(ztrace_list):
    window, widget, _ = ztrace_list
    _select(widget, "up")

    _double_click_name(widget, "multi")

    _assert_at(window, window.series.ztraces["multi"], 1)
    assert widget.getSelected() == ["multi"]


def test_a_bare_double_click_event_follows_the_pointer_not_the_selection(ztrace_list):
    window, widget, _ = ztrace_list
    _select(widget, "up")
    rect = widget.table.visualItemRect(widget.table.item(_row(widget, "down"), 0))

    _bare_double_click(widget, rect.center())

    _assert_at(window, window.series.ztraces["down"], 2)


def test_double_click_below_the_rows_goes_nowhere(ztrace_list):
    window, widget, _ = ztrace_list
    _select(widget, "up")
    section = window.series.current_section
    view = list(window.series.window)
    last = widget.table.visualItemRect(
        widget.table.item(widget.table.rowCount() - 1, 0)
    )
    below = last.center()
    below.setY(last.bottom() + 3 * last.height())
    assert below.y() < widget.table.viewport().height()
    assert widget.table.rowAt(below.y()) == -1

    _double_click_at(widget, below)

    assert window.series.current_section == section
    assert window.series.window == view


def _narrow_columns(window, widget):
    """The list's dock and columns dragged to leave blank space beside the
    last column."""
    window.resize(1600, 900)
    window.resizeDocks([widget], [700], Qt.Horizontal)
    table = widget.table
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    for col in range(table.columnCount()):
        table.setColumnWidth(col, header.minimumSectionSize())
    QApplication.processEvents()
    last = table.columnCount() - 1
    beside = table.columnViewportPosition(last) + table.columnWidth(last) + 20
    assert beside < table.viewport().width()
    return beside


def test_double_click_beside_the_last_column_goes_nowhere(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    beside = _narrow_columns(window, widget)
    table = widget.table
    row_rect = table.visualItemRect(table.item(_row(widget, "up"), 0))
    pos = row_rect.center()
    pos.setX(beside)
    assert table.rowAt(pos.y()) == _row(widget, "up")
    assert not table.indexAt(pos).isValid()
    table.setFocus()
    QApplication.processEvents()
    section = window.series.current_section
    view = list(window.series.window)

    _double_click_at(widget, pos)

    assert window.series.current_section == section
    assert window.series.window == view
    assert window.field.section.selected_ztraces == []
    assert not window.field.hasFocus()

    # the same row, on a cell that is not the name
    end = [widget.table.horizontalHeaderItem(col).text() for col in range(table.columnCount())].index("End")
    _double_click_at(widget, table.visualItemRect(table.item(_row(widget, "up"), end)).center())

    _assert_at(window, window.series.ztraces["up"], 0)
    assert window.field.hasFocus()


def test_double_click_on_another_column_of_a_reordered_and_filtered_list(ztrace_list):
    window, widget, _ = ztrace_list
    widget.re_filters = {"multi", "single", "up"}
    widget.createTable()
    widget.table.sortItems(0, Qt.DescendingOrder)
    QApplication.processEvents()
    table = widget.table
    names = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert names == ["up", "single", "multi"]
    headers = [table.horizontalHeaderItem(col).text() for col in range(table.columnCount())]

    for header, name, index in [("Start", "multi", 1), ("End", "single", 0)]:
        row = names.index(name)
        cell = table.item(row, headers.index(header))
        _double_click_at(widget, table.visualItemRect(cell).center())
        _assert_at(window, window.series.ztraces[name], index)


def test_double_click_in_a_reordered_and_filtered_list(ztrace_list):
    # the list orders rows by name and its headers do not sort; reversing the
    # rows stands in for any order the rows end up in
    window, widget, _ = ztrace_list
    widget.re_filters = {"multi", "single", "up"}
    widget.createTable()
    widget.table.sortItems(0, Qt.DescendingOrder)
    QApplication.processEvents()
    names = [widget.table.item(r, 0).text() for r in range(widget.table.rowCount())]
    assert names == ["up", "single", "multi"]

    _double_click_row(widget, 1)

    _assert_at(window, window.series.ztraces["single"], 0)


# --- Find ----------------------------------------------------------------------

def test_find_goes_to_the_first_and_last_points(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    up = window.series.ztraces["up"]
    _select(widget, "up")

    widget.findlast_act.trigger()
    _assert_at(window, up, 2)
    assert window.series.current_section == c

    widget.findfirst_act.trigger()
    _assert_at(window, up, 0)
    assert window.series.current_section == a


def test_find_on_a_ztrace_drawn_down(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    down = window.series.ztraces["down"]
    _select(widget, "down")

    widget.findfirst_act.trigger()
    _assert_at(window, down, 2)

    widget.findlast_act.trigger()
    _assert_at(window, down, 0)
    assert window.series.current_section == c


def test_find_with_several_points_on_the_end_sections(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    multi = window.series.ztraces["multi"]
    _select(widget, "multi")

    widget.findfirst_act.trigger()
    _assert_at(window, multi, 1)

    widget.findlast_act.trigger()
    _assert_at(window, multi, 4)


def test_find_on_a_single_point(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    single = window.series.ztraces["single"]
    _select(widget, "single")

    widget.findlast_act.trigger()
    _assert_at(window, single, 0)
    widget.findfirst_act.trigger()
    _assert_at(window, single, 0)


def test_find_repeated_on_the_same_section(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    up = window.series.ztraces["up"]
    _select(widget, "up")
    widget.findfirst_act.trigger()
    window.series.window = [0.0, 0.0, 500.0, 500.0]

    widget.findfirst_act.trigger()

    _assert_at(window, up, 0)


def test_find_with_nothing_selected_does_nothing(ztrace_list):
    window, widget, _ = ztrace_list
    widget.table.clearSelection()
    section = window.series.current_section
    view = list(window.series.window)

    widget.findfirst_act.trigger()
    widget.findlast_act.trigger()

    assert window.series.current_section == section
    assert window.series.window == view


def test_find_with_two_selected_asks_for_one(ztrace_list, gui_dialogs):
    window, widget, _ = ztrace_list
    _select(widget, "up", "down")
    section = window.series.current_section

    widget.findfirst_act.trigger()

    assert gui_dialogs.notices == ["Please select only one ztrace for this option."]
    assert window.series.current_section == section


def test_find_goes_to_a_ztrace_with_an_empty_name_from_a_saved_file(
    main_window, gui_dialogs
):
    """The file and the list keep a z-trace whose name is empty. Both Find
    commands go to its points, as they do for the name "0"; an empty name is
    not the same as no selection."""
    window = main_window
    a, b, c = _sections(window)
    for name in ("", "0"):
        window.series.ztraces[name] = Ztrace(
            name, (50, 150, 0), [(5.0, 4.0, c), (3.0, 4.0, a)]
        )
    window.seriesModified(True)
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    series = window.series
    assert {"", "0"} <= set(series.ztraces)
    widget = _open_list(window)

    for name in ("", "0"):
        row = _row(widget, name)
        end = widget.table.visualItemRect(widget.table.item(row, 2)).center()
        QTest.mouseClick(widget.table.viewport(), Qt.LeftButton, Qt.NoModifier, end)
        QApplication.processEvents()
        assert widget.getSelected(single=True) == name

        widget.findlast_act.trigger()
        _assert_at(window, series.ztraces[name], 0)       # c, the End section
        widget.findfirst_act.trigger()
        _assert_at(window, series.ztraces[name], 1)       # a, the Start section

    assert gui_dialogs.notices == []


def test_find_after_a_row_is_inserted_above_the_selection(ztrace_list):
    window, widget, _ = ztrace_list
    _select(widget, "up")
    window.series.ztraces["aaa"] = Ztrace("aaa", (0, 0, 255), [(1.0, 1.0, _sections(window)[2])])
    widget.updateData({"aaa"})
    assert widget.table.item(0, 0).text() == "aaa"
    assert widget.getSelected() == ["up"]

    widget.findfirst_act.trigger()

    _assert_at(window, window.series.ztraces["up"], 0)


# --- where the point lands -----------------------------------------------------

def test_the_point_is_mapped_by_its_sections_transform(main_window, gui_dialogs):
    a, b, c = _add_ztraces(main_window)
    series = main_window.series
    section = series.loadSection(a)
    section.tforms[series.alignment] = NONIDENTITY
    section.save()
    widget = _open_list(main_window)

    _double_click_name(widget, "up")

    x, y, _ = series.ztraces["up"].points[0]
    fx, fy = NONIDENTITY.map(x, y)
    assert main_window.field.section.tform.equals(NONIDENTITY)
    assert (fx, fy) != pytest.approx((x, y))
    _assert_at(main_window, series.ztraces["up"], 0)


def test_translating_the_image_preserves_the_find_zoom(main_window, local_series_settings, monkeypatch):
    """The top right corner can be at the origin, or beyond it."""
    field = main_window.field
    series = local_series_settings(main_window)
    series.setOption("find_zoom", 75.0)
    layer = field.section_layer
    monkeypatch.setattr(layer, "image_found", True)
    monkeypatch.setattr(layer, "base_corners", [(0, 0), (0, 60), (80, 60), (80, 0)], raising=False)
    mag = field.section.mag
    for dx, dy in [(0, 0), (-80, -60), (-130, -150), (240, 80)]:
        tform = Transform([1, 0, dx * mag, 0, 1, dy * mag])
        monkeypatch.setitem(field.section.tforms, series.alignment, tform)
        x, y = tform.map(40 * mag, 30 * mag)
        side = 20 * mag
        assert field.pointFindWindow(x, y) == pytest.approx(
            [x - side / 2, y - side / 2, side, side]
        )


def test_hidden_ztraces_move_the_view_and_select_nothing(ztrace_list, local_series_settings):
    window, widget, (a, b, c) = ztrace_list
    local_series_settings(window).setOption("show_ztraces", False)
    up = window.series.ztraces["up"]

    _double_click_name(widget, "up")

    x, y, _ = up.points[0]
    assert window.series.current_section == a
    fx, fy = window.field.section.tform.map(x, y)
    _assert_framed(window, fx, fy)
    assert window.field.section.selected_ztraces == []


def test_a_point_on_a_missing_section_is_reported(
    main_window, gui_dialogs, local_series_settings
):
    window = main_window
    _add_ztraces(window)
    # the Distance column maps every point, so a point on a missing section
    # can be listed only with that column off
    columns = dict(local_series_settings(window).getOption("ztrace_columns"))
    columns["Distance"] = False
    window.series.setOption("ztrace_columns", list(columns.items()))
    missing = max(window.series.sections) + 50
    window.series.ztraces["lost"] = Ztrace("lost", (0, 255, 0), [(1.0, 2.0, missing)])
    widget = _open_list(window)
    section = window.series.current_section
    view = list(window.series.window)

    _double_click_name(widget, "lost")

    assert gui_dialogs.notices == [
        f"Section {missing} of z-trace lost is not in this series."
    ]
    assert window.series.current_section == section
    assert window.series.window == view


def test_a_ztrace_emptied_after_listing_goes_nowhere(ztrace_list, gui_dialogs):
    window, widget, _ = ztrace_list
    _select(widget, "single")
    window.series.ztraces["single"].points.clear()
    section = window.series.current_section

    widget.findfirst_act.trigger()
    widget.findlast_act.trigger()

    assert window.series.current_section == section
    assert gui_dialogs.notices == []


# --- focus mode ------------------------------------------------------------------

FOCUS = "ztrace_find_focus"


def _focused(field):
    return [t for t in field.section.tracesAsList() if t.name == FOCUS]


def _focus_trace(points):
    trace = Trace(FOCUS, (0, 255, 0), True)
    trace.points = list(points)
    return trace


def _focus_on_an_object(window, *also_on):
    """Focus mode on an object traced on this section and on also_on."""
    series = window.series
    for n in also_on:
        section = series.loadSection(n)
        section.addTrace(_focus_trace(SQUARE), log_event=False)
        section.save()
    field = window.field
    field.section.addTrace(_focus_trace(SQUARE), log_event=False)
    series.setAttr(FOCUS, "locked", False)
    field.section.selected_traces = _focused(field)
    window.checkActions()
    field.setFocus()
    QApplication.processEvents()
    QTest.keyClick(field, Qt.Key_X)           # Focus mode's shortcut
    QApplication.processEvents()
    assert field.focus_mode == FOCUS
    assert not field.hide_trace_layer
    return field


def _press_right(window):
    """Right Arrow on the widget that has the keyboard focus, as a user's press."""
    target = QApplication.focusWidget()
    assert target is window.field
    QTest.keyClick(target, Qt.Key_Right)
    QApplication.processEvents()


def test_find_in_focus_mode_keeps_the_focused_object_selected(
    ztrace_list, local_series_settings
):
    window, widget, (a, b, c) = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    series = window.series
    up = series.ztraces["up"]
    points = list(up.points)
    field = _focus_on_an_object(window, c)
    _select(widget, "up")

    widget.findlast_act.trigger()             # to c, another section

    assert field.focus_mode == FOCUS
    assert field.section.n == series.current_section == c
    focused = _focused(field)
    assert focused and field.section.selected_traces == focused
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []
    _assert_framed(window, *field.section.tform.map(*up.points[2][:2]))
    # focus mode draws no z-trace, so the point is not on the screen
    assert field.section_layer.zsegments_in_view == []

    object_before = [tuple(p) for p in focused[0].points]

    _press_right(window)

    assert up.points == points
    object_after = [tuple(p) for p in _focused(field)[0].points]
    assert object_after != object_before      # the nudge moved the object

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    QApplication.processEvents()
    reopened = window.series
    assert [tuple(p) for p in reopened.ztraces["up"].points] == points
    saved = [t for t in reopened.loadSection(c).tracesAsList() if t.name == FOCUS]
    assert len(saved) == 1
    assert [tuple(p) for p in saved[0].points] == pytest.approx(object_after)

    # out of focus mode the same Find selects the point, and Right moves it
    assert not window.field.focus_mode
    window.activateWindow()                   # back to the window after Open
    QApplication.processEvents()
    widget = _open_list(window)
    _select(widget, "up")
    widget.findlast_act.trigger()
    _assert_at(window, reopened.ztraces["up"], 2)
    assert window.field.section_layer.zsegments_in_view != []
    _press_right(window)
    moved = [tuple(p) for p in reopened.ztraces["up"].points]
    assert moved[2] != points[2]
    assert moved[:2] == points[:2]


def test_double_click_in_focus_mode_drops_a_hidden_selection(
    ztrace_list, local_series_settings
):
    window, widget, _ = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    series = window.series
    field = window.field
    n = field.section.n
    here = series.ztraces["here"] = Ztrace("here", (0, 0, 255), [(5.0, 6.0, n)])
    widget.updateData({"here"})
    flag = Flag("stale", 7.0, 8.0, n, (255, 255, 0))
    field.section.addFlag(flag, log_event=False)
    # selected before focus mode, which hides them: entering it drops them
    field.section.selected_ztraces = [(here, 0)]
    field.section.selected_flags = [flag]
    _focus_on_an_object(window)
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []
    # the same hidden selection again, as one left in focus mode, so that
    # the double-click's own drop is what is checked below
    field.section.selected_ztraces = [(here, 0)]
    field.section.selected_flags = [flag]

    _double_click_name(widget, "here")       # on this section

    assert field.focus_mode == FOCUS
    assert field.section.n == n
    assert field.section.selected_traces == _focused(field) != []
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []
    _assert_framed(window, *field.section.tform.map(5.0, 6.0))
    object_before = [tuple(p) for p in _focused(field)[0].points]

    _press_right(window)

    assert here.points == [(5.0, 6.0, n)]
    assert (flag.x, flag.y) == (7.0, 8.0)
    assert [tuple(p) for p in _focused(field)[0].points] != object_before


OTHER = "ztrace_find_other"
OTHER_SQUARE = [(400, 300), (500, 300), (500, 200), (400, 200)]


def _points(section, name):
    return [[tuple(p) for p in t.points] for t in section.tracesAsList() if t.name == name]


def _flat(traces):
    return [c for points in traces for p in points for c in p]


def _focus_with_a_cached_section(window, widget, cached_selection, page,
                                 focus_on_cached=True):
    """Focus mode, with the section the field came from cached as the B section.

    On the section shown first, OTHER is traced, and the focused object too
    if focus_on_cached; cached_selection says what is selected there: "other"
    (OTHER and a flag) or "none". A real Page Up or Page Down then goes one
    section, where the focused object is traced and selected, and a real X
    turns on focus mode. A z-trace "back" runs between the two sections.

        Returns:
            (tuple): the cached section, the section shown, the flag
    """
    field = window.field
    series = window.series
    cached = field.section.n
    if focus_on_cached:
        field.section.addTrace(_focus_trace(SQUARE), log_event=False)
    other = Trace(OTHER, (0, 0, 255), True)
    other.points = list(OTHER_SQUARE)
    field.section.addTrace(other, log_event=False)
    flag = Flag("cached", 7.0, 8.0, cached, (255, 255, 0))
    field.section.addFlag(flag, log_event=False)
    for name in (FOCUS, OTHER):
        series.setAttr(name, "locked", False)
    field.section.deselectAllTraces()
    if cached_selection == "other":
        field.section.selected_traces = [other]
        field.section.selected_flags = [flag]
    field.saveState()                       # as drawing them would

    field.setFocus()
    QApplication.processEvents()
    QTest.keyClick(field, page)
    QApplication.processEvents()
    shown = field.section.n
    assert shown != cached and field.b_section.n == cached

    field.section.addTrace(_focus_trace(SQUARE), log_event=False)
    field.section.selected_traces = _focused(field)
    field.saveState()
    window.checkActions()
    QTest.keyClick(field, Qt.Key_X)
    QApplication.processEvents()
    assert field.focus_mode == FOCUS and field.b_section.n == cached

    series.ztraces["back"] = Ztrace(
        "back", (255, 0, 0), [(5.0, 6.0, min(cached, shown)), (5.0, 6.0, max(cached, shown))]
    )
    widget.updateData({"back"})
    return cached, shown, flag


def _go_back(widget, route):
    if route == "double-click":
        _double_click_name(widget, "back")     # to the first point
    else:
        _select(widget, "back")
        (widget.findfirst_act if route == "first" else widget.findlast_act).trigger()


# Find ▸ Go to first point and a double-click go to the lower section, so the
# cached one is below (Page Up from it); Go to last point, above (Page Down).
ROUTES = [("first", Qt.Key_PageUp), ("double-click", Qt.Key_PageUp), ("last", Qt.Key_PageDown)]


@pytest.mark.parametrize("cached_selection", ["other", "none"])
@pytest.mark.parametrize("route, page", ROUTES)
def test_find_in_focus_mode_back_to_a_cached_section_selects_the_focused_object(
    ztrace_list, local_series_settings, route, page, cached_selection
):
    window, widget, _ = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    field = window.field
    cached, shown, flag = _focus_with_a_cached_section(
        window, widget, cached_selection, page
    )
    back = list(window.series.ztraces["back"].points)

    _go_back(widget, route)

    assert field.section.n == window.series.current_section == cached
    assert field.b_section.n == shown
    assert field.focus_mode == FOCUS
    assert field.section.selected_traces == _focused(field) != []
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []
    assert QApplication.focusWidget() is field
    focus_before = _points(field.section, FOCUS)
    other_before = _points(field.section, OTHER)

    _press_right(window)

    focus_moved = _points(field.section, FOCUS)
    assert focus_moved != focus_before
    assert _points(field.section, OTHER) == other_before
    assert (flag.x, flag.y) == (7.0, 8.0)

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _points(field.section, FOCUS) == focus_before
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _points(field.section, FOCUS) == focus_moved

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    reopened = window.series
    saved = reopened.loadSection(cached)
    assert _flat(_points(saved, FOCUS)) == pytest.approx(_flat(focus_moved))
    assert _points(saved, OTHER) == other_before
    (saved_flag,) = [f for f in saved.flags if f.name == "cached"]
    assert (saved_flag.x, saved_flag.y) == (7.0, 8.0)
    assert [tuple(p) for p in reopened.ztraces["back"].points] == back


def test_find_in_focus_mode_on_the_same_section_selects_the_focused_object(
    ztrace_list, local_series_settings
):
    """Another object selected on this section in focus mode, as a split or
    Select all leaves it: a double-click on a z-trace here selects the
    focused object instead, and the nudge moves only that."""
    window, widget, _ = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    series = window.series
    field = window.field
    n = field.section.n
    series.ztraces["here"] = Ztrace("here", (0, 0, 255), [(5.0, 6.0, n)])
    widget.updateData({"here"})
    other = Trace(OTHER, (0, 0, 255), True)
    other.points = list(OTHER_SQUARE)
    field.section.addTrace(other, log_event=False)
    series.setAttr(OTHER, "locked", False)
    _focus_on_an_object(window)
    field.section.selected_traces = [
        t for t in field.section.tracesAsList() if t.name == OTHER
    ]
    other_before = _points(field.section, OTHER)

    _double_click_name(widget, "here")

    assert field.section.n == n and field.focus_mode == FOCUS
    assert field.section.selected_traces == _focused(field) != []
    focus_before = _points(field.section, FOCUS)
    _press_right(window)
    assert _points(field.section, OTHER) == other_before
    assert _points(field.section, FOCUS) != focus_before


def test_find_in_focus_mode_back_to_a_cached_section_without_the_object(
    ztrace_list, local_series_settings
):
    """The focused object is not traced on the cached section: nothing there
    is selected, and the other object's old selection does not come back."""
    window, widget, _ = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    field = window.field
    cached, shown, flag = _focus_with_a_cached_section(
        window, widget, "other", Qt.Key_PageUp, focus_on_cached=False
    )

    _go_back(widget, "first")

    assert field.section.n == cached and field.focus_mode == FOCUS
    assert _focused(field) == []
    assert field.section.selected_traces == []
    assert field.section.selected_ztraces == []
    assert field.section.selected_flags == []


def test_find_in_focus_mode_leaves_a_hidden_trace_of_the_object_alone(
    ztrace_list, local_series_settings
):
    """A hidden trace of the focused object on the cached section is not
    selected, as Find trace leaves hidden traces out, so the nudge moves only
    the trace on the screen."""
    window, widget, _ = ztrace_list
    local_series_settings(window).setOption("show_ztraces", True)
    field = window.field
    hidden = _focus_trace([(x + 300, y) for x, y in SQUARE])
    hidden.hidden = True
    field.section.addTrace(hidden, log_event=False)
    cached, shown, flag = _focus_with_a_cached_section(
        window, widget, "none", Qt.Key_PageUp
    )

    _go_back(widget, "first")

    assert field.section.n == cached
    (shown_trace,) = [t for t in _focused(field) if not t.hidden]
    (hidden_trace,) = [t for t in _focused(field) if t.hidden]
    assert field.section.selected_traces == [shown_trace]
    hidden_before = [tuple(p) for p in hidden_trace.points]
    shown_before = [tuple(p) for p in shown_trace.points]

    _press_right(window)

    (hidden_after,) = [t for t in _focused(field) if t.hidden]
    (shown_after,) = [t for t in _focused(field) if not t.hidden]
    assert [tuple(p) for p in hidden_after.points] == hidden_before
    assert [tuple(p) for p in shown_after.points] != shown_before


# --- edits and saving ----------------------------------------------------------

def _draw(field):
    field.setTracingTrace(Trace(DRAWN, (0, 255, 0), True))
    field.newTrace(SQUARE, field.tracing_trace, closed=True)


def _count(section):
    return len(section.contours.get(DRAWN, []))


def test_jumps_keep_unsaved_edits_through_save_and_reopen(ztrace_list):
    window, widget, (a, b, c) = ztrace_list
    series = window.series
    before = {name: [tuple(p) for p in z.points] for name, z in series.ztraces.items()}
    drawn = {}

    def draw():
        _draw(window.field)
        n = window.field.section.n
        drawn[n] = drawn.get(n, 0) + 1

    draw()
    _double_click_name(widget, "up")      # to a
    draw()
    _select(widget, "up")
    widget.findlast_act.trigger()         # to c
    draw()
    _double_click_name(widget, "single")  # to b
    _double_click_name(widget, "down")    # to a, drawn on two jumps back
    draw()
    _select(widget, "multi")
    widget.findlast_act.trigger()         # to c
    _assert_at(window, series.ztraces["multi"], 4)

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    QApplication.processEvents()

    reopened = window.series
    on_disk = {n: _count(reopened.loadSection(n)) for n in drawn}
    assert on_disk == drawn
    after = {name: [tuple(p) for p in z.points] for name, z in reopened.ztraces.items()}
    assert after == before

    widget = _open_list(window)
    _double_click_name(widget, "down")
    _assert_at(window, reopened.ztraces["down"], 2)


# --- flags frame the same as before --------------------------------------------

def test_flags_still_frame_their_point(main_window, local_series_settings):
    field = main_window.field
    series = local_series_settings(main_window)
    flag = Flag("frame", 12.0, 34.0, field.section.n, (255, 255, 0))
    field.section.addFlag(flag, log_event=False)
    series.setOption("find_zoom", 100.0)
    assert not field.section_layer.image_found

    field.findFlag(flag)

    fx, fy = field.section.tform.map(12.0, 34.0)
    # no image: 100% is 50 field units across, and a point stops at 99%
    side = (100 - 99) / 100 * 50
    assert field.pointFindWindow(fx, fy) == pytest.approx(
        [fx - side / 2, fy - side / 2, side, side]
    )
    _assert_framed(main_window, fx, fy)
    assert field.section.selected_flags == [flag]
