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


def interrupt_rename(patch, directory, at, when, fail_undo=False):
    """SIGINT just before or just after the at-th rename in the series folder.

    With fail_undo, the rename that would undo that move fails as well.
    """
    original = os.rename
    calls = []

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        if fail_undo and len(calls) > at and calls[-1] == calls[at - 1][::-1]:
            raise OSError(errno.EIO, "injected undo failure", src)
        if len(calls) == at and when == "before":
            signal.raise_signal(signal.SIGINT)
        result = original(src, dst, *args, **kwargs)
        if len(calls) == at and when == "after":
            signal.raise_signal(signal.SIGINT)
        return result

    patch.setattr(os, "rename", rename)
    return calls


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
