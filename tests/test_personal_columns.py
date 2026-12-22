"""List and hover columns are each person's own, per series (fork #1347).

The .jser keeps its column options as the series default: what a person sees
who has no columns of their own for the series, and all an older
PyReconstruct reads. A column choice a person makes is kept in the settings
store of their OS account, per series code, and read first. Only
Series ▸ List and hover columns ▸ Set as series default writes the file's
columns, and Use series default goes back to them.
"""
import json
import shutil

import pytest

from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.constants.settings_domain import in_user_action, user_action
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.series import (
    PERSONAL_COLUMN_OPTIONS,
    PERSONAL_COLUMNS_PREFIX,
    SeriesOptionError,
)

KEY = PERSONAL_COLUMNS_PREFIX + "object_columns"


def _series(code="ABC", store=None):
    """A series with default file options, a code and its own store."""
    series = Series.__new__(Series)
    series.options = Series.getEmptyDict()["options"]
    series.code = code
    series.modified = False
    series.user_columns = {}
    series.setSettingsStore(store if store is not None else DictSettingsStore())
    return series


def _stored(store):
    """What a DictSettingsStore holds, without the scopes a read only opened."""
    return {code: values for code, values in store._data.items() if values}


def _flipped(columns, name="Volume"):
    return [(n, (not shown) if n == name else shown) for n, shown in columns]


# --- the read order -----------------------------------------------------------


def test_a_personal_value_comes_before_the_file_and_the_default():
    series = _series()
    default = series.getOption("object_columns", get_default=True)
    file_value = _flipped(default, "Count")
    series.options["object_columns"] = list(file_value)
    assert series.getOption("object_columns") == file_value

    mine = _flipped(default, "Volume")
    with user_action():
        series.setOption("object_columns", mine)
    assert series.getOption("object_columns") == mine
    assert series.getOption("object_columns", get_default=True) == default
    # the file's value and the modified flag are untouched
    assert series.options["object_columns"] == file_value
    assert not series.modified


def test_the_choice_is_stored_as_json_under_the_series_code():
    store = DictSettingsStore()
    series = _series(store=store)
    mine = _flipped(series.getOption("trace_columns"), "Feret")
    with user_action():
        series.setOption("trace_columns", mine)
    raw = store.value("ABC", PERSONAL_COLUMNS_PREFIX + "trace_columns", str)
    assert json.loads(raw) == [list(pair) for pair in mine]
    assert _stored(store).keys() == {"ABC"}


@pytest.mark.parametrize("option_name", PERSONAL_COLUMN_OPTIONS)
def test_every_column_option_is_personal(option_name):
    series = _series()
    before = series.getOption(option_name)
    mine = [(name, not shown) for name, shown in before]
    with user_action():
        series.setOption(option_name, mine)
    assert series.getOption(option_name) == mine
    assert series.options[option_name] == before
    assert not series.modified


def test_an_empty_personal_hover_choice_is_a_value():
    store = DictSettingsStore()
    series = _series(store=store)
    store.set_value("ABC", PERSONAL_COLUMNS_PREFIX + "hover_columns", "[]")
    assert series.options["hover_columns"]
    assert series.getOption("hover_columns") == []


@pytest.mark.parametrize("raw", ["not json", '{"Range": true}', '[["Range"]]', "[[1, true]]", '[["Range", "false"]]'])
def test_a_damaged_personal_value_is_ignored_and_left_alone(raw):
    store = DictSettingsStore()
    series = _series(store=store)
    store.set_value("ABC", KEY, raw)
    assert series.getOption("object_columns") == series.options["object_columns"]
    assert store.value("ABC", KEY, str) == raw


def test_a_damaged_file_value_still_names_the_option_without_a_personal_value():
    series = _series()
    series.options["object_columns"] = ["Range", "Count"]
    with pytest.raises(SeriesOptionError):
        series.getOption("object_columns")
    with user_action():
        series.setOption("object_columns", [("Range", True)])
    assert series.getOption("object_columns")[0] == ("Range", True)


