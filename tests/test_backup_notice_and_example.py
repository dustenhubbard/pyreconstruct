"""What a missing backup folder says, and the example name in Backup Settings.

When the folder is missing at a backup, PyReconstruct turns auto-backup off for
that series; the notice says so and names the menu that turns it on again. The
example under Backup Naming is the name the backup is saved under, with the same
cleanup of "/", "\\" and ":" and of spaces.
"""

import os

import pytest

from PyReconstruct.modules.backend.settings_store import DictSettingsStore

from test_backup_user_defaults import _series, _set_defaults, _window

TURNED_OFF = "Auto-backup is now off for this series"
MENU = "File ▸ Backup ▸ Settings..."


@pytest.fixture
def notes(monkeypatch):
    from PyReconstruct.modules.gui.main import main_window
    seen = []
    monkeypatch.setattr(main_window, "notify", lambda msg, *a, **k: seen.append(msg))
    return seen


def test_the_notice_says_auto_backup_is_now_off(tmp_path, notes):
    from PyReconstruct.modules.gui.main.main_window import MainWindow

    series = _series(store=DictSettingsStore())
    _set_defaults(series, str(tmp_path / "unmounted" / "{series}"))
    series.saveJser = lambda *a, **k: pytest.fail("no backup expected")

    MainWindow.backup(_window(series), check_auto=True)

    assert series.autobackupOn() is False
    last = notes[-1]
    assert "Backup file not saved." in last
    assert TURNED_OFF in last and MENU in last


def test_a_series_of_its_own_with_auto_backup_on_is_told_too(tmp_path, notes):
    from PyReconstruct.modules.gui.main.main_window import MainWindow

    series = _series(store=DictSettingsStore())
    series.setOption("autobackup", True)
    series.setOption("backup_dir", str(tmp_path / "gone"))
    series.saveJser = lambda *a, **k: pytest.fail("no backup expected")

    MainWindow.backup(_window(series), check_auto=True)

    assert series.autobackupOn() is False
    assert TURNED_OFF in notes[-1] and MENU in notes[-1]


def test_nothing_is_said_about_auto_backup_when_it_was_off(tmp_path, notes):
    """A Backup now with auto-backup off: nothing was turned off."""
    from PyReconstruct.modules.gui.main.main_window import MainWindow

    series = _series(store=DictSettingsStore())
    series.setOption("autobackup", False)
    series.setOption("backup_dir", str(tmp_path / "gone"))
    series.saveJser = lambda *a, **k: pytest.fail("no backup expected")

    MainWindow.backup(_window(series), check_auto=False)

    assert "Backup file not saved." in notes[-1]
    assert "Auto-backup" not in notes[-1]


@pytest.mark.gui
@pytest.mark.parametrize("prefix, code, user, suffix", [
    ("a/b", "C:1", "x\\y", "end"),
    ("two  words", " ABC ", "docs", ""),
    ("", "ABC", "", "s:t"),
])
def test_the_example_is_the_name_the_backup_gets(qapp, tmp_path, prefix, code, user, suffix):
    from PyReconstruct.modules.gui.dialog.backup import BackupDialog

    series = _series(code=code, store=DictSettingsStore())
    series.user = user
    series.setOption("backup_dir", str(tmp_path))
    # date and time left out: they are the only parts the clock decides
    for part, on in [("prefix", True), ("series", True), ("filename", True),
                     ("date", False), ("time", False), ("user", True), ("suffix", True)]:
        series.setOption(f"backup_{part}", on)
    series.setOption("backup_prefix_str", prefix)
    series.setOption("backup_suffix_str", suffix)

    dialog = BackupDialog(None, series)
    shown = dialog.save_name_lbl.text()

    assert shown == os.path.basename(series.getBackupPath(check_existing=False))
    assert not any(c in shown for c in "/\\:")
