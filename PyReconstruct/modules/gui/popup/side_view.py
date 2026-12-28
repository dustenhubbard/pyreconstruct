"""The side view: a window that shows cuts down through the stack.

It reads and draws. Nothing in it changes the series, the field's view or a
file. A click on a row moves the field to that section through changeSection,
with all that paging does: a drawing under way ends and edits are written to
the working files.
"""

import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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
    cutCenter,
    imageBytes,
    objectOutlines,
    outlineCenter,
    readRows,
    sectionSources,
)

NO_ALIGNMENT = "None"
# a new cut shows this many sections on each side of the current one at most
SECTIONS_EACH_SIDE = 50
# and this many past each end of the object
SECTIONS_PAST_OBJECT = 5
DEFAULT_WIDTH = 10.0
STRETCHES = (1, 2, 3, 5, 10, 20)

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


def sameOutlines(a : list, b : list) -> bool:
    """Whether two lists of (points, closed) outlines are one. Saving rounds
    points."""
    return len(a) == len(b) and all(
        p[1] == q[1] and p[0].shape == q[0].shape and np.allclose(p[0], q[0], rtol=0, atol=1e-6)
        for p, q in zip(a, b)
    )


class StatusLine(QLabel):
    """Tells which text has been on screen."""

    painted = Signal(str)

    def paintEvent(self, event):
        super().paintEvent(event)
        self.painted.emit(self.text())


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
        self.setMinimumWidth(self.GUTTER + 160)
        self.color = QColor(255, 255, 0)
        self.show_marks = True
        self.stretch = 1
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

    def setStretch(self, stretch : int):
        self.stretch = stretch
        self.fitHeight()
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
        return self.pictureWidth() / self.cut.width * self.stretch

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
            if self.stretch != 1:
                self.paintNote(painter, f"Height stretched {self.stretch}×")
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


