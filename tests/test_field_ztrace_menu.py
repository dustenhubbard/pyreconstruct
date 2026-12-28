"""Every command in the field's Ztrace menu acts on the z-traces selected in
the field, as it does on the rows selected in the Z-trace List.

The field selects z-trace points, one entry per point. The commands work on
z-trace names, which is what the list gives them. Each command here gets each
selected z-trace once, in the order it was selected, however many of its
points are selected. A z-trace gone from the series by then, or replaced by a
new one of its name, is left out, and one the command takes out of the series
is no longer selected.

Driven against a real `MainWindow` over a writable copy of the fixture
series: pointer clicks on z-trace points make the selection, the menu's own
actions run the commands, and the same actions in the Z-trace List's menu are
what they are compared with.
"""
import copy
import json
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Trace, Ztrace

from conftest import menu_action, menu_leaf_paths
from tests.test_hidden_flag_cached_section import _click, _key

pytestmark = pytest.mark.gui

# selected before ALPHA, so the selection's order is not the list's
BETA, ALPHA = "field_menu_beta", "field_menu_alpha"
GROUP, OTHER_GROUP = "field_menu_group", "field_menu_other_group"
COLOR = (0, 0, 255)
# the points on the section shown, by z-trace
POINTS = {BETA: [(2, 7), (4, 7)], ALPHA: [(3, 4), (5, 4), (7, 4)]}
TRACE = "field_menu_trace"

# the points clicked, as (z-trace, which of its points) in the order clicked
SELECTIONS = {
    "one point": [(BETA, 0)],
    "several points": [(ALPHA, 2), (ALPHA, 0), (ALPHA, 1)],
    "two z-traces": [(BETA, 1), (ALPHA, 0), (BETA, 0), (ALPHA, 2)],
}

# the menu row, the dialog answer, whether it records a step
ATTRIBUTES = "Edit z-trace attributes..."
SMOOTH = "Smooth"
ADD_3D, REMOVE_3D = "3D > Add to scene", "3D > Remove from scene"
ADD_GROUP = "Group > Add to group..."
REMOVE_GROUP = "Group > Remove from group..."
REMOVE_GROUPS = "Group > Remove from all groups"
ALIGNMENT = "Edit alignment..."
DELETE = "Delete z-traces"
STEPS = [
    ATTRIBUTES, "recolor", SMOOTH, "smooth in place", ADD_GROUP, REMOVE_GROUP,
    REMOVE_GROUPS, ALIGNMENT, DELETE,
]
ROWS = {"recolor": ATTRIBUTES, "smooth in place": SMOOTH}


@pytest.fixture
def notices(monkeypatch):
    """What the commands say instead of acting."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    shown = []
    monkeypatch.setattr(field_widget_2_trace, "notify",
                        lambda message, *a, **k: shown.append(message))
    return shown


@pytest.fixture
def errors(main_window, monkeypatch):
    """What a command raised. The window's own hook opens an error box, which
    nothing here would close."""
    raised = []
    monkeypatch.setattr(sys, "excepthook",
                        lambda kind, value, tb: raised.append(repr(value)))
    return raised


@pytest.fixture
def field_window(main_window, main_window_dialogs, local_series_settings,
                 notices, errors, monkeypatch):
    """The window on a section with BETA and ALPHA, their points on the
    screen, nothing selected. No command may raise."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    window = main_window
    settings = local_series_settings(window)
    settings.setOption("show_ztraces", True)
    field, series = window.field, window.series
    n = field.section.n
    after = [s for s in sorted(series.sections) if s != n][:2]
    for name, points in POINTS.items():
        series.ztraces[name] = Ztrace(
            name, COLOR,
            [(float(x), float(y), n) for x, y in points]
            + [(9.0, 1.0 + i, s) for i, s in enumerate(after)])
        series.ztrace_groups.add(GROUP, name)
        series.ztrace_groups.add(OTHER_GROUP, name)
    trace = Trace(TRACE, (255, 0, 0), True)
    trace.points = [(2, 1), (3, 1), (3, 2), (2, 2)]
    field.section.addTrace(trace, log_event=False)
    field.section.deselectAllTraces()
    field.saveState()
    monkeypatch.setattr(field_widget_2_trace.ObjectGroupDialog, "exec",
                        lambda self: (GROUP + "_new" if window.adds else GROUP, True))
    window.adds = False

    window.activateWindow()
    window.mouse_palette.activateModeButton("Pointer")
    field.setFocus()
    QApplication.processEvents()
    x, y = field.section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()
    window.saveAllData()
    yield window
    assert errors == []


