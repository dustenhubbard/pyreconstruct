"""Locating a series' autoseg labels on another computer (fork #1348).

The .jser names the labels zarr by its folder on the computer that set it,
under ``autoseg.labels_source``. On a recipient's computer that folder is
usually missing. List ▸ Locate autoseg labels on this computer picks the
recipient's own copy of that zarr; the label group stays the saved one. The
choice is kept in the settings store of the recipient's OS account, per series
code, with the saved folder and group it stands in for, and never in the
.jser: the file's bytes and modified flag stay as they were. List ▸ Use saved
autoseg labels location goes back to the saved folder.

Every test here keeps settings in a store of its own: a `DictSettingsStore`
for each OS account it models, never the worker's shared store.
"""
import csv
import json
import os
import shutil
import sys
from pathlib import PurePosixPath, PureWindowsPath

import pytest
import zarr

from PyReconstruct.modules.backend import settings_store
from PyReconstruct.modules.backend.autoseg import label_presence
from PyReconstruct.modules.backend.autoseg.label_presence import (
    LABELED,
    NO_LABELS,
    NOT_IN_VOLUME,
    UNREADABLE,
    local_copy_problem,
    scan_source,
)
from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.constants.settings_domain import user_action
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.series import LOCAL_AUTOSEG_LABELS_KEY
from tests.test_autoseg_labels_column import (  # noqa: F401  (fixture)
    _cells,
    _first,
    _HeldScans,
    _settled,
    _source,
    labels_list,
)

SAVED = ("/sender/data/seg.zarr", "labels")


def _series(code="ABC", store=None, source=SAVED):
    """A series with default file options, a code, a saved source and its own store."""
    series = Series.__new__(Series)
    series.options = Series.getEmptyDict()["options"]
    series.code = code
    series.modified = False
    series.setSettingsStore(store if store is not None else DictSettingsStore())
    if source is not None:
        series.setAutosegLabelsSource(*source)
        series.modified = False
    return series


def _stored(store):
    """What a DictSettingsStore holds, without the scopes a read only opened."""
    return {code: dict(values) for code, values in store._data.items() if values}


# --- the series: which folder the column reads ---------------------------------


def test_without_a_local_copy_the_saved_folder_is_read():
    series = _series()
    assert series.autosegLabelsLocalFolder() is None
    assert series.autosegLabelsReadSource() == SAVED


def test_a_local_copy_is_read_with_the_saved_group_and_the_file_is_untouched():
    store = DictSettingsStore()
    series = _series(store=store)
    file_options = json.dumps(series.options, sort_keys=True)

    assert series.setAutosegLabelsLocalFolder("/mine/copy.zarr")

    assert series.autosegLabelsReadSource() == ("/mine/copy.zarr", "labels")
    assert series.autosegLabelsSource() == SAVED
    assert json.dumps(series.options, sort_keys=True) == file_options
    assert not series.modified
    assert json.loads(store.value("ABC", LOCAL_AUTOSEG_LABELS_KEY, str)) == {
        "zarr": SAVED[0], "group": SAVED[1], "local": "/mine/copy.zarr",
    }
    assert _stored(store).keys() == {"ABC"}


def test_the_copy_is_kept_per_account_and_per_series_code():
    mine = DictSettingsStore()
    _series(store=mine).setAutosegLabelsLocalFolder("/mine/copy.zarr")

    # the same series reopened in this account
    assert _series(store=mine).autosegLabelsReadSource()[0] == "/mine/copy.zarr"
    # another series code, and another account, read the saved folder
    assert _series("XYZ", mine).autosegLabelsReadSource() == SAVED
    assert _series(store=DictSettingsStore()).autosegLabelsReadSource() == SAVED


@pytest.mark.parametrize("saved", [
    ("/sender/data/other.zarr", "labels"),
    ("/sender/data/seg.zarr", "labels_b"),
])
def test_a_copy_located_for_another_saved_folder_or_group_does_not_apply(saved):
    store = DictSettingsStore()
    _series(store=store).setAutosegLabelsLocalFolder("/mine/copy.zarr")
    before = _stored(store)

    series = _series(store=store, source=saved)
    assert series.autosegLabelsReadSource() == saved
    assert _stored(store) == before


def test_a_new_saved_source_or_code_stops_using_the_copy_in_an_open_series():
    store = DictSettingsStore()
    series = _series(store=store)
    series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    assert series.autosegLabelsReadSource()[0] == "/mine/copy.zarr"

    series.code = "XYZ"
    assert series.autosegLabelsReadSource() == SAVED
    series.code = "ABC"
    assert series.autosegLabelsReadSource()[0] == "/mine/copy.zarr"

    # a labels import or Set autoseg labels names another folder
    series.setAutosegLabelsSource("/here/new.zarr", "labels")
    assert series.autosegLabelsReadSource() == ("/here/new.zarr", "labels")


@pytest.mark.parametrize("raw", [
    "not json",
    "[]",
    json.dumps({"zarr": SAVED[0], "group": SAVED[1]}),
    json.dumps({"zarr": SAVED[0], "group": SAVED[1], "local": ""}),
    json.dumps({"zarr": SAVED[0], "group": SAVED[1], "local": 3}),
    json.dumps({"zarr": SAVED[0], "local": "/mine/copy.zarr"}),
])
def test_a_damaged_stored_copy_is_ignored_and_left_alone(raw):
    store = DictSettingsStore()
    store.set_value("ABC", LOCAL_AUTOSEG_LABELS_KEY, raw)
    series = _series(store=store)
    assert series.autosegLabelsReadSource() == SAVED
    assert store.value("ABC", LOCAL_AUTOSEG_LABELS_KEY, str) == raw


@pytest.mark.parametrize("code", ["", None])
def test_a_series_without_a_code_keeps_no_copy(code):
    store = DictSettingsStore()
    series = _series(code=code, store=store)
    assert not series.canKeepLocalAutosegLabels()
    assert not series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    assert not series.clearAutosegLabelsLocalFolder()
    assert series.autosegLabelsReadSource() == SAVED
    assert _stored(store) == {}


def test_the_welcome_series_keeps_no_copy(monkeypatch, tmp_path):
    series = _series()
    series.filepath = str(tmp_path / "welcome.ser")
    monkeypatch.setattr(Series, "isWelcomeSeries", lambda self: True)
    assert not series.canKeepLocalAutosegLabels()
    assert not series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    assert _stored(series._settingsStore()) == {}


def test_no_saved_source_keeps_no_copy():
    store = DictSettingsStore()
    series = _series(store=store, source=None)
    assert not series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    assert series.autosegLabelsReadSource() is None
    assert _stored(store) == {}


def test_use_saved_removes_only_this_series_copy():
    store = DictSettingsStore()
    series = _series(store=store)
    other = _series("XYZ", store)
    series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    other.setAutosegLabelsLocalFolder("/mine/other.zarr")

    assert series.clearAutosegLabelsLocalFolder()
    assert series.autosegLabelsReadSource() == SAVED
    assert not series.modified
    assert _stored(store).keys() == {"XYZ"}
    assert other.autosegLabelsReadSource()[0] == "/mine/other.zarr"

    # nothing left to remove: nothing is written
    before = _stored(store)
    assert not series.clearAutosegLabelsLocalFolder()
    assert _stored(store) == before


@pytest.mark.parametrize("other", ["another saved folder", "reset"])
def test_use_saved_reads_the_store_again_before_removing(other):
    """Two windows with one series code share the one stored choice."""
    store = DictSettingsStore()
    old = _series(store=store)
    old.setAutosegLabelsLocalFolder("/mine/a.zarr")
    assert old.autosegLabelsLocalFolder() == "/mine/a.zarr"  # kept in this window
    newer = _series(store=store, source=("/sender/other.zarr", "labels"))
    if other == "reset":
        newer.setAutosegLabelsSource(*SAVED)
        assert newer.clearAutosegLabelsLocalFolder()
    else:
        newer.setAutosegLabelsLocalFolder("/mine/b.zarr")
    before = _stored(store)

    assert not old.clearAutosegLabelsLocalFolder()

    assert _stored(store) == before
    assert old.autosegLabelsLocalFolder() is None


