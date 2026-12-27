"""The Section list's Autoseg labels column (#1275).

The column reads the zarr and labels group the series remembers: the last
Series > Import series data > From neuroglancer zarr labels, or the one picked with
List > Set autoseg labels. Each section reads "Not in volume", "No labels",
"Labeled" or "Unreadable", placed on its slice the way the import places it.
The scan reads only stored chunks (an unwritten one with fill 0 is empty),
reads each chunk at most once for every slice it covers, and stops at the
first label. It runs on a worker thread: cells read "Checking..." until their
answer arrives, a finished scan is kept per source, and a scan for a source no
longer set, or a closed series, changes no cell.
"""
import contextlib
import itertools
import json
import threading
import tracemalloc
from pathlib import Path
from types import SimpleNamespace

import pytest
import zarr

from PyReconstruct.modules.backend.autoseg import label_presence
from PyReconstruct.modules.backend.autoseg.label_presence import (
    LABELED,
    NO_LABELS,
    NOT_IN_VOLUME,
    UNREADABLE,
    SeriesThickness,
    chunk_stored,
    label_groups,
    row_chunks,
    scan_label_slices,
    scan_source,
    stored_chunks,
)
from PyReconstruct.modules.backend.autoseg.placement import LabelPlacement


def _placement(sections, z_offset=0):
    return LabelPlacement(1, 0, 0, 0, 0, 8, tuple(sections), z_offset)


@pytest.fixture
def reads(monkeypatch):
    """Every chunk decoded, by coords, in order."""
    seen = []
    original = zarr.core.Array.get_block_selection

    def counting(self, selection, *args, **kwargs):
        seen.append(tuple(selection))
        return original(self, selection, *args, **kwargs)

    monkeypatch.setattr(zarr.core.Array, "get_block_selection", counting)
    return seen


def _labels(tmp_path, shape=(4, 8, 8), chunks=(1, 4, 4), **kwargs):
    """A labels array in a folder, nothing written yet."""
    group = zarr.open_group(str(tmp_path / "seg.zarr"), mode="w")
    return group.create_dataset(
        "labels", shape=shape, chunks=chunks, dtype="u4", **kwargs
    )


# --------------------------------------------------------------------------
# the scan
# --------------------------------------------------------------------------

def test_each_kind_of_slice_gets_its_own_state(tmp_path, reads):
    labels = _labels(tmp_path)
    labels[1] = 0  # stored, every chunk all zero
    labels[2, 6, 6] = 7  # one label, in the last chunk
    # slice 0 and 3 never written

    states = scan_label_slices(labels, _placement(range(4)))

    assert states == {0: NO_LABELS, 1: NO_LABELS, 2: LABELED, 3: NO_LABELS}
    # only the stored chunks were read: slice 1's four and slice 2's one
    assert sorted(reads) == [(1, 0, 0), (1, 0, 1), (1, 1, 0), (1, 1, 1), (2, 1, 1)]


def test_an_unwritten_slice_is_never_read(tmp_path, reads):
    labels = _labels(tmp_path)
    labels[0, 0, 0] = 1

    states = scan_label_slices(labels, _placement(range(4)))

    assert states[1] == states[2] == states[3] == NO_LABELS
    assert {coords[0] for coords in reads} == {0}


def test_the_scan_stops_at_the_first_label(tmp_path, reads):
    labels = _labels(tmp_path)
    labels[0] = 3  # every chunk labeled

    assert scan_label_slices(labels, _placement([0]))[0] == LABELED
    assert len(reads) == 1


def test_a_chunk_is_read_once_for_every_slice_it_covers(tmp_path, reads):
    labels = _labels(tmp_path, chunks=(4, 4, 4))
    labels[:] = 0
    labels[3, 7, 7] = 9

    states = scan_label_slices(labels, _placement(range(4)))

    assert states == {0: NO_LABELS, 1: NO_LABELS, 2: NO_LABELS, 3: LABELED}
    assert len(reads) == len(set(reads)) == 4


def test_gaps_and_offsets_place_each_section_on_its_slice(tmp_path):
    labels = _labels(tmp_path)
    labels[0, 1, 1] = 5  # slice 0, which raw's second slice shows

    # raw's slices are sections 2, 3, 5, 6, 9, 10; the labels start one raw
    # slice in, so section 2 has no slice and section 10 is past the end
    placement = _placement([2, 3, 5, 6, 9, 10], z_offset=1)
    states = scan_label_slices(labels, placement)

    assert states == {
        2: NOT_IN_VOLUME, 3: LABELED, 5: NO_LABELS, 6: NO_LABELS,
        9: NO_LABELS, 10: NOT_IN_VOLUME,
    }


