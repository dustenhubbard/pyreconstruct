"""The 3D window after a scene file it can't use, a build that fails or a save
that fails.

A new 3D window is the main window's viewer before its first scene is built.
An error then left it neither shown nor closed, so every later scene file and
Add to scene went into a window nobody could see. A scene file with a part
missing raised after the open scene was cleared or half loaded.

A scene file is now read and checked first. One that can't be used gives one
notice with its name and changes nothing. A new window closes when its build
failed and left it nothing to show, and the error is reported as before. A
file that can be used opens one, even if the objects it names were deleted
from their series. One whose series files are all gone gives a notice with
their paths and opens none.

Driven through the real menus and the real 3D window, with only its drawing
off, under both store settings.
"""
import json
import os
import shutil
import sys

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import OTHER, _choose
from tests.test_held_copy_scene_reads import _everything, _names
from tests.test_held_copy_scene_undo import _scene_notices
from tests.test_held_section_3d_window import (  # noqa: F401  (fixture)
    real_3d,
)
from tests.test_held_section_3d_window import (
    _3d_windows,
    _errors,
    _load_3d_scene,
    _open_first,
    _saved_scene,
)
from tests.test_scene_add_keeps_redo import _with_both
from tests.test_trace_import_rollback_gui import AXIS, MINE
from tests.test_undo_object_followups import _delete, _traces

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives (answers uses them)
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


@pytest.fixture
def drawn(store, window, main_window_dialogs, answers):  # noqa: F811  (fixture)
    """The main window on a section with MINE, beside OTHER and AXIS."""
    for snum in sorted(window.series.sections)[1::-1]:
        window.changeSection(snum)
    rollback._draw(window, MINE)
    _with_both(window)
    return window


# --------------------------------------------------------------------------- #
# Files that can't be used                                                    #
# --------------------------------------------------------------------------- #

def _without(*keys):
    """The scene with the part at keys taken out."""
    def damage(scene):
        part = scene
        for key in keys[:-1]:
            part = part[key]
        del part[keys[-1]]
    return damage


def _with(value, *keys):
    """The scene with value at keys."""
    def damage(scene):
        part = scene
        for key in keys[:-1]:
            part = part[key]
        part[keys[-1]] = value
    return damage


def _group(kind, value):
    """The scene with value for a list of its open series."""
    def damage(scene):
        group, = scene["scene_objects"]["series_fps"].values()
        group[kind] = value
    return damage


def _emptied(kind, value):
    """The scene with value for one list of its open series and [] for the
    other."""
    def damage(scene):
        group, = scene["scene_objects"]["series_fps"].values()
        group.update({"objects": [], "ztraces": [], kind: value})
    return damage


def _ungrouped(scene):
    """The scene with an object and no list of z-traces."""
    group, = scene["scene_objects"]["series_fps"].values()
    del group["ztraces"]


