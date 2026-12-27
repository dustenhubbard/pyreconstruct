"""Undo takes back what its step changed, and nothing else on the section.

The first `Undo` on a section put back every contour as the section was before
its first step. A change with no undo step of its own, such as a script's, was
taken back with it, while the series data was measured again only for the
names the step changed. The Object List then named an object the section file
no longer had, or missed one it had, and `Delete` passed its traces over.

Each case reads the section files after Save, not only the list.
"""
import json
from collections import Counter

import pytest

from PyReconstruct.modules.backend.func.state_manager import SectionStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series
from PyReconstruct.modules.datatypes.trace import Trace
from tests import test_trace_import_rollback_gui as rollback
from tests.test_undo_object_followups import _draw, _object_list

window, store = rollback.window, rollback.store
pytestmark = pytest.mark.gui

SECTION, AWAY = 43, (60, 61)
DRAWN, OTHER, THIRD, NEW = "drawn_object", "other_object", "third_object", "new_name"


def _trace(name, at):
    trace = Trace(name, (0, 0, 255))
    trace.points = [(at, 1.0), (at + 1, 1.0), (at + 1, 2.0)]
    return trace


def _leave(window):
    """Two sections away: the window holds the last one shown in memory."""
    for snum in AWAY:
        window.changeSection(snum)
    window.saveAllData()


@pytest.fixture(autouse=True)
def _options_in_memory(request):
    """A test here sets auto-merge: keep that in a store of its own."""
    if "window" in request.fixturenames:
        request.getfixturevalue("local_series_settings")(request.getfixturevalue("window"))


@pytest.fixture
def series(store, window):
    """DRAWN, OTHER and THIRD on SECTION, two traces each, with no undo step."""
    series = window.series
    _leave(window)
    section = series.loadSection(SECTION)
    for i, name in enumerate((DRAWN, OTHER, THIRD)):
        section.addTrace(_trace(name, 1.0 + i))
        section.addTrace(_trace(name, 5.0 + i))
    section.save()
    window.saveAllData()
    window.changeSection(SECTION)
    return series


def _file(series, snum=SECTION):
    """{name: its rows, sorted} in the section file."""
    with open(series.loadSection(snum).filepath, encoding="utf-8") as f:
        contours = json.load(f)["contours"]
    return {n: sorted(map(json.dumps, rows)) for n, rows in contours.items() if rows}


def _counts(rows):
    return {name: len(r) for name, r in rows.items()}


def _listed(series, snum=SECTION):
    """{name: how many traces} the series data has on the section."""
    return {
        name: len(data.traces[snum])
        for name, data in series.data["objects"].items() if snum in data.traces
    }


# What a script does to OTHER on a section that is not shown


def _rename(section):
    section.editTraceAttributes(list(section.contours[OTHER]), NEW, None, None, None)


def _onto(section):
    section.editTraceAttributes(list(section.contours[OTHER]), DRAWN, None, None, None)


def _move(section):
    section.selected_traces = list(section.contours[OTHER])
    section.translateTraces(0.5, 0.5)


def _add(section):
    section.addTrace(_trace(OTHER, 9.0))


def _addNew(section):
    section.addTrace(_trace(NEW, 9.0))


def _delete(section):
    section.deleteTraces(list(section.contours[OTHER]))


SCRIPTS = [_rename, _move, _add, _addNew, _delete]


def _script(window, change):
    """Run change on SECTION from another section, and come back."""
    _leave(window)
    section = window.series.loadSection(SECTION)
    change(section)
    section.save()
    window.saveAllData()
    window.changeSection(SECTION)


def _edits(window):
    """Ways for a step to change DRAWN."""
    field = window.field

    def on(command, *args, **kwargs):
        def run():
            field.section.selected_traces = list(field.section.contours[DRAWN])
            command(*args, **kwargs)
        return run

    return {
        "draw": lambda: _draw(window, DRAWN), "move": on(field.translate, 0.5, 0.5),
        "delete": on(field.deleteTraces), "hide": on(field.hideTraces),
        "smooth": on(field.smoothTraces),
    }


def _undo(window, redo=False):
    window.undo(redo=redo)
    window.saveAllData()


def _checkWhole(window, expected):
    """The file has expected, the series data lists exactly that, and both
    are the same in the series opened again."""
    assert _file(window.series) == expected
    assert _listed(window.series) == _counts(expected)
    window.series.saveJser()
    with Series.openJser(window.series.jser_fp, progress=NullProgressReporter) as opened:
        assert _file(opened) == expected
        assert _listed(opened) == _counts(expected)


