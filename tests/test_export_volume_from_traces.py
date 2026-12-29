"""Export quantitative data takes a Surface object's volume from its traces.

The CSV's Volume was the mesh's. The mesh covers every voxel a trace reaches
into, so it read high for round and thin objects, and it changed with the XY
resolution and with smoothing. Volume is now each closed trace's area times
its section's thickness, negative traces subtracting: the number the Object
list shows. It is added up from the traces the mesh is built from, not read
from the list's own numbers, which can be older than the section files.
SurfaceArea is still the mesh's.
"""
import csv
import json
import math

import pytest

from PyReconstruct.modules.backend.notifier import NullNotifier
from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.backend.settings_store import DictSettingsStore
from PyReconstruct.modules.backend.volume import export_volumes as ev
from PyReconstruct.modules.datatypes import Series, Trace, Transform

MAG, THICKNESS, SECTIONS = 0.01, 0.05, 12
CORNERS = 48  # of a circle


def rect(x, y, w, h, angle=0.0):
    c, s = math.cos(angle), math.sin(angle)
    return [(x + c * a - s * b, y + s * a + c * b)
            for a, b in ((0, 0), (w, 0), (w, h), (0, h))]


def circle(r, x=3.0, y=3.0):
    return [(x + r * math.cos(2 * math.pi * i / CORNERS),
             y + r * math.sin(2 * math.pi * i / CORNERS)) for i in range(CORNERS)]


def circle_area(r):
    """The area of the outline ``circle`` draws, not of the true circle."""
    return CORNERS / 2 * r * r * math.sin(2 * math.pi / CORNERS)


def sphere_radii():
    middle = (SECTIONS - 1) / 2
    return [math.sqrt(0.3 ** 2 - ((n - middle) * THICKNESS) ** 2) for n in range(SECTIONS)]


def cone_radii():
    return [0.05 + 0.04 * n for n in range(SECTIONS)]


SHAPES = {
    "box": ([rect(1, 1, 0.52, 0.52)] * SECTIONS, 0.52 ** 2 * SECTIONS),
    "cylinder": ([circle(0.3)] * SECTIONS, circle_area(0.3) * SECTIONS),
    "sphere": ([circle(r) for r in sphere_radii()], sum(map(circle_area, sphere_radii()))),
    "cone": ([circle(r) for r in cone_radii()], sum(map(circle_area, cone_radii()))),
    # a synapse contour: one voxel wide at the lowest XY resolution
    "thin": ([rect(1, 1, 1.0, 0.05, 0.6)] * SECTIONS, 1.0 * 0.05 * SECTIONS),
}


@pytest.fixture
def draw(tmp_path, qapp):
    """Draw traces into a new series, save it and open the file.

    ``draw(traces, thickness)``: traces are (name, section, points, fields).
    """
    opened = []

    def make(traces, thickness=None):
        new = Series.new(
            [str(tmp_path / f"image{i}.tif") for i in range(SECTIONS)], "drawn", MAG, THICKNESS,
        )
        opened.append(new)
        new.setSettingsStore(DictSettingsStore())
        new.setProgressReporter(NullProgressReporter)
        new.setNotifier(NullNotifier())
        for snum, section in new.enumerateSections(show_progress=False):
            section.thickness = (thickness or {}).get(snum, THICKNESS)
            for name, n, points, fields in traces:
                if n == snum:
                    trace = Trace(name, (255, 0, 0), fields.get("closed", True))
                    trace.points = list(points)
                    trace.negative = fields.get("negative", False)
                    trace.hidden = fields.get("hidden", False)
                    section.addTrace(trace, log_event=False)
            section.save()
        new.jser_fp = str(tmp_path / "drawn.jser")
        new.saveJser()
        new.close()
        opened.remove(new)
        series = Series.openJser(str(tmp_path / "drawn.jser"), progress=NullProgressReporter)
        opened.append(series)
        series.setSettingsStore(DictSettingsStore())
        series.setNotifier(NullNotifier())
        for name in series.data["objects"]:
            series.setAttr(name, "3D_mode", "surface")
        return series

    yield make
    for series in opened:
        series.close()


