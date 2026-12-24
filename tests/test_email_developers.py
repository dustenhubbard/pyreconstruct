"""Help > Diagnostics > Email developers: a bug report or feature request email.

Each row opens a new, editable email in the person's own mail program. These
tests trigger the live menu actions and read the link handed to Qt, which is
all PyReconstruct ever does with it: nothing is sent, attached or recorded.
"""

import os
import platform
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import mail_guard
import pytest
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

    def accept(url):
        links.append(url.toString(QUrl.FullyEncoded))
        # Someone is there from here on, as in _refuse_links: with nobody
        # there, a wrong message would only be printed.
        monkeypatch.delenv("PYRECON_UNATTENDED")
        return True

    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(accept))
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


def _setup(body):
    """The setup lines, as {name: value}."""
    lines = body.replace("\r\n", "\n").split("About your setup\n")[1].splitlines()
    setup = dict(re.fullmatch(r"(\w+): (\S.*)", line).groups() for line in lines)
    assert list(setup) == ["Version", "System", "Release", "Machine", "Python"]
    return setup


ASK = "unknown, please add it"


@KINDS
def test_each_row_opens_a_filled_in_email(main_window, opened, label):
    _trigger(main_window, label)
    [link] = opened
    assert "+" not in link and "%0D%0A" in link
    subject, body = _read(link)
    assert subject == ROWS[label][0]
    assert "\n" not in body.replace("\r\n", "")
    _asks_everything(label, body)
    setup = _setup(body)
    version = install_info.current_version_str()
    if version in (None, "0.0.0+unknown"):
        assert setup["Version"] == ASK
    else:  # a build made without tags says "unknown" before its commit
        assert setup["Version"] == version.replace("+unknown.", "+")
    assert setup["System"] == {"darwin": "macOS", "win32": "Windows"}.get(sys.platform, "Linux")
    assert setup["Python"] == ".".join(map(str, sys.version_info[:3]))
    assert re.match(r"\d+", setup["Release"])
    assert setup["Machine"] == install_info.arch_key()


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
    monkeypatch.setattr(platform, "python_version", lambda: "9.8.7+zebrafinch")
    monkeypatch.chdir(home)
    series = main_window.series
    monkeypatch.setattr(series, "name", "zebrafinch-series")
    monkeypatch.setattr(series, "jser_fp", str(home / "zebrafinch-series.jser"))
    assert Path.home() == home and os.getcwd().endswith("home-zebrafinch")

    _trigger(main_window, label)
    subject, body = _read(opened[0])
    assert _setup(body)["Python"] == ".".join(map(str, sys.version_info[:3]))
    text = subject + body
    assert "zebrafinch" not in text.lower()
    assert "/" not in text and "\\" not in text


def _refuse_links(monkeypatch):
    """Report every link as refused, to a person who is there to see the
    message, and return the list the links go to.

    Someone is there only from the refusal on: an error before it would
    otherwise open the error window, which waits for a click.
    """
    links = []

    def refuse(url):
        links.append(url.toString(QUrl.FullyEncoded))
        monkeypatch.delenv("PYRECON_UNATTENDED")
        return False

    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(refuse))
    return links


def _drafts(monkeypatch, window, label):
    """The setup lines of the opened email and of the copied text, which must
    be the same email, and a link within the limit."""
    links = _refuse_links(monkeypatch)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: box.defaultButton().click())
    _trigger(window, label)
    [link] = links
    assert len(link) <= error_report.MAILTO_MAX_CHARS
    subject, body = _read(link)
    assert subject == ROWS[label][0]
    _asks_everything(label, body)
    copied = QApplication.clipboard().text()
    assert copied == f"To: {ADDRESS}\nSubject: {subject}\n\n" + body.replace("\r\n", "\n")
    return _setup(body), copied


DEV = "1.27.0.dev202612230558"