def _select(window, clicks):
    """Click the points in the field; nothing else is selected."""
    field = window.field
    field.section.deselectAllTraces()
    for name, i in clicks:
        _click(field, POINTS[name][i])
    assert [(z.name, i) for z, i in field.section.selected_ztraces] == clicks
    assert field.section.selected_traces == []


def _names(clicks):
    return list(dict.fromkeys(name for name, _ in clicks))


def _answer(window, dialogs, command, names):
    """Script the dialog the command opens."""
    window.adds = command == ADD_GROUP
    answer = {
        ATTRIBUTES: (names[0] + "_renamed", (9, 8, 7)),
        "recolor": (names[0], (9, 8, 7)),
        SMOOTH: (3, [("Create new ztrace", True)]),
        "smooth in place": (3, [("Create new ztrace", False)]),
        ALIGNMENT: (_alignment(window),),
    }.get(command)
    dialogs.responses[:] = [(answer, True)] if answer else []


def _alignment(window):
    return sorted(window.field.section.tforms)[0]


def _from_field(window, command):
    """Trigger the command in the field's Ztrace menu, as it is when the
    right-click menu opens."""
    window.checkActions()
    assert window.ztracemenu.isEnabled()
    action = menu_action(window.ztracemenu, ROWS.get(command, command))
    assert action.isEnabled()
    action.trigger()
    QApplication.processEvents()


def _table(window):
    if not window.field.table_manager.tables["ztrace"]:
        window.field.openList("ztrace")
        QApplication.processEvents()
        window.activateWindow()
        window.field.setFocus()
        QApplication.processEvents()
    return window.field.table_manager.tables["ztrace"][-1]


def _from_list(window, command, names):
    """The same command on the same z-traces from the Z-trace List."""
    table = _table(window)
    table.table.clearSelection()
    for r in range(table.table.rowCount()):
        if table.table.item(r, 0).text() in names:
            for c in range(table.table.columnCount()):
                table.table.item(r, c).setSelected(True)
    assert sorted(table.getSelected()) == sorted(names)
    # offscreen the list cannot take the focus a right-click gives it
    with pytest.MonkeyPatch.context() as focus:
        focus.setattr(window.field.table_manager, "hasFocus", lambda: table)
        menu_action(table.context_menu, ROWS.get(command, command)).trigger()
    QApplication.processEvents()


def _state(window):
    """What the commands can change in the series."""
    series = window.series
    return copy.deepcopy({
        "ztraces": {n: (z.name, tuple(z.color), [tuple(p) for p in z.points])
                    for n, z in series.ztraces.items()},
        "groups": series.ztrace_groups.getGroupDict(),
        "attrs": series.ztrace_attrs,
        "objects": sorted(series.obj_attrs, key=str),
    })


def _log(window, start=0):
    return sorted(((log.obj_name, log.event)
                   for log in window.series.log_set.all_logs[start:]), key=str)


def _rows(window):
    """The Z-trace List's rows, every column. A cell is compared by its
    comma-separated parts: the Groups column has them in no fixed order."""
    table = _table(window).table
    return [tuple(sorted(table.item(r, c).text().split(", "))
                  for c in range(table.columnCount()))
            for r in range(table.rowCount())]


def _in_scene(viewer):
    return sorted((o.name, o.type) for o in viewer.plt.objs.values())


def _reopened(window):
    """Save, close and open the series again."""
    assert window.saveToJser(notify=False) != "cancel"
    jser_fp = window.series.jser_fp
    window.openSeries(jser_fp=jser_fp, query_prev=False)
    QApplication.processEvents()
    return window.series


