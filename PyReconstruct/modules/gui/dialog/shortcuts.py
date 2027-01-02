from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QWidget,
    QDialog,
    QGridLayout,
    QLineEdit,
    QPushButton,
    QDialogButtonBox,
    QVBoxLayout,
    QScrollArea,
    QKeySequenceEdit,
    QStyle,
)
from PySide6.QtGui import QKeySequence, QAction

from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.constants.roi_mode import (
    ACTION_KEYS as ROI_ACTION_KEYS, roi_mode_enabled,
)
from PyReconstruct.modules.gui.modifiers import (
    MODIFIER_KEYS,
    canonical,
    display_label,
    modifiers_to_string,
    resolve,
    usable_modifiers,
)
from PyReconstruct.modules.gui.utils import notify
from .chosen_options import ChosenOptions


#: Rows whose binding is a held modifier combination rather than a key sequence.
#: Keyed by the option name, valued by the placeholder shown when it is unbound.
MODIFIER_ROWS = {"focus_edit_modifier": "(no modifier: click alone edits nothing)"}

#: Keys that explicitly unbind the row, i.e. choose the documented "off" state.
#: A read-only `QLineEdit` swallows both and does nothing with them, so nothing
#: is taken away by giving them a meaning here.
UNBIND_KEYS = (Qt.Key_Backspace, Qt.Key_Delete)


class ModifierEdit(QLineEdit):
    """Capture whatever modifier combination the user holds.

    `QKeySequenceEdit` cannot do this. It drops a modifier-only key press on the
    floor and waits for a real key, and the strings that look like bare modifiers
    parse to *key codes* rather than modifier flags. `gui/modifiers.py` records
    both measurements. So the capture is written out here: accumulate the flags
    while modifier keys go down, commit the accumulation when one comes back up.

    Read-only, so the box cannot be typed into; it is filled by holding keys.

    **Unbinding is a gesture too.** An empty binding is a documented choice —
    `default_settings` says "empty means the edit click is off", `focus_edit_p`
    honours it, and `MODIFIER_ROWS` supplies a placeholder advertising it — but
    the accumulate/commit protocol above can only ever *add* flags, and
    `keyReleaseEvent` refuses to commit an empty accumulation. So the state was
    advertised with no gesture that reached it. Two are offered here, both
    landing on `setModifierString("")`:

    1. a trailing clear button, the affordance the key-sequence rows get from
       `setClearButtonEnabled(True)`; and
    2. `Backspace`/`Delete`, because that button cannot be reached from the
       keyboard.

    The button is built by hand rather than with `setClearButtonEnabled`, which
    does not work on a read-only box: Qt disables the clear action it installs
    (`clearAction->setEnabled(!isReadOnly())`) and disables an existing one when
    `setReadOnly(True)` is called later, so the button renders greyed and dead.
    Its action is also hardwired to `QLineEdit.clear`, which would blank the text
    while leaving `_value` — and therefore what `exec` harvests — untouched.
    `addAction(..., TrailingPosition)` is public API, is unaffected by
    read-only, and lets the row clear its *binding* rather than its text.
    """

    def __init__(self, value, parent=None, placeholder=""):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setPlaceholderText(placeholder)
        self._held = Qt.NoModifier
        self.clear_action = self.addAction(
            self.style().standardIcon(QStyle.SP_LineEditClearButton),
            QLineEdit.TrailingPosition,
        )
        self.clear_action.setToolTip(
            "Unbind, so that clicking alone edits nothing (Backspace)"
        )
        self.clear_action.triggered.connect(self.unbind)
        self.setModifierString(value)

    def modifierString(self) -> str:
        """The canonical stored form of the current binding."""
        return self._value

    def setModifierString(self, value):
        """Set the binding, dropping anything this platform cannot reach."""
        self._value = canonical(value)
        self.setText(display_label(self._value))
        # Nothing to clear when the row is already unbound, which mirrors the
        # key-sequence rows: Qt fades their clear button in with the text.
        self.clear_action.setVisible(bool(self._value))

    def unbind(self):
        """Choose the documented "off" state: no modifier, so no edit click.

        The accumulation is dropped along with the binding, so that letting go of
        a modifier held while unbinding cannot commit it straight back.
        """
        self._held = Qt.NoModifier
        self.setModifierString("")

    def keyPressEvent(self, event):
        """Accumulate. A non-modifier key is not a binding here, so it passes."""
        if event.key() in UNBIND_KEYS:
            self.unbind()
            event.accept()
            return

        flag = MODIFIER_KEYS.get(event.key())
        if flag is None:
            event.ignore()
            return

        # `usable_modifiers()` is what makes Meta unavailable on macOS rather
        # than merely discouraged: the flag never enters the accumulation, so
        # holding physical Control there leaves the existing binding alone.
        held = (flag | event.modifiers()) & usable_modifiers()
        if not held:
            event.ignore()
            return

        self._held |= held
        self.setText(display_label(modifiers_to_string(self._held)))
        event.accept()

    def keyReleaseEvent(self, event):
        """Commit what was accumulated, once the user starts letting go."""
        if event.key() not in MODIFIER_KEYS or not self._held:
            event.ignore()
            return

        self.setModifierString(modifiers_to_string(self._held))
        self._held = Qt.NoModifier
        event.accept()


