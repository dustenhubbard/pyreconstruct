"""Find selects only the traces the field shows.

Find moves the view to a trace and selects it. It left out a trace hidden on
its own, but not one in a hidden group, so the next arrow key moved a trace
nobody could see and Save kept the move. Toggle show all draws both, but Find
still selects only the one in a hidden group, as before.

Driven against a real `MainWindow` over a writable copy of a real series, with
each command that finds a trace, the real keys, Save and reopen, with the
local store off and on. Three squares are added to the section shown: `prior`
at x = 2, `target` at x = 5, hidden on its own, and `other` at x = 8.
"""
import itertools

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

from PyReconstruct.modules.datatypes import Transform, Ztrace, store_save
from tests.test_focus_entry_hidden_trace import (
    _click,
    _disk_min_xs,
    _key,
    _min_xs,
    _show_all_setup,
)
from tests.test_trace_import_rollback_gui import store  # noqa: F401  (fixture)

pytestmark = pytest.mark.gui

NAMES = ("prior", "target", "other")
START = {"prior": [2], "target": [5], "other": [8]}


@pytest.fixture
def roi_mode(monkeypatch):
    """ROI mode is hidden unless PYRECON_ROI_MODE=1; set before the window."""
    monkeypatch.setenv("PYRECON_ROI_MODE", "1")


@pytest.fixture
def window(store, roi_mode, main_window, local_series_settings):  # noqa: F811
    """`store` comes first: it decides how the series is opened."""
    assert (store_save.heldStore(main_window.series) is not None) == (store == "store on")
    series = local_series_settings(main_window)
    _show_all_setup(main_window, series)
    return main_window


# --- the commands -------------------------------------------------------------

def _row(widget, name):
    """Select the one row of the list with this name (its first column)."""
    model = widget.table.model()
    (row,) = [r for r in range(model.rowCount())
              if model.data(model.index(r, 0)) == name]
    widget.table.selectionModel().select(
        model.index(row, 0),
        QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows,
    )
    return model.index(row, 0)


def _list(window, kind):
    manager = window.field.table_manager
    manager.newTable(kind, *([window.field.section] if kind == "trace" else []))
    return manager.tables[kind][-1]


def _trace_list_menu(window, name, monkeypatch):
    table = _list(window, "trace")
    _row(table, name)
    table.findinfield_act.trigger()


def _trace_list_double_click(window, name, monkeypatch):
    table = _list(window, "trace")
    index = _row(table, name)
    table.table.scrollTo(index)
    QTest.mouseDClick(
        table.table.viewport(), Qt.LeftButton, Qt.NoModifier,
        table.table.visualRect(index).center(),
    )


def _object_list(action):
    def find(window, name, monkeypatch):
        table = _list(window, "object")
        _row(table, name)
        getattr(table, action).trigger()
    return find


def _menu(action):
    """A menu command that asks for the name."""
    def find(window, name, monkeypatch):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (name, True))
        getattr(window, action).trigger()
    return find


def _malformed_contour(window, name, monkeypatch):
    """A double-click in the list of contours that could not be smoothed."""
    window.field.focusMalformedContour(window.field.section.n, name, 0)


COMMANDS = {
    "trace list": _trace_list_menu,
    "trace list double-click": _trace_list_double_click,
    "object list first": _object_list("findfirst_act"),
    "object list last": _object_list("findlast_act"),
    "find contour": _menu("findcontour_act"),
    "find first object contour": _menu("findobjectfirst_act"),
    "malformed contour": _malformed_contour,
}


@pytest.fixture(params=list(COMMANDS))
def find(request, window, monkeypatch):
    def run(name):
        COMMANDS[request.param](window, name, monkeypatch)
        QApplication.processEvents()
    return run


@pytest.fixture(params=["findTrace", "findContour"])
def method(request, window):
    """The two methods the commands end in."""
    return lambda name: getattr(window.field, request.param)(name)


# --- what is shown ------------------------------------------------------------

