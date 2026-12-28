"""The 3D scene's Undo and Redo with a scale cube, and the open scene when a
scene file can't be loaded whole.

Undo put the scale cube back through the command that shows it, which takes
an undo step and empties Redo. Loading a file cleared the open scene and its
history before it was known whether the file's other series were there, or
whether anything in it could be built.

Driven through the real menus and the real 3D window, with only its drawing
off, under both store settings.
"""
import gc
import json
import os
import shutil
import weakref

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_3d_window_failures import (  # noqa: F401  (fixture)
    drawn,
)
from tests.test_3d_window_failures import (
    FAULTS,
    _camera,
    _from_the_scene,
    _mesh_number,
    _whole,
)
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import OTHER, _choose
from tests.test_held_copy_scene_reads import _everything, _names
from tests.test_held_copy_scene_undo import _held_as, _scene_notices
from tests.test_held_section_3d_window import (  # noqa: F401  (fixture)
    real_3d,
)
from tests.test_held_section_3d_window import (
    _3d_windows,
    _errors,
    _load_3d_scene,
    _saved_scene,
)
from tests.test_scene_add_keeps_redo import _object_list, _ticked, _with_both
from tests.test_trace_import_rollback_gui import AXIS, MINE, _notice

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives (answers uses them)
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui

CUBE = "Scale Cube"


# --------------------------------------------------------------------------- #
# Undo and Redo with a scale cube                                             #
# --------------------------------------------------------------------------- #

def _is_drawn(viewer, msh):
    return (msh in viewer.plt.objects and bool(msh.actor.GetVisibility())
            and bool(viewer.plt.renderer.HasViewProp(msh.actor)))


def _shown(viewer):
    """What the scene shows: each object with its color, opacity and place,
    and whether it is drawn. An object brought back has a new ID."""
    import numpy as np

    return sorted(
        (o.type, o.name, tuple(o.color), round(o.alpha, 6),
         tuple(np.round(np.ravel(o.tform), 6)), _is_drawn(viewer, o.msh))
        for o in viewer.plt.objs.values())


def _only_what_is_listed(viewer):
    """Whether every mesh in the window is one of the scene's, and drawn."""
    import vedo

    listed = [o.msh for o in viewer.plt.objs.values()]
    there = [o for o in viewer.plt.objects if isinstance(o, vedo.Mesh)]
    return ({id(m) for m in there} == {id(m) for m in listed}
            and all(_is_drawn(viewer, m) for m in listed))


def _steps(viewer):
    return len(viewer.undo_states), len(viewer.redo_states)


def _checked(viewer):
    """Whether Display in scene agrees with the scene."""
    return viewer.togglesc_act.isChecked() == (CUBE in _names(viewer))


def _select(viewer, *names):
    viewer.plt.selected = [o for o in viewer.plt.objs.values() if o.name in names]
    assert len(viewer.plt.selected) == len(names)


def _move(name):
    def act(window, viewer, monkeypatch):
        _select(viewer, name)
        viewer.plt.translateSelected(3, 0, 0)
    return act


def _recolor(name):
    def act(window, viewer, monkeypatch):
        from PySide6.QtGui import QColor

        from PyReconstruct.modules.gui.popup import custom_plotter

        monkeypatch.setattr(custom_plotter.QColorDialog, "getColor",
                            lambda *a, **k: QColor(9, 8, 7))
        _select(viewer, name)
        viewer.changecolor_act.trigger()
    return act


def _remove(*names):
    def act(window, viewer, monkeypatch):
        _select(viewer, *names)
        viewer.plt.removeSelected()
    return act


def _add(window, viewer, monkeypatch):
    window.addTo3D([AXIS], ztraces=True)


def _toggle(window, viewer, monkeypatch):
    viewer.togglesc_act.trigger()


def _resize(window, viewer, monkeypatch):
    """Edit attributes... with the cube selected."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    monkeypatch.setattr(custom_plotter.QuickDialog, "get",
                        lambda *a, **k: ([2.5, (1, 2, 3), 0.5, 5], True))
    _select(viewer, CUBE)
    viewer.edit_act.trigger()


STEPS = {
    "add an object": _add,
    "move an object": _move(MINE),
    "recolor an object": _recolor(MINE),
    "remove an object": _remove(MINE),
    "hide the cube": _toggle,
    "move the cube": _move(CUBE),
    "recolor the cube": _recolor(CUBE),
    "change the cube": _resize,
    "delete the cube": _remove(CUBE),
    "delete the cube and an object": _remove(CUBE, MINE),
}


@pytest.fixture
def scene(drawn, monkeypatch, real_3d):  # noqa: F811  (fixture)
    """The 3D window with MINE and OTHER in it, and no step taken yet."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    drawn.addTo3D([MINE, OTHER])
    viewer = drawn.viewer
    assert _names(viewer) == sorted([MINE, OTHER]) and _steps(viewer) == (0, 0)
    yield viewer
    assert real_3d == [] and errors == [] and notes == [] and asked == []


def _all_the_way(viewer, states):
    """Undo to the first of states and Redo to the last, twice, comparing
    the scene, both histories and the menu at each step."""
    last = len(states) - 1
    for _ in range(2):
        for done in range(last - 1, -1, -1):
            viewer.undo_act.trigger()
            assert _shown(viewer) == states[done]
            assert _steps(viewer) == (done, last - done) and _checked(viewer)
        for done in range(1, last + 1):
            viewer.redo_act.trigger()
            assert _shown(viewer) == states[done]
            assert _steps(viewer) == (done, last - done) and _checked(viewer)