def test_each_cell_does_not_read_the_store():
    """The Section list asks for the source once per cell."""
    store = DictSettingsStore()
    series = _series(store=store)
    series.setAutosegLabelsLocalFolder("/mine/copy.zarr")
    reads = []
    real_contains = store.contains
    store.contains = lambda code, key: reads.append(key) or real_contains(code, key)

    for _ in range(500):
        assert series.autosegLabelsReadSource()[0] == "/mine/copy.zarr"
    assert len(reads) == 1

    # List ▸ Refresh reads it again, as does a new store
    series.forgetLocalAutosegLabels()
    series.autosegLabelsReadSource()
    assert len(reads) == 2
    series.setSettingsStore(DictSettingsStore())
    assert series.autosegLabelsReadSource() == SAVED


# --- the folder a person picks -------------------------------------------------


def _listing(root):
    return sorted(
        os.path.relpath(os.path.join(dirpath, name), root)
        for dirpath, dirnames, filenames in os.walk(root)
        for name in dirnames + filenames
    )


def test_a_copy_with_the_saved_group_is_accepted_and_nothing_is_written(tmp_path):
    fp = _source(tmp_path, [0, 1, 2], name="mine")
    before = _listing(tmp_path)
    assert local_copy_problem(fp, "labels") is None
    assert _listing(tmp_path) == before


#: label arrays label import does not read, by (shape, dtype)
UNSUPPORTED_LABELS = {
    "float": ((3, 8, 8), "f4"),
    "duration": ((3, 8, 8), "m8[ms]"),
    "duration channel": ((1, 3, 8, 8), "m8[s]"),
    "two channels": ((2, 3, 8, 8), "u4"),
    "float channel": ((1, 3, 8, 8), "f4"),
    "plane": ((8, 8), "u4"),
    "five axes": ((1, 1, 3, 8, 8), "u4"),
}

#: raw attributes that place the labels (see import_placement)
PLACEMENT = ("window", "sections", "true_mag")

#: label arrays with an axis 0 long: no pixel is read, so every section in
#: range would show No labels
EMPTY_LABELS = {
    "no slices": (0, 8, 8),
    "no rows": (3, 0, 8),
    "no columns": (3, 8, 0),
    "one channel, no slices": (1, 0, 8, 8),
    "one channel, no rows": (1, 3, 0, 8),
    "one channel, no columns": (1, 3, 8, 0),
}

#: labels .zarray entries zarr 2 opens without a check, as (labels shape
#: first, or None for the source's (3, 8, 8), entry, value written, what
#: Locate says after "cannot be read: "). Each one hides the stored label
#: on slice 0 from the scan or stops the scan part way.
GRIDS = {
    "rows below 0": (None, "shape", [3, -1, 8], "its shape is (3, -1, 8)"),
    "true for rows": (None, "shape", [3, True, 8], "its shape is (3, True, 8)"),
    "decimal rows": (None, "shape", [3, 8.0, 8], "its shape is (3, 8.0, 8)"),
    "two chunk lengths": (
        None, "chunks", [1, 4], "its chunks are (1, 4) for a shape of (3, 8, 8)",
    ),
    "four chunk lengths": (
        None, "chunks", [1, 4, 4, 4],
        "its chunks are (1, 4, 4, 4) for a shape of (3, 8, 8)",
    ),
    "no chunk lengths": (
        None, "chunks", [], "its chunks are () for a shape of (3, 8, 8)",
    ),
    "chunk rows below 0": (
        None, "chunks", [1, -4, 4], "its chunks are (1, -4, 4) for a shape of (3, 8, 8)",
    ),
    "chunk rows 0": (
        None, "chunks", [1, 0, 4], "its chunks are (1, 0, 4) for a shape of (3, 8, 8)",
    ),
    "decimal chunk rows": (
        None, "chunks", [1, 4.0, 4], "its chunks are (1, 4.0, 4) for a shape of (3, 8, 8)",
    ),
    "true for chunk rows": (
        None, "chunks", [1, True, 4], "its chunks are (1, True, 4) for a shape of (3, 8, 8)",
    ),
    "chunk separator": (None, "dimension_separator", "x", "its chunk separator is 'x'"),
    "chunk order": (None, "order", "X", "its chunk order is 'X'"),
    "one channel, columns below 0": (
        (1, 3, 8, 8), "shape", [1, 3, 8, -1], "its shape is (1, 3, 8, -1)",
    ),
    "one channel, three chunk lengths": (
        (1, 3, 8, 8), "chunks", [1, 1, 4],
        "its chunks are (1, 1, 4) for a shape of (1, 3, 8, 8)",
    ),
}

#: separators zarr 2 reads as "." though the format allows only "." and "/"
FALSE_SEPARATORS = {
    "null": None,
    "false": False,
    "empty": "",
    "0": 0,
    "an empty list": [],
    "an empty object": {},
}

#: the same entries over chunks stored in folders, which "." never finds
IN_FOLDERS = {
    f"chunks in folders, separator {name}": (
        None, "dimension_separator", value,
        "its chunk separator is null" if name == "null" else f"its chunk separator is {value!r}",
    )
    for name, value in FALSE_SEPARATORS.items()
}
IN_FOLDERS["one channel, chunks in folders, separator false"] = (
    (1, 3, 8, 8), "dimension_separator", False, "its chunk separator is False",
)
GRIDS.update(IN_FOLDERS)

#: raw section maps that do not give each raw slice a section of its own,
#: made from the sections a source was exported over
SECTION_MAPS = {
    "a section twice": lambda s: [s[0], s[0], s[2]],
    "nested": lambda s: [[n] for n in s],
    "a true": lambda s: [s[0], s[1], True],
    "text": lambda s: [str(n) for n in s],
    "decimals": lambda s: [float(n) for n in s],
    "empty": lambda s: [],
    "too few": lambda s: s[:2],
    "too many": lambda s: s + [s[-1] + 1],
    "one string": lambda s: ",".join(str(n) for n in s),
    "raw with no slices": lambda s: [],
}

NAN = float("nan")

#: (labels resolution, or None for none, raw resolution, labels z offset)
#: with unusable z spacing. A zero or missing labels z size is raw's (see
#: Z_SHARED). Placing labels divides the offset by the z size: a float
#: offset over an oversized integer, or any offset over NaN, raises there.
Z_SIZES = {
    "labels z size below 0": ([-50, 2, 2], [50, 2, 2], 50),
    "oversized spacing": ([10**309, 2, 2], [50, 2, 2], 0),
    "oversized spacing, offset 0.0": ([10**309, 2, 2], [50, 2, 2], 0.0),
    "labels z size NaN": ([NAN, 2, 2], [50, 2, 2], 0),
    "labels z size NaN, offset 0.0": ([NAN, 2, 2], [50, 2, 2], 0.0),
    "labels z size below 0 over raw below 0": ([-50, 2, 2], [-50, 2, 2], 50),
    "raw z size below 0, labels sharing it": ([0, 2, 2], [-50, 2, 2], 50),
    "oversized raw spacing, labels sharing it": ([0, 2, 2], [10**309, 2, 2], 0),
    "oversized raw spacing, labels sharing it, offset 0.0": (
        [0, 2, 2], [10**309, 2, 2], 0.0,
    ),
    "raw z size NaN, labels sharing it": ([0, 2, 2], [NAN, 2, 2], 0),
    "raw z size NaN, labels sharing it, offset 0.0": ([0, 2, 2], [NAN, 2, 2], 0.0),
    "raw z size below 0, labels with no size": (None, [-50, 2, 2], 50),
}

#: the Z_SIZES cases whose labels give no z size of their own
Z_SHARED = [case for case, (labels, *_) in Z_SIZES.items() if not labels or labels[0] == 0]


def _replace_labels(fp, shape, dtype, **more):
    """Swap the labels array in fp for one of shape and dtype, same metadata."""
    group = zarr.open_group(fp, mode="a")
    attrs = dict(group["labels"].attrs)
    del group["labels"]
    arr = group.create_dataset(
        "labels", shape=shape, chunks=(1,) * (len(shape) - 2) + (4, 4), dtype=dtype,
        **more,
    )
    arr.attrs.update(attrs)
    return arr


