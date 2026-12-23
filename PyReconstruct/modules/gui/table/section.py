import html
import math
import os

from PySide6.QtWidgets import (
    QTableWidgetItem, 
    QWidget, 
    QInputDialog, 
    QMenu,
    QApplication,
    QProgressDialog,
)
from PySide6.QtCore import Qt, QEventLoop

from .data_table import DataTable
from PyReconstruct.modules.constants.settings_domain import user_action

from PyReconstruct.modules.gui.utils import (
    populateMenuBar,
    clearMenuBar,
    populateMenu,
    noUndoWarning,
    notify,
)
from PyReconstruct.modules.gui.dialog import QuickDialog, FileDialog
from PyReconstruct.modules.backend.autoseg.label_presence import (
    label_groups,
    local_copy_problem,
)
from PyReconstruct.modules.datatypes import Series, Section
from PyReconstruct.modules.datatypes.section import transformStampLocal, usableBCValue
from PyReconstruct.modules.datatypes.section_map import INSERT_WRITE_FAILED, FileNumberShared


def _notifyProblem(problem):
    """Show why a labels zarr was refused, with its folder and group names as written."""
    # Qt can interpret a literal &lt; in a name. Keep spaces and allow wrapping.
    if "<" in problem or "&" in problem:
        problem = f'<p style="white-space: pre-wrap">{html.escape(problem)}</p>'
    notify(problem)


