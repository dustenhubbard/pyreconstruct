"""The open Trace Lists go on working after a change to the sections stops.

A change made from another list writes the section shown, and the field and the
open Trace Lists then take the new copy. Ctrl+C in the terminal, or an error,
between the two left the lists on the old copy: an edit made there raised and
was not saved, though its box showed it.

Driven with a real window, the real lists and their own actions, a real Ctrl+C
signal, and the series opened again from its file.
"""
import signal
import sys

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


def _interrupt(at, call=1):
    """Send Ctrl+C on one call of a function while a change is under way."""
    calls = []

    def trace(frame, event, arg):
        if event == "call" and frame.f_code is at.__code__:
            calls.append(at)
            if len(calls) == call:
                sys.settrace(None)
                signal.raise_signal(signal.SIGINT)

    sys.settrace(trace)


def _comment(window, monkeypatch, at=None, call=1):
    """Edit comment... on the section shown, from the Section List."""
    monkeypatch.setattr(
        "PyReconstruct.modules.gui.table.section.QInputDialog.getText",
        lambda *args, **kwargs: ("note", True),
    )
    sections = open_section_table(window)
    select_section(sections, SNUM)
    try:
        if at is not None:
            _interrupt(at, call)
        sections.comment_act.trigger()
    finally:
        sys.settrace(None)


def _edit(window, monkeypatch, table, row, command):
    monkeypatch.setattr(window.field.table_manager, "hasFocus", lambda: table)
    if command == "Delete":
        table.table.selectRow(row)
        table.backspace()
    else:
        column = table.horizontal_headers.index("Closed")
        table.table.item(row, column).setCheckState(Qt.CheckState.Unchecked)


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
    trace = window.field.section.contours[NAME][0]
    record = {
        "name": NAME, "section": SNUM, "index": 0,
        "match": {"color": trace.color, "points": trace.points},
    }
    window.series.deleteMalformedTraces([record], window.field.series_states)


def test_a_stopped_change_that_removes_a_trace_leaves_the_right_rows(
        window, monkeypatch):
    with pytest.raises(KeyboardInterrupt):
        _interrupt(FieldWidgetBase.roiDataChanged)
        _delete_first(window)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c"]] * 2

    table = _lists(window)[1]
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    assert _reopened(window)[1] == {"b": False, "c": True}


def test_a_list_that_cannot_be_built_again_is_left_empty(window, monkeypatch):
    """An old row could name another trace. The list fills with what is edited
    next, and with every trace once the section is opened again."""
    table, real = _lists(window)[1], TraceTableWidget.createTable

    def fail(self, section):
        if self is table:
            raise OSError("the list cannot be built")
        real(self, section)

    with monkeypatch.context() as m, pytest.raises(OSError):
        m.setattr(TraceTableWidget, "createTable", fail)
        _delete_first(window)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c"], []]
    assert table.table.rowCount() == 0

    _draw(window, NAME)
    _edit(window, monkeypatch, table, _rows(table)["b"], "Closed")
    window.changeSection(SNUM + 1)
    window.changeSection(SNUM)
    assert [list(_rows(table)) for table in _lists(window)] == [["b", "c", ""]] * 2
    assert _reopened(window)[1] == {"b": False, "c": True, "": True}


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
