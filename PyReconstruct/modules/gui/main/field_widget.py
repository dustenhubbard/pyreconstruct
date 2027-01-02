"""The field widget."""


import os
import time

from PySide6.QtWidgets import (
    QLabel,
    QMainWindow, 
    QWidget,
    QGestureEvent,
)
from PySide6.QtCore import (
    Qt, 
    QEvent,
    QTimer,
)
from PySide6.QtGui import (
    QPixmap, 
    QPainter, 
    QPointingDevice,
    QCursor,
    QTransform,
    QAction
)

from PyReconstruct.modules.gui.utils import get_clicked, notify
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.constants import locations as loc

from .field_widget_5_mouse import (
    POINTER, 
    PANZOOM, 
    KNIFE, 
    SCISSORS, 
    CLOSEDTRACE, 
    OPENTRACE, 
    STAMP, 
    GRID, 
    FLAG, 
    HOST,
    ZTOOL,
    ROI_BOX
)
from .field_widget_7_view import FieldWidgetView
from .vesicle_map_view import VesicleMapView
from . import field_widget_2_trace

# The mouse tools whose press can lead to an edit made from the section shown:
# a change to it, or to series data taken from it. The host tool links the
# traces it picks there, and the z-trace tool takes its points there. The rest
# select or view.
SECTION_TOOLS = (KNIFE, SCISSORS, CLOSEDTRACE, OPENTRACE, STAMP, GRID, FLAG, HOST, ZTOOL)


