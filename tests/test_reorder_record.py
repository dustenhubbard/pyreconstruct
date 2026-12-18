"""Reorder sections and Insert section: one record, one guard.

Before its first rename, a reorder writes a record of every section file that
will move into the working folder (``reorder-record.json``). If a rename fails
or is interrupted, ``_settle`` puts back every file a lookup locates (the same
device, inode, size and time, under exactly one of its names) and removes the
record once each one shows under its own name. Until then the series is
unsettled: every write of it is refused, the window closes it, and the next
open settles the folder again or offers the last save.

One oracle judges every case (``assert_outcome``): either every section file is
back under its own number, as before the reorder, or the record is still there,
no section's bytes are gone, and every write refuses with nothing written. The
grid runs it over the shape of the reorder, which rename stops, before or after
it, with lookups that work, without inode numbers, or failing at a name, and
with a look-alike file another program puts at each name.
"""

import errno
import json
import os
import re
import shutil
import signal
import threading
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Section, Series
from PyReconstruct.modules.datatypes import series as series_module
from PyReconstruct.modules.datatypes.series import (
    REORDER_RECORD,
    SeriesSaveError,
    SeriesUnsettledError,
    settleWorkingFolder,
)


FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"

# old number : new number. "gap" closes the hole a deleted section 1 leaves
# (the default map; section 0 keeps its number and does not move). "cycle"
# sends three sections round a cycle and swaps two, so files move onto names
# other files are leaving. "insert0" and "insert_gap" are Insert section at 0
# and at 6, past the last section.
SHAPES = ("gap", "cycle", "insert0", "insert_gap")
MAPS = {
    "gap": {0: 0, 2: 1, 3: 2, 4: 3},
    "cycle": {0: 2, 1: 0, 2: 1, 3: 4, 4: 3},
}
RENAMES = {"gap": 6, "cycle": 10, "insert0": 12, "insert_gap": 2}

SETTLED_REORDER = (
    "Reorder sections changed nothing. Every section file is back under its "
    "own number."
)
SETTLED_INSERT = (
    "Insert section changed nothing. Every section file is back under its own "
    "number, and the new section was removed."
)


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
    """Open a saved copy of the fixture, shaped for one of SHAPES."""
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
        return path, series

    yield make
    for series in series_list:
        if not series.closed:
            series.close()


def run(series, shape):
    """The reorder or insert of a shape."""
    if shape == "insert0":
        return series.insertSection(0, "new.tif", 0.001, 0.05)
    if shape == "insert_gap":
        return series.insertSection(6, "new.tif", 0.001, 0.05)
    return series.reorderSections(dict(MAPS[shape]))


def state(series):
    """What a reorder that did not happen leaves: the index, each section's
    file and image under its own name, no temporary file, no record, the
    z-traces and the current section."""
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
        "numbered": sorted(
            p.name for p in directory.iterdir()
            if re.fullmatch(rf"{re.escape(series.name)}\.\d+", p.name)
        ),
        "record": (directory / REORDER_RECORD).exists(),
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
        path.read_bytes() for path in Path(directory).iterdir()
        if pattern.fullmatch(path.name)
    )


def folder_files(directory):
    return {
        p.name: p.read_bytes() for p in Path(directory).iterdir()
        if p.is_file() and not p.name.isdigit()
    }


def section_to_save(series):
    """A section as the field holds it in memory. The file under its own
    number may be missing while unsettled, so it is not read again."""
    section = Section.__new__(Section)
    section.n = sorted(series.sections)[0]
    section.series = series
    section.filepath = os.path.join(series.hidden_dir, series.sections[section.n])
    return section