# what is written in place of a good file, from its text
WRITTEN = {
    "empty": lambda text: b"",
    "cut off": lambda text: text[:len(text) // 2].encode(),
    "another kind of file": lambda text: b"\x89PNG\r\n\x1a\n\x00\xff\xfe\xfd",
    "plain text": lambda text: b"section,name\n0,d01\n",
    "another encoding": lambda text: text.encode("utf-16"),
    "nested too deep": lambda text: b"[" * 200_000,
    "a list": lambda text: b"[]",
    "a word": lambda text: b'"scene"',
    "null": lambda text: b"null",
    "another program's": lambda text: b'{"name": "x", "version": 1}',
    "a color past the largest number": lambda text: text.replace(
        "[150, 150, 150]", "1e309").encode(),
    "an object color past the largest number": lambda text: text.replace(
        f'"name": "{MINE}"', f'"name": "{MINE}", "color": 1e309').encode(),
    # Python 3.12 and later read this, and vedo goes into it level by level
    "a color nested too deep": lambda text: text.replace(
        "[150, 150, 150]", "[" * 3000 + "]" * 3000).encode(),
}
# what is changed in the content of a good file
CHANGED = {
    "no objects part": _without("scene_objects"),
    "no series": _without("scene_objects", "series_fps"),
    "a list of series": _with([], "scene_objects", "series_fps"),
    "no scale cubes": _without("scene_objects", "scale_cubes"),
    "a scale cube without a color": _without("scene_objects", "scale_cubes", 0, "color"),
    "no camera": _without("camera"),
    "a camera without a distance": _without("camera", "distance"),
    "a camera at two numbers": _with([0, 0], "camera", "position"),
    "a camera at a word": _with([0, "up", 0], "camera", "view_up"),
    "a zoom that is a word": _with("near", "camera", "parallel_scale"),
    "a projection that is a word": _with("flat", "camera", "parallel_projection"),
    "a projection with a decimal point": _with(1.0, "camera", "parallel_projection"),
    "a projection out of range": _with(2 ** 70, "camera", "parallel_projection"),
    "a group without z-traces": _ungrouped,
    "an object beside null z-traces": _group("ztraces", None),
    "a group of numbers": _group("objects", 5),
    "a group that is a word": _group("objects", MINE),
    "an object without a name": _group("objects", [{"color": [1, 2, 3]}]),
    "names and objects mixed": _group("objects", [MINE, {"name": OTHER}]),
    "an object with half a color": _group("objects", [{"name": MINE, "color": [1, 2]}]),
    "an object with a word for opacity": _group("objects", [{"name": MINE, "alpha": "half"}]),
    "an object with an uneven transform": _group(
        "objects", [{"name": MINE, "tform": [[1, 0], [0]]}]),
    "an object with four color numbers": _group(
        "objects", [{"name": MINE, "color": [3, 4, 5, 255]}]),
    "an object with a color too long to be a number": _group(
        "objects", [{"name": MINE, "color": [10 ** 400, 1, 1]}]),
    "an object with a broken color code": _group("objects", [{"name": MINE, "color": "#zz"}]),
    "an object with opacity in quotes": _group("objects", [{"name": MINE, "alpha": "0.5"}]),
    # neither a list nor null, in a series nothing is asked of
    **{
        f"{word} for {kind}": _emptied(kind, value)
        for kind in ("objects", "ztraces")
        for word, value in (("a mapping", {}), ("zero", 0), ("false", False), ("no text", ""))
    },
}
DAMAGED = [*WRITTEN, *CHANGED, "gone", "a folder"]


def _damaged(window, tmp_path, kind):
    """The path of a scene file that can't be used."""
    text = json.dumps(_whole(window, tmp_path))
    path = tmp_path / f"{kind} scene.json"
    if kind in WRITTEN:
        path.write_bytes(WRITTEN[kind](text))
    elif kind in CHANGED:
        scene = json.loads(text)
        CHANGED[kind](scene)
        path.write_text(json.dumps(scene))
    elif kind == "a folder":
        path.mkdir()
    return str(path)


def _whole(window, tmp_path):
    """The content of a scene file with every part Save scene... writes."""
    with open(_saved_scene(window, tmp_path, [MINE], [AXIS])) as f:
        scene = json.load(f)
    scene["scene_objects"]["scale_cubes"] = [{
        "id": "abcdef", "name": "Scale Cube", "color": [150, 150, 150],
        "alpha": 1, "tform": [[float(i == j) for j in range(4)] for i in range(4)],
    }]
    return scene


def _unreadable(path):
    """The notice for a file that can't be used."""
    return f"PyReconstruct can't read {os.path.basename(path)} as a 3D scene."


@pytest.mark.parametrize("kind", DAMAGED)
def test_a_file_that_cant_be_used_opens_no_window_and_a_good_one_then_does(
        drawn, monkeypatch, tmp_path, real_3d, kind):  # noqa: F811  (fixture)
    """Load 3D scene... with no 3D window open: one notice with the file's
    name, no error and no 3D window. A good file after it opens one."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    path = _damaged(drawn, tmp_path, kind)

    for times in (1, 2):
        _load_3d_scene(drawn, monkeypatch, path)

        assert notes == [_unreadable(path)] * times
        assert _3d_windows() == []
        assert not drawn.viewer or drawn.viewer.is_closed

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [MINE], [AXIS]))

    assert real_3d == [] and errors == [] and asked == [] and len(notes) == 2
    assert len(_3d_windows()) == 1
    assert _names(drawn.viewer) == [AXIS, MINE]


@pytest.mark.parametrize("then", ["object menu", "3D box", "z-trace list"])
def test_add_to_scene_opens_a_window_after_a_file_that_cant_be_used(
        drawn, monkeypatch, tmp_path, real_3d, then):  # noqa: F811  (fixture)
    """Add to scene from the field, the Object List and the Z-trace List."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    _load_3d_scene(drawn, monkeypatch, _damaged(drawn, tmp_path, "cut off"))
    assert _3d_windows() == []

    _open_first(then, drawn, monkeypatch, tmp_path)()

    assert real_3d == [] and errors == [] and asked == [] and len(notes) == 1
    assert len(_3d_windows()) == 1
    assert _names(drawn.viewer) == [AXIS if then == "z-trace list" else MINE]


def _camera(viewer):
    camera = viewer.plt.camera
    return (
        camera.GetPosition(), camera.GetFocalPoint(), camera.GetViewUp(),
        camera.GetDistance(), camera.GetParallelProjection(),
        camera.GetParallelScale(), viewer.orthographic_act.isChecked(),
        viewer.togglesc_act.isChecked(),
    )


def _from_the_scene(action):
    """A file chosen in the 3D window's own File menu."""
    def load(window, monkeypatch, path):
        from PyReconstruct.modules.gui.popup import custom_plotter

        monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: path)
        getattr(window.viewer, action).trigger()
    return load


