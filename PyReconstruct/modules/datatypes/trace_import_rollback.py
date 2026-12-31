"""Put a series back as it was when a trace import into it fails.

`Series.importTraces` writes each section of the series it imports into as it
goes, and only adds the object attributes, the history and the series file
after the last one. An import that raised part-way (a section of the other
series that would not read, a full disk, an error in a later step) left the
sections already written changed, with no import entry in the history, and
the next Save kept them (fork #1352).

`TraceImportRollback` keeps what the import changes so that a failure can put
it back: a copy of each section file, made just before the import first
changes the section, what the trace id issuer knew of that file, the object
id of each name on it, and the series attributes and history the import adds
to. Memory use depends on the series attributes and history, the undo
checkpoint, and the paths, changed names, issuer record and object ids kept
for each section.

The copies of the section files go in a folder of their own beside the
series' working folder: `.import-copies-<random>`, in the folder that holds
the working folder (and the .jser), as the open's own `.opening-` folder
does. That is the volume that holds the files it copies, so an import with
room beside the series does not also need room in the system temporary
folder, which may be small, full or read-only. It is not in the working
folder: an open, a Save As and the heartbeat list that folder and take a
file named by a number for a section or a heartbeat, and an open or a save
that replaces the folder stops at a subfolder in it. When a copy cannot be
made there (the volume full, the folder read-only), the import stops before
it changes that section and puts back the sections before it, and the error
names the folder; there is no second place to try. Putting a section back
writes a new file beside it, which can fail on the same full volume: the
error says how putting back ended only once it has. When PyReconstruct
could not confirm a section is back, that is all the error's own text says:
that it may still hold changes the import made (traces it added or
removed), that saving may keep them, and the name of the folder its copy is
in, with five sections named at most and the rest counted. Nothing in it
grows with a path or another error, so the window shows all of it at its
starting size before a Save can keep them. The report has the rest: the
copy's own error, the folder's full path and every section. When the
import's own error stopped it (a section or the series file that would not
write), that error keeps its text, and its window says the same in its place.
Each such error opens its own window, a second import's too. A section the
import left as it was needs no write to be back. The folder is beside the
working folder as it is on the disk: a path to it through a folder link and up (`link/..`)
is followed, not shortened. Unlike the system temporary folder, nothing
empties this one at a restart: copies an undo stopped part way keeps stay
until the user deletes them, and so does a folder left by a crash during an
import.

Putting back is done in steps, and a step that fails does not stop the
others or hide the import's error: the error gets a note for it. A copy is
removed only once its file is back, so a section that could not go back keeps
its copy, and a note says where it is.

The window holds copies of the section shown and the flickered-away one, read
again from each file the import wrote, and every save writes them back. Once a
file is back, each section is read, measured and handed to the window on its
own, so that a section that will not read or measure, or a window that fails
to read it, leaves the others shown as they were, and a note names the
sections the window did not read again. The window reads its copies again
after the import's error too (MainWindow.importFromSeries). A copy that
neither read replaced is not written by a save while it holds what the import
wrote, and one changed since is refused out loud (Section._readBeforePutBack).
"""

import contextlib
import functools
import os
import shutil
import tempfile
from copy import deepcopy

## The start of the name of the folder of copies, beside the working folder
COPIES_PREFIX = ".import-copies-"

## How many sections a failed import's error names when PyReconstruct could
## not confirm they are back; it counts the rest (_sayHowItEnded)
NAMED_SECTIONS = 5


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


class _ChangedMeanwhile(OSError):
    """Another program put a file where one was to be put back."""


class _AtomicCopy:
    """What an open file has, for series._atomicWrite. If given, check is
    called just before each try to replace the file, which stays if it raises."""

    def __init__(self, src, check=None):
        self.src, self.check = src, check
        self.state = None  # of the file written (store_open.fileIdentity)

    def __call__(self, dst):
        from .store_open import fileIdentity
        shutil.copyfileobj(self.src, dst)
        dst.flush()
        self.state = fileIdentity(os.fstat(dst.fileno()))

    def replaceDestination(self, tmp, fp):
        from PyReconstruct.modules.backend.func.atomic_io import replace_with_retry
        replace_with_retry(tmp, fp, before_replace=self.check)


