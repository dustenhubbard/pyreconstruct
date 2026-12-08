"""The Section list's Autoseg labels column: what the label overlay in view
holds on each section.

The scan reads chunks, which takes seconds over a network share, so it runs on
a worker thread and the cells fill in as each section's answer arrives. Until
then a cell reads "Checking...". A finished scan is kept for its overlay, so
switching back to an overlay shows it at once. A scan for an overlay no longer
in view, or for a series that was closed, is stopped and anything it still
sends is dropped. The worker holds only the zarr folder, the array name and
the placement, never the series or a widget.
"""

import threading

import numpy as np
from PySide6.QtCore import QObject, QThreadPool, Qt

from PyReconstruct.modules.backend.autoseg.label_presence import (
    NOT_IN_VOLUME,
    scan_overlay,
)
from PyReconstruct.modules.backend.threading import Worker

CHECKING = "Checking..."


class AutosegLabels(QObject):
    """Each section's state in the label overlay in view, scanned off the GUI thread."""

    def __init__(self, mainwindow, on_states):
        """
            Params:
                mainwindow: the main window, whose field holds the overlay
                on_states (callable): called with the section numbers whose
                    state just arrived
        """
        super().__init__()
        self.mainwindow = mainwindow
        self.on_states = on_states
        self.key = None  # (zarr folder, array) of the states below
        self.states = {}
        self.cache = {}  # finished scans by key
        self.generation = 0
        self.canceled = None
        self.worker = None
        self.closed = False

    def target(self):
        """(key, placement, depth) of the label overlay in view, or None.

        None for no overlay, an image overlay, or labels that are not an
        integer type: only label ids are scanned.
        """
        field = getattr(self.mainwindow, "field", None)
        layer = getattr(field, "zarr_layer", None)
        if layer is None or not getattr(layer, "is_labels", False):
            return None
        # a (1, z, y, x) array is behind a wrapper with no dtype, and only an
        # integer one is taken as labels
        dtype = getattr(layer.zarr, "dtype", None)
        if dtype is not None and not np.issubdtype(dtype, np.integer):
            return None
        return (layer.fp, layer.group), layer.placement, layer.zarr.shape[0]

    def text(self, snum : int) -> str:
        """The cell text for a section, starting a scan if one is needed."""
        if self.closed:
            return ""
        target = self.target()
        if target is None:
            return ""
        key, placement, depth = target
        zi = placement.slice_index(snum)
        if zi is None or zi >= depth:
            return NOT_IN_VOLUME
        if key != self.key:
            self.start(key, placement)
        return self.states.get(snum, CHECKING)

    def start(self, key, placement):
        """Show the states of an overlay: the kept ones, or a new scan."""
        self.cancel()
        self.key = key
        if key in self.cache:
            self.states = self.cache[key]
            return
        self.states = {}
        generation = self.generation
        canceled = threading.Event()
        fp, group = key

        def job():
            states = scan_overlay(
                fp,
                group,
                placement,
                report=lambda found: worker.signals.partial.emit((generation, found)),
                canceled=canceled,
            )
            return generation, states, canceled.is_set()

        worker = Worker(job)
        worker.signals.partial.connect(self._found, Qt.QueuedConnection)
        worker.signals.result.connect(self._finished, Qt.QueuedConnection)
        self.canceled = canceled
        self.worker = worker
        QThreadPool.globalInstance().start(worker)

    def _found(self, payload):
        generation, found = payload
        if self.closed or generation != self.generation:
            return
        self.states.update(found)
        self.on_states(list(found))

    def _finished(self, payload):
        generation, states, canceled = payload
        if self.closed or generation != self.generation:
            return
        self.worker = None
        self.canceled = None
        if not canceled:
            self.states.update(states)
            self.cache[self.key] = self.states

    def cancel(self):
        """Stop the scan under way; what it sends from now on is dropped."""
        if self.canceled is not None:
            self.canceled.set()
        self.canceled = None
        self.worker = None
        self.generation += 1

    def sync(self):
        """Forget the shown states if the overlay in view is another one.

        The next text() for a section starts the scan, so nothing is scanned
        while no list shows the column.
        """
        target = self.target()
        if target is None or target[0] != self.key:
            self.cancel()
            self.key = None
            self.states = {}

    def forget(self):
        """Drop every kept scan, so the overlay in view is read again."""
        self.cancel()
        self.cache.clear()
        self.key = None
        self.states = {}

    def stop(self):
        """The series is closing: stop, and never call back again."""
        self.cancel()
        self.closed = True
