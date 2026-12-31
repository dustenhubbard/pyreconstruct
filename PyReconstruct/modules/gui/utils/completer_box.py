from PySide6.QtWidgets import QComboBox, QCompleter
from PySide6.QtCore import Qt

from .str_helper import sortList

class CompleterBox(QComboBox):

    def __init__(self, parent=None, str_list : list = [], allow_new=False, sort=True):
        """Create the CompleterBox widget.

            Params:
                sort (bool): False keeps `str_list` in the order given
        """
        super().__init__(parent)
        self.addItems(sortList(str_list) if sort else list(str_list))
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        completer = self.completer()
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setCaseSensitivity(Qt.CaseSensitive)
        self.check_text = not allow_new
        self.current_text = self.currentText()
        self.currentTextChanged.connect(self.checkText)
    
    def checkText(self, new_text : str):
        """Ensure that text matches one of the options, or is being deleted."""
        if not self.check_text:
            return
        
        if (
            self.completer().currentCompletion() or self.findText(new_text) != -1
            or self.current_text.startswith(new_text)
        ):
            self.current_text = new_text
        else:
            self.check_text = False
            self.setCurrentText(self.current_text)
            self.check_text = True
    
    def focusOutEvent(self, event):
        """Complete the text if exactly one option starts with it. An empty or
        ambiguous text stays as it is, for the window to check."""
        text = self.currentText()
        if self.check_text and text and self.findText(text) == -1:
            options = [self.itemText(i) for i in range(self.count())]
            fits = [option for option in options if option.startswith(text)]
            if len(fits) == 1:
                self.setCurrentText(fits[0])
        super().focusOutEvent(event)
