"""The Object list's Regex filter can hide the names that match a pattern.

The filter tests fill in the real dialog's fields and call accept or reject.
The layout tests also cover filters saved without going through the dialog.
"""
import csv

import pytest
from PySide6.QtWidgets import QDialogButtonBox, QLabel, QScrollArea

from PyReconstruct.modules.gui.dialog.helper import MultiInput
from PyReconstruct.modules.gui.dialog.quick_dialog import QuickDialog
from tests.test_undo_object_followups import _draw

pytestmark = pytest.mark.gui


def _names(widget):
    model = widget.table.model()
    return [model.index(row, 0).data() for row in range(model.rowCount())]


class RealDialog:
    """Set the field text and return the answers collected by the dialog."""

    def __init__(self):
        self.answers = []
        self.shown = []  # what each dialog showed: title, labels, field rows

    def __call__(self, parent, structure, title="Dialog", *args, **kwargs):
        dialog = QuickDialog(parent, structure, title, *args, **kwargs)
        boxes = dialog.findChildren(MultiInput)
        self.shown.append({
            "title": dialog.windowTitle(),
            "labels": [label.text() for label in dialog.findChildren(QLabel)],
            "fields": [box.getEntries() for box in boxes],
        })
        answer = self.answers.pop(0)
        if answer is None:
            dialog.reject()
            dialog.deleteLater()
            return None, False
        for box, rows in zip(boxes, answer, strict=True):
            while len(box.inputs) < len(rows):
                box.add()
            for line, text in zip(box.inputs, rows + [""] * len(box.inputs)):
                line.setText(text)
        if not dialog.accept():
            dialog.deleteLater()
            return None, False
        responses = dialog.responses
        dialog.deleteLater()
        return responses, True


@pytest.fixture
def real_dialog(monkeypatch, gui_dialogs):
    from PyReconstruct.modules.gui.table import object as object_module

    answerer = RealDialog()
    monkeypatch.setattr(object_module.QuickDialog, "get", answerer)
    return answerer


@pytest.fixture
def object_list(main_window, real_dialog, qapp):
    field = main_window.field
    field.changeSection(44)
    field.openList(list_type="object")
    widget = field.table_manager.tables["object"][0]
    qapp.processEvents()
    return widget


def _filter(widget, real_dialog, qapp, show, hide):
    real_dialog.answers.append((show, hide))
    widget.setREFilter()
    qapp.processEvents()
    # recreateTable may replace the widget's table, never the widget
    return _names(widget)


def test_hide_alone_shows_every_other_name(object_list, real_dialog, gui_dialogs, qapp):
    widget = object_list
    every = _names(widget)
    assert "d03" in every and len(every) > 2

    rows = _filter(widget, real_dialog, qapp, [".*"], ["d03"])

    assert rows == [n for n in every if n != "d03"]
    assert widget.re_filters == {".*"}
    assert widget.re_exclude_filters == {"d03"}
    assert "Filtered by: regex" in widget.windowTitle()
    assert gui_dialogs.notices == []


def test_an_empty_show_field_starts_from_every_name(object_list, real_dialog, qapp):
    every = _names(object_list)
    rows = _filter(object_list, real_dialog, qapp, [], ["d03"])
    assert object_list.re_filters == {".*"}
    assert rows == [n for n in every if n != "d03"]


def test_show_and_hide_combine_and_hide_wins(object_list, real_dialog, qapp):
    widget = object_list
    every = _names(widget)
    shown = [n for n in every if n.startswith("d03")]
    assert "d03" in shown and len(shown) > 1

    rows = _filter(widget, real_dialog, qapp, ["d03.*"], ["d03p.*"])
    assert rows == [n for n in shown if not n.startswith("d03p")]
    assert "d03" in rows

    # a name in both: hidden
    assert _filter(widget, real_dialog, qapp, ["d03"], ["d03"]) == []


def test_hide_uses_the_same_pattern_rules_as_show(object_list, real_dialog, qapp):
    widget = object_list
    every = _names(widget)

    # fullmatch: "d0" names no object, so nothing is hidden
    assert _filter(widget, real_dialog, qapp, [], ["d0"]) == every
    # # is one digit
    rows = _filter(widget, real_dialog, qapp, [], ["d##"])
    assert widget.re_exclude_filters == {"d[0-9][0-9]"}
    assert rows == [n for n in every if not (len(n) == 3 and n[0] == "d" and n[1:].isdigit())]
    assert "d03" not in rows and "d03p12" in rows
    # several Hide rows: a name matching any of them is hidden
    rows = _filter(widget, real_dialog, qapp, [], ["d03", "d03p12"])
    assert rows == [n for n in every if n not in ("d03", "d03p12")]