@pytest.mark.parametrize("way", [
    _load_3d_scene, _from_the_scene("loadscene_act"),
    _from_the_scene("addtoscenefromsave_act"),
], ids=["Load 3D scene", "Load scene", "From save file"])
def test_a_file_that_cant_be_used_leaves_the_open_scene(
        drawn, monkeypatch, tmp_path, real_3d, way):  # noqa: F811  (fixture)
    """The three ways to load a file into an open 3D window: each file that
    can't be used gives its notice and leaves the objects, the marks, the
    selection, the camera, Undo and Redo, which both still work."""
    errors = _errors(monkeypatch)
    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [MINE], [AXIS]))
    viewer, plt = drawn.viewer, drawn.viewer.plt
    mine = plt.objs.search(MINE, "object", drawn.series.jser_fp)
    plt.selected = [mine]
    for _ in range(2):
        plt.translateSelected(3, 0, 0)
    viewer.undo_act.trigger()
    viewer.markStale([MINE], [AXIS])
    plt.camera.SetPosition(1, 2, 30)
    plt.camera.SetParallelScale(7)
    assert _names(viewer) == [AXIS, MINE]
    assert viewer.undo_states and viewer.redo_states
    before, camera = _everything(viewer), _camera(viewer)
    notes, asked = _scene_notices(monkeypatch)

    for kind in DAMAGED:
        notes.clear()
        bad = _damaged(drawn, tmp_path, kind)

        way(drawn, monkeypatch, bad)

        assert notes == [_unreadable(bad)], kind
        assert drawn.viewer is viewer and len(_3d_windows()) == 1, kind
        assert _everything(viewer) == before, kind
        assert _camera(viewer) == camera, kind

    assert real_3d == [] and errors == [] and asked == []
    moved = mine.tform[0][3]
    viewer.redo_act.trigger()
    assert mine.tform[0][3] == moved + 3
    viewer.undo_act.trigger()
    assert mine.tform[0][3] == moved


