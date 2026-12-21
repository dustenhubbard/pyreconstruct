"""Series > Import series data > From another series, stopped part-way (fork #1352).

Driven through the real menu action on a real window. The other series' second
section will not read, after the import has written the first section here.
The window must show this series as it was, keep the trace drawn just before
the import with its own undo step, and import the traces when tried again.
"""
import sys

import pytest

from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.trace import Trace
from tests.test_undo_object_followups import _draw, _square

pytestmark = pytest.mark.gui

IMPORTED = "rollback_square"
MINE = "rollback_mine"
BEGIN = "Begin importing traces from another series"


@pytest.fixture
def window(main_window):
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    main_window.series.setProgressReporter(NullProgressReporter)
    yield main_window
    main_window.series.setProgressReporter(None)


def _other_series(window, tmp_path):
    """A copy of this series with IMPORTED on every section."""
    window.saveAllData()
    path = tmp_path / "other.jser"
    window.series.saveJser(str(path))
    other = Series.openJser(str(path))
    try:
        for snum in other.sections:
            section = other.loadSection(snum)
            trace = Trace(IMPORTED, (255, 0, 0), True)
            trace.points = _square(other, 0.4)
            section.addTrace(trace)
            section.save()
        other.saveJser(str(path))
    finally:
        other.close()
    return path


def _choose(monkeypatch, path):
    """The file and the import dialog: traces on every section."""
    import PyReconstruct.modules.gui.main.main_window as mw

    monkeypatch.setattr(mw.FileDialog, "get", lambda *a, **k: str(path))
    monkeypatch.setattr(mw.ImportSeriesDialog, "exec", lambda self: (
        {"traces": [None, [], [], 0.95, True, False, True, "self", ""]}, True,
    ))


def _names(window, snum):
    """The names on a section's file, after the window saves what it holds."""
    window.saveAllData()
    return sorted(window.series.loadSection(snum).contours)


def test_an_import_stopped_part_way_leaves_the_window_as_it_was(
        window, main_window_dialogs, monkeypatch, tmp_path):
    first, second = sorted(window.series.sections)[:2]
    path = _other_series(window, tmp_path)
    window.changeSection(first)
    _draw(window, MINE)
    undos = len(window.field.series_states.undos)
    objects = set(window.series.data["objects"])
    assert MINE in objects and IMPORTED not in objects

    # the other series' second section will not read
    real_load = Series.loadSection

    def load(series, snum):
        if series is not window.series and snum == second:
            raise OSError("injected section read failure")
        return real_load(series, snum)

    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
    monkeypatch.setattr(Series, "loadSection", load)
    _choose(monkeypatch, path)
    window.importfromseries_act.trigger()

    assert [str(e) for e in raised] == ["injected section read failure"]
    assert [t.name for t in window.field.section.tracesAsList()].count(IMPORTED) == 0
    assert _names(window, first).count(IMPORTED) == 0
    assert MINE in _names(window, first)
    assert set(window.series.data["objects"]) == objects
    assert len(window.field.series_states.undos) == undos
    assert BEGIN not in str(window.series.getFullHistory())

    # Undo takes back the trace drawn before the import, and Redo brings it back
    window.undo_act.trigger()
    assert MINE not in _names(window, first)
    assert IMPORTED not in _names(window, first)
    window.redo_act.trigger()
    assert MINE in _names(window, first)
    assert IMPORTED not in _names(window, first)

    # tried again, the import brings the traces in
    monkeypatch.setattr(Series, "loadSection", real_load)
    window.importfromseries_act.trigger()
    assert raised == [raised[0]]
    assert "Import successful." in str(main_window_dialogs.notices)
    assert IMPORTED in _names(window, first) and IMPORTED in _names(window, second)
    assert MINE in _names(window, first)
    assert BEGIN in str(window.series.getFullHistory())

    # and its own undo, on every section, takes it back whole
    prompts = main_window_dialogs.linked_undo_prompts
    main_window_dialogs.linked_undo_responses = ["all"]
    window.undo_act.trigger()
    assert main_window_dialogs.linked_undo_prompts == prompts + 1
    assert IMPORTED not in _names(window, first)
    assert IMPORTED not in _names(window, second)
    assert MINE in _names(window, first)


HOST = "rollback_host"
TRAVELER = "rollback_traveler"


@pytest.mark.parametrize("deleted", [None, HOST, TRAVELER])
def test_an_import_stopped_part_way_keeps_a_host_link(
        window, main_window_dialogs, monkeypatch, tmp_path, deleted):
    """TRAVELER is hosted by HOST. The other series is a copy of this one
    that then deleted one of them, so the import, checking the histories
    (the dialog's default), removes it here too. Its second section file is
    gone. After the error the window shows both objects and the link, and
    so does the series saved and opened again."""
    import PyReconstruct.modules.gui.main.main_window as mw
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    series = window.series
    first, second = sorted(series.sections)[:2]
    window.changeSection(first)
    _draw(window, HOST)
    _draw(window, TRAVELER, offset=0.5)
    series.setObjHosts([TRAVELER], [HOST])
    window.saveAllData()
    source = str(tmp_path / "source.jser")
    series.saveJser(source)
    if deleted:
        with Series.openJser(source, progress=NullProgressReporter) as other:
            other.setProgressReporter(NullProgressReporter)
            other.deleteObjects([deleted])
            other.saveJser(source)

    def choose(dialog):
        missing = tmp_path / ".source" / f"source.{second}"
        missing.rename(missing.with_suffix(".away"))
        return {"traces": [None, [], [], 0.95, True, True, True, "self", ""]}, True

    monkeypatch.setattr(mw.FileDialog, "get", lambda *a, **k: source)
    monkeypatch.setattr(mw.ImportSeriesDialog, "exec", choose)
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: raised.append(t))

    def seen(s):
        return [s.data.getCount(name) for name in (HOST, TRAVELER)], s.getObjHosts(TRAVELER)

    assert seen(series) == ([1, 1], [HOST])
    window.importfromseries_act.trigger()

    assert raised == [FileNotFoundError]
    assert seen(series) == ([1, 1], [HOST])
    window.saveAllData()
    saved = str(tmp_path / "saved.jser")
    series.saveJser(saved)
    with Series.openJser(saved, progress=NullProgressReporter) as reopened:
        assert seen(reopened) == ([1, 1], [HOST])


# Putting the series back can stop part-way too. The import writes the
# section shown and the flickered-away one, and the window reads its copies of
# them again from what it wrote. Then the other series' third section will not
# read, and undoing the import puts both files back, but one of the two will
# not read again, will not measure, or the window fails to read it again. The
# window reads its copies again after the error, so it shows the files. The
# trace drawn just before the import is still unsaved, and one is drawn after
# the error, so the user saves. The Save, and the .jser opened on its own,
# must keep both traces and none of the import, with no import entry in the
# history, in both store settings; going to another section and back shows
# the file; and the import then works.

LATER = "rollback_later"

RECOVERY_FAULTS = [
    ("none", None),
    ("read", "shown"), ("read", "flickered"),
    ("measure", "shown"), ("measure", "flickered"),
    ("window", "shown"), ("window", "flickered"),
]


@pytest.fixture(params=["store off", "store on"])
def store(request, tmp_path, monkeypatch):
    from PyReconstruct.modules.datatypes import hybrid_store, store_open

    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1" if request.param == "store on" else "0")
    return request.param


def _opened(series, tmp_path, name):
    """(names by section, history, {name: (trace count, in the series data)}
    for IMPORTED and LATER) of a copy of the .jser, opened on its own."""
    import shutil
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    copy = tmp_path / f"{name}.jser"
    shutil.copyfile(series.jser_fp, copy)
    with Series.openJser(str(copy), progress=NullProgressReporter) as opened:
        names = {
            snum: sorted(t.name for t in opened.loadSection(snum).tracesAsList())
            for snum in sorted(opened.sections)
        }
        listed = {
            n: (opened.data.getCount(n), n in opened.data["objects"])
            for n in (IMPORTED, LATER)
        }
        return names, str(opened.getFullHistory()), listed


def _held(window):
    """The names on the field's two copies, by section number."""
    field = window.field
    return {
        copy.n: [t.name for t in copy.tracesAsList()]
        for copy in (field.section, field.b_section)
    }


