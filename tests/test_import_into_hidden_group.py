"""An import says when a hidden group keeps its labels out of the picture.

Labels imported into a group that is off in `View` > `Groups` were hidden at
once, and nothing said so: the menu import showed no message, and the import
from the overlay said "Labels imported successfully." over an unchanged
picture. The group stays hidden. One message names it and says how to show it.
"""
import sys

import numpy as np
import pytest
import zarr
from PySide6.QtGui import QTextDocument

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.gui.main import main_window as mw
from tests import test_trace_import_rollback_gui as rollback
from tests import test_zarr_label_import_grid as grid
from tests.conftest import menu_action
from tests.test_first_undo_object_list import OTHER_SNUM, SNUM, _file
from tests.test_import_labels_refreshes_lists import (
    GROUP, LABEL, ROUTES, SECOND, _fail_second, _groups_menu, _import, _shown, _two_groups,
)
from tests.test_undo_object_followups import _draw

window, store, imports = rollback.window, rollback.store, grid.imports
pytestmark = pytest.mark.gui

DATED = "seg_20260102_0304"
MINE = "my mitochondria"
DONE = "Labels imported successfully."


@pytest.fixture
def opened(store, window, main_window_dialogs, local_series_settings, monkeypatch):
    """A window on SNUM. Every import here gets the same dated group."""
    local_series_settings(window)
    monkeypatch.setattr(conversions, "dt", DATED[4:], raising=False)
    monkeypatch.setattr(conversions, "setDT", lambda: None)
    window.changeSection(SNUM)
    return window


def _hide(window, group, *names):
    """A hidden group with these objects, or with a drawn one."""
    if group not in window.series.object_groups.getGroupList() and not names:
        _draw(window, f"in {group}", {"groups": [group]})
    for name in names:
        window.series.object_groups.add(group, name)
    window.series.groups_visibility[group] = True
    window.toggleGroupViz(group)


def _note(*groups):
    return ("Imported labels in a hidden group are not shown.\n\n"
            f"To show them, turn on in View ▸ Groups:\n{', '.join(groups)}")


def _expected(route, *groups):
    """The messages of one import with these hidden groups in the way."""
    if route == "menu":
        return [_note(*groups)] if groups else []
    return [f"{DONE}\n\n{_note(*groups)}" if groups else DONE]


def _two_labels(tmp_path):
    """labels_x holds labels 7 and 8 on SNUM."""
    fp = grid._zarr(tmp_path, SNUM)
    zarr.open_group(fp, mode="a")["labels_x"][0, 60:80, 60:80] = 8
    return fp


def _select(window, fp, *ids):
    grid._show_labels(window, fp, "labels_x").selected_ids = list(ids)
    window.importLabels()


# --------------------------------------------------------------------------
# a hidden group in the way
# --------------------------------------------------------------------------


@pytest.mark.parametrize("hidden", [(GROUP,), (DATED,), (DATED, GROUP), (MINE,)],
                         ids=["label group", "dated group", "both", "own group"])