def _atomicCopy(src, fp : str, check=None) -> tuple:
    """Write what an open file has to fp in one step (_AtomicCopy), and give
    the state of the file written."""
    from .series import _atomicWrite
    copy = _AtomicCopy(src, check)
    _atomicWrite(fp, copy)
    return copy.state


class TraceImportRollback():

    # what its messages call the change (RealignRollback has its own)
    job = "import"
    changing = "importing into it"
    changed_these = "imported into"
    may_hold = "changes the import made, including traces it removed"
    # True if it can tell its own files from those of another program (notOurs),
    # and then it replaces no file that it could not read
    knows_its_files = False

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
        # the sections whose files restore() put back
        self.back = set()
        # section number -> what the trace id issuer held for that file
        self.ids = {}
        # section number -> {name: object id} of the names with traces there.
        # An import can empty an object (history it brings deletes its
        # traces), and the id the host tree then keeps is not in the tree
        # kept here; the restored traces take these ids back, so the links
        # and undo steps that name them still find them
        self.oids = {}
        # section number -> (its row of the section data, {name: its measured
        # traces there}) as the series data had them before the import: a
        # section put back that will not read again cannot be measured, and
        # gets these back instead (_putBackData)
        self.measured = {}
        # the sections whose row named all their file had when it was copied
        # (SeriesData.namesFile), and section number -> the state of the file
        # restore() put back: that row, put back too, names all of it
        self.named = set()
        self.states = {}
        # each attribute the import adds to, and how to keep it. A stand-in
        # series in a test has only some of them, and keeps those it has
        self.attrs = {
            attr: keep(getattr(series, attr))
            for attr, keep in KEPT_ATTRIBUTES.items()
            if hasattr(series, attr)
        }
        self.series_states = series_states
        self.undo = None if series_states is None else series_states.checkpoint()
        # the error keep() raised when a copy could not be made after the
        # import changed a section: __exit__ adds how putting back ended
        self.stopped = None
        # the folder of copies _keepCopies kept, to name in that error
        self.kept = None
        # the sections left as another program has them, whose copies are kept
        self.theirs = set()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        """Put the series back if the import raised, then drop the copies
        that are no longer needed. The import's error is the one raised."""
        try:
            if exc is not None:
                try:
                    self.restore(exc)
                except BaseException as stopped:
                    exc.add_note(f"Undoing the {self.job} stopped: {stopped!r}")
                    self._keepCopies(exc)
                if exc is self.stopped:
                    self._sayHowItEnded(exc)
                elif self.kept is not None:
                    self._sayWhatMayBeLeft(exc)
        finally:
            self.close()
        return False

    def _sayHowItEnded(self, exc : OSError):
        """Add to keep()'s error how putting the sections back ended: back
        as they were, or which PyReconstruct could not confirm are back and
        where their copies are. The window shows the error's own text,
        before the user can Save, in a summary with no scroll bar above the
        report, which neither scrolls nor breaks a long run of characters.
        For a section not confirmed back that text is bounded: what saving
        may keep, the folder of copies by its own name, at most
        NAMED_SECTIONS sections and a count of the rest, and a pointer to the
        report. The copy's own error, which names the folder's full path,
        becomes the report's first note, and _keepCopies' note lists every
        section.

        A section not confirmed back may hold anything from the import's
        change, an added trace or a removed one (an import that checks the
        history takes deletions too), to nothing at all (the error came
        after its file was back, or its copy would not read to compare). An
        error does not say which, so the text claims none of them."""
        if not self.notBack() and not self.theirs:
            ended = f"The sections it had {self.changed_these} are back as they were."
            exc.args = (f"{exc.args[0]} {ended}",)
            return
        ended = self.whatIsLeft()
        # each failed import says this in its own window: the error hook
        # takes a second error from the same line for a repeat, and logs
        # it without one (gui/utils/errors.customExcepthook). A marker
        # set on the instance: OSError declares no such attribute
        setattr(exc, "report_each_time", True)
        # the window's summary is the error's text, in a label that neither
        # scrolls nor breaks a long run of characters: the copy's own error,
        # which names a path of any length, goes to the report, first
        exc.__notes__ = [exc.args[0], *getattr(exc, "__notes__", ())]
        exc.args = (ended,)

    def _sayWhatMayBeLeft(self, exc : BaseException):
        """Have the window say what _sayHowItEnded says when the import's
        own error stopped it (a section or the series file that would not
        write, on a full disk) and a section then could not go back. The
        error stays as raised, with its own text for the report: an
        OSError's text comes from its errno and file, not from what
        _sayHowItEnded sets. The window shows report_summary in its place
        (gui/utils/errors.customExcepthook), as its own window each time."""
        setattr(exc, "report_each_time", True)
        why = "" if self.notBack() else f" The report below says why the {self.job} stopped."
        setattr(exc, "report_summary", self.whatIsLeft() + why)

    def notBack(self) -> list:
        """The sections whose files did not go back."""
        return sorted(self.sections.keys() - self.back)

    def whatIsLeft(self) -> str:
        """What the window says of the sections not back as they were."""
        said = [self._notConfirmed(self.notBack())] if self.notBack() else []
        if self.theirs:
            words = [str(snum) for snum in sorted(self.theirs)]
            one = len(words) == 1
            if len(words) > NAMED_SECTIONS:
                words[NAMED_SECTIONS:] = [f"{len(words) - NAMED_SECTIONS} more"]
            named = f"Section {words[0]} stays" if one else (
                f"Sections {', '.join(words[:-1])} and {words[-1]} stay"
            )
            said.append(
                f"{named} as another program left {'it' if one else 'them'}. "
                f"{'Its file' if one else 'Their files'} from before the {self.job} "
                f"{'is' if one else 'are'} in the folder "
                f"{os.path.basename(self.kept)}{self._besideTheSeriesFile()}."
            )
        return " ".join(said)

    def _notConfirmed(self, left : list) -> str:
        """What the window says of the sections PyReconstruct could not
        confirm are back (see _sayHowItEnded)."""
        one = len(left) == 1
        words = [str(snum) for snum in left]
        if one:
            what = f"section {words[0]} is back as it was"
        elif len(words) <= NAMED_SECTIONS:
            what = f"sections {', '.join(words[:-1])} and {words[-1]} are back as they were"
        else:
            # the report lists them all: _keepCopies' note
            listed = ", all listed in the report" if self.kept is not None else ""
            what = (
                f"{len(words)} sections are back as they were "
                f"({', '.join(words[:NAMED_SECTIONS])} and "
                f"{len(words) - NAMED_SECTIONS} more{listed})"
            )
        ended = (
            f"PyReconstruct could not confirm that {what}. "
            f"{'It' if one else 'They'} may still hold {self.may_hold}, "
            f"and saving now may keep them."
        )
        if self.kept is not None:
            # the folder by its own name, which is short whatever its path
            ended += (
                f" {'Its file' if one else 'Their files'} from before the "
                f"{self.job} {'is' if one else 'are'} in the folder "
                f"{os.path.basename(self.kept)}{self._besideTheSeriesFile()}. "
                f"The report below gives that folder's full path and why the "
                f"{self.job} stopped."
            )
        else:
            ended += f" The report below says why the {self.job} stopped."
        return ended

    def _besideTheSeriesFile(self) -> str:
        """", beside the series file" when the folder of copies is in the
        folder that holds the .jser, as it is for a series opened from one;
        nothing for a series not yet saved to one."""
        jser = getattr(self.series, "jser_fp", None)
        with contextlib.suppress(OSError, TypeError, ValueError):
            if jser and os.path.samefile(os.path.dirname(jser), os.path.dirname(self.kept)):
                return ", beside the series file"
        return ""

    def keep(self, section):
        """Copy a section's file before the import changes the section.

            Params:
                section (Section): the section, as loaded for the import
        """
        # a stand-in section in a test has no file to keep
        if section.n in self.sections or not hasattr(section, "filepath"):
            return
        if self.folder is None:
            # beside the working folder, which holds the section files: the
            # folder as it is on the disk, as a path through a link and up
            # (`link/..`) shortened as written can lead elsewhere
            parent = os.path.dirname(os.path.realpath(os.path.dirname(section.filepath)))
            try:
                self.folder = tempfile.mkdtemp(prefix=COPIES_PREFIX, dir=parent)
            except OSError as error:
                raise self._notKept(
                    error, f"could not make a folder in {parent} to copy the sections into",
                ) from error
        # the section is listed to put back only once all it had is kept: a
        # keep stopped part way leaves a section the import has not changed
        try:
            try:
                shutil.copyfile(section.filepath, self._copy(section.n))
            except OSError as error:
                raise self._notKept(
                    error, f"could not copy section {section.n} into {self.folder}",
                    section.n,
                ) from error
            issuer = getattr(self.series, "trace_id_issuer", None)
            ids = None if issuer is None else issuer.sectionRecord(section.n)
            data = getattr(self.series, "data", None)
            if data is not None:
                objects = data["objects"]
                row = data["sections"].get(section.n)
                measured = (
                    None if row is None else dict(row),
                    {
                        name: list(objects[name].traces.get(section.n, ()))
                        for name in section.contours if name in objects
                    },
                )
            registry = self._objectIds()
            if registry is not None:
                oids = {
                    name: oid for name in section.contours
                    if (oid := registry.peek(section.n, name)) is not None
                }
            self.paths[section.n] = section.filepath
            if issuer is not None:
                self.ids[section.n] = ids
            if data is not None:
                self.measured[section.n] = measured
                # after the copy: a file written since it no longer matches
                if data.namesFile(section.n):
                    self.named.add(section.n)
            if registry is not None:
                self.oids[section.n] = oids
            # listed last: restore() puts back the sections listed here
            self.sections[section.n] = set()
        except BaseException:
            # a part copy is no copy: never listed as one, or left behind
            for record in (self.sections, self.paths, self.ids, self.measured, self.oids):
                record.pop(section.n, None)
            self.named.discard(section.n)
            with contextlib.suppress(OSError):
                os.remove(self._copy(section.n))
            raise

    def _notKept(self, error : OSError, what : str, snum : int | None = None) -> OSError:
        """The error for a copy keep() could not make: a plain sentence that
        says what the import changed, with the error's own errno.

            Params:
                error (OSError): why the copy or its folder could not be made
                what (str): what PyReconstruct could not do, after its name
                snum (int): the section the import stopped before, if any
        """
        # how putting back ends is not known yet: __exit__ adds it
        if self.sections:
            done = f"The {self.job} stopped before section {snum}"
        else:
            done = f"The {self.job} changed nothing"
        reason = error.strerror or str(error)
        stopped = OSError(
            f"{done}: PyReconstruct {what} ({reason}). It copies each section "
            f"there before {self.changing}, so that a failed {self.job} can be "
            f"undone."
        )
        stopped.errno = error.errno
        if self.sections:
            self.stopped = stopped
        return stopped

    def changed(self, section):
        """Note the names the import changed on a section it was given."""
        if section.n in self.sections:
            self.sections[section.n] |= section.getAllModifiedNames()

    def notOurs(self, snum : int, digest : bytes) -> bool:
        """True if another program wrote what a section's file has now, so
        that the file is left as it is. An import does not tell."""
        return False

    def ours(self, snum : int):
        """The digest of what was written to a file that notOurs() left."""
        return None

    def _readFile(self, snum : int) -> bytes:
        """What a section's file has now."""
        def read():
            with open(self.paths[snum], "rb") as f:
                return f.read()

        if not self.knows_its_files:
            return read()
        from PyReconstruct.modules.backend.func.atomic_io import call_with_retry
        return call_with_retry(read)

    def _stillThere(self, snum : int, state):
        """Raise if a section's file is no longer the one that had this state."""
        if self.series.data.fileState(snum) != state:
            raise _ChangedMeanwhile("another program changed the file meanwhile")

    def _copy(self, snum : int) -> str:
        return os.path.join(self.folder, str(snum))

    def _objectIds(self):
        """The series' object id registry, or None for a stand-in series."""
        return getattr(getattr(self.series, "data", None), "object_ids", None)

    def restore(self, exc : BaseException):
        """Put the series back as it was before the import.

        In steps, each of which goes on when one before it failed, with a
        note on the error for each that did: the undo history; each section
        file from its copy, byte for byte, with what the issuer knew of it;
        for each file put back, the series data measured again from it with
        the object attributes from before the import (the series data
        measures a trace with its object's alignment), each name's traces
        taking the object id they had, and the window's copies read again
        from it; and last the attributes and history from before the
        import, over anything measuring changed. A file that cannot go back
        keeps its copy, and a note names both.

            Params:
                exc (BaseException): the error that stopped the import
        """
        if self.series_states is not None:
            self._step(exc, "the undo history", self.series_states.rollBack, self.undo)
        try:
            self._restoreSections(exc)
        finally:
            self._restoreAttributes(exc)

    def _step(self, exc : BaseException, what : str, step, *args) -> bool:
        """Run one step of putting the series back. If it fails, the
        import's error gets a note, and False is returned."""
        try:
            step(*args)
        except BaseException as failed:
            exc.add_note(f"Undoing the {self.job} could not put back {what}: {failed!r}")
            return False
        return True

    def _restoreAttributes(self, exc : BaseException):
        """Give the series back the attributes kept before the import."""
        for attr, value in self.attrs.items():
            self._step(exc, attr, setattr, self.series, attr, value)

    def _measuringAttributes(self, exc : BaseException) -> dict:
        """Give the series the object attributes from before the import to
        measure the sections with. Measuring can clear an object's alignment,
        so the series gets a copy of them two levels deep (an attribute is set
        or cleared whole: Series.setAttr), and the kept ones go back last. If
        that copy fails, it measures with the kept ones.

            Returns:
                (dict): name -> the alignment of each object that had one
                    (see _realign)
        """
        kept = self.attrs.get("obj_attrs")
        aligned : dict = {}
        if kept is None:
            return aligned

        def measuring():
            aligned.update(
                (name, attrs["alignment"])
                for name, attrs in kept.items() if "alignment" in attrs
            )
            self.series.obj_attrs = {name: dict(attrs) for name, attrs in kept.items()}

        if not self._step(exc, "a copy of the object attributes to measure with", measuring):
            self.series.obj_attrs = kept
        return aligned

    def _realign(self, section, aligned : dict):
        """Give each object on a section the alignment it had before the
        import, before the section is measured: measuring an earlier section
        clears one that section lacks (SeriesData.sectionTransform). Only the
        names on the section, the ones measuring it reads, so the work grows
        with the traces put back rather than with every object for every
        section.

            Params:
                section (Section): the section about to be measured
                aligned (dict): what _measuringAttributes returned
        """
        obj_attrs = self.series.obj_attrs
        for name in section.contours:
            if name in aligned:
                attrs = obj_attrs.setdefault(name, {})
                if attrs.get("alignment") != aligned[name]:
                    attrs["alignment"] = aligned[name]

    def _restoreSections(self, exc : BaseException):
        """Put back the section files, then the series data read from them."""
        series = self.series
        # a closed series' working folder is no longer this series' to write
        if not self.sections or getattr(series, "closed", False) is True:
            return

        from .section_read_ahead import READ_AHEAD
        from .trace_id import sectionFileDigest

        # Windows cannot replace a file the speculative reader holds open;
        # if it will not stop, each file below is still tried
        self._step(exc, "the section files: the reader ahead would not stop", READ_AHEAD.stop)

        # the bytes first, each file on its own, whatever measuring does
        # after: once a file is back, its copy is no longer needed
        failed : tuple[int, BaseException] | None = None
        data = getattr(series, "data", None)
        waiting = sorted(self.sections, reverse=True)
        again = set()
        others = set()  # whose files another program changed
        while waiting:
            snum = waiting.pop()
            # what the import wrote, which a copy read since it holds: a save
            # of that copy, unchanged, then writes nothing and loses nothing
            # (Section._readBeforePutBack). Unknown if the file will not read
            held : bytes | None = None
            state = None if data is None else data.fileState(snum)
            written : bytes | None = None
            unknown = None
            try:
                held = self._readFile(snum)
                written = sectionFileDigest(held)
            except BaseException as error:
                held = written = None
                # nothing is lost where there is no file
                if self.knows_its_files and not isinstance(error, FileNotFoundError):
                    unknown = error
            left = written is not None and self.notOurs(snum, written)
            if left:
                others.add(snum)
                exc.add_note(
                    f"Another program changed section {snum} during the {self.job}. "
                    "Its file stays as that program left it."
                )
                # a copy of the section read before now holds what was written here
                written = self.ours(snum)
                # the row kept is that of the file before it
                self.named.discard(snum)
            try:
                if unknown is not None:
                    raise OSError(f"its file could not be read: {unknown!r}")
                with open(self._copy(snum), "rb") as src:
                    # a file the import left as it was is back already, and
                    # needs no write, which a full volume would refuse (the
                    # import copies every section it reads, changed or not)
                    same = (
                        held is not None
                        and os.fstat(src.fileno()).st_size == len(held)
                        and src.read() == held
                    )
                    if not left and not same:
                        src.seek(0)
                        state = _atomicCopy(
                            src, self.paths[snum],
                            functools.partial(self._stillThere, snum, state) if self.knows_its_files else None,
                        )
            except _ChangedMeanwhile as error:
                # judged once more, by what that program put there
                if snum in again:
                    failed = failed or (snum, error)
                    series.markSectionPutBack(snum, self.ours(snum), self.job)
                else:
                    again.add(snum)
                    waiting.append(snum)
                continue
            except BaseException as error:
                if not left:
                    failed = failed or (snum, error)
                    if unknown is not None:
                        series.markSectionPutBack(snum, self.ours(snum), self.job)
                    continue
                # only the copy did not read: the file is that program's all
                # the same, and the copy stays
                same = False
                exc.add_note(f"The copy of section {snum} could not be compared with it: {error!r}")
            # before anything else: a copy of the section read before now
            # holds the import, and is not written again (Section.save)
            series.markSectionPutBack(snum, written, self.job)
            self.back.add(snum)
            self.states[snum] = state
            if left and not same:
                # it can have edits that the file of the other program has not
                self.theirs.add(snum)
            else:
                # if this fails, the copy goes with the folder, unlisted
                with contextlib.suppress(OSError):
                    os.remove(self._copy(snum))
            # the bytes are the ones the issuer knew before the import: its
            # record for them gives the traces their ids back, and a load
            # does not take the file for one changed outside this session
            if snum in self.ids:
                self._step(
                    exc, f"the trace ids of section {snum}",
                    series.trace_id_issuer.putBackSectionRecord, snum, self.ids[snum],
                )
        if failed is not None:
            exc.add_note(f"Putting back section {failed[0]} failed: {failed[1]!r}")
        if failed is not None or self.theirs:
            self._keepCopies(exc)

        registry = self._objectIds()
        unread = {}

        def load(series, snum):
            # a section that will not read is noted below, and the others
            # are still measured and read again by the window
            try:
                section = series.loadSection(snum)
                # names the import added are cleared from the series data too
                section.modified_contours |= self.sections[snum]
                # each name's traces take back the object id they had, which
                # the links and undo steps name: an id the import emptied is
                # neither placed nor kept by the host tree from before
                if registry is not None:
                    for name, oid in self.oids.get(snum, {}).items():
                        if len(section.contours.get(name, ())):
                            registry.place(snum, name, oid)
            except BaseException as error:
                unread[snum] = error
                return None
            return section

        aligned = self._measuringAttributes(exc)
        # the sections whose copies in the window were read again, and
        # those measured
        shown = set()
        measured = set()
        # what measuring changes in the attributes, restore() puts back
        # after it
        try:
            for snum, section in series.enumerateSections(
                message=f"Undoing the {self.job}...",
                section_numbers=sorted(self.back),
                load=load,
            ):
                if section is None:
                    exc.add_note(
                        f"Undoing the {self.job} could not read section {snum} "
                        f"again: {unread[snum]!r}"
                    )
                    continue
                # each section with the alignments from before the import:
                # measuring one can clear an alignment that a later one has
                self._step(
                    exc, f"the alignments to measure section {snum} with",
                    self._realign, section, aligned,
                )
                # the file already holds what it held: a save would write it
                # again, rounding rows the import never touched
                if self._step(
                    exc, f"the series data of section {snum}",
                    functools.partial(
                        series.data.updateSection,
                        section, update_traces=True, log_events=False,
                    ),
                ):
                    measured.add(snum)
                    series.data.fileHolds(section, self.states.get(snum))
                # whatever measuring did: the window's copies hold the import
                if self._step(
                    exc, f"the window's copies of section {snum}",
                    series.passWroteSection, section,
                ):
                    shown.add(snum)
        except BaseException as stopped:
            exc.add_note(f"Measuring the sections put back stopped: {stopped!r}")
        # a section that did not measure keeps in the series data what the
        # import wrote there, and the Object List would offer an object no
        # file has: it gets back what it had before the import, which the
        # file it was measured from holds again
        for snum in sorted(self.back - measured):
            if snum in self.measured and self._step(
                exc, f"the series data of section {snum} from before the {self.job}",
                self._putBackData, snum,
            ) and snum in self.named:
                series.data.read_from[snum] = series.data.sameFile(snum, self.states[snum])
        # one that another program changed is not as it was, and has its own note
        not_shown = sorted(self.back - shown - others)
        if not_shown:
            exc.add_note(
                f"These sections are back as they were before the {self.job}, but "
                "the copies of them held during it were not read again: "
                + ", ".join(str(snum) for snum in not_shown)
            )

    def _putBackData(self, snum : int):
        """Give the series data of a section put back what it had before
        the import (keep): its row, and the measured traces of each name.
        A name the import brought loses its traces there, and the object
        goes when it has none left.

            Params:
                snum (int): the section, whose file is back
        """
        from .series_data import ObjectData

        data = self.series.data
        row, traces = self.measured[snum]
        if row is not None:
            data["sections"][snum] = dict(row)
        objects = data["objects"]
        # an object whose traces are still the ones read at open has not
        # been measured since, so the import did not change it
        names = {
            name for name, obj in objects.items()
            if obj.columnRows() is None and snum in obj.traces
        }
        # the object ids in step, as updateSection keeps them: each name
        # with traces there takes back the id it had (restore's load)
        registry = self._objectIds()
        oids = self.oids.get(snum, {})
        for name in names | self.sections[snum] | traces.keys():
            obj = objects.get(name)
            if obj is not None:
                obj.clearSection(snum)
            if traces.get(name):
                if obj is None:
                    obj = objects[name] = ObjectData()
                obj.traces[snum] = list(traces[name])
                if registry is not None:
                    if name in oids:
                        registry.place(snum, name, oids[name])
                    else:
                        registry.ensure(snum, name)
            elif registry is not None:
                registry.drop(snum, name, keep=True)
            if obj is not None and obj.isEmpty():
                del objects[name]

    def _keepCopies(self, exc : BaseException):
        """Keep the copies of the sections whose files are not back or are
        another program's, and say where they are."""
        if self.folder is None or not (self.notBack() or self.theirs):
            return
        # keep() recorded only complete copies. A failed lookup can make
        # one look absent. Protect the folder before building the note.
        folder, self.folder = self.folder, None
        self.kept = folder
        for snums, why in (
            (self.notBack(), f"The {self.job} could not put back these sections"),
            (sorted(self.theirs), "Another program changed these sections"),
        ):
            if snums:
                exc.add_note(
                    f"{why}; their files from before the {self.job} are in {folder}: "
                    + ", ".join(str(snum) for snum in snums)
                )

    def close(self):
        """Remove the copies, unless restore kept them."""
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
