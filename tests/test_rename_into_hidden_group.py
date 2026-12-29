"""A trace that a new name puts in a hidden group is deselected.

The field stopped drawing it but kept it selected, so the next arrow key moved
a trace nobody could see and Save kept the move. Toggle show all still draws
it, so there it stays selected.

Driven against a real `MainWindow` over a writable copy of a real series, with
the real commands and keys, Save and reopen, with the local store off and on.
"""
import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QApplication, QDialog

from tests.test_find_shown_traces import (  # noqa: F401  (fixtures)
    _hide_group,
    _list,
    _reopened,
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
