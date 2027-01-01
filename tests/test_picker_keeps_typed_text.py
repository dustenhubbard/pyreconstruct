"""A picker for groups or objects chooses only what the user chose.

A click on OK takes the focus from the row. The row once turned an empty text
into the first name of the list, and half a name into the first that fits, and
the window closed before anyone could see it.

Every window opens through its own command and is answered with mouse and keys.
"""

import pytest

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialogButtonBox, QPushButton, QStyle,
    QStyleOptionComboBox, QWidget,
)

from PyReconstruct.modules.gui.dialog.quick_dialog import QuickDialog
from tests.test_find_shown_traces import _list

pytestmark = pytest.mark.gui

NAMES = ["a_first_one", "vesicle", "vesicles", "zebra"]
LEFT = Qt.MouseButton.LeftButton
NOT_AN_OPTION = "Please enter a valid response from the drop-down menu."
NO_RESPONSE = "Please enter a response."
ASK = QuickDialog.get  # the main window's test data puts a stand-in there


class Picker:
    """The window that is open, as the user handles it."""

    def __init__(self, dialog):
        self.dialog = dialog
        self.inputs = getattr(dialog, "inputs", [])
        self.front()

    @property
    def rows(self):
        return [b for b in self.dialog.findChildren(QComboBox) if b.isEditable()]

    def front(self):
        """Close the suggestions, as Escape does, and return to the window."""
        popup = QApplication.activePopupWidget()
        if popup:
            QTest.keyClick(popup, Qt.Key_Escape)
        self.dialog.activateWindow()
        QApplication.processEvents()

    def type(self, text, row=0):
        line = self.rows[row].lineEdit()
        QTest.mouseClick(line, LEFT)
        line.selectAll()
        QTest.keyClick(line, Qt.Key_Backspace)
        QTest.keyClicks(line, text)
        self.front()

    def press(self, label):
        (button,) = [
            b for b in self.dialog.findChildren(QPushButton) if b.text() == label
        ]
        QTest.mouseClick(button, LEFT)
        QApplication.processEvents()

    def ok(self):
        buttons = self.dialog.findChild(QDialogButtonBox)
        QTest.mouseClick(buttons.button(QDialogButtonBox.Ok), LEFT)


@pytest.fixture
def notices(monkeypatch):
    from PyReconstruct.modules.gui.dialog import crop_zarr, object_group, quick_dialog

    shown = []
    for module in (crop_zarr, object_group, quick_dialog):
        monkeypatch.setattr(module, "notify", shown.append)
    return shown


@pytest.fixture
def answer(notices):
    """Run `command`, which opens a window, and `steps` on it. Returns what the
    rows hold if the window stays open, or None once it has closed."""

    def run(command, steps):
        left, errors = [], []

        def act():
            dialog = QApplication.activeModalWidget()
            try:
                picker = Picker(dialog)
                steps(picker)
                if dialog.isVisible():
                    left.append([row.currentText() for row in picker.rows])
            except Exception as error:  # raised here, it would open an error window
                errors.append(error)
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(0, act)
        command()
        assert not errors, errors
        return left[0] if left else None

    return run


