"""Optimize's uniform brightness/contrast profile, and "default" shown as "original".

Sections opened at their stored values differ in brightness and contrast, so
each one used to be tuned by hand. **Optimize...** (Section list ▸
Brightness/contrast) matches the selected sections to their median look
(uniformSeriesBC) in a profile named "uniform", as one undo step, and switches
to it. Files keep the key "default"; the app shows it as "original", so a
series stays readable by older and upstream builds.
"""
import cv2
import numpy as np
import pytest

from PyReconstruct.modules.backend.view.optimize_bc import uniformSeriesBC
from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.utils import (
    bc_profile_label,
    ordered_bc_profiles,
)


def _image(mean, std, seed=0):
    rng = np.random.default_rng(seed)
    a = cv2.GaussianBlur(rng.normal(0, 1, (256, 256)), (0, 0), 8)
    a = mean + std * (a - a.mean()) / a.std()
    return np.clip(np.round(a), 1, 255).astype(np.uint8)


@pytest.fixture
def imaged_series(qapp, real_series, tmp_path):
    """Give every section a generated image; return the series and a writer."""
    src = tmp_path / "images"
    src.mkdir()
    real_series.src_dir = str(src)

    def place(snum, pixels, base=(0, 0)):
        name = f"img{snum}.png"
        cv2.imwrite(str(src / name), pixels)
        section = real_series.loadSection(snum)
        section.src = name
        section.tform = Transform.identity()
        section.bc_profiles["default"] = base
        section.save()

    snums = sorted(real_series.sections)
    for i, snum in enumerate(snums):
        place(snum, _image(60 + 25 * (i % 5), 15 + 5 * (i % 3), seed=i))
    return real_series, snums, place


def test_default_is_shown_as_original():
    assert bc_profile_label("default") == "original"
    assert bc_profile_label("uniform") == "uniform"
    assert bc_profile_label("mine") == "mine"


def test_uniform_is_listed_first_then_original():
    assert ordered_bc_profiles({"zeta", "default", "alpha", "uniform"}) == [
        "uniform", "default", "alpha", "zeta",
    ]
    assert ordered_bc_profiles(["b", "default", "a"]) == ["default", "a", "b"]


def test_the_original_profile_is_left_as_it_was(imaged_series):
    series, snums, place = imaged_series
    before = {s: series.loadSection(s).bc_profiles["default"] for s in snums}

    uniformSeriesBC(series, switch=True)

    after = {s: series.loadSection(s).bc_profiles["default"] for s in snums}
    assert after == before
    assert series.bc_profile == "uniform"


def test_a_second_run_replaces_the_uniform_values(imaged_series):
    series, snums, place = imaged_series
    uniformSeriesBC(series)
    first = series.loadSection(snums[-1]).bc_profiles["uniform"]

    for i, snum in enumerate(snums):
        place(snum, _image(200, 40, seed=i))
    uniformSeriesBC(series)

    second = series.loadSection(snums[-1]).bc_profiles["uniform"]
    assert second != first
    assert sorted(series.bc_profiles) == ["default", "uniform"]


def test_sections_with_no_image_change_nothing(imaged_series):
    series, snums, place = imaged_series
    for snum in snums:
        section = series.loadSection(snum)
        section.src = "missing.png"
        section.save()
    profiles_before = set(series.bc_profiles)
    current_before = series.bc_profile

    assert uniformSeriesBC(series, switch=True) is None

    assert set(series.bc_profiles) == profiles_before
    assert series.bc_profile == current_before


def test_profiles_dialog_shows_original_and_returns_default(qapp):
    from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

    dialog = BCProfilesDialog(None, ["default", "mine", "uniform"], "default")
    table = dialog.table
    shown = [table.item(r, 0).text() for r in range(table.rowCount())]
    assert shown == ["uniform", "original", "mine"]

    table.selectRow(1)
    assert table.getSelectedProfiles() == ["default"]
    assert table.nameTaken("original")
    assert table.nameTaken("default")
    assert table.nameTaken("mine")
    assert not table.nameTaken("new")


def _profiles(series, snums):
    return {s: dict(series.loadSection(s).bc_profiles) for s in snums}


