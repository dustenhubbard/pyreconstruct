"""An alignment made from another by moving sections, for one object.

How far each section moves is worked out from the section files. They are
read once (`ReadSections`), and the new alignment is written only while they
still are what was read (`addMovedAlignment`): shifts made for one transform
would be wrong on another. It goes on every section, or on none.
"""

import os
from dataclasses import dataclass

from PyReconstruct.modules.backend.view.side_view import outlinesIn
from PyReconstruct.modules.constants import fast_loads

from .section import Section
from .store_open import fileIdentity
from .trace_id import sectionFileDigest
from .trace_import_rollback import TraceImportRollback
from .transform import Transform


class ReadSections:
    """An object's outlines and every section's transforms, as the section
    files have them."""

    def __init__(self, series, obj_name : str):
        """
            Params:
                series (Series): the series, with the field's edits saved
                obj_name (str): the object
        """
        self.series = series
        self.obj_name = obj_name
        self.outlines : dict = {}  # of the sections it is traced on
        self.transforms : dict = {}
        self._files : dict = {}

        def read(series, n):
            fp = series.presentSection(n)
            identity = fileIdentity(os.stat(fp))
            with open(fp, "rb") as f:
                held = f.read()
            self._files[n] = identity, sectionFileDigest(held)
            data = fast_loads(held)
            Section.updateJSON(data, n)
            self.transforms[n] = {
                "no-alignment": Transform.identity(),
                **{name: Transform(matrix) for name, matrix in data["tforms"].items()},
            }
            found = outlinesIn(data, obj_name)
            if found:
                self.outlines[n] = found

        for _ in series.enumerateSections(message=f"Reading {obj_name}...", load=read):
            pass

    def everywhere(self) -> set:
        """The alignments that every section has."""
        return set.intersection(*(set(tforms) for tforms in self.transforms.values()))

    def changed(self, n : int) -> bool:
        """True if a section's file is no longer what was read."""
        identity, digest = self._files[n]
        fp = self.series.presentSection(n)
        if fileIdentity(os.stat(fp)) == identity:
            return False
        # a sync program can touch a file and leave what is in it
        with open(fp, "rb") as f:
            return sectionFileDigest(f.read()) != digest


class RealignRollback(TraceImportRollback):
    """Takes a new alignment off the sections again when one cannot be written."""
    job = "realignment"
    changing = "realigning it"
    changed_these = "changed"
    may_hold = "changes the realignment made"


@dataclass
class _Changed(Exception):
    """A section's file is not what the shifts were made for."""
    n: int


def addMovedAlignment(series, read : ReadSections, name : str, source : str, shifts : dict, series_states=None):
    """Add an alignment to every section, copied from another and moved, and
    give it to the object. One undo step.

        Params:
            series (Series): the series
            read (ReadSections): what the shifts were made from
            name (str): the new alignment
            source (str): the alignment to copy, which every section has
            shifts (dict): section number : (x, y), microns
            series_states (SeriesStates): the series undo states from the GUI
        Returns:
            (int): a section whose file was changed by another program since
                it was read, and then nothing is changed here; or None
    """
    with series.seriesStep("in the middle of adding an alignment"):
        changed = next((n for n in sorted(series.sections) if read.changed(n)), None)
        if changed is None:
            rollback = RealignRollback(series, series_states)
            try:
                with rollback:
                    _write(series, read, rollback, name, source, shifts, series_states)
            except _Changed as error:
                if rollback.kept is not None:
                    raise  # with the note of what is not back
                changed = error.n
        if changed is not None:
            # the next one is made from what the file has now
            series.data["sections"][changed]["tforms"] = series.loadSection(changed).tforms.copy()
        return changed


def _write(series, read, rollback, name, source, shifts, series_states):
    for n, section in series.enumerateSections(
        message="Adding the alignment...",
        series_states=series_states,
        breakable=False,
        writes_after=True,
    ):
        if read.changed(n):
            raise _Changed(n)
        rollback.keep(section)
        a, b, c, d, e, f = section.tforms[source].getList()
        dx, dy = shifts[n]
        section.setAlignmentTransform(name, Transform([a, b, c + dx, d, e, f + dy]))
        stamps = section.tform_changed or {}
        if not (dx or dy) and source in stamps:
            # not moved: the time goes with the matrix, as in Series.addAlignment
            section.tform_changed = {**stamps, name: stamps[source]}
        section.save()
    # after the pass, which saved the series state that undo goes back to
    series.setAttr(read.obj_name, "alignment", name)
    series.addLog(None, None, f"Create alignment {name} from {source}")
    series.addLog(read.obj_name, None, "Edit default alignment")
