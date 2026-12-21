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
import csv
import hashlib
import io
import json
import os
import shutil
from unittest.mock import patch

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes import store_open
from PyReconstruct.modules.datatypes.host_tree import HostTree
from PyReconstruct.modules.datatypes.log import LogSetPair
from PyReconstruct.modules.datatypes.section import Section
from PyReconstruct.modules.datatypes.tag_sets import MODE_ONE

IMPORTED = "square"
MINE = "mine"
BEGIN = "Begin importing traces from another series"
SHIFT = 0.05  # squares of side 1 this far apart overlap 0.95 / 1.05 ~ 0.905
# how many traces of each name here's sections hold
BEFORE = {0: {MINE: 1, IMPORTED: 1}, 1: {}, 2: {MINE: 1}}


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
    """What the .jser holds after a Save: how many traces of each name each
    section has, and whether the history has the import."""
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        found = {
            snum: {
                name: len(contour.getTraces())
                for name, contour in series.loadSection(snum).contours.items()
                if not contour.isEmpty()
            }
            for snum in sorted(series.sections)
        }
        logged = BEGIN in str(series.getFullHistory())
    finally:
        series.close()
    return found, logged


def _content(series):
    """What a Save keeps: each section as it is written (every trace row,
    the flags, the transforms), the attributes, the history, and what the
    series data measures for each object."""
    series.setProgressReporter(NullProgressReporter)
    return {
        "sections": {
            snum: json.loads(json.dumps(series.loadSection(snum).getDict()))
            for snum in sorted(series.sections)
        },
        "obj_attrs": repr(series.obj_attrs),
        "groups": series.object_groups.getGroupDict(),
        "hosts": series.host_tree.getDict(),
        "user_columns": repr(series.user_columns),
        "tag_sets": repr(series.tag_sets.getDict()),
        "history": str(series.getFullHistory()),
        "measured": _measured(series),
    }


def _measured(series):
    """Each object's flat area and volume, and the trace rows of the trace
    CSV export."""
    series.setProgressReporter(NullProgressReporter)
    objects = sorted(series.data["objects"])
    rows = list(csv.reader(io.StringIO(series.data.exportTracesCSV())))
    return {
        "areas": {name: series.data.getFlatArea(name) for name in objects},
        "volumes": {name: series.data.getVolume(name) for name in objects},
        "csv": rows,
    }


def _saved(path):
    """`_content` of the .jser, opened again."""
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        return _content(series)
    finally:
        series.close()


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
    before, files, content = _state(here), _files(here), _content(here)

    with _read_fails_at(other, 1), pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False, **options)

    _assert_as_before(here, before, files)
    assert _content(here) == content
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged
    assert _saved(path) == content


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

    content = _content(here)
    with patch.object(Section, "_writeFile", failing), pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False)

    _assert_as_before(here, before, files)
    here.saveJser(path, close=True)
    assert _reopened(path) == (BEFORE, False)
    assert _saved(path) == content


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

    content = _content(here)
    with failure, pytest.raises(OSError, match="injected"):
        here.importTraces(other, check_history=False)

    _assert_as_before(here, before, files)
    assert _content(here) == content
    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found == BEFORE
    assert not logged
    assert _saved(path) == content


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
    assert found == {
        0: {MINE: 1, IMPORTED: 2}, 1: {IMPORTED: 1}, 2: {MINE: 1, IMPORTED: 1},
    }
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


@pytest.mark.parametrize("folder_name", [
    "temp",
    pytest.param("C:temp", marks=pytest.mark.skipif(
        os.name == "nt", reason="Windows allows a colon only after the drive letter",
    )),
])
def test_a_section_that_cannot_go_back_keeps_its_copy(pair, monkeypatch, tmp_path, folder_name):
    """A file the rollback cannot write back keeps its copy, and the error
    says where it is. The copies are beside the working folder, whose path
    may hold a colon (a Windows drive, or a folder name on another system);
    none goes to the system temporary folder."""
    import tempfile

    from PyReconstruct.modules.datatypes import trace_import_rollback

    here, other, path = pair
    import PyReconstruct.modules.datatypes.series as series_module
    write = series_module._atomicWrite
    root = tmp_path / folder_name
    root.mkdir()
    # Save As moves the working folder beside the new .jser
    here.saveAs(str(root / "here.jser"))
    assert os.path.dirname(here.getwdir()) == str(root)
    temp = tmp_path / "system-temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp
    monkeypatch.setattr(
        trace_import_rollback.tempfile, "mkdtemp",
        lambda *a, **k: made.append(mkdtemp(*a, **k)) or made[-1],
    )

    def refuses(fp, data):
        if callable(data):
            raise OSError("injected restore failure")
        return write(fp, data)

    files = _files(here)
    monkeypatch.setattr(series_module, "_atomicWrite", refuses)
    with _read_fails_at(other, 2), pytest.raises(OSError, match="injected section read") as raised:
        here.importTraces(other, check_history=False)

    notes = "\n".join(getattr(raised.value, "__notes__", []))
    assert len(made) == 1
    folder = made[0]
    assert os.path.dirname(folder) == str(root)
    assert os.listdir(temp) == []
    assert (
        "The import could not put back these sections; their files from "
        f"before the import are in {folder}: 0, 1"
    ) in notes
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


@pytest.mark.parametrize("failure", ["user columns", "series file"])
def test_a_failed_import_leaves_the_measurements_as_they_were(pair, failure):
    """The other series fixes IMPORTED to an alignment that here's section 0
    has and IMPORTED here does not use. The series data measures a trace
    with its object's alignment, so it is measured again with the
    attributes from before the import, not the other series'."""
    from PyReconstruct.modules.datatypes.transform import Transform

    here, other, path = pair
    section = here.loadSection(0)
    section.tforms["large"] = Transform([3, 0, 0, 0, 3, 0])
    section.save()
    here.setAttr(IMPORTED, "alignment", None)
    other.setAttr(IMPORTED, "alignment", "large")
    if failure == "user columns":
        # a user column with no options: importUserCols raises TypeError
        other.user_columns = {"no options": None}
        stops = pytest.raises(TypeError)
    else:
        stops = pytest.raises(OSError, match="injected")
    measured, content = _measured(here), _content(here)
    assert measured["areas"][IMPORTED] == pytest.approx(1.0)

    with stops, (_series_file_fails(here) if failure == "series file" else _nothing()):
        here.importTraces(other, check_history=False)

    assert _measured(here) == measured
    assert here.getAttr(IMPORTED, "alignment") is None
    here.saveJser(path, close=True)
    assert _saved(path) == content


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _rewrite_jser(path, edit):
    with open(path, "rb") as f:
        doc = json.loads(f.read())
    edit(doc)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)