def test_a_leading_exclamation_mark_is_part_of_the_name(main_window, object_list, real_dialog, qapp):
    widget = object_list
    _draw(main_window, "!d03")
    qapp.processEvents()
    every = _names(widget)
    assert "!d03" in every and "d03" in every

    assert _filter(widget, real_dialog, qapp, ["!d03"], []) == ["!d03"]
    rows = _filter(widget, real_dialog, qapp, [], ["!d03"])
    assert "!d03" not in rows and "d03" in rows


def test_the_dialog_shows_the_filters_and_its_help(object_list, real_dialog, qapp):
    widget = object_list
    _filter(widget, real_dialog, qapp, ["d03.*"], ["d03p.*"])
    real_dialog.answers.append(None)
    widget.setREFilter()

    shown = real_dialog.shown[-1]
    assert shown["title"] == "Regex Filters"
    assert shown["fields"] == [["d03.*"], ["d03p.*"]]
    text = "\n".join(shown["labels"])
    assert "Show names that match" in text and "Hide names that match" in text
    assert "# stands for one digit" in text
    assert "every name except d03" in text
    assert "hidden, even if it matches Show" in text


@pytest.mark.parametrize("hide", [["["], ["d03", "("], ["a{4294967295}"], ["(?a)(?u)d03"]])
def test_an_invalid_hide_pattern_keeps_the_last_filter(object_list, real_dialog, gui_dialogs, qapp, hide):
    widget = object_list
    rows = _filter(widget, real_dialog, qapp, ["d03.*"], ["d03p.*"])
    table = widget.table
    title = widget.windowTitle()

    after = _filter(widget, real_dialog, qapp, ["d.*"], hide)

    assert after == rows
    assert widget.table is table
    assert (widget.re_filters, widget.re_exclude_filters) == ({"d03.*"}, {"d03p.*"})
    assert widget.windowTitle() == title
    assert len(gui_dialogs.notices) == 1
    assert gui_dialogs.notices[0].startswith(f"Invalid regex filter {hide[-1]!r}")


def test_cancel_and_clear(object_list, real_dialog, qapp):
    widget = object_list
    every = _names(widget)
    rows = _filter(widget, real_dialog, qapp, [], ["d03"])

    real_dialog.answers.append(None)
    widget.setREFilter()
    assert widget.re_exclude_filters == {"d03"}
    assert _names(widget) == rows

    # emptying both fields resets the filter
    assert _filter(widget, real_dialog, qapp, [], []) == every
    assert (widget.re_filters, widget.re_exclude_filters) == ({".*"}, set())
    assert widget.windowTitle() == "Object List "


def test_hidden_names_stay_hidden_as_the_series_changes(main_window, object_list, real_dialog, qapp):
    widget = object_list
    _filter(widget, real_dialog, qapp, [], ["new_hidden.*"])

    _draw(main_window, "new_hidden_1", offset=0.1)
    _draw(main_window, "new_shown_1", offset=0.5)
    qapp.processEvents()

    rows = _names(widget)
    assert "new_shown_1" in rows
    assert "new_hidden_1" not in rows
    assert "new_hidden_1" in main_window.series.data["objects"]

    # Refresh must reread a visible measurement without replacing the model.
    model = widget.model
    data = widget.series.data
    target = "d03sp12"
    assert target in rows
    area = data.getFlatArea(target)
    assert area > 0
    for traces in data.objects[target].traces.values():
        for trace in traces:
            trace.area = 0
            trace.length = 0
    assert data.getFlatArea(target) == 0
    widget.refresh_act.trigger()
    qapp.processEvents()
    assert data.getFlatArea(target) == pytest.approx(area)
    assert widget.model is model
    assert _names(widget) == rows

    widget.manager.recreateTable(widget)
    qapp.processEvents()
    assert _names(widget) == rows


def test_other_filters_still_apply(object_list, real_dialog, qapp):
    widget = object_list
    series = widget.series
    every = _names(widget)
    keep = [n for n in every if n.startswith("d03")]
    for name in keep:
        series.object_groups.add("g", name)
    widget.group_filters = {"g"}
    widget.manager.recreateTable(widget)
    qapp.processEvents()
    assert _names(widget) == keep

    rows = _filter(widget, real_dialog, qapp, [], ["d03"])
    assert rows == [n for n in keep if n != "d03"]
    assert "groups" in widget.windowTitle() and "regex" in widget.windowTitle()


def test_export_writes_only_the_rows_shown(object_list, real_dialog, qapp, tmp_path, monkeypatch):
    from PyReconstruct.modules.gui.table import object as object_module

    widget = object_list
    rows = _filter(widget, real_dialog, qapp, [], ["d03.*"])
    out = tmp_path / "objects.csv"
    monkeypatch.setattr(object_module.FileDialog, "get", lambda *a, **k: str(out))

    widget.export()

    with open(out, newline="", encoding="utf-8") as f:
        exported = [row[0] for row in list(csv.reader(f))[1:]]
    assert exported == rows
    assert not any(n.startswith("d03") for n in exported)


