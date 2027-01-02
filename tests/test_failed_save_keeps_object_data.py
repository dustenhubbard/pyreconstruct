"""A save that fails takes nothing from the objects whose traces it deletes.

Deleting an object's last trace deletes the object: its attributes, groups,
host links and history go. The save did that before it wrote the section file,
so a write that failed left the trace in the file and lost the rest. Now the
object goes once the file is written: by that save, or by the next one of the
section that works. A save that writes the trace back ends the wait, and
the object keeps its data. An import that takes the trace keeps the data too.
"""
import errno
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext

import numpy as np
import pytest

from PyReconstruct.modules.backend.autoseg import conversions
from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Section, Series, hybrid_store, log, store_open
from PyReconstruct.modules.datatypes.series_data import ObjectData
from PyReconstruct.modules.datatypes.trace import Trace
from tests.test_autoseg_import_clean_outlines import _import as _importLabels
from tests.test_host_links_by_identity import _import_from_a_copy_without

pytestmark = pytest.mark.gui

OBJECT, SECOND, HOST, TRAVELER = "ending", "second", "its_host", "its_traveler"
LAST = 2


def _add(section, name):
    trace = Trace(name, (0, 0, 255))
    trace.points = [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0)]
    section.addTrace(trace)


def _draw(series, name, *snums):
    for n in snums:
        section = series.loadSection(n)
        _add(section, name)
        section.save()


@pytest.fixture(params=["store off", "store on"])
def store(request, tmp_path, monkeypatch):
    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, str(int(request.param == "store on")))


@pytest.fixture
def series(store, series_jser):
    """OBJECT on every section and SECOND on the last, with everything an
    object can carry."""
    with Series.openJser(str(series_jser), progress=NullProgressReporter) as series:
        _draw(series, OBJECT, 0, 1, LAST)
        _draw(series, SECOND, LAST)
        _draw(series, HOST, 0)
        _draw(series, TRAVELER, 0)
        for name in (OBJECT, SECOND):
            for attr, value in {
                "comment": f"comment of {name}", "3D_mode": "spheres",
                "3D_opacity": 0.3, "alignment": "default", "locked": True,
                "user_columns": {"Quality": "good"},
            }.items():
                series.setAttr(name, attr, value)
            series.object_groups.add(f"group of {name}", name)
            series.setObjHosts([name], [HOST])
            series.addLog(name, None, "Modify object")
        series.setObjHosts([TRAVELER], [OBJECT])
        yield series


def _data(series, name=OBJECT):
    """All the series keeps for an object besides its traces."""
    attrs = dict(series.obj_attrs.get(name, {}))
    attrs.pop("last_user", None)
    return {
        "attributes": attrs,
        "groups": sorted(series.object_groups.getObjectGroups(name)),
        "hosts": series.getObjHosts(name),
        "travelers": series.host_tree.getTravelers(name),
        "history": [
            l.event for l in series.getFullHistory().all_logs
            if l.obj_name == name and l.event.endswith(" object")
        ],
    }


def _onFile(series, name=OBJECT):
    return [n for n in sorted(series.sections) if series.loadSection(n).contours.get(name)]


def _checkGone(series, name=OBJECT, events=("Create object", "Delete object")):
    data = _data(series, name)
    assert data.pop("history") == list(events)
    assert not any(data.values())
    assert not _onFile(series, name)
    # its next traces are a new object's
    assert not series.data.object_ids.live(name)


@contextmanager
def _failingWrite():
    def replace(*args, **kwargs):
        raise OSError(errno.ENOSPC, "disk full")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(atomic_io, "replace_with_retry", replace)
        with pytest.raises(OSError, match="disk full"):
            yield


def _without(series, snum, *names):
    """A copy of the section with these objects' traces deleted, not saved."""
    section = series.loadSection(snum)
    section.deleteTraces([t for name in names for t in section.contours[name]])
    return section


def _failedDelete(series, *names):
    """The delete of the objects' last traces, whose write fails."""
    series.deleteTracesFromSections([OBJECT], [0, 1])
    section = _without(series, LAST, *names)
    with _failingWrite():
        section.save()
    return section


COMMANDS = {
    "delete": lambda s: s.deleteObjects([OBJECT]),
    "delete traces": lambda s: s.deleteTracesFromSections([OBJECT], [LAST]),
    "rename": lambda s: s.editObjectAttributes([OBJECT], name="renamed"),
    "split": lambda s: s.splitObject(OBJECT),
}


