"""Open lists and the Groups menu show what a label import added.

`From neuroglancer zarr labels...` wrote the labels to the sections and left
every open list as it was, so an open Object List had no row for them until
it was opened again. The import from the overlay rebuilt the lists. Neither
gave its new groups an entry in `View` > `Groups`.

Each group from the menu is listed before the next one starts. A group that
fails or stops changes no list, count or menu, and the series data only as far
as the import did. After an error or an interrupt the labels that are in the
files must not be lost: `Save` writes the section the field holds, and an old
`Undo` goes back to before the import.
"""
import csv
import inspect
import json
import sys
from contextlib import contextmanager

import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.datatypes import Section, Series
from PyReconstruct.modules.datatypes.series_data import ObjectData, TraceData
from PyReconstruct.modules.gui.main import main_window as mw
from PyReconstruct.modules.gui.main import menubar
from tests import test_trace_import_rollback_gui as rollback
from tests import test_zarr_label_import_grid as grid
from tests.conftest import menu_action, submenu_at
from tests.test_3d_scene_stale_mesh import ViewerStub
from tests.test_first_undo_object_list import OTHER_SNUM, SNUM, _file, _start
from tests.test_undo_keeps_imported_labels import _two
from tests.test_undo_object_followups import _delete, _draw, _traces

window, store, imports = rollback.window, rollback.store, grid.imports
pytestmark = pytest.mark.gui

LABEL, SECOND = "autoseg_7", "autoseg_8"
GROUP = "seg_labels_x"
ROUTES = ["menu", "every label", "selected labels"]
#: every label without the button, as Qt keeps what a slot raises
CALLED = "every label, called"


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
    elif route == CALLED:
        window.importLabels(all=True)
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


def test_labels_written_before_an_error_are_kept(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """Save writes the section the field holds, so it is read again first."""
    window = opened
    _draw(window, "earlier")

    def labels(*args, **kwargs):
        conversions.labelsToObjects(*args, **kwargs)
        window.series.modified = True
        raise KeyboardInterrupt

    monkeypatch.setattr(mw, "labelsToObjects", labels)
    with pytest.raises(KeyboardInterrupt):
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM))
    assert LABEL not in _names(window) and GROUP not in _groups_menu(window)
    assert LABEL in _names(window, "trace")  # it lists the section just read
    assert {LABEL, "earlier"} <= set(_file(window.series))
    _draw(window, "later")  # so that Save writes the section
    assert {LABEL, "earlier", "later"} <= set(grid._reopened(window, tmp_path, SNUM)[0])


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
    interrupt while the undo history starts over can keep the old setting, and
    an import that stopped doesn't choose another."""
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
    assert window.series.groups_visibility[GROUP] is (not interrupted)
    assert window.field.section.contours[LABEL] and bool(_shown(window)) is (not interrupted)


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


# --------------------------------------------------------------------------
# a second error, or an interrupt
# --------------------------------------------------------------------------


@contextmanager
def _interrupt_at(line):
    """KeyboardInterrupt the first time this line of main_window.py starts."""
    hit = []

    def trace(frame, event, arg):
        if frame.f_code.co_filename != mw.__file__:
            return None
        if event == "line" and frame.f_lineno == line and not hit:
            hit.append(line)
            raise KeyboardInterrupt
        return trace

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        yield hit
    finally:
        sys.settrace(before)


def _code(function, after):
    """(line number, its text) of the code in a function below a line."""
    source, first = inspect.getsourcelines(function)
    start = first + next(i for i, text in enumerate(source) if after in text)
    lines, todo = set(), [inspect.unwrap(function).__code__]  # as getsourcelines does
    while todo:
        code = todo.pop()
        lines |= {line for *_, line in code.co_lines() if line}
        todo += [c for c in code.co_consts if inspect.iscode(c)]
    return [(n, source[n - first].strip()) for n in sorted(lines) if n > start]


