"""An object can be smoothed in 3D along a smoothed z-trace (fork #793).

Sections that are off by a little leave a jagged object in 3D. A z-trace
drawn through the object follows the jumps and a smoothed copy of it does not,
so the difference between the two on each section is the shift that takes the
jump out. Reconstruct did this when it built its VRML objects.

Pinned here:

1. The shift is Reconstruct's when each z-trace has one point on a section,
   and the mesh moves by exactly that, in every 3D mode and with an alignment
   that rotates and scales.
2. Only 3D geometry moves. The section files stay byte for byte the same, and
   the quantitative CSV and the object list's numbers do not change.
3. An object that is not smoothed gets the mesh it always got.
4. The setting follows a renamed z-trace, goes with a deleted one, survives a
   save, comes back with undo and stays out of an import.
5. The commands, the scene and the mesh files show what is smoothed.

The geometry is synthetic: a square column drawn on eight sections, each
section off by a known jump.
"""
import hashlib
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from PyReconstruct.modules.backend.volume import export_volumes
from PyReconstruct.modules.backend.volume.export_volumes import (
    export3DData,
    export3DObjects,
    get_3D_meshes,
)
from PyReconstruct.modules.backend.volume.generate_volumes import generateVolumes
from PyReconstruct.modules.calc import sectionShifts
from PyReconstruct.modules.datatypes import Series, Trace, Transform, Ztrace

pytestmark = pytest.mark.gui

OBJ = "column"
RAW = "column_zlen"
SMOOTHED = "column_zlen_smooth10"
JUMPS = [(0, 0), (.3, -.1), (-.2, .2), (.4, .1), (-.3, -.2), (.2, .3), (-.1, -.3), (.1, .1)]
CENTER = (5.0, 5.0)
SKEWED = Transform([1.1, 0.2, 3.0, -0.1, 0.9, -2.0])


def _column(series, alignment=None):
    """Draw the column and its raw and smoothed z-traces on eight sections."""
    snums = sorted(series.sections)[:len(JUMPS)]
    raw = []
    for snum, (jx, jy) in zip(snums, JUMPS):
        section = series.loadSection(snum)
        tform = section.tforms[alignment] if alignment else section.tform
        x, y = CENTER[0] + jx, CENTER[1] + jy
        corners = [(x - 1, y - 1), (x + 1, y - 1), (x + 1, y + 1), (x - 1, y + 1)]
        trace = Trace(OBJ, (255, 0, 0), True)
        trace.points = [tform.map(*p, inverted=True) for p in corners]
        section.addTrace(trace)
        section.save()
        raw.append((*tform.map(x, y, inverted=True), snum))
    series.ztraces[RAW] = Ztrace(RAW, (255, 255, 0), raw)
    series.smoothZtraces([RAW], 10, True)
    if alignment:
        series.setAttr(OBJ, "alignment", alignment)
        series.setAttr(RAW, "alignment", alignment, ztrace=True)
        series.setAttr(SMOOTHED, "alignment", alignment, ztrace=True)
    return snums


@pytest.fixture
def column(real_series):
    _column(real_series)
    return real_series


def _mesh(series, name=OBJ):
    meshes, _, failures = generateVolumes(series, [{"name": name}], [])
    assert not failures
    return meshes[0]


def _field(series, name, snum, alignment=None):
    """A z-trace's first point on a section, in the field."""
    section = series.data["sections"][snum]
    tform = section["tforms"][alignment or series.alignment]
    return next(tform.map(x, y) for x, y, s in series.ztraces[name].points if s == snum)


def _reconstruct(series, snum, source=RAW, target=SMOOTHED):
    """Reconstruct's rule: the first point on the section in each z-trace,
    smoothed minus raw, and no shift if either has none."""
    try:
        (x1, y1), (x2, y2) = _field(series, source, snum), _field(series, target, snum)
    except StopIteration:
        return 0.0, 0.0
    return x2 - x1, y2 - y1


def _files(series):
    """The digest of every section file of the open series."""
    folder = Path(series.hidden_dir)
    return {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in series.sections.values()
    }


