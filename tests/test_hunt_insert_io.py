import errno
import itertools
import os
import re
from pathlib import Path
import shutil
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series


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
    original = getattr(os, operation)
    calls = []

    def one_failure(src, *args, **kwargs):
        if Path(src).parent == Path(series.hidden_dir):
            calls.append(Path(src).name)
            if len(calls) == call_to_fail:
                raise OSError(errno.EIO, "injected section I/O failure", src)
        return original(src, *args, **kwargs)

    patch.setattr(os, operation, one_failure)
    return calls

def snapshot(series):
    return {n: series.loadSection(n).src for n in sorted(series.sections)}

# inserting at 2 in a five-section series renames the four files whose number
# changes (2, 3, 4 and the new one) twice: 8 renames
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
    # every file is back under its own name and the record is gone
    directory = Path(series.hidden_dir)
    assert len(calls) > failed_rename - 1
    assert not series.reorderUnsettled()
    assert sorted(p.name for p in directory.glob("*.temp")) == []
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
    original = os.rename
    for first, second in itertools.combinations(range(1, 13), 2):
        if first > 8:
            continue  # the insert's own renames are 8; a later one is after it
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
                patch.setattr(os, "rename", failing)
                with pytest.raises(OSError):
                    series.insertSection(2, "new-image", 0.00254, 0.05)
            left = section_bytes(directory, series.name)
            assert all(b in left for b in existing), (first, second)
            assert 5 not in series.sections, (first, second)
        finally:
            series.close()
            shutil.rmtree(directory, ignore_errors=True)
