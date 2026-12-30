"""Shift+drag with the Pointer selects the traces outside the area.

An automatic segmentation finds vesicles outside the bouton as well as in it.
To remove those, a user draws around the bouton and keeps what is in the area.
Only the traces of the object groups the user chose are considered, so the
membranes and the other objects outside the area are never selected.

Driven through the field's own mouse handlers against a real `MainWindow`.
"""

import random

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPointingDevice

from tests.test_find_shown_traces import _list
from tests.test_focus_entry_hidden_trace import _key

pytestmark = pytest.mark.gui

GROUP = "vesicles"
HELD = Qt.MouseButton.LeftButton
UP = Qt.MouseButton.NoButton

# pixel corners in the field; the area drawn is AREA
AREA = (100, 100, 200, 200)
SQUARES = {
    "ves_in": (120, 120, 130, 130),
    "ves_edge_in": (192, 140, 204, 152),    # center inside, a side outside
    "ves_edge_out": (196, 170, 208, 182),   # center outside, a side inside
    "ves_out": (240, 120, 250, 130),
    "ves_far": (240, 240, 250, 250),
    "membrane": (260, 120, 290, 200),       # not in the group
}


class MouseEvent:
    """The accessors the mouse handlers read off a mouse event."""

    def __init__(self, x, y, buttons, shift):
        self._pos = QPoint(x, y)
        self._buttons = buttons
        self._modifiers = Qt.ShiftModifier if shift else Qt.NoModifier

    def x(self):
        return self._pos.x()

    def y(self):
        return self._pos.y()

    def buttons(self):
        return self._buttons

    def button(self):
        return HELD

    def globalPos(self):
        return self._pos

    def pointerType(self):
        return QPointingDevice.PointerType.Generic

    def modifiers(self):
        return self._modifiers


def _add_square(field, name, corners):
    x0, y0, x1, y1 = corners
    return _add_trace(field, name, ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))


def _add_trace(field, name, points, closed=True):
    from PyReconstruct.modules.calc import pixmapPointToField
    from PyReconstruct.modules.datatypes.trace import Trace

    square = Trace(name, (255, 0, 0), closed=closed)
    for x, y in points:
        point = pixmapPointToField(
            x, y, field.pixmap_dim, field.series.window, field.section.mag
        )
        square.add(field.section.tform.map(*point, inverted=True))
    field.section.addTrace(square, log_event=False)
    return square


def _drag(field, corners, shift=True):
    """Press, drag around the rectangle and release."""
    x0, y0, x1, y1 = corners
    path = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    field.mousePressEvent(MouseEvent(x0, y0, HELD, shift))
    field.click_time = 0  # past the single-click window
    for x, y in path:
        field.mouseMoveEvent(MouseEvent(x, y, HELD, shift))
    field.mouseReleaseEvent(MouseEvent(x0, y1, UP, shift))


def _selected(field):
    return sorted(t.name for t in field.section.selected_traces)


@pytest.fixture
def notices(monkeypatch):
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    shown = []
    monkeypatch.setattr(
        field_widget_2_trace, "notify", lambda message, *a, **kw: shown.append(message)
    )
    return shown


@pytest.fixture
def field(main_window, notices):
    """The field with SQUARES on it, the vesicles grouped and chosen."""
    main_window.usepointer_act.trigger()
    field = main_window.field
    field.section.selected_traces.clear()
    for name, corners in SQUARES.items():
        _add_square(field, name, corners)
        if name.startswith("ves"):
            field.series.object_groups.add(GROUP, name)
    field.series.outside_groups = [GROUP]
    field.generateView(update=False)
    names = {t.name for t in field.section_layer.traces_in_view}
    assert set(SQUARES) <= names
    return field


OUTSIDE = ["ves_edge_out", "ves_far", "ves_out"]


def test_selects_only_the_groups_traces_with_their_center_outside(field):
    _drag(field, AREA)

    assert _selected(field) == OUTSIDE


def test_without_shift_the_drag_selects_what_is_inside(field):
    _drag(field, AREA, shift=False)

    names = _selected(field)
    assert "ves_in" in names
    assert not set(names) & set(OUTSIDE)