def test_a_chunk_that_cannot_be_read_makes_its_slice_unreadable(tmp_path):
    labels = _labels(tmp_path)
    labels[1] = 0
    labels[2, 0, 0] = 4
    # the bytes of one of slice 1's chunks no longer decode
    Path(tmp_path / "seg.zarr" / "labels" / "1.0.1").write_bytes(b"not a chunk")

    states = scan_label_slices(labels, _placement(range(4)))

    assert states == {0: NO_LABELS, 1: UNREADABLE, 2: LABELED, 3: NO_LABELS}


def test_a_channel_first_array_scans_like_its_one_channel(tmp_path, reads):
    group = zarr.open_group(str(tmp_path / "seg.zarr"), mode="w")
    flat = group.create_dataset("flat", shape=(4, 8, 8), chunks=(2, 4, 4), dtype="u4")
    channel = group.create_dataset(
        "channel", shape=(1, 4, 8, 8), chunks=(1, 2, 4, 4), dtype="u4"
    )
    flat[1, 5, 2] = 8
    flat[2:] = 0
    channel[0, 1, 5, 2] = 8
    channel[0, 2:] = 0

    placement = _placement(range(4))
    states = scan_label_slices(channel, placement)
    assert states == scan_label_slices(flat, placement)
    assert states == {0: NO_LABELS, 1: LABELED, 2: NO_LABELS, 3: NO_LABELS}
    channel_reads = [coords for coords in reads if len(coords) == 4]
    # each block decoded once for both slices it holds, never once per slice
    assert sorted(channel_reads) == [(0, 0, 1, 0)] + [
        (0, 1, y, x) for y in (0, 1) for x in (0, 1)
    ]


def test_presence_comes_from_one_listing_or_the_chunk_key(tmp_path):
    labels = _labels(tmp_path)
    labels[1, 0:4, 4:8] = 2

    assert stored_chunks(labels) == {(1, 0, 1)}
    assert chunk_stored(labels, (1, 0, 1))
    assert not chunk_stored(labels, (1, 0, 0))

    # a "/" separator nests chunks in folders: no flat listing, the key decides
    nested = zarr.open_group(str(tmp_path / "nested.zarr"), mode="w").create_dataset(
        "labels", shape=(4, 8, 8), chunks=(1, 4, 4), dtype="u4",
        dimension_separator="/",
    )
    nested[1, 0:4, 4:8] = 2
    assert stored_chunks(nested) is None
    assert chunk_stored(nested, (1, 0, 1))
    assert not chunk_stored(nested, (2, 0, 1))
    placement = _placement(range(4))
    assert scan_label_slices(nested, placement) == scan_label_slices(labels, placement)


def test_states_are_reported_as_each_run_of_slices_is_done(tmp_path):
    labels = _labels(tmp_path)
    labels[3, 0, 0] = 1
    found = []

    states = scan_label_slices(
        labels, _placement([7, 0, 1, 2, 3], z_offset=1), report=found.append
    )

    assert found[0] == {7: NOT_IN_VOLUME}
    assert found[1:] == [{0: NO_LABELS}, {1: NO_LABELS}, {2: NO_LABELS}, {3: LABELED}]
    assert states == {k: v for f in found for k, v in f.items()}


def test_a_canceled_scan_reads_nothing_more(tmp_path, reads):
    labels = _labels(tmp_path)
    labels[:] = 0
    canceled = threading.Event()
    canceled.set()

    assert scan_label_slices(labels, _placement(range(4)), canceled=canceled) == {}
    assert reads == []


class _CancelAfter:
    """A canceled flag that sets itself after `checks` looks."""

    def __init__(self, checks):
        self.left = checks

    def is_set(self):
        self.left -= 1
        return self.left < 0


def _declare_shape(array, shape):
    """Rewrite the array's .zarray to declare `shape`, and reopen it."""
    meta = Path(array.store.path) / array.path / ".zarray"
    data = json.loads(meta.read_text())
    data["shape"] = list(shape)
    meta.write_text(json.dumps(data))
    return zarr.open(str(Path(array.store.path) / array.path), mode="r")


