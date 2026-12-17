"""Reorder sections interrupted on either side of a rename puts every file back.

``Series.reorderSections`` moves each section file to a temporary name, then to
its new number, and if anything raises it undoes the moves made so far. Ctrl+C
(SIGINT) can arrive just after ``os.rename`` has moved a file, before the loop
has noted the move. The undo then missed that file: interrupted in the first
phase, it stayed under its temporary name and recovery lost its section; in the
second, it kept its new number and recovery showed another section's image
there. The interrupts here are real SIGINTs, raised in this process with
Python's own handler, on either side of each rename of a real reorder.
"""

import errno
import importlib
import json
import os
import re
import shutil
import signal
import threading
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.series import SeriesSaveError


FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"

# the working folder's note of the sections a failed reorder could not show
# are back under their own names (Series._keepUnresolved)
UNRESOLVED_REORDER = "reorder-unresolved.json"

# old number : new number. "gap" closes the hole a deleted section 1 leaves (the
# default map); "cycle" sends three sections round a cycle, swaps two, and so
# moves files onto names other files are leaving.
MAPS = {
    "gap": {0: 0, 2: 1, 3: 2, 4: 3},
    "cycle": {0: 2, 1: 0, 2: 1, 3: 4, 4: 3},
}


@pytest.fixture
def sigint():
    """Python's own SIGINT handler, which raises KeyboardInterrupt."""
    assert threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, previous)


def reopen(path):
    series = Series.openJser(str(path), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


@pytest.fixture
def opened(tmp_path):
    """Open a saved copy of the fixture, shaped for one of MAPS."""
    series_list = []

    def make(shape):
        path = tmp_path / "s.jser"
        shutil.copyfile(FIXTURE, path)
        series = reopen(path)
        series_list.append(series)
        if shape == "gap":
            series.deleteSections([1])
        series.current_section = 2
        series.saveJser()
        assert set(MAPS[shape]) == set(series.sections)
        return path, series

    yield make
    for series in series_list:
        if not series.closed:
            series.close()


def state(series):
    """What a reorder that did not happen must leave: the index, each section's
    file and image under its own name, no temporary file, the z-traces and the
    current section."""
    directory = Path(series.hidden_dir)
    return {
        "sections": dict(series.sections),
        "files": {
            name: (directory / name).read_bytes()
            for name in series.sections.values()
            if (directory / name).exists()
        },
        "images": {
            n: series.loadSection(n).src if (directory / name).exists() else None
            for n, name in sorted(series.sections.items())
        },
        "temporary": sorted(p.name for p in directory.glob("*.temp")),
        "ztraces": {
            name: [tuple(point) for point in trace.points]
            for name, trace in series.ztraces.items()
        },
        "current": series.current_section,
    }


def section_bytes(directory, name):
    """The bytes of every section file, under a number or a temporary name."""
    pattern = re.compile(rf"{re.escape(name)}\.\d+(\.temp)?")
    return sorted(
        path.read_bytes() for path in directory.iterdir()
        if pattern.fullmatch(path.name)
    )


def recovered_state(path, series, tmp_path):
    """Open a copy of the saved file and working folder, as after a crash."""
    destination = tmp_path / "recovery"
    destination.mkdir()
    shutil.copy2(path, destination / path.name)
    folder = Path(series.hidden_dir)
    shutil.copytree(folder, destination / folder.name)
    recovered = reopen(destination / path.name)
    try:
        assert recovered.leave_open  # the working folder, not the .jser
        return state(recovered)
    finally:
        recovered.close()


def recovered_and_drawn(path, series, tmp_path):
    """recovered_state, and every z-trace placed on every recovered section as
    the field draws it (Ztrace.getSectionData), which needs the section of each
    of its points: a point on a section the folder lost raises KeyError."""
    destination = tmp_path / "recovery-drawn"
    destination.mkdir()
    shutil.copy2(path, destination / path.name)
    folder = Path(series.hidden_dir)
    shutil.copytree(folder, destination / folder.name, symlinks=True)
    recovered = reopen(destination / path.name)
    try:
        assert recovered.leave_open
        assert recovered.ztraces
        for n in recovered.sections:
            section = recovered.loadSection(n)
            for ztrace in recovered.ztraces.values():
                ztrace.getSectionData(recovered, section)
        return state(recovered)
    finally:
        recovered.close()


def interrupt_rename(patch, directory, at, when, fail_undo=False, unreadable=None):
    """SIGINT just before or just after the at-th rename in the series folder,
    or with when="fails", that rename fails and moves nothing.

    With fail_undo, the rename that would undo that move fails as well. With
    unreadable, from the at-th rename on, every lookup (os.lstat) of the names
    unreadable(calls) returns fails with EIO, as on a failing disk.
    """
    original, original_lstat = os.rename, os.lstat
    calls = []
    broken = set()

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        if fail_undo and len(calls) > at and calls[-1] == calls[at - 1][::-1]:
            raise OSError(errno.EIO, "injected undo failure", src)
        if len(calls) == at:
            if unreadable:
                broken.update(unreadable(calls))
            if when == "fails":
                raise OSError(errno.EIO, "injected rename failure", src)
            if when == "before":
                signal.raise_signal(signal.SIGINT)
        result = original(src, dst, *args, **kwargs)
        if len(calls) == at and when == "after":
            signal.raise_signal(signal.SIGINT)
        return result

    def lstat(path, *args, **kwargs):
        if (
            isinstance(path, (str, os.PathLike))
            and Path(path).parent == directory
            and Path(path).name in broken
        ):
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original_lstat(path, *args, **kwargs)

    patch.setattr(os, "rename", rename)
    patch.setattr(os, "lstat", lstat)
    return calls


def assert_reordered(series, d, before):
    """Reorder sections worked: each section's file, image, z-trace points and
    the current section are under the new numbers, and no temporary file is
    left."""
    moved = state(series)
    assert moved["images"] == {d[n]: src for n, src in before["images"].items()}
    assert moved["files"] == {
        f"{series.name}.{d[n]}": before["files"][name]
        for n, name in before["sections"].items()
    }
    assert moved["temporary"] == []
    assert moved["current"] == d[before["current"]]
    assert moved["ztraces"] == {
        name: [(x, y, d[snum]) for x, y, snum in points]
        for name, points in before["ztraces"].items()
    }


def error_notes(error):
    return "\n".join(getattr(error, "__notes__", []))


def assert_last_move_unsure(
    path, series, d, before, contents, error, calls, at, tmp_path, left="target", inodes=True
):
    """The at-th move took its file to its target (left="target"), or never
    moved it from a temporary name (left="source"), and no lookup there can
    show the file is the section's: it fails, or gives no inode number
    (inodes=False). The file stays there, never renamed on, and the error
    names both names of that move for its section.

    Every other section's file is under its own name, or under the name the
    error gives with its section: that is every section file in the folder,
    by name and bytes. The index, the z-traces and the current section are as
    before, and no file is written over. While a file is out of place a Save
    is refused and leaves the .jser as it was, and Reorder sections changes
    nothing. Otherwise a fresh open of the working folder finds every section
    as it was, Reorder sections works, and a Save then goes ahead when a
    lookup can show each section's file is its own."""
    directory = Path(series.hidden_dir)
    src, dst = calls[at - 1]
    own = {b: a for a, b in calls[:at - 1]}.get(src, src)
    snum = int(own.rsplit(".", 1)[1])
    assert (
        f"could not check where the file of section {snum} is: {src} or {dst}"
    ) in error_notes(error)
    named = stranded(error)
    assert snum not in named.values()
    expected = {}
    for n, name in before["sections"].items():
        if n == snum:
            where = src if left == "source" else dst
        else:
            where = next((k for k, v in named.items() if v == n), name)
        expected[where] = before["files"][name]
    assert {
        name: data for name, data in section_files(directory).items()
        if SECTION_FILE(series.name).fullmatch(name)
    } == expected
    assert sorted(expected.values()) == contents
    assert series.sections == before["sections"]
    assert series.current_section == before["current"]
    assert state(series)["ztraces"] == before["ztraces"]
    assert_noted(series, error)
    if state(series) == before:
        assert recovered_state(path, series, tmp_path) == before
        series.reorderSections(dict(d))
        assert_reordered(series, d, before)
        if inodes:
            series.saveJser()
            assert not (directory / UNRESOLVED_REORDER).exists()
        else:
            assert_save_refused(path, series)
    else:
        files = section_files(directory)
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(d))
        assert section_files(directory) == files
        assert_save_refused(path, series)


def SECTION_FILE(name):
    """A section file's name: under a number, or a temporary name."""
    return re.compile(rf"{re.escape(name)}\.\d+(\.temp)?")


def assert_noted(series, error):
    """The working folder keeps the note of the sections a reorder could not
    show are back, exactly when the error names one."""
    noted = Path(series.hidden_dir) / UNRESOLVED_REORDER
    assert noted.exists() == bool(error_notes(error))
    if noted.exists():
        kept = json.loads(noted.read_bytes())
        assert kept["notes"] == list(getattr(error, "__notes__", []))


def assert_save_refused(path, series):
    """A Save is refused, says why and what to do, and writes nothing."""
    saved = path.read_bytes()
    with pytest.raises(SeriesSaveError, match="a section file may be under the wrong number"):
        series.saveJser()
    assert path.read_bytes() == saved


def stranded(error):
    """The "could not put back" note's file name : section number pairs."""
    found = re.search(r"could not put these section files back: (.*)", error_notes(error))
    if not found:
        return {}
    pairs = [re.fullmatch(r"(\S+) \(section (\d+)\)", item) for item in found.group(1).split(", ")]
    assert all(pairs), found.group(1)
    return {pair.group(1): int(pair.group(2)) for pair in pairs}


def stranded_names(error):
    """The names the "could not put back" note lists."""
    return list(stranded(error))


CASES = [
    (shape, at, when)
    for shape, d in MAPS.items()
    for at in range(1, 2 * len(d) + 1)  # both phases, through the last move
    for when in ("before", "after")
]


@pytest.mark.parametrize(
    "shape, at, when", CASES, ids=[f"{s}-{a}-{w}" for s, a, w in CASES]
)
def test_interrupted_reorder_leaves_every_section_as_it_was(
    opened, tmp_path, monkeypatch, sigint, shape, at, when
):
    path, series = opened(shape)
    d = MAPS[shape]
    before = state(series)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(patch, Path(series.hidden_dir), at, when)
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(d))
    assert state(series) == before
    assert recovered_state(path, series, tmp_path) == before
    assert not getattr(info.value, "__notes__", None)
    # each move made is undone once, and only those: a move the interrupt came
    # before is not undone
    made = at if when == "after" else at - 1
    assert len(calls) == at + made

    # and Reorder sections works when tried again
    series.reorderSections(dict(d))
    assert_reordered(series, d, before)


@pytest.mark.parametrize("shape, at", [("gap", 2), ("gap", 6), ("cycle", 10)])
def test_interrupt_whose_undo_fails_names_the_file_and_overwrites_nothing(
    opened, monkeypatch, sigint, shape, at
):
    _, series = opened(shape)
    directory = Path(series.hidden_dir)
    sections = dict(series.sections)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(patch, directory, at, "after", fail_undo=True)
        # the interrupt is what the caller sees, not the undo's error
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(MAPS[shape]))
    left = calls[at - 1][1]  # the name the interrupted move gave its file
    assert left in stranded_names(info.value)
    # every section's bytes are still in the folder, none written over
    assert section_bytes(directory, series.name) == contents
    assert series.sections == sections
    # and a second try moves no file over the one left behind
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(MAPS[shape]))
    assert section_bytes(directory, series.name) == contents


RAISED = {"fails": OSError, "before": KeyboardInterrupt, "after": KeyboardInterrupt}

# names whose lookups fail: the one the move before the at-th (known to have
# finished) gave its file, both of that move's names, or the at-th move's target
UNREADABLE = {
    "finished": lambda calls: {calls[-2][1]},
    "finished-both": lambda calls: set(calls[-2]),
    "last": lambda calls: {calls[-1][1]},
}

LOOKUP_CASES = [
    (shape, at, when, which)
    for shape, d in MAPS.items()
    for at in (2, len(d) + 1, 2 * len(d))  # first phase, second, last move
    for when in RAISED
    for which in UNREADABLE
]


@pytest.mark.parametrize(
    "shape, at, when, which",
    LOOKUP_CASES,
    ids=[f"{s}-{a}-{w}-{u}" for s, a, w, u in LOOKUP_CASES],
)
def test_failed_lookup_during_the_undo_returns_what_it_can_and_names_the_rest(
    opened, tmp_path, monkeypatch, sigint, shape, at, when, which
):
    """A lookup that fails says nothing about whether a file is there. The undo
    needs none for a move known to have finished, and settles the last move,
    which may never have happened, from the name it left: every file whose
    old name can be checked goes back, with no note. A file whose old name
    cannot be checked is not renamed onto it: it stays where it is, and the
    error names it with its section. The last move's file, moved to a target
    that cannot be looked up, stays at that target: no lookup shows it is the
    section's file, and the error names both names of the move."""
    path, series = opened(shape)
    d = MAPS[shape]
    directory = Path(series.hidden_dir)
    before = state(series)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, directory, at, when, unreadable=UNREADABLE[which]
        )
        with pytest.raises(RAISED[when]) as info:
            series.reorderSections(dict(d))
    unreadable = UNREADABLE[which](calls[:at])
    made = at if when == "after" else at - 1
    if which == "last" and when == "after":
        assert_last_move_unsure(
            path, series, d, before, contents, info.value, calls, at, tmp_path
        )
        return
    assert "could not check where" not in error_notes(info.value)
    if unreadable.isdisjoint(old for old, _ in calls[:made]):
        # no file goes back under a name that cannot be checked
        assert state(series) == before
        assert recovered_state(path, series, tmp_path) == before
        assert not error_notes(info.value)
        series.reorderSections(dict(d))
        assert_reordered(series, d, before)
    else:
        stranded = stranded_names(info.value)
        assert stranded and all((directory / name).exists() for name in stranded)
        assert section_bytes(directory, series.name) == contents
        assert series.sections == before["sections"]
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(d))
        assert section_bytes(directory, series.name) == contents


