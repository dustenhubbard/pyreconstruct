"""Object commands that read the sections again, while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy that refuses every change
(test_trace_import_rollback_gui.py). The object commands that change traces on
every section an object is on (Delete, Hide, Show all objects and the rest)
load those sections and then read the field's two copies again. With a held
copy that cannot be read, each one stopped at the read part-way and the error
reached the exception hook; most also left an undo step behind. Change object
alignment reads every section too, after its edit (it rebuilds the lists from
the section files), so it stopped with the new alignment already set and the
object gone from the lists. Add to scene of an object on the held section
builds its mesh from that file after a Save and a step in the 3D scene's own
history, so it ended in a Task Error with the scene's Redo gone. Each is now refused whole
with the held-copy notice, from the field and from the Object List, before
it changes anything; saved and opened on its own, the series is as a Save
just before it left it.
Once the section reads again, each works as before.

Driven through the real window, under both store settings.
"""
import pytest

from PyReconstruct.modules.datatypes.trace import Trace
from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_followups import _list, _menu_action, _select_in_field
from tests.test_trace_import_rollback_gui import (
    IMPORTED,
    MINE,
    _draw,
    _held,
    _held_copy,
    _notice,
    _read_again,
    _saved,
    _state,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui

OTHER = "held_other"


@pytest.fixture
def answers(monkeypatch, held_notices):
    """Every dialog these commands open, answered yes, and the notices of
    the object commands' own module kept with the held copy's."""
    from PySide6.QtWidgets import QInputDialog

    from PyReconstruct.modules.gui.dialog import ShapesDialog, TraceDialog
    from PyReconstruct.modules.gui.main import field_widget_3_object

    monkeypatch.setattr(field_widget_3_object, "notifyConfirm",
                        lambda *a, **k: True)
    monkeypatch.setattr(field_widget_3_object, "notify",
                        lambda message, *a, **k: held_notices.append(message))
    monkeypatch.setattr(QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("2.0", True)))
    monkeypatch.setattr(ShapesDialog, "exec",
                        lambda self: ([[0, 0], [1, 0], [1, 1]], True))
    monkeypatch.setattr(TraceDialog, "exec", lambda self: (
        (Trace("held_renamed", None, None), None), True))


def _with_other(window):
    """A second object, on the second section, for the commands that act on
    every object but the selected ones."""
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    _draw(window, OTHER, offset=0.5)
    window.changeSection(first)


def _restore(window):
    window.field.visibility_snapshot = window.series.snapshotObjectVisibility(
        list(window.series.data["objects"]))
    window.field.restorePreviousVisibility()


# The field's object menu, with a trace of an object the series has
# selected. Each of these reads the sections again.
COMMANDS = {
    "Delete": "deleteobj_act",
    "Hide": "hideobj_act",
    "Unhide": "unhideobj_act",
    "Hide unselected objects": "hideotherobj_act",
    "Hide all objects": "hideallobj_act",
    "Show all objects": "showallobj_act",
    "Restore previous visibility": _restore,
    "Edit attributes": "editobjattribtues_act",
    "Reapply color palette": "reapplyautosegcolors_act",
    "Create copy": "copyobj_act",
    "Edit radius": "editobjradius_act",
    "Edit shape": "editobjshape_act",
    "Smooth": "smoothobj_act",
    "Split": "splitobj_act",
    "Remove all tags": "removealltags_act",
    "Z-trace on contour midpoints": "csztrace_act",
    "Z-trace from trace sequence": "atztrace_act",
    "Copy attributes to palette": "setpaletteobj_act",
}


def _run(window, command):
    act = COMMANDS[command]
    if callable(act):
        act(window)
    else:
        _menu_action(window, act).trigger()


