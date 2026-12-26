"""The table of one trace palette: one row per button, one column per attribute.

Each cell has a text form (cellText). Typing, copying, pasting and filling all
read and write that text, so a block copied here can be pasted into a
spreadsheet, edited there, and pasted back.

A row is the button's own Trace. An edit puts a changed copy in its place, and
a row nobody edits stays the very same object, so saving writes it back as it
was, fields without a column (closed, negative, hidden, object defaults)
included.
"""
import csv
import io
import json
import re
from math import isfinite

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHeaderView, QStyledItemDelegate, QTableView
)

from PyReconstruct.modules.datatypes import Trace
from PyReconstruct.modules.datatypes.trace import normalizeObjectName

from .color_button import ColorButton
from .shapes import ShapesDialog, shapeToIcon

COLUMNS = (
    "Name", "Color", "Shape", "Tags", "Fill Mode", "Fill Condition", "Stamp Radius"
)
NAME, COLOR, SHAPE, TAGS, FILL_MODE, FILL_CONDITION, RADIUS = range(len(COLUMNS))

OPTIONS = {
    FILL_MODE: ("none", "transparent", "solid"),
    FILL_CONDITION: ("none", "selected", "unselected", "always"),
}

# How a value outside the options is shown. A palette from an old .ser file can
# hold a style of None. A .ser export writes it as solid, and the field draws it
# as solid, except that the standard highlight of a selected trace leaves it
# see-through.
DRAWN_AS = {FILL_MODE: "solid", FILL_CONDITION: "unselected"}

_LAST_NUMBER = re.compile(r"([0-9]+)[^0-9]*\Z")


# ---------------------------------------------------------------------------
# cells as text
# ---------------------------------------------------------------------------

def parseTags(text : str):
    """Split the text of a Tags cell into a list of tags.

    A partial delete routinely leaves a stray separator behind: taking "spine"
    out of "axon, spine" leaves "axon, ". Pieces that are empty once stripped
    are dropped, so no empty tag reaches the palette or the tag filters.

    A tag that holds a comma cannot be written that way, so tagsText writes
    such tags as a JSON list, the form the palette CSV uses, and it is read
    back here.

        Params:
            text (str): the contents of the Tags cell
        Returns:
            (list) the tags, in the order they were entered
    """
    if text.lstrip().startswith("["):
        try:
            tags = json.loads(text)
        except (ValueError, RecursionError):
            tags = None
        if isinstance(tags, list) and all(isinstance(tag, str) for tag in tags):
            return [tag for tag in tags if tag]
    return [tag.strip() for tag in text.split(",") if tag.strip()]


def tagsText(tags) -> str:
    """The text of a Tags cell, sorted because the tags are a set."""
    tags = sorted(tags)
    text = ", ".join(tags)
    if parseTags(text) != tags:
        return json.dumps(tags, ensure_ascii=False)
    return text


def unitShape(trace : Trace) -> list:
    """The trace's points centered on the origin with a radius of 1.

    Empty for a trace with no shape. One point stored several times is no
    shape either, though getRadius can be above 0 for it.
    """
    if len(set(trace.points)) < 2 or not trace.getRadius():
        return []
    unit = trace.copy()
    unit.centerAtOrigin()
    unit.resize(1)
    # at a very large size, scaling can round all the points to one
    return unit.points if len(set(unit.points)) > 1 else []


def cellText(trace : Trace, column : int) -> str:
    """The text form of one cell."""
    if column == NAME:
        return trace.name
    if column == COLOR:
        return " ".join(str(c) for c in trace.color)
    if column == SHAPE:
        return "; ".join(f"{x!r} {y!r}" for x, y in unitShape(trace))
    if column == TAGS:
        return tagsText(trace.tags)
    if column == RADIUS:
        return str(round(trace.getRadius(), 7)) if trace.points else ""
    value = trace.fill_mode[column - FILL_MODE]
    return value if value in OPTIONS[column] else DRAWN_AS[column]


def _parseColor(text):
    parts = text.replace(",", " ").split()
    if len(parts) != 3 or not all(re.fullmatch("[0-9]{1,3}", p) for p in parts):
        raise ValueError("A color is three numbers from 0 to 255.")
    color = tuple(int(p) for p in parts)
    if max(color) > 255:
        raise ValueError("A color is three numbers from 0 to 255.")
    return color


def _parseShape(text):
    try:
        points = [tuple(float(v) for v in pair.split()) for pair in text.split(";")]
    except ValueError:
        points = []
    if (
        not points
        or any(len(p) != 2 or not all(isfinite(v) for v in p) for p in points)
        or len(set(points)) < 2
    ):
        raise ValueError("A shape can only be pasted from another Shape cell.")
    return points


