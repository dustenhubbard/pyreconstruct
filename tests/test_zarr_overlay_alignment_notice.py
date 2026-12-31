"""The Zarr overlay says when it can be out of place.

The overlay is drawn where the Zarr's export had each section. Once a section
has another transform, the image and its traces move and the overlay stays, and
nothing said so. A notice over the overlay's group picker now names the section.
"""
import numpy as np
import pytest
import zarr
from PySide6.QtWidgets import QLabel

from PyReconstruct.modules.backend.view.zarr_layer import ZarrLayer
from PyReconstruct.modules.datatypes import Transform
from tests import test_zarr_label_import_grid as grid

pytestmark = pytest.mark.gui

DIFFERENT = (
    "Section {}: the overlay can be out of place.\n"
    "The zarr has a different alignment for this section."
)
MISSING = (
    "Section {}: the overlay can be out of place.\n"
    "The zarr has no alignment for this section."
)


@pytest.fixture
def window(main_window):
    """A shown window on an alignment whose transforms can change."""
    main_window.series.alignment = "default"
    main_window.show()
    return main_window


def _zarr(window, tmp_path, sections=None):
    """A Zarr of the sections (the one in view), at their present transforms."""
    series = window.series
    sections = sections or [series.current_section]
    fp = grid._zarr(tmp_path, sections[0])
    zg = zarr.open_group(fp, mode="a")
    if len(sections) > 1:
        for name in ("raw", "labels_x"):
            zg[name].resize(len(sections), 100, 100)
    zg["raw"].attrs.update({
        "sections": sections,
        "alignment": {str(n): _saved(window, n) for n in sections},
    })
    return fp


def _saved(window, snum):
    series = window.series
    return series.data["sections"][snum]["tforms"][series.alignment].getList()


def _moved(window):
    """The transform of the section in view, moved in x."""
    tform = window.field.section.tform.getList()
    tform[2] += 0.02
    return Transform(tform)


def _change(window, tform):
    """Give the section in view another transform, as an edit does."""
    window.field.unlockSection()
    window.field.changeTform(tform)
    assert window.field.section.tform.equals(tform)


def _set_alignment(fp, change):
    raw = zarr.open_group(fp, mode="a")["raw"]
    alignment = raw.attrs["alignment"]
    change(alignment)
    raw.attrs["alignment"] = alignment


def _label(window):
    """The label in view that says the overlay can be out of place, or None."""
    labels = [
        label for label in window.findChildren(QLabel)
        if label.isVisible() and "the overlay can be out of place" in label.text()
    ]
    assert len(labels) < 2
    return labels[0] if labels else None


def _notice(window):
    label = _label(window)
    return label.text() if label else None


@pytest.mark.parametrize("group", ["labels_x", "image"])
def test_only_an_overlay_from_another_alignment_shows_the_notice(window, tmp_path, group):
    fp, snum = _zarr(window, tmp_path), window.field.section.n
    if group == "image":
        image = zarr.open_group(fp, mode="a").create_dataset(
            group, data=np.full((3, 1, 100, 100), 200, dtype=np.uint8)
        )
        image.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})
    assert grid._show_labels(window, fp, group).is_labels is (group != "image")
    assert _notice(window) is None
    window.removeZarrLayer()
    _set_alignment(fp, lambda saved: saved.update({str(snum): _moved(window).getList()}))
    grid._show_labels(window, fp, group)
    assert _notice(window) == DIFFERENT.format(snum)


@pytest.mark.parametrize("lost", ["the section", "all of it"])
def test_a_zarr_with_no_saved_alignment_says_so(window, tmp_path, lost):
    fp, snum = _zarr(window, tmp_path), window.field.section.n
    if lost == "the section":
        _set_alignment(fp, lambda saved: saved.pop(str(snum)))
    else:
        del zarr.open_group(fp, mode="a")["raw"].attrs["alignment"]
    grid._show_labels(window, fp, "labels_x")
    assert _notice(window) == MISSING.format(snum)


@pytest.mark.parametrize("change", ["edited", "switched"])
def test_the_notice_follows_a_change_of_alignment(window, tmp_path, change):
    _change(window, Transform([1, 0, 0.02, 0, 1, 0]))
    used = window.series.alignment
    grid._show_labels(window, _zarr(window, tmp_path), "labels_x")
    assert _notice(window) is None
    snum, exported = window.field.section.n, window.field.section.tform
    if change == "edited":
        _change(window, _moved(window))
    else:
        window.changeAlignment("no-alignment")
    assert _notice(window) == DIFFERENT.format(snum)
    if change == "edited":
        _change(window, exported)
    else:
        window.changeAlignment(used)
    assert _notice(window) is None


@pytest.mark.parametrize("deferred", [False, True])
def test_the_notice_follows_the_section_in_view(window, tmp_path, deferred):
    """Also for a Page Up step, which leaves the drawing for later."""
    first, second, outside = sorted(window.series.sections)[:3]
    window.changeSection(first)
    fp = _zarr(window, tmp_path, [first, second])
    _set_alignment(fp, lambda saved: saved.update({str(second): [1, 0, 9, 0, 1, 9]}))
    grid._show_labels(window, fp, "labels_x")
    assert _notice(window) is None
    window.field.defer_view = deferred
    try:
        for snum, notice in (
            (second, DIFFERENT.format(second)), (outside, None), (second, DIFFERENT.format(second)),
            (first, None),
        ):
            window.field.changeSection(snum)
            assert window.field.view_stale is deferred
            assert _notice(window) == notice
    finally:
        window.field.defer_view = False
        window.field.generateView()


def test_a_difference_of_rounding_shows_no_notice(window, tmp_path):
    grid._show_labels(window, _zarr(window, tmp_path), "labels_x")
    exported = window.field.section.tform.getList()
    shown = []
    for moved in (9e-7, 2e-6):
        window.field.section.tform = Transform([*exported[:2], exported[2] + moved, *exported[3:]])
        window.field.generateView()
        shown.append(_notice(window) is not None)
    assert shown == [False, True]


def test_a_redraw_compares_nothing_again(window, tmp_path, monkeypatch):
    grid._show_labels(window, _zarr(window, tmp_path), "labels_x")
    _change(window, _moved(window))
    assert _notice(window)
    calls = []
    real = ZarrLayer.alignmentNotice

    def counted(layer, section):
        calls.append(section.n)
        return real(layer, section)

    monkeypatch.setattr(ZarrLayer, "alignmentNotice", counted)
    window.field.generateView()
    window.field.generateView()
    assert len(calls) == 0
    _change(window, _moved(window))
    window.field.generateView()
    assert len(calls) == 1


@pytest.mark.parametrize("gone", ["no group", "removed"])
def test_the_notice_goes_with_the_overlay(window, tmp_path, gone):
    grid._show_labels(window, _zarr(window, tmp_path), "labels_x")
    _change(window, _moved(window))
    assert _notice(window)
    if gone == "no group":
        window.zarr_palette.cb.setCurrentText("")
    else:
        window.removeZarrLayer()
    assert _notice(window) is None


def test_the_notice_moves_no_other_widget_and_is_above_them(window, tmp_path):
    grid._show_labels(window, _zarr(window, tmp_path), "labels_x")
    palette = window.zarr_palette
    before = [w.pos() for w in (palette.lbl, palette.cb)]
    _change(window, _moved(window))
    assert [w.pos() for w in (palette.lbl, palette.cb)] == before
    assert _label(window) is not None
    assert _label(window).geometry().bottom() < palette.lbl.y()