def test_row_chunks_walks_a_row_in_c_order():
    counts = [3, 2, 4]
    for zc in range(3):
        assert list(row_chunks(counts, 0, zc)) == [
            (zc, y, x) for y, x in itertools.product(range(2), range(4))
        ]
    assert list(row_chunks([1, 2, 1, 3], 1, 1)) == [
        (0, 1, 0, x) for x in range(3)
    ]
    assert list(row_chunks([2, 0, 3], 0, 1)) == []


def test_a_wide_grid_is_not_copied_before_the_first_chunk(tmp_path):
    # 200,000 chunks across, nested folders: no listing, a lookup per chunk
    labels = _labels(
        tmp_path, shape=(2, 4, 800_000), chunks=(1, 4, 4),
        dimension_separator="/",
    )
    looked = []
    original = chunk_stored

    def counting(array, coords):
        looked.append(coords)
        return original(array, coords)

    canceled = _CancelAfter(5)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(label_presence, "chunk_stored", counting)
        tracemalloc.start()
        try:
            states = scan_label_slices(labels, _placement(range(2)), canceled=canceled)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

    assert states == {}
    assert len(looked) <= 5
    # copying the row's 200,000 x indexes into a tuple takes megabytes
    assert peak < 1_000_000


def test_a_grid_too_wide_to_walk_is_scanned_from_its_stored_chunks(tmp_path, reads, monkeypatch):
    labels = _labels(tmp_path, shape=(3, 8, 8), chunks=(1, 4, 4))
    labels[0] = 0  # stored, all zero
    labels[1, 6, 6] = 5  # chunk (1, 1, 1)
    labels[2, 0, 0] = 7  # chunk (2, 0, 0), moved to the far end below
    folder = Path(tmp_path / "seg.zarr" / "labels")
    # the last chunk across: one pixel of it is inside the array
    far = 10**20 // 4 - 1
    (folder / "2.0.0").rename(folder / f"2.0.{far}")
    # a name past the grid is no chunk of the array, and is never read
    (folder / "0.0.99999999999999999999999").write_bytes(b"outside the grid")
    wide = _declare_shape(labels, (3, 8, 10**20 - 3))

    def no_walk(*args):
        raise AssertionError("walked the grid")

    monkeypatch.setattr(label_presence, "row_chunks", no_walk)
    states = scan_label_slices(wide, _placement(range(3)))

    assert states == {0: NO_LABELS, 1: LABELED, 2: LABELED}
    assert reads == [(0, 0, 0), (0, 0, 1), (0, 1, 0), (0, 1, 1), (1, 1, 1), (2, 0, far)]


def test_a_scan_canceled_between_runs_stops_there(tmp_path, reads):
    labels = _labels(tmp_path)
    labels[0, 0, 0] = 1
    labels[2, 0, 0] = 1  # slice 1 and 3 never written
    canceled = threading.Event()
    found = []

    def report(done):
        found.append(done)
        if 0 in done:
            canceled.set()

    states = scan_label_slices(
        labels, _placement([9, 0, 1, 2, 3], z_offset=1),
        report=report, canceled=canceled,
    )

    # the runs after the cancel are neither read nor reported
    assert found == [{9: NOT_IN_VOLUME}, {0: LABELED}]
    assert states == {9: NOT_IN_VOLUME, 0: LABELED}
    assert reads == [(0, 0, 0)]


def test_an_already_canceled_scan_lists_nothing(tmp_path, monkeypatch):
    labels = _labels(tmp_path)
    labels[:] = 0
    listed = []
    monkeypatch.setattr(
        label_presence, "stored_chunks", lambda array: listed.append(array)
    )
    canceled = threading.Event()
    canceled.set()

    assert scan_label_slices(
        labels, _placement([9, 0], z_offset=1), canceled=canceled
    ) == {9: NOT_IN_VOLUME}
    assert listed == []


