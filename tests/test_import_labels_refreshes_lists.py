"""Open lists and the Groups menu show what a label import added.

`From neuroglancer zarr labels...` wrote the labels to the sections and left
every open list as it was, so an open Object List had no row for them until
it was opened again. The import from the overlay rebuilt the lists. Neither
gave its new groups an entry in `View` > `Groups`.
"""
import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.gui.main import main_window as mw
from tests import test_trace_import_rollback_gui as rollback
from tests import test_zarr_label_import_grid as grid
from tests.conftest import menu_action, submenu_at
from tests.test_3d_scene_stale_mesh import ViewerStub
from tests.test_first_undo_object_list import OTHER_SNUM, SNUM, _file, _start
from tests.test_undo_object_followups import _delete, _draw, _traces

window, store, imports = rollback.window, rollback.store, grid.imports
pytestmark = pytest.mark.gui

LABEL, SECOND = "autoseg_7", "autoseg_8"
GROUP = "seg_labels_x"
ROUTES = ["menu", "every label", "selected labels"]


class Scene(ViewerStub):
    def inScene(self, *args):
        return False


@pytest.fixture
def opened(store, window, main_window_dialogs, local_series_settings):
    """A window on SNUM with three objects and every kind of list open."""
    local_series_settings(window)
    window.changeSection(OTHER_SNUM)
    _start(window.series.loadSection(SNUM))
    window.changeSection(SNUM)
    window.field.placeFlag("check here", 5, 5, (255, 0, 0), "")
    for kind in ("object", "trace", "section", "flag"):
        window.field.openList(kind)
    window.saveAllData()
    return window


def _two_groups(tmp_path):
    """labels_x holds label 7 and labels_y holds label 8, both on SNUM."""
    fp = grid._zarr(tmp_path, SNUM)
    grid._zarr(tmp_path, SNUM, group="labels_y")
    labels = zarr.open_group(fp, mode="a")["labels_y"]
    labels[:] = np.where(labels[:] == 7, 8, 0)
    return fp


def _import(window, dialogs, fp, route="menu", groups=("labels_x",)):
    if route == "menu":
        grid._menu_import(window, dialogs, fp, groups)
        return
    layer = grid._show_labels(window, fp, "labels_x")
    if route == "every label":
        window.zarr_palette.bttn.click()
    else:
        layer.selected_ids = [7]
        window.importLabels()


def _table(window, kind="object"):
    return window.field.table_manager.tables[kind][0]


def _cells(window, kind="object"):
    """Every cell of an open list, as shown."""
    model = _table(window, kind).table.model()
    return [
        [str(model.data(model.index(row, col))) for col in range(model.columnCount())]
        for row in range(model.rowCount())
    ]


def _names(window, kind="object"):
    return {cell for row in _cells(window, kind) for cell in row}


def _all(window):
    return {kind: _cells(window, kind) for kind in ("object", "trace", "section", "flag")}


def _groups_menu(window):
    menu = submenu_at(window.menubar, "View > Groups")
    return {} if menu is None else {row.text(): row.isChecked() for row in menu.actions()}


def _shown(window, name=LABEL):
    """The traces of an object the field draws."""
    section = window.field.section
    return [] if name in section.groupHiddenNames() else list(section.contours[name])


# --------------------------------------------------------------------------
# the lists and the 3D scene
# --------------------------------------------------------------------------


def test_a_menu_import_fills_every_open_list(opened, main_window_dialogs, imports, tmp_path):
    window = opened
    assert LABEL not in _names(window) | _names(window, "trace")
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM))
    assert LABEL in _names(window) and LABEL in _names(window, "trace")
    assert "check here" in _names(window, "flag")
    listed = _all(window)
    # reading every section again, as the overlay's import does, adds nothing
    window.field.table_manager.refresh()
    assert _all(window) == listed


def test_a_menu_import_keeps_the_filter_and_the_order(
    opened, main_window_dialogs, imports, tmp_path
):
    window = opened
    for kind, table in ((k, _table(window, k)) for k in ("object", "trace")):
        table.re_filters = {"autoseg_.*", "BB"}
        window.field.table_manager.recreateTable(table)
        assert LABEL not in _names(window, kind)
    _import(window, main_window_dialogs, _two_groups(tmp_path), groups=("labels_y", "labels_x"))
    model = _table(window).model
    assert [model.data(model.index(r, 0)) for r in range(model.rowCount())] == [
        LABEL, SECOND, "BB"]
    assert {LABEL, SECOND, "BB"} <= _names(window, "trace")
    assert not {"AA", "CC"} & (_names(window) | _names(window, "trace"))