@pytest.mark.parametrize("shape", MAPS)
@pytest.mark.parametrize("when", RAISED)
@pytest.mark.parametrize("phase", ["first", "second", "last"])
def test_last_move_that_cannot_be_checked_is_named_and_overwrites_nothing(
    opened, tmp_path, monkeypatch, sigint, shape, when, phase
):
    """Lookups of both names of the last move fail, so where its file is cannot
    be known. The error names the file and where to look, every other move is
    undone or named, and no file is renamed over."""
    path, series = opened(shape)
    d = MAPS[shape]
    directory = Path(series.hidden_dir)
    before = state(series)
    contents = section_bytes(directory, series.name)
    at = {"first": 1, "second": len(d) + 1, "last": 2 * len(d)}[phase]
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, directory, at, when, unreadable=lambda calls: set(calls[-1])
        )
        with pytest.raises(RAISED[when]) as info:
            series.reorderSections(dict(d))
    src, dst = calls[at - 1]
    own = {b: a for a, b in calls[:at - 1]}.get(src, src)
    snum = int(own.rsplit(".", 1)[1])
    assert (
        f"could not check where the file of section {snum} is: {src} or {dst}"
    ) in error_notes(info.value)
    # every section's bytes are still in the folder, none written over
    assert section_bytes(directory, series.name) == contents
    assert series.sections == before["sections"]
    if state(series) == before:
        assert recovered_state(path, series, tmp_path) == before
        series.reorderSections(dict(d))
        assert_reordered(series, d, before)
    else:
        # a second try moves no file over the one left behind
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(d))
        assert section_bytes(directory, series.name) == contents


@pytest.mark.parametrize("shape, at", [("gap", 2), ("gap", 8), ("cycle", 10)])
def test_failed_undo_whose_file_cannot_be_checked_is_named_and_kept(
    opened, monkeypatch, sigint, shape, at
):
    """The interrupted move's file is at a name that cannot be looked up (and
    its undo would fail). It is named, not taken for gone, and no other undo
    renames onto it: in the gap-8 and cycle-10 cases one would land on that
    name. No lookup shows it is the section's file, so the error names both
    names of its move."""
    _, series = opened(shape)
    directory = Path(series.hidden_dir)
    sections = dict(series.sections)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, directory, at, "after", fail_undo=True,
            unreadable=lambda calls: {calls[-1][1]},
        )
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(MAPS[shape]))
    src, dst = calls[at - 1]
    own = {b: a for a, b in calls[:at - 1]}.get(src, src)
    assert (
        f"could not check where the file of section {own.rsplit('.', 1)[1]} "
        f"is: {src} or {dst}"
    ) in error_notes(info.value)
    assert (directory / dst).exists() and not (directory / src).exists()
    assert section_bytes(directory, series.name) == contents
    assert series.sections == sections
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(MAPS[shape]))
    assert section_bytes(directory, series.name) == contents


def test_name_that_cannot_be_checked_is_never_renamed_onto(opened, monkeypatch):
    """A file left under a temporary name can be the only copy of a section.
    When its name cannot be looked up, Reorder sections stops with the lookup's
    error before renaming onto it, and puts back what it moved.

    The check that refuses a taken temporary name before any move is
    os.path.lexists, which says False when its lookup fails. It is made to say
    so here directly: on Windows it does not go through os.lstat, so failing
    os.lstat alone would leave it seeing the file. The lookup failure is then
    injected at the check before the rename onto that name.
    test_hunt_reorder_io covers the refusal when the name can be checked."""
    _, series = opened("gap")
    directory = Path(series.hidden_dir)
    leftover = directory / f"{series.name}.1.temp"
    leftover.write_bytes(b"only copy")
    before = state(series)
    original, original_lexists = os.lstat, os.path.lexists
    renames = []
    original_rename = os.rename

    def lexists(path):
        if Path(path) == leftover:
            return False  # its lookup failed
        return original_lexists(path)

    def rename(src, dst, *args, **kwargs):
        renames.append((Path(src).name, Path(dst).name))
        return original_rename(src, dst, *args, **kwargs)

    def lstat(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and Path(path) == leftover:
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os.path, "lexists", lexists)
        patch.setattr(os, "lstat", lstat)
        patch.setattr(os, "rename", rename)
        with pytest.raises(OSError, match="injected lookup failure"):
            series.reorderSections(dict(MAPS["gap"]))
    # stopped at the check before the move onto that name: the move to s.0.temp
    # was made and undone, and nothing was renamed onto the leftover
    first = (f"{series.name}.0", f"{series.name}.0.temp")
    assert renames == [first, first[::-1]]
    assert leftover.read_bytes() == b"only copy"
    assert state(series) == before


def foreign_section(directory, name):
    """Valid section bytes unlike any section's: section 0's, another image."""
    data = json.loads((directory / f"{name}.0").read_bytes())
    data["src"] = "another_writer.tif"
    return json.dumps(data).encode()


def reuse_name(patch, directory, at, side, when, foreign, lookup):
    """Another file takes a name of the at-th rename in the series folder.

    side="target": it appears at the target just before the rename, which then
    refuses (when="refused", FileExistsError, as on Windows) or is interrupted
    before it moves anything (when="before"). side="source": the rename moves
    the file, the source name is reused at once, and the rename is interrupted
    (when="after") or reports a failure (when="fails").

    foreign is the bytes to write, or None for a dangling link. lookup names
    whose lookups (os.lstat) fail with EIO from then on: "target", "source" or
    "both", or "target-once" for only the next lookup of the target.
    Returns (renames, raised, the reused name).
    """
    original, original_lstat = os.rename, os.lstat
    calls = []
    raised = {
        "refused": FileExistsError(errno.EEXIST, "injected: name taken", "x"),
        "fails": OSError(errno.EIO, "injected: rename reported failure", "x"),
        "before": KeyboardInterrupt(),
        "after": KeyboardInterrupt(),
    }[when]
    broken = {}  # name: lookups left to fail, None for all of them
    reused = []

    def write(path):
        if foreign is None:
            os.symlink(directory / "nowhere", path)
        else:
            with open(path, "xb") as file:
                file.write(foreign)
        reused.append(Path(path).name)

    def arm(src, dst):
        names = {"target": [dst], "source": [src], "both": [src, dst],
                 "target-once": [dst], None: []}[lookup]
        for name in names:
            broken[Path(name).name] = 1 if lookup == "target-once" else None

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        if len(calls) == at and side == "target":
            write(dst)
            arm(src, dst)
            raise raised
        result = original(src, dst, *args, **kwargs)
        if len(calls) == at:  # source
            write(src)
            arm(src, dst)
            raise raised
        return result

    def lstat(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and Path(path).parent == directory:
            name = Path(path).name
            if name in broken and broken[name] != 0:
                if broken[name]:
                    broken[name] -= 1
                raise OSError(errno.EIO, "injected lookup failure", path)
        return original_lstat(path, *args, **kwargs)

    patch.setattr(os, "rename", rename)
    patch.setattr(os, "lstat", lstat)
    return calls, raised, reused


def section_files(directory):
    """Every entry in the series folder: bytes, or the target of a link. The
    note of sections a reorder could not put back is left out: assert_noted
    checks it."""
    return {
        path.name: (
            ("link", os.readlink(path)) if path.is_symlink() else path.read_bytes()
        )
        for path in directory.iterdir()
        if path.name != UNRESOLVED_REORDER
    }


def assert_accounted(series, before, files_before, error, reused, directory):
    """Each section's file is back under its own name, or the error names it:
    where it is ("could not put back", with its section) or every place it may
    be ("could not check where"). The other writer's entry is untouched, and no
    file was written over. Returns the sections not back."""
    after = section_files(directory)
    # nothing written over: every entry is still somewhere, the other
    # writer's under the name it took
    assert sorted(map(repr, after.values())) == sorted(
        map(repr, list(files_before.values()) + [after[reused]])
    )
    assert series.sections == before["sections"]
    named = stranded(error)
    unsure = {
        int(found.group(1)): found.group(2).split(" or ")
        for found in re.finditer(
            r"could not check where the file of section (\d+) is: (.*)",
            error_notes(error),
        )
    }
    out = set()
    for snum, own in before["sections"].items():
        holds = [n for n, b in after.items() if b == before["files"][own]]
        assert len(holds) == 1
        if holds == [own]:
            assert snum not in named.values()
            continue
        out.add(snum)
        if snum in unsure:
            assert holds[0] in unsure[snum]
        else:
            assert named.get(holds[0]) == snum, (snum, holds, named)
    assert all(snum in out for snum in named.values())
    return out


def assert_put_back(path, series, d, before, error, reused, tmp_path):
    """Every section's file is back under its own name with its bytes, and the
    error has no note. The other writer's entry stays at the temporary name it
    took. A fresh open of the working folder finds every section as
    it was and places every z-trace on it. Trying again refuses, changing
    nothing, while that entry is there; once it is set aside, Reorder sections
    works."""
    directory = Path(series.hidden_dir)
    assert reused.endswith(".temp")
    assert not error_notes(error)
    expected = dict(before, temporary=[reused])
    assert state(series) == expected
    assert recovered_and_drawn(path, series, tmp_path) == expected
    files = section_files(directory)
    with pytest.raises(FileExistsError, match=rf"changed no files.*{re.escape(reused)}"):
        series.reorderSections(dict(d))
    assert section_files(directory) == files
    os.unlink(directory / reused)
    series.reorderSections(dict(d))
    assert_reordered(series, d, before)


REUSE_CASES = [
    (shape, at, side, when, lookup)
    for shape, d in MAPS.items()
    for at in (1, 2, len(d) + 1, 2 * len(d))  # first phase, second, last move
    for side, whens, lookups in (
        ("target", ("refused", "before"), (None, "target", "source", "both")),
        ("source", ("after", "fails"), (None, "target-once", "target", "source", "both")),
    )
    for when in whens
    for lookup in lookups
]


@pytest.mark.parametrize(
    "shape, at, side, when, lookup",
    REUSE_CASES,
    ids=[f"{s}-{a}-{side}-{w}-{u}" for s, a, side, w, u in REUSE_CASES],
)
def test_name_another_file_takes_is_never_mistaken_for_the_moved_file(
    opened, tmp_path, monkeypatch, sigint, shape, at, side, when, lookup
):
    """Another file takes the target of a rename just before it, or its source
    just after it: the undo tells it from the section file it moved, by its
    inode, size and modification time. It never takes the other file for the
    section, nor moves it; it puts back every section it can, and the error
    names where each other one is, by its section."""
    path, series = opened(shape)
    d = MAPS[shape]
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    foreign = foreign_section(directory, series.name)
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, at, side, when, foreign, lookup
        )
        with pytest.raises(type(raised)) as info:
            series.reorderSections(dict(d))
    assert info.value is raised
    reused = reused[0]
    src, dst = calls[at - 1]
    assert (directory / reused).read_bytes() == foreign
    out = assert_accounted(series, before, files_before, raised, reused, directory)
    own = {b: a for a, b in calls[:at - 1]}.get(src, src)
    snum = int(own.rsplit(".", 1)[1])
    notes = error_notes(raised)
    # the file moved on from its temporary name, which the other file took,
    # and a lookup now shows it at its new number: it goes straight back
    returned = (
        side == "source" and src.endswith(".temp") and dst != own
        and lookup in (None, "target-once")
    )
    if lookup == "both" or (side == "source" and lookup == "target"):
        # neither of the last move's names can be checked, or the file moved
        # to a target that cannot be: no lookup shows it is the section's
        # file, so it is not renamed back from there
        assert f"could not check where the file of section {snum} is: {src} or {dst}" in notes
    elif side == "source" and dst != own and not returned:
        # the file moved, and its old name is taken: it stays, named
        assert stranded(raised).get(dst) == snum
    if returned:
        assert out == set()
        assert_put_back(path, series, d, before, raised, reused, tmp_path)
    elif side == "target" and lookup != "both" and reused not in before["files"]:
        # the other file took no section's name: every section is back, and a
        # fresh open of the working folder finds each one as it was
        assert out == set() and not notes
        temporary = [reused] if reused.endswith(".temp") else []
        assert state(series) == dict(before, temporary=temporary)
        recovered = recovered_state(path, series, tmp_path)
        assert {n: recovered["images"][n] for n in before["images"]} == before["images"]
        assert {k: recovered["files"][k] for k in before["files"]} == before["files"]
        assert (recovered["ztraces"], recovered["current"]) == (
            before["ztraces"], before["current"]
        )
        # once the other file is gone, Reorder sections works
        (directory / reused).unlink()
        series.reorderSections(dict(d))
        assert_reordered(series, d, before)
    elif out:
        # what was not put back stays as it is: trying again changes nothing
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(d))
        assert section_files(directory)[reused] == foreign


