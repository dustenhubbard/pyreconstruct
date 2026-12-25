"""Z-traces, 3D scenes and flag deletes by name miss no section.

They load the sections the series data lists for the object or flag, and used
to load every section. The list can lack sections: after a save that failed, a
refresh that stopped part way, a reorder or insert from a script, and a write
by another Series or program in the same folder, also while the series opens.
They read each section whose file may hold what the list lacks too
(SeriesData.uncertainSections), and leave the list as it is.

Each command runs first, with nothing asked of the list before it, and is
checked against the section files, with the local store off and on.
"""
import copy
import os
import shutil
import sys

import pytest

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.backend.volume.generate_volumes import generateVolumes
from PyReconstruct.modules.constants import fast_dumps
from PyReconstruct.modules.datatypes import Flag, Section, Series, section_rows
from PyReconstruct.modules.datatypes.contour import Contour
from PyReconstruct.modules.datatypes.series import SeriesSaveError
from PyReconstruct.modules.datatypes.series_data import SeriesData
from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_followups import _select_in_field
from tests.test_undo_object_followups import _draw

window, store = rollback.window, rollback.store
pytestmark = pytest.mark.gui

# on sections 40 to 46 of the fixture's 198
OBJECT = "d03p12"
HOLDING = set(range(40, 47))


def _on_file(series, name=OBJECT):
    return {
        n for n in series.sections
        if name in (contours := series.loadSection(n).contours)
        and not contours[name].isEmpty()
    }


def _flagged(series, name="mine"):
    return {
        n for n in series.sections
        if any(f.name == name for f in series.loadSection(n).flags)
    }


def _addFlags(series, snums, name="mine"):
    for n in snums:
        section = series.loadSection(n)
        section.addFlag(Flag(name, 1, 1, n, (255, 0, 0)))
        section.save()


def _failWrites(monkeypatch, snum):
    """A disk that is full whenever section snum is written."""
    write = Section._writeFile

    def fail(section, data):
        if section.n == snum:
            raise OSError("disk full")
        return write(section, data)

    monkeypatch.setattr(Section, "_writeFile", fail)


def _failReads(monkeypatch, *snums):
    load = Series.loadSection

    def fail(series, snum):
        if snum in snums:
            raise OSError(f"read error: {snum}")
        return load(series, snum)

    monkeypatch.setattr(Series, "loadSection", fail)


# Each breaks the list one way and returns the sections that hold OBJECT


def _nothing(window, monkeypatch):
    return HOLDING


def _failedDelete(window, monkeypatch):
    with monkeypatch.context() as m:
        _failWrites(m, 40)
        with pytest.raises(OSError, match="disk full"):
            window.series.deleteTracesFromSections([OBJECT], [40])
    window.saveAllData()
    return HOLDING


def _failedRename(window, monkeypatch):
    with monkeypatch.context() as m:
        _failWrites(m, 46)
        with pytest.raises(OSError, match="disk full"):
            window.series.editObjectAttributes([OBJECT], name="other", sections=[46])
    window.saveAllData()
    return HOLDING


def _stoppedRefresh(window, monkeypatch):
    with monkeypatch.context() as m:
        _failReads(m, 43)
        with pytest.raises(OSError, match="read error"):
            window.series.data.refresh(show_progress=False)
    return HOLDING


def _swap(window, monkeypatch):
    series = window.series
    series.reorderSections({n: {0: 40, 40: 0}.get(n, n) for n in series.sections})
    return HOLDING - {40} | {0}


def _insert(window, monkeypatch):
    window.series.insertSection(40, "blank", 0.00254, 0.05)
    return {n + 1 for n in HOLDING}


def _otherSeries(window, monkeypatch):
    series = window.series
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as other:
        section = other.loadSection(55)
        section.addTrace(other.loadSection(41).contours[OBJECT][0].copy())
        section.save()
        assert _on_file(series) == HOLDING | {55}, "fixture premise: one folder"
        # used while both are open: closing the other removes the folder
        yield HOLDING | {55}


BREAKS = [_nothing, _failedDelete, _failedRename, _stoppedRefresh, _swap, _insert]


@pytest.fixture(params=BREAKS, ids=lambda f: f.__name__.strip("_"))
def holding(request, store, window, monkeypatch):
    expected = request.param(window, monkeypatch)
    assert _on_file(window.series) == expected, "fixture premise"
    return expected


