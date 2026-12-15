"""The list_layout option: a series remembers its open lists.

A user works with undocked lists, and until now every launch started bare:
nothing saved which lists were open, floating, or where. The manager can now
capture its layout as a JSON-friendly dict and replay it; the main window
writes it to the series-scoped ``list_layout`` option when a series closes
and replays it when one opens.

The fixtures here reuse the dock battery's real QMainWindow + real
TableManager recipe (test_list_dock_sizing): docking, tabbing, and floating
geometry are the substance of a layout, so stubs would prove nothing.
"""

import pytest

from test_data_lists_real_widget import MenuStubField
from test_list_dock_sizing import settle, open_list

pytestmark = pytest.mark.gui


@pytest.fixture
def dock_mainwindow(qapp, real_series, gui_dialogs):
    """The dock battery's real-QMainWindow recipe, duplicated deliberately:
    importing the fixture by name trips the F811 gate (the test parameters
    shadow the module-level import), and a fixture this small is cheaper to
    own than to re-export through a conftest."""
    from PySide6.QtWidgets import QMainWindow, QWidget

    class DockMainWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.series = real_series
            first = sorted(real_series.sections)[0]
            self.section = real_series.loadSection(first)
            self.field = MenuStubField(real_series, self.section)
            self.viewer = None

        def saveAllData(self):
            pass

        def seriesModified(self, modified=True):
            pass

        def checkActions(self, *args, **kwargs):
            pass

        def changeSection(self, snum, save=False):
            pass

    window = DockMainWindow()
    window.setCentralWidget(QWidget())
    window.resize(1600, 1000)
    window.show()
    settle(qapp)
    yield window
    window.close()
    window.deleteLater()


def _manager(dock_mainwindow):
    from PyReconstruct.modules.backend.table.manager import TableManager

    return TableManager(
        dock_mainwindow.series, dock_mainwindow.section, {}, dock_mainwindow
    )


def test_layout_roundtrips_docked_tabs_and_a_tiny_float(qapp, dock_mainwindow):
    import json

    manager = _manager(dock_mainwindow)
    open_list(manager, "object", qapp)
    open_list(manager, "section", qapp)
    floater = open_list(manager, "ztrace", qapp)
    floater.setFloating(True)
    settle(qapp)
    floater.resize(200, 140)                     # a user's tiny list
    settle(qapp)

    layout = manager.captureLayout()
    json.dumps(layout)                           # must be storable as-is

    fresh = _manager(dock_mainwindow)
    fresh.restoreLayout(layout, dock_mainwindow.section)
    settle(qapp)

    assert len(fresh.tables["object"]) == 1
    assert len(fresh.tables["section"]) == 1
    obj = fresh.tables["object"][0]
    sec = fresh.tables["section"][0]
    assert not obj.isFloating() and not sec.isFloating()
    assert obj in dock_mainwindow.tabifiedDockWidgets(sec)

    zt = fresh.tables["ztrace"][0]
    assert zt.isFloating()
    assert zt.width() == 200                     # the saved size, not the
    assert zt.height() == 140                    # first-float default


def test_saved_narrow_ztrace_list_grows_only_to_fit_its_menu(qapp, dock_mainwindow):
    """A list saved before Find could be narrower than the current menu."""
    manager = _manager(dock_mainwindow)
    open_list(manager, "ztrace", qapp)
    layout = manager.captureLayout()
    layout["open"][0].update(floating=True, geometry=[40, 40, 150, 140])

    fresh = _manager(dock_mainwindow)
    fresh.restoreLayout(layout, dock_mainwindow.section)
    settle(qapp)

    zt = fresh.tables["ztrace"][0]
    assert zt.isFloating()
    assert zt.width() == max(150, zt.main_widget.menuBar().sizeHint().width() + 8)
    assert zt.height() == 140


