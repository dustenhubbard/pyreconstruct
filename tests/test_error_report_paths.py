"""An error report sent by email or on GitHub names no home folder and no user.

Each test raises a real exception and reads the links the error window opens.
The person is "zebrafinch" unless a test says otherwise. ``_raise`` runs code
under a made-up file name, so its traceback has that platform's paths.
"""
import getpass
import os
import sys
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QPlainTextEdit

import mail_guard
from PyReconstruct.modules.backend.func import error_report, logging_setup
from PyReconstruct.modules.constants import developers_email, gh_bug_form
from PyReconstruct.modules.gui.utils import errors

pytestmark = pytest.mark.gui

MAC, LINUX, WINDOWS = "/Users/zebrafinch", "/home/zebrafinch", r"C:\Users\zebrafinch"


def _person(monkeypatch, name, home):
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, home)
    for variable in ("USER", "LOGNAME", "USERNAME", "LNAME"):
        monkeypatch.setenv(variable, name)
    assert getpass.getuser() == name


@pytest.fixture(autouse=True)
def zebrafinch(monkeypatch):
    _person(monkeypatch, "zebrafinch", MAC)


def _raise(filename, code, **names):
    try:
        exec(compile(code, filename, "exec"), names)
    except Exception as error:
        return error
    raise AssertionError("nothing was raised")


def _links(report):
    """The report as each link carries it, from the bug form and from the email."""
    form = error_report.issue_url_for_report(gh_bug_form, report)
    mail = error_report.mailto_for_report(developers_email, report)
    assert len(form) <= error_report.ISSUE_URL_MAX_CHARS
    assert len(mail) <= error_report.MAILTO_MAX_CHARS
    fields = [parse_qs(urlsplit(link).query) for link in (form, mail)]
    return fields[0]["error"][0], fields[1]["body"][0].replace("\r\n", "\n")


def _sent(error):
    form, mail = _links(error_report.build_error_report_from_exception(error))
    assert form == mail
    return form


def _message_sent(text):
    """What is sent of an exception's message, after "OSError: "."""
    return _sent(_raise("<test>", "raise OSError(text)", text=text)).split("OSError: ", 1)[1]


@pytest.mark.parametrize("button", ["_report_btn", "_email_btn"])
def test_the_buttons_send_no_name_and_the_window_and_log_keep_it_all(
    qtbot, monkeypatch, tmp_path, button,
):
    links, shown = [], []
    log = tmp_path / "error.log"
    monkeypatch.delenv("PYRECON_UNATTENDED", raising=False)
    monkeypatch.setattr(errors, "_reported_signatures", set())
    monkeypatch.setattr(sys, "__excepthook__", lambda *args: None)
    monkeypatch.setattr(logging_setup, "log_file_path", lambda: log)
    monkeypatch.setattr(errors, "burst_confetti", lambda *args: None)
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(
        lambda url: links.append(url.toString(QUrl.FullyEncoded)) or True))

    def click(dialog):
        qtbot.addWidget(dialog)
        shown.append(dialog.findChild(QPlainTextEdit).toPlainText())
        qtbot.mouseClick(getattr(dialog, button), Qt.LeftButton)
        qtbot.mouseClick(dialog._copy_btn, Qt.LeftButton)
        return 0

    monkeypatch.setattr(errors.ErrorReportDialog, "exec", click)
    error = _raise(
        f"{MAC}/Code/PyReconstruct/PyReconstruct/modules/gui/main/main_window.py",
        "\n" * 41 + "open(path)", path=f"{MAC}/Series/dendrite.jser")
    errors.customExcepthook(type(error), error, error.__traceback__)

    [link], [full] = links, shown
    [text] = parse_qs(urlsplit(link).query)["error" if button == "_report_btn" else "body"]
    assert "zebrafinch" not in link.lower()
    assert 'File "PyReconstruct/modules/gui/main/main_window.py", line 42, in <module>' in text
    assert "FileNotFoundError: [Errno 2] No such file or directory: '~/Series/dendrite.jser'" in text

    assert full == error_report.build_error_report_from_exception(error)
    assert f'"{MAC}/Code/PyReconstruct/PyReconstruct/modules' in full
    assert QApplication.clipboard().text() == full
    assert log.read_text(encoding="utf-8") == f"\n{full}\n"