def test_a_stale_personal_value_follows_new_defaults_and_user_columns_without_a_write():
    store = DictSettingsStore()
    series = _series(store=store)
    series.user_columns = {"kept": ["a"], "added": ["b"]}
    stored = [["Range", False], ["gone", True], ["kept", False]]
    store.set_value("ABC", KEY, json.dumps(stored))
    shown = series.getOption("object_columns")
    names = [name for name, _ in shown]
    assert shown[:2] == [("Range", False), ("kept", False)]
    assert "gone" not in names
    assert ("added", True) in shown
    # columns added to the defaults since it was stored come at the end
    for name, value in Series.getEmptyDict()["options"]["object_columns"][1:]:
        assert (name, value) in shown
    assert json.loads(store.value("ABC", KEY, str)) == stored
    # the list writes back what it read: nothing changes
    series.setOption("object_columns", shown)
    assert json.loads(store.value("ABC", KEY, str)) == stored


# --- what writes a personal value, and what does not ------------------------------


def test_an_automatic_write_goes_to_the_file_until_there_is_a_personal_value():
    store = DictSettingsStore()
    series = _series(store=store)
    columns = series.getOption("section_columns") + [("extra", True)]
    series.setOption("section_columns", columns)
    assert series.options["section_columns"] == columns
    assert not store.contains("ABC", PERSONAL_COLUMNS_PREFIX + "section_columns")
    assert not series.modified

    mine = _flipped(series.getOption("section_columns"), "Thickness")
    with user_action():
        series.setOption("section_columns", mine)
    automatic = _flipped(mine, "Comment")
    series.setOption("section_columns", automatic)
    assert series.getOption("section_columns") == automatic
    assert series.options["section_columns"] == columns


def test_choosing_what_is_already_shown_stores_nothing():
    store = DictSettingsStore()
    series = _series(store=store)
    with user_action():
        for name in PERSONAL_COLUMN_OPTIONS:
            series.setOption(name, [list(pair) for pair in series.getOption(name)])
    assert _stored(store) == {}
    assert not series.modified


@pytest.mark.parametrize("code", ["", None])
def test_a_series_without_a_code_keeps_its_columns_in_the_file(code):
    store = DictSettingsStore()
    series = _series(code=code, store=store)
    mine = _flipped(series.getOption("object_columns"))
    with user_action():
        series.setOption("object_columns", mine)
    assert series.options["object_columns"] == mine
    assert series.modified
    assert _stored(store) == {}


def test_the_welcome_series_keeps_its_columns_in_the_file(monkeypatch, tmp_path):
    series = _series()
    series.filepath = str(tmp_path / "welcome.ser")
    monkeypatch.setattr(Series, "isWelcomeSeries", lambda self: True)
    mine = _flipped(series.getOption("object_columns"))
    with user_action():
        series.setOption("object_columns", mine)
    assert series.options["object_columns"] == mine
    assert _stored(series._settingsStore()) == {}


def test_each_series_code_has_its_own_columns():
    store = DictSettingsStore()
    mine = _series("ABC", store)
    other = _series("XYZ", store)
    chosen = _flipped(mine.getOption("object_columns"))
    with user_action():
        mine.setOption("object_columns", chosen)
    assert other.getOption("object_columns") == other.options["object_columns"]
    assert _series("ABC", store).getOption("object_columns") == chosen


# --- the two Series menu actions ----------------------------------------------------


def test_set_as_series_default_writes_the_shown_columns_into_the_file():
    store = DictSettingsStore()
    series = _series(store=store)
    assert not series.setColumnsAsSeriesDefault()
    assert not series.modified
    chosen = {
        name: [(n, not shown) for n, shown in series.getOption(name)]
        for name in PERSONAL_COLUMN_OPTIONS
    }
    with user_action():
        for name, value in chosen.items():
            series.setOption(name, value)
    assert series.setColumnsAsSeriesDefault()
    assert series.modified
    for name, value in chosen.items():
        assert series.options[name] == value
        # the person's own value stays
        assert store.contains("ABC", PERSONAL_COLUMNS_PREFIX + name)


def test_use_series_default_removes_only_this_series_personal_columns():
    store = DictSettingsStore()
    series = _series(store=store)
    other = _series("XYZ", store)
    file_value = list(series.options["object_columns"])
    with user_action():
        series.setOption("object_columns", _flipped(file_value))
        series.setOption("hover_columns", [("Name", True)])
        other.setOption("object_columns", _flipped(file_value))
    assert series.hasPersonalColumns()
    with user_action():
        assert series.clearPersonalColumns()
    assert not series.hasPersonalColumns()
    assert "ABC" not in _stored(store)
    assert series.getOption("object_columns") == file_value
    assert other.hasPersonalColumns()
    assert not series.modified
    with user_action():
        assert not series.clearPersonalColumns()


