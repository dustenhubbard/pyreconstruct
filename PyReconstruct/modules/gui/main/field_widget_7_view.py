import math

from PySide6.QtWidgets import (
    QInputDialog, 
)

from PyReconstruct.modules.constants.settings_domain import user_action
from PyReconstruct.modules.datatypes import Trace, Ztrace
from PyReconstruct.modules.calc import pixmapPointToField, distance
from PyReconstruct.modules.gui.dialog import QuickDialog
from PyReconstruct.modules.gui.utils import notify, bc_profile_label

from .field_widget_5_mouse import (
    CLOSEDTRACE, 
    OPENTRACE,
    ROI_BOX,
    ZTOOL,
)
from .field_widget_6_paint import FieldWidgetPaint
from .status_readout import SEPARATOR


def viewMissesBounds(window : list, bounds : tuple) -> bool:
    """Whether a view window and a bounding box share no area.

    A window that only touches an edge of the box shows none of it, so that
    counts as missing too.

        Params:
            window (list): the x, y, w, h of the field view
            bounds (tuple): min_x, min_y, max_x, max_y of the box
        Returns:
            (bool): True if the window shows no part of the box
    """
    wx, wy, ww, wh = tuple(window)
    min_x, min_y, max_x, max_y = bounds
    return (
        wx + ww <= min_x or wx >= max_x or
        wy + wh <= min_y or wy >= max_y
    )


