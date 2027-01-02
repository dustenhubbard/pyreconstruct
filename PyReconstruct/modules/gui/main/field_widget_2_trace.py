import math
from contextlib import contextmanager
from typing import List, Union

from .context_menu_list import get_context_menu_list_trace

from PySide6.QtWidgets import QInputDialog

from PyReconstruct.modules.datatypes import Trace, Flag, Points, Ztrace
from PyReconstruct.modules.datatypes.section import putBackJob
from PyReconstruct.modules.datatypes.trace import copyObjDefaults
from PyReconstruct.modules.gui.dialog import (
    QuickDialog,
    FlagDialog,
    TraceDialog,
    ShapesDialog,
    ObjectGroupDialog,
    CopyToSectionsDialog,
    format_copy_result,
    format_delete_result,
)
from PyReconstruct.modules.gui.utils import notify
from PyReconstruct.modules.calc import (
    pixmapPointToField,
    getExterior, 
    mergeTracesInField, 
    MergeLosesArea,
    reducePoints,
    cutTraces,
    uncuttable_closed_traces,
)
from PyReconstruct.modules.gui.table import (
    TraceTableWidget,
    ZtraceTableWidget
)

from .field_widget_1_base import FieldWidgetBase


# what X says when focus mode would start with nothing selected
FOCUS_NOTHING_SHOWN = (
    "None of this object's traces are shown, so focus mode has nothing to "
    "select."
)


def heldSectionNotice(series, n : int) -> str:
    """What an edit refused on a held copy of section n says
    (refuseHeldSection)."""
    after = "the failed import" if putBackJob(series, n) == "import" else "it tried to undo a new alignment"
    return (
        f"Section {n} cannot be edited. PyReconstruct could not read it again "
        f"after {after}.\n\n"
        f"To read it again, go to two other sections and then back to section {n}."
    )


def flagShownBy(show_flags : str, flag : Flag) -> bool:
    """Whether the flag display `show_flags` ("all", "unresolved" or "none")
    shows `flag`. The one rule for findFlag and flagShown: a flag the display
    hides must not be selected."""
    return show_flags == "all" or (
        show_flags == "unresolved" and not flag.resolved
    )


def traceOnSection(trace : Trace, section) -> bool:
    """Whether the section holds this very trace, not one that looks like it."""
    return any(t is trace for t in section.contours.get(trace.name, []))


def refuseHeldSection(field) -> bool:
    """Refuse an edit to the section the field shows while it is a held copy.

    A held copy was read before a failed trace import put the section's file
    back, and could not be read again (Section.predatesPutBack). It may still
    hold what the import wrote, and Save does not write it. So an edit on it
    is refused before it changes anything: the section, the series data, the
    history or the undo history. Once the section is read again, edits work
    as usual.

    The one check, made where the edits meet before they change anything:
    every field interaction (field_interaction), every change to trace data
    (FieldWidgetTrace.refuseLockedTraces, which the menus, the keyboard and
    the pointer reach), the press of a mouse tool that changes the section
    (FieldWidget.mousePressEvent), every transform or brightness/contrast
    change (FieldWidgetData.prepareProfileAdjustment) and Undo
    (MainWindow.undo). SeriesStates.commitSection, undoSection and
    Section._addLog still leave the undo history, the series data and the
    history alone for a held copy, should an edit reach one another way.

    A function of the field rather than a method, like endOperation: it
    reads only the section shown, so a field without one, or with a section
    that keeps no put-back count, is never refused.

    Says why once per operation: inner refusals of one operation (each
    trace of a paste or an import) say nothing more.

        Params:
            field: the field widget the edit is made in
        Returns:
            (bool): True if the edit was refused
    """
    section = getattr(field, "section", None)
    predates = getattr(section, "predatesPutBack", None)
    if predates is None or predates() is not True:
        return False
    inner = getattr(field, "interaction_depth", 0) > 0
    if not (inner and getattr(field, "held_notice_shown", False)):
        notify(heldSectionNotice(field.series, section.n))
    field.held_notice_shown = inner
    return True


def endOperation(field, modified : bool):
    """Finish the outermost field operation: apply the ROI box's selection
    rule once to the finished geometry, and say if a trace it made is
    outside the box.

        Params:
            modified (bool): True if the operation itself saved and drew
    """
    # the next operation refused on a held copy says so again
    field.held_notice_shown = False
    inner, field.inner_modified = field.inner_modified, False
    if not modified and inner:
        # an inner interaction that saved (each stamp, pasted or imported
        # trace) drew before the rule applied: draw once more
        field.generateView()
    elif not modified:
        field.dropSelectedOutsideRoiBox()
    settleNewTraces(field)


def settleNewTraces(field):
    """Say so when a trace a field operation just made is outside the ROI
    box, so it is not shown or selected (the last dropSelectedOutsideRoiBox
    decided it), then forget the traces just made."""
    made, field.new_traces = field.new_traces, []
    if any(t in field.roi_dropped for t in made):
        field.mainwindow.statusBar().showMessage(
            "The new trace is outside the ROI mode box, so it is not shown or selected.",
            8000
        )

