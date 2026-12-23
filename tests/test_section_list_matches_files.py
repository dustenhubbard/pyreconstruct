"""Commands that skip sections see every section that holds the object or flag.

Copy, delete, bulk edits, 3D, z-traces and the flag commands load only the
sections the series data lists. The list used to lack sections after a save
that failed, a refresh that stopped part way, a reorder or insert from a
script, and a write by another Series on the same folder, and the commands
left those sections out without a word (SeriesData.readChangedSections).

Everything here is checked against the section files, or against a copy saved
and opened again, with the local store off and on.
"""
import os

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.backend.volume.export_volumes import get_3D_meshes
from PyReconstruct.modules.backend.volume.generate_volumes import generateVolumes
from PyReconstruct.modules.datatypes import Flag, Section, Series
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


def _checkEach(series, holding, tmp_path=None):
    """The z-traces, the scene mesh, the exported mesh and the list, then a
    delete, against the sections that hold the object."""
    assert series.getObjectSections([OBJECT]) == holding
    for cross_sectioned in (True, False):
        series.createZtrace(OBJECT, cross_sectioned)
        points = {p[2] for p in series.ztraces[f"{OBJECT}_zlen"].points}
        assert points == holding

    series.setAttr(OBJECT, "3D_mode", "spheres")
    (mesh,), _, failures = generateVolumes(series, [{"name": OBJECT}], [])
    assert not failures
    exported = get_3D_meshes(series, [OBJECT])[OBJECT].generate3D()
    traces = sum(len(series.loadSection(n).contours[OBJECT]) for n in holding)
    # 42 vertices to a sphere, one sphere to a trace
    assert len(mesh["vertices"]) == len(exported["vertices"]) == 42 * traces

    if tmp_path is not None:
        path = str(tmp_path / "saved.jser")
        series.saveJser(path)
        with Series.openJser(path, progress=NullProgressReporter) as saved:
            assert _on_file(saved) == holding
            assert {p[2] for p in saved.ztraces[f"{OBJECT}_zlen"].points} == holding

    series.deleteObjects([OBJECT])
    assert _on_file(series) == set()
    assert OBJECT not in series.data["objects"]


def test_each_command_reaches_every_section(holding, window, tmp_path):
    _checkEach(window.series, holding, tmp_path)


def test_another_series_on_the_folder_is_seen(shared, window):
    _checkEach(window.series, shared)


def test_a_copy_and_a_recolor_reach_every_section(holding, window):
    series = window.series
    series.copyObjects([OBJECT])
    assert _on_file(series, f"{OBJECT}_copy") == holding
    series.editObjectAttributes([OBJECT], color=(1, 2, 3))
    for n in holding:
        assert {tuple(t.color) for t in series.loadSection(n).contours[OBJECT]} == {(1, 2, 3)}


def test_a_rename_on_some_sections_knows_where_the_object_is_left(store, window, monkeypatch):
    """A rename on every section the object is on leaves none of it, so its
    attributes move. The list named a section it was no longer on."""
    series = window.series
    _swap(window, monkeypatch)
    series.setAttr(OBJECT, "comment", "here")
    series.editObjectAttributes([OBJECT], name="moved", sections=[0, *range(41, 47)])
    assert _on_file(series, "moved") == {0, *range(41, 47)}
    assert series.getAttr("moved", "comment") == "here"
    assert OBJECT not in series.obj_attrs


def test_a_save_after_a_reorder_deletes_no_object(store, window):
    """The list still has an object under the number its section had. A save
    of the section that has the number now must not take it for deleted, which
    dropped its attributes and host links and logged the delete."""
    series, only = window.series, "only_here"
    section = series.loadSection(0)
    trace = series.loadSection(41).contours[OBJECT][0].copy()
    trace.name = only
    section.addTrace(trace)
    section.save()
    series.setAttr(only, "comment", "kept")
    series.host_tree.add(only, [OBJECT])
    _swap(window, None)
    assert _on_file(series, only) == {40}, "fixture premise"

    section = series.loadSection(0)
    section.addTrace(section.contours[OBJECT][0].copy())
    section.save()

    assert series.getAttr(only, "comment") == "kept"
    assert series.host_tree.getHosts(only) == [OBJECT]
    assert not [
        entry for entry in series.log_set.all_logs
        if entry.obj_name == only and entry.event == "Delete object"
    ]
    assert series.getObjectSections([only]) == {40}
    assert series.getObjectSections([OBJECT]) == _on_file(series)


