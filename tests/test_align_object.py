"""Alignments ▸ Align around object: a new alignment in which whole runs of
sections move until the object runs on (gui/dialog/align_object.py)."""

import errno
import json
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from PyReconstruct.modules.datatypes import Section, Series, Trace, Transform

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
    series = Series.new([str(tmp_path / f"s{i}.png") for i in range(SECTIONS)], "ALIGN", 0.01, 0.05)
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


def test_the_arrow_keys_never_move_a_trace_that_is_hidden(window, answer, main_window_dialogs, qapp):
    window.hideall_act.trigger()
    answer(ok)
    window.alignobject_act.trigger()
    section = window.field.section
    assert window.field.hide_trace_layer and not section.selected_traces
    assert window.side_view.name == "d1"
    section.align_locked = False
    x, points = section.tform.getList()[2], list(section.contours["d1"][0].points)
    qapp.processEvents()  # the window is active again
    QTest.keyClick(window.field, Qt.Key_Right)
    assert section.tform.getList()[2] > x
    assert list(section.contours["d1"][0].points) == points


# what goes wrong on section 10, and whether another program did it
WRONG = {"disk": False, "disk, once written": False, "named": True, "moved": True, "lost": True, "redrawn": True, "named late": True}


@pytest.mark.parametrize("wrong", WRONG)
def test_it_goes_on_every_section_or_on_none(window, answer, main_window_dialogs, monkeypatch, wrong):
    series, states = window.series, window.field.series_states
    series.addAlignment("base", "default")
    pick(window)
    files = {n: Path(series.getwdir()) / name for n, name in series.sections.items()}

    def edit():
        data = json.loads(files[10].read_bytes())
        if wrong.startswith("named"):
            data["tforms"]["d1"] = [1, 0, 7, 0, 1, 0]
        elif wrong == "moved":
            data["tforms"]["base"][2] += 4
        elif wrong == "lost":
            del data["tforms"]["base"]
        else:
            data["contours"]["d1"][0][0][0] += 0.1
        files[10].write_text(json.dumps(data))

    write = Section._writeFile

    def writing(section, data):
        wrote.append(section.n)
        if "d1" in section.tforms and section.n == 4 and wrong == "named late":
            edit()
        if "d1" in section.tforms and section.n == 10:
            if wrong == "disk, once written":
                write(section, data)
            raise OSError(errno.ENOSPC, "No space left on device")
        return write(section, data)

    def choose(dialog):
        before.update({n: fp.read_bytes() for n, fp in files.items()})
        dialog.source_box.setCurrentText("base")
        if WRONG[wrong] and wrong != "named late":
            edit()
        wrote.clear()
        return ok(dialog)

    before, wrote = {}, []
    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(choose)
    own, undos, log = series.getAttr("d1", "alignment"), len(states.undos), len(series.log_set.all_logs)
    if wrong.startswith("disk"):
        with pytest.raises(OSError) as error:
            window.alignAroundObject()
        assert error.value.errno == errno.ENOSPC
    else:
        window.alignAroundObject()
        assert "section 10" in str(main_window_dialogs.notices)
    if wrong != "named late" and not wrong.startswith("disk"):
        assert not wrote  # it is noticed before the first section is written
    assert [n for n, fp in files.items() if fp.read_bytes() != before[n]] == ([10] if WRONG[wrong] else [])
    named = [n for n, data in series.data["sections"].items() if "d1" in data["tforms"]]
    assert named == ([10] if wrong.startswith("named") else [])
    assert (series.alignment, series.getAttr("d1", "alignment")) == ("default", own)
    assert len(states.undos) == undos and len(series.log_set.all_logs) == log
    assert not list(Path(series.getwdir()).parent.glob(".import-copies-*"))

    # and then it works
    monkeypatch.setattr(Section, "_writeFile", write)
    if wrong != "lost":
        pick(window)
        answer(ok)
        window.alignAroundObject()
        assert series.alignment.startswith("d1")
        assert not series.sectionsWithoutAlignment(series.alignment)


