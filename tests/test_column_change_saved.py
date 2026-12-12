"""A list column change on its own is kept (fork #1346, fork #1347).

Changing a list's columns stored them in the series options, but did not mark
the series modified, and closing an unmodified series writes nothing, so the
change was lost unless some other edit was saved with it. An option kept in
the .jser that the user sets now marks the series modified; the columns a list
fills in by itself as it opens do not, so viewing a series never asks to save
it. List and hover columns are each person's own since fork #1347: a change
is kept on this computer at once, and the file and the modified flag are left
alone (tests/test_personal_columns.py).
"""
import json
import shutil

import pytest

from PyReconstruct.modules.constants.settings_domain import user_action
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.series import PERSONAL_COLUMN_OPTIONS, PERSONAL_COLUMNS_PREFIX

pytestmark = pytest.mark.gui


def _bare_series():
    series = Series.__new__(Series)
    series.options = {"small_dist": 0.1}
    series.modified = False
    return series


def test_a_user_set_file_option_marks_the_series_modified():
    series = _bare_series()
    with user_action():
        series.setOption("small_dist", 0.5)
    assert series.options["small_dist"] == 0.5
    assert series.modified


def test_an_automatic_or_unchanged_file_option_leaves_it_unmodified():
    series = _bare_series()
    series.setOption("small_dist", 0.5)          # not a user action
    with user_action():
        series.setOption("small_dist", 0.5)      # same value
    assert series.options["small_dist"] == 0.5
    assert not series.modified


def test_a_column_change_alone_survives_close_and_reopen(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch
):
    from PyReconstruct.modules.gui.table import data_table

    window = main_window
    first_jser = window.series.jser_fp
    manager = window.field.table_manager
    manager.newTable("object")
    obj = manager.tables["object"][-1]
    assert not window.series.modified
    flipped = [(name, not shown) for name, shown in obj.columns]

    class Dialog:
        def __init__(self, *args):
            pass

        def exec(self):
            return [list(c) for c in flipped], True

    monkeypatch.setattr(data_table, "TableColumnsDialog", Dialog)
    obj.setColumns()
    # kept as this person's own columns: nothing to save in the file
    assert not window.series.modified
    assert not window.windowTitle().endswith("*")

    # close it the way a user does: open another series (an unmodified series
    # is closed without asking to save)
    from PyReconstruct.modules.gui.main import main_window as main_window_module

    asked = []
    monkeypatch.setattr(
        main_window_module, "saveNotify", lambda: asked.append(1) or "yes"
    )
    other_jser = tmp_path / "other" / "other.jser"
    other_jser.parent.mkdir()
    shutil.copy(series_jser, other_jser)
    window.openSeries(jser_fp=str(other_jser))
    assert asked == []
    window.openSeries(jser_fp=first_jser, query_prev=False)
    assert window.series.jser_fp == first_jser
    assert [tuple(c) for c in window.series.getOption("object_columns")] == flipped
    # the file on disk keeps the columns it had
    data = json.loads(series_jser.read_text())
    on_disk = data["series"]["options"]
    assert [tuple(c) for c in on_disk["object_columns"]] == [
        (name, not shown) for name, shown in flipped
    ]


def test_opening_a_list_does_not_mark_the_series_modified(main_window):
    window = main_window
    for name in ("object", "section", "flag", "ztrace"):
        window.field.table_manager.newTable(name)
    window.field.table_manager.newTable("trace", section=window.field.section)
    assert not window.series.modified


