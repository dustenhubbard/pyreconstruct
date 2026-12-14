"""List ▸ Set autoseg labels checks a label group before saving it in the series.

Set and Locate check the folder and group metadata before the scan reads
the label data. If the check fails, Set explains why and leaves the saved
source, local copy, column visibility, scan and both modified flags alone.
"""
import html
import json
import os
import sys

import pytest
import zarr

from PyReconstruct.modules.backend.autoseg.label_presence import (
    LABELED,
    NO_LABELS,
    local_copy_problem,
)
from PyReconstruct.modules.constants.settings_domain import user_action
from tests.test_autoseg_labels_column import (  # noqa: F401  (fixture)
    _cells,
    _first,
    _settled,
    _source,
    labels_list,
)
from tests.test_autoseg_labels_relink import (  # noqa: F401  (fixture)
    _locate,
    _show_column,
    _spoil,
    _stored,
    relinked,
)

pytestmark = pytest.mark.gui


def _pick(widget, gui_dialogs, monkeypatch, fp, group=None):
    """List ▸ Set autoseg labels on folder fp, choosing group if one is given."""
    from PyReconstruct.modules.gui.table import section as section_module

    monkeypatch.setattr(
        section_module.FileDialog, "get", staticmethod(lambda *a, **k: fp)
    )
    if group is not None:
        gui_dialogs.responses.append(([group], True))
    widget.setAutosegSource()


def _state(widget):
    """Everything a refused pick must leave as it was."""
    series = widget.series
    labels = widget.manager.autoseg_labels
    return {
        "file options": json.dumps(series.options, sort_keys=True),
        "series modified": series.modified,
        "window modified": widget.mainwindow.modified,
        "settings": _stored(series._settingsStore()),
        "saved": series.autosegLabelsSource(),
        "read": series.autosegLabelsReadSource(),
        "columns": series.getOption("section_columns"),
        "scanned": labels.source(),
        "headers": widget.getHeaders(),
        "cells": _cells(widget) if "Autoseg labels" in widget.getHeaders() else None,
    }


def _break(fp, case):
    """Make the folder or group metadata fail the picker check."""
    if case == "no raw":
        del zarr.open_group(fp, mode="a")["raw"]
    elif case == "unreadable":
        with open(os.path.join(fp, "labels", ".zarray"), "w", encoding="utf-8") as f:
            f.write("{not json")
    else:
        _spoil(fp, case)


@pytest.fixture
def working(relinked, tmp_path, qtbot):  # noqa: F811  (fixture)
    """The Section list showing a saved source that reads, and that source."""
    widget = relinked
    good = _source(tmp_path, _first(widget.series), name="good")
    widget.series.setAutosegLabelsSource(good, "labels")
    _show_column(widget)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    return widget, good


REFUSED = [
    "float", "two channels", "plane", "no rows", "rows below 0", "a section twice",
    "labels z size below 0", "no window", "no sections", "no raw", "unreadable",
]


@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "already modified"])
@pytest.mark.parametrize("case", REFUSED)
def test_a_group_the_column_cannot_read_keeps_the_saved_source(
    working, gui_dialogs, tmp_path, monkeypatch, case, dirty
):
    widget, good = working
    series = widget.series
    series.modified = widget.mainwindow.modified = dirty
    labels = widget.manager.autoseg_labels
    before = _state(widget)
    assert before["cells"][_first(series)[0]] == LABELED
    bad = _source(tmp_path, _first(series), name="bad")
    _break(bad, case)
    problem = local_copy_problem(bad, "labels", series)
    assert problem

    _pick(widget, gui_dialogs, monkeypatch, bad, "labels")

    assert gui_dialogs.dialogs == ["Autoseg Labels"]
    assert gui_dialogs.notices == [problem]
    assert _state(widget) == before
    assert labels.done and labels.worker is None  # no scan started
    assert series.autosegLabelsSource() == (good, "labels")


def test_the_group_chosen_is_the_one_checked(working, gui_dialogs, tmp_path, qtbot, monkeypatch):
    widget, _ = working
    series = widget.series
    snums = _first(series)
    both = _source(tmp_path, snums, name="both")
    group = zarr.open_group(both, mode="a")
    floats = group.create_dataset("labels_f", shape=(3, 8, 8), chunks=(1, 4, 4), dtype="f4")
    floats.attrs.update(resolution=[50, 2, 2])
    later = group.create_dataset("labels_z", shape=(3, 8, 8), chunks=(1, 4, 4), dtype="u4")
    later[2, 0, 0] = 5
    later.attrs.update(resolution=[50, 2, 2])
    series.modified = widget.mainwindow.modified = False
    before = _state(widget)

    _pick(widget, gui_dialogs, monkeypatch, both, "labels_f")

    assert gui_dialogs.notices == [
        "The label group labels_f in this zarr does not hold labels. "
        "PyReconstruct reads integer labels saved as (z, y, x) or (1, z, y, x)."
    ]
    assert _state(widget) == before

    _pick(widget, gui_dialogs, monkeypatch, both, "labels_z")

    assert len(gui_dialogs.notices) == 1
    assert series.autosegLabelsSource() == (both, "labels_z")
    assert series.modified and widget.mainwindow.modified
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    cells = _cells(widget)
    assert [cells[s] for s in snums] == [NO_LABELS, NO_LABELS, LABELED]


