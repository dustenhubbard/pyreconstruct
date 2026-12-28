"""The 3D window while a section is held, and closed during its first build.

A section PyReconstruct could not read again after a failed trace import is
held (test_trace_import_rollback_gui.py). A z-trace's mesh reads no section, so
it is built whatever is held. Add to scene of an object is refused only when
its build could read a held section. Every other way an object of the open
series comes into the scene (a scene file, the scene's Undo and Redo, Reload
selected and both refreshes) is refused while any section is held, whichever
sections the object is on.

A refused scene file opened from Series > 3D > Load 3D scene... left an empty 3D
window behind, and closing PyReconstruct while the first scene was built
raised an error, as the 3D window was then shown after it had closed. Those
tests build the real 3D window; only its drawing is off.

Driven through the real main window, under both store settings.
"""
from contextlib import contextmanager
from pathlib import Path

import shutil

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


def _saved_scene(window, tmp_path, objects=(), ztraces=(), by_name=False):
    """A scene file of the open series, as Save scene... writes it, or with
    names alone (by_name)."""
    import json

    path = tmp_path / f"window-scene-{len(list(tmp_path.glob('window-scene-*')))}.json"
    path.write_text(json.dumps({
        "scene_objects": {
            "series_fps": {window.series.jser_fp: {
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


@pytest.mark.parametrize("names", [[MINE, OTHER], [OTHER]], ids=["on it", "off it"])
@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_loading_a_scene_file_opens_no_window_on_a_held_section(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d, held_as, names):
    """Load 3D scene... with no 3D window open and an object in the file, on
    the held section or off it: the notice once, and no 3D window. Asked
    again it is the same, and once the section reads the file opens in a 3D
    window."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)
    path = _saved_scene(window, tmp_path, names)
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
    assert _names(window.viewer) == sorted(names)


def test_a_scene_file_of_z_traces_opens_a_window_on_a_held_section(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d):
    """Load 3D scene... with a file that holds a z-trace alone: no notice,
    no section read, and the 3D window opens on it."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)
    path = _saved_scene(window, tmp_path, ztraces=[AXIS])
    held_notices.clear()

    _load_3d_scene(window, monkeypatch, path)

    assert raised[1:] == [] and real_3d == []
    assert held_notices == [] and errors == [] and reads == []
    assert len(_3d_windows()) == 1
    assert _names(window.viewer) == [AXIS]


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
# What is built, and what is refused, while a section is held                 #
# --------------------------------------------------------------------------- #

def _from_a_file(add_only, by_name=False):
    def setup(window, viewer, monkeypatch, tmp_path, names):
        _loading(viewer, monkeypatch)
        path = _saved_scene(
            window, tmp_path, [n for n in names if n != AXIS],
            [n for n in names if n == AXIS], by_name=by_name)
        return lambda: viewer.loadScene(path, add_only=add_only)
    return setup


def _step_back(redo):
    """names added and the addition undone (redo), or removed: the step that
    brings them back."""
    def setup(window, viewer, monkeypatch, tmp_path, names):
        viewer.saveState() if redo else None
        viewer.plt.selected = _in_scene(window, viewer, *names)
        viewer.undo() if redo else viewer.plt.removeSelected()
        assert _names(viewer) == []
        return lambda: viewer.undo(redo=redo)
    return setup


def _again(act):
    """names in the scene, edited and selected, then built again by act."""
    def setup(window, viewer, monkeypatch, tmp_path, names):
        viewer.plt.selected = _in_scene(window, viewer, *names)
        viewer.markStale([n for n in names if n != AXIS],
                         [n for n in names if n == AXIS])
        return lambda: act(viewer, monkeypatch)
    return setup


# the ways into the scene besides Add to scene -> (their set up, the scene's
# history as (undo, redo) before and after)
WAYS = {
    "load scene": (_from_a_file(False), (0, 0), (1, 0)),
    "from save file": (_from_a_file(True), (0, 0), (1, 0)),
    "load scene, by name": (_from_a_file(False, by_name=True), (0, 0), (1, 0)),
    "from save file, by name": (_from_a_file(True, by_name=True), (0, 0), (1, 0)),
    "undo of a removal": (_step_back(False), (1, 0), (0, 1)),
    "redo of an addition": (_step_back(True), (0, 1), (1, 0)),
    "reload selected": (_again(lambda viewer, mp: viewer.reload()), (0, 0), (0, 0)),
    "refresh from the menu": (
        _again(REFRESHES["from the menu"][0]), (0, 0), (0, 0)),
    "refresh on activation": (
        _again(REFRESHES["on activation"][0]), (0, 0), (0, 0)),
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("route", ["object menu", "object list menu", "3D box", *WAYS])
def test_what_reads_no_held_section_is_built(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route, held_as):
    """An object on another section added to the scene, or a z-trace brought
    into it each other way there is, while a section is held: it is built
    with no notice and no error, the held section is not read, its file and
    its copy in the field stay as they were, and the series has no new
    change or undo step."""
    if route == "object menu" and held_as == "shown":
        pytest.skip("the field shows the held section, where the object is not")
    table = _object_list(window) if route in ("object list menu", "3D box") else None
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    second = sorted(window.series.sections)[1]
    viewer, reads, errors = _scene(window, monkeypatch)
    if route in WAYS:
        name = AXIS
        setup, before, after = WAYS[route]
        act = setup(window, viewer, monkeypatch, tmp_path, [AXIS])
    else:
        name, before, after = OTHER, (0, 0), (1, 0)
        act = {
            "object menu": lambda: _choose(window, "field", OTHER, "addobjto3D_act"),
            "object list menu": lambda: _choose(window, "list", OTHER, "addobjto3D_act"),
            "3D box": lambda: _tick(table, OTHER),
        }[route]
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    assert (len(viewer.undo_states), len(viewer.redo_states)) == before
    held_notices.clear()
    reads.clear()
    old = list(viewer.plt.objs.values())
    on_disk = _held_file(window, first), _held_file(window, second)
    copy = _live_copy(window, first)
    stacks = _undo_stacks(window)
    modified = window.series.modified

    act()

    assert raised[1:] == []
    assert held_notices == [] and errors == [] and notes == [] and asked == []
    assert set(reads) == (set() if name == AXIS else {second})
    assert _names(viewer) == [name]
    assert not any(obj in old for obj in viewer.plt.objs.values())
    assert viewer.plt.objs.stale_ids == set()
    assert (len(viewer.undo_states), len(viewer.redo_states)) == after
    assert (_held_file(window, first), _held_file(window, second)) == on_disk
    assert _live_copy(window, first) == copy
    assert _undo_stacks(window) == stacks
    assert window.series.modified == modified
    if table is not None:
        assert _ticked(table, OTHER)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("route", list(WAYS))
def test_an_object_on_another_section_is_refused_besides_add_to_scene(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route, held_as):
    """An object off the held section, beside a z-trace, brought into the
    scene each way besides Add to scene: refused whole, the notice once (none
    on activation), before anything is saved, read or changed."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    setup, before, after = WAYS[route]
    act = setup(window, viewer, monkeypatch, tmp_path, [OTHER, AXIS])
    notes, asked, saves = _watched(window, monkeypatch, viewer)
    assert (len(viewer.undo_states), len(viewer.redo_states)) == before

    _refused(window, viewer, act, first, raised, held_notices, reads, errors,
             notes, asked, saves, notice=route != "refresh on activation")


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_adding_several_objects_with_one_on_the_held_section_is_refused_whole(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, held_as):
    """Add to scene of an object off the held section beside one on it: the
    notice once, before anything is saved, read or changed."""
    from tests.test_held_copy_followups import _list

    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    window.field.openList("object")
    table = _list(window, monkeypatch, [OTHER, MINE])
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, table.addobjto3D_act.trigger, first, raised,
             held_notices, reads, errors, notes, asked, saves)


def test_adding_an_object_the_held_file_may_hold_is_refused(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """A held section whose file may hold more than the series lists is read
    for every object, so an object listed on another section only is refused
    too; a z-trace still is not."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    window.series.data.read_from.pop(first)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, lambda: _tick(table, OTHER), first, raised,
             held_notices, reads, errors, notes, asked, saves)
    assert not _ticked(table, OTHER)

    held_notices.clear()
    _ztrace_command(window, monkeypatch, "addto3D_act")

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
# The held section's file changed while a command runs                        #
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
@pytest.mark.parametrize("route", list(ASKING))
def test_a_held_section_is_refused_before_the_question(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, route, held_as):
    """An object on another section beside one gone from the series, while a
    section is held: the notice once, and nothing is asked."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as,
        prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    act = ASKING[route](window, viewer, monkeypatch, tmp_path)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, act, first, raised, held_notices, reads, errors,
             notes, asked, saves)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
def test_a_scene_file_is_refused_before_the_scene_is_cleared(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, change_file, held_as):
    """A scene file with an object on another section, and the held section's
    file moved away as soon as the load takes an object out of the scene:
    refused before that, so the scene and its history stay as they were."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    path = _saved_scene(window, tmp_path, [OTHER])
    _in_scene(window, viewer, AXIS, MINE)
    viewer.saveState()
    remove = viewer.plt.removeSceneObj

    def removing(*a, **k):
        remove(*a, **k)
        change_file(window, first, "moved away")

    monkeypatch.setattr(viewer.plt, "removeSceneObj", removing)
    notes, asked, saves = _watched(window, monkeypatch, viewer)

    _refused(window, viewer, lambda: viewer.loadScene(path), first, raised,
             held_notices, reads, errors, notes, asked, saves)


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


@contextmanager
def _after(target, method, change):
    """change() at the end of the next call of target.method, and the method
    put back on the way out, before the window is torn down."""
    call, left = getattr(target, method), [change]

    def calling(*a, **k):
        result = call(*a, **k)
        if left:
            left.pop()()
        return result

    with pytest.MonkeyPatch.context() as hook:
        hook.setattr(target, method, calling)
        yield left


ADDS = {
    "object list menu": lambda window, table: _choose(
        window, "list", OTHER, "addobjto3D_act"),
    "3D box": lambda window, table: _tick(table, OTHER),
}


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("how", ["moved away", "replaced"])
@pytest.mark.parametrize("route", list(ADDS))
def test_a_held_file_changed_during_the_save_is_not_read(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, change_file, route, how, held_as):
    """An object on another section, and the held section's file changed
    while Add to scene saves the series: the notice once, no read, and the
    scene stays as it was."""
    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    held_notices.clear()
    reads.clear()
    before = _everything(viewer)

    with _after(window, "saveAllData", lambda: change_file(window, first, how)) as left:
        ADDS[route](window, table)

    assert left == []
    assert raised[1:] == [] and errors == [] and reads == []
    assert held_notices == [_notice(first)]
    assert _everything(viewer) == before
    assert not _ticked(table, OTHER)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("when", ["during the save", "as the window is made"])
@pytest.mark.parametrize("route", list(ADDS))
def test_a_held_file_changed_before_the_first_build_opens_no_window(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, real_3d, change_file, route, when, held_as):
    """The same with no 3D window open yet, the file changed during the save
    or while the 3D window is made: the notice once, no 3D window, and the
    3D box is not ticked."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    table = _object_list(window)
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, held_as, prepare=_with_both)
    errors = _errors(monkeypatch)
    reads = _section_reads(window, monkeypatch)
    target, method = {
        "during the save": (window, "saveAllData"),
        "as the window is made": (custom_plotter.VPlotter, "__init__"),
    }[when]
    held_notices.clear()

    with _after(target, method,
                lambda: change_file(window, first, "moved away")) as left:
        ADDS[route](window, table)

    assert left == []
    assert held_notices == [_notice(first)]
    assert raised[1:] == [] and real_3d == [] and errors == [] and reads == []
    assert _3d_windows() == []
    assert window.viewer.is_closed
    assert not _ticked(table, OTHER)


@pytest.mark.parametrize("refresh", list(REFRESHES))
def test_a_refresh_is_refused_before_a_save_that_would_fail(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, refresh):
    """An object on another section edited in the field while a section is
    held, and a save that would fail: the refresh is refused before it, so
    the object keeps its mark and is built once the section reads again."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "kept", prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    old, = _in_scene(window, viewer, OTHER)
    rollback._draw(window, OTHER, offset=0.25)
    assert viewer.plt.objs.stale_ids == {old.id}
    take, notice = REFRESHES[refresh]
    held_notices.clear()

    def full(*a, **k):
        raise OSError("disk full")

    with monkeypatch.context() as failing:
        failing.setattr(window.field.section, "save", full)
        take(viewer, monkeypatch)

    assert held_notices == ([_notice(first)] if notice else [])
    assert viewer.plt.objs.stale_ids == {old.id}

    _read_again(window, unreadable)
    take(viewer, monkeypatch)

    assert raised[1:] == [] and errors == []
    assert viewer.plt.objs.stale_ids == set()
    assert old not in viewer.plt.objs.values() and _names(viewer) == [OTHER]


@pytest.mark.parametrize("fault", [OSError("disk full"), KeyboardInterrupt()],
                         ids=["disk full", "interrupted"])
@pytest.mark.parametrize("retry", ["while held", "once it reads"])
@pytest.mark.parametrize("refresh", list(REFRESHES))
def test_a_moved_ztrace_is_refreshed_after_a_save_that_failed(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, refresh, retry, fault):
    """A z-trace point moved while a section is held, and a refresh whose
    save fails or is interrupted: the error comes through, the old mesh
    stays and so does its mark, and the next refresh, while the section is
    held or once it reads again, builds the z-trace."""
    raised, unreadable, first = _held_as(
        window, monkeypatch, tmp_path, "kept", prepare=_with_both)
    viewer, reads, errors = _scene(window, monkeypatch)
    old, = _in_scene(window, viewer, AXIS)
    axis = window.series.ztraces[AXIS]
    before = axis.points[1]
    assert before[2] == window.field.section.n
    window.field.section.selected_ztraces = [(axis, 1)]
    rollback._move(window, "keyboard")
    assert axis.points[1] != before
    assert viewer.plt.objs.stale_ids == {old.id}
    take, _ = REFRESHES[refresh]
    held_notices.clear()

    def stopped(*a, **k):
        raise fault

    with monkeypatch.context() as failing:
        failing.setattr(window.field.section, "save", stopped)
        for _ in range(2):
            with pytest.raises(type(fault)) as raising:
                take(viewer, monkeypatch)
            assert raising.value is fault
            assert viewer.plt.objs.stale_ids == {old.id}
            assert list(viewer.plt.objs.values()) == [old]

    if retry == "once it reads":
        _read_again(window, unreadable)
    reads.clear()
    take(viewer, monkeypatch)

    assert raised[1:] == [] and errors == [] and held_notices == []
    assert reads == []
    assert viewer.plt.objs.stale_ids == set()
    assert old not in viewer.plt.objs.values() and _names(viewer) == [AXIS]


def test_a_failed_save_puts_the_marks_back_where_they_were(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path):
    """A refresh of a z-trace and of an object gone from the series while a
    section is held, and a save that fails after another object is marked
    and another series is opened: the marks go back to the scene objects
    they were on, not to the other series' z-trace of the same name, and
    the new mark stays."""
    import types

    _held_as(window, monkeypatch, tmp_path, "kept",
             prepare=lambda w: _sources(w, [MINE]))
    viewer, reads, errors = _scene(window, monkeypatch)
    gone, axis, edited, theirs = _in_scene(window, viewer, MINE, AXIS, OTHER, AXIS)
    theirs.series_fp = str(tmp_path / "away.jser")
    viewer.markStale([MINE], [AXIS])
    marked = {gone.id, axis.id}
    assert viewer.plt.objs.stale_ids == marked
    held_notices.clear()

    with monkeypatch.context() as failing:
        def full():
            assert viewer.plt.objs.stale_ids == set()
            viewer.markStale([OTHER])
            failing.setattr(
                window, "series", types.SimpleNamespace(jser_fp=theirs.series_fp))
            raise OSError("disk full")

        failing.setattr(window, "saveAllData", full)
        with pytest.raises(OSError, match="disk full"):
            viewer.refreshStale()

    assert held_notices == [] and errors == [] and reads == []
    assert viewer.plt.objs.stale_ids == marked | {edited.id}
    assert list(viewer.plt.objs.values()) == [gone, axis, edited, theirs]


# --------------------------------------------------------------------------- #
# The order two series are built in                                           #
# --------------------------------------------------------------------------- #

@pytest.fixture
def two_series(window, monkeypatch, tmp_path):
    """Another series, whose meshes are built here from the open one's
    objects. Returns its path and the series each build is asked for."""
    import types

    from PyReconstruct.modules.gui.popup import custom_plotter

    away, built = str(tmp_path / "away.jser"), []
    shutil.copyfile(window.series.jser_fp, away)
    build = custom_plotter.generateVolumes

    def building(series, objs, ztraces, **k):
        built.append(series if series == away else window.series.jser_fp)
        if series != away:
            return build(series, objs, ztraces, **k)
        from tests.test_3d_scene_follows_open_series import _mesh

        mesh = _mesh()
        return [{
            "name": d["name"], "type": "object", "color": d["color"],
            "alpha": d["alpha"], "tform": d["tform"],
            "vertices": mesh.vertices, "faces": mesh.cells,
        } for d in objs], types.SimpleNamespace(
            jser_fp=away, host_tree=window.series.host_tree, close=lambda: None,
            data={"objects": {d["name"]: {} for d in objs}}, ztraces={}), []

    monkeypatch.setattr(custom_plotter, "generateVolumes", building)
    return away, built


def test_a_scene_saved_from_two_series_loads_in_its_order(
        store, window, main_window_dialogs, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, two_series):
    """An object of another series and then a faint one of the open series,
    saved with Save scene... and loaded: they come in that order, one Undo
    takes away the last, and the open series keeps its own 3D opacity."""
    from PyReconstruct.modules.gui.popup import custom_plotter

    away, built = two_series
    for snum in sorted(window.series.sections)[1::-1]:
        window.changeSection(snum)
    _with_both(window)
    viewer, reads, errors = _scene(window, monkeypatch)
    _loading(viewer, monkeypatch)
    theirs, ours = _in_scene(window, viewer, MINE, OTHER)
    theirs.series_fp = away
    ours.alpha = 0.4
    path = str(tmp_path / "two.json")
    monkeypatch.setattr(custom_plotter.FileDialog, "get", lambda *a, **k: path)
    viewer.saveScene()
    opacity = window.series.getAttr(OTHER, "3D_opacity")
    assert opacity != 0.4

    viewer.loadScene(path)

    assert errors == [] and built == [away, window.series.jser_fp]
    viewer.plt.selectAll()
    assert [o.name for o in viewer.plt.selected] == [MINE, OTHER]
    assert [o.alpha for o in viewer.plt.selected] == [1, 0.4]
    viewer.undo()
    assert _names(viewer) == [MINE]
    assert window.series.getAttr(OTHER, "3D_opacity") == opacity


@pytest.mark.parametrize("held", [False, True], ids=["readable", "held"])
@pytest.mark.parametrize("route", ["load scene", "undo", "reload selected"])
def test_another_series_first_is_built_first(
        store, window, main_window_dialogs, held_notices, answers,  # noqa: F811  (fixture)
        monkeypatch, tmp_path, two_series, route, held):
    """An object of another series before one of the open series (a z-trace
    while a section is held): each is built in that order."""
    import json

    away, built = two_series
    name = AXIS if held else OTHER
    if held:
        _held_as(window, monkeypatch, tmp_path, "shown", prepare=_with_both)
    else:
        for snum in sorted(window.series.sections)[1::-1]:
            window.changeSection(snum)
        _with_both(window)
    viewer, reads, errors = _scene(window, monkeypatch)
    made = _in_scene(window, viewer, MINE, name)
    made[0].series_fp = away
    viewer.plt.selected = made
    act = viewer.reload
    if route == "undo":
        viewer.plt.removeSelected()
        act = viewer.undo
    elif route == "load scene":
        _loading(viewer, monkeypatch)
        path = tmp_path / "two.json"
        path.write_text(json.dumps(viewer.saveScene(return_dict=True)))
        act = lambda: viewer.loadScene(str(path))  # noqa: E731
    held_notices.clear()

    act()

    assert errors == [] and held_notices == []
    assert built == [away, window.series.jser_fp]
    assert [o.name for o in viewer.plt.objs.values()] == [MINE, name]