def _in_folders(fp, path="labels"):
    """Store fp's labels again with chunks in folders, as _source fills them.

    path "labels/s0" puts the array under a labels group, as a multiscale
    zarr does. Returns the array.
    """
    group = zarr.open_group(fp, mode="a")
    old = group["labels"]
    attrs, first = dict(old.attrs), old[0]
    del group["labels"]
    arr = group.create_dataset(
        path, shape=(3, 8, 8), chunks=(1, 4, 4), dtype="u4", dimension_separator="/"
    )
    arr.attrs.update(attrs)
    arr[0] = first
    arr[1] = 0  # stored, all zero; slice 2 is never written
    assert os.path.isfile(os.path.join(fp, path, "1", "0", "0"))
    return arr


def _damage(fp, entry, value):
    """Write value as entry of the labels' .zarray; the chunks stay as they are."""
    path = os.path.join(fp, "labels", ".zarray")
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    meta[entry] = value
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f)


def _spoil(fp, case, labeled=False):
    """Make the source fp one that cannot stand in for the saved labels.

    An unsupported array is empty unless labeled: read as labels along the
    wrong axis, an empty one would show "No labels" on every section.
    """
    group = zarr.open_group(fp, mode="a")
    if case in UNSUPPORTED_LABELS:
        arr = _replace_labels(fp, *UNSUPPORTED_LABELS[case])
        if labeled:
            arr[(0,) * arr.ndim] = 6
    elif case in EMPTY_LABELS:
        _replace_labels(fp, EMPTY_LABELS[case], "u4")
    elif case in GRIDS:
        shape, entry, value, _ = GRIDS[case]
        if shape is not None:
            folders = {"dimension_separator": "/"} if case in IN_FOLDERS else {}
            arr = _replace_labels(fp, shape, "u4", **folders)
            arr[0, 0, 2, 2] = 6
        elif case in IN_FOLDERS:
            _in_folders(fp)
        _damage(fp, entry, value)
    elif case in SECTION_MAPS:
        raw = group["raw"]
        if case == "raw with no slices":
            attrs = dict(raw.attrs)
            del group["raw"]
            raw = group.create_dataset("raw", shape=(0, 8, 8), dtype="u1")
            raw.attrs.update(attrs)
        raw.attrs["sections"] = SECTION_MAPS[case](list(raw.attrs["sections"]))
    elif case in Z_SIZES:
        labels, raw, offset = Z_SIZES[case]
        group["labels"].attrs["offset"] = [offset, 0, 0]
        if labels is None:
            del group["labels"].attrs["resolution"]
        else:
            group["labels"].attrs["resolution"] = labels
        group["raw"].attrs["resolution"] = raw
    elif case.startswith("no "):
        del group["raw"].attrs[case[3:]]
    else:
        raise ValueError(case)


def _problem(case, group="labels"):
    """What Locate says about a source spoiled as case (see _spoil)."""
    if case in EMPTY_LABELS:
        return (
            f"The label group {group} in this zarr holds no pixels: "
            f"its shape is {EMPTY_LABELS[case]}."
        )
    if case in GRIDS:
        return f"The label group {group} in this zarr cannot be read: {GRIDS[case][3]}."
    if case in SECTION_MAPS:
        return (
            "The raw group in this zarr does not say where the labels sit. "
            "Its sections must give each of its slices a section number of its own."
        )
    if case in Z_SHARED:
        return (
            f"The label group {group} in this zarr cannot be placed. "
            "It shares the voxel size along z of the raw group, which must "
            "be a finite number above 0."
        )
    if case in Z_SIZES:
        return (
            f"The label group {group} in this zarr cannot be placed. "
            "Its voxel size along z must be a finite number above 0."
        )
    raise ValueError(case)


#: sources that would show No labels on labels that are there
UNSOUND = [*EMPTY_LABELS, *GRIDS, *SECTION_MAPS, *Z_SIZES]


@pytest.mark.parametrize("case", UNSOUND)
def test_a_copy_that_would_hide_labels_is_refused_and_unreadable(tmp_path, case):
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    _spoil(fp, case)
    before = _listing(tmp_path)

    assert local_copy_problem(fp, "labels") == _problem(case)
    assert scan_source(fp, "labels") == ({}, False)
    assert _listing(tmp_path) == before


@pytest.mark.parametrize("case", GRIDS)
def test_a_damaged_grid_is_over_a_label_that_is_stored(tmp_path, case):
    """Only one .zarray entry was changed: written back, the label is read."""
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    _spoil(fp, case)
    shape, entry, _, _ = GRIDS[case]
    shape = shape or (3, 8, 8)
    _damage(fp, entry, {
        "shape": list(shape),
        "chunks": [1] * (len(shape) - 2) + [4, 4],
        "dimension_separator": "/" if case in IN_FOLDERS else ".",
        "order": "C",
    }[entry])

    assert local_copy_problem(fp, "labels") is None
    assert scan_source(fp, "labels") == ({4: LABELED, 7: NO_LABELS, 8: NO_LABELS}, True)


#: chunk grids zarr writes on purpose, as (shape, chunks, other arguments)
GOOD_GRIDS = {
    "a last chunk past the end": ((3, 7, 9), (1, 4, 4), {}),
    "one chunk longer than the array": ((3, 8, 8), (5, 16, 16), {}),
    "chunks in folders": ((3, 8, 8), (1, 4, 4), {"dimension_separator": "/"}),
    "Fortran order": ((3, 8, 8), (1, 4, 4), {"order": "F"}),
    "one channel, one chunk": ((1, 3, 8, 8), (1, 3, 8, 8), {}),
    "one channel, a last chunk past the end": ((1, 3, 7, 9), (1, 2, 4, 4), {}),
}


@pytest.mark.parametrize("case", GOOD_GRIDS)
def test_valid_chunk_grids_are_still_read(tmp_path, case):
    shape, chunks, more = GOOD_GRIDS[case]
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    group = zarr.open_group(fp, mode="a")
    attrs = dict(group["labels"].attrs)
    del group["labels"]
    arr = group.create_dataset("labels", shape=shape, chunks=chunks, dtype="u4", **more)
    arr.attrs.update(attrs)
    channel = (0,) * (len(shape) - 3)
    arr[channel + (0, 0, 0)] = 6
    arr[channel + (1,)] = 0
    # the last row and column, in a chunk that runs past the end
    arr[channel + (2, shape[-2] - 1, shape[-1] - 1)] = 9

    assert local_copy_problem(fp, "labels") is None
    assert scan_source(fp, "labels") == ({4: LABELED, 7: NO_LABELS, 8: LABELED}, True)


@pytest.mark.parametrize("name", FALSE_SEPARATORS)
def test_a_false_separator_is_refused_over_flat_chunks_too(tmp_path, name):
    """zarr reads these flat chunks, but the entry is still not one the format allows."""
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    value = FALSE_SEPARATORS[name]
    _damage(fp, "dimension_separator", value)
    before = _listing(tmp_path)

    assert zarr.open(fp, mode="r")["labels"][0, 2, 2] == 6
    assert local_copy_problem(fp, "labels") == _problem(f"chunks in folders, separator {name}")
    assert scan_source(fp, "labels") == ({}, False)
    assert _listing(tmp_path) == before


#: separator entries the format allows, as (chunk layout, entry; ABSENT: left out)
ABSENT = object()
SEPARATORS = {
    "flat, written": (".", "."),
    "flat, left out": (".", ABSENT),
    "in folders, written": ("/", "/"),
}