def _refused(window, tmp_path, raised, held, held_notices, before, undos, snum):
    """Nothing changed, nothing to save, the notice said why once, and the
    series saved and opened on its own is the one saved before."""
    assert raised[1:] == []
    assert held_notices == [_notice(snum)]
    assert _state(window) == before
    assert list(window.field.series_states.undos) == undos
    assert not window.series.modified
    assert _saved(window, tmp_path, "refused") == held


@pytest.mark.parametrize("command", list(COMMANDS))
def test_an_object_command_that_reads_the_sections_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, command):
    """A trace of an object the series has, selected in the field on the
    held copy: the command says why, changes no section, records no undo
    step and leaves nothing to save."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path, prepare=_with_other)
    assert MINE in window.series.data["objects"]
    _select_in_field(window, [MINE])
    before = _state(window)
    undos = list(window.field.series_states.undos)

    _run(window, command)

    _refused(window, tmp_path, raised, held, held_notices, before, undos, first)
    assert MINE in held["traces"][first][0]
    assert any(OTHER == t[0] for t in held["traces"][sorted(held["traces"])[1]])


@pytest.mark.parametrize("command", ["Delete", "Hide"])
def test_the_object_list_is_refused_the_same_way(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, command):
    """The same commands from the Object List, on the held copy."""
    first = sorted(window.series.sections)[0]
    window.field.openList("object")
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    _list(window, monkeypatch, [MINE])
    before = _state(window)
    undos = list(window.field.series_states.undos)

    {"Delete": window.field.deleteObjects, "Hide": window.field.hideObj}[command]()

    _refused(window, tmp_path, raised, held, held_notices, before, undos, first)


def test_the_copy_kept_from_the_section_shown_before_is_held_too(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path):
    """One section on from the held copy, the field still keeps it, and
    reading the field again reads it: Delete from the Object List is refused
    with the notice for the held section."""
    first, second = sorted(window.series.sections)[:2]
    window.field.openList("object")
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    window.changeSection(second)
    assert window.field.b_section.n == first
    assert window.field.b_section.predatesPutBack()
    _list(window, monkeypatch, [MINE])
    undos = list(window.field.series_states.undos)

    window.field.deleteObjects()

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert list(window.field.series_states.undos) == undos
    assert not window.series.modified
    assert _saved(window, tmp_path, "refused") == held


# what each cleanup list finds: pixel dust, a self-crossing trace, and two
# identical traces (the shapes the cleanup lists' own tests use)
DUST = [(0.0, 0.0), (0.001, 0.0), (0.001, 0.001), (0.0, 0.001)]
SPIKED_SQUARE = [
    (0.0, 0.0), (10.0, 0.0), (10.0, 10.0),
    (5.0, 10.0), (5.0, 10.5), (5.0, 10.0),
    (0.0, 10.0),
]
SQUARE = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]


def _plant(window, name, points, copies=1):
    section = window.field.section
    for _ in range(copies):
        trace = Trace(name, (255, 0, 0), closed=True)
        trace.points = list(points)
        section.addTrace(trace, log_event=False)


@pytest.mark.parametrize("callback", ["delete listed traces", "repair listed traces",
                                      "combine duplicates"])
def test_the_cleanup_lists_are_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, callback):
    """The cleanup lists' buttons act on the sections their rows name: on a
    held copy they say why and do nothing, so the list keeps its rows."""
    first = sorted(window.series.sections)[0]
    found = {}

    def scan(window):
        _plant(window, "held_dust", DUST)
        _plant(window, "held_cross", SPIKED_SQUARE)
        _plant(window, "held_twice", SQUARE, copies=2)
        window.saveAllData()
        series = window.series
        found["dust"] = [r for r in series.findPixelDustTraces(10.0)
                         if r["name"] == "held_dust"]
        found["cross"] = [r for r in series.findSelfCrossingTraces()
                          if r["name"] == "held_cross"]
        found["groups"] = [g for g in series.findDuplicateTraces(0.95)
                           if "held_twice" in g["names"]]

    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path, prepare=scan)
    assert found["dust"] and found["cross"] and found["groups"]
    assert {r["section"] for r in found["dust"] + found["cross"]} == {first}
    before = _state(window)
    undos = list(window.field.series_states.undos)
    field = window.field

    if callback == "delete listed traces":
        done = field.deleteMalformedContours(found["dust"])
    elif callback == "repair listed traces":
        done = field.repairSelfCrossingContours(found["cross"])
    else:
        done = field.combineDuplicateTraces([(found["groups"][0], "held_twice")])

    assert done == []
    _refused(window, tmp_path, raised, held, held_notices, before, undos, first)


@pytest.mark.parametrize("command", ["Delete", "Hide", "Hide all objects",
                                     "Show all objects"])
def test_once_the_section_reads_again_the_command_works_and_undoes(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, command):
    """The control: after the section reads again, the same command from
    the field changes the object on every section, saves and opens on its
    own that way, and Undo puts it back."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    _read_again(window, unreadable)
    if command == "Show all objects":
        window.series.hideObjects([MINE], True, window.field.series_states)
        window.field.reload()
    _select_in_field(window, [MINE])
    undos = len(window.field.series_states.undos)

    _run(window, command)

    assert raised[1:] == []
    assert held_notices == []
    assert len(window.field.series_states.undos) == undos + 1
    names = {t[0]: t[1] for t in _saved(window, tmp_path, "done")["traces"][first]}
    expected = {
        "Delete": {},
        "Hide": {MINE: True},
        "Hide all objects": {MINE: True},
        "Show all objects": {MINE: False},
    }[command]
    assert names == expected
    assert IMPORTED not in _held(window)[first]

    # the step changed every section the object is on: undo it there
    main_window_dialogs.linked_undo_responses = ["all"]
    window.undo()

    assert raised[1:] == []
    names = {t[0]: t[1] for t in _saved(window, tmp_path, "undone")["traces"][first]}
    assert names == {MINE: command == "Show all objects"}


