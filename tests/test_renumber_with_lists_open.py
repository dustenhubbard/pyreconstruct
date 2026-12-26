"""Insert, delete and reorder sections with every kind of list open.

The Section List empties each open list before the section numbers change and
rebuilds them after (TableManager.renumbering). The Object List has a model of
its own, with no setRowCount, so all three commands raised while one was open.

Driven with a real window, its real list manager, the real lists and their own
menu actions. Only the dialogs are answered here.
"""
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Flag, Series, Ztrace
from PyReconstruct.modules.datatypes.section_map import FileNumberShared
from tests import test_trace_import_rollback_gui as rollback
from tests.test_section_renumber_unsaved import select_section, tag_sections

pytestmark = pytest.mark.gui

# the window on a quiet progress reporter
window = rollback.window

SHOWN = 5       # the section in the field
AT = 3          # the section the commands act on
OBJECT = "d03p12"
COMMANDS = ("above", "below", "reorder", "delete", "delete key")


@pytest.fixture
def errors(window, monkeypatch):
    """What a menu action raised. The window's own hook opens an error box,
    which nothing here would close."""
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: raised.append(exc[1]))
    return raised


@pytest.fixture
def lists(window):
    """Every kind of list, with two Object Lists: one as it opens and one
    with a filter. There is a flag on three sections, a z-trace through every
    section, and no section 0, so Reorder sections has a gap to close."""
    series = window.series
    window.changeSection(SHOWN)
    series.deleteSections([0])
    window.field.clearStates()
    tag_sections(window)
    for snum in (AT, SHOWN, SHOWN + 2):
        section = series.loadSection(snum)
        section.addFlag(Flag(f"flag_{snum}", 1, 1, snum, (255, 0, 0)))
        section.save()
    series.ztraces["through"] = Ztrace(
        "through", (255, 0, 0), [(1.0, 1.0, n) for n in sorted(series.sections)]
    )
    series.data.refresh()
    window.field.reload()
    window.seriesModified(True)

    manager = window.field.table_manager
    opened = {}
    for kind in ("section", "object", "trace", "ztrace", "flag"):
        window.field.openList(kind)
        opened[kind] = manager.tables[kind][-1]
    manager.newTable("object", filters={"re_filters": ["d03.*"]})
    opened["filtered"] = manager.tables["object"][-1]
    assert len(manager.tables["object"]) == 2
    for name, table in opened.items():
        assert rows(table), name
    return opened


def rows(table):
    """The text and check state of every cell, as the list shows them."""
    model = table.table.model()
    return [
        tuple(
            (model.index(r, c).data(), model.index(r, c).data(Qt.CheckStateRole))
            for c in range(model.columnCount())
        )
        for r in range(model.rowCount())
    ]


def shown(lists):
    return {name: rows(table) for name, table in lists.items()}


def newly_built(window, lists):
    """What each list shows when it is built again from the files."""
    window.series.data.refresh()
    for table in lists.values():
        window.field.table_manager.recreateTable(table)
    return shown(lists)


def run(window, lists, dialogs, command):
    """Run a Section List command from its menu or its shortcut."""
    table = lists["section"]
    if command != "reorder":
        select_section(table, AT)
    if command in ("above", "below"):
        number = AT if command == "above" else AT + 1
        dialogs.responses.append((["", number, 0.00254, 0.05], True))
    if command == "delete key":
        window.show()
        window.activateWindow()
        table.raise_()
        QApplication.processEvents()
        table.table.setFocus()
        assert window.getFocusWidget() is table
        QTest.keyClick(table.table, Qt.Key_Backspace)
    else:
        getattr(table, {
            "above": "insertabove_act",
            "below": "insertbelow_act",
            "reorder": "reordersections_act",
            "delete": "delete_act",
        }[command]).trigger()


def moved(command, numbers):
    """{old number: new number} of the sections that are left."""
    if command == "above":
        return {n: n + (n >= AT) for n in numbers}
    if command == "below":
        return {n: n + (n > AT) for n in numbers}
    if command == "reorder":
        return {n: i for i, n in enumerate(sorted(numbers))}
    return {n: n for n in numbers if n != AT}


@pytest.mark.parametrize("command", COMMANDS)
def test_every_list_shows_the_new_numbers(
        window, gui_dialogs, errors, lists, command):
    series = window.series
    old = set(series.sections)
    objects = lists["object"]
    filtered = [r[0][0] for r in rows(lists["filtered"])]
    names = [r[0][0] for r in rows(objects)]
    on = set(series.data["objects"][OBJECT].traces)
    objects.table.selectRow(names.index(OBJECT))
    # a column choice kept by a rebuild
    columns = [(n, not on_ if n == "Count" else on_) for n, on_ in objects.columns]
    series.setOption("object_columns", columns)
    objects.refreshColumns()
    lists["filtered"].refreshColumns()

    run(window, lists, gui_dialogs, command)

    assert errors == []
    assert gui_dialogs.notices == []
    new = moved(command, old)
    added = {"above": {AT}, "below": {AT + 1}}.get(command, set())
    assert set(series.sections) == set(new.values()) | added
    assert [int(r[0][0].split()[0]) for r in rows(lists["section"])] == \
        sorted(series.sections)
    assert set(series.data["objects"][OBJECT].traces) == \
        {new[n] for n in on if n in new}
    # the same objects in the same order, with the same filter and columns
    assert [r[0][0] for r in rows(objects)] == names
    assert [r[0][0] for r in rows(lists["filtered"])] == filtered
    assert len(filtered) < len(names)
    assert lists["filtered"].re_filters == {"d03.*"}
    assert objects.columns == columns
    assert objects.horizontal_headers == lists["filtered"].horizontal_headers
    # as any rebuild leaves it
    assert objects.getSelected() == []

    after = shown(lists)
    assert all(after.values())
    assert after == newly_built(window, lists)