@pytest.mark.parametrize(
    "side, at, when", [("source", 8, "after"), ("target", 6, "refused")]
)
def test_dangling_link_another_writer_leaves_is_left_alone(
    opened, tmp_path, monkeypatch, sigint, side, at, when
):
    """A dangling link that takes the source of the last move after it moved,
    or the target of a move before it, is not taken for the section file: it
    stays as it is, and every section is put back."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    try:
        os.symlink(directory / "nowhere", directory / "probe")
    except (OSError, NotImplementedError):
        pytest.skip("no symbolic links here")
    os.unlink(directory / "probe")
    before = state(series)
    files_before = section_files(directory)
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, at, side, when, None, None
        )
        with pytest.raises(type(raised)):
            series.reorderSections(dict(MAPS["gap"]))
    link = directory / reused[0]
    assert link.is_symlink() and not link.exists()
    assert os.readlink(link) == str(directory / "nowhere")
    out = assert_accounted(series, before, files_before, raised, reused[0], directory)
    if side == "target":
        assert out == set() and not error_notes(raised)
        assert state(series) == dict(before, temporary=[])  # the link is s.2
    else:
        # the link keeps section 4's file from s.3.temp: it goes straight
        # from s.3 to s.4, and section 3's then goes back under s.3
        assert calls[at - 1] == (f"{series.name}.3.temp", f"{series.name}.3")
        assert out == set()
        assert_put_back(path, series, MAPS["gap"], before, raised, reused[0], tmp_path)


@pytest.mark.parametrize("shape", MAPS)
def test_final_name_another_file_holds_stops_the_reorder_and_is_kept(opened, shape):
    """A file already has a final name no section is leaving: the move onto it
    is refused before the rename, every section is put back, and that file is
    kept."""
    path, series = opened(shape)
    directory = Path(series.hidden_dir)
    before = state(series)
    d = dict(MAPS[shape])
    final = max(*d, *d.values()) + 1  # no section has or gets this number
    d[max(d)] = final
    other = directory / f"{series.name}.{final}"
    other.write_bytes(b"another writer")
    with pytest.raises(FileExistsError, match="stopped"):
        series.reorderSections(d)
    assert state(series) == before and other.read_bytes() == b"another writer"


class _NoInode:
    """An lstat result from a file system without inode numbers."""

    def __init__(self, result):
        self.st_size, self.st_mtime_ns = result.st_size, result.st_mtime_ns
        self.st_dev, self.st_ino = result.st_dev, 0


def without_inodes(patch, directory):
    """Lookups in the series folder give no inode number, as on FAT."""
    lookup = os.lstat

    def lstat(path, *args, **kwargs):
        result = lookup(path, *args, **kwargs)
        if isinstance(path, (str, os.PathLike)) and Path(path).parent == directory:
            return _NoInode(result)
        return result

    patch.setattr(os, "lstat", lstat)


@pytest.mark.parametrize(
    "shape, at, when", CASES, ids=[f"{s}-{a}-{w}" for s, a, w in CASES]
)
def test_interrupted_reorder_without_inode_numbers_returns_only_what_needs_no_lookup(
    opened, tmp_path, monkeypatch, sigint, shape, at, when
):
    """On a file system with no inode numbers no lookup can show a file is the
    section's: another of the same size and time would look the same. Every
    move known to have finished is undone. An interrupt before a first-phase
    rename leaves the file under its own name, and every section is as it
    was, with no note. An interrupt just after a rename leaves the file at its
    target, and one before a second-phase rename leaves it at its temporary
    name: it stays there, never renamed on, the error names both names of the
    move for its section, and a Save is refused until it is back."""
    path, series = opened(shape)
    d = MAPS[shape]
    directory = Path(series.hidden_dir)
    before = state(series)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(patch, directory, at, when)
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(d))
    if when == "after" or at > len(d):
        assert_last_move_unsure(
            path, series, d, before, contents, info.value, calls, at, tmp_path,
            left="target" if when == "after" else "source", inodes=False,
        )
        return
    assert state(series) == before
    assert recovered_state(path, series, tmp_path) == before
    assert not error_notes(info.value)


COPY_CASES = [
    (at, side, inodes)
    for at in (2, 6)  # section 2's move to s.1.temp, or on from there to s.1
    for side in ("target", "source")
    for inodes in (True, False)
]


@pytest.mark.parametrize(
    "at, side, inodes",
    COPY_CASES,
    ids=[f"{a}-{s}-{'inodes' if i else 'no-inodes'}" for a, s, i in COPY_CASES],
)
def test_copy_of_the_section_file_under_a_name_of_its_move_is_not_taken_for_it(
    opened, tmp_path, monkeypatch, sigint, at, side, inodes
):
    """Another writer leaves a copy of a section file, with the same size and
    modification time, at the target of its move before the rename, or at the
    source after it. Its inode tells the copy from the file; without inode
    numbers it cannot be told, so neither is moved and the error names both.
    The copy is never moved, and every other section is put back."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    original = os.rename
    calls = []
    raised = (
        FileExistsError(errno.EEXIST, "injected: name taken")
        if side == "target" else KeyboardInterrupt()
    )

    def rename(src, dst, *args, **kwargs):
        calls.append((Path(src).name, Path(dst).name))
        if len(calls) == at and side == "target":
            shutil.copy2(src, dst)
            raise raised
        result = original(src, dst, *args, **kwargs)
        if len(calls) == at:
            shutil.copy2(dst, src)
            raise raised
        return result

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", rename)
        if not inodes:
            without_inodes(patch, directory)
        with pytest.raises(type(raised)) as info:
            series.reorderSections(dict(MAPS["gap"]))
    assert info.value is raised
    src, dst = calls[at - 1]
    own = f"{series.name}.2"
    copy = dst if side == "target" else src
    # where the section file is: back under its own name when its inode shows
    # it never moved, or shows it at s.1 after the copy took s.1.temp (it goes
    # straight back from there); else where the rename left it
    if inodes and (side == "target" or src.endswith(".temp")):
        where = own
    else:
        where = src if side == "target" else dst
    notes = error_notes(raised)
    after = section_files(directory)
    assert after[copy] == after[where] == before["files"][own]
    # the copy has the file's size and modification time (shutil.copy2 keeps
    # them), which is what makes it look like the file without inode numbers
    copied, kept = os.lstat(directory / copy), os.lstat(directory / where)
    assert (copied.st_size, copied.st_mtime_ns) == (kept.st_size, kept.st_mtime_ns)
    assert copied.st_ino != kept.st_ino
    if not inodes:
        assert notes == f"Reorder sections could not check where the file of section 2 is: {src} or {dst}"
    elif where == own:
        # the copy stays where it is
        assert not notes
    else:
        assert notes == f"Reorder sections could not put these section files back: {dst} (section 2)"
    # every other section is back
    for n, name in before["sections"].items():
        if n != 2:
            assert after[name] == files_before[name]
    if side == "source" and where == own:
        assert_put_back(path, series, MAPS["gap"], before, raised, copy, tmp_path)


BACK_CASES = [
    (shape, at, when, lookup)
    for shape, d in MAPS.items()
    for at in range(len(d) + 1, 2 * len(d) + 1)  # every move of the second phase
    for when in ("after", "fails")
    for lookup in (None, "target-once")
]


@pytest.mark.parametrize(
    "shape, at, when, lookup",
    BACK_CASES,
    ids=[f"{s}-{a}-{w}-{u}" for s, a, w, u in BACK_CASES],
)
def test_file_another_file_keeps_from_its_temporary_name_goes_straight_back(
    opened, tmp_path, monkeypatch, sigint, shape, at, when, lookup
):
    """A section file moves on from its temporary name to its new number, and
    another file takes the temporary name at once: the undo cannot move the
    file back through it. A lookup shows the file itself at its new number (a
    lookup that failed once before proves nothing, and is asked again), so it
    goes straight back to its own name, and that frees the name another
    section's file goes back to. Every section is back, with no note."""
    path, series = opened(shape)
    d = MAPS[shape]
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    foreign = foreign_section(directory, series.name)
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, at, "source", when, foreign, lookup
        )
        with pytest.raises(type(raised)) as info:
            series.reorderSections(dict(d))
    assert info.value is raised
    assert reused == [calls[at - 1][0]]
    assert section_files(directory) == dict(files_before, **{reused[0]: foreign})
    assert_put_back(path, series, d, before, raised, reused[0], tmp_path)


@pytest.mark.parametrize("lookup", [None, "target-once"])
def test_insert_frees_the_next_sections_name_before_putting_its_file_back(
    opened, tmp_path, monkeypatch, lookup
):
    """Inserting at 0 shifts every section up one number. After section 1
    moves to s.2, another writer takes s.2.temp. Section 0 still holds s.1.
    Undo must free s.1, move section 1 back, then put section 2 at s.2."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    foreign = foreign_section(directory, series.name)
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, 8, "source", "after", foreign, lookup
        )
        with pytest.raises(KeyboardInterrupt) as info:
            series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
    assert info.value is raised
    assert calls[7] == ("s.2.temp", "s.2")
    assert reused == ["s.2.temp"]
    assert section_files(directory) == {**files, "s.2.temp": foreign}
    assert not error_notes(raised)
    expected = dict(before, temporary=reused)
    assert state(series) == expected
    assert recovered_and_drawn(path, series, tmp_path) == expected


def reuse_names(patch, directory, ats, fail_next_lookup=None):
    """Other files take the names several renames in the series folder leave.

    Just after each of the renames numbered in ats, another file, with bytes of
    its own, takes the source name that rename left; after the last of them,
    Ctrl+C. With fail_next_lookup, the first lookup (os.lstat) of that name
    after the interrupt fails with EIO, and the ones after it work.
    Returns (renames, raised, {reused name: its bytes}).
    """
    original, original_lstat = os.rename, os.lstat
    calls, reused, armed = [], {}, []
    raised = KeyboardInterrupt()

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        result = original(src, dst, *args, **kwargs)
        if len(calls) in ats:
            data = b"another writer at rename %d" % len(calls)
            with open(src, "xb") as file:
                file.write(data)
            reused[Path(src).name] = data
            if len(calls) == max(ats):
                if fail_next_lookup:
                    armed.append(directory / fail_next_lookup)
                raise raised
        return result

    def lstat(path, *args, **kwargs):
        if armed and isinstance(path, (str, os.PathLike)) and Path(path) == armed[0]:
            armed.clear()
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original_lstat(path, *args, **kwargs)

    patch.setattr(os, "rename", rename)
    patch.setattr(os, "lstat", lstat)
    return calls, raised, reused


def record_returns(patch):
    """Each straight return to its own name the undo tries, in order:
    (the name the file has, its own name, whether it was renamed)."""
    module = importlib.import_module("PyReconstruct.modules.datatypes.series")
    original = module._return
    tries = []

    def spy(before, name, own):
        renamed = original(before, name, own)
        tries.append((Path(name).name, Path(own).name, renamed))
        return renamed

    patch.setattr(module, "_return", spy)
    return tries


def interrupt_with_names_taken(series, operation, ats, fail_next_lookup=None):
    """Insert section at the index operation gives, or Reorder sections with
    the map it gives, while other files take the names the renames ats leave,
    then Ctrl+C. Returns (renames, raised, {reused name: its bytes}, the
    returns the undo tried)."""
    directory = Path(series.hidden_dir)
    with pytest.MonkeyPatch.context() as patch:
        calls, raised, reused = reuse_names(patch, directory, ats, fail_next_lookup)
        tries = record_returns(patch)
        with pytest.raises(KeyboardInterrupt) as info:
            if isinstance(operation, int):
                series.insertSection(operation, "new.tif", 0.001, 0.05, save=False)
            else:
                series.reorderSections(dict(operation))
    assert info.value is raised
    # every reused name is a temporary name a second-phase move left
    assert [calls[at - 1][0] for at in ats] == list(reused)
    assert all(name.endswith(".temp") for name in reused)
    return calls, raised, reused, tries


# Insert section at each index of five sections (renames 7 to 12 are the
# second phase, temporary name to new number); two other files take the
# temporary names two of those moves leave, and Ctrl+C comes at the later.
# Inserting at 4 with renames 11 and 12 is the one case of the 90 left out here:
# those two files hold each other's numbers (test_files_that_hold_each_...).
SWAP = (4, 11, 12)
TWO_NAMES = [
    (index, a, b)
    for index in range(6)
    for a in range(7, 13)
    for b in range(a + 1, 13)
    if (index, a, b) != SWAP
]


@pytest.mark.parametrize(
    "index, a, b", TWO_NAMES, ids=[f"at{i}-{a}-{b}" for i, a, b in TWO_NAMES]
)
def test_insert_with_two_temporary_names_taken_puts_every_file_back(
    opened, tmp_path, index, a, b
):
    """Each file that cannot go back through its temporary name goes straight
    back to its own number. When one of them holds the number another needs
    (moves next to each other), the one that holds it goes back first and
    frees it. Each return is tried once and works. Every section file is back
    with its bytes, both other files keep theirs at the names they took,
    nothing else is in the folder, no note, and a fresh open finds every
    section and places every z-trace."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    _, raised, reused, tries = interrupt_with_names_taken(series, index, (a, b))
    assert section_files(directory) == {**files, **reused}
    assert not error_notes(raised)
    expected = dict(before, temporary=sorted(reused))
    assert state(series) == expected
    assert recovered_and_drawn(path, series, tmp_path) == expected
    # each return tried at most once, and only when it can work
    assert all(renamed for _, _, renamed in tries)
    assert len({name for name, _, _ in tries}) == len(tries)