@pytest.fixture
def windows(main_window, tmp_path, monkeypatch):
    """Window title -> (its command, what was chosen in it)."""
    from PyReconstruct.modules.gui.main import main_window as mw

    monkeypatch.setattr(QuickDialog, "get", staticmethod(ASK))

    field, series = main_window.field, main_window.series
    trace = next(c[0] for c in field.section.contours.values() if len(c))
    for name in NAMES:
        series.object_groups.add(name, trace.name)
        copy = trace.copy()
        copy.name = name
        field.section.addTrace(copy, log_event=False)
        (tmp_path / "labels.zarr" / name).mkdir(parents=True)
    field.section.save()
    assert set(NAMES) <= set(series.data["objects"])
    field.section.selected_traces = [trace]
    table = _list(main_window, "object")
    monkeypatch.setattr(field.table_manager, "hasFocus", lambda: None)
    monkeypatch.setattr(
        mw.FileDialog, "get", lambda *a, **k: str(tmp_path / "labels.zarr")
    )

    # the import and export windows: keep the answer, go no further
    kept = []

    def get(*args, **kwargs):
        response, confirmed = ASK(*args, **kwargs)
        lists = [r for r in response or () if isinstance(r, list)]
        kept[:] = lists[:1]  # the names come before any check boxes
        return None, False

    def only_asked(command):
        def run():
            with monkeypatch.context() as patch:
                patch.setattr(QuickDialog, "get", staticmethod(get))
                command()
        return run

    def last_answer():
        return sorted(kept[0]) if kept else []

    return {
        "Group Filters": (table.setGroupFilter, lambda: sorted(table.group_filters)),
        "Host filter": (table.setHostFilter, lambda: sorted(table.host_filters)),
        "Object Host": (field.setHosts, lambda: sorted(series.getObjHosts(trace.name))),
        "Create Neuroglancer Zarr": (only_asked(main_window.exportToZarr), last_answer),
        "New from NG Zarr": (only_asked(main_window.newFromNgZarr), last_answer),
        "Import Labels": (only_asked(main_window.importFromZarrLabels), last_answer),
    }


WINDOWS = [
    "Group Filters", "Host filter", "Object Host", "Create Neuroglancer Zarr",
    "New from NG Zarr", "Import Labels",
]
REQUIRED = ("Object Host", "Import Labels")


def _nameSeries(picker):
    """New from NG Zarr asks for a name too."""
    for item in picker.inputs:
        if item.type == "text":
            QTest.keyClicks(item.widget, "new")


@pytest.mark.parametrize("window", WINDOWS)
@pytest.mark.parametrize("how", ["erased", "-"])
def test_an_empty_row_chooses_nothing(windows, answer, notices, window, how):
    """The last filter can be cleared, and a window that needs a name asks."""
    command, chosen = windows[window]

    def choose(picker):
        _nameSeries(picker)
        picker.type("zebra")
        picker.ok()

    def clear(picker):
        _nameSeries(picker)
        picker.type("zebra")
        picker.press("-") if how == "-" else picker.type("")
        picker.ok()

    if "ilter" in window or window == "Object Host":
        assert answer(command, choose) is None and chosen() == ["zebra"]
    left = answer(command, clear)

    if window in REQUIRED:
        assert left == [""] and notices == [NO_RESPONSE]
        assert chosen() == (["zebra"] if window == "Object Host" else [])
    else:
        assert left is None and chosen() == [] and not notices


def test_the_only_group_is_not_chosen_for_an_empty_row(
    main_window, windows, answer, notices
):
    command, chosen = windows["Group Filters"]
    groups = main_window.series.object_groups
    for name in set(groups.getGroupList()) - {"zebra"}:
        groups.removeGroup(name)

    assert answer(command, lambda p: (p.type("z"), p.type(""), p.ok())) is None
    assert chosen() == [] and not notices


@pytest.mark.parametrize("window", WINDOWS)
def test_one_row_too_many_adds_nothing(windows, answer, notices, window):
    command, chosen = windows[window]

    def steps(picker):
        _nameSeries(picker)
        picker.type("zebra")
        picker.press("+")
        assert picker.rows[1].currentText() == ""
        picker.ok()

    assert answer(command, steps) is None
    assert chosen() == ["zebra"] and not notices


@pytest.mark.parametrize("window", WINDOWS)
def test_half_a_name_that_fits_two_chooses_neither(windows, answer, notices, window):
    command, chosen = windows[window]

    def steps(picker):
        _nameSeries(picker)
        picker.type("ves")
        picker.ok()

    assert answer(command, steps) == ["ves"]
    assert chosen() == [] and notices == [NOT_AN_OPTION]


def _delete_group(main_window):
    _list(main_window, "object").deleteGroup()


