"""An object keeps its attributes until its traces are gone from every file.

A save that deletes an object's last trace also ends the object: its comment,
groups, hosts, 3D settings, alignment and history go. That happened before the
section file was written, so a write that failed left the trace in the file
and lost the rest, and the list of the object's sections no longer named the
section, so deleting the object again passed it over.

`_onFile` reads the section files, not the list.
"""
import builtins
import errno
import json
from contextlib import contextmanager

import pytest

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series, log
from PyReconstruct.modules.datatypes.series_data import SeriesData
from PyReconstruct.modules.datatypes.trace import Trace
from tests import test_trace_import_rollback_gui as rollback

window, store = rollback.window, rollback.store
pytestmark = pytest.mark.gui

# on sections 40 to 46 of the fixture's 198
OBJECT = "d03p12"
HOLDING = list(range(40, 47))
# on 43 and 46, so that its last section is OBJECT's last too
SECOND, SECOND_ON = "second_object", [43, 46]
LOCKED, HOST, GROUP = "locked_object", "host_object", "kept_group"


def _add(series, name, snums):
    for n in snums:
        section = series.loadSection(n)
        trace = Trace(name, (0, 0, 255))
        trace.points = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]
        section.addTrace(trace)
        section.save()


@pytest.fixture
def series(store, window):
    """OBJECT and SECOND with everything an object can carry, beside a locked
    object that shares their sections and a host."""
    series = window.series
    _add(series, SECOND, SECOND_ON)
    _add(series, LOCKED, HOLDING)
    _add(series, HOST, [10])
    pin = next(a for a in series.alignments if a != series.alignment)
    for name in (OBJECT, SECOND, LOCKED):
        series.setAttr(name, "comment", f"comment of {name}")
        series.setAttr(name, "3D_mode", "spheres")
        series.setAttr(name, "3D_opacity", 0.3)
        series.setAttr(name, "alignment", pin)
        series.object_groups.add(GROUP, name)
        series.setObjHosts([name], [HOST])
        series.addLog(name, None, "Modify object")
    series.setAttr(LOCKED, "locked", True)
    window.field.reload()
    window.saveAllData()
    return series


def _onFile(series, name=OBJECT):
    return [
        n for n in sorted(series.sections)
        if name in (contours := series.loadSection(n).contours)
        and not contours[name].isEmpty()
    ]


def _carried(series, name=OBJECT):
    attrs = dict(series.obj_attrs.get(name) or {})
    attrs.pop("last_user", None)
    return {
        "attrs": attrs,
        "groups": sorted(series.object_groups.getObjectGroups(name)),
        "hosts": sorted(series.getObjHosts(name)),
        "log": [
            str(l) for l in series.log_set.all_logs
            if l.obj_name == name and l.event == "Modify object"
        ],
    }


NOTHING = {"attrs": {}, "groups": [], "hosts": [], "log": []}


def _deletions(series, name=OBJECT):
    return sum(
        l.obj_name == name and l.event == "Delete object"
        for l in series.getFullHistory().all_logs
    )


@contextmanager
def _failingWrite(series, snum, when="before"):
    """The write of section snum raises, before or after its file is
    replaced."""
    path = series.loadSection(snum).filepath
    real = atomic_io.replace_with_retry

    def replace(src, dst, *args, **kwargs):
        if dst != path:
            return real(src, dst, *args, **kwargs)
        if when == "after":
            real(src, dst, *args, **kwargs)
        raise OSError(errno.EIO, "disk error")

    atomic_io.replace_with_retry = replace
    try:
        with pytest.raises(OSError, match="disk error"):
            yield
    finally:
        atomic_io.replace_with_retry = real


@contextmanager
def _failingClock(monkeypatch, at):
    """The clock fails as the at-th "Delete object" entry is made."""
    real, calls = log.LogSet.addLog, []

    def addLog(logs, user, name, snum, event):
        if event == "Delete object":
            calls.append(name)
            if len(calls) == at:
                raise OSError("no clock")
        return real(logs, user, name, snum, event)

    with monkeypatch.context() as patch:
        patch.setattr(log.LogSet, "addLog", addLog)
        with pytest.raises(OSError, match="no clock"):
            yield calls


def _reopened(window):
    """The series as a new open reads it."""
    window.saveAllData()
    window.series.saveJser()
    return Series.openJser(window.series.jser_fp, progress=NullProgressReporter)


def _checkGone(window, names, before_locked):
    """Every trace, attribute and list entry gone, and one entry in the
    history, now and after the series is opened again."""
    def check(series):
        for name in names:
            assert _onFile(series, name) == []
            assert name not in series.data["objects"]
            assert _carried(series, name) == NOTHING
            assert _deletions(series, name) == 1
        assert _onFile(series, LOCKED) == HOLDING

    check(window.series)
    # new traces under the name are a new object
    assert not any(window.series.data.object_ids.live(name) for name in names)
    assert _carried(window.series, LOCKED) == before_locked
    with _reopened(window) as series:
        check(series)


