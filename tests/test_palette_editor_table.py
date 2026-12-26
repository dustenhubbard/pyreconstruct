"""The table in `Edit all palettes...`: select, copy, paste, fill down, undo.

The dialog runs for real. Only its modal loop is replaced, by the steps a
person would take and then a press of `OK` (the `edit_palettes` fixture).
"""
import json
import shutil

import pytest
from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QPoint, Qt, QTimer
from PySide6.QtGui import QEnterEvent, QGuiApplication, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QMenu,
    QMessageBox,
    QToolButton,
)

from PyReconstruct.modules.constants import build_flavor
from PyReconstruct.modules.datatypes import Series, Trace
from PyReconstruct.modules.datatypes.trace import convertMode
from PyReconstruct.modules.gui.dialog.palette_table import (
    COLOR, COLUMNS, FILL_CONDITION, FILL_MODE, LOCKED, NAME, RADIUS, SHAPE, TAGS,
    PaletteModel, blockText, cellText, filledNames, pasted, withCellText,
)
from PyReconstruct.modules.gui.dialog.trace_palette import TracePaletteDialog

from test_palette_object_defaults import _square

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
    (SHAPE, ""), (SHAPE, "0 0; 5 0; 5 9"),
    (FILL_MODE, "Solid"), (FILL_MODE, ""), (FILL_CONDITION, "transparent"),
    (RADIUS, ""), (RADIUS, "0.5"),
])
def test_a_cell_refuses_text_it_cannot_hold(column, text):
    with pytest.raises(ValueError):
        withCellText(_button(), column, text)


def test_a_new_cell_leaves_the_old_button_alone():
    old = _button("n", tags={"a"})
    row = old.getList()
    for column, text in (
        (NAME, "m"), (COLOR, "9 9 9"), (TAGS, "b"),
        (FILL_MODE, "solid"), (FILL_CONDITION, "always"),
    ):
        assert withCellText(old, column, text) is not old
    assert old.getList() == row


def test_a_shape_off_center_stays_there():
    old = _button()
    old.points = [(x + 100, y) for x, y in old.points]
    points = list(old.points)
    assert withCellText(old, NAME, "m").points == points
    assert withCellText(old, SHAPE, cellText(old, SHAPE)) is old
    assert old.points == points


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


def test_a_row_with_a_long_shape_can_be_pasted():
    source = _button("long")
    source.points = [(i / 7, (i * i) % 97 / 3) for i in range(8000)]
    columns = range(len(COLUMNS))
    text = blockText((source,), [0], columns)
    assert len(text) > 131072  # csv's own limit
    (new,), left = pasted((_button(),), [0], columns, text)
    assert new.name == "long" and new.points == _button().points and left


# from a few points that are not a shape to numbers too large to square
NO_SHAPE = [
    [],
    [(0.5, 0.2)] * 4,
    [(0.5000004, 0.2)] * 4,  # has a radius above 0: the centroid is rounded
    [(1e99, 0), (1e99, 1e-200), (1e99, -1e-200)],
    [(1e200, 0), (0, 1e200), (-1e200, 0)],
    [(1e308, 0), (-1e308, 0), (0, 1e308)],
    [(float("inf"), 0), (0, 1), (1, 1)],
    [(float("nan"), 0), (0, 1), (1, 1)],
]


@pytest.mark.parametrize("points", NO_SHAPE)
def test_a_stamp_that_cannot_be_drawn_has_an_empty_shape_cell(qapp, points):
    stamp = _button()
    stamp.points = points
    model = PaletteModel((stamp,))
    for column in range(len(COLUMNS)):
        for role in (Qt.DisplayRole, Qt.EditRole, Qt.ToolTipRole, Qt.DecorationRole):
            shown = model.data(model.index(0, column), role)
            if (column, role) == (SHAPE, Qt.DecorationRole):
                assert shown is None


def test_a_stamp_of_any_size_can_be_shown(qapp):
    """The shape is scaled to an icon, which divides by its size."""
    drawn = 0
    for trace in Series.getDefaultPaletteTraces():
        points = trace.points
        for exponent in range(-200, 300, 3):
            trace.points = [(x * 10.0 ** exponent, y * 10.0 ** exponent) for x, y in points]
            model = PaletteModel((trace,))
            assert model.data(model.index(0, RADIUS), Qt.DisplayRole) is not None
            drawn += model.data(model.index(0, SHAPE), Qt.DecorationRole) is not None
    assert drawn > 0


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
    points = [t.points for t in real_series.palette_traces[real_series.palette_index[0]]]

    def steps(dialog):
        _type(dialog, 1, NAME, "sp1")
        _type(dialog, 1, TAGS, "spine")
        _select(dialog, 1, NAME, 3, RADIUS)
        dialog.fill_act.trigger()
        assert "Shape and Stamp Radius did not change" in dialog.message.text()

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    assert [t.name for t in rows[1:4]] == ["sp1", "sp2", "sp3"]
    for column in (COLOR, TAGS, FILL_MODE, FILL_CONDITION):
        assert len({cellText(t, column) for t in rows[1:4]}) == 1, COLUMNS[column]
    assert rows[2].tags == {"spine"} and rows[2].tags is not rows[1].tags
    assert [t.points for t in rows] == points


def test_copy_rows_and_paste_them_lower(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, TAGS, "axon, spine")
        _type(dialog, 1, NAME, "second")
        _select(dialog, 0, NAME, 1, RADIUS)
        QTest.keyClick(dialog.currentTable(), Qt.Key_C, Qt.ControlModifier)
        _select(dialog, 6, NAME)
        QTest.keyClick(dialog.currentTable(), Qt.Key_V, Qt.ControlModifier)
        assert "Shape and Stamp Radius did not change" in dialog.message.text()
        assert dialog.undo_stack.count() == 3

    old = real_series.palette_traces[real_series.palette_index[0]]
    old[0].points = list(SQUARE)
    points = [t.points for t in old]
    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    for source, copy in ((0, 6), (1, 7)):
        for column in range(len(COLUMNS)):
            if column not in LOCKED:
                assert cellText(rows[copy], column) == cellText(rows[source], column)
        assert rows[copy] is not rows[source]
    assert [t.points for t in rows] == points


def test_a_paste_with_the_same_shape_says_nothing(real_series, edit_palettes):
    def steps(dialog):
        _select(dialog, 0, NAME, 0, RADIUS)
        dialog.copy_act.trigger()
        dialog.paste_act.trigger()
        assert not dialog.message.text().strip()
        assert not dialog.undo_act.isEnabled()

    assert edit_palettes(steps)


