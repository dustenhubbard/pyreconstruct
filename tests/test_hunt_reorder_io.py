import errno
import os
import re
from pathlib import Path
import shutil
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes import series as series_module
from PyReconstruct.modules.datatypes.series import SeriesSaveError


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


def section_bytes(directory, name):
    """The bytes of every section file, under a number or a temporary name."""
    pattern = re.compile(rf"{re.escape(name)}\.\d+(\.temp)?")
    return sorted(
        path.read_bytes() for path in directory.iterdir()
        if pattern.fullmatch(path.name)
    )


@pytest.mark.parametrize("retry", [False, True])
def test_reorder_whose_undo_also_fails_keeps_every_section(
    small_series, monkeypatch, retry
):
    # The 5th rename (second move to a final name; section 0 keeps its
    # number and does not move) fails, then so does the 6th, the first rename
    # back. Putting back an earlier move would land on the name the stranded
    # file still holds; it must leave that file alone.
    series = small_series
    series.deleteSections([1])
    series.saveJser()
    directory = Path(series.hidden_dir)
    contents = sorted(
        (directory / name).read_bytes() for name in series.sections.values()
    )
    original = series_module._renameNoReplace
    calls = []

    def failing(src, *args, **kwargs):
        if Path(src).parent == directory:
            calls.append(Path(src).name)
            if len(calls) in (5, 6):
                raise OSError(errno.EIO, "injected section I/O failure", src)
        return original(src, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_renameNoReplace", failing)
        with pytest.raises(OSError, match="injected section I/O failure") as info:
            series.reorderSections()
    assert section_bytes(directory, series.name) == contents
    assert "could not confirm that every section file is back" in "".join(
        getattr(info.value, "__notes__", [])
    )
    if retry:
        # a second try with nothing failing must refuse before it moves a
        # file, not rename over the copy left under a temporary name
        with pytest.raises(SeriesSaveError, match="Reorder sections skipped"):
            series.reorderSections()
        assert section_bytes(directory, series.name) == contents


def test_reorder_refuses_a_leftover_temporary_file(small_series):
    series = small_series
    series.deleteSections([1])
    directory = Path(series.hidden_dir)
    leftover = directory / f"{series.name}.1.temp"
    leftover.write_bytes(b"only copy")
    before = section_bytes(directory, series.name)
    with pytest.raises(FileExistsError, match="changed no files"):
        series.reorderSections()
    assert section_bytes(directory, series.name) == before
    assert sorted(series.sections) == [0, 2, 3, 4]
