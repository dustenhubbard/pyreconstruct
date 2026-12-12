"""The Section list's Autoseg labels column: what the series' labels source
holds on each section.

The source is the zarr and labels group of the series' last import from
neuroglancer zarr labels, or the one picked with List ▸ Set autoseg labels.
On a computer where that folder is somewhere else, List ▸ Locate autoseg
labels on this computer reads a copy there instead, with the same group.
The scan reads chunks, which takes seconds over a network share, so it runs on
a worker thread and the cells fill in as each section's answer arrives. Until
then a cell reads "Checking...". A finished scan is kept for its source, so
switching back to a source shows it at once. A scan for a source no longer
set, for a series that was closed, or that no list shows any more, is
stopped and anything it still sends is dropped. The worker holds only the zarr folder, the array name and a copy
of the section thicknesses, never the series or a widget.
"""

import threading

from PySide6.QtCore import QObject, QThreadPool, Qt

from PyReconstruct.modules.backend.autoseg.label_presence import (
    NOT_IN_VOLUME,
    UNREADABLE,
    SeriesThickness,
    scan_source,
)
from PyReconstruct.modules.backend.threading import Worker

CHECKING = "Checking..."


class AutosegLabels(QObject):
    """Each section's state in the series' labels source, scanned off the GUI thread."""

    def __init__(self, mainwindow, on_states):
        """
            Params:
                mainwindow: the main window, whose series names the source
                on_states (callable): called with the section numbers whose
                    state just arrived (None: every section)
        """
        super().__init__()
        self.mainwindow = mainwindow
        self.on_states = on_states
        self.key = None  # (zarr folder, labels group) of the states below
        self.states = {}
        self.done = False  # the scan of self.key has finished
        self.readable = True  # and could open the source
        self.cache = {}  # finished scans by key: (states, readable)
        self.generation = 0
        self.canceled = None
        self.worker = None
        self.closed = False

    def source(self):
        """(zarr folder, labels group) the column reads, or None.

        The series' saved source, or this computer's copy of it when one was
        located (Series.autosegLabelsReadSource).
        """
        series = getattr(self.mainwindow, "series", None)
        if series is None or not hasattr(series, "autosegLabelsReadSource"):
            return None
        return series.autosegLabelsReadSource()

    def text(self, snum : int) -> str:
        """The cell text for a section, starting a scan if one is needed.

        Blank with no source. A section raw does not hold reads "Not in
        volume" once the scan is done; every section reads "Unreadable" when
        the source cannot be opened.
        """
        if self.closed:
            return ""
        key = self.source()
        if key is None:
            return ""
        if key != self.key:
            self.start(key)
        if snum in self.states:
            return self.states[snum]
        if self.done:
            return NOT_IN_VOLUME if self.readable else UNREADABLE
        return CHECKING

    def start(self, key):
        """Show the states of a source: the kept ones, or a new scan."""
        self.cancel()
        self.key = key
        if key in self.cache:
            states, readable = self.cache[key]
            self.states = dict(states)
            self.done = True
            self.readable = readable
            return
        self.states = {}
        self.done = False
        self.readable = True
        generation = self.generation
        canceled = threading.Event()
        fp, group = key
        thickness = SeriesThickness(self.mainwindow.series)

        def job():
            states, readable = scan_source(
                fp,
                group,
                thickness,
                report=lambda found: worker.signals.partial.emit((generation, found)),
                canceled=canceled,
            )
            return generation, states, readable, canceled.is_set()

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
        generation, states, readable, canceled = payload
        if self.closed or generation != self.generation:
            return
        self.worker = None
        self.canceled = None
        if canceled:
            return
        self.states.update(states)
        self.done = True
        self.readable = readable
        self.cache[self.key] = (dict(self.states), readable)
        # the sections raw does not hold, or all of them for a source that
        # could not be opened, get their state only now
        self.on_states(None)

    def cancel(self):
        """Stop the scan under way; what it sends from now on is dropped."""
        if self.canceled is not None:
            self.canceled.set()
        self.canceled = None
        self.worker = None
        self.generation += 1

    def sourceChanged(self, reread=False):
        """The series names another source: show its states.

        The lists ask for their cells again, and the first text() starts the
        scan, so nothing is read while no list shows the column.

            Params:
                reread (bool): read the source again even if a scan of it is
                    kept, as after an import or a pick, when it may have
                    changed on disk
        """
        source = self.source()
        if reread:
            self.cache.pop(source, None)
        if reread or source != self.key:
            self.cancel()
            self.key = None
            self.states = {}
            self.done = False
        self.on_states(None)

    def idle(self):
        """No list shows the column: stop an unfinished scan.

        A finished scan is kept. An unfinished one is dropped, and the next
        list to show the column starts it over.
        """
        if self.done or self.key is None:
            return
        self.cancel()
        self.key = None
        self.states = {}

    def forget(self):
        """Drop every kept scan, so the source is read again.

        Where this computer's copy of the source is, is read again too.
        """
        series = getattr(self.mainwindow, "series", None)
        if series is not None and hasattr(series, "forgetLocalAutosegLabels"):
            series.forgetLocalAutosegLabels()
        self.cancel()
        self.cache.clear()
        self.key = None
        self.states = {}
        self.done = False

    def stop(self):
        """The series is closing: stop, and never call back again."""
        self.cancel()
        self.closed = True
