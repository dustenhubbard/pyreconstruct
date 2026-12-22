"""Label import and the overlay refuse a chunk grid zarr may not read as stored.

zarr 2 opens an array's .zarray as written. With a chunk list shorter than
the shape, or a chunk separator other than "." or "/", it misses stored
chunks. The import then made no traces, said nothing, marked the series
modified and saved the group as the Autoseg labels source, and importing from
the overlay said it worked. The overlay drew the group blank away from the
labels, and over them failed to draw at all, on every repaint; a chunk of 0
failed to draw too. Each import now checks the grid of every group first and
shows the reason before any section is written, and the overlay reads nothing
from such a group and says why. Grids zarr writes on purpose (a last chunk
past the end, chunks in folders, chunks never written) still import.
"""
import hashlib
import json
import os
import shutil
import sys

import numpy as np
import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.autoseg.conversions import ZarrRefused
from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.datatypes.trace import Trace

#: the two damaged descriptors, as (.zarray entry, value, what the notice says)
DAMAGED = {
    "chunk list shorter than the shape": (
        "chunks", [1, 50], "its chunks are (1, 50) for a shape of (1, 100, 100)",
    ),
    "chunk separator x": (
        "dimension_separator", "x", "its chunk separator is 'x'",
    ),
    "a chunk of 0": (
        "chunks", [1, 0, 50], "its chunks are (1, 0, 50) for a shape of (1, 100, 100)",
    ),
}

#: grids zarr writes on purpose, as (chunks, separator, where label 7 sits)
VALID = {
    "chunks that fit": ((1, 50, 50), ".", (20, 40)),
    "a last chunk past the end": ((1, 64, 64), ".", (56, 76)),
    "one chunk longer than the array": ((1, 128, 128), ".", (20, 40)),
    "chunks in folders": ((1, 50, 50), "/", (20, 40)),
    "chunks in folders, a last chunk past the end": ((1, 64, 64), "/", (56, 76)),
}

#: the label is a 20-pixel square; its outline runs through the centers of
#: its edge pixels, so it encloses 19 by 19 label pixels
AREA = 19 * 19


class _InlinePool:
    """ThreadPoolProgBar, run in this thread; False if a worker raised."""

    def __init__(self):
        self.jobs = []

    def createWorker(self, fn, *args, **kwargs):
        self.jobs.append((fn, args))

    def startAll(self, *args, **kwargs):
        ok = True
        for fn, args in self.jobs:
            try:
                fn(*args)
            except Exception:
                ok = False
        return ok


@pytest.fixture
def imports(monkeypatch):
    """Run label import inline, and record each section it starts."""
    started = []
    real = conversions.importSection

    def record(data_zg, group, snum, *args, **kwargs):
        started.append((group, snum))
        return real(data_zg, group, snum, *args, **kwargs)

    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    monkeypatch.setattr(conversions, "importSection", record)
    return started


def _zarr(tmp_path, snum, group="labels_x", chunks=(1, 50, 50), separator=".",
          at=(20, 40), name="labels.zarr"):
    """A zarr with label 7 as a square at rows and columns at[0]:at[1], on snum.

    With chunks of 50 the square is in one chunk and the other three are
    never written, as in a sparse array.
    """
    fp = tmp_path / name
    zg = zarr.open_group(str(fp), mode="a")
    if "raw" not in zg:
        raw = zg.create_dataset("raw", shape=(1, 100, 100), dtype=np.uint8)
        raw.attrs.update({
            "voxel_size": [50, 4, 4], "offset": [0, 0, 0],
            "true_mag": 0.004, "window": [0, 0, 0.4, 0.4], "sections": [snum],
            "alignment": {str(snum): Transform.identity().getList()},
        })
    labels = zg.create_dataset(
        group, shape=(1, 100, 100), chunks=chunks, dtype=np.uint64,
        dimension_separator=separator,
    )
    labels[0, at[0]:at[1], at[0]:at[1]] = 7
    labels.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})
    return str(fp)