# --- in PyReconstruct, saved and reopened -------------------------------------------


def _series_record(path):
    """The parsed .jser and its series record ("series" once saved here)."""
    data = json.loads(path.read_text())
    if "series" in data:
        return data, data["series"]
    return data, next(value for key, value in data.items() if key.endswith(".ser"))


def _file_columns(path, option_name="object_columns"):
    return [tuple(pair) for pair in _series_record(path)[1]["options"][option_name]]


def _personal_keys(series):
    store = series._settingsStore()
    return [
        name for name in PERSONAL_COLUMN_OPTIONS
        if store.contains(series.code, PERSONAL_COLUMNS_PREFIX + name)
    ]


def _set_object_columns(monkeypatch, table, columns):
    from PyReconstruct.modules.gui.table import data_table

    class Dialog:
        def __init__(self, *args):
            pass

        def exec(self):
            return [list(c) for c in columns], True

    with monkeypatch.context() as patch:
        patch.setattr(data_table, "TableColumnsDialog", Dialog)
        table.setColumns()


def _copy(series_jser, tmp_path, name, edit=None):
    path = tmp_path / name / f"{name}.jser"
    path.parent.mkdir()
    shutil.copy(series_jser, path)
    if edit is not None:
        data, record = _series_record(path)
        edit(record)
        path.write_text(json.dumps(data))
    return path


@pytest.mark.gui
def test_columns_survive_a_newer_copy_and_a_recipient_sees_the_file(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch, local_series_settings
):
    window = main_window
    first = window.series.jser_fp
    window.saveToJser()
    on_disk = _file_columns(series_jser)
    assert window.series.code and not window.series.modified

    manager = window.field.table_manager
    manager.newTable("object")
    mine = _flipped(manager.tables["object"][-1].columns)
    _set_object_columns(monkeypatch, manager.tables["object"][-1], mine)
    assert not window.series.modified
    assert not window.windowTitle().endswith("*")
    assert _personal_keys(window.series) == ["object_columns"]

    # a newer copy with the same code, saved by someone with other columns
    sender = _flipped(on_disk, "Count")
    newer = _copy(series_jser, tmp_path, "newer",
                  lambda record: record["options"].update(object_columns=sender))
    window.openSeries(jser_fp=str(newer))
    assert main_window_dialogs.save_prompts == 0
    assert window.series.code == _series_record(series_jser)[1]["code"]
    assert [tuple(c) for c in window.series.getOption("object_columns")] == mine

    # the first file was never written by the column change
    assert _file_columns(series_jser) == on_disk
    window.openSeries(jser_fp=first, query_prev=False)
    assert [tuple(c) for c in window.series.getOption("object_columns")] == mine

    # an unrelated series shows its own file's columns
    unrelated = _copy(series_jser, tmp_path, "unrelated",
                      lambda record: record.update(code="UNRELATED"))
    window.openSeries(jser_fp=str(unrelated), query_prev=False)
    assert window.series.code == "UNRELATED"
    assert [tuple(c) for c in window.series.getOption("object_columns")] == on_disk

    # a recipient: the same file, read through another account's empty store
    window.openSeries(jser_fp=str(newer), query_prev=False)
    local_series_settings(window)
    window.field.table_manager.newTable("object")
    table = window.field.table_manager.tables["object"][-1]
    assert [tuple(c) for c in table.columns] == sender
    assert [tuple(c) for c in window.series.getOption("object_columns")] == sender


