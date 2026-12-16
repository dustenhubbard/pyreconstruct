"""Preserve Profile keeps the alignments each section already has.

A section inserted into a series with more than one alignment has "default"
alone, so sections can disagree about which alignments exist. The backup (No)
and the copy (Yes) rebuilt every section's alignments from the displayed
section's names, so an alignment only another section had was dropped with its
transform and change time, and an object pinned to it lost the pin. The new
alignment is now added to each section's own alignments, under a name no
section uses.

Undo and Redo take a copy back and bring it again on any series: Undo restored
the sections before it selected the alignment they still have, and raised. A
name only some sections have is in the alignment menu, as no other section may
take it, but the series is never switched to it: that is refused, and nothing
changes.
"""
import json
import sys
from pathlib import Path

import pytest
from shiboken6 import isValid
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Transform

pytestmark = pytest.mark.gui

CURRENT, OTHER = "default", "LOCAL_d03"
REFUSAL = ("New Profile", "Enter a new, nonempty profile name.")
# the displayed section (the fixture's current one), the flickered-away one,
# one never opened, and one left as the fixture has it
SHOWN, A, B, PLAIN = 52, 50, 60, 70
SNUMS = [SHOWN, A, B, PLAIN]

# section: (alignments added, alignments removed, change times)
LAYOUTS = {
    # every section has the same alignments, as in the fixture
    "uniform": {},
    "extra": {
        SHOWN: ({}, [], {CURRENT: "2025-04-04T04:04Z"}),
        A: ({"only-a": [1, 0, 3.5, 0, 1, 2.25]}, [], {"only-a": "2025-03-03T03:03Z"}),
        B: ({"only-b": [0.5, 0, 9.5, 0, 2, -4.25]}, [],
            {"only-b": "2025-01-02T03:04Z", CURRENT: "2025-02-02T02:02Z",
             OTHER: "2024-12-12T12:12Z"}),
    },
    # B already has the names Preserve Profile would propose
    "taken": {
        SHOWN: ({}, [], {CURRENT: "2025-04-04T04:04Z"}),
        B: ({"default (backup)": [1, 0, -7, 0, 1, 7], "default (copy)": [2, 0, 0, 0, 2, 0]}, [],
            {"default (backup)": "2025-01-01T01:01Z", CURRENT: "2025-02-02T02:02Z"}),
    },
    # B lacks an alignment the others have, as an inserted section does
    "lacks": {
        SHOWN: ({}, [], {OTHER: "2025-05-05T05:05Z"}),
        B: ({}, [OTHER], {CURRENT: "2025-02-02T02:02Z"}),
    },
}


def _prepare(main_window, layout):
    """Write the layout's sections, flicker to A and back, unlock the shown one."""
    series = main_window.series
    assert series.current_section == SHOWN and main_window.field.b_section is None
    main_window.saveAllData()
    for snum, (added, removed, stamps) in LAYOUTS[layout].items():
        section = series.loadSection(snum)
        for name, matrix in added.items():
            section.tforms[name] = Transform(matrix)
        for name in removed:
            del section.tforms[name]
        section.tform_changed = dict(stamps)
        section.save()
    # the files as the series opened with them: the window's copy of the shown
    # section, and its undo history, start from them
    main_window.field.reload(clear_states=True)
    # the alignment menu as the series would open with these files
    main_window.createContextMenus()
    main_window.changeSection(A)
    main_window.changeSection(SHOWN)
    assert main_window.field.b_section.n == A
    main_window.field.unlockSection()
    return main_window.field, series


def _rounded(tform):
    return tuple(round(x, 6) for x in tform.getList())


def _view(series, snums=SNUMS):
    """Each section's alignments in order, their change times and other values."""
    out = {}
    for snum in snums:
        section = series.loadSection(snum)
        out[snum] = (
            [(k, _rounded(v)) for k, v in section.tforms.items() if k != "no-alignment"],
            dict(section.tform_changed or {}),
            {k: tuple(v) for k, v in section.bc_profiles.items()},
            (section.mag, section.thickness, section.src),
        )
    return out