@pytest.mark.parametrize("stored", ["a label", "all zero", "nothing"])
@pytest.mark.parametrize("case", SEPARATORS)
def test_valid_separators_are_read_but_explicit_null_is_refused(tmp_path, case, stored):
    layout, entry = SEPARATORS[case]
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    arr = _replace_labels(fp, (3, 8, 8), "u4", dimension_separator=layout)
    if stored != "nothing":  # "nothing": a sparse array, no chunk written
        arr[0] = 0
        arr[1] = 0
    if stored == "a label":
        arr[0, 2, 2] = 6
    path = os.path.join(fp, "labels", ".zarray")
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    if entry is ABSENT:
        meta.pop("dimension_separator", None)
    else:
        meta["dimension_separator"] = entry
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    chunks = [n for n in os.listdir(os.path.join(fp, "labels")) if not n.startswith(".")]
    assert bool(chunks) == (stored != "nothing")

    assert local_copy_problem(fp, "labels") is None
    first = LABELED if stored == "a label" else NO_LABELS
    assert scan_source(fp, "labels") == ({4: first, 7: NO_LABELS, 8: NO_LABELS}, True)

    # Changing only the separator to null invalidates even a sparse or all-zero copy.
    _damage(fp, "dimension_separator", None)
    assert local_copy_problem(fp, "labels") == (
        "The label group labels in this zarr cannot be read: its chunk separator is null."
    )
    assert scan_source(fp, "labels") == ({}, False)


def test_the_separator_is_read_from_the_array_the_group_names(tmp_path):
    """A labels group holding s0, as a multiscale zarr does: s0's .zarray is checked."""
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    _in_folders(fp, "labels/s0")
    meta = os.path.join(fp, "labels", "s0", ".zarray")
    with open(meta, encoding="utf-8") as f:
        good = f.read()

    assert local_copy_problem(fp, "labels") is None
    assert scan_source(fp, "labels") == ({4: LABELED, 7: NO_LABELS, 8: NO_LABELS}, True)

    for name, value in FALSE_SEPARATORS.items():
        with open(meta, "w", encoding="utf-8") as f:
            json.dump({**json.loads(good), "dimension_separator": value}, f)
        assert local_copy_problem(fp, "labels") == _problem(f"chunks in folders, separator {name}")
        assert scan_source(fp, "labels") == ({}, False)
    with open(meta, "w", encoding="utf-8") as f:
        f.write(good)
    assert scan_source(fp, "labels") == ({4: LABELED, 7: NO_LABELS, 8: NO_LABELS}, True)


@pytest.mark.parametrize("case", [
    "good", "rows below 0", "chunk separator", "chunks in folders, separator false",
])
def test_locate_reads_only_metadata(tmp_path, monkeypatch, case):
    fp = _source(tmp_path, [4, 7, 8], name="mine")
    if case != "good":
        _spoil(fp, case)
    read = []
    get = zarr.storage.DirectoryStore.__getitem__
    monkeypatch.setattr(
        zarr.storage.DirectoryStore, "__getitem__",
        lambda store, key: read.append(key) or get(store, key),
    )

    local_copy_problem(fp, "labels")

    assert read
    assert {PurePosixPath(key).name for key in read} <= {".zarray", ".zattrs", ".zgroup"}
    if case == "good":  # the scan does read chunks through the same store
        scan_source(fp, "labels")
        assert "labels/0.0.0" in read


@pytest.mark.parametrize("check", [
    "is_label_array", "chunk_grid_problem", "section_map_problem", "_positive",
    "_declared_z_size", "z_size_problem",
])
def test_an_unexpected_error_in_a_check_refuses_the_source(tmp_path, monkeypatch, check):
    from PyReconstruct.modules.backend.autoseg import conversions

    def fail(*args, **kwargs):
        raise RuntimeError(check)

    module = conversions if check == "is_label_array" else label_presence
    monkeypatch.setattr(module, check, fail)
    fp = _source(tmp_path, [4, 7, 8], name="mine")

    assert local_copy_problem(fp, "labels") == (
        "The label group labels in this zarr cannot be read."
    )
    assert scan_source(fp, "labels") == ({}, False)


def _relabel(fp, labeled_slice):
    """Leave one label, in labeled_slice of the labels array (None: no label)."""
    arr = zarr.open_group(fp, mode="a")["labels"]
    arr[:] = 0
    if labeled_slice is not None:  # a channel first array's one channel
        arr[(0,) * (arr.ndim - 3) + (labeled_slice, 0, 0)] = 6


#: sources export and import place on purpose, with what the column shows
#: for raw over sections 4, 7 and 8
SOUND = {
    # the counterpart of "a section twice": the label is on section 7
    "gaps": ([4, 7, 8], {}, 1, {4: NO_LABELS, 7: LABELED, 8: NO_LABELS}),
    "out of order": ([8, 4, 7], {}, 0, {8: LABELED, 4: NO_LABELS, 7: NO_LABELS}),
    # the counterpart of an empty array: stored, all 0, and read
    "all zero": ([4, 7, 8], {}, None, {4: NO_LABELS, 7: NO_LABELS, 8: NO_LABELS}),
    "labels start a slice in": (
        [4, 7, 8], {"offset": [50, 0, 0]}, 0, {4: NOT_IN_VOLUME, 7: LABELED, 8: NO_LABELS},
    ),
    # the counterpart of the z sizes below 0: 0 shares raw's
    "labels sharing raw's z size": (
        [4, 7, 8], {"resolution": [0, 2, 2], "offset": [50, 0, 0]}, 0,
        {4: NOT_IN_VOLUME, 7: LABELED, 8: NO_LABELS},
    ),
    # and so does no resolution at all (None removes it)
    "labels with no voxel size": (
        [4, 7, 8], {"resolution": None, "offset": [50, 0, 0]}, 0,
        {4: NOT_IN_VOLUME, 7: LABELED, 8: NO_LABELS},
    ),
    "fewer label slices than raw": (
        [4, 7, 8], {"shape": (2, 8, 8)}, 1, {4: NO_LABELS, 7: LABELED, 8: NOT_IN_VOLUME},
    ),
    "one channel": (
        [4, 7, 8], {"shape": (1, 3, 8, 8)}, 0, {4: LABELED, 7: NO_LABELS, 8: NO_LABELS},
    ),
}


@pytest.mark.parametrize("case", SOUND)
def test_sources_placed_on_purpose_are_still_read(tmp_path, case):
    sections, labels, labeled_slice, states = SOUND[case]
    fp = _source(tmp_path, sections, name="mine")
    if "shape" in labels:
        _replace_labels(fp, labels["shape"], "u4")
    _relabel(fp, labeled_slice)
    attrs = zarr.open_group(fp, mode="a")["labels"].attrs
    for name, value in labels.items():
        if name == "shape":
            continue
        if value is None:
            del attrs[name]
        else:
            attrs[name] = value

    assert local_copy_problem(fp, "labels") is None
    assert scan_source(fp, "labels") == (states, True)


@pytest.mark.parametrize("case", [
    "not a zarr", "no group", "group is a folder", "no raw",
    *UNSUPPORTED_LABELS, *(f"no {name}" for name in PLACEMENT),
])
def test_a_copy_that_cannot_stand_in_is_refused(tmp_path, case):
    fp = _source(tmp_path, [0, 1, 2], name="mine")
    group = zarr.open_group(fp, mode="a")
    if case == "not a zarr":
        os.rename(fp, str(tmp_path / "mine"))
        fp = str(tmp_path / "mine")
    elif case == "no group":
        group.create_dataset("labels_b", shape=(3, 8, 8), dtype="u4")
        del group["labels"]
    elif case == "group is a folder":
        del group["labels"]
        os.mkdir(os.path.join(fp, "labels"))
    elif case == "no raw":
        del group["raw"]
    else:
        _spoil(fp, case)
    before = _listing(tmp_path)

    problem = local_copy_problem(fp, "labels")

    assert problem
    assert _listing(tmp_path) == before
    if case in UNSUPPORTED_LABELS:
        assert problem.startswith("The label group labels in this zarr does not hold labels.")
    if case.startswith("no ") and case[3:] in PLACEMENT:
        assert problem.startswith("The raw group in this zarr does not say where the labels sit.")


NO_PLACEMENT = (
    "The raw group in this zarr does not say where the labels sit. It needs "
    "the window, sections and true_mag that PyReconstruct writes when it "
    "exports a series."
)


