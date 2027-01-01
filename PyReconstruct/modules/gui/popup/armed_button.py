"""A button for what can change while it is held."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QPushButton


class ArmedButton(QPushButton):
    """A press does nothing once what the button is for changes, or the button
    is hidden, before it is let go.

    Whoever changes what the button is for calls `drop`. A click with no press
    behind it, as from a screen reader, acts on what the button is for then.
    """

    def __init__(self, text : str, field, keys=False):
        """
            Params:
                text (str): what the button says
                field (QWidget): gets the keyboard with a press of the mouse
                keys (bool): True if Tab comes here too, for a press of Space
        """
        super().__init__(text)
        self.dropped = False  # the press of the mouse, until the next one
        self.field = field
        self.setFocusPolicy(Qt.TabFocus if keys else Qt.NoFocus)

    def drop(self):
        """End a press that is held, without a click."""
        self.dropped = True
        self.setDown(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            # the second press of a double click was meant for what was here
            self.dropped = event.type() == QEvent.MouseButtonDblClick
            self.field.setFocus()  # a box that loses it can change what this is for
        if not self.dropped:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.dropped:  # Qt presses it again when the pointer comes back
            super().mouseMoveEvent(event)

    def hideEvent(self, event):
        # also with any panel around it, and the release can come all the same
        self.drop()
        super().hideEvent(event)
