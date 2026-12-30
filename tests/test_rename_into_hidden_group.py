"""A trace that a new name or `Add to group...` puts in a hidden group is
deselected.

The field stopped drawing it but kept it selected, so the next arrow key moved
a trace nobody could see and Save kept the move. Toggle show all still draws
it, so there it stays selected.

Driven against a real `MainWindow` over a writable copy of a real series, with
the real commands and keys, Save and reopen, with the local store off and on.
"""
import sys

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from PyReconstruct.modules.gui.main import field_widget_3_object as fw3
from PyReconstruct.modules.gui.table.object import QuickDialog
from tests.test_find_shown_traces import (  # noqa: F401  (fixtures)
    _hide_group,
    _list,
    _reopened,
    _row,
    roi_mode,
    window,
)
from tests.test_focus_entry_hidden_trace import _click, _key, _min_xs
from tests.test_trace_import_rollback_gui import store  # noqa: F401  (fixture)

pytestmark = pytest.mark.gui


def _selected(window):  # noqa: F811
    return [t.name for t in window.field.section.selected_traces]


def _in_trace_list(window, action, *names):  # noqa: F811
    """Run a command of the Trace List on the rows with these names."""
    table = _list(window, "trace")
    model, rows = table.table.model(), table.table.selectionModel()
    rows.clear()
    for r in range(model.rowCount()):
        if model.data(model.index(r, 0)) in names:
            rows.select(model.index(r, 0),
                        QItemSelectionModel.Select | QItemSelectionModel.Rows)
    window.activateWindow()
    table.table.setFocus()
    QApplication.processEvents()
    assert window.field.table_manager.hasFocus() is table
    getattr(table, action).trigger()


def _type_name(monkeypatch, name):
    """Type this name in the attributes dialog and press OK."""
    def answer(dialog):
        dialog.name_input.setText(name)
        return QDialog.Accepted
    monkeypatch.setattr(QDialog, "exec", answer)


# each gives the selected trace, `prior`, the name `other`
COMMANDS = {
    "edit in the field": lambda w: w.edittrace_act.trigger(),
    "edit in the trace list": lambda w: _in_trace_list(w, "edittrace_act", "prior"),
    "paste attributes": lambda w: w.pasteattributes_act.trigger(),
    # the first row gives the name
    "merge attributes": lambda w: _in_trace_list(w, "mergeobjects_act", "other", "prior"),
}


@pytest.mark.parametrize("show_all", [False, True], ids=["", "show all"])
@pytest.mark.parametrize("command", list(COMMANDS))
def test_a_trace_renamed_into_a_hidden_group_moves_only_while_drawn(
    window, monkeypatch, command, show_all  # noqa: F811
):
    field = window.field
    n = field.section.n
    _type_name(monkeypatch, "other")
    _click(window, 8)
    window.copy_act.trigger()
    _hide_group(window, "masked", "other")
    if show_all:
        _key(window, Qt.Key_A)
    _click(window, 2)
    assert _selected(window) == ["prior"]

    COMMANDS[command](window)

    selected = _selected(window)
    field.clipboard = []
    _key(window, Qt.Key_Right)
    moved = _min_xs(field.section, ["other"])
    if not show_all:
        window.copy_act.trigger()
        _key(window, Qt.Key_Backspace)
    x = 2.1 if show_all else 2
    assert (selected, moved) == (["other"] if show_all else [], {"other": [x, 8]})
    assert field.clipboard == []
    assert _reopened(window, n) == {"target": [5], "other": [x, 8]}


def test_the_selected_traces_still_drawn_stay_selected_in_order(
    window, monkeypatch  # noqa: F811
):
    section = window.field.section
    section.setTraceAttribute(section.contours["target"][0], "hidden", False)
    window.field.generateView()
    _hide_group(window, "masked", "gone")
    for x in (5, 8, 2):
        _click(window, x)
    assert _selected(window) == ["target", "other", "prior"]
    _type_name(monkeypatch, "gone")

    _in_trace_list(window, "edittrace_act", "other")

    assert _selected(window) == ["target", "prior"]
    _key(window, Qt.Key_Right)
    assert _min_xs(section, ["gone"]) == {"gone": [8]}
    assert _reopened(window, section.n) == {"prior": [2.1], "target": [5.1]}


@pytest.mark.parametrize("show_all", [False, True], ids=["", "show all"])
def test_a_trace_split_into_a_hidden_group_moves_only_while_drawn(
    window, show_all  # noqa: F811
):
    field = window.field
    n = field.section.n
    _hide_group(window, "masked", "prior_split")
    if show_all:
        _key(window, Qt.Key_A)
    _click(window, 2)
    _key(window, Qt.Key_X)
    assert field.focus_mode == "prior"
    field.deselectAllTraces()

    _click(window, 2, Qt.ControlModifier)

    selected = _selected(window)
    _key(window, Qt.Key_Right)
    x = 2.1 if show_all else 2
    assert selected == (["prior_split"] if show_all else [])
    assert _reopened(window, n) == {"target": [5], "other": [8]}
    assert _min_xs(window.series.loadSection(n), ["prior_split"]) == {"prior_split": [x]}


