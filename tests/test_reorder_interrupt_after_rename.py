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
import os
import re
import shutil
import signal
import threading
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series


FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"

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


def stranded_names(error):
    """The names the "could not put back" note lists."""
    found = re.search(r"could not put these section files back: (.*)", error_notes(error))
    return found.group(1).split(", ") if found else []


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
    stranded = calls[at - 1][1]  # the name the interrupted move gave its file
    notes = "".join(getattr(info.value, "__notes__", []))
    assert f"could not put these section files back: {stranded}" in notes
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
def test_failed_lookup_during_the_undo_still_puts_every_file_back(
    opened, tmp_path, monkeypatch, sigint, shape, at, when, which
):
    """A lookup that fails says nothing about whether a file is there. The undo
    needs none for a move known to have finished, and settles the last move,
    which may never have happened, from the name it left. A file whose old name
    cannot be checked is not renamed onto it: it stays where it is, named."""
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
    names = list(dict.fromkeys((own, src, dst)))
    assert (
        "could not check where this section file is: "
        f"{', '.join(names[:-1])} or {names[-1]}"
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
    """The undo of the interrupted move fails, and its file's name cannot be
    looked up. It is named, not taken for gone, and no other undo renames onto
    it: in the gap-8 and cycle-10 cases one would land on that name."""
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
    assert calls[at - 1][1] in stranded_names(info.value)
    assert section_bytes(directory, series.name) == contents
    assert series.sections == sections
    with pytest.raises(OSError, match="changed no files"):
        series.reorderSections(dict(MAPS[shape]))
    assert section_bytes(directory, series.name) == contents


def test_name_that_cannot_be_checked_is_never_renamed_onto(opened, monkeypatch):
    """A file left under a temporary name can be the only copy of a section.
    When its name cannot be looked up, Reorder sections stops with the lookup's
    error before renaming onto it, and puts back what it moved."""
    _, series = opened("gap")
    directory = Path(series.hidden_dir)
    leftover = directory / f"{series.name}.1.temp"
    leftover.write_bytes(b"only copy")
    before = state(series)
    original = os.lstat

    def lstat(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and Path(path) == leftover:
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", lstat)
        with pytest.raises(OSError, match="injected lookup failure"):
            series.reorderSections(dict(MAPS["gap"]))
    assert leftover.read_bytes() == b"only copy"
    assert state(series) == before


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
