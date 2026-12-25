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
import unicodedata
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
# What each line of a report is. In a grouped exception a line starts with a
# drawn "|" or "+". Headings stay as they are. Any line that fits nothing here is
# part of a message.
_LINE = re.compile(
    r"""(?P<tree> *[|+] |)(?:"""
    r"""(?P<heading>PyReconstruct (?:error|diagnostic) report"""
    r"""|(?:Exception Group )?Traceback \(most recent call last\):"""
    r"""|The above exception was the direct cause of the following exception:"""
    r"""|During handling of the above exception, another exception occurred:"""
    r"""| *[+-]+ [\d.]+ -+)$"""
    r"""|(?P<label>Version|Platform|Python| {2}\[Previous line repeated \d+ more times?)(?=[:\]])"""
    r"""| {2}File "(?P<path>.*)"(?P<where>, line \d+(?:, in \S+)?)$"""
    r"""|(?P<within> {2}|$)|(?P<type>[\w.<>]+)(?=:|$))"""
)
# A path separator is either slash, doubled each time a message quotes a path.
# Every repeat below has a limit where it could make a huge message slow.
_SEP = r"[\\/]{1,8}"
# A file of PyReconstruct's own, from its package folder on. In a message the
# path before it has no spaces, so the words around it stay.
_OWN = r"""PyReconstruct[\\/]+((?:modules|assets)[\\/][^\s"']*|\w+\.py\b)"""
_OWN_PATH = re.compile(rf"(?:.*[\\/])?{_OWN}", re.IGNORECASE)
_OWN_IN_TEXT = re.compile(
    rf"""(?<![^\s"'(=\[,])(?:(?:[a-z]:)?[\\/](?:[^\s"'(=\[,:]*[\\/])?)?{_OWN}""", re.IGNORECASE
)
# A file of Python's library: below its folder, alone in a packaged build, or
# built in ("<frozen runpy>").
_LIBRARY_PATH = re.compile(r"(.*[\\/](?:Lib|python3\.\d+)[\\/]|<frozen |)((\w+)[\w\\/.]*>?)")
# Any account's home folder, on any system: a full path, or further down one (a
# mounted disk, a server), where only the name goes. In a message a name may
# have three words if a separator follows, or else one, so the reason stays.
_START = r"(?<![\w.~-])(?:[a-z]:)?"
_HOME = rf"(?:(?P<start>{_START})|)(?P<base>{_SEP}(?:users|home|documents and settings){_SEP})"
_HOME_IN_PATH = re.compile(rf"{_HOME}[^\\/]+", re.IGNORECASE)
_NAME_WORD = r"""(?:[^\\/\s"'<>|:*?]|'(?=\w))+"""
_HOME_IN_TEXT = re.compile(
    rf"""{_HOME}(?:{_NAME_WORD}(?:(?<![,;])[ ]{_NAME_WORD}){{0,2}}(?=[\\/])|[^\\/\s"'<>|:*?,;)\]}}]+)""",
    re.IGNORECASE,
)
# A relative path has no separator before its first folder, and "read/write" is
# not a path. So the text has to say that it is one: a message that always names
# a file, an error of the system's, or a file ending with no space before it.
_NAMES_A_FILE = r"""(?:(?<=Could not read image: )|(?<=cannot identify image file ['"]))"""
_SYSTEM_ERROR = re.compile(r"\[(?:Errno|WinError) \d+\] .*")
_FILE_ENDING = (
    r"""[\\/][^\s"'<>|:*?,;()]{0,200}"""
    r"\.(?:bmp|csv|jpe?g|jser|json|png|py|ser|svg|tiff?|txt|xml|zarr)(?!\w)"
)
# Account names that are also words of a report. In a message these stay,
# because without them it no longer says what went wrong.
_WORDS = frozenset(
    # Python's messages: "'list' object has no attribute", "No such file"
    "argument attribute bool bytes dict directory exception exceptions false file "
    "float function index list module name none object range string true tuple type "
    "value "
    # PyReconstruct's messages
    "contour image pyreconstruct read section series trace write "
    # the line that names the system
    "linux macos windows".split()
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
    homes = [re.split(_SEP, unicodedata.normalize("NFC", path)) for path in homes]
    homes = [[part for part in parts if part and not part.endswith(":")] for parts in homes]
    homes = sorted(filter(None, homes), key=len, reverse=True)
    names = {unicodedata.normalize("NFC", name) for name in names}
    names.update(parts[-1] for parts in homes)
    return homes, sorted(names - {""}, key=len, reverse=True)


def _text_cleaner():
    """A function that takes home folders and this account's name out of a text."""
    homes, names = _own_homes_and_names()
    homes = "|".join(_SEP.join(map(re.escape, parts)) for parts in homes)
    own_home = re.compile(rf"{_START}{_SEP}(?:{homes})(?![\w-]|\.\w)", re.IGNORECASE)
    # Windows also has a short form of a long name: "zebrafinch" is ZEBRAF~1.
    short = [re.escape(re.sub(r"[ .]", "", name)[:6]) + r"~\d+" for name in names]
    # Counted in bytes: two or three letters of a script like Chinese are
    # already a whole name, not a word.
    alone = [
        re.escape(name) for name in names
        if len(name.encode("utf-8", "replace")) >= 4
        and not name.isdigit() and name.lower() not in _WORDS
    ]
    own_name = re.compile(
        rf"(?<=[\\/])(?:{'|'.join(map(re.escape, names))})(?![\w-]|\.\w)"
        rf"|(?<![^\W_])(?:{'|'.join(alone + short)})(?![^\W_])",
        re.IGNORECASE,
    )
    # The first folder of a relative path, by what shows that it is one.
    first = f"(?:{'|'.join(map(re.escape, names))})"
    first_of_path = re.compile(rf"^{first}(?=[\\/])", re.IGNORECASE)
    first_in_system_error = re.compile(rf"""(?<=[:>] ['"]){first}(?=[\\/"'])""", re.IGNORECASE)
    first_in_text = re.compile(
        rf"""{_NAMES_A_FILE}{first}(?=[\\/])|(?<![^\s"'(=\[,]){first}(?={_FILE_ENDING})""",
        re.IGNORECASE,
    )

    def clean(text, is_path=False):
        if homes:
            text = own_home.sub("~", text)
        text = (_HOME_IN_PATH if is_path else _HOME_IN_TEXT).sub(
            lambda m: f"{m['base']}USER" if m["start"] is None else "~", text)
        if not names:
            return text
        if is_path:
            text = first_of_path.sub("USER", text)
        else:
            text = _SYSTEM_ERROR.sub(lambda m: first_in_system_error.sub("USER", m[0]), text)
            text = first_in_text.sub("USER", text)
        return own_name.sub("USER", text)

    return clean


def _own_file(path: str) -> str:
    return "PyReconstruct/" + re.sub(_SEP, "/", path)


def _clean_path(path: str, clean) -> str:
    """The path of a traceback's file line. Our own files and Python's stay named."""
    if own := _OWN_PATH.fullmatch(path):
        return _own_file(own[1])
    library = _LIBRARY_PATH.fullmatch(path)
    if library and library[3] in sys.stdlib_module_names:
        return clean(library[1], is_path=True) + library[2]
    return clean(path, is_path=True)


def _clean_message(text: str, clean) -> str:
    """Any other text. A path to a file of our own in it stays named."""
    parts = _OWN_IN_TEXT.split(text)  # every second part is an own file
    parts[::2] = map(clean, parts[::2])
    parts[1::2] = map(_own_file, parts[1::2])
    return "".join(parts)


def _without_names(text: str) -> str:
    """``text`` with no home folder and without this account's name, for a link.

    PyReconstruct's own files start at ``PyReconstruct/``, a home folder
    becomes ``~``, and the name becomes ``USER``. The name goes where it is a
    whole folder after a separator, or the first folder of a relative path that
    the text shows to be one. Elsewhere it stays if it is only digits, shorter
    than four bytes or in ``_WORDS``. A traceback's own words, its line numbers and
    the type of each exception stay. Never raises: "" when the text can't be
    cleaned, so that the link goes out without it.
    """
    try:
        clean = _text_cleaner()
        # An accented letter can be one character or two. Compare one spelling.
        text = unicodedata.normalize("NFC", text)
        done, at, start = [], 0, 0
        type_next = False  # the next line that is not indented names an exception
        for line in text.split("\n"):
            match = _LINE.match(line)
            kind = match and match.lastgroup
            if kind == "where":
                kept = f'{match["tree"]}  File "{_clean_path(match["path"], clean)}"{match["where"]}'
            elif kind in ("heading", "label") or kind == "type" and type_next:
                kept = match[0]
            else:
                kept = None
            if kept is not None:
                done += [_clean_message(text[at:start], clean), kept]
                at = start + match.end()
            type_next = kind == "heading" or type_next and kind in ("label", "where", "within")
            start += len(line) + 1
        return "".join(done) + _clean_message(text[at:], clean)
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