# Change object alignment: an attribute edit, then the lists rebuilt from
# every section file (TableManager.refresh), with no field reload after it.

def _alignment_dialog(monkeypatch, choice):
    """The real Object Alignment dialog, its combo set to choice and OK
    pressed through the dialog's own check."""
    from PyReconstruct.modules.gui.dialog import QuickDialog

    def get(parent, structure, title):
        dialog = QuickDialog(parent, structure, title)
        combo = dialog.inputs[0].widget
        assert combo.findText(choice) >= 0
        combo.setCurrentIndex(combo.findText(choice))
        assert dialog.accept(close=False)
        return dialog.responses, True

    monkeypatch.setattr(QuickDialog, "get", get)


def _alignment_from(window, where, name=MINE):
    """Change object alignment on name, chosen in the field or in the
    Object List's own menu, with name selected there."""
    _choose(window, where, name, "setobjalignment_act")


def _choose(window, where, name, act):
    """The object menu action act on name, chosen in the field or in the
    Object List's own menu, with name selected there."""
    from PySide6.QtWidgets import QApplication

    if where == "field":
        _select_in_field(window, [name])
        window.checkActions()
        target = window
    else:
        target = window.field.table_manager.tables["object"][-1]
        window.show()
        target.show()
        target.raise_()
        QApplication.setActiveWindow(target.window())
        QApplication.processEvents()
        target.table.selectRow(target.model.rowOf(name)[0])
        target.table.setFocus()
        QApplication.processEvents()
        assert target.getSelected() == [name]
        assert window.field.table_manager.hasFocus() is target
    action = getattr(target, act)
    assert action.isEnabled()
    action.trigger()


