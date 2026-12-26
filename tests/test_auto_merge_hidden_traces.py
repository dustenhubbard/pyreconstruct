"""Auto-merge leaves alone the traces the field does not draw.

With "Only merge selected traces" off, a closed trace drawn over a hidden
trace of the same object merged into it. The hidden trace goes first in a
merge, so the result was hidden too: the drawing vanished, stayed selected,
and the next arrow key moved it unseen.

A trace of a hidden group counts as hidden, although drawing its object turns
the group back on: nobody could see that trace while drawing over it.

Driven through the live `MainWindow`: real clicks and drags on the field, real
keys, the Undo and Redo actions, Save and a reopen.
"""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes.trace import Trace
from PyReconstruct.modules.gui.main.field_widget_5_mouse import (
    CLOSEDTRACE,
    SCISSORS,
    STAMP,
)

pytestmark = pytest.mark.gui

NAME = "hidden_merge"
GROUP = "hidden_merge_group"

# where the traces lie, as (left, right); all are 3 to 5 in y
UNDER = (3, 5)      # already there, and under the drawing
BESIDE = (6, 8)     # already there, and under the drawing's other end
DRAWN = (4, 5.5)    # the drawing, over UNDER only
WIDE = (4, 7)       # a drawing over both


@pytest.fixture
def window(main_window, local_series_settings):
    series = local_series_settings(main_window)
    series.setOption("auto_merge", True)
    series.setOption("auto_merge_selected_only", False)
    series.setOption("roll_average", False)
    field = main_window.field
    section = field.section
    section.align_locked = False
    section.deselectAllTraces()
    main_window.show()
    main_window.activateWindow()
    x, y = section.tform.map(5, 5)
    series.window = [x - 5, y - 5, 10, 10]
    field.generateView()
    field.setTracingTrace(Trace(NAME, (0, 255, 0), True))
    QApplication.processEvents()
    return main_window


def _corners(span):
    left, right = span
    return [(left, 3), (right, 3), (right, 5), (left, 5)]


def _add(window, span, hidden=False):
    trace = Trace(NAME, (255, 0, 0), True)
    trace.points = _corners(span)
    trace.hidden = hidden
    window.field.section.addTrace(trace, log_event=False)
    return trace


def _ready(window):
    """Record the traces just added as the state Undo goes back to."""
    window.field.section.deselectAllTraces()
    window.field.saveState()
    window.field.generateView()


def _hide_group(window):
    """Put the object in a group and hide that group, as View > Groups does."""
    window.series.object_groups.add(group=GROUP, obj=NAME)
    window.series.groups_visibility[GROUP] = False
    window.createMenuBar()
    window.field.section.setGroupVisibility(window.series.groups_visibility)
    window.field.generateView()


def _pos(window, point):
    pos = window.field.section_layer.pointToPix(point, qpoint=True)
    assert window.field.rect().contains(pos)
    return pos


def _click_line(window, span):
    """Click each corner, then right-click to finish."""
    window.series.setOption("trace_mode", "poly")
    window.field.setMouseMode(CLOSEDTRACE)
    for point in _corners(span):
        QTest.mouseClick(window.field, Qt.LeftButton, Qt.NoModifier, _pos(window, point))
    QTest.mouseClick(window.field, Qt.RightButton, Qt.NoModifier, _pos(window, (9, 9)))
    QApplication.processEvents()


def _scribble(window, span):
    """Hold the button down around the outline, then let go."""
    window.series.setOption("trace_mode", "scribble")
    window.field.setMouseMode(CLOSEDTRACE)
    first, *others = [_pos(window, point) for point in _corners(span)]
    QTest.mousePress(window.field, Qt.LeftButton, Qt.NoModifier, first)
    for pos in others:
        QTest.mouseMove(window.field, pos)
    QTest.mouseRelease(window.field, Qt.LeftButton, Qt.NoModifier, others[-1])
    QApplication.processEvents()


def _key(window, key):
    window.activateWindow()
    window.field.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is window.field
    QTest.keyClick(window.field, key)
    QApplication.processEvents()


def _span(trace):
    xs = [x for x, _ in trace.points]
    return round(min(xs), 1), round(max(xs), 1)


def _state(section):
    """Each trace of the object as (left, right, hidden)."""
    return sorted(
        (*_span(t), t.hidden) for t in section.tracesAsList() if t.name == NAME
    )


def _selected(window):
    return [_span(t) for t in window.field.section.selected_traces]


def _drawn(window):
    window.field.generateView()
    layer = window.field.section_layer
    return sorted(
        _span(t) for t in window.field.section.tracesAsList()
        if t.name == NAME and layer.trace_visibile_p(t)
    )


draws = pytest.mark.parametrize("draw", [_click_line, _scribble])


