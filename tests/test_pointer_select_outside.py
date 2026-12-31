"""Shift+drag with the Pointer selects the traces outside the area.

An automatic segmentation finds vesicles outside the bouton as well as in it.
To remove those, a user draws around the bouton and keeps what is in the area.
Only the traces of the object groups the user chose are considered, so the
membranes and the other objects outside the area are never selected.

Driven through the field's own mouse handlers against a real `MainWindow`.
"""

import random
import shutil

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPointingDevice
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_find_shown_traces import _list
from tests.test_focus_entry_hidden_trace import _key
from tests.test_redraw_after_failed_draw import _failing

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


def _choose(field, *names):
    """Choose the object groups, as either window does."""
    groups = field.series.object_groups.groups
    field.outside_groups = {name: groups.get(name, {"gone"}) for name in names}


def _chosen(field):
    return list(field.outside_groups)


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
    _choose(field, GROUP)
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


@pytest.mark.parametrize("reset", ["key", "menu"])
def test_deselect_all_starts_over_with_nothing_selected(field, main_window, reset):
    _drag(field, (90, 90, 300, 300))
    _drag(field, AREA)
    assert _selected(field) == []

    if reset == "key":
        field.setFocus()
        QTest.keyClick(field, Qt.Key_D, Qt.ControlModifier)
    else:
        main_window.deselect_act.trigger()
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
    field.selectTracesOutside([(5, 5), (6, 6), (7, 7), (8, 8)])

    assert field.section.selected_traces == [membrane]
    assert field.outside_areas is None


def test_a_drag_with_all_traces_hidden_keeps_the_selection(field):
    membrane = field.section.contours["membrane"][0]
    field.section.addSelectedTrace(membrane)
    field.toggleHideAllTraces()

    _drag(field, AREA)

    assert field.section.selected_traces == [membrane]


def test_focus_mode_keeps_its_own_drag(field, monkeypatch):
    monkeypatch.setattr(field, "focus_mode", "ves_in")

    _drag(field, AREA)

    assert field.outside_drag is None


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
    _choose(field)

    _drag(field, AREA)
    _drag(field, (230, 230, 260, 260))

    assert group_dialog.asked == 1
    assert _selected(field) == ["ves_edge_out", "ves_out"]


def test_cancel_selects_nothing(field, group_dialog):
    _choose(field)
    group_dialog.answer = (None, False)

    _drag(field, AREA)

    assert _selected(field) == []
    assert _chosen(field) == []


def test_a_removed_group_is_asked_again(field, group_dialog):
    _choose(field, "gone")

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
    assert _chosen(field) == ["other"]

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
        _choose(field, "new")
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


def _paints(field, trace):
    """Whether the trace layer has a pixel of this trace."""
    from PyReconstruct.modules.backend.view.trace_layer import TraceLayer

    layer, section = TraceLayer(field.section, field.series), field.section
    hidden, section.temp_hide = section.temp_hide, [
        t for t in section.tracesAsList() if t is not trace
    ]
    image = layer.generateTraceLayer(field.pixmap_dim, field.series.window).toImage()
    section.temp_hide = hidden
    return any(bytes(image.constBits()))


W, H = "W", "H"  # the field's size


@pytest.mark.parametrize("points, closed, opacity, drawn, selected", [
    # no point is in the field
    ([(-60, 20), (20, -60), (-60, -60)], True, 1, False, False),
    ([(-50, H), (-50, -50), (W, -50)], False, 1, False, False),
    ([(-50, -50), (W, -50), (W, H), (-50, H)], True, 0, False, False),
    ([(-50, -50), (W, -50), (W, H), (-50, H)], True, 0.4, True, False),
    ([(-50, 90), (W, 90), (W, 95), (-50, 95)], True, 0, True, False),
    ([(-30, 42), (20, -29)], False, 1, False, False),
    ([(-5, 2), (22, -9), (-60, -60)], True, 0, False, False),
    # Qt does not draw these, by the edge and on one pixel
    ([(-1, -1), (-1, 2), (0, 0)], False, 1, False, False),
    ([(20, -2), (20, 0), (19, 1)], False, 1, False, False),
    ([(231, 231), (231.3, 231.1), (231, 231.25)], True, 0, False, False),
    # one point is in the field
    ([(-50, 90), (4, 92), (-50, 95)], True, 0, True, True),
    ([(231, 231), (232, 231)], False, 1, True, True),
], ids=[
    "corner", "around open", "around clear", "around filled", "across", "past the corner",
    "past the corner closed", "corner point", "edge point", "one pixel", "reaches in", "two pixels",
])
def test_only_a_trace_with_a_point_in_the_field_is_selected(
    field, main_window, left_in_file, points, closed, opacity, drawn, selected
):
    """The bounds of every one of these reach the field."""
    size = {"W": field.pixmap_dim[0] + 50, "H": field.pixmap_dim[1] + 50}
    field.section.removeTrace(field.section.contours["ves_far"][0])
    trace = _add_trace(
        field, "ves_far", [[size.get(c, c) for c in p] for p in points], closed=closed
    )
    trace.fill_mode = ("transparent", "always")
    main_window.setFillOpacity(opacity)
    field.section.resyncColumnarStore()
    field.saveState()
    field.generateView()
    assert trace in field.section_layer.traces_in_view
    assert _paints(field, trace) == drawn

    _drag(field, AREA)

    assert (trace in field.section.selected_traces) == selected
    gone = {"ves_edge_out", "ves_out"} | ({"ves_far"} if selected else set())
    assert left_in_file() == set(SQUARES) - gone


