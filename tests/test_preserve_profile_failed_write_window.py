"""Preserve Profile in the window when a section write raises part way.

A brightness or contrast change on a profile not yet preserved first copies it
(Yes) or backs it up (No) on every section. When one section write raised,
the sections written before it kept the new profile and an undo step, but
the window did not show it: the title had no star, Undo stayed disabled and
Cmd+Z did nothing until the user paged or saved, and the slider stayed where
the user dropped it while its number and the image kept the old value.

A write that fails before any section is written leaves Undo, Redo and the
modified state as they were.

The faults are made in-process: the real replace runs and then an error is
raised ("after"), or the error is raised in place of the replace ("before").
Before each change the window pages away and back, as a user arrives at a
section, and nothing after the error pages, saves or refreshes the actions
before Undo is pressed.
"""
import errno
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from PyReconstruct.modules.backend.func import atomic_io

pytestmark = [
    pytest.mark.gui,
    pytest.mark.filterwarnings("ignore:Function.*setActiveWindow.*:DeprecationWarning"),
]

PROFILES = "brightness_contrast_profiles"
TONE = "tone"
BACKUP = "original (backup)"
COPY = "kept"
NAMES = {"no": BACKUP, "yes": COPY}


@pytest.fixture
def toned(series_jser):
    """Every section gets a second profile, its values set by the section."""
    data = json.loads(series_jser.read_text())
    for key, row in data.items():
        if key.endswith(".ser"):
            continue
        n = int(key.rsplit(".", 1)[1])
        row[PROFILES] = {
            "default": [row.pop("brightness"), row.pop("contrast")],
            TONE: [n % 25, -12],
        }
    series_jser.write_text(json.dumps(data))
    return series_jser


@pytest.fixture
def raised(main_window):
    """Exceptions the window's actions raise, kept here.

    A slider or shortcut hands its exception to the window's excepthook, which
    opens the error window. Recorded instead, so the test does not wait on it.
    """
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda exctype, value, tb: errors.append(value)
    yield errors
    sys.excepthook = hook


@pytest.fixture
def answer(main_window_dialogs, monkeypatch):
    """Answer Preserve Profile: "yes" copies under COPY, "no" backs up."""
    def set_answer(choice):
        main_window_dialogs.message_box_response = (
            QMessageBox.Yes if choice == "yes" else QMessageBox.No
        )
        monkeypatch.setattr(
            QInputDialog, "getText", staticmethod(lambda *a, **k: (COPY, True)),
        )
    return set_answer


@contextmanager
def _fault(path, when, error):
    """Raise error at the first replace of the file at path, after or before it."""
    real = atomic_io.replace_with_retry
    hits = []

    def replace(src, dst, *args, **kwargs):
        if not hits and os.path.abspath(dst) == os.path.abspath(path):
            hits.append(dst)
            if when == "after":
                real(src, dst, *args, **kwargs)
            raise error
        return real(src, dst, *args, **kwargs)

    atomic_io.replace_with_retry = replace
    try:
        yield hits
    finally:
        atomic_io.replace_with_retry = real


def _files(series):
    """Each working section file's profiles, in order."""
    folder = Path(series.getwdir())
    return {
        n: list(json.loads((folder / series.sections[n]).read_bytes())[PROFILES].items())
        for n in sorted(series.sections)
    }


def _cache(series):
    return {
        n: list(series.data["sections"][n]["bc_profiles"].items())
        for n in sorted(series.sections)
    }


def _added(start, name, source, sections):
    """start with name copied from source on these sections."""
    return {
        n: [*items, (name, dict(items)[source])] if n in sections else items
        for n, items in start.items()
    }


def _position(value):
    return round((abs(value) / 100) ** (1 / 2) * 100) * (-1 if value < 0 else 1)


def _shown(main_window):
    """The numbers and slider handles of brightness, then contrast."""
    return [(b.text(), s.value()) for b, s in main_window.mouse_palette.bc_widgets]


def _actual(main_window):
    section = main_window.field.section
    return [(str(v), _position(v)) for v in (section.brightness, section.contrast)]


def _activate(main_window, qapp):
    """Make the window the active one, as it is again once a modal closes.

    The progress window of a pass, and in the app the error window, take
    activation. Offscreen it does not come back by itself. Nothing here
    touches the actions or what they show.
    """
    main_window.show()
    main_window.activateWindow()
    QApplication.setActiveWindow(main_window)
    main_window.field.setFocus()
    for _ in range(100):
        if QApplication.activeWindow() is main_window:
            break
        QTest.qWait(10)
    assert QApplication.activeWindow() is main_window
    qapp.processEvents()