@pytest.mark.parametrize("separator", [".", "/"])
@pytest.mark.parametrize("fill", [0, 5])
@pytest.mark.parametrize("channel", [False, True])
def test_sparse_and_partial_chunks_scan_alike_either_way(
    tmp_path, reads, separator, fill, channel
):
    # 5 x 10 x 9 in 2 x 4 x 4 chunks: the last chunk on every axis is partial
    shape, chunks = (5, 10, 9), (2, 4, 4)
    if channel:
        shape, chunks = (1, *shape), (1, *chunks)
    labels = _labels(
        tmp_path, shape=shape, chunks=chunks, fill_value=fill,
        dimension_separator=separator,
    )
    at = (0,) if channel else ()
    labels[at + (1,)] = 0  # slice 1 stored all zero
    labels[at + (2, 9, 8)] = 3  # the corner of the last, partial chunks
    # one stored chunk on the last slice, all zero: with a fill above 0 the
    # slice is still labeled by the chunks never written
    labels[at + (4, slice(0, 4), slice(0, 4))] = 0
    data = labels[:]
    plane = data[0] if channel else data
    want = {
        z: LABELED if plane[z].any() else NO_LABELS for z in range(shape[-3])
    }

    states = scan_label_slices(labels, _placement(range(shape[-3])))

    assert states == want
    assert reads == sorted(reads)  # C order, as the grid lies
    assert len(reads) == len(set(reads))
    if not fill:  # an unwritten chunk is empty and never read
        assert reads and all(chunk_stored(labels, c) for c in reads)
    if fill:
        # an unwritten chunk holds the fill, a label; slice 1 is stored zeros
        assert want == {0: LABELED, 1: NO_LABELS, 2: LABELED, 3: LABELED, 4: LABELED}
    else:
        assert want == {0: NO_LABELS, 1: NO_LABELS, 2: LABELED, 3: NO_LABELS, 4: NO_LABELS}




# --------------------------------------------------------------------------
# the labels source: a zarr with raw and labels, placed as the import does
# --------------------------------------------------------------------------

def _source(tmp_path, sections, name="seg", labels_dtype="u4", z_offset_nm=0):
    """A zarr folder with raw over `sections` and a labels group "labels".

    Label slice 0 has a label, slice 1 is stored all zero, slice 2 is
    unwritten. Returns the folder.
    """
    fp = str(tmp_path / f"{name}.zarr")
    group = zarr.open_group(fp, mode="w")
    raw = group.create_dataset("raw", shape=(len(sections), 8, 8), dtype="u1")
    raw.attrs.update(
        resolution=[50, 2, 2], window=[0, 0, 0.016, 0.016],
        sections=list(sections), true_mag=0.002,
    )
    arr = group.create_dataset(
        "labels", shape=(3, 8, 8), chunks=(1, 4, 4), dtype=labels_dtype
    )
    arr[0, 2, 2] = 6
    arr[1] = 0
    arr.attrs.update(resolution=[50, 2, 2], offset=[z_offset_nm, 0, 0])
    return fp


def test_the_source_is_placed_the_way_the_import_places_it(tmp_path):
    from PyReconstruct.modules.backend.autoseg.conversions import (
        get_zarr_array,
        import_placement,
    )

    # raw holds sections 4, 5, 7, 8; the labels start one raw slice in
    fp = _source(tmp_path, [4, 5, 7, 8], z_offset_nm=50)
    found = []
    states, readable = scan_source(fp, "labels", report=found.append)

    assert readable
    assert states == {4: NOT_IN_VOLUME, 5: LABELED, 7: NO_LABELS, 8: NO_LABELS}
    assert {k: v for f in found for k, v in f.items()} == states
    group = zarr.open(fp, mode="r")
    placement = import_placement(
        get_zarr_array(group, "labels"), get_zarr_array(group, "raw")
    )
    assert [placement.slice_index(s) for s in (4, 5, 7, 8)] == [None, 0, 1, 2]


@pytest.mark.parametrize("case", ["no folder", "no group", "no raw", "float"])
def test_a_source_that_cannot_be_opened_is_unreadable(tmp_path, case):
    fp = _source(tmp_path, [0, 1, 2], labels_dtype="f4" if case == "float" else "u4")
    group = "labels"
    if case == "no folder":
        fp = str(tmp_path / "gone.zarr")
    elif case == "no group":
        group = "labels_other"
    elif case == "no raw":
        del zarr.open_group(fp, mode="a")["raw"]

    assert scan_source(fp, group) == ({}, False)


def test_the_groups_offered_are_all_but_raw(tmp_path):
    fp = _source(tmp_path, [0, 1, 2])
    zarr.open_group(fp, mode="a").create_dataset("a_labels", shape=(1,), dtype="u1")
    assert label_groups(fp) == ["a_labels", "labels"]


def test_the_scan_gets_section_thickness_not_the_series(real_series):
    copy = SeriesThickness(real_series)
    snum = sorted(real_series.sections)[0]
    assert snum in copy.sections
    assert copy.data["sections"][snum]["thickness"] == (
        real_series.data["sections"][snum]["thickness"]
    )