def test_an_older_scene_file_still_opens_in_perspective(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """A file from before the projection was saved, and one with names alone."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    scene = _whole(drawn, tmp_path)
    for key in ("parallel_projection", "parallel_scale"):
        del scene["camera"][key]
    path = tmp_path / "older.json"
    path.write_text(json.dumps(scene))

    _load_3d_scene(drawn, monkeypatch, str(path))

    assert len(_3d_windows()) == 1 and len(_names(drawn.viewer)) == 3
    assert not drawn.viewer.orthographic_act.isChecked()
    assert drawn.viewer.plt.camera.GetParallelProjection() == 0

    names = _saved_scene(drawn, tmp_path, [MINE, OTHER], by_name=True)
    _load_3d_scene(drawn, monkeypatch, names)

    assert _names(drawn.viewer) == sorted([MINE, OTHER])
    assert real_3d == [] and errors == [] and notes == [] and asked == []


def test_a_scene_file_without_objects_still_opens(
        drawn, monkeypatch, tmp_path, real_3d):  # noqa: F811  (fixture)
    """An empty scene can be saved, so its file opens an empty 3D window."""
    notes, asked = _scene_notices(monkeypatch)

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path))

    assert real_3d == [] and notes == [] and asked == []
    assert len(_3d_windows()) == 1 and _names(drawn.viewer) == []


# one of each kind of value JSON can hold where another belongs
VALUES = [
    None, True, False, 0, -1, 0.5, 1e308, float("inf"), float("nan"), 10 ** 400,
    "", "red", "#zz", "\ud800", [], {}, [1], [1, 2, 3], [1, 2, 3, 4], [10 ** 400, 1, 1],
    [1.5, 10 ** 400, 0], [float("inf"), 1, 1], [None, 1, 1], ["1", 1, 1], [[1, 2, 3]],
    [[float("inf"), 0], [0, 1]], [{}], [{"name": 5}], ["x"], {"a": 1}, {"name": "x"},
]


def _places(part, keys=()):
    """The keys to each part inside a part of a scene."""
    inside = part.items() if isinstance(part, dict) else (
        enumerate(part) if isinstance(part, list) else ())
    for key, value in inside:
        yield (*keys, key)
        yield from _places(value, (*keys, key))


def test_the_check_of_a_file_answers_whatever_it_holds(
        drawn, tmp_path, real_3d):  # noqa: F811  (fixture)
    """Each value in each place: usable or not, and never an error, which
    would not name the file."""
    from PyReconstruct.modules.gui.popup.custom_plotter import isScene

    whole = _whole(drawn, tmp_path)
    group, = whole["scene_objects"]["series_fps"].values()
    for entry in (*group["objects"], *group["ztraces"]):
        entry.update(color=[1, 2, 3], alpha=1, tform=None)
    nested = []
    for _ in range(3000):
        nested = [nested]
    text = json.dumps(whole)
    assert isScene(whole) is True

    for keys in _places(whole):
        for value in (*VALUES, nested):
            scene = json.loads(text)
            _with(value, *keys)(scene)
            assert isScene(scene) in (True, False), keys
    for value in (*VALUES, nested):
        assert isScene(value) is False


# parts PyReconstruct doesn't write this way, and draws
ACCEPTED = {
    "projection 0": _with(0, "camera", "parallel_projection"),
    "projection 1": _with(1, "camera", "parallel_projection"),
    "opacity true": _group("objects", [{"name": MINE, "alpha": True}]),
    "opacity false": _group("objects", [{"name": MINE, "alpha": False}]),
    "a named color": _group("objects", [{"name": MINE, "color": "red"}]),
    "a word that is no color": _group("objects", [{"name": MINE, "color": "nothing"}]),
    "a color code": _group("objects", [{"name": MINE, "color": "#ff0000"}]),
    "a numbered color": _group("objects", [{"name": MINE, "color": 3}]),
    "an empty transform": _group("objects", [{"name": MINE, "tform": []}]),
    "a scale cube with a named color": _with(
        "red", "scene_objects", "scale_cubes", 0, "color"),
}


@pytest.mark.parametrize("form", list(ACCEPTED))
def test_a_file_written_another_way_opens_and_so_does_its_saved_copy(
        drawn, monkeypatch, tmp_path, real_3d, form):  # noqa: F811  (fixture)
    """Loaded, saved with Save scene... and loaded again: all of it is there
    each time, without a notice."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    scene = _whole(drawn, tmp_path)
    ACCEPTED[form](scene)
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(scene))
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: str(path))

    for _ in range(2):
        _load_3d_scene(drawn, monkeypatch, str(path))

        shown, = _3d_windows()
        assert _names(drawn.viewer) == ["Scale Cube", AXIS, MINE]
        assert drawn.viewer.plt.camera.GetParallelProjection() == (form != "projection 0")
        drawn.viewer.savescene_act.trigger()
        shown.close()

    assert real_3d == [] and errors == [] and notes == [] and asked == []