def every_write(series, path):
    """Each write path of a series, by name (Series.refuseUnsettledWrite)."""
    other = Path(path).with_name("other.jser")
    snum = sorted(series.sections)[0]
    return {
        "Section.save": lambda: section_to_save(series).save(),
        "Series.save": series.save,
        "Save": series.saveJser,
        "backup": lambda: series.saveJser(str(Path(path).with_name("backup.jser"))),
        "store": series.saveToStore,
        "Save As": lambda: series.saveAs(str(other)),
        "move": lambda: series.move(str(other)),
        "Reorder sections": lambda: series.reorderSections(),
        "Insert section": lambda: series.insertSection(0, "x.tif", 0.001, 0.05),
        "Delete sections": lambda: series.deleteSections([snum]),
    }


def assert_every_write_refused(series, path):
    directory = Path(series.hidden_dir)
    files = folder_files(directory)
    saved = Path(path).read_bytes()
    for name, write in every_write(series, path).items():
        with pytest.raises(SeriesSaveError, match="skipped") as refused:
            write()
        assert "Nothing was written to" in str(refused.value), name
        assert folder_files(directory) == files, name
        assert Path(path).read_bytes() == saved, name
    assert not Path(path).with_name("backup.jser").exists()
    assert not Path(path).with_name("other.jser").exists()
    assert series.hidden_dir == str(directory)  # Save As and move did not move it


def assert_outcome(path, series, before, contents, error, shape):
    """The one oracle. Returns "settled" or "unsettled"."""
    directory = Path(series.hidden_dir)
    notes = getattr(error, "__notes__", [])
    if not series.reorderUnsettled():
        assert state(series) == before
        settled = SETTLED_INSERT if shape.startswith("insert") else SETTLED_REORDER
        assert settled in notes
        return "settled"
    # unsettled: the record is there, no section's bytes are gone, and every
    # write refuses with nothing written
    assert (directory / REORDER_RECORD).exists()
    left = section_bytes(directory, series.name)
    assert all(b in left for b in contents)
    assert any("could not confirm that every section file is back" in n for n in notes)
    assert_every_write_refused(series, path)
    return "unsettled"


def interrupt_rename(patch, directory, at, when, broken=None):
    """SIGINT just before or just after the at-th rename in the series folder,
    or with when="fails", that rename fails and moves nothing. From the at-th
    rename on, every lookup (os.lstat) of the target of that rename fails with
    EIO with broken="target", and of every name in the folder with "all"."""
    original, original_lstat = os.rename, os.lstat
    calls = []
    failing = []

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        if len(calls) == at:
            if broken:
                failing.append(Path(dst).name)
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
            failing and isinstance(path, (str, os.PathLike))
            and Path(path).parent == directory
            and (broken == "all" or Path(path).name == failing[0])
        ):
            raise OSError(errno.EIO, "injected lookup failure", path)
        return original_lstat(path, *args, **kwargs)

    patch.setattr(os, "rename", rename)
    patch.setattr(os, "lstat", lstat)
    return calls


class _NoInode:
    """An lstat result from a file system without inode numbers."""

    def __init__(self, result):
        self.st_size, self.st_mtime_ns = result.st_size, result.st_mtime_ns
        self.st_dev, self.st_ino = result.st_dev, 0
        self.st_mode = result.st_mode


def without_inodes(patch, directory):
    """Lookups in the series folder give no inode number, as on FAT."""
    lookup = os.lstat

    def lstat(path, *args, **kwargs):
        result = lookup(path, *args, **kwargs)
        if isinstance(path, (str, os.PathLike)) and Path(path).parent == directory:
            return _NoInode(result)
        return result

    patch.setattr(os, "lstat", lstat)


GRID = [
    (shape, at, when, lookups)
    for shape in SHAPES
    for at in range(1, RENAMES[shape] + 1)
    for when in ("before", "after", "fails")
    for lookups in ("working", "no-inode", "target-fails")
]