@pytest.fixture
def shared(store, window, monkeypatch):
    """Another Series wrote OBJECT onto section 55 of the same folder."""
    yield from _otherSeries(window, monkeypatch)


def _ztrace(series, cross_sectioned):
    series.createZtrace(OBJECT, cross_sectioned)
    return {p[2] for p in series.ztraces[f"{OBJECT}_zlen"].points}


def _checkScene(series, holding):
    series.setAttr(OBJECT, "3D_mode", "spheres")
    meshes, _, failures = generateVolumes(series, [{"name": OBJECT}], [])
    if series.sections.keys() - series.data["sections"].keys():
        # a mesh needs the thickness of every section: it says it has none
        assert meshes == [] and [f["name"] for f in failures] == [OBJECT]
        return
    assert failures == []
    (mesh,) = meshes
    traces = sum(len(series.loadSection(n).contours[OBJECT]) for n in holding)
    # 42 vertices to a sphere, one sphere to a trace
    assert len(mesh["vertices"]) == 42 * traces


COMMANDS = {
    "one point a section": lambda series, holding: _ztrace(series, True) == holding,
    "one point a trace": lambda series, holding: _ztrace(series, False) == holding,
    "scene": lambda series, holding: _checkScene(series, holding) is None,
}
command = pytest.mark.parametrize("command", COMMANDS.values(), ids=COMMANDS)


@command
def test_the_first_command_reaches_every_section(holding, window, command):
    assert command(window.series, holding)


@command
def test_another_series_on_the_folder_is_seen(shared, window, command):
    assert command(window.series, shared)


def _listed(series):
    """What the series data and the series say, without the section files."""
    return (
        {
            name: {n: len(traces) for n, traces in obj.traces.items()}
            for name, obj in series.data["objects"].items()
        },
        {n: [f.name for f in row["flags"]] for n, row in series.data["sections"].items()},
        series.data.object_ids.state(),
        copy.deepcopy(series.obj_attrs),
        len(series.log_set.all_logs),
    )


def test_a_command_leaves_the_list_as_it_is(shared, window):
    """Bringing it up to date would change what other commands do: Split
    could write into a locked object, and an object lose its alignment."""
    series = window.series
    series.setAttr(OBJECT, "alignment", "default")
    series.setAttr(OBJECT, "3D_mode", "spheres")
    listed = _listed(series)
    generateVolumes(series, [{"name": OBJECT}], [])
    assert series.flagSectionsToRead(["mine"]) == {55}
    assert _listed(series) == listed
    series.createZtrace(OBJECT, log_event=False)
    assert _listed(series) == listed
    assert series.getObjectSections([OBJECT]) == HOLDING


def test_an_unsaved_delete_is_read_until_it_is_saved(store, window):
    """The file has the trace until the window saves."""
    series, field = window.series, window.field
    window.changeSection(41)
    _draw(window, OBJECT)
    window.saveAllData()
    assert series.sectionsToRead([]) == set()
    _select_in_field(window, [OBJECT])
    field.deleteTraces()
    assert series.getObjectSections([OBJECT]) == HOLDING - {41}
    assert 41 in _on_file(series), "fixture premise: not saved"
    assert series.sectionsToRead([OBJECT]) == HOLDING
    window.saveAllData()
    assert _on_file(series) == series.sectionsToRead([OBJECT]) == HOLDING - {41}


def test_an_unsaved_flag_delete_is_read_until_it_is_saved(store, window):
    series, field = window.series, window.field
    window.changeSection(41)
    field.placeFlag("mine", 5, 5, (255, 0, 0), "")
    window.saveAllData()
    assert series.flagSectionsToRead(["mine"]) == {41}
    field.section.flags.clear()
    series.data.updateSection(field.section)
    assert series.flagSectionsToRead(["mine"]) == _flagged(series) == {41}
    window.saveAllData()
    assert series.flagSectionsToRead(["mine"]) == _flagged(series) == set()


def test_a_save_that_updates_part_of_the_list_is_read(store, window):
    """A script adds one trace as Section does and one past it. The save
    brings the list up to date for the first alone."""
    series = window.series
    section = series.loadSection(20)
    donor = series.loadSection(41).contours[OBJECT][0]
    past, tracked = donor.copy(), donor.copy()
    tracked.name = "tracked"
    section.addTrace(tracked)
    section.contours[OBJECT] = Contour(OBJECT, [past])
    section.save()
    assert series.getObjectSections([OBJECT]) == HOLDING, "fixture premise"
    assert _ztrace(series, True) == _on_file(series) == HOLDING | {20}