def _saved_without_the_import(series, tmp_path, name, mine, later):
    """The .jser written at close, opened on its own: MINE and LATER as
    many times as given on the first section, nothing of the import (no
    trace, no object, no history entry), and LATER nowhere else."""
    names, history, listed = _opened(series, tmp_path, name)
    first = sorted(names)[0]
    assert names[first].count(MINE) == mine
    assert names[first].count(LATER) == later
    assert all(IMPORTED not in names[snum] for snum in names)
    assert all(LATER not in names[snum] for snum in names if snum != first)
    assert listed[IMPORTED] == (None, False)
    assert listed[LATER] == ((later, True) if later else (None, False))
    assert BEGIN not in history


def _retried(window, main_window_dialogs, tmp_path, raised, mine, later):
    """Tried again, the import brings the traces in and records it."""
    series = window.series
    window.importfromseries_act.trigger()
    assert "Import successful." in str(main_window_dialogs.notices)
    window.save_act.trigger()
    assert window._writeStoreSave(closing=True)
    names, history, listed = _opened(series, tmp_path, "retried")
    first = sorted(names)[0]
    assert all(IMPORTED in names[snum] for snum in names)
    assert names[first].count(MINE) == mine
    assert names[first].count(LATER) == later
    assert listed[IMPORTED] == (len(names), True)
    assert BEGIN in history


@pytest.mark.parametrize("fault, where", RECOVERY_FAULTS)
def test_a_save_after_a_stopped_recovery_keeps_none_of_the_import(
        store, window, main_window_dialogs, monkeypatch, tmp_path, fault, where):
    series = window.series
    first, second, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    assert (window.field.section.n, window.field.b_section.n) == (first, second)
    _draw(window, MINE)
    target = {"shown": first, "flickered": second}.get(where)

    primary = OSError("injected: the other series' third section")
    armed = [False]
    real_load = Series.loadSection
    real_update = series.data.updateSection
    real_hook = series._pass_write_hook
    assert real_hook is not None

    def trip(kind, snum):
        if fault == kind and armed[0] and snum == target:
            armed[0] = False
            raise OSError(f"injected: {kind} of section {snum}")

    def load(s, snum):
        if s is not series and snum == third:
            armed[0] = True
            raise primary
        if s is series:
            trip("read", snum)
        return real_load(s, snum)

    def update(section, *args, **kwargs):
        if kwargs.get("log_events") is False:
            trip("measure", section.n)
        return real_update(section, *args, **kwargs)

    def hook(section):
        trip("window", section.n)
        return real_hook(section)

    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: raised.append(e))
    _choose(monkeypatch, source)
    with monkeypatch.context() as m:
        m.setattr(Series, "loadSection", load)
        m.setattr(series.data, "updateSection", update)
        m.setattr(series, "_pass_write_hook", hook)
        window.importfromseries_act.trigger()

    assert raised == [primary]
    notes = "\n".join(getattr(primary, "__notes__", []))
    if fault == "none":
        assert notes == ""
    else:
        assert f"injected: {fault} of section {target}" in notes
    unread = fault in ("read", "window")
    assert ("the copies of them held during it were not read again: " + str(target) in notes) == unread
    assert "The window could not read" not in notes
    # both files are back
    for snum in (first, second):
        assert IMPORTED not in [t.name for t in real_load(series, snum).tracesAsList()]
    assert MINE in [t.name for t in real_load(series, first).tracesAsList()]
    # and the window read its copies of them again after the error
    held = _held(window)
    assert sorted(held) == [first, second]
    assert all(IMPORTED not in names for names in held.values())
    assert held[first].count(MINE) == 1

    # a trace drawn after the error; neither it nor the one drawn before the
    # import is in the .jser yet: Save
    _draw(window, LATER, offset=0.6)
    assert series.modified and window.save_act.isEnabled()
    window.save_act.trigger()
    assert raised == [primary]
    assert not series.modified
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "saved", mine=1, later=1)

    # another section and back: the window shows the files
    window.changeSection(third)
    window.changeSection(second)
    window.changeSection(first)
    held = _held(window)
    assert all(IMPORTED not in names for names in held.values())
    assert MINE in held[first] and LATER in held[first]
    window.save_act.trigger()
    assert raised == [primary]

    _retried(window, main_window_dialogs, tmp_path, raised, mine=1, later=1)
    assert raised == [primary]


@pytest.mark.parametrize("where", ["shown", "flickered"])
@pytest.mark.parametrize("changed", [False, True], ids=["unchanged", "changed"])
def test_a_copy_the_window_could_not_read_again_is_not_saved(
        store, window, main_window_dialogs, monkeypatch, tmp_path, where, changed):
    """As above, but the section will not read again until the user goes to
    another one: undoing the import and the window after the error both fail
    to read it, and the error says so. The window keeps a copy of it that
    still shows the import. Saved unchanged, the copy is left out, and the
    Save keeps the trace drawn before the import and none of the import.
    Changed (a trace drawn on it, flickered to first when it was the
    flickered-away one), the Save is refused out loud: the series stays
    modified and the change stays on the screen. A second Save leaves the
    change out. Either way the next section and back shows the file, and the
    import then works."""
    from PyReconstruct.modules.datatypes.section import ChangedAfterFailedImport

    series = window.series
    first, second, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    target = {"shown": first, "flickered": second}[where]

    primary = OSError("injected: the other series' third section")
    unreadable = [False]
    stopped = [False]
    real_load = Series.loadSection

    def load(s, snum):
        # the import's read of the other series, once
        if s is not series and snum == third and not stopped[0]:
            stopped[0] = unreadable[0] = True
            raise primary
        if s is series and unreadable[0] and snum == target:
            raise OSError(f"injected: reading section {snum}")
        return real_load(s, snum)

    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: raised.append(e))
    _choose(monkeypatch, source)
    monkeypatch.setattr(Series, "loadSection", load)
    window.importfromseries_act.trigger()

    assert raised == [primary]
    notes = "\n".join(primary.__notes__)
    assert f"injected: reading section {target}" in notes
    assert "the copies of them held during it were not read again: " + str(target) in notes
    assert "The window could not read the sections it shows again" in notes
    # the file is back; the window's copy of it shows the import, the other
    # copy was read again
    assert IMPORTED not in [t.name for t in real_load(series, target).tracesAsList()]
    held = _held(window)
    assert IMPORTED in held[target]
    assert all(IMPORTED not in held[snum] for snum in held if snum != target)

    if changed:
        if where == "flickered":
            # the flicker swaps the copies and reads nothing
            window.changeSection(second)
            assert window.field.section.n == second
        # past the refusal up front, as an edit it misses would
        _let_edits_reach_a_held_copy(monkeypatch)
        _draw(window, LATER, offset=0.6)
        assert LATER in _held(window)[target]
    assert series.modified
    window.save_act.trigger()
    if changed:
        assert raised[:1] == [primary] and len(raised) == 2
        assert isinstance(raised[1], ChangedAfterFailedImport)
        assert f"Section {target} was not saved" in str(raised[1])
        assert series.modified
        assert LATER in _held(window)[target]
        # saved again, the change is left out
        window.save_act.trigger()
        assert len(raised) == 2
    else:
        assert raised == [primary]
    assert not series.modified
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "saved", mine=1, later=0)

    # the section reads again: another section and back shows the file. From
    # the first section, as above: a change to the flickered-away section
    # swaps the copies back
    unreadable[0] = False
    window.changeSection(first)
    assert window.field.section.n == first
    window.changeSection(third)
    window.changeSection(second)
    window.changeSection(first)
    held = _held(window)
    assert all(IMPORTED not in names and LATER not in names for names in held.values())
    assert MINE in held[first]
    window.save_act.trigger()
    assert len(raised) == (2 if changed else 1)

    monkeypatch.setattr(Series, "loadSection", real_load)
    _retried(window, main_window_dialogs, tmp_path, raised, mine=1, later=0)
    assert len(raised) == (2 if changed else 1)


# An edit on a copy the window could not read again. Save leaves the copy out,
# so the edit is kept out of everything else the series saves as well: no
# undo step (a later Undo on the copy read again would bring back what the
# import wrote, with no history), no series data and no history entry (the
# next Save writes them whatever happens to the section). The window refuses
# such an edit up front (the tests at the end of this file); the tests here
# switch that off, to check what stands behind it.


