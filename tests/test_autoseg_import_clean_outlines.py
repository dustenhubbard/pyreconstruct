"""The label import writes no trace that Series > Clean up would then repair.

On a real autoseg series (124 sections, 54,380 traces) the importer's outlines
gave Clean up 477 self-crossing traces, 184 pixel-dust traces and 1,174 open
two-point lines. Every self-crossing one came from findContours walking twice
through a pixel where a label touches itself at a corner, not from the point
reduction. The import now splits such an outline into its loops, and skips an
outline that is a line or a speck at or below the pixel-dust default.
"""
import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.datatypes import Series


def _figure_eight():
    """Two 6 x 6 squares that touch only at one corner pixel.

    Smaller ones do not reach the split: the point reduction drops the pixel
    the outline visits twice, and returns one valid outline round both.
    """
    mask = np.zeros((16, 16), dtype=bool)
    mask[2:8, 2:8] = True
    mask[8:14, 8:14] = True
    return mask


def _area(ext):
    x, y = np.asarray(ext, dtype=float).T
    return 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))


def test_a_corner_touch_becomes_two_simple_outlines():
    from shapely.geometry import Polygon

    exteriors = conversions.getExteriors(_figure_eight())

    assert len(exteriors) == 2
    assert all(Polygon(ext).is_valid for ext in exteriors)
    ## each loop is the 5 x 5 square through the centers of its edge pixels
    assert sorted(_area(ext) for ext in exteriors) == [25.0, 25.0]


def test_a_simple_outline_is_returned_as_it_was():
    mask = np.zeros((10, 10), dtype=bool)
    mask[2:8, 3:7] = True

    (ext,) = conversions.getExteriors(mask)

    assert ext.tolist() == [[3, 2], [3, 7], [6, 7], [6, 2]]


def _import(tmp_path, real_series, labels_2d, pick=1, scale=1.0, **kwargs):
    """Import labels into one section; a label pixel is ``scale`` section pixels across."""
    snum = sorted(real_series.sections)[pick]
    section = real_series.loadSection(snum)
    mag = section.mag * scale
    rows, cols = labels_2d.shape
    zg = zarr.open(str(tmp_path / f"labels{pick}.zarr"), "w")
    raw = zg.create_dataset("raw", shape=(1, rows, cols), dtype=np.uint8)
    raw.attrs.update({
        "voxel_size": [50, 4, 4], "offset": [0, 0, 0],
        "true_mag": mag, "window": [0, 0, cols * mag, rows * mag],
        "sections": [snum],
        ## the section's own transform, so the labels sit in the field as drawn
        "alignment": {str(snum): section.tform.getList()},
    })
    labels = zg.create_dataset("labels_x", shape=(1, rows, cols), dtype=np.uint64)
    labels[0] = labels_2d
    labels.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})

    conversions.setDT()
    conversions.importSection(zg, "labels_x", snum, real_series, **kwargs)
    return snum


def _autoseg(series, snum):
    contours = series.loadSection(snum).contours
    return {name: len(contours[name]) for name in contours
            if name.startswith("autoseg_") and len(contours[name])}


def test_import_leaves_nothing_for_clean_up(tmp_path, real_series):
    labels = np.zeros((80, 80), dtype=np.uint64)
    labels[5:25, 5:25] = 7               # a real object
    labels[40:56, 40:56][_figure_eight()] = 8  # touches itself at a corner
    labels[60:62, 60:62] = 9             # 2 x 2 speck: area 1 px^2
    labels[70, 10:30] = 10               # one pixel wide: a line
    labels[30:33, 60:63] = 11            # 3 x 3 speck: area 4 px^2
    labels[5:9, 60:64] = 12              # 4 x 4: area 9 px^2, still dust
    labels[5:10, 70:75] = 13             # 5 x 5: area 16 px^2, kept

    snum = _import(tmp_path, real_series, labels)

    contours = real_series.loadSection(snum).contours
    autoseg = _autoseg(real_series, snum)
    assert autoseg == {"autoseg_7": 1, "autoseg_8": 2, "autoseg_13": 1}
    assert all(t.closed for name in autoseg for t in contours[name])

    clean_up = (
        real_series.findPixelDustTraces(Series.PIXEL_DUST_DEFAULT_PX, include_locked=True)
        + real_series.findSelfCrossingTraces()
        + real_series.findEmptyTraces(include_locked=True)
    )
    assert [r for r in clean_up if r["name"].startswith("autoseg_")] == []

    ## an id with nothing left on the section joins no group from it
    grouped = set(real_series.object_groups.getGroupObjects("seg_labels_x"))
    assert grouped == {"autoseg_7", "autoseg_8", "autoseg_13"}


