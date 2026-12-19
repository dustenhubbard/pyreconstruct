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

def ztrace_points(series):
    return {name: list(trace.points) for name, trace in series.ztraces.items()}

def test_failed_multi_delete_does_not_save_dangling_ztrace_points(
    small_series, series_jser, monkeypatch
):
    # Delete takes the sections out of the series file first, then removes
    # their files. A failed removal leaves a file no section names, and the
    # series saved after has no point on a deleted section.
    series = small_series
    original = snapshot(series)
    original_points = ztrace_points(series)
    assert any(point[2] == 2 for points in original_points.values() for point in points)

    with monkeypatch.context() as patch:
        calls = inject_io_failure(patch, series, "remove", 2)
        series.deleteSections([2, 3])
    assert calls == ["s.2", "s.3"]
    assert sorted(series.sections) == [0, 1, 4]

    series.saveJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        observed = snapshot(reopened)
        points = ztrace_points(reopened)
        dangling = sorted({
            point[2] for trace in points.values() for point in trace
            if point[2] not in observed
        })
        assert (sorted(observed), dangling) == ([0, 1, 4], [])
        assert observed == {n: original[n] for n in (0, 1, 4)}
        assert points == {
            name: [p for p in pts if p[2] not in (2, 3)]
            for name, pts in original_points.items()
        }
    finally:
        reopened.close()


def test_failed_delete_whose_series_write_fails_removes_no_file(
    small_series, monkeypatch
):
    from PyReconstruct.modules.datatypes import series as series_module

    series = small_series
    hidden = Path(series.hidden_dir)
    before = {name: (hidden / name).read_bytes() for name in ("s.2", "s.3")}
    with monkeypatch.context() as patch:
        removed = inject_io_failure(patch, series, "remove", 99)

        def no_write(fp, data):
            raise OSError(errno.EIO, "injected write failure", fp)

        patch.setattr(series_module, "_atomicWrite", no_write)
        patch.setattr(series, "_saveFailed", lambda *args: None)
        series.deleteSections([2, 3])  # "Save failed", as on main
    # the series file still names both sections, so both files stay
    assert removed == []
    assert {name: (hidden / name).read_bytes() for name in before} == before
    assert 2 not in series.sections and 3 not in series.sections


def test_delete_finishes_when_the_series_file_cannot_be_written(
    small_series, monkeypatch
):
    series = small_series
    real_save = series.save

    def no_save():
        raise OSError(errno.EIO, "injected save failure")

    monkeypatch.setattr(series, "save", no_save)
    series.deleteSections([2])
    assert sorted(series.sections) == [0, 1, 3, 4]
    # still named by the series file on disk, so still there
    assert (Path(series.hidden_dir) / "s.2").exists()
    assert all(
        point[2] != 2 for trace in series.ztraces.values() for point in trace.points
    )
    monkeypatch.setattr(series, "save", real_save)
    series.save()
    assert not (Path(series.hidden_dir) / "s.2").exists()


def test_interrupt_right_after_a_removal_leaves_the_new_numbering_whole(
    small_series, series_jser, monkeypatch, tmp_path
):
    series = small_series
    hidden = Path(series.hidden_dir)
    original = os.remove
    calls = []

    def remove_then_interrupt(path, *args, **kwargs):
        original(path, *args, **kwargs)
        calls.append(Path(path).name)
        if len(calls) == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "remove", remove_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        series.deleteSections([3, 2])
    monkeypatch.undo()
    assert calls == ["s.3"]
    assert sorted(series.sections) == [0, 1, 4]
    copy = tmp_path / "copy"
    copy.mkdir()
    shutil.copyfile(series_jser, copy / series_jser.name)
    shutil.copytree(hidden, copy / hidden.name)
    recovered = reopen(copy / series_jser.name)
    try:
        assert sorted(recovered.sections) == [0, 1, 4]
    finally:
        recovered.close()
    # the file left is no section, and the next save removes it
    series.save()
    assert not (hidden / "s.2").exists()
