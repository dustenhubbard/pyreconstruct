"""Why an autosegmentation skipped a section, in the Section list (#1275).

The pipeline that makes an autosegmented series writes an optional
`autoseg_skipped` reason into each section it skipped. PyReconstruct never
sets it: these tests hold that a file carrying it opens with the reason, keeps
it through a save (a section loaded and saved included), and carries it through
the three ways a section's data reaches the series. Then the list: the column
is off until turned on, shows the reason on a skipped section and nothing on the
rest, cannot be typed into, and goes into the list's export.
"""
import io
import json
import shutil
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.constants import OPTIONAL_SECTION_KEYS, SECTION_KEYS
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.section import Section, skipReason
from PyReconstruct.modules.datatypes.section_rows import SectionRows

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "parity_series.jser"
REASON = "copy of section 20"


def _open(fp) -> Series:
    series = Series.openJser(str(fp), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


def _saved_sections(fp) -> list:
    return json.loads(Path(fp).read_bytes())["sections"]


def _write_reasons(fp, reasons):
    """Add reasons to a .jser the way the pipeline does: in the file itself."""
    doc = json.loads(Path(fp).read_bytes())
    for snum, reason in reasons.items():
        doc["sections"][snum]["autoseg_skipped"] = reason
    Path(fp).write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture
def jser(tmp_path):
    destination = tmp_path / "skipped.jser"
    shutil.copyfile(FIXTURE, destination)
    _write_reasons(destination, {1: REASON})
    return destination


# --------------------------------------------------------------------------
# the key
# --------------------------------------------------------------------------

def test_the_key_is_optional_and_sorts_after_the_other_optional_keys():
    assert OPTIONAL_SECTION_KEYS == ("comment", "tform_changed", "autoseg_skipped")
    assert "autoseg_skipped" not in SECTION_KEYS
    assert "autoseg_skipped" not in Section.getEmptyDict()

    d = {"autoseg_skipped": REASON, "brightness": -2, "comment": "a note", **Section.getEmptyDict()}
    Section.updateJSON(d, 0)
    assert list(d)[len(SECTION_KEYS):] == ["comment", "autoseg_skipped", "brightness"]


@pytest.mark.parametrize("value, shown", [
    (None, ""),
    ("", ""),
    (REASON, REASON),
    ({"reason": "no image"}, '{"reason": "no image"}'),
])
def test_a_reason_reads_as_text(value, shown):
    data = Section.getEmptyDict()
    if value is not None:
        data["autoseg_skipped"] = value
    assert skipReason(data) == shown


def test_a_reason_opens_and_survives_a_save_of_its_section(jser):
    series = _open(jser)
    try:
        assert series.data["sections"][1]["autoseg_skipped"] == REASON
        assert series.data["sections"][0]["autoseg_skipped"] == ""
        section = series.loadSection(1)
        assert section.autoseg_skipped == REASON
        section.save()
        series.loadSection(0).save()
        series.saveJser()
    finally:
        series.close()

    saved = _saved_sections(jser)
    assert saved[1]["autoseg_skipped"] == REASON
    assert "autoseg_skipped" not in saved[0] and "autoseg_skipped" not in saved[2]


def test_the_large_series_row_reader_carries_the_reason():
    data = Section.getEmptyDict()
    assert SectionRows(4, data, None).autoseg_skipped == ""
    data["autoseg_skipped"] = REASON
    assert SectionRows(4, data, None).autoseg_skipped == REASON


def test_an_open_from_the_local_store_carries_the_reason(jser, monkeypatch, tmp_path):
    from PyReconstruct.modules.datatypes import hybrid_store, store_open
    from tests.test_store_open import _built_sections

    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")

    first = _open(jser)
    try:
        first.saveJser()
    finally:
        first.close()

    built = _built_sections(monkeypatch)
    second = _open(jser)
    try:
        assert built == []  # opened from the store
        assert second.data.data["sections"][1]["autoseg_skipped"] == REASON
        assert second.data.data["sections"][0]["autoseg_skipped"] == ""
    finally:
        second.close()


# --------------------------------------------------------------------------
# the Section list
# --------------------------------------------------------------------------

pytest_gui = pytest.mark.gui


def _skip_reason(series, snum, reason):
    """Set a reason as an open series holds one from its file."""
    section = series.loadSection(snum)
    section.autoseg_skipped = reason
    section.save()


def _show_skipped_column(widget):
    columns = [
        (name, True if name == "Autoseg skipped" else shown)
        for name, shown in widget.series.getOption("section_columns")
    ]
    widget.series.setOption("section_columns", columns)
    widget.createTable()


def _row_of(widget, snum) -> int:
    for row in range(widget.table.rowCount()):
        if int(widget.table.item(row, 0).text().split()[0]) == snum:
            return row
    raise AssertionError(f"no row for section {snum}")


@pytest_gui
def test_the_column_is_off_until_turned_on(section_table):
    columns = [list(c) for c in section_table.series.getOption("section_columns")]
    assert columns[-1] == ["Autoseg skipped", False]
    assert "Autoseg skipped" not in section_table.horizontal_headers
    _show_skipped_column(section_table)
    assert section_table.getHeaders()[-1] == "Autoseg skipped"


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
def test_the_column_shows_the_reason_only_on_a_skipped_section(section_table):
    widget = section_table
    skipped, other = sorted(widget.series.sections)[:2]
    _skip_reason(widget.series, skipped, REASON)
    _show_skipped_column(widget)

    col = widget.getHeaders().index("Autoseg skipped")
    assert widget.table.item(_row_of(widget, skipped), col).text() == REASON
    assert widget.table.item(_row_of(widget, other), col).text() == ""


@pytest_gui
def test_double_click_on_a_reason_goes_to_the_section_and_edits_nothing(section_table, monkeypatch):
    widget = section_table
    snum = sorted(widget.series.sections)[1]
    _skip_reason(widget.series, snum, REASON)
    _show_skipped_column(widget)
    edited, found = [], []
    monkeypatch.setattr(widget.table, "editItem", edited.append)
    monkeypatch.setattr(widget, "findSection", lambda *a, **k: found.append(True))

    col = widget.getHeaders().index("Autoseg skipped")
    _double_click(widget, widget.table.item(_row_of(widget, snum), col))
    assert found == [True]
    assert edited == []


@pytest_gui
def test_the_list_export_writes_the_reason(section_table):
    widget = section_table
    snum = sorted(widget.series.sections)[0]
    _skip_reason(widget.series, snum, REASON)
    _show_skipped_column(widget)

    out = io.StringIO()
    widget._writeCsv(out)
    lines = out.getvalue().splitlines()

    assert lines[0].split(",")[-1] == "Autoseg skipped"
    assert lines[1 + _row_of(widget, snum)].endswith(REASON)