class ShortcutsDialog(QDialog):

    def __init__(self, mainwindow : QWidget, series : Series):
        """Create a shortcuts dialog.
        
            Params:
                series (Series): the current sereis being used
        """
        super().__init__(mainwindow)
        self.mainwindow = mainwindow
        self.series = series
        # before the rows read the bindings they show
        chosen = ChosenOptions(series)

        grid = QGridLayout()
        self.act_widgets = {}
        self.modifier_widgets = {}

        for row, item in enumerate(shownShortcuts()):
            if item is None:  # spacer
                grid.addWidget(QLabel(self, text=" "), row, 0)
            elif type(item) is str:  # header
                l = QLabel(self, text=item)
                f = l.font()
                f.setBold(True)
                l.setFont(f)
                grid.addWidget(l, row, 0)
            else:  # shortcut item
                sc, desc = tuple(item)
                if sc in MODIFIER_ROWS:
                    w = ModifierEdit(
                        self.effectiveBinding(sc), self, MODIFIER_ROWS[sc]
                    )
                    self.modifier_widgets[sc] = w
                elif sc.endswith("_act") and getattr(self.mainwindow, sc):
                    w = QKeySequenceEdit(self.series.getOption(sc), self)
                    w.setClearButtonEnabled(True)
                    self.act_widgets[sc] = w
                else:
                    w = QLabel(self, text=sc)
                grid.addWidget(w, row, 0)
                grid.addWidget(QLabel(self, text=desc), row, 1)
        
        QBtn = QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        buttonbox = QDialogButtonBox(QBtn)
        buttonbox.accepted.connect(self.accept)
        buttonbox.rejected.connect(self.reject)

        reset_defaults_button = QPushButton("Reset Defaults")
        reset_defaults_button.clicked.connect(self.resetDefaults)
        buttonbox.addButton(reset_defaults_button, QDialogButtonBox.ResetRole)

        qsa = QScrollArea(self)
        w = QWidget(self)
        w.setLayout(grid)
        qsa.setWidget(w)

        vlayout = QVBoxLayout()
        vlayout.setSpacing(10)
        vlayout.addWidget(qsa)
        vlayout.addWidget(buttonbox)

        self.setLayout(vlayout)
        self.chosen = chosen.shown(self.bindings())

    def effectiveBinding(self, name) -> str:
        """The modifier binding the user is actually getting, canonical form.

        Deliberately not the raw stored value. `resolve` is what `focus_edit_p`
        tests the click against, and it treats a binding that cannot fire on
        *this* platform as unreachable-so-fall-back rather than as off; only a
        deliberately empty binding means off. Seeding the row from the raw value
        instead breaks that distinction twice over, because `canonical` drops an
        unreachable flag rather than falling back:

        1. the row displays empty while the edit click is still working, so the
           dialog misreports the live state; and
        2. `exec` harvests every row whether or not the user touched it, so
           pressing OK on that untouched empty row persists `""` — which
           `resolve` then correctly reads as a deliberate, permanent unbinding.
           A stored `"meta"`, which on macOS is merely unreachable, becomes a
           silently dead edit click.

        Seeding from `resolve` fixes both: the row shows the fallback the user
        is really getting, and an untouched OK writes that same binding back.
        """
        return modifiers_to_string(
            resolve(
                self.series.getOption(name),
                self.series.getOption(name, get_default=True),
            )
        )

    def resetDefaults(self):
        """Reset every field to the SHIPPED default binding.

        get_default=True is the whole button: without it the rows were set
        from the stored values they already showed, so "Reset Defaults" only
        reverted unsaved edits and the factory bindings were unreachable
        from this dialog (found 2026-08-28). The modifier rows keep their
        resolved-stored semantics deliberately: their stored value can be
        merely unreachable on this platform rather than wrong, and the
        constructor's comment explains why the row shows the fallback.
        """
        for act, w in self.act_widgets.items():
            w.setKeySequence(self.series.getOption(act, get_default=True))
            # an explicit reset is stored even where nothing looks changed
            self.chosen.opening.pop(act, None)
        for name, w in self.modifier_widgets.items():
            # `effectiveBinding`, not the raw option, for the same reason the
            # constructor uses it: this button is a second way to land an
            # unreachable stored value in the row, and the row is harvested on OK.
            w.setModifierString(self.effectiveBinding(name))
    
    def accept(self):
        """Called when user accepts the dialog."""
        # gather the modifiable actions
        modifiable_actions = []
        for act_name in self.act_widgets:
            modifiable_actions.append(getattr(self.mainwindow, act_name))
        
        # gather the static key sequences
        keyseqs = []
        for act in self.mainwindow.actions():
            if act.shortcut().toString() and act not in modifiable_actions:
                keyseqs.append(act.shortcut())
        
        # compare with the user-entered key sequences
        for input in self.act_widgets.values():
            ks = input.keySequence()
            if not ks.toString():
                continue
            if ks in keyseqs:
                notify(f"The keyboard shortcut '{ks.toString()}' is used more than once.")
                return
            keyseqs.append(ks)

        return super().accept()
    
    def exec(self):
        """Run the dialog."""
        confirmed = super().exec()

        if confirmed:
            return self.bindings(), True
        else:
            return None, False

    def bindings(self):
        """Every row's binding, as {option: value}."""
        shortcuts_dict = {}
        for act_name, keyseq in self.act_widgets.items():
            shortcuts_dict[act_name] = keyseq.keySequence().toString()
        # Modifier rows ride the same dict, and `resetShortcuts` stores them
        # without trying to hang them off a QAction. They are deliberately
        # not checked for collisions above: a held modifier is not a key
        # sequence and cannot duplicate one.
        for name, w in self.modifier_widgets.items():
            shortcuts_dict[name] = w.modifierString()
        return shortcuts_dict


