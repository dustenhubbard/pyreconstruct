"""Paste-ready diagnostic / crash reports (Qt-free).

Kept free of Qt so both the GUI error hook and the Qt-free data model
(``Series``, the M11 seam) can build a report; the GUI layer renders it in a
copyable dialog. Every function here must never raise -- a report builder that
throws while handling an error would mask the original problem.
"""
import getpass
import os
import platform
import re
import sys
import traceback as _traceback
from typing import Optional
from urllib.parse import quote as _quote

from PyReconstruct.modules.constants.developers import developers_email


def _context_lines() -> list:
    """Version / OS / Python lines, each guarded so a lookup failure is skipped."""
    lines = []
    try:
        from PyReconstruct.modules.backend.updater.install_info import (
            current_version_str,
        )
        lines.append(f"Version:  {current_version_str()}")
    except Exception:
        pass
    try:
        lines.append(f"Platform: {platform.platform()}")
        lines.append(f"Python:   {platform.python_version()}")
    except Exception:
        pass
    return lines


def build_diagnostic_report() -> str:
    """A report with just the environment context (no traceback).

    For the on-demand "Copy diagnostic report" action, where there is no
    exception -- only the version/OS/Python the user is running.
    """
    lines = ["PyReconstruct diagnostic report"]
    lines += _context_lines() or ["(context unavailable)"]
    return "\n".join(lines)


def build_error_report(exctype, value, tb) -> str:
    """A paste-ready crash report: environment context plus the full traceback.

    Never raises -- it runs inside the global exception hook and the handled
    save-error path, neither of which may fail.
    """
    lines = ["PyReconstruct error report"]
    lines += _context_lines()
    lines.append("")
    try:
        tb_text = "".join(_traceback.format_exception(exctype, value, tb)).rstrip()
    except Exception:
        tb_text = f"{getattr(exctype, '__name__', exctype)}: {value}"
    lines.append(tb_text or "(no traceback available)")
    return "\n".join(lines)


def build_error_report_from_exception(err: BaseException) -> str:
    """``build_error_report`` for a caught exception object.

    Convenience for handled paths that hold the exception (not ``sys.exc_info``);
    uses the exception's own ``__traceback__``.
    """
    return build_error_report(type(err), err, getattr(err, "__traceback__", None))


# What a link may show of a path. A report in a link leaves the computer, and
# the GitHub form is public. The error window, its copy button and the log keep
# the full text.
#
# A path separator is either slash, doubled each time a message quotes a path.
# Every repeat below has a limit where it could make a huge message slow.
_SEP = r"[\\/]{1,8}"
# A folder name: up to the next separator or closing quote, spaces and all, or
# else a single word.
_FOLDER = (
    r"""(?:(?:[^\\/\r\n\t"'<>|:*?]|'(?=\w)){0,99}[^\\/\s"'<>|:*?](?=[\\/]|["'](?!\w))"""
    r"""|[^\\/\s"'<>|:*?,;)\]}]+)"""
)
# Where a full path starts, with its Windows drive if it has one.
_START = r"(?<![\w.~-])(?:[a-z]:)?"
# Any account's home folder, on any system: a full path, or further down one
# (a mounted disk, a server), where only the name goes.
_ANY_HOME = re.compile(
    rf"(?:(?P<start>{_START})|(?P<parent>))(?P<base>{_SEP}"
    rf"(?:users|home|documents and settings){_SEP}){_FOLDER}",
    re.IGNORECASE,
)
# A traceback's line for a file starts with this.
_FILE_LINE = r'^[ |+]*File "'
# The start of a full path to a file of PyReconstruct's own, up to its package
# folder. In a message the path has no spaces, so the words around it stay.
_OWN_FILE = re.compile(
    rf"""((?:{_FILE_LINE})[^"\n]*[\\/]|(?<![^\s"'(=\[,])(?:[a-z]:)?[\\/][^\s"'(=\[,:]*[\\/])"""
    r"""PyReconstruct[\\/]+(?P<file>(?:(?:modules|assets)[\\/]|\w+\.py\b)[^\s"']*)""",
    re.IGNORECASE | re.MULTILINE,
)
# What stays when this account's name is taken out: a traceback's own words,
# and in its paths PyReconstruct's own files and Python's library.
_MODULE = rf"(?:{'|'.join(sorted(sys.stdlib_module_names))})(?=[\\/.])"
_KEEP = re.compile(
    rf"""({_FILE_LINE}{_MODULE}[\w\\/]{{0,200}}\.py(?=")|", line \d+(?:, in \S+)?$"""
    rf"""|(?<=[\\/])(?:Lib|python3\.\d+)[\\/]{_MODULE}[\w\\/]{{0,200}}\.py(?=", line \d)"""
    r"""|PyReconstruct/modules/[\w/]{1,200}\.py)""",
    re.MULTILINE,
)
# Account names that are also words of a report. Alone in the text, these stay.
_WORDS = frozenset(
    "above admin another array assert break call called cause class code contour "
    "data dict diagnostic direct during error exception false file float following "
    "from group guest handling home image import index last line list lambda linux macos "
    "module name none object occurred open pass platform print pyreconstruct python "
    "raise range recent report return root section self series store string super "
    "test trace traceback true tuple type user value version while windows with "
    "yield".split()
)


