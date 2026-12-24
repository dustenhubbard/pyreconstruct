"""Deleting many objects writes the history deleting them one by one wrote.

An object's deletion takes its earlier entries out of the session's history,
all but its creation. That was a pass over the whole history for each object,
so deleting 4,400 objects on one section spent 0.6 s there. They now go in one
pass (`LogSet.addDeletedObjects`).
"""
import random

import pytest

from PyReconstruct.modules.datatypes import log as log_module
from PyReconstruct.modules.datatypes.log import Log, LogSet
from PyReconstruct.modules.datatypes.trace import Trace


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch):
    monkeypatch.setattr(log_module, "getDateTime", lambda: ("26-12-23", "09:00"))


def _one_by_one(logs, user, names):
    """What addLog did for each "Delete object" before."""
    for name in names:
        if logs.all_logs and user != logs.all_logs[-1].user:
            logs.dyn_logs = {}
        logs.dyn_logs.pop(name, None)
        logs.all_logs = [
            l for l in logs.all_logs
            if not (l.obj_name == name and "Create object" not in l.event)
        ]
        logs.all_logs.append(Log("26-12-23", "09:00", user, name, None, "Delete object"))


def _history(seed):
    rng = random.Random(seed)
    logs = LogSet()
    for _ in range(300):
        name = rng.choice([None] + [f"o{i}" for i in range(20)])
        event = rng.choice([
            "Create trace(s)", "Modify trace(s)", "Create object",
            "Delete object", "Create trace(s) from o3", "Modify object",
        ])
        snum = None if "object" in event else rng.randrange(6)
        logs.addLog(rng.choice(["ann", "ann", "ann", "bo"]), name, snum, event)
    return logs


def _state(logs):
    return (
        [str(l) for l in logs.all_logs],
        {k: {e: str(l) for e, l in v.items()} for k, v in logs.dyn_logs.items()},
    )


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("user", ["ann", "bo"])
def test_the_history_is_the_one_each_deletion_gave(seed, user):
    names = random.Random(seed).sample([f"o{i}" for i in range(25)], seed)
    expected, together = _history(seed), _history(seed)
    _one_by_one(expected, user, names)
    together.addDeletedObjects(user, names)
    assert _state(together) == _state(expected)
    # and the entries after it join the same rows
    for logs in (expected, together):
        for name in ("o1", "o2", "o24"):
            logs.addLog(user, name, 2, "Modify trace(s)")
    assert _state(together) == _state(expected)


def test_one_deletion_through_addLog_is_the_same():
    expected, logs = _history(3), _history(3)
    _one_by_one(expected, "bo", ["o4"])
    logs.addLog("bo", "o4", None, "Delete object")
    assert _state(logs) == _state(expected)


def test_one_deletion_reads_the_time_once(monkeypatch):
    logs, clock = _history(3), []
    monkeypatch.setattr(
        log_module, "getDateTime",
        lambda: clock.append(1) or ("26-12-23", "09:00"))
    logs.addLog("ann", "o4", None, "Delete object")
    assert len(clock) == 1


def test_no_objects_changes_nothing():
    logs = _history(5)
    before, dynamic = _state(logs), logs.dyn_logs
    logs.addDeletedObjects("someone else", [])
    assert _state(logs) == before and logs.dyn_logs is dynamic


def _add_objects(series, n, names):
    section = series.loadSection(n)
    for i, name in enumerate(names):
        trace = Trace(name, (0, 0, 255))
        trace.points = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0 + i)]
        section.addTrace(trace)
    section.save()


def test_deleting_objects_reads_the_history_once(real_series):
    walks = []

    class Counted(list):
        def __iter__(self):
            walks.append(len(self))
            return super().__iter__()

    class Watched(LogSet):
        """Counts the walks of every list the history is replaced with."""
        def __setattr__(self, name, value):
            super().__setattr__(name, Counted(value) if name == "all_logs" else value)

    names = [f"gone_{i}" for i in range(30)]
    _add_objects(real_series, sorted(real_series.sections)[0], names)
    logs = real_series.log_set
    logs.__class__ = Watched
    logs.all_logs = list(logs.all_logs)
    walks.clear()
    real_series.deleteObjects(names)
    assert len(walks) == 1
    deleted = [l.obj_name for l in logs.all_logs if l.event == "Delete object"]
    assert sorted(deleted) == sorted(names)
    assert not set(names) & (set(real_series.data["objects"]) | set(real_series.obj_attrs))


def _failing_clock(fail_at):
    calls = []

    def clock():
        calls.append(1)
        if len(calls) == fail_at:
            raise OSError("no time")
        return "26-12-23", "09:00"
    return clock


@pytest.mark.parametrize("fail_at", [1, 2, 3])
@pytest.mark.parametrize("user", ["ann", "bo"])
def test_an_error_while_making_the_entries_leaves_the_history(monkeypatch, fail_at, user):
    logs = _history(6)
    before, listed = _state(logs), logs.all_logs
    monkeypatch.setattr(log_module, "getDateTime", _failing_clock(fail_at))
    with pytest.raises(OSError, match="no time"):
        logs.addDeletedObjects(user, ["o1", "o2", "o3"])
    assert _state(logs) == before and logs.all_logs is listed


def test_a_save_that_fails_there_keeps_the_entries_it_did_not_replace(
        real_series, monkeypatch):
    n = sorted(real_series.sections)[0]
    names = ["kept_1", "kept_2", "kept_3"]
    _add_objects(real_series, n, names)
    section = real_series.loadSection(n)
    for name in names:
        real_series.addLog(name, n, "Modify trace(s)")
    before = _state(real_series.log_set)
    section.deleteTraces(
        [section.contours[name][0] for name in names], log_event=False)
    with monkeypatch.context() as patch:
        patch.setattr(log_module, "getDateTime", _failing_clock(2))
        with pytest.raises(OSError, match="no time"):
            section.save()
    assert _state(real_series.log_set) == before
    # the retry writes the section and drops nothing either
    section.save()
    assert _state(real_series.log_set) == before
    assert not set(names) & set(real_series.loadSection(n).contours)
