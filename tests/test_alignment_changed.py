"""When each section's alignment last changed, in the Section list (#1274).

Each section stores, per alignment, the time its transform there last changed:
the optional key `tform_changed`, `{alignment: "YYYY-MM-DDTHH:MMZ"}` in UTC. It
is stamped where a transform is set (`Section.setAlignmentTransform`, which the
field's `tform` setter and the three transform imports use), and only when the
matrix really changes. An alignment rename moves it, a copy copies it, a delete
drops it, and undo and redo put back the times of the state they return to.
These tests hold each of those, the three ways a section's data reaches the
series, a save and reopen, renumbering, and the list's column and title.
"""
import re
import shutil
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.func.state_manager import FieldState, SectionStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.constants import OPTIONAL_SECTION_KEYS, SECTION_KEYS
from PyReconstruct.modules.datatypes import Series, Transform
from PyReconstruct.modules.datatypes import section as section_module
from PyReconstruct.modules.datatypes.section import (
    Section,
    transformStampLocal,
    transformStampNow,
)
from PyReconstruct.modules.datatypes.section_rows import SectionRows

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "parity_series.jser"
T1 = "2026-12-01T15:04Z"
T2 = "2026-12-02T09:30Z"
MOVED = [1.0, 0.0, 3.0, 0.0, 1.0, -2.0]