@pytest.mark.parametrize("stop", ["a worker", "a write", "an error"])
def test_the_first_group_is_listed_when_the_second_fails(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, stop
):
    window, fp = opened, _two_groups(tmp_path)
    run = conversions.importSection

    def section(data_zg, group, *args, **kwargs):
        if group == "labels_y":
            if stop == "a write":
                with monkeypatch.context() as m:
                    m.setattr("PyReconstruct.modules.datatypes.section.Section._writeFile", refuse)
                    return run(data_zg, group, *args, **kwargs)
            raise OSError("disk error")
        return run(data_zg, group, *args, **kwargs)

    def refuse(*args, **kwargs):
        raise OSError("disk error")

    def labels(series, zarr_fp, group, **kwargs):
        if group == "labels_y":
            refuse()
        return conversions.labelsToObjects(series, zarr_fp, group, **kwargs)

    if stop == "an error":
        monkeypatch.setattr(mw, "labelsToObjects", labels)
        with pytest.raises(OSError, match="disk error"):
            _import(window, main_window_dialogs, fp, groups=("labels_x", "labels_y"))
    else:
        monkeypatch.setattr(conversions, "importSection", section)
        _import(window, main_window_dialogs, fp, groups=("labels_x", "labels_y"))
    assert LABEL in _names(window) and LABEL in _names(window, "trace")
    assert SECOND not in _names(window) | _names(window, "trace")
    assert GROUP in _groups_menu(window)
    window.saveAllData()
    assert LABEL in _file(window.series) and SECOND not in _file(window.series)


def test_labels_written_before_an_error_are_kept_and_listed(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """The lists save the section the field holds, so it is read again first."""
    window = opened
    _draw(window, "earlier")

    def labels(*args, **kwargs):
        conversions.labelsToObjects(*args, **kwargs)
        window.series.modified = True
        raise KeyboardInterrupt

    monkeypatch.setattr(mw, "labelsToObjects", labels)
    with pytest.raises(KeyboardInterrupt):
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM))
    assert LABEL in _names(window) and LABEL in _names(window, "trace")
    assert {LABEL, "earlier"} <= set(_file(window.series))


@pytest.mark.parametrize("route", ROUTES)
def test_the_3d_scene_learns_that_its_meshes_are_out_of_date(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window = opened
    window.viewer, before = Scene(), window.viewer
    try:
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
        assert window.viewer.mark_all_calls == 1
    finally:
        window.viewer = before


def test_the_selection_and_the_scroll_position_are_as_after_an_overlay_import(
    opened, main_window_dialogs, imports, tmp_path
):
    window, seen = opened, []
    for i in range(80):
        _draw(window, f"many_{i:02d}")
    window.show()
    for route in ("menu", "every label"):
        table = _table(window).table
        table.selectRow(1)
        table.verticalScrollBar().setValue(30)
        at = table.verticalScrollBar().value()
        assert at > 0 and _table(window).getSelected()
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM, name=f"{route}.zarr"), route)
        table = _table(window).table
        assert LABEL in _names(window)
        seen.append((table.verticalScrollBar().value() - at,
                     table.selectionModel().hasSelection(), window.field.section.selected_traces))
    assert seen[0] == seen[1] and seen[0][0] == 0


# --------------------------------------------------------------------------
# View > Groups
# --------------------------------------------------------------------------


