from dataclasses import dataclass, replace
from functools import partial
from itertools import count
from typing import NamedTuple, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QGuiApplication,
    QKeySequence,
    QPainter,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QTabBar,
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


class Origin(NamedTuple):
    """The button in the series that a row is, or is a copy of."""
    token : str  # Series.paletteToken of its palette
    place : int
    copied : bool = False


def copyOf(origin : Optional[Origin]) -> Optional[Origin]:
    """The origin of a row's copy."""
    return origin and origin._replace(copied=True)


@dataclass(frozen=True)
class PaletteTab:
    """One palette as the editor holds it. Frozen: an edit makes a new one, so
    undo can keep the old one."""
    key : int             # which tab, whatever its name is now
    name : str
    token : Optional[str] # Series.paletteToken; None for a palette added here
    rows : tuple          # the button traces, never changed in place
    origins : tuple = ()  # each row's Origin, None if it has none
    # the row of the button selected in the series, None if in another palette
    selected : Optional[int] = None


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


class PaletteTabBar(QTabBar):
    """Tabs to drag into another order. A line shows where the tab will go. The
    tabs stay as they are until the drop, so a command in a drag never meets
    half a move."""
    dropped = Signal(int, int)  # the place of a tab, the place it was dropped at

    def __init__(self, parent=None):
        super().__init__(parent)
        # while the mouse holds a tab: (its place, where it was pressed), and
        # where the mouse is now, both on the screen
        self.pressed = self.point = None

    def endDrag(self):
        self.pressed = self.point = None
        self.update()

    def tabsInView(self) -> QRect:
        """The part of the row of tabs that shows, up to the scroll arrows."""
        view = self.rect()
        for arrow in self.findChildren(QToolButton):
            if arrow.isVisible():
                view.setRight(min(view.right(), arrow.x() - 1))
        return view & (self.tabRect(0) | self.tabRect(self.count() - 1))

    @property
    def target(self) -> Optional[int]:
        """The place the held tab would be dropped at, None if its own. Worked
        out anew each time: the tabs can scroll under a mouse that is still."""
        if not self.pressed:
            return None
        index, start = self.pressed
        if (self.point - start).manhattanLength() < QApplication.startDragDistance():
            return None
        view = self.tabsInView()
        x = min(max(self.mapFromGlobal(self.point).x(), view.left()), view.right())
        target = self.tabAt(QPoint(x, view.center().y()))
        return None if target in (-1, index) else target

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self.endDrag()
            index = self.tabAt(event.position().toPoint())
            if index >= 0:
                self.point = event.globalPosition().toPoint()
                self.pressed = (index, self.point)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.pressed:
            self.point = event.globalPosition().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self.pressed and event.button() == Qt.LeftButton:
            self.point = event.globalPosition().toPoint()
            index, target = self.pressed[0], self.target
            self.endDrag()
            if target is not None:
                self.setCurrentIndex(index)  # on macOS a press alone does not
                self.dropped.emit(index, target)

    def event(self, event):
        # the dialog closed or lost the focus, or the mouse is back without its
        # button because a menu took the release
        kind = event.type()
        if kind in (QEvent.Hide, QEvent.WindowDeactivate) or (
            kind == QEvent.Enter and not QGuiApplication.mouseButtons() & Qt.LeftButton
        ):
            self.endDrag()
        return super().event(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        target = self.target
        if target is not None:
            view, tab = self.tabsInView(), self.tabRect(target)
            x = tab.right() - 2 if target > self.pressed[0] else tab.left()
            x = min(max(x, view.left()), view.right() - 2)
            QPainter(self).fillRect(x, tab.top(), 3, tab.height(), self.palette().text())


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
        shown, selected = series.palette_index
        self.original = tuple(
            PaletteTab(
                next(self.keys), name, token, tuple(rows),
                tuple(Origin(token, place) for place in range(len(rows))),
                selected if name == shown and selected < len(rows) else None
            )
            for name, rows in series.palette_traces.items()
            for token in (series.paletteToken(name),)
        )
        self.palettes = ()

        self.tab_widget = QTabWidget(self)
        bar = PaletteTabBar(self.tab_widget)
        self.tab_widget.setTabBar(bar)
        bar.setToolTip("Drag to move, right-click for more")
        bar.setContextMenuPolicy(Qt.CustomContextMenu)
        bar.customContextMenuRequested.connect(self.openTabMenu)
        bar.dropped.connect(self.movePalette)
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
        tabs = self.tab_widget
        if [p.key for p in palettes] != [p.key for p in self.palettes]:
            tabs.tabBar().endDrag()  # its places are not these
        self.palettes = palettes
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

    def changeRows(self, key : int, rows : tuple, text : str, **moved):
        """Change the buttons of one palette. Pass `origins` and `selected`
        when a button is added or removed."""
        self.change(
            (
                replace(p, rows=rows, **moved) if p.key == key else p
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
        origins = tuple(copyOf(palette.origins[r]) for r in selected)
        self.changeRows(
            palette.key,
            palette.rows[:at] + copies + palette.rows[at:],
            "Add buttons",
            origins=palette.origins[:at] + origins + palette.origins[at:],
            selected=None if palette.selected is None
            else palette.selected + len(copies) * (palette.selected >= at)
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
            origins=tuple(palette.origins[r] for r in kept),
            # if it goes, the next button left takes its place, or the last one
            selected=None if palette.selected is None
            else min(sum(r < palette.selected for r in kept), len(kept) - 1)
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

    def openTabMenu(self, pos):
        """Open the menu of the tab at a place on the tab bar."""
        bar = self.tab_widget.tabBar()
        index = bar.tabAt(pos)
        if index >= 0:
            self.tabMenu(index).popup(bar.mapToGlobal(pos))

    def tabMenu(self, index : int) -> QMenu:
        """The menu of one tab."""
        menu = QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        last = len(self.palettes) - 1
        menu.addAction("Rename...", partial(self.renamePalette, index))
        menu.addAction("Duplicate...", partial(self.duplicatePalette, index))
        left = menu.addAction("Move left", partial(self.movePalette, index, index - 1))
        left.setEnabled(index > 0)
        right = menu.addAction("Move right", partial(self.movePalette, index, index + 1))
        right.setEnabled(index < last)
        menu.addSeparator()
        delete = menu.addAction("Delete...", partial(self.removePalette, index))
        delete.setEnabled(last > 0)
        return menu

    def duplicatePalette(self, index : int):
        """Add a copy of a palette after it."""
        if not self.finishEdit():
            return
        palette = self.palettes[index]
        taken = {p.name for p in self.palettes}
        free = next(n for n in (f"{palette.name}-{i}" for i in count(1)) if n not in taken)
        name = self.askName("Duplicate palette", free)
        if name:
            # each button its own trace, or the two palettes would change together
            rows = tuple(t.copy() for t in palette.rows)
            origins = tuple(map(copyOf, palette.origins))
            new = PaletteTab(next(self.keys), name, None, rows, origins)
            palettes = self.palettes[:index + 1] + (new,) + self.palettes[index + 1:]
            self.change(palettes, new.key, "Duplicate palette")
            self.tab_widget.setCurrentWidget(self.tables[new.key])

    def movePalette(self, index : int, to : int):
        """Move the palette of a tab to another place."""
        if self.finishEdit():
            palettes = list(self.palettes)
            palette = palettes.pop(index)
            palettes.insert(to, palette)
            self.change(palettes, palette.key, "Move palette")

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
            "Delete palette",
            f"Delete the palette {palette.name}?",
            QMessageBox.Ok,
            QMessageBox.Cancel
        )
        if response == QMessageBox.Ok:
            self.change(
                (p for p in self.palettes if p is not palette),
                palette.key, "Delete palette"
            )

    # -----------------------------------------------------------------------
    # OK
    # -----------------------------------------------------------------------

    def accept(self):
        """Close, unless a cell still open holds text it cannot take."""
        if self.finishEdit():
            super().accept()

    def movedButtons(self) -> dict:
        """Where the buttons of the series and their copies are now, for
        SeriesStates.movePaletteButtons."""
        moved = {p.token: {} for p in self.original}
        for palette in self.palettes:
            # the token of a palette added here, now that it is in the series
            token = self.series.paletteToken(palette.name)
            for place, origin in enumerate(palette.origins):
                if origin is not None:
                    moved[origin.token].setdefault(origin.place, []).append(
                        (token, place, origin.copied))
        return moved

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

        current = self.currentPalette()
        self.series.palette_index[0] = current.name
        if current.selected is not None:
            self.series.palette_index[1] = current.selected
        if self.palettes != self.original:
            # A new dict only for a real change: the caller tells from it
            # whether the series was modified.
            self.series.palette_traces = {p.name: list(p.rows) for p in self.palettes}
            # a tab added here has no token and gets one on first use
            self.series.palette_tokens = {
                p.name: p.token for p in self.palettes if p.token is not None
            }
        return self.movedButtons(), True