def _own_homes_and_names() -> tuple:
    """This account's home folder and name, each in every form we can look up."""
    home = os.path.expanduser("~")
    homes, names = {home, os.path.realpath(home)}, set()
    names.update(os.environ.get(key, "") for key in ("USER", "LOGNAME", "USERNAME"))
    try:
        names.add(getpass.getuser())
    except Exception:
        pass  # an account with no name
    homes = [[part for part in re.split(_SEP, path) if part] for path in homes]
    homes = [parts for parts in homes if parts and not parts[-1].endswith(":")]
    names.update(parts[-1] for parts in homes)
    return homes, names - {""}


def _without_names(text: str) -> str:
    """``text`` with no home folder and without this account's name, for a link.

    PyReconstruct's own files start at ``PyReconstruct/``, a home folder
    becomes ``~``, and the name becomes ``USER``. The name goes wherever it is
    a whole folder name. Elsewhere it stays if it is only digits, shorter than
    four letters or in ``_WORDS``. Never raises: "" when the text can't be
    cleaned, so that the link goes out without it.
    """
    try:
        homes, names = _own_homes_and_names()

        def own_file(match):
            start = re.match(rf"""(?:{_FILE_LINE})?""", match[1])[0]
            return f"{start}PyReconstruct/" + re.sub(_SEP, "/", match["file"])

        text = _OWN_FILE.sub(own_file, text)
        for parts in sorted(homes, key=len, reverse=True):
            if parts[0].endswith(":"):
                parts = parts[1:]
            path = _SEP.join(map(re.escape, parts))
            text = re.sub(
                rf"{_START}{_SEP}{path}(?![\w-]|\.\w)", "~", text, flags=re.IGNORECASE
            )
        text = _ANY_HOME.sub(
            lambda m: f"{m['base']}USER" if m["start"] is None else "~", text
        )
        if not names:
            return text

        # Windows also has a short form of a long name: "zebrafinch" is ZEBRAF~1.
        short = [re.escape(re.sub(r"[ .]", "", name)[:6]) + r"~\d+" for name in names]
        names = sorted(names, key=len, reverse=True)
        folder = "|".join(map(re.escape, names))
        # Counted in bytes: two or three letters of a script like Chinese are
        # already a whole name, not a word.
        alone = "|".join([
            re.escape(name) for name in names
            if len(name.encode("utf-8", "replace")) >= 4
            and not name.isdigit() and name.lower() not in _WORDS
        ] + short)
        name = re.compile(
            rf"(?<=[\\/])(?:{folder})(?![\w-]|\.\w)|(?<![^\W_])(?:{alone})(?![^\W_])",
            re.IGNORECASE,
        )
        # Split on what stays: every second part is that, as it is.
        parts = _KEEP.split(text)
        parts[::2] = [name.sub("USER", part) for part in parts[::2]]
        return "".join(parts)
    except Exception:
        return ""


# The issue forms' prefillable field (.github/ISSUE_TEMPLATE/bug.yml and
# feature.yml both declare a textarea with this id). GitHub fills a form
# field from a query parameter of the same name.
ISSUE_FORM_SETUP_FIELD = "setup"


