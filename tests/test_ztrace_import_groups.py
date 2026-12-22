"""Importing z-traces with groups gives each donor group to the z-trace the
import made, and leaves the series' own z-traces in the groups they had.

A z-trace whose name the series already uses comes in under a new name,
"<name>-imported-<n>", beside the original. The group import still matched
the donor's groups by the donor's name, so the donor group landed on the
original and the renamed copy came in with none. A donor z-trace the import
skipped (it lies on a section the series lacks) also gave its group to the
series' z-trace of that name.

Driven through Series > Import from another series on a real `MainWindow`,
with both stores: the groups are read from the series, from the Z-trace List
a user sees, after Undo and Redo, and from the saved .jser and its reopen.
"""
import json

import pytest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Ztrace

pytestmark = pytest.mark.gui

OWN = "recipientGroup"
DONOR = "donorGroup"

CONFLICT = "importGroupZ"  # same name, other points: comes in renamed
RENAMED = CONFLICT + "-imported-1"
UNIQUE = "importGroupOnly"  # a name of its own: comes in as it is
SAME = "importGroupSame"  # same name, same points: the series' own z-trace
SKIPPED = "importGroupSkipped"  # on a section the series lacks: not imported
FILTERED = "importGroupFiltered"  # left out by the name filter
EXISTING = (CONFLICT, SAME, SKIPPED, FILTERED)
NAMES = EXISTING + (RENAMED, UNIQUE)

# every name but FILTERED, as the import dialog's z-trace filter
FILTERS = ["importGroup(Z|Only|Same|Skipped)"]


# autouse, so the switch is set before `main_window` opens the series: the
# store is chosen when a series opens, so a switch set later reaches only the
# donor and the reopen
@pytest.fixture(params=["store off", "store on"], autouse=True)
def store(request, tmp_path, monkeypatch):
    from PyReconstruct.modules.datatypes import hybrid_store, store_open

    monkeypatch.setenv(hybrid_store.ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1" if request.param == "store on" else "0")
    return request.param


def _assert_store(window, store):
    """The series uses the local store exactly when the case asks for it."""
    from PyReconstruct.modules.datatypes.store_save import heldStore

    assert (heldStore(window.series) is not None) == (store == "store on")


def _setup(window):
    """Four z-traces of the series' own, each in its own group."""
    series = window.series
    n = window.field.section.n
    points = {CONFLICT: (4, 6), SAME: (5, 5), SKIPPED: (3, 3), FILTERED: (2, 2)}
    for name, (x, y) in points.items():
        series.ztraces[name] = Ztrace(name, (0, 0, 255), [(x, y, n)])
        series.ztrace_groups.add(OWN, name)
    window.field.saveState()
    return n


def _import(window, tmp_path, monkeypatch, n, groups):
    """Import z-traces with Series > Import from a second series whose five
    z-traces are all in DONOR's group, as a user does."""
    from PyReconstruct.modules.gui.main import main_window as mw

    path = tmp_path / "other.jser"
    window.saveAllData()
    window.series.saveJser(str(path))
    doc = json.loads(path.read_bytes())
    missing = max(window.series.sections) + 1
    doc["series"]["ztraces"] = {
        CONFLICT: dict(color=[255, 0, 0], points=[[6, 6, n]]),
        UNIQUE: dict(color=[0, 255, 0], points=[[7, 7, n]]),
        SAME: dict(color=[0, 0, 255], points=[[5, 5, n]]),
        SKIPPED: dict(color=[0, 0, 255], points=[[3, 3, missing]]),
        FILTERED: dict(color=[0, 0, 255], points=[[8, 8, n]]),
    }
    doc["series"]["ztrace_groups"] = {
        DONOR: [CONFLICT, UNIQUE, SAME, SKIPPED, FILTERED],
    }
    path.write_text(json.dumps(doc))
    monkeypatch.setattr(mw.FileDialog, "get", lambda *a, **k: str(path))
    monkeypatch.setattr(
        mw.ImportSeriesDialog, "exec",
        lambda self: ({"z-traces": [FILTERS, [("groups", groups)]]}, True),
    )
    window.importfromseries_act.trigger()
    QApplication.processEvents()


def _groups(series):
    """{name: sorted groups} for each name the series has."""
    return {
        name: sorted(series.ztrace_groups.getObjectGroups(name))
        for name in NAMES if name in series.ztraces
    }


def _listed(window):
    """{name: sorted groups in its Groups cell} for each name the Z-trace
    List shows."""
    from test_ztrace_list_find import _open_list

    table = _open_list(window).table
    header = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    col = header.index("Groups")
    cells = {
        table.item(r, 0).text(): sorted(filter(None, table.item(r, col).text().split(", ")))
        for r in range(table.rowCount())
    }
    return {name: cells[name] for name in NAMES if name in cells}


BEFORE = {CONFLICT: [OWN], SAME: [OWN], SKIPPED: [OWN], FILTERED: [OWN]}
AFTER = {
    CONFLICT: [OWN],  # the original keeps its groups
    SAME: [DONOR, OWN],  # the same z-trace: the donor group joins its own
    SKIPPED: [OWN],
    FILTERED: [OWN],
    RENAMED: [DONOR],  # the renamed copy carries the donor's group
    UNIQUE: [DONOR],
}


def test_imported_groups_go_to_the_ztraces_the_import_made(
    main_window, local_series_settings, tmp_path, monkeypatch, store
):
    window = main_window
    _assert_store(window, store)
    local_series_settings(window)
    n = _setup(window)
    assert _groups(window.series) == BEFORE

    _import(window, tmp_path, monkeypatch, n, groups=True)
    series = window.series
    assert [tuple(p) for p in series.ztraces[RENAMED].points] == [(6, 6, n)]
    assert [tuple(p) for p in series.ztraces[CONFLICT].points] == [(4, 6, n)]
    assert _groups(series) == AFTER
    assert _listed(window) == AFTER

    window.undo_act.trigger()
    QApplication.processEvents()
    assert _groups(window.series) == BEFORE
    window.redo_act.trigger()
    QApplication.processEvents()
    assert _groups(window.series) == AFTER

    assert window.saveToJser(notify=False) != "cancel"
    jser_fp = window.series.jser_fp
    window.openSeries(jser_fp=jser_fp, query_prev=False)
    QApplication.processEvents()
    _assert_store(window, store)
    assert _groups(window.series) == AFTER
    # read after the reopen: with the local store on, closing the series
    # writes the .jser
    with open(jser_fp, "rb") as f:
        saved = json.loads(f.read())["series"]["ztrace_groups"]
    assert sorted(saved[OWN]) == sorted(EXISTING)
    assert sorted(saved[DONOR]) == sorted([RENAMED, UNIQUE, SAME])


def test_without_groups_the_import_adds_none(
    main_window, local_series_settings, tmp_path, monkeypatch, store
):
    window = main_window
    _assert_store(window, store)
    local_series_settings(window)
    n = _setup(window)

    _import(window, tmp_path, monkeypatch, n, groups=False)
    assert _groups(window.series) == {**BEFORE, RENAMED: [], UNIQUE: []}
