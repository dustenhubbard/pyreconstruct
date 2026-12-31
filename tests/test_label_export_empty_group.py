"""A group with an empty name exports as labels like any other group.

``seriesToLabels`` took the empty name for "no group given". It exported the
traces tagged ``<newest seg_ group>_keep`` instead, then deleted the rest of
that group from the open series.
"""

import runpy
import sys

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
zarr = pytest.importorskip("zarr")

from PyReconstruct.modules.backend import autoseg, imports  # noqa: E402
from PyReconstruct.modules.backend.autoseg import conversions  # noqa: E402
from PyReconstruct.modules.datatypes import Series, Trace  # noqa: E402

MAG = 0.01  # 200 px images are 2 um across
SEG = "seg_20260101"
SECTIONS = [1, 2, 3]
OBJECTS = {  # name: (x of its box in um, tags, groups)
    "axon": (0.2, set(), ["", "named"]),
    "autoseg_1": (0.8, {f"{SEG}_keep"}, [SEG]),
    "autoseg_2": (1.4, set(), [SEG]),
}


@pytest.fixture
def series(tmp_path, qapp):
    images = []
    for i in range(4):
        images.append(str(tmp_path / f"img{i}.png"))
        cv2.imwrite(images[-1], np.full((200, 200), 90, np.uint8))

    series = Series.new(images, "empty", MAG, 0.05)
    for snum in SECTIONS:
        section = series.loadSection(snum)
        for name, (x, tags, _) in OBJECTS.items():
            trace = Trace(name, (255, 0, 0), closed=True)
            trace.points = [(x, 0.5), (x + 0.4, 0.5), (x + 0.4, 1.5), (x, 1.5)]
            trace.tags = set(tags)
            section.addTrace(trace, log_event=False)
        section.save()
    for name, (_, _, groups) in OBJECTS.items():
        for group in groups:
            series.object_groups.add(group, name)
        series.setAttr(name, "comment", f"about {name}")
    series.save()
    yield series
    series.close()


def _content(series):
    """Every trace as saved, every group and every object comment."""
    traces = {
        snum: [t.getList() for t in series.loadSection(snum).tracesAsList()]
        for snum in series.sections
    }
    comments = {name: series.getAttr(name, "comment") for name in OBJECTS}
    return traces, series.object_groups.getGroupDict(), comments


def test_the_command_exports_the_group_with_an_empty_name(series, tmp_path, monkeypatch):
    jser = tmp_path / "empty.jser"
    series.saveJser(str(jser))
    out = tmp_path / "out.zarr"
    monkeypatch.setattr(imports, "modules_available", lambda *a, **k: True)
    monkeypatch.setattr(autoseg, "rechunk", lambda *a, **k: True)
    monkeypatch.setattr(sys, "argv", [
        "create_ng_zarr.py", str(jser), "-o", str(out), "-g", "", "named",
    ])

    runpy.run_module(
        "PyReconstruct.assets.scripts.create_ng_zarr.create_ng_zarr",
        run_name="__main__",
    )

    zg = zarr.open(str(out), "r")
    assert sorted(zg) == ["labels_", "labels_named", "raw"]
    empty, named = zg["labels_"], zg["labels_named"]
    assert empty.attrs["gt_lookup"] == {"axon": 1}
    assert all(empty[z].any() for z in range(len(SECTIONS)))
    ## the two groups hold the same object
    np.testing.assert_array_equal(empty[:], named[:])
    assert dict(empty.attrs) == dict(named.attrs)


def test_the_open_series_keeps_everything(series, tmp_path):
    fp = conversions.seriesToZarr(
        series, SECTIONS, MAG, [0.0, 0.0, 2.0, 2.0], data_fp=str(tmp_path / "out.zarr")
    )
    before = _content(series)

    assert conversions.seriesToLabels(series, fp, "", img_mag=MAG)

    assert _content(series) == before


def test_no_group_is_refused_before_anything_is_written(series, tmp_path):
    fp = conversions.seriesToZarr(
        series, SECTIONS, MAG, [0.0, 0.0, 2.0, 2.0], data_fp=str(tmp_path / "out.zarr")
    )

    with pytest.raises(ValueError, match="needs a group"):
        conversions.seriesToLabels(series, fp, None, img_mag=MAG)

    assert list(zarr.open(fp, "r")) == ["raw"]