@pytest.mark.parametrize("column", LOCKED)
def test_shape_and_stamp_radius_are_not_edited_here(real_series, edit_palettes, column):
    def steps(dialog):
        table = dialog.currentTable()
        index = table.model().index(0, column)
        hint = "Right-click a palette button"
        assert not index.flags() & Qt.ItemIsEditable
        assert hint in index.data(Qt.ToolTipRole)
        _select(dialog, 0, column)
        QTest.keyClick(table, Qt.Key_Return)
        assert hint in dialog.message.text()
        dialog.say("")
        at = table.visualRect(index).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=at)
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=at)
        assert hint in dialog.message.text()
        QTest.keyClicks(table, "5")
        assert table.delegate.open_editor is None
        dialog.say("")
        QGuiApplication.clipboard().setText("0 0; 1 0; 1 1" if column == SHAPE else "0.5")
        dialog.paste_act.trigger()
        assert hint in dialog.message.text()
        dialog.say("")
        _select(dialog, 0, column, 1)
        dialog.fill_act.trigger()
        assert hint in dialog.message.text()
        assert not dialog.undo_act.isEnabled()

    palettes = real_series.palette_traces
    palettes[real_series.palette_index[0]][1].points = [(x / 9, y) for x, y in SQUARE]
    before = _rows(real_series)
    # and the click on OK closes at once
    assert edit_palettes(steps)
    assert real_series.palette_traces is palettes
    assert _rows(real_series) == before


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
    ("a\n ", 0, NAME, "Row 2, Name"),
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


def test_a_fill_that_a_row_cannot_hold_names_its_cell(real_series, edit_palettes):
    real_series.palette_traces[real_series.palette_index[0]][0].name = ""

    def steps(dialog):
        rows = dialog.currentPalette().rows
        _select(dialog, 0, NAME, 2)
        dialog.fill_act.trigger()
        assert dialog.message.text() == (
            "Row 2, Name: A button needs a name. Nothing was filled.")
        assert dialog.currentPalette().rows == rows
        assert not dialog.undo_act.isEnabled()

    assert edit_palettes(steps)


def test_a_stamp_with_no_shape_is_shown_and_kept(real_series, edit_palettes):
    rows = real_series.palette_traces[real_series.palette_index[0]]
    for trace, points in zip(rows, NO_SHAPE[1:4]):
        trace.points = points

    def steps(dialog):
        dialog.grab()
        _type(dialog, 0, NAME, "kept")

    assert edit_palettes(steps)
    rows = real_series.palette_traces[real_series.palette_index[0]]
    assert rows[0].name == "kept"
    assert [t.points for t in rows[:3]] == NO_SHAPE[1:4]


def test_saved_buttons_keep_their_shape_and_size(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, NAME, "d10_plen_01")
        _select(dialog, 0, NAME, 5, RADIUS)
        dialog.fill_act.trigger()
        dialog.copy_act.trigger()
        _select(dialog, 8, NAME)
        dialog.paste_act.trigger()

    name, path = real_series.palette_index[0], real_series.jser_fp
    for row in (1, 8):  # a radius unlike the one copied onto it
        real_series.palette_traces[name][row].resize(0.2)
    before = [t.getList()[1:3] for t in real_series.palette_traces[name]]
    assert edit_palettes(steps)
    real_series.save()
    real_series.saveJser()
    reopened = Series.openJser(str(shutil.copy(path, path + ".copy.jser")))
    try:
        rows = reopened.palette_traces[name]
        assert [t.name for t in rows[8:14]] == [f"d10_plen_0{i}" for i in range(1, 7)]
        assert [t.getList()[1:3] for t in rows] == before
    finally:
        reopened.close()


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
        _type(dialog, 0, NAME, " ", key=None)
        QTest.mouseClick(
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.LeftButton)
        assert dialog.isVisible()
        assert "needs a name" in dialog.message.text()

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
        _type(dialog, 0, NAME, " ", key=None)
        bar = dialog.tab_widget.tabBar()
        QTest.mouseClick(bar, Qt.LeftButton, pos=bar.tabRect(1).center())
        QApplication.processEvents()
        assert dialog.currentPalette().name == "second"
        assert "needs a name" in dialog.message.text()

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
    ("add buttons", ["open_01"]),
    ("remove buttons", ["d2"]),
    ("duplicate", ["open_01"]),
    ("move", ["open_01"]),
])
def test_a_command_takes_the_text_in_an_open_cell_first(
    real_series, edit_palettes, monkeypatch, command, landed
):
    name = real_series.palette_index[0]
    real_series.palette_traces["other"] = Series.getDefaultPaletteTraces()
    real_series.palette_traces[name][1].name = "d2"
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
            "add buttons": dialog.add_act.trigger,
            "remove buttons": dialog.remove_act.trigger,
            "duplicate": lambda: dialog.duplicatePalette(dialog.tab_widget.currentIndex()),
            "move": lambda: dialog.movePalette(other, 0),
        }[command]()
        # read here: OK takes an open cell too
        steps_taken.append(dialog.undo_stack.count())
        if command in ("add", "duplicate"):
            # the cell's own step comes before it, not after
            assert dialog.undo_stack.undoText() == f"{command.capitalize()} palette"
        steps_taken.extend(p.rows[0].name for p in dialog.palettes if p.key == first)

    edit_palettes(steps)
    # first_01 and open_01 are a step each, and the commands that change something add one
    count = 2 if command in ("undo", "copy", "fill") else 3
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
        _type(dialog, 0, NAME, " ")
        assert "needs a name" in dialog.message.text()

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


def test_a_color_cell_uses_its_dialog(real_series, edit_palettes, monkeypatch):
    from PyReconstruct.modules.gui.dialog import palette_table

    def pick(button):
        button.picked = True
        button.setColor((7, 8, 9))
    monkeypatch.setattr(palette_table.ColorButton, "selectColor", pick)

    def steps(dialog):
        table = dialog.currentTable()
        table.setCurrentIndex(table.model().index(0, COLOR))
        QTest.keyClick(table, Qt.Key_Return)

    assert edit_palettes(steps)
    assert real_series.palette_traces[real_series.palette_index[0]][0].color == (7, 8, 9)


# ---------------------------------------------------------------------------
# add and remove buttons
# ---------------------------------------------------------------------------

def test_add_buttons_below_the_selection_and_undo(real_series, edit_palettes):
    before = _names(real_series)
    seen = []

    def steps(dialog):
        _select(dialog, 1, NAME, 2, NAME)
        dialog.add_act.trigger()
        # the new rows are selected, ready to fill down
        seen.append(dialog.currentTable().selectedRows())
        dialog.undo_act.trigger()
        seen.append(len(dialog.currentPalette().rows))
        dialog.redo_act.trigger()

    edit_palettes(steps)
    assert seen == [[3, 4], len(before)]
    assert _names(real_series) == before[:3] + before[1:3] + before[3:]


