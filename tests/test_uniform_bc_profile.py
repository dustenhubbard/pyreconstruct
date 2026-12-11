"""The uniform brightness/contrast profile, and "default" shown as "original".

Sections opened at their stored values differ in brightness and contrast, so
each one used to be tuned by hand. **Make uniform profile...** (Section list ▸
Brightness/contrast) measures how the selected reference sections look in the
"default" profile and matches every section to that in a profile named
"uniform". Files keep the key "default"; the app shows it as "original", so a
series stays readable by older and upstream builds.
"""
import cv2
import numpy as np
import pytest

from PyReconstruct.modules.backend.view.optimize_bc import (
    applyContrastAndBrightness,
    makeUniformProfile,
    renderedStats,
    uniformTarget,
)
from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.utils import (
    bc_profile_label,
    ordered_bc_profiles,
)

# what the optimizer can reach on a Gaussian image (test_optimize_bc_hits_target)
MEAN_TOLERANCE = 5
STD_TOLERANCE = 3


def _image(mean, std, seed=0):
    rng = np.random.default_rng(seed)
    a = rng.normal(mean, std, (128, 128))
    return np.clip(np.round(a), 0, 255).astype(np.uint8)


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


def _drawn_stats(series, snum, profile):
    section = series.loadSection(snum)
    pixels = cv2.imread(section.src_fp, cv2.IMREAD_GRAYSCALE)
    b, c = section.bc_profiles[profile]
    drawn = applyContrastAndBrightness(pixels, b, c)
    return drawn.mean(), drawn.std()


def test_default_is_shown_as_original():
    assert bc_profile_label("default") == "original"
    assert bc_profile_label("uniform") == "uniform"
    assert bc_profile_label("mine") == "mine"


def test_uniform_is_listed_first_then_original():
    assert ordered_bc_profiles({"zeta", "default", "alpha", "uniform"}) == [
        "uniform", "default", "alpha", "zeta",
    ]
    assert ordered_bc_profiles(["b", "default", "a"]) == ["default", "a", "b"]


def test_rendered_stats_match_the_drawn_pixels():
    pixels = _image(90, 25)
    mean, std = renderedStats(pixels, 30, 20)
    drawn = applyContrastAndBrightness(pixels, 30, 20)
    assert mean == pytest.approx(drawn.mean())
    assert std == pytest.approx(drawn.std())


def test_rendered_stats_skip_an_all_black_image():
    assert renderedStats(np.zeros((8, 8), np.uint8), 0, 0) is None


def test_every_section_is_matched_to_the_reference(imaged_series):
    series, snums, place = imaged_series
    ref = snums[1]
    target = _drawn_stats(series, ref, "default")

    result = makeUniformProfile(series, [ref])

    assert result == pytest.approx(target)
    assert series.bc_profile == "uniform"
    for snum in snums:
        section = series.loadSection(snum)
        assert set(section.bc_profiles) >= {"default", "uniform"}
        mean, std = _drawn_stats(series, snum, "uniform")
        detail = f"section {snum}: {mean:.1f}/{std:.1f}, target {target[0]:.1f}/{target[1]:.1f}"
        assert abs(mean - target[0]) < MEAN_TOLERANCE, detail
        assert abs(std - target[1]) < STD_TOLERANCE, detail


def test_the_original_profile_is_left_as_it_was(imaged_series):
    series, snums, place = imaged_series
    before = {s: series.loadSection(s).bc_profiles["default"] for s in snums}

    makeUniformProfile(series, [snums[0]])

    after = {s: series.loadSection(s).bc_profiles["default"] for s in snums}
    assert after == before


def test_references_are_seen_with_their_original_values(imaged_series):
    series, snums, place = imaged_series
    pixels = _image(100, 20, seed=7)
    place(snums[0], pixels, base=(25, 15))

    target = uniformTarget(series, [snums[0]])

    assert target == pytest.approx(renderedStats(pixels, 25, 15))