def _moments():
    """Every line that runs once a menu or overlay import wrote its labels.

    Left out on the overlay's route are the three lines of the undo reset,
    where an interrupt lost the labels before this change too. Left out on the
    menu's are the lines that only run once something else has failed."""
    old = ("if written:", "with suppress(failed)", "field.series_states.startOver")
    shared = _code(mw._importLabels, "labelsToObjects(window.series")
    if hasattr(mw, "_showImportedGroups"):
        shared += _code(mw._showImportedGroups, '"""')
    for route, function in (("menu", mw.MainWindow.importFromZarrLabels),
                            (CALLED, mw.MainWindow.importLabels)):
        own = _code(function, "imported = _importLabels(")
        own = [(n, text) for n, text in own
               if n < min((m for m, t in own if t.startswith("except ")), default=n + 1)]
        assert own
        for line, text in shared + own:
            if route == "menu" or (line, text) in own or not text.startswith(old):
                yield pytest.param(route, line, id=f"{route}-{line}-{text[:30]}")


def _fail_second(monkeypatch):
    """The worker of the group labels_y fails before it writes."""
    run = conversions.importSection

    def section(data_zg, group, *args, **kwargs):
        if group == "labels_y":
            raise OSError("disk error")
        return run(data_zg, group, *args, **kwargs)

    monkeypatch.setattr(conversions, "importSection", section)


@pytest.mark.parametrize("route, line", list(_moments()))
def test_an_interrupt_after_the_labels_are_written_loses_none(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, route, line
):
    window, fp, groups = opened, _two_groups(tmp_path), ("labels_x", "labels_y")
    _draw(window, "earlier")
    if route == "menu":
        _fail_second(monkeypatch)
    with _interrupt_at(line) as hit, pytest.raises(KeyboardInterrupt):
        _import(window, main_window_dialogs, fp, route, groups)
    assert hit and LABEL in _file(window.series)
    _draw(window, "later")
    window.undo_act.trigger()
    names = grid._reopened(window, tmp_path, SNUM)[0]
    assert {LABEL, "earlier"} <= set(names) and "later" not in names


@pytest.mark.parametrize("route", ["menu", CALLED])
def test_undo_after_an_interrupt_in_the_group_work_keeps_both_contours(
    opened, main_window_dialogs, imports, tmp_path, route
):
    """The step before the import would take a label of that name with it."""
    window = opened
    _draw(window, LABEL)
    source, _ = inspect.getsourcelines(mw)
    line = next(n for n, text in enumerate(source, 1) if "groups_visibility.setdefault" in text)
    with _interrupt_at(line) as hit, pytest.raises(KeyboardInterrupt):
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert hit and len(_file(window.series)[LABEL]) == 2
    window.undo_act.trigger()
    assert grid._reopened(window, tmp_path, SNUM)[0].count(LABEL) == 2


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
@pytest.mark.parametrize("route", ["menu", CALLED, "selected labels"])
def test_a_stop_in_the_menu_rebuild_loses_no_label(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, route, error
):
    window = opened
    _draw(window, "earlier")

    def recent(*args):
        raise error("stopped")

    with monkeypatch.context() as m:
        m.setattr(menubar, "getOpenRecentMenu", recent)
        with pytest.raises(error, match="stopped"):
            _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert LABEL in _names(window)
    assert {LABEL, "earlier"} <= set(grid._reopened(window, tmp_path, SNUM)[0])