# --------------------------------------------------------------------------
# the series remembers the source
# --------------------------------------------------------------------------

def test_the_source_survives_a_save_and_reopen(qapp, real_series, series_jser):
    from PyReconstruct.modules.datatypes import Series

    assert real_series.autosegLabelsSource() is None
    real_series.options["autoseg"] = {"zarr_current": "/old/job.zarr"}
    real_series.setAutosegLabelsSource("/data/seg.zarr", "labels_a")
    assert real_series.modified
    real_series.saveJser()

    reopened = Series.openJser(str(series_jser))
    try:
        assert reopened.autosegLabelsSource() == ("/data/seg.zarr", "labels_a")
        # what the old autoseg feature left there stays
        assert reopened.options["autoseg"]["zarr_current"] == "/old/job.zarr"
    finally:
        reopened.close()


@pytest.mark.parametrize("stored", [
    "not a dict",
    {"labels_source": "x"},
    {"labels_source": {"zarr": "/a.zarr"}},
    {"labels_source": {"zarr": "", "group": "labels"}},
    {"labels_source": {"zarr": 3, "group": "labels"}},
])
def test_a_damaged_source_reads_as_none(real_series, stored):
    real_series.options["autoseg"] = stored
    assert real_series.autosegLabelsSource() is None


# --------------------------------------------------------------------------
# File > Import > From neuroglancer zarr labels records the source
# --------------------------------------------------------------------------

def _import(monkeypatch, series, fp, picked, results):
    """Run MainWindow.importFromZarrLabels on a stand-in window.

    `results` maps a group to what labelsToObjects returns for it.
    """
    from PyReconstruct.modules.gui.main import main_window as mw

    events = []
    monkeypatch.setattr(mw.FileDialog, "get", staticmethod(lambda *a, **k: fp))
    monkeypatch.setattr(mw.QuickDialog, "get", staticmethod(lambda *a, **k: ([picked], True)))
    monkeypatch.setattr(
        mw, "labelsToObjects",
        lambda series, zarr_fp, group: events.append(("import", group)) or results[group],
    )
    labels = SimpleNamespace(
        sourceChanged=lambda reread=False: events.append(("column", reread))
    )
    window = SimpleNamespace(
        series=series,
        seriesTransition=contextlib.nullcontext,
        saveAllData=lambda: None,
        seriesModified=lambda modified=True: events.append(("modified", modified)),
        field=SimpleNamespace(
            refuseWhileRoiBox=lambda: False,
            reload=lambda: None,
            series_states={},
            table_manager=SimpleNamespace(autoseg_labels=labels),
        ),
    )
    mw.MainWindow.importFromZarrLabels(window)
    return events


def test_an_import_remembers_the_first_group_it_imported(tmp_path, monkeypatch, real_series):
    fp = _source(tmp_path, [0, 1, 2])
    group = zarr.open_group(fp, mode="a")
    for name in ("labels_b", "labels_c"):
        group.create_dataset(name, shape=(1,), dtype="u4")

    events = _import(
        monkeypatch, real_series, fp, ["labels_b", "labels", "labels_c"],
        {"labels_b": None, "labels": True, "labels_c": True},
    )

    # labels_b was not imported (None), so labels is the first that was
    assert real_series.autosegLabelsSource() == (fp, "labels")
    assert events == [
        ("import", "labels_b"), ("import", "labels"),
        ("modified", True), ("column", True), ("import", "labels_c"),
    ]


def test_a_failed_import_remembers_nothing(tmp_path, monkeypatch, real_series):
    fp = _source(tmp_path, [0, 1, 2])
    real_series.setAutosegLabelsSource("/before.zarr", "labels")

    events = _import(monkeypatch, real_series, fp, ["labels"], {"labels": False})

    assert real_series.autosegLabelsSource() == ("/before.zarr", "labels")
    assert events == [("import", "labels")]


# --------------------------------------------------------------------------
# the Section list
# --------------------------------------------------------------------------

pytest_gui = pytest.mark.gui


def _show_column(widget):
    columns = [
        [name, True if name == "Autoseg labels" else shown]
        for name, shown in widget.series.getOption("section_columns")
    ]
    widget.series.setOption("section_columns", columns)
    widget.createTable()


def _cells(widget) -> dict:
    col = widget.getHeaders().index("Autoseg labels")
    return {
        int(widget.table.item(row, 0).text().split()[0]): widget.table.item(row, col).text()
        for row in range(widget.table.rowCount())
    }


