"""Alignments ▸ Align around object: a new alignment in which whole runs of
sections move until the object runs on. It is planned in the side view
(gui/popup/align_panel.py)."""

import builtins
import errno
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest

from test_side_view import settle

from PyReconstruct.modules.backend.func import atomic_io
from PyReconstruct.modules.datatypes import Section, Series, Trace, Transform
from PyReconstruct.modules.datatypes.section import ChangedAfterFailedImport
from PyReconstruct.modules.gui.main import MainWindow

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
    """Answers the panel that the command opens: a function that changes what
    is planned, and makes it or not."""
    answers, command = [], MainWindow.alignAroundObject

    def asking(window, *args, **how):
        command(window, *args, **how)
        plan = window.side_view and window.side_view.align
        if plan is not None and answers:
            answers.pop(0)(plan)

    monkeypatch.setattr(MainWindow, "alignAroundObject", asking)
    return answers.append


@pytest.fixture
def meanwhile(monkeypatch):
    """Has another program act after the plan was checked against the files,
    and before the first of them is written."""
    from PyReconstruct.modules.datatypes import moved_alignment
    add = moved_alignment.addMovedAlignment
    acts = []

    def adding(*args, **how):
        if acts:
            acts.pop(0)()
        return add(*args, **how)

    monkeypatch.setattr(moved_alignment, "addMovedAlignment", adding)
    return acts.append


@pytest.fixture
def window(answer, main_window):
    main_window.changeSection(15)
    pick(main_window)
    yield main_window
    if main_window.side_view is not None:
        main_window.side_view.cancel()


def pick(window, *names):
    section = window.field.section
    section.selected_traces = [section.contours[name][0] for name in names or ("d1",)]


def ok(plan):
    """Click Make alignment once the preview is read. It has to be on then. An
    error comes out here."""
    settle(plan.window().side_view)
    assert plan.make_button.isEnabled()
    plan.window().makeAlignment()


def jumps(plan):
    """(the sections, the size, the words, checked) of each jump in the list."""
    items = [plan.jump_list.topLevelItem(i) for i in range(plan.jump_list.topLevelItemCount())]
    return [(*(item.text(c) for c in range(3)), item.checkState(0) == Qt.Checked) for item in items]


def check(plan, i, on):
    plan.jump_list.topLevelItem(i).setCheckState(0, Qt.Checked if on else Qt.Unchecked)


def groups(plan):
    return [plan.stay_box.itemText(i) for i in range(plan.stay_box.count())]


def keep(plan, i):
    plan.stay_box.setCurrentIndex(i)
    plan.stay_box.activated.emit(i)


def copyOf(plan, name):
    """Choose the alignment to copy."""
    box = plan.window().side_view.left
    box.setCurrentIndex(box.findData(name))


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
    assert (view.left.currentData(), view.right.currentData()) == ("default", "d1")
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
def test_it_goes_on_every_section_or_on_none(window, answer, meanwhile, main_window_dialogs, monkeypatch, wrong):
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

    def choose(plan):
        before.update({n: fp.read_bytes() for n, fp in files.items()})
        copyOf(plan, "base")
        if WRONG[wrong] and wrong != "named late":
            meanwhile(edit)
        meanwhile(wrote.clear)
        ok(plan)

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
        assert "Another program changed files of this series." in str(main_window_dialogs.notices)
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
        plan = window.side_view.align
        assert plan.source() == "base"  # what was chosen is still there
        if wrong == "named late":
            settle(window.side_view)
            assert plan.name_note.text() == 'An alignment named "d1" is in the series.'
            assert not plan.make_button.isEnabled()
            assert series.alignment == "default"
        if wrong.startswith("named"):
            plan.name_box.setText("d1 (2)")
        ok(plan)
        if window.side_view.align is plan:
            # the section is another one now, so the plan has to be looked at
            assert window.side_view.message.startswith("The series changed. Check the preview")
            assert series.alignment == "default"
            ok(plan)
        assert series.alignment.startswith("d1")
        assert not series.sectionsWithoutAlignment(series.alignment)


