import os
import sys
import html
import traceback

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
)

from PyReconstruct.modules.constants import gh_issues, gh_bug_form, developers_email

# Sibling module, relative like the package's own re-exports: an absolute import
# here would re-enter `gui.utils.__init__`, which is what imports this file.
from .confetti import burst_confetti
from .utils import is_unattended

# Qt-free report builders (usable from the headless data model too).
from PyReconstruct.modules.backend.func.error_report import (
    build_error_report,
    build_diagnostic_report,
    developer_email,
    issue_url_for_report,
    mailto_for_report,
    prefilled_issue_url,
    without_names,
)


def _standard_summary(lead_html: str, report: str = None) -> str:
    """Wrap a lead line with what the dialog's buttons do.

    The buttons themselves are ``ErrorReportDialog``'s. Given ``report`` (the
    crash or save-failure text the dialog is showing) the bug form gets that
    report; without one (the diagnostic report, which is only the setup lines)
    it gets the version and OS alone, and the wording says which.
    """
    filled = "your version and OS" if report is None else "this report"
    return (
        f"{lead_html}<br><br>"
        f"<b>Report a bug on GitHub</b> opens the bug form with {filled} already "
        "filled in. Add what you were doing, then submit it. "
        "<b>Email developers</b> opens a new email with the report in it."
    )


def _open_url(url: str) -> bool:
    """Hand ``url`` to the system browser or mail client. Never raises.

    True when the OS took the link. False when it did not, for example a
    mailto link on a machine with no mail program set up.
    """
    try:
        return bool(QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("utf-8"))))
    except Exception:
        return False


def _offer_email_text(title: str, program: str, text: str, parent=None) -> None:
    """Say that ``program`` could not open, and offer ``text`` to paste into an email.

    Only the button copies it. With no text or no clipboard there is no such
    button, and the message gives the address alone.
    """
    clipboard = QApplication.clipboard()
    can_copy = bool(text) and clipboard is not None
    address = html.escape(developers_email)
    if can_copy:
        advice = f"Click <b>Copy email text</b>, then paste it into an email to {address}."
    else:
        advice = f"Please write to {address}."
    box = QMessageBox(
        QMessageBox.Information,
        title,
        f"PyReconstruct could not open your {program}. {advice}",
        parent=parent,
    )
    box.setTextInteractionFlags(Qt.TextBrowserInteraction)
    copy_btn = box.addButton("Copy email text", QMessageBox.AcceptRole) if can_copy else None
    close_btn = box.addButton("Close", QMessageBox.RejectRole)
    box.setDefaultButton(copy_btn or close_btn)
    box.exec()
    if can_copy and box.clickedButton() is copy_btn:
        clipboard.setText(text)


