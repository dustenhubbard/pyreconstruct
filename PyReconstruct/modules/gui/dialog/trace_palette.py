from dataclasses import dataclass, replace
from functools import partial
from itertools import count
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QUndoCommand, QUndoStack
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
)

from PyReconstruct.modules.constants import build_flavor
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.gui.utils import notify

from .palette_table import (
    LOCKED_HINT, PaletteTable, blockText, filledDown, pasted
)

LOCKED_LEFT = f"Shape and Stamp Radius did not change. {LOCKED_HINT}"


@dataclass(frozen=True)
class PaletteTab:
    """One palette as the editor holds it. Frozen: an edit makes a new one, so
    undo can keep the old one."""
    key : int             # which tab, whatever its name is now
    name : str
    token : Optional[str] # Series.paletteToken; None for a palette added here
    rows : tuple          # the button traces, never changed in place
    # for each row, the place its button has in the series, None if new
    places : tuple = ()


class PaletteChange(QUndoCommand):
    """Every palette before and after one change."""

    def __init__(self, dialog, before : tuple, after : tuple, key : int, text : str):
        super().__init__(text)
        self.dialog, self.before, self.after, self.key = dialog, before, after, key
        self.done = False

    def redo(self):
        # The first time, the change itself, leaves the tabs alone: a click on
        # another tab ends the edit in this one. Later, show what came back.
        self.dialog.showPalettes(self.after, self.key if self.done else None)
        self.done = True

    def undo(self):
        self.dialog.showPalettes(self.before, self.key)