def test_an_added_button_is_its_own_trace(real_series, edit_palettes):
    def steps(dialog):
        _select(dialog, 0, NAME)
        dialog.add_act.trigger()

    edit_palettes(steps)
    first, second = real_series.palette_traces[real_series.palette_index[0]][:2]
    assert first.getList() == second.getList()
    assert first is not second and first.points is not second.points
    assert first.tags is not second.tags


def test_added_buttons_can_be_numbered_in_one_go(real_series, edit_palettes):
    def steps(dialog):
        _type(dialog, 0, NAME, "d10_plen_01")
        for last in (0, 1):
            _select(dialog, 0, NAME, last, NAME)
            dialog.add_act.trigger()
        _select(dialog, 0, NAME, 3, NAME)
        dialog.fill_act.trigger()

    edit_palettes(steps)
    assert _names(real_series)[:4] == [f"d10_plen_0{n}" for n in (1, 2, 3, 4)]


def test_remove_every_selected_row_with_a_gap(real_series, edit_palettes):
    before = _names(real_series)

    def steps(dialog):
        _select(dialog, 0, NAME)
        table = dialog.currentTable()
        table.selectionModel().select(
            table.model().index(3, RADIUS), QItemSelectionModel.Select
        )
        dialog.remove_act.trigger()

    edit_palettes(steps)
    assert _names(real_series) == before[1:3] + before[4:]


def test_the_last_buttons_cannot_all_go(real_series, edit_palettes):
    before = _rows(real_series)
    said = []

    def steps(dialog):
        dialog.currentTable().selectAll()
        dialog.remove_act.trigger()
        said.append(dialog.message.text())

    edit_palettes(steps)
    assert "at least one" in said[0]
    assert _rows(real_series) == before


@pytest.mark.parametrize("place, removed, now", [
    (5, [0, 1], 3),     # buttons before it went: it moves up
    (5, [7], 5),        # one after it: it stays
    (5, [5], 5),        # it went: the next one takes its place
    (19, [18, 19], 17), # it was the last: the new last one
])
def test_the_selected_button_stays_selected(
    real_series, edit_palettes, place, removed, now
):
    real_series.palette_index[1] = place

    def steps(dialog):
        _select(dialog, removed[0], NAME, removed[-1], NAME)
        dialog.remove_act.trigger()

    edit_palettes(steps)
    assert real_series.palette_index[1] == now


def test_added_buttons_count_when_the_selected_one_goes(real_series, edit_palettes):
    real_series.palette_index[1] = 5
    after = _names(real_series)[6]

    def steps(dialog):
        _select(dialog, 0, NAME, 1, NAME)
        dialog.add_act.trigger()
        _select(dialog, 7, NAME)
        dialog.remove_act.trigger()

    edit_palettes(steps)
    assert real_series.palette_index[1] == 7
    assert _names(real_series)[7] == after


def test_a_new_copy_can_take_the_place_of_the_selected_button(real_series, edit_palettes):
    """It is the next button in the table, also after undo and redo."""
    real_series.palette_index[1] = 5

    def steps(dialog):
        _select(dialog, 5, NAME)
        dialog.add_act.trigger()
        _type(dialog, 6, NAME, "replacement")
        _select(dialog, 5, NAME)
        dialog.remove_act.trigger()
        dialog.undo_act.trigger()
        assert dialog.currentPalette().selected == 5
        assert dialog.currentPalette().rows[5].name != "replacement"
        dialog.redo_act.trigger()

    edit_palettes(steps)
    assert real_series.palette_index[1] == 5
    assert _names(real_series)[5] == "replacement"


def test_an_added_button_above_moves_the_selected_one(real_series, edit_palettes):
    real_series.palette_index[1] = 5
    edit_palettes(lambda dialog: (_select(dialog, 0, NAME), dialog.add_act.trigger()))
    assert real_series.palette_index[1] == 6


def test_a_dev_build_says_which_buttons_it_leaves_off(
    real_series, edit_palettes, monkeypatch
):
    name = real_series.palette_index[0]
    real_series.palette_traces[name] += Series.getDefaultPaletteTraces()[:10]
    monkeypatch.setattr(build_flavor, "is_dev_build", lambda: True)
    said = []

    def steps(dialog):
        said.append(dialog.message.text())
        _select(dialog, 20, NAME, 29, NAME)
        dialog.remove_act.trigger()
        said.append(dialog.message.text())

    edit_palettes(steps)
    assert said[0].startswith("Buttons 21 to 30 are copies of the default buttons")
    assert said[1] == " "
    assert len(_names(real_series)) == 20


def test_a_dev_build_can_remove_the_first_palette(
    real_series, edit_palettes, monkeypatch
):
    first = real_series.palette_index[0]
    for name in ("second", "third"):
        real_series.palette_traces[name] = Series.getDefaultPaletteTraces()
    monkeypatch.setattr(build_flavor, "is_dev_build", lambda: True)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: QMessageBox.Ok)
    edit_palettes(lambda dialog: dialog.removePalette(0))
    assert list(real_series.palette_traces) == ["second", "third"]
    assert first not in real_series.palette_traces


def test_the_editor_shows_the_rows_a_dev_build_hides(real_series, qtbot):
    name = real_series.palette_index[0]
    real_series.palette_traces[name] += Series.getDefaultPaletteTraces()
    dialog = TracePaletteDialog(None, real_series)
    qtbot.addWidget(dialog)
    assert dialog.currentTable().model().rowCount() == 40


# ---------------------------------------------------------------------------
# the tab menu and dragging a tab
# ---------------------------------------------------------------------------

@pytest.fixture
def three_palettes(real_series):
    """Palettes a, b and c, with b current. Their first names are a, b, c."""
    real_series.palette_traces = {
        name: [_button(name), _button("x")] for name in "abc"
    }
    real_series.palette_index = ["b", 0]
    return real_series


def _pick(dialog, index, text):
    """Click an entry in a tab's menu."""
    act, = [a for a in dialog.tabMenu(index).actions() if a.text() == text]
    assert act.isEnabled()
    act.trigger()


def _first_names(series):
    return {name: rows[0].name for name, rows in series.palette_traces.items()}


@pytest.mark.parametrize("index, off", [
    (0, ["Move left"]), (1, []), (2, ["Move right"]),
])
def test_a_tab_menu_offers_what_its_tab_can_do(three_palettes, edit_palettes, index, off):
    seen = []
    edit_palettes(lambda dialog: seen.extend(
        a.text() for a in dialog.tabMenu(index).actions()
        if a.text() and not a.isEnabled()
    ))
    assert seen == off


def test_the_only_palette_cannot_be_deleted(real_series, edit_palettes):
    seen = []
    edit_palettes(lambda dialog: seen.extend(
        a.isEnabled() for a in dialog.tabMenu(0).actions() if a.text() == "Delete..."
    ))
    assert seen == [False]


