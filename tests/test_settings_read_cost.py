"""Reading one option should not scan every preference on each mouse move."""

import pytest
from PySide6.QtCore import QSettings

from PyReconstruct.modules.backend.settings_store import QSettingsStore
from PyReconstruct.modules.constants import settings_domain as SD


@pytest.fixture
def app(monkeypatch, tmp_path):
    name = "PyReconstruct-" + tmp_path.name
    monkeypatch.setattr(SD, "SHARED_APP", name)
    monkeypatch.setenv("PYRECON_APP_NAME", name + " Dev")
    return name


@pytest.mark.parametrize("dev", [False, True])
def test_completed_copy_reads_one_preference_without_listing_keys(app, monkeypatch, dev):
    if not dev:
        monkeypatch.setenv("PYRECON_APP_NAME", app)
    shared = QSettings(SD.SETTINGS_ORG, app)
    shared.setValue("theme", "qdark")
    shared.sync()
    store = QSettingsStore()
    assert store.value(None, "theme", str) == "qdark"

    scans = []
    original = QSettings.allKeys

    def record(settings):
        scans.append(settings.applicationName())
        return original(settings)

    monkeypatch.setattr(QSettings, "allKeys", record)
    shared.setValue("theme", "light")
    shared.sync()
    assert store.contains(None, "theme")
    assert store.value(None, "theme", str) == "light"
    assert not store.contains(None, "absent")
    assert scans == []


def test_removed_fold_marker_allows_a_new_dev_preference_to_copy(app):
    store = QSettingsStore()
    assert not store.contains(None, "theme")
    dev = QSettings(SD.SETTINGS_ORG, app + " Dev")
    dev.remove(SD.FOLD_MARKER)
    dev.setValue("theme", "qdark")
    dev.sync()
    assert store.value(None, "theme", str) == "qdark"


def test_automatic_write_checks_again_if_a_migration_becomes_pending(app):
    SD.settings_for("theme")
    handle = SD.settings_for("theme")
    dev = QSettings(SD.SETTINGS_ORG, app + " Dev")
    dev.remove(SD.FOLD_MARKER)
    dev.setValue("theme", "qdark")
    dev.sync()
    handle.setValue("theme", "light")
    assert not handle.contains("theme")
    assert SD.settings_for("theme").value("theme") == "qdark"


def test_inherited_marker_cannot_hide_a_legacy_preference(app, monkeypatch):
    monkeypatch.setattr(SD, "SETTINGS_ORG", "New-" + app)
    monkeypatch.setenv("PYRECON_APP_NAME", app)
    defaults = QSettings(SD.SETTINGS_ORG, "")
    defaults.setValue(SD.ORG_MIGRATION_MARKER, True)
    defaults.setValue("inherited", "fallback")
    defaults.sync()
    legacy = QSettings(SD.LEGACY_SETTINGS_ORG, app)
    legacy.setValue("theme", "qdark")
    legacy.sync()
    store = QSettingsStore()
    assert store.value(None, "theme", str) == "qdark"
    assert store.value(None, "inherited", str) == "fallback"