@pytest.mark.parametrize("step", list(STEPS))
def test_undo_and_redo_with_a_scale_cube(drawn, scene, monkeypatch, step):  # noqa: F811
    """One step with the cube in the scene, and showing the cube before it."""
    states = [_shown(scene)]
    _toggle(drawn, scene, monkeypatch)
    states.append(_shown(scene))
    assert CUBE in _names(scene) and _steps(scene) == (1, 0)

    STEPS[step](drawn, scene, monkeypatch)
    states.append(_shown(scene))

    assert states[2] != states[1]
    assert _steps(scene) == (2, 0) and _checked(scene)
    _all_the_way(scene, states)


def test_undo_and_redo_of_every_step_in_a_row(drawn, scene, monkeypatch):  # noqa: F811
    """Steps on objects and on the cube, the cube hidden, shown again and
    deleted, then all undone and all redone; a new step then empties Redo."""
    states = [_shown(scene)]
    for act in (_toggle, _add, _move(MINE), _resize, _toggle, _move(OTHER),
                _toggle, _move(CUBE), _recolor(MINE), _remove(MINE),
                _remove(CUBE, OTHER)):
        act(drawn, scene, monkeypatch)
        states.append(_shown(scene))
        assert _steps(scene) == (len(states) - 1, 0) and _checked(scene)

    _all_the_way(scene, states)

    for _ in range(3):
        scene.undo_act.trigger()
    _move(CUBE)(drawn, scene, monkeypatch)
    assert _steps(scene) == (len(states) - 3, 0)


def test_undo_and_redo_of_a_loaded_file_with_a_scale_cube(
        drawn, scene, monkeypatch, tmp_path):  # noqa: F811  (fixture)
    """A file's objects are one step and its cube the next, as before; a
    file without a cube leaves Display in scene off."""
    path = tmp_path / "cube.json"
    path.write_text(json.dumps(_whole(drawn, tmp_path)))

    _load_3d_scene(drawn, monkeypatch, str(path))

    assert _names(scene) == [CUBE, AXIS, MINE]
    assert _steps(scene) == (2, 0) and _checked(scene)
    whole = _shown(scene)
    _all_the_way(scene, [[], [o for o in whole if o[1] != CUBE], whole])

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [MINE]))
    assert _names(scene) == [MINE] and _checked(scene)


# --------------------------------------------------------------------------- #
# A scene file whose series aren't all there                                  #
# --------------------------------------------------------------------------- #

FROM_THE_SCENE = {
    "Load scene": _from_the_scene("loadscene_act"),
    "From save file": _from_the_scene("addtoscenefromsave_act"),
}
WAYS = {"Load 3D scene": _load_3d_scene, **FROM_THE_SCENE}


def _with_everything(window, monkeypatch, tmp_path):
    """A 3D window with objects and a cube, one selected, edited marks, Undo
    and Redo, and a camera of its own."""
    path = tmp_path / "open.json"
    path.write_text(json.dumps(_whole(window, tmp_path)))
    _load_3d_scene(window, monkeypatch, str(path))
    viewer = window.viewer
    for _ in range(2):
        _move(MINE)(window, viewer, monkeypatch)
    viewer.undo_act.trigger()
    viewer.plt.updateSelected()
    viewer.markStale([MINE], [AXIS])
    viewer.plt.camera.SetPosition(1, 2, 30)
    viewer.plt.camera.SetParallelScale(7)
    assert _steps(viewer) == (3, 1)
    return viewer


def _all_of(viewer):
    return (_everything(viewer), _camera(viewer), _shown(viewer),
            viewer.plt.selected_text.text())


def _still_steps(viewer):
    """Redo and Undo still move MINE."""
    def x():
        return next(o for o in viewer.plt.objs.values() if o.name == MINE).tform[0][3]

    was = x()
    viewer.redo_act.trigger()
    assert x() == was + 3
    viewer.undo_act.trigger()
    assert x() == was


def _file(window, tmp_path, groups, cube=False):
    """A scene file asking groups: {series path: object names}."""
    scene = _whole(window, tmp_path)
    scene["scene_objects"]["series_fps"] = {
        fp: {"objects": [{"name": n} for n in names], "ztraces": []}
        for fp, names in groups.items()}
    if not cube:
        scene["scene_objects"]["scale_cubes"] = []
    path = tmp_path / "file.json"
    path.write_text(json.dumps(scene))
    return str(path)


def _cant_find(*paths):
    return "This scene uses series that PyReconstruct can't find:\n" + "\n".join(paths)


