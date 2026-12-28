"""A setting, off by default, keeps brightness and contrast changes in the current profile.

With it on, Preserve Profile does not ask before a brightness or contrast
change, and no copy or backup is added. Alignment changes still ask.
"""

import json

import pytest
from PySide6.QtWidgets import QCheckBox, QInputDialog, QLabel, QMessageBox

from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog

pytestmark = pytest.mark.gui

OPTION = "bc_edit_in_place"


@pytest.fixture(autouse=True)
def own_settings(main_window, local_series_settings):
    local_series_settings(main_window)


def reopen(window):
    """Save, then open the saved file again with the same settings."""
    window.saveToJser(notify=False)
    settings = window.series._settingsStore()
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    window.series.setSettingsStore(settings)


def profiles(series):
    """The brightness/contrast profiles in each section's file."""
    return {
        n: {name: tuple(values) for name, values in series.loadSection(n).bc_profiles.items()}
        for n in series.sections
    }


def saved_profiles(series):
    """The brightness/contrast profiles in the saved .jser."""
    with open(series.jser_fp) as f:
        sections = json.load(f)["sections"]
    sections = sections.values() if isinstance(sections, dict) else sections
    return [
        {name: tuple(values) for name, values in s["brightness_contrast_profiles"].items()}
        for s in sections if s
    ]


def adjust(window, route):
    """Change the current section's brightness to 34 or contrast to -23."""
    field = window.field
    if route == "brightness key":
        field.changeBrightness(34)
    elif route == "contrast key":
        field.changeContrast(-23)
    elif route == "slider":
        (_, slider), _ = window.mouse_palette.bc_widgets
        slider.setValue(58)  # the slider's scale isn't linear: this is 34
    else:
        field.openList("section")
        table = field.table_manager.tables["section"][0]
        table.setBC([window.series.current_section], b=34, c=0)
    return (0, -23) if route == "contrast key" else (34, 0)


ROUTES = ["brightness key", "contrast key", "slider", "section list"]


def test_the_setting_is_off_by_default(main_window):
    assert main_window.series.getOption(OPTION, get_default=True) is False
    assert main_window.series.getOption(OPTION) is False


@pytest.mark.parametrize("route", ROUTES)
def test_off_still_asks_and_keeps_a_backup(main_window, main_window_dialogs, route):
    series = main_window.series
    before = profiles(series)
    series.setOption(OPTION, False)
    main_window_dialogs.message_box_response = QMessageBox.No

    values = adjust(main_window, route)
    main_window.saveAllData()

    assert [title for title, *_ in main_window_dialogs.message_boxes] == ["Preserve Profile"]
    after = profiles(series)
    assert after[series.current_section]["default"] == values
    assert {n: p["original (backup)"] for n, p in after.items()} == {
        n: p["default"] for n, p in before.items()
    }


@pytest.mark.parametrize("route", ROUTES)
def test_on_changes_the_current_profile_only(main_window, main_window_dialogs, route):
    series = main_window.series
    before = profiles(series)
    series.setOption(OPTION, True)

    values = adjust(main_window, route)
    main_window.saveAllData()

    assert main_window_dialogs.message_boxes == []
    assert series.bc_profile == "default"
    expected = {n: dict(p) for n, p in before.items()}
    expected[series.current_section]["default"] = values
    assert profiles(series) == expected


def test_on_adds_no_profile_after_saving_and_reopening(main_window, main_window_dialogs):
    series = main_window.series
    names = [set(p) for p in profiles(series).values()]
    series.setOption(OPTION, True)

    for value in (34, 57):
        main_window.field.setBrightness(value)
        reopen(main_window)
        saved = saved_profiles(main_window.series)
        assert [set(p) for p in saved] == names
        assert (value, 0) in [p["default"] for p in saved]
        assert main_window.series.bc_profile == "default"
        assert main_window.field.section.brightness == value

    assert main_window_dialogs.message_boxes == []


def test_on_changes_a_named_profile_in_place(main_window, main_window_dialogs, monkeypatch):
    """The profile in use can be one the user made, not only the original."""
    series, field = main_window.series, main_window.field
    main_window_dialogs.message_box_response = QMessageBox.Yes
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("mine", True))
    field.setBrightness(10)
    reopen(main_window)
    series, field = main_window.series, main_window.field
    assert series.bc_profile == "mine"
    main_window_dialogs.message_boxes.clear()

    series.setOption(OPTION, True)
    field.setContrast(-23)
    main_window.saveAllData()

    assert main_window_dialogs.message_boxes == []
    after = profiles(series)[series.current_section]
    assert after == {"default": (0, 0), "mine": (10, -23)}


def test_on_keeps_the_alignment_question(main_window, main_window_dialogs):
    series, field = main_window.series, main_window.field
    series.setOption(OPTION, True)
    main_window_dialogs.message_box_response = QMessageBox.No
    before = field.section.tform.getList()
    field.unlockSection()
    field.changeTform(Transform([1, 0, 5, 0, 1, 7]))

    assert [title for title, *_ in main_window_dialogs.message_boxes] == ["Preserve Profile"]
    assert field.section.tforms[f"{series.alignment} (backup)"].getList() == before


def test_turning_it_off_asks_again_before_the_next_change(main_window, main_window_dialogs):
    """The backup then holds the values as they are, changes made in place included."""
    series, field = main_window.series, main_window.field
    series.setOption(OPTION, True)
    field.setBrightness(34)
    series.setOption(OPTION, False)
    main_window_dialogs.message_box_response = QMessageBox.No
    field.setBrightness(57)
    main_window.saveAllData()

    assert len(main_window_dialogs.message_boxes) == 1
    after = profiles(series)[series.current_section]
    assert after == {"default": (57, 0), "original (backup)": (34, 0)}


def test_undo_takes_back_an_in_place_change_from_the_section_list(
    main_window, main_window_dialogs,
):
    series = main_window.series
    before = profiles(series)
    series.setOption(OPTION, True)
    main_window.field.openList("section")
    table = main_window.field.table_manager.tables["section"][0]
    table.setBC(sorted(series.sections), b=45, c=10)
    assert all(p["default"] == (45, 10) for p in profiles(series).values())

    main_window.undo()
    main_window.saveAllData()

    assert main_window_dialogs.message_boxes == []
    assert profiles(series) == before


def test_the_options_window_stores_the_setting(main_window):
    series = main_window.series
    dialog = AllOptionsDialog(main_window, series)
    try:
        box = dialog.all_widgets["brightness/contrast"].findChild(QCheckBox)
        assert not box.isChecked()
        assert "Brightness/Contrast" in [
            label.text() for label in dialog.all_widgets["brightness/contrast"].findChildren(QLabel)
        ]
        dialog.showOption("brightness/contrast")
        assert dialog.tabs.tabText(dialog.tabs.currentIndex()) == "View"
        box.setChecked(True)
        assert dialog.accept() is True
    finally:
        dialog.close()
    assert series.getOption(OPTION) is True

    dialog = AllOptionsDialog(main_window, series)
    try:
        assert dialog.all_widgets["brightness/contrast"].findChild(QCheckBox).isChecked()
        dialog.resetDefaults()
        assert not dialog.all_widgets["brightness/contrast"].findChild(QCheckBox).isChecked()
        assert dialog.accept() is True
    finally:
        dialog.close()
    assert series.getOption(OPTION) is False