@draws
def test_a_drawing_over_a_hidden_trace_stays_in_view(window, draw):
    under = _add(window, UNDER, hidden=True)
    points = list(under.points)
    _ready(window)
    n = window.field.section.n

    draw(window, DRAWN)

    drawn = [(3, 5, True), (4, 5.5, False)]
    assert _state(window.field.section) == drawn
    assert _drawn(window) == [DRAWN]
    assert _selected(window) == [DRAWN]
    assert list(under.points) == points

    _key(window, Qt.Key_Right)
    moved = [(3, 5, True), (4.1, 5.6, False)]
    assert _state(window.field.section) == moved

    window.undo_act.trigger()
    assert _state(window.field.section) == drawn
    window.undo_act.trigger()
    assert _state(window.field.section) == [(3, 5, True)], (
        "one Undo must take back the whole drawing"
    )
    window.redo_act.trigger()
    window.redo_act.trigger()
    assert _state(window.field.section) == moved

    window.saveToJser(notify=False)
    window.openSeries(jser_fp=window.series.jser_fp, query_prev=False)
    QApplication.processEvents()
    section = window.series.loadSection(n)
    assert _state(section) == moved
    kept = next(t for t in section.tracesAsList() if t.name == NAME and t.hidden)
    assert [tuple(p) for p in kept.points] == points


@draws
def test_a_drawing_leaves_a_trace_of_a_hidden_group_alone(window, draw):
    _add(window, UNDER)
    _ready(window)
    _hide_group(window)
    assert _drawn(window) == []

    draw(window, DRAWN)

    # drawing turns the group back on, so both are in view now
    assert window.series.groups_visibility[GROUP] is True
    assert _state(window.field.section) == [(3, 5, False), (4, 5.5, False)]
    assert _drawn(window) == [UNDER, DRAWN]
    assert _selected(window) == [DRAWN]

    _key(window, Qt.Key_Right)
    assert _state(window.field.section) == [(3, 5, False), (4.1, 5.6, False)]
    window.undo_act.trigger()
    window.undo_act.trigger()
    assert _state(window.field.section) == [(3, 5, False)]


@draws
def test_only_the_visible_traces_merge(window, draw):
    _add(window, UNDER, hidden=True)
    _add(window, BESIDE)
    _ready(window)

    draw(window, WIDE)

    assert _state(window.field.section) == [(3, 5, True), (4, 8, False)]
    assert _selected(window) == [(4, 8)]
    window.undo_act.trigger()
    assert _state(window.field.section) == [(3, 5, True), (6, 8, False)]


@draws
@pytest.mark.parametrize("by_group", [False, True])
def test_show_all_still_merges_hidden_traces(window, draw, by_group):
    """Show all draws them, so they merge. The result keeps the first trace's
    attributes, its hidden state included."""
    _add(window, UNDER, hidden=not by_group)
    _ready(window)
    if by_group:
        _hide_group(window)
    _key(window, Qt.Key_A)
    assert window.field.show_all_traces
    assert _drawn(window) == [UNDER]

    draw(window, DRAWN)

    assert _state(window.field.section) == [(3, 5.5, not by_group)]
    assert _drawn(window) == [(3, 5.5)]


def test_a_scissors_cut_leaves_a_hidden_trace_alone(window):
    _add(window, UNDER, hidden=True)
    _add(window, DRAWN)
    _ready(window)
    before = _state(window.field.section)
    field = window.field

    window.mouse_palette.activateModeButton("Scissors")
    assert field.mouse_mode == SCISSORS
    QTest.mouseClick(field, Qt.LeftButton, Qt.NoModifier, _pos(window, (5.5, 5)))
    assert field.is_scissoring
    QTest.mouseClick(field, Qt.RightButton, Qt.NoModifier, _pos(window, (9, 9)))
    QApplication.processEvents()

    assert not field.is_scissoring
    assert _state(field.section) == before
    assert _selected(window) == [DRAWN]


def test_a_stamp_merges_with_nothing(window):
    _add(window, UNDER, hidden=True)
    _add(window, BESIDE)
    _ready(window)
    stamp = Trace(NAME, (0, 255, 0), True)
    stamp.points = [(-1.5, -1), (1.5, -1), (1.5, 1), (-1.5, 1)]
    window.field.setTracingTrace(stamp)
    window.field.setMouseMode(STAMP)

    pos = _pos(window, (5.5, 4))
    QTest.mouseClick(window.field, Qt.LeftButton, Qt.NoModifier, pos)
    QApplication.processEvents()

    assert len(_state(window.field.section)) == 3


def test_a_drawing_under_hide_all_adds_and_merges_nothing(window):
    _add(window, UNDER, hidden=True)
    _add(window, BESIDE)
    _ready(window)
    before = _state(window.field.section)
    window.field.toggleHideAllTraces()

    _click_line(window, WIDE)

    assert _state(window.field.section) == before


def test_merge_traces_still_merges_a_hidden_trace_shown_by_show_all(window):
    """The command works on the selection, whatever auto-merge leaves alone."""
    field = window.field
    under = _add(window, UNDER, hidden=True)
    drawn = _add(window, DRAWN)
    _ready(window)
    _key(window, Qt.Key_A)
    field.section.selected_traces = [drawn, under]

    field.mergeTraces()

    assert _state(field.section) == [(3, 5.5, False)]


def test_auto_merge_called_on_its_own_leaves_a_hidden_trace_alone(window):
    """Without a list from the caller, what the field draws now decides."""
    _add(window, UNDER, hidden=True)
    _ready(window)
    field = window.field

    field.newTrace(
        field.section.tform.map(_corners(DRAWN)), field.tracing_trace,
        points_as_pix=False, reduce_points=False,
    )
    field.autoMerge()

    assert _state(field.section) == [(3, 5, True), (4, 5.5, False)]
