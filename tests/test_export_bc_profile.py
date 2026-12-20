"""Neuroglancer zarr export can apply the displayed brightness/contrast (fork #1332).

The export drew every section without brightness or contrast. With
`--bc_profile` (the "Apply brightness/contrast" box in the export dialog)
each section is drawn with that profile's values, the same pixels the field
shows, band by band. It is off by default.
"""

import runpy
import subprocess
import sys

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
zarr = pytest.importorskip("zarr")

from PyReconstruct.modules.backend import autoseg, imports  # noqa: E402
from PyReconstruct.modules.backend.autoseg import conversions  # noqa: E402
from PyReconstruct.modules.backend.view import SectionLayer  # noqa: E402
from PyReconstruct.modules.datatypes import Series, Transform  # noqa: E402

MAG = 0.01
WINDOW = [0.0, 0.0, 3.0, 2.5]
PIXMAP_DIM = (300, 250)
## brightness and contrast in the "bright" profile; section 2 is rotated
BRIGHT = {0: (30, 40), 1: (-25, -30), 2: (10, 0), 3: (-50, 75), 4: (0, 0)}
SECTIONS = sorted(BRIGHT)


class _InlinePool:
    def __init__(self):
        self.jobs = []

    def createWorker(self, fn, *args, **kwargs):
        self.jobs.append((fn, args))

    def startAll(self, *args, **kwargs):
        for fn, args in self.jobs:
            fn(*args)
        return True


@pytest.fixture
def bc_series(tmp_path, qapp):
    images = []
    for i in SECTIONS:
        rng = np.random.default_rng(i)
        image = rng.integers(20, 230, (260, 310), np.uint8)
        image[:, :40] = 0  # black inside the image, which brightness lifts
        fp = tmp_path / f"img{i}.png"
        cv2.imwrite(str(fp), image)
        images.append(str(fp))
    series = Series.new(images, "bc", MAG, 0.05)
    series.modifyBCProfiles({"default": "default", "bright": "default"}, log_event=False)
    for snum, values in BRIGHT.items():
        section = series.loadSection(snum)
        section.bc_profiles["bright"] = values
        if snum == 2:
            section.tform = Transform([0.98, -0.17, 0.3, 0.17, 0.98, -0.2])
        section.save()
    series.save()
    yield series
    series.close()


def _drawn(series, window, dim, bc):
    return [
        SectionLayer(series.loadSection(snum), series).generateImageArray(dim, window, bc=bc)
        for snum in SECTIONS
    ]


def _footprint(series, snum, window, dim):
    """The pixels that read the image, and those beside its border."""
    layer = SectionLayer(series.loadSection(snum), series)
    layer.generateImageArray(dim, window, bc=False)
    inside = np.zeros((dim[1], dim[0]), bool)
    if isinstance(layer.sampled, tuple):
        y0, y1, x0, x1 = layer.sampled
        inside[y0:y1, x0:x1] = True
    elif layer.sampled is not None:
        inside = layer.sampled
    ## one pixel either side of the image's border
    padded = np.pad(inside, 1)
    near = [padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:]]
    grown = inside | np.logical_or.reduce(near)
    shrunk = inside & np.logical_and.reduce(near)
    return inside, grown & ~shrunk