def keptCopies(series) -> dict:
    """Folder name: {section number: what its file was before the command}."""
    return {
        folder.name: {int(fp.name): fp.read_bytes() for fp in folder.iterdir()}
        for folder in Path(series.getwdir()).parent.glob(".import-copies-*")
    }


def lockOnce(monkeypatch, meanwhile):
    """The next replace of a file finds it locked, and meanwhile() runs before
    it is tried again."""
    replace = os.replace

    def locked(source, target):
        monkeypatch.setattr(os, "replace", replace)
        raise PermissionError(errno.EACCES, "busy")

    def waiting(src, dst, **how):
        monkeypatch.setattr(atomic_io, "replace_with_retry", again)
        return again(src, dst, _sleep=lambda delay: meanwhile(), **how)

    again = atomic_io.replace_with_retry
    monkeypatch.setattr(atomic_io, "replace_with_retry", waiting)
    monkeypatch.setattr(os, "replace", locked)


@pytest.mark.parametrize("when", ["before the copy", "copied", "written", "tried again"])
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
    changes = []

    def change():
        changes.append(8)
        files[8].write_bytes(outside)

    def copying(source, target):
        # the copy to put back, not the one for undo
        this = str(source) == str(files[8]) and ".import-copies-" in str(target)
        if when == "before the copy" and this:
            change()
        copy(source, target)
        if when == "copied" and this:
            change()

    def writing(section, data):
        if when == "written" and section.n == 8 and "d1" in section.tforms:
            change()
        elif when == "tried again" and section.n == 8 and "d1" in section.tforms:
            lockOnce(monkeypatch, change)
        write(section, data)

    monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", copying)
    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    window.alignAroundObject()
    assert changes == [8]
    assert "Another program changed files of this series." in str(main_window_dialogs.notices)
    kept = keptCopies(series)
    # a copy of the file of that program is of no use
    assert list(kept.values()) == ([] if when == "before the copy" else [{8: before[8]}])
    assert all(folder in str(main_window_dialogs.notices) for folder in kept)
    assert ("Some section files may still have it." in str(main_window_dialogs.notices)) == bool(kept)
    assert {n: fp.read_bytes() for n, fp in files.items()} == {**before, 8: outside}
    assert window.series.alignment == "default"
    assert not list(Path(series.getwdir()).glob("*.tmp"))
    # the next save of a section is an ordinary one
    monkeypatch.undo()
    section = series.loadSection(8)
    section.align_locked = not section.align_locked
    section.save()
    assert files[8].read_bytes() != outside


