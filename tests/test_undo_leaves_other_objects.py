"""Undo takes back what its step changed, and no trace is lost or doubled.

The first `Undo` on a section put back every contour as the section was before
its first step. A change with no undo step of its own, such as a script's, was
taken back with it, while the series data was measured again only for the
names the step changed. The Object List then named an object the section file
no longer had, or missed one it had, and `Delete` passed its traces over.

A rename or another edit of the other objects now stays. When a script deleted
a trace, or moved one into or out of the object the step changed, the first
`Undo` puts the whole section back, as before, and the list follows.

Each case reads the section files after Save, not only the list.
"""
import json
from collections import Counter

import pytest

from PyReconstruct.modules.backend.func.state_manager import SectionStates, SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Flag, Series
from PyReconstruct.modules.datatypes.trace import Trace
from PyReconstruct.modules.datatypes.ztrace import Ztrace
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


def _split(section):
    section.editTraceAttributes(section.contours[OTHER][:1], NEW, None, None, None)


def _smooth(section):
    for trace in section.contours[OTHER]:
        section.setTraceGeometry(trace, [*trace.points, (trace.points[0][0], 1.5)])


def _recolor(section):
    section.editTraceAttributes(
        list(section.contours[OTHER]), None, (9, 8, 7), {"seen"}, None)


SCRIPTS = [_rename, _split, _move, _smooth, _recolor, _add, _addNew]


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


@pytest.mark.parametrize("edit", ["draw", "delete"])
@pytest.mark.parametrize("order", ["script first", "step first"])
def test_a_deleted_trace_comes_back_with_the_section(
        window, series, main_window_dialogs, edit, order):
    """Nothing tells a trace a script deleted from one it moved away."""
    before = _file(series)

    def change(section):
        _delete(section)
        section.editTraceAttributes(
            list(section.contours[THIRD]), NEW, None, None, None)

    steps = [lambda: _script(window, change), _edits(window)[edit]]
    for step in steps if order == "script first" else reversed(steps):
        step()
    assert not {OTHER, THIRD} & _file(series).keys()
    _undo(window)
    _checkWhole(window, before)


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


@pytest.mark.parametrize("edit", ["draw", "move", "delete", "hide", "smooth"])
def test_the_first_undo_leaves_a_rename_made_before_the_step(
        window, series, main_window_dialogs, edit):
    _script(window, _rename)
    after = _file(series)
    assert OTHER not in after
    _edits(window)[edit]()
    _undo(window)
    _checkWhole(window, after)


def test_the_first_undo_leaves_a_rename_made_before_a_draw_and_its_merge(
        window, series, main_window_dialogs):
    """One gesture and one step: the draw, then the merge into a trace."""
    _script(window, _rename)
    after = _file(series)
    field = window.field
    series.setOption("auto_merge", True)
    series.setOption("auto_merge_selected_only", False)
    field.setTracingTrace(_trace(DRAWN, 1.0))
    overlapping = [(1.2, 0.9), (1.9, 0.9), (1.9, 1.6)]
    field.newTrace([field.section.tform.map(*p) for p in overlapping],
                   field.tracing_trace, points_as_pix=False, reduce_points=False)
    field.autoMerge()
    assert len(field.section.contours[DRAWN]) == 2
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


@pytest.mark.parametrize("whole", [False, True], ids=["others stay", "whole section"])
def test_undo_logs_no_edit_of_a_trace_it_shows_again(tagged, whole):
    """The list follows, but the history names only what Undo changed."""
    def logged():
        return [log.obj_name for log in tagged.series.getFullHistory().all_logs]

    tagged.section.setTraceAttribute(tagged.section.contours["CC"][0], "hidden", True)
    tagged.reload()
    tagged.series.data.updateSection(tagged.section, update_traces=True)
    tagged.listed()
    tagged.edit("AA")
    if whole:
        tagged.script(("bc", "AA"))
    before = logged()
    tagged.undo()
    tagged.check(tagged.first)
    assert not tagged.section.contours["CC"][0].hidden
    named = set((Counter(logged()) - Counter(before)).keys())
    assert named <= ({"AA", "BB"} if whole else {"AA"})


# Two equal traces, one hidden and one shown, and a script deletes the shown one


def test_a_hidden_trace_stays_hidden_when_its_equal_is_gone(tagged):
    section = tagged.section
    for hidden in (False, True):
        section.addTrace(tagged.trace("EE", 6.0, "e"))
        section.setTraceAttribute(section.contours["EE"][-1], "hidden", hidden)
    tagged.start()
    for step in (("DD",), "script", ("AA",)):  # the last undo puts all back
        if step == "script":
            section = tagged.section
            section.deleteTraces(section.contours["EE"][:1])
            tagged.reload()
        else:
            tagged.edit(*step)
    tagged.undo()
    assert [t.hidden for t in tagged.section.contours["EE"]] == [True]
    tagged.undo()
    assert [t.hidden for t in tagged.section.contours["EE"]] == [False, True]
    tagged.check(tagged.first)