class TracePaletteDialog(QDialog):

    def __init__(self, parent, series : Series):
        """Create the editor for every trace palette, one tab each."""
        super().__init__(parent)
        self.setWindowTitle("Trace Palette")
        self.series = series
        self.keys = count()
        self.tables = {}  # tab key -> its PaletteTable
        self.refusal = False  # True when an open cell did not take its text
        self.undo_stack = QUndoStack(self)
        self.original = tuple(
            PaletteTab(
                next(self.keys), name, series.paletteToken(name), tuple(rows),
                tuple(range(len(rows)))
            )
            for name, rows in series.palette_traces.items()
        )
        self.palettes = ()

        self.tab_widget = QTabWidget(self)
        # right-click a tab to rename it
        bar = self.tab_widget.tabBar()
        bar.setContextMenuPolicy(Qt.CustomContextMenu)
        bar.customContextMenuRequested.connect(
            lambda pos: self.renamePalette(bar.tabAt(pos))
        )
        self.tab_widget.tabCloseRequested.connect(self.removePalette)
        self.add_bttn = QToolButton(self)
        self.add_bttn.setText("+")
        self.add_bttn.setToolTip("Add a palette")
        font = self.add_bttn.font()
        font.setBold(True)
        self.add_bttn.setFont(font)
        self.add_bttn.clicked.connect(self.addPalette)
        self.tab_widget.setCornerWidget(self.add_bttn)

        self.createActions()
        # plain buttons, not a QToolBar: that one crashed when the dialog was
        # deleted, as its actions went first
        toolbar = QHBoxLayout()
        for act in (
            self.undo_act, self.redo_act, self.copy_act, self.paste_act,
            self.fill_act, self.add_act, self.remove_act
        ):
            button = QToolButton(self)
            button.setDefaultAction(act)
            toolbar.addWidget(button)
        toolbar.addStretch()

        # why the last paste, fill or edit was refused
        self.message = QLabel(" ", self)
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(toolbar)
        layout.addWidget(self.tab_widget)
        layout.addWidget(self.message)
        layout.addWidget(buttons)

        self.showPalettes(self.original)
        for index, palette in enumerate(self.palettes):
            if palette.name == series.palette_index[0]:
                self.tab_widget.setCurrentIndex(index)
        self.tab_widget.currentChanged.connect(self.tabChanged)
        self.say("")
        room = self.screen().availableGeometry()
        self.resize(min(860, room.width() * 9 // 10), min(760, room.height() * 4 // 5))
        table = self.currentTable()
        if table is not None:
            table.setFocus()

    def createActions(self):
        """Create the toolbar's actions. Their keys work in this dialog only."""
        def action(text, keys, slot, tip=""):
            act = QAction(text, self)
            act.triggered.connect(slot)
            if keys is None:
                act.setToolTip(tip)
                return act
            act.setShortcuts(QKeySequence.keyBindings(keys) if isinstance(
                keys, QKeySequence.StandardKey) else [QKeySequence(keys)])
            shown = act.shortcut().toString(QKeySequence.NativeText)
            act.setToolTip(f"{text} ({shown})")
            self.addAction(act)
            return act

        self.undo_act = action("Undo", QKeySequence.StandardKey.Undo, self.undo)
        self.redo_act = action("Redo", QKeySequence.StandardKey.Redo, self.redo)
        for act, signal in (
            (self.undo_act, self.undo_stack.canUndoChanged),
            (self.redo_act, self.undo_stack.canRedoChanged),
        ):
            act.setEnabled(False)
            signal.connect(act.setEnabled)
        self.copy_act = action("Copy", QKeySequence.StandardKey.Copy, self.copyCells)
        self.paste_act = action("Paste", QKeySequence.StandardKey.Paste, self.pasteCells)
        # the key spreadsheets use; it does not reach the main window from here
        self.fill_act = action("Fill down", "Ctrl+D", self.fillDown)
        self.add_act = action(
            "Add buttons", None, self.addButtons,
            "Add a copy of each selected button below the selection"
        )
        self.remove_act = action(
            "Remove buttons", None, self.removeButtons,
            "Remove the button of every selected row"
        )
        apart = QAction(self)
        apart.setSeparator(True)
        self.table_actions = [
            self.copy_act, self.paste_act, self.fill_act, self.add_act,
            apart, self.remove_act
        ]

    # -----------------------------------------------------------------------
    # the palettes on show
    # -----------------------------------------------------------------------

    def showPalettes(self, palettes : tuple, key : int = None):
        """Make the tabs and tables show these palettes, in this order.

            Params:
                palettes (tuple): the PaletteTabs to show
                key (int): the key of the tab to bring to the front, if it is
                    one of them
        """
        self.palettes = palettes
        tabs = self.tab_widget
        for index, palette in enumerate(palettes):
            table = self.tables.get(palette.key)
            if table is None:
                table = PaletteTable(palette.rows, self)
                table.setContextMenuPolicy(Qt.ActionsContextMenu)
                table.addActions(self.table_actions)
                # by key: a cell left by a click on another tab is read once
                # that tab is on show
                table.model().edited.connect(partial(self.changeRows, palette.key))
                table.model().refused.connect(partial(self.cellRefused, table))
                table.locked.connect(partial(self.say, LOCKED_HINT))
                table.selectionModel().currentChanged.connect(self.forgetRefusal)
                self.tables[palette.key] = table
            at = tabs.indexOf(table)
            if at == -1:
                tabs.insertTab(index, table, "")
            elif at != index:
                tabs.tabBar().moveTab(at, index)
            # a tab's text reads & as a mnemonic; the name itself is in palettes
            tabs.setTabText(index, palette.name.replace("&", "&&"))
            table.showRows(palette.rows)
        while tabs.count() > len(palettes):
            tabs.removeTab(tabs.count() - 1)
        tabs.setTabsClosable(len(palettes) > 1)
        for index, palette in enumerate(palettes):
            if palette.key == key:
                tabs.setCurrentIndex(index)

    def currentPalette(self) -> PaletteTab:
        return self.palettes[self.tab_widget.currentIndex()]

    def currentTable(self) -> PaletteTable:
        return self.tab_widget.currentWidget()

    def change(self, palettes, key : int, text : str):
        """Make a change that undo can take back."""
        palettes = tuple(palettes)
        if palettes != self.palettes:
            self.undo_stack.push(PaletteChange(self, self.palettes, palettes, key, text))
        self.say("")

    def changeRows(self, key : int, rows : tuple, text : str, places : tuple = None):
        """Change the buttons of one palette. Pass `places` when a button is
        added or removed."""
        self.change(
            (
                replace(p, rows=rows, places=p.places if places is None else places)
                if p.key == key else p
                for p in self.palettes
            ),
            key, text
        )

    def say(self, text : str):
        """Show a line under the table. A space keeps its height when empty."""
        self.message.setText(text or self.hiddenNote() or " ")

    def hiddenNote(self) -> str:
        """Which rows a Dev build leaves off the mouse palette."""
        # the table on show: while tabs move, palettes is already ahead of them
        table = self.currentTable()
        if table is None or not build_flavor.is_dev_build():
            return ""
        # imported here: the palette package imports this one
        from PyReconstruct.modules.gui.palette.default_rows import shownButtonCount
        rows = table.model().rows
        shown = shownButtonCount(rows)
        if shown == len(rows):
            return ""
        return (
            f"Buttons {shown + 1} to {len(rows)} are copies of the default buttons. "
            "The palette does not show them."
        )

    # -----------------------------------------------------------------------
    # editing cells
    # -----------------------------------------------------------------------

    def cellRefused(self, table : PaletteTable, reason : str):
        # the click that left the cell may be on OK: do not close over it
        self.refusal = table.delegate.isLeaving()
        self.say(reason)

    def tabChanged(self, _):
        # a cell refused as this tab was clicked: keep the reason on show, and
        # let the next click on OK through
        if self.refusal:
            self.refusal = False
        else:
            self.say("")

    def forgetRefusal(self, *_):
        self.refusal = False

    def finishEdit(self) -> bool:
        """Take what is typed in an open cell.

            Returns:
                (bool): False if the cell refused it, now or as it lost focus
                    to the button just clicked
        """
        table = self.currentTable()
        if table is not None:
            table.delegate.finish()
        refused, self.refusal = self.refusal, False
        return not refused

    def undo(self):
        if self.finishEdit():
            self.undo_stack.undo()
            self.say("")

    def redo(self):
        if self.finishEdit():
            self.undo_stack.redo()
            self.say("")

    def selectedBlock(self):
        """The selected rows and columns, or None once the user is told why."""
        if not self.finishEdit():
            return None
        block = self.currentTable().selectedBlock()
        if block is None:
            self.say("Select one rectangle of cells first.")
        return block

    def copyCells(self):
        """Copy the selected cells as text."""
        block = self.selectedBlock()
        if block is not None:
            self.say("")
            QGuiApplication.clipboard().setText(
                blockText(self.currentPalette().rows, *block)
            )

    def pasteCells(self):
        """Paste copied cells at the selection."""
        block = self.selectedBlock()
        if block is None:
            return
        try:
            rows, left = pasted(
                self.currentPalette().rows, *block, QGuiApplication.clipboard().text()
            )
        except ValueError as e:
            self.say(str(e))
            return
        self.changeRows(self.currentPalette().key, rows, "Paste")
        if left:
            self.say(LOCKED_LEFT)

    def fillDown(self):
        """Fill the selected cells from the top selected row."""
        block = self.selectedBlock()
        if block is None:
            return
        if len(block[0]) < 2:
            self.say("Select the cell to copy and the cells below it to fill.")
            return
        try:
            rows, left = filledDown(self.currentPalette().rows, *block)
        except ValueError as e:
            self.say(str(e))
            return
        self.changeRows(self.currentPalette().key, rows, "Fill down")
        if left:
            self.say(LOCKED_LEFT)

    def addButtons(self):
        """Add a copy of each selected button below the last of them."""
        if not self.finishEdit():
            return
        table, palette = self.currentTable(), self.currentPalette()
        selected = table.selectedRows()
        if not selected:
            self.say("Select the button to copy first.")
            return
        at = selected[-1] + 1
        # each its own trace: two buttons sharing one would change together
        copies = tuple(palette.rows[r].copy() for r in selected)
        self.changeRows(
            palette.key,
            palette.rows[:at] + copies + palette.rows[at:],
            "Add buttons",
            palette.places[:at] + (None,) * len(copies) + palette.places[at:]
        )
        table.selectRows(at, at + len(copies) - 1)

    def removeButtons(self):
        """Remove the button of every selected row."""
        if not self.finishEdit():
            return
        table, palette = self.currentTable(), self.currentPalette()
        selected = set(table.selectedRows())
        if not selected:
            self.say("Select the buttons to remove first.")
            return
        kept = [r for r in range(len(palette.rows)) if r not in selected]
        if not kept:
            self.say("A palette needs at least one button. Nothing was removed.")
            return
        self.changeRows(
            palette.key,
            tuple(palette.rows[r] for r in kept),
            "Remove buttons",
            tuple(palette.places[r] for r in kept)
        )
        row = min(min(selected), len(kept) - 1)
        table.selectRows(row, row)

    # -----------------------------------------------------------------------
    # tabs
    # -----------------------------------------------------------------------

    def askName(self, title : str, text : str = "", keep : str = None):
        """Ask for a palette name no other palette has.

            Params:
                keep (str): the name the palette has now
            Returns:
                (str): the name, or None if there is nothing to do
        """
        name, confirmed = QInputDialog.getText(
            self, title, "Enter new palette name:", text=text
        )
        if not confirmed or not name or name == keep:
            return None
        if any(p.name == name for p in self.palettes):
            notify("This palette name already exists.")
            return None
        return name

    def renamePalette(self, index : int):
        """Rename the palette of a tab."""
        if index < 0 or not self.finishEdit():
            return
        palette = self.palettes[index]
        name = self.askName("Rename", palette.name, keep=palette.name)
        if name:
            self.change(
                (replace(p, name=name) if p is palette else p for p in self.palettes),
                palette.key, "Rename palette"
            )

    def addPalette(self):
        """Add a palette with the default buttons."""
        if not self.finishEdit():
            return
        name = self.askName("New palette")
        if name:
            rows = tuple(Series.getDefaultPaletteTraces())
            new = PaletteTab(next(self.keys), name, None, rows, (None,) * len(rows))
            self.change(self.palettes + (new,), new.key, "Add palette")
            self.tab_widget.setCurrentWidget(self.tables[new.key])

    def removePalette(self, index : int):
        """Remove the palette of a tab."""
        if not self.finishEdit():
            return
        palette = self.palettes[index]
        response = QMessageBox.warning(
            self,
            "Remove Palette",
            f"WARNING: Are you sure you would like to remove {palette.name}?",
            QMessageBox.Ok,
            QMessageBox.Cancel
        )
        if response == QMessageBox.Ok:
            self.change(
                (p for p in self.palettes if p is not palette),
                palette.key, "Remove palette"
            )

    # -----------------------------------------------------------------------
    # OK
    # -----------------------------------------------------------------------

    def accept(self):
        """Close, unless a cell still open holds text it cannot take."""
        if self.finishEdit():
            super().accept()

    def movedButtons(self) -> dict:
        """Where the buttons went in each palette that had some added or
        removed: its token -> {old place: new place}."""
        counts = {p.key: len(p.rows) for p in self.original}
        return {
            p.token: {old: new for new, old in enumerate(p.places) if old is not None}
            for p in self.palettes
            if p.key in counts and p.places != tuple(range(counts[p.key]))
        }

    def followSelectedButton(self):
        """Keep the same button selected in the series. If it was removed,
        select the next one, or the last."""
        name, place = self.series.palette_index
        current = self.currentPalette()
        was = next((p for p in self.original if p.key == current.key), None)
        if was is not None and was.name == name:
            # one past the end was no button: leave it as it is
            if place < len(was.rows):
                self.series.palette_index[1] = next(
                    (row for row, old in enumerate(current.places)
                     if old is not None and old >= place),
                    len(current.rows) - 1
                )
        self.series.palette_index[0] = current.name

    def exec(self):
        """Run the dialog and write the palettes to the series on OK.

            Returns:
                (dict): movedButtons(), or None if nothing was written
                (bool): True if the user pressed OK
        """
        if not super().exec():
            return None, False

        # a palette with no buttons has nothing to select, and showing it
        # crashed the mouse palette
        for palette in self.palettes:
            if not palette.rows:
                notify(
                    f"The palette {palette.name} has no buttons. "
                    "Nothing was changed."
                )
                return None, False

        self.followSelectedButton()
        if self.palettes != self.original:
            # A new dict only for a real change: the caller tells from it
            # whether the series was modified.
            self.series.palette_traces = {p.name: list(p.rows) for p in self.palettes}
            # a tab added here has no token and gets one on first use
            self.series.palette_tokens = {
                p.name: p.token for p in self.palettes if p.token is not None
            }
        return self.movedButtons(), True
