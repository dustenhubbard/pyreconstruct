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


from test_store_save import store_mode, store_root, store_save, switch_on  # noqa: F401  (fixtures)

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
#: both notes of an Insert section that settled: the moves, then what became
#: of its new file, once Insert section has looked
SETTLED_INSERT = (
    "Insert section changed nothing. Every section file is back under its own "
    "number.",
    "The new section was removed.",
)


def inserted_bytes(name):
    """The bytes Insert section writes for run()'s new section, written apart
    from any series: what a file under the new section's names must hold."""
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        Section.new(name, 0, "new.tif", 0.001, 0.05, folder)
        return (Path(folder) / f"{name}.0").read_bytes()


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
        "provisional": sorted(p.name for p in directory.glob("*.insert")),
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
    """The one oracle. Returns "settled" or "unsettled".

    Settled: everything as before the reorder. Unsettled: the record is
    there, and judged by it: each section's file is under exactly one of the
    names the record gives it, each file that keeps its name is as it was, no
    other file is in the folder, nothing is there twice (Insert's new file at
    most once, at one of its names), the index, z-traces and current section
    are as before, and every write refuses with nothing written. Insert's new
    file holds the bytes Insert section writes (inserted_bytes), not ones
    read from the folder."""
    directory = Path(series.hidden_dir)
    notes = getattr(error, "__notes__", [])
    if not series.reorderUnsettled():
        assert state(series) == before
        settled = SETTLED_INSERT if shape.startswith("insert") else (SETTLED_REORDER,)
        assert all(note in notes for note in settled)
        return "settled"
    assert (directory / REORDER_RECORD).exists()
    record = json.loads((directory / REORDER_RECORD).read_bytes())
    assert dict(series.sections) == before["sections"]
    assert series.current_section == before["current"]
    assert {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    } == before["ztraces"]
    pattern = re.compile(rf"{re.escape(series.name)}\.\d+(\.temp|\.insert)?")
    left = {p.name: p.read_bytes() for p in directory.iterdir() if pattern.fullmatch(p.name)}
    named = {k["name"] for k in record["kept"]} | {n for f in record["files"] for n in f["names"]}
    assert set(left) <= named
    for kept in record["kept"]:
        assert left.get(kept["name"]) == before["files"][kept["name"]]
    new_bytes = []
    for entry in record["files"]:
        if entry["inserted"]:
            new = inserted_bytes(series.name)
            new_bytes = [left[n] for n in entry["names"] if n in left and left[n] == new]
            assert len(new_bytes) <= 1
            continue
        own = before["files"][entry["names"][0]]
        assert [n for n in entry["names"] if left.get(n) == own] != []
        assert len([n for n in entry["names"] if left.get(n) == own]) == 1
    assert sorted(left.values()) == sorted(contents + new_bytes)
    assert any("could not confirm that every section file is back" in n for n in notes)
    assert_every_write_refused(series, path)
    return "unsettled"


def interrupt_rename(patch, directory, at, when, broken=None):
    """SIGINT just before or just after the at-th rename in the series folder,
    or with when="fails", that rename fails and moves nothing. From the at-th
    rename on, every lookup (os.lstat) of the target of that rename fails with
    EIO with broken="target", and of every name in the folder with "all"."""
    original, original_lstat = series_module._renameNoReplace, os.lstat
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

    patch.setattr(series_module, "_renameNoReplace", rename)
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
    original = series_module._renameNoReplace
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
            os.rename(moved, aside)
            if side == "own":
                name = Path(src).name if not Path(src).name.endswith(".temp") else Path(src).name[:-5]
            elif side == "temp":
                name = moved.name if moved.name.endswith(".temp") else moved.name + ".temp"
            else:
                name = moved.name[:-5] if moved.name.endswith(".temp") else moved.name
            fake = directory / name
            if fake.exists():
                os.rename(fake, tmp_path / "occupant")
            fake.write_bytes(aside.read_bytes().replace(b"shapes_", b"SHAPES_"))
            shutil.copystat(aside, fake)
            assert fake.stat().st_size == aside.stat().st_size
            planted.append((name, fake.stat().st_ino))
            raise OSError(errno.EIO, "injected failure after the move", src)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_renameNoReplace", rename)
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
    original = series_module._renameNoReplace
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
        patch.setattr(series_module, "_renameNoReplace", rename)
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
        assert series._reorder_unsettled.unconfirmed == ["section 2 (s.2 or s.1.temp)"]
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
    real = series_module._renameNoReplace
    monkeypatch.setattr(series_module, "_atomicWrite", full)
    monkeypatch.setattr(series_module, "_renameNoReplace", lambda *a, **k: (renames.append(a), real(*a, **k)))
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
    rename refuses, and that file stays. At a temporary name, every section
    goes back and the series settles. At s.1, a number no section had, the
    file would be read as a section at the next open: the record stays."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    target = directory / ("s.1.temp" if when == "first" else "s.1")
    contents = section_bytes(directory, series.name)
    write = series_module._atomicWrite
    real = series_module._renameNoReplace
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
        patch.setattr(series_module, "_renameNoReplace", rename)
        with pytest.raises(FileExistsError, match=f"{target.name} is already in the series folder") as caught:
            series.reorderSections()
    assert target.read_bytes() == b"another program"
    if when == "first":
        assert not series.reorderUnsettled()
        assert not (directory / REORDER_RECORD).exists()
        assert SETTLED_REORDER in caught.value.__notes__
        assert renames == []
    else:
        assert series.reorderUnsettled()
        assert (directory / REORDER_RECORD).exists()
        assert caught.value.__notes__ == [
            "Reorder sections could not confirm that every section file is back "
            "under its own number. Not confirmed: s.1 (a file PyReconstruct did "
            "not expect there)."
        ]
        assert_every_write_refused(series, path)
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
    rename = series_module._renameNoReplace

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
        patch.setattr(series_module, "_renameNoReplace", lambda *a, **k: (renames.append(a), rename(*a, **k)))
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


def _entry(section, own, new, inserted=False):
    # each section's file its own inode number
    return {
        "section": section, "names": [own, f"{new}.temp", new],
        "lookup": [1, 100 + section, 3, 4], "inserted": inserted,
    }


def _kept(section, name):
    return {"section": section, "name": name, "lookup": [1, 100 + section, 3, 4]}


def _no_inode(entry):
    return {**entry, "lookup": [1, 0, 3, 4]}


def _record(operation="reorder", files=None, kept=None, **changed):
    record = {
        "version": 2, "operation": operation,
        "files": [_entry(0, "s.0", "s.2")] if files is None else files,
        "kept": [] if kept is None else kept,
    }
    record.update(changed)
    return json.dumps(record).encode()


# each a record that is not one a Reorder sections or Insert section writes
BAD_RECORDS = {
    "not json": b"{",
    "a list": b"[]",
    # on Python 3.11 json.loads raises RecursionError here, not ValueError
    "nested too deep": b"[" * 100000 + b"]" * 100000,
    "a key more": _record(extra=1),
    "no kept files": json.dumps({"version": 2, "operation": "reorder", "files": [_entry(0, "s.0", "s.2")]}).encode(),
    "an older version": _record(version=1),
    "an operation as a list": _record(operation=[]),
    "an operation as an object": _record(operation={}),
    "files as an object": _record(files={}),
    "a section as text": _record(files=[{**_entry(0, "s.0", "s.2"), "section": "2"}]),
    "a section as true": _record(files=[{**_entry(0, "s.0", "s.2"), "section": True}]),
    "a negative lookup": _record(files=[{**_entry(0, "s.0", "s.2"), "lookup": [1, -2, 3, 4]}]),
    "a name with a folder": _record(files=[_entry(0, "../s.0", "s.2")]),
    "a name as a list": _record(files=[{**_entry(0, "s.0", "s.2"), "names": [["s.0"], "s.2.temp", "s.2"]}]),
    "a temporary name not of its new name": _record(
        files=[{**_entry(0, "s.0", "s.2"), "names": ["s.0", "s.3.temp", "s.2"]}]
    ),
    "an own name of another section": _record(files=[_entry(0, "s.1", "s.2")]),
    "a kept name of another section": _record(kept=[_kept(1, "s.3")]),
    "an inserted file in a reorder": _record(files=[_entry(0, "s.0.insert", "s.2", True)]),
    "a section twice": _record(files=[_entry(0, "s.0", "s.2"), _entry(0, "s.0", "s.2")]),
    "a moved section also kept": _record(kept=[_kept(0, "t.0")]),
    "a kept file under a moved file's name": _record(kept=[_kept(2, "s.2")]),
    "two sections sent to one number": _record(kept=[_kept(2, "t.2")]),
    "an insert with no new section": _record(operation="insert"),
    "an insert with two new sections": _record(operation="insert", files=[
        _entry(0, "s.0", "s.1"), _entry(2, "s.2.insert", "s.0", True), _entry(3, "s.3.insert", "s.5", True),
    ]),
    "a new section that is not after the last": _record(operation="insert", files=[
        _entry(0, "s.0.insert", "s.2", True),
    ], kept=[_kept(1, "s.1")]),
    "a new section under a section number": _record(operation="insert", files=[
        _entry(2, "s.2", "s.0", True), _entry(0, "s.0", "s.1"), _entry(1, "s.1", "s.2"),
    ]),
    "an insert that moves a section it does not make room for": _record(operation="insert", files=[
        _entry(2, "s.2.insert", "s.0", True), _entry(0, "s.0", "s.5"),
    ], kept=[_kept(1, "s.1")]),
    # the new file is one this insert created: never one of the index's files
    "a new section with the lookup of a section": _record(operation="insert", files=[
        _entry(0, "s.0", "s.1"), {**_entry(1, "s.1.insert", "s.0", True), "lookup": [1, 100, 3, 4]},
    ]),
    "two sections with one lookup": _record(files=[
        _entry(0, "s.0", "s.2"), {**_entry(1, "s.1", "s.0"), "lookup": [1, 100, 3, 4]},
    ]),
    "a kept section with the lookup of a moved one": _record(kept=[{**_kept(1, "s.1"), "lookup": [1, 100, 3, 4]}]),
    # new names are `<series>.<number>`, written as PyReconstruct writes them
    "new names of two series": _record(files=[_entry(0, "s.0", "s.2"), _entry(1, "s.1", "t.0")]),
    "a kept name of another series": _record(kept=[_kept(3, "t.3")]),
    "a new number with a leading zero": _record(files=[_entry(0, "s.0", "s.02")]),
    "a new number in other digits": _record(files=[_entry(0, "s.0", "s.\u0662")]),
    "a name the file system cannot take": _record(files=[_entry(0, "\ud800.0", "s.2")]),
}


def test_a_record_an_insert_or_reorder_writes_is_read():
    """The checks above refuse only what is wrong: these pass them."""
    for raw in (
        _record(),
        # an own name of another series moves to the series' own name
        _record(files=[_entry(0, "s.0", "s.2"), _entry(1, "t.1", "s.1")], kept=[_kept(3, "s.3")]),
        # a drive with no inode numbers: no lookup to tell two files apart
        _record(files=[_no_inode(_entry(0, "s.0", "s.2"))], kept=[_no_inode(_kept(1, "s.1"))]),
        # Insert section at 0 of 0, 1: both move up, the new one to 0
        _record(operation="insert", files=[
            _entry(0, "s.0", "s.1"), _entry(1, "s.1", "s.2"), _entry(2, "s.2.insert", "s.0", True),
        ]),
        # at 5, past the last: only the new one moves
        _record(operation="insert", files=[_entry(2, "s.2.insert", "s.5", True)],
                kept=[_kept(0, "s.0"), _kept(1, "s.1")]),
    ):
        record = series_module._ReorderRecord._parse(raw)
        record._check()