def test_dust_is_at_or_below_the_threshold():
    assert Series.isPixelDust(10.0, 1.0, 10.0)
    assert not Series.isPixelDust(10.000001, 1.0, 10.0)
    assert Series.isPixelDust(2.5, 0.5, 10.0)
    assert not Series.isPixelDust(0.1, 1.0, 0)


def test_the_floor_measures_the_saved_outline(tmp_path, real_series):
    """An outline a hair over 10 px^2 before the save rounds its points can
    be under it once read back. The import measures the rounded points, so
    the scan finds nothing it let in."""
    labels = np.zeros((40, 40), dtype=np.uint64)
    labels[5:8, 5:11] = 20               # 3 x 6 pixels: area 2 x 5 = 10 px^2
    labels[20:23, 5:12] = 21             # 3 x 7 pixels: area 2 x 6 = 12 px^2

    snum = _import(tmp_path, real_series, labels, scale=1.0000001)

    assert "autoseg_21" in _autoseg(real_series, snum)
    dust = real_series.findPixelDustTraces(
        Series.PIXEL_DUST_DEFAULT_PX, include_locked=True
    )
    assert [r for r in dust if r["name"].startswith("autoseg_")] == []


def test_the_floor_counts_the_sections_own_pixels(tmp_path, real_series):
    """Labels coarser or finer than the section's image are measured in the
    section's pixels, as the pixel-dust scan measures them."""
    coarse = np.zeros((20, 20), dtype=np.uint64)
    coarse[2:5, 2:5] = 30   # 2 x 2 label px = 4, but 16 section px^2
    snum = _import(tmp_path, real_series, coarse, pick=1, scale=2.0)
    assert _autoseg(real_series, snum) == {"autoseg_30": 1}

    fine = np.zeros((40, 40), dtype=np.uint64)
    fine[2:7, 2:7] = 31     # 4 x 4 label px = 16, but 4 section px^2
    snum = _import(tmp_path, real_series, fine, pick=2, scale=0.5)
    assert _autoseg(real_series, snum) == {}


def test_every_loop_of_a_nested_result_is_kept(monkeypatch):
    """make_valid can return a MultiPolygon inside a GeometryCollection."""
    from shapely.geometry import (
        GeometryCollection, LineString, MultiPolygon, Polygon,
    )

    loops = [Polygon([(0, 0), (0, 4), (4, 4), (4, 0)]),
             Polygon([(10, 10), (10, 13), (13, 13), (13, 10)])]
    nested = GeometryCollection(
        [MultiPolygon(loops), LineString([(4, 4), (10, 10)])]
    )
    monkeypatch.setattr(conversions, "make_valid", lambda poly: nested)
    bow_tie = np.array([[0, 0], [4, 4], [4, 0], [0, 4]])

    split = conversions.splitSelfTouching(bow_tie)

    assert sorted(_area(ext) for ext in split) == [9.0, 16.0]


@pytest.mark.parametrize("label, size, ids", [(0, 20, None), (9, 2, None), (7, 20, [9])],
                         ids=["blank", "a speck", "another label"])
def test_a_section_that_gets_no_trace_is_not_saved(tmp_path, real_series, label, size, ids):
    labels = np.zeros((80, 80), dtype=np.uint64)
    labels[5:5 + size, 5:5 + size] = label
    path = real_series.loadSection(sorted(real_series.sections)[1]).filepath
    with open(path, "ab") as f:  # a save would write the file without it
        f.write(b" ")
    with open(path, "rb") as f:
        before = f.read()

    snum = _import(tmp_path, real_series, labels, ids=ids)

    with open(path, "rb") as f:
        assert f.read() == before
    assert _autoseg(real_series, snum) == {}


def test_the_floor_is_still_the_seventh_argument(tmp_path, real_series, monkeypatch):
    labels = np.zeros((80, 80), dtype=np.uint64)
    labels[5:25, 5:25] = 7
    run = conversions.importSection
    monkeypatch.setattr(conversions, "importSection", lambda *args: run(*args, None, None, 1e9))
    assert _autoseg(real_series, _import(tmp_path, real_series, labels)) == {}
