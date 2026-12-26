"""The table in `Edit all palettes...`: select, copy, paste, fill down, undo.

The dialog runs for real. Only its modal loop is replaced, by the steps a
person would take and then a press of `OK` (the `edit_palettes` fixture).
"""
import json
import random
import shutil
from collections import Counter

import pytest
from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QInputDialog, QMessageBox

from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes.trace import convertMode
from PyReconstruct.modules.gui.dialog.palette_table import (
    COLOR, COLUMNS, FILL_CONDITION, FILL_MODE, NAME, RADIUS, SHAPE, TAGS,
    PaletteModel, _fits, blockText, cellText, filledDown, filledNames, pasted,
    unitShape, withCellText,
)
from PyReconstruct.modules.gui.dialog.shapes import shapeToIcon
from PyReconstruct.modules.gui.dialog.trace_palette import TracePaletteDialog
from PyReconstruct.modules.gui.palette.buttons import PaletteButton

SQUARE = [(-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)]


def _button(name="b", color=(1, 2, 3), tags=(), radius=1):
    t = Trace(name, color)
    t.points = list(SQUARE)
    t.tags = set(tags)
    t.fill_mode = ("none", "none")
    t.resize(radius)
    return t


# ---------------------------------------------------------------------------
# fill down on names
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("names, filled", [
    # the last number goes up and keeps its zeros
    (["d10_plen_01", "x", "y"], ["d10_plen_01", "d10_plen_02", "d10_plen_03"]),
    (["d10_plen_09", "x"], ["d10_plen_09", "d10_plen_10"]),
    (["d_099", "x", "x"], ["d_099", "d_100", "d_101"]),
    (["d_99", "x"], ["d_99", "d_100"]),
    (["sp7_head", "x"], ["sp7_head", "sp8_head"]),
    (["d{01}", "x"], ["d{01}", "d{02}"]),
    # the first two of three or more set the step
    (["d10_plen_02", "d10_plen_04", "x", "x"],
     ["d10_plen_02", "d10_plen_04", "d10_plen_06", "d10_plen_08"]),
    (["d_10", "d_08", "x"], ["d_10", "d_08", "d_06"]),
    (["d_10", "d_9", "x"], ["d_10", "d_9", "d_8"]),
    # two buttons: the second is the one to fill
    (["d10_plen_01", "d10_plen_05"], ["d10_plen_01", "d10_plen_02"]),
    # not a pair: another text, another number, the same name
    (["d10_plen_01", "d10_axon_03", "x"], ["d10_plen_01", "d10_plen_02", "d10_plen_03"]),
    (["d10_plen_01", "d11_plen_01", "x"], ["d10_plen_01", "d10_plen_02", "d10_plen_03"]),
    (["d_01", "d_01", "x"], ["d_01", "d_02", "d_03"]),
    # no number: copied as it is
    (["spine", "x", "y"], ["spine", "spine", "spine"]),
    (["a$+", "x"], ["a$+", "a$+"]),
])
def test_filled_names(names, filled):
    assert filledNames(names) == filled


def test_a_step_below_zero_is_refused():
    with pytest.raises(ValueError, match="below 0"):
        filledNames(["d_03", "d_01", "x"])


# ---------------------------------------------------------------------------
# cells as text
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("tags", [
    set(), {"axon"}, {"axon", "spine"}, {"a,b", "c"}, {" padded"}, {"[x"}, {'say "hi"'}, {"[" * 2000},
])
def test_tags_survive_their_text(tags):
    text = cellText(_button(tags=tags), TAGS)
    assert withCellText(_button(tags={"old"}), TAGS, text).tags == tags


@pytest.mark.parametrize("column", range(len(COLUMNS)))
def test_the_text_a_cell_has_changes_nothing(column):
    button = _button("n", tags={"a"}, radius=0.123456789)
    assert withCellText(button, column, cellText(button, column)) is button


@pytest.mark.parametrize("column, text", [
    (NAME, ""), (NAME, "   "),
    (COLOR, ""), (COLOR, "1 2"), (COLOR, "1 2 256"), (COLOR, "-1 2 3"), (COLOR, "red"),
    (SHAPE, ""), (SHAPE, "1 2"), (SHAPE, "1 2; 1 2"), (SHAPE, "0 0; nan 1"), (SHAPE, "circle"),
    (SHAPE, "0 0; 1e200 0"), (SHAPE, "0 0; 1e-200 0"),
    (FILL_MODE, "Solid"), (FILL_MODE, ""), (FILL_CONDITION, "transparent"),
    (RADIUS, "0"), (RADIUS, "nan"), (RADIUS, "1e200"), (RADIUS, "6e-8"),
])
def test_a_cell_refuses_text_it_cannot_hold(column, text):
    with pytest.raises(ValueError):
        withCellText(_button(), column, text)


