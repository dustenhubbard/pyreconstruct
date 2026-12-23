"""Which working file holds which section: the section map.

A section file in a working folder keeps the name it was created with for as
long as the folder lives, and until Close the folder only gains files: Delete
takes a section out of the map and leaves its file. Once Insert, Reorder or Delete sections has run in a
folder, the series file (`<name>.ser`) says which file holds each section
number, under KEY: `{"0": 3, "1": 0, ...}`, section number to file number. A
renumbering is then one write of the series file, with the atomic replace
every save already uses, so a stop at any point leaves the folder holding the
whole old numbering or the whole new one.

The map holds file numbers, not names. Save As renames the files' prefix, and
one that could not finish leaves files under both prefixes; a number is found
under either, as the listing always found it. A map this module cannot use
refuses the open. It never moves, renames or deletes anything.

A folder with no map is read as every build has read it: each numbered file
is the section of its number.

With the first map, a marker is written beside it: a numbered file that is
not JSON. A build that predates the map (v1.26.0 and older) reads it as a
section and fails loudly, rather than numbering the sections by file name.
Measured against v1.26.0: the open raises, and the .jser and the section
files are left as they were; in a folder with stubs from the store it fills
stubs and changes lazy-sections.json before it raises.
"""

import errno
import os
import threading
from datetime import datetime

#: the series file's key for the map
KEY = "section_files"

#: the file number of the marker; never a section's file, never listed
MARKER_NUMBER = 999_999_999

#: held from a handle's check for the marker through its write of a series
#: file, and while the marker is written (Series.save, writeMarker): in this
#: process no series file without a map lands after the marker. It assumes
#: no publication starts inside another on the same thread: an RLock lets a
#: nested Insert or Save through, and nothing in a write runs one (no event
#: loop, no callback). Code that could must not hold it across that call.
PUBLISHING = threading.RLock()

## ---------------------------------------------------------------------------
## User-facing text. Everything that shows one of these reads it from here.
## ---------------------------------------------------------------------------

#: the dialog that replaces the unsaved-version question, first paragraph
MAP_UNUSABLE = (
    "This series has unsaved work in its working folder, but PyReconstruct"
    " cannot tell which file there is which section, so the unsaved version"
    " cannot be opened."
)
#: the dialog's middle line, when a file the map names is gone
MAP_FILE_MISSING = "Section {section} is listed as {name}, and that file is not in the folder."
#: the dialog's middle line, when more than one file in the folder has the
#: file number the map gives a section
MAP_FILE_AMBIGUOUS = (
    "More than one file in the working folder has file number {number}."
    " PyReconstruct cannot tell which file belongs to section {section}."
)
#: the dialog's middle line, when the map itself cannot be used
MAP_UNREADABLE = "The list of section files in {ser} could not be read."
#: the dialog's last paragraph, with the path the folder is moved to
MAP_OPEN_LAST_SAVED = "Open the series as it was last saved? The working folder will be kept at:\n{aside}"
#: the notice when Open last saved cannot move the folder aside; then
#: MAP_NOT_MOVED_KEEP, the system's error and the folder's path, each in a
#: paragraph
MAP_NOT_MOVED = (
    "PyReconstruct could not move the working folder aside, so the last"
    " saved version was not opened."
)
MAP_NOT_MOVED_KEEP = (
    "Do not delete the working folder. It may contain unsaved changes."
    " Check that you have permission to rename folders where the series is"
    " saved, then try opening the series again."
)
#: the dialog's title, the one every notice uses (gui/utils notify)
MAP_DIALOG_TITLE = "PyReconstruct"
#: the dialog's button that opens the last save
MAP_OPEN_LAST_SAVED_BUTTON = "Open last saved"
#: Insert section could not write the new section's file
INSERT_WRITE_FAILED = (
    "Insert section changed nothing. PyReconstruct could not write the new"
    " section's file: {error}"
)
#: Insert, Reorder or Delete sections refused because more than one file
#: in the folder has a section's file number; the names follow, one a line
FILE_NUMBER_SHARED = (
    "Multiple files in the working folder have file number {number}."
    " PyReconstruct cannot determine which file to use. Do not delete or"
    " rename these files. Back up the working folder before troubleshooting."
)
#: a Save that finds another handle's numbering in the series file
SAVE_OTHER_NUMBERING = (
    "Save skipped. Another window or script changed the section numbers of"
    " this series while it was open here. Nothing was written to {path}."
)
#: the marker file's contents; not JSON, whatever the wording
MARKER_TEXT = (
    "This working folder was renumbered by a newer PyReconstruct. Open the"
    " series with that version to recover its unsaved work. This file is not"
    " a section.\n"
)


