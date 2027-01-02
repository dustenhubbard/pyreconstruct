"""The side view: a panel that shows cuts down through the stack.

It reads and draws. Nothing in it changes the series, the field's view or a
file, but for the buttons that call what the menus call: Unlock section,
Deselect traces and Make alignment. A click on a row moves the field to that
section through changeSection, with all that paging does: a drawing under way
ends and edits are written to the working files.

While an alignment is planned around an object (align_panel.py), the right
column shows what it would give: each section gets one transform more, under a
name of its own (PREVIEW), in the copies that are read and nowhere else.
"""

import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QImage, QPainter, QPalette, QPen, QPolygonF, QTransform, qGray
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyleOptionFocusRect,
    QVBoxLayout,
    QWidget,
)

from PyReconstruct.modules.backend.view.side_view import (
    ALONG_X,
    ALONG_Y,
    COLUMNS,
    IMAGE_MEMORY,
    MAX_READERS,
    Cut,
    Row,
    crossings,
    fromCenter,
    imageBytes,
    imageKey,
    movedSource,
    objectOutlines,
    outlineCenter,
    placeKey,
    readRows,
    rowSource,
    sectionSources,
    slidRow,
)
from PyReconstruct.modules.datatypes import Transform, section_map
from PyReconstruct.modules.gui.popup.align_panel import AlignPanel, SteadyBar
from PyReconstruct.modules.gui.popup.armed_button import ArmedButton
from PyReconstruct.modules.gui.table.copy_table_widget import ARROW_KEYS

NO_ALIGNMENT = "No comparison"
# the name of the alignment that is only planned, which no real one can have
PREVIEW = "\0preview"
# microns: what a section file keeps of a point, and more
LAST_DIGIT = 1e-6
# a new cut shows this many sections on each side of the current one at most
SECTIONS_EACH_SIDE = 50
# and this many past each end of the object
SECTIONS_PAST_OBJECT = 5
DEFAULT_WIDTH = 10.0
# None fits the panel's height
STRETCHES = (None, 1, 2, 3, 5, 10, 20)
# the least height of a row when they fit the panel, so each can be clicked
LEAST_ROW = 4
# or this, where that shows all of the one cut there is room for
LOWEST_ROW = 3
# and the most pixels a picture grows to so that a thin section can be clicked
MOST_HEIGHT = 8000
# the panel's first width: a share of the main window's, within these
SHARE, NARROWEST, WIDEST = 0.4, 380, 640
# more rows than this to read again get a progress bar
READ_QUIETLY = 8
# milliseconds without a change before the panel reads again
SETTLE = 250

GAP = QColor(58, 84, 122)
UNREAD = QColor(90, 90, 90)
PATTERN = QColor(205, 205, 205)
# for a row that the user canceled: it is not read until they ask
CANCELED = "canceled"
# why Align around object is off: only showSelection turns it on
NO_OBJECT = "This side view shows no object. Select a trace, then choose Side view again."
# with more jumps than this, only the selected one has its line across
LINES_ACROSS = 8
CUT_NAMES = {ALONG_X: "Left–right cut", ALONG_Y: "Up–down cut"}


def tickStep(span : float, count : int) -> float:
    """A round step (1, 2 or 5 times a power of ten) that puts about `count`
    ticks in `span`."""
    raw = span / max(1, count)
    power = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5):
        if raw <= m * power * 1.0001:
            return m * power
    return 10 * power


def rowKey(source, cut) -> tuple:
    """What a section's row of a cut shows. The row stays right while this is
    the same."""
    return imageKey(source), placeKey(source, [cut.alignment]), cut


def sameItems(a, b) -> bool:
    """True if two lists hold the very same objects, in order."""
    return a is not None and b is not None and len(a) == len(b) and all(x is y for x, y in zip(a, b))


def sameOutlines(a : list, b : list, within=0) -> bool:
    """True if two lists of outlines (objectOutlines) have the same points,
    but for this many microns."""
    return len(a) == len(b) and all(
        p_closed == q_closed and p.shape == q.shape and np.allclose(p, q, 0, within)
        for (p, p_closed), (q, q_closed) in zip(a, b)
    )


@dataclass
class DrawnOutlines:
    """The object's outlines that a row's marks were made from, and what they
    were read from, taken together."""
    outlines : list
    measured : list       # the series data's items for them, or None if not known
    file : tuple = None   # the state of the file they were read from, if one was
    problem : str = ""    # why there are none


@lru_cache(maxsize=None)
def _patterns() -> tuple:
    """The brushes for no image (slanted lines) and for a row that is not read
    yet (dots), which tell the two apart from tissue without their color."""
    brushes = []
    for ground in (GAP, UNREAD):
        # twice the size it is drawn at, for a screen with small pixels
        tile = QImage(16, 16, QImage.Format_RGB32)
        tile.fill(ground)
        painter = QPainter(tile)
        painter.setRenderHint(QPainter.Antialiasing)
        if ground is GAP:
            painter.setPen(QPen(PATTERN, 2))
            for x in (-16, 0, 16):
                painter.drawLine(QPointF(x - 2, 18), QPointF(x + 18, -2))
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(PATTERN)
            painter.drawEllipse(QPointF(8, 8), 2.2, 2.2)
        painter.end()
        brush = QBrush(tile)
        brush.setTransform(QTransform.fromScale(0.5, 0.5))
        brushes.append(brush)
    return tuple(brushes)


class SectionClicks(QWidget):
    """A widget that shows sections, and tells which one is clicked."""

    hovered = Signal(str)
    clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.pressed = None  # where the button went down, and the section there

    def sectionAt(self, at : QPointF):
        """The number of the section that is shown at a point, or None."""
        raise NotImplementedError

    def leaveEvent(self, event):
        self.hovered.emit("")

    def mousePressEvent(self, event):
        self.pressed = event.position(), self.sectionAt(event.position())

    def mouseReleaseEvent(self, event):
        """Go to the section that was pressed, if it is still shown there. The
        pointer can move a little: a row can be one line high."""
        if event.button() != Qt.LeftButton or self.pressed is None:
            return
        (at, n), self.pressed = self.pressed, None
        if (event.position() - at).manhattanLength() >= QApplication.startDragDistance():
            at = event.position()
        if n is not None and self.sectionAt(at) == n:
            self.clicked.emit(n)


