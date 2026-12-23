"""Keep the tests from opening a real mail program.

Importing this module replaces both functions PyReconstruct and its tests can
open a link with. ``conftest.py`` imports it before pytest imports any test
module, so a test that saves a launcher early (in a default argument, a
parametrize list or a module variable) saves the guarded one.

A refused ``mailto:`` link reports success and is only recorded. Raising here,
inside a Qt slot, would reach PyReconstruct's error window, which waits for a
click. ``conftest.py`` fails the test, or the module being collected, that left
a record. A test that replaces a launcher itself never gets here.
"""

import webbrowser

from PySide6.QtGui import QDesktopServices

_attempts = []


def guarded(real):
    """``real`` with ``mailto:`` links refused and every other call unchanged."""
    def open_link(*args, **kwargs):
        link = args[0] if args else kwargs.get("url")
        # A QUrl, or the plain string both launchers also take.
        text = link.toString() if hasattr(link, "toString") else str(link)
        if text.strip().lower().startswith("mailto:"):
            _attempts.append(text)
            return True
        return real(*args, **kwargs)
    return open_link


def take_attempts():
    """A message naming the links refused since the last call, or ""."""
    found, _attempts[:] = list(_attempts), []
    return f"tried to open a real mail program: {found}" if found else ""


QDesktopServices.openUrl = staticmethod(guarded(QDesktopServices.openUrl))
webbrowser.open = guarded(webbrowser.open)