# store off alone: with it on, a mesh from another series fails, since that
# series' store is opened on the worker's thread and closed on this one
@pytest.mark.parametrize("store", ["store off"], indirect=True)
@pytest.mark.parametrize("cube", [True, False], ids=["scale cube", "no scale cube"])
@pytest.mark.parametrize("deleted", [True, False], ids=["deleted", "still there"])
def test_a_saved_scene_opens_from_another_series(
        drawn, monkeypatch, tmp_path, real_3d, deleted, cube):  # noqa: F811  (fixture)
    """A scene saved from one series and loaded with another open. It opens
    a 3D window even if its object was deleted since: with the scale cube
    alone, or with nothing, and one notice names the object."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    source = os.path.basename(drawn.series.jser_fp)
    other, path = str(tmp_path / "other.jser"), str(tmp_path / "saved.json")
    shutil.copyfile(drawn.series.jser_fp, other)
    _choose(drawn, "field", MINE, "addobjto3D_act")
    if cube:
        drawn.viewer.togglesc_act.trigger()
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: path)
    drawn.viewer.savescene_act.trigger()
    drawn.viewer.container.close()
    if deleted:
        _delete(drawn, _traces(drawn, MINE))
        assert MINE not in drawn.series.data["objects"]
    drawn.saveAllData()
    drawn.series.saveJser()
    drawn.openSeries(jser_fp=other, query_prev=False)
    assert drawn.series.jser_fp == other

    _load_3d_scene(drawn, monkeypatch, path)

    assert len(_3d_windows()) == 1
    assert _names(drawn.viewer) == ["Scale Cube"] * cube + [MINE] * (not deleted)
    assert notes == [f"The object(s) {MINE} do not exist in {source}."] * deleted
    assert real_3d == [] and errors == [] and asked == []


@pytest.mark.parametrize("kind", ["object", "z-trace"])
def test_an_add_of_names_that_are_gone_says_so_and_opens_a_window(
        drawn, monkeypatch, real_3d, kind):  # noqa: F811  (fixture)
    """Nothing failed to build: the notice, and an empty 3D window."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)

    drawn.addTo3D(["gone"], ztraces=kind == "z-trace")

    assert len(notes) == 1 and "None of the requested" in notes[0]
    assert len(_3d_windows()) == 1 and _names(drawn.viewer) == []
    assert real_3d == [] and errors == [] and asked == []


# --------------------------------------------------------------------------- #
# A first build that fails                                                    #
# --------------------------------------------------------------------------- #

def _raises(*a, **k):
    raise RuntimeError("no build")


def _the_worker(patch):
    from PyReconstruct.modules.gui.popup import custom_plotter

    patch.setattr(custom_plotter, "generateVolumes", _raises)


def _each_mesh(patch):
    from PyReconstruct.modules.backend.volume import generate_volumes as volumes

    patch.setattr(volumes.Surface, "generate3D", _raises)
    patch.setattr(volumes.Ztrace3D, "generate3D", _raises)


def _the_add(patch):
    from PyReconstruct.modules.gui.popup import custom_plotter

    patch.setattr(custom_plotter, "ThreadPoolProgBar", _raises)


def _mesh_number(failing):
    """The mesh of that number fails, of those the worker returns."""
    def fail(patch):
        import vedo

        made, make = [], vedo.Mesh.__init__

        def counted(self, inputobj=None, *a, **k):
            if isinstance(inputobj, list):  # points and faces, as placed
                made.append(self)
                if len(made) == failing:
                    _raises()
            make(self, inputobj, *a, **k)

        patch.setattr(vedo.Mesh, "__init__", counted)
    return fail