# ---------------------------------------------------------------------------
# a write that fails
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
def test_a_failed_delete_keeps_what_is_still_in_a_file(window, series, snum, when):
    names = [OBJECT, SECOND]
    before = {name: _carried(series, name) for name in [*names, LOCKED]}
    with _failingWrite(series, snum, when):
        series.deleteObjects(names)

    done = snum if when == "after" else snum - 1
    for name, on in ((OBJECT, HOLDING), (SECOND, SECOND_ON)):
        left = [n for n in on if n > done]
        assert _onFile(series, name) == left
        assert sorted(series.getObjectSections([name])) == left
        assert _carried(series, name) == (before[name] if left else NOTHING)
        assert _deletions(series, name) == (0 if left else 1)
    # trying again reads no section twice but the one that failed
    assert series.data.uncertainSections() <= {snum}

    series.deleteObjects(names)
    _checkGone(window, names, before[LOCKED])


def test_a_failed_delete_is_whole_when_the_series_is_opened_again(window, series):
    before = {name: _carried(series, name) for name in (OBJECT, SECOND)}
    with _failingWrite(series, 46):
        series.deleteObjects([OBJECT, SECOND])
    with _reopened(window) as opened:
        for name in (OBJECT, SECOND):
            assert _onFile(opened, name) == [46]
            carried = _carried(opened, name)
            assert {**carried, "log": before[name]["log"]} == before[name]
            assert _deletions(opened, name) == 0


@pytest.mark.parametrize("when", ["before", "after"])
def test_saving_the_section_again_finishes_the_delete(window, series, when):
    before = _carried(series, LOCKED)
    series.deleteTracesFromSections([OBJECT, SECOND], HOLDING[:-1])
    section = series.loadSection(46)
    section.deleteTraces([*section.contours[OBJECT], *section.contours[SECOND]])
    with _failingWrite(series, 46, when):
        section.save()
    section.save()
    _checkGone(window, [OBJECT, SECOND], before)


@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
def test_a_failed_rename_keeps_the_old_name_whole(window, series, snum):
    before, locked = _carried(series), _carried(series, LOCKED)
    with _failingWrite(series, snum):
        series.editObjectAttributes([OBJECT], name="renamed")
    left = [n for n in HOLDING if n >= snum]
    assert _onFile(series) == left == sorted(series.getObjectSections([OBJECT]))
    assert sorted(series.getObjectSections(["renamed"])) == _onFile(series, "renamed")
    assert ("renamed" in series.data["objects"]) == (snum != 40)
    assert _carried(series) == before
    with _reopened(window) as opened:
        assert _onFile(opened) == left
        assert {**_carried(opened), "log": before["log"]} == before

    series.editObjectAttributes([OBJECT], name="renamed")
    assert _onFile(series, "renamed") == HOLDING
    assert {**_carried(series, "renamed"), "log": before["log"]} == before
    _checkGone(window, [OBJECT], locked)


# ---------------------------------------------------------------------------
# the history cannot be made
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("again", ["delete", "save"])
@pytest.mark.parametrize("at", [1, 2])
def test_an_error_making_the_history_loses_no_object(
        window, series, monkeypatch, at, again):
    names, locked = [OBJECT, SECOND], _carried(series, LOCKED)
    before = {name: _carried(series, name) for name in names}
    series.deleteTracesFromSections(names, HOLDING[:-1])
    section = series.loadSection(46)
    section.deleteTraces([*section.contours[OBJECT], *section.contours[SECOND]])
    with _failingClock(monkeypatch, at) as reached:
        section.save()

    for name in names:
        ended = name in reached[:-1]
        assert _deletions(series, name) == ended
        if _onFile(series, name) or not ended:
            assert _carried(series, name) == before[name]
            # listed, so that it can be deleted again
            assert name in series.data["objects"]
        else:
            assert _carried(series, name) == NOTHING

    if again == "save":
        section.save()
    else:
        # the window saves its own copies in between
        window.saveAllData()
        series.deleteObjects(names)
    _checkGone(window, names, locked)


def _stopAfter(real, at, error, before=False):
    """`real`, raising on its at-th call, before or after it runs."""
    calls = []

    def stopped(*args, **kwargs):
        calls.append(args)
        if len(calls) != at:
            return real(*args, **kwargs)
        if not before:
            real(*args, **kwargs)
        raise error

    return stopped