def _saved(series, snums=SNUMS):
    """The alignments and change times the saved .jser has."""
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {
        s: ([(k, tuple(round(x, 6) for x in v)) for k, v in rows[s]["tforms"].items()],
            dict(rows[s].get("tform_changed") or {}))
        for s in snums
    }


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


def _ask(monkeypatch, *typed):
    """Answer the New Profile name box: the proposed name, or the names typed in."""
    proposed, answers = [], list(typed)

    def get_text(*args, text="", **kwargs):
        proposed.append(text)
        return (answers.pop(0) if answers else text), True

    monkeypatch.setattr(QInputDialog, "getText", get_text)
    return proposed


def _pin(series):
    series.setAttr("pinned-a", "alignment", "only-a")
    series.setAttr("pinned-b", "alignment", "only-b")
    series.setAttr("pinned-other", "alignment", OTHER)
    series.setAttr("pinned-nowhere", "alignment", "nowhere")


def _pins(series):
    return {name: series.getAttr(name, "alignment")
            for name in ("pinned-a", "pinned-b", "pinned-other", "pinned-nowhere")}


def _errors(monkeypatch):
    """Exceptions that reach sys.excepthook (the app's error dialog)."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, value, tb: errors.append(value))
    return errors


def _menu(main_window):
    """The Series alignment submenu's entries, and the checked ones."""
    for menu in main_window.field_menu.findChildren(QMenu):
        if menu.title() == "Series alignment":
            actions = menu.actions()
            return ([a.text() for a in actions], [a.text() for a in actions if a.isChecked()])
    raise AssertionError("no Series alignment submenu")


def _measured(series, snums=SNUMS):
    """Each object's trace measurements on the sections, in the series alignment."""
    out = {}
    for name in sorted(series.data["objects"]):
        for snum in snums:
            for i, trace in enumerate(series.data.getTraceData(name, snum) or []):
                out[name, snum, i] = (
                    tuple(round(x, 4) for x in trace.getCentroid()),
                    round(trace.getArea(), 6), round(trace.getLength(), 4),
                )
    return out


def _file_tforms(series, snum):
    """A section file's alignments, read without building the Section."""
    tforms = json.loads(Path(series.presentSection(snum)).read_text())["tforms"]
    return [(k, tuple(round(x, 6) for x in v)) for k, v in tforms.items() if k != "no-alignment"]


def _snapshot(main_window, snums=SNUMS):
    """What a step leaves, after checking the window agrees with the files.

    The held sections have their files' alignments and show the series
    alignment; the menu lists every name a section has and checks the series
    alignment; the series data is what a refresh from the files measures.
    """
    main_window.saveAllData()
    series, field = main_window.series, main_window.field
    for section in (field.section, field.b_section):
        if section is not None:
            held = [(k, _rounded(v)) for k, v in section.tforms.items() if k != "no-alignment"]
            assert held == _file_tforms(series, section.n), section.n
            assert section.tform.equals(section.tforms[series.alignment])
    entries, checked = _menu(main_window)
    assert entries == sorted(series.alignmentNames())
    assert checked == [series.alignment]
    measured = _measured(series, snums)
    series.data.refresh()
    assert _measured(series, snums) == measured
    return {
        "alignment": series.alignment,
        "view": _view(series, snums),
        "pins": _pins(series),
        "measured": measured,
        "menu": entries,
    }


def _drawing(main_window):
    """A progress reporter that reads what the field draws, at each update.

    The app's progress dialog runs the event loop, where the field can
    repaint the sections it holds while an undo restores the files. The
    errors are kept here, to assert on.
    """
    field, errors = main_window.field, []

    class Reporter(NullProgressReporter):
        def set_progress(self, percent):
            for section in (field.section, field.b_section):
                if section is not None:
                    try:
                        section.tform
                    except KeyError as e:
                        errors.append(e)

    main_window.series.setProgressReporter(Reporter)
    return errors


