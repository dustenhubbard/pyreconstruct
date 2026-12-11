import errno
import os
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

@pytest.mark.parametrize("failed_rename", [2, 6])
def test_failed_reorder_keeps_every_section_in_working_folder(
    small_series, series_jser, monkeypatch, failed_rename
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
        calls = inject_io_failure(patch, series, "rename", failed_rename)
        with pytest.raises(OSError, match="injected section I/O failure"):
            series.reorderSections()
    # the failed rename, then one rename back for each rename before it
    assert len(calls) == 2 * failed_rename - 1

    recovered = reopen(series_jser)
    assert recovered.leave_open
    observed = snapshot(recovered)
    directory = Path(recovered.hidden_dir)
    named_files = {
        name: (directory / name).read_bytes()
        for name in before_files
        if (directory / name).exists()
    }
    temporary_files = sorted(path.name for path in directory.glob("*.temp"))

    assert (observed, named_files, temporary_files) == (expected, before_files, [])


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
