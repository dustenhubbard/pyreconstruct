"""The side view: a panel that shows cuts down through the stack.

It reads and draws. Nothing in it changes the series, the field's view or a
file, but for two buttons that call what the menus call: Unlock section and
Deselect traces. A click on a row moves the field to that section through
changeSection, with all that paging does: a drawing under way ends and edits
are written to the working files.
"""

import math
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QImage, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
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
    crossings,
    imageBytes,
    imageKey,
    objectOutlines,
    outlineCenter,
    placeKey,
    readRows,
    sectionSource,
    sectionSources,
)
from PyReconstruct.modules.datatypes import section_map

NO_ALIGNMENT = "No comparison"
# a new cut shows this many sections on each side of the current one at most
SECTIONS_EACH_SIDE = 50
# and this many past each end of the object
SECTIONS_PAST_OBJECT = 5
DEFAULT_WIDTH = 10.0
# None fits the panel's height
STRETCHES = (None, 1, 2, 3, 5, 10, 20)
# the least height of a row when they fit the panel, so each can be clicked
LEAST_ROW = 4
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


class CutPicture(QWidget):
    """One cut: a row for each section, the first section at the top."""

    AXIS = 22

    hovered = Signal(str)
    clicked = Signal(int)
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(116)
        self.color = QColor(255, 255, 0)
        self.show_marks = True
        self.stretch = 1     # None fits `room`
        self.room = 0        # the height there is for the rows
        self.current = None  # the section the field shows
        self.setCut(None, [], [])

    def setCut(self, cut, numbers : list, thicknesses : list):
        """Show an empty cut through these sections, to be filled by setRow."""
        self.cut = cut
        self.numbers = numbers
        self.edges = np.concatenate([[0.0], np.cumsum(thicknesses)])
        self.rows = [None] * len(numbers)
        self.marks = [[] for _ in numbers]
        # as drawn: gray where there is image, clear where there is none
        self.pixels = np.zeros((len(numbers), COLUMNS), np.uint32)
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

    def setRoom(self, room : int):
        """Say how high the rows may be together when they fit the panel."""
        self.room = room
        self.fitHeight()
        self.update()

    def setCurrent(self, n):
        """Mark the row of the section the field shows, if there is one."""
        if n != self.current:
            self.current = n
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
        to_scale = self.toScale()
        if self.cut is None or self.edges[-1] <= 0:
            return to_scale
        high = max(self.room, LEAST_ROW * len(self.numbers))
        # a section much thinner than the others still gets a pixel to click
        thinnest = min(t for t in np.diff(self.edges) if t > 0)
        high = max(high, min(self.edges[-1] / thinnest, MOST_HEIGHT))
        # never flatter than to scale: that would hide a step
        return max(to_scale, high / self.edges[-1])

    def fitTimes(self) -> str:
        """How many times higher than to scale the rows are when they fit the
        panel, or ""."""
        text = f"{self.fitScale() / self.toScale():.1f}".removesuffix(".0")
        return "" if text == "1" else text

    def fitHeight(self):
        self.setFixedHeight(self.AXIS + max(1, round(self.edges[-1] * self.rowScale())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitHeight()
        self.resized.emit()

    def rowMiddle(self, index : int) -> float:
        """The height in the widget of the middle of a row."""
        return self.AXIS + (self.edges[index] + self.edges[index + 1]) / 2 * self.rowScale()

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

    def leaveEvent(self, event):
        self.hovered.emit("")

    def mouseReleaseEvent(self, event):
        index = self.rowAt(event.position().y())
        if event.button() == Qt.LeftButton and index is not None:
            self.clicked.emit(self.numbers[index])

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.numbers:
            self.paintRows(painter, event.rect())
            if self.show_marks:
                self.paintMarks(painter, event.rect())
            self.paintDistances(painter)
            self.paintCurrent(painter)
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
        y = math.floor(self.rowMiddle(self.numbers.index(self.current)))
        painter.fillRect(QRectF(0, y - 1, self.width(), 3), QColor(0, 0, 0, 90))
        painter.fillRect(QRectF(0, y, self.width(), 1), QColor(255, 255, 255))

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


class SectionNumbers(QWidget):
    """The section numbers beside a pair of pictures, whose rows are at the
    same heights, with an arrow at the section the field shows."""

    ARROW = 11  # the lane at the left that is the arrow's own

    hovered = Signal(str)
    clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.picture = None  # the one it takes the rows from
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

    def shownNumbers(self) -> list:
        """The numbers to print, as (number, height of its row's middle): round
        ones, and always the current section's. One that would touch that is
        left out."""
        picture = self.picture
        if picture is None or not picture.numbers:
            return []
        high = self.fontMetrics().height()
        room = picture.height() - picture.AXIS
        step = max(1, round(tickStep(len(picture.numbers), int(room // (high * 1.6)))))
        middles = [picture.rowMiddle(i) for i in range(len(picture.numbers))]
        shown = []
        here = None
        if picture.current in picture.numbers:
            here = middles[picture.numbers.index(picture.current)]
        last = -math.inf
        for n, y in zip(picture.numbers, middles):
            if n == picture.current:
                shown.append((n, y))
            elif n % step == 0 and y - last >= high and (here is None or abs(y - here) >= high):
                shown.append((n, y))
                last = y
        return shown

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        color = self.palette().windowText().color()
        painter.setPen(color)
        for n, y in self.shownNumbers():
            current = n == self.picture.current
            painter.setFont(self.boldFont() if current else self.font())
            painter.drawText(
                QRectF(self.ARROW, y - 10, self.width() - self.ARROW - 7, 20),
                Qt.AlignRight | Qt.AlignVCenter, str(n),
            )
            line = math.floor(y) + 0.5
            painter.drawLine(QPointF(self.width() - 4, line), QPointF(self.width(), line))
            if current:
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawPolygon(QPolygonF([
                    QPointF(self.ARROW - 1, line), QPointF(1, line - 5.5), QPointF(1, line + 5.5),
                ]))
                painter.restore()
        painter.end()

    def numberAt(self, y : float):
        """The section whose row is at a height, or None."""
        index = self.picture.rowAt(y) if self.picture is not None else None
        return self.picture.numbers[index] if index is not None else None

    def mouseMoveEvent(self, event):
        n = self.numberAt(event.position().y())
        self.hovered.emit(f"Section {n}" if n is not None else "")

    def leaveEvent(self, event):
        self.hovered.emit("")

    def mouseReleaseEvent(self, event):
        n = self.numberAt(event.position().y())
        if event.button() == Qt.LeftButton and n is not None:
            self.clicked.emit(n)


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


class SideViewWindow(QDockWidget):
    """Cuts along x and along y through one place, in one or two alignments.
    A panel at the right of the field, that can also float or go left."""

    # (run, row index, picture keys, rows), sent by a reading thread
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
        self.wanted = [None, None]  # the alignments chosen, there or not
        self.names = None         # the alignments there were when last looked
        self.outlines = {}        # section number -> the object's outlines
        self.traced = {}          # and the series' measures of them then
        self.files = {}           # section number -> its file, as last drawn
        self.sources = {}         # and what its rows were read from
        self.places = {}          # and where that put it (placeKey)
        self.on = set()           # the sections to look for the object on
        self.problems = []        # what the last redraw could not do
        self.unreadable = {}      # section number -> why its traces are not read
        self.result = ""          # what the last read had to say
        # one pool for every read, so a read under way when the next one starts
        # still counts toward the limit
        self.readers = ThreadPoolExecutor(MAX_READERS, thread_name_prefix="side-view")
        self.stopped = threading.Event()  # set once that read is over
        self.stopped.set()
        self.waiting = set()      # rows it has still to read
        self.asked = 0            # of so many
        self.numbers = []         # the sections drawn, a row each
        self.rows = {}            # and each one by its file (_fileKey)
        self.cuts = {}
        self.live = []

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

        # behind another panel's tab it is not told of section changes
        self.visibilityChanged.connect(lambda shown: shown and self.fieldChanged())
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
        for box, side in ((self.left, "left"), (self.right, "right")):
            # a long name is cut short, not the panel made wide
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(6)
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            box.setToolTip(f"The alignment of the pictures on the {side}.\nThe field keeps its own.")
            box.setAccessibleName(f"Alignment on the {side}")
            box.currentIndexChanged.connect(self._chooseAlignments)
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
        self.redraw_button.clicked.connect(self.redraw)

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

    def _buildPictures(self):
        self.pictures = {}
        self.titles = {}
        self.gutters = {}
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
            gutter.clicked.connect(self.goToSection)
            grid.addWidget(gutter, axis * 2 + 1, 0)
            self.titles[axis] = title
            self.gutters[axis] = gutter
            for column in (0, 1):
                picture = CutPicture()
                picture.hovered.connect(self._showStatus)
                picture.clicked.connect(self.goToSection)
                picture.resized.connect(gutter.update)
                picture.resized.connect(self._sayHeight)
                grid.addWidget(picture, axis * 2 + 1, column + 1, Qt.AlignTop)
                grid.setColumnStretch(column + 1, 1)
                self.pictures[column, axis] = picture
        grid.setRowStretch(4, 1)
        content = QWidget()
        content.setLayout(grid)
        self.grid = grid
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        # always there: a picture's height follows its width, so a bar that
        # comes and goes with the height could switch on and off without end
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        # and none along the bottom: the panel is never narrower than two cuts
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        scroll.setMinimumSize(
            content.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width(), 120,
        )
        scroll.viewport().installEventFilter(self)
        self.scroll = scroll

        # each box on top of its own pictures
        self.heads = QHBoxLayout()
        self.heads.setSpacing(grid.horizontalSpacing())
        for box in (self.left, self.right):
            self.heads.addWidget(box, 1)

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
        self.unlock_button = QPushButton("Unlock section")
        self.unlock_button.clicked.connect(self._unlock)
        self.deselect_button = QPushButton("Deselect traces")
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
        layout.addWidget(self.options_button, 0, Qt.AlignLeft)
        layout.addWidget(self.options)
        layout.addLayout(self.heads)
        layout.addWidget(scroll, 1)
        layout.addLayout(message)
        layout.addWidget(self.keys_row)
        layout.addLayout(bottom)
        self.setWidget(body)
        self._say("")

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._shareHeight()
        return super().eventFilter(watched, event)

    def _shareHeight(self):
        """Give the two cuts of a column the height the panel has for rows."""
        titles = sum(title.sizeHint().height() for title in self.titles.values())
        free = self.scroll.viewport().height() - titles - 4 * self.grid.verticalSpacing()
        for picture in self.pictures.values():
            picture.setRoom(max(0, free // 2 - CutPicture.AXIS))
        self._sayHeight()

    def _placeHeads(self):
        self.heads.setContentsMargins(
            self.gutters[ALONG_X].width() + self.grid.horizontalSpacing(), 0,
            self.scroll.width() - self.scroll.viewport().width(), 0,
        )

    def _sayHeight(self):
        """Say how high the rows are when they fit the panel, in the box that
        sets it."""
        times = next((p.fitTimes() for p in self.pictures.values() if p.cut is not None), "")
        self.stretch.setItemText(0, f"Fit panel ({times}×)" if times else "Fit panel")

    # ------------------------------------------------------------------ what

    def showSelection(self, compare=None, trace=None):
        """Cut through the field's selected trace, or through the middle of
        its view when none is selected, and bring the window up. Only this
        chooses the place: until the next time, the cuts stay there.

            Params:
                compare (str): the alignment for the left side, if not the
                    one chosen here
                trace (Trace): a trace in the field to cut through, if not
                    the selected one
        """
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
        for picture in self.pictures.values():
            picture.setMarkColor(color)
        self.marks.setEnabled(self.name is not None)
        self.setWindowTitle(f"Side view: {self.name}" if self.name else "Side view")
        self.wanted = self._firstAlignments(compare)
        self._firstRange()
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

    def _alignmentsNow(self) -> tuple:
        """What the two boxes are made from."""
        return self.series.alignmentNames(), self.objectAlignment()

    def _fillAlignments(self):
        """List the alignments there are now, with those chosen shown. One that
        is gone gives way to another, until an undo brings it back."""
        self.names = names, own = self._alignmentsNow()
        left, right = self.wanted
        if left not in names:
            left = next(a for a in (self.series.alignment, "default", *sorted(names)) if a in names)
        if right is not None and right not in names:
            right = own if own in names and own != left else None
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
        return self.left.currentData(), self.right.currentData()

    def _chooseAlignments(self, *_):
        self.wanted = list(self._shownAlignments())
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
        for box, n in ((self.first, first), (self.last, last)):
            with QSignalBlocker(box):
                box.setRange(min(self.series.sections), max(self.series.sections))
                box.setValue(n)

    # ------------------------------------------------------------------ read

    def redrawSoon(self, *_):
        self.redraw_timer.start()

    def _busy(self) -> bool:
        """True while the series is half way through something: its progress
        bar lets timers in, with the section index, the pixel sizes or the
        files half done."""
        series = self.series
        return (
            series.sectionPassRunning() or series.seriesStepRunning()
            or series.jserSaveRunning() or self.mainwindow.seriesTransitionRunning()
        )

    def _heldSections(self) -> list:
        field = self.mainwindow.field
        return [s for s in (field.section, field.b_section) if s is not None]

    def redraw(self, *_):
        """Read every row again in the same place, with the controls as they
        are now."""
        if self.isHidden():
            # closing took the focus from a box, and its new number asked
            return
        if self._busy():
            self.redraw_timer.start()
            return
        self.cancel()
        self.update_timer.stop()
        self._fillAlignments()
        self.live = self._heldSections()
        self.outlines, self.traced, self.unreadable = {}, {}, {}
        self.sources = sectionSources(self.series, self.live)
        self.files = dict(self.series.sections)
        self.near = self.series.sectionOfFile(self.near_file, self.near)
        low, high = sorted((self.first.value(), self.last.value()))
        self._setRange(low, high)
        low, high = self.first.value(), self.last.value()  # the last sections may be gone
        numbers = [n for n in self.sources if low <= n <= high]
        thicknesses = [self.sources[n].thickness for n in numbers]
        self.on = set()
        if self.name is not None:
            self.on = self.series.sectionsToRead([self.name]) | {s.n for s in self.live}
        self.problems = []
        self.cuts = {}
        for column, alignment in enumerate(self._shownAlignments()):
            center = self._center(alignment)
            if alignment is not None and center is None and self.near is not None:
                self.problems.append(f'"{alignment}" has no transform on section {self.near}.')
            for axis in (ALONG_X, ALONG_Y):
                cut = Cut(alignment, center, axis, self.width_um.value()) if center else None
                picture = self.pictures[column, axis]
                picture.setCut(cut, numbers if cut else [], thicknesses if cut else [])
                picture.setVisible(alignment is not None)
                if cut is not None:
                    self.cuts[column, axis] = cut
            self.grid.setColumnStretch(column + 1, int(alignment is not None))
        for axis, gutter in self.gutters.items():
            shown = [self.pictures[key] for key in self.cuts if key[1] == axis]
            gutter.setPicture(shown[0] if shown else None)
            gutter.setFixedWidth(gutter.widthFor(max(numbers, default=0)))
            self.titles[axis].setToolTip("\n".join(
                self._where(self.cuts[key]) for key in self.cuts if key[1] == axis
            ))
        self._placeHeads()
        self._applyLook()
        self._sayHeight()

        if self.near is None:
            self.problems.append(
                "The section the cuts went through is no longer in the series. "
                "Select a trace and choose Side view again."
            )
        elif not numbers:
            self.problems.append("No sections in this range. Change Sections under View options.")
        self.numbers = numbers
        self.rows = {self._fileKey(self.files[n]): n for n in numbers}
        self.fieldChanged()
        if numbers and self.cuts:
            self._startReading({i: list(self.cuts) for i in range(len(numbers))}, quiet=False)
        else:
            self._finish()

    @staticmethod
    def _where(cut) -> str:
        x, y = cut.center
        if cut.axis == ALONG_X:
            return f"{cut.alignment}: along x, at y = {y:.2f} µm"
        return f"{cut.alignment}: along y, at x = {x:.2f} µm. The upper end is at the right."

    def _center(self, alignment):
        """Where the cuts go through in an alignment's field, or None. It is
        the same place in the tissue in each, on the section it was chosen on
        and no other: the object can be elsewhere on the next one."""
        source = self.sources.get(self.near)
        tform = source.tforms.get(alignment) if source is not None else None
        return tform.map(*(v * source.mag for v in self.place)) if tform is not None else None

    def _measures(self, n : int):
        """What the series has measured of the object's traces on a section.
        They change with the traces, and no file is read for them."""
        found = self.series.data.getTraceData(self.name, n) if self.name else None
        return found and [(t.closed, t.length, t.area, t.radius, t.centroid) for t in found]

    def _outlinesOn(self, n : int) -> list:
        """The object's outlines on a section, read once until they change."""
        measures = self._measures(n)
        if n not in self.outlines or measures != self.traced[n]:
            self.traced[n] = measures
            self.outlines[n] = []
            self.unreadable.pop(n, None)
            if measures or n in self.on:
                try:
                    self.outlines[n] = objectOutlines(self.series, n, self.name, self.live)
                except (OSError, ValueError, KeyError) as e:
                    self.unreadable[n] = f"The traces of section {n} could not be read ({e})."
        return self.outlines[n]

    def readChanged(self):
        """Read again the rows that are no longer what the series has, and only
        those: after a move, an edit or an undo, here or on every section."""
        if not self.isVisible() or self.redraw_timer.isActive():
            return
        if self._busy() or not self.stopped.is_set():
            self.update_timer.start()
            return
        self._sayKeys()
        shown = self._shownAlignments()
        if self._alignmentsNow() != self.names:
            self._fillAlignments()
            if self._shownAlignments() != shown:
                self.redraw()
                return
        sections = self.series.sections
        if sections != self.files:
            before, now = ({self._fileKey(f): n for n, f in files.items()} for files in (self.files, sections))
            if before != now:
                # inserted, deleted or in another order
                self._setRange(*(self._followed(box.value()) for box in (self.first, self.last)))
                self.redraw()
                return
            self.files = dict(sections)  # saved under another name
        if not self.cuts:
            return

        self.live = self._heldSections()
        jobs, moved = {}, []
        for i, n in enumerate(self.numbers):
            if any(self.pictures[key].rows[i] is None for key in self.cuts):
                continue  # a read that was canceled left it out
            old, new = self.sources[n], sectionSource(self.series, n, self.live)
            if (new.thickness, new.mag) != (old.thickness, old.mag):
                self.redraw()
                return
            if placeKey(new, shown) != self.places[n]:
                moved.append(n)
            elif imageKey(new) == imageKey(old):
                if self._measures(n) != self.traced.get(n):
                    jobs[i] = []  # its traces alone
                continue
            jobs[i] = list(self.cuts)
            self.sources[n] = new
        if self.near in moved and len(moved) > 1:
            # not one section that was moved: the place itself is elsewhere now
            self.redraw()
            return
        # the section the cuts were placed on, moved alone, moves in the
        # picture as any other does, and the cuts stay until the next redraw
        if jobs:
            self._startReading(jobs, quiet=len(jobs) <= READ_QUIETLY)
        else:
            self.live = []

    def _startReading(self, jobs : dict, quiet : bool):
        """Read rows on other threads, and show each as it comes.

            Params:
                jobs (dict): row index -> the pictures to read it for, or none
                    when only the object's marks are to be made again
                quiet (bool): True to leave out the progress bar
        """
        self.stopped = stopped = threading.Event()
        self.waiting = set(jobs)
        self.asked = len(jobs)
        shown = self._shownAlignments()
        self.places = {n: placeKey(source, shown) for n, source in self.sources.items()}

        def read(index, source, keys):
            if stopped.is_set():
                return
            rows = []
            if keys:
                with IMAGE_MEMORY.hold(imageBytes(source)):
                    if stopped.is_set():
                        return
                    rows = readRows(source, [cuts[key] for key in keys])
            if not stopped.is_set():
                self.rows_read.emit((stopped, index, keys, rows))

        cuts = dict(self.cuts)
        # from the cut's own section outward, so what matters comes first
        for i in sorted(jobs, key=lambda i: abs(self.numbers[i] - self.near)):
            self.readers.submit(read, i, self.sources[self.numbers[i]], jobs[i])
        if quiet:
            return
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.show()
        self.cancel_button.show()
        self.result = ""
        self._say("")
        self._setHint(f"Reading {len(jobs)} sections...")

    def _showRows(self, result : tuple):
        """Put one section's rows in the pictures, on the GUI thread, which is
        also where the object's traces are read (objectOutlines says why)."""
        stopped, index, keys, rows = result
        if stopped is not self.stopped or stopped.is_set():
            return
        n = self.numbers[index]
        if self._numberNow(n) == n and n not in self.series.data["sections"]:
            # the lists are refreshing, and their progress bar let this in
            QTimer.singleShot(50, lambda: self._showRows(result))
            return
        if self._numberNow(n) != n or self._magNow(n) != self.sources[n].mag:
            # renumbered or calibrated since this read began, and perhaps not
            # done yet: its progress bar lets these signals in
            self._endRead()
            self.redrawSoon()
            return
        outlines = self._outlinesOn(n)
        read = dict(zip(keys, rows))
        for key, cut in self.cuts.items():
            tform = self.sources[n].tforms.get(cut.alignment)
            marks = crossings(outlines, tform, cut) if tform is not None else []
            if key in read:
                self.pictures[key].setRow(index, read[key], marks)
            else:
                self.pictures[key].setMarks(index, marks)
        self.waiting.discard(index)
        self.progress.setValue(self.asked - len(self.waiting))
        if not self.waiting:
            self._finish()

    def _endRead(self):
        self.stopped.set()
        self.progress.hide()
        self.cancel_button.hide()

    def _finish(self, text : str = ""):
        """End a read, and say what there is to say about the pictures.

            Params:
                text (str): what is to be said of the read itself
        """
        self._endRead()
        problems = [*self.problems, *(self.unreadable[n] for n in sorted(self.unreadable))]
        own = self.objectAlignment()
        if own and own not in self.series.alignmentNames():
            problems.insert(0, f'The object\'s alignment "{own}" is not in the series.')
        if self.cuts and self.name is not None and not problems and not self._isTraced():
            problems.append(f'"{self.name}" is no longer in the series, so it is not marked.')
        self.live = []
        if text:
            problems.append(text)
        if len(problems) > 2:
            problems[1:] = [f"There are {len(problems) - 1} more problems."]
        # a message about something else stays: a row read again is no news
        about_this = self.message == self.result
        self.result = " ".join(problems)
        if about_this:
            self._say(self.result)
        gap = any(self.pictures[key].hasGap() for key in self.cuts)
        self._setHint(
            "Click a row to go to that section." + (" Hatched: no image there." if gap else "")
            if self.numbers and self.cuts else ""
        )
        # what changed while it read
        self.update_timer.start()

    def _isTraced(self) -> bool:
        return any(self._outlinesOn(n) for n in self.sources)

    def cancel(self, *_):
        """Stop reading, and drop a redraw that waits for the controls to
        settle. Rows read so far stay; a read under way finishes into nothing."""
        self.redraw_timer.stop()
        self.update_timer.stop()
        if self.stopped.is_set():
            return
        for index in self.waiting:
            for picture in (self.pictures[key] for key in self.cuts):
                picture.setRow(index, None, [])
        self._finish(f"Canceled: {len(self.waiting)} of {self.asked} sections were not read.")

    # ------------------------------------------------------------------ show

    def _applyLook(self, *_):
        for picture in self.pictures.values():
            picture.setStretch(self.stretch.currentData())
            picture.setMarksShown(self.marks.isChecked())
        for gutter in self.gutters.values():
            gutter.update()

    def _say(self, text : str, problem=True):
        """Show a message until the next one."""
        self.message = text
        self.message_label.setText(text)
        self.message_label.setVisible(bool(text))
        self.warning.setVisible(bool(text) and problem)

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
        """The microns per pixel that the series has for section n."""
        return self.series.data["sections"][n]["mag"]

    def fieldChanged(self):
        """Mark the row of the section the field shows now, and look a moment
        later for what else changed. Called at the end of each redraw of the
        field, so nothing is compared here."""
        file = self.series.sections.get(self.mainwindow.field.section.n)
        n = self.rows.get(self._fileKey(file)) if file is not None else None
        for picture in self.pictures.values():
            picture.setCurrent(n)
        for gutter in self.gutters.values():
            gutter.update()
        self.update_timer.start()

    def _sayKeys(self):
        """Say what the arrow keys do to the section in the field, while it
        shows the object's own alignment and so do the pictures."""
        series, section = self.series, self.mainwindow.field.section
        own = self.objectAlignment()
        about = own == series.alignment != "no-alignment" and own in self._shownAlignments()
        self.keys_row.setVisible(about)
        if not about:
            return
        selected = bool(section.selected_traces or section.selected_ztraces)
        hidden = self.mainwindow.field.hide_trace_layer  # and then the menu deselects nothing
        if selected:
            text = "Arrow keys move the selected traces." + (" Show the traces to deselect them." if hidden else "")
        elif section.align_locked:
            text = f"Section {section.n} is locked."
        else:
            text = f"Arrow keys move section {section.n}, image and traces together."
        self.keys_label.setText(text)
        self.deselect_button.setVisible(selected and not hidden)
        self.unlock_button.setVisible(not selected and section.align_locked)

    def _unlock(self):
        self.mainwindow.field.unlockSection()
        self._sayKeys()
        self.mainwindow.field.setFocus()

    def _deselect(self):
        self.mainwindow.field.deselectAllTraces()
        self._sayKeys()
        self.mainwindow.field.setFocus()

    def goToSection(self, n : int):
        """Show the section drawn as n in the field."""
        self._say(self.result)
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
        super().closeEvent(event)

    def seriesClosed(self):
        """Close, and let go of everything read from the series."""
        self.close()
        self.sources, self.outlines, self.live, self.cuts = {}, {}, [], {}
        self.traced, self.places = {}, {}
        self.files, self.numbers, self.rows = {}, [], {}
        for gutter in self.gutters.values():
            gutter.setPicture(None)
        for picture in self.pictures.values():
            picture.setCut(None, [], [])
