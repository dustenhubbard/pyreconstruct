import csv
import re

from PySide6.QtWidgets import (
    QTableWidgetItem,
    QWidget,
    QInputDialog,
    QMenu,
    QApplication,
    QAbstractItemView,
)
from PySide6.QtGui import (
    QPalette,
    QColor
)
from PySide6.QtCore import Qt, QItemSelection, QItemSelectionModel

from .data_table import DataTable, CHECKBOX_EXPORT_COLUMNS, checkboxExportText
from .object_model import ObjectTableModel, ObjectTableView
from PyReconstruct.modules.gui.utils import sortList

from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.filters import passesFilters
from PyReconstruct.modules.gui.utils import (
    populateMenuBar,
    clearMenuBar,
    populateMenu,
    notify,
)
from PyReconstruct.modules.gui.dialog import (
    QuickDialog,
    FileDialog
)


def invert_object_rows(row_names : list, selected : set):
    """Return the row indices to select when inverting an object selection.

    Every row that is not currently selected becomes selected. Object rows are
    freely selectable in the list (no lock restriction), so nothing is excluded
    here -- this matches the object list's existing selection behavior.

        Params:
            row_names (list): object name at each row, in row order
            selected (set): names of the currently selected objects
        Returns:
            (list): the row indices that should end up selected
    """
    return [r for r, name in enumerate(row_names) if name not in selected]


# shown under the two lists of the Regex Filters dialog
REGEX_FILTER_HELP = (
    "Each line is a regular expression that must match the whole name.\n"
    "# stands for one digit. Leave Show empty to start from every name.\n"
    "A name that matches a Hide line is hidden, even if it matches Show.\n"
    "\n"
    "Show d##  →  d01 and d02, but not d01sp01\n"
    "Hide d03  →  every name except d03\n"
    "Show d.*  and  Hide .*sp.*  →  names starting with d, without sp"
)


