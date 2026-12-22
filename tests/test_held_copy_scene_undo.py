"""The 3D scene's own Undo and Redo, while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy (test_trace_import_rollback_gui.py).
An Undo or Redo in the 3D scene that brings back an object the scene no
longer has (Undo of a removal, Redo of an addition) builds its mesh again
from every section file. With a held copy that cannot be read, the step moved
between the scene's Undo and Redo first and then stopped at the read in a
Task Error: the object did not come back and the step was gone. Such a step
is now refused whole, with the held-copy notice, before the scene or its
history changes, and works once the section reads again. A step that only
moves or recolors what is already in the scene reads no section and works on
a held copy as before.

Driven through the real window and the real scene history, under both store
settings, with the 3D viewer built offscreen as the 3D scene tests build it.
"""
import copy

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import (
    _moved_and_undone,
    _scene,
    _with_other,
)
from tests.test_trace_import_rollback_gui import (
    MINE,
    _held_copy,
    _notice,
    _read_again,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


def _held_as(window, monkeypatch, tmp_path, held_as):
    """A held copy of the first section, shown or kept as the one shown
    before. Returns (raised, unreadable, first section number)."""
    first, second = sorted(window.series.sections)[:2]
    raised, unreadable, _ = _held_copy(
        window, monkeypatch, tmp_path, prepare=_with_other)
    if held_as == "kept":
        window.changeSection(second)
        assert window.field.b_section.n == first
        assert window.field.b_section.predatesPutBack()
    else:
        assert window.field.section.predatesPutBack()
    return raised, unreadable, first


def _removed(window, viewer):
    """MINE in the scene, then removed from it as one scene step: Undo would
    bring it back. Returns the step to take."""
    from tests.test_3d_scene_follows_open_series import _mesh

    obj = viewer.plt.objs.add(_mesh(), window.series, MINE, "object", (1, 1, 1), 1)
    viewer.plt.selected = [obj]
    viewer.plt.removeSelected()
    assert list(viewer.plt.objs.values()) == [] and len(viewer.undo_states) == 1
    return lambda: viewer.undo()


def _added_and_undone(window, viewer):
    """MINE added to the scene as one scene step, and the addition undone:
    Redo would bring it back. Returns the step to take."""
    from tests.test_3d_scene_follows_open_series import _mesh

    viewer.saveState()
    viewer.plt.objs.add(_mesh(), window.series, MINE, "object", (1, 1, 1), 1)
    viewer.undo()
    assert list(viewer.plt.objs.values()) == [] and len(viewer.redo_states) == 1
    return lambda: viewer.undo(redo=True)


STEPS = {"undo of a removal": _removed, "redo of an addition": _added_and_undone}


def _scene_now(viewer):
    """The scene's objects and its two history stacks."""
    return (
        [(o.name, o.type, o.series_fp, copy.deepcopy(o.tform))
         for o in viewer.plt.objs.values()],
        list(viewer.undo_states),
        list(viewer.redo_states),
    )


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("step", list(STEPS))
def test_a_scene_step_that_rebuilds_a_mesh_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, step, held_as):
    """Undo of a removal or Redo of an addition, in the scene, with a held
    copy shown or kept: the step says why, reads no section, shows no error,
    and leaves the scene, both of its history stacks and the series as they
    were. Once the section reads again, the same step brings the object back
    and moves one step across the stacks."""
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, held_as)
    viewer, reads, errors = _scene(window, monkeypatch)
    take = STEPS[step](window, viewer)
    held_notices.clear()
    reads.clear()
    before = _scene_now(viewer)
    attrs = copy.deepcopy(window.series.obj_attrs)
    modified = window.series.modified

    take()

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert errors == [] and reads == []
    assert _scene_now(viewer) == before
    assert window.series.obj_attrs == attrs
    assert window.series.modified == modified

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()
    undos, redos = len(viewer.undo_states), len(viewer.redo_states)

    take()

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads
    assert [o.name for o in viewer.plt.objs.values()] == [MINE]
    if step == "undo of a removal":
        assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos - 1, redos + 1)
    else:
        assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos + 1, redos - 1)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_a_scene_step_that_moves_in_place_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """The control: a move in the scene, undone and redone on a held copy,
    reads no section and is not refused; the object moves back and forth."""
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, held_as)
    viewer, reads, errors = _scene(window, monkeypatch)
    held_notices.clear()
    reads.clear()

    obj = _moved_and_undone(window, viewer, MINE)
    viewer.undo(redo=True)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert obj.tform[0][3] == 3
    assert list(viewer.plt.objs.values()) == [obj]
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (1, 0)