def test_with_no_source_saved_a_refused_group_saves_none(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch  # noqa: F811  (fixture)
):
    widget = relinked
    widget.manager.recreateTable = lambda table: table.createTable()
    series = widget.series
    series.modified = widget.mainwindow.modified = False
    before = _state(widget)
    assert before["saved"] is None and before["cells"] is None
    bad = _source(tmp_path, _first(series), name="bad")
    _break(bad, "no sections")

    _pick(widget, gui_dialogs, monkeypatch, bad, "labels")

    assert gui_dialogs.notices == [local_copy_problem(bad, "labels", series)]
    assert _state(widget) == before  # the column is still off

    good = _source(tmp_path, _first(series), name="good")
    _pick(widget, gui_dialogs, monkeypatch, good, "labels")

    assert series.autosegLabelsSource() == (good, "labels")
    assert series.modified and widget.mainwindow.modified
    assert "Autoseg labels" in widget.getHeaders()
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    assert _cells(widget)[_first(series)[0]] == LABELED


def test_a_refused_group_keeps_the_copy_located_on_this_computer(
    relinked, gui_dialogs, tmp_path, qtbot, monkeypatch  # noqa: F811  (fixture)
):
    widget = relinked
    series = widget.series
    gone = str(tmp_path / "sender" / "seg.zarr")
    mine = _source(tmp_path, _first(series), name="mine")
    series.setAutosegLabelsSource(gone, "labels")
    with user_action():
        series.setAutosegLabelsLocalFolder(mine)
    series.modified = widget.mainwindow.modified = False
    _show_column(widget)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    before = _state(widget)
    assert before["read"] == (mine, "labels")
    assert before["cells"][_first(series)[0]] == LABELED
    bad = _source(tmp_path, _first(series), name="bad")
    _break(bad, "float")

    _pick(widget, gui_dialogs, monkeypatch, bad, "labels")

    assert gui_dialogs.notices == [local_copy_problem(bad, "labels", series)]
    assert _state(widget) == before


@pytest.mark.skipif(sys.platform == "win32", reason="a Windows folder name cannot hold <")
def test_a_group_name_with_markup_is_shown_as_written(
    working, gui_dialogs, tmp_path, monkeypatch
):
    from PySide6.QtGui import QTextDocument

    widget, _ = working
    name = "labels<b>5 & 6"
    bad = _source(tmp_path, _first(widget.series), name="bad")
    group = zarr.open_group(bad, mode="a")
    group.create_dataset(name, shape=(3, 8, 8), chunks=(1, 4, 4), dtype="f4")
    problem = local_copy_problem(bad, name, widget.series)
    assert name in problem
    before = _state(widget)

    _pick(widget, gui_dialogs, monkeypatch, bad, name)

    assert gui_dialogs.notices == [f'<p style="white-space: pre-wrap">{html.escape(problem)}</p>']
    notice = QTextDocument()
    notice.setHtml(gui_dialogs.notices[-1])
    assert notice.toPlainText() == problem
    notice.setTextWidth(360)
    assert notice.idealWidth() <= notice.textWidth()
    assert _state(widget) == before


@pytest.mark.parametrize("picker", ["set", "locate"])
def test_the_refusal_shows_the_literal_group_name_with_html_entities(
    relinked, gui_dialogs, tmp_path, monkeypatch, qtbot, picker  # noqa: F811  (fixture)
):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QMessageBox

    widget = relinked
    name = "x&lt;5 &amp; 6"
    sections = _first(widget.series)
    good = _source(tmp_path, sections, name="good")
    bad = _source(tmp_path, sections, name="bad", labels_dtype="f4")
    for folder in (good, bad):
        os.rename(os.path.join(folder, "labels"), os.path.join(folder, name))
    widget.series.setAutosegLabelsSource(good, name)
    _show_column(widget)
    qtbot.waitUntil(lambda: _settled(widget), timeout=5000)
    before = _state(widget)
    assert before["cells"][sections[0]] == LABELED

    if picker == "set":
        _pick(widget, gui_dialogs, monkeypatch, bad, name)
    else:
        _locate(widget, gui_dialogs, monkeypatch, bad)

    assert _state(widget) == before
    problem = local_copy_problem(bad, name, widget.series)
    assert name in problem
    # Inspect the rendered name. The message text alone can be correct
    # even when Qt displays a different name.
    notice, = gui_dialogs.notices
    box = QMessageBox()
    box.setText(notice)
    label = box.findChild(QLabel, "qt_msgbox_label")
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    label.setSelection(problem.index(name), len(name))
    assert label.selectedText() == name


def test_a_folder_that_cannot_be_listed_is_refused(working, gui_dialogs, tmp_path, monkeypatch):
    from PyReconstruct.modules.gui.table import section as section_module

    widget, _ = working
    locked = _source(tmp_path, _first(widget.series), name="locked")

    def refuse(fp):
        raise PermissionError(13, "Permission denied", fp)

    monkeypatch.setattr(section_module, "label_groups", refuse)
    before = _state(widget)

    _pick(widget, gui_dialogs, monkeypatch, locked, "labels")

    assert gui_dialogs.notices == ["PyReconstruct cannot read this folder."]
    assert gui_dialogs.dialogs == []
    assert _state(widget) == before


def test_a_refused_group_is_not_saved_in_the_file(
    working, gui_dialogs, tmp_path, monkeypatch, series_jser
):
    from PyReconstruct.modules.datatypes import Series

    widget, good = working
    series = widget.series
    series.saveJser()
    bad = _source(tmp_path, _first(series), name="bad")
    _break(bad, "no raw")

    _pick(widget, gui_dialogs, monkeypatch, bad, "labels")
    series.saveJser()

    reopened = Series.openJser(str(series_jser))
    try:
        assert reopened.autosegLabelsSource() == (good, "labels")
    finally:
        reopened.close()