class ObjectTableWidget(DataTable):

    # the selected traces filter is saved too, as a mode: its names follow
    # the field's selection (TableManager.newTable fills them in)
    FILTER_ATTRS = (
        "re_filters", "re_exclude_filters", "tag_filters", "group_filters",
        "config_filters", "cr_status_filter", "cr_user_filters", "user_col_filters",
        "host_filters", "direct_hosts_only",
    )
    
    def __init__(self, series : Series, mainwindow : QWidget, manager, hidden=False, selected_names=None, filters=None):
        """Create the object table dock widget.
        
            Params:
                series (Series): the Series object
                mainwindow (MainWindow): the main window the dock is connected to
                manager: the object table manager
                selected_names (set): when given, open with the selected
                    traces filter on, showing these object names
                filters (dict): the filters to open with (filterState)
        """
        # set the filter defaults
        self.re_filters = set([".*"])
        # names that match any of these are hidden, whatever re_filters shows
        self.re_exclude_filters = set()
        self.tag_filters = set()
        self.group_filters = set()
        self.config_filters = {
            "closed"         : True,
            "open"           : True,
            "mixed"          : True
        }
        self.cr_status_filter = {
            "Blank"          : True,
            "Needs curation" : True,
            "Curated"        : True
        }
        self.cr_user_filters = set()
        self.user_col_filters = {}
        self.host_filters = set()
        self.direct_hosts_only = False
        self.applyFilterState(filters)
        # the selected traces filter: show only the objects with a trace
        # selected in the field (fork #438); the manager keeps the names
        # current as the selection changes
        self.selected_only = selected_names is not None
        self.selected_names = set(selected_names or ())

        super().__init__("object", series, mainwindow, manager)
        self.static_columns = ["Name"]
        self.createTable()

        if hidden:
            self.hide()
        else:
            self.show()
    
    def createMenus(self):
        """Create the menu for the object table widget."""
        # get the actions to edit the user columns
        def getCall(col_name):
            return (
                lambda : self.mainwindow.field.editUserCol(
                    col_name=col_name
                )
            )
        edit_user_cols = []
        n = 0
        for col_name in self.series.user_columns:
            edit_user_cols.append(
                (f"edit_user_col_{n}_act", col_name, "", getCall(col_name))
            )
        
        # create the submenu for adding categorical column filters
        def getCall(col_name, opt_name):
            return (lambda : self.toggleUserColFilter(
                col_name=col_name, 
                opt_name=opt_name, 
            ))
        filter_submenus = [
            ("clearusercolfilters_act", "Clear all", "", self.clearUserColFilters)
        ]
        menu_i = 0  # keep track of numbers for unique attribute
        opts_i = 0
        for col_name, opts in self.series.user_columns.items():
            d = {
                "attr_name": f"filter_user_col_{menu_i}_menu",
                "text": col_name,
                "opts": []
            }
            menu_i += 1
            for opt in opts:
                cb_str = "checkbox"
                if col_name in self.user_col_filters and opt in self.user_col_filters[col_name]:
                    cb_str += "-True"
                d["opts"].append(
                    (f"filter_user_col_{opts_i}_act", opt, cb_str, getCall(col_name, opt))
                )
                opts_i += 1
            filter_submenus.append(d)

        # Create menubar menu
        menubar_list = [
            {
                "attr_name": "listmenu",
                "text": "List",
                "opts":
                [
                    ("refresh_act", "Refresh", "", self.refresh),
                    # set-columns lives once now, in the Columns menu below
                    # (it previously appeared here too, sharing columns_act).
                    ("export_act", "Export...", "", self.export),
                ]
            },
            {
                "attr_name": "selectionmenu",
                "text": "Selection",
                "opts":
                [
                    ("invertobjselection_act", "Invert selection", "", self.invertSelection),
                    None,
                    # The object list's OWN menubar, a third surface for three of
                    # the visibility commands (distinct QActions, hence the _act1
                    # names). It offers the isolate, so it offers the inverse:
                    # leaving "Restore previous visibility" off the one menu that
                    # can start an isolate would be the same one-way trap the
                    # restore exists to close. Labels track the context menu's --
                    # "Unhide all objects", not "Show all objects", so one verb
                    # means one thing on every surface. Enabled state is resynced
                    # from `aboutToShow` below (a menubar menu is always on
                    # screen, so build-time state is never enough).
                    ("hideotherobj_act1", "Hide other objects", "", self.mainwindow.field.hideOtherObjects),
                    ("restorevisibility_act1", "Restore previous visibility", "", self.mainwindow.field.restorePreviousVisibility),
                    ("hideallobj_act1", "Hide all objects", "", self.mainwindow.field.hideAllObjects),
                    ("showallobj_act1", "Unhide all objects", "", self.mainwindow.field.unhideAllObjects),
                ]
            },
            {
                "attr_name": "filtermenu",
                "text": "Filter",
                "opts":
                [
                    (
                        "selectedonlyfilter_act",
                        "Selected traces only",
                        "checkbox-True" if self.selected_only else "checkbox",
                        self.toggleSelectedOnly
                    ),
                    None,
                    ("refilter_act", "Regex filter...", "", self.setREFilter),
                    ("groupfilter_act", "Group filter...", "", self.setGroupFilter),
                    ("tagfilter_act", "Tag filter...", "", self.setTagFilter),
                    ("crstatusfilter_act", "Curation filter...", "", self.setCRFilter),
                    ("configfilter_act", "Configuration filter...", "", self.setConfigurationFilter),
                    ("hostfilter_act", "Host filter...", "", self.setHostFilter),
                    {
                        "attr_name": "usercolfiltersmenu",
                        "text": "Categorical column filters",
                        "opts": filter_submenus
                    }
                ]
            },
            {
                "attr_name": "findmenu",
                "text": "Find",
                "opts":
                [
                    ("findfirst_act", "Go to first contour", "", self.findFirst),
                    ("findlast_act", "Go to last contour", "", self.findLast)
                ]
            },
            {
                "attr_name": "groupmenu",
                "text": "Groups",
                "opts":
                [
                    ("renamegroup_act", "Rename group...", "", self.renameGroup),
                    ("deletegroup_act", "Delete group...", "", self.deleteGroup)
                ]
            },
            {
                "attr_name": "columnsmenu",
                "text": "Columns",
                "opts":
                [
                    ("columns_act", "Set columns...", "", self.setColumns),
                    None,
                    ("addcolumn_act", "Create categorical column...", "", self.mainwindow.field.addUserCol),
                    ("removecolumn_act", "Delete categorical column...", "", self.removeUserCol),
                    None,
                    {
                        "attr_name": "editcolumn_menu",
                        "text": "Edit column",
                        "opts": edit_user_cols
                    },
                    None,
                    ("exportcolumns_act", "Export user columns...", "", self.exportUserColText),
                    ("importcolumns_act", "Import user columns...", "", self.importUserColText),
                ]
            }
        ]
        # create the menubar object
        self.menubar = self.main_widget.menuBar()
        clearMenuBar(self, self.menubar)
        self.menubar.setNativeMenuBar(False) # attach menu to the window
        # fill in the menu bar object
        populateMenuBar(self, self.menubar, menubar_list)

        # create the right-click menu -- the object-list-only table ops
        # ("Invert selection" + "Copy object values") are table selection /
        # clipboard ops, so they can't live in the shared field object menu;
        # they are passed in and mounted in the standard bottom utility slot
        # (second-from-bottom, above the destructive group), so row 1 of the
        # list menu is "Edit object attributes..." rather than plumbing.
        # The visibility rows come from the shared menu.
        list_ops = [
            ("invertobjselection_act1", "Invert selection", "", self.invertSelection),
            ("copyobjrow_act", "Copy object values", "", self.table.copy),
        ]
        # is_in_field=False: this dock lives inside the main window, so a keyed
        # row built here would be a second claimant on the same sequence in the
        # same shortcut scope, and Qt fires neither of an ambiguous pair. The
        # field's copy keeps the key and reaches this dock through it. Same rule
        # the trace list already follows.
        context_menu_list = self.mainwindow.field.getObjMenu(
            list_ops=list_ops, is_in_field=False
        )
        self.context_menu = QMenu(self)
        populateMenu(self, self.context_menu, context_menu_list)

        # Gray out export formats whose optional dependency is missing
        # (e.g. Collada/.dae without 'pycollada', as in frozen builds).
        from PyReconstruct.modules.gui.main.context_menu_list import (
            disable_unavailable_export_formats,
        )
        disable_unavailable_export_formats(self)

        # The menubar's "Selection" menu carries the second copy of
        # "Restore previous visibility" (restorevisibility_act1). A menubar menu
        # is always on screen, so aboutToShow is its equivalent of the context
        # menu's open event. Sync once now as well, so the row is correct before
        # the menu has ever been opened.
        self.selectionmenu.aboutToShow.connect(self.syncVisibilityActions)
        self.syncVisibilityActions()

    def syncVisibilityActions(self):
        """Bring this widget's visibility actions in line with the live field.

        Only "Restore previous visibility" needs it so far: it depends on a
        snapshot taken by "Hide other objects" and consumed by the restore, so its
        enabled state cannot be decided when the menu is built.
        """
        # Local import for the same reason createMenus uses one: gui.main imports
        # gui.table, so a module-level import here would be circular.
        from PyReconstruct.modules.gui.main.context_menu_list import (
            sync_restore_visibility_action,
        )
        sync_restore_visibility_action(
            self, self.mainwindow.field.visibility_snapshot
        )

    def contextMenuEvent(self, event=None):
        """Resync the runtime-dependent object actions, then open the menu.

        This menu is built once in createMenus and reused, so an action whose
        enabled state depends on live state has to be resynced on every open. The
        field menu's copy gets the same treatment from MainWindow.checkActions,
        which runs on every field right-click.
        """
        self.syncVisibilityActions()
        super().contextMenuEvent(event)

    def updateTitle(self):
        """Update the title of the table."""
        is_regex = (
            tuple(self.re_filters) != (".*",) or bool(self.re_exclude_filters)
        )
        is_tag = bool(self.tag_filters)
        is_group = bool(self.group_filters)
        is_cr = dict(self.columns)["Curate"] and (
            bool(self.cr_user_filters) or not all(self.cr_status_filter.values())
        )
        is_user_col = bool(self.user_col_filters)
        is_selected = self.selected_only

        title = "Object List "
        if any((is_selected, is_regex, is_tag, is_group, is_cr, is_user_col)):
            strs = []
            if is_selected: strs.append("selected traces")
            if is_regex: strs.append("regex")
            if is_tag: strs.append("tags")
            if is_group: strs.append("groups")
            if is_cr: strs.append("curation")
            if is_user_col: strs.append("categorical columns")
            title += f"(Filtered by: {', '.join(strs)})"
        
        self.setWindowTitle(title)
    
    def getHeaders(self):
        """Get the headers for the table."""
        self.curate_column = None
        h = ["Name"]
        for key, b in self.columns:
            if b and key == "Range":
                h.append("Start")
                h.append("End")
            elif b and key == "Curate":
                self.curate_column = len(h)
                h.append("CR")
                h.append("Status")
                h.append("User")
                h.append("Date")
            elif b:
                h.append(key)
        return h
    
    def getItems(self, name : str, item_type : str):
        """Get the QTableWidgetItem(s) for an attribute of an object.

        No items for an object that has already left the series data. A row
        can be queried in that state: beginRemoveRows makes an attached
        view's selection model call the model's flags()/data() for the
        departing row while its name is still in the model but its data is
        gone from ``series.data["objects"]``, so this method would be
        computing columns for an object that no longer exists (user crash
        report: joining the None the old getTags returned for the Trace tags
        column; the rounded numeric columns fail the same way on
        ``round(None)``). The model treats an itemless row as "no cell
        here"; updateData decides removal from ``exists_in_series`` itself,
        never from here.

            Params:
                name (str): the name of the object to retrieve the data for
                item_type (str): the specific data to be retrieved
        """
        if name not in self.series.data["objects"]:
            return []
        items = []
        if item_type == "Name":
            
            items.append(QTableWidgetItem(name))
            
        elif item_type == "Range":
            
            items.append(QTableWidgetItem(str(self.series.data.getStart(name))))
            items.append(QTableWidgetItem(str(self.series.data.getEnd(name))))
            
        elif item_type == "Count":
            
            items.append(QTableWidgetItem(str(self.series.data.getCount(name))))
            
        elif item_type == "Flat area":
            
            items.append(QTableWidgetItem(str(round(self.series.data.getFlatArea(name), 5))))
            
        elif item_type == "Volume":
            
            items.append(QTableWidgetItem(str(round(self.series.data.getVolume(name), 5))))
            
        elif item_type == "Radius":
            
            items.append(QTableWidgetItem(str(round(self.series.data.getAvgRadius(name), 5))))
            
        elif item_type == "Host":
            
            items.append(QTableWidgetItem(", ".join(self.series.getObjHosts(name))))
            
        elif item_type == "Superhosts":
            
            hosts = self.series.getObjHosts(name, True, True)
            items.append(QTableWidgetItem(", ".join(hosts)))
            
        elif item_type == "Groups":
            
            groups = self.series.object_groups.getObjectGroups(name)
            groups_str = ", ".join(groups)
            items.append(QTableWidgetItem(groups_str))
            
        elif item_type == "Trace tags":
            
            tags = self.series.data.getTags(name)
            tags_str = ", ".join(tags)
            items.append(QTableWidgetItem(tags_str))
            
        elif item_type == "Locked":
            
            item = QTableWidgetItem("")
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setCheckState(Qt.CheckState.Checked if self.series.getAttr(name, "locked") else Qt.CheckState.Unchecked)
            items.append(item)
            
        elif item_type == "Last user":
            
            last_user = self.series.getAttr(name, "last_user")
            items.append(QTableWidgetItem(last_user))
            
        elif item_type == "Curate":
            
            check_item = QTableWidgetItem("")
            status_item = QTableWidgetItem("")
            user_item = QTableWidgetItem("")
            date_item = QTableWidgetItem("")
            cr_items = [check_item, status_item, user_item, date_item]
            check_item.setFlags(Qt.ItemFlag.ItemIsUserTristate | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)

            obj_curation = self.series.getAttr(name, "curation")
            
            if not obj_curation:
                
                check_item.setCheckState(Qt.CheckState.Unchecked)
                cr_color = None
                
            else:
                
                curated, user, date = obj_curation
                # who set the status lives beside the tuple (older files and
                # builds have no curation_by; the tooltip simply stays empty)
                curation_by = self.series.getAttr(name, "curation_by")
                if curation_by:
                    verb = "curated" if curated else "assigned"
                    by_line = f"{verb} by {curation_by} on {date}"
                    for it in (status_item, user_item, date_item):
                        it.setToolTip(by_line)
                text_lightness = QApplication.palette().color(QPalette.WindowText).lightness()

                if curated:
                    
                    check_item.setCheckState(Qt.CheckState.Checked)
                    status_item.setText("Curated")
                    cr_color = Qt.blue if text_lightness > 128 else Qt.cyan

                else:
                    
                    check_item.setCheckState(Qt.CheckState.PartiallyChecked)
                    status_item.setText(f"Needs curation")
                    cr_color = QColor(100, 100, 0) if text_lightness > 128 else Qt.yellow
                    
                user_item.setText(user)
                date_item.setText(date)
                
            for item in cr_items:
                
                if cr_color:
                    
                    item.setData(Qt.BackgroundRole, cr_color)
                    item.setBackground(cr_color)
                    
                items.append(item)
                
        elif item_type == "Alignment":
            
            alignment = self.series.getAttr(name, "alignment")
            if alignment is None: alignment = ""
            items.append(QTableWidgetItem(alignment))
            
        elif item_type == "Comment":
            
            comment = self.series.getAttr(name, "comment")
            items.append(QTableWidgetItem(comment))

        elif item_type == "Configuration":

            items.append(
                QTableWidgetItem(
                    self.series.data.getConfiguration(name)
                )
            )
            
        elif item_type == "3D":

            # The box is read from the scene, never stored. A click asks the
            # scene to add or remove the object (onCheckStateChanged), and
            # the viewer refreshes these rows when its scene changes
            # (CustomPlotter.updateObjectList), so the box cannot desync.
            viewer = getattr(self.mainwindow, "viewer", None)
            in_scene = viewer is not None and viewer.inScene(
                name, self.series.jser_fp
            )
            item = QTableWidgetItem("")
            item.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
            )
            item.setCheckState(
                Qt.CheckState.Checked if in_scene else Qt.CheckState.Unchecked
            )
            if in_scene:
                item.setToolTip("In the 3D scene")
            items.append(item)

        elif item_type in self.series.user_columns:
            
            value = self.series.getUserColAttr(name, item_type)
            if value is None: value = ""
            items.append(QTableWidgetItem(value))
        
        return items
    
    def passesFilters(self, name : str):
        """Check if an object passes the filters.
        
            Params:
                name (str): the name of the object
        """

        ## Return False if obj does not exists
        if name not in self.series.data["objects"]:
            return False

        ## Check the selected traces filter
        if self.selected_only and name not in self.selected_names:
            return False
        
        ## Check user columns
        if self.user_col_filters:
            passes_filters = False
            for n, value in self.series.getAttr(name, "user_columns").items():
                if n in self.user_col_filters and value in self.user_col_filters[n]:
                    passes_filters = True
                    break
            if not passes_filters:
                return False

        ## Check groups
        filters_len = len(self.group_filters)
        if filters_len != 0:  # if group filter requested
            object_groups = self.series.object_groups.getObjectGroups(name)
            groups_len = len(object_groups)
            union_len = len(object_groups.union(self.group_filters))
            if union_len == groups_len + filters_len:  # intersection does not exist
                return False
        
        ## Check tags
        filters_len = len(self.tag_filters)
        if filters_len != 0:
            object_tags = self.series.data.getTags(name)
            object_len = len(object_tags)
            union_len = len(object_tags.union(self.tag_filters))
            if union_len == object_len + filters_len:  # intersection does not exist
                return False
        
        ## Check curation status and user
        if dict(self.columns)["Curate"]:
            
            obj_curation = self.series.getAttr(name, "curation")
            
            if obj_curation:
                
                cr_status, user, date = tuple(obj_curation)
                cr_status = "Curated" if cr_status else "Needs curation"

                if not self.cr_status_filter[cr_status]:
                    return False

                if self.cr_user_filters and user not in self.cr_user_filters:
                    return False
                
            else:
                
                if not self.cr_status_filter["Blank"]:
                    return False
                
                if self.cr_user_filters:
                    return False

        ## Check config
        if dict(self.columns)["Configuration"]:
            
            req_configs = [
                ori for ori, req
                in self.config_filters.items()
                if req == True
            ]

            obj_config = self.series.data.getConfiguration(name)

            if obj_config not in req_configs and obj_config is not None:
                return False
            
        ## Check regex: shown names, then hidden names, which win
        if not passesFilters(name, self.re_filters):
            return False
        if self.re_exclude_filters and passesFilters(name, self.re_exclude_filters):
            return False

        # check hosts
        found_host = False if bool(self.host_filters) else True
        if name in self.host_filters:
            found_host = True
        else:
            for host in self.host_filters:
                if host in self.series.getObjHosts(name, not self.direct_hosts_only):
                    found_host = True
        if not found_host:
            return False
        
        return True

    def getFiltered(self):
        """Get the names of the objects that pass the filter.
        
            Params:
                obj_name_list (list): the list of object names
        """
        filtered_list = super().getFiltered(
            list(self.series.data["objects"].keys())
        )
        return sortList(filtered_list)

    def refresh(self):
        """Reload the objects matching this list's filters."""
        self.manager.refreshObjects(self)

    def clearRows(self):
        """Empty the list (DataTable.clearRows); the rows are the model's."""
        if self.table is not None:
            self.model.clear()

    def createTable(self):
        """Create the virtualized object list (model + view).

        Only the visible rows are ever built into items -- the model produces a
        row's items on demand via the same getItems() path the old QTableWidget
        used, so the displayed data is identical while memory/build cost drops
        from O(#objects) to O(visible rows).
        """
        self.updateObjCols(recreate=False)

        # close an existing table and save scroll position
        if self.table is not None:
            scroll_pos = self.table.verticalScrollBar().value()
            self.table.close()
        else:
            scroll_pos = 0

        # update the columns and headers (getHeaders sets self.curate_column)
        self.horizontal_headers = self.getHeaders()

        # build the lazy model and view
        self.model = ObjectTableModel(self)
        self.table = ObjectTableView(self, self.main_widget)
        self.table.setModel(self.model)

        # connect table functions
        self.table.mouseDoubleClickEvent = self.mouseDoubleClickEvent
        self.table.backspace = self.backspace

        # format table (matches the old QTableWidget configuration)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()

        # bound how many rows resizeColumnsToContents() samples (see DataTable)
        self.table.horizontalHeader().setResizeContentsPrecision(100)
        self.table.resizeColumnsToContents()

        # give rows a single compact, content-derived height. The old table
        # called resizeRowsToContents() (O(#objects)); we measure one row and
        # apply it uniformly so the list stays as dense as before without
        # materializing every row (see ObjectTableView.setUniformRowHeight).
        self.table.setUniformRowHeight()

        # restore the saved scroll value
        self.table.verticalScrollBar().setValue(scroll_pos)

        # set table as central widget
        self.main_widget.setCentralWidget(self.table)

        # set the title and menus
        self.updateTitle()
        self.rebuildMenus()

    def updateData(self, names : list):
        """Update the data for a set of objects.

        Incremental updates only insert / remove / refresh the affected rows --
        they never call resizeColumnsToContents() (which samples up to 100 rows
        and cost ~4-7 ms per edit, defeating virtualization). To keep the old
        "a longer edited value widens its column" behavior without that cost,
        each refreshed/inserted row is measured on its own (O(#columns) via
        ObjectTableView.growColumnsToFitRow) and a column is grown only if that
        one row's cell now needs more width than the current column -- never
        shrunk, never a full re-sample. Per-edit cost stays O(1) in #objects.

            Params:
                names (iterable): the names of the objects to update
        """
        for name in names:

            row, exists_in_table = self.model.rowOf(name)
            exists_in_series = name in self.series.data["objects"]
            pass_filters = self.passesFilters(name)

            remove = exists_in_table and (not exists_in_series or not pass_filters)

            ## Completely delete object
            if remove:

                self.model.removeRowAt(row)

            ## Update existing row
            elif exists_in_table and exists_in_series:

                self.model.refreshRow(row)
                # only this row's cells can have grown wider -- measure just it
                self.table.growColumnsToFitRow(row)

            ## Add new row
            elif not exists_in_table and exists_in_series and pass_filters:

                self.model.insertName(name, row)
                # the inserted value may be wider than any existing column
                self.table.growColumnsToFitRow(row)

        self.mainwindow.checkActions()
    
    def mouseDoubleClickEvent(self, event):
        """Called when user double-clicks."""
        modifiers = QApplication.keyboardModifiers()
        if modifiers == Qt.ShiftModifier:
            self.mainwindow.field.addTo3D()
        else:
            self.findFirst()
    
    # def checkLocked(self, obj_names : list, lock_actions=True):
    #     """Check for locked objects within a list of obj names.
        
    #         Params:
    #             obj_list (list): the names to check
    #             lock_actions (bool): True if actions should be locked if locked object detected
    #     """
    #     locked = False
    #     for name in obj_names:
    #         if self.series.getAttr(name, "locked"):
    #             locked = True
    #             break
        
    #     if lock_actions:
    #         for act_name in self.locked_actions:
    #             getattr(self, act_name).setEnabled(not locked)
        
    #     return locked
    
    def getSelected(self, single=False):
        """Get the name of the objects highlighted by the user.
            Params:
                single (bool): True if only accept single selection
            Returns:
                (str | list): the object name(s)
        """
        obj_names = []
        for r in self.selectedRows():
            n = self.model.nameAt(r)
            if n is not None:
                obj_names.append(n)

        # self.checkLocked(obj_names)

        if single:
            if len(obj_names) != 1:
                notify("Please select only one object for this option.")
                return
            else:
                return obj_names[0]
        else:
            return obj_names

    def invertSelection(self):
        """Invert which objects are selected in the list.

        Every object shown in the list that is not currently selected becomes
        selected, and vice versa. Operates on the rows currently displayed, so
        with no active filter this inverts against every object in the series.
        """
        row_count = self.model.rowCount()
        if not row_count:
            return

        row_names = [self.model.nameAt(r) for r in range(row_count)]
        selected = set(self.getSelected())
        to_select = invert_object_rows(row_names, selected)

        last_col = self.model.columnCount() - 1
        new_selection = QItemSelection()
        for r in to_select:
            new_selection.select(
                self.model.index(r, 0),
                self.model.index(r, last_col),
            )

        self.table.selectionModel().select(
            new_selection,
            QItemSelectionModel.ClearAndSelect,
        )

    def onCheckStateChanged(self, row : int, col : int, state):
        """User toggled a checkbox in the view.

        Routed here by ObjectTableModel.setData. Preserves the behavior of the
        old QTableWidget itemChanged handler for the Locked and CR (curation)
        columns, and adds or removes the object from the 3D scene for the 3D
        column.

            Params:
                row (int): the model row of the toggled cell
                col (int): the model column of the toggled cell
                state (Qt.CheckState): the new check state
            Returns:
                (bool): True if the edit was accepted (series changed)
        """
        name = self.model.nameAt(row)
        if name is None:
            return False

        header = self.horizontal_headers[col]

        # locked box checked
        if header == "Locked":
            locked = state == Qt.CheckState.Checked
            with self.undoStep():
                self.series.setAttr(name, "locked", locked)
                self.model.refreshRow(row)
                if locked:
                    self.mainwindow.field.deselectAllTraces()
                self.mainwindow.seriesModified(True)
            return True

        # curation box checked
        elif header == "CR":
            if self.series.getAttr(name, "locked"):
                notify("This object is locked.")
                self.model.refreshRow(row)
                self.manager.updateObjects([name])
                return False

            # the undo state is added only once the edit is certain: a new
            # state clears redo, so cancelling the dialog must not add one
            if state == Qt.CheckState.Unchecked:
                curation = ("",)
            elif state == Qt.CheckState.PartiallyChecked:
                assign_to, confirmed = QInputDialog.getText(
                    self,
                    "Assign to",
                    "Assign curation to username:\n(press enter to leave blank)"
                )
                if not confirmed:
                    self.model.refreshRow(row)
                    return False
                curation = ("Needs curation", assign_to)
            elif state == Qt.CheckState.Checked:
                curation = ("Curated",)

            with self.undoStep():
                self.series.setCuration([name], *curation)
                self.model.refreshRow(row)
                self.manager.updateObjects([name])
                self.mainwindow.seriesModified(True)
            return True

        # 3D box clicked: the same calls as the 3D menu's Add to scene and
        # Remove from scene, for this row's object only. The box is not set
        # here; the scene refreshes the row once the object is in or out
        # (meshes are built on a thread, so an add lands a moment later).
        # An add is refused, as the menu's is, if building the mesh would
        # read a held section, before anything is saved.
        elif header == "3D":
            if state == Qt.CheckState.Checked:
                # imported here: the field's modules import this package
                from PyReconstruct.modules.gui.main.field_widget_3_object import (
                    refuseMeshesWhileHeld,
                )
                if refuseMeshesWhileHeld(self.mainwindow.field, [name]):
                    self.model.refreshRow(row)
                    return False
                self.mainwindow.addTo3D([name])
            else:
                self.mainwindow.removeFrom3D([name])
            self.model.refreshRow(row)
            return True

        return False

    def updateObjCols(self, recreate=True):
        """Update the object column options based on the series.user_columns.
        
            Params:
                recreate (bool): True if menus and table should be recreated in the event of a column change
        """
        # A categorical edit can bring back a name missing from the cache.
        # An ordinary rebuild keeps the columns already on display.
        layout = self.series.getOption("object_columns") if recreate else self.columns
        columns = self.series.objectColumnsWithUserColumns(layout)
        update_table = columns != self.columns
        self.columns = columns
        self.series.syncSharedObjectColumns()

        if recreate:
            self.rebuildMenus()
            self.mainwindow.createContextMenus()
            if update_table:
                self.createTable()
    
    def backspace(self):
        """Called when backspace is pressed."""
        self.mainwindow.field.deleteObjects()

    def export(self):
        """Export the object list as a csv file.

        Model-backed equivalent of DataTable.export (which reads QTableWidget
        items): same headers, same row order, same per-cell text and the same
        checkable-column (Locked, CR) handling.
        """
        file_path = FileDialog.get(
            "save",
            self,
            "Save List",
            file_name=f"{self.name}.csv",
            filter="Comma Separated Values (*.csv)"
        )
        if not file_path:
            return

        model = self.model
        n_cols = model.columnCount()

        with open(file_path, "w", encoding="utf-8", newline="") as csv_file:
            writer = csv.writer(csv_file)

            ## Headers first
            items = []
            checkable = []
            for c in range(n_cols):
                header_title = model.headerData(c, Qt.Horizontal, Qt.DisplayRole)
                if header_title in CHECKBOX_EXPORT_COLUMNS:
                    checkable.append(c)
                items.append(header_title)
            writer.writerow(items)

            ## Then data
            for r in range(model.rowCount()):
                items = []
                for c in range(n_cols):
                    index = model.index(r, c)
                    # the model returns the int Qt stores for CheckStateRole,
                    # or None for a text cell (a user column named "CR")
                    check_state = model.data(index, Qt.CheckStateRole)
                    if c in checkable and check_state is not None:
                        cell_text = checkboxExportText(check_state)
                    else:
                        cell_text = model.data(index, Qt.DisplayRole) or ""
                    items.append(cell_text)
                writer.writerow(items)

    ############################################################################
    ## Menu-related functions ##################################################
    ############################################################################
    
    def toggleSelectedOnly(self):
        """Turn the selected traces filter on or off."""
        self.selected_only = not self.selected_only
        self.selected_names = (
            self.manager.selectedObjectNames() if self.selected_only else set()
        )
        self.manager.recreateTable(self)

    def syncSelectedNames(self, names : set):
        """Follow the field selection while the selected traces filter is on.

        Only the rows for objects that joined or left the selection change.

            Params:
                names (set): the names of the objects with a selected trace
        """
        if not self.selected_only or names == self.selected_names:
            return
        changed = names ^ self.selected_names
        self.selected_names = set(names)
        self.updateData(changed)

    def setREFilter(self):
        """Set the names the list shows and the names it hides."""
        structure = [
            ["Show names that match any of these:"],
            [("multitext", sorted(self.re_filters))],
            ["Hide names that match any of these:"],
            [("multitext", sorted(self.re_exclude_filters))],
            [("plain_label", REGEX_FILTER_HELP)],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Regex Filters", scrollable=True)
        if not confirmed:
            return

        re_filters = {s.replace("#", "[0-9]") for s in (response[0] or [".*"])}
        re_exclude_filters = {s.replace("#", "[0-9]") for s in response[1]}
        try:
            for pattern in (*re_filters, *re_exclude_filters):
                re.compile(pattern)
        except (re.error, ValueError, OverflowError, RecursionError) as error:
            notify(f"Invalid regex filter {pattern!r}: {error}")
            return
        self.re_filters = re_filters
        self.re_exclude_filters = re_exclude_filters

        # call through manager to update self
        self.manager.recreateTable(self)
    
    def setGroupFilter(self):
        """Set a new group filter for the list."""
        structure = [
            ["Enter the group filter(s) below"],
            [("multicombo", self.series.object_groups.getGroupList(), self.group_filters)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Group Filters")
        if not confirmed:
            return
        
        self.group_filters = set(response[0])
        
        self.manager.recreateTable(self)
    
    def setTagFilter(self):
        """Set a new tag filter for the list."""
        # get a new filter from the user
        structure = [
            ["Enter the tag filter(s) below"],
            [("multitext", self.tag_filters)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Tag Filters")
        if not confirmed:
            return
        
        self.tag_filters = set(response[0])
        
        # call through manager to update self
        self.manager.recreateTable(self)
    
    def setCRFilter(self):
        """Set the filter for curation."""
        structure = [
            ["Curation status:"],
            [
                (
                    "check",
                    *((s,c) for s, c in self.cr_status_filter.items())
                )
            ],
            ["Users:"],
            [("multitext", self.cr_user_filters)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Curation Filters")
        if not confirmed:
            return

        print(f"{response = }")
        print(f"{self.cr_status_filter}")
        
        self.cr_status_filter = dict(response[0])
        self.cr_user_filters = set(response[1])

        # call through manager to update self
        self.manager.recreateTable(self)

    def setConfigurationFilter(self):
        """Filter by object config."""
        structure = [
            ["Object configuration:"],
            [
                (
                    "check",
                    *((s,c) for s, c in self.config_filters.items())
                )
            ]
        ]
        
        response, confirmed = QuickDialog.get(
            self, structure, "Configuration Filters"
        )

        if not confirmed:
            return

        self.config_filters = dict(response[0])

        ## Call through manager to update self
        self.manager.recreateTable(self)

    def findFirst(self, event=None):
        """Focus the field on the first occurence of an object in the series."""
        name = self.getSelected(single=True)
        if not name:
            return

        self.mainwindow.saveAllData()
        snum = self.series.data.getStart(name)
        self.mainwindow.setToObject(name, snum)
    
    def findLast(self):
        """Focus the field on the last occurence of an object in the series."""
        name = self.getSelected(single=True)
        if not name:
            return

        self.mainwindow.saveAllData()
        snum = self.series.data.getEnd(name)
        self.mainwindow.setToObject(name, snum)
    
    def renameGroup(self):
        """Rename an object group."""
        structure = [
            ["Group:", (True, "combo", self.series.object_groups.getGroupList())],
            ["New name:", (True, "text", "")]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Rename Group")
        if not confirmed:
            return
        
        group = response[0]
        new_group = response[1]
        if new_group in self.series.object_groups.getGroupList():
            notify("This group already exists.")
            return
        
        with self.undoStep():
            objs_to_update = self.series.object_groups.getGroupObjects(group).copy()
            self.series.object_groups.renameGroup(group, new_group)
            # a hidden group stays hidden under its new name
            viz = self.series.groups_visibility
            viz[new_group] = viz.pop(group, True)
            # and stays chosen for a Shift+drag of the Pointer
            self.series.outside_groups = [
                new_group if g == group else g for g in self.series.outside_groups
            ]
            self.mainwindow.createMenuBar()
            self.manager.updateObjects(objs_to_update)

            self.mainwindow.seriesModified(True)
    
    def deleteGroup(self):
        """Delete an object group."""
        structure = [
            ["Group:", (True, "combo", self.series.object_groups.getGroupList())]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Delete Group")
        if not confirmed:
            return
        
        group = response[0]
        with self.undoStep():
            if group in self.series.object_groups.getGroupList():
                objs_to_update = self.series.object_groups.getGroupObjects(group).copy()
                self.series.object_groups.removeGroup(group)
                shown = self.series.groups_visibility.pop(group, True)
                self.mainwindow.createMenuBar()
                if not shown:
                    self.mainwindow.field.redrawGroups()
                self.manager.updateObjects(objs_to_update)

            self.mainwindow.seriesModified(True)
    
    def removeUserCol(self):
        """Remove a user-defined column."""
        user_col_names = list(self.series.user_columns.keys())
        structure = [
            ["Remove column:"],
            [(True, "combo", user_col_names)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Remove Column")
        if not confirmed:
            return
        
        with self.undoStep():
            # emptied here too, so an error before removeUserCol does it
            # leaves no earlier edit's changes to record
            self.series.palette_column_changes = []
            try:
                self.series.removeUserCol(response[0])
            finally:
                # the palette buttons it had changed by then, also on an error
                self.series_states.recordPaletteChanges(self.series.palette_column_changes)
                self.mainwindow.field.syncTracingDefaults()

            self.manager.updateObjCols()
            self.mainwindow.seriesModified(True)
    
    def toggleUserColFilter(self, col_name : str, opt_name : str):
        """Add/remove a user column filter.
        
            Params:
                col_name (str): the name of the user column
                opt_name (str): the name of the option to filter for
        """
        # check if the filter already exists
        if col_name in self.user_col_filters and opt_name in self.user_col_filters[col_name]:
            # remove the option from the list
            self.user_col_filters[col_name].remove(opt_name)
            # remove the dict option if it is empty
            if not self.user_col_filters[col_name]:
                del(self.user_col_filters[col_name])
        else:
            # add the filter
            if col_name not in self.user_col_filters:
                self.user_col_filters[col_name] = []
            self.user_col_filters[col_name].append(opt_name)
        
        # call through manager to update self (action is updated here)
        self.manager.recreateTable(self)
    
    def clearUserColFilters(self):
        """Clear the user column filters."""
        self.user_col_filters = {}
        self.manager.recreateTable(self)
    
    def exportUserColText(self):
        """Export user columns to a text file."""
        out_fp = FileDialog.get(
            "save",
            self,
            "File User Columns Text File",
            "*.txt"
        )
        if not out_fp:
            return
        
        self.series.exportUserColsText(out_fp)

    def importUserColText(self):
        """Import user columns from a text file."""
        fp = FileDialog.get(
            "file",
            self,
            "Save User Columns Text File",
            "*.txt"
        )
        if not fp:
            return
        
        self.series.importUserColsText(fp)
        self.updateObjCols()
        self.mainwindow.seriesModified(True)
    
    def setHostFilter(self):
        """Set the host filter."""
        structure = [
            ["Filter by objects with the following host(s):"],
            [("multicombo", list(self.series.data["objects"].keys()), self.host_filters)],
            [("check", ("limit to direct hosts", self.direct_hosts_only))],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Object Host")
        if not confirmed:
            return
        
        self.host_filters = set(response[0])
        self.direct_hosts_only = response[1][0][1]

        self.manager.recreateTable(self)