def test_equal_traces_are_left_as_they_are_when_their_number_changed(tagged):
    """With no trace gone, the others stay: a copy of a hidden trace that a
    script added is not shown, and the hidden one is not either."""
    section = tagged.section
    section.addTrace(tagged.trace("EE", 6.0, "e"))
    tagged.start()
    tagged.edit("AA")
    section = tagged.section
    section.addTrace(tagged.trace("EE", 6.0, "e"))
    for trace in section.contours["EE"]:
        section.setTraceAttribute(trace, "hidden", True)
    tagged.reload()
    tagged.undo()
    assert [t.hidden for t in tagged.section.contours["EE"]] == [True, True]
    tagged.check({**tagged.first, "EE": tagged.file()["EE"]})


# Traces told apart by their tags. AA has a, BB has b and c, CC has d, and each
# new trace takes the next letter


class Tagged:
    """A section, its undo steps, and scripts that change it with no step.

    Each trace is known by its tag, or when `alike`, where no trace has a tag,
    by the height of its outline."""

    def __init__(self, series, alike=False):
        self.series, self.alike = series, alike
        series.current_section = SECTION
        series.setProgressReporter(NullProgressReporter)
        self.section = series.loadSection(SECTION)
        for name, at, tag in (
            ("AA", 1.0, "a"), ("BB", 2.0, "b"), ("BB", 3.0, "c"), ("CC", 4.0, "d")
        ):
            self.section.addTrace(self.trace(name, at, tag))
        self.start()

    def trace(self, name, at, tag):
        trace = _trace(name, at)
        if self.alike:
            (x0, y0), (x1, y1), (x2, y2) = trace.points
            trace.points = [(x0, y0), (x1, y1), (x2, y2 + ord(tag) / 1000)]
        else:
            trace.tags = {tag}
        return trace

    def tags(self, trace):
        if not self.alike:
            return trace.tags
        if len(trace.points) != 3:  # one of the section's own
            return set()
        code = round((trace.points[2][1] - trace.points[0][1] - 1) * 1000)
        return {chr(code)} if ord("a") <= code <= ord("z") else set()

    def start(self):
        self.reload()
        self.states = SeriesStates(self.series)
        self.states[self.section]
        self.letters = iter("efghijklmnopqrstuvwxyz")
        self.first = self.file()

    def reload(self):
        """As the next visit reads the section."""
        self.section.save()
        self.section = self.series.loadSection(SECTION)

    def file(self):
        return _file(self.series)

    def edit(self, name):
        """A step that draws one trace."""
        self.section.addTrace(self.trace(name, 9.0, next(self.letters)))
        self.states.commitSection(self.section)
        self.reload()

    def script(self, *moves):
        """Each move is the tags, the name they go to, or None to delete them,
        and True to shift them too. A new tag is a new trace."""
        section = self.section
        for tags, name, *shift in moves:
            traces = [t for t in section.tracesAsList() if self.tags(t) & set(tags)]
            if not traces:
                section.addTrace(self.trace(name, 7.0, tags))
            elif name is None:
                section.deleteTraces(traces)
            else:
                if shift:
                    section.selected_traces = list(traces)
                    section.translateTraces(0.25, 0.25)
                section.editTraceAttributes(traces, name, None, None, None)
        self.reload()

    def undo(self, redo=False):
        assert self.states.canUndo(redo=redo)[1]
        self.states.undoSection(self.section, redo=redo)
        self.listed()  # right away, as a save measures the section again
        self.reload()
        self.listed()

    def run(self, steps):
        for step in steps:
            if step in ("undo", "redo"):
                self.undo(redo=step == "redo")
            elif isinstance(step, str):
                self.edit(step)
            else:
                self.script(*step)

    def listed(self):
        """The Object List's data has the traces of the section, by tag."""
        def tags(contours):
            return {
                n: sorted((sorted(t.tags), t.hidden) for t in traces)
                for n, traces in contours.items() if len(traces)
            }
        assert tags({
            n: data.traces[SECTION]
            for n, data in self.series.data["objects"].items() if SECTION in data.traces
        }) == tags(self.section.contours)

    def check(self, expected):
        """The file has exactly these rows, and so has the series opened again."""
        assert self.file() == expected
        self.listed()
        self.series.saveJser()
        with Series.openJser(self.series.jser_fp, progress=NullProgressReporter) as opened:
            assert _file(opened) == expected
            assert _listed(opened) == _counts(expected)