def _add_to_group(main_window):
    main_window.field.addToGroup()


def _crop(main_window):
    from PyReconstruct.modules.gui.dialog.crop_zarr import CropZarrDialog

    CropZarrDialog(main_window, main_window.series).exec()


@pytest.mark.parametrize("text", ["ves", ""])
@pytest.mark.parametrize(
    "command, message",
    [
        (_delete_group, "from the dropdown menu."),
        (_add_to_group, "Please enter a valid group."),
        (_crop, "is not in this series."),
    ],
)
def test_a_window_with_one_row_refuses_it_too(
    main_window, windows, answer, notices, command, message, text
):
    groups = main_window.series.object_groups
    before = {name: set(objects) for name, objects in groups.groups.items()}

    def steps(picker):
        picker.type(text)
        picker.ok()

    assert answer(lambda: command(main_window), steps) == [text]
    assert len(notices) == 1 and message in notices[0]
    assert groups.groups == before


def _pick_from_list(picker):
    """The arrow, then the first name in the list."""
    row = picker.rows[0]
    option = QStyleOptionComboBox()
    row.initStyleOption(option)
    arrow = row.style().subControlRect(
        QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxArrow, row
    )
    QTest.mouseClick(row, LEFT, pos=arrow.center())
    QTest.keyClick(row.view(), Qt.Key_Home)
    QTest.keyClick(row.view(), Qt.Key_Return)
    picker.front()


def _pick_suggestion(picker):
    line = picker.rows[0].lineEdit()
    QTest.mouseClick(line, LEFT)
    QTest.keyClicks(line, "ves")
    popup = line.completer().popup()
    second = popup.model().index(1, 0)
    QTest.mouseClick(popup.viewport(), LEFT, pos=popup.visualRect(second).center())
    picker.front()


@pytest.mark.parametrize(
    "steps, expected",
    [
        (lambda p: p.type("z"), "zebra"),
        (lambda p: p.type("zq"), "zebra"),  # no name starts with zq
        (lambda p: p.type("vesicle"), "vesicle"),  # also the start of vesicles
        (_pick_from_list, "a_first_one"),
        (_pick_suggestion, "vesicles"),
    ],
    ids=["one fits", "after a wrong key", "in full", "from the list", "a suggestion"],
)
def test_a_name_that_was_chosen_is_taken(windows, answer, notices, steps, expected):
    command, chosen = windows["Group Filters"]

    assert answer(command, lambda p: (steps(p), p.ok())) is None
    assert chosen() == [expected] and not notices


def test_the_first_name_is_one_down_from_an_empty_row(windows, answer):
    command, chosen = windows["Group Filters"]

    def steps(picker):
        picker.type("zebra")
        picker.press("+")
        QTest.keyClick(picker.rows[1], Qt.Key_Down)
        picker.ok()

    assert answer(command, steps) is None
    assert chosen() == ["a_first_one", "zebra"]


@pytest.mark.parametrize("text", ["ves", ""])
def test_the_text_survives_a_look_at_another_window(windows, answer, qapp, text):
    command, _ = windows["Group Filters"]

    def steps(picker):
        picker.type(text)
        other = QWidget(picker.dialog, Qt.Window)
        other.show()
        other.activateWindow()
        qapp.processEvents()
        assert not picker.rows[0].hasFocus()
        other.close()
        picker.front()

    assert answer(command, steps) == [text]


@pytest.mark.parametrize("how", ["untouched", "-", "Backspace"])
def test_a_filter_whose_group_is_gone_is_not_replaced(
    main_window, windows, answer, notices, how
):
    """It stays in its row until it is cleared."""
    command, chosen = windows["Group Filters"]
    table = main_window.field.table_manager.tables["object"][-1]
    table.group_filters = {"gone"}

    def steps(picker):
        line = picker.rows[0].lineEdit()
        QTest.mouseClick(line, LEFT)
        if how == "-":
            line.selectAll()
            QTest.keyClicks(line, "q")  # fits nothing, so the row keeps "gone"
            picker.front()
            picker.press("-")
        elif how == "Backspace":
            line.end(False)
            for _ in "gone":
                QTest.keyClick(line, Qt.Key_Backspace)
        picker.front()
        picker.ok()

    left = answer(command, steps)
    if how == "untouched":
        assert left == ["gone"] and notices == [NOT_AN_OPTION]
        assert chosen() == ["gone"]
    else:
        assert left is None and chosen() == [] and not notices


