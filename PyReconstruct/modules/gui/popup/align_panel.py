"""The part of the side view that plans an alignment around one object.

It finds where the object jumps between sections, and asks which jumps to take
out and which sections stay. It changes nothing: the side view shows the plan
as a preview (SideViewWindow.startAlign), and MainWindow.makeAlignment writes it.
"""

import math
from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from PyReconstruct.modules.calc.object_steps import CHANGE, GAP, OVER_NOISE, ObjectPath, outlineShift
from PyReconstruct.modules.datatypes.moved_alignment import onEverySection
from PyReconstruct.modules.gui.popup.armed_button import ArmedButton

# microns: an object's own bends rarely make a larger jump on one section
LEAST_JUMP = 0.2
# ObjectPath finds no jumps on fewer traced sections
LEAST_TRACED = 4
# a section that moves less than this, in microns, stays where it is for anyone
MOVES = 0.001
ROWS_SHOWN = 4
# the least height of the choices, in lines of text: More options fits in it
LINES_SHOWN = 9
MAY_BEND = {
    GAP: "may be a bend: no traces between",
    CHANGE: "may be a bend: the outline changes",
}


@dataclass
class Jump:
    """A jump as the pictures mark it."""
    section: int    # the first one after it
    size: float
    removed: bool   # or kept, as a real bend
    selected: bool


class JumpList(QTreeWidget):
    """The jumps, a row each: as high as its rows up to four, and as wide as
    their words."""

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setRootIsDecorated(False)
        self.setColumnCount(3)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.header().setStretchLastSection(True)
        self.header().setSectionResizeMode(QHeaderView.ResizeToContents)

    def fitRows(self):
        rows = min(max(1, self.topLevelItemCount()), ROWS_SHOWN)
        high = self.sizeHintForRow(0) if self.topLevelItemCount() else self.fontMetrics().height() + 4
        self.setFixedHeight(rows * high + 2 * self.frameWidth())
        # why a jump starts clear has to be read before it is checked
        wide = sum(max(0, self.sizeHintForColumn(c)) for c in range(self.columnCount()))
        if self.topLevelItemCount() > ROWS_SHOWN:
            wide += self.verticalScrollBar().sizeHint().width()
        self.setMinimumWidth(wide + 2 * self.frameWidth())


class SteadyBar(QProxyStyle):
    """A scroll bar that is seen all the time. That of macOS shows only during
    a scroll, and nothing else says that there is more."""

    def styleHint(self, hint, option=None, widget=None, returned=None):
        if hint == QStyle.SH_ScrollBar_Transient:
            return 0
        return super().styleHint(hint, option, widget, returned)


class Choices(QScrollArea):
    """As high as what is in it. With less room than that, it scrolls."""

    def __init__(self, content : QWidget):
        super().__init__()
        self.setFocusPolicy(Qt.NoFocus)  # Tab goes to what is in it
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.steady = SteadyBar()
        self.verticalScrollBar().setStyle(self.steady)
        self.setWidget(content)

    def _high(self) -> int:
        return self.widget().layout().totalHeightForWidth(self.width())

    def sizeHint(self):
        return QSize(self.minimumSizeHint().width(), self._high())

    def minimumSizeHint(self):
        wide = self.widget().minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width()
        return QSize(wide, min(self._high(), LINES_SHOWN * self.fontMetrics().height()))

    def _fit(self):
        """Set the bar by hand: one that comes with the height of the text,
        which follows the width, could come and go without end."""
        fits = self.height() >= self._high()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff if fits else Qt.ScrollBarAlwaysOn)
        self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.LayoutRequest:
            self._fit()
        return super().eventFilter(watched, event)


def _note() -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    return label