def _damage(fp, group, case):
    """Write one damaged .zarray entry; the stored chunks stay as they are."""
    entry, value, _ = DAMAGED[case]
    path = os.path.join(fp, group, ".zarray")
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    meta[entry] = value
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f)


def _problem(case, group="labels_x"):
    return f"The label group {group} in this zarr cannot be read: {DAMAGED[case][2]}."


def _chunk_files(fp, group):
    """The stored chunk files of a group, as paths under its folder."""
    root = os.path.join(fp, group)
    return sorted(
        os.path.relpath(os.path.join(d, n), root)
        for d, _, names in os.walk(root) for n in names if not n.startswith(".")
    )


def _area(section, name="autoseg_7"):
    """The area of the traces named name on a section, in label pixels."""
    from shapely.geometry import Polygon

    traces = [t for t in section.tracesAsList() if t.name == name]
    # the label grid is 4 nm, so a field unit (1 um) is 250 label pixels
    return round(sum(Polygon(t.points).area for t in traces) * 250 ** 2)


# --------------------------------------------------------------------------
# the import
# --------------------------------------------------------------------------

@pytest.mark.parametrize("case", DAMAGED)
def test_a_damaged_grid_is_refused_before_any_section_starts(
    tmp_path, real_series, imports, case
):
    snum = sorted(real_series.sections)[1]
    fp = _zarr(tmp_path, snum)
    stored = _chunk_files(fp, "labels_x")
    _damage(fp, "labels_x", case)

    with pytest.raises(ZarrRefused) as refused:
        conversions.labelsToObjects(real_series, fp, "labels_x")

    assert str(refused.value) == _problem(case)
    assert imports == []
    assert "autoseg_7" not in real_series.loadSection(snum).contours
    # read only: the chunk the label is in is still there
    assert _chunk_files(fp, "labels_x") == stored == ["0.0.0"]


@pytest.mark.parametrize("case", VALID)
def test_grids_zarr_writes_still_import(tmp_path, real_series, imports, case):
    chunks, separator, at = VALID[case]
    snum = sorted(real_series.sections)[1]
    fp = _zarr(tmp_path, snum, chunks=chunks, separator=separator, at=at)
    stored = _chunk_files(fp, "labels_x")

    assert conversions.labelsToObjects(real_series, fp, "labels_x") is True

    assert imports == [("labels_x", snum)]
    assert _area(real_series.loadSection(snum)) == AREA
    assert _chunk_files(fp, "labels_x") == stored
    if separator == "/":
        assert all(os.sep in name for name in stored)


def test_a_sparse_array_with_no_chunk_written_imports_nothing_and_is_not_refused(
    tmp_path, real_series, imports
):
    snum = sorted(real_series.sections)[1]
    fp = _zarr(tmp_path, snum)
    os.remove(os.path.join(fp, "labels_x", "0.0.0"))
    assert _chunk_files(fp, "labels_x") == []

    assert conversions.labelsToObjects(real_series, fp, "labels_x") is True
    assert imports == [("labels_x", snum)]
    assert "autoseg_7" not in real_series.loadSection(snum).contours


@pytest.mark.parametrize("case", [*VALID, "no chunk written"])
def test_the_menus_check_passes_grids_zarr_writes(tmp_path, case):
    chunks, separator, at = VALID.get(case, VALID["chunks that fit"])
    fp = _zarr(tmp_path, 0, chunks=chunks, separator=separator, at=at)
    if case == "no chunk written":
        os.remove(os.path.join(fp, "labels_x", "0.0.0"))

    assert conversions.label_import_problem(fp, "labels_x") is None


def test_the_check_reads_the_group_asked_for(tmp_path):
    fp = _zarr(tmp_path, 0)
    _zarr(tmp_path, 0, group="labels_y")
    _damage(fp, "labels_y", "chunk separator x")

    assert conversions.label_import_problem(fp, "labels_x") is None
    assert conversions.label_import_problem(fp, "labels_y") == _problem(
        "chunk separator x", "labels_y"
    )


