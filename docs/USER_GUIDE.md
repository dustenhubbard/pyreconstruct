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

The **Lists** menu opens the lists below and the series history. A list docks to
the left of the field; later lists become tabs beside it, and the same list can
be open twice. **View ▸ Show/Hide lists** (`Cmd+Option+S`) hides the docked lists
and brings them back.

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
  columns…** in the Object list).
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
    The **Comment**, **Alignment changed** and **Autoseg labels** columns are
    being tested in PyReconstruct Dev. They come to PyReconstruct Stable with its
    next release.

Lists every section. Double-click a row to go to that section. Columns:
**Section** (number; calibration-grid sections are marked), **Thickness**,
**Locked**, **Brightness**, **Contrast** and **Image Source**. Opening a saved
series locks its sections ([Locking sections](#locking-sections)).

Three more columns are off until you turn them on in **List ▸ Set columns…**:

- **Comment** is a note for the section; double-click the cell to type one.
  Comments save with the series, and a locked section can still have one.
- **Alignment changed** shows when the section's transform in the current
  alignment last changed, in your computer's time zone. The list's title shows
  that alignment. A transform set before this column existed shows "Unknown".
- **Autoseg labels** says what the autoseg labels have on each section:
  "Labeled", "No labels", "Not in volume" (the section has no slice in them), or
  "Unreadable" (the Zarr or its label group is no longer there). It reads the
  Zarr and label group of the series' last **Series ▸ Import series data ▸ From
  neuroglancer zarr labels…**, the first group when you import several at once.
  **List ▸ Set autoseg labels…** picks another, and the choice saves with the
  series. The cells are blank until labels are imported or picked, and read
  "Checking..." while PyReconstruct reads them, which can take longer over a
  network share. **List ▸ Refresh** reads them again.

The context menu locks and unlocks sections, sets brightness and contrast (set,
increment, match the section in view, or optimize), edits thickness, comment and
image source, inserts a section above or below, copies the selected values, and
deletes sections. **Modify ▸ Edit all image sources…** bulk-renames image
sources, and **Modify ▸ Reorder sections** renumbers the sections in order.
Deleting sections, **Reorder sections** and **Optimize…** can't be undone, and
PyReconstruct warns first.

![The Section list docked to the left of the field, with a row for each section: thickness, locked, brightness and contrast.](assets/images/user-guide/09-section-list.png)

![The Section list with the Comment, Alignment changed and Autoseg labels columns on: comments on sections 1 and 3, a change time on sections 1 to 3 and Unknown on 0 and 4, and Not in volume, Labeled or No labels on each section.](assets/images/user-guide/09-section-list-columns.png)

### Z-trace list

Lists all z-traces. Columns: **Name**, **Start**, **End**, **Distance** (length),
**Groups**, **Alignment**. The context menu edits attributes, smooths, manages the
z-trace in 3D and in groups, changes its alignment, and deletes.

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
  transform. With no comparison section, or on a locked section, the command does
  nothing and shows no message.
- **Alignments ▸ Align by correlation** (`Cmd+\`) shifts the current section
  until the part of its image in view lines up with the comparison section. It
  doesn't rotate or scale. It ignores pixels at or below the dark cutoff and at
  or above the bright cutoff, including black image borders. Set the cutoffs in
  **Series ▸ Options… ▸ User/Series**; the defaults are 5 and 250 on a 0 to 255
  scale. Display brightness and contrast don't affect it. When no reliable match
  is found, the section stays where it is and a message says why and what to
  try.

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
  (.off)**, **Stanford PLY (.ply)**, **Stl (.stl)** or **Collada (.dae)**.
  Surface and Spheres objects export; Contours objects and z-trace tubes don't.
  Collada needs the `pycollada` package, which the installers don't include;
  without it the item is disabled and reads **Collada (.dae) (not installed)**.
- **3D ▸ Export quantitative data**, in the same menu, writes each object's
  surface area and volume to CSV. A Surface object is measured on its mesh, so
  check the mesh and the 3D quality settings first; a Spheres object is measured
  from its trace radii. Contours objects are skipped, and PyReconstruct lists any
  object it couldn't measure.

---

## 12. Saving and backups

### Saving

**File ▸ Save** (`Ctrl+S`) writes the series back to its `.jser`. **File ▸ Save
as…** writes a copy to a new location. PyReconstruct does **not** auto-save on a
timer, so save regularly. (If you close with unsaved changes, you are prompted to
save. If a session ends uncleanly, reopening offers to recover it; see
[Opening and creating a series](#4-opening-and-creating-a-series).)

### Backups

A backup is a complete copy of the series saved as an ordinary `.jser` into a
folder you choose, with a filename you configure. There are two ways to make one:

- **File ▸ Backup ▸ Backup now…** (`Ctrl+Shift+B`) saves the current data and writes
  a backup, optionally with a comment appended to the filename.
- **Automatic backups**: enable **Auto-backup (create backup on every save)** in
  the backup settings, and a backup is written every time you Save or Save As.

#### Backup settings

**File ▸ Backup ▸ Settings…** configures the **Backup Folder** and the filename
template. The template is assembled from optional parts joined by a delimiter: a
prefix, the series code, the series name, the date and time (with customizable
strftime patterns), the username, and a suffix. A live preview shows the
resulting filename, and
name collisions get a numeric suffix (`-01`, `-02`, …).

Under **My Defaults (all series)**, set a shared backup folder and auto-backup
choice. **Use my defaults for this series** applies them to the current series;
clear it to set that series' own folder and auto-backup choice under **This
Series**. A series with no backup settings uses your defaults. A series with an
existing backup folder or auto-backup enabled keeps its own settings until you
choose otherwise. The naming template is shared across all series. These
settings are also available under **Series ▸ Options ▸ Backup**.

When backups go in a subfolder named by the series code (the checkbox in **File ▸
Backup ▸ Settings…**, or `{series}` in the folder), codes that differ only by `/`,
`\` or `_` share one subfolder, because each of those becomes `_` in the folder name.
On a case-insensitive filesystem, codes that differ only in upper and lower case
also share one subfolder. Each backup file still gets its own name, so none is overwritten.

![The Backup Settings dialog: This Series, My Defaults (all series) with the backup folder and auto-backup, and Backup Naming with the example backup file name.](assets/images/user-guide/12-backup-settings.png)

#### Restoring a backup

Because backups are just `.jser` files, **restore a backup by opening it** with
**File ▸ Open series…**. If the configured backup folder is missing at save time (for
example a disconnected network drive), PyReconstruct prompts you to set it, or
disables auto-backup until you do.

> **Tip.** Keep your backup folder on separate storage from your working `.jser`,
> and turn on auto-backup for active projects.

---

## 13. Keyboard shortcuts

These are the defaults, in the groups and words of **Help ▸ Shortcuts list** (`?`),
where you can rebind them. A key with `Cmd` or `Option` is written for macOS first;
on Windows and Linux it is `Ctrl` or `Alt`, shown after it.

![The Shortcuts list: each action with its shortcut in a box that can be edited or cleared, and Reset Defaults, Cancel and OK buttons.](assets/images/user-guide/13-shortcuts-list.png)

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

**Help ▸ Online resources** links to:

- this [PyReconstruct user guide](https://pyreconstruct.org/USER_GUIDE/),
- the [Harris lab wiki](https://pyreconstruct.org/harrislabwiki/) and its
  [PyReconstruct guide](https://cloud.wikis.utexas.edu/wiki/spaces/khlab/pages/53543200/PyReconstruct+user+guide),
- this distribution's [source code](https://github.com/dustenhubbard/PyReconstruct),
- the [Kristen Harris Lab website](https://synapseweb.clm.utexas.edu/harrislab) and
  the [Atlas of Ultrastructural Neurocytology](https://synapseweb.clm.utexas.edu/atlas).

Found a bug, have a feature idea, or want to improve the docs? Please open an issue
on this distribution's
**[GitHub Issues](https://github.com/dustenhubbard/PyReconstruct/issues)**. The
in-app **Help ▸ Diagnostics ▸ Report a bug...** and **Help ▸ Diagnostics ▸ Request a feature...** items open the
same place with your version and OS already filled in. If you file another way,
**Help ▸ Diagnostics ▸ Copy diagnostic report** gathers that in one paste, or click the
version/commit shown at the top of the **Help** menu to copy the commit to your
clipboard. **Help ▸ Diagnostics ▸ Email developers** writes to the same team.

---

## Credits

PyReconstruct was created by Michael A. Chirillo, Julian N. Falco, Michael D.
Musslewhite, Larry F. Lindsey, and Kristen M. Harris (Kristen Harris Lab,
Department of Neuroscience, Center for Learning and Memory, **The University of
Texas at Austin**) and introduced in *PNAS* (2025). The upstream project lives at
[SynapseWeb/PyReconstruct](https://github.com/SynapseWeb/PyReconstruct); it succeeds
the original **Reconstruct** by John C. Fiala.

This distribution is independently developed and maintained by **Dusten Hubbard**
(Kristen Harris Lab, **The University of Texas at Austin**). See the
[README](https://github.com/dustenhubbard/PyReconstruct/blob/main/README.md) for provenance, performance notes, and citation details, and
[CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md) to help improve PyReconstruct.
