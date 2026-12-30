"""A save that fails takes nothing from the objects whose traces it deletes.

Deleting an object's last trace deletes the object: its attributes, groups,
host links and history go. The save did that before it wrote the section file,
so a write that failed left the trace in the file and lost the rest. Now the
object goes once the file is written: by that save, or by the next one of the
section that works. A save that writes the trace back, or an import that takes
it, ends the wait, and the object keeps its data.
"""
import errno
from contextlib import contextmanager

import pytest

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.func.state_manager import SeriesStates
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Section, Series, hybrid_store, log, store_open
from PyReconstruct.modules.datatypes.trace import Trace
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


def _checkGone(series, name=OBJECT):
    data = _data(series, name)
    assert data.pop("history") == ["Create object", "Delete object"]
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
    series.saveJser()
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as opened:
        assert not _onFile(opened)
        assert _later(opened) == LATER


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