# --- the shifts ---------------------------------------------------------------

def test_shift_is_smoothed_minus_raw():
    raw = [(1, 1, 0), (2, 5, 1)]
    smoothed = [(1.5, 0, 0), (2, 7, 1)]
    assert sectionShifts(raw, smoothed, [0, 1]) == {0: (.5, -1), 1: (0, 2)}


def test_the_order_of_the_points_does_not_matter():
    raw = [(2, 5, 1), (1, 1, 0)]
    smoothed = [(1.5, 0, 0), (2, 7, 1)]
    assert sectionShifts(raw, smoothed, [0, 1]) == {0: (.5, -1), 1: (0, 2)}


def test_several_points_on_a_section_are_averaged():
    raw = [(0, 0, 3), (2, 4, 3)]
    assert sectionShifts(raw, [(3, 3, 3)], [3]) == {3: (2, 1)}


def test_a_section_without_a_pair_takes_a_shift_between_its_neighbors():
    raw = [(0, 0, 2), (0, 0, 3), (0, 0, 6)]
    smoothed = [(1, 0, 2), (4, 2, 6)]
    shifts = sectionShifts(raw, smoothed, range(8))
    assert shifts[3] == pytest.approx((1.75, .5))
    assert shifts[4] == pytest.approx((2.5, 1))
    assert shifts[0] == shifts[2] == (1, 0)
    assert shifts[7] == shifts[6] == (4, 2)


def test_no_shared_section_gives_no_shifts():
    assert sectionShifts([(0, 0, 1)], [(0, 0, 2)], [1, 2]) == {}


# --- the mesh -----------------------------------------------------------------

@pytest.mark.parametrize("alignment", [None, "skewed"])
def test_every_section_moves_by_reconstructs_offset(real_series, alignment):
    """Contours mode writes each trace's own points, so the two meshes can be
    compared section by section."""
    if alignment:
        for snum in sorted(real_series.sections):
            section = real_series.loadSection(snum)
            section.tforms[alignment] = SKEWED.copy()
            section.save()
    snums = _column(real_series, alignment)
    real_series.setAttr(OBJ, "3D_mode", "contours")
    before = _mesh(real_series)
    real_series.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    after = _mesh(real_series)

    moved = after["vertices"] - before["vertices"]
    zvals = real_series.getZValues()
    if alignment:
        offsets = {}
        for snum in snums:
            x1, y1 = _field(real_series, RAW, snum, alignment)
            x2, y2 = _field(real_series, SMOOTHED, snum, alignment)
            offsets[snum] = (x2 - x1, y2 - y1)
    else:
        offsets = {snum: _reconstruct(real_series, snum) for snum in snums}
    assert max(math.hypot(*o) for o in offsets.values()) > .1

    # four edges of four points for each section
    assert len(moved) == 16 * len(snums)
    for i, snum in enumerate(snums):
        rows = slice(16 * i, 16 * i + 16)
        assert before["vertices"][rows][0][2] == zvals[snum]
        assert np.allclose(moved[rows], (*offsets[snum], 0), atol=1e-9)
    assert np.array_equal(after["faces"], before["faces"])


@pytest.mark.parametrize("mode", ["surface", "spheres", "contours"])
def test_smoothing_takes_the_jumps_out(column, mode):
    """Every section is the same square, so the jumps, 0.7 from the leftmost
    to the rightmost, are all that makes the column wider than one section."""
    column.setAttr(OBJ, "3D_mode", mode)
    before = np.ptp(np.asarray(_mesh(column)["vertices"])[:, 0])
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    after = np.ptp(np.asarray(_mesh(column)["vertices"])[:, 0])
    assert before - after > .5


def test_an_object_that_is_not_smoothed_keeps_its_mesh(column):
    before = _mesh(column)
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    _mesh(column)
    column.removeZtraceSmoothing([OBJ])
    after = _mesh(column)
    assert np.array_equal(before["vertices"], after["vertices"])
    assert np.array_equal(before["faces"], after["faces"])
    assert after["smoothing"] == "" and after["shifts"] is None
    assert "3D_smooth" not in column.obj_attrs.get(OBJ, {})