def test_what_the_check_cannot_open_is_left_to_the_import(tmp_path):
    fp = _zarr(tmp_path, 0)

    assert conversions.label_import_problem(fp, "not_here") is None
    assert conversions.label_import_problem(str(tmp_path / "missing.zarr"), "labels_x") is None


@pytest.mark.parametrize("case", DAMAGED)
def test_a_new_series_is_refused_before_its_images_are_written(
    tmp_path, monkeypatch, case
):
    fp = _zarr(tmp_path, 0)
    _damage(fp, "labels_x", case)
    made, real_open = [], zarr.open
    monkeypatch.setattr(
        zarr, "open",
        lambda path, mode="a", *a, **k: made.append((str(path), mode))
        or real_open(path, mode, *a, **k),
    )

    with pytest.raises(ZarrRefused) as refused:
        conversions.zarrToNewSeries(fp, ["labels_x"], "fresh")

    assert str(refused.value) == _problem(case)
    assert sorted(os.listdir(tmp_path)) == ["labels.zarr"]
    # only the source was opened, read only: no images zarr was started
    assert made == [(fp, "r")]


# --------------------------------------------------------------------------
# the menus, in a real window
# --------------------------------------------------------------------------

NAME = "drawn_before_import"


@pytest.fixture
def window(main_window, imports):
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    main_window.series.setProgressReporter(NullProgressReporter)
    yield main_window
    main_window.series.setProgressReporter(None)


def _draw(window):
    """Draw a hand-drawn trace on the current section, as a user does."""
    series, field = window.series, window.field
    wx, wy, ww, wh = series.window
    side = min(ww, wh) * 0.1
    x0, y0 = wx + ww * 0.4, wy + wh * 0.4
    field.setTracingTrace(Trace(NAME, (0, 255, 0), True))
    field.newTrace(
        [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side)],
        field.tracing_trace, points_as_pix=False, reduce_points=False,
    )
    return field.section.n


def _names(section):
    return sorted(t.name for t in section.tracesAsList())


def _section_files(series):
    """sha256 of each section file, as written on disk."""
    digests = {}
    for snum, name in series.sections.items():
        with open(os.path.join(series.hidden_dir, name), "rb") as f:
            digests[snum] = hashlib.sha256(f.read()).hexdigest()
    return digests


def _state(window):
    """Everything a refused import must leave as it was."""
    field = window.field
    return {
        "traces": _names(field.section),
        "files": _section_files(window.series),
        "modified": window.series.modified,
        "source": window.series.autosegLabelsSource(),
        "undo": field.series_states.canUndo(),
        "title": window.windowTitle(),
    }


def _menu_import(window, dialogs, fp, groups):
    dialogs.file_responses.append(fp)
    dialogs.responses.append(([list(groups)], True))
    window.importFromZarrLabels()


def _reopened(window, tmp_path, snum):
    """Save, close, then read a copy of the .jser opened on its own.

    The copy is made after the close: with the local store on, Save writes the
    store alone and closing the series writes the .jser from it."""
    from PyReconstruct.modules.datatypes.series import Series

    assert window.saveToJser() != "cancel"
    assert window.series.modified is False
    assert window.saveToJser(notify=True, close=True) != "cancel"
    copy = tmp_path / "reopened" / "series.jser"
    copy.parent.mkdir()
    shutil.copyfile(window.series.jser_fp, copy)
    reopened = Series.openJser(str(copy))
    try:
        return _names(reopened.loadSection(snum)), reopened.autosegLabelsSource()
    finally:
        reopened.close()


@pytest.mark.gui
@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "already modified"])
@pytest.mark.parametrize("case", DAMAGED)
def test_the_menu_import_refuses_before_any_section_changes(
    window, main_window_dialogs, imports, tmp_path, case, dirty
):
    snum = _draw(window)
    window.saveAllData()
    if not dirty:
        window.saveToJser()
    assert window.series.modified is dirty
    fp = _zarr(tmp_path, snum)
    _zarr(tmp_path, snum, group="labels_good")
    _damage(fp, "labels_x", case)
    before = _state(window)

    # one good group picked before the damaged one: neither is imported
    _menu_import(window, main_window_dialogs, fp, ["labels_good", "labels_x"])

    assert main_window_dialogs.notices == [_problem(case)]
    assert imports == []
    assert _state(window) == before
    assert NAME in before["traces"]