@pytest.mark.parametrize("dialog_name", ["options", "object", "hover"])
def test_accepting_unchanged_options_keeps_the_series_clean(
    main_window, monkeypatch, dialog_name
):
    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PyReconstruct.modules.gui.dialog.hover_columns import HoverColumnsDialog
    from PyReconstruct.modules.gui.dialog.table_columns import TableColumnsDialog

    if dialog_name == "object":
        manager = main_window.field.table_manager
        manager.newTable("object")
        dialog_type = TableColumnsDialog
        configure = manager.tables["object"][-1].setColumns
    elif dialog_name == "hover":
        dialog_type = HoverColumnsDialog
        configure = main_window.field.configureHoverColumns
    else:
        dialog_type = AllOptionsDialog
        configure = main_window.allOptions

    original_exec = dialog_type.exec
    accepted = []

    def accept_unchanged(dialog):
        if dialog_name != "options":
            name = dialog.columns[0][0]
            dialog.checkColumn(name)
            dialog.checkColumn(name)
        dialog.accepted.connect(lambda: accepted.append(True))
        QTimer.singleShot(0, dialog.accept)
        return original_exec(dialog)

    monkeypatch.setattr(dialog_type, "exec", accept_unchanged)
    configure()
    assert accepted == [True]
    assert not main_window.series.modified
    assert not main_window.windowTitle().endswith("*")
    store = main_window.series._settingsStore()
    assert not any(
        store.contains(main_window.series.code, PERSONAL_COLUMNS_PREFIX + name)
        for name in PERSONAL_COLUMN_OPTIONS
    )


def test_reordering_columns_marks_the_series_and_accepting_again_keeps_it_modified():
    series = _bare_series()
    series.options["object_columns"] = [["Name", True], ["Tags", False]]
    with user_action():
        series.setOption("object_columns", [("Tags", False), ("Name", True)])
        assert series.modified
        series.setOption("object_columns", [["Tags", False], ["Name", True]])
        assert series.modified


@pytest.mark.parametrize("via_options", [False, True], ids=["field", "options"])
def test_empty_hover_columns_stay_empty_until_edited(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch, via_options
):
    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PyReconstruct.modules.gui.dialog.hover_columns import HoverColumnsDialog

    path = tmp_path / "empty-hover" / "empty-hover.jser"
    path.parent.mkdir()
    data = json.loads(series_jser.read_text())
    series_data = next(value for key, value in data.items() if key.endswith(".ser"))
    series_data["options"]["hover_columns"] = []
    path.write_text(json.dumps(data))
    main_window.openSeries(jser_fp=str(path))
    field = main_window.field
    shown = [(name, True) for name in HoverColumnsDialog.AVAILABLE_COLUMNS]
    assert field.hover_columns == shown
    assert not main_window.series.modified

    hover_exec = HoverColumnsDialog.exec
    options_exec = AllOptionsDialog.exec
    accepted = []

    def accept_hover(dialog):
        if accepted:
            dialog.checkColumn(shown[0][0])
        dialog.accepted.connect(lambda: accepted.append(True))
        QTimer.singleShot(0, dialog.accept)
        return hover_exec(dialog)

    def configure_hover(dialog):
        dialog.all_widgets["hover_columns"].configure()
        QTimer.singleShot(0, dialog.accept)
        return options_exec(dialog)

    monkeypatch.setattr(HoverColumnsDialog, "exec", accept_hover)
    monkeypatch.setattr(AllOptionsDialog, "exec", configure_hover)
    configure = main_window.allOptions if via_options else field.configureHoverColumns
    configure()
    assert accepted == [True]
    assert not main_window.series.modified
    assert not main_window.windowTitle().endswith("*")
    assert main_window.series.getOption("hover_columns") == []

    configure()
    assert accepted == [True, True]
    # kept as this person's own hover columns; the file still says "all"
    assert not main_window.series.modified
    assert not main_window.windowTitle().endswith("*")
    expected = [(shown[0][0], False), *shown[1:]]
    assert main_window.series.getOption("hover_columns") == expected
    assert field.hover_columns == expected
    assert main_window.series.options["hover_columns"] == []


def _accept_dialog(monkeypatch, dialog_type, open_dialog, edit):
    from PySide6.QtCore import QTimer

    original_exec = dialog_type.exec
    accepted = []

    def accept(dialog):
        edit(dialog)
        dialog.accepted.connect(lambda: accepted.append(True))
        QTimer.singleShot(0, dialog.accept)
        return original_exec(dialog)

    with monkeypatch.context() as patch:
        patch.setattr(dialog_type, "exec", accept)
        open_dialog()
    assert accepted == [True]