def _undo_redo_reopen(main_window, before, copied, after, snums=SNUMS):
    """Undo the adjustment, then the copy; Redo both; save, reopen.

    copied is the state between the two: the new alignment on every section
    and no adjustment yet.
    """
    drawn = _drawing(main_window)
    main_window.undo()
    assert _snapshot(main_window, snums) == copied
    main_window.undo()
    assert _snapshot(main_window, snums) == before
    main_window.undo(redo=True)
    assert _snapshot(main_window, snums) == copied
    main_window.undo(redo=True)
    assert _snapshot(main_window, snums) == after
    assert drawn == []
    _reopen(main_window)
    assert _snapshot(main_window, snums) == after
    saved = _saved(main_window.series, snums)
    for snum in snums:
        assert saved[snum] == tuple(after["view"][snum][:2]), snum


@pytest.mark.parametrize("layout", ["uniform", "extra", "taken", "lacks"])
@pytest.mark.parametrize("answer", [QMessageBox.No, QMessageBox.Yes], ids=["backup", "copy"])
def test_preserve_profile_keeps_every_sections_alignments(
    main_window, main_window_dialogs, monkeypatch, layout, answer,
):
    errors = _errors(monkeypatch)
    field, series = _prepare(main_window, layout)
    _pin(series)
    start = _snapshot(main_window)
    before = _view(series)
    shown_before = dict(before[SHOWN][0])[CURRENT]
    main_window_dialogs.message_box_response = answer
    proposed = _ask(monkeypatch)
    suffix = "copy" if answer == QMessageBox.Yes else "backup"
    name = f"default ({suffix} 2)" if layout == "taken" else f"default ({suffix})"

    field.translateTform(5, 7)
    main_window.saveAllData()

    assert len(main_window_dialogs.message_boxes) == 1
    if answer == QMessageBox.Yes:
        assert proposed == [name]
        assert series.alignment == name
    else:
        assert series.alignment == CURRENT
    moved = shown_before[:2] + (round(shown_before[2] + 5, 6),) + shown_before[3:5] + (round(shown_before[5] + 7, 6),)
    after = _view(series)
    copied = {}
    for snum in SNUMS:
        names, stamps, profiles, values = before[snum]
        tforms = dict(names)
        expected = [*names, (name, tforms[CURRENT])]
        expected_stamps = dict(stamps)
        if CURRENT in stamps:
            expected_stamps[name] = stamps[CURRENT]
        copied[snum] = (list(expected), dict(expected_stamps), profiles, values)
        got, got_stamps, got_profiles, got_values = after[snum]
        got_stamps = dict(got_stamps)
        if snum == SHOWN:
            # the adjustment goes to the profile adjusted, stamped now
            adjusted = name if answer == QMessageBox.Yes else CURRENT
            expected = [(k, moved if k == adjusted else v) for k, v in expected]
            assert got_stamps.pop(adjusted) != stamps.get(adjusted)
            expected_stamps.pop(adjusted, None)
        assert got == expected, snum
        assert got_stamps == expected_stamps, snum
        assert (got_profiles, got_values) == (profiles, values), snum
    # every name some section has survives; a name no section has is cleared
    pins = {"pinned-a": "only-a", "pinned-b": "only-b", "pinned-other": OTHER, "pinned-nowhere": None}
    if layout != "extra":
        pins["pinned-a"] = pins["pinned-b"] = None
    assert _pins(series) == pins
    # every name has its entry in the Series alignment menu
    for alignment in series.alignmentNames():
        assert hasattr(main_window, f"{alignment}_alignment_act"), alignment

    end = _snapshot(main_window)
    assert end["view"] == after and end["pins"] == pins
    assert end["measured"] != start["measured"]
    assert start["pins"] == {"pinned-a": "only-a", "pinned-b": "only-b",
                             "pinned-other": OTHER, "pinned-nowhere": "nowhere"}
    # Undo takes back the adjustment, then the new alignment on every section,
    # and the alignment shown before it; Redo brings both back
    between = {**end, "view": copied, "measured": start["measured"]}
    _undo_redo_reopen(main_window, start, between, end)
    assert errors == []


