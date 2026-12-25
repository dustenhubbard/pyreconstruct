"""An object keeps its attributes until its traces are gone from every file.

A save that deletes an object's last trace also ends the object: its comment,
groups, hosts, 3D settings, alignment and history go. That happened before the
section file was written, so a write that failed left the trace in the file
and lost the rest, and the list of the object's sections no longer named the
section, so deleting the object again passed it over.

`Delete object` also went by that list alone, which can lack sections after a
refresh that stopped part way, a reorder or insert from a script, or a write
by another Series on the same folder.

Everything here is checked against the section files, not the list.
"""
import errno
from contextlib import contextmanager

import pytest

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series, log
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


@contextmanager
def _failingRead(monkeypatch, snum):
    load = Series.loadSection

    def fail(series, n):
        if n == snum:
            raise OSError("read error")
        return load(series, n)

    with monkeypatch.context() as patch:
        patch.setattr(Series, "loadSection", fail)
        with pytest.raises(OSError, match="read error"):
            yield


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


# ---------------------------------------------------------------------------
# the list lacks sections
# ---------------------------------------------------------------------------

def _stoppedRefresh(window, monkeypatch):
    with _failingRead(monkeypatch, 43):
        window.series.data.refresh(show_progress=False)
    return HOLDING


def _swap(window, monkeypatch):
    series = window.series
    series.reorderSections({n: {0: 46, 46: 0}.get(n, n) for n in series.sections})
    return [0, *HOLDING[:-1]]


def _insert(window, monkeypatch):
    window.series.insertSection(40, "blank", 0.00254, 0.05)
    return [n + 1 for n in HOLDING]


def _reverse(window, monkeypatch):
    series = window.series
    last = max(series.sections)
    series.reorderSections({n: last - n for n in series.sections})
    return sorted(last - n for n in HOLDING)


BREAKS = [_stoppedRefresh, _swap, _insert, _reverse]
broken = pytest.mark.parametrize("break_list", BREAKS, ids=lambda f: f.__name__.strip("_"))


@broken
def test_a_delete_reaches_every_section(window, series, monkeypatch, break_list):
    holding = break_list(window, monkeypatch)
    assert _onFile(series) == holding, "fixture premise"
    series.deleteObjects([OBJECT])
    assert _onFile(series) == []
    assert OBJECT not in series.data["objects"]
    assert _carried(series) == NOTHING
    assert _deletions(series) == 1


@broken
def test_a_delete_that_fails_there_keeps_the_object(window, series, monkeypatch, break_list):
    holding, before = break_list(window, monkeypatch), _carried(series)
    with _failingWrite(series, holding[-1]):
        series.deleteObjects([OBJECT])
    assert _onFile(series) == holding[-1:]
    assert _carried(series) == before
    assert _deletions(series) == 0
    series.deleteObjects([OBJECT])
    assert _onFile(series) == []
    assert _carried(series) == NOTHING
    assert _deletions(series) == 1


@broken
def test_a_delete_that_cannot_read_a_section_changes_nothing(
        window, series, monkeypatch, break_list):
    holding, before = break_list(window, monkeypatch), _carried(series)
    states = window.field.series_states
    undos = len(states.undos)
    # the first is one the list does not vouch for, however it was broken
    with _failingRead(monkeypatch, holding[0]):
        series.deleteObjects([OBJECT], states)
    assert _onFile(series) == holding
    assert _carried(series) == before
    assert _deletions(series) == 0
    assert len(states.undos) == undos


def test_a_delete_reaches_what_another_series_wrote(window, series):
    window.saveAllData()
    series.save()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as other:
        _add(other, OBJECT, [55])
        assert _onFile(series) == [*HOLDING, 55], "fixture premise: one folder"
        series.deleteObjects([OBJECT])
        assert _onFile(series) == []


def test_a_delete_reads_only_the_sections_with_the_object(window, series, monkeypatch):
    load, read = Series.loadSection, []
    with monkeypatch.context() as patch:
        patch.setattr(Series, "loadSection", lambda s, n: read.append(n) or load(s, n))
        series.deleteObjects([OBJECT])
    assert read == HOLDING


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
