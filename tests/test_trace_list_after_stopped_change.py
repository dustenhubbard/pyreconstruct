"""The open Trace Lists go on working after a change to the sections stops.

A change made from another list writes the section shown, and the field and the
open Trace Lists then take the new copy. Ctrl+C in the terminal, or an error,
between the two left the lists on the old copy: an edit made there raised and
was not saved, though its box showed it.

Driven with a real window, the real lists and their own actions, a real Ctrl+C
signal, and the series opened again from its file.
"""
import linecache
import signal
import sys
from contextlib import contextmanager, nullcontext

import pytest
from PySide6.QtCore import Qt

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes.store_save import heldStore
from PyReconstruct.modules.gui.main.field_widget_1_base import FieldWidgetBase
from PyReconstruct.modules.gui.table import TraceTableWidget
from tests import test_trace_import_rollback_gui as rollback
from tests.test_section_renumber_unsaved import open_section_table, select_section
from tests.test_undo_object_followups import _draw, _square

pytestmark = pytest.mark.gui

# the store is set before the window opens its series
store, main_window_quiet = rollback.store, rollback.window

SNUM, NAME = 3, "check"

# where the change stops: (function, which call of it during the change)
STOPS = {
    "before the field has the copy": (FieldWidgetBase.holdPassCopy, 1),
    "before the read": (FieldWidgetBase.roiDataChanged, 1),
    "in the first list": (TraceTableWidget.setRow, 1),
    "in the second list": (TraceTableWidget.createTable, 2),
}

# the lines refreshPassWrite comes to before the field has the copy
FIRST_LINES = {
    "the series check": "if written.series is not self.series",
    "the own copy check": "if written is self.section or",
    "the section check": "shown =",
    "the first line after the checks": "self.holdPassCopy(written)",
}


@pytest.fixture
def window(store, main_window_quiet):
    """The window on SNUM, with three traces of NAME, each with its own tag,
    and two Trace Lists."""
    window = main_window_quiet
    assert (heldStore(window.series) is not None) == (store == "store on")
    section = window.series.loadSection(SNUM)
    for tag, offset in zip("abc", (0.2, 0.4, 0.6)):
        trace = Trace(NAME, (0, 255, 0), True)
        trace.points = _square(window.series, offset)
        trace.addTag(tag)
        section.addTrace(trace)
    section.save()
    window.changeSection(SNUM)
    for _ in range(2):
        window.field.openList("trace")
    window.saveToJser()
    # a run started in the background ignores Ctrl+C
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield window
    signal.signal(signal.SIGINT, before)


@pytest.fixture(autouse=True)
def errors(window, monkeypatch):
    """What an action raised; the window's own hook opens an error box."""
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[0]))
    return raised


def _lists(window):
    return window.field.table_manager.tables["trace"]


def _rows(table):
    """{tag: row} of the rows of NAME."""
    tags = table.horizontal_headers.index("Tags")
    return {
        table.table.item(r, tags).text(): r
        for r in range(table.table.rowCount())
        if table.table.item(r, 0).text() == NAME
    }


def _traces(series):
    """{tag: closed} of the traces of NAME on file."""
    contour = series.loadSection(SNUM).contours.get(NAME, [])
    return {"".join(trace.tags): trace.closed for trace in contour}


def _reopened(window):
    """The comment and the traces of NAME, after Save, close and reopen."""
    path = window.series.jser_fp
    window.saveToJser()
    window.close()
    with Series.openJser(path, progress=NullProgressReporter) as series:
        return series.loadSection(SNUM).comment, _traces(series)


@contextmanager
def _interrupt(at, call=1, line=None):
    """Send Ctrl+C on one call of a function, or when it comes to the line
    that starts with ``line``, while a change is under way."""
    seen = []

    def trace(frame, event, arg):
        if frame.f_code is not at.__code__:
            return None
        if line is None:
            hit = event == "call"
        else:
            here = linecache.getline(frame.f_code.co_filename, frame.f_lineno)
            hit = event == "line" and here.strip().startswith(line)
        if hit:
            seen.append(event)
            if len(seen) == call:
                sys.settrace(None)
                signal.raise_signal(signal.SIGINT)
        return trace

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        yield
    finally:
        sys.settrace(before)
        if len(seen) < call:
            pytest.fail(f"the change never came to {line or at.__name__}")


def _comment(window, monkeypatch, at=None, call=1):
    """Edit comment... on the section shown, from the Section List."""
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.table.section.QInputDialog.getText",
        lambda *args, **kwargs: ("note", True),
    )
    sections = open_section_table(window)
    select_section(sections, SNUM)
    with nullcontext() if at is None else _interrupt(at, call):
        sections.comment_act.trigger()


def _edit(window, monkeypatch, table, row, command):
    monkeypatch.setattr(window.field.table_manager, "hasFocus", lambda: table)
    if command == "Delete":
        table.table.selectRow(row)
        table.backspace()
    else:
        item = table.table.item(row, table.horizontal_headers.index(command))
        item.setCheckState(
            Qt.CheckState.Checked if command == "Hidden"
            else Qt.CheckState.Unchecked)


@pytest.mark.parametrize("command", ["Closed", "Delete"])
@pytest.mark.parametrize("stop", STOPS)
def test_an_edit_after_a_stopped_change_is_saved(
        window, errors, monkeypatch, stop, command):
    _comment(window, monkeypatch, *STOPS[stop])
    assert errors == [KeyboardInterrupt]

    table = _lists(window)[1]
    _edit(window, monkeypatch, table, _rows(table)["b"], command)
    assert errors == [KeyboardInterrupt]

    left = {"b": False} if command == "Closed" else {}
    assert _reopened(window) == ("note", {"a": True, "c": True, **left})