@pytest.mark.parametrize("rows", ["positional", "keyed"])
def test_rows_the_import_left_alone_keep_their_bytes(pair, rows, monkeypatch):
    """A filtered import touches only IMPORTED. The section file put back
    is the file from before, byte for byte: a MINE row with more places
    than a save writes keeps them, and a row with its id (the keyed rows a
    build can write) keeps it, in the working folder and in the next
    Save."""
    here, other, path = pair
    if rows == "keyed":
        monkeypatch.setenv("PYRECON_JSER_KEYED_ROWS", "1")
        here.loadSection(0).save()
    here.saveJser(path, close=True)
    monkeypatch.setenv("PYRECON_JSER_KEYED_ROWS", "0")
    if rows == "positional":
        def precise(doc):
            doc["sections"][0]["contours"][MINE][0][0][0] = 5.123456789
        _rewrite_jser(path, precise)

    def mine_rows(doc):
        return doc["sections"][0]["contours"][MINE]

    with open(path, "rb") as f:
        saved_rows = mine_rows(json.loads(f.read()))
    if rows == "keyed":
        assert isinstance(saved_rows[0], dict) and saved_rows[0].get("id")
    else:
        assert saved_rows[0][0][0] == 5.123456789

    here = Series.openJser(path, progress=NullProgressReporter)
    try:
        here.setProgressReporter(NullProgressReporter)
        # with the local store on, an open leaves each section file to be
        # filled when it is first read
        here.presentAllSections()
        files = _files(here)
        with _read_fails_at(other, 1), pytest.raises(OSError, match="injected"):
            here.importTraces(other, regex_filters=[IMPORTED], check_history=False)
        assert _files(here) == files
        here.saveJser(path)
    finally:
        here.close()
    with open(path, "rb") as f:
        assert mine_rows(json.loads(f.read())) == saved_rows


def test_the_traces_keep_their_ids(pair):
    """The section file put back holds the bytes this session last wrote, so
    its traces keep their ids, and the section is not taken for one changed
    outside the session: a later clean-up finds the trace it noted."""
    here, other, path = pair
    first = here.loadSection(0)
    assert first.trace_ids_trusted
    ids = {first.traceID(t) for t in first.tracesAsList()}

    with _read_fails_at(other, 1), pytest.raises(OSError):
        here.importTraces(other, check_history=False)

    now = here.loadSection(0)
    assert now.trace_ids_trusted
    assert {now.traceID(t) for t in now.tracesAsList()} == ids
    now.save()
    assert here.loadSection(0).trace_ids_trusted


@pytest.mark.parametrize("import_fails", [False, True])
def test_a_clean_up_noted_before_a_failed_import_finds_its_trace(pair, import_fails):
    """Of two identical MINE traces, the scan notes the first. The second is
    then removed, and the clean-up deletes the noted one, with or without a
    failed import in between."""
    here, other, path = pair
    section = here.loadSection(0)
    section.addTrace(section.contours[MINE][0].copy())
    section.save()
    noted = next(
        record for record in here.findPixelDustTraces(10)
        if record["section"] == 0 and record["name"] == MINE
    )
    if import_fails:
        with _read_fails_at(other, 1), pytest.raises(OSError):
            here.importTraces(other, check_history=False)
    section = here.loadSection(0)
    assert section.trace_ids_trusted
    section.removeTrace(section.contours[MINE][1])
    section.save()
    unsure = []
    deleted = here.deleteMalformedTraces([noted], ambiguous=unsure)
    assert (len(deleted), len(unsure)) == (1, 0)


def test_a_section_changed_outside_stays_untrusted(pair):
    """A section file this session found changed outside it keeps that
    finding through a failed import, for the rest of the session: putting
    the file back does not make its ids trusted, and neither does a later
    save."""
    here, other, path = pair
    filepath = here.loadSection(0).filepath
    with open(filepath, "rb") as f:
        doc = json.loads(f.read())
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)  # the same section, other bytes
    assert not here.loadSection(0).trace_ids_trusted

    with _read_fails_at(other, 1), pytest.raises(OSError):
        here.importTraces(other, check_history=False)

    section = here.loadSection(0)
    assert not section.trace_ids_trusted
    section.addTrace(_trace(MINE, offset=9))
    section.save()
    assert not here.loadSection(0).trace_ids_trusted


def _history(states, here):
    """The undo history, by identity: the series steps, and each section's
    state, steps and redo steps."""
    return (
        list(states.undos),
        list(states.redos),
        {
            snum: (
                states[snum].initialized,
                states[snum].current_state,
                list(states[snum].undo_states),
                list(states[snum].redo_states),
            )
            for snum in here.sections
        },
    )


STOPS = {
    # SectionStates.addState has pushed the step, and copying the objects
    # for it fails
    "inside the section step": (
        "PyReconstruct.modules.backend.func.state_manager.objectSnapshot",
        MemoryError,
    ),
    # the section step is pushed, and naming it in the series step fails
    "before the series step names it": ("addSectionUndo", OSError),
}


@pytest.mark.parametrize("history", ["none", "started", "undo", "redo"])
@pytest.mark.parametrize("stop", list(STOPS))
def test_an_undo_step_cut_short_is_taken_back(pair, stop, history):
    """The import stops while it adds section 0 to its undo step. The undo
    history is as before: nothing of the import to undo or redo, on the
    series or on section 0, and the steps from before still work. history:
    none (no section states yet), started (section 0's states started),
    undo (an import to undo), redo (an import undone, to redo)."""
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates

    here, other, path = pair
    states = SeriesStates(here)
    origin = _state(here)
    if history == "started":
        states[here.loadSection(0)]
    elif history in ("undo", "redo"):
        here.importTraces(other, check_history=False, series_states=states)
        if history == "redo":
            states.undoState()
    target, error = STOPS[stop]
    injected = error("injected stop in the undo history")
    if target == "addSectionUndo":
        failure = patch.object(states, "addSectionUndo", side_effect=injected)
    else:
        failure = patch(target, side_effect=injected)
    recorded = _history(states, here)
    can = {snum: (states.canUndo(snum), states.canUndo(snum, redo=True)) for snum in here.sections}
    before, files, content = _state(here), _files(here), _content(here)

    with failure, pytest.raises(error) as raised:
        here.importTraces(other, check_history=False, series_states=states)

    assert raised.value is injected
    _assert_as_before(here, before, files)
    assert _history(states, here) == recorded
    assert {
        snum: (states.canUndo(snum), states.canUndo(snum, redo=True))
        for snum in here.sections
    } == can

    # the steps from before still take the series back and forth, and the
    # failed import is in neither direction
    # (a series undo leaves the history and the tag sets as they are)
    def traces(state):
        return state["sections"], state["objects"]

    if history == "undo":
        states.undoState()
        assert traces(_state(here)) == traces(origin)
        states.undoState(redo=True)
        assert traces(_state(here)) == traces(before)
    elif history == "redo":
        states.undoState(redo=True)
        assert _state(here)["sections"][1][0] == {IMPORTED: 1}
        states.undoState()
        assert traces(_state(here)) == traces(before)
    else:
        assert states.undos == [] and states.redos == []
    here.saveJser(path, close=True)
    saved = _saved(path)
    if history in ("undo", "redo"):
        # the undo and the redo add their own history
        saved.pop("history")
        content.pop("history")
    assert saved == content