# --- nothing else moves -------------------------------------------------------

def test_the_section_files_and_the_measurements_do_not_change(column, tmp_path, monkeypatch):
    monkeypatch.setattr(export_volumes, "notify", lambda *a, **k: None)

    def measured(name):
        export3DData(column, [OBJ], str(tmp_path / name), notify_user=False)
        return (tmp_path / name).read_bytes(), column.objects.exportCSV()

    files, numbers = _files(column), measured("before.csv")
    points = {n: list(z.points) for n, z in column.ztraces.items()}

    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    _mesh(column)
    export3DObjects(column, [OBJ], str(tmp_path), "obj")

    assert _files(column) == files
    assert measured("after.csv") == numbers
    assert {n: list(z.points) for n, z in column.ztraces.items()} == points


def test_a_mesh_file_is_shifted_and_says_so(column, tmp_path, monkeypatch):
    monkeypatch.setattr(export_volumes, "notify", lambda *a, **k: None)
    export3DObjects(column, [OBJ], str(tmp_path), "obj")
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    export3DObjects(column, [OBJ], str(tmp_path), "obj")
    traced, smoothed = tmp_path / f"{OBJ}.obj", tmp_path / f"{OBJ}_smooth-{SMOOTHED}.obj"
    assert traced.exists() and smoothed.exists()
    assert traced.read_bytes() != smoothed.read_bytes()


# --- when it can't be used ----------------------------------------------------

UNUSABLE = [
    {"source": RAW, "target": "", "window": 4},
    {"source": RAW, "window": 4},
    {"source": "gone", "target": SMOOTHED},
    {"source": RAW, "target": RAW},
    {"source": [RAW], "target": SMOOTHED},
    {"source": RAW, "target": {"name": SMOOTHED}},
    "column_zlen",
]


@pytest.mark.parametrize("smoothing", UNUSABLE)
def test_a_setting_that_cannot_be_used_draws_as_traced_and_says_so(column, smoothing):
    before = _mesh(column)
    column.setAttr(OBJ, "3D_smooth", smoothing)
    after = _mesh(column)
    assert np.array_equal(before["vertices"], after["vertices"])
    assert after["smoothing_problem"].startswith(f"{OBJ} is shown without its z-trace smoothing.")
    assert get_3D_meshes(column, [OBJ])[OBJ].smoothing_problem == after["smoothing_problem"]


@pytest.mark.parametrize("smoothing", UNUSABLE)
def test_a_setting_that_cannot_be_used_does_not_stop_a_ztrace_edit(column, smoothing):
    for name in ("one", "two"):
        column.ztraces[name] = column.ztraces[RAW].copy()
    column.setAttr(OBJ, "3D_smooth", smoothing)
    assert column.deleteZtraces(["one"]) == []
    column.editZtraceAttributes("two", "moved", None)
    assert "one" not in column.ztraces and "two" not in column.ztraces
    assert "moved" in column.modified_ztraces
    assert column.getAttr(OBJ, "3D_smooth") == smoothing


def test_a_point_on_a_section_the_series_lost_is_skipped(column):
    expected, _ = column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED)
    for name in (RAW, SMOOTHED):
        column.ztraces[name].points.append((50, 50, max(column.sections) + 1))
    assert column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED) == (expected, "")


def test_an_alignment_that_is_gone_counts_as_the_series_alignment(column):
    expected, _ = column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED)
    column.setAttr(RAW, "alignment", "gone", ztrace=True)
    assert column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED) == (expected, "")


def test_what_cannot_be_smoothed_is_refused_with_the_reason(column):
    assert column.ztraceSmoothingShifts("nothing", RAW, SMOOTHED) == (
        None, "nothing has no traces.")
    ## the z-traces share a section, but not one the object is on
    outside = max(column.data["objects"][OBJ].traces) + 1
    for name in (RAW, SMOOTHED):
        column.ztraces[name].points = [(5, 5, outside)]
    assert column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED) == (
        None, f"{RAW} and {SMOOTHED} share no section that {OBJ} is on.")