@pytest.fixture
def tagged(store, real_series):
    return Tagged(real_series)


@pytest.fixture(params=[False, True], ids=["tagged", "alike"])
def either(store, real_series, request):
    return Tagged(real_series, request.param)


ONTO = [("bc", "AA")]
WHOLE = {
    # a script moves BB's traces into AA before the step, and a later step is undone
    "before, then a later step": [ONTO, "AA", "DD", "undo"],
    # it shifts them as well
    "shifted": ["AA", [("bc", "AA", True)]],
    # one into AA and one into DD
    "divided": ["AA", [("b", "AA"), ("c", "DD")]],
    # an equal outline elsewhere
    "equal outline": ["AA", [("b", "AA")], "refill b"],
    # with an unrelated deletion
    "with a deletion": [ONTO, "AA", [("d", None)]],
    # the undo of a later step drops the moved traces
    "dropped by a later step": ["EE", ONTO, "AA", "undo"],
    "dropped by a later step on AA": ["AA", ONTO, "AA", "undo"],
    "dropped, then a new step": ["EE", ONTO, "AA", "undo", "CC", "undo"],
    "dropped, then a new step on AA": ["EE", ONTO, "AA", "undo", "AA", "undo"],
    # and BB has new traces in their place, so its count is as before
    "shifted before, refilled": [[("b", "AA", True), ("x", "BB")], "AA"],
    "shifted, refilled, dropped": ["EE", [("b", "AA", True), ("x", "BB")], "AA", "undo"],
    # AA itself renamed
    "renamed after": ["AA", [("ae", "ZZ")]],
    "renamed and shifted before": [[("a", "ZZ", True)], "AA"],
    "renamed before a later step": ["EE", [("a", "ZZ", True)], "AA", "undo"],
    "renamed after a later step": ["EE", "AA", [("af", "ZZ")], "undo"],
    # AA and BB trade traces, shifted
    "traded": [[("a", "BB", True), ("b", "AA", True)], "AA"],
    # with a deletion in an object that other traces moved into
    "with a deletion, filled": [[("d", None), ("bc", "CC")], "AA"],
    # a trace of the step's object is replaced by a new one, before the step
    "replaced before": [[("a", "CC", True), ("x", "AA")], "AA"],
    "replaced before, others renamed": [[("d", "AA"), ("x", "CC")], "CC", [("bc", "ZZ")]],
    # before a later step, whose Undo then has no traces to go back to
    "replaced before a later step": ["EE", [("b", "AA", True), ("x", "BB")], "BB", [("a", None)], "undo"],
    "renamed, then drawn again": ["EE", [("d", "ZZ")], [("x", "CC")], "CC", "undo"],
    # the script runs between Undo and Redo
    "before a redo": ["AA", "undo", [("b", "AA", True), ("x", "BB")], "redo"],
}


@pytest.mark.parametrize("case", WHOLE)
def test_the_first_undo_puts_the_section_back_when_traces_moved(either, case):
    for step in WHOLE[case]:
        if step == "refill b":
            copy = either.trace("CC", 2.0, "f")
            either.section.addTrace(copy)
            either.reload()
        else:
            either.run([step])
    assert either.file() != either.first
    either.undo()
    either.check(either.first)


STAY = {
    "rename": [("bc", "NEW")], "split": [("b", "BB_1"), ("c", "BB_2")],
    "into another": [("bc", "CC")], "shift": [("bc", "BB", True)],
    "add": [("x", "BB")], "add new": [("x", "NEW")],
}


@pytest.mark.parametrize("change", STAY)
@pytest.mark.parametrize("steps", [1, 3])
def test_a_change_of_another_object_stays_through_every_step(either, change, steps):
    for i in range(steps):
        either.edit("AA")
        if i == 0:
            either.script(*STAY[change])
    after = either.file()
    expected = {**after, "AA": either.first["AA"]}
    for _ in range(2):
        either.run(["undo"] * steps)
        either.check(expected)
        either.run(["redo"] * steps)
        either.check(after)


@pytest.mark.parametrize("before", [True, False], ids=["before the step", "after it"])
@pytest.mark.parametrize("change", ["rename", "split", "into another"])
def test_a_rename_stays_when_a_script_drew_on_the_steps_object_too(either, before, change):
    """All traces of the others are there once, under their new names, so AA
    can go back alone, whatever the script did to it."""
    script = [*STAY[change], ("x", "AA")]
    either.run([script, "AA"] if before else ["AA", script])
    expected = {**either.file(), "AA": either.first["AA"]}
    either.undo()
    either.check(expected)