def test_a_new_cell_leaves_the_old_button_alone():
    old = _button("n", tags={"a"})
    row = old.getList()
    for column, text in (
        (NAME, "m"), (COLOR, "9 9 9"), (SHAPE, "0 0; 5 0; 5 9"), (TAGS, "b"),
        (FILL_MODE, "solid"), (FILL_CONDITION, "always"), (RADIUS, "4"),
    ):
        assert withCellText(old, column, text) is not old
    assert old.getList() == row


def test_a_new_shape_keeps_the_radius():
    new = withCellText(_button(radius=0.25), SHAPE, "0 0; 5 0; 5 9")
    assert len(new.points) == 3
    assert new.getRadius() == pytest.approx(0.25)


def _drawnAfterASave(trace):
    """Whether its button draws the whole saved trace. A button is four radii wide."""
    trace = Trace.fromList(trace.getList())
    reach = max(abs(v) for point in trace.points for v in point)
    if reach > 2 * trace.getRadius():
        return False  # painting it could end the process
    button = PaletteButton(None, None)
    button.resize(30, 30)
    button.setTrace(trace)
    image = button.grab().toImage()
    return any(
        image.pixelColor(x, y).getRgb()[:3] == tuple(trace.color)
        for x in range(image.width()) for y in range(image.height())
    )


@pytest.mark.parametrize("column, text", [
    (SHAPE, "0 0; 1 0; 1 1; 0 1"),
    (SHAPE, "1000000000 0; 1000000001 0"),
    (RADIUS, "0.5"),
    (RADIUS, "1e-7"),
])
def test_an_edited_shape_is_drawn_inside_its_button(qapp, column, text):
    old = _button()
    old.points = [(x + 100, y) for x, y in old.points]
    assert _drawnAfterASave(withCellText(old, column, text))


def _wrong(trace, radius):
    """What is wrong with an edited button, as it is now or after a save."""
    for t in (trace, Trace.fromList(trace.getList())):
        if len(set(t.points)) < 2:
            return "a single point"
        if abs(t.getRadius() - radius) > radius / 50 + 3e-7:
            return f"radius {t.getRadius()}"
        if max(abs(v) for point in t.points for v in point) > 2 * t.getRadius():
            return "outside its button"
        shapeToIcon(unitShape(t), 18)
    return None


def _crosses(points):
    """Whether two sides of the polygon cross."""
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    sides = list(zip(points, points[1:] + points[:1]))
    return any(
        side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0
        for i, (a, b) in enumerate(sides) for c, d in sides[i + 2:]
    )


def _sweep(count, seed):
    """Set random shapes and radii by each route.

    Yields (route, whether the shape crosses itself, the radius, the new
    button or None if the edit was refused).
    """
    rng = random.Random(seed)
    circle = Series.getDefaultPaletteTraces()[0]
    columns = range(len(COLUMNS))
    for i in range(count):
        flat = rng.choice([1, 1, 1e-3])
        off = rng.choice([0, 0, 1, 1000])
        points = [
            (rng.gauss(0, 1) + off, rng.gauss(0, 1) * flat)
            for _ in range(rng.choice([3, 4, 5, 8]))
        ]
        radius = float(f"{10 ** rng.uniform(-7, 1):.3g}")
        source = circle.copy()
        source.points = points
        target = circle.copy()
        target.resize(10 ** rng.uniform(-3, 0))
        route = ("radius", "shape", "paste", "fill")[i % 4]
        try:
            if route == "radius":
                new = withCellText(source, RADIUS, str(radius))
            elif route == "shape":
                target.resize(radius)
                new = withCellText(target, SHAPE, cellText(source, SHAPE))
            elif route == "paste":
                line = [cellText(source, c) for c in columns]
                line[RADIUS] = str(radius)
                new, = pasted((target,), [0], [0], "\t".join(line))
            else:
                source.resize(radius)
                radius = float(cellText(source, RADIUS))
                new = filledDown((source, target), [0, 1], [SHAPE, RADIUS])[1]
        except ValueError:
            new = None
        yield route, _crosses(points), radius, new


def test_a_shape_fits_only_with_its_size_and_place():
    good = _button(radius=2)
    assert _fits(good, 2) and not _fits(good, 2.1)
    for points in (
        [(x + 1, y) for x, y in good.points],
        good.points[:3] + [(float("nan"), 0)],
        good.points[:3] + [(float("inf"), 0)],
        [(2, 0)] * 4,
    ):
        bad = good.copy()
        bad.points = points
        assert not _fits(bad, 2), points


