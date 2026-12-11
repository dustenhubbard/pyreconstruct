"""A series reopened in the real window gets its lists back with their filters.

Fork #1344: closing a series kept which lists were open, but not their
filters. This runs the whole path in a real MainWindow: filter the lists, open
another series (the first one's layout is saved as it closes), open the first
series again, and look at its lists.
"""
import shutil

import pytest

pytestmark = pytest.mark.gui


@pytest.fixture
def memory_settings(main_window):
    """One in-memory settings store for every series this test opens.

    The layout is a per-series setting, written when a series closes and read
    when it opens, so the store has to outlast the series objects: the
    process-wide default is pointed at it, and the open series too. The
    main_window fixture stubs the window's layout capture so it cannot leak
    into the shared store; with this store in place the real capture runs,
    and the stub goes back before teardown closes the window.
    """
    from PyReconstruct.modules.backend.settings_store import (
        DictSettingsStore, set_default_settings_store,
    )

    store = DictSettingsStore()
    set_default_settings_store(store)
    previous = getattr(main_window.series, "_settings_store", None)
    main_window.series.setSettingsStore(store)
    del main_window._captureListLayout
    yield store
    main_window._captureListLayout = lambda: None
    set_default_settings_store(None)
    if main_window.series is not None and previous is not None:
        main_window.series.setSettingsStore(previous)


def test_reopened_series_lists_keep_their_filters(
    main_window, main_window_dialogs, memory_settings, series_jser, tmp_path
):
    window = main_window
    first_jser = window.series.jser_fp
    manager = window.field.table_manager
    names = sorted(window.series.data["objects"])

    manager.newTable("object")
    obj = manager.tables["object"][-1]
    obj.re_filters = {f"^{names[0]}$"}
    obj.cr_status_filter = {"Blank": True, "Needs curation": False, "Curated": True}
    manager.recreateTable(obj)
    rows = obj.table.model().rowCount()
    assert rows == 1
    manager.newTable("trace", section=window.field.section)
    trace = manager.tables["trace"][-1]
    trace.hide_filter = "unhidden"
    manager.recreateTable(trace)

    # a second series; its file name gives it its own code, so its
    # layout is kept apart
    other_jser = tmp_path / "other" / "other.jser"
    other_jser.parent.mkdir()
    shutil.copy(series_jser, other_jser)
    window.openSeries(jser_fp=str(other_jser), query_prev=False)
    assert window.series.jser_fp == str(other_jser)
    assert window.series.code != "series"

    window.openSeries(jser_fp=first_jser, query_prev=False)
    assert window.series.jser_fp == first_jser
    manager = window.field.table_manager
    back = manager.tables["object"][-1]
    assert back.re_filters == {f"^{names[0]}$"}
    assert back.cr_status_filter == obj.cr_status_filter
    assert back.table.model().rowCount() == rows
    assert "Filtered by: regex" in back.windowTitle()
    assert manager.tables["trace"][-1].hide_filter == "unhidden"
