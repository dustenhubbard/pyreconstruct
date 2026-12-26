"""Alignments, brightness/contrast, image names, imports and group visibility
while a section is held.

A trace import that fails part-way puts the section files back; a section the
window could not read again stays as a held copy that refuses every change
(test_trace_import_rollback_gui.py). These commands of the main window read
every section, or read the field's two copies again when they finish, so on a
held copy they stopped at that read: some with an undo step left behind, or a
series half changed. Each is refused with the held-copy notice before it
saves, asks or changes anything, as in test_held_copy_series_commands.py. Two
ask first: the profiles dialog, where picking a profile works on a held copy
and only an edit is refused, and Edit all image sources, whose name the
section list asks for. Two are not refused. Showing or hiding a group reads no
section file, so it works. Importing from another series is how a failed
import is tried again, and reads the held section itself.

Driven from the real menu actions, under both store settings.
"""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from PyReconstruct.modules.constants import fast_dumps
from PyReconstruct.modules.datatypes import Transform
from tests import test_held_copy_series_commands as commands
from tests import test_trace_import_rollback_gui as rollback
from tests.test_held_copy_object_commands import OTHER, _undo_stacks, _with_other
from tests.test_held_copy_series_commands import (
    HELD_AS,
    _asked,
    _everything,
    _hold,
    _files,
    _spy_saves,
)
from tests.test_trace_import_rollback_gui import (
    IMPORTED,
    _draw,
    _held,
    _notice,
    _other_series,
    _read_again,
    _saved,
    _tool,
)

# the same fixtures: the window, both store settings, and the notices
window, store = rollback.window, rollback.store
held_notices, notices = rollback.held_notices, commands.notices

pytestmark = pytest.mark.gui

FILES = Path(__file__).resolve().parents[1] / "dev" / "assets" / "checker" / "files"
GROUP = "held_group"
GROUPED = "held_grouped"  # its object on the first section; OTHER on the second
LABELS = "labels_x"


@pytest.fixture
def series_jser(tmp_path):
    """shapes1 in place of the class series, with its images beside it."""
    destination = tmp_path / "shapes1.jser"
    shutil.copy(FILES / "shapes1.jser", destination)
    for image in FILES.glob("shapes_*.tif"):
        shutil.copy(image, tmp_path / image.name)
    return destination


def _prepared(window):
    """Every section unlocked, as Edit all image sources needs, an object in
    GROUP on each of the first two sections, and the section list open."""
    series = window.series
    for snum in series.sections:
        section = series.loadSection(snum)
        section.align_locked = False
        section.save()
    window.field.reload()
    _with_other(window)
    _draw(window, GROUPED, offset=0.6)
    series.object_groups.add(group=GROUP, obj=GROUPED)
    series.object_groups.add(group=GROUP, obj=OTHER)
    series.groups_visibility[GROUP] = True
    window.createMenuBar()
    window.saveAllData()
    window.field.openList("section")


def _series_data(window):
    """The series data and the settings kept with it."""
    series = window.series
    return (
        fast_dumps(series.getDict()), series.alignment, series.bc_profile,
        dict(series.groups_visibility), sorted(series.alignments),
        json.dumps(series.data["sections"], sort_keys=True,
                   default=lambda t: t.getList()),
    )


# What each command is given. Each returns the action the user picks, with
# every dialog on the way answered OK.


def _answer(monkeypatch, dialogs, name, answer):
    """The main window's dialog of this name, answered OK."""
    from PyReconstruct.modules.gui.main import main_window as mw

    class Dialog:
        def __init__(self, *args, **kwargs):
            dialogs.dialogs.append(name)

        def exec(self):
            return answer, True

    monkeypatch.setattr(mw, name, Dialog)


def _pick(monkeypatch, dialogs, path):
    from PyReconstruct.modules.gui.main import main_window as mw

    def get(*args, **kwargs):
        dialogs.dialogs.append("file")
        return str(path)

    monkeypatch.setattr(mw.FileDialog, "get", staticmethod(get))


