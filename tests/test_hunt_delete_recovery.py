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
    return {name: list(trace.points) for name, trace in series.ztraces.items()}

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

@pytest.mark.gui
def test_successful_delete_has_consistent_ztraces_on_crash_recovery(
    main_window, series_jser, tmp_path, gui_dialogs
):
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table, select_section

    mw = main_window
    _unlock_sections(mw)
    mw.saveToJser()
    assert not mw.series.modified
    expected_points = {
        name: [p for p in points if p[2] != 2]
        for name, points in ztrace_points(mw.series).items()
    }
    widget = open_section_table(mw)
    select_section(widget, 2)
    widget.deleteSections()
    assert ztrace_points(mw.series) == expected_points

    recovered = recover_copy(series_jser, tmp_path)
    try:
        assert sorted(recovered.sections) == [0, 1, 3, 4]
        stale = sorted({
            p[2] for pts in ztrace_points(recovered).values()
            for p in pts if p[2] not in recovered.sections
        })
        assert stale == []
        assert ztrace_points(recovered) == expected_points
    finally:
        recovered.close()
