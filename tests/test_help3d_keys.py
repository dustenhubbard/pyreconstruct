"""The 3D scene's help names the keys the way the platform does.

Its Ctrl+ keys are Qt shortcuts, so on macOS they are Command keys.
"""

import pytest

from PyReconstruct.modules.gui.popup import help3D

pytestmark = pytest.mark.gui


def _keys(qapp):
    widget = help3D.Help3DWidget()
    try:
        table = widget.table
        return [
            table.item(r, 0).text()
            for r in range(table.rowCount())
            if table.item(r, 0) is not None
        ]
    finally:
        widget.close()


def test_macos_shows_cmd(qapp, monkeypatch):
    monkeypatch.setattr(help3D.sys, "platform", "darwin")
    keys = _keys(qapp)
    assert {"Cmd+Z", "Cmd+Y", "Cmd+R", "Cmd+Shift+R"} <= set(keys)
    assert not any(k.startswith("Ctrl+") for k in keys)
    assert "Ctrl-click" in keys


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_windows_and_linux_show_ctrl(qapp, monkeypatch, platform):
    monkeypatch.setattr(help3D.sys, "platform", platform)
    keys = _keys(qapp)
    assert {"Ctrl+Z", "Ctrl+Y", "Ctrl+R", "Ctrl+Shift+R"} <= set(keys)
    assert not any(k.startswith("Cmd+") for k in keys)
