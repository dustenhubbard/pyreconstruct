"""Trace List checkboxes on a held copy.

A trace import that stops part-way can leave the window holding a copy of the
section shown that it could not read again, and the field refuses edits to
that copy. Ticking or unticking Hidden or Closed in the Trace List changes the
checkmark before the field refuses the edit, and the refusal left the box
showing the opposite of the trace. The box must show the trace as it still is,
later checkbox clicks must still work, and once the section is read again the
same click must change the trace and the box.

Driven through the real window, the real Trace List and real Qt items, with
the held copy made the way test_trace_import_rollback_gui makes one.
"""
import pytest
from PySide6.QtCore import Qt

from tests.test_trace_import_rollback_gui import (
    MINE,
    _held_copy,
    _notice,
    _read_again,
    _state,
)

pytestmark = pytest.mark.gui


@pytest.fixture
def window(main_window):
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    main_window.series.setProgressReporter(NullProgressReporter)
    yield main_window
    main_window.series.setProgressReporter(None)


@pytest.fixture
def held_notices(monkeypatch):
    """What the field says when it refuses an edit on a held copy (offscreen,
    notify would wait for input)."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    notices = []
    monkeypatch.setattr(
        field_widget_2_trace, "notify",
        lambda message, *a, **k: notices.append(message))
    return notices

ATTRS = {"Hidden": "hidden", "Closed": "closed"}
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


def _trace(window):
    return window.field.section.contours[MINE][0]


def _set(window, column, value):
    """Give MINE's trace the column's state and keep it (before the import)."""
    field = window.field
    trace = _trace(window)
    if column == "Hidden":
        field.section.hideTraces([trace], value)
    else:
        field.section.closeTraces([trace], value)
    field.saveState()
    window.save_act.trigger()
    assert getattr(_trace(window), ATTRS[column]) is value


def _trace_list(window, monkeypatch):
    """The Trace List of the section shown, with keyboard focus (a click on
    a checkbox gives it focus; offscreen, nothing does)."""
    field = window.field
    field.table_manager.newTable("trace", field.section)
    table = field.table_manager.tables["trace"][-1]
    monkeypatch.setattr(field.table_manager, "hasFocus", lambda: table)
    return table


def _box(table, column):
    rows = [r for r in range(table.table.rowCount())
            if table.table.item(r, 0).text() == MINE]
    assert len(rows) == 1
    return table.table.item(rows[0], table.horizontal_headers.index(column))


def _shown(table, column):
    return _box(table, column).checkState() == CHECKED


def _click(table, column):
    box = _box(table, column)
    box.setCheckState(UNCHECKED if box.checkState() == CHECKED else CHECKED)


@pytest.mark.parametrize("start", [False, True], ids=["check", "uncheck"])
@pytest.mark.parametrize("column", list(ATTRS))
def test_a_refused_checkbox_edit_shows_the_trace_as_it_is(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        column, start):
    first = sorted(window.series.sections)[0]
    raised, unreadable, _ = _held_copy(
        window, monkeypatch, tmp_path, lambda w: _set(w, column, start))
    assert window.field.section.predatesPutBack()
    table = _trace_list(window, monkeypatch)
    assert _shown(table, column) is start
    before = _state(window)

    _click(table, column)

    assert held_notices == [_notice(first)]
    assert getattr(_trace(window), ATTRS[column]) is start
    assert _shown(table, column) is start
    assert _state(window) == before
    # the handler listens again and leaves no row behind for the next action
    assert table.process_check_event
    assert table.temp_selected is None
    assert raised[1:] == []


@pytest.mark.parametrize("column", list(ATTRS))
def test_checkbox_clicks_still_work_after_a_refusal(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        column):
    """Refused twice on the held copy, then read again: the same click
    changes the trace and the box shows it."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, _ = _held_copy(
        window, monkeypatch, tmp_path, lambda w: _set(w, column, False))
    table = _trace_list(window, monkeypatch)
    for refused in (1, 2):
        _click(table, column)
        assert held_notices == [_notice(first)] * refused
        assert _shown(table, column) is False

    _read_again(window, unreadable)
    table = _trace_list(window, monkeypatch)
    assert _shown(table, column) is False
    _click(table, column)

    assert len(held_notices) == 2
    assert getattr(_trace(window), ATTRS[column]) is True
    assert _shown(table, column) is True

    _click(table, column)
    assert getattr(_trace(window), ATTRS[column]) is False
    assert _shown(table, column) is False
    assert raised[1:] == []


# --- a field call that raises, a rebuilt row, a row with no trace -----------

OTHER = {"Hidden": "Closed", "Closed": "Hidden"}
METHODS = {"Hidden": "hideTraces", "Closed": "closeTraces"}


@pytest.fixture
def slot_errors(monkeypatch):
    """Exceptions raised inside the checkbox slot. Qt hands them to
    sys.excepthook and keeps dispatching signals."""
    import sys

    errors = []
    monkeypatch.setattr(
        sys, "excepthook", lambda kind, error, tb: errors.append(error))
    return errors


def _drawn_list(window, monkeypatch):
    from tests.test_undo_object_followups import _draw

    _draw(window, MINE)
    return _trace_list(window, monkeypatch)


