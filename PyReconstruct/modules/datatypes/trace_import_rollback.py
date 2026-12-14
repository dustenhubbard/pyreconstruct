"""Put a series back as it was when a trace import into it fails.

`Series.importTraces` writes each section of the series it imports into as it
goes, and only adds the object attributes, the history and the series file
after the last one. An import that raised part-way (a section of the other
series that would not read, a full disk, an error in a later step) left the
sections already written changed, with no import entry in the history, and
the next Save kept them (fork #1352).

`TraceImportRollback` keeps what the import changes so that a failure can put
it back: a copy of each section file, made just before the import first
changes the section, what the trace id issuer knew of that file, and the
series attributes and history the import adds to. The section files go to a
temporary folder outside the working folder. Memory use depends on the series
attributes and history, the undo checkpoint, and the paths, changed names and
issuer record kept for each section.
"""

import os
import shutil
import tempfile
from copy import deepcopy


## The series attributes a trace import changes besides its sections, each
## with how a copy that the import cannot reach is made: the attributes
## (importObjAttrs, importUserCols, and the last user of each object a log
## entry names), the groups, the hosts, the user columns, the tag sets, and
## the history and its editors (addLog, histories.importLogs)
KEPT_ATTRIBUTES = {
    "obj_attrs": deepcopy,
    "object_groups": lambda groups: groups.copy(),
    "host_tree": lambda tree: tree.copy(),
    "user_columns": deepcopy,
    "tag_sets": lambda tag_sets: tag_sets.copy(),
    "log_set": deepcopy,
    "editors": set,
}


class TraceImportRollback():

    def __init__(self, series, series_states=None):
        """Keep what a trace import into the series can change.

            Params:
                series (Series): the series the traces are imported into
                series_states (SeriesStates): the undo history the import
                    adds its step to, or None
        """
        self.series = series
        self.folder = None
        # section number -> the names the import changed on it
        self.sections = {}
        # section number -> the section file the copy was made from
        self.paths = {}
        # section number -> what the trace id issuer held for that file
        self.ids = {}
        # each attribute the import adds to, and how to keep it. A stand-in
        # series in a test has only some of them, and keeps those it has
        self.attrs = {
            attr: keep(getattr(series, attr))
            for attr, keep in KEPT_ATTRIBUTES.items()
            if hasattr(series, attr)
        }
        self.series_states = series_states
        self.undo = None if series_states is None else series_states.checkpoint()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        """Put the series back if the import raised, then drop the copies."""
        try:
            if exc is not None:
                self.restore(exc)
        finally:
            self.close()
        return False

    def keep(self, section):
        """Copy a section's file before the import changes the section.

            Params:
                section (Section): the section, as loaded for the import
        """
        # a stand-in section in a test has no file to keep
        if section.n in self.sections or not hasattr(section, "filepath"):
            return
        if self.folder is None:
            self.folder = tempfile.mkdtemp(prefix="pyreconstruct-import-")
        shutil.copyfile(section.filepath, self._copy(section.n))
        self.paths[section.n] = section.filepath
        self.sections[section.n] = set()
        issuer = getattr(self.series, "trace_id_issuer", None)
        if issuer is not None:
            self.ids[section.n] = issuer.sectionRecord(section.n)

    def changed(self, section):
        """Note the names the import changed on a section it was given."""
        if section.n in self.sections:
            self.sections[section.n] |= section.getAllModifiedNames()

    def _copy(self, snum : int) -> str:
        return os.path.join(self.folder, str(snum))

    def restore(self, exc : BaseException):
        """Put the series back as it was before the import.

        The attributes go back first: the series data measures a trace with
        its object's alignment. Each section file then goes back from its
        copy, byte for byte, and is not saved again. The issuer gets back
        what it knew of the file, the series data is measured again from it,
        and the window reloads its copies. A file that cannot go back keeps
        its copy, and the error names both.

            Params:
                exc (BaseException): the error that stopped the import
        """
        if self.series_states is not None:
            self.series_states.rollBack(self.undo)
        try:
            self._restoreAttributes(copy=True)
            self._restoreSections(exc)
        finally:
            # last, over anything measuring the sections changed
            self._restoreAttributes()

    def _restoreAttributes(self, copy=False):
        """Give the series back the attributes kept before the import.

            Params:
                copy (bool): True to give copies, and keep the originals for
                    a later call
        """
        for attr, value in self.attrs.items():
            if copy:
                value = KEPT_ATTRIBUTES[attr](value)
            setattr(self.series, attr, value)

    def _restoreSections(self, exc : BaseException):
        """Put back the section files, and the series data read from them."""
        series = self.series
        # a closed series' working folder is no longer this series' to write
        if not self.sections or getattr(series, "closed", False) is True:
            return

        from .series import _atomicWrite
        from .section_read_ahead import READ_AHEAD

        # Windows cannot replace a file the speculative reader holds open
        READ_AHEAD.stop()
        lost = []

        def load(series, snum):
            copy = self._copy(snum)
            try:
                with open(copy, "rb") as src:
                    _atomicWrite(
                        self.paths[snum],
                        lambda dst: shutil.copyfileobj(src, dst),
                    )
            except OSError:
                lost.append(snum)
                return None
            os.remove(copy)
            # the bytes are the ones the issuer knew before the import: its
            # record for them gives the traces their ids back, and the load
            # does not take the file for one changed outside this session
            if snum in self.ids:
                series.trace_id_issuer.putBackSectionRecord(snum, self.ids[snum])
            section = series.loadSection(snum)
            # names the import added are cleared from the series data too
            section.modified_contours |= self.sections[snum]
            return section

        # what measuring changes in the attributes, restore() puts back
        # after it
        try:
            for snum, section in series.enumerateSections(
                message="Undoing the import...",
                section_numbers=sorted(self.sections),
                load=load,
            ):
                if section is not None:
                    # the file already holds what it held: a save would write
                    # it again, rounding rows the import never touched
                    series.data.updateSection(
                        section, update_traces=True, log_events=False,
                    )
                    series.passWroteSection(section)
        except BaseException as stopped:
            exc.add_note(f"Putting back the sections stopped: {stopped!r}")
            lost.extend(n for n in self.sections if os.path.exists(self._copy(n)))
        if lost:
            exc.add_note(
                "The import could not put back these sections; their files "
                f"from before the import are in {self.folder}: "
                + ", ".join(str(n) for n in sorted(set(lost)))
            )
            self.folder = None  # kept: the only copy

    def close(self):
        """Remove the copies, unless restore kept them."""
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
