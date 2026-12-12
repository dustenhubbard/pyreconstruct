"""A list column change on its own is saved with the series (fork #1346).

Changing a list's columns stores them in the series options, but did not mark
the series modified, and closing an unmodified series writes nothing, so the
change was lost unless some other edit was saved with it. An option the user
sets now marks the series modified; the columns a list fills in by itself as
it opens do not, so viewing a series never asks to save it.
"""
import shutil

import pytest

from PyReconstruct.modules.constants.settings_domain import user_action
from PyReconstruct.modules.datatypes import Series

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
    assert window.series.modified
    assert window.windowTitle().endswith("*")

    # close it the way a user does: open another series and answer Yes to
    # saving (an unmodified series is closed without the question)
    from PyReconstruct.modules.gui.main import main_window as main_window_module

    asked = []
    monkeypatch.setattr(
        main_window_module, "saveNotify", lambda: asked.append(1) or "yes"
    )
    other_jser = tmp_path / "other" / "other.jser"
    other_jser.parent.mkdir()
    shutil.copy(series_jser, other_jser)
    window.openSeries(jser_fp=str(other_jser))
    assert asked == [1]
    window.openSeries(jser_fp=first_jser, query_prev=False)
    assert window.series.jser_fp == first_jser
    assert [tuple(c) for c in window.series.getOption("object_columns")] == flipped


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


def test_reordering_columns_marks_the_series_and_accepting_again_keeps_it_modified():
    series = _bare_series()
    series.options["object_columns"] = [["Name", True], ["Tags", False]]
    with user_action():
        series.setOption("object_columns", [("Tags", False), ("Name", True)])
        assert series.modified
        series.setOption("object_columns", [["Tags", False], ["Name", True]])
        assert series.modified
