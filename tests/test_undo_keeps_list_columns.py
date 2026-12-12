"""A series undo keeps the object list's column choices unless columns changed.

`SeriesState.applySeriesAttributes` puts back the stored `object_columns` only
when the step changed the user columns. The check compared `object_columns`
with `user_columns`, which never match, so every series undo put the column
choices back too: show `Volume`, undo a group add, and `Volume` was hidden
again. Real Series and SeriesStates; nothing under test is patched.
"""
import pytest

from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.datatypes import Series


@pytest.fixture
def series(series_jser):
    s = Series.openJser(str(series_jser))
    s.setSettingsStore(DictSettingsStore())
    s.setProgressReporter(NullProgressReporter)
    yield s
    s.setProgressReporter(None)
    s.close()


def _shown(series, column):
    return dict(series.getOption("object_columns"))[column]


def _show(series, column):
    cols = [
        (k, True if k == column else v)
        for k, v in series.getOption("object_columns")
    ]
    series.setOption("object_columns", cols)


def test_undoing_a_group_add_keeps_a_shown_column(series):
    states = SeriesStates(series)
    obj = sorted(series.data["objects"])[0]
    assert _shown(series, "Volume") is False

    states.addState()
    series.object_groups.add(group="probe_group", obj=obj)
    _show(series, "Volume")
    states.undoState()

    assert "probe_group" not in series.object_groups.getGroupList()
    assert _shown(series, "Volume") is True
    states.undoState(redo=True)
    assert "probe_group" in series.object_groups.getGroupList()
    assert _shown(series, "Volume") is True


def test_undoing_a_user_column_add_puts_the_columns_back(series):
    states = SeriesStates(series)
    before = list(series.getOption("object_columns"))

    states.addState()
    series.addUserCol("probe_col", ["a", "b"])
    series.setOption("object_columns", before + [("probe_col", True)])
    states.undoState()

    assert "probe_col" not in series.user_columns
    assert list(series.getOption("object_columns")) == before
    states.undoState(redo=True)
    assert "probe_col" in series.user_columns
    assert ("probe_col", True) in list(series.getOption("object_columns"))


@pytest.mark.parametrize("choose_before", [True, False])
def test_undo_of_a_user_column_keeps_personal_and_file_choices_separate(series, choose_before):
    from PyReconstruct.modules.constants.settings_domain import user_action

    series.code = "UNDO"  # MainWindow normally supplies this when opening a series.
    states = SeriesStates(series)
    assert not _shown(series, "Volume")
    if choose_before:
        with user_action():
            _show(series, "Volume")
    states.addState()
    series.addUserCol("probe_col", ["a", "b"])
    if choose_before:
        with user_action():
            series.clearPersonalColumns()
    else:
        with user_action():
            _show(series, "Volume")

    for redo in (False, True):
        states.undoState(redo=redo)
        assert ("probe_col" in series.user_columns) is redo
        assert not dict(series.options["object_columns"])["Volume"]
        assert _shown(series, "Volume") is not choose_before


def test_undo_of_a_user_column_preserves_a_new_shared_default(series):
    from PyReconstruct.modules.constants.settings_domain import user_action

    series.code = "UNDO"  # MainWindow normally supplies this when opening a series.
    states = SeriesStates(series)
    states.addState()
    series.addUserCol("probe_col", ["a", "b"])
    with user_action():
        _show(series, "Volume")
    assert series.setColumnsAsSeriesDefault()
    states.undoState()
    assert dict(series.options["object_columns"])["Volume"]
    assert "probe_col" not in dict(series.options["object_columns"])