@pytest.mark.parametrize("home", [MAC, LINUX, WINDOWS])
@pytest.mark.parametrize("own", [True, False], ids=["this-computer", "another"])
@pytest.mark.parametrize("folder, shown", [
    ("/Code/PyReconstruct/PyReconstruct/modules/gui/x.py", "PyReconstruct/modules/gui/x.py"),
    ("/PyReconstruct/PyReconstruct/run.py", "PyReconstruct/run.py"),
    ("/venv/site-packages/PyReconstruct/modules/x.py", "PyReconstruct/modules/x.py"),
    ("/Code/PyReconstruct/.venv/numpy/x.py", "~/Code/PyReconstruct/.venv/numpy/x.py"),
    ("/python3.11/json/decoder.py", "~/python3.11/json/decoder.py"),
])
def test_each_file_and_line_is_still_named(monkeypatch, home, own, folder, shown):
    if own:
        monkeypatch.setenv("HOME", home)
        monkeypatch.setenv("USERPROFILE", home)
    else:
        _person(monkeypatch, "casey", "/data/casey")
    if home == WINDOWS:
        folder = folder.replace("/", "\\")
        if shown.startswith("~"):
            shown = shown.replace("/", "\\")
    text = _sent(_raise(home + folder, "\n\nraise KeyError('dendrite')"))
    assert f'  File "{shown}", line 3, in <module>' in text
    assert text.endswith("KeyError: 'dendrite'")
    assert "zebrafinch" not in text


@pytest.mark.parametrize("text, sent", [
    ("can't read /Users/zebrafinch/a.jser", "can't read ~/a.jser"),
    ("can't read /Users/zebrafinch.", "can't read ~."),
    (r"can't read C:\Users\zebrafinch\a.jser", r"can't read ~\a.jser"),
    (r"['C:\\Users\\zebrafinch\\a.jser']", r"['~\\a.jser']"),
    (r"c:\users\ZebraFinch\a.jser", r"~\a.jser"),
    ("C:/Users/zebrafinch/a.jser", "~/a.jser"),
    (r"\\?\C:\Users\zebrafinch\a.jser", r"\\?\~\a.jser"),
    (r"C:\Users\ZEBRAF~1\AppData\Local\Temp\t", r"~\AppData\Local\Temp\t"),
    (r"D:\Profiles\ZEBRAF~1\t", r"D:\Profiles\USER\t"),
    ("/users/ZEBRAFINCH/a.jser", "~/a.jser"),
    ("file:///Users/zebrafinch/a.jser", "file:~/a.jser"),
    ("/private/var/folders/q1/x_0/T/tmp1", "/private/var/folders/q1/x_0/T/tmp1"),
    ("/tmp/pytest-of-zebrafinch/a", "/tmp/pytest-of-USER/a"),
    ("/scratch/zebrafinch/a.jser", "/scratch/USER/a.jser"),
    ("zebrafinch_axon.jser is open by Zebrafinch", "USER_axon.jser is open by USER"),
    ("'/home/heron' -> '/home/egret/b'", "'~' -> '~/b'"),
    ("/home/heron:/home/egret", "~:~"),
    (r"'C:\Users\Blue Heron\a.jser'", r"'~\a.jser'"),
    ("'/Users/Blue Heron'", "'~'"),
    (r'"C:\\Users\\O' + r"'Heron\\a.jser" + '"', r'"~\\a.jser"'),
    ("/Volumes/Old Mac/Users/heron/a.jser", "/Volumes/Old Mac/Users/USER/a.jser"),
    (r"\\server\home\heron\a.jser", r"\\server\home\USER\a.jser"),
    ("no home here, 3 users/section", "no home here, 3 users/section"),
])
def test_a_path_in_the_message(text, sent):
    assert _message_sent(text) == sent


