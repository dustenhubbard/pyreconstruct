"""The 3D scene's own reads of the open series, while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy (test_trace_import_rollback_gui.py).
Four scene actions build meshes from every section file of the open series,
and each changed something before it stopped at that read in a Task Error:

- Scene > Reload selected saved the series first.
- Scene > Refresh edited objects, and the same refresh when the window is
  activated, took the stale marks first, so later refreshes skipped the
  objects and their meshes stayed out of date.
- File > Add to scene > From save file... added a scene step first, so Redo
  was gone.
- File > Load scene... cleared the scene and its history first.

Each is now refused whole, with the held-copy notice, before it changes
anything; the refresh on activation keeps its marks without a notice, since
it runs every time the window is activated. Once the section reads again,
each works as before. An action that reads nothing of the open series (its
objects are gone from the series, or come from another series) runs as
before on a held copy.

Driven through the real window and the real scene, under both store
settings, with the 3D viewer built offscreen as the 3D scene tests build it.
"""
import copy
import json
import os
import shutil

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import OTHER, _moved_and_undone, _scene
from tests.test_held_copy_scene_undo import _held_as, _in_scene, _scene_notices, _sources
from tests.test_trace_import_rollback_gui import (
    AXIS,
    IMPORTED,
    MINE,
    _notice,
    _read_again,
)
from tests.test_undo_object_followups import _draw

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


def _watched(window, monkeypatch, viewer):
    """The viewer's scene notices and questions, and the window's saves.
    Returns (notes, asked, saves)."""
    notes, asked = _scene_notices(monkeypatch)
    saves = []
    save = window.saveAllData
    monkeypatch.setattr(window, "saveAllData",
                        lambda *a, **k: saves.append(1) or save(*a, **k))
    return notes, asked, saves


def _everything(viewer):
    """All a refused action may not change: the scene's objects, its stale
    marks, the selection, the camera and both history stacks."""
    objs = viewer.plt.objs
    return (
        [(o.id, o.name, o.type, o.series_fp, copy.deepcopy(o.tform))
         for o in objs.values()],
        sorted(objs[i].name for i in objs.stale_ids),
        [o.id for o in viewer.plt.selected],
        viewer.plt.camera.GetPosition(),
        copy.deepcopy(viewer.undo_states),
        copy.deepcopy(viewer.redo_states),
    )


def _refused(window, viewer, act, first, raised, held_notices, reads, errors,
             notes, asked, saves, notice=True):
    """act() on a held copy: says why once (or, for notice=False, says
    nothing), reads, saves and asks nothing, shows no error and changes
    nothing in the scene or the series."""
    held_notices.clear()
    reads.clear()
    before = _everything(viewer)
    attrs = copy.deepcopy(window.series.obj_attrs)
    modified = window.series.modified

    act()

    assert raised[1:] == []
    assert held_notices == ([_notice(first)] if notice else [])
    assert errors == [] and reads == [] and saves == []
    assert notes == [] and asked == []
    assert _everything(viewer) == before
    assert window.series.obj_attrs == attrs
    assert window.series.modified == modified


def _names(viewer):
    return sorted(o.name for o in viewer.plt.objs.values())