@pytest.mark.parametrize("when", ["copied", "written"])
def test_a_file_changed_while_its_section_is_written_is_not_replaced(
    window, answer, main_window_dialogs, monkeypatch, when,
):
    """Between the check of the file, its copy and the new file."""
    from PyReconstruct.modules.datatypes import trace_import_rollback
    series = window.series
    files = {n: Path(series.getwdir()) / name for n, name in series.sections.items()}
    before = {n: fp.read_bytes() for n, fp in files.items()}
    data = json.loads(before[8])
    data["contours"]["d1"][0][0][0] += 0.1
    outside = json.dumps(data).encode()
    copy, write = trace_import_rollback.shutil.copyfile, Section._writeFile

    def copying(source, target):
        copy(source, target)
        if when == "copied" and str(source) == str(files[8]):
            files[8].write_bytes(outside)

    def writing(section, data):
        if when == "written" and section.n == 8 and "d1" in section.tforms:
            files[8].write_bytes(outside)
        write(section, data)

    monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", copying)
    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    window.alignAroundObject()
    assert "section 8" in str(main_window_dialogs.notices)
    assert {n: fp.read_bytes() for n, fp in files.items()} == {**before, 8: outside}
    assert window.series.alignment == "default"
    assert not list(Path(series.getwdir()).glob("*.tmp"))
    # the next save of a section is an ordinary one
    monkeypatch.undo()
    section = series.loadSection(8)
    section.align_locked = not section.align_locked
    section.save()
    assert files[8].read_bytes() != outside


def test_a_file_changed_while_it_is_put_back_is_not_replaced(
    window, answer, main_window_dialogs, monkeypatch,
):
    from PyReconstruct.modules.datatypes import trace_import_rollback
    series = window.series
    file = Path(series.getwdir()) / series.sections[5]
    before = file.read_bytes()
    outside = json.dumps(json.loads(before)).encode()
    write, copy = Section._writeFile, trace_import_rollback._atomicCopy

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    def putting(source, target, replaces=None):
        if str(target) == str(file):
            file.write_bytes(outside)
        return copy(source, target, replaces)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(trace_import_rollback, "_atomicCopy", putting)
    answer(ok)
    with pytest.raises(OSError) as error:
        window.alignAroundObject()
    assert file.read_bytes() == outside
    assert "another program changed the file" in str(error.value.__notes__)
    # what the section was is kept, and the message says where
    kept, = Path(series.getwdir()).parent.glob(".import-copies-*")
    assert [fp.read_bytes() for fp in kept.iterdir()] == [before]
    assert kept.name in error.value.report_summary


def test_it_tells_of_an_alignment_left_in_the_file_of_another_program(
    window, answer, main_window_dialogs, monkeypatch,
):
    """That program changed the section after it got the new alignment."""
    series = window.series
    file = Path(series.getwdir()) / series.sections[5]
    write = Section._writeFile

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            row = json.loads(file.read_bytes())
            row["contours"]["d1"][0][0][0] += 0.1
            file.write_text(json.dumps(row))
        write(section, data)

    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    window.alignAroundObject()
    assert 'has an alignment named "d1"' in str(main_window_dialogs.notices)
    assert [n for n, found in tforms(series).items() if "d1" in found] == [5]