class ErrorReportDialog(QDialog):
    """Modal window that shows a copyable report.

    The frozen app has no console, so lay users cannot read the traceback that
    ``sys.__excepthook__`` prints to stderr. This shows the full report inline
    with three ways to send it: "Report a bug on GitHub" (the default button)
    opens the bug form with the report filled in, "Email developers" starts a
    mail with the report as its body, and "Copy report to clipboard" copies it
    for anywhere else. Both links are trimmed to fit a URL; the copy is always
    the full text. When a link cannot open, a message offers the whole report
    without home folders and user names.
    """

    def __init__(self, summary_html: str, report: str, parent=None, issue_url: str = None):
        super().__init__(parent)
        self.setWindowTitle("Error")
        self._report = report
        # The bug form with the report in its error field, unless the caller
        # has a better link (the diagnostic report has no error to put there).
        self._issue_url = issue_url or issue_url_for_report(gh_bug_form, report)
        self._mailto_url = mailto_for_report(developers_email, report)

        layout = QVBoxLayout(self)

        heading = QLabel(summary_html)
        heading.setWordWrap(True)
        heading.setTextFormat(Qt.RichText)
        heading.setTextInteractionFlags(Qt.TextBrowserInteraction)
        heading.setOpenExternalLinks(True)
        layout.addWidget(heading)

        view = QPlainTextEdit(report)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.NoWrap)
        view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        layout.addWidget(view)

        buttons = QHBoxLayout()
        self._copy_btn = QPushButton("Copy report to clipboard")
        self._copy_btn.clicked.connect(self._copyReport)
        self._email_btn = QPushButton("Email developers")
        self._email_btn.clicked.connect(lambda: self._open(self._mailto_url, "email program"))
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        # Filing the report is what this window is for, so it is the default
        # button: drawn as the primary one, and what Enter presses.
        self._report_btn = QPushButton("Report a bug on GitHub")
        self._report_btn.clicked.connect(lambda: self._open(self._issue_url, "web browser"))
        self._report_btn.setDefault(True)
        buttons.addWidget(self._copy_btn)
        buttons.addWidget(self._email_btn)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        buttons.addWidget(self._report_btn)
        layout.addLayout(buttons)

        self.resize(720, 480)

    def _open(self, url: str, what: str) -> None:
        """Open ``url``; if the OS cannot, say so and offer the report as text.

        ``what`` names the program that should have opened ("email program" or
        "web browser"). Without this, a click on a machine with no mail program
        does nothing and the address appears nowhere. The text is for an email,
        so names go from it as they do from the links (``without_names``).
        """
        if _open_url(url) or is_unattended():
            return
        try:
            _offer_email_text("Could not open link", what, without_names(self._report), self)
        except Exception:
            pass

    def _copyReport(self):
        """Copy the report, confirm it in the button, and celebrate a little.

        The confetti fires only when there was a clipboard to write to. On a
        platform where ``QApplication.clipboard()`` returns None nothing was
        copied, and an animation that says otherwise is worse than no animation.

        The button text is set on both paths, which is what it did before this
        and is left alone deliberately: the label is the honest half of the
        feedback and its behavior is not what this change is about. (It is
        arguably wrong on the no-clipboard path. That is a separate question
        from whether to animate, and answering it here would hide a behavior
        change inside a decoration change.)

        The burst is wrapped because this dialog is the error handler. Every
        other failure path in this module is written so that the reporter cannot
        itself become the fault -- see ``show_error_report`` -- and a decoration
        that could raise out of a clicked handler would undo that for the sake
        of some dots. A copy that worked must not look like a copy that failed.
        """
        clipboard = QApplication.clipboard()
        copied = clipboard is not None
        if copied:
            clipboard.setText(self._report)
        self._copy_btn.setText("Copied ✓")
        if copied:
            try:
                burst_confetti(self._copy_btn)
            except Exception:
                pass


# True while a report dialog is running its own modal event loop. See
# show_error_report for why a report must never open from inside one.
_showing_report = False


def show_error_report(
    summary_html: str, report: str, parent=None, title="Error", issue_url: str = None
) -> bool:
    """Show ``report`` in a copyable dialog, never letting the display itself fail.

    Shared by the global exception hook, the handled save-error path, and the
    Help-menu diagnostics action. Falls back to a plain message box if the rich
    dialog cannot be constructed. Returns whether anything was actually put in
    front of the user, so a caller that keeps a record of what it has reported
    does not write one down for a report that never appeared.

    One dialog at a time, and that guard is load bearing rather than tidy.
    ``QDialog.exec`` runs its own event loop, which goes on delivering events to
    the rest of the app -- paint events among them, because the dialog appearing
    over a window exposes it. A widget whose ``paintEvent`` raises therefore
    reaches the exception hook again from *inside* this call, and without the
    guard opens a second dialog on top of the first, whose loop delivers the next
    paint event, and so on with nothing bounding it. That is the shape a user hit
    on 1.21.0: a field left with no section layer, an unstoppable stack of error
    windows, and PyReconstruct killed from Task Manager. The hook is not the only
    door: ``show_diagnostic_report`` and ``show_save_error`` arrive here without
    passing through ``customExcepthook``, so its deduplication cannot bound them
    and this guard is the only thing that does.

    A report suppressed here is not lost *when it came from the hook*:
    ``customExcepthook`` writes every occurrence to the log file before it gets
    this far, and ``Help > Diagnostics > View log file`` reads it back. The other
    two callers do no logging of their own, so a report suppressed for them leaves
    no record. That can happen only inside an open, application-modal report window.

    Unattended (``PYRECON_UNATTENDED=1``), nobody can close the window, so none
    opens and this returns False. The hook has already printed and logged the
    report, and a failed save prints its message instead.
    """
    global _showing_report

    if _showing_report or is_unattended():
        return False

    active_window = QApplication.activeWindow()
    if parent is None:
        parent = active_window

    _showing_report = True
    try:
        try:
            dialog = ErrorReportDialog(summary_html, report, parent, issue_url)
            dialog.setWindowTitle(title)
            dialog.exec()
        except Exception:
            # the error handler itself must never fail -- fall back to a plain box
            QMessageBox.critical(parent, title, f"{report}\n\n{gh_issues}", QMessageBox.Ok)
    finally:
        _showing_report = False

    if active_window:
        active_window.activateWindow()

    return True