@pytest.mark.gui
def test_set_as_series_default_is_saved_and_use_series_default_shows_the_file(
    main_window, main_window_dialogs, series_jser, monkeypatch
):
    window = main_window
    window.saveToJser()
    on_disk = _file_columns(series_jser)
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    mine = _flipped(on_disk)
    _set_object_columns(monkeypatch, table, mine)

    # declining changes nothing
    main_window_dialogs.confirm_accepted = False
    window.setColumnsAsSeriesDefault()
    assert not window.series.modified
    main_window_dialogs.confirm_accepted = True
    window.setColumnsAsSeriesDefault()
    assert window.series.modified
    assert window.windowTitle().endswith("*")
    window.saveToJser()
    assert _file_columns(series_jser) == mine
    hover = _file_columns(series_jser, "hover_columns")
    assert hover == [tuple(c) for c in window.series.getOption("hover_columns")]
    assert not window.series.modified

    # a second press has nothing to write
    notices = len(main_window_dialogs.notices)
    window.setColumnsAsSeriesDefault()
    assert not window.series.modified
    assert len(main_window_dialogs.notices) == notices + 2

    # back to the file: change my own columns again, then use the default
    _set_object_columns(monkeypatch, table, on_disk)
    assert [tuple(c) for c in table.columns] == on_disk
    # removed as a user action, which a store awaiting migration still takes
    store = window.series._settingsStore()
    removed = []
    real_remove = store.remove
    monkeypatch.setattr(
        store, "remove",
        lambda code, key: removed.append(in_user_action()) or real_remove(code, key),
    )
    window.useSeriesDefaultColumns()
    assert removed == [True]
    assert _personal_keys(window.series) == []
    assert [tuple(c) for c in table.columns] == mine
    assert window.field.hover_columns == hover
    assert not window.series.modified
    assert _file_columns(series_jser) == mine


@pytest.mark.gui
def test_toggling_curation_alone_survives_close_and_reopen(
    main_window, main_window_dialogs, series_jser, tmp_path
):
    """View ▸ Toggle curation in object lists, and nothing else."""
    window = main_window
    window.saveToJser()
    on_disk = _file_columns(series_jser)
    manager = window.field.table_manager
    manager.newTable("object")
    manager.newTable("object")
    assert not dict(on_disk)["Curate"]

    window.togglecuration_act.trigger()
    for table in manager.tables["object"]:
        assert dict(table.columns)["Curate"]
        assert "CR" in table.horizontal_headers
    assert not window.series.modified

    other = _copy(series_jser, tmp_path, "other")
    window.openSeries(jser_fp=str(other))
    assert main_window_dialogs.save_prompts == 0
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    assert dict(window.series.getOption("object_columns"))["Curate"]
    assert _file_columns(series_jser) == on_disk


@pytest.mark.gui
def test_reading_and_rebuilding_lists_stores_no_personal_columns(main_window, monkeypatch):
    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PySide6.QtCore import QTimer

    window = main_window
    manager = window.field.table_manager
    for name in ("object", "section", "flag", "ztrace"):
        manager.newTable(name)
    manager.newTable("trace", section=window.field.section)
    manager.recreateTables()
    window.field.series_states.addState()

    original = AllOptionsDialog.exec

    def accept(dialog):
        QTimer.singleShot(0, dialog.accept)
        return original(dialog)

    # AllOptionsDialog inherits exec. Assigning the original back by hand would
    # leave it a copy of its own, and a later test that replaces QDialog.exec
    # would open the real window and wait for a click; the undo here removes it
    with monkeypatch.context() as patch:
        patch.setattr(AllOptionsDialog, "exec", accept)
        window.allOptions()
    assert "exec" not in vars(AllOptionsDialog)
    assert _personal_keys(window.series) == []
    assert not window.series.modified


@pytest.mark.gui
def test_the_saved_file_keeps_the_keys_and_shapes_an_older_version_reads(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch
):
    """Older PyReconstruct reads the column options from the .jser only.

    A personal choice leaves the file's column keys, shapes and values as they
    were, even when the series is saved for another edit. A column change an
    older version saves into the file shows here after Use series default.
    """
    window = main_window
    window.saveToJser()
    on_disk = _file_columns(series_jser)
    manager = window.field.table_manager
    manager.newTable("object")
    mine = _flipped(on_disk)
    _set_object_columns(monkeypatch, manager.tables["object"][-1], mine)
    window.series.modified = True  # an ordinary save, for some other edit
    window.saveToJser()
    options = _series_record(series_jser)[1]["options"]
    assert set(options) == set(Series.getEmptyDict()["options"])
    for name in PERSONAL_COLUMN_OPTIONS:
        assert all(isinstance(pair, list) and len(pair) == 2 for pair in options[name])
    assert _file_columns(series_jser) == on_disk

    # an older version saved other columns into the file
    data, record = _series_record(series_jser)
    older = _flipped(on_disk, "Count")
    record["options"]["object_columns"] = older
    series_jser.write_text(json.dumps(data))
    window.openSeries(jser_fp=str(_copy(series_jser, tmp_path, "elsewhere")))
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    assert [tuple(c) for c in window.series.getOption("object_columns")] == mine
    window.useSeriesDefaultColumns()
    assert [tuple(c) for c in window.series.getOption("object_columns")] == older
    assert _personal_keys(window.series) == []