def test_replaces_the_selection(field):
    field.section.addSelectedTrace(field.section.contours["membrane"][0])

    _drag(field, AREA)

    assert _selected(field) == OUTSIDE


def test_a_second_area_keeps_its_traces_too(field):
    _drag(field, AREA)
    _drag(field, (230, 230, 260, 260))

    assert _selected(field) == ["ves_edge_out", "ves_out"]


def test_a_second_area_can_start_on_a_selected_trace(field):
    """Without Shift that press drags the selection."""
    _drag(field, AREA)
    ves_far = field.section.contours["ves_far"][0]
    before = ves_far.points.copy()
    assert ves_far in field.section.selected_traces
    assert field.section_layer.getTrace(245, 245)[0] is ves_far

    _drag(field, (245, 245, 236, 236))
    _drag(field, (242, 242, 280, 280))

    assert field.section.contours["ves_far"][0].points == before
    assert not field.is_moving_trace


@pytest.mark.parametrize("change", ["deselect", "click"])
def test_a_changed_selection_starts_over(field, change):
    _drag(field, AREA)
    if change == "deselect":
        field.deselectAllTraces()
    else:
        field.selectTrace(field.section.contours["membrane"][0])

    _drag(field, (230, 230, 260, 260))

    assert _selected(field) == ["ves_edge_in", "ves_edge_out", "ves_in", "ves_out"]


def test_an_area_around_everything_does_not_block_the_next_one(field):
    _drag(field, (90, 90, 300, 300))
    assert _selected(field) == []

    _drag(field, AREA)

    assert _selected(field) == OUTSIDE


def test_hidden_and_off_screen_traces_stay_unselected(field):
    field.section.contours["ves_out"][0].hidden = True
    width = field.pixmap_dim[0]
    _add_square(field, "ves_off", (width + 500, 120, width + 510, 130))
    field.series.object_groups.add(GROUP, "ves_off")
    field.generateView(update=False)

    _drag(field, AREA)

    assert _selected(field) == ["ves_edge_out", "ves_far"]


def test_delete_then_undo_brings_the_outside_traces_back(field):
    field.saveState()
    _drag(field, AREA)

    field.deleteTraces()
    assert not any(field.section.contours.get(n) for n in OUTSIDE)
    assert field.section.contours["ves_in"] and field.section.contours["membrane"]

    field.undoState()
    assert all(len(field.section.contours[n]) == 1 for n in OUTSIDE)


def test_an_area_of_no_size_keeps_the_selection(field):
    membrane = field.section.contours["membrane"][0]
    field.section.addSelectedTrace(membrane)

    field.selectTracesOutside([])
    field.selectTracesOutside([(5, 5), (6, 6)])

    assert field.section.selected_traces == [membrane]


def test_focus_mode_keeps_its_own_drag(field, monkeypatch):
    monkeypatch.setattr(field, "focus_mode", "ves_in")

    _drag(field, AREA)

    assert field.selecting_outside is False