@pytest.mark.parametrize("bad", BAD_RECORDS, ids=list(BAD_RECORDS))
def test_record_is_checked_whole_and_a_bad_one_changes_nothing(opened, bad):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    (directory / REORDER_RECORD).write_bytes(BAD_RECORDS[bad])
    series.leave_open = True
    series.close()  # as after a crash: the folder stays
    files = folder_files(directory)
    unsettled = settleWorkingFolder(str(directory))
    assert unsettled is not None and "could not read" in unsettled.explain()
    assert not unsettled.in_use
    with pytest.raises(SeriesUnsettledError):
        reopen(path)
    # nothing changed: the settle only made the empty file it locks
    assert folder_files(directory) == {**files, series_module._RECORD_LOCK: b""}
    # a series built on such a folder refuses every write too
    built = Series(str(directory / "s.ser"), {n: f"s.{n}" for n in range(5)})
    built.jser_fp = str(path)
    assert built.reorderUnsettled()
    assert_every_write_refused(built, path)


def test_insert_record_with_its_roles_swapped_deletes_nothing(opened, monkeypatch, sigint):
    """A real record of a stopped Insert section, with the new file's flag
    moved to an existing section: no file is removed or moved, and the only
    copy of an edit stays."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    section = series.loadSection(0)
    section.thickness = 0.123456789
    section.save()
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "after", broken="all")
        with pytest.raises(KeyboardInterrupt):
            series.insertSection(0, "probe.tif", 0.01, 0.05)
    series.close()
    record = json.loads((directory / REORDER_RECORD).read_bytes())
    assert [f["section"] for f in record["files"] if f["inserted"]] == [5]
    for entry in record["files"]:
        entry["inserted"] = entry["section"] == 0
    (directory / REORDER_RECORD).write_text(json.dumps(record))
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError, match="could not read its record"):
        reopen(path)
    assert folder_files(directory) == files
    assert [n for n, b in files.items() if b"0.123456789" in b] == ["s.1.temp"]


def test_close_keeps_the_unsettled_folder_and_drops_its_timer(opened, monkeypatch, sigint):
    """Close keeps the folder and removes only this window's own timer file
    (FieldWidget.markTime names it); closing again changes nothing."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    (directory / "1700000000").write_bytes(b"")
    series.heartbeat = "1700000000"  # as the window's field does
    (directory / "1700000005").write_bytes(b"")  # another window's
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 6, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections(dict(MAPS["cycle"]))
    files = folder_files(directory)
    series.close()
    assert not (directory / "1700000000").exists()
    assert (directory / "1700000005").exists()
    (directory / "1700000001").write_bytes(b"")  # a later window's
    series.close()  # closing again changes nothing
    assert series.closed
    assert folder_files(directory) == files
    assert (directory / "1700000001").exists()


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
    assert "the new section (s.0)" in note
    assert "section 5" not in note
    assert series.reorderStoppedText()[0] == "Insert section stopped"


def test_oracle_rejects_damage(opened, monkeypatch, sigint):
    """The oracle is not satisfied by a state the reorder did not leave, when
    the reorder settled: a file moved to a temporary name, a stray numbered
    file, or another current section."""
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


UNSETTLED_DAMAGE = ("current", "ztrace", "kept-moved", "kept-changed", "duplicate", "elsewhere", "stray")


