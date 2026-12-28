"""What a closed 3D window, and meshes taken out of a scene, keep in memory.

Each closed window stayed in memory with every mesh it had. A window's first
scene stayed after a scene file replaced it, because the window listed those
meshes twice and only one entry was taken out. A mesh stayed after Delete if
the mouse was last over it.

A closed window lets go of its meshes and its history. The window itself stays,
whole: a build, an Undo, Qt or a VTK timer may still use it.

Driven through the real menus and the real 3D window, with only its drawing
off (drawing_3d draws too), under both store settings. Python's collector is
off from before a window opens until the check, so a test can't pass because a
collection happened to run, and nothing may wait for one.
"""
import gc
import json
import os
import shutil
import subprocess
import sys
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


DRAWS = """
from vtkmodules.vtkRenderingCore import vtkRenderer, vtkRenderWindow
import vtkmodules.vtkRenderingOpenGL2
window = vtkRenderWindow()
window.SetOffScreenRendering(True)
if window.SupportsOpenGL():
    window.AddRenderer(vtkRenderer())
    window.Render()
    print("drawn")
"""


@pytest.fixture(scope="module")
def vtk_draws():
    """Skip where VTK can't draw. Asked in a process of its own: without
    OpenGL, VTK may end the process."""
    run = subprocess.run([sys.executable, "-c", DRAWS], capture_output=True, text=True)
    if run.returncode or "drawn" not in run.stdout:
        pytest.skip("VTK can't draw here")


@pytest.fixture
def drawing_3d(vtk_draws, request, monkeypatch, qapp):
    """The real 3D window with a VTK window that draws, off the screen."""
    from vtkmodules.vtkRenderingCore import vtkRenderWindow

    from PyReconstruct.modules.gui.popup import custom_plotter as cp

    init = cp.QVTKRenderWindowInteractor.__init__
    faults = request.getfixturevalue("real_3d")

    def drawing(self, parent):
        rw = vtkRenderWindow()
        rw.SetOffScreenRendering(True)
        rw.SetWindowInfo = lambda info: None  # a window of its own, not Qt's
        init(self, parent, rw=rw)

    monkeypatch.setattr(cp.QVTKRenderWindowInteractor, "__init__", drawing)
    return faults


def _move_to(viewer, place, button=None):
    """Move the mouse, which QTest can't do off the screen."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    QApplication.sendEvent(viewer, QMouseEvent(
        QEvent.Type.MouseMove, QPointF(place), QPointF(viewer.mapToGlobal(place)),
        Qt.NoButton, button or Qt.NoButton, Qt.NoModifier))


def _hover(viewer, name):
    """Move the mouse until it is over an object. Returns the place."""
    from PySide6.QtCore import QPoint

    msh = next(o.msh for o in viewer.plt.objs.values() if o.name == name)
    # another object may be in front of its center
    for point in [msh.center_of_mass(), *msh.vertices[::5]]:
        renderer = viewer.plt.renderer
        renderer.SetWorldPoint(*point, 1)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        place = QPoint(round(x), viewer.height() - 1 - round(y))
        _move_to(viewer, place)
        if viewer.plt.last_event.object is msh:
            return place
    raise AssertionError(f"{name} is not in view")


def _click(viewer, name):
    """A real click on an object, which selects it."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    viewer.plt.selectAll(False)
    viewer.plt.reset_camera()  # it may look elsewhere
    QTest.mouseClick(viewer, Qt.LeftButton, Qt.NoModifier, _hover(viewer, name))
    assert [o.name for o in viewer.plt.selected] == [name]
    msh = viewer.plt.selected[0].msh
    assert viewer.plt.clicked_object is msh
    assert viewer.plt.renderer.GetPickResultProps().IsItemPresent(msh.actor)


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


def test_a_closed_window_stays_whole(
        drawn, real_3d, no_collector):  # noqa: F811  (fixture)
    """While something still holds its frame and the next windows open: VTK's
    timer goes on with no error, and what the window is made of is there."""
    from PySide6.QtTest import QTest

    closed, ticks = [], set()
    for each in range(3):
        drawn.addTo3D([MINE])
        viewer, frame = drawn.viewer, drawn.viewer.container
        parts = viewer.plt, viewer._Iren, viewer._RenderWindow
        frame.close()
        viewer._Iren.AddObserver("TimerEvent", lambda *a, each=each: ticks.add(each))
        viewer._Iren.CreateRepeatingTimer(10)
        closed.append((viewer, frame, parts))
    drawn.addTo3D([MINE])
    QTest.qWait(55)

    assert ticks == {0, 1, 2}
    for viewer, _, parts in closed:
        assert (viewer.plt, viewer._Iren, viewer._RenderWindow) == parts
        viewer.plt.render()
    assert _names(drawn.viewer) == [MINE] and real_3d == []


