"""Neuroglancer zarr export can apply the displayed brightness/contrast (fork #1332).

The export drew every section without brightness or contrast. With
`--bc_profile` (the "Apply brightness/contrast" box in the export dialog)
each section is drawn with that profile's values, the same pixels the field
shows, band by band. It is off by default.
"""

import itertools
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
from PyReconstruct.modules.datatypes.section import drawableBCValue, usableBCValue  # noqa: E402
from PyReconstruct.modules.gui.utils.utils import bc_profile_label  # noqa: E402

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


## A profile can hold values the palette cannot set: a file is not clamped on
## load (JSER_FORMAT.md). The field draws a section with such a profile only
## when the section has no profile from -100 to 100 (Series.shownBCProfile), so
## picking it is refused, and an export with it is refused for each section the
## field would draw with another profile. The field's pixels after a save and
## reopen are the export's.

def _pick(main_window, name):
    """Pick a profile from the status bar menu, as a user does."""
    menu = main_window.quickSwitchBCProfile()
    next(a for a in menu.actions() if a.text() == name).trigger()
    menu.close()


def _open_with_bright(main_window, series, tmp_path, values):
    """Save series with bright set to values on those sections, and open it."""
    for snum, value in values.items():
        section = series.loadSection(snum)
        section.bc_profiles["bright"] = value
        section.save()
    series.current_section = 0
    path = str(tmp_path / "bc.jser")
    series.saveJser(path, close=True)
    main_window.openSeries(jser_fp=path, query_prev=False)
    return path


def _reopen(main_window, path):
    main_window.saveToJser(notify=False, close=True)
    main_window.openSeries(jser_fp=path, query_prev=False)


def _shown(main_window):
    """The profile name, palette values and drawn pair the window shows."""
    w = main_window
    w.field.updateStatusBar()
    return (
        w.series.bc_profile,
        w.field.status_list[2],
        [b.text() for b, _ in w.mouse_palette.bc_widgets[:2]],
        w.field.section.shownBC(),
    )


def _field_matches_export(main_window, tmp_path, snum, name):
    """Export section snum with the displayed profile; the interior pixels
    are the field's. Returns how many of them the profile changed."""
    w = main_window
    series = w.series
    assert w.field.section.n == snum and series.bc_profile == name
    fp = conversions.seriesToZarr(
        series, [snum], MAG, WINDOW, data_fp=str(tmp_path / f"{snum}-{name}.zarr"), bc=True,
    )
    raw = zarr.open(fp, "r")["raw"]
    assert raw.attrs["bc_profile"] == name
    field = w.field.section_layer.generateImageArray(PIXMAP_DIM, WINDOW, bc=True)
    plain = w.field.section_layer.generateImageArray(PIXMAP_DIM, WINDOW, bc=False)
    inside, edge = _footprint(series, snum, WINDOW, PIXMAP_DIM)
    interior = inside & ~edge
    np.testing.assert_array_equal(field[interior], raw[0][interior])
    return int(np.count_nonzero((field != plain) & interior))


def _stored_bright(path, snum):
    """Section snum's bright profile as the saved .jser holds it."""
    import json

    with open(path) as f:
        sections = json.load(f)["sections"]
    return sections[snum]["brightness_contrast_profiles"]["bright"]


@pytest.mark.gui
@pytest.mark.parametrize("contrast", [100, 101])
def test_a_picked_profile_exports_what_the_field_shows_after_reopen(
    contrast, main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    w = main_window
    path = _open_with_bright(w, bc_series, tmp_path, {0: (5, contrast)})
    before = _shown(w)
    assert before[0] == "default"

    _pick(w, "bright")

    if contrast == 100:
        assert _shown(w) == (
            "bright", "B/C Profile: bright", ["5", "100"], (5, 100)
        )
        assert main_window_dialogs.notices == []
    else:
        ## refused: nothing switched, and the stored values are kept
        assert _shown(w) == before
        assert len(main_window_dialogs.notices) == 1
        assert "bright" in main_window_dialogs.notices[0]
        assert tuple(w.field.section.bc_profiles["bright"]) == (5, 101)
        assert not w.series.modified
    _reopen(w, path)

    assert _stored_bright(path, 0) == [5, contrast]
    name = "bright" if contrast == 100 else "default"
    assert w.series.bc_profile == name
    changed = _field_matches_export(w, tmp_path, 0, name)
    assert changed > 0 if contrast == 100 else changed == 0

    ## the profile itself is not exported where the field draws another
    w.series.bc_profile = "bright"
    fp = tmp_path / "bright.zarr"
    if contrast == 101:
        with pytest.raises(ValueError, match=r"Section 0 .*'bright'"):
            conversions.seriesToZarr(w.series, [0], MAG, WINDOW, data_fp=str(fp), bc=True)
        assert not fp.exists()
        assert _stored_bright(path, 0) == [5, 101]


@pytest.mark.gui
@pytest.mark.parametrize("contrast", [100, 101])
def test_a_profile_picked_in_the_profiles_dialog_is_refused_out_of_range(
    contrast, main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch
):
    from PyReconstruct.modules.gui.main import main_window as mw

    class Picked:
        def __init__(self, *args):
            pass

        def exec(self):
            return ("bright", {}), True

    monkeypatch.setattr(mw, "BCProfilesDialog", Picked)
    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {0: (5, contrast)})
    before = _shown(w)

    w.changeBCProfiles()

    if contrast == 100:
        assert _shown(w)[0] == "bright" and main_window_dialogs.notices == []
    else:
        assert _shown(w) == before
        assert len(main_window_dialogs.notices) == 1