def _edit_alignments(window, monkeypatch, dialogs, tmp_path):
    names = {name: name for name in window.series.alignments}
    current = window.series.alignment
    _answer(monkeypatch, dialogs, "AlignmentDialog",
            (None, {**names, "held_alignment": current}))
    return window.changealignment_act


def _bc_profiles(window, monkeypatch, dialogs, tmp_path):
    names = {name: name for name in window.series.bc_profiles}
    _answer(monkeypatch, dialogs, "BCProfilesDialog",
            (None, {**names, "held_profile": window.series.bc_profile}))
    return window.bcprofiles_act


def _section_list(window):
    return window.field.table_manager.tables["section"][-1]


def _optimize(window, monkeypatch, dialogs, tmp_path, snums=None):
    table = _section_list(window)
    monkeypatch.setattr(
        table, "getSelected", lambda *a, **k: snums or sorted(window.series.sections))
    return table.optimizebc_act


def _image_names(window, monkeypatch, dialogs, tmp_path):
    from PyReconstruct.modules.gui.table import section

    monkeypatch.setattr(section.QInputDialog, "getText",
                        staticmethod(lambda *a, **k: ("held_#.tif", True)))
    return _section_list(window).modifyallsrc_act


def _jser_alignments(window, monkeypatch, dialogs, tmp_path):
    _pick(monkeypatch, dialogs, tmp_path / "other.jser")
    _answer(monkeypatch, dialogs, "ImportAlignmentsDialog",
            [(window.series.alignment, "held_alignment")])
    return window.import_jser_alignments_act


def _txt_alignments(window, monkeypatch, dialogs, tmp_path):
    path = tmp_path / "held_transforms.txt"
    path.write_text("".join(
        f"{snum} 1 0 0 0 1 0\n" for snum in sorted(window.series.sections)))
    _pick(monkeypatch, dialogs, path)
    return window.importtransforms_act


def _swift_alignments(window, monkeypatch, dialogs, tmp_path):
    level = {"swim_settings": {"img_size": [100, 100]},
             "alt_cafm": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}
    path = tmp_path / "held_swift.json"
    path.write_text(json.dumps({
        "level_data": {"s1": {}},
        "stack": [{"levels": {"s1": level}} for _ in window.series.sections]}))
    _pick(monkeypatch, dialogs, path)
    dialogs.responses = [(["1", [("Includes cal grid", False)]], True)]
    return window.import_swift_transforms_act


class _InlinePool:
    """ThreadPoolProgBar, run in this thread."""

    def __init__(self):
        self.jobs = []

    def createWorker(self, fn, *args, **kwargs):
        self.jobs.append((fn, args))

    def startAll(self, *args, **kwargs):
        for fn, args in self.jobs:
            fn(*args)
        return True


def _labels(window, monkeypatch, tmp_path):
    """A zarr with one label, 7, on the first two sections."""
    import zarr

    from PyReconstruct.modules.backend.autoseg import conversions

    monkeypatch.setattr(conversions, "ThreadPoolProgBar", _InlinePool)
    snums = sorted(window.series.sections)[:2]
    fp = tmp_path / "labels.zarr"
    zg = zarr.open(str(fp), "w")
    raw = zg.create_dataset("raw", shape=(2, 100, 100), dtype=np.uint8)
    raw.attrs.update({
        "voxel_size": [50, 4, 4], "offset": [0, 0, 0],
        "true_mag": 0.004, "window": [0, 0, 0.4, 0.4], "sections": snums,
        "alignment": {str(n): Transform.identity().getList() for n in snums},
    })
    labels = zg.create_dataset(LABELS, shape=(2, 100, 100), dtype=np.uint64)
    labels[:, 20:40, 20:40] = 7
    labels.attrs.update({"voxel_size": [50, 4, 4], "offset": [0, 0, 0]})
    return str(fp)