@pytest.mark.parametrize(
    "index, ats, order",
    [
        (3, (10, 11), [("s.4", "s.3"), ("s.5", "s.4")]),
        (0, (8, 9, 10), [("s.2", "s.1"), ("s.3", "s.2"), ("s.4", "s.3")]),
        (
            0,
            (8, 9, 10, 11, 12),
            [("s.2", "s.1"), ("s.3", "s.2"), ("s.4", "s.3"), ("s.5", "s.4"), ("s.0", "s.5")],
        ),
    ],
    ids=["two", "three", "five-with-the-new-section"],
)
def test_insert_puts_back_a_chain_of_files_each_freeing_the_next_number(
    opened, tmp_path, index, ats, order
):
    """Inserting shifts sections up one number. Other files take the temporary
    names of next-to-each-other moves, so each kept-out file sits on the
    number the next one needs: section 3 on s.4, which section 4 needs, and so
    on, and with all five the new section on s.0, which section 0 needs. They
    go back in that order, each tried once, every file is back and no note.
    Inserting again refuses while the other files are there and changes
    nothing; with them set aside, the insert works, and the series saves and
    reopens with every image, z-trace point and the current section under the
    new numbers."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    _, raised, reused, tries = interrupt_with_names_taken(series, index, ats)
    assert section_files(directory) == {**files, **reused}
    assert not error_notes(raised)
    expected = dict(before, temporary=sorted(reused))
    assert state(series) == expected
    assert recovered_and_drawn(path, series, tmp_path) == expected
    assert tries == [(name, own, True) for name, own in order]
    with pytest.raises(FileExistsError, match="changed no files"):
        series.insertSection(index, "new.tif", 0.001, 0.05)
    assert section_files(directory) == {**files, **reused}
    aside = tmp_path / "aside"
    aside.mkdir()
    for name in reused:
        (directory / name).rename(aside / name)
    mapping = series.insertSection(index, "new.tif", 0.001, 0.05)
    assert mapping == {n: n + (n >= index) for n in range(5)}
    series.saveJser()
    series.close()
    reopened = reopen(path)
    try:
        saved = state(reopened)
        assert saved["images"] == {
            index: "new.tif",
            **{mapping[n]: image for n, image in before["images"].items()},
        }
        assert saved["current"] == mapping[before["current"]]
        assert saved["ztraces"] == {
            name: [(x, y, mapping[n]) for x, y, n in points]
            for name, points in before["ztraces"].items()
        }
    finally:
        reopened.close()
    assert {name: (aside / name).read_bytes() for name in reused} == reused


@pytest.mark.parametrize(
    "operation, ats, kept",
    [
        (4, (11, 12), {"s.5": 4, "s.4": 5}),
        (MAPS["cycle"], (9, 10), {"s.4": 3, "s.3": 4}),
        (MAPS["cycle"], (6, 7, 8), {"s.2": 0, "s.0": 1, "s.1": 2}),
    ],
    ids=["insert-at-4-two", "reorder-two", "reorder-three"],
)
def test_files_that_hold_each_others_numbers_stay_named_and_nothing_is_written_over(
    opened, operation, ats, kept
):
    """Other files take the temporary names of moves whose sections trade
    numbers: Insert at 4 sends section 4 to s.5 and the new section 5 to s.4;
    the "cycle" map swaps sections 3 and 4 and sends 0, 1 and 2 round a cycle.
    Each kept-out file sits on the number another one needs, and every
    temporary name of theirs is taken, so no name the undo may use is free for
    any of them. None is tried; they stay where they are and the note names
    each with its section. Every other section is back, the other files keep
    their bytes and nothing is written over. Trying again refuses and changes
    nothing."""
    _, series = opened("cycle")
    directory = Path(series.hidden_dir)
    files = section_files(directory)
    _, raised, reused, tries = interrupt_with_names_taken(series, operation, ats)
    assert stranded(raised) == kept
    assert "could not check" not in error_notes(raised)
    after = section_files(directory)
    own = {n: f"s.{n}" for n in range(5)}
    # section files on the numbers they moved to; the new section's (5) is
    # left by Insert, which removes it only from its own name
    placed = {name: files[own[snum]] for name, snum in kept.items() if snum in own}
    new = [name for name, snum in kept.items() if snum not in own]
    for name in new:
        assert json.loads(after[name])["src"] == "new.tif"
    back = {name: data for name, data in files.items() if name not in kept}
    assert after == {**back, **placed, **{name: after[name] for name in new}, **reused}
    assert series.sections == own
    with pytest.raises(OSError, match="changed no files"):
        if isinstance(operation, int):
            series.insertSection(operation, "new.tif", 0.001, 0.05)
        else:
            series.reorderSections(dict(operation))
    assert section_files(directory) == after
    assert tries == []


def test_kept_out_file_whose_own_number_could_not_be_checked_is_not_tried_again(
    opened,
):
    """Inserting at 0, other files take s.2.temp (section 1's) and s.4.temp
    (section 3's), and the first lookup of s.3 after Ctrl+C fails. Section 1
    goes straight back. Section 3's return is tried once: the failed lookup
    proves nothing about s.3, so its file stays at s.4, named, and is not tried
    again after section 1's return; section 4's file then cannot go back to s.4
    and stays at s.5.temp, named. Nothing is written over."""
    _, series = opened("cycle")
    directory = Path(series.hidden_dir)
    files = section_files(directory)
    _, raised, reused, tries = interrupt_with_names_taken(series, 0, (8, 10), "s.3")
    assert list(reused) == ["s.2.temp", "s.4.temp"]
    assert stranded(raised) == {"s.4": 3, "s.5.temp": 4}
    assert "could not check" not in error_notes(raised)
    assert section_files(directory) == {
        **{name: data for name, data in files.items() if name not in ("s.3", "s.4")},
        "s.4": files["s.3"],
        "s.5.temp": files["s.4"],
        **reused,
    }
    assert sorted(tries) == [("s.2", "s.1", True), ("s.4", "s.3", False)]


def undo_reports_an_error(patch, directory, forward, undo, when, then=None, first="fails"):
    """forward and undo each pick one rename in the series folder, by its
    number (counted from 1) or its (source, target) names. The forward one
    fails before it moves anything (first="fails", OSError) or is interrupted
    just after it moves its file (first="interrupted", Ctrl+C). The undo one,
    made after it, raises OSError before it moves anything (when="before") or
    after it has moved the file (when="after"): some file systems report an
    error for a rename they made. then(directory), if given, runs just before
    that error. Returns (renames, the first error)."""
    original = os.rename
    calls, started, settled = [], [], []
    raised = (
        OSError(errno.EIO, "injected rename failure")
        if first == "fails" else KeyboardInterrupt()
    )

    def picks(choice, pair):
        return len(calls) == choice if isinstance(choice, int) else pair == choice

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        pair = (Path(src).name, Path(dst).name)
        calls.append(pair)
        if not started and picks(forward, pair):
            started.append(len(calls))
            if first == "interrupted":
                original(src, dst, *args, **kwargs)
            raise raised
        if started and not settled and picks(undo, pair):
            settled.append(len(calls))
            if when == "after":
                original(src, dst, *args, **kwargs)
            if then:
                then(directory)
            raise OSError(errno.EIO, "injected undo failure", src)
        return original(src, dst, *args, **kwargs)

    patch.setattr(os, "rename", rename)
    return calls, raised


UNDO_CASES = [
    (shape, at, first, undo, when)
    for shape, d in MAPS.items()
    for at in (2, len(d) + 1, 2 * len(d))  # first phase, second, last move
    for first in ("fails", "interrupted")
    for undo in range(1, at + (first == "interrupted"))  # every undo made
    for when in ("before", "after")
]


@pytest.mark.parametrize(
    "shape, at, first, undo, when",
    UNDO_CASES,
    ids=[f"{s}-{a}-{f}-undo{u}-{w}" for s, a, f, u, w in UNDO_CASES],
)
def test_undo_that_reports_an_error_goes_by_where_a_lookup_shows_its_file(
    opened, tmp_path, monkeypatch, shape, at, first, undo, when
):
    """A move fails or is interrupted, and one of the renames that undo the
    moves made then raises OSError, before it moves its file or after. A
    lookup shows which. A file that moved goes on back to its own name: every
    section is back, each move made is undone once, no note, and Reorder
    sections works when tried again. A file that did not move stays, named with
    its section; so does the file of the section whose own number it holds, at
    its temporary name. The bytes of each section are where the note says and
    nothing else is in the folder. The error raised is the first one, and
    trying again refuses and changes nothing."""
    path, series = opened(shape)
    d = MAPS[shape]
    name = series.name
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    with monkeypatch.context() as patch:
        calls, raised = undo_reports_an_error(
            patch, directory, at, at + undo, when, first=first
        )
        with pytest.raises(type(raised)) as info:
            series.reorderSections(dict(d))
    assert info.value is raised
    own = {n: f"{name}.{n}" for n in d}
    left, target = calls[at + undo - 1]  # the undo, from left back to target
    snum = next(n for n in d if left in (f"{name}.{d[n]}.temp", f"{name}.{d[n]}"))
    assert target in (own[snum], f"{name}.{d[snum]}.temp")
    kept = {}
    if when == "before":
        if left != own[snum]:
            kept[left] = snum
        holder = next((n for n in d if own[n] == left and n != snum), None)
        if holder is not None:
            kept[f"{name}.{d[holder]}.temp"] = holder
    assert stranded(raised) == kept
    assert "could not check" not in error_notes(raised)
    expected = {
        **{entry: data for entry, data in files.items() if entry not in own.values()},
        **{own[n]: files[own[n]] for n in d if n not in kept.values()},
        **{where: files[own[n]] for where, n in kept.items()},
    }
    assert section_files(directory) == expected
    assert series.sections == before["sections"]
    if kept:
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(d))
        assert section_files(directory) == expected
        return
    if when == "after":
        made = at if first == "interrupted" else at - 1
        assert len(calls) == at + made
    assert not error_notes(raised)
    assert state(series) == before
    assert recovered_state(path, series, tmp_path) == before
    series.reorderSections(dict(d))
    assert_reordered(series, d, before)


def test_undo_that_moves_the_file_then_reports_an_error_puts_section_3_back(
    opened, tmp_path, monkeypatch
):
    """Close the gap left by section 1. Section 4's move on from s.3.temp to
    s.3 fails before it moves anything. Undoing section 3's move, from s.2 back
    to s.2.temp, moves the file and then reports an error. Section 3's file
    then goes on back to s.3: the error raised is the first one, with no note;
    s.2 still holds section 2; a fresh open of the working folder finds
    sections 0, 2, 3 and 4 and places every z-trace; and Reorder sections then
    works, saves and reopens. (The undo took its error for the file not having
    moved: section 3's file stayed at s.2.temp, the note named s.2, which holds
    section 2, and recovery found 0, 2 and 4.)"""
    path, series = opened("gap")
    d = MAPS["gap"]
    directory = Path(series.hidden_dir)
    before = state(series)
    wanted = (directory / "s.3").read_bytes()
    with monkeypatch.context() as patch:
        calls, first = undo_reports_an_error(
            patch, directory, ("s.3.temp", "s.3"), ("s.2", "s.2.temp"), "after"
        )
        with pytest.raises(OSError) as caught:
            series.reorderSections(dict(d))
    assert caught.value is first
    assert not error_notes(first)
    assert [f.name for f in directory.iterdir() if f.read_bytes() == wanted] == ["s.3"]
    assert series.loadSection(2).src == before["images"][2]
    assert state(series) == before
    assert sorted(recovered_and_drawn(path, series, tmp_path)["sections"]) == [0, 2, 3, 4]
    series.reorderSections(dict(d))
    assert_reordered(series, d, before)
    series.saveJser()
    series.close()
    reopened = reopen(path)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == {
            d[n]: src for n, src in before["images"].items()
        }
        assert reopened.current_section == d[before["current"]]
    finally:
        reopened.close()


def unreadable_after(patch, names):
    """From the call on, every lookup (os.lstat) of these names in the series
    folder fails with EIO. Returns the call, which takes the folder."""
    lookup = os.lstat
    broken = []

    def lstat(path, *args, **kwargs):
        if (
            isinstance(path, (str, os.PathLike))
            and broken and Path(path) in broken
        ):
            raise OSError(errno.EIO, "injected lookup failure", path)
        return lookup(path, *args, **kwargs)

    patch.setattr(os, "lstat", lstat)
    return lambda directory: broken.extend(directory / name for name in names)


def replaced_by_a_copy(name, made):
    """Another writer moves the file at this name aside and puts a copy of it
    there, with the same size and modification time but its own inode. The
    copy's inode goes in made."""

    def replace(directory):
        os.replace(directory / name, directory / "moved-by-another-writer")
        shutil.copy2(directory / "moved-by-another-writer", directory / name)
        made.append(os.lstat(directory / name).st_ino)

    return replace


def another_file_at(name, data):
    """Another writer puts a file with these bytes at this name."""

    def write(directory):
        (directory / name).write_bytes(data)
    return write


def linked(name, to):
    """The file at name gets a second name, to (a hard link)."""
    return lambda directory: os.link(directory / name, directory / to)


GAP_UNDO = ("no-inodes", "copy", "unreadable-to", "unreadable-from", "both-names", "occupant", "own-taken")


@pytest.mark.parametrize("case", GAP_UNDO)
def test_undo_that_reports_an_error_moves_on_only_from_where_a_lookup_shows_the_file(
    opened, monkeypatch, case
):
    """As in test_undo_that_moves_the_file_then_reports_an_error_puts_section_3_back,
    the undo moves section 3's file from s.2 to s.2.temp and reports an error,
    and then:

    no-inodes: lookups give no inode numbers, so none can show the file.
    copy: another writer moves the file aside and leaves a copy at s.2.temp.
    unreadable-to: lookups of s.2.temp fail.
    both-names: the file is also at s.2 (a hard link).
    In these four the file only may be at s.2.temp: nothing moves it, and the
    note says it is at s.2 or s.2.temp. (With both names, section 2's file
    stays at s.1.temp, named, as s.2 is taken. With no inode numbers, section
    4's file, whose move from s.3.temp to s.3 failed, stays at s.3.temp too:
    no lookup shows what s.3.temp holds is that file, and the note names both
    names.)

    unreadable-from: lookups of s.2 fail.
    occupant: another file takes s.2.
    own-taken: another file takes s.3.
    In these three a lookup shows the file at s.2.temp. It goes on to s.3,
    unless another file has s.3, when it stays at s.2.temp, named. Section 2's
    file stays at s.1.temp, named, when s.2 cannot be checked or is taken.

    The error raised is the first one, no file is written over or moved but
    as said, and trying again refuses and changes nothing."""
    _, series = opened("gap")
    directory = Path(series.hidden_dir)
    files = section_files(directory)
    foreign = foreign_section(directory, series.name)
    copies = []
    if case == "both-names":
        try:
            os.link(directory / "s.0", directory / "probe")
        except (OSError, NotImplementedError):
            pytest.skip("no hard links here")
        os.unlink(directory / "probe")
    with monkeypatch.context() as patch:
        then = {
            "copy": lambda: replaced_by_a_copy("s.2.temp", copies),
            "unreadable-to": lambda: unreadable_after(patch, ["s.2.temp"]),
            "unreadable-from": lambda: unreadable_after(patch, ["s.2"]),
            "both-names": lambda: linked("s.2.temp", "s.2"),
            "occupant": lambda: another_file_at("s.2", foreign),
            "own-taken": lambda: another_file_at("s.3", foreign),
        }.get(case, lambda: None)()
        calls, first = undo_reports_an_error(
            patch, directory, ("s.3.temp", "s.3"), ("s.2", "s.2.temp"), "after", then
        )
        if case == "no-inodes":
            without_inodes(patch, directory)
        with pytest.raises(OSError) as caught:
            series.reorderSections(dict(MAPS["gap"]))
    assert caught.value is first
    unsure = "Reorder sections could not check where the file of section 3 is: s.2 or s.2.temp"
    section_2_out = "Reorder sections could not put these section files back: s.1.temp (section 2)"
    other = {
        entry: data for entry, data in files.items()
        if entry not in ("s.0", "s.2", "s.3", "s.4")
    }
    rest = {**other, **{n: files[n] for n in ("s.0", "s.2", "s.4")}}
    expected = {
        "no-inodes": (
            [unsure, "Reorder sections could not check where the file of section 4 is: s.3.temp or s.3"],
            {**other, "s.0": files["s.0"], "s.2": files["s.2"], "s.2.temp": files["s.3"],
             "s.3.temp": files["s.4"]},
        ),
        "copy": ([unsure], {
            **rest, "s.2.temp": files["s.3"], "moved-by-another-writer": files["s.3"],
        }),
        "unreadable-to": ([unsure], {**rest, "s.2.temp": files["s.3"]}),
        "both-names": ([section_2_out, unsure], {
            **other, "s.0": files["s.0"], "s.4": files["s.4"], "s.1.temp": files["s.2"],
            "s.2": files["s.3"], "s.2.temp": files["s.3"],
        }),
        "unreadable-from": ([section_2_out], {
            **other, "s.0": files["s.0"], "s.3": files["s.3"], "s.4": files["s.4"],
            "s.1.temp": files["s.2"],
        }),
        "occupant": ([section_2_out], {
            **other, "s.0": files["s.0"], "s.3": files["s.3"], "s.4": files["s.4"],
            "s.1.temp": files["s.2"], "s.2": foreign,
        }),
        "own-taken": (
            ["Reorder sections could not put these section files back: s.2.temp (section 3)"],
            {**rest, "s.2.temp": files["s.3"], "s.3": foreign},
        ),
    }[case]
    assert (getattr(first, "__notes__", []), section_files(directory)) == expected
    if case == "copy":
        assert os.lstat(directory / "s.2.temp").st_ino == copies[0]
    if case == "both-names":
        assert os.lstat(directory / "s.2").st_ino == os.lstat(directory / "s.2.temp").st_ino
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(MAPS["gap"]))
    assert section_files(directory) == expected[1]


def misses_one_lookup(patch, name, then=None):
    """From the call on, the next lookup (os.lstat) of this name in the series
    folder fails with EIO, once, and then(directory), if given, runs as it
    fails: another writer acting between that lookup and the next. Every other
    lookup works. Returns the call, which takes the folder, and the names in
    the folder looked up from the call on, in order."""
    lookup = os.lstat
    folder, seen, busy = [], [], []

    def lstat(path, *args, **kwargs):
        if (
            folder and not busy and isinstance(path, (str, os.PathLike))
            and Path(path).parent == folder[0]
        ):
            seen.append(Path(path).name)
            if Path(path).name == name and seen.count(name) == 1:
                if then:
                    busy.append(True)
                    try:
                        then(folder[0])
                    finally:
                        busy.clear()
                raise OSError(errno.EIO, "injected lookup failure", path)
        return lookup(path, *args, **kwargs)

    patch.setattr(os, "lstat", lstat)
    return folder.append, seen


def moved_aside(name, data=None):
    """Another writer moves the file at this name aside and, with data, puts a
    file with these bytes there."""

    def move(directory):
        os.replace(directory / name, directory / "moved-by-another-writer")
        if data is not None:
            (directory / name).write_bytes(data)

    return move


# One lookup fails, once, and the next shows: moved, the file itself at the
# name the rename gave it; other, another file there, which another writer put
# there after moving the file aside; absent, nothing, as another writer moved
# the file aside; copy, a copy of the file, the same size and time, with its own
# inode. stayed: the rename raised before it moved anything, the lookup that
# fails is of the name the file has, and the next shows the file itself there.
ONE_MISS = ("moved", "other", "absent", "copy", "stayed")


def after_one_miss(case, name, foreign, copies):
    return {
        "other": moved_aside(name, foreign),
        "absent": moved_aside(name),
        "copy": replaced_by_a_copy(name, copies),
    }.get(case)


@pytest.mark.parametrize("case", ONE_MISS)
def test_undo_that_reports_an_error_goes_by_a_lookup_after_one_that_fails(
    opened, tmp_path, monkeypatch, case
):
    """As in test_undo_that_moves_the_file_then_reports_an_error_puts_section_3_back,
    the undo of section 3's move, from s.2 back to s.2.temp, reports an error.
    The first lookup after that of s.2.temp (of s.2 if stayed) fails, once,
    and the next one shows (see ONE_MISS):

    moved: section 3's file goes on back to s.3, as when no lookup fails: no
    note, every section back, a fresh open of the working folder finds every
    section with its image and places every z-trace, and Reorder sections then
    works.
    other, absent, copy: no lookup shows the file. Nothing moves the other
    file or the copy, and the note says section 3's file is at s.2 or s.2.temp.
    stayed: section 3's file stays at s.2, named, and section 2's at s.1.temp,
    as s.2 is taken.
    In these four, trying again refuses and changes nothing.

    The error raised is the first one. After the undo's error the two names
    are looked up in turn, s.2 first, and then once more, from the first name
    again; the name whose lookup failed is looked up no further but, if stayed,
    once to find s.2 taken before section 2's file would go back to it."""
    path, series = opened("gap")
    d = MAPS["gap"]
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    foreign = foreign_section(directory, series.name)
    copies = []
    missed = "s.2" if case == "stayed" else "s.2.temp"
    with monkeypatch.context() as patch:
        arm, seen = misses_one_lookup(
            patch, missed, after_one_miss(case, missed, foreign, copies)
        )
        _, first = undo_reports_an_error(
            patch, directory, ("s.3.temp", "s.3"), ("s.2", "s.2.temp"),
            "before" if case == "stayed" else "after", arm,
        )
        with pytest.raises(OSError) as caught:
            series.reorderSections(dict(d))
    assert caught.value is first
    looked = 3 if case == "stayed" else 4  # the second pass stops at the file
    assert seen[:looked] == ["s.2", "s.2.temp", "s.2", "s.2.temp"][:looked]
    assert seen.count(missed) == (3 if case == "stayed" else 2)
    if case == "moved":
        assert not error_notes(first)
        assert section_files(directory) == files
        assert state(series) == before
        assert recovered_and_drawn(path, series, tmp_path) == before
        series.reorderSections(dict(d))
        assert_reordered(series, d, before)
        return
    other = {
        entry: data for entry, data in files.items()
        if entry not in ("s.0", "s.2", "s.3", "s.4")
    }
    rest = {**other, **{n: files[n] for n in ("s.0", "s.2", "s.4")}}
    aside = {"moved-by-another-writer": files["s.3"]}
    unsure = ["Reorder sections could not check where the file of section 3 is: s.2 or s.2.temp"]
    notes, expected = {
        "other": (unsure, {**rest, **aside, "s.2.temp": foreign}),
        "absent": (unsure, {**rest, **aside}),
        "copy": (unsure, {**rest, **aside, "s.2.temp": files["s.3"]}),
        "stayed": (
            ["Reorder sections could not put these section files back: "
             "s.1.temp (section 2), s.2 (section 3)"],
            {
                **other, "s.0": files["s.0"], "s.4": files["s.4"],
                "s.1.temp": files["s.2"], "s.2": files["s.3"],
            },
        ),
    }[case]
    assert (getattr(first, "__notes__", []), section_files(directory)) == (notes, expected)
    if case == "copy":
        assert os.lstat(directory / "s.2.temp").st_ino == copies[0]
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(d))
    assert section_files(directory) == expected