@pytest.mark.parametrize("where", ["entry made", "attributes", "host", "all removed"])
@pytest.mark.parametrize("at", [1, 2])
def test_an_object_whose_delete_is_in_the_history_is_not_listed_again(
        window, series, monkeypatch, at, where):
    """The clean-up after the entry stops: the first object, or the second,
    is gone from the list, and one not reached is whole. The next delete
    finishes both, with one entry each."""
    names, locked = [OBJECT, SECOND], _carried(series, LOCKED)
    before = {name: _carried(series, name) for name in names}
    owner, method, first = {
        "entry made": (series.log_set, "addLog", False),
        "attributes": (series, "removeObjAttrs", True),
        "host": (series.host_tree, "removeObject", True),
        "all removed": (series, "removeObjAttrs", False),
    }[where]
    series.deleteTracesFromSections(names, HOLDING[:-1])
    real = getattr(owner, method)
    if where == "entry made":
        # count only the entries of the deletes
        stop = _stopAfter(real, at, KeyboardInterrupt)

        def stopped(user, name, snum, event):
            return (stop if event == "Delete object" else real)(user, name, snum, event)
    else:
        stopped = _stopAfter(real, at, KeyboardInterrupt, first)
    with monkeypatch.context() as patch:
        patch.setattr(owner, method, stopped)
        with pytest.raises(KeyboardInterrupt):
            series.deleteObjects(names)

    reached = [name for name in names if _deletions(series, name)]
    assert len(reached) == at
    for name in names:
        assert _onFile(series, name) == []
        assert (name in series.data["objects"]) == (name not in reached)
        assert bool(series.data.object_ids.live(name)) == (name not in reached)
        if name not in reached:
            assert _carried(series, name) == before[name]
    if where in ("entry made", "all removed"):
        assert all(_carried(series, name) == NOTHING for name in reached)

    series.deleteObjects(names)
    _checkGone(window, names, locked)


def test_the_entry_of_an_earlier_delete_is_not_this_deletes(window, series, monkeypatch):
    """The object comes back as in an import, with nothing logged, and a
    script deletes its trace: the entry of its first delete is still last in
    the history."""
    series.deleteObjects([OBJECT])
    section = series.loadSection(46)
    trace = Trace(OBJECT, (0, 0, 255))
    trace.points = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]
    section.addTrace(trace, log_event=False)
    monkeypatch.setattr(series.data, "supress_logging", True)
    section.save()
    monkeypatch.setattr(series.data, "supress_logging", False)
    series.setAttr(OBJECT, "comment", "came back")
    last = series.log_set.all_logs[-1]
    assert (last.obj_name, last.event) == (OBJECT, "Delete object")

    section.deleteTraces([*section.contours[OBJECT]], log_event=False)
    with _failingClock(monkeypatch, 1):
        section.save()
    assert OBJECT in series.data["objects"]
    assert series.getAttr(OBJECT, "comment") == "came back"

    section.save()
    assert OBJECT not in series.data["objects"]
    assert _carried(series) == NOTHING and _deletions(series) == 1


@pytest.mark.parametrize("again", ["delete", "save"])
@pytest.mark.parametrize("where", ["written", "before the history"])
def test_an_interrupt_after_the_write_loses_no_object(
        window, series, monkeypatch, where, again):
    names, locked = [OBJECT, SECOND], _carried(series, LOCKED)
    before = {name: _carried(series, name) for name in names}
    series.deleteTracesFromSections(names, HOLDING[:-1])
    section = series.loadSection(46)
    section.deleteTraces([*section.contours[OBJECT], *section.contours[SECOND]])
    owner, method = {
        "written": (section, "_afterWrite"),
        "before the history": (series.data, "finishUpdate"),
    }[where]
    with monkeypatch.context() as patch:
        patch.setattr(owner, method, _stopAfter(None, 1, KeyboardInterrupt, before=True))
        with pytest.raises(KeyboardInterrupt):
            section.save()
    for name in names:
        assert _onFile(series, name) == []
        assert name in series.data["objects"]
        assert _carried(series, name) == before[name]
        assert _deletions(series, name) == 0
    if again == "save":
        section.save()
    else:
        window.saveAllData()
        series.deleteObjects(names)
    _checkGone(window, names, locked)


# ---------------------------------------------------------------------------
# a write nobody can check
# ---------------------------------------------------------------------------

@contextmanager
def _uncheckedWrite(monkeypatch, series, snum, replaced=True, seen=False):
    """The write of section snum raises, with its file replaced or not, and
    the file cannot be read back. Its state can be looked at if `seen`."""
    path = series.loadSection(snum).filepath
    replace, read, state = atomic_io.replace_with_retry, builtins.open, SeriesData.fileState
    failed = []

    def replaceOnce(src, dst, *args, **kwargs):
        if dst != path:
            return replace(src, dst, *args, **kwargs)
        if replaced:
            replace(src, dst, *args, **kwargs)
        failed.append(snum)
        raise OSError(errno.EIO, "disk error")

    def openFile(file, *args, **kwargs):
        if failed and file == path:
            raise OSError(errno.EIO, "read error")
        return read(file, *args, **kwargs)

    def fileState(data, n):
        return None if failed and n == snum and not seen else state(data, n)

    with monkeypatch.context() as patch:
        patch.setattr(atomic_io, "replace_with_retry", replaceOnce)
        patch.setattr(builtins, "open", openFile)
        patch.setattr(SeriesData, "fileState", fileState)
        with pytest.raises(OSError, match="disk error"):
            yield


