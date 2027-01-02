"""The vesicle map after the images under it change.

The map was made for the images the sections had. Insert section gives a number
another image and a calibration gives an image another size, both with the same
transform. The map then has no color there, and the label says why.
"""
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QInputDialog

from PyReconstruct.modules.datatypes import Series
from tests.test_section_renumber_unsaved import open_section_table, select_section
from tests.test_side_view import made_up, series_jser  # noqa: F401  (fixtures)
from tests.test_vesicle_map import maps  # noqa: F401  (fixture)

pytestmark = pytest.mark.gui

NO_COLOR = "No color: section {} has another image or pixel size since you chose the map."
# every section's map covers this window, and section n has the signal 100 + 20 n
WINDOW = [3, 4.5, 2.56, 1.92]
# of the corner at (5, 5) of the bright square that each image has
INSIDE, OUTSIDE = (-0.1, 0.1), (0.1, -0.1)


@pytest.fixture
def stack(maps, qtbot):  # noqa: F811
    """A map that fits the series' images, chosen on section 5."""
    maps.field.hide_image = False
    maps.window.changeSection(5)

    def signal(prob):
        for z in range(len(prob)):
            prob[z] = 100 + 20 * z

    maps.signal = signal
    maps.fp = maps.make(change=signal, place={"window": WINDOW})
    maps.at = lambda point, mag=0.02: at(maps, qtbot, point, mag)
    maps.color = lambda: color(maps, qtbot)
    maps.choose(maps.fp)
    return maps