class CutPicture(SectionClicks):
    """One cut: a row for each section, the first section at the top."""

    AXIS = 22

    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(116)
        self.color = QColor(255, 255, 0)
        self.show_marks = True
        self.stretch = 1     # None fits `room`
        self.room = 0        # the height there is for the rows
        self.least_row = LEAST_ROW
        self.current = None  # the section the field shows
        self.jumps = []      # the jumps to mark (align_panel.Jump)
        self.setCut(None, [], [])

    def setCut(self, cut, numbers : list, thicknesses : list):
        """Show an empty cut through these sections, to be filled by setRow."""
        self.cut = cut
        self.numbers = numbers
        self.rows = [None] * len(numbers)
        self.marks = [[] for _ in numbers]
        # as drawn: gray where there is image, clear where there is none
        self.pixels = np.zeros((len(numbers), COLUMNS), np.uint32)
        self.setThicknesses(thicknesses)

    def setThicknesses(self, thicknesses : list):
        """Make the rows as high as these sections are thick. What they show
        stays."""
        self.edges = np.concatenate([[0.0], np.cumsum(thicknesses)])
        self.thinnest = min((t for t in thicknesses if t > 0), default=0)
        self.fitHeight()
        self.update()

    def setRow(self, index : int, row, marks : list):
        """Show a section's row, or None for one that is not read."""
        self.rows[index] = row
        self.marks[index] = marks
        if row is None:
            self.pixels[index] = 0
        else:
            gray = row.values.astype(np.uint32)
            self.pixels[index] = np.where(row.inside, 0xFF000000 | gray << 16 | gray << 8 | gray, 0)
        self.update()

    def setMarks(self, index : int, marks : list):
        self.marks[index] = marks
        self.update()

    def hasGap(self) -> bool:
        """True if a row that is read has no image somewhere."""
        return any(row is not None and not row.inside.all() for row in self.rows)

    def setStretch(self, stretch):
        self.stretch = stretch
        self.fitHeight()
        self.update()

    def setRoom(self, room : int, least_row=LEAST_ROW):
        """Say how high the rows may be together when they fit the panel, and
        how low one may be."""
        self.room, self.least_row = room, least_row
        self.fitHeight()
        self.update()

    def setCurrent(self, n) -> bool:
        """Mark the row of the section the field shows, if there is one, and
        say if that is another row."""
        if n == self.current:
            return False
        self.current = n
        self.update()
        return True

    def setJumps(self, jumps : list):
        """Mark the jumps of the object, each above its first section."""
        if jumps != self.jumps:
            self.jumps = jumps
            self.update()

    def setMarkColor(self, color : QColor):
        self.color = color
        self.update()

    def setMarksShown(self, shown : bool):
        self.show_marks = shown
        self.update()

    def pictureWidth(self) -> int:
        return max(1, self.width())

    def toScale(self) -> float:
        """Screen pixels per micron across the picture."""
        return self.pictureWidth() / self.cut.width if self.cut is not None else 1.0

    def rowScale(self) -> float:
        """Screen pixels per micron of section thickness."""
        if self.cut is None or self.stretch is None:
            return self.fitScale()
        return self.toScale() * self.stretch

    def fitScale(self) -> float:
        """What rowScale is when the rows fit the panel."""
        return self._scaleFor(self.room, self.least_row)

    def _scaleFor(self, room : int, least_row : int) -> float:
        to_scale = self.toScale()
        if self.cut is None or self.edges[-1] <= 0:
            return to_scale
        high = max(room, least_row * len(self.numbers))
        # a section much thinner than the others still gets a pixel to click
        high = max(high, min(self.edges[-1] / self.thinnest, MOST_HEIGHT))
        # never flatter than to scale: that would hide a step
        return max(to_scale, high / self.edges[-1])

    def fitTimes(self) -> str:
        """How many times higher than to scale the rows are when they fit the
        panel, or ""."""
        text = f"{self.fitScale() / self.toScale():.1f}".removesuffix(".0")
        return "" if text == "1" else text

    def fitHeight(self):
        self.setFixedHeight(self._high(self.rowScale()))

    def leastHeight(self, least_row=LEAST_ROW) -> int:
        """How high it is with no room to fill, if a row may be this low."""
        return self._high(self._scaleFor(0, least_row) if self.stretch is None else self.rowScale())

    def _high(self, scale : float) -> int:
        return self.AXIS + max(1, round(self.edges[-1] * scale))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitHeight()
        self.resized.emit()

    def rowMiddles(self) -> np.ndarray:
        """The height in the widget of the middle of each row."""
        return self.AXIS + (self.edges[:-1] + self.edges[1:]) / 2 * self.rowScale()

    def _lineAt(self, y : float) -> float:
        """The window's line of device pixels at a height in the widget. With a
        screen scale such as 125% the widget may start between two lines."""
        return self.mapTo(self.window(), QPointF(0, y)).y() * self.devicePixelRatioF()

    def _rowsOnLines(self, lines):
        """The row each of the window's lines of device pixels shows: the one
        under the line's middle. Drawing and clicking both ask here, so a click
        goes to the row that is seen."""
        depth = (lines + 0.5 - self._lineAt(self.AXIS)) / self.devicePixelRatioF() / self.rowScale()
        rows = np.searchsorted(self.edges, depth, side="right") - 1
        return np.clip(rows, 0, len(self.numbers) - 1)

    def rowAt(self, y : float):
        """The row at a height in the widget, or None."""
        if not self.numbers or not self.AXIS <= y < self.height():
            return None
        # a click on a line comes as its height in points, rounded
        return int(self._rowsOnLines(math.floor(self._lineAt(y) + 1e-6)))

    def describe(self, x : float, y : float) -> str:
        """What is under a point: the section, how far from the cut's center,
        and why there is no image when there is none."""
        index = self.rowAt(y)
        if index is None:
            return ""
        at = x / self.pictureWidth()
        away = (at - 0.5) * self.cut.width
        text = f"Section {self.numbers[index]}, {away:+.2f} µm from the center"
        row = self.rows[index]
        if row is None:
            text += " (not read)"
        elif not row.inside[min(COLUMNS - 1, max(0, int(at * COLUMNS)))]:
            text += f" ({row.problem or 'outside the image'})"
        return text

    def mouseMoveEvent(self, event):
        self.hovered.emit(self.describe(event.position().x(), event.position().y()))

    def sectionAt(self, at):
        index = self.rowAt(at.y())
        return self.numbers[index] if index is not None else None

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.numbers:
            self.paintRows(painter, event.rect())
            if self.show_marks:
                self.paintMarks(painter, event.rect())
            self.paintDistances(painter)
            self.paintCurrent(painter)
            self.paintJumps(painter)
        painter.end()

    def paintRows(self, painter, rect):
        first = math.floor(self._lineAt(max(self.AXIS, rect.top())) + 1e-6)
        end = math.ceil(self._lineAt(min(rect.bottom() + 1, self.height())) - 1e-6)
        if end <= first:
            return
        rows = self._rowsOnLines(np.arange(first, end))
        ratio, top, wide = self.devicePixelRatioF(), self._lineAt(0), self.pictureWidth()

        def lines(start, stop):
            """The place of these of the lines, whole ones."""
            return QRectF(0, (first + start - top) / ratio, wide, (stop - start) / ratio)

        no_image, unread = _patterns()
        painter.fillRect(lines(0, end - first), no_image)
        waits = np.array([row is None for row in self.rows])[rows]
        turns = np.flatnonzero(np.diff(np.concatenate([[False], waits, [False]])))
        for start, stop in zip(turns[::2], turns[1::2]):
            painter.fillRect(lines(int(start), int(stop)), unread)
        # over them, clear where there is no image. On whole lines, so each is
        # drawn from one row
        pixels = np.ascontiguousarray(self.pixels[rows])
        image = QImage(pixels.data, COLUMNS, end - first, COLUMNS * 4, QImage.Format_ARGB32)
        painter.drawImage(lines(0, end - first), image)

    def paintMarks(self, painter, rect):
        scale = self.rowScale()
        lines = []
        for i, marks in enumerate(self.marks):
            y0, y1 = (self.AXIS + e * scale for e in self.edges[i:i + 2])
            if y1 < rect.top() or y0 > rect.bottom():
                continue
            for away in marks:
                x = (away / self.cut.width + 0.5) * self.pictureWidth()
                lines.append((QPointF(x, y0), QPointF(x, max(y1, y0 + 2))))
        # an edge of the other tone, so the line shows on any gray
        edge = QColor(0, 0, 0, 200) if self.color.lightness() > 90 else QColor(255, 255, 255, 200)
        for color, wide in ((edge, 4), (self.color, 2)):
            painter.setPen(QPen(color, wide, Qt.SolidLine, Qt.FlatCap))
            for ends in lines:
                painter.drawLine(*ends)

    def paintCurrent(self, painter):
        """A thin line across at the section the field shows."""
        if self.current not in self.numbers:
            return
        y = math.floor(self.rowMiddles()[self.numbers.index(self.current)])
        painter.fillRect(QRectF(0, y - 1, self.width(), 3), QColor(0, 0, 0, 90))
        painter.fillRect(QRectF(0, y, self.width(), 1), QColor(255, 255, 255))

    def paintJumps(self, painter):
        """A line across at each jump, with its size: solid if the jump is to
        be removed, dashed if it is kept."""
        shown = [jump for jump in self.jumps if jump.section in self.numbers]
        few = len(shown) <= LINES_ACROSS
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        font = painter.font()
        font.setPixelSize(10)
        font.setBold(True)
        painter.setFont(font)
        measure, high = painter.fontMetrics().horizontalAdvance, 14
        labels = []
        for jump in shown:
            y = round(self.AXIS + self.edges[self.numbers.index(jump.section)] * self.rowScale())
            across = few or jump.selected
            style = Qt.SolidLine if jump.removed else Qt.DashLine
            left = 0 if across else self.width() - 14
            thick = 3 if jump.selected else 2
            painter.setPen(QPen(QColor(255, 255, 255, 170), thick + 2, Qt.SolidLine, Qt.FlatCap))
            painter.drawLine(QPointF(left, y), QPointF(self.width(), y))
            painter.setPen(QPen(QColor(15, 15, 15), thick, style, Qt.FlatCap))
            painter.drawLine(QPointF(left, y), QPointF(self.width(), y))
            if across:
                labels.append((jump, min(max(y, self.AXIS + high / 2), self.height() - high / 2)))
        # over the lines, each beside those too close to it. With no room left
        # it is only in the list, but never the one that is selected
        boxes = []
        for jump, at in sorted(labels, key=lambda label: not label[0].selected):
            text = f"{jump.size:.2f}"
            if measure(text) + 12 > self.width():
                text = f"{jump.size:.0e}"
            wide = measure(text) + 10
            box = QRectF(self.width() - wide - 2, at - high / 2, wide, high)
            while hit := [other for other in boxes if box.intersects(other)]:
                box.moveRight(hit[0].left() - 2)
            if boxes and box.left() < 0:
                continue
            boxes.append(box)
            dark, light = QColor(15, 15, 15), QColor(255, 255, 255)
            painter.setPen(QPen(light if jump.removed else dark, 1))
            painter.setBrush(dark if jump.removed else light)
            painter.drawRoundedRect(box, high / 2, high / 2)
            painter.setPen(light if jump.removed else dark)
            painter.drawText(box, Qt.AlignCenter, text)
        painter.restore()

    def paintDistances(self, painter):
        painter.setPen(self.palette().windowText().color())
        half = self.cut.width / 2
        step = tickStep(self.cut.width, max(2, self.pictureWidth() // 90))
        for k in range(-int(half / step), int(half / step) + 1):
            x = (k * step / self.cut.width + 0.5) * self.pictureWidth()
            painter.drawLine(QPointF(x, self.AXIS - 4), QPointF(x, self.AXIS - 1))
            text = f"{k * step:g} µm" if k == 0 else f"{k * step:+g}"
            wide = painter.fontMetrics().horizontalAdvance(text)
            left = min(max(x - wide / 2, 0), self.width() - wide)
            painter.drawText(QPointF(left, self.AXIS - 7), text)


class SectionNumbers(SectionClicks):
    """The section numbers beside a pair of pictures, whose rows are at the
    same heights, with an arrow at the section the field shows."""

    ARROW = 11  # the lane at the left that is the arrow's own
    TICK = 7    # and the one at the right that is the row's own

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.picture = None  # the one it takes the rows from
        self.kept = None     # the first and last section that stay in place
        self.describe = lambda n: f"Section {n}"
        self.setFixedWidth(self.widthFor(0))

    def boldFont(self):
        font = self.font()
        font.setBold(True)
        return font

    def widthFor(self, last : int) -> int:
        """The width that numbers up to this one need."""
        return self.ARROW + QFontMetrics(self.boldFont()).horizontalAdvance("0" * max(2, len(str(last)))) + 12

    def setPicture(self, picture):
        self.picture = picture
        self.update()

    def setKept(self, kept):
        """Mark a group of sections with a bar, or none."""
        if kept != self.kept:
            self.kept = kept
            self.update()

    def shownNumbers(self) -> list:
        """The numbers to print, as (number, height of its middle, height of
        its row's middle): round ones, and always the current section's. One
        that would touch that is left out."""
        picture = self.picture
        if picture is None or not picture.numbers:
            return []
        high = self.fontMetrics().height()
        room = picture.height() - picture.AXIS
        step = max(1, round(tickStep(len(picture.numbers), int(room // (high * 1.6)))))
        middles = picture.rowMiddles()
        # whole, also beside a thin row at the end
        printed = np.minimum(middles, picture.height() - high / 2)
        here = None
        if picture.current in picture.numbers:
            here = printed[picture.numbers.index(picture.current)]
        shown = []
        last = -math.inf
        for n, y, row in zip(picture.numbers, printed.tolist(), middles.tolist()):
            if n == picture.current:
                shown.append((n, y, row))
            elif n % step == 0 and y - last >= high and (here is None or abs(y - here) >= high):
                shown.append((n, y, row))
                last = y
        return shown

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = self.palette().windowText().color()
        painter.setPen(color)
        for n, y, row in self.shownNumbers():
            current = n == self.picture.current
            painter.setFont(self.boldFont() if current else self.font())
            painter.drawText(self.labelRect(y), Qt.AlignRight | Qt.AlignVCenter, str(n))
            line = math.floor(row) + 0.5
            painter.drawLine(QPointF(self.width() - 4, line), QPointF(self.width(), line))
            if current:
                # its tip is at the row, and all of it above the end
                back = min(line, self.picture.height() - 6)
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([
                    QPointF(self.ARROW - 1, line), QPointF(1, back - 5.5), QPointF(1, back + 5.5),
                ]))
                painter.restore()
        self.paintKept(painter)
        painter.end()

    def labelRect(self, y : float) -> QRectF:
        """Where the number with its middle at this height is printed."""
        high = self.fontMetrics().height()
        return QRectF(self.ARROW, y - high / 2, self.width() - self.ARROW - self.TICK, high)

    def sectionAt(self, at):
        """The one whose number is printed there, its arrow's lane included, or
        else the one whose row is at that height. A number is as high as many
        thin rows, and can be printed above its own."""
        for n, y, _ in self.shownNumbers():
            if self.labelRect(y).adjusted(-self.ARROW, 0, 0, 0).contains(at):
                return n
        return self.picture.sectionAt(at) if self.picture is not None else None

    def mouseMoveEvent(self, event):
        n = self.sectionAt(event.position())
        self.hovered.emit(self.describe(n) if n is not None else "")

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.meant = self.pressed and self.pressed[1] is not None and self.describe(self.pressed[1])

    def mouseReleaseEvent(self, event):
        if self.pressed and self.pressed[1] is not None and self.describe(self.pressed[1]) != self.meant:
            self.pressed = None  # a click does something else there by now
        super().mouseReleaseEvent(event)

    def paintKept(self, painter):
        """A bar beside the sections that stay in place."""
        picture = self.picture
        if self.kept is None or picture is None:
            return
        rows = [i for i, n in enumerate(picture.numbers) if self.kept[0] <= n <= self.kept[1]]
        if rows:
            top, bottom = (
                picture.AXIS + picture.edges[i] * picture.rowScale() for i in (rows[0], rows[-1] + 1)
            )
            painter.setPen(Qt.NoPen)
            # not Highlight, which is pale on a Mac, and gray in the background
            painter.setBrush(self.palette().color(QPalette.Active, QPalette.Accent))
            painter.drawRoundedRect(QRectF(self.width() - 5, top + 1, 4, max(2, bottom - top - 2)), 2, 2)


class Disclosure(QAbstractButton):
    """A line of text with a triangle, that shows and hides what is below it.
    Closed at first."""

    TRIANGLE = 14  # its lane at the left

    def __init__(self, text : str, content : QWidget):
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.content = content
        content.hide()
        self.toggled.connect(content.setVisible)

    def sizeHint(self):
        text = self.fontMetrics().size(Qt.TextSingleLine, self.text())
        return QSize(self.TRIANGLE + text.width() + 6, text.height() + 4)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = self.palette().windowText().color()
        x, y = 4.5, self.height() / 2
        corners = [(-3.5, -2), (3.5, -2), (0, 3)] if self.isChecked() else [(-2, -3.5), (-2, 3.5), (3, 0)]
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in corners]))
        painter.setPen(color)
        painter.drawText(self.rect().adjusted(self.TRIANGLE, 0, 0, 0), Qt.AlignVCenter, self.text())
        if self.hasFocus():
            option = QStyleOptionFocusRect()
            option.initFrom(self)
            self.style().drawPrimitive(QStyle.PE_FrameFocusRect, option, painter, self)
        painter.end()


class PictureBar(QScrollBar):
    """The scroll bar of the pictures: always seen while there is more, and an
    empty strip while there is not."""

    def __init__(self):
        super().__init__(Qt.Vertical)
        self.steady = SteadyBar()
        self.setStyle(self.steady)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    def paintEvent(self, event):
        if self.maximum() > self.minimum():
            super().paintEvent(event)


class CutButton(QAbstractButton):
    """The title of a cut, to show that one: filled if it is shown. As low as a
    title, and a style's own button can look the same on and off."""

    def __init__(self, text : str):
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)  # a click leaves the keys in the list

    def sizeHint(self):
        text = self.fontMetrics().size(Qt.TextSingleLine, self.text())
        return QSize(text.width() + 20, text.height() + 6)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        text = self.palette().windowText().color()
        edge, fill = QColor(text), QColor(Qt.transparent)
        edge.setAlpha(110)
        if self.isChecked():
            edge = fill = self.palette().color(QPalette.Active, QPalette.Accent)
            # whichever is the easier to read on any accent color
            text = QColor(Qt.black if qGray(fill.rgb()) > 150 else Qt.white)
        elif self.isDown():
            fill = QColor(text)
            fill.setAlpha(50)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(text)
        painter.drawText(box, Qt.AlignCenter, self.text())
        if self.hasFocus():
            option = QStyleOptionFocusRect()
            option.initFrom(self)
            self.style().drawPrimitive(QStyle.PE_FrameFocusRect, option, painter, self)
        painter.end()


def _sameTransforms(a : dict, b : dict) -> bool:
    return a.keys() == b.keys() and all(a[name].getList() == b[name].getList() for name in a)


class SideViewWindow(QDockWidget):
    """Cuts along x and along y through one place, in one or two alignments.
    A panel at the right of the field, that can also float or go left."""

    # (run, row index, source, picture keys, rows or None), sent by a thread
    rows_read = Signal(object)

    def __init__(self, mainwindow):
        super().__init__(mainwindow)
        self.setObjectName("side-view")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.rows_read.connect(self._showRows, Qt.QueuedConnection)
        self.mainwindow = mainwindow
        self.setWindowTitle("Side view")

        self.name = None          # the object, or None for the view's middle
        self.place = None         # where the cuts go through, in image pixels
        self.near = None          # on this section, or None once it is deleted
        self.near_file = None     # and its file, which it keeps when renumbered
        self.pins = {}            # alignment -> where it is cut (_pinCuts)
        self.marked = None        # the plan that the preview's marks are of
        self.unpinned = set()     # those that section had, and has no more
        self.wanted = [None, None]  # the alignments chosen, there or not
        self.names = None         # the alignments that the boxes list
        self.drawn = {}           # section number -> its DrawnOutlines
        self.files = {}           # section number -> its file, as last drawn
        self.range_files = {}     # and as the range counts them (_followRange)
        self.sources = {}         # what these have now, as last compared
        self.got = {}             # picture key -> what each row shows (rowKey),
                                  # None if it is to be read, or CANCELED
        self.columns = None       # the alignments of the two columns
        self.on = set()           # the sections to look for the object on
        self.problems = []        # what cannot be drawn
        self.canceled = ""        # what the last Cancel left out
        self.result = ""          # what the last read had to say
        # one pool for every read, so a read under way when the next one starts
        # still counts toward the limit
        self.readers = ThreadPoolExecutor(MAX_READERS, thread_name_prefix="side-view")
        self.stopped = threading.Event()  # set once that read is over
        self.stopped.set()
        self.waiting = set()      # rows it has still to read
        self.asked = 0            # of so many
        self.jobs = {}            # row index -> the pictures it is read for
        self.paused = False       # the rest is to be read later (_pause)
        self.align = None         # the AlignPanel, while one is planned
        self.draft_files = {}     # and what it was made from
        self.draft = {}           # section number -> its DrawnOutlines there
        self.jump_axis = None     # the cut that shows the selected jump best
        self.clicked_cut = None   # the one whose title was clicked since, and
                                  # the alignment to copy then
        self.only = None          # the cut shown alone, where both do not fit
        self.news = ""            # what happened, until the next action here
        self.made = None          # what it was true for, if it can end elsewhere
        self.numbers = []         # the sections drawn, a row each
        self.rows = {}            # and each one by its file (_fileKey)
        self.cuts = {}
        self.drawn_with = None    # what the controls said then (_controls)
        self.told = None          # what the line on the arrow keys is about
        self.exposed = False      # False behind another panel's tab too
        self.redraw_waits = False  # for the panel to be seen again

        self._buildControls()
        self._buildPictures()

        self.redraw_timer = QTimer(self)
        self.redraw_timer.setSingleShot(True)
        self.redraw_timer.setInterval(SETTLE)
        self.redraw_timer.timeout.connect(self.redraw)
        self.update_timer = QTimer(self)
        self.update_timer.setSingleShot(True)
        self.update_timer.setInterval(SETTLE)
        self.update_timer.timeout.connect(self.readChanged)

        self.visibilityChanged.connect(self._setExposed)
        # the window's own menu of panels would bring it back as it was, with
        # another series' place in it. The Alignments menu opens it.
        self.toggleViewAction().setVisible(False)
        # dropped onto a list it shares the list's tabs, and Qt makes that tab
        # bar anew, without the close buttons
        self.tabs_timer = QTimer(self)
        self.tabs_timer.setSingleShot(True)
        self.tabs_timer.timeout.connect(
            lambda: self.mainwindow.field.table_manager._syncTitleBars()
        )
        for moved in (self.visibilityChanged, self.topLevelChanged, self.dockLocationChanged):
            moved.connect(lambda *_: self.tabs_timer.start())
        mainwindow.addDockWidget(Qt.RightDockWidgetArea, self)
        width = min(max(round(mainwindow.width() * SHARE), NARROWEST), WIDEST)
        mainwindow.resizeDocks([self], [width], Qt.Horizontal)

    @property
    def series(self):
        # never kept: the window outlives a series that is closed
        return self.mainwindow.series

    def _buildControls(self):
        self.left = QComboBox()
        self.right = QComboBox()
        for column, (box, side) in enumerate(((self.left, "left"), (self.right, "right"))):
            # a long name is cut short, not the panel made wide
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(6)
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            box.setToolTip(self._boxTip(side))
            box.setAccessibleName(f"Alignment on the {side}")
            box.currentIndexChanged.connect(lambda _, column=column: self._chooseAlignment(column))
        self.first = QSpinBox()
        self.last = QSpinBox()
        self.width_um = QDoubleSpinBox()
        self.width_um.setRange(0.1, 10000)
        self.width_um.setDecimals(1)
        self.width_um.setSuffix(" µm")
        self.width_um.setValue(DEFAULT_WIDTH)
        for box in (self.first, self.last, self.width_um):
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self.redrawSoon)
        self.stretch = QComboBox()
        for s in STRETCHES:
            self.stretch.addItem({None: "Fit panel", 1: "To scale"}.get(s, f"{s}×"), s)
        # its first item gets longer once it says how high the rows are
        self.stretch.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.stretch.setMinimumContentsLength(len("Fit panel (10.5×)"))
        self.stretch.currentIndexChanged.connect(self._applyLook)
        self.marks = QCheckBox("Show the object's trace")
        self.marks.setChecked(True)
        self.marks.toggled.connect(self._applyLook)
        self.redraw_button = QPushButton("Redraw")
        self.redraw_button.setToolTip(
            "Read the images, traces and alignments again, in the same place.\n"
            "To move the cuts, select a trace and choose Side view again."
        )
        self.redraw_button.clicked.connect(self._askRedraw)

        def labeled(text, *widgets):
            row = QHBoxLayout()
            row.setSpacing(6)
            label = QLabel(text)
            label.setBuddy(widgets[0])
            row.addWidget(label)
            for w in widgets:
                row.addWidget(w)
            return row

        self.options = QWidget()
        rows = QVBoxLayout(self.options)
        rows.setContentsMargins(18, 0, 0, 4)
        rows.setSpacing(4)
        for widgets in (
            (labeled("Sections", self.first, QLabel("to"), self.last), labeled("Width", self.width_um)),
            (labeled("Row height", self.stretch), None),
            (self.marks, self.redraw_button),
        ):
            row = QHBoxLayout()
            for i, w in enumerate(widgets):
                if i:
                    row.addStretch()
                if isinstance(w, QWidget):
                    row.addWidget(w)
                elif w is not None:
                    row.addLayout(w)
            rows.addLayout(row)
        self.options_button = Disclosure("View options", self.options)
        # which takes room from what is below
        self.options_button.toggled.connect(lambda: self.align is not None and self.align.showMore())
        self.align_button = ArmedButton("", self.mainwindow.field, keys=True)
        self.align_button.clicked.connect(self._alignShown)
        self.align_title = QLabel()
        font = self.align_title.font()
        font.setBold(True)
        self.align_title.setFont(font)
        for part in (self.align_button, self.align_title):
            part.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.align_title.hide()

    @staticmethod
    def _boxTip(side : str) -> str:
        return f"The alignment of the pictures on the {side}.\nThe field keeps its own."

    def _buildPictures(self):
        # once all of them have the width, the rows and the look they get: one
        # that changes alone would be compared with what the others had
        self.share_timer = QTimer(self)
        self.share_timer.setSingleShot(True)
        self.share_timer.setInterval(0)
        self.share_timer.timeout.connect(self._shareHeight)
        # once the pictures have their new heights
        self.jump_timer = QTimer(self)
        self.jump_timer.setSingleShot(True)
        self.jump_timer.setInterval(0)
        self.jump_timer.timeout.connect(self._showJumpRow)
        self.pictures = {}
        self.titles = {}
        self.choosers = {}  # the titles as buttons, where one cut is shown
        self.gutters = {}
        self.chooser = QWidget()
        pair = QHBoxLayout(self.chooser)
        pair.setSpacing(6)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)  # a style's own is not a number here: -1
        grid.setContentsMargins(0, 0, 0, 0)
        for axis in (ALONG_X, ALONG_Y):
            title = QLabel(CUT_NAMES[axis])
            font = title.font()
            font.setBold(True)
            title.setFont(font)
            title.setContentsMargins(0, 4, 0, 0)
            grid.addWidget(title, axis * 2, 1, 1, 2)
            gutter = SectionNumbers()
            gutter.hovered.connect(self._showStatus)
            gutter.clicked.connect(self._clickNumber)
            grid.addWidget(gutter, axis * 2 + 1, 0)
            self.titles[axis] = title
            self.gutters[axis] = gutter
            button = CutButton(CUT_NAMES[axis])
            button.clicked.connect(lambda _, axis=axis: self._showCut(axis))
            pair.addWidget(button)
            self.choosers[axis] = button
            for column in (0, 1):
                picture = CutPicture()
                picture.hovered.connect(self._showStatus)
                picture.clicked.connect(self.goToSection)
                picture.resized.connect(gutter.update)
                picture.resized.connect(self.share_timer.start)
                grid.addWidget(picture, axis * 2 + 1, column + 1, Qt.AlignTop)
                grid.setColumnStretch(column + 1, 1)
                self.pictures[column, axis] = picture
        pair.addStretch()
        self.chooser.hide()
        grid.setRowStretch(4, 1)
        content = QWidget()
        content.setLayout(grid)
        self.grid = grid
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        # its place is always there: a picture's height follows its width, so a
        # bar that comes and goes with the height could switch on and off without
        # end
        scroll.setVerticalScrollBar(PictureBar())
        # each row is at another place then
        scroll.verticalScrollBar().rangeChanged.connect(lambda *_: self.jump_timer.start())
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        # and none along the bottom: the panel is never narrower than two cuts
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        scroll.setMinimumWidth(content.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width())
        scroll.viewport().installEventFilter(self)
        self.scroll = scroll
        # its height is the same with the buttons as without, and decides if
        # they are there (_shareHeight)
        self.area = QWidget()
        area = QVBoxLayout(self.area)
        area.setContentsMargins(0, 0, 0, 0)
        area.setSpacing(0)
        area.addWidget(self.chooser)
        area.addWidget(scroll, 1)
        self.area.setMinimumSize(scroll.minimumWidth(), 120)

        # each box on top of its own pictures
        self.heads = QHBoxLayout()
        self.heads.setSpacing(grid.horizontalSpacing())
        self.before_label = QLabel("Before")
        self.before_label.setBuddy(self.left)
        self.preview_label = QLabel("Preview")
        font = self.preview_label.font()
        font.setBold(True)
        self.preview_label.setFont(font)
        for parts in ((self.before_label, self.left), (self.preview_label, self.right)):
            head = QWidget()
            row = QHBoxLayout(head)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(parts[0])
            row.addWidget(parts[1], 1)
            parts[0].hide()
            parts[1].setAttribute(Qt.WA_LayoutUsesWidgetRect)
            # as wide as its column, whatever is in it
            head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.heads.addWidget(head, 1)
        self.preview_label.setMinimumHeight(self.right.sizeHint().height())

        # what went wrong stays, whatever the pointer is on
        self.warning = QLabel()
        size = self.style().pixelMetric(QStyle.PM_SmallIconSize)
        self.warning.setPixmap(self.style().standardIcon(QStyle.SP_MessageBoxWarning).pixmap(size, size))
        self.message_label = QLabel()
        self.message_label.setTextFormat(Qt.PlainText)
        self.message_label.setWordWrap(True)  # a long message must not widen the window
        self.message = ""
        message = QHBoxLayout()
        message.addWidget(self.warning, 0, Qt.AlignTop)
        message.addWidget(self.message_label, 1)

        # what the arrow keys do, while they can move what is shown
        self.keys_label = QLabel()
        self.keys_label.setWordWrap(True)
        self.unlock_button = ArmedButton("Unlock section", self.mainwindow.field)
        self.unlock_button.clicked.connect(self._unlock)
        self.deselect_button = ArmedButton("Deselect traces", self.mainwindow.field)
        self.deselect_button.clicked.connect(self._deselect)
        self.keys_row = QWidget()
        keys = QHBoxLayout(self.keys_row)
        keys.setContentsMargins(0, 0, 0, 0)
        keys.addWidget(self.keys_label, 1)
        keys.addWidget(self.unlock_button)
        keys.addWidget(self.deselect_button)
        for button in (self.unlock_button, self.deselect_button):
            # without the space that a style adds around it
            button.setAttribute(Qt.WA_LayoutUsesWidgetRect)
        # as high with a button or two lines of text as without: paging must
        # not move the pictures
        self.keys_label.setText("\n")
        self.keys_row.setMinimumHeight(max(
            self.unlock_button.sizeHint().height(), self.keys_label.sizeHint().height(),
        ))
        self.keys_row.hide()

        self.status = QLabel()
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.hint = ""
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(140)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.setAttribute(Qt.WA_LayoutUsesWidgetRect)
        # and a read that starts must not move them either
        self.status.setMinimumHeight(self.cancel_button.sizeHint().height())
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.cancel_button)
        self.progress.hide()
        self.cancel_button.hide()

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 4, 4, 4)
        layout.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(self.options_button)
        top.addStretch()
        top.addWidget(self.align_button)
        top.addWidget(self.align_title)
        layout.addLayout(top)
        layout.addWidget(self.options)
        layout.addLayout(self.heads)
        layout.addWidget(self.area, 1)
        layout.addLayout(message)
        layout.addWidget(self.keys_row)
        layout.addLayout(bottom)
        self.setWidget(body)
        self.body = body
        self._say("")

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._shareHeight()
            self.jump_timer.start()
        return super().eventFilter(watched, event)

    def event(self, event):
        # a key that a box or a list here uses is not for the field: the window's
        # shortcuts would move a section with the arrow keys, or take the space
        if event.type() == QEvent.ShortcutOverride:
            used = self.focusWidget()
            takes_arrows = (QAbstractItemView, QAbstractSpinBox, QComboBox, QLineEdit)
            takes_space = (QAbstractButton, QAbstractItemView, QComboBox)
            if (event.key() in ARROW_KEYS and isinstance(used, takes_arrows)) or (
                event.key() == Qt.Key_Space and isinstance(used, takes_space)
            ):
                event.accept()
                return True
        return super().event(event)

    def _shareHeight(self):
        """Give the two cuts of a column the height the panel has for rows. If
        both do not fit while an alignment is planned, show one, with all of
        it. Only the size of the panel and the rows decide that, never what is
        shown now, so it cannot go back and forth."""
        high = self.area.height()
        titles = sum(title.sizeHint().height() for title in self.titles.values())
        room = (high - titles - 4 * self.grid.verticalSpacing()) // 2
        drawn = self._drawnPicture()
        only = None
        if self.align is not None and drawn is not None and drawn.leastHeight() > room:
            only = self._cutAlone()
            room = high - self.chooser.sizeHint().height()
        if only != self.only:
            self.only = only
            self._showCuts()
            self.jump_timer.start()
        # of the cut that is shown: the other one keeps the width it had then
        squeezed = only is not None and all(
            picture.leastHeight(LOWEST_ROW) <= room
            for (_, axis), picture in self.pictures.items() if axis == only and picture.cut is not None
        )
        room = max(0, room - CutPicture.AXIS)
        for picture in self.pictures.values():
            picture.setRoom(room, LOWEST_ROW if squeezed else LEAST_ROW)
        self._sayHeight()

    def _cutAlone(self) -> int:
        """The cut to show where there is room for one: the one whose title was
        clicked, until another jump or another alignment to copy is selected,
        or else the one that shows the selected jump best."""
        return self.clicked_cut[1] if self.clicked_cut is not None else self.jump_axis or ALONG_X

    def _drawnPicture(self):
        """A picture of a cut that is shown, which has the width they all get,
        or None."""
        axis = self.only or ALONG_X
        return next((p for (_, a), p in self.pictures.items() if a == axis and p.cut is not None), None)

    def _showCuts(self):
        """Show the pictures that there are cuts for: of one cut, or of both.
        One that is not shown is read and counted all the same."""
        for (column, axis), picture in self.pictures.items():
            there = self.columns is None or self.columns[column] is not None
            picture.setVisible(there and self.only in (None, axis))
        for axis in (ALONG_X, ALONG_Y):
            self.titles[axis].setVisible(self.only is None)
            self.gutters[axis].setVisible(self.only in (None, axis))
            self.choosers[axis].setChecked(axis == self.only)
        self.chooser.setVisible(self.only is not None)

    def _showCut(self, axis : int):
        """Show the cut whose title was clicked."""
        self.clicked_cut = self.align.source(), axis
        self._shareHeight()
        self.choosers[axis].setChecked(axis == self.only)  # a second click leaves it on
        self.jump_timer.start()

    def _placeHeads(self):
        self.heads.setContentsMargins(
            self.gutters[ALONG_X].width() + self.grid.horizontalSpacing(), 0,
            self.scroll.width() - self.scroll.viewport().width(), 0,
        )
        self.chooser.layout().setContentsMargins(self.heads.contentsMargins().left(), 2, 0, 2)

    def _sayHeight(self):
        """Say how high the rows are when they fit the panel, in the box that
        sets it."""
        drawn = self._drawnPicture()
        times = drawn.fitTimes() if drawn is not None else ""
        self.stretch.setItemText(0, f"Fit panel ({times}×)" if times else "Fit panel")

    # ------------------------------------------------------------------ what

    def showSelection(self, compare=None, trace=None, read=None):
        """Cut through the field's selected trace, or through the middle of
        its view when none is selected, and bring the window up. Only this
        chooses the place: until the next time, the cuts stay there.

            Params:
                compare (str): the alignment for the left side, if not the
                    one chosen here
                trace (Trace): a trace in the field to cut through, if not
                    the selected one
                read (ReadSections): the object as its files have it, to plan
                    an alignment around it
        """
        self._endRead()  # its rows are of the place before
        section = self.mainwindow.field.section
        self.near = section.n
        self.near_file = self.series.sections[section.n]
        if trace is None and section.selected_traces:
            trace = section.selected_traces[0]
        if trace is not None:
            self.name = trace.name
            color = QColor(*trace.color)
            x, y = outlineCenter([(np.array(list(trace.points), float), trace.closed)])
        else:
            self.name = None
            color = QColor(255, 255, 0)
            x, y, w, h = self.series.window
            x, y = section.tform.map(x + w / 2, y + h / 2, inverted=True)
        # in microns it would be other tissue once the series is calibrated
        self.place = x / section.mag, y / section.mag
        self.pins, self.unpinned = {}, set()
        for picture in self.pictures.values():
            picture.setMarkColor(color)
        self.marks.setEnabled(self.name is not None)
        self.setWindowTitle(f"Side view: {self.name}" if self.name else "Side view")
        self.wanted = self._firstAlignments(compare)
        self.news = ""
        if read is not None:
            self._openAlign(read)
        elif self.align is not None and self.name != self.align.obj_name:
            self._closeAlign()
        self.align_button.drop()  # that was about another object
        self.align_button.setText(f"Align around {self.name}…" if self.name else "Align around object…")
        self.align_button.setEnabled(self.name is not None)
        self.align_button.setToolTip(
            "Plan an alignment in which this object runs on without jumps." if self.name else NO_OBJECT
        )
        self._firstRange()
        self.range_files = dict(self.series.sections)
        self.show()
        self.raise_()
        self.fieldChanged()
        self.redraw()

    def objectAlignment(self):
        """The object's own alignment, or None."""
        return self.series.getAttr(self.name, "alignment") if self.name else None

    def _firstAlignments(self, before=None) -> list:
        """What the object is compared with on the left, as before comes first:
        the alignment the field shows, or "default" when that is the object's
        own. The object's own on the right."""
        names = self.series.alignmentNames()
        shown = self.series.alignment
        own = self.objectAlignment()
        left = before or ("default" if shown == own and "default" in names else shown)
        return [left, own if own in names and own != left else None]

    # ----------------------------------------------------------------- align

    def _alignShown(self):
        keys = self.align_button.hasFocus()
        self.mainwindow.alignAroundObject(shown=True)
        if keys and self.align is not None:  # which is there in its place
            self.align.takeKeys(self.align.jump_list if self.align.steps else self.align.more_button)

    def startAlign(self, read):
        """Plan an alignment around the object shown, in the same place."""
        self.news = ""
        self._openAlign(read)
        self.show()
        self.raise_()
        self.redraw()

    def _openAlign(self, read):
        self._closeAlign()
        self.align = AlignPanel(read, self._firstSource(read), self.mainwindow.field.section.n, Disclosure, self.mainwindow.field)
        self._setDraft(read)
        self.align.setUnsaved(self.series.modified)
        self.align.planned.connect(self._planChanged)
        self.align.visited.connect(self._lookAtJump)
        self.align.make.connect(self.mainwindow.makeAlignment)
        self.align.canceled.connect(self.endAlign)
        self.body.layout().addWidget(self.align)
        self.align.show()
        self._showState()

    def endAlign(self):
        """Drop what is planned, and show the alignments there are again."""
        if self.align is not None:
            keys = self.align.cancel_button.hasFocus()
            self._endRead()  # Cancel there would drop the redraw as well
            self._closeAlign()
            if keys:
                self.align_button.setFocus()
            self.redraw()

    def _closeAlign(self):
        if self.align is None:
            return
        self.align.hide()
        self.align.deleteLater()
        self.align = None
        self.draft_files, self.draft = {}, {}
        self.jump_axis = self.clicked_cut = None
        self._showState()

    def _setDraft(self, read):
        """Note what a plan is made from: the files, as they were read."""
        self.draft_files = dict(self.series.sections)
        self.draft = {
            n: DrawnOutlines(read.outlines.get(n, []), None, read.state(n)) for n in read.transforms
        }

    def alignmentMade(self, source : str, name : str):
        """Show the new alignment beside the one it was copied from."""
        self.wanted = [source, name]
        self._pinMade(source, name)
        self.news = f'Made alignment "{name}". The field shows it now. To go back, choose Edit ▸ Undo.'
        self.made = self._history()
        self.endAlign()

    def _history(self) -> list:
        """The alignment in the field, and the last steps that Undo can take
        back. Any edit adds one."""
        states = self.mainwindow.field.series_states
        last = [s.undo_states[-1] for s in states.section_states_dict.values() if s.undo_states]
        return [self.series.alignment, *last, *states.undos[-1:]]

    def _checkMade(self):
        """Drop what was said of a new alignment once Undo would take back
        something else."""
        if self.made is not None and not sameItems(self.made, self._history()):
            self._dropNews()

    def _pinMade(self, source : str, name : str):
        """Cut the new alignment where its preview was, also if the section of
        the cuts was moved since they were placed."""
        self._pinCuts()
        if name in self.pins:
            self.pins[name] = self._previewPin(), self.pins[name][1]

    def _previewPin(self) -> tuple:
        """Where the new alignment will be cut: the place where the one it is
        copied from is, moved with the section that the cuts were placed on."""
        mag = self._magNow(self.near)
        shift = self.align.shifts().get(self.near, (0, 0))
        return tuple(v + by / mag for v, by in zip(self.pins[self.align.source()][0], shift))

    def _showState(self):
        """Show what belongs to planning an alignment, or to looking."""
        planning = self.align is not None
        for part in (self.align_title, self.before_label, self.preview_label):
            part.setVisible(planning)
        self.align_button.setVisible(not planning)
        self.right.setVisible(not planning)
        # the plan has a Cancel of its own
        self.cancel_button.setText("Stop reading" if planning else "Cancel")
        self.left.setToolTip(
            "The alignment to copy. It does not change." if planning else self._boxTip("left")
        )
        for gutter in self.gutters.values():
            gutter.describe = self._describeGroup if planning else lambda n: f"Section {n}"
        if planning:
            self.align_title.setText(f"Align around {self.align.obj_name}")
            self.keys_row.hide()
        self._markPlan()
        self._shareHeight()

    def _firstSource(self, read) -> str:
        """The alignment to copy, of those that every section has: the one the
        field shows. If it was made for another object, its shifts would come
        along unseen, so "default" goes before it."""
        series, everywhere = self.series, read.everywhere()
        shown = series.alignment
        others = {
            attrs.get("alignment") for name, attrs in series.obj_attrs.items() if name != read.obj_name
        }
        if shown in everywhere and (shown == "default" or shown not in others):
            return shown
        return next((a for a in ("default", shown) if a in everywhere), "no-alignment")

    def _lookAtJump(self, n : int, another : bool):
        """Show the first section after a jump in the field, and its row in the
        cut that shows the jump best. The keys stay in the list."""
        if another:
            self.clicked_cut = None
        self._followJump()
        self.goToSection(n, focus=False)
        self._showJumpRow()

    def _followJump(self):
        """Note which cut shows the selected jump best. An edit can turn it. If
        none is selected, that stays as it was: the jump may be just mended."""
        axis = self.align.selectedAxis()
        if axis is not None:
            self.jump_axis = axis
        if self.clicked_cut is not None and self.clicked_cut[0] != self.align.source():
            self.clicked_cut = None
        self._shareHeight()

    def _showJumpRow(self):
        """Scroll to the row of the selected jump."""
        n = self.align.selected() if self.align is not None else None
        if n is None or self.jump_axis is None:
            return
        picture = self.pictures[0, self.jump_axis if self.only is None else self.only]
        if n in picture.numbers:
            top = picture.mapTo(self.scroll.widget(), QPoint(0, 0)).y()
            self.scroll.ensureVisible(0, round(top + picture.rowMiddles()[picture.numbers.index(n)]), 0, 70)

    def _describeGroup(self, n : int) -> str:
        first, last = self.align.groups[self.align.group(n)]
        return f"Click to keep {self.align.called(first, last).replace('Section', 'section')} {self.align.stays()}."

    def _clickNumber(self, n : int):
        if self.align is None:
            self.goToSection(n)
        elif self._numberNow(n) is not None:
            self.align.keep(n)  # the plan has the numbers that are drawn

    def _markPlan(self):
        """Mark the jumps on the pictures, and the sections that stay."""
        jumps, kept = [], None
        if self.align is not None:
            self.align.markOutside(self.numbers)
            jumps, kept = self.align.jumps(), self.align.kept()
            self._followJump()
        for axis, gutter in self.gutters.items():
            self.pictures[0, axis].setJumps(jumps)
            gutter.setKept(kept)

    def _markPreview(self):
        """Mark the object on the rows of the preview for the plan as it is
        now. All sections can move alike, which changes no row but the last
        digits of where its edges are."""
        shown = {key: cut for key, cut in self.cuts.items() if cut.alignment == PREVIEW}
        plan = (self.align.source(), dict(self.align.shifts()), self._previewPin()) if shown else None
        if plan == self.marked:
            return
        self.marked = plan
        for key, cut in shown.items():
            for i, got in enumerate(self.got[key]):
                if got not in (None, CANCELED):
                    self.pictures[key].setMarks(i, self._marksOf(self.sources[self.numbers[i]], cut))

    def _withPreview(self, source):
        """A section's source with the planned alignment: as far from the cuts
        of the one it copies as it will be from its own, so that those can stay
        where they are. Worked out as it will be from what is written, for the
        same samples (fromCenter). Another group that stays in place then
        changes nothing here."""
        copied = self.align.source() if self.align is not None else None
        if copied not in source.tforms or copied not in self.pins or self.near is None:
            return source
        made, there = self._asMade(source)
        mag = self._magNow(self.near)
        here = (v * mag for v in self.pins[copied][0])
        a, b, c, d, e, f = made.tforms[PREVIEW].getList()
        x, y = (at + away for at, away in zip(here, fromCenter((c, f), there)))
        made.tforms[PREVIEW] = Transform([a, b, x, d, e, y])
        return made

    def _asMade(self, source) -> tuple:
        """A section's source with the planned alignment as it will be written,
        and the center of the cuts of that one."""
        made = movedSource(source, self.align.source(), PREVIEW, self.align.shifts().get(source.n, (0, 0)))
        mag = self._magNow(self.near)
        return made, tuple(v * mag for v in self._previewPin())

    def _marksOf(self, source, cut) -> list:
        """Where the object's edges cross a cut on a section. For the preview
        from the numbers that the new alignment will have, to the last digit:
        an edge can just touch the cut."""
        try:
            if cut.alignment == PREVIEW:
                source, center = self._asMade(source)
                cut = replace(cut, center=center)
            return crossings(self.drawn[source.n].outlines, source.tforms[cut.alignment], cut)
        except (KeyError, TypeError, ValueError):
            return []  # for no transform or a bad one, of which the row tells

    def _planChanged(self):
        """Show another plan: at once with the rows there are moved along the
        cut, and a moment later as they are when read."""
        if self.align is None:
            return
        self._dropNews()
        self._markPlan()
        if not self.cuts or self.redraw_timer.isActive() or self.columns != self._shownAlignments():
            self.redrawSoon()
            return
        for i, n in enumerate(self.numbers):
            old, new = self.sources[n], self._withPreview(self.sources[n])
            if placeKey(new, [PREVIEW]) != placeKey(old, [PREVIEW]):
                self.sources[n] = new
                self._slide(i)
        self._markPreview()
        self.update_timer.start()
        self._tellSeen()

    def _tellSeen(self):
        """Tell the panel if the pictures show what is planned now."""
        if self.align is not None:
            self.align.setSeen(*self.planSeen())

    def planSeen(self) -> tuple:
        """Compare the plan with what each row shows.

            Returns:
                (bool): True if every row shows the plan as it is now
                (str): or what the user has to do before they can
        """
        if not self.cuts:
            return False, f"There is no preview. Select a trace of {self.align.obj_name}, then choose Side view again."
        if not self.numbers:
            return False, "There is no preview. Change Sections under View options."
        rows = [
            (self.got[key][i], rowKey(self.sources[n], cut))
            for key, cut in self.cuts.items() for i, n in enumerate(self.numbers)
        ]
        if any(got is CANCELED for got, _ in rows):
            return False, "The preview is not complete. To read the other sections, click Redraw under View options."
        return (
            self.stopped.is_set() and not self.paused and not self.redraw_timer.isActive()
            and self.columns == self._shownAlignments() and all(got == now for got, now in rows)
        ), ""

    def _slide(self, index : int):
        """Show a row of the preview as the one before it, moved."""
        source = self.sources[self.numbers[index]]
        if source.n not in self.drawn:
            return  # nothing is there to move yet
        now, was = (source.tforms[a].getList() for a in (PREVIEW, self.align.source()))
        for axis in (ALONG_X, ALONG_Y):
            before = self.pictures[0, axis].rows[index]
            if before is not None and self.got[1, axis][index] is not CANCELED:
                cut = self.cuts[1, axis]
                by = now[2 + 3 * axis] - was[2 + 3 * axis]
                self.pictures[1, axis].setRow(index, slidRow(before, by, cut.width), self._marksOf(source, cut))
                self.got[1, axis][index] = None  # it is still to be read as it is

    def _followNumbers(self) -> bool:
        """Take the plan's choices along when sections have other numbers.

            Returns:
                (bool): True if they have, or if some are new or gone
        """
        sections = self.series.sections
        before, now = ({self._fileKey(f): n for n, f in files.items()} for files in (self.draft_files, sections))
        self.draft_files = dict(sections)
        if before == now:
            return False
        self.align.renumber({n: now[key] for key, n in before.items() if key in now})
        self.draft = {}
        return True

    def _refreshDraft(self) -> bool:
        """Plan again from what the series has now, with the choices kept.

            Returns:
                (bool): True if it was not what the plan was made from
        """
        panel, series, live = self.align, self.series, self._heldSections()
        changed = self._followNumbers()
        held = {section.n: section.tforms for section in live}
        transforms, outlines = {}, {}
        for n in sorted(series.sections):
            tforms = held.get(n) or series.data["sections"][n]["tforms"]
            known = panel.transforms.get(n)
            if known is not None and not changed and _sameTransforms(tforms, known):
                transforms[n] = known
            else:
                transforms[n] = {name: Transform(tform.getList()) for name, tform in tforms.items()}
            draft = self.draft.get(n)
            if draft is None or self._outlinesChanged(n, draft):
                now = self._readOutlines(n)
                if draft is not None and now.problem:
                    # making it says why
                    now = replace(now, outlines=draft.outlines)
                draft = self.draft[n] = now
            found = draft.outlines
            if found:
                outlines[n] = found
        changed = changed or any(transforms[n] is not panel.transforms.get(n) for n in transforms) or (
            outlines.keys() != panel.outlines.keys() or any(outlines[n] is not panel.outlines[n] for n in outlines)
        )
        if changed:
            with QSignalBlocker(panel):
                panel.setData(outlines, transforms)
        return changed

    def planFits(self, read) -> bool:
        """True if the files have what the plan and its pictures were made
        from. If not, they are made again from the files, with the choices
        kept."""
        panel, index = self.align, self.series.data["sections"]
        rows = {n: {**row, "tforms": read.transforms[n]} for n, row in read.images.items()}
        fits = not self._followNumbers() and (
            read.transforms.keys() == panel.transforms.keys()
            and read.outlines.keys() == panel.outlines.keys()
            and panel.source() in read.everywhere()
            and all(
                tforms[panel.source()].getList() == panel.transforms[n][panel.source()].getList()
                for n, tforms in read.transforms.items()
            )
            and all(sameOutlines(found, panel.outlines[n], LAST_DIGIT) for n, found in read.outlines.items())
            and all(
                imageKey(now) == imageKey(drawn) and now.thickness == drawn.thickness
                for now, drawn in ((rowSource(self.series, n, rows[n]), drawn) for n, drawn in self.sources.items())
            )
        )
        if fits:
            # a name that only a file has
            panel.transforms = read.transforms
            panel._say()
        else:
            # the next preview is made from the series data
            changed = [
                n for n, row in rows.items() if not _sameTransforms(row["tforms"], index[n]["tforms"])
                or any(row[key] != index[n][key] for key in read.images[n])
            ]
            for n in changed:
                tforms = {name: Transform(tform.getList()) for name, tform in rows[n]["tforms"].items()}
                index[n].update(rows[n], tforms=tforms)
            self.mainwindow.field.table_manager.updateSections(changed)
            self._setDraft(read)
            with QSignalBlocker(panel):
                panel.setData(read.outlines, read.transforms)
            self.made = None
            self.news = "The series changed. Check the preview, then click Make alignment again."
            self.redraw()
        return fits

    # ------------------------------------------------------------ alignments

    def _alignmentsNow(self) -> tuple:
        """What the two boxes are made from."""
        names = self.align.everywhere() if self.align is not None else self.series.alignmentNames()
        return names, self.objectAlignment()

    def _fillAlignments(self):
        """List the alignments there are now, with those chosen shown. One that
        is gone gives way to another, until an undo brings it back."""
        names, own = self._alignmentsNow()
        left, right = self.wanted
        if self.align is not None:
            left = self.align.source()
        if left not in names:
            left = next(a for a in (self.series.alignment, "default", *sorted(names)) if a in names)
        if right is not None and right not in names:
            right = own if own in names and own != left else None
        if (names, own) == self.names and (left, right) == (self.left.currentData(), self.right.currentData()):
            return
        self.names = names, own
        order = sorted(names, key=lambda a: (a == "no-alignment", a.lower()))
        for box, chosen in ((self.left, left), (self.right, right)):
            with QSignalBlocker(box):
                box.clear()
                if box is self.right:
                    box.addItem(NO_ALIGNMENT, None)
                for name in order:
                    box.addItem(f"{name} (set for this object)" if name == own else name, name)
                box.setCurrentIndex(max(0, box.findData(chosen)))

    def _shownAlignments(self) -> tuple:
        if self.align is not None:
            return self.align.source(), PREVIEW
        return self.left.currentData(), self.right.currentData()

    def _chooseAlignment(self, column : int):
        """Note what the user chose for a column. The other one keeps what was
        chosen there, which may be back later."""
        self._dropNews()
        if self.align is not None:
            self.align.setSource(self.left.currentData())
            return
        self.wanted = list(self.wanted)
        self.wanted[column] = self._shownAlignments()[column]
        self.redrawSoon()

    def _firstRange(self):
        numbers = sorted(self.series.sections)
        middle = numbers.index(self.near)
        low, high = middle - SECTIONS_EACH_SIDE, middle + SECTIONS_EACH_SIDE
        if self.name is not None:
            on = (self.series.getObjectSections([self.name]) | {self.near}) & set(numbers)
            low = max(low, numbers.index(min(on)) - SECTIONS_PAST_OBJECT)
            high = min(high, numbers.index(max(on)) + SECTIONS_PAST_OBJECT)
        self._setRange(numbers[max(0, low)], numbers[min(len(numbers) - 1, high)])

    def _setRange(self, first : int, last : int):
        """Set the section range, within the sections the series has now."""
        limits = min(self.series.sections), max(self.series.sections)
        for box, n in ((self.first, first), (self.last, last)):
            # left alone if it is right: a number may be half typed there
            if (box.minimum(), box.maximum(), box.value()) != (*limits, n):
                with QSignalBlocker(box):
                    box.setRange(*limits)
                    box.setValue(n)

    def _followRange(self):
        """Give the range the numbers that its two sections have now."""
        before, now = self.range_files, self.series.sections
        if before == now:
            return
        ends = [box.value() for box in (self.first, self.last)]
        found = [self.series.sectionOfFile(before[n], n) if n in before else None for n in ends]
        self.range_files = dict(now)
        self._setRange(*(n if new is None else new for n, new in zip(ends, found)))

    # ------------------------------------------------------------------ read

    def _askRedraw(self, *_):
        self._dropNews()
        self.redraw()

    def redrawSoon(self, *_):
        self.redraw_timer.start()
        self._tellSeen()

    def _setExposed(self, shown : bool):
        """Note if the panel can be seen. Qt calls one behind another panel's
        tab visible. Nothing is compared or read there, so when it is seen
        again it catches up."""
        self.exposed = shown
        if not shown:
            if not self.stopped.is_set():
                self._pause()
            return
        if self.redraw_waits:
            self.redrawSoon()
        self.fieldChanged()

    def _busy(self) -> bool:
        return self.mainwindow.seriesBusy()

    def _ready(self) -> bool:
        """True if the panel is seen, and the series is at rest. Only then is
        anything compared, read, or put in the pictures."""
        series = self.series
        return (
            self.exposed and not self.isHidden() and not self._busy()
            and series.sections.keys() <= series.data["sections"].keys()
        )

    def _heldSections(self) -> list:
        """The sections the field holds now, which may be newer than their
        files. Never kept: a page turned during a read changes them."""
        field = self.mainwindow.field
        return [s for s in (field.section, field.b_section) if s is not None]

    def _heldSection(self, n : int):
        return next((s for s in self._heldSections() if s.n == n), None)

    def redraw(self, *_):
        """Read every row again in the same place, with the controls as they
        are now."""
        if self.isHidden():
            # closing took the focus from a box, and its new number asked
            return
        if not self._ready():
            self.redraw_waits = not self.exposed
            if self.exposed:
                self.redraw_timer.start()
            return
        self._stop()
        self._follow(again=True)

    def readChanged(self):
        """Bring the pictures up to date after anything that changed, here or
        on every section."""
        if not self.exposed or self.redraw_timer.isActive():
            return
        if not self._ready() or not self.stopped.is_set():
            self.update_timer.start()
            return
        self._follow()

    def _follow(self, again=False):
        """Make the pictures what the series, the controls and the pins say
        they are. How they got to be so does not matter: this alone decides
        what is drawn, after a redraw and after any change, and it reads the
        rows that show something else.

            Params:
                again (bool): True to read every row
        """
        series, live = self.series, self._heldSections()
        resumed, self.paused = self.paused, False
        self.on = set()
        if self.name is not None:
            self.on = series.sectionsToRead([self.name]) | {s.n for s in live}
        if self.align is not None:
            self.align.setUnsaved(series.modified)
            self._refreshDraft()
        self._pinCuts()
        self._checkMade()  # a move of the section is drawn before Undo has it
        if not again and self._alignmentsNow() != self.names:
            self._dropNews()
        self._fillAlignments()
        self._followRange()
        low, high = sorted((self.first.value(), self.last.value()))
        self._setRange(low, high)
        low, high = self.first.value(), self.last.value()  # the last sections may be gone
        self.near = series.sectionOfFile(self.near_file, self.near)
        numbers = [n for n in sorted(series.sections) if low <= n <= high]
        self.sources = {
            n: self._withPreview(source)
            for n, source in sectionSources(series, live, {*numbers, self.near} - {None}).items()
        }
        rows = {self._fileKey(series.sections[n]): n for n in numbers}
        columns = self._shownAlignments()
        cuts = self._cutsNow(columns)
        if self.near is not None and not numbers:
            self.problems.append("No sections in this range. Change Sections under View options.")

        again = again or rows != self.rows
        new = [key for key in self.pictures if again or cuts.get(key) != self.cuts.get(key)]
        self.files, self.numbers, self.rows, self.cuts = dict(series.sections), numbers, rows, cuts
        thicknesses = [self.sources[n].thickness for n in numbers]
        if again:
            self.drawn = {}
        for key in new:
            cut = cuts.get(key)
            self.pictures[key].setCut(cut, numbers if cut else [], thicknesses if cut else [])
            self.got[key] = [None] * len(numbers)
        self._showThicknesses(thicknesses)
        if self.align is not None:
            self._markPlan()
        if new or columns != self.columns:
            self.columns = columns
            self._arrange()
        self._markPreview()
        self._sayKeys()  # of these columns, before the rows are read
        self.drawn_with = self._controls()

        jobs = {}
        for i, n in enumerate(numbers):
            keys = [
                key for key, cut in cuts.items()
                if self.got[key][i] not in (CANCELED, rowKey(self.sources[n], cut))
            ]
            if keys:
                jobs[i] = keys
            elif any(self.got[key][i] is not CANCELED for key in cuts) and self._outlinesChanged(n, self.drawn[n]):
                jobs[i] = []  # its traces alone
        if jobs:
            quiet = not new and len(jobs) <= READ_QUIETLY
            self._startReading(jobs, quiet, resumed)
        elif new or resumed:
            self._finish()
        else:
            self._report()
        self._tellSeen()

    def _cutsNow(self, columns : tuple) -> dict:
        """The cuts of these alignments, by the picture that shows each. Notes
        what cannot be cut."""
        cuts, self.problems = {}, []
        if self.near is None:
            self.problems.append(
                "The section the cuts went through is no longer in the series. "
                "Select a trace and choose Side view again."
            )
            return cuts
        source = self.sources[self.near]
        for column, alignment in enumerate(columns):
            if alignment is None:
                continue
            # the preview is cut where the alignment it copies is
            placed = self.align.source() if alignment == PREVIEW else alignment
            if placed not in source.tforms or placed not in self.pins:
                what = "usable transform" if placed in source.tforms else "transform"
                self.problems.append(f'"{alignment}" has no {what} on section {self.near}.')
                continue
            center = tuple(v * source.mag for v in self.pins[placed][0])
            for axis in (ALONG_X, ALONG_Y):
                cuts[column, axis] = Cut(alignment, center, axis, self.width_um.value())
        return cuts

    def _pinCuts(self):
        """Fix where each alignment is cut: where the section that was in the
        field puts the place chosen on it, when the place is chosen or, for an
        alignment that comes later, when it comes. From then on the cut stays
        there in the field, whatever moves, so one section moved by hand does
        not take the others along. In pixels, for a new pixel size. Each redraw
        of the field comes here, so a transform is read only when it is new."""
        series = self.series
        if self.near_file is None or self._busy():
            return
        near = series.sectionOfFile(self.near_file, self.near)
        if near not in series.data["sections"]:
            return
        held, data = self._heldSection(near), series.data["sections"][near]
        tforms = held.tforms if held is not None else data["tforms"]
        mag = self._magNow(near)
        for alignment, tform in tforms.items():
            pin = self.pins.get(alignment)
            # one that an undo brings back has the cut it had
            try:
                if pin is None or alignment in self.unpinned and not np.allclose(pin[1].getList(), tform.getList()):
                    x, y = tform.map(*(v * mag for v in self.place))
                    self.pins[alignment] = (x / mag, y / mag), tform
                else:
                    self.pins[alignment] = pin[0], tform
            except (TypeError, ValueError):
                continue  # a bad one places nothing, and the others do
        self.unpinned = self.pins.keys() - tforms.keys()

    def _showThicknesses(self, thicknesses : list):
        """Make the rows as high as their sections are thick now."""
        edges = np.concatenate([[0.0], np.cumsum(thicknesses)])
        others = [key for key in self.cuts if not np.array_equal(self.pictures[key].edges, edges)]
        for key in others:
            self.pictures[key].setThicknesses(thicknesses)
            self.gutters[key[1]].update()
        if others:
            self._shareHeight()

    def _arrange(self):
        """Lay out the pictures that there are cuts for."""
        self._showCuts()
        for column, alignment in enumerate(self.columns):
            self.grid.setColumnStretch(column + 1, int(alignment is not None))
        for axis, gutter in self.gutters.items():
            shown = [self.pictures[key] for key in self.cuts if key[1] == axis]
            gutter.setPicture(shown[0] if shown else None)
            gutter.setFixedWidth(gutter.widthFor(max(self.numbers, default=0)))
            where = "\n".join(self._where(self.cuts[key]) for key in self.cuts if key[1] == axis)
            self.titles[axis].setToolTip(where)
            self.choosers[axis].setToolTip(where)
        self._placeHeads()
        self._applyLook()
        self._markCurrent()

    @staticmethod
    def _where(cut) -> str:
        x, y = cut.center
        if cut.alignment == PREVIEW:
            return "Preview: through the same place."
        if cut.axis == ALONG_X:
            return f"{cut.alignment}: along x, at y = {y:.2f} µm"
        return f"{cut.alignment}: along y, at x = {x:.2f} µm. The upper end is at the right."

    def _controls(self) -> tuple:
        """What the controls that a redraw takes up say."""
        return (
            list(self.wanted), self._shownAlignments(),
            [box.value() for box in (self.first, self.last, self.width_um)],
        )

    def _restoreControls(self):
        """Have the controls say again what the pictures were drawn with."""
        if self.drawn_with is None:
            return
        self.wanted, alignments, values = self.drawn_with
        if self.align is not None:
            self.align.setSource(alignments[0])
        for box, name in zip((self.left, self.right), alignments):
            with QSignalBlocker(box):
                box.setCurrentIndex(max(0, box.findData(name)))
        self._setRange(*(self._followed(n) for n in values[:2]))
        self.range_files = dict(self.series.sections)
        with QSignalBlocker(self.width_um):
            self.width_um.setValue(values[2])

    def _measured(self, n : int) -> list:
        """The series data's items for the object's traces on a section. Each
        edit makes them anew, so the same ones mean the same traces."""
        return list(self.series.data.getTraceData(self.name, n) or ()) if self.name else []

    def _measuredAs(self, section, measured : list):
        """The items that stand for what a held section has now, or None if
        they do not: its file has something else, or a tool has taken a trace
        out for a while and can put it back with the items as they were."""
        return None if section.predatesPutBack() or self.mainwindow.field.heldTraces() else measured

    def _readOutlines(self, n : int) -> DrawnOutlines:
        """The object's outlines on a section now, with what they are read
        from. Not while the series is busy, which writes the files."""
        measured = self._measured(n)
        section = self._heldSection(n)
        if self.name is None or section is None and not measured and n not in self.on:
            return DrawnOutlines([], measured)
        if section is not None:
            # Save leaves a held copy out, and its file holds something else
            return DrawnOutlines(
                objectOutlines(self.series, n, self.name, [section]),
                self._measuredAs(section, measured),
            )
        file = self.series.data.fileState(n)  # before the read
        try:
            return DrawnOutlines(objectOutlines(self.series, n, self.name), measured, file)
        except (OSError, ValueError, KeyError) as e:
            return DrawnOutlines([], measured, problem=f"The traces of section {n} could not be read ({e}).")

    def _outlinesNow(self, n : int) -> DrawnOutlines:
        """The object's outlines on a section now: those it is planned with, if
        they are still the same, or read again."""
        known = self.draft.get(n)
        if known is not None and not known.problem and not self._outlinesChanged(n, known):
            return known
        return self._readOutlines(n)

    def _outlinesChanged(self, n : int, drawn : DrawnOutlines) -> bool:
        """True if these may not be the outlines there are now. Their measures
        do not tell: two shapes can have the same."""
        measured, section = self._measured(n), self._heldSection(n)
        if self.name is None:
            return False
        if section is not None:
            now = objectOutlines(self.series, n, self.name, [section])
            if drawn.problem or not sameOutlines(now, drawn.outlines):
                return True
            drawn.measured = self._measuredAs(section, measured)
        elif not sameItems(drawn.measured, measured):
            # a refresh of the lists measures them all again, and writes no file
            if drawn.file is None or self.series.data.fileState(n) != drawn.file:
                return True
            drawn.measured = measured
        return False

    def _startReading(self, jobs : dict, quiet : bool, resumed=False):
        """Read rows on other threads, and show each as it comes.

            Params:
                jobs (dict): row index -> the pictures to read it for, or none
                    when only the object's marks are to be made again
                quiet (bool): True to leave out the progress bar
                resumed (bool): True for the rest of a read that was paused
        """
        self.stopped = stopped = threading.Event()
        self.waiting = set(jobs)
        self.jobs = jobs
        self.asked = max(self.asked, len(jobs)) if resumed else len(jobs)
        cuts = dict(self.cuts)

        def read(index, source, keys):
            if stopped.is_set():
                return
            # it can be long since the row was asked for, and a save that began
            # since has the disk to itself
            rows = [] if not self._busy() else None
            if keys and rows is not None:
                try:
                    with IMAGE_MEMORY.hold(imageBytes(source)):
                        if stopped.is_set():
                            return
                        rows = readRows(source, [cuts[key] for key in keys]) if not self._busy() else None
                except Exception as e:  # the row would wait for ever
                    rows = [Row(problem=f"image not read: {e}") for _ in keys]
            if not stopped.is_set():
                self.rows_read.emit((stopped, index, source, keys, rows))

        # from the cut's own section outward, so what matters comes first
        for i in sorted(jobs, key=lambda i: abs(self.numbers[i] - self.near)):
            self.readers.submit(read, i, self.sources[self.numbers[i]], jobs[i])
        if quiet:
            return
        self.progress.setRange(0, self.asked)
        self.progress.setValue(self.asked - len(jobs))
        self.progress.show()
        self.cancel_button.show()
        self.result = self.news
        self._say(self.news, problem=False)
        self._setHint(f"Reading {self.asked} sections...")

    def _showRows(self, result : tuple):
        """Put one section's rows in the pictures, on the GUI thread, which is
        also where the object's traces are read (objectOutlines says why)."""
        stopped, index, source, keys, rows = result
        if stopped is not self.stopped or stopped.is_set():
            return
        n = source.n
        if rows is None or not self._ready() or self._numberNow(n) != n:
            # the panel is covered, or a progress bar let this in with the
            # files half done, or that number is another section's by now
            self._pause()
            return
        self.drawn[n] = self._outlinesNow(n)
        read = dict(zip(keys, rows))
        for key, cut in self.cuts.items():
            if key in read:
                self.got[key][index] = rowKey(source, cut)
            elif self.got[key][index] in (None, CANCELED):
                continue
            marks = self._marksOf(source, cut)
            if key in read:
                self.pictures[key].setRow(index, read[key], marks)
            else:
                self.pictures[key].setMarks(index, marks)
        if self.align is not None and placeKey(self.sources[n], [PREVIEW]) != placeKey(source, [PREVIEW]):
            self._slide(index)  # another plan was chosen since
        self.waiting.discard(index)
        self.progress.setValue(self.asked - len(self.waiting))
        if not self.waiting:
            self._finish()

    def _pause(self):
        """Stop reading until the panel is seen and the series is at rest. The
        rows that are left are still to be read, so _follow goes on with them."""
        self.stopped.set()
        self.paused = True
        if self.exposed:
            self.update_timer.start()

    def _endRead(self):
        self.stopped.set()
        self.paused = False
        self.progress.hide()
        self.cancel_button.hide()

    def _finish(self):
        """End a read, and look once more for what changed while it read."""
        self._endRead()
        self._report()
        self._tellSeen()
        self.update_timer.start()

    def _report(self):
        """Say what there is to say about the pictures."""
        problems = [*self.problems, *(self.drawn[n].problem for n in sorted(self.drawn) if self.drawn[n].problem)]
        own = self.objectAlignment()
        if own and own not in self.series.alignmentNames():
            problems.insert(0, f'The object\'s alignment "{own}" is not in the series.')
        # canceled while the files are half done, it does not look in them
        if self.cuts and self.name is not None and not problems and not self._busy() and not self._isTraced():
            problems.append(f'"{self.name}" is no longer in the series, so it is not marked.')
        if self.canceled and any(CANCELED in self.got[key] for key in self.cuts):
            problems.append(self.canceled)
        if len(problems) > 2:
            problems[1:] = [f"There are {len(problems) - 1} more problems."]
        # a message about something else stays: a row read again is no news
        about_this = self.message == self.result
        self.result = " ".join(problems) or self.news
        if about_this and self.message != self.result:
            self._say(self.result, problem=bool(problems))
        gap = any(self.pictures[key].hasGap() for key in self.cuts)
        hint = (
            "Click a row to go to that section." + (" Hatched: no image there." if gap else "")
            if self.numbers and self.cuts else ""
        )
        if hint != self.hint:
            self._setHint(hint)

    def _isTraced(self) -> bool:
        """True if the object is on a row, or on a section past them."""
        return (
            any(drawn.outlines for drawn in self.drawn.values())
            or any(self._measured(n) for n in self.series.sections)
            or any(self._readOutlines(n).outlines for n in self.series.sections if n not in self.drawn)
        )

    def _stop(self):
        """Stop reading, and drop what waits to be read."""
        self.redraw_timer.stop()
        self.update_timer.stop()
        self.redraw_waits = False
        self._endRead()

    def cancel(self, *_):
        """Stop reading, and drop a redraw that waits for the controls to
        settle: they say again what is drawn. Rows read so far stay; a read
        under way finishes into nothing."""
        reading = self.paused or not self.stopped.is_set()
        if self.redraw_timer.isActive() or self.redraw_waits:
            self._restoreControls()
        self._stop()
        if not reading:
            self.update_timer.start()  # it may have waited as well
            return
        for index in self.waiting:
            for key in self.jobs[index] or self.cuts:
                self.got[key][index] = CANCELED
                self.pictures[key].setRow(index, None, [])
        word = "Canceled" if self.align is None else "Stopped"
        self.canceled = f"{word}: {len(self.waiting)} of {self.asked} sections were not read."
        self._finish()

    # ------------------------------------------------------------------ show

    def _applyLook(self, *_):
        for picture in self.pictures.values():
            picture.setStretch(self.stretch.currentData())
            picture.setMarksShown(self.marks.isChecked())
        for gutter in self.gutters.values():
            gutter.update()
        self._shareHeight()

    def _say(self, text : str, problem=True):
        """Show a message until the next one."""
        self.message = text
        self.message_label.setText(text)
        self.message_label.setVisible(bool(text))
        self.warning.setVisible(bool(text) and problem)

    def _dropNews(self):
        """Something else was done here since."""
        self.made = None
        if self.news:
            if self.message == self.news:
                self._say("")
            if self.result == self.news:
                self.result = ""
            self.news = ""

    def _setHint(self, text : str):
        self.hint = text
        self.status.setText(text)

    def _showStatus(self, text : str):
        """Say what is under the pointer."""
        self.status.setText(text or self.hint)

    def _numberNow(self, n : int):
        """The number that the section drawn as n has now, or None if it is no
        longer in the series. Its file tells: that stays when sections are
        inserted, deleted or renumbered."""
        return self.series.sectionOfFile(self.files[n], n)

    def _followed(self, n : int) -> int:
        """The number that section n of the last redraw has now, or n."""
        now = self._numberNow(n) if n in self.files else None
        return n if now is None else now

    @staticmethod
    def _fileKey(name : str):
        """What stays of a section's file name when the series is saved under
        another name (Series.sectionOfFile)."""
        number = section_map.fileNumber(name)
        return name if number is None else number

    def _magNow(self, n : int):
        """The microns per pixel of section n (as sectionSource has it)."""
        held = self._heldSection(n)
        return held.mag if held is not None else self.series.data["sections"][n]["mag"]

    def fieldChanged(self):
        """Mark the row of the section the field shows now, say what the arrow
        keys do there, and look a moment later for what else changed. Called
        at the end of each redraw of the field, so no section is compared here.
        What the next command could change is noted at once."""
        self._pinCuts()
        if not self._busy():
            self._followRange()
        self._markCurrent()
        self._sayKeys()
        self._checkMade()
        self.update_timer.start()

    def _markCurrent(self):
        """Mark the row of the section the field shows, if there is one."""
        file = self.series.sections.get(self.mainwindow.field.section.n)
        n = self.rows.get(self._fileKey(file)) if file is not None else None
        if any([picture.setCurrent(n) for picture in self.pictures.values()]):
            for gutter in self.gutters.values():
                gutter.update()

    def _sayKeys(self) -> bool:
        """Say what the arrow keys do to the section in the field, while it
        shows the object's own alignment and so do the pictures.

            Returns:
                (bool): True if the line is about the same as before
        """
        series, field = self.series, self.mainwindow.field
        section = field.section
        own = self.objectAlignment()
        about = (
            self.align is None and own == series.alignment != "no-alignment"
            and own in {cut.alignment for cut in self.cuts.values()}
        )
        self.keys_row.setVisible(about)
        if not about:
            self.told = None
            return False
        selected = [*section.selected_traces, *section.selected_ztraces]
        deselect = unlock = False
        # the same as the field refuses, in the same order (translate)
        if section.predatesPutBack():
            text = (
                f"Section {section.n} cannot be edited until it is read again. "
                "Go to two other sections, then back."
            )
        elif selected:
            if any(series.getAttr(name, "locked") for name in {t.name for t in section.selected_traces}):
                text = "A selected trace is in a locked object and cannot move."
            else:
                text = "Arrow keys move the selected traces."
            deselect = not field.hide_trace_layer
            if not deselect:  # and then the menu deselects nothing
                text += " Show the traces to deselect them."
        elif section.align_locked:
            text, unlock = f"Section {section.n} is locked.", True
        else:
            text = f"Arrow keys move section {section.n}, image and traces together."
        told = [section, *selected]
        same = text == self.keys_label.text() and sameItems(told, self.told)
        if not same:
            self.unlock_button.drop()
            self.deselect_button.drop()
        self.told = told
        self.keys_label.setText(text)
        self.deselect_button.setVisible(deselect)
        self.unlock_button.setVisible(unlock)
        return same

    def _unlock(self):
        self._act(self.unlock_button, self.mainwindow.field.unlockSection)

    def _deselect(self):
        self._act(self.deselect_button, self.mainwindow.field.deselectAllTraces)

    def _act(self, button, command):
        """Do what a button beside the line says, if the field still has the
        section and the selection that the line names. If not, nothing
        happens."""
        if self._sayKeys() and not button.isHidden():
            command()
            self._sayKeys()
        self.mainwindow.field.setFocus()

    def goToSection(self, n : int, focus=True):
        """Show the section drawn as n in the field.

            Params:
                n (int): its number at the last redraw
                focus (bool): False to leave the keys where they are
        """
        self._dropNews()
        self._say(self.result)
        if focus:
            # so the next key acts on the field, not on a number left in a box
            self.mainwindow.field.setFocus()
        now = self._numberNow(n)
        if now is None:
            self._say(f"Section {n} is no longer in the series.")
            return
        if now != self.mainwindow.field.section.n:
            if self.mainwindow.field.propagate_tform:
                self._say("End propagation recording first: it would change the transform of the section you go to.")
                return
            self.mainwindow.changeSection(now)
        if now != n:
            self._say(f"This row is section {now} now.")

    def closeEvent(self, event):
        self.cancel()
        self.told = None
        self._closeAlign()
        super().closeEvent(event)

    def seriesClosed(self):
        """Close, and let go of everything read from the series."""
        self.close()
        self.sources, self.drawn, self.cuts, self.got = {}, {}, {}, {}
        self.told = self.drawn_with = self.columns = self.near_file = None
        self.files, self.range_files, self.numbers, self.rows, self.jobs = {}, {}, [], {}, {}
        for gutter in self.gutters.values():
            gutter.setPicture(None)
        for picture in self.pictures.values():
            picture.setCut(None, [], [])
