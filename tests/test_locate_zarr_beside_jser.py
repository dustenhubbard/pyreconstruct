"""Opening a moved series whose images are in a zarr beside its jser.

A class download unzips to ``cell.jser`` next to ``cell-zarr/``. The series
still names the folder its images were in where it was made, so they are
missing on open, and ``findImagesBesideJser`` used to look only for the image
file in the jser's folder. Now it also tries each zarr there (a folder whose
name ends in "zarr") that holds the section's image, and uses it when it is
the only one. With two such zarrs it picks neither, and the user is asked.
"""
import shutil
import sys

import numpy as np
import pytest
import zarr

from PyReconstruct.modules.gui.main import main_window as mw
from PyReconstruct.modules.gui.main.main_window import zarrsHoldingImage
from PyReconstruct.modules.gui.utils import utils as gui_utils

from conftest import SHAPES1_DIR


IMAGES = [f"shapes_{n}.tif" for n in range(5)]


def _write_zarr(zarr_dir, names, flat=False):
    """A zarr holding a small array per name, scaled (scale_1, scale_2) or flat."""
    for name in names:
        paths = [name] if flat else [f"scale_1/{name}", f"scale_2/{name}"]
        for path in paths:
            zarr.open_array(store=str(zarr_dir), path=path, mode="w",
                            shape=(8, 8), dtype=np.uint8)
    return zarr_dir


# ---- which zarrs hold the image ----------------------------------------------

def test_a_scaled_zarr_and_a_flat_zarr_each_hold_their_images(tmp_path):
    scaled = _write_zarr(tmp_path / "cell-zarr", IMAGES)
    flat = _write_zarr(tmp_path / "old.zarr", IMAGES, flat=True)
    assert zarrsHoldingImage(str(tmp_path), "shapes_0.tif") == [
        str(scaled), str(flat)]


def test_a_zarr_without_the_image_and_other_folders_are_left_out(tmp_path):
    _write_zarr(tmp_path / "other-zarr", ["unrelated.tif"])
    _write_zarr(tmp_path / "images", IMAGES)  # name does not end in zarr
    (tmp_path / "notes.zarr").write_text("a file, not a folder")
    assert zarrsHoldingImage(str(tmp_path), "shapes_0.tif") == []


def test_no_name_or_no_folder_finds_nothing(tmp_path):
    _write_zarr(tmp_path / "cell-zarr", IMAGES)
    assert zarrsHoldingImage(str(tmp_path), None) == []
    assert zarrsHoldingImage(str(tmp_path), "") == []
    assert zarrsHoldingImage(str(tmp_path / "missing"), "shapes_0.tif") == []


# ---- opening the series --------------------------------------------------------

@pytest.fixture
def download(tmp_path):
    """A class-style download: the jser alone in its folder, images elsewhere.

    shapes1.jser records ``src_dir = ""``, so with no TIFFs beside it its
    images are missing when it opens.
    """
    folder = tmp_path / "download"
    folder.mkdir()
    shutil.copy(SHAPES1_DIR / "shapes1.jser", folder / "shapes1.jser")
    return folder


def _open(jser, monkeypatch, recorder):
    """A MainWindow on ``jser`` as a user on screen opens it."""
    from PySide6.QtCore import QSettings

    from PyReconstruct.modules.gui.dialog.whats_new import (
        APP, ORG, current_version_str,
    )
    from PyReconstruct.modules.gui.main import MainWindow
    from PyReconstruct.modules.gui.main.first_launch import WHATSNEW_KEY

    monkeypatch.delenv(gui_utils.UNATTENDED_ENV_VAR, raising=False)
    QSettings(ORG, APP).setValue(WHATSNEW_KEY, current_version_str())
    monkeypatch.setattr(gui_utils, "qt_offscreen", False)
    return MainWindow(str(jser))


def _close(window, excepthook):
    sys.excepthook = excepthook
    window.series.modified = False
    window.close()
    window.deleteLater()


def _images_prompts(recorder):
    return [box for box in recorder.message_boxes if box[0] == "Images Not Found"]


def test_one_matching_zarr_beside_the_jser_opens_without_the_prompt(
    qapp, download, qsettings_snapshot, main_window_dialogs, monkeypatch,
):
    zarr_dir = _write_zarr(download / "shapes1-zarr", IMAGES)
    _write_zarr(download / "other-zarr", ["unrelated.tif"])
    excepthook = sys.excepthook
    window = _open(download / "shapes1.jser", monkeypatch, main_window_dialogs)
    try:
        assert _images_prompts(main_window_dialogs) == []
        assert window.series.src_dir == str(zarr_dir)
        assert window.field.section_layer.image_found is True
    finally:
        _close(window, excepthook)


def test_two_matching_zarrs_beside_the_jser_ask_for_the_images(
    qapp, download, qsettings_snapshot, main_window_dialogs, monkeypatch,
):
    _write_zarr(download / "shapes1-zarr", IMAGES)
    _write_zarr(download / "shapes1-copy-zarr", IMAGES)
    excepthook = sys.excepthook
    window = _open(download / "shapes1.jser", monkeypatch, main_window_dialogs)
    try:
        assert _images_prompts(main_window_dialogs)
        assert not window.series.src_dir.endswith("zarr")
    finally:
        _close(window, excepthook)


def test_the_image_file_beside_the_jser_still_wins_over_a_zarr(
    qapp, download, qsettings_snapshot, main_window_dialogs, monkeypatch,
):
    for image in SHAPES1_DIR.glob("shapes_*.tif"):
        shutil.copy(image, download / image.name)
    _write_zarr(download / "shapes1-zarr", IMAGES)
    excepthook = sys.excepthook
    window = _open(download / "shapes1.jser", monkeypatch, main_window_dialogs)
    try:
        assert _images_prompts(main_window_dialogs) == []
        assert window.field.section_layer.image_found is True
        assert not window.series.src_dir.endswith("zarr")
    finally:
        _close(window, excepthook)


def test_find_images_reports_failure_and_leaves_the_series_with_two_zarrs(
    qapp, download, qsettings_snapshot, main_window_dialogs, monkeypatch,
):
    """Called again on the open window, the helper still declines."""
    _write_zarr(download / "a-zarr", IMAGES)
    _write_zarr(download / "b-zarr", IMAGES)
    excepthook = sys.excepthook
    window = _open(download / "shapes1.jser", monkeypatch, main_window_dialogs)
    try:
        before = window.series.src_dir
        assert mw.MainWindow.findImagesBesideJser(window) is False
        assert window.series.src_dir == before
    finally:
        _close(window, excepthook)