def show_save_error(message: str, report: str, parent=None) -> bool:
    """Copyable dialog for a handled save failure (used by the Notifier seam).

    ``message`` is the plain-text explanation already shown to the user; the
    ``report`` carries the traceback + environment for pasting into a bug report.
    Returns whether the dialog opened, as ``show_error_report`` does.
    """
    lead = html.escape(message).replace("\n", "<br>")
    return show_error_report(
        _standard_summary(lead, report), report, parent, title="Save failed"
    )


class LogViewerDialog(QDialog):
    """Read-only viewer for the app log file, with copy + open-folder buttons."""

    def __init__(self, log_text: str, log_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Log file")
        self._text = log_text
        self._log_path = log_path

        layout = QVBoxLayout(self)

        heading = QLabel(f"Log file:<br><code>{html.escape(str(log_path))}</code>")
        heading.setTextFormat(Qt.RichText)
        heading.setWordWrap(True)
        layout.addWidget(heading)

        view = QPlainTextEdit(log_text)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.NoWrap)
        view.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        view.moveCursor(QTextCursor.End)   # show the most recent output
        layout.addWidget(view)

        buttons = QHBoxLayout()
        self._copy_btn = QPushButton("Copy to clipboard")
        self._copy_btn.clicked.connect(self._copy)
        open_btn = QPushButton("Open log folder")
        open_btn.clicked.connect(self._openFolder)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_btn.setDefault(True)
        buttons.addWidget(self._copy_btn)
        buttons.addWidget(open_btn)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self.resize(820, 560)

    def _copy(self):
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._text)
        self._copy_btn.setText("Copied ✓")

    def _openFolder(self):
        _open_log_folder(self._log_path)


def _open_log_folder(log_path):
    """Reveal the log's containing folder in the OS file manager (best-effort)."""
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtCore import QUrl
    folder = os.path.dirname(str(log_path))
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def show_log_file(parent=None):
    """Help-menu action: view the log file's recent output in a copyable dialog."""
    from PyReconstruct.modules.backend.func.logging_setup import (
        read_log_tail,
        log_file_path,
    )
    text = read_log_tail()
    path = log_file_path()
    if parent is None:
        parent = QApplication.activeWindow()
    try:
        LogViewerDialog(text, path, parent).exec()
    except Exception:
        QMessageBox.information(parent, "Log file", f"Log file:\n{path}", QMessageBox.Ok)


def open_log_folder(parent=None):
    """Help-menu action: open the folder containing the log file."""
    from PyReconstruct.modules.backend.func.logging_setup import log_file_path
    _open_log_folder(log_file_path())


def show_diagnostic_report(parent=None):
    """Help-menu action: show a copyable version/OS report (no error required)."""
    report = build_diagnostic_report()
    lead = (
        "<b>Diagnostic report</b><br><br>"
        "These details (your PyReconstruct version and operating system) help us "
        "diagnose problems."
    )
    show_error_report(
        _standard_summary(lead),
        report,
        parent,
        title="Diagnostic report",
        issue_url=prefilled_issue_url(gh_bug_form),
    )


def open_developer_email(kind: str, parent=None):
    """Help-menu action: open a filled-in email for the user to edit and send.

    ``kind`` is "bug" or "feature". When the computer reports that it could not
    open the link, a message shows the address and offers the same email as
    text. A computer can also take the link and then show nothing, and
    PyReconstruct is not told about that.
    """
    link, text = developer_email(kind)
    if _open_url(link):
        return
    if is_unattended():
        print(f"Could not open an email to {developers_email}")
        return
    _offer_email_text("Could not open email", "email program", text, parent)