def test_filtering_does_not_change_the_series(main_window, object_list, real_dialog, qapp):
    series = main_window.series
    objects = sorted(series.data["objects"])
    modified = series.modified

    _filter(object_list, real_dialog, qapp, ["d.*"], ["d03"])
    _filter(object_list, real_dialog, qapp, [], [])

    assert sorted(series.data["objects"]) == objects
    assert series.modified == modified


def test_hidden_names_come_back_with_the_list_layout(object_list, real_dialog, qapp):
    widget = object_list
    manager = widget.manager
    rows = _filter(widget, real_dialog, qapp, ["d.*"], ["d03p.*", "d##"])
    title = widget.windowTitle()

    layout = manager.captureLayout()
    saved = [e for e in layout["open"] if e["type"] == "object"][0]["filters"]
    assert saved["re_exclude_filters"] == ["d03p.*", "d[0-9][0-9]"]

    widget.close()
    qapp.processEvents()
    assert manager.tables["object"] == []
    manager.restoreLayout({"open": [{"type": "object", "filters": saved}]})
    qapp.processEvents()
    back = manager.tables["object"][-1]
    assert back.re_exclude_filters == {"d03p.*", "d[0-9][0-9]"}
    assert _names(back) == rows
    assert back.windowTitle() == title


@pytest.mark.parametrize("saved,expected", [
    ({"re_filters": [".*"]}, set()),                        # a layout from before
    ({"re_exclude_filters": []}, set()),
    ({"re_exclude_filters": ["(unclosed"]}, set()),
    ({"re_exclude_filters": ["(?a)(?u)d03"]}, set()),
    ({"re_exclude_filters": "d03"}, set()),
    ({"re_exclude_filters": ["d03", 5]}, set()),
    ({"re_exclude_filters": ["d03"]}, {"d03"}),
])
def test_a_saved_hide_filter_that_does_not_fit_is_left_off(object_list, qapp, saved, expected):
    manager = object_list.manager
    manager.restoreLayout({"open": [{"type": "object", "filters": saved}]})
    qapp.processEvents()
    back = manager.tables["object"][-1]
    assert back.re_exclude_filters == expected
    assert ("regex" in back.windowTitle()) == bool(expected)


@pytest.mark.parametrize("field", ["re_filters", "re_exclude_filters"])
def test_invalid_flags_do_not_interrupt_layout_restore(object_list, qapp, field):
    manager = object_list.manager
    manager.restoreLayout({"open": [
        {"type": "object", "filters": {field: ["(?a)(?u)d03"]}},
        {"type": "flag"},
    ]})
    qapp.processEvents()
    back = manager.tables["object"][-1]
    assert back.re_filters == {".*"}
    assert back.re_exclude_filters == set()
    assert manager.tables["flag"]


@pytest.mark.parametrize("field", ["re_filters", "re_exclude_filters"])
def test_long_pattern_lists_keep_the_buttons_in_reach(object_list, monkeypatch, qapp, field):
    manager = object_list.manager
    patterns = [f"d{i:02}" for i in range(40)]
    manager.restoreLayout({"open": [{"type": "object", "filters": {field: patterns}}]})
    widget = manager.tables["object"][-1]

    def inspect(parent, structure, title, *args, **kwargs):
        dialog = QuickDialog(parent, structure, title, *args, **kwargs)
        dialog.show()
        qapp.processEvents()
        try:
            buttons = dialog.findChild(QDialogButtonBox)
            screen = dialog.screen().availableGeometry()
            for role in (QDialogButtonBox.Ok, QDialogButtonBox.Cancel):
                button = buttons.button(role)
                assert screen.contains(button.mapToGlobal(button.rect().bottomRight()))

            show, hide = dialog.findChildren(MultiInput)
            box = show if field == "re_filters" else hide
            assert box.getEntries() == patterns
            scroll = dialog.findChild(QScrollArea)
            last = box.inputs[-1]
            scroll.ensureWidgetVisible(last)
            qapp.processEvents()
            assert last.visibleRegion().contains(last.rect().center())
            box.add()
            qapp.processEvents()
            scroll.ensureWidgetVisible(box.inputs[-1])
            qapp.processEvents()
            assert box.inputs[-1].visibleRegion().contains(box.inputs[-1].rect().center())
            assert buttons.visibleRegion().contains(buttons.rect().center())
        finally:
            dialog.reject()
        return None, False

    monkeypatch.setattr(QuickDialog, "get", staticmethod(inspect))
    widget.setREFilter()
