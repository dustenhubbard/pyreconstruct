"""A button for what can change while it is held."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QPushButton

MOUSE, KEY = "mouse", "key"


class ArmedButton(QPushButton):
    """A press does nothing once what the button is for changes, or the button
    is hidden or off, before it is let go. Each press is ended by what began
    it: the mouse, a key, or the timer that lets go for a screen reader.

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
        self.held = None    # by MOUSE or KEY. Down without either: a screen reader
        self.began = False  # True once a key pressed it (keyPressEvent)
        self.field = field
        self.setFocusPolicy(Qt.TabFocus if keys else Qt.NoFocus)
        self.pressed.connect(self._pressed)
        self.released.connect(self._released)

    def drop(self):
        """End a press that is held, without a click."""
        self.held = None
        self.setDown(False)

    def _letGo(self, held : bool, qt, event):
        """Have Qt let go of the button, for a click if this press holds it. If
        not, this press has ended, and another one stays."""
        if held:
            qt(event)
            return
        down, blocked = self.isDown(), self.blockSignals(True)
        qt(event)
        self.blockSignals(blocked)
        self.setDown(down)

    def timerEvent(self, event):
        # nothing stops this timer, so its press can be over and another held
        self._letGo(self.held is None and self.isDown(), super().timerEvent, event)

    def changeEvent(self, event):
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self.drop()
        super().changeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drop()
            # the second press of a double click was meant for what was here
            if event.type() == QEvent.MouseButtonDblClick:
                return
            self.held = MOUSE
            self.field.setFocus()  # a box that loses it can change what this is for
            if self.held is None:
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.held == MOUSE:  # Qt presses it again when the pointer comes back
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            held = self.held == MOUSE
            if held:
                self.held = None
            self._letGo(held, super().mouseReleaseEvent, event)
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        self.began = False
        super().keyPressEvent(event)
        if self.began:  # which keys do depends on the desktop
            self.held = KEY

    def keyReleaseEvent(self, event):
        self._letGo(self.held == KEY, super().keyReleaseEvent, event)

    def _pressed(self):
        self.began = True

    def _released(self):
        # also by Escape, or when the keyboard goes elsewhere. The mouse can
        # come back with its press.
        if self.held == KEY:
            self.held = None

    def hideEvent(self, event):
        # also with any panel around it, and the release can come all the same
        self.drop()
        super().hideEvent(event)