@pytest.mark.parametrize("layout", ["extra", "lacks"])
def test_a_later_adjustment_after_reopening_keeps_them(main_window, main_window_dialogs, layout):
    """Reopen, page to B, adjust it: a second backup goes to each section."""
    field, series = _prepare(main_window, layout)
    main_window_dialogs.message_box_response = QMessageBox.No
    field.translateTform(5, 7)
    field, series = _reopen(main_window)
    before = _view(series)
    main_window.changeSection(B)
    field.unlockSection()

    field.translateTform(-2, 3)
    main_window.saveToJser(notify=False)

    after = _view(series)
    for snum in SNUMS:
        names = dict(before[snum][0])
        assert [k for k, _ in after[snum][0]] == [k for k, _ in before[snum][0]] + ["default (backup 2)"], snum
        # each section's own transform as it was when B was adjusted
        assert dict(after[snum][0])["default (backup 2)"] == names[CURRENT], snum
        assert dict(after[snum][0])["default (backup)"] == names["default (backup)"], snum
        if snum != B:
            assert after[snum][:2] == (before[snum][0] + [("default (backup 2)", names[CURRENT])],
                                       {**before[snum][1], **({"default (backup 2)": before[snum][1][CURRENT]}
                                                              if CURRENT in before[snum][1] else {})}), snum
    if layout == "extra":
        assert dict(after[B][0])["only-b"] == dict(before[B][0])["only-b"]


@pytest.mark.parametrize("typed", ["only-b", "default (backup)", " only-a ", "no-alignment"])
def test_a_typed_name_another_section_has_is_refused(
    main_window, main_window_dialogs, monkeypatch, typed,
):
    field, series = _prepare(main_window, "extra")
    section = series.loadSection(B)
    section.tforms["default (backup)"] = Transform([1, 0, 1, 0, 1, 1])
    section.save()
    before = _view(series)
    shown = field.section.tform.getList()
    main_window_dialogs.message_box_response = QMessageBox.Yes
    # refused twice, then the proposed name
    proposed = _ask(monkeypatch, typed, typed)

    field.translateTform(5, 7)
    field.translateTform(5, 7)

    assert main_window_dialogs.message_boxes[1] == REFUSAL
    assert main_window_dialogs.message_boxes[3] == REFUSAL
    assert proposed == ["default (copy)", "default (copy)"]
    assert field.section.tform.getList() == shown
    assert series.alignment == CURRENT
    main_window.saveAllData()
    assert _view(series) == before

    field.translateTform(5, 7)
    assert proposed[-1] == "default (copy)"
    assert series.alignment == "default (copy)"
    main_window.saveAllData()
    assert dict(_view(series)[B][0])["only-b"] == dict(before[B][0])["only-b"]


def test_a_typed_new_name_goes_to_every_section(main_window, main_window_dialogs, monkeypatch):
    field, series = _prepare(main_window, "extra")
    before = _view(series)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    proposed = _ask(monkeypatch, "  hand fit  ")

    field.translateTform(5, 7)
    main_window.saveAllData()

    assert proposed == ["default (copy)"]
    assert series.alignment == "hand fit"
    after = _view(series)
    for snum in (A, B, PLAIN):
        assert after[snum][0] == before[snum][0] + [("hand fit", dict(before[snum][0])[CURRENT])], snum
    assert dict(after[SHOWN][0])[CURRENT] == dict(before[SHOWN][0])[CURRENT]
    assert dict(after[SHOWN][0])["hand fit"] != dict(before[SHOWN][0])[CURRENT]