class FieldWidgetView(FieldWidgetPaint):
    """
    VIEW FUNCTIONS
    --------------
    These are all the miscellaneous functions that are not directly
    called by signals in the GUI.
    """
    def toggleBlend(self):
        """Toggle blending sections."""
        self.blend_sections = not self.blend_sections
        self.generateView()
    
    def toggleRoiBox(self):
        """Turn ROI mode on or off.

        On picks the ROI mode tool, whose next click or drag in the field
        places the box. Off shows every trace again. Neither saves an undo
        state or marks the series modified: the box only changes what is drawn.
        """
        if not self.roi_box_on:
            self.mainwindow.mouse_palette.activateModeButton("ROI mode")
            return

        self.roi_box_on = False
        self.roi_box_center = None
        self.roi_follow_name = None
        self.roi_follow_from = None
        if self.mouse_mode == ROI_BOX:
            self.mainwindow.mouse_palette.activateModeButton("Pointer")
        self.generateView()

    def setRoiBoxOptions(self) -> bool:
        """Ask for the ROI mode tool's options, kept for the session: drag to
        draw the box or click to place one of the set size, the box's width
        and height, and the point a click places, the center or the
        upper-left corner. Opened by a right-click on the ROI mode tool.

        A placed box takes a new size at once and keeps the point its anchor
        names: its center, or its upper-left corner.

        An object named to follow (the selected trace's, offered first) turns
        the box on and centers it on that object on every section; a blank
        name ends following. With "Show all of any object that touches the
        box", every trace of such an object is shown on every section.

            Returns:
                (bool): True if the user confirmed the options
        """
        w, h = self.roi_box_size
        drag = self.roi_box_drag_draws
        center = self.roi_box_anchor != "corner"
        structure = [
            ["Place the box:"],
            [("radio",
                ("Drag to draw it, click to move it", drag),
                ("Click to place it at the set size", not drag),
            )],
            ["Width (μm):", (True, "float", w, (1e-6, 1e6))],
            ["Height (μm):", (True, "float", h, (1e-6, 1e6))],
            ["A click places the box's:"],
            [("radio",
                ("Center", center),
                ("Upper-left corner", not center),
            )],
            ["Follow this object (blank for none):"],
            [("combo", self.roiFollowChoices(), self.roiFollowOffer())],
            [("check", (
                "Show all of any object that touches the box, on every section",
                self.roi_keep_whole,
            ))],
        ]
        response, confirmed = QuickDialog.get(self, structure, "ROI mode")
        if not confirmed:
            return False
        new_size = (float(response[1]), float(response[2]))
        self.roi_box_drag_draws = response[0][0][1]
        self.roi_box_anchor = "center" if response[3][0][1] else "corner"
        follow = response[4] or None
        self.roi_keep_whole = response[5][0][1]
        if self.roi_box_center is not None and self.roi_box_anchor == "corner":
            # the upper-left corner stays where it is
            (cx, cy), (ow, oh) = self.roi_box_center, self.roi_box_size
            nw, nh = new_size
            self.roi_box_center = (cx - ow / 2 + nw / 2, cy + oh / 2 - nh / 2)
        self.roi_box_size = new_size
        self.roi_follow_from = None
        self.roi_follow_name = follow
        if follow is not None:
            self.roi_box_on = True
            # placed by placeFollowedRoiBox when the view is drawn
            self.roi_box_center = self.roi_box_center or (0.0, 0.0)
        if self.roiBox() is not None:
            self.generateView()
        else:
            self.update()
        return True

    def roiFollowChoices(self) -> list:
        """The object names the ROI mode box can follow, sorted."""
        return sorted(self.series.data["objects"])

    def roiFollowOffer(self) -> str:
        """The name the options dialog offers to follow: the followed one,
        else the selected trace's (the first, if several), else none."""
        if self.roi_follow_name is not None:
            return self.roi_follow_name
        selected = self.section.selected_traces
        return selected[0].name if selected else ""

    def roiBoxStatus(self) -> str:
        """The status-bar text for ROI mode, or None while it is off and its
        tool is not in use."""
        w, h = self.roi_box_size
        size = f"{w:g} x {h:g} μm"
        whole = ", whole objects" if self.roi_keep_whole else ""
        if self.roi_box_on and self.roi_follow_name is not None:
            text = f"ROI mode {size}{whole}, following {self.roi_follow_name}"
            if self.roi_follow_from not in (None, self.section.n):
                text += f" (not on this section; placed as on section {self.roi_follow_from})"
            return text
        if self.roi_box_on:
            return f"ROI mode {size}{whole}"
        if self.mouse_mode == ROI_BOX:
            point = "upper-left corner" if self.roi_box_anchor == "corner" else "center"
            if not self.roi_box_drag_draws:
                return f"ROI mode {size}: click to place its {point}"
            if point == "center":
                return f"ROI mode {size}: click or drag to place"
            return f"ROI mode {size}: drag, or click to place its {point}"
        return None

    def setViewMagnification(self, new_mag : float = None):
        """Set the scaling for the section view.
        
            Params:
                new_mag (float): the new magnification (pixels per micron)
        """
        if new_mag is None:
            new_mag, confirmed = QInputDialog.getText(
                self,
                "View Magnification",
                "Enter view magnification (pixels per micron):",
                text=str(round(1 / self.series.screen_mag, 6))
            )
            if not confirmed:
                return
            try:
                new_mag = float(new_mag)
            except ValueError:
                return
            # magnification must be a positive number; float() also takes
            # "nan", "inf" and overflow such as "1e309"
            if not math.isfinite(new_mag) or new_mag <= 0:
                return
        else:
            new_mag = 1 / new_mag
        
        self.setView(new_mag)
    
    def findContourDialog(self):
        """Open a dilog to prompt user to find contour."""
        contour_name, confirmed = QInputDialog.getText(
            self,
            "Find Contour",
            "Enter the contour name:",
        )
        if not confirmed:
            return
        self.findContour(contour_name)

    def updateStatusBar(self, trace : Trace = None):
        """Update status bar with useful information.

        The readout goes into the main window's permanent status-bar label, not
        into `statusbar.showMessage()`. `showMessage` posts a *temporary*
        message, and Qt blanks temporary messages whenever a status-tip event
        reaches the window: hovering any `QAction` sends one, and an action
        without a status tip sends an empty string, so moving the pointer from
        the field up to the menu bar used to wipe the readout until the pointer
        came back. A permanent widget is untouched by that, and it also stops
        this readout from destroying genuine transient notices posted with
        `showMessage` (the curation acknowledgment, for one) -- the two now sit side by
        side in the bar instead of overwriting each other.

        The first three parts are handed to the readout separately from the
        rest because each of them is its own clickable widget there; see
        `gui/main/status_readout.py`. `status_list` still holds the whole
        readout in order, because that is what `field_widget_1_base` builds
        when it has nothing else yet.

            Params:
                trace (Trace): optional trace to add to status bar
        """
        # display current section
        section = "Section: " + str(self.series.current_section)

        # display the alignment setting
        alignment = "Alignment: " + self.series.alignment

        # display the brightness/contrast setting
        bc_profile = "B/C Profile: " + bc_profile_label(
            self.series.bc_profile, self.section.bc_profiles
        )

        # display mouse position in the field
        x, y = pixmapPointToField(
            self.mouse_x,
            self.mouse_y,
            self.pixmap_dim,
            self.series.window,
            self.section.mag
        )
        position = "x = " + str("{:.4f}".format(x)) + ", "
        position += "y = " + str("{:.4f}".format(y))
        detail_list = [position]

        # say the box is on, so a user never wonders where the traces went
        roi_box_status = self.roiBoxStatus()
        if roi_box_status:
            detail_list.insert(0, roi_box_status)

        # display the distance between the current position and the last point if line tracing
        #
        # `self.current_trace` is checked as well as the flag: every caller that
        # empties `current_trace` today either clears `is_line_tracing` first or
        # runs in a mouse mode that never sets it, so the two are consistent, but
        # nothing enforces that and `self.current_trace[-1]` on an empty list is
        # an `IndexError` raised out of a paint event. Skipping the distance is
        # the right answer for a line trace with no points anyway.
        if self.is_line_tracing and self.current_trace:
            last_x, last_y = self.current_trace[-1]
            d = distance(last_x, last_y, self.mouse_x, self.mouse_y)
            d = d / self.scaling * self.section.mag
            dist = f"Line distance: {round(d, 5)}"
            detail_list.append(dist)
        elif trace is not None:
            if type(trace) is Trace:
                detail_list.append(f"Closest trace: {trace.name}")
            elif type(trace) is Ztrace:
                detail_list.append(f"Closest trace: {trace.name} (ztrace)")

        self.status_list = [section, alignment, bc_profile] + detail_list

        # `paintText` calls this from every paint event, so an unconditional
        # write meant a `setText` and a status-bar relayout per frame even when
        # not one character had changed. `setReadout` compares each part
        # against what is displayed, so the write is confined to the events
        # that actually move the readout -- and a mouse move, which is the
        # frequent one, now rewrites only the coordinates.
        readout = getattr(self.mainwindow, "status_readout", None)
        if readout is None:
            # a harness main window standing in for the real one, without the
            # permanent widget. Behave as the field always did.
            self.mainwindow.statusbar.showMessage(SEPARATOR.join(self.status_list))
        else:
            readout.setReadout(
                section, alignment, bc_profile, SEPARATOR.join(detail_list)
            )

    def ztraceDialog(self):
        """Opens a dialog to edit selected traces."""
        if not self.section.selected_ztraces:
            return
        
        # check only one ztrace selected
        first_ztrace, i = self.section.selected_ztraces[0]
        for ztrace, i in self.section.selected_ztraces:
            if ztrace != first_ztrace:
                notify("Please modify only one ztrace at a time.")
                return
        
        name = first_ztrace.name
        color = first_ztrace.color
        structure = [
            ["Name:", ("text", name)],
            ["Color:", ("color", color)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Set Attributes")
        if not confirmed:
            return
        
        # save the series state
        self.series_states.addState()
        
        new_name, new_color = response
        self.series.editZtraceAttributes(
            ztrace.name,
            new_name,
            new_color
        )

        self.updateData()

        self.generateView(generate_image=False)
    
    def setTracingTrace(self, trace : Trace):
        """Set the trace used by the pencil/line tracing/stamp.
        
            Params:
                trace (Trace): the new trace to use as refernce for further tracing
        """
        self.endPendingEvents()
        t = trace.copy()
        for c in "{}<>":  # increment characters
            t.name = t.name.replace(c, "")
        self.tracing_trace = t
    
    def setLeftHanded(self, left_handed=None):
        """Set the handedness of the user
        
            Params:
                left_handed (bool): True if user is left handed
        """
        if left_handed is not None:
            with user_action():
                self.series.setOption("left_handed", left_handed)
        else:
            with user_action():
                self.series.setOption("left_handed", self.mainwindow.lefthanded_act.isChecked())

        # adjust handedness of the cursor
        if (self.mouse_mode == OPENTRACE or
            self.mouse_mode == CLOSEDTRACE):
            cursor = self.pencil_l if self.series.getOption("left_handed") else self.pencil_r
            if cursor != self.cursor(): self.setCursor(cursor)
    
    def endPendingEvents(self):
        """End ongoing events that are connected to the mouse."""
        # A pending z-trace under the Ztool spans sections, so it stays open.
        # A line another tool started while a z-trace waits ends here.
        if self.is_line_tracing and not (
            self.is_z_tracing and self.mouse_mode == ZTOOL
        ):
            self.lineRelease(override=True)

        # A pointer drag is the other gesture that spans several events, and it
        # is the one whose callers reach here mid-gesture: the button can be held
        # while the wheel pages sections, while an undo runs, or while the tool
        # or palette trace changes under a shortcut. All of those invalidate the
        # drag, so it ends here rather than being committed later against
        # whatever the field has become (issue #108).
        self.cancelTraceMove()

        # a Shift+drag selects what a Delete then removes, so it ends too
        if self.outside_drag:
            self.cancelLasso() or self.dropPointerPress()
            self.outside_drag = None

        # an ROI box drag ends the same way, with the box as it was
        self.cancelRoiBoxDrag()

        # a trace press that was still a click is no longer one: its release
        # is handled as it was before the slow-click rule (see traceRelease)
        self.trace_click_pending = False
    
    # A lasso ends where its section changes, not in endPendingEvents, which
    # also runs when the Pointer or a palette trace is chosen: those keep it.
    def createField(self, series):
        self.endLasso()
        # nor does a line go on in the next series
        self.deactivateMouseBoundaryTimer()
        self.current_trace = []
        super().createField(series)

    def changeSection(self, new_section_num : int) -> None:
        self.endLasso()
        super().changeSection(new_section_num)

    def undoState(self, redo=False) -> None:
        self.endLasso()
        super().undoState(redo)

    def reload(self, clear_states=False) -> None:
        self.endLasso()
        super().reload(clear_states)

    def backspace(self):
        """Called when backspace OR Del is pressed: either delete traces or undo line trace."""
        if self.is_line_tracing and len(self.current_trace) > 1:
            self.current_trace.pop()
            self.update()
            
        elif self.is_scissoring:
            # backing a scissors cut down to one point cancels the cut, and
            # the trace it picked up goes back as it was
            self.cancelScissors()

        elif len(self.current_trace) == 1:
            self.is_line_tracing = False
            self.deactivateMouseBoundaryTimer()
            self.update()
            
        else:
            self.deleteTraces()
    
    def imageBounds(self):
        """The section image's bounding box in field coordinates.

            Returns:
                (tuple): min_x, min_y, max_x, max_y of the image after the
                    section transform, or None when no image is loaded
        """
        if not self.section_layer.image_found:
            return None

        tform = self.section.tform
        xvals = []
        yvals = []
        # get the field location of the image
        for p in self.section_layer.base_corners:
            x, y = [n*self.section.mag for n in p]
            x, y = tform.map(x, y)
            xvals.append(x)
            yvals.append(y)
        return min(xvals), min(yvals), max(xvals), max(yvals)

    def home(self):
        """Set the view to the image."""
        bounds = self.imageBounds()
        # check is an image has been loaded
        if bounds is None:
            return

        min_x, min_y, max_x, max_y = bounds
        self.series.window = [
            min_x,
            min_y,
            max_x - min_x,
            max_y - min_y
        ]
        self.generateView()

    def viewIsOffImage(self) -> bool:
        """Whether the view window misses the section image entirely.

        The reported case was a saved window of [-9.07, -0.94, 1, 1] on an
        image at the origin, which opened to a black field with the traces
        off screen as well. False when no image is loaded: a series without
        images is viewed by its traces, and that view is wherever the user
        left it.
        """
        bounds = self.imageBounds()
        if bounds is None:
            return False
        return viewMissesBounds(self.series.window, bounds)

    def viewIsOffTraces(self) -> bool:
        """Whether the view window misses every shown trace on the section.

        A trace counts as in view when its bounding box, after the section
        transform, shares any area with the window, which is the box the
        field draws it in. Hidden traces and traces of a hidden group are
        not drawn, so they do not count: a view over nothing but hidden
        traces shows a black field. A section with no shown traces is off
        traces.

        One pass over the section's points, the same mapping the trace
        layer uses, stopping at the first trace in view.
        """
        window = self.series.window
        tform = self.section.tform
        group_hidden = self.section.groupHiddenNames()
        for trace in self.section.tracesAsList():
            if trace.hidden or not trace.points or trace.name in group_hidden:
                continue
            points = tform.mapPointsArray(trace.points)
            bounds = (
                points[:, 0].min(), points[:, 1].min(),
                points[:, 0].max(), points[:, 1].max(),
            )
            if not viewMissesBounds(window, bounds):
                return False
        return True

    def viewShowsNothing(self) -> bool:
        """Whether the view window misses both the section image and every
        shown trace on the section, so the field is black.

        A view that shows traces outside the image is one the user may have
        chosen, since the 3D scene's double-click writes a one-micron view
        at the point clicked, so it is not treated as lost.
        """
        return self.viewIsOffImage() and self.viewIsOffTraces()

    def moveTo(self, snum : int, x : float, y : float):
        """Move to a specified section number and coordinates (used from 3D scene).
        
            Params:
                snum (int): the section number to move to
                x (int): the x coordinate to focus on
                y (int): the y coordinate to focus on
        """
        # check for section number
        if snum not in self.series.sections:
            return

        # A gesture still open ends first, as paging does
        # (MainWindow.changeSection). This is the one jump that reaches the
        # field's changeSection without going through there, and a scissors
        # cut left open across it belonged to the section the field has left:
        # the next save backed it out into the section on screen, and wrote
        # the one it came from without the trace. Within the section the view
        # still moves, and the cut's points are pixels of the view it was
        # open in, so it ends here too rather than landing where those pixels
        # point afterwards.
        self.endPendingEvents()

        # Through the main window, as paging goes, so the section being left
        # is saved first. The field holds one section besides the one on
        # screen, and the field's own changeSection drops the older of the
        # two: called here directly, a second jump threw away the unsaved
        # edits of the section two jumps back.
        if self.series.current_section != snum:
            self.mainwindow.changeSection(snum)
        
        # set one micron diameter around object
        self.series.window = [x-0.5, y-0.5, 1, 1]

        self.generateView()
    
    def changeBCProfile(self, new_profile):
        """Change the brightness/contrast profile for the series.
        
            Params:
                new_profile (str): the name of the profile to switch to
        """
        self.series.bc_profile = new_profile

        # update palette and tables
        self.mainwindow.mouse_palette.updateBC()
        self.table_manager.updateSections(self.series.sections.keys())

        self.generateView()
    
    def setView(self, mag : float):
        """Set the scaling value for the view.
        
            Params:
                scaling (float): the new scaling value
        """
        # calculate the scaling factor for the magnification
        factor = mag * self.series.screen_mag

        # reset the window; a scale that rounds to zero, or that would make
        # the window infinite or empty, leaves it as it is
        w, h = self.series.window[2], self.series.window[3]
        if not math.isfinite(factor) or factor <= 0:
            return
        new_w, new_h = w / factor, h / factor
        if not all(math.isfinite(v) and v > 0 for v in (new_w, new_h)):
            return
        self.series.window[0] += (w - new_w) / 2
        self.series.window[1] += (h - new_h) / 2
        self.series.window[2] = new_w
        self.series.window[3] = new_h

        self.generateView()

    def configureHoverColumns(self):
        """Open dialog to configure which columns appear in hover tooltip."""
        from PyReconstruct.modules.gui.dialog.hover_columns import HoverColumnsDialog

        columns, confirmed = HoverColumnsDialog(self, self.hover_columns).exec()
        if confirmed and columns != self.hover_columns:
            self.hover_columns = columns
            with user_action():
                self.series.setOption("hover_columns", columns)
            self.mainwindow.seriesModified(self.series.modified)