def test_different_alignments_are_refused(column):
    section = column.loadSection(sorted(column.sections)[0])
    other = next(a for a in section.tforms if a != column.alignment)
    column.setAttr(RAW, "alignment", other, ztrace=True)
    shifts, problem = column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED)
    assert shifts is None
    assert f"{RAW} uses {other}" in problem
    # naming the series alignment is the same as following it
    column.setAttr(RAW, "alignment", column.alignment, ztrace=True)
    assert column.ztraceSmoothingShifts(OBJ, RAW, SMOOTHED)[1] == ""


# --- the setting --------------------------------------------------------------

def test_a_renamed_ztrace_keeps_the_smoothing(column):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    before = _mesh(column)
    column.editZtraceAttributes(SMOOTHED, "path", None)
    assert column.getAttr(OBJ, "3D_smooth")["target"] == "path"
    after = _mesh(column)
    assert after["smoothing"] == "smooth-path"
    assert np.array_equal(before["vertices"], after["vertices"])


def test_setting_and_removing_it_leave_something_to_save(column):
    for change in (
        lambda: column.setZtraceSmoothing([OBJ], RAW, SMOOTHED),
        lambda: column.removeZtraceSmoothing([OBJ]),
    ):
        column.modified = False
        change()
        assert column.modified


def test_a_deleted_ztrace_ends_the_smoothing(column):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    assert column.deleteZtraces([RAW]) == [OBJ]
    assert not column.getAttr(OBJ, "3D_smooth")
    assert column.deleteZtraces([SMOOTHED]) == []


def test_the_setting_survives_a_save(column, tmp_path):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    expected = _mesh(column)["vertices"]
    copy = tmp_path / "copy.jser"
    column.saveJser(str(copy))
    again = Series.openJser(str(copy))
    try:
        assert again.getAttr(OBJ, "3D_smooth") == {
            "source": RAW, "target": SMOOTHED, "window": 4,
        }
        assert np.allclose(_mesh(again)["vertices"], expected, atol=1e-6)
    finally:
        again.close()


def test_an_import_leaves_the_smoothing_out(column):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    column.setAttr(OBJ, "comment", "kept")
    other = SimpleNamespace(obj_attrs={OBJ: dict(column.obj_attrs[OBJ])})
    column.obj_attrs = {}
    column.importObjAttrs(other)
    assert column.getAttr(OBJ, "comment") == "kept"
    assert not column.getAttr(OBJ, "3D_smooth")


# --- the window ---------------------------------------------------------------

@pytest.fixture
def window(main_window, main_window_dialogs, monkeypatch):
    """The main window with the column selected in the field, and its dialogs
    answered by `main_window_dialogs`."""
    from PyReconstruct.modules.gui.main import field_widget_2_trace, field_widget_3_object

    for module in (field_widget_2_trace, field_widget_3_object):
        monkeypatch.setattr(module, "notify", main_window_dialogs.notify)
    monkeypatch.setattr(
        field_widget_3_object, "notifyConfirm", main_window_dialogs.notifyConfirm)
    snums = _column(main_window.series)
    main_window.changeSection(snums[1], save=False)
    main_window.field.reload()
    main_window.field.section.selected_traces = list(
        main_window.field.section.contours[OBJ])
    return main_window


def _undo(window, main_window_dialogs, redo=False):
    main_window_dialogs.linked_undo_responses.append("all")
    window.undo(redo)


@pytest.fixture
def stale(window):
    """The objects an open 3D scene was told to rebuild, in order."""
    marked = []
    window.viewer = SimpleNamespace(
        is_closed=False,
        markStale=lambda obj_names=None, ztrace_names=None: marked.extend(obj_names or []),
        markAllStale=lambda: None,
    )
    yield marked
    window.viewer = None