def _hide_group(window, group, *names):
    """Hide a group with these objects, as the Groups menu does."""
    series = window.series
    for name in names:
        series.object_groups.add(group=group, obj=name)
    series.groups_visibility[group] = True
    window.createMenuBar()
    getattr(window, f"{group}_viz_act").trigger()
    assert series.groups_visibility[group] is False


def _hidden_group(window):
    _hide_group(window, "masked", "other")


def _one_of_two_groups_hidden(window):
    window.series.object_groups.add(group="open", obj="other")
    window.series.groups_visibility["open"] = True
    _hidden_group(window)


def _drawn_after_the_group_was_hidden(window):
    """A new trace is not on the list made when the section loaded."""
    section = window.field.section
    trace = section.contours["other"][0].copy()
    section.removeTrace(section.contours["other"][0], log_event=False)
    _hidden_group(window)
    section.addTrace(trace, log_event=False)
    window.field.saveState()
    window.field.generateView()
    assert trace not in section.traces_group_hide


def _hidden_itself(window):
    window.field.section.contours["other"][0].setHidden(True)
    window.field.generateView()


NOT_SHOWN = [_hidden_group, _one_of_two_groups_hidden,
             _drawn_after_the_group_was_hidden, _hidden_itself]


def _name(state):
    return state.__name__.strip("_").replace("_", " ")


def _away(window):
    """Move the view off the three squares."""
    window.series.window = [100, 100, 10, 10]
    window.field.generateView()


def _in_view(window, name):
    section = window.field.section
    x0, y0, x1, y1 = section.contours[name][0].getBounds(section.tform)
    x, y, w, h = window.series.window
    return x <= x0 and y <= y0 and x1 <= x + w and y1 <= y + h


def _selected(window):
    return sorted(t.name for t in window.field.section.selected_traces)


def _reopened(window, n):
    """Save, open the series again, and read the squares from the file and
    from the section."""
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    disk = _disk_min_xs(window.series.jser_fp, n, NAMES)
    assert disk == _min_xs(window.series.loadSection(n), NAMES)
    return disk


# --- each command, then the keys, Save and reopen -----------------------------

def _find_other(window, find, state, show_all=False):
    """Hide `other` this way, look elsewhere, and find it."""
    state(window)
    if show_all:
        _key(window, Qt.Key_A)
    assert window.field.show_all_traces == show_all
    _away(window)
    find("other")
    assert _in_view(window, "other")
    return _selected(window)


@pytest.mark.parametrize(
    "state, show_all",
    [(_hidden_group, False), (_hidden_itself, False), (_hidden_itself, True)],
    ids=["hidden group", "hidden itself", "hidden itself, show all"],
)
def test_the_keys_after_find_leave_a_trace_it_does_not_select_alone(
    window, find, state, show_all
):
    field = window.field
    n = field.section.n

    selected = _find_other(window, find, state, show_all)

    _key(window, Qt.Key_Right)
    moved = _min_xs(field.section, NAMES)
    window.copy_act.trigger()
    copied = [t.name for t in field.clipboard or []]
    _key(window, Qt.Key_Backspace)
    left = _min_xs(field.section, NAMES)
    assert (selected, moved, copied, left) == ([], START, [], START)
    assert _reopened(window, n) == START


def test_under_show_all_find_selects_a_trace_in_a_hidden_group(window, find):
    n = window.field.section.n

    assert _find_other(window, find, _hidden_group, show_all=True) == ["other"]

    _key(window, Qt.Key_Right)
    assert _reopened(window, n) == {**START, "other": [8.1]}


def test_a_shown_trace_is_found_selected_and_moved(window, find):
    n = window.field.section.n
    _click(window, 8)
    _away(window)

    find("prior")

    assert _in_view(window, "prior")
    assert _selected(window) == ["prior"]
    _key(window, Qt.Key_Right)
    assert _reopened(window, n) == {**START, "prior": [2.1]}


def test_find_first_object_contour_from_another_section(window, monkeypatch):
    field = window.field
    n = field.section.n
    _hidden_group(window)
    window.changeSection(next(s for s in sorted(window.series.sections) if s != n))

    COMMANDS["find first object contour"](window, "other", monkeypatch)

    assert field.section.n == n and _in_view(window, "other")
    assert _selected(window) == []