@pytest.mark.parametrize("command", COMMANDS)
def test_a_failed_save_keeps_the_objects_data(series, command):
    """Also when the same command runs again, and in the series file."""
    series.deleteTracesFromSections([OBJECT], [0, 1])
    before = _data(series)
    with _failingWrite():
        COMMANDS[command](series)
    assert _data(series) == before

    COMMANDS[command](series)
    assert _data(series) == before
    assert _onFile(series) == [LAST]

    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert _onFile(opened) == [LAST]
        assert _data(opened) == before


def test_the_next_save_that_works_finishes_the_delete(series):
    before = _data(series, SECOND)
    section = _failedDelete(series, OBJECT, SECOND)
    assert _data(series, SECOND) == before
    _draw(series, "another", 0)
    section.save()
    _checkGone(series)
    _checkGone(series, SECOND)


def test_an_object_drawn_again_before_that_save_keeps_its_data(series):
    """One that no file ever had is new when it is drawn."""
    before = _data(series)
    section = series.loadSection(LAST)
    _add(section, "unsaved")
    section.deleteTraces([*section.contours[OBJECT], *section.contours["unsaved"]])
    series.deleteTracesFromSections([OBJECT], [0, 1])
    with _failingWrite():
        section.save()
    _draw(series, "unsaved", 0)
    _draw(series, OBJECT, 0)
    section.save()
    assert _data(series) == before
    assert _onFile(series) == [0]
    assert _data(series, "unsaved")["history"] == ["Create object"]


def test_a_section_that_takes_the_number_does_not_finish_the_delete(series):
    before = _data(series)
    _failedDelete(series, OBJECT)
    series.insertSection(0, "", 0.00254, 0.05)
    assert _onFile(series) == [LAST + 1]
    series.loadSection(LAST).save()
    assert _data(series) == before


def test_undo_of_a_failed_delete_lists_the_object_again(series):
    series.deleteTracesFromSections([OBJECT], [0, 1])
    before, states = _data(series), SeriesStates(series)
    with _failingWrite():
        series.deleteObjects([OBJECT], states)
    states.undoState()
    assert series.getObjectSections([OBJECT]) == {LAST}
    assert _data(series) == before
    # nothing waits any more, so the next undo has no reason to refresh
    assert not series.data.unwritten


def test_an_object_still_in_another_file_keeps_its_data(series):
    """The write of one section fails, and the object's traces then go from
    all the others."""
    first, before = _without(series, 0, OBJECT), _data(series)
    with _failingWrite():
        first.save()
    series.deleteTracesFromSections([OBJECT], [1, LAST])
    assert _onFile(series) == [0]
    assert _data(series) == before
    first.save()
    _checkGone(series)


def test_a_copy_that_has_the_trace_keeps_the_objects_data(series):
    """Another copy of the section, with the trace and some other edit, is
    the one saved next."""
    copy = series.loadSection(LAST)
    before = _data(series)
    _failedDelete(series, OBJECT)
    copy.deleteTraces(list(copy.contours[SECOND]))
    copy.save()
    assert _onFile(series) == [LAST]
    assert _data(series) == before
    # the copy wrote the trace back, so the next delete is a new one
    assert not series.data.unwritten
    series.deleteObjects([OBJECT])
    _checkGone(series)


@pytest.mark.parametrize("at", [1, 2])
def test_an_error_making_the_history_loses_no_object(series, monkeypatch, at):
    """The file is written, and the next save ends the objects not reached."""
    names = [OBJECT, SECOND]
    series.deleteTracesFromSections([OBJECT], [0, 1])
    before = {name: _data(series, name) for name in names}
    section = _without(series, LAST, *names)
    real, made, told = log.LogSet.addLog, [], []

    def addLog(logs, user, name, snum, event):
        if event == "Delete object":
            made.append(name)
            if len(made) == at:
                raise OSError("no clock")
        return real(logs, user, name, snum, event)

    with monkeypatch.context() as patch:
        patch.setattr(log.LogSet, "addLog", addLog)
        patch.setattr(series, "passWroteSection", told.append)
        with pytest.raises(OSError, match="no clock"):
            section.save()
    # a pass still learns that the file is written, for its undo step
    assert told == [section]
    for name in names:
        assert not _onFile(series, name)
        if name in made[:-1]:
            _checkGone(series, name)
        else:
            assert _data(series, name) == before[name]
    section.save()
    for name in names:
        _checkGone(series, name)


LATER = {"comment": "later", "groups": ["later group"]}


def _editLater(series):
    series.setAttr(OBJECT, "comment", LATER["comment"])
    series.object_groups.add(LATER["groups"][0], OBJECT)