@pytest.mark.parametrize("damage", UNSETTLED_DAMAGE)
def test_oracle_rejects_damage_when_unsettled(opened, monkeypatch, sigint, damage):
    """The same when the reorder left the series unsettled: the oracle judges
    by the record, so a file that is not where the record puts it, a file
    that keeps its name but changed, a file twice, a stray file, or another
    current section or z-trace fails it."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    before = state(series)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "after")
        without_inodes(patch, directory)
        with pytest.raises(KeyboardInterrupt) as caught:
            series.reorderSections()
    assert series.reorderUnsettled()
    # undamaged, it passes
    assert assert_outcome(path, series, before, contents, caught.value, "gap") == "unsettled"
    if damage == "current":
        series.current_section = 4
    elif damage == "ztrace":
        trace = next(iter(series.ztraces.values()))
        trace.points = trace.points[1:]
    elif damage == "kept-moved":
        # section 0 keeps its number: moved to a temporary name no move uses
        os.rename(directory / "s.0", directory / "s.9.temp")
    elif damage == "kept-changed":
        (directory / "s.0").write_bytes(b"changed")
    elif damage == "duplicate":
        shutil.copyfile(directory / "s.3", directory / "s.2.temp")
    elif damage == "elsewhere":
        # section 2's file, moved by the first rename, put under section 3's
        # temporary name and its own taken by a copy of nothing
        os.rename(directory / "s.1.temp", directory / "s.2.temp")
    else:
        (directory / "s.9").write_bytes(b"extra")
    with pytest.raises(AssertionError):
        assert_outcome(path, series, before, contents, caught.value, "gap")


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


# --- a signal between any two steps -------------------------------------------

#: the functions a reorder or insert runs through, from the guard check to
#: the record's removal and the series file's write
STEPS = (
    "insertSection", "_reorderSections", "_recordMoves", "_moveFiles",
    "saveAfterRenumbering", "_removeRecord", "_renameNoReplace", "_atomicWrite", "new",
)


def _step_codes():
    codes = {getattr(Series, name).__code__ for name in STEPS if hasattr(Series, name)}
    codes.add(series_module._renameNoReplace.__code__)
    codes.add(series_module._atomicWrite.__code__)
    codes.add(Section.new.__code__)
    return codes


def _lines_run(series, shape):
    """How many lines of STEPS a reorder or insert of this shape runs."""
    import sys
    codes = _step_codes()
    count = [0]

    def trace(frame, event, arg):
        if frame.f_code in codes:
            if event == "line":
                count[0] += 1
            return trace
        return None

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        run(series, shape)
    finally:
        sys.settrace(previous)
    return count[0]


def _interrupt_at_line(series, shape, at):
    """Run the shape with SIGINT raised at its at-th line of STEPS."""
    import sys
    codes = _step_codes()
    count = [0]

    def trace(frame, event, arg):
        if frame.f_code in codes:
            if event == "line":
                count[0] += 1
                if count[0] == at:
                    signal.raise_signal(signal.SIGINT)
            return trace
        return None

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        run(series, shape)
    except KeyboardInterrupt:
        return True
    finally:
        sys.settrace(previous)
    return False


def _images(path):
    return [s and s["src"] for s in json.loads(Path(path).read_bytes())["sections"]]


@pytest.mark.parametrize("shape", ["cycle", "insert0", "insert_gap"])
def test_a_signal_at_any_line_never_saves_a_section_under_another_number(tmp_path, sigint, shape):
    """SIGINT at each line the operation runs, inside a step or between two:
    either nothing changed and Save works, the operation finished and Save
    works, or the series is unsettled, every write refuses, Close keeps the
    folder, and the next open puts every file back. Save never writes a
    section under another's number, and no section is ever dropped."""
    # how many lines, on a copy
    probe = tmp_path / "probe"
    probe.mkdir()
    shutil.copyfile(FIXTURE, probe / "s.jser")
    series = reopen(probe / "s.jser")
    series.current_section = 2
    series.saveJser()
    total = _lines_run(series, shape)
    series.saveJser()
    finished = _images(probe / "s.jser")
    series.close()
    assert total > 20
    outcomes = set()
    for at in range(1, total + 1):
        folder = tmp_path / str(at)
        folder.mkdir()
        path = folder / "s.jser"
        shutil.copyfile(FIXTURE, path)
        series = reopen(path)
        series.current_section = 2
        series.saveJser()
        original = _images(path)
        directory = Path(series.hidden_dir)
        interrupted = _interrupt_at_line(series, shape, at)
        assert interrupted, at
        if series.reorderUnsettled():
            outcomes.add("unsettled")
            assert (directory / REORDER_RECORD).exists(), at
            for write in (series.saveJser, series.save, series.saveToStore):
                with pytest.raises(SeriesSaveError, match="skipped"):
                    write()
            assert _images(path) == original, at
            series.close()
            assert directory.is_dir(), at
            reopened = reopen(path)
            try:
                assert not reopened.reorderUnsettled(), at
                reopened.saveJser()
            finally:
                reopened.close()
            assert _images(path) == original, at
        else:
            series.saveJser()
            saved = _images(path)
            assert saved in (original, finished), (at, saved)
            outcomes.add("nothing" if saved == original else "finished")
            series.close()
            reopened = reopen(path)
            try:
                assert _images(path) == saved
                assert [reopened.loadSection(n).src for n in sorted(reopened.sections)] == [
                    s for s in saved if s
                ], at
            finally:
                reopened.close()
        assert not list(directory.parent.glob(".s.unsettled-*")), at
    # the grid reached all three outcomes
    assert outcomes == {"nothing", "finished", "unsettled"}


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
@pytest.mark.parametrize("step", ["before-record", "_moveFiles", "_removeRecord"])
@pytest.mark.parametrize("shape", ["insert0", "insert_gap", "cycle"])
def test_a_process_killed_at_a_step_reopens_with_every_section(opened, shape, step):
    """The process is killed as it enters a step: before the record (after
    Insert wrote its new file), with the record and no file moved, and with
    every file moved and the record still there. The next open has every
    original section under its own number, and no extra one."""
    import sys
    path, series = opened("cycle")
    original = _images(path)
    directory = Path(series.hidden_dir)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the child dies
        target = "_recordMoves" if step == "before-record" else step

        def trace(frame, event, arg):
            if event == "call" and frame.f_code.co_name == target and frame.f_code.co_filename == series_module.__file__:
                os.kill(os.getpid(), signal.SIGKILL)
            return None

        sys.settrace(trace)
        try:
            run(series, shape)
        finally:
            os._exit(1)
    _, status = os.waitpid(pid, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
    if step == "before-record":
        assert (directory / "s.5.insert").exists() == shape.startswith("insert")
        assert not (directory / REORDER_RECORD).exists()
    else:
        assert (directory / REORDER_RECORD).exists()
    series.leave_open = True
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        assert [reopened.loadSection(n).src for n in range(5)] == original
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


def test_insert_writes_its_new_file_only_where_none_is(opened):
    """A file under the new file's name is the only copy of something: the
    insert changes nothing."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    (directory / "s.5.insert").write_bytes(b"only copy")
    before = state(series)
    with pytest.raises(FileExistsError, match="s.5.insert is already in the series folder"):
        series.insertSection(0, "new.tif", 0.001, 0.05)
    assert (directory / "s.5.insert").read_bytes() == b"only copy"
    assert not series.reorderUnsettled()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


def test_insert_whose_record_and_new_file_cannot_be_removed_adds_no_section(opened, monkeypatch):
    """The record cannot be written and the new file cannot be removed: the
    file is not under a section number, so no open takes it for a section."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    write, remove = series_module._atomicWrite, os.remove

    def full(fp, *args):
        if Path(fp).name == REORDER_RECORD:
            raise OSError(errno.ENOSPC, "No space left on device", fp)
        return write(fp, *args)

    def locked(fp, *args, **kwargs):
        if Path(fp).name == "s.5.insert":
            raise PermissionError(errno.EACCES, "Permission denied", fp)
        return remove(fp, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", full)
        patch.setattr(os, "remove", locked)
        with pytest.raises(OSError, match="changed no files") as caught:
            series.insertSection(0, "probe.tif", 0.01, 0.05)
    # one note, naming the file once; none that says it was removed
    assert caught.value.__notes__ == [
        f"A file is left at {directory / 's.5.insert'}. It is not part of the "
        "series, and Insert section will not start while that name is taken."
    ]
    assert not series.reorderUnsettled()
    assert sorted(series.sections) == [0, 1, 2, 3, 4]
    series.saveJser()
    assert _images(path) == original
    series.leave_open = True
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


# --- a window may have the folder ---------------------------------------------


def test_a_folder_that_cannot_be_listed_is_not_settled(opened, monkeypatch, sigint):
    """Whether a window has the folder open cannot be told: nothing in it is
    renamed or removed, and the open is refused."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "after", broken="all")
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections()
    series.close()
    files = folder_files(directory)
    real = os.listdir
    failed = []

    def listdir(folder="."):
        if Path(folder) == directory and not failed:
            failed.append(folder)
            raise OSError(errno.EIO, "Input/output error", folder)
        return real(folder)

    with monkeypatch.context() as patch:
        patch.setattr(os, "listdir", listdir)
        with pytest.raises(SeriesUnsettledError, match="could not read the working folder") as caught:
            reopen(path)
    assert failed and caught.value.unsettled.in_use
    assert folder_files(directory) == files
    # once it can be listed, the next open settles it
    again = reopen(path)
    assert not again.reorderUnsettled()
    again.close()


# --- a file another program puts at a target ----------------------------------


def test_rename_never_replaces_a_file(tmp_path):
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"a")
    dst.write_bytes(b"b")
    with pytest.raises(FileExistsError):
        series_module._renameNoReplace(str(src), str(dst))
    assert src.read_bytes() == b"a" and dst.read_bytes() == b"b"
    dst.unlink()
    series_module._renameNoReplace(str(src), str(dst))
    assert not src.exists() and dst.read_bytes() == b"a"


@pytest.mark.skipif(series_module._NO_REPLACE is None, reason="no rename that refuses a taken name here")
def test_the_system_rename_refuses_a_taken_name_by_itself(tmp_path, monkeypatch):
    """With no lookup before it and no os.rename, the system's rename alone
    refuses a taken target, so a file created after any check stays."""
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"a")
    dst.write_bytes(b"another program")

    def unused(*args, **kwargs):
        raise AssertionError("not the system's own rename")

    monkeypatch.setattr(os, "lstat", unused)
    monkeypatch.setattr(os, "rename", unused)
    with pytest.raises(FileExistsError):
        series_module._renameNoReplace(str(src), str(dst))
    monkeypatch.undo()
    assert dst.read_bytes() == b"another program" and src.read_bytes() == b"a"


@pytest.mark.skipif(series_module._NO_REPLACE is None, reason="no rename that refuses a taken name here")
@pytest.mark.parametrize("where", ["settle", "move"])
def test_a_file_put_at_a_target_after_its_check_stays(opened, monkeypatch, sigint, where):
    """Another program creates a file at a name right after it was checked
    free: neither the moves nor _settle replace it, and the series is
    unsettled until it is gone."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    if where == "settle":
        with monkeypatch.context() as patch:
            interrupt_rename(patch, directory, 1, "after", broken="all")
            with pytest.raises(KeyboardInterrupt):
                series.reorderSections()
        series.close()
        target = directory / "s.2"
        check = series_module._taken

        def checked(name):
            result = check(name)
            if Path(name) == target and result is False:
                with open(name, "xb") as f:
                    f.write(b"another program")
            return result

        monkeypatch.setattr(series_module, "_taken", checked)
        unsettled = settleWorkingFolder(str(directory))
        assert unsettled is not None and not unsettled.in_use
        assert target.read_bytes() == b"another program"
        assert (directory / REORDER_RECORD).exists()
        assert (directory / "s.1.temp").exists()
    else:
        target = directory / "s.1"
        lookup = os.lstat

        def late(name, *args, **kwargs):
            try:
                return lookup(name, *args, **kwargs)
            finally:
                if Path(name) == target and not target.exists() and (directory / "s.1.temp").exists():
                    target.write_bytes(b"another program")

        with monkeypatch.context() as patch:
            patch.setattr(os, "lstat", late)
            with pytest.raises(FileExistsError, match="s.1 is already in the series folder"):
                series.reorderSections()
        assert target.read_bytes() == b"another program"
        # every section file is still there, under one name or another
        assert len(section_bytes(directory, series.name)) == 5


# --- a section that keeps its number ------------------------------------------


def test_a_missing_section_that_keeps_its_number_stops_the_reorder(opened, tmp_path):
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    os.rename(directory / "s.0", tmp_path / "s.0")
    before = state(series)
    with pytest.raises(FileNotFoundError, match="missing: s.0"):
        series.reorderSections()
    assert state(series) == before
    assert not series.reorderUnsettled()


@pytest.mark.parametrize("damage", ["missing", "replaced"])
def test_a_record_is_not_cleared_while_a_kept_section_is_not_there(opened, monkeypatch, sigint, tmp_path, damage):
    """After a stop, the section that kept its number goes missing or is
    replaced: every moved file goes back, but the record stays, and the
    folder is not opened."""
    path, series = opened("gap")
    series.current_section = 0
    series.saveJser()
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "after", broken="all")
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections()
    series.close()
    if damage == "missing":
        os.rename(directory / "s.0", tmp_path / "held")
    else:
        data = (directory / "s.0").read_bytes()
        os.rename(directory / "s.0", tmp_path / "held")
        (directory / "s.0").write_bytes(data)
    with pytest.raises(SeriesUnsettledError, match="section 0"):
        reopen(path)
    assert (directory / REORDER_RECORD).exists()
    assert (directory / "s.2").exists() and not (directory / "s.1.temp").exists()
    assert json.loads(path.read_bytes())["sections"][0] is not None


# --- the store's Save at close -------------------------------------------------


def test_an_unsettled_close_writes_no_jser_and_keeps_the_stores_save(
    switch_on, store_mode, opened, monkeypatch, sigint  # noqa: F811
):
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    section = series.loadSection(1)
    section.thickness = 0.9876
    section.save()
    assert series.saveToStore() and store_save.ahead(series)
    saved = path.read_bytes()
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "after", broken="target")
        with pytest.raises(KeyboardInterrupt):
            series.reorderSections(dict(MAPS["cycle"]))
    assert series.reorderUnsettled()
    write = series_module._atomicWrite

    def blocked(fp, *args, **kwargs):
        if Path(fp) == path:
            raise OSError(errno.ENOSPC, "No space left on device", fp)
        return write(fp, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", blocked)
        series.close()
    assert series.closed
    assert path.read_bytes() == saved
    assert (directory / REORDER_RECORD).exists()
    # the next open settles the folder and opens the store's Save
    reopened = reopen(path)
    try:
        assert reopened.loadSection(1).thickness == 0.9876
        # the store still holds its Save, which the .jser lacks
        assert store_save.ahead(reopened)
    finally:
        reopened.close()


# --- a name for the folder set aside -----------------------------------------


def test_the_aside_name_fits_a_long_series_name(tmp_path):
    hidden = tmp_path / ("." + "a" * 240)
    hidden.mkdir()
    aside = series_module.unsettledAside(str(hidden))
    assert len(os.fsencode(Path(aside).name)) <= 255
    assert Path(aside).parent == tmp_path
    assert ".unsettled-" in Path(aside).name and Path(aside).name.startswith(".aaa")
    os.mkdir(aside)
    second = series_module.unsettledAside(str(hidden))
    assert second != aside and len(os.fsencode(Path(second).name)) <= 255


def test_an_aside_name_a_lookup_cannot_check_stops_the_search(tmp_path, monkeypatch):
    """A name beside the working folder whose lookup fails is not taken for a
    free one, nor passed over for the next: the search stops with EIO."""
    hidden = tmp_path / ".s"
    hidden.mkdir()
    asked = []

    def unknown(path):
        asked.append(path)
        return None

    monkeypatch.setattr(series_module, "_taken", unknown)
    with pytest.raises(OSError) as raised:
        series_module.unsettledAside(str(hidden))
    assert raised.value.errno == errno.EIO
    assert len(asked) == 1


# --- the window: the next open --------------------------------------------------


@pytest.mark.gui
def test_window_leaves_a_folder_another_window_may_have(
    main_window, gui_dialogs, main_window_dialogs, series_jser, monkeypatch, recorded
):
    """At the next open, whether another window has the folder cannot be
    ruled out: nothing in it is settled or moved, and no question is asked."""
    window = main_window
    window.series.deleteSections([1])
    window.series.saveJser()
    series, directory = stop_in_window(window, gui_dialogs, monkeypatch, "reorder", "failing")
    files = folder_files(directory)
    reason = "This series is open in another window, and a reorder there has not finished."
    monkeypatch.setattr(series_module, "_openElsewhere", lambda folder: reason)
    window.openSeries(jser_fp=str(series_jser))
    assert recorded["open"] == []
    assert any(reason in n and "Nothing in its working folder was changed" in n for n in main_window_dialogs.notices)
    assert folder_files(directory) == files
    assert window.series.isWelcomeSeries()


@pytest.mark.gui
def test_window_closes_an_unsettled_series_whose_store_is_ahead(
    switch_on, store_mode, main_window, gui_dialogs, main_window_dialogs, monkeypatch, recorded  # noqa: F811
):
    """The store holds a Save the .jser lacks, and the .jser cannot be
    written: the series still closes, the .jser is not written, and the
    store keeps its Save."""
    window = main_window
    series = window.series
    series.deleteSections([1])
    series.saveJser()
    section = series.loadSection(4)
    section.thickness = 0.777
    section.save()
    assert series.saveToStore() and store_save.ahead(series)
    saved = Path(series.jser_fp).read_bytes()
    write = series_module._atomicWrite

    def blocked(fp, *args, **kwargs):
        if Path(fp) == Path(series.jser_fp):
            raise OSError(errno.ENOSPC, "No space left on device", fp)
        return write(fp, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", blocked)
        stopped, directory = stop_in_window(window, gui_dialogs, patch, "reorder", "no-inode")
    assert stopped is series
    assert [t for t, _ in recorded["stop"]] == ["Reorder sections stopped"]
    assert series.closed and window.series is not series and window.series.isWelcomeSeries()
    assert Path(series.jser_fp).read_bytes() == saved
    assert (directory / REORDER_RECORD).exists()


@pytest.mark.gui
def test_window_asks_once_for_a_long_series_name(
    tmp_path, main_window, main_window_dialogs, recorded, monkeypatch
):
    """A series name near the longest a file name can be: the folder set
    aside still gets a name, and the question is asked."""
    path = tmp_path / ("a" * 232 + ".jser")
    shutil.copyfile(FIXTURE, path)
    series = reopen(path)
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 2, "fails")
        without_inodes(patch, directory)
        with pytest.raises(OSError):
            series.reorderSections(dict(MAPS["cycle"]))
    series.close()
    recorded["answers"].append(False)
    with monkeypatch.context() as patch:
        without_inodes(patch, directory)
        main_window._recoverUnsavedSeries(str(path))
    assert len(recorded["open"]) == 1
    aside = recorded["open"][0][1].rsplit("\n", 1)[1]
    assert Path(aside).parent == tmp_path and len(os.fsencode(Path(aside).name)) <= 255
    assert (directory / REORDER_RECORD).is_file()


@pytest.mark.gui
def test_window_reads_a_folder_with_no_record_once(
    tmp_path, main_window, main_window_dialogs, monkeypatch
):
    """An ordinary leftover working folder: listed once, not settled."""
    path = tmp_path / "other.jser"
    shutil.copyfile(FIXTURE, path)
    left = reopen(path)
    left.leave_open = True
    left.close()
    scans = []
    scan = main_window._scanHiddenSeriesDir
    monkeypatch.setattr(main_window, "_scanHiddenSeriesDir", lambda d: (scans.append(d), scan(d))[1])
    settles = []
    from PyReconstruct.modules.gui.main import main_window as mw
    monkeypatch.setattr(mw, "settleWorkingFolder", lambda d: settles.append(d))
    main_window._recoverUnsavedSeries(str(path))
    assert len(scans) == 1 and settles == []


# --- Close, and every series open on the folder -------------------------------


def _stopped(series, monkeypatch, edit=None):
    """A reorder of the cycle that fails at its second rename with every
    lookup failing: the series is unsettled. `edit` is first saved into
    section 0, so the working folder holds its only copy."""
    directory = Path(series.hidden_dir)
    if edit is not None:
        section = series.loadSection(0)
        section.thickness = edit
        section.save()
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 2, "fails", "all")
        with pytest.raises(OSError):
            series.reorderSections(dict(MAPS["cycle"]))
    assert series.reorderUnsettled() and (directory / REORDER_RECORD).is_file()
    return directory