def test_every_row_of_the_menu_is_covered(field_window):
    """A command added to the menu has to be added here."""
    rows = {ROWS.get(c, c) for c in STEPS} | {ADD_3D, REMOVE_3D}
    assert set(menu_leaf_paths(field_window.ztracemenu)) == rows


@pytest.mark.parametrize("selection", SELECTIONS)
@pytest.mark.parametrize("command", STEPS)
def test_a_field_command_does_what_the_list_command_does(
        field_window, main_window_dialogs, notices, command, selection):
    """Run from the list, undone, then run from the field: the series, the
    history, the list and the undo steps come out the same, and Undo and
    Redo go back and forth between the same two states."""
    window, clicks = field_window, SELECTIONS[selection]
    names = _names(clicks)
    states = window.field.series_states
    _table(window)
    before, rows_before = _state(window), _rows(window)

    logged, steps = len(window.series.log_set.all_logs), len(states.undos)
    _answer(window, main_window_dialogs, command, names)
    _from_list(window, command, names)
    wanted, wanted_rows = _state(window), _rows(window)
    wanted_log = _log(window, logged)
    wanted_steps = len(states.undos) - steps
    wanted_notices = list(notices)
    refused = command in (ATTRIBUTES, "recolor") and len(names) > 1
    assert bool(wanted_notices) == refused and wanted_steps == (not refused)
    if not refused:
        assert wanted != before
        window.undo()
        assert (_state(window), _rows(window)) == (before, rows_before)
    notices.clear()

    _select(window, clicks)
    logged, steps = len(window.series.log_set.all_logs), len(states.undos)
    _answer(window, main_window_dialogs, command, names)
    _from_field(window, command)
    assert notices == wanted_notices
    assert _state(window) == wanted
    assert _log(window, logged) == wanted_log
    assert _rows(window) == wanted_rows
    assert len(states.undos) - steps == wanted_steps
    if refused:
        return

    # the points stay selected while the z-trace is in the series
    kept = [] if command == DELETE else [
        (window.series.ztraces[
            name + "_renamed" if command == ATTRIBUTES else name], i)
        for name, i in clicks]
    assert window.field.section.selected_ztraces == kept
    assert window.ztracemenu.isEnabled() == bool(kept)

    window.undo()
    assert (_state(window), _rows(window)) == (before, rows_before)
    window.undo(redo=True)
    assert (_state(window), _rows(window)) == (wanted, wanted_rows)


def test_the_commands_get_the_names_in_the_order_selected(
        field_window, monkeypatch):
    window = field_window
    given = []
    monkeypatch.setattr(window, "addTo3D",
                        lambda names, ztraces=False: given.append(names))
    _select(window, SELECTIONS["two z-traces"])
    _from_field(window, ADD_3D)
    assert given == [[BETA, ALPHA]]


@pytest.mark.parametrize("selection", SELECTIONS)
def test_a_field_selection_goes_in_and_out_of_the_scene(
        field_window, monkeypatch, selection):
    """With the 3D window open, Add to scene builds each selected z-trace
    once and Remove from scene takes them out again."""
    from tests.test_held_copy_object_commands import _scene

    window, clicks = field_window, SELECTIONS[selection]
    viewer, _, errors = _scene(window, monkeypatch)
    _select(window, clicks)
    before = _state(window)

    _from_field(window, ADD_3D)
    assert errors == []
    assert _in_scene(viewer) == sorted((name, "ztrace") for name in _names(clicks))
    assert len(viewer.undo_states) == 1

    _from_field(window, REMOVE_3D)
    assert _in_scene(viewer) == []
    assert len(viewer.undo_states) == 2
    assert _state(window) == before
    assert [(z.name, i) for z, i in window.field.section.selected_ztraces] == clicks