def _checkListed(series, names):
    """The list has every section with a trace, and an object with traces has
    all it had."""
    for name in names:
        on = set(_onFile(series, name))
        assert on <= series.getObjectSections([name])
        assert not on or _carried(series, name)["hosts"] == [HOST]
        assert not on or series.getAttr(name, "comment")


RENAMED = "renamed_object"
TAKE = {
    "delete": lambda s, n: s.deleteObjects([OBJECT, SECOND]),
    "delete here": lambda s, n: s.deleteTracesFromSections([OBJECT, SECOND], [n]),
    "delete all traces": lambda s, n: s.deleteAllTraces(OBJECT),
}
GIVE = {
    "rename": lambda s, states=None: s.editObjectAttributes(
        [OBJECT], name=RENAMED, series_states=states),
    "rename onto another": lambda s, states=None: s.editObjectAttributes(
        [OBJECT], name=SECOND, series_states=states),
    "split": lambda s, states=None: s.splitObject(OBJECT, states),
}


@pytest.mark.parametrize("replaced", [True, False], ids=["replaced", "not replaced"])
@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
@pytest.mark.parametrize("take", list(TAKE))
def test_a_write_nobody_can_check_leaves_no_trace_unlisted(
        window, series, monkeypatch, take, snum, replaced):
    """The list names what the section had, and deleting again clears what the
    file lacks."""
    locked = _carried(series, LOCKED)
    with _uncheckedWrite(monkeypatch, series, snum, replaced):
        TAKE[take](series, snum)
    names = [n for n in (OBJECT, SECOND) if n in series.data["objects"]]
    _checkListed(series, names)
    assert OBJECT in names

    TAKE[take](series, snum)
    if take == "delete here":
        for name in (OBJECT, SECOND):
            assert snum not in _onFile(series, name)
            assert sorted(series.getObjectSections([name])) == _onFile(series, name)
    else:
        assert OBJECT not in series.data["objects"] and _onFile(series) == []
        assert _carried(series) == NOTHING and _deletions(series) == 1
    _checkListed(series, [SECOND])
    series.deleteObjects([OBJECT, SECOND])
    _checkGone(window, [OBJECT, SECOND], locked)


@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
def test_a_written_file_is_known_by_its_state(window, series, monkeypatch, snum):
    """It cannot be read, but it is the file just written."""
    names, locked = [OBJECT, SECOND], _carried(series, LOCKED)
    with _uncheckedWrite(monkeypatch, series, snum, seen=True):
        series.deleteObjects(names)
    for name in names:
        assert sorted(series.getObjectSections([name])) == _onFile(series, name)
        assert _deletions(series, name) == (snum == 46)
    series.deleteObjects(names)
    _checkGone(window, names, locked)


@pytest.mark.parametrize("replaced", [True, False], ids=["replaced", "not replaced"])
def test_a_name_given_in_a_write_nobody_can_check_is_a_new_object(
        window, series, monkeypatch, replaced):
    """It is listed, so it has an id, and trying again keeps that one."""
    with _uncheckedWrite(monkeypatch, series, 40, replaced):
        GIVE["rename"](series)
    given = set(series.data.object_ids.live(RENAMED))
    assert given
    GIVE["rename"](series)
    assert series.data.object_ids.live(RENAMED) == given


def test_the_error_of_the_write_is_the_one_raised(window, series, monkeypatch):
    """The write raised after replacing the file, and then the history cannot
    be made. The object stays, and the next delete finishes it."""
    before, locked = _carried(series), _carried(series, LOCKED)
    series.deleteTracesFromSections([OBJECT], HOLDING[:-1])
    real = log.LogSet.addLog

    def addLog(logs, user, name, snum, event):
        if event == "Delete object":
            raise OSError("no clock")
        return real(logs, user, name, snum, event)

    with monkeypatch.context() as patch:
        patch.setattr(log.LogSet, "addLog", addLog)
        with _uncheckedWrite(monkeypatch, series, 46, seen=True):
            series.deleteObjects([OBJECT])
    assert _onFile(series) == [] and _carried(series) == before
    series.deleteObjects([OBJECT])
    _checkGone(window, [OBJECT], locked)


@pytest.mark.parametrize("snum", [40, 46], ids=["first", "last"])
@pytest.mark.parametrize("how", ["saveAs", "move"])
def test_a_delete_is_finished_after_the_series_moves(
        window, series, monkeypatch, tmp_path, how, snum):
    names, locked = [OBJECT, SECOND], _carried(series, LOCKED)
    with _uncheckedWrite(monkeypatch, series, snum):
        series.deleteObjects(names)
    getattr(series, how)(str(tmp_path / "elsewhere.jser"))
    series.deleteObjects(names)
    for name in names:
        assert _onFile(series, name) == [] and name not in series.data["objects"]
        assert _carried(series, name) == NOTHING and _deletions(series, name) == 1
    assert _carried(series, LOCKED) == locked


