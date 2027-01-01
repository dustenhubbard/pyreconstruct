"""A Scissors pickup whose redraw fails leaves the trace where it was.

The pickup took the clicked trace out of the section and then redrew. When that
redraw failed, the trace stayed out: Save wrote the section without it, and
Backspace put the palette's trace in its place. Now the trace is taken out last.

Driven against a real `MainWindow` over a writable copy of a real series, with
the local store off and on.
"""
import sys
from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Transform
from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS
from tests.test_find_shown_traces import _reopened, roi_mode, window  # noqa: F401  (fixtures)
from tests.test_focus_entry_hidden_trace import _click, _key
from tests.test_redraw_after_failed_draw import _assert_all_drawn, labels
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


def _state(section):
    """What an edit changes: each trace with its id, and the tracking lists."""
    return (
        {name: [(t, section.traceID(t)) for t in contour]
         for name, contour in section.contours.items()},
        list(section.added_traces), list(section.removed_traces), list(section.temp_hide),
        set(section.modified_contours),
    )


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
    traces = section.contours["prior"].getTraces()
    state = _state(section)
    template = field.tracing_trace.name
    logs = len(field.series.log_set.all_logs)

    _pickup_fails(window, monkeypatch, failing, error)

    assert _state(section) == state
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


def test_no_trace_is_picked_until_a_redraw_has_worked(window, monkeypatch, before):  # noqa: F811
    field = window.field
    _pickup_fails(window, monkeypatch)

    _click(window, 4)
    assert not field.is_scissoring

    field.generateView()
    _click(window, 4)
    assert field.is_scissoring and field.scissors_index == 1


def test_backspace_deletes_nothing_after_the_overlays_redraw_failed(
    window, monkeypatch, before, tmp_path  # noqa: F811
):
    """With a labels overlay, the pickup's first redraw comes before the field
    clears its selection."""
    field = window.field
    field.deselectAllTraces()
    _click(window, 4)
    assert len(field.section.selected_traces) == 1
    overlay = field.zarr_layer = labels._build(window.series, tmp_path)[0]
    overlay.placement = replace(overlay.placement, sections=(field.section.n,))
    field.generateView()

    _pickup_fails(window, monkeypatch, DESELECT)
    _key(window, Qt.Key_Backspace)
    field.zarr_layer = None

    assert _reopened(window, field.section.n)["prior"] == [2, 4, 6]


@pytest.mark.parametrize("step", ["checkActions", "update"])
def test_an_error_after_the_removal_leaves_a_cut_that_save_ends(
    window, monkeypatch, before, step  # noqa: F811
):
    field, owner = window.field, window if step == "checkActions" else window.field
    real, failed = getattr(owner, step), []

    def fail(*args, **kwargs):
        if field.is_line_tracing and not failed:
            assert len(field.section.contours["prior"]) == 2
            assert field.is_scissoring and field.mouse_boundary_timer.isActive()
            failed.append(step)
            raise MemoryError(step)
        return real(*args, **kwargs)

    window.mouse_palette.activateModeButton("Scissors")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "excepthook", lambda *error: None)
        patch.setattr(owner, step, fail)
        try:
            _click(window, 4)
        except MemoryError:  # as in _pickup_fails
            pass
    assert failed and field.is_line_tracing

    window.save_act.trigger()
    assert field.mouse_boundary_timer is None
    assert _reopened(window, field.section.n)["prior"] == [2, 4, 6]
    assert _contours(window) == before[1]


def test_an_ordinary_pickup_and_cancel(window, before):  # noqa: F811
    field, section = window.field, window.field.section
    states = field.series_states[section.n]
    history = (list(states.undo_states), list(states.redo_states))
    first, picked, last = section.contours["prior"].getTraces()
    window.mouse_palette.activateModeButton("Scissors")

    _click(window, 4)
    assert field.tracing_trace is picked and field.scissors_index == 1
    assert section.contours["prior"].getTraces() == [first, last]
    assert (section.added_traces, section.removed_traces) == ([], [picked])
    assert section.temp_hide == [] and section.selected_traces == []
    assert picked not in field.section_layer.traces_in_view
    _assert_all_drawn(window)

    field.cancelScissors()
    assert section.contours["prior"].getTraces() == [first, picked, last]
    assert (section.added_traces, section.removed_traces) == ([], [])
    assert (states.undo_states, states.redo_states) == history
    assert _contours(window) == before[1]
    _assert_all_drawn(window)


@pytest.mark.parametrize("beside, shown", [(0, 2), (1.2, 0)], ids=["in the box", "beside it"])
def test_the_roi_box_shows_the_same_traces_at_the_pickup_and_after(
    window, before, beside, shown  # noqa: F811
):
    """An object with its own, stretched alignment can count as inside the ROI
    box by its saved radius and not by its traces as they are drawn. While a cut
    is open the drawn traces count, so they do at the pickup too."""
    field, section = window.field, window.field.section
    section.tforms["pinned"] = Transform([1, 0, 0, 0, 3, 0])
    window.series.setAttr("prior", "alignment", "pinned")
    section.modified_contours.add("prior")
    field.saveState()
    field.roi_box_on = field.roi_keep_whole = True
    field.roi_box_center = section.tform.map(4.5, 3.5 + beside)
    field.roi_box_size = (0.2, 0.2)
    field.generateView()

    def drawn():
        return sum(t.name == "prior" for t in field.section_layer.traces_in_view)

    window.mouse_palette.activateModeButton("Scissors")
    assert drawn() == 3
    marks = set(section.modified_contours)
    _click(window, 4)
    assert field.is_scissoring and section.modified_contours == marks
    assert drawn() == shown
    field.generateView(generate_image=False)
    assert drawn() == shown
    field.cancelScissors()
    assert drawn() == 3


def test_an_interrupt_while_the_object_is_marked_leaves_the_trace_shown(
    window, monkeypatch, before  # noqa: F811
):
    """The pickup's redraw needs two marks, the hidden trace and the edited
    object. An interrupt at the second one takes the first one back."""
    class Marks(set):
        def stop(self, *args):
            raise KeyboardInterrupt
        add = __or__ = stop

    field, section = window.field, window.field.section
    picked = section.contours["prior"][1]
    window.mouse_palette.activateModeButton("Scissors")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "excepthook", lambda *error: None)
        patch.setattr(section, "modified_contours", Marks())
        try:
            _click(window, 4)
        except KeyboardInterrupt:  # as in _pickup_fails
            pass
        assert not field.is_scissoring
        assert section.temp_hide == [] and not section.modified_contours

    field.generateView()
    assert picked in field.section_layer.traces_in_view
    _click(window, 4)
    assert field.is_scissoring and field.tracing_trace is picked


def test_the_removal_is_the_last_step_before_the_cut_is_open(
    window, monkeypatch, before  # noqa: F811
):
    """What the redraw needed is cleared before the trace leaves the section.
    An interrupt during the clearing then can't cost the trace."""
    section = window.field.section
    marks, seen, real = set(section.modified_contours), [], section.deleteTraces

    def remove(*args, **kwargs):
        seen.append((list(section.temp_hide), set(section.modified_contours)))
        return real(*args, **kwargs)

    window.mouse_palette.activateModeButton("Scissors")
    monkeypatch.setattr(section, "deleteTraces", remove)
    _click(window, 4)
    assert window.field.is_scissoring
    assert seen == [([], marks)]