@pytest.mark.parametrize("route", ROUTES)
def test_the_message_names_each_hidden_group_and_following_it_shows_the_labels(
    opened, main_window_dialogs, imports, tmp_path, route, hidden
):
    window = opened
    for group in hidden:
        _hide(window, group, *([LABEL] if group == MINE else []))
    before = dict(window.series.groups_visibility)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert main_window_dialogs.notices == _expected(route, *hidden)
    assert before.items() <= window.series.groups_visibility.items()
    assert window.field.section.contours[LABEL] and not _shown(window)
    window.checkActions()
    for group in hidden:
        assert not _shown(window) and _groups_menu(window)[group] is False
        menu_action(window.menubar, f"View > Groups > {group}").trigger()
    assert _shown(window)


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_the_message_holds_when_only_some_labels_are_hidden(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window = opened
    _hide(window, MINE, SECOND)
    _import(window, main_window_dialogs, _two_labels(tmp_path), route)
    assert _shown(window) and not _shown(window, SECOND)
    assert main_window_dialogs.notices == _expected(route, MINE)


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_labels_on_a_section_that_is_not_shown_count_too(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window = opened
    _hide(window, GROUP)
    fp = grid._zarr(tmp_path, OTHER_SNUM)
    _import(window, main_window_dialogs, fp, route)
    assert LABEL in _file(window.series, OTHER_SNUM)
    assert main_window_dialogs.notices == _expected(route, GROUP)


@pytest.mark.parametrize("hidden", [("seg_labels_y",), (GROUP, "seg_labels_y")],
                         ids=["the second", "both"])
def test_two_groups_from_the_menu_give_one_message(
    opened, main_window_dialogs, imports, tmp_path, hidden
):
    window = opened
    for group in hidden:
        _hide(window, group)
    _import(window, main_window_dialogs, _two_groups(tmp_path), groups=("labels_x", "labels_y"))
    assert [group for group, _ in imports] == ["labels_x", "labels_y"]
    assert main_window_dialogs.notices == [_note(*hidden)]


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_every_hidden_group_is_named_however_many(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window, names = opened, [f"my group {i:02d}" for i in range(30)]
    for name in reversed(names):
        _hide(window, name, LABEL)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert main_window_dialogs.notices == _expected(route, *names)


@pytest.mark.skipif(sys.platform == "win32", reason="< cannot be in a folder name")
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_a_group_name_with_markup_is_shown_as_written(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window, name = opened, "labels<b>5 & 6>"
    fp = grid._zarr(tmp_path, SNUM, group=name)
    _hide(window, f"seg_{name}")
    if route == "menu":
        grid._menu_import(window, main_window_dialogs, fp, [name])
    else:
        grid._show_labels(window, fp, name)
        window.zarr_palette.bttn.click()
    [notice] = main_window_dialogs.notices
    shown = QTextDocument()
    shown.setHtml(notice)
    assert [shown.toPlainText()] == _expected(route, f"seg_{name}")


def test_a_failed_second_group_leaves_the_message_about_the_first(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch
):
    """The error window is about the second. The first group's labels are in
    the series, and a second try would import them again."""
    window = opened
    _fail_second(monkeypatch)
    for group in (GROUP, "seg_labels_y"):
        _hide(window, group)
    _import(window, main_window_dialogs, _two_groups(tmp_path), groups=("labels_x", "labels_y"))
    assert LABEL in _file(window.series) and SECOND not in _file(window.series)
    assert main_window_dialogs.notices == [_note(GROUP)]


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_with_real_workers_names_the_group_and_saves_the_labels(
    opened, main_window_dialogs, tmp_path, route
):
    window = opened
    _hide(window, GROUP)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert main_window_dialogs.notices == _expected(route, GROUP)
    window.saveAllData()
    window.series.saveJser()
    with Series.openJser(window.series.jser_fp) as again:
        assert len(_file(again)[LABEL]) == 1
        assert {GROUP, DATED} <= again.object_groups.getObjectGroups(LABEL)


# --------------------------------------------------------------------------
# no new message
# --------------------------------------------------------------------------


@pytest.mark.parametrize("why", ["nothing hidden", "another import's group", "show all",
                                 "the object itself is hidden"])
@pytest.mark.parametrize("route", ["menu", "every label"])
def test_no_hidden_group_is_named_when_none_is_in_the_way(
    opened, main_window_dialogs, imports, tmp_path, route, why
):
    window = opened
    if why == "another import's group":
        _hide(window, "seg_labels_y")
    elif why == "show all":
        _hide(window, GROUP)
        window.field.toggleShowAllTraces()
    elif why == "the object itself is hidden":
        _draw(window, LABEL)
        window.field.section.contours[LABEL][0].setHidden(True)
    _import(window, main_window_dialogs, grid._zarr(tmp_path, SNUM), route)
    assert LABEL in _file(window.series)
    assert main_window_dialogs.notices == _expected(route)


def test_a_hidden_group_with_only_an_earlier_label_is_not_named(
    opened, main_window_dialogs, imports, tmp_path
):
    """Both labels come from one label group, in the same minute."""
    window, fp = opened, _two_labels(tmp_path)
    _select(window, fp, 7)
    _hide(window, MINE, LABEL)
    _select(window, fp, 8)
    assert {LABEL, SECOND} <= set(_file(window.series))
    assert main_window_dialogs.notices == [DONE, DONE]
    _select(window, fp, 7)
    assert main_window_dialogs.notices[2:] == _expected("overlay", MINE)


@pytest.mark.parametrize("route", ["menu", "every label"])
def test_an_import_that_adds_no_label_names_no_group(
    opened, main_window_dialogs, imports, tmp_path, route
):
    window, fp = opened, grid._zarr(tmp_path, SNUM)
    _import(window, main_window_dialogs, fp)
    _hide(window, GROUP)
    main_window_dialogs.notices.clear()
    group = zarr.open_group(fp, mode="a")["labels_x"]
    group[:] = np.zeros_like(group[:])
    _import(window, main_window_dialogs, fp, route)
    assert main_window_dialogs.notices == _expected(route)


@pytest.mark.parametrize("stop", ["a worker", "an error"])
@pytest.mark.parametrize("route", ["menu", "every label, called"])
def test_a_failed_import_shows_only_its_own_error(
    opened, main_window_dialogs, imports, tmp_path, monkeypatch, route, stop
):
    """It fails after the labels were written."""
    window = opened
    _hide(window, GROUP)

    def labels(*args, **kwargs):
        conversions.labelsToObjects(*args, **kwargs)
        if stop == "an error":
            raise OSError("disk error")
        return False

    monkeypatch.setattr(mw, "labelsToObjects", labels)
    fp = grid._zarr(tmp_path, SNUM)
    if stop == "an error":
        with pytest.raises(OSError, match="disk error"):
            _import(window, main_window_dialogs, fp, route)
    else:
        _import(window, main_window_dialogs, fp, route)
    assert LABEL in _file(window.series)
    assert main_window_dialogs.notices == []