@pytest.mark.gui
def test_after_a_refusal_undo_and_a_good_import_work_and_are_saved(
    window, main_window_dialogs, imports, tmp_path
):
    snum = _draw(window)
    window.saveToJser()
    fp = _zarr(tmp_path, snum)
    _damage(fp, "labels_x", "chunk list shorter than the shape")
    good = _zarr(tmp_path, snum, name="good.zarr")

    _menu_import(window, main_window_dialogs, fp, ["labels_x"])
    assert main_window_dialogs.notices == [_problem("chunk list shorter than the shape")]

    # the drawing is still the last thing Undo takes back
    window.field.undoState()
    assert NAME not in _names(window.field.section)
    window.field.undoState(redo=True)
    assert NAME in _names(window.field.section)

    main_window_dialogs.notices.clear()
    _menu_import(window, main_window_dialogs, good, ["labels_x"])

    assert main_window_dialogs.notices == []
    assert imports == [("labels_x", snum)]
    assert window.series.modified is True
    assert window.series.autosegLabelsSource() == (os.path.abspath(good), "labels_x")
    assert _area(window.field.section) == AREA
    traces, source = _reopened(window, tmp_path, snum)
    assert NAME in traces and "autoseg_7" in traces
    assert source == (os.path.abspath(good), "labels_x")


@pytest.fixture
def slot_errors(monkeypatch):
    """What a slot raised, recorded instead of the app's error report."""
    seen = []
    monkeypatch.setattr(
        sys, "excepthook", lambda kind, value, tb: seen.append(kind.__name__)
    )
    return seen


def _show_labels(window, fp, group):
    """Open the overlay over the labels and pick group in its group box.

    The fixture view lies away from the labels, where the overlay reads
    nothing, so the field is first moved over them.
    """
    window.series.window = [0, 0, 0.4, 0.4]  # the labels' raw window
    window.field.generateView()
    if getattr(window, "zarr_palette", None) is None or window.series.zarr_overlay_fp != fp:
        window.setZarrLayer(fp)
    window.zarr_palette.cb.setCurrentText(group)  # fires the box's own signal
    return window.field.zarr_layer


def _square_pixel(window, layer):
    """The screen pixel over the middle of the label square."""
    field = window.field
    wxmin, wymin, sx, sy = layer._screenGrid(field.pixmap_dim, window.series.window)
    return int((30.5 - wxmin) * sx), int((30.5 - wymin) * sy)


@pytest.mark.gui
@pytest.mark.parametrize("case", DAMAGED)
def test_a_damaged_overlay_in_view_draws_nothing_says_why_and_imports_nothing(
    window, main_window_dialogs, imports, slot_errors, tmp_path, case
):
    snum = _draw(window)
    window.saveToJser()
    fp = _zarr(tmp_path, snum, group="seg_good")
    _zarr(tmp_path, snum, group="seg_bad")
    _damage(fp, "seg_bad", case)

    # a good group first, drawn over the labels
    good = _show_labels(window, fp, "seg_good")
    pixel = _square_pixel(window, good)
    assert good.getID(*pixel) == 7
    assert good.getPresentIds() == [7]
    assert main_window_dialogs.notices == []

    # then the damaged one: it reads nothing, on this paint or the next
    bad = _show_labels(window, fp, "seg_bad")
    assert slot_errors == []
    assert main_window_dialogs.notices == [_problem(case, "seg_bad")]
    assert window.series.zarr_overlay_group == "seg_bad"
    assert bad.zarr is None
    window.field.generateView()
    assert bad.generateZarrLayer(window.field.section, window.field.pixmap_dim, window.series.window) is None
    assert bad.getID(*pixel) is None
    assert bad.getPresentIds() == []

    # both imports from the overlay refuse it, and neither takes seg_good
    before = _state(window)
    main_window_dialogs.notices.clear()
    window.zarr_palette.bttn.click()  # Import Contours
    window.importLabels(all=False)  # Import labels, on the selected IDs
    assert main_window_dialogs.notices == [_problem(case, "seg_bad")] * 2
    assert imports == []
    assert _state(window) == before
    assert slot_errors == []

    # the good group again draws and imports its labels
    main_window_dialogs.notices.clear()
    good = _show_labels(window, fp, "seg_good")
    assert good.getID(*pixel) == 7
    window.zarr_palette.bttn.click()
    assert main_window_dialogs.notices == ["Labels imported successfully."]
    assert imports == [("seg_good", snum)]
    assert _area(window.field.section) == AREA
    assert slot_errors == []