def _parseRadius(text):
    try:
        radius = float(text)
    except ValueError:
        radius = 0
    if not isfinite(radius) or round(radius, 7) <= 0:
        raise ValueError("A stamp radius must be a finite, positive number.")
    return radius


def _fits(trace, radius):
    """Whether the trace is a shape with this radius that lies on its button.

    A button draws the points where they are, around the origin, and is four
    radii wide. A coordinate that is not finite fails the comparisons.
    """
    size = trace.getRadius()
    # 1%, and two units of the last decimal a save keeps: rounding can move
    # both the farthest point and the centroid by most of one
    slack = radius / 100 + 2e-7
    return (
        len(unitShape(trace)) > 1
        and abs(size - radius) <= slack
        and all(abs(v) <= size + slack for point in trace.points for v in point)
    )


def _resize(trace, radius):
    """Center the trace and give it a radius, if the result can be saved and drawn.

    Trace finds the centroid of a very small area another way, so near that
    size the center or the radius of a shape can come out wrong. Such a result
    is refused, as it is now or as it will be read from the saved file.
    """
    try:
        # twice, because the centroid can move when the size changes
        for _ in range(2):
            trace.centerAtOrigin()
            trace.resize(radius)
        saved = trace.copy()
        saved.points = [(round(x, 7), round(y, 7)) for x, y in trace.points]
        fits = _fits(trace, radius) and _fits(saved, radius)
    except ArithmeticError:  # too large or too small to calculate with
        fits = False
    if not fits:
        raise ValueError("A button can't save or draw a stamp of this shape and size.")


def withCellText(trace : Trace, column : int, text : str, resized : bool = False) -> Trace:
    """The trace with one cell set from its text form.

        Params:
            trace (Trace): the button
            column (int): the column of the cell
            text (str): the new text of the cell
            resized (bool): True if the Stamp Radius cell is set next. A new
                shape then comes in with a radius of 1, not with the radius
                of the shape it replaces.
        Returns:
            (Trace): a changed copy, or the same object if the text is the
                text the cell already has
        Raises:
            ValueError: if the cell cannot hold the text, with a message for
                the user
    """
    text = text.strip()
    if text == cellText(trace, column):
        return trace
    new = trace.copy()
    if column == NAME:
        name = normalizeObjectName(text)
        if not name:
            raise ValueError("A button needs a name.")
        new.name = name
    elif column == COLOR:
        new.color = _parseColor(text)
    elif column == SHAPE:
        new.points = _parseShape(text)
        _resize(new, trace.getRadius() if unitShape(trace) and not resized else 1)
    elif column == TAGS:
        new.tags = set(parseTags(text))
    elif column == RADIUS:
        radius = _parseRadius(text)
        if not unitShape(trace):
            raise ValueError("Pick a shape before you set the stamp radius.")
        _resize(new, radius)
    else:
        if text not in OPTIONS[column]:
            choices = ", ".join(OPTIONS[column])
            raise ValueError(f"{COLUMNS[column]} must be one of: {choices}.")
        fill_mode = list(trace.fill_mode)
        fill_mode[column - FILL_MODE] = text
        new.fill_mode = tuple(fill_mode)
    return new


# ---------------------------------------------------------------------------
# fill down, copy and paste
# ---------------------------------------------------------------------------

def _splitLastNumber(name : str):
    """(text before, digits, text after) for the last number, or None."""
    match = _LAST_NUMBER.search(name)
    if match is None:
        return None
    return name[:match.start(1)], match.group(1), name[match.end(1):]


def filledNames(names : list) -> list:
    """The names fill down gives to a run of buttons.

    The last number in the first name goes up by 1 for each button and keeps
    its zero padding: d10_plen_01 is followed by d10_plen_02. If the first two
    of three or more names differ only in that number, they set the step and
    both are kept. A name with no number is copied as it is.

        Params:
            names (list): the names the buttons have now, top to bottom
        Raises:
            ValueError: if a number would go below 0
    """
    first = _splitLastNumber(names[0])
    if first is None:
        return [names[0]] * len(names)
    before, digits, after = first
    start, step, padded = int(digits), 1, [digits]
    kept = 1
    if len(names) > 2:
        second = _splitLastNumber(names[1])
        if (
            second is not None
            and (second[0], second[2]) == (before, after)
            and int(second[1]) != start
        ):
            step = int(second[1]) - start
            padded.append(second[1])
            kept = 2
    width = max((len(d) for d in padded if d.startswith("0")), default=1)
    if start + step * (len(names) - 1) < 0:
        raise ValueError(
            "The first two names set the step, and it takes the number below 0. "
            "To count up by 1, fill down over the first two names first."
        )
    return names[:kept] + [
        f"{before}{start + step * i:0{width}d}{after}"
        for i in range(kept, len(names))
    ]