# An import that checks the two histories brings in the other series'
# deletions. When the other series is a copy of this one that later removed
# an object, the import removes that object's traces here too, and an object
# it empties is still linked (ObjectIds.drop keeps its id). A failed import
# must give the traces back the ids the links join, on every section.

# an object deleted here before the import: its link to IMPORTED stays,
# out of sight, for an undo of the delete
GONE = "gone"

FAILURES = {
    # the other series' section 1 file is gone from its working folder
    "a section missing": FileNotFoundError,
    # a user column with no options: importUserCols raises TypeError, after
    # every section is written
    "a user column": TypeError,
}

REMOVALS = {
    "nothing": None,
    "the traveler, deleted": (MINE, "delete"),
    "the traveler, traces removed": (MINE, "remove"),
    "the host, deleted": (IMPORTED, "delete"),
    "the host, traces removed": (IMPORTED, "remove"),
}


def _shared_history(here, tmp_path, removal, failure):
    """A copy of here, as the other series: it removed an object (deleted
    it, or removed its traces section by section, both logged) and is
    saved and opened again. Returns it, and what puts its failure right."""
    path = str(tmp_path / "shared_history.jser")
    here.saveJser(path)
    other = Series.openJser(path, progress=NullProgressReporter)
    other.setProgressReporter(NullProgressReporter)
    if removal is not None:
        name, how = removal
        if how == "delete":
            other.deleteObjects([name])
        else:
            for snum in other.sections:
                section = other.loadSection(snum)
                for trace in list(section.contours.get(name, [])):
                    section.removeTrace(trace)
                section.save()
    if failure == "a user column":
        other.user_columns = {**other.user_columns, "no options": None}
    other.saveJser(path, close=True)
    other = Series.openJser(path, progress=NullProgressReporter)
    other.setProgressReporter(NullProgressReporter)
    if failure == "a section missing":
        missing = other.presentSection(1)
        os.rename(missing, missing + ".away")

        def put_right():
            os.rename(missing + ".away", missing)
    else:
        def put_right():
            other.user_columns = {
                k: v for k, v in other.user_columns.items() if k != "no options"
            }
    return other, put_right


def _identity(series):
    """The object id of each name's traces on each section, and what the
    host tree keeps and shows for each name, as plain data."""
    tree = series.host_tree
    names = (MINE, IMPORTED, GONE)
    return {
        "placed": dict(series.data.object_ids.placed),
        "hosts": tree.getDict(),
        "kept": {name: tree.keptIds(name) for name in names},
        "visible": {name: tree.visibleIds(name) for name in names},
    }


def _ids_are_sound(series):
    """Each placement's id belongs to its name, and no two names share one."""
    registry = series.data.object_ids
    by_name = {}
    for (snum, name), oid in registry.placed.items():
        assert registry.name_of[oid] == name
        by_name.setdefault(name, set()).add(oid)
    seen = set()
    for oids in by_name.values():
        assert not oids & seen
        seen |= oids


@pytest.mark.parametrize("failure", list(FAILURES))
@pytest.mark.parametrize("removal", list(REMOVALS))
def test_a_failed_import_keeps_the_ids_and_links_of_what_it_emptied(
        pair, tmp_path, removal, failure):
    """MINE is hosted by IMPORTED here, and so was GONE, deleted since. The
    import brings in the removal of MINE or IMPORTED and then fails. Each
    section's traces have the ids they had, the host tree is as before,
    with GONE's link still out of sight, and MINE's link is in the next
    Save. Tried again, the import goes through, and the ids are sound: a
    new object gets an id of its own."""
    here, unused, path = pair
    _draw(here, 2, GONE, offset=7)
    here.setObjHosts([MINE, GONE], [IMPORTED])
    here.deleteObjects([GONE])
    other, put_right = _shared_history(here, tmp_path, REMOVALS[removal], failure)
    try:
        registry, tree = here.data.object_ids, here.host_tree.copy()
        before, files, content = _identity(here), _files(here), _content(here)
        assert before["hosts"] == {MINE: [IMPORTED]}
        # both links are there, GONE's out of sight
        assert len(HostTree({}, here).linksLostSince(tree)) == 2

        with pytest.raises(FAILURES[failure]):
            here.importTraces(other)

        assert here.data.object_ids is registry
        assert here.host_tree.holdsIds(registry)
        assert _identity(here) == before
        # the same links, those out of sight too
        assert here.host_tree.linksLostSince(tree) == set()
        assert tree.linksLostSince(here.host_tree) == set()
        assert _files(here) == files
        assert _content(here) == content
        here.saveJser(path)
        assert _saved(path) == content

        put_right()
        here.importTraces(other)
        _ids_are_sound(here)
        issued = set(registry.name_of)
        _draw(here, 1, "new_object", offset=9)
        assert registry.peek(1, "new_object") not in issued
        _ids_are_sound(here)
    finally:
        other.close()


def test_each_section_gets_back_its_own_id(pair, tmp_path):
    """MINE has two ids here, as an undo on one section can leave a name
    (object_ids.py): the MINE on section 2 is a newer object than the one
    on section 0, and only the one on section 0 is hosted by IMPORTED. The
    import empties MINE and fails late. The host tree keeps both ids, and
    the newest is the one a name's next traces would take; each section
    gets back its own, and section 0's MINE keeps its link."""
    here, unused, path = pair
    here.setObjHosts([MINE], [IMPORTED])
    registry = here.data.object_ids
    registry.place(2, MINE, registry.issue(MINE))
    assert registry.peek(0, MINE) != registry.peek(2, MINE)
    other, put_right = _shared_history(here, tmp_path, (MINE, "remove"), "a user column")
    try:
        before, tree, content = _identity(here), here.host_tree.copy(), _content(here)
        assert before["hosts"] == {MINE: [IMPORTED]}
        with pytest.raises(TypeError):
            here.importTraces(other)
        assert _identity(here) == before
        assert here.host_tree.linksLostSince(tree) == set()
        assert _content(here) == content
    finally:
        other.close()