def test_a_failed_write_puts_the_sections_back_in_order(window, series):
    with _failingWrite(series, 40):
        series.deleteObjects([OBJECT])
    assert list(series.data["objects"][OBJECT].traces) == HOLDING


def test_the_first_error_is_the_one_raised(window, series, monkeypatch):
    """The history cannot be made, and neither can the store's rebuild."""
    series.deleteTracesFromSections([OBJECT], HOLDING[:-1])
    section = series.loadSection(46)
    section.deleteTraces([*section.contours[OBJECT]])
    monkeypatch.setattr(section, "_rebuildColumnarStoreForSave", _stopAfter(None, 1, ValueError, before=True))
    with _failingClock(monkeypatch, 1):
        section.save()


def test_a_failed_delete_follows_the_file_and_not_the_number(window, series):
    """Sections 0 and 46 trade numbers after the write of 46 failed. The list
    is behind, so the next delete reads 46, which has no trace, but the
    object is on 0 and keeps what it has."""
    before = _carried(series)
    with _failingWrite(series, 46):
        series.deleteObjects([OBJECT])
    series.reorderSections({n: {0: 46, 46: 0}.get(n, n) for n in series.sections})
    series.deleteObjects([OBJECT])
    assert _onFile(series) == [0]
    assert _carried(series) == before
    assert _deletions(series) == 0


def test_an_object_that_may_be_in_an_unread_file_is_kept(window, series, monkeypatch):
    """As above, and the file with the trace cannot be read."""
    before = _carried(series)
    with _failingWrite(series, 46):
        series.deleteObjects([OBJECT])
    series.reorderSections({n: {0: 46, 46: 0}.get(n, n) for n in series.sections})
    load = Series.loadSection

    def loadSection(series, n):
        if n == 0:
            raise OSError(errno.EIO, "read error")
        return load(series, n)

    with monkeypatch.context() as patch:
        patch.setattr(Series, "loadSection", loadSection)
        series.deleteObjects([OBJECT])
    assert _onFile(series) == [0]
    assert _carried(series) == before
    assert _deletions(series) == 0


# ---------------------------------------------------------------------------
# nothing goes wrong
# ---------------------------------------------------------------------------

def test_a_delete_reads_only_the_sections_with_the_object(window, series, monkeypatch):
    load, read = Series.loadSection, []
    state, looked = SeriesData.fileState, []
    with monkeypatch.context() as patch:
        patch.setattr(Series, "loadSection", lambda s, n: read.append(n) or load(s, n))
        patch.setattr(SeriesData, "fileState", lambda d, n: looked.append(n) or state(d, n))
        series.deleteObjects([OBJECT])
    assert read == HOLDING
    assert sorted(looked) == sorted(HOLDING * 2)


# ---------------------------------------------------------------------------
# Undo and Redo
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("snum", [43, 46], ids=["middle", "last"])
def test_undo_after_a_failed_delete_brings_everything_back(window, series, snum, when):
    states, before = window.field.series_states, _carried(series)
    with _failingWrite(series, snum, when):
        series.deleteObjects([OBJECT], states)
    left = _onFile(series)
    states.undoState()
    assert _onFile(series) == HOLDING == sorted(series.getObjectSections([OBJECT]))
    assert _carried(series) == {**before, "log": _carried(series)["log"]}
    states.undoState(redo=True)
    assert _onFile(series) == left
    states.undoState()

    # and the delete tried again has its own step
    series.deleteObjects([OBJECT], states)
    assert _onFile(series) == [] and _deletions(series) == 1
    states.undoState()
    assert _onFile(series) == HOLDING
    assert _carried(series) == {**before, "log": []}


@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
def test_undo_after_a_write_nobody_can_check(window, series, monkeypatch, snum):
    """The delete is finished at the second try. Each try is one step."""
    states, before = window.field.series_states, _carried(series)
    with _uncheckedWrite(monkeypatch, series, snum):
        series.deleteObjects([OBJECT], states)
    series.deleteObjects([OBJECT], states)
    assert _onFile(series) == [] and _carried(series) == NOTHING
    for _ in range(2):
        states.undoState()
    assert _onFile(series) == HOLDING == sorted(series.getObjectSections([OBJECT]))
    assert _carried(series) == {**before, "log": []}


def _inFile(series, n):
    """Every trace in the file of section n, by name, read from the file."""
    with open(series.loadSection(n).filepath, encoding="utf-8") as f:
        contours = json.load(f)["contours"]
    return {name: traces for name, traces in contours.items() if traces}


def _inHistory(states, n):
    """Every trace on section n as its undo history has it now, by name."""
    held = {}
    for state in [*states[n].undo_states, states[n].current_state]:
        held.update(state.getContours())
    # through JSON, as in the file: a tuple is a list there
    return json.loads(json.dumps({
        name: [trace.getList(include_name=False) for trace in contour]
        for name, contour in held.items() if len(contour)
    }))