class FieldWidgetTrace(FieldWidgetBase):
    """
    TRACE FUNCTIONS
    ---------------
    All of the field widget functions related to editing traces, ztraces, and flags in the field.
    """

    # FIND FUNCTIONS

    def findTrace(self, trace_name : str, index : int = 0) -> None:
        """Focus the window view on a given trace.
        
            Params:
                trace_name (str): the name of the trace to focus on
                index (int): find the nth trace on the section
        """
        # check if the trace exists
        if trace_name not in self.section.contours or self.section.contours[trace_name].isEmpty():
            return
        try:
            trace = self.section.contours[trace_name][index]
        except IndexError:
            return

        # a trace outside the ROI box is not drawn: there is nothing to find
        if not self.inRoiBox(trace):
            return
        
        # set the window to frame the object
        tform = self.section.tform
        min_x, min_y, max_x, max_y = trace.getBounds(tform)
        range_x = max_x - min_x
        range_y = max_y - min_y
        self.series.window = [min_x - range_x/2, min_y - range_y/2, range_x * 2, range_y * 2]

        # Set the trace as the only selected trace. A trace the field does not
        # draw is not selected, nor is one hidden by itself, even while Show
        # all draws it. A locked object's trace is, the same as anywhere else
        # (lock guards edits, not selection).
        self.section.selected_traces = self.drawnTraces([] if trace.hidden else [trace])

        self.generateView()
    
    def findContour(self, contour_name : str) -> None:
        """Focus the window view on a given trace.
        
            Params:
                contour_name (str): the name of the contour to focus on
        """
        # check if contour exists
        if contour_name not in self.section.contours or self.section.contours[contour_name].isEmpty():
            return
        
        # # get the minimum window requirements (1:1 screen to image pixels)
        # min_window_w = self.section.mag * self.section_layer.pixmap_dim[0]
        # min_window_h = self.section.mag * self.section_layer.pixmap_dim[1]
        
        # get the bounds of the contour and set the window; with the ROI box
        # on, only the traces inside it, which are the ones drawn
        contour = self.section.contours[contour_name]
        traces = [trace for trace in contour.getTraces() if self.inRoiBox(trace)]
        if not traces:
            return
        tform = self.section.tform
        vals = [trace.getBounds(tform) for trace in traces]
        
        min_x = min([v[0] for v in vals])
        min_y = min([v[1] for v in vals])
        max_x = max([v[2] for v in vals])
        max_y = max([v[3] for v in vals])
        
        range_x = max_x - min_x
        range_y = max_y - min_y

        # Get values of image (if exists) in order to figure out what 100% zoom means

        if self.section_layer.image_found:

            # This should probably be a stand alone function
            # It is used vertbatim in home method below
        
            tform = self.section.tform
            xvals = []
            yvals = []
        
            # get the field location of the image
            for p in self.section_layer.base_corners:
            
                x, y = [n * self.section.mag for n in p]
                x, y = tform.map(x, y)
                xvals.append(x)
                yvals.append(y)

            max_img_dist = max(xvals + yvals)

        else: # default to some arbitrary large size

            max_img_dist = 50

        zoom = self.series.getOption("find_zoom")

        new_range_x = range_x + ((100 - zoom)/100 * (max_img_dist - range_x))
        new_range_y = range_y + ((100 - zoom)/100 * (max_img_dist - range_y))

        new_x = min_x - ( (new_range_x - range_x) / 2 )
        new_y = min_y - ( (new_range_y - range_y) / 2 )

        # # check if minimum requirements are met
        # if new_range_x < min_window_w:
        #     new_x -= (min_window_w - new_range_x) / 2
        #     new_range_x = min_window_w
        # elif new_range_y < min_window_h:
        #     new_y -= (min_window_h - new_range_y) / 2
        #     new_range_y = min_window_h
        
        self.series.window = [
            
            new_x,
            new_y,
            new_range_x,
            new_range_y
            
        ]

        # select the traces the field draws, but none hidden by itself, even
        # while Show all draws it
        self.section.selected_traces = self.drawnTraces([t for t in traces if not t.hidden])

        self.generateView()
    
    def pointFindWindow(self, x : float, y : float) -> list:
        """The view window that Find centers on one point of the field.

        Measure the span of the aligned image, so moving the image
        relative to the origin does not change the zoom. Without an
        image use the same default size as Find flag.
        """
        bounds = self.imageBounds()
        span = 50
        if bounds is not None:
            left, bottom, right, top = bounds
            span = max(right - left, top - bottom) or span

        zoom = self.series.getOption("find_zoom")
        # modifier for points: cap at 99% zoom
        if zoom > 99:
            zoom = 99
        side = span * ((100 - zoom) / 100)
        return [x - side / 2, y - side / 2, side, side]

    def findZtracePoint(self, ztrace : Ztrace, index : int) -> bool:
        """Center the view on one point of a z-trace and select the point.

        The point must be on the section on screen. Its stored x and y are
        section coordinates, so the section's transform maps it into the
        field, as the trace layer does when it draws the point.

        The point is selected only where the field draws it. Focus mode
        draws no z-traces, so there the selection is the focused object's
        traces on this section and nothing else (selectFocusedObject): the
        next nudge cannot move a point, flag or other object that is not on
        the screen.

            Params:
                ztrace (Ztrace): the z-trace, as the series holds it
                index (int): the index of the point in ztrace.points
            Returns:
                (bool): True if the view moved to the point
        """
        if not 0 <= index < len(ztrace.points):
            return False
        x, y, snum = ztrace.points[index]
        if snum != self.section.n:
            return False

        self.series.window = self.pointFindWindow(*self.section.tform.map(x, y))

        if self.focus_mode:
            # the focused object only; z-traces and flags are hidden
            self.selectFocusedObject()
        else:
            # the point becomes the only selection, if z-traces are shown
            self.section.deselectAllTraces()
            if self.ztracePointDrawn(ztrace, index):
                self.section.selected_ztraces = [(ztrace, index)]

        self.generateView()
        return True

    def findFlag(self, flag : Flag):
        """Find a flag on the current section"""
        # check if flag exists
        found = False
        for f in self.section.flags:
            if flag.equals(f):
                flag = f
                found = True
        if not found:
            return
        
        # # get the minimum window requirements (1:1 screen to image pixels)
        # min_window_w = self.section.mag * self.section_layer.pixmap_dim[0]
        # min_window_h = self.section.mag * self.section_layer.pixmap_dim[1]
        
        # get the bounds of the contour and set the window
        tform = self.section.tform
        x, y = tform.map(flag.x, flag.y)
        
        min_x = max_x = x
        min_y = max_y = y
        
        range_x = max_x - min_x
        range_y = max_y - min_y

        # Get values of image (if exists) in order to figure out what 100% zoom means

        if self.section_layer.image_found:

            # This should probably be a stand alone function
            # It is used vertbatim in home method below
        
            tform = self.section.tform
            xvals = []
            yvals = []
        
            # get the field location of the image
            for p in self.section_layer.base_corners:
            
                x, y = [n * self.section.mag for n in p]
                x, y = tform.map(x, y)
                xvals.append(x)
                yvals.append(y)

            max_img_dist = max(xvals + yvals)

        else: # default to some arbitrary large size

            max_img_dist = 50

        zoom = self.series.getOption("find_zoom")

        # modifier for flags: cap at 99% zoom
        if zoom > 99:
            zoom = 99

        new_range_x = range_x + ((100 - zoom)/100 * (max_img_dist - range_x))
        new_range_y = range_y + ((100 - zoom)/100 * (max_img_dist - range_y))

        new_x = min_x - ( (new_range_x - range_x) / 2 )
        new_y = min_y - ( (new_range_y - range_y) / 2 )

        # # check if minimum requirements are met
        # if new_range_x < min_window_w:
        #     new_x -= (min_window_w - new_range_x) / 2
        #     new_range_x = min_window_w
        # elif new_range_y < min_window_h:
        #     new_y -= (min_window_h - new_range_y) / 2
        #     new_range_y = min_window_h
        
        self.series.window = [
            
            new_x,
            new_y,
            new_range_x,
            new_range_y
            
        ]

        # if the flag is an import conflict, hide everything except the
        # conflict traces. Not on a held copy: `hidden` is trace data, which a
        # held copy keeps as it is (refuseHeldSection), so the visit only
        # goes to the flag there
        predates = getattr(self.section, "predatesPutBack", None)
        held = predates is not None and predates() is True
        if flag.name.startswith("import-conflict_") and not held:
            flag_cname = flag.name[flag.name.find("_")+1:]
            for cname, contour in self.section.contours.items():
                for trace in contour:
                    # mark=False: the visit itself marks no contour as
                    # changed. check=False: a row that differed before must
                    # not stop the visit halfway
                    self.section.setTraceAttribute(
                        trace, "hidden", cname != flag_cname,
                        check=False, mark=False
                    )

        # set the selected flags: only a flag the field draws
        if self.flagDrawn(flag):
            self.section.selected_flags = [flag]

        self.generateView()

    # SELECT FUNCTIONS
    
    def selectTrace(self, trace : Trace):
        """Select/deselect a single trace.
        
            Params:
                trace (Trace): the trace to select
        """
        ## Disable if trace layer hidden
        if self.hide_trace_layer:
            return
        
        if not trace:
            return

        ## Remove trace is already selected
        if trace in self.section.selected_traces:
            self.section.selected_traces.remove(trace)
                
        # The trace comes from the press, so another section may be shown by
        # the release. Selected there, an arrow key moved it on both sections.
        elif traceOnSection(trace, self.section):
            self.section.addSelectedTrace(trace)

        self.generateView(generate_image=False)
    
    def selectTraces(self, traces : list[Trace], ztraces_i : list):
        """Select/deselect a set of traces.
        
            Params:
                traces (list[Trace]): the traces to select
        """
        # disable if trace layer is hidden
        if self.hide_trace_layer:
            return

        for trace in traces:
            if trace not in self.section.selected_traces:
                self.section.addSelectedTrace(trace)
                
        for ztrace_i in ztraces_i:
            if ztrace_i not in self.section.selected_ztraces:
                self.section.selected_ztraces.append(ztrace_i)
            
        self.generateView(generate_image=False)
    
    def chosenOutsideGroups(self) -> dict:
        """The object groups chosen for a Shift+drag that still exist.

        A group keeps its set of members in memory for as long as it lives. A
        group made by a rename or after a delete has another set, and so has
        each group after an undo that puts the groups back. A group that only
        has the name of a chosen one therefore does not count.

            Returns:
                (dict): group name -> its set of members
        """
        groups = self.series.object_groups.groups
        return {g: m for g, m in self.outside_groups.items() if groups.get(g) is m}

    def outsideGroupObjects(self) -> set:
        """The objects a Shift+drag selects from. Asks for their groups if none
        is chosen or a chosen one no longer exists.

            Returns:
                (set): the object names, empty if there is no answer
        """
        groups = self.series.object_groups.groups.copy()
        if not groups:
            notify("Shift+drag selects from object groups. This series has none.")
            return set()

        chosen = self.chosenOutsideGroups()
        if not chosen or len(chosen) < len(self.outside_groups):
            drag = self.outside_drag
            response, confirmed = QuickDialog.get(
                self,
                [["Select traces outside the area from these object groups:"],
                 [(True, "multicombo", list(groups), list(chosen))]],
                "Select Outside",
            )
            # the drag can end, or a redraw fail, while the question is open
            if not confirmed or self.series.picture_out_of_date:
                return set()
            if self.outside_drag is not drag or drag[0] is not self.section:
                return set()
            chosen = self.outside_groups = {g: groups[g] for g in response[0]}

        return set().union(*chosen.values())

    def selectTracesOutside(self, pix_poly : list):
        """Select the traces that show in the field outside an area.

        Only the traces of the chosen object groups are considered. The result
        replaces the selection. While that selection is unchanged, a further
        area is added to the ones before it, and the result is worked out
        again: the traces that show now, outside every area.

            Params:
                pix_poly (list): the area, as screen points
        """
        if self.series.picture_out_of_date:
            return

        section = self.section
        area = [] if self.hide_trace_layer else self.section_layer.areaOnSection(pix_poly)
        names = area and self.outsideGroupObjects()
        if not names:
            return

        areas = [area]
        selection = (section.selected_traces, section.selected_ztraces, section.selected_flags)
        if self.outside_areas:
            before, left, earlier = self.outside_areas
            if before is section and left == selection:
                areas = earlier + areas
        outside = self.section_layer.tracesOutsideAreas(areas, names)

        section.deselectAllTraces()
        for trace in outside:
            section.addSelectedTrace(trace)
        self.outside_areas = (section, (section.selected_traces.copy(), [], []), areas)
        self.generateView(generate_image=False)

    def selectZtrace(self, ztrace_i : tuple):
        """Select/deselect a single ztrace point.
        
            Params:
                ztrace_i (tuple): the ztrace, index of point selected
        """
        # disbale if trace layer is hidden
        if self.hide_trace_layer:
            return

        # check if ztrace point has been selected
        if ztrace_i in self.section.selected_ztraces:
            self.section.selected_ztraces.remove(ztrace_i)
        elif self.ztracePointDrawn(*ztrace_i):
            # a point the field does not draw is not selected: an arrow key
            # would move it unseen. The point comes from the press, so
            # Show z-traces or the section may have changed before release
            self.section.selected_ztraces.append(ztrace_i)

        self.generateView(generate_image=False)

    def ztracePointDrawn(self, ztrace : Ztrace, index : int) -> bool:
        """Whether the field draws point `index` of `ztrace`: the series
        holds this z-trace, the point is on the displayed section, the trace
        layer is shown, focus mode is off (it draws no z-traces) and
        Show z-traces is on."""
        return (
            self.series.ztraces.get(ztrace.name) is ztrace
            and 0 <= index < len(ztrace.points)
            and ztrace.points[index][2] == self.section.n
            and not self.hide_trace_layer and not self.focus_mode
            and bool(self.series.getOption("show_ztraces"))
        )

    def selectFlag(self, flag : Flag):
        """Select/deselect a single flag.
        
            Params:
                flag (Flag): the flag to select
        """
        # check if flag has been selected
        if flag in self.section.selected_flags:
            self.section.selected_flags.remove(flag)
        elif any(f is flag for f in self.section.flags) and self.flagDrawn(flag):
            # a flag the field does not draw (focus mode, the hidden layer,
            # the Show flags choice) is not selected: an arrow key would
            # move it unseen. Nor is one from another section: a click
            # pressed before a page and released after it carries the flag
            # it pressed, which the field left behind (as editFlag checks)
            self.section.selected_flags.append(flag)
        else:
            return
        
        self.generateView(generate_image=False)

    def flagShown(self, flag : Flag) -> bool:
        """Whether the series' flag display (`show_flags`) shows `flag`."""
        return flagShownBy(self.series.getOption("show_flags"), flag)

    def flagDrawn(self, flag : Flag) -> bool:
        """Whether the field draws `flag`: the trace layer is shown, focus
        mode is off (it draws no flags) and `show_flags` shows it."""
        return (
            not self.hide_trace_layer and not self.focus_mode
            and self.flagShown(flag)
        )

    def deselectFlags(self):
        """Deselect the flags on both sections the field holds.

        Called when the flag display changes. A flag the new setting hides
        cannot be seen or clicked, so it must not stay selected: an arrow key
        would move it with the visible selection. The held (B) section counts
        too, since paging back swaps it in with its selection.
        """
        for section in (self.section, self.b_section):
            if section is not None:
                section.selected_flags = []
    
    # FIELD FUNCTIONS
    
    def toggleHideAllTraces(self):
        """Hide the trace layer."""
        if not self.hide_trace_layer:
            # hiding deselects the flags and z-trace points below: a drag
            # carrying them goes back whole rather than moving only the rest
            self.abandonTraceMove("Hiding all traces ends a drag.")
        self.hide_trace_layer = not self.hide_trace_layer
        if self.hide_trace_layer:
            if self.show_all_traces:
                # Hide all ends Show all too
                self.show_all_traces = False
                self.deselectUnshownTraces()
            # remove hidden traces that were selected (iterate a snapshot so
            # removing one doesn't skip the next selected trace)
            for trace in self.section.selected_traces.copy():
                if trace.hidden:
                    self.section.selected_traces.remove(trace)
            # the hidden layer draws no flags or z-traces, on either section
            # the field holds: a selected one would move with an arrow key
            for section in (self.section, self.b_section):
                if section is not None:
                    section.selected_flags = []
                    section.selected_ztraces = []
        self.generateView()

    def toggleFocusMode(self):
        """Toggle focus mode."""

        if not self.focus_mode:

            if self.section.selected_traces:

                # Focus mode needs one of the object's traces to edit. With
                # none of them drawn (Hide all keeps a selection), it would
                # start with nothing selected: the next arrow key would move
                # the section, and a focus-mode click would give a trace the
                # previous focused object's name. So it is refused before the
                # tool, a drag, the selection, focus or the clipboard changes.
                name = self.section.selected_traces[-1].name
                if not self.focusEntryTraces(name):
                    notify(FOCUS_NOTHING_SHOWN)
                    return

                # focus mode deselects the flags and z-trace points below: a
                # drag carrying them goes back whole rather than moving only
                # the focused traces
                self.abandonTraceMove("Entering focus mode ends a drag.")

                ## Force switch to pointer mode
                self.mainwindow.mouse_palette.activateModeButton("Pointer")

                # The switch finishes a trace being drawn. The new trace is
                # selected last, and its automatic merge deletes the traces
                # it joins, so the object and its traces are read again from
                # the section as it is now: a deleted trace left selected
                # would stop the next nudge partway.
                if self.section.selected_traces:
                    name = self.section.selected_traces[-1].name
                traces = self.focusEntryTraces(name)
                if not traces:
                    # What the switch left selected can be a trace the field
                    # does not draw: a box that follows the object moves
                    # when the drawing ends. Keep only the traces the
                    # next nudge would move in sight, box included: inside a
                    # field operation the redraw leaves the box rule for later.
                    live = {id(t) for t in self.section.tracesAsList()}
                    self.section.selected_traces = [
                        t for t in self.drawnTraces(self.section.selected_traces)
                        if id(t) in live and self.inRoiBox(t)
                    ]
                    self.generateView()
                    notify(FOCUS_NOTHING_SHOWN)
                    return

                self.focus_mode = name

                # the object's traces that focus mode draws, and nothing
                # else: a hidden trace, flag or z-trace point would move
                # unseen with the next nudge
                self.section.selected_traces = traces
                self.section.selected_ztraces = []
                self.section.selected_flags = []

                self.generateView()
                self.copy()  # copy traces to paste attributes

            else:

                notify("Please select at least one trace in the field.")
                self.focus_mode = False

        else:

            self.focus_mode = False
            self.generateView()
    
    # no field_interaction decorator: this function is able to override the
    # disabled trace layer. The unhide itself is one (_unhideAll)
    def unhideAllTraces(self):
        """Unhide every trace on the section."""
        # every trace on the section, the ones outside the ROI box too
        if self.refuseWhileRoiBox():
            return
        if self.hide_trace_layer:
            self.hide_trace_layer = False
        self._unhideAll()
    
    def toggleShowAllTraces(self):
        """Toggle show all traces regardless of hiding status."""
        self.show_all_traces = not self.show_all_traces
        if self.show_all_traces:
            self.hide_trace_layer = False
        else:
            # deselect the traces Show all was drawing, on both sections the
            # field holds: hidden ones and those of an object in a hidden
            # group, which the next nudge would move unseen
            self.deselectUnshownTraces()
        self.generateView()
    
    def toggleHideImage(self):
        """Toggle hide the image from view."""
        self.hide_image = not self.hide_image
        self.generateView(generate_traces=False)

    def chooseVesicleMap(self):
        """Ask for a vesicle map and show it over the image."""
        self.vesicle_map.choose()

    def toggleVesicleMap(self):
        """Show or hide the vesicle map."""
        self.vesicle_map.toggle()

    def deselectAllTraces(self):
        self.outside_areas = None  # the next Shift+drag starts over
        # disable if trace layer is hidden
        if self.zarr_layer:
            self.zarr_layer.deselectAll()
            self.generateView(generate_image=False)
        if not self.hide_trace_layer:
            self.section.deselectAllTraces()
            self.generateView(generate_image=False)
    
    def selectAllTraces(self):
        """Select every trace the field shows, and nothing else."""
        # disable if trace layer is hidden
        if self.hide_trace_layer:
            return
        self.section.selectAllTraces()
        # a selected trace that isn't drawn would move unseen with an arrow key
        self.section.selected_traces = self.drawnTraces(
            self.section.selected_traces
        )
        self.generateView(generate_image=False)

    def invertTraceSelection(self):
        """Invert which traces are selected on the current section."""
        # disable if trace layer is hidden
        if self.hide_trace_layer:
            return
        self.section.invertTraceSelection(include_hidden=self.show_all_traces)
        self.generateView(generate_image=False)

    def refuseWhileRoiBox(self) -> bool:
        """Refuse a command that acts on whole objects, the whole section or
        the series while the ROI box is on: it would reach traces the box
        hides.

            Returns:
                (bool): True if the command was refused
        """
        if not self.roi_box_on:
            return False
        notify("Turn off ROI mode first.")
        return True

    ############################################################################
    ## The lock check ##########################################################
    ############################################################################

    def refuseLockedTraces(self, traces : list) -> bool:
        """Refuse an operation that would change a locked object's trace data.

        The one lock check behind every field operation that adds, deletes or
        modifies traces. Returns True if the operation must not proceed, and
        tells the user why before it does: a silent refusal reads as a broken
        shortcut.

        All-or-nothing on a mixed selection, which is what `trace_function`,
        `object_function` and `deleteContours` already do: one locked object
        refuses the whole operation rather than quietly performing it on the
        rest, so the user cannot end up with half an edit applied.

        Not to be confused with `notifyLocked`, which asks whether to unlock
        and is used by the trace-list context-menu actions
        (`TraceTableWidget.itemChanged`/`getSelected`) -- there, unlocking and
        proceeding is the point, since the list is the only way to act on a
        locked row. The mouse gestures (`scissorsPress`, and the tracing-mode
        gate in `mousePressEvent`) use this same notify-and-stop idiom inline
        rather than asking, since a gesture is not a considered "act on this
        row" choice the way a list selection is.

        A held copy refuses the operation first, whatever the traces
        (refuseHeldSection): a move of z-trace points alone comes here with
        no traces.

            Params:
                traces (list): the traces the operation would change
            Returns:
                (bool): True if the operation was refused
        """
        if refuseHeldSection(self):
            return True

        for name in set(t.name for t in traces):
            if self.series.getAttr(name, "locked"):
                notify(
                    "Cannot modify locked objects.\n"
                    "Please unlock before modifying."
                )
                return True

        return False

    def refuseLockedDestination(self, name : str) -> bool:
        """Refuse a rename that would move traces INTO a locked object.

        The other half of `refuseLockedTraces`, which only ever looks at the
        objects the selected traces are in right now. A rename has a second
        object: the one the traces land in. Renaming an unlocked object's trace
        to a locked object's name passes every source-side check and still adds
        a trace to the locked object, which is exactly the mutation lock exists
        to prevent.

        Scoped to the destination NAME and nothing else, because the lock rule
        is narrow: locking guards quantitative data (traces added, deleted or
        modified) and never selection, color or visibility. A rename that leaves
        the name alone is a color/tag edit and is not this function's business,
        so callers pass `None` through untouched.

        Same message and same all-or-nothing shape as `refuseLockedTraces`: one
        locked destination refuses the whole operation rather than renaming part
        of the selection, and the user is told why. A silent refusal reads as a
        broken command.

            Params:
                name (str): the name the traces would be renamed to (None or ""
                    when the operation is not renaming anything)
            Returns:
                (bool): True if the operation was refused
        """
        if not name:
            return False

        if self.series.getAttr(name, "locked"):
            notify(
                "Cannot modify locked objects.\n"
                "Please unlock before modifying."
            )
            return True

        return False

    ############################################################################
    ## Interactions only accessible through the field ##########################
    ############################################################################

    def field_interaction(fn):
        """Decorator for most basic field interactions.
        
        Check if the trace layer is hidden. If action performed, save the state
        and generate the view.
        
        The function this is decorating MUST return a modified bool: True if
        section modified, False if not.

        """
        def wrapper(self, *args, **kwargs):
            
            if self.hide_trace_layer:
                return False

            # a held copy takes no edit (refuseHeldSection)
            if refuseHeldSection(self):
                return False

            # the ROI box's selection rule waits while an interaction is
            # under way (each trace of a paste, a grid, a cut or a merge is
            # one inside another), then applies once to the finished geometry
            depth = self.interaction_depth
            self.interaction_depth = depth + 1
            try:
                modified = fn(self, *args, **kwargs)
            finally:
                self.interaction_depth = depth

            if modified:
                
                self.saveState()
                self.generateView()

            if depth:
                self.inner_modified = self.inner_modified or bool(modified)
            else:
                endOperation(self, modified)
            
            return modified

        return wrapper
    
    @contextmanager
    def fieldOperation(self):
        """Make the field interactions in this block one user operation, for
        a caller that is not one itself (a .roi import, a draw and its
        auto-merge): the ROI box's selection rule waits, then applies once to
        the finished geometry. Each inner interaction still saves its own
        undo state."""
        depth = self.interaction_depth
        self.interaction_depth = depth + 1
        try:
            yield
        finally:
            self.interaction_depth = depth
        if not depth:
            endOperation(self, False)

    @field_interaction
    def _unhideAll(self):
        """The edit of unhideAllTraces, once the trace layer is shown."""
        return self.section.unhideAllTraces()

    @field_interaction
    def newTrace(
            self,
            trace_points : list,
            base_trace : Trace,
            points_as_pix=True,
            closed=True,
            reduce_points=True,
            log_event=True,
            simplify=False
    ):
        """Create a new trace from pixel coordinates.
        
            Params:
                trace_points (list): coordinates for the new trace
                base_trace (Trace): the trace containing the desired attributes
                points_as_pix (bool): True if points provided are in screen pixel coords (False if field coords)
                closed (bool): whether or not the new trace is closed
                reduce_points (bool): True if points should be simplified
                simplify (bool): True if points should be further simplifed
                log_event (bool): True if action should be logged
        """
        
        if len(trace_points) < 2:  # do not create if one point
            return False

        if reduce_points:

            # Centered resizes can translate pending screen points by half
            # a pixel. The exterior grid needs integers, so retain those
            # halves on a doubled grid and convert back after reduction.
            point_scale = 1
            if points_as_pix:
                if any(x % 1 or y % 1 for x, y in trace_points):
                    point_scale = 2
                trace_points = [
                    (round(x * point_scale), round(y * point_scale))
                    for x, y in trace_points
                ]

            if closed:
                
                trace_points = getExterior(trace_points)  # get exterior if closed (will reduce points)
                
            else:

                trace_points = reducePoints(trace_points, closed=False)  # only reduce points if trace is open

            if point_scale != 1:
                trace_points = [(x / point_scale, y / point_scale) for x, y in trace_points]

        # create the new trace
        new_trace = base_trace.copy()
        new_trace.points = []

        # remove trace if less than 2 points after simplification
        if len(trace_points) < 2:
            return False
        # force trace to be open if only two points
        if len(trace_points) == 2:
            new_trace.closed = False
        else:
            new_trace.closed = closed

        # get the points
        tform = self.section.tform
        for point in trace_points:
            
            if points_as_pix:
                point = pixmapPointToField(
                    point[0],
                    point[1],
                    self.pixmap_dim,
                    self.series.window,
                    self.section.mag
                )
                
            rtform_point = tform.map(*point, inverted=True) # apply the inverse tform to fix trace to base image
            new_trace.add(rtform_point)

        if simplify:

            window = self.series.getSmoothWindow(new_trace.name)
            interpol_spacing = self.series.avg_mag / 2
            new_trace.smooth(window=window, spacing=interpol_spacing)  # spacing a function of pixel mag
        
        # Object defaults ride on the palette item, not on section traces:
        # apply them if this trace starts a new object, then drop them.
        defaults = new_trace.obj_defaults
        new_trace.obj_defaults = None
        is_new_object = (
            new_trace.name not in self.section.contours
            and new_trace.name not in self.series.data["objects"]
        )

        # add the trace to the section and select
        self.section.addTrace(new_trace, log_event=log_event)
        self.section.addSelectedTrace(new_trace)
        # a trace drawn outside the ROI box is kept but not drawn, so not
        # selected either; decided when the operation is done, and said
        # then (settleNewTraces)
        self.new_traces.append(new_trace)

        if defaults and is_new_object:
            self.applyObjectDefaults(new_trace.name, defaults)

        # A trace drawn into a hidden group would vanish the moment it is
        # drawn. Show the group instead, so the trace stays in view and the
        # View > Groups check box says why.
        self.showGroupsHiding(new_trace.name)
        
        # if action is logged, increment the mouse_palette button
        if log_event:
            self.mainwindow.mouse_palette.incrementButton()

        # if not logging the event, the action is not complete
        return log_event 
    
    def showGroupsHiding(self, name : str):
        """Turn back on every hidden group that holds this object, and let the
        section redraw that group's traces."""
        viz = self.series.groups_visibility
        hidden = [
            g for g in self.series.object_groups.getObjectGroups(name)
            if viz.get(g) is False
        ]
        if not hidden:
            return
        for group in hidden:
            viz[group] = True
        self.applyGroupVisibility()

    def applyGroupVisibility(self):
        """Hide the traces of the groups now hidden, and no others.

        traces_group_hide was filled when each section loaded; it is rebuilt
        on both the shown section and the one the A/B flicker swaps back in
        without reloading.
        """
        for section in (self.section, getattr(self, "b_section", None)):
            if section is not None:
                section.traces_group_hide = []
                section.setGroupVisibility(self.series.groups_visibility)

    def redrawGroups(self):
        """Redraw after a group is shown or hidden from the Groups menu.

        An open scissors cut is backed out, so the trace being cut is hidden
        or shown with its group. A trace no longer drawn is deselected; Show
        all draws every one, and deselects the hidden ones when it ends. Both
        come before backing out of the cut, whose redraw can fail.
        """
        self.applyGroupVisibility()
        if not self.show_all_traces:
            self.deselectUnshownTraces()
        self.cancelOpenScissorsCut()
        self.generateView()

    def syncTracingDefaults(self):
        """Copy the current palette button's object defaults onto the tracing
        trace. The field draws from its own copy of the button, so a custom
        column renamed or deleted after the button was picked left that copy
        holding the old column name (fork #419)."""
        tracing = getattr(self, "tracing_trace", None)
        if tracing is None:
            return
        try:
            button = self.mainwindow.mouse_palette.selectedTrace()
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            return
        tracing.obj_defaults = copyObjDefaults(button.obj_defaults)

    def applyObjectDefaults(self, name : str, defaults : dict):
        """Give a brand-new object the groups and custom column values its
        palette item carries (fork #419). Mirrors addToGroup for a group the
        series has not seen: it becomes visible and the menubar learns it."""
        obj_groups = self.series.object_groups
        starting_groups = set(obj_groups.getGroupList())
        new_group = False
        for group in defaults.get("groups", []):
            obj_groups.add(group=group, obj=name)
            if group not in starting_groups:
                self.series.groups_visibility[group] = True
                new_group = True
        if new_group and hasattr(self.mainwindow, "createMenuBar"):
            self.mainwindow.createMenuBar()

        # only a current option of a column the series still has: the same
        # rule that clears a removed option from every object
        columns = {
            col: value for col, value in defaults.get("user_columns", {}).items()
            if value in self.series.user_columns.get(col, [])
        }
        if columns:
            current = dict(self.series.getAttr(name, "user_columns") or {})
            current.update(columns)
            self.series.setAttr(name, "user_columns", current)

        if defaults.get("groups") or columns:
            self.series.addLog(name, None, "Set attributes from palette")

    @field_interaction
    def cutTrace(self, scalpel_trace : list):
        """Execute a scalpel cut on the selected trace(s)

            Params:
                scalpel_trace (list): the list of pixel points defining the scalpel cut
                log_event (bool): True if the action should be logged
        """

        traces = self.section.tracesOnSection(self.section.selected_traces)

        if len(traces) == 0:
            notify("Select trace you would like to cut.")
            return False

        # The knife deletes the selected traces and replaces them with the
        # pieces. `mousePressEvent` dispatches KNIFE *before* it reaches its
        # `usingLocked()` branch, and that branch reads `tracing_trace` (the
        # palette's name for a new trace) rather than the object being cut, so
        # neither one guards this. The check belongs here, against the selection.
        if self.refuseLockedTraces(traces):
            return False

        if len(set(t.name for t in traces)) > 1:
            notify("Select a single object to cut at a time.")
            return False

        ## Make sure selected traces are all closed or all open
        
        closed = traces[0].closed
        
        for t in traces[1:]:
            
            if t.closed != closed:
                
                notify("Select traces that are all exclusively open or closed.")
                return False
        
        example_trace = traces[0]
        combined_tags = set().union(*(trace.tags for trace in traces))

        ## Pixelize the selected traces
        traces_to_cut = [self.section_layer.traceToPix(t) for t in traces]

        ## Refuse a trace that cannot be cut, rather than deleting it
        #
        # A closed cut is a polygon difference and needs a polygon shapely will
        # accept. A freehand outline that crosses itself is not one, and
        # `cut_closed_traces` used to drop it from the result -- which this
        # method only inspects *after* `deleteTraces` has already run, so the
        # object was deleted, nothing replaced it, no message was shown and the
        # method returned True. Decide before anything is committed, and refuse
        # the whole selection the way `refuseLockedTraces` does rather than
        # cutting part of it.
        if example_trace.closed and uncuttable_closed_traces(traces_to_cut):

            ## The menu path below is the one menubar.py defines (Series menu,
            ## "Clean up" submenu). test_knife_cut_guards pins the message
            ## against the live menu titles, so a rename there fails a test
            ## instead of orphaning this hint.
            ## Two roads, by cause (a user's report, 2026-08-25): a
            ## hand-drawn figure 8 is fixed with the scissors, not Clean up.
            notify(
                "A selected trace's outline crosses over itself, so the cut "
                "cannot tell inside from outside.\n"
                "The object was left unchanged.\n\n"
                "For a hand-drawn crossing (a figure 8), use the scissors "
                "tool to cut out the crossing point, then retrace it.\n"
                "For stray traces from automatic segmentation, "
                "Series > Clean up removes them."
            )

            return False

        ## Smooth cut if requested
        if self.series.getOption("roll_knife_average"):
            
            window = self.series.getOption("roll_knife_window")
            scalpel_points = Points(scalpel_trace, closed=False)
            
            scalpel_trace = scalpel_points.interp_rolling_average(
                spacing=4,  # pixels
                window=window
            )        
        
        # Keep each result with its source until every cut is safe to commit.
        replacements = []
        untouched = []
        for trace, pixels in zip(traces, traces_to_cut):
            pieces = cutTraces(
                [pixels],
                scalpel_trace,
                self.series.getOption("knife_del_threshold"),
                closed=closed
            )
            if not pieces:
                notify(
                    "The cut could not be completed.\n"
                    "The object was left unchanged."
                )
                return False

            if len(pieces) == 1 and pieces[0] == pixels:
                untouched.append(trace)
            else:
                replacements.append((trace, pieces))

        if not replacements:
            return False

        # Successful cuts still combine the selection's tags. Missed traces
        # keep their original coordinates rather than a rounded pixel copy.
        for trace in untouched:
            self.section.setTraceAttribute(
                trace, "tags", trace.tags | combined_tags, check=False
            )
        self.section.deleteTraces([trace for trace, _ in replacements], log_event=False)

        for trace, pieces in replacements:
            piece_base = trace.copy()
            piece_base.tags = combined_tags.copy()
            for piece in pieces:
                self.newTrace(
                    piece,
                    piece_base,
                    closed=closed,
                    reduce_points=False,
                    log_event=False
                )

        self.series.addLog(example_trace.name, self.section.n, "Modify trace(s)")

        return True
    
    @field_interaction
    def placeStamp(self, pix_x : int, pix_y : int, stamp : Trace):
        """Called when mouse is pressed in stamp mode.
        
        Creates a stamp centered on the mouse location.
        
            Params:
                pix_x (int): pixel x-coord to place stamp
                pix_y (int): pixel y-coord to place stamp
                trace (Trace): the trace to place down
        """
        # convert the center point into field coords
        field_x, field_y = pixmapPointToField(
            pix_x,
            pix_y,
            self.pixmap_dim,
            self.series.window,
            self.section.mag
        )

        # create the stamp trace points
        new_stamp = [
            (field_x + x, field_y + y) for x, y in stamp.points
        ]

        self.newTrace(
            new_stamp,
            stamp,
            points_as_pix=False,
            closed=True,
            reduce_points=False
        )

        # saveState and generateView handled by self.newTrace
        return False 
    
    @field_interaction
    def placeGrid(
        self,
        pix_x : float, pix_y : float,
        ref_trace : Trace,
        w : float, h : float,
        dx : float, dy : float,
        nx : int, ny : int,
        scale_bar: bool=False):
        """Place a grid on the field.
        
            Params:
                pix_x (float): the x-coord of the mouse location
                pix_y (float): the y-coord of the mouse location
                trace (Trace): the trace to use in the grid
                w (float): the desired width of the trace
                h (float): the desired height of the trace
                dx (float): the x distance between traces in the grid
                dy (float): the y distance between traces in the grid
                nx (int): the number of columns
                ny (int): the number of rows
        """
        ## Get mouse coords and convert to field coords
        field_x, field_y = pixmapPointToField(
            pix_x, pix_y, self.pixmap_dim, self.series.window, self.section.mag
        )
            
        origin = field_x + w/2, field_y - h/2

        ## Create custom trace if creating sampling grid
        if self.series.getOption("sampling_frame_grid") and not scale_bar:
            n = 0.5
            nw, nh = n * w, n * h
            exc_points = [
                (-nw, 2*nh),
                (-nw, nh),
                (-nw, -nh),
                (nw, -nh),
                (nw, -2*nh)
            ]
            inc_points = [
                (-nw, nh),
                (nw, nh),
                (nw, -nh)
            ]
            
            exc_trace = ref_trace.copy()
            exc_trace.color = (255, 0, 0)
            exc_trace.closed = False
            exc_trace.points = exc_points

            inc_trace = ref_trace.copy()
            inc_trace.color = (0, 255, 0)
            inc_trace.closed = False
            inc_trace.points = inc_points

            traces = [exc_trace, inc_trace]

        else:
            # stretch the reference trace to desired size
            traces = [ref_trace.getStretched(w, h)]

        for c in range(nx):
            for r in range(ny):
                for trace in traces:
                    # create new trace
                    new_points = [
                        (
                            x + origin[0] + dx * c,
                            y + origin[1] - dy * r
                        )
                        for x, y in trace.points
                    ]
                    self.newTrace(
                        new_points,
                        trace,
                        points_as_pix=False,
                        closed=trace.closed,
                        reduce_points=False,
                        log_event=False
                    )
        
        self.series.addLog(
            ref_trace.name,
            self.section.n,
            "Create trace(s)"
        )

        self.mainwindow.mouse_palette.incrementButton()

        return True
    
    @field_interaction
    def placeFlag(self, title : str, pix_x : int, pix_y : int, color : tuple, comment : str):
        """Create a flag on the section.
        
            Params:
                title (str): the title of the flag
                pix_x (float): the x-coord of the mouse location
                pix_y (float): the y-coord of the mouse location
                color (tuple): the color of the flag
                comment (str): the flag comment
        """
        # get field coords then fix to image
        field_x, field_y = pixmapPointToField(pix_x, pix_y, self.pixmap_dim, self.series.window, self.section.mag)
        x, y = self.section.tform.map(field_x, field_y, inverted=True)
        
        # create flag
        f = Flag(title, x, y, self.section.n, color)
        if comment: f.addComment(self.series.user, comment)
        self.section.addFlag(f)

        return True
    
    @field_interaction
    def editFlag(self, event=None):
        """Edit a flag. (Triggered by action when a flag is right-clicked)"""
        flag : Flag = self.clicked_trace  # clicked_trace is defined later in the GUI functions
        # The dialog opens on the release. A press on one section and a
        # release after a section change would edit a flag the field no
        # longer shows, and the deselect and undo below act on this section.
        # Nor a flag the field does not draw (focus mode): the user cannot see it.
        if not any(f is flag for f in self.section.flags) or not self.flagDrawn(flag):
            return False
        response, confirmed = FlagDialog(self, flag).exec()
        if confirmed:
            flag.name, flag.color, flag.comments, new_comment, resolved = response
            if new_comment: flag.addComment(self.series.user, new_comment)
            flag.resolve(self.series.user, resolved)
            # resolving can hide the flag: a hidden flag must not stay
            # selected, or an arrow key would move it with the selection
            if flag in self.section.selected_flags and not self.flagShown(flag):
                self.section.selected_flags.remove(flag)
        return confirmed
    
    # no decorator: not an event that can be undone
    def copy(self):
        if self.hide_trace_layer:
            return
        copied_traces = self.section_layer.getCopiedTraces()
        if copied_traces:
            self.clipboard = copied_traces
    
    @field_interaction
    def cut(self):
        # `getCopiedTraces(cut=True)` deletes the selected traces, so this is a
        # delete and lock has to refuse it. `copy` above is left alone: it reads
        # the selection and changes nothing.
        if self.refuseLockedTraces(self.section.selected_traces):
            return False

        copied_traces = self.section_layer.getCopiedTraces(cut=True)
        if copied_traces:
            self.clipboard = copied_traces
            return True
        else:
            return False
    
    @field_interaction
    def paste(self):
        
        if not self.clipboard:
            return False

        # a pasted trace keeps its name, so it lands in the object it was
        # copied from. Copying a locked object is allowed (it reads only), so
        # the clipboard can hold its traces, and pasting them adds traces to
        # it. Same refusal as drawing into a locked object.
        if self.refuseLockedTraces(self.clipboard):
            return False

        # paste traces
        with self.section.oneEdit("paste"):
            for trace in self.clipboard:
            
                self.newTrace(
                    trace.points,
                    trace,
                    points_as_pix=False,
                    closed=trace.closed,
                    reduce_points=False,
                    log_event=False,
                )
                self.series.addLog(trace.name, self.section.n, "Create trace(s)")
                self.mainwindow.mouse_palette.incrementButton()
        
        return True
    
    def setTraceAttributes(self, traces : list, **attributes):
        """Give traces these attributes (Section.editTraceAttributes). A new
        name can put a trace in a hidden group: one no longer drawn is
        deselected, or the next arrow key would move it unseen."""
        self.section.editTraceAttributes(traces, **attributes)
        if not self.show_all_traces:
            self.deselectUnshownTraces()

    @field_interaction
    def pasteAttributes(self):
        if not self.clipboard:
            return False

        # this rewrites the name of every selected trace, which moves the trace
        # out of one object and into another
        if self.refuseLockedTraces(self.section.selected_traces):
            return False

        trace = self.clipboard[0]
        name, color, tags, mode = trace.name, trace.color, trace.tags, trace.fill_mode

        # ...and the object it would move them INTO. Copy is deliberately
        # allowed on a locked object (it changes nothing), so the clipboard can
        # hold a locked object's trace with no refusal anywhere upstream.
        if self.refuseLockedDestination(name):
            return False

        self.setTraceAttributes(
            traces=self.section.selected_traces.copy(),
            name=name,
            color=color,
            tags=tags,
            mode=mode
        )

        return True

    ############################################################################
    ## Interactions accessible through field and trace list ####################
    ############################################################################

    def getTraceMenu(self, is_in_field=True, list_ops=None, find_in_field=None):
        """Return the trace context menu list structure.

            Params:
                is_in_field (bool): True for the field submenu variant
                list_ops (list): list-only table utilities for the trace list's
                    bottom utility slot
                find_in_field (callable): the trace list's "jump to this trace"
                    handler
        """
        return get_context_menu_list_trace(
            self, is_in_field, list_ops=list_ops, find_in_field=find_in_field
        )

    def _trace_function(check_locked: bool):
        """Build the trace-action decorator, with or without the lock check.

        Two decorators come out of this, and the difference between them is the
        whole reason it is a factory. See `trace_function` and
        `visibility_trace_function` below.

            Params:
                check_locked (bool): True if the action changes trace data and
                    must therefore refuse locked objects
        """
        def decorator(fn):
            def wrapper(self, *args, **kwargs):

                ## Get the selected names
                vscroll = None  # scroll bar if object list
                data_table = self.table_manager.hasFocus()

                # an explicit restrict list (autoMerge) names the traces the
                # action works on, so it stands in for the selection whichever
                # widget has focus: the draw's undo state refreshes the Trace
                # List, and a focused list has lost its selection by now. The
                # list is not read at all, since getSelected asks to unlock a
                # locked row there, and that object is not one of the targets
                restrict = kwargs.get("restrict")
                if restrict:
                    selected_traces = list(restrict)

                elif isinstance(data_table, TraceTableWidget):
                    items = data_table.getSelected() or []
                    # a row names its trace by index, and an open Scissors
                    # cut holds its trace outside the contour: put it back
                    # first, or the row resolves to the next trace (the save
                    # below would back the cut out anyway)
                    if items:
                        self.cancelOpenScissorsCut()
                    selected_traces = data_table.getTraces(items)

                else:
                    selected_traces = self.section.selected_traces.copy()

                if isinstance(data_table, TraceTableWidget):
                    vscroll = data_table.table.verticalScrollBar()  # track scroll bar pos
                    scroll_pos = vscroll.value()

                ## If no objs selected
                if not selected_traces:
                    return

                ## Check for locked objects
                if check_locked and self.refuseLockedTraces(selected_traces):
                    return

                # save the data in the field
                self.mainwindow.saveAllData()

                # call function with selected names inserted
                completed = fn(self, selected_traces, *args, **kwargs)

                if not completed:
                    return

                # reset the scroll bar position if applicable
                if vscroll: vscroll.setValue(scroll_pos)

                # call to update is handled by field_interaction decorator

            return wrapper

        return decorator

    # Property given to all trace actions that are accessible through a context
    # menu. Handles passing the correct traces into the functions, and refuses
    # the action outright if any selected trace belongs to a locked object.
    trace_function = _trace_function(check_locked=True)

    # `trace_function` without the lock check, for actions that change what is
    # drawn rather than what is measured. Locking an object protects its
    # quantitative data (traces added, deleted or modified) and nothing else, so
    # an action that leaves every point, name and tag identical must not be
    # refused. Same reasoning as `hideOtherTraces` below, which sidesteps
    # `trace_function` entirely for want of this.
    visibility_trace_function = _trace_function(check_locked=False)

    @trace_function
    def copyTracesToSections(self, traces : list):
        """Copy the selected trace(s) onto multiple chosen sections at the same
        field (x, y) location (issue #91)."""
        if self.hide_trace_layer:
            return False

        # convert the selection to field coordinates, exactly as the copy path
        # does, so the traces can be re-projected onto each target section
        tform = self.section.tform
        field_traces = []
        for trace in traces:
            field_trace = trace.copy()
            field_trace.points = [tform.map(*p) for p in trace.points]
            field_traces.append(field_trace)

        # choose the target sections
        chosen, confirmed = CopyToSectionsDialog(self, self.series).get()
        if not confirmed:
            return False

        # never copy onto the source (current) section
        current = self.series.current_section
        excluded_current = current in chosen
        chosen.discard(current)

        if not chosen:
            notify("No other sections were selected to copy to.")
            return False

        names = list(set(t.name for t in field_traces))

        copied_to, skipped = self.series.copyTracesToSections(
            field_traces, chosen, self.series_states
        )

        # refresh the object/trace lists and the field view (only if anything
        # actually changed)
        if copied_to:
            self.table_manager.updateObjects(names)
            self.reload()

        # report the outcome to the user, listing the sections that ACTUALLY
        # received the trace(s) so the message reflects what was done
        message = format_copy_result(
            copied_to, skipped, current if excluded_current else None
        )
        if message:
            notify(message)

        return bool(copied_to)

    @trace_function
    def deleteTracesFromSections(self, traces : list):
        """Delete the selected trace name(s) from a chosen set of sections
        (fork issue #422), the twin of copyTracesToSections. The current
        section may be in the set; it is reloaded from disk afterwards like
        every other section, and undo covers it through series_states."""
        if self.hide_trace_layer:
            return False
        # by name, so the traces outside the ROI box too; the trace list's
        # own selection is not limited by the box
        if (not isinstance(self.table_manager.hasFocus(), TraceTableWidget)
                and self.refuseWhileRoiBox()):
            return False

        names = sorted(set(t.name for t in traces))

        chosen, confirmed = CopyToSectionsDialog(
            self, self.series,
            title="Delete from sections",
            prompt="Delete the selected trace name(s) from the chosen sections.",
        ).get()
        if not confirmed:
            return False

        deleted_from, untouched = self.series.deleteTracesFromSections(
            names, chosen, self.series_states
        )

        if deleted_from:
            self.table_manager.updateObjects(names)
            self.reload()

        message = format_delete_result(deleted_from, untouched)
        if message:
            notify(message)

        return bool(deleted_from)

    @trace_function
    @field_interaction
    def traceDialog(self, traces : list):
        """Opens dialog to edit selected traces."""
        # # do not run if both types of traces are selected or none are selected
        # if not(bool(self.section.selected_traces) ^ bool(self.section.selected_ztraces)):
        #     return
        # # run the ztrace dialog if only ztraces selected
        # elif self.section.selected_ztraces:
        #     self.ztraceDialog()
        #     return
        
        dialog = TraceDialog(
            self,
            traces,
            tag_sets=self.series.tag_sets,
            used_tags=self.series.data.usedTags(),
        )
        t, confirmed = dialog.exec()
        if not confirmed:
            return

        name, color, tags, mode = (
            t.name, t.color, t.tags, t.fill_mode
        )

        # `trace_function` cleared the objects these traces are in; the name the
        # user typed is a second object and nothing has checked it yet.
        if self.refuseLockedDestination(name):
            return

        self.setTraceAttributes(
            traces=traces.copy(),
            name=name,
            color=color,
            tags=tags,
            mode=mode,
            tag_choices=dialog.tag_choices,
        )

        return True

    @trace_function
    @field_interaction
    def deleteTraces(
            self,
            traces: Union[List, None]=None,
            flags: Union[List, None]=None
    ) -> bool:
        """Delete the requested traces (selected traces by default)
        
            Params:
                traces (list): list of traces to delete
        """
        return self.section.deleteTraces(traces, flags)
    
    # visibility_trace_function, NOT trace_function: hiding a trace changes what
    # is drawn, not what is measured. Every point, name and tag survives it, so
    # lock has no business refusing it. This matches "Hide Other" below, which
    # was already written this way.
    @visibility_trace_function
    @field_interaction
    def hideTraces(self, traces : list, hide=True):
        """Hide/Unhide the requested traces (selected traces by default)

            Params:
                traces (list): the traces to hide/unhide
                hide (bool): True if hiding traces, False if unhiding
        """
        return self.section.hideTraces(traces, hide)

    # field_interaction only (NOT trace_function): "Hide Other" KEEPS the
    # selected traces and hides the rest on this section, so a locked selected
    # trace must not block it, and locked traces in the complement are hidden on
    # purpose. Undo is the ordinary single-section state from field_interaction.
    @field_interaction
    def hideOtherTraces(self):
        """Hide every trace on the current section except the selected one(s)."""
        # the others include the traces outside the ROI box
        if self.refuseWhileRoiBox():
            return False
        return self.section.hideOtherTraces()

    @trace_function
    @field_interaction
    def makeNegative(self, traces : list, negative=True):
        """Make the selected traces negative.
        
            Params:
                negative (bool): True if traces should be made negative
        """
        return self.section.makeNegative(traces, negative)
    
    @trace_function
    @field_interaction
    def mergeTraces(self, traces: list, merge_attrs_only=False, restrict: list=[]):
        """Merge traces.
        
            Params:
                traces (list): selected traces
                merge_attrs_only (bool): True if only trace attributes should be merged
                restrict (list): restrict merging to a list of traces
        """
        to_merge = restrict if restrict else traces

        # the two-trace minimum applies to what is actually merged: autoMerge
        # passes a restrict list built from overlap, and only the new trace in
        # that list is guaranteed to be selected
        if len(to_merge) < 2:
            notify("Please select two or more traces to merge.")
            return False

        first_trace = to_merge[0]

        # set attributes to be the first object selected
        if merge_attrs_only is True:
            self.setTraceAttributes(
                to_merge,
                name=first_trace.name,
                color=first_trace.color,
                tags=first_trace.tags,
                mode=first_trace.fill_mode,
            )
            return True

        # merge traces
        else:
            field_traces = []
            name = first_trace.name
            tform = self.section.tform
            for trace in to_merge:
                if trace.name != name:
                    notify("Please merge traces with the same name.")
                    return False
                if trace.closed == False:
                    notify("Please merge only closed traces.")
                    return False
                if trace.negative != first_trace.negative:
                    notify(
                        "Cannot merge positive and negative traces together. "
                        "Please select traces with the same sign."
                    )
                    return False
                # field units, not screen pixels: the merge grid is tied to
                # the image so the result no longer changes with the zoom
                # (fork issue #423)
                field_traces.append(tform.mapPointsArray(trace.points).tolist())
            
            try:
                merged_traces = mergeTracesInField(field_traces, self.section.mag)
            except MergeLosesArea as e:
                # an outline exists, but it would lose most of a trace's
                # area; refuse before deleting, as below
                hint = "Drawing that trace wider may let it merge"
                if e.coarse:
                    hint += (
                        ", and so may merging traces that span less of the "
                        "section"
                    )
                notify(
                    "The merge would lose most of the area of at least one "
                    f"trace, so the traces were left as they are. {hint}."
                )
                return False

            # A merge must not delete what its result leaves out: a trace
            # smaller than a grid cell leaves no outline behind, and the old
            # traces were already gone by the time that showed.
            # mergeTracesInField returns nothing when any separate trace or
            # group would vanish, so refuse before deleting, and say so.
            if not merged_traces:
                notify(
                    "The merge produced no outline for at least one trace, so "
                    "the traces were left as they are. Traces this small are "
                    "usually leftover specks; delete them or redraw them "
                    "larger."
                )
                return False
            
            # delete the old traces
            self.section.deleteTraces(to_merge, log_event=False)

            # create new merged trace; already reduced on the merge grid, and
            # getExterior would rebuild a pixel grid from field coordinates
            for trace in merged_traces:
                self.newTrace(
                    trace,
                    first_trace,
                    points_as_pix=False,
                    reduce_points=False,
                    log_event=False
                )
            
            self.series.addLog(name, self.section.n, "Modify trace(s)")
            
            return True

    @trace_function
    @field_interaction
    def smoothTraces(self, traces: list):
        """Smooth traces."""

        traces = self.section.tracesOnSection(traces)

        for trace in traces:

            # a trace too small to smooth is marked and logged too
            self.section.modified_contours.add(trace.name)
            # the trace's object may carry its own window
            points = trace.smoothedPoints(
                self.series.getSmoothWindow(trace.name), spacing=0.004
            )
            if points is not None:
                self.section.setTraceGeometry(trace, points)
            self.series.addLog(trace.name, self.section.n, "Smoothed trace(s)")

        return bool(traces)
        
    @trace_function
    @field_interaction
    def createTraceFlag(self, traces : list):
        """Create a flag associated with the selected traces."""
        name = traces[0].name
        color = traces[0].color
        for trace in traces[1:]:
            if name != trace.name:
                name = ""
            if color != trace.color:
                color = None
        
        structure = [
            ["Name:", (True, "text", name)],
            ["Color:", ("color", color), ""],
            ["Comment:"],
            [("textbox", "")]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Flag")
        if not confirmed:
            return False
        
        # get the average centroid of all the selected traces
        cens = [t.getCentroid() for t in traces]
        cen_x = sum(x for x, y in cens) / len(cens)
        cen_y = sum(y for x, y in cens) / len(cens)
        
        # create the flag
        name, color, comment = response
        f = Flag(name, cen_x, cen_y, self.section.n, color)
        if comment:
            f.addComment(self.series.user, comment)
        self.section.addFlag(f)

        return True
    
    @trace_function
    @field_interaction
    def closeTraces(self, traces : list, closed=True):
        """Close a set of traces.
        
            Params:
                closed (bool): True if the traces should be closed
        """
        return self.section.closeTraces(traces, closed)

    @trace_function
    @field_interaction
    def editTraceRadius(self, traces : list):
        """Edit the radius for a set of traces."""
        # show each radius in the frame Section.editTraceRadius applies the
        # new one in, so an untouched OK leaves the traces alone
        radii = [
            trace.getRadius(self.section.traceTform(trace)) for trace in traces
        ]
        existing_radius = round(radii[0], 7)
        for r in radii[1:]:
            if abs(existing_radius - r) > 1e-6:
                existing_radius = ""
                break
        prefill = str(existing_radius)

        new_rad, confirmed = QInputDialog.getText(
            self,
            "New Trace Radius",
            "Enter the new trace radius:",
            text=prefill
        )
        if not confirmed:
            return False
        if prefill and new_rad.strip() == prefill:
            return False
        try:
            new_rad = float(new_rad)
        except ValueError:
            new_rad = None
        # zero collapses a trace to a point and a negative radius flips it
        if new_rad is None or not math.isfinite(new_rad) or new_rad <= 0:
            notify("The radius must be a number greater than zero.")
            return False
        
        self.section.editTraceRadius(traces, new_rad)

        return bool(traces)
    
    @trace_function
    @field_interaction
    def editTraceShape(self, traces : list):
        """Modify the shape of the traces on an entire object."""
        new_shape, confirmed = ShapesDialog(self).exec()
        if not confirmed:
            return
        
        self.section.editTraceShape(traces, new_shape)

        return bool(traces)
    
    # ALL ZTRACE FUNCTIONS

    def getZtraceMenu(self, list_ops=None):
        """Get the context menu list for interacting with ztraces.

            Params:
                list_ops (list): list-only table utilities ("Invert selection",
                    "Copy z-trace values") for the standard bottom utility slot
        """
        context_menu_list = [
            ("editztracce_act", "Edit z-trace attributes...", "", self.editZtraceAttributes),
            ("smoothztrace_act", "Smooth", "", self.smoothZtrace),
            None,
            {
                "attr_name": "ztracemenu_3D",
                "text": "3D",
                "opts":
                [
                    # same order and labels as the object menu's "3D >"
                    ("addto3D_act", "Add to scene", "", self.addZtraceTo3D),
                    ("remove3D_act", "Remove from scene", "", self.removeZtrace3D)
                ]
            },
            {
                "attr_name" : "ztracegroup_menu",
                "text": "Group",
                "opts":
                [
                    ("addztracegroup_act", "Add to group...", "", self.addZtraceToGroup),
                    ("removeztracegroup_act", "Remove from group...", "", self.removeZtraceFromGroup),
                    ("removeztraceallgroups_act", "Remove from all groups", "", self.removeZtraceFromAllGroups)
                ]
            },
            ("setztracealignment_act", "Edit alignment...", "", self.editZtraceAlignment),
        ]

        # table utilities, in the slot every list shares
        if list_ops:
            context_menu_list += [None] + list(list_ops)

        context_menu_list += [
            None,
            ("deleteztrace_act", "Delete z-traces", "", self.deleteZtrace)
        ]

        return context_menu_list

    def ztrace_function(fn):
        """Property given to all ztrace actions that are accessible through a context menu.
        
        Handles passing the correct ztraces into the functions.

        All functions must handle their own addition to series_states
        """
        def wrapper(self, *args, **kwargs):
            # get the selected names
            vscroll = None  # scroll bar if object list
            data_table = self.table_manager.hasFocus()

            if isinstance(data_table, ZtraceTableWidget):
                selected_ztraces = data_table.getSelected()
                vscroll = data_table.table.verticalScrollBar() # keep track of scroll bar position
                scroll_pos = vscroll.value()
            
            else:
                # the field selects points: name each z-trace once, in the
                # order selected, and leave out any that is gone or that a
                # new one of the same name replaced
                selected_ztraces = list(dict.fromkeys(
                    ztrace.name for ztrace, _ in self.section.selected_ztraces
                    if self.series.ztraces.get(ztrace.name) is ztrace
                ))
            
            # check that conditions are met
            if not selected_ztraces:
                return
            
            # save the data in the field
            self.mainwindow.saveAllData()

            # call function with selected names inserted
            completed = fn(self, selected_ztraces, *args, **kwargs)

            if not completed:
                return
            
            # reset the scroll bar position if applicable
            if vscroll: vscroll.setValue(scroll_pos)

            # a z-trace that is gone or replaced is no longer selected, on
            # either section the field holds: an arrow key would move it unseen
            for section in (self.section, self.b_section):
                if section is not None:
                    section.selected_ztraces = [
                        (ztrace, i) for ztrace, i in section.selected_ztraces
                        if self.series.ztraces.get(ztrace.name) is ztrace
                    ]

            # call to update ztraces
            self.table_manager.updateZtraces()
            self.series.clearTracking()
            self.mainwindow.seriesModified(True)
            self.generateView()

        return wrapper
    
    @ztrace_function
    def editZtraceAttributes(self, names : list):
        """Edit the name and color of a ztrace."""
        if len(names) > 1:
            notify("Please modify one ztrace at a time.")
            return False
        name = names[0]

        if name not in self.series.ztraces:
            return False
        ztrace = self.series.ztraces[name]

        structure = [
            ["Name:", ("text", name)],
            ["Color:", ("color", ztrace.color)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Set Attributes")
        if not confirmed:
            return False

        new_name, new_color = response

        if new_name != name and new_name in self.series.ztraces:
            notify("This ztrace already exists.")
            return False

        # save the series state
        self.series_states.addState()

        # modify the ztrace data
        self.series.editZtraceAttributes(name, new_name, new_color)

        return True
    
    @ztrace_function
    def smoothZtrace(self, names : list):
        """Smooth a set of ztraces."""
        structure = [
            ["Smoothing factor:", ("int", 10)],
            [("check", ("Create new ztrace", True))]
        ]
        
        response, confirmed = QuickDialog.get(self, structure, "Smooth Ztrace")
        if not confirmed:
            return False
        
        smooth = response[0]
        newztrace = response[1][0][1]
        
        # save the series state
        self.series_states.addState()
        
        self.series.smoothZtraces(names, smooth, newztrace)

        return True
    
    @ztrace_function
    def addZtraceTo3D(self, names : list):
        """Generate a 3D view of an object"""
        if names:
            self.mainwindow.addTo3D(names, ztraces=True)
        # return nothing -- no need to update anything
    
    @ztrace_function
    def removeZtrace3D(self, names : list):
        """Remove object(s) from the scene."""
        
        if names:
            self.mainwindow.removeFrom3D(obj_names=[], ztraces=names)
            
        # return nothing -- no need to update anything
    
    @ztrace_function
    def addZtraceToGroup(self, names : list):
        """Add objects to a group."""
        # ask the user for the group
        group_name, confirmed = ObjectGroupDialog(self, self.series.ztrace_groups).exec()

        if not confirmed:
            return False
        
        # save the series state
        self.series_states.addState()
        
        for name in names:
            self.series.ztrace_groups.add(group=group_name, obj=name)
            self.series.addLog(name, None, f"Add to group '{group_name}'")
            self.series.modified_ztraces.add(name)

        return True
    
    @ztrace_function
    def removeZtraceFromGroup(self, names : list):
        """Remove objects from a group."""
        # ask the user for the group
        group_name, confirmed = ObjectGroupDialog(self, self.series.ztrace_groups, new_group=False).exec()

        if not confirmed:
            return False
        
        # save the series state
        self.series_states.addState()
        
        for name in names:
            self.series.ztrace_groups.remove(group=group_name, obj=name)
            self.series.addLog(name, None, f"Remove from group '{group_name}'")
            self.series.modified_ztraces.add(name)

        return True
    
    @ztrace_function
    def removeZtraceFromAllGroups(self, names : list):
        """Remove a set of traces from all groups."""
        # save the series state
        self.series_states.addState()
        
        for name in names:
            self.series.ztrace_groups.removeObject(name)
            self.series.addLog(name, None, f"Remove from all object groups")
            self.series.modified_ztraces.add(name)
            
        return True
    
    @ztrace_function
    def editZtraceAlignment(self, names : list):
        """Edit alignment for ztrace(s)."""
        structure = [
            ["Alignment:", ("combo", list(self.section.tforms.keys()))]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Object Alignment")
        if not confirmed:
            return False
        
        # save the series state
        self.series_states.addState()
        
        alignment = response[0]
        if not alignment: alignment = None
        for name in names:
            self.series.setAttr(name, "alignment", alignment, ztrace=True)
            self.series.modified_ztraces.add(name)
            self.series.addLog(name, None, "Edit default alignment")
        
        return True
    
    @ztrace_function
    def deleteZtrace(self, names : list):
        """Delete a set of ztraces."""
        # save the series state
        self.series_states.addState()
        
        unsmoothed = self.series.deleteZtraces(names)
        if unsmoothed:
            self.table_manager.updateObjects(unsmoothed)
            notify(
                "These objects are no longer smoothed in 3D, because a z-trace "
                f"they used was deleted: {', '.join(sorted(unsmoothed))}."
            )

        return True
