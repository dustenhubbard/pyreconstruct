"""The Section list's Autoseg labels column (#1275).

For the label overlay in view, each section reads "Not in volume", "No labels",
"Labeled" or "Unreadable". The scan reads only stored chunks (an unwritten one
with fill 0 is empty), reads each chunk at most once for every slice it covers,
and stops at the first label. It runs on a worker thread: cells read
"Checking..." until their answer arrives, a finished scan is kept per overlay,
and a scan for an overlay no longer in view, or a closed series, changes no
cell.
"""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import zarr

from PyReconstruct.modules.backend.autoseg.label_presence import (
    LABELED,
    NO_LABELS,
    NOT_IN_VOLUME,
    UNREADABLE,
    chunk_stored,
    scan_label_slices,
    scan_overlay,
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


def test_an_array_that_cannot_be_opened_is_unreadable(tmp_path):
    states = scan_overlay(
        str(tmp_path / "missing.zarr"), "labels", _placement([0, 1], z_offset=1)
    )
    assert states == {0: NOT_IN_VOLUME, 1: UNREADABLE}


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


# --------------------------------------------------------------------------
# the Section list
# --------------------------------------------------------------------------

pytest_gui = pytest.mark.gui


def _overlay(series, tmp_path, name="seg", labels_dtype="u4", image=False):
    """A real ZarrLayer over a 3-slice overlay of the series' first sections.

    Slice 0 has a label, slice 1 is stored all zero, slice 2 is unwritten;
    any section after the third is not in the volume.
    """
    from PyReconstruct.modules.backend.view.zarr_layer import ZarrLayer

    snums = sorted(series.sections)[:3]
    fp = str(tmp_path / f"{name}.zarr")
    group = zarr.open_group(fp, mode="w")
    raw = group.create_dataset("raw", shape=(3, 8, 8), dtype="u1")
    raw.attrs.update(
        resolution=[50, 2, 2], window=[0, 0, 1, 1], sections=snums, true_mag=0.002
    )
    if image:
        arr = group.create_dataset("labels", shape=(3, 3, 8, 8), dtype="u1")
    else:
        arr = group.create_dataset(
            "labels", shape=(3, 8, 8), chunks=(1, 4, 4), dtype=labels_dtype
        )
        arr[0, 2, 2] = 6
        arr[1] = 0
    arr.attrs["resolution"] = [50, 2, 2]
    series.zarr_overlay_fp = fp
    series.zarr_overlay_group = "labels"
    return ZarrLayer(series), snums


def _show_column(widget):
    columns = [
        (name, True if name == "Autoseg labels" else shown)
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


@pytest.fixture
def labels_list(section_table, stub_mainwindow):
    """The Section list with a real scanner on its manager, the column shown."""
    from PyReconstruct.modules.gui.table.autoseg_labels import AutosegLabels

    widget = section_table
    widget.manager.autoseg_labels = AutosegLabels(
        stub_mainwindow, widget.updateAutosegLabels
    )
    stub_mainwindow.field.zarr_layer = None
    yield widget
    widget.manager.autoseg_labels.stop()


class _HeldScans:
    """scan_overlay stand-in whose scans wait until a test lets them go.

    Once let go, a scan runs to the end whether or not it was canceled, like
    one already past its last check: what it sends late must be dropped.
    """

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, fp, group, placement, report=None, canceled=None):
        go = threading.Event()
        with self.lock:
            self.calls.append((fp, go))
        go.wait(10)
        return scan_overlay(fp, group, placement, report)

    def release(self, index):
        self.calls[index][1].set()


@pytest_gui
def test_the_column_is_off_until_turned_on(section_table):
    columns = [list(c) for c in section_table.series.getOption("section_columns")]
    assert columns[-1] == ["Autoseg labels", False]
    assert "Autoseg labels" not in section_table.horizontal_headers


@pytest_gui
def test_cells_read_checking_then_fill_in_from_the_worker(labels_list, stub_mainwindow, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_overlay", held)
    layer, snums = _overlay(labels_list.series, tmp_path)
    stub_mainwindow.field.zarr_layer = layer

    _show_column(labels_list)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    others = sorted(set(labels_list.series.sections) - set(snums))
    cells = _cells(labels_list)
    assert {cells[s] for s in snums} == {"Checking..."}
    assert {cells[s] for s in others} == {NOT_IN_VOLUME}

    held.release(0)
    qtbot.waitUntil(lambda: "Checking..." not in _cells(labels_list).values(), timeout=5000)
    cells = _cells(labels_list)
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert {cells[s] for s in others} == {NOT_IN_VOLUME}
    assert len(held.calls) == 1


@pytest_gui
def test_no_overlay_and_an_image_overlay_leave_the_column_blank(labels_list, stub_mainwindow, tmp_path):
    _show_column(labels_list)
    assert set(_cells(labels_list).values()) == {""}

    layer, _ = _overlay(labels_list.series, tmp_path, image=True)
    assert not layer.is_labels
    stub_mainwindow.field.zarr_layer = layer
    labels_list.createTable()
    assert set(_cells(labels_list).values()) == {""}

    float_layer, _ = _overlay(labels_list.series, tmp_path, name="float", labels_dtype="f4")
    stub_mainwindow.field.zarr_layer = float_layer
    labels_list.createTable()
    assert set(_cells(labels_list).values()) == {""}
    assert labels_list.manager.autoseg_labels.worker is None


@pytest_gui
def test_a_scan_for_an_overlay_no_longer_in_view_changes_no_cell(labels_list, stub_mainwindow, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_overlay", held)
    first, snums = _overlay(labels_list.series, tmp_path, name="first")
    stub_mainwindow.field.zarr_layer = first
    _show_column(labels_list)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)

    # another overlay, whose labels are on the second slice only
    second, _ = _overlay(labels_list.series, tmp_path, name="second")
    arr = zarr.open(second.fp, mode="a")["labels"]
    arr[0] = 0
    arr[1, 1, 1] = 2
    stub_mainwindow.field.zarr_layer = second
    labels_list.manager.autoseg_labels.sync()
    labels_list.updateAutosegLabels()
    qtbot.waitUntil(lambda: len(held.calls) == 2, timeout=5000)

    held.release(0)  # the first overlay's scan finishes, too late
    qtbot.wait(200)
    assert {_cells(labels_list)[s] for s in snums} == {"Checking..."}

    held.release(1)
    qtbot.waitUntil(lambda: "Checking..." not in _cells(labels_list).values(), timeout=5000)
    cells = _cells(labels_list)
    assert [cells[s] for s in snums] == [NO_LABELS, LABELED, NO_LABELS]


@pytest_gui
def test_a_finished_scan_is_kept_for_its_overlay(labels_list, stub_mainwindow, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    calls = []

    def counted(*args, **kwargs):
        calls.append(args[0])
        return scan_overlay(*args, **kwargs)

    monkeypatch.setattr(autoseg_labels, "scan_overlay", counted)
    first, snums = _overlay(labels_list.series, tmp_path, name="first")
    stub_mainwindow.field.zarr_layer = first
    _show_column(labels_list)
    labels = labels_list.manager.autoseg_labels
    qtbot.waitUntil(lambda: labels.worker is None, timeout=5000)
    shown = _cells(labels_list)

    stub_mainwindow.field.zarr_layer = None
    labels.sync()
    labels_list.updateAutosegLabels()
    assert {_cells(labels_list)[s] for s in snums} == {""}

    stub_mainwindow.field.zarr_layer = first
    labels.sync()
    labels_list.updateAutosegLabels()
    assert _cells(labels_list) == shown
    assert len(calls) == 1

    # List > Refresh reads the overlay again
    labels_list.refresh()
    labels_list.createTable()
    qtbot.waitUntil(lambda: len(calls) == 2 and labels.worker is None, timeout=5000)
    assert _cells(labels_list) == shown


@pytest_gui
def test_a_closed_series_gets_no_late_states(labels_list, stub_mainwindow, tmp_path, qtbot, monkeypatch):
    from PyReconstruct.modules.gui.table import autoseg_labels

    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_overlay", held)
    shown = []
    labels = labels_list.manager.autoseg_labels
    labels.on_states = shown.append
    layer, snums = _overlay(labels_list.series, tmp_path)
    stub_mainwindow.field.zarr_layer = layer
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
@pytest.mark.parametrize("hook", ["setLayerGroup", "removeZarrLayer"])
def test_overlay_changes_refresh_the_column(hook):
    from PyReconstruct.modules.gui.main.main_window import MainWindow

    events = []
    field = SimpleNamespace(
        createZarrLayer=lambda: events.append("layer"),
        generateView=lambda: events.append("view"),
        table_manager=SimpleNamespace(overlayChanged=lambda: events.append("column")),
    )
    window = SimpleNamespace(
        field=field,
        series=SimpleNamespace(zarr_overlay_fp="x", zarr_overlay_group=None),
        zarr_palette=SimpleNamespace(
            cb=SimpleNamespace(currentText="labels", setCurrentText=lambda t: None),
            close=lambda: None,
        ),
    )
    if hook == "setLayerGroup":
        MainWindow.setLayerGroup(window, "labels")
    else:
        MainWindow.removeZarrLayer(window)
    assert events == ["layer", "column", "view"]