def _let_edits_reach_a_held_copy(monkeypatch):
    """Switch off the refusal up front (field_widget_2_trace.refuseHeldSection),
    so an edit reaches the held copy as one that got past it would."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    monkeypatch.setattr(
        field_widget_2_trace, "refuseHeldSection", lambda field: False, raising=False)


def _import_leaving_the_shown_copy_unread(window, monkeypatch, source):
    """Import from source; the other series' third section will not read,
    and the shown section will not read again until unreadable[0] is set
    False, so the window keeps its copy with the import in it. Returns
    (raised, unreadable)."""
    series = window.series
    first, _, third = sorted(series.sections)[:3]
    primary = OSError("injected: the other series' third section")
    unreadable = [False]
    stopped = [False]
    real_load = Series.loadSection

    def load(s, snum):
        if s is not series and snum == third and not stopped[0]:
            stopped[0] = unreadable[0] = True
            raise primary
        if s is series and unreadable[0] and snum == first:
            raise OSError(f"injected: reading section {snum}")
        return real_load(s, snum)

    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda t, e, tb: raised.append(e))
    _choose(monkeypatch, source)
    monkeypatch.setattr(Series, "loadSection", load)
    window.importfromseries_act.trigger()
    assert raised == [primary]
    assert window.field.section.n == first
    # the window's copy shows the import; the file is back
    assert IMPORTED in _held(window)[first]
    assert IMPORTED not in [t.name for t in real_load(series, first).tracesAsList()]
    return raised, unreadable


def _undo_record(window, snum):
    """The section's undo stacks and the series steps, as the objects they hold."""
    states = window.field.series_states
    section_states = states[snum]
    return (
        list(section_states.undo_states),
        section_states.current_state,
        list(section_states.redo_states),
        list(states.undos),
        list(states.redos),
    )


@pytest.mark.parametrize("name", [LATER, IMPORTED])
def test_an_edit_on_a_copy_not_read_again_gets_no_undo_step(
        store, window, main_window_dialogs, monkeypatch, tmp_path, name):
    """A trace drawn on the copy that still shows the import, under a new
    name or the imported one, is refused at Save as before. It adds no undo
    step, no object and no history entry. After the section reads again, a
    trace drawn there under the same name and undone leaves the file as it
    was: Undo cannot bring back the copy's traces."""
    from PyReconstruct.modules.datatypes.section import ChangedAfterFailedImport

    series = window.series
    first, second, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    raised, unreadable = _import_leaving_the_shown_copy_unread(
        window, monkeypatch, source)

    record = _undo_record(window, first)
    objects = set(series.data["objects"])
    history = str(series.getFullHistory())
    _let_edits_reach_a_held_copy(monkeypatch)
    _draw(window, name, offset=0.7)
    assert _held(window)[first].count(name) == (2 if name == IMPORTED else 1)
    assert series.modified
    # no undo step, no object, no history entry
    assert _undo_record(window, first) == record
    assert set(series.data["objects"]) == objects
    assert str(series.getFullHistory()) == history

    window.save_act.trigger()
    assert len(raised) == 2 and isinstance(raised[1], ChangedAfterFailedImport)
    window.save_act.trigger()
    assert len(raised) == 2 and not series.modified
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "saved", mine=1, later=0)
    _, history, _ = _opened(series, tmp_path, "saved-history")
    assert name not in history
    assert _undo_record(window, first) == record

    # the section reads again; the same name drawn there and undone
    unreadable[0] = False
    for snum in (third, second, first):
        window.changeSection(snum)
    assert IMPORTED not in _held(window)[first] and name not in _held(window)[first]
    _draw(window, name, offset=0.8)
    assert _held(window)[first].count(name) == 1
    window.undo_act.trigger()
    assert name not in _held(window)[first]
    window.save_act.trigger()
    assert len(raised) == 2
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "undone", mine=1, later=0)

    _retried(window, main_window_dialogs, tmp_path, raised, mine=1, later=0)
    assert len(raised) == 2


def test_undo_on_a_copy_not_read_again_takes_no_step(
        store, window, main_window_dialogs, monkeypatch, tmp_path):
    """Undo on the copy that still shows the import takes no step: the step
    is there for the copy read again. The series data keeps the trace drawn
    before the import, Save leaves the unchanged copy out, and once the
    section reads again Undo takes that trace back and Redo brings it back."""
    series = window.series
    first, second, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    raised, unreadable = _import_leaving_the_shown_copy_unread(
        window, monkeypatch, source)

    record = _undo_record(window, first)
    history = str(series.getFullHistory())
    _let_edits_reach_a_held_copy(monkeypatch)
    window.undo_act.trigger()
    assert raised[1:] == []
    assert _undo_record(window, first) == record
    assert series.data.getCount(MINE) == 1
    assert str(series.getFullHistory()) == history
    assert MINE in _held(window)[first] and IMPORTED in _held(window)[first]

    window.save_act.trigger()
    assert len(raised) == 1 and not series.modified
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "saved", mine=1, later=0)

    unreadable[0] = False
    for snum in (third, second, first):
        window.changeSection(snum)
    assert IMPORTED not in _held(window)[first]
    window.undo_act.trigger()
    assert MINE not in _held(window)[first]
    window.redo_act.trigger()
    assert MINE in _held(window)[first]
    window.save_act.trigger()
    assert window._writeStoreSave(closing=True)
    _saved_without_the_import(series, tmp_path, "redone", mine=1, later=0)

    _retried(window, main_window_dialogs, tmp_path, raised, mine=1, later=0)
    assert len(raised) == 1


@pytest.mark.parametrize("deleted", [HOST, TRAVELER])
def test_a_delete_on_a_copy_not_read_again_keeps_the_host_link(
        store, window, main_window_dialogs, monkeypatch, tmp_path, deleted):
    """TRAVELER is hosted by HOST, both saved. Either one deleted on the copy
    that still shows the import is refused at Save as before. The series
    keeps both objects, the link and no deletion in its history, now, after
    the second Save and in the .jser opened on its own; and the import then
    works with the link kept."""
    from PyReconstruct.modules.backend.progress import NullProgressReporter
    from PyReconstruct.modules.datatypes.section import ChangedAfterFailedImport
    import shutil

    series = window.series
    first, second, third = sorted(series.sections)[:3]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, HOST)
    _draw(window, TRAVELER, offset=0.65)
    series.setObjHosts([TRAVELER], [HOST])

    def saved(label):
        window.save_act.trigger()
        assert not series.modified and window._writeStoreSave(closing=True)
        copy = shutil.copyfile(series.jser_fp, tmp_path / f"{label}.jser")
        with Series.openJser(str(copy), progress=NullProgressReporter) as opened:
            history = str(opened.getFullHistory())
            return (
                [opened.data.getCount(n) for n in (HOST, TRAVELER, IMPORTED)],
                opened.getObjHosts(TRAVELER),
                "Delete object" in history,
                "Delete trace(s)" in history,
                BEGIN in history,
            )

    assert saved("before") == ([1, 1, None], [HOST], False, False, False)
    raised, unreadable = _import_leaving_the_shown_copy_unread(
        window, monkeypatch, source)
    assert series.getObjHosts(TRAVELER) == [HOST]

    record = _undo_record(window, first)
    history = str(series.getFullHistory())
    _let_edits_reach_a_held_copy(monkeypatch)
    window.field.section.selected_traces = list(window.field.section.contours[deleted])
    window.field.deleteTraces()
    assert deleted not in _held(window)[first]
    # the series is as it was: both objects, the link, no deletion
    assert [series.data.getCount(n) for n in (HOST, TRAVELER)] == [1, 1]
    assert series.getObjHosts(TRAVELER) == [HOST]
    assert str(series.getFullHistory()) == history
    assert _undo_record(window, first) == record

    window.save_act.trigger()
    assert len(raised) == 2 and isinstance(raised[1], ChangedAfterFailedImport)
    assert series.modified
    assert saved("after") == ([1, 1, None], [HOST], False, False, False)
    assert len(raised) == 2

    unreadable[0] = False
    for snum in (third, second, first):
        window.changeSection(snum)
    assert HOST in _held(window)[first] and TRAVELER in _held(window)[first]
    assert IMPORTED not in _held(window)[first]

    window.importfromseries_act.trigger()
    assert "Import successful." in str(main_window_dialogs.notices)
    assert len(raised) == 2
    counts, hosts, *_ , begun = saved("retried")
    assert counts[:2] == [1, 1] and counts[2] == len(series.sections)
    assert hosts == [HOST] and begun


