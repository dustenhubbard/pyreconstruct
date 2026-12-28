from PyReconstruct.modules.constants.settings_domain import user_action
import os
import re
import math

from PySide6.QtWidgets import QWidget, QSlider
from PySide6.QtGui import QIcon, QPixmap, QFont, QFontMetrics
from PySide6.QtCore import QSize, Qt, QSettings, QRectF
from PyReconstruct.modules.constants.settings_domain import settings_for

# Palette-visibility preferences are global (a UI choice, not per-series) and
# persist across launches. Map each in-memory flag to its QSettings key.
PALETTE_VIS_KEYS = {
    "palette_hidden": "palette/trace_hidden",
    "inc_hidden":     "palette/inc_hidden",
    "bc_hidden":      "palette/bc_hidden",
    "sb_hidden":      "palette/sb_hidden",
}


def _visibility_settings():
    """The store the visibility flags live in (shared between the two apps)."""
    return settings_for(*PALETTE_VIS_KEYS.values())


def load_palette_visibility(settings : QSettings) -> dict:
    """Read the persisted palette-visibility flags (default: all shown)."""
    return {
        attr: settings.value(key, False, type=bool)
        for attr, key in PALETTE_VIS_KEYS.items()
    }


def save_palette_visibility(settings : QSettings, state : dict) -> None:
    """Persist the palette-visibility flags."""
    for attr, key in PALETTE_VIS_KEYS.items():
        if attr in state:
            settings.setValue(key, bool(state[attr]))


# Each moveable palette group stores its position as a fraction (0..1) of the
# field bounds. Like the visibility flags, positions are a global UI choice and
# persist across launches -- one ``palette/<group>_<axis>`` key per group.
PALETTE_POS_GROUPS = ("mode", "trace", "inc", "bc", "sb")

# Where each group sits until the user drags it (x, y fractions).
DEFAULT_POSITIONS = {
    "mode":  (0.99, 0.01),
    "trace": (0.51, 0.99),
    "inc":   (0.99, 0.99),
    "bc":    (0.99, 0.8),
    "sb":    (0.01, 0.99),
}

# The narrowest the trace palette's name label is cut to, in pixels. The
# label shows the whole name where the layout has room for it; where it has
# not, the middle of the name is cut out, down to this width, so the end and
# its number stay in view. The tool tip always shows the whole name. The field's
# minimum size (MousePalette.__init__) was measured with a label this wide,
# so no name can make the palette need more room than that.
LABEL_MIN_WIDTH = 130


def set_default_positions(palette) -> None:
    """Put every group of `palette` at its default spot."""
    for group, (x, y) in DEFAULT_POSITIONS.items():
        setattr(palette, f"{group}_x", x)
        setattr(palette, f"{group}_y", y)


def _palette_pos_key(group : str, axis : str) -> str:
    return f"palette/{group}_{axis}"


PALETTE_POS_KEYS = tuple(
    _palette_pos_key(group, axis)
    for group in PALETTE_POS_GROUPS for axis in ("x", "y")
)


def _position_settings():
    """The store the palette positions live in (shared between the two apps)."""
    return settings_for(*PALETTE_POS_KEYS)


def load_palette_positions(settings : QSettings) -> dict:
    """Read persisted palette positions as ``{"<group>_<axis>": float}``.

    Absent (or unreadable) groups/axes are omitted so the caller keeps its code
    defaults rather than being forced to a stored value.
    """
    positions = {}
    for group in PALETTE_POS_GROUPS:
        for axis in ("x", "y"):
            raw = settings.value(_palette_pos_key(group, axis), None)
            if raw is None:
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(val):
                continue  # a corrupt nan/inf would break placement on the next resize
            positions[f"{group}_{axis}"] = val
    return positions


def save_palette_positions(settings : QSettings, positions : dict) -> None:
    """Persist palette positions (coerced to float) under ``palette/<group>_<axis>``."""
    for group in PALETTE_POS_GROUPS:
        for axis in ("x", "y"):
            name = f"{group}_{axis}"
            if name in positions:
                settings.setValue(_palette_pos_key(group, axis), float(positions[name]))


def clear_palette_positions(settings : QSettings) -> None:
    """Forget any persisted palette positions, so a reset stays the default."""
    for group in PALETTE_POS_GROUPS:
        for axis in ("x", "y"):
            settings.remove(_palette_pos_key(group, axis))


from .buttons import PaletteButton, ModeButton, MoveableButton
from .scale_bar import ScaleBar, drawableLengths, formatLength, pinnedLength
from .outlined_label import OutlinedLabel
from .help import palette_help
from .default_rows import shownButtonCount
from . import line_icons

from PyReconstruct.modules.constants import build_flavor
from PyReconstruct.modules.constants.roi_mode import roi_mode_enabled
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes.trace import copyObjDefaults
from PyReconstruct.modules.datatypes.default_settings import pinnedLengthFor
from PyReconstruct.modules.constants import (
    locations as loc
)
from PyReconstruct.modules.gui.dialog import TracePaletteDialog, QuickDialog
from PyReconstruct.modules.gui.dialog.scale_bar_settings import ScaleBarSettingsDialog
from PyReconstruct.modules.gui.dialog.chosen_options import ChosenOptions
from PyReconstruct.modules.gui.popup import TextWidget
from PyReconstruct.modules.gui.utils import notify
from PyReconstruct.modules.gui.utils.fonts import uiFamily, uiFont


