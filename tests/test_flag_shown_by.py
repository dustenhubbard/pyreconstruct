"""The flag display rule findFlag and flagShown share.

A flag the display hides must not be selected, so finding a flag and editing
one ask the same question. `flagShownBy` is that one rule."""
import pytest

from PyReconstruct.modules.datatypes import Flag
from PyReconstruct.modules.gui.main.field_widget_2_trace import flagShownBy


@pytest.mark.parametrize("show_flags, resolved, shown", [
    ("all", False, True),
    ("all", True, True),
    ("unresolved", False, True),
    ("unresolved", True, False),
    ("none", False, False),
    ("none", True, False),
])
def test_flag_shown_by(show_flags, resolved, shown):
    flag = Flag("f", 0, 0, 0, (255, 255, 0), resolved=resolved)
    assert flagShownBy(show_flags, flag) is shown