def shownShortcuts() -> list:
    """The `help_shortcuts` rows the dialog shows: ROI mode is held, so its
    rows show only with PYRECON_ROI_MODE=1 (constants/roi_mode.py)."""
    return [
        item for item in help_shortcuts
        if roi_mode_enabled()
        or not (isinstance(item, tuple) and item[0] in ROI_ACTION_KEYS)
    ]


def getStaticShortcuts(w : QWidget) -> list[QKeySequence]:
    """Get static shortcuts of the mainwindow."""
    keyseqs : list[QKeySequence] = []
    # get all of the static actions
    for aname in dir(w):
        if (
            aname.endswith("_act") and 
            aname not in Series.qsettings_defaults and
            type(getattr(w, aname)) is QAction
        ):
            qact : QAction = getattr(w, aname)
            keyseqs.append(qact.shortcut())
    # get all of the static shortcuts
    for sc in w.non_action_shortcuts:
        keyseqs.append(sc.key())
    
    return keyseqs
            

help_shortcuts = [
    "General",
    ("Delete/Backspace", "Delete selected traces"),
    ("", "Remove last point when polyline tracing or using scissors."),
    ("", "Delete selected entry in lists"),
    ("? (Shift+/)", "Display keyboard shortcuts"),
    ("alloptions_act", "View all options"),
    ("Page Up", "Display the next (higher) section"),
    ("Page Down", "Display the preceding (lower) section"),
    ("flicker_act", "Switch between current and last viewed section"),
    None,
    "View",
    ("focus_act", "Focus mode"),
    ("focus_edit_modifier", "Hold and click in focus mode to split or incorporate a trace"),
    ("hideall_act", "Toggle hide all (hide the trace layer)"),
    ("showall_act", "Toggle show all (show hidden traces too)"),
    ("hideimage_act", "Hide image"),
    ("vesiclemap_act", "Show or hide the vesicle map"),
    ("roibox_act", "Toggle ROI mode (show only the traces inside a box)"),
    ("decbr_act", "Decrease brightness"),
    ("incbr_act", "Increase brightness"),
    ("deccon_act", "Decrease contrast"),
    ("inccon_act", "Increase contrast"),
    ("blend_act", "Section blend"),
    ("homeview_act", "Set view to image"),
    None,
    "Field Interactions",
    # The selection trio follows focus (MainWindow.selectAll and friends): over
    # a data list each acts on that list's rows, over the field on the section's
    # traces. Described by both surfaces so the dialog does not promise only the
    # field half.
    #
    # "data list" and not "list": the routing is TableManager.hasFocus, which
    # owns the object, trace, z-trace, section and flag lists. The History list
    # is a sixth QDockWidget the manager has never held, so it falls through to
    # the field like any other unrecognized focus. Saying "a focused list" here
    # would promise that one too.
    ("selectall_act", "Select all traces on section, or all rows in a focused data list"),
    ("deselect_act", "Deselect all traces on section, or all rows in a focused data list"),
    ("invertselection_act", "Invert which traces are selected on section, or which rows in a focused data list"),
    ("edittrace_act", "Edit attributes of selected trace(s)"),
    ("smoothtraces_act", "Smooth selection (traces, or objects over the object list)"),
    ("mergetraces_act", "Merge selected traces"),
    ("mergeobjects_act", "Merge attributes of selected traces"),
    ("hidetraces_act", "Hide selected traces"),
    ("unhideall_act", "Unhide all hidden traces on current section"),
    ("pastetopalette_act", "Set palette button's name, color and radius from first copied (else selected) trace"),
    ("pastetopalettewithshape_act", "Set current palette button's attributes and shape from first copied (else selected) trace"),
    ("sethosts_act", "Set host(s) for selected trace(s)"),
    None,
    "Edit",
    ("undo_act", "Undo"),
    ("redo_act", "Redo"),
    ("copy_act", "Copy selected traces, or selected cells in a focused data list"),
    ("copytosections_act", "Copy selected traces onto other sections"),
    ("deletefromsections_act", "Delete selected trace name(s) from chosen sections"),
    ("addobjto3D_act", "Add selected object(s) to the 3D scene"),
    ("cut_act", "Cut selected traces to clipboard"),
    ("paste_act", "Paste clipboard traces into section"),
    ("pasteattributes_act", "Apply first copied trace's name, color, tags and fill to selected trace(s)"),
    None,
    "Navigate",
    ("findobjectfirst_act", "Find first instance of a trace in the series"),
    ("findcontour_act", "Find a trace on the current section"),
    ("goto_act", "Go to a specific section number"),
    ("searchmenus_act", "Search the menus for a command"),
    None,
    "File",
    ("open_act", "Open a series file"),
    ("save_act", "Save"),
    ("manualbackup_act", "Backup now"),
    ("newfromimages_act", "New series"),
    ("restart_act", "Restart"),
    ("quit_act", "Quit"),
    None,
    "Lists",
    ("togglelists_act", "Show or hide the lists"),
    ("objectlist_act", "Open Object List"),
    ("togglecuration_act", "Toggle curation columns in object list"),
    ("tracelist_act", "Open Trace List"),
    ("ztracelist_act", "Open Z-trace List"),
    ("sectionlist_act", "Open Section List"),
    ("flaglist_act", "Open Flag List"),
    None,
    "Alignment",
    ("unlocksection_act", "Unlock current section"),
    ("changetform_act", "Modify transform on current section"),
    ("aligncorrelation_act", "Align by correlation"),
    ("changealignment_act", "Switch/modify alignments"),
    None,
    "Trace Palette",
    ("0-9, Shift+0-9", "Select a trace on the palette (Shift for presets 11 to 20)"),
    ("Ctrl+0-9, Ctrl+Shift+0-9", "Edit attributes of a single trace on the palette (Shift for presets 11 to 20)"),
    ("modifytracepalette_act", "Switch/modify palettes"),
    ("incpaletteup_act", "Increment palette buttons up (numbers in braces in preset names, such as {01} to {02})"),
    ("incpalettedown_act", "Increment palette buttons down (numbers in braces in preset names, such as {02} to {01})"),
    None,
    "Movements",
    ("Left/Right/Up/Down", "Translate selected traces, or the image when no trace is selected"),
    ("Ctrl+Left/Right/Up/Down", "Translate selected traces, or the image, by a small step"),
    ("Shift+Left/Right/Up/Down", "Translate selected traces, or the image, by a large step"),
    ("Ctrl+Shift+Left/Right", "Rotate the section (image and traces) around the cursor"),
    ("F1, Shift+F1, F2, Shift+F2", "Scale image in X and Y"),
    ("F3, Shift+F3, F4, Shift+F4", "Shear image in X and Y"),
    None,
    "Tool Palette",
    ("usepointer_act", "Use pointer tool"),
    ("usepanzoom_act", "Use pan/zoom tool"),
    ("useknife_act", "Use knife tool"),
    ("usescissors_act", "Use scissors tool"),
    ("usectrace_act", "Use closed trace tool"),
    ("useotrace_act", "Use open trace tool"),
    ("usestamp_act", "Use stamp tool"),
    ("usegrid_act", "Use grid tool"),
    ("useflag_act", "Use flag tool"),
    ("usehost_act", "Use host tool"),
    ("useroi_act", "Use ROI mode tool (drag to draw the box, click to move it)"),
    None,
    "3D Scene:",
    ("? (Shift+/)", "Display shortcuts in 3D scene"),
]
