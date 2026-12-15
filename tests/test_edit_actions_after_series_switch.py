"""The menus match the series on display after a menubar rebuild.

Opening a series in a window that already shows one reuses the field and builds
a new menubar. Every new action starts enabled, and the last enabled-state pass
(checkActions) had run on the actions the rebuild replaced. So after a switch,
Undo, Redo, Cut, Copy and Paste (and the field menu's selection commands) were
on with nothing to act on, and Ctrl+Z (Cmd+Z on macOS) fired Undo on a series
with no history, until paging redrew the field. Clear recents rebuilt the
menubar the same way.

Menus are read with the product's own walker (menu_search.collect_all_commands),
never QAction.menu(): on this PySide6 a dropped QAction.menu() result can
invalidate the wrappers of live menus (menu_search._submenus_by_title_action).
"""

import shutil
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui

EDIT = ("undo_act", "redo_act", "cut_act", "copy_act", "paste_act", "pasteattributes_act")


def _commands(window):
    """Every menubar and field-menu command's enabled state, by menu path.

    Open recent series rows are file paths, which differ between copies.
    """
    from PyReconstruct.modules.gui.main.menu_search import collect_all_commands

    return {
        path: enabled
        for path, _key, enabled, _action in collect_all_commands(window)
        if "Open recent series" not in path
    }


def _enabled(window):
    return {name: getattr(window, name).isEnabled() for name in EDIT}


def _copy(src, dest):
    dest.parent.mkdir(parents=True)
    shutil.copy(src, dest)
    return str(dest)


def _fresh_commands(jser_fp):
    """The commands of a new window opened on jser_fp, closed again."""
    from PyReconstruct.modules.gui.main import MainWindow

    previous_excepthook = sys.excepthook
    fresh = MainWindow(jser_fp)
    try:
        return _commands(fresh)
    finally:
        sys.excepthook = previous_excepthook
        fresh.series.modified = False
        fresh.close()
        fresh.deleteLater()
        QApplication.processEvents()


def _hide_all_then_undo(window):
    """Select all, hide, undo: Undo had a step and Redo has one now."""
    window.selectall_act.trigger()
    window.hidetraces_act.trigger()
    assert window.undo_act.isEnabled()
    window.undo_act.trigger()
    assert window.redo_act.isEnabled()


def _ctrl(window, key):
    """Press Ctrl+<key> (Cmd on macOS) in the field; Undo and Redo triggers."""
    window.activateWindow()
    QApplication.setActiveWindow(window)
    QApplication.processEvents()
    assert QApplication.activeWindow() is window
    hits = {"undo_act": 0, "redo_act": 0}
    slots = []
    for name in hits:
        action = getattr(window, name)

        def count(*_args, name=name):
            hits[name] += 1

        action.triggered.connect(count)
        slots.append((action, count))
    QTest.keyClick(window.field, key, Qt.ControlModifier)
    QApplication.processEvents()
    for action, count in slots:
        action.triggered.disconnect(count)
    return hits


NOTHING_ON = dict.fromkeys(EDIT, False)


@pytest.mark.parametrize("outgoing", ["saved", "discarded"])
def test_open_in_place_matches_a_fresh_open(
    main_window, main_window_dialogs, tmp_path, outgoing
):
    window = main_window
    incoming = _copy(window.series.jser_fp, tmp_path / "b" / "series.jser")
    fresh = _fresh_commands(_copy(window.series.jser_fp, tmp_path / "c" / "series.jser"))
    assert _commands(window) == fresh  # the first open already matches

    _hide_all_then_undo(window)
    window.selectall_act.trigger()
    window.copy_act.trigger()
    window.field.deselectAllTraces()
    assert _enabled(window) == dict(NOTHING_ON, redo_act=True, paste_act=True)
    if outgoing == "saved":
        window.saveToJser()
    else:
        main_window_dialogs.save_response = "no"

    window.openSeries(jser_fp=incoming)

    assert window.series.jser_fp == incoming
    assert main_window_dialogs.save_prompts == (1 if outgoing == "discarded" else 0)
    assert not window.field.clipboard  # the field starts empty for the new series
    assert _enabled(window) == NOTHING_ON
    assert _commands(window) == fresh


def test_open_in_place_both_ways(main_window, main_window_dialogs, tmp_path):
    window = main_window
    first = window.series.jser_fp
    second = _copy(first, tmp_path / "b" / "series.jser")
    fresh = _fresh_commands(_copy(first, tmp_path / "c" / "series.jser"))

    _hide_all_then_undo(window)
    window.saveToJser()
    window.openSeries(jser_fp=second)
    assert _commands(window) == fresh

    _hide_all_then_undo(window)
    window.saveToJser()
    window.openSeries(jser_fp=first)
    assert window.series.jser_fp == first
    assert _enabled(window) == NOTHING_ON
    assert _commands(window) == fresh


def test_undo_and_redo_keys_after_open_in_place(main_window, main_window_dialogs, tmp_path):
    window = main_window
    incoming = _copy(window.series.jser_fp, tmp_path / "b" / "series.jser")
    _hide_all_then_undo(window)
    window.saveToJser()

    window.openSeries(jser_fp=incoming)

    assert _ctrl(window, Qt.Key_Z) == {"undo_act": 0, "redo_act": 0}
    assert _ctrl(window, Qt.Key_Y) == {"undo_act": 0, "redo_act": 0}
    assert not window.series.modified

    # the keys work on the new series' own history
    window.selectall_act.trigger()
    window.hidetraces_act.trigger()
    hidden = sum(t.hidden for traces in window.field.section.contours.values() for t in traces)
    assert hidden > 0
    assert _ctrl(window, Qt.Key_Z) == {"undo_act": 1, "redo_act": 0}
    assert not any(t.hidden for traces in window.field.section.contours.values() for t in traces)
    assert _enabled(window)["redo_act"] and not _enabled(window)["undo_act"]
    assert _ctrl(window, Qt.Key_Y) == {"undo_act": 0, "redo_act": 1}
    assert sum(t.hidden for traces in window.field.section.contours.values() for t in traces) == hidden


def test_clear_recents_keeps_the_edit_menu(main_window, main_window_dialogs):
    window = main_window
    _hide_all_then_undo(window)
    window.field.deselectAllTraces()
    before = _commands(window)
    assert _enabled(window) == dict(NOTHING_ON, redo_act=True)

    window.clearRecentSeries()

    assert _enabled(window) == dict(NOTHING_ON, redo_act=True)
    assert _commands(window) == before


def test_clear_recents_keeps_paste_for_a_copied_trace(main_window, main_window_dialogs):
    window = main_window
    window.selectall_act.trigger()
    window.copy_act.trigger()
    window.field.deselectAllTraces()
    assert window.field.clipboard
    before = _commands(window)
    assert _enabled(window) == dict(NOTHING_ON, paste_act=True)

    window.clearRecentSeries()

    assert _enabled(window) == dict(NOTHING_ON, paste_act=True)
    assert _commands(window) == before
