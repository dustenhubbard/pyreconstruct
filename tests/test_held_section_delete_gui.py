"""Delete on a section held after a failed import.

A trace import that stops part-way puts the section files back. When the
section shown will not read again, the window keeps its copy (a held copy)
and refuses edits to it. Clicking a trace on that copy and pressing
Backspace or Del, or calling the field's delete, is refused with the held
notice: no exception, and the copy, the series data, the history and the
undo record are unchanged. This holds while the section still cannot be
read, and after it can be read again but the window has not read it
(native runs saw a ValueError from Section.removeTrace there). When the
section is read again after the import, the same delete removes the trace.
"""
import sys

import pytest

from tests.test_trace_import_rollback_gui import (
    _held,
    _import_leaving_the_shown_copy_unread,
    _notice,
    _on_trace,
    _other_series,
    _shortcut,
    _state,
)
from tests.test_undo_object_followups import _draw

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

HOST = "hostobj"
TRAVELER = "travobj"

DELETES = {
    "Backspace": lambda window: _shortcut(window, "Backspace").trigger(),
    "field backspace": lambda window: window.field.backspace(),
    "deleteTraces": lambda window: window.field.deleteTraces(),
}


def _hosted_pair(window):
    """HOST and TRAVELER drawn on the first section, TRAVELER hosted by HOST."""
    series = window.series
    first, second = sorted(series.sections)[:2]
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, HOST)
    _draw(window, TRAVELER, offset=0.6)
    series.setObjHosts([TRAVELER], [HOST])
    window.save_act.trigger()
    assert series.host_tree.getDict() == {TRAVELER: [HOST]}


def _click_traveler(window):
    """Select TRAVELER by a pointer click on it, as a user would."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import POINTER

    field = window.field
    field.setMouseMode(POINTER)
    x, y = _on_trace(window, TRAVELER)
    # _on_trace finds the trace, which selects it: start from no selection
    field.section.selected_traces = []
    QTest.mouseClick(field, Qt.LeftButton, pos=QPoint(round(x), round(y)))
    assert [t.name for t in field.section.selected_traces] == [TRAVELER]


@pytest.mark.parametrize("readable", [False, True],
                         ids=["still unreadable", "readable again, not read"])
@pytest.mark.parametrize("how", list(DELETES))
def test_a_delete_on_a_held_copy_is_refused_not_raised(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        how, readable):
    first = sorted(window.series.sections)[0]
    source = _other_series(window, tmp_path)
    _hosted_pair(window)
    raised, unreadable = _import_leaving_the_shown_copy_unread(
        window, monkeypatch, source)
    assert window.field.section.predatesPutBack()
    # the native fault disarms once the import's error is shown: the file
    # reads again, but the window still holds its copy
    unreadable[0] = not readable

    for attempt in range(3):
        _click_traveler(window)
        before = _state(window)
        DELETES[how](window)
        assert raised[1:] == [], f"try {attempt + 1}"
        assert held_notices == [_notice(first)] * (attempt + 1)
        assert _state(window) == before
        assert TRAVELER in _held(window)[first]
        assert window.series.host_tree.getDict() == {TRAVELER: [HOST]}


@pytest.mark.parametrize("how", list(DELETES))
def test_a_delete_on_a_section_read_again_after_the_import_works(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path, how):
    """Control: the import stops part-way, but the shown section reads
    again, so the window reads its copy again and the delete goes through."""
    import PyReconstruct.modules.gui.main.main_window as mw
    from PyReconstruct.modules.datatypes import Series

    series = window.series
    first, _, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    _hosted_pair(window)

    primary = OSError("injected: the other series' third section")
    real_load = Series.loadSection

    def load(s, snum):
        if s is not series and snum == third:
            raise primary
        return real_load(s, snum)

    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: raised.append(e))
    monkeypatch.setattr(mw.FileDialog, "get", lambda *a, **k: str(source))
    monkeypatch.setattr(mw.ImportSeriesDialog, "exec", lambda self: (
        {"traces": [None, [], [], 0.95, True, False, True, "self", ""]}, True,
    ))
    with monkeypatch.context() as m:
        m.setattr(Series, "loadSection", load)
        window.importfromseries_act.trigger()
    assert raised == [primary]
    assert not window.field.section.predatesPutBack()

    undos = len(window.field.series_states[first].undo_states)
    _click_traveler(window)
    DELETES[how](window)
    assert raised == [primary]
    assert held_notices == []
    assert TRAVELER not in _held(window)[first]
    assert HOST in _held(window)[first]
    assert len(window.field.series_states[first].undo_states) == undos + 1
    # the object's last trace: the history records the object's deletion
    assert f"{TRAVELER}, -, Delete object" in str(series.getFullHistory())