def test_collapsed_layout_comes_back_collapsed(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    open_list(manager, "object", qapp)
    open_list(manager, "section", qapp)
    manager.toggleListsCollapsed()
    settle(qapp)
    layout = manager.captureLayout()
    assert layout["collapsed"] is True
    assert len(layout["open"]) == 2              # hidden by collapse != closed

    fresh = _manager(dock_mainwindow)
    fresh.restoreLayout(layout, dock_mainwindow.section)
    settle(qapp)
    assert fresh.listsCollapsed()
    fresh.toggleListsCollapsed()
    settle(qapp)
    assert all(t.isVisible() for t in fresh.tables["object"])


def test_closed_lists_are_absent_and_unknown_types_are_skipped(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    open_list(manager, "object", qapp)
    goner = open_list(manager, "section", qapp)
    goner.close()
    settle(qapp)
    layout = manager.captureLayout()
    assert [e["type"] for e in layout["open"]] == ["object"]

    layout["open"].append({"type": "hologram", "floating": False})
    fresh = _manager(dock_mainwindow)
    fresh.restoreLayout(layout, dock_mainwindow.section)   # must not raise
    settle(qapp)
    assert len(fresh.tables["object"]) == 1


def test_the_option_is_registered_series_scoped(real_series):
    """getOption must know list_layout (and default it empty), so the main
    window's capture/restore can store through the ordinary option path."""
    value = real_series.getOption("list_layout")
    assert value in ({}, None) or isinstance(value, dict)


# --- filters (fork #1344): a reopened list keeps its filters -----------------


def _reopen(qapp, dock_mainwindow, manager):
    """Capture, store as JSON (as the setting does), restore in a new manager."""
    import json

    layout = json.loads(json.dumps(manager.captureLayout()))
    fresh = _manager(dock_mainwindow)
    fresh.restoreLayout(layout, dock_mainwindow.section)
    settle(qapp)
    return fresh, layout


def test_object_list_filters_come_back_with_the_same_rows(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    obj = open_list(manager, "object", qapp)
    names = sorted(dock_mainwindow.series.data["objects"])
    assert len(names) > 2
    all_rows = obj.table.model().rowCount()
    obj.re_filters = {f"^{names[0]}$", f"^{names[1]}$"}
    obj.config_filters = {"closed": True, "open": True, "mixed": False}
    obj.cr_status_filter = {"Blank": True, "Needs curation": False, "Curated": True}
    obj.direct_hosts_only = True
    manager.recreateTable(obj)
    rows = obj.table.model().rowCount()
    assert 0 < rows < all_rows
    title = obj.windowTitle()
    assert "regex" in title

    fresh, layout = _reopen(qapp, dock_mainwindow, manager)
    back = fresh.tables["object"][0]
    for attr in type(back).FILTER_ATTRS:
        assert getattr(back, attr) == getattr(obj, attr), attr
    assert back.table.model().rowCount() == rows
    assert back.windowTitle() == title


def test_object_list_column_tag_group_and_host_filters_come_back(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    obj = open_list(manager, "object", qapp)
    obj.user_col_filters = {"col": ["a", "b"]}
    obj.tag_filters = {"spine", "head"}
    obj.group_filters = {"g1"}
    obj.cr_user_filters = {"someone"}
    obj.host_filters = {"d001"}
    manager.recreateTable(obj)

    fresh, _layout = _reopen(qapp, dock_mainwindow, manager)
    back = fresh.tables["object"][0]
    assert back.user_col_filters == {"col": ["a", "b"]}
    assert back.tag_filters == {"spine", "head"}
    assert back.group_filters == {"g1"}
    assert back.cr_user_filters == {"someone"}
    assert back.host_filters == {"d001"}
    assert back.windowTitle() == obj.windowTitle()


def test_selected_traces_mode_comes_back_on(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    manager.newTable("object", selected_only=True)
    settle(qapp)
    fresh, layout = _reopen(qapp, dock_mainwindow, manager)
    assert layout["open"][0]["filters"]["selected_only"] is True
    back = fresh.tables["object"][0]
    assert back.selected_only
    assert "selected traces" in back.windowTitle()


def test_trace_ztrace_and_flag_filters_come_back(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    trace = open_list(manager, "trace", qapp)
    trace.re_filters = {"d[0-9]+"}
    trace.group_filters = {"g1"}
    trace.hide_filter = "hidden"
    ztrace = open_list(manager, "ztrace", qapp)
    ztrace.re_filters = {"z.*"}
    flag = open_list(manager, "flag", qapp)
    flag.show_resolved = True
    flag.color_filter = (255, 0, 0)
    flag.comment_filter = "check"

    fresh, _layout = _reopen(qapp, dock_mainwindow, manager)
    t = fresh.tables["trace"][0]
    assert (t.re_filters, t.group_filters, t.hide_filter) == ({"d[0-9]+"}, {"g1"}, "hidden")
    assert fresh.tables["ztrace"][0].re_filters == {"z.*"}
    f = fresh.tables["flag"][0]
    assert (f.show_resolved, f.color_filter, f.comment_filter) == (True, (255, 0, 0), "check")


def test_unusable_saved_filters_leave_defaults_and_the_list_opens(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    layout = {"open": [
        {"type": "object", "floating": False, "filters": {
            "re_filters": ["(unclosed"], "tag_filters": "spine",
            "config_filters": {"closed": "yes", "open": False, "extra": True},
            "user_col_filters": {"col": "a"}, "direct_hosts_only": 1,
        }},
        {"type": "trace", "floating": False, "filters": {"hide_filter": "sideways"}},
        {"type": "flag", "floating": False, "filters": {"color_filter": [1, 2]}},
        {"type": "section", "floating": False, "filters": {"re_filters": ["x"]}},
        {"type": "ztrace", "floating": False, "filters": "not a dict"},
    ]}
    manager.restoreLayout(layout, dock_mainwindow.section)     # must not raise
    settle(qapp)
    obj = manager.tables["object"][0]
    assert obj.re_filters == {".*"}
    assert obj.tag_filters == set()
    assert obj.config_filters == {"closed": True, "open": False, "mixed": True}
    assert obj.user_col_filters == {}
    assert obj.direct_hosts_only is False
    assert manager.tables["trace"][0].hide_filter == "all"
    assert manager.tables["flag"][0].color_filter is None
    assert len(manager.tables["section"]) == 1
    assert manager.tables["ztrace"][0].re_filters == {".*"}


def test_unfiltered_lists_save_no_filters(qapp, dock_mainwindow):
    manager = _manager(dock_mainwindow)
    open_list(manager, "section", qapp)
    layout = manager.captureLayout()
    assert "filters" not in layout["open"][0]


@pytest.mark.parametrize("attribute,value", [
    ("comment_filter", [1, 2, 3]),
    ("comment_filter", 7),
    ("color_filter", "red"),
    ("color_filter", [-1, 256, 999]),
    ("color_filter", [True, 0, 0]),
])
def test_a_flag_filter_of_the_wrong_kind_stays_off(qapp, dock_mainwindow, attribute, value):
    manager = _manager(dock_mainwindow)
    manager.restoreLayout({"open": [{"type": "flag", "filters": {attribute: value}}]})
    assert getattr(manager.tables["flag"][0], attribute) is None


def test_a_flag_list_with_a_commented_flag_opens_over_a_bad_comment_filter(qapp, dock_mainwindow):
    from PyReconstruct.modules.datatypes import Flag

    manager = _manager(dock_mainwindow)
    flag = Flag("review", 0, 0, manager.section.n, (255, 0, 0))
    flag.addComment("review", "check this")
    dock_mainwindow.series.data["sections"][manager.section.n]["flags"] = [flag]
    manager.restoreLayout({"open": [{"type": "flag", "filters": {
        "comment_filter": [1, 2, 3], "color_filter": [255, 0, 0],
    }}]})
    back = manager.tables["flag"][0]
    assert (back.comment_filter, back.color_filter) == (None, (255, 0, 0))
    assert back.table.model().rowCount() == 1


@pytest.mark.parametrize("layout,lists", [
    (None, 0),
    ("object", 0),
    ({"open": "object"}, 0),
    ({"open": ["object", 3, None]}, 0),
    ({"open": ["object", {"type": "object"}]}, 1),
])
def test_a_damaged_layout_opens_what_it_can(qapp, dock_mainwindow, layout, lists):
    manager = _manager(dock_mainwindow)
    manager.restoreLayout(layout, dock_mainwindow.section)       # must not raise
    assert len(manager.tables["object"]) == lists
