"""What a closed 3D window, and a scene another one replaced, keep in memory.

Each closed window stayed in memory with every mesh it had: the thread pool of
its last build held the plotter through a Qt connection, which Python can't
follow. A window's first scene stayed after a scene file replaced it, because
the window listed those meshes twice and only one entry was taken out.

Driven through the real menus and the real 3D window, with only its drawing
off, under both store settings. Python's collector is off from before a window
opens until the check, so a test can't pass because a collection happened to
run, and nothing may wait for one.
"""
import gc
import json
import types
import weakref

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_3d_scene_history import (
    CUBE,
    _closed_during_a_load,
    _with_everything,
)
from tests.test_3d_window_failures import (  # noqa: F401  (fixture)
    drawn,
)
from tests.test_3d_window_failures import _from_the_scene, _raises
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import OTHER
from tests.test_held_copy_scene_reads import _names
from tests.test_held_section_3d_window import (  # noqa: F401  (fixture)
    real_3d,
)
from tests.test_held_section_3d_window import (
    _3d_windows,
    _errors,
    _load_3d_scene,
    _saved_scene,
)
from tests.test_scene_add_keeps_redo import _object_list, _ticked
from tests.test_trace_import_rollback_gui import AXIS, MINE

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives (answers uses them)
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


@pytest.fixture
def no_collector():
    """Python's collector off; what a test leaves is collected after it."""
    gc.collect()
    gc.disable()
    yield
    gc.enable()
    gc.collect()


def _vtk(part):
    """A call that returns a VTK object, or None once it is gone."""
    from vtkmodules.vtkCommonCore import vtkWeakReference

    ref = vtkWeakReference()
    ref.Set(part)
    return ref.Get


def _parts(viewer, *names):
    """Such calls for each mesh of the scene (or of those named) and for
    what VTK draws of it."""
    parts = {}
    for obj in viewer.plt.objs.values():
        if names and obj.name not in names:
            continue
        actor = obj.msh.actor
        parts[obj.name, "mesh"] = weakref.ref(obj.msh)
        parts[obj.name, "actor"] = _vtk(actor)
        parts[obj.name, "mapper"] = _vtk(actor.GetMapper())
        parts[obj.name, "dataset"] = _vtk(obj.msh.dataset)
    assert parts and all(ref() is not None for ref in parts.values())
    return parts


def _left(parts):
    return sorted(part for part, ref in parts.items() if ref() is not None)


def _mouse_on(viewer, name):
    """The mouse over an object that was clicked, as vedo remembers it."""
    obj = next(o for o in viewer.plt.objs.values() if o.name == name)
    viewer.plt.last_event = types.SimpleNamespace(actor=obj.msh, object=obj.msh)
    viewer.plt.clicked_object, viewer.plt.clicked_actor = obj.msh, obj.msh.actor
    viewer.plt.selected = [obj]
    viewer.plt.updateSelected()


def _button(viewer):
    viewer.container.close()


def _main_window(viewer):
    # what the main window calls when it closes
    viewer.close()


def _twice(viewer):
    shown = viewer.container
    shown.close()
    shown.close()


CLOSES = {"its button": _button, "the main window": _main_window, "twice": _twice}


# --------------------------------------------------------------------------- #
# A closed window                                                             #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("close", list(CLOSES))
def test_a_closed_window_keeps_no_mesh(
        drawn, real_3d, no_collector, close):  # noqa: F811  (fixture)
    """Opened and closed three times: nothing of any scene is left, and the
    Object List's 3D boxes follow each open and close."""
    table = _object_list(drawn)
    for _ in range(3):
        drawn.addTo3D([MINE, OTHER])
        drawn.addTo3D([AXIS], ztraces=True)
        viewer = drawn.viewer
        assert _names(viewer) == sorted([MINE, OTHER, AXIS])
        assert _ticked(table, MINE) and _ticked(table, OTHER)
        _mouse_on(viewer, MINE)
        parts = _parts(viewer)

        CLOSES[close](viewer)

        assert _left(parts) == []
        assert viewer.is_closed and _3d_windows() == []
        assert not _ticked(table, MINE) and not _ticked(table, OTHER)
    assert real_3d == []


