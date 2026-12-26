"""Select all traces selects what the field shows.

It took every trace on the section, a hidden one and one in a hidden group
too, so the next arrow key moved a trace nobody could see and Save kept the
move. It now follows the rule the field draws by, as Invert selection does:
hidden traces are left out unless Toggle show all is on.

Driven against a real `MainWindow` over a writable copy of a real series, with
the real Select all shortcut and arrow keys, Undo, Redo, Save and reopen.
Three squares are added to the section shown: `prior` at x = 2, `target` at
x = 5, hidden on its own, and `other` at x = 8, which a test can put in a
hidden group.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Ztrace
from tests.test_focus_entry_hidden_trace import (
    _click,
    _disk_min_xs,
    _key,
    _min_xs,
    _show_all_setup,
)

pytestmark = pytest.mark.gui

NAMES = ("prior", "target", "other")
GROUP = "masked"
START = {"prior": [2], "target": [5], "other": [8]}


@pytest.fixture
def roi_mode(monkeypatch):
    """ROI mode is hidden unless PYRECON_ROI_MODE=1; set before the window."""
    monkeypatch.setenv("PYRECON_ROI_MODE", "1")


@pytest.fixture
def window(main_window, local_series_settings):
    """The three squares on the section shown, `target` hidden, no group."""
    series = local_series_settings(main_window)
    _show_all_setup(main_window, series)
    for trace in main_window.field.section.tracesAsList():
        series.setAttr(trace.name, "locked", False)
    return main_window


def _hide_group(window, *names):
    """Hide a group with these objects, as the Groups menu does."""
    series = window.series
    for name in names:
        series.object_groups.add(group=GROUP, obj=name)
    series.groups_visibility[GROUP] = True
    window.createMenuBar()
    getattr(window, f"{GROUP}_viz_act").trigger()
    assert series.groups_visibility[GROUP] is False


def _press(window, action):
    """Press an action's own shortcut over the field."""
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    QTest.keySequence(window, QKeySequence(window.series.getOption(action)))
    QTest.keyRelease(window, Qt.Key_Shift)
    QApplication.processEvents()


def _selected(window):
    """Which of the three squares are selected, sorted."""
    return sorted(
        t.name for t in window.field.section.selected_traces if t.name in NAMES
    )


def _ids(traces):
    return {id(t) for t in traces}


def _list_xs(table):
    """Each square's Centroid-x in the trace list."""
    model = table.table.model()
    heads = [
        model.headerData(c, Qt.Horizontal) for c in range(model.columnCount())
    ]
    name, x = heads.index("Name"), heads.index("Centroid-x")
    rows = [
        (model.data(model.index(r, name)), model.data(model.index(r, x)))
        for r in range(model.rowCount())
    ]
    return {n: float(v) for n, v in rows if n in NAMES}


# --- the task: select all, nudge, undo, redo, save, reopen --------------------

@pytest.mark.parametrize("shown_by", ["normal", "show all"])
def test_an_arrow_key_after_select_all_moves_only_what_is_shown(window, shown_by):
    """`target` is hidden on its own and `other` through its group."""
    field, series = window.field, window.series
    n = field.section.n
    _hide_group(window, "other")
    series.setOption(
        "trace_columns", [(c, True) for c, _ in series.getOption("trace_columns")]
    )
    field.table_manager.newTable("trace", field.section)
    (table,) = field.table_manager.tables["trace"]
    listed = _list_xs(table)
    assert set(listed) == set(NAMES)
    if shown_by == "show all":
        _key(window, Qt.Key_A)
        assert field.show_all_traces
    moving = NAMES if shown_by == "show all" else ("prior",)
    assert _min_xs(field.section, NAMES) == START

    _press(window, "selectall_act")

    assert _selected(window) == sorted(moving)
    _key(window, Qt.Key_Right)

    moved = {x: [START[x][0] + (0.1 if x in moving else 0)] for x in NAMES}
    assert _min_xs(field.section, NAMES) == moved
    tform = field.section.tform.getList()
    now = _list_xs(table)
    assert {x for x in NAMES if now[x] != listed[x]} == set(moving)

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _min_xs(field.section, NAMES) == START
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _min_xs(field.section, NAMES) == moved
    assert field.section.tform.getList() == tform

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=series.jser_fp, query_prev=False)
    QApplication.processEvents()
    # with the local store on, the series file is written when it closes
    assert _disk_min_xs(window.series.jser_fp, n, NAMES) == moved
    section = window.series.loadSection(n)
    assert _min_xs(section, NAMES) == moved
    assert [section.contours[x][0].hidden for x in NAMES] == [False, True, False]


