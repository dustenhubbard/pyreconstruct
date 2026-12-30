"""Alignments ▸ Align around object: a new alignment in which whole runs of
sections move until the object runs on (gui/dialog/align_object.py)."""

import numpy as np
import pytest
from PySide6.QtCore import Qt

from PyReconstruct.modules.datatypes import Series, Trace, Transform

pytestmark = pytest.mark.gui

SECTIONS = 30
JUMPS = {12: (0.5, 0.0), 22: (0.1, -0.4)}  # in "default", from that section on
ON = range(3, 28)                          # the sections "d1" is traced on


def course(n):
    """Where the object really is: it bends."""
    return 4 + 0.8 * np.sin(n / 8), 5 + 0.03 * n


@pytest.fixture
def series_jser(qapp, tmp_path):
    """The object bends, and the images of "default" jump at two sections."""
    series = Series.new([f"s{i}.png" for i in range(SECTIONS)], "ALIGN", 0.01, 0.05)
    x = y = 0
    for n in range(SECTIONS):
        x, y = x + JUMPS.get(n, (0, 0))[0], y + JUMPS.get(n, (0, 0))[1]
        section = series.loadSection(n)
        # a scale as well, so that a shift made before it would not fit
        section.tforms["default"] = Transform([2, 0, x, 0, 2, y])
        if n in ON:
            cx, cy = course(n)
            for name, dx in (("d1", 0), ("other", 3)):
                trace = Trace(name, (255, 220, 0))
                trace.points = [
                    ((cx + dx + i) / 2, (cy + j) / 2)
                    for i, j in ((-0.5, -0.4), (0.5, -0.4), (0.5, 0.4), (-0.5, 0.4))
                ]
                trace.closed = True
                section.addTrace(trace, log_event=False)
        section.save()
    series.code = "ALIGN"
    series.window = [0, 0, 10, 10]
    series.save()
    path = tmp_path / "ALIGN.jser"
    series.saveJser(str(path))
    series.close()
    return path


@pytest.fixture
def answer(monkeypatch):
    """Answers the dialog: a function that changes it and gives OK or not."""
    from PyReconstruct.modules.gui.dialog.align_object import AlignObjectDialog
    answers = []
    monkeypatch.setattr(AlignObjectDialog, "exec", lambda dialog: answers.pop(0)(dialog))
    return answers.append


@pytest.fixture
def window(main_window):
    main_window.changeSection(15)
    pick(main_window)
    yield main_window
    if main_window.side_view is not None:
        main_window.side_view.cancel()


def pick(window, *names):
    section = window.field.section
    section.selected_traces = [section.contours[name][0] for name in names or ("d1",)]


def ok(dialog):
    dialog.accept()
    return dialog.result()


def middles(series, alignment, sections=ON):
    """Where the object is on each section, in the field."""
    found = []
    for n in sections:
        section = series.loadSection(n)
        points = np.array(section.contours["d1"][0].points, float)
        found.append(section.tforms[alignment].map(*points.mean(axis=0)))
    return np.array(found)


def tforms(series):
    return {
        n: {a: t.getList() for a, t in series.loadSection(n).tforms.items()} for n in series.sections
    }


def test_the_object_runs_on_and_nothing_else_changed(window, answer, main_window_dialogs):
    series = window.series
    before = tforms(series)
    points = [list(series.loadSection(n).contours["d1"][0].points) for n in ON]
    answer(ok)
    window.alignobject_act.trigger()

    assert series.alignment == "d1" and series.getAttr("d1", "alignment") == "d1"
    assert series.getAttr("other", "alignment") != "d1"
    real = np.array([course(n) for n in ON])
    off = middles(series, "d1") - real
    # the bends are as they were, on the sections that stayed exactly so
    assert np.ptp(off, axis=0) == pytest.approx((0, 0), abs=0.06)
    assert [before[n]["default"] for n in range(12, 22)] == [tforms(series)[n]["d1"] for n in range(12, 22)]
    after = tforms(series)
    for n in series.sections:
        assert {a: t for a, t in after[n].items() if a != "d1"} == before[n]
        assert after[n]["d1"][:2] + after[n]["d1"][3:5] == [2, 0, 0, 2]
    assert points == [list(series.loadSection(n).contours["d1"][0].points) for n in ON]
    # a section without the object goes with the run beside it
    for n, beside in ((0, 3), (29, 27)):
        moved = [np.subtract(after[i]["d1"], after[i]["default"]) for i in (n, beside)]
        assert moved[0] == pytest.approx(moved[1]) and np.abs(moved[0]).max() > 0.3