def color(maps, qtbot):  # noqa: F811
    """How orange the middle of the map's place is."""
    w, h = maps.field.pixmap_dim
    maps.window.series.window = [4.2 - w * 0.002, 5.4 - h * 0.002, w * 0.004, h * 0.004]
    maps.field.generateView()
    maps.wait(qtbot)
    return maps.orange(w // 2, h // 2)


def at(maps, qtbot, point, mag):  # noqa: F811
    """The red, green and blue of a point near the square's corner, with the
    image at `mag`."""
    x, y = (mag / 0.02 * c + d for c, d in zip((5, 5), point))
    w, h = maps.field.pixmap_dim
    maps.window.series.window = [x - w * 0.002, y - h * 0.002, w * 0.004, h * 0.004]
    maps.field.generateView()
    maps.wait(qtbot)
    return maps.field.field_pixmap.toImage().pixelColor(w // 2, h // 2).getRgb()[:3]


def refused(maps, n):  # noqa: F811
    """Whether the map has no color on the section shown, and says only why."""
    assert maps.field.section.n == n
    return maps.color() == 0 and maps.label().splitlines()[1:] == [NO_COLOR.format(n)]


def insert(maps, gui_dialogs, n):  # noqa: F811
    """Section list > Insert section > Above, on section n."""
    table = open_section_table(maps.window)
    select_section(table, n)
    gui_dialogs.responses.append((["", n, 0.02, 0.05], True))
    table.insertabove_act.trigger()
    assert not maps.errors
    return table


def delete(maps, n):  # noqa: F811
    """Section list > Delete, on section n once every section is unlocked."""
    for _, section in maps.window.series.enumerateSections(show_progress=False):
        section.align_locked = False
        section.save()
    maps.field.reload()
    table = open_section_table(maps.window)
    select_section(table, n)
    table.deleteSections()
    assert n not in maps.window.series.sections
    assert not maps.errors
    return table


def calibrate(maps, monkeypatch, mag):  # noqa: F811
    monkeypatch.setattr(QInputDialog, "getDouble", lambda *a, **k: (mag, True))
    maps.window.setmag_act.trigger()
    assert not maps.errors and maps.field.section.mag == mag


@pytest.mark.parametrize("hidden", [False, True])
def test_a_section_inserted_above_takes_the_color_off(stack, gui_dialogs, hidden):
    assert stack.color() > 50
    if hidden:
        stack.view.toggle()
    insert(stack, gui_dialogs, 5)
    if hidden:
        stack.view.toggle()
    assert stack.field.section.src == "s5.png"
    assert refused(stack, 6)  # the color of the section that was 6
    stack.window.changeSection(5)  # the new one
    assert refused(stack, 5)
    stack.window.changeSection(7)
    assert stack.color() == 0 and "Section 7 is not in the map." in stack.label()
    stack.window.changeSection(3)  # below it nothing changed
    assert stack.color() > 50 and "No color" not in stack.label()


@pytest.mark.parametrize("name", ["", "same.png"])
def test_sections_that_share_an_image_name_are_told_apart(stack, gui_dialogs, name):
    stack.window.setImageNames(stack.window.series, {n: name for n in stack.numbers})
    stack.choose(stack.fp)
    assert stack.color() > 50
    table = open_section_table(stack.window)
    select_section(table, 5)
    gui_dialogs.responses.append(([name, 5, 0.02, 0.05], True))
    table.insertabove_act.trigger()
    assert refused(stack, 6)


def test_new_numbers_take_the_color_off_and_the_old_ones_bring_it_back(stack, gui_dialogs):
    table = delete(stack, 3)
    stack.window.changeSection(5)
    assert stack.color() > 50  # a gap changes no number
    table.reorderSections()
    assert refused(stack, 4)
    insert(stack, gui_dialogs, 3)
    assert stack.field.section.src == "s5.png" and stack.color() > 50


def test_a_draw_during_the_renumbering_is_safe(stack, gui_dialogs, monkeypatch):
    data, drawn = stack.window.series.data, []

    def draw():
        stack.field.generateView()
        drawn.append(stack.label())

    refresh, record = data.refresh, data.recordFiles
    monkeypatch.setattr(data, "refresh", lambda *a, **k: (draw(), refresh(*a, **k)))  # the old data
    monkeypatch.setattr(data, "recordFiles", lambda: (draw(), record()))  # and none
    insert(stack, gui_dialogs, 5)
    assert len(drawn) >= 2 and all("No color" in label for label in drawn)
    assert refused(stack, 6)


def test_a_draw_while_the_section_shown_is_deleted_is_safe(stack, gui_dialogs, monkeypatch):
    change, drawn = stack.window.changeSection, []

    def draw(*a, **k):
        if 5 not in stack.window.series.sections and not drawn:
            stack.field.generateView()
            drawn.append((stack.field.section.n, stack.label()))
        return change(*a, **k)

    monkeypatch.setattr(stack.window, "changeSection", draw)
    delete(stack, 5)
    assert [n for n, _ in drawn] == [5] and NO_COLOR.format(5) in drawn[0][1]
    assert stack.field.section.n != 5


def test_a_calibration_takes_the_color_off_until_it_is_undone(stack, monkeypatch):
    before = stack.at(INSIDE), stack.at(OUTSIDE)
    assert before[0][0] > before[0][2] and before[0] != before[1]
    calibrate(stack, monkeypatch, 0.04)
    plain = stack.at(INSIDE, 0.04), stack.at(OUTSIDE, 0.04)
    assert plain == ((200,) * 3, (40,) * 3)  # the image moved, with no color
    assert refused(stack, 5)
    stack.field.seriesUndo()
    assert (stack.at(INSIDE), stack.at(OUTSIDE)) == before and "No color" not in stack.label()
    stack.field.seriesUndo(redo=True)
    assert refused(stack, 5)
    stack.window.changeSection(3)
    assert refused(stack, 3)


def test_a_map_chosen_after_a_calibration_loses_its_color_with_the_undo(stack, monkeypatch):
    calibrate(stack, monkeypatch, 0.04)
    stack.choose(stack.fp)
    assert stack.color() > 50
    stack.field.seriesUndo()
    assert refused(stack, 5)
    stack.field.seriesUndo(redo=True)
    assert stack.color() > 50


def test_another_image_name_takes_the_color_off(stack):
    stack.window.setImageNames(stack.window.series, {n: f"s{6 - n}.png" for n in stack.numbers})
    assert refused(stack, 5)
    stack.window.changeSection(3)  # it has the image it had
    assert stack.color() > 50


def test_the_color_stays_when_no_image_changes(stack, tmp_path):
    before = stack.color()
    window, series = stack.window, stack.window.series
    trace = stack.field.section.tracesAsList()[0].copy()
    stack.field.section.addTrace(trace)
    stack.field.saveState()
    window.saveAllData()
    assert stack.color() == before > 50
    window.changeSection(6)
    window.changeSection(5)  # the flickered one
    assert stack.color() == before
    (tmp_path / "moved").mkdir()
    series.saveAs(str(tmp_path / "moved" / "OTHER.jser"), stack.field.section, stack.field.b_section)
    assert series.name == "OTHER" and stack.color() == before
    stack.field.reload()
    assert stack.color() == before and "No color" not in stack.label()


@pytest.fixture
def elsewhere(stack):
    """Another program changes a fact of section 3 in the working folder."""
    def change(**facts):
        series = stack.window.series
        section = Series(series.filepath, dict(series.sections)).loadSection(3)
        for name, value in facts.items():
            setattr(section, name, value)
        section.save()

    return change


CHANGES = pytest.mark.parametrize("fact", [{"mag": 0.04}, {"src": "s1.png"}], ids=["size", "image"])


@CHANGES
def test_a_section_that_another_program_changed_has_no_color(stack, elsewhere, tmp_path, fact):
    def saved():
        """The signal in the picture of the field that the user saves."""
        stack.picked = str(tmp_path / "field.png")
        stack.window.saveFieldView(True)
        w, h = stack.field.pixmap_dim
        color = QImage(stack.picked).pixelColor(stack.field.mapTo(stack.window, QPoint(w // 2 + 42, h // 2 - 35)))
        return color.red() - color.blue()

    assert stack.color() > 50 and saved() > 50
    elsewhere(**fact)
    stack.window.changeSection(3)
    assert refused(stack, 3) and saved() == 0
    stack.field.reload()
    assert refused(stack, 3) and saved() == 0
    stack.view.toggle()
    stack.view.toggle()
    assert refused(stack, 3) and saved() == 0
    stack.window.changeSection(5)
    assert stack.color() > 50


@CHANGES
@pytest.mark.parametrize("shown", [True, False])
def test_a_map_chosen_with_the_changed_section_loaded_fits_it(stack, elsewhere, fact, shown):
    elsewhere(**fact)
    stack.window.changeSection(3)
    if not shown:
        stack.window.changeSection(5)  # 3 stays loaded for the flicker
    stack.choose(stack.fp)
    stack.window.changeSection(3)
    assert stack.color() > 50
    stack.window.series.data.refresh(show_progress=False)
    assert stack.color() > 50 and "No color" not in stack.label()


@CHANGES
def test_a_section_changed_before_the_choice_has_no_color_until_the_map_is_chosen_on_it(stack, elsewhere, fact):
    elsewhere(**fact)
    stack.choose(stack.fp)
    stack.window.changeSection(3)
    assert refused(stack, 3)
    stack.choose(stack.fp)
    assert stack.color() > 50


def test_the_color_stays_while_the_section_list_refreshes(stack, monkeypatch):
    table, data, drawn = open_section_table(stack.window), stack.window.series.data, []
    assert stack.color() > 50
    w, h = stack.field.pixmap_dim
    record = data.recordFiles

    def draw():
        assert not data["sections"]
        stack.field.generateView(generate_image=False, generate_traces=False)
        drawn.append((stack.orange(w // 2, h // 2) > 50, "No color" in stack.label()))
        return record()

    monkeypatch.setattr(data, "recordFiles", draw)
    table.refresh()
    assert drawn == [(True, False)]


def test_a_map_chosen_while_the_section_list_refreshes_is_safe(stack, monkeypatch):
    data = stack.window.series.data
    record = data.recordFiles
    monkeypatch.setattr(data, "recordFiles", lambda: (stack.choose(stack.fp), record()))
    data.refresh(show_progress=False)
    assert stack.color() > 50
    stack.window.changeSection(3)  # its facts were away
    assert refused(stack, 3)


def test_a_redraw_during_an_undo_waits_for_the_image(stack, monkeypatch):
    light = stack.at(INSIDE)
    calibrate(stack, monkeypatch, 0.04)
    stack.at(INSIDE)
    hook, drawn = stack.window.series._pass_write_hook, []

    def written(section):
        hook(section)
        if section.n == 5:
            assert stack.field.section.mag == 0.02
            stack.view.timer.timeout.emit()
            w, h = stack.field.pixmap_dim
            drawn.append(stack.orange(w // 2, h // 2))

    monkeypatch.setattr(stack.window.series, "_pass_write_hook", written)
    stack.field.seriesUndo()
    assert drawn == [0]
    assert stack.at(INSIDE) == light