def _first(series, n=3):
    return sorted(series.sections)[:n]


@pytest.fixture
def labels_list(section_table, stub_mainwindow):
    """The Section list with a real scanner on its manager."""
    from PyReconstruct.modules.gui.table.autoseg_labels import AutosegLabels

    widget = section_table
    widget.manager.autoseg_labels = AutosegLabels(
        stub_mainwindow, widget.updateAutosegLabels
    )
    yield widget
    widget.manager.autoseg_labels.stop()


def _settled(widget):
    labels = widget.manager.autoseg_labels
    return labels.done and "Checking..." not in _cells(widget).values()


class _HeldScans:
    """scan_source stand-in whose scans wait until a test lets them go.

    Once let go, a scan runs to the end whether or not it was canceled, like
    one already past its last check: what it sends late must be dropped.
    """

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, fp, group, series=None, report=None, canceled=None):
        go = threading.Event()
        with self.lock:
            self.calls.append((fp, go))
        go.wait(10)
        return scan_source(fp, group, series, report)

    def release(self, index):
        self.calls[index][1].set()


@pytest_gui
def test_the_column_is_off_until_turned_on(section_table):
    columns = [list(c) for c in section_table.series.getOption("section_columns")]
    assert columns[-2] == ["Autoseg labels", False]
    assert "Autoseg labels" not in section_table.horizontal_headers