@pytest.mark.parametrize("layout", ["uniform", "extra"])
def test_undo_and_redo_of_a_typed_copy(main_window, main_window_dialogs, monkeypatch, layout):
    errors = _errors(monkeypatch)
    field, series = _prepare(main_window, layout)
    start = _snapshot(main_window)
    main_window_dialogs.message_box_response = QMessageBox.Yes
    _ask(monkeypatch, "hand fit")

    field.translateTform(5, 7)

    end = _snapshot(main_window)
    assert end["alignment"] == "hand fit"
    copied = {}
    for snum, (names, stamps, profiles, values) in start["view"].items():
        added = {"hand fit": stamps[CURRENT]} if CURRENT in stamps else {}
        copied[snum] = ([*names, ("hand fit", dict(names)[CURRENT])], {**stamps, **added}, profiles, values)
    between = {**end, "view": copied, "measured": start["measured"]}
    _undo_redo_reopen(main_window, start, between, end)
    assert errors == []


def test_cancel_changes_nothing_and_a_later_answer_still_preserves(main_window, main_window_dialogs):
    field, series = _prepare(main_window, "extra")
    before = _view(series)
    shown = field.section.tform.getList()
    main_window_dialogs.message_box_response = QMessageBox.Cancel

    field.translateTform(5, 7)

    assert field.section.tform.getList() == shown
    main_window.saveAllData()
    assert _view(series) == before

    main_window_dialogs.message_box_response = QMessageBox.No
    field.translateTform(5, 7)
    main_window.saveAllData()
    after = _view(series)
    for snum in (A, B, PLAIN):
        assert after[snum][0] == before[snum][0] + [("default (backup)", dict(before[snum][0])[CURRENT])]


def test_an_inserted_section_keeps_the_others_alignments(main_window, main_window_dialogs):
    """Section list ▸ Insert, then the first adjustment on the inserted section."""
    series = main_window.series
    main_window.saveAllData()
    renumbered = series.insertSection(53, "no-image", 0.002, 0.05, save=False)
    series.data.refresh()
    main_window.field.reload(clear_states=True)
    series.saveAfterRenumbering()
    assert renumbered[53] == 54
    snums = [52, 53, 54, 100]
    assert [k for k, _ in _view(series, [53])[53][0]] == [CURRENT]
    before = _view(series, snums)
    main_window.changeSection(53)
    field = main_window.field
    field.unlockSection()
    main_window_dialogs.message_box_response = QMessageBox.No

    field.translateTform(5, 7)
    main_window.saveAllData()

    after = _view(series, snums)
    for snum in (52, 54, 100):
        assert after[snum][0] == before[snum][0] + [("default (backup)", dict(before[snum][0])[CURRENT])]
    assert [k for k, _ in after[53][0]] == [CURRENT, "default (backup)"]
    assert hasattr(main_window, f"{OTHER}_alignment_act")

    main_window.undo()
    main_window.undo()
    main_window.saveAllData()
    assert _view(series, snums) == before
    main_window.undo(redo=True)
    main_window.undo(redo=True)
    main_window.saveAllData()
    assert _view(series, snums) == after
    field, series = _reopen(main_window)
    assert _view(series, snums) == after


def test_a_section_file_changed_outside_the_series_is_not_overwritten(
    main_window, main_window_dialogs,
):
    """B's file gains the proposed name without the open series knowing."""
    field, series = _prepare(main_window, "extra")
    path = Path(series.presentSection(B))
    data = json.loads(path.read_text())
    data["tforms"]["default (backup)"] = [1, 0, 4, 0, 1, 4]
    path.write_text(json.dumps(data))
    before = _view(series)
    shown = field.section.tform.getList()
    main_window_dialogs.message_box_response = QMessageBox.No

    field.translateTform(5, 7)

    assert main_window_dialogs.message_boxes[-1] == (
        "New Profile",
        f'Section {B} already has an alignment named "default (backup)", '
        "so the adjustment was not made.",
    )
    assert field.section.tform.getList() == shown
    main_window.saveAllData()
    assert _view(series) == before

    # the next name picked is free on every section
    field.translateTform(5, 7)
    main_window.saveAllData()
    after = _view(series)
    assert dict(after[B][0])["default (backup)"] == (1, 0, 4, 0, 1, 4)
    for snum in SNUMS:
        assert [k for k, _ in after[snum][0]][-1] == "default (backup 2)", snum


