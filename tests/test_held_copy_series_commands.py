"""Series-wide commands of the main window, while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy that refuses every change
(test_trace_import_rollback_gui.py). The main window's series-wide commands
read every section, or read the field's two copies again when they finish. On
a held copy the cleanup scans and Hide all traces stopped at the read; Recolor
all objects from palette and the two pixel size commands stopped there with an
undo step left behind; and Undo of a series-wide change took the change back
in memory, stopped at the read and left nothing to save, so the Undo was lost.
Each is now refused with the held-copy notice before it saves or changes
anything, an open scissors cut included, and before it asks anything. The one
question that still comes first is how far a linked Undo or Redo reaches, when
the held copy is the one kept: "Only this section" works there, and "All
sections" is refused. Once the section reads again, each works as before.

Driven from the real menu actions, under both store settings.
"""
import os

import pytest
from PySide6.QtWidgets import QInputDialog

from PyReconstruct.modules.constants import fast_dumps
from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_followups import _menu_action, _select_in_field
from tests.test_held_copy_object_commands import (
    DUST,
    OTHER,
    SPIKED_SQUARE,
    SQUARE,
    _plant,
    _undo_stacks,
    _with_other,
)
from tests.test_trace_import_rollback_gui import (
    LATER,
    MINE,
    _draw,
    _held,
    _held_copy,
    _notice,
    _read_again,
    _saved,
    _state,
    _tool,
)

# the rollback tests' fixtures: the window, both store settings, and the
# notices a held copy gives
window, store, held_notices = rollback.window, rollback.store, rollback.held_notices

pytestmark = pytest.mark.gui

HELD_AS = pytest.mark.parametrize("held_as", ["shown", "kept"])


@pytest.fixture
def notices(monkeypatch, held_notices):
    """The held-copy notices, from both modules that give them."""
    from PyReconstruct.modules.gui.main import field_widget_3_object

    monkeypatch.setattr(field_widget_3_object, "notify",
                        lambda message, *a, **k: held_notices.append(message))
    return held_notices


def _files(window):
    """The bytes of every section file."""
    series = window.series
    found = {}
    for snum, name in series.sections.items():
        with open(os.path.join(series.getwdir(), name), "rb") as f:
            found[snum] = f.read()
    return found


def _everything(window):
    """What a refused command may not change: the section shown, the one kept
    and the series data, the undo and redo stacks, the section files, and
    whether there is anything to save."""
    return (
        _state(window), fast_dumps(window.field.b_section.getDict()),
        _undo_stacks(window), _files(window), window.series.modified,
    )


def _spy_saves(window, monkeypatch):
    """Whether a cut was open at each save the window makes from now on."""
    field, save, saves = window.field, window.saveAllData, []

    def spy():
        saves.append(field.is_scissoring)
        save()

    monkeypatch.setattr(window, "saveAllData", spy)
    return saves


def _asked(dialogs):
    """Everything the main window showed or asked."""
    return (
        list(dialogs.notices), list(dialogs.dialogs),
        list(dialogs.message_boxes), dialogs.linked_undo_prompts,
    )


def _hold(window, monkeypatch, tmp_path, held_as, prepare=None):
    """A held copy of the first section: shown, or kept as the one shown
    before the second."""
    first, second = sorted(window.series.sections)[:2]
    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path, prepare)
    if held_as == "kept":
        window.changeSection(second)
        assert window.field.b_section.n == first
        assert window.field.b_section.predatesPutBack()
    return raised, unreadable, held


# The cleanup scans, the recolor and the series-wide hide


def _plant_all(window):
    """One thing for each cleanup scan to find, on the held section, and a
    trace on the section shown after it."""
    _with_other(window)
    _plant(window, "held_dust", DUST)
    _plant(window, "held_cross", SPIKED_SQUARE)
    _plant(window, "held_twice", SQUARE, copies=2)
    _plant(window, "held_empty", [])
    window.saveAllData()


COMMANDS = {
    "Repair self-crossing traces": "repairselfcrossings_act",
    "Duplicates": "duplicates_act",
    "Remove pixel-dust traces": "removepixeldust_act",
    "Remove empty traces": "removeempty_act",
    "Recolor all objects from palette": "recolorallfrompalette_act",
    "Hide all traces": "hidealltraces_act",
    "Unhide all traces": "unhidealltraces_act",
    "Manually set pixel mag": "setmag_act",
    "Calibrate pixel size": "calibrate_act",
}