@pytest.mark.parametrize("command", [ADD_GROUP, REMOVE_GROUP, REMOVE_GROUPS])
def test_a_group_change_from_the_field_is_saved(
        field_window, main_window_dialogs, command):
    window, clicks = field_window, SELECTIONS["two z-traces"]
    _select(window, clicks)
    _answer(window, main_window_dialogs, command, _names(clicks))
    _from_field(window, command)
    both = sorted([ALPHA, BETA])
    wanted = {
        ADD_GROUP: {GROUP: both, GROUP + "_new": both, OTHER_GROUP: both},
        REMOVE_GROUP: {OTHER_GROUP: both},
        REMOVE_GROUPS: {},
    }[command]

    reopened = _reopened(window)
    groups = reopened.ztrace_groups.getGroupDict()
    assert {g: m for g, m in groups.items() if g.startswith(GROUP) or g == OTHER_GROUP} == wanted
    with open(reopened.jser_fp, "rb") as f:
        saved = json.loads(f.read())["series"]["ztrace_groups"]
    assert saved == groups
    logged = {log.obj_name for log in reopened.getFullHistory().all_logs
              if "group" in log.event}
    assert {ALPHA, BETA} <= logged


@pytest.fixture
def sent_to_scene(field_window, monkeypatch):
    """The names given to the 3D window, by either 3D command."""
    sent = []
    monkeypatch.setattr(field_window, "addTo3D",
                        lambda names, ztraces=False: sent.append(names))
    monkeypatch.setattr(field_window, "removeFrom3D",
                        lambda obj_names, ztraces=None: sent.append(ztraces))
    return sent


@pytest.mark.parametrize("command", STEPS + [ADD_3D, REMOVE_3D])
def test_a_command_on_ztraces_that_are_gone_does_nothing(
        field_window, main_window_dialogs, sent_to_scene, command):
    window = field_window
    states = window.field.series_states
    _select(window, SELECTIONS["several points"])
    window.series.deleteZtraces([ALPHA])
    before, logged, steps = _state(window), _log(window), len(states.undos)

    _from_field(window, command)
    assert (_state(window), _log(window), len(states.undos)) == (before, logged, steps)
    assert sent_to_scene == [] and main_window_dialogs.dialogs == []


@pytest.mark.parametrize("command", STEPS + [ADD_3D, REMOVE_3D])
def test_a_command_leaves_out_a_ztrace_that_is_gone(
        field_window, main_window_dialogs, sent_to_scene, command):
    """BETA and ALPHA selected, BETA gone: the command acts on ALPHA."""
    window = field_window
    states = window.field.series_states
    _select(window, SELECTIONS["two z-traces"])
    window.series.deleteZtraces([BETA])
    _answer(window, main_window_dialogs, command, [ALPHA])
    before, logged, steps = _state(window), len(window.series.log_set.all_logs), len(states.undos)

    _from_field(window, command)
    if command in (ADD_3D, REMOVE_3D):
        assert sent_to_scene == [[ALPHA]]
        assert _state(window) == before
        return
    assert len(states.undos) == steps + 1
    assert _state(window) != before
    # its history keeps the name
    assert BETA not in str({k: v for k, v in _state(window).items() if k != "objects"})
    assert ALPHA in {name for name, _ in _log(window, logged)}
    assert BETA not in {name for name, _ in _log(window, logged)}


def _draw_over(window, name):
    """Draw a new z-trace under a name in use, which replaces the z-trace of
    that name in the series."""
    field = window.field
    field.tracing_trace.name = name
    window.mouse_palette.activateModeButton("Ztool")
    for point in [(6, 6), (7, 6)]:
        _click(field, point)
    QTest.mouseClick(field, Qt.RightButton, Qt.NoModifier,
                     field.section_layer.pointToPix((7, 6), qpoint=True))
    window.mouse_palette.activateModeButton("Pointer")
    QApplication.processEvents()
    return window.series.ztraces[name]


