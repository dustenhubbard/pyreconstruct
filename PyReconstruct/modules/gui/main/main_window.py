"""The main window."""
from PyReconstruct.modules.constants.settings_domain import user_action


import functools
import gc
import html
import math
import shutil
import struct
import traceback
from contextlib import contextmanager, suppress
from time import monotonic

from shiboken6 import isValid
from PySide6.QtCore import QEvent, QKeyCombination, QObject, QTimer
from PySide6.QtGui import QKeySequence

from .main_imports import *

from PyReconstruct.modules.datatypes.section import Section, zarrHasScaleLevels
from PyReconstruct.modules.datatypes import collector, lazy_sections, local_stores, section_map, store_open, store_recovery, store_save
from PyReconstruct.modules.datatypes.series import SeriesSaveError
from PyReconstruct.modules.datatypes.trace_id import ChangedOutside
from PyReconstruct.modules.backend.image_name_match import (
    matchByNumber, zarrImageNames,
)
from PyReconstruct.modules.datatypes.series import (
    SectionMapError,
    SeriesClosedError,
    SeriesOpenError,
    SeriesOptionError,
)
from PyReconstruct.modules.backend.crop_zarr import CropError, CropStopped, LOG_NAME
from PyReconstruct.modules.backend.view.image_layer import dropReadAhead
from PyReconstruct.modules.gui.dialog.crop_zarr import cropWithProgress
from PyReconstruct.modules.gui.dialog.all_options import SERIES_CODE_NUL
from PyReconstruct.modules.gui.dialog.chosen_options import ChosenOptions
from PyReconstruct.modules.backend.func.window_geometry import (
    default_window_rect,
    window_geometry_is_usable,
)
from .status_readout import FieldStatusReadout
from .update_notice import UpdateNotice
from . import mac_menubar
from PyReconstruct.modules.gui.utils import appearance, bc_profile_name_taken
from PyReconstruct.modules.gui.table.history import setAsideText
from .wheel_steps import WheelSteps, zoom_factor
from .field_widget_4_data import tformRefusal
from . import field_widget_2_trace
from .field_widget_3_object import refuseMeshesWhileHeld, refuseWhileHeld
from PyReconstruct.modules.constants import removeSeriesFiles
from PyReconstruct.modules.constants.roi_mode import roi_mode_enabled
from PyReconstruct.modules.constants.settings_domain import (
    settings_for, fold_series_settings_once,
)
from PyReconstruct.modules.datatypes.series_owner import app_display_name
from PyReconstruct.modules.gui.utils.app_icon import window_icon, apply_holiday_dock_icon
from PyReconstruct.modules.backend.autoseg.conversions import label_import_problem

# The newer version the launch check found and the user has not opened yet.
# Per app (settings_domain.PER_APP_KEYS): the two flavors follow different
# feeds, and a nightly version shown in the stable app would be wrong.
UPDATE_NOTICE_KEY = "update_notice_version"

# The calibration offered for a new series made from images, in microns per
# image pixel: 2 nm, the pixel size the tSEM images are taken at. A series
# made from a .ser keeps the calibration in its files, and a saved series
# keeps its own.
NEW_SERIES_MAG = 0.002


def _importLabels(window, written, *args):
    """labelsToObjects, then a new undo history if it tried to save a section (written)."""
    field, failed = window.field, Exception
    try:
        imported = labelsToObjects(window.series, *args, written=written)
        failed = ()
        return imported
    finally:
        if written:
            with suppress(failed):  # the import's own error is the one to show
                field.series_states.startOver(filter(None, (field.section, field.b_section)))


def _showImportedGroups(window):
    """List new groups in the Groups menu. Goes last: a stop here loses no label."""
    for group, names in window.series.object_groups.groups.items():
        if names & window.series.data["objects"].keys():  # the series data has one of its objects
            window.series.groups_visibility.setdefault(group, True)
    window.createMenuBar()


def _notifyImported(window, names, message=""):
    """Show the message, and which hidden groups keep the objects in names out of the picture."""
    hidden = names and [
        '"' + group.replace('"', '""') + '"'
        for group, shown in sorted(window.series.groups_visibility.items())
        if not (shown or window.series.object_groups.getGroupObjects(group).isdisjoint(names))]
    # the welcome series never saves an import: turning a group on shows nothing there
    if hidden and not (window.field.show_all_traces or window.series.isWelcomeSeries()):
        message += ("\n\nImported labels in a hidden group are not shown.\n\n"
                    f"To show them, go to View ▸ Groups and turn on {', '.join(hidden)}.")
        if window.field.hide_trace_layer:
            message += " Then turn off Toggle hide all in the field's View menu."
    if message:
        _notifyLiteral(message.strip())


def windowGeometrySettings():
    """The settings object the window geometry is saved in.

    One place rather than three inline constructors, so a test can redirect the
    geometry read/write to a scratch file without going near the developer's
    real `KHLab/PyReconstruct` domain. Per app: the two flavors run side by
    side, and a shared blob would put one window exactly over the other.
    """
    return settings_for("window/geometry")


def sectionMapNotify(parent, text : str) -> bool:
    """Ask whether to open the last save of a series whose working folder's
    section map cannot be used (section_map.py). True for the button that
    opens the last save.

    Cancel, Escape and the close box open nothing and move nothing. With no
    user present the answer is True: the folder is moved aside, not removed.
    """
    if not user_is_present():
        print(text)
        return True
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(section_map.MAP_DIALOG_TITLE)
    box.setText(text)
    open_saved = box.addButton(section_map.MAP_OPEN_LAST_SAVED_BUTTON, QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(QMessageBox.Cancel)
    box.exec()
    return box.clickedButton() is open_saved


def bcProfileRefusal(series, snum : int, profiles : dict, profile : str):
    """Why a picked brightness/contrast profile is not displayed, or None.

    A file can hold values the palette cannot set, and the field then draws
    the section with another of its profiles, or cannot draw the value at all
    (Series.bcProfileProblem). Displayed anyway, the status bar and palette
    named it over the other profile's pixels, or the palette raised.

        Params:
            series (Series): the series
            snum (int): the displayed section
            profiles (dict): its profiles
            profile (str): the profile picked
    """
    problem = series.bcProfileProblem(profiles, profile)
    if problem is None:
        return None
    name = bc_profile_label(profile, profiles)
    if problem == "outside":
        reason = f'has brightness/contrast profile "{name}" with values outside -100 to 100'
    else:
        reason = f'has no usable brightness and contrast pair for profile "{name}"'
    return f"Section {snum} {reason}, so it was not selected. Choose another profile."


def _notifyLiteral(message):
    """Show a message with the names in it as written (_notifyLabelProblem)."""
    if "<" in message or "&" in message:
        message = f'<p style="white-space: pre-wrap">{html.escape(message)}</p>'
    notify(message)


def chooseBCProfile(window, profile : str) -> bool:
    """Display a brightness/contrast profile the user picked, if the field
    draws the displayed section with it (bcProfileRefusal). Otherwise say why,
    and nothing is switched or written.

        Params:
            window (MainWindow): the window
            profile (str): the profile picked
        Returns:
            (bool): True if the profile is displayed
    """
    section = window.field.section
    refusal = bcProfileRefusal(window.series, section.n, section.bc_profiles, profile)
    if refusal:
        _notifyLiteral(refusal)
        return False
    window.field.changeBCProfile(profile)
    return True


def _notifyLabelProblem(problem):
    """Show why a label group was refused, with its zarr and group names as written."""
    # Qt can read a < or & in a name as markup. Keep spaces and allow wrapping.
    if "<" in problem or "&" in problem:
        problem = f'<p style="white-space: pre-wrap">{html.escape(problem)}</p>'
    notify(problem)


def _rangeText(values) -> str:
    """One value, or the lowest and highest when the sections differ."""
    low, high = min(values), max(values)
    if abs(high - low) <= 1e-12:
        return f"{low:g}"
    return f"{low:g} to {high:g}"


def newSeriesCalibrationText(series) -> str:
    """The calibration and thickness a new series opened with, for a check."""
    sections = series.data["sections"].values()
    mags = [s["mag"] for s in sections]
    thicknesses = [s["thickness"] for s in sections]
    nm = _rangeText([m * 1000 for m in mags])
    lines = [
        f"Image calibration: {_rangeText(mags)} μm/px ({nm} nm per pixel)",
        f"Section thickness: {_rangeText(thicknesses)} μm",
    ]
    if len({round(m, 12) for m in mags}) > 1:
        lines.append("The sections do not all have the same calibration.")
    lines += [
        "",
        "To change the calibration, use "
        "Series ▸ Calibration ▸ Manually set pixel mag...",
    ]
    return "\n".join(lines)


def remappedBCProfile(current : str, profiles_dict : dict) -> str:
    """Return the name the displayed brightness/contrast profile has after a rewrite.

    `Series.modifyBCProfiles` rewrites `section.bc_profiles` on every section, so
    a rename or a deletion can remove the key `series.bc_profile` points at.
    `Section.brightness` and `Section.contrast` index `bc_profiles` by that name,
    so the pointer has to move with the rename.

        Params:
            current (str): the profile the series is displaying
            profiles_dict (dict): returned from the bc_profiles dialog, mapping
                new profile name -> old profile name, with None meaning deleted
        Returns:
            (str): the profile to display after the rewrite
    """
    # A new profile is recorded as new_name -> the current profile, so the
    # current profile can be the source of more than one entry. Its own
    # identity mapping wins: creating a profile must not switch to it.
    if profiles_dict.get(current) == current:
        return current

    for new_profile, old_profile in profiles_dict.items():
        if old_profile == current:
            return new_profile

    # Nothing carries the profile forward, so it was deleted. "default" is the
    # one profile the dialog refuses to rename or remove, hence always a valid
    # target. The remaining fallbacks are for a series whose sections somehow
    # have no "default" at all.
    survivors = sorted(
        new_profile
        for new_profile, old_profile in profiles_dict.items()
        if old_profile is not None
    )
    if "default" in survivors:
        return "default"
    elif survivors:
        return survivors[0]
    else:
        return current


## Returned by the openSeries helpers below in place of every `return` the
## single 200-line version used to make from inside the open sequence. A
## sentinel rather than None because None is a legitimate "nothing was
## recovered, fall through to the .jser" answer from _recoverUnsavedSeries,
## and the two must not collapse into one another.
_OPEN_ABORTED = object()


def _sameDir(a, b):
    """True if two paths name the same existing folder.

    Asks the filesystem rather than comparing strings, so a path that differs
    only in case on a case-insensitive volume, or reaches the folder through a
    symlink, still matches. A missing path matches nothing.
    """
    try:
        return os.path.samefile(a, b)
    except (OSError, TypeError, ValueError):
        return False


def _existingAncestor(p):
    """The nearest existing folder above a path, and the parts below it.

        Params:
            p (str): the path
        Returns:
            (str): the path itself if it exists, else its nearest existing
                ancestor, with links resolved
            (list): the names from that ancestor down to the path
    """
    p = os.path.abspath(p)
    rest = []
    while not os.path.lexists(p):
        head, tail = os.path.split(p)
        if head == p:
            break
        rest.insert(0, tail)
        p = head
    # resolve links, so a folder reached through a directory symlink is
    # probed on the volume it points to, not the one the link sits on
    return os.path.realpath(p), rest


def _probeEntries(folder):
    """Whether names inside a folder ignore case, judged by its entries.

    An entry whose case-swapped name reaches the same entry means the
    folder's volume ignores case. Nothing is written to the folder.

        Returns:
            (bool or None): None if no entry has letters to swap
    """
    try:
        entries = os.listdir(folder)
    except OSError:
        entries = []
    for name in entries:
        swapped = name.swapcase()
        if swapped == name:
            continue  # no letters to swap
        try:
            st = os.lstat(os.path.join(folder, name))
        except OSError:
            continue  # gone since the listing
        if swapped in entries:
            return False  # both spellings listed as separate entries
        try:
            alt = os.lstat(os.path.join(folder, swapped))
        except OSError:
            return False
        return (alt.st_dev, alt.st_ino) == (st.st_dev, st.st_ino)
    return None


## Linux: the inode flag a case-folding folder carries (chattr +F), read with
## FS_IOC_GETFLAGS, which is _IOR('f', 1, long)
_FS_CASEFOLD_FL = 0x40000000
_FS_IOC_GETFLAGS = (2 << 30) | (struct.calcsize("l") << 16) | (ord("f") << 8) | 1
## Linux: statfs f_type of the filesystems that fold case only in a folder
## carrying +F, so a folder without it keeps case. Others can fold case
## without the flag (vfat, exfat, ntfs3, a mounted share, xfs made with
## ascii-ci), so the flag says nothing there.
_LINUX_CASE_BY_FLAG_ONLY = {
    0xEF53,       # ext2, ext3, ext4
    0x9123683E,   # btrfs, which never folds case
    0x01021994,   # tmpfs
}
## macOS: pathconf name for _PC_CASE_SENSITIVE; os.pathconf_names lacks it
_PC_CASE_SENSITIVE = 11
## Windows: FileCaseSensitiveInfo and its FILE_CS_FLAG_CASE_SENSITIVE_DIR
_FILE_CASE_SENSITIVE_INFO = 23
_FILE_CS_FLAG_CASE_SENSITIVE_DIR = 0x1


def _askFolderCase(folder):
    """Whether names inside a folder ignore case, as the system reports it.

    Asks about the folder itself, never the one above it: Linux (chattr +F)
    and Windows (per-folder case sensitivity on NTFS) set case per folder,
    so an empty folder can fold case under a parent that does not, or the
    reverse. Nothing is written to the folder.

        Returns:
            (bool or None): None if the system gives no answer
    """
    try:
        if sys.platform == "darwin":
            # case is set per volume, and this names the folder's volume
            sensitive = os.pathconf(folder, _PC_CASE_SENSITIVE)
            return {0: True, 1: False}.get(sensitive)
        if sys.platform.startswith("linux"):
            if _linuxFolderFlags(folder) & _FS_CASEFOLD_FL:
                return True
            if _linuxFsType(folder) in _LINUX_CASE_BY_FLAG_ONLY:
                return False
            return None
        if sys.platform == "win32":
            flags = _windowsFolderCaseFlags(folder)
            if flags is None:
                return None
            return not flags & _FILE_CS_FLAG_CASE_SENSITIVE_DIR
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return None


def _linuxFolderFlags(folder):
    """The folder's inode flags (FS_IOC_GETFLAGS); OSError if it has none."""
    import fcntl
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NONBLOCK)
    try:
        buf = bytearray(8)
        fcntl.ioctl(fd, _FS_IOC_GETFLAGS, buf, True)
    finally:
        os.close(fd)
    return int.from_bytes(buf[:4], sys.byteorder)