def _later(series):
    return {
        "comment": series.getAttr(OBJECT, "comment"),
        "groups": sorted(series.object_groups.getObjectGroups(OBJECT)),
    }


@pytest.mark.parametrize("first", ["nothing", "a save", "a save from the field"])
def test_an_import_that_takes_the_trace_keeps_later_edits(
        store, main_window, monkeypatch, tmp_path, first):
    """An import keeps the data of an object it empties, whatever happened
    between the failed delete and the import."""
    series = main_window.series
    main_window.changeSection(LAST)
    _draw(series, OBJECT, LAST)
    _draw(series, HOST, 0)
    series.setObjHosts([OBJECT], [HOST])
    main_window.field.reload()
    with _failingWrite():
        series.deleteObjects([OBJECT])
    if first == "a save":
        series.loadSection(LAST).save()
    elif first == "a save from the field":
        series.modified = True
        main_window.saveAllData()
    _editLater(series)
    _import_from_a_copy_without(main_window, monkeypatch, tmp_path, OBJECT)
    assert not _onFile(series)
    assert _later(series) == LATER
    series.loadSection(LAST).save()
    assert series.getObjHosts(OBJECT) == [HOST]
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert not _onFile(opened)
        assert _later(opened) == LATER
        assert opened.getObjHosts(OBJECT) == [HOST]


def test_an_import_that_is_rolled_back_keeps_the_objects_data(series, monkeypatch, tmp_path):
    """The import takes the trace off the section, then fails."""
    path = tmp_path / "copy.jser"
    _failedDelete(series, OBJECT)
    _editLater(series)
    series.saveJser(str(path))
    with Series.openJser(str(path), progress=NullProgressReporter) as other:
        other.deleteObjects([OBJECT])
        before, save, saved = _data(series), Section.save, []

        def fail(section, *args, **kwargs):
            save(section, *args, **kwargs)
            if section.n == LAST:
                saved.append(bool(section.contours.get(OBJECT)))
                raise OSError("import stopped")

        with monkeypatch.context() as patch, pytest.raises(OSError, match="import stopped"):
            patch.setattr(Section, "save", fail)
            series.importTraces(other)
    assert saved == [False]
    assert _onFile(series) == [LAST]
    assert _data(series) == before
    series.deleteObjects([OBJECT])
    _checkGone(series)


@pytest.mark.parametrize("then", ["save", "delete"])
def test_an_object_drawn_after_a_stopped_delete_is_new(series, monkeypatch, then):
    """Ctrl+C lands after the object is gone and before the save returns.
    The next object of that name is not the one deleted."""
    remove = series.removeObjAttrs

    def stop(name):
        remove(name)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(series, "removeObjAttrs", stop)
        series.deleteObjects([OBJECT])
    assert not _onFile(series)
    _draw(series, OBJECT, 0)
    if then == "delete":
        _editLater(series)
        series.deleteObjects([OBJECT])
        data = _data(series)
        assert data.pop("history")[-2:] == ["Create object", "Delete object"]
        assert not any(data.values())
        return
    series.loadSection(LAST).save()
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each) == [0]
            assert _data(each)["history"] == ["Create object", "Delete object", "Create object"]
            assert each.getAttr(OBJECT, "alignment") == each.alignment


def _importWithout(series, tmp_path, snum):
    """Import one section from a copy that has no trace of the object."""
    path = tmp_path / "copy.jser"
    series.saveJser(str(path))
    with Series.openJser(str(path), progress=NullProgressReporter) as other:
        other.deleteObjects([OBJECT])
        series.importTraces(other, srange=(snum, snum + 1), import_obj_attrs=False)