def _delete_first(window):
    """Delete the first trace of NAME, as the clean-up lists do."""
    trace = window.series.loadSection(SNUM).contours[NAME][0]
    record = {
        "name": NAME, "section": SNUM, "index": 0,
        "match": {"color": trace.color, "points": trace.points},
    }
    window.series.deleteMalformedTraces([record], window.field.series_states)


def test_a_stopped_change_that_removes_a_trace_leaves_the_right_rows(
        window, monkeypatch):
    with pytest.raises(KeyboardInterrupt), _interrupt(FieldWidgetBase.roiDataChanged):
        _delete_first(window)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c"]] * 2

    table = _lists(window)[1]
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    assert _reopened(window)[1] == {"b": False, "c": True}


def _filter(table, monkeypatch, action, response):
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.table.trace.QuickDialog.get",
        lambda *args, **kwargs: (response, True),
    )
    action()


@pytest.mark.parametrize("then", ["nothing", "Refresh", "a filter"])
@pytest.mark.parametrize("held", ["shown", "B section"])
@pytest.mark.parametrize("line", FIRST_LINES)
def test_a_stop_before_the_field_has_the_copy_edits_the_trace_of_the_row(
        window, errors, monkeypatch, line, held, then):
    """Refresh and a filter read the rows from the series data, which has the
    change: over the old section, the row of b named the deleted a."""
    if held == "B section":
        window.changeSection(SNUM + 1)
    with pytest.raises(KeyboardInterrupt), _interrupt(
            FieldWidgetBase.refreshPassWrite, line=FIRST_LINES[line]):
        _delete_first(window)
    assert all(table.section is window.field.section for table in _lists(window))
    if held == "B section":
        window.changeSection(SNUM)

    table = _lists(window)[1]
    if then == "Refresh":
        table.refresh_act.trigger()
    elif then == "a filter":
        _filter(table, monkeypatch, table.setTagFilter, [["b"]])
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    assert errors == []
    assert _reopened(window)[1] == {"b": False, "c": True}


@pytest.mark.parametrize("line, whose", [
    ("the series check", "the field's own copy"),
    ("the own copy check", "the field's own copy"),
    ("the series check", "another series"),
])
def test_a_stop_at_a_check_keeps_the_section_shown(
        window, errors, monkeypatch, tmp_path, line, whose):
    """The checks leave the field alone; so does a stop in one of them."""
    field, shown = window.field, window.field.section
    if whose == "another series":
        path = str(tmp_path / "other.jser")
        window.series.saveJser(path)
        other = Series.openJser(path, progress=NullProgressReporter)
        written = other.loadSection(SNUM)
    else:
        written, other = shown, None
    with pytest.raises(KeyboardInterrupt), _interrupt(
            FieldWidgetBase.refreshPassWrite, line=FIRST_LINES[line]):
        field.refreshPassWrite(written)
    assert field.section is field.section_layer.section is shown
    assert field.table_manager.section is shown
    assert all(table.section is shown for table in _lists(window))
    if other is not None:
        other.close()

    table = _lists(window)[1]
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    assert errors == []
    assert _reopened(window)[1] == {"a": True, "b": False, "c": True}


@contextmanager
def _cannot_be_built(table, monkeypatch):
    real = TraceTableWidget.createTable

    def fail(self, section):
        if self is table:
            raise OSError("the list cannot be built")
        real(self, section)

    with monkeypatch.context() as m, pytest.raises(OSError):
        m.setattr(TraceTableWidget, "createTable", fail)
        yield


def test_a_list_that_cannot_be_built_again_is_left_empty(window, monkeypatch):
    """An old row could name another trace. The list fills with what is edited
    next, and with every trace once the section is opened again."""
    table = _lists(window)[1]
    with _cannot_be_built(table, monkeypatch):
        _delete_first(window)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c"], []]
    assert table.table.rowCount() == 0

    _draw(window, NAME)
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    window.changeSection(SNUM + 1)
    window.changeSection(SNUM)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c", ""]] * 2
    assert _reopened(window)[1] == {"b": False, "c": True, "": True}


def test_a_trace_can_be_hidden_in_a_list_that_was_left_empty(
        window, errors, monkeypatch):
    """The list shows unhidden traces only, so the row goes with the edit."""
    table = _lists(window)[1]
    _filter(table, monkeypatch, table.setHideFilter,
            [[("all", False), ("hidden", False), ("unhidden", True)]])
    with _cannot_be_built(table, monkeypatch):
        _delete_first(window)

    _draw(window, "new")
    row, listed = table.table.getRowIndex("new")
    assert listed
    _edit(window, monkeypatch, table, row, "Hidden")
    assert errors == []
    assert not table.table.getRowIndex("new")[1]
    path = window.series.jser_fp
    window.saveToJser()
    window.close()
    with Series.openJser(path, progress=NullProgressReporter) as series:
        assert series.loadSection(SNUM).contours["new"][0].hidden


def test_a_change_that_finishes_reads_and_builds_no_more_than_it_needs(
        window, errors, monkeypatch):
    calls = []
    for owner, name in ((Series, "loadSection"), (TraceTableWidget, "createTable")):
        real = getattr(owner, name)
        monkeypatch.setattr(owner, name, lambda self, arg, real=real, name=name: (
            calls.append(name) if window.series.sectionPassRunning() else None,
            real(self, arg),
        )[1])
    _comment(window, monkeypatch)
    # the section for the change and again for the field; each list once
    assert calls == ["loadSection"] * 2 + ["createTable"] * 2
    assert errors == []
    assert _reopened(window)[0] == "note"