class FieldWidget(QWidget, FieldWidgetView):
    """
    Final field class that handles all GUI functions.
    """

    def __init__(self, series : Series, mainwindow : QMainWindow):
        """Create the field widget.
        
            Params:
                series (Series): the series object
                mainwindow (MainWindow): the main window that contains this widget
        """
        super().__init__(mainwindow)
        self.initAttrs(series, mainwindow)

        self.setMouseTracking(True)

        # Enable touch gestures. setAttribute, not an assignment: the line
        # here used to read `Qt.WA_AcceptTouchEvents = True`, which rebinds
        # the ENUM on the Qt namespace process-wide and enables nothing
        # (found 2026-08-28). Pinch has therefore always ridden Qt's native-
        # gesture path on macOS; the attribute now actually says what the
        # grabGesture below needs on touch platforms.
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents)
        gestures = [Qt.GestureType.PinchGesture]
        for g in gestures:
            self.grabGesture(g)
        self.is_gesturing = False

        # set initial geometry to match parent
        parent_rect = self.mainwindow.geometry()
        self.pixmap_dim = parent_rect.width(), parent_rect.height()-20
        self.setGeometry(0, 0, *self.pixmap_dim)

        # pencil cursors
        pencil_pm = QPixmap(os.path.join(loc.img_dir, "pencil.cur"))
        self.pencil_r = QCursor(
            pencil_pm,
            hotX=5, hotY=5
        )
        self.pencil_l = QCursor(
            pencil_pm.transformed(QTransform(-1, 0, 0, 1, 0, 0)),
            hotX=pencil_pm.width()-5, hotY=5
        )

        # set up the information display widget
        self.hover_display_timer = QTimer(self)
        self.hover_display_timer.setSingleShot(True)
        self.hover_display_timer.timeout.connect(
            self.displayHoverInfo
        )

        # set up flag edit event
        self.edit_flag_event = QAction(self)
        self.edit_flag_event.triggered.connect(self.editFlag)
        self.trigger_edit_flag = False

        # set the cursor
        self.mouse_mode = POINTER
        self.setCursor(QCursor(Qt.ArrowCursor))

        # labels shown and placed by placeHint: focus mode's, and the vesicle
        # map's under it. Their own style sheet so the dark theme's QLabel rule
        # does not repaint them; plain text so an object name is never read as
        # markup; clicks go to the field.
        self.focus_hint, map_hint = QLabel(self), QLabel(self)
        for hint in (self.focus_hint, map_hint):
            hint.setTextFormat(Qt.PlainText)
            hint.setAttribute(Qt.WA_TransparentForMouseEvents)
            hint.setStyleSheet(
                "QLabel { background-color: rgba(0, 0, 0, 170); color: white;"
                " border-radius: 4px; padding: 4px 8px; }"
            )
            hint.hide()
        self.vesicle_map = VesicleMapView(self, map_hint)

        self.createField(series)

        self.show()
    
    def resizeEvent(self, event):
        """Scale field window if main window size changes.
        
        Overwritten from QWidget Class.
        """
        # resize the mouse palette
        self.mainwindow.mouse_palette.resize()

        # resize the zarr palette
        if self.mainwindow.zarr_palette:
            self.mainwindow.zarr_palette.placeWidgets()
        
        # ensure field is below palettes
        self.lower()

        w = event.size().width()
        h = event.size().height()

        # Scale the view window by the exact pixel change, centered, so the
        # magnification never moves on a widget resize. resizeWindow's
        # aspect fixer only ever GROWS a dimension, so without this a shrink
        # (collapsing the lists, narrowing the main window) zoomed the view
        # out a little, and grow-then-shrink cycles drifted outward forever.
        old_w, old_h = self.pixmap_dim if self.pixmap_dim else (0, 0)
        window = getattr(self.series, "window", None)
        if old_w and old_h and window and (w != old_w or h != old_h):
            center_x = window[0] + window[2] / 2
            center_y = window[1] + window[3] / 2
            window[2] *= w / old_w
            window[3] *= h / old_h
            window[0] = center_x - window[2] / 2
            window[1] = center_y - window[3] / 2
            # Pending vertices use screen pixels, so follow the image's
            # translation as the centered view grows or shrinks.
            dx, dy = (w - old_w) / 2, (h - old_h) / 2
            self.current_trace = [(x + dx, y + dy) for x, y in self.current_trace]

        self.pixmap_dim = (w, h)
        self.generateView()

    def paintEvent(self, event):
        """Called when self.update() and various other functions are run.
        
        Overwritten from QWidget.
        Paints self.field_pixmap onto self (the widget).
        """
        field_painter = QPainter(self)

        # draw the field
        field_painter.drawPixmap(0, 0, self.field_pixmap)
        self.paintBorder(field_painter)
        self.paintRoiBox(field_painter)
        self.paintWorkingTrace(field_painter)
        self.paintText(field_painter)

        field_painter.end()

    def event(self, event):
        """Overwritten from QWidget.event.
        
        Added to catch gestures and order events.
        """
        if event.type() == QEvent.Gesture:
            self.gestureEvent(event)
        elif event.type() == QEvent.ZOrderChange:
            r = super().event(event)
            self.lower()
            return r
        elif event.type() == QEvent.WindowBlocked:
            self.endHeldPress()

        return super().event(event)

    def gestureEvent(self, event : QGestureEvent):
        """Called when gestures are detected."""
        g = event.gesture(Qt.PinchGesture)

        if g.state() == Qt.GestureState.GestureStarted:
            self.is_gesturing = True
            # Every mouse event is ignored while gesturing, the release
            # included, so a lasso under way could never finish, and the pinch
            # moves the view out from under its points. A pointer press that
            # is not a lasso yet keeps its points until that same release.
            self.cancelLasso()
            self.dropPointerPress()
            p = g.centerPoint()
            if os.name == "nt":
                p = self.mapFromGlobal(p)
            self.clicked_x, self.clicked_y = p.x(), p.y()
            self.panzoomPress(self.clicked_x, self.clicked_y)

        elif g.state() == Qt.GestureState.GestureUpdated:
            p = g.centerPoint()
            if os.name == "nt":
                p = self.mapFromGlobal(p)
            x, y = p.x(), p.y()
            self.panzoomMove(x, y, g.totalScaleFactor())

        elif g.state() == Qt.GestureState.GestureFinished:
            self.is_gesturing = False
            p = g.centerPoint()
            if os.name == "nt":
                p = self.mapFromGlobal(p)
            x, y = p.x(), p.y()
            self.panzoomRelease(x, y, g.totalScaleFactor())
        
    def mousePressEvent(self, event):
        """Called when mouse is clicked.
        
        Overwritten from QWidget class.
        """
        # ignore ALL finger touch for windows
        #
        # Before anything else: an ignored press changes nothing, so a dropped
        # press stays dropped (`dropPress`) and the click flags stay the mouse
        # button's. The tap still gives the field focus.
        if os.name == "nt":
            if event.pointerType() == QPointingDevice.PointerType.Finger:
                self.setFocus()
                return

        # Only a press `tracePress` takes as a new trace can end in a slow
        # click; a second button, the menu or a dropped press cannot
        # (see traceRelease).
        self.trace_click_pending = False

        ## Define conditions to restrict showing context menu
        exclude_context = any(
            (
                self.mouse_mode in (PANZOOM, ZTOOL),
                self.is_line_tracing,
                self.hosted_trace
            )
        )

        # A press made while a dropped press is still held joins it, and
        # reading the held buttons below would hand the dropped one back
        # (`dropPress`). Qt can go on reporting a left button whose release a
        # dialog took, so a right press still opens the menu then.
        if self.press_dropped:
            if len(event.buttons()) <= 1:
                self.press_dropped = False
            else:
                if event.button() == Qt.LeftButton:  # pressed again
                    self.left_lost = False
                if (
                    exclude_context or not self.left_lost
                    or event.buttons() != Qt.LeftButton | Qt.RightButton
                ):
                    return

        # A side button pressed with another one held is no press of its own:
        # it read as a second left press, which started the drag again. A drag
        # of the selection takes no right press either: the menu left what the
        # drag carried hidden.
        if (
            len(event.buttons()) > sum(get_clicked(event)) > 0
            and event.button() not in (Qt.LeftButton, Qt.MiddleButton, Qt.RightButton)
        ) or (self.is_moving_trace and self.lclick and event.button() != Qt.LeftButton):
            return

        # a fresh press: a refused right press whose release never came owes
        # no notice any more
        self.held_notice_section = None

        # check what was clicked
        self.lclick, self.mclick, self.rclick = get_clicked(event)

        # A knife stroke in progress owns the gesture.
        #
        # A drawing tablet's barrel button, or any stray second press, used to
        # fall through the "favor right click" branch below, which clears
        # `current_trace` and drops `lclick`, and then raise the field context
        # menu over the object being cut. The cut was lost and a menu nobody
        # asked for appeared under a still-moving pen, one release away from
        # "Delete selected". Ignoring the press keeps the stroke alive;
        # `knifeRelease` still commits it when the pen comes up.
        #
        # `lclick` is forced back on because the press may report only the
        # secondary button, and `knifeRelease` reads `lclick` to decide whether
        # to cut. Same idea as `is_line_tracing` in `exclude_context` below: a
        # gesture that is already underway is not a place for a context menu.
        # The knife's right-click dialog turns this off for anyone who wants the
        # old escape hatch.
        if (
            self.rclick
            and self.mouse_mode == KNIFE
            and self.current_trace
            and self.series.getOption("knife_ignore_secondary_click")
        ):
            self.lclick, self.rclick, self.mclick = True, False, False
            return

        # ignore middle clicks combined with other clicks
        if self.mclick and (self.lclick or self.rclick):
            if self.is_panzooming:
                self.lclick = False
                self.rclick = False
            else:
                self.mclick = False
            return
        # favor right click if both left and right are clicked
        if self.lclick and self.rclick:
            if not self.is_line_tracing:
                self.current_trace = []
            self.lclick = False

        self.setFocus()
        self.mouse_x = event.x()
        self.mouse_y = event.y()
        if not self.is_gesturing:
            self.clicked_x = self.mouse_x
            self.clicked_y = self.mouse_y
        self.click_time = time.time()
        self.single_click = True
        self.click_travel = 0

        # if any finger touch
        #
        # No tool sees a press made during a pinch, so it is dropped rather
        # than left in the click flags for the moves after the pinch
        # (`dropPress`).
        if self.is_gesturing:
            self.dropPress()
            return

        # pan if middle button clicked
        if self.mclick:
            self.mousePanzoomPress(event)
            return

        if self.rclick and not exclude_context:  # open context menu

            # The menu takes the press, and a lasso under way ends as it does
            # on a tool change. Mid-lasso, this is a second button or a
            # tablet's barrel button. An ROI box drag ends without changing
            # the box.
            self.cancelLasso()
            self.cancelRoiBoxDrag()

            clicked_label = None

            if self.zarr_layer:
                clicked_label = self.zarr_layer.getID(event.x(), event.y())

            self.clicked_trace, clicked_type = self.section_layer.getTrace(event.x(), event.y())

            self.mainwindow.checkActions(clicked_label=clicked_label)
            self.lclick, self.rclick, self.mclick = False, False, False

            if clicked_label:
                self.mainwindow.label_menu.exec(event.globalPos())

            elif clicked_type == "flag":
                self.trigger_edit_flag = True

            else:
                self.mainwindow.field_menu.exec(event.globalPos())

            self.mainwindow.checkActions()

            return

        # A tool that edits from the section takes no press on a held copy
        # (refuseHeldSection): dropped, so its moves and release do nothing.
        # The scissors would take the trace out at this press. The pointer
        # still selects; a drag of what it selected is refused at its release
        #
        # A right press (the z-trace tool's finish) says why at its release
        # instead. The notice is modal, and one opened during a right press
        # took the release with it on macOS: Qt kept the right button down,
        # so every later press joined the dropped one and the field and the
        # palette took no click until the next right-click. The notice names
        # the section refused here, also if another section is shown by the
        # release.
        #
        # A right press with a Host link pending only cancels the link at its
        # release (hostRelease), which reads and changes nothing, so a held
        # copy takes it, and so does a locked object on the palette.
        cancels_link = self.mouse_mode == HOST and self.rclick and self.hosted_trace
        if self.mouse_mode in SECTION_TOOLS and not cancels_link:
            predates = getattr(self.section, "predatesPutBack", None)
            if self.rclick and predates is not None and predates() is True:
                self.dropPress()
                self.held_notice_section = self.section.n
                return
            if field_widget_2_trace.refuseHeldSection(self):
                self.dropPress()
                return

        if self.mouse_mode == POINTER:
            self.pointerPress(event)

        elif self.mouse_mode == PANZOOM:
            self.mousePanzoomPress(event) 

        elif self.mouse_mode == KNIFE:
            self.knifePress(event)

        elif self.mouse_mode == SCISSORS:
            self.scissorsPress(event)

        elif self.mouse_mode == ZTOOL:
            self.ztoolPress(event)

        elif self.mouse_mode == ROI_BOX:
            self.roiBoxPress(event)

        elif cancels_link:
            self.hostPress(event)
        
        elif self.usingLocked():
            notify(
                "Cannot modify locked objects.\n"
                "Please unlock before modifying."
            )

        elif self.mouse_mode in (CLOSEDTRACE, OPENTRACE):
            self.tracePress(event)
            
        elif self.mouse_mode == STAMP:
            self.stampPress(event)
            
        elif self.mouse_mode == GRID:
            self.gridPress(event)
            
        elif self.mouse_mode == HOST:
            self.hostPress(event)

    def mouseMoveEvent(self, event):
        """Called when mouse is moved.
        
        Overwritten from QWidget class.
        """
        # keep track of position
        self.mouse_x = event.x()
        self.mouse_y = event.y()
        self.single_click = False

        # ignore ALL finger touch for windows
        if os.name == "nt":
            if event.pointerType() == QPointingDevice.PointerType.Finger:
                return

        # if any finger touch
        if self.is_gesturing:
            return

        self.trackClickTravel(event)
        
        # check if user is zooming with the mouse wheel
        if self.mainwindow.is_zooming:
            self.panzoomRelease(zoom_factor=self.mainwindow.zoom_factor)
            self.mainwindow.is_zooming = False
        
        # update click status
        if not event.buttons():
            self.lclick = False
            self.rclick = False
            self.mclick = False
            # every button is up, so a dropped press is over (`dropPress`)
            self.press_dropped = False

        # panzoom if middle button clicked
        if self.mclick:
            self.mousePanzoomMove(event)
            return
        
        # update the screen if not pressing buttons
        if not event.buttons():
            self.update()
        
        # mouse functions
        if self.mouse_mode == POINTER:
            self.pointerMove(event)
        elif self.mouse_mode == PANZOOM:
            self.mousePanzoomMove(event)
        elif self.mouse_mode == KNIFE:
            self.knifeMove(event)
        elif self.mouse_mode == ROI_BOX:
            self.roiBoxMove(event)

        elif self.usingLocked():
            pass
        
        elif (
            self.mouse_mode == CLOSEDTRACE or
            self.mouse_mode == OPENTRACE
        ):
            self.traceMove(event)
        elif self.mouse_mode == STAMP:
            self.stampMove(event)
        elif self.mouse_mode == HOST:
            self.hostMove(event)
        elif self.mouse_mode == ZTOOL:
            self.ztoolMove(event)

    def keyPressEvent(self, event):
        """Called when a key is pressed with the field focused.

        Overwritten from QWidget class. Escape during an ROI box drag cancels
        it.
        """
        if event.key() == Qt.Key_Escape and self.cancelRoiBoxDrag():
            return
        super().keyPressEvent(event)

    def mouseReleaseEvent(self, event):
        """Called when mouse button is released.
        
        Overwritten from QWidget Class.
        """
        # wait until all buttons are released
        if event.buttons(): return

        # ignore ALL finger touch for windows
        #
        # Before the dropped press is consumed below: an ignored release ends
        # nothing (`dropPress`).
        if os.name == "nt":
            if event.pointerType() == QPointingDevice.PointerType.Finger:
                return

        # Every button is up, so a dropped press is over (`dropPress`).
        press_dropped, self.press_dropped = self.press_dropped, False

        # A right press refused on a held copy says why now that every
        # button is up (mousePressEvent), and its tool finishes nothing. The
        # notice names the section it was refused on: the section shown may
        # have changed while the button was down.
        refused = getattr(self, "held_notice_section", None)
        if refused is not None:
            self.held_notice_section = None
            field_widget_2_trace.notify(
                field_widget_2_trace.heldSectionNotice(self.series, refused))
            self.single_click = False
            return

        # if any finger touch
        if self.is_gesturing:
            return

        self.trackClickTravel(event)
        
        # panzoom if middle button
        if self.mclick:
            self.mousePanzoomRelease(event)
            self.mclick = False
            return
        
        # modify flags as requested
        if self.trigger_edit_flag:
            self.edit_flag_event.trigger()
            self.trigger_edit_flag = False
            return

        # A dropped press leaves no tool anything to finish. Host acts on any
        # release, so without this it would start a link from a press it never
        # saw.
        if press_dropped:
            self.single_click = False
            return

        # The host and z-trace tools act at the release, on the section shown
        # then: Host picks a trace there, and the z-trace tool's right-click
        # finishes the z-trace. Their press was checked on the section shown
        # at the press, and another section may be shown by now, so a held
        # copy is refused here too (refuseHeldSection), before either picks a
        # trace or adds a step. A pending link or z-trace stays, to finish on
        # a section that reads. A right-click canceling a link is let
        # through, as at the press, also past a locked object on the palette.
        cancels_link = self.mouse_mode == HOST and self.rclick and self.hosted_trace
        if (
            ((self.mouse_mode == HOST and not cancels_link)
             or (self.mouse_mode == ZTOOL and self.rclick and self.is_z_tracing))
            and field_widget_2_trace.refuseHeldSection(self)
        ):
            self.lclick = self.rclick = self.mclick = False
            self.single_click = False
            return

        if self.mouse_mode == POINTER:
            # The release can be the first position beyond the click tolerance.
            self.pointerMove(event)
            self.pointerRelease(event)
        elif self.mouse_mode == PANZOOM:
            self.mousePanzoomRelease(event)
        elif self.mouse_mode == KNIFE:
            self.knifeRelease(event)
        elif self.mouse_mode == FLAG:
            self.flagRelease(event)
        elif self.mouse_mode == ROI_BOX:
            self.roiBoxRelease(event)

        elif cancels_link:
            self.hostRelease(event)

        elif self.usingLocked():
            pass

        elif (
            self.mouse_mode == CLOSEDTRACE or
            self.mouse_mode == OPENTRACE
        ):
            self.traceRelease(event)
        elif self.mouse_mode == STAMP:
            self.stampMove(event)
            self.stampRelease(event)
        elif self.mouse_mode == GRID:
            self.gridRelease(event)
        elif self.mouse_mode == HOST:
            self.hostRelease(event)
        elif self.mouse_mode == ZTOOL:
            self.ztoolRelease(event)
        
        self.lclick = False
        self.rclick = False
        self.mclick = False
        self.single_click = False