def test_undo_takes_back_the_whole_run_and_redo_brings_it_back(imaged_series):
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates

    series, snums, place = imaged_series
    states = SeriesStates(series)
    before, pointer = _profiles(series, snums), series.bc_profile

    uniformSeriesBC(series, series_states=states, switch=True)
    after = _profiles(series, snums)
    states.undoState()

    assert _profiles(series, snums) == before
    assert series.bc_profile == pointer
    states.undoState(redo=True)
    assert _profiles(series, snums) == after
    assert series.bc_profile == "uniform"


def test_an_earlier_profile_undo_cannot_erase_the_uniform_profile(imaged_series):
    """Undo goes back through the run first, not past it.

    Found in review: with the run unrecorded, undoing a profile rename made
    before it put back the profiles from before the rename, and the uniform
    profile went with them.
    """
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates

    series, snums, place = imaged_series
    for snum in snums:
        section = series.loadSection(snum)
        section.bc_profiles["mine"] = (10, 20)
        section.save()
    states = SeriesStates(series)
    series.modifyBCProfiles({"default": "default", "renamed": "mine"}, series_states=states)
    uniformSeriesBC(series, series_states=states, switch=True)
    uniform = {s: p["uniform"] for s, p in _profiles(series, snums).items()}

    states.undoState()  # the uniform run, not the rename
    assert sorted(series.bc_profiles) == ["default", "renamed"]
    states.undoState()  # now the rename
    assert sorted(series.bc_profiles) == ["default", "mine"]

    states.undoState(redo=True)
    states.undoState(redo=True)
    assert sorted(series.bc_profiles) == ["default", "renamed", "uniform"]
    assert {s: p["uniform"] for s, p in _profiles(series, snums).items()} == uniform


def test_sections_with_different_other_profiles_are_handled(imaged_series):
    """Found in review: a profile on one section only raised before anything ran."""
    series, snums, place = imaged_series
    section = series.loadSection(snums[0])
    section.bc_profiles["only-here"] = (5, 5)
    section.save()

    assert uniformSeriesBC(series) is not None

    profiles = _profiles(series, snums)
    assert all("uniform" in p for p in profiles.values())
    assert tuple(profiles[snums[0]]["only-here"]) == (5, 5)
    assert all("only-here" not in profiles[s] for s in snums[1:])


def test_unselected_sections_keep_their_displayed_values(imaged_series):
    series, snums, place = imaged_series
    place(snums[-1], _image(200, 40, seed=99), base=(7, -3))

    kept = uniformSeriesBC(series, section_nums=snums[:-1])

    assert snums[-1] in kept
    assert tuple(series.loadSection(snums[-1]).bc_profiles["uniform"]) == (7, -3)


def test_a_profile_already_named_original_gets_its_own_label():
    from PyReconstruct.modules.gui.utils import bc_profile_name_taken

    assert bc_profile_label("original") == "original (2)"
    assert bc_profile_name_taken("original", ["default"])
    assert bc_profile_name_taken("default", ["mine"])
    assert bc_profile_name_taken("original (2)", ["default", "original"])
    assert not bc_profile_name_taken("original (2)", ["default"])
    assert not bc_profile_name_taken("mine", ["default"])


def test_original_takes_the_next_free_number_beside_original_2():
    from PyReconstruct.modules.gui.utils import bc_profile_name_taken

    keys = ["default", "original", "original (2)"]
    shown = [bc_profile_label(k, keys) for k in keys]
    assert shown == ["original", "original (3)", "original (2)"]
    assert bc_profile_label("original", keys + ["original (3)"]) == "original (4)"
    assert bc_profile_name_taken("original (3)", keys)
    assert not bc_profile_name_taken("original (4)", keys)