def test_random_edits_come_out_right_or_not_at_all(qapp):
    landed = Counter()
    for route, crosses, radius, new in _sweep(1200, seed=1004):
        if new is not None:
            assert _wrong(new, radius) is None, (route, radius, new.points)
        elif not crosses and radius >= 0.01:
            pytest.fail(f"refused an ordinary shape: {route}, {radius}")
        landed[route, new is not None] += 1
    assert all(landed[route, True] > 200 for route in ("radius", "shape", "paste", "fill"))


@pytest.mark.parametrize("radius", ["1e-7", "1e-6", "1e-5", "1e-4", "0.001", "0.01", "0.1", "10"])
def test_the_default_shapes_can_be_any_size(qapp, radius):
    for trace in Series.getDefaultPaletteTraces():
        assert _wrong(withCellText(trace, RADIUS, radius), float(radius)) is None


@pytest.mark.parametrize("column", [SHAPE, RADIUS])
def test_a_huge_stamp_is_drawn_or_refused(qapp, column):
    landed = Counter()
    for exponent in range(1, 309):
        for trace in Series.getDefaultPaletteTraces():
            text = f"3e{exponent}"
            if column == SHAPE:
                text = f"{text} 0; 0 {text}; -{text} 0; 0 -{text}"
            try:
                new = withCellText(trace, column, text)
            except ValueError:
                landed["refused"] += 1
                continue
            radius = trace.getRadius() if column == SHAPE else float(text)
            assert _wrong(new, radius) is None, text
            landed["drawn"] += 1
    assert landed["refused"] and landed["drawn"]


def test_a_shape_off_center_stays_there_until_it_is_edited():
    old = _button()
    old.points = [(x + 100, y) for x, y in old.points]
    points = list(old.points)
    assert withCellText(old, NAME, "m").points == points
    assert withCellText(old, SHAPE, cellText(old, SHAPE)) is old
    assert old.points == points


@pytest.mark.parametrize("command", ["paste", "fill"])
def test_a_row_takes_its_shape_and_radius_together(qapp, command):
    """The cross can be saved at its own size, but not at the circle's."""
    circle, cross = (Series.getDefaultPaletteTraces()[i] for i in (0, 3))
    target = withCellText(circle, RADIUS, "6e-8")
    with pytest.raises(ValueError):
        withCellText(target, SHAPE, cellText(cross, SHAPE))
    columns = range(len(COLUMNS))
    if command == "paste":
        new, = pasted((target,), [0], [0], blockText((cross,), [0], columns))
    else:
        new = filledDown((cross, target), [0, 1], columns)[1]
    assert cellText(new, RADIUS) == cellText(cross, RADIUS)
    assert len(set(Trace.fromList(new.getList()).points)) == len(cross.points)
    assert _drawnAfterASave(new)


@pytest.mark.parametrize("radius", ["0", "1e200"])
def test_a_pasted_row_with_a_bad_radius_names_that_cell(radius):
    source = withCellText(_button("a", radius=2), SHAPE, "0 0; 5 0; 5 9")
    row = blockText((source,), [0], range(len(COLUMNS)))
    assert "\t2.0" in row
    with pytest.raises(ValueError, match="Row 1, Stamp Radius: "):
        pasted((_button(),), [0], [0], row.replace("\t2.0", f"\t{radius}"))


def test_the_smallest_radius_is_saved_as_a_shape():
    row = withCellText(_button(), RADIUS, "1e-7").getList()
    assert Trace.fromList(row).getRadius() > 0


@pytest.mark.parametrize("column", range(len(COLUMNS)))
def test_a_fill_from_an_old_series_can_be_copied(column):
    """Its style is None, which is drawn as solid."""
    old = _button("n")
    old.fill_mode = convertMode(7)
    assert old.fill_mode == (None, "selected")
    text = cellText(old, column)
    assert withCellText(old, column, text) is old
    assert cellText(withCellText(_button("m"), column, text), column) == text
    assert [cellText(old, c) for c in (FILL_MODE, FILL_CONDITION)] == ["solid", "selected"]


def test_a_name_with_a_space_or_a_comma_gets_an_underscore():
    assert withCellText(_button(), NAME, "d10 plen,01").name == "d10_plen_01"


def test_a_long_shape_can_be_pasted():
    n = 8000
    text = "; ".join(f"{i / 7!r} {(i * i) % 97 / 3!r}" for i in range(n))
    assert len(text) > 131072  # csv's own limit
    new, = pasted((_button(),), [0], [SHAPE], text)
    assert len(new.points) == n


# ---------------------------------------------------------------------------
# the dialog
# ---------------------------------------------------------------------------

