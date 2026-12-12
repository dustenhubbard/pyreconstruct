from PyReconstruct.modules.constants.settings_domain import user_action
from PySide6.QtWidgets import (
    QWidget,
    QDialog,
    QDialogButtonBox,
    QCheckBox,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QLabel
)

class HoverColumnsDialog(QDialog):

    # Available columns that can be displayed in the hover tooltip
    AVAILABLE_COLUMNS = [
        "Name",
        "Host",
        "Section Range",
        "Comment",
        "Object Alignment",
        "Object Groups",
        "Trace Tags",
    ]

    def __init__(self, parent : QWidget, columns : list):
        """Create a hover columns configuration dialog.

            Params:
                parent (QWidget): the parent widget
                columns (list): list of (column_name, enabled_bool) tuples
        """
        super().__init__(parent)

        self.setWindowTitle("Hover Display Columns")

        self.vlayout = QVBoxLayout()

        # Add description
        desc = QLabel("Select which columns appear when hovering over traces in the field:")
        self.vlayout.addWidget(desc)

        self.columns = columns.copy()
        self.createColumnsWidget()

        QBtn = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        buttonbox = QDialogButtonBox(QBtn)
        buttonbox.accepted.connect(self.accept)
        buttonbox.rejected.connect(self.reject)

        self.vlayout.addWidget(self.qsa)
        self.vlayout.addWidget(buttonbox)

        self.setLayout(self.vlayout)

    def createMoveButtons(self, index : int):
        """Create a pair of buttons to allow the column to be moved up and down.

            Params:
                index (int): the index corresponding to the buttons' place in self.columns
        """
        bttns = QVBoxLayout()
        bttns.setSpacing(0)
        bsize = (20, 20)
        style_sheet = """
        QPushButton {background-color: transparent; padding: 0px;}
        QPushButton:hover {border: 1px solid yellow;}
        """
        up_bttn = QPushButton(self.columns_widget)
        up_bttn.setStyleSheet(style_sheet)
        up_bttn.setText("▲")
        up_bttn.setFixedSize(*bsize)
        up_bttn.clicked.connect(lambda : self.moveRow(index=index, up=True))

        down_bttn = QPushButton(self.columns_widget)
        down_bttn.setStyleSheet(style_sheet)
        down_bttn.setText("▼")
        down_bttn.setFixedSize(*bsize)
        down_bttn.clicked.connect(lambda : self.moveRow(index=index, up=False))

        bttns.addWidget(up_bttn)
        bttns.addWidget(down_bttn)

        return bttns

    def createCheckbox(self, name : str, state : bool):
        """Create a checkbox with the column name.

            Params:
                name (str): the name of the column
                state (bool): True if column is included in hover display
        """
        cb = QCheckBox(self, text=name)
        cb.setChecked(state)
        cb.stateChanged.connect(lambda : self.checkColumn(name=name))
        return cb

    def createColumnsWidget(self):
        """Create the widget containing all column checkboxes and buttons."""
        columns_layout = QVBoxLayout()
        columns_layout.setSpacing(0)
        self.qsa = QScrollArea(self)
        self.columns_widget = QWidget(self)

        for i, (key, b) in enumerate(self.columns):
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addLayout(self.createMoveButtons(i))
            row.addWidget(self.createCheckbox(key, b))

            columns_layout.addLayout(row)

        self.columns_widget.setLayout(columns_layout)
        self.qsa.setWidget(self.columns_widget)

    def checkColumn(self, name : str):
        """Called when a column is checked.

            Params:
                name (str): the name of the column
        """
        for i, (key, b) in enumerate(self.columns.copy()):
            if key == name:
                n, s = self.columns[i]
                self.columns[i] = (n, not s)
                return

    def resetColumnsWidget(self):
        """Reset the widget containing all the columns (called when order is changed)."""
        self.columns_widget.close()
        pos = self.qsa.verticalScrollBar().value()
        self.qsa.close()
        self.createColumnsWidget()
        self.qsa.verticalScrollBar().setValue(pos)
        self.vlayout.insertWidget(1, self.qsa)

    def moveRow(self, index : int, up=True):
        """Move a column in the hover display.

            Params:
                index (int): the index of the column to move
                up (bool): True if column should be moved up
        """
        if not up and index == len(self.columns) - 1:
            return
        elif up and index == 0:
            return
        item = self.columns.pop(index)
        index += (-1 if up else 1)
        self.columns.insert(index, item)
        self.resetColumnsWidget()

    def exec(self):
        """Run the dialog."""
        confirmed = super().exec()
        if confirmed:
            return self.columns, True
        else:
            return None, False


def displayed_hover_columns(series):
    """An empty saved list shows all columns until the user changes them."""
    stored = series.getOption("hover_columns")
    if stored:
        return [tuple(row) for row in stored]
    return [(name, True) for name in HoverColumnsDialog.AVAILABLE_COLUMNS]


class HoverColumnsOptionWidget(QWidget):
    """The "Hover display columns: Configure..." row of Series > Options.

    Every page the options dialog holds must answer accept(close=False) and
    set(): OK calls the first on all pages, then the second. This row used to
    be a bare QWidget, so OK raised AttributeError on it and the whole dialog
    failed to close (reported from 1.23.0-beta-5, September 2026; present
    since the row landed in beta-3). It also wrote the option the moment the
    inner dialog closed, so Cancel on the outer dialog could not undo it.
    The choice now waits for OK like every other option.
    """

    def __init__(self, parent, series):
        super().__init__(parent)
        self.series = series
        self._opening = displayed_hover_columns(series)
        self.columns = self._opening.copy()
        self._changed = False

        layout = QHBoxLayout()
        layout.addWidget(QLabel("Hover display columns:", self))
        button = QPushButton("Configure...", self)
        button.clicked.connect(self.configure)
        layout.addWidget(button)
        layout.addStretch()
        self.setLayout(layout)

    def configure(self):
        columns, confirmed = HoverColumnsDialog(self, self.columns).exec()
        if confirmed:
            self.columns = columns
            self._changed = self.columns != self._opening

    # --- options-dialog protocol (accept -> set) -----------------------------

    def accept(self, close=True):
        return True

    def set(self):
        if self._changed:
            with user_action():
                self.series.setOption("hover_columns", self.columns)