@pytest.mark.parametrize(
    "groups_left, then",
    [
        ("vesicles", "-"),
        ("vesicles", "zebra"),
        ("vesicles", "wrong key"),
        (None, "-"),
        (None, "wrong key"),
    ],
)
def test_a_filter_outlives_its_group(
    main_window, windows, answer, notices, groups_left, then
):
    """One longer name is left, or no group at all. Neither may replace or
    clear the filter when OK is clicked."""
    command, chosen = windows["Group Filters"]
    table = main_window.field.table_manager.tables["object"][-1]
    groups = main_window.series.object_groups

    def choose(picker):
        picker.type("vesicle")
        picker.ok()

    assert answer(command, choose) is None and chosen() == ["vesicle"]
    assert answer(table.deleteGroup, choose) is None
    assert "vesicle" not in groups.getGroupList()
    if groups_left is None:
        for name in groups.getGroupList():
            groups.removeGroup(name)

    def steps(picker):
        if then == "wrong key":
            QTest.keyClick(picker.rows[0].lineEdit(), Qt.Key_Q)
            picker.front()
        picker.ok()
        assert picker.dialog.responses == []  # refused, so nothing was taken
        assert notices == [NOT_AN_OPTION] and chosen() == ["vesicle"]
        if then == "-":
            picker.press("-")
        elif then == "zebra":
            picker.type("zebra")
        if then != "wrong key":
            picker.ok()

    left = answer(command, steps)
    expected = {"-": (None, []), "zebra": (None, ["zebra"])}
    assert (left, chosen()) == expected.get(then, (["vesicle"], ["vesicle"]))


def test_a_deleted_host_stays_when_only_the_check_box_changes(
    main_window, windows, answer, notices, monkeypatch
):
    """The window has a second setting. Changing it may neither drop nor replace
    a host filter whose object is gone."""
    command, chosen = windows["Host filter"]
    field = main_window.field
    table = field.table_manager.tables["object"][-1]

    def choose(picker):
        picker.type("vesicle")
        picker.press("+")
        picker.type("zebra", row=1)
        picker.ok()

    assert answer(command, choose) is None and chosen() == ["vesicle", "zebra"]
    with monkeypatch.context() as patch:
        patch.setattr(field.table_manager, "hasFocus", lambda: table)
        patch.setattr(table, "getSelected", lambda: ["vesicle"])
        field.deleteObjects()
    assert "vesicle" not in main_window.series.data["objects"]
    assert chosen() == ["vesicle", "zebra"] and not table.direct_hosts_only

    def gone(picker):
        return [row.currentText() for row in picker.rows].index("vesicle")

    def toggle(picker):
        picker.rows[gone(picker)].lineEdit().setFocus()
        QTest.mouseClick(picker.dialog.findChild(QCheckBox), LEFT)
        picker.ok()

    assert answer(command, toggle) is None and not notices
    assert chosen() == ["vesicle", "zebra"] and table.direct_hosts_only

    # a name that is no object and no filter is still refused
    left = answer(command, lambda p: (p.type("ves", row=gone(p)), p.ok()))
    assert sorted(left) == ["ves", "zebra"] and notices == [NOT_AN_OPTION]
    assert chosen() == ["vesicle", "zebra"]

    notices.clear()
    replace = lambda p: (p.type("a_first_one", row=gone(p)), p.ok())
    assert answer(command, replace) is None and not notices
    assert chosen() == ["a_first_one", "zebra"] and table.direct_hosts_only