def test_export_draws_each_section_as_the_field_shows_it(bc_series, tmp_path, monkeypatch):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    monkeypatch.setattr(conversions, "_EXPORT_BAND_ROWS", 37)  # bands meet inside the image
    bc_series.bc_profile = "bright"

    fp = conversions.seriesToZarr(
        bc_series, SECTIONS, MAG, WINDOW, data_fp=str(tmp_path / "bc.zarr"), bc=True,
    )

    raw = zarr.open(fp, "r")["raw"]
    assert raw.attrs["bc_profile"] == "bright"
    shown = _drawn(bc_series, WINDOW, PIXMAP_DIM, bc=True)
    plain = _drawn(bc_series, WINDOW, PIXMAP_DIM, bc=False)
    h = PIXMAP_DIM[1]
    for z, snum in enumerate(SECTIONS):
        ## the bands join without a seam: the same pixels as one band
        layer = SectionLayer(bc_series.loadSection(snum), bc_series)
        one_band = layer.generateImageArray(PIXMAP_DIM, WINDOW, bc=True, rows=(0, h))
        np.testing.assert_array_equal(raw[z], one_band)
        ## the field's pixels, but for the image's outermost pixels, which
        ## the field's polygon can leave out and the export never does
        inside, edge = _footprint(bc_series, snum, WINDOW, PIXMAP_DIM)
        np.testing.assert_array_equal(raw[z][~edge], shown[z][~edge])
        ## nothing is drawn outside the image
        np.testing.assert_array_equal(raw[z][~inside], plain[z][~inside])
        if BRIGHT[snum] != (0, 0):
            assert not np.array_equal(raw[z], plain[z])


def test_export_without_the_option_draws_no_brightness_or_contrast(
    bc_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    monkeypatch.setattr(conversions, "_EXPORT_BAND_ROWS", 37)
    bc_series.bc_profile = "bright"

    fp = conversions.seriesToZarr(
        bc_series, SECTIONS, MAG, WINDOW, data_fp=str(tmp_path / "plain.zarr"),
    )

    raw = zarr.open(fp, "r")["raw"]
    assert "bc_profile" not in raw.attrs
    for z, arr in enumerate(_drawn(bc_series, WINDOW, PIXMAP_DIM, bc=False)):
        np.testing.assert_array_equal(raw[z], arr)


def _run_converter(monkeypatch, jser, out, *args):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    monkeypatch.setattr(imports, "modules_available", lambda *a, **k: True)
    monkeypatch.setattr(autoseg, "rechunk", lambda *a, **k: True)
    monkeypatch.setattr(sys, "argv", [
        "create_ng_zarr.py", str(jser), "-s", "0", "-e", str(SECTIONS[-1]),
        "-m", str(MAG), "-o", str(out), *args,
    ])
    runpy.run_module(
        "PyReconstruct.assets.scripts.create_ng_zarr.create_ng_zarr",
        run_name="__main__",
    )


def test_the_converter_applies_the_named_profile(bc_series, tmp_path, monkeypatch):
    jser = tmp_path / "bc.jser"
    bc_series.saveJser(str(jser))
    out = tmp_path / "out.zarr"

    _run_converter(monkeypatch, jser, out, "--max_tissue", "--bc_profile=bright")

    raw = zarr.open(str(out), "r")["raw"]
    assert raw.attrs["bc_profile"] == "bright"
    dim = (raw.shape[2], raw.shape[1])
    bc_series.bc_profile = "bright"
    for z, snum in enumerate(SECTIONS):
        layer = SectionLayer(bc_series.loadSection(snum), bc_series)
        drawn = layer.generateImageArray(dim, raw.attrs["window"], bc=True, rows=(0, dim[1]))
        np.testing.assert_array_equal(raw[z], drawn)


def test_the_converter_refuses_a_profile_the_series_lacks(bc_series, tmp_path, monkeypatch):
    jser = tmp_path / "bc.jser"
    bc_series.saveJser(str(jser))
    out = tmp_path / "none.zarr"

    with pytest.raises(SystemExit, match="no brightness/contrast profile 'gone'"):
        _run_converter(monkeypatch, jser, out, "--max_tissue", "--bc_profile=gone")
    assert not out.exists()


@pytest.mark.gui
@pytest.mark.parametrize("apply_bc", [False, True])
def test_the_export_dialog_offers_the_current_profile_off_by_default(
    main_window, main_window_dialogs, monkeypatch, tmp_path, apply_bc
):
    from PyReconstruct.assets.scripts.create_ng_zarr import parser
    from PyReconstruct.modules.gui.dialog import QuickDialog
    from PyReconstruct.modules.gui.main import main_window as mw

    launched = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: launched.append(cmd) or None)
    monkeypatch.setattr(mw, "modules_available", lambda *a, **k: True)
    structures = []
    recorded = QuickDialog.get
    monkeypatch.setattr(QuickDialog, "get", staticmethod(
        lambda *a, **k: structures.append(a[1]) or recorded(*a, **k)
    ))

    sections = sorted(main_window.series.sections)
    label = "Apply brightness/contrast (original)"
    main_window_dialogs.responses.append((
        [sections[1], sections[-1], 50, [], [("Export all tissue", True)],
         [(label, apply_bc)]],
        True,
    ))
    main_window_dialogs.file_responses.append(str(tmp_path / "out.zarr"))

    main_window.exportToZarr()

    assert structures[0][-1] == [("check", (label, False))]
    assert len(launched) == 1
    cmd = launched[0]
    monkeypatch.setattr("sys.argv", ["create_ng_zarr.py", *cmd[cmd.index("create_ng_zarr") + 1:]])
    assert parser.get_args().bc_profile == ("default" if apply_bc else None)