def test_deleting_the_last_trace_again_after_a_failed_save(store, window, monkeypatch):
    series = window.series
    window.changeSection(3)
    _draw(window, "single")
    window.saveAllData()
    with monkeypatch.context() as m:
        _failWrites(m, 3)
        with pytest.raises(OSError, match="disk full"):
            series.deleteObjects(["single"])
    assert series.getObjectSections(["single"]) == _on_file(series, "single") == {3}
    series.deleteObjects(["single"])
    assert _on_file(series, "single") == set()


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


def test_a_section_that_cannot_be_read_again_stops_the_command(store, window, monkeypatch):
    """The z-trace there was, the history and the files stay as they are."""
    series = window.series
    series.createZtrace(OBJECT)
    points = list(series.ztraces[f"{OBJECT}_zlen"].points)
    _failedDelete(window, monkeypatch)
    logs = len(series.log_set.all_logs)
    _failReads(monkeypatch, 40)
    commands = [
        lambda: series.createZtrace(OBJECT),
        lambda: series.deleteObjects([OBJECT]),
        lambda: series.copyObjects([OBJECT]),
        lambda: series.smoothObject([OBJECT]),
        lambda: series.editObjectAttributes([OBJECT], color=(1, 2, 3)),
        lambda: generateVolumes(series, [{"name": OBJECT}], []),
        lambda: get_3D_meshes(series, [OBJECT]),
        # not on it, as far as anyone can tell
        lambda: series.getObjectSections(["square"]),
        lambda: series.getFlagSections(["mine"]),
    ]
    for command in commands:
        with pytest.raises(OSError, match="read error: 40"):
            command()
    monkeypatch.undo()
    assert list(series.ztraces[f"{OBJECT}_zlen"].points) == points
    assert len(series.log_set.all_logs) == logs
    assert _on_file(series) == HOLDING


def test_a_ztrace_is_kept_when_a_section_of_its_object_cannot_be_read(store, window, monkeypatch):
    series = window.series
    series.createZtrace(OBJECT)
    points = list(series.ztraces[f"{OBJECT}_zlen"].points)
    _failReads(monkeypatch, 43)
    with pytest.raises(OSError, match="read error: 43"):
        series.createZtrace(OBJECT)
    assert list(series.ztraces[f"{OBJECT}_zlen"].points) == points


def test_a_stopped_refresh_leaves_the_lists_as_they_were(store, window, monkeypatch):
    data = window.series.data
    before = data.data, list(data["sections"]), list(data["objects"])
    _stoppedRefresh(window, monkeypatch)
    assert data.data is before[0]
    assert (list(data["sections"]), list(data["objects"])) == before[1:]


@pytest.mark.parametrize("shown", [True, False], ids=["shown", "b section"])
def test_unsaved_edits_survive_reading_the_file_again(store, window, shown):
    """The window has a trace, a flag and a comment on an object not saved
    yet when another Series writes the section."""
    series, field = window.series, window.field
    window.changeSection(21)
    window.changeSection(20)
    _draw(window, "unsaved")
    field.placeFlag("mine", 5, 5, (255, 0, 0), "")
    series.setAttr("unsaved", "comment", "kept")
    if not shown:
        field.swapABsections()
        assert field.b_section.n == 20
    assert _on_file(series, "unsaved") == set(), "fixture premise: not saved"

    with Series.openJser(series.jser_fp, progress=NullProgressReporter) as other:
        section = other.loadSection(20)
        section.addTrace(other.loadSection(41).contours[OBJECT][0].copy())
        section.addFlag(Flag("theirs", 2, 2, 20, (0, 255, 0)))
        section.save()
        for _ in range(2):
            assert series.getObjectSections(["unsaved"]) == {20}
            assert series.getObjectSections([OBJECT]) == HOLDING | {20}
            assert series.getFlagSections(["mine"]) == {20}
            assert series.getFlagSections(["theirs"]) == {20}
        assert len(series.data["sections"][20]["flags"]) == 2
        assert series.getAttr("unsaved", "comment") == "kept"
        # the window's copy goes over the file, and the list follows the file
        window.saveAllData()
        assert _on_file(series, "unsaved") == series.getObjectSections(["unsaved"]) == {20}
        assert _on_file(series) == series.getObjectSections([OBJECT])
        assert _flagged(series) == series.getFlagSections(["mine"]) == {20}
        assert _flagged(series, "theirs") == series.getFlagSections(["theirs"])