def test_a_home_folder_somewhere_else_and_one_that_is_a_link(monkeypatch, tmp_path):
    real = tmp_path / "labdisk" / "people" / "finch homes"
    real.mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(real)
    _person(monkeypatch, "zebrafinch", str(link))
    assert _message_sent(f"no {link}/a.jser or '{os.path.realpath(real)}/b.jser'") == (
        "no ~/a.jser or '~/b.jser'")
    assert _message_sent(f"no {link}s/a.jser").endswith("links/a.jser")


@pytest.mark.parametrize("name, message, sent", [
    ("list", "'list' object has no list: /Users/list/list/a", "'list' object has no list: ~/USER/a"),
    ("gui", "no gui in '/scratch/gui/gui-1.jser'", "no gui in '/scratch/USER/gui-1.jser'"),
    ("sam", "the same sam: /work/sam, /media/My Disk/sam/a", "the same sam: /work/USER, /media/My Disk/USER/a"),
    ("section", "section 4 is locked", "section 4 is locked"),
])
def test_a_name_that_is_also_a_word_is_only_taken_from_paths(monkeypatch, name, message, sent):
    _person(monkeypatch, name, f"/Users/{name}")
    error = _raise(
        f"/Users/{name}/Code/PyReconstruct/modules/{name}/{name}.py",
        "raise OSError(text)", text=message)
    text = _sent(error)
    assert f'File "PyReconstruct/modules/{name}/{name}.py", line 1' in text
    assert text.endswith(f"\nOSError: {sent}")


def test_every_part_of_a_chain_is_cleaned():
    first = _raise(f"{LINUX}/one.py", "raise KeyError(path)", path=f"{WINDOWS}\\a")
    second = _raise(f"{MAC}/two.py", "raise ValueError(path) from first", path=f"{MAC}/b", first=first)
    text = _sent(second)
    assert "zebrafinch" not in text
    for part in ('File "~/one.py"', r"KeyError: '~\\a'", "direct cause", 'File "~/two.py"', "ValueError: ~/b"):
        assert part in text


def test_a_long_report_is_cleaned_before_it_is_cut():
    # The cut lands at every place in a line as the first path gets longer.
    for extra in range(60):
        lines = "\n".join(f"{MAC}/Series/{i}.jser" for i in range(900))
        error = _raise(f"{MAC}/{'x' * extra}.py", "raise OSError(text)", text=lines)
        for text in _links(error_report.build_error_report_from_exception(error)):
            assert error_report.REPORT_TRIM_MARKER in text
            assert "finch" not in text and "/Users" not in text
            assert text.endswith("~/Series/899.jser")


def test_the_setup_field_and_the_subject_are_cleaned_too(monkeypatch):
    monkeypatch.setattr(error_report, "_context_lines", lambda: ["Platform: Linux-6.8.0-zebrafinch"])
    fields = parse_qs(urlsplit(error_report.prefilled_issue_url(gh_bug_form)).query)
    assert fields["setup"] == ["Platform: Linux-6.8.0-USER"]
    # A failed save whose report could not be built shows its message instead.
    link = error_report.mailto_for_report(developers_email, f"Save failed: {MAC}/a.jser")
    assert parse_qs(urlsplit(link).query)["subject"] == ["Save failed: ~/a.jser"]


def test_a_report_that_cannot_be_cleaned_is_left_out(monkeypatch):
    report = error_report.build_error_report_from_exception(
        _raise(f"{MAC}/a.py", "raise OSError(text)", text=MAC))

    def boom(*_args):
        raise RuntimeError("no home")

    monkeypatch.setattr(os.path, "expanduser", boom)
    form = error_report.issue_url_for_report(gh_bug_form, report)
    mail = error_report.mailto_for_report(developers_email, report)
    monkeypatch.undo()
    assert form == gh_bug_form
    assert mail == f"mailto:{developers_email}"


def test_the_link_guard_refuses_a_github_link():
    def real(*_args):
        raise AssertionError("opened")

    assert mail_guard.guarded(real)(QUrl(gh_bug_form)) is True
    [link] = mail_guard.take_attempts()
    assert link == gh_bug_form
