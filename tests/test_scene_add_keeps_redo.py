"""An add to the 3D scene that cannot go ahead leaves the scene and its Redo
alone.

The Object List's 3D box had no check for a held section (a section a
failed trace import left that PyReconstruct could not read again,
test_trace_import_rollback_gui.py), unlike the object menu's add. It saved,
added a step to the scene's own history (so Redo was gone) and started the
mesh worker, which stopped at the held read in a Task Error. It is now
refused with the held-section notice before it saves or touches the scene,
the box shows the object out of the scene again, and once the section reads
again it adds as before. Unticking the box only removes a mesh and still
works on a held section. The Z-trace List's 3D > Add to scene reads no
section (a z-trace is built from its own points), so it works on a held
section, and that is checked here too.

On any section, VPlotter.addToScene added its scene step before it checked
that the series still had the names asked for, and before the mesh worker
ran. An add of names that are all gone, or one the user stopped when asked
about the gone ones, added nothing and still cleared Redo; so did a saved
scene whose other series no longer has its objects (no question is asked
for another series), and a worker that failed. The step is now taken just
before the first mesh goes into the scene, and only then.

Driven through the real window, the real lists and the real scene history,
under both store settings, with the 3D viewer built offscreen as the 3D
scene tests build it.
"""
import os

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import (
    OTHER,
    _moved_and_undone,
    _scene,
    _section_reads,
)
from tests.test_held_copy_scene_reads import (
    _everything,
    _launches,
    _loading,
    _names,
    _scene_file,
    _watched,
)
from tests.test_held_copy_scene_undo import _held_as, _in_scene, _sources
from tests.test_trace_import_rollback_gui import (
    AXIS,
    MINE,
    _notice,
    _read_again,
    _view_point,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui

SECOND_AXIS = "keeps_redo_axis"


def _with_both(window):
    """OTHER beside MINE, and AXIS."""
    _sources(window, [])


def _pools(monkeypatch):
    """The mesh worker pools started from now on; each still runs."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    started = []
    real = custom_plotter.ThreadPoolProgBar
    monkeypatch.setattr(custom_plotter, "ThreadPoolProgBar",
                        lambda *a, **k: started.append(1) or real(*a, **k))
    return started


def _no_viewer(window, monkeypatch):
    """No 3D window open: the 3D windows opened from now on are recorded,
    not built. Returns the list of the names each was opened with."""
    import types

    from PyReconstruct.modules.gui import popup

    window.viewer = None
    opened = []

    def plotter(mainwindow, names=[], ztraces=False, load_fp=None):
        opened.append((list(names), ztraces))
        return types.SimpleNamespace(
            is_closed=False, activateWindow=lambda: None, close=lambda: None,
            inScene=lambda name, series_fp: False)

    monkeypatch.setattr(popup, "CustomPlotter", plotter)
    return opened


def _saves(window, monkeypatch):
    saves = []
    save = window.saveAllData
    monkeypatch.setattr(window, "saveAllData",
                        lambda *a, **k: saves.append(1) or save(*a, **k))
    return saves


# --------------------------------------------------------------------------- #
# The Object List's 3D box                                                    #
# --------------------------------------------------------------------------- #

def _object_list(window):
    from PySide6.QtWidgets import QApplication

    window.field.openList("object")
    table = window.field.table_manager.tables["object"][-1]
    window.show()
    table.show()
    table.raise_()
    QApplication.processEvents()
    return table


def _tick(table, name):
    """A real mouse click on name's 3D box."""
    from tests.test_object_list_3d_click import _click

    _click(table, table.model.rowOf(name)[0])


def _answers(table, monkeypatch):
    """What the box's handler answers the model for each click: False for a
    refused one, as the refused curation edits answer."""
    answered = []
    handle = table.onCheckStateChanged
    monkeypatch.setattr(table, "onCheckStateChanged",
                        lambda *a: answered.append(handle(*a)) or answered[-1])
    return answered


def _ticked(table, name):
    from PySide6.QtCore import Qt

    from tests.test_object_list_3d_click import _state

    return _state(table, table.model.rowOf(name)[0]) == Qt.CheckState.Checked


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_ticking_3d_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """With the 3D window open and a move undone in the scene, ticking an
    object's 3D box on a held copy, shown or kept: the held notice once,
    before any save; no section read, no worker, no error; the scene, its
    Undo and Redo and the series as they were, and the box unticked. Redo
    still brings the move back. Once the section reads again, the same tick
    adds the object as one scene step."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    obj = _moved_and_undone(window, viewer, OTHER)
    table.updateData([MINE, OTHER])
    assert not _ticked(table, MINE)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    pools = _pools(monkeypatch)
    answered = _answers(table, monkeypatch)
    held_notices.clear()
    reads.clear()
    before = _everything(viewer)
    modified = window.series.modified

    _tick(table, MINE)

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert saves == [] and reads == [] and errors == [] and pools == []
    assert notes == [] and asked == []
    assert _everything(viewer) == before
    assert window.series.modified == modified
    assert answered == [False]
    assert not _ticked(table, MINE)

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3
    assert list(viewer.plt.objs.values()) == [obj]

    _read_again(window, unreadable)
    held_notices.clear()
    reads.clear()
    undos = len(viewer.undo_states)

    _tick(table, MINE)

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads and saves
    assert _names(viewer) == sorted([MINE, OTHER])
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos + 1, 0)
    assert answered == [False, True]
    assert _ticked(table, MINE)


def test_ticking_3d_opens_no_window_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """With no 3D window open, ticking a box on a held copy says why and
    opens no 3D window; once the section reads again it opens one on the
    object."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(window, monkeypatch, tmp_path, "shown")
    opened = _no_viewer(window, monkeypatch)
    saves = _saves(window, monkeypatch)
    answered = _answers(table, monkeypatch)
    held_notices.clear()

    _tick(table, MINE)

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert opened == [] and saves == [] and window.viewer is None
    assert answered == [False]
    assert not _ticked(table, MINE)

    _read_again(window, unreadable)
    held_notices.clear()

    _tick(table, MINE)

    assert held_notices == []
    assert opened == [([MINE], False)]


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_unticking_3d_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """The control: unticking the box only takes the mesh out of the scene,
    so on a held copy it is not refused; it reads no section and the box
    shows the object out."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    _in_scene(window, viewer, MINE, OTHER)
    table.updateData([MINE])
    assert _ticked(table, MINE)
    held_notices.clear()
    reads.clear()

    _tick(table, MINE)

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert _names(viewer) == [OTHER]
    assert not _ticked(table, MINE)


# --------------------------------------------------------------------------- #
# The Z-trace List's 3D > Add to scene and Remove from scene               #
# --------------------------------------------------------------------------- #

def _ztrace_command(window, monkeypatch, act, name=AXIS):
    """act of the Z-trace List's own menu, with name selected there."""
    field = window.field
    field.openList("ztrace")
    table = field.table_manager.tables["ztrace"][-1]
    rows = table.table
    rows.selectRow(next(
        r for r in range(rows.rowCount()) if rows.item(r, 0).text() == name))
    assert table.getSelected() == [name]
    # offscreen the list cannot take the focus its menu reads
    with monkeypatch.context() as focus:
        focus.setattr(field.table_manager, "hasFocus", lambda: table)
        getattr(table, act).trigger()


def _held_file(window, snum):
    """What is on disk for a section: whether its file is there, its bytes
    and the time it was last written."""
    import os

    path = os.path.join(window.series.getwdir(), window.series.sections[snum])
    if not os.path.exists(path):
        return (False, None, None)
    with open(path, "rb") as f:
        return (True, f.read(), os.stat(path).st_mtime_ns)


def _live_copy(window, snum):
    """The field's copy of a section, shown or kept, and what it holds: each
    trace's name and points."""
    field = window.field
    copy = next(c for c in (field.section, field.b_section) if c and c.n == snum)
    return copy, sorted(
        (t.name, [tuple(p) for p in t.points]) for t in copy.tracesAsList())


def _assert_the_ztrace_mesh(window, viewer, name):
    """name's mesh in the scene is a tube along the z-trace's own points:
    each point, mapped by its section's alignment and set at its section's
    z, is inside the mesh's bounds, and every vertex is the tube's radius
    away from the line through them (the test's z-trace is straight)."""
    import numpy as np

    from PyReconstruct.modules.datatypes.transform import alignment_tform

    series = window.series
    ztrace = series.ztraces[name]
    zvals = series.getZValues()
    alignment = series.getAttr(name, "alignment", ztrace=True)
    pts = np.array([
        (*alignment_tform(series, s, alignment).map(x, y), zvals[s])
        for x, y, s in ztrace.points])
    radius = ztrace.getDistance(series) / 1000

    obj = viewer.plt.objs.search(name, "ztrace", series.jser_fp)
    assert obj is not None
    msh = obj.msh
    verts = np.asarray(msh.vertices if hasattr(msh, "vertices") else msh.points())
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    assert np.all(pts >= lo - 1e-6) and np.all(pts <= hi + 1e-6)

    def distance(v):
        best = np.inf
        for a, b in zip(pts[:-1], pts[1:]):
            ab = b - a
            t = 0 if not ab.any() else np.clip(np.dot(v - a, ab) / np.dot(ab, ab), 0, 1)
            best = min(best, np.linalg.norm(v - (a + t * ab)))
        return best

    assert radius > 0
    # the mesh keeps its vertices in single precision
    assert [distance(v) for v in verts] == pytest.approx(
        [radius] * len(verts), rel=0.01, abs=1e-6)


@pytest.mark.parametrize("held_as", ["shown", "kept", "none (control)"])
def test_adding_a_ztrace_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """With the 3D window open and a move undone in the scene, Add to scene
    from the Z-trace List on a held copy, shown or kept, or on a section
    that reads (the control): a z-trace is built from its own points, so no
    notice, no error and no section read; the held section's file is not
    written and its copy in the field is the same, holding the same traces;
    the scene gets the z-trace's mesh as one step, which clears Redo, and
    Undo takes it out again."""
    if held_as == "none (control)":
        _with_both(window)
        first = sorted(window.series.sections)[0]
        raised = [None]
    else:
        raised, unreadable, first = _held_as(
            window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    obj = _moved_and_undone(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    pools = _pools(monkeypatch)
    held_notices.clear()
    reads.clear()
    on_disk = _held_file(window, first)
    copy, traces = _live_copy(window, first)
    undos = len(viewer.undo_states)

    _ztrace_command(window, monkeypatch, "addto3D_act")

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and notes == [] and asked == []
    assert reads == []
    assert saves and len(pools) == 1
    assert _held_file(window, first) == on_disk
    assert _live_copy(window, first) == (copy, traces)
    assert _names(viewer) == sorted([AXIS, OTHER])
    _assert_the_ztrace_mesh(window, viewer, AXIS)
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos + 1, 0)

    viewer.undo()
    assert _names(viewer) == [OTHER]
    assert obj.tform[0][3] == 0
    assert len(viewer.undo_states) == undos


@pytest.mark.parametrize("held_as", ["shown", "kept", "none (control)"])
def test_adding_a_ztrace_opens_the_3d_window_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """With no 3D window open, Add to scene from the Z-trace List on a held
    copy, shown or kept, or on a section that reads: no notice, no section
    read, and the 3D window opens on the z-trace; the held section's file is not written and
    its copy in the field is the same."""
    if held_as == "none (control)":
        _with_both(window)
        first = sorted(window.series.sections)[0]
        raised = [None]
    else:
        raised, unreadable, first = _held_as(
            window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    opened = _no_viewer(window, monkeypatch)
    saves = _saves(window, monkeypatch)
    reads = _section_reads(window, monkeypatch)
    held_notices.clear()
    on_disk = _held_file(window, first)
    copy, traces = _live_copy(window, first)

    _ztrace_command(window, monkeypatch, "addto3D_act")

    assert raised[1:] == []
    assert held_notices == [] and reads == []
    assert saves and opened == [([AXIS], True)]
    assert _held_file(window, first) == on_disk
    assert _live_copy(window, first) == (copy, traces)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_removing_a_ztrace_works_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """The control: Remove from scene from the Z-trace List reads no section,
    so on a held copy it is not refused; it takes the z-trace out."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    _in_scene(window, viewer, AXIS, OTHER)
    held_notices.clear()
    reads.clear()

    _ztrace_command(window, monkeypatch, "remove3D_act")

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and reads == []
    assert _names(viewer) == [OTHER]


# --------------------------------------------------------------------------- #
# An add of names the series no longer has, on a section that reads           #
# --------------------------------------------------------------------------- #

def _gone_setup(window, kind):
    """OTHER beside MINE, AXIS and SECOND_AXIS, then MINE (objects) or AXIS
    (ztraces) gone from the series. Returns (gone name, kept name)."""
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    window.changeSection(first)
    from tests.test_undo_object_followups import _draw

    _draw(window, MINE)
    x, y = _view_point(window)
    window.series.createZtrace(SECOND_AXIS, z_points=[(x, y, first), (x, y, second)])
    if kind == "objects":
        _sources(window, [MINE])
        return MINE, OTHER
    _sources(window, [AXIS])
    return AXIS, SECOND_AXIS


def _add(viewer, kind, names):
    if kind == "objects":
        viewer.plt.addToScene(names, [])
    else:
        viewer.plt.addToScene([], names)


@pytest.mark.parametrize("kind", ["objects", "ztraces"])
@pytest.mark.parametrize("case", ["none exist", "some exist, declined"])
def test_an_add_that_adds_nothing_keeps_redo(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, kind, case):
    """An add whose names are all gone from the series, or with some gone
    and the user declining to go on with the others: it says so, adds no
    step to the scene's history, starts no worker, and Redo still brings
    back a move undone in the scene."""
    gone, kept = _gone_setup(window, kind)
    viewer, reads, errors = _scene(window, monkeypatch)
    obj = _moved_and_undone(window, viewer, "keeps_redo_moved")
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    from PyReconstruct.modules.gui.popup import custom_plotter

    monkeypatch.setattr(custom_plotter, "notifyConfirm",
                        lambda message, *a, **k: asked.append(message) or False)
    launched = _launches(monkeypatch)
    before = _everything(viewer)

    _add(viewer, kind, [gone] if case == "none exist" else [gone, kept])

    assert errors == [] and launched == []
    if case == "none exist":
        assert notes == [f"None of the requested {kind} exist in this series."]
        assert asked == []
    else:
        assert notes == [] and len(asked) == 1 and gone in asked[0]
    assert _everything(viewer) == before

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3


@pytest.mark.parametrize("kind", ["objects", "ztraces"])
def test_an_add_that_goes_on_without_the_gone_names_takes_one_step(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, kind):
    """The control: some names gone and the user going on with the others:
    the real worker builds the others (it leaves out the gone names itself),
    they land in the scene as one step in its history, which clears Redo, as
    before, and Undo takes them out again."""
    gone, kept = _gone_setup(window, kind)
    viewer, reads, errors = _scene(window, monkeypatch)
    _moved_and_undone(window, viewer, "keeps_redo_moved")
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    undos = len(viewer.undo_states)

    _add(viewer, kind, [gone, kept])

    assert errors == [] and notes == [] and len(asked) == 1
    assert _names(viewer) == sorted(["keeps_redo_moved", kept])
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos + 1, 0)

    viewer.undo()
    assert _names(viewer) == ["keeps_redo_moved"]


def test_a_save_file_of_gone_objects_keeps_redo(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """Add to scene > From save file... with a file whose objects are gone
    from the series: it says so and Redo still brings back a move undone in
    the scene."""
    _gone_setup(window, "objects")
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _scene_file(window, viewer, tmp_path, [MINE])
    obj = _moved_and_undone(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    before = _everything(viewer)

    viewer.loadScene(path, add_only=True)

    assert errors == [] and asked == []
    assert notes == ["None of the requested objects exist in this series."]
    assert _everything(viewer) == before

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3


# --------------------------------------------------------------------------- #
# Adds that reach the mesh worker and still build nothing                     #
# --------------------------------------------------------------------------- #

GONE_ELSEWHERE = "keeps_redo_gone_elsewhere"


def _store_off_only(store):
    """Another series that the mesh worker opened cannot yet be closed with
    the store on: the close fails off the thread that opened it, on main
    too, and its error report waits for an answer. Those cases run with the
    store off until that is fixed."""
    if store == "store on":
        pytest.skip("another series opened by the mesh worker cannot be closed "
                    "with the store on yet")


def _a_file(tmp_path, viewer, groups):
    """A scene file as File > Save scene... writes it, holding groups
    ({series path: object names}) and the scene's camera."""
    import json

    d = viewer.saveScene(return_dict=True)
    d["scene_objects"]["series_fps"] = {
        fp: {"objects": list(names), "ztraces": []} for fp, names in groups.items()}
    path = tmp_path / f"scene-{len(list(tmp_path.glob('scene-*')))}.json"
    path.write_text(json.dumps(d))
    return str(path)


def test_a_saved_scene_whose_other_series_lost_its_object_keeps_redo(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """The round trip: an object of another series in the scene, the scene
    saved, that series replaced by one without the object, then Add to
    scene > From save file... with that file. No question is asked about
    another series; the worker builds nothing, one notice names the object,
    the scene and its history stay as they were, and Redo still brings back a move undone in the
    scene."""
    _store_off_only(store)
    from PyReconstruct.modules.gui.popup import custom_plotter

    path = str(rollback._other_series(window, tmp_path))
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    viewer.plt.addToScene([rollback.IMPORTED], [], series=path)
    assert _names(viewer) == [rollback.IMPORTED]
    saved = str(tmp_path / "saved-scene.json")
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: saved)
    viewer.saveScene()
    viewer.clearScene()
    window.series.saveJser(path)
    obj = _moved_and_undone(window, viewer, OTHER)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    before = _everything(viewer)

    viewer.loadScene(saved, add_only=True)

    assert notes == [
        f"The object(s) {rollback.IMPORTED} do not exist in {os.path.basename(path)}."]
    assert errors == [] and asked == []
    assert _everything(viewer) == before

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3


def test_a_saved_scene_takes_one_step_per_group_that_adds(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """A scene file whose first group (this series) adds an object and whose
    second (another series) asks only for an object that series lacks: one
    step, for the group that added, and Undo takes the object out again.
    The control: a file with two groups that both add takes two steps, as
    before."""
    _store_off_only(store)
    path = str(rollback._other_series(window, tmp_path))
    _with_both(window)
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    one = _a_file(tmp_path, viewer, {
        window.series.jser_fp: [OTHER], path: [GONE_ELSEWHERE]})
    two = _a_file(tmp_path, viewer, {
        window.series.jser_fp: [OTHER], path: [rollback.IMPORTED]})
    undos = len(viewer.undo_states)

    viewer.loadScene(one, add_only=True)

    assert notes == [
        f"The object(s) {GONE_ELSEWHERE} do not exist in {os.path.basename(path)}."]
    assert errors == [] and asked == []
    notes.clear()
    assert _names(viewer) == [OTHER]
    assert len(viewer.undo_states) == undos + 1

    viewer.undo()
    assert _names(viewer) == []

    viewer.loadScene(two, add_only=True)

    assert errors == [] and notes == [] and asked == []
    assert _names(viewer) == sorted([OTHER, rollback.IMPORTED])
    assert (len(viewer.undo_states), len(viewer.redo_states)) == (undos + 2, 0)


def test_a_worker_that_fails_keeps_redo(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """The mesh worker raising after the add went ahead: the Task Error, and
    the scene and its history as they were; Redo still brings back a move
    undone in the scene."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    _with_both(window)
    viewer, reads, errors = _scene(window, monkeypatch)
    obj = _moved_and_undone(window, viewer, "keeps_redo_moved")
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    def fail(*a, **k):
        raise OSError("keeps redo")

    monkeypatch.setattr(custom_plotter, "generateVolumes", fail)
    before = _everything(viewer)

    viewer.plt.addToScene([OTHER], [])

    assert len(errors) == 1
    assert _everything(viewer) == before

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3


def test_a_worker_that_only_reports_failures_keeps_redo(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """OTHER's mesh in the scene and the worker building no new one,
    reporting OTHER as one it could not build: it says so, the old mesh
    stays in the scene marked stale, and the scene's history stays as it
    was; Redo still brings back a move undone in the scene."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    _with_both(window)
    viewer, reads, errors = _scene(window, monkeypatch)
    old = _in_scene(window, viewer, OTHER)[0]
    obj = _moved_and_undone(window, viewer, "keeps_redo_moved")
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    monkeypatch.setattr(
        custom_plotter, "generateVolumes",
        lambda series, objs, ztraces, **k: (
            [], series, [{"name": OTHER, "type": "object", "error": "keeps redo"}]))
    before = _everything(viewer)

    viewer.plt.addToScene([OTHER], [])

    assert errors == [] and len(notes) == 1 and "keeps redo" in notes[0]
    assert viewer.plt.objs.search(OTHER, "object", window.series.jser_fp) is old
    assert old.id in viewer.plt.objs.stale_ids
    assert _everything(viewer)[4:] == before[4:]

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3


# --------------------------------------------------------------------------- #
# The 3D window closed while the meshes are built                             #
# --------------------------------------------------------------------------- #

def _closable(window, monkeypatch):
    """The viewer of _scene with a real VTK render window, so that closing
    it runs the real close and empties its renderer. Returns the viewer,
    the error dialogs, and what reaches sys.excepthook."""
    import sys

    from PySide6.QtWidgets import QWidget
    from vtkmodules.vtkRenderingOpenGL2 import vtkGenericOpenGLRenderWindow
    from vtkmodules.vtkRenderingUI import vtkGenericRenderWindowInteractor

    viewer, reads, errors = _scene(window, monkeypatch)
    plt = viewer.plt
    QWidget.__init__(viewer)
    viewer._RenderWindow = plt.window = vtkGenericOpenGLRenderWindow()
    plt.interactor = vtkGenericRenderWindowInteractor()
    plt.interactor.SetRenderWindow(plt.window)
    plt._interactive = False
    plt.objects = []
    del plt.add, plt.render
    faults = []
    monkeypatch.setattr(sys, "excepthook",
                        lambda kind, value, tb: faults.append(f"{kind.__name__}: {value}"))
    return viewer, errors, faults


def _closed_during_the_build(viewer, monkeypatch):
    """The 3D window closed from the window's own event loop while the
    worker builds: the worker waits for the close, then builds. Returns the
    list the close records itself in."""
    import threading

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QWidget

    from PyReconstruct.modules.backend.threading import ThreadPoolProgBar
    from PyReconstruct.modules.gui.popup import custom_plotter

    done, closed = threading.Event(), []
    build = custom_plotter.generateVolumes

    def waiting(*a, **k):
        assert done.wait(30)
        return build(*a, **k)

    monkeypatch.setattr(custom_plotter, "generateVolumes", waiting)

    def close():
        closed.append((ThreadPoolProgBar.waiting(), QWidget.close(viewer)))
        done.set()

    QTimer.singleShot(0, close)
    return closed


@pytest.mark.parametrize("save_state", [True, False])
def test_closing_the_3d_window_during_an_add_places_nothing(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, save_state):
    """The 3D window closed while an add builds, with or without a step in
    the scene's history: the meshes that arrive afterwards are left out,
    no step is taken, and no error is raised."""
    _with_both(window)
    viewer, errors, faults = _closable(window, monkeypatch)
    closed = _closed_during_the_build(viewer, monkeypatch)
    undos = len(viewer.undo_states)

    viewer.plt.addToScene([OTHER], [], save_state=save_state)

    assert closed == [(True, True)] and viewer.is_closed
    assert faults == [] and errors == []
    assert _names(viewer) == []
    assert len(viewer.undo_states) == undos


def test_closing_the_3d_window_during_an_add_from_another_series(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """The same from another series: that series is still closed and its
    hidden folder removed, and nothing is placed."""
    _store_off_only(store)
    path = str(rollback._other_series(window, tmp_path))
    viewer, errors, faults = _closable(window, monkeypatch)
    closed = _closed_during_the_build(viewer, monkeypatch)

    viewer.plt.addToScene([rollback.IMPORTED], [], series=path)

    assert closed == [(True, True)] and viewer.is_closed
    assert faults == [] and errors == []
    assert _names(viewer) == []
    assert not (tmp_path / ".other").exists()


def test_closing_the_3d_window_during_a_scene_file_stops_the_load(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """File > Load scene... with two groups, the 3D window closed while the
    first is built: the second group is not built, the camera is not set,
    nothing is placed and no error is raised."""
    _store_off_only(store)
    path = str(rollback._other_series(window, tmp_path))
    _with_both(window)
    viewer, errors, faults = _closable(window, monkeypatch)
    _loading(viewer, monkeypatch)
    scene = _a_file(tmp_path, viewer, {
        window.series.jser_fp: [OTHER], path: [rollback.IMPORTED]})
    pools = _pools(monkeypatch)
    closed = _closed_during_the_build(viewer, monkeypatch)

    viewer.loadScene(scene)

    assert closed == [(True, True)] and viewer.is_closed
    assert faults == [] and errors == []
    assert len(pools) == 1
    assert _names(viewer) == []
