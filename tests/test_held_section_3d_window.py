"""The 3D window while a section is held, and closed during its first build.

A section PyReconstruct could not read again after a failed trace import is
held (test_trace_import_rollback_gui.py). A 3D build reads only the sections
that can hold its objects, and none for a z-trace, so an add is refused only
when a held section is one of those. Every way into the scene asks the same
question: the object menu, the Object List's menu and 3D box, a scene file,
the scene's Undo and Redo, Reload selected and both refreshes.

A refused scene file opened from Series > 3D > Load 3D scene... left an empty 3D
window behind, and closing PyReconstruct while the first scene was built
raised an error, as the 3D window was then shown after it had closed. Those
tests build the real 3D window; only its drawing is off.

Driven through the real main window, under both store settings.
"""
from pathlib import Path

import pytest

from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import (  # noqa: F401  (fixture)
    answers,
)
from tests.test_held_copy_object_commands import (
    OTHER,
    _choose,
    _moved_and_undone,
    _scene,
    _section_reads,
    _undo_stacks,
)
from tests.test_held_copy_scene_reads import (
    REFRESHES,
    _everything,
    _loading,
    _names,
    _refused,
    _scene_file,
    _watched,
)
from tests.test_held_copy_scene_undo import _held_as, _in_scene, _sources
from tests.test_scene_add_keeps_redo import (
    _answers,
    _held_file,
    _live_copy,
    _object_list,
    _tick,
    _ticked,
    _with_both,
    _ztrace_command,
)
from tests.test_trace_import_rollback_gui import (
    AXIS,
    MINE,
    _notice,
    _read_again,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui


# --------------------------------------------------------------------------- #
# The real 3D window                                                          #
# --------------------------------------------------------------------------- #

@pytest.fixture
def real_3d(monkeypatch, qapp):
    """The real 3D window, with a VTK window that never draws. Returns what
    reaches the exception hook; closes the 3D windows left open."""
    import sys

    from vtkmodules.vtkRenderingOpenGL2 import vtkGenericOpenGLRenderWindow

    from PyReconstruct.modules.gui.popup import custom_plotter as cp

    init = cp.QVTKRenderWindowInteractor.__init__

    def headless(self, parent):
        rw = vtkGenericOpenGLRenderWindow()
        rw.SetReadyForRendering(False)
        init(self, parent, rw=rw)

    monkeypatch.setattr(cp.QVTKRenderWindowInteractor, "__init__", headless)
    faults = []
    monkeypatch.setattr(sys, "excepthook",
                        lambda kind, value, tb: faults.append(f"{kind.__name__}: {value}"))
    yield faults
    for shown in _3d_windows():
        shown.close()


def _3d_windows():
    """The 3D windows on screen."""
    from PySide6.QtWidgets import QApplication

    from PyReconstruct.modules.gui.popup.custom_plotter import Container

    return [w for w in QApplication.topLevelWidgets()
            if isinstance(w, Container) and w.isVisible()]


def _errors(monkeypatch):
    """The error dialogs shown from now on."""
    from PySide6.QtWidgets import QMessageBox

    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text, *a, **k:
                        errors.append((title, text.splitlines()[-1])))
    return errors


def _saved_scene(window, tmp_path, objects=(), ztraces=(), by_name=False, others=None):
    """A scene file of the open series, as Save scene... writes it, or with
    names alone (by_name), after the groups of the other series in others."""
    import json

    path = tmp_path / f"window-scene-{len(list(tmp_path.glob('window-scene-*')))}.json"
    path.write_text(json.dumps({
        "scene_objects": {
            "series_fps": {**(others or {}), window.series.jser_fp: {
                "objects": [n if by_name else {"name": n} for n in objects],
                "ztraces": [n if by_name else {"name": n} for n in ztraces]}},
            "scale_cubes": [],
        },
        "camera": {
            "position": [0, 0, 10], "focal_point": [0, 0, 0],
            "view_up": [0, 1, 0], "distance": 10,
            "parallel_projection": True, "parallel_scale": 5,
        },
    }))
    return str(path)