def test_unsaved_edits_survive_a_failed_section_save(store, window, monkeypatch):
    series = window.series
    window.changeSection(20)
    _draw(window, "unsaved")
    with monkeypatch.context() as m:
        _failWrites(m, 20)
        with pytest.raises(OSError, match="disk full"):
            window.field.section.save()
    assert series.getObjectSections(["unsaved"]) == {20}
    window.saveAllData()
    assert series.getObjectSections(["unsaved"]) == _on_file(series, "unsaved") == {20}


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
    assert series.data.matchesFile(40)
    assert series.getObjectSections([OBJECT]) == _on_file(series) == HOLDING - {40}


def test_a_file_written_during_the_read_is_read_again(store, window, monkeypatch):
    """A write between the look at a file and the end of its read."""
    series = window.series
    _failedDelete(window, monkeypatch)
    load = Series.loadSection
    late = []

    def loadThenWritten(self, snum):
        section = load(self, snum)
        if snum == 40 and not late:
            late.append(snum)
            other = load(self, 40)
            other.addFlag(Flag("mine", 1, 1, 40, (255, 0, 0)))
            Section._writeFile(other, _bytes(other))
        return section

    monkeypatch.setattr(Series, "loadSection", loadThenWritten)
    series.getObjectSections([OBJECT])
    assert late and series.getFlagSections(["mine"]) == {40}


def _bytes(section):
    from PyReconstruct.modules.constants import fast_dumps
    return fast_dumps(section.getDict())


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


def test_a_command_looks_at_each_file_once(store, window, work, monkeypatch):
    """And reads no section again: not the first time after an open, whose
    stubs the first load replaces, and not after the window's own saves."""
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
    scene = [{"name": OBJECT}]
    # a stub filled by the first pass is looked at twice more
    read, looked = cost(lambda: series.createZtrace(OBJECT))
    assert read == holding and count <= looked <= count + 2 * len(holding)
    assert cost(lambda: series.createZtrace(OBJECT)) == (holding, count)
    assert cost(lambda: generateVolumes(series, list(scene), [])) == (holding, count)
    assert cost(lambda: get_3D_meshes(series, [OBJECT])) == (holding, count)
    assert cost(lambda: series.getFlagSections(["mine"])) == ([], count)

    # one look for the whole command, however many objects
    window.changeSection(41)
    names = sorted(window.field.section.contours)
    assert len(names) == 3, "fixture premise"
    window.saveAllData()
    monkeypatch.setattr(window.field.table_manager, "hasFocus", lambda: None)
    _select_in_field(window, names)
    read, looked = cost(lambda: window.field.createZtrace())
    assert count <= looked <= count + 2 * len(set(read))

    # three more for each section written; the window reads its own two again
    read, looked = cost(lambda: series.deleteObjects([OBJECT]))
    assert read == sorted(holding + [41, 90]) and looked <= count + 3 * len(holding)
    assert cost(lambda: series.getObjectSections([OBJECT])) == ([], count)


def test_save_as_reads_no_section_again(store, window, work, tmp_path):
    series = window.series
    series.saveAs(str(tmp_path / "renamed.jser"))
    work[0].clear()
    assert series.getObjectSections([OBJECT]) == HOLDING
    assert work[0] == []


def test_a_file_that_is_gone_is_passed_over_unless_the_object_is_on_it(store, window):
    series = window.series
    series.presentAllSections()
    os.remove(os.path.join(series.getwdir(), series.sections[70]))
    series.createZtrace(OBJECT)
    os.remove(os.path.join(series.getwdir(), series.sections[43]))
    with pytest.raises(OSError):
        series.createZtrace(OBJECT)
    assert {p[2] for p in series.ztraces[f"{OBJECT}_zlen"].points} == HOLDING