# Faults already reported in this session, by _error_signature. See
# customExcepthook for what this is for.
_reported_signatures = set()


def _error_signature(exctype, tb):
    """Identify a fault by its type and the frame that raised it.

    Two occurrences of the same bug at the same line share a signature. The
    message is deliberately left out of the key, so what the key distinguishes
    is a raise site and not a problem: distinct problems raised from one shared
    ``raise`` statement -- the malformed-option errors from ``Series.getOption``
    are such a site -- collapse into a single report. Including the message
    would separate them, at the cost of defeating deduplication entirely for any
    fault whose message embeds a value that varies between occurrences (a
    coordinate, a filename, a section number), which is exactly the storm case.

    Returns None when there is no usable traceback, which the caller reads as
    "cannot be recognised again, so always report it".
    """
    try:
        frame = traceback.extract_tb(tb)[-1]
        return (getattr(exctype, "__name__", str(exctype)), frame.filename, frame.lineno)
    except Exception:
        return None


def customExcepthook(exctype, value, tb):
    """Global exception hook: show an error window with a copyable report.

    A given fault opens one window per session. The hook used to open one per
    occurrence, which is fine for a fault the user can stop provoking and a trap
    for one they cannot: an exception raised from a ``paintEvent`` recurs on
    every repaint, and closing its error window exposes the widget underneath,
    which repaints, which raises, which opens the next window. Reported on 1.21.0
    as an unstoppable stream of error windows that left Task Manager as the only
    way out.

    Deduplicating rather than rate-limiting is deliberate. A delay between
    windows would still leave the user closing them forever; what they need is
    for the app to say this once and then let them save their work and quit.
    Every occurrence is still written to the log file below, so nothing about the
    repetition is lost -- ``Help > Diagnostics > View log file`` shows it.

    A fault is only marked reported once a window has actually opened for it. A
    report can be suppressed here without being shown, because
    ``show_error_report`` refuses to open one from inside another's modal loop,
    and a fault whose window never appeared has not had its turn: marking it
    reported would spend the one window it is owed on nothing, and the user
    would never see it, in this session or any later moment of it. The startup
    timers ``MainWindow`` schedules make that ordinary rather than exotic -- they
    fire inside a report window's loop if one is up in the first few seconds.
    """
    sys.__excepthook__(exctype, value, tb)  # keep console output for terminal users

    report = build_error_report(exctype, value, tb)

    # Also record it in the log file, so it survives after the dialog is closed
    # and can be pulled up via Help > Diagnostics > View log file (best-effort).
    # Every occurrence is logged, including those whose window is suppressed below.
    try:
        from PyReconstruct.modules.backend.func.logging_setup import log_file_path
        with open(log_file_path(), "a", encoding="utf-8", errors="replace") as f:
            f.write("\n" + report + "\n")
    except Exception:
        pass

    # An error marked report_each_time tells the user what their data may now
    # hold after an action they chose (a failed trace import that could not
    # confirm a section is back): each one opens its window, a repeat too. The
    # modal guard in show_error_report still holds for it.
    each_time = getattr(value, "report_each_time", False) is True
    signature = _error_signature(exctype, tb)
    if signature is not None and signature in _reported_signatures and not each_time:
        return

    # An error can carry the words its window shows in place of its own text,
    # which the report keeps (a failed trace import's write error, after which
    # a section could not go back: what saving may keep, and where).
    shown = getattr(value, "report_summary", None)
    # Line breaks are kept, the way show_save_error keeps them: an exception
    # whose message is several lines (the malformed-option errors from
    # Series.getOption spell out the expected shape and the fix on their own
    # lines) otherwise arrives as one run-on paragraph, because the summary is
    # rich text and a bare newline is whitespace there.
    message = html.escape(shown if isinstance(shown, str) else str(value)).replace("\n", "<br>")
    lead = f"<b>An error occurred:</b><br><br>{message}"
    if not each_time:
        lead += (
            "<br><br>If this error happens again it will be written to the log "
            "file (<b>Help &gt; Diagnostics &gt; View log file</b>) "
            "instead of opening another window."
        )
    # Only spend this fault's one window once one has actually opened.
    if show_error_report(_standard_summary(lead, report), report) and signature is not None:
        _reported_signatures.add(signature)