@pytest.mark.parametrize(
    "shape, at, when, lookups", GRID, ids=["-".join(map(str, c)) for c in GRID]
)
def test_grid(opened, monkeypatch, sigint, shape, at, when, lookups):
    path, series = opened("gap" if shape == "gap" else "cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    contents = section_bytes(directory, series.name)
    raised = OSError if when == "fails" else KeyboardInterrupt
    with monkeypatch.context() as patch:
        broken = "target" if lookups == "target-fails" else None
        calls = interrupt_rename(patch, directory, at, when, broken)
        if lookups == "no-inode":
            without_inodes(patch, directory)
        with pytest.raises(raised) as caught:
            run(series, shape)
        assert len(calls) >= at
        outcome = assert_outcome(path, series, before, contents, caught.value, shape)
    # what each kind of lookup must give
    if lookups == "working":
        assert outcome == "settled"
    elif lookups == "no-inode":
        assert outcome == "unsettled"
    if outcome == "settled":
        return
    # the next open, with lookups that work again: settled, as before
    series.close()
    assert directory.exists() and (directory / REORDER_RECORD).exists()
    if lookups == "no-inode":
        # still none at the next open: the folder is not opened, and stays
        with monkeypatch.context() as patch:
            without_inodes(patch, directory)
            files = folder_files(directory)
            with pytest.raises(SeriesUnsettledError):
                reopen(path)
            assert folder_files(directory) == files
        return
    reopened = reopen(path)
    try:
        assert reopened.leave_open and not reopened.reorderUnsettled()
        assert {k: v for k, v in state(reopened).items() if k != "current"} == {
            k: v for k, v in before.items() if k != "current"
        }
    finally:
        reopened.close()


LOOKALIKE = [
    (shape, at, side)
    for shape in ("cycle", "insert0")
    for at in (1, RENAMES[shape] // 2, RENAMES[shape] // 2 + 1, RENAMES[shape])
    for side in ("own", "temp", "new")
]


@pytest.mark.parametrize(
    "shape, at, side", LOOKALIKE, ids=["-".join(map(str, c)) for c in LOOKALIKE]
)
def test_lookalike_is_never_taken_for_the_section(opened, tmp_path, monkeypatch, shape, at, side):
    """Another program moves the file aside after the at-th rename and puts a
    file of the same size and time at one of its names: no rename takes it
    for the section, and the series is unsettled until the next open settles it."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    saved = path.read_bytes()
    original = os.rename
    calls = []
    planted = []

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        result = original(src, dst, *args, **kwargs)
        if len(calls) == at:
            moved = Path(dst)
            aside = tmp_path / "aside"
            original(moved, aside)
            if side == "own":
                name = Path(src).name if not Path(src).name.endswith(".temp") else Path(src).name[:-5]
            elif side == "temp":
                name = moved.name if moved.name.endswith(".temp") else moved.name + ".temp"
            else:
                name = moved.name[:-5] if moved.name.endswith(".temp") else moved.name
            fake = directory / name
            if fake.exists():
                original(fake, tmp_path / "occupant")
            fake.write_bytes(aside.read_bytes().replace(b"shapes_", b"SHAPES_"))
            shutil.copystat(aside, fake)
            assert fake.stat().st_size == aside.stat().st_size
            planted.append((name, fake.stat().st_ino))
            raise OSError(errno.EIO, "injected failure after the move", src)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", rename)
        with pytest.raises(OSError):
            run(series, shape)
    name, inode = planted[0]
    # the look-alike is where it was put, under the name it was given
    assert (directory / name).stat().st_ino == inode
    assert series.reorderUnsettled()
    assert_every_write_refused(series, path)
    assert path.read_bytes() == saved
    series.close()
    with pytest.raises(SeriesUnsettledError):
        reopen(path)
    assert (directory / name).stat().st_ino == inode


def test_file_under_two_names_is_not_located(opened, monkeypatch):
    """A rename that leaves the file under both names, then fails: neither
    name is taken to be the file's, and nothing is renamed or removed."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = os.rename
    calls = []

    def rename(src, dst, *args, **kwargs):
        if Path(src).parent != directory:
            return original(src, dst, *args, **kwargs)
        calls.append((Path(src).name, Path(dst).name))
        original(src, dst, *args, **kwargs)
        if len(calls) == 6:
            os.link(dst, src)
            raise OSError(errno.EIO, "injected failure after the move", src)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", rename)
        with pytest.raises(OSError):
            series.reorderSections(dict(MAPS["cycle"]))
    src, dst = calls[5]
    assert (directory / src).samefile(directory / dst)
    assert series.reorderUnsettled()
    assert_every_write_refused(series, path)


def test_file_whose_other_name_cannot_be_checked_is_not_located(opened, monkeypatch):
    """The first rename fails and leaves section 2 under its own name, but a
    lookup of its temporary name fails: that name could hold the file too, so
    it is not taken to be back. The next open, with lookups working, settles."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "fails", broken="target")
        with pytest.raises(OSError):
            series.reorderSections()
        assert series.reorderUnsettled()
        assert series._reorder_unsettled.describe() == "section 2 (s.2 or s.1.temp)"
    series.close()
    again = reopen(path)
    assert not again.reorderUnsettled()
    assert not (directory / REORDER_RECORD).exists()
    again.close()


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("inodes", [True, False])
def test_finished_reorder_and_insert_on_every_drive(opened, monkeypatch, shape, inodes):
    path, series = opened("gap" if shape == "gap" else "cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        if not inodes:
            without_inodes(patch, directory)
        d = run(series, shape)
        assert not series.reorderUnsettled()
        assert not (directory / REORDER_RECORD).exists()
        series.saveJser()
    images = {n: series.loadSection(n).src for n in series.sections}
    series.close()
    reopened = reopen(path)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == images
    finally:
        reopened.close()
    if shape.startswith("insert"):
        assert "new.tif" in images.values()
    else:
        assert sorted(images) == sorted(d.values())


@pytest.mark.parametrize("operation", ["reorder", "insert"])
def test_record_that_cannot_be_written_moves_nothing(opened, monkeypatch, operation):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    write = series_module._atomicWrite

    def full(fp, data):
        if Path(fp).name == REORDER_RECORD:
            raise OSError(errno.ENOSPC, "No space left on device", fp)
        return write(fp, data)

    renames = []
    real = os.rename
    monkeypatch.setattr(series_module, "_atomicWrite", full)
    monkeypatch.setattr(os, "rename", lambda *a, **k: (renames.append(a), real(*a, **k)))
    with pytest.raises(OSError) as caught:
        if operation == "insert":
            series.insertSection(0, "new.tif", 0.001, 0.05)
        else:
            series.reorderSections(dict(MAPS["cycle"]))
    label = "Insert section" if operation == "insert" else "Reorder sections"
    assert str(caught.value) == (
        f"{label} changed no files. PyReconstruct could not write its record of "
        "the section numbers to the working folder: [Errno 28] No space left on "
        f"device: '{directory / REORDER_RECORD}'"
    )
    assert renames == []
    assert not series.reorderUnsettled()
    assert state(series) == before


def test_taken_temporary_name_moves_nothing(opened):
    """A file already under a temporary name can be the only copy of a
    section: nothing moves, and it is left as it is."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    (directory / "s.2.temp").write_bytes(b"left by an earlier run")
    before = state(series)
    with pytest.raises(FileExistsError) as caught:
        series.reorderSections()
    assert str(caught.value) == (
        "Reorder sections changed no files; these names are already in the "
        "series folder: s.2.temp"
    )
    assert (directory / "s.2.temp").read_bytes() == b"left by an earlier run"
    assert not series.reorderUnsettled()
    assert state(series) == before


def test_missing_section_file_moves_nothing(opened, tmp_path):
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    os.rename(directory / "s.3", tmp_path / "s.3")
    before = state(series)
    with pytest.raises(FileNotFoundError) as caught:
        series.reorderSections()
    assert str(caught.value) == (
        "Reorder sections changed no files; these section files are missing: s.3"
    )
    assert not series.reorderUnsettled()
    assert state(series) == before


@pytest.mark.parametrize("when", ["first", "phase-2"])
def test_file_put_at_a_target_is_never_replaced(opened, monkeypatch, when):
    """Another program puts a file at a name a rename is about to use: the
    rename refuses, and that file stays."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    target = directory / ("s.1.temp" if when == "first" else "s.1")
    contents = section_bytes(directory, series.name)
    write = series_module._atomicWrite
    real = os.rename
    renames = []

    def record(fp, data):
        write(fp, data)
        if when == "first" and Path(fp).name == REORDER_RECORD:
            target.write_bytes(b"another program")

    def rename(src, dst, *args, **kwargs):
        result = real(src, dst, *args, **kwargs)
        if Path(src).parent == directory:
            renames.append(Path(dst).name)
            # after the last move to a temporary name, before s.1.temp -> s.1
            if when == "phase-2" and len(renames) == 3:
                target.write_bytes(b"another program")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", record)
        patch.setattr(os, "rename", rename)
        with pytest.raises(FileExistsError, match=f"{target.name} is already in the series folder") as caught:
            series.reorderSections()
    assert target.read_bytes() == b"another program"
    assert not series.reorderUnsettled()
    assert not (directory / REORDER_RECORD).exists()
    assert SETTLED_REORDER in caught.value.__notes__
    if when == "first":
        assert renames == []
    left = section_bytes(directory, series.name)
    left.remove(b"another program")
    assert left == contents
    assert {n: (directory / name).is_file() for n, name in series.sections.items()} == {
        0: True, 2: True, 3: True, 4: True
    }


def test_record_that_cannot_be_removed_leaves_the_series_unsettled(opened, monkeypatch):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    real = os.remove

    def remove(fp, *args, **kwargs):
        if Path(fp).name == REORDER_RECORD:
            raise PermissionError(errno.EACCES, "Permission denied", fp)
        return real(fp, *args, **kwargs)

    monkeypatch.setattr(os, "remove", remove)
    with pytest.raises(OSError, match=f"could not remove {REORDER_RECORD}"):
        series.reorderSections(dict(MAPS["cycle"]))
    assert series.reorderUnsettled()
    monkeypatch.undo()
    assert_every_write_refused(series, path)
    # the next open puts every file back under the numbers the series file has
    before = {n: json.loads(path.read_bytes())["sections"][n]["src"] for n in range(5)}
    series.close()
    reopened = reopen(path)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == before
    finally:
        reopened.close()


def test_record_written_then_an_error_and_not_removable_leaves_the_series_unsettled(opened, monkeypatch):
    """The record reaches the disk, the write still reports an error, and the
    record cannot be removed: no file moved, but a record is left, so the
    series is unsettled until the next open settles it."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    write = series_module._atomicWrite
    real = os.remove
    renames = []
    rename = os.rename

    def written_then_error(fp, data):
        write(fp, data)
        if Path(fp).name == REORDER_RECORD:
            raise OSError(errno.EIO, "Input/output error", fp)

    def remove(fp, *args, **kwargs):
        if Path(fp).name == REORDER_RECORD:
            raise PermissionError(errno.EACCES, "Permission denied", fp)
        return real(fp, *args, **kwargs)

    before = {n: json.loads(path.read_bytes())["sections"][n]["src"] for n in range(5)}
    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", written_then_error)
        patch.setattr(os, "remove", remove)
        patch.setattr(os, "rename", lambda *a, **k: (renames.append(a), rename(*a, **k)))
        with pytest.raises(OSError, match="changed no files"):
            series.reorderSections(dict(MAPS["cycle"]))
    assert renames == []
    assert (directory / REORDER_RECORD).is_file()
    assert series.reorderUnsettled()
    assert_every_write_refused(series, path)
    series.close()
    reopened = reopen(path)
    try:
        assert not (directory / REORDER_RECORD).exists()
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == before
    finally:
        reopened.close()


BAD_RECORDS = {
    "not json": b"{",
    "a list": b"[]",
    "a key more": {"extra": 1},
    "a section as text": {"section": "2"},
    "a section as true": {"section": True},
    "a negative lookup": {"lookup": [1, -2, 3, 4]},
    "a name with a folder": {"names": ["../s.0", "s.2.temp", "s.2"]},
    "a temporary name not of its new name": {"names": ["s.0", "s.3.temp", "s.2"]},
    "an inserted file in a reorder": {"inserted": True},
    "a section twice": "twice",
}


@pytest.mark.parametrize("bad", BAD_RECORDS, ids=list(BAD_RECORDS))
def test_record_is_checked_whole_and_a_bad_one_changes_nothing(opened, bad):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    entry = {"section": 0, "names": ["s.0", "s.2.temp", "s.2"], "lookup": [1, 2, 3, 4], "inserted": False}
    value = BAD_RECORDS[bad]
    if isinstance(value, bytes):
        raw = value
    elif value == "twice":
        raw = json.dumps({"version": 1, "operation": "reorder", "files": [entry, entry]}).encode()
    else:
        raw = json.dumps({"version": 1, "operation": "reorder", "files": [{**entry, **value}]}).encode()
    (directory / REORDER_RECORD).write_bytes(raw)
    series.leave_open = True
    series.close()  # as after a crash: the folder stays
    files = folder_files(directory)
    unsettled = settleWorkingFolder(str(directory))
    assert unsettled is not None and "could not read" in unsettled.describe()
    with pytest.raises(SeriesUnsettledError):
        reopen(path)
    assert folder_files(directory) == files
    # a series built on such a folder refuses every write too
    built = Series(str(directory / "s.ser"), {n: f"s.{n}" for n in range(5)})
    built.jser_fp = str(path)
    assert built.reorderUnsettled()
    assert_every_write_refused(built, path)


def test_close_keeps_the_unsettled_folder_and_drops_its_timer(opened, monkeypatch, sigint):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    (directory / "1700000000").write_bytes(b"")
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 6, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections(dict(MAPS["cycle"]))
    files = folder_files(directory)
    series.close()
    series.close()  # closing again keeps it again
    assert series.closed
    assert folder_files(directory) == files
    assert not (directory / "1700000000").exists()


def test_next_open_waits_for_a_window_that_has_the_folder(opened, monkeypatch, sigint):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 6, "after", broken="all")
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections(dict(MAPS["cycle"]))
    series.close()
    import time
    (directory / str(round(time.time()))).write_bytes(b"")
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError, match="open in another window"):
        reopen(path)
    assert folder_files(directory) == files