@pytest.fixture
def notices(monkeypatch):
    seen = []
    monkeypatch.setattr(ev, "notify", lambda message, *a, **k: seen.append(message))
    return seen


def export(series, names, folder):
    out = folder / "mesh_data.csv"
    ev.export3DData(series, names, str(out))
    if not out.exists():
        return {}
    with out.open(newline="") as fp:
        return {row["Name"]: row for row in csv.DictReader(fp)}


def test_volume_is_the_drawn_volume_at_every_3d_setting(draw, notices, tmp_path):
    series = draw([(name, n, points, {}) for name, (outlines, _) in SHAPES.items()
                   for n, points in enumerate(outlines)])
    for resolution in (0, 50, 100):
        for smoothing in ("none", "humphrey"):
            series.setOption("3D_xy_res", resolution)
            series.setOption("3D_smoothing", smoothing)
            rows = export(series, list(SHAPES), tmp_path)
            for name, (_, areas) in SHAPES.items():
                case = name, resolution, smoothing
                assert float(rows[name]["Volume"]) == pytest.approx(areas * THICKNESS), case
                # the surface area is still the mesh's, at this setting
                area = ev.get_3D_mesh(series, name).generateTrimesh().area
                assert rows[name]["SurfaceArea"] == str(area), case


SQUARE = rect(0, 0, 1, 1)
NEG = {"negative": True}
# what the object has on section 0, beside a 1 x 1 square on section 1, and the
# areas those traces add
DRAWINGS = {
    "a hole": ([(SQUARE, {}), (rect(.2, .2, .6, .6), NEG)], 1 - .36),
    "an island in a hole": (
        [(SQUARE, {}), (rect(.2, .2, .6, .6), NEG), (rect(.4, .4, .2, .2), {})], 1 - .36 + .04),
    "a negative past the edge": ([(SQUARE, {}), (rect(.5, 0, 1, 1), NEG)], 0),
    "a negative alone": ([(rect(0, 0, .5, .5), NEG)], -.25),
    "two that overlap": ([(SQUARE, {}), (rect(.5, 0, 1, 1), {})], 2),
    "an open trace": ([(SQUARE, {}), (rect(2, 0, 1, 1), {"closed": False})], 1),
    "a hidden trace": ([(SQUARE, {}), (rect(2, 0, 1, 1), {"hidden": True})], 2),
    "nothing": ([], 0),
}


@pytest.mark.parametrize("drawing", DRAWINGS)
def test_volume_adds_and_subtracts_whole_trace_areas(draw, notices, tmp_path, drawing):
    traces, area = DRAWINGS[drawing]
    series = draw([("o", 0, points, fields) for points, fields in traces] + [("o", 1, SQUARE, {})])
    row = export(series, ["o"], tmp_path)["o"]
    assert float(row["Volume"]) == pytest.approx((area + 1) * THICKNESS)
    assert row["Volume"] == str(series.data.getVolume("o"))


def test_each_section_counts_with_its_own_thickness_and_a_gap_adds_nothing(draw, notices, tmp_path):
    series = draw([("o", n, SQUARE, {}) for n in (0, 1, 3)], {0: .04, 1: .1, 2: .5, 3: .06})
    assert float(export(series, ["o"], tmp_path)["o"]["Volume"]) == pytest.approx(.2)


def test_volume_uses_the_objects_own_alignment(draw, notices, tmp_path):
    series = draw([("o", n, SQUARE, {}) for n in (0, 1)])
    for _, section in series.enumerateSections(show_progress=False):
        section.tforms["wide"] = Transform([2, 0, 0, 0, 1, 0])
        section.save()
    series.setAttr("o", "alignment", "wide")
    series.data.refresh(show_progress=False)
    assert float(export(series, ["o"], tmp_path)["o"]["Volume"]) == pytest.approx(4 * THICKNESS)