@pytest.mark.gui
def test_a_profile_usable_on_one_section_only_exports_what_the_field_shows(
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    w = main_window
    path = _open_with_bright(w, bc_series, tmp_path, {0: (5, 100), 1: (5, 101)})

    _pick(w, "bright")
    assert _shown(w)[0] == "bright" and main_window_dialogs.notices == []
    _reopen(w, path)

    assert w.series.bc_profile == "bright"
    assert _field_matches_export(w, tmp_path, 0, "bright") > 0
    ## section 1 is drawn with another profile: an export with bright refuses it
    fp = tmp_path / "both.zarr"
    with pytest.raises(ValueError, match=r"Section 1 .*'bright'"):
        conversions.seriesToZarr(w.series, [0, 1], MAG, WINDOW, data_fp=str(fp), bc=True)
    assert not fp.exists()

    ## on section 1 the window shows the profile the field draws, and bright
    ## cannot be picked there
    w.changeSection(1)
    shown = _shown(w)
    assert shown[0] == "default" and shown[3] == (0, 0)
    _pick(w, "bright")
    assert _shown(w) == shown
    assert len(main_window_dialogs.notices) == 1
    assert _field_matches_export(w, tmp_path, 1, "default") == 0

    _reopen(w, path)
    assert _stored_bright(path, 0) == [5, 100]
    assert _stored_bright(path, 1) == [5, 101]


def test_export_takes_a_section_with_no_profile_in_range(split_series, tmp_path, monkeypatch):
    """With no profile from -100 to 100 the field draws the named one as it
    is stored, and so does the export."""
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    section = split_series.loadSection(0)
    section.bc_profiles = {"bright": (-50, 101)}
    section.save()
    assert section.shownBC() == (-50, 101)

    raw = zarr.open(_split_export(split_series, [0], tmp_path / "far.zarr", bc=True), "r")["raw"]

    layer = SectionLayer(split_series.loadSection(0), split_series)
    np.testing.assert_array_equal(
        raw[0], layer.generateImageArray((32, 32), SPLIT_WINDOW, bc=True, rows=(0, 32))
    )


@pytest.mark.parametrize(
    "scalars, drawn", [((5, 101), None), ((150, 40), (0, 40))], ids=["outside", "fixed"]
)
def test_export_checks_the_default_an_older_section_file_loads_with(
    scalars, drawn, split_series, tmp_path, monkeypatch
):
    """An older file keeps brightness and contrast outside its profiles, and
    loads them as default (Section.updateJSON sets a brightness past 100 to
    0). The export checks that default as the field draws it."""
    import json

    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    series = split_series
    path = series.presentSection(0)
    with open(path) as f:
        data = json.load(f)
    data["brightness"], data["contrast"] = scalars
    data["brightness_contrast_profiles"] = {"bright": [-50, 0]}
    with open(path, "w") as f:
        json.dump(data, f)
    series.bc_profile = "default"
    fp = tmp_path / "older.zarr"

    if drawn is None:
        with pytest.raises(ValueError, match=r"Section 0 has brightness/contrast profile 'default'"):
            _split_export(series, [0], fp, bc=True)
        assert not fp.exists()
    else:
        assert series.loadSection(0).bc_profiles["default"] == drawn
        raw = zarr.open(_split_export(series, [0], fp, bc=True), "r")["raw"]
        assert raw.attrs["bc_profile"] == "default"
        layer = SectionLayer(series.loadSection(0), series)
        np.testing.assert_array_equal(
            raw[0], layer.generateImageArray((32, 32), SPLIT_WINDOW, bc=True, rows=(0, 32))
        )


## A file can hold a value that is not a pair of numbers, such as [5], under a
## profile. Where the section has no profile from -100 to 100 the field keeps
## a numeric pair as it is stored, but it cannot draw [5]: picking it, paging
## to it, or exporting it is refused before anything switches or is written.

def _hashes(fp):
    """The sha256 of every file under fp."""
    import hashlib

    return {
        str(p.relative_to(fp)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(fp.rglob("*")) if p.is_file()
    }


def _errors(monkeypatch):
    """Exceptions a Qt slot raised, as sys.excepthook gets them."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: errors.append(f"{t.__name__}: {v}"))
    return errors


def _no_pair_series(main_window, series, tmp_path):
    """Default out of range on 0 and 1; bright [5] on 0, (5, 101) on 1."""
    for snum in (0, 1):
        section = series.loadSection(snum)
        section.bc_profiles["default"] = (-50, 101)
        section.save()
    return _open_with_bright(main_window, series, tmp_path, {0: [5], 1: (5, 101)})


@pytest.mark.gui
def test_a_profile_with_no_pair_is_refused_where_no_profile_is_in_range(
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch
):
    w = main_window
    path = _no_pair_series(w, bc_series, tmp_path)
    errors = _errors(monkeypatch)
    states = w.field.series_states
    before = _shown(w)
    assert before == ("default", "B/C Profile: original", ["-50", "101"], (-50, 101))
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}

    _pick(w, "bright")

    assert errors == []
    assert _shown(w) == before
    assert main_window_dialogs.notices == [
        'Section 0 has no usable brightness and contrast pair for profile "bright", '
        "so it was not selected. Choose another profile."
    ]
    assert not w.series.modified and len(states.undos) == 0
    assert list(w.field.section.bc_profiles["bright"]) == [5]
    assert files == {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}

    ## a numeric pair is drawn as stored where no profile is in range
    w.changeSection(1)
    _pick(w, "bright")
    assert errors == []
    assert _shown(w) == ("bright", "B/C Profile: bright", ["5", "101"], (5, 101))
    assert len(main_window_dialogs.notices) == 1

    ## paging back draws a profile section 0 can draw
    w.changeSection(0)
    assert errors == []
    assert _shown(w) == before

    _reopen(w, path)
    assert errors == []
    assert _stored_bright(path, 0) == [5]
    assert _stored_bright(path, 1) == [5, 101]


@pytest.mark.parametrize("exported", [[1], [0, 1]], ids=["alone", "mixed"])
def test_export_refuses_a_profile_with_no_pair_and_keeps_the_zarr(
    exported, split_series, tmp_path, monkeypatch
):
    """The real worker pool, over a zarr already at the path: a section with
    [5] and no profile in range is refused before the zarr is touched."""
    series = split_series
    section = series.loadSection(1)
    section.bc_profiles = {"default": [5, 101], "bright": [5]}
    section.save()
    files = {n: open(series.presentSection(n), "rb").read() for n in (0, 1)}
    fp = tmp_path / "existing.zarr"
    _existing_zarr(fp)
    before = _hashes(fp)
    assert len(before) >= 2
    shown = _dialogs(monkeypatch)

    with pytest.raises(ValueError) as refused:
        _split_export(series, exported, fp, bc=True)

    assert str(refused.value) == (
        "Section 1 has no usable brightness and contrast pair for profile 'bright'. "
        "Export without brightness/contrast, or leave that section out."
    )
    assert shown == []
    assert _hashes(fp) == before
    assert zarr.open(str(fp), "r")["raw"][0, 0, 0] == 42
    assert series.bc_profile == "bright"
    assert files == {n: open(series.presentSection(n), "rb").read() for n in (0, 1)}


def _parent_brightness(self, image_layer, brightness):
    """SectionLayer._drawBrightness as the parent commit a7985680 has it."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter

    painter = QPainter(image_layer)
    b = brightness / 100
    painter.setBrush(Qt.white if b >= 0 else Qt.black)
    painter.setOpacity(abs(b))
    painter.drawPolygon(self.bc_poly)
    painter.end()


def _parent_contrast(self, image_layer, contrast):
    """SectionLayer._drawContrast as the parent commit a7985680 has it."""
    from PySide6.QtGui import QColor, QPainter, QPen

    painter = QPainter(image_layer)
    if contrast >= 0:
        overlays = contrast / 20
        painter.setCompositionMode(QPainter.CompositionMode_Overlay)
        for _ in range(int(overlays)):
            painter.drawImage(0, 0, image_layer)
        opacity = overlays % 1
        if opacity > 0:
            painter.setOpacity(opacity)
            painter.drawImage(0, 0, image_layer)
    else:
        opacity = abs(contrast) / 100
        painter.setOpacity(opacity)
        gray = QColor(128, 128, 128)
        painter.setPen(QPen(gray, 0))
        painter.setBrush(gray)
        painter.drawPolygon(self.bc_poly)
    painter.end()


def _render(series, snum, value, dim, window, parent=False, rows=None):
    """Section snum drawn with value as its only profile, held, not saved.
    With parent, the parent commit's drawing code draws it."""
    section = series.loadSection(snum)
    section.bc_profiles = {"x": value}
    series.bc_profile = "x"
    layer = SectionLayer(section, series)
    if parent:
        layer._drawBrightness = _parent_brightness.__get__(layer)
        layer._drawContrast = _parent_contrast.__get__(layer)
    kwargs = {} if rows is None else {"rows": rows}
    return layer.generateImageArray(dim, window, bc=True, **kwargs)


## Any two finite numbers are drawn as the parent commit drew them. Past the
## slider's range, brightness and a negative contrast draw as at 100, and a
## positive contrast stops once another overlay changes no pixel, so a value
## the parent drew without end, or raised on, is drawn as a converged one.
@pytest.mark.parametrize(
    "value, reference",
    [
        ((5, 100), (5, 100)),
        ((1001, 0), (1001, 0)),
        ((5, 1001), (5, 1001)),
        ((0, -1001), (0, -1001)),
        ((-30, 2501), (-30, 2501)),
        ((-40.5, 333.3), (-40.5, 333.3)),
        ((0, 1e300), (0, 8000)),
        ((10**400, -(10**400)), (100, -100)),
        ((-(10**400), 10**400 + 7), (-100, 8007)),
    ],
    ids=["in-range", "1001-0", "5-1001", "0-m1001", "m30-2501", "float", "1e300", "huge", "huge-c"],
)
def test_the_field_draws_two_finite_numbers_as_the_parent_did(value, reference, bc_series):
    ## 8000 is past the point where another overlay changes no pixel
    assert np.array_equal(
        _render(bc_series, 0, (0, 8000), PIXMAP_DIM, WINDOW, parent=True),
        _render(bc_series, 0, (0, 6000), PIXMAP_DIM, WINDOW, parent=True),
    )
    drawn = _render(bc_series, 0, value, PIXMAP_DIM, WINDOW)
    expected = _render(bc_series, 0, reference, PIXMAP_DIM, WINDOW, parent=True)
    np.testing.assert_array_equal(drawn, expected)
    if value != (5, 100):
        assert not np.array_equal(drawn, _render(bc_series, 0, (5, 100), PIXMAP_DIM, WINDOW))


@pytest.mark.parametrize(
    "contrast, overlays",
    [(0, 1), (100, 6), (101, 7), (1001, range(8, 30)), (10**6, range(8, 30)), (1e300, range(8, 30))],
    ids=["0", "100", "101", "1001", "1e6", "1e300"],
)
def test_a_large_contrast_stops_once_an_overlay_changes_no_pixel(
    contrast, overlays, bc_series, monkeypatch
):
    from PySide6.QtGui import QPainter

    from PyReconstruct.modules.backend.view import image_layer

    drawn = []

    class Counting(QPainter):
        def drawImage(self, *args):
            drawn.append(1)
            return super().drawImage(*args)

    monkeypatch.setattr(image_layer, "QPainter", Counting)
    ## one draw of the image, then the overlays: the parent drew 50 for 1001
    _render(bc_series, 0, (0, contrast), PIXMAP_DIM, WINDOW)
    if isinstance(overlays, range):
        assert len(drawn) in overlays
    else:
        assert len(drawn) == overlays


@pytest.mark.parametrize(
    "value, drawn",
    [
        ((5, 1000), True), ((5, 1001), True), ((1001, 0), True), ((0, -1001), True),
        ([5], False), (["5", 0], False), ([True, 0], False), ([5, 1, 2], False),
        ([None, 0], False),
    ],
    ids=["1000", "1001", "b1001", "m1001", "one", "text", "bool", "three", "null"],
)
def test_export_draws_two_numbers_as_the_field_and_the_parent_draw_them(
    value, drawn, split_series, tmp_path, monkeypatch
):
    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    section = split_series.loadSection(0)
    section.bc_profiles = {"bright": value}
    section.save()
    fp = tmp_path / "far.zarr"

    if drawn:
        raw = zarr.open(_split_export(split_series, [0], fp, bc=True), "r")["raw"]
        layer = SectionLayer(split_series.loadSection(0), split_series)
        np.testing.assert_array_equal(
            raw[0], layer.generateImageArray((32, 32), SPLIT_WINDOW, bc=True, rows=(0, 32))
        )
        np.testing.assert_array_equal(
            raw[0],
            _render(split_series, 0, value, (32, 32), SPLIT_WINDOW, parent=True, rows=(0, 32)),
        )
    else:
        with pytest.raises(ValueError, match="Section 0 has no usable brightness and contrast pair"):
            _split_export(split_series, [0], fp, bc=True)
        assert not fp.exists()


@pytest.mark.parametrize("exported", [[0], [0, 1]], ids=["alone", "mixed"])
def test_export_draws_a_large_pair_with_the_real_workers(
    exported, split_series, tmp_path, monkeypatch
):
    """The real worker pool: [1001, 0] as a section's only profile is drawn as
    stored, beside a section whose profile is in range."""
    series = split_series
    section = series.loadSection(0)
    section.bc_profiles = {"bright": [1001, 0]}
    section.save()
    section = series.loadSection(1)
    section.bc_profiles = {"default": (50, 0), "bright": (-50, 0)}
    section.save()
    shown = _dialogs(monkeypatch)

    fp = _split_export(series, exported, tmp_path / "large.zarr", bc=True)

    assert shown == []
    raw = zarr.open(fp, "r")["raw"]
    assert raw.shape[0] == len(exported)
    for i, snum in enumerate(exported):
        layer = SectionLayer(series.loadSection(snum), series)
        np.testing.assert_array_equal(
            raw[i], layer.generateImageArray((32, 32), SPLIT_WINDOW, bc=True, rows=(0, 32))
        )
    ## brightness 1001 draws white over the whole image, as 100 does
    assert (raw[0] == 255).all()
    assert Series._fileBCProfiles(series, 0) == {"bright": [1001, 0]}


@pytest.mark.gui
@pytest.mark.parametrize("value", [[1001, 0], [5, 1001]], ids=["1001-0", "5-1001"])
def test_a_large_pair_stays_picked_on_paging_and_after_reopen(
    value, main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch
):
    """Section 0 has no profile in range; section 1 has bright in range."""
    import json

    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    w = main_window
    section = bc_series.loadSection(0)
    section.bc_profiles["default"] = (1, 101)
    section.save()
    path = _open_with_bright(w, bc_series, tmp_path, {0: value, 1: (1, 2)})
    errors = _errors(monkeypatch)
    w.changeSection(1)
    _pick(w, "bright")
    assert w.series.bc_profile == "bright"

    w.changeSection(0)

    expected = ("bright", "B/C Profile: bright", [str(v) for v in value], tuple(value))
    assert _shown(w) == expected
    ## the slider stops at its end; the button shows the stored number
    sliders = [s.value() for _, s in w.mouse_palette.bc_widgets[:2]]
    assert sliders == [100 if v >= 100 else round((v / 100) ** 0.5 * 100) for v in value]
    assert errors == [] and main_window_dialogs.notices == []
    assert not w.series.modified
    assert _field_matches_export(w, tmp_path, 0, "bright") > 0

    w.saveToJser(notify=False, close=True)
    with open(path) as f:
        saved = json.load(f)
    assert saved["series"]["current_brightness_contrast_profile"] == "bright"
    assert _stored_bright(path, 0) == value
    w.openSeries(jser_fp=path, query_prev=False)
    assert w.field.section.n == 0
    assert _shown(w) == expected
    assert errors == []


@pytest.mark.gui
def test_the_palette_shows_a_pair_past_the_slider_range(main_window, bc_series, tmp_path, monkeypatch):
    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {})
    errors = _errors(monkeypatch)
    for value, slider in [((10**400, -1e300), [100, -100]), ((-1001.5, 7), [-100, 26])]:
        w.field.section.bc_profiles[w.series.bc_profile] = value
        w.mouse_palette.updateBC()
        assert [s.value() for _, s in w.mouse_palette.bc_widgets[:2]] == slider
        assert [b.text() for b, _ in w.mouse_palette.bc_widgets[:2]] == [str(v) for v in value]
        assert tuple(w.field.section.bc_profiles[w.series.bc_profile]) == value
    assert errors == []


def test_export_refuses_an_out_of_range_profile_and_keeps_the_zarr(
    split_series, tmp_path, monkeypatch
):
    """The real worker pool: out of range where the section has a profile in
    range, the export names the field's other profile."""
    series = split_series
    section = series.loadSection(1)
    section.bc_profiles["bright"] = (5, 101)
    section.save()
    fp = tmp_path / "existing.zarr"
    _existing_zarr(fp)
    before = _hashes(fp)
    shown = _dialogs(monkeypatch)

    with pytest.raises(ValueError) as refused:
        _split_export(series, [0, 1], fp, bc=True)

    assert str(refused.value) == (
        "Section 1 has brightness/contrast profile 'bright' with values outside "
        "-100 to 100, so the field draws it with another profile. Export "
        "without brightness/contrast, or leave that section out."
    )
    assert shown == []
    assert _hashes(fp) == before


def _dialog_ok(monkeypatch, edit, select):
    """OK the real profiles dialog after edit(table), with select's row chosen."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog

    def ok(dialog):
        table = dialog.table
        edit(table)
        table.clearSelection()
        if select is not None:
            table.selectRow(next(
                r for r in range(table.rowCount())
                if table.item(r, 0).data(Qt.UserRole) == select
            ))
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", ok)


def _rename(table):
    table.renameProfile("bright", "renamed")


def _add(table):
    table.addProfile("copy")


@pytest.mark.gui
@pytest.mark.parametrize(
    "bright, edit, select, applied",
    [
        ((5, 101), _rename, "renamed", False),
        ((5, 101), _add, "bright", False),
        ([5], _rename, "renamed", False),
        ((5, 100), _rename, "renamed", True),
        ((5, 100), _add, "bright", True),
        ((5, 101), _rename, None, True),
    ],
    ids=["rename-out", "add-out", "rename-no-pair", "rename-ok", "add-ok", "edit-only"],
)
def test_a_dialog_ok_with_edits_and_a_refused_choice_applies_nothing(
    bright, edit, select, applied,
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {0: bright})
    errors = _errors(monkeypatch)
    states = w.field.series_states
    before = _shown(w)
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    _dialog_ok(monkeypatch, edit, select)

    w.changeBCProfiles()

    assert errors == []
    after = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    if applied:
        assert main_window_dialogs.notices == []
        assert after != files
        assert w.series.modified and len(states.undos) == 1
        assert _shown(w)[0] == (select or "default")
    else:
        assert after == files
        assert not w.series.modified and len(states.undos) == 0
        assert _shown(w) == before
        assert sorted(w.field.section.bc_profiles) == ["bright", "default"]
        assert len(main_window_dialogs.notices) == 1
        assert main_window_dialogs.notices[0].endswith(
            "Choose another profile. The changes in the dialog were not applied."
        )


def _rename_empty(table):
    table.renameProfile("bright", "")


def _no_edit(table):
    pass


## A profile can be named "" (the Rename dialog takes it), and the dialog
## returns None when no row is selected: a selected "" is a choice.
@pytest.mark.gui
@pytest.mark.parametrize(
    "profiles, edit, select, applied, shown",
    [
        ({"bright": [5]}, _rename_empty, "", False, "default"),
        ({"bright": (5, 100)}, _rename_empty, "", True, ""),
        ({"bright": [5]}, _rename, None, True, "default"),
        ({"": [5]}, _no_edit, "", False, "default"),
        ({"": (5, 100)}, _no_edit, "", False, ""),
    ],
    ids=["rename-empty-no-pair", "rename-empty-ok", "rename-no-selection", "empty-no-pair", "empty-ok"],
)
def test_a_selected_empty_profile_name_is_checked_like_any_other(
    profiles, edit, select, applied, shown,
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    for snum in bc_series.sections:
        section = bc_series.loadSection(snum)
        section.bc_profiles = {"default": (0, 0), **profiles}
        section.save()
    _open_with_bright(w, bc_series, tmp_path, {})
    errors = _errors(monkeypatch)
    states = w.field.series_states
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    _dialog_ok(monkeypatch, edit, select)

    w.changeBCProfiles()

    assert errors == []
    after = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    assert w.series.bc_profile == shown
    if applied:
        assert main_window_dialogs.notices == []
        assert after != files
        assert w.series.modified and len(states.undos) == 1
    else:
        assert after == files
        assert not w.series.modified and len(states.undos) == 0
        if shown == "default":
            assert len(main_window_dialogs.notices) == 1
            assert 'profile ""' in main_window_dialogs.notices[0]
            if edit is not _no_edit:
                assert main_window_dialogs.notices[0].endswith(
                    "The changes in the dialog were not applied."
                )
        else:
            assert main_window_dialogs.notices == []


## The dialog's edit is applied to the section files, which the window's
## held copy of the displayed section may not match (a write it did not
## see). The pick is checked against what the files will hold.
@pytest.mark.gui
@pytest.mark.parametrize(
    "held, on_file, edit, select, applied",
    [
        ((5, 100), [5], _rename, "renamed", False),
        ([5], (5, 100), _rename, "renamed", True),
        ((5, 100), (5, 101), _add, "bright", False),
        ((5, 101), (5, 100), _add, "bright", True),
    ],
    ids=["file-no-pair", "file-ok", "add-file-out", "add-file-ok"],
)
def test_a_dialog_ok_checks_the_pick_against_the_section_file(
    held, on_file, edit, select, applied,
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {0: held})
    section = w.series.loadSection(0)
    section.bc_profiles["bright"] = on_file
    section.save(update_series_data=False)
    assert tuple(w.field.section.bc_profiles["bright"]) == tuple(held)
    errors = _errors(monkeypatch)
    states = w.field.series_states
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    _dialog_ok(monkeypatch, edit, select)

    w.changeBCProfiles()

    assert errors == []
    after = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    if applied:
        assert main_window_dialogs.notices == []
        assert after != files
        assert w.series.modified and len(states.undos) == 1
        assert _shown(w)[0] == select
        assert tuple(w.field.section.bc_profiles[select]) == tuple(on_file)
    else:
        assert after == files
        assert not w.series.modified and len(states.undos) == 0
        assert w.series.bc_profile == "default"
        assert len(main_window_dialogs.notices) == 1
        assert main_window_dialogs.notices[0].endswith(
            "Choose another profile. The changes in the dialog were not applied."
        )


def test_a_refusal_shows_the_profile_name_as_written(monkeypatch):
    from types import SimpleNamespace

    from PyReconstruct.modules.gui.main import main_window as mw

    shown = []
    monkeypatch.setattr(mw, "notify", shown.append)
    series = Series.__new__(Series)
    series.bc_profile = "default"
    section = SimpleNamespace(n=0, bc_profiles={"default": [0, 0], "<b>x</b>": [5, 101]})
    window = SimpleNamespace(series=series, field=SimpleNamespace(section=section))

    assert mw.chooseBCProfile(window, "<b>x</b>") is False
    assert len(shown) == 1 and "&lt;b&gt;x&lt;/b&gt;" in shown[0] and "<b>x" not in shown[0]


## The dialog checks the pick against the displayed section's file. If that
## file cannot be read, the held values may not be the file's: nothing is
## checked against them and nothing is applied, and a later OK checks the file.
def _add_spare(table):
    table.addProfile("spare")


def _one_shot(monkeypatch, path, fault):
    """Fail the first read of the section file at path, then read as usual."""
    import builtins

    import json

    failed = []
    if fault in ("reader", "decode"):
        read = Series._fileBCProfiles

        def flaky(series, snum):
            if not failed:
                failed.append(snum)
                if fault == "decode":
                    raise json.JSONDecodeError("Expecting value", "", 0)
                raise OSError("temporary read failure")
            return read(series, snum)

        monkeypatch.setattr(Series, "_fileBCProfiles", staticmethod(flaky))
    else:
        original = builtins.open

        def once(file, mode="r", *args, **kwargs):
            if mode == "rb" and str(file) == path and not failed:
                failed.append(file)
                raise PermissionError(13, "single read refused", file)
            return original(file, mode, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", once)
    return failed


@pytest.mark.gui
@pytest.mark.parametrize("fault", ["reader", "open", "decode"])
@pytest.mark.parametrize(
    "held, on_file, edit, select, applied",
    [
        ((5, 100), [5], _rename, "renamed", False),
        ([5], (5, 100), _rename, "renamed", True),
        ((5, 100), (5, 101), _add, "bright", False),
        ((5, 101), (5, 100), _add, "bright", True),
        ((5, 100), [5], _rename_empty, "", False),
        ([5], (5, 100), _rename_empty, "", True),
    ],
    ids=["file-no-pair", "file-ok", "add-file-out", "add-file-ok", "empty-no-pair", "empty-ok"],
)
def test_a_dialog_ok_that_cannot_read_the_section_file_applies_nothing(
    held, on_file, edit, select, applied, fault,
    main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {0: held})
    errors = _errors(monkeypatch)
    # an edit to redo: added, undone and saved
    _dialog_ok(monkeypatch, _add_spare, None)
    w.changeBCProfiles()
    w.undo_act.trigger()
    w.saveToJser(notify=False)
    states = w.field.series_states
    assert not w.series.modified and w.redo_act.isEnabled()
    undos, redos = list(states.undos), list(states.redos)
    # the file differs from the held section, both ways
    section = w.series.loadSection(0)
    section.bc_profiles["bright"] = on_file
    section.save(update_series_data=False)
    assert tuple(w.field.section.bc_profiles["bright"]) == tuple(held)
    path = w.series.presentSection(0)
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    failed = []

    def failing_edit(table):
        edit(table)
        failed.append(_one_shot(monkeypatch, path, fault))

    _dialog_ok(monkeypatch, failing_edit, select)
    w.changeBCProfiles()

    assert errors == []
    assert len(failed) == 1 and len(failed[0]) == 1
    after = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    assert after == files
    assert not w.series.modified
    assert states is w.field.series_states
    assert states.undos == undos and states.redos == redos and w.redo_act.isEnabled()
    assert w.series.bc_profile == "default"
    assert main_window_dialogs.notices == [
        "Section 0 could not be read to check the selected profile. "
        "The changes in the dialog were not applied. Try again."
    ]

    # the same OK again, with the file read: checked against the file
    _dialog_ok(monkeypatch, edit, select)
    w.changeBCProfiles()

    assert errors == []
    after = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    if applied:
        assert len(main_window_dialogs.notices) == 1
        assert after != files
        assert w.series.modified and len(states.undos) == len(undos) + 1
        assert _shown(w)[0] == select
        assert tuple(w.field.section.bc_profiles[select]) == tuple(on_file)
    else:
        assert after == files
        assert not w.series.modified
        assert states.undos == undos and states.redos == redos
        assert w.series.bc_profile == "default"
        assert len(main_window_dialogs.notices) == 2
        assert main_window_dialogs.notices[1].endswith(
            "Choose another profile. The changes in the dialog were not applied."
        )
        # and Redo still gives back the edit undone before
        w.redo_act.trigger()
        assert errors == []
        assert "spare" in Series._fileBCProfiles(w.series, 0)
        assert w.series.modified


## A series whose saved profile is missing on the section it opens on, where
## the only profile every section has is out of range on that section, opens
## on that profile as it did before the range checks; a malformed one is not
## picked.
@pytest.mark.gui
def test_a_series_opens_on_a_shared_pair_out_of_range_when_its_profile_is_missing(
    main_window, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    section = bc_series.loadSection(0)
    section.bc_profiles = {"bright": [1001, 0]}
    section.save()
    bc_series.bc_profile = "default"
    bc_series.current_section = 0
    path = str(tmp_path / "other.jser")
    bc_series.saveJser(path, close=True)
    errors = _errors(monkeypatch)

    w.openSeries(jser_fp=path, query_prev=False)

    assert errors == []
    assert w.field.section.n == 0
    assert _shown(w) == ("bright", "B/C Profile: bright", ["1001", "0"], (1001, 0))
    _reopen(w, path)
    assert errors == []
    assert _shown(w)[0] == "bright"
    assert _stored_bright(path, 0) == [1001, 0]
    import json

    with open(path) as f:
        saved = json.load(f)
    assert saved["series"]["current_brightness_contrast_profile"] == "bright"


## The section a series opens on has the saved profile in range, and another
## section lacks it: the series opens on the saved profile, not on the shared
## one out of range there, and paging to the other section draws what it has.
@pytest.mark.gui
def test_a_series_opens_on_its_profile_where_the_section_has_it_in_range(
    main_window, bc_series, tmp_path, monkeypatch,
):
    w = main_window
    section = bc_series.loadSection(0)
    section.bc_profiles = {"bright": [1001, 0]}
    section.save()
    section = bc_series.loadSection(1)
    section.bc_profiles["bright"] = [5, 101]
    section.save()
    bc_series.bc_profile = "default"
    bc_series.current_section = 1
    path = str(tmp_path / "other.jser")
    bc_series.saveJser(path, close=True)
    errors = _errors(monkeypatch)

    w.openSeries(jser_fp=path, query_prev=False)

    assert errors == []
    assert w.field.section.n == 1
    assert _shown(w) == ("default", "B/C Profile: original", ["0", "0"], (0, 0))
    w.changeSection(0)
    assert errors == []
    assert _shown(w) == ("bright", "B/C Profile: bright", ["1001", "0"], (1001, 0))


@pytest.mark.parametrize(
    "zero, other, current, shown",
    [
        ({"bright": [1001, 0]}, {"bright": (5, 6)}, 0, "bright"),
        ({"bright": [1001, 0], "tone": (1, 2)}, {"bright": (5, 6), "tone": (3, 4)}, 0, "tone"),
        ({"bright": [5]}, {"bright": (5, 6)}, 0, "default"),
        ({"bright": [1001, float("nan")]}, {"bright": (5, 6)}, 0, "default"),
        ({"bright": [1001, 0], "b": ["x", 0]}, {"bright": (5, 6), "b": (1, 1)}, 0, "bright"),
        ({"bright": [1001, 0]}, {"default": (0, 0), "bright": (5, 101)}, 1, "default"),
    ],
    ids=["drawable", "in-range-first", "malformed", "nan", "malformed-sorts-first", "shown-has-it"],
)
def test_a_missing_saved_profile_falls_back_to_a_shared_drawable_pair(zero, other, current, shown):
    series = Series.__new__(Series)
    series.bc_profile = "default"
    series.current_section = current
    series.data = {"sections": {
        0: {"bc_profiles": zero}, 1: {"bc_profiles": other}, 2: {"bc_profiles": dict(other)},
    }}

    series._repointBCProfile()

    assert series.bc_profile == shown


## Opening names the profile the field draws. Two sections and two profiles,
## each value missing, in range, out of range or not a pair, the saved profile
## either one, opened on either section: every case is generated. The window
## fits the profile to the section it opens on (Series.fitOpenedBCProfile), as
## paging, Undo and Redo do. Where that section has a pair the field can draw,
## the status bar shows the name of the profile drawn and the palette shows its
## values, through paging there and back, Undo, Redo, Save, Close and reopen,
## and the stored pairs never change.
## A series whose shown section has no such pair opens as it did before.

MATRIX_NAMES = ("default", "bright")
MATRIX_STATES = ("missing", "in", "out", "bad")
MATRIX_PAIRS = {
    "in": {("default", 0): [-30, 25], ("default", 1): [20, -15],
           ("bright", 0): [40, -35], ("bright", 1): [-45, 30]},
    "out": {("default", 0): [130, 10], ("default", 1): [-120, 5],
            ("bright", 0): [5, 140], ("bright", 1): [60, -160]},
}
MATRIX_MAG = 0.05
MATRIX_DIM = (60, 50)  # WINDOW at MATRIX_MAG
MATRIX_CELLS = [(name, snum) for name in MATRIX_NAMES for snum in (0, 1)]
MATRIX = [
    (states, saved, opened)
    for states in itertools.product(MATRIX_STATES, repeat=len(MATRIX_CELLS))
    for saved in MATRIX_NAMES
    for opened in (0, 1)
]


def _matrix_id(case):
    states, saved, opened = case
    cells = "-".join(f"{name[0]}{snum}{state}" for (name, snum), state in zip(MATRIX_CELLS, states))
    return f"{cells}-{saved}-on{opened}"


def _matrix_profiles(states):
    """Each section's profiles: a state per (name, section)."""
    profiles = {0: {}, 1: {}}
    for (name, snum), state in zip(MATRIX_CELLS, states):
        if state == "bad":
            profiles[snum][name] = [5]
        elif state != "missing":
            profiles[snum][name] = list(MATRIX_PAIRS[state][(name, snum)])
    return profiles


def _kind(profiles, name):
    if name not in profiles:
        return "missing"
    if usableBCValue(profiles[name]):
        return "in"
    return "out" if drawableBCValue(profiles[name]) else "bad"


def _has_pair(profiles):
    return any(drawableBCValue(v) for v in profiles.values())


def _matrix_outcome(case):
    """What a case exercises, from the profile code opening and paging use:
    the window opens one case of each."""
    states, saved, opened = case
    profiles = _matrix_profiles(states)
    shown, other = profiles[opened], profiles[1 - opened]
    series = Series.__new__(Series)
    series.bc_profile = saved
    series.current_section = opened
    series.data = {"sections": {n: {"bc_profiles": p} for n, p in profiles.items()}}
    series._repointBCProfile()
    repointed = series.bc_profile
    if not _has_pair(shown):
        kinds = tuple(_kind(shown, name) for name in MATRIX_NAMES)
        return ("no pair", _kind(shown, repointed), kinds, _has_pair(other))
    fitted = series.shownBCProfile(shown)
    paged = series.shownBCProfile(other, fitted)
    return (
        saved, repointed == saved, fitted == repointed, _kind(shown, repointed),
        _kind(shown, fitted), _kind(other, fitted), paged == fitted, _has_pair(other),
    )


def _first_of_each_outcome():
    seen = {}
    for case in MATRIX:
        seen.setdefault(_matrix_outcome(case), case)
    return list(seen.values())


MATRIX_WINDOW_CASES = _first_of_each_outcome()


@pytest.fixture(scope="module")
def matrix_jser(tmp_path_factory, qapp):
    """A saved series of two sections."""
    folder = tmp_path_factory.mktemp("matrix")
    images = []
    for i in (0, 1):
        image = np.random.default_rng(10 + i).integers(20, 230, (50, 60), np.uint8)
        image[:, :8] = 0
        fp = folder / f"m{i}.png"
        cv2.imwrite(str(fp), image)
        images.append(str(fp))
    series = Series.new(images, "matrix", MATRIX_MAG, 0.05)
    path = folder / "base.jser"
    series.saveJser(str(path), close=True)
    return path


def _matrix_jser(base, tmp_path, case):
    """A copy of base with the case's profiles, saved profile and section."""
    import json

    states, saved, opened = case
    profiles = _matrix_profiles(states)
    data = json.loads(base.read_text())
    for snum in (0, 1):
        data["sections"][snum]["brightness_contrast_profiles"] = profiles[snum]
    data["series"]["current_brightness_contrast_profile"] = saved
    data["series"]["current_section"] = opened
    path = tmp_path / "matrix.jser"
    path.write_text(json.dumps(data))
    return str(path), profiles


def _matrix_stored(path):
    import json

    with open(path) as f:
        sections = json.load(f)["sections"]
    return {snum: sections[snum]["brightness_contrast_profiles"] for snum in (0, 1)}


def _draws_the_named_profile(series, section, layer=None):
    """The palette reads the named profile's pair, and the field's pixels
    are an explicit render of it."""
    name = series.bc_profile
    pair = section.bc_profiles[name]
    assert drawableBCValue(pair)
    assert (section.brightness, section.contrast) == tuple(pair)
    assert section.shownBC() == tuple(pair)
    layer = layer or SectionLayer(section, series)
    field = layer.generateImageArray(MATRIX_DIM, WINDOW, bc=True).copy()
    named = layer.generateImageArray(MATRIX_DIM, WINDOW, bc=True, bc_profile=name).copy()
    np.testing.assert_array_equal(field, named)


def _matrix_export(series, tmp_path):
    """Export both sections with the displayed profile: the named profile's
    pixels, or a refusal before anything is written."""
    fp = tmp_path / "matrix.zarr"
    name = series.bc_profile
    try:
        conversions.seriesToZarr(
            series, [0, 1], MATRIX_MAG, WINDOW, data_fp=str(fp), bc=True,
        )
    except ValueError:
        assert not fp.exists()
        return
    raw = zarr.open(str(fp), "r")["raw"]
    assert raw.attrs["bc_profile"] == name
    for z in (0, 1):
        section = series.loadSection(z)
        assert series.bcProfileProblem(section.bc_profiles, name) is None
        named = SectionLayer(section, series).generateImageArray(
            MATRIX_DIM, WINDOW, bc=True, bc_profile=name,
        )
        inside, edge = _footprint(series, z, WINDOW, MATRIX_DIM)
        np.testing.assert_array_equal(raw[z][inside & ~edge], named[inside & ~edge])


@pytest.mark.parametrize("case", MATRIX, ids=_matrix_id)
def test_opening_names_the_profile_the_field_draws(case, matrix_jser, tmp_path, monkeypatch):
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    path, profiles = _matrix_jser(matrix_jser, tmp_path, case)
    _, saved, opened = case
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        repointed = series.bc_profile
        section = series.loadSection(opened)
        series.fitOpenedBCProfile(section)  # as the window does on open
        assert not series.modified
        if not _has_pair(section.bc_profiles):
            # no pair to draw: the series opens as it did
            assert series.bc_profile == repointed
            return
        _draws_the_named_profile(series, section)
        ## paging there and back (FieldWidget.changeSection)
        for snum in (1 - opened, opened):
            section = series.loadSection(snum)
            series.fitBCProfile(section.bc_profiles)
            if _has_pair(section.bc_profiles):
                _draws_the_named_profile(series, section)
        ## the end of a series Undo or Redo (SeriesStates.undoState)
        series._repointBCProfile()
        series.fitBCProfile()
        _draws_the_named_profile(series, series.loadSection(opened))
        named = series.bc_profile
        ## Save, Close and reopen
        series.saveJser(close=True)
    finally:
        if not series.closed:
            series.close()
    assert _matrix_stored(path) == profiles
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        section = series.loadSection(opened)
        series.fitOpenedBCProfile(section)
        assert series.bc_profile == named
        _draws_the_named_profile(series, section)
        _matrix_export(series, tmp_path)
        assert not series.modified
    finally:
        series.close()
    assert _matrix_stored(path) == profiles


def _window_draws_the_named_profile(window):
    w = window
    name = w.series.bc_profile
    section = w.field.section
    pair = section.bc_profiles[name]
    w.field.updateStatusBar()
    assert w.field.status_list[2] == "B/C Profile: " + bc_profile_label(name, section.bc_profiles)
    assert [b.text() for b, _ in w.mouse_palette.bc_widgets[:2]] == [str(v) for v in pair]
    _draws_the_named_profile(w.series, section, w.field.section_layer)


@pytest.mark.gui
@pytest.mark.parametrize("case", MATRIX_WINDOW_CASES, ids=_matrix_id)
def test_the_window_opens_on_the_profile_it_draws(
    case, main_window, main_window_dialogs, matrix_jser, tmp_path, monkeypatch,
):
    w = main_window
    path, profiles = _matrix_jser(matrix_jser, tmp_path, case)
    _, saved, opened = case
    errors = _errors(monkeypatch)
    if not _has_pair(profiles[opened]):
        ## no pair to draw: opening raises as it did, and nothing is written.
        ## The field draws first, with a value [5] it cannot unpack if the
        ## section has one; with none, the palette's lookup of the name.
        with pytest.raises(ValueError if profiles[opened] else KeyError):
            w.openSeries(jser_fp=path, query_prev=False)
        assert _matrix_stored(path) == profiles
        return

    w.openSeries(jser_fp=path, query_prev=False)

    assert errors == []
    assert w.field.section.n == opened
    assert not w.series.modified and not w.field.series_states.undos
    _window_draws_the_named_profile(w)
    ## paging there and back
    if _has_pair(profiles[1 - opened]):
        for snum in (1 - opened, opened):
            w.changeSection(snum)
            assert errors == []
            _window_draws_the_named_profile(w)
    ## a series step to undo and redo: a copy of the displayed profile
    edit = {name: name for name in w.field.section.bc_profiles}
    edit["spare"] = w.series.bc_profile
    w.series.modifyBCProfiles(edit, series_states=w.field.series_states)
    w.field.reload()
    for act in (w.undo_act, w.redo_act, w.undo_act):
        act.trigger()
        assert errors == []
        _window_draws_the_named_profile(w)
    named = w.series.bc_profile
    ## Save, Close and reopen
    _reopen(w, path)
    assert errors == []
    assert _matrix_stored(path) == profiles
    assert w.series.bc_profile == named and not w.series.modified
    _window_draws_the_named_profile(w)


## The pick is checked against the section file. A file that holds JSON but
## not a section, or JSON nested too deep to read, cannot be checked: the OK
## is refused with the notice, as for a file that cannot be read.
@pytest.mark.parametrize(
    "content", [b"[]", b"[" * 5000 + b"]" * 5000], ids=["array", "nested"],
)
def test_a_section_file_that_is_not_a_section_cannot_be_checked(content, split_series):
    path = split_series.presentSection(0)
    with open(path, "wb") as f:
        f.write(content)
    with pytest.raises(ValueError):
        Series._fileBCProfiles(split_series, 0)


@pytest.mark.gui
@pytest.mark.parametrize(
    "content", [b"[]", b"[" * 5000 + b"]" * 5000], ids=["array", "nested"],
)
def test_a_dialog_ok_on_a_section_file_that_is_not_a_section_applies_nothing(
    content, main_window, main_window_dialogs, bc_series, tmp_path, monkeypatch,
):
    from pathlib import Path

    w = main_window
    _open_with_bright(w, bc_series, tmp_path, {0: (5, 100)})
    errors = _errors(monkeypatch)
    # an edit to redo: added, undone and saved
    _dialog_ok(monkeypatch, _add_spare, None)
    w.changeBCProfiles()
    w.undo_act.trigger()
    w.saveToJser(notify=False)
    states = w.field.series_states
    undos, redos = list(states.undos), list(states.redos)
    path = Path(w.series.presentSection(0))
    good = path.read_bytes()
    files = {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}

    def edit(table):
        table.addProfile("copy")
        path.write_bytes(content)

    _dialog_ok(monkeypatch, edit, "bright")
    try:
        w.changeBCProfiles()
    finally:
        path.write_bytes(good)

    assert errors == []
    assert main_window_dialogs.notices == [
        "Section 0 could not be read to check the selected profile. "
        "The changes in the dialog were not applied. Try again."
    ]
    assert files == {n: open(w.series.presentSection(n), "rb").read() for n in w.series.sections}
    assert not w.series.modified
    assert states.undos == undos and states.redos == redos and w.redo_act.isEnabled()
    assert w.series.bc_profile == "default"
