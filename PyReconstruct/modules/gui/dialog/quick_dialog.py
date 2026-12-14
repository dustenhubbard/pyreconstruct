import os

from PySide6.QtWidgets import (
    QWidget,
    QDialog, 
    QDialogButtonBox, 
    QLabel, 
    QLineEdit,
    QTextEdit,
    QVBoxLayout,
    QHBoxLayout,
    QCheckBox,
    QRadioButton,
    QGridLayout,
    QTabWidget,
    QScrollArea,
)
from PySide6.QtCore import Qt

from .helper import resizeLineEdit, BrowseWidget, MultiInput, SliderWidget
from .color_button import ColorButton
from .shape_button import ShapeButton
from PyReconstruct.modules.gui.utils import notify, CompleterBox

class InputField():

    def __init__(self, type, widget, check_params=None, required=False):
        self.type = type
        self.widget = widget
        self.check_params = check_params
        self.required = required
    
    def getResponse(self):
        if self.type == "text" or self.type == "textbox":
            t = self.widget.text() if self.type == "text" else self.widget.toPlainText()
            if not t and self.required:
                notify("Please enter a response.")
                return None, False
            else:
                return t, True
        elif self.type in ("multitext", "multicombo"):
            l = self.widget.getEntries()
            if not l and self.required:
                notify("Please enter a response.")
                return None, False
            elif self.type == "multicombo":
                if self.widget.restrict_to_opts:
                    for item in l:
                        if item not in self.widget.combo_items:
                            notify("Please enter a valid response from the drop-down menu.")
                            return None, False
                return l, True
            else:
                return l, True
        elif self.type == "int":
            if not self.widget.text():
                if self.required:
                    notify("Please enter an integer.")
                    return None, False
                else:
                    return None, True
            try:
                n = int(self.widget.text())
                if self.check_params:
                    if n in self.check_params:
                        return n, True
                    else:
                        notify("Please enter a valid integer.")
                        return None, False
                else:
                    return n, True
            except ValueError:
                notify("Please enter a valid integer.")
                return None, False
        elif self.type == "float":
            if not self.widget.text():
                if self.required:
                    notify("Please enter a number.")
                    return None, False
                else:
                    return None, True
            try:
                n = float(self.widget.text())
                if self.check_params:
                    lower, upper = tuple(self.check_params)
                    if lower <= n <= upper:
                        return n, True
                    else:
                        notify("Please enter a valid number.")
                        return None, False
                else:
                    return n, True
            except ValueError:
                notify("Please enter a valid number.")
                return None, False
        elif self.type == "slider":
            return self.widget.value(), True
        elif self.type == "combo":
            t = self.widget.currentText()
            if t == "" and self.required:
                notify("Please select a field from the dropdown menu.")
                return None, False
            elif self.widget.findText(t) == -1:
                notify("Please enter a valid field from the dropdown menu.")
                return None, False
            else:
                return t, True
        elif self.type == "check" or self.type == "radio":
            response = []
            layout = self.widget.layout()
            for i in range(layout.count()):
                bttn = layout.itemAt(i).widget()
                response.append((bttn.text(), bttn.isChecked()))
            return response, True
        elif self.type == "file" or self.type == "dir":
            r = self.widget.text()
            if r:
                if os.path.isdir(r) or os.path.isfile(r):
                    return r, True
                else:
                    notify("Please select a valid path.")
                    return None, False
            else:
                if self.required:
                    notify("Please enter a path.")
                    return None, False
                else:
                    return None, True
        elif self.type == "color":
            c = self.widget.getColor()
            if c is None:
                if self.required:
                    notify("Please select a color.")
                    return None, False
                else:
                    return None, True
            else:
                return c, True
        elif self.type == "shape":
            s = self.widget.getShape()
            if not s:
                if self.required:
                    notify("Please select a shape.")
                    return None, False
                else:
                    return None, True
            else:
                return s, True