@pytest.fixture
def edit_palettes(real_series, qtbot, monkeypatch):
    """Open the dialog on the series, take `steps(dialog)`, press `OK`."""
    def run(steps, ok=True):
        def exec_(dialog):
            dialog.show()
            dialog.activateWindow()
            QApplication.processEvents()
            steps(dialog)
            box = dialog.findChild(QDialogButtonBox)
            QTest.mouseClick(
                box.button(QDialogButtonBox.Ok if ok else QDialogButtonBox.Cancel),
                Qt.LeftButton,
            )
            assert not dialog.isVisible(), dialog.message.text()
            return dialog.result()
        monkeypatch.setattr(QDialog, "exec", exec_)
        dialog = TracePaletteDialog(None, real_series)
        qtbot.addWidget(dialog)
        return dialog.exec()[1]
    return run


def _select(dialog, top, left, bottom=None, right=None):
    table = dialog.currentTable()
    model = table.model()
    bottom = top if bottom is None else bottom
    right = left if right is None else right
    table.setCurrentIndex(model.index(top, left))
    table.selectionModel().select(
        QItemSelection(model.index(top, left), model.index(bottom, right)),
        QItemSelectionModel.ClearAndSelect,
    )
    table.setFocus()


def _type(dialog, row, column, text, key=Qt.Key_Return):
    table = dialog.currentTable()
    table.setFocus()
    table.setCurrentIndex(table.model().index(row, column))
    table.edit(table.currentIndex())
    editor = table.delegate.open_editor
    editor.selectAll()
    QTest.keyClicks(editor, text)
    if key is not None:
        QTest.keyClick(editor, key)
        QApplication.processEvents()  # Qt reads the cell once the key is done


def _names(series):
    return [t.name for t in series.palette_traces[series.palette_index[0]]]


def _rows(series):
    """Every palette as a save writes it."""
    return json.dumps({
        name: [t.getList() for t in rows] for name, rows in series.palette_traces.items()
    })


pytestmark = pytest.mark.gui


def test_ok_with_no_edit_leaves_every_button_as_it_was(real_series, edit_palettes):
    """The fields without a column included. OK used to rebuild each button
    from the cells, closed and shown."""
    rows = real_series.palette_traces[real_series.palette_index[0]]
    rows[2].closed, rows[2].hidden, rows[2].negative = False, True, True
    rows[3].tags = {"a,b"}
    rows[4].points = [(x + 5, y) for x, y in rows[4].points]
    palettes, before = real_series.palette_traces, _rows(real_series)

    assert edit_palettes(lambda d: None)

    assert real_series.palette_traces is palettes
    assert _rows(real_series) == before


def test_an_edit_changes_only_its_own_cell(real_series, edit_palettes):
    rows = real_series.palette_traces[real_series.palette_index[0]]
    rows[2].closed, rows[2].hidden = False, True
    before = [t.getList() for t in rows]

    assert edit_palettes(lambda d: _type(d, 2, NAME, "d10_plen_01"))

    after = [t.getList() for t in real_series.palette_traces[real_series.palette_index[0]]]
    before[2][0] = "d10_plen_01"
    assert after == before


def test_type_a_name_and_fill_it_down(real_series, edit_palettes):
    rest = _names(real_series)[5:]

    def steps(dialog):
        _type(dialog, 0, NAME, "d10_plen_01")
        _select(dialog, 0, NAME, 4)
        QTest.keyClick(dialog.currentTable(), Qt.Key_D, Qt.ControlModifier)

    assert edit_palettes(steps)
    assert _names(real_series) == [f"d10_plen_0{i}" for i in range(1, 6)] + rest


def test_fill_down_copies_the_other_columns(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 1, NAME, "sp1")
        _type(dialog, 1, TAGS, "spine")
        _type(dialog, 1, RADIUS, "0.5")
        _select(dialog, 1, NAME, 3, RADIUS)
        dialog.fill_act.trigger()

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    assert [t.name for t in rows[1:4]] == ["sp1", "sp2", "sp3"]
    for column in range(COLOR, RADIUS + 1):
        assert len({cellText(t, column) for t in rows[1:4]}) == 1, COLUMNS[column]
    assert rows[2].tags == {"spine"} and rows[2].tags is not rows[1].tags
    assert rows[2].getRadius() == pytest.approx(0.5)


def test_copy_rows_and_paste_them_lower(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, TAGS, "axon, spine")
        _select(dialog, 0, NAME, 1, RADIUS)
        QTest.keyClick(dialog.currentTable(), Qt.Key_C, Qt.ControlModifier)
        _select(dialog, 6, NAME)
        QTest.keyClick(dialog.currentTable(), Qt.Key_V, Qt.ControlModifier)

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    for source, copy in ((0, 6), (1, 7)):
        for column in range(len(COLUMNS)):
            if column != SHAPE:
                assert cellText(rows[copy], column) == cellText(rows[source], column)
        assert rows[copy] is not rows[source]
        assert [c for p in rows[copy].points for c in p] == pytest.approx(
            [c for p in rows[source].points for c in p], abs=1e-6)


