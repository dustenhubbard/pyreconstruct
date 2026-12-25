"""What an error report sent by email or on GitHub shows of paths and names.

Home folders and this account's name go. The rest of the report stays as it is.

Each test raises a real exception and reads the links the error window opens.
The account is "zebrafinch" unless a test says otherwise. ``_raise`` runs code
under a made-up file name, so its traceback has that platform's paths.
"""
import os
import sys
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import use_account
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QPlainTextEdit

import mail_guard
from PyReconstruct.modules.backend.func import error_report, logging_setup
from PyReconstruct.modules.constants import developers_email, gh_bug_form
from PyReconstruct.modules.gui.main import main_window as mw
from PyReconstruct.modules.gui.utils import errors

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("zebrafinch")]

MAC, LINUX, WINDOWS = "/Users/zebrafinch", "/home/zebrafinch", r"C:\Users\zebrafinch"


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


@pytest.mark.parametrize("button", ["_report_btn", "_email_btn"])
def test_the_buttons_keep_the_words_before_a_path(qtbot, monkeypatch, button):
    links = []
    monkeypatch.setattr(errors, "_open_url", lambda url: links.append(url) or True)
    error = _raise(f"{MAC}/a.py", "raise OSError(text)",
                   text="""'one.jser' failed to open "/opt/PyReconstruct/modules/gui/a.py\"""")
    report = error_report.build_error_report_from_exception(error)
    dialog = errors.ErrorReportDialog("", report)
    qtbot.addWidget(dialog)
    qtbot.mouseClick(getattr(dialog, button), Qt.LeftButton)
    fields = parse_qs(urlsplit(links[0]).query)
    [text] = fields["error" if button == "_report_btn" else "body"]
    assert text.endswith("""OSError: 'one.jser' failed to open "PyReconstruct/modules/gui/a.py\"""")


@pytest.mark.parametrize("text, sent", [
    ("""couldn't open "/opt/PyReconstruct/modules/a.py\"""", """couldn't open "PyReconstruct/modules/a.py\""""),
    ("'missing file /usr/PyReconstruct/modules/a.py'", "'missing file PyReconstruct/modules/a.py'"),
    ("'/tmp/b is not in /usr/PyReconstruct/modules/a.py'", "'/tmp/b is not in PyReconstruct/modules/a.py'"),
    ("'/tmp/b is not in repo/PyReconstruct/modules/a.py'", "'/tmp/b is not in repo/PyReconstruct/modules/a.py'"),
    ("'/tmp/a','/usr/PyReconstruct/modules/a.py'", "'/tmp/a','PyReconstruct/modules/a.py'"),
    ("""it's "/a" and '/b', isn't "/x/PyReconstruct/run.py\"""", """it's "/a" and '/b', isn't "PyReconstruct/run.py\""""),
    ("https://a.example/PyReconstruct/modules/a.py", "https://a.example/PyReconstruct/modules/a.py"),
])
def test_the_words_around_a_path_stay(text, sent):
    assert _message_sent(text) == sent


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
        use_account(monkeypatch, "casey", "/data/casey")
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
    (r"D:\Lab\Lib\zebrafinch\a.jser", r"D:\Lab\Lib\USER\a.jser"),
    ("/usr/lib/python3.11/zebrafinch/a.jser", "/usr/lib/python3.11/USER/a.jser"),
    ("/opt/site-packages/zebrafinch/a.py", "/opt/site-packages/USER/a.py"),
    (r"D:\Profiles\ZEBRAF~12\t", r"D:\Profiles\USER\t"),
    ("zebrafinch_axon.jser is open by Zebrafinch", "USER_axon.jser is open by USER"),
    ("'/home/heron' -> '/home/egret/b'", "'~' -> '~/b'"),
    ("/home/heron:/home/egret", "~:~"),
    (r"'C:\Users\Blue Heron\a.jser'", r"'~\a.jser'"),
    ("'/Users/Blue Heron'", "'~ Heron'"),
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
    use_account(monkeypatch, "zebrafinch", str(link))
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
    use_account(monkeypatch, name, f"/Users/{name}")
    error = _raise(
        f"/Users/{name}/Code/PyReconstruct/modules/{name}/{name}.py",
        "raise OSError(text)", text=message)
    text = _sent(error)
    assert f'File "PyReconstruct/modules/{name}/{name}.py", line 1' in text
    assert text.endswith(f"\nOSError: {sent}")