@pytest.mark.parametrize("update", [True, False], ids=["whole save", "file only"])
@pytest.mark.parametrize("at", ["removeObjAttrs", "addLog"])
def test_a_stopped_delete_takes_nothing_from_a_later_object(
        series, monkeypatch, tmp_path, at, update):
    """Ctrl+C lands after the object is gone, or at its history entry. An
    object of that name drawn on another section, and emptied there by an
    import of that section alone, keeps its data when the first is saved."""
    real = getattr(series, at)

    def stop(*args):
        if args[-1] not in (OBJECT, "Delete object"):
            return real(*args)
        if at == "removeObjAttrs":
            real(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(series, at, stop)
        series.deleteObjects([OBJECT])
    assert not _onFile(series)
    _draw(series, OBJECT, 0)
    _editLater(series)
    _importWithout(series, tmp_path, 0)
    assert not _onFile(series)
    before = _data(series)
    assert _later(series)["comment"] == LATER["comment"]

    section = series.loadSection(LAST)
    section.comment = "another edit"
    section.save(update_series_data=update)
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _data(each) == before


def _refusedStep(series, step, *snums):
    """An Undo or a Redo that takes an object off these sections, refused at
    the first. Returns the object's name."""
    series.deleteTracesFromSections([OBJECT], [n for n in (0, 1, LAST) if n not in snums])
    states, name = SeriesStates(series), OBJECT
    if step == "undo":
        name, = series.copyObjects([OBJECT], states)
        series.setAttr(name, "comment", "of the copy")
    else:
        series.deleteObjects([OBJECT], states)
        states.undoState()
    with _failingWrite():
        states.undoState(redo=step == "redo")
    assert _onFile(series, name) == list(snums)
    return name


@pytest.mark.parametrize("step", ["undo", "redo"])
def test_a_refused_step_keeps_the_data_of_a_trace_still_on_file(series, step):
    """The object's other trace is deleted next."""
    name = _refusedStep(series, step, 0, LAST)
    before = _data(series, name)
    assert before["attributes"]["comment"] and before["groups"] and before["hosts"]
    series.deleteTracesFromSections([name], [LAST])
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each, name) == [0]
            assert _data(each, name) == before


@pytest.mark.parametrize("step", ["undo", "redo"])
def test_a_delete_after_a_refused_step_leaves_no_trace_without_its_data(series, step):
    """The object is off the list, so the delete finds no section to save."""
    name = _refusedStep(series, step, LAST)
    before = _data(series, name)
    series.deleteObjects([name])
    assert _onFile(series, name) == [LAST]
    assert _data(series, name) == before


@pytest.mark.parametrize("fault", ["refused", "stopped"])
def test_a_trace_a_delete_left_on_file_keeps_its_data(series, monkeypatch, tmp_path, fault):
    """The object is drawn on another section, emptied there by an import,
    drawn again and deleted there."""
    if fault == "refused":
        section = _failedDelete(series, OBJECT)
    else:
        clear = ObjectData.clearSection

        def stop(*args):
            clear(*args)
            raise KeyboardInterrupt

        series.deleteTracesFromSections([OBJECT], [0, 1])
        section = _without(series, LAST, OBJECT)
        with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
            patch.setattr(ObjectData, "clearSection", stop)
            section.save()
    before = _data(series)
    _draw(series, OBJECT, 0)
    _importWithout(series, tmp_path, 0)
    _draw(series, OBJECT, 0)
    series.deleteTracesFromSections([OBJECT], [0])
    assert _onFile(series) == [LAST]
    after = _data(series)
    for data in (before, after):
        del data["history"]  # the copy's own delete is in it now
    assert after == before
    # the last edit deleted the object, so this save finishes that
    section.save()
    assert not _onFile(series)
    data = _data(series)
    del data["history"]
    assert not any(data.values())


@pytest.mark.parametrize("step", ["undo", "redo"])
def test_a_save_after_a_refused_step_creates_no_object(series, step):
    name = _refusedStep(series, step, LAST)
    history = _data(series, name)["history"]
    assert history[-1] == "Create object"
    series.loadSection(LAST).save()
    assert _data(series, name)["history"] == history


def _stoppedAfterItsWrite(series, monkeypatch, states=None, name=OBJECT, delete=None):
    """The object's delete, stopped once its last section file is written."""
    real = Section._afterWrite

    def stop(section, *args):
        if section.n == LAST and not section.contours.get(name):
            raise KeyboardInterrupt
        real(section, *args)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Section, "_afterWrite", stop)
        delete() if delete else series.deleteObjects([name], states)
    assert not _onFile(series, name)


def test_an_import_of_another_object_leaves_the_delete_waiting(series, monkeypatch, tmp_path):
    _stoppedAfterItsWrite(series, monkeypatch)
    path = tmp_path / "copy.jser"
    series.saveJser(str(path))
    with Series.openJser(str(path), progress=NullProgressReporter) as other:
        _draw(other, "another", LAST)
        series.importTraces(other, srange=(LAST, LAST + 1), import_obj_attrs=False)
    assert _onFile(series, "another") == [LAST]
    series.loadSection(LAST).save()
    _checkGone(series)