## Sections a profile rename refused part way may share no profile. The field
## draws such a section with one it has (Section.shownBC); the export names one
## profile in raw.attrs, so it draws only that one and refuses a section
## without it before anything is written.
SPLIT_PIXEL = 80


@pytest.fixture
def split_series(tmp_path, qapp):
    """Two sections of one gray image: both have default, only 0 has bright."""
    from PIL import Image

    image = str(tmp_path / "gray.png")
    Image.new("L", (32, 32), SPLIT_PIXEL).save(image)
    series = Series.new([image, image], "split", MAG, 0.05)
    for snum in (0, 1):
        section = series.loadSection(snum)
        section.bc_profiles = {"default": (50, 0)}
        if snum == 0:
            section.bc_profiles["bright"] = (-50, 0)
        section.save()
    series.bc_profile = "bright"
    yield series
    series.close()


SPLIT_WINDOW = [0, 0, 0.32, 0.32]


def _split_export(series, sections, fp, bc):
    return conversions.seriesToZarr(series, sections, MAG, SPLIT_WINDOW, data_fp=str(fp), bc=bc)


def test_export_refuses_a_profile_an_exported_section_lacks(split_series, tmp_path, monkeypatch):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    fp = tmp_path / "split.zarr"

    with pytest.raises(ValueError, match=r"Section 1 has no brightness/contrast profile 'bright'"):
        _split_export(split_series, [1], fp, bc=True)
    assert not fp.exists()
    with pytest.raises(ValueError, match=r"Section 1 has no"):
        _split_export(split_series, [0, 1], fp, bc=True)
    assert not fp.exists()

    ## a zarr already there is kept as it was
    zarr.open(str(fp), "a").attrs["kept"] = True
    with pytest.raises(ValueError):
        _split_export(split_series, [1], fp, bc=True)
    assert zarr.open(str(fp), "r").attrs["kept"] is True
    assert split_series.bc_profile == "bright"