@pytest.mark.parametrize("answer", [True, False], ids=["yes", "no"])
@pytest.mark.parametrize("way", list(WAYS))
def test_a_file_with_a_series_that_is_not_there_asks_first(
        drawn, monkeypatch, tmp_path, real_3d, way, answer):  # noqa: F811  (fixture)
    """One question names each such series while the open scene is whole. No
    leaves it as it was; yes loads the rest."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    before = _all_of(viewer)
    notes, _ = _scene_notices(monkeypatch)
    asked = []

    def ask(message, *a, **k):
        asked.append(message)
        assert _all_of(viewer) == before
        return answer

    monkeypatch.setattr(custom_plotter, "notifyConfirm", ask)
    away = [str(tmp_path / "away.jser"), str(tmp_path / "far" / "away.jser")]
    path = _file(drawn, tmp_path, {
        away[0]: [MINE], drawn.series.jser_fp: [OTHER], away[1]: [OTHER]})

    WAYS[way](drawn, monkeypatch, path)

    assert asked == [
        _cant_find(*away) + "\nWould you like to continue with the rest of the scene?"]
    assert real_3d == [] and errors == [] and notes == []
    assert drawn.viewer is viewer and len(_3d_windows()) == 1
    if not answer:
        assert _all_of(viewer) == before
        _still_steps(viewer)
    elif way == "From save file":
        assert _names(viewer) == sorted([CUBE, AXIS, MINE, OTHER])
        assert _steps(viewer) == (4, 0)
    else:
        assert _names(viewer) == [OTHER] and _steps(viewer) == (1, 0)


@pytest.mark.parametrize("cube", [True, False], ids=["scale cube", "no scale cube"])
@pytest.mark.parametrize("way", list(WAYS))
def test_a_file_with_none_of_its_series_there_says_so(
        drawn, monkeypatch, tmp_path, real_3d, way, cube):  # noqa: F811  (fixture)
    """The open series moved since the file was saved: its path in the file
    isn't there. One notice with that path, and the open scene as it was."""
    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    before = _all_of(viewer)
    notes, asked = _scene_notices(monkeypatch)
    moved = str(tmp_path / "before" / os.path.basename(drawn.series.jser_fp))
    path = _file(drawn, tmp_path, {moved: [MINE], drawn.series.jser_fp: []}, cube)

    WAYS[way](drawn, monkeypatch, path)

    assert notes == [_cant_find(moved)]
    assert real_3d == [] and errors == [] and asked == []
    assert _all_of(viewer) == before
    _still_steps(viewer)