def _open(fp) -> Series:
    series = Series.openJser(str(fp), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


@pytest.fixture
def jser(tmp_path):
    destination = tmp_path / "stamps.jser"
    shutil.copyfile(FIXTURE, destination)
    return destination


@pytest.fixture
def clock(monkeypatch):
    """A clock the test sets: every stamp made reads `clock.now`."""
    class Clock:
        now = T1
    c = Clock()
    monkeypatch.setattr(section_module, "transformStampNow", lambda: c.now)
    return c


def _move(series, snum, tform=MOVED):
    section = series.loadSection(snum)
    section.tform = Transform(list(tform))
    section.save()
    return section


def _stamps(series, snum) -> dict:
    return dict(series.loadSection(snum).tform_changed)


# --------------------------------------------------------------------------
# the key and the stamp
# --------------------------------------------------------------------------

def test_the_key_is_optional_and_never_back_filled():
    assert OPTIONAL_SECTION_KEYS == ("comment", "tform_changed")
    assert "tform_changed" not in SECTION_KEYS
    assert "tform_changed" not in Section.getEmptyDict()


def test_a_stamp_is_utc_to_the_minute_and_shown_in_local_time():
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ", transformStampNow())
    shown = transformStampLocal(T1)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", shown)
    assert shown.endswith(":04")


def test_an_edit_stamps_only_that_alignment_on_that_section(jser, clock):
    series = _open(jser)
    try:
        snums = sorted(series.sections)
        _move(series, snums[1])
        assert _stamps(series, snums[1]) == {series.alignment: T1}
        assert _stamps(series, snums[0]) == {}
        assert series.data["sections"][snums[1]]["tform_changed"] == {series.alignment: T1}
        assert series.data["sections"][snums[0]]["tform_changed"] == {}
    finally:
        series.close()


def test_setting_the_same_matrix_stamps_nothing(jser, clock):
    series = _open(jser)
    try:
        snum = sorted(series.sections)[0]
        section = series.loadSection(snum)
        section.tform = section.tform.copy()
        assert section.tform_changed == {}
        assert not section.isModified()
    finally:
        series.close()


def test_no_alignment_is_never_stamped(jser, clock):
    series = _open(jser)
    try:
        section = series.loadSection(sorted(series.sections)[0])
        section.stampTransformChange("no-alignment")
        assert section.tform_changed == {}
    finally:
        series.close()


def test_a_stamp_alone_marks_the_section_modified(jser, clock):
    series = _open(jser)
    try:
        section = series.loadSection(sorted(series.sections)[0])
        section.clearTracking()
        assert not section.isModified()
        section.stampTransformChange(series.alignment)
        assert not section.tformsModified()
        assert section.isModified()
        section.clearTracking()
        assert not section.isModified()
    finally:
        series.close()


def test_calibrating_does_not_stamp(jser, clock):
    series = _open(jser)
    try:
        section = series.loadSection(sorted(series.sections)[0])
        section.setMag(section.mag * 2)
        assert section.tform_changed == {}
    finally:
        series.close()


# --------------------------------------------------------------------------
# saved, reopened, and the three ways section data reaches the series
# --------------------------------------------------------------------------

def test_stamps_round_trip_through_a_saved_jser(jser, clock):
    series = _open(jser)
    try:
        snums = sorted(series.sections)
        _move(series, snums[1])
        series.saveJser()
    finally:
        series.close()

    import json
    saved = [s for s in json.loads(Path(jser).read_bytes())["sections"] if s]
    assert saved[1]["tform_changed"] == {"default": T1}
    assert "tform_changed" not in saved[0]

    again = _open(jser)
    try:
        assert _stamps(again, sorted(again.sections)[1]) == {"default": T1}
        assert again.data["sections"][sorted(again.sections)[0]]["tform_changed"] == {}
    finally:
        again.close()


def test_only_stamps_for_the_section_s_own_alignments_are_written(jser):
    series = _open(jser)
    try:
        section = series.loadSection(sorted(series.sections)[0])
        section.tform_changed = {"default": T1, "gone": T2}
        assert section.getDict()["tform_changed"] == {"default": T1}
        section.tform_changed = {"gone": T2}
        assert "tform_changed" not in section.getDict()
    finally:
        series.close()


def test_the_large_series_row_reader_carries_the_stamps():
    data = Section.getEmptyDict()
    assert SectionRows(4, data, None).tform_changed == {}
    data["tform_changed"] = {"default": T1}
    assert SectionRows(4, data, None).tform_changed == {"default": T1}


def test_an_open_from_the_local_store_carries_the_stamps(jser, monkeypatch, tmp_path, clock):
    from PyReconstruct.modules.datatypes import hybrid_store, store_open
    from tests.test_store_open import _built_sections

    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")

    first = _open(jser)
    try:
        snum = sorted(first.sections)[1]
        _move(first, snum)
        first.saveJser()
    finally:
        first.close()

    built = _built_sections(monkeypatch)
    second = _open(jser)
    try:
        assert built == []
        assert second.data.data["sections"][snum]["tform_changed"] == {"default": T1}
    finally:
        second.close()


def test_renumbering_keeps_the_stamp_on_the_same_section_data(jser, clock, tmp_path):
    series = _open(jser)
    try:
        snums = sorted(series.sections)
        _move(series, snums[1])
        src = series.loadSection(snums[1]).src
        # reverse the order, then insert a section ahead of the rest
        series.reorderSections({s: snums[-1 - i] for i, s in enumerate(snums)})
        series.insertSection(0, "inserted.png", 0.00254, 0.05)
        series.saveJser()
    finally:
        series.close()

    again = _open(jser)
    try:
        stamped = [s for s in again.sections if again.loadSection(s).tform_changed]
        assert len(stamped) == 1
        assert again.loadSection(stamped[0]).src == src
        assert _stamps(again, stamped[0]) == {"default": T1}
    finally:
        again.close()


@pytest.mark.parametrize("tag", ["v1.21.0", "v1.25.0"])
def test_a_shipped_build_opens_it_and_drops_stamps_only_where_it_saves(tag, jser, tmp_path, monkeypatch, clock):
    """The shipped readers open a file with stamps, keep them on a section they
    never load, and drop them from one they load and save."""
    import json
    import os
    import subprocess
    import sys

    import tests.test_jser_schema_version as schema_version
    from tests.test_jser_schema_version import _extract_old_reader
    from tests.test_section_comment import _OLD_READER_DRIVER

    series = _open(jser)
    try:
        _move(series, 0)
        _move(series, 1)
        series.saveJser()
    finally:
        series.close()

    monkeypatch.setattr(schema_version, "OLD_READER_TAG", tag)
    old_reader = _extract_old_reader(tmp_path)
    driver = old_reader / "_stamp_roundtrip.py"
    driver.write_text(_OLD_READER_DRIVER, encoding="utf-8")
    result_fp = tmp_path / "result.json"
    proc = subprocess.run(
        [sys.executable, driver.name, str(jser), str(result_fp), "1"],
        cwd=str(old_reader),
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-4000:]
    result = json.loads(result_fp.read_text())
    assert str(old_reader) in result["package"]
    assert result["sections"][0]["tform_changed"] == {"default": T1}
    assert "tform_changed" not in result["sections"][1]


# --------------------------------------------------------------------------
# alignments made, renamed, copied and deleted
# --------------------------------------------------------------------------

def test_rename_moves_the_stamp_copy_copies_it_delete_drops_it(jser, clock):
    series = _open(jser)
    try:
        snum = sorted(series.sections)[0]
        _move(series, snum)

        series.modifyAlignments({"default": "default", "copy": "default"})
        assert _stamps(series, snum) == {"default": T1, "copy": T1}

        series.modifyAlignments({"default": "default", "copy": None, "renamed": "copy"})
        assert _stamps(series, snum) == {"default": T1, "renamed": T1}

        series.modifyAlignments({"default": "default", "renamed": None})
        assert _stamps(series, snum) == {"default": T1}

        # made again under the deleted name, from an alignment with no stamp
        other = sorted(series.sections)[1]
        series.modifyAlignments({"default": "default", "renamed": "default"})
        assert _stamps(series, other) == {}
        assert _stamps(series, snum) == {"default": T1, "renamed": T1}
    finally:
        series.close()


def test_importing_from_another_series_stamps_each_target_alignment(jser, tmp_path, clock):
    source_fp = tmp_path / "source.jser"
    shutil.copyfile(FIXTURE, source_fp)
    source = _open(source_fp)
    target = _open(jser)
    try:
        snums = sorted(target.sections)
        _move(source, snums[0])

        # a new name stamps every section; an identical re-import stamps nothing
        target.importTransforms(source, [("default", "imported")])
        for snum in snums:
            assert _stamps(target, snum) == {"imported": T1}

        clock.now = T2
        target.importTransforms(source, [("default", "imported")])
        for snum in snums:
            assert _stamps(target, snum) == {"imported": T1}

        # replacing the current alignment stamps only where the matrix differs
        target.importTransforms(source, [("default", "default")])
        assert _stamps(target, snums[0]) == {"imported": T1, "default": T2}
        assert _stamps(target, snums[1]) == {"imported": T1}
    finally:
        source.close()
        target.close()


def test_a_text_file_import_stamps_the_listed_sections(jser, tmp_path, clock):
    from PyReconstruct.modules.backend.func.import_transforms import importTransforms

    series = _open(jser)
    try:
        snums = sorted(series.sections)
        path = tmp_path / "tforms.txt"
        path.write_text(f"{snums[1]} 1 0 40 0 1 -20\n")
        importTransforms(series, str(path))
        name = series.alignment
        assert name != "default", "the import makes a new alignment"
        # every section gets the new alignment, so every one is stamped: a
        # section the file leaves out keeps its geometry under the new name
        for snum in snums:
            assert _stamps(series, snum) == {name: T1}
    finally:
        series.close()


# --------------------------------------------------------------------------
# undo and redo
# --------------------------------------------------------------------------

def test_every_field_state_must_be_given_the_stamps():
    with pytest.raises(TypeError):
        FieldState({}, {}, {}, [])
    state = FieldState({}, {}, {}, [], tform_changed={"default": T1})
    copied = state.copy()
    assert copied.getTformChanged() == {"default": T1}
    copied.tform_changed["default"] = T2
    assert state.getTformChanged() == {"default": T1}


def test_undo_and_redo_put_back_the_stamps_of_the_state_they_return_to(real_series, clock):
    series = real_series
    section = series.loadSection(sorted(series.sections)[0])
    states = SectionStates(section, series)
    logged = []
    real_add_log = series.addLog
    series.addLog = lambda o, s, e: (logged.append((o, s, e)), real_add_log(o, s, e))

    base = section.tforms["default"].getList()
    section.tform = Transform(MOVED)
    states.addState(section, series)
    section.clearTracking()
    clock.now = T2
    section.tform = Transform([1.0, 0.0, 9.0, 0.0, 1.0, 9.0])
    states.addState(section, series)
    section.clearTracking()
    assert section.tform_changed == {"default": T2}

    states.undoState(section, series)
    assert section.tform_changed == {"default": T1}
    assert section.tforms["default"].getList() == MOVED
    assert logged[-1] == (None, section.n, "Modify transform (alignment default)")
    section.clearTracking()

    states.undoState(section, series)
    assert section.tform_changed == {}
    assert section.tforms["default"].getList() == base
    section.clearTracking()

    states.redoState(section, series)
    assert section.tform_changed == {"default": T1}
    section.clearTracking()

    # a new edit after an undo, then undo again: the earlier time comes back
    clock.now = "2026-12-03T10:00Z"
    section.tform = Transform([1.0, 0.0, 7.0, 0.0, 1.0, 7.0])
    states.addState(section, series)
    section.clearTracking()
    states.undoState(section, series)
    assert section.tform_changed == {"default": T1}


def test_the_field_states_made_on_calibrate_keep_the_stamps():
    """`FieldWidget.setMag` builds its own state; it passes the stamps."""
    source = (REPO_ROOT / "PyReconstruct/modules/gui/main/field_widget_4_data.py").read_text()
    block = source[source.index("section_states.current_state = FieldState("):]
    block = block[:block.index(")\n")]
    assert "tform_changed=section.tform_changed" in block


# --------------------------------------------------------------------------
# every writer of a section transform, pinned
# --------------------------------------------------------------------------

# Each place in the app that writes a section's transform, and how it keeps
# the change time. A new writer fails this test until it is added here, so
# it cannot skip the stamp unnoticed.
TRANSFORM_WRITERS = {
    "datatypes/section.py": ["self.tforms[alignment] = new_tform"],
    "datatypes/series.py": ["section.tforms = new_tforms"],  # remaps stamps beside it
    "backend/func/state_manager.py": ["section.tforms = target_state.getTforms()"],  # restores stamps
    "gui/main/field_widget_4_data.py": ["self.section.tform = new_tform", "section.tform = new_tform"],
    "gui/main/field_widget_1_base.py": ["self.section.tform = new_tform"],
}
WRITE = re.compile(r"(?:section|self)\.tforms?(?:\[[^\]]+\])?\s*=[^=]")


def test_the_inventory_of_transform_writers_is_complete():
    root = REPO_ROOT / "PyReconstruct" / "modules"
    found = {}
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        for line in path.read_text(encoding="utf-8").splitlines():
            code = line.split("#")[0].strip()
            if WRITE.search(code) and "self.tforms = TransformsDict()" not in code \
                    and not code.startswith("self.tforms[a] = Transform(section_data") \
                    and not code.startswith("self.tforms[alignment_name] = tforms[alignment_name].copy()") \
                    and not code.startswith("self.tforms = {}") \
                    and not code.startswith("self.tform = tform") \
                    and rel not in ("datatypes/section_rows.py", "datatypes/series_data.py"):
                found.setdefault(rel, []).append(code)
    assert found == TRANSFORM_WRITERS


# --------------------------------------------------------------------------
# the Section list
# --------------------------------------------------------------------------

pytest_gui = pytest.mark.gui


def _show_column(widget):
    columns = [
        (name, True if name == "Alignment changed" else shown)
        for name, shown in widget.series.getOption("section_columns")
    ]
    widget.series.setOption("section_columns", columns)
    widget.createTable()


def _cell(widget, snum) -> str:
    col = widget.getHeaders().index("Alignment changed")
    for row in range(widget.table.rowCount()):
        if int(widget.table.item(row, 0).text().split()[0]) == snum:
            return widget.table.item(row, col).text()
    raise AssertionError(f"no row for section {snum}")


@pytest_gui
def test_the_column_is_off_until_turned_on(section_table):
    columns = [list(c) for c in section_table.series.getOption("section_columns")]
    assert columns[-1] == ["Alignment changed", False]
    assert "Alignment changed" not in section_table.horizontal_headers


@pytest_gui
def test_the_column_shows_each_alignment_s_own_time_and_the_title_names_it(section_table, clock):
    widget = section_table
    series = widget.series
    snums = sorted(series.sections)
    _move(series, snums[0])
    series.modifyAlignments({"default": "default", "other": "default"})
    clock.now = T2
    series.alignment = "other"
    _move(series, snums[1])
    series.alignment = "default"

    _show_column(widget)
    assert widget.windowTitle() == "Section List (alignment: default)"
    assert _cell(widget, snums[0]) == transformStampLocal(T1)
    assert _cell(widget, snums[1]) == "Unknown"

    series.alignment = "other"
    widget.createTable()
    assert widget.windowTitle() == "Section List (alignment: other)"
    assert _cell(widget, snums[0]) == transformStampLocal(T1)
    assert _cell(widget, snums[1]) == transformStampLocal(T2)
    assert _cell(widget, snums[2]) == "Unknown"

    series.alignment = "no-alignment"
    widget.createTable()
    assert widget.windowTitle() == "Section List (alignment: no-alignment)"
    assert {_cell(widget, s) for s in snums} == {""}
