"""Shift+drag with the Pointer selects the traces outside the area.

An automatic segmentation finds vesicles outside the bouton as well as in it.
To remove those, a user draws around the bouton and keeps what is in the area.
Only the traces of the object groups the user chose are considered, so the
membranes and the other objects outside the area are never selected.

Driven through the field's own mouse handlers against a real `MainWindow`.
"""

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPointingDevice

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
    from PyReconstruct.modules.calc import pixmapPointToField
    from PyReconstruct.modules.datatypes.trace import Trace

    x0, y0, x1, y1 = corners
    square = Trace(name, (255, 0, 0), closed=True)
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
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
    before = field.section.contours["ves_far"][0].points.copy()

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
