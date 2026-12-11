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
    series = small_series
    original = snapshot(series)
    original_points = ztrace_points(series)
    assert any(point[2] == 2 for points in original_points.values() for point in points)

    with monkeypatch.context() as patch:
        calls = inject_io_failure(patch, series, "remove", 2)
        with pytest.raises(OSError, match="injected section I/O failure"):
            series.deleteSections([2, 3])
    assert calls == ["s.2", "s.3"]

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
        assert (sorted(observed), dangling) == (sorted(original), [])
        assert points == original_points
    finally:
        reopened.close()


def test_failed_delete_whose_write_back_fails_names_the_file(
    small_series, monkeypatch
):
    from PyReconstruct.modules.datatypes import series as series_module

    series = small_series
    with monkeypatch.context() as patch:
        inject_io_failure(patch, series, "remove", 2)

        def no_write(fp, data):
            raise OSError(errno.EIO, "injected write failure", fp)

        patch.setattr(series_module, "_atomicWrite", no_write)
        with pytest.raises(OSError, match="injected section I/O failure") as info:
            series.deleteSections([2, 3])
    assert "could not put these section files back: s.2" in "".join(
        getattr(info.value, "__notes__", [])
    )
    # nothing else changed: the index still names both sections
    assert 2 in series.sections and 3 in series.sections


def test_delete_finishes_when_the_series_file_cannot_be_written(
    small_series, monkeypatch
):
    series = small_series

    def no_save():
        raise OSError(errno.EIO, "injected save failure")

    monkeypatch.setattr(series, "save", no_save)
    series.deleteSections([2])
    assert sorted(series.sections) == [0, 1, 3, 4]
    assert not (Path(series.hidden_dir) / "s.2").exists()
    assert all(
        point[2] != 2 for trace in series.ztraces.values() for point in trace.points
    )


def test_interrupt_right_after_a_removal_puts_the_file_back(small_series, monkeypatch):
    series = small_series
    hidden = Path(series.hidden_dir)
    before = {name: (hidden / name).read_bytes() for name in ("s.2", "s.3")}
    original = os.remove
    calls = []

    def remove_then_interrupt(path, *args, **kwargs):
        original(path, *args, **kwargs)
        calls.append(Path(path).name)
        if len(calls) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(os, "remove", remove_then_interrupt)
    with pytest.raises(KeyboardInterrupt):
        series.deleteSections([3, 2])
    monkeypatch.undo()
    assert calls == ["s.3", "s.2"]
    assert {name: (hidden / name).read_bytes() for name in before} == before
    assert sorted(series.sections) == [0, 1, 2, 3, 4]