def test_what_is_selected_at_the_edge_is_drawn(field):
    """Short lines along the edges, each judged by its own pixels."""
    rng, (w, h) = random.Random(1), field.pixmap_dim
    field.section.removeTrace(field.section.contours["ves_far"][0])
    traces = []
    for i in range(400):
        x, y = rng.choice([(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (0, h // 2)])
        points = [
            (x + rng.randrange(-4, 5), y + rng.randrange(-4, 5))
            for _ in range(rng.choice([2, 2, 3, 4]))
        ]
        traces.append(_add_trace(field, "ves_far", points, closed=i % 2 == 0))
    field.generateView()

    _drag(field, AREA)

    chosen = [t for t in field.section.selected_traces if t.name == "ves_far"]
    assert 100 < len(chosen) < 400
    assert all(_paints(field, trace) for trace in chosen)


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


@pytest.mark.parametrize("change", ["window", "field"])
def test_a_section_change_while_the_groups_are_asked_selects_nothing(
    field, main_window, group_dialog, monkeypatch, change
):
    _choose(field)
    first, n = field.section, sorted(field.series.sections)[1]
    main_window.changeSection(n)
    _add_square(field, "ves_out", SQUARES["ves_out"])
    main_window.changeSection(first.n)

    def get(parent, structure, title):
        (main_window if change == "window" else field).changeSection(n)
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


def _group_command(main_window, monkeypatch, command, *answer):
    from PyReconstruct.modules.gui.table import object as object_list

    with monkeypatch.context() as patch:
        patch.setattr(object_list.QuickDialog, "get", lambda *a, **k: (list(answer), True))
        getattr(_list(main_window, "object"), f"{command}group_act").trigger()


@pytest.mark.parametrize("then", ["", "undo", "redo"])
@pytest.mark.parametrize("command", ["rename", "delete"])
def test_a_group_that_was_renamed_or_removed_is_asked_again(
    field, main_window, group_dialog, left_in_file, monkeypatch, command, then
):
    """Whatever has its name now, before or after an undo, was not chosen."""
    group_dialog.answer = (None, False)
    _group_command(main_window, monkeypatch, command, GROUP, "kept")
    if then:
        main_window.undo()
        assert GROUP in field.series.object_groups.getGroupList()
    if then == "redo":
        main_window.undo(redo=True)
        assert GROUP not in field.series.object_groups.getGroupList()
    for group in (GROUP, "kept"):
        field.series.object_groups.add(group, "membrane")

    _drag(field, AREA)

    assert _selected(field) == [] and group_dialog.asked == 1
    assert left_in_file() == set(SQUARES)


def test_undone_renames_do_not_pass_the_choice_on(
    field, main_window, group_dialog, left_in_file, monkeypatch
):
    group_dialog.answer = (None, False)
    field.series.object_groups.add("other", "membrane")
    _group_command(main_window, monkeypatch, "rename", "other", "tmp")
    _group_command(main_window, monkeypatch, "rename", GROUP, "other")
    main_window.undo()
    main_window.undo()
    assert field.series.object_groups.getGroupObjects("other") == {"membrane"}

    _drag(field, AREA)

    assert _selected(field) == []
    assert left_in_file() == set(SQUARES)


def test_the_groups_that_still_exist_are_offered_again(field, main_window, monkeypatch):
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    field.series.object_groups.add("other", "membrane")
    _choose(field, GROUP, "other")
    _group_command(main_window, monkeypatch, "delete", "other")
    rows = []
    monkeypatch.setattr(
        field_widget_2_trace.QuickDialog, "get",
        lambda parent, structure, title: rows.append(structure[1][0]) or ([[GROUP]], True),
    )

    _drag(field, AREA)
    _drag(field, (230, 230, 260, 260))

    assert rows == [(True, "multicombo", ["", GROUP], [GROUP])]
    assert _selected(field) == ["ves_edge_out", "ves_out"]


@pytest.fixture
def real_dialog(monkeypatch):
    """Open the real window; `rows` are picked, `queued` runs while it is open."""
    from PySide6.QtCore import QTimer
    from PyReconstruct.modules.gui.dialog.quick_dialog import QuickDialog

    def use(rows, queued=lambda: None):
        def get(parent, structure, title):
            dialog = QuickDialog(parent, structure, title)
            box = dialog.inputs[-1].widget
            for _ in rows[len(box.inputs):]:
                box.add()
            for row, name in zip(box.inputs, rows):
                row.setCurrentText(name)

            def act():
                try:
                    queued()
                finally:
                    dialog.accept()

            QTimer.singleShot(0, act)
            return dialog.exec()

        monkeypatch.setattr(QuickDialog, "get", staticmethod(get))

    def cancel():
        monkeypatch.setattr(QuickDialog, "get", staticmethod(lambda *a, **k: (None, False)))

    return use, cancel


@pytest.mark.parametrize("window", ["Select Outside", "Pointer Settings"])
def test_a_group_chosen_twice_counts_once(
    field, main_window, real_dialog, left_in_file, monkeypatch, window
):
    from PyReconstruct.modules.gui.main import field_widget_3_object

    use, cancel = real_dialog
    _choose(field)
    use([GROUP, GROUP])
    if window == "Select Outside":
        _drag(field, AREA)
        assert _selected(field) == OUTSIDE
    else:
        main_window.modifyPointer()
    assert _chosen(field) == [GROUP]
    field.deselectAllTraces()

    _group_command(main_window, monkeypatch, "delete", GROUP)
    monkeypatch.setattr(
        field_widget_3_object.ObjectGroupDialog, "exec", lambda self: (GROUP, True)
    )
    table = _list(main_window, "object")
    with monkeypatch.context() as patch:
        patch.setattr(field.table_manager, "hasFocus", lambda: table)
        patch.setattr(table, "getSelected", lambda: ["membrane"])
        field.addToGroup()
    assert field.series.object_groups.getGroupObjects(GROUP) == {"membrane"}
    cancel()
    away = (30, 30, 72, 72)  # the list made the field narrow and moved the membrane
    _drag(field, away)

    assert _selected(field) == []
    _choose(field, GROUP)
    _drag(field, away)
    assert _selected(field) == ["membrane"]
    field.deselectAllTraces()
    assert left_in_file() == set(SQUARES)


@pytest.mark.parametrize("window", ["Select Outside", "Pointer Settings"])
@pytest.mark.parametrize(
    "step", ["untouched", "Return", "-", "cleared", "Cancel", "typed", "+"]
)
def test_only_a_group_that_was_picked_is_chosen(
    field, main_window, left_in_file, monkeypatch, window, step
):
    """An empty row once turned into the first group when a click on OK took
    the focus from it."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialogButtonBox, QPushButton
    from PyReconstruct.modules.gui.dialog import quick_dialog

    refused, errors = [], []
    monkeypatch.setattr(quick_dialog, "notify", refused.append)
    field.series.object_groups.add("a first group", "membrane")
    asks = window == "Select Outside"
    before = [GROUP] if not asks and step in ("-", "cleared", "Cancel") else []
    _choose(field, *before)

    def answer(dialog):
        dialog.activateWindow()
        QApplication.processEvents()
        box = dialog.inputs[-1].widget
        (row,) = box.inputs
        press = {b.text(): b for b in box.findChildren(QPushButton)}
        buttons = dialog.findChild(QDialogButtonBox)
        assert row.currentText() == "".join(before)
        if step != "untouched":
            QTest.mouseClick(row.lineEdit(), HELD)
        if step not in ("untouched", "Return", "-"):
            row.lineEdit().selectAll()
            QTest.keyClicks(row, GROUP)
        if step == "cleared":
            row.lineEdit().selectAll()
            QTest.keyClick(row, Qt.Key_Backspace)
        elif step in press:
            QTest.mouseClick(press[step], HELD)
        assert row.hasFocus() or (step == "untouched" and not asks)
        if step == "Return":
            QTest.keyClick(row, Qt.Key_Return)
        else:
            name = "Cancel" if step == "Cancel" else "Ok"
            QTest.mouseClick(buttons.button(getattr(QDialogButtonBox, name)), HELD)

    def get(parent, structure, title):
        dialog = quick_dialog.QuickDialog(parent, structure, title)

        def act():
            try:
                answer(dialog)
            except Exception as error:  # raised here, it would open an error window
                errors.append(error)
            finally:
                if dialog.isVisible():  # a refused OK, or an error
                    dialog.reject()

        QTimer.singleShot(0, act)
        return dialog.exec()

    with monkeypatch.context() as patch:
        patch.setattr(quick_dialog.QuickDialog, "get", staticmethod(get))
        if asks:
            _drag(field, AREA)
        else:
            main_window.modifyPointer()

    assert not errors
    empty = step in ("untouched", "Return", "-", "cleared")
    chosen = [GROUP] if step in ("typed", "+") else before if step == "Cancel" else []
    assert _chosen(field) == chosen
    assert refused == (["Please enter a response."] if asks and empty else [])
    if not asks:
        monkeypatch.setattr(
            quick_dialog.QuickDialog, "get", staticmethod(lambda *a: (None, False))
        )
        _drag(field, AREA)
    assert _selected(field) == (OUTSIDE if chosen else [])
    assert left_in_file() == set(SQUARES) - set(OUTSIDE if chosen else [])


@pytest.mark.parametrize("window", ["Select Outside", "Pointer Settings"])
def test_an_answer_for_another_series_does_not_count(
    field, main_window, real_dialog, left_in_file, tmp_path, window
):
    use, cancel = real_dialog
    groups = field.series.object_groups
    groups.removeGroup(GROUP)
    groups.add(GROUP, "membrane")
    assert main_window.saveToJser() != "cancel"
    assert main_window._writeStoreSave()  # a Save can write the file later
    other = str(tmp_path / "other.jser")
    shutil.copy(main_window.series.jser_fp, other)
    groups.add(GROUP, "ves_in")
    first = main_window.series
    pointer = first.getOption("pointer")
    _choose(field)

    use([GROUP], lambda: main_window.openSeries(jser_fp=other, query_prev=False))
    if window == "Select Outside":
        _drag(field, AREA)
    else:
        main_window.modifyPointer()
    assert main_window.series is not first
    assert all(len(field.section.contours[name]) == 1 for name in SQUARES)
    assert _chosen(field) == [] and main_window.series.getOption("pointer") == pointer
    cancel()
    main_window.usepointer_act.trigger()
    _drag(field, AREA)

    assert _selected(field) == []
    assert left_in_file() == set(SQUARES)


@pytest.mark.parametrize("change", ["section and back", "undo", "tool"])
def test_a_change_while_the_groups_are_asked_ends_the_drag(
    field, main_window, real_dialog, left_in_file, change
):
    first, second = field.section.n, sorted(field.series.sections)[1]
    (trace,) = field.section.contours["ves_in"]
    field.section.editTraceAttributes([trace], None, (1, 2, 3), None, None)
    field.saveState()
    _choose(field)

    def act():
        if change == "undo":
            main_window.undo()
        elif change == "tool":
            main_window.usepanzoom_act.trigger()
        else:
            main_window.changeSection(second)
            main_window.changeSection(first)

    real_dialog[0]([GROUP], act)
    _drag(field, AREA)

    assert field.section.n == first
    assert _selected(field) == [] and _chosen(field) == []
    main_window.usepointer_act.trigger()
    assert left_in_file() == set(SQUARES)


def test_an_answer_does_not_count_for_a_later_drag(field, real_dialog, left_in_file):
    """The later drag is on the same section."""
    _choose(field)

    def act():
        field.endPendingEvents()
        _start_drag(field, (230, 230, 260, 260))

    real_dialog[0]([GROUP], act)
    _drag(field, AREA)
    field.endPendingEvents()

    assert _selected(field) == [] and _chosen(field) == []
    assert left_in_file() == set(SQUARES)


def test_a_first_area_that_selects_nothing_still_keeps_its_traces(field, left_in_file):
    field.series.object_groups.add("inside", "ves_in")
    field.series.object_groups.add("inside", "ves_edge_in")
    _choose(field, "inside")
    _drag(field, AREA)
    assert _selected(field) == []
    _pan(field, 5, 0)

    _drag(field, (230, 230, 260, 260))

    assert _selected(field) == []
    assert left_in_file() == set(SQUARES)


def test_nothing_is_selected_after_a_redraw_that_failed(
    field, main_window, left_in_file, monkeypatch
):
    """The old picture still shows a trace whose group was just hidden."""
    field.series.object_groups.add("masked", "ves_far")
    field.series.groups_visibility["masked"] = True
    main_window.createMenuBar()
    with _failing(main_window, monkeypatch, "generateImageLayer"):
        main_window.masked_viz_act.trigger()

    _drag(field, AREA)
    assert _selected(field) == []
    _key(main_window, Qt.Key_Backspace)
    assert all(len(field.section.contours[name]) == 1 for name in SQUARES)

    field.generateView()
    _drag(field, AREA)
    assert _selected(field) == ["ves_edge_out", "ves_out"]
    assert left_in_file() == set(SQUARES) - {"ves_edge_out", "ves_out"}


@pytest.mark.parametrize("redraw", ["works", "fails"])
def test_a_group_hidden_while_the_groups_are_asked(
    field, main_window, real_dialog, left_in_file, monkeypatch, redraw
):
    field.series.object_groups.add("masked", "ves_far")
    field.series.groups_visibility["masked"] = True
    main_window.createMenuBar()
    _choose(field)

    def act():
        if redraw == "works":
            main_window.masked_viz_act.trigger()
        else:
            with _failing(main_window, monkeypatch, "generateImageLayer"):
                main_window.masked_viz_act.trigger()

    real_dialog[0]([GROUP], act)
    _drag(field, AREA)

    gone = ["ves_edge_out", "ves_out"] if redraw == "works" else []
    assert _selected(field) == gone
    assert _chosen(field) == ([GROUP] if gone else [])
    assert left_in_file() == set(SQUARES) - set(gone)


def test_an_area_does_not_count_on_another_section(field, main_window):
    """Not even when the selection is empty on both sections."""
    first = field.section.n
    n = sorted(field.series.sections)[1]
    tform = field.section.tform
    main_window.changeSection(n)
    field.section.tform = tform  # the same place on both sections
    _add_square(field, "ves_in", SQUARES["ves_in"])
    main_window.changeSection(first)
    _drag(field, (90, 90, 300, 300))
    assert _selected(field) == []

    main_window.changeSection(n)
    _drag(field, (230, 230, 260, 260))

    assert _selected(field) == ["ves_in"]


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


def test_a_newly_opened_series_has_no_groups_chosen(field, main_window, local_series_settings):
    local_series_settings(main_window)
    assert main_window.saveToJser() != "cancel"
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)

    assert _chosen(main_window.field) == []


def _expected(field, areas):
    """The rule, worked out trace by trace from the points of the squares.

    An area is its four corners, in the coordinates the traces are stored in.
    """
    series, (w, h) = field.series, field.pixmap_dim
    members = {
        name for group in _chosen(field)
        for name in series.object_groups.getGroupObjects(group)
    }
    x0, y0, width, height = series.window

    def inside(area, x, y):
        sides = [
            (bx - ax) * (y - ay) - (by - ay) * (x - ax)
            for (ax, ay), (bx, by) in zip(area, area[1:] + area[:1])
        ]
        return min(sides) >= 0 or max(sides) <= 0

    expected = []
    for trace in field.section.tracesAsList():
        if trace.name not in members or trace.hidden:
            continue
        corners = [field.section.tform.map(*p) for p in trace.points]
        pix = [
            (round((x - x0) / width * w), round(h - (y - y0) / height * h)) for x, y in corners
        ]
        shows = len(set(pix)) > 1 and any(1 < x < w - 2 and 1 < y < h - 2 for x, y in pix)
        center = [sum(p[i] for p in trace.points) / 4 for i in (0, 1)]
        if shows and not any(inside(area, *center) for area in areas):
            expected.append(id(trace))
    return sorted(expected)


@pytest.mark.parametrize("seed", range(6))
def test_any_order_of_steps_selects_by_the_rule(field, main_window, monkeypatch, seed):
    from PyReconstruct.modules.calc import pixmapPointToField
    from PyReconstruct.modules.datatypes import Transform
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    rng = random.Random(seed)
    series, (w, h) = field.series, field.pixmap_dim
    first, second = field.section.n, sorted(series.sections)[1]
    for n in (second, first):
        main_window.changeSection(n)
        for i in range(25):
            # an odd size, so that no center is on the line of an area
            x, y, size = rng.randrange(-30, w), rng.randrange(-30, h), rng.randrange(7, 60, 2)
            _add_square(field, f"r{i % 5}", (x, y, x + size, y + size))
    for i in range(5):
        series.object_groups.add("even" if i % 2 == 0 else "odd", f"r{i}")
    field.generateView()

    asked, valid = [], set()  # `valid`: the chosen groups that nothing replaced

    def get(parent, structure, title):
        _, _, offered, checked = structure[1][0]
        assert set(checked) == valid
        asked.append(rng.sample(sorted(filter(None, offered)), rng.randrange(1, len(offered))))
        return [asked[-1]], True

    monkeypatch.setattr(field_widget_2_trace.QuickDialog, "get", get)
    _choose(field)

    last, areas, drags, empty = None, [], 0, 0
    steps = ["drag"] * 6 + ["around"] + [
        "pan", "zoom", "groups", "hide", "section", "rename", "delete", "undo", "transform", "deselect"
    ]
    for _ in range(70):
        step = rng.choice(steps)
        names = series.object_groups.getGroupList()
        if step == "pan":
            _pan(field, rng.randrange(-60, 60), rng.randrange(-60, 60))
        elif step == "zoom":
            _pan(field, 0, 0, rng.choice([0.8, 1.25]))
        elif step == "groups":
            valid = set(rng.sample(names, rng.randrange(1, len(names) + 1)))
            _choose(field, *valid)
        elif step == "hide":
            trace = rng.choice(field.section.contours[f"r{rng.randrange(5)}"].getTraces())
            trace.hidden = not trace.hidden
            field.generateView()
        elif step == "section":
            main_window.changeSection(second if field.section.n == first else first)
        elif step in ("rename", "undo"):
            group = rng.choice(names)
            _group_command(main_window, monkeypatch, "rename", group, f"{group[:9]}{len(asked)}_")
            valid.discard(group)
            if step == "undo":
                main_window.undo()
                assert set(series.object_groups.getGroupList()) == set(names)
                valid = set()
        elif step == "delete":
            group = rng.choice(names)
            members = set(series.object_groups.getGroupObjects(group))
            _group_command(main_window, monkeypatch, "delete", group)
            valid.discard(group)
            for name in members:  # another group, with the same name and members
                series.object_groups.add(group, name)
        elif step == "transform":
            # sheared, or flipped about the middle of the view
            x, _, width, _ = series.window
            field.section.tform = rng.choice([
                Transform([1, rng.choice([-0.2, 0.2]), 0, 0, 1, 0]),
                Transform([-1, 0, 2 * x + width, 0, 1, 0]),
                Transform.identity(),
            ])
            field.generateView()
        elif step == "deselect":
            field.deselectAllTraces()
            last = None
        else:
            x, y = rng.randrange(20, w - 160), rng.randrange(20, h - 160)
            corners = (x, y, x + rng.randrange(40, 130), y + rng.randrange(40, 130))
            if step == "around":
                corners = (-400, -400, w + 400, h + 400)
            now = [id(t) for t in field.section.selected_traces]
            if last != (field.section, now):
                areas = []
            l, t, r, b = corners
            areas.append([
                field.section.tform.map(
                    *pixmapPointToField(*p, field.pixmap_dim, series.window, field.section.mag),
                    inverted=True,
                )
                for p in ((l, t), (r, t), (r, b), (l, b))
            ])
            must_ask = not valid or valid != set(_chosen(field))
            questions = len(asked)
            _drag(field, corners)
            assert len(asked) - questions == must_ask
            valid = set(_chosen(field))
            traces = field.section.selected_traces
            now = [id(t) for t in traces]
            assert sorted(now) == _expected(field, areas), (drags, areas)
            assert all(_paints(field, trace) for trace in traces)
            last, drags, empty = (field.section, now), drags + 1, empty + (not now)
    assert drags > 8 and empty