@pytest.mark.parametrize("then", ["delete", "import and undo"])
def test_a_delete_stopped_after_its_write_ends_when_the_object_goes_on(
        series, monkeypatch, tmp_path, then):
    """Ctrl+C lands once the last file is written, and the object is drawn
    again on another section. That file has nothing left to wait for."""
    states = SeriesStates(series)
    _stoppedAfterItsWrite(series, monkeypatch, states)
    _draw(series, OBJECT, 0)
    if then == "delete":
        series.deleteObjects([OBJECT])
        # the second object's: the history shows an object's last delete only
        _checkGone(series, events=["Create object", "Create object", "Delete object"])
        return

    _editLater(series)
    path = tmp_path / "copy.jser"
    series.saveJser(str(path))
    with Series.openJser(str(path), progress=NullProgressReporter) as other:
        _draw(other, OBJECT, 0)
        series.importTraces(
            other, srange=(0, 1), import_obj_attrs=False, flag_conflicts=False, series_states=states)
    states.undoState()
    assert not _onFile(series)
    before = _data(series)
    assert _later(series)["comment"] == LATER["comment"]
    series.loadSection(LAST).save()
    assert _data(series) == before


COLOR = [11, 12, 13]


@contextmanager
def _unreadable(series, snum):
    path = os.path.join(series.getwdir(), series.sections[snum])
    os.rename(path, path + ".away")
    try:
        with pytest.raises(OSError):
            series.loadSection(snum)
        yield
    finally:
        os.rename(path + ".away", path)


def _editElsewhere(series):
    """Change the object on the last section, then draw it and a new object
    there in one save."""
    series.editObjectAttributes([OBJECT], color=tuple(COLOR), sections=[LAST])
    section = series.loadSection(LAST)
    assert [list(t.color) for t in section.contours[OBJECT]] == [COLOR]
    _add(section, "new")
    _add(section, OBJECT)
    section.save()
    section = series.loadSection(LAST)
    assert len(section.contours[OBJECT]) == 2 and len(section.contours["new"]) == 1
    assert _data(series, "new")["history"] == ["Create object"]


def _refusedOnTheFirst(series):
    with _failingWrite():
        series.deleteTracesFromSections([OBJECT], [0])


def test_a_waiting_file_that_cannot_be_read_stops_no_edit_elsewhere(series):
    _refusedOnTheFirst(series)
    with _unreadable(series, 0):
        _editElsewhere(series)


@pytest.mark.parametrize("then", ["read again", "delete elsewhere"])
def test_a_waiting_file_that_cannot_be_read_keeps_the_objects_data(series, then):
    """The file may still have the trace, so the delete goes on waiting."""
    _refusedOnTheFirst(series)
    before = _data(series)
    before["history"].append("Modify object")  # the color
    with _unreadable(series, 0):
        _editElsewhere(series)
        if then == "delete elsewhere":
            series.deleteTracesFromSections([OBJECT], [1, LAST])
    if then == "read again":
        series.loadSection(0).save()
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each) == ([0] if then == "delete elsewhere" else [0, 1, LAST])
            assert _data(each) == before


@pytest.mark.parametrize("readable", [True, False])
def test_a_waiting_file_is_read_once_and_only_for_a_delete(series, monkeypatch, readable):
    """However many objects wait for it."""
    names = [f"many{i}" for i in range(5)]
    for name in names:
        _draw(series, name, 0, 1)
    with _failingWrite():
        series.deleteObjects(names)
    waiting = {(0, name) for name in names}
    section, load, loaded = series.loadSection(1), series.loadSection, []

    def counted(snum):
        loaded.append(snum)
        if not readable:
            raise OSError("not readable")
        return load(snum)

    monkeypatch.setattr(series, "loadSection", counted)
    section.save()
    assert loaded == []
    assert waiting <= set(series.data.unwritten)
    section.deleteTraces([t for name in names for t in section.contours[name]])
    section.save()
    assert loaded == [0]
    assert waiting <= set(series.data.unwritten)
    assert {_data(series, name)["history"][-1] for name in names} == {"Create object"}


