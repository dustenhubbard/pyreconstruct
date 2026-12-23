import errno
import os
import re
from pathlib import Path
import shutil
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.section_map import MARKER_NUMBER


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

def fail_series_writes(patch, series, failing):
    """The k-th write of the series file (1-based, for k in failing) raises
    EIO and changes nothing. Reorder renames no file: the write of the series
    file is the renumbering on disk."""
    from PyReconstruct.modules.datatypes import series as series_module

    calls = []
    write = series_module._atomicWrite

    def failing_write(fp, data):
        calls.append(Path(fp).name)
        if len(calls) in failing:
            raise OSError(errno.EIO, "injected section I/O failure", fp)
        return write(fp, data)

    patch.setattr(series_module, "_atomicWrite", failing_write)
    patch.setattr(series, "_saveFailed", lambda *args: None)
    return calls


def recover_copy(series_jser, series, where):
    where.mkdir()
    shutil.copyfile(series_jser, where / series_jser.name)
    shutil.copytree(series.hidden_dir, where / Path(series.hidden_dir).name)
    recovered = reopen(where / series_jser.name)
    assert recovered.leave_open
    return recovered


def test_failed_reorder_keeps_every_section_in_working_folder(
    small_series, series_jser, monkeypatch, tmp_path
):
    series = small_series
    series.deleteSections([1])
    series.saveJser()
    expected = snapshot(series)
    before_files = {
        name: (Path(series.hidden_dir) / name).read_bytes()
        for name in series.sections.values()
    }

    with monkeypatch.context() as patch:
        calls = fail_series_writes(patch, series, {1})
        series.reorderSections()  # "Save failed", as on main
    assert calls == ["s.ser"]

    recovered = recover_copy(series_jser, series, tmp_path / "recovery")
    try:
        observed = snapshot(recovered)
        directory = Path(recovered.hidden_dir)
        named_files = {
            name: (directory / name).read_bytes()
            for name in before_files
            if (directory / name).exists()
        }
        temporary_files = sorted(path.name for path in directory.glob("*.temp"))
        assert (observed, named_files, temporary_files) == (expected, before_files, [])
    finally:
        recovered.close()


def test_reorder_map_that_skips_a_section_changes_no_files(small_series):
    series = small_series
    files = {
        name: (Path(series.hidden_dir) / name).read_bytes()
        for name in series.sections.values()
    }
    partial = {snum: snum for snum in sorted(series.sections)[1:]}
    with pytest.raises(ValueError, match="every section"):
        series.reorderSections(partial)
    clash = {snum: 0 for snum in series.sections}
    with pytest.raises(ValueError, match="one number"):
        series.reorderSections(clash)
    after = {
        name: (Path(series.hidden_dir) / name).read_bytes()
        for name in series.sections.values()
    }
    assert after == files


def section_bytes(directory, name):
    """The bytes of every section file."""
    pattern = re.compile(rf"{re.escape(name)}\.\d+")
    return sorted(
        path.read_bytes() for path in directory.iterdir()
        if pattern.fullmatch(path.name) and not path.name.endswith(f".{MARKER_NUMBER}")
    )


@pytest.mark.parametrize("retry", [False, True])
def test_reorder_whose_writes_fail_twice_keeps_every_section(
    small_series, monkeypatch, retry, series_jser, tmp_path
):
    # The write of the series file fails, and so does the next Save's: every
    # section's bytes stay, and the folder holds the old numbering whole.
    series = small_series
    series.deleteSections([1])
    series.saveJser()
    expected = snapshot(series)
    directory = Path(series.hidden_dir)
    contents = section_bytes(directory, series.name)
    with monkeypatch.context() as patch:
        fail_series_writes(patch, series, {1, 2})
        series.reorderSections()
        with pytest.raises(OSError, match="injected section I/O failure"):
            series.save()
    assert section_bytes(directory, series.name) == contents
    recovered = recover_copy(series_jser, series, tmp_path / "recovery")
    try:
        assert snapshot(recovered) == expected
    finally:
        recovered.close()
    if retry:
        # a later Save with nothing failing writes the new numbering
        series.save()
        assert section_bytes(directory, series.name) == contents
        assert sorted(series.sections) == [0, 1, 2, 3]
        again = recover_copy(series_jser, series, tmp_path / "again")
        try:
            assert sorted(again.sections) == [0, 1, 2, 3]
            assert [again.loadSection(n).src for n in range(4)] == [expected[n] for n in sorted(expected)]
        finally:
            again.close()


def test_reorder_leaves_a_leftover_temporary_file_alone(small_series):
    """A file an older build's reorder left under a temporary name is no
    section and is never moved or removed."""
    series = small_series
    series.deleteSections([1])
    directory = Path(series.hidden_dir)
    leftover = directory / f"{series.name}.1.temp"
    leftover.write_bytes(b"only copy")
    before = section_bytes(directory, series.name)
    series.reorderSections()
    assert leftover.read_bytes() == b"only copy"
    assert section_bytes(directory, series.name) == before
    assert sorted(series.sections) == [0, 1, 2, 3]