def test_an_open_series_reads_updated_preferences_after_an_edit_or_reset():
    store = DictSettingsStore()
    first = _series(store=store)
    second = _series(store=store)
    original = first.getOption("object_columns")
    with user_action():
        second.setOption("object_columns", _flipped(original))
    assert first.getOption("object_columns") == _flipped(original)
    with user_action():
        second.clearPersonalColumns()
    assert first.getOption("object_columns") == original


@pytest.mark.gui
def test_rebuilding_an_open_list_does_not_save_its_layout(main_window, monkeypatch):
    series = main_window.series
    manager = main_window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    shared = series.getOption("object_columns")
    mine = _flipped(shared)
    _set_object_columns(monkeypatch, table, mine)
    # Another window clears its preference while this list is still open.
    assert series.clearPersonalColumns()
    series.addUserCol("Review", ["yes"])
    table.createTable()
    assert ("Volume" in table.horizontal_headers) == dict(mine)["Volume"]
    assert "Review" in table.horizontal_headers
    assert dict(series.options["object_columns"]) == dict(shared, Review=True)
    assert not series.hasPersonalColumns()
    table.refreshColumns()
    assert ("Volume" in table.horizontal_headers) == dict(shared)["Volume"]


@pytest.mark.gui
def test_undo_with_a_damaged_shared_layout(main_window, main_window_dialogs, monkeypatch):
    window = main_window
    series = window.series
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    _set_object_columns(monkeypatch, table, _flipped(table.columns))
    series.options["object_columns"] = None
    main_window_dialogs.responses.append((["Review", ["ok"]], True))
    window.field.addUserCol()
    states = window.field.series_states
    assert "Review" in series.user_columns
    window.undo()
    assert "Review" not in series.user_columns
    assert len(states.redos) == 1 and not states.undos
    window.undo(redo=True)
    assert "Review" in series.user_columns
    assert series.options["object_columns"] is None


@pytest.mark.gui
def test_undo_keeps_builtin_curation(main_window, main_window_dialogs):
    window = main_window
    manager = window.field.table_manager
    manager.newTable("object")
    original = window.series.getOption("object_columns")
    main_window_dialogs.responses.append((["Curate", ["ok"]], True))
    window.field.addUserCol()
    assert "Curate" in window.series.user_columns
    window.undo()
    assert window.series.getOption("object_columns") == original
    manager.toggleCuration()
    assert dict(window.series.getOption("object_columns"))["Curate"] != dict(original)["Curate"]


@pytest.mark.gui
def test_undo_restores_hidden_column_in_place(main_window, main_window_dialogs, monkeypatch):
    window = main_window
    window.series.addUserCol("Review", ["ok"])
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    columns = [("Review", False)] + [tuple(row) for row in table.columns if row[0] != "Review"]
    _set_object_columns(monkeypatch, table, columns)
    main_window_dialogs.responses.append((["Review"], True))
    table.removeUserCol()
    assert "Review" not in window.series.user_columns
    window.undo()
    assert table.columns == columns
    assert "Review" not in table.horizontal_headers


@pytest.mark.gui
def test_sharing_refreshes_a_second_window(main_window, series_jser, tmp_path, monkeypatch):
    from PyReconstruct.modules.gui.main import MainWindow

    window = main_window
    window.saveToJser()
    other = MainWindow(str(_copy(series_jser, tmp_path, "copy")))
    # Match the main_window fixture. The other window must not reopen its
    # docked list in the next test using this series code.
    other._captureListLayout = lambda: None
    try:
        assert window.series.code == other.series.code
        for target, column in ((window, "Volume"), (other, "Radius")):
            manager = target.field.table_manager
            manager.newTable("object")
            table = manager.tables["object"][-1]
            _set_object_columns(monkeypatch, table, _flipped(target.series.options["object_columns"], column))
        first = window.field.table_manager.tables["object"][-1]
        window.setColumnsAsSeriesDefault()
        window.saveToJser()
        saved = _file_columns(series_jser)
        assert first.columns == saved == table.columns
        _set_object_columns(monkeypatch, first, _flipped(saved))
        other.useSeriesDefaultColumns()
        window.useSeriesDefaultColumns()
        assert first.columns == saved
    finally:
        other.close()
        other.deleteLater()


