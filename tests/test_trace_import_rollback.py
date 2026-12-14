"""A failed trace import leaves the series it imports into as it was (fork #1352).

`Series.importTraces` writes each section as it goes. An import that raised
part-way, at a section of the other series that would not read, kept the
sections it had written: the next Save wrote them to the .jser, with no import
entry in the history. These tests stop an import at each point it can fail
(reading the other series, saving a section here, each step after the last
section) and check that the sections, the series data, the attributes, the
history and the undo history are as before, that the next Save keeps none of
the import, and that the import then works when tried again.

The series here holds work that is in its working folder but not yet in its
.jser, as when the window saves its sections before an import: the import must
put back that work, not the .jser.
"""
import hashlib
import os
import shutil
from unittest.mock import patch

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes import store_open
from PyReconstruct.modules.datatypes.log import LogSetPair
from PyReconstruct.modules.datatypes.section import Section
from PyReconstruct.modules.datatypes.tag_sets import MODE_ONE

IMPORTED = "square"
MINE = "mine"
BEGIN = "Begin importing traces from another series"
SHIFT = 0.05  # squares of side 1 this far apart overlap 0.95 / 1.05 ~ 0.905
BEFORE = {0: [MINE, IMPORTED], 1: [], 2: [MINE]}  # what here's sections hold


def _trace(name, offset=0.0):
    trace = Trace(name, (255, 0, 0), True)
    trace.points = [
        (offset, 0), (offset + 1, 0), (offset + 1, 1), (offset, 1)
    ]
    return trace


def _draw(series, snum, name, offset=0.0):
    section = series.loadSection(snum)
    section.addTrace(_trace(name, offset))
    section.save()


@pytest.fixture(params=["store off", "store on"])
def pair(request, tmp_path, monkeypatch):
    """(here, other, here_path): two series of three sections.

    other has IMPORTED on every section, with a comment, a group, a user
    column and a tag set to import. here has MINE on sections 0 and 2 and its own IMPORTED on
    section 0, drawn after its .jser was last written. Its IMPORTED is SHIFT
    off the other's: they overlap below the import's 0.95 threshold, so an
    import keeps both and flags them, or with keep_below drops the other's
    and logs it.
    """
    monkeypatch.setenv(store_open.ENV_SWITCH, "1" if request.param == "store on" else "0")
    images = [str(tmp_path / f"{n}.png") for n in range(3)]
    for name in ("here", "other"):
        series = Series.new(images, name, 1, 1)
        series.setProgressReporter(NullProgressReporter)
        if name == "other":
            for snum in series.sections:
                _draw(series, snum, IMPORTED)
            series.setAttr(IMPORTED, "comment", "from the other series")
            series.object_groups.add(group="imported_group", obj=IMPORTED)
            assert series.tag_sets.add("imported_tags", MODE_ONE, ["one", "two"])
            series.user_columns = {**series.user_columns, "imported_column": ["a", "b"]}
            series.save()
        series.saveJser(str(tmp_path / f"{name}.jser"), close=True)
    here = Series.openJser(str(tmp_path / "here.jser"), progress=NullProgressReporter)
    other = Series.openJser(str(tmp_path / "other.jser"), progress=NullProgressReporter)
    here.setProgressReporter(NullProgressReporter)
    other.setProgressReporter(NullProgressReporter)
    for snum in (0, 2):
        _draw(here, snum, MINE, offset=5)
    _draw(here, 0, IMPORTED, offset=SHIFT)
    yield here, other, str(tmp_path / "here.jser")
    for series in (here, other):
        if not series.closed:
            series.close()


def _files(series):
    """sha256 of each file in the working folder, by name."""
    folder = series.getwdir()
    digests = {}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if os.path.isfile(path) and not name.endswith(".s0"):
            with open(path, "rb") as f:
                digests[name] = hashlib.sha256(f.read()).hexdigest()
    return digests


def _state(series):
    """Everything an import changes, as plain data."""
    sections = {}
    for snum in sorted(series.sections):
        section = series.loadSection(snum)
        sections[snum] = (
            {name: len(c.getTraces()) for name, c in section.contours.items()},
            [f.name for f in section.flags],
        )
    return {
        "sections": sections,
        "objects": {
            name: sorted(data.traces)
            for name, data in series.data["objects"].items()
        },
        "obj_attrs": repr(series.obj_attrs),
        "groups": series.object_groups.getGroupDict(),
        "hosts": series.host_tree.getDict(),
        "user_columns": repr(series.user_columns),
        "tag_sets": repr(series.tag_sets.getDict()),
        "history": str(series.getFullHistory()),
        "editors": sorted(series.editors),
    }