# --------------------------------------------------------------------------- #
# Reload selected                                                             #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_reload_selected_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """Reload selected with an object of the open series selected, on a
    held copy shown or kept: it says why before it saves the series or
    starts the mesh worker, and the scene stays as it was. Once the section
    reads again, it builds the mesh from the section files."""
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, held_as)
    viewer, reads, errors = _scene(window, monkeypatch)
    viewer.plt.selected = _in_scene(window, viewer, MINE)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, viewer.reload, first, raised, held_notices,
             reads, errors, notes, asked, saves)

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()

    viewer.reload()

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads and saves
    assert _names(viewer) == [MINE]


def test_reload_selected_of_a_gone_object_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """The control: Reload selected of an object gone from the series reads
    no section, so on a held copy it is not refused; it takes the object out
    of the scene as before."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown",
        prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    viewer.plt.selected = _in_scene(window, viewer, MINE)
    _in_scene(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    held_notices.clear()
    reads.clear()

    viewer.reload()

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert _names(viewer) == [OTHER]


# --------------------------------------------------------------------------- #
# Refresh edited objects, and the refresh when the window is activated        #
# --------------------------------------------------------------------------- #

def _activate(viewer, monkeypatch):
    """A refresh the way the 3D window's activation starts one: the window
    activated, with auto-refresh on."""
    from PySide6.QtCore import QEvent

    from PyReconstruct.modules.gui.popup.custom_plotter import Container

    assert viewer.series.getOption("3D_auto_refresh") is True
    container = Container()
    # the offscreen viewer is not the window's real central widget and has
    # no menu: the event goes straight to the window's handler
    monkeypatch.setattr(container, "centralWidget", lambda: viewer)
    monkeypatch.setitem(viewer.__dict__, "autorefresh_act", None)
    container.event(QEvent(QEvent.Type.WindowActivate))


REFRESHES = {
    "from the menu": (lambda viewer, monkeypatch: viewer.refreshStale(), True),
    "on activation": (_activate, False),
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("refresh", list(REFRESHES))
def test_a_refresh_keeps_the_stale_marks_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, refresh, held_as):
    """A refresh of an edited object of the open series, on a held copy
    shown or kept: it reads, saves and builds nothing, and the object keeps
    its stale mark. From the menu it says why; on activation, which comes
    with every return to the window, it says nothing. Once the section reads
    again, the same refresh builds the mesh and clears the mark."""
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, held_as)
    viewer, reads, errors = _scene(window, monkeypatch)
    _in_scene(window, viewer, MINE, OTHER)
    viewer.markStale([MINE])
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    take, notice = REFRESHES[refresh]

    _refused(window, viewer, lambda: take(viewer, monkeypatch), first, raised,
             held_notices, reads, errors, notes, asked, saves, notice=notice)
    assert [viewer.plt.objs[i].name for i in viewer.plt.objs.stale_ids] == [MINE]

    # and a later refresh still finds it
    _refused(window, viewer, lambda: take(viewer, monkeypatch), first, raised,
             held_notices, reads, errors, notes, asked, saves, notice=notice)

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()

    take(viewer, monkeypatch)

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads
    assert viewer.plt.objs.stale_ids == set()
    assert _names(viewer) == sorted([MINE, OTHER])