def test_move_a_palette_from_its_menu(three_palettes, edit_palettes):
    fronts = []

    def steps(dialog):
        _pick(dialog, 0, "Move right")
        # the tab the user was on stays in front
        fronts.append(dialog.currentPalette().name)
        _pick(dialog, 2, "Move left")

    edit_palettes(steps)
    assert fronts == ["b"]
    assert list(three_palettes.palette_traces) == ["b", "c", "a"]
    assert _first_names(three_palettes) == {"a": "a", "b": "b", "c": "c"}
    assert three_palettes.palette_index == ["b", 0]


def test_the_menu_deletes_its_own_tab(three_palettes, edit_palettes, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: QMessageBox.Ok)
    edit_palettes(lambda dialog: _pick(dialog, 2, "Delete..."))
    assert list(three_palettes.palette_traces) == ["a", "b"]


def test_duplicate_a_palette(three_palettes, edit_palettes, monkeypatch):
    three_palettes.palette_traces["a"][0].obj_defaults = {"groups": ["axons"]}
    three_palettes.palette_traces["a-1"] = [_button("taken")]
    offered = []

    def getText(*args, text=""):
        offered.append(text)
        return text, True

    monkeypatch.setattr(QInputDialog, "getText", getText)

    def steps(dialog):
        _pick(dialog, 0, "Duplicate...")
        _type(dialog, 0, NAME, "changed")  # the copy is in front

    edit_palettes(steps)
    assert offered == ["a-2"]
    assert list(three_palettes.palette_traces) == ["a", "a-2", "b", "c", "a-1"]
    old, new = (three_palettes.palette_traces[n] for n in ("a", "a-2"))
    assert (old[0].name, new[0].name) == ("a", "changed")
    assert new[0].obj_defaults == {"groups": ["axons"]}
    assert old[1].getList() == new[1].getList()
    assert old[1] is not new[1] and old[1].points is not new[1].points
    assert three_palettes.paletteToken("a") != three_palettes.paletteToken("a-2")


def _drag(dialog, index, to, midway=None, back=False, release=True):
    """Drag a tab to another's place, or out and `back`. Call `midway` when it
    is there."""
    bar = dialog.tab_widget.tabBar()
    start, end = bar.tabRect(index).center(), bar.tabRect(to).center()
    order = _shown_order(dialog)
    QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, start)
    for step in range(1, 21):
        QTest.mouseMove(bar, start + (end - start) * step / 20)
    assert (_shown_order(dialog), bar.target) == (order, to)
    if midway:
        midway()
    if back:
        QTest.mouseMove(bar, start)
    if release:
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, start if back else end)


def _shown_order(dialog):
    tabs = dialog.tab_widget
    order = [tabs.tabText(i) for i in range(tabs.count())]
    assert order == [p.name for p in dialog.palettes]
    return "".join(order)


def _steps(dialog):
    stack = dialog.undo_stack
    return [stack.text(i) for i in range(stack.count())]


@pytest.mark.parametrize("index, to, order", [
    (0, 2, "bca"), (0, 1, "bac"), (1, 0, "bac"), (2, 0, "cab"),
])
def test_drag_a_tab_and_undo_once(three_palettes, edit_palettes, index, to, order):
    seen = []

    def steps(dialog):
        _drag(dialog, index, to)
        seen.append(_shown_order(dialog))
        assert dialog.currentPalette().name == "abc"[index]
        dialog.undo_act.trigger()
        seen.append(_shown_order(dialog))
        assert not dialog.undo_act.isEnabled()
        dialog.redo_act.trigger()
        _type(dialog, 0, NAME, "changed")

    edit_palettes(steps)
    assert seen == [order, "abc"]
    assert list(three_palettes.getDict()["palette_traces"]) == list(order)
    assert _first_names(three_palettes) == {
        name: "changed" if name == "abc"[index] else name for name in "abc"
    }


@pytest.mark.parametrize("x, order", [(-500, "bac"), (5000, "acb")])
def test_a_drop_past_the_tabs_goes_to_that_end(three_palettes, edit_palettes, x, order):
    seen = []

    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        start = bar.tabRect(1).center()
        QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(bar, QPoint(x, start.y() + 40))
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, QPoint(x, start.y() + 40))
        seen.append(_shown_order(dialog))

    edit_palettes(steps)
    assert seen == [order]


def test_a_click_a_shake_and_a_drag_back_are_no_move(three_palettes, edit_palettes):
    """The step left to redo stays."""
    redo = []

    def steps(dialog):
        _pick(dialog, 0, "Move right")
        dialog.undo_act.trigger()
        bar = dialog.tab_widget.tabBar()
        QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, bar.tabRect(0).center())
        # over the edge of the next tab, by less than a drag
        edge = bar.tabRect(0).topRight() + QPoint(0, 5)
        QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, edge)
        QTest.mouseMove(bar, edge + QPoint(3, 0))
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, edge + QPoint(3, 0))
        # far enough for a drag, but on its own tab
        left, right = (bar.tabRect(0).center() + QPoint(x, 0) for x in (-15, 15))
        QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, left)
        QTest.mouseMove(bar, right)
        assert bar.target is None
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, right)
        _drag(dialog, 0, 2, back=True)
        redo.append(dialog.redo_act.isEnabled())
        dialog.redo_act.trigger()
        redo.append(_shown_order(dialog))

    edit_palettes(steps)
    assert redo == [True, "bac"]


def test_two_quick_drags_are_two_steps(three_palettes, edit_palettes):
    """No event is handled between them."""
    seen = []

    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, bar.tabRect(0).center())
        _drag(dialog, 0, 2)
        _drag(dialog, 0, 1)
        for _ in range(2):
            seen.append(_shown_order(dialog))
            dialog.undo_act.trigger()
        seen.append(_shown_order(dialog))

    edit_palettes(steps)
    assert seen == ["cba", "bca", "abc"]