def test_one_copied_color_fills_the_selected_cells(real_series, edit_palettes):
    def steps(dialog):
        QGuiApplication.clipboard().setText("10, 20, 30")
        _select(dialog, 3, COLOR, 9)
        dialog.paste_act.trigger()

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    assert [tuple(t.color) == (10, 20, 30) for t in rows[:11]] == [False] * 3 + [True] * 7 + [False]


def test_names_from_a_spreadsheet(real_series, edit_palettes):
    def steps(dialog):
        QGuiApplication.clipboard().setText("d1\r\nd2\r\n")
        _select(dialog, 0, NAME)
        dialog.paste_act.trigger()

    assert edit_palettes(steps)
    assert _names(real_series)[:2] == ["d1", "d2"]


@pytest.mark.parametrize("text", ["axon\r\n\r\nspine\r\n", "axon\n\nspine"])
def test_a_spreadsheet_column_with_an_empty_cell(real_series, edit_palettes, text):
    """The empty cell is a blank line there."""
    name = real_series.palette_index[0]
    real_series.palette_traces[name][1].tags = {"old"}

    def steps(dialog):
        QGuiApplication.clipboard().setText(text)
        _select(dialog, 0, TAGS)
        dialog.paste_act.trigger()

    assert edit_palettes(steps)
    assert [t.tags for t in real_series.palette_traces[name][:3]] == [{"axon"}, set(), {"spine"}]


@pytest.mark.parametrize("text, row, column, why", [
    ("a\nb\nc", -2, NAME, "past the end"),
    ("a\t1 2 3", 0, RADIUS, "past the end"),
    ("9 9 9\nred", 0, COLOR, "Row 2, Color"),
    ("a\nb\tc", 0, NAME, "different numbers of cells"),
    ("", 0, NAME, "nothing to paste"),
    ('"a\nb\nc', 0, NAME, "unmatched quotation mark"),
    ("1\n1e200", 0, RADIUS, "Row 2, Stamp Radius"),
])
def test_a_paste_that_does_not_fit_changes_nothing(
    real_series, edit_palettes, text, row, column, why
):
    palettes, before = real_series.palette_traces, _rows(real_series)

    def steps(dialog):
        QGuiApplication.clipboard().setText(text)
        _select(dialog, row % len(dialog.currentPalette().rows), column)
        dialog.paste_act.trigger()
        assert why in dialog.message.text()
        assert not dialog.undo_act.isEnabled()

    assert edit_palettes(steps)
    assert real_series.palette_traces is palettes
    assert _rows(real_series) == before


def _reopened(series):
    """The palette rows after a save, each with its icon and button drawn."""
    path, palette = series.jser_fp, series.palette_index[0]
    series.save()
    series.saveJser()
    copy = Series.openJser(str(shutil.copy(path, path + ".copy.jser")))
    try:
        rows = copy.palette_traces[palette]
        model = PaletteModel(tuple(rows))
        for r, trace in enumerate(rows):
            icon = model.data(model.index(r, SHAPE), Qt.DecorationRole)
            shape = len(set(trace.points)) > 1
            assert (icon is not None) == shape
            assert not shape or _drawnAfterASave(trace)
        dialog = TracePaletteDialog(None, copy)
        dialog.show()
        dialog.grab()
        dialog.close()
        return rows
    finally:
        copy.close()


# shapes whose loops nearly cancel out, so their centroid can jump far away
@pytest.mark.parametrize("points, radius", [
    ("0 0; 10 10; 10 0; 0 11", "1e-7"),  # one point after a save
    ("0 0; 5 7; 5 0; 0 8", "0.01"),  # three times too large
])
def test_a_pasted_row_that_comes_out_wrong_is_refused(
    real_series, edit_palettes, points, radius
):
    def steps(dialog):
        rows = dialog.currentPalette().rows
        QGuiApplication.clipboard().setText(f"n\t1 2 3\t{points}\t\tnone\tnone\t{radius}")
        _select(dialog, 0, NAME)
        dialog.paste_act.trigger()
        assert "Row 1, Stamp Radius: A button can't save or draw" in dialog.message.text()
        assert dialog.currentPalette().rows == rows
        _type(dialog, 1, NAME, "kept")

    before = real_series.palette_traces[real_series.palette_index[0]][0].getList()
    assert edit_palettes(steps)
    rows = _reopened(real_series)
    assert rows[1].name == "kept"
    assert rows[0].getList() == before