def test_reading_again_after_a_failed_import_is_for_that_series_only(window):
    """The window reads its copies again only for the series it shows, and
    not once that series is closed: a read for any other would drop what is
    unsaved on the field."""
    series = window.series
    _draw(window, MINE)
    shown = window.field.section
    error = RuntimeError("the import's error")

    window._readAgainAfterFailedImport(object(), error)
    assert window.field.section is shown and MINE in shown.contours

    series.closed = True
    try:
        window._readAgainAfterFailedImport(series, error)
    finally:
        series.closed = False
    assert window.field.section is shown and MINE in shown.contours

    # the series it shows: read again from the files
    window.saveAllData()
    window._readAgainAfterFailedImport(series, error)
    assert window.field.section is not shown and MINE in window.field.section.contours
    assert getattr(error, "__notes__", []) == []


# The copy that still shows the import refuses every edit up front, before it
# changes the copy, the series data, the history or the undo history, and says
# why once: a move of traces or z-trace points by mouse or keyboard, a paste,
# a draw, a stamp, a delete, an attribute or name edit, a transform or
# brightness change, an Undo. Saved and opened on its own, the series is as a
# Save just before the edit left it. Once the section is read again, the edit
# works as usual.

AXIS = "rollback_axis"
PASTED = "rollback_pasted"
RENAMED = "rollback_renamed"


@pytest.fixture
def held_notices(monkeypatch):
    """What the field says when it refuses an edit on a held copy. Required:
    offscreen, notify ends in input(), which raises under pytest's capture."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace

    notices = []
    monkeypatch.setattr(
        field_widget_2_trace, "notify",
        lambda message, *a, **k: notices.append(message))
    return notices


def _notice(snum):
    return (
        f"Section {snum} cannot be edited. PyReconstruct could not read it again "
        "after the failed import.\n\n"
        f"To read it again, go to two other sections and then back to section {snum}."
    )


def _state(window):
    """Everything an edit on the held copy may not change: the copy, the
    series data, its history, object attributes and z-traces, and the undo
    record of the section."""
    import copy
    from PyReconstruct.modules.constants import fast_dumps

    field, series = window.field, window.series
    return (
        fast_dumps(field.section.getDict()),
        str(series.getFullHistory()),
        copy.deepcopy(series.obj_attrs),
        {n: [tuple(p) for p in z.points] for n, z in series.ztraces.items()},
        {n: series.data.getCount(n) for n in series.data["objects"]},
        _undo_record(window, field.section.n),
    )


def _saved(window, tmp_path, label):
    """Save, then open the .jser on its own: its history, object attributes,
    z-traces and the traces of every section."""
    import shutil
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    series = window.series
    window.save_act.trigger()
    if series.modified:
        # the first Save refused a changed copy out loud
        window.save_act.trigger()
    assert not series.modified and window._writeStoreSave(closing=True)
    copy = shutil.copyfile(series.jser_fp, tmp_path / f"{label}.jser")
    with Series.openJser(str(copy), progress=NullProgressReporter) as opened:
        return {
            "history": str(opened.getFullHistory()),
            "attrs": {n: {k: v for k, v in a.items() if k != "last_user"}
                      for n, a in opened.obj_attrs.items()},
            "users": {n: a.get("last_user") for n, a in opened.obj_attrs.items()},
            "ztraces": {n: [[round(c, 6) for c in p[:2]] + [p[2]] for p in z.points]
                        for n, z in opened.ztraces.items()},
            "hosts": opened.host_tree.getDict(),
            "traces": {
                snum: sorted(
                    (t.name, t.hidden, tuple((round(x, 6), round(y, 6)) for x, y in t.points))
                    for t in opened.loadSection(snum).tracesAsList())
                for snum in sorted(opened.sections)
            },
            "flags": {snum: sorted((f.name, round(f.x, 6), round(f.y, 6))
                                   for f in opened.loadSection(snum).flags)
                      for snum in sorted(opened.sections)},
            "tforms": {snum: opened.loadSection(snum).tform.getList()
                       for snum in sorted(opened.sections)},
        }


def _mouse(field, kind, point):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
    QApplication.sendEvent(field, QMouseEvent(
        kind, QPointF(point), QPointF(field.mapToGlobal(point)),
        button, buttons, Qt.NoModifier,
    ))


def _gesture(field, points):
    """Press at the first point, move through the rest, release at the last."""
    from PySide6.QtCore import QEvent, QPoint

    points = [QPoint(round(x), round(y)) for x, y in points]
    _mouse(field, QEvent.MouseButtonPress, points[0])
    for point in points[1:]:
        _mouse(field, QEvent.MouseMove, point)
    _mouse(field, QEvent.MouseButtonRelease, points[-1])


def _shortcut(window, keys):
    from PySide6.QtGui import QKeySequence

    found = [a for a in window.actions() if a.shortcut() == QKeySequence(keys)]
    assert len(found) == 1, keys
    return found[0]


def _view_point(window):
    """The section point drawn in the middle of the view."""
    wx, wy, ww, wh = window.series.window
    return window.field.section.tform.map(wx + ww / 2, wy + wh / 2, inverted=True)


def _held_copy(window, monkeypatch, tmp_path, prepare=None):
    """MINE drawn and saved on the first section, prepare(window) run, then
    an import leaving the shown copy unread. Returns (raised, unreadable,
    the .jser a Save leaves before any edit)."""
    series = window.series
    first, second = sorted(series.sections)[:2]
    source = _other_series(window, tmp_path)
    window.changeSection(second)
    window.changeSection(first)
    _draw(window, MINE)
    if prepare:
        prepare(window)
    raised, unreadable = _import_leaving_the_shown_copy_unread(
        window, monkeypatch, source)
    return raised, unreadable, _saved(window, tmp_path, "held")


def _read_again(window, unreadable):
    first, second, third = sorted(window.series.sections)[:3]
    unreadable[0] = False
    for snum in (third, second, first):
        window.changeSection(snum)
    assert not window.field.section.predatesPutBack()
    assert IMPORTED not in _held(window)[first]


def _with_axis(window):
    """A z-trace with a point in the middle of the view on the first two
    sections, saved."""
    first, second = sorted(window.series.sections)[:2]
    x, y = _view_point(window)
    window.series.createZtrace(AXIS, z_points=[(x, y, first), (x, y, second)])
    window.save_act.trigger()


def _select_for_move(window, selection):
    section = window.field.section
    ztrace = window.series.ztraces[AXIS]
    section.selected_traces = (
        list(section.contours[MINE]) if selection == "mixed" else [])
    section.selected_ztraces = [(ztrace, 0)]
    section.selected_flags = []


def _move(window, how):
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import POINTER

    field = window.field
    if how == "keyboard":
        _shortcut(window, "Left").trigger()
        return
    field.setMouseMode(POINTER)
    field.generateView()
    x, y = field.section_layer.pointToPix(window.series.ztraces[AXIS].points[0][:2])
    _gesture(field, [(x, y), (x + 20, y + 10), (x + 40, y + 25)])


@pytest.mark.parametrize("selection", ["z-trace point", "mixed"])
@pytest.mark.parametrize("how", ["mouse", "keyboard"])
def test_a_held_copy_refuses_a_move(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        how, selection):
    """A move of a z-trace point, alone or with a trace, by a pointer drag or
    an arrow key, moves nothing on the held copy: not the series' z-trace
    point, which the next Save would write with no history and no Undo step,
    and not the trace. It says why once. Saved and opened on its own, the
    series is as before. Read again, the same move works and is saved with
    its history."""
    series = window.series
    first = sorted(series.sections)[0]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, _with_axis)
    assert held["ztraces"][AXIS][0][2] == first

    before = _state(window)
    _select_for_move(window, selection)
    _move(window, how)
    assert held_notices == [_notice(first)]
    assert _state(window) == before
    assert _saved(window, tmp_path, "refused") == held
    assert raised[1:] == []

    _read_again(window, unreadable)
    _select_for_move(window, selection)
    _move(window, how)
    assert len(held_notices) == 1
    moved = _saved(window, tmp_path, "moved")
    assert moved["ztraces"][AXIS][0] != held["ztraces"][AXIS][0]
    assert moved["ztraces"][AXIS][1] == held["ztraces"][AXIS][1]
    assert "Modify ztrace" in moved["history"]
    assert (moved["traces"][first] != held["traces"][first]) == (selection == "mixed")
    assert raised[1:] == []


@pytest.mark.parametrize("copied", ["another section", "the held copy"])
def test_a_held_copy_refuses_a_paste(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        copied):
    """A paste on the held copy adds no trace, no history entry and no object
    attributes, whether the clipboard holds a trace copied from another
    section or from the held copy itself. Save used to leave the trace out
    and keep its creation in the history and the attributes. Read again, the
    paste works and is saved with its history."""
    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]

    def copy_from_second(window):
        window.changeSection(second)
        _draw(window, PASTED, offset=0.7)
        field.section.selected_traces = list(field.section.contours[PASTED])
        field.copy()
        window.changeSection(first)

    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path,
        copy_from_second if copied == "another section" else None)
    name = PASTED
    if copied == "the held copy":
        field.section.selected_traces = list(field.section.contours[IMPORTED])
        field.copy()
        name = IMPORTED
    assert [t.name for t in field.clipboard] == [name]

    before = _state(window)
    window.checkActions()
    assert window.paste_act.isEnabled()
    window.paste_act.trigger()
    assert held_notices == [_notice(first)]
    assert _state(window) == before
    after = _saved(window, tmp_path, "refused")
    assert after == held
    assert not _created(after["history"], name, first)
    assert raised[1:] == []

    _read_again(window, unreadable)
    window.paste_act.trigger()
    assert len(held_notices) == 1
    pasted = _saved(window, tmp_path, "pasted")
    assert [t[0] for t in pasted["traces"][first]].count(name) == 1
    assert _created(pasted["history"], name, first)


def _created(history, name, snum):
    """Whether the history records the creation of a trace of name on
    section snum. The first trace of an object is logged as "Create object",
    and one user's creations of one object share a row of section ranges."""
    for row in history.splitlines():
        fields = row.split(", ", 5)
        if len(fields) < 6 or fields[3] != name or not fields[5].startswith("Create"):
            continue
        for srange in fields[4].split():
            low, _, high = srange.partition("-")
            if low.isdigit() and int(low) <= snum <= int(high or low):
                return True
    return False


