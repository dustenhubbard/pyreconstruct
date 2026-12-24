"""The 3D scene's own Undo and Redo, while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy (test_trace_import_rollback_gui.py).
An Undo or Redo in the 3D scene that brings back an object the scene no
longer has (Undo of a removal, Redo of an addition) builds its mesh again
from the files of the sections it is on. With a held copy that cannot be read, the step moved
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
    OTHER,
    _moved_and_undone,
    _scene,
    _with_other,
)
from tests.test_trace_import_rollback_gui import (
    AXIS,
    MINE,
    _held_copy,
    _notice,
    _read_again,
    _with_axis,
)
from tests.test_undo_object_followups import _delete, _traces

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


def _held_as(window, monkeypatch, tmp_path, held_as, prepare=_with_other):
    """A held copy of the first section, shown or kept as the one shown
    before. Returns (raised, unreadable, first section number)."""
    first, second = sorted(window.series.sections)[:2]
    raised, unreadable, _ = _held_copy(
        window, monkeypatch, tmp_path, prepare=prepare)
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


# what each scene object is, for the tests below: two objects and a z-trace
KINDS = {MINE: "object", OTHER: "object", AXIS: "ztrace"}


def _sources(window, deleted):
    """OTHER and AXIS beside MINE, then the sources named in deleted gone
    from the series: an object's last trace deleted, a z-trace deleted from
    the Z-trace List."""
    _with_other(window)
    _with_axis(window)
    if OTHER in deleted:
        first, second = sorted(window.series.sections)[:2]
        window.changeSection(second)
        _delete(window, _traces(window, OTHER))
        window.changeSection(first)
        assert OTHER not in window.series.data["objects"]
    if MINE in deleted:
        _delete(window, _traces(window, MINE))
        assert MINE not in window.series.data["objects"]
    if AXIS in deleted:
        manager = window.field.table_manager
        window.field.openList("ztrace")
        table = manager.tables["ztrace"][-1]
        rows = table.table
        rows.selectRow(next(
            r for r in range(rows.rowCount()) if rows.item(r, 0).text() == AXIS))
        # offscreen the list cannot take the focus a Delete key press needs
        with pytest.MonkeyPatch.context() as focus:
            focus.setattr(manager, "hasFocus", lambda: table)
            table.backspace()
        assert AXIS not in window.series.ztraces
    window.saveAllData()


def _in_scene(window, viewer, *names):
    """names put in the scene as meshes made here, so that no section is
    read to make them. Returns their scene objects."""
    from tests.test_3d_scene_follows_open_series import _mesh

    return [viewer.plt.objs.add(_mesh(), window.series, n, KINDS[n], (1, 1, 1), 1)
            for n in names]


def _scene_notices(monkeypatch):
    """The notices the scene itself gives, and the questions it asks
    (answered yes)."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    notes, asked = [], []
    monkeypatch.setattr(custom_plotter, "notify", notes.append)
    monkeypatch.setattr(custom_plotter, "notifyConfirm",
                        lambda message, *a, **k: asked.append(message) or True)
    return notes, asked


# the scene objects removed in one step, and the sources then gone from the
# series. In each, a kind asked for has none of its names left, so bringing
# the step back stops before the mesh worker, at the notice that says so
GONE = {
    "an object gone": ([MINE], [MINE], "objects"),
    "a z-trace gone": ([AXIS], [AXIS], "ztraces"),
    "the objects gone, a z-trace kept": ([MINE, AXIS], [MINE], "objects"),
    "the z-traces gone, an object kept": ([MINE, AXIS], [AXIS], "ztraces"),
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("gone", list(GONE))
def test_a_scene_step_whose_sources_are_gone_reads_nothing_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, gone, held_as):
    """An object moved in the scene, then a removal whose sources are gone
    from the series, all on a held copy shown or kept: Undo of the removal
    builds no mesh, so it is not refused. It says the sources do not exist,
    as without a held copy, and a second Undo reaches the move and brings
    the object back. No section is read and no error shows."""
    removed, deleted, kind = GONE[gone]
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as,
        prepare=lambda w: _sources(w, deleted))
    viewer, reads, errors = _scene(window, monkeypatch)
    notes, asked = _scene_notices(monkeypatch)
    moved, *others = _in_scene(window, viewer, OTHER, *removed)
    viewer.plt.selected = [moved]
    viewer.plt.translateSelected(3, 0, 0)
    viewer.plt.selected = others
    viewer.plt.removeSelected()
    assert list(viewer.plt.objs.values()) == [moved]
    held_notices.clear()
    reads.clear()

    def now():
        return len(viewer.undo_states), len(viewer.redo_states), moved.tform[0][3]

    viewer.undo()
    assert now() == (1, 1, 3)
    viewer.undo()
    assert now() == (0, 2, 0)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == [] and asked == []
    assert notes == [f"None of the requested {kind} exist in this series."] * 2
    assert list(viewer.plt.objs.values()) == [moved]


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_a_scene_step_with_one_source_gone_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """Undo of a removal of two objects, one gone from the series and one
    still on the held section, on a held copy shown or kept: the step would go on to build
    the other one, so it is refused before it asks about the gone one, and
    the scene and its history stay as they were. Once the section reads
    again, the step asks, and builds the other one."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as,
        prepare=lambda w: _sources(w, [OTHER]))
    viewer, reads, errors = _scene(window, monkeypatch)
    notes, asked = _scene_notices(monkeypatch)
    viewer.plt.selected = _in_scene(window, viewer, MINE, OTHER)
    viewer.plt.removeSelected()
    held_notices.clear()
    reads.clear()
    before = _scene_now(viewer)

    viewer.undo()

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert errors == [] and reads == [] and asked == [] and notes == []
    assert _scene_now(viewer) == before

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()

    viewer.undo()

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert len(asked) == 1 and OTHER in asked[0]
    # MINE is on the first section alone, so the build reads just that one
    assert set(reads) == window.series.getObjectSections([MINE]) == {first}
    assert [o.name for o in viewer.plt.objs.values()] == [MINE]
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (0, 1)