def test_a_held_section_is_refused_before_any_question(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """An object of the open series while a section is held, beside a series
    that isn't there: the held notice alone."""
    _, _, first = _held_as(window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    path = _file(window, tmp_path, {
        window.series.jser_fp: [OTHER], str(tmp_path / "away.jser"): [MINE]})
    held_notices.clear()

    _load_3d_scene(window, monkeypatch, path)

    assert held_notices == [_notice(first)]
    assert real_3d == [] and errors == [] and notes == [] and asked == []
    assert _3d_windows() == []


def test_a_file_saved_from_a_series_without_a_file_says_so(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """A scene saved from a new series before its first save has no path."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)

    _load_3d_scene(drawn, monkeypatch, _file(drawn, tmp_path, {"": [MINE]}))

    assert notes == [_cant_find("(a series that was never saved)")]
    assert real_3d == [] and errors == [] and asked == [] and _3d_windows() == []


def test_a_series_that_is_gone_but_asks_for_nothing_is_not_asked_about(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    path = _file(drawn, tmp_path, {
        str(tmp_path / "away.jser"): [], drawn.series.jser_fp: [MINE]})

    _load_3d_scene(drawn, monkeypatch, path)

    assert _names(drawn.viewer) == [MINE]
    assert real_3d == [] and errors == [] and notes == [] and asked == []


# store off alone: with it on, a mesh from another series fails, since that
# series' store is opened on the worker's thread and closed on this one
@pytest.mark.parametrize("store", ["store off"], indirect=True)
@pytest.mark.parametrize("there", ["another path", "a working folder alone"])
def test_a_series_that_opens_is_not_asked_about(
        drawn, monkeypatch, tmp_path, real_3d, there):  # noqa: F811  (fixture)
    """The open series by a path spelled another way, and a series whose
    .jser is gone but whose working folder is there: both load whole. The
    meshes come from the open series here: on the worker's thread, a series
    opened from its working folder can end the process."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    opened, build = [], custom_plotter.generateVolumes
    monkeypatch.setattr(custom_plotter, "generateVolumes", lambda series, *a, **k:
                        opened.append(series) or build(drawn.series, *a, **k))
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    folder, name = os.path.split(drawn.series.jser_fp)
    if there == "another path":
        drawn.saveAllData()
        drawn.series.saveJser()
        fp = os.path.join(folder, "..", os.path.basename(folder), name)
    else:
        drawn.saveAllData()
        stem = os.path.splitext(name)[0]
        (tmp_path / "left").mkdir()
        shutil.copytree(drawn.series.hidden_dir, tmp_path / "left" / f".{stem}")
        fp = str(tmp_path / "left" / name)
        assert not os.path.exists(fp)

    _load_3d_scene(drawn, monkeypatch, _file(drawn, tmp_path, {fp: [MINE]}))

    assert opened == [fp]
    assert _names(drawn.viewer) == [MINE] and len(_3d_windows()) == 1
    assert real_3d == [] and errors == [] and notes == [] and asked == []


def test_the_open_series_is_not_asked_about_before_its_first_save(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """A new series has no path yet, in the window as in the file."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    with monkeypatch.context() as unsaved:
        unsaved.setattr(drawn.series, "jser_fp", "")

        _load_3d_scene(drawn, monkeypatch, _file(drawn, tmp_path, {"": [MINE]}))

        assert _names(drawn.viewer) == [MINE]
    assert real_3d == [] and errors == [] and notes == [] and asked == []


@pytest.mark.parametrize("store", ["store off"], indirect=True)
@pytest.mark.parametrize("way", list(WAYS))
def test_a_file_says_which_names_another_series_lacks(
        drawn, monkeypatch, tmp_path, real_3d, way):  # noqa: F811  (fixture)
    """Objects and z-traces another series no longer has: one notice names
    them and that series, and the rest is loaded."""
    drawn.saveAllData()
    drawn.series.saveJser()
    other = str(tmp_path / "other.jser")
    shutil.copyfile(drawn.series.jser_fp, other)
    drawn.addTo3D([OTHER])
    viewer = drawn.viewer
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    path = _file(drawn, tmp_path, {other: ["gone", MINE, "lost"]})
    scene = json.loads(open(path).read())
    scene["scene_objects"]["series_fps"][other]["ztraces"] = [{"name": "no axis"}]
    with open(path, "w") as f:
        json.dump(scene, f)

    WAYS[way](drawn, monkeypatch, path)

    assert notes == [
        "The object(s) gone, lost do not exist in other.jser.\n"
        "The ztrace(s) no axis do not exist in other.jser."]
    assert _names(viewer) == sorted([MINE, OTHER] if way == "From save file" else [MINE])
    assert real_3d == [] and errors == [] and asked == []


# --------------------------------------------------------------------------- #
# A build that fails after the open scene was cleared                         #
# --------------------------------------------------------------------------- #

def _one_drawing(patch):
    """The file's first mesh can't be added to the window; later ones can."""
    import vedo

    from PyReconstruct.modules.gui.popup import custom_plotter

    add, failed = custom_plotter.VPlotter.add, []

    def adds(self, *things):
        if not failed and any(type(thing) is vedo.Mesh for thing in things):
            failed.append(1)
            raise RuntimeError("no build")
        return add(self, *things)

    patch.setattr(custom_plotter.VPlotter, "add", adds)


def _no_cube(patch):
    from PyReconstruct.modules.gui.popup import custom_plotter

    def cube(*a, **k):
        raise RuntimeError("no build")

    patch.setattr(custom_plotter.vedo, "Cube", cube)


def _half_drawn(patch):
    """VTK refuses the file's first mesh after vedo listed it."""
    import vedo

    from PyReconstruct.modules.gui.popup import custom_plotter

    add, failed = custom_plotter.VPlotter.add, []

    def adds(self, *things):
        if not failed and any(isinstance(thing, vedo.Mesh) for thing in things):
            failed.append(1)
            self.objects.extend(things)
            raise RuntimeError("no build")
        return add(self, *things)

    patch.setattr(custom_plotter.VPlotter, "add", adds)


def _any_drawing(patch):
    """No mesh can be added to the window, however often it is tried."""
    import vedo

    from PyReconstruct.modules.gui.popup import custom_plotter

    add = custom_plotter.VPlotter.add

    def adds(self, *things):
        if any(isinstance(thing, vedo.Mesh) for thing in things):
            raise RuntimeError("no build")
        return add(self, *things)

    patch.setattr(custom_plotter.VPlotter, "add", adds)


def _any_redraw(patch):
    """The worker fails, and so does every redraw of the window."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    def render(self, *a, **k):
        raise RuntimeError("no build")

    FAULTS["the worker"][0](patch)
    patch.setattr(custom_plotter.VPlotter, "render", render)


CUBE_FAILS = {
    "making it": _no_cube,
    "drawing it": _half_drawn,
    "any drawing": _any_drawing,
}

FAILS = {
    **{f: FAULTS[f] for f in ("the worker", "each mesh", "the add", "the first mesh")},
    "the drawing": (_one_drawing, (0, 0, 1)),
    "half the drawing": (_half_drawn, (0, 0, 1)),
    "any drawing": (_any_drawing, (0, 0, 1)),
    "any redraw": (_any_redraw, (0, 0, 1)),
}


@pytest.mark.parametrize("fault", list(FAILS))
@pytest.mark.parametrize("way", [w for w in WAYS if w != "From save file"])
def test_the_open_scene_is_back_after_a_build_that_fails(
        drawn, monkeypatch, tmp_path, real_3d, way, fault):  # noqa: F811  (fixture)
    """Nothing in the file can be built: the error is reported as before,
    and the open scene is there with its cube, its marks and its history. The
    same file then loads once it can be built."""
    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    before = _all_of(viewer)
    notes, asked = _scene_notices(monkeypatch)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [OTHER]}, cube=True)
    fail, reported = FAILS[fault]

    with monkeypatch.context() as patch:
        fail(patch)
        WAYS[way](drawn, monkeypatch, path)

    assert (len(errors), len(notes), len(real_3d)) == reported and asked == []
    assert _all_of(viewer) == before
    assert _only_what_is_listed(viewer)
    assert len(_3d_windows()) == 1
    _still_steps(viewer)

    WAYS[way](drawn, monkeypatch, path)

    assert (len(errors), len(notes), len(real_3d)) == reported
    assert _names(viewer) == sorted([CUBE, OTHER]) and _steps(viewer) == (2, 0)
    assert _only_what_is_listed(viewer)


@pytest.mark.parametrize("fault", list(CUBE_FAILS))
@pytest.mark.parametrize("way", [w for w in WAYS if w != "From save file"])
def test_the_open_scene_is_back_after_a_file_whose_only_cube_fails(
        drawn, monkeypatch, tmp_path, real_3d, way, fault):  # noqa: F811  (fixture)
    """A file with a scale cube alone, which can't be made or drawn: one
    error, and the open scene is back. The same file then loads."""
    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    before = _all_of(viewer)
    path = _file(drawn, tmp_path, {}, cube=True)

    with monkeypatch.context() as patch:
        CUBE_FAILS[fault](patch)
        WAYS[way](drawn, monkeypatch, path)

    assert len(real_3d) == 1 and "no build" in real_3d[0] and errors == []
    assert _all_of(viewer) == before
    assert _checked(viewer) and _only_what_is_listed(viewer)
    _still_steps(viewer)

    WAYS[way](drawn, monkeypatch, path)

    assert len(real_3d) == 1 and errors == []
    assert _names(viewer) == [CUBE] and _steps(viewer) == (1, 0)
    assert _checked(viewer) and _only_what_is_listed(viewer)


@pytest.mark.parametrize("fault", ["making it", "drawing it"])
def test_a_cube_that_fails_leaves_the_loaded_objects(
        drawn, monkeypatch, tmp_path, real_3d, fault):  # noqa: F811  (fixture)
    """The file's object is in the scene when its cube fails: the object
    stays, with one step, and no cube is listed, drawn or checked."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [OTHER]}, cube=True)
    create = custom_plotter.VPlotter.createScaleCube

    with monkeypatch.context() as patch:
        def creates(self, *a, **k):
            CUBE_FAILS[fault](patch)
            return create(self, *a, **k)

        patch.setattr(custom_plotter.VPlotter, "createScaleCube", creates)
        _load_3d_scene(drawn, monkeypatch, path)

    assert len(real_3d) == 1 and _names(viewer) == [OTHER]
    assert _steps(viewer) == (1, 0)
    assert _checked(viewer) and _only_what_is_listed(viewer)


def test_a_second_cube_that_fails_leaves_the_first(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """A file with two scale cubes alone, the second of which can't be made:
    the first is what was loaded, and it stays."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    path = _file(drawn, tmp_path, {}, cube=True)
    with open(path) as f:
        scene = json.load(f)
    scene["scene_objects"]["scale_cubes"] *= 2
    with open(path, "w") as f:
        json.dump(scene, f)
    cube, made = custom_plotter.vedo.Cube, []

    def second_fails(*a, **k):
        made.append(1)
        if len(made) == 2:
            raise RuntimeError("no build")
        return cube(*a, **k)

    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter.vedo, "Cube", second_fails)
        _load_3d_scene(drawn, monkeypatch, path)

    assert len(real_3d) == 1 and _names(viewer) == [CUBE] and _steps(viewer) == (1, 0)
    assert _checked(viewer) and _only_what_is_listed(viewer)


def test_an_emptied_scene_keeps_its_history_after_a_load_that_fails(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Everything was removed from the scene: Undo still brings it back."""
    _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    full = _shown(viewer)
    viewer.plt.selectAll()
    viewer.plt.removeSelected()
    assert _names(viewer) == [] and _steps(viewer) == (4, 0)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [OTHER]}, cube=True)

    with monkeypatch.context() as patch:
        FAULTS["the worker"][0](patch)
        _load_3d_scene(drawn, monkeypatch, path)

    assert _names(viewer) == [] and _steps(viewer) == (4, 0) and _checked(viewer)
    viewer.undo_act.trigger()
    assert _shown(viewer) == full and real_3d == []


@pytest.mark.parametrize("fault", ["making it", "drawing it"])
def test_a_cube_that_fails_from_the_menu_changes_nothing(
        drawn, monkeypatch, tmp_path, real_3d, fault):  # noqa: F811  (fixture)
    """Display in scene with a cube that can't be made or drawn: no step,
    Redo is kept, and the box is clear again."""
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    viewer.togglesc_act.trigger()
    viewer.undo_act.trigger()
    viewer.undo_act.trigger()
    viewer.redo_act.trigger()
    viewer.redo_act.trigger()
    _move(MINE)(drawn, viewer, monkeypatch)
    viewer.undo_act.trigger()
    before = _all_of(viewer)
    assert CUBE not in _names(viewer) and _steps(viewer)[1] == 1

    with monkeypatch.context() as patch:
        CUBE_FAILS[fault](patch)
        viewer.togglesc_act.trigger()

    assert len(real_3d) == 1 and _all_of(viewer) == before
    assert _checked(viewer) and _only_what_is_listed(viewer)
    _still_steps(viewer)


def _cubes(viewer):
    return viewer.plt.objs.getType("scale_cube")


@pytest.mark.parametrize("fault", ["making it", "drawing it"])
@pytest.mark.parametrize("way", ["undo", "redo"])
@pytest.mark.parametrize("step", ["hide the cube", "move an object", "remove an object"])
def test_a_cube_that_fails_keeps_the_step(
        drawn, monkeypatch, real_3d, step, way, fault):  # noqa: F811  (fixture)
    """The cube of an Undo or Redo step can't be made or drawn: the same
    meshes, both histories and the box stay, one error, and the same command
    then works. Undo draws the cube of every step again."""
    drawn.addTo3D([MINE, OTHER])
    viewer = drawn.viewer
    states = [_shown(viewer)]
    shown_again = [_toggle] if (way, step) == ("redo", "hide the cube") else []
    for act in [_toggle, STEPS[step], *shown_again]:
        act(drawn, viewer, monkeypatch)
        states.append(_shown(viewer))
    act = viewer.undo_act
    if way == "redo":
        act = viewer.redo_act
        viewer.undo_act.trigger()

    def now():
        return ([(o.id, id(o.msh)) for o in viewer.plt.objs.values()], _shown(viewer),
                viewer.undo_states[:], viewer.redo_states[:],
                viewer.togglesc_act.isChecked(), list(viewer.plt.selected))

    before, (undone, redone) = now(), _steps(viewer)
    with monkeypatch.context() as patch:
        CUBE_FAILS[fault](patch)
        act.trigger()

    assert len(real_3d) == 1 and "no build" in real_3d[0]
    assert now() == before and _only_what_is_listed(viewer)

    act.trigger()

    wanted = 1 if way == "undo" else len(states) - 1
    assert _shown(viewer) == states[wanted] and len(real_3d) == 1
    assert _steps(viewer) == ((undone - 1, redone + 1) if way == "undo"
                              else (undone + 1, redone - 1))
    assert _checked(viewer) and _only_what_is_listed(viewer)


def test_a_second_cube_that_fails_keeps_the_step(
        drawn, scene, monkeypatch, real_3d):  # noqa: F811  (fixture)
    """A step with two scale cubes and an object, the second cube of which
    can't be made: the first isn't left in the window."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    for _ in range(2):
        scene.plt.toggleScaleCube(True)
    _cubes(scene)[0].setColor((1, 2, 3))
    _cubes(scene)[1].setAlpha(0.5)
    _cubes(scene)[1].translate(4, 5, 6)
    whole = _shown(scene)
    scene.plt.selectAll()
    scene.plt.removeSelected()
    assert _names(scene) == [] and _steps(scene) == (3, 0)
    cube, made = custom_plotter.vedo.Cube, []

    def second_fails(*a, **k):
        made.append(1)
        if len(made) == 2:
            raise RuntimeError("no build")
        return cube(*a, **k)

    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter.vedo, "Cube", second_fails)
        scene.undo_act.trigger()

    assert len(real_3d) == 1 and made == [1, 1]
    real_3d.clear()
    assert _names(scene) == [] and _steps(scene) == (3, 0)
    assert _checked(scene) and _only_what_is_listed(scene)

    scene.undo_act.trigger()

    assert _shown(scene) == whole and _steps(scene) == (2, 1)
    assert _checked(scene) and _only_what_is_listed(scene)


FLAT = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]]


def _a_step_that_stops_at_an_object(window, monkeypatch, tmp_path, way):
    """A loaded scene with a cube and an object flattened in its file, which
    can't be moved back: the viewer, and the command whose step tries it."""
    path = _file(window, tmp_path, {window.series.jser_fp: [MINE]}, cube=True)
    with open(path) as f:
        scene = json.load(f)
    scene["scene_objects"]["series_fps"][window.series.jser_fp]["objects"][0]["tform"] = FLAT
    with open(path, "w") as f:
        json.dump(scene, f)
    _load_3d_scene(window, monkeypatch, path)
    viewer = window.viewer
    if way == "undo":
        _move(MINE)(window, viewer, monkeypatch)
        return viewer, viewer.undo_act
    _move(CUBE)(window, viewer, monkeypatch)
    viewer.undo_act.trigger()
    # moved without a step: no step of the program leads a Redo here
    viewer.plt.objs.getType("object")[0].translate(3, 0, 0)
    return viewer, viewer.redo_act


@pytest.mark.parametrize("way", ["undo", "redo"])
def test_a_step_that_stops_at_an_object_keeps_one_cube(
        drawn, monkeypatch, tmp_path, real_3d, way):  # noqa: F811  (fixture)
    """An object of the step can't be moved back: the scene, the window, a
    file saved then and the scene opened from it have the one cube."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    viewer, act = _a_step_that_stops_at_an_object(drawn, monkeypatch, tmp_path, way)
    before, cubes = _shown(viewer), _cubes(viewer)

    act.trigger()

    assert real_3d == ["LinAlgError: Singular matrix"]
    assert _cubes(viewer) == cubes and len(cubes) == 1 and _shown(viewer) == before
    assert _checked(viewer) and _only_what_is_listed(viewer)
    saved = str(tmp_path / "saved.json")
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: saved)
    viewer.saveScene()
    with open(saved) as f:
        assert len(json.load(f)["scene_objects"]["scale_cubes"]) == 1
    assert viewer.loadScene(saved)
    assert _names(viewer) == [CUBE, MINE] and _shown(viewer) == before
    assert _only_what_is_listed(viewer) and len(real_3d) == 1


def test_a_cube_that_stays_after_a_failed_step_does_not_hide_the_error(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Taking the step's cube away fails too: the first error is shown."""
    viewer, act = _a_step_that_stops_at_an_object(drawn, monkeypatch, tmp_path, "undo")
    tried = []

    def remove(*things, **k):
        tried.append(things)
        raise RuntimeError("no removal")

    with monkeypatch.context() as patch:
        patch.setattr(viewer.plt, "remove", remove)
        act.trigger()

    assert len(tried) == 1 and real_3d == ["LinAlgError: Singular matrix"]


@pytest.mark.parametrize("cubes", [1, 2])
@pytest.mark.parametrize("way", ["undo", "redo"])
def test_no_redraw_of_a_step_shows_its_cube_twice(
        drawn, monkeypatch, real_3d, way, cubes):  # noqa: F811  (fixture)
    """Everything is selected and an object goes away: each redraw has the
    scene's cubes, no more and no fewer, whichever is taken out first."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    drawn.addTo3D([MINE])
    viewer, plt = drawn.viewer, drawn.viewer.plt
    for _ in range(cubes):
        plt.toggleScaleCube(True)
    render, seen = plt.render, []

    def renders(*a, **k):
        seen.append(sum(_is_drawn(viewer, m) for m in plt.objects
                        if getattr(m, "name", None) == "Cube"))
        return render(*a, **k)

    for first in ("object", "scale_cube"):
        types = {}

        class InOrder(set):
            def __iter__(self):
                return iter(sorted(super().__iter__(), key=lambda i: types.get(i) != first))

        viewer.addToScene([OTHER], [])
        if way == "redo":
            _remove(OTHER)(drawn, viewer, monkeypatch)
            viewer.undo_act.trigger()
        plt.selectAll()
        types.update({i: o.type for i, o in plt.objs.items()})
        seen.clear()
        with monkeypatch.context() as patch:
            patch.setattr(custom_plotter, "set", InOrder, raising=False)
            patch.setattr(plt, "render", renders)
            (viewer.undo_act if way == "undo" else viewer.redo_act).trigger()

        assert set(seen) == {cubes}, first
        assert _names(viewer) == [CUBE] * cubes + [MINE]
        assert [o.name for o in plt.selected] == [MINE]
        assert _checked(viewer) and _only_what_is_listed(viewer)
    assert real_3d == []


def test_the_old_scene_is_hidden_while_a_file_is_built(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Nothing of the open scene shows beside the file's objects, and none of
    it is left in the window afterward."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    old = [o.msh for o in viewer.plt.objs.values()]
    pool, seen = custom_plotter.ThreadPoolProgBar, []

    def looks():
        seen.append(([_is_drawn(viewer, m) for m in old], _checked(viewer),
                     viewer.plt.selected_text.text()))
        return pool()

    monkeypatch.setattr(custom_plotter, "ThreadPoolProgBar", looks)
    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [OTHER]))

    assert seen == [([False] * 3, True, "")]
    assert _names(viewer) == [OTHER] and _only_what_is_listed(viewer)
    assert real_3d == [] and errors == []


# store off alone: with it on, a mesh from another series fails
@pytest.mark.parametrize("store", ["store off"], indirect=True)
def test_a_scene_that_is_back_keeps_its_section_planes(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Another series' sections got thicker on disk, and a file that reads it
    again stops at its second series: the same mesh still gives the same
    section, and the same host tree. The file that loads takes the new ones."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    drawn.saveAllData()
    drawn.series.saveJser()
    other = str(tmp_path / "other.jser")
    shutil.copyfile(drawn.series.jser_fp, other)
    errors = _errors(monkeypatch)
    _load_3d_scene(drawn, monkeypatch, _file(drawn, tmp_path, {other: [MINE]}))
    viewer = drawn.viewer
    obj, = viewer.plt.objs.values()
    planes = dict(viewer.plt.objs.section_maps[other])
    trees = dict(viewer.plt.objs.host_trees)
    snum, z = list(planes.items())[1]

    def section(msh):
        return viewer.plt.getFieldCoords(msh, (1, 1, z))[-1]

    assert section(obj.msh) == snum
    with open(other) as f:
        data = json.load(f)
    for each in data["sections"]:
        if each:
            each["thickness"] *= 4
    with open(other, "w") as f:
        json.dump(data, f)
    path = _file(drawn, tmp_path, {other: [MINE], drawn.series.jser_fp: [OTHER]})
    pool, made = custom_plotter.ThreadPoolProgBar, []

    def second_fails():
        made.append(1)
        if len(made) == 2:
            raise RuntimeError("no build")
        return pool()

    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter, "ThreadPoolProgBar", second_fails)
        _load_3d_scene(drawn, monkeypatch, path)

    assert len(real_3d) == 1 and list(viewer.plt.objs.values()) == [obj]
    assert section(obj.msh) == snum and viewer.plt.objs.section_maps == {other: planes}
    assert viewer.plt.objs.host_trees == trees and _only_what_is_listed(viewer)

    _load_3d_scene(drawn, monkeypatch, path)

    new = viewer.plt.objs.search(MINE, "object", other)
    assert section(new.msh) != snum and viewer.plt.objs.host_trees[other] is not trees[other]
    assert len(real_3d) == 1 and errors == []


def test_the_open_scene_is_back_after_an_error_between_two_series(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """The first series' object is in the scene when the add of the second
    stops at an error: that object goes, and the open scene is back."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    before = _all_of(viewer)
    other = str(tmp_path / "other.jser")
    shutil.copyfile(drawn.series.jser_fp, other)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [OTHER], other: [MINE]})
    pool, made = custom_plotter.ThreadPoolProgBar, []

    def second_fails():
        made.append(_names(viewer))
        if len(made) == 2:
            raise RuntimeError("no build")
        return pool()

    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter, "ThreadPoolProgBar", second_fails)
        _load_3d_scene(drawn, monkeypatch, path)

    assert made == [[], [OTHER]] and len(real_3d) == 1 and errors == []
    assert _all_of(viewer) == before
    _still_steps(viewer)