def _assert_as_before(here, before, files):
    assert _state(here) == before
    assert {
        name: digest for name, digest in _files(here).items()
        if not name.startswith(".")
    } == {name: digest for name, digest in files.items() if not name.startswith(".")}


def _reopened(path):
    """What the .jser holds after a Save: IMPORTED and MINE by section, and
    whether the history has the import."""
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        found = {
            snum: sorted(series.loadSection(snum).contours)
            for snum in sorted(series.sections)
        }
        logged = BEGIN in str(series.getFullHistory())
    finally:
        series.close()
    return found, logged


def _read_fails_at(other, failing):
    load = other.loadSection

    def read(n):
        if n == failing:
            raise OSError("injected section read failure")
        return load(n)

    return patch.object(other, "loadSection", read)


OPTIONS = {
    "defaults": {},
    "filters and range": {
        "srange": (0, 3), "regex_filters": ["squ.*", "mi.*"], "keep_below": "self",
    },
}


@pytest.mark.parametrize("options", list(OPTIONS.values()), ids=list(OPTIONS))
def test_a_failed_read_of_the_second_section_changes_nothing(pair, options):
    """The issue's case: section 0 imported, section 1 of the other series
    will not read."""
    here, other, path = pair
    before, files = _state(here), _files(here)

    with _read_fails_at(other, 1), pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False, **options)

    _assert_as_before(here, before, files)
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged


def test_a_failed_save_here_changes_nothing(pair):
    """Section 1 here will not save: section 0 is put back, section 1 was
    never written."""
    here, other, path = pair
    before, files = _state(here), _files(here)
    write = Section._writeFile

    def failing(section, data):
        if section.series is here and section.n == 1:
            raise OSError("injected section write failure")
        return write(section, data)

    with patch.object(Section, "_writeFile", failing), pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False)

    _assert_as_before(here, before, files)


LATE = {
    "groups": (Series, "importObjectGroups"),
    "hosts": (Series, "importHostTree"),
    "attributes": (Series, "importObjAttrs"),
    "user columns": (Series, "importUserCols"),
    "tag sets": (Series, "importTagSets"),
    "history": (LogSetPair, "importLogs"),
}


def _series_file_fails(here):
    """The last step, the series file, will not write (a full disk):
    _atomicWrite raises before it replaces the file."""
    import PyReconstruct.modules.datatypes.series as series_module
    write = series_module._atomicWrite

    def failing(fp, data):
        if fp == here.filepath:
            raise OSError("injected failure writing the series file")
        return write(fp, data)

    return patch.object(series_module, "_atomicWrite", failing)


@pytest.mark.parametrize("step", list(LATE) + ["series file"])
def test_a_step_that_fails_after_every_section_changes_nothing(pair, step):
    """Every section is written, and a later step fails: after doing its
    part, or for the series file, the last step, without writing it."""
    here, other, path = pair
    before, files = _state(here), _files(here)
    if step == "series file":
        failure = _series_file_fails(here)
    else:
        owner, name = LATE[step]
        real = getattr(owner, name)

        def fails_after(self, *args, **kwargs):
            result = real(self, *args, **kwargs)
            if owner is LogSetPair or self is here:
                raise OSError(f"injected failure after {name}")
            return result

        failure = patch.object(owner, name, fails_after)

    with failure, pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False)

    _assert_as_before(here, before, files)
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged


def test_the_import_works_when_tried_again(pair, tmp_path):
    """After a failed import, the same import gives what it gives on a
    series it never failed on, and the copies it kept are gone."""
    here, other, path = pair
    with _read_fails_at(other, 1), pytest.raises(OSError):
        here.importTraces(other, check_history=False)
    here.importTraces(other, check_history=False)
    after_retry = _state(here)

    # a copy of the .jser, which has neither the import nor MINE: a second
    # open of the same file would share this series' working folder
    copy = str(tmp_path / "fresh.jser")
    shutil.copy(path, copy)
    fresh = Series.openJser(copy, progress=NullProgressReporter)
    fresh.setProgressReporter(NullProgressReporter)
    try:
        for snum in (0, 2):
            _draw(fresh, snum, MINE, offset=5)
        _draw(fresh, 0, IMPORTED, offset=SHIFT)
        fresh.importTraces(other, check_history=False)
        clean = _state(fresh)
    finally:
        fresh.close()

    def comparable(state):
        # the history holds times and the run's own entries
        return {k: v for k, v in state.items() if k != "history"}

    assert comparable(after_retry) == comparable(clean)
    assert after_retry["sections"][0] == (
        {MINE: 1, IMPORTED: 2}, [f"import-conflict_{IMPORTED}"] * 2
    ), "the conflict is kept and flagged"
    assert after_retry["sections"][1][0] == {IMPORTED: 1}
    assert BEGIN in after_retry["history"]
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == {0: [MINE, IMPORTED], 1: [IMPORTED], 2: [MINE, IMPORTED]}
    assert logged