@pytest_gui
def test_cells_read_checking_then_fill_in_from_the_worker(labels_list, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    series = labels_list.series
    snums = _first(series)
    series.setAutosegLabelsSource(_source(tmp_path, snums), "labels")

    _show_column(labels_list)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    assert set(_cells(labels_list).values()) == {"Checking..."}

    held.release(0)
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    cells = _cells(labels_list)
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    others = sorted(set(series.sections) - set(snums))
    assert others and {cells[s] for s in others} == {NOT_IN_VOLUME}
    assert len(held.calls) == 1


@pytest_gui
def test_no_source_leaves_the_column_blank(labels_list):
    _show_column(labels_list)
    assert set(_cells(labels_list).values()) == {""}
    assert labels_list.manager.autoseg_labels.worker is None


@pytest_gui
@pytest.mark.parametrize("case", ["no folder", "no group"])
def test_a_source_gone_from_disk_reads_unreadable(labels_list, tmp_path, qtbot, case):
    fp = _source(tmp_path, _first(labels_list.series))
    if case == "no folder":
        labels_list.series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels")
    else:
        labels_list.series.setAutosegLabelsSource(fp, "labels_gone")

    _show_column(labels_list)
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    assert set(_cells(labels_list).values()) == {UNREADABLE}


@pytest_gui
def test_a_scan_for_a_source_no_longer_set_changes_no_cell(labels_list, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    series = labels_list.series
    snums = _first(series)
    series.setAutosegLabelsSource(_source(tmp_path, snums, name="first"), "labels")
    _show_column(labels_list)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)

    # another source, whose labels are on the second slice only
    second = _source(tmp_path, snums, name="second")
    arr = zarr.open(second, mode="a")["labels"]
    arr[0] = 0
    arr[1, 1, 1] = 2
    series.setAutosegLabelsSource(second, "labels")
    labels_list.manager.autoseg_labels.sourceChanged()
    qtbot.waitUntil(lambda: len(held.calls) == 2, timeout=5000)

    held.release(0)  # the first source's scan finishes, too late
    qtbot.wait(200)
    assert set(_cells(labels_list).values()) == {"Checking..."}

    held.release(1)
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    cells = _cells(labels_list)
    assert [cells[s] for s in snums] == [NO_LABELS, LABELED, NO_LABELS]


@pytest_gui
def test_a_finished_scan_is_kept_for_its_source(labels_list, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    calls = []

    def counted(*args, **kwargs):
        calls.append(args[0])
        return scan_source(*args, **kwargs)

    monkeypatch.setattr(autoseg_labels, "scan_source", counted)
    series = labels_list.series
    first = _source(tmp_path, _first(series), name="first")
    series.setAutosegLabelsSource(first, "labels")
    _show_column(labels_list)
    labels = labels_list.manager.autoseg_labels
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    shown = _cells(labels_list)

    series.options["autoseg"] = {}
    labels.sourceChanged()
    assert set(_cells(labels_list).values()) == {""}

    series.setAutosegLabelsSource(first, "labels")
    labels.sourceChanged()
    assert _cells(labels_list) == shown
    assert len(calls) == 1

    # List > Refresh reads the source again
    labels_list.refresh()
    labels_list.createTable()
    qtbot.waitUntil(lambda: len(calls) == 2 and _settled(labels_list), timeout=5000)
    assert _cells(labels_list) == shown


@pytest_gui
def test_the_picker_sets_the_source_and_refreshes_the_column(labels_list, gui_dialogs, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import section as section_module

    series = labels_list.series
    snums = _first(series)
    first = _source(tmp_path, snums, name="first")
    series.setAutosegLabelsSource(first, "labels")
    _show_column(labels_list)
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    assert _cells(labels_list)[snums[0]] == LABELED

    # another zarr with two label groups; the second has labels on slice 2
    second = _source(tmp_path, snums, name="second")
    arr = zarr.open_group(second, mode="a").create_dataset(
        "labels_z", shape=(3, 8, 8), chunks=(1, 4, 4), dtype="u4"
    )
    arr[2, 0, 0] = 5
    arr.attrs.update(resolution=[50, 2, 2])
    monkeypatch.setattr(
        section_module.FileDialog, "get", staticmethod(lambda *a, **k: second)
    )
    gui_dialogs.responses.append((["labels_z"], True))
    labels_list.mainwindow.modified = False

    labels_list.setAutosegSource()

    assert series.autosegLabelsSource() == (second, "labels_z")
    assert labels_list.mainwindow.modified
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    cells = _cells(labels_list)
    assert [cells[s] for s in snums] == [NO_LABELS, NO_LABELS, LABELED]


@pytest_gui
@pytest.mark.parametrize("code", ["", "LABELS"])
def test_the_picker_turns_the_column_on(labels_list, gui_dialogs, tmp_path, qtbot, monkeypatch, code):
    from PyReconstruct.modules.gui.table import section as section_module

    fp = _source(tmp_path, _first(labels_list.series))
    monkeypatch.setattr(section_module.FileDialog, "get", staticmethod(lambda *a, **k: fp))
    labels_list.manager.recreateTable = lambda table: table.createTable()
    gui_dialogs.responses.append((["labels"], True))
    assert "Autoseg labels" not in labels_list.horizontal_headers
    labels_list.series.code = code
    shared = dict(labels_list.series.options["section_columns"])

    labels_list.setAutosegSource()

    if code:
        assert dict(labels_list.series.options["section_columns"]) == shared

    assert "Autoseg labels" in labels_list.getHeaders()
    assert ["Autoseg labels", True] in [
        list(c) for c in labels_list.series.getOption("section_columns")
    ]
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)


@pytest_gui
def test_a_canceled_pick_changes_nothing(labels_list, gui_dialogs, tmp_path, monkeypatch):
    from PyReconstruct.modules.gui.table import section as section_module

    fp = _source(tmp_path, _first(labels_list.series))
    monkeypatch.setattr(section_module.FileDialog, "get", staticmethod(lambda *a, **k: fp))
    labels_list.setAutosegSource()  # no scripted answer: the dialog is canceled
    assert labels_list.series.autosegLabelsSource() is None

    monkeypatch.setattr(section_module.FileDialog, "get", staticmethod(lambda *a, **k: ""))
    labels_list.setAutosegSource()
    assert labels_list.series.autosegLabelsSource() is None


@pytest_gui
def test_a_closed_series_gets_no_late_states(labels_list, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    shown = []
    labels = labels_list.manager.autoseg_labels
    labels.on_states = shown.append
    snums = _first(labels_list.series)
    labels_list.series.setAutosegLabelsSource(_source(tmp_path, snums), "labels")
    assert labels.text(snums[0]) == "Checking..."
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)

    labels.stop()
    held.release(0)
    qtbot.wait(200)
    assert shown == []
    assert labels.text(snums[0]) == ""


@pytest_gui
def test_closing_the_lists_stops_the_scan(qapp, real_series, stub_mainwindow):
    from PyReconstruct.modules.backend.table.manager import TableManager

    manager = TableManager(real_series, stub_mainwindow.field.section, {}, stub_mainwindow)
    manager.closeAll()
    assert manager.autoseg_labels.closed


@pytest_gui
def test_states_that_arrive_while_rows_are_built_skip_the_unbuilt_rows(labels_list, tmp_path, qtbot):
    # the list shows a progress dialog while it fills its rows, so a scan's
    # answer can arrive before every row has its cells
    series = labels_list.series
    snums = _first(series)
    series.setAutosegLabelsSource(_source(tmp_path, snums), "labels")
    _show_column(labels_list)
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
    labels_list.table.takeItem(0, 0)

    labels_list.updateAutosegLabels()

    col = labels_list.getHeaders().index("Autoseg labels")
    assert labels_list.table.item(1, col).text() == NO_LABELS


# lists opened, hidden and closed through the table manager
# --------------------------------------------------------------------------

def _column_on(series, shown=True):
    series.setOption("section_columns", [
        [name, shown if name == "Autoseg labels" else on]
        for name, on in series.getOption("section_columns")
    ])


@pytest.fixture
def managed(main_window, tmp_path):
    """The window's table manager, with a labels source and the column on."""
    series = main_window.series
    snums = _first(series)
    series.setAutosegLabelsSource(_source(tmp_path, snums), "labels")
    _column_on(series)
    return main_window.field.table_manager, snums


@pytest_gui
def test_a_list_whose_scan_answers_while_it_is_built_shows_the_answer(managed, qtbot, monkeypatch):
    from PyReconstruct.modules.backend.table import manager as manager_module
    from PyReconstruct.modules.gui.table.section import SectionTableWidget

    manager, snums = managed
    labels = manager.autoseg_labels

    class AnsweredWhileBuilt(SectionTableWidget):
        # the scan finishes before newTable registers the list, as it can
        # while the list's progress dialog runs the event loop
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            qtbot.waitUntil(lambda: labels.done, timeout=5000)

    monkeypatch.setitem(manager_module.table_type_classes, "section", AnsweredWhileBuilt)
    manager.newTable("section")

    cells = _cells(manager.tables["section"][-1])
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert "Checking..." not in cells.values()


def _held_list(managed, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    manager, _ = managed
    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    manager.newTable("section")
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    return manager, manager.tables["section"][-1], held


@pytest_gui
def test_hiding_the_column_stops_an_unfinished_scan(managed, qtbot, monkeypatch):
    manager, widget, held = _held_list(managed, qtbot, monkeypatch)
    labels = manager.autoseg_labels
    canceled = labels.canceled

    _column_on(widget.series, False)
    widget.columns = widget.series.getOption("section_columns")
    manager.recreateTable(widget)

    assert canceled.is_set()
    assert labels.key is None and labels.worker is None
    held.release(0)  # the stopped scan finishes anyway; what it sends is dropped
    qtbot.wait(200)
    assert not labels.done and labels.states == {}

    # showing the column again scans again
    _column_on(widget.series)
    widget.columns = widget.series.getOption("section_columns")
    manager.recreateTable(widget)
    qtbot.waitUntil(lambda: len(held.calls) == 2, timeout=5000)
    held.release(1)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)


@pytest_gui
def test_closing_the_last_list_that_shows_the_column_stops_the_scan(managed, qtbot, monkeypatch):
    manager, widget, held = _held_list(managed, qtbot, monkeypatch)
    labels = manager.autoseg_labels
    manager.newTable("section")
    other = manager.tables["section"][-1]
    canceled = labels.canceled

    other.close()
    assert not canceled.is_set()  # the first list still shows the column

    widget.close()
    assert canceled.is_set()
    assert labels.key is None
    for index in range(len(held.calls)):
        held.release(index)



@pytest_gui
def test_picker_keeps_newer_columns(
    labels_list, gui_dialogs, tmp_path, qtbot, monkeypatch, local_series_settings
):
    from PyReconstruct.modules.constants.settings_domain import user_action
    from PyReconstruct.modules.gui.table import section as section_module

    series = local_series_settings(labels_list.series)
    series.code = "LABELS"
    fp = _source(tmp_path, _first(series))
    monkeypatch.setattr(section_module.FileDialog, "get", staticmethod(lambda *a, **k: fp))
    labels_list.manager.recreateTable = lambda table: table.createTable()
    gui_dialogs.responses.append((["labels"], True))
    newer = [(n, shown or n == "Comment") for n, shown in reversed(labels_list.columns)]
    with user_action():
        series.setOption("section_columns", newer)
    assert not dict(labels_list.columns)["Comment"]
    labels_list.setAutosegSource()
    expected = [(n, shown or n == "Autoseg labels") for n, shown in newer]
    assert series.getOption("section_columns") == expected
    assert labels_list.columns == expected
    qtbot.waitUntil(lambda: _settled(labels_list), timeout=5000)