def _failing_lookup(patch, target):
    """Every lookup (os.stat, os.lstat) of `target` fails with EIO."""
    for name in ("stat", "lstat"):
        real = getattr(os, name)

        def check(path, *args, _real=real, **kwargs):
            if isinstance(path, (str, os.PathLike)) and Path(path) == target:
                raise OSError(errno.EIO, "injected lookup failure", path)
            return _real(path, *args, **kwargs)

        patch.setattr(os, name, check)


@pytest.mark.parametrize("fault", ["none", "folder", "folder-once", "record"])
def test_close_of_an_unsettled_series_always_keeps_the_folder(opened, monkeypatch, fault):
    """A lookup of the folder or of the record that fails during Close never
    sends an unsettled series into the ordinary close, which removes the
    folder with the only copy of an edit. With "folder-once" only the first
    check that the folder is a folder says no, and a later one says yes."""
    path, series = opened("cycle")
    directory = _stopped(series, monkeypatch, edit=0.23456789)
    files = folder_files(directory)
    assert b"0.23456789" not in path.read_bytes()
    assert any(b"0.23456789" in data for data in files.values())
    with monkeypatch.context() as patch:
        if fault == "folder-once":
            isdir = os.path.isdir
            answers = [False]

            def once(path):
                if Path(path) == directory and answers:
                    return answers.pop()
                return isdir(path)

            patch.setattr(os.path, "isdir", once)
        elif fault != "none":
            _failing_lookup(patch, directory if fault == "folder" else directory / REORDER_RECORD)
        series.close()
    assert series.closed
    assert folder_files(directory) == files


def test_a_record_another_series_left_stops_this_one_too(opened, monkeypatch, sigint):
    """Two series opened on one working folder: once one stops and leaves its
    record, the other refuses every write and its Close keeps the folder.
    The next open puts every section back."""
    path, series = opened("cycle")
    original = _images(path)
    other = reopen(path)
    directory = Path(series.hidden_dir)
    assert other.hidden_dir == series.hidden_dir
    assert not series.reorderUnsettled()
    import sys

    def stop(frame, event, arg):
        # just after the last rename: every file moved, the record kept
        if frame.f_code is Series._moveFiles.__code__ and event == "return":
            signal.raise_signal(signal.SIGINT)
        return stop

    previous = sys.gettrace()
    sys.settrace(stop)
    try:
        with pytest.raises(KeyboardInterrupt):
            other.insertSection(0, "new.tif", 0.001, 0.05)
    finally:
        sys.settrace(previous)
    assert other.reorderUnsettled()
    with pytest.raises(SeriesSaveError):
        other.saveJser()
    other.close()
    assert (directory / REORDER_RECORD).is_file()
    assert series.reorderUnsettled()
    assert series.reorderStoppedText()[0] == "Insert section stopped"
    assert_every_write_refused(series, path)
    series.close()
    assert (directory / REORDER_RECORD).is_file()
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


def test_a_record_a_lookup_cannot_check_counts_as_one(opened, monkeypatch):
    """With no record in this series' own steps, a lookup of the record that
    fails still refuses every write."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        _failing_lookup(patch, directory / REORDER_RECORD)
        assert series.reorderUnsettled()
        with pytest.raises(SeriesSaveError, match="could not check the working folder"):
            series.saveJser()
    assert not series.reorderUnsettled()


def test_closing_again_leaves_a_later_window_alone(opened, monkeypatch):
    """A series closed unsettled, the folder opened again in the same second,
    so its timer has the first one's name: closing the first series again
    removes nothing."""
    import time
    path, series = opened("cycle")
    directory = _stopped(series, monkeypatch)
    timer = directory / str(round(time.time()))
    timer.touch()
    series.heartbeat = timer.name  # as the window's field does
    series.close()
    assert not timer.exists()
    reopened = reopen(path)
    try:
        timer.touch()  # the next window's
        series.close()
        assert timer.exists() and not reopened.closed
        assert series_module._openElsewhere(str(directory)) is not None
    finally:
        reopened.close()


@pytest.mark.parametrize("fault", ["none", "folder"])
def test_an_open_settles_whatever_a_lookup_of_the_folder_says(opened, monkeypatch, fault):
    """A lookup of the working folder that fails once at the open does not
    skip settling it: the series opens with every section, or not at all."""
    path, series = opened("cycle")
    directory = _stopped(series, monkeypatch)
    series.close()
    seen = []
    stat = os.stat

    def once(p, *args, **kwargs):
        if isinstance(p, (str, os.PathLike)) and Path(p) == directory and not seen:
            seen.append(1)
            raise OSError(errno.EIO, "injected lookup failure", p)
        return stat(p, *args, **kwargs)

    with monkeypatch.context() as patch:
        if fault == "folder":
            patch.setattr(os, "stat", once)
        reopened = reopen(path)
    try:
        assert not reopened.reorderUnsettled()
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        assert not (directory / REORDER_RECORD).exists()
    finally:
        reopened.close()


@pytest.mark.parametrize("name", ["\u00b2", "\u0661\u0662"])
def test_a_name_of_other_digits_is_not_a_timer(opened, monkeypatch, name):
    """Only ASCII digits name a timer file: another file whose name is digits
    of another script does not stop the open or the check."""
    path, series = opened("cycle")
    directory = _stopped(series, monkeypatch)
    series.close()
    (directory / name).touch()
    assert series_module._openElsewhere(str(directory)) is None
    from PyReconstruct.modules.gui.main.main_window import MainWindow
    assert MainWindow._seriesHolder(str(directory)) is None
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
    finally:
        reopened.close()


# --- a file Insert section did not create -------------------------------------


@pytest.mark.parametrize("when", ["lookup-fails", "made-after-the-check"])
def test_insert_never_removes_a_file_it_did_not_create(opened, monkeypatch, when):
    """A file under the new file's name that a lookup could not check, or that
    appears between the check and the exclusive write: Insert section stops,
    and that file stays."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    before = state(series)
    with monkeypatch.context() as patch:
        if when == "lookup-fails":
            target.write_bytes(b"only copy")
            _failing_lookup(patch, target)
            raised, match = OSError, "s.5.insert in the series folder could not be checked"
        else:
            real = series_module._taken

            def taken(p):
                held = real(p)
                if Path(p) == target and held is False:
                    target.write_bytes(b"only copy")
                return held

            patch.setattr(series_module, "_taken", taken)
            raised, match = FileExistsError, "s.5.insert"
        with pytest.raises(raised, match=match) as caught:
            series.insertSection(0, "new.tif", 0.001, 0.05)
    assert target.read_bytes() == b"only copy"
    assert getattr(caught.value, "__notes__", []) == []
    assert not series.reorderUnsettled()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


def test_insert_whose_first_rename_is_refused_says_once_where_its_file_is(opened, monkeypatch):
    """No file moved, and the new file cannot be removed: the notes say that
    nothing changed, then name the file once. None says it was removed."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    write, remove = series_module._atomicWrite, os.remove

    def written(fp, data):
        write(fp, data)
        if Path(fp).name == REORDER_RECORD:
            (directory / "s.1.temp").touch()  # the first rename's target

    def locked(fp, *args, **kwargs):
        if str(fp).endswith(".insert"):
            raise PermissionError(errno.EACCES, "Permission denied", fp)
        return remove(fp, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", written)
        patch.setattr(os, "remove", locked)
        with pytest.raises(FileExistsError) as caught:
            series.insertSection(0, "x", 1, 1)
    assert caught.value.__notes__ == [
        SETTLED_INSERT[0],
        f"A file is left at {directory / 's.5.insert'}. It is not part of the "
        "series, and Insert section will not start while that name is taken.",
    ]
    assert (directory / "s.5.insert").exists()
    assert not series.reorderUnsettled()


def test_insert_record_whose_new_file_has_a_sections_lookup_deletes_nothing(opened, monkeypatch):
    """A real record of a stopped Insert section, with the new file's lookup
    changed to that of section 0's file: no open removes or moves anything,
    and the only copy of an edit stays."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    section = series.loadSection(0)
    section.thickness = 0.23456789
    section.save()
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "fails", "all")
        with pytest.raises(OSError):
            series.insertSection(0, "x", 1, 1)
    series.close()
    record = json.loads((directory / REORDER_RECORD).read_bytes())
    inserted = [f for f in record["files"] if f["inserted"]][0]
    inserted["lookup"] = [f for f in record["files"] if f["section"] == 0][0]["lookup"]
    (directory / REORDER_RECORD).write_text(json.dumps(record))
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError, match="could not read its record"):
        reopen(path)
    assert folder_files(directory) == files
    assert [n for n, b in files.items() if b"0.23456789" in b] == ["s.0"]


# --- a number no section had --------------------------------------------------


@pytest.mark.parametrize("replaced", [False, True])
def test_a_file_left_at_a_number_no_section_had_keeps_the_record(opened, monkeypatch, replaced):
    """Insert section at 6, past the last section, stops after its new file
    moved to s.6. If that file is then replaced by another one, the record
    stays: no open reads it as a section, and nothing saves one at 6."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    move = series_module._renameNoReplace

    def late(src, dst):
        move(src, dst)
        if Path(dst) == directory / "s.6":
            if replaced:
                shutil.copy2(dst, directory / "clone")
                assert os.stat(dst).st_ino != os.stat(directory / "clone").st_ino
                os.replace(directory / "clone", dst)
            raise OSError(errno.EIO, "injected rename failure", src)

    monkeypatch.setattr(series_module, "_renameNoReplace", late)
    with pytest.raises(OSError) as caught:
        series.insertSection(6, "x", 1, 1)
    monkeypatch.undo()
    assert series.reorderUnsettled() == replaced
    assert (directory / REORDER_RECORD).exists() == replaced
    series.leave_open = True
    series.close()
    if replaced:
        assert "the new section (s.6)" in caught.value.__notes__[0]
        with pytest.raises(SeriesUnsettledError):
            reopen(path)
        assert (directory / "s.6").exists()
    else:
        reopened = reopen(path)
        try:
            assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
            reopened.saveJser()
        finally:
            reopened.close()
    assert _images(path) == original


def test_a_file_put_at_a_number_no_section_had_is_never_read_as_a_section(opened, monkeypatch):
    """Reorder sections closes the gap at 1, and another program puts a file
    at s.1 just before the rename to it: the rename refuses, every section
    goes back, and the record stays, so the next open does not read that
    file as section 1."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    original = _images(path)
    move = series_module._renameNoReplace

    def late(src, dst):
        if Path(dst) == directory / "s.1":
            Path(dst).write_bytes((directory / "s.2.temp").read_bytes())
        return move(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_renameNoReplace", late)
        with pytest.raises(FileExistsError):
            series.reorderSections()
    assert series.reorderUnsettled()
    assert sorted(series.sections) == [0, 2, 3, 4]
    series.leave_open = True
    series.close()
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError, match=r"s\.1 \(a file PyReconstruct did not expect there\)"):
        reopen(path)
    assert folder_files(directory) == files
    assert _images(path) == original


