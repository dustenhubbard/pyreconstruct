"""A nudge that cannot change the section transform says why, once.

In no-alignment nothing can change, so a nudge must not ask the Preserve
Profile question or make a "no-alignment (backup)" alignment. On a locked
section, nudges and Estimate affine transform say the section is locked.
Both notices name the keys the way the platform writes them.
"""

import pytest

from PyReconstruct.modules.gui.main import field_widget_4_data as fw
from PyReconstruct.modules.gui.utils import shortcut_text

pytestmark = pytest.mark.gui


@pytest.fixture
def notices(monkeypatch):
    seen = []
    monkeypatch.setattr(fw, "notify", lambda msg, *a, **k: seen.append(msg))
    return seen


def test_a_nudge_in_no_alignment_refuses_and_asks_nothing(main_window, main_window_dialogs, notices):
    field = main_window.field
    field.changeAlignment("no-alignment")
    before = set(field.section.tforms)
    tform = field.section.tform.copy()

    field.translateTform(5, 7)
    field.translateTform(5, 7)

    assert len(notices) == 1 and '"no-alignment"' in notices[0]
    assert main_window_dialogs.message_boxes == []
    assert set(field.section.tforms) == before
    assert not any("(backup)" in name for name in field.section.tforms)
    assert field.section.tform.equals(tform)


def test_a_locked_section_says_so_once_for_held_nudges(main_window, main_window_dialogs, notices):
    field = main_window.field
    field.section.align_locked = True
    tform = field.section.tform.copy()

    for _ in range(3):
        field.translateTform(1, 0)
    field.rotateTform()

    assert len(notices) == 1 and notices[0].startswith("Unlock the section")
    assert main_window_dialogs.message_boxes == []
    assert field.section.tform.equals(tform)


def test_unlocking_lets_the_next_nudge_through(main_window, main_window_dialogs, notices):
    field = main_window.field
    field.section.align_locked = True
    field.translateTform(1, 0)
    field.section.align_locked = False
    x = field.section.tform.getList()[2]

    field.translateTform(1, 0)

    assert len(notices) == 1
    assert field.section.tform.getList()[2] != x


def test_estimate_affine_on_a_locked_section_says_so(notices):
    import types

    calls = []
    stub = types.SimpleNamespace(
        section=types.SimpleNamespace(align_locked=True, selected_traces=[]),
        b_section=types.SimpleNamespace(selected_traces=[]),
        series=types.SimpleNamespace(alignment="default", getOption=lambda name: "Ctrl+Shift+U"),
        changeTform=calls.append,
    )

    fw.FieldWidgetData.affineAlign(stub)

    assert len(notices) == 1 and notices[0].startswith("Unlock the section")
    assert calls == []


def test_align_by_correlation_on_a_locked_section_uses_the_same_notice(notices):
    import types

    stub = types.SimpleNamespace(
        section=types.SimpleNamespace(align_locked=True),
        b_section_layer=object(),
        series=types.SimpleNamespace(alignment="default", getOption=lambda name: "Ctrl+Shift+U"),
    )

    fw.FieldWidgetData.corrAlign(stub)

    assert len(notices) == 1 and notices[0].startswith("Unlock the section")


@pytest.mark.parametrize("platform, stored, shown", [
    ("darwin", "Ctrl+Shift+U", "Cmd+Shift+U"),
    ("darwin", "Ctrl+Alt+A", "Cmd+Option+A"),
    ("linux", "Ctrl+Shift+U", "Ctrl+Shift+U"),
    ("win32", "Ctrl+Shift+A", "Ctrl+Shift+A"),
    ("darwin", "", ""),
])
def test_keys_are_written_for_the_platform(monkeypatch, platform, stored, shown):
    monkeypatch.setattr("sys.platform", platform)
    assert shortcut_text(stored) == shown


def test_the_notices_name_the_configured_keys(monkeypatch):
    import types

    monkeypatch.setattr("sys.platform", "darwin")
    keys = {"changealignment_act": "Ctrl+Shift+A", "unlocksection_act": "Ctrl+Shift+U"}
    series = types.SimpleNamespace(alignment="no-alignment", getOption=keys.get)
    section = types.SimpleNamespace(align_locked=False)
    assert "(Cmd+Shift+A)" in fw.tformRefusal(series, section)

    series.alignment = "default"
    section.align_locked = True
    text = fw.tformRefusal(series, section)
    assert "Cmd+Shift+U" in text and "ctrl" not in text.lower()

    section.align_locked = False
    assert fw.tformRefusal(series, section) == ""