def test_a_refresh_of_a_gone_object_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """The control: a refresh whose only edited object is gone from the
    series reads no section, so on a held copy it takes the object out of
    the scene as before, with no notice."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown",
        prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    _in_scene(window, viewer, MINE, OTHER)
    viewer.markStale([MINE])
    held_notices.clear()
    reads.clear()

    viewer.refreshStale()

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert viewer.plt.objs.stale_ids == set()
    assert _names(viewer) == [OTHER]


# --------------------------------------------------------------------------- #
# Add to scene from a save file, and Load scene                               #
# --------------------------------------------------------------------------- #

def _scene_file(window, viewer, tmp_path, names, series_fp=None):
    """A scene file as File > Save scene... writes it, holding names as
    objects of the open series (or of the series at series_fp). The scene
    is left as it was. Returns its path."""
    made = _in_scene(window, viewer, *names)
    d = viewer.saveScene(return_dict=True)
    for obj in made:
        viewer.plt.removeSceneObj(obj)
    if series_fp is not None:
        fps = d["scene_objects"]["series_fps"]
        fps[series_fp] = fps.pop(window.series.jser_fp)
    path = tmp_path / f"scene-{len(list(tmp_path.glob('scene-*')))}.json"
    path.write_text(json.dumps(d))
    return str(path)


def _loading(viewer, monkeypatch):
    """What File > Load scene... sets after it builds, which the offscreen
    viewer lacks: the Orthographic and Display in scene checkboxes, and the
    camera reset."""
    import types

    for box in ("orthographic_act", "togglesc_act"):
        monkeypatch.setitem(viewer.__dict__, box,
                            types.SimpleNamespace(setChecked=lambda checked: None))
    monkeypatch.setattr(viewer.plt, "show", lambda *a, **k: None)


def _launches(monkeypatch):
    """The mesh worker's launches, recorded and not run, as (series or
    path, object names): each ends having built nothing. Building a mesh
    from another series is not what the controls check."""
    import types

    from PyReconstruct.modules.gui.popup import custom_plotter

    launched = []

    class Pool:
        def createWorker(self, fn, series, objs, ztraces, **kwargs):
            names = [d["name"] for d in objs]
            launched.append((series, names))
            source = series if not isinstance(series, str) else types.SimpleNamespace(
                jser_fp=series, close=lambda: None, ztraces={},
                data={"objects": dict.fromkeys(names)})
            self.done = lambda: self.place(([], source, []))
            result = types.SimpleNamespace(connect=lambda f: setattr(self, "place", f))
            return types.SimpleNamespace(signals=types.SimpleNamespace(result=result))

        def startAll(self, *a, **k):
            self.done()

    monkeypatch.setattr(custom_plotter, "ThreadPoolProgBar", Pool)
    return launched


LOADS = {
    "add from a save file": True,
    "load scene": False,
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_of_the_open_series_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load, held_as):
    """A scene file holding an object of the open series, added to the
    scene or loaded, on a held copy shown or kept, with a move undone in the
    scene: it says why before the scene or its history changes, so the
    scene keeps its object and Redo still brings the move back. Once the
    section reads again, the file builds its object from the section files."""
    add_only = LOADS[load]
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, held_as)
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _scene_file(window, viewer, tmp_path, [MINE])
    obj = _moved_and_undone(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, lambda: viewer.loadScene(path, add_only=add_only),
             first, raised, held_notices, reads, errors, notes, asked, saves)

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3
    assert list(viewer.plt.objs.values()) == [obj]

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads
    assert _names(viewer) == (sorted([MINE, OTHER]) if add_only else [MINE])


@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_of_another_series_loads_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load):
    """The control: a scene file holding only an object of another series
    reads nothing of the open series, so on a held copy it is not refused;
    it starts the mesh worker on that series as before (and, loaded, clears
    the scene first)."""
    add_only = LOADS[load]
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, "shown")
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    # the series the failed import came from, with IMPORTED on every section
    other = str(tmp_path / "other.jser")
    assert os.path.exists(other)
    path = _scene_file(window, viewer, tmp_path, [MINE], series_fp=other)
    with open(path) as f:
        d = json.load(f)
    d["scene_objects"]["series_fps"][other]["objects"][0]["name"] = IMPORTED
    with open(path, "w") as f:
        json.dump(d, f)
    _in_scene(window, viewer, OTHER)
    launched = _launches(monkeypatch)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert launched == [(other, [IMPORTED])]
    assert _names(viewer) == ([OTHER] if add_only else [])


@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_of_gone_objects_reads_nothing_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load):
    """The control: a scene file whose only object of the open series is
    gone from it reads no section, so on a held copy it is not refused; it
    says the object does not exist, as before."""
    add_only = LOADS[load]
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown",
        prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _scene_file(window, viewer, tmp_path, [MINE])
    _in_scene(window, viewer, OTHER)
    notes, asked = _scene_notices(monkeypatch)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == [] and asked == []
    assert notes == ["None of the requested objects exist in this series."]
    assert _names(viewer) == ([OTHER] if add_only else [])


# A scene file may list the open series' objects or z-traces by name alone,
# as VPlotter.addToScene takes them; each kind is read either way.
FORMS = {
    "object names": ({"objects": [MINE], "ztraces": []}, [MINE]),
    "z-trace names": ({"objects": [], "ztraces": [AXIS]}, [AXIS]),
    "dictionaries": (None, sorted([MINE, AXIS])),
}


def _named_scene_file(window, viewer, tmp_path, form):
    """A scene file of MINE and AXIS as File > Save scene... writes it, its
    lists then given in form. Returns its path and the names it loads."""
    path = _scene_file(window, viewer, tmp_path, [MINE, AXIS])
    lists, names = FORMS[form]
    if lists is not None:
        with open(path) as f:
            d = json.load(f)
        d["scene_objects"]["series_fps"][window.series.jser_fp].update(lists)
        with open(path, "w") as f:
            json.dump(d, f)
    return path, names


@pytest.mark.parametrize("form", list(FORMS))
@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_of_names_loads_on_a_section_that_reads(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load, form):
    """A scene file listing the open series' objects or z-traces by name, or
    as dictionaries, added to the scene or loaded with every section
    readable: it builds the objects from the files of the sections they are
    on, and the z-traces, whose points the series file has, from no section."""
    add_only = LOADS[load]
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    _sources(window, [])
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path, names = _named_scene_file(window, viewer, tmp_path, form)
    _in_scene(window, viewer, OTHER)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert held_notices == [] and errors == []
    # MINE is on the first section alone
    assert sorted(set(reads)) == ([first] if MINE in names else [])
    assert _names(viewer) == sorted(names + [OTHER] if add_only else names)


# z-traces alone read no section and load: test_held_section_3d_window.py
@pytest.mark.parametrize("form", ["object names", "dictionaries"])
@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_of_names_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load, form):
    """The same scene files on a held copy: each says why before it saves,
    clears the scene, takes a scene step or starts the mesh worker, so Redo
    still brings back a move undone in the scene."""
    add_only = LOADS[load]
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown",
        prepare=lambda w: _sources(w, []))
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path, _ = _named_scene_file(window, viewer, tmp_path, form)
    obj = _moved_and_undone(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    launched = _launches(monkeypatch)

    _refused(window, viewer, lambda: viewer.loadScene(path, add_only=add_only),
             first, raised, held_notices, reads, errors, notes, asked, saves)
    assert launched == []

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3
    assert list(viewer.plt.objs.values()) == [obj]


# A scene file may give the open series' group null for one list beside an
# empty other list; VPlotter.addToScene skips such a group, as it skips two
# empty lists, and goes on to the other series' groups.
EMPTY_GROUPS = {
    "two empty lists": {"objects": [], "ztraces": []},
    "null objects": {"objects": None, "ztraces": []},
    "null z-traces": {"objects": [], "ztraces": None},
}


def _with_empty_group(window, viewer, tmp_path, group):
    """A scene file of IMPORTED in another series, beside the open series'
    group given as group. Returns its path and the other series' path."""
    other = str(tmp_path / "other.jser")
    if not os.path.exists(other):  # the held copy's import made it
        shutil.copyfile(window.series.jser_fp, other)
    path = _scene_file(window, viewer, tmp_path, [MINE], series_fp=other)
    with open(path) as f:
        d = json.load(f)
    fps = d["scene_objects"]["series_fps"]
    fps[other]["objects"][0]["name"] = IMPORTED
    fps[window.series.jser_fp] = group
    with open(path, "w") as f:
        json.dump(d, f)
    return path, other