# --- the same rule as Invert selection ----------------------------------------

def _normal(window):
    pass


def _hidden_group(window):
    _hide_group(window, "other")


def _group_trace_redrawn_by_redo(window):
    """A trace redo brings back is a new object, unknown to the list of hidden
    group traces made when the section loaded."""
    field = window.field
    field.section.selected_traces = [field.section.contours["other"][0]]
    _key(window, Qt.Key_Right)
    _hide_group(window, "other")
    window.undo_act.trigger()
    window.redo_act.trigger()
    QApplication.processEvents()


def _show_all(window):
    _hide_group(window, "other")
    _key(window, Qt.Key_A)


def _roi_box(window):
    """Around `prior` and `target`; `other` is outside it."""
    from test_roi_box import _turn_on

    tform = window.field.section.tform
    _turn_on(window, QApplication.instance(), (6, 4), tform.map(4, 3.5))
    window.mouse_palette.activateModeButton("Pointer")
    assert window.field.roiBox()


def _roi_box_show_all(window):
    _roi_box(window)
    _key(window, Qt.Key_A)


def _focus_mode(window):
    """Focus mode draws the other objects too, in one color."""
    _click(window, 2)
    _key(window, Qt.Key_X)
    assert window.field.focus_mode == "prior"


@pytest.mark.parametrize("state, expected", [
    (_normal, ["other", "prior"]),
    (_hidden_group, ["prior"]),
    (_group_trace_redrawn_by_redo, ["prior"]),
    (_show_all, ["other", "prior", "target"]),
    (_roi_box, ["prior"]),
    (_roi_box_show_all, ["prior", "target"]),
    (_focus_mode, ["other", "prior"]),
], ids=["normal", "hidden group", "redo", "show all", "roi box",
        "roi box show all", "focus mode"])
def test_select_all_and_invert_selection_agree_on_what_is_shown(
    roi_mode, window, state, expected
):
    field = window.field
    state(window)
    field.deselectAllTraces()
    _press(window, "invertselection_act")
    inverted = _ids(field.section.selected_traces)

    _press(window, "selectall_act")

    assert _selected(window) == expected
    assert _ids(field.section.selected_traces) == inverted
    drawn = [t for t in field.drawnTraces(field.section.tracesAsList())
             if field.inRoiBox(t)]
    assert _ids(drawn) == inverted


def test_select_all_replaces_a_hidden_trace_selected_before(window):
    """Select all starts over: a hidden trace still selected goes too."""
    field = window.field
    field.section.selected_traces = [field.section.contours["target"][0]]

    _press(window, "selectall_act")

    assert _selected(window) == ["other", "prior"]


def test_with_nothing_shown_select_all_selects_nothing(window):
    field = window.field
    for trace in field.section.tracesAsList():
        trace.hidden = True
    field.generateView()

    _press(window, "selectall_act")

    assert field.section.selected_traces == []


# --- what stays as it was -----------------------------------------------------

def test_ending_show_all_after_select_all_keeps_what_is_shown(window):
    field = window.field
    _show_all(window)
    _press(window, "selectall_act")
    assert _ids(field.section.selected_traces) == _ids(field.section.tracesAsList())

    _key(window, Qt.Key_A)

    assert not field.show_all_traces
    assert _selected(window) == ["prior"]


def test_select_all_deselects_z_trace_points_and_flags(window):
    field, series = window.field, window.series
    section = field.section
    ztrace = Ztrace("z", (0, 255, 0), [(3, 6, section.n), (4, 6, section.n)])
    series.ztraces["z"] = ztrace
    flag = Flag("flag", 4, 6, section.n, (255, 0, 0))
    section.addFlag(flag)
    section.selected_ztraces, section.selected_flags = [(ztrace, 0)], [flag]

    _press(window, "selectall_act")

    assert (section.selected_ztraces, section.selected_flags) == ([], [])
    assert _selected(window) == ["other", "prior"]


def test_select_all_takes_a_locked_object_that_is_shown(window):
    window.series.setAttr("prior", "locked", True)
    window.series.setAttr("target", "locked", True)

    _press(window, "selectall_act")

    assert _selected(window) == ["other", "prior"]


def test_select_all_does_nothing_while_hide_all_is_on(window):
    field = window.field
    _click(window, 2)
    _key(window, Qt.Key_H)
    assert field.hide_trace_layer
    assert _selected(window) == ["prior"]

    _press(window, "selectall_act")

    assert _selected(window) == ["prior"]