@pytest.mark.parametrize("z_size", ["usable", "NaN"])
@pytest.mark.parametrize("raw_error", [
    *(f"no {name}" for name in PLACEMENT), "sections a number",
])
def test_raw_that_cannot_place_the_labels_is_named_before_the_z_size(
    tmp_path, raw_error, z_size
):
    """The z size is checked before placing, but after raw's own fields."""
    fp = _source(tmp_path, [0, 1, 2], name="bad")
    if z_size == "NaN":
        _spoil(fp, "labels z size NaN, offset 0.0")
    if raw_error == "sections a number":
        zarr.open_group(fp, mode="a")["raw"].attrs["sections"] = 3
    else:
        _spoil(fp, raw_error)

    assert local_copy_problem(fp, "labels") == NO_PLACEMENT
    assert scan_source(fp, "labels") == ({}, False)


def test_an_offset_placing_cannot_divide_still_blames_raw(tmp_path):
    """A NaN z offset over a usable z size fails in placing, as it did."""
    fp = _source(tmp_path, [0, 1, 2], name="bad")
    zarr.open_group(fp, mode="a")["labels"].attrs["offset"] = [NAN, 0, 0]

    assert local_copy_problem(fp, "labels") == NO_PLACEMENT
    assert scan_source(fp, "labels") == ({}, False)


@pytest.mark.parametrize("case, labeled", [
    *((case, False) for case in UNSUPPORTED_LABELS),
    *((case, True) for case in UNSUPPORTED_LABELS),
    *((f"no {name}", False) for name in PLACEMENT),
])
def test_a_source_label_import_cannot_read_is_unreadable_never_no_labels(
    tmp_path, case, labeled
):
    """Selected with Set autoseg labels, or as the saved folder, it is not scanned."""
    fp = _source(tmp_path, [0, 1, 2], name="bad")
    _spoil(fp, case, labeled)
    assert scan_source(fp, "labels") == ({}, False)


def test_one_integer_channel_first_is_read_like_z_y_x(tmp_path):
    fp = _source(tmp_path, [0, 1, 2], name="channel")
    arr = _replace_labels(fp, (1, 3, 8, 8), "u4")
    arr[0, 0, 2, 2] = 6
    arr[0, 1] = 0

    assert local_copy_problem(fp, "labels") is None
    assert scan_source(fp, "labels") == ({0: LABELED, 1: NO_LABELS, 2: NO_LABELS}, True)


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs a folder this user cannot list",
)
def test_a_folder_that_cannot_be_listed_is_refused(tmp_path):
    fp = _source(tmp_path, [0, 1, 2], name="mine")
    os.chmod(fp, 0)
    try:
        assert local_copy_problem(fp, "labels") == "PyReconstruct cannot read this folder."
    finally:
        os.chmod(fp, 0o755)


def test_a_relative_folder_is_never_opened(tmp_path, monkeypatch):
    fp = "seg.zarr"
    # a folder by that name next to where PyReconstruct runs is not read
    monkeypatch.chdir(tmp_path)
    shutil.copytree(_source(tmp_path, [0, 1, 2], name="made"), tmp_path / fp)
    opened = []
    monkeypatch.setattr(
        label_presence.zarr, "open", lambda *a, **k: opened.append(a) or 1 / 0
    )
    assert scan_source(fp, "labels") == ({}, False)
    assert opened == []


def test_a_folder_picked_here_is_anchored_here(tmp_path):
    assert label_presence.anchored(os.path.abspath(str(tmp_path)))


#: (path rules, folder path, opened): what each kind of computer opens. A
#: path that leaves the drive or folder to whatever is current is not opened.
PATHS = [
    (PureWindowsPath, "D:\\data\\labels.zarr", True),
    (PureWindowsPath, "D:/data/labels.zarr", True),
    (PureWindowsPath, "\\\\server\\share\\labels.zarr", True),
    (PureWindowsPath, "//server/share/labels.zarr", True),
    (PureWindowsPath, "/data/labels.zarr", False),  # the current drive
    (PureWindowsPath, "\\data\\labels.zarr", False),
    (PureWindowsPath, "D:data\\labels.zarr", False),  # D:'s current folder
    (PureWindowsPath, "labels.zarr", False),
    (PurePosixPath, "/data/labels.zarr", True),
    (PurePosixPath, "C:\\data\\labels.zarr", False),
    (PurePosixPath, "D:/data/labels.zarr", False),
    (PurePosixPath, "labels.zarr", False),
]


@pytest.mark.parametrize("rules, fp, opened", PATHS)
def test_only_an_anchored_folder_is_opened(monkeypatch, rules, fp, opened):
    """The scan under each computer's path rules, whatever runs the test."""
    monkeypatch.setattr(label_presence, "PurePath", rules)
    calls = []
    monkeypatch.setattr(
        label_presence.zarr, "open", lambda *a, **k: calls.append(a[0]) or 1 / 0
    )
    assert scan_source(fp, "labels") == ({}, False)
    assert calls == ([fp] if opened else [])


# --- the Section list ----------------------------------------------------------


@pytest.fixture
def relinked(labels_list, local_series_settings):  # noqa: F811  (fixture)
    """The Section list of a series whose saved labels folder is missing here."""
    series = local_series_settings(labels_list.series)
    series.code = "LABELS"
    return labels_list


def _locate(widget, gui_dialogs, monkeypatch, fp, confirm=True):
    from PyReconstruct.modules.gui.table import section as section_module

    monkeypatch.setattr(
        section_module.FileDialog, "get", staticmethod(lambda *a, **k: fp)
    )
    if confirm:
        gui_dialogs.responses.append(([], True))
    widget.locateAutosegLabels()


def _show_column(widget):
    with user_action():
        widget.series.setOption("section_columns", [
            [name, True if name == "Autoseg labels" else shown]
            for name, shown in widget.series.getOption("section_columns")
        ])
    widget.createTable()