@pytest.mark.parametrize("unreadable", ["never", "refresh", "delete", "refresh and delete"])
def test_an_object_drawn_after_a_file_could_not_be_read_is_new(series, monkeypatch, unreadable):
    """Ctrl+C lands once the first file is written. That file then can't be
    read for a while, and the delete is tried again."""
    names, after = [OBJECT, SECOND], Section._afterWrite
    _draw(series, SECOND, 0)

    def stop(section, *args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(Section, "_afterWrite", stop)
        series.deleteObjects(names)
    assert Section._afterWrite is after
    for step, act in {
            "refresh": series.data.refreshObjects, "delete": series.deleteObjects}.items():
        with _unreadable(series, 0) if step in unreadable else nullcontext():
            act(names)
    for name in names:
        assert not _onFile(series, name)
        _draw(series, name, 1)
    _checkNew(series, *names)


def _checkNew(series, *names, events=("Create object", "Delete object", "Create object")):
    """Each object has its traces and nothing of the one deleted before it,
    also in the series file."""
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            for name in names:
                data = _data(each, name)
                assert _onFile(each, name)
                assert data["attributes"] == {"alignment": each.alignment}
                assert data["history"] == list(events)
                assert not (data["groups"] or data["hosts"] or data["travelers"])


REUSES = {
    "draw": lambda s: _draw(s, OBJECT, 0),
    "draw on the same section": lambda s: _draw(s, OBJECT, LAST),
    "refresh": lambda s: (s.data.refresh(), _draw(s, OBJECT, 0)),
}


@pytest.mark.parametrize("how", REUSES)
def test_an_object_drawn_after_a_delete_stopped_at_its_last_write_is_new(
        series, monkeypatch, how):
    _stoppedAfterItsWrite(series, monkeypatch)
    REUSES[how](series)
    _checkNew(series, OBJECT)


def test_a_series_file_saved_after_a_stopped_delete_has_nothing_of_the_object(
        series, monkeypatch):
    _stoppedAfterItsWrite(series, monkeypatch)
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            _checkGone(each)


def test_undo_of_another_action_brings_no_deleted_object_back(series, monkeypatch):
    states = SeriesStates(series)
    _stoppedAfterItsWrite(series, monkeypatch)
    series.editObjectAttributes([SECOND], color=(1, 2, 3), series_states=states)
    states.undoState()
    _draw(series, OBJECT, 0)
    _checkNew(series, OBJECT)


@pytest.mark.parametrize("fails", [0, 1, 2], ids=["readable", "once", "twice"])
def test_a_rename_to_a_deleted_objects_name_keeps_the_renamed_data(series, monkeypatch, fails):
    """It loses nothing, also while nobody can say if the old one is gone."""
    _stoppedAfterItsWrite(series, monkeypatch)
    renamed, load, left = _data(series, SECOND), series.loadSection, [LAST] * fails

    def unreadable(snum):
        if snum in left:
            left.remove(snum)
            raise OSError("not readable")
        return load(snum)

    def rename(states=None):
        series.editObjectAttributes([SECOND], name=OBJECT, series_states=states)

    with monkeypatch.context() as patch:
        patch.setattr(series, "loadSection", unreadable)
        # the second failure stops the rename itself, before it changes anything
        with pytest.raises(OSError, match="not readable") if fails == 2 else nullcontext():
            rename()
    if fails == 2:
        assert _data(series, SECOND)["groups"] == renamed["groups"]
        rename()
    data = _data(series)
    assert data["hosts"] == renamed["hosts"] == [HOST]
    assert set(renamed["groups"]) <= set(data["groups"])
    if not fails:
        assert data["groups"] == renamed["groups"] and not data["travelers"]
        assert data["attributes"]["comment"] == f"comment of {SECOND}"


@pytest.mark.parametrize("step", ["series", "section"])
def test_undo_of_a_stopped_delete_brings_back_the_objects_data(series, monkeypatch, step):
    """Its first file is written and it has no traces left, and Undo puts
    the trace back. The object is the one it was."""
    series.deleteTracesFromSections([OBJECT], [0, 1])
    before, states = _data(series), SeriesStates(series)
    finish = series.data.finishDeletes

    def stop(section=None, **kwargs):
        if section is not None:
            raise KeyboardInterrupt
        finish(**kwargs)

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(series.data, "finishDeletes", stop)
        series.deleteObjects([OBJECT], states)
    assert not _onFile(series)
    if step == "series":
        states.undoState()
    else:
        series.current_section = LAST
        section = series.loadSection(LAST)
        states.undoSection(section)
        section.save()
    assert _onFile(series) == [LAST]
    after = _data(series)
    for data in (before, after):
        del data["history"]
    assert after == before


def test_an_object_drawn_while_the_file_cannot_be_read_keeps_the_data(series):
    """The file may have the trace, and here it has."""
    _refusedOnTheFirst(series)
    with _unreadable(series, 0):
        series.deleteTracesFromSections([OBJECT], [1, LAST])
        before = _data(series)
        _draw(series, OBJECT, 1)
    _draw(series, OBJECT, LAST)
    assert _onFile(series) == [0, 1, LAST]
    assert _data(series) == before


def test_an_object_drawn_again_while_a_file_has_its_trace_keeps_the_data(series):
    _refusedOnTheFirst(series)
    series.deleteTracesFromSections([OBJECT], [1, LAST])
    before = _data(series)
    _draw(series, OBJECT, 1)
    series.loadSection(0).save()
    assert _onFile(series) == [0, 1]
    assert _data(series) == before


def test_a_drawn_object_keeps_what_its_palette_button_gives_it(store, main_window, monkeypatch):
    """Those come with the trace, before the edit is saved."""
    series, field = main_window.series, main_window.field
    _draw(series, OBJECT, LAST)
    series.setAttr(OBJECT, "comment", "old")
    _stoppedAfterItsWrite(series, monkeypatch)
    trace = Trace(OBJECT, (0, 0, 255))
    trace.obj_defaults = {"groups": ["of the button"]}
    field.newTrace([(10, 10), (60, 10), (60, 60)], trace, closed=True)
    field.saveState()
    assert series.object_groups.getObjectGroups(OBJECT) == {"of the button"}
    assert series.getAttr(OBJECT, "comment") != "old"


def _reshape(section, traces):
    section.editTraceShape(traces, [(0, 0), (1, 0), (1, 1)])


def _move(section, traces):
    section.selected_traces = traces
    section.translateTraces(1, 0)


EDITS = {
    "move": _move,
    "reshape": _reshape,
    "resize": lambda section, traces: section.editTraceRadius(traces, 2),
    "color": lambda section, traces: section.editTraceAttributes(
        traces, None, (9, 9, 9), None, (None, None)),
    "another trace": lambda section, traces: _add(section, OBJECT),
}


@pytest.mark.parametrize("how", EDITS)
def test_an_edit_of_a_trace_a_stopped_delete_left_open_keeps_its_data(series, monkeypatch, how):
    """A copy of the section read before the delete still has the trace. Its
    edit brings the same object back, not a new one of that name."""
    before = _data(series)
    section = series.loadSection(LAST)
    _stoppedAfterItsWrite(series, monkeypatch)
    EDITS[how](section, section.contours[OBJECT].getTraces())
    section.save()
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each) == [LAST]
            assert _data(each) == before


