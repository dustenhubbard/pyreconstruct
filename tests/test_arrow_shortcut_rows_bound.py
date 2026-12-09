"""Every arrow key combination the shortcuts list names is bound in the window.

The Movements rows of `help_shortcuts` are fixed keys, not configurable
actions, so nothing ties their text to `MainWindow.createShortcuts`. The
rotation row once listed `Ctrl+Shift+Up/Down` as well, which are bound to
nothing in the main window (they rotate only in the 3D scene, which has its
own help). Each row such as `Ctrl+Shift+Left/Right` is expanded into its key
sequences, and each must be the shortcut of an action on the window.
"""
import pytest

from PySide6.QtGui import QKeySequence

from PyReconstruct.modules.gui.dialog.shortcuts import help_shortcuts

pytestmark = pytest.mark.gui

ARROWS = {"Left", "Right", "Up", "Down"}


def _arrow_rows():
    """(row text, [key sequence strings]) for every arrow row in the list."""
    rows = []
    for item in help_shortcuts:
        if not isinstance(item, tuple) or item[0].endswith("_act"):
            continue
        keys = item[0]
        modifiers, _, last = keys.rpartition("+")
        names = last.split("/")
        if not names or not set(names) <= ARROWS:
            continue
        prefix = f"{modifiers}+" if modifiers else ""
        rows.append((keys, [prefix + name for name in names]))
    return rows


def test_the_list_has_arrow_rows():
    # four rows: plain, Ctrl, Shift and Ctrl+Shift; a parse that found none
    # would make the binding test below pass over nothing
    assert len(_arrow_rows()) == 4


def test_every_listed_arrow_combination_is_bound(main_window):
    bound = {
        action.shortcut().toString(QKeySequence.PortableText)
        for action in main_window.actions()
        if not action.shortcut().isEmpty()
    }
    unbound = [
        seq
        for _, seqs in _arrow_rows()
        for seq in seqs
        if QKeySequence(seq).toString(QKeySequence.PortableText) not in bound
    ]
    assert unbound == []