@pytest.mark.parametrize("how", ["edited", "older", "same edit time", "then a full disk"])
def test_a_file_replaced_after_it_was_written_is_left_alone(
    window, answer, main_window_dialogs, monkeypatch, how,
):
    """A sync program can put a file back behind the pass."""
    series = window.series
    files = {n: Path(series.getwdir()) / name for n, name in series.sections.items()}
    before = {n: fp.read_bytes() for n, fp in files.items()}
    outside = before[5]
    if how != "older":
        data = json.loads(before[5])
        data["contours"]["d1"][0][0][0] += 0.1
        outside = json.dumps(data).encode()
    write = Section._writeFile

    def writing(section, data):
        full = how == "then a full disk"
        if "d1" in section.tforms and section.n == (5 if how == "same edit time" else 23):
            if section.n == 5:
                write(section, data)
            files[5].write_bytes(outside)
            if full:
                raise OSError(errno.ENOSPC, "No space left on device")
            if section.n == 5:
                return
        write(section, data)

    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    own, log = series.getAttr("d1", "alignment"), len(series.log_set.all_logs)
    if how == "then a full disk":
        with pytest.raises(OSError) as error:
            window.alignAroundObject()
        assert "section 5" in str(error.value.__notes__)
    else:
        window.alignAroundObject()
        assert "section 5" in str(main_window_dialogs.notices)
    assert {n: fp.read_bytes() for n, fp in files.items()} == {**before, 5: outside}
    assert not [n for n, data in series.data["sections"].items() if "d1" in data["tforms"]]
    assert (series.alignment, series.getAttr("d1", "alignment")) == ("default", own)
    assert len(series.log_set.all_logs) == log and not window.field.series_states.undos
    assert not list(Path(series.getwdir()).parent.glob(".import-copies-*"))
    # what the series has of the section is what the file has
    left = series.loadSection(5)
    middle = left.tforms["default"].map(*left.contours["d1"][0].getCentroid())
    assert series.data["objects"]["d1"].traces[5][0].centroid == pytest.approx(middle, abs=1e-3)


def test_a_copy_read_before_its_file_was_replaced_is_not_saved_over_it(
    window, answer, main_window_dialogs, monkeypatch,
):
    series = window.series
    file = Path(series.getwdir()) / series.sections[5]
    outside = json.dumps(json.loads(file.read_bytes())).encode()
    write, update = Section._writeFile, series.data.updateSection
    held = []

    def writing(section, data):
        if section.n == 23 and not held:
            held.append(series.loadSection(5))
            file.write_bytes(outside)
        write(section, data)

    def measuring(section, *args, **kwargs):
        if held and section.n == 5:
            raise ValueError("not measured")
        return update(section, *args, **kwargs)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(series.data, "updateSection", measuring)
    answer(ok)
    window.alignAroundObject()
    assert "d1" in held[0].tforms
    held[0].save()
    assert file.read_bytes() == outside
    # and the series does not take what it had of the section for the file's
    assert 5 in series.data.uncertainSections()


def test_a_section_that_does_not_move_keeps_the_time_of_its_transform(window, answer, main_window_dialogs):
    series = window.series
    section = series.loadSection(14)
    section.stampTransformChange("default", "2020-01-01T00:00Z")
    section.save()

    def stamps():
        return {
            n: found["d1"] for n in series.sections
            if "d1" in (found := series.loadSection(n).tform_changed or {})
        }

    answer(ok)
    window.alignobject_act.trigger()
    made = stamps()
    # 12 to 21 stay, and only 14 had a time
    assert made.keys() == {*range(12), 14, *range(22, SECTIONS)}
    assert made[14] == "2020-01-01T00:00Z" and made[3] > "2026"
    window.undo()
    assert not stamps()
    window.undo(redo=True)
    assert stamps() == made


def test_a_step_that_can_be_a_bend_starts_clear(window, answer, main_window_dialogs):
    """The object is not traced on the four sections before its first jump."""
    series = window.series
    for n in range(8, 12):
        section = series.loadSection(n)
        section.removeTrace(section.contours["d1"][0], log_event=False)
        section.save()
    seen = []

    def look(dialog):
        items = [dialog.step_list.item(i) for i in range(dialog.step_list.count())]
        seen.extend((item.text().split(" at ")[1], item.checkState() == Qt.Checked) for item in items)
        return ok(dialog)

    answer(look)
    window.alignobject_act.trigger()
    assert seen == [("section 12 (after a gap)", False), ("section 22", True)]
    after = tforms(series)
    assert all(after[n]["d1"] == after[n]["default"] for n in range(22))
    assert after[22]["d1"] != after[22]["default"]