def test_messages(opened, monkeypatch, sigint):
    """The text of the refusal, the stop notice and the open question."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        calls = interrupt_rename(patch, directory, 6, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as caught:
            series.reorderSections(dict(MAPS["cycle"]))
        assert len(calls) == 6
    # each section, and those of its three names (own, temporary, new) that
    # hold a file now
    listed = (
        "section 0 (s.2), section 1 (s.0.temp), section 2 (s.2 or s.1.temp), "
        "section 3 (s.4.temp), section 4 (s.3.temp)"
    )
    assert caught.value.__notes__ == [
        "Reorder sections could not confirm that every section file is back "
        f"under its own number. Not confirmed: {listed}."
    ]
    with pytest.raises(SeriesSaveError) as refused:
        series.saveJser()
    assert str(refused.value) == (
        "Save skipped. Reorder sections stopped earlier and these sections are "
        f"not confirmed under their own numbers: {listed}. Nothing was written "
        f"to {path}."
    )
    title, text = series.reorderStoppedText()
    assert title == "Reorder sections stopped"
    assert text == (
        "Reorder sections stopped, and PyReconstruct could not confirm that every "
        "section file is back under its own number.\n\n"
        f"Not confirmed: {listed}.\n\n"
        "A section number could now hold another section's file, so PyReconstruct "
        "will not save this series from its working folder. The series will "
        f"close. The file saved last is unchanged:\n{path}\n\n"
        "The working folder is kept and is checked again the next time this "
        f"series is opened:\n{directory}"
    )
    series.jser_fp = ""
    assert "This series has not been saved yet, so the working folder is its only copy." in (
        series.reorderStoppedText()[1]
    )
    aside = f"{directory}.unsettled-20261218-182000"
    assert series_module.unsettledOpenText(series._reorder_unsettled, aside) == (
        "The last time this series was open, Reorder sections stopped. "
        "PyReconstruct still cannot confirm that every section file in the "
        "working folder is under its own number, so the unsaved version cannot "
        f"be opened.\n\nNot confirmed: {listed}.\n\n"
        "Open the series as it was last saved? The working folder will be "
        f"moved to:\n{aside}"
    )


def test_insert_names_the_new_section(opened, monkeypatch, sigint):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 12, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as caught:
            series.insertSection(0, "new.tif", 0.001, 0.05)
    note = caught.value.__notes__[0]
    assert note.startswith("Insert section could not confirm")
    assert "the new section (s.5 or s.0)" in note
    assert "section 5" not in note
    assert series.reorderStoppedText()[0] == "Insert section stopped"


def test_oracle_rejects_damage(opened, monkeypatch, sigint):
    """The oracle is not satisfied by a state the reorder did not leave: a
    file moved to a temporary name, a stray numbered file, or another current
    section."""
    for damage in ("temporary", "stray", "current"):
        path, series = opened("cycle")
        directory = Path(series.hidden_dir)
        before = state(series)
        contents = section_bytes(directory, series.name)
        with monkeypatch.context() as patch:
            interrupt_rename(patch, directory, 6, "after")
            with pytest.raises(KeyboardInterrupt) as caught:
                series.reorderSections(dict(MAPS["cycle"]))
        assert not series.reorderUnsettled()
        if damage == "temporary":
            os.rename(directory / "s.4", directory / "s.9.temp")
        elif damage == "stray":
            (directory / "s.9").write_bytes(b"extra")
        else:
            series.current_section = 4
        with pytest.raises(AssertionError):
            assert_outcome(path, series, before, contents, caught.value, "cycle")
        series.close()
        shutil.rmtree(directory, ignore_errors=True)


# --- the window ---------------------------------------------------------------


@pytest.fixture
def recorded(monkeypatch):
    """Record the stop notice and script the open question."""
    from PyReconstruct.modules.gui.main import main_window as mw

    seen = {"stop": [], "open": [], "answers": []}
    monkeypatch.setattr(mw, "unsettledStopNotify", lambda parent, title, text: seen["stop"].append((title, text)))

    def ask(parent, title, text):
        seen["open"].append((title, text))
        return seen["answers"].pop(0)

    monkeypatch.setattr(mw, "unsettledOpenNotify", ask)
    return seen


def section_list(window):
    window.field.table_manager.newTable("section")
    return window.field.table_manager.tables["section"][-1]


def select(widget, snum):
    table = widget.table
    table.clearSelection()
    for r in range(table.rowCount()):
        if int(table.item(r, 0).text().split()[0]) == snum:
            table.selectRow(r)
            return
    raise AssertionError(f"row for section {snum} not found")


def unlocked(window):
    """The fixture's sections are locked, and Reorder sections refuses those."""
    for snum in window.series.sections:
        window.series.data["sections"][snum]["locked"] = False
    return window.series