def test_an_empty_scene_file_still_empties_the_scene(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Nothing in it failed to build, even if an earlier file did."""
    _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    with monkeypatch.context() as patch:
        FAILS["the worker"][0](patch)
        _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [OTHER]))
    assert _names(viewer) == [CUBE, AXIS, MINE]

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path))

    assert _names(viewer) == [] and _steps(viewer) == (0, 0) and _checked(viewer)
    assert real_3d == []


def _closed_during_a_load(window, monkeypatch, tmp_path):
    """The 3D window with an open scene, closed while a file is loaded. Also
    a call for each of its meshes, and for what VTK draws of it, that returns
    None once that is gone."""
    import threading

    from PySide6.QtCore import QTimer
    from vtkmodules.vtkCommonCore import vtkWeakReference

    from PyReconstruct.modules.gui.popup import custom_plotter

    viewer = _with_everything(window, monkeypatch, tmp_path)
    build, done = custom_plotter.generateVolumes, threading.Event()

    def close():
        viewer.container.close()
        done.set()

    def building(*a, **k):
        result = build(*a, **k)
        QTimer.singleShot(0, viewer, close)
        assert done.wait(30)
        return result

    path = _saved_scene(window, tmp_path, [OTHER])
    old = []
    for obj in viewer.plt.objs.values():
        old.append(weakref.ref(obj.msh))
        for part in (obj.msh.actor, obj.msh.dataset):
            ref = vtkWeakReference()
            ref.Set(part)
            old.append(ref.Get)
    with monkeypatch.context() as patch:
        patch.setattr(custom_plotter, "generateVolumes", building)
        _load_3d_scene(window, monkeypatch, path)
    return viewer, old


def test_a_window_closed_during_the_load_stays_closed(
        drawn, monkeypatch, tmp_path, real_3d, qapp):  # noqa: F811  (fixture)
    """Closed while a file is loaded into an open scene: nothing is put
    back into it, no error, and none of its meshes is kept, however often."""
    errors, kept = _errors(monkeypatch), []

    for _ in range(3):
        viewer, old = _closed_during_a_load(drawn, monkeypatch, tmp_path)

        assert viewer.is_closed and _3d_windows() == [] and _names(viewer) == []
        kept += old
        qapp.processEvents()
        gc.collect()
        assert len(old) == 9 and [ref for ref in kept if ref() is not None] == []
    assert real_3d == [] and errors == []


def test_a_file_that_builds_in_part_is_still_loaded(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """One mesh of two fails: the file's other object replaces the open
    scene, as before."""
    _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [MINE, OTHER]})

    with monkeypatch.context() as patch:
        _mesh_number(2)(patch)
        _load_3d_scene(drawn, monkeypatch, path)

    assert len(real_3d) == 1 and _names(viewer) == [MINE]
    assert _steps(viewer) == (1, 0) and _checked(viewer)


def test_the_object_list_shows_the_scene_that_is_back(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """The 3D boxes follow the scene out and back in."""
    _errors(monkeypatch)
    _scene_notices(monkeypatch)
    table = _object_list(drawn)
    _choose(drawn, "list", MINE, "addobjto3D_act")
    assert _ticked(table, MINE)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [OTHER]})

    with monkeypatch.context() as patch:
        FAILS["the worker"][0](patch)
        _load_3d_scene(drawn, monkeypatch, path)

    assert _names(drawn.viewer) == [MINE]
    assert _ticked(table, MINE) and not _ticked(table, OTHER)


def test_the_object_list_follows_a_file_and_an_error_after_its_first_object(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """The 3D boxes change to a file's objects when it loads, and change
    back when a later file stops after its first object is in the scene."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    table = _object_list(drawn)
    _choose(drawn, "list", MINE, "addobjto3D_act")
    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [OTHER]))
    assert _ticked(table, OTHER) and not _ticked(table, MINE)
    other = str(tmp_path / "other.jser")
    shutil.copyfile(drawn.series.jser_fp, other)
    path = _file(drawn, tmp_path, {drawn.series.jser_fp: [MINE], other: [MINE]})
    pool, boxes = custom_plotter.ThreadPoolProgBar, []

    def second_fails():
        boxes.append((_ticked(table, MINE), _ticked(table, OTHER)))
        if len(boxes) == 2:
            raise RuntimeError("no build")
        return pool()

    monkeypatch.setattr(custom_plotter, "ThreadPoolProgBar", second_fails)
    _load_3d_scene(drawn, monkeypatch, path)

    assert boxes == [(False, False), (True, False)] and len(real_3d) == 1
    assert _names(drawn.viewer) == [OTHER]
    assert _ticked(table, OTHER) and not _ticked(table, MINE) and errors == []