@pytest.mark.gui
def test_a_change_during_confirmation_cannot_be_shared(main_window, monkeypatch, local_series_settings):
    from PyReconstruct.modules.gui.main import main_window as module

    series = local_series_settings(main_window)
    other = _series(series.code, series._settingsStore())
    shared = series.getOption("object_columns")
    with user_action():
        series.setOption("object_columns", _flipped(shared))

    def confirm(*args, **kwargs):
        with user_action():
            other.setOption("object_columns", _flipped(shared, "Radius"))
        return True

    monkeypatch.setattr(module, "notifyConfirm", confirm)
    main_window.setColumnsAsSeriesDefault()
    assert series.options["object_columns"] == shared
    assert not series.modified


@pytest.mark.gui
def test_inferred_code_refreshes_hover(main_window, series_jser, tmp_path):
    from PyReconstruct.modules.gui.dialog.hover_columns import HoverColumnsOptionWidget

    window = main_window
    window.saveToJser()
    code = window.series.code
    newer = _copy(series_jser, tmp_path, code, lambda record: record.update(code=""))
    widget = HoverColumnsOptionWidget(window, window.series)
    widget.columns = _flipped(widget.columns, "Host")
    widget._changed = True
    widget.set()
    window.openSeries(jser_fp=str(newer))
    assert window.series.code == code
    assert not dict(window.field.hover_columns)["Host"]


@pytest.mark.gui
def test_changing_code_refreshes_columns(main_window, main_window_dialogs, monkeypatch):
    window = main_window
    code = window.series.code
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    _set_object_columns(monkeypatch, table, _flipped(table.columns))
    for target, expected in (("OTHER", False), (code, True)):
        main_window_dialogs.responses.append(([target], True))
        window.setseriescode_act.trigger()
        assert window.series.code == target
        assert ("Volume" in table.horizontal_headers) is expected


@pytest.mark.gui
def test_reset_keeps_working_columns_if_the_file_is_damaged(
    main_window, main_window_dialogs, monkeypatch
):
    window = main_window
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    _set_object_columns(monkeypatch, table, _flipped(table.columns))
    window.series.options["object_columns"] = None
    window.useSeriesDefaultColumns()
    assert window.series.hasPersonalColumns()
    assert "Volume" in table.horizontal_headers
    assert "object_columns" in main_window_dialogs.notices[-1]


@pytest.mark.gui
def test_reset_leaves_a_newer_personal_choice_alone(main_window, monkeypatch, local_series_settings):
    from PyReconstruct.modules.gui.main import main_window as module

    series = local_series_settings(main_window)
    other = _series(series.code, series._settingsStore())
    shared = series.getOption("object_columns")
    with user_action():
        series.setOption("object_columns", _flipped(shared))
    newer = _flipped(shared, "Radius")

    def confirm(*args, **kwargs):
        with user_action():
            other.setOption("object_columns", newer)
        return True

    monkeypatch.setattr(module, "notifyConfirm", confirm)
    main_window.useSeriesDefaultColumns()
    assert dict(series.getOption("object_columns"))["Radius"] == dict(newer)["Radius"]
    assert series.hasPersonalColumns()