@pytest.mark.parametrize("close", list(CLOSES))
def test_a_closed_window_is_never_freed(
        drawn, real_3d, close):  # noqa: F811  (fixture)
    """On purpose: no collection, in whatever thread, takes VTK's window
    apart. Closed again, it is still held once."""
    from PyReconstruct.modules.gui.popup.custom_plotter import closed_windows

    before = len(closed_windows)
    drawn.addTo3D([MINE])
    viewer = drawn.viewer
    held = [weakref.ref(viewer), weakref.ref(viewer.plt),
            _vtk(viewer._Iren), _vtk(viewer._RenderWindow)]
    CLOSES[close](viewer)
    assert closed_windows[before:] == [viewer]
    del viewer

    drawn.addTo3D([MINE])
    gc.collect()

    assert all(ref() is not None for ref in held)
    assert len(closed_windows) == before + 1 and real_3d == []


CONTEXT = r"""
import json, sys
from types import SimpleNamespace as NS
from PySide6.QtGui import QGuiApplication, QOffscreenSurface, QOpenGLContext
from PySide6.QtWidgets import QApplication

app = QApplication([])
ctx, surface = QOpenGLContext(), QOffscreenSurface()
if QGuiApplication.screens():
    surface.create()
if not (QGuiApplication.screens() and ctx.create() and ctx.makeCurrent(surface)):
    print(json.dumps("no context"))
    sys.exit(0)
ctx.doneCurrent()
QGuiApplication.platformName = staticmethod(lambda: "wayland")

from PyReconstruct.modules.gui.popup import custom_plotter as cp

errors, gone = [], []
sys.excepthook = lambda kind, value, tb: errors.append(f"{kind.__name__}: {value}")
cp.Container.show = lambda self: None  # not on the screen
main = NS(screen_info={}, series=NS(getOption=lambda key: False))
first = cp.CustomPlotter(main)
first.grabFramebuffer()  # Qt makes the context
first.context().aboutToBeDestroyed.connect(lambda: gone.append(True))
held = app.topLevelWidgets()
first.container.close()
del first
second = cp.CustomPlotter(main)
held.clear()
app.processEvents()
print(json.dumps([errors, gone]))
"""


def test_a_closed_window_outlives_its_drawing_context():
    """Under Wayland, with something else holding the closed window until the
    next one is open: the context goes then, with no error."""
    env = dict(os.environ)
    if sys.platform != "linux" or env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        env.pop("QT_QPA_PLATFORM", None)  # Qt's offscreen platform has none
    run = subprocess.run([sys.executable, "-c", CONTEXT], check=True,
                         capture_output=True, text=True, env=env)
    got = json.loads(run.stdout.strip().splitlines()[-1])
    if got == "no context":
        pytest.skip("Qt makes no OpenGL context here")
    assert got == [[], [True]], run.stderr


def test_a_finished_build_keeps_nothing(
        drawn, monkeypatch, real_3d, no_collector):  # noqa: F811  (fixture)
    """The worker of a build that worked, which has the series and the
    meshes' points, goes while the 3D window is open."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    made, create = [], custom_plotter.ThreadPoolProgBar.createWorker

    def creating(pool, *a, **k):
        worker = create(pool, *a, **k)
        made.extend([weakref.ref(pool), weakref.ref(worker)])
        return worker

    monkeypatch.setattr(custom_plotter.ThreadPoolProgBar, "createWorker", creating)
    drawn.addTo3D([MINE])
    drawn.addTo3D([OTHER])
    assert _names(drawn.viewer) == sorted([MINE, OTHER])
    assert len(made) == 4 and [ref for ref in made if ref() is not None] == []
    assert real_3d == []


def test_a_window_closed_during_a_build_keeps_no_mesh(
        drawn, monkeypatch, tmp_path, real_3d, no_collector):  # noqa: F811  (fixture)
    """Closed while a scene file's meshes are built, then opened again."""
    errors = _errors(monkeypatch)
    for _ in range(3):
        viewer, old = _closed_during_a_load(drawn, monkeypatch, tmp_path)
        assert viewer.is_closed and [ref for ref in old if ref() is not None] == []
    assert real_3d == [] and errors == []


