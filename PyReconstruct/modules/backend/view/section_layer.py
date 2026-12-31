import sys

from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtCore import Qt, QTimer

from .image_layer import ImageLayer, _ReadAhead
from .trace_layer import TraceLayer

from PyReconstruct.modules.datatypes import (
    Series,
    Section
)


class SectionLayer(ImageLayer, TraceLayer):

    load_error = None    # what a deferred image load raised, until reported
    load_failed = False  # the last deferred load raised
    _back_worker = None  # the last thread any layer's readBack started

    def __init__(self, section : Section, series : Series, load_image_layer=True, *, defer_image=False):
        """Create the section layer object.
        
            Params:
                section (Section): the section object for the layer
                series (Series): the series object
                defer_image (bool): wait for the first image request on a PNG step
        """
        self._image_pending = load_image_layer and defer_image
        if self._image_pending:
            self.is_zarr_file = False  # the menus need the file type on every step
        elif load_image_layer:
            ImageLayer.__init__(self, section, series)
            
        TraceLayer.__init__(self, section, series)
    
    def __getattr__(self, name):
        """A queued PNG step may never draw. Load when image_found is read,
        as everything that uses the image does first."""
        if name == "image_found" and self.__dict__.get("_image_pending"):
            self.loadImage()
            return self.image_found
        raise AttributeError(name)

    def loadImage(self):
        """Load the image. The field shows a deferred image's section already,
        so a load that raises, or that Ctrl+C stops, leaves it without an image
        until it is opened again, and the error is reported after."""
        try:
            super().loadImage()
            self._image_pending = self.load_failed = False
        except BaseException as error:
            if not (self._image_pending or self.load_failed):
                raise
            self.image, self.image_found = QImage(), False
            for name in ("bw", "bh", "base_corners", "_draw_image", "_pixels"):
                self.__dict__.pop(name, None)
            self._image_pending, self.load_failed, self.load_error = False, True, error
            QTimer.singleShot(0, self.reportLoadError)

    def raiseLoadError(self):
        """Raise what the deferred load raised, once."""
        error, self.load_error = self.load_error, None
        if isinstance(error, KeyboardInterrupt):  # only an Exception stops the click
            raise InterruptedError("An image read was interrupted") from error
        if error is not None:
            raise error

    def reportLoadError(self):
        """Report it from the timer, where a raise could end a command that reads events."""
        if self.load_error is not None:
            error, self.load_error = self.load_error, None
            sys.excepthook(type(error), error, error.__traceback__)

    def readAhead(self, section_num):
        # Take this section's prefetched image before replacing the one slot.
        if self._image_pending:
            self.loadImage()
        super().readAhead(section_num)

    def readBack(self):
        """Start reading the pixels this layer has not loaded yet on another thread, for
        a later draw (ImageLayer.loadImage), which never waits for it. The layer holds the
        read, so its image goes when the layer does. One such read runs at a time."""
        worker = SectionLayer._back_worker
        if self._image_pending and not (worker and worker.is_alive()):
            self.read_back = self.read_back or _ReadAhead()
            try:
                self.read_back.start(self.section.src_fp)
                SectionLayer._back_worker = self.read_back._worker
            except (RuntimeError, MemoryError):
                self.read_back = None

    def setGeometry(self, pixmap_dim : tuple, window : list):
        """Set the view size and window, and the scaling they give.

        Part of every draw, and set also by a section change that leaves the
        drawing for later (FieldWidgetBase.defer_view), so a point converted
        before the draw uses this section's scaling.

            Params:
                pixmap_dim (tuple): the dimensions of the view
                window (list): the x, y, w, h of the field view
        """
        self.series.window = window
        self.pixmap_dim = pixmap_dim
        self.series.screen_mag = window[2] / pixmap_dim[0]
        self.scaling = pixmap_dim[0] / (window[2] / self.section.mag)

    def generateView(
        self,
        pixmap_dim : tuple,
        window : list,
        generate_image=True,
        generate_traces=True,
        hide_traces=False,
        show_all_traces=False,
        hide_image=False,
        focus_on=False,
        roi_box=None,
        roi_keep=None,
        ):
        """Generate pixmap view for a section.
        
            Params:
                pixmap_dim (tuple): the dimensions of the view
                window (list): the x, y, w, h of the field view
                generate_image (bool): whether or not to regenerate the image
                generate_traces (bool): whether or not to regenerate the traces
                focus_on (str): name of object to focus on
                roi_box (tuple): the ROI box (center x, center y, width,
                    height in field units), or None
                roi_keep (frozenset): the objects the box keeps whole, or None
        """
        self.setGeometry(pixmap_dim, window)

        ## Generate image. One that can't be read still leaves the traces
        ## drawn as they are now, so none can be picked that isn't shown
        try:
            if hide_image:
                self.image_layer = QPixmap(*pixmap_dim)
                self.image_layer.fill(Qt.black)
            elif generate_image:
                self.image_layer = self.generateImageLayer(pixmap_dim, window)

        finally:
            ## Kept even when the traces are hidden, so picking never sees a stale box
            self.roi_box = roi_box
            self.roi_keep = roi_keep
            self.traces_hidden = hide_traces

            ## Hide all traces if requested. Nothing is drawn, so nothing is in
            ## view: a list left from an earlier draw would let a click pick a
            ## trace that is not on the screen (or not inside a moved ROI box)
            if hide_traces:
                self.traces_in_view = []

            ## a trace layer that failed at the last draw is drawn whatever was asked
            elif generate_traces or self._drawn_hidden_names is None:
                self.trace_layer = self.generateTraceLayer(
                    pixmap_dim,
                    window,
                    show_all_traces,
                    window_moved=generate_image,
                    focus_on=focus_on,
                    roi_box=roi_box,
                    roi_keep=roi_keep,
                )

        if hide_traces:
            return self.image_layer.copy()

        ## Combine pixmaps
        view = self.image_layer.copy()
        painter = QPainter(view)
        painter.drawPixmap(0, 0, self.trace_layer)
        painter.end()

        return view