def test_the_commands_set_and_remove_it_with_undo(window, main_window_dialogs, stale):
    series, field = window.series, window.field
    window.seriesModified(False)
    main_window_dialogs.responses.append(((RAW, SMOOTHED), True))
    field.smoothAlongZtrace()
    assert main_window_dialogs.dialogs[-1] == "Smooth Along Z-trace"
    assert "The largest shift is" in main_window_dialogs.notices[-1]
    assert series.getAttr(OBJ, "3D_smooth")["target"] == SMOOTHED
    assert stale == [OBJ]
    assert window.windowTitle().endswith("*")

    _undo(window, main_window_dialogs)
    assert not series.getAttr(OBJ, "3D_smooth")
    _undo(window, main_window_dialogs, redo=True)
    assert series.getAttr(OBJ, "3D_smooth")["source"] == RAW

    field.section.selected_traces = list(field.section.contours[OBJ])
    stale.clear()
    window.seriesModified(False)
    field.removeZtraceSmoothing()
    assert not series.getAttr(OBJ, "3D_smooth")
    assert stale == [OBJ]
    assert window.windowTitle().endswith("*")
    _undo(window, main_window_dialogs)
    assert series.getAttr(OBJ, "3D_smooth")["target"] == SMOOTHED


def test_the_confirmation_counts_the_sections_without_a_pair(window, main_window_dialogs):
    main_window_dialogs.responses.append(((RAW, SMOOTHED), True))
    main_window_dialogs.confirm_accepted = False
    window.field.smoothAlongZtrace()
    assert "no point on both" not in main_window_dialogs.notices[-1]

    window.series.ztraces[SMOOTHED].points.pop(2)
    window.series.ztraces[SMOOTHED].points.pop(4)
    main_window_dialogs.responses.append(((RAW, SMOOTHED), True))
    window.field.smoothAlongZtrace()
    assert "Up to 2 section(s)" in main_window_dialogs.notices[-1]


def test_one_ztrace_is_not_enough_to_smooth_along(window, main_window_dialogs):
    for name in set(window.series.ztraces) - {RAW}:
        del window.series.ztraces[name]
    window.field.smoothAlongZtrace()
    assert main_window_dialogs.dialogs == []
    assert "needs a raw and a smoothed z-trace" in main_window_dialogs.notices[-1]


@pytest.mark.parametrize("response, accepted", [
    ((None, False), True),
    (((RAW, SMOOTHED), True), False),
    (((RAW, RAW), True), True),
])
def test_a_canceled_or_refused_dialog_changes_nothing(
        window, main_window_dialogs, response, accepted):
    main_window_dialogs.responses.append(response)
    main_window_dialogs.confirm_accepted = accepted
    window.field.smoothAlongZtrace()
    assert not window.series.getAttr(OBJ, "3D_smooth")


def test_the_dialog_offers_the_objects_own_ztraces(window, monkeypatch):
    from PyReconstruct.modules.gui.dialog import QuickDialog

    asked = []

    def get(parent, structure, title):
        asked.extend(row[1] for row in structure if len(row) > 1)
        return None, False

    monkeypatch.setattr(QuickDialog, "get", staticmethod(get))
    window.field.smoothAlongZtrace()
    assert [(field[1], field[3]) for field in asked] == [("combo", RAW), ("combo", SMOOTHED)]


def test_deleting_a_used_ztrace_says_what_changed_and_undo_brings_both_back(
        window, main_window_dialogs, stale):
    series, field = window.series, window.field
    series.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    field.section.selected_ztraces = [(series.ztraces[SMOOTHED], 1)]
    field.deleteZtrace()
    assert SMOOTHED not in series.ztraces
    assert OBJ in stale
    assert OBJ in main_window_dialogs.notices[-1]
    assert not series.getAttr(OBJ, "3D_smooth")

    _undo(window, main_window_dialogs)
    assert SMOOTHED in series.ztraces
    assert series.getAttr(OBJ, "3D_smooth")["target"] == SMOOTHED