class SectionTableWidget(DataTable):

    def __init__(self, series : Series, mainwindow : QWidget, manager):
        """Create the trace table dock widget.
        
            Params:
                series (Series): the series object
                mainwindow (QWidget): the main window the dock is connected to
                manager: the trace table manager
        """
        super().__init__("section", series, mainwindow, manager)
        self.static_columns = ["Section"]
        self.createTable()

        self.show()

    def createTable(self):
        """Show feedback before preparing and populating the section list."""
        active_window = QApplication.activeWindow()
        progress = QProgressDialog("Preparing section list...", "", 0, 100, self.mainwindow)
        progress.setWindowTitle("PyReconstruct")
        progress.setCancelButton(None)
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        try:
            progress.setValue(0)
            progress.show()
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
            super().createTable(progress=progress)
            progress.setValue(100)
        finally:
            progress.close()
            progress.deleteLater()
            # Return keyboard shortcuts to the window after the modal dialog.
            if active_window is not None and active_window.isVisible():
                active_window.activateWindow()
    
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
                    ("columns_act", "Set columns...", "", self.setColumns),
                    ("autosegsource_act", "Set autoseg labels...", "", self.setAutosegSource),
                    ("autoseglocate_act", "Locate autoseg labels on this computer...", "", self.locateAutosegLabels),
                    ("autosegsaved_act", "Use saved autoseg labels location", "", self.useSavedAutosegLabels),
                    ("export_act", "Export...", "", self.export),
                ]
            },
            {
                "attr_name": "modifymenu",
                "text": "Modify",
                "opts":
                [
                    ("modifyallsrc_act", "Edit all image sources...", "", self.modifyAllSrc),
                    ("reordersections_act", "Reorder sections", "", self.reorderSections)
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
        """Return the right-click menu definition for the section list.

        Lock/Unlock lead (the app ships a global unlock shortcut, so it is the
        everyday action); the table utilities sit second-from-bottom and the
        destructive action is last -- the layout every list shares.
        """
        return [
            ("lock_act", "Lock sections", "", self.lockSections),
            ("unlock_act", "Unlock sections", "", lambda : self.lockSections(False)),
            None,
            {
                "attr_name": "bcmenu",
                "text": "Brightness/contrast",
                "opts":
                [
                    ("setbc_act", "Set values...", "", self.setBC),
                    ("resetbc_act", "Reset to 0, 0", "", self.resetBC),
                    ("incbc_act", "Increment values...", "", lambda : self.setBC(inc=True)),
                    ("matchbc_act", "Match section in view", "", self.matchBC),
                    ("optimizebc_act", "Optimize...", "", self.optimizeBC),
                ]
            },
            ("thickness_act", "Edit thickness...", "", self.editThickness),
            ("comment_act", "Edit comment...", "", self.editComment),
            ("editsrc_act", "Edit image source...", "", self.editSrc),
            {
                "attr_name": "insertmenu",
                "text": "Insert section",
                "opts":
                [
                    ("insertabove_act", "Above", "", self.insertSection),
                    ("insertbelow_act", "Below", "", lambda : self.insertSection(False))
                ]
            },
            None,
            # table utilities, in the slot every list shares (second-from-bottom)
            ("invertsectionselection_act", "Invert selection", "", self.invertSelection),
            ("copy_act", "Copy section values", "", self.table.copy),
            None,
            ("delete_act", "Delete sections", "", self.deleteSections)
        ]

    def getFiltered(self):
        return sorted(list(self.series.sections.keys()))
    
    def getItems(self, snum : int, item_type : str):
        """Get the QTableWidgetItem(s) for an attribute of a section.
        
            Params:
                snum (int): the section nubmer to retrieve the data for
                item_type (str): the specific data to be retrieved
        """
        section_data = self.series.data["sections"][snum]
        items = []

        if item_type == "Section":
            s = str(snum)
            if section_data["calgrid"]: s += " (calgrid)"
            items.append(QTableWidgetItem(s))
        elif item_type == "Thickness":
            items.append(QTableWidgetItem(
                str(round(section_data["thickness"], 5))
            ))
        elif item_type == "Locked":
            item = QTableWidgetItem("")
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setCheckState(Qt.CheckState.Checked if section_data["locked"] else Qt.CheckState.Unchecked)
            items.append(item)
        elif item_type in ("Brightness", "Contrast"):
            items.append(QTableWidgetItem(self._bcText(section_data, item_type)))
        elif item_type == "Image Source":
            items.append(QTableWidgetItem(
                str(section_data["src"])
            ))
        elif item_type == "Comment":
            # editable only through editItem (double-click): the table keeps
            # NoEditTriggers so no other cell can be typed into
            item = QTableWidgetItem(section_data.get("comment", ""))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            items.append(item)
        elif item_type == "Alignment changed":
            items.append(QTableWidgetItem(
                self.alignmentChangedText(section_data)
            ))
        elif item_type == "Autoseg labels":
            items.append(QTableWidgetItem(self.autosegLabelsText(snum)))
        elif item_type == "Autoseg skipped":
            # written by the pipeline that made the series; read only
            items.append(QTableWidgetItem(section_data.get("autoseg_skipped", "")))
        return items

    def updateTitle(self):
        """Name the alignment in the title: the Alignment changed column
        shows the current alignment's times, and the title says which."""
        self.setWindowTitle(f"Section List (alignment: {self.series.alignment})")

    def alignmentChangedText(self, section_data : dict) -> str:
        """When the current alignment last changed on a section, as shown.

        Blank under no-alignment (there is no transform to change), and
        "Unknown" when the section has no time for the alignment: the
        transform was last set by a build that kept no times, or by an
        import from another format.
        """
        alignment = self.series.alignment
        if alignment == "no-alignment":
            return ""
        stamp = (section_data.get("tform_changed") or {}).get(alignment)
        return transformStampLocal(stamp) if stamp else "Unknown"

    def autosegLabelsText(self, snum : int) -> str:
        """What the series' labels source holds on a section, as shown.

        Blank with no source. Asking starts the scan, so nothing is read
        while the column is off.
        """
        labels = getattr(self.manager, "autoseg_labels", None)
        return labels.text(snum) if labels is not None else ""

    def updateAutosegLabels(self, section_numbers=None):
        """Show new Autoseg labels states in place, as a scan sends them.

        Only that column's cells change, so a scan filling a long list does
        not rebuild every row.

            Params:
                section_numbers (list): the sections to show (default: all)
        """
        if self.table is None or "Autoseg labels" not in self.horizontal_headers:
            return
        col = self.horizontal_headers.index("Autoseg labels")
        wanted = None if section_numbers is None else set(section_numbers)
        processing = self.process_check_event
        self.process_check_event = False
        try:
            for row in range(self.table.rowCount()):
                # a row the list is still building reads its state once made
                first = self.table.item(row, 0)
                if first is None:
                    continue
                snum = int(first.text().split()[0])
                if wanted is not None and snum not in wanted:
                    continue
                text = self.autosegLabelsText(snum)
                item = self.table.item(row, col)
                if item is None:
                    self.table.setItem(row, col, QTableWidgetItem(text))
                elif item.text() != text:
                    item.setText(text)
        finally:
            self.process_check_event = processing
        self.table.resizeColumnToContents(col)

    def setAutosegSource(self):
        """Pick the zarr and labels group the Autoseg labels column reads.

        Check the folder and group metadata before replacing the saved
        source. If the check fails, show the reason and keep the previous
        choice. Otherwise show the column and start reading the label data.
        """
        zarr_fp = FileDialog.get("dir", self, "Select Zarr File")
        if not zarr_fp:
            return
        if not zarr_fp.endswith("zarr"):
            notify("Selected file is not a valid zarr.")
            return
        try:
            groups = label_groups(zarr_fp)
        except OSError:
            notify("PyReconstruct cannot read this folder.")
            return
        if not groups:
            notify("This zarr has no label groups.")
            return
        zarr_fp = os.path.abspath(zarr_fp)
        current = self.series.autosegLabelsSource()
        if current and current[0] == zarr_fp and current[1] in groups:
            selected = current[1]
        else:
            selected = groups[0]
        structure = [
            ["Label group:"],
            [(True, "combo", groups, selected)],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Autoseg Labels")
        if not confirmed:
            return
        group = response[0]
        problem = local_copy_problem(zarr_fp, group, self.series)
        if problem:
            _notifyProblem(problem)
            return

        self.series.setAutosegLabelsSource(zarr_fp, group)
        self.mainwindow.seriesModified(True)
        self._autosegLabelsChanged()

    def locateAutosegLabels(self):
        """Read this computer's copy of the series' autoseg labels zarr.

        For a series saved on another computer, where the zarr folder it
        names is usually missing. The person picks their copy of that folder;
        the label group stays the saved one. The choice is kept for this
        series code and this saved folder and group, for this user account
        on this computer. The series file and its modified flag are left alone.
        """
        source = self.series.autosegLabelsSource()
        if source is None:
            notify(
                "This series has no autoseg labels to locate. "
                "Use List ▸ Set autoseg labels to pick them."
            )
            return
        if not self.series.canKeepLocalAutosegLabels():
            notify(
                "Give the series a code first, in Series ▸ Series code ▸ "
                "Set series code. PyReconstruct keeps the location by series code."
            )
            return
        saved, group = source
        structure = [
            ["The autoseg labels were saved at:"],
            [("plain_label", saved)],
            [("plain_label", f"Label group: {group}")],
        ]
        local = self.series.autosegLabelsLocalFolder()
        if local is not None:
            structure += [
                [], ["On this computer they are read from:"], [("plain_label", local)]
            ]
        structure += [[], ["Select the copy of this zarr folder on this computer."]]
        _, confirmed = QuickDialog.get(self, structure, "Locate Autoseg Labels")
        if not confirmed:
            return
        zarr_fp = FileDialog.get("dir", self, "Select Zarr File")
        if not zarr_fp:
            return
        zarr_fp = os.path.abspath(zarr_fp)
        # a folder that fails keeps the copy read now, if there is one
        problem = local_copy_problem(zarr_fp, group, self.series)
        if problem:
            _notifyProblem(problem)
            return
        with user_action():
            self.series.setAutosegLabelsLocalFolder(zarr_fp)
        self._autosegLabelsChanged()

    def useSavedAutosegLabels(self):
        """Read the autoseg labels from the folder saved in the series again.

        If another window with this series code changed the copy since this
        one read it, nothing is removed: the list shows the copy now kept,
        and the person can choose again.
        """
        if self.series.autosegLabelsSource() is None:
            notify("This series has no autoseg labels.")
            return
        shown = self.series.autosegLabelsLocalFolder()
        self.series.forgetLocalAutosegLabels()
        if self.series.autosegLabelsLocalFolder() != shown:
            labels = getattr(self.manager, "autoseg_labels", None)
            if labels is not None:
                labels.sourceChanged()
            notify(
                "The autoseg labels location changed in another window. "
                "Check it and try again."
            )
            return
        with user_action():
            removed = self.series.clearAutosegLabelsLocalFolder()
        if not removed:
            notify("The autoseg labels are already read from the saved location.")
            return
        labels = getattr(self.manager, "autoseg_labels", None)
        if labels is not None:
            labels.sourceChanged(reread=True)

    def _autosegLabelsChanged(self):
        """Read the new labels source, and show its column if it is off."""
        labels = getattr(self.manager, "autoseg_labels", None)
        if labels is not None:
            labels.sourceChanged(reread=True)
        # Another copy may have changed the layout since this list opened.
        columns = self.series.getOption("section_columns")
        if not dict(columns).get("Autoseg labels"):
            with user_action():
                self.series.setOption("section_columns", [
                    [name, True if name == "Autoseg labels" else shown]
                    for name, shown in columns
                ])
        self.refreshColumns()
        for other in self.manager.tables[self.name]:
            if other is not self:
                other.refreshColumns()

    def closeEvent(self, event):
        """Close the list; stop an unfinished scan no other list shows."""
        super().closeEvent(event)
        idle = getattr(self.manager, "autosegLabelsMaybeIdle", None)
        if idle is not None:
            idle()

    def refresh(self):
        """Reload the section data, and read the labels source again."""
        labels = getattr(self.manager, "autoseg_labels", None)
        if labels is not None:
            labels.forget()
        super().refresh()
    
    def _bcText(self, section_data : dict, item_type : str) -> str:
        """A Brightness or Contrast cell: the displayed profile's value, or
        blank on a section without that profile (a profile rename refused
        part way leaves the new name on some sections) or where its value is
        not a pair that can be drawn (usableBCValue), which the file keeps."""
        pair = section_data["bc_profiles"].get(self.series.bc_profile)
        if not usableBCValue(pair):
            return ""
        return str(pair[0 if item_type == "Brightness" else 1])

    def updateBC(self):
        """Show the displayed profile in the Brightness and Contrast columns.

        One pass over the rows, writing those two columns only, and one
        column resize: updateData finds a section's row by reading every row,
        and resizes every column for each. A list showing neither column is
        left alone.
        """
        columns = [
            (col, name) for col in range(self.table.columnCount())
            if (name := self.columnName(col)) in ("Brightness", "Contrast")
        ]
        if not columns:
            return
        sections = self.series.data["sections"]
        processing = self.process_check_event
        self.process_check_event = False
        try:
            for r in range(self.table.rowCount()):
                section_data = sections[int(self.table.item(r, 0).text().split()[0])]
                for col, name in columns:
                    self.table.setItem(r, col, QTableWidgetItem(
                        self._bcText(section_data, name)
                    ))
        finally:
            self.process_check_event = processing
        self.table.resizeColumnsToContents()

    def updateData(self, snum : int):
        """Update the tables for a single section.
        
            Params:
                snum (int): the section number to update
        """
        # iterate through rows to find section number
        for r in range(self.table.rowCount()):
            t = self.table.item(r, 0).text()
            t = t.split()[0]
            if int(t) == snum:
                self.setRow(snum, r)
    
    def getSelected(self, single=False):
        """Get the sections that are selected by the user.
        
            Params:
                single (bool): True if only one section should be selected
        """
        selected_rows = self.selectedRows()
        if len(selected_rows) < 1:
            return
        n_list = []
        for r in selected_rows:
            text = self.table.item(r, 0).text()
            n = int(text.split()[0])
            n_list.append(n)

        if single:
            if len(n_list) != 1:
                notify("Please select only one section for this option.")
                return
            else:
                return n_list[0]
        else:
            return n_list
    
    def columnName(self, col : int) -> str:
        """The header text of a column."""
        header = self.table.horizontalHeaderItem(col)
        return header.text() if header is not None else ""

    def itemChanged(self, item : QTableWidgetItem):
        """User checked a lock checkbox or finished typing a comment."""
        if not self.process_check_event:
            return
        # split first: the calgrid row's cell reads "0 (calgrid)", and a bare
        # int() raised, leaving the checkbox flipped on screen with the real
        # lock unchanged (found 2026-08-28); every sibling reader here splits
        snum = int(self.table.item(item.row(), 0).text().split()[0])
        if self.columnName(item.column()) == "Comment":
            self.setComments(item.text(), section_numbers=[snum])
            return
        lock = item.checkState() == Qt.CheckState.Checked
        self.lockSections(lock, section_numbers=[snum])
    
    def mouseDoubleClickEvent(self, event=None):
        """Edit a comment, or find the section, when double-clicked."""
        if event is not None and self.table is not None:
            item = self.table.itemAt(event.position().toPoint())
            if item is not None and self.columnName(item.column()) == "Comment":
                self.table.editItem(item)
                return
        super().mouseDoubleClickEvent(event)
        self.findSection()

    # RIGHT CLICK FUNCTIONS

    def lockSections(self, lock=True, section_numbers=None, log_event=True):
        """Lock or unlock a set of sections.
        
            Params:
                lock (bool): True if section should be locked
                section_numbers (list): the list of sections to modify
        """
        if section_numbers is None:
            section_numbers = self.getSelected()
        if not section_numbers:
            return
        
        self.mainwindow.saveAllData()

        # Progress comes from the shared section iterator rather than a
        # hand-rolled QProgressDialog: it loads each section, drives the bar,
        # and routes through Series' progress-reporter seam, so a headless
        # caller gets the null reporter instead of a Qt dialog. The dialog is
        # still skipped for a single section (a lock checkbox toggle), which is
        # what show_progress is guarding.
        for snum, section in self.series.enumerateSections(
            show_progress=len(section_numbers) > 1,
            message=f"{'Locking' if lock else 'Unlocking'} sections...",
            section_numbers=section_numbers,
        ):
            section.align_locked = lock
            section.save()
            if log_event:
                self.series.addLog(None, snum, f"{'Lock' if lock else 'Unlock'} section")

        self.manager.updateSections(section_numbers)
        
        # update the field
        self.mainwindow.field.reload()
        self.mainwindow.seriesModified(True)
    
    def setBC(self, section_numbers=None, b=None, c=None, inc=False, log_event=True):
        """Set the brightness/contrast for a set of sections.

        Deliberately NOT gated on the section lock. The lock protects
        ALIGNMENT -- the transform, and the operations that write it
        (arrow-key translation, align by correlation, affine align,
        propagation). Brightness and contrast are image *display* settings
        stored alongside the transform; changing them cannot move a section.
        Requiring an unlock to adjust them made the lock mean "read-only
        section", which it does not: the same lock already permits copying
        traces onto a locked section, and the field's own brightness and
        contrast shortcuts have never checked it. That left the two paths
        disagreeing about the same edit.

        One undo step takes the change back on every section it touched.
        """
        if section_numbers is None:
            section_numbers = self.getSelected()
            if not section_numbers:
                return

        if b is None or c is None:
            desc = "increment" if inc else "(-100 - 100)"

            structure = [
                [f"Brightness {desc}:", ("int", None, tuple(range(-100, 101)))],
                [f"Contrast {desc}:", ("int", None, tuple(range(-100, 100)))]
            ]
            response, confirmed = QuickDialog.get(self, structure, "Brightness/Contrast")
            if not confirmed:
                return
            
            b, c = tuple(response)

        if not self.mainwindow.field.prepareProfileAdjustment("bc"):
            return
        self.mainwindow.saveAllData()

        # Same shared iterator as lockSections: this loads and saves one section
        # at a time, so across a whole series it is slow enough to need saying so.
        # Changing brightness/contrast trips none of the trackers that give a
        # section its own undo state, so the series state carries each
        # section's values from before the change, and breakable=False keeps
        # it one step. Only the current profile's values: undo puts back that
        # profile alone, and a later slider edit in another profile stays.
        series_states = self.mainwindow.field.series_states
        for snum, section in self.series.enumerateSections(
            show_progress=len(section_numbers) > 1,
            message="Adjusting brightness/contrast...",
            series_states=series_states,
            breakable=False,
            section_numbers=section_numbers,
        ):
            if series_states is not None:
                series_states.recordBCValues(
                    snum, self.series.bc_profile,
                    (section.brightness, section.contrast),
                )
            if b is not None:
                if inc:
                    section.brightness += b
                else:
                    section.brightness = b
                section.brightness = max(-100, min(100, section.brightness))
            if c is not None:
                if inc:
                    section.contrast += c
                else:
                    section.contrast = c
                section.contrast = max(-100, min(100, section.contrast))
            section.save()
            if log_event:
                self.series.addLog(None, snum, "Modify brightness/contrast")
        
        self.manager.updateSections(section_numbers)
        
        # update the field
        self.mainwindow.field.reload()
        self.mainwindow.seriesModified(True)
    
    def resetBC(self):
        """Set the selected sections' brightness and contrast to 0 and 0.

        0 and 0 shows each image as it was acquired. Not lock-gated, for the
        reason given on ``setBC``.
        """
        self.setBC(b=0, c=0)

    def matchBC(self):
        """Match the brightness/contrast of the selected sections with the current section.

        Not lock-gated, for the reason given on ``setBC``.
        """
        section_numbers = self.getSelected()
        if not section_numbers:
            return

        b = self.mainwindow.field.section.brightness
        c = self.mainwindow.field.section.contrast
        self.setBC(section_numbers, b, c)
    
    def optimizeBC(self):
        """Match the brightness/contrast of the selected sections in the uniform profile.

        Not lock-gated, for the reason given on ``setBC``.
        """
        section_numbers = self.getSelected()
        if not section_numbers:
            return

        self.mainwindow.optimizeBC(section_numbers)

    def editThickness(self, log_event=True):
        """Modify the section thickness for a set of sections."""
        section_numbers = self.getSelected()
        if not section_numbers:
            return
        
        for snum in section_numbers:
            if self.series.data["sections"][snum]["locked"]:
                notify("Unlock section(s) before modifying.")
                return
        
        # get the existing section thickness
        snum = section_numbers[0]
        sthickness = self.series.data["sections"][snum]["thickness"]
        for snum in section_numbers[1:]:
            if self.series.data["sections"][snum]["thickness"] != sthickness:
                sthickness = 0
                break
        if sthickness:
            sthickness = str(sthickness)
        else:
            sthickness = ""

        # get the new section thickness from the user
        new_st, confirmed = QInputDialog.getText(
            self,
            "Section Thickness",
            "Enter section thickness (microns):",
            text=sthickness
        )
        if not confirmed:
            return

        try:
            thickness = float(new_st)
            if not math.isfinite(thickness) or thickness <= 0:
                raise ValueError
        except ValueError:
            notify("Section thickness must be a positive, finite number.")
            return
        
        self.mainwindow.saveAllData()

        # keep track of which objects to update
        modified_contours = set()

        # Reported by a user: setting thickness across 277 sections took about a
        # minute with nothing on screen. Each section is loaded, every contour on
        # it flagged, and the section written back, so the cost scales with the
        # selection and there is no cheaper way to do it -- what was missing was
        # saying so. The shared iterator supplies the bar.
        for snum, section in self.series.enumerateSections(
            show_progress=len(section_numbers) > 1,
            message="Setting section thickness...",
            section_numbers=section_numbers,
        ):
            section.thickness = thickness
            # flag all traces as modified because the thickness of the section has been changed
            section.modified_contours = set(section.contours.keys())
            # |=, not .union(): union returns a new set and discards it, so this
            # accumulator stayed empty and the updateObjects call after the loop
            # was a no-op on every run.
            modified_contours |= section.modified_contours
            section.save()
            self.manager.updateObjects(section.modified_contours)
            if log_event:
                self.series.addLog(None, snum, f"Change section thickness to {thickness}")
                
        self.manager.updateSections(section_numbers)
        self.manager.updateObjects(modified_contours)
        self.manager.updateZtraces(set(self.series.ztraces.keys()))  # update all of the ztrace distances

        self.mainwindow.field.reload()
        self.mainwindow.seriesModified(True)
            
    def editComment(self):
        """Ask for one comment and set it on the selected sections."""
        section_numbers = self.getSelected()
        if not section_numbers:
            return
        existing = {
            self.series.data["sections"][snum].get("comment", "")
            for snum in section_numbers
        }
        text = existing.pop() if len(existing) == 1 else ""
        comment, confirmed = QInputDialog.getText(
            self,
            "Section Comment",
            "Comment (leave empty to remove):",
            text=text
        )
        if not confirmed:
            return
        self.setComments(comment, section_numbers=section_numbers)

    def setComments(self, comment : str, section_numbers=None, log_event=True):
        """Set one comment on a set of sections.

        Both ways in (typing in the Comment cell, and Edit comment...) come
        here, and it has the shape of lockSections: save the field first, then
        change each section through the iterator, then reload the field. The
        field holds its own Section objects, so a comment written any other way
        would be overwritten by the field's next save.

        Deliberately NOT gated on the section lock, like setBC: the lock guards
        alignment and trace data, and a note changes neither. Not on the undo
        stack, like thickness and lock edits.

            Params:
                comment (str): the comment; "" removes it
                section_numbers (list): the sections to change
                log_event (bool): True to log each change
        """
        if section_numbers is None:
            section_numbers = self.getSelected()
        if not section_numbers:
            return
        comment = comment.strip()
        changed = [
            snum for snum in section_numbers
            if self.series.data["sections"][snum].get("comment", "") != comment
        ]
        if changed:
            self.mainwindow.saveAllData()
            for snum, section in self.series.enumerateSections(
                show_progress=len(changed) > 1,
                message="Setting section comments...",
                section_numbers=changed,
            ):
                section.comment = comment
                section.save()
                if log_event:
                    self.series.addLog(None, snum, "Edit section comment")

        # redraw the rows even when nothing changed, so a cell that was typed
        # into shows the stored text again
        self.manager.updateSections(section_numbers)

        if changed:
            self.mainwindow.field.reload()
            self.mainwindow.seriesModified(True)

    def editSrc(self, log_event=True):
        """Modify the image source for a single section."""
        snum = self.getSelected(single=True)
        if snum is None:
            return

        if self.series.data["sections"][snum]["locked"]:
            notify("Unlock section(s) before modifying.")
            return

        # get the existing section source
        src = self.series.data["sections"][snum]["src"]

        # get the new image source from the user
        new_src, confirmed = QInputDialog.getText(
            self,
            "Image source",
            "Enter image source:",
            text=src
        )
        if not confirmed:
            return
        # the name the section will load with
        new_src = Section.imageName(new_src)
        
        self.mainwindow.saveAllData()

        section = self.series.loadSection(snum)
        section.src = new_src
        section.save()
        
        if log_event:
            self.series.addLog(None, snum, f"Change section image source to {new_src}")

        self.mainwindow.field.reload()
        self.mainwindow.field.reloadImage()

        self.manager.updateSections([snum])
        self.mainwindow.seriesModified(True)
    
    def deleteSections(self):
        """Delete the sections selected by the user."""
        section_numbers = self.getSelected()
        if not section_numbers:
            return
        
        for snum in section_numbers:
            if self.series.data["sections"][snum]["locked"]:
                notify("Cannot delete locked sections.")
                return

        if set(self.series.sections) <= set(section_numbers):
            notify("Cannot delete every section. A series needs at least one.")
            return

        if not noUndoWarning():
            return
        
        self.mainwindow.saveAllData()

        # every list is empty while the numbers change (renumbering)
        with self.manager.renumbering():
            # saved below, once the field is off the deleted sections
            try:
                self.series.deleteSections(section_numbers, save=False)
            except FileNumberShared as e:
                # refused before anything changed
                notify(e.notice())
                return

            # clear the states
            self.mainwindow.field.clearStates()

            # switch to first section if current section is deleted
            if self.series.current_section in section_numbers:
                self.mainwindow.changeSection(sorted(list(self.series.sections.keys()))[0], save=False)

            # drop a flickered section that was deleted
            field = self.mainwindow.field
            if field.b_section is not None and field.b_section.n in section_numbers:
                field.b_section = None
                field.b_section_layer = None

            self.series.saveAfterRenumbering()

        self.mainwindow.seriesModified(True)
    
    def backspace(self):
        """Delete the sections."""
        self.deleteSections()
    
    def findSection(self, event=None):
        """Find the section selected by the user."""
        snum = self.getSelected(single=True)
        if snum is None:
            return
        
        self.mainwindow.changeSection(snum)
    
    def sectionContextMenu(self, event=None):
        """Executed when button is right-clicked: pulls up menu for user to modify traces."""
        if len(self.table.selectedIndexes()) == 0:
            return
        self.context_menu.exec(event.globalPos())

    # MENU-RELATED FUNCTIONS
    
    def modifyAllSrc(self, log_event=True):
        """Modify the image source for all sections."""
        # check to ensure all sections are unlocked
        for snum in self.series.sections:
            if self.series.data["sections"][snum]["locked"]:
                notify("Unlock section(s) before modifying.")
                return
            
        # attempt to use the last section src as an example
        snum = max(self.series.sections.keys())
        example_src = self.series.data["sections"][snum]["src"]
        if str(snum) in example_src:
            example_src = example_src.replace(str(snum), "#", 1)
        else:
            example_src = ""
        
        # get the new source name from the user
        new_src = ""
        while new_src.count("#") != 1:
            new_src, confirmed = QInputDialog.getText(
                self,
                "Rename Image Sources",
                "New image source name\n(use a single '#' symbol to represent the section number)",
                text=example_src
            )
            if not confirmed:
                return
            c = new_src.count("#")
            if c == 0:
                notify("Please use a '#' symbol to represent the section number.")
            elif c > 1:
                notify("Please use only one '#' symbol to represent the section number.")
        
        # edit all sections 
        s = new_src.split("#")
        if len(s) != 2:
            return
        max_digits = len(str(max(self.series.sections.keys())))
        names = {
            snum: s[0] + str(snum).zfill(max_digits) + s[1]
            for snum in self.series.sections
        }
        self.mainwindow.setImageNames(
            self.series,
            names,
            f"Change section image source to {new_src}" if log_event else None,
        )
    
    def reorderSections(self):
        """Reorder the sections so that they are in order."""
        # check to make sure all sections are unlocked
        for snum in self.series.sections:
            if self.series.data["sections"][snum]["locked"]:
                notify("Unlock section(s) before modifying.")
                return
            
        if not noUndoWarning():
            return
        
        self.mainwindow.saveAllData()

        d = dict(tuple((snum, i) for i, snum in enumerate(sorted(self.series.sections))))
        # every list is empty while the numbers change (renumbering)
        with self.manager.renumbering():
            # saved below, once the field has the new numbers
            try:
                self.series.reorderSections(d, save=False)
            except FileNumberShared as e:
                # refused before anything changed
                notify(e.notice())
                return
            self.series.addLog(None, None, "Reorder sections")
            self.reloadRenumberedField(d)
            self.series.saveAfterRenumbering()
    
    def insertSection(self, before=True):
        """Insert a section into the series."""
        if before:
            index = min(self.getSelected())
        else:
            index = max(self.getSelected()) + 1
        structure = [
            ["Image:", ("file", "", "*.jpg *.jpeg *.png *.tif *.tiff *.bmp")],
            ["Section number:", ("int", index)],
            ["Calibration (μm/px):", ("float", self.mainwindow.field.section.mag)],
            ["Thickness (μm):", ("float", self.mainwindow.field.section.thickness)]
        ]
        response, confirmed = QuickDialog.get(self, structure, "Create Section")
        if not confirmed:
            return
        
        src, index, mag, thickness = response
        if index < 0:
            notify("Section numbers cannot be negative.")
            return
        if not src:
            src = "no-image"
        else:
            src = os.path.basename(src)

        self.mainwindow.saveAllData()

        # every list is empty while the numbers change (renumbering)
        with self.manager.renumbering():
            try:
                renumbered = self.series.insertSection(
                    index,
                    src,
                    mag,
                    thickness,
                    save=False,
                )
            except FileNumberShared as e:
                # refused before anything changed
                notify(e.notice())
                return
            except OSError as e:
                message = INSERT_WRITE_FAILED.format(error=e)
                if message not in getattr(e, "__notes__", ()):
                    raise
                notify(message)
                return
            self.series.addLog(None, index, "Insert section")
            self.reloadRenumberedField(renumbered)
            self.series.saveAfterRenumbering()

    def reloadRenumberedField(self, renumbered : dict):
        """Load the field's sections again after the sections were renumbered.

        The field still holds its sections under their old numbers. A save
        writes each one to its own file (Section.save), but the field shows
        them, and loads the B section, by number. Everything was saved before
        the renumbering, so the files on disk are current.

            Params:
                renumbered (dict): old_snum : new_snum for every existing section
        """
        field = self.mainwindow.field
        if field.b_section is not None:
            if field.b_section.n in renumbered:
                # reload() loads the B section by its number
                field.b_section.n = renumbered[field.b_section.n]
            else:
                # the flickered section is no longer in the series
                field.b_section = None
                field.b_section_layer = None
        # the field draws from series.data, which still has the old numbers
        self.series.data.refresh()
        field.reload(clear_states=True)
