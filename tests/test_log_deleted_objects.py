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


def test_no_objects_changes_nothing():
    logs = _history(5)
    before, dynamic = _state(logs), logs.dyn_logs
    logs.addDeletedObjects("someone else", [])
    assert _state(logs) == before and logs.dyn_logs is dynamic


def test_deleting_objects_reads_the_history_once(real_series):
    class Counted(list):
        walks = 0

        def __iter__(self):
            Counted.walks += 1
            return super().__iter__()

    n = sorted(real_series.sections)[0]
    section = real_series.loadSection(n)
    from PyReconstruct.modules.datatypes.trace import Trace
    for i in range(30):
        trace = Trace(f"gone_{i}", (0, 0, 255))
        trace.points = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0 + i)]
        section.addTrace(trace)
    section.save()
    names = [f"gone_{i}" for i in range(30)]
    real_series.log_set.all_logs = Counted(real_series.log_set.all_logs)
    real_series.deleteObjects(names)
    assert Counted.walks == 1
    deleted = [l.obj_name for l in real_series.log_set.all_logs if l.event == "Delete object"]
    assert sorted(deleted) == sorted(names)
    assert not set(names) & (set(real_series.data["objects"]) | set(real_series.obj_attrs))