def test_an_object_without_a_mesh_is_still_left_out(draw, notices, tmp_path):
    """Its Object list volume is known, but it has no surface area."""
    series = draw([("o", 0, SQUARE, {}), ("hole", 0, SQUARE, NEG)])
    assert set(export(series, ["o", "hole"], tmp_path)) == {"o"}
    assert series.data.getVolume("hole") == pytest.approx(-THICKNESS)
    assert "Could not be measured (see console): hole." in notices[0]


def test_volume_equals_the_lists_full_value(draw, notices, tmp_path):
    drawings = [traces for traces, _ in DRAWINGS.values()]
    series = draw(
        [(f"o{i}", n, points, fields) for i, traces in enumerate(drawings)
         for n in (0, 2, 5) for points, fields in traces]
        + [(f"o{i}", 6, circle(0.3 + i / 100), {}) for i in range(len(drawings))],
        {0: .04, 2: .07, 5: .11, 6: .03},
    )
    for _, section in series.enumerateSections(show_progress=False):
        section.tforms["skewed"] = Transform([1.3, .2, 5, -.1, .9, 7])
        section.save()
    names = sorted(series.data["objects"])
    for name in names[::2]:
        series.setAttr(name, "alignment", "skewed")
    series.setAttr(names[0], "locked", True)
    series.data.refresh(show_progress=False)
    rows = export(series, names, tmp_path)
    assert set(rows) == set(names)
    for name in names:
        assert float(rows[name]["Volume"]) == pytest.approx(
            series.data.getVolume(name), rel=1e-12, abs=0), name


# ------------------------------------------- the list's numbers can be older
def same_after_refresh(series, folder, name="o"):
    """The object's row, which a refresh of the series data must not change."""
    row = export(series, [name], folder)[name]
    series.data.refresh(show_progress=False)
    assert export(series, [name], folder)[name] == row
    return row


def test_a_rename_onto_an_object_measures_both_in_the_alignment_it_gets(draw, notices, tmp_path):
    series = draw([("o", 0, SQUARE, {}), ("wide_one", 1, SQUARE, {})])
    for _, section in series.enumerateSections(show_progress=False):
        section.tforms["wide"] = Transform([2, 0, 0, 0, 1, 0])
        section.save()
    series.setAttr("o", "alignment", None)
    series.setAttr("wide_one", "alignment", "wide")
    series.data.refresh(show_progress=False)
    series.editObjectAttributes(["wide_one"], name="o")
    assert series.getAttr("o", "alignment") == "wide"
    assert float(same_after_refresh(series, tmp_path)["Volume"]) == pytest.approx(.2)


def test_an_edit_that_could_not_be_saved_is_not_in_the_volume(draw, notices, tmp_path, monkeypatch):
    """The surface area is of the drawing in the file, so the volume is too."""
    series = draw([("o", 0, SQUARE, {})])
    section = series.loadSection(0)

    def refuse(*args):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(type(section), "_writeFile", refuse)
        with pytest.raises(OSError):
            series.editObjectRadius(["o"], 2)
    assert float(same_after_refresh(series, tmp_path)["Volume"]) == pytest.approx(.05)


def test_a_section_file_replaced_by_a_wider_drawing_is_measured(draw, notices, tmp_path):
    series = draw([("o", 0, SQUARE, {})])
    section = series.loadSection(0)
    section.save()  # with the local store on, the file is a stub until a save
    data = section.getDict()
    for trace in data["contours"]["o"]:
        trace[0] = [3 * x for x in trace[0]]
    swap = tmp_path / "swap"
    swap.write_text(json.dumps(data))
    swap.replace(section.filepath)
    assert series.data.getVolume("o") == pytest.approx(.05)
    assert float(same_after_refresh(series, tmp_path)["Volume"]) == pytest.approx(.15)