@pytest.mark.gui
def test_one_options_submission_uses_one_code(main_window, monkeypatch, local_series_settings):
    from PySide6.QtWidgets import QCheckBox

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PyReconstruct.modules.gui.dialog.hover_columns import HoverColumnsDialog

    series = local_series_settings(main_window)
    old_code = series.code
    store = series._settingsStore()
    target = _series("NEWCODE", store)
    with user_action():
        target.setOption("section_columns", _flipped(target.getOption("section_columns"), "Comment"))

    def toggle(page, name):
        next(box for box in page.findChildren(QCheckBox) if box.text() == name).click()

    def configure(dialog):
        toggle(dialog, "Host")
        dialog.accept()
        return dialog.columns, True

    def edit(dialog):
        pages = dialog.all_widgets
        pages["series_code"].inputs[0].widget.setText(target.code)
        pages["hover_columns"].configure()
        toggle(pages["object_columns"], "Volume")
        return dialog.accept()

    monkeypatch.setattr(HoverColumnsDialog, "exec", configure)
    monkeypatch.setattr(AllOptionsDialog, "exec", edit)
    main_window.allOptions()
    assert series.code == target.code
    assert not _series(old_code, store).hasPersonalColumns()
    assert not dict(main_window.field.hover_columns)["Host"]
    assert dict(series.getOption("object_columns"))["Volume"]
    assert dict(series.getOption("section_columns"))["Comment"]


@pytest.mark.gui
def test_reset_checks_hidden_choices(main_window, monkeypatch, local_series_settings):
    from PyReconstruct.modules.gui.main import main_window as module

    series = local_series_settings(main_window)
    other = _series(series.code, series._settingsStore())
    other.user_columns["Review"] = ["ok"]
    columns = _flipped(series.getOption("object_columns"))
    with user_action():
        series.setOption("object_columns", columns)

    def confirm(*args, **kwargs):
        with user_action():
            other.setOption("object_columns", columns + [("Review", False)])
        assert series.getOption("object_columns") == columns
        return True

    monkeypatch.setattr(module, "notifyConfirm", confirm)
    main_window.useSeriesDefaultColumns()
    assert other.hasPersonalColumns()
    assert not dict(other.getOption("object_columns"))["Review"]


@pytest.mark.gui
def test_switch_checks_exposed_defaults(main_window, main_window_dialogs, monkeypatch):
    window = main_window
    original = window.series.code
    manager = window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    _set_object_columns(monkeypatch, table, _flipped(table.columns))
    window.series.options["object_columns"] = ["broken"]
    main_window_dialogs.responses.append((["FRESH"], True))
    window.setSeriesCode()
    assert window.series.code == original
    assert "Volume" in table.horizontal_headers
    assert "object_columns" in main_window_dialogs.notices[-1]


@pytest.mark.gui
def test_curation_between_delete_and_undo(main_window, main_window_dialogs, monkeypatch):
    main_window.series.addUserCol("Review", ["ok"])
    manager = main_window.field.table_manager
    manager.newTable("object")
    table = manager.tables["object"][-1]
    columns = [("Review", False)] + [tuple(row) for row in table.columns if row[0] != "Review"]
    _set_object_columns(monkeypatch, table, columns)
    main_window_dialogs.responses.append((["Review"], True))
    table.removeUserCol()
    manager.toggleCuration()
    main_window.undo()
    assert table.columns == _flipped(columns, "Curate")
    main_window.undo(redo=True)
    assert "Review" not in dict(table.columns)
    assert dict(table.columns)["Curate"] == dict(_flipped(columns, "Curate"))["Curate"]


@pytest.mark.gui
def test_options_checks_the_new_code_before_saving_any_edits(
    main_window, monkeypatch, local_series_settings
):
    from PyReconstruct.modules.gui.dialog import all_options

    series = local_series_settings(main_window)
    original = series.code
    with user_action():
        series.setOption("object_columns", _flipped(series.getOption("object_columns")))
    series.options["object_columns"] = None
    notices = []
    monkeypatch.setattr(all_options, "notify", notices.append)
    dialog = all_options.AllOptionsDialog(main_window, series)
    field = dialog.all_widgets["series_code"].inputs[0].widget
    field.setText("OTHER")
    assert not dialog.accept()
    assert series.code == original
    assert "object_columns" in notices[-1]

    # A working personal choice at the destination still covers the bad default.
    other = _series("OTHER", series._settingsStore())
    with user_action():
        other.setOption("object_columns", _flipped(other.getOption("object_columns"), "Radius"))
    assert dialog.accept()
    assert series.code == "OTHER"
    assert series.getOption("object_columns") == other.getOption("object_columns")