def _arrive(main_window, qapp, snum):
    """Page away and back, as a user reaches the section, with the window active."""
    other = min(n for n in main_window.series.sections if n != snum)
    main_window.changeSection(other)
    main_window.changeSection(snum)
    _activate(main_window, qapp)


def _press(main_window, qapp, action):
    """Press the action's shortcut in the active window."""
    _activate(main_window, qapp)
    QTest.keySequence(main_window, QKeySequence(action.shortcut()))
    qapp.processEvents()


def _change(main_window, qapp, route):
    """Change brightness or contrast the way a user does."""
    palette = main_window.mouse_palette
    if route == "brightness slider":
        _, slider = palette.bc_widgets[0]
        slider.setValue(slider.value() + 50)
    elif route == "contrast slider":
        _, slider = palette.bc_widgets[1]
        slider.setValue(slider.value() + 50)
    else:
        _press(main_window, qapp, main_window.incbr_act)
    qapp.processEvents()


def _saved(series):
    rows = json.loads(Path(series.jser_fp).read_text())["sections"]
    return {n: list((rows[n][PROFILES] or {}).items()) for n in sorted(series.sections)}


def _reopen(main_window):
    main_window.saveToJser(notify=False)
    main_window.openSeries(jser_fp=main_window.series.jser_fp, query_prev=False)
    return main_window.field, main_window.series


@pytest.mark.parametrize("route", ["brightness slider", "contrast slider", "key"])
@pytest.mark.parametrize("where", ["first", "later", "held"])
@pytest.mark.parametrize("choice", ["no", "yes"])
def test_a_partial_copy_or_backup_is_marked_and_undone_at_once(
    toned, main_window, answer, raised, qapp, choice, where, route,
):
    field, series = main_window.field, main_window.series
    numbers = sorted(series.sections)
    held = series.current_section
    hit = {"first": numbers[0], "later": 60, "held": held}[where]
    name = NAMES[choice]
    answer(choice)

    _arrive(main_window, qapp, held)
    start = _files(series)
    assert _cache(series) == start
    assert not series.modified and not main_window.windowTitle().endswith("*")
    assert not main_window.undo_act.isEnabled()
    shown = _shown(main_window)
    assert shown == _actual(main_window)

    error = OSError(errno.EIO, "Input/output error")
    with _fault(series.loadSection(hit).filepath, "after", error) as hits:
        _change(main_window, qapp, route)
    assert hits and raised == [error]

    written = [n for n in numbers if n <= hit]
    partial = _added(start, name, "default", written)
    assert _files(series) == partial
    assert _cache(series) == partial
    assert (name in field.section.bc_profiles) == (held in written)
    assert series.bc_profile == "default"

    # at once: no paging, saving or refresh before these
    assert series.modified and main_window.windowTitle() == f"{series.name}*"
    assert main_window.undo_act.isEnabled()
    assert not main_window.redo_act.isEnabled()
    assert _shown(main_window) == _actual(main_window) == shown

    _press(main_window, qapp, main_window.undo_act)
    assert _files(series) == start
    assert _cache(series) == start
    assert main_window.redo_act.isEnabled()
    _press(main_window, qapp, main_window.redo_act)
    assert _files(series) == partial
    _press(main_window, qapp, main_window.undo_act)
    assert _files(series) == _cache(series) == start
    assert _shown(main_window) == _actual(main_window) == shown

    # a retry finishes the change on every section
    _change(main_window, qapp, route)
    assert raised == [error]
    done, cache = _files(series), _cache(series)
    # the held section's live values reach its file at the next save
    assert {n: p for n, p in cache.items() if n != held} == {
        n: p for n, p in done.items() if n != held
    }
    assert [k for k, _ in cache[held]] == [k for k, _ in done[held]]
    assert all(dict(done[n])[name] == dict(start[n])["default"] for n in numbers)
    assert _shown(main_window) == _actual(main_window) != shown

    changed = (field.section.brightness, field.section.contrast)
    field, series = _reopen(main_window)
    assert not series.modified and not main_window.windowTitle().endswith("*")
    assert field.series_states.undos == []
    reopened = _files(series)
    assert reopened == _saved(series)
    assert {n: p for n, p in reopened.items() if n != held} == {
        n: p for n, p in done.items() if n != held
    }
    assert [k for k, _ in reopened[held]] == [k for k, _ in done[held]]
    assert dict(reopened[held])[series.bc_profile] == list(changed)
    assert (field.section.brightness, field.section.contrast) == changed
    assert _shown(main_window) == _actual(main_window) != shown