def _undo_stacks(window):
    states = window.field.series_states
    return list(states.undos), list(states.redos)


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("where", ["field", "list"])
def test_change_object_alignment_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, where, held_as):
    """With the held copy shown, or kept as the one shown before: the
    command says why and changes nothing. The object keeps its alignment
    and its place in the series data, no history line or undo step is
    added, there is nothing to save, and the series saved and opened on its
    own is the one saved before. From the field with the held copy kept,
    the object is OTHER, on the section shown."""
    first, second = sorted(window.series.sections)[:2]
    if where == "list":
        window.field.openList("object")
    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path, prepare=_with_other)
    name = MINE
    if held_as == "kept":
        window.changeSection(second)
        assert window.field.b_section.n == first
        assert window.field.b_section.predatesPutBack()
        if where == "field":
            name = OTHER
    alignment = window.series.getAttr(name, "alignment")
    assert alignment == "default"
    _alignment_dialog(monkeypatch, "")
    before = _state(window)
    stacks = _undo_stacks(window)

    _alignment_from(window, where, name)

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert {MINE, OTHER} <= set(window.series.data["objects"])
    assert window.series.getAttr(name, "alignment") == alignment
    assert "Edit default alignment" not in str(window.series.getFullHistory())
    assert _undo_stacks(window) == stacks
    assert not window.series.modified
    assert _state(window) == before
    after = _saved(window, tmp_path, "refused")
    assert after == held
    assert after["attrs"][name]["alignment"] == alignment


@pytest.mark.parametrize("where", ["field", "list"])
def test_once_the_section_reads_again_change_object_alignment_applies(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, where):
    """The control: after the section reads again, the same command sets
    the alignment, keeps MINE in the lists, saves that way, and Undo and
    Redo take it back and bring it back."""
    if where == "list":
        window.field.openList("object")
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    _read_again(window, unreadable)
    _alignment_dialog(monkeypatch, "")
    undos = len(window.field.series_states.undos)

    _alignment_from(window, where)

    assert raised[1:] == []
    assert held_notices == []
    assert len(window.field.series_states.undos) == undos + 1
    assert MINE in window.series.data["objects"]
    assert window.series.getAttr(MINE, "alignment") is None
    done = _saved(window, tmp_path, "done")
    assert done["attrs"][MINE].get("alignment") is None
    assert "Edit default alignment" in done["history"]

    window.undo()
    assert raised[1:] == []
    assert window.series.getAttr(MINE, "alignment") == "default"
    assert _saved(window, tmp_path, "undone")["attrs"][MINE]["alignment"] == "default"

    window.undo(redo=True)
    assert raised[1:] == []
    assert window.series.getAttr(MINE, "alignment") is None
    assert _saved(window, tmp_path, "redone")["attrs"][MINE].get("alignment") is None


# Object > 3D > Add to scene: a Save, a step in the scene's own undo history
# (which drops the scene's Redo), then a mesh built from the section files.

def _section_reads(window, monkeypatch):
    """The sections the open series reads from now on."""
    from PyReconstruct.modules.datatypes import Series

    reads = []
    load = Series.loadSection

    def read(series, snum, *a, **k):
        if series is window.series:
            reads.append(snum)
        return load(series, snum, *a, **k)

    monkeypatch.setattr(Series, "loadSection", read)
    return reads


def _scene(window, monkeypatch):
    """The 3D viewer open on the window, built offscreen the way the 3D
    scene tests build it, with the real mesh worker, scene history and
    camera put back. Returns the viewer, the sections the open series reads
    from then on, and the error dialogs shown."""
    from PySide6.QtWidgets import QMessageBox
    from vtkmodules.vtkRenderingCore import vtkRenderer

    from PyReconstruct.modules.gui.popup import custom_plotter
    from tests.test_3d_scene_follows_open_series import _viewer

    pool = custom_plotter.ThreadPoolProgBar
    viewer, _ = _viewer(window, monkeypatch)
    monkeypatch.setattr(custom_plotter, "ThreadPoolProgBar", pool)
    viewer.plt.renderer = vtkRenderer()
    viewer.plt.saveState = viewer.saveState

    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text, *a, **k:
                        errors.append((title, text.splitlines()[-1])))
    return viewer, _section_reads(window, monkeypatch), errors