@pytest.mark.parametrize("name", ["1532", "line", "File", "error", "raise", "json", "modules", "openJser"])
@pytest.mark.parametrize("path, sent", [
    ("/opt/PyReconstruct/modules/json/line.py", "PyReconstruct/modules/json/line.py"),
    ("/usr/lib/python3.11/json/decoder.py", "/usr/lib/python3.11/json/decoder.py"),
    (r"C:\Python311\Lib\json\decoder.py", r"C:\Python311\Lib\json\decoder.py"),
    (r"json\decoder.py", r"json\decoder.py"),
])
def test_the_tracebacks_own_words_stay(monkeypatch, name, path, sent):
    use_account(monkeypatch, name, "/data/home folder")
    code = "\n" * 1530 + "def openJser(): raise OSError\nopenJser()"
    lines = _sent(_raise(path, code)).splitlines()
    assert lines[0] == "PyReconstruct error report"
    assert "Traceback (most recent call last):" in lines
    assert f'  File "{sent}", line 1532, in <module>' in lines
    assert f'  File "{sent}", line 1531, in openJser' in lines


@pytest.mark.parametrize("name, text, sent", [
    ("1532", "section 1532 in /work/1532/a", "section 1532 in /work/USER/a"),
    ("张三", "张三: /work/张三/a", "USER: /work/USER/a"),
])
def test_a_name_of_digits_or_in_another_script(monkeypatch, name, text, sent):
    use_account(monkeypatch, name, "/data/x")
    assert _message_sent(text) == sent


def test_the_same_report_gives_the_same_text_whatever_is_loaded(monkeypatch):
    monkeypatch.setitem(sys.modules, "demo.zebrafinch", None)
    assert _message_sent("/tmp/pytest-of-zebrafinch/a") == "/tmp/pytest-of-USER/a"


@pytest.mark.parametrize("name", ["gui", "main", "main_window", "modules"])
@pytest.mark.parametrize("path", [
    r"PyReconstruct\modules\gui\main\main_window.py",
    "PyReconstruct/modules/gui/main/main_window.py",
    r"D:\my gui\PyReconstruct\modules\gui\main\main_window.py",
])
@pytest.mark.parametrize("code", ["raise KeyError(1)", "1 +"], ids=["raised", "syntax"])
def test_a_file_of_our_own_is_named_whoever_the_account_is(monkeypatch, name, path, code):
    use_account(monkeypatch, name, f"/srv/{name}")
    assert '  File "PyReconstruct/modules/gui/main/main_window.py", line 1' in _sent(_raise(path, code))


@pytest.mark.parametrize("name", ["oserror", "exceptiongroup", "group", "above", "platform", "recent"])
def test_the_type_and_the_lines_around_a_traceback_stay(monkeypatch, name):
    use_account(monkeypatch, name, f"/srv/{name}")
    first = _raise("/opt/a.py", "raise OSError(text)", text=f"OSError by {name}\n{name}: b")
    group = ExceptionGroup("two", [first, OSError(f"/srv/{name}/a"), ExceptionGroup("one", [first])])
    error = _raise("/opt/b.py", "raise OSError from group", group=group)
    report = error_report.build_error_report_from_exception(error)
    form, mail = _links(report)
    assert form.splitlines()[:4] == report.splitlines()[:4]
    changed = ("/srv", " by ", ": b", __file__)
    kept = [line for line in report.splitlines() if not any(part in line for part in changed)]
    assert [line for line in kept if line not in form.splitlines()] == []
    said = "USER by USER" if name == "oserror" else "OSError by USER"
    assert form.count(f"| OSError: {said}") == 2 and form.count("| USER: b") == 2
    assert "| OSError: ~/a" in form and form.endswith("\nOSError")


@pytest.mark.parametrize("home", ["/srv/team/{}", "/Users/{}", "/srv/{}/disk"])
@pytest.mark.parametrize("ours", ["NFC", "NFD"])
@pytest.mark.parametrize("theirs", ["NFC", "NFD"])
def test_an_accent_can_be_written_two_ways(monkeypatch, home, ours, theirs):
    name = unicodedata.normalize(ours, "Ren\u00e9e")
    use_account(monkeypatch, name, home.format(name))
    name = unicodedata.normalize(theirs, "Ren\u00e9e")
    text = f"{home.format(name)}/a in /Volumes/Lab/{name}/b by {name}"
    assert _message_sent(text) == "~/a in /Volumes/Lab/USER/b by USER"