def _load_3d_scene(window, monkeypatch, path):
    """Series > 3D > Load 3D scene... with path chosen."""
    from PyReconstruct.modules.gui.main import main_window

    monkeypatch.setattr(main_window.FileDialog, "get", lambda *a, **k: path)
    window.load3Dscene_act.trigger()


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_loading_a_scene_file_opens_no_window_on_a_held_section(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d, held_as):
    """Load 3D scene... with no 3D window open and an object of the file on
    the held section: the notice once, and no 3D window. Asked again it is
    the same, and once the section reads the file opens in a 3D window."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)
    path = _saved_scene(window, tmp_path, [MINE, OTHER])
    held_notices.clear()
    modified = window.series.modified

    for times in (1, 2):
        _load_3d_scene(window, monkeypatch, path)

        assert held_notices == [_notice(first)] * times
        assert _3d_windows() == []
        assert not window.viewer or window.viewer.is_closed

    assert raised[1:] == [] and real_3d == [] and errors == [] and reads == []
    assert window.series.modified == modified

    _read_again(window, unreadable)
    held_notices.clear()

    _load_3d_scene(window, monkeypatch, path)

    assert held_notices == [] and real_3d == [] and errors == []
    assert len(_3d_windows()) == 1
    assert _names(window.viewer) == sorted([MINE, OTHER])


def test_a_scene_file_of_other_sections_opens_a_window(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d):
    """Load 3D scene... with a file whose object and z-trace need no held
    section: no notice, and the 3D window opens on them."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)
    path = _saved_scene(window, tmp_path, [OTHER], [AXIS])
    held_notices.clear()

    _load_3d_scene(window, monkeypatch, path)

    assert raised[1:] == [] and real_3d == []
    assert held_notices == [] and errors == [] and first not in reads
    assert len(_3d_windows()) == 1
    assert _names(window.viewer) == sorted([OTHER, AXIS])


def _open_first(how, window, monkeypatch, tmp_path):
    """Set up a way to open the first 3D window; returns the act. An error
    in the 3D box's handler ends in Qt, which drops it, so its answer is
    checked there."""
    if how == "scene file":
        path = _saved_scene(window, tmp_path, [MINE])
        return lambda: _load_3d_scene(window, monkeypatch, path)
    if how == "object menu":
        return lambda: _choose(window, "field", MINE, "addobjto3D_act")
    if how == "3D box":
        table = _object_list(window)
        answered = _answers(table, monkeypatch)

        def tick():
            _tick(table, MINE)
            assert answered == [True]
        return tick
    return lambda: _ztrace_command(window, monkeypatch, "addto3D_act")


@pytest.mark.parametrize("closes", ["PyReconstruct", "the 3D window"])
@pytest.mark.parametrize("how", ["scene file", "object menu", "3D box", "z-trace list"])
def test_closing_during_the_first_build_leaves_no_window_and_no_error(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d, how, closes):
    """PyReconstruct, or the 3D window alone, closed while the first scene
    is built: no error, no 3D window and nothing in the scene."""
    import threading

    from PySide6.QtCore import QTimer

    from PyReconstruct.modules.backend.threading import ThreadPoolProgBar
    from PyReconstruct.modules.gui.popup import custom_plotter

    window.changeSection(sorted(window.series.sections)[0])
    rollback._draw(window, MINE)
    _with_both(window)
    errors = _errors(monkeypatch)
    act = _open_first(how, window, monkeypatch, tmp_path)
    window.save_act.trigger()
    assert not window.series.modified

    done, closed = threading.Event(), []
    build = custom_plotter.generateVolumes

    def close():
        try:
            what = window if closes == "PyReconstruct" else window.viewer.container
            closed.append((ThreadPoolProgBar.waiting(), what.close()))
        finally:
            done.set()

    # built first and closed before the result is handed over: the close
    # removes the section files
    def building(*a, **k):
        result = build(*a, **k)
        QTimer.singleShot(0, window, close)
        assert done.wait(30)
        return result

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)

    act()

    assert closed == [(True, True)]
    assert real_3d == [] and errors == []
    assert _3d_windows() == []
    assert window.viewer.is_closed
    assert _names(window.viewer) == []


