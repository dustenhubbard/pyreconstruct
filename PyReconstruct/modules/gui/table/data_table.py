import csv
import re
from contextlib import contextmanager, suppress

from PySide6.QtWidgets import (
    QMainWindow, 
    QDockWidget, 
    QTableWidgetItem,  
    QWidget, 
    QAbstractItemView,
    QMenu,
)
from PySide6.QtCore import Qt, QItemSelection, QItemSelectionModel

from .copy_table_widget import CopyTableWidget

from PyReconstruct.modules.constants.settings_domain import comparable_option, user_action
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.series import addMissingColumns
from PyReconstruct.modules.gui.dialog import (
    FileDialog,
    TableColumnsDialog
)

# list columns shown as a checkbox with no text; an export writes "yes" or
# "no", and "partial" for CR's partly checked box (needs curation)
CHECKBOX_EXPORT_COLUMNS = ("Hidden", "Closed", "Locked", "CR")


def checkboxExportText(state):
    """The text an export writes for a checkbox cell's check state."""
    state = Qt.CheckState(state)
    if state == Qt.CheckState.Checked:
        return "yes"
    if state == Qt.CheckState.PartiallyChecked:
        return "partial"
    return "no"

class _ListBody(QMainWindow):
    """The internal window each list renders into, with an honest width hint.

    Qt sizes a docked QDockWidget from its CONTENT widget's sizeHint, so the
    width floor lives here: the default hint (~256px) obscured the tail of the
    object list's menu bar. Columns may still overflow, since some are
    deliberately very wide, but every menu in the list's own bar is reachable
    at the default width.
    """

    def sizeHint(self):
        hint = super().sizeHint()
        needed = self.menuBar().sizeHint().width() + 8
        if hint.width() < needed:
            hint.setWidth(needed)
        return hint



_UNUSABLE = object()


def _compiles(patterns) -> bool:
    """True if there is at least one pattern and every one compiles."""
    if not patterns:
        return False
    try:
        for pattern in patterns:
            re.compile(pattern)
    except (re.error, ValueError, OverflowError, RecursionError):
        return False
    return True


def _filterValue(default, saved):
    """A saved filter value in the form of its default, or _UNUSABLE.

        Params:
            default: the filter's value as the list starts (its type and,
                for a dict with fixed keys, its keys)
            saved: the value the list layout saved
        Returns:
            the value to set, or _UNUSABLE to keep the default
    """
    if isinstance(default, bool):
        return saved if isinstance(saved, bool) else _UNUSABLE
    if isinstance(default, (set, frozenset)):
        if not isinstance(saved, list) or not all(isinstance(v, str) for v in saved):
            return _UNUSABLE
        return set(saved)
    if isinstance(default, dict):
        if not isinstance(saved, dict):
            return _UNUSABLE
        if default:
            # fixed keys (configuration, curation status): take the saved
            # check for each, and nothing else
            return {
                k: saved[k] if isinstance(saved.get(k), bool) else v
                for k, v in default.items()
            }
        # open keys (categorical column filters): name -> chosen options
        if not all(
            isinstance(k, str) and isinstance(v, list)
            and all(isinstance(o, str) for o in v)
            for k, v in saved.items()
        ):
            return _UNUSABLE
        return {k: list(v) for k, v in saved.items() if v}
    if isinstance(default, str):
        return saved if isinstance(saved, str) else _UNUSABLE
    return _UNUSABLE


def _nullableValue(kind, saved):
    """A saved value for a filter that is off (None) by default, or _UNUSABLE.

        Params:
            kind (str): "text" for a string filter, "rgb" for an (r, g, b)
                color filter, each channel 0 to 255
            saved: the value the list layout saved
        Returns:
            the value to set, or _UNUSABLE to keep the filter off
    """
    if saved is None:
        return None
    if kind == "text":
        return saved if isinstance(saved, str) else _UNUSABLE
    if kind == "rgb":
        if (
            isinstance(saved, list) and len(saved) == 3
            and all(
                isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255
                for c in saved
            )
        ):
            return tuple(saved)
    return _UNUSABLE