def test_a_drag_can_start_with_a_double_click(three_palettes, edit_palettes):
    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        start, end = (bar.tabRect(i).center() for i in (0, 2))
        QTest.mouseClick(bar, Qt.LeftButton, Qt.NoModifier, start)
        # the second press of a double click has its own kind of event
        QApplication.sendEvent(bar, QMouseEvent(
            QEvent.MouseButtonDblClick, start.toPointF(), bar.mapToGlobal(start).toPointF(),
            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, end)

    edit_palettes(steps)
    assert list(three_palettes.palette_traces) == ["b", "c", "a"]


# what can be started from the keyboard while the mouse holds tab a: the step
# it takes, and the order after the drop
@pytest.mark.parametrize("command, step, order", [
    (lambda d: d.copy_act.trigger(), None, "bca"),
    (lambda d: d.paste_act.trigger(), "Paste", "bca"),
    (lambda d: d.fill_act.trigger(), "Fill down", "bca"),
    (lambda d: d.add_act.trigger(), "Add buttons", "bca"),
    (lambda d: d.remove_act.trigger(), "Remove buttons", "bca"),
    (lambda d: d.renamePalette(0), "Rename palette", "bcn"),
    # the tabs changed: the drag ends
    (lambda d: d.addPalette(), "Add palette", "abcn"),
    (lambda d: d.duplicatePalette(0), "Duplicate palette", "anbc"),
    (lambda d: d.movePalette(0, 1), "Move palette", "bac"),
    (lambda d: d.removePalette(0), "Delete palette", "bc"),
])
def test_a_command_in_a_drag_is_a_step_of_its_own(
    three_palettes, edit_palettes, monkeypatch, command, step, order
):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("n", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: QMessageBox.Ok)
    seen, copied = [], []

    def steps(dialog):
        dialog.tab_widget.setCurrentIndex(0)
        _select(dialog, 0, NAME, 1 if step == "Fill down" else 0)
        QGuiApplication.clipboard().setText("pasted")
        _drag(dialog, 0, 2, lambda: (
            command(dialog), copied.append(QGuiApplication.clipboard().text().strip())))
        seen.append(_shown_order(dialog))
        moved = ["Move palette"] if order in ("bca", "bcn") else []
        assert _steps(dialog) == [s for s in (step, *moved) if s]
        while dialog.undo_act.isEnabled():
            dialog.undo_act.trigger()
        seen.append(_shown_order(dialog))

    edit_palettes(steps)
    assert seen == [order, "abc"]
    assert copied == ["pasted" if step else "a"]  # Copy alone makes no step


def test_undo_in_a_drag_ends_it_when_the_tabs_change(three_palettes, edit_palettes):
    """The held tab may be the one that goes."""
    seen = []

    def steps(dialog):
        dialog.duplicatePalette(0)
        _drag(dialog, 1, 3, dialog.undo_act.trigger)
        seen.extend((_shown_order(dialog), dialog.redo_act.isEnabled()))
        _type(dialog, 0, NAME, "changed")
        _drag(dialog, 0, 2, dialog.undo_act.trigger)
        seen.extend((_shown_order(dialog), _steps(dialog)))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(QInputDialog, "getText", lambda *a, **k: ("n", True))
        edit_palettes(steps)
    assert seen == ["abc", True, "bca", ["Move palette"]]


def test_enter_in_an_open_cell_during_a_drag(three_palettes, edit_palettes):
    seen = []

    def steps(dialog):
        dialog.tab_widget.setCurrentIndex(0)
        _type(dialog, 0, NAME, "typed", key=None)
        _drag(dialog, 0, 2, lambda: QTest.keyClick(QApplication.focusWidget(), Qt.Key_Return))
        seen.extend((_shown_order(dialog), _steps(dialog)))
        dialog.undo_act.trigger()
        seen.append(_shown_order(dialog))

    edit_palettes(steps)
    assert seen == ["bca", ["Edit Name", "Move palette"], "abc"]
    assert _first_names(three_palettes) == {"a": "typed", "b": "b", "c": "c"}


def test_a_drop_takes_the_text_in_an_open_cell_first(three_palettes, edit_palettes):
    seen = []

    def steps(dialog):
        dialog.tab_widget.setCurrentIndex(0)
        _type(dialog, 0, NAME, "typed", key=None)
        _drag(dialog, 0, 2)
        seen.extend(_steps(dialog))

    edit_palettes(steps)
    assert seen == ["Edit Name", "Move palette"]
    assert _first_names(three_palettes) == {"b": "b", "c": "c", "a": "typed"}


def test_a_refused_cell_stops_the_drop(three_palettes, edit_palettes):
    def steps(dialog):
        dialog.tab_widget.setCurrentIndex(0)
        _type(dialog, 0, NAME, " ", key=None)
        _drag(dialog, 0, 2)
        assert not _steps(dialog)
        assert dialog.message.text().startswith("A button needs a name.")
        assert dialog.tab_widget.tabBar().target is None

    edit_palettes(steps)
    assert _first_names(three_palettes) == {"a": "a", "b": "b", "c": "c"}


def test_the_mouse_can_leave_the_tabs_in_a_drag(three_palettes, edit_palettes):
    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        at = bar.tabRect(2).center().toPointF()
        _drag(dialog, 0, 2, lambda: QApplication.sendEvent(bar, QEnterEvent(at, at, at)))

    edit_palettes(steps)
    assert list(three_palettes.palette_traces) == ["b", "c", "a"]


@pytest.mark.parametrize("cause", ["menu", "release elsewhere", "another window"])
def test_a_drag_that_is_broken_off_changes_nothing(
    three_palettes, edit_palettes, qtbot, cause
):
    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        _drag(dialog, 0, 2, release=False)
        if cause == "menu":
            dialog.openTabMenu(bar.tabRect(0).center())
            menu = QApplication.activePopupWidget()
            QTest.mouseRelease(menu, Qt.LeftButton, Qt.NoModifier, QPoint(-10, -10))
            menu.close()
            # nothing waits for the mouse to come back
            assert not dialog.undo_act.isEnabled()
            _select(dialog, 0, NAME)
            dialog.copy_act.trigger()
            assert QGuiApplication.clipboard().text().strip() == "a"
            QTest.mouseMove(bar, bar.tabRect(1).center())
        elif cause == "release elsewhere":
            QTest.mouseRelease(dialog, Qt.LeftButton)
            at = bar.tabRect(1).center().toPointF()
            QApplication.sendEvent(bar, QEnterEvent(at, at, at))
        else:
            other = QDialog()
            qtbot.addWidget(other)
            other.show()
            other.activateWindow()
            QApplication.processEvents()
        assert bar.pressed is None and bar.target is None
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, bar.tabRect(2).center())
        assert not _steps(dialog)

    edit_palettes(steps)
    assert list(three_palettes.palette_traces) == ["a", "b", "c"]


@pytest.mark.parametrize("ok", [True, False])
def test_closing_the_dialog_in_a_drag_leaves_the_order(three_palettes, qtbot, ok):
    dialog = TracePaletteDialog(None, three_palettes)
    qtbot.addWidget(dialog)

    def steps():
        try:
            _drag(dialog, 0, 2, dialog.accept if ok else dialog.reject)
        finally:
            dialog.hide()  # or a failed check would leave the dialog open

    QTimer.singleShot(0, steps)
    assert dialog.exec()[1] == ok
    assert list(three_palettes.palette_traces) == ["a", "b", "c"]


def test_the_right_button_leaves_a_drag_alone(three_palettes, edit_palettes):
    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        _drag(dialog, 0, 2, lambda: QTest.mouseClick(
            bar, Qt.RightButton, Qt.NoModifier, bar.tabRect(1).center()))
        assert _steps(dialog) == ["Move palette"]

    edit_palettes(steps)
    assert list(three_palettes.palette_traces) == ["b", "c", "a"]