@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "dirty"])
@pytest.mark.parametrize("choice", ["no", "yes"])
def test_a_failure_before_any_write_keeps_undo_redo_and_the_title(
    toned, main_window, answer, raised, qapp, choice, dirty,
):
    field, series = main_window.field, main_window.series
    held = series.current_section
    answer(choice)

    # an earlier edit, undone: a Redo to keep
    traces = len(field.section.tracesAsList())
    field.section.selected_traces = [field.section.tracesAsList()[0]]
    field.deleteTraces()
    main_window.undo()
    if not dirty:
        main_window.saveToJser(notify=False)
    _arrive(main_window, qapp, held)
    assert len(field.section.tracesAsList()) == traces
    assert series.modified is dirty
    title = main_window.windowTitle()
    assert title.endswith("*") is dirty
    states = field.series_states
    before = (list(states.undos), list(states.redos), list(states[held].undo_states),
              list(states[held].redo_states))
    actions = (main_window.undo_act.isEnabled(), main_window.redo_act.isEnabled())
    assert actions[1]
    start = _files(series)
    shown = _shown(main_window)

    error = OSError(errno.EIO, "Input/output error")
    with _fault(series.loadSection(min(series.sections)).filepath, "before", error) as hits:
        _change(main_window, qapp, "brightness slider")
    assert hits and raised == [error]

    assert _files(series) == _cache(series) == start
    assert series.modified is dirty and main_window.windowTitle() == title
    assert (list(states.undos), list(states.redos), list(states[held].undo_states),
            list(states[held].redo_states)) == before
    assert (main_window.undo_act.isEnabled(), main_window.redo_act.isEnabled()) == actions
    assert _shown(main_window) == _actual(main_window) == shown

    # the earlier edit's Redo still applies
    _press(main_window, qapp, main_window.redo_act)
    assert len(field.section.tracesAsList()) == traces - 1
    _press(main_window, qapp, main_window.undo_act)
    assert len(field.section.tracesAsList()) == traces

    # and a retry works
    _change(main_window, qapp, "brightness slider")
    assert raised == [error]
    name = NAMES[choice]
    assert all(name in dict(p) for p in _files(series).values())
    assert series.modified


def test_a_later_failure_after_an_earlier_one(
    toned, main_window, answer, raised, qapp,
):
    """Two partial backups, each its own step, each marked and undone at once."""
    field, series = main_window.field, main_window.series
    numbers = sorted(series.sections)
    held = series.current_section
    answer("no")
    _arrive(main_window, qapp, held)
    start = _files(series)

    first = OSError(errno.EIO, "first")
    with _fault(series.loadSection(30).filepath, "after", first):
        _change(main_window, qapp, "brightness slider")
    once = _added(start, BACKUP, "default", [n for n in numbers if n <= 30])
    assert _files(series) == once

    _arrive(main_window, qapp, held)
    assert main_window.windowTitle().endswith("*")
    second = OSError(errno.EIO, "second")
    with _fault(series.loadSection(90).filepath, "after", second):
        _change(main_window, qapp, "brightness slider")
    assert raised == [first, second]
    again = "original (backup 2)"
    twice = _added(once, again, "default", [n for n in numbers if n <= 90])
    assert _files(series) == _cache(series) == twice
    assert main_window.undo_act.isEnabled()
    assert _shown(main_window) == _actual(main_window)

    _press(main_window, qapp, main_window.undo_act)
    assert _files(series) == once
    _press(main_window, qapp, main_window.undo_act)
    assert _files(series) == start
    _press(main_window, qapp, main_window.redo_act)
    _press(main_window, qapp, main_window.redo_act)
    assert _files(series) == twice

    field, series = _reopen(main_window)
    assert _files(series) == _saved(series) == twice


