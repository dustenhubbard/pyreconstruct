# Changelog

All notable changes to this distribution of PyReconstruct are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
the project uses [semantic versioning](https://semver.org/).

Builds come on two channels: **Stable** (PyReconstruct, tagged `vX.Y.Z`) and
**Nightly** (PyReconstruct Dev, tagged `vX.Y.Z.devYYYYMMDD`). Entries under
[Unreleased] have landed on `main` but are not yet part of a stable release.
Nightlies build new commits daily ahead of the next stable release. To run
`main` before the next nightly, use a source install (see the README's
*From source (developers)* section).

## [Unreleased]

## [1.26.0] - 2026-12-08

### Added
- **Open a series from a terminal with `pyrecon file.jser` or `pyreconstruct file.jser`.**
  All-users Windows installs make the commands available to every user.
- **New 3D scenes open in orthographic view.** Turn off Scene ▸ View ▸
  Orthographic to use perspective projection.
- **Choose the number of trace buttons per row and tool columns.** Set both in
  Series ▸ Options ▸ View; PyReconstruct remembers them for your user.
- **Profile backups before adjustments.** PyReconstruct offers a new
  brightness/contrast or alignment profile, or saves a separate backup across
  all sections before adjusting the current profile.

### Changed
- **PyReconstruct explains when an administrator must complete an update.**
- **Security fixes for reading and writing image files, including JPEG, TIFF,
  PNG, GIF, PDF and EPS.** Exporting a section as SVG or PNG works as before.
- **Object List refresh reloads only objects matching its filters.** Other
  object measurements remain unchanged.
- **Help ▸ Diagnostics groups the reporting commands and log tools.**
  Help ▸ Online resources also links to the Harris lab wiki and its
  PyReconstruct guide.
- **Help ▸ PyReconstruct user guide now opens the guide on pyreconstruct.org.** The older GitHub wiki pages stay online.
- **A new series made from images is offered 0.002 µm/px, the tSEM pixel
  size.** A notice then shows each new series' calibration, and a series from a
  .ser keeps its own.
- **A section saved with no calibration takes the one its series uses.** This
  covers a .ser section with no image and a .jser section with no saved value.
- **Neuroglancer Zarr export writes far fewer files and uses less memory.**
  Empty areas are not stored, and the export no longer copies the Zarr after
  writing it.
- **Paging through neighboring sections can take less time.** The improvement
  applies when you pause briefly between steps in the same direction.
- **Opening a series while another is open needs less memory.** A load that
  fails or is canceled after the file is chosen leaves no series open.
- **Traces draw faster on dense sections, most of all with the whole section in
  view.** Paging and zooming show the same picture as before.
- **The name under the mouse keeps up on dense sections zoomed out.** It shows
  the same trace as before, and paging is a little faster.
- **Large series open faster.** A series with half a million traces opens in
  about a third of the time, with the same objects and numbers as before.
- **Paging through a large series no longer stalls every few sections.** The
  pause of about a second that came every 4 to 10 section changes on a series
  with half a million traces is gone, and memory use is the same as before.
- **Changing sections in a large series is faster.** A section with half a
  million points opens about 0.15 s sooner, and PyReconstruct uses a little
  less memory while paging.
- **Paging through the sections of a large series is faster.** Stepping to
  the next or previous section waits less after an edit and with the whole
  section in view, and less for the image to open on a series with image
  files.
- **Settings move to the PyReconstruct organization and keep existing preferences.**
  Older builds keep their stored settings.
- **The update notice is now a compact icon in the status bar.** Hover
  over it to see the available version, or click to check for updates.

### Fixed
- **Invalid filters no longer hide the trace and object lists.** PyReconstruct
  shows a message and keeps the last valid filter and rows.
- **Reload selected changes only selected objects and z-traces.** Unselected
  meshes and scale cubes remain unchanged.
- **3D settings are accessible from the scene and rebuild open meshes.** Scene ▸
  3D settings opens the same controls as Series ▸ Options ▸ View.
- **Affine alignment rejects landmarks that cannot define an invertible
  transform.** Select trace centers that are not all on one line in either
  section.
- **Invalid text transforms are rejected before any section changes.** The notice
  identifies the line that needs correction.
- **Transform imports ask before replacing an existing alignment.** This applies
  to text files and SWiFT projects, including same-named files in different
  folders.
- **Trace measurements and lists update after every alignment edit.** This
  includes translations, rotations, and changes that preserve area.
- **Zarr images retain fine detail when alignment enlarges or stretches them.**
- **Align by correlation finds good matches on real tissue and skips dark and
  bright flaws.** Wide features no longer make it refuse a good match, and when
  it finds no reliable match it leaves the section unchanged and says why and
  what to try. Adjust the intensity cutoffs in Series ▸ Options ▸ User/Series.
- **An empty rectangle draw no longer merges existing selected traces.**
- **Status bar names with stacked accents, such as Ẫ, no longer lose their
  top.** The alignment and brightness/contrast pills make room for the accent.
- **Opening another series no longer keeps the last one in memory after a
  clean-up list was shown.** Pixel dust, Duplicates, the self-crossing lists
  and the smoothing list let go of the series they named.
- **A slow click in Combo trace mode starts a point-by-point trace.** A click
  held longer than a moment, with a pixel or two of drift, no longer draws
  nothing.
- **Opening another series frees the memory of the one that was open.** The
  first series opened in a session stayed in memory until PyReconstruct quit,
  so a second open of a large series could double its memory use.
- **Unfinished traces stay aligned with the image when resizing the window.**
  Polygon and scissors vertices keep their image coordinates.
- **A trace name with an extra space at either end saves without a popup.** A name with spaces or commas inside it still shows a note with the saved name.
- **An open asked for while another open runs is now skipped with a notice.**
  The skipped series no longer leaves its working folder on disk.
- **Changing sections while a series opens no longer shows a file error.**
- **Canceling the Open Series file dialog keeps your unsaved edits.** The
  file dialog now comes before the save prompt, so backing out of it leaves
  the open series exactly as it was.
- **3D exports keep object files and cleanup inside their destination folders.**
  Object names with path separators receive distinct filenames.
- **Exported 3D scenes preserve opacity for objects, z-traces, and scale cubes.**
- **A NUL character in the series code or a backup name now gives a clear notice.**
  Save and close still finish, and Series ▸ Series code ▸ Set series code and
  File ▸ Backup ▸ Settings refuse the character.
- **A close that is blocked or interrupted never leaves a series with sections missing.**
  A backup folder inside the series' hidden working folder is no longer
  accepted, since a close deletes that folder.
- **When a save or close fails, the window and the series stay open.** Free
  space or close the program using the file, then save or close again.
- **Concurrent backups keep both copies.** Backups with the same series code in
  one folder no longer overwrite one another.
- **CSV, XML and crop log exports no longer stop on a name with a broken
  character.** Old or damaged files can hold such a name, and the export now
  writes the character as text.
- **Imported curation statuses no longer show an unrelated person's name.**
- **Opening a series from the Finder no longer redirects or loses work.**
  While a dialog or progress window is open, including at startup, or a
  series is opening, importing, saving or closing, PyReconstruct skips the
  open and says so.
- **A series opens again after you edit an object with a broken character in its
  name.** Old or damaged files can hold such a name, and it now stays the same
  through Save and reopen.
- **A new series finds its images when a folder name contains "zarr".**
- **List CSV exports preserve commas, quotes and line breaks in text.** Custom
  column names and their values stay in the correct spreadsheet columns, and a
  multiline Object List comment stays in one row.
- **Deleting an object from the Object list removes a group it leaves empty
  from View ▸ Groups.** Undo brings the group back hidden or shown as before.
- **The tool buttons no longer hide under the sliders in a short window.**
  The brightness and contrast sliders and the section buttons move left of the
  tool column when it reaches down to them, so every button can be clicked.
- **Trace tools draw normally while a z-trace is unfinished.** Select the
  Ztool again to keep adding points, then right-click to finish.
- **The alignment menu checks the current alignment after reimporting transforms.**
  This also works when replacing an alignment after switching to another one.
- **Save As now reports failures to move, rename or write the series.** The
  notice says where the series and its working files are.
- **On Linux, a series whose code holds a NUL character no longer freezes
  PyReconstruct.** Its own settings, such as backups, now load and save.
- **Opening a series with no series code no longer marks it as edited.**
  Changing sections then saves nothing until you edit something.
- **On Linux and Windows, a series code can no longer reach another series' settings.**
  A code with a doubled slash or backslash, a trailing backslash, or a "." or
  ".." part has settings of its own.
- **Series with invalid trace IDs still open with every trace intact.** Duplicate IDs produce a warning in the log with the object name, section, and trace number.
- **On Linux with Noto Sans, code in What's New matches the size of the text around it.**
- **The progress window closes when a legacy series import finishes or fails.**
- **Newly selected tools ignore mouse buttons held before the tool change.**
  Release the button and press again to use the new tool.
- **Retrying a failed history offload no longer duplicates retained history.**
  The series keeps its original history until the offload succeeds.
- **Importing user columns now prompts to save before closing the series.**
- **Knife cuts preserve trace signs and missed geometry.** Cuts split every visit to an open trace crossing and refuse to discard every piece of a selected trace.
- **Merging traces no longer removes holes or reverses their sign.** Manual
  merges refuse mixed positive and negative selections; auto-merge combines
  only traces with the same sign.
- **Existing 3D mesh files stay intact when mesh conversion fails.**
- **A failed 3D refresh keeps the previous mesh.** Other objects continue
  loading when a surface cannot be generated.
- **Quantitative mesh exports preserve small surface areas and volumes.**
  Positive measurements are no longer rounded to zero.
- **3D meshes follow each section's thickness.**
- **16-bit Neuroglancer images display correctly after import.**
- **Scrolling over an unfocused options slider scrolls the page.** Click or
  drag a slider to change its value, or focus it before using the scroll wheel.
- **Series ▸ Options opens at a width that fits every tab.**
  Every tab remains accessible on smaller screens through scrolling.
- **Renaming a palette preserves its buttons and selection.** Both palette
  editors reject non-finite stamp radii.
- **Palette CSV export and import preserve tags and trace shapes.** Invalid
  rows leave existing palettes unchanged.
- **Quantitative exports keep measurements in the correct rows and columns.**
  Names, tags, and metadata containing separators or line breaks export correctly.
- **Quick drags work for drawing, trace movement, selection and stamp sizing.**
- **Saving a series preserves its existing file permissions.** Private files
  stay private, and group-writable files keep group write access.
- **A large scale bar no longer covers palette buttons.** The scale bar's size
  is now a maximum that depends on the room the buttons leave, and a typed length
  that would cover them is drawn one decade shorter, labeled with the length drawn,
  or hidden when no length fits.
- **Converting to scaled images now preserves an existing output folder.**
  Choose a new output path to start the conversion.
- **Export scene asks once before replacing existing scene files.** The
  confirmation lists both files when they exist, and Cancel leaves them intact.
- **A Scissors cut that cannot finish while traces are hidden puts the trace
  back in its old place.** The object's other traces and their Trace List rows
  keep their order.
- **macOS trackpad swipes change sections in the corrected direction.** Reverse
  trackpad section scrolling in Series ▸ Options ▸ User/Series saves your choice
  without changing mouse-wheel or zoom direction.
- **Invalid section thicknesses leave the selected sections unchanged.**
  Thickness must be positive and finite.
- **Traces in hidden groups can no longer be picked in an empty view.**
- **Open traces are picked only along their drawn segments and endpoints.**
- **Brightness optimization uses the displayed levels of 16-bit Zarr images.**
- **Undo and redo restore complete trace and flag edits.** Pasted traces
  undo together, z-trace moves preserve points on other sections, and flag
  edits remain undoable after redo.
- **View magnification ignores `nan`, `inf` and values too large or too small
  to use.** The view stays as it was instead of getting an invalid size.
- **Horizontal and oblique z-traces keep their tube shape.**

## [1.25.0] - 2026-10-18

### Added
- **Customize how selected traces look.** The View tab of Series ▸ Options
  offers the standard look, a black and white outline, or a glow with a solid
  line, with its own opacity slider.
- **Right-click the scale bar to set it up for a figure.** Set the scale bar
  length sets a length that lasts until you choose Size the scale bar
  automatically or open another series, and it is never saved. Scale bar
  settings opens the same page as Series ▸ Options ▸ View, and the bar previews
  each change until you press OK.
- **Rename a series' images to match a zarr's image names.** In Series ▸
  Images ▸ Find/change image directory, sections are paired with zarr images
  by the number in their image names. Nothing changes until you confirm, and
  the zarr itself is not changed.
- **The icon takes on a holiday theme in the weeks around seven holidays.** New
  Year's Day, Valentine's Day, St. Patrick's Day, Easter, Independence Day,
  Halloween and Christmas each have their own colors and details, from two
  weeks before until a week after the day. On macOS the dock icon changes too
  while PyReconstruct is open, and PyReconstruct Dev keeps its DEV badge. The
  icon is chosen at launch and is unchanged on every other day.
- **On macOS, PyReconstruct ejects its installer disk image.** When you open
  the copy in Applications, it ejects the installer image of the same version
  if that image is still mounted.

### Changed
- **PyReconstruct has a new icon.** A stack of three glass sections (raw EM at
  the bottom, a few traced cells in the middle and fully segmented cells on
  top) replaces the Python-snakes mark in the window, taskbar, dock, installers
  and the macOS disk image. The small sizes use simpler artwork so they stay
  clear in a title bar or in Finder's list view. PyReconstruct Dev adds an
  amber DEV badge, which becomes an amber dot at the smallest sizes.
- **The scale bar resizes as you zoom.** Its automatic length steps 1, 2, 5
  inside Scale bar size, and it resizes live during a zoom. It is thinner,
  15 pixels by default, with a thickness setting in Series ▸ Options ▸ View; a
  thickness you already saved is kept. The tick labels sit below the bar and
  read on light and dark images, and a long bar near the right edge moves left
  until it fits.
- **Backup Settings has a checkbox for a backup folder per series.** Check it
  under My Defaults in File ▸ Backup ▸ Settings instead of typing `{series}`.
  The dialog is also shorter and scrolls.
- **Help ▸ Turn off What's new pop-up is now Help ▸ Show What's new after each
  update.** It is ticked while the pop-up is on, like the box at the bottom of
  What's new, and your choice is kept.
- **Opening a large series takes far less memory.** A 1.4 GB series now peaks
  at about 2.5 GB while it opens instead of 10.3 GB. The file format is
  unchanged.
- **Saving a large series is faster, the first save after opening it included.**
  A section that did not change is copied from the file on disk, and the result
  is byte for byte what a full save writes.
- **The field redraws faster on a dense section.** The gain is largest when
  you are zoomed in. What you see does not change.
- **Changing sections on a dense series is faster.** What is drawn and saved
  does not change.
- **Convert to scaled images is faster.** With 5 workers, forty 24576 by 24576
  sections now take 29 seconds instead of 133.

### Fixed
- **Opening or browsing a zarr series no longer moves or deletes the zarr
  scales on disk.**
  Going to a section with no image could delete the full-resolution images and
  move the other scales inside scale_1, and opening a section of an older zarr
  with each image at its root moved every image into a new scale_1 folder.
  PyReconstruct now reads zarr images where they are and never moves them.
  Update image scales needs scale_N folders, so for the older layout it says
  why instead of starting.
- **An object action keeps what it did when the series is saved before it
  ends.** Opening another series during the action, or an error that stopped
  it, could let a save bring a deleted object back.
- **Opening another series just as an action ends now reports that the action
  stopped.** This covers object copy, split and import, series-wide edits and
  new z-traces. They ended as a success, so the saved series could miss the
  copied traces' groups, hosts and alignment, or the history entry or z-trace,
  and a calibration or image source change could write to the series that
  opened.
- **A save is skipped, with a notice, while an undo, redo,
  brightness/contrast profile change or alignment change is still rewriting
  sections.** Save again when it ends. A save at
  that moment could write a series that named a missing profile and failed to
  open. A series saved that way now opens on the default profile.
- **Host links stay with the objects they join.** A new object that takes a
  deleted object's name no longer gets the old object's links.
- **Undo and redo on one section keep host links and object attributes.**
  Redoing an import, rename, copy or split on one section brings back the host
  links it made, including hosts from the Attributes tab and hosts with no
  traces, and an object the import emptied keeps its comment and groups. An
  undo no longer brings back a link that a later redo removed, and copying an
  object whose host has no traces no longer stops with an error.
- **Renaming an object keeps its alignment.** It no longer resets to the series
  alignment.
- **Undo fully reverses an alignment rename.** The old name comes back on every
  section, with the alignment set on each object and z-trace, and the next
  alignment undo no longer brings the old name back.
- **Opening a series keeps every host link of an object whose name has a space
  or a comma.** PyReconstruct renames such objects when the series opens, and
  host links saved by older versions now follow the new name.
- **Surface meshes of thin contours have far fewer holes at the default XY
  resolution.** Each trace now fills every voxel it reaches, so gaps narrower
  than a voxel close. Exported surface area and volume change, and thin
  objects mostly gain volume.
- **An island inside a hole drawn as several negative traces fills again in 3D
  surfaces and label exports.** A negative drawn inside or across the island
  still cuts it.
- **Host groups in the 3D scene keep an undo after you open another series.**
- **The 3D scene opens on a Linux Wayland desktop instead of closing
  PyReconstruct.** You no longer need to start PyReconstruct with
  `QT_QPA_PLATFORM=xcb`.
- **The Zarr label overlay draws labels where label import puts their
  traces.** Cropped labels, y offsets and gaps in the raw sections no longer
  move the overlay away from the imported traces.
- **Imported labels no longer make traces that cross themselves, or specks.** A
  label that touches itself at a corner comes in as simple traces, and outlines
  of 10 px² or less are skipped, as Series ▸ Clean up removes them.
- **New series ▸ From neuroglancer zarr opens a zarr whose raw images are saved
  as (1, z, y, x).** Raw with more than one channel gets a message that says
  how to save it.
- **Canceling the save prompt during New from NG Zarr leaves the open series
  alone.** Its view stays where it was, and no Save As appears.
- **Zarr image names with a backslash work on macOS and Linux.** An image such
  as `a\b.png` shows instead of showing as missing, exports read its size, and
  Update image scales no longer fails for every image.
- **Clean-up lists act on the trace you picked after identical copies of it
  are added or deleted.**
- **Clean-up actions and scans stop quietly when you open another series while
  they run.** Combine, Delete and Repair no longer show notices about the old
  series over the new one, and the self-crossing and empty-trace scans no
  longer show an error.
- **A series whose saved view misses its image offers to set the view to the
  image.** The offer comes only when the view shows neither the image nor any
  shown trace, so a view parked on a trace opens where you left it. Keep the
  saved view and it stays as it was.
- **A two-finger swipe on a Mac trackpad moves a few sections, not dozens.**
  Sections follow how far your fingers move, and a mouse wheel still moves one
  section per notch.
- **A lasso ends when you change tools or pinch to zoom.** Its outline no
  longer stays on screen while the view pans near an edge.
- **The trace hover box no longer covers the scale bar or the selected trace
  names.** Without room for all of it, the box gets shorter and scrolls.
- **Edit image source and Edit all image sources save the name the image is
  found by.** A typed folder no longer stays in the section list and the saved
  series.
- **Save As follows the case rule of the folder you save into.** A Linux folder
  that ignores case no longer lets `b.jser` replace a deleted `B.jser` that is
  still in the 3D scene, and a case-sensitive Windows folder no longer refuses
  `b.jser` while the 3D scene holds `B.jser`.
- **Series ▸ Options ▸ Lists shows new columns in a series saved by an older
  version.** The 3D column is there before the object list opens, and your
  saved column order and choices stay as they were.
- **A history entry that an older version split across lines now loads, even
  when a name in it holds a comma.** An entry that still cannot be read is left
  out of the history, counted in a notice, and kept in the file.
- **Old flags keep the same ID on every open, even with over 1,000 identical
  ones in one section.**
- **A series saved with a zero-height view opens with a height of one.**
- **Closing PyReconstruct in its first seconds no longer leaves the What's new
  pop-up and the update check to run later.**
- **What's new sets every menu name in the same font as the menu paths around
  it.** A long command no longer splits onto a line that starts with a blank.
- **Buttons in dark theme dialogs have room around their words.** Close in
  Help ▸ View log file now matches its size in the light theme.

## [1.24.0] - 2026-10-08

### Added
- **Install PyReconstruct on Linux with one command.**
  `curl -fsSL https://pyreconstruct.org/install.sh | bash` installs the
  AppImage, adds a `pyreconstruct` command and a menu entry, and needs no root
  and no Python. Re-run it to update. Ending it with `bash -s -- --dev`
  installs PyReconstruct Dev beside it, and `bash -s -- --uninstall` removes
  it. On Linux, Help > Check for updates... now shows the one command that
  updates your install, with a Copy button, instead of offering an update from
  source that then failed.
- **The macOS app and disk image are signed with a Developer ID and notarized
  by Apple.** The first launch shows the usual question for an app downloaded
  from the internet; click Open. The Terminal step that earlier versions
  needed is gone, and the disk image no longer carries the first-launch guide.
- **The macOS disk image opens to a drag-to-install window.** Large icons for
  PyReconstruct and the Applications folder sit on a light background with a
  chevron between them, and the window title no longer carries the version.
- **PyReconstruct checks each update's signature before installing it.** Every
  release carries a signed list of checksums, and PyReconstruct refuses a
  download that is missing from the list or whose signature does not match.
- **Delete a trace from just the sections you pick.** Delete from sections...
  sits under Copy to sections... in the field and trace list menus. It uses the
  same section picker and removes the selected trace names from only those
  sections. The default shortcut is Cmd+Option+X (Ctrl+Alt+X on Windows and
  Linux), and undo brings the traces back.
- **A palette button can fill in a new object's groups and custom columns.**
  Edit a palette button, pick the groups a new object should join, and set
  each custom column from its own drop-down of the column's options. The first
  trace you draw from that button puts them on the object, so there is no trip
  back to the object list; objects that already exist are left alone. Renaming
  a column renames it on every button, and deleting a column or one of its
  options clears it there, so a button never gives a new object a value that
  is not a current option.
- **Each object can have its own smoothing window.** Set it in the Smoothing
  drop-down of Edit attributes of traces... in the object list; the trace mode
  option stays the default.
- **The object list shows which objects are in the 3D scene.** A 3D column has
  a checked box on each object in the scene, and it updates as you add or
  remove objects, clear the scene, undo in the 3D window, or close it. Clicking
  an empty box adds the object to the scene, and clicking a checked box removes
  it. Hide the column with Columns > Set columns.... The column is part of the
  default column list, and a series saved by an earlier version gets it the
  first time its object list opens.
- **An object list can show only the objects you have selected.** Lists >
  Object list of selected traces opens one limited to the objects with a trace
  selected in the field. It keeps the usual columns and updates when the
  selection changes. Filter > Selected traces only turns this on or off in any
  object list.
- **Auto-backup and the backup folder can be set once for every series.** Set
  them under My Defaults in File > Backup > Settings..., where `{series}` in
  the folder becomes each series' code. A series with its own backup settings
  keeps them.
- **You can align a section first and propagate the alignment afterward.**
  Alignments > Propagate transform > Start propagation recording picks up every
  transform change made on the current section since you last changed the
  transform of a different section, so an Align by correlation you have
  already checked can go straight to Propagate to start or Propagate to end.
  The record starts over after you record, undo or redo a transform change,
  switch alignments, or make a series-wide change such as importing
  transforms, a series undo, or inserting or reordering sections.
- **Set Attributes offers the tags already used in the series.** The Trace
  Tags rows list the tag set tags first, then every other tag in use, each
  once.
- **Focus mode says it is on.** A label at the top of the field names the
  focused object and the key that turns it off, for example `Focus: d001.
  Press X to exit.`
- **Bug reports from the Help menu and the error windows arrive with the
  details filled in.** Help > Report a bug... and Help > Request a feature...
  each open a short GitHub form with your version and operating system already
  in About your setup, so only what you were doing is left to type. The crash
  window, the Save failed window, and Help > Copy diagnostic report have a
  Report a bug on GitHub button that opens the form with the report in its
  Error report box, and an Email developers button that opens a new email to
  `issues@pyreconstruct.org` with the report in it.
- **The 3D scene and the 3D exports show a progress bar with a time
  estimate.** Generating 3D... in the status bar was a spinner that said
  nothing, and exporting 3D meshes or 3D data ran with no bar at all. Writing
  the mesh files and measuring surface area and volume each show a bar now.
- **Source installs run on Python 3.12 and 3.13 as well as 3.11.** This
  includes the Linux from-source installer. On 3.13 PyReconstruct uses numpy 2
  and the opencv, scikit-image and trimesh releases built for it; a 3.11
  install gets the same packages as before. The Windows, macOS and AppImage
  builds carry their own Python.
- **`PyReconstruct --check-history` finds history rows PyReconstruct cannot
  read.** From a source install, give it a `.jser` or a folder. It lists the
  file, line and text of each row and changes nothing. The installed apps take
  a `.jser` path only.

### Changed
- **Series > Clean up > Duplicates... replaces Remove duplicate traces... and
  Find duplicates named differently....** One scan lists each traced structure
  once, whatever its names. Combining a row keeps one trace under the name you
  pick, the one with the most points, and gives it the tags of the rest; the
  others are deleted, and every row you combine is one undo step. A row that
  would delete a trace of a locked object is skipped, and keeping a locked
  trace only adds tags to it. The `?` help says what the Overlap number means.
- **The clean-up lists open with one line.** Duplicates..., Remove pixel-dust
  traces..., the self-crossing lists and the smoothing list say what they hold
  in one line, and the full explanation is in the `?` tooltip beside it.
- **Progress bars say how long is left.** Renaming, deleting, recoloring, and
  every other task that walks the sections shows a time estimate once it has
  run long enough to know. Opening a series still shows a plain bar.
- **A new update no longer opens a dialog at launch.** The daily check puts
  `Update available` in the status bar, and it stays there until you click it,
  which opens the update the same way Help > Check for updates... does.
- **The What's new pop-up is on by default and opens once after an update.**
  It opens once for everyone with this version, including anyone who turned it
  off before. Turning it off again, from the pop-up or Help > Turn off What's
  new pop-up, is kept, and a fresh install does not show it.
- **The What's new dialog has a cleaner look.** Each version is a large heading
  with its date beside it, and each item starts with a dash, in larger text
  with more space between items. A "Show this changelog window after each
  update?" checkbox at the bottom replaces the "Don't show again" button, and
  Got it is now Close.
- **The bottom of the Help menu is one flat list for reporting a problem.**
  Copy diagnostic report, Email developers, Report a bug..., Request a
  feature..., See unresolved issues, View log file, and Open log folder sit in
  that order, with Online resources last. The Report issues (GitHub) submenu
  is gone and its items moved up a level; nothing was removed.
- **Add to scene on the z-trace right-click menu moved inside 3D.** It sits
  above Remove from scene, as in the object menu, and the top-level Add to 3D
  scene row is gone.
- **View > Show/hide lists is now spelled Show/Hide lists.** A shortcut you set
  for it keeps working.
- **Saving a large series needs far less memory.** PyReconstruct used to read
  every section into memory and build the full file before writing it. It now
  writes the file one section at a time, and the saved file is exactly the
  same as before.
- **Optimize brightness and contrast needs far less memory on large
  sections.** It used to copy the full image to floating point first, about
  2 GB extra on a 16384 by 16384 section. It now counts the pixel levels in
  place.
- **Opening a series is a little faster.** The pass that measures every trace
  when a series opens reads each section's points from the array the section
  already keeps, instead of building a list of points per trace and converting
  it back.
- **PyReconstruct Dev is a nightly build, and each app updates only from its
  own channel.** Each morning that main has new commits, a dated build of
  PyReconstruct Dev is published as a pre-release. Its tag ends in the UTC
  date and time, such as `v1.24.0.dev202610081408`, so more than one can ship
  in a day. It installs beside PyReconstruct, and Help > Download
  PyReconstruct Dev (nightly)... links to it. PyReconstruct is offered stable
  releases only and PyReconstruct Dev nightly builds only, so neither is ever
  offered the other one's installer. The What's new pop-up stays quiet on a
  nightly.
  The Help menu, the update window, and the welcome note say Nightly, and the
  welcome note points at Help > Automatically check for updates instead of a
  channel switch that no longer exists.
- **Linux AppImage Dev users: re-run the Dev install once to keep getting
  nightlies.** Run `curl -fsSL https://pyreconstruct.org/install.sh | bash -s -- --dev`
  again; macOS, Windows and the Linux tarball need nothing.
- **PyReconstruct and PyReconstruct Dev share one set of settings.** Options,
  shortcuts, the palette layout, and the recent series list set in one app
  show up in the other; only the What's new pop-up and the window position
  stay separate.

### Fixed
- **Insert section and Reorder sections no longer overwrite a section.** With
  unsaved changes, both could write the section you were on over the one that
  took its number, so one section showed up twice and another was lost. On a
  series reopened from its working folder after a crash, Reorder sections
  could give most sections another section's image and traces. Every section
  now keeps its content.
- **Deleting every section is refused, and Insert section refuses a negative
  section number.** The first used to delete all the section files, clear
  undo, and crash, leaving a series that could not be saved; the second was
  accepted, and the save then dropped a section and left the working copy
  unreadable. Both now say what is wrong and change nothing.
- **Save As no longer deletes another series' unsaved work or mixes two
  series.** Saving over a `.jser` that is open in another window, or that has
  objects in the 3D scene, stops and says so. Saving over one that holds
  unsaved work from a session that did not close asks first, and No keeps that
  work.
- **Save As keeps each section on its own file when the series name is short
  or numeric.** A series named "1" saved as "2" pointed section 11 at section
  22's file, so the next save overwrote section 22. The series and the open
  sections now get the same rename as the files on disk.
- **Save As refuses a name that differs only in case on an empty mounted
  drive.** A drive that ignores case, mounted in a folder that does not, let
  `b.jser` through while the 3D scene still held objects from a deleted
  `B.jser`.
- **Opening the series that is already open reloads it.** Picking the open
  series in File > Open series, or opening its `.jser` from your file
  browser, used to delete its working folder, so PyReconstruct crashed and
  every later save failed. It now reloads the series from its `.jser` after
  the usual save prompt.
- **A new series leaves existing folders alone.** Making a new series from
  images or a legacy `.ser` used to empty any hidden folder with the same
  name, including the working folder of a series open in another window. It
  now makes a folder of its own.
- **Opening a series cleans up files left behind by an interrupted save.** A
  crash or power loss in the middle of a save could leave a hidden `.save-`
  temp file next to the `.jser`, as large as the series itself. PyReconstruct
  now deletes these when a series opens from its `.jser`, leaving alone any
  that changed in the last ten minutes in case a save is still writing one.
- **A save, close or backup started while a save is still writing is skipped
  with a plain notice.** It used to open the error-report window, and a close
  shut the window before the save had finished. Save As chosen then is skipped
  before its file dialog opens, instead of asking where to save first.
- **A backup file always lands in the backup folder.** A `/`, `\` or `:` in
  the series code or any other part of the backup name now becomes `_`, so a
  code such as `/tmp/outside` no longer saves the backup outside the folder.
- **Unsaved traces survive the commands that reload a section.** Toggling a
  group, switching alignment, importing labels, propagating a transform,
  Optimize brightness and contrast, and Edit all image sources each reloaded
  sections from disk without saving first, so traces drawn on the current or
  flickered section since the last write disappeared and the next save wrote
  the section without them. Each now saves first.
- **Double-clicking in the 3D scene no longer loses unsaved edits.** It now
  saves the section you leave, the same way paging through sections does.
- **A merge that cannot keep every trace leaves them all alone.** A trace
  smaller than one merge grid cell has nothing to outline, and merging it used
  to delete the inputs before finding that out; merging a long trace with a
  small one kept the long outline and lost the small trace. If any trace is
  too small to keep, the merge now stops before deleting anything.
- **Merging no longer deletes most of a very thin trace.** If the merge would
  keep less than half of a trace's area, it leaves every trace as it was and
  says so.
- **Merging traces gives the same outline at any zoom.** Merge used to work on
  the screen's pixels, so a merge while zoomed in kept more detail than the
  same merge while zoomed out. It now works on a grid tied to the image, four
  cells per image pixel, and the view no longer matters.
- **Backing out of a scissors cut keeps the trace, and unlocking a section in
  the middle of a cut keeps the object.** Holding Backspace down to the last
  point of a cut used to end it with the trace deleted and no undo;
  PyReconstruct now puts the original trace back as it was. Choosing Unlock
  current section while cutting used to drop the object from the object list
  and log it as deleted; it now refreshes only the section list.
- **Saving in the middle of a scissors cut no longer loses the trace.** A save,
  close, open, reload or propagate now backs out of an unfinished cut first,
  the same as Backspace, and a double-click in the 3D scene finishes it first,
  the same as changing sections.
- **Undo works in the middle of a scissors cut on a section with nothing else
  to undo.** It was grayed out there, so only Backspace could take the cut
  back.
- **Undo after a scissors cut that merges into another trace gives back both
  traces as they were before the cut.** It used to give back the merged trace.
- **A scissors cut that merges no longer asks to unlock a locked object
  selected in the trace list.** The merge only touches the traces it found.
- **Smoothing no longer deletes or collapses very small traces.** A closed
  trace smaller than the smoothing spacing used to collapse to a single point
  and vanish on the next save, and one a few thousandths of a unit across came
  back as a thin triangle. Both now stay as they were, Smooth object traces
  lists the skipped traces, and larger traces smooth exactly as before.
- **The knife cuts an open trace where the stroke crosses it, and where the
  stroke runs along it.** A stroke that crossed an open trace two or more
  times could join a piece to a crossing on another part of the trace, adding
  an edge that was never drawn; the pieces now follow the original trace
  exactly. A stroke that followed the trace for a stretch cut nothing there;
  it now cuts at both ends of that stretch, the same as a stroke drawn just
  beside the trace.
- **Calibrate pixel size... and Manually set pixel mag... can be undone, and
  Calibrate refuses a length of zero or less.** A length of 0 used to move
  every point in the series to the origin, and a negative one mirrored the
  series, with no undo. The prompt now asks for a number greater than zero,
  and one undo puts back the old pixel size and every trace as it was.
- **Edit radius keeps a trace as it is when you press OK unchanged.** On a
  scaled section the prompt showed a different radius from the one on screen,
  so an untouched OK shrank or grew the trace. The prompt now shows the radius
  you see, and it refuses zero or a negative radius, which used to collapse or
  flip the trace.
- **Edit attributes keeps each trace's fill condition when they differ.**
  With two filled traces selected, one filled when selected and one filled
  always, an untouched OK took the fill off both. A fill box the traces
  disagree on now shows as partly checked and leaves each trace alone unless
  you click it.
- **OK in Edit attributes... no longer removes a fill whose condition is
  none.** Such a fill, from Edit all palettes... or a `.jser` file, now opens
  with Fill when unselected ticked, which is how it draws.
- **Pasting no longer adds traces to a locked object.** Copying a locked
  object's trace is allowed, and pasting it used to add a second trace to that
  object. Paste is now refused with the same message as drawing into a locked
  object.
- **Redo replays steps in the right order, and a new action clears redo.**
  After a series step and then a section step were both undone, redo replayed
  the section step first and the series step then reverted it. Redo also
  survived a new action and replayed the old step over it. Redo now replays
  steps in the order they were made and is cleared by any new action, which
  also stops it from failing after a z-trace is deleted or renamed.
- **Undo and redo bring back everything an object had.** Undoing the delete
  of an object's last trace, redoing the first trace of a recreated object,
  redoing a rename, and Undo with Only this section after an object list
  delete or rename or on the first section of a rename all used to bring the
  trace back without the object's groups, custom columns, comment, 3D
  settings, alignment, hosts and travelers. They now restore all of it. A host
  and its traveler deleted on different sections come back linked, and the
  object list's Alignment cell refreshes at once.
- **Groups follow undo and redo.** A group restored by undo gets its row under
  View > Groups again, hidden if it was hidden, and Remove from all groups
  works on it. Undoing the draw of a group's only object takes its row off the
  menu. A trace brought back by undo or redo stays hidden while its group is
  hidden, and drawing a trace into a hidden group shows the group again, so
  the new trace does not vanish. Closing Edit 3D settings... with nothing
  changed no longer clears redo.
- **Undo leaves the object list's columns alone.** Every series undo and redo
  put back the column choices from when the step was made, so a column turned
  on after adding an object to a group was hidden again by undoing the group
  add. Columns now change on undo only when the step created or deleted a
  categorical column.
- **Renaming an object on some of its sections keeps both objects whole.** The
  old object used to lose its hosts and travelers to the new one, and both
  shared one set of custom column values, so setting a column on one changed
  the other. Each now keeps its own hosts, travelers and columns.
- **Adding many objects to a new group is fast, and Remove from group... no
  longer fails partway.** Add to group... rebuilt the menu bar once per object
  when the group was new, so 2,000 objects took about 40 seconds; it now
  rebuilds it once and finishes in under a second. Remove from group... stopped
  with an error when the selection included an object that was not in the
  group, or when the group had come back through an undo; it now finishes and
  removes the emptied group from the Groups menu.
- **Arrow keys in a focused list move through the list.** Pressing an arrow
  key in the object list or trace list used to nudge the selected traces, or
  the section when nothing was selected, and the list row stayed put. Nudging
  now works only when the field has focus.
- **Export... from a list writes the Locked and CR columns.** The object and
  section lists exported an empty Locked cell for every row, and the object
  list an empty CR cell. Locked exports `yes` or `no`; CR exports `yes` for
  curated rows, `partial` for rows that need curation, and `no` for blank
  rows.
- **Numeric names keep one row in the trace and z-trace lists.** With `1`,
  `2` and `10` in a list, editing `2` added a second row for it, and deleting
  it did not remove its row.
- **The z-trace list keeps its filters when it updates.** With a regex or
  group filter on, changing a section thickness or editing a z-trace outside
  the filter added the hidden z-traces back to the list.
- **Saying No to unlock from the trace list leaves its checkboxes working.**
  Ticking Hidden or Closed on a locked object and declining to unlock it left
  the box ticked with nothing changed, and every later checkbox in the list
  did nothing.
- **The trace list has Refresh in its List menu,** as the other lists already
  did.
- **A blank number box in Series > Options asks for a number.** Clearing a
  box such as the grid size and clicking OK saved an empty value, and the grid
  tool then failed on the next click. The dialog now stays open until the box
  has a number; the scale bar's fixed length can still be left blank to keep
  the length it has.
- **Importing or switching palettes no longer crashes or breaks the series.**
  Importing a shorter palette CSV with a button selected past its end crashed,
  and a save then left a series that would not open. Picking a palette of
  another length in Edit all palettes..., or removing the current one, kept
  the old buttons and crashed. A series saved with an empty palette crashed on
  open. All of these open and work now, a palette CSV with no rows is refused,
  Edit all palettes... refuses to save an empty palette, and importing a
  palette marks the series as changed.
- **Importing palettes from another series brings clean buttons.** Imported
  buttons keep only custom column values this series can hold, and after an
  import over the palette on screen, the palette shows the new buttons and
  drawing uses them.
- **Editing a default palette button no longer changes a second button.**
  After Reset current palette, each button shared its trace with the button
  ten places after it, so an edit changed both, and the save kept both.
- **Clean-up lists act on the trace a row names, not an identical neighbor.**
  With two traces of the same color and points under one name on a section,
  deleting the second from the duplicates, pixel-dust or empty traces list
  deleted the first, and Repair self-crossing traces... repaired the open
  lookalike and left the crossed trace alone. Each row now acts on its own
  trace, once, and the repaired trace keeps its place so Go to trace frames
  it. If a trace moved after the scan and more than one trace could be it,
  PyReconstruct leaves it and lists it.
- **Clean-up lists close when you open another series.** A list left open
  could delete or combine the matching trace in the series opened next.
- **A pixel-dust or Duplicates scan stops and opens no list if another series
  opens during it.** The list named traces in the first series but deleted or
  combined the matching trace in the second.
- **Repair self-crossing traces and Remove empty traces stop if another series
  opens while they ask.** Saying yes used to change the matching traces in the
  series opened from the Finder.
- **Opening a series during a Duplicates combine leaves it unchanged.** The
  combine marked it modified and refreshed its lists, and could close the
  series it was combining without asking to save it.
- **A task cut short by opening another series from the Finder says so.** It
  reads nothing more from the series it was working on, and its error names
  that series and how many sections it finished.
- **Renaming the current alignment keeps it on.** In Alignments > Edit
  alignments..., renaming the alignment in use and clicking OK with no row
  selected switched the view to no-alignment.
- **Importing transforms says what it could not read.** A `.txt` file that
  ended with a blank line, or started with a header line, imported nothing
  and still showed the success message; blank lines are now skipped, and a
  line that does not fit stops the import with a message that names it. SWiFT
  transforms go to the sections in order, so a series numbered from 1 imports
  right, and the cal grid identity goes to the marked section rather than the
  first. A file that is not JSON or not a SWiFT project, a project with no
  transforms at the chosen scale, or one with the wrong number of sections
  gets a message instead of an error report.
- **Optimize brightness and contrast lands on the mean and deviation you ask
  for.** It used to treat both settings as linear, so a dark section asked for
  128/60 came out nearly white.
- **Moving to a section no longer nudges its brightness or contrast.** Showing
  a value such as 99 on the palette's sliders wrote it back rounded, as 98.
- **Traces sit exactly on the section image.** Each screen pixel shows the
  image pixel under its center, the same way traces and the zarr label overlay
  are placed, so traces no longer sit up to a pixel off the image, or more when
  zoomed out on a rotated section, and the image no longer loses pixels to
  black at its edges.
- **Convert to scaled images works on images of different sizes.** It made
  the smaller scales from the first image alone, so a larger image later in
  the folder stopped the conversion and left only full-size images.
- **PNG export works from the installers, and large sections export to SVG
  and PNG.** PNG export needed the Cairo library, which the Windows and macOS
  installers never included; it now draws with Qt. A section image over about
  13,000 pixels on a side failed both exports because the image library
  refused it as too large; the export now opens it, since it is your own
  image.
- **A new series from a zarr made by another tool gets the right pixel size
  and leaves that zarr alone.** Neuroglancer stores the voxel size in
  nanometers, and the import used that number as micrometers per pixel, so a
  4 nm zarr came in 1000 times too large; it now converts from nanometers
  unless the zarr says micrometers, reads `voxel_size` as well as
  `resolution`, and uses 4 nm pixels and 50 nm sections when the zarr has no
  voxel size at all. The import also wrote into the source zarr as it worked,
  and a failed import left it changed; the source is now opened read only, and
  a failed import removes the images zarr it started.
- **Zarr labels import onto the image grid whatever their metadata says.**
  Labels coarser or finer than `raw`, labels that share an offset with the
  images, labels with no `resolution` or `voxel_size`, a voxel size stored as
  0 by an older export, and a four-entry channel-first voxel size such as
  `[1, 0, 0, 0]` each placed labels off their traces, often outside the image,
  or made Import labels or the label overlay fail. All now land in place.
- **Zarr labels import in place when the metadata has a channel entry.** A
  four-entry `offset`, `voxel_size` or `resolution` is now read channel first
  on the images as well as the labels, so the channel entry no longer shifts
  the labels or passes for the section thickness.
- **A `(1, z, y, x)` zarr label array imports and shows in the label overlay
  like a 3D one.** Label import used to fail on its first section and skip the
  rest, and the overlay drew nothing.
- **Clicking a label in the zarr overlay selects the label drawn there.** The
  right half of each label pixel picked its neighbor, so Merge labels could
  rewrite the wrong label on disk, and panning by part of a pixel drew the
  overlay offset from the image under it.
- **A zarr conversion that fails partway says so.** When a section failed,
  the Task Error window showed and the conversion carried on: the export left
  a zarr of blank images, the label import said it had worked, and a new
  series from a zarr was still built. Now the export deletes the zarr it made
  and exits with an error, the label import skips its success message, and no
  new series is created.
- **Zooming no longer fails on a zarr whose conversion stopped partway.** A
  scale with no `.zarray` is skipped, and a section with none opens with no
  image.
- **The zarr window shows the time left from the first step.** A start time
  of zero was read as no start time, so the estimate never appeared.
- **Every object gets its own label in a Neuroglancer (Zarr) export.** Labels
  came from a hash of the name that ignored case and punctuation, so `Axon`
  and `axon` became one segment, and an object named `0` or `_` got label 0
  and was left out as background. Each object in the group now gets its own
  number starting at 1, so label numbers differ from an export made by an
  earlier version, and `gt_lookup` lists the objects from every section.
- **Neuroglancer (Zarr) export keeps sizes, offsets and padding exact.** The
  voxel size was cut to whole nanometers, so 2.54 nm pixels were stored as
  2 nm and pixels under 1 nm as 0, which also broke label import from those
  zarrs. Label crop offsets were rounded to whole nanometers, putting labels
  up to a pixel off at pixel sizes under 1 nm. With Export all tissue, every
  section used the first section's image size, which cut off larger images.
  The group padding you enter never reached the export, which always used 50
  pixels. A gap in section numbers stopped the export or put labels one slice
  off. And `create_ng_zarr.py` ignored `-m`. All of these are right now.
- **Holes and islands come out right in 3D and in label export.** A negative
  trace used to fill its hole with the object's label on export. A positive
  trace drawn inside a negative trace of the same object was filled and then
  cleared with the hole, so the mesh, the volume Export quantitative data
  measures, and the label export all left the island out. A negative trace
  beside such an island cleared nothing. Each island now fills back in after
  the hole, less every negative that touches or cuts it, and objects without
  an island mesh exactly as before.
- **Label export clears an island's edge under a negative trace less than a
  pixel away.** A negative within a pixel's diagonal of an island in a hole now
  cuts it at every export scale, as one within a voxel's diagonal does in 3D.
- **The 3D scene follows the series that is open.** After File > Open series
  with the 3D window up, Add to scene, Remove from scene and the object list's
  3D box acted on the first series' objects. After File > Save as..., objects
  from the open series were treated as if they came from another one, so a
  double-click no longer jumped to them in the field. And Revert selected...
  gave an object added with From other series... the color its name had in
  the open series rather than its own.
- **Host groups in the 3D scene follow a series undo.** After Clear host(s)...
  and an undo, Select object's host group still used the old hosts.
- **Loading a 3D scene with missing objects names them all.** A scene that
  named two objects the series no longer has raised an error when loaded, and
  with some of its objects still there the prompt named the wrong ones.
  PyReconstruct now lists every missing object and goes on with the rest if
  you say yes.
- **Export scene writes only the scene and names what it could not export.**
  It used to delete other files in the folder; it now writes only the scene
  `.obj` and `.mtl`, asks before replacing an existing `.mtl`, and gives
  objects that share a name their own names in the scene. When the scene is
  empty or no object exports, it writes no files and shows `No scene
  exported.`
- **Export quantitative data writes every row it can and measures
  spheres-mode objects exactly.** One object that failed to measure, or one in
  contours mode, which has no surface or volume, kept the CSV from being
  written at all; the other rows are now written and the notice names the
  objects left out. Spheres-mode volume and area were measured from the coarse
  sphere mesh drawn in the 3D scene, so an object with two or more traces came
  out 13% low in volume and 7% low in area; both now come from the radii.
- **Export to XML writes magnification, thickness and colors in full.** The
  image magnification and the section thickness were rounded to four decimals,
  so `0.00254` became `0.0025` and the images came out 1.6% off their traces,
  and `0.04787` became `0.0479` on every section. The average thickness came
  out as `0.04700000000000001`. Palette and z-trace colors read back one step
  darker on every round trip. Each value now goes out as it is stored, or to
  twelve significant figures, and colors go out as values that read back the
  same.
- **Export to XML keeps every trace as it is and finishes on every series.**
  Reconstruct reads a closed trace as negative when its points run clockwise,
  and the export reversed every negative trace without checking, so a hole
  imported from XML or any trace drawn clockwise came back with the opposite
  sign; points now go out in the direction that matches the trace, and traces
  on mirrored sections open with the right sign. Open palette traces went into
  the `.ser` as closed. A contour whose fill mode PyReconstruct has no style
  for stopped the export at its section; it now exports as a solid fill. An
  image or palette name with `&` or `"` stopped the export; those names now
  export and import back unchanged.
- **Export to XML writes a fill condition of none the way PyReconstruct draws
  it.** A filled trace with that condition is filled when unselected, but the
  export wrote it as filled when selected, so it came back the other way
  around after an import.
- **XML export uses the file name you choose and asks before replacing
  files.** It used to name every file after the series, so a new name wrote
  nothing under it and replaced the series' existing files without a prompt.
  It now lists any file it would replace, and any old section files under the
  name, before it writes.
- **New series from a legacy `.ser` opens the series as Reconstruct saved
  it.** Contours marked hidden all came in shown; they now open hidden. The
  inverse of a polynomial transform could settle on the wrong solution, so a
  trace opened in the wrong place or with the wrong sign. Negative traces in a
  contour with its own transform came in wound the other way. A series with
  z-traces had the 20 default palette traces added after its own 20. Another
  series in the same folder broke the import, and converting a series named
  `ser` again could delete its XML files; only the chosen `.ser` and its own
  `<name>.<number>` sections are read now.
- **ImageJ `.roi` import keeps each shape as ImageJ drew it, and open traces
  stay open on export.** Polygons and rectangles come in as their own corners,
  composite and multi-point rois keep every part with holes as negative
  traces, traces land in place on a transformed section, and a file that
  cannot be imported is listed while the rest still import. Export used to
  write open traces as FREEHAND, which ImageJ reads as a closed shape, so a
  dendrite centerline reported an area instead of a length; open traces now
  export as POLYLINE and one-point traces as POINT, and both come back open.
  ImageJ `.roi` import and export need the optional `roifile` package, which
  the installers do not include; they are available from a source install.
- **A comma in your username or a z-trace name no longer breaks the series
  history.** The log split each row on commas, so a name like `Smith, John`
  made crash recovery, Lists > Series history and importing from another
  series fail with an error. Such names are now quoted in the log. A row that
  an older version already wrote with such a name still cannot be read.
- **Importing traces from a section range trims their history to that
  range.** An edit logged on sections 2 to 7 in the other series kept that
  range in an import of sections 5 to 9, and later imports then treated those
  sections as modified.
- **De-randomize checks a project before it moves anything, and keeps
  z-traces on the right sections.** It used to stop with a project half
  decoded; it now checks every image and file first, and when something is
  wrong it leaves the project as it was and says what to fix. Deleted
  sections, a `.DS_Store`, `.TIF` images and a `decode.txt` made on Windows
  all decode now, and each decoded series gets only its own z-trace points,
  moved to its new section numbers.
- **Help > Email developers writes to `issues@pyreconstruct.org`.** It still
  opened a mail addressed to the two original developers' personal addresses.
- **The install dialog blocks every window while pip runs.** It blocked only
  the main window, so another PyReconstruct window still took clicks during a
  package install from a source install.
- **Launching PyReconstruct no longer shows "Loading series data..." before
  you choose a series.** Opening a series now names it in the progress bar.
- **Yes is the default button when images are not found.** Return opens the
  folder picker to locate them.
- **Dragging with the pointer no longer crashes when the press was dropped.**
  A finger touch on Windows, or a touch gesture, could swallow the press but
  leave the left button marked as down, and the next move raised an error.
- **Small traces far from the origin get the right area, centroid, and
  radius.** PyReconstruct measures each trace from its own first point, so a
  tiny trace at large coordinates reads the same as it would anywhere else,
  and other traces change only in the last digits.

### Removed
- **Series > Clean up > Remove duplicate traces... and Find duplicates named
  differently....** Duplicates... does both jobs.
- **The Help menu's Report issues (GitHub) submenu.** Its items sit directly
  in the Help menu's reporting list.

## [1.23.0] - 2026-09-27

### Added
- **Double-click a `.jser` file to open it in PyReconstruct.** The Windows,
  macOS, and Linux installers register the file type. On macOS a double-click
  also reaches a PyReconstruct window that is already open.
- **The command line takes a jser path positionally: `pyreconstruct
  series.jser`.** The `-f` form still works, and naming the same file both ways
  is accepted. Naming two different files is refused, and a path that does not
  exist is reported before the app starts instead of opening the welcome series.
- **Hide the lists with one click.** A sidebar button in the status bar, View >
  Show/hide lists, or Cmd+Option+S (Ctrl+Alt+S on Windows and Linux) collapses
  the whole list area. The same toggle brings back exactly the lists you had
  open, tabs intact. Floating lists stay where they are.
- **PyReconstruct remembers your list layout for each series.** Close a series
  with lists open, docked, tabbed, floating, or collapsed, and opening it again
  brings the same lists back where they were.
- **The status bar's section, alignment, and B/C profile are buttons.** Each
  draws as a small rounded button and opens its menu just above itself, with
  the current entry checked. The section menu is a scrollable list with a jump
  field on top: type a number and press Enter. Right-clicking the section
  button opens the Go To Section dialog. The alignment and B/C profile menus end
  with a row that opens the matching edit dialog, so you can create a new entry
  from there.
- **Series > Clean up can repair self-crossing traces.** Autoseg sometimes
  leaves a tiny spike that crosses the outline and blocks the knife. The repair
  removes the spike and keeps the trace's real shape, in one undo. A true
  figure 8 with two real loops is skipped and listed in a review window that
  jumps to each one for the scissors, and every repair pass ends in a summary
  you can copy or save.
- **Choose what the trace hover shows.** Hover over a trace and the pop-up
  shows object data. A new option in Series > Options > View picks which
  columns appear and in what order, for each series.
- **The scale bar can hold a fixed length in microns.** Series > Options > View
  has a sizing mode: a fixed share of the screen (the µm figure changes as you
  zoom, as before) or a fixed length in µm (the bar's width changes as you
  zoom). Each mode keeps its own value, so switching modes and back is
  lossless. When a fixed length will not fit the field legibly, the bar steps
  by whole decades and the label follows.
- **Right-click the scale bar, the section increment buttons, the B/C sliders,
  or the trace palette to hide them.** The View menu keeps every toggle, and its
  checkmarks match whichever way you use.
- **The scissors tool has a remappable shortcut.** The default is Shift+K, and
  the tool now appears in Help > Shortcuts list.
- **Smoothing has a keyboard shortcut.** Cmd+Shift+R (Ctrl+Shift+R on Windows
  and Linux) smooths the selected traces on this section. Over the object list
  the same key smooths the selected objects on every section. It is remappable
  like any other shortcut.
- **The focus-mode edit click can use a different modifier.** Help > Shortcuts
  list has a row for it. The default stays Cmd-click (Ctrl-click on Windows and
  Linux), and clearing the row turns the edit click off.
- **The Align by correlation shortcut can be changed** in Help > Shortcuts list.
- **The main window opens at 70% of the screen, and View > Reset window puts it
  back there at any time.** The first-launch size was 50% in each direction.
  Reset window also replaces the saved size and position, so a window parked
  off screen or shrunk too small to grab can be recovered without quitting.
- **Recoloring objects from the palette shows an estimate of the time
  remaining.** It appears once enough of the work has finished to calculate
  one.
- **A saved `.jser` now states which document schema wrote it.** A
  `schema_version` key leads the series object, currently `1`. It is a hint for
  tools that read `.jser` files without PyReconstruct, not a version gate: older
  builds open the file normally and drop the key on save.
- **Trace ids in keyed `.jser` rows are kept when a file opens.** A trace row
  written as a JSON object may carry its trace's `id`, and opening the file now
  keeps it instead of deriving a new one. Two traces claiming the same id, or an
  id that cannot be read, are recorded and given ids of their own rather than
  stopping the file from opening. Undo now reads sections stored this way
  correctly.
- **Saving keyed rows with ids is available behind a switch, off by default.**
  `PYRECON_JSER_KEYED_ROWS=1` makes the writer save each trace row as a keyed
  object that carries its id. Builds older than this one cannot open a file
  saved this way. With the switch off, saved files are byte-identical to
  before.

### Changed
- **Auto-merge requires selected traces by default.** The new "Only merge
  selected traces" checkbox sits beside "Automatically merge overlapping
  traces" in both tracing settings dialogs, including Series > Options > Mouse
  Tools, and starts checked. Uncheck it to include unselected traces, as in
  1.22. Both modes require overlapping closed traces with the same name, and
  separate traces remain separate. The checkbox is disabled while auto-merge is
  off and remembers its value.
- **Autoseg colors have their own Colors tab in Series > Options, with a live
  picker.** Edit swatches in place, paste several colors at once, duplicate or
  remove a selection, and preview the palette on sample labels. Changes are
  saved only with OK, and Revert and undo restore edits. The page warns when a
  change to the palette length will reassign label colors on future imports.
- **Eight default shortcuts moved off keys that collide.** Chords are named for
  macOS; on Windows and Linux read Cmd as Ctrl and Option as Alt. Palette
  increment leaves the zoom keys for Cmd+] and Cmd+[. The z-trace list leaves
  the redo chord Cmd+Shift+Z for Cmd+Option+Z. Restart leaves the refresh key
  Cmd+R for Cmd+Option+R. Options moves to the standard preferences key,
  Cmd+comma. Paste attributes moves to Cmd+Shift+V. Hide selected traces and
  Merge traces leave Cmd+H and Cmd+M, which macOS reserves for Hide and
  Minimize, for Shift+H and Shift+M. The freed chords stay unbound, and Cmd+B
  still pastes attributes until you bind it to something else. Every shortcut
  remains remappable.
- **Progress dialogs appear immediately.** Commands show progress before they
  process their first item. The section list shows progress as soon as it
  starts building, and alignment propagation reports progress while it checks
  sections, before it asks about locked sections. A finished progress dialog no
  longer reopens, and section lists keep keyboard focus.
- **Large series open faster and show progress before the file is read.** A
  series with about 99,000 traces opens in about half the time. Trace ids are
  unchanged.
- **A checkable menu item no longer closes its menu,** so a set of toggles can
  be set in one trip. Esc, clicking away, and every keyboard shortcut work as
  before.
- **The trace palette, section increment buttons, B/C sliders, and scale bar
  toggles sit directly in the View menu,** after Show z-traces, instead of
  under View > Palette > Visibility.
- **List tabs sit along the top of the list area and have close buttons.** The
  tab names the list and its X closes it, replacing the double title bar. A
  list docked alone keeps its title bar so it can still be dragged out.
- **The scale bar size previews on the field while you move the slider.**
  Series > Options > View applies the width as you drag and saves it only with
  OK. Cancel restores the stored width, and a bar pinned to a length in microns
  keeps that length.
- **Help > What's new shows the last three releases,** and its link goes to the
  release notes for every version on GitHub. The closing "and earlier releases"
  line no longer renders underlined like a broken link.
- **The Help menu's search box replaces the Search menus row.** The box shows
  Cmd+K at its right edge (Ctrl+K on Windows and Linux).
- **The "trace crosses itself" knife message recommends the scissors for figure
  8s.**
- **An import that cannot use the history check says so before it runs.** When
  the two series' logs share no opening run, the check has nothing to compare,
  and the import would go ahead as a plain merge: deleted objects can come back
  and renamed ones can land under both names. The import now names the reason,
  explains the risk, and asks whether to continue. Answering no leaves the
  series as it was.
- **The CPU usage slider stops at the worker count that is fastest.** Image to
  zarr conversion now uses at most 5 workers, because more workers ran slower
  while using more CPU. The slider keeps its full range, and its readout shows
  the worker count that will actually start, for example `100% (5 of 10
  workers)`.
- **Smaller installers.** The macOS and Windows installers are about 13 MB
  smaller to download and 18 MB smaller once installed, with nothing removed.
- **Selection redraws and per-trace geometry are faster** on sections with many
  visible traces. Length, area, centroid, and radius read the same at every
  displayed digit.
- **Each section keeps an internal columnar copy of its traces.** Nothing in
  the `.jser` changes. Saving a section on a very large series takes somewhat
  longer, and a mismatch between the copy and the traces is written to the log
  (Help > View log file) instead of stopping the save.
- **The app runs on Qt 6.9** (PySide6 6.9.3, the newest release with macOS 12
  support).
- **Dependency updates.** GitPython 3.1.62, tornado 6.5.8, and the
  documentation theme mkdocs-material 9.7.7 address reported advisories.
  Pillow, which section export uses, is now a declared dependency.

### Fixed
- **Switching sections while recording alignment propagation works again.** It
  could fail with an error instead of carrying the change to the next section.
  Propagated alignment changes can be undone.
- **Canceling the alignment dialog cancels all of it.** Renaming an alignment
  and then canceling left objects pointed at a name that no longer existed.
- **Confirming "Edit alignment..." without touching it no longer clears the
  selected objects' alignment.** The dialog now opens on the selection's current
  alignment, or blank when the selection disagrees. Choosing the blank entry on
  purpose still clears it.
- **Editing trace attributes no longer resets the fill condition.** The dialog
  opened with both fill boxes checked, and an untouched OK wrote that onto the
  trace.
- **Opening a series whose object names contain a space or a comma no longer
  drops those objects' groups, comments, curation, and hosts.** Such names are
  rewritten on open, and the rename now carries the series' records along. When
  two names differ only by a space or a comma and would become one object, the
  app lists them and asks first; declining leaves the file untouched.
- **Flags saved before flags had IDs keep the same identity on every open,** so
  importing them from another user's copy merges them instead of stacking
  duplicates.
- **The flag list's Display resolved flags turns back off and shows its
  checkmark.** It and the object list's categorical column filters also no
  longer raise an error on the first click.
- **The flag and trace lists release flags and traces a filter hides,** instead
  of holding them in memory.
- **"Duplicate object" and "Split into separate objects" no longer write traces
  into a locked object.** When the generated name belongs to a locked object,
  both stop with "Cannot modify locked objects" before anything is written.
- **The scissors tool no longer asks "unlock it?" and then ignores the
  answer.** A locked object now gets the same notice every other refused edit
  shows, and its lock is left alone.
- **Cmd+A, Cmd+D, and Cmd+Shift+I act on whichever list has focus** (Ctrl on
  Windows and Linux). Over a list they select, clear, and invert its rows; over
  the field they act on the section's traces as before.
- **Cmd+Shift+H runs Set hosts..., which it never did from a fresh install,**
  and Cmd+Shift+D runs Add to 3D scene while the object list is open (Ctrl on
  Windows and Linux).
- **Rebinding Home in the shortcuts list sticks** instead of reverting the next
  time a series opens.
- **Prompts name your platform's undo keys.** On macOS they say Cmd+Z.
- **The z-trace commands are no longer grayed out almost all the time.** They
  act on the selection, so the selection now decides whether they are
  available.
- **Accepting "install the packages this feature needs" no longer freezes or
  crashes the app.** The install runs in the background behind a busy dialog
  and targets the Python that is running the app. In an environment with no
  pip, such as one made by uv, the notice gives commands that work there. The
  packaged app explains that optional packages need a from-source install
  instead of offering an install that cannot work.
- **An opacity of 0 in the 3D scene is no longer discarded,** whether set with
  the `[` shortcut or typed into Edit attributes, and a saved scene reopens it
  at 0.
- **The scale cube keeps its edge length field when other objects are selected
  with it,** and hovering the cube shows its current size.
- **The 3D scene redraws at the right size after it moves to a screen with
  different scaling.**
- **Moving the cursor from the field to the menu bar no longer blanks the
  status readout.** The section, alignment, B/C profile, cursor coordinates,
  and closest trace stay on screen while you use the menus.
- **Resizing no longer zooms the view out.** Collapsing the lists or resizing
  the main window nudged the zoom outward a little each time.
- **Tool palette buttons are spaced correctly at startup.** A palette moved
  below its default position could open with its buttons crowded together
  until it was dragged.
- **Switching themes no longer crowds list columns.**
- **Lists no longer spawn or float tiny.** A new list opens as a tab on the
  existing list, a list dragged out to float gets a usable size, and no list
  can shrink below a readable minimum.
- **Floating lists no longer sit on top of everything.** A floated list is a
  real window with its own title bar, and a "Dock this list" button in its menu
  bar puts it back.
- **Settings behave.** Reading a setting that was never saved no longer lets one
  series overwrite the shipped default for every other series, and editing a
  returned column list no longer changes the stored value. Reset Defaults in
  Series > Options now also resets trace mode, the sampling frame grid,
  smoothing iterations, screenshot resolution, theme, and the series code
  pattern.
- **A malformed column setting in a series file says which setting is wrong
  and how to fix it,** instead of failing later inside a list. The error window
  also keeps the line breaks in a message that has them.
- **Series history is sturdier.** One unreadable row in a series' log no longer
  empties the editors list in Series > About, and a row that stops partway no
  longer takes the next good row with it. A name pasted with a line break no
  longer creates a false editor entry, and Series > Export Log History and
  Offload log history handle logs already damaged this way.
- **Saved files stay consistent from save to save.** An empty `log_set` key is
  no longer written into the `.jser`, and a two-point trace's closed flag is
  corrected in the file when it opens rather than at some later save.
- **A section whose contour list holds an empty name opens again** instead of
  crashing.
- **Setting an object's comment, curation, last user, or alignment from a
  script takes effect,** and reading `opacity_3D` returns the opacity instead
  of the 3D mode. Calling `Section.setGroupVisibility` without its optional
  argument no longer raises. None of this affected the windows and menus.
- **A full-codebase review fixed dozens of smaller bugs.** Among them: switching
  to a new series with several lists open, ImageJ ROI import and export
  (same-named traces, open polylines, point ROIs), stuck progress dialogs, a
  thin black line at the edge of the field, and memory the app never gave back
  during long sessions.

### Removed
- **The Help menu's Search menus row.** The search box at the top of the Help
  menu does the same job.
- **The View > Palette > Visibility submenu.** Its four toggles now sit directly
  in the View menu.

## [1.22.1] - 2026-08-25

### Changed
- **The "this series has multiple alignments" popup is gone.** It was written
  long ago to help users transition to working with alignments, and for
  everyone since it read as a warning about something that is not a problem.
  The Alignments menu is unchanged.

### Fixed
- **Fixed a crash on macOS 12 the first time a trace was smoothed.** The Mac
  builds picked a scipy build that needs the newer Accelerate math library,
  which only exists on macOS 13.3 and up, so on an older Mac the app started
  normally and then died with "Symbol not found: _dstevr$NEWLAPACK" as soon as
  anything called smoothing. The builds now pick the scipy that runs on macOS
  12, and the build fails if that ever regresses. The README states the
  minimum supported systems.

## [1.22.0] - 2026-08-21

### Added
- **Find any menu command by typing its name.** Help > Search menus (Ctrl+K;
  Cmd+K on macOS) searches every menu, shows where the command lives and its
  shortcut, and runs it with Enter.
- **Object colors can be changed from inside the 3D scene.** A new Object Colors
  submenu recolors the selected objects, or reverts them to the color stored in
  the series.
- **Bulk section edits now show a progress bar.** Setting thickness or
  brightness/contrast across many sections used to run for up to a minute with
  nothing on screen. The edit is no faster, but the app now says what it is
  doing while it works.

### Changed
- **Marking an object as needing curation no longer asks anything.** It assigns
  to you and says so in the status bar. Assigning to somebody else moved to its
  own row, "Needs curation (assign to)...", which keeps the dialog and
  pre-fills your name. The record now also keeps who set each status, shown as
  a tooltip on the object list's curation columns.
- **The What's-new popup no longer opens on launch unless you ask for it.**
  Turn on "Show what's new after updates" in the Help menu and release notes
  will appear once per version, the way they used to. Help > What's new? still
  opens them any time.
- **The right-click menus follow the classic organization again.** The
  reorganized menus from the recent betas move to the PyReconstruct Dev build
  while that design settles. The keyboard shortcuts, and their display fix on
  macOS, stay.
- **The update channel now comes with the build.** Series Options kept a
  Stable/Beta radio per series, but with two apps installed side by side the
  channel is a property of the app, not the series. The stable app follows
  stable releases and PyReconstruct Dev follows the beta channel. With the
  radio gone the Updates tab held one checkbox, so the tab is gone too:
  "Check for updates on startup" is now a Help item, under "Check for
  updates...", and a source install's reinstall prompt asks for the GitHub
  branch instead of reading a stored-only setting.
- **The "series in use" message now says which app has the series open.** With
  two PyReconstruct builds installed side by side, "another window" was no
  longer an answer.

### Fixed
- **Auto-merge now works the same in polygon mode as in pencil mode.** The
  auto-merge option merged whenever two or more selected closed traces shared
  the new trace's name, without ever testing whether they touched. Whether the
  pre-existing trace happened to be selected differs between the two tracing
  gestures, so a closed polygon trace often refused to merge where a pencil
  trace merged, and two selected same-name traces drawn far apart merged when
  neither should have. Finishing a closed trace now merges it with every
  same-name closed trace on the section that actually overlaps it, selected or
  not, and leaves non-overlapping ones alone, so drawing traces apart is still
  the way to keep separate traces under one name. The merged trace keeps the
  existing trace's color and tags rather than the palette's fresh copy.
- **One undo now fully reverts an auto-merged trace.** Drawing a trace and the
  merge it triggered were recorded as separate undo states, so one Ctrl+Z
  landed on the in-between state: the original trace plus the un-merged new
  one, a composite that was never on screen. The draw and its auto-merge are
  now a single undo step, so one undo restores the section exactly as it was
  before the trace was drawn and one redo brings the merged result back.
- **Tagging one trace no longer tags every other trace edited alongside it.**
  Setting tags on a selection goes through `Section.editTraceAttributes`, whose
  replace branch assigned the caller's set object itself once per trace, so all
  of them ended up holding the same `set` rather than one each. Tags are added in
  place elsewhere (`Trace.addTag` is `self.tags.add(tag)`, and the import
  conflict flagger calls `trace.tags.add(...)`), so a later single-trace tag
  appeared on the whole group. Pasting attributes aliased the clipboard trace's
  own set as well, which put the stray tag back on the clipboard. Each trace now
  gets its own copy.
- **A refused knife cut no longer puts deleted tags back on the trace.**
  `cutTrace` combined every selected trace's tags onto the first one, in place,
  before it had decided whether the cut could happen at all. When the cut was
  then refused (a self-intersecting outline, a knife click with no drag, a
  threshold that discards every piece), the message said the object was left
  unchanged, but the first trace had already absorbed the others' tags, so a
  tag just deleted from it reappeared. The tags are now combined on a copy that
  only the pieces of a completed cut are built from.
- **Fixed a crash toggling curation columns from the Lists menu.** The command
  had been broken all along; the new menu search made it reachable, and the
  first real use crashed it.
- **Keyboard shortcuts now appear in the right-click menus on macOS.** Qt hides
  shortcut text in context menus when the platform asks it to, and macOS asks by
  default. So Ctrl+H showed beside "Hide selected traces" in the menubar and
  nothing beside the same row in the field menu, which is the surface where that
  row is actually used. Every menu row the app builds now opts in, so the keys
  read the same on Windows, Linux and macOS.
- **The Beta update channel now offers a stable release when it is the newest one.**
  The Beta channel only ever looked at pre-releases, so once v1.21.0 shipped as a
  stable build and the superseded 1.21.0 betas were retired, a Beta-channel user was
  offered nothing at all: `pick_release` returned `None`, `check_for_update` reported
  `status="unknown"` with no asset, and the app showed neither an update prompt nor an
  error. Testers were silently cut off from the release everyone else had, and the
  only way out was to know, unprompted, to switch channels. The channel now offers
  whichever of the newest pre-release and the newest stable release is actually newer,
  so Beta means earlier access rather than a separate lane. The retired rolling
  developer build is still never offered on Beta, which is what the previous behavior
  was protecting.

## [1.21.3] - 2026-08-13

### Added
- **The What's new dialog has a "Don't show again" button, and the Help menu
  has a matching "Show what's new after updates" toggle to switch the popup
  back on.** The button closes the dialog and stops the startup popup for
  good, including across later updates. It suppresses only the unasked popup:
  Help > What's new stays an explicit request and always opens. The two
  controls read and write one stored preference, next to the dialog's
  once-per-version record, so they can never disagree, and the toggle rereads
  it every time the Help menu opens. While the popup is off the last-seen
  version is deliberately not advanced, so switching it back on picks the
  ordinary rules up intact: a release missed while it was off shows on the
  next launch, and a release already seen stays seen.

### Changed
- **Recoloring objects from the palette is easier to find, is no longer
  labeled as autoseg-only, and can now run over the whole series.** The
  context row "Reapply autoseg colors..." sat inside `Object attributes >` on
  the object list (and one menu deeper in the field), and its name undersold
  it: the palette assigns a stable color to any object name, with only
  unmodified `autoseg_<id>` names recovering their exact import color, so
  users without autoseg objects had no reason to try it. The row now reads
  "Reapply palette colors..." and sits at the top level of the object menus'
  settings section, directly below the `Object attributes >` submenu it left.
  A new `View > Recolor all objects from palette...` action applies the same
  recoloring to every object in the series as one undoable pass; locked
  objects are skipped rather than blocking the operation, and the
  confirmation dialog states how many objects will be recolored and how many
  locked ones will be skipped. The renamed row keeps its internal action
  name, so a stored keyboard shortcut still binds.
- **The "trace crosses itself" knife refusal now says what to try and where
  to find it.** The old dialog told the user a selected trace crosses itself
  and cannot be cut, and stopped there; users hitting it on automatically
  segmented traces had no idea the app ships a clean-up tool for the stray
  traces that segmentation leaves behind. The message
  now explains that the outline crosses over itself so the cut cannot tell
  inside from outside, confirms nothing was changed, and points at
  Series > Clean up to remove the stray traces automatic segmentation
  leaves behind, a common cause of the refusal. A test reads
  the menu path off the live menus, so renaming them fails the suite instead
  of leaving the message pointing at a menu that no longer exists.
- **The maintainer byline in the What's new dialog now sits in a footer row
  beside the "Full release notes on GitHub" link, instead of stacking above
  it.** The byline and the link are the dialog's two small-text footer items,
  and stacked one over the other they read as a single block and cost a row of
  vertical space each. The footer now puts the byline bottom-left, on two
  lines broken at the comma, and the link bottom-right of one row, below the
  scrollable notes and above the action buttons, so the provenance line is
  still on screen from the moment the dialog opens. The byline keeps its italic and the project-name link to the
  home page, and now shares the release date line's quieter secondary style:
  both lines are italic and paint in a color derived from the theme's palette,
  a step darker than the near-invisible disabled gray the date line borrowed
  before, so they read as asides that are still comfortably legible.

### Fixed
- **Fixed a crash (`AttributeError`) using undo or redo after an earlier
  undo.** When a series-wide undo and a section-only undo are both available
  and are not part of the same operation, the app compares the two to work out
  which one Ctrl+Z should take. That comparison reads a timestamp off each
  saved state, and section states were only being stamped on one of the three
  paths that put them on an undo stack, so undoing and then pressing Ctrl+Z
  again could hit a state with no timestamp at all and fail instead of undoing
  anything. Every state is now stamped when it is created and re-stamped
  whenever it moves onto a stack.
- **Fixed a crash (`KeyError`) opening the z-trace list after an alignment was
  renamed or deleted.** A z-trace or object can be pinned to a named alignment,
  but renaming or deleting that alignment rewrote every section without
  updating those pins, so they kept naming an alignment that no longer existed.
  Objects shrugged that off, because their drawing path already resets a
  missing name, while the z-trace path did not: the list computes a distance
  for every row as it is built, so one pinned z-trace made the whole list
  impossible to open, and the same pin also broke smoothing that z-trace and
  adding it to a 3D scene. Renaming an alignment now carries the pins with it,
  deleting one clears them, and a pin that names something missing falls back
  to the series alignment instead of failing. A series already carrying a
  broken pin is repaired the next time its alignments are edited.

## [1.21.2] - 2026-08-13

### Fixed
- **Fixed the color picker opening painted in the last color that was
  applied.** Setting a color painted the swatch button with a selector-less
  `background-color` style rule, and Qt style rules cascade into every
  descendant widget. The picker dialog is a child of the swatch (on purpose:
  that parenting keeps it modal and in front of the dialog that opened it), so
  reopening it showed a solid yellow, green, or purple window instead of a
  normally styled one. Reported with screenshots on Windows and macOS. The
  rule is now scoped to the swatch alone, and a swatch handed a blank color
  now clears its old color instead of keeping it.
- **Fixed the object attributes dialog opening with a gray color swatch (and
  a white picker) for objects that have a color.** The dialog was never given
  the selection's color, only its name and tags. The swatch now shows the
  selection's color, checked across every section the objects appear on:
  when all their traces agree it shows solid, and when any trace anywhere
  disagrees it shows a diagonal split, the predominant color against a blank
  half, so the discrepancy is visible while the attributes are being edited.
  The shown color is display only: confirming the dialog without using the
  picker leaves every trace's color exactly as it was, so an object whose
  colors vary cannot be accidentally repainted to the one color the swatch
  happened to show.
- **Fixed a crash (`TypeError: can only join an iterable`) when editing an
  object's attributes with the Object List open.** An attribute edit that
  renames or removes an object deletes its data before the table removes its
  row, and Qt re-queries the departing row in between, so the table was
  computing columns for an object that no longer existed: the Trace tags
  column joined the `None` that `getTags` returned for an unknown object, and
  the Flat area, Volume, and Radius columns would have failed the same way on
  rounding `None`. `getTags` now returns an empty set, and the Object List
  answers a blank row for an object whose data is already gone.

## [1.21.1] — 2026-08-07

### Added
- **A small confetti burst when you copy an error report.** Clicking **Copy
  report to clipboard** in the error window now throws a dozen small colored
  dots out of the button for about half a second, fading them out before they
  reach the edge of the window, alongside the "Copied ✓" label it already
  showed. It fires only on a copy that actually reached the clipboard, so it is
  feedback and not decoration: where the clipboard is unavailable the label
  still changes and nothing is thrown. The
  particles are ordinary child widgets of the error window, animated with Qt's
  own property animations and deleted when they land, so repeating the click
  leaves nothing behind. The log viewer's own copy button is deliberately
  untouched.

### Changed
- **The scale bar width setting moves the scale bar.** The bar is drawn at the
  longest round length that fits the width you set, and the list of lengths it
  was allowed to pick from held four values per decade: 1, 2.5, 5 and 10. The
  width setting holds 81 values. Sweeping all 81 through a real render of the
  widget, at six zoom levels from a dense view out to a whole section, only
  three or four of them drew a different bar, and as many as 51 positions in a
  row drew the same bar to the pixel. The list now carries every whole number
  from 1 to 10 plus 1.5 and 2.5, which puts 8 to 10 different bars in the same
  sweep, and every length it can print is still a number you would put in a
  figure: 3 µm, 40 µm, 250 µm. Tick marks divide each length by a count picked
  for that length rather than always by five, so a 20 µm bar reads 5, 10, 15
  instead of 4, 8, 12, 16.

  **A length prints one way now.** The same 10 µm bar printed `10 µm` or
  `10.0 µm` depending on which side of a decade the zoom happened to be on,
  because the arithmetic behind it returned a whole number in one case and a
  decimal in the other and the label was whatever that came out as. Tick labels
  carried a trailing `.0` on every value. Both go through one formatter now,
  which drops trailing zeros and does nothing else.
- **Help ▸ What's new opens on the release you are running instead of five
  releases at once.** The on-demand re-open reused the fresh-install framing,
  which lists the current version plus the four before it; on a long set of
  notes that meant the release you opened it for was the only part most readers
  reached. It now renders that release and marks the body truncated, appending
  the line that points at the full notes on GitHub, and the dialog carries that
  link of its own besides, so nothing became unreachable. The post-update
  showing is unchanged and still lists every release you missed.
- **How you close the color picker is now recorded in the log.** Every way of
  closing the picker without OK -- the Cancel button, the title-bar close, Esc --
  returns the same invalid color, so a report of "I set a color and nothing
  happened" could not be told apart from a deliberate Cancel or a misbehaving OK,
  in the app or in the log. `ColorButton.selectColor` now writes one line per
  picker interaction to the log that `Help ▸ View log file` opens: OK logs the
  color it applied; the Cancel button is named as Cancel, read from the dialog's
  own button, the one place it differs from a window close; and any other
  dismissal logs the color the picker was showing at that moment together with
  the fact that it was not applied. That showing-color is the discriminator the
  earlier trace-swatch report lacked. Behavior is unchanged -- the picker looks
  the same and a dismissal still applies nothing; only the log gains a line.

### Fixed
- **A color picked for a trace is no longer thrown away on macOS.** Clicking a
  color swatch called `QColorDialog.getColor()`, which on macOS does not open a
  Qt dialog: it opens the shared system "Colors" panel, the live-apply picker
  every other Mac app uses. Picking a color there changed nothing on screen,
  and closing the panel -- the gesture that picker invites -- returned an
  invalid color, so the choice was discarded silently and the swatch stayed
  blank. (Qt bolts an OK button onto that panel and it does work, but the panel
  opens wherever the system last left it, nowhere near the dialog that asked for
  it.) The swatch now opens Qt's own color dialog: modal, parented to the
  button, with OK inside its own window. This is the picker Windows and Linux
  already got. Nothing stored was ever wrong -- the color simply never reached
  the trace -- and it affected any color, not only the green in the report.
- **Canceling the flag list's color filter no longer filters the list to
  black.** "Filter > Color filter > Set filter..." guarded its picker with
  `if not c: return`, which never fired: `QColor` defines no `__bool__`, so a
  dismissed picker's invalid color is still truthy. Cancel therefore fell
  through and set the filter to `(0, 0, 0)`, hiding every flag that was not
  pure black -- a flag list that emptied itself on Cancel, with a filter the
  user never chose and had to find "Remove filter" to clear. This one was not
  macOS-specific; it happened everywhere, Cancel included.

- **The autoseg import-colors editor no longer discards the color you pick on
  macOS.** Series > Options > View > "Autoseg import colors" called
  `QColorDialog.getColor()` for Add and Edit, the same static behind the trace
  swatch bug: on macOS it opens the shared system "Colors" panel, and closing
  that panel returns an invalid color that was then silently dropped. Both
  call sites now open Qt's own dialog, as the trace swatch does.

  Both pickers also open on the color being edited rather than on white. A
  `QColorDialog` seeded before the native path is switched off loses its seed
  on macOS, so pressing OK without changing anything would have written white
  over the color that was already there.
- **An error that keeps happening now opens one window instead of an endless
  stream of them.** The exception hook opened an error window per occurrence,
  which is fine for a failure the user can stop provoking and a trap for one they
  cannot. An exception raised while a widget paints recurs on every repaint, and
  a repaint is not something a user can decline: the window's own event loop
  delivered the next paint event, which raised, which opened another window on
  top; and closing one exposed the widget underneath, which repainted, which
  raised again. Reported on 1.21.0 as "a neverending stream of these windows and
  I can't close them", with Task Manager the only way out. A report can no longer
  open from inside another one's window, and a fault -- identified by its type
  and the line that raised it -- opens a window once per session. A second,
  unrelated error that happens while a window is up is held back rather than
  spent: it does not stack on top, and it still gets its own window the next time
  it occurs with nothing in the way. Every occurrence is still written to the log
  file, so nothing is lost: `Help > View log file` shows the repeats, and the
  window now says so.
- **A section change that cannot read its section file no longer leaves the field
  permanently broken.** `changeSection` moved the field onto the new section
  first and read the section and its image afterwards, so for the length of that
  read the field held no section layer at all -- the move swaps it with the B
  section's, which is empty until the first section change of a session -- and a
  read that failed left it that way for good. `paintText` reads the section layer
  on every paint event, so from that point every repaint raised `AttributeError:
  'NoneType' object has no attribute 'getTrace'`, and because a window cannot be
  asked to stop repainting, the error window reopened as fast as it was closed;
  the app had to be killed from Task Manager. Reported against 1.21.0 on Windows
  after double-clicking an object in the object list, a jump that saves every
  section immediately before reading one back, where the file can still be held.
  The section and its view are now built before anything moves, so a failure
  leaves the field on the section it was already showing and the underlying error
  is reported once, in the ordinary way.
- **The maintainer line in "What's new" is now visible without scrolling.** The
  provenance line -- "An independent build of PyReconstruct, maintained by
  Dusten Hubbard." -- was appended to the end of the release-notes markdown,
  below a rule, which put it inside the scrollable notes browser. On any release
  with more than a screenful of notes, which is the normal case, a reader had to
  scroll to the very bottom to reach it, and most never did: the line naming who
  maintains this build was the one part of the dialog that reliably went unread.

  It is now its own label between the notes and the "Full release notes on
  GitHub" link, so it is on screen from the moment the dialog opens. The wording
  is unchanged, and so is the italic the markdown had given it. What has changed
  is that it is no longer dimmed: it sits at the dialog's ordinary text color
  rather than the muted one. Who maintains this build is what a lab needs in
  order to report an issue to the right person, so it is set to be read rather
  than skimmed past.

  The project name in that line links to pyreconstruct.org. Just the name is the
  link, styled the ordinary way -- blue and underlined -- while the rest of the
  sentence stays plain italic text and is not clickable. A blank line now
  separates the byline from the "Full release notes on GitHub" link below it, so
  the two no longer read as one block of small text.

  Both links in the dialog also recolor properly when the theme is switched
  from Help ▸ Theme while the dialog is open. Qt fixes a link's color when the
  text is set rather than when it is drawn, so they used to keep the old theme's
  blue until the dialog was closed and reopened -- barely visible against the
  dark background.
- **Fixed: Reset Defaults now moves the sliders in `Series ▸ Options`.** The
  dialog rebuilds itself with `use_defaults=True` when Reset Defaults is
  pressed, and an option that passes that flag to
  `series.getOption(name, use_defaults)` comes back at the shipped default.
  Three sliders did not pass it: 3D XY resolution, scale bar size and CPU
  usage. They read the stored value unconditionally, so those three stayed
  exactly where the user had left them. Six non-slider options in the same
  dialog share the same cause and are not covered here.

  Also guards `determine_cpus` against `os.cpu_count()` returning `None`, which
  Python documents as possible. The dialog does not call it; its only caller is
  the image-to-zarr conversion, which is where a `None` would otherwise raise.
- **Every slider in `Series ▸ Options` shows its value while you drag it, in the
  units the setting is actually stored in.** The sliders were a handle on a blank
  groove with no number anywhere, so the only way to find out what a setting was
  set to was to close the dialog and watch what the program did. The **CPU usage**
  slider is the one that cost someone real time: it reads as a share of the
  machine's cores, and a setting that looked like four workers ran eight, with
  nothing on screen to check it against. It now reads `50% (5 of 10 workers)`,
  resolved through the same `determine_cpus` the image-to-zarr converter calls, so
  the worker count on the label is the worker count that will start. **Scale bar
  size** reads as a percentage of the field width and **XY Resolution** in the 3D
  section as the percentage of the way from the coarsest voxel to the finest. All
  of them carry tick marks now, so the distance the handle has traveled is
  readable at a glance, and so does the **Overlap threshold** slider in the series
  import dialog, which already showed its number.

  **Opening `Series ▸ Options` no longer shrinks the scale bar by itself.** The
  width is stored from 20 to 100 but the slider ran from 0 to 100, so the dialog
  squeezed the value on the way in and squeezed it back on the way out. The
  squeeze does not round trip: 60 of the 81 values it can hold came back one
  lower than they went in, the shipped default of 25 among them, so pressing OK
  on a dialog nobody had touched made the scale bar a point narrower, every time.
  The slider carries the 20 to 100 range itself now and the squeeze is gone, so
  what you set is what is stored. The stored range, the default and the drawn
  scale bar are unchanged.
- **Exporting a section as SVG or PNG no longer nags every user to install
  missing packages.** `File ▸ Export ▸ SVG`/`PNG` renders through
  `svg_conversion.py`, which imports `svgwrite` (SVG) and `cairosvg` (PNG), but
  neither package was declared in `pyproject.toml`, `requirements.txt` or
  `uv.lock`. Every export therefore tripped the "this feature requires
  additional Python packages" prompt before it would run, and in the frozen
  installers -- where there is no pip on hand to accept that offer, and the
  packages were never bundled because they were never installed into the build
  environment -- SVG/PNG export could not proceed at all. Both packages are now
  declared and ride with the build, so SVG export works out of the box. PNG
  additionally needs a native Cairo library present on the system (`cairosvg`
  reaches it through `cairocffi`'s runtime `dlopen`, which no wheel supplies);
  `docs/DEV_UV.md` documents the per-platform requirement, and the guard in
  `mod_imports.py` was widened to report a missing native library with the exact
  remedy instead of crashing. Bundling Cairo into the frozen Windows/macOS
  installers remains a separate, still-open packaging task.
- **A "What's new" dialog that fails to reach you now says so in the log instead
  of leaving no trace at all.** `MainWindow.showWhatsNewStartup` wrapped the whole
  startup showing in a bare `except Exception: pass`, so a failure could only ever
  be noticed as an absence, with nothing anywhere to say which step declined. The
  handler still swallows everything -- a first-launch convenience must never
  disrupt a launch -- but it now writes the exception and its traceback to the log
  first, and it records the outcome when nothing failed so that "dialog shown" and
  "not due for this version" can be told apart. `Help ▸ What's new` logs its own
  failures the same way. The lines go to the log `Help ▸ View log file` already
  opens.

## [1.21.0] — 2026-08-05

### Added
- **A keyboard shortcut for "Invert selection".** The field action shipped with a
  right-click row and a working handler but with its shortcut written into the
  source as an empty string, so it had no key, no row in the shortcuts dialog,
  and no entry in `default_settings.py`. It now defaults to `Ctrl+Shift+I`
  (`Cmd+Shift+I` on macOS) and is remappable like the rest of the set, which
  makes the selection trio read `Ctrl+A` / `Ctrl+D` / `Ctrl+Shift+I`.
  `Ctrl+Shift+I` is the invert-selection key in Photoshop, Krita and Affinity
  Photo, and it is claimed by no system-global binding on Windows, macOS or
  Linux. `Ctrl+Alt+I` was the runner-up and was rejected because `Ctrl+Alt` is
  indistinguishable from `AltGr` on international keyboard layouts. A new test
  additionally asserts that no two *live* actions share a sequence, counting
  actions inside menus and not only those attached to the window, which is the
  case the existing check could not see.
- **Alignments ▸ Import alignments ▸ From another series (.jser).** Importing an
  alignment from a colleague's series was reachable only through Series ▸ Import
  series data ▸ From another series, the eight-tab whole-series merge dialog,
  while Alignments ▸ Import alignments offered only `.txt` and SWiFT. All three
  sources now sit together, with `.jser` first as the common case. The new entry
  runs the same `Series.importTransforms` the merge dialog's Alignments tab runs,
  so the calibration check and the magnification rescaling are unchanged; it just
  skips the seven tabs that are not about alignments. Each row's target name
  prefills from the source alignment's own name, since importing under the same
  name is what users mostly want.
- **`Series ▸ Clean up ▸ Find duplicates named differently...` reports one shape
  that was traced twice under two object names.** "Remove duplicate traces..."
  never finds those, and not because it checks a name: `Trace.overlaps` is purely
  geometric and never reads one. The restriction comes from the loop, which draws
  both traces out of a single `section.contours[cname]`, and contours are keyed by
  trace name, so two differently-named traces were never handed to the comparison
  at all. That is exactly what two people tracing the same structure produce. The
  new scan compares every trace on a section against every other one, decides
  overlap by the same two tests `Trace.overlaps` always used, and lists the pairs
  it finds with both names, the measured overlap and each trace's area, with
  "Go to trace" and "Go to other trace" framing the two sides of a pair in the
  field.

  It reports and does not delete. Two traces under one name are unambiguous, so
  "Remove duplicate traces..." collapses them; when the names differ, which name
  is right does not follow from the geometry, and the answer can be to rename or
  to merge rather than to delete. Locked objects are skipped by default, matching
  the pixel-dust and empty-trace scans, and nothing in the series is modified
  either way. The same-name operation is unchanged.

  Comparing across names means comparing every trace with every other, which is
  quadratic where the old loop was not, and `Trace.getOverlapRatio` rasterizes two
  polygons per comparison. Measured on the densest section of a real
  161,767-trace autoseg series (1,291 traces, 715 objects), the plain quadratic
  comparison takes 8.6 s for that one section and 2.5 s for a section of median
  density, which is about 13 minutes for the series. The shipped scan reaches the
  same answer in 0.033 s and 0.013 s by never measuring a ratio it can rule out
  first: an x-sorted sweep stops the inner loop once no remaining trace can reach
  the current one, and a ceiling derived from the two bounding boxes and the two
  areas bounds the ratio a pair could possibly reach. That takes the densest
  section from 616,059 rasterized comparisons to 2, and the cost grows with the
  number of traces rather than with its square: 20,000 traces on one section
  scan in 0.75 s.
- **Ctrl+Shift+D adds the selected objects to the 3D scene.** The action had no
  keyboard shortcut and no way to assign one, because the shortcuts dialog only
  offers rows for the actions it knows about and this one was missing from the
  list. It now has a default binding and a row in the shortcuts dialog, so it is
  remappable like every other key. Ctrl+Shift+<letter> is
  the tier the app already uses for feature actions, and the sequence was
  checked as free against all existing bindings and against the sequences macOS,
  Windows and Linux reserve.
- **`Series ▸ Clean up ▸ Find duplicates named differently...` can now remove the
  duplicate, one pair at a time, and it never picks which name goes.** The scan
  found pairs and stopped there, because which of two names is correct is a
  judgment about the data and the geometry cannot settle it. It still cannot, so
  the tool does not try: both name cells of a row are tickable and mutually
  exclusive, ticking one says "keep this name", and "Delete unselected" then
  deletes the trace under the other name in every row that was answered. A row
  left unticked is left completely alone, and the confirmation says how many rows
  that was. No rule fills a gap in, not "keep the name on more sections" and not
  "keep the larger trace", because a rule there would be the tool answering the
  one question it cannot answer.

  Removing a trace runs through the same path the pixel-dust and empty-trace
  clean-ups use, so a batch of answered rows is one undoable operation (Ctrl+Z
  restores every deleted trace) and each trace is re-found by its stored
  color-and-points signature after its section reloads, rather than by identity.
  Each deletion is logged against the object that lost a trace, on its section,
  naming the object kept.

  Locked objects keep their traces. The scan skips locked objects unless "check
  locked traces" is on, and a pair surfaced that way still cannot be resolved by
  deleting from the locked side: the refusal is in
  `Series.deleteDifferentlyNamedDuplicates` itself rather than in the scan, so
  the delete path cannot be reached for a locked object by any route. Deleting a
  trace changes quantitative data, which is what locking an object refuses;
  nothing about selection or visibility changed. The unlocked side of such a pair
  can still be deleted, since keeping a trace does not modify it.

  The choice is item check state rather than a radio button placed in the cell,
  for two reasons that are behavioral: check state travels with its row through a
  column sort, so re-sorting the table cannot shuffle answers onto the wrong
  pairs, and a widget filling a name cell would take that cell's click away from
  row selection, which is what "Go to trace" and "Go to other trace" run off. The
  generic "Delete selected" and "Delete all" of the other clean-up lists
  deliberately do not appear here: row selection is how a pair is inspected, not
  how it is answered, and "all" of a list of pairs would mean deleting both
  sides. The same-name operation, the columns, the sort order and the
  `include_locked` behavior are all unchanged.
- **The release notes now carry a maintainer byline.** The "What's new" dialog
  renders it once below the notes, set off by a rule, on every framing (an
  update, a fresh install, the Help menu re-open, and the generic fallback), and
  the GitHub release body prints it near the developer-changelog footer. The line
  reads "An independent build of PyReconstruct, maintained by Dusten Hubbard." so
  a lab that installs a build knows whose it is and reports its issues to the
  right person. It comes from a single `MAINTAINER_BYLINE` field on the notes
  builder, so the two surfaces cannot drift apart.
- **`Restore previous visibility`, a new object right-click command, undoes
  `Hide other objects` without throwing away the hides you made yourself.**
  Isolating an object hid every other object across the whole series and had no
  inverse. `Show all objects` was offered as the way back, and it unhides
  everything, so any object you had deliberately hidden before isolating came back
  visible too, silently. The new command replays the visibility recorded at the
  moment you isolated, per trace, so an object you had hidden stays hidden and
  everything else returns. It sits directly under `Hide other objects` on all
  three menus that offer the isolate -- the field's `Object ▸` submenu, the object
  list's right-click menu, and the object list's own `Selection` menu -- is grayed
  out until an isolate has left something to restore, and a single Ctrl+Z undoes it
  like any other volume-wide visibility change.

  One level only: isolating again replaces what would be restored rather than
  stacking, so "previous" always means "before the last isolate". Nothing is
  written to the `.jser` for this, so the recorded state lasts as long as the
  series stays open. Locked objects are hidden and restored like any other, since
  locking guards edits and quantification rather than visibility.

- **A keyboard shortcut for "Copy to sections...".** The action now has a
  user-configurable default of `Ctrl+Alt+C`, listed in the shortcuts dialog next
  to Copy. `Ctrl+Shift+C` was the natural sibling of `Ctrl+C` and was requested
  in review, but it is already **Toggle curation in object lists** and is
  documented as such, so the copy-to-sections key keeps the "C for copy" mnemonic
  on the otherwise unused `Ctrl+Alt` tier rather than displacing a live binding.
  The key is bound through the field only; the trace list leaves it unbound, as
  every other list menu does. A new test additionally asserts that no two actions
  in the configurable shortcut set share a default key. Qt answers such a clash
  by firing *neither* action, which is invisible until a user reports a dead
  shortcut.
- **Hover tooltips on File > Utilities, and room between a menu label and its
  shortcut.** Utilities collects niche, rarely run tools, so each entry now
  explains itself on hover to someone who has never used it; the copy was written
  against the scripts the handlers actually run rather than against the labels,
  and names the artifacts each one produces (`decode.txt`, the coded `.jser`, the
  dated `decoded-` folder). The mechanism generalizes to any menu: `newAction`
  takes an optional fifth tuple element, the tooltip, and opts the containing menu
  into `setToolTipsVisible(True)` whenever it sets one, which is required because
  `QAction.setToolTip()` alone shows nothing in a `QMenu`. Opting in only when a
  tooltip is set matters, since a `QAction`'s tooltip otherwise defaults to its
  own label and every item would sprout a tooltip repeating what it already says.
  Separately, the widest label in a menu ran into the shortcut column, measured at
  5.5 px of gap on the default macOS theme against 18.5 px of left padding. A
  `QProxyStyle` now pads the gap. A stylesheet rule was rejected on measurement:
  any `QMenu::item` rule swaps the item to the CSS box model and strips the native
  left padding with it, moving the label ink from x=18.5 to x=0.5. (#125)
- **A documentation site built from `docs/`.** A MkDocs Material configuration at
  the repository root renders the existing user guide, the uv development notes
  and a performance summary as a searchable site with a light/dark toggle,
  deployable to GitHub Pages. Additive only: the GitHub wiki and the in-app Help
  link are untouched, and no existing document moved. (#44)
- **`MainWindow` is constructible headlessly, and the menus are now verified
  through a live window.** `MainWindow.openSeries` raises three prompts to finish
  opening a series that is missing something (images not found, no series code, an
  unexpected editor), and under `QT_QPA_PLATFORM=offscreen` there is no window
  manager and no user, so each one spun a modal event loop that nothing ever
  dismissed. That is a permanent stall rather than a slow dialog, and it is why
  the window itself had never been covered. Each site was confirmed to stall on
  its own, with the other two stubbed and `faulthandler.dump_traceback_later`
  reporting where the process was parked. A `main_window` fixture now yields a
  live window over a real series, and 29 tests walk the menus it actually builds.
  The menu tests that existed read the *definition* the menu functions return and
  never ran `populateMenu`, so they could not see a menu dropped on the way to the
  widget, a row wired to a different `QAction` than the attribute that gates it,
  or a shortcut whose option lookup came back empty. (#140, #152)
- **A data-integrity check that runs after destructive operations.** The three
  worst defects found in this cycle were all silent data loss, and in all three
  the suite was green while the defect shipped: the section list deleting a file
  and then raising, the trace attributes dialog erasing tags, and the undo
  baseline being written into the bundled assets. A unit test asserts what a
  function returns, and none of the three changed what any function returned. What
  each of them broke was a property of the series. `check_series` opens a real
  series, performs destructive operations on it, and collects every violated
  invariant together rather than stopping at the first, so one failure reports
  everything that is wrong. (#143)
- **A test that a configurable shortcut reaches the action it is listed for.** A
  shortcut has to agree in three places (a default in `default_settings.py`, a row
  in the shortcuts dialog, and the third element of the action tuple that
  `newAction` turns into `QAction.setShortcut`) and only the third binds anything.
  Two disagreed, and both were user-visible: `Set hosts...` is documented in the
  dialog with `Ctrl+Shift+H` and that key has never done anything, and `Set view to
  image` accepts a rebind that is stored and then silently discarded. (#158)
- **Real-widget selection tests for the four sibling data lists.** Each of the
  trace, z-trace, flag and object lists is built as the real widget over a
  writable copy of the checked-in `class_series.jser`, a real row selection is
  made through the widget's own selection model, and `getSelected()` is asserted
  to return one de-duplicated, order-preserving entry per selected row. Per-widget
  rather than helper-only, because every list overrides `getSelected()` and maps
  rows to a different payload through a different surface, and the object list is
  the one model-backed list, a lazy `QAbstractTableModel` behind a `QTableView`. A
  regression in any of those mappings is invisible to coverage of the shared
  helper alone. (#123)

- **File ▸ Open recent series ▸ Clear recents.** The recently opened list could
  only be emptied by editing settings; it now has a menu item, separated from the
  remembered paths so it cannot be hit by a mis-click aimed at the last series.
  Clearing rebuilds the menubar so the submenu is visibly empty at once. The list
  is a computer-wide setting rather than series data, so clearing it is not
  undoable and does not mark the series modified.
- **A menubar inventory test** (`tests/test_menubar_labels.py`). The right-click
  menus have been guarded by an explicit action inventory since the frequency-first
  redesign; the menubar had no such guard. The complete tree of `main/menubar.py`
  (113 actions and 32 submenus, separators included) is now frozen by
  `attr_name`, and the File and Series menus are additionally frozen label for
  label, so a future pass has to name anything it drops, moves or renames.
- **Data clean-up menu.** A "Clean up" submenu under the Series menu groups three
  series-wide maintenance operations, each a single undoable action with a
  progress bar over the existing `enumerateSections`/`SeriesStates` path: *Remove
  duplicate traces* (same object name and geometrically coincident on the same
  section, exact points or IoU above a threshold, default 0.95; never merges
  distinct objects), *Remove pixel-dust traces* (small closed traces at or below a
  user-chosen threshold, presented in a reviewable `PixelDustDialog` before
  anything is deleted), and *Remove empty traces* (degenerate geometry only: no
  points, zero-area closed, zero-length open; after a count-stating
  confirmation). Locked objects are left untouched. `MalformedContoursDialog` is
  generalized with an overridable column/heading spec so the review dialog reuses
  its selection/navigation/delete/export behavior. (#88)
- **The pixel-dust threshold is expressed in pixels (px²)** rather than physical
  area, matching the "smaller than N pixels on its own image" mental model.
  `findPixelDustTraces` derives the physical cutoff per section from that
  section's magnification (`threshold_px * section.mag**2`), so one threshold
  adapts across sections of differing scale; each candidate carries both its pixel
  and physical area, the review dialog shows both columns, and the input defaults
  to 10 px². (#89)
- **Approved-colors editor for autoseg import.** The "Autoseg import colors" group
  in Series ▸ Options ▸ View hosts an `AutosegColorsWidget` beside the color seed:
  the palette renders as clickable swatches (each opening `QColorDialog`), with
  Add / Remove / "Reset to default" managing the list (floor of 2 colors, since
  the seed and Shuffle need ≥2 to reshuffle). Persists to the existing
  `autoseg_color_palette` option at computer-wide scope, storing `[]` while
  unchanged from the CVD-safe `DEFAULT_AUTOSEG_PALETTE` so users keep tracking the
  curated palette. The live preview, Shuffle and import all read that one option.
  (#82)
- **Shuffle control for autoseg import colors.** A "Shuffle colors" button and
  one-line caption on the zarr import overlay beside "Import Contours".
  `next_shuffle_seed()` rejects a candidate reproducing the current mapping, so a
  click always visibly changes the arrangement; the result is still a plain
  deterministic integer, so preview-equals-import and cross-section color
  stability are unchanged. The Series ▸ Options seed field is relabeled with a
  caption pointing at the button. Shuffling affects only the live preview and
  future imports. (#80)
- **"Reapply autoseg colors..."** on the object-list / object context menu pushes
  the *current* palette and seed onto selected objects, for objects imported
  before the color features baked their colors in. Adds
  `AUTOSEG_TRACE_PREFIX`, `label_id_from_name` and `palette_color_for_name` to
  `palette.py` (reproducing the exact import color for a parseable name, falling
  back to a `PYTHONHASHSEED`-independent `zlib.crc32` of the name);
  `series.reapplyAutosegColors` resolves per-object color once and rewrites
  through the normal per-section `editTraceAttributes` path over only the sections
  the objects appear on. One undoable operation, no per-object full-series scans.
  Goes through the `object_function` wrapper, so locked objects are blocked as for
  any bulk attribute edit, behind a confirm dialog. (#83)
- **"Copy to sections" reports the actual sections written.** The result message
  lists the section numbers that received the trace(s) rather than a count of
  those requested, collapsing contiguous runs to ranges ("2-5, 10") with
  singular/plural grammar, so a silently-skipped target is visible. Message
  building moves into a pure `format_copy_result` helper. (#87)
- **Menu parity actions and hoists.** "Invert selection" added to the trace,
  z-trace, section and flag list context menus via a shared
  `DataTable.invertSelection` that inverts only displayed/filtered rows (an active
  filter can never select a hidden row); "Copy row text" added to the object,
  trace and z-trace lists; the flag list's "Resolve" submenu hoisted to top-level
  "Mark resolved" / "Mark unresolved"; and a single dynamic "Edit ...
  attributes..." item at the top of the field context menu whose label and enabled
  state follow the selection through a pure `edit_selected_label()` helper driven
  by `checkActions`. (#77)
- **Zarr-label right-click actions restored.** "Import labels" and "Merge labels"
  and their handlers were commented out during the 2024 neuroglancer-importer
  handoff, not because they broke; every callee (`labelsToObjects`,
  `zarr_layer.mergeLabels`, `removeZarrLayer`, the overlay `selected_ids`) still
  resolves. Restoring also repairs the `ZarrPalette` "Import Contours" button and
  the `checkActions` label block, both of which referenced the missing
  handler/actions. `mergeLabels` now disables correctly at ≤1 selected label.
  (#77)
- **`docs/JSER_FORMAT.md`**: a normative description of the current `.jser`
  on-disk format: byte invariants, the hidden unpack directory, the top level and
  the holes in the sections array, the log's pseudo-CSV rules, every positional row
  documented index by index, the options bag and settings scoping, and the
  migration branches in `updateJSON`. Roughly 120 machine-checked `file:line`
  anchors, and a minimal example extracted from the doc itself that opens
  headless, deep-equals after save and round-trips byte-identically. Also lists
  the reader/writer divergences found while documenting. (#94)
- **`benchmarks/` measurement harness (Phase 0).** Replaces the withdrawn RAM
  figures and assumed hotspots with measurements. Cold and warm are explicit
  labeled conditions and never pooled; the harness observes which path
  `openJser` took and aborts on a mislabeled rep; loud manifest with hard-fail on
  missing files, uniform warmup, rotated checkout order, page cache pinned; guards
  verified by negative test. Corrected numbers (3 reps, medians): warm-vs-warm
  2.05× / 2.39× / 2.55× at 162k/324k/485k traces; cold-vs-cold 1.44-1.48×, of
  which roughly 20% of the cold spike is fork-attributable and 80% the shared
  JSON-parse/unpack path. Reading all 636 section files is 0.30 s (0.6%), so the
  file choreography is not I/O; JSON decode 15.7%, object construction 30.7%,
  geometry 53.0%, bounding a format change at about 28%. Ran on the largest
  available real autoseg series (407 MB, 161,767 traces) plus section-replicated
  derivatives, labeled synthetic. The original lab series were unavailable.
  (#96)
- **`uv.lock` is committed** (134 packages, resolved for Python 3.11, including
  `orjson==3.11.8`) and `uv sync` / `uv run` become the canonical developer setup
  in the README, `docs/USER_GUIDE.md`, `CONTRIBUTING.md` and `docs/DEV_UV.md`, with
  the plain-venv path demoted to an alternative and conda a parallel option.
  `uv lock --upgrade` is documented as the maintainer dep-bump flow. (#86)

- **3D scene auto-refresh toggle.** The `WindowActivate`-triggered stale-mesh
  regeneration is now gated behind a per-computer `3D_auto_refresh` option
  (default on), exposed both as a Scene-menu checkbox in the 3D window and in
  Series ▸ Options ▸ 3D. Manual refresh (Ctrl+R) is unchanged; re-enabling
  immediately refreshes accrued edits. (#64)
- **Developer update channel.** Third channel tracking the rolling build
  republished on every push to `main` (fixed tag `prerelease`). `pick_release`
  selects it by tag; freshness rides the monotonic setuptools-scm `.devN` in
  asset versions, so the reused tag can neither miss updates nor re-offer the
  installed build. (#66)

- **Copyable error reports.** The uncaught-error dialog now shows a full report
  (version, OS, Python, traceback) with a "Copy report to clipboard" button. The
  packaged app has no console, so lay users could not otherwise retrieve the
  traceback. (#58)
- **Handled errors are copyable too.** Handled failures (e.g. a save error via
  `_surfaceSaveError`) now route through the same copyable dialog via a
  `Notifier.notify_error` seam, instead of a plain message with no detail. Adds
  Help ▸ Report issues ▸ Copy diagnostic report for an on-demand version/OS
  report. (#60)
- **Log file and viewer.** stdout/stderr and the exception-hook report are teed
  to a per-user log file (size-bounded, one rotated backup). Help ▸ View log file
  (copyable, with Open log folder) and Help ▸ Open log folder surface it,
  restoring the console visibility lost when moving from the CLI launcher to the
  packaged app. (#61)

- **Isolate objects and traces.** New actions to focus on a subset while
  proofreading. "Hide Other Objects" hides every non-selected object across the
  whole series so the isolation persists as you change sections (locked objects
  are hidden too, since a lock guards edits and quantification, not visibility);
  "Show all objects" restores them; and "Hide all objects" hides everything so
  objects can be revealed a few at a time. All are undoable series-wide. "Invert
  selection" flips the object-list selection, and a matching field action flips
  the trace selection on the current section. Object actions live in the object
  list's new Selection menu, its right-click menu, and the field Object submenu;
  the trace actions live in the field Traces menu. Menu-only for now. (#51)
- **Colorblind-safe colors for imported auto-segmentations.** Traces imported
  from automatic segmentation are colored from a curated, grayscale-visible,
  colorblind-distinguishable palette, deterministically mapped from each label
  id. The live label overlay uses the same mapping, so the preview matches the
  imported traces, and the color seed is exposed as an option. (#50)
- **Copy traces to multiple sections at once.** A new "Copy to sections..."
  action places the selected trace(s) onto multiple chosen sections at the same
  field (x, y) location in one step. It sits at the top level of the field
  context menu, next to Copy (not in the Trace submenu), and is also available in
  the trace list. A picker accepts section numbers and ranges (e.g. `10-20` or
  `5, 8, 11`); each trace is re-projected through every target section's own
  transform so it lands at the identical field position regardless of that
  section's alignment, and attributes (name, color, closed, tags) are preserved.
  Traces are copied onto every chosen section, including alignment-locked ones.
  A section lock guards its transform/alignment, not its trace content. The
  source section is never modified.
- **Propagate an alignment by correlation across a range.** Align by correlation
  (`Ctrl+\`) now records its shift through the same path a manual transform uses,
  so with propagation active the correlation shift is replayed across a chosen
  section range (or as you scroll), exactly like a manual translate. With no
  propagation active, it still aligns only the current section.
- **"What's new" on demand.** A new Help ▸ What's new action reopens the
  release-notes dialog at any time, showing the recent release history (the
  running version plus the few before it). The once-per-version startup popup
  and its stored last-seen record are unchanged. (#36)
- **User-guide wiki.** The full user guide is now a GitHub wiki with a page per
  topic, surfaced from the README and reachable in-app from Help ▸ Online
  resources ▸ PyReconstruct user guide. (#34)
- **"What's new" on first launch.** On the first launch of a new version (a
  fresh install or after an update), PyReconstruct shows a dismissible "What's
  new" dialog with that version's release notes, read from the bundled
  `CHANGELOG.md` (offline-safe) with a link to the full notes on GitHub. It
  appears once per version and is modeless, so it never blocks startup.
- **Intel macOS installer.** CI now builds a native x86_64 `.dmg`
  (`PyReconstruct-<version>-macOS-x86_64.dmg`) on a `macos-15-intel` runner
  alongside the Apple Silicon arm64 build, so Intel Macs get a native installer.
  The arch-named assets are unambiguous and the in-app updater already serves
  each Mac its matching arch.
- A `pytest` test suite covering geometry/transform equivalence and the updater's
  selection, version-comparison, and checksum logic, plus a headless performance
  harness. (#2, #3)
- Reproducible fork-vs-upstream benchmarks under `benchmarks/`, with raw results,
  aggregated medians, and an equivalence report. (#1)

### Changed
- **Focus mode's edit click is Ctrl-click, where it was Shift-click.** Editing
  which object a trace belongs to while in focus mode (splitting a trace out of the
  focused object, or incorporating another object's trace into it) was Shift-click:
  `focus_edit_p` was `event.modifiers() & Qt.ShiftModifier`. Ctrl-click did nothing
  at all in focus mode, and the only Ctrl-plus-mouse binding in the field is
  Ctrl+wheel for zoom. The other half of a proofreading pass is **Merge traces**
  (`Ctrl+M`), so
  the hand had to move between two modifiers for two halves of the same job.
  Reported by a user who was doing exactly that, repeatedly.

  Qt swaps Ctrl and Meta on macOS, so this reads as `Cmd`-click there, which is
  also what `Ctrl+M` renders as: "the same key as merge" holds on both platforms. A
  physical Control+click on macOS is an operating-system secondary click that
  arrives as a right-button press and raises the field menu, so it cannot be this
  binding there.

  **Shift-click no longer performs this edit.** The modifier is fixed rather than
  configurable: a three-way ctrl/shift/both option was built and then cut before
  shipping, because three presets are not a remapping. A remapping that accepts
  whatever modifier combination you hold is scheduled for the next beta.

- **Importing an alignment onto a name already in use now asks instead of
  refusing.** The importer previously rejected any target name the series already
  had ("Alignment name already exists in current series"), which left no way to
  replace an alignment short of renaming the new one. It now lists the alignments
  that would be replaced, states that the replacement happens on every section and
  that undo will not recover the old transforms, and proceeds only if the user
  confirms. The prompt fires only when a name really is taken, so an import that
  adds new alignments is unchanged. Palettes and brightness/contrast profiles keep
  the old refuse-outright behavior; overwriting those was not asked for and they
  are not undoable either.
- **The object right-click menu is reordered so Add to 3D scene sits directly
  above the 3D ▸ submenu it belongs to.** The two were fifteen rows apart, with
  the whole visibility family, Group ▸ and Set curation ▸ between them, so the
  pair read as two unrelated entries and finding one gave no hint where the
  other was. They are now adjacent, and the rest of the menu falls into three
  sections behind them: the visibility family unchanged, then the per-object
  settings (Comment..., Duplicate object, Group ▸, Set curation ▸, Custom
  categories ▸, Object attributes ▸ and Geometry ▸) collected in one place, then
  the tail ending in Delete objects. Nothing was renamed, added or removed, and
  every action keeps the submenu it lived in. One builder backs both surfaces,
  so the object list's menu and the field menu's Object ▸ submenu change
  together.

- **Add to 3D scene is offered inside 3D ▸ as well as at the top level.**
  Hoisting it out of the submenu entirely made it harder to find, not easier:
  3D ▸ held only Remove from scene, so anyone who opened the submenu looking for
  "add" came away empty and went hunting. It now appears in both places, the way
  Edit object attributes... already does. Only the top-level copy carries the
  keyboard shortcut, because two actions sharing one sequence is an ambiguous
  binding and Qt answers an ambiguous shortcut by firing neither action.
- **Importing an alignment over one that already exists is now recorded in the
  log as an update rather than as an import.** Replacing a same-named alignment
  already worked, and `Alignments > Import alignments` already names the
  alignments about to be replaced and asks before doing it, but the log said the
  same thing either way: one `Import alignments <names> from another series`
  line, whether the names were new or were overwriting a colleague's earlier work
  on every section in the series. An alignment quietly replaced everywhere is the
  change a reader of the log most needs to find. `Series.importTransforms` now
  splits the names it was handed into those the series did not have and those it
  did, reading that split before it starts saving sections, and logs
  `Import alignments ...` and `Update alignments ...` separately. Both lines name
  the alignment as it exists in this series, so an alignment renamed on the way in
  is logged under the name it was given rather than the name it had in the other
  series; on an import that does not rename, which is the default, the line reads
  exactly as it did before.
- **Five right-click commands that exist on both the object menu and the trace
  menu now say which one they are.** `Smooth traces`, `Edit radius...`, `Edit
  shape...`, `Unhide` and `Hide` each existed twice, once per menu, with nothing
  in either label to tell them apart. The object copies walked every section the
  object appears on and changed every trace of the contour
  (`Series.smoothObject`, `Series.editObjectRadius`, `Series.editObjectShape`,
  `Series.hideObjects`); the trace copies changed the traces you had selected, on
  the section in front of you (`Section.editTraceRadius`,
  `Section.editTraceShape`, `Trace.smooth`, `Section.hideTraces`). Picking the
  wrong one on a large series meant a series-wide change where you wanted a local
  one, and the only way to tell them apart was to run one. The object copies are
  now `Smooth object`, `Edit object radius...`, `Edit object shape...`, `Unhide
  object` and `Hide object`; the trace copies are `Smooth selected traces`, `Edit
  selected radius...`, `Edit selected shape...`, `Unhide selected traces` and
  `Hide selected traces`. The commands themselves are unchanged, so anything you
  were doing still works. Only the labels moved.

- **`Show all objects` is now `Unhide all objects`, so one verb means one
  thing.** It was the only command in the object menu's visibility group that
  said "show" for what every other row calls unhiding, and it is the exact
  complement of `Hide all objects`. `Show all traces (ignore hidden)` under
  `View` keeps its verb on purpose: that one is a display mode that overrides the
  hidden flag without clearing it, so it genuinely is not an unhide. The object
  list's own `Selection` menu offers the same command and now reads the same way.

- **The object menu's `Geometry ▸` submenu is gone and its four commands are
  top-level.** `Smooth object` is promoted because smoothing is frequent and did
  not deserve a hop, and `Split into separate objects` now sits directly under
  `Duplicate object`, being a structural command rather than a trace edit. That
  left the submenu holding two items, which is not enough to earn one, so it was
  dissolved rather than renamed: with the scope in the labels there is nothing
  left for a container to describe. `Comment...` becomes `Leave object
  comment...` and closes the object-settings section, whose order is now `Object
  attributes ▸`, `Smooth object`, `Duplicate object`, `Split into separate
  objects`, `Edit object radius...`, `Edit object shape...`, `Group ▸`, `Set
  curation ▸`, `Custom categories ▸`, `Leave object comment...`. One builder
  backs both surfaces, so the object list's menu and the field menu's `Object ▸`
  submenu change together.

- **The object menu's visibility group now reads as three pairs, one per scope
  of action.** `Hide object` / `Unhide object` act on the selected object across
  the whole series; `Hide other objects` / `Restore previous visibility` isolate
  and un-isolate; `Hide all objects` / `Unhide all objects` act on everything. It
  is still one uninterrupted section in its established order, with one row added
  and none removed or moved. `Unhide other objects` is deliberately absent: after
  isolating, unhiding everything that is not selected leaves the whole series
  visible, which `Unhide all objects` already does.

- **The startup update check is now on by default, and existing installs are
  corrected once.** `update_check_on_startup` defaulted to `False`, and
  `Series.getOption` persists a default the first time it is read, so every
  machine that had ever launched the app already had `False` stored and a new
  default could never reach it. The stored value was not a choice, it was a copy
  of the old default, so `backend/settings_migrations.py` overwrites it exactly
  once and records that it has, keyed on the presence of a marker in the same
  settings scope. A user who turns the check off afterwards is never overwritten,
  the option is written before the marker so a failed write is retried rather
  than recorded as done, and nothing on that path raises. The check itself is
  unchanged: it runs only in the installed app, once per 24 hours, and swallows
  every failure. Testing it in the on state also turned up a defect worth naming:
  a timestamp dated in the future read as "checked recently" forever, silently
  disabling the check while the setting still showed as on, reachable by any
  machine that wrote the stamp before its clock synced.
- **The first-run welcome now says the app checks for updates, and that a Beta
  channel exists.** Nothing pointed anyone at either setting. The note appears
  only on the welcome framing, and only in the installed app, since a checkout
  never runs the check and the claim would be false there. The generic fallback
  body no longer opens with "Thanks for updating" on a first run.
- **The "Copy to sections" picker suggests real sections from the open series.**
  The dialog's hint and input placeholder were a fixed `10-20` / `5, 8, 11`, which
  meant nothing in a series that does not run to 20. They now show the series' own
  range plus three sections sampled from it, and the hint text is shorter. Samples
  are drawn from the sections that actually exist, so a series with gaps is never
  offered an example that the picker would then reject.
- **The lint gate now covers the bundled helper scripts, and the dev-only ones
  stop shipping.** `ruff.toml` excluded `PyReconstruct/assets` as "not on any
  import path", while `package-data` shipped `assets/**/*`: all 18 `.py` files
  under `assets/` went into every wheel and installer, and CI opened none of
  them. That is how `assets/misc/zarr_to_jser.py` reached users carrying a
  `SyntaxError` and a `C:\path\to\...` constant, and `jser_to_zarr_v2.py` still
  carries the same hardcoded placeholder. Dropping the exclusion took no code
  change: the critical-error set (`E9`, `F63`, `F7`, `F82`) already passes clean
  over the whole tree. Separately, three asset directories with no runtime
  consumer are now excluded from the wheel and the installers: `assets/misc/`
  (standalone scripts whose `tif_to_zarr` launchers still point at the `src/`
  layout retired in 2023), `assets/scripts/img/` (`mask.py` needs `colorama`,
  not a runtime dependency, so the shipped copy could never run), and
  `assets/scripts/contours_from_labels/`. They stay in the repository, stay
  linted, and keep working from a checkout through `dev/scripts/`. Everything
  the app imports or launches still ships, verified against an installed wheel.
- **`ruff check` is a blocking CI gate.** `ruff.toml` selects the critical-error
  set only (`E9`, `F63`, `F7`, `F82`: syntax errors and undefined names) and a
  `lint` job in `test.yml` enforces it. The tree passes that set clean, so the
  gate landed at zero diff and started protecting immediately. It is deliberately
  not the full default set, which reports several thousand findings on this tree,
  roughly 79% of them whitespace, unused imports and import order, and would mean
  a four-thousand-line diff across 173 files conflicting with every open branch.
  A `tests/conftest.py` and a root `Makefile` land alongside it. (#111)
- **`gitpython` bumped to 3.1.57 and `vtk` to 9.5.2, off twelve published
  advisories.** An OSV scan of all 106 resolved packages, the full transitive set
  from `uv.lock` rather than the 20 direct pins, found vulnerabilities in exactly
  these two. `gitpython==3.1.50` carried nine HIGH advisories, all of them
  command-injection or argument-injection paths through clone options, config
  section names, `expandvars()` and `git diff --output`; `vtk==9.4.2` carried
  three CVEs. (#130)
- **The test suite no longer writes to the machine's real application settings.**
  Running the suite modified the maintainer's own preferences three times in one
  night, through three separate routes: a fixture calling `QSettings.clear()` and
  rewriting `allKeys()` (on macOS `NativeFormat` is `NSUserDefaults`, and
  `allKeys()` on an app domain also returns the global domain, so the rewrite
  copied 67 system defaults into the app's plist), a test assigning `series.user`
  (whose setter addresses the machine-wide scope and overwrote the stored
  username), and every `main_window` fixture build prepending a pytest `tmp_path`
  to `recently_opened_series`. Three routes in one night is a pattern rather than
  three accidents, so the whole suite's `QSettings` are redirected at the session
  level: a rule that cannot be forgotten rather than one that has to be
  remembered. The two recent-series tests additionally get their own store, since
  `recently_opened_series` resolves to one machine-wide slot shared by every
  process on the box, which made their result a property of the machine. (#157,
  #162)
- **A missing `pytest-qt` now fails the run instead of quietly dropping the widget
  tests.** `pytest-qt` is declared in the `test` extra rather than in
  `dependencies`, and it is the only source of the session-scoped `qapp` fixture
  the real-widget tests are built on. A `.venv` synced without `--extra test`
  therefore had `pytest` but not `pytest-qt`, and both gui modules guarded
  themselves with a module-scope `pytest.importorskip("pytestqt")`, so they
  removed themselves from collection rather than failing: 4228 tests collected and
  green became 4157 collected and green, exit 0 either way. The marker is now the
  sanctioned mechanism and a guard test forbids the module-scope `importorskip`
  that hid the gap. (#145, #164)
- **The suite clears the latched keyboard modifier between tests.**
  `QApplication.keyboardModifiers()` is process-wide, so a test that leaves a
  modifier held changes what a later test sees, through state no test can inspect.
  The menu suite is green today under any file-level ordering but not under a
  test-level reordering, which is a latent flake rather than a passing suite. A
  fixture now resets the latch. (#163)
- **Stable releases are staged as drafts and pre-releases publish immediately.**
  The draft step is an asset-completeness gate that catches a matrix leg which
  failed to attach its installer. That protection matters most for a stable
  release, which reaches every user; for a beta it is friction, since testers
  should get the build without a manual publish. One global variable previously
  served both, so the correct value depended on which kind of cut was next and had
  to be flipped back afterward, which was a standing hazard. The decision is now
  computed once from the tag, in the existing classify step, so the publish and
  prune steps can no longer disagree. `STAGE_RELEASE_AS_DRAFT` survives as a
  three-state override for staging a beta deliberately. (#109)
- **The test workflow's actions moved off the Node 20 runtime, and are pinned by
  commit SHA.** GitHub annotates `actions/checkout@v4` and `astral-sh/setup-uv@v5`
  as Node 20-deprecated and force-runs them on Node 24. The annotation predates
  this cycle and is harmless today, but it becomes a hard failure the moment Node
  20 support is withdrawn. Both move to the newest floating major that declares
  `node24` natively, and every major crossed was read rather than assumed. (#119,
  #123)
- **Five documentation claims that an action cannot be undone are corrected.** The
  `WARNING: This action cannot be undone.` dialog stopped appearing on object
  attribute edits and on stamp radius and shape edits when those actions were
  given real undo states, and the warning was deleted from them in the same
  commit. The documentation was never updated, so the manual still told users that
  editing attributes or a radius was unrecoverable, and that Undo and Redo would
  not reach anything done through the object or section list. Tests now pin which
  actions really do warn, so the documentation and the code cannot drift apart
  again silently. (#134)
- **Two benchmark figures the implementation overturned are retracted in place.**
  `benchmarks/REPORT.md` is cited when performance decisions are made, and two of
  its forward-looking figures did not survive being implemented, so anyone citing
  the document was citing numbers that had inverted. The correction is by
  annotation, with the original text struck and the measurement that replaced it
  beside it, because a silently edited number teaches nobody why it was wrong. The
  `cv2.polylines` speedup is the larger of the two: the 22-26x came from a script
  drawing every trace in one call in a single color with no opacity, while the
  real draw loop varies color, pen width and opacity per trace and so needs a
  blend per trace, on which the OpenCV path measures 1814 ms against QPainter's
  155 ms. (#114)
- **The macOS thread-cap notes carry measured CPU numbers, and the thread-pin
  check xfails there.** `cv2.setNumThreads()` is a no-op under Apple's Grand
  Central Dispatch and `getNumThreads()` reports the CPU count, so the pin check
  cannot pass on macOS and no environment variable caps it either, since GCD reads
  none of the OpenMP/OpenBLAS/MKL variables the cap sets. The assertion is left
  unweakened because it is correct on Linux and Windows, and `strict=True` means
  an OpenCV build that becomes cappable turns the test red and gets the marker
  removed. The marker text originally asserted two consequences that were reasoned
  rather than measured, and both were wrong on this build; they are replaced with
  per-operation numbers taken from the shipped converter invoked exactly as the
  GUI invokes it. (#110, #112)

- **Six File/Series menu labels now name what they act on**, all user-reported as
  "a verb with no object". Renames only: no item moved, none was removed, and no
  keyboard shortcut changed (keys resolve through `series.getOption(act_name)` and
  every `attr_name` is untouched).
  - `File ▸ Reload` → **Restart PyReconstruct**. It saves, reloads every
    `PyReconstruct.modules` module and recreates the main window with the same
    series. It restarts the application, it does not reload the series. The
    shortcuts dialog already called it "Restart"; `Ctrl+R` is unchanged.
  - `File ▸ Open` → **Open series...** (it opens a `.jser`; `Ctrl+O` unchanged).
  - `File ▸ Open recent` → **Open recent series**.
  - `File ▸ Close` → **Close series**. It returns to the welcome series and stays
    in the app, which "Close" beside "Quit" did not convey.
  - `File ▸ New` → **New series**. All four rows create a series, so the submenu
    names the thing once rather than repeating it four times.
  - `Series ▸ Update curation from history` → **Restore object curation status
    from log**. It reads the series log (including entries offloaded to
    `existing_log.csv`), finds each object's most recent
    "Mark as curated" / "Mark as needs curation" entry and writes that status back
    onto objects whose stored status is missing or is still "needs curation". It
    never clears a status and never downgrades an already-curated object, so it
    recovers curation that the stored attributes have lost rather than
    recomputing it.
- **A second menu-label pass names the remaining File/Series objects, and
  File ▸ Projects becomes a catch-all.** Same rules as the pass above: renames
  only, nothing moved or removed, no keyboard shortcut changed, every label
  verified against its handler.
  - `File ▸ Export` → **Export series**. Both rows act on the open series:
    "To legacy Reconstruct (XML)..." converts it to a legacy `.ser`, and
    "To Neuroglancer (Zarr)..." writes its images over a chosen section range
    (plus any chosen object groups as labels) to a Neuroglancer-compatible
    zarr.
  - `Series ▸ Import` → **Import series data**, and its `From series...` →
    **From another series...** (the handler's own docstring: "Import from
    another series"). Both rows bring data into the open series: traces,
    z-traces, flags, attributes, alignments, palettes and
    brightness/contrast profiles from another `.jser`, or neuroglancer zarr
    labels converted to objects.
  - `File ▸ Projects` → **Utilities**: the maintainer's catch-all for the
    rarely used functions this submenu collects, and a signal for where
    future niche items go. Inside it, `Randomize images...` →
    **Randomize project...**, so the pair shares its noun with
    `De-randomize project...`: `randomize_project` acts on a project
    directory (codes its images and emits a single coded `.jser`) and
    `derandomize_project` reverses exactly that.
  - Housekeeping made visible by the menubar inventory test: the Alignments
    import submenu's internal `attr_name` is now `importalignmentsmenu` (it
    shared `importmenu` with Series ▸ Import, so the second `setattr`
    overwrote the first; nothing read it). Menubar `attr_name`s are now
    asserted unique.
- **Brightness and contrast are exempt from the section lock.** The lock exists
  to protect *alignment*, not image display, and that is what it actually
  gates: every `align_locked` check in the field widget is a transform
  operation (`changeTform`, `translateTform`, `affineAlign`, `corrAlign`,
  `quickAlign`, `propagateTo`, and propagate-on-section-change). The section
  table, however, refused `setBC` / `matchBC` / `optimizeBC` on a locked
  section, which made the lock mean "read-only section", something it already
  was not, since the same lock permits copying traces onto a locked section
  (`test_copy_traces_to_sections.py`: *"a lock protects the transform, not
  trace content"*) and the field's own `setBrightness` / `setContrast`
  shortcuts have never checked it. The two paths therefore disagreed about the
  same edit and the table was the anomaly; its three lock checks are removed,
  with the reasoning recorded on `setBC`. Deliberately narrow:
  `editThickness`, `editSrc`, `modifyAllSrc` and `reorderSections` keep their
  lock checks, no transform path is touched, and two guard tests assert the
  exemption did not widen to thickness or to the transform. (#113)

- **Right-click menus are reorganized frequency-first: the everyday actions are
  now one click, not two.** All seven right-click surfaces (2D field, zarr label,
  and the object / trace / z-trace / section / flag lists) follow one shape:
  the action(s) you almost always came for at the top with their shortcuts on
  display, everyday groups next, named submenus for the long tail, table
  utilities second-from-bottom, destructive last. Specifically: the field menu's
  top strip is the four shortcut-bearing trace actions (Edit / Merge / Merge
  attributes only / Hide), hoisted out of `Trace >`; the object menu's
  `Visibility >` submenu is dissolved to a flat top-level group and
  `Comment...`, `Duplicate object`, `Add to 3D scene` and `Group >` are hoisted
  to top level; every list menu now leads with a domain action instead of
  `Invert selection`, which moves to the shared bottom utility slot beside
  `Copy <entity> values`. **No action was removed, renamed, or unbound.** All
  112 inventoried actions remain reachable and every keyboard shortcut keeps its
  key (shortcuts are keyed to internal action names, which are unchanged). The
  only label change is `Add to scene` → `Add to 3D scene`, which needs the noun
  now that it sits at top level rather than inside `3D >`.
- **The object menu's "Remove all tags" is filed honestly.** Tags are
  trace-level, so on an object menu this action strips tags from every trace of
  the selected objects, series-wide. That is a bulk trace operation, not an
  object attribute and not geometry (its old home). It now sits in its own
  group above `Delete objects`.
- **The trace list gains `Find > Find in field`**, mirroring what double-clicking
  a row already does, for discoverability.
- **Saved `.jser` files are minified again, so saves are faster and files are
  smaller.** The structural pretty-printing introduced in #102 was kept on the
  assumption it was nearly free. Measured, it was not: on a 391 MB series it cost
  **+11% of save time** and **about 27% more transient memory in the save path**
  (an extra ~411 MB, about one additional copy of the document), for +0.65% of
  file size. Whole-process peak memory was unchanged, which is why the cost went
  unnoticed. Minified is now the default, reversing that part of #102:
  `saveJser` on the same 391 MB series goes **7.064 s → 6.333 s (−10.3%)** and
  **393,372,829 → 390,846,078 bytes (−0.64%)**, with save-path transient memory
  **1,922 MB → 1,511 MB (−21%)**. Smaller series shrink proportionally more
  (−3.4% on the 560 KB fixture, −2.1% on a 4.7 MB hand-traced series).
- **Canonical ordering is unchanged and still always applied.** It is the half of
  #102 that earns its place: it costs **0 bytes** and no measurable time, and it
  is what makes two saves of the same series byte-identical across processes.
  There is deliberately no way to turn it off.
- **If you were relying on the readable format, opt back in** by setting
  `PYRECON_JSER_PRETTY=1`; otherwise files that had become line-structured will
  revert to a single line on the next save. The pretty form is unchanged and
  still worth it for reading a diff: a one-trace edit on a 781 MB series is 669
  bytes of `diff` output pretty versus the whole file twice minified. The variable
  is now read on **every** write instead of once at start-up, so it can be
  changed in a running session. It replaces `PYRECON_JSER_MINIFY`, which is gone;
  the behavior that variable selected is now the default. Both forms are the
  same JSON document and the reader accepts either, so this is
  backward-compatible in both directions.
- **Menu labels normalized** across the context menus, menubar, list menus and
  the shortcuts dialog: sentence-case intrusions fixed, Unicode `…` → ASCII
  `...` with `...` added to nine dialog-opening actions and removed from two that
  open none, a terminology verb table applied (Edit / Set values / Duplicate /
  Clear status / Delete `<thing>`), and scope stated in the label where two
  actions collided ("(this section)" vs "(entire series)"). No `attr_name`,
  option key or handler changed. (#75)
- **Object menu restructured and View toggles made checkable.** The "Operations"
  grab-bag is dissolved into "Visibility" and "Geometry" with every action
  preserved; Lock/Unlock gets a single home in Attributes and the duplicate pair
  is removed; "Export meshes" → "Export mesh as"; and the duplicate "Set
  columns..." is removed from the object-list List menu. The five "Toggle X" View
  items (Focus mode, Hide trace layer, Show all traces (ignore hidden), Hide
  image, Section blend) become checkable items named for their state, keeping
  their user-configurable shortcuts via a new `(series, "checkbox")` kbd form in
  `newAction`; checked state resyncs from live field state in `checkActions`, and
  since `setChecked` emits `toggled` while handlers are on `triggered`, the
  resync never re-fires a handler. (#76)
- **List copy actions renamed** from "Copy row text" to "Copy `<entity>` values"
  across the object, trace, z-trace, section and flag lists. The copy is
  tab-separated cell values with no header line. The object-menu submenu title
  reverts to "Object attributes" to differentiate it from trace attributes.
  Labels only; `attr_names`, shortcuts, handlers and copy behavior unchanged.
  (#78, #79)
- **"Check series histories" now defaults to on** in the import dialog. With it
  off, the import resurrects deleted objects and duplicates renamed ones; with it
  on, deletions and renames propagate and disagreements are flagged. Since #101
  closed the loss paths that made the on-position unsafe, on is now the correct
  default on both axes. Visible consequence: conflicts that were previously
  resolved silently are now flagged, including new `import-removed_<object>`
  flags. Two tests specifically guard that a merge where both logs and the traces
  agree still produces no new flags. (#101)
- **Performance: anchor-point detection vectorized and QPoint construction
  batched.** `isAnchorPoint` becomes a lazily built, per-`Grid` cached anchor mask
  via `cv2.filter2D`, and `getAnchorTrace` a mask lookup plus boolean index; the
  scalar `isAnchorPoint` is retained byte-for-byte as the test oracle, since it
  raises `IndexError` past the last row/col where a mask lookup would silently
  answer. Exact array equality over 96 randomized grids, 60 `getExterior` runs and
  30 far-edge trials, zero mismatches. Lasso sweep on `shapes2` **13.67 s → 1.00 s
  (13.7×)**; `getAnchorTrace` alone 60-90×. Separately, per-point QPoint
  conversion is replaced by `list(starmap(QPoint, pix_pts.tolist()))` (PySide6
  exposes no bulk QPolygon constructor), which is pixel-identical by construction
  and confirmed by golden buffers over 11 shapes × 5 draw modes with 0 differing
  pixels; dense autoseg full frames **13.16 s → 8.27 s (1.59×)**, incremental
  frames 1.17×. The `cv2.polylines` rasterizer swap was **stopped** and pinned by
  a test: the field never enables QPainter antialiasing, so 1102 of 1475 lit
  outline pixels differ (max channel delta 255), and per-trace opacity needs a
  blend per trace at 1814 ms against QPainter's 155 ms. (#97)
- **Performance: Feret computed on demand.** `TraceData` no longer retains the
  transformed point array for deferred Feret; it is computed from the live
  `Section` at read time. Bit-exact against the stash path over 293 fixture traces
  and 192 degenerate cases, with `exportTracesCSV` byte-identical on all three
  fixtures. Retained bytes per closed `TraceData` become a constant 392 B at every
  point count (was 648 B at 4 points rising to 16,520 B at 500): on 20k traces ×
  64 points, **30.73 → 7.69 MB (−75%)**; on `class_series`, 3291 → 393 B per trace
  (−88%). A Feret read recomputes and is nonetheless 17-35% faster, because the
  old read paid NumPy-scalar to Python-float extraction per point. `exportAll` now
  calls `saveAllData()` first so Feret columns cannot describe older geometry than
  the rest of their row. (#98)
- **`datatypes`/`constants` import graph is now Qt-free**, verified by subprocess
  tests that run with `QT_QPA_PLATFORM` unset and every PySide6 import raising (a
  real `.jser` opens, loads a section and maps traces both directions with zero
  PySide6 in `sys.modules`). `transform.py` replaces `QTransform` with plain-float
  affine math; `getQTransform`/`fromQTransform` remain as the only Qt adapters,
  lazily imported, and a `Transform` no longer holds a Qt object (pickle/deepcopy
  round-trips tested). The old implementation is kept as a test oracle and compared
  bitwise via `struct.pack` (1 ULP or a signed zero fails): zero mismatches across
  12 matrix-type fixtures, 550 random transforms, 3,600 composition pairs and
  25k-point arrays both directions. One characterized divergence: `QTransform`
  classifies matrices with a 1e-12 fuzz and drops terms below it where the pure
  affine keeps them; a test proves with exact rational arithmetic that the new
  result is the correctly-rounded one, and since `mapPointsArray` already used the
  general formula, this makes `map()` and `mapPointsArray()` agree rather than
  disagree. Performance at parity or better on every operation (`inverted` 3.1×,
  `compose` 3.4×). (#93)
- **Dead grid cut code deleted; 3D transform mapping vectorized.** 100 lines of
  dead knife/cut machinery removed from `grid.py` after independently re-verifying
  the finding, with live `getExterior`/`mergeTraces`/`cutTraces` outputs
  byte-identical across 602 golden cases. `objects_3D.py` Surface/Contours
  per-point `tform.map` loops are batched via `mapPointsArray` (1.4× on the meshing
  path; full `generateVolumes` output SHA-identical across 3 series × 3 modes);
  `Ztrace3D` deliberately stays scalar with the invariant lookup hoisted, since
  per-point tforms and 1-point-per-section fixtures put it 18× below the
  vectorization crossover. 220 equivalence tests written against the scalar path
  before switching, mutation-checked. (#92)
- **Source-install docs state Python 3.11 up front** and recommend uv (which
  auto-downloads 3.11), with plain venv as the alternative, in the README,
  `docs/USER_GUIDE.md` and `CONTRIBUTING.md`. `pip install -e .` fails on a
  Python 3.14 interpreter because the project pins `>=3.11,<3.12`, and the
  requirement was previously stated after the venv step. (#85)
- **CI installs via `astral-sh/setup-uv` + `uv sync --frozen`** and runs pytest
  under `uv run --frozen`, for reproducibility against the committed lock. (#86)
- **Absolute local paths removed from bundled series assets.** Four bundled series
  assets stored a `src_dir` copied verbatim from the machine of the developer who
  made them, including their account name and desktop layout; the same kind of
  path appears in two standalone `assets/misc` scripts where it is a user-entered
  placeholder. These are dev-only test fixtures plus the shipped welcome series,
  and the images those paths refer to are not distributed, so the value serves no
  purpose. `""` is already the supported state: it is the `getEmptyDict()`
  default, it is what `updateJSON` backfills when the key is absent, and
  `create_ng_zarr/utils.py` already substitutes it before hashing because the value
  differs between users. An empty `src_dir` degrades rather than raising (the
  image layer sets `image_found = False` and the window offers to locate the
  images), and the welcome series never used the stored value, since
  `get_welcome_setup()` reassigns it at runtime. (#100)

- **Update-channel labels renamed for clarity**: "Release" → "Stable
  (recommended)", "Pre-release" → "Beta (early features, may be unstable)";
  docs and the rolling-release title synced. Underlying channel values are
  unchanged. (#65)
- **Beta channel now explicitly excludes the rolling build** by tag
  (previously excluded only by ordering), so it can never shadow a curated
  pre-release. Legacy channel values (`stable`/`edge`) still map correctly. (#66)
- **Rolling main builds re-enabled** in CI to supply the Developer channel;
  paused since 2026-06-29, the original conflict with the pre-release channel
  no longer applies. (#67)

- **Default scaled-Zarr name and location.** "Convert to scaled Zarr" now
  defaults to `<series>.zarr` beside the source image directory (was
  `_images.zarr`); the file filter is loosened so a user-chosen name still works.
  (#57)
- **Linux release asset** is named with the normalized PEP 440 version, matching
  the macOS and Windows assets. (#56)

- **Large-series performance.** Rewrote the per-trace geometry build and the
  affine point mapping that dominate opening and refreshing a series, with no
  change to the `.jser` format or data model. Open and refresh are **3–4× faster**
  across real autoseg series from 6 MB to 1.4 GB (up to ~4.2×); the geometry is
  verified equivalent to the previous implementation: section/object/trace counts
  match exactly and summed area/length/radius are identical on seven of the eight
  benchmark series (the largest differs by ~1e-11 relative on summed radius, from
  floating-point summation order). The work
  vectorizes `traceGeometry` into a single NumPy pass, defers the Feret-diameter
  convex hull until it is read, maps trace points straight to NumPy arrays, and
  uses [orjson](https://github.com/ijl/orjson) on the JSON load/save paths (with a
  stdlib fallback). Series-wide object operations are scoped to the sections that
  actually contain the targeted objects. (#1)
- **In-app updater polish.** The update check now runs off the GUI thread; a new
  update dialog shows the version, channel, download size, and release notes, then
  downloads and checksum-verifies the installer inline with a progress bar. Added
  an opt-in background check on startup (frozen builds, gated to once per 24 h),
  off by default. (#3)
- **Headless-capable data model (internal, behavior-preserving).** The internal
  `Series` no longer imports anything from the Qt/GUI layer. Its option storage,
  progress reporting, and user notifications now go through small injectable seams
  (`SettingsStore`, `ProgressReporter`, `Notifier`), each with a Qt-backed default
  adapter and a pure-Python one for headless use and tests. GUI callers get
  identical settings, progress, and notification behavior. (#30, #31, #33, #35)
- **In-app links point at this fork.** The Help ▸ Report issues links, the
  "PyReconstruct source code" menu link, and the user-guide link now open this
  fork's repository and wiki instead of the upstream SynapseWeb repo and the lab
  wiki. Upstream provenance and credit in the README, About dialog, and
  CONTRIBUTING are unchanged. (#34)
- **README header.** The README now leads with the social-preview card. (#29)
- **De-staled docs.** The README, user guide, and contributing guide were updated
  to reflect current reality (the Linux installer, the shipped Intel build, the
  Pre-release channel, and silent username resolution).
- Documented the Align-by-correlation propagation workflow in the user guide and
  wiki. (#39)
- Renamed the updater channels to **Release** and **Pre-release (experimental)**.

### Fixed
- **Renaming a trace or an object *into* a locked object is now refused.** Every
  lock check in the field read the objects the selection is in right now, and
  none of them looked at the name being assigned, so a rename had one object
  guarded and the other not. Selecting an unlocked object's trace and giving it
  a locked object's name passed each check on the way through, since the source
  was unlocked and that was all anyone asked, and it landed a new trace inside
  the locked object. Four commands could do it: the trace attributes dialog,
  "Paste attributes" (copy is deliberately allowed on a locked object, so its
  trace can sit on the clipboard with nothing refusing it upstream), the object
  list's "Edit attributes...", and focus mode's split when an object already
  named `<obj>_split` happens to be locked. The object list's was the widest: it
  walks every section the selected object appears on, so it merged a whole
  object into the locked one rather than one trace on one section.

  All four now check the destination and stop with the same "Cannot modify
  locked objects" message the field already shows for a refused edit, rather
  than doing nothing quietly. The check reads the destination name and nothing
  else, which keeps it inside what locking means: it guards quantitative data
  (traces added, deleted or modified) and never selection, color or visibility.
  Adding traces to an object is a change to that object's data, so it belongs
  under the lock; renaming between two unlocked objects is untouched and still
  works, locked bystanders elsewhere in the series included. "Merge attributes
  only" needed no change and got none, because it renames the selection onto one
  of its own traces, so its destination was always an object the existing check
  had already cleared.

- **Splitting an object no longer leaves stale provenance under its old name.**
  A split moves every trace onto new names, so the source object ends up with
  nothing on any section, and the save that follows correctly clears its group
  membership, its attributes and its host entry. The log written immediately
  afterwards then re-created the attributes entry, stamping `last_user` on an
  object that no longer existed. That entry is written into the `.jser`, so it
  outlived the session, gained one key per split, and re-attached the old
  object's provenance to anything later given that name. The stamp is now
  dropped when the split empties the source. Moving the log earlier instead
  would have lost the split event itself, because the delete log the save emits
  discards every earlier log for that name.
- **Closing a modified series without a person present no longer stalls or
  discards work.** The prompts asking whether to save before exiting, and
  whether to reopen a recovered series, wait for an answer that never comes when
  nothing is driving the window by hand. Both now answer for themselves, and
  both answer the way that cannot lose anything: the exit prompt saves, because
  declining deletes the hidden working directory holding every unsaved edit and
  canceling stops the close entirely, and the recovery prompt opens the
  recovered series, because declining deletes it.
- **Importing transforms adds the new alignment to the alignment menu.** Both
  `Alignments > Import alignments` entries, `From .txt file...` and
  `From SWiFT project...`, create an alignment and make it the current one, and
  neither rebuilt the menus afterwards. The created alignment was missing from the
  field's "Series alignment" submenu, which went on showing the previous alignment
  as the checked one. The current alignment then had no menu action of its own, and
  `changeAlignment` looks one up by name for the alignment it is leaving, so the
  next alignment switch by either route (the submenu, or "Edit alignments...")
  raised `AttributeError` and put up an error report instead of switching. Both
  imports now rebuild the context menus, and only when the set of alignment names
  actually changed.
- **Importing alignments from another series is now undoable.** The Alignments tab
  of Series > Import series data > From another series rewrites `section.tforms`
  on every section in the series, and there was no way back: `importTransforms`
  took a `series_states` argument, the caller passed one, and the method never
  forwarded it to `enumerateSections`, so no undo state was recorded anywhere. It
  now records the same unbreakable series-wide state the `.txt` importer and
  `Series.modifyAlignments` already record, so one undo restores every section's
  previous transforms, and a redo re-applies the import. The state is deliberately
  unbreakable: a per-section undo would leave the imported alignment on some
  sections and not others, which `Series.alignments` rejects as corrupt. Measured
  on the 198-section `class_series` fixture, recording the states costs about
  20 ms on top of a 60 ms import.
- **Renaming or deleting a brightness/contrast profile is now undoable.** `Series >
  Brightness/contrast profiles...` rewrites `section.bc_profiles` on every section
  in the series, and there was no way back. `MainWindow.changeBCProfiles` passed
  the undo states to `Series.modifyBCProfiles`, which had no such parameter, so the
  object bound to `log_event` instead: truthy, so nothing raised, logging happened
  by accident, and no undo state was recorded. One undo now restores every
  section's profiles and the profile the series was displaying, and a redo
  re-applies the change. Brightness and contrast adjustments themselves are still
  not undoable, deliberately: the profiles are stored on the series undo state
  rather than in `FieldState`, so an unrelated undo cannot revert a slider nudge.
  Measured on the 198-section `class_series` fixture, recording the states costs
  about 26 ms on top of a 67 ms rename.
- **Renaming or deleting the brightness/contrast profile currently on screen no
  longer raises.** `Series > Brightness/contrast profiles...` rewrote every
  section's profiles and then reloaded the field before switching profiles, so a
  rename left `series.bc_profile` naming a key that no longer existed.
  `Section.brightness` indexes `bc_profiles` by that name and the reload reads it
  through the brightness/contrast palette, giving `KeyError: '<old name>'` on the
  forward path, with no undo involved. The displayed profile now follows the
  rename, and deleting it falls back to `default`.
- **Dragging traces in the field and changing section before letting go no
  longer looks like it deleted them.** A pointer drag hides the traces it is
  carrying in their section's `temp_hide` list and draws them under the cursor
  instead, and only the release that ends the gesture puts them back. The scroll
  wheel pages sections, so the button can be held while the field moves to
  another section, and nothing tied the two ends of the gesture to one section:
  the release cleared `temp_hide` on the section then on screen rather than the
  one the traces came off, and translated that section's selection, which
  `changeSection` had just emptied. The drop therefore moved nothing and said
  nothing, and the traces stayed hidden on the section they came from. A
  temp-hidden trace is also left out of `traces_in_view`, which is what hit
  testing reads, so on paging back they were invisible and unclickable until that
  section was reloaded. Nothing was ever lost on disk, because `temp_hide` is not
  saved. The drag now ends when the field changes under it, the traces reappear
  where they started, and the field says so instead of going quiet.
- **The 2D field selects a locked object's traces again.** Clicking one did
  nothing, "Select all traces" passed it over, "Invert selection" left it out and
  "Find in field" framed it without selecting it, while the object list selected
  locked rows freely. Locking an object prevents mutations that change
  quantitative data (traces added, deleted or modified) and nothing else, so
  refusing selection was too wide, and the two invert commands answered the same
  question two different ways. `Section.addSelectedTrace` dropped the trace, and
  `findTrace` and `pointerRelease` each carried a second copy of the check around
  their own selection. Those refusals used to be the only thing standing between
  a locked object and cut, paste attributes, the arrow-key translate, the knife,
  a pointer drag and the focus-mode split; every one of those now refuses through
  a lock check of its own (`refuseLockedTraces`), so dropping the selection
  refusal gives up no protection. Hiding, unhiding, copying, zooming to and
  adding to the 3D scene work on a locked object's traces from the field as well.
- **A deleted section no longer comes back the next time the series is opened.**
  Deleting a section, saving, and reopening could put the section back, with the
  z-trace points that used to cross it still gone and a "Delete section" line
  still in the log. Nothing reported an error at any point, so the first sign was
  a section reappearing in the section list some time later, and deleting it a
  second time did the same thing again. If the section deleted was the
  highest-numbered one, every save from then on failed instead, with a crash
  report and a progress dialog that would not go away, until the series was
  closed and reopened.

  The .jser writer built its list of sections from the files it found in the
  series' hidden working directory rather than from the series' own index of
  sections, and never compared the two. `Series.deleteSections` removes both the
  file and the index entry, but the 2D field is still holding the deleted
  section, and every save writes that held section's file back out, including the
  save the delete itself performs while rebuilding the lists. The file therefore
  returned while the index entry stayed gone, and the writer believed the file.
  For the highest-numbered section the returning file's number was past the end
  of the sections array, which raised `IndexError` out of the save; only
  `OSError` was handled, so the save crashed rather than reporting a failure, and
  since nothing removed the file, the next save raised in the same place.

  The writer now reads exactly the sections the index names, so a section file
  the series no longer lists cannot reach the .jser, and `Section.save` declines
  to write a section the series has deleted, so the stale file is not created in
  the first place. That second part also matters after a crash, because the
  unsaved-work recovery scan reads the same directory and has no index to check
  it against.

- **A save that would drop a section now refuses instead, and says which
  section.** The reverse disagreement, a section the series lists whose working
  file has gone missing or become unreadable, used to write that section into the
  .jser as `null`, report the save as successful, and replace the previous .jser
  with one short a section. Because the save is atomic, delivery of the
  incomplete file was reliable and the last good copy was gone. The missing
  section cannot be recovered from the working directory in either case, so the
  .jser already on disk is the only copy of it that is left; the save now stops
  before writing anything and names the sections and the directory involved.
  Deleting every section in a series refuses on the same grounds: a .jser with no
  sections is one PyReconstruct declines to open.
- **The knife no longer deletes the object when the cut cannot be made.**
  `cutTrace` deleted the selected traces and only then recreated one trace per
  returned piece, so a cut that returned nothing left the object gone, put
  nothing in its place, showed no message and reported success. Two paths reach
  that state: `cut_closed_traces` dropped any trace whose outline crosses itself,
  which freehand tracing produces routinely, and a "% original trace" threshold
  high enough to discard every piece threw away the cut's own output. Both are
  now decided before anything is committed. A trace that crosses itself is
  refused with a message naming the reason, a cut that comes back empty is
  refused outright, and a knife click with no drag behind it leaves the section
  untouched rather than deleting and recreating the selection.

- **A second mouse button part way through a cut no longer abandons it.** A
  drawing tablet's barrel button, or any stray press while the pen was down, fell
  through `mousePressEvent`'s "favor right click" branch, which clears the stroke
  drawn so far and drops the left-click state the knife commits on, and then
  opened the field context menu over the object being cut. The stroke was lost
  and a menu nobody asked for stood under a still-moving pen, one release away
  from "Delete selected". A cut in progress now owns the gesture and the press is
  ignored, the way a line trace in progress already suppresses that menu. Clear
  **Ignore the other mouse buttons** in the knife's right-click dialog, or in
  `Series ▸ Options... ▸ Knife`, to get the older behavior back.
- **Duplicate detection finds duplicate open traces.** Reported by a
  lab whose cfa traces are about 98% open lines: a pair measuring 0.2581 and
  0.25894 in length, 0.33% apart and an obvious duplicate by eye, was not flagged
  at a 95% overlap threshold, and the pairs the scan did report were nearly all
  closed traces. Both `Series ▸ Clean up ▸ Remove duplicate traces...` and
  `Series ▸ Clean up ▸ Find duplicates named differently...` were affected, as was
  the duplicate check that runs when one series is imported into another.

  `Trace.getOverlapRatio` measured overlap by rasterizing both traces with
  `skimage.draw.polygon` and dividing the intersection by the union. That
  function implicitly closes the point list, so for an open trace the region
  being filled is the sliver between the polyline and the straight chord from its
  last point back to its first. The shape of that sliver is governed by the
  trace's own wiggle rather than by where the curve lies, and two independent
  tracings of one structure have independent wiggle, so their slivers disagree
  even when the curves sit on top of each other. A near-straight profile is the
  worst case, because the chord runs close to the line and the sliver is almost
  entirely noise: two such profiles 0.08% apart in length measured an overlap of
  0.19. Lowering the threshold was not an available fix, since 0.19 would need a
  threshold near 15%, which would call every trace on the section a duplicate of
  its neighbors.

  Open traces are now compared curve to curve instead. Both polylines are
  resampled at even spacing along their arc length, each sample is measured
  against the other trace's line segments rather than against its points, and the
  result is the smaller of the two directions: the fraction of one trace lying
  within tolerance of the other, and the fraction of the other lying within
  tolerance of the one. Taking the smaller keeps it symmetric and conservative,
  so a short trace running along part of a long one scores about the ratio of
  their lengths and is not called a duplicate of it. Because segments are
  measured and not points, how densely each trace was clicked no longer changes
  the answer, and a trace redrawn from end to start reads as the duplicate it is.
  The tolerance is 2% of the shorter trace's length, bounded at both ends by an
  absolute distance in image pixels: never less than one pixel, never more than
  five. The fraction has the right shape, since a longer structure is clicked
  more coarsely and two tracings of it disagree by more, but on its own it goes
  wrong at both ends. On the reported series the shortest genuine duplicate pair
  is a 29 pixel line whose two tracings differ by 0.72 of a pixel, and 2% of 29
  pixels is 0.58, so the pair was missed; the longest traces run to 6,846 pixels,
  where 2% is 137 pixels and two unrelated structures ten pixels apart would have
  been called the same one. Five pixels is the distance PyReconstruct already
  treats as the same point when it compares two traces point by point.

  The result is still a ratio from 0 to 1, so the **Overlap threshold** each of
  these operations asks for keeps its scale and its direction, and a setting that
  worked before still works. What it means for an open pair has changed, though,
  and the tooltips now say so: it is no longer an area shared over an area
  covered, and a threshold of 1.0 no longer implies the two traces have identical
  points. For an open pair, 1.0 means the two lines stay within a few image
  pixels of each other from end to end.

  The curve comparison is confined to the operations that ask whether two traces
  are the same trace. Importing one series into another also asks a different
  question in two places, whether two traces overlap at all, and uses the answer
  to work out which of a colleague's traces are independent work rather than
  another version of something already there. That question keeps the measure it
  has always used, so those decisions come out exactly as they did before.

  Closed traces keep the area comparison unchanged, which is the right measure
  for them, and a pair with one open and one closed trace was never compared at
  all. The cross-name scan needed a second change to benefit: it skips pairs
  whose overlap cannot reach the threshold, using a ceiling derived from the two
  areas, and for an open trace that area is the same meaningless sliver. The
  reported pair ceilinged at 0.63 and was discarded before any overlap was
  measured, so open pairs are now exempt from that test. They cost less to
  measure than closed ones rather than more, because comparing curves is several
  times cheaper than rasterizing two polygons: on a 440-trace section of open
  profiles carrying 40 duplicate pairs, the scan found 6 of them in 0.064 s
  before and all 40 in 0.023 s after.

- **Undoing an alignment change no longer leaves the alignment it removed in the
  right-click menu.** The field's "Series alignment" submenu is built once from
  the series' alignment names, and a series-wide undo or redo reloaded the field
  and the lists without rebuilding it. After undoing an "Edit alignments..."
  change that created an alignment, the submenu still offered the created name.
  Selecting it set the series to an alignment the sections no longer carry, and
  the resulting `KeyError` came from `Section.tform` inside `paintEvent`, so the
  window repainted and raised it again without end. The series-wide undo now
  rebuilds the context menus, and only when the set of alignment names actually
  changed.
- **A locked object's traces could be cut, moved, renamed and split.** Reachable
  through the ordinary interface and silently destructive: select a trace, turn on
  focus mode, tick `Locked` on that object's row in the object list, page to the
  next section, press `Ctrl+X`, and the object's traces on the new section are
  deleted with no message while the object is still locked. Ticking `Locked` used
  to make that safe, because both lock entry points deselect everything and
  `Section.addSelectedTrace` drops a trace whose object is locked, so the
  selection normally cannot hold one. Paging undoes it: `changeSection`
  repopulates the selection from `focus_mode` by assignment rather than through
  `addSelectedTrace`, and neither lock entry point clears focus mode. That refusal
  in `addSelectedTrace` was the only lock check on these paths; each one read the
  selection and mutated it, relying on the selection never containing a locked
  trace instead of checking, and the assumption was never stated anywhere a reader
  would find it. Six operations now check for themselves through one shared
  `refuseLockedTraces`: cut, paste attributes, the arrow-key translate, the knife,
  the pointer drag, and the focus-mode split and incorporate. Each reports rather
  than refusing silently, because a silent refusal reads as a dead shortcut. The
  drag is checked at the release rather than at the start, since `notify` is modal
  and raising it mid-gesture with the button held would block the gesture it is
  reporting on, and unhiding the traces already restores their position, so a
  refused drag snaps back. In the other direction, hide and unhide no longer check
  the lock at all: hiding changes what is drawn, not what is measured, and every
  point, name and tag survives it. Selection itself is untouched, so the ordinary
  way of selecting a locked object's trace still does nothing. (#166, #168)
- **Remove duplicate traces ended in `ZeroDivisionError` on a real working
  series.** Reported from `1.21.0b5` on Windows: the operation stopped, nothing
  was cleaned up, and the dialog went away. `Trace.getOverlapRatio` rasterizes both
  traces into a fixed-size mask and picks the raster scale from the area of their
  combined bounding box, which collapses to zero when both traces lie on the same
  vertical or the same horizontal line. Two collinear segments, a single point and
  a run passing through it, or a three-point trace whose points share an `x` all do
  that, and degenerate traces of that shape are expected in real data. The only
  caller does not catch it, so the exception took the whole pass down on the first
  such pair and the remaining sections were never scanned. The function now
  returns 0 for a combined box with no area: two traces confined to one line have
  no area in common to measure, so 0 is the honest answer, and it reads as "not a
  duplicate" at every threshold the callers use. Degenerate traces that really are
  duplicates are still cleaned up. (#167)
- **Renaming an object to the name of its host crashed and left the series
  unopenable.** Renaming a traveler to its host's name, renaming a host and its
  traveler to one name in a single edit, or renaming an object to the name of its
  grand-host raises `RecursionError` partway through `Series.editObjectAttributes`.
  The object's group memberships and `obj_attrs` have already been copied onto the
  new name by then but no trace has been renamed, so both names exist and both
  carry the attributes. The saved file is the worse half: the crash leaves a
  self-host edge in the tree, `getDict()` writes it out as `{"square": ["square"]}`,
  and `HostTree.__init__` raises `RecursionError` on that dict. The app keeps
  running after the crash, so a user who saves afterward gets a `.jser` that cannot
  be opened again. `HostTree.getHosts` and `getTravelers` recursed over neighbors
  with no visited set, and `renameObject` created the cycle by reading the old
  name's relationships, removing the old object, then re-adding them under the new
  name. Cycles are now refused in `HostTree.add` rather than tolerated. This is not
  a new rule: `setHosts` and the field's host-assignment drag already refuse both
  the self-host and the mutual-host cases and say so, but those are caller-side
  checks that a path could simply not repeat, and `renameObject` was such a path.
  Traversal additionally became iterative with a visited set, because a file
  written before this fix can already contain a cycle and traversal has to survive
  one to get far enough to repair it. (#147)
- **A repeated or unknown section number half-deleted a series.**
  `Series.deleteSections` was a bare loop removing a file and a dictionary entry
  per requested number, with the z-trace repointing after the loop, so any raise
  partway through left a series that was half deleted and unrecoverably so: the
  section list has already shown its no-undo warning and saved by the time the
  datatype runs. A repeated number produced exactly that, because the second copy
  reached an entry the first had removed. Measured on a copy of `shapes1.jser`,
  `deleteSections([2, 2])` raised `KeyError` with sections 0, 1, 3, 4 remaining and
  every z-trace still carrying a point on the section that no longer exists, which
  the next save writes back out. The z-traces are the damage, and they are damaged
  precisely because the repointing loop sits after the delete loop and never ran. A
  section number the series does not have did the same to everything ahead of it in
  the list. The request is now normalized once, at the top: repeats collapse with
  first-seen order preserved, and an unknown number raises before anything is
  removed rather than at whatever position it happened to occupy. (#151)
- **The trace attributes dialog erased tags on a mixed selection.** Select two
  traces of the same object carrying different tags, open the attributes dialog,
  press OK without touching the tags field, and both come back with no tags at all.
  Nothing warns, and the tags field looked empty the whole time, so there is no
  reason for the user to suspect the edit touched tags. `TraceDialog` folds a
  disagreeing selection down to one displayed value per field, using `"*"` for the
  name and `None` for color, points and both halves of the fill mode; for tags it
  used an empty set. `Section.editTraceAttributes` reads `None` as "leave this
  alone" and an empty set as a real value, so it assigned the empty set to every
  trace in the selection. Tags were the one field of the five whose "no single
  value" sentinel was not the one the consumer recognizes. The empty set could not
  simply become `None` at the consumer, because an empty set is the legitimate way
  to say "clear all tags" and is exactly what `Remove all trace tags` sends. The
  producer is repaired instead: the dialog records that it blanked the field for
  lack of a single value and returns `None` rather than an empty set when the field
  is still blank on confirm. A field the user actually emptied is unaffected. (#136)
- **The object attributes dialog could not remove a tag.** Deleting a tag from the
  Tags field and confirming did nothing, and clearing the field entirely did
  nothing, on every selection. `Series.editObjectAttributes` called through with
  `add_tags=True` unconditionally, and under that flag the consumer iterates the
  incoming set and adds each element to the trace's own tags. So a set with one tag
  deleted is indistinguishable from the same set with it present, and an empty set
  is an empty loop: only the assigning branch can remove. The dialog pre-fills the
  field from the object's real tags for a single-object selection, so it showed
  real tags, accepted an edit, reported the edit back, and the edit was then
  discarded, with nothing warning and nothing logging a difference. (#141)
- **The object comment editor blanked comments on a multi-selection, and "Merge
  attributes only" crashed.** Both came out of an audit of the bug class behind
  this cycle's two data-loss defects: an empty or absent collection carrying a
  different meaning at the producer than at the consumer. `editComment` blanked its
  field whenever more than one object was selected, on selection size alone and
  never on the values, and the blank was then written onto every selected object.
  The `Merge attributes only` action sent `merge_attrs=True` where the keyword is
  `merge_attrs_only`, so both copies of the action crashed. A third instance is
  fixed in the same pass: a blank opacity field in the 3D edit dialog returns
  `None`, which the sibling attribute setter reads as "leave it alone" while
  `SceneObject.setAlpha` takes the same `None` unguarded, corrupting state and then
  crashing with the 3D scene open. The audit ran four passes, three of them AST
  rather than grep, because the half of the class where `None` is used as a
  container is not greppable; the pass that mattered was the one with guard
  suppression turned off, which catches a guard sitting *after* the use or
  inverting its sense, and all three latent defects came from it. The passes were
  calibrated against `upstream/main`, where both already-known instances are
  detected by the pass meant to detect them. The mechanical reason tags broke while
  color and fill did not is that `int`, `float`, `color`, `file`, `dir` and `shape`
  fields all return `None` when blank, and only `multitext` and `multicombo` return
  an empty list. (#142)
- **A regex typed into an added filter row was silently replaced by another
  object's name.** `MultiInput` builds each initial combo row honoring the field's
  `restrict_to_opts`, but the `+` button's slot left `allow_new` at its default of
  `False`, so in a permissive field the first row accepted free text and every row
  added afterward did not. The symptom is a substitution rather than a rejected
  keystroke: `CompleterBox.focusOutEvent` does not clear an out-of-list entry, it
  replaces it with the current completion or, failing that, the first item in the
  drop-down. Typing a regex into an added row and tabbing away turned it into the
  alphabetically first name in the list, and the dialog then reported that name as
  though the user had picked it. The dialog's own validation cannot catch this,
  since it only checks membership when `restrict_to_opts` is set, which is exactly
  when the substitution is correct. Five fields change behavior, all of them regex
  filters: the two on `Add to Scene`, the two on the `Import series` traces tab,
  and the one on its z-traces tab. (#135)
- **Opening the welcome series wrote into the application's own bundled assets.**
  Launching from a source checkout left the working tree dirty, with
  `assets/welcome_series/.welcome/welcome.0.s0` changed from the committed `{}` to
  a full section file. The welcome series is opened in place from the install tree,
  so its hidden working directory and its installation are the same directory,
  which is true of no other series: every other one gets a hidden directory created
  fresh beside the user's `.jser`. `SectionStates.initialize` writes an undo
  baseline into that directory on open, and for the welcome series that path
  resolves onto the shipped file. (#137)
- **Removing a row from a multi-value field left the dialog too tall.** Pressing
  `-` on a `multitext` or `multicombo` field gave the row's height back a press
  later rather than on the press that removed the row, so a band of unused space
  opened inside the dialog and every further `-` moved that band rather than
  closing it. The dialog never got back to the size it had for the same number of
  rows on the way up: five rows down to one measured 262, 233, 204, 175, 146
  against a one-row height of 146, ending 29 px (one row) high throughout, and the
  same sequence on `cocoa` behaved identically, so it is not an offscreen artifact.
  The cause is a stale size hint rather than a stale minimum size. Removing the
  widget marks the layouts dirty and posts a layout request that Qt delivers only
  after the slot returns, so both the field's hint and the host's still described
  the layout with the removed row in it and `adjustSize()` resized to the previous
  row count. Setting the window minimum to zero, activating only the host's layout,
  and three further geometry calls each changed nothing; activating the field's own
  layout and then the host's produced the correct sequence, and that is the fix.
  Nothing is deferred and no offset is applied: the resize still happens inside the
  slot, it just gets a current hint to resize to. The `+` direction was measured in
  the same pass against a report that it clipped the new row, found not to clip,
  and its asymmetry with `-` pinned as correct rather than patched. (#161, #155)
- **`Series.removeObjAttrs` no longer raises on a name with no attributes entry.**
  The unconditional delete becomes a `pop` with a default. No reachable path
  changes: the one call site is preceded on the line above by an `addLog` that
  writes provenance as a side effect and creates the entry the next line deletes,
  for an object that may never have had one. That guarantee is conditional, holding
  only while the object name is truthy and a user is set, which is why the
  invariant the delete was standing in for is now pinned by a test rather than left
  implicit. (#160)
- **Four optional-collection defaults now behave the way their docstrings say.**
  The same class as the reachable defects above: a parameter documented as
  optional, defaulting to `None`, then dereferenced as a container. In three of the
  four the guard exists but sits after the use or inverts its sense, which is why
  reading the guard alone says the code is fine. On its own documented default,
  `ObjGroupDict.__init__` raises `AttributeError` four lines before its guard,
  `seriesToLabels` raises `TypeError` before its guard (leaving the branch that
  reads the window back off the zarr dead), `Series.importTraces` raises `TypeError`
  on its section range, and `optimizeSeriesBC` optimizes zero sections silently.
  None is reachable today, since every caller supplies a real value, and each was
  re-verified independently by calling it with its own default and walking its call
  graph rather than by trusting the earlier report. Two further reported instances
  were checked and deliberately left alone. (#146)
- **A version's release notes are shown once, on the first launch of that version,
  instead of twice around every update.** Two independent paths put notes on screen
  for the same version: the update prompt rendered the GitHub release body for the
  *remote* version, and the What's new dialog rendered the bundled notes for the
  version now running, gated on a stored last-seen version. Nothing connected them,
  so taking an update meant reading the notes at the prompt and reading them again
  on the next start. Only the second showing describes what the reader is actually
  running; the first describes a version they have not installed and may decline,
  and it competes with the update offer itself for attention. The notes body is
  therefore removed from the update prompt, which keeps the version, channel,
  download size, a link to the release notes and a line saying the notes appear on
  first open. Declining and taking the update a week later behaves the same, since
  the prompt writes nothing and the stored version is unchanged. (#169)
- **Undoing a focus-mode trace split produced a duplicate trace.** Reported
  upstream: shift-clicking a trace in focus mode to split it out as `<obj>_split`
  and then undoing left two traces, one under each name. The focus-mode split
  branch mutates the section and then only regenerates the view; it is the only
  caller of `editTraceAttributes` in the GUI that neither carries the interaction
  decorator nor saves a state itself, while its sibling branch three lines below,
  the incorporate-into-object merge, does. The duplication follows from which
  contours undo restores: with no state recorded for the split, the current state
  is still the one written by the previous edit, so its modified set names that
  edit's contours and cannot name the split's. (#129)
- **`Trace.fromList` consumed the list it was given.** Inherited from upstream
  byte for byte rather than fork-introduced. A whole-package parse gate landed
  alongside it, walking all of `PyReconstruct/` with builtin `compile()` rather
  than `py_compile` (which would write bytecode into the source tree for every
  non-imported script it touched) and reporting every offender in one assertion.
  191 files, well under a second. The gap it closes is real: a standalone script
  that no module imports is parsed by nothing, so a syntax error in one could reach
  users and be found first by a user following the autoseg workflow. Parsing is not
  importing, and the gate says so; syntactic validity is the floor, and the floor
  was missing. (#118)
- **Two degenerate-input crashes are guarded.** `Grid.getExterior()` raised
  `ValueError` on a contour that keeps no anchor points, because the anchor lookup
  returns a shape-`(0,)` array against which a two-element shift cannot broadcast.
  It now skips such a contour: with no anchor points there is no exterior to emit,
  and appending an empty one would only relocate the crash, since both public entry
  points feed every exterior straight into a reducer that rejects an empty array.
  This is a latent crash in a public method rather than a reproduced user-facing
  one: a sweep of about 50,000 randomized traces produced 51,756 contours and no
  anchor-free one, and that sweep is pinned so a future change to the line drawing
  that does produce one is caught. Separately, the trace list's contour lookup was
  unguarded across the same desync window that crashed the Feret columns. The list's
  rows come from the series data rather than from the section it is displaying, and
  a series-wide operation writes its sections, repaints the lists, and only
  afterward swaps in a section object containing the new traces; between those two
  steps a row can name a trace the displayed section lacks. Every trace-list
  context-menu action goes through that lookup. (#121)
- **Recovering a series whose images moved built a doubled path.** When a series is
  opened whose image directory no longer resolves, the open path probes for an
  image file beside the `.jser` and, on a hit, passed that *file* to
  `changeSrcDir`, which documents its argument as the new image *directory* and
  assigns it straight through. Joining the section's own filename onto it then
  produced `/tmp/imgs/shapes_0.tif/shapes_0.tif`, which resolves to nothing. The
  recovery also marked the series modified before anything could check whether the
  images had actually reloaded, and passed `notify=False`, so the failure was
  silent. The shipped checker fixture reproduces the trigger. (#115)
- **The data lists returned one item per selected cell rather than one per selected
  row.** All five lists are multi-column tables with item selection, so a row-wise
  selection returned each item once per selectable column: on a 198-section series
  with five selectable columns, selecting one row returned five entries and
  inverting the selection returned 990 instead of 198. Actions that require exactly
  one item rejected a single selected row with "Please select only one section".
  De-duplicated by row, order-preserving, in one shared helper on the base table.
  (#117)

- **Restoring "Needs curation" from the log keeps the assignee.** Marking an
  object as needing curation stores the assignee on the object, but the log
  entry carried only the bare event "Mark as needs curation", so *Series ▸
  Restore object curation status from log* had nothing to recover and wrote
  the status back with an empty User column. The event now records the
  assignee ("Mark as needs curation (assigned to `<user>`)") and the restore
  parses it back out. Unassigned markings log the bare event exactly as
  before, and logs written before this change still restore as they did,
  with the status but no assignee, since none was ever recorded in them.
- **The legacy brightness/contrast migration destroyed named profiles.**
  `Section.updateJSON` folds the pre-profiles scalar `brightness`/`contrast`
  pair into `brightness_contrast_profiles`; it did so by *assigning* a fresh
  single-key `{"default": (b, c)}` dict, which discarded every other named
  profile on that section. The exposure was per-open, not one-shot: `saveJser`
  reads each section file out of the hidden directory verbatim (`fast_loads` of
  the raw bytes) rather than through `Section.getDict`, and `updateJSON` left
  the legacy scalars in the dict it wrote, so a section the user never
  individually edited kept its scalars across a save and met the migration
  again on the next open, and the one after that. Only a section that went
  through `Section.save` dropped them, and that save made the loss permanent.
  The migration now **merges**. Whether the legacy pair may become `default` is
  decided by whether the *file* carried a profiles dict at all, captured before
  the back-fill loop inserts the key. It is not decided by comparing values,
  which cannot distinguish a deliberate `(0, 0)` default from the back-filled
  placeholder. No profiles key means a pre-profiles file, whose scalars are its
  only brightness/contrast and become `default`; a profiles dict that is already
  present is authoritative and is never overwritten, though a missing `default`
  is still filled from the scalars. A non-dict `brightness_contrast_profiles`
  is still repaired, which the old wholesale assignment did by accident and a
  bare merge would crash on. Verified by a two-cycle end-to-end open/save test
  rather than inferred. Inherited from upstream, not fork-introduced: the
  migration block is byte-identical between `upstream/main` and this fork.
  (#113)
- **`openJser` locking every section on unpack is characterized, not changed.**
  `openJser` sets `align_locked = True` on every section as it unpacks,
  ignoring the stored value. Checked and deliberately left alone: it carries an
  explicit "lock the section" comment, predates the fork, matches
  `getEmptyDict()`'s `align_locked = True` default, is already documented as
  legal by `test_jser_canonical_format.py`, and is fail-safe. Honoring a
  stored `False` would *remove* alignment protection on every open. The
  hidden-directory resume path honors the stored value because it resumes a
  live working directory rather than opening a file, so re-locking there would
  discard a lock the user cleared mid-session. Both behaviors are now pinned
  by characterization tests so they are not "fixed" later. (#113)

- **Minimum Feret diameter was computed as a vertex-pair distance instead of the
  minimum width.** `feret()` returned the smallest distance between an antipodal
  pair of convex hull *vertices*. The minimum Feret diameter is the minimum
  *width*: the smallest gap between two parallel supporting lines. The supporting
  lines through a vertex pair are generally not perpendicular to the segment
  joining them, so the old value is an upper bound on the width and never the
  width itself, except by coincidence.

  The collinear-hull framing this started from was a symptom, not the cause.
  Substituting shapely/GEOS hulls under the same vertex-pair definition fixes
  nothing (26 wrong versus 25 on a 45-case rotated-rectangle sweep) while the
  correct formulation fixes all 45, and the defect fires with no collinearity and
  no rotation at all: the triangle (0,0), (10,0), (5,1) reported 5.0990 where its
  true width is 1.0. Only 3 of 8 gallery shapes passed and all three were
  rectangles or needles, which agree by coincidence.

  **Behavior change, stated plainly: 271 of 271 closed fixture traces change,
  every one of them downward** (old values are always overestimates; 0
  counterexamples in 12,000 fuzz sets). Median 0.96% on `class_series`, worst
  **45.93%** (`d03sp12` s46: 0.505747 → 0.346575); worst 14.70% on the shapes
  series. **Errors concentrate on thin structures such as spine necks.** Minimum
  Feret is a displayed trace-list column and is exported by `exportTracesCSV`, so
  values previously displayed or exported were too high by these margins.
  **Maximum Feret is bit-identical on all 271** and no other measurement is
  affected.

  Fix: `minWidth(ring)` = the smallest, over hull edges, of the hull's extent
  along that edge's normal. Pure Python, no new dependency; `hulls()` and the
  calipers walk still supply max Feret unchanged, and `hulls()` no longer sorts
  the caller's list in place. Verified against an exact independent oracle over
  12,000 fuzzed point sets and 122 fixture traces with zero mismatches; tests
  written before the fix (39 failed, then 248 pass). Cost: an O(h²) pass, worst
  about 11 µs/trace (1.76× on 10-point traces, 1.08× at 5000); the Feret column is
  off by default, so a 61k-trace series with it enabled pays roughly 0.7 s. The
  pre-fix implementation was byte-identical to upstream, which therefore ships the
  same defect. (#95)
- **Silent trace-loss paths in the series-to-series import are closed.** The rule
  is now: an import may discard a trace only if that trace overlaps something on
  the surviving side, or if a log entry records it as deliberately removed. A
  discarded trace always leaves behind both a flag and a log entry. Where the
  machinery cannot decide safely, both sides are kept and the disagreement is
  flagged rather than resolved by picking a winner.

  `Section.importTraces` shortcuts a contour on one Boolean per side from
  `getModifiedSinceDiverge`: *"does this side's log mention this contour after
  the divergence point?"*. `True` is positive evidence of an edit; `False` is only
  silence, and three branches treated silence as proof a side was unchanged. Logs
  get trimmed, get rewritten when an object is deleted (`LogSet.addLog` purges
  every prior log for a deleted object), and are suppressed outright while an
  import runs, so anything a previous merge brought in reads as untouched to the
  next one. `(False, False)` discarded the other section's contour whole with no
  geometry compared and no flag; `(False, True)` replaced ours wholesale without
  comparing a single point, overwriting unlogged work out of existence;
  `(True, False)` dropped theirs, correct when we deleted or renamed the object but
  silent destruction when their work simply was not logged. Separately,
  `keep_below="self"`/`"other"` deleted every unfavored conflict trace overlapping
  a favored one and then cleared the favored pool, so the flagging step had
  nothing left to flag.

  One bound remains, unchanged by this work: when the two logs share no common
  prefix (`last_shared_index == -1`: an empty log, a log trimmed on one side, a
  series produced by conversion) the entire history block is skipped silently and
  the import degrades to a plain union in which deletions resurrect. Nothing is
  destroyed, so this is a failure of intent propagation rather than of safety.
  Making the history check fail loudly instead of self-disabling is a separate
  fix. Also deliberately out of scope: making the merge three-way, which
  `LogSetPair` cannot do without a merge base anywhere in the data model.
  `tests/test_import_silent_loss.py`, 18 tests, 12 of which fail on the previous
  code. (#101)
- **The import's overlap threshold was ignored for the traces that matter.**
  `Contour.importTraces` runs two passes: an optimistic walk comparing `self[i]`
  against `other[i]` while they overlap, which used the caller's `threshold`, and a
  nested scan over everything left over, which compared with a literal
  `threshold=0.95`. Pass 2 is the pass that decides the genuinely divergent
  traces (every trace an import between two edited copies actually has to reason
  about), so moving the dialog's "Overlap threshold" slider off its 0.95 default
  had almost no effect, and nothing said so. Both directions did damage: at a
  *stricter* setting (0.99, or 1.0 = "points must match perfectly") non-duplicates
  were merged and, with the default `keep_above="self"`, **the importing series'
  own trace was dropped outright**; at a looser setting (0.91) real duplicates were
  kept as a conflicting pair. Measured with the real overlap primitive: two side-10
  squares offset by `dx` have Jaccard `(10-dx)/(10+dx)`, so `dx=0.2` → 0.961 and
  `dx=0.5` → 0.913 straddle 0.95 from either side. Fixing this also makes the
  one-comparison skip at the top of pass 2 sound, since that skip assumes both
  passes used the same threshold; the invariant is now documented and pinned by a
  test. Local user-column options are no longer dropped on import. (#99)
- **Scissors right-click destroyed the trace when the trace layer was hidden.**
  The scissors tool picks a trace up by deleting it in `scissorsPress` (a raw
  `section.deleteTraces`, not guarded by `@field_interaction`) and relies on the
  right-click completion in `lineRelease` to recreate it via `newTrace`, but
  `newTrace` is wrapped by `@field_interaction`, which is a no-op while the trace
  layer is hidden. A pickup followed by a right-click completion with the layer
  hidden therefore deleted the trace with nothing put back, silently destroying
  the user's work. `lineRelease` now detects whether `newTrace` actually added the
  replacement via the `section.added_traces` delta (the return value carries
  `log_event`, which is forced `False` while scissoring) and restores the original
  picked-up trace when it did not; `autoMerge` and the scissors "Modify trace(s)"
  log are gated on the same signal. Sibling tools were checked: knife
  (`cutTrace`) and `mergeTraces` delete and recreate inside a single
  `@field_interaction` method, so they skip atomically when hidden and never lose
  data. Only the scissors split its delete from its guarded recreate across two
  event handlers. Upstream issue #51. (#81)
- **An empty object group raised `TypeError` on save.** `getGroupDict` passed a
  bare `set` through unconverted for an empty group, which raises in orjson and in
  the stdlib fallback, so the save died instead of writing. Members are now sorted
  unconditionally. Pre-existing, not introduced by #102. (#103)
- **A non-string object key made the pretty writer emit a file no parser will
  reopen.** `fast_dumps` passes `OPT_NON_STR_KEYS`, so the compact writer coerces
  `1` to `"1"`; dumping a key on its own did not, and the writer emitted a bare
  `1:`. The save succeeded and replaced the previous good file. Keys now go
  through `_dump_key`, which lifts the coercion out of the compact writer rather
  than reimplementing it, so the two cannot drift. Not reachable from the GUI,
  since every keyed map is keyed by a name that is always a string, but the failure
  mode is a silently unreadable file on data that cannot be regenerated. (#103)
- **Trace tags were sorted only when the user happened to touch the section.**
  `Trace.getList` sorts them, but it only runs for a section that goes back through
  the model, while `saveJser` reads the hidden directory verbatim, so identical
  content produced 26,305 differing bytes on a 33 KB fixture depending only on
  browsing history. Tags are now sorted in `Section.updateJSON`, beside the section
  key order and contour name order already canonicalized there. (#103)
- **The writer's round-trip test asserted nothing.** It compared
  `_semantic(first)` against `_semantic(json.loads(raw))` with `first` already
  being `json.loads(raw)`, so eight mutations that make `saveJser` silently
  discard the audit log, every section flag, every trace tag, the editor list, the
  host tree, the object attributes, the groups or the user columns all passed. The
  case now builds a source carrying all of those, asserts it is genuinely
  non-empty, and compares the saved document against that source rather than
  against another output of the same writer. (#103)
- **The pretty writer invented top-level keys.** For a document missing `series`
  or `log`, the pretty printer emitted both unconditionally, defaulting them to
  `{}` and `""`, so the two output forms disagreed on the key set, the one thing
  `jser_format` guarantees they never do. No saved file is affected, since
  `saveJser` always populates `sections`, `series` and `log` before calling the
  writer, and output for a complete document is byte-identical before and after;
  it is reachable for anything assembling a document by hand. Both keys are now
  emitted only when present, and the top-level members are collected into a list
  and joined with `",\n"` rather than appending separators inline, which removes
  the dangling-comma class of bug rather than patching one instance. Pre-existing,
  from #102. (#106)
- **Latent `KeyError` crash in series-wide operations with the Feret column
  enabled.** Operations such as `copyObjects` update `SeriesData` and insert
  trace-list rows before `field.reload()` swaps in a section containing the new
  traces, so `series.data` can hold a row the live section lacks and
  `section.contours[name]` raised. `getFeret` now returns `None` when the contour
  is absent or the index is past its end; the cell renders blank and refills on the
  next section change, and the CSV writes an empty field rather than a fake 0.
  (#98)
- **"Use UTC time" could not be turned off until restart.** `utc_p()` did
  `False if utc == "false" else True`, which returns `True` whenever QSettings
  hands back a real bool. That is the case with the key unset, and for the rest
  of a session after the options dialog writes it, since Qt caches a bool
  in-process and only a fresh process reads the string `"false"` back from the
  INI. A fresh install therefore timestamped in UTC despite
  `default_settings["utc"] = False`.
  The read now routes through the `settings_store` seam so the typed read agrees
  with `Series.getOption("utc")`. Verified empirically. Pre-fix module was
  byte-identical to upstream. (#93)
- **Collada (.dae) export is detected rather than attempted.** pycollada is
  detected via `importlib.util.find_spec` and the menu item is disabled with a
  "(not installed)" suffix when absent, so frozen builds no longer offer an export
  that can only fail; the runtime guard is kept as a backstop and its message
  reworded to cover packaged installs. `export3DObjects` surfaces the missing
  package with a clear `notify()` and early return instead of an unhandled
  `ModuleNotFoundError`. (#90, #76)
- **The five mesh-export formats had shared one `attr_name`** (`export3D_act`), so
  four silently shadowed the fifth on the widget; each now has a unique name.
  Same class of defect fixed for two menubar `attr_names`
  (`copyscreen_act` → `savescreen_act`, `resetpalette_act` →
  `resettracepalette_act`), and for the Object ▸ Geometry smooth action, renamed
  `smoothobj_act` so it no longer shadows the field Trace submenu's
  `smoothtraces_act` on the shared widget. (#76, #77, #90)
- **The autoseg shuffle guarantee now applies to what is on screen.**
  `next_shuffle_seed` accepts an optional ids iterable and the caller passes the
  overlay's visible label ids (new `ZarrLayer.getPresentIds`), so "always
  reshuffles" is evaluated against the labels the user can actually see, falling
  back to the 1..63 range when unavailable. (#90)
- **Shortcuts help dialog and z-trace labels.** The five View toggles are reworded
  to match the current menu labels and the "viwed" typo is fixed; mid-label
  "z-trace(s)" is lowercased in the field Z-trace menu and the menubar; and the
  menubar's "Toggle show Z-traces" becomes a checkable "Show z-traces" using the
  `(series, "checkbox")` form, synced from `show_ztraces` at build and in
  `checkActions`. Focus mode is disabled when nothing is selected. (#90)

- **Stale trace color in the incremental field render.** `editTraceAttributes`
  copy-replaces traces; a table-refresh `clearTracking()` could leave the
  incremental render's cached trace list holding the replaced object, drawing
  the old color/name/tags/fill while the selection highlight tracked the new
  copy. The cache now self-heals by validating cached on-screen traces against
  their contours (selection-only refreshes keep the fast path). Inherited from
  upstream. (#69)
- **Undo could corrupt or drop traces on Windows with non-ASCII names.** The
  undo-baseline readers (and fallback writer) used the locale codec while
  section files are UTF-8; explicit `encoding="utf-8"` throughout, plus
  same-class fixes for palette CSV and user-columns import/export. (#70)
- **3D Scene-menu auto-refresh checkbox** now resyncs on window activation
  after the option is changed in Series ▸ Options. (#70)
- **Rolling-release CI race:** ref-scoped build cancellation + non-cancellable
  publish phase so rapid merges cannot leave the Developer channel serving an
  older build. (#70)
- **Interop with upstream PyReconstruct restored:** the fast JSON writer now
  escapes non-ASCII (`\uXXXX`) so fork-saved series read correctly in stock
  PyReconstruct's locale-mode readers on Windows; ASCII payloads keep the
  orjson fast path. (#71)
- **Image→zarr conversion CPU bound:** conversion workers no longer inherit
  all-core OpenCV/blosc threading (regression from the 2024 multi-core change),
  so the CPU-usage slider genuinely limits load; default lowered 100%→50%,
  slider gains tick marks and guidance. (#72)

- **Window no longer restores tiny or off-screen across DPI changes.** After the
  display setup changes (e.g. a 1x external monitor and a 2x Retina panel), a
  restored window that is too small or off every screen now falls back to a
  sensible centered default. (#59)
- **Retry transiently-locked saves on Windows.** `os.replace` during a save could
  fail intermittently with `WinError 5`/`32`/`33` when the file was briefly
  locked by another process (seen during background saves on scroll or section
  change). The atomic replace now retries with backoff for those transient-lock
  classes only; genuine errors such as a missing directory still fail
  immediately. (#62)

- **3D scene now tracks 2D edits.** An already-open 3D scene updates when the
  underlying 2D traces change, instead of showing a stale mesh until the object
  is removed and re-added. (#49)
- **Copy to sections hardening.** Copying to a large or partial section range, or
  with non-decimal input, no longer hangs, and invert/empty-set edge cases are
  guarded, so copies land correctly regardless of input. (#46)
- **Correlation-alignment propagation respects locks and undo.** Propagating an
  alignment by correlation across a range now skips alignment-locked sections and
  records a single undo state, and composes the corrAlign transform in the
  correct order. (#47)
- **Shell-free converter launches.** The Zarr and Neuroglancer converters are now
  launched with an argument list on every platform instead of a shell command
  string. Paths read verbatim from the opened series file are passed as single
  literal arguments, so shell metacharacters in them can no longer be executed on
  a normal menu click (remote-code-execution hardening).
- **Atomic saves.** The series (`.jser`) and per-section files are now written to
  a same-directory temporary file and atomically replaced (`os.replace`), so a
  crash or a full disk mid-write can no longer truncate the only complete copy. A
  failed write surfaces an error and the series is never marked saved.
- **Clean recovery from an interrupted open.** An open that is canceled or errors
  part-way removes its partial hidden directory instead of leaving one that could
  later be offered as unsaved work and saved over the intact `.jser`. Corrupt or
  foreign files now raise a readable error rather than a raw exception.
- **Align by correlation under rotation or scale.** The correlation shift is now
  composed after the section transform, matching a manual translate, so it no
  longer drifts when the current transform is not a pure translation.
- **Edits on the flickered-away section are saved.** Saving now also writes the
  b-section held by flicker, which was previously excluded from the save and then
  discarded on close.
- **Safer, more reliable batch exports.** The Zarr/labels export threading path
  renders off-thread without touching GUI-only objects, reports worker errors
  instead of reporting an incomplete export as success, and can no longer be
  mutated from a reentered event loop mid-run.
- **Hardened self-update.** The updater cancels cleanly mid-download, refuses (in
  frozen builds) to install a download with no published checksum, targets this
  fork, and requires https for the installer/checksum URLs and every redirect.
- **Undo works on a read-only series.** The undo baseline falls back to memory
  when the hidden directory is not writable (e.g. the bundled welcome series in a
  read-only install location) instead of raising on startup.
- **Lifecycle fixes.** Undo/redo now clears the stale selected-flags list, and a
  per-series timer left over from a previously opened series is stopped, so
  background bookkeeping runs once rather than once per series opened.
- The crash-dialog bug-report link now points at this fork.
- **No username prompt on launch.** Startup no longer opens a blocking "Enter
  your username" dialog that stole focus and ignored a previously saved name.
  The username is now resolved silently: a name saved on this machine is reused,
  otherwise the OS login is used and saved. "Change username..." in the menu
  still sets it explicitly.
- Declared the `orjson` dependency in `pyproject.toml`. It powers the jser
  load/save speedups but was previously only in `requirements.txt`, so a
  pyproject-based install silently dropped it and lost both the speedup and the
  orjson code path. (#2)
- Corrected user-facing typos, blank/placeholder dialog titles, and repository
  URL casing.
- Updated the macOS dmg first-launch (Gatekeeper) instructions to match current
  macOS wording.

### Removed
- **The two `tif_to_zarr` launcher scripts.** `PyReconstruct/assets/misc/`
  shipped a `tif_to_zarr.sh` and a `tif_to_zarr.bat` whose whole job was to
  activate a virtualenv and run `src/assets/misc/tif_to_zarr.py`. Neither half of
  that has existed since November 2023, when `src/` was renamed `PyReconstruct/`
  for the pip-installable layout and the dev environment moved to `uv`'s
  `.venv`: the shell version fails on line 4 at `env/bin/activate` before it ever
  reaches the missing path. The `.sh` also never located itself, so its
  `cd ../../..` was relative to whatever directory the user happened to be in.
  Nothing referenced either file (not the docs, the manual, the README, `dev/`,
  the packaging spec, or the suite), and the job they front is now done in the
  app by `Series > Images > Convert to scaled images`, which additionally
  writes the multiscale layout the field renderer prefers. Repairing a string in
  each would have left two files that still could not run, so they are removed
  and `tif_to_zarr.py` documents its own invocation instead. The script itself
  stays and still works from a checkout.
- **The bundled `assets/misc/zarr_to_jser.py` script.** A hand-edit-the-constants
  developer script that imported a label zarr back into a series. It could not run
  against anything the app produces: it read a `srange` zarr attribute that no
  current code writes (`seriesToZarr` writes `sections`), and it called
  `Section.addTrace(log_message=...)`, a keyword that signature no longer has. Its
  only producer, `assets/misc/jser_to_zarr_v2.py`, has drifted the same way. The
  job is done by `labelsToObjects` in
  `PyReconstruct/modules/backend/autoseg/conversions.py`, reached from the field
  right-click "Import labels" and the zarr palette's "Import Contours" button,
  which additionally handles a downsampled labels array, per-id selection, the
  curated color palette, and group assignment. The import-resolution test that
  guarded the deleted file now covers every script in `assets/misc/` instead.

- **Developer update channel.** The in-app "Developer" channel and the rolling
  latest-`main` build that fed it (republished on every push to `main` under the
  fixed `prerelease` tag) are removed. The rolling build's recreate-on-every-push
  defeated GitHub's release ordering, so beta testers on builds predating the Beta
  channel's rolling-tag exclusion (v1.21.0-beta-2 and earlier) could be offered
  dev builds. Developers now track `main` with a source install instead
  (README ▸ *From source (developers)*). A stored `developer` channel option
  degrades gracefully to Beta, and the updater keeps its rolling-tag exclusion as
  defense in depth. Reverts the channel added in #66, so the net effect for
  1.21.0 is the same two channels as 1.20.4. The Developer channel existed
  only between the beta-3 and beta-5 pre-releases.

## [1.20.0] - 2026-06-26

### Added
- **One-click installers** built in CI: Windows (`.exe`, Inno Setup) and macOS
  Apple Silicon (`.dmg`), released from this repository via GitHub Actions
  (unsigned for now).
- **In-app updater** that downloads and installs releases from GitHub Releases,
  with a channel toggle and bundled CA certificates for TLS verification in the
  frozen app.

### Changed
- Modernized the 3D stack to **vtk 9.4.2** + **vedo 2025.5.4**, enabling native
  Apple Silicon support.
- Migrated packaging from `setup.py` to **`pyproject.toml` + setuptools-scm**
  (tag-derived versioning); `requirements.txt` is retained as an export.

### Fixed
- Frozen-build hardening: windowed-stdio, Qt, SSL, and software-OpenGL runtime
  hooks; a Mesa software-OpenGL fallback on Windows for RDP/VM sessions; and a
  frozen-Windows multiprocessing fix so the Zarr conversion runs.

[Unreleased]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.26.0...HEAD
[1.26.0]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.25.0...v1.26.0
[1.25.0]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.24.0...v1.25.0
[1.24.0]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.23.0...v1.24.0
[1.23.0]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.22.3...v1.23.0
[1.21.0]: https://github.com/dustenhubbard/PyReconstruct/compare/v1.20.0...v1.21.0
[1.20.0]: https://github.com/dustenhubbard/PyReconstruct/releases/tag/v1.20.0