ANSWERS = {
    "Duplicates": ([0.95, [("check locked traces", False)]], True),
    "Remove pixel-dust traces": ([10.0], True),
}

LISTS = ("duplicate_traces_dialog", "pixel_dust_dialog",
         "repaired_crossings_dialog", "skipped_crossings_dialog")


def _listed(window):
    return [name for name in LISTS if getattr(window, name, None) is not None]


@HELD_AS
@pytest.mark.parametrize("command", list(COMMANDS))
def test_a_series_wide_command_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        command, held_as):
    """The command says why once, before it asks anything, and changes
    nothing. Saved and opened on its own, the series is as before."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, held_as, _plant_all)
    if command == "Calibrate pixel size":
        window.field.section.selected_traces = window.field.section.tracesAsList()[:1]
        window.checkActions()
        assert window.calibrate_act.isEnabled()
    before, asked = _everything(window), _asked(main_window_dialogs)
    if command in ANSWERS:
        main_window_dialogs.responses = [ANSWERS[command]]

    getattr(window, COMMANDS[command]).trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert _asked(main_window_dialogs) == asked
    assert _listed(window) == []
    assert _everything(window) == before
    assert _saved(window, tmp_path, "refused") == held


@pytest.mark.parametrize("command", list(COMMANDS))
def test_once_the_section_reads_again_the_series_wide_command_works(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        command):
    """The control: read again, the same action does its work on the
    section, with no held-copy notice."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, "shown", _plant_all)
    _read_again(window, unreadable)
    if command in ANSWERS:
        main_window_dialogs.responses = [ANSWERS[command]]
    if command == "Unhide all traces":
        window.hidealltraces_act.trigger()
        assert all(t.hidden for t in window.field.section.tracesAsList())
    if command == "Recolor all objects from palette":
        window.series.editObjectAttributes([MINE], color=(1, 2, 3))
        window.field.reload()
    if command == "Calibrate pixel size":
        _select_in_field(window, [MINE])
        window.checkActions()
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("2.0", True)))
    monkeypatch.setattr(QInputDialog, "getDouble", staticmethod(lambda *a, **k: (0.01, True)))
    mag = window.field.section.mag
    steps = len(window.field.series_states.undos)

    getattr(window, COMMANDS[command]).trigger()

    assert raised[1:] == []
    assert notices == []
    shown = window.field.section
    names = [t.name for t in shown.tracesAsList()]
    if command == "Repair self-crossing traces":
        assert "repaired_crossings_dialog" in _listed(window)
    elif command == "Duplicates":
        assert _listed(window) == ["duplicate_traces_dialog"]
    elif command == "Remove pixel-dust traces":
        assert _listed(window) == ["pixel_dust_dialog"]
    elif command == "Remove empty traces":
        assert "held_empty" not in names and MINE in names
    elif command == "Recolor all objects from palette":
        assert tuple(shown.contours[MINE][0].color) != (1, 2, 3)
        assert len(window.field.series_states.undos) == steps + 1
    elif "pixel" in command:
        assert shown.mag != mag
        assert len(window.field.series_states.undos) == steps + 1
    else:
        assert {t.hidden for t in shown.tracesAsList()} == {
            command == "Hide all traces"}
    for name in _listed(window):
        getattr(window, name).close()
    _saved(window, tmp_path, "done")
    assert raised[1:] == []


# Undo and Redo of a series-wide change made before the import


def _ztrace(window):
    """A series-wide step that touches no section: a z-trace of MINE."""
    _select_in_field(window, [MINE])
    count = len(window.field.series_states.undos)
    _menu_action(window, "csztrace_act").trigger()
    assert len(window.field.series_states.undos) == count + 1
    assert window.series.ztraces


def _hide(window):
    """A series-wide step on both sections, linked to a step on each."""
    _with_other(window)
    window.series.hideObjects([MINE, OTHER], True, window.field.series_states)
    window.field.reload()


STEPS = {"not linked": _ztrace, "linked": _hide}


