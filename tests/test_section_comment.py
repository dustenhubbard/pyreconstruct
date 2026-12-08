"""A comment on each section, shown in the Section list's Comment column (#1273).

The key is optional: written only when a section has a comment, never
back-filled, so a series without comments keeps its bytes. These tests hold it
through the three ways a section's data reaches the series (a Section, the
large-series row reader, and the local store's open), through a .jser save and
reopen, and through the shipped readers that do not know it. Then the list:
double-click edits a Comment cell and goes to the section anywhere else, and a
comment can be set on a locked section.
"""
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.constants import OPTIONAL_SECTION_KEYS, SECTION_KEYS
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.section import Section
from PyReconstruct.modules.datatypes.section_rows import SectionRows

from tests.test_jser_schema_version import _extract_old_reader
from tests.test_section_list_real_widget import select_rows

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "parity_series.jser"
NOTE = "Fold at the top edge; trace d04ax05 by hand"


def _open(fp) -> Series:
    series = Series.openJser(str(fp), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


@pytest.fixture
def jser(tmp_path):
    destination = tmp_path / "comment.jser"
    shutil.copyfile(FIXTURE, destination)
    return destination


def _set_comment(series, snum, text):
    section = series.loadSection(snum)
    section.comment = text
    section.save()


def _saved_sections(fp) -> list:
    return json.loads(Path(fp).read_bytes())["sections"]


# --------------------------------------------------------------------------
# the key
# --------------------------------------------------------------------------

def test_the_comment_key_is_optional_and_sorts_after_the_nine():
    assert OPTIONAL_SECTION_KEYS[0] == "comment"
    assert "comment" not in SECTION_KEYS
    # never back-filled
    assert "comment" not in Section.getEmptyDict()

    d = {"comment": NOTE, "brightness": -2, **Section.getEmptyDict()}
    Section.updateJSON(d, 0)
    assert list(d)[len(SECTION_KEYS):] == ["comment", "brightness"]


def test_a_comment_round_trips_through_a_saved_jser(jser):
    series = _open(jser)
    try:
        _set_comment(series, 1, NOTE)
        assert series.data["sections"][1]["comment"] == NOTE
        series.saveJser()
    finally:
        series.close()

    saved = _saved_sections(jser)
    assert saved[1]["comment"] == NOTE
    assert "comment" not in saved[0] and "comment" not in saved[2]

    again = _open(jser)
    try:
        assert again.data["sections"][1]["comment"] == NOTE
        assert again.data["sections"][0]["comment"] == ""
        assert again.loadSection(1).comment == NOTE
    finally:
        again.close()


def test_a_section_without_a_comment_writes_exactly_the_nine_keys(jser):
    """Every section loaded and saved, and not one grows the key. A load and save
    can rewrite a fixture's coordinate rounding, so the bytes compared are two
    saves of the same state, and the keys are compared to the writer's nine."""
    series = _open(jser)
    try:
        for snum in sorted(series.sections):
            section = series.loadSection(snum)
            assert list(section.getDict()) == list(SECTION_KEYS)
            section.save()
        series.saveJser()
        first = Path(jser).read_bytes()
        series.saveJser()
    finally:
        series.close()

    assert Path(jser).read_bytes() == first
    assert all(list(s) == list(SECTION_KEYS) for s in _saved_sections(jser) if s)


def test_clearing_a_comment_removes_the_key(jser):
    series = _open(jser)
    try:
        _set_comment(series, 2, NOTE)
        series.saveJser()
        _set_comment(series, 2, "")
        series.saveJser()
    finally:
        series.close()

    assert "comment" not in _saved_sections(jser)[2]


def test_the_large_series_row_reader_carries_the_comment():
    data = Section.getEmptyDict()
    assert SectionRows(4, data, None).comment == ""
    data["comment"] = NOTE
    assert SectionRows(4, data, None).comment == NOTE


def test_an_open_from_the_local_store_carries_the_comment(jser, monkeypatch, tmp_path):
    from PyReconstruct.modules.datatypes import hybrid_store, store_open
    from tests.test_store_open import _built_sections

    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")

    first = _open(jser)
    try:
        _set_comment(first, 1, NOTE)
        first.saveJser()
    finally:
        first.close()

    built = _built_sections(monkeypatch)
    second = _open(jser)
    try:
        # opened from the store: no section was built to fill the list
        assert built == []
        assert second.data.data["sections"][1]["comment"] == NOTE
        assert second.data.data["sections"][0]["comment"] == ""
    finally:
        second.close()


# --------------------------------------------------------------------------
# the shipped readers that do not know the key
# --------------------------------------------------------------------------

_OLD_READER_DRIVER = '''\
"""Open a .jser with this extracted build, load and save one section, save."""
import json, os, sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import PyReconstruct
from PyReconstruct.modules.datatypes.series import Series

jser_fp, result_fp, loaded = sys.argv[1], sys.argv[2], int(sys.argv[3])

series = Series.openJser(jser_fp)
series.loadSection(loaded).save()
series.saveJser()
series.close()

with open(jser_fp, "rb") as f:
    doc = json.loads(f.read())
with open(result_fp, "w", encoding="utf-8") as f:
    json.dump({"package": PyReconstruct.__file__, "sections": doc["sections"]}, f)
'''


@pytest.mark.parametrize("tag", ["v1.21.0", "v1.25.0"])
def test_a_shipped_build_opens_it_and_drops_the_comment_only_where_it_saves(tag, jser, tmp_path, monkeypatch):
    """Run, not asserted: the shipped reader opens a file with comments. It keeps
    the comment on a section it never loads, and drops it from a section it
    loads and saves (`docs/JSER_FORMAT.md` section 3 says so)."""
    series = _open(jser)
    try:
        _set_comment(series, 0, "kept: never loaded")
        _set_comment(series, 1, "lost: loaded and saved")
        series.saveJser()
    finally:
        series.close()

    import tests.test_jser_schema_version as schema_version
    monkeypatch.setattr(schema_version, "OLD_READER_TAG", tag)
    old_reader = _extract_old_reader(tmp_path)
    driver = old_reader / "_section_comment_roundtrip.py"
    driver.write_text(_OLD_READER_DRIVER, encoding="utf-8")

    result_fp = tmp_path / "result.json"
    proc = subprocess.run(
        [sys.executable, driver.name, str(jser), str(result_fp), "1"],
        cwd=str(old_reader),
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True,
    )
    assert proc.returncode == 0, (
        f"the {tag} reader failed on a file with comments:\n"
        f"{proc.stderr.decode('utf-8', 'replace')[-4000:]}"
    )
    result = json.loads(result_fp.read_text())
    assert str(old_reader) in result["package"]

    sections = result["sections"]
    assert sections[0]["comment"] == "kept: never loaded"
    assert "comment" not in sections[1]


# --------------------------------------------------------------------------
# the Section list
# --------------------------------------------------------------------------

pytest_gui = pytest.mark.gui


def _show_comment_column(widget):
    columns = [
        (name, True if name == "Comment" else shown)
        for name, shown in widget.series.getOption("section_columns")
    ]
    widget.series.setOption("section_columns", columns)
    widget.createTable()


def _row_of(widget, snum) -> int:
    for row in range(widget.table.rowCount()):
        if int(widget.table.item(row, 0).text().split()[0]) == snum:
            return row
    raise AssertionError(f"no row for section {snum}")


def _col_of(widget, name) -> int:
    for col in range(widget.table.columnCount()):
        if widget.columnName(col) == name:
            return col
    raise AssertionError(f"no {name} column")


def _double_click(widget, item):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    point = QPointF(widget.table.visualItemRect(item).center())
    event = QMouseEvent(
        QEvent.Type.MouseButtonDblClick, point, point,
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    widget.mouseDoubleClickEvent(event)


@pytest_gui
def test_the_comment_column_is_off_until_turned_on(section_table):
    assert ["Comment", False] in [list(c) for c in section_table.series.getOption("section_columns")]
    assert "Comment" not in section_table.horizontal_headers
    _show_comment_column(section_table)
    assert section_table.getHeaders()[-1] == "Comment"


@pytest_gui
def test_double_click_edits_a_comment_cell_and_goes_to_the_section_elsewhere(section_table, monkeypatch):
    widget = section_table
    _show_comment_column(widget)
    edited, found = [], []
    monkeypatch.setattr(widget.table, "editItem", edited.append)
    monkeypatch.setattr(widget, "findSection", lambda *a, **k: found.append(True))

    snum = sorted(widget.series.sections)[1]
    row = _row_of(widget, snum)
    comment_cell = widget.table.item(row, _col_of(widget, "Comment"))
    _double_click(widget, comment_cell)
    assert edited == [comment_cell]
    assert found == []

    _double_click(widget, widget.table.item(row, _col_of(widget, "Thickness")))
    assert found == [True]
    assert edited == [comment_cell]


@pytest_gui
def test_typing_in_a_comment_cell_saves_it_on_a_locked_section(section_table):
    widget = section_table
    _show_comment_column(widget)
    snum = sorted(widget.series.sections)[2]
    assert widget.series.data["sections"][snum]["locked"]  # the fixture ships locked

    widget.table.item(_row_of(widget, snum), _col_of(widget, "Comment")).setText(f"  {NOTE} ")

    assert widget.series.loadSection(snum).comment == NOTE
    assert widget.series.data["sections"][snum]["comment"] == NOTE
    # the comment did not run the lock toggle
    assert widget.series.loadSection(snum).align_locked
    assert widget.mainwindow.field.reload_count == 1
    assert widget.mainwindow.modified


@pytest_gui
def test_edit_comment_sets_one_comment_on_every_selected_section(section_table, monkeypatch):
    widget = section_table
    numbers = sorted(widget.series.sections)[:2]
    select_rows(widget.table, [_row_of(widget, n) for n in numbers])
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.table.section.QInputDialog.getText",
        lambda *args, **kwargs: (NOTE, True),
    )

    widget.editComment()

    for snum in numbers:
        assert widget.series.loadSection(snum).comment == NOTE
    assert widget.manager.updated_sections[-1] == numbers


@pytest_gui
def test_a_cancelled_edit_comment_changes_nothing(section_table, monkeypatch):
    widget = section_table
    snum = sorted(widget.series.sections)[0]
    select_rows(widget.table, [_row_of(widget, snum)])
    before = Path(widget.series.loadSection(snum).filepath).read_bytes()
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.table.section.QInputDialog.getText",
        lambda *args, **kwargs: (NOTE, False),
    )

    widget.editComment()

    assert Path(widget.series.loadSection(snum).filepath).read_bytes() == before
    assert widget.mainwindow.field.reload_count == 0


@pytest_gui
def test_the_lock_checkbox_still_locks_with_the_comment_column_shown(unlocked_section_table):
    from PySide6.QtCore import Qt

    widget = unlocked_section_table
    _show_comment_column(widget)
    snum = sorted(widget.series.sections)[0]
    widget.table.item(_row_of(widget, snum), _col_of(widget, "Locked")).setCheckState(Qt.CheckState.Checked)

    assert widget.series.loadSection(snum).align_locked
    assert widget.series.loadSection(snum).comment == ""


@pytest_gui
def test_the_list_export_writes_the_comment_column(section_table):
    widget = section_table
    snum = sorted(widget.series.sections)[0]
    widget.setComments(NOTE, section_numbers=[snum])
    _show_comment_column(widget)

    out = io.StringIO()
    widget._writeCsv(out)
    lines = out.getvalue().splitlines()

    assert lines[0].split(",")[-1] == "Comment"
    assert lines[1 + _row_of(widget, snum)].endswith(NOTE)
