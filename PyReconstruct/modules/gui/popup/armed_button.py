"""A button for what can change while it is held."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QPushButton


class ArmedButton(QPushButton):
    """A press does nothing once what the button is for changes, or the button
    is hidden or off, before it is let go.

    Whoever changes what the button is for calls `drop`. A click with no press
    behind it acts on what the button is for then.
    """

    def __init__(self, text : str, field, keys=False):
        """
            Params:
                text (str): what the button says
                field (QWidget): gets the keyboard with a press of the mouse
                keys (bool): True if Tab comes here too, for a press of Space
        """
        super().__init__(text)
        self.dropped = False  # the last press, until the next one
        self.field = field
        self.setFocusPolicy(Qt.TabFocus if keys else Qt.NoFocus)
        self.pressed.connect(self._pressed)  # by whatever means

    def drop(self):
        """End a press that is held, without a click."""
        self.dropped = True
        self.setDown(False)

    def _pressed(self):
        self.dropped = False

    def timerEvent(self, event):
        # a screen reader's press is let go by a timer, which drop cannot stop
        blocked = self.blockSignals(self.dropped)
        super().timerEvent(event)
        self.blockSignals(blocked)

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self.drop()
        super().changeEvent(event)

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
