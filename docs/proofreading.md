# Proofreading with focus mode

An autosegmented series comes with mistakes in it, and proofreading means going
through one object, section by section, and fixing them. Do it in **focus
mode**. It highlights the object you're working on, and a `Cmd+click` moves a
trace into that object or out of it.

An object is every trace with the same name, so moving a trace into an object
means giving it that name.

Shortcuts here are the macOS ones, so on Windows and Linux use `Ctrl` wherever
you see `Cmd`.

In the clips, `d02` is a dendrite and `ax02ves` is the vesicles of one bouton.
Anything named `auto_boundaries_` or `auto_vesicles_` still has the name the
autosegmentation gave it.

## Before you start

Make a copy of the `.jser` file before you open the series, and leave the copy
alone. You can open it later to see what the autosegmentation looked like
before your fixes.

Then pick the object you're going to proofread and give it a name you'll
recognize. Press `P` for the Pointer tool and `Cmd+D` to clear the selection,
then click one of its traces. Its name shows at the top left of the field,
under **Selected Traces**. Right-click the trace, choose **Object ▸ Edit
attributes of traces…**, type the name and click **OK**. That renames every
trace of the object, on every section.

Open the [Object list](USER_GUIDE.md#object-list) (**Lists ▸ Object list**,
`Cmd+Shift+O`) and find the new name. Right-click it and choose **3D ▸ Add to
scene** to look at the object in 3D before you go through the sections. A flat
face, two spines joined into one, or a spine with no head is often easier to
see there. Double-click the spot in the 3D scene and the field goes to that
place on its section.

Autosegmented traces are often jagged. To smooth them, right-click the object
again and choose **Operations ▸ Smooth object traces**. It smooths the object's
traces on every section and lists any it had to skip.

Name and smooth the object before you turn focus mode on. Focus mode goes by
the name the object had when you turned it on.

## Turn on focus mode

1. Double-click the object in the Object list. PyReconstruct goes to the
   object's first section and selects its traces there.
2. Press `X`. The object turns yellow and every other trace turns green. That's
   only how focus mode displays them, so the colors saved with your traces
   don't change.

<figure class="clip" markdown>