def test_an_edited_ztrace_marks_the_objects_smoothed_along_it(column):
    from PyReconstruct.modules.gui.popup.custom_plotter import CustomPlotter

    marked = []
    viewer = CustomPlotter.__new__(CustomPlotter)
    viewer.is_closed = False
    viewer.mainwindow = SimpleNamespace(series=column)
    viewer.plt = SimpleNamespace(objs=SimpleNamespace(
        markStale=lambda objs, ztraces, fp: marked.append((objs, ztraces))))
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    viewer.markStale(None, {RAW})
    viewer.markStale(["other"], None)
    assert marked == [([OBJ], {RAW}), (["other"], None)]


class _Scene:
    """The scene without its VTK window: VPlotter's own methods over a real
    SceneObjectList."""

    def __init__(self, series, monkeypatch):
        from PyReconstruct.modules.gui.popup import custom_plotter as cp

        self.notices, self.hover = [], []
        monkeypatch.setattr(cp, "notify", lambda message, *a, **k: self.notices.append(message))
        self.cp, self.plotter = cp, cp.VPlotter.__new__(cp.VPlotter)
        self.plotter.objs = cp.SceneObjectList()
        self.plotter.mainwindow = SimpleNamespace(series=series)
        self.plotter.qt_parent = SimpleNamespace(updateObjectList=lambda placed: None)
        self.plotter.pos_text = SimpleNamespace(text=self.hover.append)
        self.plotter.add = self.plotter.render = lambda *a: None

    def place(self, series):
        """Build the column and put it in the scene, as Add to scene does."""
        result = generateVolumes(series, [{"name": OBJ}], [])
        self.plotter.placeInScene(result, remove_first=False)
        return list(self.plotter.objs.values())[-1], result[0][0]


def test_the_scene_names_the_smoothing_and_leads_back_to_the_traces(column, monkeypatch):
    """A double-click in the scene moves the field to the traces, which the
    shift did not move."""
    column.setAttr(OBJ, "3D_mode", "contours")
    traced = _mesh(column)["vertices"]
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    scene = _Scene(column, monkeypatch)
    obj, data = scene.place(column)
    assert scene.notices == []

    for i, snum in enumerate(sorted(column.sections)[:len(JUMPS)]):
        x, y, found = scene.plotter.getFieldCoords(obj.msh, data["vertices"][16 * i])
        assert found == snum
        assert (x, y) == pytest.approx(tuple(traced[16 * i][:2]), abs=1e-3)

    scene.plotter.mouseMoveEvent(SimpleNamespace(actor=obj.msh, picked3d=data["vertices"][0]))
    assert scene.hover[-1].split("\n")[:2] == [OBJ, f"smooth-{SMOOTHED}"]


def test_the_scene_says_when_the_smoothing_was_left_out(column, monkeypatch):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    del column.ztraces[SMOOTHED]
    scene = _Scene(column, monkeypatch)
    obj, _ = scene.place(column)
    assert obj.smoothing == "" and obj.shifts is None
    assert scene.notices == [
        f"{OBJ} is shown without its z-trace smoothing. "
        f"There is no z-trace named {SMOOTHED}."
    ]


def test_an_exported_scene_names_the_smoothing(column, tmp_path, monkeypatch):
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    scene = _Scene(column, monkeypatch)
    scene.place(column)
    files, failed = scene.plotter.objs.exportAsObjs(tmp_path)
    assert not failed
    assert [f.name for f in files] == [f"{OBJ}_smooth-{SMOOTHED}.obj"]


def test_the_mesh_export_says_when_the_smoothing_was_left_out(column, tmp_path, monkeypatch):
    notices = []
    monkeypatch.setattr(export_volumes, "notify", notices.append)
    column.setZtraceSmoothing([OBJ], RAW, SMOOTHED)
    del column.ztraces[SMOOTHED]
    export3DObjects(column, [OBJ], str(tmp_path), "obj")
    assert (tmp_path / f"{OBJ}.obj").exists()
    assert f"There is no z-trace named {SMOOTHED}." in notices[0]