@pytest.fixture
def group_dialog(monkeypatch):
    """Answer the group question; `answer` is what the user picks."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    class Dialog:
        answer = ([[GROUP]], True)
        asked = 0

        @classmethod
        def get(cls, parent, structure, title):
            cls.asked += 1
            return cls.answer

    monkeypatch.setattr(field_widget_2_trace, "QuickDialog", Dialog)
    return Dialog


def test_the_groups_are_asked_once(field, group_dialog):
    field.series.outside_groups = []

    _drag(field, AREA)
    _drag(field, (230, 230, 260, 260))

    assert group_dialog.asked == 1
    assert _selected(field) == ["ves_edge_out", "ves_out"]


def test_cancel_selects_nothing(field, group_dialog):
    field.series.outside_groups = []
    group_dialog.answer = (None, False)

    _drag(field, AREA)

    assert _selected(field) == []
    assert field.series.outside_groups == []


def test_a_removed_group_is_asked_again(field, group_dialog):
    field.series.outside_groups = ["gone"]

    _drag(field, AREA)

    assert group_dialog.asked == 1
    assert _selected(field) == OUTSIDE


def test_a_series_without_groups_says_so(field, group_dialog, notices):
    for group in field.series.object_groups.getGroupList():
        field.series.object_groups.removeGroup(group)

    _drag(field, AREA)

    assert notices == ["Shift+drag selects from object groups. This series has none."]
    assert group_dialog.asked == 0


def test_pointer_settings_change_the_groups(field, main_window, monkeypatch):
    from PyReconstruct.modules.gui.main import main_window as module

    shown = []

    def get(parent, structure, title):
        shown.append(structure[-1][0])
        return [[("", False), ("", True)], [("", False), ("", True)], [("", True)], ["other"]], True

    field.series.object_groups.add("other", "membrane")
    monkeypatch.setattr(module.QuickDialog, "get", get)
    main_window.modifyPointer()

    kind, options, chosen = shown[0]
    assert kind == "multicombo" and {GROUP, "other"} <= set(options)
    assert chosen == [GROUP]
    assert field.series.outside_groups == ["other"]

    _drag(field, AREA)
    assert _selected(field) == ["membrane"]


def _start_drag(field, corners, moves=4):
    """Press and drag, with the button still held at the end."""
    x0, y0, x1, y1 = corners
    field.mousePressEvent(MouseEvent(x0, y0, HELD, True))
    field.click_time = 0
    for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)][:moves]:
        field.mouseMoveEvent(MouseEvent(x, y, HELD, True))


def _let_go(field, corners):
    field.mouseReleaseEvent(MouseEvent(corners[0], corners[3], UP, True))


def _pan(field, dx, dy, zoom=1):
    """Move the view by screen pixels, then zoom out from its top left corner."""
    window, (w, h) = field.series.window, field.pixmap_dim
    x, y, width, height = window
    field.series.window = [
        x + dx * width / w, y - dy * height / h + height * (1 - zoom), width * zoom, height * zoom
    ]
    field.generateView()


@pytest.fixture
def left_in_file(field, main_window, local_series_settings):
    """Delete, Undo, Delete, Save and reopen: the names of SQUARES in the file."""
    local_series_settings(main_window)
    field.saveState()

    def run():
        n = field.section.n
        before = {name: len(c) for name, c in field.section.contours.items() if len(c)}
        selected = field.section.selected_traces.copy()
        _key(main_window, Qt.Key_Delete)
        if selected:
            main_window.undo()
        after = {name: len(c) for name, c in field.section.contours.items() if len(c)}
        assert after == before
        field.deselectAllTraces()
        for trace in selected:
            field.section.addSelectedTrace(field.section.contours[trace.name][0])
        _key(main_window, Qt.Key_Delete)
        assert main_window.saveToJser() != "cancel"
        main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
        contours = main_window.series.loadSection(n).contours
        return {name for name in before if name in SQUARES and len(contours.get(name, []))}

    return run


@pytest.mark.parametrize("change", ["choice", "members"])
def test_a_second_area_uses_the_groups_chosen_now(field, left_in_file, change):
    groups = field.series.object_groups
    _drag(field, AREA)
    if change == "choice":
        groups.add("new", "membrane")
        field.series.outside_groups = ["new"]
    else:
        groups.add(GROUP, "membrane")
        for name in OUTSIDE:
            groups.remove(GROUP, name)

    _drag(field, (230, 230, 260, 260))

    assert _selected(field) == ["membrane"]
    assert left_in_file() == set(SQUARES) - {"membrane"}


@pytest.mark.parametrize("kind", ["trace", "flag"])
def test_an_area_with_nothing_to_select_empties_the_selection(field, left_in_file, kind):
    from PyReconstruct.modules.datatypes import Flag

    section = field.section
    for name in SQUARES:
        if name.startswith("ves"):
            section.contours[name][0].hidden = True
    flag = Flag("note", 0, 0, section.n, (255, 0, 0))
    section.flags.append(flag)
    field.generateView()
    if kind == "trace":
        section.addSelectedTrace(section.contours["membrane"][0])
    else:
        section.selected_flags.append(flag)

    _drag(field, AREA)

    assert (section.selected_traces, section.selected_flags) == ([], [])
    assert left_in_file() == set(SQUARES)


@pytest.mark.parametrize("zoom", [1, 0.8, 1.25])
def test_a_pan_or_zoom_keeps_the_areas_and_drops_what_no_longer_shows(
    field, left_in_file, zoom
):
    """`ves_out` leaves the view. `ves_edge_in` stays in it, and in the first area."""
    _drag(field, AREA)
    assert _selected(field) == OUTSIDE
    _pan(field, 0, 135)

    if zoom != 1:
        _pan(field, 0, 0, zoom)
    _drag(field, (300, 5, 310, 15))

    view = {t.name for t in field.section_layer.traces_in_view}
    assert "ves_edge_in" in view and "ves_out" not in view
    assert _selected(field) == ["ves_edge_out", "ves_far"]
    assert left_in_file() == set(SQUARES) - {"ves_edge_out", "ves_far"}


@pytest.mark.parametrize("shape, fill, drawn", [
    ("corner", ("none", "none"), False),
    ("corner", ("solid", "always"), False),
    ("around", ("none", "none"), False),
    ("around", ("solid", "always"), True),
    ("around", ("solid", "selected"), False),
    ("across", ("none", "none"), True),
    ("open", ("none", "none"), False),
])
def test_only_a_trace_that_is_drawn_is_selected(field, shape, fill, drawn):
    """The bounds of every one of these reach the field."""
    w, h = field.pixmap_dim
    points = {
        "corner": [(-60, 20), (20, -60), (-60, -60)],
        "around": [(-50, -50), (w + 50, -50), (w + 50, h + 50), (-50, h + 50)],
        "across": [(-50, 90), (w + 50, 90), (w + 50, 95), (-50, 95)],
        "open": [(-50, h + 50), (-50, -50), (w + 50, -50)],  # not closed over the field
    }[shape]
    trace = _add_trace(field, "ves_edge_out", points, closed=shape != "open")
    trace.fill_mode = fill
    shown = field.section_layer.generateTraceLayer(field.pixmap_dim, field.series.window)
    trace.hidden = True
    without = field.section_layer.generateTraceLayer(field.pixmap_dim, field.series.window)
    trace.hidden = False
    field.generateView()
    assert trace in field.section_layer.traces_in_view
    assert (shown.toImage() != without.toImage()) == drawn

    _drag(field, (100, 200, 110, 210))

    assert (trace in field.section.selected_traces) == drawn


def test_a_trace_around_the_corner_of_the_field_stays_in_the_file(field, left_in_file):
    corner = field.section.contours["ves_far"][0]
    field.section.removeTrace(corner)
    _add_trace(field, "ves_far", [(-60, 20), (20, -60), (-60, -60)])
    field.saveState()
    field.generateView()

    _drag(field, AREA)

    assert left_in_file() == set(SQUARES) - {"ves_edge_out", "ves_out"}


@pytest.mark.parametrize("change", ["window", "field"])
@pytest.mark.parametrize("when", ["before a move", "during the drag"])
def test_a_section_change_ends_the_drag(field, main_window, when, change):
    first = field.section.n
    n = sorted(field.series.sections)[1]
    assert n != first
    main_window.changeSection(n)
    _add_square(field, "ves_out", SQUARES["ves_out"])
    main_window.changeSection(first)

    _start_drag(field, AREA, moves=0 if when == "before a move" else 4)
    (main_window if change == "window" else field).changeSection(n)
    if when == "before a move":
        for x, y in ((100, 100), (200, 100), (200, 200)):
            field.mouseMoveEvent(MouseEvent(x, y, HELD, True))
    _let_go(field, AREA)

    assert field.section.n == n and _selected(field) == []
    assert (field.current_trace, field.is_selecting_traces) == ([], False)
    assert field.mouse_boundary_timer is None
    _drag(field, AREA)  # the next one is a new drag
    assert _selected(field) == ["ves_out"]


@pytest.mark.parametrize("moves", [0, 4], ids=["before a move", "during the drag"])
def test_a_reload_ends_the_drag(field, moves):
    """A reload shows the same section, read again from its file."""
    field.section.save()
    _start_drag(field, AREA, moves=moves)
    field.reload()
    if not moves:
        for x, y in ((100, 100), (200, 100), (200, 200)):
            field.mouseMoveEvent(MouseEvent(x, y, HELD, True))
        assert (field.current_trace, field.is_selecting_traces) == ([], False)
    _let_go(field, AREA)

    assert _selected(field) == []
    _drag(field, AREA)
    assert _selected(field) == OUTSIDE


def test_an_undo_ends_the_drag(field, main_window):
    field.saveState()
    (trace,) = field.section.contours["ves_out"]
    field.section.editTraceAttributes([trace], None, (1, 2, 3), None, None)
    field.saveState()
    _start_drag(field, AREA)
    main_window.undo()
    assert (field.current_trace, field.is_selecting_traces) == ([], False)
    _let_go(field, AREA)

    assert field.section.contours["ves_out"][0].color != (1, 2, 3)
    assert _selected(field) == []


def test_a_section_change_while_the_groups_are_asked_selects_nothing(
    field, main_window, group_dialog, monkeypatch
):
    field.series.outside_groups = []
    first, n = field.section, sorted(field.series.sections)[1]
    main_window.changeSection(n)
    _add_square(field, "ves_out", SQUARES["ves_out"])
    main_window.changeSection(first.n)

    def get(parent, structure, title):
        main_window.changeSection(n)
        return group_dialog.answer

    monkeypatch.setattr(group_dialog, "get", get)
    _drag(field, AREA)

    assert field.section.n == n and _selected(field) == []
    assert first.selected_traces == []


def test_a_trace_that_crosses_itself_goes_with_the_middle_of_its_bounds(field, left_in_file):
    field.section.removeTrace(field.section.contours["ves_in"][0])
    _add_trace(field, "ves_in", [(130, 130), (160, 160), (130, 160), (159, 130)])
    field.saveState()
    field.generateView()

    _drag(field, AREA)

    assert _selected(field) == OUTSIDE
    assert left_in_file() == set(SQUARES) - set(OUTSIDE)


@pytest.mark.parametrize("undone", [False, True], ids=["", "undone"])
@pytest.mark.parametrize("command", ["renamegroup_act", "deletegroup_act"])
def test_a_new_group_does_not_take_the_place_of_a_chosen_one(
    field, main_window, group_dialog, left_in_file, monkeypatch, command, undone
):
    from PyReconstruct.modules.gui.table import object as object_list

    group_dialog.answer = (None, False)
    monkeypatch.setattr(object_list.QuickDialog, "get", lambda *a, **k: ([GROUP, "kept"], True))
    getattr(_list(main_window, "object"), command).trigger()
    renamed = command == "renamegroup_act"
    reused = GROUP
    if undone:
        main_window.undo()
        assert GROUP in field.series.object_groups.getGroupList()
        reused = "kept"

    field.series.object_groups.add(reused, "membrane")
    _drag(field, AREA)

    # the group itself stays chosen under its new name, and after Undo of a delete
    still_chosen = renamed != undone
    assert _selected(field) == (OUTSIDE if still_chosen else [])
    assert group_dialog.asked == (0 if still_chosen else 1)
    assert left_in_file() == set(SQUARES) - (set(OUTSIDE) if still_chosen else set())


def test_redo_of_a_rename_chooses_the_group_again(field, main_window, monkeypatch):
    from PyReconstruct.modules.gui.table import object as object_list

    monkeypatch.setattr(object_list.QuickDialog, "get", lambda *a, **k: ([GROUP, "kept"], True))
    _list(main_window, "object").renamegroup_act.trigger()
    main_window.undo()
    main_window.undo(redo=True)

    _drag(field, AREA)

    assert _selected(field) == OUTSIDE


def test_the_outline_is_green_only_with_shift(field):
    green = (88, 249, 162)

    def colors():
        image = field.grab().toImage()
        ratio = image.width() / field.width()
        return {
            image.pixelColor(round(x * ratio), round(100 * ratio)).getRgb()[:3]
            for x in range(101, 199)
        }

    _start_drag(field, AREA)
    with_shift = colors()
    _let_go(field, AREA)
    field.deselectAllTraces()
    field.mousePressEvent(MouseEvent(100, 100, HELD, False))
    field.click_time = 0
    for x, y in ((100, 100), (200, 100), (200, 200), (100, 200)):
        field.mouseMoveEvent(MouseEvent(x, y, HELD, False))

    assert green in with_shift and green not in colors()


def test_a_newly_opened_series_has_no_groups_chosen(main_window):
    assert main_window.series.outside_groups == []


def _expected(field, areas):
    """The rule, worked out trace by trace from the squares' own corners."""
    series, (w, h) = field.series, field.pixmap_dim
    members = {
        name for group in series.outside_groups
        for name in series.object_groups.getGroupObjects(group)
    }
    x0, y0, width, height = series.window
    expected = []
    for trace in field.section.tracesAsList():
        if trace.name not in members or trace.hidden:
            continue
        corners = [field.section.tform.map(*p) for p in trace.points]
        pix = [((x - x0) / width * w, h - (y - y0) / height * h) for x, y in corners]
        drawn = any(
            0 <= round(a[0] + (b[0] - a[0]) * k / 400) < w
            and 0 <= round(a[1] + (b[1] - a[1]) * k / 400) < h
            for a, b in zip(pix, pix[1:] + pix[:1]) for k in range(401)
        )
        cx, cy = (sum(c[i] for c in corners) / 4 for i in (0, 1))
        if drawn and not any(l <= cx <= r and b <= cy <= t for l, b, r, t in areas):
            expected.append(id(trace))
    return sorted(expected)