def filledDown(rows : tuple, selected : list, columns : list) -> tuple:
    """The rows with the selected cells filled from the top selected row.

        Raises:
            ValueError: if the names cannot be numbered or a cell cannot hold
                its value. Nothing is filled then.
    """
    new = list(rows)
    for column in columns:
        texts = [cellText(rows[r], column) for r in selected]
        if column == NAME:
            texts = filledNames(texts)
        else:
            texts = [texts[0]] * len(texts)
        for r, text in zip(selected, texts):
            try:
                new[r] = withCellText(new[r], column, text, RADIUS in columns)
            except ValueError as e:
                raise ValueError(
                    f"Row {r + 1}, {COLUMNS[column]}: {e} Nothing was filled."
                ) from None
    return tuple(new)


def blockText(rows : tuple, selected : list, columns : list) -> str:
    """The selected cells as tab-separated text, the form spreadsheets use."""
    out = io.StringIO()
    csv.writer(out, "excel-tab", lineterminator="\n").writerows(
        [cellText(rows[r], c) for c in columns] for r in selected
    )
    return out.getvalue()


def pasted(rows : tuple, selected : list, columns : list, text : str) -> tuple:
    """The rows with copied text pasted into the selected cells.

    The text goes in at the top left of the selection. If the selection is a
    whole number of copies of it, every copy is filled, so one color can be
    pasted onto ten buttons.

        Raises:
            ValueError: if the text does not fit or a cell cannot hold its
                part of it. Nothing is pasted then.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip("\n"):
        raise ValueError("There is nothing to paste.")
    # a shape with thousands of points is longer than csv's default limit
    limit = csv.field_size_limit(max(csv.field_size_limit(), len(text)))
    try:
        # an empty cell in one copied column is an empty line, which csv reads
        # as a row with no cells
        # strict, or a quotation mark that is never closed joins all the rows
        # after it into one cell
        lines = csv.reader(io.StringIO(text), "excel-tab", strict=True)
        block = [line or [""] for line in lines]
    except csv.Error:
        raise ValueError(
            "The copied text has an unmatched quotation mark. Nothing was pasted."
        ) from None
    finally:
        csv.field_size_limit(limit)
    width = max(len(line) for line in block)
    if any(len(line) != width for line in block):
        raise ValueError("The copied rows have different numbers of cells. Nothing was pasted.")
    height = len(block)
    if len(selected) % height or len(columns) % width:
        selected = list(range(selected[0], selected[0] + height))
        columns = list(range(columns[0], columns[0] + width))
        if selected[-1] >= len(rows) or columns[-1] >= len(COLUMNS):
            raise ValueError(
                "The copied cells reach past the end of the table. Nothing was pasted."
            )
    new = list(rows)
    for i, r in enumerate(selected):
        for j, c in enumerate(columns):
            cell = block[i % height][j % width]
            try:
                new[r] = withCellText(new[r], c, cell, RADIUS in columns)
            except ValueError as e:
                raise ValueError(
                    f"Row {r + 1}, {COLUMNS[c]}: {e} Nothing was pasted."
                ) from None
    return tuple(new)


# ---------------------------------------------------------------------------
# the widgets
# ---------------------------------------------------------------------------

SWATCH = QSize(36, 18)


def _swatch(color) -> QPixmap:
    pixmap = QPixmap(SWATCH)
    pixmap.fill(QColor(*color))
    painter = QPainter(pixmap)
    painter.setPen(QColor(128, 128, 128))
    painter.drawRect(0, 0, SWATCH.width() - 1, SWATCH.height() - 1)
    painter.end()
    return pixmap


class PaletteModel(QAbstractTableModel):

    # the rows after an edit in a cell, and what the edit was
    edited = Signal(object, str)
    # why a cell did not take what was typed
    refused = Signal(str)

    def __init__(self, rows : tuple, parent=None):
        super().__init__(parent)
        self.rows = tuple(rows)

    def setRows(self, rows : tuple):
        """Show these rows. A table of the same length keeps its selection."""
        rows = tuple(rows)
        if len(rows) != len(self.rows):
            self.beginResetModel()
            self.rows = rows
            self.endResetModel()
        elif rows and rows != self.rows:
            self.rows = rows
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(rows) - 1, len(COLUMNS) - 1)
            )

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return COLUMNS[section] if orientation == Qt.Horizontal else str(section + 1)
        return None

    def flags(self, index):
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() not in (COLOR, SHAPE):  # these two open a dialog
            flags |= Qt.ItemIsEditable
        return flags

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        trace, column = self.rows[index.row()], index.column()
        if role == Qt.EditRole:
            return cellText(trace, column)
        if role == Qt.DisplayRole and column not in (COLOR, SHAPE):
            return cellText(trace, column)
        if role == Qt.DecorationRole and column == COLOR:
            return _swatch(trace.color)
        if role == Qt.DecorationRole and column == SHAPE:
            shape = unitShape(trace)
            return shapeToIcon(shape, SWATCH.height()) if shape else None
        if role in (Qt.ToolTipRole, Qt.AccessibleTextRole) and column == COLOR:
            return ", ".join(str(c) for c in trace.color)
        return None

    def setData(self, index, text, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        r, column = index.row(), index.column()
        try:
            new = withCellText(self.rows[r], column, text)
        except ValueError as e:
            self.refused.emit(f"{e} The cell keeps its old value.")
            return False
        if new is not self.rows[r]:
            rows = self.rows[:r] + (new,) + self.rows[r + 1:]
            self.edited.emit(rows, f"Edit {COLUMNS[column]}")
        return True


class PaletteDelegate(QStyledItemDelegate):
    """Line edits for text, a dropdown for the two fill columns."""

    def __init__(self, parent):
        super().__init__(parent)
        self.open_editor = None

    def createEditor(self, parent, option, index):
        if index.column() in OPTIONS:
            editor = QComboBox(parent)
            editor.addItems(OPTIONS[index.column()])
            # one pick is the whole edit
            editor.activated.connect(lambda _: self.finish())
            QTimer.singleShot(0, editor, editor.showPopup)
        else:
            editor = super().createEditor(parent, option, index)
        self.open_editor = editor
        return editor

    def destroyEditor(self, editor, index):
        if editor is self.open_editor:
            self.open_editor = None
        super().destroyEditor(editor, index)

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox):
            editor.setCurrentText(index.data(Qt.EditRole))
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText())
        else:
            super().setModelData(editor, model, index)

    def isLeaving(self) -> bool:
        """True while a cell is read because the user went somewhere else,
        such as to the OK button, rather than pressed Enter in it."""
        return self.open_editor is None or not self.open_editor.hasFocus()

    def finish(self):
        """Take what is in the open editor and close it."""
        editor = self.open_editor
        if editor is not None:
            self.open_editor = None
            self.commitData.emit(editor)
            self.closeEditor.emit(editor)


class PaletteTable(QTableView):

    def __init__(self, rows : tuple, parent=None):
        """Create the table of one palette."""
        super().__init__(parent)
        self.setModel(PaletteModel(rows, self))
        self.delegate = PaletteDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed
        )
        self.setIconSize(SWATCH)
        self.setAlternatingRowColors(True)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(NAME, QHeaderView.Stretch)
        header.setMinimumSectionSize(60)
        self.doubleClicked.connect(self.pickCell)
        self.setCurrentIndex(self.model().index(0, 0))

    def selectedBlock(self):
        """The selected rows and columns, top to bottom and left to right.

            Returns:
                (tuple): two lists, or None if the selected cells do not make
                    a full rectangle once the rows and columns between them
                    are left out
        """
        cells = {(i.row(), i.column()) for i in self.selectedIndexes()}
        rows = sorted({r for r, _ in cells})
        columns = sorted({c for _, c in cells})
        if not cells or len(cells) != len(rows) * len(columns):
            return None
        return rows, columns

    def keyPressEvent(self, event):
        """Enter edits the cell. Left to Qt, it presses OK on Windows and
        Linux and closes the dialog."""
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            index = self.currentIndex()
            if index.isValid() and self.state() != QAbstractItemView.EditingState:
                if index.column() in (COLOR, SHAPE):
                    self.pickCell(index)
                else:
                    self.edit(index)
            event.accept()
            return
        super().keyPressEvent(event)

    def pickCell(self, index):
        """Open the color or shape dialog for a cell of that column."""
        trace = self.model().rows[index.row()]
        if index.column() == COLOR:
            # the button is never shown: it holds the color dialog
            button = ColorButton(tuple(trace.color), self)
            button.hide()
            button.selectColor()
            if button.picked:
                self.model().setData(index, " ".join(str(c) for c in button.getColor()))
            button.deleteLater()
        elif index.column() == SHAPE:
            points, confirmed = ShapesDialog(self).exec()
            if confirmed:
                picked = Trace("shape", (0, 0, 0))
                picked.points = list(points)
                self.model().setData(index, cellText(picked, SHAPE))