# --- a drive with no rename that refuses a taken name -------------------------


def test_the_fallback_rename_refuses_a_taken_name(tmp_path, monkeypatch):
    """Where the system's no-replace rename is not offered, a taken target is
    still refused, and a free one is renamed."""
    monkeypatch.setattr(series_module, "_NO_REPLACE", lambda src, dst: False)
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_bytes(b"a")
    dst.write_bytes(b"other")
    with pytest.raises(FileExistsError):
        series_module._renameNoReplace(str(src), str(dst))
    assert src.read_bytes() == b"a" and dst.read_bytes() == b"other"
    series_module._renameNoReplace(str(src), str(tmp_path / "c"))
    assert not src.exists() and (tmp_path / "c").read_bytes() == b"a"


def test_a_drive_with_no_safe_rename_renames_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(series_module, "_NO_REPLACE", lambda src, dst: False)

    def no_links(src, dst, *args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted", src)

    monkeypatch.setattr(os, "link", no_links)
    src = tmp_path / "a"
    src.write_bytes(b"a")
    with pytest.raises(OSError, match="could not move this file without risking a replacement"):
        series_module._renameNoReplace(str(src), str(tmp_path / "b"))
    assert src.read_bytes() == b"a" and not (tmp_path / "b").exists()


@pytest.mark.parametrize("fallback", [False, True])
def test_settle_never_replaces_a_file_put_at_its_target(opened, monkeypatch, fallback):
    """Settling a folder: another program puts a file at a target just before
    the rename to it, with the system's rename or the fallback. That file
    stays, and so does the record."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    series._recordMoves(MAPS["gap"], None, "Reorder sections")
    dst = directory / "s.2"
    dst.rename(directory / "s.1.temp")
    if fallback:
        monkeypatch.setattr(series_module, "_NO_REPLACE", lambda src, d: False)
        link = os.link

        def late(src, d, *args, **kwargs):
            if Path(d) == dst:
                dst.write_bytes(b"other")
            return link(src, d, *args, **kwargs)

        monkeypatch.setattr(os, "link", late)
    else:
        native = series_module._NO_REPLACE

        def late(src, d):
            if Path(d) == dst:
                dst.write_bytes(b"other")
            return native(src, d)

        monkeypatch.setattr(series_module, "_NO_REPLACE", late)
    result = settleWorkingFolder(str(directory))
    assert dst.read_bytes() == b"other"
    assert result is not None and (directory / REORDER_RECORD).exists()


# --- the oracle ---------------------------------------------------------------


@pytest.mark.parametrize("junk", [b"", b"not the new section"])
def test_oracle_rejects_other_bytes_under_the_new_sections_name(opened, monkeypatch, junk):
    """The bytes under the new file's names are compared with those Insert
    section writes, not read from the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before, contents = state(series), section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "fails", "all")
        with pytest.raises(OSError) as caught:
            run(series, "insert0")
    assert assert_outcome(path, series, before, contents, caught.value, "insert0") == "unsettled"
    (directory / "s.5.insert").write_bytes(junk)
    with pytest.raises(AssertionError):
        assert_outcome(path, series, before, contents, caught.value, "insert0")


# --- the window: a stop before the field has the new numbers ------------------


def _window_points(operation):
    """Where a signal stops the Section list's Reorder sections or Insert
    section: after every rename, until the series file is written."""
    from PyReconstruct.modules.gui.table.section import SectionTableWidget
    points = [
        ("return", Series._moveFiles), ("return", Series._reorderSections),
        ("call", Series.addLog), ("call", SectionTableWidget.reloadRenumberedField),
        ("call", "reload"), ("return", "reload"),
        ("call", Series.saveAfterRenumbering), ("return", Series._removeRecord),
        ("call", Series.save), ("return", Series.saveAfterRenumbering),
    ]
    if operation == "insert":
        points.insert(2, ("return", Series.insertSection))
    return points


WINDOW_POINTS = [
    (operation, at) for operation in ("insert", "reorder")
    for at in range(len(_window_points(operation)))
]


@pytest.mark.gui
@pytest.mark.parametrize(
    "operation, at", WINDOW_POINTS, ids=[f"{o}-{a}" for o, a in WINDOW_POINTS]
)
def test_window_save_after_a_stop_never_writes_a_section_under_another_number(
    main_window, gui_dialogs, main_window_dialogs, series_jser, monkeypatch, recorded, sigint, operation, at
):
    """SIGINT after the renames, before the field has the new numbers and the
    record is gone, with a section flickered beside the current one: either
    the series closes with its record kept, or it stays open settled. Then
    an edit in both field sections and the window's Save write each section
    under its own number."""
    import sys
    window = main_window
    series = unlocked(window)
    if operation == "reorder":
        series.deleteSections([1])
    series.saveJser()
    numbers = sorted(series.sections)
    shown, flicked = numbers[-1], numbers[-2]
    window.changeSection(flicked)
    window.changeSection(shown)
    assert window.field.b_section.n == flicked and window.field.section.n == shown
    images = {n: series.loadSection(n).src for n in numbers}
    if operation == "insert":
        finished = {0: "new.tif", **{n + 1: src for n, src in images.items()}}
    else:
        finished = {i: images[n] for i, n in enumerate(numbers)}
    saved = series_jser.read_bytes()
    directory = Path(series.hidden_dir)
    widget = section_list(window)
    event, code = _window_points(operation)[at]
    if code == "reload":
        code = type(window.field).reload
    code = code.__code__
    armed, fired = [], []

    def trace(frame, ev, arg):
        if frame.f_code is Series._moveFiles.__code__ and ev == "return":
            armed.append(1)
        if armed and not fired and frame.f_code is code and ev == event:
            fired.append(1)
            signal.raise_signal(signal.SIGINT)
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        with pytest.raises(KeyboardInterrupt):
            if operation == "insert":
                select(widget, 0)
                gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))
                widget.insertSection(before=True)
            else:
                widget.reorderSections()
    finally:
        sys.settrace(previous)
    assert fired
    if series.closed:
        # unsettled: the record is kept, nothing was saved, and the next open
        # puts every section back
        assert (directory / REORDER_RECORD).exists()
        assert series_jser.read_bytes() == saved
        assert [t for t, _ in recorded["stop"]] == [
            f"{'Insert section' if operation == 'insert' else 'Reorder sections'} stopped"
        ]
        reopened = reopen(series_jser)
        try:
            assert {n: reopened.loadSection(n).src for n in reopened.sections} == images
        finally:
            reopened.close()
        return
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    field = window.field
    assert field.section.src == finished[field.section.n]
    assert field.b_section.src == finished[field.b_section.n]
    field.section.thickness = 0.678
    field.b_section.thickness = 0.789
    window.seriesModified(True)
    window.saveToJser(notify=False)
    written = json.loads(series_jser.read_bytes())["sections"]
    assert {n: os.path.basename(s["src"]) for n, s in enumerate(written) if s} == {
        n: os.path.basename(src) for n, src in finished.items()
    }
    assert written[field.section.n]["thickness"] == 0.678
    assert written[field.b_section.n]["thickness"] == 0.789


@pytest.mark.parametrize("operation", ["insert", "reorder"])
def test_a_record_that_failed_to_write_and_cannot_be_removed_says_why(
    opened, monkeypatch, operation
):
    """The record reached the folder but its write reported an error, and the
    record cannot be removed: nothing moved, and every write is refused with
    the reason the record is still there."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    write = series_module._atomicWrite
    remove = os.remove

    def late(fp, data):
        write(fp, data)
        if Path(fp).name == REORDER_RECORD:
            raise OSError(errno.EIO, "Input/output error", fp)

    def stuck(fp, *args, **kwargs):
        if Path(fp).name == REORDER_RECORD:
            raise PermissionError(errno.EACCES, "Permission denied", fp)
        return remove(fp, *args, **kwargs)

    monkeypatch.setattr(series_module, "_atomicWrite", late)
    monkeypatch.setattr(series_module.os, "remove", stuck)
    before = section_bytes(directory, series.name)
    with pytest.raises(OSError, match="changed no files"):
        if operation == "insert":
            series.insertSection(0, "new.tif", 0.001, 0.05)
        else:
            series.reorderSections(dict(MAPS["cycle"]))
    assert section_bytes(directory, series.name) == before
    assert (directory / REORDER_RECORD).exists()
    with pytest.raises(SeriesSaveError) as refused:
        series.saveJser()
    assert (
        f"PyReconstruct could not remove {REORDER_RECORD} from the working folder: "
        "[Errno 13] Permission denied"
    ) in str(refused.value)


def test_a_write_during_the_moves_is_refused_as_not_finished(opened, monkeypatch):
    """While the files move, a write of the series says the reorder has not
    finished, not that it stopped."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    real = series_module._renameNoReplace
    refused = []

    def rename(src, dst):
        if not refused:
            with pytest.raises(SeriesSaveError) as caught:
                series.saveJser()
            refused.append(str(caught.value))
        return real(src, dst)

    monkeypatch.setattr(series_module, "_renameNoReplace", rename)
    series.reorderSections(dict(MAPS["cycle"]))
    assert refused == [
        f"Save skipped. Reorder sections has not finished. Nothing was written to {series.jser_fp}."
    ]
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()


def test_a_stop_after_the_moves_says_what_is_not_confirmed(opened, sigint):
    """A stop after the last rename leaves the record: the error says which
    sections are not confirmed under their own numbers."""
    path, series = opened("cycle")
    import sys

    def stop(frame, event, arg):
        if frame.f_code is Series._moveFiles.__code__ and event == "return":
            signal.raise_signal(signal.SIGINT)
        return stop

    previous = sys.gettrace()
    sys.settrace(stop)
    try:
        with pytest.raises(KeyboardInterrupt) as caught:
            series.reorderSections(dict(MAPS["cycle"]))
    finally:
        sys.settrace(previous)
    notes = getattr(caught.value, "__notes__", [])
    assert len(notes) == 1
    assert notes[0].startswith(
        "Reorder sections could not confirm that every section file is back "
        "under its own number. Not confirmed: section "
    )
    assert series.reorderUnsettled()


def test_a_file_at_a_free_number_stops_reorder_before_anything_moves(opened):
    """A file already at a number no section has (gap: s.1) would be read as
    a section once the reorder put nothing there: nothing moves, the file is
    left as it is, and the series stays settled."""
    path, series = opened("gap")
    directory = Path(series.hidden_dir)
    (directory / "s.1").write_bytes(b"another program")
    before = state(series)
    with pytest.raises(FileExistsError) as caught:
        series.reorderSections()
    assert str(caught.value) == (
        "Reorder sections changed no files; these names are already in the "
        "series folder: s.1"
    )
    assert (directory / "s.1").read_bytes() == b"another program"
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    assert state(series) == before


def test_a_save_after_a_stop_keeps_the_record(opened, monkeypatch):
    """saveAfterRenumbering after a reorder that stopped unsettled removes
    nothing: the record stays for the next open, and the save is refused."""
    path, series = opened("cycle")
    directory = _stopped(series, monkeypatch)
    with pytest.raises(SeriesSaveError):
        series.saveAfterRenumbering()
    assert (directory / REORDER_RECORD).is_file()
    assert series.reorderUnsettled()


