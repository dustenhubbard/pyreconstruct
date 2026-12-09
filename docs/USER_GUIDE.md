# PyReconstruct User Guide

PyReconstruct is a desktop application for tracing, annotating, and
3D-reconstructing serial-section and volume electron-microscopy (EM) data. This
guide covers installing the app, opening and building a series, the tracing
tools, the data lists, alignment, 3D reconstruction, and backups.

This guide describes PyReconstruct as it currently behaves in this
distribution. **Help ▸ Online resources ▸ PyReconstruct user guide** opens
[this guide](https://pyreconstruct.org/USER_GUIDE/). **Help ▸ Online resources**
also links to the Harris lab wiki, and **Help ▸ Shortcuts list** lists the
current key bindings.

> **About screenshots.** The screenshots and clips show PyReconstruct on macOS
> with a small test series. They are shot from PyReconstruct itself, and shot
> again when PyReconstruct changes.
>
> Contributions of screenshots are welcome. See [CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md).

> **Shortcuts.** Key combinations shown here are the **defaults**. Almost all of
> them are rebindable under **Help ▸ Shortcuts list** (press `?`). A few menu
> shortcuts are fixed: `PgUp`/`PgDown` (section navigation) and `?` (the shortcuts
> list itself). This guide writes `Ctrl` and `Alt`; on macOS press `Cmd` and
> `Option`. [Keyboard shortcuts](#13-keyboard-shortcuts) lists both forms.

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
15. [Credits](#credits)

---

## 1. Installing PyReconstruct

There are two ways to install PyReconstruct: a one-click installer (recommended
for most users) or a from-source install with `pip` (for developers and other
platforms).

### One-click installers (Windows, macOS, and Linux)

Download the build for your platform from the current stable release, **v1.26.0**.
Windows, macOS, and the Linux AppImage include Python. Each link below downloads
that platform's installer directly; every build, its SHA-256 checksum, and past
versions are on the
**[Releases page](https://github.com/dustenhubbard/PyReconstruct/releases/latest)**.

- **Windows**:
  [`PyReconstruct-1.26.0-Windows-x86_64-Setup.exe`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-Windows-x86_64-Setup.exe).
  Choose **Install for me only** for a per-user install without administrator
  rights, or **Install for all users** for a shared install with an administrator
  prompt. From a terminal, `/CURRENTUSER` and `/ALLUSERS` select the same modes.
  In builds after 1.25.0, the installer adds the terminal commands to your PATH
  for a per-user install or the system PATH for all users. Open a new terminal
  to use them. Builds are unsigned for now, so Windows SmartScreen may warn that
  the publisher is unknown; choose **More info ▸ Run anyway**. Re-running a newer
  installer upgrades the existing installation. Choose the same mode and folder
  when upgrading.
- **macOS**: open the `.dmg` and drag **PyReconstruct** onto the **Applications**
  shortcut. PyReconstruct is signed and notarized by Apple, so the first launch
  shows the usual question for an app downloaded from the internet. Click **Open**.
  `/Applications` makes PyReconstruct available to all users. For a per-user
  install, drag PyReconstruct into `~/Applications` instead. Replacing a shared
  copy may require an administrator's approval.

  Versions before 1.24.0 were not signed. To open one of those, clear the
  quarantine flag once in Terminal:

  ```
  xattr -dr com.apple.quarantine /Applications/PyReconstruct.app
  ```

![The PyReconstruct installer window on macOS: the PyReconstruct app icon on the left, an arrow, and the Applications folder shortcut on the right.](assets/images/user-guide/01-macos-dmg-window.png)

Both macOS builds are native:
[`PyReconstruct-1.26.0-macOS-arm64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-arm64.dmg) for
Apple Silicon and
[`PyReconstruct-1.26.0-macOS-x86_64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-x86_64.dmg) for an
Intel Mac. The in-app updater serves each Mac its matching architecture.

- **Linux**: install the AppImage with one command:

  ```
  curl -fsSL https://pyreconstruct.org/install.sh | bash
  ```

  It needs no root and no Python. It adds a `pyreconstruct` command and a menu
  entry. Re-run it to update. For PyReconstruct Dev, end the command with
  `bash -s -- --dev`. To uninstall, end it with `bash -s -- --uninstall`. You can
  also download
  [`PyReconstruct-1.26.0-linux-x86_64.AppImage`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-linux-x86_64.AppImage)
  and run it directly, or install from source with a system
  **Python 3.11, 3.12 or 3.13**:

  ```
  curl -fsSL https://pyreconstruct.org/install-from-source.sh | bash
  ```

  If FUSE is missing, PyReconstruct still starts, only more slowly, and the
  installer names the package that speeds it up.

### From source (other platforms and developers)

PyReconstruct requires **Python 3.11, 3.12 or 3.13**. Its native dependencies are
tested on those versions (the project pins `>=3.11,<3.14`). Your
system `python3` may be newer, and installing against it will fail; the steps
below get you 3.11 without changing your system Python (use `--python 3.12` or
`--python 3.13` in place of `--python 3.11` for those). The recommended tool is
[uv](https://docs.astral.sh/uv/), which downloads Python 3.11 for you. Install
it with `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `brew install uv`).

For a quick, non-editable install into a fresh 3.11 environment:

```
uv venv --python 3.11 && source .venv/bin/activate   # Windows: .venv\Scripts\activate
uv pip install git+https://github.com/dustenhubbard/PyReconstruct
PyReconstruct
```

`pip` pulls in the runtime dependencies (PySide6, VTK, vedo, NumPy, SciPy,
scikit-image, shapely, trimesh, zarr, and others). If you already have
`python3.11` on PATH, plain `venv` works instead of `uv`: `python3.11 -m venv
.venv && source .venv/bin/activate`, then `pip install git+…`.

To **track the latest unreleased code on `main`** (what the retired in-app
"Developer" channel used to offer), clone the repository and let uv build the
environment from the committed `uv.lock`. This is the canonical developer setup:
`uv sync` reads the checkout's `.python-version` (3.11), provisions the
interpreter, and installs the exact pinned dependency set. To use 3.12 or 3.13
instead, set `UV_PYTHON=3.12` (or `3.13`) in your shell before `uv sync` and `uv run`.

```
git clone https://github.com/dustenhubbard/PyReconstruct
cd PyReconstruct
uv sync                            # creates .venv from uv.lock (exact pinned deps)
uv run PyReconstruct               # launch
```

To move to the newest `main` later: `git pull`, then `uv run PyReconstruct`.
There is no manual reinstall step, because `uv run` re-syncs `.venv` to the
lockfile automatically.

If you prefer a plain `venv` and already have `python3.11` on PATH, an editable
install works too, though it resolves dependencies fresh rather than from
`uv.lock`: `python3.11 -m venv .venv && source .venv/bin/activate`, then
`pip install -e .` (rerun only when `pyproject.toml` changes; a bare `git pull`
otherwise suffices).

For a full development setup (test suite, dev tooling, the parallel conda
`pyrecon_dev` environment, code layout), see
[CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md)
and [DEV_UV.md](DEV_UV.md).

### Launching the app

- From an installer: launch **PyReconstruct** like any other installed application.
- From a source install: run `PyReconstruct` on the command line.

The command accepts a few optional flags, e.g. `PyReconstruct -f path/to/series.jser`
to open a series directly on launch. (Run `PyReconstruct --help` for the full
list.)

---

## 2. Keeping PyReconstruct up to date

The frozen Windows and macOS one-click builds can update themselves from within the
app. The updater downloads the new build from GitHub Releases and **verifies it
against a published SHA-256 checksum before installing**. If the checksum can't be
reached or doesn't match, nothing is installed. (On Linux, re-run the install
command to update; see [Installing PyReconstruct](#1-installing-pyreconstruct).)

### Update channels

Two apps install side by side, each following its own update channel:

- **PyReconstruct: Stable.** Stable builds tagged `vX.Y.Z`, for everyday work.
- **PyReconstruct Dev: Nightly.** Early features with less testing, tagged
  `vX.Y.Z.devYYYYMMDD` (for example `v1.24.0.dev20260927`). A new build is
  scheduled daily when there are new commits.

The channel follows the app and cannot be changed in a series. Use
the **Help** menu's download link to install the other app. Each app
only offers updates from its own channel, so updating Dev keeps Stable in
place. Nightlies skip the What's New popup; their release notes list the
changes since the previous nightly.

### Checking for updates

![The update rows of the Help menu: Check for updates..., Automatically check for updates, which is checked, and Download PyReconstruct Dev (nightly)....](assets/images/user-guide/02-help-menu-updates.png)

Choose **Help ▸ Check for updates…**. On an installed build, PyReconstruct checks
GitHub Releases on the app's channel (off the main thread, so the UI stays
responsive). If a newer build is found, an update dialog opens showing the new
version, the download size, and a link to the release notes, with a
**Download & Install** button. After verifying the download, PyReconstruct
asks to save any unsaved work, closes, and opens the installer. Complete
installation, then launch the app again. Canceling the close also cancels
the installation.

For an all-users Windows install, an administrator must run the downloaded
installer, choose **Install for all users**, and select the existing installation
folder. A per-user install updates without administrator rights. On macOS, open
the downloaded disk image and replace the existing copy in `/Applications` or
`~/Applications`. If you cannot write to that folder, an administrator must
complete the replacement. In builds after 1.25.0, the update dialog explains when
an administrator is needed. Eligible PyReconstruct Dev installs instead stage
the update for the next quit and offer **Restart Now**.

PyReconstruct Dev also shows the offered nightly and each skipped nightly in
newest-first order under **Changes in &lt;version&gt;**. Each list includes its pull
requests and **Full Changelog** link, followed by earlier Stable notes. Use
**View release on GitHub** to open the offered release. Stable keeps the
link-only update dialog and shows What's New once after an update.

If you are already current, you'll see a brief "You're already up to date"
message; if no installer exists for your platform on that channel, it tells you so.

![The update dialog offering 9.9.9, an example version that does not exist: You have 1.25.0, channel Stable, download 178.7 MB, a Release notes for 9.9.9 link, and Later and Download & Install buttons.](assets/images/user-guide/02-update-dialog.png)

The picture shows an example offer. Version 9.9.9 does not exist.

### Checking automatically on startup

Under **Help ▸ Automatically check for updates** you can turn the startup
check on or off. It is **on by default**. When enabled, an installed build does a quiet
background check at most **once per day**; if an upgrade is available,
a download icon appears on the right of the status bar. Hover over the icon
to see **Update available** and the version. The notice stays across launches
until you click it. Clicking opens the update just like
**Help ▸ Check for updates…**. Turning the automatic check off also removes
the notice.

![The update icon on the right of the status bar, with an example version shown on hover.](assets/images/user-guide/02-update-notice.png)

### Source / `pip` installs

For a from-source install, **Help ▸ Check for updates…** instead reinstalls
PyReconstruct from a chosen Git branch with `pip` and then restarts. A prompt
asks for the branch, starting with your saved choice or `main`. The
channel/installer machinery above applies only to packaged builds.

The same reinstall is available from the command line: `PyReconstruct --update`
(reinstall the current branch) or `PyReconstruct --switch <branch>` (change branch,
then reinstall). If you installed editable (`pip install -e .`), a plain `git pull`
is usually all you need. The working tree is what runs. A source install on `main`
is the supported way to follow every commit now that the in-app Developer channel
has been removed.

---

## 3. Core concepts

PyReconstruct is organized around serial-section microscopy: a block of tissue is
cut into an ordered stack of thin sections, each imaged, and structures are traced
through the stack.

### Key terms

- **Series**. A complete project: an ordered set of sections plus series-wide
  settings. You work on one series at a time. A series is stored as a single
  `.jser` file (see below).
- **Section**: one cross-section in the stack. Each section has an index, a
  background **image**, a **magnification** (`mag`, in µm per image pixel), a
  **thickness** (in µm), brightness/contrast, and its own set of traces.
- **Trace**: a single connected shape or curve drawn on one section. A trace can
  be **closed** (an outline enclosing area, e.g. a cell cross-section) or **open**
  (a curve with length but no enclosed area, e.g. a process or a measurement line).
- **Contour**: all traces with the same name **on a single section**.
- **Object**: all traces with the same name **throughout the whole series**.
  Objects are what you reconstruct in 3D and measure in the object list.
- **Z-trace**: a single curve that runs **across sections** (its points carry a
  section index), used to measure distances through the volume.
- **Flag**: a labeled, optionally colored marker placed at a point on a section,
  with comments and a resolved/unresolved state. Flags are useful for to-do notes,
  questions, and review.
- **Transform**. A section's affine transform, six numbers `a b c d e f`: `a b d
  e` give rotation/shear/scale and `c f` give x/y translation. The **same**
  transform is applied to the section's image *and* its traces, so traces stay
  fixed to the image. Moving the alignment moves image and traces together.
- **Alignment**: a named set of per-section transforms across the whole series. A
  series can hold several alignments and you can switch between them. (See
  [Alignment](#10-alignment).)
- **Host / traveler**. An optional parent/child relationship between objects: an
  object can be hosted by ("ride on") another object. Used to keep related
  structures organized and to group them in the 3D scene.

### The `.jser` file

A series is saved as a single `.jser` file. It is a JSON document with the
series-level settings, the per-section data (including each section's image
filename, magnification, and thickness), and the edit log. **The `.jser` does not
contain the images themselves**: it stores image filenames, and the actual image
files live in the series' image source directory. While a series is open,
PyReconstruct unpacks it into a hidden working folder next to the `.jser` and
repacks on save.

### Images and Zarr

Supported image formats for sections are **JPG/JPEG, PNG, TIF/TIFF, and BMP**.

For large images, PyReconstruct can use multiscale **Zarr** image stores, which
load only the parts of the image needed for the current view (rather than the
whole image on every section change). You can convert a series' images to scaled
Zarr from **Series ▸ Images ▸ Convert to scaled images** (see
[Opening and creating a series](#4-opening-and-creating-a-series)).

---

## 4. Opening and creating a series

### On first launch

With no file specified, PyReconstruct opens a **welcome series**, a small
read-only demo you can use to explore the interface. The welcome series cannot be
saved or backed up; create or open a real series to begin work. A **username** is
resolved automatically and recorded against the edits you make. PyReconstruct no
longer prompts for it on launch; change it anytime under **File ▸ Change
username…**.

![The main window on first launch, showing the welcome series: a PyReconstruct logo image on the field, with the tool palette on the right and the trace palette at the bottom.](assets/images/user-guide/04-welcome-series.png)

### Opening an existing series

**File ▸ Open series…** (`Ctrl+O`) opens a `.jser` file. Recently opened series
are listed under **File ▸ Open recent series**, most recently opened first (by
when you opened them, not by file date); the list holds ten entries, drops paths
that no longer exist, and can be emptied with **Clear recents** at the bottom of
that submenu. **File ▸ Close series** returns to the welcome series (it does not
quit the app).

<figure class="clip" markdown>

![Clip: over the welcome series, the pointer opens the File menu and clicks Open series..., and the shapes1 test series opens on section 0.](assets/images/user-guide/04-open-series-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/04-open-series.mp4){ .clip-src }

<figcaption markdown>**File ▸ Open series…**, then pick the `.jser` file. The file dialog is left out here.</figcaption>
</figure>

![A small test series open on section 0: a star, a circle, a triangle, a diamond and a rectangle traced over a gray image.](assets/images/user-guide/04-series-open.png)

If a series' image files can't be found when it opens, PyReconstruct asks whether
you'd like to locate them and lets you pick the image folder (you can also do this
later via **Series ▸ Images ▸ Find/change image directory**).

#### Recovering an unsaved session

If a series was left open or not saved cleanly
(for example after a crash), reopening it detects the leftover working folder and
offers to recover the unsaved session. If the same series appears to be open in
another window (it was touched within the last few seconds), PyReconstruct shows
**"Series In Use"** and declines to open a second copy.

### Creating a new series from images

**File ▸ New series ▸ From images…** (`Ctrl+N`) walks you through:

1. **Select images**: choose the section image files (JPG/JPEG, PNG, TIF/TIFF,
   BMP). The files are sorted alphanumerically, and that order becomes the section
   order (section 0, 1, 2, …), so name your images so they sort correctly.
2. **Series name**: used to name the series.
3. **Image calibration (µm/px)**: microns per image pixel. Default **0.002**
   (2 nm, the tSEM pixel size).
4. **Section thickness (µm)**: default **0.05**. Thickness feeds the volume and
   flat-area calculations in the object list.

The new series opens fitted to the first image. A notice shows its image
calibration and section thickness, so you can check them; you are then prompted
to choose where to save the `.jser`. To change the calibration later, use
**Series ▸ Calibration ▸ Manually set pixel mag…**.

![The New Series prompt "Enter image calibration (µm/px)", with the default 0.002000, and Cancel and OK buttons.](assets/images/user-guide/04-new-series-calibration.png)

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

- **Find/change image directory** points the series at the folder containing its
  images. The chosen directory is remembered with the series.
- **Convert to scaled images** converts the series' images into a scaled
  (`.zarr`) store for faster loading of large images. Choose an output path
  that does not exist. PyReconstruct adds `.zarr` if the name does not end in
  `zarr`, then checks the final path. If that path already exists,
  PyReconstruct shows "The output path already exists" and leaves it unchanged
  without starting conversion. Run **Convert to scaled images** again and
  choose an unused path.
- **Update image scales** adds or refreshes scale levels on an existing Zarr.

### When a Zarr names its images differently

A Zarr made from a series' images may name them differently from the series,
for example `IMG_000.tif` in the series and `000_IMG_grid000.tif` in the Zarr.
The series then shows no images, even with the right Zarr chosen.

Choose the Zarr in **Series ▸ Images ▸ Find/change image directory**. If none of
the series' image names is in the Zarr, PyReconstruct tries to pair each section
with one Zarr image by the number in its image name:

- It uses the first or the last number in each name. Zero padding does not
  count, so `001` and `1` are the same number.
- Each number must appear once on each side, and both sides must have the same
  numbers. An extra image, a missing image or an offset (for example images
  numbered 1 to 100 against 0 to 99) is refused.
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

Matching the names only reads the Zarr. Nothing in it is renamed, moved or
written, so other series that use the same Zarr are not affected. If the Zarr
has no scale levels yet, PyReconstruct may then ask whether to add them. That
is a separate step: **Yes** writes the new scale levels into the Zarr, and
**No** leaves it as it is.

---

## 5. The main window and navigation

The main window shows the current section's image with its traces drawn on top
(the **field**). Floating overlays sit on top of the field: the **tool palette**
(the column of mode buttons, top-right by default), the **trace palette** (the row
of preset traces, bottom-center), section-increment buttons, brightness/contrast
sliders, and a scale bar. Each overlay group can be dragged to reposition it, and
**View ▸ Palette ▸ Reset palette position** restores the defaults.

![The main window with its parts labeled: the field, the tool palette at the top right, the brightness and contrast sliders, the section buttons at the bottom right, the trace palette at the bottom center, and the scale bar at the bottom left.](assets/images/user-guide/05-main-window-labeled.png)

### Scale bar

The scale bar's size is a maximum that also depends on the space available: when the other
overlays need the room, PyReconstruct draws the bar shorter, and its label shows
the length drawn. Zoomed far out, where no length leaves room for its whole label,
the bar is hidden. A length typed with the bar's right-click **Set the scale bar
length...** is drawn as typed when it fits. When it would cover the other
overlays, for example in a smaller window or with a thicker bar, PyReconstruct
draws it one decade shorter (3.2 µm becomes 0.32 µm), as a zoom does, and its
label shows the length drawn. If no shorter length fits either, the bar is
hidden. The typed length is kept and is drawn again when the room comes back.

### Moving between sections

- **Page Up** / **Page Down**: next / previous section.
- **Mouse wheel** over the field: scroll up for the next section, down for the
  previous (works in any tool mode).
- **Trackpad** over the field: swipe with two fingers to change sections.
  macOS reverses the section direction by default. Change **Reverse trackpad
  section scrolling** under **Series ▸ Options ▸ User/Series** to use the other
  direction. The choice is saved on this computer and does not affect mouse
  wheels or zoom.
- **Go to section** (`Ctrl+G`): jump to a section number.
- The section-increment buttons (▲/▼) in the corner do the same as PgUp/PgDown
  (handy on tablets).

<figure class="clip" markdown>

![Clip: the pointer clicks the up arrow button at the bottom right and section 1 shows, then clicks the down arrow and section 0 is back.](assets/images/user-guide/05-move-between-sections-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/05-move-between-sections.mp4){ .clip-src }

<figcaption markdown>**Click ▲ for the next section and ▼ for the previous one.**</figcaption>
</figure>

### Panning and zooming (in any tool)

- **Middle-click and drag**: pan the view.
- **Ctrl + mouse wheel**: zoom about the cursor.
- **Home**: fit the view to the image. **View ▸ View magnification…** sets an
  exact zoom (useful for consistent figure scale).

The dedicated **Pan/Zoom** tool (below) is an alternative when a middle mouse
button isn't available.

### Brightness and contrast

Adjust the current section with the corner sliders, or with the keyboard:
brightness `=` / `-`, contrast `]` / `[` (also under **Edit ▸ Brightness/contrast**).
Named brightness/contrast profiles are available under **Series ▸ Brightness/contrast
profiles…**.

### Showing and hiding interface elements

Under **View** you can independently toggle **Trace palette**, **Section
increment buttons**, **Brightness/contrast sliders**, and **Scale bar**.
**View ▸ Left handed** swaps the tracing-pencil cursor side.

### Theme

**View ▸ Change theme** offers **Default** and **Dark**. (The theme can also be set
under **Series ▸ Options**.)

![The main window in the Dark theme: the menu bar, status bar and palette buttons turn dark gray.](assets/images/user-guide/05-dark-theme.png)

---

## 6. The tool palette

The tool palette is the column of mode buttons (top-right by default). Click a
button (or press its shortcut) to switch the active tool. **Right-clicking a
tool button opens that tool's settings** (where it has any).

If you switch tools while holding a mouse button, release it and press again to
use the new tool. An unfinished mouse pan or zoom is canceled, restoring the
previous view. An unfinished z-trace remains available when you return to Ztool.

In every tool except Pan/Zoom, **right-clicking the field** opens a context menu
(for the selected traces, or for the field). The mouse wheel changes sections, and
middle-click pans, regardless of the active tool.

![The tool palette column, each button labeled with its tool and default shortcut: Pointer (P), Pan/Zoom (Z), Knife (K), Scissors (Shift+K), Closed Trace (C), Open Trace (O), Stamp (S), Grid (G), Flag (F), Host (Q), and Ztool, which has no shortcut.](assets/images/user-guide/06-tool-palette-labeled.png)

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

- **Click** a trace to select/deselect it.
- **Click and drag on empty space** to draw a selection region. By default this is
  a freehand **lasso** that selects only fully-enclosed traces; right-click the
  Pointer button to switch the region shape (**Rectangle**/**Lasso**) and whether
  it selects **all touched** traces or **only completely encircled** ones.
- **Click and drag a selected trace** to move all selected items together.

![The Pointer settings dialog: Shape (Rectangle or Lasso), Select (All touched traces or Only completed encircled traces), and Display closest field item.](assets/images/user-guide/06-pointer-options.png)

### Pan/Zoom (`Z`)

- **Drag** with the left button to pan.
- **Drag up/down** with the right button to zoom.

(Pan and zoom are also available in any tool via middle-click and Ctrl+wheel.)

### Knife (`K`)

Slices a selected trace along a freehand line.

- Select the trace(s) to cut first (they must share one object name and be all
  open or all closed), then **drag** the knife across them.
- Resulting pieces smaller than a threshold percentage of the original are
  discarded. Right-click the Knife button to set **% original trace** (default
  **1.0**) and to enable **Smooth cuts**.
- A press of another mouse button part way through a cut is ignored, so a
  drawing tablet's barrel button cannot cancel the stroke or open the field menu
  over the object. Clear **Ignore the other mouse buttons** in the same
  right-click dialog to get the older behavior, where the second press abandons
  the cut and opens the menu.
- A trace whose outline crosses itself cannot be cut. The knife says so and
  leaves the object alone; smooth or redraw the trace and cut again.

![The Knife settings dialog: % original trace set to 1.0, Smooth cuts, and Ignore the other mouse buttons, which is checked.](assets/images/user-guide/06-knife-options.png)

### Scissors (`Shift+K`)

Re-traces an existing trace. **Click a trace** and the tool reopens it as a live
line starting at the clicked point, so you can re-draw it; **right-click** to
finish. Useful for fixing part of a contour without redrawing the whole thing.

### Closed Trace (`C`) and Open Trace (`O`)

Draw new traces with the current trace-palette preset's name and color. **Closed
Trace** makes outlines that enclose area; **Open Trace** makes curves with length
only.

<figure class="clip" markdown>

![Clip: the pointer clicks the Closed Trace button, drags a loop beside the star and lets go, and the new orange trace stays selected.](assets/images/user-guide/06-draw-closed-trace-poster.png){ data-width="1280" data-height="720" }

[▶ 8 s · loops](assets/videos/user-guide/06-draw-closed-trace.mp4){ .clip-src }

<figcaption markdown>**Click Closed Trace (or press `C`), then drag a loop and let go.** The trace takes the selected preset's name and color.</figcaption>
</figure>

#### Drawing modes

Right-click either button to choose the drawing **mode**:

- **Scribble**: hold and drag to draw freehand; release to finish.
- **Poly**: click to place each vertex; **right-click to finish**; **Backspace**
  removes the last point.
- **Combo** (default): a click starts a poly/clicked line, however long the
  button is held, if the pointer stays still; click-and-drag scribbles.

![The Closed Trace settings dialog: Mode (Scribble, Poly or Combo), Closed Trace Shape (Trace, Rectangle or Ellipse), Automatically merge overlapping traces, and Apply rolling average while scribbling.](assets/images/user-guide/06-closed-trace-mode-dialog.png)

#### Shapes and merging

For **Closed Trace** you can also pick a fixed **shape** (freehand **Trace**,
**Rectangle**, or **Ellipse**; drag to size). **Automatically merge overlapping
traces** merges a new closed trace with the overlapping closed traces of the same
name and sign. **Only merge selected traces** is checked by default, so only
selected traces merge; clear it to include unselected traces. While the ROI box
is on, only selected traces merge either way. You can also apply a
rolling-average smooth while scribbling.

![A new closed trace, drawn freehand in orange beside the star with the Closed Trace tool.](assets/images/user-guide/06-closed-trace-drawn.png)

### Stamp (`S`)

Places a copy of the current trace-palette preset's shape at a fixed size.

- **Click** to drop one stamp centered on the cursor at the preset's radius.
- **Click and drag** to set the radius for that stamp (diameter = drag distance).

The stamp shape and its radius come from the selected trace-palette button (set
them by right-clicking that button; see [The trace palette](#7-the-trace-palette)).

### Grid (`G`)

Replicates the current preset into a rectangular array, useful for stereology
sampling. **Click** to place the grid. Right-click the Grid button to set the
element size, spacing, and number of columns/rows. With **Sampling frame** enabled
(the default), each cell is drawn as a counting frame (a red exclusion line and a
green inclusion line) rather than a copy of the preset.

![The Grid settings dialog: element size, distance and number in X and Y, and Sampling frame, which is checked.](assets/images/user-guide/06-grid-options.png)

### Flag (`F`)

Drops a labeled marker (a `⚑` glyph) at the clicked point. **Click** to place a
flag and fill in its name, color, and an optional comment. Right-click the Flag
button to set the default name/color, the flag size, and which flags are shown:
**All flags**, **Only unresolved flags** (the default), or **No flags**.

![The dialog a click with the Flag tool opens: Name (flag_1), Color, and an empty Comment box.](assets/images/user-guide/06-flag-new.png)

![The Flag settings dialog: Default name, Default color, Size of all flags, and Display (All flags, Only unresolved flags or No flags).](assets/images/user-guide/06-flag-options.png)

Flags are selected and moved with the Pointer tool; **right-clicking a flag** opens
its dialog, where you can edit its name/color, add comments, and mark it
**Resolved**. All flags in the series are listed in the [Flag list](#9-data-lists).

### Host (`Q`)

Sets host (parent) relationships between objects. **Click a first trace** (the
object that will be hosted), then **click a second trace** (its host); a line is
drawn between them while you choose. **Right-click** to cancel. Changing tools also
cancels an unfinished host link. An object can't host itself, and two objects can't
host each other. Hosts also appear as a column in the object list and can be set
from the object list's context menu.

### Z-trace tool

Creates a [z-trace](#3-core-concepts), a curve through the stack. The palette
names this tool **Ztool**. Select the tool, then **click** points (changing sections between clicks as needed with the
mouse wheel); **right-click to finish**. The new z-trace takes the current
preset's name and color. (This tool is selected from the palette; it has no default
keyboard shortcut.)

---

## 7. The trace palette

The trace palette is the row of preset traces at the bottom of the window. The
selected preset supplies the **name, color, tags, shape, and stamp radius** for new
traces you draw, stamp, or grid. The selected preset's name is shown (in its color)
near the palette.

![The trace palette: two rows of ten preset buttons, with the selected preset's name, circle1, above them in orange.](assets/images/user-guide/07-trace-palette.png)

### Presets

- The default palette has **20 presets**, arranged as two rows of ten.
- In **Series ▸ Options ▸ View**, set **Trace buttons per row** and **Tool
  columns** to change their arrangement. PyReconstruct remembers both settings
  for your user across series and restarts. Buttons wrap or shrink when needed
  to fit the window, and the window does not get smaller than the size where
  every palette button and control can still be clicked. If a long preset name
  does not fit, the palette leaves out the middle and shows the start and end,
  so a number at the end is still shown. Point at the name to see all of it.
- Select a preset with the number keys: **`1` through `9`, `0`** for the first ten,
  and **`Shift+1` through `Shift+9`, `Shift+0`** for the next ten, regardless of the
  arrangement.
- **Right-click a preset** (or press `Ctrl`+its number) to edit its attributes:
  name, color, fill mode, tags, the trace **shape**, and the **stamp radius
  (microns)** used by the Stamp and Grid tools.

![The dialog a right-click on a preset opens: Name, Color, Shape, Fill, Stamp radius (microns), Trace Tags and Object Groups.](assets/images/user-guide/07-trace-palette-edit.png)

### Buttons beside the palette

The small buttons beside the palette let you bulk-increment numbered preset names
(`+`/`−`, applied to all presets or only the active one), open **Modify all
palettes**, and show help. Preset names containing a number pattern can also
auto-increment as you place traces, which is handy for numbering a sequence of
objects.

### Managing palettes

You can reset the palette (**Series ▸ Trace palette ▸ Reset current palette**) and
export/import palettes as CSV (**Series ▸ Trace palette ▸ Export as CSV… / Import
from CSV…**). **Edit ▸ Paste attributes to palette** (`Shift+G`) uses the first
copied trace, or the first selected trace if the trace clipboard is empty.
**Paste attributes to palette (+shape)** (`Cmd+Shift+G`, or `Ctrl+Shift+G` on
Windows/Linux) also copies its shape.

Stamp radii must be finite, positive numbers in both palette editors. Renaming a
palette preserves its buttons and selection.

#### Palette CSV format

Palette CSV exports preserve tags containing spaces, commas, or quotes. The
`TagsJSON` column stores a JSON list of tag strings, such as `["axon,1", "two words"]`.
CSV imports also accept older files with space-separated tags in a `Tags` column.
Each row needs six columns and equal numbers of finite X and Y coordinates.
The points must not all be the same, so the shape has a stamp radius.
The `Fill` column needs a style (`none`, `transparent`, or `solid`) and a condition
(`none`, `selected`, `unselected`, or `always`), separated by a space.
An invalid row cancels the import without changing any palette.

---

## 8. Working with traces

Most trace editing is on the **field context menu** (right-click selected traces),
with keyboard shortcuts for the common actions. Selected-trace actions affect *all*
selected traces. Choose **Trace ▸ Edit attributes…** to edit selected traces,
or **Ztrace ▸ Edit z-trace attributes…** to edit selected z-traces.

### Editing selected traces

- **Edit attributes** (`Ctrl+E`): change name, color, tags, and fill mode.
- **Merge traces** (`Shift+M`): merge the exteriors of selected closed traces
  with the same name and sign. A selection containing both positive and negative
  traces is left unchanged.
- **Hide** (`Shift+H`) / **Unhide all** (`Cmd+U`, or `Ctrl+U` on
  Windows/Linux). **Unhide all** clears the hidden state of every trace on the
  current section. **Toggle show all** (`A`) displays hidden traces temporarily
  without changing their hidden state.
- **Make negative / positive**. Negative traces subtract from (cut into) the area
  of same-named traces, e.g. to carve a hole; this matters for area and 3D volume.
- **Cut / Copy / Paste** (`Ctrl+X` / `Ctrl+C` / `Ctrl+V`) and **Paste attributes**
  (`Ctrl+Shift+V`; the older `Ctrl+B` still works), which copies a trace's
  name/color/tags onto selected traces.
- **Delete** (`Delete` or `Backspace`): delete the selected traces.

![The field context menu, opened on a selected star: Trace, Object, Ztrace, View and Series alignment submenus, then Cut, Copy, Copy to sections, Delete from sections, Paste, Paste attributes, Select all traces, Deselect all traces, Invert selection and Delete.](assets/images/user-guide/08-field-context-menu.png)

### Field menu and view toggles

On the field (right-click empty space, or use the shortcuts):

- **Select all** (`Ctrl+A`) / **Deselect** (`Ctrl+D`).
- The **View** submenu has toggles with keyboard shortcuts:
  - **Toggle hide all** (`H`) and **Toggle show all** (`A`)
    temporarily hide or show every trace regardless of individual hidden state
    (the field border turns red when all are force-hidden, green when all are
    force-shown). These differ from per-trace Hide/Unhide.
  - **Toggle section blend** (`Space`) blends the current and last-viewed section
    to compare them.
  - **Toggle hide image** (`I`), **Toggle focus mode** (`X`).

### Focus mode

In **Focus mode**, a **Ctrl-click** (`Cmd`-click on macOS) on a trace edits which
object it belongs to: clicking a trace of the focused object splits that trace out
into a new `<object>_split` contour, and clicking a trace of any *other* object
incorporates it into the focused one. Both are undoable. **This was Shift-click
before 1.21.0**, and Shift no longer performs the edit. Choose another modifier, or
none, under **Help ▸ Shortcuts list**. Clicking a trace *without* a modifier does nothing in focus mode. The ordinary
click-to-select is suppressed outright while focus mode is on, so an unmodified
click neither selects another object's trace nor deselects one of the focused
object's own.
[Proofreading with focus mode](proofreading.md) goes through fixing split and
merge errors in an autosegmented object, with pictures.

### Undo and redo

**Undo** (`Ctrl+Z`) / **Redo** (`Ctrl+Y`) cover actions on the field and actions
taken through the lists, including series-wide edits such as renaming, recoloring,
or changing the radius or shape of an object across every section. When an action
touched more than one section, undo asks whether to revert all of them or only the
current section. Three actions are genuinely not undoable and warn before running:
deleting sections, reordering sections, and optimizing brightness/contrast.

### Duplicates

!!! note "Being tested in PyReconstruct Dev"
    Typing a new name in a row's **Name** cell, **Combine into** and its three
    choices, and **Keep the original traces under their old names** are being
    tested in PyReconstruct Dev. They come to PyReconstruct Stable with its next
    release. PyReconstruct Stable 1.26.0 keeps one trace under one of the row's
    names and deletes the others.

**Series ▸ Clean up ▸ Duplicates…** lists each structure traced
more than once, whether its traces share a name or not, one row per structure.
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
  under the name (or in the whole row, for a new name), and deletes the traces. A row is left as it is when it has an open trace,
  mixes positive and negative traces, or does not merge into one outline that
  matches the traces' combined area; PyReconstruct says which rows and why.
  Check **Keep the original traces under their old names** to add the outline
  and delete nothing. That needs a name new to the row, and the originals are
  listed again on the next scan.

**Combine selected** and **Combine all** ask first, and one undo puts back
everything a combine changed. A row that would delete or rename a trace of a
locked object, or add a trace to one, is skipped, and PyReconstruct says which.

![The Duplicates list with three rows: star traced twice on section 0, tri01 and triangle on section 1 with its Name cell empty, and square traced twice on section 2; below it, Combine into set to One trace, the most detailed.](assets/images/user-guide/08-duplicates.png)

### Finding a contour

**Find a contour** on the current section with **Section ▸ Find contour…**
(`Shift+F`); jump to an object's first contour anywhere in the series with
**Series ▸ Find first object contour…** (`Ctrl+F`).

### Importing traces from another series

To bring objects or traces from one series into another, open the series that
should receive them and choose **Series ▸ Import series data ▸ From another
series…**. Pick the other `.jser`. If the two series' average calibrations
differ, PyReconstruct asks before it goes on.

On the **Traces** tab, check **Import traces**, then choose what comes in:

- **From section** and **to** limit the import to a range of sections. Both
  ends are included, and both must be sections of the open series. They start
  at the open series' first and last sections. Sections the other series does
  not have are skipped.
- **Object regex filters** limits the import to the objects you name. Pick a
  name from the list or type one. Each entry must match the whole object name,
  so `d01` brings in `d01` only, and `d01.*` brings in `d01`, `d01_spine` and so
  on. Use **+** to add more names. Leave the list empty for every object,
  apart from any group limit below.
- **Restrict to obj groups** limits the import to objects in the groups you
  pick, as they are grouped in the other series. With both filters set, an
  object must pass both.
- **Import object attributes** also brings in object groups, hosts, user
  columns and 3D settings from the other series.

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
- **Check series histories** uses both series' logs to carry over deletions
  and renames made in one series only. It can keep one series' version where
  the overlap choices alone would keep both. Hold the pointer on it for how it
  decides. If the two logs have no shared start, PyReconstruct says so and
  asks whether to go on with a plain merge of both series.

The other tabs bring in z-traces, flags, object groups, alignments, palettes
and brightness/contrast profiles from the same series in the same pass.

Click **OK**. Each tab's import can be its own undo step, so a traces and
flags import takes two undos (`Cmd+Z`, or `Ctrl+Z` on Windows/Linux), and the
first takes back the flags. When undo asks, pick **All sections**, or the
other sections keep the import. Some of what an import adds stays, such as
imported tag sets, and undo does not take back imported palettes or
brightness/contrast profiles. Keep a copy of the series if you may want all of
it back.

---

## 9. Data lists

PyReconstruct provides five list/table windows, plus a series history window, under
the **Lists** menu. Each list opens as a dockable panel (multiple instances are
allowed), and several can be open at once.

| List | Open with | Shows |
|---|---|---|
| **Object list** | `Ctrl+Shift+O` | every object in the series, with quantities and attributes |
| **Object list of selected traces** | (no shortcut) | the objects with a trace selected in the field, with the same columns |
| **Trace list** | `Ctrl+Shift+T` | traces on the **current section** |
| **Section list** | `Ctrl+Shift+S` | every section |
| **Z-trace list** | `Ctrl+Alt+Z` | every z-trace |
| **Flag list** | `Ctrl+Shift+F` | flags across the series |
| **Series history** | (no shortcut) | the full edit log |

### Features shared by the lists

- **Set columns…** lets you choose which columns are shown and reorder them.
- **Export…** writes the displayed columns/rows to CSV.
- **Refresh** reloads from the series data (the object list also auto-refreshes as
  you trace; the trace list tracks the current section and has no separate
  Refresh).
- **Filters**. Most lists filter by a **regex** on the name (where `#` is
  shorthand for a digit), and by **group** and/or **tag** where applicable.
- **Ctrl+C** copies selected cells. **Delete/Backspace** deletes the selected rows'
  underlying data. Right-click a selection for that list's context menu.
- Every list's context menu offers **Invert selection** (select the displayed rows
  that aren't selected, and vice versa; it only ever acts on rows currently shown,
  so an active filter is respected) and **Copy _entity_ values** (named for the list:
  **Copy object values**, **Copy trace values**, etc.; the same as `Ctrl+C`).

![The Object list docked to the left of the field, with its List, Selection, Filter, Find, Groups and Columns menus, and one row per object.](assets/images/user-guide/09-object-list.png)

### Object list

<figure class="clip" markdown>

![Clip: the pointer opens the Lists menu and clicks Object list, the list docks to the left of the field, and its close button puts it away.](assets/images/user-guide/09-open-object-list-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/user-guide/09-open-object-list.mp4){ .clip-src }

<figcaption markdown>**Lists ▸ Object list** docks the list beside the field. Its close button puts it away.</figcaption>
</figure>

Double-click an object to jump to its first occurrence; **Shift+double-click** adds
it to the 3D scene. Columns include **Name**, **Start/End** (first/last section),
**Count**, **Flat area**, **Volume**, **Radius**, **Host**/**Superhosts**,
**Groups**, **Trace tags**, **Locked**, **Last user**, **Comment**, **Configuration**
(open/closed/mixed), an optional **Curate** state, and any custom **categorical**
columns you define.

- **Flat area** = the summed closed-trace areas plus open-trace lengths × section
  thickness ([how flat area is calculated](flat-area.md)); **Volume** = summed closed-trace areas × section thickness.
- The context menu edits the object across the whole series: edit attributes, set
  comments/hosts/groups/alignment, lock/unlock, create a copy, edit radius/shape,
  smooth, split into individual objects, set curation, manage the object in 3D
  (add/remove/export meshes/export quantitative data/edit 3D settings), create a
  z-trace from it, view history, and delete.
- **Filters**: regex, group, tag, curation, configuration, and host filters.
  **Filter ▸ Selected traces only** limits the list to the objects with a trace
  selected in the field, and the rows update when the selection changes.
- **Find ▸ First / Last** jump to the object's first/last section.
- The **Curate** columns can be toggled across all object lists with
  **View ▸ Toggle curation in object lists** (`Ctrl+Shift+C`).
- **Series ▸ Restore object curation status from log** recovers curation statuses
  the series has lost. Every time you mark an object *Curated* or *Needs curation*
  the series records it twice: on the object, and as an entry in the series log.
  This action reads the log (including entries offloaded with **Series ▸ Log ▸
  Offload log history…**), takes each object's most recent curation entry, and
  writes that status back onto the object. It only fills gaps: an object already
  marked *Curated* is left exactly as it is, and no status is ever cleared or
  downgraded. A restored *Needs curation* keeps who it was assigned to, provided
  the marking was made in a version that records the assignee in the log. Use it
  if curation you know you did is no longer showing, for example after
  recovering an unsaved session. It is one undoable step (`Ctrl+Z`).

### Trace list

Lists traces on the current section (it follows you as you change sections).
Columns include **Name**, **Index**, **Tags**, **Hidden**, **Closed**, **Length**,
**Area**, **Radius**, optional **Centroid** and **Feret** diameters. **List ▸
Export all traces in series…** writes every trace in the series to CSV. The context
menu can edit/smooth/merge traces, set open/closed, make negative/positive, hide,
edit shape/radius, create a flag on a trace, and delete.

![The Trace list docked to the left of the field, with a row for each trace on the current section.](assets/images/user-guide/09-trace-list.png)

### Section list

!!! note "Being tested in PyReconstruct Dev"
    The **Comment**, **Alignment changed** and **Autoseg labels** columns are
    being tested in PyReconstruct Dev. They come to PyReconstruct Stable with its
    next release.

Lists all sections. Columns: **Section** (number; calibration-grid sections are
marked), **Thickness**, **Locked**, **Brightness**, **Contrast**, **Image Source**,
and **Comment**, which is off until you turn it on in **List ▸ Set columns…**.
Double-click a Comment cell to type a note for that section; double-clicking any
other cell goes to the section. Comments save with the series, and a locked section
can still have one. **Alignment changed**, also off until you turn it on, shows when
the section's transform in the current alignment last changed, in your computer's
time zone; the list's title names that alignment. A transform set before this column
existed shows "Unknown". **Autoseg labels**, also off until you turn it on, says what
the autoseg labels hold on each section: "Labeled", "No labels", "Not in volume" (the
section has no slice in them), or "Unreadable". It reads the zarr and label group of the
series' last **Series ▸ Import series data ▸ From neuroglancer zarr labels…**, the first group when
you import several at once. **List ▸ Set autoseg labels…** picks another, and the
choice saves with the series. The cells read "Checking..." while PyReconstruct reads
the labels, which takes a few seconds over a network share. They are blank until labels
are imported or picked, and read "Unreadable" when the zarr or its label group is no
longer there. **List ▸ Refresh** reads the labels again.
The context menu locks/unlocks sections, sets brightness/contrast (set, increment,
match to the in-view section, or optimize), edits thickness, edits comments, edits the image source,
inserts a section above/below, copies, and deletes. **Modify ▸ Edit all image
sources…** bulk-renames image sources, and **Reorder sections** renumbers them
sequentially. Section thickness must be a positive, finite number. Invalid values
leave the selected sections unchanged.

![The Section list docked to the left of the field, with a row for each section: thickness, locked, brightness and contrast.](assets/images/user-guide/09-section-list.png)

![The Section list with the Comment, Alignment changed and Autoseg labels columns on: comments on sections 1 and 3, a change time on sections 1 to 3 and Unknown on 0 and 4, and Not in volume, Labeled or No labels on each section.](assets/images/user-guide/09-section-list-columns.png)

### Z-trace list

Lists all z-traces. Columns: **Name**, **Start**, **End**, **Distance** (length),
**Groups**, **Alignment**. The context menu edits attributes, smooths, manages the
z-trace in 3D and in groups, changes its alignment, and deletes.

![The Z-trace list docked to the left of the field, with the name, start, end and distance of each z-trace.](assets/images/user-guide/09-ztrace-list.png)

### Flag list

Lists flags across the series; resolved flags are hidden by default. Columns:
**Section**, **Color**, **Flag** (name), **Resolved**, **Last Comment**.
Double-click jumps to the flag. The context menu opens the flag to view/edit and
add comments, marks flags resolved/unresolved, filters by color, copies, deletes,
or deletes all flags with a given name. Filters include showing resolved flags, a
name regex, a color filter, and a comment-text filter.

![The Flag list docked to the left of the field, with one flag: section 0, red, flag_1.](assets/images/user-guide/09-flag-list.png)

### Series history

**Lists ▸ Series history** opens a read-only **History** window (Date, Time, User,
Object, Sections, Event), newest first. The object list's **View history** shows
the same window filtered to the selected objects. Long histories can be trimmed
with **Series ▸ Log ▸ Offload log history…**, which exports older entries to an
external CSV. If an offload fails, the series keeps its original history. Retry
the offload after resolving the error.

Older versions could write a history row PyReconstruct cannot read back, when a
name had a line break or a comma in it. From a source install,
`PyReconstruct --check-history path/to/series.jser` lists those rows with the line
and text of each. Give it a folder to check every .jser in it and its subfolders.
It only reads the files and changes nothing.

---

## 10. Alignment

An **alignment** is a named set of per-section transforms. The currently active
alignment determines how each section's image and traces are positioned. Switching
alignments never changes the underlying images or trace coordinates, only how they
are displayed.

Every series includes a special **`no-alignment`** entry (the identity transform).
It can't be edited, renamed, or deleted, and you can't edit transforms while it is
active. Switch to a real alignment first.

### Switching and managing alignments

- **Switch** the current alignment from the field's right-click menu (**Series
  alignment** submenu), which lists every alignment as a checkable item.
- **Alignments ▸ Edit alignments…** (`Ctrl+Shift+A`) opens the alignment dialog,
  where you can create a **New** alignment (created as a copy of the current one),
  **Rename**, or **Remove** alignments. Objects can also carry a per-object
  alignment override (**Object attributes ▸ Change object alignment…** in the
  object list's context menu). Measurements and open lists update after alignment
  edits, including translation, rotation, and changes that preserve area.

![The alignment dialog: a list of the alignments, default and no-alignment, with Remove, Rename and New buttons.](assets/images/user-guide/10-edit-alignments.png)

### Adjusting a section's transform

- **Alignments ▸ Edit transformation** (`Ctrl+T`): enter the six transform numbers
  `a b c d e f` directly. (Blocked on locked sections and while in `no-alignment`.)

![The Edit section transform prompt, with the identity transform 1 0 0 0 1 0.](assets/images/user-guide/10-edit-transformation.png)

- **Keyboard nudges** (when no traces are selected, these move the section's
  transform; otherwise they move the selected traces):
  - Arrow keys: translate (medium step); `Ctrl`+arrows = small, `Shift`+arrows =
    big. Step sizes are set in **Series ▸ Options**.
  - `Ctrl+Shift+Left` / `Ctrl+Shift+Right`: rotate about the cursor.
  - `F1`–`F4` (with `Shift` to reverse): scale and shear in X/Y.

### Assisted alignment

- **Estimate affine transform** aligns the current section to the comparison ("B")
  section from matched traces. Select **3 or more** traces of the same name on both
  sections (the same number on each); PyReconstruct computes the affine transform
  that best maps one set of centroids onto the other. The trace centers must not
  all lie on one straight line on either section. If the landmarks cannot produce
  a usable affine transform, PyReconstruct shows a notice and keeps the current
  transform.
- **Align by correlation** (`Cmd+\`, or `Ctrl+\` on Windows/Linux) registers
  the current image to the last-viewed comparison ("B") section by image
  cross-correlation, using a translation-only adjustment. Visit the reference
  section, then the section you want to align.
  Pixels at or below the dark cutoff and at or above the bright cutoff are ignored,
  including black image borders. Set the cutoffs in **Series ▸ Options ▸ User/Series**.
  The defaults are 5 and 250 on a 0 to 255 intensity scale. Display brightness and
  contrast do not affect alignment. When no reliable match is found, the section
  stays where it is and a message says why: too little usable tissue in view, the
  two sections do not look alike, or more than one position matches about equally
  well. The message lists what to try for that cause.
- **Propagate transform** records a transform adjustment and applies it across many
  sections: **Start propagation recording**, make your adjustment, then **Propagate
  to start** / **Propagate to end** (or simply navigate; while recording, moving to
  a new unlocked section applies the recorded change). A red dot is shown on the
  field while recording. Locked sections are skipped.

### Align by correlation, then propagate across a range

The correlation shift can be propagated across a range of sections. You can
start recording before the alignment or include changes already made on the
current section:

1. Visit the reference section, then the section you want to align.
2. Press `Cmd+\` (`Ctrl+\` on Windows/Linux) for **Align by correlation**.
3. Choose **Alignments ▸ Propagate transform ▸ Start propagation recording**
   before leaving this section. Recording includes the transform changes already
   made here. If you undid those changes, there is no change to include.
4. Either navigate through the sections (each unlocked section you visit receives
   the recorded shift) or use **Propagate to start** / **Propagate to end** to apply
   it across a bulk range at once.
5. Choose **Alignments ▸ Propagate transform ▸ End propagation recording**.

Starting recording first also works. Further transform changes made while
recording are added to the recorded change. Locked sections are skipped during
propagation.

### Importing transforms

**Alignments ▸ Import alignments**:

- **Another series (.jser)**: choose a series, then choose which of its alignments
  to bring over and what to call each one here. Each name starts out the same as
  it is in the other series; type over it to import under a different name.
  Importing under a name this series already uses replaces that alignment on every
  section, and PyReconstruct names the alignments at risk and asks before it does.
  Differing calibrations are flagged first, and transforms are rescaled to this
  series' pixel size. Sections missing from the other series get an identity
  transform.
- **.txt file**. One line per section: `section a b c d e f` (the integer section
  number followed by the six transform numbers). Every section number must exist in
  the series; the translation terms are interpreted in pixels and scaled by the
  section magnification. Blank lines are skipped, and any other line that does not
  fit stops the import with a message that names it. All six transform numbers
  must be finite, and each transform must be invertible. Invalid transforms stop
  the import with a message that names the line, before any section transforms
  change. A file with no transforms stops it too.
- **SWiFT project**: import transforms from an AlignEM-SWiFT project; you choose
  the scale to import. The number of transforms must match the number of sections.
  They go to the sections in order, so the series does not have to start at
  section 0. With `Includes cal grid` checked, the section marked as the cal grid
  gets the identity transform and the SWiFT stack goes to the other sections. If
  no section or more than one is marked, the first section gets it, and the
  message after the import says so. A file that is not a SWiFT project, or has no
  transforms at the chosen scale, stops the import with a message.

Text and SWiFT imports use an alignment named after the file with the date
appended, and the series switches to that alignment after import. If the name
already exists, PyReconstruct asks whether to replace its transforms. Choose
**Yes** to replace them or **No** to keep the existing transforms and current
alignment. Files with the same name in different folders use the same alignment
name when imported on the same date.

The same alignment import is also one tab of **Series ▸ Import series data ▸ From
another series…**, which is where to go when you want alignments *and* traces,
flags, or palettes in a single pass.

### Locking sections

A locked section's transform can't be changed by any means (manual edit, nudges,
estimate/correlate, or propagation), and locked sections are protected from
brightness/contrast changes, thickness edits, image-source edits, and deletion.
Lock/unlock from the **Section list** (the **Locked** column or its
context menu); unlock the current section quickly with **Alignments ▸ Unlock
current section** (`Ctrl+Shift+U`).

---

## 11. 3D reconstruction

### Generating a 3D object

From the **Object list**, select one or more objects and choose **3D ▸ Add to
scene** from the context menu (or **Shift+double-click** an object). The first time,
this opens the 3D scene window; if a scene is already open, the objects are added
to it. Meshes are built on a background thread (you'll see a "Generating 3D…"
progress indicator). Z-traces can also be added to the scene (as tubes) from the
z-trace list.

<figure class="clip walkthrough" markdown>

![Clip: the pointer opens Lists ▸ Object list, clicks ast01, Shift-clicks d01sp01 to select all four objects, right-clicks them and chooses 3D ▸ Add to scene; the 3D scene opens with a dendrite, its spine, an axon and an astroglial process.](assets/images/user-guide/11-add-to-scene-poster.png){ data-width="1280" data-height="720" }

[▶ 16 s · loops](assets/videos/user-guide/11-add-to-scene.mp4){ .clip-src }

<figcaption markdown>**Lists ▸ Object list**, click the first object, **Shift**-click the last, right-click the selection, then **3D ▸ Add to scene**. The series is a made-up one: d01 a dendrite, d01sp01 its spine, ax01 an axon, ast01 astroglia.</figcaption>
</figure>

![The 3D scene window with four objects as surfaces, a star, a triangle, a rectangle and a circle, and a gray one-micron scale cube.](assets/images/user-guide/11-3d-scene.png)

### 3D model types

Each object has a **3D type** (set in **Edit 3D settings…** from the object list):

- **Surface** (default): a smoothed surface reconstructed from the object's traces
  (negative traces are subtracted, e.g. to hollow out a structure).
- **Spheres**: one sphere per trace, sized to the trace's radius (good for
  point-like or stamped objects).
- **Contours**: each trace rendered as a thin slab, showing the raw cross-sections.

Z-traces render as tubes. **Edit 3D settings…** also sets per-object **opacity**.

### 3D quality settings

3D quality is controlled in **Scene ▸ 3D settings** in the scene window or
**Series ▸ Options ▸ View** in the main window. Both open the same controls: an
**XY Resolution** slider (less detail/faster ↔ more detail/slower), the **3D
smoothing** method (Humphrey is recommended; the others are Mutable Diffusion
Laplacian, Taubin, and None), the **smoothing iterations**, the **screenshot
resolution (dpi)**, and **Auto-refresh edited objects**. Changing XY resolution,
smoothing, or smoothing iterations rebuilds the open scene meshes, including
meshes from other series, while keeping their colors, opacity, and positions.
Screenshot resolution affects the next screenshot. Auto-refresh controls whether
returning to the scene rebuilds meshes after trace edits.

### Navigating the 3D scene

- **Left-drag** rotates; **middle-drag** pans; **right-drag** zooms. (`Ctrl`-drag
  also rotates.)
- **Double-click** an object to jump the 2D field to that point on the corresponding
  section.
- Click meshes to select them. With objects selected: arrow keys translate in X/Y,
  `Ctrl`+Up/Down translates in Z, `Shift`+arrows and `Ctrl+Shift`+Up/Down rotate.
  `Delete`/`Backspace` removes selected objects from the scene; `[` / `]` step their
  opacity.
- Set the camera along an axis with **X** / **Y** / **Z**, fit everything with
  **Home** ("Focus on all"), and center on the selection with **F**.
- Press **`?`** in the scene for its full shortcut list.

### Scene window menus

The 3D window has its own menu bar:

- **Scale cube**: toggle a reference cube with the **C** key (or **Scale Cube ▸
  Display in scene**). To move it, select it (left-click) and use the arrow keys
  (X/Y) and `Ctrl`+Up/Down (Z). Edit its **edge length (µm)**, color, opacity, and
  outline width via **Edit ▸ Edit attributes…** (`Ctrl+E`). It's a physical
  measuring reference.
- **Scene ▸ Reload selected** rebuilds only selected objects and z-traces.
  Press **Cmd+Shift+R** (**Ctrl+Shift+R** on Windows/Linux) with the scene window
  focused. Unselected meshes and scale cubes are unchanged.
- **Scene ▸ View ▸ Orthographic** is on in every new scene, so an object keeps
  the same size at any depth. Turn it off for perspective, where nearer objects
  look larger.
- **Scene ▸ Change background** sets the background color.
- **Scene ▸ Organize scene…** (`Ctrl+Shift+H`) lines objects up side by side, by
  host group or individually.
- **Scene ▸ Set translate/rotate step…** sets the movement increments (default
  0.1 µm and 10°).
- **File ▸ Save scene… / Load scene…** save the scene (objects, colors, camera) to
  a JSON file and reload it later (also **Series ▸ 3D ▸ Load 3D scene…** from the
  main window). **Add to scene** can also pull objects from another series. The
  saved camera includes the projection and the orthographic zoom. A scene saved
  by an older version, without a projection, reopens in perspective.

### Saving images and exporting meshes

- **Scene ▸ Save scene screenshot…** saves a rendered image (PNG, JPG, TIF, or BMP)
  at the configured DPI.
- **Scene ▸ Export scene…** exports the whole scene as a single Wavefront `.obj`
  (with a `.mtl` material file). If either file already exists, PyReconstruct
  asks once before it replaces both; **Cancel** writes nothing.
- From the **Object list ▸ 3D ▸ Export meshes**, export individual objects as
  **Wavefront (.obj)**, **OFF (.off)**, **Stanford PLY (.ply)**, **STL (.stl)**, or
  **Collada (.dae)**. (Surface and Spheres objects export; contour and tube types do
  not. Collada export additionally requires the optional `pycollada` package; if it
  is missing, the Collada item is disabled and labeled **(not installed)**.)
- **Object list ▸ 3D ▸ Export quantitative data** writes per-object surface area
  and volume to CSV, preserving the measured precision for small quantities.
  (Note these depend on the meshing settings; verify mesh quality
  before relying on the numbers.)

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
result. In the saved file name, `/`, `\` and `:` become `_`, and a name already
taken gets a numeric suffix (`-01`, `-02`, …). The naming is shared across all
series.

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
(`?`). `Cmd` and `Option` are the macOS keys, and the Windows and Linux keys
follow in parentheses. In the Trace Palette table's Key column, `#` is a number
key. In a palette name, `{#}` means a number in braces, such as `{01}`.

To change a shortcut, click its box in the list, press the new keys and click
**OK**. Shortcuts shown as plain text, such as `Page Up`, `Page Down`, the
arrow keys and `?`, are fixed.

![The Shortcuts list: editable boxes for the shortcuts that can be changed, plain text for the fixed ones, and Reset Defaults, Cancel and OK buttons.](assets/images/user-guide/13-shortcuts-list.png)

<!-- generated: shortcuts (from PyReconstruct's source; to update, run: python3 scripts/docs_tables.py --write) -->
### General

| Key | Action |
|---|---|
| `Delete/Backspace` | Delete selected traces. Remove last point when polyline tracing or using scissors. Delete selected entry in lists. |
| `? (Shift+/)` | Display keyboard shortcuts |
| `Cmd+,` (`Ctrl+,` on Windows/Linux) | View all options |
| `Page Up` | Display the next (higher) section |
| `Page Down` | Display the preceding (lower) section |
| `/` | Switch between current and last viewed section |

### View

| Key | Action |
|---|---|
| `X` | Focus mode |
| `Cmd` (`Ctrl` on Windows/Linux) | Hold and click in focus mode to split or incorporate a trace |
| `H` | Hide trace layer |
| `A` | Show all traces (ignore hidden) |
| `I` | Hide image |
| `-` | Decrease brightness |
| `=` | Increase brightness |
| `[` | Decrease contrast |
| `]` | Increase contrast |
| `Space` | Section blend |
| `Home` | Set view to image |

### Field Interactions

| Key | Action |
|---|---|
| `Cmd+A` (`Ctrl+A` on Windows/Linux) | Select all traces on section, or all rows in a focused data list |
| `Cmd+D` (`Ctrl+D` on Windows/Linux) | Deselect all traces on section, or all rows in a focused data list |
| `Cmd+Shift+I` (`Ctrl+Shift+I` on Windows/Linux) | Invert which traces are selected on section, or which rows in a focused data list |
| `Cmd+E` (`Ctrl+E` on Windows/Linux) | Edit attributes of selected trace(s) |
| `Cmd+Shift+R` (`Ctrl+Shift+R` on Windows/Linux) | Smooth selection (traces, or objects over the object list) |
| `Shift+M` | Merge selected traces |
| `Cmd+Shift+M` (`Ctrl+Shift+M` on Windows/Linux) | Merge attributes of selected traces |
| `Shift+H` | Hide selected traces |
| `Cmd+U` (`Ctrl+U` on Windows/Linux) | Unhide all hidden traces on current section |
| `Shift+G` | Modify current palette button to match attributes of first selected trace |
| `Cmd+Shift+G` (`Ctrl+Shift+G` on Windows/Linux) | Modify current palette button to match attributes and shape of first selected trace |
| `Cmd+Shift+U` (`Ctrl+Shift+U` on Windows/Linux) | Unlock current section |
| `Cmd+T` (`Ctrl+T` on Windows/Linux) | Modify transform on current section |
| `Cmd+\` (`Ctrl+\` on Windows/Linux) | Align by correlation |
| `Cmd+Shift+H` (`Ctrl+Shift+H` on Windows/Linux) | Set host(s) for selected trace(s) |

### Edit

| Key | Action |
|---|---|
| `Cmd+Z` (`Ctrl+Z` on Windows/Linux) | Undo |
| `Cmd+Y` (`Ctrl+Y` on Windows/Linux) | Redo |
| `Cmd+C` (`Ctrl+C` on Windows/Linux) | Copy selected traces to clipboard |
| `Cmd+Option+C` (`Ctrl+Alt+C` on Windows/Linux) | Copy selected traces onto other sections |
| `Cmd+Option+X` (`Ctrl+Alt+X` on Windows/Linux) | Delete selected trace name(s) from chosen sections |
| `Cmd+Shift+D` (`Ctrl+Shift+D` on Windows/Linux) | Add selected object(s) to the 3D scene |
| `Cmd+X` (`Ctrl+X` on Windows/Linux) | Cut selected traces to clipboard |
| `Cmd+V` (`Ctrl+V` on Windows/Linux) | Paste clipboard traces into section |
| `Cmd+Shift+V` (`Ctrl+Shift+V` on Windows/Linux) | Apply attributes of copied traces to selected trace(s) |

### Navigate

| Key | Action |
|---|---|
| `Cmd+F` (`Ctrl+F` on Windows/Linux) | Find first instance of a trace in the series |
| `Shift+F` | Find a trace on the current section |
| `Cmd+G` (`Ctrl+G` on Windows/Linux) | Go to a specific section number |
| `Cmd+K` (`Ctrl+K` on Windows/Linux) | Search the menus for a command |

### File

| Key | Action |
|---|---|
| `Cmd+O` (`Ctrl+O` on Windows/Linux) | Open a series file |
| `Cmd+S` (`Ctrl+S` on Windows/Linux) | Save |
| `Cmd+Shift+B` (`Ctrl+Shift+B` on Windows/Linux) | Backup series |
| `Cmd+N` (`Ctrl+N` on Windows/Linux) | New series |
| `Cmd+Option+R` (`Ctrl+Alt+R` on Windows/Linux) | Restart |
| `Cmd+Q` (`Ctrl+Q` on Windows/Linux) | Quit |

### Lists

| Key | Action |
|---|---|
| `Cmd+Option+S` (`Ctrl+Alt+S` on Windows/Linux) | Show or hide the lists |
| `Cmd+Shift+O` (`Ctrl+Shift+O` on Windows/Linux) | Open Object List |
| `Cmd+Shift+C` (`Ctrl+Shift+C` on Windows/Linux) | Toggle curation columns in object list |
| `Cmd+Shift+T` (`Ctrl+Shift+T` on Windows/Linux) | Open Trace List |
| `Cmd+Option+Z` (`Ctrl+Alt+Z` on Windows/Linux) | Open Z-trace List |
| `Cmd+Shift+S` (`Ctrl+Shift+S` on Windows/Linux) | Open Section List |
| `Cmd+Shift+F` (`Ctrl+Shift+F` on Windows/Linux) | Open Flag List |
| `Cmd+Shift+A` (`Ctrl+Shift+A` on Windows/Linux) | Switch/modify alignments |

### Trace Palette

| Key | Action |
|---|---|
| `#, Shift+#` | Select a trace on the palette |
| `Cmd+#, Cmd+Shift+#` (`Ctrl+#, Ctrl+Shift+#` on Windows/Linux) | Edit attributes of a single trace on the palette |
| `Cmd+Shift+P` (`Ctrl+Shift+P` on Windows/Linux) | Switch/modify palettes |
| `Cmd+]` (`Ctrl+]` on Windows/Linux) | Increment palette {#} up |
| `Cmd+[` (`Ctrl+[` on Windows/Linux) | Increment palette {#} down |

### Movements

| Key | Action |
|---|---|
| `Left/Right/Up/Down` | Translate selected traces or image (when no trace selected) |
| `Cmd+Left/Right/Up/Down` (`Ctrl+Left/Right/Up/Down` on Windows/Linux) | Translate traces or image by small step |
| `Shift+Left/Right/Up/Down` | Translate trace or image by large step |
| `Cmd+Shift+Left/Right/Up/Down` (`Ctrl+Shift+Left/Right/Up/Down` on Windows/Linux) | Rotate image around the mouse |
| `F1, Shift+F1, F2, Shift+F2` | Scale image in X and Y |
| `F3, Shift+F3, F4, Shift+F4` | Shear image in X and Y |

### Tool Palette

| Key | Action |
|---|---|
| `P` | Use pointer tool |
| `Z` | Use pan/zoom tool |
| `K` | Use knife tool |
| `Shift+K` | Use scissors tool |
| `C` | Use closed trace tool |
| `O` | Use open trace tool |
| `S` | Use stamp tool |
| `G` | Use grid tool |
| `F` | Use flag tool |
| `Q` | Use host tool |

### 3D Scene

| Key | Action |
|---|---|
| `? (Shift+/)` | Display shortcuts in 3D scene |
<!-- /generated: shortcuts -->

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
**Help ▸ Diagnostics ▸ Email developers** starts an email to the developers.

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