@KINDS
@pytest.mark.parametrize("version, shown", [
    ("1.24.0", "1.24.0"),
    ("1.25.0rc2", "1.25.0rc2"),
    (DEV, DEV),
    (f"{DEV}+g50605f411.d20261223", f"{DEV}+g50605f411.d20261223"),
    (f"{DEV}+g50605f411", f"{DEV}+g50605f411"),
    ("1.27.0+casey.labhost", "1.27.0"),
    ("1.27.0+casey.g50605f411.labhost", "1.27.0+g50605f411"),
    ("1.27.0+gcasey.dlabhost", "1.27.0"),
    ("0.0.0+unknown", ASK),
    ("0.0.0+unknown.gb4f45cf44", "0.0.0+gb4f45cf44"),
    ("1.27.0+" + "casey" * 600, "1.27.0"),
    ("1.27.0+" + ".".join(["g50605f411"] * 300), ASK),
    ("1." + "7" * 3000, ASK),
    ("1.27.0 /home/casey/labhost", ASK),
    ("casey-labhost", ASK),
    ("1.27.0\nlabhost", ASK),
    ("\U0001f600" * 3000, ASK),
    ("\ud800", ASK),
    ("", ASK),
    (None, ASK),
])
def test_only_our_own_version_parts_reach_the_email(
    main_window, monkeypatch, label, version, shown,
):
    monkeypatch.setattr(install_info, "current_version_str", lambda: version)
    setup, copied = _drafts(monkeypatch, main_window, label)
    assert setup["Version"] == shown
    assert ASK not in (setup["Release"], setup["Machine"], setup["Python"])
    assert "casey" not in copied and "labhost" not in copied


@KINDS
@pytest.mark.parametrize("system, release, shown", [
    ("linux", "6.8.0-casey-labhost", "6.8.0"),
    ("linux", "6.8.0-49-generic", "6.8.0"),
    ("linux", "6.8.0" + "-casey" * 600, "6.8.0"),
    ("linux", "casey-labhost", ASK),
    ("linux", "/home/casey", ASK),
    ("linux", "9" * 3000, ASK),
    ("linux", "6.8.1234567-generic", ASK),
    ("linux", "6.1.2.3.4-generic", ASK),
    ("darwin", ("27.4", ("", "", ""), "arm64"), "27.4"),
    ("darwin", ("27.4 casey", ("", "", ""), "arm64"), ASK),
    ("darwin", ("", ("", "", ""), ""), ASK),
])
def test_only_the_system_and_its_numbers_reach_the_email(
    monkeypatch, main_window, label, system, release, shown,
):
    name = {"linux": "Linux", "darwin": "macOS"}[system]
    look_up = {"linux": "release", "darwin": "mac_ver"}[system]
    monkeypatch.setattr(install_info, "os_key", lambda: name.lower())
    monkeypatch.setattr(platform, look_up, lambda: release)
    monkeypatch.setattr(platform, "node", lambda: "labhost")
    setup, copied = _drafts(monkeypatch, main_window, label)
    assert (setup["System"], setup["Release"]) == (name, shown)
    assert "casey" not in copied and "labhost" not in copied


def _on_windows(monkeypatch, product_type, build, name="10"):
    # "10" is what Python 3.11 calls Windows 11 and new Servers. Given here, not
    # looked up: on a real Windows, Python answers with that computer's own build.
    monkeypatch.setattr(platform, "win32_ver", lambda: (name, build, "", ""))
    monkeypatch.setattr(platform, "release", lambda: name)
    windows = SimpleNamespace(product_type=product_type)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: windows, raising=False)
    monkeypatch.setattr(install_info, "os_key", lambda: "windows")


@KINDS
@pytest.mark.parametrize("name, build, product_type, shown", [
    ("10", "10.0.19045", 1, "10 (10.0.19045)"),
    ("10", "10.0.21999", 1, "10 (10.0.21999)"),
    ("10", "10.0.22000", 1, "11 (10.0.22000)"),
    ("10", "10.0.22631", 1, "11 (10.0.22631)"),
    ("10", "10.0.26200", 1, "11 (10.0.26200)"),
    # Newer Pythons give a Server its own name. The email never does.
    ("10", "10.0.20348", 3, "10.0.20348"),  # Server 2022
    ("2022Server", "10.0.20348", 3, "10.0.20348"),
    ("10", "10.0.26100", 3, "10.0.26100"),  # Server 2025
    ("2025Server", "10.0.26100", 3, "10.0.26100"),
    ("10", "10.0.26100", 2, "10.0.26100"),  # a Server that is a domain controller
    ("2025Server", "10.0.26100", 2, "10.0.26100"),
    ("8.1", "6.3.9600", 1, "6.3.9600"),
    ("10", "6.3.9600", 1, "6.3.9600"),
    ("10", "10.1.30000", 1, "10.1.30000"),
])
def test_windows_is_named_from_its_build(
    monkeypatch, main_window, label, name, build, product_type, shown,
):
    _on_windows(monkeypatch, product_type, build, name)
    setup, _ = _drafts(monkeypatch, main_window, label)
    assert (setup["System"], setup["Release"]) == ("Windows", shown)