def _done(window, tmp_path, label, step):
    """Whether the .jser saved now has the step."""
    saved = _saved(window, tmp_path, label)
    if step == "not linked":
        return bool(saved["ztraces"])
    first, second = sorted(saved["traces"])[:2]
    hidden = {t[1] for snum, name in ((first, MINE), (second, OTHER))
              for t in saved["traces"][snum] if t[0] == name}
    assert len(hidden) == 1
    return hidden.pop()


@HELD_AS
@pytest.mark.parametrize("step", list(STEPS))
@pytest.mark.parametrize("redo", [False, True], ids=["undo", "redo"])
def test_undo_of_a_series_wide_change_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        redo, step, held_as):
    """The step stays where it is, in memory and in the files, with one
    notice, and is taken once the section reads again. On the held copy a
    linked step is refused before the question of how far it reaches: neither
    answer could be done there. On another section "All sections" is refused."""
    first = sorted(window.series.sections)[0]

    def prepare(window):
        STEPS[step](window)
        if redo:
            main_window_dialogs.linked_undo_responses = ["all"]
            window.undo_act.trigger()

    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, held_as, prepare)
    act = window.redo_act if redo else window.undo_act
    window.checkActions()
    assert act.isEnabled()
    before, asked = _everything(window), _asked(main_window_dialogs)
    asks = step == "linked" and held_as == "kept"
    main_window_dialogs.linked_undo_responses = ["all"]

    act.trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert _asked(main_window_dialogs) == (*asked[:3], asked[3] + asks)
    assert _everything(window) == before
    assert _saved(window, tmp_path, "refused") == held
    assert _done(window, tmp_path, "still", step) is not redo

    # read again, the same step is taken, and the opposite one takes it back
    _read_again(window, unreadable)
    other = window.undo_act if redo else window.redo_act
    main_window_dialogs.linked_undo_responses = ["all"]
    act.trigger()
    assert _done(window, tmp_path, "taken", step) is redo
    main_window_dialogs.linked_undo_responses = ["all"]
    other.trigger()
    assert _done(window, tmp_path, "back", step) is not redo
    assert notices == [_notice(first)]
    assert raised[1:] == []


def test_only_this_section_still_works_beside_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path):
    """The held copy is the one kept, and the section shown reads: a linked
    Undo of "Only this section" is a step on the section shown alone."""
    raised, unreadable, held = _hold(window, monkeypatch, tmp_path, "kept", _hide)
    main_window_dialogs.linked_undo_responses = ["section"]

    window.undo_act.trigger()

    assert raised[1:] == []
    assert notices == []
    first, second = sorted(window.series.sections)[:2]
    saved = _saved(window, tmp_path, "section")["traces"]
    assert [t[1] for t in saved[second] if t[0] == OTHER] == [False]
    assert [t[1] for t in saved[first] if t[0] == MINE] == [True]


def _later_on_second(window):
    """A section step on the second section, after the series-wide step."""
    _, second = sorted(window.series.sections)[:2]
    _with_other(window)
    _ztrace(window)
    window.changeSection(second)
    _draw(window, LATER, offset=0.6)


def test_a_newer_step_on_the_section_shown_is_taken_beside_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path):
    """The held copy is the one kept. Undo takes back the trace drawn last on
    the section shown and says nothing; the next one is the series-wide step
    and is refused. Redo brings the trace back."""
    first, second = sorted(window.series.sections)[:2]

    def prepare(window):
        _later_on_second(window)
        window.changeSection(first)

    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, "kept", prepare)

    window.undo_act.trigger()
    assert notices == []
    assert LATER not in _held(window)[window.field.section.n]
    before = _everything(window)
    window.undo_act.trigger()
    assert notices == [_notice(first)]
    assert _everything(window) == before
    saved = _saved(window, tmp_path, "undone")
    assert LATER not in [t[0] for t in saved["traces"][second]]
    assert saved["ztraces"] == held["ztraces"] != {}

    window.redo_act.trigger()
    assert notices == [_notice(first)]
    assert _saved(window, tmp_path, "redone")["traces"] == held["traces"]
    assert raised[1:] == []