def _select_mine(window):
    section = window.field.section
    section.selected_traces = list(section.contours[MINE])


def _on_mine(window):
    """The first pixel point of MINE on the held copy."""
    field = window.field
    field.generateView()
    return field.section_layer.traceToPix(field.section.contours[MINE][0])[0]


def _tool(window, mode, points):
    window.field.setMouseMode(mode)
    window.field.generateView()
    _gesture(window.field, points)


def _draw_by_mouse(window, monkeypatch):
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import CLOSEDTRACE

    window.field.setTracingTrace(Trace(LATER, (0, 0, 255), True))
    x, y = _on_mine(window)
    _tool(window, CLOSEDTRACE, [(x + 60, y), (x + 120, y), (x + 120, y + 60), (x + 60, y + 60)])


def _stamp(window, monkeypatch):
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import STAMP

    window.field.setTracingTrace(window.mouse_palette.selectedTrace())
    x, y = _on_mine(window)
    _tool(window, STAMP, [(x + 80, y + 80)])


def _scissors(window, monkeypatch):
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS

    _tool(window, SCISSORS, [_on_mine(window)])


def _knife(window, monkeypatch):
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import KNIFE

    _select_mine(window)
    trace = window.field.section.contours[MINE][0]
    pix = window.field.section_layer.traceToPix(trace)
    xs, ys = [p[0] for p in pix], [p[1] for p in pix]
    mid = (min(xs) + max(xs)) / 2
    _tool(window, KNIFE, [(mid, min(ys) - 20), (mid, (min(ys) + max(ys)) / 2), (mid, max(ys) + 20)])


def _flag(window, monkeypatch):
    from PyReconstruct.modules.gui.dialog import QuickDialog
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import FLAG

    monkeypatch.setattr(QuickDialog, "get", staticmethod(
        lambda *a, **k: (["rollback_flag", (255, 0, 0), ""], True)))
    x, y = _on_mine(window)
    _tool(window, FLAG, [(x + 80, y + 80)])


def _place_a_flag(window):
    field = window.field
    x, y = _on_mine(window)
    field.placeFlag("rollback_flag", x + 80, y + 80, (255, 0, 0), "")
    window.save_act.trigger()


def _edit_flag(window, monkeypatch):
    from PyReconstruct.modules.gui.dialog import FlagDialog

    field = window.field
    flag = field.section.flags[0]
    monkeypatch.setattr(FlagDialog, "exec", lambda self: (
        ("rollback_flag_edited", (0, 255, 0), list(flag.comments), "", False), True))
    field.clicked_trace = flag
    field.edit_flag_event.trigger()


def _attributes(window, monkeypatch):
    from PyReconstruct.modules.gui.dialog import TraceDialog

    monkeypatch.setattr(TraceDialog, "exec", lambda self: (
        Trace(RENAMED, (1, 2, 3), True), True))
    _select_mine(window)
    _trigger(window, window.edittrace_act)


def _trigger(window, action):
    """Trigger an action as the menu does: enabled from the selection."""
    window.checkActions()
    assert action.isEnabled()
    action.trigger()


def _paste_attributes(window, monkeypatch):
    window.field.clipboard = [Trace(RENAMED, (1, 2, 3), True)]
    _select_mine(window)
    _trigger(window, window.pasteattributes_act)


def _hide_mine(window):
    _select_mine(window)
    window.field.hideTraces()
    window.save_act.trigger()


def _overlapping_mine(window):
    _draw(window, MINE, offset=0.22)
    window.save_act.trigger()


def _keep_profile(window, kind):
    """No question about the profile before the first adjustment."""
    field, series = window.field, window.series
    current = series.alignment if kind == "alignment" else series.bc_profile
    profiles = field.section.tforms if kind == "alignment" else field.section.bc_profiles
    assert current in profiles
    field.profile_adjustments[kind, current] = current


def _unlock(window):
    """The section unlocked and saved, so its transform can change."""
    window.field.section.align_locked = False
    window.save_act.trigger()


def _transform(window, monkeypatch):
    assert not window.field.section.align_locked
    _keep_profile(window, "alignment")
    window.field.section.selected_traces = []
    window.field.section.selected_ztraces = []
    _shortcut(window, "Left").trigger()


def _brightness(window, monkeypatch):
    _keep_profile(window, "bc")
    window.incbr_act.trigger()


def _cut(window, monkeypatch):
    _select_mine(window)
    _trigger(window, window.cut_act)


def _delete(window, monkeypatch):
    _select_mine(window)
    window.field.backspace()


def _hide(window, monkeypatch):
    _select_mine(window)
    _trigger(window, window.hidetraces_act)


def _merge(window, monkeypatch):
    _select_mine(window)
    assert len(window.field.section.selected_traces) == 2
    _trigger(window, window.mergetraces_act)


def _unhide_all(window, monkeypatch):
    window.unhideall_act.trigger()


def _undo(window, monkeypatch):
    window.undo_act.trigger()


EDITS = {
    "draw": (None, _draw_by_mouse),
    "stamp": (None, _stamp),
    "scissors": (None, _scissors),
    "knife": (None, _knife),
    "flag": (None, _flag),
    "edit flag": (_place_a_flag, _edit_flag),
    "delete": (None, _delete),
    "cut": (None, _cut),
    "attributes": (None, _attributes),
    "paste attributes": (None, _paste_attributes),
    "hide": (None, _hide),
    "unhide all": (_hide_mine, _unhide_all),
    "merge": (_overlapping_mine, _merge),
    "transform": (_unlock, _transform),
    "brightness": (None, _brightness),
    "undo": (None, _undo),
}