def _listedOn(series, n):
    """The objects the list has on section n."""
    return {
        name for name in series.data["objects"]
        if n in series.getObjectSections([name])
    }


@pytest.mark.parametrize("how", ["replaced", "not replaced", "edited before"])
@pytest.mark.parametrize("again", ["same", "delete"])
@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
@pytest.mark.parametrize("take", list(GIVE))
def test_undo_and_redo_after_a_new_name_nobody_can_check(
        window, series, monkeypatch, take, snum, again, how):
    """The new name took the traces in a write nobody can check, and the
    command is run again, or the old name is deleted. The list has that
    section as it was to be written, and it has no undo step: the second
    command, Undo and Redo leave it, and move every other trace. The files
    and the list agree on every section but one whose write did not happen."""
    states = window.field.series_states
    if how == "edited before":
        series.editObjectAttributes([OBJECT, SECOND], color=(1, 2, 3), series_states=states)
    start = {n: _inFile(series, n) for n in HOLDING}
    with _uncheckedWrite(monkeypatch, series, snum, how != "not replaced"):
        GIVE[take](series, states)
    left, listed = _inFile(series, snum), _listedOn(series, snum)
    assert OBJECT not in listed
    if how == "not replaced":
        assert left == start[snum]
        assert set(start[snum]) - {OBJECT} <= listed
        assert (SECOND in listed) == (take == "rename onto another" or SECOND in left)
        assert take == "rename onto another" or len(listed) == len(left)
    else:
        assert left != start[snum] and listed == set(left)

    if again == "same":
        GIVE[take](series, states)
    else:
        series.deleteObjects([OBJECT], states)
    end = {n: _inFile(series, n) for n in HOLDING}
    assert end[snum] == left
    assert all(OBJECT not in end[n] for n in HOLDING if n != snum)
    # the first try's sections before the write that raised are its own step
    undone = {n: end[n] if n <= snum else start[n] for n in HOLDING}
    first = {n: end[n] if n == snum else start[n] for n in HOLDING}

    def check(expected):
        for n in HOLDING:
            assert _inFile(series, n) == expected[n]
            assert _listedOn(series, n) == (listed if n == snum else set(expected[n]))
            held = start[n] if n == snum else expected[n]
            assert not states[n].initialized or _inHistory(states, n) == held

    def checkReopened(expected):
        with _reopened(window) as opened:
            for n in HOLDING:
                assert _inFile(opened, n) == expected[n]
                assert _listedOn(opened, n) == set(expected[n])

    check(end)
    for _ in range(2):
        states.undoState()
        check(undone)
        states.undoState(redo=True)
        check(end)
    checkReopened(end)
    for redo, expected in ((False, undone), (False, first), (True, undone), (True, end)):
        states.undoState(redo=redo)
        if expected is first and snum == 40 and take != "rename onto another":
            # the first try has no section to undo, only the object's
            # alignment, and the list is read from the files after that
            # (SeriesState.applySeriesAttributes)
            listed = set(left)
        check(expected)
        if expected is undone and not redo:
            checkReopened(undone)


@pytest.mark.parametrize("again", ["same", "delete"])
@pytest.mark.parametrize("take", list(GIVE))
def test_a_name_used_again_after_its_last_section_was_renamed(
        window, series, monkeypatch, take, again):
    """The object ended with its last section, in a write nobody can check.
    Undo of the second command brings nothing of it back, so a new object of
    that name has none of it."""
    states = window.field.series_states
    with _uncheckedWrite(monkeypatch, series, 46):
        GIVE[take](series, states)
    assert OBJECT not in series.data["objects"]
    assert _carried(series) == NOTHING and _deletions(series) == 1
    if again == "same":
        GIVE[take](series, states)
    else:
        series.deleteObjects([OBJECT], states)
    window.undo()
    with _reopened(window) as opened:
        assert _onFile(opened) == [] and _carried(opened) == NOTHING
        _add(opened, OBJECT, [50])
        assert not opened.getAttr(OBJECT, "comment")
        assert opened.getAttr(OBJECT, "3D_mode") == "surface"
        carried = _carried(opened)
        assert carried["groups"] == carried["hosts"] == []


@pytest.mark.parametrize("again", ["same", "delete"])
def test_two_renames_to_one_name_nobody_can_check(window, series, monkeypatch, again):
    """The first did not happen, and the second did. No trace goes with Undo
    or Redo of the command tried after them."""
    states = window.field.series_states

    def rename(name):
        series.editObjectAttributes([name], name=RENAMED, series_states=states)

    with _uncheckedWrite(monkeypatch, series, 43, False):
        rename(OBJECT)
    with _uncheckedWrite(monkeypatch, series, 43):
        rename(SECOND)
    left = _inFile(series, 43)
    assert (len(left[OBJECT]), len(left[RENAMED])) == (1, 1) and SECOND not in left
    if again == "same":
        rename(SECOND)
    else:
        series.deleteObjects([SECOND], states)
    assert _inFile(series, 43) == left
    for redo in (False, True, False, True):
        window.undo(redo=redo)
        assert _inFile(series, 43) == left
    with _reopened(window) as opened:
        assert _inFile(opened, 43) == left


