import errno
import itertools
import os
import re
from pathlib import Path
import shutil
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes import series as series_module


FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"


@pytest.fixture
def series_jser(tmp_path):
    path = tmp_path / "s.jser"
    shutil.copyfile(FIXTURE, path)
    return path

def reopen(path):
    series = Series.openJser(str(path), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series

@pytest.fixture
def small_series(series_jser):
    series = reopen(series_jser)
    yield series
    if not series.closed:
        series.close()

def inject_io_failure(patch, series, operation, call_to_fail):
    # section files are renamed through series._renameNoReplace, which never
    # renames over a file; other operations are the os functions themselves
    owner, name = (series_module, "_renameNoReplace") if operation == "rename" else (os, operation)
    original = getattr(owner, name)
    calls = []

    def one_failure(src, *args, **kwargs):
        if Path(src).parent == Path(series.hidden_dir):
            calls.append(Path(src).name)
            if len(calls) == call_to_fail:
                raise OSError(errno.EIO, "injected section I/O failure", src)
        return original(src, *args, **kwargs)

    patch.setattr(owner, name, one_failure)
    return calls

def snapshot(series):
    return {n: series.loadSection(n).src for n in sorted(series.sections)}

# inserting at 2 in a five-section series renames the four files whose number
# changes (2, 3, 4 and the new one, last) twice: 8 renames
@pytest.mark.parametrize("failed_rename", range(1, 9))
def test_failed_insert_does_not_save_its_provisional_section(
    small_series, series_jser, monkeypatch, failed_rename
):
    series = small_series
    original = snapshot(series)
    with monkeypatch.context() as patch:
        calls = inject_io_failure(patch, series, "rename", failed_rename)
        with pytest.raises(OSError, match="injected section I/O failure"):
            series.insertSection(2, "new-image", 0.00254, 0.05)
    # the failed rename, then one rename back for each existing file moved
    # before it (each from its new number first, then from its temporary
    # name); the new file is removed where it is, not renamed back
    if failed_rename <= 4:
        assert len(calls) == 2 * failed_rename - 1
    else:
        assert len(calls) == 2 * failed_rename - 2
    # every file is back under its own name, and the new one and the record
    # are gone
    directory = Path(series.hidden_dir)
    assert not series.reorderUnsettled()
    assert sorted(p.name for p in directory.glob("*.temp")) == []
    assert sorted(p.name for p in directory.glob("*.insert")) == []
    assert not (directory / "reorder-record.json").exists()
    assert sorted(series.sections) == sorted(original)

    series.saveJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert snapshot(reopened) == original
    finally:
        reopened.close()


def section_bytes(directory, name):
    pattern = re.compile(rf"{re.escape(name)}\.\d+(\.temp)?")
    return [
        path.read_bytes() for path in Path(directory).iterdir()
        if pattern.fullmatch(path.name)
    ]


def test_insert_refuses_a_file_at_the_new_section_name(small_series):
    series = small_series
    stray = Path(series.hidden_dir) / f"{series.name}.5"
    stray.write_bytes(b"only copy")
    before = snapshot(series)
    with pytest.raises(FileExistsError, match="changed no files"):
        series.insertSection(2, "new-image", 0.00254, 0.05)
    assert stray.read_bytes() == b"only copy"
    assert snapshot(series) == before


def test_insert_whose_undo_also_fails_keeps_every_existing_section(
    series_jser, monkeypatch
):
    # Any two failed renames: no existing section's bytes may be lost, and
    # the new section never stays in the index.
    original = series_module._renameNoReplace
    # the insert's own renames are 8, and putting files back takes at most 7
    # more: every second failure up to the last rename back
    for first, second in itertools.combinations(range(1, 17), 2):
        if first > 8:
            continue  # a first failure after the insert's own renames is none
        series = reopen(series_jser)
        try:
            directory = Path(series.hidden_dir)
            existing = section_bytes(directory, series.name)
            calls = []

            def failing(src, *args, **kwargs):
                if Path(src).parent == directory:
                    calls.append(Path(src).name)
                    if len(calls) in (first, second):
                        raise OSError(errno.EIO, "injected", src)
                return original(src, *args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(series_module, "_renameNoReplace", failing)
                with pytest.raises(OSError):
                    series.insertSection(2, "new-image", 0.00254, 0.05)
            left = section_bytes(directory, series.name)
            assert all(b in left for b in existing), (first, second)
            assert 5 not in series.sections, (first, second)
        finally:
            series.close()
            shutil.rmtree(directory, ignore_errors=True)