@pytest.mark.parametrize("edit", list(EDITS))
def test_a_held_copy_refuses_every_edit(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path, edit):
    """Each edit on the held copy changes nothing and says why once; Saved
    and opened on its own, the series is as a Save just before it left it."""
    prepare, act = EDITS[edit]
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, prepare)

    before = _state(window)
    act(window, monkeypatch)
    assert held_notices == [_notice(first)]
    assert _state(window) == before
    assert _saved(window, tmp_path, "refused") == held
    assert raised[1:] == []


def test_one_operation_refused_on_a_held_copy_says_so_once(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """Each trace of one operation (a .roi import, a draw and its merge) is
    refused, and the operation says why once. The next one says it again."""
    first = sorted(window.series.sections)[0]
    _held_copy(window, monkeypatch, tmp_path)
    before = _state(window)
    with window.field.fieldOperation():
        _draw(window, LATER, offset=0.6)
        _draw(window, LATER, offset=0.7)
    assert held_notices == [_notice(first)]
    _draw(window, LATER, offset=0.6)
    assert held_notices == [_notice(first)] * 2
    assert _state(window) == before


# The host and z-trace tools take what they act on from the section shown:
# the traces a link joins, and the points of a z-trace. On a held copy each
# press is refused like the other tools', before it reads anything there.


def _click(field, point, right=False):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(
        field, Qt.RightButton if right else Qt.LeftButton,
        pos=QPoint(round(point[0]), round(point[1])))


def _ztool(window, points, finish=True):
    """Left-click each point with the z-trace tool, under AXIS, then
    right-click the last one to finish."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import ZTOOL

    field = window.field
    field.setTracingTrace(Trace(AXIS, (255, 0, 0), True))
    field.setMouseMode(ZTOOL)
    field.generateView()
    for point in points:
        _click(field, point)
    if finish:
        _click(field, points[-1], right=True)


def _on_trace(window, name):
    """A pixel point on the first trace of name on the section shown."""
    field = window.field
    field.findTrace(name)
    field.generateView()
    x, y = field.section_layer.traceToPix(field.section.contours[name][0])[0]
    closest, kind = field.section_layer.getTrace(round(x), round(y))
    assert kind == "trace" and closest.name == name
    return x, y


def _host(window, names):
    """Click a trace of each name in turn with the host tool."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import HOST

    window.field.setMouseMode(HOST)
    for name in names:
        _click(window.field, _on_trace(window, name))


@pytest.mark.parametrize("begun", ["on the held copy", "on another section"])
def test_a_held_copy_refuses_the_ztool(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        begun):
    """The z-trace tool takes no point on the held copy and finishes no
    z-trace there, also one begun on another section. It used to replace
    the z-trace of the same name with points from the held copy, which Save
    wrote, and the Undo of it could not read the section again and was
    lost on close. Undo on the held copy is refused too. Saved and opened
    on its own, the series is as before. Read again, the tool works."""
    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, _with_axis)
    assert [p[2] for p in held["ztraces"][AXIS]] == [first, second]

    before = _state(window)
    states = len(field.series_states.undos)
    points = [(50, 100), (100, 100)]
    if begun == "on another section":
        window.changeSection(second)
        assert not field.section.predatesPutBack()
        _ztool(window, points[:1], finish=False)
        assert field.is_z_tracing
        window.changeSection(first)
        points = points[1:]
    assert field.section.predatesPutBack()
    _ztool(window, points)
    assert held_notices == [_notice(first)] * (len(points) + 1)
    assert _state(window) == before
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "refused") == held

    window.undo_act.trigger()
    assert held_notices[-1] == _notice(first)
    assert _state(window) == before
    assert _saved(window, tmp_path, "undone") == held
    assert raised[1:] == []

    _read_again(window, unreadable)
    count = len(held_notices)
    _ztool(window, [(50, 100), (100, 100)])
    assert len(held_notices) == count
    drawn = _saved(window, tmp_path, "drawn")
    assert drawn["ztraces"][AXIS] != held["ztraces"][AXIS]
    assert first in [p[2] for p in drawn["ztraces"][AXIS]]
    assert drawn["history"] != held["history"]
    assert raised[1:] == []


def _later_on_second(window):
    """LATER drawn on the second section, saved; the first shown again."""
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    _draw(window, LATER, offset=0.6)
    window.changeSection(first)
    window.save_act.trigger()


def _later_on_first(window):
    _draw(window, LATER, offset=0.6)
    window.save_act.trigger()


@pytest.mark.parametrize("begun", [
    "imported hosts mine", "mine hosts imported", "begun on another section"])
def test_a_held_copy_refuses_the_host_tool(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        begun):
    """The host tool picks no trace on the held copy, so it links nothing
    from there, also a link begun on another section. It used to save a
    host link to a trace the failed import had added and Save had left out.
    Saved and opened on its own, the series is as before. Read again, the
    tool links as usual."""
    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]
    elsewhere = begun == "begun on another section"
    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path,
        _later_on_second if elsewhere else _later_on_first)
    assert held["hosts"] == {}

    before = _state(window)
    states = len(field.series_states.undos)
    if elsewhere:
        window.changeSection(second)
        assert not field.section.predatesPutBack()
        _host(window, [LATER])
        assert field.hosted_trace.name == LATER
        window.changeSection(first)
        clicked = [IMPORTED]
    else:
        clicked = [MINE, IMPORTED] if begun == "imported hosts mine" else [IMPORTED, MINE]
    assert field.section.predatesPutBack()
    if elsewhere:
        assert field.hosted_trace.name == LATER
    _host(window, clicked)
    assert held_notices == [_notice(first)] * len(clicked)
    assert series.host_tree.getDict() == {}
    assert _state(window) == before
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "refused") == held
    assert raised[1:] == []

    _read_again(window, unreadable)
    if elsewhere:
        # the refused click left the link from the second section pending;
        # another tool ends it
        from PyReconstruct.modules.gui.main.field_widget_5_mouse import POINTER

        assert field.hosted_trace.name == LATER
        field.setMouseMode(POINTER)
        window.changeSection(second)
        _host(window, [LATER])
        window.changeSection(first)
        _click(field, _on_trace(window, MINE))
        linked = {LATER: [MINE]}
    else:
        _host(window, [MINE, LATER])
        linked = {MINE: [LATER]}
    assert len(held_notices) == len(clicked)
    assert series.host_tree.getDict() == linked
    assert _saved(window, tmp_path, "linked")["hosts"] == linked
    assert raised[1:] == []


def _right(field, kind, point):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.RightButton
    QApplication.sendEvent(field, QMouseEvent(
        kind, QPointF(*point), QPointF(field.mapToGlobal(QPointF(*point).toPoint())),
        Qt.RightButton, buttons, Qt.NoModifier,
    ))


@pytest.mark.parametrize("tool", ["ztool"])
def test_a_right_press_refused_on_a_held_copy_says_why_at_its_release(
        window, main_window_dialogs, held_notices, monkeypatch, tmp_path, tool):
    """The right-click that finishes a z-trace begun on another section is
    refused on the held copy, and the notice opens at its release, not
    during the press. The notice is modal: opened during a right press, it
    took the release with it on macOS, Qt kept the right button down, and
    the field and the palette took no click until the next right-click. The
    pending z-trace stays, nothing changes, and the next press is refused as
    usual. A host link's cancel is not refused: see
    test_a_right_click_cancels_a_host_link_on_a_held_copy."""
    from PySide6.QtCore import QEvent

    field = window.field
    first, second = sorted(window.series.sections)[:2]
    _, _, held = _held_copy(
        window, monkeypatch, tmp_path,
        _with_axis if tool == "ztool" else _later_on_second)
    window.changeSection(second)
    if tool == "ztool":
        _ztool(window, [(50, 100)], finish=False)
    else:
        _host(window, [LATER])
    window.changeSection(first)
    pending = (field.is_z_tracing, list(field.current_ztrace), field.hosted_trace)
    assert pending[0] or pending[2] is not None
    before = _state(window)

    point = (100, 100)
    _right(field, QEvent.MouseButtonPress, point)
    assert held_notices == []
    _right(field, QEvent.MouseButtonRelease, point)
    assert held_notices == [_notice(first)]
    assert (field.is_z_tracing, list(field.current_ztrace), field.hosted_trace) == pending
    assert _state(window) == before

    _click(field, _on_trace(window, IMPORTED))
    assert held_notices == [_notice(first)] * 2
    assert (field.is_z_tracing, list(field.current_ztrace), field.hosted_trace) == pending
    assert _state(window) == before
    assert _saved(window, tmp_path, "refused") == held