def test_a_closed_window_keeps_no_history(
        drawn, monkeypatch, tmp_path, real_3d, no_collector):  # noqa: F811  (fixture)
    """With a scale cube, a selection, edited marks, Undo and Redo."""
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    parts = _parts(viewer)
    assert (CUBE, "mesh") in parts

    viewer.container.close()

    assert _left(parts) == []
    assert (viewer.undo_states, viewer.redo_states) == ([], [])
    plt = viewer.plt
    assert (plt.objs.host_trees, plt.objs.section_maps, plt.selected) == ({}, {}, [])
    assert real_3d == []


def test_a_closed_window_is_gone_when_the_next_one_opens(
        drawn, real_3d, no_collector):  # noqa: F811  (fixture)
    """The window and its VTK objects, freed there and then: left to a
    collection, that could run in the thread that builds the next meshes."""
    closed = []
    for _ in range(3):
        drawn.addTo3D([MINE])
        viewer = drawn.viewer
        assert [name for name, ref in closed if ref() is not None] == []
        closed += [
            ("window", weakref.ref(viewer)),
            ("plotter", weakref.ref(viewer.plt)),
            ("render window", _vtk(viewer.GetRenderWindow())),
            ("interactor", _vtk(viewer._Iren)),
            ("renderer", _vtk(viewer.plt.renderer)),
        ]
        viewer.container.close()
        del viewer
    assert real_3d == []


def test_a_window_closed_during_a_build_keeps_no_mesh(
        drawn, monkeypatch, tmp_path, real_3d, no_collector):  # noqa: F811  (fixture)
    """Closed while a scene file's meshes are built, then opened again."""
    errors, kept = _errors(monkeypatch), []
    for _ in range(3):
        viewer, old = _closed_during_a_load(drawn, monkeypatch, tmp_path)
        assert viewer.is_closed and [ref for ref in old if ref() is not None] == []
        assert [ref for ref in kept if ref() is not None] == []
        kept = [weakref.ref(viewer), weakref.ref(viewer.plt)]
        del viewer
    assert real_3d == [] and errors == []


@pytest.mark.parametrize("way", ["an add", "a scene file", "the first add"])
def test_the_next_window_opens_while_a_closed_one_still_builds(
        drawn, monkeypatch, tmp_path, real_3d, no_collector, way):  # noqa: F811  (fixture)
    """Closed during a build, and the next window opened before that build
    ends: the build that ends later changes nothing and gives no error."""
    import threading

    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    drawn.addTo3D([MINE])
    path = _saved_scene(drawn, tmp_path, [OTHER])
    if way == "the first add":
        drawn.viewer.close()
    build, done, closed, opened = custom_plotter.generateVolumes, threading.Event(), [], []

    def meanwhile():
        closed.append(drawn.viewer)
        closed[0].close()
        drawn.addTo3D([MINE])
        opened.append(drawn.viewer)
        done.set()

    def building(*a, **k):
        custom_plotter.generateVolumes = build
        QTimer.singleShot(0, drawn, meanwhile)
        assert done.wait(30)
        return build(*a, **k)

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)
    if way == "a scene file":
        _load_3d_scene(drawn, monkeypatch, path)
    else:
        drawn.addTo3D([OTHER])

    assert closed[0].is_closed and closed[0] is not opened[0]
    assert _names(opened[0]) == [MINE] and len(_3d_windows()) == 1
    assert real_3d == [] and errors == []