def test_the_arrow_keys_then_move_the_section(window, answer, main_window_dialogs):
    answer(ok)
    window.alignobject_act.trigger()
    field, view = window.field, window.side_view
    assert not field.section.selected_traces and field.section.n == 15
    assert (view.left.currentData(), view.right.currentData()) == ("d1", "default")
    assert view.windowTitle() == "Side view: d1"
    field.section.align_locked = False
    names = set(window.series.alignmentNames())
    x = field.section.tform.getList()[2]
    window.translate("left", "small")
    # in the new alignment at once: it has nothing to preserve
    assert window.series.alignment == "d1"
    assert set(window.series.alignmentNames()) == names
    assert field.section.tform.getList()[2] < x


def test_the_side_view_compares_with_the_one_it_was_copied_from(window, answer, main_window_dialogs):
    window.series.addAlignment("older", "default")
    pick(window)  # the pass read the section in the field again

    def from_older(dialog):
        dialog.source_box.setCurrentText("older")
        return ok(dialog)

    answer(from_older)
    window.alignobject_act.trigger()
    view = window.side_view
    assert (view.left.currentData(), view.right.currentData()) == ("d1", "older")


def test_undo_takes_the_alignment_away_and_redo_brings_it_back(window, answer, main_window_dialogs):
    series = window.series
    own = series.getAttr("d1", "alignment")
    answer(ok)
    window.alignobject_act.trigger()
    made = {n: t["d1"] for n, t in tforms(series).items()}
    window.undo()
    assert series.alignment == "default" and "d1" not in series.alignmentNames()
    assert series.getAttr("d1", "alignment") == own
    window.undo(redo=True)
    assert series.alignment == "d1" and series.getAttr("d1", "alignment") == "d1"
    assert made == {n: t["d1"] for n, t in tforms(series).items()}


def test_the_dialog_lists_the_steps_and_the_runs_between_them(window, answer, main_window_dialogs):
    seen = {}

    def look(dialog):
        items = [dialog.step_list.item(i) for i in range(dialog.step_list.count())]
        seen["steps"] = [item.text() for item in items]
        seen["runs"] = [dialog.stay_box.itemText(i) for i in range(dialog.stay_box.count())]
        seen["stays"] = dialog.stay_box.currentText()
        items[0].setCheckState(Qt.Unchecked)
        seen["kept"] = [dialog.stay_box.itemText(i) for i in range(dialog.stay_box.count())]
        seen["then"] = dialog.stay_box.currentText()
        dialog.least_box.setValue(0.45)
        seen["fewer"] = dialog.step_list.count()
        dialog.least_box.setValue(2)
        seen["none"] = dialog.step_list.count(), dialog.stay_box.currentText(), dialog.note.text()
        return 0

    answer(look)
    window.alignobject_act.trigger()
    assert [text.split(" at ")[1] for text in seen["steps"]] == ["section 12", "section 22"]
    assert [float(text.split()[0]) for text in seen["steps"]] == pytest.approx([0.5, 0.41], abs=0.06)
    assert seen["runs"] == ["Sections 3 to 11", "Sections 12 to 21", "Sections 22 to 27"]
    assert seen["stays"] == "Sections 12 to 21"
    assert seen["kept"] == ["Sections 3 to 21", "Sections 22 to 27"]
    assert seen["then"] == "Sections 3 to 21"
    assert seen["fewer"] == 1
    assert seen["none"][:2] == (0, "Sections 3 to 27") and "copy" in seen["none"][2]


