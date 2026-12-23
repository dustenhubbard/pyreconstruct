"""3D scenes, z-traces from an object, and flag edits read only the sections
they need.

Each of these used to load every section of the series: Add to scene and a
scene refresh, Create ztrace from an object, and Mark resolved, Delete flags
and Delete all flags with this name. Series.loadSection is what a pass loads a
section with, so counting its calls counts the sections read.

The results have to be the ones a read of every section gives, and the index
the passes trust (Series.getObjectSections, and the flags in the series data)
has to follow the window's unsaved edits, with the local store off and on.
"""
import numpy as np
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.backend.volume.generate_volumes import generateVolumes
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.flag import Flag
from tests import test_trace_import_rollback_gui as rollback
from tests.test_undo_object_followups import _draw

# the window on a quiet progress reporter, and both store settings
window, store = rollback.window, rollback.store

# on 7 of the fixture's 198 sections
OBJECT = "d03p12"
DRAWN = "scoped_drawn"


@pytest.fixture
def series(real_series):
    real_series.setProgressReporter(NullProgressReporter)
    yield real_series
    real_series.setProgressReporter(None)


@pytest.fixture
def loaded(monkeypatch):
    """The section numbers Series.loadSection is asked for."""
    seen = []
    load = Series.loadSection

    def counting(self, snum):
        seen.append(snum)
        return load(self, snum)

    monkeypatch.setattr(Series, "loadSection", counting)
    return seen


def _every_section(monkeypatch, series):
    """Make the passes read every section, as they did before."""
    for finder in ("getObjectSections", "indexedSections"):
        monkeypatch.setattr(series, finder, lambda names: set(series.sections))


def _few(series, name=OBJECT):
    holding = series.getObjectSections([name])
    assert 1 < len(holding) < len(series.sections) / 10, "fixture premise"
    return sorted(holding)


@pytest.mark.parametrize("mode", ["surface", "spheres", "contours"])
def test_a_scene_build_reads_the_objects_sections_and_gives_the_same_mesh(
        series, loaded, monkeypatch, mode):
    series.setAttr(OBJECT, "3D_mode", mode)
    holding = _few(series)

    (mesh,), _, failures = generateVolumes(series, [{"name": OBJECT}], [])
    assert not failures
    assert loaded == holding

    loaded.clear()
    _every_section(monkeypatch, series)
    (full,), _, failures = generateVolumes(series, [{"name": OBJECT}], [])
    assert not failures
    assert loaded == sorted(series.sections)
    assert mesh.keys() == full.keys()
    for part in ("vertices", "faces"):
        np.testing.assert_array_equal(np.asarray(mesh[part]), np.asarray(full[part]))


def test_a_scene_of_ztraces_alone_reads_no_section_for_objects(series, loaded):
    series.createZtrace(OBJECT)
    loaded.clear()

    calls = []
    enumerate_sections = series.enumerateSections

    def watched(*args, **kwargs):
        for snum, section in enumerate_sections(*args, **kwargs):
            calls.append(snum)
            yield snum, section

    series.enumerateSections = watched
    try:
        meshes, _, failures = generateVolumes(series, [], [{"name": f"{OBJECT}_zlen"}])
    finally:
        del series.enumerateSections
    assert len(meshes) == 1 and not failures
    assert calls == []


def test_a_scene_build_passes_over_an_unreadable_section_without_the_object(
        series, monkeypatch):
    holding = _few(series)
    bad = next(n for n in sorted(series.sections) if n not in holding)
    also_bad = holding[0]
    load = Series.loadSection
    broken = {bad}

    def failing(self, snum):
        if snum in broken:
            raise OSError(f"injected: section {snum}")
        return load(self, snum)

    monkeypatch.setattr(Series, "loadSection", failing)
    meshes, _, failures = generateVolumes(series, [{"name": OBJECT}], [])
    assert len(meshes) == 1 and not failures

    # one that holds the object still stops the build
    broken.add(also_bad)
    with pytest.raises(OSError, match=f"section {also_bad}"):
        generateVolumes(series, [{"name": OBJECT}], [])


@pytest.mark.parametrize("cross_sectioned", [True, False])
def test_a_ztrace_from_an_object_reads_its_sections_and_has_the_same_points(
        series, loaded, monkeypatch, cross_sectioned):
    holding = _few(series)
    series.createZtrace(OBJECT, cross_sectioned)
    points = list(series.ztraces[f"{OBJECT}_zlen"].points)
    assert loaded == holding
    assert {p[2] for p in points} == set(holding)

    _every_section(monkeypatch, series)
    series.createZtrace(OBJECT, cross_sectioned)
    assert list(series.ztraces[f"{OBJECT}_zlen"].points) == points