def test_propagation_backup_keeps_other_sections_alignments(
    main_window, main_window_dialogs, monkeypatch,
):
    from PyReconstruct.modules.gui.main import field_widget_4_data as data

    monkeypatch.setattr(data, "notifyConfirm", lambda *a, **k: True)
    field, series = _prepare(main_window, "extra")
    section = series.loadSection(B)
    section.align_locked = False
    section.save()
    before = _view(series)
    main_window_dialogs.message_box_response = QMessageBox.No
    field.setPropagationMode(True)
    field.stored_tform = Transform([1, 0, 5, 0, 1, 7])

    field.propagateTo(to_end=True)
    main_window.saveAllData()

    after = dict(_view(series)[B][0])
    assert after["only-b"] == dict(before[B][0])["only-b"]
    assert after["default (backup)"] == dict(before[B][0])[CURRENT]
    assert _view(series)[B][1]["only-b"] == before[B][1]["only-b"]


def test_a_section_without_the_source_is_left_as_it_is(main_window):
    """B lacks LOCAL_d03, and a copy of LOCAL_d03 is added to the series.

    Called on the series: the window cannot show this series in LOCAL_d03,
    as B lacks it, with or without this change.
    """
    field, series = _prepare(main_window, "lacks")
    main_window.saveAllData()
    before = _view(series)

    taken = series.addAlignment("fit", OTHER, field.series_states)

    after = _view(series)
    assert taken == []
    assert after[B] == before[B]
    for snum in (SHOWN, A, PLAIN):
        assert after[snum][0] == before[snum][0] + [("fit", dict(before[snum][0])[OTHER])], snum
    assert after[SHOWN][1]["fit"] == before[SHOWN][1][OTHER]
    assert "fit" not in after[A][1]


ROUTES = ["menu", "status bar", "direct", "edit dialog"]


def _switch(main_window, monkeypatch, route, name):
    """Ask for the alignment by one route; False if the route does not offer it."""
    if route == "menu":
        # trigger() toggles the checkbox first, as a click does
        getattr(main_window, f"{name}_alignment_act").trigger()
    elif route == "status bar":
        menu = main_window.quickSwitchAlignment()
        try:
            actions = [a for a in menu.actions() if a.text() == name]
            if not actions:
                return False
            actions[0].trigger()
        finally:
            # the menu deletes itself once hidden
            if isValid(menu):
                menu.close()
    elif route == "direct":
        main_window.changeAlignment(name)
    else:
        from PyReconstruct.modules.gui.main import main_window as mw

        offered = []

        class Dialog:
            def __init__(self, parent, alignments, current):
                offered.extend(alignments)

            def exec(self):
                # OK with the row selected; Cancel when the dialog lacks it
                return (name, {}), name in offered

        monkeypatch.setattr(mw, "AlignmentDialog", Dialog)
        main_window.modifyAlignments()
        if name not in offered:
            return False
    return True