def test_the_reason_a_step_starts_clear_is_all_visible(window, answer, main_window_dialogs):
    """The object has a second outline from its second jump on."""
    series = window.series
    for n in range(22, 30):
        section = series.loadSection(n)
        if "d1" in section.contours:
            other = section.contours["d1"][0].copy()
            other.points = [(x + 3, y) for x, y in other.points]
            section.addTrace(other, log_event=False)
            section.save()
    seen = []

    def look(dialog):
        dialog.show()
        QApplication.processEvents()
        seen.append(dialog.step_list.item(1).text().split(" at ")[1])
        seen.append(dialog.step_list.horizontalScrollBar().maximum())
        return 0

    answer(look)
    window.alignobject_act.trigger()
    assert seen == ["section 22 (outline changes)", 0]


def test_a_choice_stays_when_the_smallest_step_changes(window, answer, main_window_dialogs):
    window.series.addAlignment("older", "default")
    pick(window)
    seen = []

    def checked(dialog):
        return [dialog.step_list.item(i).checkState() == Qt.Checked for i in range(dialog.step_list.count())]

    def look(dialog):
        dialog.step_list.item(0).setCheckState(Qt.Unchecked)
        dialog.least_box.stepUp()
        seen.append(checked(dialog))
        dialog.least_box.setValue(2)
        dialog.least_box.setValue(0.2)
        seen.append(checked(dialog))
        # the choice is for this alignment and this step
        dialog.source_box.setCurrentText("older")
        seen.append(checked(dialog))
        dialog.source_box.setCurrentText("default")
        dialog.step_list.item(0).setCheckState(Qt.Checked)
        dialog.least_box.stepUp()
        seen.append(checked(dialog))
        return 0

    answer(look)
    window.alignobject_act.trigger()
    assert seen == [[False, True], [False, True], [True, True], [True, True]]


def test_a_file_that_was_only_touched_is_not_a_change(window, answer, main_window_dialogs):
    def touch(dialog):
        file = Path(window.series.getwdir()) / window.series.sections[10]
        file.write_bytes(file.read_bytes())
        return ok(dialog)

    answer(touch)
    window.alignAroundObject()
    assert window.series.alignment == "d1"


def test_a_name_that_only_a_file_has_is_taken(window, answer, main_window_dialogs):
    file = Path(window.series.getwdir()) / window.series.sections[10]
    data = json.loads(file.read_bytes())
    data["tforms"]["d1"] = [1, 0, 7, 0, 1, 0]
    file.write_text(json.dumps(data))
    answer(ok)
    window.alignAroundObject()
    assert window.series.alignment == "d1 (2)"
    assert tforms(window.series)[10]["d1"] == [1, 0, 7, 0, 1, 0]


def test_a_file_without_the_object_is_told(window, main_window_dialogs):
    file = Path(window.series.getwdir()) / window.series.sections[15]
    data = json.loads(file.read_bytes())
    del data["contours"]["d1"]
    file.write_text(json.dumps(data))
    window.alignAroundObject()
    assert "section 15 has no trace of d1" in str(main_window_dialogs.notices)


def test_the_welcome_series_is_refused(window, main_window_dialogs):
    window.openWelcomeSeries()
    window.field.newTrace([(40, 30), (70, 60), (50, 70)], Trace("d1", (255, 0, 0)))
    pick(window)
    window.alignobject_act.trigger()
    assert "series first" in str(main_window_dialogs.notices)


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


def test_evening_out_keeps_a_step_that_is_cleared(window, answer, main_window_dialogs):
    notes = []

    def choose(dialog):
        dialog.step_list.item(0).setCheckState(Qt.Unchecked)
        dialog.even_box.setChecked(True)
        notes.append(dialog.note.text())
        return ok(dialog)

    answer(choose)
    window.alignobject_act.trigger()
    assert notes == [
        "1 run of sections will move. "
        "Every section can move a little, also in the run that stays in place."
    ]
    after = middles(window.series, "d1", (11, 12))
    before = middles(window.series, "default", (11, 12))
    assert after[1] - after[0] == pytest.approx(before[1] - before[0], abs=0.03)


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
