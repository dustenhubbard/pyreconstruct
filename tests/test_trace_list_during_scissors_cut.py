"""Trace List Hidden and Closed boxes while a Scissors cut is open.

Picking a trace up with Scissors takes it out of its contour until the cut
ends, so the Trace List's rows, which name a trace by its index among the
traces of that name, point one place too far. A Hidden or Closed click on a
row resolved the row's trace while the cut was still open, and only then did
the save put the picked-up trace back: with two traces of one name, the click
on the first row changed the second trace; with one, it changed nothing.

The click must change only the trace of the row clicked, end the cut by
putting the picked-up trace back where it was, and keep the change through a
save and reopen. The same clicks with no cut open are the control.

Driven through the real window, the real Trace List items and a real Scissors
pickup with the mouse.
"""
import pytest
from PySide6.QtCore import Qt

from tests.test_scissors_unlock_section_keeps_row import _pickup
from tests.test_trace_list_held_checkbox import _trace_list
from tests.test_undo_object_followups import _draw

pytestmark = pytest.mark.gui

NAME = "cut_list_obj"
ATTRS = {"Hidden": "hidden", "Closed": "closed"}
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


@pytest.fixture
def window(main_window):
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    main_window.series.setProgressReporter(NullProgressReporter)
    yield main_window
    main_window.series.setProgressReporter(None)


def _box(table, index, column):
    rows = [
        r for r in range(table.table.rowCount())
        if table.table.item(r, 0).text() == NAME
        and table.rows[r].index == index
    ]
    assert len(rows) == 1
    return table.table.item(rows[0], table.horizontal_headers.index(column))


def _key(trace):
    # saving keeps fewer digits than drawing makes
    return tuple((round(x, 4), round(y, 4)) for x, y in trace.points)


def _saved(window):
    """Each NAME trace's (hidden, closed) on the shown section, by its points."""
    return {
        _key(t): (t.hidden, t.closed)
        for t in window.field.section.contours[NAME]
    }


@pytest.mark.parametrize("cut", [False, True], ids=["no-cut", "cut"])
@pytest.mark.parametrize(
    "count,clicked", [(1, 0), (2, 0), (2, 1)],
    ids=["one-trace", "two-first", "two-second"])
@pytest.mark.parametrize("column", list(ATTRS))
def test_a_trace_list_click_changes_only_the_row_clicked(
        window, qapp, monkeypatch, column, count, clicked, cut):
    field = window.field
    attr = ATTRS[column]
    for i in range(count):
        _draw(window, NAME, offset=0.25 + 0.4 * i)
    traces = list(field.section.contours[NAME])
    assert len(traces) == count
    start = [getattr(t, attr) for t in traces]
    table = _trace_list(window, monkeypatch)

    if cut:
        # the picked-up trace is always the first; clicked picks the row
        _pickup(window, qapp, traces[0])
        assert field.is_scissoring and field.is_line_tracing
        assert field.tracing_trace is traces[0]

    box = _box(table, clicked, column)
    box.setCheckState(UNCHECKED if box.checkState() == CHECKED else CHECKED)
    qapp.processEvents()

    expected = list(start)
    expected[clicked] = not expected[clicked]
    # the cut is over and the picked-up trace is back in its old place
    assert not field.is_line_tracing
    now = list(field.section.contours[NAME])
    assert len(now) == count
    assert all(a is b for a, b in zip(now, traces))
    assert [getattr(t, attr) for t in now] == expected
    for i in range(count):
        shown = _box(table, i, column).checkState() == CHECKED
        assert shown is expected[i]
    assert table.process_check_event
    assert table.temp_selected is None

    # what was saved is what was clicked
    snum = window.series.current_section
    saved = _saved(window)
    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    assert window.series.current_section == snum
    assert _saved(window) == saved
    reopened = window.field.section.contours[NAME]
    by_key = {_key(t): getattr(t, attr) for t in reopened}
    assert [by_key[_key(t)] for t in traces] == expected


@pytest.mark.parametrize("clicked", [0, 1], ids=["first", "second"])
def test_a_trace_list_delete_during_a_cut_deletes_the_row_selected(
        window, qapp, monkeypatch, clicked):
    """Every Trace List action resolves its rows the same way: Delete on a
    selected row during a cut takes that row's trace and keeps the other."""
    field = window.field
    for i in range(2):
        _draw(window, NAME, offset=0.25 + 0.4 * i)
    traces = list(field.section.contours[NAME])
    table = _trace_list(window, monkeypatch)
    _pickup(window, qapp, traces[0])
    assert field.is_scissoring and field.is_line_tracing

    table.table.clearSelection()
    table.table.selectRow(_box(table, clicked, "Hidden").row())
    field.deleteTraces()
    qapp.processEvents()

    assert not field.is_line_tracing
    kept = list(field.section.contours[NAME])
    assert len(kept) == 1
    assert kept[0] is traces[1 - clicked]