def test_a_section_whose_update_stopped_is_read(store, window, monkeypatch):
    """The names it measures again are off the list until it has."""
    series = window.series
    section = series.loadSection(41)
    assert series.sectionsToRead([]) == set()

    def stop(*args, **kwargs):
        raise MemoryError("stopped")

    with monkeypatch.context() as m:
        m.setattr(SeriesData, "addTrace", stop)
        with pytest.raises(MemoryError):
            series.data.updateSection(section, update_traces=True, trace_names=[OBJECT])
    assert series.getObjectSections([OBJECT]) == HOLDING - {41}, "fixture premise"
    assert _ztrace(series, True) == HOLDING


def test_a_moved_section_saved_from_the_window_is_read(store, window):
    """The window has an unsaved trace when a script renumbers the section.
    Its save leaves the series data alone, whose row is another section's."""
    series, field = window.series, window.field
    window.changeSection(20)
    _draw(window, OBJECT)
    series.reorderSections({n: {20: 88, 88: 20}.get(n, n) for n in series.sections})
    assert {20, 88} <= series.sectionsToRead([OBJECT])
    field.section.save(update_series_data=False)
    assert _on_file(series) == HOLDING | {88}, "fixture premise"
    assert _ztrace(series, True) == HOLDING | {88}


def test_a_file_whose_state_cannot_be_told_is_read(shared, window, monkeypatch):
    series = window.series
    stat, path = os.stat, os.path.join(series.getwdir(), series.sections[55])

    def refused(fp, *args, **kwargs):
        if fp == path:
            raise PermissionError("no access")
        return stat(fp, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(os, "stat", refused)
        sections = series.sectionsToRead([OBJECT])
    assert sections == shared


def _writtenByAnother(series, snum):
    """Another program puts a flag in a section's file."""
    section = series.loadSection(snum)
    section.addFlag(Flag("mine", 1, 1, snum, (255, 0, 0)))
    Section._writeFile(section, fast_dumps(section.getDict()))


def test_a_file_written_during_a_refresh_is_read(store, window, monkeypatch):
    series = window.series
    add = SeriesData.addOpenedSection
    late = []

    def addThenWritten(data, section):
        add(data, section)
        if section.n == 60 and not late:
            late.append(60)
            _writtenByAnother(series, 60)

    with monkeypatch.context() as m:
        m.setattr(SeriesData, "addOpenedSection", addThenWritten)
        series.data.refresh(show_progress=False)
    assert late and series.flagSectionsToRead(["mine"]) == _flagged(series) == {60}


@pytest.mark.parametrize("stop", ["rows emptied", 0, 100, "files noted"])
def test_a_refresh_stopped_while_it_notes_the_files(store, window, monkeypatch, stop):
    """Stopped just before, at a section, and just after."""
    series = window.series
    state, record = SeriesData.fileState, SeriesData.recordFiles

    def atSection(data, n):
        if n == stop:
            raise KeyboardInterrupt
        return state(data, n)

    def rowsEmptied(data, name, value):
        object.__setattr__(data, name, value)
        if name == "data":
            raise KeyboardInterrupt

    def filesNoted(data):
        record(data)
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        if stop == "rows emptied":
            m.setattr(SeriesData, "__setattr__", rowsEmptied)
        elif stop == "files noted":
            m.setattr(SeriesData, "recordFiles", filesNoted)
        else:
            m.setattr(SeriesData, "fileState", atSection)
        with pytest.raises(KeyboardInterrupt):
            series.data.refresh(show_progress=False)
    assert _ztrace(series, True) == HOLDING


def test_a_section_cleared_from_the_list_is_read(store, window):
    series = window.series
    series.data.clearSection(40)
    assert series.getObjectSections([OBJECT]) == HOLDING - {40}, "fixture premise"
    assert _ztrace(series, True) == HOLDING


@pytest.fixture(params=["small", "large"])
def saved(request, store, window, monkeypatch, tmp_path):
    """(path, file) of a .jser with the flag "mine" on section 8, to open, and
    what another program writes for section 55: OBJECT and the flag on it.

    A large series reads its rows in worker processes, from the bytes the
    open unpacked. With the store on they come from the store.
    """
    if request.param == "large":
        if store == "store on":
            pytest.skip("only an open from the .jser starts the workers")
        monkeypatch.setattr(section_rows, "PARALLEL_MIN_BYTES", 0)
        monkeypatch.setattr(section_rows, "MAIN_GUARDED", True)
        monkeypatch.setattr(section_rows, "PARALLEL_MAX_WORKERS", 2)
        monkeypatch.setattr(os, "cpu_count", lambda: 8)
    path = str(tmp_path / "again.jser")
    shutil.copyfile(window.series.jser_fp, path)
    with Series.openJser(path, progress=NullProgressReporter) as series:
        _addFlags(series, (8,))
        series.saveJser()
        section = series.loadSection(55)
        section.addTrace(series.loadSection(41).contours[OBJECT][0].copy())
        section.addFlag(Flag("mine", 1, 1, 55, (255, 0, 0)))
        return path, fast_dumps(section.getDict())


def _openThenWritten(saved, at_last_move=None):
    """Open the series. Section 55's file is replaced once the files are in
    the working folder, before the series is built: at the next progress step
    or, with a monkeypatch as at_last_move, as the last move returns."""
    path, data = saved
    folder = os.path.join(os.path.dirname(path), ".again")
    replace = os.replace
    late = []

    def written():
        if late or not os.path.exists(os.path.join(folder, "again.ser")):
            return
        late.append(55)
        another = os.path.join(os.path.dirname(path), "another")
        with open(another, "wb") as f:
            f.write(data)
        replace(another, os.path.join(folder, "again.55"))

    def replaceThenWritten(src, dst, **kwargs):
        replace(src, dst, **kwargs)
        written()

    class AnotherProgram(NullProgressReporter):
        def set_progress(self, percent):
            written()

    if at_last_move:
        at_last_move.setattr(os, "replace", replaceThenWritten)
    series = Series.openJser(path, progress=AnotherProgram)
    series.setProgressReporter(NullProgressReporter)
    assert late, "fixture premise"
    return series


@command
def test_a_file_written_while_the_series_opens_is_read(saved, command):
    with _openThenWritten(saved) as series:
        assert series.data.uncertainSections() == {55}
        assert command(series, HOLDING | {55})
        assert _on_file(series) == HOLDING | {55}, "fixture premise"


def test_a_file_written_as_the_last_one_is_moved_is_read(saved, monkeypatch):
    with _openThenWritten(saved, monkeypatch) as series:
        assert series.data.uncertainSections() == {55}


def test_a_flag_written_while_the_series_opens_is_deleted_by_name(saved, window, qapp):
    window.openSeries(_openThenWritten(saved), query_prev=False)
    series = window.series
    assert series.jser_fp == saved[0], "fixture premise"
    table, select = _flagList(window, qapp, 8)
    select()
    table.deleteFlagName()
    assert _flagged(series) == set()


def test_an_open_leaves_no_file_to_read_again(saved):
    with Series.openJser(saved[0], progress=NullProgressReporter) as series:
        assert series.sectionsToRead([OBJECT]) == HOLDING
        assert series.flagSectionsToRead(["mine"]) == {8}


@pytest.mark.skipif(os.name == "nt", reason="file names are not bytes on Windows")
def test_an_open_by_another_spelling_of_the_path(saved):
    """The path as text can differ from the names a listing gives, for the
    same file."""
    path = os.path.join(os.path.dirname(saved[0]), "caf\u00e9.jser")
    os.rename(saved[0], path)
    spelled = os.fsencode(path).decode("ascii", "surrogateescape")
    assert spelled != path and os.path.samefile(spelled, path), "fixture premise"
    with Series.openJser(spelled, progress=NullProgressReporter) as series:
        assert series.sectionsToRead([OBJECT]) == HOLDING


def _thenWritten(monkeypatch, fp):
    """Something else replaces the file at fp right after its next write."""
    replace = atomic_io.replace_with_retry
    left = [os.path.basename(fp)]

    def replaceThenWritten(src, dst, *args, **kwargs):
        replace(src, dst, *args, **kwargs)
        if os.path.basename(dst) in left:
            left.clear()
            another = os.path.join(os.path.dirname(dst), "another")
            shutil.copyfile(dst, another)
            replace(another, dst)

    monkeypatch.setattr(atomic_io, "replace_with_retry", replaceThenWritten)
    return left


def test_a_file_written_right_after_a_save_is_read(store, window, monkeypatch):
    series = window.series
    left = _thenWritten(monkeypatch, series.sections[30])
    _addFlags(series, (30,))
    assert left == [], "fixture premise"
    assert series.sectionsToRead([]) == {30}


@pytest.fixture
def stubbed(store, window, tmp_path):
    """A series opened from the local store, every section file a stub."""
    if store == "store off":
        pytest.skip("only an open from the store writes stubs")
    path = str(tmp_path / "again.jser")
    shutil.copyfile(window.series.jser_fp, path)
    Series.openJser(path, progress=NullProgressReporter).close()
    with Series.openJser(path, progress=NullProgressReporter) as series:
        assert series._lazy == set(series.sections), "fixture premise"
        yield series


def test_a_section_read_from_its_stub_is_not_read_again(stubbed):
    """Its first load puts the section's file in place of the stub."""
    stubbed.loadSection(65)
    assert 65 not in stubbed._lazy
    assert stubbed.sectionsToRead([OBJECT]) == HOLDING


def test_a_file_written_right_after_its_stub_is_filled_is_read(stubbed, monkeypatch):
    left = _thenWritten(monkeypatch, stubbed.sections[65])
    stubbed.loadSection(65)
    assert left == [], "fixture premise"
    assert stubbed.sectionsToRead([]) == {65}


def test_a_save_builds_the_trace_data_of_the_object_it_changes_alone(stubbed):
    """An open from the store leaves each object's trace data to be built when
    it is first read. The look at every name a saved section has reads none."""
    objects = stubbed.data["objects"]
    assert all(obj.columnRows() for obj in objects.values()), "fixture premise"
    section = stubbed.loadSection(41)
    assert len(section.contours) > 1, "fixture premise"
    section.addTrace(section.contours[OBJECT][0].copy())
    section.save()
    assert [n for n, obj in objects.items() if not obj.columnRows()] == [OBJECT]
    assert stubbed.sectionsToRead([]) == set()
    on = {name: {n for n in stubbed.sections if obj.isOn(n)} for name, obj in objects.items()}
    assert on == {name: set(obj.traces) for name, obj in objects.items()}


def test_a_write_that_raised_after_replacing_the_file_counts(store, window, monkeypatch):
    series = window.series
    write = Section._writeFile

    def replaceThenRaise(section, data):
        write(section, data)
        raise OSError("reported late")

    with monkeypatch.context() as m:
        m.setattr(Section, "_writeFile", replaceThenRaise)
        with pytest.raises(OSError, match="reported late"):
            series.deleteTracesFromSections([OBJECT], [40])
    assert series.sectionsToRead([OBJECT]) == _on_file(series) == HOLDING - {40}


def test_a_save_after_a_failed_one_ends_the_extra_reads(store, window, monkeypatch):
    series = window.series
    _failedDelete(window, monkeypatch)
    assert series.sectionsToRead([]) == {40}
    section = series.loadSection(40)
    for trace in list(section.contours[OBJECT]):
        section.removeTrace(trace)
    section.save()
    assert series.sectionsToRead([]) == set()
    assert series.sectionsToRead([OBJECT]) == _on_file(series) == HOLDING - {40}


def test_a_refresh_after_a_failed_save_ends_the_extra_reads(store, window, monkeypatch):
    series = window.series
    _failedDelete(window, monkeypatch)
    assert series.sectionsToRead([]) == {40}
    series.data.refresh(show_progress=False)
    assert series.sectionsToRead([]) == set()
    assert series.sectionsToRead([OBJECT]) == _on_file(series) == HOLDING


def test_a_failed_import_ends_with_no_extra_reads(store, window, monkeypatch, tmp_path):
    """It wrote the first section, which is put back and measured again."""
    series = window.series
    first, second = sorted(series.sections)[:2]
    source = rollback._other_series(window, tmp_path)
    assert series.sectionsToRead([]) == set(), "fixture premise"
    load, write, wrote, raised = Series.loadSection, Section._writeFile, [], []

    def unreadable(s, snum):
        if s is not series and snum == second:
            raise OSError("read error")
        return load(s, snum)

    def written(section, data):
        wrote.append(section.n)
        return write(section, data)

    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(str(exc[1])))
    rollback._choose(monkeypatch, source)
    with monkeypatch.context() as m:
        m.setattr(Series, "loadSection", unreadable)
        m.setattr(Section, "_writeFile", written)
        window.importfromseries_act.trigger()
    assert raised == ["read error"] and first in wrote, "fixture premise"
    assert series.sectionsToRead([]) == set()


