# PyReconstruct User Guide

PyReconstruct is a desktop application for tracing, annotating, and
3D-reconstructing serial-section and volume electron-microscopy (EM) data. This
guide covers installing PyReconstruct, opening and building a series, the
tracing tools, the data lists, alignment, 3D reconstruction, and backups.

> **About screenshots.** The screenshots and clips show PyReconstruct on macOS
> with a small test series.

> **Shortcuts.** The shortcuts in this guide are the defaults. On macOS, use
> `Cmd` for `Ctrl` and `Option` for `Alt`. On Windows and Linux, use `Ctrl` for
> `Cmd` and `Alt` for `Option`.
> [Keyboard shortcuts](#13-keyboard-shortcuts) lists both forms and says how to
> change them. To find a command by name, press `Cmd+K`
> ([Getting help](#14-getting-help)).

---

## Contents

1. [Installing PyReconstruct](#1-installing-pyreconstruct)
2. [Keeping PyReconstruct up to date](#2-keeping-pyreconstruct-up-to-date)
3. [Core concepts](#3-core-concepts)
4. [Opening and creating a series](#4-opening-and-creating-a-series)
5. [The main window and navigation](#5-the-main-window-and-navigation)
6. [The tool palette](#6-the-tool-palette)
7. [The trace palette](#7-the-trace-palette)
8. [Working with traces](#8-working-with-traces)
9. [Data lists](#9-data-lists)
10. [Alignment](#10-alignment)
11. [3D reconstruction](#11-3d-reconstruction)
12. [Saving and backups](#12-saving-and-backups)
13. [Keyboard shortcuts](#13-keyboard-shortcuts)
14. [Getting help](#14-getting-help)

The guide ends with the [Credits](#credits).

---

## 1. Installing PyReconstruct

Install PyReconstruct with a one-click installer (recommended for most users)
or from source (for developers and other platforms).

### One-click installers (Windows, macOS, and Linux)

Download the build for your platform from the current stable release, **v1.26.0**.
Windows, macOS, and the Linux AppImage include Python. Each link below downloads
that platform's installer directly; every build, its SHA-256 checksum, and past
versions are on the
**[Releases page](https://github.com/dustenhubbard/PyReconstruct/releases/latest)**.

#### Windows

1. Download
   [`PyReconstruct-1.26.0-Windows-x86_64-Setup.exe`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-Windows-x86_64-Setup.exe)
   and run it.
2. The builds are unsigned for now, so Windows SmartScreen may warn that the
   publisher is unknown. Click **More info**, then **Run anyway**.
3. Choose **Install for me only**, which needs no administrator rights, or
   **Install for all users**, which asks for an administrator.

To upgrade, run a newer installer and choose the same mode and folder. From a
terminal, `/CURRENTUSER` and `/ALLUSERS` select the same modes.

The installer adds the `pyreconstruct` and `pyrecon` terminal commands to your
PATH, or to the system PATH for all users. Open a new terminal to use them.

#### macOS

1. Download
   [`PyReconstruct-1.26.0-macOS-arm64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-arm64.dmg)
   for Apple Silicon, or
   [`PyReconstruct-1.26.0-macOS-x86_64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-x86_64.dmg)
   for an Intel Mac.
2. Open the `.dmg` and drag **PyReconstruct** onto the **Applications** shortcut.
3. Open PyReconstruct. It is signed with a Developer ID and notarized by Apple,
   so the first launch shows the usual question for an app downloaded from the
   internet. Click **Open**.

![The PyReconstruct installer window on macOS: the PyReconstruct app icon on the left, an arrow, and the Applications folder shortcut on the right.](assets/images/user-guide/01-macos-dmg-window.png)

`/Applications` makes PyReconstruct available to all users. For a per-user
install, drag PyReconstruct into `~/Applications` instead. Replacing a shared
copy may require an administrator's approval.

Versions before 1.24.0 were not signed. To open one of those, clear the
quarantine flag once in Terminal:

```
xattr -dr com.apple.quarantine /Applications/PyReconstruct.app
```

#### Linux

On x86_64 Linux with glibc 2.28 or newer, install the AppImage with one command:

```
curl -fsSL https://pyreconstruct.org/install.sh | bash
```

It needs no root and no Python, and it adds a `pyreconstruct` command and a menu
entry. If FUSE is missing, its launcher unpacks PyReconstruct before each
launch, which is slower, and the installer suggests a FUSE package.

- To update, run the same command again.
- For PyReconstruct Dev, the nightly build ([Update channels](#update-channels)),
  end the command with `bash -s -- --dev`.
- To uninstall, end it with `bash -s -- --uninstall`, or with
  `bash -s -- --uninstall --dev` for Dev.

You can also download
[`PyReconstruct-1.26.0-linux-x86_64.AppImage`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-linux-x86_64.AppImage),
mark it executable, and run it (without FUSE, add `--appimage-extract-and-run`).
Or install from source with a system **Python 3.11, 3.12 or 3.13**:

```
curl -fsSL https://pyreconstruct.org/install-from-source.sh | bash
```

### From source (other platforms and developers)

PyReconstruct needs **Python 3.11, 3.12 or 3.13**. Your system `python3` may be
newer, and an install against it fails. The steps below use
[uv](https://docs.astral.sh/uv/getting-started/installation/), which downloads
Python 3.11 for you without changing your system Python. Install uv first; you
also need Git. For 3.12 or 3.13, change `--python 3.11` to match.

For a quick, non-editable install of the latest unreleased code on `main`,
create an environment:

```
uv venv --python 3.11
```

Activate it with `source .venv/bin/activate` on macOS and Linux, or with
`.venv\Scripts\Activate.ps1` in Windows PowerShell. Then:

```
uv pip install git+https://github.com/dustenhubbard/PyReconstruct
PyReconstruct
```

If you already have `python3.11` on PATH, plain `venv` and `pip` work in place
of uv: `python3.11 -m venv .venv`, activate it the same way, then
`pip install git+https://github.com/dustenhubbard/PyReconstruct`.

For development, clone the repository and let uv build the environment from the
committed `uv.lock`:

```
git clone https://github.com/dustenhubbard/PyReconstruct
cd PyReconstruct
uv sync
uv run PyReconstruct
```

Plain `venv` works here too: in an activated environment, `pip install -e .`
makes an editable install. For the full development setup, see
[CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md)
and [DEV_UV.md](DEV_UV.md).

### Starting PyReconstruct

- From an installer: open **PyReconstruct** like any other application, or
  double-click a `.jser` file if PyReconstruct is its default application. In a
  new terminal, `pyreconstruct path/to/series.jser` opens that series; for
  PyReconstruct Dev the command is `pyreconstruct-dev`. On Linux,
  if the command isn't found, use the full path the installer printed. On macOS
  the commands are set up the first time PyReconstruct runs.
- From a source install: run `PyReconstruct`, or
  `PyReconstruct path/to/series.jser` to open a series. `PyReconstruct --help`
  lists the other options.

---

## 2. Keeping PyReconstruct up to date

PyReconstruct installed from the Windows or macOS installer can update itself.
The updater downloads the new build from GitHub Releases and **verifies it
against a published SHA-256 checksum before installing**. If the checksum can't
be reached or doesn't match, nothing is installed. On Linux,
**Help ▸ Check for updates…** shows the terminal command that updates your
installation ([Linux](#linux)).

### Update channels

PyReconstruct comes as two builds that install side by side:

- **PyReconstruct** follows the **Stable** channel: builds tagged `vX.Y.Z`, for
  everyday work.
- **PyReconstruct Dev** follows the **Nightly** channel: early features with
  less testing, tagged `vX.Y.Z.devYYYYMMDDHHMM`, with the date and time in UTC.
  A new build is scheduled daily when there are new commits.

Each build only offers updates from its own channel, so updating Dev keeps
Stable in place. No setting switches channels. To install the other build, use
the download link in the **Help** menu.

### Checking for updates

![The update rows of the Help menu: Check for updates…, Automatically check for updates, which is checked, and Download PyReconstruct Dev (nightly)….](assets/images/user-guide/02-help-menu-updates.png)

These steps are for updates that use the Windows or macOS installer. Eligible
PyReconstruct Dev installs prepare the update for the next quit instead, as
described below.

1. Choose **Help ▸ Check for updates…**. PyReconstruct checks GitHub Releases on
   its channel. A message tells you if you're already up to date, or if the
   channel has no installer for your platform.
2. If there's a newer build, an update dialog shows the new version, the
   download size, and a link to the release notes. Click **Download & Install**.
3. PyReconstruct verifies the download, asks you to save any unsaved work,
   closes, and opens the installer. Canceling the close cancels the installer
   too.
4. Complete the installation, then start PyReconstruct again:
    - Windows, installed for you only: no administrator rights are needed.
    - Windows, installed for all users: an administrator must run the
      downloaded installer, choose **Install for all users**, and select the
      existing installation folder.
    - macOS: open the downloaded disk image and replace the existing copy in
      `/Applications` or `~/Applications`. If you can't write to that folder,
      an administrator must do it.

    The update dialog says when an administrator is needed.

![The update dialog offering 9.9.9, an example version that does not exist: You have 1.25.0, channel Stable, download 178.7 MB, a Release notes for 9.9.9 link, and Later and Download & Install buttons.](assets/images/user-guide/02-update-dialog.png)

The picture shows an example offer. Version 9.9.9 does not exist.

After a Stable update, PyReconstruct shows What's New once, unless you've turned
off **Help ▸ Show What's new after each update**.

PyReconstruct Dev's update dialog also lists the changes in the offered nightly
and in the skipped nightlies that are still published. Eligible Dev installs
stage the update for the next quit and offer **Restart Now**; if you cancel at
the save prompt, the update stays staged for a later quit. Nightlies skip the
What's New popup.

### Checking automatically on startup

**Help ▸ Automatically check for updates** turns the startup check on or off. It
is **on by default**. When it's on, an installed build normally checks for new
updates in the background at most **once every 24 hours**. A Dev update you
already chose can be prepared again at the next launch, even with automatic
checking off. If there's a newer build, a download icon
appears on the right of the status bar. Hover over it to see **Update
available** and the version. The icon stays across launches until you click it,
and a click opens the update just like **Help ▸ Check for updates…**. Turning
the automatic check off also removes the icon.

![The update icon on the right of the status bar, with an example version shown on hover.](assets/images/user-guide/02-update-notice.png)

### Source / `pip` installs

A source install updates the way it was installed:

- After the quick uv install, activate the environment and run
  `uv pip install --upgrade git+https://github.com/dustenhubbard/PyReconstruct`.
- In a uv checkout, run `git pull`, then `uv run PyReconstruct`, which re-syncs
  `.venv` to the lockfile. With an editable install (`pip install -e .`),
  `git pull` is usually all you need, since the working tree is what runs.
- After the Linux source installer, **Help ▸ Check for updates…** checks its
  release channel and shows the command that reinstalls it.
- In an environment that has `pip` (a plain `venv`), **Help ▸ Check for
  updates…** asks for a Git branch, starting with your saved choice or `main`,
  then reinstalls PyReconstruct from it with `pip` and restarts.
  `PyReconstruct --update` reinstalls the branch it detects, or `main` if it
  finds none, and `PyReconstruct --switch <branch>` reinstalls from the branch
  you name. The uv environments above have no `pip`, so all of this fails there
  and PyReconstruct stays as it was. Update those with the uv commands above.

A source install on `main` is the supported way to follow every commit.

---

## 3. Core concepts

PyReconstruct is organized around serial-section microscopy: a block of tissue is
cut into an ordered stack of thin sections, each imaged, and structures are traced
through the stack.

### Key terms

- **Series**: a complete project, made of an ordered set of sections plus
  series-wide settings. You work on one series at a time. A series is stored as
  a single `.jser` file ([The `.jser` file](#the-jser-file)).
- **Section**: one cross-section in the stack. Each section has a number, a
  background **image**, a **magnification** (`mag`, also called the calibration,
  in µm per image pixel), a **thickness** (in µm), brightness/contrast, and its
  own set of traces.
- **Trace**: a single connected shape or curve drawn on one section. A trace can
  be **closed** (an outline enclosing area, such as a cell cross-section) or
  **open** (a curve with length but no enclosed area, such as a process or a
  measurement line).
- **Contour**: all traces with the same name **on a single section**.
- **Object**: all traces with the same name **anywhere in the series**. Objects
  are what you reconstruct in 3D and measure in the
  [Object list](#object-list). No separate step makes an object: traces that
  share a name are one object.
- **Z-trace**: a single curve that runs **across sections** (each point has a
  section number), used to measure distances through the volume.
- **Flag**: a labeled, optionally colored marker placed at a point on a section,
  with comments and a resolved/unresolved state. Use flags for to-do notes,
  questions, and review.
- **Transform**: a section's affine transform, six numbers `a b c d e f`: `a b d
  e` give rotation/shear/scale and `c f` give x/y translation. The **same**
  transform is applied to the section's image *and* its traces, so traces stay
  fixed to the image.
- **Alignment**: a named set of per-section transforms across the series. A
  series can have several alignments and you can switch between them
  ([Alignment](#10-alignment)).
- **Host / inhabitant**: an optional parent/child relationship between objects.
  One object (the inhabitant) can be hosted by another. Hosts keep related
  structures organized and group them in the 3D scene.

### The `.jser` file

A `.jser` file is a JSON document with the series-level settings, the
per-section data (including each section's image filename, magnification, and
thickness), and the edit history.

**The `.jser` does not contain the images themselves.** It stores their
filenames, and the image files stay in the series' image folder. If you move or
share a series, take the images along
([Opening an existing series](#opening-an-existing-series) says how
PyReconstruct finds them again).

While a series is open, PyReconstruct unpacks it into a hidden working folder
next to the `.jser` and repacks it when you save. Your unsaved work is in that
folder, so don't move or delete it.

### Images and Zarr

Section images can be **JPG/JPEG, PNG, TIF/TIFF, or BMP**.

For large images, PyReconstruct can use multiscale **Zarr** image stores, which
load only the parts of the image needed for the current view rather than the
whole image on every section change. To convert a series' images, see
[Image directory and Zarr conversion](#image-directory-and-zarr-conversion).

---

## 4. Opening and creating a series

### The welcome series

When PyReconstruct starts with no file, it opens the **welcome series**, a small
demo you can use to try the tools. Changes to it can't be saved or backed up,
and PyReconstruct closes it without asking. Create or open a series of your own
to keep your work.

PyReconstruct records a **username** with the edits you make. It starts as your
computer login name; change it anytime under **File ▸ Change username…**.

![The main window on first launch, showing the welcome series: a PyReconstruct logo image on the field, with the tool palette on the right and the trace palette at the bottom.](assets/images/user-guide/04-welcome-series.png)

### Opening an existing series

**File ▸ Open series…** (`Cmd+O`) opens a `.jser` file.

**File ▸ Open recent series** lists the last ten series you opened, newest
first, without the one already open or paths that no longer exist. **Clear
recents** empties the list.

**File ▸ Close series** returns to the welcome series. It doesn't quit
PyReconstruct.

<figure class="clip" markdown>

![Clip: over the welcome series, the pointer opens the File menu and clicks Open series…, and the shapes1 test series opens on section 0.](assets/images/user-guide/04-open-series-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/04-open-series.mp4){ .clip-src }

<figcaption markdown>**File ▸ Open series…**, then pick the `.jser` file. The file dialog is left out here.</figcaption>
</figure>

![A small test series open on section 0: a star, a circle, a triangle, a diamond and a rectangle traced over a gray image.](assets/images/user-guide/04-series-open.png)

If PyReconstruct can't find a series' images when it opens, it looks for the
current section's image file next to the `.jser`. If that isn't there either,
it asks "Images not found. Would you like to locate them?" Choose **Yes** to
pick the image folder, or **No** to open without the images. You can pick the
folder or Zarr later with **Series ▸ Images ▸ Find/change image directory**.

A series with no series code asks for one when it opens
([step 6 below](#creating-a-new-series-from-images)).

#### Recovering an unsaved session

If PyReconstruct stops unexpectedly (a crash, for example) and leaves its
working folder behind, it can recover the work recorded there. The next time you
open that series, it asks "An unsaved version of this series has been found.
Would you like to open it?" This is only for a crash: if you choose not to save
when you close a series, the unsaved work is gone.

- **Yes** opens the unsaved work. Check it, then save.
- **No** deletes the unsaved work for good and opens the series as last saved.
  If you aren't sure, click **Yes**.

Sometimes PyReconstruct can't tell which file in the working folder is which
section, for example when the series file lists a file that is missing or lists
a section or a file number twice, or when more than one file has a section's
file number. Then it says why, in place of that question, and offers two
choices:

- **Open last saved** moves the working folder aside, whole, to the path the
  message shows, and opens the series as last saved. PyReconstruct doesn't
  delete that folder.
- **Cancel** opens nothing and leaves the working folder as it is.

If PyReconstruct can't move the folder aside, it says so and opens nothing.
Don't delete the working folder: it may contain unsaved changes. Check that you
have permission to rename folders where the series is saved, then open the
series again.

If PyReconstruct can't read the series file in the working folder, which lists
its section files, or another file there it needs to check that list, or the
folder has series files only under other names, it says the unsaved version
can't be opened, in place of that question. It opens nothing and leaves the
folder as it is. Don't delete or rename anything in it, and back it up before
troubleshooting. PyReconstruct reads and saves the series file by the series'
own name. A copy or a link under another name, even one that differs only in
capitals, is never used in its place.

If the series is open in another PyReconstruct window, PyReconstruct shows
**Series In Use** and doesn't open it, since two windows writing one series can
corrupt it. Close it there first. Just after a crash, wait ten seconds and try
again.

### Creating a new series from images

1. Choose **File ▸ New series ▸ From images…** (`Cmd+N`).
2. Pick the section images. PyReconstruct sorts their filenames as text and
   numbers the sections from 0 in that order. As text, `s10.tif` comes before
   `s2.tif`, so use zero-padded names such as `s002.tif` and `s010.tif`.
3. Type a name for the series.
4. Enter your images' calibration in µm per pixel. The box starts at **0.002**
   (2 nm per pixel).
5. Enter your section thickness in µm. The box starts at **0.05**. Thickness
   feeds the volume and flat-area calculations in the Object list.
6. The series opens, and a **Series Code** box asks for a short code that
   identifies this series whatever its file is called. PyReconstruct may suggest
   one from the name. Keep it or type your own, then click **OK**; the box has
   no Cancel. To change it later, use
   **Series ▸ Series code ▸ Set series code…**.
7. A notice shows the calibration and section thickness so you can check them.
8. Choose where to save the `.jser`.

![The New Series prompt "Enter image calibration (µm/px)", with the default 0.002000, and Cancel and OK buttons.](assets/images/user-guide/04-new-series-calibration.png)

To change the calibration later, use
**Series ▸ Calibration ▸ Manually set pixel mag…**.

### Other ways to create a series

Also under **File ▸ New series**:

- **From scaled images…** builds from an existing scaled Zarr directory (expects
  a `scale_1` folder), then runs the same name/calibration/thickness prompts.
- **From legacy .ser…** creates a series from legacy *Reconstruct* XML `.ser` files.
  It keeps the calibration in those files and shows it in the same notice. A
  section with no image takes the calibration the other sections use.
- **From neuroglancer zarr…** creates a series from a Neuroglancer Zarr.

### Image directory and Zarr conversion

Under **Series ▸ Images**:

- **Find/change image directory** sets the folder, or the Zarr, that the series
  reads its images from. The choice is saved with the series.
- **Convert to scaled images** writes the series' images into a new scaled
  Zarr. Choose a name that isn't in use; PyReconstruct adds `.zarr` if the
  name doesn't end in `zarr`. If that path already exists, PyReconstruct says
  "The output path already exists" and converts nothing, so try again with
  another name. The conversion runs in its own **Zarr converter** window; keep
  it open until it says "Zarr processing done". The series still reads its
  original images afterward. To switch, choose the new Zarr with
  **Find/change image directory**.
- **Update image scales** adds the missing smaller image scales to a Zarr with
  `scale_N` folders. It leaves the existing ones as they are, and it can't
  update the older layout with images at the top level.

### When a Zarr names its images differently

A Zarr made from a series' images may name them differently from the series,
for example `IMG_000.tif` in the series and `000_IMG_grid000.tif` in the Zarr.
The series then shows no images, even with the right Zarr chosen.

Choose the Zarr in **Series ▸ Images ▸ Find/change image directory**. If none of
the series' image names is in the Zarr, PyReconstruct tries to pair each section
with one Zarr image by the number in its image name:

- It uses the first or the last number in each name. Zero padding does not
  count, so `001` and `1` are the same number.
- Both sides must have the same numbers, each once. An extra image, a missing
  image or an offset (for example images numbered 1 to 100 against 0 to 99) is
  refused.
- If the first and the last number both fit but pair the images differently,
  the match is refused, since which one is meant is not clear.
- The pairing uses the number in the series' own image name, not the section
  number. After you insert, remove or reorder sections, the two can differ.

If the names cannot be paired, a message says why and no names change. If even
one series image name is already in the Zarr, PyReconstruct treats the rest as
missing images and offers no pairing.

If the names pair, a **Match Image Names** window lists each section with its
current image name and the Zarr name it would get. It draws a few sections'
traces over the proposed images so you can check the fit by eye. Sections whose
image number is not their section number are flagged and drawn first.

- **Use these names** gives each section its Zarr image name. The series file
  changes when you save.
- **Cancel** changes no names. The series still points at the chosen Zarr, so
  its images still do not show.

Matching the names renames, moves and writes nothing in the Zarr, so other
series that use it are not affected. If the Zarr
has a `scale_1` folder but no smaller image scales, PyReconstruct may then ask
whether to add them. **Yes** writes those scales into the Zarr, and **No**
leaves it as it is. A Zarr with its images at the top level is shown without
this offer.

---

## 5. The main window and navigation

The main window shows the current section's image with its traces drawn on top
(the **field**). Floating overlays sit on the field: the **tool palette** (the
column of tool buttons, top right by default), the **trace palette** (the
preset buttons, bottom center), the section buttons, the brightness/contrast
sliders, and a scale bar. Drag any of them to move it
([getting one back](#showing-and-hiding-interface-elements)).

![The main window with its parts labeled: the field, the tool palette at the top right, the brightness and contrast sliders, the section buttons at the bottom right, the trace palette at the bottom center, and the scale bar at the bottom left.](assets/images/user-guide/05-main-window-labeled.png)

### Moving between sections

- `Page Up` / `Page Down`: next / previous section.
- Mouse wheel over the field: up for the next section, down for the previous,
  in any tool.
- Trackpad over the field: swipe with two fingers. If the sections go the
  wrong way, change **Reverse trackpad section scrolling** under **Series ▸
  Options… ▸ User/Series**. It's on by default on macOS, is saved on this
  computer, and doesn't affect a mouse wheel or zooming.
- **Section ▸ Go to section…** (`Cmd+G`): jump to a section number.

<figure class="clip" markdown>

![Clip: the pointer clicks the up arrow button at the bottom right and section 1 shows, then clicks the down arrow and section 0 is back.](assets/images/user-guide/05-move-between-sections-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/05-move-between-sections.mp4){ .clip-src }

<figcaption markdown>**Click ▲ for the next section and ▼ for the previous one.**</figcaption>
</figure>

### Panning and zooming (in any tool)

- **Zoom** about the pointer: hold `Cmd` while you turn the mouse wheel or
  swipe with two fingers on a trackpad.
- **Pan**: press the middle mouse button and drag. With no middle button, as
  on a trackpad, use the [Pan/Zoom](#panzoom-z) tool.
- `Home` fits the view to the image. **View ▸ View magnification…** sets an
  exact zoom, for a consistent figure scale.

### Brightness and contrast

The sliders at the right change the current section, as do the keys: `=`
and `-` raise and lower brightness, `]` and `[` contrast (also under **Edit ▸
Brightness/contrast**). A series can keep several sets of these values,
called profiles: see **Series ▸ Brightness/contrast profiles…**. The values
a series starts with are the **original** profile, which can't be renamed or
removed. A section file can hold a profile with values outside -100 to 100,
or with values that aren't two numbers. A section with a profile in range is
shown with one of those. Otherwise PyReconstruct draws any two numbers as
stored, and a slider past 100 sits at its end. If the section a series opens
on lacks the saved profile, or holds it out of range beside one in range,
PyReconstruct uses another profile on that section, if one has two finite
numbers. It uses a profile in range whenever the section has one. The status
bar shows the profile's name, and the palette shows its values. You can't
select a profile that isn't two numbers, or one out of range where the section
has one in range: PyReconstruct says why and keeps the current profile. If it
refuses the profile you selected in the profiles dialog, or can't check it in
the section file, it leaves the other changes in the dialog unapplied.

Before the first brightness or contrast change to a profile in an open series,
**Preserve Profile** asks whether to work in a copy. **Yes** asks for a name and
switches to a copy, so the original stays as it was. **No** changes the current
profile and first keeps a copy, named like `original (backup)`. **Cancel**
changes nothing. To change the current profile without the question or a backup,
check **Change the current profile without asking or saving a backup** under
**Series ▸ Options… ▸ View**. PyReconstruct then keeps no copy of the earlier
values. Alignment changes still ask.

To set several sections at once, select them in the Section list, right-click
and choose from **Brightness/contrast**. **Reset to 0, 0** shows each image as
it was acquired. **Edit ▸ Undo** takes back the change on every section.

Sections can differ in brightness and contrast even at the same values. To
give them the same look, select the sections in the Section list (or all of
them), right-click and choose **Brightness/contrast ▸ Optimize…**.
PyReconstruct measures each selected section's image, leaving out black where
a section has no image, and matches every one to their median look in a
profile named **uniform**, then switches to it. A blank or near-white section
keeps its values, and PyReconstruct names those afterward. The images are not
changed, and the original profile keeps its values. A series opens with the
profile it was saved with, so it opens with uniform until you switch. Running
it again replaces the uniform values. **Edit ▸ Undo** takes back the whole run.

**File ▸ Export series ▸ To Neuroglancer (Zarr)…** writes the images without
brightness or contrast. To write them as the field shows them in the current
profile, for example to train or run a model on images that look alike, check
**Apply brightness/contrast** in its dialog. The export saves the series first.
If an exported section lacks the current profile, holds it as anything but
two numbers, or holds it with values outside -100 to 100 while the field
shows another profile there, the export stops before it writes or replaces
the Zarr.

### Scale bar

PyReconstruct picks a scale bar length that fits the room the other overlays
leave, and the label shows it. Zoomed far out, with no room for the label,
the bar is hidden.

To type a length, right-click the bar and choose **Set the scale bar
length…**. If that length would cover the other overlays, PyReconstruct draws
it shorter in steps of ten (3.2 µm becomes 0.32 µm, then 0.032 µm) until it
fits, or hides the bar if none fits. The typed length is kept and is drawn
again when the room comes back. **Size the scale bar automatically**, in the
same menu, goes back to an automatic length.

### Showing and hiding interface elements

**View** has a checkbox for each of **Trace palette**, **Section increment
buttons**, **Brightness/contrast sliders** and **Scale bar**, and **View ▸
Palette ▸ Reset palette position** puts every overlay back where it started.

**View ▸ Left handed** swaps the tracing-pencil cursor side.

### Theme

**View ▸ Change theme…** offers **Default** and **Dark**. Or set it under
**Series ▸ Options… ▸ View**.

![The main window in the Dark theme: the menu bar, status bar and palette buttons turn dark gray.](assets/images/user-guide/05-dark-theme.png)

---

## 6. The tool palette

Click a button in the tool palette, or press its key, to switch tools.
Right-click the Pointer, Knife, Closed Trace, Open Trace, Grid or Flag button
for that tool's settings.

In every tool except Pan/Zoom and Ztool, right-click the field to open the
field menu ([Working with traces](#8-working-with-traces)). While a clicked
line or a host link is under way, the right-click finishes the line or cancels
the link instead, and a right-click on a flag opens that flag.

![The tool palette column, each button labeled with its tool and default shortcut, as in the table below.](assets/images/user-guide/06-tool-palette-labeled.png)

<!-- generated: tools (from PyReconstruct's source; to update, run: python3 scripts/docs_tables.py --write) -->
The palette has eleven tools, top to bottom:

| Tool | Key |
|---|---|
| Pointer | `P` |
| Pan/Zoom | `Z` |
| Knife | `K` |
| Scissors | `Shift+K` |
| Closed Trace | `C` |
| Open Trace | `O` |
| Stamp | `S` |
| Grid | `G` |
| Flag | `F` |
| Host | `Q` |
| Ztool | (none) |
<!-- /generated: tools -->

### Pointer (`P`)

Selects and moves traces, z-trace points, and flags.

- Click a trace to select or deselect it.
- Click and drag on empty space to draw a selection region: by default a
  freehand lasso that selects only the traces entirely inside it. Right-click
  the Pointer button to switch between **Rectangle** and **Lasso**, or to have
  the region select every trace it touches.
- Click and drag a selected trace to move all selected items together.

![The Pointer settings dialog: Shape (Rectangle or Lasso), Select (All touched traces or Only completed encircled traces), and Display closest field item.](assets/images/user-guide/06-pointer-options.png)

### Pan/Zoom (`Z`)

- Drag with the left button to pan.
- Drag up or down with the right button to zoom.

### Knife (`K`)

Slices selected traces along a freehand line.

- Select the traces to cut first (they must share one object name and be all
  open or all closed), then drag the Knife across them.
- A piece smaller than 1% of the trace it came from is thrown away. To keep
  small pieces, right-click the Knife button and lower **% original trace**
  (default **1.0**). **Smooth cuts** is in the same dialog.
- A closed trace whose outline crosses itself can't be cut: PyReconstruct says
  so and cuts nothing. Redraw the crossing with the
  [Scissors](#scissors-shiftk) tool, or for autosegmented traces try **Series ▸
  Clean up ▸ Repair self-crossing traces…**.
- A right-click part way through a cut is ignored, so a tablet pen's side
  button set to right-click can't cancel the stroke. Clear **Ignore the other
  mouse buttons** in the same dialog and that right-click abandons the cut and
  opens the field menu.

![The Knife settings dialog: % original trace set to 1.0, Smooth cuts, and Ignore the other mouse buttons, which is checked.](assets/images/user-guide/06-knife-options.png)

### Scissors (`Shift+K`)

Reopens a trace so you can redraw part of it. Click near the part to replace,
and the trace becomes a line of points that ends at the nearest point. Press
`Backspace` to remove points from that end, click to place new ones, and
right-click to finish. On an open trace the click also removes the shorter
side.

### Closed Trace (`C`) and Open Trace (`O`)

Draw new [closed or open](#key-terms) traces with the selected preset's name
and color.

<figure class="clip" markdown>

![Clip: the pointer clicks the Closed Trace button, drags a loop beside the star and lets go, and the new orange trace stays selected.](assets/images/user-guide/06-draw-closed-trace-poster.png){ data-width="1280" data-height="720" }

[▶ 8 s · loops](assets/videos/user-guide/06-draw-closed-trace.mp4){ .clip-src }

<figcaption markdown>**Click Closed Trace (or press `C`), then drag a loop and let go.** The trace takes the selected preset's name and color.</figcaption>
</figure>

#### Drawing modes

Right-click either button to choose the drawing **mode**:

- **Scribble**: hold and drag to draw freehand; release to finish.
- **Poly**: click to place each point; right-click to finish; `Backspace`
  removes the last point.
- **Combo** (the default): a click with the pointer held still starts a
  clicked line, however long the button is held; a press and drag scribbles.

![The Closed Trace settings dialog: Mode (Scribble, Poly or Combo), Closed Trace Shape (Trace, Rectangle or Ellipse), Automatically merge overlapping traces, and Apply rolling average while scribbling.](assets/images/user-guide/06-closed-trace-mode-dialog.png)

#### Shapes and merging

For **Closed Trace** you can also pick a fixed **shape** (freehand **Trace**,
**Rectangle**, or **Ellipse**; drag to size). **Automatically merge overlapping
traces** merges a new closed trace with the closed traces it overlaps, when
they have the same name and are both positive or both negative. **Only merge
selected traces** is checked by default, so only selected traces merge; clear
it to include unselected traces. Hidden traces are left alone unless **Toggle
show all** is on. **Apply rolling average while scribbling** smooths a scribbled
line when you release the mouse button.

![A new closed trace, drawn freehand in orange beside the star.](assets/images/user-guide/06-closed-trace-drawn.png)

### Stamp (`S`)

Places a copy of the selected preset's shape.

- Click to drop one stamp centered on the pointer, at the preset's stamp
  radius.
- Click and drag to set the size of that stamp (diameter = drag distance).

Right-click the preset to set its shape and radius ([Presets](#presets)).

### Grid (`G`)

Click to place a rectangular array of traces. Right-click the Grid button to
set the **Element size**, the **Distance** between elements and the **Number**
of elements, each in X and Y. With **Sampling frame** checked (the default),
each element is a counting frame for stereology: a red exclusion line and a
green inclusion line. Clear it and each element is a copy of the selected
preset's shape, stretched to the element size.

![The Grid settings dialog: element size, distance and number in X and Y, and Sampling frame, which is checked.](assets/images/user-guide/06-grid-options.png)

### Flag (`F`)

Click to place a [flag](#key-terms), a `⚑` marker, and fill in its name, color
and an optional comment. Right-click the Flag button to set the default name
and color, the flag size, and which flags are shown: **All flags**, **Only
unresolved flags** (the default), or **No flags**.

![The dialog a click with the Flag tool opens: Name (flag_1), Color, and an empty Comment box.](assets/images/user-guide/06-flag-new.png)

![The Flag settings dialog: Default name, Default color, Size of all flags, and Display (All flags, Only unresolved flags or No flags).](assets/images/user-guide/06-flag-options.png)

Select and move flags with the Pointer tool. Right-click a flag to open its
dialog, where you can edit its name and color, add comments, and mark it
**Resolved**. The [Flag list](#flag-list) lists the flags of the whole series.

### Host (`Q`)

Sets [host](#key-terms) relationships between objects. Click a first trace (the
object that will be hosted), then click a second trace (its host); a line is
drawn between them while you choose. Right-click, or change tools, to cancel an
unfinished link. An object can't host itself, and two objects can't host each
other. Hosts are also a column in the [Object list](#object-list) and can be
set from its context menu.

### Z-trace tool

The **Ztool** button, the last in the palette, draws a
[z-trace](#key-terms). It has no keyboard shortcut. Click to place a point,
change sections with the mouse wheel, and click again. Right-click to finish;
an unfinished z-trace is still there when you come back to Ztool from another
tool. The z-trace takes the selected preset's name and color.

---

## 7. The trace palette

The trace palette is the block of preset buttons at the bottom of the window.
The selected preset gives new traces their name, color, tags and fill, and
the Stamp tool its shape and stamp radius. Its name is shown in its color
above the palette.

![The trace palette: two rows of ten preset buttons, with the selected preset's name, circle1, above them in orange.](assets/images/user-guide/07-trace-palette.png)

### Presets

- The default palette has **20 presets**, arranged as two rows of ten.
- Click a preset to select it, or use the number keys: `1` through `9` and `0`
  for the first ten, `Shift+1` through `Shift+0` for the next ten, whatever
  the layout.
- Right-click a preset (or press `Cmd` and its number, with `Shift` for the
  second ten) to edit its name, color, fill mode, tags, shape, and the
  **Stamp radius (microns)** the Stamp tool uses.
- To change the layout, set **Trace buttons per row** and **Tool columns** in
  **Series ▸ Options… ▸ View**. PyReconstruct remembers both across series and
  restarts. Buttons wrap or shrink to fit the window, and the window stops
  shrinking while every button can still be clicked. A preset name too long
  to fit is shown with its middle left out, so a number at the end stays
  visible. Point at the name to see all of it.

![The dialog a right-click on a preset opens: Name, Color, Shape, Fill, Stamp radius (microns), Trace Tags and Object Groups.](assets/images/user-guide/07-trace-palette-edit.png)

### Buttons beside the palette

The small buttons at the right of the palette number your presets:

- **+** and **-** raise or lower a number in curly brackets in a preset's
  name: `d{01}` draws traces named `d01` and, after **+**, `d02`.
- The ring buttons set what **+** and **-** change: every preset (linked
  rings, the default) or only the selected one (single ring).
- **☰** opens [every palette for editing](#managing-palettes), and **?** shows
  help.

A number in angle brackets goes up with each trace you draw: `sp<01>` names
its traces `sp01`, `sp02`, and so on.

### Managing palettes

A series can have more than one palette. **Series ▸ Trace palette ▸ Edit all
palettes…** (`Cmd+Shift+P`, or the **☰** button) opens them all, one tab each.
Each palette is a table with a row for each preset, in button order. Nothing
changes in the series until you press **OK**.

- Double-click a cell to edit it, or press `Enter`. **Color** opens a dialog.
- **Shape** and **Stamp Radius** are shown but can't be changed here, and
  **Paste** and **Fill down** leave them as they are. To change them,
  right-click the preset in the palette.
- Drag or `Shift`-click to select a rectangle of cells.
- **Copy** (`Cmd+C`) and **Paste** (`Cmd+V`) work within a palette, between
  palettes and with a spreadsheet. A paste starts at the top left of the
  selection. To paste one cell into many, select them all first.
- **Fill down** (`Cmd+D`) copies the top selected row into the rows below it.
  In names, the last number goes up by 1 and keeps its zeros: `d10_plen_01` is
  followed by `d10_plen_02`. For another step, type the first two names and
  select at least three rows: `d10_plen_02` and `d10_plen_04` are followed by
  `d10_plen_06`. A name with no number is copied as it is.
- **Add buttons** puts a copy of each selected preset below the selection.
  **Remove buttons** removes every selected row. A palette keeps at least one.
- **Undo** (`Cmd+Z`) and **Redo** take back one change at a time while the
  editor is open. Changes to the tabs count too.
- Click **+** to add a palette. Right-click a tab to rename, duplicate, move or
  delete that palette, or drag the tab to move it.

The number keys pick the first 20 presets. A key past the end of a shorter
palette does nothing.

In the same menu, **Reset current palette** restores the default presets,
**Export as CSV…** saves the current palette, and **Import from CSV…** adds a
file as a new palette.

**Edit ▸ Paste attributes to palette** (`Shift+G`) gives the selected preset
the name, color and radius of the first copied trace, or of the first selected
trace if the trace clipboard is empty. **Paste attributes to palette
(+shape)** (`Cmd+Shift+G`) also copies its shape, tags and fill. Neither works
in focus mode.

#### Palette CSV format

The `TagsJSON` column stores tags as a JSON list, such as
`["axon,1", "two words"]`. Imports also accept older files with space-separated
tags in a `Tags` column. Each row needs six columns and equal numbers of finite
X and Y coordinates, which must not all be the same point. The `Fill` column
needs a style (`none`, `transparent`, or `solid`) and a condition (`none`,
`selected`, `unselected`, or `always`), separated by a space. An invalid row
cancels the import without changing any palette.

---

## 8. Working with traces

Right-click the field to open the field menu. Its **Trace** submenu changes
the selected traces on the current section, so **Trace ▸ Edit attributes…**
(`Cmd+E`) renames only those traces, and they become a different object. To
rename an object throughout the series, choose **Object ▸ Edit attributes of
traces…** and leave its section range as it is, from the first section to the
last. For z-traces, choose **Ztrace ▸ Edit z-trace attributes…**.

### Editing selected traces

- **Edit attributes…** (`Cmd+E`): change name, color, tags and fill mode.
- **Merge traces** (`Shift+M`): merge the exteriors of selected closed traces
  with the same name and sign that overlap or touch. A selection containing
  both positive and negative traces is left unchanged.
- **Hide** (`Shift+H`): hide the selected traces. **View ▸ Unhide all traces**
  (`Cmd+U`) in the field menu unhides every trace on the current section.
- **Make negative** / **Make positive**: a negative trace cuts a hole in the
  traces of the same name, which comes off the object's area and 3D volume.
- **Cut**, **Copy** and **Paste** (`Cmd+X`, `Cmd+C`, `Cmd+V`). **Paste
  attributes** (`Cmd+Shift+V`; the older `Cmd+B` still works) applies the
  first copied trace's name, color, tags and fill mode to all selected traces.
- **Delete** (`Delete` or `Backspace`): delete the selected traces.

![The field context menu, opened on a selected star: Trace, Object, Ztrace, View and Series alignment submenus, then Cut, Copy, Copy to sections, Delete from sections, Paste, Paste attributes, Select all traces, Deselect all traces, Invert selection and Delete.](assets/images/user-guide/08-field-context-menu.png)

### Field menu and view toggles

Also in the field menu:

- **Select all traces** (`Cmd+A`) / **Deselect all traces** (`Cmd+D`). Hidden
  traces are left out unless **Toggle show all** is on.
- The **View** submenu has toggles; most put a colored border on the field:
    - **Toggle hide all** (`H`, red border) hides every trace, and **Toggle
      show all** (`A`, green border) shows every trace, hidden ones too.
      Neither changes which traces are hidden.
    - **Toggle section blend** (`Space`, cyan border) blends the current and
      last-viewed section to compare them.
    - **Toggle hide image** (`I`, magenta border) hides the image.
    - **Toggle focus mode** (`X`) turns [focus mode](#focus-mode) on and off.

### Finding a contour

**Section ▸ Find contour…** (`Shift+F`) finds a contour on the current
section. **Series ▸ Find first object contour…** (`Cmd+F`) jumps to an
object's first contour anywhere in the series.

Both move the view to the contour and select its traces that are shown. With
**Toggle show all** (`A`) on, they also select a trace in a hidden group, but
not one hidden by itself.

### Undo and redo

For an edit made in the field, **Undo** (`Cmd+Z`) and **Redo** (`Cmd+Y`) work
on the section showing, newest first. Undo doesn't reach an edit made in the
field on another section, so go back to that section first. An edit from the
[Flag list](#flag-list) can be undone from another section, even if you edited
only one flag.

An edit across several sections, such as renaming an object through a list or
the **Object** submenu, is one undo step. PyReconstruct may ask whether to undo
it on **All sections** or **Only this section**; the second leaves the change
on the other sections. It can also undo such a step without asking, on one
section or throughout the series, even from a section the edit didn't touch. So
look at what came back, and press `Cmd+Y` if you need to put it back.

You can't undo deleting sections or reordering sections, and each warns
before running. Imported palettes and
brightness/contrast profiles can't be undone either.

You can't undo a label import from a Zarr either, whether you choose **Series ▸
Import series data ▸ From neuroglancer zarr labels…**, right-click the overlay
and choose **Import labels**, or click **Import Contours**. An import that adds
labels also clears the undo history, so `Cmd+Z` can't take back an edit you
made before it.

When a hidden group keeps imported labels out of view, a message lists the
groups to turn on in **View ▸ Groups**. If **Toggle hide all** is on, turn it
off too. With **Toggle show all** on, hidden groups are shown and there's no
message about them.

### Focus mode

To work on one object, press `P`, then `Cmd+D` to clear the selection. Click
one of the object's traces and press `X` for focus mode.
PyReconstruct switches to the Pointer tool, shows that object in yellow and
every other trace in green, and selects the object's traces on each section
you go to. Only the traces that are shown are selected: a hidden trace, or one
in a hidden group, is left out, unless **Toggle show all** (`A`) is on. Turning
**Toggle show all** off deselects the hidden traces it was showing. If none of
the object's traces are shown, for example with **Toggle hide all** (`H`) on,
`X` doesn't turn focus mode on. Press `X` again to leave.

In focus mode a plain click doesn't select or deselect a trace, and a
`Cmd+click` changes which object a trace belongs to. Don't copy anything
(`Cmd+C`) while focus mode is on, because the `Cmd+click` uses whatever was
copied last. If you did, press `X` to leave focus mode, press `Cmd+D` to clear
the selection, click one of the object's traces and press `X` again.

- On one of the focused object's traces, the `Cmd+click` takes the trace out,
  into an object named `<object>_split`.
- On another object's trace, it selects the trace, or deselects it if it was
  selected. Then it gives every selected trace the name, color, tags and fill
  that focus mode copied when you turned it on. So a trace that wasn't selected
  joins the focused object, and one that was selected keeps its name.

Both edits can be undone. Before version 1.21.0 the click was a `Shift+click`;
change the modifier, or clear it to turn the click off, under **Help ▸
Shortcuts list**.

[Proofreading with focus mode](proofreading.md) goes through fixing split and
merge errors in an autosegmented object, with pictures.

### Duplicates

!!! note "Being tested in PyReconstruct Dev"
    Typing a new name in a row's **Name** cell, **Combine into** and its three
    choices, and **Keep the original traces under their old names** are being
    tested in PyReconstruct Dev. They come to PyReconstruct Stable with its next
    release. PyReconstruct Stable 1.26.0 keeps one trace under one of the row's
    names and deletes the others.

**Series ▸ Clean up ▸ Duplicates…** asks for an **Overlap threshold** (default
0.95) and whether to **check locked traces** (default off), then lists the
traces on one section whose outlines overlap that much, whether they share a
name or not, one row per structure.
In a row's **Name** cell, pick one of the row's names or type a new one; a name
that is already an object elsewhere in the series takes the row's traces into
that object. **Combine into** sets what combining a row does:

- **One trace, the most detailed** keeps one trace under the name, adds the tags
  of the other traces to it, and deletes the others. The trace kept is the one
  with the most points among those already under the name, or in the whole row
  for a new name.
- **All traces, renamed** gives every trace in the row the name and deletes
  none. The traces still overlap, so the next scan lists them again, under the
  one name.
- **One merged outline** joins the row's traces into one outline under the
  name, with the tags of every trace and the color of the most detailed one
  under the name (or in the whole row, for a new name), and deletes the
  traces. A row is left as it is when it has an open trace, mixes positive
  and negative traces, or does not merge into one outline that matches the
  traces' combined area; PyReconstruct says which rows and why.
  Check **Keep the original traces under their old names** to add the outline
  and delete nothing. That needs a name new to the row, and the originals are
  listed again on the next scan.

**Combine selected** and **Combine all** ask first. Each combine is one undo
step; if undo asks, choose **All sections** to put back everything the combine
changed. A row that would delete or rename a trace of a locked object, or add
a trace to one, is skipped, and PyReconstruct says which.

![The Duplicates list with three rows: star traced twice on section 0, tri01 and triangle on section 1 with its Name cell empty, and square traced twice on section 2; below it, Combine into set to One trace, the most detailed.](assets/images/user-guide/08-duplicates.png)

### Importing traces from another series

To bring objects or traces from one series into another, open the series that
should receive them. Save it, then make a copy of its `.jser` file: undo takes
back most of an import, but not all of it. Then choose **Series ▸ Import series
data ▸ From another series…** and pick the other `.jser`. If the two series'
average calibrations differ, PyReconstruct asks before it goes on.

On the **Traces** tab, check **Import traces**, then choose what comes in:

- **From section** and **to** limit the import to a range of sections. Both
  ends are included, and both must be sections of the open series. Sections
  the other series does not have are skipped.
- **Object regex filters** limits the import to the objects you name. Pick a
  name from the list or type one. Each entry must match the whole object name,
  so `d01` brings in `d01` only, and `d01.*` brings in `d01`, `d01_spine` and so
  on. Use **+** to add more names. Leave the list empty for every object,
  apart from any group limit below.
- **Restrict to obj groups** limits the import to objects in the groups you
  pick, as they are grouped in the other series. With both filters set, an
  object must pass both.
- **Import object attributes** also brings in object groups, hosts, user
  columns and 3D settings, but not
  [z-trace smoothing](#smoothing-an-object-along-a-z-trace).

The other options decide what happens where two traces of the same object
overlap on a section, one from each series. Hold the pointer on an option
with a `ˀ` for its tip.

- **Overlap threshold** sets how much two traces must overlap to count as the
  same trace. 0.95 suits most cases.
- **Above the threshold**, the two traces are the same trace. **Current series
  only** (the default) or **importing series only** keeps one and gives it the
  other's tags. **Both series** keeps both, so the object has duplicates.
- **Below the threshold**, the two traces overlap but differ. **Both series**
  (the default) keeps both. Picking one series deletes the other series'
  overlapping trace and flags each trace it deletes.
- **Flag conflicts** flags the traces the import could not sort out, such as
  the pairs **Both series** keeps below the threshold.
- **Check series histories** uses both series' histories to keep deletions
  and renames made in one series only. It can keep one series' version where
  the overlap choices alone would keep both; its tip says how it decides. If
  the two histories have no shared start, PyReconstruct says so and asks
  whether to go on with a plain merge of both series.

The other tabs bring in z-traces, flags, object groups, alignments, palettes
and brightness/contrast profiles from the same series in the same pass.

Click **OK**. Each tab's import can be its own undo step, so a traces and
flags import takes two undos (`Cmd+Z`), and the first takes back the flags.
When undo asks, pick **All sections**, or the other sections keep the import.
Some of what an import adds stays, such as imported tag sets, and undo does
not take back imported palettes or brightness/contrast profiles. To get the
series back as it was before the import, open the copy you made.

---

## 9. Data lists

The **Lists** menu opens the lists below and the series history. A list docks to
the left of the field; later lists become tabs beside it, and the same list can
be open twice. **View ▸ Show/Hide lists** (`Cmd+Option+S`) hides the docked lists
and brings them back. On the same computer, a series reopens with the lists it
had open when it closed, each with the filters it had. Someone you send the
series to starts with their own lists.

| List | Open with | Shows |
|---|---|---|
| **Object list** | `Cmd+Shift+O` | every object in the series, with quantities and attributes |
| **Object list of selected traces** | (no shortcut) | the objects with a trace selected in the field, with the same columns |
| **Trace list** | `Cmd+Shift+T` | traces on the **current section** |
| **Section list** | `Cmd+Shift+S` | every section |
| **Z-trace list** | `Cmd+Option+Z` | every z-trace |
| **Flag list** | `Cmd+Shift+F` | flags across the series |
| **Series history** | (no shortcut) | the edit history still stored in the series |

### Features shared by the lists

Each list has its own menu bar.

- **List ▸ Set columns…** chooses the columns and their order (**Columns ▸ Set
  columns…** in the Object list). PyReconstruct keeps your choice for this
  series, for your user account on this computer, with no need to save. The
  columns shown when you hover over a trace (**Series ▸ Options… ▸ View**) are
  kept the same way.
- **List ▸ Export…** writes the rows and columns shown to CSV.
- **List ▸ Refresh** reloads the list. The Object list also updates as you
  trace.
- Most lists have a **Filter** menu. A name filter is a regular expression that
  must match the name from start to end, with `#` for one digit: `d##` shows
  `d01` but not `d01sp01`, and `d##.*` shows both. Some lists also filter by
  group or tag.
- **`Delete` or `Backspace` deletes the selected objects, traces, sections,
  z-traces or flags from the series, not only their rows.** In the Object list
  that is every trace of the object, and PyReconstruct doesn't ask first. Undo
  (`Cmd+Z`) brings it back. Deleting sections asks first and can't be undone.
- `Cmd+C` copies the selected cells. Right-click a selection for the context
  menu.
- **Invert selection**, in every context menu, swaps selected and unselected
  among the rows shown. Rows a filter hides are left alone.

A series file also holds default columns for each list and for the hover
display. Anyone who opens the series without personal choices starts with
those defaults. To share your choices, use **Series ▸ List and hover columns
▸ Set as series default…** and save the series. **Series ▸ List and hover columns ▸ Use series default…** removes your
own columns for the series from this computer and shows its defaults again.
Each covers all five lists and the hover display. Your own columns follow the
series code, so a newer copy of the same series opens with them too. An older
PyReconstruct shows the series defaults.

![The Object list docked to the left of the field, with its List, Selection, Filter, Find, Groups and Columns menus, and one row per object.](assets/images/user-guide/09-object-list.png)

### Object list

<figure class="clip" markdown>

![Clip: the pointer opens the Lists menu and clicks Object list, the list docks to the left of the field, and its close button puts it away.](assets/images/user-guide/09-open-object-list-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/user-guide/09-open-object-list.mp4){ .clip-src }

<figcaption markdown>**Lists ▸ Object list** docks the list beside the field. Its close button puts it away.</figcaption>
</figure>

Double-click a row to go to the object's first section. By default the list
shows **Name**, **Start** and **End** (first and last sections), **Host**,
**Groups**, **Locked** (blocks trace additions, deletions and edits; visibility
can still change, and the Trace list can ask to unlock first), **Last user**,
**Comment** and **3D** (check the box to put the object in the 3D scene). Turn
the rest on in
**Columns ▸ Set columns…**:
the measurements **Count** (number of traces), **Flat area**, **Volume** and
**Radius** (average over the traces), and **Superhosts**, **Trace tags**,
**Curate**, **Alignment** and **Configuration** (open, closed or mixed).
**Columns ▸ Create categorical column…** adds your own.

- **Flat area** adds the area of each closed trace and, for each open trace, its
  length × its section's thickness ([how flat area is calculated](flat-area.md)).
  **Volume** adds each closed trace's area × its section's thickness.
- The context menu acts on the object on every section: **Edit attributes of
  traces…**, **Object attributes** (comment, hosts, groups, alignment, lock),
  **Operations** (copy, edit radius or shape, smooth, split into individual
  objects, hide), **Set curation**, **3D**
  ([3D reconstruction](#11-3d-reconstruction)), **Create ztrace**, **View
  history** and **Delete**.
- The **Filter** menu has regex, group, tag, curation, configuration and host
  filters. **Filter ▸ Selected traces only** limits the list to the objects with
  a trace selected in the field, and the rows change with the selection.
- **Filter ▸ Regex filter…** has a Show field and a Hide field. An object is
  listed when its name matches a Show line and no Hide line. With Show empty,
  Hide `d03` lists every object except `d03`.
- **Find ▸ Go to first contour** and **Go to last contour** go to the object's
  first and last sections.
- An object's curation status is blank, *Needs curation* or *Curated*; set it
  with **Set curation**. **View ▸ Toggle curation in object lists**
  (`Cmd+Shift+C`) shows or hides the curation columns (**CR**, **Status**,
  **User**, **Date**) in every Object list.

**Series ▸ Restore object curation status from log** brings back curation that
no longer shows, for example after recovering an unsaved session. It gives each
object the status of its newest curation entry in the history still stored in the
series; it can't read entries moved out with **Series ▸ Log ▸ Offload log
history…**. It only fills gaps: a *Curated* object stays as it is, and no status
is cleared or lowered. One `Cmd+Z` undoes it.

### Trace list

Lists the traces on the current section and follows you between sections.
Double-click a trace to find it in the field. Columns: **Name**, **Tags**,
**Hidden**, **Closed**, **Length**, **Area**, **Radius**, and, once turned on in
**List ▸ Set columns…**, **Index**, **Centroid** and **Feret** diameters. **List
▸ Export all traces in series…** writes every trace in the series to CSV. The
context menu can edit/smooth/merge traces, set open/closed, make
negative/positive, hide, edit shape/radius, create a flag on a trace, and delete.

![The Trace list docked to the left of the field, with a row for each trace on the current section.](assets/images/user-guide/09-trace-list.png)

### Section list

!!! note "Being tested in PyReconstruct Dev"
    The **Comment**, **Alignment changed**, **Autoseg labels** and **Autoseg
    skipped** columns are being tested in PyReconstruct Dev. They come to PyReconstruct Stable with its
    next release.

Lists every section. Double-click a row to go to that section. Columns:
**Section** (number; calibration-grid sections are marked), **Thickness**,
**Locked**, **Brightness**, **Contrast** and **Image Source**. Opening a saved
series locks its sections ([Locking sections](#locking-sections)).

Four more columns are off until you turn them on in **List ▸ Set columns…**:

- **Comment** is a note for the section; double-click the cell to type one.
  Comments save with the series, and a locked section can still have one.
- **Alignment changed** shows when the section's transform in the current
  alignment last changed, in your computer's time zone. The list's title shows
  that alignment. A transform set before this column existed shows "Unknown".
- **Autoseg labels** says what the autoseg labels have on each section:
  "Labeled", "No labels", "Not in volume" (the section has no slice in them), or
  "Unreadable" (the Zarr, group or label data can't be read). It reads the
  Zarr and label group of the series' last **Series ▸ Import series data ▸ From
  neuroglancer zarr labels…**, the first group when you import several at once.
  **List ▸ Set autoseg labels…** lets you pick another group. PyReconstruct
  checks the folder and group metadata before saving your choice with the
  series. If that check fails, it tells you why and keeps your previous choice.
  The cells are blank until you import or pick labels. They read "Checking..."
  while PyReconstruct reads the label data, which can take longer over a
  network share. If the label data is damaged, a cell can read "Unreadable"
  even when the group passed the check. **List ▸ Refresh** reads the labels again.
  The series saves the Zarr's folder as it was on the computer that set it. On
  another computer that folder is usually missing and the cells read
  "Unreadable". **List ▸ Locate autoseg labels on this computer…** shows the
  saved folder and label group, then asks for your copy of that Zarr, which
  must hold the same label group. PyReconstruct keeps where your copy is for
  this series, for your user account on this computer, and the series file
  doesn't change. The series needs a series code for this. **List ▸ Use saved
  autoseg labels location** reads the saved folder again. A new import or
  **Set autoseg labels…** replaces the saved folder, and a copy located for the
  old one no longer applies.
- **Autoseg skipped** shows why an autosegmentation skipped the section, for a
  series whose autosegmentation pipeline records it. It is blank for every other
  section, and you can't edit it.

The context menu locks and unlocks sections, sets brightness and contrast (set,
increment, match the section in view, or optimize into the uniform profile),
edits thickness, comment and image source, inserts a section above or below,
copies the selected values, and deletes sections. **Modify ▸ Edit all image sources…** bulk-renames image
sources, and **Modify ▸ Reorder sections** renumbers the sections in order.
Deleting sections and **Reorder sections** can't be undone, and
PyReconstruct warns first.

**Insert section**, **Reorder sections** and **Delete sections** record the new
section numbers in the series file, and each section file keeps its name. If the
new section list needs a file number that more than one file in the working
folder has, PyReconstruct lists those files and stops. Don't delete or rename
them, and back up the working folder before troubleshooting.

![The Section list docked to the left of the field, with a row for each section: thickness, locked, brightness and contrast.](assets/images/user-guide/09-section-list.png)

![The Section list with the Comment, Alignment changed and Autoseg labels columns on: comments on sections 1 and 3, a change time on sections 1 to 3 and Unknown on 0 and 4, and Not in volume, Labeled or No labels on each section.](assets/images/user-guide/09-section-list-columns.png)

### Z-trace list

Lists all z-traces. Double-click a row to go to the z-trace's first point.
Columns: **Name**, **Start**, **End**, **Distance** (length), **Groups**,
**Alignment**. The context menu edits attributes, smooths, manages the z-trace
in 3D and in groups, changes its alignment, and deletes.

- **Find ▸ Go to first point** and **Go to last point** go to the z-trace's point
  on its **Start** or **End** section, whichever way it was drawn. The field
  centers on the point and, when z-traces are shown, selects it. In focus mode,
  which hides z-traces, the focused object is selected instead.

![The Z-trace list docked to the left of the field, with the name, start, end and distance of each z-trace.](assets/images/user-guide/09-ztrace-list.png)

### Flag list

Lists flags across the series; resolved flags are hidden by default. Columns:
**Section**, **Color**, **Flag** (name), **Last Comment** and, once turned on in
**List ▸ Set columns…**, **Resolved**. Double-click jumps to the flag. The
context menu opens the flag to view/edit and add comments, marks flags
resolved/unresolved, filters by color, copies, deletes, or deletes all flags with
a given name. The **Filter** menu has **Display resolved flags**, a name regex, a
color filter and a comment filter.

![The Flag list docked to the left of the field, with one flag: section 0, red, flag_1.](assets/images/user-guide/09-flag-list.png)

### Series history

**Lists ▸ Series history** opens a read-only **History** window (Date, Time, User,
Object, Sections, Event), newest first. The Object list's **View history** shows
the same window filtered to the selected objects. Long histories can be trimmed
with **Series ▸ Log ▸ Offload log history…**, which moves older entries to an
external CSV. If an offload fails, the series keeps its original history; fix
the error and retry.

From a source install, `PyReconstruct --check-history path/to/series.jser` lists
unreadable history rows. Give it a folder to check `.jser` files in its
subfolders too, excluding hidden files and folders. It changes nothing.

---

## 10. Alignment

The active [alignment](#key-terms) positions each section's image and traces,
and measurements use it unless an object has an alignment of its own. Switching
alignments leaves the image files and the stored trace coordinates as they are.

Every series includes a special **`no-alignment`** entry (the identity transform).
It can't be edited, renamed, or deleted, and you can't edit transforms while it is
active. Switch to another alignment first.

### Locking sections

Opening a saved series locks every section. Recovering an unsaved session keeps
that session's locks. Before you change a section's transform, unlock it:

- **Alignments ▸ Unlock current section** (`Cmd+Shift+U`) unlocks the current
  section.
- In the [Section list](#section-list), clear the **Locked** box, or select rows
  (`Cmd+A` selects all), right-click and choose **Unlock sections**. **Lock
  sections** locks them again.

A lock blocks changes to the section's transform through typed numbers,
keyboard nudges, **Estimate affine transform**, **Align by correlation** or
propagation. Keyboard nudges of the section and **Estimate affine transform** do
nothing and show no message. It also blocks the Section
list's thickness and image-source edits and deletion, and **Edit all image
sources…** and **Reorder sections** need every section unlocked. It doesn't block
brightness, contrast or comment changes, or **Alignments ▸ Import alignments**,
which writes its alignment on every section.

### Switching and managing alignments

- To switch, click **Alignment:** in the status bar and pick one, or right-click
  the field and pick one in the **Series alignment** submenu.
- **Alignments ▸ Edit alignments…** (`Cmd+Shift+A`) opens the alignment dialog.
  Pick an alignment and click **OK** to switch to it. **New…** copies the current
  alignment under a name you give; **Rename…** and **Remove** act on the one you
  picked. Nothing changes until you click **OK**.
- An object can have an alignment of its own: right-click it in the Object list
  and choose **Object attributes ▸ Change object alignment…**.

![The alignment dialog: a list of the alignments, default and no-alignment, with Remove, Rename and New buttons.](assets/images/user-guide/10-edit-alignments.png)

### Checking an alignment from the side

**Alignments ▸ Side view…** opens a window with cuts down through the stack. Each
section gives one row of image, the first section at the top. Where the sections
line up, shapes run smoothly from row to row. A section that is out of place
steps sideways.

Select a trace first and the cuts go through the middle of it. With nothing
selected they go through the middle of the view. The top picture cuts along x and
the one below along y, because a step along y doesn't show in a cut along x.

![The side view of a traced dendrite in two alignments. In its own alignment, on the left, the outline runs smoothly but the tissue far from it is broken up. In the default alignment, on the right, the outline and the tissue step sideways at the same sections.](assets/images/user-guide/10-side-view.png)

- **Alignment** and **Compare with** put two alignments next to each other. An
  object with an alignment of its own starts with that one on the left. An
  alignment fit to one object can be right there and wrong a few micrometers
  away, and the picture shows how far it holds.
- **Sections** and **Width** set how much to show. At first that is up to 50
  sections on each side of the current one, 10 µm wide.
- **Height** starts to scale, from the section thickness. A stretched picture
  says so in its corner.
- **Mark the object** marks each place where the object's trace crosses the cut.
- Point at a row to read its section number, and click it to go to that section.
- Blue is where there is no image: past its edge, a missing image file, or a
  section without that alignment. Point at it to read which.

The side view only reads the series. Clicking a row does what paging to that
section does, but not while propagation recording is on. After you edit a trace
or a transform, or insert or delete sections, click **Redraw**. It reads
everything again but never moves the cuts: they stay at the same place in the
tissue, also when you moved or deleted the trace you started from. To move them,
select a trace and choose **Side view…** again, which also sets the alignments
and the sections anew. Do the same after you delete the section you started
from. Large PNG and JPG files take longest to read, and **Cancel** keeps the
rows read so far.

### Adjusting a section's transform

Before the first manual or assisted transform adjustment to an existing
alignment in an open series, **Preserve Profile** asks whether to work in a
copy. **Yes** asks for a name and switches to a copy, so the original stays as
it was. **No** changes the current alignment and first keeps a copy, named like
`default (backup)`. **Cancel** changes nothing. Switching to another existing
alignment can bring the question back.

- **Alignments ▸ Edit transformation…** (`Cmd+T`): type the six transform numbers
  `a b c d e f`. On a locked section and in `no-alignment`, PyReconstruct refuses
  and says why.
- **Keyboard nudges**:
    - Arrow keys shift the section by the **Fine step**, `Cmd+arrow` by the
      **Finest step**, `Shift+arrow` by the **Coarse step** (set in **Series ▸
      Options… ▸ User/Series**). With traces or z-traces selected, the arrow keys
      move those instead, so press `Cmd+D` first.
    - `Cmd+Shift+Left` / `Cmd+Shift+Right` rotate the section about the pointer.
    - `F1` and `F2` scale the section in X and Y, `F3` and `F4` shear it; `Shift`
      reverses. Rotating, scaling and shearing change the section even when
      traces are selected.
    - On a locked section and in `no-alignment`, a nudge changes nothing and
      says why once, not on every key press.

![The Edit section transform prompt, with the identity transform 1 0 0 0 1 0.](assets/images/user-guide/10-edit-transformation.png)

### Assisted alignment

These two commands line the current section up with the *comparison section*,
the one you viewed just before it. So visit the section that's in the right
place, then the one to align.

- **Alignments ▸ Estimate affine transform** uses traces that mark the same
  landmarks on both sections. On the comparison section, select 3 or more traces
  of one name, one at a time. Go to the section to align, select the matching
  traces in the same order, and choose the command. PyReconstruct computes the
  affine transform that best maps one set of trace centers onto the other. The
  centers must not all lie on one straight line on either section. If the traces
  can't give a usable transform, PyReconstruct says so and keeps the current
  transform. With no comparison section the command does nothing. On a locked
  section or in `no-alignment`, it changes nothing and says why.
- **Alignments ▸ Align by correlation** (`Cmd+\`) shifts the current section
  until the part of its image in view lines up with the comparison section. It
  doesn't rotate or scale. It ignores pixels at or below the dark cutoff and at
  or above the bright cutoff, including black image borders. Set the cutoffs in
  **Series ▸ Options… ▸ User/Series**; the defaults are 5 and 250 on a 0 to 255
  scale. Display brightness and contrast don't affect it. When no reliable match
  is found, the section stays where it is and a message says why and what to
  try. On Windows, 1Password can use `Ctrl+\` for its own autofill shortcut,
  and then PyReconstruct never receives the key. If that happens, choose the
  command from the **Alignments** menu, or give it other keys in **Help ▸
  Shortcuts list** ([Keyboard shortcuts](#13-keyboard-shortcuts)). You can also
  change that shortcut in 1Password.

### Align by correlation, then propagate across a range

When a section and every section after it are off by the same shift, fix the
first and propagate the fix.

1. Unlock the sections to change ([Locking sections](#locking-sections));
   propagation skips locked ones.
2. Visit the last section that's in the right place, then the next one.
3. Press `Cmd+\` for **Align by correlation**. Answer **Preserve Profile** if it
   appears, then check the alignment before continuing. If PyReconstruct reports
   no reliable match, adjust the view and try again.
4. Choose **Alignments ▸ Propagate transform ▸ Start propagation recording**
   before leaving this section. A red dot shows on the field while recording.
   The recording includes the change you just made here, unless you undid it.
5. In **Alignments ▸ Propagate transform**, choose **Propagate to end** for the
   unlocked sections after this one, or **Propagate to start** for those before
   it. If some sections are locked, PyReconstruct asks whether to continue
   without them. For a shorter range, visit
   the sections yourself: each unlocked section gets the change once.
6. Choose **Alignments ▸ Propagate transform ▸ End propagation recording**.

Starting recording first also works: every transform change made while recording
is added, whether a correlation, a nudge or a typed transform.

### Importing transforms

**Alignments ▸ Import alignments**:

- **From another series (.jser)…**: choose a series, then which of its alignments
  to bring over and what to call each one here (each starts with its own name).
  Importing under a name this series already uses replaces that alignment on
  every section, and PyReconstruct lists the alignments at risk and asks first.
  Differing calibrations are flagged first, and transforms are rescaled to this
  series' pixel size. Sections missing from the other series get an identity
  transform.
- **From .txt file…**: one line per section, `section a b c d e f` (the integer
  section number followed by the six transform numbers). Every section number
  must exist in the series; the translation terms are interpreted in pixels and
  scaled by the section magnification. Blank lines are skipped. Any other line
  that doesn't fit, a number that isn't finite or a transform that can't be
  inverted stops the import with a message that gives the line, before any
  section's transform changes. A file with no transforms stops it too.
- **From SWiFT project…**: transforms from an AlignEM-SWiFT project, at the
  scale you choose. The number of transforms must match the number of sections.
  They go to the sections in order, so the series does not have to start at
  section 0. With `Includes cal grid` checked, the section marked as the cal grid
  gets the identity transform and the SWiFT stack goes to the other sections. If
  no section or more than one is marked, the first section gets it, and the
  message after the import says so.

Text and SWiFT imports use an alignment named after the file with the date
appended, and the series switches to that alignment after import. If the name
already exists, PyReconstruct asks whether to replace its transforms; **No**
keeps the existing transforms and the current alignment. Files with the same
name in different folders get the same alignment name when imported on the same
date.

Alignments are also one tab of **Series ▸ Import series data ▸ From another
series…**, which brings in traces, flags or palettes in the same pass
([Importing traces from another series](#importing-traces-from-another-series)).

---

## 11. 3D reconstruction

### Generating a 3D object

Open the Object list, select one or more objects, right-click and choose **3D ▸
Add to scene**. Checking an object's box in the **3D** column or a
`Shift+double-click` on its row does the same. The first time, this opens the 3D
scene window; after that, objects are added to the open scene. Meshes are built
in the background while the status bar shows "Generating 3D…". Z-traces are
added, as tubes, from the Z-trace list's context menu.

<figure class="clip walkthrough" markdown>

![Clip: the pointer opens Lists ▸ Object list, clicks ast01, Shift-clicks d01sp01 to select all four objects, right-clicks them and chooses 3D ▸ Add to scene; the 3D scene opens with a dendrite, its spine, an axon and an astroglial process.](assets/images/user-guide/11-add-to-scene-poster.png){ data-width="1280" data-height="720" }

[▶ 16 s · loops](assets/videos/user-guide/11-add-to-scene.mp4){ .clip-src }

<figcaption markdown>**Lists ▸ Object list**, click the first object, `Shift+click` the last, right-click the selection, then **3D ▸ Add to scene**. The series is a made-up one: d01 a dendrite, d01sp01 its spine, ax01 an axon, ast01 astroglia.</figcaption>
</figure>

![The 3D scene window with four objects as surfaces, a star, a triangle, a rectangle and a circle, and a gray one-micron scale cube.](assets/images/user-guide/11-3d-scene.png)

### Navigating the 3D scene

- `Left-drag` rotates, `Middle-drag` pans and `Right-drag` zooms. `Cmd+drag`
  also rotates.
- `Double-click` an object to jump the 2D field to that point on its section.
  This works for objects from the open series, not ones added from another.
- Click meshes to select them. With objects selected: arrow keys translate in X/Y,
  `Cmd+Up` and `Cmd+Down` translate in Z, `Shift+arrow`, `Cmd+Shift+Up` and
  `Cmd+Shift+Down` rotate. `Delete` or `Backspace` removes them from the scene,
  not from the series; `[` / `]` step their opacity.
- Set the camera along an axis with `X` / `Y` / `Z`, fit everything with `Home`
  ("Focus on all"), and center on the selection with `F`.
- Press `?` in the scene to open its shortcut help.

### 3D model types

Each object has a **3D Type**. To set it, right-click the object in the Object
list and choose **3D ▸ Edit 3D settings…**:

- **Surface** (default): a smoothed surface reconstructed from the object's traces
  (negative traces are subtracted, e.g. to hollow out a structure).
- **Spheres**: one sphere per trace, sized to the trace's radius (good for
  point-like or stamped objects).
- **Contours**: each trace rendered as a thin slab, showing the raw cross-sections.

The same dialog sets the object's **Opacity**, from 0 to 1.

### Smoothing an object along a z-trace

Sections that are off by a little give a jagged object in 3D. If you have a
z-trace through the object and a smoothed copy of it, PyReconstruct can take the
jumps out: it shifts each section of the object by the smoothed z-trace minus the
raw one.

1. In the Z-trace list, right-click the z-trace and choose **Smooth**. Leave
   **Create new ztrace** checked, so you keep the raw one.
2. In the Object list, right-click the object and choose **3D ▸ Smooth along
   z-trace…**. Select more than one object to shift them together, for example a
   dendrite and its spines.
3. Pick the **Raw z-trace** and the **Smoothed z-trace**. PyReconstruct shows the
   largest shift before it changes anything.

Only the 3D scene and exported meshes change. The traces, the alignment, the
lists and **3D ▸ Export quantitative data** stay as they are. In the scene, the
text for a smoothed object starts with its name and the smoothed z-trace's, and a
double-click still goes to the traces.

- The object and both z-traces need the same alignment.
- A section without a point on both z-traces gets a shift between those of the
  nearest sections that have one. Past the ends it gets the shift of the last one.
- If you edit either z-trace, the object is rebuilt with it. If you delete one,
  the object is no longer smoothed, and PyReconstruct tells you.
- **3D ▸ Remove z-trace smoothing** shows the object as traced again.
- The series file keeps the setting. An import from another series and a copy of
  the object leave it out.

### 3D quality settings

**Scene ▸ 3D settings…** in the scene window and **Series ▸ Options… ▸ View** in
the main window open the same controls:

- The **XY Resolution** slider goes from less detail (faster) to more detail
  (slower).
- **3D smoothing** is Humphrey (recommended), Mutable Diffusion Laplacian,
  Taubin or None, with a number of **Smoothing iterations**.
- **Screenshot resolution (dpi)** applies from the next screenshot on.
- **Auto-refresh edited objects** ([Scene window menus](#scene-window-menus)).

Changing the resolution, the smoothing or its iterations rebuilds the open
scene's meshes, those from other series included, and keeps their colors, opacity
and positions.

### Scene window menus

The scene window has its own menu bar:

- **Scale cube**: toggle a reference cube with the `C` key (or **Scale Cube ▸
  Display in scene**). Click it to select it, and move it like any object. Edit
  its **edge length (µm)**, color, opacity, and outline width via **Edit ▸ Edit
  attributes…** (`Cmd+E`).
- **Scene ▸ Refresh edited objects** (`Cmd+R`) rebuilds the objects whose traces
  you've edited. With **Scene ▸ Auto-refresh edited objects** on (the default),
  returning to the scene window does it for you. **Scene ▸ Reload selected**
  (`Cmd+Shift+R`) rebuilds only the selected objects and z-traces. Both keys
  work in the scene window.
- **Scene ▸ View ▸ Orthographic** is on in every new scene, so an object keeps
  the same size at any depth. Turn it off for perspective, where nearer objects
  look larger.
- **Scene ▸ Change background** sets the background color.
- **Scene ▸ Organize scene…** (`Cmd+Shift+H`) lines objects up side by side, by
  host group or individually.
- **Scene ▸ Set translate/rotate step…** sets the movement increments (default
  0.1 µm and 10°).
- **File ▸ Save scene…** saves the scene (objects, colors, camera) to a JSON
  file; **File ▸ Load scene…**, or **Series ▸ 3D ▸ Load 3D scene…** in the main
  window, opens it again. **File ▸ Add to scene** adds the objects of a saved
  scene, or objects from another series, to the open scene. The saved camera
  includes the projection and the orthographic zoom. A scene saved by an older
  version, without a projection, reopens in perspective.

### Saving images and exporting meshes

- **Scene ▸ Save scene screenshot…** saves a rendered image (PNG, JPG, TIF, or BMP)
  at the configured DPI.
- **Scene ▸ Export scene…** exports everything in the scene as one Wavefront
  `.obj` (with a `.mtl` material file). If either file already exists,
  PyReconstruct asks once before it replaces both; **Cancel** writes nothing.
- To export single objects, right-click them in the Object list and choose **3D
  ▸ Export meshes** and a format: **Wavefront (.obj)**, **Object File Format
  (.off)**, **Stanford PLY (.ply)**, **STL (.stl)** or **Collada (.dae)**.
  Surface and Spheres objects export; Contours objects and z-trace tubes don't.
  Collada needs the `pycollada` package, which the installers don't include;
  without it the item is disabled and reads **Collada (.dae) (not installed)**.
  An object [smoothed along a z-trace](#smoothing-an-object-along-a-z-trace) is
  exported with its shifts, and `_smooth-` and the z-trace's name are added to the
  file name.
- **3D ▸ Export quantitative data**, in the same menu, writes each object's
  surface area and volume to CSV. Contours objects are skipped, and PyReconstruct
  lists any object it couldn't measure. Smoothing along a z-trace never changes
  these numbers.
    - A Surface object's **surface area** is measured on its mesh, so check the mesh
      and the 3D quality settings first. Its **volume** is the **Volume** in the
      [Object list](#object-list): each closed trace's area × its section's thickness.
    - For Surface objects, open traces add no volume. An object with only open traces
      gets 0. A negative trace subtracts its whole area, even outside the object, so
      the total can be negative. Where two positive traces overlap, the shared area
      counts twice. A trace that crosses itself can count too little, so repair it
      first with **Series ▸ Clean up ▸ Repair self-crossing traces…**.
    - A Spheres object is measured from its trace radii.
    - Earlier versions measured a Surface object's volume on its mesh, which can
      read too high for curved and thin objects. Don't mix those volumes with new
      ones in one analysis. Export them again.

---

## 12. Saving and backups

### Saving

**File ▸ Save** (`Cmd+S`) writes the series to its `.jser` file. PyReconstruct
does **not** save on a timer, so save often. It asks before you close a series
with unsaved changes, and after a crash it offers to recover the session when
you open the series again
([Recovering an unsaved session](#recovering-an-unsaved-session)).

**File ▸ Save as…** saves the series to a new `.jser` file and goes on working
in that file. The old file stays as it was at your last save. For a spare
copy, make a backup instead.

!!! note "Being tested in PyReconstruct Dev"
    **Fast local copy for large series** (**Series ▸ Options… ▸ Files**) is
    being tested in PyReconstruct Dev, and is off unless you turn it on. With
    it on, **Save** can write to a copy on your computer and leave the `.jser`
    as it was. The `.jser` and its auto-backup are written when you close the
    series or choose **File ▸ Export series ▸ To .jser now**, so do one of
    those before you share the `.jser`.

### Backups

A backup saves the series as an ordinary `.jser` file in a folder you choose,
under a name you set up. It doesn't contain the images, so back those up
separately. There are two ways to make one:

- **File ▸ Backup ▸ Backup now…** (`Cmd+Shift+B`) writes a backup of the series
  as it is now, unsaved changes included, optionally with a comment in the file
  name. It doesn't save the series' own `.jser`. Use **File ▸ Save** for that.
- With auto-backup on (below), PyReconstruct writes a backup each time
  **Save** or **Save as…** writes the `.jser`.

#### Backup settings

Backups need a folder, so set one before your first backup.

1. Choose **File ▸ Backup ▸ Settings…** (or **Series ▸ Options… ▸ Backup**).
2. Under **My Defaults (all series)**, pick the **Backup Folder**, on separate
   storage from your working `.jser` if you can.
3. To back up on every save, check **Auto-backup (create backup on every
   save)** there too. Do this for active projects. Then click **OK**.

![The Backup Settings dialog: This Series, My Defaults (all series) with the backup folder and auto-backup, and Backup Naming with the example backup file name.](assets/images/user-guide/12-backup-settings.png)

Every series uses these defaults unless you clear **Use my defaults for this
series** and set its own folder and auto-backup under **This Series**. A series
that already had a backup folder or auto-backup of its own keeps them until you
check that box. The settings are stored on your computer, not in the `.jser`,
so set them again on another computer.

#### Backup file names

Under **Backup Naming**, check the parts of the name: **Prefix**, **Series**
(the series code), **Filename** (the series name), **Date**, **Time**, **User**
and **Suffix**, joined in that order by the **Delimiter**. The `?` beside
**Date** and **Time** shows their codes. **Example Backup File Name** shows the
name the backup gets. A name already taken gets a numeric suffix (`-01`, `-02`,
…). The naming is shared across all series.

#### If the backup folder is missing

If the backup folder is missing when a backup is due (for example a
disconnected network drive), PyReconstruct asks you to set it. The save itself
still goes through. If you don't set a valid folder, no backup is made and
auto-backup is turned off for that series, and it stays off when the folder is
back. To turn it on again, open the backup settings, set the folder and check
**Auto-backup (create backup on every save)** under **This Series**, or check
**Use my defaults for this series** if your defaults have auto-backup on.

#### Restoring a backup

To restore a backup, open it with **File ▸ Open series…**, then use **File ▸
Save as…** to save it where you keep the series. Otherwise your next save
overwrites the backup.

---

## 13. Keyboard shortcuts

These are the defaults, in the groups and words of **Help ▸ Shortcuts list**
(`?`). Each table gives the macOS keys in one column and the Windows and Linux
keys in the next.

To change a shortcut, click its box in the list, press the new keys and click
**OK**. Shortcuts shown as plain text, such as `Page Up`, `Page Down`, the
arrow keys and `?`, are fixed.

![The Shortcuts list: editable boxes for the shortcuts that can be changed, plain text for the fixed ones, and Reset Defaults, Cancel and OK buttons.](assets/images/user-guide/13-shortcuts-list.png)

<div class="key-tables" markdown>

<!-- generated: shortcuts (from PyReconstruct's source; to update, run: python3 scripts/docs_tables.py --write) -->
### General

| Action | macOS | Windows/Linux |
|---|---|---|
| Delete selected traces. Remove last point when polyline tracing or using scissors. Delete selected entry in lists. | `Delete/Backspace` | `Delete/Backspace` |
| Display keyboard shortcuts | `? (Shift+/)` | `? (Shift+/)` |
| View all options | `Cmd+,` | `Ctrl+,` |
| Display the next (higher) section | `Page Up` | `Page Up` |
| Display the preceding (lower) section | `Page Down` | `Page Down` |
| Switch between current and last viewed section | `/` | `/` |

### View

| Action | macOS | Windows/Linux |
|---|---|---|
| Focus mode | `X` | `X` |
| Hold and click in focus mode to split or incorporate a trace | `Cmd` | `Ctrl` |
| Toggle hide all (hide the trace layer) | `H` | `H` |
| Toggle show all (show hidden traces too) | `A` | `A` |
| Hide image | `I` | `I` |
| Decrease brightness | `-` | `-` |
| Increase brightness | `=` | `=` |
| Decrease contrast | `[` | `[` |
| Increase contrast | `]` | `]` |
| Section blend | `Space` | `Space` |
| Set view to image | `Home` | `Home` |

### Field Interactions

| Action | macOS | Windows/Linux |
|---|---|---|
| Select all traces on section, or all rows in a focused data list | `Cmd+A` | `Ctrl+A` |
| Deselect all traces on section, or all rows in a focused data list | `Cmd+D` | `Ctrl+D` |
| Invert which traces are selected on section, or which rows in a focused data list | `Cmd+Shift+I` | `Ctrl+Shift+I` |
| Edit attributes of selected trace(s) | `Cmd+E` | `Ctrl+E` |
| Smooth selection (traces, or objects over the object list) | `Cmd+Shift+R` | `Ctrl+Shift+R` |
| Merge selected traces | `Shift+M` | `Shift+M` |
| Merge attributes of selected traces | `Cmd+Shift+M` | `Ctrl+Shift+M` |
| Hide selected traces | `Shift+H` | `Shift+H` |
| Unhide all hidden traces on current section | `Cmd+U` | `Ctrl+U` |
| Set palette button's name, color and radius from first copied (else selected) trace | `Shift+G` | `Shift+G` |
| Set current palette button's attributes and shape from first copied (else selected) trace | `Cmd+Shift+G` | `Ctrl+Shift+G` |
| Set host(s) for selected trace(s) | `Cmd+Shift+H` | `Ctrl+Shift+H` |

### Edit

| Action | macOS | Windows/Linux |
|---|---|---|
| Undo | `Cmd+Z` | `Ctrl+Z` |
| Redo | `Cmd+Y` | `Ctrl+Y` |
| Copy selected traces, or selected cells in a focused data list | `Cmd+C` | `Ctrl+C` |
| Copy selected traces onto other sections | `Cmd+Option+C` | `Ctrl+Alt+C` |
| Delete selected trace name(s) from chosen sections | `Cmd+Option+X` | `Ctrl+Alt+X` |
| Add selected object(s) to the 3D scene | `Cmd+Shift+D` | `Ctrl+Shift+D` |
| Cut selected traces to clipboard | `Cmd+X` | `Ctrl+X` |
| Paste clipboard traces into section | `Cmd+V` | `Ctrl+V` |
| Apply first copied trace's name, color, tags and fill to selected trace(s) | `Cmd+Shift+V` | `Ctrl+Shift+V` |

### Navigate

| Action | macOS | Windows/Linux |
|---|---|---|
| Find first instance of a trace in the series | `Cmd+F` | `Ctrl+F` |
| Find a trace on the current section | `Shift+F` | `Shift+F` |
| Go to a specific section number | `Cmd+G` | `Ctrl+G` |
| Search the menus for a command | `Cmd+K` | `Ctrl+K` |

### File

| Action | macOS | Windows/Linux |
|---|---|---|
| Open a series file | `Cmd+O` | `Ctrl+O` |
| Save | `Cmd+S` | `Ctrl+S` |
| Backup now | `Cmd+Shift+B` | `Ctrl+Shift+B` |
| New series | `Cmd+N` | `Ctrl+N` |
| Restart | `Cmd+Option+R` | `Ctrl+Alt+R` |
| Quit | `Cmd+Q` | `Ctrl+Q` |

### Lists

| Action | macOS | Windows/Linux |
|---|---|---|
| Show or hide the lists | `Cmd+Option+S` | `Ctrl+Alt+S` |
| Open Object List | `Cmd+Shift+O` | `Ctrl+Shift+O` |
| Toggle curation columns in object list | `Cmd+Shift+C` | `Ctrl+Shift+C` |
| Open Trace List | `Cmd+Shift+T` | `Ctrl+Shift+T` |
| Open Z-trace List | `Cmd+Option+Z` | `Ctrl+Alt+Z` |
| Open Section List | `Cmd+Shift+S` | `Ctrl+Shift+S` |
| Open Flag List | `Cmd+Shift+F` | `Ctrl+Shift+F` |

### Alignment

| Action | macOS | Windows/Linux |
|---|---|---|
| Unlock current section | `Cmd+Shift+U` | `Ctrl+Shift+U` |
| Modify transform on current section | `Cmd+T` | `Ctrl+T` |
| Align by correlation | `Cmd+\` | `Ctrl+\` |
| Switch/modify alignments | `Cmd+Shift+A` | `Ctrl+Shift+A` |

### Trace Palette

| Action | macOS | Windows/Linux |
|---|---|---|
| Select a trace on the palette (Shift for presets 11 to 20) | `0-9, Shift+0-9` | `0-9, Shift+0-9` |
| Edit attributes of a single trace on the palette (Shift for presets 11 to 20) | `Cmd+0-9, Cmd+Shift+0-9` | `Ctrl+0-9, Ctrl+Shift+0-9` |
| Switch/modify palettes | `Cmd+Shift+P` | `Ctrl+Shift+P` |
| Increment palette buttons up (numbers in braces in preset names, such as {01} to {02}) | `Cmd+]` | `Ctrl+]` |
| Increment palette buttons down (numbers in braces in preset names, such as {02} to {01}) | `Cmd+[` | `Ctrl+[` |

### Movements

| Action | macOS | Windows/Linux |
|---|---|---|
| Translate selected traces, or the image when no trace is selected | `Left/Right/Up/Down` | `Left/Right/Up/Down` |
| Translate selected traces, or the image, by a small step | `Cmd+Left/Right/Up/Down` | `Ctrl+Left/Right/Up/Down` |
| Translate selected traces, or the image, by a large step | `Shift+Left/Right/Up/Down` | `Shift+Left/Right/Up/Down` |
| Rotate the section (image and traces) around the cursor | `Cmd+Shift+Left/Right` | `Ctrl+Shift+Left/Right` |
| Scale image in X and Y | `F1, Shift+F1, F2, Shift+F2` | `F1, Shift+F1, F2, Shift+F2` |
| Shear image in X and Y | `F3, Shift+F3, F4, Shift+F4` | `F3, Shift+F3, F4, Shift+F4` |

### Tool Palette

| Action | macOS | Windows/Linux |
|---|---|---|
| Use pointer tool | `P` | `P` |
| Use pan/zoom tool | `Z` | `Z` |
| Use knife tool | `K` | `K` |
| Use scissors tool | `Shift+K` | `Shift+K` |
| Use closed trace tool | `C` | `C` |
| Use open trace tool | `O` | `O` |
| Use stamp tool | `S` | `S` |
| Use grid tool | `G` | `G` |
| Use flag tool | `F` | `F` |
| Use host tool | `Q` | `Q` |

### 3D Scene

| Action | macOS | Windows/Linux |
|---|---|---|
| Display shortcuts in 3D scene | `? (Shift+/)` | `? (Shift+/)` |
<!-- /generated: shortcuts -->

</div>

---

## 14. Getting help

To find a command, press `Cmd+K` and type part of its name in the search box at
the top of the **Help** menu. Click a result to run it.

**Help ▸ Online resources** links to:

- this [PyReconstruct user guide](https://pyreconstruct.org/USER_GUIDE/),
- the [Harris lab wiki](https://pyreconstruct.org/harrislabwiki/) and its
  [PyReconstruct guide](https://cloud.wikis.utexas.edu/wiki/spaces/khlab/pages/53543200/PyReconstruct+user+guide),
- PyReconstruct's [source code](https://github.com/dustenhubbard/PyReconstruct),
- the [Kristen Harris Lab website](https://synapseweb.clm.utexas.edu/harrislab) and
  the [Atlas of Ultrastructural Neurocytology](https://synapseweb.clm.utexas.edu/atlas).

Found a bug, have a feature idea, or want to improve the docs? Please open an
issue on
**[GitHub Issues](https://github.com/dustenhubbard/PyReconstruct/issues)**.
**Help ▸ Diagnostics ▸ Report a bug…** and **Help ▸ Diagnostics ▸ Request a
feature…** open the form there with your version and OS already filled in.

If you report another way, choose **Help ▸ Diagnostics ▸ Copy diagnostic
report…**, click **Copy report to clipboard** and paste the report in.

If something goes wrong, a window shows an error report. **Report a bug on
GitHub** and **Email developers** fill in the report for you. PyReconstruct
replaces home folders it recognizes with `~` and your user name with `USER`
where it can. Names and paths can still appear, so check the text before you
send it. Either link can leave out the middle of a long report. **Copy report to
clipboard** keeps the full text, including file paths.

If PyReconstruct says it could not open your email program or web browser from
that window, write to `issues@pyreconstruct.org`. If the message has a **Copy
email text** button, click it and paste the report into your email. The copy has
every line, with home folders and your user name replaced the same way.

To write by email, choose **Help ▸ Diagnostics ▸ Email developers ▸ Bug
report…** or **Feature request…**. Your mail program opens a new email with a
few questions and your PyReconstruct version, operating system and Python
version filled in. Answer the questions, change anything you like, then send it.
You can also attach a short screen recording and say what you're doing as you
record. Check it for anything private first. PyReconstruct never records,
attaches or sends anything itself.

If PyReconstruct says it could not open your email program, write to
`issues@pyreconstruct.org`. If the message has a **Copy email text** button,
click it and paste the questions and setup details into your email. If neither
an email nor a message appears, write to the same address and paste in the
diagnostic report.

---

## Credits

PyReconstruct was created by Michael A. Chirillo, Julian N. Falco, Michael D.
Musslewhite, Larry F. Lindsey, and Kristen M. Harris (Kristen Harris Lab,
Department of Neuroscience, Center for Learning and Memory, **The University of
Texas at Austin**) and introduced in *PNAS* (2025). The upstream project is at
[SynapseWeb/PyReconstruct](https://github.com/SynapseWeb/PyReconstruct). It succeeds
the original **Reconstruct** by John C. Fiala.

This distribution is independently developed and maintained by **Dusten Hubbard**
(Kristen Harris Lab, **The University of Texas at Austin**). See the
[README](https://github.com/dustenhubbard/PyReconstruct/blob/main/README.md) for provenance, performance notes, and citation details, and
[CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md) to help improve PyReconstruct.
