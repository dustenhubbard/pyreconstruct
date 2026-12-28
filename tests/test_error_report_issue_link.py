"""The report dialogs' buttons open the bug form and a mail with the report in them.

``ErrorReportDialog`` is every copyable report window: the crash hook, the
handled save failure, and Help > Copy diagnostic report. Filing the report is
the main thing to do there, so "Report a bug on GitHub" is a button and the
default one, next to "Email developers", "Copy report to clipboard" and "Close"
(#470). The bug form gets the report in its error field and the setup lines in
"About your setup"; the diagnostic report, which has no error, fills the setup
field alone. The mail goes to the Help menu's address with the report as the
body.

The buttons are clicked for real; only the hand-off to the OS is replaced, so
nothing opens a browser or a mail client during the run.
"""
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

from PySide6.QtCore import Qt

from PyReconstruct.modules.backend.func import error_report
from PyReconstruct.modules.gui.utils import errors

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("zebrafinch")]

REPORT = "PyReconstruct error report\nVersion:  1.24.0\n\nValueError: boom"


@pytest.fixture(autouse=True)
def fixed_context(monkeypatch):
    monkeypatch.setattr(error_report, "_context_lines", lambda: ["Version:  1.24.0"])
    # someone is there to see the window
    monkeypatch.delenv("PYRECON_UNATTENDED", raising=False)


@pytest.fixture
def opened(monkeypatch):
    urls = []
    def fake_open(url):
        urls.append(url)
        return True
    monkeypatch.setattr(errors, "_open_url", fake_open)
    return urls


def _dialog(qtbot, *args, **kwargs):
    dialog = errors.ErrorReportDialog(*args, **kwargs)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def _buttons(dialog):
    from PySide6.QtWidgets import QPushButton
    return {b.text(): b for b in dialog.findChildren(QPushButton)}


def test_the_window_has_the_four_buttons_and_reporting_is_the_default(qtbot):
    dialog = _dialog(qtbot, "<b>An error occurred</b>", REPORT)
    buttons = _buttons(dialog)
    assert set(buttons) == {
        "Report a bug on GitHub",
        "Email developers",
        "Copy report to clipboard",
        "Close",
    }
    assert buttons["Report a bug on GitHub"].isDefault()
    assert not buttons["Close"].isDefault()


def test_report_button_opens_the_bug_form_with_the_report(qtbot, opened):
    dialog = _dialog(qtbot, "<b>An error occurred</b>", REPORT)
    qtbot.mouseClick(_buttons(dialog)["Report a bug on GitHub"], Qt.LeftButton)
    assert len(opened) == 1
    parts = urlsplit(opened[0])
    assert parts.netloc + parts.path == "github.com/dustenhubbard/PyReconstruct/issues/new"
    query = parse_qs(parts.query, strict_parsing=True)
    assert query["template"] == ["bug.yml"]
    assert query["setup"] == ["Version:  1.24.0"]
    assert query["error"] == [REPORT]


def test_email_button_opens_a_mail_with_the_report(qtbot, opened):
    dialog = _dialog(qtbot, "<b>An error occurred</b>", REPORT)
    qtbot.mouseClick(_buttons(dialog)["Email developers"], Qt.LeftButton)
    assert len(opened) == 1
    parts = urlsplit(opened[0])
    assert (parts.scheme, parts.path) == ("mailto", "issues@pyreconstruct.org")
    query = parse_qs(parts.query, strict_parsing=True)
    assert query["subject"] == ["PyReconstruct error report"]
    assert query["body"] == [REPORT.replace("\n", "\r\n")]


def test_diagnostic_window_fills_the_setup_field_only(qtbot, opened, monkeypatch):
    # show_diagnostic_report hands its setup-only link through show_error_report;
    # exec is replaced by a click on the report button.
    def click_report(dialog):
        qtbot.addWidget(dialog)
        qtbot.mouseClick(_buttons(dialog)["Report a bug on GitHub"], Qt.LeftButton)
        return 0
    monkeypatch.setattr(errors.ErrorReportDialog, "exec", click_report)
    errors.show_diagnostic_report()
    query = parse_qs(urlsplit(opened[0]).query, strict_parsing=True)
    assert query["template"] == ["bug.yml"]
    assert query["setup"] == ["Version:  1.24.0"]
    assert "error" not in query