# --- the rule, in both methods ------------------------------------------------

@pytest.mark.parametrize("state", NOT_SHOWN, ids=_name)
def test_find_deselects_what_was_selected_and_selects_nothing(window, method, state):
    state(window)
    _click(window, 2)
    assert _selected(window) == ["prior"]

    method("other")

    assert _selected(window) == []


@pytest.mark.parametrize("state", NOT_SHOWN, ids=_name)
def test_ending_show_all_deselects_what_find_selected(window, method, state):
    """The same as after a click on the trace, which also selects one hidden
    by itself."""
    state(window)
    _key(window, Qt.Key_A)
    _click(window, 8)
    clicked = _selected(window)
    _key(window, Qt.Key_A)
    after_click = _selected(window)
    _key(window, Qt.Key_A)

    method("other")

    assert clicked == ["other"]
    assert _selected(window) == ([] if state is _hidden_itself else ["other"])
    _key(window, Qt.Key_A)
    assert _selected(window) == after_click == []


def _shown(window):
    """Leave `other` as it is."""


@pytest.mark.parametrize("state", [_shown, *NOT_SHOWN], ids=_name)
@pytest.mark.parametrize(
    "command, view",
    [("findTrace", [7.5, 2.5, 2, 2]), ("findContour", [6.775, 1.85, 3.45, 6.3])],
)
def test_find_selects_no_more_than_it_did_and_the_view_is_the_same(
    window, monkeypatch, command, view, state
):
    """Before, Find selected every trace not hidden by itself, and none under
    Toggle hide all. `other` gets a second trace, 3 above, hidden by itself."""
    field = window.field
    section = field.section
    section.tforms[window.series.alignment] = Transform([1, 0, 0, 0, 1, 0])
    state(window)
    second = section.contours["other"][0].copy()
    second.points = [(x, y + 3) for x, y in second.points]
    second.hidden = True
    section.addTrace(second, log_event=False)
    traces = section.contours["other"].getTraces()
    monkeypatch.setattr(field, "generateView", lambda *a, **k: None)

    for show_all, hide_all in itertools.product([False, True], repeat=2):
        field.show_all_traces, field.hide_trace_layer = show_all, hide_all

        getattr(field, command)("other")

        before = [] if hide_all else [t for t in traces if not t.hidden]
        drawn = show_all or state is _shown
        selected = [id(t) for t in section.selected_traces]
        assert set(selected) <= {id(t) for t in before}
        assert selected == ([id(t) for t in before] if drawn else [])
        assert window.series.window == pytest.approx(view)


def test_with_hide_all_on_find_selects_nothing(window, method):
    _click(window, 2)
    _key(window, Qt.Key_H)
    assert window.field.hide_trace_layer

    method("prior")

    assert _selected(window) == []


def test_find_selects_a_locked_trace_unless_its_group_is_hidden(window, method):
    window.series.setAttr("other", "locked", True)
    method("other")
    assert _selected(window) == ["other"]

    _hidden_group(window)
    method("other")

    assert _selected(window) == []


def test_find_does_nothing_for_a_trace_outside_the_roi_box(window, method):
    """The box is around `prior` and `target`, with Toggle show all on."""
    from test_roi_box import _turn_on

    field = window.field
    _turn_on(window, QApplication.instance(), (6, 4), field.section.tform.map(4, 3.5))
    _key(window, Qt.Key_A)
    method("prior")
    view = list(window.series.window)

    method("other")

    assert _selected(window) == ["prior"]
    assert list(window.series.window) == view
    method("target")  # in the box, but hidden by itself
    assert _selected(window) == []
    assert _in_view(window, "target") and list(window.series.window) != view


def test_find_keeps_the_selected_z_trace_points(window, method):
    field = window.field
    section = field.section
    ztrace = Ztrace("z", (0, 255, 0), [(3, 6, section.n), (4, 6, section.n)])
    window.series.ztraces["z"] = ztrace
    _hidden_group(window)
    section.selected_ztraces = [(ztrace, 0)]

    method("other")

    assert _selected(window) == []
    assert section.selected_ztraces == [(ztrace, 0)]