def return_reports_an_error(series, index, ats, pair, when, then=None):
    """As interrupt_with_names_taken, inserting at index; then the straight
    return named by pair (source, target) raises OSError, before it moves the
    file (when="before") or after (when="after"), and then(directory), if
    given, runs just before that error. Returns (renames, raised, {reused name:
    its bytes}, the returns the undo tried)."""
    directory = Path(series.hidden_dir)
    with pytest.MonkeyPatch.context() as patch:
        calls, raised, reused = reuse_names(patch, directory, ats)
        inner = os.rename
        failed = []

        def rename(src, dst, *args, **kwargs):
            if (Path(src).name, Path(dst).name) == pair and not failed:
                failed.append(pair)
                if when == "after":
                    inner(src, dst, *args, **kwargs)
                if then:
                    then(directory)
                raise OSError(errno.EIO, "injected return failure", src)
            return inner(src, dst, *args, **kwargs)

        patch.setattr(os, "rename", rename)
        tries = record_returns(patch)
        with pytest.raises(KeyboardInterrupt) as info:
            series.insertSection(index, "new.tif", 0.001, 0.05, save=False)
    assert info.value is raised
    assert failed == [pair]
    return calls, raised, reused, tries


DIRECT_CASES = ("before", "after", "occupant", "unreadable", "copy")


@pytest.mark.parametrize("case", DIRECT_CASES)
def test_straight_return_that_reports_an_error_frees_its_name_only_if_a_lookup_shows_it(
    opened, tmp_path, case
):
    """Insert at 3 shifts sections 3 and 4 up. Other files take s.4.temp and
    s.5.temp just after section 3's and section 4's files move on to s.4 and
    s.5, then Ctrl+C. Section 3's file goes straight back from s.4 to s.3,
    which frees s.4 for section 4's file. That return raises OSError:

    before: it moved nothing. Section 3's file stays at s.4, section 4's is not
    tried and stays at s.5, and the new section's stays at s.3.temp; the note
    names each with its section.
    after: it moved the file. A lookup shows it at s.3, so s.4 is free, section
    4's file goes back, and so does the new section's: every file is back, no
    note, and a fresh open finds every section and places every z-trace.
    occupant: it moved the file, and another file takes s.4 at once. Section
    4's file is tried, finds s.4 taken, and stays at s.5, named.
    unreadable: it moved the file, and lookups of s.3 fail. copy: it moved the
    file, and another writer moves it aside and leaves a copy at s.3. In both
    the file only may be at s.3: s.4 is not taken to be free, section 4's file
    is not tried, and the note says section 3's file is at s.4 or s.3.

    Each return is tried once. The other files keep their bytes, nothing is
    written over, and trying again refuses and changes nothing."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    foreign = foreign_section(directory, series.name)
    copies = []
    with pytest.MonkeyPatch.context() as patch:
        then = {
            "occupant": lambda: another_file_at("s.4", foreign),
            "unreadable": lambda: unreadable_after(patch, ["s.3"]),
            "copy": lambda: replaced_by_a_copy("s.3", copies),
        }.get(case, lambda: None)()
        _, raised, reused, tries = return_reports_an_error(
            series, 3, (10, 11), ("s.4", "s.3"), "before" if case == "before" else "after", then
        )
    if case == "after":
        assert tries == [("s.4", "s.3", True), ("s.5", "s.4", True)]
        assert not error_notes(raised)
        assert section_files(directory) == {**files, **reused}
        expected = dict(before, temporary=sorted(reused))
        assert state(series) == expected
        assert recovered_and_drawn(path, series, tmp_path) == expected
        return
    after = section_files(directory)
    assert json.loads(after["s.3.temp"])["src"] == "new.tif"
    unsure = "Reorder sections could not check where the file of section 3 is: s.4 or s.3"
    notes, tried, placed = {
        "before": (
            ["Reorder sections could not put these section files back: "
             "s.3.temp (section 5), s.4 (section 3), s.5 (section 4)"],
            [("s.4", "s.3", False)],
            {"s.4": files["s.3"]},
        ),
        "occupant": (
            ["Reorder sections could not put these section files back: "
             "s.3.temp (section 5), s.5 (section 4)"],
            [("s.4", "s.3", True), ("s.5", "s.4", False)],
            {"s.3": files["s.3"], "s.4": foreign},
        ),
        "unreadable": (
            ["Reorder sections could not put these section files back: "
             "s.3.temp (section 5), s.5 (section 4)", unsure],
            [("s.4", "s.3", None)],
            {"s.3": files["s.3"]},
        ),
        "copy": (
            ["Reorder sections could not put these section files back: "
             "s.3.temp (section 5), s.5 (section 4)", unsure],
            [("s.4", "s.3", None)],
            {"s.3": files["s.3"], "moved-by-another-writer": files["s.3"]},
        ),
    }[case]
    assert getattr(raised, "__notes__", []) == notes
    assert tries == tried
    kept = {name: data for name, data in files.items() if name not in ("s.3", "s.4")}
    assert after == {
        **kept, **placed, "s.5": files["s.4"], "s.3.temp": after["s.3.temp"], **reused,
    }
    if case == "copy":
        assert os.lstat(directory / "s.3").st_ino == copies[0]
    with pytest.raises(OSError, match="changed no files"):
        series.insertSection(3, "new.tif", 0.001, 0.05)
    assert section_files(directory) == after


@pytest.mark.parametrize("case", ONE_MISS)
def test_straight_return_that_reports_an_error_goes_by_a_lookup_after_one_that_fails(
    opened, tmp_path, case
):
    """As in test_straight_return_that_reports_an_error_frees_its_name_only_if_a_lookup_shows_it,
    Insert at 3, and section 3's straight return from s.4 to s.3 reports an
    error. The first lookup after that of s.3 (of s.4 if stayed) fails, once,
    and the next one shows (see ONE_MISS):

    moved: s.4 is free, so section 4's file goes back to it, as when no lookup
    fails: every file is back, no note, and a fresh open finds every section
    with its image and places every z-trace.
    other, absent, copy: no lookup shows the file at s.3, so s.4 is not taken
    to be free: section 4's file is not tried and stays at s.5, nothing moves
    the other file or the copy, and the note says section 3's file is at s.4
    or s.3.
    stayed: section 3's file stays at s.4 and section 4's at s.5, and the note
    names each with its section.
    In these four the new section's file stays at s.3.temp, and trying again
    refuses and changes nothing.

    The error raised is the first one, and each return is tried once. After the
    return's error the two names are looked up in turn, s.4 first, and then
    once more, from the first name again; the name whose lookup failed is looked
    up no further."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    foreign = foreign_section(directory, series.name)
    copies = []
    missed = "s.4" if case == "stayed" else "s.3"
    with pytest.MonkeyPatch.context() as patch:
        arm, seen = misses_one_lookup(
            patch, missed, after_one_miss(case, missed, foreign, copies)
        )
        _, raised, reused, tries = return_reports_an_error(
            series, 3, (10, 11), ("s.4", "s.3"),
            "before" if case == "stayed" else "after", arm,
        )
    looked = 3 if case == "stayed" else 4  # the second pass stops at the file
    assert seen[:looked] == ["s.4", "s.3", "s.4", "s.3"][:looked]
    assert seen.count(missed) == 2
    if case == "moved":
        assert tries == [("s.4", "s.3", True), ("s.5", "s.4", True)]
        assert not error_notes(raised)
        assert section_files(directory) == {**files, **reused}
        expected = dict(before, temporary=sorted(reused))
        assert state(series) == expected
        assert recovered_and_drawn(path, series, tmp_path) == expected
        return
    after = section_files(directory)
    assert json.loads(after["s.3.temp"])["src"] == "new.tif"
    stranded_note = (
        "Reorder sections could not put these section files back: "
        "s.3.temp (section 5), s.5 (section 4)"
    )
    unsure = "Reorder sections could not check where the file of section 3 is: s.4 or s.3"
    aside = {"moved-by-another-writer": files["s.3"]}
    notes, tried, placed = {
        "other": ([stranded_note, unsure], None, {**aside, "s.3": foreign}),
        "absent": ([stranded_note, unsure], None, aside),
        "copy": ([stranded_note, unsure], None, {**aside, "s.3": files["s.3"]}),
        "stayed": (
            ["Reorder sections could not put these section files back: "
             "s.3.temp (section 5), s.4 (section 3), s.5 (section 4)"],
            False,
            {"s.4": files["s.3"]},
        ),
    }[case]
    assert getattr(raised, "__notes__", []) == notes
    assert tries == [("s.4", "s.3", tried)]
    kept = {name: data for name, data in files.items() if name not in ("s.3", "s.4")}
    assert after == {
        **kept, **placed, "s.5": files["s.4"], "s.3.temp": after["s.3.temp"], **reused,
    }
    if case == "copy":
        assert os.lstat(directory / "s.3").st_ino == copies[0]
    with pytest.raises(OSError, match="changed no files"):
        series.insertSection(3, "new.tif", 0.001, 0.05)
    assert section_files(directory) == after