@pytest.mark.parametrize("history", ["undo", "redo"])
def test_earlier_undo_steps_still_find_the_ids_after_a_failed_import(pair, tmp_path, history):
    """An earlier import is in the undo history (to undo, or undone and to
    redo). A failed import that emptied MINE leaves the ids those steps
    name in place: undo and redo move the traces, and MINE stays hosted by
    IMPORTED in each state."""
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates

    here, first_source, path = pair
    here.setObjHosts([MINE], [IMPORTED])
    states = SeriesStates(here)
    origin = _state(here)
    here.importTraces(first_source, check_history=False, series_states=states)
    if history == "redo":
        states.undoState()
    recorded = _history(states, here)
    other, put_right = _shared_history(
        here, tmp_path, (MINE, "remove"), "a user column",
    )
    try:
        before, files = _state(here), _files(here)
        identity = _identity(here)
        with pytest.raises(TypeError):
            here.importTraces(other, series_states=states)
        assert _identity(here) == identity
        assert _history(states, here) == recorded
        _assert_as_before(here, before, files)
    finally:
        other.close()

    def traces(state):
        return state["sections"], state["objects"]

    if history == "undo":
        states.undoState()
        assert traces(_state(here)) == traces(origin)
        assert here.host_tree.getDict() == {MINE: [IMPORTED]}
        states.undoState(redo=True)
        assert traces(_state(here)) == traces(before)
    else:
        states.undoState(redo=True)
        assert _state(here)["sections"][1][0] == {IMPORTED: 1}
        assert here.host_tree.getDict() == {MINE: [IMPORTED]}
        states.undoState()
        assert traces(_state(here)) == traces(before)
    assert here.host_tree.getDict() == {MINE: [IMPORTED]}
    _ids_are_sound(here)


# Putting the series back can fail too. A step that fails gets a note on the
# import's error, which is still the one raised; the other steps still run;
# a section file is put back whatever measuring does after; and a copy is
# removed only once its file is back, so a note names every section left
# with its copy and where it is.

class _ItemsFail(dict):
    """The kept object attributes, whose copy to measure with fails once."""
    armed = None

    def items(self):
        if _ItemsFail.armed and _ItemsFail.armed[0]:
            _ItemsFail.armed = None
            raise MemoryError("injected: copying the object attributes")
        return super().items()


def _fails_when(armed, calls, error, nth=1):
    """A side effect that raises error on the nth call once armed."""
    def side_effect(*args, **kwargs):
        if not armed[0]:
            return None
        calls.append(args)
        if len(calls) == nth:
            raise error
        return None
    return side_effect


RECOVERY = {
    # before any file goes back
    "the undo history": MemoryError("injected: undo history"),
    "the reader ahead": OSError("injected: reader ahead"),
    # the files
    "the first file": OSError("injected: first file"),
    "a later file": OSError("injected: later file"),
    "an unreadable copy": PermissionError("injected: unreadable copy"),
    "the first file, interrupted": KeyboardInterrupt("injected: interrupted"),
    "the trace ids": MemoryError("injected: trace ids"),
    # measuring the files put back
    "the copy to measure with": None,
    "measuring the first section": MemoryError("injected: measuring"),
    "measuring a later section": MemoryError("injected: measuring later"),
    "the window's copies": RuntimeError("injected: window"),
    # all of it
    "everything": RuntimeError("injected: everything"),
}
# the sections whose copies are kept (the import wrote 0 and 1)
KEPT = {
    "the first file": [0], "a later file": [1], "an unreadable copy": [0],
    "the first file, interrupted": [0], "everything": [0, 1],
}