def test_a_dropped_tab_comes_to_the_front(three_palettes, edit_palettes):
    def steps(dialog):
        # as on macOS, where a press leaves another tab in front
        _drag(dialog, 0, 2, lambda: dialog.tab_widget.setCurrentIndex(1))
        assert dialog.currentPalette().name == "a"

    edit_palettes(steps)
    assert three_palettes.palette_index[0] == "a"


def _line(bar):
    """The columns of the bar that the line of a drag covers."""
    shown, held = bar.grab().toImage(), bar.pressed
    bar.pressed = None
    plain, bar.pressed = bar.grab().toImage(), held
    scale = shown.devicePixelRatio()
    return sorted({int(x / scale) for x in range(shown.width()) if any(
        shown.pixel(x, y) != plain.pixel(x, y) for y in range(8, 12))})


def test_a_line_shows_where_a_tab_will_go(three_palettes, edit_palettes):
    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        for index, to in ((1, 2), (1, 0)):
            dialog.tab_widget.setCurrentIndex(1)
            before = bar.grab().toImage()
            lines = []
            _drag(dialog, index, to, lambda: lines.extend(_line(bar)), back=True)
            rect = bar.tabRect(to)
            x = rect.right() - 2 if to > index else rect.left()
            assert lines == [x, x + 1, x + 2]
        assert bar.grab().toImage() == before

    edit_palettes(steps)


def _wheel(dialog, at):
    bar = dialog.tab_widget.tabBar()
    QApplication.sendEvent(bar, QWheelEvent(
        at.toPointF(), bar.mapToGlobal(at).toPointF(), QPoint(), QPoint(0, -120),
        Qt.LeftButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def _arrows(dialog):
    """The scroll arrows of the tabs, left and right."""
    arrows = dialog.tab_widget.tabBar().findChildren(QToolButton)
    assert all(b.isVisible() for b in arrows)
    return sorted(arrows, key=lambda b: b.x())


# more tabs than fit, tab 15 in front and last in view: the tab to drag, where
# the mouse goes, from the left edge of the bar or, if `right`, from its right
# edge, and what then moves the tabs under the still mouse
@pytest.mark.parametrize("index, right, x, then", [
    (12, False, 150, None),
    (12, False, -20, None),
    (12, False, -5000, None),
    (12, True, -10, None),  # the arrows
    (12, True, -25, None),
    (12, True, 20, None),
    (12, True, 5000, None),
    (15, False, 150, _wheel),
    (15, False, 150, lambda d, at: _arrows(d)[0].click()),
    (15, False, 150, lambda d, at: _arrows(d)[1].click()),
    (15, False, 150, lambda d, at: d.tab_widget.setCurrentIndex(0)),
    (15, True, 5000, lambda d, at: d.tab_widget.setCurrentIndex(29)),
    (15, False, 150, lambda d, at: d.resize(d.width() - 200, d.height())),
    (12, True, 5000, lambda d, at: d.resize(d.width() - 200, d.height())),
    (12, True, 20, lambda d, at: d.resize(d.width() + 200, d.height())),
])
def test_a_tab_lands_at_the_line_when_the_tabs_scroll(
    real_series, edit_palettes, index, right, x, then
):
    names = [f"tab-{i:02}" for i in range(30)]
    real_series.palette_traces = {name: [_button()] for name in names}
    real_series.palette_index = ["tab-15", 0]

    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        start = bar.tabRect(index).center()
        end = QPoint(x + bar.width() * right, start.y())
        QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(bar, end)
        if then:
            before = _line(bar), bar.target
            then(dialog, end)
            QApplication.processEvents()
            assert before != (_line(bar), bar.target)
        line = _line(bar)
        assert len(line) == 3
        assert 0 <= line[0] and line[-1] < _arrows(dialog)[0].x()
        to = bar.tabAt(QPoint(line[1], start.y()))
        QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, end)
        order = names[:index] + names[index + 1:]
        order.insert(to, names[index])
        assert [p.name for p in dialog.palettes] == order != names
        assert _steps(dialog) == ["Move palette"]
        dialog.undo_act.trigger()
        assert [p.name for p in dialog.palettes] == names

    edit_palettes(steps)


def test_no_line_no_move_for_the_last_tab_in_view(real_series, edit_palettes):
    """The tabs after it are out of view."""
    real_series.palette_traces = {f"tab-{i:02}": [_button()] for i in range(30)}
    real_series.palette_index = ["tab-15", 0]

    def steps(dialog):
        bar = dialog.tab_widget.tabBar()
        start = bar.tabRect(15).center()
        for x in (bar.width() - 10, bar.width() + 20, bar.width() + 5000):
            end = QPoint(x, start.y())
            QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(bar, end)
            assert not _line(bar)
            QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier, end)
        assert not _steps(dialog)

    edit_palettes(steps)


def test_a_tab_menu_goes_when_it_closes(three_palettes, edit_palettes):
    left = []

    def steps(dialog):
        dialog.openTabMenu(dialog.tab_widget.tabBar().tabRect(0).center())
        QApplication.activePopupWidget().close()
        QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        left.extend(dialog.findChildren(QMenu))

    edit_palettes(steps)
    assert not left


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


def _edit_in_window(mw, monkeypatch, steps):
    def exec_(dialog):
        steps(dialog)
        dialog.accept()
        return dialog.result()

    with monkeypatch.context() as m:
        m.setattr(QDialog, "exec", exec_)
        mw.mouse_palette.modifyAllPaletteButtons()


def _keep_buttons(count):
    def steps(dialog):
        last = len(dialog.currentPalette().rows) - 1
        _select(dialog, count, NAME, last, NAME)
        dialog.remove_act.trigger()
    return steps


def test_a_short_palette_in_the_window(main_window, monkeypatch):
    """Number keys past its end do nothing, and a reset fills it again."""
    mw = main_window
    mw.mouse_palette.activatePaletteButton(1)
    _edit_in_window(mw, monkeypatch, _keep_buttons(3))
    assert len(mw.mouse_palette.palette_buttons) == 3

    mw.mouse_palette.activatePaletteButton(7)
    mw.mouse_palette.modifyPaletteButton(7)
    assert mw.series.palette_index[1] == 1
    assert [b.isChecked() for b in mw.mouse_palette.palette_buttons] == [False, True, False]

    mw.mouse_palette.resetPalette()
    default = Series.getDefaultPaletteTraces()
    assert len(mw.mouse_palette.palette_buttons) == len(default)
    assert _names(mw.series) == [t.name for t in default]
    assert mw.field.tracing_trace.name == default[1].name


