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
import json
import os
import shutil
import sys

import pytest
import zarr

from PyReconstruct.modules.backend import settings_store
from PyReconstruct.modules.backend.autoseg import label_presence
from PyReconstruct.modules.backend.autoseg.label_presence import (
    LABELED,
    NO_LABELS,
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


@pytest.mark.parametrize("case", [
    "not a zarr", "no group", "group is a folder", "float", "two channels", "no raw",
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
    elif case == "float":
        del group["labels"]
        group.create_dataset("labels", shape=(3, 8, 8), dtype="f4")
    elif case == "two channels":
        del group["labels"]
        group.create_dataset("labels", shape=(2, 3, 8, 8), dtype="u4")
    elif case == "no raw":
        del group["raw"]
    before = _listing(tmp_path)

    problem = local_copy_problem(fp, "labels")

    assert problem
    assert _listing(tmp_path) == before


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


@pytest.mark.parametrize("fp", ["seg.zarr", "C:\\data\\seg.zarr"])
def test_a_folder_that_is_not_absolute_here_is_never_opened(tmp_path, monkeypatch, fp):
    if os.path.isabs(fp):
        pytest.skip("absolute on this platform")
    # a folder by that name next to where PyReconstruct runs is not read
    monkeypatch.chdir(tmp_path)
    shutil.copytree(_source(tmp_path, [0, 1, 2], name="made"), tmp_path / fp)
    opened = []
    monkeypatch.setattr(
        label_presence.zarr, "open", lambda *a, **k: opened.append(a) or 1 / 0
    )
    assert scan_source(fp, "labels") == ({}, False)
    assert opened == []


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