@pytest.mark.parametrize("change", SCRIPTS, ids=lambda f: f.__name__[1:])
@pytest.mark.parametrize("edit", ["draw", "move", "delete", "hide", "smooth"])
def test_the_first_undo_leaves_a_script_change(
        window, series, main_window_dialogs, edit, change):
    before = _file(series)
    _edits(window)[edit]()
    _script(window, change)
    after = _file(series)
    expected = {**after, DRAWN: before[DRAWN]}
    assert expected != before

    _undo(window)
    _checkWhole(window, expected)
    _undo(window, redo=True)
    _checkWhole(window, after)
    _undo(window)
    _checkWhole(window, expected)

    # Delete finds every trace the section has
    names = [n for n in (DRAWN, OTHER, THIRD, NEW) if n in expected]
    series.deleteObjects(names)
    assert not set(names) & _file(series).keys()
    assert not set(names) & series.data["objects"].keys()


def test_the_object_list_names_what_the_file_has(
        window, series, main_window_dialogs, monkeypatch):
    table = _object_list(window, monkeypatch, [NEW])
    _draw(window, DRAWN)
    _script(window, _rename)
    _undo(window)
    window.field.table_manager.updateObjects([OTHER, NEW, DRAWN])
    rows = {n: table.model.rowOf(n)[1] for n in (DRAWN, OTHER, THIRD, NEW)}
    assert rows == {DRAWN: True, OTHER: False, THIRD: True, NEW: True}
    assert {n: n in _file(series) for n in rows} == rows

    window.field.deleteObjects()
    window.saveAllData()
    assert NEW not in _file(series)


def test_undo_of_an_object_command_leaves_a_script_change(
        window, series, main_window_dialogs):
    """The same after a command on several objects over the whole series."""
    before = _file(series)
    _leave(window)
    series.editObjectAttributes(
        [DRAWN, THIRD], color=(9, 8, 7), series_states=window.field.series_states
    )
    _script(window, _rename)
    after = _file(series)

    main_window_dialogs.linked_undo_responses = ["all"]
    _undo(window)
    expected = {**after, DRAWN: before[DRAWN], THIRD: before[THIRD]}
    assert OTHER not in expected and expected[THIRD] != after[THIRD]
    _checkWhole(window, expected)


# A script that puts traces into the object the step changes. That object goes
# back to the first state, so the traces have to go back under their own name


def _swap(section):
    """OTHER and DRAWN trade names."""
    old = {n: list(section.contours.get(n, ())) for n in (DRAWN, OTHER)}
    section.editTraceAttributes(old[DRAWN], OTHER, None, None, None)
    section.editTraceAttributes(old[OTHER], DRAWN, None, None, None)


@pytest.mark.parametrize("change", [_onto, _swap], ids=lambda f: f.__name__[1:])
@pytest.mark.parametrize("edit", ["draw", "move", "delete", "hide", "smooth"])
@pytest.mark.parametrize("order", ["script first", "step first"])
def test_undo_keeps_traces_a_script_put_into_the_object(
        window, series, main_window_dialogs, change, edit, order):
    before, steps = _file(series), [
        lambda: _script(window, change), _edits(window)[edit]
    ]
    for step in steps if order == "script first" else reversed(steps):
        step()
    for _ in range(2):
        _undo(window)
        assert _file(series)[OTHER] == before[OTHER]
        _checkWhole(window, before)
        _undo(window, redo=True)
        assert _listed(series) == _counts(_file(series))


@pytest.mark.parametrize("edit", ["draw", "delete"])
def test_undo_follows_traces_a_script_passed_on(
        window, series, main_window_dialogs, edit):
    """OTHER's traces went into the drawn object, and THIRD's into OTHER."""
    before = _file(series)
    _edits(window)[edit]()

    def change(section):
        third = list(section.contours[THIRD])
        _onto(section)
        section.editTraceAttributes(third, OTHER, None, None, None)

    _script(window, change)
    _undo(window)
    _checkWhole(window, before)


def test_undo_puts_back_only_the_name_whose_traces_the_object_took(
        window, series, main_window_dialogs):
    before = _file(series)
    _draw(window, DRAWN)

    def change(section):
        _onto(section)
        section.deleteTraces(list(section.contours[THIRD]))

    _script(window, change)
    _undo(window)
    _checkWhole(window, {n: rows for n, rows in before.items() if n != THIRD})


@pytest.mark.parametrize("edit", ["draw", "move", "delete", "hide", "smooth"])
def test_the_first_undo_leaves_a_rename_made_before_the_step(
        window, series, main_window_dialogs, edit):
    _script(window, _rename)
    after = _file(series)
    assert OTHER not in after
    _edits(window)[edit]()
    _undo(window)
    _checkWhole(window, after)