@pytest.mark.parametrize("again", ["same", "delete"])
@pytest.mark.parametrize("snum", [40, 43, 46], ids=["first", "middle", "last"])
def test_undo_after_a_new_name_nobody_can_check_leaves_other_traces(
        window, series, monkeypatch, snum, again):
    """A script added a trace, and recolored a copy of the object and gave it
    another trace, with no undo step. They aren't part of the rename, so Undo
    and Redo leave them."""
    states = window.field.series_states
    series.copyObjects([OBJECT], states)
    series.editObjectAttributes([OBJECT, SECOND], color=(1, 2, 3), series_states=states)
    copy = f"{OBJECT}_copy"
    _add(series, "from_a_script", [snum])
    series.editObjectAttributes([copy], color=(4, 5, 6))
    _add(series, copy, [snum])
    others = {name: _inFile(series, snum)[name] for name in ("from_a_script", copy)}
    with _uncheckedWrite(monkeypatch, series, snum):
        series.editObjectAttributes([OBJECT], name=RENAMED, series_states=states)
    if again == "same":
        series.editObjectAttributes([OBJECT], name=RENAMED, series_states=states)
    else:
        series.deleteObjects([OBJECT], states)
    end = _inFile(series, snum)
    assert end[RENAMED] and OBJECT not in end
    for redo in (False, True, False, True):
        states.undoState(redo=redo)
        now = _inFile(series, snum)
        assert {name: now[name] for name in others} == others
        assert now == end


def _checkSections(series, expected):
    """These sections hold these traces, and the list has them on the same
    sections as the files."""
    for n, traces in expected.items():
        assert _inFile(series, n) == traces
    for name in (OBJECT, SECOND, RENAMED, f"{OBJECT}_copy"):
        assert sorted(series.getObjectSections([name])) == _onFile(series, name)


@pytest.mark.parametrize("how", ["field", "script"])
@pytest.mark.parametrize("again", ["rename", "delete"])
def test_undo_after_the_new_name_nobody_can_check_is_edited(
        window, series, monkeypatch, again, how):
    """The renamed trace is moved before the command is run again."""
    states = window.field.series_states
    with _uncheckedWrite(monkeypatch, series, 43):
        series.editObjectAttributes([OBJECT], name=RENAMED, series_states=states)
    if how == "field":
        window.changeSection(43)
        section = window.field.section
        section.selected_traces = list(section.contours[RENAMED])
        window.field.translate(1, 1)
        window.changeSection(50)
        window.changeSection(51)
        window.saveAllData()
    else:
        section = series.loadSection(43)
        section.selected_traces = list(section.contours[RENAMED])
        section.translateTraces(1, 1)
        section.save()
    moved, before = _inFile(series, 43), _inFile(series, 46)
    assert len(moved[RENAMED]) == 1 and OBJECT not in moved

    if again == "rename":
        series.editObjectAttributes([OBJECT], name=RENAMED, series_states=states)
    else:
        series.deleteObjects([OBJECT], states)
    after = _inFile(series, 46)
    _checkSections(series, {43: moved})
    for redo in (False, True, False, True):
        states.undoState(redo=redo)
        expected = {43: moved, 46: after if redo else before}
        _checkSections(series, expected)
        with _reopened(window) as opened:
            _checkSections(opened, expected)


@pytest.mark.parametrize("take", ["delete", "rename"])
def test_a_script_finishes_it_after_save_as(window, series, monkeypatch, tmp_path, take):
    """With the undo states it had before, whose files stayed behind."""
    states = window.field.series_states
    run = {
        "delete": lambda: series.deleteObjects([OBJECT], states),
        "rename": lambda: GIVE["rename"](series, states),
    }[take]
    with _uncheckedWrite(monkeypatch, series, 43):
        run()
    series.saveAs(str(tmp_path / "elsewhere.jser"))
    run()
    assert _onFile(series) == [] and OBJECT not in series.data["objects"]
    assert _onFile(series, RENAMED) == (HOLDING if take == "rename" else [])
    _checkSections(series, {})
    # what was only deleted has its undo step, what was renamed has none
    assert len(states[43].undo_states) == (take == "delete")


@pytest.mark.parametrize("since", ["drawn again", "deleted and drawn again"])
def test_a_later_delete_nobody_can_check_has_its_undo_step(
        window, series, monkeypatch, since):
    """The object is on the section again after a rename nobody could check."""
    states = window.field.series_states
    with _uncheckedWrite(monkeypatch, series, 43):
        GIVE["rename"](series, states)
    if since == "deleted and drawn again":
        series.deleteObjects([OBJECT], states)
        assert _onFile(series) == []
    assert OBJECT not in _inFile(series, 43)
    _add(series, OBJECT, [43])
    states.clear()
    before = _inFile(series, 43)
    assert before[OBJECT]
    with _uncheckedWrite(monkeypatch, series, 43):
        series.deleteTracesFromSections([OBJECT], [43], states)
    assert OBJECT not in _inFile(series, 43)
    series.deleteObjects([OBJECT], states)
    assert _onFile(series) == [] and OBJECT not in series.data["objects"]
    states.undoState()
    assert _inFile(series, 43)[OBJECT] == before[OBJECT]
    assert 43 in series.getObjectSections([OBJECT])


