from PySide6.QtWidgets import (
    QTableWidgetItem, 
    QWidget, 
    QMenu, 
)

from .data_table import DataTable
from PyReconstruct.modules.gui.utils import sortList

from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.filters import passesFilters
from PyReconstruct.modules.gui.utils import (
    populateMenuBar,
    clearMenuBar,
    populateMenu,
    notify
)
from PyReconstruct.modules.gui.dialog import (
    QuickDialog,
)

def endPointIndex(points : list, last : bool = False):
    """The index of the point a z-trace's Find goes to, or None.

    The first point is on the z-trace's lowest section and the last point
    on its highest, the sections the list's Start and End columns show,
    whichever way the z-trace was drawn. A section with several points
    gives its earliest point for the first and its latest for the last.

        Params:
            points (list): the z-trace's (x, y, section) points
            last (bool): True for the last point, False for the first
        Returns:
            (int): the index in points, or None for no points
    """
    if not points:
        return None
    sections = [snum for x, y, snum in points]
    if last:
        target = max(sections)
        return len(sections) - 1 - sections[::-1].index(target)
    return sections.index(min(sections))


class ZtraceTableWidget(DataTable):

    FILTER_ATTRS = ("re_filters", "group_filters")

    def __init__(self, series : Series, mainwindow : QWidget, manager, filters=None):
        """Create the object table dock widget.
        
            Params:
                series (Series): the series object
                mainwindow (QWidget): the main window the dock is connected to
                manager: the object table manager
        """
        self.re_filters = set([".*"])
        self.group_filters = set()
        self.applyFilterState(filters)

        super().__init__("ztrace", series, mainwindow, manager)
        self.static_columns = ["Name"]
        self.createTable()

        self.show()
    
    def getItems(self, ztrace_name : str, item_type : str):
        """"""
        items = []

        if item_type == "Name":
            items.append(QTableWidgetItem(ztrace_name))
        elif item_type == "Start":
            s = self.series.data.getZtraceStart(ztrace_name)
            items.append(QTableWidgetItem(
                str(s)
            ))
        elif item_type == "End":
            e = self.series.data.getZtraceEnd(ztrace_name)
            items.append(QTableWidgetItem(
                str(e)
            ))
        elif item_type == "Distance":
            d = self.series.data.getZtraceDist(ztrace_name)
            items.append(QTableWidgetItem(
                str(round(d, 5))
            ))
        elif item_type == "Groups":
            g = self.series.ztrace_groups.getObjectGroups(ztrace_name)
            g = ", ".join(g)
            items.append(QTableWidgetItem(g))
        elif item_type == "Alignment":
            items.append(QTableWidgetItem(self.series.getAttr(ztrace_name, "alignment", ztrace=True)))
        
        return items
    
    def setRow(self, ztrace_name : str, row : int, resize=True):
        """Populate a row with trace item data.
        
            Params:
                ztrace_name (str): the name of the ztrace
                row (int): the row to insert the data
        """
        if ztrace_name not in self.series.ztraces:
            self.table.removeRow(row)
        else:
            while row > self.table.rowCount()-1:
                self.table.insertRow(self.table.rowCount())
            super().setRow(ztrace_name, row, resize)
    
    def createMenus(self):
        """Create the menu for the trace table widget."""
        # Create menubar menu
        menubar_list = [
            {
                "attr_name": "listmenu",
                "text": "List",
                "opts":
                [
                    ("refresh_act", "Refresh", "", self.refresh),
                    ("setcolumns_act", "Set columns...", "", self.setColumns),
                    ("export_act", "Export...", "", self.export),
                ]
            },
            {
                "attr_name": "filtermenu",
                "text": "Filter",
                "opts":
                [
                    ("refilter_act", "Regex filter...", "", self.setREFilter),
                    ("groupfilter_act", "Group filter...", "", self.setGroupFilter)
                ]
            },
            {
                "attr_name": "findmenu",
                "text": "Find",
                "opts":
                [
                    ("findfirst_act", "Go to first point", "", self.findFirst),
                    ("findlast_act", "Go to last point", "", self.findLast)
                ]
            }
        ]
        # create the menubar object
        self.menubar = self.main_widget.menuBar()
        clearMenuBar(self, self.menubar)
        self.menubar.setNativeMenuBar(False) # attach menu to the window
        # fill in the menu bar object
        populateMenuBar(self, self.menubar, menubar_list)

        # create the right-click menu -- the shared z-trace menu (also used in
        # the field) plus the list-only table ops whose handlers belong to THIS
        # table, mounted in the standard bottom utility slot.
        list_ops = [
            ("invertztraceselection_act", "Invert selection", "", self.invertSelection),
            ("copyztracerow_act", "Copy z-trace values", "", self.table.copy),
        ]
        context_menu_list = self.mainwindow.field.getZtraceMenu(list_ops=list_ops)
        self.context_menu = QMenu(self)
        populateMenu(self, self.context_menu, context_menu_list)
            
    def passesFilters(self, name : str):
        """Determine if an object will be displayed in the table based on existing filters.
        
            Params:
                ztrace_name (str): the name of the ztrace
        """
        # check groups
        filters_len = len(self.group_filters)
        if filters_len != 0:
            groups = self.series.ztrace_groups.getObjectGroups(name)
            groups_len = len(groups)
            union_len = len(groups.union(self.group_filters))
            if union_len == groups_len + filters_len:  # intersection does not exist
                return False
        
        # check regex
        if not passesFilters(name, self.re_filters):
            return False

        return True
    
    def getFiltered(self):
        """Get the list of filtered ztraces."""
        ztrace_names = sortList(list(self.series.ztraces.keys()))
        passing = []
        
        for n in ztrace_names:
            if self.passesFilters(n):
                passing.append(n)
        
        return passing

    def updateTitle(self):
        """Update the title of the table."""
        is_regex = tuple(self.re_filters) != (".*",)
        is_group = bool(self.group_filters)

        title = "Z-trace List "
        if any((is_regex, is_group)):
            strs = []
            if is_regex: strs.append("regex")
            if is_group: strs.append("groups")
            title += f"(Filtered by: {', '.join(strs)})"
        
        self.setWindowTitle(title)
    
    def updateData(self, ztrace_names : set):
        """Update the specified ztraces."""
        for name in ztrace_names:
            r, is_in_table = self.table.getRowIndex(name)
            # a z-trace the regex or group filters hide stays off the list,
            # as it is after a full rebuild
            if name in self.series.ztraces and not self.passesFilters(name):
                if is_in_table:
                    self.table.removeRow(r)
                continue
            if not is_in_table:
                self.table.insertRow(r)
            self.setRow(name, r)
        
        self.mainwindow.checkActions()
    
    def getSelected(self, single=False):
        """Get the ztrace names that iare selected by the user."""
        selected_rows = self.selectedRows()
        if len(selected_rows) < 1:
            return
        selected = [
            self.table.item(r, 0).text() for r in selected_rows
        ]

        if single:
            if len(selected) != 1:
                notify("Please select only one ztrace for this option.")
                return
            else:
                return selected[0]
        else:
            return selected
    
    def backspace(self):
        """Called when backspace is pressed."""
        self.mainwindow.field.deleteZtrace()

    def mouseDoubleClickEvent(self, event):
        """Go to the first point of the z-trace double-clicked.

        The row is the one under the pointer, not the selection. The pointer
        must be on a cell of the row, in any column, so a double-click on
        empty space below the rows or beside the last column goes nowhere.
        """
        index = self.table.indexAt(event.position().toPoint())
        if not index.isValid():
            return
        item = self.table.item(index.row(), 0)
        if item is None:
            return
        self.goToPoint(item.text())

    def findFirst(self):
        """Go to the first point of the selected z-trace.

        None means no row or several rows; an empty name is a z-trace.
        """
        name = self.getSelected(single=True)
        if name is not None:
            self.goToPoint(name)

    def findLast(self):
        """Go to the last point of the selected z-trace."""
        name = self.getSelected(single=True)
        if name is not None:
            self.goToPoint(name, last=True)

    def goToPoint(self, name : str, last : bool = False):
        """Show the first or last point of a z-trace in the field.

        The section change goes through the main window, as paging does,
        so the section being left is saved first.

            Params:
                name (str): the name of the z-trace
                last (bool): True for the last point, False for the first
        """
        mainwindow = self.mainwindow
        series = self.series
        ztrace = series.ztraces.get(name)
        index = endPointIndex(ztrace.points, last) if ztrace else None
        if index is None:
            return
        snum = ztrace.points[index][2]
        if snum not in series.sections:
            notify(f"Section {snum} of z-trace {name} is not in this series.")
            return

        mainwindow.changeSection(snum)
        # the change is refused while a series opens or closes; if the field
        # is still on another section, it leaves the view as it is
        if mainwindow.field.findZtracePoint(ztrace, index):
            mainwindow.field.setFocus()

    # MENU-RELATED FUNCTIONS   
    
    def setREFilter(self):
        """Set a new regex filter for the list."""
        # get a new filter from the user
        structure = [
            ["Enter the regex filter(s) below"],
            [("multitext", self.re_filters)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Regex Filters")
        if not confirmed:
            return
        
        self.re_filters = set(response[0] if response[0] else [".*"])
        self.re_filters = set([s.replace("#", "[0-9]") for s in self.re_filters])

        # call through manager to update self
        self.manager.recreateTable(self)
    
    def setGroupFilter(self):
        """Set a new group filter for the list."""
        # get a new filter from the user
        structure = [
            ["Enter the group filter(s) below"],
            [("multitext", self.group_filters)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Group Filters")
        if not confirmed:
            return
        
        self.group_filters = set(response[0])
        
        # call through manager to update self
        self.manager.recreateTable(self)