@pytest.mark.gui
def test_locate_displays_the_exact_folder_and_group_names(relinked, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    from PyReconstruct.modules.gui.dialog import QuickDialog

    saved, group, local = "/data/<b>run.zarr", "group<i>5", "/copy/<u>run.zarr"
    relinked.series.setAutosegLabelsSource(saved, group)
    with user_action():
        relinked.series.setAutosegLabelsLocalFolder(local)
    literal = []

    def inspect(parent, structure, title):
        dialog = QuickDialog(parent, structure, title)
        literal.extend(
            label.text() for label in dialog.findChildren(QLabel)
            if label.textFormat() == Qt.PlainText
        )
        dialog.close()
        return None, False

    monkeypatch.setattr(QuickDialog, "get", staticmethod(inspect))
    relinked.locateAutosegLabels()
    assert {saved, f"Label group: {group}", local} <= set(literal)


@pytest.mark.gui
def test_locate_keeps_markup_in_a_missing_group_name_literal(
    relinked, gui_dialogs, tmp_path, monkeypatch
):
    from PySide6.QtGui import QTextDocument

    group = "group<b>5 & 6"
    relinked.series.setAutosegLabelsSource(SAVED[0], group)
    _locate(relinked, gui_dialogs, monkeypatch, _source(tmp_path, _first(relinked.series)))
    notice = QTextDocument()
    notice.setHtml(gui_dialogs.notices[-1])
    assert notice.toPlainText() == f"This zarr has no label group named {group}."


@pytest.mark.gui
def test_locating_reads_the_copy_after_a_scan_of_the_missing_folder(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch
):
    from PyReconstruct.modules.gui.table import autoseg_labels

    widget = relinked
    series = widget.series
    snums = _first(series)
    gone = str(tmp_path / "sender" / "seg.zarr")
    series.setAutosegLabelsSource(gone, "labels")
    series.modified = False
    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    _show_column(widget)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    stale = widget.manager.autoseg_labels.worker.signals

    # a copy under another name: the folder is what the person picks
    mine = _source(tmp_path, snums, name="my_copy")
    _locate(widget, gui_dialogs, monkeypatch, mine)
    assert gui_dialogs.dialogs[-1] == "Locate Autoseg Labels"
    qtbot.waitUntil(lambda: len(held.calls) == 2, timeout=5000)
    assert [fp for fp, _ in held.calls] == [gone, mine]

    # the missing folder's scan answers, too late: its answer is dropped
    with qtbot.waitSignal(stale.finished, timeout=5000):
        held.release(0)
    assert set(_cells(widget).values()) == {"Checking..."}

    held.release(1)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    cells = _cells(widget)
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert series.autosegLabelsSource() == (gone, "labels")
    assert not series.modified
    assert not widget.mainwindow.modified

    # back to the saved folder, which is missing here
    with monkeypatch.context() as patch:
        patch.setattr(autoseg_labels, "scan_source", scan_source)
        widget.useSavedAutosegLabels()
        qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    assert set(_cells(widget).values()) == {UNREADABLE}
    assert series.autosegLabelsLocalFolder() is None
    assert not series.modified

    # a second press has nothing to do, nor has one with no labels saved
    widget.useSavedAutosegLabels()
    assert gui_dialogs.notices[-1] == (
        "The autoseg labels are already read from the saved location."
    )
    series.options["autoseg"] = {}
    widget.useSavedAutosegLabels()
    assert gui_dialogs.notices[-1] == "This series has no autoseg labels."
    assert not series._settingsStore().contains("LABELS", LOCAL_AUTOSEG_LABELS_KEY)


@pytest.mark.gui
@pytest.mark.parametrize("case", ["canceled", "no folder", "wrong group", "no source", "no code"])
def test_a_locate_that_does_not_finish_changes_nothing(
    relinked, gui_dialogs, tmp_path, monkeypatch, case
):
    widget = relinked
    series = widget.series
    store = series._settingsStore()
    mine = _source(tmp_path, _first(series), name="mine")
    if case == "no source":
        series.options["autoseg"] = {}
    else:
        series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels")
    if case == "no code":
        series.code = ""
    if case == "wrong group":
        series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels_b")
    series.modified = False
    file_options = json.dumps(series.options, sort_keys=True)
    asked = []
    from PyReconstruct.modules.gui.table import section as section_module

    monkeypatch.setattr(
        section_module.FileDialog, "get",
        staticmethod(lambda *a, **k: asked.append(a) or ("" if case == "no folder" else mine)),
    )
    if case != "canceled":
        gui_dialogs.responses.append(([], True))

    widget.locateAutosegLabels()

    assert _stored(store) == {}
    assert json.dumps(series.options, sort_keys=True) == file_options
    assert not series.modified and not widget.mainwindow.modified
    assert series.autosegLabelsLocalFolder() is None
    if case in ("canceled", "no source", "no code"):
        assert asked == []
    if case == "wrong group":
        assert gui_dialogs.notices[-1] == "This zarr has no label group named labels_b."
    if case in ("no source", "no code"):
        assert gui_dialogs.dialogs == []


@pytest.mark.gui
def test_oversized_spacing_finishes_the_scan_as_unreadable(relinked, tmp_path, qtbot):
    fp = _source(tmp_path, _first(relinked.series))
    _spoil(fp, "oversized spacing")
    relinked.series.setAutosegLabelsSource(fp, "labels")
    _show_column(relinked)
    qtbot.waitUntil(lambda: _settled(relinked), timeout=5000)
    assert set(_cells(relinked).values()) == {UNREADABLE}


@pytest.mark.gui
@pytest.mark.parametrize("case", [
    "plane", "five axes", "float channel", "no window", "no sections",
    "duration channel", "oversized spacing",
    "no rows", "one channel, no columns", "a section twice", "nested",
    "labels z size below 0", "rows below 0", "two chunk lengths", "chunk rows 0",
    "chunk separator", "chunks in folders, separator false", "one channel, columns below 0",
])
def test_a_refused_copy_keeps_the_copy_read_now(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch, case
):
    widget = relinked
    series = widget.series
    snums = _first(series)
    series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels")
    series.modified = False
    _show_column(widget)
    good = _source(tmp_path, snums, name="good")
    _locate(widget, gui_dialogs, monkeypatch, good)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    store = series._settingsStore()
    before = _stored(store)
    labels = widget.manager.autoseg_labels

    bad = _source(tmp_path, snums, name="bad")
    _spoil(bad, case)
    _locate(widget, gui_dialogs, monkeypatch, bad)

    assert gui_dialogs.notices[-1] == local_copy_problem(bad, "labels", series)
    assert _stored(store) == before
    assert labels.source() == (good, "labels")
    assert labels.done and labels.worker is None  # no scan started
    cells = _cells(widget)
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert not series.modified


def _in_group(fp, group):
    """Move fp's labels to the label group named group. Returns fp."""
    os.rename(os.path.join(fp, "labels"), os.path.join(fp, group))
    return fp


@pytest.mark.gui
def test_locate_names_the_group_whose_z_size_cannot_be_used(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch
):
    """The notice names the saved group and says whose z size is unusable."""
    widget = relinked
    series = widget.series
    snums = _first(series)
    group = "seg_v2"
    series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), group)
    series.modified = False
    _show_column(widget)
    good = _in_group(_source(tmp_path, snums, name="good"), group)
    _locate(widget, gui_dialogs, monkeypatch, good)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    store = series._settingsStore()
    before = _stored(store)
    labels = widget.manager.autoseg_labels

    for case in Z_SIZES:
        bad = _source(tmp_path, snums, name=case.replace(" ", "_").replace(",", ""))
        _spoil(bad, case)
        _in_group(bad, group)
        listing = _listing(tmp_path)
        _locate(widget, gui_dialogs, monkeypatch, bad)

        assert gui_dialogs.notices[-1] == _problem(case, group)
        assert _stored(store) == before
        assert labels.source() == (good, group)
        assert labels.done and labels.worker is None  # no scan started
        cells = _cells(widget)
        assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
        assert scan_source(bad, group) == ({}, False)
        assert _listing(tmp_path) == listing
    assert not series.modified


def _other_window(series, source=SAVED):
    """The same series code open in another window of this OS account."""
    return _series(series.code, series._settingsStore(), source)


@pytest.mark.gui
@pytest.mark.parametrize("change", [
    "located for this source", "located for another source", "reset", "located while saved",
])
def test_use_saved_after_another_window_changed_the_copy_removes_nothing(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch, change
):
    widget = relinked
    series = widget.series
    gone = str(tmp_path / "gone.zarr")
    series.setAutosegLabelsSource(gone, "labels")
    series.modified = False
    _show_column(widget)
    mine = _source(tmp_path, _first(series), name="mine")
    theirs = _source(tmp_path, _first(series), name="theirs")
    if change != "located while saved":
        _locate(widget, gui_dialogs, monkeypatch, mine)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    other = _other_window(series, (gone, "labels"))
    if change == "located for another source":
        other.setAutosegLabelsSource(str(tmp_path / "elsewhere.zarr"), "labels")
    if change == "reset":
        assert other.clearAutosegLabelsLocalFolder()
    else:
        other.setAutosegLabelsLocalFolder(theirs)
    store = series._settingsStore()
    before = _stored(store)

    widget.useSavedAutosegLabels()

    assert gui_dialogs.notices[-1] == (
        "The autoseg labels location changed in another window. Check it and try again."
    )
    assert _stored(store) == before
    # the list now reads the copy the store holds for this saved source
    here = theirs if change in ("located for this source", "located while saved") else gone
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    assert widget.manager.autoseg_labels.key == (here, "labels")
    assert not series.modified


# --- in PyReconstruct: a new series code ---------------------------------------


def _export(widget, monkeypatch, tmp_path):
    """List ▸ Export..., to a file; the Autoseg labels column by section."""
    from PyReconstruct.modules.gui.table import data_table

    fp = tmp_path / "sections.csv"
    monkeypatch.setattr(data_table.FileDialog, "get", staticmethod(lambda *a, **k: str(fp)))
    widget.export()
    with open(fp, newline="", encoding="utf-8") as f:
        header, *rows = list(csv.reader(f))
    col = header.index("Autoseg labels")
    return {int(row[0].split()[0]): row[col] for row in rows}