def drawn(window, monkeypatch) -> list:
    """Draw a trace in the field, and give what it says if it refuses."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace
    told = []
    monkeypatch.setattr(field_widget_2_trace, "notify", told.append)
    trace = window.field.tracing_trace
    made = window.field.newTrace([(10, 10), (40, 10), (40, 40)], trace, closed=True)
    assert bool(made) == (not told)
    return told


def deny(monkeypatch, file, times=99):
    """The next tries to read a file find it locked."""
    opening, left = builtins.open, [times]

    def opened(path, mode="r", *args, **how):
        if str(path) == str(file) and mode == "rb" and left[0]:
            left[0] -= 1
            raise PermissionError(errno.EACCES, "busy")
        return opening(path, mode, *args, **how)

    monkeypatch.setattr(builtins, "open", opened)
    monkeypatch.setattr(atomic_io.time, "sleep", lambda delay: None)


def editAndReopen(window, n, path):
    """Edit a section if the field shows it, save, and give the section as the
    series has it when it is opened again."""
    field, series = window.field, window.series
    if field.section.n == n:
        later = field.section.contours["other"][0].copy()
        later.name = "later"
        field.section.addTrace(later, log_event=False)
        field.saveState()
    window.saveAllData()
    series.saveJser(str(path))
    with Series.openJser(str(path)) as reopened:
        return reopened.loadSection(n)


@pytest.mark.parametrize("n", [5, 15])  # the field shows section 15
@pytest.mark.parametrize("when", ["copied", "synced", "tried again", "not readable", "changed twice"])
def test_a_file_changed_while_it_is_put_back_is_not_replaced(
    window, answer, main_window_dialogs, monkeypatch, tmp_path, when, n,
):
    from PyReconstruct.modules.datatypes import trace_import_rollback
    series = window.series
    file = Path(series.getwdir()) / series.sections[n]
    before = file.read_bytes()
    data = json.loads(before)
    was = data["contours"]["d1"][0][0][0]
    data["contours"]["d1"][0][0][0] += 0.125
    outside = json.dumps(data).encode()
    write, copy, sync = Section._writeFile, trace_import_rollback._atomicCopy, os.fsync
    changes, tries = [], []

    def change(put=outside):
        changes.append(n)
        # a new file in its place, as a sync program puts it
        new = file.with_suffix(".sync")
        new.write_bytes(put)
        new.replace(file)

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            if when == "not readable":
                change()
                deny(monkeypatch, file)
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    def syncing(number):
        monkeypatch.setattr(os, "fsync", sync)
        change()
        sync(number)

    def putting(source, target, *how):
        if str(target) == str(file):
            tries.append(when)
            if when == "copied":
                change()
            elif when == "synced":
                monkeypatch.setattr(os, "fsync", syncing)
            elif when == "tried again":
                lockOnce(monkeypatch, change)
            elif when == "changed twice":
                # first with what it had, so that it is still to be put back
                change(file.read_bytes() if len(tries) == 1 else outside)
        return copy(source, target, *how)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(trace_import_rollback, "_atomicCopy", putting)
    answer(ok)
    with pytest.raises(OSError) as error:
        window.alignAroundObject()
    monkeypatch.undo()
    assert len(changes) == (2 if when == "changed twice" else 1)
    assert file.read_bytes() == outside
    notes = "\n".join(error.value.__notes__)
    # what the section was is kept, and the message says where
    (folder, copies), = keptCopies(series).items()
    assert copies == {n: before}
    assert f"ection {n} " in error.value.report_summary and folder in error.value.report_summary
    if when in ("not readable", "changed twice"):
        # it cannot tell whose file it is
        assert f"Putting back section {n} failed" in notes
        if n == 15:
            # the copy in the field is older than that file: an edit on it is
            # refused, not saved over it
            with pytest.raises(ChangedAfterFailedImport, match="tried to undo a new alignment") as refusal:
                editAndReopen(window, n, tmp_path / "refused.jser")
            assert "import" not in str(refusal.value)
            assert file.read_bytes() == outside
        return
    assert f"Another program changed section {n} during the realignment" in notes
    assert "stays as another program left it" in error.value.report_summary
    assert "why the realignment stopped" in error.value.report_summary
    # and the change is still there after an edit and a save
    section = editAndReopen(window, n, tmp_path / "after.jser")
    assert section.contours["d1"][0].points[0][0] == pytest.approx(was + 0.125)
    assert ("later" in section.contours) == (n == 15)
    assert "d1" not in section.tforms


@pytest.mark.parametrize("fault", ["size", "read"])
def test_a_copy_that_does_not_read_leaves_the_file_of_another_program(
    window, answer, main_window_dialogs, monkeypatch, tmp_path, fault,
):
    """The next save does not put the alignment over that file."""
    series = window.series
    file = Path(series.getwdir()) / series.sections[15]
    data = json.loads(file.read_bytes())
    data["contours"]["outside"] = data["contours"].pop("other")
    before, outside = file.read_bytes(), json.dumps(data).encode()
    write, opening, stat = Section._writeFile, builtins.open, os.fstat
    copies, faults = [], []

    def failing(*args):
        faults.append(fault)
        raise OSError(errno.EIO, "Input/output error")

    def opened(path, mode="r", *args, **how):
        f = opening(path, mode, *args, **how)
        if mode == "rb" and ".import-copies-" in str(path) and Path(path).name == "15":
            copies.append(f)
            if fault == "read":
                f.read = failing
        return f

    def size(number):
        if fault == "size" and any(not f.closed and f.fileno() == number for f in copies):
            failing()
        return stat(number)

    def writing(section, data):
        write(section, data)
        if "d1" in section.tforms and section.n == 23:
            # as many bytes as the copy has, so that it is read
            file.write_bytes(outside if fault == "size" else before.replace(b'"other"', b'"extra"'))

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(builtins, "open", opened)
    monkeypatch.setattr(os, "fstat", size)
    answer(ok)
    window.alignAroundObject()
    monkeypatch.undo()
    assert faults == [fault]
    (folder, kept), = keptCopies(series).items()
    assert kept == {15: before} and folder in main_window_dialogs.notices[-1]
    # saved with no edit in between
    window.saveAllData()
    series.saveJser(str(tmp_path / "after.jser"))
    with Series.openJser(str(tmp_path / "after.jser")) as reopened:
        section = reopened.loadSection(15)
    assert ("outside" if fault == "size" else "extra") in section.contours
    assert "other" not in section.contours and "d1" not in section.tforms


@pytest.mark.parametrize("undo_reads_it", [True, False])
def test_the_copy_is_named_when_the_changed_file_does_not_read(
    window, answer, main_window_dialogs, monkeypatch, undo_reads_it,
):
    series = window.series
    file = Path(series.getwdir()) / series.sections[15]
    outside = json.dumps(json.loads(file.read_bytes())).encode()
    write, load = Section._writeFile, series.loadSection

    def writing(section, data):
        if "d1" in section.tforms and section.n == 15:
            file.write_bytes(outside)
        write(section, data)

    def loading(n):
        # the undo reads it, and then the command
        if n == 15 and series.sectionPutBack(15)[0] and not (undo_reads_it and series.sectionPassRunning()):
            raise PermissionError(errno.EACCES, "busy")
        return load(n)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(series, "loadSection", loading)
    answer(ok)
    with pytest.raises(PermissionError) as error:
        window.alignAroundObject()
    (folder, copies), = keptCopies(series).items()
    assert sorted(copies) == [15]
    said = error.value.report_summary
    assert "Another program changed section 15, so PyReconstruct stopped the command" in said and folder in said
    notes = "".join(error.value.__notes__)
    assert error.value.report_each_time and folder in notes
    assert "back as they were" not in notes
    monkeypatch.undo()
    if undo_reads_it:
        assert drawn(window, monkeypatch) == []
    else:
        # the field still has the section from before the undo
        told, = drawn(window, monkeypatch)
        assert "after it tried to undo a new alignment" in told and "import" not in told


def test_a_section_changed_before_its_copy_is_not_called_back(window, answer, main_window_dialogs, monkeypatch):
    """The copy is then the file of the other program, so the two are equal."""
    from PyReconstruct.modules.datatypes import trace_import_rollback
    series = window.series
    file = Path(series.getwdir()) / series.sections[8]
    outside = json.dumps(json.loads(file.read_bytes())).encode()
    copy, load, write = trace_import_rollback.shutil.copyfile, series.loadSection, Section._writeFile

    def copying(source, target):
        if str(source) == str(file) and ".import-copies-" in str(target):
            file.write_bytes(outside)
        copy(source, target)

    def loading(n):
        if n == 8 and series.sectionPutBack(8)[0]:
            raise PermissionError(errno.EACCES, "busy")
        return load(n)

    def writing(section, data):
        if "d1" in section.tforms and section.n == 8:
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    monkeypatch.setattr(trace_import_rollback.shutil, "copyfile", copying)
    monkeypatch.setattr(series, "loadSection", loading)
    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    with pytest.raises(OSError) as error:
        window.alignAroundObject()
    notes = "\n".join(error.value.__notes__)
    assert file.read_bytes() == outside
    assert "Another program changed section 8" in notes and "could not read section 8 again" in notes
    assert "back as they were" not in notes


@pytest.mark.parametrize("late", [False, True])
def test_a_trace_not_in_the_file_of_another_program_is_kept_in_a_copy(
    window, answer, main_window_dialogs, monkeypatch, tmp_path, late,
):
    """That program changes sections 15 and 23. Only 23 stops the command."""
    from PyReconstruct.modules.datatypes import trace_import_rollback
    series, field = window.series, window.field
    files = {n: Path(series.getwdir()) / series.sections[n] for n in (15, 23)}
    outside = {}
    for n, file in files.items():
        data = json.loads(file.read_bytes())
        data["contours"]["d1"][0][0][0] += 0.125
        outside[n] = json.dumps(data).encode()
    mine = field.section.contours["other"][0].copy()
    mine.name = "mine"
    field.section.addTrace(mine, log_event=False)
    field.saveState()
    write, copy = Section._writeFile, trace_import_rollback._atomicCopy

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            files[23].write_bytes(outside[23])
            if not late:
                files[15].write_bytes(outside[15])
        write(section, data)

    def putting(source, target, *how):
        if late and str(target) == str(files[15]):
            files[15].write_bytes(outside[15])
        return copy(source, target, *how)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(trace_import_rollback, "_atomicCopy", putting)
    answer(ok)
    window.alignAroundObject()
    monkeypatch.undo()
    assert {n: file.read_bytes() for n, file in files.items()} == outside
    (folder, copies), = keptCopies(series).items()
    assert sorted(copies) == [15, 23] and "mine" in json.loads(copies[15])["contours"]
    notice = main_window_dialogs.notices[-1]
    assert "did not make the alignment. Some section files may still have it." in notice and folder in notice
    # the field shows the file of that program, and takes an edit
    section = editAndReopen(window, 15, tmp_path / "after.jser")
    assert "later" in section.contours and "mine" not in section.contours


def test_an_edit_that_the_field_refuses_names_the_alignment(window, answer, main_window_dialogs, monkeypatch):
    file = Path(window.series.getwdir()) / window.series.sections[15]
    write = Section._writeFile

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            deny(monkeypatch, file)
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    with pytest.raises(OSError):
        window.alignAroundObject()
    monkeypatch.undo()
    told, = drawn(window, monkeypatch)
    assert "after it tried to undo a new alignment" in told and "import" not in told


def test_a_save_that_leaves_out_an_untouched_section_claims_no_edit(
    window, answer, main_window_dialogs, monkeypatch,
):
    file = Path(window.series.getwdir()) / window.series.sections[15]
    before, held = file.read_bytes(), window.field.section
    replace = os.replace

    def locked(source, target):
        if str(target) == str(file):
            deny(monkeypatch, file)
            raise PermissionError(errno.EACCES, "busy")
        replace(source, target)

    monkeypatch.setattr(os, "replace", locked)
    answer(ok)
    with pytest.raises(PermissionError):
        window.alignAroundObject()
    window.series.modified = True
    with pytest.raises(ChangedAfterFailedImport) as refusal:
        window.saveAllData()
    said = str(refusal.value)
    assert window.field.section is held and file.read_text() == before.decode()
    assert "tried to undo a new alignment and could not confirm that this copy matches the file" in said
    assert "If you changed this section" in said
    # it cannot tell which is newer, or if either was changed or read since
    assert not any(claim in said for claim in ("was changed", "newer", "read", "before"))


def test_an_edit_after_an_undo_that_a_full_disk_stopped_is_saved(
    window, answer, main_window_dialogs, monkeypatch, tmp_path,
):
    """The file still has the new alignment, and nobody else changed it."""
    from PyReconstruct.modules.datatypes import trace_import_rollback
    file = Path(window.series.getwdir()) / window.series.sections[15]
    write, copy = Section._writeFile, trace_import_rollback._atomicCopy

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    def putting(source, target, *how):
        if str(target) == str(file):
            raise OSError(errno.ENOSPC, "No space left on device")
        return copy(source, target, *how)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(trace_import_rollback, "_atomicCopy", putting)
    answer(ok)
    with pytest.raises(OSError) as error:
        window.alignAroundObject()
    monkeypatch.undo()
    assert "section 15" in error.value.report_summary
    assert "later" in editAndReopen(window, 15, tmp_path / "after.jser").contours


@pytest.mark.parametrize("whose", ["ours", "another's", "missing"])
def test_a_file_that_is_locked_for_a_moment_is_still_told_apart(
    window, answer, main_window_dialogs, monkeypatch, whose,
):
    series = window.series
    file = Path(series.getwdir()) / series.sections[5]
    before = file.read_bytes()
    outside = json.dumps(json.loads(before)).encode()
    write = Section._writeFile

    def writing(section, data):
        if "d1" in section.tforms and section.n == 23:
            if whose == "another's":
                file.write_bytes(outside)
            if whose == "missing":
                file.unlink()
            else:
                deny(monkeypatch, file, times=2)
            raise OSError(errno.ENOSPC, "No space left on device")
        write(section, data)

    monkeypatch.setattr(Section, "_writeFile", writing)
    answer(ok)
    with pytest.raises(OSError) as error:
        window.alignAroundObject()
    monkeypatch.undo()
    assert file.read_bytes() == (outside if whose == "another's" else before)
    told = "Another program changed section 5" in str(getattr(error.value, "__notes__", ""))
    assert told == (whose == "another's")
    # only what that program replaced is worth a copy
    assert list(keptCopies(series).values()) == ([{5: before}] if whose == "another's" else [])


@pytest.mark.parametrize("reads_it", [True, False])
def test_it_claims_no_undo_when_another_program_saved_every_new_file(
    window, answer, main_window_dialogs, monkeypatch, reads_it,
):
    """The files are left as they are, so the new alignment is in all of them."""
    series = window.series
    files = [Path(series.getwdir()) / name for name in series.sections.values()]
    write, load, last = Section._writeFile, series.loadSection, max(series.sections)

    def writing(section, data):
        write(section, data)
        if "d1" in section.tforms and section.n == last:
            for file in files:
                file.write_bytes(file.read_bytes() + b"\n")

    def loading(n):
        if not reads_it and series.sectionPutBack(n)[0] and not series.sectionPassRunning():
            raise PermissionError(errno.EACCES, "busy")
        return load(n)

    monkeypatch.setattr(Section, "_writeFile", writing)
    monkeypatch.setattr(series, "loadSection", loading)
    answer(ok)
    if reads_it:
        window.alignAroundObject()
        said = main_window_dialogs.notices[-1]
        assert "did not make the alignment. Some section files may still have it." in said
    else:
        with pytest.raises(PermissionError) as error:
            window.alignAroundObject()
        said = error.value.report_summary
        assert f"changed section {min(series.sections)}, so PyReconstruct stopped the command" in said
    assert all("d1" in json.loads(file.read_bytes())["tforms"] for file in files)
    assert "no alignment" not in said and "undid" not in said
    assert series.getAttr("d1", "alignment") != "d1"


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
    assert "Some section files may still have it." in str(main_window_dialogs.notices)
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
        assert "Another program changed files of this series." in str(main_window_dialogs.notices)
    assert {n: fp.read_bytes() for n, fp in files.items()} == {**before, 5: outside}
    assert not [n for n, data in series.data["sections"].items() if "d1" in data["tforms"]]
    assert (series.alignment, series.getAttr("d1", "alignment")) == ("default", own)
    assert len(series.log_set.all_logs) == log and not window.field.series_states.undos
    # a file that is as it was leaves nothing to keep
    said = str(error.value.report_summary if how == "then a full disk" else main_window_dialogs.notices)
    kept = keptCopies(series)
    assert list(kept.values()) == ([] if how == "older" else [{5: before[5]}])
    assert all(folder in said for folder in kept)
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

    def look(plan):
        seen.extend((sections, words, on) for sections, _, words, on in jumps(plan))
        ok(plan)

    answer(look)
    window.alignobject_act.trigger()
    assert seen == [
        ("Sections 7 → 12", "may be a bend: no traces between", False), ("Sections 21 → 22", "up–down", True),
    ]
    after = tforms(series)
    assert all(after[n]["d1"] == after[n]["default"] for n in range(22))
    assert after[22]["d1"] != after[22]["default"]


@pytest.fixture
def larger_font(qapp):
    font = qapp.font()
    larger = QFont(font)
    larger.setPointSizeF(font.pointSizeF() * 1.5)
    qapp.setFont(larger)
    yield
    qapp.setFont(font)


def test_the_reason_a_step_starts_clear_is_all_visible(larger_font, window, answer, main_window_dialogs):
    """The object has a second outline from its second jump on."""
    series = window.series
    for n in range(22, 30):
        section = series.loadSection(n)
        if "d1" in section.contours:
            other = section.contours["d1"][0].copy()
            other.points = [(x + 3, y) for x, y in other.points]
            section.addTrace(other, log_event=False)
            section.save()
    window.resize(1100, 700)
    window.alignobject_act.trigger()
    QTest.qWait(50)
    shown = window.side_view.align.jump_list
    assert jumps(window.side_view.align)[1][2:] == ("may be a bend: the outline changes", False)
    assert shown.sizeHintForColumn(2) <= shown.columnWidth(2)
    assert shown.columnViewportPosition(2) + shown.sizeHintForColumn(2) <= shown.viewport().width()


def test_a_choice_stays_when_the_smallest_step_changes(window, answer, main_window_dialogs):
    window.series.addAlignment("older", "default")
    pick(window)
    seen = []

    def checked(plan):
        return [on for *_, on in jumps(plan)]

    def look(plan):
        check(plan, 0, False)
        plan.least_box.stepUp()
        seen.append(checked(plan))
        plan.least_box.setValue(2)
        plan.least_box.setValue(0.2)
        seen.append(checked(plan))
        # the choice is for this alignment and this jump
        copyOf(plan, "older")
        seen.append(checked(plan))
        copyOf(plan, "default")
        check(plan, 0, True)
        plan.least_box.stepUp()
        seen.append(checked(plan))

    answer(look)
    window.alignobject_act.trigger()
    assert seen == [[False, True], [False, True], [True, True], [True, True]]


def test_a_file_that_was_only_touched_is_not_a_change(window, answer, meanwhile, main_window_dialogs):
    def touch():
        file = Path(window.series.getwdir()) / window.series.sections[10]
        file.write_bytes(file.read_bytes())

    meanwhile(touch)
    answer(ok)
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

    def from_older(plan):
        copyOf(plan, "older")
        ok(plan)

    answer(from_older)
    window.alignobject_act.trigger()
    view = window.side_view
    assert (view.left.currentData(), view.right.currentData()) == ("older", "d1")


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


def test_it_lists_the_jumps_and_the_groups_between_them(window, main_window_dialogs):
    window.alignobject_act.trigger()
    plan = window.side_view.align
    found = jumps(plan)
    assert [(sections, words, on) for sections, _, words, on in found] == [
        ("Sections 11 → 12", "left–right", True), ("Sections 21 → 22", "up–down", True),
    ]
    assert [float(size.split()[0]) for _, size, *_ in found] == pytest.approx([0.5, 0.41], abs=0.06)
    # a section without the object goes with the group beside it
    assert groups(plan) == ["Sections 0 to 11", "Sections 12 to 21", "Sections 22 to 29"]
    assert plan.stay_box.currentText() == "Sections 12 to 21"
    assert plan.what.text() == (
        '20 of 30 sections will move, images and traces together. "default" does not change.'
    )
    check(plan, 0, False)
    assert groups(plan) == ["Sections 0 to 21", "Sections 22 to 29"]
    assert plan.stay_box.currentText() == "Sections 0 to 21"
    assert plan.what.text().startswith("8 of 30 sections will move")
    check(plan, 1, False)
    assert plan.what.text() == "Nothing would move. Check a jump to remove it."
    assert not plan.make_button.isEnabled()
    plan.least_box.setValue(0.45)
    assert len(jumps(plan)) == 1
    plan.least_box.setValue(2)
    assert jumps(plan) == [] and groups(plan) == ["Sections 0 to 29"]
    assert plan.what.text().startswith('No jumps of 2.00 µm or more in "default".')
    assert not plan.make_button.isEnabled()


def test_another_run_stays_and_a_real_bend_is_kept(window, answer, main_window_dialogs):
    def choose(plan):
        plan.name_box.setText(" fit ")
        check(plan, 1, False)
        keep(plan, 0)
        ok(plan)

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

    def even(plan):
        plan.even_box.setChecked(True)
        ok(plan)

    answer(even)
    window.alignobject_act.trigger()
    real = np.array([course(n) for n in ON])

    def rough(alignment):
        return np.median(np.hypot(*np.diff(middles(series, alignment) - real, axis=0).T))
    assert rough("d1") < rough("default") / 2


def test_evening_out_keeps_a_step_that_is_cleared(window, answer, main_window_dialogs):
    notes = []

    def choose(plan):
        assert plan.stay_label.text() == "Keep in place"
        check(plan, 0, False)
        plan.even_box.setChecked(True)
        notes.append((plan.stay_label.text(), plan.moving() > 20))
        ok(plan)

    answer(choose)
    window.alignobject_act.trigger()
    assert notes == [("Keep in place on average", True)]
    after = middles(window.series, "d1", (11, 12))
    before = middles(window.series, "default", (11, 12))
    assert after[1] - after[0] == pytest.approx(before[1] - before[0], abs=0.03)


def test_the_name_starts_free_and_a_taken_one_is_refused(window, answer, main_window_dialogs):
    answer(ok)
    window.alignobject_act.trigger()
    pick(window)
    copied = len(window.series.alignmentNames())
    window.alignobject_act.trigger()
    plan = window.side_view.align
    copyOf(plan, "default")
    settle(window.side_view)
    assert plan.name() == "d1 (2)" and plan.name_note.isHidden() and plan.make_button.isEnabled()
    for name, words in (("d1", 'An alignment named "d1" is in the series.'), (" ", "Enter a name.")):
        plan.name_box.setText(name)
        assert plan.name_note.text() == words and plan.name_note.isVisible()
        assert not plan.make_button.isEnabled()
    plan.name_box.setText("d1 (3)")
    assert plan.name_note.isHidden() and plan.make_button.isEnabled()
    QTest.keyClick(plan.name_box, Qt.Key_Return)
    assert window.side_view.align is plan and len(window.series.alignmentNames()) == copied


@pytest.mark.parametrize("names", [(), ("d1", "other")])
def test_it_asks_for_one_object(window, main_window_dialogs, names):
    if names:
        pick(window, *names)
    else:
        window.field.section.selected_traces = []
    window.alignobject_act.trigger()
    assert "Select a trace" in str(main_window_dialogs.notices)
    assert window.series.alignmentNames() == {"default", "no-alignment"}


def test_cancel_changes_nothing(window, main_window_dialogs):
    before = tforms(window.series)
    undos = window.field.series_states.canUndo()
    selected = list(window.field.section.selected_traces)
    window.alignobject_act.trigger()
    check(window.side_view.align, 0, False)
    window.side_view.align.cancel_button.click()
    # with none selected, the arrow keys would move the section
    assert len(selected) == 1 and window.field.section.selected_traces == selected
    assert tforms(window.series) == before
    assert window.field.series_states.canUndo() == undos
    assert window.side_view.align is None and window.series.alignment == "default"


def test_an_alignment_some_section_lacks_is_not_offered(window, main_window_dialogs):
    for n in range(SECTIONS):
        section = window.series.loadSection(n)
        if n != 5 and n != 15:
            section.tforms["part"] = section.tforms["default"].copy()
            section.save()
    window.alignobject_act.trigger()
    box = window.side_view.left
    assert [box.itemData(i) for i in range(box.count())] == ["default", "no-alignment"]