def test_summary_says_it_once_with_no_text_link():
    # The button replaces the old "open a bug report on GitHub" link, so the
    # window names the report path once (#470).
    crash = errors._standard_summary("<b>An error occurred</b>", REPORT)
    diagnostic = errors._standard_summary("<b>Diagnostic report</b>")
    for summary in (crash, diagnostic):
        assert "<a " not in summary and "href" not in summary
        assert "<b>Report a bug on GitHub</b>" in summary
        assert "<b>Email developers</b>" in summary
    assert "with this report already filled in" in crash
    assert "with your version and OS already filled in" in diagnostic


def test_open_url_hands_qt_the_link_unchanged(monkeypatch):
    # The links arrive percent-encoded; Qt must get them as they are, not
    # encoded a second time (a "%0D%0A" turned into "%250D%250A" would put the
    # escape codes in the mail instead of line breaks).
    from PySide6.QtCore import QUrl
    got = []

    class FakeDesktop:
        @staticmethod
        def openUrl(url):
            got.append(url)
            return True

    monkeypatch.setattr(errors, "QDesktopServices", FakeDesktop)
    for url in (
        error_report.mailto_for_report("issues@pyreconstruct.org", REPORT),
        error_report.issue_url_for_report("https://github.com/o/r/issues/new?template=bug.yml", REPORT),
    ):
        errors._open_url(url)
        assert got[-1].toString(QUrl.FullyEncoded) == url


# A link that cannot open (no mail program or browser set up). The click must not
# do nothing: a message names the address and offers the report as text, with the
# home folder and user name taken out as they are in the link (#470).
HOME_PATH = "/Users/zebrafinch/Series/dendrite.jser"
FULL = f"{REPORT}\nOSError: no space left: '{HOME_PATH}'"
CLEAN = f"{REPORT}\nOSError: no space left: '~/Series/dendrite.jser'"
ADDRESS = "issues@pyreconstruct.org"
LINKS = pytest.mark.parametrize("label, program", [
    ("Email developers", "email program"),
    ("Report a bug on GitHub", "web browser"),
])


@pytest.fixture
def refused(monkeypatch):
    """No link opens, and the clipboard starts with other text in it."""
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda url: False))
    monkeypatch.setattr(errors, "burst_confetti", lambda *args: None)
    QApplication.clipboard().setText("untouched")
    return QApplication.clipboard()


@pytest.fixture
def messages(monkeypatch):
    """Each message shown, as (text, button names). ``messages.press`` names the
    button to click in it, and ``messages.title`` is the last one's title."""
    class Messages(list):
        press = "Close"
        title = None

    shown = Messages()

    def answer(box):
        buttons = {button.text(): button for button in box.buttons()}
        shown.append((box.text(), set(buttons)))
        shown.title = box.windowTitle()
        buttons[shown.press].click()

    monkeypatch.setattr(errors.QMessageBox, "exec", answer)
    # The ready-made boxes would wait for a click.
    monkeypatch.setattr(errors.QMessageBox, "information", staticmethod(
        lambda parent, title, text, *buttons: shown.append((text, {"OK"}))))
    return shown


def _show_crash():
    errors.show_error_report("<b>An error occurred</b>", FULL)


def _show_failed_save():
    errors.show_save_error("The series was not saved.", FULL)


@LINKS
@pytest.mark.parametrize("show, clean", [
    (_show_crash, CLEAN),
    (_show_failed_save, CLEAN),
    (errors.show_diagnostic_report,
     "PyReconstruct diagnostic report\nVersion:  1.24.0\nPlatform: Linux-6.8.0-USER"),
], ids=["crash", "failed-save", "diagnostic"])
@pytest.mark.parametrize("press", ["Copy email text", "Close"])
def test_a_link_that_cannot_open_offers_the_report_without_names(
    qtbot, monkeypatch, refused, messages, label, program, show, clean, press,
):
    monkeypatch.setattr(error_report, "_context_lines", lambda: [
        "Version:  1.24.0", "Platform: Linux-6.8.0-zebrafinch"])
    messages.press = press

    def click(dialog):
        qtbot.addWidget(dialog)
        qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
        return 0

    monkeypatch.setattr(errors.ErrorReportDialog, "exec", click)
    show()
    [(text, buttons)] = messages
    assert buttons == {"Copy email text", "Close"}
    if sys.platform != "darwin":  # a message box has no title there
        assert messages.title == "Could not open link"
    assert f"could not open your {program}" in text
    assert "Copy email text" in text and ADDRESS in text
    assert refused.text() == (clean if press == "Copy email text" else "untouched")


