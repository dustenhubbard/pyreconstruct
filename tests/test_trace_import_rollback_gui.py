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