def test_undo_of_a_column_edit_finds_the_moved_button(main_window, monkeypatch):
    """It is recorded by place, and adding or removing buttons moves them."""
    mw = main_window
    series, states = mw.series, mw.field.series_states
    token = series.paletteToken(series.palette_index[0])
    states.addState()
    states.recordPaletteChanges([(token, 2, "a", "b"), (token, 4, "c", "d")])

    def steps(dialog):
        _select(dialog, 4, NAME)
        dialog.remove_act.trigger()
        _select(dialog, 0, NAME, 1, NAME)
        dialog.add_act.trigger()

    _edit_in_window(mw, monkeypatch, steps)
    assert states.undos[-1].palette_changes == [(token, 4, "a", "b")]


def _column_values(series):
    """The custom column values of each button, or None."""
    return [
        (t.obj_defaults or {}).get("user_columns")
        for t in series.palette_traces[series.palette_index[0]]
    ]


def _column_edit(mw, edit):
    """A custom column edit as the object list makes it."""
    states = mw.field.series_states
    states.addState()
    edit(mw.series)
    states.recordPaletteChanges(mw.series.palette_column_changes)


def _rename_stage(series):
    series.editUserCol("Stage", "Phase", ["draft"], log_event=False)


def _remove_stage(series):
    series.removeUserCol("Stage", log_event=False)


@pytest.fixture
def stage_window(main_window, local_series_settings):
    """The main window with a custom column whose value button 3 holds."""
    local_series_settings(main_window)
    series = main_window.series
    main_window.mouse_palette.activatePaletteButton(2)
    series.addUserCol("Stage", ["draft"], log_event=False)
    series.palette_traces[series.palette_index[0]][2].obj_defaults = {
        "user_columns": {"Stage": "draft"}}
    return main_window


def _copy_button(row, keep=True):
    """Copy a button, and a copy of that copy; then maybe remove the button."""
    def steps(dialog):
        for r in (row, row + 1):
            _select(dialog, r, NAME)
            dialog.add_act.trigger()
        if not keep:
            _select(dialog, row, NAME)
            dialog.remove_act.trigger()
    return steps


@pytest.mark.parametrize("keep", [True, False])
def test_undo_of_a_column_rename_reaches_a_copied_button(stage_window, monkeypatch, keep):
    """Or the copy kept a value for a column that is gone, and gave it to the
    objects of a later column with that name."""
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _rename_stage)
    _edit_in_window(mw, monkeypatch, _copy_button(2, keep))
    count = 3 if keep else 2

    for column, redo in (("Stage", False), ("Phase", True), ("Stage", False)):
        mw.field.seriesUndo(redo=redo)
        assert list(series.user_columns) == [column]
        values = _column_values(series)
        assert values[2:2 + count] == [{column: "draft"}] * count
        assert not any(values[:2] + values[2 + count:])
        assert mw.field.tracing_trace.obj_defaults == {"user_columns": {column: "draft"}}


@pytest.mark.parametrize("keep", [True, False])
def test_redo_of_a_column_removal_reaches_a_copied_button(stage_window, monkeypatch, keep):
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _remove_stage)
    mw.field.seriesUndo()
    _edit_in_window(mw, monkeypatch, _copy_button(2, keep))
    count = 3 if keep else 2

    mw.field.seriesUndo(redo=True)
    assert not any(_column_values(series))
    assert mw.field.tracing_trace.obj_defaults is None
    mw.field.seriesUndo()
    assert _column_values(series)[2:2 + count] == [{"Stage": "draft"}] * count


def test_a_copy_does_not_get_a_value_removed_before_it_was_made(stage_window, monkeypatch):
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _rename_stage)
    _column_edit(mw, lambda s: s.removeUserCol("Phase", log_event=False))
    _edit_in_window(mw, monkeypatch, _copy_button(2))

    for column, redo in (("Phase", False), ("Stage", False), ("Phase", True)):
        mw.field.seriesUndo(redo=redo)
        values = _column_values(series)
        assert values[2] == {column: "draft"}
        assert not any(values[:2] + values[3:])
    mw.field.seriesUndo(redo=True)
    assert not any(_column_values(series))


@pytest.mark.parametrize("edits", [
    [lambda s: s.editUserCol("Stage", "Phase", ["final"], log_event=False)],
    [_rename_stage, lambda s: s.editUserCol("Phase", "Phase", ["final"], log_event=False)],
], ids=["one edit", "two edits"])
def test_a_copy_without_the_value_gets_no_dropped_option(
    stage_window, monkeypatch, edits
):
    """The column was renamed and lost the option the button had. A copy that
    took over only the rename got the lost option when it was redone."""
    mw, series = stage_window, stage_window.series
    for edit in edits:
        _column_edit(mw, edit)
    _edit_in_window(mw, monkeypatch, _copy_button(2))
    for _ in edits:
        mw.field.seriesUndo()
    rows = series.palette_traces[series.palette_index[0]]
    assert _column_values(series)[2:5] == [{"Stage": "draft"}, None, None]

    rows[3].obj_defaults = {"user_columns": {"Stage": "draft"}}  # picked by hand
    for _ in edits:
        mw.field.seriesUndo(redo=True)
    assert series.user_columns == {"Phase": ["final"]}
    assert not any("Phase" in (values or {}) for values in _column_values(series))


def _set_values(series, places, values):
    """Set the custom column values of these buttons, as the user would."""
    rows = series.palette_traces[series.palette_index[0]]
    for place in places:
        rows[place].obj_defaults = {"user_columns": dict(values)} if values else None


@pytest.mark.parametrize("drops", [[["final"]], [["final", "draft"], ["final"]]],
                         ids=["one edit", "two edits"])
def test_a_copy_loses_a_dropped_option_on_redo(stage_window, monkeypatch, drops):
    """The option was dropped, offered again and picked before the copy was
    made. A redo of the drop left it on the copy, and in the saved file."""
    mw, series = stage_window, stage_window.series
    both = ["final", "draft"]
    for options in [*drops, both]:
        name, = series.user_columns
        _column_edit(mw, lambda s: s.editUserCol(name, "Phase", options, log_event=False))
    _set_values(series, [2], {"Phase": "draft"})
    _edit_in_window(mw, monkeypatch, _copy_button(2))

    def add_above(dialog):
        _select(dialog, 0, NAME)
        dialog.add_act.trigger()

    _edit_in_window(mw, monkeypatch, add_above)  # the three are now at 3 to 5
    _set_values(series, [3, 4, 5], {})
    for _ in [*drops, both]:
        mw.field.seriesUndo()
    assert _column_values(series)[4:6] == [None, None]
    _set_values(series, [3, 4, 5], {"Stage": "draft"})
    for _ in drops:
        mw.field.seriesUndo(redo=True)
    assert series.user_columns == {"Phase": ["final"]}
    assert not any(_column_values(series))

    # a copy that lost the value to the redo gets it back from the undo
    for _ in drops:
        mw.field.seriesUndo()
    assert _column_values(series)[3:6] == [{"Stage": "draft"}] * 3
    for _ in drops:
        mw.field.seriesUndo(redo=True)

    series.palette_traces[series.palette_index[0]][4].name = "from_the_copy"
    mw.seriesModified(True)
    mw.saveToJser()
    mw.openSeries(jser_fp=series.jser_fp)
    assert mw.series is not series
    series = mw.series
    assert not any(_column_values(series))
    series.editUserCol("Phase", "Phase", both, log_event=False)
    mw.mouse_palette.activatePaletteButton(4)
    mw.field.newTrace(
        _square(series), mw.field.tracing_trace,
        points_as_pix=False, reduce_points=False, log_event=False)
    assert "from_the_copy" in mw.field.section.contours
    assert not series.getAttr("from_the_copy", "user_columns")


