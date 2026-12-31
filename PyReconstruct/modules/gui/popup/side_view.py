"""The side view: a panel that shows cuts down through the stack.

It reads and draws. Nothing in it changes the series, the field's view or a
file. A click on a row moves the field to that section through changeSection,
with all that paging does: a drawing under way ends and edits are written to
the working files.
"""

import math
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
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
    imageBytes,
    objectOutlines,
    outlineCenter,
    readRows,
    sectionSources,
)
from PyReconstruct.modules.datatypes import section_map

NO_ALIGNMENT = "None"
# a new cut shows this many sections on each side of the current one at most
SECTIONS_EACH_SIDE = 50
# and this many past each end of the object
SECTIONS_PAST_OBJECT = 5
DEFAULT_WIDTH = 10.0
# None fills the panel's height
STRETCHES = (None, 1, 2, 3, 5, 10, 20)
# the least height of a row when they fill the panel, so each can be clicked
LEAST_ROW = 4
# and the most pixels a picture grows to so that a thin section can be clicked
MOST_HEIGHT = 8000
# the panel's first width: a share of the main window's, within these
SHARE, NARROWEST, WIDEST = 0.4, 380, 640

GAP = QColor(58, 84, 122)
UNREAD = QColor(38, 38, 38)


def tickStep(span : float, count : int) -> float:
    """A round step (1, 2 or 5 times a power of ten) that puts about `count`
    ticks in `span`."""
    raw = span / max(1, count)
    power = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5):
        if raw <= m * power * 1.0001:
            return m * power
    return 10 * power