@KINDS
@pytest.mark.parametrize("build", [
    "10.0.1234567", "10.0.26100.lab", "10.0.26100.2.4", "10.0.26100.2", "10.0", "10.y",
    "casey", "",
])
def test_an_odd_windows_build_is_asked_for(monkeypatch, main_window, label, build):
    _on_windows(monkeypatch, 1, build)
    setup, copied = _drafts(monkeypatch, main_window, label)
    assert (setup["System"], setup["Release"]) == ("Windows", ASK)
    assert "casey" not in copied


def _boom(*_args):
    raise RuntimeError("lookup failed")


@KINDS
@pytest.mark.parametrize("failed, breaks", [
    (["Version"], [(install_info, "current_version_str", _boom)]),
    (["System", "Release"], [(install_info, "os_key", _boom)]),
    (["Release"], [(error_report, "_email_release", _boom)]),
    (["Release"], [(platform, name, _boom) for name in ("release", "mac_ver", "win32_ver")]),
    (["Machine"], [(install_info, "arch_key", _boom)]),
    (["Machine"], [(install_info, "arch_key", lambda: "casey-labhost")]),
], ids=["version", "system", "release", "release-calls", "machine", "machine-odd"])
def test_a_failed_lookup_asks_for_that_value_and_keeps_the_others(
    main_window, monkeypatch, label, failed, breaks,
):
    monkeypatch.setattr(install_info, "current_version_str", lambda: DEV)
    for owner, name, fake in breaks:
        monkeypatch.setattr(owner, name, fake)
    setup, copied = _drafts(monkeypatch, main_window, label)
    assert [name for name, value in setup.items() if value == ASK] == failed
    assert "casey" not in copied


@KINDS
@pytest.mark.parametrize("copy", [True, False])
def test_no_mail_program_shows_the_address_and_offers_the_text(
    main_window, monkeypatch, label, copy,
):
    links, shown = _refuse_links(monkeypatch), []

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
    [link] = links  # one try, no second route
    subject, body = _read(link)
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


def _refuse(_url):
    return False


@KINDS
@pytest.mark.parametrize("launcher", [_refuse, _boom], ids=["refused", "raised"])
def test_a_refused_link_never_waits_when_nobody_is_there(
    main_window, monkeypatch, capsys, label, launcher,
):
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(launcher))
    clipboard = QApplication.clipboard()
    clipboard.setText("untouched")
    capsys.readouterr()
    _trigger(main_window, label)
    assert shown == []
    assert clipboard.text() == "untouched"
    assert capsys.readouterr().out == f"Could not open an email to {ADDRESS}\n"


@pytest.mark.parametrize("args, kwargs", [
    ((QUrl("https://example.invalid/a"),), {}),
    (("https://example.invalid/a",), {}),
    ((), {"url": "https://example.invalid/a"}),
    (("https://example.invalid/a", 2), {"autoraise": False}),
    ((), {}),
], ids=["qurl", "str", "by-name", "all-arguments", "none"])
def test_the_mail_guard_passes_other_calls_on_unchanged(args, kwargs):
    calls, result = [], object()
    launcher = mail_guard.guarded(lambda *a, **k: calls.append((a, k)) or result)
    assert launcher(*args, **kwargs) is result
    assert calls == [(args, kwargs)]
    assert mail_guard.take_attempts() == []


@pytest.mark.parametrize("args, kwargs", [
    ((QUrl(f"mailto:{ADDRESS}"),), {}),
    ((f"MailTo:{ADDRESS}",), {}),
    ((), {"url": f" mailto:{ADDRESS}"}),
], ids=["qurl", "str", "by-name"])
def test_the_mail_guard_records_a_mail_link(args, kwargs):
    launcher = mail_guard.guarded(_boom)
    assert launcher(*args, **kwargs) is True
    [link] = mail_guard.take_attempts()
    assert ADDRESS in link
    assert mail_guard.take_attempts() == []