def _the_drawing(patch):
    """The first mesh is made, and can't be added to the window."""
    import vedo
    from PyReconstruct.modules.gui.popup import custom_plotter

    add = custom_plotter.VPlotter.add

    def adds(self, *things):
        if any(type(thing) is vedo.Mesh for thing in things):
            _raises()
        return add(self, *things)

    patch.setattr(custom_plotter.VPlotter, "add", adds)


def _the_window(patch):
    from PyReconstruct.modules.gui.popup import custom_plotter

    patch.setattr(custom_plotter.VPlotter, "show", _raises)


# what fails -> how that is reported: (error dialogs, notices, uncaught errors)
FAULTS = {
    "the worker": (_the_worker, (1, 0, 0)),
    "each mesh": (_each_mesh, (0, 1, 0)),
    "the add": (_the_add, (0, 0, 1)),
    "the first mesh": (_mesh_number(1), (0, 0, 1)),
    "the drawing": (_the_drawing, (0, 0, 1)),
    "the window": (_the_window, (0, 0, 1)),
}


@pytest.mark.parametrize("fault", list(FAULTS))
@pytest.mark.parametrize("how", ["scene file", "object menu", "z-trace list"])
def test_a_first_build_that_fails_leaves_no_window(
        drawn, monkeypatch, tmp_path, real_3d, how, fault):  # noqa: F811  (fixture)
    """The first scene, from a file or from Add to scene, fails to build or
    to show: the error is reported once and no 3D window is left. The next
    file and the next add each open one."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    act = _open_first(how, drawn, monkeypatch, tmp_path)
    fail, reported = FAULTS[fault]

    with monkeypatch.context() as patch:
        fail(patch)
        act()

    assert (len(errors), len(notes), len(real_3d)) == reported
    assert "no build" in str(errors + notes + real_3d)
    assert _3d_windows() == []
    assert drawn.viewer.is_closed

    for again in (act, lambda: _choose(drawn, "field", MINE, "addobjto3D_act")):
        again()

        assert (len(errors), len(notes), len(real_3d)) == reported and asked == []
        shown, = _3d_windows()
        assert _names(drawn.viewer) == [AXIS if how == "z-trace list" and again is act
                                        else MINE]
        shown.close()


# what is left to show -> (the mesh that fails, what the file holds)
LEFT = {
    "the scale cube": (1, [MINE], True, ["Scale Cube"]),
    "an object placed before": (2, [MINE, OTHER], False, [MINE]),
    "nothing, and a later series without its object": (1, [MINE], False, []),
}


@pytest.mark.parametrize("left", list(LEFT))
def test_a_mesh_that_fails_leaves_what_else_there_is(
        store, drawn, monkeypatch, tmp_path, real_3d, left):  # noqa: F811  (fixture)
    """A mesh from a scene file can't be made after the worker returned it:
    the error is reported once. The window stays with what else it holds, and
    with nothing it closes, also if a later group had no error."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    failing, names, cube, shown = LEFT[left]
    scene = _whole(drawn, tmp_path)
    groups = scene["scene_objects"]["series_fps"]
    groups[drawn.series.jser_fp] = {"objects": names, "ztraces": []}
    if not cube:
        scene["scene_objects"]["scale_cubes"] = []
    if not shown:
        other = str(tmp_path / "other.jser")
        shutil.copyfile(drawn.series.jser_fp, other)
        groups[other] = {"objects": ["gone"], "ztraces": []}
    path = tmp_path / "scene.json"
    path.write_text(json.dumps(scene))

    with monkeypatch.context() as patch:
        _mesh_number(failing)(patch)
        _load_3d_scene(drawn, monkeypatch, str(path))

    assert "no build" in real_3d[0]
    # with the store on, closing another series after its meshes are built
    # gives an error of its own, before the notice
    closing = [e for e in real_3d if "SQLite objects created in a thread" in e]
    assert closing == [] or (store == "store on" and not shown)
    assert len(real_3d) == 1 + bool(closing)
    lacking = not shown and not closing
    assert notes == ["The object(s) gone do not exist in other.jser."] * lacking
    assert errors == [] and asked == []
    assert len(_3d_windows()) == bool(shown) and drawn.viewer.is_closed == (not shown)
    if shown:
        assert _names(drawn.viewer) == shown

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [MINE]))

    assert len(_3d_windows()) == 1 and _names(drawn.viewer) == [MINE]