@pytest.mark.parametrize("change", ["rename", "split", "shift"])
@pytest.mark.parametrize("step", ["draws", "deletes"])
def test_a_change_stays_when_the_steps_own_trace_was_gone_before_it(either, change, step):
    """As after a Delete whose write failed once the file was replaced: CC's
    trace is gone with no step, and a step on CC follows. Undo brings the trace
    back, which is in no other object, so the change to BB stays."""
    either.script(*STAY[change])
    kept = either.file()
    either.script(("d", None))
    if step == "draws":
        either.edit("CC")
    else:
        either.section.modified_contours.add("CC")
        either.states.commitSection(either.section)
        either.reload()
    done = either.file()
    for _ in range(3):
        either.undo()
        either.check(kept)
        either.undo(redo=True)
        either.check(done)


def _delete_step(on, name):
    on.section.deleteTraces(list(on.section.contours[name]))
    on.states.commitSection(on.section)
    on.reload()


def test_the_first_undo_doubles_no_trace_a_script_drew_again(either):
    """A step deletes AA's trace and a script draws it on BB: it may be the
    same trace, so Undo does not leave it in both."""
    _delete_step(either, "AA")
    either.section.addTrace(either.trace("BB", 1.0, "a"))
    either.reload()
    either.undo()
    either.check(either.first)


def test_the_first_undo_brings_back_a_trace_replaced_by_another(tagged):
    """CC has as many traces as before, but not the one it had."""
    tagged.run(["AA", [("d", None), ("x", "CC")], "undo"])
    tagged.check(tagged.first)


def test_a_change_after_a_redo_stays_too(either):
    """The step's own trace was gone before it, and Undo brought it back: its
    Redo starts from there, and is no sign that a script moved a trace."""
    either.run([STAY["rename"], [("d", None)], "CC", "undo", "redo", STAY["add"]])
    expected = {**either.file(), "CC": either.first["CC"]}
    either.undo()
    either.check(expected)


def test_a_change_stays_after_steps_that_open_and_close_a_trace(either):
    """A step that edits a trace in place is compared with what it met."""
    for closed in (False, True, False):
        section = either.section
        section.closeTraces(list(section.contours["AA"]), closed)
        either.states.commitSection(section)
    either.reload()
    either.script(*STAY["shift"])
    expected = {**either.file(), "AA": either.first["AA"]}
    either.run(["undo"] * 3)
    either.check(expected)


def test_a_change_stays_once_an_undo_put_the_section_back(either):
    """A script moved traces around an earlier step. That is over then."""
    either.run(["EE", ONTO, "AA", "undo", "undo"])
    either.check(either.first)
    either.run(["AA", STAY["shift"]])
    expected = {**either.file(), "AA": either.first["AA"]}
    either.undo()
    either.check(expected)


def test_an_object_an_undo_kept_keeps_its_id(tagged):
    """A later step deletes it: Undo brings back the object, not a new one."""
    ids = tagged.series.data.object_ids
    tagged.run([STAY["rename"], "AA", "undo"])
    before = ids.peek(SECTION, "NEW")
    _delete_step(tagged, "NEW")
    tagged.undo()
    assert before and ids.peek(SECTION, "NEW") == before


@pytest.mark.parametrize("between", [["undo"], ["undo", "redo"]], ids=["undone", "redone"])
def test_later_steps_go_back_to_the_change_an_undo_kept(either, between):
    """BB's traces are in CC when the first Undo keeps them there. A step that
    draws on CC then goes back to that CC, not to the CC of the start."""
    either.run([[("bc", "CC")], "AA", *between])
    kept = either.file()
    either.run(["CC", "undo"])
    either.check(kept)
    either.run(["redo", "undo", *["undo"] * between.count("redo")])
    either.check({**kept, "AA": either.first["AA"]})


# Two parts folded into one step: its Undo restores what the first part met


