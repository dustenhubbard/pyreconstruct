"""The dialog for an alignment made around one object."""

import math
from bisect import bisect_right

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from PyReconstruct.modules.calc.object_steps import ObjectPath, outlineShift
from PyReconstruct.modules.gui.utils import notify

# microns: an object's own bends rarely make a larger step on one section
LEAST_STEP = 0.2


class AlignObjectDialog(QDialog):
    """Finds where an object jumps between sections, and asks which run of
    sections stays and which jumps to take out. Changes nothing itself."""

    def __init__(self, parent, read, shown : int):
        """
            Params:
                read (ReadSections): the object and the transforms, as the
                    section files have them
                shown (int): a section it is traced on. The run with it stays.
        """
        super().__init__(parent)
        self.read = read
        self.staying = shown  # a section of the run that stays
        self.chosen = {}  # (alignment, section before a step) : checked by the user or not
        obj_name = read.obj_name
        self.setWindowTitle(f"Align around {obj_name}")
        self.place = {n: i for i, n in enumerate(sorted(read.transforms))}
        self.traced = sorted(read.outlines)

        names = self._takenNames()
        self.name_box = QLineEdit(self._freeName(obj_name, names))
        self.source_box = QComboBox()
        # the new one is shown at once, so every section has to get it
        self.source_box.addItems(
            sorted(read.everywhere(), key=lambda a: (a == "no-alignment", a.lower()))
        )
        self.source_box.setCurrentText(read.series.alignment)
        self.least_box = QDoubleSpinBox()
        self.least_box.setRange(0.02, 100)
        self.least_box.setSingleStep(0.05)
        self.least_box.setSuffix(" µm")
        self.least_box.setKeyboardTracking(False)
        self.step_list = QListWidget()
        self.step_list.setToolTip(
            "Clear a step to keep it, where the object really bends.\n"
            "A step can be a real bend after a gap in the traces or where the outline\n"
            "changes, as at a branch, so it starts clear."
        )
        self.step_list.setMaximumHeight(8 * self.step_list.fontMetrics().height() + 40)
        self.stay_box = QComboBox()
        self.even_box = QCheckBox()
        self.even_box.setToolTip(
            "For an object that is off on many sections. Every section can move a little,\n"
            "and bends within about 20 sections become smaller."
        )
        self.note = QLabel()
        self.note.setWordWrap(True)

        form = QFormLayout()
        form.addRow("New alignment", self.name_box)
        form.addRow("Copy of", self.source_box)
        form.addRow("Smallest step", self.least_box)
        form.addRow("Steps to remove", self.step_list)
        form.addRow("Stay in place", self.stay_box)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.even_box)
        layout.addWidget(self.note)
        layout.addWidget(buttons)

        self.source_box.currentIndexChanged.connect(self._followObject)
        self.least_box.valueChanged.connect(self._findSteps)
        self.step_list.itemChanged.connect(self._chooseStep)
        self.stay_box.activated.connect(self._chooseRun)
        self.even_box.toggled.connect(self._sayWhatMoves)
        self._followObject()

    def _takenNames(self) -> set:
        """The alignments that some section has, in its file or here."""
        return set(self.read.series.alignmentNames()).union(*self.read.transforms.values())

    @staticmethod
    def _freeName(name : str, taken : set) -> str:
        free, i = name, 2
        while free in taken:
            free = f"{name} ({i})"
            i += 1
        return free

    # ------------------------------------------------------------------ find

    def _followObject(self, *_):
        """Read the object's path in the alignment to copy."""
        source = self.source()
        placed = []
        for n in self.traced:
            tform = self.read.transforms[n][source]
            placed.append([
                (tform.mapPointsArray(points), closed)
                for points, closed in self.read.outlines[n]
            ])
        moves = [outlineShift(a, b) for a, b in zip(placed, placed[1:])]
        self.path = ObjectPath(
            [self.place[n] for n in self.traced],
            [move for move, _ in moves],
            unsure=[i for i, (_, sure) in enumerate(moves) if not sure],
        )
        with QSignalBlocker(self.least_box):
            self.least_box.setValue(math.ceil(self.path.leastStep(LEAST_STEP) * 20 - 1e-6) / 20)
        self._findSteps()

    def _findSteps(self, *_):
        self.steps = self.path.findSteps(self.least_box.value())
        with QSignalBlocker(self.step_list):
            self.step_list.clear()
            for step in self.steps:
                text = f"{step.size:.2f} µm at section {self.traced[step.after + 1]}"
                item = QListWidgetItem(f"{text} ({step.doubt})" if step.doubt else text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                checked = self.chosen.get(self._key(step), not step.doubt)
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
                self.step_list.addItem(item)
        # wide enough to read why a step starts clear
        self.step_list.setMinimumWidth(
            self.step_list.sizeHintForColumn(0) + 2 * self.step_list.frameWidth()
            + self.step_list.verticalScrollBar().sizeHint().width()
        )
        off = self.path.unevenness(self.steps) * 1000
        self.even_box.setText(f"Also even out single sections (typically off by {off:.0f} nm)")
        self._fillRuns()

    def _key(self, step) -> tuple:
        return self.source(), self.traced[step.after]

    def _chooseStep(self, item):
        """Keep what the user chose for a step, also when the list is made
        again for another smallest step."""
        step = self.steps[self.step_list.row(item)]
        self.chosen[self._key(step)] = item.checkState() == Qt.Checked
        self._fillRuns()

    def _stepsThatAre(self, state) -> list:
        return [
            step for i, step in enumerate(self.steps) if self.step_list.item(i).checkState() == state
        ]

    def takenOut(self) -> list:
        """The steps that are checked."""
        return self._stepsThatAre(Qt.Checked)

    def _fillRuns(self, *_):
        """List the runs of sections between the checked steps."""
        starts = [0] + [step.after + 1 for step in self.takenOut()]
        ends = [start - 1 for start in starts[1:]] + [len(self.traced) - 1]
        self.runs = list(zip(starts, ends))
        self.stay_box.clear()
        for start, end in self.runs:
            first, last = self.traced[start], self.traced[end]
            self.stay_box.addItem(
                f"Section {first}" if first == last else f"Sections {first} to {last}"
            )
        self.stay_box.setCurrentIndex(
            bisect_right(starts, self.traced.index(self.staying)) - 1
        )
        self._sayWhatMoves()

    def _sayWhatMoves(self, *_):
        moving = len(self.runs) - 1
        runs = "1 run of sections" if moving == 1 else f"{moving} runs of sections"
        if self.even_box.isChecked():
            text = "Every section can move a little, also in the run that stays in place."
            if moving:
                text = f"{runs} will move. {text}"
        elif moving:
            text = f"{runs} will move, images and traces together."
        else:
            text = "No sections will move, so the new alignment starts as a copy."
        self.note.setText(text)

    def _chooseRun(self, i : int):
        self.staying = self.traced[self.runs[i][0]]

    # ---------------------------------------------------------------- answer

    def name(self) -> str:
        return self.name_box.text().strip()

    def source(self) -> str:
        return self.source_box.currentText()

    def shifts(self) -> dict:
        """How far each section of the series has to move, in microns. A
        section the object is not traced on goes with the one before it."""
        moved = self.path.shifts(
            self.takenOut(), self.runs[self.stay_box.currentIndex()], self.even_box.isChecked(),
            kept=self._stepsThatAre(Qt.Unchecked),
        )
        return {
            n: tuple(moved[max(0, bisect_right(self.traced, n) - 1)].tolist()) for n in self.place
        }

    def accept(self):
        if not self.name() or self.name() in self._takenNames():
            notify("Enter a new, nonempty alignment name.")
            return
        super().accept()