@pytest.mark.parametrize("when", ["before", "after"])
def test_chain_goes_on_only_after_a_return_a_lookup_shows(opened, tmp_path, when):
    """Inserting at 0, other files take s.2.temp, s.3.temp and s.4.temp, so
    sections 1, 2 and 3 go straight back in a chain, each freeing the next
    number. The first return, s.2 to s.1, raises OSError. After it moved the
    file, a lookup shows it at s.1: the chain goes on and every file is back,
    with no note. Before it moved anything, it stops there: no other return is
    tried, sections 1, 2 and 3 stay on the numbers they moved to and section
    4 at s.5.temp, and the note names each with its section."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files = section_files(directory)
    _, raised, reused, tries = return_reports_an_error(
        series, 0, (8, 9, 10), ("s.2", "s.1"), when
    )
    if when == "after":
        assert tries == [("s.2", "s.1", True), ("s.3", "s.2", True), ("s.4", "s.3", True)]
        assert not error_notes(raised)
        assert section_files(directory) == {**files, **reused}
        expected = dict(before, temporary=sorted(reused))
        assert state(series) == expected
        assert recovered_and_drawn(path, series, tmp_path) == expected
        return
    assert tries == [("s.2", "s.1", False)]
    assert stranded(raised) == {"s.2": 1, "s.3": 2, "s.4": 3, "s.5.temp": 4}
    assert "could not check" not in error_notes(raised)
    assert section_files(directory) == {
        **{entry: data for entry, data in files.items() if entry not in (
            "s.0", "s.1", "s.2", "s.3", "s.4"
        )},
        "s.0": files["s.0"], "s.2": files["s.1"], "s.3": files["s.2"],
        "s.4": files["s.3"], "s.5.temp": files["s.4"], **reused,
    }


@pytest.mark.parametrize("late", [False, True])
def test_insert_at_1_whose_return_moves_the_file_then_reports_an_error_frees_s_2(
    opened, tmp_path, monkeypatch, late
):
    """Insert at 1 shifts sections 1 to 4 up. Just after section 1's and
    section 2's files move on to s.2 and s.3, other files take s.2.temp and
    s.3.temp, and the move to s.3 reports an error after moving. Section 1's
    file goes straight back from s.2 to s.1, which frees s.2 for section 2's.
    With late, that return moves the file and then reports an error: a lookup
    shows the file at s.1, so section 2's file still goes back. Both returns are
    made in either case, the error raised is the first one, with no note,
    every section file is back under its own name, the other files keep their
    bytes, and a fresh open finds every section. (The undo took the return's
    error for the file not having moved: s.2 stayed empty, section 2's file at
    s.3 and section 3's at s.4.temp, and the note put section 1 at s.2.)"""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    old = [(directory / f"s.{n}").read_bytes() for n in range(5)]
    real = os.rename
    first = OSError(errno.EIO, "forward")
    seen = []

    def move(a, b):
        pair = Path(a).name, Path(b).name
        real(a, b)
        if pair in [("s.2.temp", "s.2"), ("s.3.temp", "s.3")]:
            with open(a, "xb") as f:
                f.write(b"keep")
            if pair[1] == "s.3":
                raise first
        if pair[0] in ("s.2", "s.3") and pair[1] in ("s.1", "s.2"):
            seen.append(pair)
            if late and pair[1] == "s.1":
                raise OSError(errno.EIO, "direct return")

    with monkeypatch.context() as p:
        p.setattr(os, "rename", move)
        with pytest.raises(OSError) as caught:
            series.insertSection(1, "new.tif", 0.001, 0.05, save=False)
    assert caught.value is first
    assert all((directory / f"s.{n}.temp").read_bytes() == b"keep" for n in (2, 3))
    assert seen == [("s.2", "s.1"), ("s.3", "s.2")]
    assert not error_notes(first)
    assert [
        [f.name for f in directory.iterdir() if f.read_bytes() == data] for data in old
    ] == [[f"s.{n}"] for n in range(5)]
    expected = dict(before, temporary=["s.2.temp", "s.3.temp"])
    assert state(series) == expected
    assert recovered_and_drawn(path, series, tmp_path) == expected


# Close the gap between sections 0 and 2.
NATIVE = {0: 0, 2: 1, 3: 2}


@pytest.mark.parametrize("lookup", ["target-once", None])
def test_three_sections_with_a_gap_the_native_run_puts_section_2_back(
    tmp_path, monkeypatch, sigint, lookup
):
    """Move 5 takes section 2's file on from s.1.temp to s.1,
    another file takes s.1.temp, Ctrl+C, and the next lookup of s.1 fails once.
    Section 2's file goes back under s.2, though its way back through s.1.temp
    is shut, and no note names it; the other file stays at s.1.temp. A fresh
    open of the working folder places the z-trace points on 0, 2
    and 3 (with section 2 left under s.1 it raised KeyError: 2). Trying again
    refuses while s.1.temp is there; once it is set aside, the sections are
    renumbered, saved and reopened with their images, points and current
    section."""
    path = tmp_path / "s.jser"
    shutil.copyfile(FIXTURE, path)
    series = reopen(path)
    try:
        series.deleteSections([1, 4])
        series.current_section = 3
        series.saveJser()
        assert set(series.sections) == set(NATIVE)
        assert {p[2] for t in series.ztraces.values() for p in t.points} == set(NATIVE)
        directory = Path(series.hidden_dir)
        before = state(series)
        files_before = section_files(directory)
        foreign = foreign_section(directory, series.name)
        temp, final = f"{series.name}.1.temp", f"{series.name}.1"
        with monkeypatch.context() as patch:
            calls, raised, reused = reuse_name(
                patch, directory, 5, "source", "after", foreign, lookup
            )
            with pytest.raises(KeyboardInterrupt) as info:
                series.reorderSections(dict(NATIVE))
        assert info.value is raised
        assert calls[4] == (temp, final) and reused == [temp]
        # each section file under its own name with its own bytes, the other
        # file at s.1.temp, and nothing at s.1
        assert section_files(directory) == dict(files_before, **{temp: foreign})
        assert_put_back(path, series, NATIVE, before, raised, temp, tmp_path)
        series.saveJser()
    finally:
        series.close()
    reopened = reopen(path)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == {
            NATIVE[n]: src for n, src in before["images"].items()
        }
        assert {
            name: [tuple(point) for point in trace.points]
            for name, trace in reopened.ztraces.items()
        } == {
            name: [(x, y, NATIVE[n]) for x, y, n in points]
            for name, points in before["ztraces"].items()
        }
        assert reopened.current_section == NATIVE[3]
    finally:
        reopened.close()


@pytest.mark.parametrize("case", ["taken", "unreadable", "no-inodes"])
def test_file_kept_from_its_temporary_name_stays_when_it_cannot_go_straight_back(
    opened, monkeypatch, sigint, case
):
    """Section 4's file moves on to s.3 and another file takes s.3.temp. It
    goes straight back to s.4 only when nothing has s.4 and a lookup shows the
    file itself at s.3. Here another file has s.4, or s.4 cannot be looked up,
    or the file system has no inode numbers: it stays at s.3, named, section
    3's file then stays at s.2.temp, named, and nothing is moved onto s.4 or
    written over. Without inode numbers no lookup shows the file at s.3 is
    section 4's, so the error names both names of its move. Trying again
    changes nothing."""
    _, series = opened("gap")
    directory = Path(series.hidden_dir)
    files_before = section_files(directory)
    foreign = foreign_section(directory, series.name)
    own = directory / f"{series.name}.4"
    other = b"another writer at s.4"
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, 8, "source", "after", foreign, None
        )
        inner_rename, inner_lstat = os.rename, os.lstat

        def rename(src, dst, *args, **kwargs):
            try:
                return inner_rename(src, dst, *args, **kwargs)
            except KeyboardInterrupt:
                if case == "taken":
                    own.write_bytes(other)
                raise

        def lstat(path, *args, **kwargs):
            if case == "unreadable" and reused and Path(path) == own:
                raise OSError(errno.EIO, "injected lookup failure", path)
            return inner_lstat(path, *args, **kwargs)

        patch.setattr(os, "rename", rename)
        patch.setattr(os, "lstat", lstat)
        if case == "no-inodes":
            without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(MAPS["gap"]))
    assert info.value is raised
    name = series.name
    assert calls[7] == (f"{name}.3.temp", f"{name}.3") and reused == [f"{name}.3.temp"]
    if case == "no-inodes":
        assert stranded(raised) == {f"{name}.2.temp": 3}
        assert (
            f"could not check where the file of section 4 is: {name}.3.temp or {name}.3"
        ) in error_notes(raised)
    else:
        assert stranded(raised) == {f"{name}.3": 4, f"{name}.2.temp": 3}
    after = section_files(directory)
    assert after[f"{name}.3"] == files_before[f"{name}.4"]
    assert after[f"{name}.2.temp"] == files_before[f"{name}.3"]
    assert after[f"{name}.3.temp"] == foreign
    added = [foreign] + ([other] if case == "taken" else [])
    assert sorted(after.values()) == sorted(list(files_before.values()) + added)
    assert (after.get(f"{name}.4") == other) if case == "taken" else f"{name}.4" not in after
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(MAPS["gap"]))
    assert section_files(directory) == after


IDENTITY = ("st_dev", "st_ino", "st_size", "st_mtime_ns")


class _Changed:
    """An lstat result with one field of the file's identity changed."""

    def __init__(self, result, field):
        for name in IDENTITY:
            setattr(self, name, getattr(result, name) + (name == field))


@pytest.mark.parametrize(
    "change", [None, *IDENTITY, "replaced"]
)
def test_file_a_finished_move_left_goes_straight_back_only_if_a_lookup_shows_it(
    opened, tmp_path, monkeypatch, change
):
    """Move 6 takes section 2's file on from s.1.temp to s.1 and finishes;
    move 7 fails, and another file has taken s.1.temp by then. Section 2's
    file goes straight back to s.2 only when a lookup at s.1 shows the same
    device, inode number, size and modification time it had before the moves.
    When any of them differs, or another file has replaced it at s.1, nothing
    is moved from s.1: a file the lookup does not show to be the section's
    is never moved."""
    path, series = opened("gap")
    d = MAPS["gap"]
    name = series.name
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    foreign = foreign_section(directory, name)
    replacement = b"replaced by another writer"
    original_rename, original_lstat = os.rename, os.lstat
    calls = []
    raised = OSError(errno.EIO, "injected rename failure")
    final = directory / f"{name}.1"
    elsewhere = directory / "moved-by-another-writer"

    def rename(src, dst, *args, **kwargs):
        calls.append((Path(src).name, Path(dst).name))
        if len(calls) == 7:
            (directory / f"{name}.1.temp").write_bytes(foreign)
            if change == "replaced":
                original_rename(final, elsewhere)
                final.write_bytes(replacement)
            raise raised
        return original_rename(src, dst, *args, **kwargs)

    def lstat(path, *args, **kwargs):
        result = original_lstat(path, *args, **kwargs)
        if len(calls) >= 7 and change in IDENTITY and Path(path) == final:
            return _Changed(result, change)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", rename)
        patch.setattr(os, "lstat", lstat)
        with pytest.raises(OSError) as info:
            series.reorderSections(dict(d))
    assert info.value is raised
    assert calls[5] == (f"{name}.1.temp", f"{name}.1")
    after = section_files(directory)
    assert after[f"{name}.1.temp"] == foreign
    if change is None:
        assert_put_back(path, series, d, before, raised, f"{name}.1.temp", tmp_path)
        return
    # nothing moved from s.1, and nothing put under s.2
    assert f"{name}.2" not in after
    if change == "replaced":
        assert after[f"{name}.1"] == replacement
        assert after[elsewhere.name] == files_before[f"{name}.2"]
    else:
        assert after[f"{name}.1"] == files_before[f"{name}.2"]
        assert stranded(raised) == {f"{name}.1": 2}
    for n, own in before["sections"].items():
        if n != 2:
            assert after[own] == files_before[own]


REPLACED = [
    (operation, case)
    for operation in ("reorder", "insert")
    for case in ("original", "matched", "one-miss")
]