def _flagList(window, qapp, snum):
    """The window's flag list with its row for the flag on snum selected."""
    window.field.openList("flag")
    qapp.processEvents()
    table = window.field.table_manager.tables["flag"][-1]

    def select():
        table.table.selectRow(
            next(i for i, f in enumerate(table.displayed_flags) if f.snum == snum)
        )
        assert [f.snum for f in table.getSelected()] == [snum]

    return table, select


def test_deleting_flags_by_name_again_after_a_failed_save(store, window, monkeypatch, qapp):
    series = window.series
    window.changeSection(4)
    _addFlags(series, (12, 15))
    table, select = _flagList(window, qapp, 15)
    with monkeypatch.context() as m:
        _failWrites(m, 12)
        select()
        with pytest.raises(OSError, match="disk full"):
            table.deleteFlagName()
    select()
    table.deleteFlagName()
    assert _flagged(series) == set()


def test_deleting_flags_by_name_after_a_stopped_refresh(store, window, monkeypatch, qapp):
    series = window.series
    _addFlags(series, (10, 60))
    table, select = _flagList(window, qapp, 10)
    with monkeypatch.context() as m:
        _failReads(m, 43)
        with pytest.raises(OSError, match="read error"):
            table.refresh()
    select()
    table.deleteFlagName()
    assert _flagged(series) == set()


