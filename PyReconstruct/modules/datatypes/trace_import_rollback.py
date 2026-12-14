"""Put a series back as it was when a trace import into it fails.

`Series.importTraces` writes each section of the series it imports into as it
goes, and only adds the object attributes, the history and the series file
after the last one. An import that raised part-way (a section of the other
series that would not read, a full disk, an error in a later step) left the
sections already written changed, with no import entry in the history, and
the next Save kept them (fork #1352).

`TraceImportRollback` keeps what the import changes so that a failure can put
it back: a copy of each section file, made just before the import first
changes the section, and the series attributes and history the import adds
to. The section files go to a temporary folder outside the working folder.
Memory use depends on the series attributes and history, the undo checkpoint,
and the paths and changed names kept for each section.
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

    def changed(self, section):
        """Note the names the import changed on a section it was given."""
        if section.n in self.sections:
            self.sections[section.n] |= section.getAllModifiedNames()

    def _copy(self, snum : int) -> str:
        return os.path.join(self.folder, str(snum))

    def restore(self, exc : BaseException):
        """Put the series back as it was before the import.

        Each section file goes back from its copy, and is then saved again
        through Section.save, which brings the series data, the trace ids and
        the window's copies of the section into step with the file. A file
        that cannot go back keeps its copy, and the error names both.

            Params:
                exc (BaseException): the error that stopped the import
        """
        series = self.series
        if self.series_states is not None:
            self.series_states.rollBack(self.undo)
        try:
            self._restoreSections(exc)
        finally:
            # last, over anything the sections' saves changed
            for attr, value in self.attrs.items():
                setattr(series, attr, value)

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
            section = series.loadSection(snum)
            # names the import added are cleared from the series data too
            section.modified_contours |= self.sections[snum]
            return section

        # what these saves log or change in the attributes, restore() puts
        # back after them
        try:
            for snum, section in series.enumerateSections(
                message="Undoing the import...",
                section_numbers=sorted(self.sections),
                load=load,
            ):
                if section is not None:
                    section.save()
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