def _moved_and_undone(window, viewer, name):
    """name in the scene, moved 3 along x and the move undone in the
    scene: Redo is waiting. Returns the scene object."""
    from tests.test_3d_scene_follows_open_series import _mesh

    obj = viewer.plt.objs.add(_mesh(), window.series, name, "object", (1, 1, 1), 1)
    viewer.plt.selected = [obj]
    viewer.plt.translateSelected(3, 0, 0)
    assert obj.tform[0][3] == 3
    viewer.undo()
    assert obj.tform[0][3] == 0 and len(viewer.redo_states) == 1
    return obj


@pytest.mark.parametrize("held_as", ["shown", "kept"])
@pytest.mark.parametrize("where", ["field", "list"])
def test_add_to_scene_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, where, held_as):
    """With the 3D viewer open and a move undone in the scene, Add to scene
    on a held copy, shown or kept: the command says why, saves nothing,
    reads no section, adds no step to the scene's history and keeps its
    Redo, which still brings the move back. The series has no new undo
    step, nothing to save, and saved and opened on its own is the one saved
    just before the command."""
    first, second = sorted(window.series.sections)[:2]
    if where == "list":
        window.field.openList("object")
    name = MINE

    def on_both_sections(window):
        """MINE on the second section too, to choose it in the field there."""
        _with_other(window)
        window.changeSection(second)
        _draw(window, MINE)
        window.changeSection(first)

    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path, prepare=on_both_sections)
    if held_as == "kept":
        window.changeSection(second)
        assert window.field.b_section.n == first
        assert window.field.b_section.predatesPutBack()
    viewer, reads, errors = _scene(window, monkeypatch)
    obj = _moved_and_undone(window, viewer, name)
    # a scene undo or redo writes the scene object's opacity to the series
    # attributes: the series as saved with the scene set up
    before = _saved(window, tmp_path, "scene set up")
    assert {k: v for k, v in before.items() if k != "attrs"} == {
        k: v for k, v in held.items() if k != "attrs"}
    reads.clear()
    scene = list(viewer.undo_states), list(viewer.redo_states)
    stacks = _undo_stacks(window)
    saves = []
    save = window.saveAllData
    monkeypatch.setattr(window, "saveAllData",
                        lambda *a, **k: saves.append(1) or save(*a, **k))

    _choose(window, where, name, "addobjto3D_act")

    assert raised[1:] == []
    assert held_notices == [_notice(first)]
    assert errors == []
    assert saves == [] and reads == []
    assert (list(viewer.undo_states), list(viewer.redo_states)) == scene
    assert _undo_stacks(window) == stacks
    assert not window.series.modified
    assert _saved(window, tmp_path, "refused") == before

    viewer.undo(redo=True)
    assert obj.tform[0][3] == 3
    assert list(viewer.plt.objs.values()) == [obj]


@pytest.mark.parametrize("where", ["field", "list"])
def test_once_the_section_reads_again_add_to_scene_adds_the_object(
        store, window, main_window_dialogs, held_notices, answers,
        monkeypatch, tmp_path, where):
    """The control: after the section reads again, Add to scene builds the
    object's mesh from the section files and puts it in the scene as one
    scene step, and Undo in the scene takes it out again."""
    first = sorted(window.series.sections)[0]
    if where == "list":
        window.field.openList("object")
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path)
    _read_again(window, unreadable)
    viewer, reads, errors = _scene(window, monkeypatch)
    steps = len(viewer.undo_states)

    _choose(window, where, MINE, "addobjto3D_act")

    assert raised[1:] == []
    assert held_notices == [] and errors == []
    assert first in reads
    assert [o.name for o in viewer.plt.objs.values()] == [MINE]
    assert len(viewer.undo_states) == steps + 1

    viewer.undo()
    assert list(viewer.plt.objs.values()) == []