@pytest.mark.parametrize("text, sent", [
    ("cannot open /home/heron because the disk is full", "cannot open ~ because the disk is full"),
    ("/Users/zebrafinch is missing", "~ is missing"),
    ("/tmp/a is in /home/heron because it is new", "/tmp/a is in ~ because it is new"),
    ("/Volumes/Old Mac/Users/Blue Heron", "/Volumes/Old Mac/Users/USER Heron"),
    (r"C:\Users\Blue Heron\a.jser is locked", r"~\\a.jser is locked"),
    ("/home/heron is missing", "~ is missing"),
    ("/home/heron is not in repo/a", "~ is not in repo/a"),
    ("/home/heron, see a/b", "~, see a/b"),
    (r"C:\Users\Mary Ann Smith\a.jser is locked", r"~\\a.jser is locked"),
    ("/Users/Blue Heron", "~ Heron"),
])
def test_a_sentence_in_quotes_keeps_its_words(text, sent):
    error = _raise("/opt/a.py", "raise KeyError(text)", text=text)
    quote = '"' if "'" in text else "'"
    assert _sent(error).endswith(f"\nKeyError: {quote}{sent}{quote}")
    assert _message_sent(text) == sent.replace(r"\\", "\\")


@pytest.mark.parametrize("name, path, sent", [
    ("zebrafinch", r"D:\Lab\Lib\zebrafinch\a.py", r"D:\Lab\Lib\USER\a.py"),
    ("importlib", "<frozen importlib._bootstrap>", "<frozen importlib._bootstrap>"),
    ("previous", "/work/previous/a.py", "/work/USER/a.py"),
    ("amy", "amy/my scripts/a.py", "USER/my scripts/a.py"),
    ("list", r"list\a.py", r"USER\a.py"),
    ("zebrafinch", "/Users/Mary Ann of the Lab/a.py", "~/a.py"),
    ("zebrafinch", r"D:\Old\Users\Mary Ann of the Lab\a.py", r"D:\Old\Users\USER\a.py"),
])
def test_other_files_and_a_line_repeated_many_times(monkeypatch, name, path, sent):
    use_account(monkeypatch, name, "/data/x")
    text = _sent(_raise(path, "def again(): again()\nagain()"))
    assert f'  File "{sent}", line 1, in again' in text
    assert "  [Previous line repeated " in text and " more times]\nRecursionError: " in text


@pytest.mark.parametrize("folder, sent", [("amy", "USER"), ("./amy", "USER"), ("/media/amy", "/media/USER")])
def test_a_failed_export_from_an_image_folder_with_the_name(main_window, monkeypatch, tmp_path, folder, sent):
    use_account(monkeypatch, "amy", "/Users/amy")
    monkeypatch.setattr(mw.FileDialog, "get", lambda *args, **kwargs: str(tmp_path / "a.svg"))
    main_window.series.src_dir = folder
    with pytest.raises(FileNotFoundError) as caught:
        main_window.exportSectionSVG()
    image = os.path.basename(str(caught.value))
    assert _sent(caught.value).endswith(f"\nFileNotFoundError: Could not read image: {Path(sent, image)}")


@pytest.mark.parametrize("name, text, sent", [
    # Our own message and Pillow's name the whole path, spaces and all.
    ("amy", "Could not read image: amy/section 12.tif", "Could not read image: USER/section 12.tif"),
    ("amy", "cannot identify image file 'amy/section 12.tif'", "cannot identify image file 'USER/section 12.tif'"),
    # So does the system, for a folder too and for both paths of a rename.
    ("amy", str(OSError(2, "No such file", "amy/my notes", None, "amy")), "[Errno 2] No such file: 'USER/my notes' -> 'USER'"),
    # Anywhere else a file ending shows that it is a path: a word that stays
    # in a message, a name of digits, and a backslash.
    ("list", "can't open 'list/a.jser'", "can't open 'USER/a.jser'"),
    ("write", "cannot write write/out.jser", "cannot write USER/out.jser"),
    ("1532", "1532/a/b.tif, section 1532", "USER/a/b.tif, section 1532"),
    ("amy", r"no amy\images.zarr\scale_1", r"no USER\images.zarr\scale_1"),
    # Words with a slash between them are not a path.
    ("read", "read/write failed for a.tif", "read/write failed for a.tif"),
    ("and", "'and/or'", "'and/or'"),
    ("he", "[Errno 5] he/she can't open: 'a.tif'", "[Errno 5] he/she can't open: 'a.tif'"),
    ("10", "10/12 sections, 10/12.5", "10/12 sections, 10/12.5"),
    ("dx", "dx/self.mag is 0", "dx/self.mag is 0"),
])
def test_a_relative_path_that_starts_with_the_name(monkeypatch, name, text, sent):
    use_account(monkeypatch, name, "/data/x")
    assert _message_sent(text) == sent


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
    # The system is still named for an account called "linux".
    monkeypatch.setenv("USER", "linux")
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