def stop_in_window(window, gui_dialogs, monkeypatch, operation, lookups):
    series = unlocked(window)
    directory = Path(series.hidden_dir)
    widget = section_list(window)
    with monkeypatch.context() as patch:
        # the fourth rename: a file has moved under a temporary name
        interrupt_rename(patch, directory, 4, "fails", broken="all" if lookups == "failing" else None)
        if lookups == "no-inode":
            without_inodes(patch, directory)
        if operation == "insert":
            select(widget, 2)
            gui_dialogs.responses.append((["new.tif", 2, 0.00254, 0.05], True))
            widget.insertSection(before=True)
        else:
            widget.reorderSections()
    return series, directory


@pytest.mark.gui
@pytest.mark.parametrize("operation", ["reorder", "insert"])
def test_window_closes_an_unsettled_series_on_the_spot(
    main_window, gui_dialogs, series_jser, monkeypatch, recorded, operation
):
    window = main_window
    window.series.deleteSections([1])  # Reorder sections has files to move
    window.series.saveJser()
    saved = series_jser.read_bytes()
    series, directory = stop_in_window(window, gui_dialogs, monkeypatch, operation, "no-inode")
    label = "Insert section" if operation == "insert" else "Reorder sections"
    assert [title for title, _ in recorded["stop"]] == [f"{label} stopped"]
    assert "The series will close." in recorded["stop"][0][1]
    assert series.closed and window.series.isWelcomeSeries()
    assert (directory / REORDER_RECORD).exists()
    assert series_jser.read_bytes() == saved
    assert not [p for p in directory.iterdir() if p.name.isdigit()]