@pytest.mark.parametrize(
    "operation, case", REPLACED, ids=[f"{o}-{c}" for o, c in REPLACED]
)
def test_rollback_never_installs_a_file_a_lookup_cannot_show_is_the_sections(
    opened, tmp_path, monkeypatch, operation, case
):
    """The first move takes section 0's file from s.0 to a temporary name, and
    Ctrl+C comes just after it. In between, another writer moves the file
    aside and puts a section file with another image at the temporary name:
    with the same size and modification time (matched), or of another size,
    with the first lookup of that name failing (one-miss). No lookup shows the
    section's own file there, so it is not renamed back as section 0: it stays
    where it is, nothing is put under s.0, and the error names both names for
    section 0. A fresh open of the working folder never shows the other image
    as section 0. With no other writer (original), the file goes back and every
    section is as it was."""
    path, series = opened("cycle")
    name = series.name
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    own = directory / f"{name}.0"
    image = before["images"][0]
    other = "shapes_9.tif" if case == "matched" else "another_writer.tif"
    assert len(other) == len(image) or case != "matched"
    aside = tmp_path / "aside"
    original_rename, original_lstat = os.rename, os.lstat
    calls, armed = [], []
    raised = KeyboardInterrupt()

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original_rename(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        result = original_rename(src, dst, *args, **kwargs)
        if len(calls) == 1:
            if case != "original":
                original_rename(dst, aside)
                Path(dst).write_bytes(
                    files_before[own.name].replace(image.encode(), other.encode())
                )
                if case == "matched":
                    shutil.copystat(aside, dst)
                else:
                    armed.append(Path(dst))
            raise raised
        return result

    def lstat(path, *args, **kwargs):
        if armed and isinstance(path, (str, os.PathLike)) and Path(path) == armed[0]:
            armed.clear()
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original_lstat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", rename)
        patch.setattr(os, "lstat", lstat)
        with pytest.raises(KeyboardInterrupt) as info:
            if operation == "insert":
                series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
            else:
                series.reorderSections(dict(MAPS["cycle"]))
    assert info.value is raised and not armed
    temp = calls[0][1]
    assert calls[0][0] == own.name and temp.endswith(".temp")
    if case == "original":
        assert state(series) == before and not error_notes(raised)
        assert recovered_state(path, series, tmp_path) == before
        return
    replacement = (directory / temp).read_bytes()
    assert other.encode() in replacement
    assert aside.read_bytes() == files_before[own.name]
    stamps = os.stat(aside), os.stat(directory / temp)
    assert (stamps[0].st_ino != stamps[1].st_ino) and (
        (stamps[0].st_size, stamps[0].st_mtime_ns)
        == (stamps[1].st_size, stamps[1].st_mtime_ns)
    ) == (case == "matched")
    # nothing renamed: the other file stays at the temporary name, s.0 is free,
    # every other section is as it was, and the error names section 0
    assert section_files(directory) == {
        **{n: b for n, b in files_before.items() if n != own.name}, temp: replacement
    }
    assert error_notes(raised) == (
        f"Reorder sections could not check where the file of section 0 is: "
        f"{own.name} or {temp}"
    )
    assert series.sections == before["sections"]
    recovered = recovered_state(path, series, tmp_path)
    assert recovered["images"].get(0) != other
    assert {n: recovered["images"][n] for n in before["images"] if n} == {
        n: src for n, src in before["images"].items() if n
    }


def replace_second_phase_source(patch, directory, temp, when, aside, image, other):
    """Another writer acts on the second-phase move from this temporary name.
    before: the move never runs; the writer moves the section file aside, puts
    a section file with another image at the temporary name, of the same size
    and modification time but with its own inode, and the rename raises
    OSError. after: the rename runs, then the writer moves the file aside from
    its new number and puts that other file at the temporary name it left,
    and Ctrl+C comes. Returns the error raised and the renames it acted on."""
    original = os.rename
    raised = (
        OSError(errno.EIO, "injected rename failure") if when == "before"
        else KeyboardInterrupt()
    )
    acted = []

    def rename(src, dst, *args, **kwargs):
        if Path(src) != directory / temp or acted:
            return original(src, dst, *args, **kwargs)
        acted.append((Path(src).name, Path(dst).name))
        if when == "after":
            original(src, dst, *args, **kwargs)
            original(dst, aside)
        else:
            original(src, aside)
        data = aside.read_bytes()
        assert image.encode() in data and len(image) == len(other)
        Path(src).write_bytes(data.replace(image.encode(), other.encode()))
        shutil.copystat(aside, src)
        raise raised

    patch.setattr(os, "rename", rename)
    return raised, acted


SOURCE_CASES = [(o, w) for o in ("reorder", "insert") for w in ("before", "after")]


@pytest.mark.parametrize(
    "operation, when", SOURCE_CASES, ids=[f"{o}-{w}" for o, w in SOURCE_CASES]
)
def test_file_another_writer_leaves_at_a_temporary_name_is_never_renamed_back(
    opened, tmp_path, monkeypatch, operation, when
):
    """Section 0's file moves to a temporary name, and on from there to its new
    number (s.2 in Reorder sections, s.1 in Insert at 0). Around that second
    move another writer takes the file away and leaves a section file with
    another image under the temporary name (see replace_second_phase_source).
    Nothing there is gone from the target, but no lookup shows that what the
    temporary name holds is section 0's file, so nothing renames it to s.0: it
    stays where it is, s.0 stays free, the error names both names of the move
    for section 0, and every other section is back. A Save is refused, and a
    fresh open of the working folder, after a crash or after Close, never
    shows the other image as section 0."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    files_before = section_files(directory)
    image, other = before["images"][0], "shapes_9.tif"
    temp = "s.2.temp" if operation == "reorder" else "s.1.temp"
    target = temp[:-len(".temp")]
    aside = tmp_path / "aside"
    with monkeypatch.context() as patch:
        raised, acted = replace_second_phase_source(
            patch, directory, temp, when, aside, image, other
        )
        with pytest.raises(type(raised)) as info:
            if operation == "insert":
                series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
            else:
                series.reorderSections(dict(MAPS["cycle"]))
    assert info.value is raised and acted == [(temp, target)]
    assert not (directory / "s.0").exists()  # nothing renamed it there
    replacement = (directory / temp).read_bytes()
    assert other.encode() in replacement
    assert aside.read_bytes() == files_before["s.0"]
    moved, left = os.stat(aside), os.stat(directory / temp)
    assert moved.st_ino != left.st_ino
    assert (moved.st_size, moved.st_mtime_ns) == (left.st_size, left.st_mtime_ns)
    assert error_notes(raised) == (
        "Reorder sections could not check where the file of section 0 is: "
        f"{temp} or {target}"
    )
    assert section_files(directory) == {
        **{n: b for n, b in files_before.items() if n != "s.0"}, temp: replacement
    }
    assert series.sections == before["sections"]
    assert series.current_section == before["current"]
    assert state(series)["ztraces"] == before["ztraces"]
    assert_noted(series, raised)
    assert_save_refused(path, series)
    recovered = recovered_state(path, series, tmp_path)
    assert 0 not in recovered["images"]
    assert recovered["images"] == {n: s for n, s in before["images"].items() if n}
    series.close()
    assert (directory / temp).read_bytes() == replacement  # Close kept the folder
    reopened = reopen(path)
    try:
        assert reopened.leave_open and 0 not in reopened.sections
        assert_save_refused(path, reopened)
    finally:
        reopened.close()


@pytest.mark.parametrize("lookup", ["working", "no-inodes", "unreadable"])
def test_insert_that_cannot_put_section_0_back_is_never_saved_over_it(
    opened, monkeypatch, sigint, lookup
):
    """Insert at 0, and Ctrl+C just after the last rename moves the new
    section's file to s.0. With lookups that work, it goes back, and so does
    every file: Save, Close and a fresh open find every section as it was.
    When no lookup can show the file at s.0 is the new section's (no inode
    numbers, or lookups of s.0 that keep failing), it stays there, and section
    0's file stays at s.1.temp, as its own name is taken; the error names both.
    Then a Save is refused and the .jser keeps section 0's image. Close keeps
    the working folder, with section 0's file. A fresh open of that folder is
    refused a Save too, and once the folder is removed, as answering No to the
    unsaved version does, the .jser opens with every section as it was."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    saved = path.read_bytes()
    own = (directory / "s.0").read_bytes()
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, directory, 12, "after",
            unreadable=UNREADABLE["last"] if lookup == "unreadable" else None,
        )
        if lookup == "no-inodes":
            without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as info:
            series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
    assert calls[11] == ("s.0.temp", "s.0")
    if lookup == "working":
        assert not error_notes(info.value) and state(series) == before
        assert_noted(series, info.value)
        series.saveJser()
        series.close()
        assert not directory.exists()
    else:
        assert error_notes(info.value) == (
            "Reorder sections could not put these section files back: s.1.temp (section 0)\n"
            "Reorder sections could not check where the file of section 5 is: s.0.temp or s.0"
        )
        assert (directory / "s.1.temp").read_bytes() == own
        assert json.loads((directory / "s.0").read_bytes())["src"] == "new.tif"
        assert series.sections == before["sections"]
        assert_save_refused(path, series)
        assert_noted(series, info.value)
        series.close()
        assert (directory / "s.1.temp").read_bytes() == own  # Close kept the folder
        reopened = reopen(path)
        try:
            assert reopened.leave_open
            assert_save_refused(path, reopened)
        finally:
            reopened.close()
        assert path.read_bytes() == saved
        shutil.rmtree(directory)
    reopened = reopen(path)
    try:
        assert not reopened.leave_open
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == before["images"]
    finally:
        reopened.close()


CRASHES = {
    "cycle": (6, ("s.2.temp", "s.2"), "temporary name: s.1.temp", (2, 0)),
    "gap": (
        5,
        ("s.0.temp", "s.0"),
        "could not check where the file of section 0 is: s.0.temp or s.0",
        (0, 0),
    ),
}


@pytest.mark.parametrize(
    "shape, note",
    [("cycle", "kept"), ("cycle", "lost"), ("gap", "kept"), ("gap", "garbled")],
)
def test_working_folder_a_reorder_could_not_put_back_is_never_saved_after_a_crash(
    opened, tmp_path, monkeypatch, sigint, shape, note
):
    """Reorder sections with no inode numbers, and Ctrl+C just after a file
    moves in the second phase, then open the series again from a copy of the
    working folder, as after a crash. A Save is refused, so the .jser keeps
    every section as it was.

    cycle: section 0's file moves on to s.2 and stays there, and section 2's
    file at s.1.temp, as s.2 is taken: the series has section 0's file under
    number 2. The file under a temporary name refuses the Save even when the
    folder's note of the reorder is lost (a write that failed).

    gap: section 0's file moves from s.0.temp to s.0, but nothing shows that it
    did. Every file is under its own name again, and the copy cannot show that
    s.0 holds section 0's file, so the note refuses the Save, and so does a
    note that cannot be read."""
    at, call, refusal, (number, image) = CRASHES[shape]
    path, series = opened(shape)
    directory = Path(series.hidden_dir)
    before = state(series)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(patch, directory, at, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(MAPS[shape]))
    assert calls[at - 1] == call
    if shape == "cycle":
        assert stranded(info.value) == {"s.1.temp": 2}
    else:
        assert error_notes(info.value) == "Reorder sections " + refusal
        assert stranded(info.value) == {}
        assert state(series) == before
    destination = tmp_path / "recovery"
    destination.mkdir()
    shutil.copy2(path, destination / path.name)
    shutil.copytree(directory, destination / directory.name)
    if note == "lost":
        (destination / directory.name / UNRESOLVED_REORDER).unlink()
    elif note == "garbled":
        (destination / directory.name / UNRESOLVED_REORDER).write_text("{")
        refusal = "Reorder sections could not put every section file back"
    recovered = reopen(destination / path.name)
    try:
        assert recovered.leave_open
        assert recovered.loadSection(number).src == before["images"][image]
        with pytest.raises(SeriesSaveError, match=refusal):
            recovered.saveJser()
    finally:
        recovered.close()
    assert (destination / path.name).read_bytes() == path.read_bytes()
    assert_noted(series, info.value)


