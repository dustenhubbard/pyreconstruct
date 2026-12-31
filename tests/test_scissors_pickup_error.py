"""A Scissors pickup that stops with an error leaves the trace where it was.

The pickup takes the clicked trace out of the section and redraws. When that
redraw failed, the trace stayed out: Save wrote the section without it, and
Backspace put the palette's trace in its place.

Driven against a real `MainWindow` over a writable copy of a real series, with
the local store off and on.
"""
import sys

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS
from tests.test_find_shown_traces import _reopened, roi_mode, window  # noqa: F401  (fixtures)
from tests.test_focus_entry_hidden_trace import _click, _key
from tests.test_redraw_after_failed_draw import _assert_all_drawn
from tests.test_trace_import_rollback_gui import store  # noqa: F401  (fixture)

pytestmark = pytest.mark.gui

# the step that fails, and how many calls of it work first
DESELECT, REDRAW = ("generateTraceLayer", 0), ("generateTraceLayer", 1)
REMOVAL, LINE, MENUS = ("deleteTraces", 0), ("traceToPix", 0), ("checkActions", 0)


def _contours(window):  # noqa: F811
    """Every trace of the section shown, in order."""
    return {
        name: [([tuple(round(c, 4) for c in p) for p in t.points], tuple(t.color), t.closed, t.hidden)
               for t in contour]
        for name, contour in window.field.section.contours.items() if len(contour)
    }


@pytest.fixture
def before(window):  # noqa: F811
    """`prior` has three traces, at x = 2, 4 and 6. The last edit moved `other`.
    The section's traces before that edit and after it."""
    section = window.field.section
    for x in (4, 6):
        trace = section.contours["prior"][0].copy()
        trace.points = [(px + x - 2, py) for px, py in trace.points]
        section.addTrace(trace, log_event=False)
    window.field.saveState()
    window.field.generateView()
    unmoved = _contours(window)
    _click(window, 8)
    _key(window, Qt.Key_Right)
    return unmoved, _contours(window)


def _pickup_fails(window, monkeypatch, failing=REDRAW, error=MemoryError):  # noqa: F811
    """Click the trace at x = 4 with the Scissors while a step fails, then move
    the mouse with the button down and let go."""
    field, (step, after), calls, errors = window.field, failing, [], []
    owner = {"deleteTraces": field.section, "checkActions": window}.get(step, field.section_layer)
    window.mouse_palette.activateModeButton("Scissors")
    pos = field.section_layer.pointToPix((4, 3), qpoint=True)
    real = getattr(owner, step)

    def fail(*args, **kwargs):
        calls.append(step)
        if len(calls) > after:
            raise error(step)
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sys, "excepthook", lambda kind, e, trace: errors.append(kind))
        patch.setattr(owner, step, fail)
        try:
            QTest.mousePress(field, Qt.LeftButton, Qt.NoModifier, pos)
        except error:  # some PySide versions raise it here, not in the hook
            errors.append(error)
    QTest.mouseMove(field, pos + QPoint(40, 40))
    QTest.mouseRelease(field, Qt.LeftButton, Qt.NoModifier, pos + QPoint(40, 40))
    QApplication.processEvents()
    assert errors == [error]


@pytest.mark.parametrize("then", ["save", "backspace", "section", "tool", "undo"])
def test_the_trace_is_in_the_file_after_a_pickup_that_failed(
    window, monkeypatch, before, then  # noqa: F811
):
    n = window.field.section.n
    _pickup_fails(window, monkeypatch)

    if then == "backspace":
        window.backspace()
    elif then == "section":
        window.changeSection(n + 1)
    elif then == "tool":
        window.mouse_palette.activateModeButton("Pointer")
    elif then == "undo":
        window.undo_act.trigger()

    assert _reopened(window, n)["prior"] == [2, 4, 6]
    window.changeSection(n)
    assert _contours(window) == before[0 if then == "undo" else 1]


@pytest.mark.parametrize(
    "failing", [DESELECT, REMOVAL, REDRAW, LINE, MENUS],
    ids=["deselect", "removal", "redraw", "line", "menus"])
@pytest.mark.parametrize("error", [MemoryError, KeyboardInterrupt])
def test_a_pickup_that_failed_changes_nothing(
    window, monkeypatch, before, failing, error  # noqa: F811
):
    field, section = window.field, window.field.section
    tracked = (section.added_traces, section.removed_traces) = [], []
    traces = section.contours["prior"].getTraces()
    template = field.tracing_trace.name
    logs = len(field.series.log_set.all_logs)

    _pickup_fails(window, monkeypatch, failing, error)

    assert section.contours["prior"].getTraces() == traces
    assert (section.added_traces, section.removed_traces) == tracked == ([], [])
    section._assertColumnsMatchObjectModel("a pickup that failed")
    assert (field.mouse_mode, field.tracing_trace.name) == (SCISSORS, template)
    assert field.current_trace == [] and field.mouse_boundary_timer is None
    assert len(field.series.log_set.all_logs) == logs

    window.backspace()
    assert _contours(window) == before[1]
    field.deselectAllTraces()  # redraws the traces only
    _assert_all_drawn(window)

    # the next cut works
    _click(window, 4)
    assert field.is_line_tracing and field.tracing_trace is traces[1]
    field.lineRelease(override=True)
    assert _reopened(window, section.n)["prior"] == pytest.approx([2, 4, 6], abs=0.02)