def _reopening(window, monkeypatch):
    """Close the 3D window while the next build runs, and open another one on
    MINE before that build ends. Returns the closed one and the new one."""
    import threading

    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.gui.popup import custom_plotter

    build, done, viewers = custom_plotter.generateVolumes, threading.Event(), []

    def meanwhile():
        viewers.append(window.viewer)
        viewers[0].close()
        window.addTo3D([MINE])
        viewers.append(window.viewer)
        done.set()

    def building(*a, **k):
        custom_plotter.generateVolumes = build
        QTimer.singleShot(0, window, meanwhile)
        assert done.wait(30)
        return build(*a, **k)

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)
    return viewers


def _marked(window):
    window.viewer.markStale([MINE])
    window.viewer.refreshstale_act.trigger()


def _reloaded(window):
    window.viewer.plt.selectAll()
    window.viewer.reload_act.trigger()


def _from_other_series(window, monkeypatch, path):
    """Every object of a copy of the open series, chosen in the dialog."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    other = str(path) + ".jser"
    shutil.copy(window.series.jser_fp, other)
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: other)
    monkeypatch.setattr(custom_plotter.QuickDialog, "get",
                        lambda *a, **k: (([".*"], []), True))
    window.viewer.addtoscenefromseries_act.trigger()


# what goes on after a build: (the scene it starts from, its command)
BUILDS = {
    "a first add": (None, lambda w, m, path: w.addTo3D([OTHER])),
    "a first file": (None, _load_3d_scene),
    "an add": ("open", lambda w, m, path: w.addTo3D([OTHER])),
    "Load 3D scene": ("open", _load_3d_scene),
    "Load scene": ("open", _from_the_scene("loadscene_act")),
    "From save file": ("open", _from_the_scene("addtoscenefromsave_act")),
    "From other series": ("open", _from_other_series),
    "Undo": ("undo", lambda w, m, path: w.viewer.undo_act.trigger()),
    "Redo": ("redo", lambda w, m, path: w.viewer.redo_act.trigger()),
    "Refresh": ("open", lambda w, m, path: _marked(w)),
    "Reload selected": ("open", lambda w, m, path: _reloaded(w)),
}


def _step_to(viewer, step):
    """Leave a step that builds MINE again: an Undo, or a Redo."""
    if step == "undo":
        viewer.plt.selectAll()
        viewer.plt.removeSelected()
    elif step == "redo":
        viewer.saveState()
        viewer.undo_states[-1]["scene_objects"]["series_fps"] = {}
        viewer.undo_act.trigger()
        assert _names(viewer) == [] and len(viewer.redo_states) == 1


@pytest.mark.parametrize("way", list(BUILDS))
def test_a_window_closed_during_a_build_stays_usable(
        drawn, monkeypatch, tmp_path, real_3d, no_collector, way):  # noqa: F811  (fixture)
    """Another window opened before that build ends: what goes on after the
    build changes nothing and gives no error, and the closed window has no
    mesh and no history."""
    errors, (start, command) = _errors(monkeypatch), BUILDS[way]
    path, parts = _saved_scene(drawn, tmp_path, [OTHER]), {}
    if start:
        drawn.addTo3D([MINE])
        parts = _parts(drawn.viewer)
        _step_to(drawn.viewer, start)
    viewers = _reopening(drawn, monkeypatch)

    command(drawn, monkeypatch, path)

    closed, opened = viewers
    assert closed.is_closed and closed is not opened and not opened.is_closed
    assert _left(parts) == [] and list(closed.plt.objs.values()) == []
    assert (closed.undo_states, closed.redo_states) == ([], [])
    assert _names(opened) == [MINE] and len(_3d_windows()) == 1
    assert (opened.undo_states, opened.redo_states) == ([], [])
    assert real_3d == [] and errors == []


def test_opacity_is_set_after_overlapping_builds(
        drawn, monkeypatch, real_3d, no_collector):  # noqa: F811  (fixture)
    """Edit 3D settings... in the main window, once a first build ended after
    its window closed and another one opened."""
    from PyReconstruct.modules.gui.main import field_widget_3_object as commands

    errors = _errors(monkeypatch)
    _reopening(drawn, monkeypatch)
    drawn.addTo3D([OTHER])
    monkeypatch.setattr(commands.QuickDialog, "get",
                        lambda *a, **k: ((None, .62), True))
    section = drawn.field.section
    section.selected_traces = [section.contours[MINE][0]]

    drawn.field.edit3D()

    assert drawn.series.getAttr(MINE, "3D_opacity") == .62
    assert real_3d == [] and errors == []


def test_a_window_whose_first_build_fails_lets_the_next_one_open(
        drawn, monkeypatch, real_3d, no_collector):  # noqa: F811  (fixture)
    """It closes itself, and the next one opens as usual."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter, "generateVolumes", _raises)
        drawn.addTo3D([MINE])
    assert len(errors) == 1 and drawn.viewer.is_closed

    drawn.addTo3D([MINE])

    assert not drawn.viewer.is_closed and _names(drawn.viewer) == [MINE]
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