@LINKS
def test_the_offered_text_is_the_whole_report(qtbot, refused, messages, label, program):
    # Many times what either link can hold.
    lines = [f"  line {n} of '{HOME_PATH}'" for n in range(2000)]
    messages.press = "Copy email text"
    dialog = _dialog(qtbot, "", "\n".join([REPORT, *lines]))
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    copied = refused.text()
    assert copied.splitlines() == [
        *REPORT.splitlines(), *(line.replace("/Users/zebrafinch", "~") for line in lines)]


@LINKS
def test_the_window_still_copies_the_full_report(qtbot, refused, messages, label, program):
    messages.press = "Copy email text"
    dialog = _dialog(qtbot, "", FULL)
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    assert refused.text() == CLEAN
    qtbot.mouseClick(_buttons(dialog)["Copy report to clipboard"], Qt.LeftButton)
    assert refused.text() == FULL


@LINKS
@pytest.mark.parametrize("missing", ["clipboard", "clean text"])
def test_with_nothing_to_copy_the_message_only_names_the_address(
    qtbot, monkeypatch, refused, messages, label, program, missing,
):
    dialog = _dialog(qtbot, "", FULL)
    if missing == "clipboard":
        monkeypatch.setattr(errors.QApplication, "clipboard", staticmethod(lambda: None))
    else:
        monkeypatch.setattr(error_report, "_text_cleaner", lambda: 1 / 0)
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    [(text, buttons)] = messages
    assert buttons == {"Close"}
    assert ADDRESS in text and "Copy" not in text
    assert refused.text() == "untouched"


@LINKS
@pytest.mark.parametrize("broken", ["message", "clipboard"])
def test_a_failure_while_offering_the_text_goes_no_further(
    qtbot, monkeypatch, refused, messages, label, program, broken,
):
    # An error that leaves a clicked button fails the test (pytest-qt).
    tried = []

    def fail(*args):
        tried.append(args)
        raise RuntimeError("broken")

    dialog = _dialog(qtbot, "", FULL)
    messages.press = "Copy email text"
    if broken == "message":
        monkeypatch.setattr(errors.QMessageBox, "exec", fail)
    else:
        class Clipboard:
            setText = fail
        monkeypatch.setattr(errors.QApplication, "clipboard", staticmethod(Clipboard))
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    assert len(tried) == 1
    assert refused.text() == "untouched"


@LINKS
def test_nothing_waits_for_a_click_when_nobody_is_there(
    qtbot, monkeypatch, refused, messages, label, program,
):
    monkeypatch.setenv("PYRECON_UNATTENDED", "1")
    dialog = _dialog(qtbot, "", FULL)
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    assert messages == []
    assert refused.text() == "untouched"


@LINKS
@pytest.mark.parametrize("key, copied", [(Qt.Key_Return, CLEAN), (Qt.Key_Escape, "untouched")])
def test_the_keys_in_the_message(qtbot, monkeypatch, refused, label, program, key, copied):
    # The message runs its own loop here, as it does for a person.
    from PySide6.QtCore import QTimer
    dialog = _dialog(qtbot, "", FULL)
    seen = []

    def press():
        [box] = [b for b in dialog.findChildren(errors.QMessageBox) if b.isVisible()]
        # A message that stays open fails here instead of waiting for a click.
        QTimer.singleShot(5000, box, lambda: seen.append("stuck") or box.reject())
        seen.append(box.defaultButton().text())
        qtbot.keyClick(box.defaultButton(), key)  # once: macOS animates Escape

    QTimer.singleShot(0, dialog, press)
    qtbot.mouseClick(_buttons(dialog)[label], Qt.LeftButton)
    assert seen == ["Copy email text"]
    assert refused.text() == copied
