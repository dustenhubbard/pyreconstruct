# Proofreading with focus mode

An autosegmented series more than likely contains errors. To proofread is to
examine an object, section by section, and correct its errors. Use **focus
mode** for this task. Focus mode highlights the object that you examine. A
`Cmd+click` adds a trace to that object or removes a trace from it.

An object is all the traces that have the same name. Thus, when you add a trace
to an object, you give the trace the name of that object.

This page shows the macOS shortcuts. On Windows and Linux, `Ctrl` replaces
`Cmd`.

In the clips, `d02` is a dendrite and `ax02ves` is the vesicles of one bouton.
The autosegmentation gave the names that start with `auto_boundaries_` or
`auto_vesicles_`.

## Before you start

**Make a copy of the series**

Make a copy of the `.jser` file before you open the series. Do not change the
copy. You can open it subsequently to see the autosegmentation before your
corrections.

**Give the object a name**

1. Press `P` to select the Pointer tool.
2. Press `Cmd+D` to clear the selection.
3. Click one trace of the object that you will proofread. The name of the
   object shows below **Selected Traces**, at the top left of the field.
4. Right-click the trace and select **Object ▸ Edit attributes of traces…**.
5. Type a name that you can easily identify.
6. Click **OK**. This changes the name of all traces of the object, on all
   sections.

**Look at the object in 3D**

1. Open the [Object list](USER_GUIDE.md#object-list) (**Lists ▸ Object list**,
   `Cmd+Shift+O`).
2. Find the new name and right-click it.
3. Select **3D ▸ Add to scene**.
4. Look for errors. Examples are a flat face, two spines that are incorrectly
   connected, or a spine that has no head. These errors are frequently easier
   to see in 3D.
5. To go to an error, double-click it in the 3D scene. The field then shows
   that position on its section.

**Smooth the traces**

Autosegmented traces frequently have rough edges. To smooth them, right-click
the object in the Object list and select **Operations ▸ Smooth object traces**.
PyReconstruct smooths the traces of the object on all sections. If it cannot
smooth some traces, it shows a list of them.

Change the name and smooth the traces before you start focus mode. Focus mode
uses the name that the object has when you start it.

## Turn on focus mode

1. Double-click the object in the Object list. PyReconstruct goes to the first
   section of the object and selects its traces there.
2. Press `X`. The object becomes yellow and all other traces become green.
   Focus mode only shows these colors. It does not change the colors that you
   save with the traces.

<figure class="clip" markdown>