@pytest.mark.parametrize("merge", [False, True], ids=["draw", "draw and merge"])
def test_the_first_undo_leaves_a_change_made_before_the_step(
        window, series, main_window_dialogs, merge):
    """A script that only took traces away put none into the object."""
    _script(window, _delete)
    after = _file(series)
    assert OTHER not in after
    if merge:  # one gesture and one step: the draw, then the merge into a trace
        field = window.field
        series.setOption("auto_merge", True)
        series.setOption("auto_merge_selected_only", False)
        field.setTracingTrace(_trace(DRAWN, 1.0))
        overlapping = [(1.2, 0.9), (1.9, 0.9), (1.9, 1.6)]
        field.newTrace([field.section.tform.map(*p) for p in overlapping],
                       field.tracing_trace, points_as_pix=False, reduce_points=False)
        field.autoMerge()
        assert len(field.section.contours[DRAWN]) == 2
    else:
        _draw(window, DRAWN)
    _undo(window)
    _checkWhole(window, after)


# What the first Undo did right stays


def test_the_order_of_names_after_the_first_undo(window, series, main_window_dialogs):
    """Undo of a deleted object puts it back in its place, not at the end,
    also when the section was read again since and no longer has the name."""
    names = list(window.field.section.contours)
    assert names.index(DRAWN) < names.index(OTHER) < names.index(THIRD)
    window.field.section.selected_traces = list(window.field.section.contours[DRAWN])
    window.field.deleteTraces()
    _script(window, lambda section: None)
    assert DRAWN not in window.field.section.contours
    window.undo()
    assert list(window.field.section.contours) == sorted(names)
    window.saveAllData()
    assert list(_file(series)) == sorted(names)


def test_the_first_undo_leaves_no_empty_name(window, series, main_window_dialogs):
    _draw(window, NEW)
    window.undo()
    assert NEW not in window.field.section.contours
    assert all(len(c) for c in window.field.section.contours.values())


def test_a_step_of_two_merged_parts_takes_back_both(real_series):
    """A part folded into the step before it adds its names to the step's."""
    section = real_series.loadSection(SECTION)
    states = SectionStates(section, real_series)
    whole = {n: len(c) for n, c in section.contours.items()}
    for name, merge in ((DRAWN, False), (OTHER, True)):
        section.addTrace(_trace(name, 1.0))
        states.addState(section, real_series, merge=merge)
        section.clearTracking()

    states.undoState(section, real_series)
    assert {n: len(c) for n, c in section.contours.items()} == whole
    states.redoState(section, real_series)
    assert len(section.contours[DRAWN]) == len(section.contours[OTHER]) == 1


# A visit to an import-conflict flag hides traces and names none in a step


def _hidden(window):
    return {
        n: Counter(t.hidden for t in c) for n, c in window.field.section.contours.items()
    }


def _visit(window, name):
    flag = Flag(f"import-conflict_{name}", 1, 1, SECTION, (255, 0, 0))
    _script(window, lambda section: section.addFlag(flag))
    window.setToFlag(flag)
    assert _hidden(window)[name] == {False: len(window.field.section.contours[name])}
    assert _hidden(window)[THIRD] == {True: 2}


def test_the_first_undo_shows_the_traces_a_flag_visit_hid(
        window, series, main_window_dialogs):
    shown, before = _hidden(window), _file(series)
    _visit(window, OTHER)
    _draw(window, DRAWN)
    _undo(window)
    assert _hidden(window) == shown
    window.field.section._assertColumnsMatchObjectModel("after Undo")
    _checkWhole(window, before)


def test_the_first_undo_shows_them_beside_a_script_change(
        window, series, main_window_dialogs):
    """A trace a script added there keeps the visibility the script gave it."""
    def addHidden(section):
        section.addTrace(_trace(THIRD, 9.0))
        section.setTraceAttribute(section.contours[THIRD][-1], "hidden", True)

    before = _file(series)
    _visit(window, OTHER)
    _draw(window, DRAWN)
    _script(window, addHidden)
    added = {row for row in _file(series)[THIRD] if row.startswith("[[9.0")}
    assert len(added) == 1
    _undo(window)
    _checkWhole(window, {**before, THIRD: sorted([*before[THIRD], *added])})


def test_two_equal_traces_keep_which_one_is_hidden(real_series):
    """Equal but for `hidden`: Undo shows the one that was shown."""
    section = real_series.loadSection(SECTION)
    for hidden in (False, True):
        section.addTrace(_trace(OTHER, 3.0))
        section.setTraceAttribute(section.contours[OTHER][-1], "hidden", hidden)
    section.save()
    section.clearTracking()
    states = SectionStates(section, real_series)
    first, _ = section.contours[OTHER]
    section.setTraceAttribute(first, "hidden", True, mark=False)
    section.addTrace(_trace(DRAWN, 1.0))
    states.addState(section, real_series)
    assert states.current_state.getModifiedContours() == {DRAWN}

    states.undoState(section, real_series)
    assert [t.hidden for t in section.contours[OTHER]] == [False, True]