def fitPaletteGrid(count, columns, size, gap, width, height):
    """Keep the preferred columns when they fit, then wrap or reduce the size."""
    count = max(1, count)
    preferred = max(1, min(columns, count))
    for fitted_size in range(size, 0, -1):
        max_cols = max(1, (width + gap) // (fitted_size + gap))
        max_rows = max(1, (height + gap) // (fitted_size + gap))
        cols = max(min(preferred, max_cols), math.ceil(count / max_rows))
        if cols <= max_cols:
            return cols, math.ceil(count / cols), fitted_size
    return count, 1, 1


def boxSpots(x, y, w, h, obstacles, area, gap):
    """Top-left corners to try for a w by h box: (x, y), beside each
    obstacle, and their mixes, each kept inside area, without repeats."""
    xs, ys = [x], [y]
    for rect in obstacles:
        xs += [rect.left() - gap - w, rect.right() + gap]
        ys += [rect.top() - gap - h, rect.bottom() + gap]
    left, top = area.left(), area.top()
    right, bottom = area.right() - w, area.bottom() - h
    xs = list(dict.fromkeys(max(left, min(cx, right)) for cx in xs))
    ys = list(dict.fromkeys(max(top, min(cy, bottom)) for cy in ys))
    return [(cx, cy) for cx in xs for cy in ys]


def nearestClearSpot(x, y, w, h, obstacles, area, gap):
    """The spot nearest (x, y) where the box stays gap clear of every
    obstacle, or None: of the spots boxSpots lists, the first one at the
    shortest distance. A box that only touches the gap's edge is clear:
    the half pixel absorbs rounding in the fractional positions.

    A layout can ask for hundreds of spots, so the obstacles' edges are read
    from Qt once, and a spot no nearer than the best so far is not checked."""
    reach = gap - 0.5
    left, top, right, bottom = area.getCoords()
    right, bottom = right - w, bottom - h
    xs, ys, rects = [x], [y], []
    for rect in obstacles:
        x1, y1, x2, y2 = rect.getCoords()
        xs += (x1 - gap - w, x2 + gap)
        ys += (y1 - gap - h, y2 + gap)
        rects.append((x1 - reach - w, y1 - reach - h, x2 + reach, y2 + reach))
    ys = [(cy, (cy - y)**2) for cy in dict.fromkeys(max(top, min(cy, bottom)) for cy in ys)]
    best, nearest = None, math.inf
    for cx in dict.fromkeys(max(left, min(cx, right)) for cx in xs):
        across = (cx - x)**2
        if across >= nearest:
            continue
        # only the obstacles this column runs into can block a spot in it
        blocked = [(y1, y2) for x1, y1, x2, y2 in rects if x1 < cx < x2]
        for cy, down in ys:
            if across + down < nearest:
                for y1, y2 in blocked:
                    if y1 < cy < y2:
                        break
                else:
                    best, nearest = (cx, cy), across + down
    return best


def clearSpot(x, y, w, h, obstacles, area):
    """The spot nearest (x, y) clear of every obstacle, 10 px apart if
    there is room and touching if not; None if there is no such spot."""
    for gap in (10, 0):
        spot = nearestClearSpot(x, y, w, h, obstacles, area, gap)
        if spot is not None:
            return spot
    return None


def leastCoveringSpot(x, y, w, h, obstacles, area):
    """With no clear spot, the one that covers the least of the obstacles."""
    def covered(p):
        box = QRectF(p[0], p[1], w, h)
        return sum(box.intersected(rect).width() * box.intersected(rect).height()
                   for rect in obstacles)
    return min(boxSpots(x, y, w, h, obstacles, area, 0),
               key=lambda p: (covered(p), (p[0] - x)**2 + (p[1] - y)**2))


def largestFit(low, high, fit):
    """The largest size in low..high for which fit(size) is not None, with
    that result, or None. A smaller box fits where a larger one does, so
    after trying high, then low, the rest is a binary search."""
    if low > high:
        return None
    found = fit(high)
    if found is not None:
        return high, found
    found = fit(low)
    if found is None:
        return None
    best = low, found
    low, high = low + 1, high - 1
    while low <= high:
        size = (low + high + 1) // 2
        found = fit(size)
        if found is None:
            high = size - 1
        else:
            best, low = (size, found), size + 1
    return best


def labelAbove(fraction):
    """True if the trace label goes above the buttons: a group saved in
    the lower half of the field has its label on top."""
    return fraction[1] > 0.5


def spanOf(area, left, right, top, bottom):
    """The (x1, x2, y1, y2) a saved fraction maps onto: area less the
    group's reach on each side of its anchor."""
    return (area.left() + left, area.right() - right,
            area.top() + top, area.bottom() - bottom)


class MousePalette():

    def __init__(self, mainwindow : QWidget):
        """Create the mouse dock widget object.
        
            Params:
                palette_traces (list): list of traces to include on palette
                selected_trace (Trace): the trace that is selected on the palette
                mainwindow (MainWindow): the parent main window of the dock
        """
        self.mainwindow = mainwindow
        self.series = self.mainwindow.series
        self.series : Series

        # The smallest field where every palette control can still be
        # clicked, for every trace row length, tool column count and saved
        # spot, with a name label cut to LABEL_MIN_WIDTH: found by sweeping
        # window sizes, then rounded up a little for font differences
        # between platforms. In a smaller field some controls would have to
        # cover others. Set on the field rather than the window, so the
        # window's minimum follows from it with each platform's own menu bar
        # and status bar added on top.
        mainwindow.field.setMinimumSize(320, 340)

        self.mblen = 40  # mode button size
        self.pblen = 40  # palette button size
        self.ibw = 90  # inc button width
        self.ibh = 35  # inc button height
        self.bcsize = 30  # brightness/contrast button size
        self.trace_palette_per_row = self.series.getOption("trace_palette_per_row")
        self.tool_palette_cols = self.series.getOption("tool_palette_cols")
        traces = self.shownTraces(self.series.palette_traces[self.series.palette_index[0]])
        self.palette_button_count = len(traces)

        self.is_dragging = False

        # Moveable palette-group positions (fractions 0..1 of the field bounds).
        # Set every default first, then override with any persisted positions, so
        # each group renders in its saved spot. Saved on drag end (MoveableButton)
        # and cleared by resetPos().
        set_default_positions(self)
        self.loadPositionState()

        # create mode buttons; macOS Dev builds draw them as line icons
        self.line_icons = line_icons.wanted()
        self.mode_buttons = {}
        self.createModeButton("Pointer", 0)
        self.createModeButton("Pan/Zoom", 1)
        self.createModeButton("Knife", 2)
        self.createModeButton("Scissors", 3)
        self.createModeButton("Closed Trace", 4)
        self.createModeButton("Open Trace", 5)
        self.createModeButton("Stamp", 6)
        self.createModeButton("Grid", 7)
        self.createModeButton("Flag", 8)
        self.createModeButton("Host", 9)
        self.createModeButton("Ztool", 10)
        # held: shown only with PYRECON_ROI_MODE=1 (constants/roi_mode.py)
        if roi_mode_enabled():
            self.createModeButton("ROI mode", 11)
        # Placed only now, once every button exists, the z-trace tool's
        # included. The column's bounds shrink by one button height per
        # button already made (getBounds), so placing
        # each one as it was created gave every button a different origin:
        # with the column dragged down from its default the buttons piled up
        # at half spacing until the next resize, a squished tool bar at
        # startup.
        self.placeModeButtons()
        if self.line_icons:
            self.tintModeIcons()
            line_icons.Retinter(self.mode_buttons["Pointer"][0], self.tintModeIcons)

        # create palette buttons; a Dev build leaves off trailing rows that
        # copy the standard buttons (default_rows), and the series keeps them
        self.palette_buttons = [None] * len(traces)
        for i, trace in enumerate(traces):  # create all the palette buttons
            self.createPaletteButton(trace, i)
        self.palette_buttons[self.selectedPos()].setChecked(True)

        # create palette increments
        self.createPaletteSideButtons()
        
        self.selected_mode = "pointer"

        # create label
        self.label = OutlinedLabel(self.mainwindow)
        font = self.label.font()
        font.setFamily(uiFamily())
        font.setWeight(uiFont().weight())
        font.setPointSize(16)
        self.label.setFont(font)
        self.updateLabel()
        self.label.show()

        # create increment buttons
        self.createIncrementButtons()

        # create brightness/contrast buttons
        self.createBCButtons()

        # restore persisted palette-visibility preferences (global, across launches)
        self.loadVisibilityState()

        self.help_widget = None

        # True while a length you typed has no room and its bar is hidden
        # (fitTypedLength); never stored
        self.sb_no_room = False
        # True while an automatic bar's whole label has no room and the bar
        # is hidden (fitAutoLabel); never stored
        self.sb_label_too_wide = False

        # create scale palette
        self.createSB()

        # apply the restored visibility now that every palette widget exists
        self.applyVisibilityState()
        self.installHideMenus()
        self.resize()
    
    def placeModeButtons(self):
        """Place every mode button; the bounds depend on the full count."""
        for button, mode, pos in self.mode_buttons.values():
            self.placeModeButton(button, pos)

    def placeModeButton(self, button, pos : int):
        """Place the mode button in the main window.
        
            Params:
                button (ModeButton): the button to place
                pos (int): the position of the button
        """
        x, y = self.getButtonCoords("mode")
        cols, _, size = self.modeGrid()
        row, col = divmod(pos, cols)
        button.setGeometry(x + (size + 10) * col, y + (size + 10) * row, size, size)
    
    def createModeButton(self, name : str, pos : int):
        """Creates a new mouse mode button.
        
            Params:
                name (str): the name of the button (and PNG file)
                pos (int): the position of the button
        """
        b = ModeButton(self.mainwindow, self)
        mouse_mode = pos

        # filter name to get filename
        stripped_name = name
        characters_to_remove = (" ", "/")
        for c in characters_to_remove:
            stripped_name = stripped_name.replace(c, "")
        stripped_name = stripped_name.lower()
        # open the icon file
        icon_fp = os.path.join(loc.img_dir, stripped_name + ".png")
        pixmap = QPixmap(icon_fp)

        # format the button
        b.setIcon(QIcon(pixmap))
        b.setIconSize(QSize(self.mblen, self.mblen))
        # b.setText(name)
        b.setToolTip(f"{name}")

        b.setCheckable(True)
        if pos == 0:  # make the first button selected by default
            b.setChecked(True)
        b.clicked.connect(lambda : self.activateModeButton(name))
        # dictionary -- name : (button object, mouse mode, position)
        self.mode_buttons[name] = (b, mouse_mode, pos)

        # manually enter dialog function for pointer and grid
        if name == "Pointer":
            b.setRightClickEvent(self.mainwindow.modifyPointer)
        elif name == "Closed Trace" or name == "Open Trace":
            b.setRightClickEvent(self.mainwindow.changeTraceMode)
        elif name == "Grid":
            b.setRightClickEvent(self.mainwindow.modifyGrid)
        elif name == "Flag":
            b.setRightClickEvent(self.modifyFlag)
            # manually set the flag text and color
            self.setFlag()
        elif name == "Knife":
            b.setRightClickEvent(self.mainwindow.modifyKnife)
        elif name == "Host":
            f = b.font()
            f.setPointSize(25)
            b.setFont(f)
            b.setText("⎋")
        elif name == "ROI mode":
            # right-click sets the tool's options: drag or set size, the
            # width and height, and the point a click places
            b.setRightClickEvent(lambda: self.mainwindow.field.setRoiBoxOptions())
            f = b.font()
            f.setBold(True)
            b.setFont(f)
            b.setText("ROI")

        b.show()
    
    def placePaletteButton(self, button : PaletteButton, pos : int):
        """Place the palette button in the main window.
        
            Params:
                button (PaletteButton): the palette button to move
                pos (int): its position
        """
        x, y = self.getButtonCoords("trace")
        cols, rows, size = self.traceGrid()
        row, col = divmod(pos, cols)
        width, height = self.traceGridSize(cols, rows, size)
        x += -(width // 2) + col * size + (2 if col >= (cols + 1) // 2 else 0)
        y += -(height // 2) + row * size + (2 if row else 0)
        button.setGeometry(x, y, size, size)
    
    def placePaletteSideButtons(self):
        x, y = self.getButtonCoords("trace")

        up, down, all, ind, opts, help = tuple(self.palette_side_buttons)

        width, height = self.traceGridSize(*self.traceGrid())
        x1 = x + width // 2 + 2
        y1 = y - height // 2 + 1
        up.setGeometry(x1, y1, self.pblen // 2, self.pblen // 2)

        x2 = x1 + self.pblen // 2 + 1
        all.setGeometry(x2, y1, self.pblen // 2, self.pblen // 2)

        y1 += self.pblen // 2
        down.setGeometry(x1, y1, self.pblen // 2, self.pblen // 2)

        ind.setGeometry(x2, y1, self.pblen // 2, self.pblen // 2)

        y1 += self.pblen // 2 + 1
        opts.setGeometry(x1, y1, self.pblen // 2, self.pblen // 2)

        y1 += self.pblen // 2
        help.setGeometry(x1, y1, self.pblen // 2, self.pblen // 2)
    
    def setPaletteButtonTip(self, b : PaletteButton, pos : int):
        """Set the tool tip for a palette button.
        
            Params:
                b (PaletteButton): the palette button to modify
                pos (int): the position of the button
        """
        kbd = ""
        if pos // 10 > 0:
            kbd += "Shift+"
        kbd += str((pos + 1) % 10)
        tooltip = f"{b.trace.name} ({kbd})"
        b.setToolTip(tooltip)

    def createPaletteButton(self, trace : Trace, pos : int):
        """Create a palette button on the dock.
        
            Params:
                trace (Trace): the trace to go on the button
                pos (int): the position of the button (assumes 20 buttons)
        """
        b = PaletteButton(self.mainwindow, manager=self)
        self.placePaletteButton(b, pos)
        b.setTrace(trace)
        b.setCheckable(True)
        self.setPaletteButtonTip(b, pos)
        b.clicked.connect(lambda : self.activatePaletteButton(pos))
        self.palette_buttons[pos] = b
        b.show()
    
    def createPaletteSideButtons(self):
        """Create the palette increment buttons."""
        b_up = MoveableButton(self.mainwindow, self, "trace")
        b_up.setText("+")
        f = b_up.font()
        f.setBold(True)
        b_up.setFont(f)
        b_up.clicked.connect(lambda : self.incrementPalette(True))
        b_up.setToolTip("+1 to {#}")
        b_up.show()

        b_down = MoveableButton(self.mainwindow, self, "trace")
        b_down.setText("-")
        b_down.setFont(f)
        b_down.clicked.connect(lambda : self.incrementPalette(False))
        b_down.setToolTip("-1 to {#}")
        b_down.show()

        b_all = MoveableButton(self.mainwindow, self, "trace")
        b_all.setText("⚭")
        b_all.setFont(f)
        b_all.setCheckable(True)
        b_all.clicked.connect(lambda : self.setPaletteIncMode(True))
        b_all.setToolTip("Increment all")
        b_all.show()

        b_ind = MoveableButton(self.mainwindow, self, "trace")
        b_ind.setText("⚬")
        b_ind.setFont(f)
        b_ind.setCheckable(True)
        b_ind.clicked.connect(lambda : self.setPaletteIncMode(False))
        b_ind.setToolTip("Increment active only")
        b_ind.show()

        b_opts = MoveableButton(self.mainwindow, self, "trace")
        b_opts.setText("☰")
        b_opts.clicked.connect(self.modifyAllPaletteButtons)
        b_opts.setToolTip("Modify all palettes")
        b_opts.show()

        b_help = MoveableButton(self.mainwindow, self, "trace")
        b_help.setText("?")
        b_help.setFont(f)
        b_help.clicked.connect(self.displayHelp)
        b_help.setToolTip("Help")
        b_help.show()

        self.palette_side_buttons = [b_up, b_down, b_all, b_ind, b_opts, b_help]
        self.placePaletteSideButtons()
        self.setPaletteIncMode(self.series.getOption("palette_inc_all"), save=False)
    
    def placeLabel(self):
        """Place the trace palette label."""
        x, y = self.getButtonCoords("trace")
        # the layout gives the label its width: the whole name where there is
        # room, else the name with its middle cut out, so its end shows
        width = self.layout()["label width"]
        name = self.label_name
        if width < self.label_hint.width():
            metrics = QFontMetrics(self.label.font())
            room = width - (self.label_hint.width() - metrics.horizontalAdvance(name))
            self.label.setText(metrics.elidedText(name, Qt.ElideMiddle, room))
        else:
            self.label.setText(name)
        self.label.setToolTip(name)
        self.label.resize(self.label.sizeHint())
        x -= self.label.width() / 2
        _, height = self.traceGridSize(*self.traceGrid())
        if self.layout()["label above"]:
            y -= height // 2 + self.label.height() + 4
        else:
            y += max(height, self.pblen * 2 + 1) - height // 2 + 4
        self.label.move(x, y)

    @staticmethod
    def shownTraces(traces : list) -> list:
        """The traces that get a button: all of them, less a Dev build's
        trailing copies of the standard rows."""
        if build_flavor.is_dev_build():
            return traces[:shownButtonCount(traces)]
        return traces

    def selectedPos(self) -> int:
        """The button shown as selected: the series' current button, or the
        last button on show when a Dev build leaves the current one off.
        palette_index is not changed, so a save writes it as it was."""
        return min(self.series.palette_index[1], len(self.palette_buttons) - 1)

    def selectedTrace(self) -> Trace:
        """The trace of the button shown as selected."""
        g = self.series.palette_index[0]
        return self.series.palette_traces[g][self.selectedPos()]

    def updateLabel(self):
        """Update the name of the trace palette label."""
        selected_trace = self.selectedTrace()
        n = selected_trace.name
        for c in "{}<>":
            n = n.replace(c, "")
        # the whole name's size: the layout makes room for it where it can
        self.label_name = n
        self.label.setText(n)
        self.label_hint = self.label.sizeHint()

        c = selected_trace.color
        self.label.setTextColor(c)
        black_outline = c[0] + 3*c[1] + c[2] > 400
        if black_outline:
            self.label.setOutlineColor((0,0,0))
        else:
            self.label.setOutlineColor((255,255,255))
        if hasattr(self, "sb"):
            # a name of another width can move every group, not only the label
            self.resize()
        else:
            self.placeLabel()
    
    def activateModeButton(self, bname : str):
        """Executed when any mouse mode button is clicked: changes mouse mode.
        
            Params:
                bname (str): the name of the clicked button
        """
        if self.is_dragging:
            for name, button_info in self.mode_buttons.items():
                button, mode, pos = button_info
                if name == bname:
                    button.setChecked(not button.isChecked())    
                    return

        for name, button_info in self.mode_buttons.items():
            button, mode, pos = button_info
            if name == bname:
                button.setChecked(True)
                self.mainwindow.changeMouseMode(mode)
                self.selected_mode = name
            else:
                button.setChecked(False)      
    
    def activatePaletteButton(self, bpos : int):
        """Executed when palette button is clicked: changes mouse trace.
        
            Params:
                bpos (int): the position of the palette button
        """
        if self.is_dragging:
            for i, button in enumerate(self.palette_buttons):
                if i == bpos:
                    button.setChecked(not button.isChecked())    
                    return
        
        # a number key past the end of a short palette
        if bpos >= len(self.palette_buttons):
            return

        for i, button in enumerate(self.palette_buttons):
            if i == bpos:
                if self.is_dragging:
                    button.setChecked(not button.isChecked())
                    return
                button.setChecked(True)
                self.mainwindow.changeTracingTrace(button.trace)
                self.series.palette_index[1] = i
                self.updateLabel()
            else:
                button.setChecked(False)
    
    def paletteButtonChanged(self, button : PaletteButton):
        """Executed when user changes palette trace: ensure that tracing pencil is updated.
        
            Params:
                button (PaletteButton): the button that was changed
        """
        for pos, b in enumerate(self.palette_buttons):
            if b == button:
                self.setPaletteButtonTip(b, pos)
                if b.isChecked():
                    self.mainwindow.changeTracingTrace(button.trace)
        self.updateLabel()
    
    def pasteAttributesToButton(self, trace : Trace, use_shape=False):
        """Paste the attributes of a trace to the current button.
        
            Params:
                trace (Trace): the trace to paste
        """
        bpos = self.selectedPos()
        if use_shape:
            t = trace.copy()
            t.centerAtOrigin()
            # a section trace carries no object defaults; the button keeps its
            # own groups and custom columns (fork #419)
            t.obj_defaults = copyObjDefaults(self.palette_buttons[bpos].trace.obj_defaults)
        else:
            name = trace.name
            color = trace.color
            radius = trace.getRadius()
            bttn = self.palette_buttons[bpos]
            t = bttn.trace.copy()
            t.name, t.color = name, color
            t.resize(radius)
        self.modifyPaletteButton(bpos, t)
    
    def modifyPaletteButton(self, bpos : int, trace : Trace = None):
        """Opens dialog to modify palette button.
        
            Params:
                bpos (int): the position of the palette button
        """
        # a number key past the end of a short palette
        if bpos >= len(self.palette_buttons):
            return
        b = self.palette_buttons[bpos]
        if not trace:
            b.openDialog()
        else:
            b.setTrace(trace)
        g = self.series.palette_index[0]
        self.series.palette_traces[g][bpos] = b.trace
        self.paletteButtonChanged(b)
    
    def modifyPalette(self, trace_list : list):
        """Modify all of the palette traces.
        
            Params:
                trace_list (list): the list of traces to set the palette buttons
        """
        for bpos, trace in enumerate(trace_list):
            self.modifyPaletteButton(bpos, trace)
        # check and draw with the shown button without a click: a click
        # writes palette_index, which a Dev build may have moved off a
        # hidden button (selectedPos)
        pos = self.selectedPos()
        for i, button in enumerate(self.palette_buttons):
            button.setChecked(i == pos)
        self.mainwindow.changeTracingTrace(self.selectedTrace())
        self.updateLabel()
    
    def resetPalette(self):
        """Reset the palette to the default traces."""
        traces = Series.getDefaultPaletteTraces()
        name = self.series.palette_index[0]
        token = self.series.paletteToken(name)
        # an older column edit must not be undone on a default button; buttons
        # past the defaults stay
        self.mainwindow.field.series_states.movePaletteButtons({
            token: {
                place: [(token, place, False)]
                for place in range(len(traces), len(self.series.palette_traces[name]))
            }
        })
        if len(self.palette_buttons) >= len(traces):
            self.modifyPalette(traces)
            return
        # a shorter palette gets its missing buttons back
        self.series.palette_traces[name] = traces
        self.reset()
        self.mainwindow.changeTracingTrace(self.selectedTrace())
    
    def placeIncrementButtons(self):
        """Place the increment buttons on the field"""
        x, y = self.getButtonCoords("inc")
        self.up_bttn.setGeometry(x, y, self.ibw, self.ibh)
        y = y + self.ibh + 15
        self.down_bttn.setGeometry(x, y, self.ibw, self.ibh)
    
    def createIncrementButtons(self):
        """Create the section increment buttons."""        
        self.up_bttn = MoveableButton(self.mainwindow, self, "inc")
        self.up_bttn.setText("▲")
        self.up_bttn.clicked.connect(self.incrementSection)
        self.up_bttn.setToolTip("Next section (PgUp)")

        self.down_bttn = MoveableButton(self.mainwindow, self, "inc")
        self.down_bttn.setText("▼")
        self.down_bttn.clicked.connect(lambda : self.incrementSection(down=True))
        self.down_bttn.setToolTip("Previous section (PgDown)")

        self.placeIncrementButtons()

        self.up_bttn.show()
        self.down_bttn.show()

        self.inc_buttons = [self.up_bttn, self.down_bttn]
    
    def incrementSection(self, down=False):
        """Increment the section."""
        if self.is_dragging:
            return
        self.mainwindow.incrementSection(down)
    
    def placeBCButtons(self):
        """Place the brightness/contrast buttons."""
        bcx, bcy = self.getButtonCoords("bc")
        for i, (bttn, slider) in enumerate(self.bc_widgets):
            x, y = bcx, bcy
            y += (self.bcsize + 20) * i
            bttn.setGeometry(x, y, self.bcsize*2, self.bcsize)
            slider.setGeometry(x + self.bcsize*2 + 5, y, self.bcsize*4, self.bcsize)
        self.updateBC()
    
    def updateBC(self):
        """Update the brightness/contrast on the slider to the section."""
        b = self.mainwindow.field.section.brightness
        c = self.mainwindow.field.section.contrast

        # A file can hold any number: past 100 either way the slider sits at
        # its end, and the button shows the number. Unclamped, a large one
        # overflowed QSlider.setValue, or the division before it.
        def position(v):
            reach = 100 if abs(v) >= 100 else round((abs(v)/100) ** (1/2) * 100)
            return -reach if v < 0 else reach

        b_slider_value = position(b)
        c_slider_value = position(c)

        # The sliders only show the section's values here. Unblocked, a moved
        # slider fires setBrightness/setContrast, which square and round its
        # position and write that back: 99 shows as 99 and comes back as 98.
        b_bttn, b_slider = self.bc_widgets[0]
        b_bttn.setText(str(b))
        b_blocked = b_slider.blockSignals(True)
        b_slider.setValue(b_slider_value)
        b_slider.blockSignals(b_blocked)

        c_bttn, c_slider = self.bc_widgets[1]
        c_bttn.setText(str(c))
        c_blocked = c_slider.blockSignals(True)
        c_slider.setValue(c_slider_value)
        c_slider.blockSignals(c_blocked)
    
    def createBCButtons(self):
        """Create the brightnes/contrast buttons."""
        # create the brightness/contrast button/slider
        self.bc_widgets = []
        for option in ("brightness", "contrast"):
            # create button
            b = MoveableButton(self.mainwindow, self, "bc")
            icon_fp = os.path.join(loc.img_dir, f"{option}_up.png")
            pixmap = QPixmap(icon_fp)
            b.setIcon(QIcon(pixmap))
            b.setIconSize(QSize(self.bcsize*2/3, self.bcsize*2/3))
            b.show()
            # create slider
            s = QSlider(Qt.Horizontal, self.mainwindow)
            s.setMinimum(-100)
            s.setMaximum(100)
            s.setStyleSheet("QSlider { background-color: transparent; }")
            s.show()
            self.bc_widgets.append((b, s))
        self.placeBCButtons()
        # connect functions
        self.bc_widgets[0][1].valueChanged.connect(
                self.setBrightness
        )
        self.bc_widgets[1][1].valueChanged.connect(
                self.setContrast
        )
    
    def setBrightness(self, b : int):
        """Set the brightness for the current section."""
        b = round((b/100) ** 2 * 100) * (-1 if b < 0 else 1)
        if b == self.mainwindow.field.section.brightness:
            return
        self.mainwindow.field.setBrightness(b)
        self.updateBC()
    
    def setContrast(self, c : int):
        """Set the contrast for the current section."""
        c = round((c/100) ** 2 * 100) * (-1 if c < 0 else 1)
        if c == self.mainwindow.field.section.contrast:
            return
        self.mainwindow.field.setContrast(c)
        self.updateBC()
    
    def getButtonCoords(self, group):
        """Where a group is drawn: the top-left corner, or for the trace
        palette the anchor its buttons are centered on.

            Params:
                group (str): the name of the button group.
        """
        return self.layout()[group]

    def groupSize(self, group):
        """The width and height of a group with a fixed shape."""
        if group == "mode":
            cols, rows, size = self.modeGrid()
            return (size + 10) * cols - 10, (size + 10) * rows - 10
        return {
            "inc": (self.ibw, self.ibh*2 + 15),
            "bc": (self.bcsize*6 + 5, self.bcsize*2 + 20),
            # a bar hidden for want of room (fitTypedLength) takes none
            "sb": ((1 if self.sb_no_room else self.sb.width()), self.sb.height())
            if hasattr(self, "sb") else (10, 50),
        }[group]

    @staticmethod
    def spotIn(fraction, bounds):
        """A saved fraction of 0..1 mapped onto (x1, x2, y1, y2)."""
        x1, x2, y1, y2 = bounds
        return fraction[0] * (x2 - x1) + x1, fraction[1] * (y2 - y1) + y1

    def savedFractions(self):
        """Each group's saved spot, as fractions of its bounds."""
        return {group: (getattr(self, f"{group}_x"), getattr(self, f"{group}_y"))
                for group in DEFAULT_POSITIONS}

    def layoutKey(self):
        """Everything the layout depends on."""
        return (
            self.mainwindow.field.geometry().getRect(),
            tuple(self.savedFractions().items()),
            self.trace_palette_per_row, self.tool_palette_cols,
            self.palette_button_count, len(self.mode_buttons),
            self.groupSize("sb") if hasattr(self, "sb") else None,
            self.labelSize().toTuple(),
        )

    def labelSize(self):
        """The size of the label with the whole name in it."""
        return self.label_hint if hasattr(self, "label_hint") else QSize(0, 30)

    def layout(self):
        """Where each group is drawn, and the trace grid's shape.

        The groups are placed one at a time: the tools, the section
        buttons, brightness/contrast, the scale bar, and last the trace
        palette, the one group that can wrap and shrink. Each goes to the
        spot nearest where it was left that is clear of every group placed
        before it. When a group has no clear spot, the default arrangement
        is tried. The field's minimum size leaves room for one of the two
        with the bar at its default size. When a larger bar leaves neither
        clear, the bar is drawn narrower, as a smaller size would, at the
        widest that leaves every group a clear spot ("sb width"). Should
        nothing fit anyway, each group covers as little of the others as it
        can. Saved positions are never changed.
        """
        key = self.layoutKey()
        if key != getattr(self, "_layout_key", None):
            saved = self.savedFractions()
            self._layout_key = key
            self._layout = (self.arrange(saved) or self.arrange(DEFAULT_POSITIONS)
                            or self.narrowBar(saved) or self.narrowBar(DEFAULT_POSITIONS)
                            or self.arrange(saved, force=True))
        return self._layout

    def narrowBar(self, fractions):
        """The arrangement from these fractions with the widest bar that
        leaves every group a clear spot, or None. A length you typed is
        never narrowed: it steps a decade instead (sbTypedFit)."""
        if self.sb.override_length:
            return None
        widest = self.groupSize("sb")[0]
        fixed = self.placeFixed(fractions)
        fit = largestFit(1, widest - 1, lambda width: self.arrange(
            fractions, bar_width=width, fixed=fixed))
        return None if fit is None else fit[1]

    def barArrangements(self):
        """The saved and the default fractions, each with the groups placed
        before the bar (placeFixed): the two arrangements barIsClear tries."""
        return [(fractions, self.placeFixed(fractions))
                for fractions in (self.savedFractions(), DEFAULT_POSITIONS)]

    def barIsClear(self, width, arrangements=None):
        """Whether a bar widget this wide leaves every group a clear spot in
        the saved or the default arrangement, at the bar's height now. To try
        many widths, pass barArrangements() so it is worked out once."""
        return any(self.arrange(fractions, bar_width=width, fixed=fixed) is not None
                   for fractions, fixed in arrangements or self.barArrangements())

    def sbTypedRoom(self):
        """The widest bar, in pixels, that leaves every group a clear spot
        (barIsClear): the room a length you type may fill. 0 if there is
        none. Each width is tried from the field's down, because a narrower
        bar is not always easier to place than a wider one: the groups are
        placed after it again for each width."""
        key = self.layoutKey()[:-2] + (self.sb.height(), self.labelSize().toTuple())
        if key != getattr(self, "_typed_room_key", None):
            self._typed_room_key = key
            arrangements = self.barArrangements()
            self._typed_room = next((width for width in range(self.mainwindow.field.width(), 0, -1)
                                     if self.barIsClear(width, arrangements)), 0)
        return self._typed_room

    def sbBarWidth(self, real_len):
        """How wide the bar widget is for a bar of `real_len` µm drawn
        exactly at the current zoom: never narrower than its label
        (ScaleBar._fitPinned)."""
        return max(int(real_len / self.sb.scale), self.sb.labelWidth(real_len) + 2)

    def sbTypedFit(self, length):
        """The room to give a length you typed, in pixels, and how many
        decades shorter than typed it is drawn there.

        The bar is drawn at the length, or at a tenth of it, a hundredth
        and so on, whichever comes first that leaves every group a clear
        spot (barIsClear) at the width it is drawn. The room is the widest
        clear width (sbTypedRoom), but narrower than the decade above, so
        `pinnedLength` draws that decade, and a live zoom, which places no
        group again, can grow the bar into it. When none is clear, the room
        is the shortest one's and the count is None: the bar is then hidden
        (fitTypedLength)."""
        scale = self.sb.scale
        key = self.layoutKey()[:-2] + (
            self.sb.height(), self.labelSize().toTuple(), scale, length,
            self.sb.displayOption("show_scale_bar_text"))
        if key != getattr(self, "_typed_fit_key", None):
            # a length too long for the field steps down first, as a zoom does
            room, fit, decades = self.mainwindow.field.width(), (0, None), 0
            while True:
                real_len, pix_len = pinnedLength(length, scale, room)
                if pix_len <= 0 or 0 < fit[0] <= real_len / scale:
                    break
                room = real_len / scale
                if self.barIsClear(self.sbBarWidth(real_len)):
                    longer = room * 10 * (1 - 1e-6) if decades else math.inf
                    fit = max(room, min(self.sbTypedRoom(), longer)), decades
                    break
                fit = room, None
                room /= 10
                decades += 1
            self._typed_fit_key = key
            self._typed_fit = fit
        return self._typed_fit

    def sbPinnedFit(self):
        """How many decades shorter than its `pinnedLength` a bar of a fixed
        length is drawn, so that its widget, widened to its whole label,
        leaves every group a clear spot (barIsClear); None when no decade
        with a pixel of rule does."""
        sb = self.sb
        key = self.layoutKey()[:-2] + (
            sb.height(), self.labelSize().toTuple(), sb.scale, sb.micron_length,
            sb.max_pixel_length, sb.displayOption("show_scale_bar_text"))
        if key != getattr(self, "_pinned_fit_key", None):
            real_len = pinnedLength(sb.micron_length, sb.scale, sb.max_pixel_length)[0]
            fit, decades = None, 0
            while real_len > 0 and real_len / sb.scale >= 1:
                if self.barIsClear(self.sbBarWidth(real_len)):
                    fit = decades
                    break
                real_len /= 10
                decades += 1
            self._pinned_fit_key = key
            self._pinned_fit = fit
        return self._pinned_fit

    def placeGroup(self, group, w, h, fractions, boxes, field, force):
        """One group's spot, clear of the boxes placed before it, and its own
        box added to them. None if it has no clear spot, unless forced: then
        it goes where it covers the least of them."""
        # a bar wider than its room is drawn as far left as it must be
        x, y = self.spotIn(fractions[group], spanOf(field, 0, 10 if group == "sb" else w, 0, h))
        spot = clearSpot(x, y, w, h, boxes, field)
        if spot is None:
            if not force:
                return None
            spot = leastCoveringSpot(x, y, w, h, boxes, field)
        boxes.append(QRectF(*spot, w, h))
        return spot

    def placeFixed(self, fractions, force=False):
        """The groups placed before the scale bar, which its width does not
        move: their spots and their boxes. None if one has no clear spot,
        unless forced."""
        field = QRectF(self.mainwindow.field.geometry())
        w, h = self.groupSize("mode")
        placed = {"mode": self.spotIn(fractions["mode"], spanOf(field, 0, w, 0, h))}
        boxes = [QRectF(*placed["mode"], w, h)]
        for group in ("inc", "bc"):
            spot = self.placeGroup(group, *self.groupSize(group), fractions, boxes, field, force)
            if spot is None:
                return None
            placed[group] = spot
        return placed, boxes

    def arrange(self, fractions, force=False, bar_width=None, fixed=...):
        """Every group placed from these fractions clear of the ones before
        it, the bar bar_width wide if given. None if a group has no clear
        spot, unless forced: then it goes where it covers the least of
        them. `fixed` is placeFixed's answer, if it is already known."""
        if fixed is ...:
            fixed = self.placeFixed(fractions, force)
        if fixed is None:
            return None
        placed, boxes = dict(fixed[0]), list(fixed[1])
        field = QRectF(self.mainwindow.field.geometry())
        w, h = self.groupSize("sb")
        if bar_width is not None:
            w = bar_width
        placed["sb"] = self.placeGroup("sb", w, h, fractions, boxes, field, force)
        if placed["sb"] is None:
            return None
        placed["sb width"] = w
        # the buttons are fitted with the label cut to its narrowest, then
        # the label is given as much more of the name as that grid leaves room for
        full = self.labelSize().width()
        label = min(full, LABEL_MIN_WIDTH)
        trace = self.placeTrace(fractions["trace"], boxes, field, label)
        if trace is None:
            if not force:
                return None
            trace = self.coverTrace(fractions["trace"], boxes, field, label)
        else:
            wider = largestFit(label + 1, full, lambda width: self.traceAnchor(
                fractions["trace"], trace[1], boxes, field, clearSpot, width))
            if wider is not None:
                label, anchor = wider
                trace = anchor, trace[1]
        placed["trace"], placed["trace grid"] = trace
        placed["label width"] = label
        # the side the label is drawn on goes with the arrangement: a
        # fallback to the defaults draws it where the defaults left room
        placed["label above"] = labelAbove(fractions["trace"])
        return placed

    def traceAnchor(self, fraction, shape, obstacles, field, find, label):
        """Where find puts the trace group with this grid and a label this
        wide, as its anchor; None if clearSpot finds no room."""
        if find is clearSpot and not self.traceFits(shape, fraction, field, label):
            return None
        left, right, top, bottom = self.traceExtents(*shape, labelAbove(fraction), label)
        x, y = self.spotIn(fraction, spanOf(field, left, right, top, bottom))
        found = find(x - left, y - top, left + right, top + bottom, obstacles, field)
        return None if found is None else (found[0] + left, found[1] + top)

    def traceColumns(self):
        """Row lengths to try, the requested one first, then the fewest
        columns for each row count, nearest the requested length first."""
        count = max(1, self.palette_button_count)
        preferred = max(1, min(self.trace_palette_per_row, count))
        fewest = {}
        for cols in range(1, count + 1):
            fewest.setdefault(math.ceil(count / cols), cols)
        columns = sorted({*fewest.values()} - {preferred}, key=lambda c: (abs(c - preferred), c))
        return [(cols, math.ceil(count / cols)) for cols in [preferred, *columns]]

    def placeTrace(self, fraction, obstacles, field, label):
        """The trace palette's anchor and grid, clear of the other groups:
        the largest buttons that fit, at the requested row length if it
        fits at that size. None if no grid fits."""
        best = None
        for cols, rows in self.traceColumns():
            fit = largestFit(
                best[1][2] + 1 if best else 1, self.pblen,
                lambda size, cols=cols, rows=rows: self.traceAnchor(
                    fraction, (cols, rows, size), obstacles, field, clearSpot, label),
            )
            if fit is not None:
                size, anchor = fit
                best = anchor, (cols, rows, size)
            if best and best[1][2] == self.pblen:
                break
        return best

    def coverTrace(self, fraction, obstacles, field, label):
        """With no clear spot, the requested row length at the largest size
        that fits the field, where it covers the least of the obstacles."""
        cols, rows = self.traceColumns()[0]
        size = next((size for size in range(self.pblen, 1, -1)
                     if self.traceFits((cols, rows, size), fraction, field, label)), 1)
        shape = (cols, rows, size)
        return self.traceAnchor(fraction, shape, obstacles, field, leastCoveringSpot, label), shape

    def traceFits(self, shape, fraction, field, label):
        """True if the trace group with this grid fits inside the field."""
        left, right, top, bottom = self.traceExtents(*shape, labelAbove(fraction), label)
        return left + right <= field.width() and top + bottom <= field.height()

    def traceExtents(self, cols, rows, size, above, label):
        """How far the trace group reaches left, right, up and down from its
        anchor: the buttons, the side buttons and a label this wide, drawn
        above the buttons or below them."""
        width, height = self.traceGridSize(cols, rows, size)
        label_height = self.labelSize().height()
        left = max(width // 2, math.ceil(label / 2))
        right = max(width - width // 2 + self.pblen + 3, math.ceil(label / 2))
        top = height // 2
        bottom = max(height, self.pblen * 2 + 1) - height // 2
        if above:
            top += label_height + 4
        else:
            bottom += label_height + 4
        return left, right, top, bottom

    def moveButton(self, dx, dy, group):
        """Move a button group.
        
            Params:
                dx (int): the x-value movement for the button
                dy (int): the y-value movement for the button
                group (str): the name of the button group
        """
        x1, x2, y1, y2 = self.getBounds()[group]
        current_x, current_y = self.getButtonCoords(group)
        if group == "sb" and self.sb.x() < int(current_x):
            # the bar is drawn left of its saved spot (see placeSB), so a drag
            # starts from the drawn position; from the saved spot the bar would
            # not move until that spot was on screen again
            current_x = self.sb.x()
        new_x = ((current_x + dx) - x1) / (x2 - x1) if x2 > x1 else getattr(self, f"{group}_x")
        if new_x < 0: new_x = 0
        elif new_x > 1: new_x = 1
        new_y = ((current_y + dy) - y1) / (y2 - y1) if y2 > y1 else getattr(self, f"{group}_y")
        if new_y < 0: new_y = 0
        elif new_y > 1: new_y = 1
        setattr(self, f"{group}_x", new_x)
        setattr(self, f"{group}_y", new_y)

        # special case: move selected traces if needed
        if group == "mode":
            self.mainwindow.field.update()

    def modeGrid(self):
        field = self.mainwindow.field
        return fitPaletteGrid(
            len(self.mode_buttons), self.tool_palette_cols, self.mblen, 10,
            field.width(), field.height(),
        )

    def traceGrid(self):
        return self.layout()["trace grid"]

    @staticmethod
    def traceGridSize(cols, rows, size):
        return cols * size + (2 if cols > 1 else 0), rows * size + (2 if rows > 1 else 0)

    def getBounds(self):
        """Where each group's saved fraction of 0..1 maps to: (x1, x2, y1, y2)."""
        field = QRectF(self.mainwindow.field.geometry())
        bounds = {}
        for group in ("mode", "inc", "bc", "sb"):
            w, h = self.groupSize(group)
            # the bar's saved spot may leave less room than its width
            bounds[group] = spanOf(field, 0, 10 if group == "sb" else w, 0, h)
        layout = self.layout()
        bounds["trace"] = spanOf(field, *self.traceExtents(
            *layout["trace grid"], layout["label above"], layout["label width"]))
        return bounds

    def loadVisibilityState(self):
        """Restore palette-visibility flags from the persisted preferences."""
        for attr, value in load_palette_visibility(_visibility_settings()).items():
            setattr(self, attr, value)

    def saveVisibilityState(self, changed=None):
        """Persist the current palette-visibility flags so they survive a restart."""
        state = {attr: getattr(self, attr) for attr in PALETTE_VIS_KEYS}
        if changed is not None:
            state = {changed: state[changed]}
        with user_action():
            save_palette_visibility(_visibility_settings(), state)
        # every toggle road ends here, so this is where the View menu's
        # checkboxes learn about a change they did not make
        self.notifyVisibilityChanged()

    def loadPositionState(self):
        """Restore persisted palette positions over the in-memory defaults."""
        saved = load_palette_positions(_position_settings())
        for attr, value in saved.items():
            setattr(self, attr, value)

    def savePositionState(self, changed=None):
        """Persist the current palette positions so they survive a restart."""
        positions = {
            f"{group}_{axis}": getattr(self, f"{group}_{axis}")
            for group in PALETTE_POS_GROUPS for axis in ("x", "y")
        }
        if changed is not None:
            positions = {name: value for name, value in positions.items()
                         if name.startswith(changed + "_")}
        with user_action():
            save_palette_positions(_position_settings(), positions)

    # Right-click to hide, group by group: the View
    # menu keeps every toggle, and this adds the direct road from the widget
    # itself. One installer per group, run wherever the widgets are (re)built,
    # so a rebuilt slider is still armed.
    HIDE_LABELS = {
        "palette": "Hide the trace palette",
        "inc": "Hide the section increment buttons",
        "bc": "Hide the brightness/contrast sliders",
        "sb": "Hide the scale bar",
    }

    def installHideMenus(self):
        """Give every palette group a right-click "Hide ..." menu.

        The trace-palette BUTTONS are deliberately not armed: right-click on
        a button already opens its attributes dialog (rc_act in buttons.py,
        and the palette help documents it), and arming both on one widget
        made the two fight -- on macOS the hide menu's grab swallowed the
        release so the documented editor stopped opening, on Windows both
        fired from a single click (found 2026-08-28). The palette's LABEL
        carries the hide menu for that group instead.
        """
        groups = (
            ("palette", [self.label], self.togglePalette),
            ("inc", list(self.inc_buttons), self.toggleIncrement),
            ("bc", [w for pair in self.bc_widgets for w in pair], self.toggleBC),
            ("sb", [self.sb], self.toggleSB),
        )
        # the scale bar's own items go in its one menu; a second menu on the
        # same widget would open two menus on one click
        extras = {"sb": self.sbMenuActions}
        for key, widgets, toggle in groups:
            for widget in widgets:
                if widget is None:
                    continue
                self._installHideMenu(
                    widget, self.HIDE_LABELS[key], toggle, extras.get(key)
                )

    def _installHideMenu(self, widget, label, toggle, extras=None):
        """Arm one widget. Idempotent: the palettes rebuild, and a second
        connect on the same widget would open two menus on one click.

        `extras`, if given, returns (label, slot) pairs to list above the
        hide item. It is called each time the menu opens, so an item can
        depend on the widget's state.
        """
        from PySide6.QtCore import Qt

        if widget.property("pyrecon_hide_menu"):
            return
        widget.setProperty("pyrecon_hide_menu", True)
        widget.setContextMenuPolicy(Qt.CustomContextMenu)

        def show(pos, widget=widget, label=label, toggle=toggle, extras=extras):
            from PySide6.QtWidgets import QMenu

            menu = QMenu(widget)
            menu.aboutToHide.connect(menu.deleteLater)
            if extras is not None:
                for extra_label, slot in extras():
                    menu.addAction(extra_label, slot)
                menu.addSeparator()
            menu.addAction(label, toggle)
            self._hide_menu = menu   # reachable for the tests
            menu.popup(widget.mapToGlobal(pos))

        widget.customContextMenuRequested.connect(show)

    def notifyVisibilityChanged(self):
        """Tell the main window to re-read the View checkboxes.

        Every visibility change lands here through saveVisibilityState, so
        the menu stays in step with a right-click hide as well as its own
        toggles.
        """
        sync = getattr(self.mainwindow, "syncPaletteToggles", None)
        if sync is not None:
            sync()

    def applyVisibilityState(self):
        """Show/hide palette widgets to match the current visibility flags."""
        for w in (self.palette_buttons + [self.label]):
            w.hide() if self.palette_hidden else w.show()
        for b in self.inc_buttons:
            b.hide() if self.inc_hidden else b.show()
        for b, slider in self.bc_widgets:
            b.hide() if self.bc_hidden else b.show()
            slider.hide() if self.bc_hidden else slider.show()
        self.showSB()

    def showSB(self):
        """Show the scale bar unless the View menu hides it, a length you
        typed has no room (fitTypedLength), or an automatic bar's label has
        none (fitAutoLabel)."""
        self.sb.setVisible(not (self.sb_hidden or self.sb_no_room or self.sb_label_too_wide))

    def togglePalette(self):
        """Hide/Unhide the mouse palette."""
        self.palette_hidden = not self.palette_hidden
        for w in (self.palette_buttons + [self.label]):
            w.hide() if self.palette_hidden else w.show()
        self.saveVisibilityState("palette_hidden")

    def toggleIncrement(self):
        """Hide/Unhide the increment buttons."""
        self.inc_hidden = not self.inc_hidden
        for b in self.inc_buttons:
            b.hide() if self.inc_hidden else b.show()
        self.saveVisibilityState("inc_hidden")

    def toggleBC(self):
        """Hide/Unhide the brightness/contrast buttons."""
        self.bc_hidden = not self.bc_hidden
        for b, s in self.bc_widgets:
            b.hide() if self.bc_hidden else b.show()
            s.hide() if self.bc_hidden else s.show()
        self.saveVisibilityState("bc_hidden")

    def toggleSB(self):
        """Hide/Unhide the scale bar."""
        self.sb_hidden = not self.sb_hidden
        self.showSB()
        self.saveVisibilityState("sb_hidden")
    
    def resetPos(self):
        """Reset every palette group to its default spot and forget saved positions."""
        set_default_positions(self)
        with user_action():
            clear_palette_positions(_position_settings())
        self.resize()
    
    def setPaletteIncMode(self, all : bool, save=True):
        """Set the mode for incrementing the palette buttons.
        
            Params:
                all (bool): True if all palette buttons should be incremented at once
        """
        b_all, b_inc = self.palette_side_buttons[2:4]
        if save:
            with user_action():
                self.series.setOption("palette_inc_all", all)
        if all:
            b_all.setChecked(True)
            b_inc.setChecked(False)
        else:
            b_inc.setChecked(True)
            b_all.setChecked(False)

    def incrementPalette(self, up):
        """Increment the palette.
            
            Params:
                up (bool): True if increment higher, False if increment lower
        """
        if self.is_dragging:
            return
        
        def incStr(s):
            min = 0
            max = 10**len(s) - 1
            n = int(s) + (1 if up else -1)
            if n < min: n = max
            elif n > max: n = min
            return str(n).rjust(len(s), "0")
        
        def replace(match):
            return "{" + incStr(match.group(1)) + "}"
        
        pattern = r"\{(\d+)\}"

        if self.series.getOption("palette_inc_all"):
            buttons = enumerate(self.palette_buttons)
        else:
            i = self.selectedPos()
            buttons = [(i, self.palette_buttons[i])]
        for bpos, w in buttons:
            n = re.sub(pattern, replace, w.trace.name)
            new_trace = w.trace.copy()
            new_trace.name = n
            self.modifyPaletteButton(bpos, new_trace)
    
    def incrementButton(self, bpos : int = None, up=True):
        """Increment a specific button.
        
            Params:
                bpos (int): the position of the button to increment
                up (bool): True if increment the number higher
        """
        if self.is_dragging:
            return
        
        if not bpos:
            bpos = self.selectedPos()


        pattern = r"\<(\d+)\>"
        name = self.palette_buttons[bpos].trace.name
        if not re.search(pattern, name):
            return
        
        def incStr(s):
            min = 0
            max = 10**len(s) - 1
            n = int(s) + (1 if up else -1)
            if n < min: n = max
            elif n > max: n = min
            return str(n).rjust(len(s), "0")

        def replace(match):
            return "<" + incStr(match.group(1)) + ">"
        
        n = re.sub(pattern, replace, name)
        new_trace = self.palette_buttons[bpos].trace.copy()
        new_trace.name = n
        self.modifyPaletteButton(bpos, new_trace)
        
    def modifyAllPaletteButtons(self):
        """Modify all the palette buttons through a single dialog."""
        if self.is_dragging:
            return
               
        # run the widget
        before = self.series.palette_traces
        moved, confirmed = TracePaletteDialog(self.mainwindow, self.series).exec()
        if not confirmed:
            return
        if moved:
            self.mainwindow.field.series_states.movePaletteButtons(moved)

        # without this, closing the series dropped the edits with no question
        if self.series.palette_traces is not before:
            self.mainwindow.seriesModified(True)

        # the dialog can make a palette of another length current, by
        # switching to its tab or by removing the current one
        self.series.clampPaletteIndex()
        g = self.series.palette_index[0]
        traces = self.shownTraces(self.series.palette_traces[g])
        if len(traces) == len(self.palette_buttons):
            self.modifyPalette(traces)
        else:
            # the buttons belong to the old palette: build new ones, and draw
            # with the new current button, which reset() checks but not clicks
            self.reset()
            self.mainwindow.changeTracingTrace(self.selectedTrace())
    
    def setFlag(self, name : str = None, color : tuple = None):
        """Set the default flag in the palette."""
        if name is not None:
            with user_action():
                self.series.setOption("flag_name", name)
        
        if color is None:
            color = self.series.getOption("flag_color")
        else:
            with user_action():
                self.series.setOption("flag_color", color)
        
        button = self.mode_buttons["Flag"][0]
        button.setFont(QFont("Courier New", 25, QFont.Bold))
        button.setText("⚑")
        s = f"({','.join(map(str, color))})"
        # button.setStyleSheet(f"color:rgb{s}")
        if self.line_icons:
            self.tintModeIcons()
    
    def tintModeIcons(self):
        """Draw the mode buttons' line icons in the current colors (macOS Dev)."""
        line_icons.tint(self.mode_buttons, self.series.getOption("flag_color"))
    
    def modifyFlag(self):
        """Modify the default flag."""
        chosen = ChosenOptions(self.series)
        shown = chosen.read("flag_name", "flag_color", "flag_size", "show_flags")
        show_flags = shown["show_flags"]
        structure = [
            ["Default name:", ("text", shown["flag_name"])],
            ["Default color:", ("color", shown["flag_color"])],
            ["Size of all flags: ", ("int", shown["flag_size"], tuple(range(1, 100)))],
            ["Display"],
            [("radio",
              ("All flags", show_flags == "all"),
              ("Only unresolved flags", show_flags == "unresolved"),
              ("No flags", show_flags == "none")
            )]
        ]
        response, confirmed = QuickDialog.get(self.mainwindow, structure, "Flag")
        if not confirmed:
            return
        
        if response[3][0][1]: show_flags = "all"
        elif response[3][2][1]: show_flags = "none"
        else: show_flags = "unresolved"
        
        drawn = {key: shown[key] for key in ("flag_size", "show_flags")}
        chosen.store({
            "flag_name": response[0],
            "flag_color": response[1],
            "flag_size": response[2],
            "show_flags": show_flags,
        })
        # draw what is stored: a copy that finished while the dialog was
        # open keeps the values the dialog showed as defaults
        stored = {key: self.series.getOption(key) for key in drawn}
        if stored["show_flags"] != drawn["show_flags"]:
            self.mainwindow.field.deselectFlags()
        self.setFlag()
        if stored != drawn:
            self.mainwindow.field.generateView(generate_image=False)
    
    def displayHelp(self):
        """Display the help associated with the trace palette."""
        if self.help_widget and self.help_widget.isVisible():
            self.help_widget.close()
        self.help_widget = TextWidget(
            self.mainwindow, 
            palette_help, 
            "Palette Help", 
            html=True
        )
    
    def getScale(self):
        """Get the scale from the mainwindow."""
        real_width = self.mainwindow.series.window[2]
        pix_width = self.mainwindow.field.pixmap_dim[0]
        return real_width / pix_width
    
    def setScale(self):
        if "sb" in dir(self):
            self.sb.setScale(self.getScale())
            self.placeSB()   # a pinned bar's width follows the zoom

    def followZoom(self, zoom_factor):
        """Show the scale of a zoom that is still in progress.

        A pinch, Ctrl+scroll or right-drag zoom stretches a copy of the field
        and only redraws it on release, so the series window, and with it
        getScale, still has the scale from before the zoom. The stretched
        view is zoom_factor times larger, so it shows getScale() / zoom_factor
        units per pixel. Only the bar repaints; nothing here touches the field.
        """
        if "sb" not in dir(self) or not zoom_factor:
            return
        scale = self.getScale() / zoom_factor
        if scale != self.sb.scale:
            self.sb.setScale(scale)
            self.placeSB()
    
    def getPinnedLength(self):
        """The real-world length the scale bar is pinned to, or None.

        None means the historic screen-fraction sizing, which is what an
        installation that has never touched the new control gets: the mode
        option ships as "screen_fraction", so a stored scale_bar_width goes on
        meaning exactly what it meant before.
        """
        if self.series.getOption("scale_bar_mode") != "micron_pinned":
            return None
        return pinnedLengthFor(
            "micron_pinned", self.series.getOption("scale_bar_length_um"))

    def sbWidth(self, percent=None):
        """The widest the scale bar may be drawn, in pixels.

        Both modes are limited to the "Scale bar size" share of the field. The
        screen-fraction bar fills between 40 and 100 percent of it, and a pinned
        bar steps a decade before it would outgrow it.
        """
        if percent is None:
            percent = self.series.getOption("scale_bar_width")
        return int(percent / 100 * self.mainwindow.field.width())

    def createSB(self):
        """Create the scale bar."""
        sb_w = self.sbWidth()
        self.sb = ScaleBar(
            self.mainwindow, self, sb_w,
            self.series.getOption("scale_bar_thickness"), 1,
            micron_length=self.getPinnedLength(),
            max_pixel_length=sb_w,
        )
        self.setScale()
        self.placeSB()
        self.sb.show()

    def previewScaleBarWidth(self, percent):
        """Show the bar at `percent` of the field width without storing it.

        Series > Options drives this from its slider as the handle moves, so
        the size can be judged before OK without closing and reopening the
        window. Nothing is written: OK stores the option and rebuilds the
        palette; Cancel calls restoreScaleBar. A bar pinned to a micron
        length takes the width as the most it may grow to, exactly as the
        stored option does.
        """
        sb_w = self.sbWidth(percent)
        if sb_w > 0:
            self.sb.setMaxPixelLength(sb_w)
            self.placeSB()

    def sbMenuActions(self):
        """The scale bar's own right-click items, above "Hide the scale bar".

        Settings first: it is the one place every scale bar option can be
        changed from the bar itself. The length items are for a figure and
        are not stored.
        """
        actions = [
            ("Scale bar settings...", self.openSBSettings),
            ("Set the scale bar length...", self.setSBLength),
        ]
        if self.sb.override_length:
            actions.append(("Size the scale bar automatically", self.clearSBLength))
        return actions

    def openSBSettings(self):
        """Every scale bar option in one dialog, previewed on the bar as it
        changes; OK stores them, Cancel puts the bar back."""
        ScaleBarSettingsDialog(self.mainwindow, self.series, self).exec()

    def sbLengthRange(self):
        """The shortest and longest lengths, in µm, you can type for a bar
        drawn exactly at the current zoom. The longest is the longest whose
        bar leaves every group a clear spot, so it is drawn as typed; a
        shorter one that would cover a button is drawn a decade shorter
        (sbTypedFit). The first is larger when there is none (see
        drawableLengths)."""
        scale = self.sb.scale
        for room in range(self.mainwindow.field.width(), 0, -1):
            if not self.barIsClear(room):
                continue
            lo, hi = drawableLengths(scale, room)
            if lo > hi:
                break
            # the longest is rounded down to three figures, which can land
            # it on a width that is not clear
            if self.sbTypedFit(hi)[1] == 0:
                return lo, hi
        return drawableLengths(scale, 0)

    def setSBLength(self):
        """Ask for a length and draw the bar at it until told otherwise.

        For figures. The length set here is not stored anywhere, so the
        stored mode and size are untouched and a new series, or picking
        "Size the scale bar automatically", brings the automatic bar back.
        """
        lo, hi = self.sbLengthRange()
        if lo > hi:
            notify(
                "At this zoom and window width there is no scale bar length "
                "that can be drawn clear of the palette buttons. Zoom in or "
                "out, or widen the window, then try again."
            )
            return
        # the field could hold a longer bar, but it would cover buttons
        limited = hi < drawableLengths(self.sb.scale, self.mainwindow.field.width())[1]
        length = self.sb.currentLength()[0]
        while True:
            structure = [
                ["Length (µm):", ("float", round(length, 10))],
                [f"At this zoom the bar can be {formatLength(lo)} to "
                 f"{formatLength(hi)} µm long."],
            ]
            if limited:
                structure.append(["A longer bar would cover the palette buttons."])
            structure += [
                ["A length that would cover the palette buttons is drawn"],
                ["a tenth as long or shorter, and its label shows that length."],
                ["It keeps this length until you choose"],
                ["\"Size the scale bar automatically\" or open another series."],
            ]
            response, confirmed = QuickDialog.get(
                self.mainwindow, structure, "Scale Bar Length"
            )
            if not confirmed:
                return
            length = response[0]
            if length is not None and lo <= length <= hi:
                room, decades = self.sbTypedFit(float(length))
                if decades is not None:
                    break
                notify(
                    f"A {formatLength(length)} µm bar would cover the palette "
                    "buttons, and so would a shorter one. Please enter "
                    "another length, or zoom first."
                )
                continue
            notify(
                f"Please enter a length from {formatLength(lo)} to "
                f"{formatLength(hi)} µm, or zoom first to draw a "
                "longer or shorter bar."
            )
            if length is None or not length > 0:
                length = self.sb.currentLength()[0]
        self.sb.setOverride(float(length), room)
        self.placeSB()

    def clearSBLength(self):
        """Go back to the bar the stored mode and size draw."""
        self.sb.setOverride(None)
        self.placeSB()

    def previewScaleBarThickness(self, thickness):
        """Show the bar at `thickness` pixels without storing it; the
        thickness slider's counterpart of previewScaleBarWidth."""
        self.sb.setThickness(thickness)
        self.placeSB()

    def previewScaleBar(self, settings):
        """Show the bar as `settings` would draw it, without storing anything.

        `settings` maps option names to values, as the scale bar settings
        page reads them (see scale_bar_settings.readScaleBarSettings); a key
        left out keeps what the bar shows now. The bar is changed in place, so
        its position, visibility, hide menu and any length set for a figure
        are kept. Cancel calls restoreScaleBar.
        """
        sb = self.sb
        if "show_scale_bar_text" in settings or "show_scale_bar_ticks" in settings:
            sb.previewDisplay(
                settings.get("show_scale_bar_text",
                             sb.displayOption("show_scale_bar_text")),
                settings.get("show_scale_bar_ticks",
                             sb.displayOption("show_scale_bar_ticks")),
            )
        if "scale_bar_thickness" in settings:
            sb.setThickness(settings["scale_bar_thickness"])
        if "scale_bar_width" in settings:
            sb_w = self.sbWidth(settings["scale_bar_width"])
            if sb_w > 0:
                sb.setMaxPixelLength(sb_w)
        if "scale_bar_mode" in settings:
            sb.setPinnedLength(pinnedLengthFor(
                settings["scale_bar_mode"],
                settings.get("scale_bar_length_um", sb.micron_length),
            ))
        self.placeSB()

    def restoreScaleBar(self):
        """Show the stored options again, in place, preserving visibility and
        hide controls. After a preview's Cancel, or after its OK stored them."""
        self.sb.previewDisplay(None, None)
        self.sb.setThickness(self.series.getOption("scale_bar_thickness"))
        self.previewScaleBarWidth(self.series.getOption("scale_bar_width"))
        self.sb.setPinnedLength(self.getPinnedLength())
        self.placeSB()

    def hoverObstacles(self):
        """What the field's hover box should not cover, in main window
        coordinates: the scale bar's rect (None while hidden), then the rects
        of the other palette widgets on show."""
        def shown(widget):
            return widget is not None and not widget.isHidden()

        sb = self.sb.geometry() if shown(self.sb) else None
        others = [button for button, _mode, _ in self.mode_buttons.values()]
        others += list(self.palette_buttons) + list(self.palette_side_buttons)
        others += [self.label] + list(self.inc_buttons)
        others += [w for pair in self.bc_widgets for w in pair]
        return sb, [w.geometry() for w in others if shown(w)]

    def placeSB(self):
        """Place the scale bar.

        The bar can be wider than the room to the right of where it was
        left. This happens with a long length you typed, a pinned bar the zoom
        has grown, or a size near 100 percent. It is then drawn as far left
        as it must be to fit in the field. The saved position is kept, so a
        shorter bar goes back to it.

        The layout depends on the bar's size. A preview, a typed length or a
        zoom can change that size after the other groups were placed, so
        then every group is placed again from the new layout.
        """
        self.fitTypedLength()
        if self.layoutKey() == getattr(self, "_placed_key", None):
            # a new cap or zoom that leaves the bar's width can still change
            # the decade its label needs; placeGroups fits it otherwise
            self.fitPinnedLabel()
        if self.layoutKey() != getattr(self, "_placed_key", None):
            self.placeGroups()
        else:
            self.moveSB()
            self.fitAutoLabel()

    def fitTypedLength(self):
        """Draw a length you typed as typed if its bar leaves every group
        clear, else a decade shorter (sbTypedFit).

        A smaller window, a thicker bar, or numbers and ticks shown can leave
        it less room than when it was typed; it then steps a decade, as a
        zoom does, so its label still measures what is drawn. The typed
        length is kept, so it is drawn as typed again when the room comes
        back.

        When not even the shortest decade leaves every group clear, which
        takes a zoom far beyond any image, the bar is hidden instead, so it
        covers no button. It comes back by itself when the room does."""
        no_room = False
        if self.sb.override_length:
            room, decades = self.sbTypedFit(self.sb.override_length)
            no_room = decades is None
            if room != self.sb.override_room:
                self.sb.setOverride(self.sb.override_length, room)
        if no_room != self.sb_no_room:
            self.sb_no_room = no_room
            self.showSB()

    def fitPinnedLabel(self):
        """Draw a bar of a fixed length a decade shorter, or more, while its
        whole label at that length would cover a group (sbPinnedFit).

        The label of a long number is wider than its bar, and the widget is
        widened to it. The bar steps a decade, as a zoom does, until the
        widget leaves every group clear; when none does, it is drawn at its
        length and hidden (fitAutoLabel)."""
        fixed = self.sb.micron_length and not self.sb.override_length
        self.sb.setLabelDecades((self.sbPinnedFit() or 0) if fixed else 0)

    def fitAutoLabel(self):
        """Hide an automatic bar while its whole label has no room.

        The bar steps a decade shorter until its label fits its widget
        (ScaleBar.labelFit), or for a bar of a fixed length until the widget
        widened to its label leaves every group clear (fitPinnedLabel).
        Zoomed far out the number alone can be wider than any room
        the palette buttons leave, so the label would be cut off or cover a
        button; the bar is hidden instead, as a length you typed is. It comes
        back by itself when the room does, and the View menu is untouched."""
        too_wide = not self.sb.override_length and (
            self.sb.currentLength()[0] <= 0 or self.sb.width() > self.layout()["sb width"])
        if too_wide != self.sb_label_too_wide:
            self.sb_label_too_wide = too_wide
            self.showSB()

    def moveSB(self):
        """Move the bar to its spot in the layout, inside the field."""
        x, y = self.getButtonCoords("sb")
        field = self.mainwindow.field
        x = max(field.x(), min(x, field.x() + field.width() - self.sb.width()))
        self.sb.move(x, y)
        
    def resize(self):
        """Move the buttons to fit the main window."""
        # cheap and idempotent: a palette group rebuilt since the last pass
        # (the trace palette on a series change, the sliders on a B/C reset)
        # gets its right-click hide menu here
        self.installHideMenus()
        # the field may have changed width, and the bar's room is a share of
        # it; a no-op when unchanged. The layout depends on the bar's size, so
        # it is set before any group is placed: set after, the other groups
        # would keep the old layout.
        self.sb.setMaxPixelLength(self.sbWidth())
        self.placeGroups()

    def placeGroups(self):
        """Place every group from one layout, with the bar at its size now.

        When the layout has room only for a narrower bar, the bar is first
        given that room, as a smaller "Scale bar size" would, and the layout
        is worked out again for it. The stored size is unchanged, and the
        next resize offers the bar its whole share again. A length you typed
        is fitted first (fitTypedLength), so every road here (a resize, a
        palette group moved or reset, a new name or preset) refits it.
        """
        self.fitTypedLength()
        room = self.layout()["sb width"]
        if not self.sb_no_room and room < self.sb.width():
            self.sb.setMaxPixelLength(room)
        self.fitPinnedLabel()
        self.fitAutoLabel()
        self._placed_key = self.layoutKey()
        self.placeModeButtons()
        for i, pb in enumerate(self.palette_buttons):
            self.placePaletteButton(pb, i)
        self.placePaletteSideButtons()
        self.placeLabel()
        self.placeIncrementButtons()
        self.placeBCButtons()
        self.moveSB()

    def reset(self):
        """Reset the mouse palette when opening a new series."""
        mode = self.mainwindow.field.mouse_mode
        # a length you type lasts until another series opens; Options OK
        # and a palette import rebuild the palette on the same series
        override = None
        if self.mainwindow.series is self.series:
            override = self.sb.override_length
        self.close()
        self.__init__(self.mainwindow)
        if override:
            self.sb.setOverride(override, self.sbTypedFit(override)[0])
            self.placeSB()
        # the new buttons start on Pointer, but the field keeps its mode
        for name, (button, mouse_mode, _) in self.mode_buttons.items():
            button.setChecked(mouse_mode == mode)
            if mouse_mode == mode:
                self.selected_mode = name

    def close(self):
        """Close all buttons"""
        for bname in self.mode_buttons:
            button, _, __ = self.mode_buttons[bname]
            button.close()
        for pb in self.palette_buttons:
            pb.close()
        for b in self.palette_side_buttons:
            b.close()
        self.label.close()
        for b in self.inc_buttons:
            b.close()
        for b, s in self.bc_widgets:
            b.close()
            s.close()
        self.sb.close()
        