def isSectionNumber(n) -> bool:
    """True for a number a map can name: a plain int, 0 to ten digits.
    The same rule for a map read (resolve) and for a renumbering's keys."""
    return type(n) is int and 0 <= n < 10 ** 10


def fileNumber(name : str):
    """The file number in a working file's name (`<prefix>.<digits>`), or None."""
    stem, _, ext = name.rpartition(".")
    if not stem or not ext.isdigit() or not ext.isascii():
        return None
    return int(ext)


def listing(folder : str) -> dict:
    """{file number: [names]} for every numbered file in a working folder.

    The marker is left out. Raises OSError when the folder cannot be listed.
    """
    found : dict[int, list[str]] = {}
    for name in os.listdir(folder):
        number = fileNumber(name)
        if number is None or number == MARKER_NUMBER:
            continue
        if os.path.isdir(os.path.join(folder, name)):
            continue
        found.setdefault(number, []).append(name)
    return found


def entries(sections : dict) -> dict:
    """The map a series file holds for these sections ({number: file name}).

    Raises ValueError for a file name whose number is not ASCII digits (an
    older listing took any numeric suffix): resolve would refuse that map.
    """
    found = {str(snum): fileNumber(name) for snum, name in sorted(sections.items())}
    for snum, number in found.items():
        if number is None:
            raise ValueError(f"no file number in {sections[int(snum)]!r}")
    return found


class FileNumberShared(ValueError):
    """A renumbering refused because more than one file in the folder has
    the file number of one of its sections. `number` is that number and
    `names` the files that have it, sorted; `notice()` is what the Section
    list shows."""

    def __init__(self, message : str, number : int, names : list):
        super().__init__(message)
        self.number = number
        self.names = list(names)

    def notice(self) -> str:
        return FILE_NUMBER_SHARED.format(number=self.number) + "\n\n" + "\n".join(self.names)


def checkRenumbering(folder : str, series_name : str, sections : dict):
    """Raise ValueError unless a map naming sections ({section number: file
    name}) reads back as exactly those files in folder (resolve). A
    renumbering checks the map it will write before anything changes,
    rather than write one its own open refuses: a section number past ten
    digits, or a file number the folder holds under two names (`s.4` and
    `extra.4`, or `s.04`), which an unmapped folder's listing allowed. The
    second is a FileNumberShared."""
    mapped, problem = resolve(folder, series_name, entries(sections))
    if mapped == sections:
        return
    found = listing(folder)
    for snum, name in sorted(sections.items()):
        if not isSectionNumber(snum):
            raise ValueError(f"section {snum} has more digits than a section map can hold")
        number = fileNumber(name)
        held = sorted(found.get(number, []))
        if held != [name]:
            message = (
                f"a section map cannot name {name!r}: the folder holds file"
                f" number {number} as {held}"
            )
            if len(held) > 1:
                raise FileNumberShared(message, number, held)
            raise ValueError(message)
    raise ValueError(f"the section map would not read back: {problem or sections}")


class _NamedTwice(dict):
    """A JSON object that named a member twice; decoders keep the last.
    `twice` holds the names it repeated."""

    twice : frozenset = frozenset()


def _pairs(pairs):
    d = dict(pairs)
    if len(d) == len(pairs):
        return d
    d = _NamedTwice(d)
    seen, twice = set(), set()
    for k, _ in pairs:
        (twice if k in seen else seen).add(k)
    d.twice = frozenset(twice)
    return d


def decode(raw : bytes):
    """A working folder's series file, decoded. A series file naming the
    map twice, or a map naming a member twice, has its map made
    unreadable (None), so resolve refuses it: a decoder keeps only the
    last, which may leave sections out. Any other member named twice is
    read as before, the last one kept."""
    from PyReconstruct.modules.constants import fast_loads
    data = fast_loads(raw)
    if isinstance(data, dict) and KEY in data:
        import json
        root = json.loads(raw, object_pairs_hook=_pairs)
        if KEY in getattr(root, "twice", ()) or type(root.get(KEY)) is _NamedTwice:
            data[KEY] = None
    return data