def test_a_failed_import_drops_no_section_from_the_series_data(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """OTHER_SNUM can't be read, in the import or after it."""
    window, series = opened, opened.series
    data, load = series.data, series.loadSection
    window.changeSection(60)
    _draw(window, "earlier")
    window.changeSection(61)
    series.setObjHosts(["BB"], ["AA"])
    series.setAttr("BB", "comment", "a spine")
    before = {name: set(obj.traces) for name, obj in data["objects"].items()}
    ids = dict(data.object_ids.placed)

    def unreadable(snum):
        if snum == OTHER_SNUM:
            raise OSError("disk error")
        return load(snum)

    with monkeypatch.context() as m:
        m.setattr(series, "loadSection", unreadable)
        _import(window, main_window_dialogs, _two(tmp_path))
    assert set(data["sections"]) == set(series.sections)
    after = {name: set(obj.traces) for name, obj in data["objects"].items()}
    assert after == {**before, LABEL: {SNUM}}
    assert ids.items() <= data.object_ids.placed.items()
    assert series.getObjHosts("BB") == ["AA"] and series.getAttr("BB", "comment") == "a spine"
    assert "earlier" in _names(window) and LABEL not in _names(window)
    assert LABEL in _file(series) and "earlier" in _file(series, 60)


def _exported(window, dialogs, fp):
    """The rows of the CSV exported from the Object List."""
    dialogs.file_responses.append(str(fp))
    _table(window).export()
    with open(fp, newline="", encoding="utf-8") as f:
        return list(csv.reader(f))


def _counts(window, dialogs, name, fp):
    """An object's Count in the Object List, and in the CSV exported from it."""
    column = list(_table(window).model.headers).index("Count")
    listed = next(row[column] for row in _cells(window) if row[0] == name)
    rows = _exported(window, dialogs, fp)
    exported = next(row[rows[0].index("Count")] for row in rows if row[0] == name)
    return int(listed), int(exported)


def _data(series):
    """The series data, the object ids and all that goes into the series file."""
    data = series.data
    return {
        "rows": {name: {snum: [repr(vars(row)) for row in rows]
                        for snum, rows in obj.traces.items()}
                 for name, obj in data["objects"].items()},
        "sections": repr(data["sections"]),
        "ids": dict(data.object_ids.placed),
        "kept": {name: set(ids) for name, ids in series.host_tree._kept.items() if ids},
        "uncertain": data.uncertainSections(),
        "series": json.dumps(series.getDict(), default=str),
    }


def _two_twice(tmp_path):
    """Label 7 in labels_x and label 8 in labels_y, each on both sections."""
    fp = _two(tmp_path)
    group = zarr.open_group(fp, mode="a")
    group["labels_y"] = np.where(group["labels_x"][:] == 7, 8, 0).astype(np.uint64)
    group["labels_y"].attrs.update(dict(group["labels_x"].attrs))
    return fp


FAULTS = ["refused", "refused, then unreadable", "written, then an error",
          "written, then unreadable", "not measured", "an error", "an interrupt"]


@pytest.mark.parametrize("before", [(), ("labels_y",)], ids=["alone", "second"])
@pytest.mark.parametrize("drawn", [False, True], ids=["new", "drawn"])
@pytest.mark.parametrize("fault", FAULTS)
def test_a_group_that_fails_changes_only_what_its_import_did(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, fault, drawn, before
):
    """Label 7 goes into SNUM, and its import then fails on OTHER_SNUM or stops
    after it. The user drew two traces under its name there, or once made it a
    host and it has no trace now."""
    window, series = opened, opened.series
    data, load, write = series.data, series.loadSection, Section._writeFile
    measure, keep, fp = TraceData.__init__, series.host_tree.keep, _two_twice(tmp_path)
    if drawn:
        window.changeSection(OTHER_SNUM)
        _draw(window, LABEL)
        _draw(window, LABEL, offset=0.4)
        series.setObjHosts([LABEL], ["AA"])
        series.setAttr(LABEL, "comment", "a spine")
    else:
        series.host_tree.add("BB", [LABEL])
    window.changeSection(60)
    _draw(window, "earlier")
    window.changeSection(61)
    columns = series.getOption("object_columns")
    series.setOption("object_columns", [(k, on or k == "Count") for k, on in columns])
    window.field.table_manager.recreateTables()
    hosts = series.host_tree.getDict()
    seen, hit = [], []

    def shown():
        rows = _exported(window, main_window_dialogs, tmp_path / "objects.csv")
        lists = [_cells(window, kind) for kind in ("object", "section", "flag")]
        return lists, rows, _groups_menu(window), dict(series.groups_visibility)

    def labels(own, zarr_fp, group, **kwargs):
        if group == "labels_y":
            return conversions.labelsToObjects(own, zarr_fp, group, **kwargs)
        seen.append(shown())
        try:
            imported = conversions.labelsToObjects(own, zarr_fp, group, **kwargs)
            if fault == "an error":
                raise OSError("disk error")
            if fault == "an interrupt":
                raise KeyboardInterrupt
            return imported
        finally:
            seen.append(_data(own))

    def refuse(section, *args, **kwargs):
        if section.n != OTHER_SNUM or LABEL not in section.contours or len(seen) != 1 or (
                fault in ("not measured", "an error", "an interrupt")):
            return write(section, *args, **kwargs)
        hit.append(section.n)
        if "written" in fault:
            write(section, *args, **kwargs)
        raise OSError("disk error")

    def again(snum):
        if hit and snum == OTHER_SNUM and "unreadable" in fault:
            raise OSError("disk error")
        return load(snum)

    def stop(row, trace, index, *args, **kwargs):
        if fault == "not measured" and trace.name == LABEL and index == int(drawn):
            hit.append(index)
            raise MemoryError("stopped")
        measure(row, trace, index, *args, **kwargs)

    def cut(oid):
        """A link of an object that has no trace could be lost here."""
        if hit and data.object_ids.name_of[oid] == LABEL:
            raise KeyboardInterrupt
        return keep(oid)

    with monkeypatch.context() as m:
        m.setattr(mw, "labelsToObjects", labels)
        m.setattr(Section, "_writeFile", refuse)
        m.setattr(series, "loadSection", again)
        m.setattr(TraceData, "__init__", stop)
        m.setattr(series.host_tree, "keep", cut)
        if fault in ("an error", "an interrupt"):
            with pytest.raises(OSError if fault == "an error" else KeyboardInterrupt):
                _import(window, main_window_dialogs, fp, groups=(*before, "labels_x"))
        else:
            _import(window, main_window_dialogs, fp, groups=(*before, "labels_x"))
            assert hit
        assert _data(series) == seen[1]
        assert shown() == seen[0]
    assert (SECOND in _names(window)) is ("seg_labels_y" in _groups_menu(window)) is bool(before)
    assert GROUP not in _groups_menu(window)
    held = [len(_file(series, snum).get(LABEL, ())) for snum in (SNUM, OTHER_SNUM)]
    if fault == "not measured":  # drawn or not, OTHER_SNUM isn't written
        assert held == [int(drawn), 2 * drawn]
    else:
        assert held == [1, 2 * drawn + (not fault.startswith("refused"))]
    grid._reopened(window, tmp_path, SNUM)
    with Series.openJser(str(tmp_path / "reopened" / "series.jser")) as fresh:
        assert [len(_file(fresh, n).get(LABEL, ())) for n in (SNUM, OTHER_SNUM)] == held
        assert "earlier" in _file(fresh, 60) and (SECOND in _file(fresh)) is bool(before)
        assert (fresh.data.getCount(LABEL) or 0) == sum(held)
        assert fresh.host_tree.getDict() == hosts


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
@pytest.mark.parametrize("where", ["lists", "menu"])
def test_a_stop_in_the_rebuild_after_the_first_group_reaches_the_user(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, where, error
):
    window = opened
    _draw(window, "earlier")

    def stop(*args, **kwargs):
        if imports:
            raise error("stopped")

    with monkeypatch.context() as m:
        if where == "lists":
            m.setattr(window.field.table_manager, "recreateTable", stop)
        else:
            m.setattr(menubar, "getOpenRecentMenu", stop)
        with pytest.raises(error, match="stopped"):
            _import(window, main_window_dialogs, _two_groups(tmp_path),
                    groups=("labels_x", "labels_y"))
    assert [group for group, _ in imports] == ["labels_x"]
    _draw(window, "later")
    window.undo_act.trigger()
    names = grid._reopened(window, tmp_path, SNUM)[0]
    assert {LABEL, "earlier"} <= set(names) and not {SECOND, "later"} & set(names)


@pytest.mark.parametrize("at", ["before", "after"])
def test_an_object_whose_first_trace_was_never_stored_gets_no_row(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, at
):
    """The import stops on either side of the object's first section entry."""
    window, series, objects = opened, opened.series, opened.series.data["objects"]
    source, first = inspect.getsourcelines(ObjectData.addTrace)
    line = first + next(i for i, text in enumerate(source) if "self.traces[section.n] = []" in text)
    line += 2 * (at == "after")
    code, hit = ObjectData.addTrace.__code__, []
    _draw(window, "autoseg_9")
    series.setAttr(LABEL, "comment", "a mitochondrion")

    def trace(frame, event, arg):
        if frame.f_code is not code:
            return None
        if event == "line" and frame.f_lineno == line and frame.f_locals["trace"].name == LABEL and not hit:
            hit.append(LABEL in objects)
            raise MemoryError("stopped")
        return trace

    before = sys.gettrace()
    try:
        sys.settrace(trace)
        _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM))
    finally:
        sys.settrace(before)
    assert hit == [True]
    assert LABEL not in _file(series)
    assert LABEL not in _names(window) and GROUP not in _groups_menu(window)
    assert objects["autoseg_9"].countOn(SNUM) == 1 and "autoseg_9" in _names(window)
    assert series.getAttr(LABEL, "comment") == "a mitochondrion"
    assert LABEL in series.object_groups.getGroupObjects(GROUP)