def test_an_object_drawn_after_that_trace_is_deleted_too_is_new(series, monkeypatch):
    section = series.loadSection(LAST)
    _stoppedAfterItsWrite(series, monkeypatch)
    section.removeContour(OBJECT)
    series.data.updateSection(section, update_traces=True, all_traces=False)
    section.clearTracking()
    _add(section, OBJECT)
    section.save()
    _checkNew(series, OBJECT)


def _flickered(window):
    window.flickerSections()
    window.save_act.trigger()
    window.flickerSections()


# what the user does between the stopped delete and the move
BEFORE_THE_MOVE = {
    "nothing": lambda window: None,
    "save": lambda window: window.save_act.trigger(),
    "save with the section flickered away": _flickered,
    "refresh": lambda window: window.field.table_manager.recreateTables(refresh_data=True),
    "series action": lambda window: window.field.setUserCol("Column", "value"),
    "drawn and deleted elsewhere": lambda window: (
        _draw(window.series, OBJECT, 1),
        window.series.deleteTracesFromSections([OBJECT], [1]),
    ),
}


@pytest.mark.parametrize("first", BEFORE_THE_MOVE)
def test_a_trace_moved_in_the_window_after_a_stopped_delete_keeps_its_data(
        store, main_window, monkeypatch, tmp_path, first):
    """The trace is still on screen, in a window with nothing to save."""
    series, field = main_window.series, main_window.field
    main_window.changeSection(LAST)
    _draw(series, OBJECT, LAST)
    _draw(series, HOST, 0)
    series.setAttr(OBJECT, "comment", "mine")
    series.object_groups.add("group", OBJECT)
    series.setObjHosts([OBJECT], [HOST])
    field.reload(clear_states=True)
    main_window.save_act.trigger()
    assert not series.modified
    trace, = field.section.contours[OBJECT]
    field.section.selected_traces = [trace]
    _stoppedAfterItsWrite(series, monkeypatch, delete=field.deleteObjects)
    field.section.selected_traces = [trace]
    BEFORE_THE_MOVE[first](main_window)
    assert field.section.contours[OBJECT].getTraces() == [trace]
    field.section.selected_traces = [trace]
    field.translate(1, 0)
    main_window.saveAllData()
    path = str(tmp_path / "copy.jser")
    series.saveJser(path)
    with Series.openJser(path, progress=NullProgressReporter) as opened:
        assert _onFile(opened) == [LAST]
        assert opened.getAttr(OBJECT, "comment") == "mine"
        assert opened.object_groups.getObjectGroups(OBJECT) == {"group"}
        assert opened.getObjHosts(OBJECT) == [HOST]