def test_insert_never_uses_a_file_that_replaced_the_one_it_wrote(opened, monkeypatch):
    """Another program replaces the new file right after Insert section wrote
    it: Insert stops, adds no section, and leaves that file as it is."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    before = state(series)
    real = series_module.Section.new

    def new(*args, **kwargs):
        made = real(*args, **kwargs)
        (directory / "other").write_bytes(b"another program")
        os.replace(directory / "other", target)
        return made

    monkeypatch.setattr(series_module.Section, "new", staticmethod(new))
    with pytest.raises(FileExistsError) as caught:
        series.insertSection(0, "new.tif", 0.001, 0.05)
    assert str(caught.value) == (
        "Insert section changed no files; s.5.insert in the series folder is "
        "not the file it wrote"
    )
    assert target.read_bytes() == b"another program"
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


@pytest.mark.parametrize("change", ["replaced", "edited"])
def test_insert_cleanup_removes_only_the_file_as_it_wrote_it(opened, monkeypatch, change):
    """Insert section stops before anything moves, and its new file has been
    replaced by another file or edited in place: that file stays, and the
    note says where it is."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    (directory / "s.1.temp").write_bytes(b"left by an earlier run")
    real = series_module._removeCreated

    def remove(p, made, data):
        if change == "replaced":
            (directory / "other").write_bytes(Path(p).read_bytes())
            os.replace(directory / "other", p)
        else:
            with open(p, "ab") as f:
                f.write(b" ")
        return real(p, made, data)

    monkeypatch.setattr(series_module, "_removeCreated", remove)
    with pytest.raises(FileExistsError) as caught:
        series.insertSection(0, "new.tif", 0.001, 0.05)
    assert target.exists()
    assert caught.value.__notes__ == [
        f"A file is left at {target}. It is not part of the series, and Insert "
        "section will not start while that name is taken."
    ]
    assert not series.reorderUnsettled()


def test_insert_that_leaves_its_record_keeps_its_new_file(opened, monkeypatch):
    """Insert section stops at its first rename and no lookup works, so the
    record stays: the new file stays where it is too, for the next open."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 1, "fails", "all")
        with pytest.raises(OSError) as caught:
            series.insertSection(0, "new.tif", 0.001, 0.05)
    assert (directory / "s.5.insert").exists()
    assert (directory / REORDER_RECORD).is_file() and series.reorderUnsettled()
    assert not any("removed" in note for note in getattr(caught.value, "__notes__", []))


def test_a_name_under_a_file_is_free(tmp_path):
    """No file can have a name inside a file (NotADirectoryError): the name is
    free, not unchecked."""
    (tmp_path / "file").write_bytes(b"")
    assert series_module._taken(str(tmp_path / "file" / REORDER_RECORD)) is False


def test_a_record_another_series_left_is_described_as_its_own(opened, monkeypatch, sigint):
    """A reorder of this series failed and put every file back. Then another
    series on the folder stops and leaves its record: this series' refusal
    describes that record, not its own earlier reorder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 2, "fails")
        with pytest.raises(OSError):
            series.reorderSections(dict(MAPS["cycle"]))
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    other = reopen(path)
    import sys

    def stop(frame, event, arg):
        if frame.f_code is Series._moveFiles.__code__ and event == "return":
            signal.raise_signal(signal.SIGINT)
        return stop

    previous = sys.gettrace()
    sys.settrace(stop)
    try:
        with pytest.raises(KeyboardInterrupt):
            other.insertSection(0, "new.tif", 0.001, 0.05)
    finally:
        sys.settrace(previous)
    with pytest.raises(SeriesSaveError) as refused:
        series.saveJser()
    assert str(refused.value) == (
        f"Save skipped. Insert section stopped earlier. The working folder still "
        f"holds {REORDER_RECORD}. Nothing was written to {series.jser_fp}."
    )
    other.close()
    series.close()


@pytest.mark.gui
def test_window_close_drops_the_timer_the_field_wrote_last(
    main_window, gui_dialogs, series_jser, monkeypatch, recorded
):
    """The field writes its timer file again under a new name now and then
    (markTime): the unsettled close removes that newest one, so the next open
    does not take it for another window."""
    import time
    import types
    from PyReconstruct.modules.gui.main import field_widget_4_data

    window = main_window
    window.series.deleteSections([1])  # Reorder sections has files to move
    window.series.saveJser()
    directory = Path(window.series.hidden_dir)
    later = str(round(time.time()) + 120)
    with monkeypatch.context() as patch:
        patch.setattr(field_widget_4_data, "time", types.SimpleNamespace(time=lambda: float(later)))
        window.field.markTime()
    assert [p.name for p in directory.iterdir() if p.name.isdigit()] == [later]
    series, directory = stop_in_window(window, gui_dialogs, monkeypatch, "reorder", "no-inode")
    assert series.closed and (directory / REORDER_RECORD).exists()
    assert not [p for p in directory.iterdir() if p.name.isdigit()]


# --- one series owns an operation, from its first write to its record's removal


def _cycle_images(original):
    """The images under each new number once MAPS["cycle"] is done."""
    cycle = MAPS["cycle"]
    return [original[old] for new in range(5) for old in cycle if cycle[old] == new]


@pytest.mark.parametrize("operation", ["insert", "reorder"])
def test_an_open_never_undoes_a_record_whose_owner_is_running(opened, operation):
    """Between its moves and saveAfterRenumbering (save=False) the owner's
    record is on disk. An open of the folder from a script is refused and
    changes nothing. The owner then finishes, and a section it read at its
    new number before that open saves under that number."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    if operation == "insert":
        series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
        finished = ["new.tif", *original]
    else:
        series.reorderSections(dict(MAPS["cycle"]), save=False)
        finished = _cycle_images(original)
    held = series.loadSection(1)
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError) as refused:
        reopen(path)
    assert refused.value.unsettled.in_use
    assert str(refused.value) == (
        f"{series_module._IN_USE} Nothing in its working folder was changed:\n{directory}"
    )
    assert folder_files(directory) == files
    assert series.reorderUnsettled()
    series.saveAfterRenumbering()
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    held.thickness = 0.123456789
    held.save()
    series.saveJser()
    written = json.loads(path.read_bytes())["sections"]
    assert _images(path) == finished
    assert [s["thickness"] == 0.123456789 for s in written] == [n == 1 for n in range(len(finished))]


def test_a_stop_before_the_record_goes_keeps_the_owner_and_a_retry_finishes(opened, monkeypatch, sigint):
    """A signal in saveAfterRenumbering before the record is removed: the
    operation goes on, an open is still refused, and calling
    saveAfterRenumbering again finishes it."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
    with monkeypatch.context() as patch:
        patch.setattr(series, "_removeRecord", lambda label: signal.raise_signal(signal.SIGINT))
        with pytest.raises(KeyboardInterrupt):
            series.saveAfterRenumbering()
    assert (directory / REORDER_RECORD).exists() and series.reorderUnsettled()
    with pytest.raises(SeriesUnsettledError):
        reopen(path)
    series.saveAfterRenumbering()
    assert not series.reorderUnsettled() and not (directory / REORDER_RECORD).exists()
    series.saveJser()
    assert _images(path) == ["new.tif", *original]


def test_a_stop_once_the_record_is_gone_ends_the_operation(opened, monkeypatch, sigint):
    """A signal in saveAfterRenumbering just after the record went: the
    operation is over, the series is settled with its new numbers, and the
    next Save writes them."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
    remove = series._removeRecord

    def removed(label):
        assert remove(label) is None
        signal.raise_signal(signal.SIGINT)

    with monkeypatch.context() as patch:
        patch.setattr(series, "_removeRecord", removed)
        with pytest.raises(KeyboardInterrupt):
            series.saveAfterRenumbering()
    assert not (directory / REORDER_RECORD).exists()
    assert not series.reorderUnsettled() and series._operation is None
    series.saveJser()
    assert _images(path) == ["new.tif", *original]


def _hold_in_child(series, step):
    """Fork a process that runs the step on the series and waits, holding the
    folder's lock: "lock" only begins an operation (no record yet), "insert"
    stops after its moves, before saveAfterRenumbering. Returns its pid."""
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the child is killed
        try:
            os.close(read)
            if step == "lock":
                series._beginOperation("Insert section")
            else:
                series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
            os.write(write, b"1")
            signal.pause()
        finally:
            os._exit(1)
    os.close(write)
    assert os.read(read, 1) == b"1"
    os.close(read)
    return pid


@pytest.mark.parametrize("step", ["lock", "insert"])
def test_a_folder_another_process_is_renumbering_is_left_alone(opened, step):
    """Another process holds the folder's lock, before its record is written
    or between its moves and saveAfterRenumbering: an open is refused, an
    operation here changes no files, and a Close keeps the folder. Once that
    process is gone, the next open settles the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    pid = _hold_in_child(series, step)
    try:
        assert (directory / REORDER_RECORD).exists() == (step == "insert")
        files = folder_files(directory)
        with pytest.raises(SeriesUnsettledError) as refused:
            reopen(path)
        assert refused.value.unsettled.in_use
        if step == "lock":
            with pytest.raises(BlockingIOError) as busy:
                series.reorderSections(dict(MAPS["cycle"]))
            assert str(busy.value) == f"Reorder sections changed no files. {series_module._IN_USE}"
            assert not series.reorderUnsettled()
        assert folder_files(directory) == files
        series.close()
        assert series.closed and folder_files(directory) == files
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        assert not (directory / REORDER_RECORD).exists()
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


def test_a_lock_that_cannot_be_checked_leaves_the_folder_alone(opened, monkeypatch):
    """Whether another process holds the folder's lock cannot be told: no
    operation starts, an open with a record left settles nothing, and a
    Close keeps the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)

    def unknown(*args, **kwargs):
        raise OSError(errno.ENOLCK, "No locks available")

    import fcntl
    with monkeypatch.context() as patch:
        patch.setattr(fcntl, "flock", unknown)
        with pytest.raises(OSError, match="could not lock the working folder") as caught:
            series.insertSection(0, "new.tif", 0.001, 0.05)
        assert not isinstance(caught.value, BlockingIOError)
        assert not (directory / "s.5.insert").exists() and not series.reorderUnsettled()
    _stopped(series, monkeypatch)
    series.close()
    files = folder_files(directory)
    with monkeypatch.context() as patch:
        patch.setattr(fcntl, "flock", unknown)
        with pytest.raises(SeriesUnsettledError) as refused:
            reopen(path)
        assert refused.value.unsettled.in_use
        assert series_module._UNCHECKED in str(refused.value)
        assert folder_files(directory) == files
    other = reopen(path)  # settles now
    try:
        assert sorted(other.sections) == [0, 1, 2, 3, 4]
        with monkeypatch.context() as patch:
            # (the lock file is there now)
            patch.setattr(fcntl, "flock", unknown)
            other.close()
        assert directory.is_dir()
    finally:
        other.leave_open = True


def test_a_reorder_that_moves_no_file_ends_its_operation(opened):
    """A reorder whose map moves no file writes no record, and its operation
    ends with it, even before the series file is written (save=False): the
    series is not unsettled, and it saves."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    series.reorderSections({n: n for n in series.sections}, save=False)
    assert not (directory / REORDER_RECORD).exists()
    assert not series.reorderUnsettled()
    series.saveJser()


