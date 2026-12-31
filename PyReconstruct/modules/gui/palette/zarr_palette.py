from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QPushButton, QComboBox, QLabel

from .outlined_label import OutlinedLabel
from PyReconstruct.modules.gui.utils.fonts import uiFont

class ZarrPalette():

    def __init__(self, group_names : list, mainwindow : QWidget):
        """Create the mouse dock widget object.
        
            Params:
                group_names (list): the list of group names
                mainwindow (MainWindow): the parent main window of the dock
        """
        if "raw" in group_names:
            group_names.remove("raw")
        
        self.mainwindow = mainwindow
        
        self.lbl = OutlinedLabel(self.mainwindow)
        self.lbl.setText("Zarr Groups")
        self.lbl.setFont(uiFont(16))
        
        self.lbl.resize(self.lbl.sizeHint())
        self.lbl.show()

        self.cb = QComboBox(self.mainwindow)
        self.cb.addItem("")
        self.cb.addItems(group_names)
        self.cb.resize(self.cb.sizeHint())
        self.cb.currentTextChanged.connect(self.changeGroup)
        self.cb.show()

        # "Shuffle colors" reshuffles the preview colors; a one-line caption
        # states plainly what the button does and that the import keeps what
        # the preview shows. Both are shown only for segmentation groups (see
        # changeGroup), alongside "Import Contours".
        self.shuffle_bttn = QPushButton(self.mainwindow, text="Shuffle colors")
        self.shuffle_bttn.resize(self.shuffle_bttn.sizeHint())
        self.shuffle_bttn.clicked.connect(self.mainwindow.shuffleAutosegColors)
        self.shuffle_bttn.hide()

        self.caption = OutlinedLabel(self.mainwindow)
        self.caption.setText("Shuffle recolors the preview; import keeps what you see.")
        self.caption.setFont(uiFont(10, bold=False))
        self.caption.resize(self.caption.sizeHint())
        self.caption.hide()

        self.bttn = QPushButton(self.mainwindow, text="Import Contours")
        self.bttn.resize(self.bttn.sizeHint())
        self.bttn.clicked.connect(lambda : self.mainwindow.importLabels(all=True))
        self.bttn.hide()

        # says when the overlay can be out of place (see updateNotice); it
        # looks like the field's focus hint, and clicks go to the field
        self.notice = QLabel(self.mainwindow)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.notice.setStyleSheet(
            "QLabel { background-color: rgba(0, 0, 0, 170); color: white;"
            " border-radius: 4px; padding: 4px 8px; }"
        )
        self.notice.hide()
        self.noticed = None

        self.placeWidgets()

    def placeWidgets(self):
        """Place the widgets in the correct locations."""
        y = (
            self.mainwindow.field.y() + self.mainwindow.field.height() -
            (15 + self.lbl.height() + self.cb.height())
        )
        if self.bttn.isVisible():
            y -= (5 + self.caption.height() + 5 + self.shuffle_bttn.height()
                  + 5 + self.bttn.height())
            widgets = (self.lbl, self.cb, self.caption, self.shuffle_bttn, self.bttn)
        else:
            widgets = (self.lbl, self.cb)

        # above the others, which stay where they are without it
        self.notice.move(
            self.mainwindow.field.x() + 10, y - 5 - self.notice.height()
        )

        for widget in widgets:
            x = self.mainwindow.field.x() + 10
            widget.move(x, y)
            y += 5 + widget.height()

    def changeGroup(self, group_name):
        """Change the group for the overlay displayed.
        
            Params:
                group_name (str): the name of the group to change to
        """
        show = group_name.startswith("seg")
        for w in (self.bttn, self.shuffle_bttn, self.caption):
            w.setVisible(show)
        self.placeWidgets()
        self.mainwindow.setLayerGroup(group_name)

    def updateNotice(self, layer, section):
        """Show or hide the notice that the overlay can be out of place.

        Every redraw calls this, but the saved transform is compared only when
        the overlay (or None), the section or its transform is another one.
        """
        shown = layer and (layer, section.n, section.tform.getList())
        if shown == self.noticed:
            return
        self.noticed = shown
        text = layer.alignmentNotice(section) if layer else ""
        self.notice.setText(text)
        self.notice.adjustSize()
        self.notice.setVisible(bool(text))
        self.placeWidgets()

    def close(self):
        """Close all widgets."""
        self.lbl.close()
        self.cb.close()
        self.caption.close()
        self.shuffle_bttn.close()
        self.bttn.close()
        self.notice.close()