@pytest.mark.parametrize("more", [False, True], ids=["only deleted", "and added"])
def test_a_save_that_does_not_say_it_deletes_is_listed_as_written(
        window, series, monkeypatch, more):
    """A script deletes a trace and saves the section itself."""
    states = window.field.series_states
    section = series.loadSection(43)
    states[section]
    section.deleteTraces([*section.contours[OBJECT]])
    if more:
        other = section.contours[SECOND][0].copy()
        other.points = [(4.0, 4.0), (5.0, 4.0), (5.0, 5.0)]
        section.addTrace(other)
    with _uncheckedWrite(monkeypatch, series, 43):
        section.save()
    left = _inFile(series, 43)
    assert OBJECT not in left and len(left[SECOND]) == 1 + more
    assert _listedOn(series, 43) == set(left)
    series.deleteObjects([OBJECT], states)
    for redo in (False, True):
        states.undoState(redo=redo)
        assert _inFile(series, 43) == left


@pytest.mark.parametrize("replaced", [True, False], ids=["replaced", "not replaced"])
def test_a_delete_by_tags_nobody_can_check(window, series, monkeypatch, replaced):
    """The object has a trace left there, so the list has that one."""
    section = series.loadSection(43)
    trace = section.contours[OBJECT][0].copy()
    trace.tags = {"wrong"}
    section.addTrace(trace)
    section.save()
    with _uncheckedWrite(monkeypatch, series, 43, replaced):
        series.deleteAllTraces(OBJECT, {"wrong"})
    assert len(_inFile(series, 43)[OBJECT]) == (1 if replaced else 2)
    assert len(series.data["objects"][OBJECT].traces[43]) == 1
    series.deleteAllTraces(OBJECT, {"wrong"})
    assert len(_inFile(series, 43)[OBJECT]) == 1
    assert _onFile(series) == HOLDING == sorted(series.getObjectSections([OBJECT]))


def test_a_rename_saved_twice_that_nobody_can_check(window, series, monkeypatch):
    """The same edited section is saved again, and that raises as well."""
    states = window.field.series_states
    states[series.loadSection(43)]
    section = series.loadSection(43)
    section.editTraceAttributes([*section.contours[OBJECT]], RENAMED, None, None, None)
    for replaced in (False, True):
        with _uncheckedWrite(monkeypatch, series, 43, replaced):
            section.save()
    end = _inFile(series, 43)
    assert end[RENAMED] and OBJECT not in end
    series.deleteObjects([OBJECT], states)
    _checkSections(series, {43: end})
    for redo in (False, True):
        states.undoState(redo=redo)
        _checkSections(series, {43: end})


def test_undo_of_a_delete_finished_at_the_second_try(window, series):
    """Each try is one step: the first undo brings back what the second try
    deleted, with the object's attributes."""
    states, before = window.field.series_states, _carried(series)
    with _failingWrite(series, 46):
        series.deleteObjects([OBJECT], states)
    series.deleteObjects([OBJECT], states)
    assert _onFile(series) == []
    states.undoState()
    assert _onFile(series) == [46]
    assert _carried(series) == {**before, "log": []}
    states.undoState()
    assert _onFile(series) == HOLDING
    assert _carried(series) == {**before, "log": []}


@pytest.mark.parametrize("at", [1, 2])
def test_undo_after_an_error_making_the_history(window, series, monkeypatch, at):
    """The last section was written, so its step is there to undo."""
    states, names = window.field.series_states, [OBJECT, SECOND]
    before = {name: _carried(series, name) for name in names}
    with _failingClock(monkeypatch, at):
        series.deleteObjects(names, states)
    assert _onFile(series) == _onFile(series, SECOND) == []
    states.undoState()
    for name, on in ((OBJECT, HOLDING), (SECOND, SECOND_ON)):
        assert _onFile(series, name) == on == sorted(series.getObjectSections([name]))
        assert {**_carried(series, name), "log": before[name]["log"]} == before[name]

    # and with the delete tried again, which is a step of its own
    states.undoState(redo=True)
    series.deleteObjects(names, states)
    for name in names:
        assert _onFile(series, name) == [] and _deletions(series, name) == 1
        assert _carried(series, name) == NOTHING
    states.undoState()
    states.undoState()
    for name, on in ((OBJECT, HOLDING), (SECOND, SECOND_ON)):
        assert _onFile(series, name) == on == sorted(series.getObjectSections([name]))
        assert {**_carried(series, name), "log": before[name]["log"]} == before[name]