def test_an_object_drawn_on_the_copy_that_wrote_the_delete_is_new(series, monkeypatch):
    series.deleteTracesFromSections([OBJECT], [0, 1])
    section = _without(series, LAST, OBJECT)
    _stoppedAfterItsWrite(series, monkeypatch, delete=section.save)
    _add(section, OBJECT)
    section.save()
    _checkNew(series, OBJECT)


def test_labels_imported_at_once_end_a_stopped_delete_once(series, monkeypatch, tmp_path):
    """Two sections of one label, whose name a stopped delete left behind, are
    imported by two workers. Both are imported, as one new object."""
    name = "autoseg_7"
    _draw(series, name, LAST)
    series.setAttr(name, "comment", "old")
    _stoppedAfterItsWrite(series, monkeypatch, name=name)
    load, reads, both = series.loadSection, [], threading.Event()
    lock, waiting = conversions._SHARED_SERIES_LOCK, []

    class Lock:
        """The lock, noting a worker that comes while the other has it."""

        def __enter__(self):
            if not lock.acquire(blocking=False):
                waiting.append(1)
                both.set()
                lock.acquire()

        def __exit__(self, *error):
            lock.release()

    def read(n):
        section = load(n)
        if n == LAST:  # only the end of the delete reads it
            reads.append(n)
            # goes on once the other worker reads too, or waits for the lock
            both.set() if len(reads) > 1 else both.wait(60)
            assert both.is_set()
        return section

    labels = np.zeros((32, 32), dtype=np.uint64)
    labels[3:25, 3:25] = 7
    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        patch.setattr(series, "loadSection", read)
        patch.setattr(conversions, "_SHARED_SERIES_LOCK", Lock())
        for job in [pool.submit(_importLabels, tmp_path, series, labels, n) for n in (0, 1)]:
            job.result()
    assert reads == [LAST] and waiting
    assert _onFile(series, name) == [0, 1]
    data = _data(series, name)
    assert data["attributes"].get("comment") in (None, "")
    assert data["history"][-3:] == ["Create object", "Delete object", "Create object"]


OTHER = LAST + 1  # a section the object is not on


def _swap(series):
    series.reorderSections({**{n: n for n in series.sections}, 0: OTHER, OTHER: 0})


# how -> (the renumbering, the section whose file keeps the trace, its new
# number, the numbers of the others)
RENUMBERINGS = {
    "reorder": (_swap, 0, OTHER, [1, LAST]),
    "insert": (lambda s: s.insertSection(LAST, "", 0.00254, 0.05), LAST, LAST + 1, [0, 1]),
    "delete": (lambda s: s.deleteSections([OTHER]), 0, 0, [1, LAST]),
}


@pytest.mark.parametrize("how", RENUMBERINGS)
def test_a_trace_left_on_file_keeps_its_data_when_its_section_is_renumbered(series, how):
    """And when the object is then deleted everywhere else."""
    renumber, snum, now, others = RENUMBERINGS[how]
    with _failingWrite():
        series.deleteTracesFromSections([OBJECT], [snum])
    before = _data(series)
    renumber(series)
    for n in others:
        _without(series, n, OBJECT).save()
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each) == [now]
            assert _data(each) == before


def test_a_delete_waits_for_no_file_of_a_deleted_section(series):
    _refusedOnTheFirst(series)
    series.deleteSections([0])
    series.deleteTracesFromSections([OBJECT], [1, LAST])
    _checkGone(series)


def test_a_stopped_renumbering_keeps_the_data_of_a_trace_left_on_file(series):
    _refusedOnTheFirst(series)
    before, waiting = _data(series), dict(series.data.unwritten)

    class Stop(dict):
        def __len__(self):
            raise KeyboardInterrupt

    real, series._lazy = series._lazy, Stop(dict.fromkeys(series._lazy))
    with pytest.raises(KeyboardInterrupt):
        _swap(series)
    series._lazy = real
    assert series.data.unwritten == waiting
    series.deleteTracesFromSections([OBJECT], [1, LAST])
    assert _onFile(series) == [0]
    assert _data(series) == before


def test_a_refused_redo_keeps_the_host_of_a_trace_still_on_file(series):
    """The object is on one section only."""
    before = _data(series)
    _refusedStep(series, "redo", LAST)
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        for each in (series, opened):
            assert _onFile(each) == [LAST]
            for links in ("hosts", "travelers"):
                assert _data(each)[links] == before[links]