# --------------------------------------------------------------------------- #
# Objects off the held section, and z-traces                                  #
# --------------------------------------------------------------------------- #

def _from_a_file(add_only):
    def setup(window, viewer, monkeypatch, tmp_path, table):
        _loading(viewer, monkeypatch)
        path = _scene_file(window, viewer, tmp_path, [OTHER])
        return lambda: viewer.loadScene(path, add_only=add_only)
    return setup


def _axis_by_name(add_only):
    """A scene file listing a z-trace by its name alone."""
    def setup(window, viewer, monkeypatch, tmp_path, table):
        _loading(viewer, monkeypatch)
        path = _saved_scene(window, tmp_path, ztraces=[AXIS], by_name=True)
        return lambda: viewer.loadScene(path, add_only=add_only)
    return setup


def _step_back(name, redo):
    """name added and the addition undone (redo), or removed: the step that
    brings it back."""
    def setup(window, viewer, monkeypatch, tmp_path, table):
        viewer.saveState() if redo else None
        viewer.plt.selected = _in_scene(window, viewer, name)
        viewer.undo() if redo else viewer.plt.removeSelected()
        assert _names(viewer) == []
        return lambda: viewer.undo(redo=redo)
    return setup


def _again(act):
    """name's mesh in the scene, edited, then built again by act."""
    def setup(window, viewer, monkeypatch, tmp_path, table):
        old, = _in_scene(window, viewer, OTHER)
        viewer.plt.selected = [old]
        viewer.markStale([OTHER])

        def again():
            act(viewer, monkeypatch)
            assert old not in viewer.plt.objs.values()
            assert viewer.plt.objs.stale_ids == set()
        return again
    return setup