@pytest.mark.gui
@pytest.mark.parametrize("answer", [True, False], ids=["open-last-saved", "cancel"])
def test_next_open_asks_and_both_answers_keep_the_folder(
    main_window, gui_dialogs, series_jser, monkeypatch, recorded, answer
):
    window = main_window
    window.series.deleteSections([1])
    window.series.saveJser()
    saved = series_jser.read_bytes()
    images = {
        n: s and os.path.basename(s["src"])
        for n, s in enumerate(json.loads(saved)["sections"])
    }
    series, directory = stop_in_window(window, gui_dialogs, monkeypatch, "reorder", "no-inode")
    files = folder_files(directory)
    recorded["answers"].append(answer)
    with monkeypatch.context() as patch:
        without_inodes(patch, directory)  # still no inode numbers at the next open
        window.openSeries(jser_fp=str(series_jser))
    assert [t for t, _ in recorded["open"]] == ["Reorder sections stopped"]
    aside = recorded["open"][0][1].rsplit("\n", 1)[1]
    if answer:
        # moved aside whole, with its record; the last save is open, in a
        # working folder of its own
        assert folder_files(aside) == files
        assert not (directory / REORDER_RECORD).exists()
        assert Path(aside).name.startswith(f"{directory.name}.unsettled-")
        assert not window.series.isWelcomeSeries()
        opened_images = {n: window.series.loadSection(n).src for n in window.series.sections}
        assert opened_images == {n: src for n, src in images.items() if src}
    else:
        assert folder_files(directory) == files
        assert not Path(aside).exists()
        assert window.series.isWelcomeSeries()
    assert series_jser.read_bytes() == saved


