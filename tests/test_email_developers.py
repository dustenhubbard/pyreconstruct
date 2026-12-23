"""Help > Diagnostics > Email developers: a bug report or feature request email.

Each row opens a new, editable email in the person's own mail program. These
tests trigger the live menu actions and read the link handed to Qt, which is
all PyReconstruct ever does with it: nothing is sent, attached or recorded.
"""

import os
import platform
import sys
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import refuse_mail_links
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from PyReconstruct.modules.backend.func import error_report
from PyReconstruct.modules.backend.updater import install_info
from PyReconstruct.modules.gui.main.menu_search import collect_menu_commands, matches

pytestmark = pytest.mark.gui

ADDRESS = "issues@pyreconstruct.org"
ROWS = {
    "Bug report...": (
        "PyReconstruct bug report",
        ["What happened?", "What did you expect?", "How can we make it happen again?"],
        "Write the steps, or attach a short screen recording",
    ),
    "Feature request...": (
        "PyReconstruct feature request",
        ["What are you trying to do, and how do you do it now?", "What would help?"],
        "If it's easier to show, attach a short screen recording",
    ),
}
KINDS = pytest.mark.parametrize("label", list(ROWS))


@pytest.fixture(autouse=True)
def unattended(monkeypatch):
    """An exception in a menu action fails the test's own checks. Otherwise it
    would open the error window, which waits for a click."""
    monkeypatch.setenv("PYRECON_UNATTENDED", "1")


def _trigger(window, label):
    path = "Help > Diagnostics > Email developers > " + label.removesuffix("...")
    [action] = [a for p, _, _, a in collect_menu_commands(window.menubar) if p == path]
    assert action.text() == label
    action.trigger()


@pytest.fixture
def opened(monkeypatch):
    """The links handed to Qt, which reports that a mail program took them.

    No message may follow, so one that does fails here instead of waiting for
    a click.
    """
    links, shown = [], []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    monkeypatch.setattr(
        QDesktopServices, "openUrl",
        staticmethod(lambda url: links.append(url.toString(QUrl.FullyEncoded)) or True),
    )
    yield links
    assert shown == []


def _read(link):
    parts = urlsplit(link)
    assert (parts.scheme, parts.path) == ("mailto", ADDRESS)
    fields = parse_qs(parts.query, strict_parsing=True)
    # Two fields and no others: no attachment, no second recipient.
    assert sorted(fields) == ["body", "subject"]
    return fields["subject"][0], fields["body"][0]


def _asks_everything(label, body):
    _, questions, recording = ROWS[label]
    lines = body.split("\r\n")
    at = [next(i for i, line in enumerate(lines) if line.startswith(q)) for q in questions]
    assert at == sorted(at)
    for i in at:
        assert lines[i + 1:i + 3] == ["", ""]  # room to answer
    assert recording in body
    assert "say what you're doing" in body
    assert "check it for anything private" in body
    return lines


@KINDS
def test_each_row_opens_a_filled_in_email(main_window, opened, label):
    _trigger(main_window, label)
    [link] = opened
    assert "+" not in link and "%0D%0A" in link
    subject, body = _read(link)
    assert subject == ROWS[label][0]
    assert "\n" not in body.replace("\r\n", "")
    lines = _asks_everything(label, body)
    assert lines[-3:] == [
        f"Version:  {install_info.current_version_str() or 'unknown'}",
        f"Platform: {platform.platform()}",
        f"Python:   {platform.python_version()}",
    ]


@pytest.mark.parametrize("query", ["email bug", "email feature", "email developers"])
def test_menu_search_finds_the_rows(main_window, query):
    found = {
        path.rsplit(" > ", 1)[1]
        for path, *_ in collect_menu_commands(main_window.menubar) if matches(query, path)
    }
    expected = {"Bug report", "Feature request"}
    if query != "email developers":
        expected = {next(name for name in expected if query.split()[1] in name.lower())}
    assert found == expected


@KINDS
def test_no_path_or_name_reaches_the_email(
    main_window, opened, monkeypatch, tmp_path, label,
):
    home = tmp_path / "home-zebrafinch"
    home.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for name in ("USER", "LOGNAME", "USERNAME"):
        monkeypatch.setenv(name, "zebrafinch")
    monkeypatch.setattr(platform, "node", lambda: "zebrafinch-host")
    monkeypatch.chdir(home)
    series = main_window.series
    monkeypatch.setattr(series, "name", "zebrafinch-series")
    monkeypatch.setattr(series, "jser_fp", str(home / "zebrafinch-series.jser"))
    assert Path.home() == home and os.getcwd().endswith("home-zebrafinch")

    _trigger(main_window, label)
    subject, body = _read(opened[0])
    text = subject + body
    assert "zebrafinch" not in text.lower()
    assert "/" not in text and "\\" not in text