class CutPicture(QWidget):
    """One cut: a row for each section, the first section at the top."""

    GUTTER = 44
    AXIS = 22

    hovered = Signal(str)
    clicked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(self.GUTTER + 116)
        self.color = QColor(255, 255, 0)
        self.show_marks = True
        self.stretch = 1     # None fills `room`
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
        # as drawn: gray where there is image, GAP where there is none
        self.pixels = np.full((len(numbers), COLUMNS), UNREAD.rgba(), np.uint32)
        self.fitHeight()
        self.update()

    def setRow(self, index : int, row : Row, marks : list):
        self.rows[index] = row
        self.marks[index] = marks
        gray = row.values.astype(np.uint32)
        self.pixels[index] = np.where(
            row.inside, 0xFF000000 | gray << 16 | gray << 8 | gray, GAP.rgba()
        )
        self.update()

    def setStretch(self, stretch):
        self.stretch = stretch
        self.fitHeight()
        self.update()

    def setRoom(self, room : int):
        """Say how high the rows may be together when they fill the panel."""
        self.room = room
        self.fitHeight()
        self.update()

    def setCurrent(self, n):
        """Point at the row of the section the field shows, if there is one."""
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
        return max(1, self.width() - self.GUTTER)

    def rowScale(self) -> float:
        """Screen pixels per micron of section thickness."""
        if self.cut is None:
            return 1.0
        to_scale = self.pictureWidth() / self.cut.width
        if self.stretch is not None:
            return to_scale * self.stretch
        if self.edges[-1] <= 0:
            return to_scale
        high = max(self.room, LEAST_ROW * len(self.numbers))
        # a section much thinner than the others still gets a pixel to click
        thinnest = min(t for t in np.diff(self.edges) if t > 0)
        high = max(high, min(self.edges[-1] / thinnest, MOST_HEIGHT))
        # never flatter than to scale: that would hide a step
        return max(to_scale, high / self.edges[-1])

    def stretched(self) -> str:
        """How many times higher than to scale the rows are, or ""."""
        times = self.rowScale() * self.cut.width / self.pictureWidth()
        text = f"{times:.1f}".removesuffix(".0")
        return "" if text == "1" else text

    def fitHeight(self):
        self.setFixedHeight(self.AXIS + max(1, round(self.edges[-1] * self.rowScale())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitHeight()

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
        if index is None or x < self.GUTTER:
            return ""
        at = (x - self.GUTTER) / self.pictureWidth()
        away = (at - 0.5) * self.cut.width
        text = f"Section {self.numbers[index]}, {away:+.2f} µm from the center"
        row = self.rows[index]
        if row is not None and not row.inside[min(COLUMNS - 1, int(at * COLUMNS))]:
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
            self.paintSectionNumbers(painter)
            self.paintDistances(painter)
            self.paintCurrent(painter)
            if self.stretched():
                self.paintNote(painter, f"Height {self.stretched()}×")
        painter.end()

    def paintRows(self, painter, rect):
        first = math.floor(self._lineAt(max(self.AXIS, rect.top())) + 1e-6)
        end = math.ceil(self._lineAt(min(rect.bottom() + 1, self.height())) - 1e-6)
        if end <= first:
            return
        pixels = np.ascontiguousarray(self.pixels[self._rowsOnLines(np.arange(first, end))])
        image = QImage(pixels.data, COLUMNS, end - first, COLUMNS * 4, QImage.Format_ARGB32)
        # on whole lines, so each is drawn from one row
        ratio = self.devicePixelRatioF()
        painter.drawImage(QRectF(
            self.GUTTER, (first - self._lineAt(0)) / ratio, self.pictureWidth(), (end - first) / ratio,
        ), image)

    def paintMarks(self, painter, rect):
        painter.setPen(QPen(self.color, 2))
        scale = self.rowScale()
        for i, marks in enumerate(self.marks):
            y0, y1 = (self.AXIS + e * scale for e in self.edges[i:i + 2])
            if y1 < rect.top() or y0 > rect.bottom():
                continue
            for away in marks:
                x = self.GUTTER + (away / self.cut.width + 0.5) * self.pictureWidth()
                painter.drawLine(QPointF(x, y0), QPointF(x, max(y1, y0 + 2)))

    def paintSectionNumbers(self, painter):
        painter.setPen(self.palette().windowText().color())
        middles = (self.edges[:-1] + self.edges[1:]) / 2 * self.rowScale() + self.AXIS
        step = painter.fontMetrics().height() * 1.6
        last = -math.inf
        for n, y in zip(self.numbers, middles):
            if y - last >= step:
                painter.drawText(QRectF(0, y - 10, self.GUTTER - 8, 20), Qt.AlignRight | Qt.AlignVCenter, str(n))
                painter.drawLine(QPointF(self.GUTTER - 5, y), QPointF(self.GUTTER - 1, y))
                last = y

    def paintCurrent(self, painter):
        """An arrow at the row of the section the field shows."""
        if self.current not in self.numbers:
            return
        i = self.numbers.index(self.current)
        y = self.AXIS + (self.edges[i] + self.edges[i + 1]) / 2 * self.rowScale()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.palette().windowText())
        tip = self.GUTTER - 1
        painter.drawPolygon(QPolygonF([
            QPointF(tip, y), QPointF(tip - 9, y - 6), QPointF(tip - 9, y + 6),
        ]))
        painter.restore()

    def paintDistances(self, painter):
        painter.setPen(self.palette().windowText().color())
        half = self.cut.width / 2
        step = tickStep(self.cut.width, max(2, self.pictureWidth() // 90))
        for k in range(-int(half / step), int(half / step) + 1):
            x = self.GUTTER + (k * step / self.cut.width + 0.5) * self.pictureWidth()
            painter.drawLine(QPointF(x, self.AXIS - 4), QPointF(x, self.AXIS - 1))
            text = f"{k * step:g} µm" if k == 0 else f"{k * step:+g}"
            wide = painter.fontMetrics().horizontalAdvance(text)
            left = min(max(x - wide / 2, self.GUTTER), self.width() - wide)
            painter.drawText(QPointF(left, self.AXIS - 7), text)

    def paintNote(self, painter, text : str):
        size = painter.fontMetrics().size(0, text) + QSize(12, 6)
        box = QRectF(self.width() - size.width() - 6, self.AXIS + 6, size.width(), size.height())
        painter.fillRect(box, QColor(0, 0, 0, 170))
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(box, Qt.AlignCenter, text)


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
        self.outlines = {}        # section number -> the object's outlines
        self.files = {}           # section number -> its file, as last drawn
        self.mags = {}            # and its microns per pixel
        self.notice = ""          # stays in front of every message
        # one pool for every read, so a read under way when the next one starts
        # still counts toward the limit
        self.readers = ThreadPoolExecutor(MAX_READERS, thread_name_prefix="side-view")
        self.stopped = threading.Event()  # set once that read is over
        self.stopped.set()
        self.waiting = 0          # sections it has still to read
        self.numbers = []         # the sections drawn, a row each
        self.rows = {}            # and each one by its file (_fileKey)

        self._buildControls()
        self._buildPictures()

        self.redraw_timer = QTimer(self)
        self.redraw_timer.setSingleShot(True)
        self.redraw_timer.setInterval(250)
        self.redraw_timer.timeout.connect(self.redraw)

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
        for box in (self.left, self.right):
            # a long name is cut short, not the panel made wide
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(6)
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            box.activated.connect(self.redrawSoon)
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
            self.stretch.addItem({None: "Fill", 1: "To scale"}.get(s, f"{s}×"), s)
        self.stretch.currentIndexChanged.connect(self._applyLook)
        self.marks = QCheckBox("Mark the object")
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
            row.addWidget(QLabel(text))
            for w in widgets:
                row.addWidget(w)
            return row

        # one column of names, so the two alignments' boxes line up
        names = QGridLayout()
        names.setHorizontalSpacing(6)
        names.setVerticalSpacing(4)
        names.setColumnStretch(1, 1)
        for row, (text, box) in enumerate((("Alignment", self.left), ("Compare with", self.right))):
            names.addWidget(QLabel(text), row, 0)
            names.addWidget(box, row, 1)
        middle = QHBoxLayout()
        middle.addLayout(labeled("Sections", self.first, QLabel("to"), self.last))
        middle.addStretch()
        middle.addLayout(labeled("Width", self.width_um))
        below = QHBoxLayout()
        below.addLayout(labeled("Height", self.stretch))
        below.addStretch()
        below.addWidget(self.marks)
        below.addStretch()
        below.addWidget(self.redraw_button)

        self.controls = QVBoxLayout()
        self.controls.setSpacing(4)
        for row in (names, middle, below):
            self.controls.addLayout(row)

    def _buildPictures(self):
        self.pictures = {}
        self.titles = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)  # a style's own is not a number here: -1
        grid.setContentsMargins(0, 0, 0, 0)
        for column in (0, 1):
            grid.setColumnStretch(column, 1)
            for axis in (ALONG_X, ALONG_Y):
                title = QLabel()
                title.setContentsMargins(0, 6, 0, 0)
                title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                picture = CutPicture()
                picture.hovered.connect(self._showStatus)
                picture.clicked.connect(self.goToSection)
                grid.addWidget(title, axis * 2, column)
                grid.addWidget(picture, axis * 2 + 1, column, Qt.AlignTop)
                self.titles[column, axis] = title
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

        self.status = QLabel()
        self.status.setWordWrap(True)  # a long message must not widen the window
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(200)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.cancel_button)
        self.progress.hide()
        self.cancel_button.hide()
        self.message = ""

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 6, 4, 6)
        layout.setSpacing(4)
        layout.addLayout(self.controls)
        layout.addWidget(scroll, 1)
        layout.addLayout(bottom)
        self.setWidget(body)

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self._shareHeight()
        return super().eventFilter(watched, event)

    def _shareHeight(self):
        """Give the two cuts of a column the height the panel has for rows."""
        grid = self.grid
        titles = sum(
            max(self.titles[column, axis].sizeHint().height() for column in (0, 1))
            for axis in (ALONG_X, ALONG_Y)
        )
        free = self.scroll.viewport().height() - titles - 4 * grid.verticalSpacing()
        for picture in self.pictures.values():
            picture.setRoom(max(0, free // 2 - CutPicture.AXIS))

    # ------------------------------------------------------------------ what

    def showSelection(self, compare=None, trace=None):
        """Cut through the field's selected trace, or through the middle of
        its view when none is selected, and bring the window up. Only this
        chooses the place: until the next time, the cuts stay there.

            Params:
                compare (str): the alignment for the right side, if not the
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
        left, right = self._firstAlignments()
        self._fillAlignments(left, compare or right)
        self._firstRange()
        self.show()
        self.raise_()
        self.fieldChanged()
        self.redraw()

    def objectAlignment(self):
        """The object's own alignment, or None."""
        return self.series.getAttr(self.name, "alignment") if self.name else None

    def _firstAlignments(self) -> tuple:
        """The object's own alignment beside the one the field shows. With one
        of them only, "default" is what to compare with when there is one."""
        names = self.series.alignmentNames()
        shown = self.series.alignment
        own = self.objectAlignment()
        left = own if own in names else shown
        right = next((a for a in (shown, "default") if a in names and a != left), None)
        return left, right

    def _fillAlignments(self, left : str, right):
        own = self.objectAlignment()
        names = sorted(self.series.alignmentNames(), key=lambda a: (a == "no-alignment", a.lower()))
        for box, chosen in ((self.left, left), (self.right, right)):
            box.clear()
            if box is self.right:
                box.addItem(NO_ALIGNMENT, None)
            for name in names:
                box.addItem(f"{name} (this object's)" if name == own else name, name)
            box.setCurrentIndex(max(0, box.findData(chosen)))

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
            box.blockSignals(True)
            box.setRange(min(self.series.sections), max(self.series.sections))
            box.setValue(n)
            box.blockSignals(False)

    # ------------------------------------------------------------------ read

    def redrawSoon(self, *_):
        self.redraw_timer.start()

    def redraw(self, *_):
        """Read every row again in the same place, with the controls as they
        are now."""
        if self.isHidden():
            # closing took the focus from a box, and its new number asked
            return
        if self.series.sectionPassRunning():
            # its progress bar let this in, with the section index or the
            # pixel sizes half done
            self.redraw_timer.start()
            return
        self.cancel()
        self._fillAlignments(self.left.currentData(), self.right.currentData())
        field = self.mainwindow.field
        self.live = [s for s in (field.section, field.b_section) if s is not None]
        self.outlines = {}
        self.sources = sectionSources(self.series, self.live)
        self.files = dict(self.series.sections)
        self.mags = {n: self._magNow(n) for n in self.sources}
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
        self.notice = ""
        self.cuts = {}
        alignments = (self.left.currentData(), self.right.currentData())
        for column, alignment in enumerate(alignments):
            center = self._center(alignment)
            for axis in (ALONG_X, ALONG_Y):
                cut = Cut(alignment, center, axis, self.width_um.value()) if center else None
                picture, title = self.pictures[column, axis], self.titles[column, axis]
                picture.setCut(cut, numbers if cut else [], thicknesses if cut else [])
                title.setText(self._title(alignment, cut))
                title.setToolTip(title.text())
                picture.setVisible(alignment is not None)
                title.setVisible(alignment is not None)
                if cut is not None:
                    self.cuts[column, axis] = cut
            self.grid.setColumnStretch(column, int(alignment is not None))
        self._applyLook()

        if self.near is None:
            self.problems.append(
                "The section the cuts went through is no longer in the series. "
                "Select a trace and choose Side view again"
            )
        elif self.name is not None and not any(self._outlinesOn(n) for n in self.sources) and not self.problems:
            self.notice = f'"{self.name}" is no longer in the series, so it is not marked. '
        self.numbers = numbers
        self.rows = {self._fileKey(self.files[n]): n for n in numbers}
        self.fieldChanged()
        if numbers and self.cuts:
            self._startReading()
        else:
            self._finish()

    def _title(self, alignment, cut) -> str:
        """Short, as the boxes above name the alignments. The left picture is
        the first alignment, the right one what it is compared with."""
        if alignment is None:
            return ""
        if cut is None:
            why = "no section to cut through" if self.near is None else f"no transform on section {self.near}"
            return f"{alignment}: {why}"
        x, y = cut.center
        where = f"along x, at y = {y:.2f} µm" if cut.axis == ALONG_X else f"along y, at x = {x:.2f} µm"
        return f"{alignment}: {where}"

    def _center(self, alignment):
        """Where the cuts go through in an alignment's field, or None. It is
        the same place in the tissue in each, on the section it was chosen on
        and no other: the object can be elsewhere on the next one."""
        source = self.sources.get(self.near)
        tform = source.tforms.get(alignment) if source is not None else None
        return tform.map(*(v * source.mag for v in self.place)) if tform is not None else None

    def _outlinesOn(self, n : int) -> list:
        """The object's outlines on a section, read once for each redraw."""
        if n not in self.on:
            return []
        if n not in self.outlines:
            try:
                self.outlines[n] = objectOutlines(self.series, n, self.name, self.live)
            except (OSError, ValueError, KeyError) as e:
                self.outlines[n] = []
                self.problems.append(f"The traces of section {n} could not be read ({e})")
        return self.outlines[n]

    def _startReading(self):
        self.stopped = stopped = threading.Event()
        self.waiting = len(self.numbers)
        keys, cuts = list(self.cuts), list(self.cuts.values())

        def read(index, source):
            if stopped.is_set():
                return
            with IMAGE_MEMORY.hold(imageBytes(source)):
                if stopped.is_set():
                    return
                rows = readRows(source, cuts)
            if not stopped.is_set():
                self.rows_read.emit((stopped, index, keys, rows))

        # from the cut's own section outward, so what matters comes first
        for i in sorted(range(len(self.numbers)), key=lambda i: abs(self.numbers[i] - self.near)):
            self.readers.submit(read, i, self.sources[self.numbers[i]])
        self.progress.setRange(0, len(self.numbers))
        self.progress.setValue(0)
        self.progress.show()
        self.cancel_button.show()
        self._say(f"Reading {len(self.numbers)} sections...")

    def _showRows(self, result : tuple):
        """Put one section's rows in the pictures, on the GUI thread, which is
        also where the object's traces are read (objectOutlines says why)."""
        stopped, index, keys, rows = result
        if stopped is not self.stopped or stopped.is_set():
            return
        n = self.numbers[index]
        if self._numberNow(n) != n:
            # renumbered since this read began, and perhaps not done yet: its
            # progress bar lets these signals in
            self._finish("The sections were renumbered. Click Redraw.")
            return
        if n not in self.series.data["sections"]:
            # the lists are refreshing, and their progress bar let this in
            QTimer.singleShot(50, lambda: self._showRows(result))
            return
        if self._magNow(n) != self.mags[n]:
            self._finish("The pixel size changed. Click Redraw.")
            return
        outlines = self._outlinesOn(n)
        for key, row in zip(keys, rows):
            cut = self.cuts[key]
            tform = self.sources[n].tforms.get(cut.alignment)
            marks = crossings(outlines, tform, cut) if tform is not None else []
            self.pictures[key].setRow(index, row, marks)
        self.waiting -= 1
        self.progress.setValue(len(self.numbers) - self.waiting)
        if not self.waiting:
            self._finish()

    def _finish(self, text : str = None):
        self.stopped.set()
        self.live = []
        self.progress.hide()
        self.cancel_button.hide()
        if text is None:
            own = self.objectAlignment()
            if own and own not in self.series.alignmentNames():
                self.problems.insert(0, f'The object\'s alignment "{own}" is not in the series')
            text = "Click a row to go to that section. Blue: no image there." if self.cuts else ""
            if self.problems:
                more = f" and {len(self.problems) - 1} more" if len(self.problems) > 1 else ""
                text = f"{self.problems[0]}{more}. {text}".strip()
        self._say(text)

    def cancel(self, *_):
        """Stop reading, and drop a redraw that waits for the controls to
        settle. Rows read so far stay; a read under way finishes into nothing."""
        self.redraw_timer.stop()
        if self.stopped.is_set():
            return
        left = self.waiting
        self._finish(f"Canceled: {left} of {len(self.numbers)} sections were not read.")

    # ------------------------------------------------------------------ show

    def _applyLook(self, *_):
        for picture in self.pictures.values():
            picture.setStretch(self.stretch.currentData())
            picture.setMarksShown(self.marks.isChecked())

    def _say(self, text : str):
        self.message = (self.notice + text).strip()
        self.status.setText(self.message)

    def _showStatus(self, text : str):
        self.status.setText(text or self.message)

    def _numberNow(self, n : int):
        """The number that the section drawn as n has now, or None if it is no
        longer in the series. Its file tells: that stays when sections are
        inserted, deleted or renumbered."""
        return self.series.sectionOfFile(self.files[n], n)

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
        """Point at the row of the section the field shows now."""
        file = self.series.sections.get(self.mainwindow.field.section.n)
        n = self.rows.get(self._fileKey(file)) if file is not None else None
        for picture in self.pictures.values():
            picture.setCurrent(n)

    def goToSection(self, n : int):
        """Show the section drawn as n in the field."""
        # so the next key acts on the field, not on a number left in a box
        self.mainwindow.field.setFocus()
        now = self._numberNow(n)
        if now is None:
            self._say(f"Section {n} is no longer in the series. Click Redraw.")
            return
        if now != self.mainwindow.field.section.n:
            if self.mainwindow.field.propagate_tform:
                self._say("End propagation recording first: it would change the transform of the section you go to.")
                return
            self.mainwindow.changeSection(now)
        if now != n:
            self._say(f"This row is section {now} now. Click Redraw to number the rows again.")

    def closeEvent(self, event):
        self.cancel()
        super().closeEvent(event)

    def seriesClosed(self):
        """Close, and let go of everything read from the series."""
        self.close()
        self.sources, self.outlines, self.live, self.cuts = {}, {}, [], {}
        self.files, self.numbers, self.rows = {}, [], {}
        for picture in self.pictures.values():
            picture.setCut(None, [], [])