# route -> (its set up, what it brings into the scene, its steps in the
# scene's history as (undo, redo) before and after)
ROUTES = {
    "object menu": (lambda window, *a: lambda: _choose(
        window, "field", OTHER, "addobjto3D_act"), OTHER, (0, 0), (1, 0)),
    "object list menu": (lambda window, *a: lambda: _choose(
        window, "list", OTHER, "addobjto3D_act"), OTHER, (0, 0), (1, 0)),
    "3D box": (lambda window, viewer, mp, tmp, table: lambda: _tick(
        table, OTHER), OTHER, (0, 0), (1, 0)),
    "load scene": (_from_a_file(False), OTHER, (0, 0), (1, 0)),
    "from save file": (_from_a_file(True), OTHER, (0, 0), (1, 0)),
    "load a z-trace name": (_axis_by_name(False), AXIS, (0, 0), (1, 0)),
    "z-trace name from save file": (_axis_by_name(True), AXIS, (0, 0), (1, 0)),
    "undo of a removal": (_step_back(OTHER, False), OTHER, (1, 0), (0, 1)),
    "redo of an addition": (_step_back(OTHER, True), OTHER, (0, 1), (1, 0)),
    "undo of a z-trace's removal": (_step_back(AXIS, False), AXIS, (1, 0), (0, 1)),
    "redo of a z-trace": (_step_back(AXIS, True), AXIS, (0, 1), (1, 0)),
    "reload selected": (_again(lambda viewer, mp: viewer.reload()), OTHER, (0, 0), (0, 0)),
    "refresh from the menu": (
        _again(REFRESHES["from the menu"][0]), OTHER, (0, 0), (0, 0)),
    "refresh on activation": (
        _again(REFRESHES["on activation"][0]), OTHER, (0, 0), (0, 0)),
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("route", list(ROUTES))
def test_what_is_not_on_the_held_section_is_built(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route, held_as):
    """An object on another section, or a z-trace, brought into the scene
    each way there is while a section is held: it is built with no notice
    and no error, the held section is not read, its file and its copy in the
    field stay as they were, and the series has no new change or undo step."""
    if route == "object menu" and held_as == "shown":
        pytest.skip("the field shows the held section, where the object is not")
    setup, name, before, after = ROUTES[route]
    table = _object_list(window) if route in ("object list menu", "3D box") else None
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    second = sorted(window.series.sections)[1]
    viewer, reads, errors = _scene(window, monkeypatch)
    act = setup(window, viewer, monkeypatch, tmp_path, table)
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    assert (len(viewer.undo_states), len(viewer.redo_states)) == before
    held_notices.clear()
    reads.clear()
    on_disk = _held_file(window, first), _held_file(window, second)
    copy = _live_copy(window, first)
    stacks = _undo_stacks(window)
    modified = window.series.modified

    act()

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and notes == [] and asked == []
    assert set(reads) == (set() if name == AXIS else {second})
    assert _names(viewer) == [name]
    assert (len(viewer.undo_states), len(viewer.redo_states)) == after
    assert (_held_file(window, first), _held_file(window, second)) == on_disk
    assert _live_copy(window, first) == copy
    assert _undo_stacks(window) == stacks
    assert window.series.modified == modified
    if table is not None:
        assert _ticked(table, OTHER)


# --------------------------------------------------------------------------- #
# Refused whole when any object needs the held section                        #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("route", ["object list menu", "scene file", "reload", "refresh"])
def test_several_objects_with_one_on_the_held_section_are_refused_whole(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route, held_as):
    """An object off the held section beside one on it: the notice once,
    before anything is saved, read or changed."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    if route == "object list menu":
        from tests.test_held_copy_followups import _list

        window.field.openList("object")
        table = _list(window, monkeypatch, [OTHER, MINE])
        act = table.addobjto3D_act.trigger
    elif route == "scene file":
        _loading(viewer, monkeypatch)
        path = _scene_file(window, viewer, tmp_path, [OTHER, MINE])
        act = lambda: viewer.loadScene(path)  # noqa: E731
    else:
        viewer.plt.selected = _in_scene(window, viewer, OTHER, MINE)
        viewer.markStale([OTHER, MINE])
        act = viewer.reload if route == "reload" else viewer.refreshStale
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, act, first, raised, held_notices, reads, errors,
             notes, asked, saves)


def test_an_object_the_held_file_may_hold_is_refused(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """A held section whose file may hold more than the series lists is read
    for every object, so an object listed on another section only is refused
    too; a z-trace still is not."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _scene_file(window, viewer, tmp_path, [OTHER])
    axis = _saved_scene(window, tmp_path, ztraces=[AXIS])
    window.series.data.read_from.pop(first)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, lambda: viewer.loadScene(path), first, raised,
             held_notices, reads, errors, notes, asked, saves)

    held_notices.clear()
    viewer.loadScene(axis)

    assert held_notices == [] and errors == [] and reads == []
    assert _names(viewer) == [AXIS]


