"""Entering focus mode with X selects only what focus mode draws.

X selects the focused object's traces on the section shown. It used to
select every trace with that name, a hidden one too, so the next Right
Arrow moved a trace nobody could see and Save kept the move. A flag or
z-trace point selected before X must not move either: focus mode draws
neither.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: real clicks select a trace, a flag and a z-trace point,
then the real X and Right Arrow keys, Undo, Redo, Save and reopen.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Trace, Ztrace

pytestmark = pytest.mark.gui

NAME = "entry_focus"


def _add(section, x, hidden):
    trace = Trace(NAME, (0, 255, 0), True)
    trace.points = [(x, 3), (x + 1, 3), (x + 1, 4), (x, 4)]
    trace.hidden = hidden
    section.addTrace(trace, log_event=False)
    return trace


def _state(section):
    """Each trace's (hidden, first x), the flag and the z-trace points."""
    traces = sorted(
        (t.hidden, round(t.points[0][0], 6))
        for t in section.tracesAsList() if t.name == NAME
    )
    flags = [(round(f.x, 6), round(f.y, 6)) for f in section.flags if f.name == "entry"]
    zpoints = [tuple(round(c, 6) for c in p) for p in section.series.ztraces["entry"].points]
    return traces, flags, zpoints


def _key(window, key):
    """A key press on the widget with the keyboard focus, as a user's."""
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is window.field
    QTest.keyClick(window.field, key)
    QApplication.processEvents()


def test_x_then_nudge_moves_the_visible_traces_only(main_window, local_series_settings):
    window = main_window
    field = window.field
    series = local_series_settings(window)
    series.setOption("show_ztraces", True)
    series.setOption("show_flags", "all")
    section = field.section
    n = section.n
    series.ztraces["entry"] = Ztrace("entry", (255, 0, 0), [(5, 5, n)])
    section.addFlag(Flag("entry", 3, 7, n, (255, 255, 0)), log_event=False)
    _add(section, 2, False)
    _add(section, 9, False)     # a visible sibling: focus mode selects it
    _add(section, 7, True)      # hidden: focus mode must leave it alone
    series.setAttr(NAME, "locked", False)
    section.deselectAllTraces()
    field.saveState()

    window.activateWindow()
    window.mouse_palette.activateModeButton("Pointer")
    field.setFocus()
    QApplication.processEvents()
    x, y = section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()
    # the flag, the z-trace point and the visible trace at x = 2, by click
    for point in [(3, 7), (5, 5), (2, 3)]:
        pos = field.section_layer.pointToPix(point, qpoint=True)
        assert field.rect().contains(pos)
        QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, pos)
        QApplication.processEvents()
    assert [len(section.selected_traces), len(section.selected_flags),
            len(section.selected_ztraces)] == [1, 1, 1]
    window.checkActions()

    _key(window, Qt.Key_X)

    assert field.focus_mode == NAME
    before = _state(section)
    assert before == ([(False, 2), (False, 9), (True, 7)], [(3, 7)], [(5, 5, n)])

    _key(window, Qt.Key_Right)

    moved = _state(section)
    assert moved == ([(False, 2.1), (False, 9.1), (True, 7)], [(3, 7)], [(5, 5, n)])

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _state(field.section) == before
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _state(field.section) == moved

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    assert _state(window.series.loadSection(n)) == moved