@pytest.mark.parametrize("cleanup", ["lists", "reload"])
@pytest.mark.parametrize("import_fails", [True, False])
def test_the_error_the_user_meets_is_the_first_one(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, import_fails, cleanup
):
    window, saved = opened, []

    def labels(*args, **kwargs):
        result = conversions.labelsToObjects(*args, **kwargs)
        if import_fails:
            raise RuntimeError("the import")
        return result

    def fail(*args, **kwargs):
        if imports:
            raise OSError("the cleanup")

    def save(real=window.saveAllData):
        saved.append(bool(imports))
        return real()

    with monkeypatch.context() as m:
        m.setattr(mw, "labelsToObjects", labels)
        if cleanup == "lists":
            m.setattr(window, "saveAllData", fail)
        else:
            m.setattr(window, "saveAllData", save)
            m.setattr(window.field, "reload", fail)
        error, text = (RuntimeError, "the import") if import_fails else (OSError, "the cleanup")
        with pytest.raises(error, match=text):
            _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM))
    assert LABEL in _file(window.series)
    if cleanup == "reload":  # nothing saved the copy the field still holds
        assert import_fails is False or saved == [False]


@pytest.mark.parametrize("route", ROUTES)
def test_a_group_with_no_object_gets_no_row(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, route
):
    """The write of label 7 is refused; on the menu route label 8 goes first."""
    window, write = opened, Section._writeFile

    def refuse(section, *args, **kwargs):
        if LABEL in section.contours:
            raise OSError("disk error")
        return write(section, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Section, "_writeFile", refuse)
        _import(window, main_window_dialogs, _two_groups(tmp_path), route, ("labels_y", "labels_x"))
    assert LABEL not in _names(window) and LABEL not in _file(window.series)
    menu = _groups_menu(window)
    assert GROUP not in menu
    if route == "menu":
        assert SECOND in _names(window) and menu["seg_labels_y"] is True