def test_a_radius_that_moves_the_stamp_off_its_button_is_refused(real_series, edit_palettes):
    trace = real_series.palette_traces[real_series.palette_index[0]][0]
    trace.points = [
        (-0.0004, -0.000425), (0.0004, 0.000375), (0.0004, -0.000425), (-0.0004, 0.000475)
    ]
    points = list(trace.points)

    def steps(dialog):
        _type(dialog, 0, RADIUS, "0.013631")
        assert "save or draw" in dialog.message.text()
        assert dialog.currentPalette().rows[0].points == points
        _type(dialog, 1, NAME, "kept")

    assert edit_palettes(steps)
    assert _reopened(real_series)[0].points == points


def test_a_fill_that_a_row_cannot_hold_names_its_cell(real_series, edit_palettes):
    palette = real_series.palette_traces[real_series.palette_index[0]]
    palette[0].resize(0.013631)
    palette[2].points = [
        (-0.0004, -0.000425), (0.0004, 0.000375), (0.0004, -0.000425), (-0.0004, 0.000475)
    ]

    def steps(dialog):
        rows = dialog.currentPalette().rows
        _select(dialog, 0, RADIUS, 2, RADIUS)
        dialog.fill_act.trigger()
        text = dialog.message.text()
        assert text.startswith("Row 3, Stamp Radius: A button can't save or draw")
        assert text.endswith("Nothing was filled.")
        assert dialog.currentPalette().rows == rows
        assert not dialog.undo_act.isEnabled()

    assert edit_palettes(steps)


def test_a_stamp_saved_as_one_point_has_no_shape(real_series, edit_palettes):
    trace = real_series.palette_traces[real_series.palette_index[0]][0]
    trace.points = [(0.5000004, 0.2)] * 4
    assert trace.getRadius() > 0  # the centroid is rounded
    model = PaletteModel((trace,))
    assert model.data(model.index(0, SHAPE), Qt.DecorationRole) is None
    with pytest.raises(ValueError, match="Pick a shape"):
        withCellText(trace, RADIUS, "0.1")

    def steps(dialog):
        dialog.grab()
        _type(dialog, 1, NAME, "kept")

    assert edit_palettes(steps)
    assert _reopened(real_series)[0].points == trace.points


def test_a_selection_with_a_hole_is_not_a_block(real_series, edit_palettes):
    def steps(dialog):
        QGuiApplication.clipboard().setText("kept")
        _select(dialog, 0, NAME)
        table = dialog.currentTable()
        table.selectionModel().select(
            table.model().index(1, COLOR), QItemSelectionModel.Select)
        dialog.copy_act.trigger()
        assert "one rectangle" in dialog.message.text()
        assert QGuiApplication.clipboard().text() == "kept"

    assert edit_palettes(steps)


def test_undo_and_redo_go_step_by_step(real_series, edit_palettes):
    original = _names(real_series)

    def steps(dialog):
        def shown():
            return [t.name for t in dialog.currentPalette().rows]
        table = dialog.currentTable()
        _type(dialog, 0, NAME, "d_01")
        typed = shown()
        _select(dialog, 0, NAME, 3)
        dialog.fill_act.trigger()
        filled = shown()
        assert filled[:4] == ["d_01", "d_02", "d_03", "d_04"]
        QTest.keyClick(table, Qt.Key_Z, Qt.ControlModifier)
        assert shown() == typed
        QTest.keyClick(table, Qt.Key_Z, Qt.ControlModifier)
        assert shown() == original
        assert not dialog.undo_act.isEnabled()
        dialog.redo_act.trigger()
        dialog.redo_act.trigger()
        assert shown() == filled
        assert not dialog.redo_act.isEnabled()

    assert edit_palettes(steps)
    assert _names(real_series)[:4] == ["d_01", "d_02", "d_03", "d_04"]


def test_undoing_everything_is_no_change(real_series, edit_palettes):
    palettes = real_series.palette_traces

    def steps(dialog):
        _type(dialog, 0, NAME, "d_01")
        dialog.undo_act.trigger()

    assert edit_palettes(steps)
    assert real_series.palette_traces is palettes


def test_undo_brings_back_a_removed_palette(real_series, edit_palettes, monkeypatch):
    first = real_series.palette_index[0]
    token = real_series.paletteToken(first)
    before = _names(real_series)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("second", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)

    def steps(dialog):
        dialog.addPalette()
        assert dialog.currentPalette().name == "second"
        dialog.removePalette(0)
        assert [p.name for p in dialog.palettes] == ["second"]
        dialog.undo_act.trigger()
        assert dialog.currentPalette().name == first

    assert edit_palettes(steps)
    assert list(real_series.palette_traces) == [first, "second"]
    assert real_series.palette_index[0] == first
    assert _names(real_series) == before
    assert real_series.paletteToken(first) == token