@pytest.mark.parametrize("selection", ["one point", "two z-traces"])
@pytest.mark.parametrize("command", [DELETE, ADD_GROUP])
def test_a_command_spares_a_ztrace_drawn_over_the_selected_one(
        field_window, main_window_dialogs, command, selection):
    """BETA's old points are still selected after a new BETA is drawn. A
    command leaves the new one alone, acts on ALPHA if that is selected too,
    and then deselects the old points."""
    window, clicks = field_window, SELECTIONS[selection]
    series, section = window.series, window.field.section
    _select(window, clicks)
    old = series.ztraces[BETA]
    new = _draw_over(window, BETA)
    assert new is not old and len(new.points) == 2
    assert [(z.name, i) for z, i in section.selected_ztraces] == clicks
    _answer(window, main_window_dialogs, command, [ALPHA])
    before, steps = _state(window), len(window.field.series_states.undos)

    _from_field(window, command)
    assert series.ztraces[BETA] is new
    if selection == "one point":
        assert _state(window) == before
        assert len(window.field.series_states.undos) == steps
        return
    groups = series.ztrace_groups.getGroupDict()
    if command == DELETE:
        assert ALPHA not in series.ztraces
        assert section.selected_ztraces == []
    else:
        assert groups[GROUP + "_new"] == [ALPHA]
        assert section.selected_ztraces == [
            (series.ztraces[name], i) for name, i in clicks if name == ALPHA]


@pytest.mark.parametrize("change", ["renamed", "undone"])
def test_a_command_follows_a_rename_and_an_undo(
        field_window, main_window_dialogs, change):
    """A selected z-trace renamed from the list is found under its new name.
    An undo of that rename clears the selection, so a command does nothing."""
    window = field_window
    _select(window, SELECTIONS["one point"])
    _answer(window, main_window_dialogs, ATTRIBUTES, [BETA])
    _from_list(window, ATTRIBUTES, [BETA])
    renamed = BETA + "_renamed"
    if change == "renamed":
        _from_field(window, DELETE)
        assert renamed not in window.series.ztraces
        return
    window.undo()
    assert window.field.section.selected_ztraces == []
    before = _state(window)
    window.field.deleteZtrace()
    assert _state(window) == before and BETA in window.series.ztraces


@pytest.mark.parametrize("route", ["field", "list", "list, a page away"])
def test_a_deleted_ztrace_does_not_stay_selected(field_window, route):
    """Neither route leaves the deleted z-trace's points selected, on the
    section shown or on the one the field keeps for paging back, so the next
    arrow key moves only what is still there, and saves."""
    window = field_window
    n = window.field.section.n
    _select(window, SELECTIONS["two z-traces"])
    if route == "field":
        # only BETA is deleted
        for i in (0, 2):
            _click(window.field, POINTS[ALPHA][i])
        _from_field(window, DELETE)
        assert window.field.section.selected_ztraces == []
        _click(window.field, POINTS[ALPHA][0])
    else:
        if route != "list":
            _table(window)
            _key(Qt.Key_PageUp)
            assert window.field.section.n != n and window.field.b_section.n == n
        _from_list(window, DELETE, [BETA])
        if route != "list":
            window.activateWindow()
            window.field.setFocus()
            _key(Qt.Key_PageDown)
        assert window.field.section.n == n
    selected = window.field.section.selected_ztraces
    assert {z.name for z, _ in selected} == {ALPHA}

    window.activateWindow()
    window.field.setFocus()
    _key(Qt.Key_Right)
    assert window.series.ztraces[ALPHA].points[0][0] == pytest.approx(3.1)
    assert BETA not in _reopened(window).ztraces


def test_a_trace_and_a_ztrace_selected_together(
        field_window, main_window_dialogs):
    """Both menus are on, and a z-trace command leaves the trace alone."""
    window = field_window
    field = window.field
    _select(window, SELECTIONS["one point"])
    _click(field, (2, 1))
    assert [t.name for t in field.section.selected_traces] == [TRACE]
    window.checkActions()
    assert window.tracemenu.isEnabled() and window.ztracemenu.isEnabled()

    _from_field(window, DELETE)
    assert BETA not in window.series.ztraces
    assert [t.name for t in field.section.selected_traces] == [TRACE]
    assert TRACE in field.section.contours
    assert window.tracemenu.isEnabled() and not window.ztracemenu.isEnabled()