@pytest.mark.gui
def test_next_open_settles_and_offers_the_unsaved_version(
    main_window, gui_dialogs, main_window_dialogs, series_jser, monkeypatch, recorded
):
    """Lookups failed during the reorder and work at the next open: the folder
    settles, and the usual unsaved-version question opens it."""
    window = main_window
    window.series.deleteSections([1])
    window.series.saveJser()
    images = {n: window.series.loadSection(n).src for n in window.series.sections}
    series, directory = stop_in_window(window, gui_dialogs, monkeypatch, "reorder", "failing")
    assert series.closed and (directory / REORDER_RECORD).exists()
    window.openSeries(jser_fp=str(series_jser))
    assert recorded["open"] == []
    assert not (directory / REORDER_RECORD).exists()
    assert {n: window.series.loadSection(n).src for n in window.series.sections} == images
    assert not window.series.reorderUnsettled()


@pytest.mark.gui
def test_window_failure_that_settles_keeps_the_series_open(
    main_window, gui_dialogs, series_jser, monkeypatch, recorded
):
    window = main_window
    window.series.deleteSections([1])
    window.series.saveJser()
    series = unlocked(window)
    numbers = sorted(series.sections)
    directory = Path(series.hidden_dir)
    widget = section_list(window)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 4, "fails")
        with pytest.raises(OSError) as caught:
            widget.reorderSections()
    assert SETTLED_REORDER in caught.value.__notes__
    assert recorded["stop"] == []
    assert window.series is series and not series.closed
    assert sorted(series.sections) == numbers