class SideViewWindow(QWidget):
    """Cuts along x and along y through one place, in one or two alignments."""

    # (run, row index, picture keys, rows), sent by a reading thread
    rows_read = Signal(object)

    def __init__(self, mainwindow):
        super().__init__(mainwindow, Qt.Window)
        self.rows_read.connect(self._showRows, Qt.QueuedConnection)
        self.mainwindow = mainwindow
        self.setWindowTitle("Side view")
        self.resize(1040, 720)

        self.name = None          # the object, or None for the view's middle
        self.trace = None         # its selected trace
        self.drawn = []           # the object's outlines there when it was last found
        self.question = ""        # asks for a selection, once that trace is lost
        self.asked_at = None      # when the question came on screen
        self.near = None          # the section the cut's place is taken from
        self.near_file = None     # and its file, which it keeps when renumbered
        self.place = None         # that place, before any transform
        self.from_section = None  # the section the rows are read outward from
        self.outlines = {}        # section number -> the object's outlines
        self.files = {}           # section number -> its file, as last drawn
        # one pool for every read, so a read under way when the next one starts
        # still counts toward the limit
        self.readers = ThreadPoolExecutor(MAX_READERS, thread_name_prefix="side-view")
        self.stopped = threading.Event()  # set once that read is over
        self.stopped.set()
        self.waiting = 0          # sections it has still to read

        self._buildControls()
        self._buildPictures()

        self.redraw_timer = QTimer(self)
        self.redraw_timer.setSingleShot(True)
        self.redraw_timer.setInterval(250)
        self.redraw_timer.timeout.connect(self.redraw)

    @property
    def series(self):
        # never kept: the window outlives a series that is closed
        return self.mainwindow.series

    def _buildControls(self):
        self.left = QComboBox()
        self.right = QComboBox()
        for box in (self.left, self.right):
            box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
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
            self.stretch.addItem("To scale" if s == 1 else f"{s}×", s)
        self.stretch.currentIndexChanged.connect(self._applyLook)
        self.marks = QCheckBox("Mark the object")
        self.marks.setChecked(True)
        self.marks.toggled.connect(self._applyLook)
        self.redraw_button = QPushButton("Redraw")
        self.redraw_button.setToolTip("Read the images, traces and alignments again")
        self.redraw_button.clicked.connect(lambda: self.redraw(clicked=True))

        def labeled(text, *widgets):
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(QLabel(text))
            for w in widgets:
                row.addWidget(w)
            return row

        above = QHBoxLayout()
        above.setSpacing(18)
        above.addLayout(labeled("Alignment", self.left))
        above.addLayout(labeled("Compare with", self.right))
        above.addStretch()
        above.addWidget(self.redraw_button)
        below = QHBoxLayout()
        below.setSpacing(18)
        below.addLayout(labeled("Sections", self.first, QLabel("to"), self.last))
        below.addLayout(labeled("Width", self.width_um))
        below.addLayout(labeled("Height", self.stretch))
        below.addWidget(self.marks)
        below.addStretch()

        self.controls = QVBoxLayout()
        self.controls.addLayout(above)
        self.controls.addLayout(below)

    def _buildPictures(self):
        self.pictures = {}
        self.titles = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        for column in (0, 1):
            grid.setColumnStretch(column, 1)
            for axis in (ALONG_X, ALONG_Y):
                title = QLabel()
                title.setContentsMargins(CutPicture.GUTTER, 8, 0, 0)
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
        scroll.setWidget(content)
        self.scroll = scroll

        self.status = StatusLine()
        self.status.painted.connect(self._questionShown)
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

        layout = QVBoxLayout(self)
        layout.addLayout(self.controls)
        layout.addWidget(scroll, 1)
        layout.addLayout(bottom)

    # ------------------------------------------------------------------ what

    def showSelection(self):
        """Cut through the field's selected trace, or through the middle of
        its view when none is selected, and bring the window up."""
        section = self.mainwindow.field.section
        self.near = section.n
        self.near_file = self.series.sections[section.n]
        self.drawn = []
        self._ask("")
        self.trace = trace = section.selected_traces[0] if section.selected_traces else None
        if trace is not None:
            self.name = trace.name
            color = QColor(*trace.color)
            self.place = outlineCenter([(np.array(list(trace.points), float), trace.closed)])
        else:
            self.name = None
            color = QColor(255, 255, 0)
            x, y, w, h = self.series.window
            self.place = section.tform.map(x + w / 2, y + h / 2, inverted=True)
        for picture in self.pictures.values():
            picture.setMarkColor(color)
        self.marks.setEnabled(self.name is not None)
        self.setWindowTitle(f"Side view: {self.name}" if self.name else "Side view")
        self._fillAlignments(*self._firstAlignments())
        self._firstRange()
        self.show()
        self.raise_()
        self.activateWindow()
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

    def redraw(self, clicked : bool = False):
        """Read every row again, with the controls as they are now.

            Params:
                clicked (bool): the user clicked Redraw, which can answer the
                    question that _followTrace asks
        """
        self.cancel()
        self._fillAlignments(self.left.currentData(), self.right.currentData())
        field = self.mainwindow.field
        self.live = [s for s in (field.section, field.b_section) if s is not None]
        self.outlines = {}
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
        if self.name is not None and self.near is not None:
            self._followTrace(self._outlinesOn(self.near), clicked)
        # with its section deleted, the object is looked for from the middle
        near = self.near if self.near is not None else (low + high) // 2
        self.cuts = {}
        alignments = (self.left.currentData(), self.right.currentData())
        for column, alignment in enumerate(alignments):
            center = None
            if alignment is not None:
                center = cutCenter(self.sources, alignment, near, self._pointOn)
            for axis in (ALONG_X, ALONG_Y):
                cut = Cut(alignment, center, axis, self.width_um.value()) if center else None
                picture, title = self.pictures[column, axis], self.titles[column, axis]
                picture.setCut(cut, numbers if cut else [], thicknesses if cut else [])
                title.setText(self._title(alignment, cut))
                picture.setVisible(alignment is not None)
                title.setVisible(alignment is not None)
                if cut is not None:
                    self.cuts[column, axis] = cut
            self.grid.setColumnStretch(column, int(alignment is not None))
        self._applyLook()

        lost = None
        if self.name is None:
            lost = "The section this was cut from" if self.near is None else None
        elif not self.cuts and not any(self._outlinesOn(n) for n in self.sources):
            lost = f'"{self.name}"'
        if lost:
            self.problems.insert(0, f"{lost} is no longer in the series. Select a trace and choose Side view again")
        elif self.cuts and self.name is not None and not self._outlinesOn(self.near):
            self.problems.append(
                f'No trace of "{self.name}" was found on the section you started from, '
                "so the cuts go through the nearest section with one"
            )
        self.numbers = numbers
        self.from_section = near
        if numbers and self.cuts:
            self._startReading()
        else:
            self._finish()

    def _title(self, alignment, cut) -> str:
        if alignment is None:
            return ""
        own = " (this object's alignment)" if alignment == self.objectAlignment() else ""
        if cut is None:
            return f"{alignment}{own}: no section to cut through"
        x, y = cut.center
        where = f"along x, at y = {y:.2f} µm" if cut.axis == ALONG_X else f"along y, at x = {x:.2f} µm"
        return f"{alignment}{own}: cut {where}"

    def _pointOn(self, n : int):
        """The cut's place on a section, before any transform."""
        if self.name is not None:
            outlines = self._outlinesOn(n)
            return self.place if n == self.near and outlines else outlineCenter(outlines)
        if n == self.near:
            return self.place
        # the same field point the view had, in the alignment the field shows
        here = self.sources[self.near].tforms.get(self.series.alignment) if self.near in self.sources else None
        there = self.sources[n].tforms.get(self.series.alignment)
        if here is None or there is None:
            return None
        return there.map(*here.map(*self.place), inverted=True)

    def _followTrace(self, outlines : list, clicked : bool):
        """Take the cut's place from the trace the window was opened on, where
        it is now. An undo, or paging away and back, makes a section's traces
        anew, and nothing then tells which one it was: another can have its
        outline. So the place stays, no trace is followed, and if the outlines
        are not as last drawn the window asks for the trace to be selected."""
        traces, selected = [], []
        for section in self.live:
            if section.n == self.near:
                traces = list(section.contours.get(self.name, ()))
                selected = section.selected_traces
        found = [i for i, trace in enumerate(traces) if trace is self.trace]
        if not found and clicked and self._questionRead():
            found = [i for i, trace in enumerate(traces) if any(trace is t for t in selected)]
        if len(found) == 1:
            self.trace = traces[found[0]]
            self.drawn = outlines
            self.place = outlineCenter([outlines[found[0]]])
        elif outlines and not sameOutlines(outlines, self.drawn):
            self._ask(
                f'The traces of "{self.name}" on section {self.near} changed, so the cuts stay where they were. '
                "To move them, select one there and click Redraw."
            )
            return
        self._ask("")

    def _ask(self, question : str):
        """Keep a question in the status line until it is answered or no
        longer needed."""
        self.question = question
        if not question:
            self.asked_at = None

    def _questionShown(self, text : str):
        if self.question and self.question in text and self.asked_at is None:
            self.asked_at = time.monotonic()

    def _questionRead(self) -> bool:
        """Whether a click can answer the question: a selection made before it
        was on screen may be for something else, and so may the second click
        of a double click."""
        return self.asked_at is not None and (
            time.monotonic() - self.asked_at > QApplication.doubleClickInterval() / 1000
        )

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
        for i in sorted(range(len(self.numbers)), key=lambda i: abs(self.numbers[i] - self.from_section)):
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
        text = f"{self.question} {text}".strip()
        self.message = text
        self.status.setText(text)

    def _showStatus(self, text : str):
        self.status.setText(text or self.message)

    def _numberNow(self, n : int):
        """The number that the section drawn as n has now, or None if it is no
        longer in the series. Its file tells: that stays when sections are
        inserted, deleted or renumbered."""
        return self.series.sectionOfFile(self.files[n], n)

    def goToSection(self, n : int):
        """Show the section drawn as n in the field."""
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
        self.files, self.trace, self.drawn = {}, None, []
        for picture in self.pictures.values():
            picture.setCut(None, [], [])