def prefilled_issue_url(form_url: str) -> str:
    """``form_url`` with the setup field prefilled from the diagnostic lines.

    ``form_url`` already names its form (``...?template=bug.yml``), so the
    field rides along as ``&setup=``. Never raises: with nothing to add, or on
    any failure, the plain form URL comes back and the filer fills the field by
    hand.
    """
    try:
        setup = _without_names("\n".join(_context_lines()))
        if not setup:
            return form_url
        joiner = "&" if "?" in form_url else "?"
        return f"{form_url}{joiner}{ISSUE_FORM_SETUP_FIELD}={_quote(setup, safe='')}"
    except Exception:
        return form_url


# The bug form's error textarea (.github/ISSUE_TEMPLATE/bug.yml, id "error").
ISSUE_FORM_ERROR_FIELD = "error"
# Ceiling for the whole prefilled link. GitHub answers a request line past
# about 8 KB with 414 and browsers cap URLs of their own, while a traceback
# through Qt can run to tens of KB, so the report is trimmed to fit under this.
ISSUE_URL_MAX_CHARS = 7000
# Marks the cut when a report is trimmed. The full text is still on the
# clipboard button and in the log file.
REPORT_TRIM_MARKER = "\n[...]\n"


def _fit_report(prefix: str, report: str, max_chars: int, encode) -> Optional[str]:
    """``prefix`` plus ``encode(report)``, cut in the middle to stay under ``max_chars``.

    The head keeps the version lines and where the traceback starts, the tail
    keeps the raise site and the message, which is the part that names the bug.
    Returns None when even a short cut does not fit, so the caller can fall
    back to a link without the report.
    """
    budget = max_chars - len(prefix)
    encoded = encode(report)
    keep = len(report)
    while len(encoded) > budget:
        # Shrink by a quarter each pass and re-measure: percent-encoding
        # inflates unevenly, so the fit is checked on the encoded text.
        keep = int(keep * 0.75)
        if keep < 200:
            return None
        head = report[: keep // 3]
        tail = report[-(keep - keep // 3):]
        encoded = encode(head + REPORT_TRIM_MARKER + tail)
    return prefix + encoded


def issue_url_for_report(form_url: str, report: str) -> str:
    """The bug form with the setup field prefilled and ``report`` in the error field.

    The report goes in without home folders or user names (``_without_names``).
    Keeps the link under ``ISSUE_URL_MAX_CHARS`` by cutting the middle of the
    report (see ``_fit_report``). Never raises: on any failure the setup-only
    link comes back, and failing that the plain form.
    """
    try:
        base = prefilled_issue_url(form_url)
        report = _without_names(report)
        if not report:
            return base
        joiner = "&" if "?" in base else "?"
        prefix = f"{base}{joiner}{ISSUE_FORM_ERROR_FIELD}="
        url = _fit_report(
            prefix, report, ISSUE_URL_MAX_CHARS, lambda text: _quote(text, safe="")
        )
        return base if url is None else url
    except Exception:
        try:
            return prefilled_issue_url(form_url)
        except Exception:
            return form_url


# Ceiling for a mailto link. Mail clients on Windows commonly cut a mailto link
# at the old 2083-character URL limit, and some drop a longer one without a
# word, so the mail body is trimmed harder than the bug form's field.
MAILTO_MAX_CHARS = 2000


def _mailto_quote(text: str) -> str:
    # RFC 6068: line breaks in a mailto body are CRLF, percent-encoded.
    return _quote(text.replace("\r\n", "\n").replace("\n", "\r\n"), safe="")


def mailto_for_report(address: str, report: str) -> str:
    """A mailto link to ``address`` with ``report`` as the body.

    The subject is the report's first line ("PyReconstruct error report" or
    "PyReconstruct diagnostic report"). Both go in without home folders or user
    names (``_without_names``). The body is cut in the middle the same way as
    the bug form's, to stay under ``MAILTO_MAX_CHARS``. Never raises: with a
    report too long to cut down the mail comes back with the subject alone, and
    on any failure it is the bare address.
    """
    base = f"mailto:{address}"
    try:
        report = _without_names(report)
        if not report:
            return base
        subject = report.splitlines()[0].strip() or "PyReconstruct report"
        with_subject = f"{base}?subject={_mailto_quote(subject)}"
        url = _fit_report(
            f"{with_subject}&body=", report, MAILTO_MAX_CHARS, _mailto_quote
        )
        return with_subject if url is None else url
    except Exception:
        return base


# Subject and questions of the two Help > Diagnostics > Email developers rows.
_RECORDING_NOTE = (
    "If you record your screen, check it for anything private before you attach it. "
    "On macOS press Cmd+Shift+5 and pick a microphone under Options. "
    "On Windows 11 use Snipping Tool with the microphone on."
)
DEVELOPER_EMAILS = {
    "bug": (
        "PyReconstruct bug report",
        "What happened?\n\n\n"
        "What did you expect?\n\n\n"
        "How can we make it happen again? Write the steps, or attach a short "
        "screen recording and say what you're doing as you record.\n\n\n"
        + _RECORDING_NOTE,
    ),
    "feature": (
        "PyReconstruct feature request",
        "What are you trying to do, and how do you do it now?\n\n\n"
        "What would help? If it's easier to show, attach a short screen "
        "recording and say what you're doing as you record.\n\n\n"
        + _RECORDING_NOTE,
    ),
}


# What an email may say about the computer: numbers, and the commit and build
# date our own builds add to a version. Anyone can put their own words in a
# version label or a Linux kernel name, so nothing else is copied.
_NUMBER = re.compile(r"[0-9]{1,5}(\.[0-9]{1,6}){0,3}(?!\.?[0-9])")
_BUILD_LABEL = re.compile(r"g[0-9a-f]{7,40}|d[0-9]{8}")


def _email_version() -> str:
    from packaging.version import Version

    from PyReconstruct.modules.backend.updater import install_info

    version = Version(install_info.current_version_str())
    if str(version) == "0.0.0+unknown":  # built with no version to be found
        raise ValueError("no version")
    label = ".".join(filter(_BUILD_LABEL.fullmatch, (version.local or "").split(".")))
    text = f"{version.public}+{label}" if label else version.public
    if len(text) > 80:
        raise ValueError("not one of our versions")
    return text


def _email_system() -> str:
    from PyReconstruct.modules.backend.updater import install_info

    return {"windows": "Windows", "macos": "macOS", "linux": "Linux"}[install_info.os_key()]


def _email_release() -> str:
    system = _email_system()
    if system == "Linux":
        return _NUMBER.match(platform.release())[0]  # drops a kernel's own name
    if system == "macOS":
        return _NUMBER.fullmatch(platform.mac_ver()[0])[0]
    build = _NUMBER.fullmatch(platform.win32_ver()[1])[0]
    major, minor, number = map(int, build.split("."))
    # Python 3.11 calls Windows 11 and new Windows Servers "10", so go by the
    # build. A product type of 1 is an ordinary Windows, not a Server.
    if (major, minor) == (10, 0) and sys.getwindowsversion().product_type == 1:
        return f"{11 if number >= 22000 else 10} ({build})"
    return build


def _email_machine() -> str:
    from PyReconstruct.modules.backend.updater import install_info

    machine = install_info.arch_key()
    if machine not in ("x86_64", "arm64"):
        raise ValueError("not a machine we build for")
    return machine


def _email_setup() -> str:
    """The setup lines of an email. Each value that can't be read is asked for."""
    lines = []
    for name, look_up in (
        ("Version", _email_version),
        ("System", _email_system),
        ("Release", _email_release),
        ("Machine", _email_machine),
        ("Python", lambda: ".".join(map(str, sys.version_info[:3]))),
    ):
        try:
            value = look_up()
        except Exception:
            value = "unknown, please add it"
        lines.append(f"{name}: {value}")
    return "\n".join(lines)


def developer_email(kind: str) -> tuple:
    """A new email to the developers, as ``(mailto link, the same email as text)``.

    ``kind`` is "bug" or "feature". The body is that email's questions, then the
    setup lines, which are short enough that the link always stays under
    ``MAILTO_MAX_CHARS``.
    """
    subject, questions = DEVELOPER_EMAILS[kind]
    body = f"{questions}\n\nAbout your setup\n{_email_setup()}"
    link = (
        f"mailto:{developers_email}?subject={_mailto_quote(subject)}"
        f"&body={_mailto_quote(body)}"
    )
    return link, f"To: {developers_email}\nSubject: {subject}\n\n{body}"