@pytest.mark.parametrize("command", ["above", "delete"])
def test_an_object_list_of_the_selected_traces(
        window, gui_dialogs, errors, lists, command):
    """The field updates this list each time it redraws, so also while the
    numbers change."""
    name, contour = next(
        (n, c) for n, c in window.field.section.contours.items() if len(c)
    )
    window.field.section.selected_traces = [contour[0]]
    window.field.table_manager.newTable("object", selected_only=True)
    lists["selected"] = window.field.table_manager.tables["object"][-1]
    assert [r[0][0] for r in rows(lists["selected"])] == [name]

    run(window, lists, gui_dialogs, command)

    assert errors == []
    assert shown(lists) == newly_built(window, lists)


@pytest.mark.parametrize("command", COMMANDS)
def test_no_list_has_a_row_while_the_numbers_change(
        window, gui_dialogs, errors, lists, command, monkeypatch):
    for name in ("object", "filtered", "section", "ztrace", "flag"):
        lists[name].table.selectAll()
    switch = Series._switchNumbers
    seen = []

    def look(series, *args):
        for when in ("before", "after"):
            seen.append((when, shown(lists), {
                name: table.getSelected() for name, table in lists.items()
            }))
            if when == "before":
                switch(series, *args)

    monkeypatch.setattr(Series, "_switchNumbers", look)
    if command == "reorder":
        lists["section"].table.clearSelection()
    run(window, lists, gui_dialogs, command)

    assert errors == []
    assert [when for when, _, _ in seen] == ["before", "after"]
    for _, on_show, selected in seen:
        assert not any(on_show.values())
        assert not any(selected.values())
    assert all(shown(lists).values())


@pytest.mark.parametrize("command", ["above", "reorder", "delete"])
@pytest.mark.parametrize("name", ["section", "object", "flag"])
def test_a_stop_while_the_lists_are_emptied(
        window, gui_dialogs, errors, lists, command, name, monkeypatch):
    before, sections = shown(lists), dict(window.series.sections)

    def stop():
        raise RuntimeError("stopped")

    monkeypatch.setattr(lists[name], "clearRows", stop)
    run(window, lists, gui_dialogs, command)

    assert [str(e) for e in errors] == ["stopped"]
    assert window.series.sections == sections
    assert shown(lists) == before


