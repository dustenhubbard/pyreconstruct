"""An alignment made from another by moving sections, for one object.

How far each section moves is worked out from the section files. They are
read once (`ReadSections`), and the new alignment is written only while they
still are what was read (`addMovedAlignment`): shifts made for one transform
would be wrong on another. It goes on every section, or on none. A file that
another program puts there meanwhile is left as it is.
"""

import math
import os
from dataclasses import dataclass

from PyReconstruct.modules.backend.view.side_view import outlinesIn
from PyReconstruct.modules.constants import fast_dumps, fast_loads

from .section import Section, hasMag
from .store_open import fileIdentity
from .trace_id import sectionFileDigest
from .trace_import_rollback import TraceImportRollback
from .transform import Transform


def onEverySection(transforms : dict) -> set:
    """The alignments that every section has, each with a transform of six
    numbers. A file can have another, which would place nothing.

        Params:
            transforms (dict): section number : its transforms by name
    """
    def places(tform):
        numbers = tform.getList()
        return len(numbers) == 6 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in numbers
        )

    return set.intersection(*({a for a, t in tforms.items() if places(t)} for tforms in transforms.values()))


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
        # what else the side view draws a section from, as in the series data
        self.images : dict = {}
        self._files : dict = {}
        self.rollback : "RealignRollback | None" = None  # once the alignment is begun

        def read(series, n):
            fp = series.presentSection(n)
            identity = fileIdentity(os.stat(fp))
            with open(fp, "rb") as f:
                held = f.read()
            self._files[n] = identity, sectionFileDigest(held)
            data = fast_loads(held)
            had_mag = hasMag(data)
            Section.updateJSON(data, n)
            self.images[n] = {
                "src": Section.imageName(data["src"]),
                "mag": data["mag"] if had_mag else series.missingMag(),
                "thickness": data["thickness"],
                "bc_profiles": data["brightness_contrast_profiles"],
            }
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
        """The alignments that can be copied (onEverySection)."""
        return onEverySection(self.transforms)

    def changed(self, n : int) -> bool:
        """True if a section's file is no longer what was read."""
        return _differs(self.series, n, *self._files[n])

    def outside(self) -> set:
        """The sections that another program changed since they were read."""
        def theirs(n):
            fp = self.series.presentSection(n)
            try:
                if fileIdentity(os.stat(fp)) == self.state(n):
                    return False
                with open(fp, "rb") as f:
                    digest = sectionFileDigest(f.read())
            except FileNotFoundError:
                return False
            except OSError:
                return True
            return digest != self.digest(n) and (self.rollback is None or digest != self.rollback.ours(n))

        return {n for n in self._files if theirs(n)}

    def state(self, n : int) -> tuple:
        """The state of the file that was read (SeriesData.fileState)."""
        return self._files[n][0]

    def digest(self, n : int) -> bytes:
        """The digest of what was read."""
        return self._files[n][1]


def _differs(series, n : int, identity, digest) -> bool:
    """True if a section's file does not hold what has this digest."""
    fp = series.presentSection(n)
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
    knows_its_files = True

    def __init__(self, series, read, series_states=None):
        super().__init__(series, series_states)
        self.read = read
        # section number -> the state and the digest of the file written here
        self.wrote = {}

    def write(self, section):
        """Save a section, and keep what tells its file from another's. A file
        changed by another program up to the last moment is not replaced."""
        def check():
            if self.read.changed(section.n):
                raise _Changed(section.n)

        # before the save, which can fail once the file is in place
        digest = sectionFileDigest(fast_dumps(section.getDict()))
        self.wrote[section.n] = None, digest
        section.before_replace = check
        try:
            section.save()
        finally:
            del section.before_replace
        self.wrote[section.n] = self.series.data.sameFile(section.n, section._written_state), digest

    def replaced(self):
        """A section whose file another program replaced since it was written
        here, or None."""
        return next((n for n in sorted(self.wrote) if _differs(self.series, n, *self.wrote[n])), None)

    def notOurs(self, snum : int, digest : bytes) -> bool:
        return digest not in (self.read.digest(snum), self.ours(snum))

    def ours(self, snum : int):
        return self.wrote.get(snum, (None, None))[1]


@dataclass
class _Changed(Exception):
    """A section's file is not what the shifts were made for."""
    n: int  # None for the series file
    left: str = ""  # which other sections stay as that program has them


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
            (_Changed): a section whose file was changed by another program
                since it was read, or the series file, and then nothing is
                changed here; or None
    """
    with series.seriesStep("in the middle of adding an alignment"):
        changed = next((_Changed(n) for n in sorted(series.sections) if read.changed(n)), None)
        if changed is None:
            rollback = read.rollback = RealignRollback(series, read, series_states)
            try:
                with rollback:
                    _write(series, read, rollback, name, source, shifts, series_states)
            except _Changed as error:
                if rollback.notBack():
                    raise  # with the note of what is not back
                changed = error.with_traceback(None)
                changed.left = rollback.whatIsLeft()
        if changed is not None and changed.n is not None:
            try:
                # the next one is made from what the file has now
                series.data["sections"][changed.n]["tforms"] = series.loadSection(changed.n).tforms.copy()
            except Exception as error:
                if changed.left:
                    _sayWhatIsLeft(error, changed)
                raise
        return changed


def _sayWhatIsLeft(error : Exception, changed : _Changed):
    """Have the window name the copies that were kept, when the section that
    another program changed does not read (TraceImportRollback._sayWhatMayBeLeft)."""
    setattr(error, "report_each_time", True)
    setattr(error, "report_summary", (
        f"Another program changed section {changed.n}, so PyReconstruct stopped the command. "
        f"{changed.left} The report below says why PyReconstruct could not "
        f"read section {changed.n} again."
    ))
    for note in getattr(changed, "__notes__", ()):
        error.add_note(note)


def _write(series, read, rollback, name, source, shifts, series_states):
    for n, section in series.enumerateSections(
        message="Adding the alignment...",
        series_states=series_states,
        breakable=False,
        writes_after=True,
    ):
        # what was loaded counts too: that program can put back what was there
        if read.changed(n) or section._file_digest != read.digest(n):
            raise _Changed(n)
        rollback.keep(section)
        a, b, c, d, e, f = section.tforms[source].getList()
        dx, dy = shifts[n]
        section.setAlignmentTransform(name, Transform([a, b, c + dx, d, e, f + dy]))
        if not (dx or dy):
            # not moved: the time goes with the matrix, as in Series.addAlignment
            stamps = dict(section.tform_changed or {})
            stamps.pop(name, None)
            if source in stamps:
                stamps[name] = stamps[source]
            section.tform_changed = stamps
        rollback.write(section)
    changed = rollback.replaced()
    if changed is not None:
        raise _Changed(changed)
    if series.changedOutside():
        raise _Changed(None)  # the window saves it last, with what follows
    # after the pass, which saved the series state that undo goes back to
    series.setAttr(read.obj_name, "alignment", name)
    series.addLog(None, None, f"Create alignment {name} from {source}")
    series.addLog(read.obj_name, None, "Edit default alignment")