def _without(main_window, snum, name=OTHER):
    """Take an alignment off one section's file, as the window opened it."""
    series = main_window.series
    main_window.saveAllData()
    section = series.loadSection(snum)
    del section.tforms[name]
    section.save()
    main_window.field.reload(clear_states=True)
    main_window.createContextMenus()


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("lacking", ["current", "cached", "unopened"])
def test_an_alignment_some_section_lacks_is_not_shown(
    main_window, main_window_dialogs, monkeypatch, route, lacking,
):
    """Every route to the alignment is refused, and nothing changes."""
    errors = _errors(monkeypatch)
    snum = {"current": SHOWN, "cached": A, "unopened": B}[lacking]
    field, series = _prepare(main_window, "uniform")
    _without(main_window, snum)
    lacking_it = [n for n, data in series.data["sections"].items() if OTHER not in data["tforms"]]
    assert lacking_it == [snum]
    assert field.b_section.n == A
    before = _snapshot(main_window)
    readout = main_window.status_readout.alignment_segment.text()
    shown = field.section.tform.getList()
    assert OTHER in before["menu"]

    offered = _switch(main_window, monkeypatch, route, OTHER)

    if offered:
        assert main_window_dialogs.notices[-1] == (
            f'Section {snum} has no alignment named "{OTHER}", '
            "so the alignment was not changed."
        )
    else:
        # the status bar and the dialog list the shown section's alignments
        assert route in ("status bar", "edit dialog") and lacking == "current"
        assert main_window_dialogs.notices == []
    assert series.alignment == CURRENT
    assert not getattr(main_window, f"{OTHER}_alignment_act").isChecked()
    assert main_window.status_readout.alignment_segment.text() == readout
    assert field.section.tform.getList() == shown
    assert _snapshot(main_window) == before
    assert errors == []

    # names every section has still switch, by the same route
    assert _switch(main_window, monkeypatch, route, "no-alignment")
    assert series.alignment == "no-alignment"
    assert _snapshot(main_window)["alignment"] == "no-alignment"
    assert _switch(main_window, monkeypatch, route, CURRENT)
    assert _snapshot(main_window) == before
    assert errors == []


@pytest.mark.parametrize("route", ROUTES)
def test_a_uniform_series_switches_by_every_route(main_window, main_window_dialogs, monkeypatch, route):
    """The control: every section has LOCAL_d03, so every route shows it."""
    errors = _errors(monkeypatch)
    field, series = _prepare(main_window, "uniform")
    before = _snapshot(main_window)

    assert _switch(main_window, monkeypatch, route, OTHER)

    assert series.alignment == OTHER
    assert main_window_dialogs.notices == []
    assert main_window.status_readout.alignment_segment.text() == f"Alignment: {OTHER}"
    now = _snapshot(main_window)
    assert now["view"] == before["view"]
    assert now["measured"] != before["measured"]
    assert field.section.tform.equals(field.section.tforms[OTHER])
    assert errors == []


def test_an_inserted_section_refuses_the_alignments_it_lacks(main_window, main_window_dialogs, monkeypatch):
    """Section list ▸ Insert gives the new section "default" alone."""
    errors = _errors(monkeypatch)
    series = main_window.series
    main_window.saveAllData()
    series.insertSection(53, "no-image", 0.002, 0.05, save=False)
    series.data.refresh()
    main_window.field.reload(clear_states=True)
    series.saveAfterRenumbering()
    main_window.createContextMenus()
    snums = [52, 53, 54]
    before = _snapshot(main_window, snums)
    lacking_it = [n for n, data in series.data["sections"].items() if OTHER not in data["tforms"]]
    assert lacking_it == [53]

    for route in ROUTES:
        assert _switch(main_window, monkeypatch, route, OTHER), route
        assert main_window_dialogs.notices[-1] == (
            f'Section 53 has no alignment named "{OTHER}", so the alignment was not changed.'
        )
        assert _snapshot(main_window, snums) == before, route

    # shown on the inserted section too, where the shown names are its own
    main_window.changeSection(53)
    assert not _switch(main_window, monkeypatch, "status bar", OTHER)
    main_window.changeAlignment("no-alignment")
    assert series.alignment == "no-alignment"
    main_window.changeAlignment(CURRENT)
    assert series.alignment == CURRENT
    assert _snapshot(main_window, snums)["view"] == before["view"]
    assert series.sectionsWithoutAlignment(OTHER) == [53]
    assert series.sectionsWithoutAlignment("no-alignment") == []
    assert errors == []