@pytest.mark.parametrize("stage", list(RECOVERY))
def test_a_step_of_putting_back_that_fails_keeps_the_error_and_the_copies(
        pair, monkeypatch, stage):
    """The import writes sections 0 and 1, and section 2 of the other
    series will not read (for the copy to measure with, the import instead
    fails after it has taken the other series' attributes). Then a step of
    putting the series back fails. As in the measurements test above, the
    other series pins IMPORTED to an alignment that scales section 0 by 3."""
    import PyReconstruct.modules.datatypes.series as series_module
    from PyReconstruct.modules.backend.func.state_manager import SeriesStates
    from PyReconstruct.modules.datatypes import trace_import_rollback
    from PyReconstruct.modules.datatypes.section_read_ahead import READ_AHEAD
    from PyReconstruct.modules.datatypes.trace_id import TraceIDIssuer
    from PyReconstruct.modules.datatypes.transform import Transform

    here, other, path = pair
    section = here.loadSection(0)
    section.tforms["large"] = Transform([3, 0, 0, 0, 3, 0])
    section.save()
    here.setAttr(IMPORTED, "alignment", None)
    other.setAttr(IMPORTED, "alignment", "large")
    states = SeriesStates(here)
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp
    monkeypatch.setattr(
        trace_import_rollback.tempfile, "mkdtemp",
        lambda *a, **k: made.append(mkdtemp(*a, **k)) or made[-1],
    )
    primary = OSError("injected section read failure")
    armed = [False]
    load = other.loadSection

    def read(n):
        if n == 2:
            armed[0] = True
            raise primary
        return load(n)

    if stage == "the copy to measure with":
        real_columns = Series.importUserCols

        def late(series, *args, **kwargs):
            real_columns(series, *args, **kwargs)
            if series is here:
                armed[0] = True
                raise primary

        monkeypatch.setattr(Series, "importUserCols", late)
    else:
        monkeypatch.setattr(other, "loadSection", read)
    error, calls = RECOVERY[stage], []
    if stage == "the undo history":
        monkeypatch.setattr(states, "rollBack", _fails_when(armed, calls, error))
    elif stage == "the reader ahead":
        monkeypatch.setattr(READ_AHEAD, "stop", _fails_when(armed, calls, error))
    elif stage in ("the first file", "a later file", "the first file, interrupted"):
        write = series_module._atomicWrite

        def refuses(fp, data):
            if armed[0] and callable(data):
                calls.append(fp)
                if len(calls) == (2 if stage == "a later file" else 1):
                    raise error
            return write(fp, data)

        monkeypatch.setattr(series_module, "_atomicWrite", refuses)
    elif stage == "the trace ids":
        real = TraceIDIssuer.putBackSectionRecord

        def put_back(issuer, snum, record):
            _fails_when(armed, calls, error)()
            return real(issuer, snum, record)

        monkeypatch.setattr(TraceIDIssuer, "putBackSectionRecord", put_back)
    elif stage == "the copy to measure with":
        init = trace_import_rollback.TraceImportRollback.__init__

        def keeping(rollback, *args, **kwargs):
            init(rollback, *args, **kwargs)
            rollback.attrs["obj_attrs"] = _ItemsFail(rollback.attrs["obj_attrs"])
            _ItemsFail.armed = armed

        monkeypatch.setattr(trace_import_rollback.TraceImportRollback, "__init__", keeping)
    elif stage.startswith("measuring"):
        update = here.data.updateSection

        def updating(*args, **kwargs):
            _fails_when(armed, calls, error, 2 if "later" in stage else 1)()
            return update(*args, **kwargs)

        monkeypatch.setattr(here.data, "updateSection", updating)
    elif stage == "the window's copies":
        wrote = here.passWroteSection

        def passing(section):
            _fails_when(armed, calls, error)()
            return wrote(section)

        monkeypatch.setattr(here, "passWroteSection", passing)
    elif stage == "an unreadable copy":
        # A permission error can prevent both opening the copy and
        # checking its existence. The bytes are still there.
        exists = os.path.exists

        def unreadable(path):
            return armed[0] and made and path == os.path.join(made[0], "0")

        def read_copy(path, *args, **kwargs):
            if unreadable(path):
                raise error
            return open(path, *args, **kwargs)

        monkeypatch.setattr(trace_import_rollback, "open", read_copy, raising=False)
        monkeypatch.setattr(os.path, "exists", lambda path: not unreadable(path) and exists(path))
    elif stage == "everything":
        monkeypatch.setattr(
            trace_import_rollback.TraceImportRollback, "_restoreSections",
            lambda rollback, exc: (_ for _ in ()).throw(error),
        )
    files, content = _files(here), _content(here)
    alignment = here.getAttr(IMPORTED, "alignment")

    with pytest.raises(OSError) as raised:
        here.importTraces(other, check_history=False, series_states=states)

    assert raised.value is primary
    notes = "\n".join(getattr(raised.value, "__notes__", []))
    secondary = error if error is not None else MemoryError("injected: copying the object attributes")
    assert repr(secondary) in notes
    assert len(made) == 1
    kept = KEPT.get(stage, [])
    if kept:
        assert (
            "The import could not put back these sections; their files from "
            f"before the import are in {made[0]}: " + ", ".join(map(str, kept))
        ) in notes
        assert sorted(os.listdir(made[0])) == [str(snum) for snum in kept]
        for snum in kept:
            with open(os.path.join(made[0], str(snum)), "rb") as f:
                assert hashlib.sha256(f.read()).hexdigest() == files[here.sections[snum]]
        shutil.rmtree(made[0])
        back = {here.sections[snum] for snum in here.sections if snum not in kept}
        assert {n: d for n, d in _files(here).items() if n in back} == {
            n: d for n, d in files.items() if n in back
        }
        return
    # nothing is kept, and every file is back as it was
    assert "could not put back these sections" not in notes
    assert here.getAttr(IMPORTED, "alignment") == alignment
    assert not os.path.exists(made[0])
    assert _files(here) == files
    if not stage.startswith("measuring") and stage != "the window's copies":
        assert _content(here) == content
    here.saveJser(path, close=True)
    assert _saved(path) == content


def test_measuring_again_leaves_the_object_attributes_as_they_were(pair):
    """IMPORTED here is set to an alignment that section 0 has and section 2
    does not, after its trace on section 2 was measured, and section 0 is
    measured with it. Measuring a section clears an alignment the section
    lacks (SeriesData.sectionTransform). The import changes IMPORTED on
    section 2 and fails late; measuring section 2 again clears the
    alignment of the attributes it measures with, and the series keeps the
    one it had."""
    from PyReconstruct.modules.datatypes.transform import Transform

    here, other, path = pair
    section = here.loadSection(0)
    section.tforms["large"] = Transform([3, 0, 0, 0, 3, 0])
    section.save()
    _draw(here, 2, IMPORTED, offset=SHIFT)
    here.setAttr(IMPORTED, "alignment", "large")
    section = here.loadSection(0)
    section.modified_contours.add(IMPORTED)
    section.save()
    assert here.data.getFlatArea(IMPORTED) == pytest.approx(10.0)
    other.user_columns = {"no options": None}
    content = _content(here)

    with pytest.raises(TypeError):
        here.importTraces(other, check_history=False)

    assert here.getAttr(IMPORTED, "alignment") == "large"
    assert _content(here) == content