def _linuxFsType(folder):
    """The statfs f_type of the folder's filesystem, or None."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    buf = ctypes.create_string_buffer(256)  # struct statfs; f_type is first
    if libc.statfs(os.fsencode(folder), buf) != 0:
        return None
    return ctypes.c_ulong.from_buffer(buf).value & 0xFFFFFFFF


def _windowsFolderCaseFlags(folder):
    """The folder's FileCaseSensitiveInfo flags on Windows, or None.

    A volume that keeps no flag (FAT, exFAT, most shares) refuses the call,
    which gives None.
    """
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel32.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    get_info = kernel32.GetFileInformationByHandleEx
    get_info.restype = wintypes.BOOL
    get_info.argtypes = (
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    )
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = create(
        folder,
        0x80,          # FILE_READ_ATTRIBUTES
        0x7,           # share read, write and delete
        None,
        3,             # OPEN_EXISTING
        0x02000000,    # FILE_FLAG_BACKUP_SEMANTICS, needed to open a folder
        None,
    )
    if handle in (None, wintypes.HANDLE(-1).value):
        return None
    try:
        flags = wintypes.DWORD(0)
        if not get_info(
            handle, _FILE_CASE_SENSITIVE_INFO,
            ctypes.byref(flags), ctypes.sizeof(flags),
        ):
            return None
    finally:
        kernel32.CloseHandle(handle)
    return flags.value


def _caseInsensitive(folder):
    """True if names inside a folder ignore case.

    Probes inside the folder first. With no entry to probe, it asks the
    system about the folder itself. It never judges the folder by the one
    above: a mounted drive sits on another volume, and on Linux and Windows
    one folder can fold case while the folder holding it does not.
    """
    folder = os.path.realpath(folder)
    found = _probeEntries(folder)
    if found is None:
        found = _askFolderCase(folder)
    if found is None:
        # Nothing could tell. Say case-insensitive: the caller then treats
        # names differing only in case as one file, which can only refuse a
        # save, never allow one over a series in the 3D scene.
        return True
    return found


def _samePath(a, b):
    """True if two paths name the same file, or would if it existed.

    Asks the filesystem when both exist, like _sameDir, so a symlink or hard
    link matches its target. Otherwise compares the resolved paths, so a path
    whose file is gone still matches itself under another spelling of its
    folder (/tmp and /private/tmp on macOS). Failing that, it compares the
    nearest folders that exist, and the names below them, ignoring case when
    that folder does (Data/B.jser and data/b.jser on macOS).
    """
    if not a or not b:
        return False
    if _sameDir(a, b):
        return True
    # exact, not normcase: on Windows that lowercases, and a folder there
    # can be case-sensitive; names differing in case are judged below
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    a_dir, a_rest = _existingAncestor(a)
    b_dir, b_rest = _existingAncestor(b)
    if not a_rest or len(a_rest) != len(b_rest) or not _sameDir(a_dir, b_dir):
        return False
    if a_rest == b_rest:
        return True
    return _caseInsensitive(a_dir) and (
        [n.casefold() for n in a_rest] == [n.casefold() for n in b_rest]
    )


## How fresh a timer file in a hidden series dir has to be for the series to
## count as open in another window. The open window rewrites that file every 5
## seconds (FieldWidget.markTime), so this has to stay comfortably above 5 or a
## live window stops looking live between beats. Was an unexplained literal 7
## buried in the middle of openSeries.
_SERIES_LOCK_HEARTBEAT = 7


def _seriesTransition(method):
    """Run a MainWindow method as a series transition (MainWindow.seriesTransition)."""
    @functools.wraps(method)
    def transition(self, *args, **kwargs):
        with self.seriesTransition():
            return method(self, *args, **kwargs)
    return transition


class _DrawBeforeInput(QObject):
    """Draws the section a Page Up, Page Down or wheel step moved to before
    any other input is handled.

    Installed on the application only while that drawing waits (see
    MainWindow.drawLater). A click picks from what is drawn, so it must find
    the section moved to on the screen. More Page Up, Page Down and wheel
    input joins the wait.
    """

    DRAW_FIRST = {
        QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress,
        QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
        QEvent.Type.TabletPress, QEvent.Type.TouchBegin,
        QEvent.Type.ContextMenu, QEvent.Type.DragEnter, QEvent.Type.Drop,
    }

    # input that starts a press, a drag or a touch
    PRESSES = {
        QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
        QEvent.Type.TabletPress, QEvent.Type.TouchBegin,
    }

    def __init__(self, mainwindow):
        super().__init__(mainwindow)
        self.mainwindow = mainwindow

    def eventFilter(self, obj, event):
        if (event.type() in self.DRAW_FIRST
                and not self.mainwindow.isSectionStepKey(event)):
            try:
                self.mainwindow.drawPending()
            except Exception:
                # The error window runs its own event loop, where the release
                # of this press may come, or the release comes after it. A
                # press delivered after its release left the button held (a
                # held middle button stops wheel paging), and a release alone
                # still acts: Host linked the objects a right-click was to
                # cancel. So the press is dropped, and marked dropped before
                # the window opens, so its release finishes nothing. A key
                # still goes on (Save, Quit), as when a step's draw fails.
                pressed = event.type() in self.PRESSES
                field = getattr(self.mainwindow, "field", None)
                if pressed and field is not None:
                    field.dropPress()
                # an error raised in a filter never reached the error
                # window: a draw that failed here left the section left on
                # the screen with no word of it
                sys.excepthook(*sys.exc_info())
                return pressed
        return False


class MainWindow(QMainWindow):

    def __init__(self, filename, staged_update=None):
        """Constructs a skeleton for an empty main window.

        ``staged_update`` is what an in-app restart hands on from the window
        before (``stagedUpdate``), so the update still goes in at the quit.
        """
        super().__init__() # initialize QMainWindow

        ## Catch all exceptions and display errors
        sys.excepthook = customExcepthook  # defined in gui.utils

        self.setWindowTitle(app_display_name())
        self.setWindowIcon(window_icon())
        apply_holiday_dock_icon()

        ## Restore the saved window geometry, or fall back to a modest default
        screen = QApplication.primaryScreen()
        self.screen_info = get_screen_info(screen)

        geometry = windowGeometrySettings().value("window/geometry")
        restored = False
        if geometry is not None:
            restored = self.restoreGeometry(geometry)

        if not (restored and self._restoredGeometryIsUsable()):
            # First launch, OR a restored geometry that no longer fits the
            # current displays -- classically after moving between a 1x external
            # monitor and a 2x (Retina) internal panel, which can restore a
            # tiny or off-screen window. Fall back to DEFAULT_SCREEN_FRACTION of
            # the primary screen, centered (not near-maximized).
            self.setGeometry(*self.defaultWindowGeometry())

        self.series                 =  None
        self.series_data            =  None
        self.field                  =  None
        self.menubar                =  None
        self.mouse_palette          =  None
        self.zarr_palette           =  None
        self.viewer                 =  None
        self.side_view              =  None
        self.shortcuts_widget       =  None
        self.is_zooming             =  False
        self.wheel_steps            =  WheelSteps()
        self._draw_timer            =  None   # draws a section stepped to
        self._draw_since            =  0.0    # when the waiting draw was first asked
        self._draw_filter           =  None   # draws it before other input
        self.restart_mainwindow     =  False
        self._updater_pool          =  None   # in-flight update guard
        self._pending_installer     =  None   # launched on the accepted close
        self._pending_update_dir    =  None
        self._pending_inplace       =  None   # an update staged in place, swapped in at quit
        if staged_update is not None:
            from PyReconstruct.modules.backend.updater import inplace
            self._pending_inplace = inplace.Pending(**staged_update)
        self.check_actions_enabled  =  False
        self.actions_initialized    =  False
        self._series_transition     =  False  # see seriesTransition

        ## Set constant tracking for mouse modes
        self.setMouseTracking(True)

        ## Create status bar bottom of main window
        self.statusbar = self.statusBar()

        ## The field's readout -- section, alignment, brightness/contrast
        ## profile, cursor coordinates, closest trace -- is a continuous
        ## display, so it gets a permanent widget rather than a temporary
        ## message. Qt clears the temporary message on every status-tip event,
        ## and hovering a QAction with no status tip sends an empty one, which
        ## is what used to blank the readout on a trip to the menu bar. A
        ## NORMAL status-bar widget, not a permanent one: permanent widgets are
        ## right-anchored, which read as a jarring change for no reason a
        ## regular user could see. A normal widget sits on the left like the
        ## old readout did, and still fixes the original blanking bug: menu
        ## status-tip events clear the TEMPORARY message, and the readout is a
        ## widget now, not a message.
        ## The one trade: while a real showMessage notice is up (the curation
        ## acknowledgment) Qt hides normal widgets, so the
        ## notice briefly takes the readout's place and the readout returns
        ## when it expires. test_banner_paints keeps the notice area painting.
        ##
        ## Its first three parts are clickable: section, alignment and
        ## brightness/contrast profile are the three things a user switches
        ## most often, and the readout is already naming the current one right
        ## under the pointer. See gui/main/status_readout.py for why a segment
        ## has to be its own widget.
        self.status_readout = FieldStatusReadout()
        self.status_readout.lists_clicked.connect(self.toggleLists)
        self.status_readout.section_clicked.connect(self.sectionJumpFromStatusBar)
        # right-click keeps the classic Go To Section dialog
        self.status_readout.section_segment.right_clicked.connect(
            lambda: self.changeSection()
        )
        self.status_readout.alignment_clicked.connect(self.quickSwitchAlignment)
        self.status_readout.bc_profile_clicked.connect(self.quickSwitchBCProfile)
        self.statusbar.addWidget(self.status_readout, 0)

        ## The quiet update notice (#430): hidden until the launch check finds
        ## a newer build, then it stays until clicked. A permanent widget, so a
        ## showMessage notice never hides it; clicking runs the same check as
        ## Help > Check for updates.
        self.update_notice = UpdateNotice()
        self.update_notice.setObjectName("update_notice")
        self.update_notice.clicked.connect(self.openUpdateNotice)
        self.update_notice.hide()
        self.statusbar.addPermanentWidget(self.update_notice, 0)

        ## Take B off ROI mode if an older Dev build stored it, before opening
        ## a series builds the shortcuts
        self.clearRoiBKeyStartup()

        ## Open series if requested thru CLI
        if filename and Path(filename).exists():
            
            self.openSeries(jser_fp=filename)

        ## Otherwise open welcome series
        else:

            self.openWelcomeSeries()

        ## Set main window as parent of progress bar
        setMainWindow(self)

        ## Draw the stored theme; a launch never writes the theme setting
        self.applyTheme(self.series.getOption("theme", write_default=False))

        self.show()
        self._shown_geometry = self.saveGeometry()

        ## Resolve the username silently -- no prompt on launch
        self.resolveUsernameStartup()

        ## The open-time notices skipped above for the first open, now that
        ## the window is up (resolveUsernameStartup runs notifyNewEditor)
        self.notifyUnreadableHistory()

        ## One-time settings correction, before anything reads the option below
        self.applyUpdateCheckDefaultStartup()

        ## Background update check (frozen builds), once the window is up
        self.update_check_timer = self._startupTimer(2500, self.checkForUpdatesStartup)

        ## First-launch / post-update "What's new" (once per version, dismissible)
        self.whats_new_timer = self._startupTimer(750, self.showWhatsNewStartup)

    def _startupTimer(self, msec, handler):
        """Arm a startup handler on a single-shot timer this window owns.

        A bare `QTimer.singleShot` belongs to no window and outlives one that
        closes before it fires: after `Restart PyReconstruct`, or a close in
        the first seconds, the handler still ran on the closed window while
        the next one was on screen. Parented here so the timer dies with the
        window, and kept as an attribute so `closeEvent` can stop it.
        """
        from PySide6.QtCore import QTimer
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(handler)
        timer.start(msec)
        return timer

    def _restoredGeometryIsUsable(self) -> bool:
        """Whether the just-restored geometry is usable on the current screens.

        Guards against Qt restoring a tiny or off-screen window when the display
        setup changed since it was saved (classically, moving between a 1x
        external monitor and a 2x Retina panel). A window restored maximized or
        fullscreen is always usable regardless of its stored normal geometry.
        """
        if self.isMaximized() or self.isFullScreen():
            return True
        g = self.geometry()
        window_rect = (g.x(), g.y(), g.width(), g.height())
        screen_rects = [
            (a.x(), a.y(), a.width(), a.height())
            for a in (screen.availableGeometry() for screen in QApplication.screens())
        ]
        return window_geometry_is_usable(window_rect, screen_rects)

    def defaultWindowGeometry(self) -> tuple:
        """The centered fallback window rect, as ``(x, y, w, h)``.

        The primary screen is re-read here rather than taken from
        ``self.screen_info``, which is captured once in ``__init__``: a reset
        asked for after the displays changed has to size against the screen
        that exists now. ``self.screen_info`` is left alone because
        ``custom_plotter`` reads its dpi.
        """
        screen = QApplication.primaryScreen()
        info = get_screen_info(screen) if screen is not None else self.screen_info
        return default_window_rect(info["width"], info["height"])

    def resetWindowGeometry(self):
        """Restore the main window to the centered default size and position.

        For the window that cannot be fixed by hand: parked off every screen, or
        shrunk too small to grab. Nothing here reads the current geometry, so a
        garbage rect is replaced rather than adjusted. A maximized or fullscreen
        window is taken out of that state first, because ``setGeometry`` on one
        changes only the stored normal geometry and nothing visibly moves.

        The saved setting is overwritten too, so the reset survives a restart
        even if the app never reaches ``closeEvent``.
        """
        if self.isFullScreen() or self.isMaximized():
            self.showNormal()

        self.setGeometry(*self.defaultWindowGeometry())

        with user_action():
            windowGeometrySettings().setValue("window/geometry", self.saveGeometry())

    def openWelcomeSeries(self):
        """Open a welcome series."""

        w_ser, w_secs, w_src = get_welcome_setup()
        welcome_series = Series(w_ser, w_secs)
        welcome_series.src_dir = w_src
            
        self.openSeries(series_obj=welcome_series)

    def test(self) -> None:
        """Run test here."""
        
        print("test!")
        
    def createMenuBar(self):
        """Create the menu for the main window."""
        menu = return_menubar(self)

        if self.menubar:
            
            clearMenuBar(self, self.menubar)
            
        else:
            
            self.menubar = self.menuBar()
            self.menubar.setNativeMenuBar(False)

        ## Populate menu bar with menus and options
        populateMenuBar(self, self.menubar, menu)

        ## Embed the macOS-style search field at the top of the Help menu.
        ## Built here rather than in return_help_menu: the menu definitions
        ## are pure data that tests construct without a QApplication, and a
        ## QWidgetAction needs live widgets. The remappable key (Ctrl+K)
        ## stays on searchmenus_act in the definitions, whose handler
        ## (openMenuSearch) opens Help and focuses this field. Rebuilt per
        ## createMenuBar pass and parented to the Help menu, so it dies with
        ## the menu it decorates.
        from shiboken6 import getCppPointer
        from PyReconstruct.modules.gui.main.menu_search import MenuSearchField
        self.menusearchfield_act = MenuSearchField(self, self.helpmenu)
        first_help_action = self.helpmenu.actions()[0]
        self.helpmenu.insertAction(first_help_action, self.menusearchfield_act)
        ## The "Search menus..." row itself comes OFF the menu: the row and the
        ## field said the same thing twice, and the field now shows the chord
        ## at its right edge. The action must outlive its row: newAction
        ## attached it to this window besides the menu, so the remappable chord
        ## still fires openMenuSearch with no visible row anywhere, and the
        ## shortcuts dialog still lists and rebinds it by act_name. The
        ## definition tuple stays so every rebuild keeps building the carrier.
        ## An invisible row is no substitute: a setVisible(False) action's
        ## shortcut goes dead (measured on this PySide6).
        self.helpmenu.removeAction(self.searchmenus_act)
        ## Off the menu, the carrier is also off clearMenuBar's teardown
        ## walk, and newAction's remove-previous cannot be trusted to catch
        ## it: the stored wrapper can read as dead while the C++ action
        ## lives on (the trap _submenus_by_title_action documents).
        ## Unswept, every rebuild leaked one more live Ctrl+K action onto
        ## the window, and the shortcuts dialog reported the pile-up as a
        ## collision. Swept by objectName through fresh wrappers from
        ## actions(), which are always valid; matched by C++ pointer, since
        ## two wrappers of one action need not be one object.
        self.searchmenus_act.setObjectName("searchmenus_act")
        keep = getCppPointer(self.searchmenus_act)[0]
        for stale in self.actions():
            if (
                stale.objectName() == "searchmenus_act"
                and getCppPointer(stale)[0] != keep
            ):
                self.removeAction(stale)

        ## The Lists pill's hover names the collapse shortcut. Read from the
        ## live action each menubar build, so a rebind through the shortcuts
        ## dialog (which rebuilds the menubar) updates the hover too.
        ## NativeText renders the platform's own chord.
        if hasattr(self, "status_readout") and hasattr(self, "togglelists_act"):
            from PySide6.QtGui import QKeySequence
            key = self.togglelists_act.shortcut().toString(QKeySequence.NativeText)
            self.status_readout.lists_segment.setToolTip(
                f"Lists ({key})" if key else "Lists"
            )

        ## Seed menubar checkables that have no aboutToShow resync hook from the
        ## live option, so they are correct on first show. checkActions keeps
        ## them synced thereafter (see its View-toggle block). NOTE: the menubar
        ## has no per-open resync, so an external change to show_ztraces (e.g.
        ## the all-options dialog) is only reflected on the next checkActions
        ## pass (field interactions) or menubar rebuild -- an accepted
        ## limitation for a rarely-out-of-band toggle.
        self.toggleztraces_act.setChecked(bool(self.series.getOption("show_ztraces")))

        ## The What's-new popup toggle is the exception to the note above: the
        ## dialog's "Show this changelog window after each update?" box can flip the stored preference
        ## behind the menu's back, so it resyncs on every Help open besides the
        ## build-time seed. The connection is made per rebuild without
        ## disconnecting: clearMenuBar discards the previous helpmenu, and the
        ## connection dies with it.
        self.syncWhatsNewPopupToggle()
        self.helpmenu.aboutToShow.connect(self.syncWhatsNewPopupToggle)
        self.helpmenu.aboutToShow.connect(self.syncUpdateCheckToggle)

        ## The context menus REUSE this menubar's QActions (the cut/copy/
        ## paste rows, gated through trace_actions in checkActions), so a
        ## menubar rebuild orphans them: the old generation dies with the
        ## clear, and the next field click raised RuntimeError from
        ## checkActions until something else happened to rebuild the context
        ## menus (found 2026-08-28; Clear recents and add-to-a-new-group were
        ## the reachable paths). Rebuilding them here makes the pair one
        ## operation. Guarded: the very first createMenuBar of a window runs
        ## before the field exists, and openSeries builds the context menus
        ## itself right after this returns.
        if getattr(self, "field_menu", None) is not None:
            self.createContextMenus()

    def createContextMenus(self):
        """Create right-click menus used in the field."""
        ## Both menus are parented to the window, so without this the old
        ## generation outlived every rebuild (one pair per series open, per
        ## menubar rebuild). The actions inside them belong to the menubar
        ## generations and die with those; only the QMenu shells linger.
        ## Detached BEFORE the deferred delete, so the old shells leave the
        ## window's child list now rather than whenever the event loop next
        ## drains deferred deletions.
        ## isinstance, not a bare None-check: test stubs (and any embedder)
        ## may carry these names as something other than a QMenu.
        for stale in (getattr(self, "field_menu", None),
                      getattr(self, "label_menu", None)):
            if isinstance(stale, QMenu) and isValid(stale):
                stale.setParent(None)
                stale.deleteLater()

        ## Create user columns options
        field_menu_list = get_field_menu_list(self)
        self.field_menu = QMenu(self)
        populateMenu(self, self.field_menu, field_menu_list)

        ## Grey out export formats whose optional dependency is missing
        ## (e.g. Collada/.dae without 'pycollada', as in frozen builds).
        disable_unavailable_export_formats(self)

        ## Organize actions
        self.trace_actions = [
            self.tracemenu,
            self.objectmenu,
            # hoisted out of the Trace submenu onto the top strip -- they were
            # gated by disabling tracemenu, so they must be gated here now
            self.mergetraces_act,
            self.mergeobjects_act,
            self.hidetraces_act,
            self.cut_act,
            self.copy_act,
            self.copytosections_act,
            self.deletefromsections_act,
            self.pasteattributes_act,
        ]
        self.ztrace_actions = [
            self.ztracemenu
        ]

        ## Create label menu (shown when right-clicking a zarr overlay label).
        label_menu_list = get_label_menu_list(self)
        self.label_menu = QMenu(self)
        populateMenu(self, self.label_menu, label_menu_list)

        ## Check alignment in alignment submenu
        self.changeAlignment(self.series.alignment)

        ## A rebuilt menubar starts with every new action enabled, and the
        ## last checkActions ran on the actions it replaced. A series opened
        ## in place (the field is reused, so nothing redraws after this) or
        ## Clear recents left Undo, Redo, Cut, Copy and Paste on with nothing
        ## to act on until the next redraw, and their keys fired. This runs
        ## on every rebuild once the window has its actions; the very first
        ## open is synced by the redraw when the window first shows.
        self.checkActions()

        ## The macOS Dev bar at the top of the screen reuses actions from
        ## both builds (selectall_act lives in the field menu), so it is
        ## rebuilt after the last of them; this also ends every createMenuBar
        mac_menubar.rebuild(self)

    def checkActions(self, clicked_label=None):
        """Define enabled and disabled actions based on field context.

        Each entity scope is live when that scope has a selection, and the
        clicked item does not enter into it: every command in both scopes acts
        on the SELECTION (trace_function / ztrace_function supply it and return
        early when it is empty). This replaced two rules that together left the
        z-trace menu reading as empty -- an exclusive-or that disabled BOTH
        menus whenever traces and z-traces were selected at once, and a
        clicked-item test that answered a question no handler asks. The
        relabelling top-level edit row those rules served is gone with the
        menu reorganization; scope is chosen by opening "Trace" or "Ztrace".

            Params:
                clicked_label: the zarr overlay label under the cursor, when
                    the label menu is the one being opened
        """
        ## Skip if actions not initialized
        if not self.actions_initialized:
            return

        field_section = self.field.section
        selected_traces = field_section.selected_traces
        selected_ztraces = field_section.selected_ztraces

        for a in self.trace_actions:
            a.setEnabled(bool(selected_traces))

        for a in self.ztrace_actions:
            a.setEnabled(bool(selected_ztraces))

        # check labels
        if clicked_label:

            zarr_layer = self.field.zarr_layer

            if clicked_label in zarr_layer.selected_ids:

                self.importlabels_act.setEnabled(True)
                # merge needs at least two selected labels; disable otherwise
                # (do not leave a stale enabled state from a prior >1 selection)
                self.mergelabels_act.setEnabled(len(zarr_layer.selected_ids) > 1)

            else:

                self.importlabels_act.setEnabled(False)
                self.mergelabels_act.setEnabled(False)
        
        #### Menubar ###############################################################################

        ## Disable saving welcome series
        is_not_welcome_series = not self.series.isWelcomeSeries()
        self.save_act.setEnabled(is_not_welcome_series)
        self.saveas_act.setEnabled(is_not_welcome_series)
        self.backupmenu.setEnabled(is_not_welcome_series)

        ## Check for palette
        self.syncPaletteToggles()

        ## Sync the View-submenu checkboxes to the live field state so they are
        ## accurate every time the menu opens (state can change via shortcut,
        ## other menus, or programmatically). setChecked emits `toggled`, not
        ## `triggered`, and the handlers are connected to `triggered`, so this
        ## resync never re-fires a toggle handler.
        self.focus_act.setChecked(bool(self.field.focus_mode))
        self.hideall_act.setChecked(self.field.hide_trace_layer)
        self.showall_act.setChecked(self.field.show_all_traces)
        self.hideimage_act.setChecked(self.field.hide_image)
        self.blend_act.setChecked(self.field.blend_sections)

        ## Focus mode needs a selection to turn ON (it focuses the selected
        ## object); disabling the checkbox when nothing is selected avoids the
        ## "Please select at least one trace" error from a menu click. Stays
        ## enabled while already in focus mode so it can always be turned off.
        self.focus_act.setEnabled(bool(self.field.focus_mode) or bool(selected_traces))

        ## Menubar "Show z-traces" checkbox: same live-state resync as the
        ## field View toggles above (setChecked emits `toggled`, not
        ## `triggered`, so it never re-fires the handler).
        self.toggleztraces_act.setChecked(bool(self.series.getOption("show_ztraces")))

        ## Group visibility
        for group, viz in self.series.groups_visibility.items():
            try:
                menu_attr = getattr(self, f"{group}_viz_act")
                menu_attr.setChecked(viz)
            except AttributeError:
                pass

        ## Undo/redo
        can_undo_3D, can_undo_2D, _ = self.field.series_states.canUndo(self.field.section.n)
        # an open scissors cut has no undo state yet, but undo() finishes it
        # and takes it back, so Undo is on for it on a section with no history
        cut_open = self.field.is_scissoring and self.field.is_line_tracing
        self.undo_act.setEnabled(can_undo_3D or can_undo_2D or cut_open)
        can_redo_3D, can_redo_2D, _ = self.field.series_states.canUndo(self.field.section.n, redo=True)
        self.redo_act.setEnabled(can_redo_3D or can_redo_2D)

        ## Check clipboard for paste options
        if self.field.clipboard:
            self.paste_act.setEnabled(True)
        else:
            self.paste_act.setEnabled(False)
            self.pasteattributes_act.setEnabled(False)

        ## Zarr images
        self.zarrimage_act.setEnabled(not self.field.section_layer.is_zarr_file)
        self.scalezarr_act.setEnabled(self.field.section_layer.is_zarr_file)

        ## Calibrate
        self.calibrate_act.setEnabled(bool(self.field.section.selected_traces))

        ## "Restore previous visibility" (object menu) needs a snapshot, which
        ## only "Hide other objects" takes and only the restore consumes. The
        ## field menu is populated onto this window, so this covers the field
        ## surface; the object list's own copy is synced in
        ## ObjectTableWidget.contextMenuEvent.
        sync_restore_visibility_action(self, self.field.visibility_snapshot)

        ## The field's series-wide visibility rows reach the traces the ROI
        ## box hides, so they wait for it to be off; the object list's own
        ## copies are not limited by the box. Every other field command that
        ## acts by object name refuses while the box is on (refuseWhileRoiBox).
        box_off = not self.field.roi_box_on
        self.hideallobj_act.setEnabled(box_off)
        self.showallobj_act.setEnabled(box_off)
        if not box_off:
            self.restorevisibility_act.setEnabled(False)

        # ## Zarr layer
        # self.removezarrlayer_act.setEnabled(bool(self.series.zarr_overlay_fp))
            
    def createShortcuts(self):
        """Create shortcuts that are NOT included in any menus."""
        # domain translate motions
        shortcuts = [
            ("Backspace", self.backspace),

            ("Ctrl+Left", lambda : self.translate("left", "small")),
            ("Left", lambda : self.translate("left", "med")),
            ("Shift+Left", lambda : self.translate("left", "big")),
            ("Ctrl+Right", lambda : self.translate("right", "small")),
            ("Right", lambda : self.translate("right", "med")),
            ("Shift+Right", lambda : self.translate("right", "big")),
            ("Ctrl+Up", lambda : self.translate("up", "small")),
            ("Up", lambda : self.translate("up", "med")),
            ("Shift+Up", lambda : self.translate("up", "big")),
            ("Ctrl+Down", lambda : self.translate("down", "small")),
            ("Down", lambda : self.translate("down", "med")),
            ("Shift+Down", lambda : self.translate("down", "big")),

            ("Ctrl+Shift+Left", self.field.rotateTform),
            ("Ctrl+Shift+Right", lambda : self.field.rotateTform(cc=False)),

            ("F1", lambda : self.field.scaleTform(sx=1.005)),
            ("Shift+F1", lambda : self.field.scaleTform(sx=0.995)),
            ("F2", lambda : self.field.scaleTform(sy=1.005)),
            ("Shift+F2", lambda : self.field.scaleTform(sy=0.995)),
            ("F3", lambda : self.field.shearTform(sx=0.005)),
            ("Shift+F3", lambda : self.field.shearTform(sx=-0.005)),
            ("F4", lambda : self.field.shearTform(sy=0.005)),
            ("Shift+F4", lambda : self.field.shearTform(sy=-0.005)),
        ]

        for kbd, act in shortcuts:
            self.addAction("", kbd, act)
    
    def createPaletteShortcuts(self):
        """Create shortcuts associate with the mouse palette."""
        # trace palette shortcuts (1-20)
        trace_shortcuts = []
        for i in range(1, 21):
            sc_str = ""
            if (i-1) // 10 > 0:
                sc_str += "Shift+"
            sc_str += str(i % 10)
            s_switch = (
                sc_str,
                lambda pos=i-1 : self.mouse_palette.activatePaletteButton(pos)
            )
            s_modify = (
                "Ctrl+" + sc_str,
                lambda pos=i-1 : self.mouse_palette.modifyPaletteButton(pos)
            )
            trace_shortcuts.append(s_switch)
            trace_shortcuts.append(s_modify)
        
        for kbd, act in trace_shortcuts:
            self.addAction("", kbd, act)

        
        # mouse mode shortcuts (F1-F8)
        mode_shortcuts = [
            ("usepointer_act", lambda : self.mouse_palette.activateModeButton("Pointer")),
            ("usepanzoom_act", lambda : self.mouse_palette.activateModeButton("Pan/Zoom")),
            ("useknife_act", lambda : self.mouse_palette.activateModeButton("Knife")),
            ("usescissors_act", lambda : self.mouse_palette.activateModeButton("Scissors")),
            ("usectrace_act", lambda : self.mouse_palette.activateModeButton("Closed Trace")),
            ("useotrace_act", lambda : self.mouse_palette.activateModeButton("Open Trace")),
            ("usestamp_act", lambda : self.mouse_palette.activateModeButton("Stamp")),
            ("usegrid_act", lambda : self.mouse_palette.activateModeButton("Grid")),
            ("useflag_act", lambda : self.mouse_palette.activateModeButton("Flag")),
            ("usehost_act", lambda : self.mouse_palette.activateModeButton("Host")),
        ]
        # held: B picks ROI mode only with PYRECON_ROI_MODE=1
        if roi_mode_enabled():
            mode_shortcuts.append(
                ("useroi_act", lambda : self.mouse_palette.activateModeButton("ROI mode"))
            )
  
        for act_name, act in mode_shortcuts:
            setattr(
                self, 
                act_name, 
                self.addAction("", self.series.getOption(act_name), act)
            )
    
    def findImagesBesideJser(self) -> bool:
        """Attempt to recover missing images from the jser's own directory.

        A moved or shared series usually travels with its images, so the
        directory holding the jser is tried before prompting the user: first
        the image file itself, then a zarr there (a folder whose name ends in
        "zarr") that holds the section's image. A zarr is used only when it
        is the one zarr there that does; with two or more, which one the
        series means is the user's choice.

            Returns:
                (bool) True if the images were located and loaded
        """
        jser_dir = os.path.dirname(self.series.jser_fp)
        section = self.field.section
        # probe for the image file, but hand changeSrcDir its DIRECTORY
        candidate = os.path.join(jser_dir, os.path.basename(section.src))
        if os.path.isfile(candidate):
            self.changeSrcDir(jser_dir)
            return bool(self.field.section_layer.image_found)
        zarrs = zarrsHoldingImage(jser_dir, section.zarr_key)
        if len(zarrs) != 1:
            return False
        self.changeSrcDir(zarrs[0])
        return bool(self.field.section_layer.image_found)

    @_seriesTransition
    def changeSrcDir(self, new_src_dir : str = None, notify=False):
        """Open a series of dialogs to change the image source directory.
        
            Params:
                new_src_dir (str): the new image directory
                notify (bool): True if user is to be notified with a pop-up
        """
        if notify:
            reply = QMessageBox.question(
                self,
                "Images Not Found",
                "Images not found.\nWould you like to locate them?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes
            )
            if reply == QMessageBox.No:
                return
        if new_src_dir is None:
            new_src_dir = FileDialog.get(
                "dir",
                self,
                "Select folder containing images",
            )
        if not new_src_dir: return
        
        self.series.src_dir = new_src_dir
        if self.field:
            self.field.reloadImage()
            # the view may have been saved where the image is not
            self.offerHomeIfViewOffImage()
        self.seriesModified(True)

        # a zarr holding none of the series' image names may still be its
        # zarr, with the images named another way
        if (not self.field.section_layer.image_found and
            self.field.section_layer.is_zarr_file and
            user_is_present()):
            self.offerZarrImageNames()
        
        # prompt user to scale zarr images if not scaled
        if (self.field.section_layer.image_found and
            self.field.section_layer.is_zarr_file and
            not self.field.section_layer.is_scaled and
            not self._imagesAreFlatZarr() and
            user_is_present()):
            reply = QMessageBox.question(
                self,
                "Zarr Scaling",
                "Zarr file not scaled.\nWould you like to update the zarr with scales?",
                QMessageBox.Yes,
                QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                self.srcToZarr(create_new=False)
    
    def _imagesAreFlatZarr(self) -> bool:
        """Whether the series images are a zarr of the first, flat layout.

        That layout keeps each image at the root, with no scale_N folders.
        PyReconstruct shows it as it is (Section.zarr_flat), but the scale
        update reads scale_1 and cannot run on it.
        """
        src_dir = self.series.src_dir
        if not src_dir.endswith("zarr"):
            return False
        try:
            return not zarrHasScaleLevels(src_dir)
        except OSError:
            return False

    def offerZarrImageNames(self) -> bool:
        """Offer the image names of the zarr the series points at.

        For a zarr that holds none of the series' image names: when every
        section pairs with one image there by the number in its image name,
        the pairs and a few sections' traces over the proposed images are
        shown, and on confirmation the names are applied to the open series
        the way Edit all image sources does. The zarr is never changed. When
        the names cannot be paired, a notice says why and nothing changes.

            Returns:
                (bool) True if the image names were changed
        """
        series = self.series
        zarr_dir = series.src_dir
        try:
            zarr_names = zarrImageNames(zarr_dir)
        except OSError:
            return False
        series_names = {
            snum: Section.imageName(data["src"])
            for snum, data in series.data["sections"].items()
        }
        if any(name in zarr_names for name in series_names.values()):
            # some section has its image here: a missing image, not a naming
            return False
        zarr_name = os.path.basename(os.path.normpath(zarr_dir))
        match, reason = matchByNumber(series_names, sorted(zarr_names))
        if match is None:
            notify(
                f"No section image in this series is in {zarr_name}, and the "
                f"names cannot be matched by number: {reason}.\n"
                "The image names were not changed."
            )
            return False
        if refuseWhileHeld(self.field):
            return False
        dialog = MatchImageNamesDialog(self, series, series_names, match, zarr_dir)
        if not dialog.exec():
            return False
        return self.setImageNames(
            series, match["names"], f"Use the image names in {zarr_name}"
        )

    def cropScaledImages(self):
        """Crop the series' scaled images around one object into a new zarr.

        `Series > Images > Crop scaled images around an object...`, in the
        Dev build. The dialog checks the inputs the way crop_zarr.py does,
        before anything is written. The crop then reads the sections from
        the working folder, so the field's unsaved edits are written first,
        and runs on a worker thread behind the progress dialog, whose Cancel
        stops it after the section being written. A stopped crop leaves its
        partial output, without a log. A series opened meanwhile (a .jser
        from the Finder) closes this one, which stops the crop the same way.
        """
        series = self.series
        selected = {trace.name for trace in self.field.section.selected_traces}
        offered = selected.pop() if len(selected) == 1 else ""
        settings, confirmed = CropZarrDialog(self, series, offered).exec()
        if not confirmed:
            return
        # the dialog ran its own event loop, where a .jser opened from the
        # Finder closes this series and opens another in its place
        if series is not self.series or series.closed:
            notify(f"{series.name} was closed, so its images were not cropped.")
            return
        self.saveAllData()
        try:
            summary = cropWithProgress(series, settings)
        except (CropStopped, CropError) as stopped:
            notify(str(stopped))
            return
        except SeriesClosedError as closed:
            left = ""
            if os.path.lexists(settings.out_fp):
                left = (f" The partial output {settings.out_fp!r} has no "
                        f"{LOG_NAME}; remove it to use its name again.")
            notify(f"{closed}{left}")
            return
        notify("\n".join(summary))

    def setImageNames(self, series, names : dict, event : str = None) -> bool:
        """Set the image name of every section in the open series.

        The field is saved first, so the traces drawn since the last save
        reach the files the pass reloads. Each section is written to the
        series' working folder; the series file changes when the user saves.

            Params:
                series (Series): the series the names were chosen for
                names (dict): section number: the new image name
                event (str): the log entry, or None to log nothing
            Returns:
                (bool) True if the image names were changed
        """
        # the names are chosen in a dialog, and a .jser opened from the
        # Finder meanwhile closes that series and opens another in its place
        if series is not self.series:
            notify(f"{series.name} was closed, so its image names were not changed.")
            return False
        if refuseWhileHeld(self.field):
            return False

        # the loop reloads every section from disk and field.reload() swaps the
        # disk copies into the field, so unsaved edits on the current and
        # flickered sections must be written first or they are lost
        self.saveAllData()

        # writes_after: the window goes on to mark the series modified, and
        # after a switch that is the series opened in its place
        snum = None
        for snum, section in self.series.enumerateSections(
            message="Modifying section image sources...",
            writes_after=True,
        ):
            section.src = Section.imageName(names[snum])
            section.save()

        if event:
            self.series.addLog(None, snum, event)

        self.field.reload()
        self.field.reloadImage()

        self.field.table_manager.updateSections(list(self.series.sections.keys()))
        self.seriesModified(True)
        return True

    @_seriesTransition
    def srcToZarr(self, create_new=True):
        """Convert the series images to scaled zarr.

        A series transition until the converter is launched: its argv names
        the series images. The converter runs as its own process and is not
        handed the series, so a series opened after this returns is safe.
        """
        if not self.field.section_layer.image_found:
            notify("Images not found.")
            return
        
        if self.field.section_layer.is_zarr_file and create_new:
            notify("Images are already scaled.")
            return
        
        elif not self.field.section_layer.is_zarr_file and not create_new:
            notify(
                "Images are not in zarr format.\n"
                "Please convert to zarr first."
            )
            return

        elif not create_new and self._imagesAreFlatZarr():
            # the converter reads scale_1, which this layout does not have
            notify(
                "This zarr uses the older layout, with its images at the "
                "top level.\nPyReconstruct shows it as it is, but updating "
                "image scales works only on a zarr with scale_N folders."
            )
            return
        
        if create_new:
            from PyReconstruct.modules.backend.func.zarr_naming import (
                default_scaled_zarr_fp, ensure_zarr_suffix,
            )
            zarr_fp = FileDialog.get(
                "save",
                self,
                "Convert Images to scaled zarr",
                file_name=default_scaled_zarr_fp(self.series.src_dir, self.series.name),
                filter="Zarr Directory (*zarr)"
            )
            if not zarr_fp: return
            # is_zarr_file needs the store name to end in "zarr"; enforce it here
            # rather than rely on the save dialog's platform-dependent suffixing.
            zarr_fp = ensure_zarr_suffix(zarr_fp)
            if os.path.lexists(zarr_fp):
                notify(
                    f"The output path already exists:\n{zarr_fp}\n"
                    "Choose a new path for the scaled images."
                )
                return

        zarr_converter = Path(assets_dir) / "scripts/start_process.py"
        launch_prefix = script_launch_prefix()

        cores = zarr_worker_count(  # workers to launch, capped at the sweet spot
            self.series.getOption("cpu_max")
        )
        
        if create_new:

            convert_cmd = launch_prefix + [
                str(zarr_converter.absolute()),
                "convert_zarr",
                str(cores),
                self.series.src_dir,
                zarr_fp
            ]

        else:

            convert_cmd = launch_prefix + [
                str(zarr_converter.absolute()),
                "convert_zarr",
                str(cores),
                self.series.src_dir
            ]

        # pass argv as a list on every platform -- never through a shell, so
        # paths read from the series file stay single literal arguments
        if os.name == 'nt':

            subprocess.Popen(
                convert_cmd, creationflags=subprocess.CREATE_NO_WINDOW
            )

        else:

            subprocess.Popen(convert_cmd, stdout=None, stderr=None)

    def resolveUsernameStartup(self):
        """Resolve the tracking username silently at launch -- never prompts.

        Uses a name saved on this machine if present, otherwise the OS login
        (the default), persisting it. The "Change username..." menu action stays
        for explicit edits. Trace-history attribution still gets a username via
        ``self.series.user``.
        """
        from PyReconstruct.modules.gui.main.first_launch import resolve_username
        resolve_username(settings_for("username"), self.series)
        self.notifyNewEditor()

    def applyUpdateCheckDefaultStartup(self):
        """Apply the launch-time update check's on-by-default, once per machine.

        ``update_check_on_startup`` shipped off, and `Series.getOption` wrote
        that off into the settings of every machine that has ever opened the
        app, as a side effect of reading it. Turning the default on therefore
        reaches nobody who already has the app until the inherited value is
        corrected, which is what this does -- once, recording that it has, so
        a user who turns the check off afterwards keeps it off.

        Called from ``__init__`` rather than from ``openSeries``: this is a
        machine-wide setting, so it belongs to launching the app and not to
        opening a series. It runs synchronously, before the timer that
        dispatches ``checkForUpdatesStartup`` is even scheduled, so the first
        read of the option in the running app already sees the corrected value.
        """
        from PyReconstruct.modules.backend.settings_migrations import (
            apply_update_check_on_startup_default,
        )
        apply_update_check_on_startup_default()

    def clearRoiBKeyStartup(self):
        """Take B off ROI mode for a machine that ran an older Dev build.

        Those builds stored B on Toggle ROI mode or on the ROI mode tool, and
        ROI mode now has no default key. See
        `settings_migrations.clear_roi_b_key`. With ROI mode hidden neither
        action is built, so nothing is cleared and no key is written.
        """
        if not roi_mode_enabled():
            return
        from PyReconstruct.modules.backend.settings_migrations import (
            clear_roi_b_key,
        )
        clear_roi_b_key()

    def showWhatsNewStartup(self):
        """Show the 'What's new' dialog once per version (fresh install/upgrade).

        Dismissible and modeless -- never blocks startup. Any failure is still
        swallowed so this first-launch convenience can't disrupt the app, but it
        is written to the log first, along with the outcome when nothing failed.

        Both halves earned their place. A beta-7 launch that did not put the
        dialog in front of the user left no traceback, no dialog and no way to
        tell whether the gate had declined, the dialog had raised, or the hook
        had never run: the only evidence was the stored version having moved,
        recovered from the preferences file days later. Logging the exception
        alone would have said nothing here, because nothing raised, so the
        taken branch is logged too. One line per launch, in the log the Help
        menu already opens.
        """
        from PyReconstruct.modules.backend.func.logging_setup import (
            log_note, log_exception,
        )
        try:
            from PyReconstruct.modules.gui.dialog.whats_new import maybe_show_whats_new
            shown = maybe_show_whats_new(self)
            log_note(
                "What's new (startup): dialog shown" if shown
                else "What's new (startup): not due for this version"
            )
        except Exception:
            log_exception("What's new (startup) failed; continuing without it")

    def showWhatsNew(self):
        """Reopen the 'What's new' dialog on demand (Help -> What's new).

        Ungated: shows the recent release history whether or not the startup
        popup already ran for this version, and leaves the once-per-version
        record untouched. Any failure is swallowed, mirroring the startup
        handler, so a menu click can't propagate an error into the event loop --
        and logged, for the same reason: a menu item that quietly does nothing
        is indistinguishable from one that was never clicked.
        """
        from PyReconstruct.modules.backend.func.logging_setup import log_exception
        try:
            from PyReconstruct.modules.gui.dialog.whats_new import show_whats_new
            show_whats_new(self)
        except Exception:
            log_exception("What's new (Help menu) failed")

    def syncWhatsNewPopupToggle(self):
        """Reflect the stored What's-new popup preference on the Help toggle.

        Runs at menubar build and on every Help open (see createMenuBar): the
        preference can change outside the menu, through the dialog's "Show
        this changelog window after each update?" checkbox, and a checkable that
        contradicts the stored state would invert itself on the next click.

        Checked means the popup is ON, matching the row's wording and the
        dialog's checkbox: the tick is the inverse of the stored suppression
        flag, so this row and that box always show the same tick.
        """
        from PyReconstruct.modules.gui.main.first_launch import (
            WHATSNEW_SUPPRESS_KEY, WHATSNEW_SUPPRESS_DEFAULT, whats_new_suppressed,
        )
        settings = settings_for(WHATSNEW_SUPPRESS_KEY)
        self.togglewhatsnew_act.setChecked(
            not whats_new_suppressed(
                settings.value(WHATSNEW_SUPPRESS_KEY, WHATSNEW_SUPPRESS_DEFAULT)
            )
        )

    def syncUpdateCheckToggle(self):
        """Reflect the open series' update_check_on_startup option on Help.

        Runs on every Help open: the option lives on the series, so switching
        series can change it behind the menu's back.
        """
        if getattr(self, "series", None) is None:
            return
        self.toggleupdatecheck_act.setChecked(
            bool(self.series.getOption("update_check_on_startup"))
        )

    def toggleUpdateCheckOnStartup(self):
        """Persist the Help-menu toggle: checked means the launch check runs."""
        if getattr(self, "series", None) is None:
            return
        checked = self.toggleupdatecheck_act.isChecked()
        with user_action():
            self.series.setOption("update_check_on_startup", checked)
        if not checked:
            # the notice comes from the automatic check, so it goes with it
            self.clearUpdateNotice()

    def openMenuSearch(self):
        """Open the Help menu with its embedded search field focused (Ctrl+K).

        The keyboard split: the field itself is a QWidgetAction and cannot
        carry the configurable-shortcut machinery (newAction's series-form
        lookup builds plain QActions from the pure-data menu definitions), so
        the remappable key stays on searchmenus_act, which delegates here.
        That action has no menu row since the consolidation (2026-08-27); it
        rides the window as a pure shortcut carrier, and the field shows the
        chord itself.
        """
        help_action = self.helpmenu.menuAction()
        corner = self.menubar.actionGeometry(help_action).bottomLeft()
        self.helpmenu.popup(self.menubar.mapToGlobal(corner))
        self.menusearchfield_act.focusField()

    def toggleWhatsNewPopup(self):
        """Persist the Help-menu toggle: CHECKED means the popup is on.

        The row reads "Show What's new after each update", the same sense as
        the dialog's "Show this changelog window after each update?" box, so
        a tick is the enabled state and the stored suppression flag is its
        inverse.

        Writes only that preference. The once-per-version record is
        deliberately untouched, so switching the popup back on hands back the
        ordinary rules: a version bump missed while it was off shows on the
        next launch, and a version already seen stays seen.
        """
        from PyReconstruct.modules.gui.main.first_launch import WHATSNEW_SUPPRESS_KEY
        settings = settings_for(WHATSNEW_SUPPRESS_KEY)
        with user_action():
            settings.setValue(
                WHATSNEW_SUPPRESS_KEY, not self.togglewhatsnew_act.isChecked()
            )
        from PyReconstruct.modules.gui.dialog.whats_new import sync_show_boxes
        sync_show_boxes(self)

    def changeUsername(self, new_name : str = None):
        """Edit the login name used to track history.

            Params:
                new_name (str): the new username
        """
        if new_name is None:
            new_name, confirmed = QInputDialog.getText(
                self,
                "Username",
                "Enter your username:",
                text=settings_for("username").value("username", self.series.user),
            )
            if not confirmed or not new_name:
                return
        
        with user_action():
            settings_for("username").setValue("username", new_name)
        self.series.user = new_name

        self.notifyNewEditor()
    
    def setFillOpacity(self, opacity : float = None):
        """Set the opacity of the trace highlight.
        
            Params:
                opacity (float): the new fill opacity
        """
        if opacity is None:
            opacity, confirmed = QInputDialog.getText(
                self,
                "Fill Opacity",
                "Enter fill opacity (0-1):",
                text=str(round(self.series.getOption("fill_opacity"), 3))
            )
            if not confirmed:
                return
        
        try:
            opacity = float(opacity)
        except ValueError:
            return
        
        if not (0 <= opacity <= 1):
            return
        
        with user_action():
            self.series.setOption("fill_opacity", opacity)
        self.field.generateView(generate_image=False)

    def recolorAllObjectsFromPalette(self):
        """Recolor every unlocked object with the current palette and seed.

        The series-wide sibling of the object menus' selection-scoped "Reapply
        palette colors..." row, added 2026-08-12 so a whole imported series can
        be recolored without selecting everything first. Both run through
        Series.reapplyAutosegColors, so the whole pass is one undoable
        operation.

        The selection-scoped copy routes through the object_function wrapper,
        which ABORTS when any selected object is locked. Applied series-wide
        that rule would make the action useless the moment one object is
        locked, so locked objects are SKIPPED here instead, and the confirm
        dialog states the split. The wrapper's other work is mirrored by hand:
        save the field data first, pass the field's series_states so one undo
        restores every prior color, then update the object lists and reload the
        field. The two wrapper behaviors NOT mirrored are selection resolution
        (this pass names its own objects) and the object list scroll-position
        restore (updateObjects edits rows in place here; nothing scrolls).
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()

        all_names = sorted(self.series.data["objects"].keys())
        unlocked = [
            n for n in all_names if not self.series.getAttr(n, "locked")
        ]
        n_locked = len(all_names) - len(unlocked)

        if not all_names:
            notify("This series has no objects to recolor.")
            return
        if not unlocked:
            notify(
                "Every object in this series is locked.\n"
                "Please unlock objects before recoloring."
            )
            return

        n = len(unlocked)
        s = "s" if n != 1 else ""
        message = f"Recolor {n} object{s} using the current palette and seed?"
        if n_locked:
            ls = "s" if n_locked != 1 else ""
            message += f"\n\n{n_locked} locked object{ls} will be skipped."
        message += "\n\nThis replaces existing colors. You can undo it."
        if not notifyConfirm(message, yn=True):
            return

        self.series.reapplyAutosegColors(
            unlocked,
            series_states=self.field.series_states,
        )

        self.field.table_manager.updateObjects(unlocked)
        self.field.reload()
        self.seriesModified(True)

    def _captureListLayout(self):
        """Remember the open lists for the current series (list_layout).

        Runs when a series is about to close: a series switch and the app
        close. Skipped for the welcome series and before the field exists.
        """
        field = getattr(self, "field", None)
        if (
            not self.series or self.series.isWelcomeSeries()
            or field is None or not hasattr(field, "table_manager")
        ):
            return
        self.series.setOption(
            "list_layout", field.table_manager.captureLayout()
        )

    def _restoreListLayout(self):
        """Reopen the lists the current series had open last time."""
        if not self.series or self.series.isWelcomeSeries():
            return
        layout = self.series.getOption("list_layout")
        if layout:
            self.field.table_manager.restoreLayout(layout, self.field.section)

    @contextmanager
    def seriesTransition(self):
        """Mark an open, new series, import, Save As or quit as running.

        Each of these asks the user something (a save prompt, a file dialog,
        a series name) between closing one series and settling on the next,
        and every dialog runs the event loop. A .jser opened from the Finder
        arrives there (run.FileOpenWatcher), and opening it changed which
        series the window held under the running one, and the running open or
        quit then closed the series the Finder opened, deleting its unsaved
        work. The watcher checks seriesTransitionRunning and refuses such an
        open with a notice, so the running transition finishes on the series
        it started with. An import into the open series (alignments,
        transforms, traces, a palette, labels), a change of its image folder
        and a conversion of its images are marked as well: each uses
        self.series after a dialog or a progress bar, and a series opened in
        between received the write or had its images converted. The open is not queued: a queued open would run
        before the caller's own remaining steps. A transition inside another
        (an import opens the new series, an open of a series never saved asks
        for Save As) leaves the outer one marked when it ends.
        """
        if self._series_transition:
            yield
            return
        # a section stepped to is not drawn during the transition (a close
        # must reach its save prompt even when that drawing would fail), but
        # once it ends, if the series is still open
        self._dropPendingDraw()
        self._series_transition = True
        try:
            yield
        finally:
            self._series_transition = False
            field = getattr(self, "field", None)
            series = getattr(self, "series", None)
            if (field is not None and getattr(field, "view_stale", False) and series is not None
                    and not getattr(series, "closed", False)):
                self._scheduleDraw()

    def seriesTransitionRunning(self) -> bool:
        """True while an open, new series, import, Save As or quit runs."""
        return self._series_transition

    def refuseOpen(self, jser_fp : str = None):
        """Tell the user a series was not opened because something was running.

            Params:
                jser_fp (str): the file that was to open, if it has one
        """
        text = "Open skipped: PyReconstruct is busy with a dialog or a task."
        if jser_fp:
            text += "\n\nOpen this file again once that is done:\n" + jser_fp
        notify(text)

    def openSeries(self, series_obj=None, jser_fp=None, query_prev=True):
        """Open an existing series and create the field.

        Refused with a notice while another series transition runs. An open
        delivered from the event loop of a running open (its progress window
        or a dialog) replaced the series that open was settling on, and a
        cancel of the running open then left the nested series' working
        folder behind. A transition that opens a series itself calls
        _openSeries.

            Params:
                series_obj (Series): the series object (optional)
                query_prev (bool): True if query user about saving data
        """
        if self._series_transition:
            if series_obj is not None:
                # a handed series stays as it is: its owner (another window,
                # or the caller) holds its working folder and closes it
                jser_fp = jser_fp or series_obj.jser_fp
            self.refuseOpen(jser_fp)
            return
        with self.seriesTransition():
            self._openSeries(series_obj, jser_fp, query_prev)

    def _openSeries(self, series_obj=None, jser_fp=None, query_prev=True):
        """openSeries, inside a series transition that is already running."""

        # The picker comes before the save prompt. Asked after it, a picker
        # Cancel found the outgoing series already closed, and its unsaved
        # edits were gone even when the user only backed out.
        if not series_obj and not jser_fp:
            jser_fp = FileDialog.get("file", self, "Open Series", filter="*.jser")
            if not jser_fp:
                return

        if self.series:  # series open and save yes

            # the outgoing series remembers its list layout before anything
            # closes; the incoming series replays its own at the end
            self._captureListLayout()

            first_open = False

            # where the outgoing series lives on disk, read before it is
            # closed: an abandoned open needs it to put the window back
            prev_jser_fp = self.series.jser_fp

            if query_prev:

                response = self.saveToJser(notify=True, close=True)

                if response == "cancel":
                    return
            else:

                self.series.close()

        else:

            first_open = True
            prev_jser_fp = None

        if not series_obj:  # if series is not provided
            # the closed series is freed before the new one loads, so the two
            # are never in memory at once (fork #1105); an open that fails or
            # is canceled from here on leaves the welcome series in the window
            released = not first_open and self._releaseClosedSeries()
            try:
                new_series = self._acquireSeries(jser_fp)
            except Exception:
                # The same holds for an open that fails (a working file held
                # open): the closed series must not stay in the window, where
                # its edits would go to a folder no open offers back.
                if not first_open and not released and self.series.closed:
                    self._restoreAfterAbortedOpen(prev_jser_fp)
                raise
            if new_series is _OPEN_ABORTED:
                if not first_open and not released:
                    self._restoreAfterAbortedOpen(prev_jser_fp)
                return
        # else series already provided
        else:
            new_series = series_obj

        # clear the series
        if self.series and not self.series.isWelcomeSeries():
            # Reopening the series that is already open (File > Open series,
            # or the macOS file-open event, on the same .jser) unpacks the
            # new copy into the very hidden dir the old one used, which the
            # save prompt above has already closed. Closing the old object again would delete the
            # files the new one was just given (fork #527).
            if _sameDir(self.series.hidden_dir, new_series.hidden_dir):
                self.series.leave_open = True
            self.series.close()

        # the 3D scene keeps the outgoing series' objects, and reads the host
        # tree it had last, not the one kept when they were added
        if self.series and self.viewer and not self.viewer.is_closed:
            self.viewer.seriesClosing(self.series)

        # the side view shows the outgoing series
        if self.side_view is not None:
            self.side_view.seriesClosed()

        # set new series
        self.series = new_series

        # set the title of the main window
        self.seriesModified(self.series.modified)

        self._rememberSeriesFolder()
        self._buildFieldAndPalette()
        self._ensureImagesAvailable()
        self._ensureSeriesCode()
        self._foldSeriesSettings()
        # The field was built before a missing code could be inferred.
        self._refreshColumns()

        # notify new users of any warnings
        if not first_open:
            self.notifyNewEditor()
            self.notifyUnreadableHistory()

        # create the menus
        self.createMenuBar()
        self.createContextMenus()
        if not self.actions_initialized:
            self.createShortcuts()
        self.actions_initialized = True

        # add the series to recently opened
        self.addToRecentSeries()

        # reopen the lists this series had open last time, where they were
        self._restoreListLayout()

        # the collector skips the series' long-lived objects until it closes
        if not self.series.isWelcomeSeries():
            collector.settleAfterOpen(self.series)

    # ------------------------------------------------------------------
    # openSeries steps.
    #
    # These are the concerns openSeries used to interleave in one 200-line
    # body: getting a Series (crash recovery, the concurrent-open lock, the
    # .jser read) and then dressing the window around it (field, palette,
    # images, series code). Split out so each can be read and changed on its
    # own; the sequence and every branch inside them is unchanged.
    #
    # The three that can abort the open return _OPEN_ABORTED where the old
    # body said `return`. `sys.exit()` stays exactly where it was: it aborts
    # the very first open, which happens inside __init__ before the event
    # loop, and SystemExit propagates through these helpers untouched.
    # ------------------------------------------------------------------

    def _acquireSeries(self, jser_fp):
        """Get the Series to open, from crash recovery or from the .jser.

            Params:
                jser_fp (str): the .jser filepath
            Returns:
                (Series): the series to open, or _OPEN_ABORTED if the open
                    should be abandoned (the caller must return)
        """
        new_series = self._recoverUnsavedSeries(jser_fp)
        if new_series is _OPEN_ABORTED:
            return _OPEN_ABORTED

        # open the JSER file if no unsaved series was opened
        if not new_series:
            try:
                new_series = Series.openJser(jser_fp)
            except SeriesOpenError as e:
                notify(str(e))
                if self.series is None:
                    # aborting the very first open (no series, still inside
                    # __init__, before the event loop) -- sys.exit is a real
                    # function even in frozen builds, unlike site's exit()
                    sys.exit()
                else:
                    return _OPEN_ABORTED
            # user pressed cancel
            if new_series is None:
                if self.series is None:
                    # aborting the very first open (see sys.exit note above)
                    sys.exit()
                else:
                    return _OPEN_ABORTED

        return new_series

    def _releaseClosedSeries(self):
        """Put the welcome series in the window in place of the closed one.

        The closed series is still held by the window (the field, the
        palette, the menus and the 3D scene) until the next series takes its
        place. Loaded while it was held, a second open of a large series
        needed memory for both: about 890 MB on DW14, twice one series.
        Opening the welcome series drops every reference the window holds,
        and the collection frees the series' cycles before the load starts.

            Returns:
                (bool): True if a series was released; False if the window
                    held the welcome series, which costs nothing to keep
        """
        if self.series.isWelcomeSeries():
            return False
        w_ser, w_secs, w_src = get_welcome_setup()
        welcome_series = Series(w_ser, w_secs)
        welcome_series.src_dir = w_src
        self._openSeries(series_obj=welcome_series, query_prev=False)
        # the menus were just built; set them as a fresh welcome window has
        # them (Save and Backup off), which they stay if the load fails
        self.checkActions()
        gc.collect()
        return True

    def _restoreAfterAbortedOpen(self, prev_jser_fp):
        """Put a working series back after an open was abandoned.

        By the time an open aborts, the series that was in the window has
        already been closed and its hidden dir deleted, so the window cannot
        keep it: the object is still there but its files are not, and the
        first save after that raises. Reopening the .jser is the honest
        undo, because closing is exactly what the save prompt above just
        committed to disk (or, on "no", what the user chose to discard).

        A series that was never saved has no .jser to come back to, so the
        window lands on the welcome series, the app's own empty state.

        The reopen is handed a Series object rather than a filepath: that
        path cannot abort in turn, so a corrupt or vanished .jser cannot
        bounce back into here.

            Params:
                prev_jser_fp (str): the outgoing series' .jser, "" if it was
                    never saved
        """
        recovered = None
        if prev_jser_fp and os.path.isfile(prev_jser_fp):
            try:
                recovered = Series.openJser(prev_jser_fp)
            except (SeriesOpenError, OSError):
                recovered = None

        if recovered is None:
            w_ser, w_secs, w_src = get_welcome_setup()
            recovered = Series(w_ser, w_secs)
            recovered.src_dir = w_src

        # The outgoing series names the same hidden dir as the copy just
        # reopened into it, so the close() inside openSeries would delete the
        # files that copy needs. It has been closed once already; there is
        # nothing left of it to clean up.
        self.series.leave_open = True

        # query_prev=False: there is nothing left to save, and asking would
        # run saveAllData against the dir that was just deleted
        self._openSeries(series_obj=recovered, query_prev=False)

    def _recoverUnsavedSeries(self, jser_fp):
        """Offer the unsaved work in the hidden series dir, if there is any.

        The hidden dir is left behind by a crash (or a still-running second
        window). Either the user takes it, or it is cleared so the .jser can
        be opened normally.

            Params:
                jser_fp (str): the .jser filepath being opened
            Returns:
                (Series): the recovered series; None if there was nothing to
                    recover or the user declined it; _OPEN_ABORTED if the
                    series is open in another window
        """
        # check for a hidden series folder
        sdir = os.path.dirname(jser_fp)
        sname = os.path.basename(jser_fp)
        sname = sname[:sname.rfind(".")]
        hidden_series_dir = os.path.join(sdir, f".{sname}")

        if not os.path.isdir(hidden_series_dir):
            return None

        scan = self._scanHiddenSeriesDir(hidden_series_dir, f"{sname}.ser")
        if scan is _OPEN_ABORTED:
            return _OPEN_ABORTED
        new_series_fp, sections = scan
        if new_series_fp is None:
            # only other series files: which series the folder holds cannot
            # be told, so it is neither filled, opened nor cleared
            return self._keepUnread(
                hidden_series_dir, section_map.MAP_UNREADABLE.format(ser=f"{sname}.ser")
            )
        if new_series_fp:
            # the series file is listed, so one that cannot be read or checked
            # is kept as it is, before any question; a map that cannot be used
            # is neither opened nor cleared
            try:
                section_map.sectionFiles(new_series_fp)
            except section_map.MapUnread as e:
                if e.refused:
                    return self._openLastSaved(hidden_series_dir, e.problem)
                return self._keepUnread(hidden_series_dir, e.problem)
        # a stub left in it is filled first; one that cannot be sets it aside
        try:
            filled = not new_series_fp or lazy_sections.presentFolder(
                hidden_series_dir, jser_fp, ser_fp=new_series_fp
            )
        except section_map.MapUnread as e:
            # the fill's own read of the map failed: nothing is filled or moved
            return self._keepUnread(hidden_series_dir, e.problem)
        if not filled:
            return None

        # if a series file has been found
        if new_series_fp:
            # ask the user if they want to open a previously unsaved series
            open_unsaved = unsavedNotify()
            if open_unsaved:
                new_series = Series(new_series_fp, sections)
                new_series.modified = True
                new_series.jser_fp = jser_fp
                # with the store switch on, the series takes its local store
                if store_open.enabled():
                    store_recovery.resumed(new_series)
                else:
                    # Series.openJser does not run: its look for the local store
                    local_stores.noteWorkAtOpen(jser_fp)
                return new_series
            # remove the folder if not needed
            self._clearHiddenSeriesDir(hidden_series_dir)
        else:
            # remove the folder if no series file detected
            self._clearHiddenSeriesDir(hidden_series_dir)

        return None

    def _keepUnread(self, hidden_series_dir, problem):
        """Say why a working folder's unsaved version cannot be opened, and open
        nothing; the folder is not filled, moved or cleared.

            Returns:
                _OPEN_ABORTED
        """
        notify(str(SectionMapError(problem, hidden_series_dir)))
        if not self.series:
            sys.exit()  # aborting the very first open (see sys.exit note above)
        return _OPEN_ABORTED

    def _openLastSaved(self, hidden_series_dir, problem):
        """Offer the last save of a series whose working folder's section map
        cannot be used, in place of the unsaved-version question.

        Opening the last save moves the folder aside, whole, and the open goes
        on from the .jser. PyReconstruct never removes the folder.

            Returns:
                None to open the .jser; _OPEN_ABORTED to open nothing
        """
        try:
            aside = section_map.asideName(hidden_series_dir)
            text = (
                f"{section_map.MAP_UNUSABLE}\n\n{problem}\n\n"
                + section_map.MAP_OPEN_LAST_SAVED.format(aside=aside)
            )
            if sectionMapNotify(self, text):
                os.rename(hidden_series_dir, aside)
                return None
        except OSError as e:
            # the system's own words say why it could not move; the folder stays
            notify(
                f"{section_map.MAP_NOT_MOVED}\n\n{section_map.MAP_NOT_MOVED_KEEP}"
                f"\n\n{e}\n\n{hidden_series_dir}"
            )
        if not self.series:
            sys.exit()  # aborting the very first open (see sys.exit note above)
        return _OPEN_ABORTED

    def _scanHiddenSeriesDir(self, hidden_series_dir, ser_name=None):
        """Find the series and section files in a hidden series dir.

        Also enforces the concurrent-open lock: the open window rewrites a
        timer file named for the current epoch second every
        `_SERIES_LOCK_HEARTBEAT` seconds (FieldWidget.markTime), so a timer
        file younger than that means another window has the series.

            Params:
                hidden_series_dir (str): the hidden dir to scan
                ser_name (str): the series' own file, "<name>.ser", as
                    Series.openJser resumes by it; another .ser there is
                    never taken for it, since its map would say which files
                    are sections. None: the last .ser listed
            Returns:
                (tuple): the .ser filepath ("" if none; with ser_name, that
                    path as asked for, never another name listed for it, or
                    None if it is not there and another .ser is) and the {number:
                    filename} section map; _OPEN_ABORTED if the series is
                    already open in another window
        """
        holder = self._seriesHolder(hidden_series_dir)
        if holder:
            QMessageBox.information(
                self,
                "Series In Use",
                f"This series is already open in {holder}.\n"
                "Close it there before opening it here; two "
                "apps writing the same series can corrupt it.",
                QMessageBox.Ok
            )
            if not self.series:
                # aborting the very first open (see sys.exit note above)
                sys.exit()
            else:
                return _OPEN_ABORTED

        new_series_fp = ""
        others = False
        sections = {}
        for f in os.listdir(hidden_series_dir):
            if os.path.isdir(os.path.join(hidden_series_dir, f)):
                continue
            if "." not in f:
                continue  # timer file, handled above
            else:
                ext = f[f.rfind(".")+1:]
                if ext.isnumeric():
                    sections[int(ext)] = f
                elif ext == "ser":
                    fp = os.path.join(hidden_series_dir, f)
                    if ser_name is None:
                        new_series_fp = fp
                    elif self._isSeriesFile(fp, ser_name):
                        # the path asked for: a Save replaces that entry alone
                        # where case is told apart, and the next resume reads it
                        new_series_fp = os.path.join(hidden_series_dir, ser_name)
                    else:
                        others = True

        if ser_name is not None and not new_series_fp and others:
            return None, sections
        return new_series_fp, sections

    @staticmethod
    def _isSeriesFile(fp, ser_name):
        """True when the listed fp stands for `ser_name` in its folder: that
        name, or one differing only in case where `ser_name` is there too, as
        a file system that ignores case finds it. A link by another name is
        never the series file: the caller uses `ser_name` itself."""
        name = os.path.basename(fp)
        if name == ser_name:
            return True
        if name.casefold() != ser_name.casefold():
            return False
        return os.path.lexists(os.path.join(os.path.dirname(fp), ser_name))

    @staticmethod
    def _seriesHolder(hidden_series_dir):
        """Who has this hidden series dir open right now, if anyone.

        The open window rewrites a timer file named for the current epoch
        second every `_SERIES_LOCK_HEARTBEAT` seconds (FieldWidget.markTime),
        so a timer file younger than that means another window has the series.

            Params:
                hidden_series_dir (str): the hidden dir to check
            Returns:
                (str): the holder, for a message; None if nobody has it open
        """
        for f in os.listdir(hidden_series_dir):
            if "." in f or not f.isdigit():
                continue  # not a timer file (e.g. stray editor/OS file)
            if os.path.isdir(os.path.join(hidden_series_dir, f)):
                continue
            if round(time.time()) - int(f) <= _SERIES_LOCK_HEARTBEAT:
                # the identity file beside the heartbeat says who and which
                # app flavor; with two builds installed, "another window"
                # stopped being an answer
                from PyReconstruct.modules.datatypes.series_owner import (
                    describe_owner, read_owner,
                )
                return describe_owner(read_owner(hidden_series_dir))
        return None

    def _saveAsTargetFree(self, new_jser_fp):
        """Check that Save As may clear the working folder at the destination.

        Series.move deletes the destination's hidden dir. That folder can
        belong to a series open in another window, or hold a crashed
        session's unsaved work, so it is only cleared when neither is true
        or the user says so.

            Params:
                new_jser_fp (str): the .jser the user chose
            Returns:
                (bool): True if the save can go ahead
        """
        sname = os.path.basename(new_jser_fp)
        sname = sname[:sname.rfind(".")]

        # the 3D scene tells series apart by path string; saving over another
        # series in it would put both under one path, with one host tree
        # and one undo history. A scene path that is a link to this series'
        # own .jser is still another series to the scene, so only the exact
        # path counts as this one.
        own_fp = self.series.jser_fp
        if self.viewer and not self.viewer.is_closed and new_jser_fp != own_fp:
            for fp in self.viewer.seriesPaths():
                if fp == own_fp or not _samePath(fp, new_jser_fp):
                    continue
                QMessageBox.information(
                    self,
                    "Series In Use",
                    f"{sname}.jser has objects in the 3D scene or its undo history.\n"
                    "Saving over it would mix them with this series. "
                    "Close the 3D scene first, or save under another name.",
                    QMessageBox.Ok
                )
                return False

        dest_dir = os.path.join(os.path.dirname(new_jser_fp), f".{sname}")
        if not os.path.isdir(dest_dir):
            return True
        if os.path.samefile(dest_dir, self.series.getwdir()):
            return True  # saving over itself

        holder = self._seriesHolder(dest_dir)
        if holder:
            QMessageBox.information(
                self,
                "Series In Use",
                f"{sname}.jser is open in {holder}.\n"
                "Saving over it would delete the copy that is open there. "
                "Close it there first, or save under another name.",
                QMessageBox.Ok
            )
            return False

        if any(f.endswith(".ser") for f in os.listdir(dest_dir)):
            return notifyConfirm(
                f"{sname}.jser has unsaved work from a session that did not "
                "close.\nSaving over it will delete that work. Save anyway?",
                yn=True,
                title="Unsaved Series",
            )

        return True

    @staticmethod
    def _clearHiddenSeriesDir(hidden_series_dir):
        """Delete a hidden series dir and the files directly inside it.

            Params:
                hidden_series_dir (str): the hidden dir to remove
        """
        removeSeriesFiles(hidden_series_dir)
        for f in os.listdir(hidden_series_dir):
            os.remove(os.path.join(hidden_series_dir, f))
        os.rmdir(hidden_series_dir)

    def _rememberSeriesFolder(self):
        """Point the file explorer at the folder the series was opened from."""
        # set explorer filepath
        if not self.series.isWelcomeSeries() and self.series.jser_fp:
            settings = settings_for("last_folder")
            with user_action():
                settings.setValue("last_folder", os.path.dirname(self.series.jser_fp))

    def _buildFieldAndPalette(self):
        """Create (or reset) the field widget and the mouse palette."""
        # create field
        if self.field is not None:  # close previous field widget
            self._closeCleanupLists()
            self.field.createField(self.series)
        else:
            self.field = FieldWidget(self.series, self)
            self.setCentralWidget(self.field)

        # the saved view may show no part of the image
        self.offerHomeIfViewOffImage()

        # create mouse palette
        if self.mouse_palette: # close previous mouse dock
            self.mouse_palette.reset()
        else:
            self.mouse_palette = MousePalette(self)
            self.createPaletteShortcuts()
        self.changeTracingTrace(
            self.mouse_palette.selectedTrace()
        ) # set the current trace

    def offerHomeIfViewOffImage(self):
        """Offer to set the view to the image when the view shows nothing.

        Asked after the image loads: when a series opens with its image
        found, and when its images are located. The saved view is the
        user's, so it moves only when they pick "Set view to image";
        declining or dismissing the prompt leaves the position and zoom as
        saved. A view that overlaps the image at all asks nothing, and
        neither does a view over any shown trace of the current section,
        with or without image: the 3D scene's double-click parks the view
        on a trace, which can lie outside the image.

            Returns:
                (bool): True if the view was moved
        """
        if not self.field.viewShowsNothing():
            return False
        if not viewOffImageNotify(self):
            return False
        self.field.home()
        return True

    def _closeCleanupLists(self):
        """Close every open clean-up review list before the series changes.

        Pixel dust, Duplicates, the self-crossing lists and the smoothing
        list are modeless and parented to this window. Their rows name
        traces in the series being left, but their Delete and Combine
        buttons call the field, which is reused for the new series: a list
        left open deleted or combined the matching trace in the series
        opened next. Found through the children rather than the attributes
        that hold them, so a list from an earlier run of the same clean-up
        closes too. A Delete or Combine already waiting on its confirmation
        stops itself (MalformedContoursDialog._forOpenSeries), and a pixel-dust
        or Duplicates scan that a new series opened under opens no list.
        Each list keeps the series it names, so the attributes that held
        the last ones are cleared too: a closed list kept there kept the
        old series alive after the new one opened.
        """
        for dialog in self.findChildren(MalformedContoursDialog):
            dialog.close()
        self.duplicate_traces_dialog = None
        self.pixel_dust_dialog = None
        self.repaired_crossings_dialog = None
        self.skipped_crossings_dialog = None
        self.field.malformed_contours_dialog = None

    def _ensureImagesAvailable(self):
        """Locate the section images, and offer to scale unscaled zarrs."""
        # ensure that images are found
        if not self.field.section_layer.image_found:
            # images usually sit beside the jser; try there before asking
            if not self.findImagesBesideJser() and user_is_present():
                self.changeSrcDir(notify=True)
        # prompt user to scale zarr images if not scaled
        elif (self.field.section_layer.image_found and
            self.field.section_layer.is_zarr_file and
            not self.field.section_layer.is_scaled and
            not self._imagesAreFlatZarr() and
            user_is_present()):
            reply = QMessageBox.question(
                self,
                "Zarr Scaling",
                "Zarr not scaled.\nWould you like to scale now?",
                QMessageBox.Yes,
                QMessageBox.No
            )
            if reply == QMessageBox.Yes:
                self.srcToZarr(create_new=False)

    def _foldSeriesSettings(self):
        """Fold this series' old Dev per-series settings into the shared store.

        The Dev flavor used to keep ``PyReconstruct Dev-<code>`` for
        ``autobackup``, ``backup_dir`` and ``list_layout``; both apps now read
        ``PyReconstruct-<code>``. Runs after the code is settled and before the
        first per-series read (``_restoreListLayout``), so what the Dev app
        stored is what it sees. A no-op in the stable app and once folded.
        Never raises: a settings carry-over must not stop a series opening.
        """
        try:
            if not self.series.isWelcomeSeries():
                fold_series_settings_once(self.series.code)
        except Exception:
            pass

    def _ensureSeriesCode(self):
        """Derive the series code from the name, or ask the user for one.

        A code the name supplies is not an edit: it is written to the series
        file and nothing is marked modified, so a section change with no
        edits saves no section. The .jser takes it when the series closes,
        without asking (saveToJser), so the next open does not ask for it
        again. A code the user typed over it is an edit, so the series is
        marked modified and the code is saved with it. With no code and
        nobody to ask, nothing changes.
        """
        if self.series.isWelcomeSeries() or self.series.code:
            return
        detected = re.search(
            self.series.getOption("series_code_pattern"),
            self.series.name
        )
        detected_code = detected.group() if detected else ""
        if detected_code:
            self.series.code = detected_code
        # the dialog is not cancelable and loops until a code is entered, so
        # it can only be raised when someone is there to answer it
        if user_is_present():
            self.setSeriesCode(cancelable=False)
        if not self.series.code:
            return
        if self.series.code == detected_code:
            self.series.save()
            self.series.unsaved_series_data = True
        else:
            self.seriesModified()

    @_seriesTransition
    def newSeries(
        self,
        image_locations : list = None,
        series_name : str = None,
        mag : float = None,
        thickness : float = None,
        from_zarr : bool = False
    ):
        """Create a new series from a set of images.
        
            Params:
                image_locations (list): the filepaths for the section images.
        """

        ## Save existing backend series
        # Cancel at the save prompt means abort, the same as it does when
        # opening a series. Ignoring it carried on through the whole wizard
        # and ended at openSeries(query_prev=False), which closed the series
        # unconditionally and deleted the very edits the user pressed Cancel
        # to protect (found 2026-08-27).
        if self.saveToJser(notify=True, close=False) == "cancel":
            return
        # openSeries closes this series without asking, so a Save the local
        # store holds goes to the .jser now, with its backup
        if not self._writeStoreSave():
            return

        ## Query user for images
        if not image_locations:
            if from_zarr:
                valid_zarr = False
                while not valid_zarr:
                    zarr_fp = FileDialog.get(
                        "dir",
                        self,
                        "Select Zarr"
                    )
                    if not zarr_fp: return
                    
                    # get the image names in the zarr
                    if "scale_1" in os.listdir(zarr_fp):
                        valid_zarr = True
                        image_locations = []
                        for f in os.listdir(os.path.join(zarr_fp, "scale_1")):
                            if not f.startswith("."):
                                image_locations.append(os.path.join(zarr_fp, "scale_1", f))
                    else:
                        notify("Please select a valid zarr file.")                
            else:
                image_locations = FileDialog.get(
                    "files",
                    self,
                    "Select Images",
                    filter="*.jpg *.jpeg *.png *.tif *.tiff *.bmp"
                )
                if len(image_locations) == 0: return
        
        ## Query user for series name
        if series_name is None:
            series_name, confirmed = QInputDialog.getText(
                self, "New Series", "Enter series name:")
            if not confirmed:
                return
            
        ## Query user for calibration (microns per px)
        if mag is None:
            mag, confirmed = QInputDialog.getDouble(
                self, "New Series", "Enter image calibration (μm/px):",
                NEW_SERIES_MAG, minValue=0.000001, decimals=6)
            if not confirmed:
                return
            
        ## Query user for section thickness (microns)
        if thickness is None:
            thickness, confirmed = QInputDialog.getDouble(
                self, "New Series", "Enter section thickness (μm):",
                0.05, minValue=0.000001, decimals=6)
            if not confirmed:
                return

        ## Create new series
        series = Series.new(
            sorted(image_locations),
            series_name,
            mag,
            thickness
        )
    
        ## Open series
        ## No need to query user about saving prev (already done above)
        self._openSeries(series, query_prev=False)

        ## Set view to entire image
        self.field.home()

        ## Show the calibration the series has, so it can be checked
        self.notifyNewSeriesCalibration()

        ## Prompt user to save series
        self.saveAsToJser()
    
    @_seriesTransition
    def newFromXML(self, series_fp : str = None):
        """Create a new series from a set of XML files.
        
            Params:
                series_fp (str): the filepath for the XML series
        """

        # get xml series from user
        if not series_fp:
            series_fp = FileDialog.get(
                "file",
                self,
                "Select XML Series",
                filter="*.ser"
            )
            if not series_fp: return  # exit function if no series provided

        # convert the series
        try:
            series = xmlToJSON(series_fp)
        except ValueError as e:
            notify(str(e))
            return

        if not series:
            return

        # open new series
        self._openSeries(series)

        # the open stops early when the save prompt for the series already
        # open is canceled, and that series stays open as it was
        if self.series is not series:
            return

        # set view to entire image, as the other new-series paths do
        self.field.home()

        # show the calibration the .ser carried, so it can be checked
        self.notifyNewSeriesCalibration()

        # prompt user to save series
        self.saveAsToJser()

    @_seriesTransition
    def newFromNgZarr(self):
        """Create a new series from a neuroglancer zarr."""
        zarr_fp = FileDialog.get(
            "dir",
            self,
            "Select Zarr File"
        )
        if not zarr_fp:
            return
                
        if not zarr_fp.endswith("zarr"):
            notify("Selected file is not a valid zarr.")
            return

        groups = [f for f in os.listdir(zarr_fp) if not f.startswith(".") and not f=="raw"]

        structure = [
            ["New series name:", (True, "text", ""), " "],
            ["Labels to import:"],
            [("multicombo", groups, [])],
        ]
        response, confirmed = QuickDialog.get(self, structure, "New from NG Zarr")
        if not confirmed:
            return
        
        name = response[0]
        label_groups = [g for g in response[1] if g in groups]

        # a raw or label array PyReconstruct cannot read is refused with a
        # message saying what to save instead; any other error is reported
        try:
            series = zarrToNewSeries(zarr_fp, label_groups, name)
        except ZarrRefused as e:
            _notifyLabelProblem(str(e))
            return

        if not series:
            return

        # open new series
        self._openSeries(series)

        # the open stops early when the save prompt for the series already
        # open is canceled, and that series stays open as it was
        if self.series is not series:
            return

        # set view to home
        self.field.home()

        # show the calibration read from the zarr, so it can be checked
        self.notifyNewSeriesCalibration()

        # prompt user to save series
        self.saveAsToJser()

    def notifyNewSeriesCalibration(self):
        """Show the calibration of the series just made, before it is saved."""
        notify(newSeriesCalibrationText(self.series), title="New Series")
    
    def exportToXML(self, export_fp : str = None):
        """Export the current series to XML.
        
            Params:
                export_fp (str): the filepath for the XML .ser file
        """

        ## Save current data
        self.saveAllData()

        ## Get new xml series filepath from user
        from_dialog = not export_fp
        if not export_fp:
            export_fp = FileDialog.get(
                "save",
                self,
                "Export Series",
                file_name=f"{self.series.name}.ser",
                filter="XML Series (*.ser)"
            )
            if not export_fp: return False

        ## Name every file after the one the user chose
        export_dir = os.path.dirname(export_fp) or "."
        name = os.path.basename(export_fp)
        if name.lower().endswith(".ser"):
            name = name[:-4]
        if not name:
            name = self.series.name

        ## Ask before replacing files, or mixing in old section files
        replaced, extra = xmlExportFiles(self.series, export_dir, name)
        # the save dialog asked about the path it returned, and only that one
        ser_fp = os.path.join(export_dir, name + ".ser")
        if (from_dialog and export_fp == ser_fp
                and replaced == [f"{name}.ser"] and not extra):
            replaced = []
        if (replaced or extra) and not self._confirmXMLOverwrite(name, replaced, extra):
            return False

        ## Convert series
        jsonToXML(self.series, export_dir, name)

        notify(
            "Legacy series (xml) exported to:\n\n"
            f"{ser_fp}"
        )

    @staticmethod
    def _confirmXMLOverwrite(name : str, replaced : list, extra : list) -> bool:
        """Ask before an XML export replaces files or leaves old sections in.

            Params:
                name (str): the file name stem of the export
                replaced (list): existing files the export would replace
                extra (list): existing section files the export would not write
            Returns:
                (bool): True if the user wants to export anyway
        """
        def listed(files):
            shown = [f"    {f}" for f in files[:10]]
            if len(files) > 10:
                shown.append(f"    ...and {len(files) - 10} more")
            return "\n".join(shown)

        message = ""
        if replaced:
            message += (
                "This folder already has these files, and exporting will "
                f"replace them:\n\n{listed(replaced)}\n\n"
            )
        if extra:
            also = " also" if replaced else ""
            message += (
                f"This folder{also} has section files named {name} that this "
                "series does not have. Legacy Reconstruct will read them as "
                f"part of the export:\n\n{listed(extra)}\n\n"
            )
        message += "Export anyway?"

        title = "Overwrite Existing" if replaced else "Export Series"
        return notifyConfirm(message, yn=True, title=title)
    
    def seriesModified(self, modified=True):
        """Change the title of the window reflect modifications."""
        # check for welcome series
        if self.series.isWelcomeSeries():
            self.setWindowTitle(app_display_name())
            return
        
        if modified:
            self.setWindowTitle(self.series.name + "*")
        else:
            self.setWindowTitle(self.series.name)
        self.series.modified = modified
        if not modified:  # saved, with what another program changed
            outside, data = self.series.outside, self.series.data
            for n, file in self.series.sections.items():
                now, known = data.fileState(n), data.read_from.get(n)
                # not one that changed since the save began. Save As moves them
                if now and file in outside and now[:2] in (outside[file][0][:2], (known or ())[:2]):
                    outside[file] = now[:4], True
        if self.side_view is not None and self.side_view.align is not None:
            self.side_view.align.setUnsaved(modified)

        if self.field:
            self.checkActions()
    
    @_seriesTransition
    def importAlignmentsFromSeries(self, jser_fp : str = None):
        """Import alignments from another series.

        Same import that ImportSeriesDialog's Alignments tab performs, reached
        from Alignments > Import alignments so that all three alignment sources
        (.jser, .txt, SWiFT) sit together.

            Params:
                jser_fp (str): the filepath for the series to import from
        """
        if refuseWhileHeld(self.field):
            return

        if jser_fp is None:
            jser_fp = FileDialog.get(
                "file",
                self,
                "Select Series",
                filter="*.jser"
            )
        if not jser_fp: return

        self.saveAllData()

        o_series = Series.openJser(jser_fp)
        if o_series is None:  # user cancelled the open
            return

        try:
            if not checkMag(self.series, o_series):
                return

            import_as, confirmed = ImportAlignmentsDialog(
                self, self.series, o_series
            ).exec()
            if not confirmed or not import_as:
                return

            self.series.importTransforms(
                o_series,
                import_as,
                self.field.series_states
            )
        finally:
            o_series.close()

        # the alignment submenus list the series' alignments by name
        self.createContextMenus()

        # reload the section
        self.field.reload()

        # refresh the data and lists
        self.field.table_manager.recreateTables()

        notify("Alignments imported successfully.")

    @_seriesTransition
    def importTransforms(self, tforms_fp : str = None):
        """Import transforms from a text file.

            Params:
                tforms_file (str): the filepath for the transforms file
        """
        if refuseWhileHeld(self.field):
            return

        self.saveAllData()
        # get file from user
        if tforms_fp is None:
            tforms_fp = FileDialog.get(
                "file",
                self,
                "Select file containing transforms"
            )
        if not tforms_fp: return

        self._importTransformFile(importTransforms, tforms_fp)

    def _importTransformFile(self, importer, path, *args):
        """Import an alignment, confirming replacement before changing sections."""
        alignments_before = set(self.series.alignments)
        kwargs = {"series_states": self.field.series_states}
        try:
            try:
                note = importer(self.series, path, *args, **kwargs)
            except AlignmentExistsError as e:
                if not notifyConfirm(f"{e} Replace its transforms?", yn=True):
                    return
                note = importer(self.series, path, *args, overwrite=True, **kwargs)
        except TransformImportError as e:
            notify(f"No transforms were imported. {e}")
            return

        self._finishTransformImport(alignments_before)

        if note:
            notify(f"Transforms imported successfully. {note}")
        else:
            notify("Transforms imported successfully.")

    def _finishTransformImport(self, alignments_before):
        """Refresh the window after a transform import succeeds.

        Shared by importTransforms and importSwiftTransforms. Called only
        once the import has returned, never after a cancel or a failure.

            Params:
                alignments_before (set): the alignment names as they were
                    before the import
        """
        # reload the section
        self.field.reload()

        # refresh the data and lists
        self.field.table_manager.recreateTables()

        # the import adds an alignment and makes it current
        self.refreshAlignmentActions(alignments_before)

    @_seriesTransition
    def importSwiftTransforms(self, swift_fp=None):
        """Import transforms from a text file.
        
            Params:
                swift_fp (str): the filepath for the transforms file
        """
        if refuseWhileHeld(self.field):
            return

        self.saveAllData()
        
        # get file from user
        if not swift_fp:
            swift_fp = FileDialog.get("file", self, "Select SWiFT project file")
            
        if not swift_fp:
            return

        # get scales from the swift project file
        try:
            scales_available = swift_scales(read_swift_project(swift_fp))
        except TransformImportError as e:
            notify(f"No transforms were imported. {e}")
            return

        print(f'Available SWiFT project scales: {scales_available}')

        structure = [
            ["Scale:", (True, "combo", [str(s) for s in scales_available])],
            [("check", ("Includes cal grid", False))]
        ]

        response, confirmed = QuickDialog.get(self, structure, "Import SWiFT Transforms")
        if not confirmed:
            return
        scale = response[0]
        cal_grid = response[1][0][1]

        # import transforms
        print(f'Importing SWiFT transforms at scale {scale}...')
        if cal_grid: print('Cal grid included in series')
        self._importTransformFile(importSwiftTransforms, swift_fp, scale, cal_grid)
    
    def editImage(self, option : str, direction : str, log_event=True):
        """Edit the brightness or contrast of the image.
        
            Params:
                option (str): brightness or contrast
                direction (str): up or down
        """
        if option == "brightness" and direction == "up":
            self.field.changeBrightness(1)
        elif option == "brightness" and direction == "down":
            self.field.changeBrightness(-1)
        elif option == "contrast" and direction == "up":
            self.field.changeContrast(2)
        elif option == "contrast" and direction == "down":
            self.field.changeContrast(-2)
        self.mouse_palette.updateBC()
    
    def changeMouseMode(self, new_mode):
        """Change the mouse mode of the field (pointer, panzoom, tracing...).

        Called when user clicks on mouse mode palette.

            Params:
                new_mode: the new mouse mode to set
        """
        self.field.setMouseMode(new_mode)
    
    def changeTraceMode(self):
        """Change the trace mode and shape."""

        chosen = ChosenOptions(self.series)
        current_shape = self.field.closed_trace_shape
        shown = chosen.read("trace_mode", "auto_merge", "auto_merge_selected_only",
                            "roll_average", "roll_window")
        current_mode = shown["trace_mode"]

        structure = [
            ["Mode:"],
            [("radio",
                ("Scribble", current_mode == "scribble"),
                ("Poly", current_mode == "poly"),
                ("Combo", current_mode == "combo")
            )],
            ["Closed Trace Shape:"],
            [("radio",
                ("Trace", current_shape == "trace"),
                ("Rectangle", current_shape == "rect"),
                ("Ellipse", current_shape == "circle")
            )],
            [("check", ("Automatically merge overlapping traces", shown["auto_merge"])),
             ("check", ("Only merge selected traces", shown["auto_merge_selected_only"]))],
            [("check", ("Apply rolling average while scribbling", shown["roll_average"])),
             ("int", shown["roll_window"])]
        ]

        dialog = QuickDialog(self, structure, "Closed Trace Mode")
        auto_merge = dialog.inputs[2].widget.layout().itemAt(0).widget()
        selected_only = dialog.inputs[3].widget.layout().itemAt(0).widget()
        selected_only.setEnabled(auto_merge.isChecked())
        auto_merge.toggled.connect(selected_only.setEnabled)
        response, confirmed = dialog.exec()

        if not confirmed:
            return
        
        if response[0][0][1]:
            new_mode = "scribble"

        elif response[0][1][1]:
            new_mode = "poly"

        else:
            new_mode = "combo"
        
        if response[1][1][1]:
            new_shape = "rect"

        elif response[1][2][1]:
            new_shape = "circle"

        else:
            new_shape = "trace"
        
        chosen.store({
            "trace_mode": new_mode,
            "auto_merge": response[2][0][1],
            "auto_merge_selected_only": response[3][0][1],
            "roll_average": response[4][0][1],
            "roll_window": response[5],
        })
        self.field.closed_trace_shape = new_shape

    def changeTracingTrace(self, trace):
        """Change trace utilized by the user.

        Called when user clicks on trace palette.

            Params:
                trace: the new tracing trace to set
        """
        self.field.setTracingTrace(trace)
    
    def changeSection(self, section_num : int = None, save=True):
        """Change the section of the field.
        
            Params:
                section_num (int): the section number to change to
                save (bool): saves data to files if True
        """
        if section_num is None:
            
            section_num, confirmed = QInputDialog.getText(
                self,
                "Go To Section",
                "Enter a section number:",
                text=str(self.series.current_section))
            if not confirmed:
                return
            try:
                section_num = int(section_num)
            except ValueError:
                return
        
        # end the field pending events
        self.field.endPendingEvents()
        # scroll left over from before the change does not carry past it
        self.wheel_steps.navigated()
        # save data
        if save:
            self.saveAllData()
        # change the field section
        self.field.changeSection(section_num)
        # update status bar
        self.field.updateStatusBar()
        # update the mouse palette
        self.mouse_palette.updateBC()
    
    def flickerSections(self):
        """Switch between the current and b sections."""
        if self.field.b_section:
            self.changeSection(self.field.b_section.n, save=False)

    @_seriesTransition
    def importROIFiles(self):
        """Import traces from ImageJ .roi files."""

        # checked up front: Roi() now refuses to half-construct without the
        # package, so the old path (notice, then a crash) cannot recur
        if not modules_available("roifile", notify=True):
            return None

        fps = FileDialog.get("files", self, "Select .roi file(s)", filter="*.roi")

        if not fps:
            return None

        h, _ = self.field.section.img_dims
        mag = self.field.section.mag
        # .roi pixels are image space; newTrace takes on-screen field
        # coordinates and applies the inverse section transform itself
        tform = self.field.section.tform
        stamp = self.field.tracing_trace.points
        from PyReconstruct.modules.backend.imports.imagej_roi import holes as roi_holes

        failed = []
        # every shape of every file is one operation for the ROI box: its
        # selection rule applies once, to the imported traces where they end
        # up; each shape keeps its own undo step
        with self.field.fieldOperation():
            for fp in fps:

                print(f"Importing {fp}")

                try:
                    roi = Roi(fp)
                    shapes = roi.get_field_shapes(h, mag)  # px -> coords
                except Exception as e:
                    # one unreadable file must not stop the rest of the batch
                    traceback.print_exc()
                    failed.append(f"{Path(fp).name}: {e}")
                    continue
                if not shapes:
                    failed.append(f"{Path(fp).name}: no points")
                    continue

                trace = Trace(
                    Path(fp).stem,
                    (255, 255, 0)
                )

                # a composite roi is filled even-odd, so a nested outline is a hole
                hole = roi_holes(shapes) if roi.composite else [False] * len(shapes)
                hole_trace = trace.copy()
                hole_trace.negative = True

                made = 0
                for shape, is_hole in zip(shapes, hole):
                    points = [tform.map(x, y) for x, y in shape]
                    closed = roi.closed
                    if roi.markers:
                        # a marker becomes a stamp, as a click with the stamp tool would
                        (cx, cy), = points
                        points = [(cx + x, cy + y) for x, y in stamp]
                        closed = True
                    made += bool(self.field.newTrace(
                        points,
                        hole_trace if is_hole else trace,
                        points_as_pix=False,  # provide as coordinates
                        closed=closed,
                        reduce_points=False,
                        simplify=False
                    ))
                if not made:
                    failed.append(f"{Path(fp).name}: too few points for a trace")

        if failed:
            imported = len(fps) - len(failed)
            notify(
                f"Imported {imported} of {len(fps)} .roi files as traces.\n\n"
                "These files could not be imported:\n" + "\n".join(failed)
            )
        else:
            notify(".roi files imported as traces.")

    def exportSectionSVG(self):
        """Export untransformed traces as svg."""

        if not modules_available("svgwrite", notify=True):
            return

        self.saveToJser()

        s = self.series.current_section

        fp = FileDialog.get(
            "save",
            self,
            "Save section as svg",
            filter="*.svg",
            file_name=f"{self.series.name}_{s}.svg"
        )
        if not fp: return
        
        svg = self.series.loadSection(s).exportAsSVG(fp)
        
        notify(f"Traces exported to file:\n\n{svg}")

    def exportSectionPNG(self):
        """Export untransformed traces as png."""

        if not modules_available("svgwrite", notify=True):
            return

        self.saveToJser()

        s = self.series.current_section

        fp = FileDialog.get(
            "save",
            self,
            "Save section as png",
            filter="*.png",
            file_name=f"{self.series.name}_{s}.png"
        )
        if not fp: return

        scale, confirmed = QInputDialog.getText(
            self,
            "Resolution",
            "Scale image (Full resolution = 1.0):",
            text='1.0'
        )
        if not confirmed:
            return False
        
        png = self.series.loadSection(s).exportAsPNG(fp, float(scale))
        
        notify(f"Traces exported to file:\n\n{png}")

    def exportROIFiles(self):
        """Export traces as ImageJ .roi files."""

        # checked up front: the exporter now refuses to half-construct
        # without the package, so the old path (notice, then a crash per
        # trace) cannot recur
        if not modules_available("roifile", notify=True):
            return

        directory = FileDialog.get("dir", self, "Select directory to export .roi files.")

        if not directory:
            return

        h, _ = self.field.section.img_dims
        mag = self.field.section.mag

        contours = self.field.section.contours

        for _, contour in contours.items():
            for trace in contour.traces:
                exporter = RoiExporter(trace, mag, h)
                exporter.export_roi(directory)

        notify("Traces exported as .roi files.")

    def downloadExample(self):
        """Download example kharris2015 images to local machine."""
                
        if not modules_available(["brotli", "tifffile"], notify=True):
            return

        confirm = notifyConfirm(
            "Harris2015 is a published volume (~2 nm/px, ~50 nm section thickness) from the "
            "middle of stratum radiatum in hippocampal area CA1 of an adult rat (p77). It is "
            "stored remotely at neurodata.io and a small subvolume of 10 sections can be "
            "downloaded here.\n\n"
            "See the publication:\n\n"
            "Harris et al. (2015) A resource from 3D electron microscopy of hippocampal "
            "neuropil for user training and tool development. Sci Data Sep 1;2:150046. PMID:"
            "26347348\n\n"
            "Click OK to select a location to store example images."
        )

        if not confirm: return

        download_dir = FileDialog.get(
                "dir",
                self,
                "Select folder to store images",
            )
        
        if not download_dir: return

        success = download_vol_as_tifs(
            kharris2015,
            [[2560, 4560], [2072, 4072], [48, 58]],
            output_dir=download_dir,
            output_prefix="harris2015"
        )

        if success:

            notify(
                "harris2015 example images downloaded successfully to:\n\n"
                f"{download_dir}\n\n"
                "Start a new series by going to File > New from images and selecting "
                "the downloaded images."
            )

        if not success:

            notify(
                "Something went wrong. Please try downloading example images again."
            )

    def randomizeProject(self):

        response = notifyConfirm(
            (
                "This feature randomizes images from multiple series, codes the images, "
                "and produces a single jser. You must provide a project directory that "
                "contains one to many subdirectories, each containing images for a "
                "series.<br><br>Something like this:"
                "<p style='font-family: monospace;'>&nbsp;&nbsp;project_dir<br>"
                "&nbsp;&nbsp;├── series_1<br>"
                "&nbsp;&nbsp;│   ├── 1.tif<br>"
                "&nbsp;&nbsp;│   └── 2.tif<br>"
                "&nbsp;&nbsp;└── series_2<br>"
                "&nbsp;&nbsp;&nbsp;&nbsp;    ├── 1.tif<br>"
                "&nbsp;&nbsp;&nbsp;&nbsp;    └── 2.tif</p>"
                "Would you like to continue to select a project directory?"
            )
        )
        if response == False:
            return

        project_dir = FileDialog.get(
            "dir",
            self,
            "Select a project directory",
        )
        if not project_dir: return

        response = notifyConfirm(
            (
                "You are about to randomize images for the following project:\n\n"
                f"{project_dir}\n\n"
                "Are you sure you want to proceed?"
            )
        )
        if response == False:
            return

        try:
            jser_coded = randomize_project(project_dir)
        except RandomizeError as e:
            notify(str(e))
            return
        
        notify(
            "Project randomized and ready in:\n\n"
            f"{jser_coded}\n\n"
            "Note: A file with decoding information (decode.txt) is available in "
            "the project dir. Do not lose that file -- you will need it later to "
            "de-randomize your images."
        )

    def derandomizeProject(self):

        response = notifyConfirm(
            "You are about to de-randomize and decode a project. "
            "Are you sure you want to continue to select a coded jser?"
        )

        if response == False:
            return

        coded_jser = FileDialog.get(
            "file",
            self,
            "Select coded jser",
            filter="*.jser"
        )

        if not coded_jser:
            return

        if self.series.jser_fp == coded_jser:

            notify(
                "You have this series open right now. Please save and close it "
                "before proceeding."
            )

            return

        decode_info = Path(coded_jser).parent / "decode.txt"

        if not decode_info.exists():
            
            notify(
                f"No decoding information available at:\n\n{decode_info}"
                "\n\nPlease make sure this file exists in the proper format. "
                "(This file was created when the project was randomized.)"
            )

            return

        response = notifyConfirm(
            (
                "You are about to de-randomize and decode the following project:\n\n"
                f"{coded_jser}\n\n"
                "Are you sure you want to proceed?"
            )
        )

        if response == False:
            return

        try:
            project_dir = derandomize_project(coded_jser)
        except DerandomizeError as e:
            notify(f"The project could not be decoded. {e}")
            return

        notify(
            "Project decoded and ready in:\n\n"
            f"{project_dir}"
        )

    def incrementSection(self, down=False, count=1):
        """Increment the section number by one, or by count.
        
            Params:
                down (bool): the direction to move
                count (int): the number of sections to move, stopping at the ends
        """
        section_numbers = sorted(list(self.series.sections.keys()))  # get list of section numbers
        section_number_i = section_numbers.index(self.series.current_section)  # get current section index
        if down:
            target_i = max(section_number_i - count, 0)
        else:
            target_i = min(section_number_i + count, len(section_numbers) - 1)
        if target_i != section_number_i:
            self.changeSection(section_numbers[target_i])
    
    def stepSection(self, down=False, count=1):
        """Move count sections for Page Up or Page Down, drawing later.

            Params:
                down (bool): the direction to move
                count (int): the number of sections to move, stopping at the ends
        """
        with self.drawLater():
            self.incrementSection(down=down, count=count)

    @contextmanager
    def drawLater(self):
        """Section changes inside leave the drawing to one short timer.

        Drawing a section takes about a tenth of a second, so keys and wheel
        notches queue up behind each draw, and drawing every section in turn
        left the view seconds behind a held key or a fast wheel. Each change
        is still made at once, all of it (the section, its lists, the menus,
        the selection and the undo history), as before; only the drawing
        waits until steps stop for DRAW_QUIET_MS, so a burst of steps draws
        only the section it ends on. A burst that goes on still shows sections
        on the way: each step restarts the timer with DRAW_QUIET_MS or with
        what is left of DRAW_MAX_WAIT since the first step that waits for it,
        whichever is less, and with no wait once that has run out. Qt can
        deliver the timeout late while input is queued, so the draw may start
        more than DRAW_MAX_WAIT after that first step, and drawing itself
        takes longer. Any other key, a click or a drop draws first
        (_DrawBeforeInput). During a drag, an
        alignment record or a series transition the drawing is made at once,
        as before.
        """
        field = getattr(self, "field", None)
        if (field is None or field.defer_view or self._series_transition
                or field.propagate_tform  # recording can stop to ask
                or field.is_moving_trace
                or field.lclick or field.rclick or field.mclick):  # a drag
            yield
            return
        field.defer_view = True
        try:
            yield
        finally:
            field.defer_view = False
            if field.view_stale:
                self._scheduleDraw()

    # a zero timer is not enough: on macOS it fires between two keys the OS
    # holds, so the steps of a held key never join
    DRAW_QUIET_MS = 40    # steps closer than this join into one draw
    DRAW_MAX_WAIT = 0.15  # seconds from a burst's first step; later steps ask no wait

    def _scheduleDraw(self):
        """Draw the section stepped to once steps stop for a moment."""
        if self._draw_timer is None:
            self._draw_timer = QTimer(self)
            self._draw_timer.setSingleShot(True)
            self._draw_timer.timeout.connect(self.drawPending)
            self._draw_filter = _DrawBeforeInput(self)
        now = monotonic()
        if not self._draw_timer.isActive():
            QApplication.instance().installEventFilter(self._draw_filter)
            self._draw_since = now
        left_ms = int((self.DRAW_MAX_WAIT - (now - self._draw_since)) * 1000)
        # each step restarts the wait, capped by what is left of DRAW_MAX_WAIT
        self._draw_timer.start(max(0, min(self.DRAW_QUIET_MS, left_ms)))

    def _dropPendingDraw(self):
        """Stop waiting to draw."""
        timer = getattr(self, "_draw_timer", None)
        if timer is None:
            return
        # the timer is no longer active when it calls drawPending, so the
        # filter goes whatever the timer's state
        timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self._draw_filter)

    def drawPending(self):
        """Draw the section a step moved to now, if its drawing waits."""
        self._dropPendingDraw()
        field = getattr(self, "field", None)
        series = getattr(self, "series", None)
        if (field is None or not getattr(field, "view_stale", False) or series is None
                or getattr(series, "closed", False)):
            return
        field.generateView()
        # an image that could not be read stops the click that made this draw
        for layer in (field.section_layer, field.b_section_layer):
            if layer is not None:
                layer.raiseLoadError()

    def isSectionStepKey(self, event) -> bool:
        """True for a key event that is a Next or Previous section shortcut."""
        if not hasattr(event, "keyCombination"):
            return False
        combo = event.keyCombination()
        # keypad Page Up and Page Down match the plain shortcuts too
        mods = combo.keyboardModifiers() & ~Qt.KeyboardModifier.KeypadModifier
        pressed = (QKeySequence(combo),
                   QKeySequence(QKeyCombination(mods, combo.key())))
        return any(
            shortcut in pressed
            for act in (getattr(self, "nextsection_act", None),
                        getattr(self, "prevsection_act", None))
            if act is not None
            for shortcut in act.shortcuts()
        )

    def wheelEvent(self, event):
        """Called when mouse scroll is used."""
        # every event is read first, so the swipe is followed wherever it goes;
        # however this returns, a lift drops the leftover scroll on the way out
        with self.wheel_steps.reading(event) as units:

            # do nothing if middle button is clicked
            if self.field.mclick:
                return

            modifiers = QApplication.keyboardModifiers()

            # if zooming
            if modifiers == Qt.ControlModifier:
                # in proportion to the scroll; nothing after a trackpad swipe lifts
                factor = zoom_factor(units)
                if factor == 1.0 and not self.is_zooming:
                    return  # no scroll, such as momentum, starts no zoom
                self.activateWindow()
                field_cursor = self.field.cursor()
                p = self.field.mapFromGlobal(field_cursor.pos())
                x, y = p.x(), p.y()
                if not self.is_zooming:
                    # check if user just started zooming in
                    self.field.panzoomPress(x, y)
                    self.zoom_factor = 1
                    self.is_zooming = True

                self.zoom_factor *= factor
                self.field.panzoomMove(zoom_factor=self.zoom_factor)

            # if changing sections
            elif modifiers == Qt.NoModifier:
                # check for the position of the mouse; scroll outside the
                # field neither moves nor uses up travel
                mouse_pos = event.point(0).pos()
                field_geom = self.field.geometry()
                if not field_geom.contains(mouse_pos.x(), mouse_pos.y()):
                    return
                # one section per notch, or per stretch of trackpad travel
                steps = self.wheel_steps.take(event, units)
                if not steps:
                    return
                if (event.phase() != Qt.ScrollPhase.NoScrollPhase
                        and self.series.getOption("reverse_trackpad_scroll")):
                    steps = -steps
                # change the section, keeping the scroll left over
                with self.wheel_steps.moving(), self.drawLater():
                    self.incrementSection(down=steps < 0, count=abs(steps))

    def changeEvent(self, event):
        """Overwritten: a window that is no longer active drops pending scroll."""
        # the app going to the back, or another window or dialog in front,
        # both arrive here
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            self.wheel_steps.cancel()
        super().changeEvent(event)
    
    def keyReleaseEvent(self, event):
        """Overwritten: checks for Ctrl+Zoom."""
        if self.is_zooming and event.key() == 16777249:
            self.field.panzoomRelease(zoom_factor=self.zoom_factor)
            self.is_zooming = False
        
        super().keyReleaseEvent(event)
    
    def saveAllData(self):
        """Write current series and section data into hidden files."""
        if self.series.isWelcomeSeries():
            return
        # Save, Save As, Close, Open and New all write through here, so a
        # scissors cut still open puts its trace back first; otherwise the
        # section is written without it
        self.field.cancelOpenScissorsCut()
        # # save the trace palette
        # self.series.palette_traces = []
        # for button in self.mouse_palette.palette_buttons:  # get trace palette
        #     self.series.palette_traces.append(button.trace)
        #     if button.isChecked():
        #         self.series.current_trace = button.trace

        # the b (flickered-away) section can hold unsaved edits: flickering
        # swaps sections without saving, so it MUST be written here too.
        # Otherwise a save drops those edits and then marks the series clean
        sections = [self.field.section]
        if self.field.b_section:
            sections.append(self.field.b_section)

        # skip rewriting the hidden files when nothing has changed since they
        # were last written (section scrolling is the hottest caller):
        # series.modified is set by every user-edit path -- including
        # brightness/contrast, mag changes, and undo/redo (see undo()) -- and
        # the per-section trackers are a safety net for section-level changes
        # that have not yet flipped it; when in doubt, write
        if not self.series.modified and not any(
            s.isModified() for s in sections
        ):
            return

        for section in sections:
            # edits can be on top of what another program changed
            if self._newOutside(section.n) and not section.changedOutside():
                self._noteOutside(section.n)
            self._saveFile(section, update_series_data=False)
        self._saveFile(self.series)

    # while an alignment is made: what _saveFile did not save
    refused = None

    def _saveFile(self, part, **how):
        """Save a section or the series. While an alignment is made, a file
        that another program changed stays, up to the moment it would be
        replaced, and what this window has of it stays unsaved."""
        if self.refused is None:
            part.save(**how)
            return
        outer, part.before_replace = part.before_replace, part.keepOutside
        try:
            part.save(**how)
        except ChangedOutside:
            self.refused.append(part)
        finally:
            del part.before_replace
            if outer is not None:
                part.before_replace = outer

    @contextmanager
    def _keepingOutside(self):
        """Give the list of what is not saved meanwhile. The files cannot tell
        later: that program can put back what was there. One inside another
        adds to the same list."""
        outer = self.refused
        self.refused = [] if outer is None else outer
        try:
            yield self.refused
        finally:
            self.refused = outer

    def backup(self, check_auto=False, comment="", from_saved=False):
        """Automatically backup the jser if requested.

        Params:
            from_saved (bool): if True, copy the already-saved jser file rather
                than re-serializing the entire series again. Used by the save
                paths so a save + autobackup is one full serialization, not two.
        Returns:
            (str): the backup file written, or None when none was. It can be
                in a folder the user picked here, when the set one is missing.
        """
        if check_auto and not self.series.autobackupOn():
            return

        # A backup that arrives while a save is writing (the progress dialog
        # lets queued events through) is refused here, before the backup
        # folder is made or the settings dialog opens, with a notice and no
        # exception. from_saved is not exempt: the file it would copy is the
        # one the running save is replacing, so the copy would not be of a
        # saved series.
        if self.series.jserSaveRunning():
            self.series.refuseNestedSave(self.series.backupFolder())
            return
        # the same for a backup while a series step (an undo or redo, or a
        # change to the profiles or alignments) rewrites the sections: the
        # sections and the series file would not match yet
        if self.series.seriesStepRunning():
            self.series.refuseSaveDuringStep(self.series.backupFolder())
            return
        # a NUL in the folder, most often from the series code in a {series}
        # default folder, would make creating it raise ValueError
        if "\0" in self.series.backupFolder():
            self._refuseNulBackup("folder", from_saved)
            return

        # make sure the backup directory exists
        if not os.path.isdir(self.series.backupFolder(create=True)):
            notify(
                "Backup folder not found.\n" +
                "Please set the backup folder in following dialog."
            )
            if not self.series.usesBackupDefaults():
                # record the choice first: with auto-backup off and the folder
                # cleared, the series would otherwise read as having nothing
                # of its own and take the defaults
                self.series.setBackupUsesDefaults(False)
                self.series.setOption("backup_dir", "")
            self.setBackup()

        # double check if user entered a valid backup directory
        if os.path.isdir(self.series.backupFolder(create=True)):
            fp = self.series.getBackupPath(comment, check_existing=False)
            if "\0" in fp:
                # a NUL in the series code, the user name, the comment or a
                # name part in Backup Settings: the copy would raise
                # ValueError on the path
                self._refuseNulBackup("file", from_saved)
                return
            # Claim the name before either writer can replace it. Another
            # window or process may be backing up the same series code here.
            stem = fp.removesuffix(".jser")
            n = 0
            while True:
                try:
                    with open(fp, "xb"):
                        pass
                    break
                except FileExistsError:
                    n += 1
                    fp = f"{stem}-{n:02d}.jser"
            try:
                if (
                    from_saved
                    and self.series.jser_fp
                    and os.path.isfile(self.series.jser_fp)
                ):
                    # the series was just saved -- copy those bytes instead of
                    # re-dumping the entire (potentially very large) jser again
                    shutil.copyfile(self.series.jser_fp, fp)
                else:
                    self.series.saveJser(fp)
            except BaseException:
                os.remove(fp)
                raise
            return fp
        else:
            # Turn auto-backup off for this series alone, so it stops asking
            # on every save. The defaults other series use stay as they are,
            # and a series on the defaults with auto-backup already off has
            # nothing to turn off, so it stays on them.
            was_on = self.series.autobackupOn()
            if not self.series.usesBackupDefaults() or was_on:
                self.series.setBackupUsesDefaults(False)
                self.series.setOption("backup_dir", "")
                self.series.setOption("autobackup", False)
            message = "Backup folder not found.\nBackup file not saved."
            if was_on:
                message += (
                    "\n\nAuto-backup is now off for this series. To turn it "
                    "on again, use File ▸ Backup ▸ Settings..."
                )
            notify(message)
    
    def _refuseNulBackup(self, part : str, from_saved : bool):
        """Tell that no backup was made because its path holds a NUL character.

            Params:
                part (str): "folder" or "file", the name that holds it
                from_saved (bool): the backup follows a Save; the notice names
                    the .jser that holds it
        """
        if "\0" in (self.series.code or ""):
            where = "Check the series code in Series ▸ Series code ▸ Set series code."
        elif part == "folder":
            where = "Check the backup folder in File ▸ Backup ▸ Settings."
        else:
            where = "Check the name parts in File ▸ Backup ▸ Settings."
        message = (
            f"The backup {part} name holds a NUL character, so no backup was made.\n"
            + where
        )
        if from_saved and self.series.jser_fp:
            message += f"\nThe last Save is in {self.series.jser_fp}."
        notify(message)

    def saveToJser(self, notify=False, close=False):
        """Store data in JSER file.

        Params:
            notify (bool): If true, display notification.
            close (bool): If true, delete hidden series files.
        Returns:
            (str): "cancel" when nothing was written because the user backed
                out, either at the save prompt or at the Save As dialog,
                because another save of this series was still running, or
                because the .jser could not be written (the user was told).
                Every caller that goes on to close or discard the series must
                treat that as an abort.
        """

        ## If welcome series, close without saving
        if self.series.isWelcomeSeries():
            return

        # A save, close or open that arrives while a save is running (the
        # progress dialog lets queued events through) is refused here, before
        # anything is written or closed: closing deletes the working folder
        # the running save is reading. The series stays modified, and
        # returning instead of raising keeps the exception hook from opening
        # an error report for a save that was only skipped.
        if self.series.jserSaveRunning():
            self.series.refuseNestedSave(self.series.jser_fp)
            return "cancel"
        # The same while a series step rewrites the sections (a .jser opened
        # from the Finder arrives at its progress updates): an undo or redo
        # puts the series attributes back only after the last section, and a
        # change to the profiles or alignments has rewritten some sections and
        # not the rest, so a save here would write them out of step (see
        # Series.seriesStep). Refused before the prompt, so the step finishes
        # on this series and the open is skipped with the notice.
        if self.series.seriesStepRunning():
            self.series.refuseSaveDuringStep(self.series.jser_fp)
            return "cancel"

        ## Populate hidden files with unsaved data
        self.saveAllData()
        self._outsideFiles()  # what another program changes from here on is not in the save

        ## Notify (query) user when series modified
        if notify and self.series.modified:
            save = saveNotify()
            if save == "no":
                if close:
                    if not self._writeStoreSave(closing=True):
                        return "cancel"
                    self.series.close()
                return
            elif save == "cancel":
                return "cancel"
        
        # User closing and series not modified
        if close and not self.series.modified:
            # the series code set at open goes into the .jser without asking:
            # none of the user's work changed, and the next open would ask
            # for the code again otherwise. Through the store when Save
            # writes the store (the .jser is then written from it below). A
            # failed write keeps the series open, as any failed save does.
            if self.series.unsaved_series_data and self.series.jser_fp:
                try:
                    stored = self.series.saveToStore()
                except (OSError, SeriesSaveError):
                    # the user was told; the working folder and the code stay
                    return "cancel"
                if not stored and not self._writeJser(closing=True):
                    return "cancel"
            if not self._writeStoreSave(closing=True):
                return "cancel"
            self.series.close()
            return

        ## Save-as if no jser filepath
        if not self.series.jser_fp:
            # A dismissed Save As wrote nothing, so it must not fall through
            # to seriesModified(False) below: that dropped the asterisk and
            # left the series looking saved, and the next close then deleted
            # the hidden dir holding the only copy of the work.
            if self.saveAsToJser(close=close) == "cancel":
                return "cancel"
        elif not close and self.series.saveToStore():
            # the local store holds this Save; the .jser and its backup are
            # written when the series closes (store_save.py)
            pass
        else:
            if not self._writeJser(closing=close):
                return "cancel"
            if close:
                self.series.close()

        # mark series as unmodified
        self.seriesModified(False)

    def _writeJser(self, *, closing=False) -> bool:
        """Write the series' .jser, then its automatic backup.

        A failed write used to raise out of saveToJser, and closeEvent ignores
        a close only on "cancel", so the window closed after the Save failed
        notice and the user lost the live series to retry in.

            Returns:
                (bool): False if the .jser could not be written. The user was
                    told, the existing file is unchanged, and the series stays
                    open and modified, so the caller must not close it.
        """
        # save the real jser once, then copy those bytes to the backup
        # (avoids a second full serialization of the whole series)
        try:
            if closing and store_save.guardsJser(self.series):
                if self.series.saveJser(recover_conflict=True):
                    return True  # the original is someone else's file, never back it up as ours
            else:
                self.series.saveJser()
        except (OSError, SeriesSaveError):
            return False
        self._backupSaved()
        return True

    def _backupSaved(self):
        """Make the automatic backup of the .jser just written.

        A backup that fails shows a notice and does not raise: the .jser holds
        the Save, so a close, an export or the turning off of the local copy
        goes on.

            Returns:
                (str): the backup file written, or None when none was.
        """
        try:
            return self.backup(check_auto=True, from_saved=True)
        except (OSError, ValueError) as e:
            notify(
                f"The backup could not be written: {e}\n"
                f"The last Save is in {self.series.jser_fp}."
            )
            return None

    def _writeStoreSave(self, written=None, *, closing=False) -> bool:
        """Write the .jser from the local store if it holds a Save the .jser lacks.

        With Save writing the store only (store_save.py), the .jser is written
        when the series closes, so that is when the automatic backup is made.

            Params:
                written (list): when given (turning the local copy off), the
                    files written are added to it: the .jser, then the backup
                    file. The caller names them.
            Returns:
                (bool): False if the .jser could not be written. The user was
                    told, and the series keeps its store and working folder,
                    so the caller must not close it.
        """
        if not store_save.ahead(self.series):
            return True
        try:
            if store_save.writeJser(self.series, recover=closing):
                return True  # a separate file, as in _writeJser
        except (OSError, SeriesSaveError):
            return False
        backup = self._backupSaved()
        if written is not None:
            written.append(self.series.jser_fp)
            if backup:
                written.append(backup)
        return True

    def exportJserNow(self):
        """Save, and write the .jser now (File > Export series), with Save writing the store only."""
        if self.series.jserSaveRunning():
            self.series.refuseNestedSave(self.series.jser_fp)
            return
        if self.series.seriesStepRunning():
            self.series.refuseSaveDuringStep(self.series.jser_fp)
            return
        self.saveAllData()
        self._outsideFiles()
        if self.series.saveToStore():
            if store_save.ahead(self.series):
                store_save.writeJser(self.series)
        else:
            self.series.saveJser()
        self._backupSaved()
        self.seriesModified(False)

    @_seriesTransition
    def saveAsToJser(self, close=False):
        """Prompt user for save location.

        Returns:
            (str): "cancel" if the user dismissed the dialog. Nothing was
                written in that case, and saveToJser relies on hearing about
                it; None on success (and for the welcome series, which has
                nothing to save either way). Also "cancel" when another save
                of this series was still running, and when the series
                could not be moved or its .jser could not be written (the
                user was told; see Series.saveAs).
        """
        # A Save As that arrives while a save is running (the progress dialog
        # lets queued events through) is refused first: before the working
        # files are rewritten under the save that is reading them, before the
        # file dialog asks for a place it will not save to, and before the
        # series moves, which would leave it pointed at a path with no file.
        if self.series.jserSaveRunning():
            self.series.refuseNestedSave("")
            return "cancel"
        if self.series.seriesStepRunning():
            self.series.refuseSaveDuringStep("")
            return "cancel"

        ## Store series data in hidden files
        self.saveAllData()

        ## If welcome series, close without saving
        if self.series.isWelcomeSeries():
            return

        ## Query user for location
        new_jser_fp = FileDialog.get(
            "save",
            self,
            "Save Series",
            filter="*.jser",
            file_name=f"{self.series.name}.jser"
        )
        if not new_jser_fp:
            return "cancel"
        if not self._saveAsTargetFree(new_jser_fp):
            return "cancel"

        ## Move hidden folder to new jser directory and write the .jser there
        old_jser_fp = self.series.jser_fp
        try:
            self.series.saveAs(
                new_jser_fp,
                self.field.section,
                self.field.b_section
            )
        except SeriesSaveError:
            # a section could not be written out of the local store, the old
            # .jser could not be written from it, the working folder could
            # not be moved or renamed, or the new .jser could not be written:
            # the user was told where the series is, which is the old path
            # unless moving the working folder back failed too
            if self.series.jser_fp != old_jser_fp:
                self._seriesMovedTo(old_jser_fp)
            return "cancel"
        self._seriesMovedTo(old_jser_fp)
        self._backupSaved()
        if close:
            self.series.close()

        # mark series as unmodified
        self.seriesModified(False)
    
    def _seriesMovedTo(self, old_jser_fp : str):
        """Update the 3D scene and the undo states for a series that moved."""
        # what is planned was read from the files it had
        if self.side_view is not None:
            self.side_view.endAlign()
        # the 3D scene tells the open series' objects apart by path
        if self.viewer and not self.viewer.is_closed:
            self.viewer.seriesMoved(old_jser_fp, self.series.jser_fp)
        
        # clear section states
        self.field.series_states.clear()
        self.field.series_states[self.field.section]
        if self.field.b_section:
            self.field.series_states[self.field.b_section]

    def setBackup(self):
        """Set up backup directory and settings."""
        confirmed = BackupDialog(self, self.series).exec()
        self.seriesModified()
    
    def manualBackup(self):
        """Back up series to a specified location."""
        # Backup now, chosen while a save is writing: refused before the
        # working files are rewritten under the save that is reading them,
        # and before the comment dialog opens. backup() checks again for its
        # other callers; this one has to come first.
        if self.series.jserSaveRunning():
            self.series.refuseNestedSave(self.series.backupFolder())
            return
        if self.series.seriesStepRunning():
            self.series.refuseSaveDuringStep(self.series.backupFolder())
            return

        self.saveAllData()

        response, confirmed = BackupCommentDialog(self, self.series).exec()
        if not confirmed:
            return
        
        comment, open_settings = response
        if open_settings:
            self.setBackup()
            self.manualBackup()
        else:
            self.backup(comment=comment)
    
    def viewSeriesHistory(self):
        """View the history for the entire series."""
        HistoryTableWidget(self.series.getFullHistory(skip_corrupt=True), self)
    
    def toggleZtraces(self):
        """Toggle whether ztraces are shown."""
        self.field.deselectAllTraces()
        with user_action():
            self.series.setOption("show_ztraces", not self.series.getOption("show_ztraces"))
        self.field.generateView(generate_image=False)
    
    def setToObject(self, obj_name : str, section_num : int):
        """Focus the field on an object from a specified section.
        
            Params:
                obj_name (str): the name of the object
                section_num (int): the section the object is located
        """
        if obj_name is not None and section_num is not None:
            self.changeSection(section_num)
            self.field.findContour(obj_name)
            self.field.setFocus()
    
    def setToFlag(self, flag : Flag):
        """Focus the field on a flag.
        
            Params:
                flag (Flag): the flag
        """
        if flag is not None:
            self.changeSection(flag.snum)
            self.field.findFlag(flag)
            self.field.setFocus()
    
    def findObjectFirst(self, obj_name=None):
        """Find the first or last contour in the series.
        
            Params:
                obj_name (str): the name of the object to find
        """
        if obj_name is None:
            obj_name, confirmed = QInputDialog.getText(
                self,
                "Find Object",
                "Enter the object name:",
            )
            if not confirmed:
                return

        # find the contour
        self.setToObject(obj_name, self.series.data.getStart(obj_name))
    
    def changeTform(self, new_tform_list : list = None):
        """Open dialog to edit section transform."""        

        # no-alignment, or a locked section
        refusal = tformRefusal(self.series, self.field.section)
        if refusal:
            notify(refusal)
            return
        
        if new_tform_list is None:
            current_tform = " ".join(
                [str(round(n, 5)) for n in self.field.section.tform.getList()]
            )
            new_tform_list, confirmed = QInputDialog.getText(
                self, "New Transform", "Edit section transform:", text=current_tform)
            if not confirmed:
                return
            try:
                new_tform_list = [float(n) for n in new_tform_list.split()]
                if len(new_tform_list) != 6:
                    return
            except ValueError:
                return

        self.field.changeTform(Transform(new_tform_list))
    
    def translate(self, direction : str, amount : str):
        """Translate the current transform.
        
            Params:
                direction (str): left, right, up, or down
                amount (str): small, med, or big
        """
        if amount == "small":
            num = self.series.getOption("small_dist")
        elif amount == "med":
            num = self.series.getOption("med_dist")
        elif amount == "big":
            num = self.series.getOption("big_dist")
        if direction == "left":
            x, y = -num, 0
        elif direction == "right":
            x, y = num, 0
        elif direction == "up":
            x, y = 0, num
        elif direction == "down":
            x, y = 0, -num
        self.field.translate(x, y)
    
    def modifyAlignments(self):
        """Open dialog to modify alignments."""
        if refuseWhileHeld(self.field):
            return

        self.saveAllData()
        
        alignments = list(self.field.section.tforms.keys())

        response, confirmed = AlignmentDialog(
            self,
            alignments,
            self.series.alignment
        ).exec()
        if not confirmed:
            return
        
        alignment_name, alignment_dict = response

        modified = False
        if alignment_dict:
            for k, v in alignment_dict.items():
                if k != v:
                    modified = True
                    break
            if modified:
                self.series.modifyAlignments(alignment_dict, self.field.series_states)
                self.createContextMenus()
        
        if alignment_name:
            self.changeAlignment(alignment_name, overwrite=True)
        else:
            self.changeAlignment(self.series.alignment, overwrite=True)

    def seriesBusy(self) -> bool:
        """True while the series is half way through something: its progress
        bar lets timers and clicks in, with the section index, the pixel sizes
        or the files half done."""
        series = self.series
        return (
            series.sectionPassRunning() or series.seriesStepRunning()
            or series.jserSaveRunning() or self.seriesTransitionRunning()
        )

    def _refuseWhileBusy(self) -> bool:
        busy = self.seriesBusy()
        if busy:
            notify("PyReconstruct is still busy with the series. Try again when it is done.")
        return busy

    def alignAroundObject(self, *_, shown=False):
        """Plan an alignment in which an object runs on without jumps: whole
        groups of sections move, images and traces together. The side view
        shows the plan, and makeAlignment makes it.

            Params:
                shown (bool): True for the object the side view shows, whatever
                    is selected
        """
        from PyReconstruct.modules.datatypes.moved_alignment import ReadSections
        field, series, view = self.field, self.series, self.side_view
        if series.isWelcomeSeries():
            notify("Open or create a series first.")
            return
        if self._refuseWhileBusy() or refuseWhileHeld(field):
            return
        selected = field.section.selected_traces
        # paging to look at a jump clears the selection
        if not selected and view is not None and view.isVisible():
            shown = True
        if shown:
            obj_name = view.name if view.near is not None else None
        else:
            obj_name = selected[0].name if len({trace.name for trace in selected}) == 1 else None
            if obj_name is not None and len(selected[0].points) < 2:
                obj_name = None
        if obj_name is None:
            notify("Select a trace of the object to align around.")
            return
        if view is not None and view.align is not None and view.align.obj_name == obj_name:
            view.show()
            view.raise_()
            return  # what is chosen there stays
        which = None if shown else next(
            i for i, trace in enumerate(field.section.contours[obj_name]) if trace is selected[0]
        )
        self.saveAllData()

        read = ReadSections(series, obj_name)
        # its progress bar can let in a request to open another series
        if self.series is not series:
            return
        if shown:
            view.startAlign(read)
            return
        if field.section.n not in read.outlines:
            notify(f"The file of section {field.section.n} has no trace of {obj_name}.")
            return
        self.openSideView(trace=field.section.contours[obj_name][which], read=read)

    def _changedOutside(self) -> list:
        """What the next save would replace although another program changed it
        since this window last read or wrote it: the sections in the field and
        the series."""
        parts = (self.field.section, self.field.b_section, self.series)
        return [part for part in parts if part is not None and part.changedOutside()]

    def _refuseOutsideChange(self, refused=(), made=None) -> bool:
        """True, with a notice, if the next save would replace a file that
        another program changed (_keptFromOutside)."""
        theirs = self._keptFromOutside(refused)
        if theirs:
            self._tellOfOutside(theirs, made=made)
        return bool(theirs)

    def _keptFromOutside(self, refused) -> list:
        """What keeps its edits in this window, as the next save would replace
        a file that another program changed (_changedOutside). With nothing
        unsaved here the sections in the field are read again instead.

            Params:
                refused (list): what a save left out for such a change, which
                    counts also if the file is as it was by now
        """
        series, field = self.series, self.field
        now = self._changedOutside()
        theirs = [
            part for part in (field.section, field.b_section, series)
            if part is not None and any(part is other for other in (*refused, *now))
        ]
        if theirs and not refused and theirs[-1] is not series and not series.modified and not any(
            section.isModified() for section in (field.section, field.b_section) if section is not None
        ):
            field.reload()
            return []
        return theirs

    def _outsideFiles(self, sections=()) -> set:
        """The section files that another program changed and that only the
        working folder has, until a save. The ones of these sections are, and
        each that is not the file PyReconstruct read or wrote last."""
        for n in self.series.sections:
            if n in sections or self._newOutside(n):
                self._noteOutside(n)
        outside = self.series.outside
        return {file for file in self.series.sections.values() if file in outside and not outside[file][1]}

    def _newOutside(self, n : int) -> bool:
        """True if a section's file is not the one PyReconstruct read or wrote
        last, nor one that a save has."""
        series, data = self.series, self.series.data
        known, now = data.read_from.get(n), data.fileState(n)
        state, saved = series.outside.get(series.sections.get(n), (None, False))
        return bool(known and now) and now[:4] not in (known[:4], state if saved else None)

    def _noteOutside(self, n : int):
        self.series.outside[self.series.sections[n]] = (self.series.data.fileState(n) or ())[:4], False

    @staticmethod
    def _sectionFiles(sections : dict) -> list:
        """The words for section files, {number: name}. None is left out, but
        ten or more in a row are one range, or the notice would not fit on the
        screen."""
        rows = []
        for n, file in sorted(sections.items()):
            if file.endswith(f".{n}") and sections.get(n - 1, "").endswith(f".{n - 1}"):
                rows[-1].append(n)
            else:
                rows.append([n])
        words = []
        for row in rows:
            if len(row) < 10:
                words += [f"section {n} ({sections[n]})" for n in row]
            else:
                words.append(f"sections {row[0]} to {row[-1]} ({sections[row[0]]} to {sections[row[-1]]})")
        return words

    def _tellAllOutside(self, read=None, made=None):
        """_tellOfOutside, if there is a file to tell of."""
        def changed(part):
            try:
                return part.changedOutside()
            except OSError:
                return True  # another program can be writing it

        parts = (self.field.section, self.field.b_section, self.series)
        replaced = [part for part in parts if part is not None and changed(part)]
        if self._outsideFiles(() if read is None else read.outside()) or replaced:
            self._tellOfOutside(replaced, read, made=made)

    def _tellOfOutside(self, replaced : list, read=None, note="", made=None):
        """Say which files another program changed, and how to keep them.

            Params:
                replaced (list): what a save replaces (_keptFromOutside)
                read (ReadSections): what the alignment was begun from, if it was
                note (str): what else to say of it
                made (str): the alignment, if it is made already
        """
        series = self.series
        # without this, a save with no edits would leave the series file as it
        # is, and a close would not ask
        self.seriesModified(True)
        lost = [os.path.basename(part.filepath) for part in replaced]
        outside = self._outsideFiles()
        sections = {n: file for n, file in series.sections.items() if file in outside or file in lost}
        names = {file: f"section {n} ({file})" for n, file in sections.items()}
        listed = self._sectionFiles(sections)
        if series in replaced:
            names[lost[-1]] = f"the series file ({lost[-1]})"
            listed.append(names[lost[-1]])
        for file in lost:
            series.outside.pop(file, None)  # the window's own takes its place
        files, them = ("this file", "it") if len(names) == 1 else (f"these {len(names)} files", "them")
        text = (
            "Another program changed files of this series. "
            + (f'PyReconstruct made the alignment "{made}".' if made else "PyReconstruct did not make the alignment.")
            + f"{note}\n\nChanged: {', '.join(listed)}\nFolder: {series.getwdir()}\n\n"
            f"If you close the series without a save, PyReconstruct discards your edits and deletes {files}. "
            f"To keep {them}, first copy {files} to a different folder.\n\n"
        )
        if replaced:
            text += (
                f"A save keeps your edits and replaces {' and '.join(names[file] for file in lost)}. If you need what "
                f"that program changed there, copy {'it' if len(lost) == 1 else 'them'} before you go to a different "
                "section, save the series or close it."
                + (" A save keeps the changes in each other file." if len(names) > len(lost) else "")
            )
        else:
            text += f"A save keeps your edits and what that program changed in {files}."
        rollback = read and read.rollback
        if rollback and rollback.theirs:
            one, numbers = len(rollback.theirs) == 1, ", ".join(map(str, sorted(rollback.theirs)))
            text += (
                f"\n\nPyReconstruct now shows what that program left in section{'' if one else 's'} {numbers}. Edits "
                f"of yours that it did not have are only in the cop{'y' if one else 'ies'} in this folder:\n"
                f"{rollback.kept}\n\nYour other edits are still in this window."
            )
        else:
            text += " Your edits are still in this window."
        if not made:
            text += f"\n\n{'After the save' if replaced else 'To try again'}, click Make alignment again."
        notify(text)

    def makeAlignment(self):
        """Make the alignment that is planned in the side view, and show it."""
        from PyReconstruct.modules.datatypes.moved_alignment import ReadSections, addMovedAlignment
        field, series, view = self.field, self.series, self.side_view
        plan = view.align
        if plan.working or self._refuseWhileBusy() or refuseWhileHeld(field):
            return
        if not view.planSeen()[0] or self._refuseOutsideChange():
            return
        name, source = plan.name(), plan.source()
        plan.setWorking(True)
        read = None
        try:
            with self._keepingOutside() as refused:
                self.saveAllData()
            if self._refuseOutsideChange(refused):
                return
            read = ReadSections(series, plan.obj_name)
            if self.series is not series:
                return
            # what was read has the change then, and this window's edits not
            if self._refuseOutsideChange():
                return
            if view.align is not plan or not view.planFits(read) or name in plan.takenNames():
                self._tellAllOutside()
                return  # the panel says which
            self._outsideFiles()  # the alignment makes each file one that is known
            changed = addMovedAlignment(series, read, name, source, plan.shifts(), field.series_states)
        except Exception:
            if self.series is series:
                self._tellAllOutside(read)
            raise
        finally:
            if view.align is plan:
                plan.setWorking(False)
        if changed is not None:
            replaced = self._keptFromOutside([series] if changed.n is None else [])
            # a section in the field that is one of them keeps its edits. Before
            # the notice, as the files can change again while it is open
            if all(part is series for part in replaced):
                field.reload()
            field.table_manager.updateSections(series.sections.keys())
            self._outsideFiles({changed.n} | read.outside())
            self._tellOfOutside(replaced, read, note=(
                f' The file of section {changed.n} from that program has an alignment named "{name}".'
                if changed.n is not None and name in series.data["sections"][changed.n]["tforms"] else ""
            ))
            return
        # new here, so its first adjustment by hand has nothing to preserve
        field.profile_adjustments["alignment", name] = source
        self.createContextMenus()
        # this reads the section again, with no trace selected: with one
        # selected, shown or hidden, the arrow keys would move the trace and
        # not the section
        try:
            with self._keepingOutside() as refused:
                self.changeAlignment(name, overwrite=True)
        except Exception:
            self._tellAllOutside(read, made=name)
            raise
        view.alignmentMade(source, name)
        # the progress dialogs leave no window active, and the keys go nowhere
        self.activateWindow()
        field.setFocus()
        self._refuseOutsideChange(refused, made=name)

    def openSideView(self, *_, compare=None, trace=None, read=None):
        """Show a cut down through the stack at the selected trace, or at the
        middle of the view. Reads only (gui/popup/side_view.py).

            Params:
                compare (str): the alignment to show on the left, beside the object's own
                trace (Trace): the trace in the field to cut through instead
                read (ReadSections): the object, to plan an alignment around it
        """
        from PyReconstruct.modules.gui.popup.side_view import SideViewWindow
        if self.side_view is None:
            self.side_view = SideViewWindow(self)
        self.side_view.showSelection(compare, trace, read)

    def changeAlignment(self, new_alignment : str, overwrite=False):
        """Change the current series alignment.
        
            Params:
                alignment (str): the alignment to switch to
                overwrite (bool): change the alignment even if the name is the same
        """
        current_alignment = self.series.alignment
        # The menu lists every name a section has (Series.alignmentNames),
        # and a section inserted later has "default" alone. Shown, a name
        # some section lacks raised KeyError where that section's transform
        # was read. Refused before anything changes, its checkmark too.
        missing = self.series.sectionsWithoutAlignment(new_alignment)
        if missing and (overwrite or new_alignment != current_alignment):
            for name in (new_alignment, current_alignment):
                action = getattr(self, f"{name}_alignment_act", None)
                if action is not None:
                    action.setChecked(name == current_alignment)
            notify(
                f'Section {missing[0]} has no alignment named "{new_alignment}", '
                "so the alignment was not changed."
            )
            return

        attr = getattr(self, f"{new_alignment}_alignment_act")
        attr.setChecked(True)

        if overwrite or new_alignment != current_alignment:
            attr = getattr(self, f"{current_alignment}_alignment_act")  # generated from createContextMenu
            attr.setChecked(False)
            # the switch reloads the field from the section files, so an edit
            # not yet written there (a trace just drawn) has to be written
            # first. Not with overwrite: modifyAlignments saves, then rewrites
            # the section files, and saving the field again here would put
            # back the alignments it just renamed.
            if not overwrite:
                self.saveAllData()
            self.field.changeAlignment(new_alignment)
            # The readout names the alignment and `field.changeAlignment` does
            # not repaint synchronously, so without this the bar is stale on
            # return. Not a user-visible bug -- `reload()` ends in
            # `generateView() -> self.update()`, so the next event-loop turn
            # paints and `paintText` refreshes it; measured on a shown window,
            # one `processEvents()` clears it. What this buys is the
            # postcondition `changeSection` already has (line 1473): the bar
            # agrees with `series.alignment` when the method returns, with no
            # scheduled repaint in the trust chain. It goes here rather than at
            # the callers because both routes in need it -- the "Series
            # alignment" context submenu and "Edit alignments..." -- so a third
            # route would otherwise be a third place to remember.
            self.field.updateStatusBar()

    #: pixels between a status-bar pill and the menu it opens. Matches the
    #: section popup's own lift.
    PILL_MENU_GAP = 2

    def statusQuickSwitch(self, segment, names, current, switch, manage=None, label=str):
        """Pop a list of names up over a status-bar segment.

        `popup()` rather than `exec()`: `exec()` spins a nested modal event
        loop, which is a hang with no way out when there is no user to dismiss
        it, and there is nothing to wait for here -- the menu's own `triggered`
        does the work. The menu is parented to the segment so it outlives this
        call, and is dropped when it hides so repeated clicks do not accumulate
        menus on the segment. `deleteLater` is safe against the selection that
        caused the hide: `aboutToHide` runs before `triggered`, and the
        deletion it schedules cannot happen until control returns to the event
        loop, by which time the switch has already run.

            Params:
                segment (QWidget): the status-bar segment that was clicked
                names (list): the names to offer, in the order to show them
                current (str): the name to mark as current
                switch (callable): called with the chosen name
                manage ((str, callable)): an optional final row, separated
                    from the names, that opens the matching management dialog
                    (the pills offer a road to CREATING a profile or
                    alignment, not only switching)
                label (callable): the text shown for a name
            Returns:
                (QMenu): the menu that was popped up
        """
        menu = QMenu(segment)
        menu.aboutToHide.connect(menu.deleteLater)
        # the pill's pressed look exists exactly while its popup does
        segment.popupOpened()
        menu.aboutToHide.connect(segment.popupClosed)

        fm = menu.fontMetrics()
        current_act = None
        for name in names:
            # display middle-elided, act on the full value
            act = menu.addAction(fm.elidedText(label(name), Qt.ElideMiddle, 360))
            act.setCheckable(True)
            act.setChecked(name == current)
            if name == current:
                current_act = act
            # default argument, not a closure over the loop variable
            act.triggered.connect(lambda _checked=False, n=name: switch(n))

        if manage is not None:
            label, open_dialog = manage
            menu.addSeparator()
            menu.addAction(label, open_dialog)

        # Above the segment: the status bar is at the bottom of the window, so
        # a menu dropped below it would open off-screen. No height cap: QMenu's
        # exceeds-screen scrolling is the only scrolling it reliably has, and
        # sizeHint() ignores a maximum anyway, so the anchor bounds the hint by
        # the screen and lets popup() do its own clamping.
        # The same 2px lift the section popup gives itself
        # (SectionListPopup, status_readout.py): flush against the pill these
        # two menus read as crowded.
        top_left = segment.mapToGlobal(segment.rect().topLeft())
        screen_h = self.screen().availableGeometry().height()
        menu.popup(
            top_left
            - QPoint(0, min(menu.sizeHint().height(), screen_h) + self.PILL_MENU_GAP)
        )
        if current_act is not None:
            # after popup(), not before: activation set on an unshown menu is
            # not guaranteed to survive the show
            menu.setActiveAction(current_act)
        return menu

    def sectionJumpFromStatusBar(self):
        """Offer every section over the status bar's section segment.

        One popup, three requirements that a native QMenu cannot meet at
        once: the whole series scrollable, a compact height that always ends
        above the pill, and the look of the neighboring menus. So this is the
        field-over-list popup (SectionListPopup) restyled into a visual
        sibling of those menus. It owns its own window and focus, which also
        ends the keystroke fight an edit embedded in a QMenu loses to the
        menu's keyboard grab: typing lands in the jump field, plainly.
        Right-clicking the segment opens the classic dialog instead.
        """
        from PyReconstruct.modules.gui.main.status_readout import SectionListPopup

        numbers = sorted(self.series.sections.keys())
        segment = self.status_readout.section_segment

        popup = SectionListPopup(
            numbers, self.series.current_section,
            lambda n: self.changeSection(int(n)),
        )
        segment.popupOpened()
        popup.closed = segment.popupClosed
        # reachable for tests: offscreen platforms neither hold popup grabs
        # nor report Qt.Popup windows visible, so scanning cannot find it
        self._section_popup = popup
        popup.showAnchored(segment)
        return popup

    def quickSwitchAlignment(self):
        """Offer the series' alignments over the status bar's alignment segment.

        Enumerated from the current section's transforms rather than from
        `Series.alignments`, which raises when the sections disagree about
        which alignments exist -- an exception out of a mouse press is the
        worst place to learn that. `modifyAlignments` reads the same place.
        """
        return self.statusQuickSwitch(
            self.status_readout.alignment_segment,
            sorted(self.field.section.tforms.keys()),
            self.series.alignment,
            self.switchAlignmentFromStatusBar,
            manage=("New or edit alignments...", self.modifyAlignments),
        )

    def switchAlignmentFromStatusBar(self, alignment : str):
        """Switch alignment and repaint the readout."""
        self.changeAlignment(alignment)
        self.field.updateStatusBar()

    def syncPaletteToggles(self):
        """Point the View checkboxes at the palette's live visibility flags.

        Seeded state was not enough once a group could be hidden by
        right-clicking the widget itself: that path changes the flag without
        touching the menu, so the checkmarks disagreed.
        MousePalette.saveVisibilityState calls this after every visibility
        change, from either road, which is a push rather than a menu-open pull:
        connecting to a menu's aboutToShow was tried and is not viable here.
        The View attribute is not the menubar's View menu, and walking the live
        menubar for the real one invalidates the actions createMenuBar is still
        assigning.

        setChecked emits `toggled`, not `triggered`, and the handlers are on
        `triggered`, so this never re-fires a toggle.
        """
        palette = getattr(self, "mouse_palette", None)
        if palette is None:
            return
        for action_name, hidden in (
            ("togglepalette_act", palette.palette_hidden),
            ("toggleinc_act", palette.inc_hidden),
            ("togglebc_act", palette.bc_hidden),
            ("togglesb_act", palette.sb_hidden),
        ):
            action = getattr(self, action_name, None)
            if action is not None:
                action.setChecked(not hidden)

    def toggleLists(self):
        """Show or hide the docked lists (the Lists pill, View menu, or key)."""
        self.field.table_manager.toggleListsCollapsed()

    def quickSwitchBCProfile(self):
        """Offer the series' brightness/contrast profiles over its segment."""
        profiles = list(self.field.section.bc_profiles)
        return self.statusQuickSwitch(
            self.status_readout.bc_profile_segment,
            ordered_bc_profiles(profiles),
            self.series.bc_profile,
            self.switchBCProfileFromStatusBar,
            manage=("New or edit profiles...", self.changeBCProfiles),
            label=lambda name: bc_profile_label(name, profiles),
        )

    def switchBCProfileFromStatusBar(self, profile : str):
        """Switch brightness/contrast profile and repaint the readout."""
        chooseBCProfile(self, profile)
        self.field.updateStatusBar()

    def refreshAlignmentActions(self, alignments_before):
        """Refresh the alignment entries and their active checkmark.

        The "Series alignment" submenu and the one <name>_alignment_act per
        name are both built from series.alignments at createContextMenus()
        time, so an operation that adds or removes an alignment leaves the
        submenu listing the old set. A missing entry is the visible half of
        that; the other half is that changeAlignment() looks its actions up
        with a bare getattr on *both* the new and the current name, so once
        series.alignment names an alignment with no action, the next switch
        raises AttributeError from either route into it.

            Params:
                alignments_before (set): the alignment names as they were
                    before the operation
        """
        # conditional because the submenu is one of roughly 200 actions
        # createContextMenus() recreates, and an import does not always change
        # the names: a malformed transforms file is a no-op, and re-importing
        # the same file on the same day reuses the alignment name
        if set(self.series.alignments) != set(alignments_before):
            self.createContextMenus()
        else:
            # Reimporting can select an existing alignment without adding a name.
            for name in self.series.alignments:
                action = getattr(self, f"{name}_alignment_act")
                action.setChecked(name == self.series.alignment)

    def changeBCProfiles(self):
        """Open dialog to modify and change brightness/contrast profiles."""
        bc_profiles = list(self.field.section.bc_profiles.keys())

        response, confirmed = BCProfilesDialog(
            self,
            bc_profiles,
            self.series.bc_profile
        ).exec()
        if not confirmed:
            return
        
        profile_name, profiles_dict = response

        modified = False
        if profiles_dict:
            for k, v in profiles_dict.items():
                if k != v:
                    modified = True
                    break
            if modified:
                # not before the dialog: picking a profile reads no section
                # file, so it works while a section is held
                if refuseWhileHeld(self.field):
                    return
                self.saveAllData()
            if modified and profile_name is not None:
                # The profile picked with the edit ("" is a name; None is no
                # pick) is checked as the edit leaves the displayed section's
                # file, which Series.modifyBCProfiles edits, before anything
                # is written. The held section can differ from its file.
                section = self.field.section
                edit = Series.bcProfileEdit(profiles_dict, bc_profiles)
                try:
                    on_file = Series._fileBCProfiles(self.series, section.n)
                except (OSError, ValueError):
                    # the held values may not be the file's: check nothing
                    _notifyLiteral(
                        f"Section {section.n} could not be read to check the "
                        "selected profile. The changes in the dialog were not "
                        "applied. Try again."
                    )
                    return
                refusal = bcProfileRefusal(
                    self.series, section.n,
                    Series.editedBCProfiles(on_file, edit), profile_name,
                )
                if refusal:
                    _notifyLiteral(f"{refusal} The changes in the dialog were not applied.")
                    return
            if modified:
                # The dialog checked new names against this section only. A
                # name another section already has, or shows ("original" is
                # the "default" profile), would replace that section's values.
                occupied = self.series.takenBCProfileNames(
                    profiles_dict, bc_profiles, name_taken=bc_profile_name_taken,
                )
                if occupied:
                    # Before the message: a modal can open another series.
                    self.field.keepFileBCProfiles()
                    self.refuseBCProfileName(*occupied[0])
                    return
                # Applied before the reload: field.reload() refreshes the
                # brightness/contrast palette, which reads
                # field.section.brightness, which indexes bc_profiles by
                # series.bc_profile. Leaving the pointer on a renamed or deleted
                # profile until after the reload raised KeyError.
                new_profile = remappedBCProfile(self.series.bc_profile, profiles_dict)
                states = self.field.series_states
                undo_count = len(states.undos)
                shown = self.series.bc_profile
                try:
                    occupied = self.series.modifyBCProfiles(
                        profiles_dict,
                        series_states=states,
                    )
                except BaseException as error:
                    # A partial edit skips the reload below. Enable Undo
                    # and prompt to save the sections that did change,
                    # before the view is drawn again: a failure there must
                    # not leave the change unmarked, or replace this error.
                    # A failure before the first write leaves no new step.
                    if self.field.series_states is states:
                        written = len(states.undos) > undo_count
                        if written:
                            self.seriesModified()
                        try:
                            if self.series.bc_profile != shown:
                                # the written sections lost the displayed
                                # profile (Series.modifyBCProfiles)
                                self.field.changeBCProfile(self.series.bc_profile)
                            elif written:
                                # the displayed section kept the profile
                                # and the written ones lost it: blank
                                # their cells in the section list
                                self.field.table_manager.updateSectionBC()
                        except Exception as redraw_error:
                            error.add_note(
                                "Drawing the view again also failed: "
                                f"{redraw_error!r}"
                            )
                    raise
                # Assigned rather than switched through field.changeBCProfile:
                # that also reads the brightness, and field.section is still the
                # pre-dialog object carrying the old profile names until the
                # reload replaces it.
                self.series.bc_profile = new_profile
                self.field.reload()
                if occupied:
                    # a section file gained a new name after the check
                    self.field.keepFileBCProfiles()
                    self.refuseBCProfileName(occupied[0], None)
        
        chosen = profile_name is not None and chooseBCProfile(self, profile_name)
        if modified and not chosen:
            self.field.changeBCProfile(self.series.bc_profile)
            
    def refuseBCProfileName(self, snum : int, name):
        """Say a section already has a name the profile dialog gave a profile.

            Params:
                snum (int): the section
                name (str): the name, or None if the edit was made on the
                    other sections
        """
        if name is None:
            text = (
                f"Section {snum} already has a profile with a new name, "
                "so its profiles were not changed."
            )
        else:
            text = (
                f'Section {snum} already has a profile named "{name}", '
                "so the profiles were not changed."
            )
        QMessageBox.information(self, "Brightness/Contrast Profiles", text)

    def calibrateMag(self, trace_lengths : dict = None):
        """Calibrate the pixel size for the series.
        
            Params:
                trace_lengths (dict): the lengths of traces to calibrate
        """
        # reads every trace of the selected names, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()
        
        if trace_lengths is None:
            # gather trace names
            names = []
            for trace in self.field.section.selected_traces:
                if trace.name not in names:
                    names.append(trace.name)
            
            if len(names) == 0:
                notify("Please select traces for calibration.")
                return

            # prompt user for length of each trace name
            trace_lengths = {}
            for name in names:
                d, confirmed = QInputDialog.getText(
                    self,
                    "Trace Length",
                    f'Length of "{name}" in microns:'
                )
                if not confirmed:
                    return
                try:
                    d = float(d)
                except ValueError:
                    d = None
                # zero or less would move every point in the series onto the
                # origin or mirror it, and the change reaches every section
                if d is None or not math.isfinite(d) or d <= 0:
                    notify("The length must be a number greater than zero.")
                    return
                trace_lengths[name] = d
        
        self.field.calibrateMag(trace_lengths)
    
    def setSeriesMag(self):
        """Manually set (or view) the series magnification."""
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        response, confirmed = QInputDialog.getDouble(
            self, 
            "Set Magnification", 
            "Series magnification (microns per image pixel):",
            self.series.avg_mag,
            decimals=8,
            step = 0.001
        )
        if not confirmed:
            return
        if response <= 0:
            notify("Magnification cannot be less than or equal to zero.")
            return

        self.saveAllData()
        
        self.field.setMag(response)
    
    def modifyPointer(self, event=None):
        """Modify the pointer properties."""
        chosen = ChosenOptions(self.series)
        shown = chosen.read("pointer", "display_closest")
        s, t = tuple(shown["pointer"])
        structure = [
            ["Shape:"],
            [("radio", ("Rectangle", s=="rect"), ("Lasso", s=="lasso"))],
            ["Select:"],
            [("radio", ("All touched traces", t=="inc"), ("Only completed encircled traces", t=="exc"))],
            [("check", ("Display closest field item", shown["display_closest"]))]
        ]
        series, groups = self.series, self.series.object_groups.groups.copy()
        if groups:
            structure += [
                ["Shift+drag selects outside the area, from these object groups:"],
                [("multicombo", ["", *groups], list(self.field.chosenOutsideGroups()))]
            ]
        response, confirmed = QuickDialog.get(self, structure, "Pointer Settings")
        # another series can open while the window is up
        if not confirmed or self.series is not series:
            return
        
        s = "rect" if response[0][0][1] else "lasso"
        t = "inc" if response[1][0][1] else "exc"
        chosen.store({"pointer": [s, t], "display_closest": response[2][0][1]})
        if groups:
            self.field.outside_groups = {g: groups[g] for g in response[3]}
        self.seriesModified()
    
    def modifyGrid(self, event=None):
        """Modify the grid properties."""
        chosen = ChosenOptions(self.series)
        shown = chosen.read("grid", "sampling_frame_grid")
        response, confirmed = GridDialog(
            self,
            tuple(shown["grid"]),
            shown["sampling_frame_grid"]
        ).exec()
        if not confirmed:
            return
        
        grid_response, sf_grid = response
        chosen.store({"grid": grid_response, "sampling_frame_grid": sf_grid})
        self.seriesModified()
    
    def modifyKnife(self, event=None):
        """Modify the knife properties."""
        keys = ("knife_del_threshold", "roll_knife_average", "roll_knife_window",
                "knife_ignore_secondary_click")
        chosen = ChosenOptions(self.series)
        shown = chosen.read(*keys)
        structure = [
            [
                "Delete traces smaller than this percent:\n"
            ],
            [
                "% original trace:",
                ("float", shown["knife_del_threshold"], (0, 100))
            ],
            [
                "\nOptionally smooth while cutting:"
            ],
            [
                ("check", ("Smooth cuts", shown["roll_knife_average"])),
                ("int", shown["roll_knife_window"])
            ],
            [
                "\nWhile a cut is being drawn:"
            ],
            [
                (
                    "check",
                    (
                        "Ignore the other mouse buttons",
                        shown["knife_ignore_secondary_click"]
                    )
                )
            ]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Knife")
        if not confirmed:
            return

        chosen.store(dict(zip(keys, (
            response[0], response[1][0][1], response[2], response[3][0][1]
        ))))

        self.seriesModified()
    
    def resetTracePalette(self):
        """Reset the trace palette to default traces."""
        self.mouse_palette.resetPalette()
        self.saveAllData()
        self.seriesModified()
    
    def setZarrLayer(self, zarr_dir=None):
        """Set a zarr layer."""
        if not zarr_dir:
            zarr_dir = FileDialog.get(
                "dir",
                self,
                "Select overlay zarr",
            )
            if not zarr_dir: return

        self.series.zarr_overlay_fp = zarr_dir
        self.series.zarr_overlay_group = None

        groups = []
        for g in os.listdir(zarr_dir):
            if os.path.isdir(os.path.join(zarr_dir, g)):
                groups.append(g)

        # the previous palette comes down first: without this its widgets
        # stayed visible on top of the new ones, and its combobox was still
        # wired to setLayerGroup, writing an OLD zarr's group name against
        # the NEW zarr's filepath (found 2026-08-28)
        if getattr(self, "zarr_palette", None):
            self.zarr_palette.close()
        self.zarr_palette = ZarrPalette(groups, self)
    
    def setLayerGroup(self, group_name):
        """Set the specific group displayed in the zarr layer."""
        if not group_name:
            group_name = None
        if self.zarr_palette.cb.currentText != group_name:
            self.zarr_palette.cb.setCurrentText(group_name)
        self.series.zarr_overlay_group = group_name
        # a labels layer with a chunk grid import refuses reads nothing, so it
        # draws nothing (see ZarrLayer.loadZarrData): say why. It stays the
        # overlay's group, so importing from the overlay refuses it too
        self.field.createZarrLayer()
        self.field.generateView()
        layer = self.field.zarr_layer
        if layer is not None and layer.problem:
            _notifyLabelProblem(layer.problem)
    
    def removeZarrLayer(self):
        """Remove an existing zarr layer."""
        self.series.zarr_overlay_fp = None
        self.series.zarr_overlay_group = None
        if self.zarr_palette:
            self.zarr_palette.close()
        self.field.createZarrLayer()
        self.field.generateView()

    def exportToZarr(self):
        """Export series as a neuroglancer-compatible zarr."""

        all_sections = sorted(list(self.series.sections.keys()))

        ## Get options from user
        
        # default to the second section when there is one, else the only section
        default_start = all_sections[1] if len(all_sections) > 1 else all_sections[0]
        bc_profile = self.series.bc_profile
        bc_shown = bc_profile_label(bc_profile, self.field.section.bc_profiles)
        structure = [
            ["From section", ("int", default_start),
             "to section", ("int", all_sections[-1]), " "],
            ["Group padding (px):", ("int", 50)],
            ["Groups:"],
            [("multicombo", self.series.object_groups.getGroupList(), None)],
            [("check", ("Export all tissue", True))],
            [("check", (f"Apply brightness/contrast ({bc_shown})", False))],
        ]
        
        response, confirmed = QuickDialog.get(self, structure, "Create Neuroglancer Zarr", spacing=10)

        if not confirmed: return
        
        start, end, padding = response[0:3]
        # a LIST, end to end: joining with spaces and re-splitting later cut
        # a group named "dendrite 1" into two arguments, and the exported
        # zarr silently omitted it (found 2026-08-28)
        groups = list(response[3])
        max_tissue = response[4][0][1]
        apply_bc = response[5][0][1]

        ## Ask for save location

        ser_name = self.series.name

        output = FileDialog.get(
            "save",
            self,
            "Save as zarr",
            filter="*.zarr",
            file_name=f"{ser_name}-ng-export.zarr"
        )
        
        if not output: return

        # the converter reads the saved series file, so it sees the
        # profile, traces and alignment the field shows only once saved
        if self.saveToJser() == "cancel":
            return

        if max_tissue:

            args = {
                
                "--groups"        : groups,
                "--start_section" : start,
                "--end_section"   : end,
                "--padding"       : padding,
                "--max_tissue"    : max_tissue,
                "--output"        : output
                
            }
            
        else:

            args = {
                
                "--start_section" : start,
                "--end_section"   : end,
                "--padding"       : padding,
                "--output"        : output,
                "--groups"        : groups,
                
            }

        zarr_converter = Path(assets_dir) / "scripts/start_process.py"
        launch_prefix = script_launch_prefix()
        
        convert_cmd = launch_prefix + [
            str(zarr_converter.absolute()),
            "create_ng_zarr",
            self.series.jser_fp
        ]

        if apply_bc:
            # one literal argument: a profile name can hold spaces or start with -
            convert_cmd.append(f"--bc_profile={bc_profile}")

        for argname, arg in args.items():
            if arg or arg == 0:
                if type(arg) is bool:
                    convert_cmd.append(argname)
                else:

                    if argname == "--output":

                        convert_cmd += [
                            "--output",
                            str(arg)
                        ]

                    elif isinstance(arg, (list, tuple)):

                        # one literal argv element per value: group names
                        # carry spaces, and a re-split destroyed them
                        convert_cmd += [argname] + [str(a) for a in arg]

                    else:

                        convert_cmd += [argname] + str(arg).split()

        # pass argv as a list on every platform -- never through a shell, so
        # paths read from the series file stay single literal arguments
        if os.name == 'nt':

            subprocess.Popen(
                convert_cmd,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

        else:

            subprocess.Popen(convert_cmd, stdout=None, stderr=None)
    
    # AUTOSEG FUNCTIONS TEMPORARILY REMOVED

    # def train(self, retrain=False):
    #     """Train an autosegmentation model."""
    #     self.saveAllData()
    #     self.removeZarrLayer()

    #     model_paths = {"a":{"b":"a/b/m.py"}}

    #     opts = self.series.options["autoseg"]

    #     response, confirmed = TrainDialog(self, self.series, model_paths, opts, retrain).exec()
    #     if not confirmed: return
        
    #     (data_fp, iterations, save_every, group, model_path, cdir, \
    #      pre_cache, min_masked, downsample) = response

    #     training_opts = {
    #         'zarr_current': data_fp,
    #         'iters': iterations,
    #         'save_every': save_every,
    #         'group': group,
    #         'model_path': model_path,
    #         'checkpts_dir': cdir,
    #         'pre_cache': pre_cache,
    #         'min_masked': min_masked,
    #         'downsample_bool': downsample
    #     }

    #     for k, v in training_opts.items():
    #         opts[k] = v
    #     self.seriesModified(True)

    #     print("Exporting labels to zarr directory...")
        
    #     if retrain:
    #         group_name = f"labels_{self.series.getRecentSegGroup()}_keep"
    #         seriesToLabels(self.series, data_fp)
            
    #     else:
    #         group_name = f"labels_{group}"
    #         seriesToLabels(self.series, data_fp, group)

    #     print("Zarr directory updated with labels!")

    #     if retrain:
    #         self.field.reload()
    #         self.field.table_manager.refresh()

    #     print("Starting training....")

    #     print("Importing training modules...")

    #     from autoseg import train, make_mask, model_paths

    #     make_mask(data_fp, group_name)
        
    #     sources = [{
    #         "raw" : (data_fp, "raw"),
    #         "labels" : (data_fp, group_name),
    #         "unlabelled" : (data_fp, "unlabelled")
    #     }]

    #     train(
    #         iterations=iterations,
    #         save_every=save_every,
    #         sources=sources,
    #         model_path=model_path,
    #         pre_cache=pre_cache,
    #         min_masked=min_masked,
    #         downsample=downsample,
    #         checkpoint_basename=os.path.join(cdir, "model")  # where existing checkpoints
    #     )

    #     print("Done training!")
    
    # def markKeep(self):
    #     """Add the selected trace to the most recent "keep" segmentation group."""
    #     keep_tag = f"{self.series.getRecentSegGroup()}_keep"
    #     for trace in self.field.section.selected_traces:
    #         trace.addTag(keep_tag)
    #     # deselect traces and hide
    #     self.field.hideTraces()
    #     self.field.deselectAllTraces()

    # def predict(self, data_fp : str = None):
    #     """Run predictons.
        
    #         Params:
    #             data_fp (str): the filepath for the zarr
    #     """
    #     self.saveAllData()
    #     self.removeZarrLayer()

    #     print("Importing models...")
        
    #     from autoseg import predict, model_paths
    #     # model_paths = {"a":{"b":"a/b/m.py"}}

    #     opts = self.series.options["autoseg"]

    #     response, dialog_confirmed = PredictDialog(self, model_paths, opts).exec()

    #     if not dialog_confirmed: return

    #     data_fp, model_path, cp_path, write_opts, increase, downsample, full_out_roi = response

    #     predict_opts = {
    #         'zarr_current': data_fp,
    #         'model_path': model_path,
    #         'checkpts_dir': os.path.dirname(cp_path),
    #         'write': write_opts,
    #         'increase': increase,
    #         'downsample_bool': downsample,
    #         'full_out_roi': full_out_roi
    #     }

    #     for k, v in predict_opts.items():
    #         opts[k] = v
    #     self.seriesModified(True)
                
    #     print("Running predictions...")

    #     zarr_datasets = predict(
    #         sources=[(data_fp, "raw")],
    #         out_file=data_fp,
    #         checkpoint_path=cp_path,
    #         model_path=model_path,
    #         write=write_opts,
    #         increase=increase,
    #         downsample=downsample,
    #         full_out_roi=full_out_roi
    #     )

    #     # display the affinities
    #     self.setZarrLayer(data_fp)
    #     for zg in os.listdir(data_fp):
    #         if zg.startswith("pred_affs"):
    #             self.setLayerGroup(zg)
    #             break

    #     print("Predictions done.")
        
    # def segment(self, data_fp : str = None):
    #     """Run an autosegmentation.
        
    #         Params:
    #             data_fp (str): the filepath for the zarr
    #     """
    #     self.saveAllData()
    #     self.removeZarrLayer()

    #     print("Importing modules...")
        
    #     from autoseg import hierarchical

    #     opts = self.series.options["autoseg"]

    #     response, dialog_confirmed = SegmentDialog(self, opts).exec()

    #     if not dialog_confirmed: return

    #     data_fp, thresholds, downsample, norm_preds, min_seed, merge_fun = response

    #     segment_opts = {
    #         "zarr_current": data_fp,
    #         "thresholds": thresholds,
    #         "downsample_int": downsample,
    #         "norm_preds": norm_preds,
    #         "min_seed": min_seed,
    #         "merge_fun": merge_fun
    #     }

    #     for k, v in segment_opts.items():
    #         opts[k] = v
    #     self.seriesModified(True)

    #     print("Running hierarchical...")

    #     dataset = None
    #     for d in os.listdir(data_fp):
    #         if "affs" in d:
    #             dataset = d
    #             break

    #     print("Segmentation started...")
            
    #     hierarchical.run(
    #         data_fp,
    #         dataset,
    #         thresholds=list(sorted(thresholds)),
    #         normalize_preds=norm_preds,
    #         min_seed_distance=min_seed,
    #         merge_function=merge_fun
    #     )

    #     print("Segmentation done.")

    #     # display the segmetnation
    #     self.setZarrLayer(data_fp)
    #     for zg in os.listdir(data_fp):
    #         if zg.startswith("seg"):
    #             self.setLayerGroup(zg)
    #             break
    
    @_seriesTransition
    def importLabels(self, all=False):
        """Import labels from the interactive zarr overlay into the series.

            Params:
                all (bool): True to import every label in the overlay group
                    (the "Import Contours" palette button); False (the
                    right-click "Import labels") to import only the currently
                    selected label ids.
        """
        if not self.field.zarr_layer or not self.field.zarr_layer.is_labels:
            return

        if refuseWhileHeld(self.field):
            return

        # get necessary data
        data_fp = self.series.zarr_overlay_fp
        group_name = self.series.zarr_overlay_group

        labels = None if all else self.field.zarr_layer.selected_ids

        problem = label_import_problem(data_fp, group_name)
        if problem:
            _notifyLabelProblem(problem)
            return

        # the import rewrites the section files and the field then reloads
        # from them, so an edit not yet written there has to be written first
        self.saveAllData()

        imported = _importLabels(self, written := [], data_fp, group_name, labels)
        self.field.reload()
        self.removeZarrLayer()
        self.field.table_manager.refresh()
        if written:
            _showImportedGroups(self)

        if imported:  # a failure already showed its error window
            _notifyImported(self, written, "Labels imported successfully.")

    def shuffleAutosegColors(self):
        """Re-roll the autoseg import color arrangement and refresh the preview.

        Backs the "Shuffle colors" button on the zarr import overlay. Picks a
        new color seed (guaranteed to produce a different arrangement) and
        regenerates the field view, which re-reads the seed and recolors the
        label overlay in place -- so the user sees the new colors immediately
        and the eventual import bakes in exactly those colors. Only the live
        preview and future imports are affected; traces imported earlier keep
        their already-assigned colors.
        """
        from PyReconstruct.modules.backend.autoseg.palette import next_shuffle_seed

        current = self.series.getOption("autoseg_color_seed") or 0
        palette = self.series.getOption("autoseg_color_palette") or None
        # Enforce the "always reshuffles" guarantee over the labels actually
        # visible on this section, not a fixed 1..63 range: with only a few
        # labels on screen a new seed could recolor ids the user can't see and
        # leave the visible ones unchanged (a no-op click). Fall back to the
        # default range when the overlay can't supply present ids.
        zarr_layer = self.field.zarr_layer
        present_ids = zarr_layer.getPresentIds() if zarr_layer else None
        with user_action():
            self.series.setOption(
                "autoseg_color_seed",
                next_shuffle_seed(current, palette, ids=present_ids)
            )
        self.field.generateView()

    def mergeLabels(self):
        """Merge the selected labels in the interactive zarr overlay."""
        if not self.field.zarr_layer:
            return

        self.field.zarr_layer.mergeLabels()
        self.field.generateView()

    def editSelectedAttributes(self):
        """Top-level field-menu shortcut: open the primary "Edit ...
        attributes..." dialog for the current selection.

        Routes to the trace dialog when traces are selected and to the z-trace
        dialog when z-traces are selected -- the same handlers the entity
        submenus use. checkActions only enables the triggering action when
        exactly one of those is selected, so no mixed/empty case reaches here;
        the guards below are belt-and-suspenders.
        """
        field_section = self.field.section
        if field_section.selected_traces:
            self.field.traceDialog()
        elif field_section.selected_ztraces:
            self.field.editZtraceAttributes()


    def hideSeriesTraces(self, hidden=True):
        """Hide or unhide all traces in the entire series.
        
            Params:
                hidden (bool) True if traces will be hidden
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()
        self.series.hideAllTraces(hidden)
        self.field.reload()
    
    def exportLog(self):
        """Export complete log history"""

        pass

    def offloadLog(self):
        """Offload log history to external file for storage."""

        ## Notify user
        note_offloading = (
            f"Log creation in PyReconstruct is still a work in progress. Series with extensive "
            f"log history may become very large. You can reduce series size in some cases by "
            f"offloading and saving log history externally as a CSV file. \n\nClick OK to select "
            f"where to save the log CSV."
        )

        confirm = notifyConfirm(note_offloading)

        if not confirm:
            return

        ## Get filepath

        path_check_ok = False

        while not path_check_ok:

            output_fp = FileDialog.get("save", self, "Save data as CSV file", "*.csv", "log_export.csv")
            if not output_fp:

                return

            elif Path(output_fp).exists():

                notify(
                    f"To prevent accidentally overwriting previously offloaded logs, "
                    f"please provide a filename that does not yet exist."
                )

            else:

                path_check_ok = True

        ## Query for age of exported existing data

        structure = [
            ["Export history older than x days: ", ("int", 10)],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Export log history")
        
        if not confirmed:
            return

        days = response[0]

        ## Export for external storage

        LogSet.exportLogHistory(self.series.hidden_dir, output_fp, days)
        self.series.addLog(None, None, f"Offloaded log to {output_fp}")

        notify(
            f"Log offloaded to external CSV file.\n\n"
            f"Be sure to save offloaded log data in a safe place."
        )

        return None

    def setFindZoom(self):
        """Set the magnification for find contour."""
        z, confirmed = QInputDialog.getInt(
            self,
            "Find Contour Zoom",
            "Enter the find contour zoom (0-100):",
            value=self.series.getOption("find_zoom"),
            minValue=0,
            maxValue=100
        )
        if not confirmed:
            return

        with user_action():
            self.series.setOption("find_zoom", z)
    
    def reviewDuplicateTraces(self):
        """Find duplicate traces and open them for review.

        One scan finds overlapping traces whether their names match or not,
        one row per structure however many times it was traced. The list
        asks which name to keep in each row and changes nothing until the
        user combines; combining is one undoable step per press.
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()

        structure = [
            ["Overlap threshold:", ("float", 0.95, (0, 1))],
            [("check", ("check locked traces", False))]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Duplicates")
        if not confirmed:
            return
        threshold = response[0]
        include_locked = response[1][0][1]

        series = self.series
        try:
            groups = series.findDuplicateTraces(threshold, include_locked)
        except SeriesClosedError:
            # a .jser opened from the Finder at an earlier progress update:
            # the scan only reads, so stopping it loses nothing
            return
        if self.series is not series:
            # the same at the scan's last progress update: the rows name the
            # series left (see _closeCleanupLists)
            return
        if not groups:
            notify("No duplicate traces found at that overlap threshold.")
            return

        self.duplicate_traces_dialog = DuplicateTracesDialog(
            self,
            groups,
            navigate=self.field.focusMalformedContour,
            combine=self.field.combineDuplicateTraces,
        )
        self.duplicate_traces_dialog.show()

    def removePixelDustTraces(self):
        """Find tiny "pixel-dust" traces and remove them through a review list.

        Scans the series for small closed traces at or below a user-chosen area
        threshold in PIXELS (px^2), then opens a reviewable list: nothing is
        removed until the user inspects the candidates, deselects any to keep,
        and deletes. The pixel threshold is turned into a physical (um^2) cutoff
        per section using that section's magnification, so "pixel dust" means
        "smaller than N pixels on its own image" regardless of section scale.
        Deletion is a single undoable operation (see deleteMalformedContours).
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()

        # Default 10 px^2: a stray speck of a few pixels (up to roughly a 3x3
        # blob) is the target, small enough to leave genuine fine structures
        # alone. Adjustable below. The label import skips specks at the same
        # default (Series.PIXEL_DUST_DEFAULT_PX).
        structure = [
            ["Maximum trace area (pixels, px^2):",
             ("float", self.series.PIXEL_DUST_DEFAULT_PX)],
        ]
        response, confirmed = QuickDialog.get(
            self, structure, "Remove pixel-dust traces"
        )
        if not confirmed:
            return
        threshold = response[0]
        if threshold is None or threshold <= 0:
            notify("Please enter a pixel area threshold greater than zero.")
            return

        # locked objects are always left alone: the review-list delete path
        # (deleteMalformedContours) refuses locked objects, so surfacing them
        # here would be a dead end. Empty-trace removal skips locked the same way.
        series = self.series
        try:
            candidates = series.findPixelDustTraces(threshold)
        except SeriesClosedError:
            # a .jser opened from the Finder at an earlier progress update:
            # the scan only reads, so stopping it loses nothing
            return
        if self.series is not series:
            # the same at the scan's last progress update: the rows name the
            # series left (see _closeCleanupLists)
            return
        if not candidates:
            notify("No pixel-dust traces found at or below that pixel area.")
            return

        # reviewable list: the user confirms/deselects before anything is deleted
        self.pixel_dust_dialog = PixelDustDialog(
            self,
            candidates,
            navigate=self.field.focusMalformedContour,
            delete=self.field.deleteMalformedContours,
        )
        self.pixel_dust_dialog.show()

    def repairSelfCrossingTraces(self):
        """Find and repair closed traces whose outline crosses itself.

        The safe ones (a tiny crossing artifact beside one real loop) are
        repaired in one undoable pass; a genuine figure 8 with two real loops
        is skipped and named, because only the scissors should decide which
        loop lives. Locked objects are left alone, like the other clean-ups.
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()


        from PyReconstruct.modules.gui.utils import undo_chord

        series = self.series
        try:
            candidates = series.findSelfCrossingTraces()
        except SeriesClosedError:
            # a .jser opened from the Finder at an earlier progress update:
            # the scan only reads, so stopping it loses nothing
            return
        if self.series is not series:
            # the same at the scan's last progress update: the records name
            # the series left (see _closeCleanupLists)
            return
        if not candidates:
            notify("No self-crossing traces found.")
            return

        safe = [r for r in candidates if r["repairable"]]
        looped = [r for r in candidates if not r["repairable"]]

        if safe:
            noun = "trace" if len(safe) == 1 else "traces"
            prompt = (
                f"Repair {len(safe)} self-crossing {noun}? The tiny crossing "
                "is removed and the trace's real outline is kept.\n"
                f"This can be undone ({undo_chord()})."
            )
            if looped:
                skipped_noun = "trace needs" if len(looped) == 1 else "traces need"
                prompt += (
                    f"\n\n{len(looped)} more {skipped_noun} the scissors; "
                    "a review list opens after."
                )
            confirmed = notifyConfirm(prompt, yn=True)
            if self.series is not series:
                # a .jser opened from the Finder during the confirmation:
                # the records name the series left (see _closeCleanupLists)
                return
            if confirmed:
                repaired = self.field.repairSelfCrossingContours(safe)
                if self.series is not series:
                    # the same at the repair's last progress update
                    return
                if repaired:
                    # a summary window with copy and save-as-CSV, not a
                    # message: a lab keeps a record of what the bulk pass
                    # touched
                    from PyReconstruct.modules.gui.dialog.malformed_contours import (
                        RepairedCrossingsDialog,
                    )
                    self.repaired_crossings_dialog = RepairedCrossingsDialog(
                        self,
                        repaired,
                        navigate=self.field.focusMalformedContour,
                    )
                    self.repaired_crossings_dialog.show()

        if looped:
            # a modeless review list, not a message: the user works the field
            # with the scissors while it stays open, and can copy the whole
            # set out
            from PyReconstruct.modules.gui.dialog.malformed_contours import (
                SkippedCrossingsDialog,
            )
            self.skipped_crossings_dialog = SkippedCrossingsDialog(
                self,
                looped,
                navigate=self.field.focusMalformedContour,
            )
            self.skipped_crossings_dialog.show()

    def removeEmptyTraces(self):
        """Find and remove empty / degenerate traces (no meaningful geometry).

        These are unambiguous (no points, zero-area closed traces, or zero-length
        open traces), so they are removed after a single count-stating
        confirmation rather than a review list. Locked objects are left alone.
        Removal is one undoable operation.
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        self.saveAllData()

        series = self.series
        try:
            candidates = series.findEmptyTraces(include_locked=False)
        except SeriesClosedError:
            # a .jser opened from the Finder at an earlier progress update:
            # the scan only reads, so stopping it loses nothing
            return
        if self.series is not series:
            # the same at the scan's last progress update: the records name
            # the series left (see _closeCleanupLists)
            return
        if not candidates:
            notify("No empty traces found.")
            return

        from PyReconstruct.modules.gui.utils import undo_chord

        count = len(candidates)
        noun = "empty trace" if count == 1 else "empty traces"
        if not notifyConfirm(
            f"Remove {count} {noun} from the series?\n\n"
            f"This can be undone ({undo_chord()}).",
            yn=True,
        ) or self.series is not series:
            # a .jser opened from the Finder during the confirmation: the
            # records name the series left (see _closeCleanupLists)
            return

        deleted = self.field.deleteMalformedContours(candidates)
        if deleted:
            notify(f"Removed {len(deleted)} {noun}.")

    def addTo3D(self, names, ztraces=False):
        """Generate the 3D view for a list of objects.
        
            Params:
                obj_names (list): a list of object names
        """
        self.saveAllData()

        if not self.viewer or self.viewer.is_closed:

            from PyReconstruct.modules.gui.popup import CustomPlotter
            self.viewer = CustomPlotter(self, names, ztraces)
            
        else:
            
            if ztraces:
                self.viewer.addToScene([], names)
            elif refuseMeshesWhileHeld(self.field, names):
                return
            else:
                self.viewer.addToScene(names, [])
        
        # the add was refused with no 3D window open, or the window was
        # closed while the meshes were built
        if self.viewer.is_closed:
            return
        self.viewer.activateWindow()
        
    def removeFrom3D(self, obj_names: list, ztraces: Union[List, None]=None):
        """Remove objects from 3D viewer.
        
            Params:
                obj_names (list): a list of object names
        """
        self.saveAllData()
        
        if not self.viewer or self.viewer.is_closed:
            return
        
        if ztraces:
            
            self.viewer.removeObjects(None, ztraces)
            
        else:
            
            self.viewer.removeObjects(obj_names, None)

        self.viewer.activateWindow()

    def exportAs3D(self, obj_names, export_type, ztraces=False):
        """Export 3D objects."""
        self.saveAllData()
        export_dir = FileDialog.get(
                "dir",
                self,
                "Select folder to export objects to",
            )
        if not export_dir: return
        from PyReconstruct.modules.backend.volume import export3DObjects
        export3DObjects(self.series, obj_names, export_dir, export_type)

    def export3DData(self, obj_names):
        """Export the surface area and volume of objects as CSV."""
        
        notify(
            "A Surface object's volume is each closed trace's area × its section's thickness, "
            "like the Volume in the Object list. Open traces add nothing. Its surface area is "
            "measured on the 3D mesh, so check the mesh first. Spheres objects use their trace "
            "radii.\n\n"
            "Surface volumes exported by earlier versions came from the mesh. Export them again "
            "before comparing volumes.\n\n"
            "Click OK to choose where to save the CSV."
        )
        
        self.saveAllData()
        
        output_fp = FileDialog.get(
            "save", self, "Save data as CSV file", "*.csv", "mesh_data.csv"
        )
        if not output_fp: return

        from PyReconstruct.modules.backend.volume import export3DData
        export3DData(self.series, obj_names, output_fp)
    
    def toggleCuration(self):
        """Quick shortcut to toggle curation on/off for the tables."""
        self.field.table_manager.toggleCuration()
    
    def backspace(self):
        """Called when backspace is pressed."""
        # use table if focused; otherwise, use field
        w = self.getFocusWidget()
        if w: w.backspace()
    
    def copy(self):
        """Called when Ctrl+C is pressed."""
        w = self.getFocusWidget()
        if w: w.copy()

    def selectAll(self):
        """Called when Ctrl+A is pressed.

        Routed by focus, the same rule backspace() and copy() follow: a focused
        data list selects its own rows, the field selects the traces on the
        section.

        Before this, selectall_act was wired straight to field.selectAllTraces.
        Every list is a dock INSIDE this window, so that action's default
        WindowShortcut scope claimed Ctrl+A for the whole window and consumed it
        before the focused list's view ever saw the key -- pressing it over the
        object list selected traces in the field. Dispatching here fixes that
        while keeping exactly ONE claimant on the sequence, which is what the
        ambiguity guards require: a second, list-scoped Ctrl+A action would make
        Qt fire neither (see tests/test_invert_selection_shortcut.py, and the
        is_in_field=False note in gui/table/object.py).

        Dispatched by an explicit branch rather than a shared method name (as
        copy() uses) because the two surfaces do different things to different
        data, and the field's method is named for what it selects. An alias
        would put two names on one operation to serve the dispatcher alone.

        `else` rather than `elif w`: getFocusWidget returns a focused DataTable
        or falls back to the field, and a QWidget defines neither __bool__ nor
        __len__, so there is no falsy third case to guard for. (copy() and
        backspace() carry that vestigial guard; it is not copied here.)
        """
        w = self.getFocusWidget()
        if w is self.field:
            self.field.selectAllTraces()
        else:
            w.selectAll()

    def smoothSelection(self):
        """One key for both smooths, routed by focus (see selectAll).

        Over the object list, the selected objects are smoothed whole
        (object_function also covers the no-focus case by taking the objects
        owning the selected traces); everywhere else the selected traces on
        this section are smoothed. One dispatcher keeps exactly one claimant
        on the key, which is what the ambiguity guards require.
        """
        w = self.getFocusWidget()
        if isinstance(w, ObjectTableWidget):
            self.field.smoothObject()
        else:
            self.field.smoothTraces()

    def deselectAll(self):
        """Called when Ctrl+D is pressed. Focus-routed -- see selectAll."""
        w = self.getFocusWidget()
        if w is self.field:
            self.field.deselectAllTraces()
        else:
            w.deselectAll()

    def invertSelection(self):
        """Called by invertselection_act's key. Focus-routed -- see selectAll.

        (Named by act rather than by sequence because
        test_invert_selection_shortcut scans these sources for the literal key,
        to catch a second action hardcoding it.)

        Every list already offers "Invert selection" on its context menu, so the
        key now reaches the command the focused surface already advertises.
        """
        w = self.getFocusWidget()
        if w is self.field:
            self.field.invertTraceSelection()
        else:
            w.invertSelection()

    def undo(self, redo=False):
        """Perform an undo/redo action.
        
            Params:
                redo (bool): True if redo should be performed
        """
        # an ROI box drag ends here with the box as it was: with the trace
        # layer hidden, and on a series-wide undo, nothing below reaches
        # endPendingEvents, and the release would resize the box
        self.field.cancelRoiBoxDrag()

        # Undo finishes an open scissors cut, so the cut is what it takes back
        # and Redo can bring it back. Left to the save below, the cut would be
        # backed out with no undo state, and this Undo would take the edit
        # made before it. First, because the finished cut is the newest step.
        if not redo and self.field.hide_trace_layer:
            # With the trace layer hidden, newTrace refuses the finished cut,
            # so finishing would only put the trace back with a state that
            # changes nothing, end the redo, and leave undoState (which does
            # nothing while hidden) to skip it. The cut is backed out with no
            # state instead, and that is the whole Undo, as taking back the
            # finished cut is with traces shown.
            if self.field.cancelOpenScissorsCut():
                return
        elif not redo:
            self.field.finishOpenScissorsCut()

        # The step and how far it reaches are settled here, before a Redo
        # backs a cut out, anything is saved or any step is taken: a refusal
        # or a Cancel leaves an open cut open. A held copy takes no step, and
        # a series-wide step reads the field's two copies again, so the one
        # kept counts for it too (refuseWhileHeld).
        states = self.field.series_states
        can_3D, can_2D, linked = states.canUndo(redo=redo)
        if not (can_3D or can_2D) or field_widget_2_trace.refuseHeldSection(self.field):
            return
        if can_3D and can_2D and linked:
            scope = linkedUndoNotify(redo=redo)
        elif can_3D and (not can_2D or states.favor3D(redo=redo)):
            scope = "all"
        else:
            scope = "section"
        if scope == "cancel" or (scope == "all" and refuseWhileHeld(self.field)):
            return

        # Redo backs an open cut out: finishing it would be a new edit, and a
        # new edit ends every redo, the one asked for included.
        if redo:
            self.field.cancelOpenScissorsCut()
        self.saveAllData()
        if scope == "all":
            # FieldWidget.seriesUndo() is this same sequence; it had no callers
            # and had already drifted from the copy here, which is how the
            # alignment submenu refresh came to be missing from the path the
            # user actually reaches
            self.field.seriesUndo(redo)
        else:
            self.field.undoState(redo)
            # a 2D undo/redo changes data relative to the last save without
            # passing through saveState() -- mark the series dirty so
            # saveAllData() persists it and closing prompts to save
            # (seriesUndo covers this via field.reload())
            self.seriesModified(True)

    def pasteAttributesToPalette(self, use_shape=False):
        """Paste the attributes from the first clipboard trace to the selected palette button."""
        
        if self.field.focus_mode:
            return
        
        if not self.field.clipboard and not self.field.section.selected_traces:
            return
        
        elif not self.field.clipboard:
            trace = self.field.section.selected_traces[0]
            
        else:
            trace = self.field.clipboard[0]
            
        self.mouse_palette.pasteAttributesToButton(trace, use_shape)
    
    def displayShortcuts(self):
        """Display the shortcuts."""
        dialog = ShortcutsDialog(self, self.series)
        response, confirmed = dialog.exec()
        if not confirmed:
            return
        
        self.resetShortcuts(response, dialog.chosen)

    def openWebsite(self, site):
        """Open website in user's browser."""
        webbrowser.open(site)

    def openIssueForm(self, form_url):
        """Open a GitHub issue form with the setup field already filled in.

        Help > Report issues (GitHub) > "Report a bug..." / "Request a
        feature...". The form's "About your setup" field receives the same
        version/OS/Python lines as the diagnostic report, so the filer does
        not have to look them up or paste them.
        """
        from PyReconstruct.modules.backend.func.error_report import prefilled_issue_url
        self.openWebsite(prefilled_issue_url(form_url))

    def copyCommit(self):
        """Copy current commit or repo."""
        clipboard = QApplication.clipboard()
        clipboard.setText(repo_info["commit"])

    def openOtherFlavorPage(self):
        """Open the download page for the other build (Help menu).

        The stable app points at the newest nightly, the Dev app at the
        newest stable; the URL is resolved by the updater at click time so it
        never goes stale.
        """
        from PyReconstruct.modules.backend.updater import other_flavor_url
        self.openWebsite(other_flavor_url())

    def checkForUpdates(self):
        """Manual update check (Help -> Check for updates).

        Frozen builds query GitHub Releases off the GUI thread, then present the
        UpdateDialog (the download + verify happen there). Source/pip installs
        reuse the cli pip+git path. The AppImage and the install.sh venv
        (``REINSTALL_KINDS``) read the same feed but only name the command
        that updates them; see ``_onReinstallCheck``.
        """
        if self._updater_pool is not None:
            notify("An update is already in progress.")
            return
        kind = install_kind()
        if kind == "source":
            self._updateFromSource()
            return
        channel = pinned_channel()
        progbar = getProgbar("Checking for updates…", cancel=False, maximum=0)
        if kind in REINSTALL_KINDS:
            self._runUpdateCheck(
                channel,
                on_result=lambda info: (progbar.close(), self._onReinstallCheck(info, channel, manual=True)),
                on_error=lambda exc: (progbar.close(), notify(f"Could not check for updates:\n{exc}")),
                kind=kind,
            )
            return
        self._runUpdateCheck(
            channel,
            on_result=lambda info: (progbar.close(), self._onCheckResult(info, channel, manual=True)),
            on_error=lambda exc: (progbar.close(), notify(f"Could not check for updates:\n{exc}")),
        )

    def _runUpdateCheck(self, channel, on_result, on_error, kind=None):
        """Resolve the available update off the GUI thread, then dispatch.

        ``kind`` is set for an install in ``REINSTALL_KINDS``: the check then
        reads the release feed for the command to show and downloads nothing.
        """
        pool = ThreadPool()
        self._updater_pool = pool
        if kind in REINSTALL_KINDS:
            worker = pool.createWorker(lambda: check_for_reinstall(channel, kind))
        else:
            worker = pool.createWorker(lambda: check_for_update(channel))

        def _done(info):
            self._updater_pool = None
            on_result(info)

        def _err(err):
            self._updater_pool = None
            exc = err[1] if isinstance(err, (tuple, list)) and len(err) >= 2 else err
            on_error(exc)

        worker.signals.result.connect(_done)
        worker.signals.error.connect(_err)
        pool.start(worker)

    def _onCheckResult(self, info, channel, manual):
        """Open the update dialog (or, for a manual check, report status).

        ``asset is None`` is the strict feed saying "nothing to offer": no
        release on this build's channel (a Dev app before the first nightly is
        published), or none with an installer for this platform and flavor. It
        is not a failure, so it never reaches an error dialog; the background
        check stays silent and the manual check says which of the two it was.
        """
        if info["asset"] is None:
            name = self._noteNothingToOffer(info, channel)
            if manual:
                if info.get("release"):
                    notify(f"No installer is available for your platform on the {name} channel yet.")
                else:
                    notify(f"No {name} update is available for this app yet.")
            return
        if info["status"] == "same":
            if manual:
                notify(f"You're already up to date (version {info['local_version']}).")
            return
        if not manual and info["status"] != "newer":
            return  # the background check only surfaces a genuine upgrade
        from PyReconstruct.modules.gui.dialog.update_dialog import UpdateDialog
        dialog = UpdateDialog(self, info, channel)
        self.clearUpdateNotice()  # the update is open now; the notice is done
        # the dialog downloads + verifies, sets _pending_installer, and accepts;
        # closing then launches the installer (see closeEvent). An update
        # staged in place waits for the quit, unless the user picks Restart Now.
        if dialog.exec() and (self._pending_installer or dialog.restart_now):
            self.close()

    def checkForUpdatesStartup(self):
        """Background check on launch; quietly surfaces a genuine upgrade.

        Frozen builds and ``REINSTALL_KINDS`` only (the latter name a command
        and download nothing), gated to once per 24h via QSettings so it never burns
        the anonymous GitHub rate limit. Any failure is swallowed — a background
        convenience must never disrupt startup. On by default, and switchable
        under Help > Automatically check for updates. An update staged in
        place that the last quit put off is the one exception: the check runs
        at once, and stages it again (``_restageDeferred``).

        The stamp is written *before* the check is dispatched, deliberately: a
        check that fails has still spent the day, so a refused connection or a
        403 cannot turn into a launch-after-launch retry against an API that
        allows 60 anonymous requests an hour per address.
        """
        try:
            kind = install_kind()
            if kind not in ("frozen",) + REINSTALL_KINDS or self.series is None:
                return
            # An update the last quit put off is staged again now, whatever
            # the option or the stamp say: the user chose it, and this quit
            # can put it in only if this session staged it.
            from PyReconstruct.modules.backend.updater import inplace
            deferred = inplace.deferred_version() if kind == "frozen" else None
            if not deferred and not self.series.getOption("update_check_on_startup"):
                return
            # A notice from an earlier launch comes back first, so it stays
            # up on the days the 24h throttle skips the check.
            try:
                self.restoreUpdateNotice()
            except Exception:
                pass
            import time
            settings = settings_for("last_update_check_epoch")
            try:
                last = float(settings.value("last_update_check_epoch", 0) or 0)
            except (TypeError, ValueError):
                last = 0
            # A stamp ahead of now is not a recent check. It is a clock that was
            # wrong when the stamp was written (a machine that syncs its time
            # only after login, a restored VM snapshot) or a corrupt stored
            # value. Reading it as recent would hold the check off until the
            # clock caught up, which for a large enough value is permanently,
            # and silently: the option still reads as on and nothing ever
            # checks. So anything ahead of now counts as stale -- the check runs
            # and rewrites the stamp, which heals the stored value in one launch.
            elapsed = time.time() - last
            if 0 <= elapsed < 24 * 3600 and not deferred:
                return
            settings.setValue("last_update_check_epoch", time.time())
            channel = pinned_channel()
            if kind in REINSTALL_KINDS:
                self._runUpdateCheck(
                    channel,
                    on_result=lambda info: self._onReinstallCheck(info, channel, manual=False),
                    on_error=lambda exc: None,  # silent on a background failure
                    kind=kind,
                )
                return
            self._runUpdateCheck(
                channel,
                on_result=lambda info: (self._restageDeferred(info, channel, deferred) if deferred
                                        else self._onStartupCheck(info, channel)),
                on_error=lambda exc: None,  # silent on a background failure
            )
        except Exception:
            pass

    def _restageDeferred(self, info, channel, version):
        """Stage again the update the last quit put off, so this session's quit puts it in.

        Off the GUI thread, as the dialog stages. If the feed now offers
        another version, or staging fails, the check ends as any startup
        check does, with the notice.
        """
        from PyReconstruct.modules.backend.updater import inplace
        pool = ThreadPool()
        self._updater_pool = pool
        worker = pool.createWorker(lambda: inplace.stage_for_quit(info.get("release"), version))

        def _staged(pending):
            self._updater_pool = None
            self._pending_inplace = pending

        def _failed(err):
            self._updater_pool = None
            exc = err[1] if isinstance(err, (tuple, list)) and len(err) >= 2 else err
            print(f"Update {version} not staged again: {exc}")
            self._onStartupCheck(info, channel)

        worker.signals.result.connect(_staged)
        worker.signals.error.connect(_failed)
        pool.start(worker)

    @staticmethod
    def _noteNothingToOffer(info, channel):
        """One log line saying why the check found nothing; returns the
        channel's display name for the caller's own wording."""
        from PyReconstruct.modules.backend.func.logging_setup import log_note
        from PyReconstruct.modules.backend.updater.updater import channel_display_name
        name = channel_display_name(channel)
        tag = (info.get("release") or {}).get("tag_name")
        why = (f"newest {name} release is {tag}, no installer for this platform and build"
               if tag else f"no {name} release is published")
        log_note(f"Update check: nothing to offer on the {name} channel ({why})")
        return name

    def _onStartupCheck(self, info, channel):
        if not info.get("asset"):
            # Strict feed with nothing on this build's channel: log it, show
            # nothing. A Dev app before the first nightly lands sits here.
            # A saved notice goes too: its release was pulled or has no
            # installer for this build any more, so clicking it finds nothing.
            self._noteNothingToOffer(info, channel)
            self.clearUpdateNotice()
            return
        status = info.get("status")
        if status in ("same", "older"):
            self.clearUpdateNotice()
            return
        if status != "newer":
            return
        # No dialog at launch (#430): a status bar notice that stays until
        # it is clicked.
        self._showBackgroundNotice(info["remote_version"])

    def _showBackgroundNotice(self, version):
        """Show the notice for a background check's result, unless the
        automatic check was turned off while that check ran on its worker."""
        series = getattr(self, "series", None)
        if series is None or not series.getOption("update_check_on_startup"):
            self.clearUpdateNotice()
            return
        self.showUpdateNotice(version)

    def showUpdateNotice(self, version):
        """Show the status bar update notice for ``version`` and remember it,
        so it is back at the next launch until it is clicked."""
        settings_for(UPDATE_NOTICE_KEY).setValue(UPDATE_NOTICE_KEY, str(version))
        self._setUpdateNotice(str(version))

    def clearUpdateNotice(self):
        """Hide the update notice and forget its version."""
        settings_for(UPDATE_NOTICE_KEY).remove(UPDATE_NOTICE_KEY)
        self._setUpdateNotice(None)

    def restoreUpdateNotice(self):
        """Bring back a notice an earlier launch showed and nobody clicked.

        Only while that version is still newer than this build: after the
        update is installed (or on anything unreadable) the stored version
        is dropped instead.
        """
        from PyReconstruct.modules.backend.updater.install_info import current_version
        from PyReconstruct.modules.backend.updater.updater import is_newer_than
        stored = settings_for(UPDATE_NOTICE_KEY).value(UPDATE_NOTICE_KEY, "")
        if not stored:
            return
        if is_newer_than(str(stored), current_version()):
            self._setUpdateNotice(str(stored))
        else:
            self.clearUpdateNotice()

    def _setUpdateNotice(self, version):
        notice = getattr(self, "update_notice", None)
        if notice is None or not isValid(notice):
            return
        if version:
            text = f"Update available: {version}"
            notice.setToolTip(text)
            notice.setAccessibleName(text)
            notice.show()
        else:
            notice.hide()

    def openUpdateNotice(self):
        """Clicked notice: hide it and run the check exactly as Help > Check
        for updates does.

        The saved version stays until the update dialog (or the reinstall
        command dialog) actually opens. The check can stop at once ("An
        update is already in progress.") or fail on the network, and then
        nothing was shown, so the notice has to come back at the next launch.
        """
        self._setUpdateNotice(None)
        self.checkForUpdates()

    def _onReinstallCheck(self, info, channel, manual):
        """Report a check for an install that updates by reinstalling.

        The AppImage and the install.sh venv are never replaced from here:
        a newer release shows the command that updates this install, and
        nothing is downloaded. The startup check stays silent unless there
        is a newer release; the manual check always answers.
        """
        from PyReconstruct.modules.datatypes.series_owner import app_display_name
        from PyReconstruct.modules.backend.updater.updater import channel_display_name
        app_name = app_display_name()
        remote, status = info.get("remote_version"), info.get("status")
        if not remote:
            self._noteNothingToOffer(info, channel)
            if manual:
                notify(f"No {channel_display_name(channel)} update is available for {app_name} yet.")
            else:
                self.clearUpdateNotice()  # nothing left for a saved notice to open
            return
        if status in ("same", "older"):
            if manual:
                notify(f"You're already up to date (version {info['local_version']}).")
            else:
                self.clearUpdateNotice()
            return
        if not manual:
            if status == "newer":
                self._showBackgroundNotice(remote)  # no dialog at launch (#430)
            return  # the background check only surfaces a genuine upgrade
        from PyReconstruct.modules.gui.dialog.update_dialog import ReinstallDialog
        dialog = ReinstallDialog(self, info, app_name)
        self.clearUpdateNotice()  # the command is shown now; the notice is done
        dialog.exec()

    @staticmethod
    def _cleanupUpdateDir(tmpdir):
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _updateFromSource(self):
        """Source/pip-install update path: reuse the cli pip+git reinstall."""
        # The branch field left Series Options with the Updates tab; the
        # prompt is the field now, pre-filled with the stored value.
        branch, confirmed = QInputDialog.getText(
            self,
            "Update from source",
            "This will reinstall PyReconstruct from a GitHub branch via pip,\n"
            "then restart. Branch:",
            text=self.series.getOption("update_branch") or "main",
        )
        if not confirmed or not branch.strip():
            return
        branch = branch.strip()
        with user_action():
            self.series.setOption("update_branch", branch)
        from PyReconstruct import cli
        progbar = getProgbar(f"Updating from '{branch}'… (progress in console)", cancel=False, maximum=0)
        pool = ThreadPool()
        self._updater_pool = pool

        def _job():
            # validate explicitly: cli.update() only prints (doesn't raise) on a
            # missing branch, so this is what surfaces the error to the worker.
            if not cli.validate_branch(branch):
                raise RuntimeError(f"Branch '{branch}' not found on the remote.")
            cli.update(branch)
            return True

        worker = pool.createWorker(_job)
        worker.signals.result.connect(lambda _r: self._onSourceUpdateDone(progbar))
        worker.signals.error.connect(lambda err: self._onSourceUpdateError(err, progbar))
        pool.start(worker)

    def _onSourceUpdateDone(self, progbar):
        self._updater_pool = None
        progbar.close()
        self.restart()

    def _onSourceUpdateError(self, err, progbar):
        self._updater_pool = None
        progbar.close()
        exc = err[1] if isinstance(err, (tuple, list)) and len(err) >= 2 else err
        notify(f"Update failed:\n{exc}")

    def updateCurationFromHistory(self):
        """Update the series curation from the history."""
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox():
            return

        self.field.series_states.addState()
        self.series.updateCurationFromHistory()
        self.field.table_manager.recreateTables()
        self.seriesModified()
    
    def allOptions(self, *, show_3d=False):
        """Display the series options dialog."""
        mesh_options = ("3D_xy_res", "3D_smoothing", "smoothing_iterations")
        before = tuple(self.series.getOption(key) for key in mesh_options)
        dialog = AllOptionsDialog(self, self.series)
        if show_3d:
            dialog.showOption("smoothing_3D")
        confirmed = dialog.exec()
        if confirmed:
            viewer = self.viewer
            if viewer is not None and not viewer.is_closed:
                if before != tuple(self.series.getOption(key) for key in mesh_options):
                    viewer.rebuildObjects(list(viewer.plt.objs.values()))
            self._refreshColumns()
            self.field.generateView()
            self.mouse_palette.reset()
            # the dialog stored the choice; draw it
            self.applyTheme(self.series.getOption("theme"))
            # a changed option kept in the .jser marked the series modified
            self.seriesModified(self.series.modified)
    
    def _refreshColumns(self):
        """Show the series' current list and hover columns everywhere.

        The Autoseg labels column is checked too: a new series code can mean
        another copy of the labels on this computer, with the layout as it was.
        """
        from PyReconstruct.modules.gui.dialog.hover_columns import displayed_hover_columns
        self.field.hover_columns = displayed_hover_columns(self.series)
        manager = self.field.table_manager
        for tables in manager.tables.values():
            for table in tables:
                table.refreshColumns()
        manager.autoseg_labels.sourceChanged()

    def _confirmColumnChange(self, message, *, reset=False):
        """Confirm one layout, even if another window uses the same series code."""
        series = self.series
        code = series.code
        try:
            layout = series.columnLayout()
            self._refreshColumns()
            if reset:
                series.validateSharedColumns()
                personal = series.personalColumnsSnapshot()
                if not series.hasPersonalColumns():
                    notify("You are already using the series default columns.")
                    return None
            if not notifyConfirm(message, yn=True):
                return None
            if self.series is not series or series.code != code:
                return None
            if reset:
                series.validateSharedColumns()
            if series.columnLayout() != layout or (
                reset and series.personalColumnsSnapshot() != personal
            ):
                self._refreshColumns()
                notify("Your columns changed. Check them and try again.")
                return None
        except SeriesOptionError as error:
            notify(str(error))
            return None
        return layout

    def setColumnsAsSeriesDefault(self):
        """Write the list and hover columns shown now into the series file."""
        layout = self._confirmColumnChange(
            "Make the columns you see now the default for this series?\n\n"
            "This applies to all five lists and to the hover display. "
            "The columns are written into the series file when you save it. "
            "Anyone who opens the series without columns of their own sees them."
        )
        if layout is None:
            return
        if not self.series.setColumnsAsSeriesDefault(layout):
            notify("The series default already matches the columns you see.")
            return
        self.seriesModified(True)

    def useSeriesDefaultColumns(self):
        """Drop this person's own columns and show the series file's."""
        layout = self._confirmColumnChange(
            "Show this series' default columns instead of your own?\n\n"
            "This applies to all five lists and to the hover display. "
            "Your own columns for this series are removed from this computer. "
            "The series file does not change.",
            reset=True,
        )
        if layout is None:
            return
        with user_action():
            self.series.clearPersonalColumns()
        self._refreshColumns()
        self.field.generateView(generate_image=False)

    def optimizeBC(self, sections : list = None):
        """Match the brightness and contrast of sections to their median look.

        The sections are matched in a profile named "uniform", and the series
        switches to it. The images are not changed. The current profile is
        saved with the series, so it opens with uniform until someone
        switches. One undo step takes it back.

            Params:
                sections (list): the section numbers (None for every section)
        """
        if sections is None:
            sections = list(self.series.sections.keys())
        if not sections:
            return
        # whichever are chosen: every section gets the profile
        if refuseWhileHeld(self.field):
            return
        chosen = sorted(sections)
        if len(chosen) == len(self.series.sections):
            which = "every section"
        else:
            which = f"the {len(chosen)} selected sections"
        # any section, not the one on screen: sections can disagree about
        # their other profiles
        replaces = any(
            BC_UNIFORM_PROFILE in data["bc_profiles"]
            for data in self.series.data["sections"].values()
        )
        text = (
            f'Match the brightness and contrast of {which} to their median look? '
            f'The result goes in a profile named "{BC_UNIFORM_PROFILE}", '
            f'and the images are not changed.'
        )
        if replaces:
            text += f'\n\nThis replaces the values in the current "{BC_UNIFORM_PROFILE}" profile.'
        if not notifyConfirm(text):
            return

        # uniformSeriesBC loads each section from disk and saves it, and the
        # reload below puts those copies in the field, so anything drawn since
        # the last save has to reach disk first
        self.saveAllData()
        kept = uniformSeriesBC(
            self.series,
            BC_UNIFORM_PROFILE,
            chosen,
            series_states=self.field.series_states,
            switch=True,
        )
        if kept is None:
            notify(
                "None of the selected sections has an image to match (they are "
                "blank or have no image to read), so nothing was changed."
            )
            return
        self.field.reload()
        self.field.table_manager.updateSections(self.series.sections.keys())
        self.mouse_palette.updateBC()
        self.field.updateStatusBar()
        kept = [n for n in kept if n in chosen]
        if kept:
            listed = ", ".join(str(n) for n in kept[:10])
            if len(kept) > 10:
                listed += f" and {len(kept) - 10} more"
            notify(
                f"These sections kept their values, because they are blank or "
                f"have no image to read: {listed}."
            )
    
    def resetShortcuts(self, shortcuts_dict : dict = None, chosen=None):
        """Reset the shortcuts for the window.
        
            Params:
                shortcuts_dict: the action name : shortcut pairs (will use series opts if not provided)
                chosen (ChosenOptions): the dialog's opening bindings, so that
                    a pending settings copy keeps the bindings left alone
        """
        if shortcuts_dict is None:
            shortcuts_dict = {}
            for k in Series.qsettings_defaults:
                # a settings key whose action is gone is skipped
                if k.endswith("_act") and getattr(self, k, None):
                    shortcuts_dict[k] = self.series.getOption(k)
        
        # The dialog also edits bindings that are not QActions at all, such
        # as focus mode's edit-click modifier, which is a held modifier
        # rather than a key sequence. Those are stored the same way and have
        # nothing to apply to a menu entry.
        if chosen is None:
            chosen = ChosenOptions(self.series)
        chosen.store(shortcuts_dict)
        for act_name in shortcuts_dict:
            if act_name.endswith("_act"):
                # through the helper so a legacy alias follows every rebind:
                # options first, so the helper reads the fresh value and the
                # claim check sees the user's newest bindings
                applySeriesShortcut(getattr(self, act_name), act_name, self.series)

        # Rebinding one act can claim (or release) a chord some OTHER act
        # holds as a legacy alias, and that act's own option did not change,
        # so the loop above never revisits it. Re-resolve every alias carrier.
        from PyReconstruct.modules.datatypes.default_settings import (
            LEGACY_SHORTCUT_ALIASES,
        )
        for act_name in LEGACY_SHORTCUT_ALIASES:
            if act_name not in shortcuts_dict and getattr(self, act_name, None):
                applySeriesShortcut(getattr(self, act_name), act_name, self.series)

        # the focus mode label names the focus_act shortcut
        field = getattr(self, "field", None)
        if field is not None:
            field.updateFocusHint()

        # a key the user just took from the screen bar's own rows is theirs now
        mac_menubar.claimKeys(self)

    def displayAbout(self):
        """Display the widget display information about the series."""
        # update the editors
        editors = self.series.getEditorsFromHistory()
        self.series.editors = self.series.editors.union(editors)

        AboutWidget(self, self.series)

    def copyDiagnosticReport(self):
        """Show a copyable report of the version/OS for pasting into a bug report."""
        from PyReconstruct.modules.gui.utils.errors import show_diagnostic_report
        show_diagnostic_report(self)

    def emailDevelopers(self, kind):
        """Open a new "bug" or "feature" email in the user's mail program."""
        from PyReconstruct.modules.gui.utils.errors import open_developer_email
        open_developer_email(kind, self)

    def viewLogFile(self):
        """Show the recent log output (stdout/stderr + tracebacks) in a dialog."""
        from PyReconstruct.modules.gui.utils.errors import show_log_file
        show_log_file(self)

    def openLogFolder(self):
        """Open the folder containing the log file in the OS file manager."""
        from PyReconstruct.modules.gui.utils.errors import open_log_folder
        open_log_folder(self)
    
    def exportTracePaletteCSV(self):
        """Export the current trace palette as CSV file."""
        name = self.series.palette_index[0]
        fp = FileDialog.get(
            "save",
            self,
            "Export Trace Palette",
            filter="*.csv",
            file_name=f"{name}.csv"
        )
        if not fp: return

        self.series.exportTracePaletteCSV(fp)
    
    @_seriesTransition
    def importTracePaletteCSV(self):
        """Import a trace palette from a CSV file."""
        fp = FileDialog.get(
            "file",
            self,
            "Import Trace Palette",
            filter="*.csv"
        )
        if not fp: return

        # get the new name of the palette
        name = os.path.basename(fp)
        name = name[:name.rfind(".")]

        i = 0
        while name in self.series.palette_traces:
            i += 1
            name = f"{name}-{i}"

        try:
            imported = self.series.importTracePaletteCSV(fp, name)
        except ValueError as exc:
            notify(f"{exc}\nNothing was imported.")
            return
        if not imported:
            notify("This CSV file has no palette rows. Nothing was imported.")
            return
        self.series.palette_index[0] = name
        # the new palette may be shorter than the selected button number
        self.series.clampPaletteIndex()

        self.mouse_palette.reset()
        # reset() checks the new palette's button without clicking it, so the
        # field would keep drawing with the old palette's trace
        self.changeTracingTrace(self.mouse_palette.selectedTrace())
        self.seriesModified(True)

        notify(f"Trace palette '{name}' successfully imported.\n" +
               f"Press {self.series.getOption('modifytracepalette_act')} to view all palettes.")
    
    def notifyNewEditor(self):
        """Provide any relevant notifications to new editors.

        Empty on purpose. The multiple-alignments notice that lived here was
        written to help legacy users transition to alignments; it now reads
        as a warning to people who never used the legacy behavior. Removed
        2026-08-25. The hook stays so a future notice has a home.
        """
    
    def notifyUnreadableHistory(self):
        """Say once, on open, how many history lines could not be read.

        The history is read by the block rule (LogSet.fromList); a block that
        does not parse is set aside. The history views say the same thing each
        time they open. Nothing in the file is changed.
        """
        if self.series.isWelcomeSeries():
            return
        try:
            skipped = len(self.series.getFullHistory(skip_corrupt=True).skipped_rows)
        except OSError:
            return
        if skipped:
            notify(setAsideText(skipped) + " Nothing in the file was changed.")

    def editSeriesCodePattern(self):
        """Edit the regex pattern used to automatically detect series codes."""
        response, confirmed = QInputDialog.getText(
            self,
            "Series Code Pattern",
            "Enter the regex pattern for series codes:",
            text=self.series.getOption("series_code_pattern")
        )
        if not confirmed:
            return
        
        with user_action():
            self.series.setOption("series_code_pattern", response)
    
    def setSeriesCode(self, cancelable=True):
        """Set the series code (ensure that user enters a valid series code)."""
        previous = self.series.code
        while True:
            structure = [
                ["The series code is a unique set of characters that identifies\n" + 
                "a specific series, regardless of the file name."],
                [" "],
                ["Series code:", (True, "text", self.series.code)]
            ]
            response, confirmed = QuickDialog.get(self, structure, "Series Code", cancelable=cancelable)
            if not confirmed:
                return
            code = response[0]
            if not code:
                notify("Please enter a code for the series.")
                continue
            if "\0" in code:
                # it would stop every backup into a {series} folder
                notify(SERIES_CODE_NUL)
                continue
            break
        if code == previous:
            return
        if cancelable:
            try:
                self.series.validateSharedColumns(code)
            except SeriesOptionError as error:
                notify(str(error))
                return
        self.series.code = code
        # At open the caller handles inferred codes without a save prompt.
        if cancelable:
            self.seriesModified()
            self._foldSeriesSettings()
            self._refreshColumns()
            self.field.generateView(generate_image=False)
    
    def setPaletteButtonFromObj(self, name : str):
        """Set the name for the selected palette button.
        
        (Used by the object list)
        
            Params:
                name (str): the name to set the button
        """
        # get the first instance of the object
        first_section = self.series.data.getStart(name)
        if first_section is None:
            return
        
        section = self.series.loadSection(first_section)
        obj_trace = section.contours[name][0].copy()

        # the button shown as selected, which a Dev build can move off a
        # hidden one (MousePalette.selectedPos)
        i = self.mouse_palette.selectedPos()
        trace = self.mouse_palette.selectedTrace()
        trace.name = name
        trace.color = obj_trace.color
        trace.fill_mode = obj_trace.fill_mode
        self.mouse_palette.modifyPaletteButton(i, trace)
    
    def load3DScene(self):
        """Load a 3D scene."""
        load_fp = FileDialog.get(
            "file",
            self,
            "Load 3D Scene",
            "JSON file (*.json)"
        )
        if not load_fp:
            return
        
        if not self.viewer or self.viewer.is_closed:
            from PyReconstruct.modules.gui.popup import CustomPlotter
            self.viewer = CustomPlotter(self, load_fp=load_fp)
        else:
            self.viewer.loadScene(load_fp)
        
        # refused with no 3D window open, or closed during the build
        if self.viewer.is_closed:
            return
        self.viewer.setFocus()
    
    def setTheme(self, new_theme=None):
        """Change the theme: store the choice and draw it.

        With no argument, ask with a dialog. The launch and the Options
        dialog draw a theme that is already stored through applyTheme, so
        neither writes the theme setting.
        """
        if new_theme is None:
            theme = appearance.resolve(
                self.series.getOption("theme", write_default=False)
            )
            options = appearance.choices()
            structure = [
                ["Theme:"],
                [("radio", *[(label, theme == value) for label, value in options])]
            ]
            response, confirmed = QuickDialog.get(
                self, structure, "Theme"
            )
            if not confirmed:
                return

            picked = [value for (_, value), (_, checked)
                      in zip(options, response[0]) if checked]
            if not picked:
                return
            new_theme = picked[0]

        if not self.applyTheme(new_theme):
            return
        # a value this build does not offer (Light, saved by a Dev build)
        # is drawn as default and left stored as it is
        if appearance.resolve(new_theme) == new_theme:
            with user_action():
                self.series.setOption("theme", new_theme)

    def applyTheme(self, theme) -> bool:
        """Draw a theme without storing it.

        Returns False when the dark style sheet cannot be imported, in which
        case nothing changes.
        """
        app = QApplication.instance()
        if theme == appearance.DARK and not appearance.native():
            try:
                import qdarkstyle
            except:
                notify("Unable to import dark theme.")
                return False
            app.setStyleSheet(
                qdarkstyle.load_stylesheet_pyside6() +
                qdark_addon
            )
            app.setProperty(appearance.QDARKSTYLE_PROPERTY, True)
        else:
            shown = appearance.resolve(theme)
            app.setStyleSheet("")
            app.setProperty(appearance.QDARKSTYLE_PROPERTY, False)
            if appearance.native():
                appearance.setColorScheme(shown)
            app.setPalette(app.style().standardPalette())

        # the lists measured their columns under the old theme's font and
        # padding; re-measure so the new theme's text is not crowded
        field = getattr(self, "field", None)
        if field is not None and hasattr(field, "table_manager"):
            field.table_manager.refreshColumnWidths()
        return True

    def addToRecentSeries(self, series_fp : str = None):
        """Add a series to the recently opened series list."""
        if series_fp is None:
            if self.series.isWelcomeSeries():
                return
            series_fp = self.series.jser_fp
        
        opened = self.series.getOption("recently_opened_series")

        # remove redundant filepaths
        while series_fp in opened:
            opened.remove(series_fp)
        
        opened.insert(0, series_fp)

        # limit to ten items
        if len(opened) > 10:
            opened.pop()
                
        self.series.setOption("recently_opened_series", opened)

    def clearRecentSeries(self):
        """Empty the recently opened series list.

        The list is a user setting, not series data, so this is not undoable and
        does not mark the series modified. The menubar is rebuilt so the now
        empty "Open recent series" submenu is visible immediately rather than
        after the next series open.
        """
        with user_action():
            self.series.setOption("recently_opened_series", [])
        self.createMenuBar()

    @_seriesTransition
    def importFromSeries(self):
        """Import from another series."""
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox():
            return

        jser_fp = FileDialog.get(
            "file",
            self,
            "Select Series",
            filter="*.jser"
        )
        if not jser_fp: return  # exit function if user does not provide series

        self.saveAllData()

        # open the other series
        o_series = Series.openJser(jser_fp)
        if o_series is None:  # user cancelled the open
            return

        # check the manigifcations
        if not checkMag(self.series, o_series):
            o_series.close()
            return
        
        response, confirmed = ImportSeriesDialog(self, self.series, o_series).exec()
        if not confirmed or not response:
            o_series.close()
            return

        # Hosts, the second box on the Attributes tab
        import_hosts = (
            "attributes" in response and response["attributes"][0][1][1]
        )
        
        if "traces" in response:
            (
                srange,
                regex_filters,
                group_filters,
                threshold,
                flag_conflicts,
                check_history,
                import_obj_attrs,
                keep_above,
                keep_below,
            ) = tuple(response["traces"])

            # The history check silently does nothing when the two series' logs
            # share no starting point, and the import degrades to a plain union
            # of both series. Say so first: the result reads as a normal import
            # either way, and this is the last point at which nothing has been
            # changed yet, so the user can still back out. See
            # importHistoryWarning for what "no starting point" means and how a
            # log ends up that way.
            if check_history:
                history_warning = importHistoryWarning(self.series, o_series)
                if history_warning and not notifyConfirm(
                    history_warning, yn=True
                ):
                    o_series.close()
                    return

            series = self.series
            try:
                series.importTraces(
                    o_series,
                    srange,
                    regex_filters,
                    group_filters,
                    threshold,
                    flag_conflicts,
                    check_history,
                    import_obj_attrs,
                    keep_above,
                    keep_below,
                    self.field.series_states
                )
            except BaseException as error:
                self._readAgainAfterFailedImport(series, error)
                raise

            # hosts checked on the Attributes tab come in with these traces,
            # as part of the same undo step: merge them before the next
            # import starts its own, and record on each section the links
            # they made there, or a redo of that section alone leaves them out
            if import_hosts:
                self.series.importHostTree(o_series)
                self.field.series_states.recordLinksMade()
        
        if "z-traces" in response:
            regex_filters = response["z-traces"][0]
            import_attrs = response["z-traces"][1][0][1]
            self.series.importZtraces(
                o_series, 
                regex_filters,
                import_attrs,
                series_states=self.field.series_states
            )
            
        if "flags" in response:
            srange = (
                response["flags"][0],
                response["flags"][1] + 1
            )
            self.series.importFlags(
                o_series, 
                srange,
                self.field.series_states
            )
        
        if "attributes" in response:
            bools = [b for n, b in response["attributes"][0]]
            if bools[0]:
                self.series.importObjectGroups(o_series)
            if bools[1] and "traces" not in response:
                self.series.importHostTree(o_series)
            if bools[2]:
                self.series.importUserCols(o_series)
            if bools[3]:
                self.series.importZtraceGroups(o_series)
            if bools[4]:
                self.series.importObjAttrs(o_series)
        
        if "alignments" in response:
            import_as = response["alignments"]
            self.series.importTransforms(
                o_series,
                import_as,
                self.field.series_states
            )
            self.createContextMenus()

        if "palettes" in response:
            import_as = response["palettes"]
            self.series.importPalettes(  # cannot be undone
                o_series,
                import_as
            )
            self.refreshPaletteAfterImport({name for _, name in import_as})

        if "brightness/contrast profiles" in response:
            import_as = response["brightness/contrast profiles"]
            self.series.importBC(  # cannot be undone
                o_series,
                import_as
            )

        # close other series
        o_series.close()

        # refresh the data and lists
        self.field.reload()
        self.field.table_manager.refresh()

        notify("Import successful.")
    
    def _readAgainAfterFailedImport(self, series, error : BaseException):
        """Read the field's copies again from the section files once a trace
        import into the series has failed and put them back.

        The field read its copies again from each file the import wrote, and
        undoing the import reads them again from each file put back, but a
        section that would not read then, or a refresh that failed, left a
        copy that still shows the import. Read here, before the error is
        shown, nothing can be drawn on such a copy. The field saved its
        copies before the import, so nothing unsaved is dropped. If this
        fails too, the error says so, and a save leaves the copy out
        (Section._readBeforePutBack). The series data is left as undoing the
        import measured it: measuring the whole series again here would
        measure each section with what an earlier one left of the object
        alignments, not as it was.

            Params:
                series (Series): the series the traces were imported into
                error (BaseException): the import's error
        """
        # a series opened during the import is not the one put back
        if self.series is not series or getattr(series, "closed", False) is True:
            return
        try:
            self.field.reload()
        except BaseException as failed:
            error.add_note(
                f"The window could not read the sections it shows again: {failed!r}"
            )

    def refreshPaletteAfterImport(self, names : set):
        """An import over the palette on screen replaces its buttons: show the
        new ones and draw with the new current button."""
        if self.series.palette_index[0] not in names:
            return
        # the new palette may be shorter than the selected button number
        self.series.clampPaletteIndex()
        self.mouse_palette.reset()
        self.changeTracingTrace(self.mouse_palette.selectedTrace())

    @_seriesTransition
    def importFromZarrLabels(self):
        """Import label data from a neuroglancer zarr.

        A series transition for its whole run: the label workers write into
        self.series until labelsToObjects returns (startAll waits for them),
        so a Finder open is refused until the last section is written.
        """
        # acts across the series, outside the ROI box too
        if self.field.refuseWhileRoiBox() or refuseWhileHeld(self.field):
            return

        zarr_fp = FileDialog.get(
            "dir",
            self,
            "Select Zarr File"
        )
        if not zarr_fp:
            return
                
        if not zarr_fp.endswith("zarr"):  # TODO: Validate zarrs more appropriately
            notify("Selected file is not a valid zarr.")
            return

        groups = [f for f in os.listdir(zarr_fp) if not f.startswith(".") and not f=="raw"]

        structure = [
            ["Label group names:"],
            [(True, "multicombo", groups, [])],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Import Labels")
        if not confirmed:
            return
        
        groups = response[0]

        # a group whose chunk grid zarr may not read as stored imports
        # nothing or fails part way, so every group is checked before any
        # section is written
        for group in groups:
            problem = label_import_problem(zarr_fp, group)
            if problem:
                _notifyLabelProblem(problem)
                return

        # the import rewrites the section files and the field then reloads
        # from them, so an edit not yet written there has to be written first
        self.saveAllData()
        
        remembered, names = False, set()
        try:
            for group in groups:
                if group in os.listdir(zarr_fp):
                    imported = _importLabels(self, written := [], zarr_fp, group)
                    self.field.reload()
                    # the Section list's Autoseg labels column reads the first
                    # group that imported; List > Set autoseg labels picks another
                    if imported and not remembered:
                        self.series.setAutosegLabelsSource(
                            os.path.abspath(zarr_fp), group
                        )
                        self.seriesModified(True)
                        self.field.table_manager.autoseg_labels.sourceChanged(reread=True)
                        remembered = True
                    if imported is False:  # stop after the error window
                        break
                    if written:
                        self.field.table_manager.recreateTables()
                        _showImportedGroups(self)
                        names.update(written)
        except BaseException:
            with suppress(Exception):  # the first error is the one to show
                self.field.reload()  # or Save writes the field's old copy over the labels
            raise
        _notifyImported(self, names)  # even if a later group failed: these are in the series

    def toggleGroupViz(self, group):
        """Toggle visibility of a group."""

        group_viz = self.series.groups_visibility
        group_viz[group] = not group_viz[group]

        # no section file changes, so none is read again, and this works
        # while a section is held
        self.field.redrawGroups()
        self.seriesModified(True)
    
    def saveFieldView(self, save_to_file=False) -> None:
        """Export mainwindow to clipboard."""
        # the view exported is the section moved to, drawn
        self.drawPending()

        exported_image = QImage(
            self.rect().width(),
            self.rect().height(),
            QImage.Format_ARGB32
        )
        
        exported_image.fill(Qt.transparent)

        ## Draw base image
        try:
            base_image = QImage(self.field.section.src_fp)
        except FileNotFoundError:  # a name zarr cannot hold has no image
            base_image = QImage()

        with QPainter(exported_image) as painter:

            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

            painter.drawImage(
                exported_image.rect(),
                base_image,
                self.rect()
            )

        ## Capture paint events in a separate step
        temp_pixmap = QPixmap(exported_image.size())
        temp_pixmap.fill(Qt.transparent)

        with QPainter(temp_pixmap) as temp_painter:
            
            # Call the widget's paint method and replay paint events
            self.render(
                temp_painter,
                QPoint(0, 0),  # target position
                QRegion(self.rect()),  # source region
                QWidget.RenderFlag.DrawChildren | QWidget.RenderFlag.DrawWindowBackground
            )

        ## Combine layers
        with QPainter(exported_image) as painter:
            painter.drawPixmap(0, 0, temp_pixmap)

        if save_to_file:

            fp = FileDialog.get(
                "save",
                self,
                "Field view",
                file_name=f"field_sec_{self.series.current_section}.png",
                filter="*.tif, *.tiff, *.jpeg, *jgp, *.png"
            )
            
            if not fp: return False
            
            exported_image.save(fp)

        else:
            
            ## Create clipboard and set
            clipboard = QApplication.clipboard()
        
            clipboard.setPixmap(
                QPixmap.fromImage(exported_image)
            )

        return None

    def addScaleBar(self):
        """Add scale bar to the field."""

        structure = [
            ["Width (μm):", (True, "float", 2.0), " "],
            ["Height (μm):", (True, "float", 0.2), " "]
        ]

        response, confirmed = QuickDialog.get(
            self, structure, "Scale bar settings"
        )
        
        if not confirmed:
            return

        w, h = response
        
        scale_bar_trace = Trace.get_scale_bar()
        pix_x, pix_y = get_center_pixel(self)

        self.field.placeGrid(
            pix_x, pix_y,
            scale_bar_trace,
            w, h, 0, 0, 1, 1,
            scale_bar=True
        )
    
    def getFocusWidget(self):
        """Get the widget the user is focused on.
        
        Currently will only return a DataTable or the FieldWidget.
        """
        table = self.field.table_manager.hasFocus()
        if table:
            return table
        else:
            return self.field

    def stagedUpdate(self):
        """The update staged in place, as plain data for the window an in-app restart builds next.

        Plain data, since the restart reloads the modules and ``Pending`` is a
        new class after it. The plan keeps its session token, and the quit
        still checks it against the plan on disk.
        """
        if self._pending_inplace is None:
            return None
        import dataclasses
        return dataclasses.asdict(self._pending_inplace)

    def restart(self):
        self.restart_mainwindow = True

        # Clear console
        
        if os.name == 'nt':  # Windows
            _ = os.system('cls')
        
        else:  # Mac and Linux
            _ = os.system('clear')
        
        self.close()

    @_seriesTransition
    def closeEvent(self, event):
        """Save all data to files when the user exits."""
        # capture the list layout FIRST: saveToJser(close=True) closes the
        # series, and capturing after it recorded nothing, so undocked lists
        # did not survive a relaunch. A canceled close leaves the early capture
        # behind, which is merely current.
        self._captureListLayout()
        try:
            response = self.saveToJser(notify=True, close=True)
        except Exception as e:
            # A close that raises (a working file another program holds open
            # refuses its removal) used to leave here before event.ignore(),
            # so Qt accepted the event and the window closed on a series
            # still open in it. Any exception at this boundary means the
            # close did not finish, so it is refused like a canceled one,
            # and the error is shown in the same Save failed window as a
            # .jser that could not be written. Window close and Quit (the
            # menu row, Cmd+Q) both arrive here.
            self.series._surfaceSaveError(
                self.series.jser_fp, e,
                message=(
                    f"The series could not be closed: {e}\n\n"
                    "The series is still open and nothing was lost. If a "
                    "file in its working folder is in use by another "
                    "program, close that program, then close or quit again."
                ),
            )
            response = "cancel"
        if response == "cancel":
            event.ignore()
            # an update staged in place stays staged for the next quit
            # a deferred update installer must NOT run if the user aborted the close
            if self._pending_installer:
                self._cleanupUpdateDir(self._pending_update_dir)
                self._pending_installer = None
                self._pending_update_dir = None
            # and neither must a pending restart: the flag survived the
            # canceled close, so a normal quit hours later relaunched the
            # app instead of exiting (found 2026-08-28)
            self.restart_mainwindow = False
            return
        # the close is committed: an image read ahead for the series is of no
        # use now, and a read under way finishes into nothing, and neither
        # is a drawing that waits
        dropReadAhead()
        self._dropPendingDraw()
        if self.side_view is not None:
            self.side_view.seriesClosed()
        # and a label scan under way stops at its next chunk
        manager = getattr(getattr(self, "field", None), "table_manager", None)
        if manager is not None:
            manager.autoseg_labels.stop()
        # the series to reopen after an in-place update, read after the save,
        # which gives a series saved for the first time here its path
        reopen = None
        if self.series is not None and not self.series.isWelcomeSeries():
            reopen = self.series.jser_fp
        # the startup timers serve no window once the close is committed.
        # Left running, they fired on this window after a restart had built
        # the next one, or in the next test of a suite that closes windows
        # without deleting them.
        self.update_check_timer.stop()
        self.whats_new_timer.stop()
        # persist window geometry so size/position survive a restart
        geometry = self.saveGeometry()
        if geometry != getattr(self, "_shown_geometry", geometry):
            with user_action():
                windowGeometrySettings().setValue("window/geometry", geometry)
        else:
            windowGeometrySettings().setValue("window/geometry", geometry)
        if self.viewer and not self.viewer.is_closed:
            self.viewer.close()
        # launch a pending update installer now that the close is committed
        if self._pending_installer:
            try:
                launch_installer(self._pending_installer)
                # closing no longer quits on macOS, so exit explicitly here so the
                # installer can replace the app
                QApplication.quit()
            except Exception as e:
                notify(f"Could not launch the installer:\n{e}\n\nFind it at: {self._pending_installer}")
        # or start the helper that swaps in an update staged in place, or with
        # nothing staged, one that finishes an update a helper left part way.
        # Not on an in-app restart: this process lives on, and the helper waits on it.
        # The next window gets the staged update instead (run.py, stagedUpdate).
        elif not self.restart_mainwindow:
            from PyReconstruct.modules.backend.updater import inplace
            try:
                if self._pending_inplace:
                    started = inplace.start_helper(self._pending_inplace, os.getpid(), reopen)
                    if not started:
                        print("Update not installed: the staged update changed after it was staged.")
                else:
                    # A launch-time restage still running (_restageDeferred)
                    # is not waited for: a quit must not hang on a download.
                    # That update misses this quit, but stays put off on
                    # disk, and the next launch stages it again.
                    started = inplace.start_recovery(os.getpid())
                if started:
                    QApplication.quit()
            except Exception:
                print("Update not installed: the update helper did not start.")
                traceback.print_exc()
            self._pending_inplace = None
        event.accept()


# qdarkstyle gives every push button 2 px of padding all round, so a text
# button that sits at its own size drew as a tight box around its word
# (Help > View log file's Close: 40 x 22 against the light theme's 64 x 20).
# 12 px left and right brings it close to the native size (60 x 22). Dialogs
# only: the palette and the main window's own buttons are icons or are sized
# by hand. A button box (OK, Cancel, message boxes) already widens its
# buttons to the style's minimum, so it keeps the 2 px; with the 12 a
# message box's OK grew from 86 to 106 px.
qdark_addon = """
QPushButton {border: 1px solid transparent}
QDialog QPushButton {padding: 2px 12px}
QDialog QDialogButtonBox QPushButton {padding: 2px}
QComboBox {padding-right: 40px}
"""

## Removed following as it overrides background color of qtablewidgetitems
## QTableWidget:item:alternate {background-color: #222C36;}  



def zarrsHoldingImage(folder : str, key) -> list:
    """The zarrs directly in ``folder`` that hold the image ``key``, sorted.

    A zarr is a folder whose name ends in "zarr", the test the image layer
    applies to the series image folder. It holds the image when the image
    layer would find it there: an array at the root of a flat zarr, or one
    under any scale_N (the rule of Section.zarr_scales). A folder that
    cannot be listed holds nothing.

        Params:
            folder (str): the folder to look in
            key (str): the image name as zarr stores it (Section.zarr_key);
                None or blank finds nothing
        Returns:
            (list) the full paths of the zarrs that hold the image
    """
    if not key:
        return []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    found = []
    for name in names:
        zarr_dir = os.path.join(folder, name)
        if not name.endswith("zarr") or not os.path.isdir(zarr_dir):
            continue
        try:
            if os.path.isfile(os.path.join(zarr_dir, key, ".zarray")):
                holds = not zarrHasScaleLevels(zarr_dir)
            else:
                holds = False
            holds = holds or any(
                level.startswith("scale_") and
                level.split("_")[1].isnumeric() and
                os.path.isfile(os.path.join(zarr_dir, level, key, ".zarray"))
                for level in os.listdir(zarr_dir)
            )
        except OSError:
            continue
        if holds:
            found.append(zarr_dir)
    return found