def _overlay(window, monkeypatch, tmp_path):
    window.series.zarr_overlay_fp = _labels(window, monkeypatch, tmp_path)
    window.series.zarr_overlay_group = LABELS
    window.field.createZarrLayer()
    assert window.field.zarr_layer.is_labels


def _selected_labels(window, monkeypatch, dialogs, tmp_path):
    _overlay(window, monkeypatch, tmp_path)
    window.field.zarr_layer.selected_ids = [7]
    return window.importlabels_act


def _all_labels(window, monkeypatch, dialogs, tmp_path):
    """The overlay's Import Contours button."""
    window.setZarrLayer(_labels(window, monkeypatch, tmp_path))
    window.setLayerGroup(LABELS)
    assert window.field.zarr_layer.is_labels
    window.zarr_palette.bttn.trigger = window.zarr_palette.bttn.click
    return window.zarr_palette.bttn


def _zarr_labels(window, monkeypatch, dialogs, tmp_path):
    _pick(monkeypatch, dialogs, _labels(window, monkeypatch, tmp_path))
    dialogs.responses = [([[LABELS]], True)]
    return window.importfromzarrlabels_act


COMMANDS = {
    "Edit alignments": _edit_alignments,
    "Brightness/contrast profiles": _bc_profiles,
    "Optimize": _optimize,
    "Edit all image sources": _image_names,
    "Import alignments from a series": _jser_alignments,
    "Import alignments from .txt": _txt_alignments,
    "Import alignments from SWiFT": _swift_alignments,
    "Import labels": _selected_labels,
    "Import Contours": _all_labels,
    "Import zarr labels": _zarr_labels,
}


def _hold_for(window, monkeypatch, tmp_path, held_as):
    _other_series(window, tmp_path)
    return _hold(window, monkeypatch, tmp_path, held_as, _prepared)


@HELD_AS
@pytest.mark.parametrize("command", list(COMMANDS))
def test_the_command_is_refused_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        command, held_as):
    """The command says why once, before it saves or asks anything, and
    changes nothing. Saved and opened on its own, the series is as before."""
    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, held_as)
    action = COMMANDS[command](window, monkeypatch, main_window_dialogs, tmp_path)
    # an edit not yet written, which a save would write
    window.seriesModified(True)
    before, asked = _everything(window), _asked(main_window_dialogs)
    if command == "Brightness/contrast profiles":
        asked[1].append("BCProfilesDialog")
    data = _series_data(window)
    saves = _spy_saves(window, monkeypatch)

    action.trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert _asked(main_window_dialogs) == asked
    assert saves == []
    assert _everything(window) == before
    assert _series_data(window) == data
    assert _saved(window, tmp_path, "refused") == held


def _worked(window, command):
    """Whether the command did its work on the section shown."""
    section, series = window.field.section, window.series
    if command == "Edit alignments":
        return "held_alignment" in series.alignments
    if command == "Brightness/contrast profiles":
        return "held_profile" in section.bc_profiles
    if command == "Optimize":
        return series.bc_profile == "uniform" and "uniform" in section.bc_profiles
    if command == "Edit all image sources":
        return section.src.startswith("held_")
    if command == "Import alignments from a series":
        return "held_alignment" in section.tforms
    if command.startswith("Import alignments"):
        return "held_" in series.alignment and series.alignment in section.tforms
    return "autoseg_7" in section.contours


@pytest.mark.parametrize("command", list(COMMANDS))
def test_once_the_section_reads_again_the_command_works(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        command):
    """The control: read again, the same action does its work on the
    section, with no held-copy notice."""
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, "shown")
    _read_again(window, unreadable)
    action = COMMANDS[command](window, monkeypatch, main_window_dialogs, tmp_path)
    assert not _worked(window, command)

    action.trigger()

    assert raised[1:] == []
    assert notices == []
    assert _worked(window, command)
    _saved(window, tmp_path, "done")
    assert raised[1:] == []