def test_a_copy_cut_short_is_not_kept(pair, monkeypatch):
    """Copying section 1 fails part-way (a full disk), which stops the
    import, and section 0 then will not go back. The error says so, from the
    copy's error, and says PyReconstruct could not confirm section 0 is back
    and where its copy is; the note names section 0 alone, and the folder holds its copy
    and nothing else."""
    import PyReconstruct.modules.datatypes.series as series_module
    from PyReconstruct.modules.datatypes import trace_import_rollback

    here, other, path = pair
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp
    monkeypatch.setattr(
        trace_import_rollback.tempfile, "mkdtemp",
        lambda *a, **k: made.append(mkdtemp(*a, **k)) or made[-1],
    )
    primary = OSError("injected: disk full while copying")
    copyfile = trace_import_rollback.shutil.copyfile

    def cut_short(src, dst):
        if dst.endswith(os.sep + "1"):
            with open(dst, "wb") as f:
                f.write(b"part of a copy")
            raise primary
        return copyfile(src, dst)

    write = series_module._atomicWrite

    def refuses(fp, data):
        if callable(data):
            raise OSError("injected: restore failure")
        return write(fp, data)

    monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", cut_short)
    files = _files(here)
    with patch.object(series_module, "_atomicWrite", refuses), pytest.raises(OSError) as raised:
        here.importTraces(other, check_history=False)

    assert raised.value.__cause__ is primary
    # the folder by name, short whatever its path; its path and the copy's
    # own error are in the report, the copy's error first
    assert str(raised.value) == (
        f"PyReconstruct could not confirm that section 0 is back as it was. It "
        f"may still hold changes the import made, including traces it removed, "
        f"and saving now may keep them. Its file from before the import is in "
        f"the folder {os.path.basename(made[0])}, beside the series file. The "
        f"report below gives that folder's full path and why the import stopped."
    )
    assert raised.value.__notes__[0] == (
        f"The import stopped before section 1: PyReconstruct could "
        f"not copy section 1 into {made[0]} (injected: disk full while "
        f"copying). It copies each section there before importing into it, so "
        f"that a failed import can be undone."
    )
    notes = "\n".join(getattr(raised.value, "__notes__", []))
    assert (
        "The import could not put back these sections; their files from "
        f"before the import are in {made[0]}: 0"
    ) in notes
    assert sorted(os.listdir(made[0])) == ["0"]
    with open(os.path.join(made[0], "0"), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == files[here.sections[0]]
    shutil.rmtree(made[0])


def test_an_error_after_every_file_is_back_keeps_no_folder(pair, monkeypatch):
    """Something after the last file went back raises out of putting the
    sections back. Every file is back, so no copy is kept or named, and the
    folder of copies is removed."""
    from PyReconstruct.modules.datatypes import trace_import_rollback

    here, other, path = pair
    made = []
    mkdtemp = trace_import_rollback.tempfile.mkdtemp
    monkeypatch.setattr(
        trace_import_rollback.tempfile, "mkdtemp",
        lambda *a, **k: made.append(mkdtemp(*a, **k)) or made[-1],
    )
    restore = trace_import_rollback.TraceImportRollback._restoreSections

    def then_fails(rollback, exc):
        restore(rollback, exc)
        assert rollback.back == set(rollback.sections) == {0, 1}
        raise MemoryError("injected: after every file is back")

    monkeypatch.setattr(trace_import_rollback.TraceImportRollback, "_restoreSections", then_fails)
    files, content = _files(here), _content(here)

    with _read_fails_at(other, 2), pytest.raises(OSError) as raised:
        here.importTraces(other, check_history=False)

    assert raised.value.__notes__ == [
        "Undoing the import stopped: MemoryError('injected: after every file is back')"
    ]
    assert len(made) == 1 and not os.path.exists(made[0])
    assert _files(here) == files
    assert _content(here) == content


def _filled(series):
    """`_files`, each lazy section stub taken as the sha256 its key names.

    A series opened from the local store can hold a stub in place of a
    section file, which the first read of the section fills with bytes of
    exactly that sha256, and the folder holds the stubs' marker while one is
    left (lazy_sections.py). An import reads every section it goes through,
    so the files it puts back are filled ones.
    """
    from PyReconstruct.modules.datatypes import lazy_sections

    folder = series.getwdir()
    digests = _files(series)
    marker = digests.pop(lazy_sections.MARKER, None)
    stubs = 0
    for name in digests:
        stub = lazy_sections.readStub(os.path.join(folder, name))
        if stub is not None:
            digests[name] = stub["key"]
            stubs += 1
    assert (marker is not None) == bool(stubs)
    return digests


@pytest.mark.parametrize("start", ["as opened", "measured in part"])
def test_a_failed_import_measures_each_section_as_it_was(pair, start):
    """IMPORTED is on sections 0 and 2 here, and set to an alignment that
    only section 2 has. Measuring a section that lacks an object's alignment
    clears it (SeriesData.sectionTransform), and a series opened from its
    .jser measures section 0 first, so IMPORTED on section 2 is measured
    with the series alignment ("as opened"). "Measured in part" has only
    section 2 measured again since the alignment was set, which the next
    open changes. Either way a failed import leaves each section measured as
    it was, and the saved series opens as one saved without the import."""
    from PyReconstruct.modules.datatypes.transform import Transform

    here, other, path = pair
    _draw(here, 2, IMPORTED, offset=SHIFT)
    section = here.loadSection(2)
    section.tforms["large"] = Transform([3, 0, 0, 0, 3, 0])
    section.save()
    here.setAttr(IMPORTED, "alignment", "large")
    section = here.loadSection(2)
    section.modified_contours.add(IMPORTED)
    section.save()
    if start == "as opened":
        here.saveJser(path, close=True)
        here = Series.openJser(path, progress=NullProgressReporter)
    try:
        here.setProgressReporter(NullProgressReporter)
        measured, unsaved = _measured(here), _files(here)
        # what a .jser saved without the import opens to. That Save writes
        # the series file and nothing else, and measures nothing again: what
        # the failed import must leave is the folder after it
        here.saveJser(path)
        saved = _files(here)
        assert {n for n in unsaved.keys() | saved.keys() if unsaved.get(n) != saved.get(n)} == {"here.ser"}
        assert _measured(here) == measured
        files = _filled(here)
        control = _saved(path)["measured"]
        # opening the .jser on its own can fill this folder's stubs, with
        # the bytes their keys name
        assert _filled(here) == files
        assert (measured["areas"][IMPORTED] == pytest.approx(10.0)) == (start == "measured in part")
        assert control["areas"][IMPORTED] == pytest.approx(2.0)
        # a user column with no options: importUserCols raises TypeError
        other.user_columns = {"no options": None}

        with pytest.raises(TypeError):
            here.importTraces(other, check_history=False)

        assert _measured(here) == measured
        assert _filled(here) == files
        assert here.getAttr(IMPORTED, "alignment") == ("large" if start == "measured in part" else None)
        here.saveJser(path)
        assert _saved(path)["measured"] == control
    finally:
        if not here.closed:
            here.close()


def test_the_attributes_to_measure_with_are_copied_once(pair, monkeypatch):
    """Putting the sections back copies the object attributes to measure
    with once, and before each section gives back only the alignments of
    the names on it, so the work grows with what is put back rather than
    with every object for every section."""
    from PyReconstruct.modules.datatypes.trace_import_rollback import TraceImportRollback

    here, other, path = pair
    copies, realigned = [], []
    measuring, realign = TraceImportRollback._measuringAttributes, TraceImportRollback._realign
    monkeypatch.setattr(
        TraceImportRollback, "_measuringAttributes",
        lambda self, exc: copies.append(1) or measuring(self, exc),
    )
    monkeypatch.setattr(
        TraceImportRollback, "_realign",
        lambda self, section, aligned: realigned.append(section.n) or realign(self, section, aligned),
    )
    with _read_fails_at(other, 2), pytest.raises(OSError):
        here.importTraces(other, check_history=False)
    assert copies == [1]
    assert realigned == [0, 1]


@pytest.mark.parametrize("fault", ["read", "hook"])
def test_a_copy_read_before_its_file_went_back_is_not_saved(pair, fault):
    """A window keeps copies of sections and reads them again from each file
    a pass writes (Series.setPassWriteHook); a stand-in for it here keeps a
    copy of section 0. The import writes section 0 and the copy is read
    again, then section 2 of the other series will not read. Undoing the
    import puts the file back, but section 0 will not read again, or the
    stand-in fails to read it. The copy still holds the import: saving it
    writes nothing, a copy read afterward saves as usual, a change made to
    the old copy is refused out loud and not written, and the .jser keeps
    none of the import. A copy of section 1 read before the import, which
    the stand-in leaves alone, holds what its file was put back to, and
    saves as usual with a change. Section 1, put back after section 0, is
    still measured and handed to the stand-in."""
    from PyReconstruct.modules.datatypes.section import ChangedAfterFailedImport

    here, other, path = pair
    held = {0: here.loadSection(0)}
    early = here.loadSection(1)
    armed = [False]
    # the sections handed to the stand-in once the import failed
    handed = []
    measured = _measured(here)

    def hook(section):
        if armed[0] and fault == "hook":
            armed[0] = False
            raise RuntimeError("injected: the window")
        handed.append(section.n)
        if section.n in held and section is not held[section.n]:
            held[section.n] = here.loadSection(section.n)

    load = here.loadSection

    def read(n):
        if armed[0] and fault == "read":
            armed[0] = False
            raise OSError("injected: reading section 0 again")
        return load(n)

    def other_read(n):
        if n == 2:
            armed[0] = True
            handed.clear()
            raise OSError("injected section read failure")
        return other_load(n)

    other_load = other.loadSection
    here.setPassWriteHook(hook)
    files = _files(here)
    with patch.object(here, "loadSection", read), \
            patch.object(other, "loadSection", other_read), \
            pytest.raises(OSError, match="injected section read failure") as raised:
        here.importTraces(other, check_history=False)
    here.setPassWriteHook(None)

    notes = "\n".join(raised.value.__notes__)
    assert "the copies of them held during it were not read again: 0" in notes
    assert ("injected: reading section 0 again" in notes) == (fault == "read")
    assert ("injected: the window" in notes) == (fault == "hook")
    # section 0 failing does not stop section 1: it is handed to the stand-in,
    # and measured as before the import; with the stand-in failing, so is
    # section 0 (one that will not read again keeps the import's numbers)
    assert handed == [1]
    if fault == "hook":
        assert _measured(here) == measured
    stale = held[0]
    assert len(stale.contours[IMPORTED].getTraces()) == 2
    assert _files(here) == files
    # this series' own record, and no other's, changed in place: a put-back
    # does not copy the record of every section
    record = vars(here)["_put_back"]
    assert here.sectionPutBack(0)[0] == here.sectionPutBack(1)[0] == 1
    assert other.sectionPutBack(0) == (0, None) and "_put_back" not in vars(other)
    assert "_put_back" not in vars(Series)
    here.markSectionPutBack(-1, None)
    assert vars(here)["_put_back"] is record and here.sectionPutBack(-1) == (1, None)

    stale.save()
    assert _files(here) == files
    fresh = here.loadSection(0)
    assert len(fresh.contours[IMPORTED].getTraces()) == 1
    fresh.addTrace(_trace("after", offset=7))
    fresh.save()
    stale.save()
    assert "after" in here.loadSection(0).contours

    # a change to the old copy: refused out loud, then left out, and a
    # further change refused again; the file stays as saved from fresh
    saved = _files(here)
    stale.addTrace(_trace("late", offset=9))
    with pytest.raises(ChangedAfterFailedImport, match="Section 0 was not saved"):
        stale.save()
    assert _files(here) == saved
    stale.save()
    assert _files(here) == saved
    stale.addTrace(_trace("later", offset=11))
    with pytest.raises(ChangedAfterFailedImport):
        stale.save()
    assert _files(here) == saved

    # the copy of section 1 read before the import holds its file as put
    # back: saved, it writes nothing, and is then saved as usual
    early.save()
    assert _files(here) == saved
    early.addTrace(_trace("early", offset=13))
    early.save()
    assert "early" in here.loadSection(1).contours
    assert vars(here)["_put_back"] is record

    here.saveJser(path, close=True)
    found, logged = _reopened(path)
    assert found[0] == {MINE: 1, IMPORTED: 1, "after": 1}
    assert {snum: found[snum] for snum in (1, 2)} == {1: {"early": 1}, 2: {MINE: 1}}
    assert not logged


@pytest.mark.parametrize("fails", ["at the first row", "after a row"])
@pytest.mark.parametrize("pair", ["store on"], indirect=True)
def test_an_object_left_out_of_the_import_keeps_every_section(pair, fails, monkeypatch):
    """Opened from the local store, MINE's traces on sections 0 and 2 are
    still rows, read when something first asks for them. An import of
    IMPORTED alone into section 0 keeps what section 0 had before it
    changes it (TraceImportRollback.keep), and reading MINE's rows for that
    stops part way: before the first row, or after one. The error stops the
    import. MINE was left out of it, and keeps both sections: in the object
    list, in its object ids, and in the trace CSV, as the files have it.
    Section 0, which the import never changed, is not put back."""
    from PyReconstruct.modules.datatypes.series_data import TraceColumns

    here, other, path = pair
    here.saveJser(path, close=True)

    def kept(series):
        """What MINE has: its sections, its ids, the trace CSV, the files."""
        return (
            sorted(series.getObjectSections([MINE])),
            {key: oid for key, oid in series.data.object_ids.placed.items() if key[1] == MINE},
            _measured(series)["csv"],
            _filled(series),
        )

    # read from an open of its own: reading it reads MINE's rows
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        before = kept(series)
    finally:
        series.close()
    assert before[0] == [0, 2]
    here = Series.openJser(path, progress=NullProgressReporter)
    try:
        here.setProgressReporter(NullProgressReporter)
        rows = here.data["objects"][MINE].columnRows()
        assert rows is not None
        read = TraceColumns.traceData
        armed = [True]

        def stopped(self, start, stop):
            found = read(self, start, stop)
            if armed[0] and (self, start, stop) == rows:
                armed[0] = False
                if fails == "after a row":
                    yield next(found)
                raise MemoryError("injected: reading MINE's rows")
            yield from found

        monkeypatch.setattr(TraceColumns, "traceData", stopped)
        with pytest.raises(MemoryError, match="injected"):
            here.importTraces(
                other, srange=(0, 1), regex_filters=[IMPORTED], check_history=False,
            )
        assert not armed[0]
        assert kept(here) == before
        # the import stopped before it changed section 0: nothing to put back
        assert here.sectionPutBack(0) == (0, None)
    finally:
        here.close()


def _mine(series):
    """What series data has for MINE, as each reader sees it: its sections,
    its ids, the trace CSV (each trace one row), its count and flat area,
    and how many traces it lists on each section."""
    traces = series.data["objects"][MINE].traces
    return (
        sorted(series.getObjectSections([MINE])),
        {key: oid for key, oid in series.data.object_ids.placed.items() if key[1] == MINE},
        _measured(series)["csv"],
        series.data.getCount(MINE),
        series.data.getFlatArea(MINE),
        {snum: len(tds) for snum, tds in sorted(traces.items())},
    )


class _StopOnceRead:
    """A trace function that stops the first read of an object's rows
    (ObjectData.traces) at its k-th line after the last row was read,
    with the KeyboardInterrupt a Ctrl+C there raises. Lines of later
    reads, which find the traces already built, are not counted."""

    def __init__(self, obj, k):
        self.obj = obj
        self.k = k
        self.read = False
        self.frame = None
        self.seen = 0
        self.fired = None

    def __call__(self, frame, event, arg):
        from PyReconstruct.modules.datatypes.series_data import ObjectData

        if frame.f_code is ObjectData.traces.fget.__code__:
            return self.line
        return None

    def line(self, frame, event, arg):
        if event != "line" or not self.read or self.fired is not None:
            return self.line
        if self.frame is None and frame.f_locals.get("self") is self.obj:
            self.frame = frame
        if frame is self.frame:
            if self.seen == self.k:
                self.fired = frame.f_lineno
                raise KeyboardInterrupt(f"injected after the read, line {frame.f_lineno}")
            self.seen += 1
        return self.line


@pytest.mark.parametrize("reader", ["a read", "an import"])
@pytest.mark.parametrize("pair", ["store on"], indirect=True)
def test_a_read_stopped_after_its_rows_lists_each_trace_once(pair, reader, monkeypatch):
    """Opened from the local store, MINE's traces on sections 0 and 2 are
    rows until something first reads them. That read is stopped at each
    line it runs once every row is read, in turn: alone, or in a filtered
    import of IMPORTED into section 0 that reads MINE to keep section 0
    (TraceImportRollback.keep). Read again, MINE has each trace once: two
    traces, two rows of the trace CSV, the area of two, as the files have
    it, and the import put nothing back."""
    import sys
    from PyReconstruct.modules.datatypes.series_data import TraceColumns

    here, other, path = pair
    here.saveJser(path, close=True)
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        before = _mine(series)
    finally:
        series.close()
    assert before[0] == [0, 2] and before[3] == 2

    stops = []
    for k in range(100):
        series = Series.openJser(path, progress=NullProgressReporter)
        try:
            series.setProgressReporter(NullProgressReporter)
            obj = series.data["objects"][MINE]
            rows = obj.columnRows()
            assert rows is not None
            stop = _StopOnceRead(obj, k)
            real = TraceColumns.traceData

            def traceData(columns, start, end, stop=stop):
                yield from real(columns, start, end)
                if (columns, start, end) == rows:
                    stop.read = True

            with monkeypatch.context() as m:
                m.setattr(TraceColumns, "traceData", traceData)
                previous = sys.gettrace()
                sys.settrace(stop)
                try:
                    if reader == "a read":
                        obj.traces
                    else:
                        series.importTraces(
                            other, srange=(0, 1), regex_filters=[IMPORTED],
                            check_history=False,
                        )
                except KeyboardInterrupt as e:
                    assert "injected" in str(e)
                finally:
                    sys.settrace(previous)
            if stop.fired is None:
                # every line after the read was stopped at once
                assert stop.read
                break
            stops.append(stop.fired)
            assert _mine(series) == before, f"stopped at line {stop.fired}"
            assert series.sectionPutBack(0) == (0, None)
        finally:
            series.close()
    else:
        pytest.fail("the read never ran to its end")
    assert len(stops) >= 2, stops


@pytest.mark.parametrize("hold", ["before its first row", "after its last row"])
@pytest.mark.parametrize("pair", ["store on"], indirect=True)
def test_two_first_reads_at_once_list_each_trace_once(pair, hold, monkeypatch):
    """Two threads read MINE's traces for the first time at once (the crop
    reads an object's sections on a worker thread while the window runs
    its event loop). One is held in its read of the rows, before the first
    row or after the last, while the other reads them all; then it goes on.
    Both get the same traces, the ones the object keeps, and MINE has each
    trace once."""
    import threading
    from PyReconstruct.modules.datatypes.series_data import TraceColumns

    here, other, path = pair
    here.saveJser(path, close=True)
    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        before = _mine(series)
    finally:
        series.close()

    series = Series.openJser(path, progress=NullProgressReporter)
    try:
        series.setProgressReporter(NullProgressReporter)
        obj = series.data["objects"][MINE]
        rows = obj.columnRows()
        assert rows is not None
        real = TraceColumns.traceData
        held, go = threading.Event(), threading.Event()
        got, errors = {}, []

        def traceData(columns, start, end):
            mine = threading.current_thread() is reader and (columns, start, end) == rows
            if mine and hold == "before its first row":
                held.set()
                assert go.wait(10)
            yield from real(columns, start, end)
            if mine and hold == "after its last row":
                held.set()
                assert go.wait(10)

        def read():
            try:
                got["thread"] = obj.traces
            except BaseException as e:
                errors.append(e)
                held.set()

        monkeypatch.setattr(TraceColumns, "traceData", traceData)
        reader = threading.Thread(target=read)
        reader.start()
        try:
            assert held.wait(10)
            got["here"] = obj.traces
        finally:
            go.set()
            reader.join(10)
        assert not reader.is_alive() and not errors
        monkeypatch.undo()
        assert got["thread"] is got["here"] is obj.traces
        assert _mine(series) == before
    finally:
        series.close()


class _FullRecord(dict):
    """A record of TraceImportRollback that has no room for another entry."""

    def __init__(self):
        super().__init__()
        self.tries = 0

    def __setitem__(self, key, value):
        self.tries += 1
        raise MemoryError("injected: no room in the record")


@pytest.mark.parametrize("record", ["paths", "ids", "measured", "oids", "sections"])
def test_a_section_whose_keep_stops_is_not_put_back(pair, record):
    """The import keeps section 0 before it changes it, and writing what it
    kept into one of its records fails. The import stops there, before it
    changed the section, so nothing is put back: no put back count, the
    copy already open stays one Save writes, and the files are as before."""
    from PyReconstruct.modules.datatypes.trace_import_rollback import TraceImportRollback

    here, other, path = pair
    files = _filled(here)
    old = here.loadSection(0)
    assert not old.predatesPutBack()
    rollback = TraceImportRollback(here)
    full = _FullRecord()
    setattr(rollback, record, full)
    with patch(
        "PyReconstruct.modules.datatypes.series.TraceImportRollback",
        return_value=rollback,
    ):
        with pytest.raises(MemoryError, match="no room"):
            here.importTraces(other, check_history=False)
    assert full.tries >= 1
    assert not rollback.back
    for snum in sorted(here.sections):
        assert here.sectionPutBack(snum) == (0, None)
    assert not old.predatesPutBack()
    assert _filled(here) == files
    # and an edit to it is saved
    old.addTrace(_trace(MINE, offset=9))
    old.save()
    assert len(here.loadSection(0).contours[MINE].getTraces()) == BEFORE[0][MINE] + 1