# --------------------------------------------------------------------------- #
# A save that fails before a refresh                                          #
# --------------------------------------------------------------------------- #

def _activated(viewer):
    """The 3D window activated. Its error goes on to the exception hook, as
    from Qt's own event loop; sendEvent raises it here instead."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    try:
        QApplication.sendEvent(viewer.container, QEvent(QEvent.Type.WindowActivate))
    except OSError as error:
        sys.excepthook(type(error), error, error.__traceback__)


REFRESHES = {
    "from the menu": lambda viewer: viewer.refreshstale_act.trigger(),
    "on activation": _activated,
}


@pytest.mark.parametrize("retry", list(REFRESHES))
@pytest.mark.parametrize("refresh", list(REFRESHES))
def test_an_edited_object_is_refreshed_after_a_save_that_failed(
        drawn, monkeypatch, tmp_path, real_3d, refresh, retry):  # noqa: F811  (fixture)
    """A trace added to an object in the scene with no section held, and a
    refresh whose save fails: the error is reported, the old mesh stays and
    so does its mark, and the next refresh builds the object again."""
    errors = _errors(monkeypatch)
    _choose(drawn, "field", MINE, "addobjto3D_act")
    viewer = drawn.viewer
    old, = viewer.plt.objs.values()
    rollback._draw(drawn, MINE, offset=0.5)
    assert viewer.plt.objs.stale_ids == {old.id}

    def full(*a, **k):
        raise OSError("disk full")

    with monkeypatch.context() as failing:
        failing.setattr(drawn.field.section, "save", full)
        for times in (1, 2):
            REFRESHES[refresh](viewer)

            assert len(real_3d) == times and "disk full" in real_3d[-1]
            assert list(viewer.plt.objs.values()) == [old]
            assert viewer.plt.objs.stale_ids == {old.id}

    REFRESHES[retry](viewer)

    assert len(real_3d) == 2 and errors == []
    new, = viewer.plt.objs.values()
    assert new is not old and new.name == MINE
    assert viewer.plt.objs.stale_ids == set()
    assert len(new.msh.vertices) > len(old.msh.vertices)


@pytest.mark.parametrize("cube", [True, False], ids=["scale cube", "no scale cube"])
def test_a_scene_file_of_a_series_that_is_gone(
        drawn, monkeypatch, tmp_path, real_3d, cube):  # noqa: F811  (fixture)
    """A file with an object of a series that is no longer at its path, and
    of no other: one notice with the path, no error, and no 3D window, with a
    scale cube in the file too. A good file then opens."""
    notes, asked = _scene_notices(monkeypatch)
    errors = _errors(monkeypatch)
    scene = _whole(drawn, tmp_path)
    group, = scene["scene_objects"]["series_fps"].values()
    scene["scene_objects"]["series_fps"] = {str(tmp_path / "away.jser"): group}
    if not cube:
        scene["scene_objects"]["scale_cubes"] = []
    path = tmp_path / "away.json"
    path.write_text(json.dumps(scene))

    _load_3d_scene(drawn, monkeypatch, str(path))

    assert len(notes) == 1 and str(tmp_path / "away.jser") in notes[0]
    assert _3d_windows() == [] and drawn.viewer.is_closed

    _load_3d_scene(drawn, monkeypatch, _saved_scene(drawn, tmp_path, [MINE]))

    assert len(notes) == 1 and errors == [] and asked == [] and real_3d == []
    assert len(_3d_windows()) == 1 and _names(drawn.viewer) == [MINE]