@pytest.mark.parametrize("command", list(COMMANDS))
def test_a_refused_command_leaves_an_open_scissors_cut(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path,
        command):
    """A cut open on the section shown, the held copy kept."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS

    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, "kept")
    action = COMMANDS[command](window, monkeypatch, main_window_dialogs, tmp_path)
    field = window.field
    pix = field.section_layer.traceToPix(field.section.contours[OTHER][0])
    _tool(window, SCISSORS, [pix[0]])
    points, stacks = list(field.current_trace), _undo_stacks(window)
    assert field.is_scissoring and field.is_line_tracing and points

    action.trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert field.is_scissoring and field.is_line_tracing
    assert field.current_trace == points
    assert _undo_stacks(window) == stacks
    field.cancelOpenScissorsCut()
    assert _saved(window, tmp_path, "cut") == held


@HELD_AS
def test_optimize_of_other_sections_is_refused_too(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, held_as):
    """The held section is not one of those chosen, but every section gets
    the profile."""
    first, _, *others = sorted(window.series.sections)
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, held_as)
    action = _optimize(window, monkeypatch, main_window_dialogs, tmp_path, others)
    before, asked = _everything(window), _asked(main_window_dialogs)

    action.trigger()

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert _asked(main_window_dialogs) == asked
    assert _everything(window) == before


@HELD_AS
def test_a_profile_is_still_picked_in_the_dialog_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, held_as):
    """Picking another profile reads no section file."""
    def prepare(window):
        _prepared(window)
        for snum in window.series.sections:
            section = window.series.loadSection(snum)
            section.bc_profiles["other"] = (7, 9)
            section.save()
        window.field.reload()

    _other_series(window, tmp_path)
    raised, unreadable, held = _hold(window, monkeypatch, tmp_path, held_as, prepare)
    names = {name: name for name in window.series.bc_profiles}
    assert window.series.bc_profile != "other"
    _answer(monkeypatch, main_window_dialogs, "BCProfilesDialog", ("other", names))
    files = _files(window)

    window.bcprofiles_act.trigger()

    assert raised[1:] == []
    assert notices == []
    assert window.series.bc_profile == "other"
    assert (window.field.section.brightness, window.field.section.contrast) == (7, 9)
    assert _files(window) == files


@HELD_AS
def test_a_zarrs_image_names_are_not_shown_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, held_as):
    """Refused before the dialog that shows the names."""
    from PyReconstruct.modules.gui.main import main_window as mw
    from tests.test_match_zarr_image_names import _zarr

    first = sorted(window.series.sections)[0]
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, held_as)
    window.series.src_dir = _zarr(tmp_path)
    built = []
    monkeypatch.setattr(mw.MatchImageNamesDialog, "exec",
                        lambda dialog: built.append(dialog) or 1)
    files = _files(window)

    assert window.offerZarrImageNames() is False

    assert raised[1:] == []
    assert notices == [_notice(first)]
    assert built == []
    assert _files(window) == files


# Showing and hiding a group


def _shown(window, name):
    """Whether the field draws the object's traces on the section shown.
    Nothing is redrawn here: _toggle and _paged checked the picture."""
    traces = window.field.section.contours[name]
    assert traces
    shown = {window.field.section_layer.trace_visibile_p(t) for t in traces}
    assert len(shown) == 1
    return shown.pop()


def _redrawn(window):
    """The field's picture, which another redraw must leave as it is."""
    field = window.field
    picture = field.field_pixmap.toImage()
    field.generateView()
    assert field.field_pixmap.toImage() == picture
    return picture


def _toggle(window):
    """The menu action alone changes the picture and the check mark."""
    field, action = window.field, getattr(window, f"{GROUP}_viz_act")
    before, marked = field.field_pixmap.toImage(), action.isChecked()
    action.trigger()
    assert action.isChecked() is not marked
    assert field.field_pixmap.toImage() != before
    _redrawn(window)


def _paged(window, snum):
    window.changeSection(snum)
    _redrawn(window)


def _marked(window):
    marked = getattr(window, f"{GROUP}_viz_act").isChecked()
    assert marked is window.series.groups_visibility[GROUP]
    window.checkActions()
    assert getattr(window, f"{GROUP}_viz_act").isChecked() is marked
    return marked