@pytest.mark.parametrize("route", ROUTES)
def test_the_groups_menu_lists_and_hides_the_new_groups(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window = opened
    assert GROUP not in _groups_menu(window)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    window.checkActions()
    menu = _groups_menu(window)
    assert menu[GROUP] and menu[f"seg_{conversions.dt}"]
    assert _shown(window)
    menu_action(window.menubar, f"View > Groups > {GROUP}").trigger()
    assert not _shown(window)
    menu_action(window.menubar, f"View > Groups > {GROUP}").trigger()
    assert _shown(window)


@pytest.mark.parametrize("route", ROUTES)
def test_a_hidden_group_stays_hidden(opened, main_window_dialogs, imports, tmp_path, route):
    window = opened
    _draw(window, "old", {"groups": [GROUP]})
    window.toggleGroupViz(GROUP)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    window.checkActions()
    assert window.field.section.contours[LABEL] and not _shown(window)
    menu = _groups_menu(window)
    assert menu[GROUP] is False and menu[f"seg_{conversions.dt}"] is True


@pytest.mark.parametrize("interrupted", [False, True])
def test_undo_brings_a_label_back_shown_when_its_group_was_once_hidden(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, interrupted
):
    """The group that was hidden is gone; the import makes a new one. An
    interrupt while the undo history starts over can keep the old setting."""
    window = opened
    start_over = SeriesStates.startOver

    def stopped(states, held):
        kept = states.series.emptied_group_viz
        start_over(states, held)
        states.series.emptied_group_viz = kept
        raise KeyboardInterrupt

    _draw(window, "old", {"groups": [GROUP]})
    window.toggleGroupViz(GROUP)
    with monkeypatch.context() as m:
        m.setattr(window.field.table_manager, "hasFocus", lambda: _table(window))
        m.setattr(_table(window), "getSelected", lambda: ["old"])
        window.field.deleteObjects()
    assert GROUP not in window.series.object_groups.getGroupList()
    fp = grid._zarr(tmp_path, OTHER_SNUM)
    if interrupted:
        monkeypatch.setattr(SeriesStates, "startOver", stopped)
        with pytest.raises(KeyboardInterrupt):
            _import(window, main_window_dialogs, fp)
    else:
        _import(window, main_window_dialogs, fp)
    window.changeSection(OTHER_SNUM)
    _delete(window, _traces(window, LABEL))
    window.undo()
    assert window.series.groups_visibility[GROUP] is True
    assert _shown(window)


def test_a_new_series_lists_its_label_groups(
    window, main_window_dialogs, imports, tmp_path, monkeypatch
):
    fp = grid._zarr(tmp_path, 0)
    zarr.open_group(fp, mode="a")["raw"][:] = 1
    monkeypatch.setattr(window, "saveAsToJser", lambda *a, **k: None)
    main_window_dialogs.file_responses.append(fp)
    main_window_dialogs.responses.append((["fresh", ["labels_x"]], True))
    window.newFromNgZarr()
    assert window.series.name == "fresh"
    assert LABEL in window.series.data["objects"]
    window.checkActions()
    assert _groups_menu(window) == {GROUP: True, f"seg_{conversions.dt}": True}


# --------------------------------------------------------------------------
# nothing imported
# --------------------------------------------------------------------------


@pytest.mark.parametrize("why", ["blank", "missing", "no file", "canceled"])
def test_an_import_that_adds_nothing_changes_nothing(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, why
):
    window, dialogs = opened, main_window_dialogs
    _draw(window, "earlier")
    window.saveAllData()
    fp = grid._zarr(tmp_path, SNUM)
    if why == "blank":
        zarr.open_group(fp, mode="a")["labels_x"][:] = 0
    window.viewer, viewer = Scene(), window.viewer
    _table(window).table.selectRow(1)
    # reading the field's section again always fills the Trace List again
    kinds = ("object", "section", "flag")
    tables = [_table(window, kind).table for kind in kinds]

    def state():
        return (_all(window), dict(window.series.groups_visibility), _groups_menu(window),
                window.field.series_states.canUndo(), grid._section_files(window.series),
                _table(window).getSelected(), window.viewer.mark_all_calls)

    before = state()
    try:
        if why == "no file":
            dialogs.file_responses.append("")
            window.importFromZarrLabels()
        elif why == "canceled":
            dialogs.file_responses.append(fp)
            dialogs.responses.append((None, False))
            window.importFromZarrLabels()
        else:
            _import(window, dialogs, fp, groups=["gone" if why == "missing" else "labels_x"])
        assert state() == before
        assert tables == [_table(window, kind).table for kind in kinds]
    finally:
        window.viewer = viewer
    assert window.undo_act.isEnabled()
    window.undo()
    assert "earlier" not in _names(window)


def test_an_import_with_real_workers_is_listed_and_reopens(
    opened, main_window_dialogs, tmp_path
):
    window = opened
    _import(window, main_window_dialogs, _two_groups(tmp_path), groups=("labels_x", "labels_y"))
    assert {LABEL, SECOND} <= _names(window)
    assert {GROUP, "seg_labels_y"} <= set(_groups_menu(window))
    window.saveAllData()
    window.series.saveJser()
    with Series.openJser(window.series.jser_fp) as again:
        assert {LABEL, SECOND} <= set(_file(again))
        assert again.groups_visibility[GROUP] is True