def test_a_window_whose_first_build_fails_is_gone_when_the_next_one_opens(
        drawn, monkeypatch, real_3d, no_collector):  # noqa: F811  (fixture)
    """It closes itself, and the next one opens as usual."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter, "generateVolumes", _raises)
        drawn.addTo3D([MINE])
    assert len(errors) == 1 and drawn.viewer.is_closed
    failed = weakref.ref(drawn.viewer)
    drawing = _vtk(drawn.viewer.GetRenderWindow()), _vtk(drawn.viewer._Iren)

    drawn.addTo3D([MINE])

    assert [part() for part in drawing] == [None, None]
    # the build's error holds the frames it went through until a collection
    gc.collect()
    assert failed() is None and _names(drawn.viewer) == [MINE]
    assert len(_3d_windows()) == 1 and real_3d == []


def test_the_help_window_stays_open_without_its_3d_window(
        drawn, real_3d, no_collector):  # noqa: F811  (fixture)
    """Help > Shortcuts, the 3D window closed, and another one opened with a
    help window of its own."""
    from PySide6.QtWidgets import QApplication

    from PyReconstruct.modules.gui.popup.help3D import Help3DWidget

    def shown():
        return [w for w in QApplication.topLevelWidgets()
                if isinstance(w, Help3DWidget) and w.isVisible()]

    drawn.addTo3D([MINE])
    drawn.viewer.shortcuts_act.trigger()
    assert len(shown()) == 1
    drawn.viewer.container.close()
    assert len(shown()) == 1

    drawn.addTo3D([MINE])
    gc.collect()
    assert len(shown()) == 1
    drawn.viewer.shortcuts_act.trigger()
    assert len(shown()) == 2
    for each in shown():
        each.close()
    assert shown() == [] and real_3d == []


# --------------------------------------------------------------------------- #
# A scene that is replaced                                                    #
# --------------------------------------------------------------------------- #

WAYS = {
    "Load 3D scene": _load_3d_scene,
    "Load scene": _from_the_scene("loadscene_act"),
}


@pytest.mark.parametrize("way", list(WAYS))
def test_a_replaced_scene_is_gone(
        drawn, monkeypatch, tmp_path, real_3d, no_collector, way):  # noqa: F811  (fixture)
    """The first scene and each one after it, once a file replaces it. Undo
    and Redo of the load build what they need again."""
    drawn.addTo3D([MINE, OTHER])
    viewer = drawn.viewer
    path = _saved_scene(drawn, tmp_path, [MINE], [AXIS])
    for _ in range(3):
        _mouse_on(viewer, MINE)
        parts = _parts(viewer)

        WAYS[way](drawn, monkeypatch, path)

        assert _left(parts) == []
        assert _names(viewer) == sorted([MINE, AXIS]) and len(viewer.plt.selected) == 0
    viewer.undo_act.trigger()
    assert _names(viewer) == []
    viewer.redo_act.trigger()
    assert _names(viewer) == sorted([MINE, AXIS])
    assert real_3d == []


def test_a_file_that_opens_the_window_leaves_nothing_when_replaced(
        drawn, monkeypatch, tmp_path, real_3d, no_collector):  # noqa: F811  (fixture)
    """The first scene came from a file, with a scale cube."""
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    parts = _parts(viewer)
    assert (CUBE, "actor") in parts

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [OTHER]))

    assert _left(parts) == [] and _names(viewer) == [OTHER]
    # what Undo keeps of the scene in the window is plain data
    assert json.dumps(viewer.undo_states) and real_3d == []


def test_a_mesh_of_the_first_scene_is_gone_once_deleted_or_built_again(
        drawn, real_3d, no_collector):  # noqa: F811  (fixture)
    """Refresh edited objects replaces one mesh, Delete takes the other."""
    drawn.addTo3D([MINE, OTHER])
    viewer = drawn.viewer
    edited, deleted = _parts(viewer, MINE), _parts(viewer, OTHER)

    viewer.markStale([MINE])
    viewer.refreshstale_act.trigger()
    assert _left(edited) == [] and _names(viewer) == sorted([MINE, OTHER])

    viewer.plt.selected = [o for o in viewer.plt.objs.values() if o.name == OTHER]
    viewer.plt.removeSelected()
    assert _left(deleted) == [] and _names(viewer) == [MINE]
    assert real_3d == []