@pytest.mark.parametrize("seed", range(6))
def test_any_order_of_steps_selects_by_the_rule(field, main_window, seed):
    rng = random.Random(seed)
    series, (w, h) = field.series, field.pixmap_dim
    first, second = field.section.n, sorted(series.sections)[1]
    for n in (second, first):
        main_window.changeSection(n)
        for i in range(25):
            x, y, size = rng.randrange(-30, w), rng.randrange(-30, h), rng.randrange(6, 60)
            _add_square(field, f"r{i % 5}", (x, y, x + size, y + size))
    for i in range(5):
        series.object_groups.add("even" if i % 2 == 0 else "odd", f"r{i}")
    series.outside_groups = ["even"]
    field.generateView()

    last, areas, drags = None, [], 0
    for _ in range(60):
        step = rng.choice(["drag", "drag", "drag", "pan", "zoom", "groups", "hide", "section"])
        if step == "pan":
            _pan(field, rng.randrange(-60, 60), rng.randrange(-60, 60))
        elif step == "zoom":
            _pan(field, 0, 0, rng.choice([0.8, 1.25]))
        elif step == "groups":
            series.outside_groups = rng.choice([["even"], ["odd"], ["even", "odd"]])
        elif step == "hide":
            trace = rng.choice(field.section.contours[f"r{rng.randrange(5)}"].getTraces())
            trace.hidden = not trace.hidden
            field.generateView()
        elif step == "section":
            main_window.changeSection(second if field.section.n == first else first)
        else:
            x, y = rng.randrange(20, w - 160), rng.randrange(20, h - 160)
            corners = (x, y, x + rng.randrange(40, 130), y + rng.randrange(40, 130))
            now = [id(t) for t in field.section.selected_traces]
            if not now or last != (field.section.n, now):
                areas = []
            x0, y0, width, height = series.window
            areas.append((
                x0 + corners[0] / w * width, y0 + (h - corners[3]) / h * height,
                x0 + corners[2] / w * width, y0 + (h - corners[1]) / h * height,
            ))
            _drag(field, corners)
            now = [id(t) for t in field.section.selected_traces]
            assert sorted(now) == _expected(field, areas), (drags, areas)
            last, drags = (field.section.n, now), drags + 1
    assert drags > 8
