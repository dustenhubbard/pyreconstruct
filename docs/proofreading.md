# Proofreading with focus mode

An autosegmentation traces a series by computer, and its traces have errors.
Proofreading is the work of checking one object, section by section, and
correcting its traces. **Focus mode** is the PyReconstruct view for that work. It
shows one object against everything else and turns a click into an edit.

The pictures on this page show a made-up series. `d01` is a dendrite, and the
objects with `seg_` names are what the autosegmentation left unnamed.

## The two kinds of error

- **Split error.** One structure is split into two or more objects. For example,
  a spine is cut off its dendrite and has a different name.
- **Merge error.** Two or more structures are joined in one object. For example,
  one trace covers a spine head and the axon next to it.

One object can have both kinds of error, and the errors change from section to
section.

## Before you start

1. Keep an unedited copy of the series file. You can open it later to see what
   the autosegmentation looked like before your corrections.
2. Open the Object list with **Lists ▸ Object list** (`Cmd+Shift+O`, or
   `Ctrl+Shift+O` on Windows/Linux).
3. Give the object its name. Right-click it in the Object list, choose **Edit
   attributes of traces...**, type the name and click **OK**. Every trace of the
   object, on every section, takes the name.
4. Look at the object in 3D. Right-click it and choose **3D ▸ Add to scene**.
   Errors are often easier to see there: a flat face, two spines joined into one,
   a spine with no head. Double-click a spot on the object, and the field goes to
   that place on its section.

Autosegmented traces are often jagged. **Operations ▸ Smooth object traces** in
the same right-click menu smooths the traces of the object. It leaves a trace
with fewer than three points, or a trace too small to smooth, as it is, and
lists the traces it left.

## Turn focus mode on

1. Go to the first section of the object. Double-click the object in the Object
   list.
2. Press `P` for the **Pointer** tool and click one trace of the object.
3. Press `X`.

![A section in its usual colors: a dendrite outlined in orange, a spine beside it outlined in magenta, and parts of an axon and an astroglial process in other colors.](assets/images/proofreading/01-before-focus.png){ width="520" }

![The same section in focus mode: the dendrite d01 is yellow, the spine and the other objects are green, and a label at the top reads Focus: d01. Press X to exit.](assets/images/proofreading/02-focus-on-split-error.png){ width="520" }

While focus mode is on:

- The traces of the focused object are yellow. Every other trace is green. These
  are display colors only. The colors saved with the traces do not change.
- A label at the top of the field names the focused object and the key that
  leaves focus mode.
- All traces of the focused object on the section are selected. When you go to
  another section, its traces of the object are selected there too.
- A plain click does not select or deselect a trace. A drag with the Pointer
  tool works as it does outside focus mode. A drag that starts on a selected
  trace moves the selected traces. A drag that starts anywhere else selects
  traces.
- Z-traces and flags are not drawn.

Go through the object one section at a time with `Page Up` and `Page Down`, and
correct each error where you find it.

Press `X` again to leave focus mode. **Toggle focus mode** is also in the
**View** submenu of the field's right-click menu.

## Correct a split error

In focus mode a split error is a green trace that belongs to the yellow object.
In the picture above, the green spine belongs to the dendrite `d01`.

1. Hold `Cmd` (`Ctrl` on Windows/Linux) and click the green trace. It takes the
   name, color, tags and fill of the focused object, and it turns yellow.
2. Press `Shift+M` to merge. All traces of the focused object on the section are
   already selected, so the merge joins them into one trace.

![The dendrite and the spine are now one yellow trace named d01.](assets/images/proofreading/03-split-error-fixed.png){ width="520" }

**Merge traces** joins closed traces that touch or overlap. Traces with a gap
between them stay separate traces of the same object.

## Correct a merge error

In focus mode a merge error is a part of the yellow object that belongs to
something else. In this picture the `d01` trace also covers the axon bouton
beside the spine head.

![One yellow d01 trace covers the dendrite, its spine, and a round axon bouton with vesicles that touches the spine head.](assets/images/proofreading/04-merge-error.png){ width="520" }

1. Press `K` for the **Knife** tool.
2. Drag the knife across the yellow trace, along the true border. The trace is
   cut in two. Focus mode stays on.
3. Press `P` for the **Pointer** tool.
4. Hold `Cmd` (`Ctrl` on Windows/Linux) and click the piece that does not
   belong. It moves to a new object, named for the focused object with `_split`
   at the end, and it turns green.

![The bouton is now a separate green trace named d01_split. The dendrite and the spine stay yellow.](assets/images/proofreading/05-merge-error-fixed.png){ width="520" }

Every piece you take out of `d01` goes to the one object `d01_split`, on every
section. When you know what a piece belongs to, give it that name. To move a
piece into an object that already exists, turn focus mode on for that object and
`Cmd`-click the piece.

## The click works both ways

What a `Cmd`-click (`Ctrl`-click on Windows/Linux) does in focus mode depends
on the trace:

| You click | Result |
| --- | --- |
| A green trace that is not selected | The trace joins the focused object. |
| A yellow trace | The trace moves to `<object>_split`. |
| A green trace that is already selected, for example by a drag | The trace is deselected and keeps its name. The traces that stay selected take the attributes of the focused object. |

Each change is undone with `Cmd+Z` (`Ctrl+Z` on Windows/Linux). An undo is also
the way to get an autosegmentation name back after a wrong click.

For traces that are already selected, use **Paste attributes**
([Change many traces at once](#change-many-traces-at-once)).

A trace of a locked object does not change. PyReconstruct says the object is
locked. Unlock it in the Object list first.

## Change many traces at once

Small structures, such as the vesicles of one bouton, are quicker with a
selection than with one click each.

1. Press `Cmd+D` (`Ctrl+D` on Windows/Linux) to deselect all traces.
2. With the Pointer tool, drag around the traces. Right-click the Pointer button
   to choose a lasso or a rectangle, and whether a trace must be fully inside.
3. Press `Cmd+Shift+V` (`Ctrl+Shift+V` on Windows/Linux), **Paste attributes**.
   The selected traces join the focused object.

The same selection works for other edits: `Shift+M` merges the selected traces
of one object, and `Delete` removes them.

Focus mode copies the focused object when it turns on. A `Cmd`-click on a
green trace that is not selected selects it. Then, like **Paste attributes**,
it pastes the attributes of that copy onto every selected trace. Do not copy
other traces (`Cmd+C`) while focus mode is on. After such a copy, the same
click gives the copied name to the clicked trace and to every other selected
trace. If that happens, undo it, leave focus mode, select a trace of your
object and press `X` again.

## Shortcuts

| Shortcut | Action |
| --- | --- |
| `X` | Focus mode on or off |
| `Cmd`-click (`Ctrl`-click on Windows/Linux) | In focus mode, add a trace to the focused object or move one out of it |
| `Shift+M` | Merge selected traces |
| `K` | Knife tool |
| `P` | Pointer tool |
| `Cmd+D` (`Ctrl+D` on Windows/Linux) | Deselect all traces |
| `Cmd+Shift+V` (`Ctrl+Shift+V` on Windows/Linux) | Paste attributes |
| `Cmd+Z` (`Ctrl+Z` on Windows/Linux) | Undo |
| `Page Up` / `Page Down` | Next / previous section |

These are the defaults. **Help ▸ Shortcuts list** changes all of them except
`Page Up` and `Page Down`, and it also changes the key you hold for the focus
mode click. Before version 1.21.0 that click was `Shift`-click.

The [User Guide](USER_GUIDE.md) describes each tool and list in full.