@pytest.mark.parametrize("error", ["oserror", "interrupt"])
def test_the_held_section_keeps_its_backup_through_a_save(
    toned, main_window, answer, raised, qapp, error,
):
    """A held section written before the error is saved with the backup."""
    field, series = main_window.field, main_window.series
    held = series.current_section
    answer("no")
    _arrive(main_window, qapp, held)
    start = _files(series)
    error = OSError(errno.EIO, "Input/output error") if error == "oserror" else KeyboardInterrupt()
    with _fault(series.loadSection(held).filepath, "after", error):
        _change(main_window, qapp, "brightness slider")
    assert raised == [error]
    written = [n for n in sorted(series.sections) if n <= held]
    partial = _added(start, BACKUP, "default", written)
    assert main_window.windowTitle().endswith("*")

    main_window.saveToJser(notify=False)
    assert not main_window.windowTitle().endswith("*")
    assert _files(series) == _saved(series) == partial
    field, series = _reopen(main_window)
    assert _files(series) == partial
    assert BACKUP in field.section.bc_profiles
    assert field.series_states.undos == []


def test_a_series_opened_during_the_error_window_asks_to_save_the_partial_backup(
    toned, main_window, main_window_dialogs, answer, raised, qapp, tmp_path,
):
    """The error window is modal; a series opened from the Finder then is a replacement."""
    series = main_window.series
    held = series.current_section
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    other.write_bytes(Path(series.jser_fp).read_bytes())
    answer("no")
    _arrive(main_window, qapp, held)

    def opened(exctype, value, tb):
        raised.append(value)
        main_window.openSeries(jser_fp=str(other), query_prev=True)

    sys.excepthook = opened
    prompts = main_window_dialogs.save_prompts
    error = OSError(errno.EIO, "Input/output error")
    with _fault(series.loadSection(60).filepath, "after", error):
        _change(main_window, qapp, "brightness slider")
    assert raised == [error]
    assert main_window_dialogs.save_prompts == prompts + 1
    assert main_window.series is not series
    assert main_window.series.jser_fp == str(other)
    assert not main_window.series.modified
    assert not main_window.windowTitle().endswith("*")
    assert main_window.field.series_states.undos == []
    opened_files = _files(main_window.series)
    _press(main_window, qapp, main_window.undo_act)
    assert _files(main_window.series) == opened_files
    assert _shown(main_window) == _actual(main_window)


def test_a_series_opened_during_the_question_writes_nothing(
    toned, main_window, main_window_dialogs, raised, qapp, tmp_path, monkeypatch,
):
    """Replaced while Preserve Profile asks: nothing is written or marked on either."""
    series = main_window.series
    held = series.current_section
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    other.write_bytes(Path(series.jser_fp).read_bytes())
    _arrive(main_window, qapp, held)
    start = _files(series)

    def question(*args, **kwargs):
        main_window.openSeries(jser_fp=str(other), query_prev=False)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    _change(main_window, qapp, "brightness slider")
    assert raised == []
    assert main_window.series is not series
    assert not main_window.series.modified
    assert not main_window.windowTitle().endswith("*")
    assert main_window.field.series_states.undos == []
    assert _shown(main_window) == _actual(main_window)
    assert all(BACKUP not in dict(p) for p in _files(main_window.series).values())
    assert _files(main_window.series) == start


def test_a_series_opened_during_the_write_is_skipped(
    toned, main_window, answer, raised, qapp, tmp_path,
):
    """An open that arrives at a write (the progress window lets it in) waits.

    The series stays the one the backup began on, and the partial backup on
    it is marked and undone at once.
    """
    series = main_window.series
    held = series.current_section
    other = tmp_path / "other" / "other.jser"
    other.parent.mkdir()
    other.write_bytes(Path(series.jser_fp).read_bytes())
    answer("no")
    _arrive(main_window, qapp, held)
    start = _files(series)

    real = atomic_io.replace_with_retry
    target = os.path.abspath(series.loadSection(60).filepath)
    error = OSError(errno.EIO, "Input/output error")

    def replace(src, dst, *args, **kwargs):
        real(src, dst, *args, **kwargs)
        if os.path.abspath(dst) == target:
            main_window.openSeries(jser_fp=str(other), query_prev=True)
            raise error

    atomic_io.replace_with_retry = replace
    try:
        _change(main_window, qapp, "brightness slider")
    finally:
        atomic_io.replace_with_retry = real
    assert raised == [error]
    assert main_window.series is series and not series.closed
    assert main_window.windowTitle() == f"{series.name}*"
    assert main_window.undo_act.isEnabled()
    _press(main_window, qapp, main_window.undo_act)
    assert _files(series) == _cache(series) == start