@HELD_AS
def test_a_group_is_hidden_and_shown_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, held_as):
    """Both the section shown and the one kept follow the menu, as does the
    section once it is read again. Only traces no longer drawn are
    deselected. No section file changes, and no undo step is recorded."""
    first, second = sorted(window.series.sections)[:2]
    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, held_as)
    field = window.field
    names = {first: GROUPED, second: OTHER}
    here, there = field.section.n, field.b_section.n
    assert {here, there} == {first, second}
    outside = IMPORTED if here == first else next(
        t.name for t in field.section.tracesAsList() if t.name != OTHER)
    field.section.selected_traces = [
        field.section.contours[names[here]][0], field.section.contours[outside][0]]
    files, stacks = _files(window), _undo_stacks(window)

    _toggle(window)

    assert raised[1:] == []
    assert notices == []
    assert _marked(window) is False
    assert not _shown(window, names[here]) and _shown(window, outside)
    assert [t.name for t in field.section.selected_traces] == [outside]
    _paged(window, there)
    assert not _shown(window, names[there])

    # shown again from the other section, and both follow
    _toggle(window)
    assert _marked(window) is True
    assert _shown(window, names[there])
    _paged(window, here)
    assert _shown(window, names[here])

    # hidden, and still hidden on the section read again
    _toggle(window)
    assert raised[1:] == [] and notices == []
    assert _files(window) == files and _undo_stacks(window) == stacks
    _read_again(window, unreadable)
    assert not _shown(window, GROUPED)
    _toggle(window)
    assert _shown(window, GROUPED)
    assert _saved(window, tmp_path, "toggled") == held


def test_hiding_a_group_backs_out_an_open_scissors_cut(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path):
    """The trace being cut is of the group: it goes back whole, hidden."""
    from PyReconstruct.modules.gui.main.field_widget_5_mouse import SCISSORS

    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, "kept")
    field = window.field
    pix = field.section_layer.traceToPix(field.section.contours[OTHER][0])
    _tool(window, SCISSORS, [pix[0]])
    assert field.is_scissoring and field.is_line_tracing

    # the trace being cut is off the picture already
    getattr(window, f"{GROUP}_viz_act").trigger()

    assert raised[1:] == []
    _redrawn(window)
    assert not field.is_scissoring and not field.is_line_tracing
    assert not _shown(window, OTHER)
    assert _marked(window) is False
    assert _saved(window, tmp_path, "cut") == held


# Importing from another series


@HELD_AS
def test_an_import_from_a_series_is_tried_again_on_a_held_copy(
        store, window, main_window_dialogs, notices, monkeypatch, tmp_path, held_as):
    """While the section still cannot be read, the import fails again and
    changes nothing. Once it can, the same import works from where the user
    is, with no visit to other sections, and the section is no longer held."""
    from PyReconstruct.modules.gui.main import main_window as mw

    raised, unreadable, held = _hold_for(window, monkeypatch, tmp_path, held_as)
    _pick(monkeypatch, main_window_dialogs, tmp_path / "other.jser")
    monkeypatch.setattr(mw.ImportSeriesDialog, "exec", lambda self: (
        {"traces": [None, [], [], 0.95, True, False, True, "self", ""]}, True))
    field = window.field
    files, stacks = _files(window), _undo_stacks(window)

    window.importfromseries_act.trigger()

    assert len(raised) == 2 and notices == []
    assert _files(window) == files and _undo_stacks(window) == stacks

    unreadable[0] = False
    window.importfromseries_act.trigger()

    assert len(raised) == 2 and notices == []
    assert "Import successful." in main_window_dialogs.notices
    assert not field.section.predatesPutBack()
    assert not field.b_section.predatesPutBack()
    assert all(IMPORTED in names for names in _held(window).values())
    _edit_alignments(window, monkeypatch, main_window_dialogs, tmp_path).trigger()
    assert notices == [] and "held_alignment" in window.series.alignments