def resolve(folder : str, series_name : str, raw) -> tuple:
    """The sections of a working folder, read through its map.

        Params:
            folder (str): the working folder
            series_name (str): the series' name, for the messages
            raw: the series file's KEY value
        Returns:
            (dict, None): {section number: file name}
            (None, str): the map cannot be used; the line that says why
    """
    ser = f"{series_name}.ser"
    unreadable = (None, MAP_UNREADABLE.format(ser=ser))
    if not isinstance(raw, dict) or not raw:
        return unreadable
    found = listing(folder)
    sections, used = {}, set()
    for key, number in raw.items():
        # a key is one section number, written one way: "1", never "01"
        if not (
            # (the length first, so int() never reads a huge key)
            isinstance(key, str) and key.isascii() and key.isdigit()
            and len(key) <= 10 and key == str(int(key)) and isSectionNumber(int(key))
            and type(number) is int and 0 <= number != MARKER_NUMBER
            and number not in used
        ):
            return unreadable
        used.add(number)
        names = found.get(number, [])
        if not names:
            return None, MAP_FILE_MISSING.format(
                section=int(key), name=f"{series_name}.{number}"
            )
        if len(names) > 1:
            return None, MAP_FILE_AMBIGUOUS.format(number=number, section=int(key))
        sections[int(key)] = names[0]
    return sections, None


def nextFileNumber(folder : str, sections : dict) -> int:
    """A file number no file in the folder has and no section names:
    the highest in use, plus one, and never the marker's. No file leaves
    the folder before Close (a deleted section's stays too), so a number
    is never given out twice while the folder lives."""
    used = set(listing(folder))
    used.update(fileNumber(name) for name in sections.values())
    used.discard(None)
    number = max(used, default=-1) + 1
    return number + 1 if number == MARKER_NUMBER else number


class MarkerUnread(OSError):
    """A file with the marker's number could not be read, so whether it is
    the marker cannot be told (findMarker). Not a FileExistsError: that says
    the file is not the marker."""


def _isMarker(path : str) -> bool:
    """True for the marker: MARKER_TEXT, or the start of it (a write a stop
    cut short), which no build reads as a section either. Its line ending
    may be CRLF too (a copy that changed line endings). Read as a stub is,
    never waiting on a pipe or a device (lazy_sections._readRegular): what
    is not a regular file is not the marker.

        Raises:
            MarkerUnread: the file could not be opened or read
    """
    from .lazy_sections import NotRegular, _readRegular
    lf = MARKER_TEXT.encode("utf-8")
    crlf = MARKER_TEXT.replace("\n", "\r\n").encode("utf-8")
    try:
        data = _readRegular(path, len(crlf) + 1)
    except NotRegular:
        return False
    except OSError as e:
        raise MarkerUnread(str(e)) from e
    return lf.startswith(data) or crlf.startswith(data)


def findMarker(folder : str):
    """The path of the marker in a working folder, or None. A renumbering
    has run where it is, so every series file written there names each
    section's file.

        Raises:
            FileExistsError: with the system's words, when a file with the
                marker's number is not the marker; an older build would read
                it as a section (a section numbered 999,999,999, say)
            MarkerUnread: a file with the marker's number cannot be read
            OSError: the folder cannot be listed
    """
    found = None
    for name in os.listdir(folder):
        if fileNumber(name) == MARKER_NUMBER:
            path = os.path.join(folder, name)
            if not _isMarker(path):
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), path)
            found = path
    return found


def _fitted(folder : str, stem : str, ending : str) -> str:
    """stem + ending, the stem shortened to fit the file system's longest name."""
    try:
        limit = os.pathconf(folder or os.curdir, "PC_NAME_MAX")
    except (OSError, ValueError, AttributeError):
        limit = 255
    while stem and len(os.fsencode(stem + ending)) > limit:
        stem = stem[:-1]
    return stem + ending


def writeMarker(folder : str, series_name : str):
    """Write the marker, once, under the series' name shortened to fit; an
    existing one is kept. Raises FileExistsError, with the system's words,
    when something that is not the marker has its number, and MarkerUnread
    when a file with its number cannot be read (findMarker)."""
    from PyReconstruct.modules.backend.func.atomic_io import holding
    holding(PUBLISHING, lambda: _writeMarker(folder, series_name))