def test_insert_writes_no_file_while_another_process_holds_the_folder(opened, monkeypatch):
    """Insert section takes the folder's lock before it writes its new file:
    while another process holds it, no file is written and nothing is
    removed."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    written = []
    create = series_module.Section.new

    def new(*args, **kwargs):
        written.append(1)
        return create(*args, **kwargs)

    monkeypatch.setattr(series_module.Section, "new", staticmethod(new))
    pid = _hold_in_child(series, "lock")
    try:
        files = folder_files(directory)
        with pytest.raises(BlockingIOError) as busy:
            series.insertSection(0, "new.tif", 0.001, 0.05)
        assert str(busy.value) == f"Insert section changed no files. {series_module._IN_USE}"
        assert not getattr(busy.value, "__notes__", [])
        assert not written and folder_files(directory) == files
        assert not series.reorderUnsettled()
    finally:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)


@pytest.mark.skipif(os.name == "nt", reason="the system lock here is fcntl.flock")
def test_a_lock_that_cannot_be_checked_keeps_a_folder_with_no_record(opened, monkeypatch):
    """No record is left, but whether another process holds the folder's lock
    (about to write one) cannot be told: a Close keeps the working folder,
    and an open is refused and changes nothing."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    series.reorderSections(dict(MAPS["cycle"]))  # an operation made the lock file
    assert (directory / series_module._RECORD_LOCK).exists()
    assert not (directory / REORDER_RECORD).exists()

    def unknown(*args, **kwargs):
        raise OSError(errno.ENOLCK, "No locks available")

    import fcntl
    monkeypatch.setattr(fcntl, "flock", unknown)
    series.close()
    assert series.closed and directory.is_dir()
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError) as refused:
        reopen(path)
    assert refused.value.unsettled.in_use
    assert str(refused.value).startswith(series_module._UNCHECKED)
    assert folder_files(directory) == files


def test_a_record_its_owner_removes_as_the_lock_is_taken_is_not_read(opened, monkeypatch):
    """The owner removes its record between an open's first look and the
    moment the open has the folder's lock: the open settles nothing and
    reports nothing, the record being gone."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    series.reorderSections(dict(MAPS["cycle"]), save=False)
    assert (directory / REORDER_RECORD).exists()
    series._endOperation()  # as if the owner were another process, about to finish
    take = series_module._FolderLock.take.__func__

    def finished(cls, folder, create=True):
        lock = take(cls, folder, create)
        os.remove(directory / REORDER_RECORD)
        return lock

    monkeypatch.setattr(series_module._FolderLock, "take", classmethod(finished))
    files = folder_files(directory)
    assert series_module.settleWorkingFolder(str(directory)) is None
    assert folder_files(directory) == {k: v for k, v in files.items() if k != REORDER_RECORD}


@pytest.mark.skipif(os.name == "nt", reason="the system lock here is fcntl.flock")
def test_a_second_series_of_this_process_is_refused_where_the_lock_is_per_process(opened, monkeypatch):
    """Where the system's lock lets one process lock a file twice (flock done
    with record locks, as on some network drives), an open of a series this
    process is inserting a section into is still refused, and changes
    nothing; once the record is gone it opens."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    import fcntl
    monkeypatch.setattr(fcntl, "flock", lambda fd, operation: None)
    series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
    assert (directory / REORDER_RECORD).exists()
    files = folder_files(directory)
    with pytest.raises(SeriesUnsettledError) as refused:
        reopen(path)
    assert refused.value.unsettled.in_use
    assert str(refused.value).startswith(series_module._IN_USE)
    assert folder_files(directory) == files
    series.saveAfterRenumbering()
    assert not (directory / REORDER_RECORD).exists()
    other = reopen(path)
    try:
        assert sorted(other.sections) == [0, 1, 2, 3, 4, 5]
    finally:
        other.leave_open = True


@pytest.mark.parametrize("how", ["closed", "stopped"])
def test_only_the_owner_removes_its_record(opened, monkeypatch, how):
    """A series whose operation ended, because it closed or stopped, never
    removes a record: not the one another series leaves later. The next
    open puts every section back."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    if how == "closed":
        series.insertSection(0, "new.tif", 0.001, 0.05, save=False)
        series.close()
    else:
        def stop(numbers):
            raise KeyboardInterrupt()

        with monkeypatch.context() as patch:
            patch.setattr(series.data.object_ids, "renumber", stop)
            with pytest.raises(KeyboardInterrupt):
                series.insertSection(0, "new.tif", 0.001, 0.05)
        assert series.reorderUnsettled() and series._operation is None
    other = reopen(path)
    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 2, "fails", "all")
        with pytest.raises(OSError):
            other.reorderSections(dict(MAPS["cycle"]))
    other.close()
    record = (directory / REORDER_RECORD).read_bytes()
    assert json.loads(record)["operation"] == "reorder"
    with pytest.raises((SeriesSaveError, series_module.SeriesClosedError)):
        series.saveAfterRenumbering()
    assert (directory / REORDER_RECORD).read_bytes() == record
    if how == "stopped":
        series.close()
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


def test_a_series_whose_lock_file_was_replaced_keeps_its_record(opened):
    """The folder's lock file is no longer the one the owner locked: the
    owner cannot confirm it still has the folder to itself, so its record
    stays, it refuses every write, and the next open settles the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)
    series.reorderSections(dict(MAPS["cycle"]), save=False)
    lock = directory / series_module._RECORD_LOCK
    (directory / "other").write_bytes(b"")
    os.replace(directory / "other", lock)
    with pytest.raises(OSError, match="still had its working folder to itself"):
        series.saveAfterRenumbering()
    assert (directory / REORDER_RECORD).exists()
    assert_every_write_refused(series, path)
    series.close()
    reopened = reopen(path)
    try:
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4]
        reopened.saveJser()
    finally:
        reopened.close()
    assert _images(path) == original


