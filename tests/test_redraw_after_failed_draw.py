"""After a redraw that stopped with an error, nothing is picked from the old
picture, and the next redraw draws every trace that can be selected.

The error could leave the layer with a short list of the traces in view, which
the next redraw used again. `Select all traces` then selected a trace nobody
could see, and the next arrow key moved it. A view that moved before the error
let a click pick a trace of the new view, which the picture didn't show.

Driven against a real `MainWindow` over a writable copy of a real series, with
the local store off and on.
"""
import sys
from contextlib import contextmanager
from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt

from PyReconstruct.modules.datatypes import Flag, Trace
from PyReconstruct.modules.gui.table.object import QuickDialog
from tests.test_find_shown_traces import (  # noqa: F401  (fixtures)
    _hide_group,
    _list,
    _reopened,
    roi_mode,
    window,
)
from tests import test_zarr_layer_pixel_map as labels
from tests.test_focus_entry_hidden_trace import _click, _key
from tests.test_quick_drag import _drag
from tests.test_trace_import_rollback_gui import store  # noqa: F401  (fixture)

pytestmark = pytest.mark.gui


@contextmanager
def _failing(window, monkeypatch, step, after=0, layer=None):  # noqa: F811
    """Stop the one redraw in here with an error at this step of the layer."""
    layer, errors, calls = layer or window.field.section_layer, [], []
    real = getattr(layer, step)

    def fail(*args, **kwargs):
        calls.append(args)
        if len(calls) > after:
            raise MemoryError(step)
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sys, "excepthook", lambda kind, error, trace: errors.append(error))
        patch.setattr(layer, step, fail)
        try:
            yield calls
        except MemoryError as error:  # not from a menu command
            errors.append(error)
    assert [str(e) for e in errors] == [step]


def _selected(window):  # noqa: F811
    """The selected traces that `window` added to the series."""
    names = {t.name for t in window.field.section.selected_traces}
    return sorted(names & {"prior", "target", "other"})


def _assert_all_drawn(window):  # noqa: F811
    """The picture and the traces in view are those of a full redraw."""
    field = window.field
    drawn, picture = list(field.section_layer.traces_in_view), field.field_pixmap.toImage()
    field.generateView()
    assert [t.name for t in drawn] == [t.name for t in field.section_layer.traces_in_view]
    assert picture == field.field_pixmap.toImage()


def _delete_group(window, monkeypatch, group):  # noqa: F811
    monkeypatch.setattr(QuickDialog, "get", lambda *a, **k: ([group], True))
    _list(window, "object").deletegroup_act.trigger()


# --- an error while the traces are drawn --------------------------------------

@pytest.mark.parametrize("step, then", [
    ("_selectedPens", "select all"),
    ("_drawTrace", "select all"),
    ("_drawTrace", "hide image"),
    ("_drawFlag", "hide image"),
])
def test_the_redraw_after_one_that_failed_draws_every_trace(
    window, monkeypatch, step, then  # noqa: F811
):
    window.series.setOption("show_flags", "all")
    n = window.field.section.n
    window.field.section.addFlag(Flag("spot", 3, 7, n, (255, 255, 0)), log_event=False)
    _hide_group(window, "masked", "prior", "other")

    with _failing(window, monkeypatch, step):
        window.masked_viz_act.trigger()
    if then == "select all":
        window.selectall_act.trigger()
        assert _selected(window) == ["other", "prior"]
    else:
        window.hideimage_act.trigger()

    _assert_all_drawn(window)


def test_an_error_while_a_trace_is_painted_ends_the_painter(window, monkeypatch):  # noqa: F811
    with _failing(window, monkeypatch, "_drawTrace", after=1) as calls:
        window.showall_act.trigger()
    assert not calls[-1][0].isActive()


# "generateImageLayer" from here on: the image can't be read

@pytest.mark.parametrize("step", ["generateImageLayer", "_cullMask"])
def test_what_a_failed_redraw_was_to_show_is_drawn_by_the_next(
    window, monkeypatch, step  # noqa: F811
):
    with _failing(window, monkeypatch, step):
        window.showall_act.trigger()

    window.selectall_act.trigger()

    assert _selected(window) == ["other", "prior", "target"]
    _assert_all_drawn(window)


@pytest.mark.parametrize("step", ["generateImageLayer", "_selectedPens"])
def test_a_trace_whose_group_was_hidden_is_not_picked_after_an_error(
    window, monkeypatch, step  # noqa: F811
):
    """The old picture still shows it, but no later redraw would."""
    n = window.field.section.n
    window.series.object_groups.add(group="masked", obj="prior")
    window.series.groups_visibility["masked"] = True
    window.createMenuBar()
    with _failing(window, monkeypatch, step):
        window.masked_viz_act.trigger()

    _click(window, 2)

    assert _selected(window) == []
    _key(window, Qt.Key_Right)
    assert _reopened(window, n)["prior"] == [2]