def _add_to_group(window, monkeypatch, group, where):  # noqa: F811
    """Add `prior` to the group from the field or the Object List."""
    monkeypatch.setattr(fw3.ObjectGroupDialog, "exec", lambda dialog: (group, True))
    if where == "object list":
        table = _list(window, "object")
        _row(table, "prior")
        window.activateWindow()
        table.table.setFocus()
        QApplication.processEvents()
        assert window.field.table_manager.hasFocus() is table
        table.addobjgroup_act.trigger()
    else:
        window.addobjgroup_act.trigger()
    assert "prior" in window.series.object_groups.getGroupObjects(group)


@pytest.mark.parametrize("show_all", [False, True], ids=["", "show all"])
@pytest.mark.parametrize("where", ["field", "object list"])
def test_a_trace_added_to_a_hidden_group_moves_only_while_drawn(
    window, monkeypatch, where, show_all  # noqa: F811
):
    field = window.field
    n = field.section.n
    _hide_group(window, "masked", "other")
    if show_all:
        _key(window, Qt.Key_A)
    _click(window, 2)

    _add_to_group(window, monkeypatch, "masked", where)

    selected = _selected(window)
    picture = field.grab().toImage()
    field.generateView()
    assert field.grab().toImage() == picture  # it was already redrawn
    _key(window, Qt.Key_Right)
    x = 2.1 if show_all else 2
    assert selected == (["prior"] if show_all else [])
    if show_all:  # ending it deselects the trace
        _key(window, Qt.Key_A)
        assert _selected(window) == []
    assert _reopened(window, n) == {"prior": [x], "target": [5], "other": [8]}


def _take_out(window, monkeypatch, command):  # noqa: F811
    """A command of the Object List that takes `prior` out of `masked`."""
    monkeypatch.setattr(fw3.ObjectGroupDialog, "exec", lambda dialog: ("masked", True))
    table = _list(window, "object")
    _row(table, "prior")
    window.activateWindow()
    table.table.setFocus()
    QApplication.processEvents()
    assert window.field.table_manager.hasFocus() is table
    getattr(table, command).trigger()
    assert "prior" not in window.series.object_groups.getGroupObjects("masked")


OUT = ["removeobjgroup_act", "removeobjallgroups_act"]


@pytest.mark.parametrize("show_all", [False, True], ids=["", "show all"])
@pytest.mark.parametrize("joined", ["before it was hidden", "after"])
@pytest.mark.parametrize("command", OUT)
def test_a_trace_taken_out_of_a_hidden_group_is_drawn_again_at_once(
    window, monkeypatch, command, joined, show_all  # noqa: F811
):
    """Undrawn, `Select all traces` still selected it and an arrow key moved it."""
    field = window.field
    _hide_group(window, "masked", "other", *(["prior"] if joined != "after" else []))
    if show_all:
        _key(window, Qt.Key_A)
    if joined == "after":
        _add_to_group(window, monkeypatch, "masked", "object list")

    _take_out(window, monkeypatch, command)

    if show_all:
        _key(window, Qt.Key_A)
    (trace,) = field.section.contours["prior"]
    assert trace in field.section_layer.traces_in_view
    _click(window, 2)
    assert _selected(window) == ["prior"]


@pytest.mark.parametrize("command", OUT)
def test_a_trace_taken_out_on_another_section_is_drawn_on_the_way_back(
    window, monkeypatch, command  # noqa: F811
):
    field = window.field
    n = field.section.n
    _hide_group(window, "masked", "prior", "other")
    window.changeSection(n + 1)

    _take_out(window, monkeypatch, command)

    window.changeSection(n)
    assert field.section.contours["prior"][0] in field.section_layer.traces_in_view


@pytest.mark.parametrize("command", OUT)
def test_a_trace_taken_out_from_the_field_can_be_picked_after_show_all(
    window, monkeypatch, command  # noqa: F811
):
    _hide_group(window, "masked", "prior", "other")
    _key(window, Qt.Key_A)
    _click(window, 2)
    monkeypatch.setattr(fw3.ObjectGroupDialog, "exec", lambda dialog: ("masked", True))

    getattr(window, command).trigger()

    _key(window, Qt.Key_A)
    window.field.deselectAllTraces()
    _click(window, 2)
    assert _selected(window) == ["prior"]


@pytest.mark.parametrize("command", OUT)
@pytest.mark.parametrize("group", ["open", "fresh"])
def test_a_shown_or_new_group_keeps_the_selection_and_does_not_redraw(
    window, monkeypatch, group, command  # noqa: F811
):
    window.series.object_groups.add(group="open", obj="other")
    window.series.groups_visibility["open"] = True
    _hide_group(window, "masked", "other")
    _click(window, 2)
    redraws = []
    monkeypatch.setattr(window.field, "generateView", lambda *a, **k: redraws.append(1))

    _add_to_group(window, monkeypatch, group, "field")
    getattr(window, command).trigger()

    assert "prior" not in window.series.object_groups.getGroupObjects(group)
    assert (_selected(window), redraws) == (["prior"], [])