def _deleted(window, monkeypatch, path):
    window.viewer.plt.removeSelected()


def _undone(window, monkeypatch, path):
    window.viewer.undo_act.trigger()


def _redone(window, monkeypatch, path):
    window.viewer.redo_act.trigger()


# the commands that take MINE's mesh out: (its start, the command, what is left)
REMOVALS = {
    "Delete": (None, _deleted, [OTHER]),
    "Refresh": (None, lambda w, m, path: _marked(w), [MINE, OTHER]),
    "Reload selected": (None, lambda w, m, path: w.viewer.reload_act.trigger(),
                        [MINE, OTHER]),
    "From save file": (None, _from_the_scene("addtoscenefromsave_act"), [MINE, OTHER]),
    "Load scene": (None, _from_the_scene("loadscene_act"), [MINE]),
    "Undo": ("added", _undone, [OTHER]),
    "Redo": ("deleted and undone", _redone, [OTHER]),
}


def _with_mine(window, start):
    """A scene of OTHER and MINE, ready for the Undo or Redo that takes MINE
    out."""
    window.addTo3D([OTHER] if start == "added" else [OTHER, MINE])
    viewer = window.viewer
    if start == "added":
        window.addTo3D([MINE])
    elif start:
        viewer.plt.selected = [o for o in viewer.plt.objs.values() if o.name == MINE]
        viewer.plt.removeSelected()
        viewer.undo_act.trigger()
    return viewer


@pytest.mark.parametrize("way", list(REMOVALS))
def test_a_mesh_taken_out_is_gone(
        drawn, monkeypatch, tmp_path, real_3d, no_collector, way):  # noqa: F811  (fixture)
    """The mouse was over it, and it was clicked last."""
    start, command, left = REMOVALS[way]
    viewer = _with_mine(drawn, start)
    path = _saved_scene(drawn, tmp_path, [MINE])
    _mouse_on(viewer, MINE)
    parts = _parts(viewer, MINE)

    command(drawn, monkeypatch, path)

    assert _left(parts) == [] and _names(viewer) == sorted(left)
    assert real_3d == []


@pytest.mark.parametrize("way", list(REMOVALS))
def test_a_clicked_mesh_taken_out_is_gone(
        drawn, monkeypatch, tmp_path, drawing_3d, no_collector, way):  # noqa: F811  (fixture)
    """After a real click on it. The mouse works right after: over an object,
    a click on one, and a drag that turns the scene."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    start, command, left = REMOVALS[way]
    viewer = _with_mine(drawn, start)
    path = _saved_scene(drawn, tmp_path, [MINE])
    _click(viewer, MINE)
    parts = _parts(viewer, MINE)

    command(drawn, monkeypatch, path)

    assert _left(parts) == [] and _names(viewer) == sorted(left)
    for name in left:
        _click(viewer, name)
        assert viewer.plt.pos_text.text().startswith(name)
    before = viewer.plt.camera.GetPosition()
    middle = viewer.rect().center()
    QTest.mousePress(viewer, Qt.LeftButton, Qt.NoModifier, middle)
    _move_to(viewer, middle + QPoint(40, 25), Qt.LeftButton)
    QTest.mouseRelease(viewer, Qt.LeftButton, Qt.NoModifier, middle + QPoint(40, 25))
    assert viewer.plt.camera.GetPosition() != before
    assert drawing_3d == []


def test_a_mesh_that_stays_is_still_the_clicked_one(
        drawn, drawing_3d, no_collector):  # noqa: F811  (fixture)
    """Another one taken out, and the mouse is still over the clicked one."""
    drawn.addTo3D([OTHER, MINE])
    viewer = drawn.viewer
    _click(viewer, MINE)
    clicked = viewer.plt.clicked_object, viewer.plt.last_event.object

    drawn.removeFrom3D([OTHER])

    assert (viewer.plt.clicked_object, viewer.plt.last_event.object) == clicked
    assert _names(viewer) == [MINE] and drawing_3d == []


def test_a_clicked_window_keeps_no_mesh_once_closed(
        drawn, drawing_3d, no_collector):  # noqa: F811  (fixture)
    drawn.addTo3D([OTHER, MINE])
    viewer = drawn.viewer
    _click(viewer, MINE)
    parts = _parts(viewer)

    viewer.container.close()

    assert _left(parts) == [] and drawing_3d == []
