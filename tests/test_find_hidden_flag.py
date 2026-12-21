"""Finding a flag the display hides leaves it unselected.

The flag list's Find (a double-click on a row) calls `MainWindow.setToFlag`,
which centers the field on the flag and selects it. A flag hidden by Only
unresolved flags or No flags must stay unselected, or the next arrow key moves
it with the visible selection and Save keeps the move. A shown flag is still
selected and moves.

Driven against a real `MainWindow` and `FieldWidget` over a writable copy of
the fixture series: a pointer click selects a trace, `setToFlag` finds the
flag, and the real Right Arrow moves. Whether the flag is shown is read from
what the trace layer draws, and the saved .jser is read back from disk and
reopened.

The last test replaces the shared rule `flagShownBy` with a recording double
and checks that Find and `flagShown` each ask it and follow its answer.
"""
import pytest
from PySide6.QtCore import Qt

import PyReconstruct.modules.gui.main.field_widget_2_trace as trace_field
import test_hidden_flag_cached_section as cached
from test_hidden_flag_cached_section import (
    FLAG, TRACE, _file_flag_x, _key, _save_and_read, _setup,
)

# the flags each trace layer drew in its last render
drawn = cached.drawn

pytestmark = pytest.mark.gui


def _find_with_trace_selected(window, settings, shown):
    """A resolved flag and a selected trace, with `shown` flags; then Find
    the flag."""
    field = window.field
    n, trace, flag = _setup(window, settings, "trace")
    field.section.selected_flags = []
    settings.setOption("show_flags", shown)
    field.generateView()
    assert [t.name for t in field.section.selected_traces] == [TRACE]
    window.setToFlag(flag)
    assert field.section.n == n
    return n, flag


@pytest.mark.parametrize("shown", ["none", "unresolved"])
def test_finding_a_hidden_flag_selects_nothing(
    main_window, local_series_settings, drawn, shown
):
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, flag = _find_with_trace_selected(window, settings, shown)

    assert FLAG not in drawn[field.section_layer]
    assert field.section.selected_flags == []

    # Find leaves the trace selected, so the arrow key moves it
    assert [t.name for t in field.section.selected_traces] == [TRACE]
    _key(Qt.Key_Right)

    doc, (flag_x, trace_x, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3)
    assert flag_x == pytest.approx(3)
    assert trace_x == pytest.approx(2.1)


def test_finding_a_shown_flag_selects_it(
    main_window, local_series_settings, drawn
):
    """Control: with All flags, Find selects the flag and it moves."""
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, flag = _find_with_trace_selected(window, settings, "all")

    assert FLAG in drawn[field.section_layer]
    assert [f.name for f in field.section.selected_flags] == [FLAG]
    _key(Qt.Key_Right)

    doc, (flag_x, _, _) = _save_and_read(window, n)
    assert _file_flag_x(doc, n) == pytest.approx(3.1)
    assert flag_x == pytest.approx(3.1)


@pytest.mark.parametrize("answer", [True, False])
def test_find_and_flag_shown_follow_the_shared_rule(
    main_window, local_series_settings, monkeypatch, answer
):
    """Both field callers ask `flagShownBy` and do what it answers, against
    the display setting: Find selects only on True, flagShown returns it."""
    window = main_window
    field = window.field
    settings = local_series_settings(window)
    n, trace, flag = _setup(window, settings, "trace")
    field.section.selected_flags = []
    # the setting says the opposite of the double's answer
    settings.setOption("show_flags", "none" if answer else "all")

    asked = []

    def rule(show_flags, f):
        asked.append((show_flags, f.name))
        return answer

    monkeypatch.setattr(trace_field, "flagShownBy", rule)

    window.setToFlag(flag)
    expected = [FLAG] if answer else []
    assert [f.name for f in field.section.selected_flags] == expected
    assert asked, "findFlag did not ask flagShownBy"

    asked.clear()
    assert field.flagShown(flag) is answer
    assert asked, "flagShown did not ask flagShownBy"