def test_an_unlisted_section_without_the_objects_alignment_stops_no_export(
    draw, notices, tmp_path,
):
    """Another window adds a trace the list doesn't have, where the object's own
    alignment is missing. Both exports leave it out, as they did before."""
    series = draw([("safe", 0, SQUARE, {}), ("pin", 0, SQUARE, {})])
    section = series.loadSection(0)
    section.tforms["wide"] = Transform([2, 0, 0, 0, 1, 0])
    section.save()
    series.setAttr("pin", "alignment", "wide")
    series.data.refresh(show_progress=False)
    names = ["safe", "pin"]

    def both_exports():
        folder = tmp_path / "meshes"
        folder.mkdir(exist_ok=True)
        for old in folder.iterdir():
            old.unlink()
        ev.export3DObjects(series, names, str(folder), "stl")
        return export(series, names, tmp_path), {f.name: f.read_bytes() for f in folder.iterdir()}

    listed = both_exports()
    other = Series.openJser(series.jser_fp, progress=NullProgressReporter)
    other.setSettingsStore(DictSettingsStore())
    section = other.loadSection(1)
    section.addTrace(other.loadSection(0).contours["pin"][0].copy(), log_event=False)
    section.save()
    other.close()
    assert "pin" in series.loadSection(1).contours and "wide" not in section.tforms
    assert 1 in series.data.uncertainSections() - series.getObjectSections(names)

    assert both_exports() == listed
    rows, files = listed
    assert set(rows) == set(names) and set(files) == {"safe.stl", "pin.stl"}
    assert float(rows["pin"]["Volume"]) == pytest.approx(2 * THICKNESS)


@pytest.mark.parametrize("change", ["add", "delete"])
def test_a_change_while_the_meshes_are_measured_is_not_half_counted(
    draw, notices, tmp_path, change,
):
    series = draw([("o", 0, SQUARE, {})])
    before = export(series, ["o"], tmp_path)["o"]
    changed = []

    class Editing(NullProgressReporter):
        def set_progress(self, percent):
            if self.text.startswith("Measuring") and not changed:
                changed.append(change)
                section = series.loadSection(0)
                if change == "delete":
                    section.deleteTraces(section.tracesAsList())
                else:
                    trace = Trace("o", (255, 0, 0), True)
                    trace.points = rect(2, 0, 1, 1)
                    section.addTrace(trace, log_event=False)
                section.save()

    series.setProgressReporter(Editing)
    assert export(series, ["o"], tmp_path)["o"] == before
    assert changed and float(before["Volume"]) == pytest.approx(.05)


@pytest.mark.gui
def test_the_object_lists_menu_exports_the_volumes_it_shows(
    main_window, main_window_dialogs, local_series_settings, notices, tmp_path, monkeypatch,
):
    """On a real file, with an edit that isn't saved and a locked object."""
    series = local_series_settings(main_window)
    field = main_window.field
    series.setOption("object_columns", [
        (name, shown or name == "Volume") for name, shown in series.getOption("object_columns")])
    field.table_manager.newTable("object")
    table = field.table_manager.tables["object"][0]
    monkeypatch.setattr(field.table_manager, "hasFocus", lambda: table)

    locked = next(iter(field.section.contours))
    for points, negative in ((circle(0.5), False), (circle(0.2), True)):
        trace = Trace("ring", (255, 0, 0), True)
        trace.points = field.section.tform.map(points, inverted=True)
        trace.negative = negative
        field.section.addTrace(trace)
    field.saveState()
    names = ["ring", locked]
    for name in names:
        series.setAttr(name, "3D_mode", "surface")
    series.setAttr(locked, "locked", True)
    assert series.modified

    monkeypatch.setattr(table, "getSelected", lambda: names)
    out = tmp_path / "mesh_data.csv"
    main_window_dialogs.file_responses.append(str(out))
    table.exportmeshdata.trigger()

    with out.open(newline="") as fp:
        rows = {row["Name"]: row for row in csv.DictReader(fp)}
    column = table.horizontal_headers.index("Volume")
    for name in names:
        listed = table.model.data(table.model.index(table.model.names.index(name), column))
        assert str(round(float(rows[name]["Volume"]), 5)) == listed, name
    ring = (circle_area(0.5) - circle_area(0.2)) * field.section.thickness
    assert float(rows["ring"]["Volume"]) == pytest.approx(ring)
    message = main_window_dialogs.notices[-1]
    assert "the Volume in the Object list" in message
    assert "exported by earlier versions" in message
    assert "Open traces add nothing" in message