def _on_file(series, name):
    """The sections whose files hold the object."""
    return {
        snum for snum, section in series.enumerateSections(show_progress=False)
        if name in section.contours and not section.contours[name].isEmpty()
    }


@pytest.mark.gui
def test_the_index_follows_unsaved_edits_rename_delete_and_undo(store, window):
    """What the scoped passes trust, against the files after each step."""
    series = window.series
    first, second = sorted(series.sections)[:2]

    def agrees(name, expected):
        # the index before the save the scene and the lists make first
        assert series.getObjectSections([name]) == expected
        window.saveAllData()
        assert _on_file(series, name) == expected
        assert series.getObjectSections([name]) == expected

    window.changeSection(first)
    _draw(window, DRAWN)
    agrees(DRAWN, {first})
    window.changeSection(second)
    _draw(window, DRAWN)
    agrees(DRAWN, {first, second})

    window.field.section.selected_traces = [
        t for t in window.field.section.tracesAsList() if t.name == DRAWN
    ]
    window.field.deleteTraces()
    agrees(DRAWN, {first})
    window.undo_act.trigger()
    agrees(DRAWN, {first, second})
    window.redo_act.trigger()
    agrees(DRAWN, {first})
    window.undo_act.trigger()

    # the object commands save the window's sections before their pass
    window.saveAllData()
    states = window.field.series_states
    series.editObjectAttributes([DRAWN], name="scoped_renamed", series_states=states)
    window.field.reload()
    agrees("scoped_renamed", {first, second})
    agrees(DRAWN, set())
    series.deleteObjects(["scoped_renamed"], states)
    window.field.reload()
    agrees("scoped_renamed", set())


def _flag_list(window, qapp, names):
    """The window's flag list, with every flag of these names selected."""
    window.field.table_manager.newTable("flag")
    qapp.processEvents()
    table = window.field.table_manager.tables["flag"][-1]
    chosen = [f for f in table.displayed_flags if f.name in names]
    table.getSelected = lambda single=False: list(chosen)
    return table, chosen


def _flags(series):
    """(section, name, resolved) of every flag on file."""
    return sorted(
        (snum, f.name, f.resolved)
        for snum, section in series.enumerateSections(show_progress=False)
        for f in section.flags
    )


@pytest.mark.gui
@pytest.mark.parametrize("action", ["resolve", "delete", "delete by name"])
def test_a_flag_edit_reads_only_the_flagged_sections(
        store, window, qapp, monkeypatch, main_window_dialogs, action):
    series = window.series
    snums = sorted(series.sections)
    first, second, third = snums[:3]
    assert len(snums) > 3, "fixture premise"
    for snum, name in ((first, "mine"), (second, "other"), (third, "mine")):
        section = series.loadSection(snum)
        section.addFlag(Flag(name, 1, 1, snum, (255, 0, 0)))
        section.save()
    # the section shown takes an unsaved flag, placed as the flag tool does
    window.field.reload()
    window.changeSection(first)
    window.field.placeFlag("mine", 5, 5, (255, 0, 0), "")
    before = _flags_after_save(window)
    assert [f[:2] for f in before] == [
        (first, "mine"), (first, "mine"), (second, "other"), (third, "mine"),
    ]

    table, chosen = _flag_list(window, qapp, {"mine"})
    assert len(chosen) == 3
    seen = []
    enumerate_sections = series.enumerateSections

    def watched(*args, **kwargs):
        for snum, section in enumerate_sections(*args, **kwargs):
            seen.append(snum)
            yield snum, section

    with monkeypatch.context() as m:
        m.setattr(series, "enumerateSections", watched)
        if action == "resolve":
            table.markResolved()
        elif action == "delete":
            table.deleteFlags()
        else:
            # one flag names them all
            table.getSelected = lambda single=False: chosen[:1]
            table.deleteFlagName()
    assert seen == [first, third]

    after = _flags_after_save(window)
    if action == "resolve":
        assert after == [
            (first, "mine", True), (first, "mine", True),
            (second, "other", False), (third, "mine", True),
        ]
    else:
        assert after == [(second, "other", False)]

    # one undo step takes the whole edit back
    main_window_dialogs.linked_undo_responses = ["all"]
    window.undo_act.trigger()
    assert _flags_after_save(window) == before


def _flags_after_save(window):
    window.saveAllData()
    return _flags(window.series)