class QuickDialog(QDialog):

    def __init__(self, parent, structure : list, title : str, grid=False,
                 include_confirm=True, cancelable=True, spacing=1, *, exact_floats=False, scrollable=False):
        """Create a quick dialog from a given structure.
        
            Params:
                parent (QWidget): the widget containing the dialog
                structure (list): the structure of the dialog
                title (str): the title of the dialog
                grid (bool): True if structure should be grid-style
                spacing (int): the spacing between the widgets
                exact_floats (bool): show enough digits to recover the original value
            scrollable (bool): scroll long forms above the confirmation buttons
        """
        QDialog.__init__(self, parent)

        # A CONFIRMABLE quick dialog is destroyed on close, not merely
        # hidden: those are one-shot popups parented to the main window,
        # fired once per gesture from ~54 call sites, and without this each
        # one survived as a dead child for the whole session (found
        # 2026-08-28). Deletion is DEFERRED, so the exec-then-harvest
        # pattern every caller uses still reads its widgets first;
        # malformed_contours.py documents the same arrangement. The
        # include_confirm=False flavor is exempt: OptionWidget embeds it as
        # a persistent page inside the options dialog.
        if include_confirm:
            self.setAttribute(Qt.WA_DeleteOnClose)

        vlayout, self.inputs = getLayout(self, structure, grid, spacing, exact_floats=exact_floats)

        if scrollable:
            # The user can add rows after the dialog opens. Let the form grow
            # inside the viewport while OK and Cancel stay in the outer layout.
            form = QWidget()
            vlayout.setContentsMargins(0, 0, 0, 0)
            form.setLayout(vlayout)
            scroll = QScrollArea(self)
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(form)
            room = self.screen().availableGeometry()
            hint = form.sizeHint()
            width = hint.width() + scroll.verticalScrollBar().sizeHint().width()
            scroll.setMinimumWidth(min(width, room.width() * 3 // 4))
            scroll.setMinimumHeight(min(hint.height(), room.height() // 2))
            vlayout = QVBoxLayout()
            vlayout.setSpacing(spacing)
            vlayout.addWidget(scroll)

        if include_confirm:
            self.setWindowTitle(title)
            if cancelable:
                QBtn = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
            else:
                QBtn = QDialogButtonBox.Ok
            buttonbox = QDialogButtonBox(QBtn)
            buttonbox.accepted.connect(self.accept)
            buttonbox.rejected.connect(self.reject)
            vlayout.addSpacing(10)
            vlayout.addWidget(buttonbox)
        else:
            lbl = QLabel(self, text=title)
            f = lbl.font()
            f.setBold(True)
            lbl.setFont(f)
            vlayout.insertWidget(0, lbl, alignment=Qt.AlignHCenter)

        self.setLayout(vlayout)

    def accept(self, close=True):
        """Overwritten from parent class.
        
            Params:
                close (bool): True if widget should be closed when successful
        """
        self.responses = []
        for input in self.inputs:
            r, is_valid = input.getResponse()
            if not is_valid:
                return False
            else:
                self.responses.append(r)
        self.responses = tuple(self.responses)
        
        if close: QDialog.accept(self)
        
        return True
    
    def exec(self):
        "Run the dialog."
        confirmed = super().exec()
        if confirmed:
            return self.responses, True
        else:
            return None, False
    
    def get(parent : QWidget, structure : list, title="Dialog", grid=False, cancelable=True, spacing=1, *, scrollable=False):
        """Create a quick dialog and return the inputs.
        
            Params:
                parent (QWidget): the parent of the input dialog
                structure (list): the structure of the input dialog
                title (str): the title of the dialog
                grid (bool): True if grid layout
                cancelable (bool): True if cancel button is present on dialog
                spacing (int): the spacing between the widgets
        """
        return QuickDialog(
            parent, structure, title, grid, cancelable=cancelable, spacing=spacing,
            scrollable=scrollable,
        ).exec()


class QuickTabDialog(QuickDialog):

    def __init__(self, parent, structures : dict, title="Dialog", grid=False, scrollable=False):
        """Create a quick dialog and return the inputs.
        
            Params:
                parent (QWidget): the parent of the input dialog
                structure (dict): the structure of the input dialog
                title (str): the title of the dialog
                grid (bool): True if grid layout
        """
        QDialog.__init__(self, parent)

        self.setWindowTitle(title)
        
        self.inputs = {}

        self.tab_widget = QTabWidget(self)

        for n, s in structures.items():
            vlayout, inputs = getLayout(self, s, grid)
            self.inputs[n] = inputs
            w = QWidget(self)
            w.setLayout(vlayout)
            self.tab_widget.addTab(w, n)

        full_vlayout = QVBoxLayout()
        if scrollable:
            qsa = QScrollArea(self)
            qsa.setWidget(self.tab_widget)
            qsa.setHorizontalScrollBar(None)
            full_vlayout.addWidget(qsa)
        else:
            full_vlayout.addWidget(self.tab_widget)    

        QBtn = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        buttonbox = QDialogButtonBox(QBtn)
        buttonbox.accepted.connect(self.accept)
        buttonbox.rejected.connect(self.reject)

        full_vlayout.addWidget(buttonbox)

        self.setLayout(full_vlayout)
    
    def get(parent : QWidget, structures : list, title="Dialog", grid=False):
        """Create a quick dialog with tabs and return the inputs.
        
            Params:
                parent (QWidget): the parent of the input dialog
                structures (list): the structure of the input dialog
                title (str): the title of the dialog
                grid (bool): True if grid layout
        """
        return QuickTabDialog(parent, structures, title, grid).exec()

    def accept(self):
        """Overwritten from parent class."""
        self.responses = {}

        for tab_name, inputs in self.inputs.items():
            self.responses[tab_name] = []
            for input in inputs:
                r, is_valid = input.getResponse()
                if not is_valid:
                    return
                else:
                    self.responses[tab_name].append(r)
        
        QDialog.accept(self)


def getLayout(parent, structure : list, grid : bool = False, spacing=1, *, exact_floats=False):
    """Return the layout for a given structure.
    
        Params:
            structure (list): the structure of the layout
            grid (bool): True if structure should be made as a grid
            spacing (int): the spacing between the widgets
    """
    inputs = []

    if grid:
        grid_layout = QGridLayout()
        r = 0
        c = 0
    vlayout = QVBoxLayout()
    vlayout.setSpacing(spacing)

    for row_structure in structure:
        if not row_structure:  # vertical layout spacer
            if grid:
                r += 1
            else:
                vlayout.addSpacing(5)
            continue
        
        if not grid:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(4)
        for item in row_structure:
            if not item:  # Spacer
                if grid:
                    c += 1
                else:
                    row_layout.addStretch()
                continue
            elif type(item) is str:  # Label
                w = QLabel(parent, text=item)
            else:
                # checking for leading bool to mark required status
                if type(item[0]) is bool:
                    required = item[0]
                    item = item[1:]
                else:
                    required = False
                widget_type = item[0]
                params = item[1:]
                if widget_type == "plain_label":  # Literal text from a file or user
                    w = QLabel(parent)
                    w.setTextFormat(Qt.PlainText)
                    w.setText(params[0])
                elif widget_type == "text" or widget_type == "textbox":  # Text input
                    # Params structure: str
                    text = params[0]
                    w = QLineEdit(text, parent) if widget_type == "text" else QTextEdit(text.replace("\n", "<br/>"), parent)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "multitext":
                    # Params structure: list
                    entries = params[0]
                    w = MultiInput(parent, entries)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "int" or widget_type == "float": 
                    # Params structure: int, optional: list[int]
                    n = params[0]
                    if len(params) > 1:
                        options = params[1]
                    else:
                        options = None
                    if n is None:
                        w = QLineEdit("", parent)
                    elif widget_type == "int":
                        w = QLineEdit(str(n), parent)
                        resizeLineEdit(w, "000000")
                    elif widget_type == "float":
                        text = str(n) if exact_floats else str(round(n, 8))
                        w = QLineEdit(text, parent)
                        width_sample = "0.000000000"
                        if exact_floats:
                            width_sample = max(width_sample, text, key=w.fontMetrics().horizontalAdvance)
                        resizeLineEdit(w, width_sample)
                    inputs.append(InputField(widget_type, w, options, required=required))
                elif widget_type == "slider":
                    # Params: value (int, opt), then in either order:
                    #   tick_interval (int, opt) and an options dict (opt).
                    # The dict is how a caller opts into a range other than
                    # 0-100 and into units for the readout:
                    #   "minimum" / "maximum" (int)  the slider's own range
                    #   "suffix" (str)               appended to the number
                    #   "fmt" (callable)             renders the whole readout
                    # A caller that passes neither gets the old 0-100 slider,
                    # now with ticks and a plain numeric readout.
                    value = params[0] if params else 0
                    tick_interval = None
                    opts = {}
                    for param in params[1:]:
                        if isinstance(param, dict):
                            opts = param
                        elif param:
                            tick_interval = param
                    w = SliderWidget(
                        parent,
                        value=value,
                        minimum=opts.get("minimum", 0),
                        maximum=opts.get("maximum", 100),
                        tick_interval=tick_interval,
                        suffix=opts.get("suffix", ""),
                        fmt=opts.get("fmt"),
                    )
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "combo":
                    # Params structure: list[str], optional: str
                    options = params[0]
                    if len(params) > 1:
                        selected = params[1]
                    else:
                        selected = None
                    w = CompleterBox(parent)
                    if not required or selected is None:
                        w.addItem("")
                    w.addItems(list(options))
                    if selected:
                        w.setCurrentText(selected)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "multicombo":
                    # Params structure: list of options, entries, bool restrict to list opts
                    opts = params[0]
                    entries = params[1] if len(params) > 1 else []
                    restrict_opts = params[2] if len(params) > 2 else True 
                    w = MultiInput(parent, entries, True, opts, restrict_opts)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "check" or widget_type == "radio":
                    # Params structure list[(str, bool)]
                    w = QWidget(parent)
                    vl = QVBoxLayout()
                    vl.setSpacing(1)
                    for text, checked in params:
                        if widget_type == "check":
                            bttn = QCheckBox(text, w)
                        else:
                            bttn = QRadioButton(text, w)
                        bttn.setChecked(checked)
                        vl.addWidget(bttn)
                    w.setLayout(vl)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "file" or widget_type == "dir":
                    # Params structure: str (default filepath), str (filter; only for file)
                    fp = params[0]
                    if widget_type == "file":
                        filter = params[1]
                    else:
                        filter = None
                    w = BrowseWidget(parent, type=widget_type, default_fp=fp, filter=filter)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "color":
                    # Params structure: tuple
                    color = params[0]
                    w = ColorButton(color, parent)
                    inputs.append(InputField(widget_type, w, required=required))
                elif widget_type == "shape":
                    # Params structure: list
                    points = params[0]
                    if not points:
                        points = []
                    w = ShapeButton(points, parent)
                    inputs.append(InputField(widget_type, w, required=required))
                
            if grid:
                grid_layout.addWidget(w, r, c)
                c += 1
            else:
                row_layout.addWidget(w)

        if grid:
            r += 1
            c = 0
        else:
            vlayout.addLayout(row_layout)
    
    if grid:
        vlayout.addLayout(grid_layout)
    
    return vlayout, inputs