@pytest.mark.gui
@pytest.mark.parametrize("route", ["options", "options_with_volume", "menu"])
def test_code_edit_survives_normal_close(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch, route
):
    from PySide6.QtWidgets import QCheckBox

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PyReconstruct.modules.gui.main import main_window as module

    window = main_window
    window.saveToJser()
    old_code = window.series.code
    other = _copy(series_jser, tmp_path, "before")
    prompts = []
    monkeypatch.setattr(module, "saveNotify", lambda: prompts.append(True) or "yes")

    def edit(dialog):
        pages = dialog.all_widgets
        pages["series_code"].inputs[0].widget.setText("OTHER")
        if route == "options_with_volume":
            boxes = pages["object_columns"].findChildren(QCheckBox)
            next(box for box in boxes if box.text() == "Volume").click()
        return dialog.accept()

    if route == "menu":
        main_window_dialogs.responses.append((["OTHER"], True))
        window.setSeriesCode()
    else:
        monkeypatch.setattr(AllOptionsDialog, "exec", edit)
        window.allOptions()
    assert window.series.code == "OTHER"
    title = window.windowTitle()
    window.openSeries(jser_fp=str(other))
    assert window.series.code == old_code
    assert not dict(window.series.getOption("object_columns"))["Volume"]
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    assert prompts == [True]
    assert title.endswith("*")
    assert window.series.code == "OTHER"
    assert dict(window.series.getOption("object_columns"))["Volume"] == (route == "options_with_volume")
    assert not dict(_file_columns(series_jser))["Volume"]


@pytest.mark.gui
def test_canceled_or_unchanged_code_stays_clean(main_window, monkeypatch):
    from PyReconstruct.modules.gui.main import main_window as module

    main_window.saveToJser()
    original = main_window.series.code
    answers = iter([([original], True), (["OTHER"], False), ([""], True), (None, False)])
    monkeypatch.setattr(module.QuickDialog, "get", lambda *args, **kwargs: next(answers))
    for _ in range(3):
        main_window.setSeriesCode()
        assert main_window.series.code == original
        assert not main_window.series.modified


@pytest.mark.gui
def test_returning_column_has_one_layout_in_both_lists(main_window, main_window_dialogs, monkeypatch):
    window = main_window
    window.series.addUserCol("Review", ["ok"])
    manager = window.field.table_manager
    manager.newTable("object")
    first = manager.tables["object"][-1]
    columns = [("Review", False)] + [tuple(row) for row in first.columns if row[0] != "Review"]
    _set_object_columns(monkeypatch, first, columns)
    main_window_dialogs.responses.append((["Review"], True))
    first.removeUserCol()
    main_window_dialogs.responses.append((["Review", ["ok"]], True))
    window.field.addUserCol()
    manager.newTable("object")
    for table in manager.tables["object"]:
        assert table.columns == columns
        assert "Review" not in table.horizontal_headers
    window.undo()
    assert all("Review" not in dict(t.columns) for t in manager.tables["object"])
    window.undo(redo=True)
    for table in manager.tables["object"]:
        table.refreshColumns()
        assert table.columns == columns
        assert "Review" not in table.horizontal_headers


@pytest.mark.gui
@pytest.mark.parametrize("flag", [False, 0, "false", 1, "true"])
def test_curation_preserves_file_visibility(
    main_window, series_jser, tmp_path, flag
):
    window = main_window
    window.saveToJser()

    def edit(record):
        columns = record["options"]["object_columns"]
        next(row for row in columns if row[0] == "Volume")[1] = flag

    path = _copy(series_jser, tmp_path, "legacy", edit)
    window.openSeries(jser_fp=str(path))
    manager = window.field.table_manager
    manager.newTable("object")
    manager.toggleCuration()
    layout = dict(window.series.getOption("object_columns"))
    assert layout["Curate"] is True
    assert layout["Volume"] is (flag in (1, "true"))
    assert dict(_file_columns(path))["Volume"] == flag


def test_bad_visibility_cannot_replace_working_columns():
    series = _series()
    with user_action():
        series.setOption("object_columns", _flipped(series.getOption("object_columns")))
    working = series.getOption("object_columns")
    series.options["object_columns"] = [("Volume", "broken")]
    with pytest.raises(SeriesOptionError, match="object_columns"):
        series.validateSharedColumns("OTHER")
    with user_action(), pytest.raises(SeriesOptionError, match="object_columns"):
        series.setOption("object_columns", [("Volume", "broken")])
    assert series.getOption("object_columns") == working