def test_the_notice_names_the_held_section_the_object_is_on(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """Both of the field's sections held: the notice names the one the
    object is on, shown or kept."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "kept", prepare=_with_both)
    second = window.field.section.n
    window.series.markSectionPutBack(second, None)
    assert window.field.section.predatesPutBack()
    viewer, reads, errors = _scene(window, monkeypatch)
    before = _everything(viewer)

    for name, snum in ((MINE, first), (OTHER, second)):
        held_notices.clear()
        reads.clear()

        _tick(table, name)

        assert held_notices == [_notice(snum)]
        assert errors == [] and reads == []
        assert _everything(viewer) == before
        assert not _ticked(table, name)


# --------------------------------------------------------------------------- #
# The held section's file changed after the first check                       #
# --------------------------------------------------------------------------- #

@pytest.fixture
def change_file(request):
    """Changes a section's file as something else on the computer might, so
    that it may hold more than the series lists: moved away, or replaced by
    a file of the same bytes. Puts a moved file back at the end."""
    def change(window, snum, how):
        path = Path(window.series.getwdir()) / window.series.sections[snum]
        beside = path.with_suffix(".beside")
        if how == "moved away":
            if path.exists():
                path.rename(beside)
                request.addfinalizer(
                    lambda: beside.exists() and beside.rename(path))
        else:
            beside.write_bytes(path.read_bytes())
            beside.replace(path)
    return change


def _loading_two(add_only):
    def setup(window, viewer, monkeypatch, tmp_path):
        _loading(viewer, monkeypatch)
        path = _saved_scene(window, tmp_path, [OTHER, MINE])
        # a scene to lose, with a step to undo and one to redo
        obj = _moved_and_undone(window, viewer, OTHER)
        viewer.plt.selected = [obj]
        viewer.undo_states.append(viewer.saveScene(return_dict=True))
        return lambda: viewer.loadScene(path, add_only=add_only)
    return setup


def _step_of_two(redo):
    def setup(window, viewer, monkeypatch, tmp_path):
        viewer.saveState() if redo else None
        viewer.plt.selected = _in_scene(window, viewer, OTHER, MINE)
        viewer.undo() if redo else viewer.plt.removeSelected()
        return lambda: viewer.undo(redo=redo)
    return setup


# the ways into the scene that ask about a name the series lacks, each given
# OTHER, and MINE, which is gone from the series
ASKING = {
    "load scene": _loading_two(False),
    "from save file": _loading_two(True),
    "undo": _step_of_two(False),
    "redo": _step_of_two(True),
}


def _answering(monkeypatch, answer):
    """The questions the scene asks, answered by answer()."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    asked = []
    monkeypatch.setattr(custom_plotter, "notifyConfirm",
                        lambda message, *a, **k: asked.append(message) or answer())
    return asked


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("when, how", [
    ("never", None), ("before", "moved away"),
    ("during", "moved away"), ("during", "replaced")])
@pytest.mark.parametrize("route", list(ASKING))
def test_a_held_file_changed_during_the_question_is_not_read(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, change_file, route, when, how, held_as):
    """An object on another section beside one gone from the series, so the
    scene asks whether to go on. Unchanged, the other object is built. If
    the held section's file changes before the question or while it is open,
    the build would read that section: the notice once, and the scene, its
    history and its marks stay as they were."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as,
        prepare=lambda w: _sources(w, [MINE]))
    second = sorted(window.series.sections)[1]
    viewer, reads, errors = _scene(window, monkeypatch)
    act = ASKING[route](window, viewer, monkeypatch, tmp_path)
    asked = _answering(monkeypatch, lambda: (
        change_file(window, first, how) if when == "during" else None) or True)
    if when == "before":
        change_file(window, first, how)
    held_notices.clear()
    reads.clear()
    before = _everything(viewer)

    act()

    assert raised[1:] == [] and errors == []
    assert len(asked) == (0 if when == "before" else 1)
    if when == "never":
        assert held_notices == [] and set(reads) == {second}
        assert _names(viewer) == [OTHER]
        assert _everything(viewer) != before
    else:
        assert held_notices == [_notice(first)] and reads == []
        assert _everything(viewer) == before


@pytest.mark.parametrize("route", list(ASKING))
def test_no_to_the_question_leaves_the_scene(
        store, window, main_window_dialogs, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route):
    """No to going on without a missing object, with every section readable:
    nothing is read, and the scene and its history stay as they were."""
    for snum in sorted(window.series.sections)[1::-1]:
        window.changeSection(snum)
    rollback._draw(window, MINE)
    _sources(window, [MINE])
    viewer, reads, errors = _scene(window, monkeypatch)
    act = ASKING[route](window, viewer, monkeypatch, tmp_path)
    asked = _answering(monkeypatch, lambda: False)
    before = _everything(viewer)

    act()

    assert len(asked) == 1 and MINE in asked[0]
    assert errors == [] and reads == []
    assert _everything(viewer) == before


# the ways into the scene that save first -> (their set up, whether they say why)
SAVING = {
    "object list menu": (lambda window, viewer, mp, table: lambda: _choose(
        window, "list", OTHER, "addobjto3D_act"), True),
    "3D box": (lambda window, viewer, mp, table: lambda: _tick(table, OTHER), True),
    "reload selected": (lambda window, viewer, mp, table: viewer.reload, True),
    "refresh from the menu": (lambda window, viewer, mp, table: lambda: (
        REFRESHES["from the menu"][0](viewer, mp)), True),
    "refresh on activation": (lambda window, viewer, mp, table: lambda: (
        REFRESHES["on activation"][0](viewer, mp)), False),
}


def _changed_by_the_save(window, monkeypatch, change):
    """change() at the end of the next save, once."""
    save, left = window.saveAllData, [change]

    def saving(*a, **k):
        save(*a, **k)
        if left:
            left.pop()()

    monkeypatch.setattr(window, "saveAllData", saving)
    return left


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("how", ["moved away", "replaced"])
@pytest.mark.parametrize("route", list(SAVING))
def test_a_held_file_changed_during_the_save_is_not_read(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, change_file, route, how, held_as):
    """An object on another section, and the held section's file changed
    while the add or refresh saves the series: the notice once (none on
    activation), no read, and the scene and its marks stay as they were,
    an edited object gone from the series included."""
    setup, notice = SAVING[route]
    table = _object_list(window) if route in ("object list menu", "3D box") else None
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as,
        prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    if table is None:
        viewer.plt.selected = _in_scene(window, viewer, OTHER, MINE)
        viewer.markStale([OTHER, MINE])
    act = setup(window, viewer, monkeypatch, table)
    left = _changed_by_the_save(
        window, monkeypatch, lambda: change_file(window, first, how))
    held_notices.clear()
    reads.clear()
    before = _everything(viewer)

    act()

    assert left == []
    assert raised[1:] == [] and errors == [] and reads == []
    assert held_notices == ([_notice(first)] if notice else [])
    assert _everything(viewer) == before
    if table is not None:
        assert not _ticked(table, OTHER)


@pytest.mark.parametrize("route", ["scene file", "object list menu"])
def test_a_held_file_changed_before_the_first_window_opens_no_window(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d, change_file, route):
    """The same with no 3D window open yet: the notice once, no 3D window."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown",
        prepare=lambda w: _sources(w, [MINE]))
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)

    def change():
        change_file(window, first, "moved away")
        return True

    if route == "scene file":
        path = _saved_scene(window, tmp_path, [OTHER, MINE])
        _answering(monkeypatch, change)
        held_notices.clear()
        _load_3d_scene(window, monkeypatch, path)
    else:
        _changed_by_the_save(window, monkeypatch, change)
        held_notices.clear()
        _tick(table, OTHER)

    assert held_notices == [_notice(first)]
    assert raised[1:] == [] and real_3d == [] and errors == [] and reads == []
    assert _3d_windows() == []
    assert not window.viewer or window.viewer.is_closed