# The host tool picks its trace, and the z-trace tool's right-click finishes,
# at the release, on the section shown then. "/" can show another section
# while the button is down, so a held copy is refused at the release too, and
# a right press refused there names its own section at the release.

PARTNER = "rollback_partner"
SWITCHES = ["to the held copy", "from the held copy", "there and back"]


def _button(field, kind, point, right=False):
    """A press or release of one button at a pixel point, sent to the field."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    button = Qt.RightButton if right else Qt.LeftButton
    buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else button
    at = QPointF(*point)
    QApplication.sendEvent(field, QMouseEvent(
        kind, at, QPointF(field.mapToGlobal(at.toPoint())),
        button, buttons, Qt.NoModifier,
    ))


def _flick(window, snum):
    """Press "/": the other of the two sections shown last."""
    _shortcut(window, "/").trigger()
    assert window.field.section.n == snum


def _pixel(window, name):
    """A pixel point on the first trace of name on the section shown, in the
    view as it is."""
    from PySide6.QtCore import QPoint

    field = window.field
    field.generateView()
    x, y = field.section_layer.traceToPix(field.section.contours[name][0])[0]
    point = (round(x), round(y))
    assert field.rect().contains(QPoint(*point))
    closest, kind = field.section_layer.getTrace(*point)
    assert kind == "trace" and closest.name == name
    return point


def _frame(window, names):
    """The view set around the traces of names on the two sections the field
    holds, so a pixel point means the same place on either."""
    field = window.field
    xs, ys = [], []
    for section in (field.section, field.b_section):
        for name in names:
            if name in section.contours:
                for x, y in section.contours[name][0].points:
                    x, y = section.tform.map(x, y)
                    xs.append(x)
                    ys.append(y)
    side = max(max(xs) - min(xs), max(ys) - min(ys)) * 1.5
    x, y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    window.series.window = [x - side / 2, y - side / 2, side, side]
    field.generateView()


def _two_on_second(window):
    """LATER and PARTNER drawn on the second section, saved; the first shown
    again."""
    first, second = sorted(window.series.sections)[:2]
    window.changeSection(second)
    _draw(window, LATER, offset=0.6)
    _draw(window, PARTNER, offset=0.8)
    window.changeSection(first)
    window.save_act.trigger()


@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize("endpoint", ["first", "second"])
def test_a_host_release_on_a_held_copy_picks_no_trace(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        endpoint, switch):
    """A Host click pressed on a section that reads and released after "/"
    showed the held copy picks no trace there, as the first or the second
    trace of a link. It used to pick the trace the failed import had added,
    and Save wrote the link. Pressed on the held copy and released on a
    section that reads, it is refused at the press as before. A pending link
    stays. Undo on the held copy is refused, and saved and opened on its
    own, the series is as before. Released back on a section that reads, or
    finished there afterwards, the tool links as usual."""
    from PySide6.QtCore import QEvent
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import HOST as HOST_TOOL

    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, _two_on_second)
    assert held["hosts"] == {}
    field.setMouseMode(HOST_TOOL)
    _frame(window, [IMPORTED, LATER, PARTNER])
    stale = _pixel(window, IMPORTED)
    _flick(window, second)
    later, partner = _pixel(window, LATER), _pixel(window, PARTNER)
    if endpoint == "second":
        _click(field, later)
        assert field.hosted_trace.name == LATER
    pending = field.hosted_trace
    states = len(field.series_states.undos)

    if switch == "to the held copy":
        _button(field, QEvent.MouseButtonPress, stale)
        _flick(window, first)
        assert held_notices == []
        _button(field, QEvent.MouseButtonRelease, stale)
    elif switch == "from the held copy":
        _flick(window, first)
        _button(field, QEvent.MouseButtonPress, stale)
        assert held_notices == [_notice(first)]
        _flick(window, second)
        _button(field, QEvent.MouseButtonRelease, later)
    else:
        at = partner if endpoint == "second" else later
        _button(field, QEvent.MouseButtonPress, at)
        _flick(window, first)
        _flick(window, second)
        _button(field, QEvent.MouseButtonRelease, at)
        assert held_notices == []
        if endpoint == "first":
            assert field.hosted_trace.name == LATER
            assert series.host_tree.getDict() == {}
            _click(field, partner)
        assert field.hosted_trace is None
        assert series.host_tree.getDict() == {LATER: [PARTNER]}
        assert len(field.series_states.undos) == states + 1
        assert _saved(window, tmp_path, "linked")["hosts"] == {LATER: [PARTNER]}
        assert raised[1:] == []
        return

    assert held_notices == [_notice(first)]
    assert field.hosted_trace is pending
    assert series.host_tree.getDict() == {}
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "refused") == held

    # Undo on the held copy is refused and loses nothing
    if field.section.n != first:
        _flick(window, first)
    window.undo_act.trigger()
    assert held_notices == [_notice(first)] * 2
    assert field.hosted_trace is pending
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "undone") == held
    assert raised[1:] == []

    # finished on the section that reads, the link is made as usual
    _flick(window, second)
    if pending is None:
        _click(field, later)
    _click(field, partner)
    assert len(held_notices) == 2
    assert series.host_tree.getDict() == {LATER: [PARTNER]}
    assert _saved(window, tmp_path, "linked")["hosts"] == {LATER: [PARTNER]}
    assert raised[1:] == []


@pytest.mark.parametrize("switch", SWITCHES)
def test_a_ztool_finish_on_a_held_copy_is_refused(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        switch):
    """The right-click that finishes a z-trace, pressed on a section that
    reads and released after "/" showed the held copy, finishes nothing. It
    used to replace the z-trace of the same name, which Save wrote, and the
    Undo of it was lost on close. Pressed on the held copy and released on a
    section that reads, it finishes nothing either. The pending points stay,
    no series step is added, Undo on the held copy is refused, and saved and
    opened on its own, the series is as before. Released back on a section
    that reads, or finished there afterwards, the z-trace is made as usual."""
    from PySide6.QtCore import QEvent

    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]
    raised, unreadable, held = _held_copy(window, monkeypatch, tmp_path, _with_axis)
    assert [p[2] for p in held["ztraces"][AXIS]] == [first, second]
    _flick(window, second)
    _ztool(window, [(50, 100), (100, 100)], finish=False)
    pending = list(field.current_ztrace)
    assert field.is_z_tracing and [p[2] for p in pending] == [second, second]
    states = len(field.series_states.undos)

    point = (100, 100)
    if switch == "from the held copy":
        _flick(window, first)
    _button(field, QEvent.MouseButtonPress, point, right=True)
    if switch == "from the held copy":
        _flick(window, second)
    else:
        _flick(window, first)
        if switch == "there and back":
            _flick(window, second)
    assert held_notices == []
    _button(field, QEvent.MouseButtonRelease, point, right=True)

    if switch == "there and back":
        assert held_notices == []
        assert not field.is_z_tracing
        assert len(field.series_states.undos) == states + 1
        made = _saved(window, tmp_path, "made")
        assert [p[2] for p in made["ztraces"][AXIS]] == [second, second]
        assert raised[1:] == []
        return

    assert held_notices == [_notice(first)]
    assert field.is_z_tracing and list(field.current_ztrace) == pending
    assert len(field.series_states.undos) == states
    assert [p[2] for p in series.ztraces[AXIS].points] == [first, second]
    assert _saved(window, tmp_path, "refused") == held

    # Undo on the held copy is refused and loses nothing
    if field.section.n != first:
        _flick(window, first)
    window.undo_act.trigger()
    assert held_notices == [_notice(first)] * 2
    assert len(field.series_states.undos) == states
    assert [p[2] for p in series.ztraces[AXIS].points] == [first, second]
    assert _saved(window, tmp_path, "undone") == held
    assert raised[1:] == []

    # finished on the section that reads, the z-trace is made as usual
    _flick(window, second)
    _click(field, point, right=True)
    assert len(held_notices) == 2
    assert not field.is_z_tracing
    assert len(field.series_states.undos) == states + 1
    made = _saved(window, tmp_path, "made")
    assert [p[2] for p in made["ztraces"][AXIS]] == [second, second]
    assert raised[1:] == []


@pytest.mark.parametrize("switch", ["to a section that reads", "to the held copy"])
@pytest.mark.parametrize("tool", ["ztool"])
def test_a_refused_right_press_names_its_section_at_the_release(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        tool, switch):
    """A right press (the z-trace finish) refused on the held copy and released after "/" showed a section that reads still
    says why at its release, and names the held section. It used to say
    nothing. Pressed on a section that reads and released on the held copy,
    it is refused at the release and names the held section. Either way the
    pending z-trace or link stays and nothing changes."""
    from PySide6.QtCore import QEvent
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import HOST as HOST_TOOL

    field = window.field
    first, second = sorted(window.series.sections)[:2]
    _, _, held = _held_copy(
        window, monkeypatch, tmp_path,
        _with_axis if tool == "ztool" else _later_on_second)
    _flick(window, second)
    if tool == "ztool":
        _ztool(window, [(50, 100)], finish=False)
    else:
        field.setMouseMode(HOST_TOOL)
        _click(field, _pixel(window, LATER))
    pending = (field.is_z_tracing, list(field.current_ztrace), field.hosted_trace)
    assert pending[0] or pending[2] is not None
    states = len(field.series_states.undos)

    point = (100, 100)
    reads = switch == "to a section that reads"
    if reads:
        _flick(window, first)
    _button(field, QEvent.MouseButtonPress, point, right=True)
    _flick(window, second if reads else first)
    assert held_notices == []
    _button(field, QEvent.MouseButtonRelease, point, right=True)
    assert held_notices == [_notice(first)]
    assert (field.is_z_tracing, list(field.current_ztrace), field.hosted_trace) == pending
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "refused") == held


# A right-click with a Host link pending only cancels the link: it reads
# nothing on the section and changes nothing, so a held copy takes it, also
# while the palette draws with a locked object.

LOCKS = ["unlocked", "locked palette"]


def _lock_on_button_1(window, trace):
    """trace's object locked and set on palette button 1, and button 0
    chosen again: a click on button 1 then draws with a locked object
    (usingLocked) without changing the tool."""
    palette = window.mouse_palette
    palette.modifyPaletteButton(1, trace.copy())
    window.series.setAttr(trace.name, "locked", True)
    palette.activatePaletteButton(0)
    assert not window.field.usingLocked()


def _later_and_mine_locked(window):
    """LATER on the second section, MINE locked on palette button 1."""
    _later_on_second(window)
    _lock_on_button_1(window, window.field.section.contours[MINE][0])
    window.save_act.trigger()


def _every_notice(monkeypatch, held_notices):
    """The locked-object notice is recorded with the held-copy ones."""
    from PyReconstruct.modules.gui.main import field_widget

    monkeypatch.setattr(
        field_widget, "notify",
        lambda message, *a, **k: held_notices.append(message))


def _pending(field):
    """What a cancel may not touch: an unfinished z-trace."""
    return field.is_z_tracing, list(field.current_ztrace)


@pytest.mark.parametrize("lock", LOCKS)
@pytest.mark.parametrize("where", ["on the held copy", "to the held copy", "from the held copy"])
def test_a_right_click_cancels_a_host_link_on_a_held_copy(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        where, lock):
    """A Host link begun on a section that reads is canceled by a
    right-click on the held copy, with no notice, also one pressed on the
    section that reads and released after "/" showed the held copy, and the
    reverse. It used to be refused with the notice, and the link stayed
    pending until the tool changed. A locked object chosen on the palette
    after the link began does not stop the cancel either: it used to open
    the locked-object notice during the press. Nothing changes: no step, the
    series not modified, no unfinished z-trace touched, and saved and opened
    on its own the series is as before. The next pick on the held copy is
    still refused, and still changes nothing."""
    from PySide6.QtCore import QEvent
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import HOST as HOST_TOOL

    series = window.series
    field = window.field
    first, second = sorted(series.sections)[:2]
    locked = lock == "locked palette"
    raised, unreadable, held = _held_copy(
        window, monkeypatch, tmp_path,
        _later_and_mine_locked if locked else _later_on_second)
    _every_notice(monkeypatch, held_notices)
    assert held["hosts"] == {}

    # the stationary case goes the usual way, the switches by "/"
    stationary = where == "on the held copy"
    go = window.changeSection if stationary else (lambda snum: _flick(window, snum))
    go(second)
    field.setMouseMode(HOST_TOOL)
    _click(field, _pixel(window, LATER))
    assert field.hosted_trace.name == LATER
    go(first)
    if locked:
        window.mouse_palette.palette_buttons[1].click()
        assert field.usingLocked() and field.mouse_mode == HOST_TOOL
    assert field.section.predatesPutBack()
    assert field.hosted_trace.name == LATER
    before = _state(window)
    pending = _pending(field)
    states = len(field.series_states.undos)
    assert not series.modified

    point = (100, 100)
    if where == "to the held copy":
        _flick(window, second)
    _button(field, QEvent.MouseButtonPress, point, right=True)
    assert held_notices == []
    if not stationary:
        _flick(window, first if where == "to the held copy" else second)
    _button(field, QEvent.MouseButtonRelease, point, right=True)
    if field.section.n != first:
        _flick(window, first)

    assert held_notices == []
    assert field.hosted_trace is None and field.current_trace == []
    assert _pending(field) == pending
    assert _state(window) == before
    assert len(field.series_states.undos) == states
    assert not series.modified

    # the next pick, with no Save between, is still refused on the held copy
    _click(field, _on_trace(window, IMPORTED))
    assert held_notices == [_notice(first)]
    assert field.hosted_trace is None
    assert _pending(field) == pending
    assert _state(window) == before
    assert len(field.series_states.undos) == states
    assert not series.modified
    assert series.host_tree.getDict() == {}
    assert _saved(window, tmp_path, "canceled") == held
    assert raised[1:] == []


@pytest.mark.parametrize("lock", LOCKS)
def test_a_right_click_cancels_a_host_link_on_a_section_that_reads(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path,
        lock):
    """The control: on a section that reads, a right-click cancels a
    pending Host link with no notice and no change, also with a locked
    object chosen on the palette after the link began."""
    from PySide6.QtCore import QEvent
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import HOST as HOST_TOOL

    series = window.series
    field = window.field
    _later_on_second(window)
    first, second = sorted(series.sections)[:2]
    window.changeSection(second)
    locked = lock == "locked palette"
    if locked:
        _lock_on_button_1(window, field.section.contours[LATER][0])
    _every_notice(monkeypatch, held_notices)
    saved = _saved(window, tmp_path, "before")
    field.setMouseMode(HOST_TOOL)
    _click(field, _pixel(window, LATER))
    assert field.hosted_trace.name == LATER
    if locked:
        window.mouse_palette.palette_buttons[1].click()
        assert field.usingLocked() and field.mouse_mode == HOST_TOOL
    before = _state(window)
    pending = _pending(field)
    states = len(field.series_states.undos)

    _button(field, QEvent.MouseButtonPress, (100, 100), right=True)
    assert held_notices == []
    _button(field, QEvent.MouseButtonRelease, (100, 100), right=True)
    assert held_notices == []
    assert field.hosted_trace is None and field.current_trace == []
    assert _pending(field) == pending
    assert _state(window) == before
    assert len(field.series_states.undos) == states
    assert _saved(window, tmp_path, "canceled") == saved


def test_a_fresh_press_owes_no_notice_for_a_right_press_never_released(
        store, window, main_window_dialogs, held_notices, monkeypatch, tmp_path):
    """A right press refused on the held copy whose release never came owes
    no notice once a fresh press starts, also after "/" showed a section
    that reads: the fresh click works there as usual."""
    from PySide6.QtCore import QEvent

    field = window.field
    first, second = sorted(window.series.sections)[:2]
    _held_copy(window, monkeypatch, tmp_path, _with_axis)
    _flick(window, second)
    _ztool(window, [(50, 100)], finish=False)

    _flick(window, first)
    _button(field, QEvent.MouseButtonPress, (100, 100), right=True)
    _flick(window, second)
    _button(field, QEvent.MouseButtonPress, (150, 100))
    _button(field, QEvent.MouseButtonRelease, (150, 100))
    assert held_notices == []
    assert [p[2] for p in field.current_ztrace] == [second, second]
