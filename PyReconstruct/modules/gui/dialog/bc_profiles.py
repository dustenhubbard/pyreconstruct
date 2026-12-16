from PySide6.QtWidgets import (
    QWidget, 
    QDialog, 
    QDialogButtonBox, 
    QHBoxLayout, 
    QLabel,
    QVBoxLayout, 
    QPushButton, 
    QInputDialog,
    QTableWidget,
    QTableWidgetItem
)

from PySide6.QtCore import Qt

from PyReconstruct.modules.gui.utils import (
    notify, bc_profile_label, ordered_bc_profiles, bc_profile_name_taken,
    BC_BASE_PROFILE, BC_BASE_LABEL,
)

class ProfileList(QTableWidget):

    def __init__(self, parent : QWidget, profile_names : list, current_profile : str):
        """Create an profile list widget."""
        self.pdict = {}
        for a in sorted(profile_names):
            self.pdict[a] = a
        # Only a listed profile maps to None (removed): a name added in this
        # dialog and then removed or renamed is dropped, so it cannot remove
        # a profile of that name that only other sections have.
        self.listed = set(profile_names)
        self.current_profile = current_profile

        super().__init__(0, 1, parent)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.horizontalHeader().hide()

        self.createTable()
            
    def createTable(self):
        """Create the table."""
        # remove rows
        while self.rowCount():
            self.removeRow(0)
        # create the rows
        # shown by its label ("default" is "original"), acted on by its key
        r = 0
        listed = [a for a in self.pdict if self.pdict[a] is not None]
        for a in ordered_bc_profiles(listed):
            self.insertRow(r)
            item = QTableWidgetItem(bc_profile_label(str(a), listed))
            item.setData(Qt.UserRole, a)
            self.setItem(r, 0, item)
            r += 1
        self.resizeColumnsToContents()
    
    def getSelectedProfiles(self) -> list[str]:
        """Get the name of the objects highlighted by the user.
        
            Returns:
                (list): the name of the objects
        """
        selected_indexes = self.selectedIndexes()
        profiles = []
        for i in selected_indexes:
            r = i.row()
            profiles.append(self.item(r, 0).data(Qt.UserRole))
        return profiles

    def nameTaken(self, name : str) -> bool:
        """True if a new or renamed profile cannot take this name.

        "original" is the label of the "default" profile, so neither name is
        free, even though only one of them is a key (bc_profile_name_taken).
        """
        listed = [a for a in self.pdict if self.pdict[a] is not None]
        return bc_profile_name_taken(name, listed)
    
    def addProfile(self, profile : str):
        """Add an profile to the list.
        
            Params:
                profile (str): the name for the new profile
        """
        if profile in self.pdict and self.pdict[profile] is not None:
            return
        self.pdict[profile] = self.current_profile
        self.createTable()
    
    def removeProfile(self, profile : str):
        """Remove an profile from the list.
        
            Params:
                profile(str): the name of the profile to remove
        """
        if profile not in self.pdict or profile == BC_BASE_PROFILE:
            return
        self.forget(profile)
        self.createTable()
    
    def renameProfile(self, profile : str, new_name : str):
        """Rename an profile on the list.
        
            Params:
                profile (str): the profile to rename
                new_name (str): the new name for the profile
        """
        if (profile not in self.pdict or 
            (new_name in self.pdict and self.pdict[profile] is not None) or 
            profile == BC_BASE_PROFILE):
            return
        self.pdict[new_name] = self.pdict[profile]
        self.forget(profile)
        self.createTable()

    def forget(self, profile : str):
        """Take a profile off the list: removed if it was listed, dropped if new.

            Params:
                profile (str): the profile
        """
        if profile in self.listed:
            self.pdict[profile] = None
        else:
            del self.pdict[profile]

class BCProfilesDialog(QDialog):

    def __init__(self, parent : QWidget, profile_names : list, current_profile : str):
        """Create an object group dialog.
        
            Params:
                parent (QWidget): the parent widget
                profile_names (list): the list of profiles
        """
        super().__init__(parent)

        self.setWindowTitle("Brightness/Contrast Profiles")

        title_text = QLabel(self, text="Switch to Profile")

        self.table = ProfileList(self, profile_names, current_profile)

        remove_bttn = QPushButton(self, "remove", text="Remove")
        remove_bttn.clicked.connect(self.removeProfiles)

        rename_bttn = QPushButton(self, "rename", text="Rename...")
        rename_bttn.clicked.connect(self.renameProfile)

        new_bttn = QPushButton(self, "new", text="New...")
        new_bttn.clicked.connect(self.newProfile)

        bttns = QHBoxLayout()
        bttns.addWidget(remove_bttn)
        bttns.addWidget(rename_bttn)
        bttns.addWidget(new_bttn)

        QBtn = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        buttonbox = QDialogButtonBox(QBtn)
        buttonbox.accepted.connect(self.accept)
        buttonbox.rejected.connect(self.reject)

        vlayout = QVBoxLayout()
        vlayout.setSpacing(10)
        vlayout.addWidget(title_text)
        vlayout.addWidget(self.table)
        vlayout.addLayout(bttns)
        vlayout.addWidget(buttonbox)

        self.setLayout(vlayout)
    
    def newProfile(self):
        """Add a new profile to the list."""
        new_profile, confirmed = QInputDialog.getText(self, "New Profile", "New profile name:")
        if not confirmed:
            return
        if self.table.nameTaken(new_profile):
            notify("This profile already exists.")
            return
        self.table.addProfile(new_profile)
    
    def removeProfiles(self):
        """Remove selected profiles from the list."""
        profiles = self.table.getSelectedProfiles()
        if BC_BASE_PROFILE in profiles:
            notify(f"Cannot remove the {BC_BASE_LABEL} profile.")
            return
        
        for a in profiles:
            self.table.removeProfile(a)
    
    def renameProfile(self):
        """Rename a selected profile."""
        profiles = self.table.getSelectedProfiles()
        if len(profiles) > 1:
            notify("Please select only one profile to rename.")
            return
        elif len(profiles) == 0:
            return
        a = profiles[0]
        if a == BC_BASE_PROFILE:
            notify(f"Cannot rename the {BC_BASE_LABEL} profile.")
            return
        
        new_name, confirmed = QInputDialog.getText(self, "Rename Profile", "New profile name:")
        if not confirmed:
            return
        if new_name in self.table.pdict or self.table.nameTaken(new_name):
            notify("This profile already exists.")
            return
        
        self.table.renameProfile(a, new_name)
        
    def accept(self):
        """Overwritten from parent class."""
        profiles = self.table.getSelectedProfiles()
        if len(profiles) > 1:
            notify("Please select only one profile from the list.")
            return
        super().accept()
        
    def exec(self):
        """Run the dialog."""
        confirmed = super().exec()
        profiles = self.table.getSelectedProfiles()
        if profiles:
            a = profiles[0]
        else:
            a = None
        if confirmed:
            return (
                a,
                self.table.pdict
            ), True
        else:
            return None, False