def test_cancel_changes_nothing(real_series, edit_palettes):
    palettes, before = real_series.palette_traces, _rows(real_series)
    assert not edit_palettes(lambda d: _type(d, 0, NAME, "d_01"), ok=False)
    assert real_series.palette_traces is palettes
    assert _rows(real_series) == before


def test_ok_takes_the_text_in_an_open_cell(real_series, edit_palettes):
    assert edit_palettes(lambda d: _type(d, 0, NAME, "open", key=None))
    assert _names(real_series)[0] == "open"


def test_a_click_on_ok_stops_at_a_refused_cell_once(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, RADIUS, "-1", key=None)
        QTest.mouseClick(
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.LeftButton)
        assert dialog.isVisible()
        assert "positive number" in dialog.message.text()

    palettes = real_series.palette_traces
    assert edit_palettes(steps)
    assert real_series.palette_traces is palettes


def test_a_cell_refused_by_a_click_on_another_tab_says_why(
    real_series, edit_palettes, monkeypatch
):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("second", True))

    def steps(dialog):
        dialog.addPalette()
        dialog.tab_widget.setCurrentIndex(0)
        _type(dialog, 0, RADIUS, "-1", key=None)
        bar = dialog.tab_widget.tabBar()
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(1).center())
        QApplication.processEvents()
        assert dialog.currentPalette().name == "second"
        assert "positive number" in dialog.message.text()

    # and the first click on OK closes
    assert edit_palettes(steps)


def _type_open(dialog):
    """Type a name in row 1 and leave its cell open."""
    _type(dialog, 0, NAME, "open_01", key=None)
    assert dialog.currentTable().delegate.open_editor is not None


@pytest.mark.parametrize("command, landed", [
    # undo takes back the open text itself, so it must have landed
    ("undo", ["first_01"]),
    ("copy", ["open_01"]),
    ("paste", ["pasted"]),
    ("fill", ["open_01"]),
    ("rename", ["open_01"]),
    ("add", ["open_01"]),
    ("remove", ["open_01"]),
])
def test_a_command_takes_the_text_in_an_open_cell_first(
    real_series, edit_palettes, monkeypatch, command, landed
):
    name = real_series.palette_index[0]
    real_series.palette_traces["other"] = Series.getDefaultPaletteTraces()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("new", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: QMessageBox.Ok)
    steps_taken = []

    def steps(dialog):
        first = next(p.key for p in dialog.palettes if p.name == name)
        other = next(i for i, p in enumerate(dialog.palettes) if p.name == "other")
        _type(dialog, 0, NAME, "first_01")
        QGuiApplication.clipboard().setText("pasted")
        _type_open(dialog)
        {
            "undo": dialog.undo_act.trigger,
            "copy": dialog.copy_act.trigger,
            "paste": dialog.paste_act.trigger,
            "fill": dialog.fill_act.trigger,
            "rename": lambda: dialog.renamePalette(dialog.tab_widget.currentIndex()),
            "add": dialog.addPalette,
            "remove": lambda: dialog.removePalette(other),
        }[command]()
        # read here: OK takes an open cell too
        steps_taken.append(dialog.undo_stack.count())
        if command == "add":
            # the cell's own step comes before it, not after
            assert dialog.undo_stack.undoText() == "Add palette"
        steps_taken.extend(p.rows[0].name for p in dialog.palettes if p.key == first)

    edit_palettes(steps)
    # first_01 and open_01 are a step each, and four commands add one
    count = 3 if command in ("paste", "rename", "add", "remove") else 2
    assert steps_taken == [count, *landed]
    if command == "copy":
        assert QGuiApplication.clipboard().text() == "open_01\n"


def test_redo_with_an_open_cell_keeps_the_typed_text(real_series, edit_palettes):
    """The text is a new change, so there is nothing left to redo."""
    def steps(dialog):
        _type(dialog, 0, NAME, "first_01")
        dialog.undo_act.trigger()
        _type_open(dialog)
        dialog.redo()
        assert dialog.currentPalette().rows[0].name == "open_01"
        assert not dialog.redo_act.isEnabled()

    edit_palettes(steps)
    assert _names(real_series)[0] == "open_01"


def test_a_refused_cell_left_with_enter_does_not_hold_ok(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, RADIUS, "-1")
        assert "positive number" in dialog.message.text()

    assert edit_palettes(steps)


