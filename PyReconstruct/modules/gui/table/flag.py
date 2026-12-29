from PySide6.QtWidgets import (
    QTableWidgetItem,  
    QWidget, 
    QInputDialog, 
    QMenu, 
    QColorDialog,
    QDialog
)
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt

from .data_table import DataTable

from PyReconstruct.modules.datatypes import Series, Section, Flag
from PyReconstruct.modules.datatypes.filters import passesFilters
from PyReconstruct.modules.gui.utils import (
    populateMenuBar,
    clearMenuBar,
    populateMenu,
    notify
)
from PyReconstruct.modules.gui.dialog import (
    FlagDialog,
    QuickDialog,
)

class FlagTableWidget(DataTable):

    FILTER_ATTRS = ("show_resolved", "re_filters", "color_filter", "comment_filter")
    FILTER_NULLABLE = {"color_filter": "rgb", "comment_filter": "text"}

    def __init__(self, series : Series, mainwindow : QWidget, manager, filters=None):
        """Create the object table dock widget.
        
            Params:
                series (Series): the Series object
                mainwindow (MainWindow): the main window the dock is connected to
                manager: the object table manager
        """
        # create the filters
        self.show_resolved = False
        self.re_filters = set([".*"])
        self.color_filter = None
        self.comment_filter = None
        self.applyFilterState(filters)

        # initialize the widget
        self.displayed_flags = []
        super().__init__("flag", series, mainwindow, manager)
        self.createTable()

        self.show()
    
    def createMenus(self):
        """Create the menu for the object table widget."""
        # The checkbox row has to be built from self.show_resolved, not from a
        # constant. toggleDisplayResolved rebuilds this whole menubar, so the
        # action the user just checked is destroyed and replaced on every
        # toggle; a bare "checkbox" makes the replacement unchecked whatever the
        # filter is actually doing. Same "checkbox-True" form the object list's
        # column filters use.
        display_resolved_cb = "checkbox-True" if self.show_resolved else "checkbox"

        # Create menubar menu
        menubar_list = [
            {
                "attr_name": "listmenu",
                "text": "List",
                "opts":
                [
                    ("refresh_act", "Refresh", "", self.refresh),
                    ("columns_act", "Set columns...", "", self.setColumns),
                    ("export_act", "Export...", "", self.export),
                ]
            },
            {
                "attr_name": "filtermenu",
                "text": "Filter",
                "opts":
                [
                    ("displayresolved_act", "Display resolved flags", display_resolved_cb, self.toggleDisplayResolved),
                    ("refilter_act", "Regex filter...", "", self.setREFilter),
                    {
                        "attr_name": "colormenu",
                        "text": "Color filter",
                        "opts":
                        [
                            ("colorfilter_act", "Set filter...", "", lambda : self.setColorFilter(False)),
                            ("removecolor_act", "Remove filter", "", self.removeColorFilter)
                        ]
                    },
                    ("commentfilter_act", "Comment filter...", "", self.setCommentFilter)
                ]
            }
        ]
        # create the menubar object
        self.menubar = self.main_widget.menuBar()
        clearMenuBar(self, self.menubar)
        self.menubar.setNativeMenuBar(False) # attach menu to the window
        # fill in the menu bar object
        populateMenuBar(self, self.menubar, menubar_list)

        # create the right-click menu
        self.context_menu = QMenu(self)
        populateMenu(self, self.context_menu, self.getContextMenuList())

    def getContextMenuList(self):
        """Return the right-click menu definition for the flag list.

        The flag workflow is open -> fix -> resolve, so Edit and Mark resolved
        are rows 1 and 3; the table utilities drop to the standard bottom slot
        and both destructive actions stay last, series-wide scope spelled out.
        """
        return [
            ("editattribtues_act", "Edit flag...", "", self.editFlag),
            None,
            # two top-level items (formerly a "Resolve" submenu); handlers and
            # attr_names unchanged.
            ("resolve_act", "Mark resolved", "", self.markResolved),
            ("unresolved_act", "Mark unresolved", "", lambda : self.markResolved(False)),
            None,
            ("flagcolorfilter_act", "Use as color filter", "", self.setColorFilter),
            None,
            # table utilities, in the slot every list shares (second-from-bottom)
            ("invertflagselection_act", "Invert selection", "", self.invertSelection),
            ("copy_act", "Copy flag values", "", self.table.copy),
            None,
            ("delete_act", "Delete flags", "", self.deleteFlags),
            ("deletematchname_act", "Delete all flags with this name (entire series)", "", self.deleteFlagName)
        ]

    def getItems(self, flag : Flag, item_type : str):
        """Get the QTableWidgetItem(s) for an attribute of a flag.
        
            Params:
                flag (Flag): the flag to retrieve the data for
                item_type (str): the specific data to be retrieved
        """
        items = []
        if item_type == "Section":
            items.append(QTableWidgetItem(str(flag.snum)))
        elif item_type == "Color":
            item = QTableWidgetItem(" ")
            item.setBackground(QColor(*flag.color))
            items.append(item)
        elif item_type == "Flag":
            items.append(QTableWidgetItem(flag.name))
        elif item_type == "Resolved":
            resolved = "Resolved" if flag.resolved else "Unresolved"
            items.append(QTableWidgetItem(resolved))
        elif item_type == "Last Comment":
            if flag.comments:
                comment = flag.comments[-1].text
            else:
                comment = ""
            items.append(QTableWidgetItem(comment))
        return items
    
    def createTable(self):
        """Rebuild the table, discarding the previous row -> flag map.

        ``displayed_flags`` is indexed by table row. ``DataTable.createTable``
        builds a brand-new table sized to the filtered flags and then calls
        ``setRow`` for rows 0..N-1 only, so a rebuild that SHRINKS the table
        (any of the filters, or turning "Display resolved flags" back off) used
        to overwrite the first N entries and leave the rest in place. Every
        read is an indexed lookup at a live row, so the stale tail was
        unreachable, but it kept Flag objects -- including ones since deleted
        -- alive for as long as the list stayed open, and the list only ever
        grew. Clearing here ties its lifetime to the table's.
        """
        self.displayed_flags = []
        super().createTable()

    def setRow(self, flag : Flag, row : int, resize=True):
        """Set the data for a row of the table.

            Params:
                name (str): the name of the object
                row (int): the row to enter this data into
        """
        super().setRow(flag, row, resize)

        while len(self.displayed_flags) <= row:
            self.displayed_flags.append(None)
        self.displayed_flags[row] = flag
    
    def insertRow(self, r : int):
        """Add a row to the table.
        
            Params:
                r (int): the row to add to the table
        """
        self.table.insertRow(r)
        self.displayed_flags.insert(r, None)
    
    def removeRow(self, r : int):
        """Remove a row from the table.
        
            Params:
                r (int): the row to remove
        """
        self.table.removeRow(r)
        self.displayed_flags.pop(r)
            
    def passesFilters(self, flag : Flag):
        """Check if an object passes the filters.
        
            Params:
                name (str): the name of the object
        """
        # check resolved
        if not self.show_resolved and flag.resolved:
            return False
        
        # check regex
        if not passesFilters(flag.name, self.re_filters):
            return False
        
        # check color
        if self.color_filter and tuple(flag.color) != self.color_filter:
            return False
        
        # check comments
        if self.comment_filter:
            text_found = False
            for comment in flag.comments:
                if self.comment_filter in comment.text:
                    text_found = True
                    break
            if not text_found:
                return False
        
        return True
    
    def getFiltered(self, section : Section = None):
        """Get the flags that pass the filters."""
        passing_flags = []
        for snum, data in self.series.data["sections"].items():
            if section and section.n == snum:
                flags = section.flags
            else:
                flags = data["flags"]
            for flag in flags:
                if self.passesFilters(flag):
                    passing_flags.append(flag)
        return passing_flags
    
    def updateTitle(self):
        """Update the title of the table."""
        is_regex = tuple(self.re_filters) != (".*",)
        is_color = bool(self.color_filter)
        is_comment = bool(self.comment_filter)

        title = "Flag List "
        if any((is_regex, is_color, is_comment)):
            strs = []
            if is_regex: strs.append("regex")
            if is_color: strs.append("color")
            if is_comment: strs.append("comments")
            title += f"(Filtered by: {', '.join(strs)})"
        
        self.setWindowTitle(title)
    
    def getSectionRowIndex(self, snum : int):
        """Get the row index of a section's flags (or where they SHOULD be).

        The section number cannot be read out of the table cells:
        ``CopyTableWidget.getRowIndex`` assumes column 0 holds the key, and
        the flag list is the one data list whose key column ("Section") is
        user-hideable -- it has no ``static_columns``, so hiding Section
        makes column 0 the Color swatch and a text search has no column
        that carries the section number at all. ``displayed_flags`` is kept
        parallel to the table rows by ``setRow``/``insertRow``/``removeRow``
        whatever columns are shown, so the lookup keys off the flags
        themselves. Only the first ``rowCount()`` entries are live:
        recreating the table with fewer rows leaves stale entries past
        ``rowCount()`` (``createTable`` does not truncate the list).

            Params:
                snum (int): the section number
            Returns:
                (int): the row index for that section's flags in the table
                (bool): whether the section actually has rows in the table
        """
        for row_index in range(self.table.rowCount()):
            row_snum = self.displayed_flags[row_index].snum
            if snum < row_snum:
                return row_index, False
            elif snum == row_snum:
                return row_index, True
        return self.table.rowCount(), False

    def updateData(self, section : Section):
        """Update the flags for a section.

            Params:
                section (Section): the section to update
        """
        row, exists_in_table = self.getSectionRowIndex(section.n)
        while exists_in_table:
            self.removeRow(row)
            row, exists_in_table = self.getSectionRowIndex(section.n)
        
        for flag in sorted(section.flags):
            if self.passesFilters(flag):
                self.insertRow(row)
                self.setRow(flag, row)
                row += 1
    
    def getSelected(self, single=False):
        """Get the name of the objects highlighted by the user.

            Params:
                single (bool): True if only accept single selection
            Returns:
                (str | list): the name of the object(s)
        """
        selected_flags = [self.displayed_flags[r] for r in self.selectedRows()]

        if single:
            if len(selected_flags) != 1:
                notify("Please select only one flag for this option.")
                return
            else:
                return selected_flags[0]
        else:
            return selected_flags

    # RIGHT CLICK FUNCTIONS
    
    def editFlag(self):
        """Edit a flag."""
        flag = self.getSelected(single=True)
        if not flag:
            return
        
        response, confirmed = FlagDialog(self.mainwindow, flag).exec()
        if not confirmed:
            return
        
        new_flag = flag.copy()
        new_flag.name, new_flag.color, new_flag.comments, new_comment, resolved = response
        if new_comment: new_flag.addComment(self.series.user, new_comment)
        new_flag.resolve(self.series.user, resolved)

        # keep track of scroll bar position
        vscroll = self.table.verticalScrollBar()
        scroll_pos = vscroll.value()

        # edit the flag
        self.mainwindow.saveAllData()

        def replace(section):
            for i, f in enumerate(section.flags):
                if flag.equals(f):
                    section.flags[i] = new_flag
                    section.flags_modified = True
                    return True
            return False

        self._editSections([flag.snum], "Editing flag...", replace, show_progress=False)

        # reset scroll bar position
        vscroll.setValue(scroll_pos)
    
    def _editSections(self, section_numbers, message : str, edit, show_progress=True):
        """Change flags on the sections given, as one undo step.

        The series is marked modified as soon as one section is written. If
        the save raises after it replaced the file, the mark comes before the
        pass closes its progress window. If an error stops the pass before
        any write, the step is taken back and Redo comes back. If it stops
        the pass later, the step stays with the sections written, and the
        list and the field are brought up to date with them. An error in that
        work is dropped if another came first. A series opened during the
        pass is left alone.

            Params:
                section_numbers (iterable): the sections to go through
                message (str): the message to show by the progress bar
                edit (callable): given a Section, changes its flags and
                    returns True if the section is to be saved
                show_progress (bool): True to show a progress bar
        """
        states = self.series_states
        kept = states.keepRedo()
        steps = len(states.undos)
        section = None
        written = listed = False
        error = None

        sections = self.series.enumerateSections(
            show_progress=show_progress,
            message=message,
            series_states=states,
            section_numbers=section_numbers,
        )

        def noteWritten():
            # a save can raise after it replaced the file, before or after it
            # told the pass (Section._afterWrite). If this pass was not told,
            # a file that is still the one the save wrote is a section written.
            if section is not None and not listed:
                told = any(
                    p.section is section and p.written
                    for p in self.series._running_passes[-1:]
                )
                state = getattr(section, "_written_state", None)
                if told or self.series.data.sameFile(section.n, state):
                    if self.showsOpenSeries():
                        # before the pass closes its progress window, and
                        # before Ctrl+C can stop the field's own refresh
                        self.mainwindow.field.holdPassCopy(section)
                        self.mainwindow.seriesModified(True)
                    if not told:
                        self.series.passWroteSection(section)

        def settle():
            nonlocal written
            # a save can raise after its write: the pass, closed by now, has
            # that section in the step all the same
            if len(states.undos) > steps and states.undos[steps].undo_lens:
                written = True
            self.settleStep(states, kept, written)

        def updateList():
            if written and not listed and self.showsOpenSeries():
                if section.n in states.undos[steps].undo_lens:
                    self.manager.updateFlags(section)

        def updateField():
            if written and self.showsOpenSeries():
                self.mainwindow.field.reload()

        try:
            for _, section in sections:
                listed = False
                if edit(section):
                    section.save()
                    if not written and self.showsOpenSeries():
                        # before the next progress update
                        self.mainwindow.seriesModified(True)
                    written = True
                    self.manager.updateFlags(section)
                listed = True
        except BaseException as e:
            error = e

        for finish in (noteWritten, sections.close, settle, updateList, updateField):
            try:
                finish()
            except BaseException as e:
                if error is None:
                    error = e

        if error is not None:
            try:
                raise error
            finally:
                # its traceback holds this frame
                del error

    def markResolved(self, resolved=True):
        """Mark a flag as resolved or unresolved.
            
            Params:
                resolved (bool): the resolved status
        """
        flags = self.getSelected()
        if not flags:
            return
        
        self.mainwindow.saveAllData()

        # organize flags into dictionary
        flags_dict = {}
        for flag in flags:
            snum = flag.snum
            if snum not in flags_dict:
                flags_dict[snum] = []
            flags_dict[snum].append(flag)

        def resolve(section):
            changed = False
            for modify_flag in flags_dict[section.n]:
                for section_flag in section.flags:
                    if section_flag.equals(modify_flag):
                        if section_flag.resolved != resolved:
                            section_flag.resolve(self.series.user, resolved)
                            section.flags_modified = True
                            changed = True
                        break
            return changed

        self._editSections(flags_dict, "Modifying flag(s)...", resolve)

    def deleteFlags(self):
        """Delete a flag or flags."""
        self.mainwindow.saveAllData()
        flags = self.getSelected()
        if not flags:
            return

        # organize flags into dictionary
        flags_dict = {}
        for flag in flags:
            snum = flag.snum
            if snum not in flags_dict:
                flags_dict[snum] = []
            flags_dict[snum].append(flag)

        def delete(section):
            removed_any = False
            for delete_flag in flags_dict[section.n]:
                for section_flag in section.flags.copy():
                    if section_flag.equals(delete_flag):
                        section.removeFlag(section_flag)
                        removed_any = True
                        break
            if not removed_any:
                # the file no longer has the flags: only their rows go
                self.manager.updateFlags(section)
            return removed_any

        self._editSections(flags_dict, "Deleting flag(s)...", delete)

    def deleteFlagName(self):
        """Delete all flags with a certain name."""
        self.mainwindow.saveAllData()
        flags = self.getSelected()
        if not flags:
            return
        names = set(f.name for f in flags)

        def delete(section):
            removed_any = False
            for section_flag in section.flags.copy():
                if section_flag.name in names:
                    section.removeFlag(section_flag)
                    removed_any = True
            # only a section that had one is saved
            return removed_any

        # the sections that can have a flag of that name
        self._editSections(
            self.series.flagSectionsToRead(names), "Deleting flag(s)...", delete
        )

    
    def backspace(self):
        """Called when backspace is pressed."""
        self.deleteFlags()

    # MENU-RELATED FUNCTIONS
    
    def toggleDisplayResolved(self):
        """Toggle whether or not resolved flags are displayed in the table."""
        # Flip the widget's own field rather than reading the action back.
        # createTable() rebuilds the menubar underneath us, so the action this
        # handler was connected to does not survive the call, and the same
        # pattern is what the object list's column filters already use.
        self.show_resolved = not self.show_resolved
        self.createTable()
    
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
    
    def setColorFilter(self, use_selected=True):
        """Set the color filter for the list."""
        if use_selected:
            flags = self.getSelected()
            if not flags:
                return
            elif len(flags) != 1:
                notify("Please select one flag to set the color filter.")
                return
            flag = flags[0]
            self.color_filter = tuple(flag.color)
        else:
            # Qt's own dialog, non-native option before the color, and an
            # explicit accepted/isValid check -- see ColorButton.selectColor,
            # which this mirrors. Two bugs lived in the four lines this
            # replaces. The static QColorDialog.getColor() opens the system
            # "Colors" panel on macOS, where closing the panel returns an
            # invalid QColor. And the guard was `if not c: return`, which never
            # fired: QColor defines no __bool__, so `bool(QColor())` is True
            # even when isValid() is False. So a dismissed picker fell straight
            # through and set the filter to `(c.red(), c.green(), c.blue())` --
            # (0, 0, 0) for an invalid color. Cancelling the picker filtered
            # this table to black flags and looked like it had emptied itself,
            # on every platform, Cancel included.
            initial = (
                QColor(*self.color_filter) if self.color_filter
                else QColor(Qt.white)
            )
            dlg = QColorDialog(self)
            dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
            dlg.setCurrentColor(initial)
            try:
                confirmed = dlg.exec() == QDialog.DialogCode.Accepted
                c = dlg.selectedColor()
            finally:
                dlg.deleteLater()
            if not (confirmed and c.isValid()):
                return
            self.color_filter = (c.red(), c.green(), c.blue())

        self.createTable()
    
    def setCommentFilter(self):
        """Set a new regex filter for the comments."""
        # get a new filter from the user
        new_filter, confirmed = QInputDialog.getText(
            self,
            "Filter Comments",
            "Enter the text to find in the flag comments:",
            text=self.comment_filter
        )
        if not confirmed:
            return
        
        self.comment_filter = new_filter

        # call through manager to update self
        self.manager.recreateTable(self)
    
    def removeColorFilter(self):
        """Remove the color filter."""
        self.color_filter = None
        self.createTable()
    
    def mouseDoubleClickEvent(self, event=None):
        """Focus the field on a flag in the series."""
        super().mouseDoubleClickEvent(event)
        flag = self.getSelected(single=True)
        if flag is None:
            return
        self.mainwindow.setToFlag(flag)