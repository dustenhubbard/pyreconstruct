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

def ztrace_points(series):
    return {
        name: [tuple(point) for point in trace.points]
        for name, trace in series.ztraces.items()
    }

def recover_copy(series_jser, tmp_path):
    """Open a copy of the saved file and working folder without clean close."""
    recovery = tmp_path / "recovery"
    recovery.mkdir()
    target = recovery / series_jser.name
    shutil.copy2(series_jser, target)
    folder = series_jser.parent / f".{series_jser.stem}"
    shutil.copytree(folder, recovery / folder.name)
    recovered = reopen(target)
    assert recovered.leave_open
    return recovered

@pytest.mark.parametrize("operation", ["reorder", "insert"])
def test_recovery_after_renumbering_matches_the_section_files(
    series_jser, tmp_path, operation
):
    series = reopen(series_jser)
    try:
        if operation == "reorder":
            series.deleteSections([1])
            series.saveJser()
            series.reorderSections()
        else:
            series.saveJser()
            series.insertSection(2, "new-image", 0.00254, 0.05)
        expected = ztrace_points(series)
        sections = sorted(series.sections)
        recovered = recover_copy(series_jser, tmp_path)
    except BaseException:
        series.close()
        raise
    try:
        assert sorted(recovered.sections) == sections
        assert ztrace_points(recovered) == expected
    finally:
        recovered.close()
        series.close()


def test_recovery_after_deleting_the_current_section_opens_a_section_that_exists(
    series_jser, tmp_path
):
    series = reopen(series_jser)
    try:
        series.current_section = 2
        series.saveJser()
        series.deleteSections([2])
        # the caller still sees the deleted section, so it moves the field off it
        assert series.current_section == 2
        recovered = recover_copy(series_jser, tmp_path)
    except BaseException:
        series.close()
        raise
    try:
        assert sorted(recovered.sections) == [0, 1, 3, 4]
        assert recovered.current_section == 0
    finally:
        recovered.close()
        series.close()


def test_interrupt_while_saving_after_an_insert_keeps_every_section(
    series_jser, monkeypatch
):
    series = reopen(series_jser)
    try:
        sources = sorted(series.data["sections"][n]["src"] for n in series.sections)

        # Insert writes the series file before its new file exists, then
        # again once the numbers changed: the second write is interrupted
        real_save = series.save
        saves = []

        def interrupted_save():
            saves.append(1)
            if len(saves) == 2:
                raise KeyboardInterrupt
            real_save()

        monkeypatch.setattr(series, "save", interrupted_save)
        with pytest.raises(KeyboardInterrupt):
            series.insertSection(2, "new-image", 0.00254, 0.05)
        monkeypatch.undo()
        assert len(saves) == 2
        assert sorted(series.sections) == [0, 1, 2, 3, 4, 5]
        series.saveJser()
    finally:
        series.close()
    reopened = reopen(series_jser)
    try:
        kept = [reopened.data["sections"][n]["src"] for n in sorted(reopened.sections)]
        assert sorted(src for src in kept if src != "new-image") == sources
        assert kept[2] == "new-image"
    finally:
        reopened.close()