def _visibility(window):  # noqa: F811
    viz = window.series.groups_visibility
    return {g: viz[g] for g in ("masked", "new") if g in viz}


def _select_all_and_move(window):  # noqa: F811
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    QTest.keyClick(window.field, Qt.Key_A, Qt.ControlModifier)
    selected = _selected(window)
    assert set(window.field.section.selected_traces) <= set(
        window.field.section_layer.traces_in_view)
    _key(window, Qt.Key_Right)
    return selected


@pytest.mark.parametrize("joined", ["before it was hidden", "after"])
@pytest.mark.parametrize("command", ["renamegroup_act", "deletegroup_act"])
def test_a_renamed_group_stays_hidden_and_a_deleted_one_is_drawn_at_once(
    window, monkeypatch, command, joined  # noqa: F811
):
    field = window.field
    n = field.section.n
    _hide_group(window, "masked", "other", *(["prior"] if joined != "after" else []))
    if joined == "after":
        _add_to_group(window, monkeypatch, "masked", "object list")
    monkeypatch.setattr(QuickDialog, "get", lambda *a, **k: (["masked", "new"], True))

    getattr(_list(window, "object"), command).trigger()

    deleted = command == "deletegroup_act"
    (trace,) = field.section.contours["prior"]
    assert (trace in field.section_layer.traces_in_view) == deleted
    groups = {} if deleted else {"new": False}
    assert _visibility(window) == groups
    rows = [hasattr(window, f"{g}_viz_act") for g in ("masked", "new")]  # View > Groups
    assert rows == [False, not deleted]
    window.undo()
    assert _visibility(window) == {"masked": False}
    window.undo(redo=True)
    assert _visibility(window) == groups
    assert ("prior" in _select_all_and_move(window)) == deleted
    if not deleted:  # its row in View > Groups shows it again
        window.new_viz_act.trigger()
        assert field.section.contours["prior"][0] in field.section_layer.traces_in_view
    x = 2.1 if deleted else 2
    assert _reopened(window, n)["prior"] == [x]


@pytest.mark.parametrize("command", ["renamegroup_act", "deletegroup_act"])
def test_a_shown_group_renamed_or_deleted_does_not_redraw(
    window, monkeypatch, command  # noqa: F811
):
    window.series.object_groups.add(group="masked", obj="prior")
    window.series.groups_visibility["masked"] = True
    table = _list(window, "object")
    _click(window, 2)
    monkeypatch.setattr(QuickDialog, "get", lambda *a, **k: (["masked", "new"], True))
    redraws = []
    monkeypatch.setattr(window.field, "generateView", lambda *a, **k: redraws.append(1))

    getattr(table, command).trigger()

    assert _visibility(window) == ({} if command == "deletegroup_act" else {"new": True})
    assert (_selected(window), redraws) == (["prior"], [])


@pytest.mark.parametrize("keys", ["select all", "invert"])
@pytest.mark.parametrize("joined", ["before it was hidden", "after"])
@pytest.mark.parametrize("command", [*OUT, "deletegroup_act", "masked_viz_act"])
def test_a_trace_is_drawn_when_selected_after_its_redraw_failed(
    window, monkeypatch, command, joined, keys  # noqa: F811
):
    """The image can't be read as the trace leaves the hidden group."""
    field = window.field
    _hide_group(window, "masked", "other", *(["prior"] if joined != "after" else []))
    if joined == "after":
        _add_to_group(window, monkeypatch, "masked", "object list")
    monkeypatch.setattr(QuickDialog, "get", lambda *a, **k: (["masked"], True))
    monkeypatch.setattr(fw3.ObjectGroupDialog, "exec", lambda dialog: ("masked", True))
    table = _list(window, "object")
    _row(table, "prior")
    window.activateWindow()
    table.table.setFocus()
    QApplication.processEvents()
    errors = []

    def unreadable(*args):
        raise OSError("image")

    with monkeypatch.context() as failing:
        failing.setattr(sys, "excepthook", lambda kind, error, trace: errors.append(error))
        failing.setattr(field.section_layer, "generateImageLayer", unreadable)
        getattr(window if command == "masked_viz_act" else table, command).trigger()
    assert [str(e) for e in errors] == ["image"]
    window.activateWindow()
    field.setFocus()
    QApplication.processEvents()

    QTest.keyClick(field, *(
        (Qt.Key_A, Qt.ControlModifier) if keys == "select all"
        else (Qt.Key_I, Qt.ControlModifier | Qt.ShiftModifier)
    ))

    (trace,) = field.section.contours["prior"]
    assert trace in field.section.selected_traces
    assert trace in field.section_layer.traces_in_view