def test_closing_a_closed_series_again_changes_nothing(opened):
    """A series closed while another series' record was on disk kept the
    folder. The folder is opened again, settled and edited: closing the
    first series again leaves the folder and the edit alone."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    other = reopen(path)
    other.insertSection(0, "x", 1, 1, save=False)
    series.close()
    other.close()
    assert (directory / REORDER_RECORD).exists()
    reopened = reopen(path)
    section = reopened.loadSection(2)
    section.thickness = 0.23456789
    section.save()
    series.close()
    assert directory.is_dir() and not reopened.closed
    assert b"0.23456789" in Path(section.filepath).read_bytes()
    reopened.saveJser()
    reopened.close()
    assert b"0.23456789" in path.read_bytes()


def test_a_closed_series_is_closed_once(opened, monkeypatch):
    """Close on a closed series returns before it looks at anything: its
    store, the record, the lock or the folder."""
    path, series = opened("cycle")
    series.close()
    looked = []
    monkeypatch.setattr(series_module.store_save, "closing", lambda s: looked.append("store"))
    monkeypatch.setattr(series, "_unsettledState", lambda: looked.append("record"))
    monkeypatch.setattr(series_module, "_lockBusy", lambda folder: looked.append("lock"))
    series.close()
    assert looked == [] and series.closed


# --- Insert section's new file: the one it created, as it wrote it -----------


@pytest.mark.parametrize("copy", [False, True], ids=["other-bytes", "same-bytes"])
@pytest.mark.parametrize("when", ["created", "its-lookup", "settle"])
def test_insert_never_records_or_removes_a_file_that_replaced_its_own(opened, monkeypatch, when, copy):
    """Another program replaces the new file after Insert section created it,
    on a drive with no safe rename: right after it was written, or at the
    first lookup of it (the record's), and Insert stops before its record;
    or at the lookup that settles a refused first rename, and the series is
    left unsettled. The replacement is another file, even when it holds the
    very bytes Insert wrote. That file stays, and no section is added."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    other = directory / "other"
    other.write_bytes(b"only copy")
    replacement = other.stat().st_ino
    before = state(series)
    lstat = os.lstat
    looked = []

    def replace():
        if copy:
            other.write_bytes(target.read_bytes())
        os.replace(other, target)

    def lookup(name, *args, **kwargs):
        if Path(name) == target and target.exists() and other.exists():
            looked.append(1)
            if when == "its-lookup" or (when == "settle" and len(looked) > 1):
                replace()
        return lstat(name, *args, **kwargs)

    if when == "created":
        create = series_module.Section.new

        def new(*args, **kwargs):
            made = create(*args, **kwargs)
            replace()
            return made

        monkeypatch.setattr(series_module.Section, "new", staticmethod(new))
    else:
        monkeypatch.setattr(os, "lstat", lookup)
    monkeypatch.setattr(series_module, "_NO_REPLACE", None)

    def unsupported(*args):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(os, "link", unsupported)
    if when == "settle":
        with pytest.raises(OSError, match="without risking a replacement") as caught:
            series.insertSection(0, "x", 1, 1)
    else:
        with pytest.raises(FileExistsError, match="s.5.insert in the series folder is not the file it wrote") as caught:
            series.insertSection(0, "x", 1, 1)
    monkeypatch.undo()
    assert target.stat().st_ino == replacement
    if not copy:
        assert target.read_bytes() == b"only copy"
    assert not any("was removed" in n for n in getattr(caught.value, "__notes__", []))
    if when == "settle":
        assert series.reorderUnsettled() and (directory / REORDER_RECORD).exists()
        assert dict(series.sections) == before["sections"]
        return
    assert not (directory / REORDER_RECORD).exists() and not series.reorderUnsettled()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


@pytest.mark.parametrize("when", ["after-write", "at-its-lookup"])
def test_insert_never_removes_its_file_once_it_was_edited(opened, monkeypatch, when):
    """The new file is edited in place (same inode) after Insert section
    wrote it, then a taken temporary name stops Insert before anything
    moves: the edited file stays. The bytes Insert compares with are the
    ones it wrote, never read back from the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    (directory / "s.1.temp").touch()
    if when == "after-write":
        create = series_module.Section.new

        def new(*args, **kwargs):
            made = create(*args, **kwargs)
            inode = target.stat().st_ino
            target.write_bytes(b"new edit")
            assert target.stat().st_ino == inode
            return made

        monkeypatch.setattr(series_module.Section, "new", staticmethod(new))
    else:
        fstat = os.fstat
        edits = []

        def onread(fd):
            result = fstat(fd)
            if not edits and target.exists() and result.st_ino == target.stat().st_ino and result.st_size:
                target.write_bytes(b"new edit")
                edits.append(1)
            return result

        monkeypatch.setattr(os, "fstat", onread)
    with pytest.raises(FileExistsError) as caught:
        series.insertSection(0, "new.tif", 1, 1)
    monkeypatch.undo()
    assert target.read_bytes() == b"new edit"
    assert not any("was removed" in n for n in getattr(caught.value, "__notes__", []))
    assert not series.reorderUnsettled()


def test_insert_never_records_its_file_once_it_was_edited_to_the_same_size(opened, monkeypatch):
    """The new file is edited in place right after Insert section wrote it,
    to other bytes of the same size: Insert records nothing and moves
    nothing, and the edited file stays."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    before = state(series)
    create = series_module.Section.new
    edited = []

    def new(*args, **kwargs):
        made = create(*args, **kwargs)
        data = target.read_bytes()
        changed = data.replace(b"new.tif", b"NEW.tif")
        assert changed != data and len(changed) == len(data)
        with open(target, "r+b") as f:
            f.write(changed)
        edited.append(changed)
        return made

    monkeypatch.setattr(series_module.Section, "new", staticmethod(new))
    with pytest.raises(FileExistsError, match="s.5.insert in the series folder is not the file it wrote") as caught:
        series.insertSection(0, "new.tif", 1, 1)
    monkeypatch.undo()
    assert target.read_bytes() == edited[0]
    assert not any("was removed" in n for n in getattr(caught.value, "__notes__", []))
    assert not (directory / REORDER_RECORD).exists() and not series.reorderUnsettled()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


def test_insert_writes_and_keeps_the_bytes_it_wrote(tmp_path):
    """Section.new with a file name returns the bytes on disk, as text mode
    writes them, and the device and inode number of that file."""
    made, data = Section.new("s", 5, "new.tif", 0.001, 0.05, str(tmp_path), filename="s.5.insert")
    written = tmp_path / "s.5.insert"
    assert written.read_bytes() == data == inserted_bytes("s")
    assert made == (written.stat().st_dev, written.stat().st_ino)
    with pytest.raises(FileExistsError):
        Section.new("s", 5, "new.tif", 0.001, 0.05, str(tmp_path), filename="s.5.insert")


def test_insert_keeps_the_line_endings_text_mode_writes(tmp_path, monkeypatch):
    """Where text mode ends lines with CR LF (Windows), the bytes Section.new
    writes and returns end them so too."""
    monkeypatch.setattr(os, "linesep", "\r\n")
    made, data = Section.new("s", 5, "new.tif", 0.001, 0.05, str(tmp_path), filename="s.5.insert")
    assert (tmp_path / "s.5.insert").read_bytes() == data
    assert data.count(b"\r\n") == data.count(b"\n") > 0
    assert json.loads(data)["src"] == "new.tif"


@pytest.mark.parametrize("seen", ["other-size", "other-file"])
def test_insert_never_records_a_lookup_of_another_state_of_its_file(opened, monkeypatch, seen):
    """The record's lookup of the new file shows another size, or another
    file, than the one Insert section wrote and opens now (a change and its
    undoing between the two): Insert records nothing, moves nothing, and
    keeps the file."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    target = directory / "s.5.insert"
    before = state(series)
    lstat = os.lstat
    shown = []

    class Other:
        def __init__(self, result):
            self.st_mode, self.st_mtime_ns, self.st_dev = result.st_mode, result.st_mtime_ns, result.st_dev
            self.st_size = result.st_size + (1 if seen == "other-size" else 0)
            self.st_ino = result.st_ino + (1 if seen == "other-file" else 0)

    def lookup(name, *args, **kwargs):
        result = lstat(name, *args, **kwargs)
        if Path(name) == target and not shown:
            shown.append(1)
            return Other(result)
        return result

    monkeypatch.setattr(os, "lstat", lookup)
    with pytest.raises(FileExistsError, match="s.5.insert in the series folder is not the file it wrote"):
        series.insertSection(0, "new.tif", 1, 1)
    monkeypatch.undo()
    assert shown
    assert not (directory / REORDER_RECORD).exists() and not series.reorderUnsettled()
    assert {k: v for k, v in state(series).items() if k != "provisional"} == {
        k: v for k, v in before.items() if k != "provisional"
    }


def test_a_stop_whose_files_all_went_back_but_whose_record_stays_says_so(opened, monkeypatch):
    """A rename fails, every file goes back, and only the record cannot be
    removed: the series stays unsettled, and its notice says only that the
    record is there."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    remove = os.remove

    def denied(name, *args, **kwargs):
        if Path(name).name == REORDER_RECORD:
            raise PermissionError(errno.EACCES, "denied", str(name))
        return remove(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        interrupt_rename(patch, directory, 2, "fails")
        patch.setattr(os, "remove", denied)
        with pytest.raises(OSError):
            series.reorderSections(dict(MAPS["cycle"]))
    assert series.reorderUnsettled()
    unsettled = series._reorder_unsettled
    assert unsettled is not None and unsettled.back and not unsettled.unconfirmed
    title, text = series.reorderStoppedText()
    assert f"will not save this series from its working folder while {REORDER_RECORD} is there" in text
    assert "could now hold another section's file" not in text
    assert (directory / REORDER_RECORD).exists()


# --- the index after a stop once every file has moved ---------------------------


def test_a_stop_after_the_new_index_keeps_every_new_number(opened, monkeypatch):
    """Insert section stops just after the new index is in place: every file
    is under its new number, the series is unsettled, and its index has
    every new number, with the last section's file at the last one."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    original = _images(path)

    def stop(numbers):
        raise KeyboardInterrupt()

    with monkeypatch.context() as patch:
        patch.setattr(series.data.object_ids, "renumber", stop)
        with pytest.raises(KeyboardInterrupt):
            series.insertSection(0, "new.tif", 0.001, 0.05)
    assert series.reorderUnsettled()
    assert dict(series.sections) == {n: f"s.{n}" for n in range(6)}
    assert [series.loadSection(n).src for n in range(6)] == ["new.tif", *original]
    assert (directory / REORDER_RECORD).exists()


# --- turning the local copy off writes nothing while unsettled ------------------


def test_turning_the_local_copy_off_writes_nothing_while_unsettled(
    opened, monkeypatch, switch_on, store_mode  # noqa: F811
):
    """A Save in the local copy that the .jser lacks, then a reorder that
    stops and stays unsettled: turning the local copy off writes no .jser,
    keeps the copy and names the .jser as not written."""
    path, series = opened("cycle")
    section = series.loadSection(1)
    section.thickness = 0.9876
    section.save()
    assert series.saveToStore() and store_save.ahead(series)
    before = path.read_bytes()
    _stopped(series, monkeypatch)
    monkeypatch.delenv("PYRECON_HYBRID_STORE", raising=False)
    report = series_module.local_stores.setSetting(series, False)
    assert path.read_bytes() == before
    assert report.failed == [series.jser_fp] and store_save.ahead(series)
    with pytest.raises(SeriesSaveError, match="skipped"):
        store_save.writeJser(series)
    assert path.read_bytes() == before


# --- messages -----------------------------------------------------------------


def test_the_stop_notice_for_a_record_left_alone_says_only_that(opened):
    """Every file is back and only the record could not be removed: the
    notice says so, and does not say a number could hold another file."""
    path, series = opened("cycle")
    unsettled = series_module._Unsettled(
        "Reorder sections", [],
        "Every section file is back under its own number, but PyReconstruct "
        f"could not remove {REORDER_RECORD} from the working folder: denied",
        back=True,
    )
    text = series_module.unsettledStopText(unsettled, str(path), series.hidden_dir)
    assert text == (
        "Reorder sections stopped.\n\n"
        "Every section file is back under its own number, but PyReconstruct could "
        f"not remove {REORDER_RECORD} from the working folder: denied.\n\n"
        f"PyReconstruct will not save this series from its working folder while "
        f"{REORDER_RECORD} is there. The series will close. The file saved last is "
        f"unchanged:\n{path}\n\n"
        "The working folder is kept and is checked again the next time this series "
        f"is opened:\n{series.hidden_dir}"
    )


def test_a_name_a_lookup_cannot_check_is_not_called_taken(opened, monkeypatch):
    """Before anything moves, a free target whose lookup fails is named as
    one that could not be checked, not as one already in the folder."""
    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    before = state(series)
    with monkeypatch.context() as patch:
        _failing_lookup(patch, directory / "s.0.temp")
        with pytest.raises(OSError) as caught:
            series.reorderSections(dict(MAPS["cycle"]))
    assert str(caught.value) == (
        "Reorder sections changed no files; these names in the series folder "
        "could not be checked: s.0.temp"
    )
    assert state(series) == before


def test_the_fallback_rename_names_the_file_it_kept(tmp_path, monkeypatch):
    """With no safe rename, the error names the file that stayed and why."""
    (tmp_path / "a").write_bytes(b"a")
    monkeypatch.setattr(series_module, "_NO_REPLACE", None)

    def unsupported(*args):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(os, "link", unsupported)
    with pytest.raises(OSError) as caught:
        series_module._renameNoReplace(str(tmp_path / "a"), str(tmp_path / "b"))
    assert caught.value.strerror == (
        "PyReconstruct could not move this file without risking a replacement, "
        "so it stayed where it was (Operation not supported)"
    )
    assert caught.value.filename == str(tmp_path / "a")
    assert (tmp_path / "a").read_bytes() == b"a" and not (tmp_path / "b").exists()


# --- the Section list after a stop once the record is gone ------------------------


LIST_POINTS = (
    ("return", "_removeRecord"), ("call", "save"), ("return", "saveAfterRenumbering"),
)


@pytest.mark.gui
@pytest.mark.parametrize("action", ["comment", "edit", "delete"])
@pytest.mark.parametrize("point", range(len(LIST_POINTS)))
@pytest.mark.parametrize("operation", ["insert", "reorder"])
def test_after_a_late_stop_the_list_acts_on_the_section_it_shows(
    main_window, gui_dialogs, main_window_dialogs, series_jser, monkeypatch, sigint, operation, point, action
):
    """SIGINT once the record is gone, before the Section list rebuilt its
    rows: the series stays open, and a comment, an edit or Delete on the row
    for section 3 changes the section whose image that row shows, in the
    file saved next."""
    import sys
    from test_section_renumber_unsaved import tag_sections
    from PyReconstruct.modules.gui.table import section as table_module
    window = main_window
    tag_sections(window)
    series = unlocked(window)
    if operation == "reorder":
        series.deleteSections([1])
    window.seriesModified(True)
    widget = section_list(window)
    event, name = LIST_POINTS[point]
    code = getattr(Series, name).__code__
    armed, fired = [], []

    def trace(frame, ev, arg):
        if frame.f_code is Series._moveFiles.__code__ and ev == "return":
            armed.append(1)
        if armed and not fired and frame.f_code is code and ev == event:
            fired.append(1)
            signal.raise_signal(signal.SIGINT)
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        with pytest.raises(KeyboardInterrupt):
            if operation == "insert":
                select(widget, 0)
                gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))
                widget.insertSection(before=True)
            else:
                widget.reorderSections()
    finally:
        sys.settrace(previous)
    assert fired and not series.closed and not series.reorderUnsettled()
    select(widget, 3)
    row = widget.selectedRows()[0]
    cells = [widget.table.item(row, c) for c in range(widget.table.columnCount())]
    shown = next(c.text() for c in cells if c is not None and c.text().startswith(("ORIG_", "new.tif")))
    assert shown == os.path.basename(series.loadSection(3).src)
    if action == "comment":
        widget.setComments("picked")
    elif action == "edit":
        monkeypatch.setattr(table_module.QInputDialog, "getText", lambda *a, **k: ("0.0777", True))
        widget.editThickness()
    else:
        widget.deleteSections()
    window.saveToJser(notify=False)
    written = [s for s in json.loads(series_jser.read_bytes())["sections"] if s]
    by_image = {os.path.basename(s["src"]): s for s in written}
    if action == "delete":
        assert shown not in by_image and len(by_image) == len(written) == len(series.sections)
    elif action == "comment":
        assert [i for i, s in by_image.items() if s.get("comment") == "picked"] == [shown]
    else:
        assert [i for i, s in by_image.items() if s["thickness"] == 0.0777] == [shown]


@pytest.mark.gui
def test_a_first_open_another_process_is_renumbering_says_so_and_opens_nothing(qapp, qsettings_snapshot, opened, monkeypatch):
    """PyReconstruct started on a series that another process is inserting a
    section into: the first window says so and opens nothing, before any
    window is there to go back to, and the folder is left as it is."""
    import sys
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QMessageBox
    from PyReconstruct.modules.gui.dialog.whats_new import APP, ORG, current_version_str
    from PyReconstruct.modules.gui.main import MainWindow
    from PyReconstruct.modules.gui.main.first_launch import WHATSNEW_KEY
    from PyReconstruct.modules.gui.utils import utils as gui_utils

    path, series = opened("cycle")
    directory = Path(series.hidden_dir)
    shown = []
    monkeypatch.setattr(gui_utils, "mainwindow", None)
    monkeypatch.setattr(gui_utils, "user_is_present", lambda: True)
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text, *a: shown.append((parent, text)))
    QSettings(ORG, APP).setValue(WHATSNEW_KEY, current_version_str())
    previous_excepthook = sys.excepthook
    pid = _hold_in_child(series, "insert")
    try:
        files = folder_files(directory)
        with pytest.raises(SystemExit):
            MainWindow(str(path))
        assert shown == [(
            None,
            f"{series_module._IN_USE} Nothing in its working folder was changed:\n{directory}",
        )]
        assert folder_files(directory) == files
    finally:
        sys.excepthook = previous_excepthook
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        series.close()