# Stand-ins that go under both launchers before the guard, so that a broken
# guard reaches these and never a real mail program.
SINKS = """
import webbrowser
from PySide6.QtGui import QDesktopServices

def reach(*args, **kwargs):
    with open("reached.txt", "a") as file:
        print(args, kwargs, file=file)
    return True

QDesktopServices.openUrl = staticmethod(reach)
webbrowser.open = reach

def pytest_sessionfinish(session):
    if not hasattr(session.config, "workerinput"):
        with open("counted.txt", "w") as file:
            file.write(str(session.testsfailed))
"""
SAVED_EARLY = f"""
import webbrowser
import pytest
from PySide6.QtGui import QDesktopServices

LINK = "mailto:{ADDRESS}"

def test_default_argument_qt(launch=QDesktopServices.openUrl):
    assert launch(LINK)

def test_default_argument_webbrowser(launch=webbrowser.open):
    assert launch(LINK)

@pytest.mark.parametrize("launch", [QDesktopServices.openUrl, webbrowser.open])
def test_parametrized(launch):
    assert launch(LINK)

def test_opens_nothing():
    webbrowser.open("https://example.invalid/")

@pytest.mark.xfail(reason="another defect")
def test_expected_failure():
    webbrowser.open(LINK)
    assert False

@pytest.fixture
def fails_on_teardown():
    yield
    webbrowser.open(LINK)
    raise ValueError("teardown marker")

def test_own_failure(fails_on_teardown):
    pass

@pytest.mark.xfail(reason="another defect")
def test_expected_failure_on_teardown(fails_on_teardown):
    pass

@pytest.fixture(scope="module")
def opens_on_teardown():
    yield
    webbrowser.open(LINK)

def test_fixture(opens_on_teardown):
    pass

def test_last():  # the module's fixtures end here
    pass
"""


@pytest.mark.parametrize("workers", [[], ["-n", "1"]], ids=["one-process", "a-worker"])
def test_a_launcher_saved_early_or_used_while_collecting_fails(tmp_path, workers):
    (tmp_path / "sinks.py").write_text(SINKS)
    (tmp_path / "test_saved_early.py").write_text(SAVED_EARLY)
    (tmp_path / "test_while_collecting.py").write_text(
        f"import webbrowser\nwebbrowser.open('mailto:{ADDRESS}')\ndef test_x(): pass\n")
    (tmp_path / "test_while_failing.py").write_text(
        f"import webbrowser\nwebbrowser.open('mailto:{ADDRESS}')\n1 / 0  # import marker\n")
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    env["PYTHONPATH"] = os.pathsep.join(
        [str(tmp_path), str(Path(__file__).parent), str(Path(__file__).parents[1])])
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "sinks", "-p", "conftest", "-rA",
         "--color=no", *workers, "--continue-on-collection-errors", "--basetemp", str(tmp_path / "base"),
         str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    out = run.stdout + run.stderr
    assert run.returncode == 1, out
    failed = set(re.findall(r"^ERROR test_saved_early\.py::(\w+)", out, re.M))
    assert failed == {
        "test_default_argument_qt", "test_default_argument_webbrowser",
        "test_parametrized", "test_last", "test_expected_failure",
        "test_own_failure", "test_expected_failure_on_teardown",
    }, out
    for module in ("test_while_collecting", "test_while_failing"):
        assert re.search(rf"^ERROR {module}\.py", out, re.M), out
    assert "10 errors" in out, out
    # What the exit code goes by. pytest leaves out a report it still calls xfail.
    assert (tmp_path / "counted.txt").read_text() == "10", out
    # The guard's text is added to a failure of its own, never in its place.
    # The summary is left out: with CI set, pytest repeats some failures there in full.
    failures = out.partition(" short test summary info ")[0]
    refusals = re.findall(r"^tests/mail_guard\.py refused \['mailto:.* phase$", failures, re.M)
    assert len(refusals) == 10, out
    assert failures.count("ValueError: teardown marker") == 2, out
    assert "ZeroDivisionError" in failures, out
    # Only the ordinary link got past the guard.
    assert (tmp_path / "reached.txt").read_text() == "('https://example.invalid/',) {}\n"