def test_the_other_series_is_left_as_it_was(pair):
    here, other, path = pair
    files = _files(other)
    with _read_fails_at(other, 2), pytest.raises(OSError):
        here.importTraces(other, check_history=False)
    assert _files(other) == files


def test_the_copies_are_outside_the_series_and_removed(pair, monkeypatch):
    """The import keeps its copies in a folder of its own, not in memory and
    not in the working folder, and removes it whether it failed or not."""
    from PyReconstruct.modules.datatypes import trace_import_rollback

    here, other, path = pair
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp

    def recording(*args, **kwargs):
        made.append(mkdtemp(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(trace_import_rollback.tempfile, "mkdtemp", recording)
    with _read_fails_at(other, 2), pytest.raises(OSError):
        here.importTraces(other, check_history=False)
    here.importTraces(other, check_history=False)

    assert len(made) == 2
    for folder in made:
        assert not os.path.commonpath([folder, here.getwdir()]) == here.getwdir()
        assert not os.path.exists(folder)


def test_a_section_that_cannot_go_back_keeps_its_copy(pair, monkeypatch):
    """A file the rollback cannot write back keeps its copy, and the error
    says where it is."""
    here, other, path = pair
    import PyReconstruct.modules.datatypes.series as series_module
    write = series_module._atomicWrite

    def refuses(fp, data):
        if callable(data):
            raise OSError("injected restore failure")
        return write(fp, data)

    files = _files(here)
    monkeypatch.setattr(series_module, "_atomicWrite", refuses)
    with _read_fails_at(other, 2), pytest.raises(OSError, match="injected section read") as raised:
        here.importTraces(other, check_history=False)

    notes = "\n".join(getattr(raised.value, "__notes__", []))
    assert "could not put back these sections" in notes
    folder = notes.split(" are in ")[1].split(":")[0]
    assert sorted(os.listdir(folder)) == ["0", "1"]
    for snum in (0, 1):
        with open(os.path.join(folder, str(snum)), "rb") as f:
            kept = hashlib.sha256(f.read()).hexdigest()
        assert kept == files[here.sections[snum]], "the copy is the file from before"


def test_a_failed_import_takes_back_its_undo_step(pair):
    """The window's undo history: the step the import added is gone, each
    section's state is the one from before, and the redo steps the import
    cleared are back."""
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates

    here, other, path = pair
    states = SeriesStates(here)
    # an undoable series action, undone, so there is a redo to keep
    here.importTraces(other, check_history=False, series_states=states)
    states.undoState()
    assert len(states.undos) == 0 and len(states.redos) == 1
    redo = states.redos[-1]
    current = {snum: states[snum].current_state for snum in here.sections}
    before, files = _state(here), _files(here)

    with _read_fails_at(other, 2), pytest.raises(OSError):
        here.importTraces(other, check_history=False, series_states=states)

    _assert_as_before(here, before, files)
    assert states.undos == [] and states.redos == [redo]
    assert {snum: states[snum].current_state for snum in here.sections} == current

    # the redo still brings back the first import, whole
    states.undoState(redo=True)
    assert _state(here)["sections"][1][0] == {IMPORTED: 1}


def test_a_series_closed_during_the_import_is_left_alone(pair, monkeypatch):
    """At a progress update the window can close this series and open the
    same .jser into its working folder (MainWindow.openSeries, leave_open).
    The import stops there, and its rollback writes nothing into a folder
    that is now the other series': it says nothing about sections it could
    not put back, and keeps no copies of them."""
    from PyReconstruct.modules.datatypes import trace_import_rollback
    from PyReconstruct.modules.datatypes.series import SeriesClosedError

    here, other, path = pair
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp
    monkeypatch.setattr(
        trace_import_rollback.tempfile, "mkdtemp",
        lambda *a, **k: made.append(mkdtemp(*a, **k)) or made[-1],
    )
    section = os.path.join(here.getwdir(), here.sections[0])
    seen = []

    class ClosesAfterTheFirstSection(NullProgressReporter):
        def set_progress(self, percent):
            seen.append(percent)
            if len(seen) == 2:
                here.leave_open = True
                here.close()
                # the series opened in its place unpacks its own file here
                with open(section, "wb") as f:
                    f.write(b"the next series' section")

    here.setProgressReporter(ClosesAfterTheFirstSection)
    with pytest.raises(SeriesClosedError) as raised:
        here.importTraces(other, check_history=False)

    with open(section, "rb") as f:
        assert f.read() == b"the next series' section"
    assert getattr(raised.value, "__notes__", []) == []
    assert len(made) == 1 and not os.path.exists(made[0])