@pytest.mark.parametrize("held", [False, True], ids=["readable", "held"])
@pytest.mark.parametrize("group", list(EMPTY_GROUPS))
@pytest.mark.parametrize("load", list(LOADS))
def test_an_empty_group_of_the_open_series_is_skipped(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load, group, held):
    """A scene file whose group for the open series asks for nothing (two
    empty lists, or null beside an empty list) and which holds an object of
    another series, added or loaded with every section readable or on a held
    copy: it reads nothing of the open series and starts the mesh worker on
    the other series, as before, with no notice and no error."""
    add_only = LOADS[load]
    if held:
        raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, "shown")
    else:
        raised = []
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path, other = _with_empty_group(window, viewer, tmp_path, EMPTY_GROUPS[group])
    _in_scene(window, viewer, OTHER)
    launched = _launches(monkeypatch)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert launched == [(other, [IMPORTED])]
    assert _names(viewer) == ([OTHER] if add_only else [])


@pytest.mark.parametrize("load", list(LOADS))
def test_a_scene_file_is_not_looked_into_on_a_section_that_reads(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, load):
    """With every section readable, loading a scene file never asks whether
    it reads the open series, so no shape of file can stop it there: it
    loads as before."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    def asked(*a, **k):
        raise AssertionError("the scene file was checked on a readable series")

    add_only = LOADS[load]
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    _sources(window, [])
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _scene_file(window, viewer, tmp_path, [MINE])
    _in_scene(window, viewer, OTHER)
    # VPlotter.addToScene still standardizes its lists with sceneEntries
    monkeypatch.setattr(custom_plotter, "buildsFromSeries", asked)
    held_notices.clear()
    reads.clear()

    viewer.loadScene(path, add_only=add_only)

    assert held_notices == [] and errors == []
    assert reads
    assert _names(viewer) == (sorted([MINE, OTHER]) if add_only else [MINE])