class DataTable(QDockWidget):

    # A newly floated list gets at least this size. Docked lists can be
    # squeezed to ~90px wide by the dock area split, and a list dragged out
    # kept that squeezed size.
    FLOAT_MIN_WIDTH = 500
    FLOAT_MIN_HEIGHT = 640

    # Floor while DOCKED. Qt's own floor (90x129) leaves a docked list
    # unreadable, and the dock split used to squeeze lists there. Kept low
    # enough that side-by-side docked lists and the field still fit on small
    # screens.
    MIN_WIDTH = 200
    MIN_HEIGHT = 250

    # Floor while FLOATING. Deliberately much lower: a floated list sized by
    # hand is a choice, not an accident. One user keeps a three-row object list
    # floating to mark the p-stamp in progress, and the docked floor blocked
    # that. This floor only stops a floated list from vanishing under its own
    # title bar.
    FLOAT_SHRINK_MIN_WIDTH = 120
    FLOAT_SHRINK_MIN_HEIGHT = 100

    # gives every list a unique objectName; QMainWindow.saveState() cannot
    # restore a dock widget without one
    _name_counter = 0

    # A CLASS default, not only the instance one set in __init__, because
    # clearMenuBar deletes the instance attribute out from under us: it drops
    # every attribute pointing at a menubar action, and while the list floats
    # the dock button IS one. The class default shows through the hole that
    # leaves, so the readers below see None (rebuild it) rather than raising
    # AttributeError mid-transition (found 2026-08-27).
    _dock_button = None

    # The attributes that hold this list's filters, saved with the series'
    # list layout so a reopened list keeps them (filterState). Each list
    # names its own; a list with none saves nothing.
    FILTER_ATTRS = ()
    # filter attribute : the values it may take, for a filter that is one
    # of a few words (the Trace list's hidden filter)
    FILTER_CHOICES = {}
    # filter attribute : "text" or "rgb", for a filter that is None (off) by
    # default, so its default cannot say what form a saved value takes (the
    # Flag list's comment and color filters)
    FILTER_NULLABLE = {}

    def filterState(self) -> dict:
        """This list's filters as a JSON-friendly dict, for the list layout."""
        state = {}
        for attr in self.FILTER_ATTRS:
            value = getattr(self, attr)
            if isinstance(value, (set, frozenset)):
                value = sorted(value, key=str)
            elif isinstance(value, tuple):
                value = list(value)
            elif isinstance(value, dict):
                value = {
                    k: sorted(v, key=str) if isinstance(v, (set, list)) else v
                    for k, v in value.items()
                }
            state[attr] = value
        return state

    def applyFilterState(self, state) -> None:
        """Set the filters a filterState dict saved.

        Called by a list before it builds its menus and rows, so both show
        the filters. A value that does not fit the filter it names (a layout
        from another version, a damaged setting) leaves that filter at its
        default: a reopened list never fails to open over a filter.
        """
        if not isinstance(state, dict):
            return
        for attr in self.FILTER_ATTRS:
            if attr not in state:
                continue
            if attr in self.FILTER_NULLABLE:
                value = _nullableValue(self.FILTER_NULLABLE[attr], state[attr])
            else:
                value = _filterValue(getattr(self, attr), state[attr])
            if value is _UNUSABLE:
                continue
            if attr in self.FILTER_CHOICES and value not in self.FILTER_CHOICES[attr]:
                continue
            if attr == "re_filters" and not _compiles(value):
                continue
            # hiding no names is the default, so an empty one is usable
            if attr == "re_exclude_filters" and value and not _compiles(value):
                continue
            setattr(self, attr, value)

    def __init__(self, data_name : str, series : Series, mainwindow : QWidget, manager):
        """Create the object table dock widget.
        
            Params:
                data_name (str): the name of the type of data being displayed (object, trace, ztrace, section, or flag)
                series (Series): the Series object
                mainwindow (MainWindow): the main window the dock is connected to
                manager: the object table manager
        """
        # initialize the widget
        super().__init__(mainwindow)
        self.name = data_name
        self.series = series
        self.mainwindow = mainwindow

        # set desired format for widget
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)  # can be docked to right or left side
        self.setWindowTitle(f"{self.name.capitalize()} List")
        DataTable._name_counter += 1
        self.setObjectName(f"{self.name}-list-{DataTable._name_counter}")
        self.setMinimumSize(self.MIN_WIDTH, self.MIN_HEIGHT)

        # floating behavior: a real window (not an always-on-top tool
        # palette), a usable first-float size, and a way back to the dock
        self._float_size_applied = False
        self._dock_button = None
        self._real_window = False
        self.topLevelChanged.connect(self._onTopLevelChanged)

        # set defaults
        if "static_columns" not in dir(self): self.static_columns = []
        self.columns = self.series.getOption(f"{self.name}_columns")
        # check for missing default columns (the load already added them;
        # this covers a value set since then)
        defaults = self.series.getOption(f"{self.name}_columns", get_default=True)
        if addMissingColumns(self.columns, defaults):
            self.series.setOption(f"{self.name}_columns", self.columns)
        self.table = None
        self.process_check_event = False
        self.horizontal_headers = self.getHeaders()

        # create the main window widget
        self.main_widget = _ListBody()
        self.setWidget(self.main_widget)

        # save manager object
        self.manager = manager
    
    @property
    def series_states(self):
        """The undo history the edits go into (TableManager.series_states)."""
        return self.manager.series_states

    @contextmanager
    def undoStep(self):
        """One undo step for an edit of the series data.

        If the edit raises before it changes the objects, groups or columns,
        Undo and Redo go back to what they were. If it raises after, its step
        stays and the series is marked modified, so closing asks to save it.
        """
        states = self.series_states
        kept = states.keepRedo()
        states.addState()
        try:
            yield
        except BaseException:
            with suppress(BaseException):
                self.settleStep(states, kept, states.undos[-1].seriesDataChanged(self.series))
            raise

    def settleStep(self, states, kept : tuple, changed : bool):
        """Leave the history and the window right for what an edit changed.

            Params:
                states (SeriesStates): the history the edit's step went into
                kept (tuple): from states.keepRedo, called before the step
                changed (bool): True if the edit changed the series
        """
        if not changed:
            states.withdrawState(kept)
        if not self.showsOpenSeries():
            return
        if changed:
            self.mainwindow.seriesModified(True)
        else:
            self.mainwindow.checkActions()

    def showsOpenSeries(self) -> bool:
        """False once the list's series was closed or replaced in the window,
        which a progress update can do during an edit."""
        return self.mainwindow.series is self.series and not self.series.closed

    def _onTopLevelChanged(self, floating : bool):
        """Shape a list's floating life; runs on every float and re-dock.

        Floating: Qt makes a floating dock a TOOL window, which sits above its
        parent forever, so the main window could never cover a floated list
        even when focused. Swapping to plain window flags makes it an ordinary
        window with a native title bar. The cost is that dragging a native
        title bar cannot re-dock, so a "Dock this list" menubar action appears
        while floating; setFloating(False) still re-docks fine under the
        swapped flags. The flag change recreates the native window, so show()
        must follow. First float also raises any dimension below the float
        minimum; later floats keep the user's size (Qt restores the last
        floating geometry on its own).
        """
        # the dock-back icon first: _becomeRealWindow measures the menu bar
        # for the width floor, and the icon widens that bar (measured
        # 2026-08-26: 311px without it, 341px with)
        self._syncDockAction(floating)
        if floating:
            # NEVER reflag mid-drag: swapping window flags destroys and
            # recreates the native window under the cursor, which kills the
            # tear-out gesture, and docked lists could not be dragged out at
            # all. Wait for the release.
            self._whenMouseReleased(self._becomeRealWindow)
        else:
            self._real_window = False
            self.setMinimumSize(self.MIN_WIDTH, self.MIN_HEIGHT)
        sync_all = getattr(self.manager, "_syncTitleBars", None)
        if sync_all is not None:
            sync_all()

    def _whenMouseReleased(self, callback):
        """Run ``callback`` now, or after the mouse button is let go.

        A dock tear-out arrives with the left button still held; a float from
        code (restoreLayout, the tab double-click) arrives with no button.
        """
        from PySide6.QtWidgets import QApplication

        if not (QApplication.mouseButtons() & Qt.LeftButton):
            callback()
            return
        from PySide6.QtCore import QTimer

        timer = QTimer(self)
        timer.setInterval(30)

        def poll():
            if QApplication.mouseButtons() & Qt.LeftButton:
                return
            timer.stop()
            timer.deleteLater()
            if self.isFloating():   # the drag may have ended back in the dock
                callback()

        timer.timeout.connect(poll)
        timer.start()

    def _becomeRealWindow(self):
        """Turn this floating dock into an ordinary window. Idempotent.

        Called from two places: the deferred path below (an ordinary float,
        once the mouse is released) and the tab tear-out, which needs the
        real window IMMEDIATELY so the system can carry on the drag. The
        guard keeps the second call from re-showing and re-sizing what the
        first already built.

        The title bar widget clears FIRST: setTitleBarWidget recreates the
        native window and Qt hands the fresh one default (tool) flags, so
        clearing it after setWindowFlags un-did the flags (caught by
        test_code_driven_float_is_still_immediate when the slim bar landed).
        """
        if self._real_window and self.isFloating():
            return
        self._real_window = True
        if self.titleBarWidget() is not None:
            self.setTitleBarWidget(None)
        self.setWindowFlags(
            Qt.Window
            | Qt.WindowMinimizeButtonHint
            | Qt.WindowMaximizeButtonHint
            | Qt.WindowCloseButtonHint
        )
        self.show()
        if not self._float_size_applied:
            self._float_size_applied = True
            self.resize(
                max(self.width(), self.FLOAT_MIN_WIDTH),
                max(self.height(), self.FLOAT_MIN_HEIGHT)
            )
        # A floated list may be shrunk by hand well below the docked floor in
        # HEIGHT (a user's three-row list), but never so narrow that its own
        # menu bar clips: the width floor is the same menu-bar measure the
        # docked hint uses.
        menubar_width = self.main_widget.menuBar().sizeHint().width() + 8
        self.setMinimumSize(
            max(self.FLOAT_SHRINK_MIN_WIDTH, menubar_width),
            self.FLOAT_SHRINK_MIN_HEIGHT,
        )

    def syncDockedTitleBar(self):
        """Hide the title bar while this list shares a tab group.

        The tab already names the list, so the title bar under it was the same
        name again plus the float and close buttons, a second title for no
        gain. Closing moved to the tab's own X; floating is dragging the tab
        out. A list docked ALONE has no tab bar, so it keeps its title bar:
        without it there would be nothing to drag and no way to close. Floating
        lists always run with the native frame (None here); an empty QWidget is
        what Qt documents for suppressing a dock title bar.
        """
        if self.isFloating():
            # hands off: _becomeRealWindow owns the floating state, and any
            # window surgery here mid-drag would kill the tear-out gesture
            return
        mw = self.mainwindow
        # visible mates only: a closed dock stays tabified in Qt's eyes, and
        # counting it would strand the survivor without a title bar forever
        # Visible AND still docked. Qt keeps a torn-out dock in its
        # tabifiedDockWidgets list, so counting a floating mate left the
        # survivor with a hidden title bar after the other tab was undocked. A
        # closed dock lingers there too, which is what the visibility half
        # covers.
        tabbed = hasattr(mw, "tabifiedDockWidgets") and any(
            d.isVisible() and not d.isFloating()
            for d in mw.tabifiedDockWidgets(self)
        )
        if tabbed and self.titleBarWidget() is None:
            # tabs carry the name and the X; the title row disappears.
            # setFixedHeight(0), not a bare QWidget: a plain one reports a
            # height of -1 and Qt logs "Negative sizes are not possible"
            # while laying the dock out (measured 2026-08-26).
            spacer = QWidget(self)
            spacer.setFixedHeight(0)
            self.setTitleBarWidget(spacer)
            self._repolishTitle()
        elif not tabbed and self.titleBarWidget() is not None:
            # a lone list keeps Qt's ORIGINAL title bar. A slim tab-styled
            # bar was tried and looked worse.
            self.setTitleBarWidget(None)
            self._repolishTitle()

    def _repolishTitle(self):
        """Repaint after a title bar swap.

        Restoring the native title during a tab tear-out left it BLANK on the
        dark theme until something else repainted it: the app-level stylesheet
        does not re-resolve on a title-bar widget change, and the system drag
        starves the repaint. unpolish/polish forces the stylesheet pass,
        update() the paint.
        """
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def _dockIcon(self):
        """The dock-back icon: the restore glyph, bold and crisp.

        The same two-overlapping-squares shape as the title bar's own undock
        button. Coordinates are LOGICAL 16-space: a painter on a
        devicePixelRatio pixmap scales painting itself, so the device-space
        coordinates tried before drew double size and clipped to a corner
        fragment. Integer coords, no antialiasing: at 2x each 1-logical-px
        stroke lands on exactly two device pixels, which is what crisp means
        here.
        """
        from PySide6.QtCore import QLineF, QRectF
        from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

        pixmap = QPixmap(32, 32)          # 2x canvas; painting is 16-logical
        pixmap.setDevicePixelRatio(2.0)
        pixmap.fill(QColor(0, 0, 0, 0))
        color = self.palette().windowText().color()

        painter = QPainter(pixmap)
        pen = QPen(color, 1)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        # back square (6,3)-(13,10): top and right edges plus the two stubs
        # that vanish behind the front square
        painter.drawLines([
            QLineF(6, 3, 13, 3),          # top
            QLineF(13, 3, 13, 10),        # right
            QLineF(6, 3, 6, 5),           # left stub
            QLineF(11, 10, 13, 10),       # bottom stub
        ])
        painter.drawRect(QRectF(3, 6, 7, 7))   # the front square, whole
        painter.end()
        return QIcon(pixmap)

    def _syncDockAction(self, floating : bool):
        """Show an icon-only dock-back button while the list floats.

        An icon, not a text menu item, matching the undock affordance's
        vocabulary, leftmost in the bar. It is the menubar's FIRST ACTION, not
        a corner widget: a left corner widget OVERLAPS the first menu item on
        macOS instead of pushing it aside (the icon sat on "List"). An action
        gets real layout space, so the menus shift right of it. Rebuilds drop
        menubar actions, so membership is re-checked each float rather than
        trusted.
        """
        if floating:
            if self._dock_button is None:
                from PySide6.QtGui import QAction
                action = QAction(self.main_widget)
                action.setToolTip("Dock this list")
                action.triggered.connect(lambda: self.setFloating(False))
                self._dock_button = action
            # repainted on every float, so a theme switch recolors it: the icon
            # is drawn from the CURRENT palette, the same treatment as the
            # status bar's sidebar icon (the stock style icon was too small to
            # make out)
            self._dock_button.setIcon(self._dockIcon())
            menubar = self.main_widget.menuBar()
            actions = menubar.actions()
            if self._dock_button not in actions:
                menubar.insertAction(
                    actions[0] if actions else None, self._dock_button
                )
            self._dock_button.setVisible(True)
        elif self._dock_button is not None:
            self._dock_button.setVisible(False)

    def createMenus(self):
        """Create the menubar and context menu for the widget.

        This must be overwritten in child classes.
        """
        self.menubar = self.main_widget.menuBar()
        self.context_menu = QMenu(self)

    def _retireContextMenu(self):
        """Drop the previous context menu before a rebuild replaces it.

        Every subclass's createMenus assigns a fresh QMenu(self) and
        abandoned the old one as a live child of the dock. The trace list is
        the hot path: EVERY section step recreates it, so a tracing session
        stacked one full copy of the big trace menu per section stepped
        (found 2026-08-28).
        """
        from shiboken6 import isValid
        stale = getattr(self, "context_menu", None)
        if isinstance(stale, QMenu) and isValid(stale):
            stale.setParent(None)
            stale.deleteLater()

    def rebuildMenus(self):
        """Rebuild the menubar and put back what the rebuild is not aware of.

        Call this rather than createMenus. Subclasses own createMenus and
        every one of them starts by clearing the bar, which also takes the
        dock-back button: it lives in the menubar while the list floats but
        is not part of any menu definition, so nothing in createMenus knows
        to put it back.

        It used to simply stay gone. A floating list rebuilds its menus for
        ordinary reasons (List > Refresh, any filter or column change, and
        every section step for trace lists), and after any of them the list
        had no way back to the dock: the button was the only one, since a
        floating list's native title bar cannot re-dock it and its title-bar
        context menu is suppressed while floating. Worse, the attribute went
        with it, so the next float or dock raised AttributeError partway
        through _onTopLevelChanged and left the window half-transitioned
        (found 2026-08-27, shipped in 1.23.0-beta-3).
        """
        self._retireContextMenu()
        self.createMenus()
        self._syncDockAction(self.isFloating())
    
    def getHeaders(self):
        """Get the column headers for the table.
        
        This should be overwritten in child classes.
        """
        return self.static_columns + [k for k, v in self.columns if v]
    
    def getItems(self, container, item_type : str):
        """Get the QTableWidgetItem(s) for a data attribute.

        This must be overwritten in child classes.
        
            Params:
                container: the Python object that provides the necessary data
                item_type (str): the specific data to be retrieved
        """
        return QTableWidgetItem("")
    
    def setRow(self, container, row : int, resize=True):
        """Set the data for a row of the table.
        
            Params:
                container: the Python object that provides the necessary data
                row (int): the row to enter this data into
        """
        self.process_check_event = False
        col = 0

        for key in self.static_columns:
            items = self.getItems(container, key)
            for item in items:
                self.table.setItem(row, col, item)
                col += 1
        for key, b in self.columns:
            if b:
                items = self.getItems(container, key)
                for item in items:
                    self.table.setItem(row, col, item)
                    col += 1
        
        if resize:
            self.table.resizeColumnsToContents()
            self.table.resizeRowToContents(row)

        self.process_check_event = True
    
    def passesFilters(self, container):
        """Check if data passes the filters.

        This should be overwritten in child classes.
        
            Params:
                container: the Python object that provides the necessary data
        """
        return True

    def getFiltered(self, data_list : list = []):
        """Get the data that pass the filters.
        
        This might be overwritten in child classes.

        Params:
            data_list (list): the list of data to filter
        """
        filtered_list = []
        for item in data_list:
            if self.passesFilters(item):
                filtered_list.append(item)
        
        return filtered_list

    def updateData(self):
        """Update the data for the table.
        
        This must be overwritten in child classes.
        """

    def clearRows(self):
        """Empty the list; the next createTable fills it again."""
        if self.table is not None:
            self.table.setRowCount(0)

    def createTable(self, progress=None):
        """Create the table widget.
        
        This function is primarily involved in creating the GUI. It does not handle a significant amount of logic.
        """
        # close an existing table and save scroll position
        if self.table is not None:
            vscroll = self.table.verticalScrollBar()
            scroll_pos = vscroll.value()
            self.table.close()
        else:
            scroll_pos = 0

        # update the columns
        self.columns = self.series.getOption(f"{self.name}_columns")

        # establish table headers
        self.horizontal_headers = self.getHeaders()
        
        # filter the data
        filtered_data = self.getFiltered()

        # create the table object
        self.table = CopyTableWidget(self, len(filtered_data), len(self.horizontal_headers), self.main_widget)

        # bound how many rows resizeColumnsToContents() samples. By default Qt
        # measures the text of up to 1000 rows per column on every resize (and
        # a resize runs on table creation and on every incremental row update),
        # which is expensive with thousands of objects. Sampling the first ~100
        # rows keeps column widths sensible at a fraction of the cost.
        self.table.horizontalHeader().setResizeContentsPrecision(100)

        # connect table functions
        self.table.mouseDoubleClickEvent = self.mouseDoubleClickEvent
        self.table.backspace = self.backspace
        self.table.itemChanged.connect(self.itemChanged)

        # format table
        # self.table.setWordWrap(False)
        self.table.setShowGrid(False)  # no grid
        self.table.setAlternatingRowColors(True)  # alternate row colors
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)  # cannot be edited
        self.table.setHorizontalHeaderLabels(self.horizontal_headers)  # titles
        self.table.verticalHeader().hide()  # no veritcal header
        
        # fill in object data
        if progress is not None:
            progress.setLabelText(f"Building {self.name} list...")
        for r, n in enumerate(filtered_data):
            self.setRow(n, r, resize=False)
            if progress is not None:
                # Keep the dialog open through sizing and menu construction.
                percent = (r + 1) * 99 // len(filtered_data)
                if percent != progress.value():
                    progress.setValue(percent)

        # format rows and columns
        self.table.resizeColumnsToContents()
        self.table.resizeRowsToContents()

        # set the saved scroll value
        self.table.verticalScrollBar().setValue(scroll_pos)

        # set table as central widget
        self.main_widget.setCentralWidget(self.table)

        # set the title
        self.updateTitle()

        # update the menus
        self.rebuildMenus()

    def updateTitle(self):
        """Update the title of the widget."""
        self.setWindowTitle(f"{self.name.capitalize()} List")
        
    # No resizeEvent override on purpose. The table is main_widget's CENTRAL
    # WIDGET (createTable), so the layout already sizes it to the space under
    # the menu bar. An old override resized it by hand to the DOCK's height
    # minus a guessed 20px, which ignored the real title bar and menu bar:
    # docked, the table ran past its viewport and the last rows could not be
    # scrolled to (undocking changed the geometry enough to hide it). The
    # layout needs no help.

    def selectedRows(self):
        """Get the indices of the rows the user has selected, without repeats.

        These lists are ``SelectItems``/``ExtendedSelection``, so
        ``selectedIndexes()`` yields one index per selected *cell*: selecting a
        single row of a six-column list returns five indexes (one per
        selectable column), and every one of them reports the same ``row()``.
        A ``getSelected`` built directly on ``selectedIndexes()`` therefore
        returns each item once per column, which multiplies any caller that
        accumulates (``section.brightness += b`` ran five times for one
        selected row) and breaks every ``len(...) == 1`` single-selection
        guard.

        Order is preserved -- these row indices drive user-facing lists,
        dialog prefills that read element [0], and log entries, so the result
        has to be stable and in the order Qt reported, not a bare ``set``.

            Returns:
                (list): the selected row indices, de-duplicated, in order
        """
        table = self.table
        if table is None:
            return []
        return list(dict.fromkeys(i.row() for i in table.selectedIndexes()))

    def getSelected(self, single=False):
        """Get the selected data item(s).

        Must be overwritten in child classes.

            Params:
                single (bool): True if only accept single selection
        """
        pass

    def selectAll(self):
        """Select every row currently displayed in the list.

        Reached by Ctrl+A when this list has focus, through
        MainWindow.selectAll. As with invertSelection below, "every row" means
        the rows that passed the list's active filters -- a filtered-out row is
        not in the table and cannot be selected here.

        Selects rows in the list only; it does not push a trace selection into
        the field, which is what clicking rows already does.
        """
        if self.table is not None:
            self.table.selectAll()

    def deselectAll(self):
        """Clear the list's row selection.

        Reached by Ctrl+D when this list has focus, through
        MainWindow.deselectAll.
        """
        if self.table is not None:
            self.table.clearSelection()

    def invertSelection(self):
        """Invert the table's row selection.

        Every displayed row that is not currently selected becomes selected,
        and vice versa. The table only ever holds the rows that pass the list's
        active filters (see createTable/getFiltered), so this inverts against
        the VISIBLE/FILTERED set -- filtered-out rows are not in the table and
        can never be selected here. Whole rows are (de)selected, matching how a
        user rubber-band selects in these lists.

        Shared by the QTableWidget-backed lists (trace, z-trace, section,
        flag). The object list is model-backed and overrides this with its own
        selection-model implementation.
        """
        table = self.table
        if table is None:
            return

        model = table.model()
        last_col = table.columnCount() - 1
        if model is None or last_col < 0:
            return

        selected_rows = {i.row() for i in table.selectedIndexes()}

        selection = QItemSelection()
        for r in range(table.rowCount()):
            if r not in selected_rows:
                selection.select(model.index(r, 0), model.index(r, last_col))

        table.selectionModel().select(
            selection, QItemSelectionModel.ClearAndSelect
        )
    
    def _titleBarContextMenu(self, event) -> bool:
        """Show the undock/close menu on a docked list's TITLE BAR
        right-click. Returns True when it showed the menu; content clicks
        and any click on a floating list return False, so content keeps the
        trace/object menu and a floating frame keeps the OS's own. The menu
        is kept as an attribute so the tests can reach what popup() shows."""
        # floating lists run under the native frame, whose right-click is
        # the OS's; their road back is the "Dock this list" menubar button
        if (
            event is None or self.isFloating()
            or self.main_widget.geometry().contains(event.pos())
        ):
            return False
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.addAction("Undock this list", lambda: self.setFloating(True))
        menu.addAction("Close this list", self.close)
        self._titlebar_menu = menu
        menu.popup(event.globalPos())
        return True

    def contextMenuEvent(self, event=None):
        """Executed when button is right-clicked: pulls up menu for user."""
        if self._titleBarContextMenu(event):
            return
        super().contextMenuEvent(event)

        items = self.getSelected()
        if not items:
            return

        self.context_menu.exec(event.globalPos())   

    def itemChanged(self, item : QTableWidgetItem):
        """User checked a checkbox.

        Should be overwritten in future classes
        
            Params:
                item (QTableWidgetItem): the item that was checked
        """
        pass

    def refresh(self):
        """Refresh the object lists."""
        self.manager.refresh()
    
    def refreshColumns(self):
        """Apply column changes made in Options or another list of this type."""
        columns = self.series.getOption(f"{self.name}_columns")
        if comparable_option(columns) != comparable_option(self.columns):
            # Object lists reconcile user columns from this cache during rebuild.
            self.columns = columns
            self.manager.recreateTable(self)

    def setColumns(self):
        """Set the columns to display."""
        key = f"{self.name}_columns"
        opening = self.series.getOption(key)
        response, confirmed = TableColumnsDialog(self, opening).exec()
        if not confirmed or comparable_option(response) == comparable_option(opening):
            return

        with user_action():
            self.series.setOption(key, response.copy())
        self.mainwindow.seriesModified(self.series.modified)
        self.refreshColumns()
        for other in self.manager.tables[self.name]:
            if other is not self:
                other.refreshColumns()

    def export(self):
        """Export datatable as a csv file."""

        ## Query user for location
        file_path = FileDialog.get(
            "save",
            self,
            "Save List",
            file_name=f"{self.name}.csv",
            filter="Comma Separated Values (*.csv)"
        )
        if not file_path:
            return
        
        ## A with-block: the handle leaked on any mid-export exception and
        ## the partial file stayed locked on Windows (found 2026-08-28)
        with open(file_path, "w", encoding="utf-8", newline="") as csv_file:
            self._writeCsv(csv_file)

    def _writeCsv(self, csv_file):
        """Write the visible table into an open file object."""
        writer = csv.writer(csv_file)
        ## Headers first
        items = []
        checkable = []
        
        for c in range(self.table.columnCount()):
            
            header_item = self.table.horizontalHeaderItem(c)
            header_title = header_item.text()

            ## Track checkbox cols, whose cells have no text
            if header_title in CHECKBOX_EXPORT_COLUMNS:
                checkable.append(c)
            
            items.append(header_title)
            
        writer.writerow(items)
        
        ## Then data
        for r in range(self.table.rowCount()):
            
            items = []
            
            for c in range(self.table.columnCount()):

                cell = self.table.item(r, c)
                # None for a text cell, such as a user column named "CR"
                check_state = cell.data(Qt.CheckStateRole)
                
                if c in checkable and check_state is not None:

                    cell_text = checkboxExportText(check_state)

                else:

                    cell_text = cell.text()

                items.append(cell_text)
                
            writer.writerow(items)

    def backspace(self):
        """Called when user hits delete or backspace.
        
        Should be overwritten in child classes.
        """
        pass

    def copy(self):
        """Copy text from the table"""
        return self.table.copy()
    
    def closeEvent(self, event):
        """Remove self from manager table list."""
        self.manager.tables[self.name].remove(self)
        super().closeEvent(event)
        # a tab group that shrank to one list gets its title bar back. The
        # hide() runs first: Qt hides a closed widget only after this event
        # returns, and the sync's visible-mates check must not count this one.
        self.hide()
        sync_all = getattr(self.manager, "_syncTitleBars", None)
        if sync_all is not None:
            sync_all()
        # A closed list is GONE: newTable always builds fresh, so nothing
        # ever reshows this one, and without the deleteLater every closed
        # list (and every list a series switch closes) stayed a hidden child
        # of the window for the app's lifetime, pinning its table, its
        # menus, and the whole old manager/series graph (found 2026-08-28).
        # Deferred, so the sync above and Qt's own close handling finish
        # against a live widget.
        self.deleteLater()