def test_enter_in_the_table_edits_the_cell(real_series, edit_palettes):
    def steps(dialog):
        _select(dialog, 2, NAME)
        QTest.keyClick(dialog.currentTable(), Qt.Key_Return)
        assert dialog.isVisible()
        assert dialog.currentTable().delegate.open_editor is not None

    assert edit_palettes(steps)


def test_a_cell_left_by_a_click_on_another_tab_stays_in_its_palette(
    real_series, edit_palettes, monkeypatch
):
    first = real_series.palette_index[0]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("second", True))

    def steps(dialog):
        dialog.addPalette()
        dialog.tab_widget.setCurrentIndex(0)
        _type(dialog, 0, NAME, "mine", key=None)
        bar = dialog.tab_widget.tabBar()
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(1).center())
        QApplication.processEvents()
        assert dialog.currentPalette().name == "second"

    assert edit_palettes(steps)
    assert real_series.palette_traces[first][0].name == "mine"
    assert "mine" not in [t.name for t in real_series.palette_traces["second"]]


def test_a_dropdown_pick_is_one_edit(real_series, edit_palettes):
    def steps(dialog):
        table = dialog.currentTable()
        table.edit(table.model().index(0, FILL_MODE))
        box = table.delegate.open_editor
        box.setCurrentText("solid")
        box.activated.emit(box.currentIndex())
        assert table.delegate.open_editor is None

    assert edit_palettes(steps)
    trace = real_series.palette_traces[real_series.palette_index[0]][0]
    assert tuple(trace.fill_mode) == ("solid", "none")


def test_a_dropdown_left_without_a_pick_keeps_an_old_fill(real_series, edit_palettes):
    rows = real_series.palette_traces[real_series.palette_index[0]]
    rows[0].fill_mode = convertMode(7)
    before = _rows(real_series)

    def steps(dialog):
        table = dialog.currentTable()
        _select(dialog, 0, FILL_MODE)
        QTest.keyClick(table, Qt.Key_Return)
        QApplication.processEvents()
        box = table.delegate.open_editor
        assert box.currentText() == "solid"
        QTest.keyClick(box.view(), Qt.Key_Escape)
        QApplication.processEvents()
        _select(dialog, 1, NAME)
        assert not dialog.undo_act.isEnabled()

    assert edit_palettes(steps)
    assert _rows(real_series) == before


def test_fill_down_from_an_old_fill(real_series, edit_palettes):
    rows = real_series.palette_traces[real_series.palette_index[0]]
    rows[0].fill_mode = convertMode(7)

    def steps(dialog):
        _select(dialog, 0, FILL_MODE, 2, FILL_CONDITION)
        dialog.fill_act.trigger()

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    assert [tuple(t.fill_mode) for t in rows[:3]] == [
        (None, "selected"), ("solid", "selected"), ("solid", "selected")
    ]


def test_color_and_shape_cells_use_their_dialogs(real_series, edit_palettes, monkeypatch):
    from PyReconstruct.modules.gui.dialog import palette_table

    def pick(button):
        button.picked = True
        button.setColor((7, 8, 9))
    monkeypatch.setattr(palette_table.ColorButton, "selectColor", pick)
    monkeypatch.setattr(palette_table.ShapesDialog, "exec", lambda self: (SQUARE, True))

    def steps(dialog):
        table = dialog.currentTable()
        for column in (COLOR, SHAPE):
            table.setCurrentIndex(table.model().index(0, column))
            QTest.keyClick(table, Qt.Key_Return)

    old = real_series.palette_traces[real_series.palette_index[0]][0]
    assert edit_palettes(steps)
    new = real_series.palette_traces[real_series.palette_index[0]][0]
    assert new.color == (7, 8, 9)
    assert len(new.points) == 4
    assert new.getRadius() == pytest.approx(old.getRadius())


def test_the_editor_shows_the_rows_a_dev_build_hides(real_series, qtbot):
    name = real_series.palette_index[0]
    real_series.palette_traces[name] += Series.getDefaultPaletteTraces()
    dialog = TracePaletteDialog(None, real_series)
    qtbot.addWidget(dialog)
    assert dialog.currentTable().model().rowCount() == 40


# ---------------------------------------------------------------------------
# in the main window
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("edit", [True, False])
def test_an_edit_marks_the_series_modified(main_window, monkeypatch, edit):
    """Without it, closing the series dropped the new names and never asked."""
    mw = main_window
    mw.seriesModified(False)

    def exec_(dialog):
        if edit:
            table = dialog.currentTable()
            table.model().setData(table.model().index(0, NAME), "d10_plen_01")
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", exec_)
    mw.mouse_palette.modifyAllPaletteButtons()

    assert mw.series.modified is edit
    assert (mw.mouse_palette.palette_buttons[0].trace.name == "d10_plen_01") is edit