@pytest.mark.gui
def test_an_image_overlay_is_not_checked_as_labels(
    window, main_window_dialogs, slot_errors, tmp_path
):
    snum = window.series.current_section
    fp = _zarr(tmp_path, snum)
    zg = zarr.open_group(fp, mode="a")
    for name in ("image", "image_short"):
        zg.create_dataset(
            name, shape=(3, 1, 100, 100), chunks=(3, 1, 50, 50), dtype=np.uint8,
        )[:] = 200
    meta = os.path.join(fp, "image_short", ".zarray")
    with open(meta, encoding="utf-8") as f:
        short = json.load(f)
    short["chunks"] = [3, 1, 50]
    with open(meta, "w", encoding="utf-8") as f:
        json.dump(short, f)

    # an image grid the label check would refuse is not refused, here in
    # the fixture view, away from the image
    window.setZarrLayer(fp)
    window.zarr_palette.cb.setCurrentText("image_short")
    layer = window.field.zarr_layer
    assert not layer.is_labels and layer.problem is None
    assert layer.zarr is not None
    window.zarr_palette.cb.setCurrentText("")  # no group, before the view moves

    # and an image in view draws as before
    layer = _show_labels(window, fp, "image")
    assert not layer.is_labels and layer.problem is None
    assert layer.generateZarrLayer(
        window.field.section, window.field.pixmap_dim, window.series.window
    ) is not None
    assert main_window_dialogs.notices == []
    assert slot_errors == []
    window.removeZarrLayer()


@pytest.mark.gui
def test_a_good_overlay_shows_its_labels_and_imports_them(
    window, main_window_dialogs, imports, tmp_path
):
    snum = _draw(window)
    fp = _zarr(tmp_path, snum, chunks=(1, 64, 64), at=(56, 76))

    window.setZarrLayer(fp)
    window.zarr_palette.cb.setCurrentText("labels_x")
    layer = window.field.zarr_layer
    assert main_window_dialogs.notices == []
    # the whole square, across the chunk boundary at 64
    assert np.count_nonzero(np.asarray(layer.zarr[layer.placement.slice_index(snum)])) == 400
    window.importLabels(all=True)

    assert main_window_dialogs.notices == ["Labels imported successfully."]
    assert imports == [("labels_x", snum)]
    assert NAME in _names(window.field.section)
    assert _area(window.field.section) == AREA


@pytest.mark.gui
@pytest.mark.skipif(sys.platform == "win32", reason="< cannot be in a folder name")
@pytest.mark.parametrize("new_series", [False, True])
def test_a_group_name_with_markup_is_shown_as_written(
    window, main_window_dialogs, imports, tmp_path, new_series
):
    from PySide6.QtGui import QTextDocument

    group = "labels<b>5 & 6"
    snum = window.series.current_section
    fp = _zarr(tmp_path, snum, group=group)
    _damage(fp, group, "chunk separator x")

    if new_series:
        main_window_dialogs.file_responses.append(fp)
        main_window_dialogs.responses.append((["imported", [group]], True))
        window.newFromNgZarr()
    else:
        _menu_import(window, main_window_dialogs, fp, [group])

    [notice] = main_window_dialogs.notices
    assert notice.startswith('<p style="white-space: pre-wrap">')
    shown = QTextDocument()
    shown.setHtml(notice)
    assert shown.toPlainText() == _problem("chunk separator x", group)
    assert imports == []