@pytest.mark.parametrize("command", ["above", "reorder", "delete"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_a_stop_in_the_change(
        window, gui_dialogs, errors, lists, command, when, monkeypatch):
    switch = Series._switchNumbers

    def stop(series, *args):
        if when == "after":
            switch(series, *args)
        raise RuntimeError("stopped")

    before, sections = shown(lists), dict(window.series.sections)
    monkeypatch.setattr(Series, "_switchNumbers", stop)
    run(window, lists, gui_dialogs, command)

    assert "stopped" in [str(e) for e in errors]
    assert (window.series.sections == sections) == (when == "before")
    after = shown(lists)
    assert all(after.values())
    if when == "before":
        assert after == before
    else:
        assert [int(r[0][0].split()[0]) for r in after["section"]] == \
            sorted(window.series.sections)


@pytest.mark.parametrize("command", ["above", "reorder", "delete"])
@pytest.mark.parametrize("name", ["section", "object", "flag"])
def test_a_stop_in_the_rebuild_of_one_list(
        window, gui_dialogs, errors, lists, command, name, monkeypatch):
    """The lists before it are rebuilt and those after it empty, but for the
    Trace List."""
    def stop(*args, **kwargs):
        raise RuntimeError("stopped")

    with monkeypatch.context() as patch:
        patch.setattr(lists[name], "createTable", stop)
        run(window, lists, gui_dialogs, command)

    assert [str(e) for e in errors] == ["stopped"]
    after = shown(lists)
    expected = newly_built(window, lists)
    order = ["object", "filtered", "trace", "section", "ztrace", "flag"]
    assert sorted(order) == sorted(after)
    rebuilt = set(order[:order.index(name)])
    if command != "delete":
        # the field builds the Trace List itself, when it loads the section
        # under its new number
        rebuilt.add("trace")
    for other in order:
        assert after[other] == (expected[other] if other in rebuilt else []), other
        assert expected[other], other


@pytest.mark.parametrize("command", ["above", "reorder", "delete"])
@pytest.mark.parametrize("where", ["save", "read"])
def test_a_stop_before_the_first_list_is_rebuilt(
        window, gui_dialogs, errors, lists, command, where, monkeypatch):
    """The rebuild saves first, then reads the sections. With either failed
    the lists stay empty, but for the Trace List."""
    data = window.series.data
    changed = []
    after_change = Series.saveAfterRenumbering

    def note(series):
        changed.append(True)
        return after_change(series)

    def stopping(act):
        def stop(*args, **kwargs):
            if changed:
                raise OSError("no space")
            return act(*args, **kwargs)
        return stop

    with monkeypatch.context() as patch:
        patch.setattr(Series, "saveAfterRenumbering", note)
        if where == "save":
            patch.setattr(window, "saveAllData", stopping(window.saveAllData))
        else:
            patch.setattr(data, "refresh", stopping(data.refresh))
        run(window, lists, gui_dialogs, command)

    assert [str(e) for e in errors] == ["no space"]
    after = shown(lists)
    # the field builds the Trace List itself, when it loads the section
    # under its new number
    trace = after.pop("trace")
    assert not any(after.values())
    if command == "delete":
        assert trace == []
    else:
        assert trace == newly_built(window, lists)["trace"] != []


@pytest.mark.parametrize("object_lists", [True, False])
@pytest.mark.parametrize("missing", [False, True])
def test_a_section_file_missing_while_the_last_list_fails(
        window, gui_dialogs, errors, lists, object_lists, missing, monkeypatch):
    """The rows on show still have their data, so a command on one works."""
    if not object_lists:
        for name in ("object", "filtered"):
            lists.pop(name).close()
    series = window.series
    file = Path(series.hidden_dir) / series.sections[1]
    away = file.with_suffix(".missing")

    def stop():
        if missing:
            file.rename(away)
        raise RuntimeError("stopped")

    monkeypatch.setattr(lists["flag"], "createTable", stop)
    try:
        run(window, lists, gui_dialogs, "delete")
    finally:
        if away.exists():
            away.rename(file)

    assert [str(e) for e in errors] == ["stopped"]
    table = lists["section"]
    numbers = [int(r[0][0].split()[0]) for r in rows(table)]
    assert numbers == sorted(series.sections) == sorted(series.data["sections"])
    if object_lists:
        assert {r[0][0] for r in rows(lists["object"])} == \
            set(series.data["objects"])
        assert series.data.getStart(OBJECT) is not None
    # the section whose file was away: No to the question
    select_section(table, 1)
    gui_dialogs.undo_warning_accepted = False
    sections = dict(series.sections)
    table.delete_act.trigger()
    assert [str(e) for e in errors] == ["stopped"]
    assert series.sections == sections


@pytest.mark.parametrize("command, refusal", [
    ("above", "shared file number"),
    ("reorder", "shared file number"),
    ("delete", "shared file number"),
    # Insert section does not ask for unlocked sections
    ("reorder", "locked"),
    ("delete", "locked"),
    ("above", "no"),
    ("reorder", "no"),
    ("delete", "no"),
])
def test_a_refused_command_leaves_the_lists_as_they_were(
        window, gui_dialogs, errors, lists, command, refusal, monkeypatch):
    series = window.series
    if refusal == "shared file number":
        def refuse(*args, **kwargs):
            raise FileNumberShared("shared", 3, ["a.3", "b.3"])
        monkeypatch.setattr(series, "_startRenumbering", refuse)
    elif refusal == "locked":
        section = series.loadSection(AT)
        section.align_locked = True
        section.save()
        newly_built(window, lists)
    else:
        gui_dialogs.undo_warning_accepted = False
    before, sections = shown(lists), dict(series.sections)

    if refusal == "no" and command == "above":
        select_section(lists["section"], AT)
        lists["section"].insertabove_act.trigger()      # Cancel
    else:
        run(window, lists, gui_dialogs, command)

    assert errors == []
    assert bool(gui_dialogs.notices) == (refusal != "no")
    assert series.sections == sections
    assert shown(lists) == before


@pytest.mark.parametrize("command", ["above", "reorder", "delete"])
def test_the_object_list_works_after_the_change(
        window, gui_dialogs, errors, lists, command):
    """Find first from the row goes to the section by its new number."""
    first = min(window.series.data["objects"][OBJECT].traces)
    new = moved(command, set(window.series.sections))
    run(window, lists, gui_dialogs, command)
    objects = lists["object"]
    objects.table.selectRow([r[0][0] for r in rows(objects)].index(OBJECT))
    assert objects.getSelected() == [OBJECT]
    objects.findFirst()
    assert errors == []
    if first in new:
        assert window.series.current_section == new[first]
    assert OBJECT in window.field.section.contours


def test_an_emptied_object_list_keeps_nothing(lists):
    """Its model finds no name and holds no cell from before."""
    objects = lists["object"]
    assert objects.model.rowOf(OBJECT)[1]
    assert objects.model._cache
    objects.clearRows()
    assert objects.model.rowCount() == 0
    assert objects.model.nameAt(0) is None
    assert objects.model.rowOf(OBJECT) == (0, False)
    assert not objects.model._cache