@pytest.mark.parametrize("later", [False, True], ids=["first step", "later step"])
def test_undo_of_two_merged_parts_brings_back_the_whole_object(tagged, later):
    """The first part deletes AA, with everything the object carried."""
    series = tagged.series
    pin = next(a for a in series.alignments if a != series.alignment)
    series.setAttr("AA", "comment", "remember")
    series.setAttr("AA", "3D_mode", "spheres")
    series.setAttr("AA", "alignment", pin)
    series.object_groups.add("g", "AA")
    series.groups_visibility["g"] = False
    series.setObjHosts(["AA"], ["CC"])
    if later:
        tagged.edit("EE")

    def carried():
        return [
            series.getAttr("AA", "comment"), series.getAttr("AA", "3D_mode"),
            series.getAttr("AA", "alignment"), sorted(series.object_groups.getObjectGroups("AA")),
            series.groups_visibility.get("g"), series.getObjHosts("AA"),
            series.data.object_ids.peek(SECTION, "AA"),
        ]

    before, rows = carried(), tagged.file()
    for merge in (False, True):
        section = tagged.section
        if merge:
            section.addTrace(tagged.trace("BB", 9.0, "z"))
        else:
            section.deleteTraces(list(section.contours["AA"]))
        tagged.states.commitSection(section, merge=merge)
    # a group of that name was emptied elsewhere since, when it was shown
    series.emptied_group_viz["g"] = True
    for _ in range(2):
        tagged.undo()
        assert carried() == before
        tagged.check(rows)
        tagged.undo(redo=True)
        assert "AA" not in tagged.file() and "g" not in series.groups_visibility


@pytest.mark.parametrize("later", [False, True], ids=["first step", "later step"])
def test_undo_of_two_merged_parts_keeps_the_id_a_host_had(tagged, later):
    """The first part draws KK, which the host tree knew without traces."""
    series, ids = tagged.series, tagged.series.data.object_ids
    if later:
        tagged.edit("EE")
    ids.ensure(SECTION, "KK")
    series.host_tree.add("CC", ["KK"])
    ids.drop(SECTION, "KK", keep=True)
    kept = series.host_tree.keptIds("KK")
    assert kept and series.getObjHosts("CC") == ["KK"]
    for name in ("KK", "BB"):
        tagged.section.addTrace(tagged.trace(name, 9.0, "z"))
        tagged.states.commitSection(tagged.section, merge=name == "BB")
    for _ in range(2):
        tagged.undo()
        assert series.host_tree.keptIds("KK") == kept
        assert series.getObjHosts("CC") == ["KK"]
        tagged.undo(redo=True)
        assert series.getObjHosts("CC") == ["KK"]
        assert ids.peek(SECTION, "KK") in kept


def test_undo_of_two_merged_parts_puts_a_ztrace_back(tagged):
    """Each part moves its point: it goes back to where the first one met it."""
    series, section = tagged.series, tagged.section
    series.ztraces["zt"] = Ztrace("zt", (255, 0, 0), [(1.0, 1.0, SECTION)])
    tagged.start()
    before, section = list(series.ztraces["zt"].points), tagged.section
    for merge in (False, True):
        section.addTrace(tagged.trace("AA", 9.0, "z"))
        section.selected_traces, section.selected_ztraces = [], [(series.ztraces["zt"], 0)]
        section.translateTraces(0.5, 0.5)
        series.modified_ztraces.add("zt")
        tagged.states.commitSection(section, merge=merge)
    assert series.ztraces["zt"].points != before
    tagged.undo()
    assert series.ztraces["zt"].points == before


@pytest.mark.parametrize("again", [False, True], ids=["right away", "after another step"])
@pytest.mark.parametrize("before", [True, False], ids=["before the step", "after it"])
def test_undo_of_two_merged_parts_loses_and_doubles_no_trace_a_script_moved(
        tagged, before, again):
    """A script moves BB's traces into AA, or AA's away, around a later step
    whose first part drew on AA. Its Undo leaves AA as it is then."""
    tagged.edit("EE")
    if before:
        tagged.script(("bc", "AA"))
    for name in ("AA", "CC"):
        tagged.section.addTrace(tagged.trace(name, 9.0, "z"))
        tagged.states.commitSection(tagged.section, merge=name == "CC")
    tagged.reload()
    if again:
        tagged.run(["DD", "undo"])
    if not before:
        tagged.script(("a", "NEW"))
    now = tagged.file()
    tagged.undo()
    tagged.check({**now, "CC": tagged.first["CC"]})
    tagged.undo()
    tagged.check(tagged.first)


def test_redo_of_two_merged_parts_doubles_no_trace_a_script_moved(tagged):
    """A script moved BB's traces into AA before a step whose first part drew
    on AA. Undo puts the section back, so its Redo leaves AA as it is then."""
    tagged.script(("bc", "AA"))
    for name in ("AA", "CC"):
        tagged.section.addTrace(tagged.trace(name, 9.0, "z"))
        tagged.states.commitSection(tagged.section, merge=name == "CC")
    tagged.reload()
    drawn = tagged.file()["CC"]
    tagged.undo()
    tagged.check(tagged.first)
    tagged.undo(redo=True)
    tagged.check({**tagged.first, "CC": drawn})
    tagged.undo()
    tagged.check(tagged.first)