![Clip: with the Object list open beside the field, the pointer double-clicks d02 and the field goes to the dendrite's first section; the X key is pressed, the dendrite turns yellow, every other trace turns green, and a label at the top reads Focus: d02. Press X to exit.](assets/images/proofreading/01-turn-on-focus-mode-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/proofreading/01-turn-on-focus-mode.mp4){ .clip-src }

<figcaption markdown>**Double-click the object in the Object list, then press `X`.** The label at the top of the field shows the object that is in focus.</figcaption>
</figure>

You can also start on the section that you see:

1. Make sure that focus mode is off.
2. Press `P`, then press `Cmd+D`.
3. Click one trace of the object.
4. Press `X`.

## Go through the object

Press `Page Up` to go to the next section. Press `Page Down` to go to the
previous section. On a MacBook, press `Fn+↑` and `Fn+↓`.

PyReconstruct selects the traces of the object on each section. It does not
select hidden traces. If **Toggle show all** (`A`) is on, PyReconstruct shows
the hidden traces and also selects them on each section that you go to.

On each section, look for these errors and correct them:

- Green pieces that are part of the object ([split errors](#fix-a-split-error))
- Yellow parts that are not part of the object
  ([merge errors](#fix-a-merge-error)).

Sometimes it is not clear which structure a piece is part of. Use one of these
methods:

- Press `H` to hide the traces, and look at the image. Press `H` again to show
  the traces.
- Look at one or two sections before and after this section to see where the
  piece goes.

Save frequently (`Cmd+S`). PyReconstruct does not save automatically at an
interval.

**CAUTION: Do not copy (`Cmd+C`) while focus mode is on. If you copy, a
`Cmd+click` on a green trace and Paste attributes give traces the name of the
copied trace.**

While focus mode is on, a click without a modifier key does not select or
deselect a trace. PyReconstruct does not show z-traces and flags. To select
other traces, press `Cmd+D` and drag around them
([Change many traces at once](#change-many-traces-at-once)).

The **Start** and **End** columns in the Object list show the first and last
sections of the object. After you examine all the sections, press `X` again to
stop focus mode.

## Fix a split error

A split error occurs when the autosegmentation divides one structure into two or
more objects. In the clip below, it cut the dendrite along a straight line. It
gave one side a different name.

1. [Zoom in](USER_GUIDE.md#panning-and-zooming-in-any-tool) on the green trace.
2. Put the pointer on the trace.
3. Look at **Closest trace** in the status bar, at the bottom of the window. It
   shows the trace that a click will change. This can be a different trace that
   has an outline near the pointer. This can occur although the pointer is in
   the green trace.
4. Make sure that **Closest trace** does not show the name of your object. Also
   make sure that it does not show a structure in the piece, for example a
   vesicle in a bouton.
5. `Cmd+click` the trace. The trace becomes yellow. It gets the name, the
   color, the tags and the fill of the focused object. The piece is then part
   of the object, and this corrects the error on this section.
6. To make one outline from the two traces, press `Shift+M`. This merges only
   closed traces that touch or overlap.

**NOTE:** There is frequently a very small gap between the pieces that the
autosegmentation cut. If there is a gap, `Shift+M` does not merge the traces
and does not show a message. They stay two traces of the same object.

<figure class="clip" markdown>

![Clip: in focus mode on d02, a green piece of the dendrite sits on the other side of a straight cut; the pointer Cmd-clicks it and it turns yellow, then Shift+M is pressed and the cut line goes away, leaving one yellow trace.](assets/images/proofreading/02-fix-split-error-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/proofreading/02-fix-split-error.mp4){ .clip-src }

<figcaption markdown>**`Cmd+click` the green trace, then press `Shift+M`.**</figcaption>
</figure>

A `Cmd+click` changes only the section that you see. Thus, do these steps on
each section that shows the piece.

## Fix a merge error

A merge error occurs when one object contains two or more structures. In the
clip below, the `d02` trace also contains a thin process. This process only
touches the dendrite.

**CAUTION: By default, the Knife discards a piece that is smaller than 1% of
the initial trace.** To keep small pieces, right-click the Knife button in the
tool palette. Set **% original trace** to 0 and click **OK**.

1. Zoom in on the area where the two structures touch.
2. Press `K` to select the [Knife](USER_GUIDE.md#knife-k) tool.

    **CAUTION: Keep the line away from the other traces of the object. The
    Knife cuts each selected trace that the line crosses.** At the start, all
    the shown traces of the object are selected. If **Toggle show all** is on,
    the hidden traces are also selected.

3. Put the pointer outside the yellow trace.
4. Drag a line along the border between the two structures. Stop the line
   outside the trace, on the opposite side.
5. Press `P` to select the Pointer tool.

    **CAUTION: Make sure that the cut is correct before you `Cmd+click`. If
    there is no cut, the click moves all of the trace to `d02_split`.**

6. Look at **Selected Traces**, at the top left of the field. `d02` shows that
   one trace is selected. `d02 * 2` shows that two traces are selected.
7. Make sure that the number increased by one. This shows that the cut made two
   pieces from one trace.
8. If the number did not increase, do not `Cmd+click`. Examine the outline of
   the trace:
    - If a piece disappeared, do not cut again. Go to
      [A small piece disappears after a cut](#a-small-piece-disappears-after-a-cut).
    - If the outline did not change, do steps 2 to 7 again.
9. `Cmd+click` the piece that is not part of the object. The piece becomes
   green and moves to a new object. The new object has the name of the focused
   object, with `_split` at the end.

<figure class="clip" markdown>

![Clip: in focus mode on d02, one yellow trace covers the dendrite and a thin process beside it; the K key is pressed and the Knife is dragged across the place where they join, the P key is pressed, and the pointer Cmd-clicks the thin process, which turns green with the name d02_split.](assets/images/proofreading/03-fix-merge-error-poster.png){ data-width="1280" data-height="720" }

[▶ 10 s · loops](assets/videos/proofreading/03-fix-merge-error.mp4){ .clip-src }

<figcaption markdown>**Press `K` and drag across the trace, press `P`, then `Cmd+click` the piece that is not part of the object.** After the cut, the number at the top left changes from `d02 * 2` to `d02 * 3`. After the click, the piece is a different object, `d02_split`.</figcaption>
</figure>

**Remove a full trace**

If no part of a trace is part of the object, do not cut the trace. `Cmd+click`
it.

**Change the name of the removed pieces**

All the pieces that you remove from `d02` have the same name, `d02_split`. This
applies to all sections. If all the pieces are one structure, change the name:

1. Right-click `d02_split` in the Object list.
2. Select **Edit attributes of traces…**.
3. Type the new name and click **OK**.

**Move a piece to a different object**

Use this procedure if the piece is part of an object that is in the series.

1. Press `X` to stop focus mode.
2. Click a trace of the other object.
3. Press `X` to start focus mode again.
4. `Cmd+click` the piece.

Focus mode is then on for the other object. To go back to `d02`, do steps 1 to
3 again with a trace of `d02`.

## Change many traces at once

An object can have many small traces, for example the vesicles in one bouton.
It is quicker to select these traces together than to click each one.

1. Press `Cmd+D` to deselect all traces. The traces of the object are selected
   at the start. If they stay selected, a drag that starts on the object moves
   the object.
2. Use the Pointer tool to drag a loop near the traces and around them. The
   default loop selects each trace that is fully in the loop, from all objects.
3. Press `Cmd+Shift+V` (**Paste attributes**). The selected traces become
   yellow and become part of the focused object. It is not necessary to copy
   first. Focus mode copied the focused object when you started it.

<figure class="clip" markdown>

![Clip: in focus mode on ax02ves, the vesicles of one bouton, some vesicles at the top of the bouton are still green; Cmd+D is pressed, the pointer drags a loop around the green vesicles, Cmd+Shift+V is pressed, and they turn yellow.](assets/images/proofreading/04-change-many-traces-poster.png){ data-width="1280" data-height="720" }

[▶ 10 s · loops](assets/videos/proofreading/04-change-many-traces.mp4){ .clip-src }

<figcaption markdown>**Press `Cmd+D`, drag a loop around the traces, then press `Cmd+Shift+V`.**</figcaption>
</figure>

Do not `Cmd+click` a green trace that you selected with a drag. The click
deselects that trace and does not change its name. Use **Paste attributes**.

To change how a drag selects traces, right-click the Pointer button in the tool
palette. You can drag a rectangle as an alternative to a loop. You can also
select each trace that the loop touches.

**Delete many traces**

**CAUTION: Do not skip step 1. `Delete` removes all selected traces, and the
traces of the object can be selected.**

1. Press `Cmd+D`.
2. Drag a loop around the traces.
3. Press `Delete`.

## Remove the traces outside a bouton

Autosegmentation can find vesicles outside the bouton. You can draw around the
bouton and remove the vesicles outside it. The vesicles must be in one or more
object groups.

1. If focus mode is on, press `X` to stop it.
2. Zoom until the bouton and the vesicles to remove show in the field.
3. Press `P` to select the Pointer tool.
4. Hold `Shift` and drag a loop around the bouton.
5. If the **Select Outside** window opens, choose the groups that contain the
   vesicles.
6. If the window is open, click **OK**.
7. If there is a second bouton, hold `Shift` and drag a loop around it.
8. Check that PyReconstruct selected only incorrect vesicles.
9. Click each correct vesicle in the selection to deselect it.

    **CAUTION: `Delete` removes all selected traces, also those that you moved
    out of the field.**

10. Press `Delete`.

To get the vesicles back, press `Cmd+Z`.

The loop is green. PyReconstruct selects a vesicle if its center is outside all
your loops and at least one of its points shows in the field. At least one point
must be 2 pixels or more from the edge. You can pan or zoom between two loops.
Each new loop selects again from the vesicles that show at that time.

If a loop is not correct, press `Cmd+D`. Then draw around each bouton again. If
you change the selection, the next loop also starts again.

## If something goes wrong

Press `Cmd+Z` to undo a `Cmd+click`, a cut, a merge or a paste. PyReconstruct
undoes your changes on the section that you see, and starts with the newest
change. Press `Cmd+Z` one time, and look at the result before you press it
again.

### `Cmd+Z` takes back more than your fixes

After `Cmd+Z` undoes all your corrections on a section, it can undo more. It
can undo the smooth operation or the name change, on that section or on all
sections.

- If PyReconstruct tells you to select **All sections** or **Only this
  section**, click **Cancel**.
- If PyReconstruct did not show this message and you undid too much, press
  `Cmd+Y`.

### `X` doesn't turn focus mode on

If `X` has no effect, or if PyReconstruct tells you to select a trace, no trace
is selected:

1. Press `P`.
2. Click one trace of the object. If the click selects a z-trace point, set
   **View ▸ Show z-traces** to off and click the trace again.
3. Press `X`.

If PyReconstruct tells you that no traces of the object are shown:

1. If **Toggle hide all** is on, press `H` to set it to off.
2. Press `Cmd+D` to clear the selection.
3. Click a shown trace of the object. If it is necessary, press `A` first to
   show the hidden traces.
4. Press `X`.

### `Shift+M` does nothing, or the Knife asks for a selection

No trace is selected. This occurs after an undo and after `Cmd+D`.

1. Press `X` to stop focus mode.
2. Press `P`.
3. Click one trace of the object.
4. Press `X`.

If the traces are selected, but `Shift+M` does not merge them and shows no
message, there is a gap between them. They stay one object
([Fix a split error](#fix-a-split-error)).

### The Knife says the outline crosses over itself

The Knife did not cut a trace. One of the selected traces caused this message.
This can be a trace that the line does not cross. A very small trace can also
cause the message when the view is wide.

1. Zoom in and cut again.
2. If the message shows again, a trace possibly crosses itself. Select **Series
   ▸ Clean up ▸ Repair self-crossing traces…**. If PyReconstruct finds small
   crossings that it can repair, it shows a message. If you confirm, it repairs
   them on all sections. It then shows a list of the traces that it could not
   repair.
3. Repair the traces on the list with the
   [Scissors](USER_GUIDE.md#scissors-shiftk) tool.

### A small piece disappears after a cut

The Knife discards small pieces. The default is to discard a piece that is
smaller than 1% of the area of the initial trace.

1. Undo the cut. If you made more cuts after the piece disappeared, undo them
   also.
2. Right-click the Knife button in the tool palette.
3. Set **% original trace** to 0 and click **OK**.
4. Select the traces of the object again. To do this, press `X`, press `P`,
   click one trace and press `X` again.
5. Press `K` and cut again.

### A trace gets the wrong name

This occurs if you copied other traces (`Cmd+C`) while focus mode was on. A
`Cmd+click` on a green trace and **Paste attributes** then give the copied
name.

1. Undo the change.
2. Press `X` to stop focus mode.
3. Press `P`.
4. Click one trace of your object.
5. Press `X`.

### Nothing is yellow after a rename

This occurs if you change the name of the focused object while focus mode is
on. Focus mode keeps the previous name. Thus, no trace is yellow, and the next
`Cmd+click` gives the previous name again.

1. Press `X` to stop focus mode.
2. [Start focus mode again](#turn-on-focus-mode).

To prevent this problem, press `X` before you change the name.

## Shortcuts

| Shortcut | Action |
| --- | --- |
| `Cmd+Shift+O` | Object list |
| `X` | Focus mode on or off |
| `Cmd+click` | In focus mode, add a trace to the focused object or move one out of it |
| `Shift+M` | Merge selected traces |
| `K` | Knife tool |
| `P` | Pointer tool |
| `H` | Hide or show all traces |
| `Cmd+D` | Deselect all traces |
| `Cmd+Shift+V` | Paste attributes |
| `Cmd+Z` / `Cmd+Y` | Undo / redo |
| `Cmd+S` | Save |
| `Page Up` / `Page Down` | Next / previous section |

These are the default shortcuts. You can change them in **Help ▸ Shortcuts
list**, but you cannot change `Page Up` and `Page Down`. You can also change
the key that you hold for the focus mode click. Before version 1.21.0, that
click was a `Shift+click`.