def _new_code(window, dialogs, monkeypatch, route, code):
    if route == "series code":
        # Series ▸ Series code ▸ Set series code
        dialogs.responses.append(([code], True))
        window.setSeriesCode()
        return
    from PyReconstruct.modules.gui.dialog.all_options import AllOptionsDialog

    def run(dialog):
        dialog.all_widgets["series_code"].inputs[0].widget.setText(code)
        return dialog.accept()

    # Series ▸ Options..., the series code
    monkeypatch.setattr(AllOptionsDialog, "exec", run)
    window.allOptions()


@pytest.mark.gui
@pytest.mark.parametrize("route", ["series code", "options"])
def test_a_new_series_code_reads_its_own_copy_with_the_columns_unchanged(
    main_window, main_window_dialogs, local_series_settings, tmp_path, qtbot,
    monkeypatch, route,
):
    from PyReconstruct.modules.gui.table import autoseg_labels

    window = main_window
    series = local_series_settings(window)
    series.code = "ONE"
    snums = _first(series)
    gone = str(tmp_path / "sender" / "seg.zarr")
    series.setAutosegLabelsSource(gone, "labels")
    mine = _source(tmp_path, snums, name="mine")
    series.setAutosegLabelsLocalFolder(mine)
    # in the file, so each code shows the same columns
    series.options["section_columns"] = [
        [name, True if name == "Autoseg labels" else shown]
        for name, shown in series.getOption("section_columns")
    ]
    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    widget = _labels_list(window)
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    stale = window.field.table_manager.autoseg_labels.worker.signals
    columns = series.getOption("section_columns")
    rebuilt = []
    real_recreate = widget.manager.recreateTable
    monkeypatch.setattr(
        widget.manager, "recreateTable", lambda t: rebuilt.append(t) or real_recreate(t)
    )

    # the code changes while the copy's scan runs
    _new_code(window, main_window_dialogs, monkeypatch, route, "TWO")
    assert series.code == "TWO"
    assert series.getOption("section_columns") == columns
    assert rebuilt == []  # the same layout: no list was rebuilt
    qtbot.waitUntil(lambda: len(held.calls) == 2, timeout=5000)
    assert [fp for fp, _ in held.calls] == [mine, gone]

    # the copy's scan answers late, for the old code: its answer is dropped
    with qtbot.waitSignal(stale.finished, timeout=5000):
        held.release(0)
    assert set(_cells(widget).values()) == {"Checking..."}
    held.release(1)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    assert set(_cells(widget).values()) == {UNREADABLE}
    exported = _export(widget, monkeypatch, tmp_path)
    assert [exported[s] for s in snums] == [UNREADABLE] * 3

    # back to the code the copy was located for
    _new_code(window, main_window_dialogs, monkeypatch, route, "ONE")
    qtbot.waitUntil(lambda: len(held.calls) == 3, timeout=5000)
    assert held.calls[2][0] == mine
    held.release(2)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    exported = _export(widget, monkeypatch, tmp_path)
    assert [exported[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert rebuilt == []


# --- in PyReconstruct: a recipient opens the series ------------------------------


def _account(monkeypatch):
    """Model an OS account: a settings store of its own for every series opened."""
    store = DictSettingsStore()
    monkeypatch.setattr(settings_store, "_DEFAULT_STORE", store)
    return store


def _labels_list(window):
    manager = window.field.table_manager
    manager.newTable("section")
    return manager.tables["section"][-1]


@pytest.mark.gui
def test_locate_shows_the_column_in_both_open_lists(
    main_window, main_window_dialogs, local_series_settings, tmp_path, qtbot
):
    series = local_series_settings(main_window)
    series.code = "LABELS"
    series.setAutosegLabelsSource(*SAVED)
    first, second = _labels_list(main_window), _labels_list(main_window)
    for widget in (first, second):
        assert "Autoseg labels" not in widget.horizontal_headers

    snums = _first(series)
    main_window_dialogs.responses.append(([], True))
    main_window_dialogs.file_responses.append(_source(tmp_path, snums))
    first.locateAutosegLabels()
    for widget in (first, second):
        assert "Autoseg labels" in widget.horizontal_headers
        qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
        assert _cells(widget)[snums[0]] == LABELED


@pytest.mark.gui
def test_refused_copies_leave_the_scan_the_lists_the_file_and_the_export(
    main_window, main_window_dialogs, series_jser, local_series_settings, tmp_path,
    qtbot, monkeypatch,
):
    from PyReconstruct.modules.gui.table import autoseg_labels
    from PyReconstruct.modules.gui.table import section as section_module

    # the Section list's own notice, which main_window_dialogs leaves alone
    monkeypatch.setattr(section_module, "notify", main_window_dialogs.notify)
    window = main_window
    series = local_series_settings(window)
    series.code = "KEEP"
    snums = _first(series)
    series.setAutosegLabelsSource(str(tmp_path / "sender" / "seg.zarr"), "labels")
    with user_action():
        series.setOption("section_columns", [
            [name, True if name == "Autoseg labels" else shown]
            for name, shown in series.getOption("section_columns")
        ])
    window.saveToJser()
    saved = series_jser.read_bytes()
    first, second = _labels_list(window), _labels_list(window)
    qtbot.waitUntil(lambda: _settled(first) and _settled(second), timeout=5000)

    # the good copy's scan is still running when the refused copies are picked
    held = _HeldScans()
    monkeypatch.setattr(autoseg_labels, "scan_source", held)
    good = _source(tmp_path, snums, name="good")
    main_window_dialogs.responses.append(([], True))
    main_window_dialogs.file_responses.append(good)
    first.locateAutosegLabels()
    qtbot.waitUntil(lambda: len(held.calls) == 1, timeout=5000)
    labels = window.field.table_manager.autoseg_labels
    worker = labels.worker
    store = series._settingsStore()
    chosen = _stored(store)

    for case in ("no rows", "one channel, no slices", "a section twice", "too few",
                 "labels z size below 0", "rows below 0", "chunk rows below 0"):
        bad = _source(tmp_path, snums, name=case.replace(" ", "_").replace(",", ""))
        _spoil(bad, case)
        main_window_dialogs.responses.append(([], True))
        main_window_dialogs.file_responses.append(bad)
        first.locateAutosegLabels()
        assert main_window_dialogs.notices[-1] == _problem(case)
        assert _stored(store) == chosen
        assert labels.source() == (good, "labels")
        assert labels.worker is worker and not labels.done
        assert len(held.calls) == 1  # no scan of the refused copy
        for widget in (first, second):
            assert set(_cells(widget).values()) == {"Checking..."}

    held.release(0)
    qtbot.waitUntil(lambda: _settled(first) and _settled(second), timeout=5000)
    for widget in (first, second):
        cells = _cells(widget)
        assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
        assert _export(widget, monkeypatch, tmp_path) == cells
    assert not series.modified
    assert not window.windowTitle().endswith("*")
    assert series_jser.read_bytes() == saved


@pytest.mark.gui
def test_a_damaged_grid_never_replaces_a_working_copy_and_reads_unreadable(
    main_window, main_window_dialogs, local_series_settings, tmp_path, qtbot,
    monkeypatch,
):
    from PyReconstruct.modules.gui.table import section as section_module

    dialogs = main_window_dialogs
    # the Section list's own notice, which main_window_dialogs leaves alone
    monkeypatch.setattr(section_module, "notify", dialogs.notify)
    series = local_series_settings(main_window)
    series.code = "GRID"
    series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels")
    snums = _first(series)
    first, second = _labels_list(main_window), _labels_list(main_window)

    def pick(widget, fp):  # List ▸ Locate autoseg labels on this computer...
        dialogs.responses.append(([], True))
        dialogs.file_responses.append(fp)
        widget.autoseglocate_act.trigger()

    def shown(expected):
        for widget in (first, second):
            qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
            cells = _cells(widget)
            assert [cells[s] for s in snums] == expected
            with monkeypatch.context() as patch:  # List ▸ Export...
                assert _export(widget, patch, tmp_path) == cells

    good = _source(tmp_path, snums, name="good")
    pick(first, good)
    shown([LABELED, NO_LABELS, NO_LABELS])
    store = series._settingsStore()
    chosen = _stored(store)

    for n, case in enumerate(GRIDS):
        bad = _source(tmp_path, snums, name=f"bad{n}")
        _spoil(bad, case)
        before = _listing(bad)
        pick(second if n % 2 else first, bad)
        assert dialogs.notices[-1] == _problem(case)
        assert _stored(store) == chosen
        assert series.autosegLabelsReadSource() == (good, "labels")
        assert _listing(bad) == before
        shown([LABELED, NO_LABELS, NO_LABELS])

    # the copy in use is damaged later: List ▸ Refresh reads it as Unreadable
    _damage(good, "shape", [3, -1, 8])
    for widget in (first, second):
        widget.refresh_act.trigger()
    shown([UNREADABLE] * 3)
    assert _stored(store) == chosen

    # List ▸ Set autoseg labels... refuses a damaged zarr: the series keeps its source
    saved = (series.autosegLabelsSource(), series.modified, main_window.windowTitle())
    for case in ("two chunk lengths", "chunk separator", "chunks in folders, separator empty"):
        bad = _source(tmp_path, snums, name=case.replace(" ", "_").replace(",", ""))
        _spoil(bad, case)
        dialogs.responses.append((["labels"], True))
        dialogs.file_responses.append(bad)
        first.autosegsource_act.trigger()
        assert dialogs.notices[-1] == _problem(case)
        assert (
            series.autosegLabelsSource(), series.modified, main_window.windowTitle()
        ) == saved
        assert series.autosegLabelsReadSource() == (good, "labels")
        assert _stored(store) == chosen
        shown([UNREADABLE] * 3)


@pytest.mark.gui
@pytest.mark.parametrize("case", GRIDS)
def test_a_saved_source_with_a_damaged_grid_finishes_unreadable(
    relinked, tmp_path, qtbot, case
):
    fp = _source(tmp_path, _first(relinked.series))
    _spoil(fp, case)
    relinked.series.setAutosegLabelsSource(fp, "labels")
    _show_column(relinked)
    qtbot.waitUntil(lambda: _settled(relinked), timeout=5000)
    assert set(_cells(relinked).values()) == {UNREADABLE}


@pytest.mark.gui
def test_a_false_separator_over_folders_never_shows_no_labels_after_reopening(
    main_window, main_window_dialogs, series_jser, tmp_path, qtbot, monkeypatch
):
    """The copy in use keeps its chunks in folders; false separators reach it two ways."""
    from PyReconstruct.modules.gui.table import section as section_module

    window, dialogs = main_window, main_window_dialogs
    # the Section list's own notice, which main_window_dialogs leaves alone
    monkeypatch.setattr(section_module, "notify", dialogs.notify)
    store = _account(monkeypatch)
    window.series.setAutosegLabelsSource(str(tmp_path / "gone.zarr"), "labels")
    window.saveToJser()
    saved = series_jser.read_bytes()
    code = window.series.code
    snums = _first(window.series)
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    shutil.copy(series_jser, other)
    lists = [_labels_list(window), _labels_list(window)]

    def shown(expected):
        for widget in lists:
            qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
            cells = _cells(widget)
            assert [cells[s] for s in snums] == expected
            with monkeypatch.context() as patch:  # List ▸ Export...
                assert _export(widget, patch, tmp_path) == cells

    def chosen():
        return json.loads(store.value(code, LOCAL_AUTOSEG_LABELS_KEY, str))["local"]

    def reopen():  # closed without saving, and opened again
        window.openSeries(jser_fp=str(other))
        window.openSeries(jser_fp=str(series_jser), query_prev=False)
        lists[:] = [_labels_list(window), _labels_list(window)]

    def pick(fp):  # List ▸ Locate autoseg labels on this computer...
        dialogs.responses.append(([], True))
        dialogs.file_responses.append(fp)
        lists[1].autoseglocate_act.trigger()

    good = _source(tmp_path, snums, name="good")
    _in_folders(good)
    pick(good)
    shown([LABELED, NO_LABELS, NO_LABELS])
    assert chosen() == good

    # A damaged separator must not replace the working copy.
    for name, value in FALSE_SEPARATORS.items():
        bad = _source(tmp_path, snums, name=f"bad {name}")
        _in_folders(bad)
        _damage(bad, "dimension_separator", value)
        before = _listing(bad)
        pick(bad)
        assert dialogs.notices[-1] == _problem(f"chunks in folders, separator {name}")
        assert chosen() == good
        assert _listing(bad) == before
        shown([LABELED, NO_LABELS, NO_LABELS])
    reopen()
    shown([LABELED, NO_LABELS, NO_LABELS])
    assert chosen() == good

    # the copy in use is damaged on disk: List ▸ Refresh, then reopened
    meta = os.path.join(good, "labels", ".zarray")
    with open(meta, encoding="utf-8") as f:
        written = f.read()
    for value in (None, False, ""):
        _damage(good, "dimension_separator", value)
        for widget in lists:
            widget.refresh_act.trigger()
        shown([UNREADABLE] * 3)
        reopen()
        shown([UNREADABLE] * 3)
        assert chosen() == good

    # written back, List ▸ Refresh reads the labels again
    with open(meta, "w", encoding="utf-8") as f:
        f.write(written)
    lists[0].refresh_act.trigger()
    shown([LABELED, NO_LABELS, NO_LABELS])
    assert chosen() == good
    assert not window.series.modified
    assert dialogs.save_prompts == 0
    assert series_jser.read_bytes() == saved


@pytest.mark.gui
def test_a_recipient_locates_the_labels_without_changing_the_series_file(
    main_window, main_window_dialogs, series_jser, tmp_path, qtbot, monkeypatch
):
    window = main_window
    sender = _account(monkeypatch)
    snums = _first(window.series)
    gone = str(tmp_path / "sender" / "seg.zarr")
    window.series.setAutosegLabelsSource(gone, "labels")
    window.saveToJser()
    saved = series_jser.read_bytes()
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    shutil.copy(series_jser, other)

    # the recipient opens the series in an account of their own
    recipient = _account(monkeypatch)
    window.openSeries(jser_fp=str(other))
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    code = window.series.code
    with user_action():
        window.series.setOption("section_columns", [
            [name, True if name == "Autoseg labels" else shown]
            for name, shown in window.series.getOption("section_columns")
        ])
    first, second = _labels_list(window), _labels_list(window)
    qtbot.waitUntil(lambda: _settled(first) and _settled(second), timeout=5000)
    assert set(_cells(first).values()) == {UNREADABLE}

    mine = _source(tmp_path, snums, name="recipient")
    main_window_dialogs.responses.append(([], True))
    main_window_dialogs.file_responses.append(mine)
    first.locateAutosegLabels()

    qtbot.waitUntil(lambda: _settled(first) and _settled(second), timeout=5000)
    for widget in (first, second):
        cells = _cells(widget)
        assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]
    assert not window.series.modified
    assert not window.windowTitle().endswith("*")
    assert json.loads(recipient.value(code, LOCAL_AUTOSEG_LABELS_KEY, str))["local"] == mine

    # closed without saving, and opened again in the same account
    window.openSeries(jser_fp=str(other))
    assert main_window_dialogs.save_prompts == 0
    assert series_jser.read_bytes() == saved
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    assert window.series.autosegLabelsSource() == (gone, "labels")
    reopened = _labels_list(window)
    qtbot.waitUntil(lambda: _settled(reopened), timeout=5000)
    cells = _cells(reopened)
    assert [cells[s] for s in snums] == [LABELED, NO_LABELS, NO_LABELS]

    # the sender's account, and anyone else's, still reads the saved folder
    for account in (sender, DictSettingsStore()):
        assert not account.contains(code, LOCAL_AUTOSEG_LABELS_KEY)
    _account(monkeypatch)
    window.openSeries(jser_fp=str(other))
    window.openSeries(jser_fp=str(series_jser), query_prev=False)
    assert window.series.autosegLabelsReadSource() == (gone, "labels")
    assert series_jser.read_bytes() == saved
