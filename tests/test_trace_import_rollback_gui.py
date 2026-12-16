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
