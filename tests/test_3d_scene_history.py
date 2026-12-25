"""The 3D scene's Undo and Redo with a scale cube, and the open scene when a
scene file can't be loaded whole.

Undo put the scale cube back through the command that shows it, which takes
an undo step and empties Redo. Loading a file cleared the open scene and its
history before it was known whether the file's other series were there, or
whether anything in it could be built.

Driven through the real menus and the real 3D window, with only its drawing
off, under both store settings.
"""
import json
import os
import shutil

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

def _shown(viewer):
    """What the scene shows: each object with its color, opacity and place,
    and whether it is drawn. An object brought back has a new ID."""
    import numpy as np

    return sorted(
        (o.type, o.name, tuple(o.color), round(o.alpha, 6),
         tuple(np.round(np.ravel(o.tform), 6)), o.msh in viewer.plt.objects)
        for o in viewer.plt.objs.values())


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


FAILS = {
    **{f: FAULTS[f] for f in ("the worker", "each mesh", "the add", "the first mesh")},
    "the drawing": (_one_drawing, (0, 0, 1)),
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
    assert len(_3d_windows()) == 1
    _still_steps(viewer)

    WAYS[way](drawn, monkeypatch, path)

    assert (len(errors), len(notes), len(real_3d)) == reported
    assert _names(viewer) == sorted([CUBE, OTHER]) and _steps(viewer) == (2, 0)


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


def test_a_window_closed_during_the_load_stays_closed(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Closed while a file is loaded into an open scene: nothing is put
    back into it, and no error."""
    import threading

    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.gui.popup import custom_plotter

    errors = _errors(monkeypatch)
    viewer = _with_everything(drawn, monkeypatch, tmp_path)
    build, done = custom_plotter.generateVolumes, threading.Event()

    def close():
        viewer.container.close()
        done.set()

    def building(*a, **k):
        result = build(*a, **k)
        QTimer.singleShot(0, viewer, close)
        assert done.wait(30)
        return result

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [OTHER]))

    assert viewer.is_closed and _3d_windows() == [] and _names(viewer) == []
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