def test_undo_does_not_bring_back_a_value_the_user_cleared(stage_window):
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _remove_stage)
    mw.field.seriesUndo()
    _set_values(series, [2], {})
    mw.field.seriesUndo(redo=True)
    mw.field.seriesUndo()
    assert series.user_columns == {"Stage": ["draft"]}
    assert not any(_column_values(series))


def test_undo_of_a_rename_takes_a_value_picked_since(stage_window):
    """Also when the redo before it found no value to rename."""
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _rename_stage)
    mw.field.seriesUndo()
    _set_values(series, [2], {})
    mw.field.seriesUndo(redo=True)
    _set_values(series, [2], {"Phase": "draft"})
    mw.field.seriesUndo()
    assert _column_values(series)[2] == {"Stage": "draft"}


def test_a_copy_that_replaces_another_button_keeps_its_own_history(
    stage_window, monkeypatch
):
    mw, series = stage_window, stage_window.series
    series.user_columns["Stage"] = ["draft", "final"]
    rows = series.palette_traces[series.palette_index[0]]
    rows[3].obj_defaults = {"user_columns": {"Stage": "final"}}
    _column_edit(mw, lambda s: s.editUserCol(
        "Stage", "Phase", ["draft", "final"], log_event=False))

    def steps(dialog):
        _select(dialog, 2, NAME)
        dialog.add_act.trigger()
        _select(dialog, 4, NAME)
        dialog.remove_act.trigger()

    _edit_in_window(mw, monkeypatch, steps)
    mw.field.seriesUndo()
    assert _column_values(series)[2:4] == [{"Stage": "draft"}] * 2


@pytest.mark.parametrize("undone", [0, 2])
def test_a_copy_follows_two_edits_of_its_value(stage_window, monkeypatch, undone):
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _rename_stage)
    _column_edit(mw, lambda s: s.editUserCol("Phase", "Level", ["draft"], log_event=False))
    for _ in range(undone):
        mw.field.seriesUndo()
    _edit_in_window(mw, monkeypatch, _copy_button(2))

    names = ["Stage", "Phase", "Level"]
    if not undone:
        for name in reversed(names[:2]):
            mw.field.seriesUndo()
            assert _column_values(series)[2:4] == [{name: "draft"}] * 2
    for name in names[1:]:
        mw.field.seriesUndo(redo=True)
        assert _column_values(series)[2:4] == [{name: "draft"}] * 2


@pytest.mark.parametrize("keep", [True, False])
def test_undo_and_redo_of_a_column_edit_reach_a_duplicated_palette(
    stage_window, monkeypatch, keep
):
    """Also when the palette it was copied from is deleted."""
    mw, series = stage_window, stage_window.series
    old = series.palette_index[0]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("twin", True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.Ok)
    _column_edit(mw, _rename_stage)

    def steps(dialog):
        index = dialog.tab_widget.currentIndex()
        dialog.duplicatePalette(index)
        _copy_button(2)(dialog)
        if not keep:
            dialog.removePalette(index)

    _edit_in_window(mw, monkeypatch, steps)
    assert series.palette_index[0] == "twin"
    assert (old in series.palette_traces) == keep

    for column, redo in (("Stage", False), ("Phase", True), ("Stage", False)):
        mw.field.seriesUndo(redo=redo)
        values = _column_values(series)
        assert values[2:5] == [{column: "draft"}] * 3
        assert not any(values[:2] + values[5:])
        if keep:
            assert series.palette_traces[old][2].obj_defaults == {
                "user_columns": {column: "draft"}}


def test_a_duplicated_palette_gets_no_dropped_option(stage_window, monkeypatch):
    mw, series = stage_window, stage_window.series
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("twin", True))
    _column_edit(mw, lambda s: s.editUserCol("Stage", "Phase", ["final"], log_event=False))
    _edit_in_window(mw, monkeypatch, lambda dialog: dialog.duplicatePalette(
        dialog.tab_widget.currentIndex()))
    mw.field.seriesUndo()
    assert series.palette_index[0] == "twin"
    assert not any(_column_values(series))

    series.palette_traces["twin"][2].obj_defaults = {
        "user_columns": {"Stage": "draft"}}
    mw.field.seriesUndo(redo=True)
    assert not any(_column_values(series))


def test_redo_of_a_column_removal_finds_the_moved_button(stage_window, monkeypatch):
    mw, series = stage_window, stage_window.series
    _column_edit(mw, _remove_stage)
    mw.field.seriesUndo()

    def steps(dialog):
        _select(dialog, 0, NAME)
        dialog.add_act.trigger()

    _edit_in_window(mw, monkeypatch, steps)
    assert _column_values(series)[3] == {"Stage": "draft"}
    mw.field.seriesUndo(redo=True)
    assert not any(_column_values(series))
    assert mw.field.tracing_trace.obj_defaults is None


@pytest.mark.parametrize("count", [3, 20, 22])
def test_undo_after_a_reset_leaves_the_default_buttons_alone(
    main_window, local_series_settings, monkeypatch, count
):
    """The value a column removal took goes back to a button the reset kept,
    not to a default button now in its place."""
    mw = main_window
    local_series_settings(mw)
    series, states = mw.series, mw.field.series_states
    rows = series.palette_traces[series.palette_index[0]]
    rows += [rows[0].copy(), rows[1].copy()]
    mw.mouse_palette.reset()
    if count < 22:
        _edit_in_window(mw, monkeypatch, _keep_buttons(count))
    rows = series.palette_traces[series.palette_index[0]]
    stage = {"user_columns": {"Stage": "draft"}}
    series.addUserCol("Stage", ["draft"], log_event=False)
    for trace in (rows[1], rows[-1]):
        trace.obj_defaults = {"user_columns": {"Stage": "draft"}}
    states.addState()
    series.removeUserCol("Stage", log_event=False)
    states.recordPaletteChanges(series.palette_column_changes)

    mw.resetTracePalette()
    mw.field.seriesUndo()
    rows = series.palette_traces[series.palette_index[0]]
    kept = [21] if count == 22 else []
    assert [i for i, t in enumerate(rows) if t.obj_defaults == stage] == kept
    assert len(rows) == max(count, 20)