def test_export_of_sections_with_the_profile_draws_that_profile(
    split_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    raw = zarr.open(_split_export(split_series, [0], tmp_path / "ok.zarr", bc=True), "r")["raw"]

    assert raw.attrs["bc_profile"] == "bright"
    plain = SPLIT_PIXEL
    ## darker by bright's -50, not lighter by default's 50
    assert int(raw[0, 16, 16]) < plain
    layer = SectionLayer(split_series.loadSection(0), split_series)
    np.testing.assert_array_equal(
        raw[0], layer.generateImageArray((32, 32), SPLIT_WINDOW, bc=True, rows=(0, 32))
    )


def test_export_without_brightness_contrast_takes_any_sections(
    split_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    raw = zarr.open(_split_export(split_series, [0, 1], tmp_path / "raw.zarr", bc=False), "r")["raw"]

    assert "bc_profile" not in raw.attrs
    assert int(raw[0, 16, 16]) == int(raw[1, 16, 16]) == SPLIT_PIXEL


def test_an_export_worker_draws_only_the_named_profile(split_series, tmp_path, monkeypatch):
    """Past the check (the section lost the profile after it), the worker
    raises rather than draw another profile (a real pool then removes the
    zarr: test_conversion_worker_failure)."""
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    blocks = []
    real = conversions.exportSection

    def checked_then_lost(*args):
        section = split_series.loadSection(args[1])
        section.bc_profiles.pop("bright", None)
        section.save()
        blocks.append(args)
        real(*args)

    monkeypatch.setattr(conversions, "exportSection", checked_then_lost)
    with pytest.raises(KeyError, match="bright"):
        _split_export(split_series, [0], tmp_path / "lost.zarr", bc=True)
    assert blocks


## The series data can list profiles a section file no longer has: a save
## whose read-back fails puts back the series data's names after the file was
## replaced (Section.save), and a section saved without updating the series
## data. The workers draw what the files hold, so the check reads the files,
## and a zarr already at the path is kept when the export is refused.

def _existing_zarr(fp):
    """A zarr at fp with a real raw dataset, and its files' bytes."""
    raw = zarr.open(str(fp), "w").create_dataset(
        "raw", shape=(1, 32, 32), chunks=(1, 32, 32), dtype=np.uint8
    )
    raw[:] = 42
    return {p: p.read_bytes() for p in fp.rglob("*") if p.is_file()}


def _dialogs(monkeypatch):
    """The Task Error windows the real worker pool would show."""
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(
        QMessageBox, "critical", lambda parent, title, text, *a, **k: shown.append(text)
    )
    return shown


def test_export_refuses_a_section_whose_file_lacks_the_profile(
    split_series, tmp_path, monkeypatch
):
    """The real worker pool: the series data says section 0 has bright, its
    file does not. The export is refused before the zarr there is touched."""
    series = split_series
    section = series.loadSection(0)
    del section.bc_profiles["bright"]
    section.save(update_series_data=False)
    assert "bright" in series.data["sections"][0]["bc_profiles"]
    assert "bright" not in series.loadSection(0).bc_profiles
    fp = tmp_path / "existing.zarr"
    before = _existing_zarr(fp)
    shown = _dialogs(monkeypatch)

    with pytest.raises(ValueError, match=r"Section 0 has no brightness/contrast profile 'bright'"):
        _split_export(series, [0], fp, bc=True)

    assert shown == []
    assert {p: p.read_bytes() for p in fp.rglob("*") if p.is_file()} == before
    assert int(zarr.open(str(fp), "r")["raw"][0, 0, 0]) == 42


def test_export_takes_a_section_whose_file_has_the_profile(
    split_series, tmp_path, monkeypatch
):
    """The other way round: the series data says section 1 lacks bright, its
    file has it. The export draws bright from the file, with the real pool."""
    series = split_series
    section = series.loadSection(1)
    section.bc_profiles["bright"] = (-50, 0)
    section.save(update_series_data=False)
    assert "bright" not in series.data["sections"][1]["bc_profiles"]
    fp = tmp_path / "existing.zarr"
    _existing_zarr(fp)
    shown = _dialogs(monkeypatch)

    out = _split_export(series, [0, 1], fp, bc=True)

    assert shown == []
    raw = zarr.open(out, "r")["raw"]
    assert raw.attrs["bc_profile"] == "bright"
    assert int(raw[0, 16, 16]) == int(raw[1, 16, 16]) < SPLIT_PIXEL


def test_export_refuses_a_section_file_it_cannot_read(
    split_series, tmp_path, monkeypatch
):
    """A section file that cannot be read is not taken to have the profile:
    the read's error is raised and the zarr there is kept."""
    series = split_series
    fp = tmp_path / "existing.zarr"
    before = _existing_zarr(fp)
    shown = _dialogs(monkeypatch)
    target = series.presentSection(0)
    real_open = open

    def refusing(file, *args, **kwargs):
        if isinstance(file, str) and file == target:
            raise PermissionError(13, "Permission denied", file)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", refusing)
    with pytest.raises(PermissionError):
        _split_export(series, [0], fp, bc=True)
    monkeypatch.undo()

    assert shown == []
    assert {p: p.read_bytes() for p in fp.rglob("*") if p.is_file()} == before