def test_another_run_stays_and_a_real_bend_is_kept(window, answer, main_window_dialogs):
    def choose(dialog):
        dialog.name_box.setText(" fit ")
        dialog.step_list.item(1).setCheckState(Qt.Unchecked)
        dialog.stay_box.setCurrentIndex(0)
        dialog.stay_box.activated.emit(0)
        return ok(dialog)

    answer(choose)
    window.alignobject_act.trigger()
    after = tforms(window.series)
    moved = np.array([np.subtract(after[n]["fit"], after[n]["default"])[[2, 5]] for n in range(SECTIONS)])
    assert not moved[:12].any()
    assert moved[12:] == pytest.approx(np.full((18, 2), (-0.5, 0.0)), abs=0.06)


def test_evening_out_single_sections(window, answer, main_window_dialogs):
    series = window.series
    rng = np.random.default_rng(1)
    for n in ON:
        if n == 15:
            continue  # the field holds this one
        section = series.loadSection(n)
        a, b, c, d, e, f = section.tforms["default"].getList()
        dx, dy = rng.normal(0, 0.03, 2)
        section.tforms["default"] = Transform([a, b, c + dx, d, e, f + dy])
        section.save()

    def even(dialog):
        dialog.even_box.setChecked(True)
        return ok(dialog)

    answer(even)
    window.alignobject_act.trigger()
    real = np.array([course(n) for n in ON])

    def rough(alignment):
        return np.median(np.hypot(*np.diff(middles(series, alignment) - real, axis=0).T))
    assert rough("d1") < rough("default") / 2


def test_the_name_starts_free_and_a_taken_one_is_refused(window, answer, main_window_dialogs, monkeypatch):
    from PyReconstruct.modules.gui.dialog import align_object
    told, names = [], []
    monkeypatch.setattr(align_object, "notify", told.append)
    answer(ok)
    window.alignobject_act.trigger()

    def refused(dialog):
        names.append(dialog.name())
        for name in ("d1", " "):
            dialog.name_box.setText(name)
            assert ok(dialog) == 0
        return 0

    pick(window)
    answer(refused)
    window.alignobject_act.trigger()
    assert names == ["d1 (2)"] and len(told) == 2
    assert window.series.alignmentNames() == {"default", "no-alignment", "d1"}


@pytest.mark.parametrize("names", [(), ("d1", "other")])
def test_it_asks_for_one_object(window, main_window_dialogs, names):
    if names:
        pick(window, *names)
    else:
        window.field.section.selected_traces = []
    window.alignobject_act.trigger()
    assert "Select a trace" in str(main_window_dialogs.notices)
    assert window.series.alignmentNames() == {"default", "no-alignment"}


def test_cancel_changes_nothing(window, answer, main_window_dialogs):
    before = tforms(window.series)
    undos = window.field.series_states.canUndo()
    answer(lambda dialog: 0)
    window.alignobject_act.trigger()
    assert tforms(window.series) == before
    assert window.field.series_states.canUndo() == undos
    assert window.field.section.selected_traces and window.side_view is None


def test_an_alignment_some_section_lacks_is_not_offered(window, answer, main_window_dialogs):
    section = window.series.loadSection(5)
    for n in range(SECTIONS):
        section = window.series.loadSection(n)
        if n != 5 and n != 15:
            section.tforms["part"] = section.tforms["default"].copy()
            section.save()
    offered = []
    answer(lambda dialog: offered.extend(
        dialog.source_box.itemText(i) for i in range(dialog.source_box.count())) or 0)
    window.alignobject_act.trigger()
    assert offered == ["default", "no-alignment"]