def _writeMarker(folder : str, series_name : str):
    if findMarker(folder):
        return
    path = os.path.join(folder, _fitted(folder, series_name, f".{MARKER_NUMBER}"))
    try:
        with open(path, "xb") as f:  # the same bytes on every system
            f.write(MARKER_TEXT.encode("utf-8"))
    except FileExistsError:
        if not _isMarker(path):
            raise


class MapUnread(OSError):
    """A working folder's series file could not be read, or its section map
    cannot be used (sectionFiles). `problem` is the line that says why.
    `refused` is True when the map was read and cannot be used, which the
    open refuses before it asks (problemIn); False when the file itself, or
    a file with the marker's number, could not be read or the folder could
    not be checked, which the open reports as it always has. Not a
    lazy_sections.SectionUnavailable: a resume never moves a folder aside
    for it."""

    def __init__(self, problem : str, refused : bool, detail : str = ""):
        super().__init__(f"{problem} ({detail})" if detail else problem)
        self.problem = problem
        self.refused = refused


def sectionFiles(ser_fp : str):
    """{section number: file name} by the section map in a working folder's
    series file, from one read of it. None when that file names no map, and
    every numbered file is the section of its number.

    The file is read as a stub is, never waited on: a pipe or a device in
    its place cannot be read (lazy_sections._readRegular). Whether there is
    a series file to read is the caller's to tell, from the folder's
    listing: a file that is listed and then cannot be read, even one gone
    by the time it is read, is never taken for a folder with no map.

        Raises:
            MapUnread: the file cannot be read or decoded, or is not a JSON
                object; the folder cannot be checked for a file with the
                marker's number, or one there is not the marker; or the map
                cannot be used (resolve)
    """
    from .lazy_sections import _readRegular
    folder = os.path.dirname(ser_fp)
    name = os.path.basename(ser_fp)[:-len(".ser")]
    unreadable = MAP_UNREADABLE.format(ser=f"{name}.ser")
    try:
        data = decode(_readRegular(ser_fp))
    except (OSError, ValueError, RecursionError) as e:
        raise MapUnread(unreadable, False, str(e)) from e
    try:
        findMarker(folder)
    except FileExistsError as e:
        raise MapUnread(unreadable, True, str(e)) from e
    except OSError as e:
        # not checked is not checked clean: an older build would read a file
        # with the marker's number as a section. A marker that cannot be read
        # (MarkerUnread) is not known to be another file either: reported as
        # a series file that cannot be read, never as an unusable map
        raise MapUnread(unreadable, False, str(e)) from e
    if not isinstance(data, dict):
        raise MapUnread(unreadable, False)
    if KEY not in data:
        return None
    try:
        sections, problem = resolve(folder, name, data[KEY])
    except OSError as e:
        raise MapUnread(unreadable, True, str(e)) from e
    if problem:
        raise MapUnread(problem, True)
    return sections


def problemIn(ser_fp : str):
    """Why the map in a working folder's series file cannot be used, or None
    (no map, a usable one, or a series file that cannot be read or is not
    there, which the open reports as it always has). For Series.openJser,
    before it fills anything, where the folder may not exist; the window,
    which has listed the file, refuses a read that fails (sectionFiles).
    A file with the marker's number that cannot be read is a problem too:
    a fill or a later read that finds it readable would act on a folder
    this check never cleared."""
    try:
        sectionFiles(ser_fp)
    except MapUnread as e:
        if e.refused or isinstance(e.__cause__, MarkerUnread):
            return e.problem
    return None


def asideName(folder : str) -> str:
    """A free name beside a working folder to move it to:
    `<folder>.unopened-<local date and time>`, the folder's name shortened to
    fit the file system's longest name.

        Raises:
            FileExistsError: no free name was found, for the last name tried
    """
    parent, base = os.path.split(folder)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for n in range(1, 100):
        ending = f".unopened-{stamp}" + (f"-{n}" if n > 1 else "")
        aside = os.path.join(parent, _fitted(parent, base, ending))
        if not os.path.lexists(aside):
            return aside
    raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), aside)