def _accepted_click_on_the_other_column(window, table, column):
    other = OTHER[column]
    before = getattr(_trace(window), ATTRS[other])
    _click(table, other)
    assert getattr(_trace(window), ATTRS[other]) is not before
    assert _shown(table, other) is not before
    assert table.process_check_event
    assert table.temp_selected is None


@pytest.mark.parametrize("column", list(ATTRS))
def test_a_field_call_that_raises_leaves_the_list_listening(
        window, main_window_dialogs, monkeypatch, slot_errors, column):
    """The field method itself raises: the error still reaches Qt, the box
    shows the trace as it is, and the next click on the other column edits
    its trace."""
    table = _drawn_list(window, monkeypatch)
    start = getattr(_trace(window), ATTRS[column])

    def fail(*args, **kwargs):
        raise OSError("injected")

    with monkeypatch.context() as m:
        m.setattr(window.field, METHODS[column], fail)
        _click(table, column)

    assert [str(e) for e in slot_errors] == ["injected"]
    assert getattr(_trace(window), ATTRS[column]) is start
    assert _shown(table, column) is start
    assert table.process_check_event
    assert table.temp_selected is None

    _accepted_click_on_the_other_column(window, table, column)
    assert len(slot_errors) == 1


@pytest.mark.parametrize("column", list(ATTRS))
def test_a_save_that_raises_leaves_the_list_listening(
        window, main_window_dialogs, monkeypatch, slot_errors, column):
    """The field method runs, reads the row, then saving raises: the box
    shows whatever the trace now is, and the next click still works."""
    table = _drawn_list(window, monkeypatch)

    def fail(*args, **kwargs):
        raise OSError("write failed")

    with monkeypatch.context() as m:
        m.setattr(window, "saveAllData", fail)
        _click(table, column)

    assert [str(e) for e in slot_errors] == ["write failed"]
    assert _shown(table, column) is getattr(_trace(window), ATTRS[column])
    assert table.process_check_event
    assert table.temp_selected is None

    _accepted_click_on_the_other_column(window, table, column)
    assert len(slot_errors) == 1


def _count_calls(monkeypatch, field, method):
    calls = []
    real = getattr(field, method)

    def counted(*args, **kwargs):
        calls.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(field, method, counted)
    return calls


@pytest.mark.parametrize("column", list(ATTRS))
def test_an_accepted_click_edits_once_when_the_rebuilt_row_lags(
        window, main_window_dialogs, monkeypatch, slot_errors, column):
    """An accepted edit rebuilds the row with the list listening again. If
    the rebuilt box still shows the old mark (its row data lags the section),
    setting it from the trace must not start a second edit."""
    table = _drawn_list(window, monkeypatch)
    start = getattr(_trace(window), ATTRS[column])
    calls = _count_calls(monkeypatch, window.field, METHODS[column])
    real_update = table.updateData

    def lagging_update(names, *args, **kwargs):
        real_update(names, *args, **kwargs)
        if MINE in names:
            table.process_check_event = False
            _box(table, column).setCheckState(CHECKED if start else UNCHECKED)
            table.process_check_event = True  # as DataTable.setRow leaves it

    monkeypatch.setattr(table, "updateData", lagging_update)
    _click(table, column)

    assert len(calls) == 1
    assert getattr(_trace(window), ATTRS[column]) is not start
    assert _shown(table, column) is not start
    assert table.process_check_event
    assert table.temp_selected is None
    assert slot_errors == []


def test_an_accepted_hide_of_a_row_the_filter_then_drops(
        window, main_window_dialogs, monkeypatch, slot_errors):
    """With only unhidden traces listed, an accepted Hidden click removes
    the row: the list keeps listening and edits nothing else."""
    table = _drawn_list(window, monkeypatch)
    assert _trace(window).hidden is False
    table.hide_filter = "unhidden"
    table.createTable(table.section)
    calls = _count_calls(monkeypatch, window.field, "hideTraces")

    _click(table, "Hidden")

    assert len(calls) == 1
    assert _trace(window).hidden is True
    assert MINE not in [table.table.item(r, 0).text()
                        for r in range(table.table.rowCount())]
    assert table.process_check_event
    assert table.temp_selected is None
    assert slot_errors == []


def test_a_row_the_section_shown_lacks_keeps_its_mark(
        window, main_window_dialogs, monkeypatch, slot_errors):
    """In the gap where a row comes from series data the section shown does
    not have yet, a click edits nothing, so the box goes back to what the
    row says."""
    from tests.test_trace_table_row_desync import _trace as _row_trace

    table = _trace_list(window, monkeypatch)
    section = window.series.loadSection(table.section.n)
    section.addTrace(_row_trace(MINE), log_event=False)
    window.series.data.updateSection(
        section, update_traces=True, log_events=False)
    table.updateData([MINE])
    assert not table.getTraces([(MINE, 0)])

    for column in ATTRS:
        start = _shown(table, column)
        _click(table, column)
        assert _shown(table, column) is start
        assert table.process_check_event
        assert table.temp_selected is None
    assert slot_errors == []