def test_three_profiles_with_original_names_show_three_names(
    qapp, real_series, series_jser
):
    import shutil
    from PySide6.QtCore import Qt
    from PyReconstruct.modules.datatypes import Series
    from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog
    from PyReconstruct.modules.gui.dialog import import_series

    keys = ["default", "original", "original (2)"]
    dialog = BCProfilesDialog(None, keys, "default")
    rows = {
        dialog.table.item(r, 0).text(): dialog.table.item(r, 0).data(Qt.UserRole)
        for r in range(dialog.table.rowCount())
    }
    assert rows == {"original": "default", "original (3)": "original",
                    "original (2)": "original (2)"}

    # the import dialog lists the source series' profiles by the same rule,
    # naming them by the source's keys, not the open series' keys: with the
    # open series' keys, "original" would show as "original (4)"
    source_jser = series_jser.with_name("source.jser")
    shutil.copy(series_jser, source_jser)
    source = Series.openJser(str(source_jser))
    try:
        source.modifyBCProfiles({k: "default" for k in keys}, log_event=False)
        real_series.modifyBCProfiles(
            {k: "default" for k in keys + ["original (3)"]}, log_event=False
        )
        importer = import_series.ImportSeriesDialog(None, real_series, source)
        widget = importer.import_widgets["brightness/contrast profiles"]
        combo = widget.inputs[0].input_1
        names = [combo.itemText(i) for i in range(combo.count())]
        assert names == ["original", "original (3)", "original (2)"]
    finally:
        source.close()


def test_profiles_dialog_never_lists_two_profiles_under_one_name(qapp):
    from PyReconstruct.modules.gui.dialog.bc_profiles import BCProfilesDialog

    dialog = BCProfilesDialog(None, ["default", "original"], "default")
    shown = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
    assert shown == ["original", "original (2)"]
    dialog.table.selectRow(1)
    assert dialog.table.getSelectedProfiles() == ["original"]


def test_import_lists_original_and_answers_default(qapp, monkeypatch):
    from PyReconstruct.modules.gui.dialog import import_series
    from PyReconstruct.modules.gui.utils import bc_profile_name_taken

    notices = []
    monkeypatch.setattr(import_series, "notify", notices.append)
    widget = import_series.MultiImportAs(
        None, ordered_bc_profiles({"default", "mine"}), {"default"},
        "brightness/contrast profile",
        label=bc_profile_label, name_taken=bc_profile_name_taken,
    )
    combo = widget.inputs[0].input_1
    assert [combo.itemText(i) for i in range(combo.count())] == ["original", "mine"]

    widget.inputs[0].input_2.setText("theirs")
    assert widget.getEntries() == [("default", "theirs")]
    assert widget.accept()

    widget.inputs[0].input_2.setText("original")
    assert not widget.accept()
    assert notices == ["Brightness/contrast profile name already exists in current series."]


@pytest.mark.gui
def test_preserve_profile_refuses_original_as_a_new_name(
    main_window, main_window_dialogs, monkeypatch,
):
    """Found in review: answering Yes and typing "original" made a second "original"."""
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    field, series = main_window.field, main_window.series
    assert series.bc_profile == "default"
    names_before = set(field.section.bc_profiles)
    brightness_before = field.section.brightness
    main_window_dialogs.message_box_response = QMessageBox.Yes
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("original", True))

    field.setBrightness(34)

    assert set(field.section.bc_profiles) == names_before
    assert field.section.brightness == brightness_before
    assert series.bc_profile == "default"


@pytest.mark.gui
def test_optimize_with_no_images_says_so_and_changes_nothing(main_window, main_window_dialogs):
    series = main_window.series
    profiles_before, current_before = set(series.bc_profiles), series.bc_profile

    main_window.optimizeBC()

    assert set(series.bc_profiles) == profiles_before
    assert series.bc_profile == current_before
    assert any("nothing was changed" in n for n in main_window_dialogs.notices)


@pytest.mark.gui
def test_optimize_names_the_selected_sections_that_kept_their_values(
    main_window, main_window_dialogs, monkeypatch,
):
    from PyReconstruct.modules.gui.main import main_window as mw

    snums = sorted(main_window.series.sections)
    outside = snums[-1]
    monkeypatch.setattr(mw, "uniformSeriesBC", lambda *a, **k: [snums[0], outside])

    main_window.optimizeBC(snums[:-1])

    assert main_window_dialogs.notices[-1].endswith(f": {snums[0]}.")