@pytest.mark.parametrize("step", ["undo", "redo", "redo with an older section step"])
def test_an_open_scissors_cut_beside_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, step):
    """A cut open on the section shown, the held copy kept, and a series-wide
    step next in line. Undo takes back the cut, a step on the section shown.
    Redo is refused before it backs the cut out: the cut is still open."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS

    first = sorted(window.series.sections)[0]
    redo = step != "undo"

    def prepare(window):
        if step == "redo with an older section step":
            _later_on_second(window)
            window.undo_act.trigger()
            assert LATER not in _held(window)[window.field.section.n]
        else:
            _with_other(window)
            _ztrace(window)
        if redo:
            window.undo_act.trigger()
            assert not window.series.ztraces
        window.changeSection(first)

    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, "kept", prepare)
    field = window.field
    pix = field.section_layer.traceToPix(field.section.contours[OTHER][0])
    _tool(window, SCISSORS, [pix[0]])
    assert field.is_scissoring and field.is_line_tracing
    stacks = _undo_stacks(window)

    (window.redo_act if redo else window.undo_act).trigger()

    assert raised[1:] == []
    assert _undo_stacks(window) == stacks
    assert notices == ([_notice(first)] if redo else [])
    assert (field.is_scissoring and field.is_line_tracing) is redo
    if redo:
        field.cancelOpenScissorsCut()
    assert _saved(window, tmp_path, "cut")["traces"] == held["traces"]


@pytest.mark.parametrize("answer", ["all", "section", "cancel"])
@pytest.mark.parametrize("kept", ["held", "read again"])
def test_a_linked_redo_with_a_cut_open_asks_before_it_changes_anything(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        kept, answer):
    """A partly edited cut open on the section shown, and a linked step to
    redo. Cancel, and "All sections" with the held copy kept, leave the cut
    as it was and save nothing. A Redo that is taken backs the cut out first,
    and the trace is whole again."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS

    first, second = sorted(window.series.sections)[:2]

    def prepare(window):
        _hide(window)
        main_window_dialogs.linked_undo_responses = ["all"]
        window.undo_act.trigger()

    raised, unreadable, held = _hold(
        window, monkeypatch, tmp_path, "kept", prepare)
    if kept == "read again":
        _read_again(window, unreadable)
        window.changeSection(second)
    field = window.field
    assert field.series_states.canUndo(redo=True) == (True, True, True)
    pix = field.section_layer.traceToPix(field.section.contours[OTHER][0])
    _tool(window, SCISSORS, [pix[0]])
    field.backspace()
    points = list(field.current_trace)
    assert field.is_scissoring and field.is_line_tracing and points
    before, prompts = _everything(window), main_window_dialogs.linked_undo_prompts
    saves = _spy_saves(window, monkeypatch)
    main_window_dialogs.linked_undo_responses = [answer]

    window.redo_act.trigger()

    refused = answer == "all" and kept == "held"
    assert raised[1:] == []
    assert main_window_dialogs.linked_undo_prompts == prompts + 1
    assert notices == ([_notice(first)] if refused else [])
    if refused or answer == "cancel":
        assert field.is_scissoring and field.is_line_tracing
        assert field.current_trace == points
        assert _everything(window) == before
        assert saves == []
        field.cancelOpenScissorsCut()
    else:
        assert not field.is_scissoring
        assert saves and not any(saves)
    saved = _saved(window, tmp_path, "cut")["traces"]
    hidden = {name: [t[1] for t in saved[snum] if t[0] == name]
              for snum, name in ((first, MINE), (second, OTHER))}
    taken = not refused and answer != "cancel"
    assert hidden == {OTHER: [taken], MINE: [taken and answer == "all"]}
    assert ([t[2] for t in saved[second] if t[0] == OTHER]
            == [t[2] for t in held["traces"][second] if t[0] == OTHER])


def test_a_refused_linked_undo_writes_no_unsaved_edit(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path):
    """The held copy kept, and an edit with no undo step not yet written.
    "All sections" is refused before the save."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold(window, monkeypatch, tmp_path, "kept", _hide)
    window.field.section.brightness += 5
    window.seriesModified(True)
    before = _everything(window)
    saves = _spy_saves(window, monkeypatch)
    main_window_dialogs.linked_undo_responses = ["all"]

    window.undo_act.trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert _everything(window) == before
    assert saves == []