def test_deleting_flags_by_name_another_series_added(store, window, qapp):
    series = window.series
    _addFlags(series, (8,))
    table, select = _flagList(window, qapp, 8)
    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as other:
        _addFlags(other, (55,))
        select()
        table.deleteFlagName()
        assert _flagged(series) == set()


def test_a_ztrace_is_kept_when_a_section_of_its_object_cannot_be_read(store, window, monkeypatch):
    series = window.series
    series.createZtrace(OBJECT)
    points = list(series.ztraces[f"{OBJECT}_zlen"].points)
    _failReads(monkeypatch, 43)
    with pytest.raises(OSError, match="read error: 43"):
        series.createZtrace(OBJECT)
    assert list(series.ztraces[f"{OBJECT}_zlen"].points) == points


@pytest.fixture
def work(monkeypatch):
    """(sections loaded, files looked at) since the last clear."""
    loads, looks = [], []
    load, look = Series.loadSection, SeriesData.fileState
    monkeypatch.setattr(
        Series, "loadSection", lambda self, n: loads.append(n) or load(self, n))
    monkeypatch.setattr(
        SeriesData, "fileState", lambda self, n: looks.append(n) or look(self, n))
    return loads, looks


def test_a_command_looks_at_each_file_once_and_reads_no_other(store, window, work):
    """Not the first time after an open, whose stubs the first load replaces,
    nor after the window's own saves."""
    series = window.series
    loads, looks = work
    count = len(series.sections)

    def cost(command):
        loads.clear()
        looks.clear()
        command()
        return sorted(loads), len(looks)

    window.changeSection(41)
    window.changeSection(90)
    _draw(window, OBJECT)
    window.saveAllData()
    holding = sorted(HOLDING | {90})
    # a stub filled by the first pass is looked at twice more
    read, looked = cost(lambda: series.createZtrace(OBJECT))
    assert read == holding and count <= looked <= count + 2 * len(holding)
    assert cost(lambda: series.createZtrace(OBJECT)) == (holding, count)
    assert cost(lambda: generateVolumes(series, [{"name": OBJECT}], [])) == (holding, count)
    assert cost(lambda: series.flagSectionsToRead(["mine"])) == ([], count)
    series.deleteObjects([OBJECT])
    assert cost(lambda: series.createZtrace(OBJECT)) == ([], count)


def test_save_as_reads_no_other_section(store, window, tmp_path):
    series = window.series
    series.saveAs(str(tmp_path / "renamed.jser"))
    assert series.sectionsToRead([OBJECT]) == HOLDING


def test_a_failed_save_as_reads_no_other_section(store, window, tmp_path, monkeypatch):
    """The working folder is moved back."""
    series = window.series
    folder = series.getwdir()

    def full(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(Series, "saveJser", full)
        with pytest.raises(SeriesSaveError, match="disk full"):
            series.saveAs(str(tmp_path / "renamed.jser"))
    assert series.getwdir() == folder, "fixture premise"
    assert series.sectionsToRead([OBJECT]) == HOLDING
