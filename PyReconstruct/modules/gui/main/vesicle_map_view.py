"""The vesicle map over the field: choose one, show it, hide it."""

import os
from collections import Counter

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPainter

from PyReconstruct.modules.backend.autoseg.vesicle_map import MapRefused, VesicleMap
from PyReconstruct.modules.constants.settings_domain import user_action
from PyReconstruct.modules.datatypes.section_map import fileNumber
from PyReconstruct.modules.gui.dialog import FileDialog
from PyReconstruct.modules.gui.utils import notify

REDRAW_MS = 50  # blocks that come within this share one redraw
REPLACED = "No color: PyReconstruct cannot match section {} to the map."

NO_IMAGE = ("", "no-image")  # the image name of a section without one (Section list > Insert section)


class VesicleMapView(QObject):
    """The map chosen for the open series, if any, and whether it shows.

    A series opens on the plain image. The first M opens the map that this person
    chose last for the series code, if its files are the same (Series.rememberVesicleMap).
    """

    arrived = Signal()  # from a reading thread

    def __init__(self, field, hint):
        """`hint` is the label in the field (FieldWidget) for the map's state."""
        super().__init__(field)
        self.field = field
        self.hint = hint
        self.map = None
        self.shown = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._redraw)
        self.arrived.connect(self._redrawSoon, Qt.QueuedConnection)

    def clear(self):
        """Forget the map (another series opens)."""
        self.hide()
        self.map = None

    def hide(self):
        """Stop showing the map, from the next redraw."""
        self.shown = False
        self.timer.stop()
        if self.map:
            self.map.stop()

    def choose(self):
        """Ask for a map and show it. One that is refused changes nothing."""
        fp = FileDialog.get(
            "file", self.field.mainwindow, "Choose a vesicle map",
            filter="Vesicle map or its place file (*.zip *.place.json)",
        )
        # macOS leaves the window inactive after its file window: M did nothing
        self.field.mainwindow.activateWindow()
        if not fp:
            return
        series = self.field.series
        images = {n: self._image(n) for n in series.sections}
        try:
            self._open(fp, images)
        except MapRefused as e:
            notify(f"This vesicle map cannot be shown.\n\n{e}")
            return
        self.shown = True
        self.field.generateView(generate_image=False, generate_traces=False)
        # a saved series opens with new file numbers: only an image name that no
        # other section has still tells then which section it was
        names = Counter(src for _, src, *_ in images.values())
        with user_action():
            series.rememberVesicleMap(
                self.map.fp, self.map.stamp,
                {n: (src, mag) for n, (_, src, mag, _) in images.items() if names[src] == 1 and src not in NO_IMAGE},
            )

    def _open(self, fp, images, stamp=None):
        """Put the map at fp in place of the one before, or raise MapRefused."""
        chosen = VesicleMap(fp, self.arrived.emit)
        if stamp not in (None, chosen.stamp):
            raise MapRefused("The map or its place file changed after you chose it.")
        self.clear()
        self.map, self.images, self.replaced = chosen, images, False

    def _reopen(self):
        """Open the map of an earlier session, or say how to choose one."""
        series, problem = self.field.series, "No vesicle map is open."
        if kept := series.rememberedVesicleMap():
            fp, stamp, images = kept
            try:
                self._open(fp, {n: (fileNumber(series.sections.get(n, "")), *image) for n, image in images.items()}, stamp)
                return True
            except MapRefused as e:
                away = "PyReconstruct cannot reach it. Connect its drive, or check the folder permissions."
                why = away if isinstance(e.__cause__, OSError) else e
                problem = f"The vesicle map cannot be shown:\n{fp}\n\n{why}"
        notify(f"{problem}\n\nTo open one, select View > Vesicle map > Choose map...")
        return False

    def toggle(self):
        """Show or hide the map."""
        if self.map is None and not self._reopen():
            self.field.mainwindow.checkActions()  # the menu row ticked itself
            return
        was_shown = self.shown
        self.hide()
        self.shown = not was_shown
        self.field.generateView(generate_image=False, generate_traces=False)

    def _image(self, n):
        """What the color on section n is for. The file number stays when the section's changes."""
        field, series = self.field, self.field.series
        # the field's own section first: its row can be older, or away while the list refreshes
        held = [vars(s) for s in (field.section, field.b_section) if s and s.n == n]
        row = held[0] if held else series.data["sections"].get(n, {})
        return fileNumber(series.sections.get(n, "")), row.get("src"), row.get("mag"), os.path.abspath(series.src_dir)

    def paint(self, view):
        """Draw the map on the field's new picture."""
        if not self.shown:
            return
        field, n = self.field, self.field.section.n
        self.replaced = self.map.place.slice_index(n) is not None and self.images.get(n) != self._image(n)
        image = None if self.replaced else self.map.draw(n, field.pixmap_dim, field.series.window)
        if image:
            painter = QPainter(view)
            painter.drawImage(0, 0, image)
            painter.end()

    def updateHint(self):
        """Say that the map is on, and what the last draw could not show."""
        if not self.shown:
            self.hint.hide()
            return
        act = self.field.mainwindow.vesiclemap_act
        key = act.shortcut().toString(QKeySequence.NativeText)
        lines = [f"Vesicle map of {self.map.series_name}." + (f" Press {key} to hide it." if key else "")]
        section = self.field.section
        lines += [REPLACED.format(section.n)] if self.replaced else [*self.map.notes, self.map.alignmentNotice(section)]
        focus = self.field.focus_hint
        top = 10 if focus.isHidden() else focus.y() + focus.height() + 5
        self.field.placeHint(self.hint, "\n".join(filter(None, lines)), top)

    def _redrawSoon(self):
        if self.shown and not self.timer.isActive():
            self.timer.start(REDRAW_MS)

    def _redraw(self):
        field = self.field
        if field.is_panzooming or field.is_gesturing or field.view_stale or field.series.sectionPassRunning():
            # the field shows a moved picture, or its own draw comes soon (an undo draws the image last)
            self._redrawSoon()
        elif self.shown:
            field.generateView(generate_image=False, generate_traces=False)