![Clip: with the Object list open beside the field, the pointer double-clicks d02 and the field goes to the dendrite's first section; the X key is pressed, the dendrite turns yellow, every other trace turns green, and a label at the top reads Focus: d02. Press X to exit.](assets/images/proofreading/01-turn-on-focus-mode-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/proofreading/01-turn-on-focus-mode.mp4){ .clip-src }

<figcaption markdown>**Double-click the object in the Object list, then press `X`.** The label at the top of the field shows which object is in focus.</figcaption>
</figure>

The other way in starts on the section you're on. With focus mode off, press
`P`, then `Cmd+D`, click one of the object's traces and press `X`.

## Go through the object

Press `Page Up` for the next section and `Page Down` for the one before, or
`Fn+↑` and `Fn+↓` on a MacBook. The object's traces are already selected on
each section, except hidden ones. While **Toggle show all** (`A`) is on, the
hidden traces are shown, and the sections you go to select them too.

On each section, look for green pieces that belong to the object
([split errors](#fix-a-split-error)) and parts of the yellow that don't
([merge errors](#fix-a-merge-error)), and fix what you find.

When you can't tell which structure a piece belongs to, press `H` to hide the
traces and look at the image (`H` again brings them back), or go a section or
two up and down and watch where the piece goes.

Save as you go (`Cmd+S`), because PyReconstruct doesn't save on a timer.

While focus mode is on, a plain click doesn't select or deselect a trace, and
z-traces and flags aren't drawn. To select other traces, press `Cmd+D` and drag
around them ([Change many traces at once](#change-many-traces-at-once)).

Don't copy anything (`Cmd+C`) while focus mode is on. After a copy, a
`Cmd+click` on a green trace and **Paste attributes** give traces the name of
what you copied, not your object's.

The Object list's **Start** and **End** columns show the object's first and
last sections. When you've been through them all, press `X` again to leave
focus mode.

## Fix a split error

A split error is one structure broken into two or more objects. In the clip
below, the autosegmentation cut the dendrite along a straight line and gave one
side a different name.

1. [Zoom in](USER_GUIDE.md#panning-and-zooming-in-any-tool) on the green trace
   and put the pointer on it.
2. Check **Closest trace** in the status bar at the bottom of the window. It
   shows the trace a click will change. A nearby outline can take the click
   even when the pointer is inside another trace, so make sure it isn't your
   object's name or the name of something inside the piece, like a vesicle
   inside a bouton.
3. `Cmd+click` the trace. It turns yellow and takes the name, color, tags and
   fill of the focused object. The piece now belongs to the object, so the
   error is fixed on this section.
4. To make one outline of the two, press `Shift+M`. It only joins closed traces
   that overlap or touch. Pieces the autosegmentation cut apart often have a
   hairline gap between them, and then they stay two traces of the same object,
   with no message.

<figure class="clip" markdown>

![Clip: in focus mode on d02, a green piece of the dendrite sits on the other side of a straight cut; the pointer Cmd-clicks it and it turns yellow, then Shift+M is pressed and the cut line goes away, leaving one yellow trace.](assets/images/proofreading/02-fix-split-error-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/proofreading/02-fix-split-error.mp4){ .clip-src }

<figcaption markdown>**`Cmd+click` the green trace, then press `Shift+M`.**</figcaption>
</figure>

The `Cmd+click` changes only the section you're on, so do this on each section
where the piece shows up.

## Fix a merge error

A merge error is two or more structures joined in one object. In the clip
below, the `d02` trace also covers a thin process that only touches the
dendrite.

1. Zoom in on the place where the two structures meet.
2. Press `K` for the [Knife](USER_GUIDE.md#knife-k) tool and drag a line along
   the border between them. Start the drag outside the yellow trace and end it
   outside the trace on the other side. The Knife cuts every selected trace the
   line crosses, and all of the object's traces that are shown start out
   selected (hidden ones too while **Toggle show all** is on), so keep the line
   off its other traces.
3. Press `P` to get the Pointer tool back.
4. Check the cut before you click anything. **Selected Traces**, at the top
   left of the field, shows `d02` for one trace and `d02 * 2` for two. When a
   cut makes two pieces of one trace, the count goes up by one. If it didn't go
   up, don't `Cmd+click`, because the click would move all of the trace out to
   `d02_split`. Press `K` and cut again, or see
   [A small piece disappears after a cut](#a-small-piece-disappears-after-a-cut).
5. `Cmd+click` the piece that doesn't belong. It turns green and goes to a new
   object, named for the focused object with `_split` at the end.

<figure class="clip" markdown>

![Clip: in focus mode on d02, one yellow trace covers the dendrite and a thin process beside it; the K key is pressed and the Knife is dragged across the place where they join, the P key is pressed, and the pointer Cmd-clicks the thin process, which turns green with the name d02_split.](assets/images/proofreading/03-fix-merge-error-poster.png){ data-width="1280" data-height="720" }

[▶ 10 s · loops](assets/videos/proofreading/03-fix-merge-error.mp4){ .clip-src }

<figcaption markdown>**Press `K` and drag across the trace, press `P`, then `Cmd+click` the piece that doesn't belong.** After the cut, the count at the top left goes from `d02 * 2` to `d02 * 3`. The piece is now its own object, `d02_split`.</figcaption>
</figure>

To take a trace out of the object when none of it belongs, skip the cut and
`Cmd+click` the trace.

Every piece you take out of `d02` gets the same name, `d02_split`, whichever
section it's on. If all the pieces are one structure, rename `d02_split` in the
Object list (right-click it and choose **Edit attributes of traces…**).

If a piece belongs to an object that already exists, press `X`, click a trace
of that object, press `X` again and `Cmd+click` the piece. That leaves you in
focus mode on the other object, so go back to `d02` the same way.

## Change many traces at once

For a lot of small traces, like the vesicles in one bouton, it's quicker to
select them together than to click each one.

1. Press `Cmd+D` to deselect all traces. The object's own traces start out
   selected, and with them still selected a drag that starts on the object
   moves it.
2. Drag a tight loop around the traces with the Pointer tool. By default the
   loop takes every trace that's completely inside it, whatever object the
   trace belongs to.
3. Press `Cmd+Shift+V` (**Paste attributes**). The selected traces turn yellow
   and join the focused object. There's nothing to copy first, because focus
   mode copied the focused object when you turned it on.

<figure class="clip" markdown>

![Clip: in focus mode on ax02ves, the vesicles of one bouton, some vesicles at the top of the bouton are still green; Cmd+D is pressed, the pointer drags a loop around the green vesicles, Cmd+Shift+V is pressed, and they turn yellow.](assets/images/proofreading/04-change-many-traces-poster.png){ data-width="1280" data-height="720" }

[▶ 10 s · loops](assets/videos/proofreading/04-change-many-traces.mp4){ .clip-src }

<figcaption markdown>**Press `Cmd+D`, drag a loop around the traces, then press `Cmd+Shift+V`.**</figcaption>
</figure>

Don't `Cmd+click` a green trace you selected with a drag. The click deselects
that trace and leaves its name alone. Use **Paste attributes**.

To drag a rectangle instead, or to take every trace the loop touches,
right-click the Pointer button in the tool palette.

You can delete a group the same way. Press `Cmd+D`, drag around the traces and
press `Delete`. It deletes everything that's selected, so don't skip the
`Cmd+D`.

## If something goes wrong

`Cmd+Z` undoes a `Cmd+click` in either direction, and a cut, a merge or a paste
too. It takes back your changes on the section you're on, newest first, so
press it once at a time and look at what came back.

### `Cmd+Z` takes back more than your fixes

Once your fixes on a section are gone, the next press can take back the
smoothing or the rename, on that section or on every section. If PyReconstruct
asks whether to undo on **All sections** or **Only this section**, click
**Cancel**. If it didn't ask and you went too far, `Cmd+Y` puts it back.

### `X` doesn't turn focus mode on

If `X` does nothing, or PyReconstruct asks you to select a trace, no trace is
selected. Press `P`, click one of the object's traces and press `X` again. If
the click picked up a z-trace point instead of the trace, turn off **View ▸
Show z-traces** first. If PyReconstruct says none of the object's traces are
shown: if **Toggle hide all** is on, press `H` to turn it off. Clear the
selection with `Cmd+D`, click a shown trace of the object and press `X`. Use
`A` to show hidden traces if needed.

### `Shift+M` does nothing, or the Knife asks for a selection

Nothing is selected. That happens after an undo and after `Cmd+D`. Press `X`
to leave focus mode, press `P`, click one of the object's traces and press `X`
again.

If the object's traces are selected and `Shift+M` leaves them as two with no
message, there's a gap between them. They're still one object
([Fix a split error](#fix-a-split-error)).

### The Knife says the outline crosses over itself

Nothing was cut. The message can come from any selected trace, even one the
line doesn't cross, and a very small trace can set it off when the view is
wide. Zoom in and cut again. If it keeps coming back, a trace may cross over
itself. **Series ▸ Clean up ▸ Repair self-crossing traces…** asks first, then
repairs the small crossings on every section and lists the traces it couldn't
repair. Fix those with the [Scissors](USER_GUIDE.md#scissors-shiftk) tool.

### A small piece disappears after a cut

By default the Knife throws away a piece smaller than 1% of the area of the
trace it came from. Undo the cut, right-click the Knife button in the tool
palette, set **% original trace** to 0 and click **OK**. Then select the
object's traces again (press `X`, press `P`, click one and press `X` again),
press `K` and cut again.

### A trace gets the wrong name

If you copied other traces (`Cmd+C`) while focus mode was on, a `Cmd+click` on
a green trace and **Paste attributes** give the copied name. Undo it, press `X`
to leave focus mode, press `P`, click one of your object's traces and press `X`
again.

### Nothing is yellow after a rename

You renamed the focused object while focus mode was on. Focus mode keeps the
old name, so nothing is yellow, and the next `Cmd+click` brings the old name
back. Press `X` to leave focus mode, then
[turn it on again](#turn-on-focus-mode). Next time, press `X` before you
rename.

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

These are the defaults. You can change all of them except `Page Up` and
`Page Down` under **Help ▸ Shortcuts list**, along with the key you hold for
the focus mode click. Before version 1.21.0 that click was a `Shift+click`.