def test_several_references_are_averaged(imaged_series):
    series, snums, place = imaged_series
    a, b = _image(70, 15, seed=1), _image(150, 35, seed=2)
    place(snums[0], a)
    place(snums[1], b)

    target = uniformTarget(series, snums[:2])

    (ma, sa), (mb, sb) = renderedStats(a, 0, 0), renderedStats(b, 0, 0)
    assert target == pytest.approx(((ma + mb) / 2, (sa + sb) / 2))


def test_a_second_run_replaces_the_uniform_values(imaged_series):
    series, snums, place = imaged_series
    makeUniformProfile(series, [snums[0]])
    first = series.loadSection(snums[-1]).bc_profiles["uniform"]

    place(snums[0], _image(200, 40, seed=9))
    makeUniformProfile(series, [snums[0]])

    second = series.loadSection(snums[-1]).bc_profiles["uniform"]
    assert second != first
    assert sorted(series.bc_profiles) == ["default", "uniform"]


def _with_black(pixels, fraction):
    """The image with its left part set to 0, as where a crop has no image."""
    out = pixels.copy()
    out[:, : int(out.shape[1] * fraction)] = 0
    return out


def test_black_where_there_is_no_image_is_left_out(imaged_series):
    """A section that is mostly black is matched on its tissue alone.

    Found by the click test on JHHZS, whose images are 97% black outside the
    crops: counting the black set the target spread by how empty each image
    was, and section 140 came out harsher (11/44) instead of closer.
    """
    series, snums, place = imaged_series
    ref, other = snums[0], snums[1]
    ref_pixels = _with_black(_image(120, 35, seed=3), 0.9)
    other_pixels = _with_black(_image(80, 20, seed=4), 0.4)
    place(ref, ref_pixels)
    place(other, other_pixels)

    target = makeUniformProfile(series, [ref])

    # the tissue alone: the part of each image that is not black
    ref_tissue = ref_pixels[ref_pixels > 0]
    assert target == pytest.approx((ref_tissue.mean(), ref_tissue.std()))
    b, c = series.loadSection(other).bc_profiles["uniform"]
    drawn = applyContrastAndBrightness(other_pixels[other_pixels > 0], b, c)
    mean, std = drawn.mean(), drawn.std()
    detail = f"{b}/{c}: tissue {mean:.1f}/{std:.1f}, target {target[0]:.1f}/{target[1]:.1f}"
    assert abs(mean - target[0]) < MEAN_TOLERANCE, detail
    assert abs(std - target[1]) < STD_TOLERANCE, detail


def test_references_with_no_image_change_nothing(imaged_series):
    series, snums, place = imaged_series
    section = series.loadSection(snums[0])
    section.src = "missing.png"
    section.save()
    profiles_before = set(series.bc_profiles)
    current_before = series.bc_profile

    assert makeUniformProfile(series, [snums[0]]) is None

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

    makeUniformProfile(series, [snums[0]], series_states=states)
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
    makeUniformProfile(series, [snums[0]], series_states=states)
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

    assert makeUniformProfile(series, [snums[1]]) is not None

    profiles = _profiles(series, snums)
    assert all("uniform" in p for p in profiles.values())
    assert tuple(profiles[snums[0]]["only-here"]) == (5, 5)
    assert all("only-here" not in profiles[s] for s in snums[1:])


def test_a_section_with_no_image_gets_its_original_values(imaged_series):
    series, snums, place = imaged_series
    section = series.loadSection(snums[-1])
    section.src = "missing.png"
    section.bc_profiles["default"] = (7, -3)
    section.save()

    makeUniformProfile(series, [snums[0]])

    assert tuple(series.loadSection(snums[-1]).bc_profiles["uniform"]) == (7, -3)


def test_a_profile_already_named_original_gets_its_own_label():
    from PyReconstruct.modules.gui.utils import bc_profile_name_taken

    assert bc_profile_label("original") == "original (2)"
    assert bc_profile_name_taken("original", ["default"])
    assert bc_profile_name_taken("default", ["mine"])
    assert bc_profile_name_taken("original (2)", ["default", "original"])
    assert not bc_profile_name_taken("original (2)", ["default"])
    assert not bc_profile_name_taken("mine", ["default"])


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