@KINDS
@pytest.mark.parametrize("filler", ["x", " ", "+", "é", "\U0001f600"])
def test_long_setup_values_never_push_out_a_question(
    main_window, opened, monkeypatch, label, filler,
):
    version, system = "1.24.0.dev20261223", "Linux-6.8.0"
    monkeypatch.setattr(
        install_info, "current_version_str", lambda: version + filler * 3000)
    monkeypatch.setattr(platform, "platform", lambda: system + filler * 3000)
    _trigger(main_window, label)
    assert len(opened[0]) <= error_report.MAILTO_MAX_CHARS
    _, body = _read(opened[0])
    _asks_everything(label, body)
    assert f"Version:  {version}" in body
    assert f"Platform: {system}" in body


@KINDS
def test_an_unknown_version_says_so(main_window, opened, monkeypatch, label):
    monkeypatch.setattr(install_info, "current_version_str", lambda: None)
    _trigger(main_window, label)
    assert "\r\nVersion:  unknown\r\n" in _read(opened[0])[1]


def _boom(*_args):
    raise RuntimeError("lookup failed")


@KINDS
@pytest.mark.parametrize("fails", ["one", "all", "builder"])
def test_a_failed_lookup_still_opens_the_questions(
    main_window, opened, monkeypatch, label, fails,
):
    if fails == "builder":
        monkeypatch.setattr(error_report, "_context_lines", _boom)
    else:
        monkeypatch.setattr(platform, "platform", _boom)
    if fails == "all":
        monkeypatch.setattr(install_info, "current_version_str", _boom)
    _trigger(main_window, label)
    subject, body = _read(opened[0])
    assert subject == ROWS[label][0]
    _asks_everything(label, body)
    assert ("Version:  " in body) == (fails == "one")
    assert ("Please add your PyReconstruct version" in body) == (fails != "one")


@KINDS
@pytest.mark.parametrize("copy", [True, False])
def test_no_mail_program_shows_the_address_and_offers_the_text(
    main_window, monkeypatch, label, copy,
):
    links, shown = [], []
    monkeypatch.setattr(
        QDesktopServices, "openUrl",
        staticmethod(lambda url: links.append(url.toString(QUrl.FullyEncoded)) or False),
    )

    def answer(box):
        shown.append((box.windowTitle(), box.text()))
        buttons = {button.text(): button for button in box.buttons()}
        assert set(buttons) == {"Copy email text", "Close"}
        assert box.defaultButton() is buttons["Copy email text"]
        buttons["Copy email text" if copy else "Close"].click()

    monkeypatch.setattr(QMessageBox, "exec", answer)
    clipboard = QApplication.clipboard()
    clipboard.setText("untouched")
    _trigger(main_window, label)

    [(title, text)] = shown
    if sys.platform != "darwin":  # message boxes have no title on macOS
        assert title == "Could not open email"
    assert ADDRESS in text and "Copy email text" in text
    subject, body = _read(links[0])
    body = body.replace("\r\n", "\n")
    assert clipboard.text() == (
        f"To: {ADDRESS}\nSubject: {subject}\n\n{body}" if copy else "untouched"
    )


@KINDS
def test_opening_an_email_leaves_the_clipboard_alone(main_window, opened, label):
    clipboard = QApplication.clipboard()
    clipboard.setText("untouched")
    _trigger(main_window, label)
    assert len(opened) == 1
    assert clipboard.text() == "untouched"


@pytest.mark.parametrize("hand_over", [
    # looked up when called: a function bound here would be the real one, from
    # before the suite's own guard replaced it
    lambda link: QDesktopServices.openUrl(QUrl(link)),
    lambda link: webbrowser.open(link),
], ids=["qt", "webbrowser"])
def test_a_test_that_opens_a_mail_link_fails(hand_over):
    # Never call the real functions here: they would open the mail program.
    assert QDesktopServices.openUrl.__name__ == webbrowser.open.__name__ == "open_link"
    with pytest.raises(pytest.fail.Exception, match="real mail program"):
        with refuse_mail_links():
            hand_over(f"mailto:{ADDRESS}")