@pytest.mark.parametrize("via_options", [False, True], ids=["other-list", "options"])
def test_a_second_list_keeps_the_saved_column_choice(
    main_window, main_window_dialogs, monkeypatch, via_options
):
    from PySide6.QtWidgets import QCheckBox

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog
    from PyReconstruct.modules.gui.dialog.table_columns import TableColumnsDialog

    manager = main_window.field.table_manager
    manager.newTable("object")
    second = manager.tables["object"][-1]
    expected = not dict(second.columns)["Volume"]

    def volume(widget):
        return next(box for box in widget.findChildren(QCheckBox) if box.text() == "Volume")

    if via_options:
        def toggle(dialog):
            volume(dialog.all_widgets["object_columns"]).click()

        _accept_dialog(monkeypatch, AllOptionsDialog, main_window.allOptions, toggle)
    else:
        manager.newTable("object")
        first = manager.tables["object"][-1]
        _accept_dialog(monkeypatch, TableColumnsDialog, first.setColumns,
                       lambda dialog: volume(dialog).click())

    main_window.saveToJser()
    assert not main_window.series.modified
    assert dict(main_window.series.getOption("object_columns"))["Volume"] == expected
    shown = []
    _accept_dialog(monkeypatch, TableColumnsDialog, second.setColumns,
                   lambda dialog: shown.append(volume(dialog).isChecked()))
    assert not main_window.series.modified
    assert shown == [expected]
    assert ("Volume" in second.horizontal_headers) == expected
    assert dict(main_window.series.getOption("object_columns"))["Volume"] == expected


def test_options_preserve_an_unedited_alignment_step(main_window, monkeypatch):
    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog

    def configure(edit):
        _accept_dialog(monkeypatch, AllOptionsDialog, main_window.allOptions, edit)

    def enter_step(dialog, value):
        dialog.all_widgets["2D_step"].inputs[2].widget.setText(value)

    series = main_window.series
    configure(lambda dialog: enter_step(dialog, "0.0123456789"))
    main_window.saveToJser()
    assert not series.modified
    configure(lambda dialog: None)
    assert not series.modified
    assert series.getOption("small_dist") == 0.0123456789
    configure(lambda dialog: enter_step(dialog, "0.0123456788"))
    assert series.modified
    assert series.getOption("small_dist") == 0.0123456788
    configure(lambda dialog: dialog.resetDefaults())
    assert series.getOption("small_dist") == series.getOption("small_dist", get_default=True)


def test_replacing_a_step_with_its_rounded_value_survives_reopen(
    main_window, main_window_dialogs, series_jser, tmp_path, monkeypatch
):
    from PySide6.QtTest import QTest

    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog

    window = main_window
    path = window.series.jser_fp
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    shutil.copy(series_jser, other)

    def save_and_reopen():
        window.saveToJser()
        window.openSeries(jser_fp=str(other))
        window.openSeries(jser_fp=path, query_prev=False)
        assert window.series.jser_fp == path

    def set_steps(dialog):
        fields = dialog.all_widgets["2D_step"].inputs
        fields[1].widget.setText("0.111111111")
        fields[2].widget.setText("0.010000004")

    _accept_dialog(monkeypatch, AllOptionsDialog, window.allOptions, set_steps)
    save_and_reopen()
    assert window.series.getOption("small_dist") == 0.010000004
    assert not window.series.modified

    shown = []

    def replace_finest_step(dialog):
        field = dialog.all_widgets["2D_step"].inputs[2].widget
        shown.append(field.text())
        field.selectAll()
        QTest.keyClicks(field, "1e-2")

    _accept_dialog(monkeypatch, AllOptionsDialog, window.allOptions, replace_finest_step)
    assert window.series.modified
    assert shown == ["0.010000004"]
    save_and_reopen()
    assert window.series.getOption("small_dist") == 0.01
    assert window.series.getOption("med_dist") == 0.111111111