def _look_at(window, x):  # noqa: F811
    """A close view with the square at x in the middle."""
    field = window.field
    cx, cy = field.section.tform.map(x + 0.5, 3.5)
    window.series.window = [cx - 1, cy - 1, 2, 2]
    field.generateView()


def _lasso(field):
    """A drag with the Pointer around the square in the middle of the view."""
    center = QPoint(*(d // 2 for d in field.pixmap_dim))
    d = int(0.9 * min(field.pixmap_dim) / 2)
    ring = [QPoint(d, -d), QPoint(d, d), QPoint(-d, d), QPoint(-d, -d)]
    _drag(field, center + ring[-1], [center + p for p in ring], elapsed=1)


@pytest.mark.parametrize("fails", ["image", "second section"])
def test_nothing_is_picked_from_the_old_picture_of_a_moved_view(
    window, monkeypatch, fails  # noqa: F811
):
    field = window.field
    n = field.section.n
    if fails == "second section":
        x, y = field.section.tform.map(8.5, 3.5)
        window.changeSection(n + 1)
        corners = [(x, y), (x + 0.5, y), (x, y + 0.5)]
        behind = Trace("behind", (255, 0, 0), True)
        behind.points = [field.section.tform.map(*p, inverted=True) for p in corners]
        field.section.addTrace(behind)
        field.section.clearTracking()  # as a save does
        window.changeSection(n)
        window.blend_act.trigger()
    _look_at(window, 2)
    layer = field.b_section_layer if fails == "second section" else None
    with _failing(window, monkeypatch, "generateImageLayer", layer=layer):
        _look_at(window, 8)

    _click(window, 8.5)
    assert _selected(window) == []
    _lasso(field)
    assert _selected(window) == []
    _key(window, Qt.Key_Backspace)

    field.deselectAllTraces()  # redraws the traces only
    if fails == "second section":
        assert "behind" in [t.name for t in layer.traces_in_view]
    _assert_all_drawn(window)
    _lasso(field)
    assert _selected(window) == ["other"]
    assert _reopened(window, n) == {"prior": [2], "target": [5], "other": [8]}


def test_no_label_is_picked_from_the_old_picture_of_a_moved_view(
    window, monkeypatch, tmp_path  # noqa: F811
):
    field = window.field
    monkeypatch.setattr(labels, "K", 2000)  # labels that reach the squares
    overlay = field.zarr_layer = labels._build(window.series, tmp_path)[0]
    overlay.placement = replace(overlay.placement, sections=(field.section.n,))
    _look_at(window, 2)
    with _failing(window, monkeypatch, "generateZarrLayer", layer=overlay):
        _look_at(window, 8)

    _click(window, 8.5)
    assert overlay.selected_ids == [] and _selected(window) == []

    field.generateView()
    _click(window, 8.5)
    assert len(overlay.selected_ids) == 1


def test_a_group_shown_again_is_drawn_by_a_redraw_of_the_traces(window):  # noqa: F811
    _hide_group(window, "masked", "prior")
    window.series.groups_visibility["masked"] = True
    window.field.applyGroupVisibility()
    window.field.section.clearTracking()

    window.selectall_act.trigger()

    assert "prior" in _selected(window)
    _assert_all_drawn(window)


# --- an open scissors cut -----------------------------------------------------

@pytest.mark.parametrize("groups", ["one group", "two groups"])
@pytest.mark.parametrize("command", ["View > Groups", "Delete group..."])
def test_the_cut_and_the_groups_traces_are_drawn_after_an_unreadable_image(
    window, monkeypatch, command, groups  # noqa: F811
):
    """Showing or deleting a group backs out of the cut, which redraws. In two
    hidden groups, `other` stays hidden and only the cut's trace comes back."""
    field = window.field
    _hide_group(window, "masked", "other")
    if groups == "two groups":
        _hide_group(window, "second", "other")
    window.mouse_palette.activateModeButton("Scissors")
    _click(window, 2)
    assert field.is_scissoring and not len(field.section.contours["prior"])

    with _failing(window, monkeypatch, "generateImageLayer"):
        if command == "View > Groups":
            window.masked_viz_act.trigger()
        else:
            _delete_group(window, monkeypatch, "masked")
    window.selectall_act.trigger()

    assert _selected(window) == (["other", "prior"] if groups == "one group" else ["prior"])
    _assert_all_drawn(window)


def test_a_trace_selected_during_a_cut_is_deselected_when_its_group_is_hidden(
    window, monkeypatch  # noqa: F811
):
    n = window.field.section.n
    window.series.object_groups.add(group="masked", obj="other")
    window.series.groups_visibility["masked"] = True
    window.createMenuBar()
    window.mouse_palette.activateModeButton("Scissors")
    _click(window, 2)
    window.selectall_act.trigger()
    assert "other" in _selected(window)

    with _failing(window, monkeypatch, "generateImageLayer"):
        window.masked_viz_act.trigger()

    assert "other" not in _selected(window)
    _key(window, Qt.Key_Right)
    assert _reopened(window, n)["other"] == [8]