@pytest.mark.parametrize("then", ["save", "reorder-then-save"])
def test_save_goes_ahead_once_every_section_shows_its_own_file(
    opened, monkeypatch, sigint, then
):
    """Lookups of both names of section 2's first move fail, and Ctrl+C comes
    before it: section 2's file is still at s.2, but the error can only say
    it is at s.2 or s.1.temp, and the folder keeps that note. Once lookups
    work, each section shows its own file, so a Save goes ahead and drops the
    note, and a fresh open finds every section as it was. When the reorder is
    then done, the note follows section 2's file to number 1, where a lookup
    shows it, so the Save after it goes ahead too."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    before = state(series)
    with monkeypatch.context() as patch:
        interrupt_rename(
            patch, directory, 2, "before", unreadable=lambda calls: set(calls[-1])
        )
        with pytest.raises(KeyboardInterrupt) as info:
            series.reorderSections(dict(MAPS["gap"]))
    assert error_notes(info.value) == (
        "Reorder sections could not check where the file of section 2 is: s.2 or s.1.temp"
    )
    assert state(series) == before
    assert_noted(series, info.value)
    images = before["images"]
    if then == "reorder-then-save":
        series.reorderSections(dict(MAPS["gap"]))
        assert set(
            json.loads((directory / UNRESOLVED_REORDER).read_text())["sections"]
        ) == {"1"}
        images = {MAPS["gap"][n]: image for n, image in images.items()}
    series.saveJser()
    assert not (directory / UNRESOLVED_REORDER).exists()
    series.close()
    assert not directory.exists()
    reopened = reopen(path)
    try:
        assert state(reopened)["images"] == images
    finally:
        reopened.close()


@pytest.mark.gui
@pytest.mark.parametrize("phase", ["first", "second", "last"])
def test_section_list_reorder_interrupted_after_a_rename_keeps_every_section(
    main_window, gui_dialogs, series_jser, monkeypatch, sigint, phase
):
    """Reorder sections from the Section list, Ctrl+C just after a file moves,
    then keep working and save: every section keeps its own image."""
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table

    window = main_window
    _unlock_sections(window)
    series = window.series
    series.deleteSections([1])
    series.data.refresh()
    window.changeSection(3)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    points = {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }
    widget = open_section_table(window)
    count = len(series.sections)
    at = {"first": 1, "second": count + 2, "last": 2 * count}[phase]
    with monkeypatch.context() as patch:
        interrupt_rename(patch, Path(series.hidden_dir), at, "after")
        with pytest.raises(KeyboardInterrupt):
            widget.reorderSections()
    assert {n: series.loadSection(n).src for n in series.sections} == by_number
    assert window.field.section.n == 3 and series.current_section == 3
    window.saveToJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == by_number
        assert {
            name: [tuple(point) for point in trace.points]
            for name, trace in reopened.ztraces.items()
        } == points
        assert reopened.current_section == 3
    finally:
        reopened.close()


@pytest.mark.gui
@pytest.mark.parametrize("phase", ["first", "boundary"])
def test_section_list_reorder_after_failed_lookups_retries_and_saves(
    main_window, gui_dialogs, series_jser, monkeypatch, phase
):
    """Reorder sections from the Section list: a rename fails, and so do
    lookups of the name the move before it gave its file and of the failed
    move's own target (each one no file goes back under). Every section keeps
    its own image; trying again renumbers them, and that survives Save and
    reopening."""
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table

    window = main_window
    _unlock_sections(window)
    series = window.series
    series.deleteSections([1])
    series.data.refresh()
    window.changeSection(3)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    points = {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }
    d = {snum: i for i, snum in enumerate(sorted(series.sections))}
    widget = open_section_table(window)
    count = len(series.sections)
    # the second rename, or the first of the second phase
    at = {"first": 2, "boundary": count + 1}[phase]
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, Path(series.hidden_dir), at, "fails",
            unreadable=lambda calls: (
                {calls[-2][1], calls[-1][1]} - {old for old, _ in calls}
            ),
        )
        with pytest.raises(OSError, match="injected rename failure") as info:
            widget.reorderSections()
    assert calls[at - 2][1].endswith(".temp")  # the finished move's file
    assert not error_notes(info.value)
    assert {n: series.loadSection(n).src for n in series.sections} == by_number
    assert window.field.section.n == 3 and series.current_section == 3

    widget.reorderSections()
    renumbered = {d[n]: src for n, src in by_number.items()}
    assert {n: series.loadSection(n).src for n in series.sections} == renumbered
    assert window.field.section.n == d[3] and series.current_section == d[3]
    window.saveToJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == renumbered
        assert {
            name: [tuple(point) for point in trace.points]
            for name, trace in reopened.ztraces.items()
        } == {
            name: [(x, y, d[snum]) for x, y, snum in pts]
            for name, pts in points.items()
        }
        assert reopened.current_section == d[3]
    finally:
        reopened.close()


@pytest.mark.gui
@pytest.mark.parametrize("name", ["temporary", "final"])
def test_section_list_reorder_after_another_file_takes_a_name_retries_and_saves(
    main_window, gui_dialogs, series_jser, monkeypatch, sigint, name
):
    """Reorder sections from the Section list: just before a rename, another
    file takes its target (a temporary name, or a new number no section has)
    and the rename is refused. Every section keeps its own image, with no note;
    once that file is gone, trying again renumbers them, and that survives Save
    and reopening."""
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table

    window = main_window
    _unlock_sections(window)
    series = window.series
    series.deleteSections([1])
    series.data.refresh()
    window.changeSection(3)
    directory = Path(series.hidden_dir)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    points = {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }
    d = {snum: i for i, snum in enumerate(sorted(series.sections))}
    widget = open_section_table(window)
    count = len(series.sections)
    # section 2's move to s.1.temp, or on from there to s.1
    at = {"temporary": 2, "final": count + 2}[name]
    foreign = foreign_section(directory, series.name)
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, at, "target", "refused", foreign, None
        )
        with pytest.raises(FileExistsError) as info:
            widget.reorderSections()
    assert info.value is raised and not error_notes(raised)
    assert reused == [calls[at - 1][1]] == [f"{series.name}.1" + (
        ".temp" if name == "temporary" else ""
    )]
    assert {n: series.loadSection(n).src for n in series.sections} == by_number
    assert window.field.section.n == 3 and series.current_section == 3

    (directory / reused[0]).unlink()  # the other file is gone
    widget.reorderSections()
    renumbered = {d[n]: src for n, src in by_number.items()}
    assert {n: series.loadSection(n).src for n in series.sections} == renumbered
    assert window.field.section.n == d[3] and series.current_section == d[3]
    window.saveToJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == renumbered
        assert {
            name: [tuple(point) for point in trace.points]
            for name, trace in reopened.ztraces.items()
        } == {
            name: [(x, y, d[snum]) for x, y, snum in pts]
            for name, pts in points.items()
        }
        assert reopened.current_section == d[3]
    finally:
        reopened.close()


@pytest.mark.gui
def test_section_list_reorder_puts_back_a_file_kept_from_its_temporary_name(
    main_window, gui_dialogs, series_jser, monkeypatch, sigint, tmp_path
):
    """Through the Section list: Reorder sections from the
    Section list, section 2's file moves on from s.1.temp to s.1, another file
    takes s.1.temp, Ctrl+C, and the next lookup of s.1 fails once. Section 2's
    file goes back under s.2, with no note. The working folder as a crash
    leaves it is then recovered in the window (Yes to the unsaved version)
    with z-traces shown: every section draws, with its own image and points
    (with section 2 left under s.1 this raised KeyError: 2). In the first
    window, trying again refuses while s.1.temp is there; once it is set
    aside, the sections are renumbered and saved."""
    from PyReconstruct.modules.datatypes.ztrace import Ztrace
    from PyReconstruct.modules.gui.main import main_window as mw
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table

    window = main_window
    _unlock_sections(window)
    series = window.series
    series.deleteSections([1])
    series.data.refresh()
    series.ztraces["across_gap"] = Ztrace("across_gap", (255, 0, 255), [(1.5, 1.7, 0), (1.8, 1.9, 2), (2.0, 2.4, 3)])
    window.changeSection(3)
    window.saveToJser()
    directory = Path(series.hidden_dir)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    points = {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }
    assert points["across_gap"] == [(1.5, 1.7, 0), (1.8, 1.9, 2), (2.0, 2.4, 3)]
    d = {snum: i for i, snum in enumerate(sorted(series.sections))}
    widget = open_section_table(window)
    at = len(series.sections) + 2  # section 2's move on from s.1.temp to s.1
    foreign = foreign_section(directory, series.name)
    temp, final = f"{series.name}.1.temp", f"{series.name}.1"
    with monkeypatch.context() as patch:
        calls, raised, reused = reuse_name(
            patch, directory, at, "source", "after", foreign, "target-once"
        )
        with pytest.raises(KeyboardInterrupt) as info:
            widget.reorderSections()
    assert info.value is raised and not error_notes(raised)
    assert calls[at - 1] == (temp, final) and reused == [temp]
    assert (directory / f"{series.name}.2").read_bytes() != foreign
    assert not (directory / final).exists()
    assert (directory / temp).read_bytes() == foreign
    assert {n: series.loadSection(n).src for n in series.sections} == by_number
    assert window.field.section.n == 3 and series.current_section == 3

    # the working folder and saved file as a crash would leave them (the
    # heartbeat file is old by then)
    crash = tmp_path / "crash"
    crash.mkdir()
    shutil.copy2(series_jser, crash / series_jser.name)
    shutil.copytree(directory, crash / directory.name)
    for entry in (crash / directory.name).iterdir():
        if entry.name.isdigit():
            entry.rename(entry.with_name(str(int(entry.name) - 3600)))

    with pytest.raises(FileExistsError, match=rf"changed no files.*{re.escape(temp)}"):
        widget.reorderSections()
    (directory / temp).unlink()  # the other file is set aside
    widget.reorderSections()
    renumbered = {d[n]: src for n, src in by_number.items()}
    assert {n: series.loadSection(n).src for n in series.sections} == renumbered
    window.saveToJser()

    monkeypatch.setattr(mw, "unsavedNotify", lambda *args, **kwargs: True)
    window.openSeries(jser_fp=str(crash / series_jser.name))
    recovered = window.series
    assert recovered is not series
    assert Path(recovered.hidden_dir) == crash / directory.name
    assert recovered.getOption("show_ztraces")
    assert {n: recovered.loadSection(n).src for n in recovered.sections} == by_number
    assert {
        name: [tuple(point) for point in trace.points]
        for name, trace in recovered.ztraces.items()
    } == points
    assert window.field.section.n == 3
    for n in sorted(recovered.sections)[:4]:
        window.changeSection(n)
        window.field.generateView()
        assert window.field.section.n == n


@pytest.mark.gui
def test_section_list_reorder_whose_undo_moves_a_file_then_reports_an_error(
    main_window, gui_dialogs, series_jser, monkeypatch, tmp_path
):
    """Through the Section list: Reorder sections, the last move fails before
    it moves anything, and undoing section 2's move on from s.1.temp to s.1
    moves the file back to s.1.temp and then reports an error. Section 2's file
    still goes back under s.2, with no note. The working folder as a crash
    leaves it is recovered in the window (Yes to the unsaved version) with
    z-traces shown: every section has its own image name and every z-trace its
    points, and the first four sections are shown and drawn offscreen. This
    fixture ships no images, so the image layer stays blank. In the first window,
    trying again renumbers the sections, and that survives Save and
    reopening."""
    from PyReconstruct.modules.datatypes.ztrace import Ztrace
    from PyReconstruct.modules.gui.main import main_window as mw
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table

    window = main_window
    _unlock_sections(window)
    series = window.series
    series.deleteSections([1])
    series.data.refresh()
    series.ztraces["across_gap"] = Ztrace("across_gap", (255, 0, 255), [(1.5, 1.7, 0), (1.8, 1.9, 2), (2.0, 2.4, 3)])
    window.changeSection(3)
    window.saveToJser()
    directory = Path(series.hidden_dir)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    points = {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }
    d = {snum: i for i, snum in enumerate(sorted(series.sections))}
    widget = open_section_table(window)
    count = len(series.sections)
    temp, final = f"{series.name}.1.temp", f"{series.name}.1"
    with monkeypatch.context() as patch:
        calls, first = undo_reports_an_error(
            patch, directory, 2 * count, (final, temp), "after"
        )
        with pytest.raises(OSError, match="injected rename failure") as info:
            widget.reorderSections()
    assert info.value is first and not error_notes(first)
    assert calls[count + 1] == (temp, final)  # section 2's move on to s.1
    assert (final, temp) in calls[2 * count:]
    assert not (directory / temp).exists() and not (directory / final).exists()
    assert {n: series.loadSection(n).src for n in series.sections} == by_number
    assert window.field.section.n == 3 and series.current_section == 3

    # the working folder and saved file as a crash would leave them (the
    # heartbeat file is old by then)
    crash = tmp_path / "crash"
    crash.mkdir()
    shutil.copy2(series_jser, crash / series_jser.name)
    shutil.copytree(directory, crash / directory.name)
    for entry in (crash / directory.name).iterdir():
        if entry.name.isdigit():
            entry.rename(entry.with_name(str(int(entry.name) - 3600)))

    widget.reorderSections()
    renumbered = {d[n]: src for n, src in by_number.items()}
    assert {n: series.loadSection(n).src for n in series.sections} == renumbered
    assert window.field.section.n == d[3] and series.current_section == d[3]
    window.saveToJser()
    saved = tmp_path / "saved"
    saved.mkdir()
    shutil.copy2(series_jser, saved / series_jser.name)
    reopened = reopen(saved / series_jser.name)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == renumbered
        assert {
            name: [tuple(point) for point in trace.points]
            for name, trace in reopened.ztraces.items()
        } == {
            name: [(x, y, d[snum]) for x, y, snum in pts]
            for name, pts in points.items()
        }
        assert reopened.current_section == d[3]
    finally:
        reopened.close()

    monkeypatch.setattr(mw, "unsavedNotify", lambda *args, **kwargs: True)
    window.openSeries(jser_fp=str(crash / series_jser.name))
    recovered = window.series
    assert recovered is not series
    assert Path(recovered.hidden_dir) == crash / directory.name
    assert recovered.getOption("show_ztraces")
    assert {n: recovered.loadSection(n).src for n in recovered.sections} == by_number
    assert {
        name: [tuple(point) for point in trace.points]
        for name, trace in recovered.ztraces.items()
    } == points
    assert window.field.section.n == 3
    for n in sorted(recovered.sections)[:4]:
        window.changeSection(n)
        window.field.generateView()
        assert window.field.section.n == n


@pytest.mark.gui
@pytest.mark.parametrize("code", ["code-saved", "code-unsaved"])
@pytest.mark.parametrize("lookup", ["no-inodes", "unreadable"])
def test_section_list_insert_that_cannot_put_section_0_back_is_never_saved_over_it(
    main_window, main_window_dialogs, gui_dialogs, series_jser, monkeypatch, sigint,
    lookup, code
):
    """Insert a section above section 0 from the Section list, with sections 3
    and 4 in the field's two slots, and Ctrl+C just after the last rename puts
    the new section's file under section 0's number, where no lookup can show
    it is that file. Save is refused, and the .jser keeps section 0's image.
    Closing without saving keeps the working folder, with section 0's file
    under a temporary name; a fresh open of it is refused a Save too, and
    answering No to the unsaved version removes it, after which the .jser opens
    with every section as it was. With a series code set at open and not yet
    saved, which a close writes without asking, the close goes ahead all the
    same and writes nothing."""
    from test_section_renumber_unsaved import open_section_table, select_section

    from PyReconstruct.modules.gui.main.main_window import MainWindow

    window = main_window
    series = window.series
    name = series.name
    directory = Path(series.hidden_dir)
    window.changeSection(3)
    window.changeSection(4)
    assert (window.field.section.n, window.field.b_section.n) == (4, 3)
    window.saveToJser()
    saved = series_jser.read_bytes()
    images = {n: series.loadSection(n).src for n in series.sections}
    own = (directory / f"{name}.0").read_bytes()
    at = 2 * (len(series.sections) + 1)  # the new section's move to its number
    widget = open_section_table(window)
    select_section(widget, 0)
    gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))
    with monkeypatch.context() as patch:
        calls = interrupt_rename(
            patch, directory, at, "after",
            unreadable=UNREADABLE["last"] if lookup == "unreadable" else None,
        )
        if lookup == "no-inodes":
            without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt):
            widget.insertSection(before=True)
    assert calls[at - 1] == (f"{name}.0.temp", f"{name}.0")
    assert (directory / f"{name}.1.temp").read_bytes() == own
    assert window.saveToJser() == "cancel"
    assert series_jser.read_bytes() == saved
    main_window_dialogs.save_response = "no"
    series.unsaved_series_data = code == "code-unsaved"
    assert window.saveToJser(notify=True, close=True) != "cancel"
    assert series.closed
    assert series_jser.read_bytes() == saved
    assert (directory / f"{name}.1.temp").read_bytes() == own  # Close kept the folder
    reopened = reopen(series_jser)
    try:
        assert reopened.leave_open
        assert_save_refused(series_jser, reopened)
    finally:
        reopened.close()
    MainWindow._clearHiddenSeriesDir(str(directory))
    reopened = reopen(series_jser)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == images
    finally:
        reopened.close()