class AlignPanel(QWidget):
    """The choices for one new alignment, and how far each section moves."""

    planned = Signal()         # the shifts, or what marks them, changed
    # a jump was selected: the first section after it, and if it is another one
    visited = Signal(int, bool)
    make = Signal()
    canceled = Signal()

    def __init__(self, read, source : str, staying : int, disclosure, field):
        """
            Params:
                read (ReadSections): the object and the transforms, as the
                    section files have them
                source (str): the alignment to copy, which every section has
                staying (int): a section. The group with it stays in place.
                disclosure (type): the button that shows and hides options
                field (QWidget): gets the keyboard with a press of the mouse
        """
        super().__init__()
        self.obj_name = read.obj_name
        self.staying = staying
        # (alignment, the sections of a jump): checked by the user or not, and
        # the doubt that the list showed then
        self.chosen = {}
        self.moves = {}     # (alignment, section, next): what they were, and the object's shift
        self.picked = None  # the first section after the jump that is selected
        self.least = {}     # alignment: the smallest jump, once the user sets it
        self.opened = set()  # the alignments that opened More options
        self.working = False
        self.seen = False   # True if the pictures show the plan
        self.unseen = ""    # or why they do not, if that needs the user
        self.keys = False   # True if the button had the keyboard when it went off
        self._source = source
        self._build(disclosure, field)
        self.setData(read.outlines, read.transforms)
        with QSignalBlocker(self.name_box):
            self.name_box.setText(self._freeName())
        self._say()

    def _build(self, disclosure, field):
        title = QLabel("Jumps to remove")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.jump_list = JumpList()
        self.jump_list.setAccessibleName("Jumps to remove")
        title.setBuddy(self.jump_list)
        self.least_note = _note()
        self.jump_note = _note()
        self.jump_note.setText(
            "At a jump, the whole image shifts. At a real bend, only the object does. "
            "Clear a bend to keep it."
        )
        self.stay_label = QLabel()
        self.stay_box = QComboBox()
        self.stay_box.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.stay_label.setBuddy(self.stay_box)

        self.least_box = QDoubleSpinBox()
        self.least_box.setRange(0.02, 100)
        self.least_box.setSingleStep(0.05)
        self.least_box.setSuffix(" µm")
        self.least_box.setKeyboardTracking(False)
        self.even_box = QCheckBox("Also move single sections")
        self.off_label = _note()
        self.even_note = _note()
        self.even_note.setText(
            "Every section can move a little. Bends shorter than about 20 sections become smaller."
        )
        self.more = QWidget()
        more = QVBoxLayout(self.more)
        more.setContentsMargins(18, 0, 0, 4)
        more.setSpacing(4)
        least_label = QLabel("Smallest jump")
        least_label.setBuddy(self.least_box)
        more.addLayout(self._row(least_label, self.least_box, None))
        more.addWidget(self.off_label)
        more.addWidget(self.even_box)
        more.addWidget(self.even_note)
        self.more_button = disclosure("More options", self.more)

        name_label = QLabel("Name")
        self.name_box = QLineEdit()
        name_label.setBuddy(self.name_box)
        self.name_note = _note()
        self.what = _note()
        self.save_note = _note()
        self.save_note.setText("Save the series first to protect unsaved work.")
        self.save_note.hide()
        self.cancel_button = QPushButton("Cancel")
        self.make_button = ArmedButton("Make alignment", field, keys=True)

        content = QWidget()
        choices = QVBoxLayout(content)
        choices.setContentsMargins(0, 0, 0, 0)
        choices.setSpacing(4)
        head = self._row(title, self.least_note)
        head.setSpacing(12)
        head.setStretch(1, 1)
        choices.addLayout(head)
        for part in (self.jump_list, self.jump_note):
            choices.addWidget(part)
        choices.addLayout(self._row(self.stay_label, self.stay_box, None))
        choices.addWidget(self.more_button, 0, Qt.AlignLeft)
        choices.addWidget(self.more)
        self.choices = Choices(content)
        for box in (self.stay_box, self.least_box):
            box.setFocusPolicy(Qt.StrongFocus)
            box.installEventFilter(self)
        # once it has its height
        self.more_timer = QTimer(self)
        self.more_timer.setSingleShot(True)
        self.more_timer.setInterval(0)
        self.more_timer.timeout.connect(lambda: self.choices.ensureWidgetVisible(self.more, 0, 0))

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for part in (line, self.choices):
            layout.addWidget(part)
        layout.addLayout(self._row(name_label, self.name_box))
        for part in (self.name_note, self.what, self.save_note):
            layout.addWidget(part)
        layout.addLayout(self._row(None, self.cancel_button, self.make_button))

        self.jump_list.itemChanged.connect(self._chooseJump)
        self.jump_list.currentItemChanged.connect(self._visit)
        self.stay_box.activated.connect(lambda i: self.keep(self.groups[i][0]))
        self.least_box.valueChanged.connect(self._chooseLeast)
        self.even_box.toggled.connect(self._plan)
        self.more_button.toggled.connect(self.showMore)
        self.name_box.textChanged.connect(self._rename)
        self.make_button.clicked.connect(lambda: self.make.emit())
        self.cancel_button.clicked.connect(self.canceled)

    def showMore(self, *_):
        """Bring More options into view, if they are open."""
        if self.more_button.isChecked():
            self.more_timer.start()

    def eventFilter(self, watched, event):
        # the wheel scrolls the choices, and changes none by the way
        if event.type() == QEvent.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _row(*parts):
        """Widgets in a line, with room at each None."""
        row = QHBoxLayout()
        row.setSpacing(6)
        for part in parts:
            if part is None:
                row.addStretch()
            else:
                row.addWidget(part)
        return row

    # ---------------------------------------------------------- the sections

    def setData(self, outlines : dict, transforms : dict):
        """Take what the series has now, and find the jumps again. The choices
        stay.

            Params:
                outlines (dict): section number : the object's outlines there,
                    of the sections it is traced on
                transforms (dict): section number : its transforms by name
        """
        self.outlines = outlines
        self.transforms = transforms
        self.sections = sorted(transforms)
        self.place = {n: i for i, n in enumerate(self.sections)}
        self.traced = sorted(outlines)
        if self._source not in self.everywhere():
            self._source = "default" if "default" in self.everywhere() else "no-alignment"
        self._followObject()

    def renumber(self, now : dict):
        """Take the choices along when sections get other numbers.

            Params:
                now (dict): the number that each section had : the one it has
        """
        self.chosen = {
            (a, now[n], now[m]): choice for (a, n, m), choice in self.chosen.items() if n in now and m in now
        }
        self.staying = now.get(self.staying, self.staying)
        self.picked = now.get(self.picked)
        self.moves = {}

    def everywhere(self) -> set:
        """The alignments that can be copied (onEverySection)."""
        return onEverySection(self.transforms)

    def takenNames(self) -> set:
        """The alignments that some section has."""
        return set().union(*self.transforms.values())

    def _freeName(self) -> str:
        taken = self.takenNames()
        free, i = self.obj_name, 2
        while free in taken:
            free = f"{self.obj_name} ({i})"
            i += 1
        return free

    def source(self) -> str:
        """The alignment to copy."""
        return self._source

    def setSource(self, name : str):
        if name != self._source:
            self._source = name
            self._followObject()

    def name(self) -> str:
        return self.name_box.text().strip()

    # -------------------------------------------------------------- the jumps

    def _move(self, a : int, b : int) -> tuple:
        """The object's shift between two sections (outlineShift), worked out
        again only when one of them changed."""
        held = [(self.transforms[n][self._source].getList(), self.outlines[n]) for n in (a, b)]
        known = self.moves.get((self._source, a, b))
        if known is None or any(
            t != t0 or outlines is not outlines0 for (t, outlines), (t0, outlines0) in zip(held, known[0])
        ):
            placed = [
                [(self.transforms[n][self._source].mapPointsArray(p), closed) for p, closed in self.outlines[n]]
                for n in (a, b)
            ]
            known = self.moves[self._source, a, b] = held, outlineShift(*placed)
        return known[1]

    def _followObject(self):
        """Read the object's path in the alignment to copy."""
        self.path = None
        if self.traced:
            moves = [self._move(a, b) for a, b in zip(self.traced, self.traced[1:])]
            self.path = ObjectPath(
                [self.place[n] for n in self.traced],
                [move for move, _ in moves],
                unsure=[i for i, (_, sure) in enumerate(moves) if not sure],
            )
        least = self.least.get(self._source)
        if least is None and self.path is not None:
            least = math.ceil(self.path.leastStep(LEAST_JUMP) * 20 - 1e-6) / 20
        if least is not None:
            with QSignalBlocker(self.least_box):
                self.least_box.setValue(least)
        self._findJumps()
        # opened once, and only when what it says there is a reason: beside the
        # jumps, single sections are off by enough to pass for one
        if (
            len(self.traced) >= LEAST_TRACED and self.off * OVER_NOISE > LEAST_JUMP
            and self._source not in self.opened
        ):
            self.opened.add(self._source)
            self.more_button.setChecked(True)

    def _chooseLeast(self, value : float):
        self.least[self._source] = value
        self._findJumps()

    def _findJumps(self):
        self.steps = self.path.findSteps(self.least_box.value()) if self.path is not None else []
        with QSignalBlocker(self.jump_list):
            self.jump_list.clear()
            for step in self.steps:
                item = QTreeWidgetItem([
                    f"Sections {self.traced[step.after]} → {self.traced[step.after + 1]}",
                    f"{step.size:.2f} µm",
                    MAY_BEND.get(step.doubt) or self._direction(step),
                ])
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                item.setCheckState(0, Qt.Checked if self._isRemoved(step) else Qt.Unchecked)
                self.jump_list.addTopLevelItem(item)
                if self.traced[step.after + 1] == self.picked:
                    self.jump_list.setCurrentItem(item)
        self.jump_list.fitRows()
        self.off = self.path.unevenness(self.steps) if self.path is not None else 0
        self.off_label.setText(f"Single sections are off by about {self.off * 1000:.0f} nm.")
        self._plan()

    @staticmethod
    def _direction(step) -> str:
        """Which way it goes, as the two cuts are named."""
        names = ("left–right", "up–down")
        return " and ".join(n for n, part in zip(names, step.shift) if abs(part) * 3 >= step.size)

    def _key(self, step) -> tuple:
        return self._source, self.traced[step.after], self.traced[step.after + 1]

    def _isRemoved(self, step) -> bool:
        """True unless the user cleared the jump, or it may be a bend and they
        did not check it while the list said so, for the same reason."""
        checked, doubt = self.chosen.get(self._key(step), (True, ""))
        return checked and step.doubt in ("", doubt)

    def _chooseJump(self, item, column=0):
        """Keep what the user chose for a jump, also when the list is made
        again for another smallest jump."""
        step = self.steps[self.jump_list.indexOfTopLevelItem(item)]
        self.chosen[self._key(step)] = item.checkState(0) == Qt.Checked, step.doubt
        self._plan()

    def _visit(self, item, before=None):
        if item is not None:
            self.picked = self.selected()
            # a click on another column of the same jump comes here as well
            self.visited.emit(self.selected(), item is not before)
            self.planned.emit()

    def selectedAxis(self):
        """The way the selected jump goes most: 0 along x, 1 along y, or None
        if none is selected."""
        item = self.jump_list.currentItem()
        if item is None:
            return None
        x, y = self.steps[self.jump_list.indexOfTopLevelItem(item)].shift
        return int(abs(y) > abs(x))

    def selected(self):
        """The first section after the jump that is selected, or None."""
        item = self.jump_list.currentItem()
        return int(item.text(0).split()[-1]) if item is not None else None

    def markOutside(self, sections):
        """Say of each jump whether the pictures show it.

            Params:
                sections (iterable): the sections in the pictures
        """
        with QSignalBlocker(self.jump_list):
            for i, step in enumerate(self.steps):
                text = MAY_BEND.get(step.doubt) or self._direction(step)
                if self.traced[step.after + 1] not in sections:
                    text += ", not in the picture"
                self.jump_list.topLevelItem(i).setText(2, text)
                self.jump_list.topLevelItem(i).setToolTip(2, text)

    def _stepsThatAre(self, state) -> list:
        return [
            step for i, step in enumerate(self.steps)
            if self.jump_list.topLevelItem(i).checkState(0) == state
        ]

    def jumps(self) -> list:
        """The jumps, for the pictures."""
        removed = self._stepsThatAre(Qt.Checked)
        selected = self.selected()
        found = []
        for step in self.steps:
            n = self.traced[step.after + 1]
            found.append(Jump(n, step.size, step in removed, n == selected))
        return found

    # --------------------------------------------------------------- the plan

    def _plan(self, *_):
        """Make the groups of sections between the jumps to remove, and work
        out how far each moves. A section without the object goes with the
        group before it, or with the first."""
        self.make_button.drop()
        removed = self._stepsThatAre(Qt.Checked)
        starts = [0] + [step.after + 1 for step in removed]  # as places in self.traced
        firsts = [self.sections[0]] + [self.traced[i] for i in starts[1:]]
        lasts = [self.sections[self.place[n] - 1] for n in firsts[1:]] + [self.sections[-1]]
        self.groups = list(zip(firsts, lasts))
        kept = self.group(self.staying)
        even = self.even_box.isChecked()
        with QSignalBlocker(self.stay_box):
            self.stay_box.clear()
            for first, last in self.groups:
                self.stay_box.addItem(self.called(first, last))
            self.stay_box.setCurrentIndex(kept)
        self.stay_label.setText(f"Keep {self.stays()}")
        self.stay_box.setToolTip(
            ("These sections stay in place on average. Each can move a little." if even
             else "These sections do not move.") + " You can also click their numbers beside the pictures."
        )
        self.moved = {n: (0.0, 0.0) for n in self.sections}
        if self.path is not None and (removed or (even and len(self.traced) >= LEAST_TRACED)):
            ends = [start - 1 for start in starts[1:]] + [len(self.traced) - 1]
            shifts = self.path.shifts(
                removed, (starts[kept], ends[kept]), even, kept=self._stepsThatAre(Qt.Unchecked),
            )
            self.moved = {
                n: tuple(shifts[max(0, bisect_right(self.traced, n) - 1)].tolist()) for n in self.sections
            }
        self._say()
        self.planned.emit()

    @staticmethod
    def called(first : int, last : int) -> str:
        return f"Section {first}" if first == last else f"Sections {first} to {last}"

    def group(self, n : int) -> int:
        """The group a section is in, by its place in the list."""
        return max(0, bisect_right([first for first, _ in self.groups], n) - 1)

    def kept(self) -> tuple:
        """The first and the last section of the group that stays."""
        return self.groups[self.stay_box.currentIndex()]

    def stays(self) -> str:
        """How the group that is kept stays."""
        return "in place on average" if self.even_box.isChecked() else "in place"

    def keep(self, n : int):
        """Keep the group with this section in place."""
        self.staying = n
        self._plan()

    def shifts(self) -> dict:
        """How far each section of the series has to move, in microns."""
        return self.moved

    def moving(self) -> int:
        """How many sections move."""
        return sum(math.hypot(*shift) >= MOVES for shift in self.moved.values())

    def _rename(self, *_):
        self.make_button.drop()
        self._say()

    # --------------------------------------------------------------- the words

    def setUnsaved(self, unsaved : bool):
        self.save_note.setVisible(unsaved)

    def setWorking(self, working : bool):
        """Hold the choices while the alignment is made."""
        if working:
            self.keys = self.make_button.hasFocus()
        self.working = working
        self.setEnabled(not working)
        if self.keys and not working:
            self.takeKeys(self.make_button if self.make_button.isEnabled() else self)

    def setSeen(self, seen : bool, why=""):
        """Note if the pictures show the plan: it is not made before.

            Params:
                seen (bool): True if they do
                why (str): what is wrong and what to do, if the user has to
                    do something before they can
        """
        if (seen, why) != (self.seen, self.unseen):
            self.seen, self.unseen = seen, why
            self._say()

    def takeKeys(self, part):
        """Give a part of the panel the keyboard, also after a progress window,
        which leaves no window active."""
        self.window().activateWindow()
        part.setFocus()

    def _say(self, *_):
        """Say what the button will do, or why it is off."""
        name = self.name()
        if not name:
            problem = "Enter a name."
        elif name in self.takenNames():
            problem = f'An alignment named "{name}" is in the series.'
        else:
            problem = ""
        self.name_note.setText(problem)
        self.name_note.setVisible(bool(problem))
        moving, traced = self.moving(), len(self.traced)
        # what it is raised to hides jumps that are larger than most bends
        least = self.least_box.value()
        self.least_note.setText(
            f"Jumps under {least:.2f} µm are not listed." if traced >= LEAST_TRACED else
            f"Smallest jump: {least:.2f} µm."
        )
        self.least_note.setVisible(least > LEAST_JUMP)
        self.jump_note.setVisible(bool(self.steps))
        self.jump_list.setVisible(bool(self.steps))
        if traced < LEAST_TRACED:
            sections = "1 section" if traced == 1 else f"{traced} sections"
            text = f"{self.obj_name} is traced on {sections}. PyReconstruct needs {LEAST_TRACED} or more to find jumps."
        elif self.unseen:
            text = self.unseen
        elif moving:
            text = (
                f"{moving} of {len(self.sections)} sections will move, images and traces together. "
                f'"{self._source}" does not change.'
            )
        elif not self.steps:
            text = (
                f'No jumps of {self.least_box.value():.2f} µm or more in "{self._source}". '
                "Under More options, try a smaller jump, or move single sections."
            )
        else:
            text = "Nothing would move. Check a jump to remove it."
        self.what.setText(text)
        on = bool(moving) and not problem and self.seen
        if not on and self.make_button.hasFocus():
            self.keys = True
            self.setFocus()  # not the next button, for a second press of Space
        self.make_button.setEnabled(on)
        self.make_button.setToolTip("" if self.seen or self.unseen else "Wait until the preview is read.")
        # also while a notice has the keyboard, which comes back to it then
        if on and self.keys and self.window().focusWidget() is self:
            self.make_button.setFocus()
