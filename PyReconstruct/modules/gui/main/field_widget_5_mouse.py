import os
import time
from contextlib import nullcontext

from PySide6.QtCore import (
    Qt, 
    QTimer,
)
from PySide6.QtGui import (
    QPixmap, 
    QColor,
    QPainter, 
    QCursor,
)
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.calc import pixmapPointToField, distance, ellipseFromPair, lineDistance
from PyReconstruct.modules.gui.dialog import QuickDialog
from PyReconstruct.modules.gui.utils import notify
from PyReconstruct.modules.constants import locations as loc

from .field_widget_2_trace import traceOnSection
from .field_widget_4_data import FieldWidgetData

from .focus_mode import focus_edit_p, focus_comparison

POINTER, PANZOOM, KNIFE, SCISSORS, CLOSEDTRACE, OPENTRACE, STAMP, GRID, FLAG, HOST, ZTOOL, ROI_BOX = range(12)

def hitsSelection(hit, section) -> bool:
    """Whether a pointer hit (a trace, a z-trace point or a flag) is selected
    on the section."""
    return (
        hit in section.selected_traces or
        hit in section.selected_ztraces or
        hit in section.selected_flags
    )

class FieldWidgetMouse(FieldWidgetData):
    """
    MOUSE FUNCTIONS
    ---------------
    These functions are directly called when user performs mouse actions
    in the field.
    """

    def setMouseMode(self, mode : int):
        """Set the mode of the mouse.
        
            Params:
                mode (int): number corresponding to mouse mode
        """
        self.endPendingEvents()  # end pending mouse events

        # The new tool must not inherit a held press. Keep unfinished
        # z-traces, which endPendingEvents also preserves. Selecting the
        # current tool again does not drop its press or cancel its lasso.
        if mode != self.mouse_mode:
            self.cancelPan()
            self.cancelLasso()
            self.dropPress()
            # The dropped release cannot clear the old stroke's points, and
            # the next pointer lasso would start from them. A host link under
            # way ends with its line. An unfinished z-trace keeps its points
            # in current_ztrace, so Ztool gets them back below.
            self.current_trace = []
            self.hosted_trace = None
            if mode == ZTOOL and self.is_z_tracing:
                self.current_trace = [(x, y) for x, y, _ in self.current_ztrace]

        # A pending z-trace is a line trace only under the Ztool. Any other
        # tool starts with no line under way, so its press cannot add a point
        # to the z-trace. The z-trace keeps its points in current_ztrace, and
        # the Ztool got them back above.
        if self.is_z_tracing:
            self.is_line_tracing = mode == ZTOOL
            if mode == ZTOOL:
                self.activateMouseBoundaryTimer()
            elif self.mouse_mode == ZTOOL:
                self.deactivateMouseBoundaryTimer()

        self.mouse_mode = mode

        ## Set cursor icon
        if mode in (POINTER, HOST):
            cursor = QCursor(Qt.ArrowCursor)
            
        elif mode == PANZOOM:
            cursor = QCursor(Qt.SizeAllCursor)
            
        elif mode == KNIFE:
            cursor = QCursor(
                QPixmap(os.path.join(loc.img_dir, "knife.cur")),
                hotX=5, hotY=5
            )
            
        elif mode in (OPENTRACE, CLOSEDTRACE):
            cursor = self.pencil_l if self.series.getOption("left_handed") else self.pencil_r
            
        elif mode in (STAMP, GRID, ZTOOL, ROI_BOX):
            cursor = QCursor(Qt.CrossCursor)
            
        elif mode == SCISSORS:
            cursor = QCursor(Qt.CrossCursor)
            
        elif mode == FLAG:
            cursor = QCursor(Qt.WhatsThisCursor)
            
        self.setCursor(cursor)

    def checkMouseBoundary(self):
        """Move the window if the mouse is close to the boundary."""
        x, y = self.mouse_x, self.mouse_y

        # check if mouse is is wthin 2% of screen boundary
        xmin, xmax = round(self.width() * 0.02), round(self.width() * .98)
        ymin, ymax = round(self.height() * 0.02), round(self.height() * .98)

        shift = [0, 0]

        if x <= xmin:
            shift[0] -= xmin
        elif x >= xmax:
            shift[0] += xmin
        if y <= ymin:
            shift[1] -= ymin
        elif y >= ymax:
            shift[1] += ymin
        
        # move the window and current trace
        if shift[0] or shift[1]:
            s = self.section.mag / self.section_layer.scaling
            w = self.series.window
            w[0] += shift[0] * s
            w[1] -= shift[1] * s
            self.current_trace = [(x-shift[0], y-shift[1]) for x, y in self.current_trace]
            self.generateView()
    
    def activateMouseBoundaryTimer(self):
        """Activate timer to check mouse boundary."""
        if self.mouse_boundary_timer is None:
            self.mouse_boundary_timer = QTimer(self)
            self.mouse_boundary_timer.timeout.connect(self.checkMouseBoundary)
            self.mouse_boundary_timer.start(100)
    
    def deactivateMouseBoundaryTimer(self):
        """Deactivate the timer to check the mouse near boundary."""
        if self.mouse_boundary_timer:
            self.mouse_boundary_timer.stop()
            self.mouse_boundary_timer = None
    
    def trackClickTravel(self, event):
        """Keep the farthest distance from the press, including the release."""
        if self.lclick or self.mclick or self.rclick:
            self.click_travel = max(
                self.click_travel,
                abs(event.x() - self.clicked_x),
                abs(event.y() - self.clicked_y),
            )

    def isSingleClicking(self):
        """Check if user is single-clicking.
        
            Returns:
                (bool) True if user is single-clicking
        """
        return self.click_travel <= self.click_tolerance and (
            self.single_click or time.time() - self.click_time <= self.max_click_time
        )
    
    def autoMerge(self, drawn : list = None):
        """Automatically merge the newly drawn trace into overlapping traces.

        Called by pencilRelease and lineRelease right after newTrace, so the
        freshly drawn trace is the last trace in its contour (and selected,
        which newTrace guarantees). Only overlapping same-name closed traces
        with the same sign are eligible. By default existing traces must also
        be selected; turning off auto_merge_selected_only allows unselected
        overlap targets too.
        Non-overlapping traces always remain separate, and so does a trace the
        field does not draw: the merged trace would take its hidden state, and
        the new trace would vanish.

        The existing traces go first in the merge list, so the merged trace
        keeps the pre-existing trace's attributes (mergeTraces takes them from
        the first trace): a user extending a trace expects its color and tags
        to survive, not the palette's fresh copy. A manual merge is untouched
        and still takes the first selected trace's attributes.

            Params:
                drawn (list): the object's traces the field drew before the new
                    one was added, which can turn a hidden group back on (the
                    ones it draws now by default)
        """
        if not self.series.getOption("auto_merge"):
            return

        name = self.tracing_trace.name
        if name not in self.section.contours:
            return
        contour = self.section.contours[name]
        if contour.isEmpty():
            return

        # the trace newTrace just added; if the draw was refused (so nothing
        # was added and selected), do not merge anything
        new_trace = contour[-1]
        if not new_trace.closed or new_trace not in self.section.selected_traces:
            return

        # with the ROI box on, only the selected traces, which are inside it:
        # a trace the box hides is never merged away
        selected_only = (
            self.series.getOption("auto_merge_selected_only") or self.roi_box_on
        )
        drawn = set(self.drawnTraces(contour) if drawn is None else drawn)
        traces_to_merge = []
        for t in contour:
            if t is new_trace or not t.closed or t.negative != new_trace.negative:
                continue
            if t not in drawn:
                continue
            if selected_only and t not in self.section.selected_traces:
                continue
            # bounds pre-filter plus rasterized polygon intersection;
            # threshold=0 asks "do these overlap at all"
            if t.overlaps(new_trace, threshold=0):
                traces_to_merge.append(t)

        if traces_to_merge:
            traces_to_merge.append(new_trace)
            # the draw already saved an undo state (newTrace, or lineRelease
            # for a scissors cut, which newTrace does not log); fold the states
            # the merge saves into it so the whole gesture (draw plus
            # auto-merge) is one undo step and one Ctrl+Z restores the section
            # as it was before the draw (upstream issue #137)
            self.merge_undo_step = True
            try:
                self.mergeTraces(restrict=traces_to_merge)
            finally:
                self.merge_undo_step = False

    def pointerPress(self, event):
        """Called when mouse is pressed in pointer mode.

        Selects/deselects the nearest trace
        """
        # select, deselect or move
        if self.lclick:

            self.is_moving_trace = False
            # a lasso whose release never came leaves nothing to this press
            if self.is_selecting_traces:
                self.is_selecting_traces = False
                self.deactivateMouseBoundaryTimer()
            self.current_trace = []
            self.clicked_x, self.clicked_y = event.x(), event.y()
            
            self.selected_trace, self.selected_type = self.section_layer.getTrace(
                self.clicked_x,
                self.clicked_y
            )
            # only a press on the selection can drag it: one that a change
            # mid-press brings into the selection (focus mode) stays a click
            # or a lasso
            self.press_hit_selection = hitsSelection(
                self.selected_trace, self.section
            )
            # Shift makes the drag select what is outside its area. It never
            # moves the selection, so a second area can start on a trace the
            # first one selected. Focus mode keeps its own drag. The drag
            # belongs to this section, and endPendingEvents clears the mark. Each
            # press makes a new list, so a later drag is never taken for this one.
            self.outside_drag = None
            if event.modifiers() & Qt.ShiftModifier and not self.focus_mode:
                self.press_hit_selection = False
                self.outside_drag = [self.section]
            self.pointer_press_recorded = True
            self.press_only_clicks = False

    def pointerMove(self, event):
        """Called when mouse is moved in pointer mode."""
        # ignore if not clicking
        if not self.lclick:
            return

        # A dropped press or a tool switch cannot start a pointer gesture.
        if not self.pointer_press_recorded:
            return
        
        # the section changed under a Shift+drag (its release gets here first)
        if self.outside_drag and self.outside_drag[0] is not self.section:
            self.endPendingEvents()
            return

        # the press is from before the section changed (endLasso)
        if self.press_only_clicks and not self.is_moving_trace:
            return

        # keep track of possible lasso if insufficient time has passed
        if self.isSingleClicking():
            self.current_trace.append((event.x(), event.y()))
            return
        
        # left button is down and user clicked on a trace
        if self.is_moving_trace or (
            self.press_hit_selection and
            hitsSelection(self.selected_trace, self.section)
        ):
            if not self.is_moving_trace:  # user has just decided to move the trace
                self.is_moving_trace = True
                # remember which section the drag is carrying traces off of:
                # temp_hide below is set on this section, and the release can
                # only commit the move against this section (issue #108)
                self.moving_section = self.section
                # clear lasso trace
                self.current_trace = []
                # get pixel points
                self.moving_traces = []
                self.moving_points = []
                self.moving_flags = []
                for trace in self.section.selected_traces:
                    # hide the trace
                    self.section.temp_hide.append(trace)
                    # get points and other data
                    pix_points = self.section_layer.traceToPix(trace)
                    color = trace.color
                    closed = trace.closed
                    self.moving_traces.append((pix_points, color, closed))
                for ztrace, i in self.section.selected_ztraces:
                    # hide the ztrace
                    self.section.temp_hide.append(ztrace)
                    # get points and other data
                    point = ztrace.points[i][:2]
                    pix_point = self.section_layer.pointToPix(point)
                    color = ztrace.color
                    self.moving_points.append((pix_point, color))
                for flag in self.section.selected_flags:
                    # hide the flag
                    self.section.temp_hide.append(flag)
                    # get point and other data
                    pix_point = self.section_layer.pointToPix((flag.x, flag.y))
                    color = flag.color
                    self.moving_flags.append((pix_point, color))

                self.generateView(update=False)
            
            self.update()

        # no trace was clicked on OR user clicked on unselected trace
        # draw lasso for selecting traces
        else:
            if not self.is_selecting_traces:  # user just decided to group select traces
                self.is_selecting_traces = True
                self.activateMouseBoundaryTimer()
            if self.series.getOption("pointer")[0] == "rect":
                x2, y2 = event.x(), event.y()
                if self.current_trace:
                    x1, y1 = self.current_trace[0]
                else:
                    x1, y1 = self.clicked_x, self.clicked_y

                self.current_trace = [
                    (x1, y1),
                    (x2, y1),
                    (x2, y2),
                    (x1, y2)
                ]
                
            else:
                x = event.x()
                y = event.y()
                self.current_trace.append((x, y))

            # draw to screen
            self.update()
    
    def cancelTraceMove(
        self,
        reason : str = "A drag has to end on the section it started on.",
        put_back : str = "The traces you were dragging were put back.",
    ) -> bool:
        """Abandon a pointer drag in progress, putting back what it hid.

        A drag hides the traces it is carrying in its own section's
        ``temp_hide`` and draws them under the cursor instead, so only the
        release that ends the gesture can commit it. Anything that interrupts
        the drag in between used to leave it half-applied, and a section change
        is the interruption users reach (the scroll wheel pages sections, and
        the button can be held while it does): the release then translated the
        NEW section's selection, which ``changeSection`` has just emptied, so
        nothing moved, while the source section kept the dragged traces in its
        ``temp_hide`` -- invisible AND unselectable, because a temp-hidden trace
        is left out of ``traces_in_view``, until that section is reloaded. Work
        that looks deleted (issue #108).

        Restores visibility, drops the drag and says so. A gesture that quietly
        evaporates reads as lost work, the same reasoning as
        ``refuseLockedTraces``.

        Touches visibility and the drag state only, never trace data, so it is
        deliberately NOT gated on the object lock: a locked object's traces have
        to come back too (see the lock rule in ``refuseLockedTraces``).

            Params:
                reason (str): the notice's second line, why the drag ended;
                    None for no notice
                put_back (str): the notice's first line, what went back
            Returns:
                (bool): True if a drag was in progress and was cancelled
        """
        if not self.is_moving_trace:
            return False

        source = self.moving_section

        self.is_moving_trace = False
        self.moving_section = None
        self.moving_traces = []
        self.moving_points = []
        self.moving_flags = []
        self.current_trace = []

        # unhide on the section the drag started on, which is not necessarily
        # the one on screen now
        if source is not None:
            source.temp_hide = []

        # repaint before the modal below, so the restored traces are already
        # on screen behind it
        self.generateView()

        if reason is not None:
            notify(put_back + "\n" + reason)

        return True

    def pressHitSelection(self) -> bool:
        """Whether the pointer press was made on a selected item, so that its
        moves drag the selection."""
        return hitsSelection(self.selected_trace, self.section)

    def abandonTraceMove(self, reason : str) -> bool:
        """Put back a drag of the selection and ignore the rest of its press.

        For a change that deselects part of what a drag carries (Toggle hide
        all, focus mode). The release used to commit what was still selected,
        so the trace moved and its flag stayed behind. The whole drag goes
        back instead, and the press is dropped so the moves still to come
        cannot start a second drag of what is left.

        A press on the selection that has not started its drag yet (no move,
        or one inside the click tolerance) is dropped too: its next move would
        start a drag of what is left. Nothing has moved, so there is no notice.
        A lasso, a zoom and a press elsewhere are left alone.

            Params:
                reason (str): the notice's second line, why the drag ended
            Returns:
                (bool): True if a drag was in progress and was put back
        """
        # the drag may carry only a flag or a z-trace point
        if self.cancelTraceMove(
            reason, "The selection you were dragging was put back."
        ):
            self.dropPress()
            return True
        if self.pointer_press_recorded and self.pressHitSelection():
            self.dropPointerPress()
        return False

    def cancelLasso(self) -> bool:
        """Drop a lasso in progress without selecting anything.

        Only ``pointerRelease`` ends a lasso, and only the release of the
        lasso's own press, in pointer mode and outside a pinch, reaches it. A
        tool change, a pinch, or a right press that opened the context menu
        left the lasso flag, its points and the edge-pan timer behind: the
        points stayed on screen in the new tool's pen, and the timer kept
        panning the view whenever the cursor came near an edge.

        Dropped rather than committed: a selection made by a tool change, a
        pinch or a menu is one nobody asked for. Nothing is lost, so there is
        no notice.

        The press goes with it (``dropPress``). The button is usually still
        down, and the tool that inherits it must not act on a press it never
        saw. Otherwise a rectangle trace indexed the emptied
        ``current_trace``, a pencil or stamp drew, the knife cut, and the
        pointer, after the pinch or a switch back, started a second lasso and
        its timer.

            Returns:
                (bool): True if a lasso was in progress and was dropped
        """
        if not self.is_selecting_traces:
            return False

        self.is_selecting_traces = False
        self.current_trace = []
        self.deactivateMouseBoundaryTimer()
        self.dropPress()
        self.update()

        return True

    def dropPointerPress(self) -> bool:
        """Drop a pointer press that is not a lasso yet, with its points.

        From its first move the pointer keeps a press's points in
        ``current_trace``, in case it becomes a lasso, and only
        ``pointerRelease`` clears them. A pinch ignores that release, so the
        points outlasted it: a later lasso went around them as well as its
        own, and selected a region nobody had drawn around. Drops the press
        too (``dropPress``), as ``cancelLasso`` does for a lasso, so the moves
        after the pinch cannot carry it on.

        A drag of selected traces is left alone; that is its own gesture
        (``cancelTraceMove``).

            Returns:
                (bool): True if a pointer press was under way and was dropped
        """
        if (
            self.mouse_mode != POINTER
            or not self.pointer_press_recorded
            or self.is_moving_trace
            or self.is_selecting_traces
        ):
            return False

        self.current_trace = []
        self.dropPress()

        return True

    def endLasso(self):
        """End a lasso whose section is about to change under it.

        A press that is not a lasso yet can still select as a click, but its
        moves and its release start no lasso or drag on what comes next
        (pointerMove). For all else it stays the press it was.
        """
        if not self.cancelLasso() and self.pointer_press_recorded:
            self.press_only_clicks = True
            self.current_trace = []

    def dropPress(self):
        """Drop the press under way, so no tool acts on it again.

        What owns a gesture, and for how long:

        * The press that starts a gesture owns it until every button is up.
          The click flags (``lclick``, ``mclick``, ``rclick``) are that press;
          the tools read them, not the buttons.
        * A secondary press comes while the owning press is held: a second
          mouse button, or a tablet's barrel button with the tip down.
          ``mousePressEvent`` decides what it does. A middle or side press
          made with another button is ignored, a drag of the selection and the
          knife mid-cut ignore a right one, and else a right press takes over
          from the left one. Where that opens the context menu, the menu takes
          the press and ends a lasso under way.
        * A press made during a pinch is dropped as it arrives. Every mouse
          event is ignored while gesturing, so no tool sees it, and its click
          flags used to outlast the pinch: the moves after it acted on a
          press no tool had started.
        * Finger input on Windows is ignored before any of this, so it
          neither drops a press nor hands a dropped one back.
        * Dropping the press clears the click flags and the pointer's recorded
          press, and marks what is still held as dropped. A press that reports
          another button down as well joins the dropped one and is ignored.
          ``mousePressEvent`` reads the held buttons afresh, so otherwise the
          dropped button came back with it, for a tool that never saw it
          pressed. Only where a dialog took the left button does a right press
          open the menu; the press stays dropped.
        * The dropped press is over when every button is up: at the release
          that leaves none down, which finishes nothing, or a move that
          reports none. A press of one button alone, outside a pinch, starts
          afresh as well. Either the dropped button is up and its release
          never reached the field, or the device stopped reporting it (a
          barrel press can arrive alone), and a press cannot hand back a
          button it does not report.
        """
        self.lclick, self.rclick, self.mclick = False, False, False
        self.pointer_press_recorded = False
        self.press_dropped = True
        self.left_lost = False

    def cancelPan(self):
        """Discard the preview of a pan or zoom made with a mouse button."""
        if (
            self.is_panzooming
            and not self.is_gesturing
            and not self.mainwindow.is_zooming
        ):
            self.panzoomRelease()

    def endHeldPress(self):
        """End what the held button carries, because a dialog opens.

        The dialog takes the release: Qt sends the field nothing more of this
        press. What is dragged goes back, with no notice: that would be a
        second dialog. A line, a z-trace or a host link made with clicks goes
        on. A dialog opened by a release finds no button held, so that
        gesture finishes.
        """
        held = QApplication.mouseButtons()
        if not held:
            return
        self.trigger_edit_flag = False
        self.cancelPan()
        self.cancelTraceMove(None)
        self.cancelLasso()
        self.cancelRoiBoxDrag()
        self.dropPress()
        self.left_lost = Qt.LeftButton in held
        if not (self.is_line_tracing or self.hosted_trace):
            self.current_trace = []
        self.update()

    def pointerRelease(self, event):
        """Called when mouse is released in pointer mode."""
        self.pointer_press_recorded = False

        ## User single-clicked
        if self.lclick and self.isSingleClicking():
            
            ## If user selected a label id
            if self.zarr_layer and self.zarr_layer.selectID(
                self.mouse_x, self.mouse_y
            ):
                self.generateView(update=False)
                
            ## If user selected a trace
            elif self.selected_trace:
                
                ## normal trace selected
                if self.selected_type == "trace":

                    if not self.focus_mode:
                        self.selectTrace(self.selected_trace)

                    # Both focus-mode edits below rewrite a trace's name, which
                    # moves it out of one object and into another, so they keep
                    # a lock check. Clicking to select above does not: lock
                    # guards edits, not selection, and this branch used to be
                    # the reason a click on a locked object's trace did nothing.
                    if (
                        self.focus_mode and focus_edit_p(event, self.series) and
                        traceOnSection(self.selected_trace, self.section) and
                        not self.refuseLockedTraces([self.selected_trace])
                    ):

                        self.selectTrace(self.selected_trace)

                        clicked_focus_obj = focus_comparison(self.selected_trace, self.focus_mode)

                        if clicked_focus_obj:  ## remove is selecting same obj

                            split_name = f"{self.selected_trace.name}_split"

                            # The destination is generated rather than typed,
                            # but an object of that name can already exist and
                            # be locked, and then the split adds a trace to it.
                            # Guarded rather than returned early: the tail of
                            # `pointerRelease` still has to clear
                            # `current_trace`.
                            if not self.refuseLockedDestination(split_name):

                                self.setTraceAttributes(
                                    traces=[self.selected_trace],
                                    name=split_name,
                                    color=self.selected_trace.color,
                                    tags=self.selected_trace.tags,
                                    mode=self.selected_trace.fill_mode
                                )

                                # Record the split as an undo state, in the same
                                # order @field_interaction uses (issue #99). The
                                # split renames a trace out of the focused object
                                # and into a brand-new <obj>_split contour;
                                # without a state naming BOTH contours, a later
                                # undo restores the original trace while leaving
                                # the <obj>_split copy in place -- one trace
                                # becomes two.
                                self.saveState()
                                self.generateView()

                        else:  ## incorporate into obj

                            self.pasteAttributes()

                ## z-trace selected
                elif self.selected_type == "ztrace_pt":
                    self.selectZtrace(self.selected_trace)
                    
                ## flag selected
                elif self.selected_type == "flag":
                    self.selectFlag(self.selected_trace)
        
        ## User moved traces
        elif self.lclick and self.is_moving_trace:

            ## Drag that began on another section: cannot be committed here
            #
            # `endPendingEvents` normally catches this at the moment the section
            # changes, which is every route through `MainWindow.changeSection`.
            # This is the invariant behind that: `FieldWidget.changeSection` can
            # also be called directly, and the
            # commit below is only meaningful against the section the drag
            # started on. Identity, not section number: a mid-drag `reload`
            # rebuilds the section, and the carried traces belong to the old
            # object.
            if self.moving_section is not self.section:

                self.cancelTraceMove()

            else:

                ## Unhide traces
                self.section.temp_hide = []

                ## Save traces in final position
                self.is_moving_trace = False
                self.moving_section = None

                # Dropping a dragged trace is a modification to existing traces.
                # Checked here at the commit rather than in `pointerMove`, where
                # the drag begins: `notify` is modal, and raising a modal from
                # inside a move event with the button still held would block the
                # gesture it is reporting on. Unhiding above has already put the
                # traces back where they started, so the refused drag simply
                # snaps back.
                if self.refuseLockedTraces(self.section.selected_traces):
                    self.generateView(update=False)

                else:
                    dx = (event.x() - self.clicked_x) * self.series.screen_mag
                    dy = (event.y() - self.clicked_y) * self.series.screen_mag * -1
                    self.section.translateTraces(dx, dy)
                    self.generateView(update=False)
                    self.saveState()

        ## User selected an area (lasso) of traces
        elif self.lclick and self.is_selecting_traces:
            
            self.is_selecting_traces = False
            self.deactivateMouseBoundaryTimer()
            if self.outside_drag:
                self.selectTracesOutside(self.current_trace)
            else:
                selected_traces = self.section_layer.getTraces(self.current_trace)
                if selected_traces:
                    self.selectTraces(selected_traces, [])
        
        # clear any traces made
        self.current_trace = []
        self.update()
    
    def panzoomPress(self, x, y):
        """Initiates panning and zooming mode.
        
            Params:
                x: the x position of the start
                y: the y position of the start
        """
        self.clicked_x = x
        self.clicked_y = y
        self.endPendingEvents()
        # a pan or zoom moves what is drawn: a section a step moved to whose
        # drawing waits (defer_view) is drawn first
        if self.view_stale:
            self.generateView()
        self.field_pixmap_copy = self.field_pixmap.copy()
        
    def mousePanzoomPress(self, event):
        """Called when mouse is clicked in panzoom mode.
        
        Saves the position of the mouse.
        """
        if self.mainwindow.is_zooming:
            return
        self.panzoomPress(event.x(), event.y())
    
    def panzoomMove(self, new_x=None, new_y=None, zoom_factor=1):
        """Generates image output for panning and zooming.
        
            Params:
                new_x: the x from panning
                new_y: the y from panning
                zoom_factor: the scale from zooming
        """
        self.is_panzooming = True
        field = self.field_pixmap_copy
        # calculate pan
        if new_x is not None and new_y is not None:
            move_x = new_x - self.clicked_x
            move_y = new_y - self.clicked_y
        else:
            move_x, move_y = 0, 0
        # calculate new geometry of window based on zoom factor
        if zoom_factor is not None:
            xcoef = (self.clicked_x / self.pixmap_dim[0]) * 2
            ycoef = (self.clicked_y / self.pixmap_dim[1]) * 2
            w = self.pixmap_dim[0] * zoom_factor
            h = self.pixmap_dim[1] * zoom_factor
            x = (self.pixmap_dim[0] - w) / 2 * xcoef
            y = (self.pixmap_dim[1] - h) / 2 * ycoef
        else:
            x, y = 0, 0
            w, h = self.pixmap_dim
        # adjust field
        new_field = QPixmap(*self.pixmap_dim)
        new_field.fill(QColor(0, 0, 0))
        painter = QPainter(new_field)
        painter.drawPixmap(move_x + x, move_y + y, w, h, field)
        self.field_pixmap = new_field
        # the scale bar follows the stretched view, not the one before the zoom
        if self.mainwindow.mouse_palette:
            self.mainwindow.mouse_palette.followZoom(zoom_factor)
        self.update()

    def mousePanzoomMove(self, event):
        """Called when mouse is moved in panzoom mode."""
        if self.mainwindow.is_zooming:
            return
        # if left mouse button is pressed, do panning
        if self.lclick or self.mclick:
            self.panzoomMove(new_x=event.x(), new_y=event.y())
        # if right mouse button is pressed, do zooming
        elif self.rclick:
            # up and down mouse movement only
            move_y = event.y() - self.clicked_y
            zoom_factor = 1.005 ** (move_y) # 1.005 is arbitrary
            self.panzoomMove(zoom_factor=zoom_factor)
        
    def panzoomRelease(self, new_x=None, new_y=None, zoom_factor=None):
        """Generates image output for panning and zooming.
        
            Params:
                new_x: the x from panning
                new_y: the y from panning
                zoom_factor: the scale from zooming
        """
        section = self.section

        # zoom the series window
        if zoom_factor is not None:
            x_scaling = self.pixmap_dim[0] / (self.series.window[2] / section.mag)
            y_scaling = self.pixmap_dim[1] / (self.series.window[3] / section.mag)
            # calculate pixel equivalents for window view
            xcoef = (self.clicked_x / self.pixmap_dim[0]) * 2
            ycoef = (self.clicked_y / self.pixmap_dim[1]) * 2
            w = self.pixmap_dim[0] * zoom_factor
            h = self.pixmap_dim[1] * zoom_factor
            x = (self.pixmap_dim[0] - w) / 2 * xcoef
            y = (self.pixmap_dim[1] - h) / 2 * ycoef
            # convert pixel equivalents to field coordinates
            window_x = - x  / x_scaling / zoom_factor * section.mag
            window_y = - (self.pixmap_dim[1] - y - self.pixmap_dim[1] * zoom_factor)  / y_scaling / zoom_factor * section.mag
            self.series.window[0] += window_x
            self.series.window[1] += window_y
            self.series.window[2] /= zoom_factor
            # set limit on how far user can zoom in
            if self.series.window[2] < section.mag:
                self.series.window[2] = section.mag
            self.series.window[3] /= zoom_factor
            if self.series.window[3] < section.mag:
                self.series.window[3] = section.mag
            
        # move the series window
        if new_x is not None and new_y is not None:
            x_scaling = self.pixmap_dim[0] / (self.series.window[2] / section.mag)
            y_scaling = self.pixmap_dim[1] / (self.series.window[3] / section.mag)
            move_x = -(new_x - self.clicked_x) / x_scaling * section.mag
            move_y = (new_y - self.clicked_y) / y_scaling * section.mag
            self.series.window[0] += move_x
            self.series.window[1] += move_y
        
        self.is_panzooming = False        
        self.generateView()

    def mousePanzoomRelease(self, event):
        """Called when mouse is released in panzoom mode."""
        if self.mainwindow.is_zooming:
            return
        # set new window for panning
        if self.lclick or self.mclick:
            self.panzoomRelease(new_x=event.x(), new_y=event.y())
        # set new window for zooming
        elif self.rclick:
            move_y = event.y() - self.clicked_y
            zoom_factor = 1.005 ** (move_y)
            self.panzoomRelease(zoom_factor=zoom_factor)
    
    def tracePress(self, event):
        """Called when mouse is pressed in trace mode."""
        
        if self.is_line_tracing:
            
            self.linePress(event)
            self.trace_click_pending = False
            
        else:
            
            self.last_x = event.x()
            self.last_y = event.y()
            self.current_trace = [(self.last_x, self.last_y)]
            # only a left press made with no other button held can be a click
            self.trace_click_pending = (
                event.button() == Qt.LeftButton
                and event.buttons() == Qt.LeftButton
            )

        ## Start line tracing of only trace mode set
        trace_mode = self.series.getOption("trace_mode")
        
        if trace_mode == "poly":
            self.is_line_tracing = True
            self.activateMouseBoundaryTimer()
            self.mainwindow.checkActions()

    def traceMove(self, event):
        """Called when mouse is moved in trace mode."""
        
        if self.is_line_tracing:
            
            self.update()
            
        else:
            
            self.pencilMove(event)
    
    def isStillPress(self, event):
        """Check if the trace press has stayed within the click tolerance.

            Params:
                event: the release event
            Returns:
                (bool) True if the pointer, release included, never moved
                    farther than `click_tolerance` pixels from the press point
        """
        travel = max(
            self.click_travel,
            abs(event.x() - self.clicked_x),
            abs(event.y() - self.clicked_y),
        )
        return travel <= self.click_tolerance

    def traceRelease(self, event):
        """Called when mouse is released in trace mode."""
        
        trace_mode = self.series.getOption("trace_mode")

        # The slow-click rule applies to one release only: the one that ends
        # the left press `tracePress` started as a new trace, in the same
        # tool, with nothing in between (`endPendingEvents` and any later
        # press clear it).
        # Every other release is handled as before.
        click_pending, self.trace_click_pending = self.trace_click_pending, False

        ## User is already line tracing
        if self.is_line_tracing:
            self.lineRelease(event)

        ## User decided to line trace (in combo trace_mode): a quick click,
        ## or a press of any length that barely moved. The context menu
        ## takes its press, so its release cannot start a trace.
        elif self.lclick and trace_mode == "combo" and (
            self.isSingleClicking()
            or (click_pending and self.isStillPress(event))
        ):
            self.current_trace = [self.current_trace[0]]
            self.is_line_tracing = True
            self.activateMouseBoundaryTimer()
            self.mainwindow.checkActions()

        ## User is not line tracing
        elif not self.is_line_tracing:
            if (
                click_pending
                and (event.x(), event.y()) != (self.last_x, self.last_y)
            ):
                self.pencilMove(event)
            self.pencilRelease(event)

    def pencilMove(self, event):
        """Called when mouse is moved in pencil mode with the left mouse button pressed.

        Draws continued trace on the screen.
        """
        if self.lclick:
            # draw trace on pixmap
            x = event.x()
            y = event.y()
            
            if self.closed_trace_shape == "trace" or self.mouse_mode == OPENTRACE:
                
                self.current_trace.append((x, y))
                
            elif self.closed_trace_shape == "rect":
                
                x1, y1 = self.current_trace[0]
                self.current_trace = [
                    (x1, y1),
                    (x, y1),
                    (x, y),
                    (x1, y)
                ]
                
            elif self.closed_trace_shape == "circle":
                
                self.current_trace = ellipseFromPair(self.clicked_x, self.clicked_y, x, y)
                
            self.last_x = x
            self.last_y = y
            
            self.update()

    def pencilRelease(self, event):
        """Called when mouse is released in pencil mode.

        Completes and adds trace.
        """
        closed = (self.mouse_mode == CLOSEDTRACE)
        
        if self.lclick:
            
            if len(self.current_trace) < 2:
                return

            # the draw and its auto-merge are one operation for the ROI box
            with self.fieldOperation():
                name = self.tracing_trace.name
                contour_before = len(self.section.contours.get(name, []))
                drawn = self.drawnTraces(self.section.contours.get(name, []))
                self.newTrace(
                    self.current_trace,
                    self.tracing_trace,
                    closed=closed,
                    simplify=self.series.getOption("roll_average")
                )

                created = len(self.section.contours.get(name, [])) > contour_before
                if created and closed and len(self.current_trace) > 2:
                    self.autoMerge(drawn)
                
            self.current_trace = []
    
    def linePress(self, event):
        """Called when mouse is pressed in a line mode.
        
        Begins create a line trace.
        """
        x, y = event.x(), event.y()
        if self.lclick:  # begin/add to trace if left mouse button
            if self.is_line_tracing:  # continue trace
                self.current_trace.append((x, y))
                self.update()
    
    def lineRelease(self, event=None, override=False, log_event=True):
        """Called when mouse is released in line mode."""
        
        if override or self.rclick and self.is_line_tracing:  # complete existing trace if r-click
            
            closed = (self.mouse_mode == CLOSEDTRACE)

            self.is_line_tracing = False

            self.deactivateMouseBoundaryTimer()

            recreated = False

            if len(self.current_trace) > 1:

                current_trace_copy = self.current_trace.copy()

                # detect whether newTrace actually added the replacement: it is
                # a no-op when the trace layer is hidden (@field_interaction) or
                # when the retraced line collapses to < 2 points. The return
                # value cannot be used here because it carries log_event, which
                # is forced False while scissoring. Counting added_traces does
                # not work either: on a logged draw the table refresh inside
                # newTrace calls clearTracking() and empties that list before
                # newTrace returns. The contour itself is the only witness the
                # refresh cannot erase.
                name = self.tracing_trace.name
                contour_before = len(self.section.contours.get(name, []))
                drawn = self.drawnTraces(self.section.contours.get(name, []))

                # the draw and its auto-merge are one operation for the ROI
                # box; a Scissors cut is not, since the trace it holds still
                # counts until the cut ends below
                operation = (
                    nullcontext() if self.is_scissoring else self.fieldOperation()
                )
                with operation:
                    self.newTrace(
                        current_trace_copy,
                        self.tracing_trace,
                        closed=closed,
                        log_event=(log_event and (not self.is_scissoring))
                    )

                    recreated = len(self.section.contours.get(name, [])) > contour_before

                    if recreated and log_event and self.is_scissoring:
                        self.series.addLog(self.tracing_trace.name, self.section.n, "Modify trace(s)")

                    # A logged draw saves its undo state inside newTrace, and
                    # autoMerge folds the merge into that state. A cut is not
                    # logged there, so it saves its state here, before the merge:
                    # otherwise autoMerge drops the state holding the section from
                    # before the cut, and Undo gives back the merged trace.
                    if recreated and self.is_scissoring:
                        self.saveState()

                    if recreated and closed and len(self.current_trace) > 2:
                        self.autoMerge(drawn)

            self.current_trace = []

            if self.is_scissoring:

                self.is_scissoring = False
                index = self.scissors_index
                self.scissors_index = None

                # The scissors pickup deletes the original trace up front
                # (scissorsPress) and relies on this completion to recreate it.
                # If the replacement was never created -- most importantly while
                # the trace layer is hidden, where newTrace is suppressed -- put
                # the original trace back instead of silently destroying the
                # user's work. See upstream issue #51. It goes back in its old
                # place in its contour, so the Trace List rows that index into
                # it still match.
                if not recreated and self.tracing_trace is not None:
                    self.section.addTrace(
                        self.tracing_trace, log_event=False, index=index
                    )
                    self.section.addSelectedTrace(self.tracing_trace)

                self.setMouseMode(SCISSORS)
                self.setTracingTrace(
                    self.mainwindow.mouse_palette.selectedTrace()
                )

                ## NOTE: saveState is usually invoked through newTrace; however,
                ## because this event is not logged through that function,
                ## saveState must be called explicitly: above for a finished
                ## cut, here for the original trace put back.
                if not recreated:
                    self.saveState()
                self.generateView()
                
            else:

                self.update()

    def cancelScissors(self):
        """Back out of a scissors cut and put the original trace back.

        The pickup in scissorsPress removes the trace without logging it or
        saving an undo state, so backing out has to restore it here. The
        section ends up as it was before the pickup: the trace in its old
        place in its contour, no log entry and no undo state.

        The trace is not selected again. The pickup deselected everything,
        and a held Backspace keeps repeating after this cancel; with the
        trace selected, the next repeat would delete it.
        """
        self.is_scissoring = False
        self.is_line_tracing = False
        self.current_trace = []
        self.deactivateMouseBoundaryTimer()

        trace = self.tracing_trace
        index = self.scissors_index
        self.scissors_index = None
        if trace is not None:
            # back in its old place, so the contour order and the Trace List
            # rows that index into it are as they were before the pickup
            self.section.addTrace(trace, log_event=False, index=index)
            # the pickup's removal and this add cancel out; drop one entry
            # of each so the trace is not tracked (and drawn) twice, and any
            # other pending edits stay tracked
            for tracked in (self.section.added_traces, self.section.removed_traces):
                for i in range(len(tracked) - 1, -1, -1):
                    if tracked[i] is trace:
                        del tracked[i]
                        break

        self.setMouseMode(SCISSORS)
        self.setTracingTrace(
            self.mainwindow.mouse_palette.selectedTrace()
        )
        self.generateView()

    def cancelOpenScissorsCut(self):
        """Back out of a scissors cut that is still open, before a write or reload.

        Until a cut ends, its trace lives outside the section. A save in that
        window wrote the section without it and marked the series saved, and
        a close then deleted the working folder, so the trace was permanently
        lost. Anything that writes or rereads the field's section, or records
        an undo state of it (saveState), calls this first, and the trace goes
        back exactly as it was, as with Backspace.

        Backing out rather than finishing is deliberate. Finishing would save
        a cut nobody finished: on an open trace the pickup has already dropped
        the shorter side of the click.

        Does nothing unless a cut is open. lineRelease clears is_line_tracing
        before it finishes a cut, so a save reached from inside it, through a
        table refresh, leaves the cut alone.

        The trace goes back into self.section, so this relies on the cut
        being on the section shown: every section change, paging through
        MainWindow.changeSection or a 3D double-click through moveTo, ends
        the gesture with endPendingEvents before the field moves, and a cut
        never outlives its section.

        Undo is the one exception, and finishes the cut instead
        (finishOpenScissorsCut) unless the trace layer is hidden.

            Returns:
                (bool): True if a cut was open and is now backed out
        """
        if self.is_scissoring and self.is_line_tracing:
            self.cancelScissors()
            return True
        return False

    def finishOpenScissorsCut(self):
        """Finish a scissors cut that is still open, as a right-click would.

        MainWindow.undo calls this before its own save. Finished, the cut is
        an edit with an undo state, so that Undo takes back the cut and
        nothing older, and Redo brings the cut back. Left to the save, the
        cut would be backed out with no state, and the Undo would take the
        edit made before it.

        Not for a hidden trace layer, where newTrace refuses the finished
        trace and lineRelease puts the original back with a state that
        changes nothing. Undo backs the cut out there instead.

        Does nothing unless a cut is open.
        """
        if self.is_scissoring and self.is_line_tracing:
            self.lineRelease(override=True)

    def stampPress(self, event):
        """Called when mouse is pressed in stamp mode.
        
        Creates a stamp centered on the mouse location.
        """
        # get mouse coords and convert to field coords
        if self.lclick:
            self.is_drawing_rad = False
            self.clicked_x, self.clicked_y = event.x(), event.y()
    
    def stampMove(self, event):
        """Called when mouse is moved in stamp mode."""
        if not self.lclick:
            return
        
        self.current_trace = [
            (self.clicked_x, self.clicked_y),
            (event.x(), event.y())
        ]

        if not self.isSingleClicking():
            self.is_drawing_rad = True

        self.update()
    
    def stampRelease(self, event):
        """Called when mouse is released in stamp mode."""
        # user single-clicked
        if self.lclick and self.isSingleClicking():
            self.placeStamp(event.x(), event.y(), self.tracing_trace)
        # user defined a radius
        elif self.lclick and self.is_drawing_rad:
            x, y = event.x(), event.y()
            r = distance(
                *pixmapPointToField(
                    self.clicked_x,
                    self.clicked_y,
                    self.pixmap_dim,
                    self.series.window,
                    self.section.mag
                ),
                *pixmapPointToField(
                    x,
                    y,
                    self.pixmap_dim,
                    self.series.window,
                    self.section.mag
                ),
            ) / 2
            stamp = self.tracing_trace.copy()
            stamp.resize(r)
            center = (
                (x + self.clicked_x) / 2,
                (y + self.clicked_y) / 2
            )
            self.placeStamp(*center, stamp)
        
        self.current_trace = []
        self.is_drawing_rad = False
        self.update()
    
    def gridPress(self, event):
        """Creates a grid on the mouse location."""
        # get mouse coords and convert to field coords
        if self.lclick:
            pix_x, pix_y = event.x(), event.y()
            self.placeGrid(
                pix_x, pix_y,
                self.tracing_trace,
                *tuple(self.series.getOption("grid"))
            )
    
    def gridRelease(self, event):
        """Called when mouse is released in grid mode."""
        self.update()
    
    def scissorsPress(self, event):
        """Identifies the nearest trace and allows user to poly edit it."""
        # select, deselect or move
        if self.lclick:
            self.selected_trace, self.selected_type = self.section_layer.getTrace(
                self.clicked_x,
                self.clicked_y
            )
            if self.selected_type == "trace":
                if self.series.getAttr(self.selected_trace.name, "locked"):
                    notify(
                        "Cannot modify locked objects.\n"
                        "Please unlock before modifying."
                    )
                    return
                trace = self.selected_trace
                # here too, since a redraw below can fail before the selection
                # is cleared, and Backspace would then delete the trace
                self.section.deselectAllTraces()
                self.deselectAllTraces()
                line = self.section_layer.traceToPix(trace)

                # find the index of the closest point
                least_dist = distance(self.clicked_x, self.clicked_y, *line[0])
                least_i = 0
                for (i, p) in enumerate(line):
                    d = distance(self.clicked_x, self.clicked_y, *p)
                    if d < least_dist:
                        least_dist = d
                        least_i = i

                # reverse the trace if closed (to operate same as legacy version)
                if trace.closed:
                    mode = CLOSEDTRACE
                    line = line[least_i:] + line[:least_i]
                    line.reverse()
                else:
                    mode = OPENTRACE
                    # calculate distance for each segment
                    seg1 = line[:least_i+1]
                    seg2 = line[least_i:]
                    if lineDistance(seg2, closed=False) > lineDistance(seg1, closed=False):
                        line = seg2[::-1]
                    else:
                        line = seg1

                # Draw the section without the trace, and take the trace out
                # only once that has worked: a redraw that fails leaves it in
                # its place in the section. Its object counts as edited in this
                # redraw, so the ROI box shows the same traces now and while
                # the cut is open.
                hidden, edited = self.section.temp_hide, self.section.modified_contours
                try:
                    try:
                        self.section.temp_hide = hidden + [trace]
                        self.section.modified_contours = edited | {trace.name}
                        self.generateView(generate_image=False)
                    finally:
                        # before the removal: an error here must not cost the trace
                        self.section.temp_hide = hidden
                        self.section.modified_contours = edited
                    # remember where the trace sits in its contour, so a cancel can
                    # put it back in the same place (Trace List rows are indexes)
                    index = self.section.contours[trace.name].index(trace)
                    self.section.deleteTraces([trace], log_event=False)
                except BaseException:
                    # the picture may lack the trace: read all in the next redraw
                    self.series.picture_out_of_date = True
                    raise

                # From here on the cut is open, and a save, Undo or Backspace
                # puts the trace back or finishes the cut.
                self.scissors_index = index
                self.tracing_trace = trace
                self.current_trace = line
                self.mouse_mode = mode
                self.is_scissoring = self.is_line_tracing = True
                self.activateMouseBoundaryTimer()
                self.mainwindow.checkActions()
                self.update()

    def knifePress(self, event):
        """Called when mouse is pressed in knife mode.

        Begins creating a new trace.
        """
        self.last_x = event.x()
        self.last_y = event.y()
        self.current_trace = [(self.last_x, self.last_y)]

    def knifeMove(self, event): 
        """Called when mouse is moved in knife mode with a mouse button pressed.

        Draws continued knife trace on the screen.
        """

        if self.lclick:
            # draw knife trace on pixmap
            x = event.x()
            y = event.y()
            self.current_trace.append((x, y))
            self.update()

    def knifeRelease(self, event):
        """Called when mouse is released in knife mode.

        Completes and adds trace.
        """

        if self.lclick:
            self.cutTrace(self.current_trace)
            
        self.current_trace = []
        
        self.update()
    
    def roiBoxPoint(self, event) -> tuple:
        """The field point under the mouse in ROI box mode, held to the edge
        of the field when the mouse is outside it."""
        w, h = self.pixmap_dim
        return pixmapPointToField(
            min(max(event.x(), 0), w),
            min(max(event.y(), 0), h),
            self.pixmap_dim,
            self.series.window,
            self.section.mag
        )

    def roiBoxPress(self, event):
        """Called when mouse is pressed in ROI box mode: starts a click or a
        drag, which the release finishes."""
        if not self.lclick:
            return
        self.roi_box_drag_start = self.roiBoxPoint(event)
        self.roi_box_drag_end = None

    def roiBoxMove(self, event):
        """Called when mouse is moved in ROI box mode: once the press is a
        drag, the dragged rectangle is drawn as a preview. The box itself
        does not change until the release."""
        if not self.lclick or self.roi_box_drag_start is None:
            return
        if self.isSingleClicking() or not self.roi_box_drag_draws:
            return
        self.roi_box_drag_end = self.roiBoxPoint(event)
        self.update()

    def roiBoxRelease(self, event):
        """Called when mouse is released in ROI box mode.

        A click places a box of the kept size at the press: its center there,
        or its upper-left corner with the corner anchor. A drag is the box:
        its center is the middle of the dragged rectangle and its size, kept
        for later clicks, is the rectangle's. With drags off in the tool's
        options, a drag is a click at the press. Either one turns ROI mode on
        if it was off and ends following an object. View-only, so no undo
        state is saved.
        """
        start = self.roi_box_drag_start
        self.roi_box_drag_start = None
        self.roi_box_drag_end = None
        if not self.lclick or start is None:
            self.update()
            return

        center = self.roiBoxCenterAt(start)
        if self.roi_box_drag_draws and not self.isSingleClicking():
            (x1, y1), (x2, y2) = start, self.roiBoxPoint(event)
            # a rectangle with no width or height is a click
            if x1 != x2 and y1 != y2:
                center = ((x1 + x2) / 2, (y1 + y2) / 2)
                self.roi_box_size = (abs(x2 - x1), abs(y2 - y1))

        self.roi_box_on = True
        self.roi_box_center = center
        # a box placed with the tool stays where it is put
        self.roi_follow_name = None
        self.roi_follow_from = None
        self.generateView()

    def roiBoxCenterAt(self, point : tuple) -> tuple:
        """The center of a box of the kept size placed by a click at a field
        point: the point itself, or with the corner anchor, the point as the
        box's upper-left corner (field y grows upward)."""
        x, y = point
        if self.roi_box_anchor == "corner":
            w, h = self.roi_box_size
            return (x + w / 2, y - h / 2)
        return (x, y)

    def cancelRoiBoxDrag(self) -> bool:
        """Drop an ROI box click or drag in progress, leaving the box as it
        was. The press goes with it (``dropPress``), so its release does
        nothing.

            Returns:
                (bool): True if a press in ROI box mode was under way
        """
        if self.roi_box_drag_start is None:
            return False
        self.roi_box_drag_start = None
        self.roi_box_drag_end = None
        self.dropPress()
        self.update()
        return True

    def flagRelease(self, event):
        """Called when mouse is released in flag mode."""
        if self.lclick and self.series.getOption("show_flags") != "none":
            default_name = self.series.getOption("flag_name")
            if not default_name:
                self.section.save()  # ensure all flags are in the series data object
                flag_count = self.series.data.getFlagCount()
                default_name = f"flag_{flag_count + 1}"
            structure = [
                ["Name:", (True, "text", default_name)],
                ["Color:", ("color", self.series.getOption("flag_color")), ""],
                ["Comment (opt):"],
                [("textbox", "")]
            ]
            response, confirmed = QuickDialog.get(self, structure, "Flag")
            if not confirmed:
                return
            
            pix_x, pix_y = event.x(), event.y()
            title = response[0]
            color = response[1]
            comment = response[2]
            self.placeFlag(
                title,
                pix_x, pix_y,
                color,
                comment
            )

        self.update()
    
    def hostPress(self, event):
        """Called when mouse is pressed in host mode."""
        pass
    
    def hostMove(self, event):
        """Called when mouse is moved in host mode."""
        if self.hosted_trace:
            self.current_trace = self.current_trace[:1]
            self.current_trace.append((self.mouse_x, self.mouse_y))

    def hostRelease(self, event):
        """Called when mouse is released in host mode."""
        # cancel operation if user right-clicked
        if self.rclick and self.hosted_trace:
            self.hosted_trace = None
            self.current_trace = []
            self.update()
            return

        # a host is series-wide, so it waits for the ROI box to be off
        if self.refuseWhileRoiBox():
            self.hosted_trace = None
            self.current_trace = []
            self.update()
            return
        
        closest, closest_type = self.section_layer.getTrace(self.mouse_x, self.mouse_y)
        if self.hosted_trace:
            if closest_type == "trace":
                host = closest.name
                hosted = self.hosted_trace.name
                if host == hosted:
                    notify("An object cannot be a host of itself.")
                elif hosted in self.series.getObjHosts(host, traverse=True):
                    notify("Objects cannot be hosts of each other.")
                else:
                    self.series_states.addState()
                    self.series.host_tree.add(
                        hosted, 
                        [host],
                    )
                    self.table_manager.updateObjects(self.series.host_tree.getObjToUpdate([hosted, host]))
                    self.section.clearTracking()
            self.hosted_trace = None
            self.current_trace = []
        else:
            if closest_type == "trace":
                self.hosted_trace = closest
                self.current_trace = [(self.mouse_x, self.mouse_y)]
            else:
                self.hosted_trace = None
                self.current_trace = []
        self.update()

    def ztoolPress(self, event):
        """Called when mouse is pressed in ztool mode."""
        
        if self.lclick:  # L-click

            x, y, s = event.x(), event.y(), self.section.n

            tform = self.section.tform
            point = pixmapPointToField(x, y, self.pixmap_dim, self.series.window, self.section.mag)
            x, y = tform.map(*point, inverted=True)

            if not self.is_z_tracing:  # first point
                
                self.current_trace = [(x, y)]
                self.current_ztrace = [(x, y, s)]

                self.is_z_tracing = True
                self.is_line_tracing = True

                self.activateMouseBoundaryTimer()
                self.mainwindow.checkActions()

            else:  # subsequent points
                
                self.current_trace.append((x, y))
                self.current_ztrace.append((x, y, s))

                self.update()

        else:  # R-click

            pass

    def ztoolMove(self, event):
        """Called when mouse is moved in ztool mode."""

        pass

    def ztoolRelease(self, event):
        """Called when mouse is released in ztool mode."""

        if self.rclick and self.is_z_tracing:  # complete ztrace if R-click
            
            self.is_z_tracing = False
            self.is_line_tracing = False

            self.deactivateMouseBoundaryTimer()

            if len(self.current_trace) > 1:

                self.series_states.addState()

                self.series.createZtrace(
                    self.tracing_trace.name,
                    cross_sectioned=True,
                    z_points=self.current_ztrace,
                    ztrace_color=self.tracing_trace.color
                )
                
                self.mainwindow.field.table_manager.updateZtraces()
                self.series.clearTracking()
                    
                self.current_trace = []
                self.current_ztrace = []

                self.generateView()
                
            else:
                
                self.update()

