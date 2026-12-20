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

def inject_steps(patch, series, failing):
    """Insert's file-system steps, in order: the series file written before
    the new file exists, the new file, the series file with the new numbers.
    Each listed step (1-based) raises EIO and changes nothing."""
    from PyReconstruct.modules.datatypes import Section
    from PyReconstruct.modules.datatypes import series as series_module

    steps = []
    write, new = series_module._atomicWrite, Section.new

    def step(kind, fn, *args, **kwargs):
        steps.append(kind)
        if len(steps) in failing:
            raise OSError(errno.EIO, "injected section I/O failure")
        return fn(*args, **kwargs)

    patch.setattr(series_module, "_atomicWrite", lambda fp, data: step("series", write, fp, data))
    patch.setattr(Section, "new", staticmethod(lambda *a, **k: step("new", new, *a, **k)))
    patch.setattr(series, "_saveFailed", lambda *args: None)
    return steps


def files_of(directory):
    return {p.name: p.read_bytes() for p in Path(directory).iterdir() if p.is_file()}


# Insert renames no file: it writes the series file, creates the new file,
# and writes the series file again
@pytest.mark.parametrize("failed_step", [1, 2])
def test_failed_insert_does_not_save_its_provisional_section(
    small_series, series_jser, monkeypatch, failed_step
):
    series = small_series
    original = snapshot(series)
    with monkeypatch.context() as patch:
        steps = inject_steps(patch, series, {failed_step})
        with pytest.raises(OSError, match="injected section I/O failure"):
            series.insertSection(2, "new-image", 0.00254, 0.05)
    assert steps == ["series", "new"][:failed_step]
    assert sorted(series.sections) == sorted(original)

    series.saveJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert snapshot(reopened) == original
    finally:
        reopened.close()


def test_insert_whose_last_write_fails_keeps_the_old_numbering_on_disk(
    small_series, series_jser, monkeypatch
):
    series = small_series
    original = snapshot(series)
    with monkeypatch.context() as patch:
        steps = inject_steps(patch, series, {3})
        series.insertSection(2, "new-image", 0.00254, 0.05)  # "Save failed", as on main
    assert steps == ["series", "new", "series"]
    # memory has the new numbering; the folder still has the old one, whole
    assert sorted(series.sections) == [0, 1, 2, 3, 4, 5]
    copy = series_jser.parent / "copy"
    copy.mkdir()
    shutil.copyfile(series_jser, copy / series_jser.name)
    shutil.copytree(series.hidden_dir, copy / Path(series.hidden_dir).name)
    recovered = reopen(copy / series_jser.name)
    try:
        assert snapshot(recovered) == original
    finally:
        recovered.close()
    # the next save writes the new one
    series.saveJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert reopened.loadSection(2).src == "new-image"
        assert sorted(reopened.sections) == [0, 1, 2, 3, 4, 5]
    finally:
        reopened.close()


def section_bytes(directory, name):
    pattern = re.compile(rf"{re.escape(name)}\.\d+")
    return [
        path.read_bytes() for path in Path(directory).iterdir()
        if pattern.fullmatch(path.name)
    ]


def test_insert_leaves_a_file_at_an_unused_number_alone(small_series):
    """A stray file at the number past the last section: Insert takes a
    number no file has, and the stray stays as it is, no section."""
    series = small_series
    stray = Path(series.hidden_dir) / f"{series.name}.5"
    stray.write_bytes(b"only copy")
    before = snapshot(series)
    series.insertSection(2, "new-image", 0.00254, 0.05)
    assert stray.read_bytes() == b"only copy"
    assert f"{series.name}.5" not in series.sections.values()
    assert {k if k < 2 else k + 1: v for k, v in before.items()} == {
        k: v for k, v in snapshot(series).items() if k != 2
    }


def test_two_inserts_whose_steps_fail_keep_every_existing_section(
    series_jser, monkeypatch
):
    # One Insert fails at one of its steps, then a second Insert fails at
    # one of its own: no existing section's bytes are lost, and the index
    # never names a file that is not there.
    for first, second in itertools.product(range(1, 4), repeat=2):
        series = reopen(series_jser)
        try:
            directory = Path(series.hidden_dir)
            # a section the store left as a stub is filled first, so these
            # are the sections' bytes (lazy_sections.py)
            series.presentAllSections()
            existing = section_bytes(directory, series.name)
            for failing in (first, second):
                with monkeypatch.context() as patch:
                    steps = inject_steps(patch, series, {failing})
                    try:
                        series.insertSection(2, "new-image", 0.00254, 0.05)
                    except OSError:
                        pass
                assert len(steps) >= failing, (first, second, steps)  # it reached the failure
            left = section_bytes(directory, series.name)
            assert all(b in left for b in existing), (first, second)
            assert all((directory / n).is_file() for n in series.sections.values()), (first, second)
        finally:
            series.close()
            shutil.rmtree(directory, ignore_errors=True)
