"""Keep the tests from opening a real mail program or a GitHub page.

Importing this module replaces both functions PyReconstruct and its tests can
open a link with. ``conftest.py`` imports it before pytest imports any test
module, so a test that saves a launcher early (in a default argument, a
parametrize list or a module variable) saves the guarded one.

A refused link (``mailto:`` or GitHub) reports success and is only recorded. Raising here,
inside a Qt slot, would reach PyReconstruct's error window, which waits for a
click. ``conftest.py`` turns the report of the test, or of the module being
collected, to failed. A test that replaces a launcher itself never gets here.

This covers these two functions from the import of ``conftest.py`` on: module
imports, collection, and each test with its fixtures. It does not cover hooks
that run after the last test, other processes, or other ways to open a link.
"""

import webbrowser

from PySide6.QtGui import QDesktopServices

_attempts = []


def guarded(real):
    """``real`` with mail and GitHub links refused and every other call unchanged."""
    def open_link(*args, **kwargs):
        link = args[0] if args else kwargs.get("url")
        # A QUrl, or the plain string both launchers also take.
        text = link.toString() if hasattr(link, "toString") else str(link)
        if text.strip().lower().startswith(("mailto:", "https://github.com/")):
            _attempts.append(text)
            return True
        return real(*args, **kwargs)
    return open_link


def take_attempts():
    """The links refused since the last call."""
    found, _attempts[:] = list(_attempts), []
    return found


QDesktopServices.openUrl = staticmethod(guarded(QDesktopServices.openUrl))
webbrowser.open = guarded(webbrowser.open)