@pytest.mark.parametrize("route", ["load scene", "undo", "reload selected"])
def test_a_held_file_changed_during_another_series_build_is_not_read(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, change_file, route):
    """An object of another series listed before one of the open series, and
    the held section's file changed while the other series is built: the
    open series' object is in the scene, with no read of the held section
    and no error."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    away = str(tmp_path / "away.jser")
    if route == "load scene":
        _loading(viewer, monkeypatch)
        path = _saved_scene(window, tmp_path, [OTHER], others={
            away: {"objects": [{"name": MINE}], "ztraces": []}})
        act = lambda: viewer.loadScene(path)  # noqa: E731
    else:
        made = _in_scene(window, viewer, MINE, OTHER)
        made[0].series_fp = away
        viewer.plt.selected = made
        act = viewer.reload
        if route == "undo":
            viewer.plt.removeSelected()
            act = viewer.undo

    build, others = custom_plotter.generateVolumes, []

    def building(series, *a, **k):
        if series != away:
            return build(series, *a, **k)
        others.append(series)
        change_file(window, first, "moved away")
        return [], None, []

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)
    held_notices.clear()
    reads.clear()

    act()

    assert others == [away]
    assert raised[1:] == [] and errors == [] and held_notices == []
    assert first not in reads and reads
    assert OTHER in _names(viewer)
