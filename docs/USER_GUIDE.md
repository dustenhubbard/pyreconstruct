# PyReconstruct User Guide

PyReconstruct is a desktop application for serial-section and volume
electron-microscopy (EM) data. Use it to trace, annotate and reconstruct
structures in 3D. This guide tells you how to install PyReconstruct, make a
series and use the tracing tools. It also gives information about the data
lists, alignment, 3D reconstruction and backups.

> **About screenshots.** The screenshots and clips show PyReconstruct on macOS
> with a small test series.

> **Shortcuts.** This guide shows the default shortcuts. On macOS, `Cmd`
> replaces `Ctrl`, and `Option` replaces `Alt`. On Windows and Linux, `Ctrl`
> replaces `Cmd`, and `Alt` replaces `Option`.
> [Keyboard shortcuts](#13-keyboard-shortcuts) shows the two forms and tells
> you how to change them. To find a command by name, press `Cmd+K`
> ([Getting help](#14-getting-help)).

---

## Quick start

This section is for new users. It shows you how to trace one structure, see it
in 3D and save your work. The links go to the sections that give more
information.

**Before you start**

- Install PyReconstruct ([Installing PyReconstruct](#1-installing-pyreconstruct)).
- Get the images of two or more sections in sequence. If the images are not
  aligned, you can align them in PyReconstruct ([Alignment](#10-alignment)).
- Find the calibration of the images (µm for each pixel) and the thickness of
  the sections (µm). PyReconstruct uses these values for all measurements.

If you do not have images, you can try the drawing tools in the
[welcome series](#the-welcome-series). It opens when you start PyReconstruct
without a file. It has only one section, and you cannot save your work in it.

**Procedure**

1. **Make a series.** Select **File ▸ New series ▸ From images…** (`Cmd+N`) and
   select your images. Then enter the values that PyReconstruct tells you to
   enter, and save the `.jser` file
   ([Creating a new series from images](#creating-a-new-series-from-images)).
2. **Look at the sections.** Press `Page Up` for the next section and
   `Page Down` for the previous section. On a MacBook, press `Fn+↑` and `Fn+↓`.
   To [zoom](#panning-and-zooming-in-any-tool), hold `Cmd` and turn the mouse
   wheel ([Moving between sections](#moving-between-sections)).
3. **Give your structure a name.** Right-click a preset button at the bottom of
   the window. Type a name, for example `d01`, and click **OK**. Then click the
   preset to select it ([Presets](#presets)).
4. **Trace the structure.** Press `C`. Hold the mouse button and drag around the
   structure, then release the button
   ([Closed Trace](#closed-trace-c-and-open-trace-o)).
5. **Trace it on the next section.** Press `Page Up` and trace the same
   structure again. Do this on each section that shows the structure. All traces
   with the same name are one object ([Key terms](#key-terms)).
6. **Correct an error, if necessary.** To
   [undo the last change](#undo-and-redo), press `Cmd+Z`. To delete one trace,
   first press `P`, then press `Cmd+D` to clear the selection. **CAUTION:
   `Delete` removes all selected traces.** Click the trace and press `Delete`
   ([Editing selected traces](#editing-selected-traces)).
7. **See the object in 3D.** Select **Lists ▸ Object list**. Right-click your
   object and select **3D ▸ Add to scene**
   ([Generating a 3D object](#generating-a-3d-object)).
8. **Save your work.** Go back to the main window. In the 3D window, `Cmd+S`
   saves the 3D scene and not the series. In the main window, select
   **File ▸ Save** (`Cmd+S`) to save the `.jser` file. PyReconstruct does not
   save automatically at an interval. Thus, save frequently and set a backup
   folder ([Saving and backups](#12-saving-and-backups)).

**More information**

| To do this | Go to |
|---|---|
| Open a series that you have | [Opening an existing series](#opening-an-existing-series) |
| Correct an autosegmented series | [Proofreading with focus mode](proofreading.md) |
| Learn what each tool does | [The tool palette](#6-the-tool-palette) |
| Measure objects | [Object list](#object-list) |
| Align the sections | [Alignment](#10-alignment) |
| Export images, meshes and volumes | [Saving images and exporting meshes](#saving-images-and-exporting-meshes) |
| Find a command or a shortcut | [Getting help](#14-getting-help) and [Keyboard shortcuts](#13-keyboard-shortcuts) |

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

The [Credits](#credits) are at the end of the guide.

---

## 1. Installing PyReconstruct

There are two methods to install PyReconstruct. We recommend the one-click
installer for most users. Developers, and users of other platforms, can install
from source.

### One-click installers (Windows, macOS, and Linux)

Download the build for your platform from the
current stable release, **v1.26.0**. The Windows, macOS and Linux AppImage
builds include Python. Each link below downloads the installer for that
platform. The
**[Releases page](https://github.com/dustenhubbard/PyReconstruct/releases/latest)**
has all builds, their SHA-256 checksums and the previous versions.

#### Windows

1. Download
   [`PyReconstruct-1.26.0-Windows-x86_64-Setup.exe`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-Windows-x86_64-Setup.exe).
2. Open the downloaded file. The builds are not signed at this time. Thus,
   Windows SmartScreen can show a warning that the publisher is unknown.
3. If the warning shows, click **More info**, then click **Run anyway**.
4. Select one of these modes:
    - **Install for me only**: administrator rights are not necessary.
    - **Install for all users**: an administrator must approve the
      installation.

To upgrade, open a newer installer and select the same mode and the same
folder. In a terminal, `/CURRENTUSER` and `/ALLUSERS` select the same modes.

The installer adds the `pyreconstruct` and `pyrecon` terminal commands to your
PATH. If you install for all users, it adds them to the system PATH. Open a new
terminal to use these commands.

#### macOS

1. Download the file for your Mac:
    - Apple Silicon:
      [`PyReconstruct-1.26.0-macOS-arm64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-arm64.dmg)
    - Intel:
      [`PyReconstruct-1.26.0-macOS-x86_64.dmg`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-macOS-x86_64.dmg)
2. Open the `.dmg` file.
3. Drag **PyReconstruct** onto the **Applications** shortcut.
4. Open PyReconstruct. It has a Developer ID signature, and Apple notarized it.
   The first time, macOS shows its usual message for an application from the
   internet.
5. Click **Open**.

![The PyReconstruct installer window on macOS: the PyReconstruct app icon on the left, an arrow, and the Applications folder shortcut on the right.](assets/images/user-guide/01-macos-dmg-window.png)

If you put PyReconstruct in `/Applications`, all users can use it. To install
it for one user, drag it into `~/Applications`. If you replace a shared copy,
approval from an administrator can be necessary.

Versions before 1.24.0 do not have a signature. To open one of these versions,
use this command one time in Terminal. It clears the quarantine flag:

```
xattr -dr com.apple.quarantine /Applications/PyReconstruct.app
```

#### Linux

On x86_64 Linux with glibc 2.28 or newer, use this command to install the
AppImage:

```
curl -fsSL https://pyreconstruct.org/install.sh | bash
```

Root access and Python are not necessary. The installer adds a `pyreconstruct`
command and a menu entry. If FUSE is missing, the launcher unpacks
PyReconstruct each time you start it. This is slower, and the installer
recommends a FUSE package.

- To update, use the same command again.
- To install PyReconstruct Dev, the nightly build
  ([Update channels](#update-channels)), end the command with
  `bash -s -- --dev`.
- To uninstall, end the command with `bash -s -- --uninstall`. For Dev, use
  `bash -s -- --uninstall --dev`.

You can also install the AppImage manually:

1. Download
   [`PyReconstruct-1.26.0-linux-x86_64.AppImage`](https://github.com/dustenhubbard/PyReconstruct/releases/download/v1.26.0/PyReconstruct-1.26.0-linux-x86_64.AppImage).
2. Make the file executable.
3. Open the file. If you do not have FUSE, start the file from a terminal and
   add `--appimage-extract-and-run` after the file name.

You can also install from source with a system **Python 3.11, 3.12 or 3.13**:

```
curl -fsSL https://pyreconstruct.org/install-from-source.sh | bash
```

### From source (other platforms and developers)

PyReconstruct must have **Python 3.11, 3.12 or 3.13**. Your system `python3`
can be newer, and PyReconstruct does not install with a newer version. The
steps below use [uv](https://docs.astral.sh/uv/getting-started/installation/).
uv downloads Python 3.11 and does not change your system Python. For Python
3.12 or 3.13, change `--python 3.11` to that version.

Install uv and Git before you start.

**Install the newest code**

This procedure installs the newest unreleased code from `main`. The
installation is not editable.

1. Make an environment:

    ```
    uv venv --python 3.11
    ```

2. Activate the environment. On macOS and Linux, use
   `source .venv/bin/activate`. In Windows PowerShell, use
   `.venv\Scripts\Activate.ps1`.
3. Install and start PyReconstruct:

    ```
    uv pip install git+https://github.com/dustenhubbard/PyReconstruct
    PyReconstruct
    ```

If `python3.11` is on your PATH, you can use `venv` and `pip` as an alternative
to uv:

1. Use `python3.11 -m venv .venv`.
2. Activate the environment as shown above.
3. Use `pip install git+https://github.com/dustenhubbard/PyReconstruct`.

**Install for development**

Clone the repository. uv then builds the environment from the `uv.lock` file in
the repository:

```
git clone https://github.com/dustenhubbard/PyReconstruct
cd PyReconstruct
uv sync
uv run PyReconstruct
```

You can also use `venv` here. In an activated environment, `pip install -e .`
makes an editable installation. For the full development procedure, refer to
[CONTRIBUTING.md](https://github.com/dustenhubbard/PyReconstruct/blob/main/CONTRIBUTING.md)
and [DEV_UV.md](DEV_UV.md).

### Starting PyReconstruct

**If you used an installer**

- Open **PyReconstruct** the same as other applications.
- If PyReconstruct is the default application for `.jser` files, you can also
  double-click a `.jser` file.
- To open a series from a new terminal, use
  `pyreconstruct path/to/series.jser`. For PyReconstruct Dev, the command is
  `pyreconstruct-dev`.

On Linux, if the terminal cannot find the command, use the full path that the
installer showed. On macOS, PyReconstruct installs the commands the first time
you start it.

**If you installed from source**

- To start PyReconstruct, use `PyReconstruct`.
- To open a series, use `PyReconstruct path/to/series.jser`.
- To see the other options, use `PyReconstruct --help`.

---

## 2. Keeping PyReconstruct up to date

If you used the Windows or macOS installer, PyReconstruct can update itself.
The updater downloads the new build from GitHub Releases. It **compares the
build with a published SHA-256 checksum before it installs the build**. If the
updater cannot get the checksum, or if the checksum does not agree, the updater
does not install the build.

On Linux, **Help ▸ Check for updates…** shows the terminal command that updates
your installation ([Linux](#linux)).

### Update channels

PyReconstruct has two builds. You can install the two builds on the same
computer.

- **PyReconstruct** uses the **Stable** channel. Use this build for your usual
  work. Its tags have the form `vX.Y.Z`.
- **PyReconstruct Dev** uses the **Nightly** channel. This build has early
  features that had less testing. Its tags have the form
  `vX.Y.Z.devYYYYMMDDHHMM`, with the date and time in UTC. There is a schedule
  for one new build each day if there are new commits.

Each build shows updates only from its channel. Thus, when you update Dev,
Stable does not change. There is no setting to change the channel. To install
the other build, use the download link in the **Help** menu.

### Checking for updates

![The update rows of the Help menu: Check for updates…, Automatically check for updates, which is checked, and Download PyReconstruct Dev (nightly)….](assets/images/user-guide/02-help-menu-updates.png)

Use these steps for updates with the Windows or macOS installer. Some
installations of PyReconstruct Dev prepare the update for the next quit as an
alternative. The end of this section gives more information.

1. Select **Help ▸ Check for updates…**. PyReconstruct looks for a newer build
   on its channel in GitHub Releases. A message tells you if you have the
   newest build, or if the channel has no installer for your platform.
2. If there is a newer build, the update dialog shows. It shows the new
   version, the download size and a link to the release notes. Click **Download
   & Install**.
3. PyReconstruct makes sure that the download is correct. If there are changes
   that you did not save, it then tells you to save them. Save your work.
4. PyReconstruct closes and opens the installer. If you cancel the close, you
   also cancel the installer.
5. Complete the installation:
    - Windows, installed for one user: administrator rights are not necessary.
    - Windows, installed for all users: an administrator must open the
      downloaded installer, select **Install for all users** and select the
      current installation folder.
    - macOS: open the downloaded disk image and replace the copy in
      `/Applications` or `~/Applications`. If you cannot write to that folder,
      an administrator must do this step.

    The update dialog tells you when an administrator is necessary.

6. Start PyReconstruct again.

![The update dialog offering 9.9.9, an example version that does not exist: You have 1.25.0, channel Stable, download 178.7 MB, a Release notes for 9.9.9 link, and Later and Download & Install buttons.](assets/images/user-guide/02-update-dialog.png)

The picture shows an example. There is no version 9.9.9.

After a Stable update, PyReconstruct shows What's New one time. To prevent
this, set **Help ▸ Show What's new after each update** to off.

The update dialog of PyReconstruct Dev also shows the changes in the new
nightly. It includes the changes in the nightlies that you skipped, if they are
available on GitHub. Some Dev installations prepare the update for the next
quit and show **Restart Now**. If you cancel when PyReconstruct tells you to
save, the update stays prepared for a subsequent quit. Nightlies do not show
the What's New popup.

### Checking automatically on startup

**Help ▸ Automatically check for updates** controls the check at startup. The
**default is on**. When it is on, an installed build usually looks for updates
in the background a maximum of **one time in 24 hours**. If you selected a Dev
update before, PyReconstruct can prepare it again at the next start. This can
occur when the automatic check is off.

If there is a newer build, a download icon shows on the right of the status
bar. Put the pointer on the icon to see **Update available** and the version.
The icon stays when you start PyReconstruct again, until you click it. A click
opens the update, the same as **Help ▸ Check for updates…**. If you set the
automatic check to off, PyReconstruct also removes the icon.

![The update icon on the right of the status bar, with an example version shown on hover.](assets/images/user-guide/02-update-notice.png)

### Source / `pip` installs

To update a source installation, use the same method that you used to install
it.

- **Quick uv installation:** activate the environment and use
  `uv pip install --upgrade git+https://github.com/dustenhubbard/PyReconstruct`.
- **uv checkout:** use `git pull`, then use `uv run PyReconstruct`. The second
  command makes `.venv` agree with the lockfile again.
- **Editable installation** (`pip install -e .`): `git pull` is usually
  sufficient, because PyReconstruct uses the files in the working tree.
- **Linux source installer:** select **Help ▸ Check for updates…**.
  PyReconstruct examines its release channel and shows the command that
  installs it again.
- **Environment that has `pip`** (a plain `venv`): select **Help ▸ Check for
  updates…**. PyReconstruct tells you to enter a Git branch. The initial value
  is your saved branch or `main`. PyReconstruct then installs that branch with
  `pip` and starts again.

In an environment that has `pip`, you can also use these commands:

- `PyReconstruct --update` finds the current branch and installs it again. If
  it finds no branch, it installs `main`.
- `PyReconstruct --switch <branch>` installs the branch that you specify.

The uv environments above do not have `pip`. Thus, these `pip` updates do not
operate there, and PyReconstruct does not change. Update these environments
with the uv commands above.

If you want each new commit, use a source installation on `main`. This is the
supported method.

---

## 3. Core concepts

PyReconstruct is for serial-section microscopy. In this method, a block of
tissue is cut into a stack of thin sections. A microscope makes an image of
each section. You then trace structures through the stack.

### Key terms

- **Series**: A full project. It contains a set of sections in sequence and the
  settings for the series. You can work on only one series at a time.
  PyReconstruct keeps a series in one `.jser` file
  ([The `.jser` file](#the-jser-file)).
- **Section**: One slice in the stack. Each section has:
    - A number
    - A background **image**
    - A **magnification** (`mag`) in µm for each image pixel. The magnification
      is also known as the calibration.
    - A **thickness** in µm
    - Values for brightness and contrast
    - Its traces.
- **Trace**: One connected shape or curve on one section. There are two types:
    - A **closed** trace is an outline around an area. An example is the
      outline of a cell.
    - An **open** trace is a curve that has a length but no area. Examples are
      a process and a measurement line.
- **Contour**: All traces that have the same name **on one section**.
- **Object**: All traces that have the same name **in the full series**. You
  can reconstruct objects in 3D and measure them in the
  [Object list](#object-list). There is no special step to make an object.
  Traces with the same name are one object.
- **Z-trace**: One curve that goes **across sections**. Each point has a
  section number. Use a z-trace to measure distances through the volume.
- **Flag**: A marker at a point on a section. A flag has a label, comments and
  a condition (resolved or unresolved). It can also have a color. Use flags for
  tasks, questions and inspections.
- **Transform**: The affine transform of a section, with six numbers
  (`a b c d e f`). The numbers `a b d e` give the rotation, the shear and the
  scale. The numbers `c f` give the x and y translation. PyReconstruct applies
  the **same** transform to the image and to the traces. Thus, the traces stay
  in position on the image.
- **Alignment**: A set of transforms with a name. The set has transforms for
  the sections of the series. A series can have more than one alignment, and
  you can change from one to a different one ([Alignment](#10-alignment)).
- **Host / inhabitant**: A relation between two objects. One object (the
  inhabitant) can have a different object as its host. This relation is
  optional. Hosts keep related structures organized. They also put these
  structures in groups in the 3D scene.

### The `.jser` file

A `.jser` file is a JSON document. It contains:

- The settings for the series
- The data for each section, which includes the image file name, the
  magnification and the thickness
- The edit history.

**The `.jser` file does not contain the images.** For each image, it contains
only the file name. The image files stay in the image folder of the series. If
you move or share a series, also move or share the images.
[Opening an existing series](#opening-an-existing-series) tells you how
PyReconstruct finds the images again.

While a series is open, PyReconstruct unpacks it into a hidden working folder.
This folder is adjacent to the `.jser` file. PyReconstruct packs the series
again when you save.

**CAUTION: Do not move or delete the working folder. It contains your unsaved
work.**

### Images and Zarr

The section images can be **JPG/JPEG, PNG, TIF/TIFF or BMP** files.

For large images, PyReconstruct can use multiscale **Zarr** image stores. With
a Zarr, PyReconstruct loads only the parts of the image that are necessary for
the current view. It does not load the full image at each section change. To
convert the images of a series, refer to
[Image directory and Zarr conversion](#image-directory-and-zarr-conversion).

---

## 4. Opening and creating a series

### The welcome series

If you start PyReconstruct without a file, it opens the **welcome series**.
This is a small example that you can use to try the tools. You cannot save the
changes or make a backup of them. PyReconstruct closes the welcome series and
does not show a message. To keep your work, make or open a different series.

PyReconstruct records a **username** with your edits. The initial username is
the login name of your computer. To change it, select **File ▸ Change
username…**.

![The main window on first launch, showing the welcome series: a PyReconstruct logo image on the field, with the tool palette on the right and the trace palette at the bottom.](assets/images/user-guide/04-welcome-series.png)

### Opening an existing series

To open a `.jser` file, select **File ▸ Open series…** (`Cmd+O`).

**File ▸ Open recent series** shows the last ten series that you opened. The
newest is first. The list does not include the open series or files that
PyReconstruct cannot find. To empty the list, select **Clear recents**.

**File ▸ Close series** goes back to the welcome series. It does not quit
PyReconstruct.

<figure class="clip" markdown>

![Clip: over the welcome series, the pointer opens the File menu and clicks Open series…, and the shapes1 test series opens on section 0.](assets/images/user-guide/04-open-series-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/04-open-series.mp4){ .clip-src }

<figcaption markdown>**File ▸ Open series…**, then select the `.jser` file. The clip does not show the file dialog.</figcaption>
</figure>

![A small test series open on section 0: a star, a circle, a triangle, a diamond and a rectangle traced over a gray image.](assets/images/user-guide/04-series-open.png)

If PyReconstruct cannot find the images when it opens a series, it looks for
the image of the current section adjacent to the `.jser` file. If the image is
not there, PyReconstruct shows "Images not found. Would you like to locate
them?"

- Select **Yes** to find the image folder.
- Select **No** to open the series without the images.

To select the folder or the Zarr subsequently, use **Series ▸ Images ▸
Find/change image directory**.

If a series has no series code, PyReconstruct tells you to enter one when the
series opens ([step 6 below](#creating-a-new-series-from-images)).

#### Recovering an unsaved session

If PyReconstruct stops suddenly, for example because of a crash, the working
folder can stay on the disk. PyReconstruct can recover the work from this
folder. The next time you open the series, it shows this message: "An unsaved
version of this series has been found. Would you like to open it?"

This is only for a crash. If you close a series and select not to save,
PyReconstruct discards the unsaved work.

**CAUTION: If you are not sure, click Yes. If you click No, PyReconstruct
permanently deletes the unsaved work.**

- **Yes** opens the unsaved work. Examine it, then save.
- **No** deletes the unsaved work and opens the last saved version of the
  series.

**If PyReconstruct cannot identify the section files**

Sometimes PyReconstruct cannot identify the section for each file in the
working folder. For example, this can occur when:

- The series file refers to a missing file
- The series file contains a section or a file number two times
- More than one file has the file number of a section.

PyReconstruct then shows a different message. It tells you the cause and gives
you two alternatives:

- **Open last saved** moves the full working folder to the path in the message.
  It then opens the last saved version of the series. PyReconstruct does not
  delete the folder that it moved.
- **Cancel** does not open the series and does not change the working folder.

If PyReconstruct cannot move the folder, it tells you and does not open the
series.

**CAUTION: Do not delete the working folder. It can contain unsaved changes.**

Make sure that you have permission to change folder names in the location of
the series. Then, open the series again.

**If PyReconstruct cannot open the unsaved version**

A different message tells you that PyReconstruct cannot open the unsaved
version. This occurs when:

- PyReconstruct cannot read the series file in the working folder. This file
  contains the list of the section files.
- PyReconstruct cannot read a different file that is necessary to examine that
  list.
- The folder has series files only with other names.

PyReconstruct does not open the series and does not change the folder.

**CAUTION: Do not delete files in the working folder or change their names.
Make a copy of the folder before you try to find the problem.**

PyReconstruct reads and saves the series file only with the name of the series.
It does not use a copy or a link that has a different name. This includes a
name that is different only in capital letters.

**If the series is in use**

If the series is open in a different PyReconstruct window, PyReconstruct shows
**Series In Use** and does not open it. Two windows that write to the same
series can cause damage to it. Close the series in the other window first.
Immediately after a crash, wait ten seconds and try again.

### Creating a new series from images

**Before you start**

Make sure that the numbers in the image file names have the same number of
digits. For example, use `s002.tif` and `s010.tif`. PyReconstruct sorts the
file names as text. As text, `s10.tif` comes before `s2.tif`.

**Procedure**

1. Select **File ▸ New series ▸ From images…** (`Cmd+N`).
2. Select the images of the sections. PyReconstruct gives a number to each
   section in the sequence of the file names. The first number is 0.
3. Type a name for the series.
4. Enter the calibration of your images in µm for each pixel. The initial value
   is **0.002** (2 nm for each pixel).
5. Enter the thickness of your sections in µm. The initial value is **0.05**.
   The Object list uses the thickness to calculate the volume and the flat
   area.
6. The series opens and shows a **Series Code** box. This short code identifies
   the series, also when the file name changes. PyReconstruct can show a code
   that it makes from the series name. Keep this code, or type a different
   code.
7. Click **OK**. This box does not have a Cancel button.
8. Read the notice. Make sure that the calibration and the section thickness
   are correct.
9. Select the folder for the `.jser` file, make sure that the file name is
   correct, and save.

![The New Series prompt "Enter image calibration (µm/px)", with the default 0.002000, and Cancel and OK buttons.](assets/images/user-guide/04-new-series-calibration.png)

**Changes after the procedure**

- To change the series code, select **Series ▸ Series code ▸ Set series
  code…**.
- To change the calibration, select **Series ▸ Calibration ▸ Manually set pixel
  mag…**.

### Other ways to create a series

**File ▸ New series** also has these commands:

- **From scaled images…** makes a series from a scaled Zarr directory that you
  have. The directory must contain a `scale_1` folder. PyReconstruct then tells
  you to enter the name, the calibration and the thickness.
- **From legacy .ser…** makes a series from the XML `.ser` files of legacy
  *Reconstruct*. It keeps the calibration in those files and shows it in the
  same notice. A section without an image gets the calibration of the other
  sections.
- **From neuroglancer zarr…** makes a series from a Neuroglancer Zarr.

### Image directory and Zarr conversion

**Series ▸ Images** has these commands:

- **Find/change image directory** sets the folder or the Zarr that contains the
  images of the series. PyReconstruct saves this setting with the series.
- **Convert to scaled images** writes the images of the series into a new
  scaled Zarr.
- **Update image scales** adds the missing smaller image scales to a Zarr that
  has `scale_N` folders. It does not change the scales that are there. It
  cannot update the previous layout, which has the images at the top level.

To convert the images:

1. Select **Convert to scaled images**.
2. Enter a new name. If the name does not end in `zarr`, PyReconstruct adds
   `.zarr`. If there is a file or a folder with that path, PyReconstruct shows
   "The output path already exists" and does not convert the images. Then, try
   again with a different name.
3. Keep the **Zarr converter** window open until it shows "Zarr processing
   done".
4. Select **Find/change image directory** and select the new Zarr. If you do
   not do this step, the series continues to use the initial images.

### When a Zarr names its images differently

A Zarr can have different image names from the series that it came from. For
example, the series has `IMG_000.tif`, and the Zarr has `000_IMG_grid000.tif`.
The series then shows no images, although you selected the correct Zarr.

Select the Zarr in **Series ▸ Images ▸ Find/change image directory**. If the
Zarr contains none of the image names of the series, PyReconstruct tries to
find one Zarr image for each section. It compares the numbers in the image
names:

- PyReconstruct uses the first number or the last number in each name. Zeros at
  the start have no effect. Thus, `001` and `1` are the same number.
- The series and the Zarr must have the same numbers, and each number must
  occur only one time. PyReconstruct refuses a match that has too many images,
  a missing image or an offset. An example of an offset is images 1 to 100 and
  images 0 to 99.
- If the first number and the last number give two different matches,
  PyReconstruct refuses the match, because the correct one is not clear.
- PyReconstruct uses the number in the image name of the series, not the
  section number. These numbers can be different after you insert, remove or
  reorder sections.

If PyReconstruct cannot match the names, a message tells you the cause and no
names change. If the Zarr contains one or more of the image names of the
series, PyReconstruct does not try to match the names. It identifies the others
as missing images.

If the names match, the **Match Image Names** window shows each section with
its current image name and its Zarr image name. The window also shows the
traces of some sections on the new images. Look at these pictures to make sure
that the match is correct. If an image number is different from its section
number, the window identifies the section and shows it first.

- **Use these names** gives each section its Zarr image name. The series file
  changes when you save.
- **Cancel** does not change the names. The series continues to use the
  selected Zarr, and thus it does not show the images.

The match does not change, move or write data in the Zarr. Thus, it has no
effect on other series that use the Zarr.

If the Zarr has a `scale_1` folder but no smaller image scales, PyReconstruct
can then show a message about these scales. **Yes** writes the scales into the
Zarr. **No** does not change the Zarr. PyReconstruct does not show this message
for a Zarr that has its images at the top level.

---

## 5. The main window and navigation

The main window shows the image of the current section with its traces on top.
This area is the **field**. These overlays are on the field:

- The **tool palette**: the column of tool buttons. Its default position is the
  top right.
- The **trace palette**: the preset buttons at the bottom center
- The section buttons
- The brightness and contrast sliders
- The scale bar.

You can drag each overlay to move it
([how to get an overlay back](#showing-and-hiding-interface-elements)).

![The main window with its parts labeled: the field, the tool palette at the top right, the brightness and contrast sliders, the section buttons at the bottom right, the trace palette at the bottom center, and the scale bar at the bottom left.](assets/images/user-guide/05-main-window-labeled.png)

### Moving between sections

- `Page Up` and `Page Down`: go to the next section and the previous section.
- Mouse wheel on the field: turn it up for the next section and down for the
  previous section. This operates in all tools.
- Trackpad on the field: swipe with two fingers.
- **Section ▸ Go to section…** (`Cmd+G`): go to a section number.

If the trackpad moves the sections in the incorrect direction, change **Reverse
trackpad section scrolling** in **Series ▸ Options… ▸ User/Series**. On macOS,
the default is on. PyReconstruct saves this setting on your computer. It has no
effect on a mouse wheel or on zoom.

<figure class="clip" markdown>

![Clip: the pointer clicks the up arrow button at the bottom right and section 1 shows, then clicks the down arrow and section 0 is back.](assets/images/user-guide/05-move-between-sections-poster.png){ data-width="1280" data-height="720" }

[▶ 6 s · loops](assets/videos/user-guide/05-move-between-sections.mp4){ .clip-src }

<figcaption markdown>**Click ▲ for the next section and ▼ for the previous one.**</figcaption>
</figure>

### Panning and zooming (in any tool)

- To **zoom** at the pointer, hold `Cmd` and turn the mouse wheel. On a
  trackpad, hold `Cmd` and swipe with two fingers.
- To **pan**, press the middle mouse button and drag. If you do not have a
  middle button, for example on a trackpad, use the [Pan/Zoom](#panzoom-z)
  tool.
- To make the image fit the view, press `Home`.
- To set an accurate zoom, select **View ▸ View magnification…**. Use this when
  figures must have the same scale.

### Brightness and contrast

Use the sliders at the right to change the current section. You can also use
these keys, or **Edit ▸ Brightness/contrast**:

- `=` and `-` increase and decrease the brightness.
- `]` and `[` increase and decrease the contrast.

**Profiles**

A profile is a set of brightness and contrast values. A series can have more
than one profile. To see them, select **Series ▸ Brightness/contrast
profiles…**. The values at the start of a series are the **original** profile.
You cannot remove this profile or change its name.

The status bar shows the name of the profile. The palette shows its values.

**Changes to a profile**

Before the first brightness or contrast change to a profile in an open series,
PyReconstruct shows **Preserve Profile**:

- **Yes** makes a copy with a name that you enter, and PyReconstruct then uses
  the copy. The initial profile does not change.
- **No** changes the current profile. PyReconstruct first keeps a copy with a
  name such as `original (backup)`.
- **Cancel** does not make a change.

If you do not want this message or a backup, select **Change the current
profile without asking or saving a backup** in **Series ▸ Options… ▸ View**.
PyReconstruct then does not keep a copy of the previous values. Alignment
changes continue to show the message.

**Changes to more than one section**

1. Select the sections in the Section list.
2. Right-click the selection and select a command from **Brightness/contrast**.

**Reset to 0, 0** shows each image as the microscope recorded it. **Edit ▸
Undo** undoes the change on all sections.

**Make sections look the same**

Sections can have different brightness and contrast when their values are the
same. To make them look the same:

1. Select the sections in the Section list. You can select all of them.
2. Right-click the selection and select **Brightness/contrast ▸ Optimize…**.

PyReconstruct measures the image of each selected section. It ignores black
areas where a section has no image. It then adjusts each section to the median
of the sections, in a profile with the name **uniform**. PyReconstruct then
uses this profile.

- A blank section or an almost white section keeps its values. PyReconstruct
  shows you the names of these sections.
- The images and the original profile do not change.
- A series opens with the profile that you saved it with. Thus, it opens with
  uniform until you select a different profile.
- If you use **Optimize…** again, it replaces the uniform values.
- **Edit ▸ Undo** undoes the full operation.

**Export with brightness and contrast**

**File ▸ Export series ▸ To Neuroglancer (Zarr)…** writes the images without
brightness or contrast. To write the images as the field shows them in the
current profile, select **Apply brightness/contrast** in the dialog. For
example, use this to train a model, or to use a model, on images that look the
same. The export saves the series first.

With **Apply brightness/contrast**, PyReconstruct first examines the sections
in the export. The export stops before it writes or replaces the Zarr if one of
these sections has one of these problems:

- The section does not have the current profile.
- The current profile of the section is not two numbers.
- The current profile has values outside -100 to 100, and the field shows a
  different profile for that section.

**Profiles with incorrect values**

A section file can contain a profile that has values outside -100 to 100, or
values that are not two numbers. PyReconstruct then does these steps:

- If the section has a profile in the range, PyReconstruct shows the section
  with a profile in the range.
- If the section has no profile in the range, PyReconstruct uses two numbers as
  they are in the file. A slider for a value above 100 stays at its end.
- Sometimes the first section that a series shows does not have the saved
  profile. It can also have the saved profile out of the range together with a
  profile in the range. PyReconstruct then uses a different profile on that
  section, if one has two finite numbers.

You cannot select a profile that is not two numbers. You also cannot select a
profile out of the range if the section has one in the range. PyReconstruct
tells you the cause and keeps the current profile.

The profiles dialog can refuse the profile that you selected, or it can be
unable to read the profile in the section file. The dialog then does not apply
its other changes.

### Scale bar

PyReconstruct selects a length for the scale bar that fits between the other
overlays. The label shows the length. If you zoom out too far, there is no
space for the label, and PyReconstruct hides the bar.

To set a length, right-click the bar and select **Set the scale bar length…**.
If that length is too long for the space, PyReconstruct makes the bar shorter
in steps of ten. For example, 3.2 µm becomes 0.32 µm, then 0.032 µm. If no
length fits, PyReconstruct hides the bar. PyReconstruct keeps the length that
you typed and uses it when there is sufficient space again.

To use an automatic length again, right-click the bar and select **Size the
scale bar automatically**.

### Showing and hiding interface elements

The **View** menu has a checkbox for each of these elements: **Trace palette**,
**Section increment buttons**, **Brightness/contrast sliders** and **Scale
bar**. To put all overlays back in their initial positions, select **View ▸
Palette ▸ Reset palette position**.

**View ▸ Left handed** moves the pencil cursor to the opposite side.

### Vesicle map

A vesicle map shows where a computer model finds synaptic vesicles. The map is a
color over the image. It changes no traces, and PyReconstruct does not save it
in the series.

To open a map:

1. Select **View ▸ Vesicle map ▸ Choose map…**.
2. Select the map, a file such as `ves.zarr.zip`. If the map is a folder, select
   the file `ves.zarr.place.json` beside it.

If the folder and the zip have the same name before `.zip`, PyReconstruct opens the
zip. Keep the folder and its place file together in a separate location to open the
folder.

The map must have a place file, such as `ves.zarr.place.json`, in the same
folder. The place file tells PyReconstruct where the map is in the series.

Check the series name in the label at the top of the field. The model used this
series to make the map.

To hide the map or show it again, press `M`. You can also use **View ▸ Vesicle
map ▸ Show map**, or **View ▸ Toggle vesicle map** in the field menu. If you
already use `M` for another command, that command keeps the key and the map has
none. To give it a key, see [Keyboard shortcuts](#13-keyboard-shortcuts).

Orange shows the signal. A stronger color means that the model is more sure.
Where the signal is very low, you see only the image. The label tells you that the
map is on. It also tells you what the map cannot show:

- **Loading…**: PyReconstruct reads the map. You can continue to work.
- **Gray stripes: no map here**: there is no map for this area. The area can have
  vesicles.
- **Zoom in to see the map**: the view is too large to read.
- **Section 12 is not in the map**: the map does not have this section.
- **The map can be out of place**: the map has a different alignment for this
  section, or no alignment for it. The color can be away from its vesicles.
- **No color: PyReconstruct cannot match section 12 to the map**: you inserted or
  moved sections, changed an image name or the image folder, or calibrated the
  series after you chose the map. Another program can also change the image name or
  the pixel size. When you choose the map, PyReconstruct remembers a section only if
  no other section has its image name. The other sections, and those without an
  image name, have no color when you open the series again.

    If you undo the calibration, the color comes back. If the images are the same
    as when you chose the map, refresh the Section list with **List ▸ Refresh**.
    Then choose the map again. Do the same if the model made the map after the
    change. For all other changes, the map needs a new place file.

- **Some of the map cannot be read**: PyReconstruct could not read a part of the
  map. A network drive that stops can cause this. Hide the map and show it to try
  again.
- **The map file changed**: a new file replaced the zip of the map. Choose the map
  again.

PyReconstruct does not detect changes in a map folder. If a program writes the
folder again, choose the map again.

The place file has the section numbers and the pixel size from the time when the
model made the map. PyReconstruct cannot detect a change that you made before you
chose the map. If you insert or move sections, or calibrate the series, after that
time, the map needs a new place file.

!!! warning

    Look at the image before you use the signal. The model learned from the
    inside of axons. Signal outside an axon can be false.

The map is in the picture when you copy or save a view. To get the view without
the color, hide the map first.

When you open a series, the map is off. Press `M` to open the map that you chose
last. PyReconstruct remembers one map for each series code, for your account on
this computer. If you move the map, choose it again. If PyReconstruct cannot reach
the map, connect its drive and press `M` again.

PyReconstruct compares the size and the modification time of the zip and its place
file. For a map folder, it compares only the place file. If a value is different,
PyReconstruct does not open the map. It cannot detect a change that keeps these
values. After you replace or change a map or its place file, always choose the map
again.

To match a section to the map, PyReconstruct uses the image folder, the image name
and the pixel size. It cannot detect other images with the same names at the same
path. If you replace images, do not use the old map.

If the series file does not have the full path of the image folder, choose the map
again in each session. To keep the full path, select the folder with **Series ▸ Images
▸ Find/change image directory** and save the series.

### Theme

To change the theme, select **View ▸ Change theme…** and select **Default** or
**Dark**. You can also set the theme in **Series ▸ Options… ▸ View**.

![The main window in the Dark theme: the menu bar, status bar and palette buttons turn dark gray.](assets/images/user-guide/05-dark-theme.png)

---

## 6. The tool palette

To change tools, click a button in the tool palette or press its key. To open
the settings of a tool, right-click its button. The Pointer, Knife, Closed
Trace, Open Trace, Grid and Flag tools have settings.

To open the field menu, right-click the field
([Working with traces](#8-working-with-traces)). This operates in all tools,
but not in Pan/Zoom and Ztool. A right-click has a different effect in these
conditions:

- While you draw a line with clicks, a right-click completes the line.
- While you make a host link, a right-click cancels the link.
- On a flag, a right-click opens the flag.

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

The Pointer selects and moves traces, z-trace points and flags.

- To select or deselect a trace, click it.
- To select an area, click an empty space and drag. The default area is a
  freehand lasso that selects only the traces that are fully in it.
- To move all selected items together, click a selected trace and drag.
- To select the traces outside an area, hold `Shift` and drag. The outline is
  green.

A `Shift+drag` selects only from the object groups that you choose. If you have
not chosen a group yet, PyReconstruct asks you to choose one. It keeps your
choice while the series is open. It asks again after you rename or delete a
chosen group, or undo such a change.

A `Shift+drag` selects a trace if its center is outside the area and at least
one of its points shows in the field. At least one point must be 2 pixels or
more from the edge of the field. If all the points are on one pixel,
PyReconstruct does not select the trace. The result replaces the selection. In
focus mode, `Shift` does not change the drag.

To keep a second area, hold `Shift` and drag again. You can pan or zoom between
two drags. Each drag selects again from the traces that show at that time and
are outside all the areas. To start again, press `Cmd+D` first. If you change
the selection, the next drag also starts again. After you reload the section or
change the alignment, draw the loops again.

To change the groups, right-click the Pointer button.

To change the selection area, right-click the Pointer button. You can select
**Rectangle** or **Lasso**. You can also select all traces that the area
touches.

![The Pointer settings dialog: Shape (Rectangle or Lasso), Select (All touched traces or Only completed encircled traces), and Display closest field item.](assets/images/user-guide/06-pointer-options.png)

### Pan/Zoom (`Z`)

- To pan, drag with the left button.
- To zoom, drag up or down with the right button.

### Knife (`K`)

The Knife cuts selected traces along a freehand line.

**CAUTION: By default, the Knife discards a piece that is smaller than 1% of
the initial trace.** To keep small pieces, right-click the Knife button and
decrease **% original trace** (the default is **1.0**). To keep all pieces, set
it to 0. The same dialog has **Smooth cuts**.

1. Select the traces to cut. They must have the same object name, and they must
   be all open or all closed.
2. Drag the Knife across the traces.

The Knife cannot cut a closed trace that has an outline that crosses itself.
PyReconstruct tells you and does not cut the traces. Draw the crossing again
with the [Scissors](#scissors-shiftk) tool. For autosegmented traces, try
**Series ▸ Clean up ▸ Repair self-crossing traces…**.

The Knife ignores a right-click during a cut. Thus, if the side button of a
tablet pen is set to right-click, it cannot cancel the cut. To change this,
clear **Ignore the other mouse buttons** in the same dialog. A right-click then
cancels the cut and opens the field menu.

![The Knife settings dialog: % original trace set to 1.0, Smooth cuts, and Ignore the other mouse buttons, which is checked.](assets/images/user-guide/06-knife-options.png)

### Scissors (`Shift+K`)

The Scissors open a trace again, and you can then draw part of it again.

1. Click near the part that you want to replace. The trace becomes a line of
   points that ends at the nearest point. On an open trace, the click also
   removes the shorter side.
2. Press `Backspace` to remove points from that end.
3. Click to add new points.
4. Right-click to complete the trace.

### Closed Trace (`C`) and Open Trace (`O`)

These tools draw new [closed or open](#key-terms) traces. A new trace gets the
name and the color of the selected preset.

<figure class="clip" markdown>

![Clip: the pointer clicks the Closed Trace button, drags a loop beside the star and lets go, and the new orange trace stays selected.](assets/images/user-guide/06-draw-closed-trace-poster.png){ data-width="1280" data-height="720" }

[▶ 8 s · loops](assets/videos/user-guide/06-draw-closed-trace.mp4){ .clip-src }

<figcaption markdown>**Click Closed Trace (or press `C`), then drag a loop and release the button.** The trace gets the name and the color of the selected preset.</figcaption>
</figure>

#### Drawing modes

To select the drawing **mode**, right-click one of the two buttons:

- **Scribble**: hold the button and drag to draw freehand. Release the button
  to complete the trace.
- **Poly**: click to add each point. Right-click to complete the trace.
  `Backspace` removes the last point.
- **Combo** (the default): a click that does not move the pointer starts a line
  of points. The time that you hold the button has no effect. If you press the
  button and drag, you draw freehand.

![The Closed Trace settings dialog: Mode (Scribble, Poly or Combo), Closed Trace Shape (Trace, Rectangle or Ellipse), Automatically merge overlapping traces, and Apply rolling average while scribbling.](assets/images/user-guide/06-closed-trace-mode-dialog.png)

#### Shapes and merging

For **Closed Trace**, you can also select a **shape**: freehand **Trace**,
**Rectangle** or **Ellipse**. For a rectangle or an ellipse, drag to set the
dimensions.

**Automatically merge overlapping traces** merges a new closed trace with the
closed traces that it overlaps. The traces must have the same name, and they
must be all positive or all negative.

- The default for **Only merge selected traces** is on. Clear it to include
  traces that are not selected.
- PyReconstruct does not merge hidden traces unless **Toggle show all** is on.

**Apply rolling average while scribbling** smooths a freehand line when you
release the mouse button.

![A new closed trace, drawn freehand in orange beside the star.](assets/images/user-guide/06-closed-trace-drawn.png)

### Stamp (`S`)

The Stamp puts a copy of the shape of the selected preset on the section.

- To add one stamp, click. The pointer is the center of the stamp, and the
  preset gives the stamp radius.
- To set the dimension of the stamp, click and drag. The diameter is the
  distance that you drag.

To set the shape and the radius, right-click the preset ([Presets](#presets)).

### Grid (`G`)

Click to add a rectangular array of traces. To change the array, right-click
the Grid button. You can set these values in X and Y:

- The **Element size**
- The **Distance** between the elements
- The **Number** of elements.

The default for **Sampling frame** is on. Each element is then a counting frame
for stereology, with a red exclusion line and a green inclusion line. If you
clear **Sampling frame**, each element is a copy of the shape of the selected
preset. PyReconstruct stretches the shape to the element size.

![The Grid settings dialog: element size, distance and number in X and Y, and Sampling frame, which is checked.](assets/images/user-guide/06-grid-options.png)

### Flag (`F`)

Click to add a [flag](#key-terms), which is a `⚑` marker. Enter its name and
its color. You can also enter a comment.

Right-click the Flag button to set the default name, the default color and the
flag size. You can also set the flags that PyReconstruct shows: **All flags**,
**Only unresolved flags** (the default) or **No flags**.

![The dialog a click with the Flag tool opens: Name (flag_1), Color, and an empty Comment box.](assets/images/user-guide/06-flag-new.png)

![The Flag settings dialog: Default name, Default color, Size of all flags, and Display (All flags, Only unresolved flags or No flags).](assets/images/user-guide/06-flag-options.png)

Use the Pointer tool to select and move flags. To open the dialog of a flag,
right-click the flag. In this dialog, you can change the name and the color,
add comments and set the flag to **Resolved**. The [Flag list](#flag-list)
shows the flags of the full series.

### Host (`Q`)

The Host tool sets [host](#key-terms) relations between objects.

1. Click a trace of the object that will have a host. PyReconstruct draws a
   line from this trace while you select the host.
2. Click a trace of the host.

To cancel a link before you complete it, right-click or change tools.

An object cannot be its host, and two objects cannot be hosts of each other.
The [Object list](#object-list) also has a column for hosts. You can set hosts
from its context menu.

### Z-trace tool

The **Ztool** button is the last button in the palette. It draws a
[z-trace](#key-terms) and has no keyboard shortcut.

1. Click to add a point.
2. Change sections with the mouse wheel.
3. Click again to add the next point.
4. Right-click to complete the z-trace.

If you change to a different tool before you complete the z-trace, you can go
back to Ztool and continue the z-trace. The z-trace gets the name and the color
of the selected preset.

---

## 7. The trace palette

The trace palette is the block of preset buttons at the bottom of the window.
The selected preset gives new traces their name, color, tags and fill. It gives
the Stamp tool its shape and stamp radius. The name of the preset shows above
the palette, in the color of the preset.

![The trace palette: two rows of ten preset buttons, with the selected preset's name, circle1, above them in orange.](assets/images/user-guide/07-trace-palette.png)

### Presets

The default palette has **20 presets**, in two rows of ten.

- To select a preset, click it or press a number key. `1` to `9` and `0` select
  the first ten presets. `Shift+1` to `Shift+0` select the next ten. The layout
  has no effect on these keys.
- To edit a preset, right-click it. You can also press `Cmd` and its number,
  with `Shift` for the second ten. You can change its name, color, fill mode,
  tags and shape. You can also change the **Stamp radius (microns)** that the
  Stamp tool uses.
- To change the layout, set **Trace buttons per row** and **Tool columns** in
  **Series ▸ Options… ▸ View**. PyReconstruct uses these settings for all
  series and keeps them after you quit.

The buttons wrap or become smaller to fit the window. The window has a minimum
size at which you can click each button. If a preset name is too long,
PyReconstruct does not show the middle of the name. Thus, you can always see a
number at the end. To see the full name, put the pointer on it.

![The dialog a right-click on a preset opens: Name, Color, Shape, Fill, Stamp radius (microns), Trace Tags and Object Groups.](assets/images/user-guide/07-trace-palette-edit.png)

### Buttons beside the palette

The small buttons at the right of the palette control the numbers in your
presets:

- **+** and **-** increase and decrease a number in curly brackets in the name
  of a preset. For example, `d{01}` draws traces with the name `d01`. After
  **+**, it draws `d02`.
- The ring buttons set the presets that **+** and **-** change. The linked
  rings (the default) are for all presets. The single ring is for only the
  selected preset.
- **☰** opens [all palettes, and you can then edit them](#managing-palettes).
- **?** shows help.

A number in angle brackets increases with each trace that you draw. For
example, `sp<01>` gives the names `sp01`, `sp02`, and so on.

### Managing palettes

A series can have more than one palette. To open all palettes, select **Series
▸ Trace palette ▸ Edit all palettes…** (`Cmd+Shift+P`) or click the **☰**
button. Each palette has a tab with a table. The table has a row for each
preset, in the sequence of the buttons. The series does not change until you
click **OK**.

**Edit the cells**

- To edit a cell, double-click it or press `Enter`. **Color** opens a dialog.
- To select a rectangle of cells, drag or `Shift`-click.
- You cannot change **Shape** and **Stamp Radius** in the table. **Paste** and
  **Fill down** do not change them. To change them, right-click the preset in
  the palette.
- **Copy** (`Cmd+C`) and **Paste** (`Cmd+V`) operate in a palette, between
  palettes and with a spreadsheet. A paste starts at the top left of the
  selection. To paste one cell into many cells, select all of them first.
- **Fill down** (`Cmd+D`) copies the top selected row into the rows below it.
  The last number in a name increases by 1 and keeps its zeros. For example,
  `d10_plen_02` comes after `d10_plen_01`. If a name has no number, **Fill
  down** copies the name with no change.
- To use a different step, type the first two names and select a minimum of
  three rows. For example, `d10_plen_06` comes after `d10_plen_02` and
  `d10_plen_04`.

**Change the rows and the palettes**

- **Add buttons** puts a copy of each selected preset below the selection.
- **Remove buttons** removes all selected rows. A palette must have a minimum
  of one row.
- **Undo** (`Cmd+Z`) and **Redo** operate on one change at a time while the
  editor is open. This includes changes to the tabs.
- To add a palette, click **+**.
- To rename, duplicate, move or delete a palette, right-click its tab. You can
  also drag the tab to move it.

The number keys select the first 20 presets. If a palette has less than 20
presets, the remaining keys have no effect.

**Series ▸ Trace palette** also has these commands:

- **Reset current palette** puts the default presets back.
- **Export as CSV…** saves the current palette.
- **Import from CSV…** adds a file as a new palette.

**Copy attributes to a preset**

**Edit ▸ Paste attributes to palette** (`Shift+G`) gives the selected preset
the name, the color and the radius of the first copied trace. If the trace
clipboard is empty, it uses the first selected trace. **Paste attributes to
palette (+shape)** (`Cmd+Shift+G`) also copies the shape, the tags and the
fill. These commands do not operate in focus mode.

#### Palette CSV format

A CSV file for a palette has these rules:

- The `TagsJSON` column contains the tags as a JSON list, for example
  `["axon,1", "two words"]`. An import also accepts previous files that have a
  `Tags` column with spaces between the tags.
- Each row must have six columns.
- Each row must have the same number of X and Y coordinates. The coordinates
  must be finite, and they must not all be the same point.
- The `Fill` column must have a style and a condition, with a space between
  them. The style is `none`, `transparent` or `solid`. The condition is `none`,
  `selected`, `unselected` or `always`.

If a row is not correct, PyReconstruct cancels the import and does not change a
palette.

---

## 8. Working with traces

To open the field menu, right-click the field. This menu has two different
commands that change a name:

- **Trace ▸ Edit attributes…** (`Cmd+E`) changes only the selected traces on
  the current section. If you change their name, they become a different
  object.
- **Object ▸ Edit attributes of traces…** changes the object in the full
  series. To change the name of an object on all sections, use this command. Do
  not change the section range in the dialog, which is from the first section
  to the last.

For z-traces, select **Ztrace ▸ Edit z-trace attributes…**.

### Editing selected traces

- **Edit attributes…** (`Cmd+E`) changes the name, the color, the tags and the
  fill mode.
- **Merge traces** (`Shift+M`) merges the external outlines of the selected
  closed traces that overlap or touch. The traces must have the same name, and
  they must be all positive or all negative. If the selection has positive and
  negative traces, PyReconstruct does not change it.
- **Hide** (`Shift+H`) hides the selected traces. To show all hidden traces on
  the current section, select **View ▸ Unhide all traces** (`Cmd+U`) in the
  field menu.
- **Make negative** and **Make positive** change the sign of a trace. A
  negative trace cuts a hole in the traces of the same name. PyReconstruct
  subtracts the hole from the area and the 3D volume of the object.
- **Cut**, **Copy** and **Paste** (`Cmd+X`, `Cmd+C`, `Cmd+V`) use the trace
  clipboard.
- **Paste attributes** (`Cmd+Shift+V`) gives all selected traces the name, the
  color, the tags and the fill mode of the first copied trace. The previous
  shortcut, `Cmd+B`, also operates.
- **Delete** (`Delete` or `Backspace`) deletes the selected traces.

![The field context menu, opened on a selected star: Trace, Object, Ztrace, View and Series alignment submenus, then Cut, Copy, Copy to sections, Delete from sections, Paste, Paste attributes, Select all traces, Deselect all traces, Invert selection and Delete.](assets/images/user-guide/08-field-context-menu.png)

### Field menu and view toggles

The field menu also has these commands:

- **Select all traces** (`Cmd+A`) and **Deselect all traces** (`Cmd+D`). These
  commands do not include hidden traces unless **Toggle show all** is on.
- The **View** submenu, which has toggles. Most toggles put a colored border on
  the field:
    - **Toggle hide all** (`H`, red border) hides all traces.
    - **Toggle show all** (`A`, green border) shows all traces, also the hidden
      traces.
    - **Toggle section blend** (`Space`, cyan border) blends the current
      section and the section that you saw before it. Use it to compare the two
      sections.
    - **Toggle hide image** (`I`, magenta border) hides the image.
    - **Toggle vesicle map** (`M`) shows and hides the [vesicle
      map](#vesicle-map).
    - **Toggle focus mode** (`X`) starts and stops [focus mode](#focus-mode).

**Toggle hide all** and **Toggle show all** do not change which traces are
hidden.

### Finding a contour

- **Section ▸ Find contour…** (`Shift+F`) finds a contour on the current
  section.
- **Series ▸ Find first object contour…** (`Cmd+F`) goes to the first contour
  of an object in the series.

The two commands move the view to the contour and select its shown traces. If
**Toggle show all** (`A`) is on, they also select a trace in a hidden group.
They do not select a trace that you hid with **Hide**.

### Undo and redo

**Changes in the field**

**Undo** (`Cmd+Z`) and **Redo** (`Cmd+Y`) operate on the section that you see.
They start with the newest change. To undo a change that you made in the field
on a different section, first go to that section.

You can undo a change from the [Flag list](#flag-list) from a different
section. This also applies if you changed only one flag.

**Changes on more than one section**

A change on more than one section is one undo step. An example is a new object
name from a list or from the **Object** submenu. PyReconstruct can show a
message with two alternatives:

- **All sections** undoes the change on all sections.
- **Only this section** undoes the change on this section and keeps it on the
  other sections.

PyReconstruct can also undo such a step and not show a message. It can do this
on one section or in the full series. This can occur when you are on a section
that the change did not include. Thus, look at the result after each undo. If
it is not correct, press `Cmd+Y`.

**Changes that you cannot undo**

You cannot undo deleting sections or reordering sections. PyReconstruct shows a
warning before it starts. You also cannot undo these operations:

- An import of palettes or of brightness/contrast profiles.
- An import of labels from a Zarr. This includes **Series ▸ Import series data
  ▸ From neuroglancer zarr labels…**, **Import labels** in the menu of the
  overlay, and the **Import Contours** button.

**CAUTION: Examine your changes before you import labels. An import that adds
labels also clears the undo history. You cannot undo the changes that you made
before the import.**

If imported labels are in a hidden group, PyReconstruct shows a message with
the names of the groups. Set these groups to on in **View ▸ Groups**. If
**Toggle hide all** is on, also set it to off. If **Toggle show all** is on,
PyReconstruct shows the hidden groups and does not show the message.

### Focus mode

Use focus mode to work on one object.

1. Press `P`.
2. Press `Cmd+D` to clear the selection.
3. Click one trace of the object.
4. Press `X` to start focus mode.
5. To stop focus mode, press `X` again.

In focus mode, PyReconstruct changes to the Pointer tool. It shows the object
in yellow and all other traces in green. It selects the traces of the object on
each section that you go to.

**Hidden traces**

PyReconstruct selects only the shown traces. It does not select a hidden trace
or a trace in a hidden group unless **Toggle show all** (`A`) is on. If you set
**Toggle show all** to off, PyReconstruct deselects the hidden traces.

If no traces of the object are shown, `X` does not start focus mode. For
example, this occurs when **Toggle hide all** (`H`) is on.

**CAUTION: Do not copy traces (`Cmd+C`) while focus mode is on. If you copy, a
`Cmd+click` on a green trace can give the selected traces the wrong name.** The
`Cmd+click` uses the attributes that you copied last.

If you copied while focus mode was on, start focus mode again:

1. Press `X` to stop focus mode.
2. Press `Cmd+D` to clear the selection.
3. Click one trace of the object.
4. Press `X`.

**Clicks in focus mode**

A click without a modifier key does not select or deselect a trace. A
`Cmd+click` changes the object that a trace is part of:

- On a trace of the focused object, the `Cmd+click` removes the trace from the
  object. The trace becomes part of an object with the name `<object>_split`.
- On a trace of a different object, the `Cmd+click` selects the trace. If the
  trace was selected, the click deselects it. Then, PyReconstruct gives all
  selected traces the name, the color, the tags and the fill that focus mode
  copied when you started it. Thus, a trace that was not selected becomes part
  of the focused object. A trace that was selected keeps its name.

You can undo the two changes.

Before version 1.21.0, the click was a `Shift+click`. To change the key, use
**Help ▸ Shortcuts list**. If you clear the key, the click has no effect.

[Proofreading with focus mode](proofreading.md) shows you how to correct split
errors and merge errors in an autosegmented object. It has pictures.

### Duplicates

!!! note "Being tested in PyReconstruct Dev"
    You can test these functions in PyReconstruct Dev: a new name in the
    **Name** cell of a row, **Combine into** with its three alternatives, and
    **Keep the original traces under their old names**. The next release of
    PyReconstruct Stable will include them. PyReconstruct Stable 1.26.0 keeps
    one trace with one of the names in the row and deletes the others.

This function compares the traces on each section and finds the traces that
overlap. The **Overlap threshold** sets how much they must overlap. The traces
can have the same name or different names.

1. Select **Series ▸ Clean up ▸ Duplicates…**.
2. Set the **Overlap threshold**. The default is 0.95.
3. If you want to include locked traces, select **check locked traces**. The
   default is off.
4. Click **OK**. If PyReconstruct finds duplicates, it shows a list with one
   row for each structure.
5. In the **Name** cell of a row, select one of the names or type a new name.
   If the series has an object with this name, the traces in the row become
   part of that object.
6. Set **Combine into** to one of the alternatives below.
7. If you selected **One merged outline** and you want to keep the initial
   traces, select **Keep the original traces under their old names**. For this,
   the name must be new to the row.

    **CAUTION: Combine all can include rows that you did not edit.
    PyReconstruct can delete traces in those rows.**

8. Use one of these methods:
    - For one row, click its **Traced as** cell. Then click **Combine selected**.
    - For all rows that have a name, click **Combine all**.
9. Check the number of rows and the changes in the message. Confirm only if they
   are correct.

**Combine into** has these alternatives:

- **One trace, the most detailed** keeps one trace with the name, adds the tags
  of the other traces to it, and deletes the others. PyReconstruct keeps the
  trace that has the most points. It looks only at the traces that have the
  name. For a new name, it looks at the full row.
- **All traces, renamed** gives the name to all traces in the row and does not
  delete a trace. The traces continue to overlap. Thus, the next scan shows
  them again, with the one name.
- **One merged outline** makes one outline from the traces of the row and
  deletes the traces. The outline has the name and the tags of all traces. It
  gets the color of the most detailed trace that has the name. For a new name,
  PyReconstruct looks at the full row.

**Rules for "One merged outline"**

PyReconstruct does not change a row that has one of these problems, and it
tells you the row and the cause:

- The row has an open trace.
- The row has positive and negative traces.
- The traces do not merge into one outline that agrees with the area of all the
  traces together.

If **Keep the original traces under their old names** is selected,
PyReconstruct adds the outline and does not delete the traces. The next scan
shows the initial traces again.

**Undo and locked objects**

Each combine operation is one undo step. If undo shows a message, select **All
sections** to undo all of the operation.

PyReconstruct does not combine a row if this changes a locked object. It tells
you which rows it did not combine. This applies when the operation deletes a
trace of a locked object, changes the name of the trace, or adds a trace to the
object.

![The Duplicates list with three rows: star traced twice on section 0, tri01 and triangle on section 1 with its Name cell empty, and square traced twice on section 2; below it, Combine into set to One trace, the most detailed.](assets/images/user-guide/08-duplicates.png)

### Importing traces from another series

Use this procedure to copy objects or traces from one series into a different
series.

**CAUTION: Make a copy of the `.jser` file before you import. Undo cannot
remove all the data that an import adds.**

1. Open the series that will receive the traces.
2. Save the series.
3. Make a copy of its `.jser` file.
4. Select **Series ▸ Import series data ▸ From another series…**.
5. Select the other `.jser` file. If the average calibrations of the two series
   are different, PyReconstruct shows a message. Select **Yes** to continue or
   **No** to stop.
6. On the **Traces** tab, select **Import traces**.
7. Set the options for the traces that you want. The options are below this
   procedure.
8. Click **OK**.

**Options that select the traces**

- **From section** and **to** set a range of sections. The import includes the
  two section numbers that you enter. These two sections must be in the open
  series. PyReconstruct ignores sections that the other series does not have.
- **Object regex filters** import only the objects that you name. Select a name
  from the list or type one. Each entry must match the full object name. For
  example, `d01` imports only `d01`, and `d01.*` imports `d01`, `d01_spine` and
  so on. To add more names, use **+**. If the list is empty, this filter
  includes all objects.
- **Restrict to obj groups** imports only the objects in the groups that you
  select. PyReconstruct uses the groups of the other series. If you set the two
  filters, an object must agree with the two.
- **Import object attributes** also imports the object groups, the hosts, the
  user columns and the 3D settings. It does not import
  [z-trace smoothing](#smoothing-an-object-along-a-z-trace).

**Options for traces that overlap**

These options apply when two traces of the same object overlap on a section,
one from each series. If an option has a `ˀ`, put the pointer on it to see more
information.

- **Overlap threshold** sets how much two traces must overlap to be the same
  trace. For most series, 0.95 is satisfactory.
- **Above the threshold** is for two traces that are the same. **Current series
  only** (the default) and **importing series only** keep one trace and give it
  the tags of the other. **Both series** keeps the two traces. Thus, the object
  then has duplicates.
- **Below the threshold** is for two traces that overlap but are different.
  **Both series** (the default) keeps the two traces. If you select one series,
  PyReconstruct deletes the trace of the other series that overlaps. It puts a
  flag at each trace that it deletes.
- **Flag conflicts** puts a flag at the traces for which the import could not
  make a decision. Examples are the pairs that **Both series** keeps below the
  threshold.
- **Check series histories** uses the histories of the two series. It keeps
  deletions and new names that are in only one series. It can keep the version
  of one series although the overlap options keep the two versions. The
  information for this option tells you how it makes the decision. If the
  histories do not have the same start, PyReconstruct tells you. You can then
  continue with a usual merge of the two series, or stop.

**Other tabs**

The other tabs import z-traces, flags, object groups, alignments, palettes and
brightness/contrast profiles. The import does them at the same time, from the
same series.

**Undo an import**

The import from each tab can be a different undo step. For example, press
`Cmd+Z` two times to undo an import of traces and flags. The first `Cmd+Z`
removes the flags, and the second removes the traces. When undo shows a
message, select **All sections**. If you do not, the other sections keep the
import.

Undo does not remove all imported data. For example, imported tag sets stay.
Undo also does not remove imported palettes or brightness/contrast profiles. To
get the series from before the import, open the copy that you made.

---

## 9. Data lists

Use the **Lists** menu to open the lists below and the series history.

- A list opens at the left of the field. Subsequent lists become tabs adjacent
  to it. You can open the same list two times.
- To hide the docked lists or show them again, select **View ▸ Show/Hide
  lists** (`Cmd+Option+S`). Docked lists are the lists that are attached to the
  main window. Floating lists stay open.
- On the same computer, a series opens with the lists and the filters that it
  had when you closed it. If you send the series to a different person, that
  person starts with their lists.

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

Each list has a menu bar.

- **List ▸ Set columns…** sets the columns and their sequence. In the Object
  list, this command is **Columns ▸ Set columns…**. PyReconstruct keeps your
  columns for this series and for your user account on this computer. It is not
  necessary to save. PyReconstruct also keeps the hover columns. These are the
  columns that show when you put the pointer on a trace (**Series ▸ Options… ▸
  View**).
- **List ▸ Export…** writes the shown rows and columns to a CSV file.
- **List ▸ Refresh** loads the list again. The Object list also updates while
  you trace.
- Most lists have a **Filter** menu. A name filter is a regular expression that
  must match the full name. `#` is one digit. For example, `d##` shows `d01`
  but not `d01sp01`, and `d##.*` shows the two. Some lists also have filters
  for groups or tags.
- `Cmd+C` copies the selected cells.
- To open the context menu, right-click a selection.
- **Invert selection**, in all context menus, selects the shown rows that are
  not selected and deselects the others. It does not change rows that a filter
  hides.

**CAUTION: Do not press `Delete` or `Backspace` to remove only a row from a
list. These keys delete the selected objects, traces, sections, z-traces or
flags from the series.**

In the Object list, these keys delete all traces of the object, and
PyReconstruct does not show a message first. To undo this, press `Cmd+Z`. For
sections, PyReconstruct tells you to confirm, and you cannot undo the deletion.

**Default columns of a series**

A series file also contains default columns for each list and for the hover
columns. A person who did not set columns starts with these defaults.

- To share your columns, select **Series ▸ List and hover columns ▸ Set as
  series default…**. Then save the series.
- To remove your columns for the series from this computer, select **Series ▸
  List and hover columns ▸ Use series default…**. PyReconstruct then shows the
  defaults of the series.

Each command applies to all five lists and the hover columns. PyReconstruct
uses the series code to identify your columns. Thus, a newer copy of the same
series also opens with them. An older version of PyReconstruct shows the
defaults of the series.

![The Object list docked to the left of the field, with its List, Selection, Filter, Find, Groups and Columns menus, and one row per object.](assets/images/user-guide/09-object-list.png)

### Object list

<figure class="clip" markdown>

![Clip: the pointer opens the Lists menu and clicks Object list, the list docks to the left of the field, and its close button puts it away.](assets/images/user-guide/09-open-object-list-poster.png){ data-width="1280" data-height="720" }

[▶ 7 s · loops](assets/videos/user-guide/09-open-object-list.mp4){ .clip-src }

<figcaption markdown>**Lists ▸ Object list** opens the list adjacent to the field. To close the list, click its close button.</figcaption>
</figure>

To go to the first section of an object, double-click its row.

**Columns**

The default columns are:

- **Name**
- **Start** and **End**: the first and the last section
- **Host**
- **Groups**
- **Locked**: prevents new traces, deletions and changes. You can hide and show
  a locked object. The Trace list can show a message that lets you unlock the
  object first.
- **Last user**
- **Comment**
- **3D**: select the box to put the object in the 3D scene.

To show the other columns, use **Columns ▸ Set columns…**:

- **Count**: the number of traces
- **Flat area**: the area of each closed trace, and the length of each open
  trace multiplied by the thickness of its section. PyReconstruct adds these
  values ([how flat area is calculated](flat-area.md)).
- **Volume**: the area of each closed trace multiplied by the thickness of its
  section. PyReconstruct adds these values.
- **Radius**: the average of the traces
- **Superhosts**, **Trace tags**, **Curate** and **Alignment**
- **Configuration**: open, closed or mixed.

To add a column, select **Columns ▸ Create categorical column…**.

**Context menu**

The commands in the context menu apply to the object on all sections:

- **Edit attributes of traces…**
- **Object attributes**: comment, hosts, groups, alignment and lock
- **Operations**: copy, edit the radius or the shape, smooth, divide into
  individual objects, and hide
- **Set curation**
- **3D** ([3D reconstruction](#11-3d-reconstruction))
- **Create ztrace**
- **View history**
- **Delete**.

**Filters**

- The **Filter** menu has filters for regular expressions, groups, tags,
  curation, configuration and hosts.
- **Filter ▸ Selected traces only** shows only the objects that have a selected
  trace in the field. The rows change when the selection changes.
- **Filter ▸ Regex filter…** has a Show field and a Hide field. The list shows
  an object if its name matches a line in Show and no line in Hide. If Show is
  empty and Hide has `d03`, the list shows all objects but not `d03`.

**Find ▸ Go to first contour** and **Go to last contour** go to the first and
the last section of the object.

**Curation**

The curation status of an object is blank, *Needs curation* or *Curated*. To
set it, use **Set curation**. **View ▸ Toggle curation in object lists**
(`Cmd+Shift+C`) shows or hides the curation columns in all Object lists. These
columns are **CR**, **Status**, **User** and **Date**.

Sometimes the curation status does not show, for example after you recover an
unsaved session. To get it back, select **Series ▸ Restore object curation
status from log**. PyReconstruct reads the history in the series. It gives each
object the status from its newest curation entry.

- This command can add a missing status or change *Needs curation* to
  *Curated*. A *Curated* object does not change. The command does not clear a
  status or make it lower.
- It cannot read entries that you moved out with **Series ▸ Log ▸ Offload log
  history…**.
- To undo the command, press `Cmd+Z` one time.

### Trace list

This list shows the traces on the current section. When you change sections,
the list also changes. To find a trace in the field, double-click it.

- The default columns are **Name**, **Tags**, **Hidden**, **Closed**,
  **Length**, **Area** and **Radius**.
- To show the **Index**, **Centroid** and **Feret** diameters, use **List ▸ Set
  columns…**.
- **List ▸ Export all traces in series…** writes all traces in the series to a
  CSV file.
- With the context menu, you can edit, smooth, merge, hide and delete traces.
  You can also make traces open or closed, and negative or positive. You can
  edit the shape and the radius, and create a flag on a trace.

![The Trace list docked to the left of the field, with a row for each trace on the current section.](assets/images/user-guide/09-trace-list.png)

### Section list

!!! note "Being tested in PyReconstruct Dev"
    You can test these columns in PyReconstruct Dev: **Comment**, **Alignment
    changed**, **Autoseg labels** and **Autoseg skipped**. The next release of
    PyReconstruct Stable will include them.

This list shows all sections. To go to a section, double-click its row. The
default columns are **Section**, **Thickness**, **Locked**, **Brightness**,
**Contrast** and **Image Source**. **Section** shows the number and also
identifies calibration-grid sections. When you open a saved series,
PyReconstruct locks its sections ([Locking sections](#locking-sections)).

The default for these four columns is off. To show them, use **List ▸ Set
columns…**:

- **Comment** is a note for the section. To type a comment, double-click the
  cell. PyReconstruct saves the comments with the series. You can also add a
  comment to a locked section.
- **Alignment changed** shows when the transform of the section last changed in
  the current alignment. The time is in the time zone of your computer. The
  title of the list shows the alignment. If the transform is older than this
  column, the cell shows "Unknown".
- **Autoseg labels** shows if the autosegmentation labels include the section.
- **Autoseg skipped** shows why an autosegmentation skipped the section. The
  autosegmentation pipeline must record this information. The cell is blank for
  all other sections, and you cannot edit it.

**Autoseg labels**

A cell in this column shows one of these results:

- "Labeled"
- "No labels"
- "Not in volume": the labels have no slice for the section.
- "Unreadable": PyReconstruct cannot read the Zarr, the group or the label
  data.
- "Checking...": PyReconstruct reads the label data at this time. This can be
  slower on a network drive.
- Blank: you did not import or select labels.

PyReconstruct reads the Zarr and the label group from the last **Series ▸
Import series data ▸ From neuroglancer zarr labels…**. If you imported more
than one group at the same time, it reads the first group.

- To select a different group, use **List ▸ Set autoseg labels…**.
  PyReconstruct examines the metadata of the folder and the group, then saves
  your selection with the series. If the metadata is not correct, PyReconstruct
  tells you the cause and keeps the previous selection.
- To read the labels again, use **List ▸ Refresh**.

If the label data has damage, a cell can show "Unreadable" for a group that
PyReconstruct accepted.

**Autoseg labels on a different computer**

The series contains the path of the Zarr folder on the computer that set it. On
a different computer, this folder is usually missing, and the cells show
"Unreadable".

1. Make sure that the series has a series code.
2. Select **List ▸ Locate autoseg labels on this computer…**. PyReconstruct
   shows the saved folder and the label group.
3. Select your copy of the Zarr. It must contain the same label group.

PyReconstruct keeps this location for the series and for your user account on
this computer. The series file does not change. To read the saved folder again,
select **List ▸ Use saved autoseg labels location**.

A new import or **Set autoseg labels…** can change the saved folder or the label
group. If one of them changes, the location of your copy has no effect. If the
two stay the same, PyReconstruct continues to use your copy.

**Context menu and Modify menu**

With the context menu, you can:

- Lock and unlock sections
- Set the brightness and the contrast, increase or decrease them, or make them
  the same as on the section in view
- Optimize the brightness and the contrast into the uniform profile
- Edit the thickness, the comment and the image source
- Insert a section above or below
- Copy the selected values
- Delete sections.

**Modify ▸ Edit all image sources…** changes the names of all image sources.
**Modify ▸ Reorder sections** gives the sections new numbers in sequence.

**CAUTION: Make sure that the selected sections are correct before you delete
them. You cannot undo this operation.**

**CAUTION: Make sure that you want new numbers for all sections before you use
Reorder sections. This command ignores the selection, and you cannot undo it.**

PyReconstruct shows a warning before each of these operations.

**Files of the sections**

**Insert section**, **Reorder sections** and **Delete sections** write the new
section numbers in the series file. The section files keep their names.

Sometimes the new section list needs a file number that more than one file in
the working folder has. PyReconstruct then shows these files and stops.

**CAUTION: Do not delete these files or change their names. Make a copy of the
working folder before you try to find the problem.**

![The Section list docked to the left of the field, with a row for each section: thickness, locked, brightness and contrast.](assets/images/user-guide/09-section-list.png)

![The Section list with the Comment, Alignment changed and Autoseg labels columns on: comments on sections 1 and 3, a change time on sections 1 to 3 and Unknown on 0 and 4, and Not in volume, Labeled or No labels on each section.](assets/images/user-guide/09-section-list-columns.png)

### Z-trace list

This list shows all z-traces. To go to the first point of a z-trace,
double-click its row. The columns are **Name**, **Start**, **End**,
**Distance** (length), **Groups** and **Alignment**.

With the context menu, you can edit the attributes of a z-trace, smooth it,
change its alignment and delete it. You can also control the z-trace in 3D and
in groups.

**Find ▸ Go to first point** and **Go to last point** go to the point of the
z-trace on its **Start** or **End** section. The direction in which you drew
the z-trace has no effect. The point becomes the center of the field. If
z-traces are shown, PyReconstruct selects the point. Focus mode hides z-traces.
Thus, in focus mode, PyReconstruct selects the focused object as an
alternative.

![The Z-trace list docked to the left of the field, with the name, start, end and distance of each z-trace.](assets/images/user-guide/09-ztrace-list.png)

### Flag list

This list shows the flags in the series. The default is to hide resolved flags.
To go to a flag, double-click its row.

- The columns are **Section**, **Color**, **Flag** (name) and **Last Comment**.
  To show **Resolved**, use **List ▸ Set columns…**.
- With the context menu, you can open a flag to see it, edit it and add
  comments. You can also set flags to resolved or unresolved, filter by color,
  and copy or delete flags. One command deletes all flags that have the same
  name.
- The **Filter** menu has **Display resolved flags** and filters for names,
  colors and comments. The name filter is a regular expression.

![The Flag list docked to the left of the field, with one flag: section 0, red, flag_1.](assets/images/user-guide/09-flag-list.png)

### Series history

**Lists ▸ Series history** opens the **History** window. You cannot edit this
window. It shows the date, the time, the user, the object, the sections and the
event. The newest entry is first. **View history** in the Object list shows the
same window for only the selected objects.

To make a long history shorter, select **Series ▸ Log ▸ Offload log history…**.
This moves older entries to an external CSV file. If an error occurs, the
series keeps its initial history. Correct the error and try again.

If you installed from source,
`PyReconstruct --check-history path/to/series.jser` shows the history rows that
PyReconstruct cannot read. If you give it a folder, it also examines the
`.jser` files in the subfolders. It does not include hidden files and folders.
This command does not change the files.

---

## 10. Alignment

The active [alignment](#key-terms) gives the position of the image and the
traces on each section. Measurements also use the active alignment, unless the
object has a different alignment. When you change to a different alignment, the
image files and the saved trace coordinates do not change.

All series have a special alignment with the name **`no-alignment`**. This is
the identity transform. You cannot edit it, delete it or change its name. You
also cannot edit transforms while it is active. Change to a different alignment
first.

### Locking sections

When you open a saved series, PyReconstruct locks all sections. When you
recover an unsaved session, PyReconstruct keeps the locks of that session.
Unlock a section before you change its transform.

**Unlock the current section**

Select **Alignments ▸ Unlock current section** (`Cmd+Shift+U`).

**Unlock sections in the Section list**

1. Open the [Section list](#section-list).
2. Select the rows of the sections. To select all rows, press `Cmd+A`.
3. Right-click the rows.
4. Select **Unlock sections**.

To unlock one section, you can also clear its **Locked** box. To lock the
sections again, select **Lock sections**.

**Changes that a lock prevents**

A lock prevents changes to the transform of the section with these functions:

- Typed numbers
- Keyboard nudges (small movements)
- **Estimate affine transform**
- **Align by correlation**
- Propagation.

If you use a keyboard nudge or **Estimate affine transform** on a locked
section, the section does not change. PyReconstruct 1.26.0 does not show a
message when this occurs. Newer versions tell you the cause.

A lock also prevents these operations in the Section list:

- A change to the thickness
- A change to the image source
- The deletion of the section.

Unlock all sections before you use **Edit all image sources…** or **Reorder
sections**.

**Changes that a lock does not prevent**

**CAUTION: A lock does not prevent changes from Alignments ▸ Import alignments.
This function writes its alignment on all sections.**

You can also change the brightness, the contrast and the comments of a locked
section.

### Switching and managing alignments

**Change to a different alignment**

Click **Alignment:** in the status bar and select an alignment. You can also
right-click the field and use the **Series alignment** submenu.

**Edit the list of alignments**

**Alignments ▸ Edit alignments…** (`Cmd+Shift+A`) opens the alignment dialog.

- To change to an alignment, select it and click **OK**.
- **New…** makes a copy of the current alignment with a name that you enter.
- **Rename…** and **Remove** apply to the alignment that you selected.

The series does not change until you click **OK**.

**Give an object a different alignment**

1. Right-click the object in the Object list.
2. Select **Object attributes ▸ Change object alignment…**.

![The alignment dialog: a list of the alignments, default and no-alignment, with Remove, Rename and New buttons.](assets/images/user-guide/10-edit-alignments.png)

### Checking an alignment from the side

**Alignments ▸ Side view…** opens a panel at the right of the field. It shows
vertical cuts through the stack. Each section is one row of the image. The first
section is at the top. The section numbers are at the left. An arrow, a bold
number and a thin line show the current section.

If the sections are aligned, shapes continue smoothly from row to row. If a
section is not in the correct position, its row moves to the side.

If you select a trace first, the cuts go through the middle of the trace. If
you do not, they go through the middle of the view. **Left–right cut** is a cut
along x, and **Up–down cut** is a cut along y. The two are necessary, because a
cut along x does not show an error along y. To see the position of a cut, put the
pointer on its title.

![The side view of a traced dendrite in two alignments. In the default alignment, on the left, the outline and the tissue step sideways at the same sections. In its own alignment, on the right, the outline runs smoothly but the tissue far from it is broken up.](assets/images/user-guide/10-side-view.png)

**Read the pictures**

- The box above each column sets the alignment of its pictures. The field keeps
  its own alignment.
- The left column starts with the alignment in the field. If the object has a
  different alignment, the right column shows it. If the field already shows the
  alignment of the object, the left column starts with **default**.
- The list shows **(set for this object)** after the name of the alignment of the
  object. To see only one alignment, select **No comparison** on the right.
- An alignment that fits one object can be correct there and incorrect a small
  number of micrometers away. The picture shows how far the alignment is correct.
- The colored lines show where the trace of the object crosses the cut. While
  you draw part of that trace again with the Scissors, its lines are not in the
  picture.
- To see the section number of a row, put the pointer on it. To go to that
  section, click the row or its number.
- If many rows are thin, the panel does not print all the numbers. A printed
  number then covers some rows. If you click it, you go to the section with that
  number.
- Slanted lines (**Hatched**) show that there is no image. The cause can be the edge of the
  image, a missing image file or a section without that alignment. To see the
  cause, put the pointer on the slanted lines.
- Dots show a row that PyReconstruct did not read.

**Change the view**

Click **View options** to show these controls:

- **Sections** and **Width** set how much you see. The initial values are a
  maximum of 50 sections on each side of the current section, and a width of 10
  µm.
- **Row height** starts at **Fit panel**. The rows then fill the height of the
  panel, and it is easy to click one section. If there are many sections, the
  panel scrolls. The number after **Fit panel** is the height multiplier. **To
  scale** uses the section thickness and does not stretch the picture.
- **Show the object's trace** shows or hides the colored lines.
- **Redraw** reads the images and the traces again. Click it if a different
  program changed an image or the traces of a section. For the section in the
  field and the section shown before it, **Redraw** uses the traces in memory.

**Move the panel**

To make the panel wider, drag its left edge. To make the panel a separate
window, drag its title bar. You can also drag it to the left of the field. To
put a separate window back in its position, double-click its title bar.

**Correct a section while you look at it**

The pictures and the controls in the panel do not change the series. Only
**Unlock section** and **Make alignment** change it. **Unlock section** unlocks
the current section. When you click a row, PyReconstruct goes to that section,
the same as with `Page Up` and `Page Down`. This does not operate while
PyReconstruct records a propagation.

After you change a transform or the brightness, the panel reads the changed rows
again. After you change a trace, it moves the colored lines. It also does this
after **Undo**. After you insert or delete sections, it reads all the rows again.
If a different tab hides the panel, it stops, and continues when you click its
tab. It also stops while PyReconstruct saves or changes all the sections.

The cuts stay at the same position in the field until you select **Side view…**
again. **Redraw** does not move them. If you move a section, only its row moves in
the picture. This is also true for the section where you opened the side view. If
you import or replace a full alignment, the tissue can move away from the cuts.
Select **Side view…** again to put them back on the object.

A line below the pictures tells you what the arrow keys do. It shows only if the
field and one of the columns show the alignment of the object:

- If the section is free, the arrow keys move its image and its traces together.
- If the section is locked, click **Unlock section** first.
- If traces are selected, the arrow keys move only those traces. To move the
  section, click **Deselect traces**. If the section is locked, then click
  **Unlock section**.
- If you go to a different section or change the selection while you hold one of
  these buttons down, the button does nothing. Click it again.
- If a selected trace is in a locked object, the arrow keys move nothing. Unlock
  the object, or click **Deselect traces**.
- If PyReconstruct could not read a section again after a failed import, you
  cannot edit that section. Go to two other sections, then go back to it.

If the object jumps to the side at many sections, click **Align around** and its
name ([Aligning around an object](#aligning-around-an-object)).

To move the cuts, select a trace and select **Side view…** again. This also
sets the alignments and the sections again. Do the same if you delete the
initial section.

Large PNG and JPG files are the slowest to read. If you click **Cancel**, the
panel keeps the rows that it read, and its controls show the values for those
rows. To read the other rows, click **Redraw**.

### Aligning around an object

Use **Alignments ▸ Align around object…** if an object is aligned in most
sections but jumps to the side at some of them. PyReconstruct makes a new
alignment for that object. In it, groups of sections move until the jumps are
gone. The images and the traces move together, so each trace stays on its
structure. The initial alignment does not change.

You plan the new alignment in the side view. The left column shows the
alignment before, and the right column shows a preview. If the side view already
shows the object, you can also click **Align around** and its name there.

When you start a plan, PyReconstruct writes your earlier edits to its working
files. The plan makes no alignment and changes no section. Only **Make
alignment** does that.

**CAUTION: Save the series before you use this command. If another program changes
a section file before PyReconstruct makes a copy of it, you can lose unsaved work.**

1. Go to a section that is in the correct position.
2. Select the trace of the object.
3. Select **Alignments ▸ Align around object…**.
4. Select a jump in **Jumps to remove**. The field shows the first section after
   the jump.
5. Look at the pictures. At a jump, the whole image shifts. At a real bend, only
   the object does.
6. If the object really bends there, clear the jump.
7. Do steps 4 to 6 for each jump in the list.
8. Make sure that **Keep in place** shows the sections that must not move.
9. Examine **Preview**.
10. Click **Make alignment**.

![The side view with a plan for an alignment. On the left, lines with a size cross the pictures where the object jumps. On the right, the preview shows the object without the jumps. Below are the list of jumps with check marks, the sections to keep in place, the name and the Make alignment button.](assets/images/user-guide/10-align-object.png)

PyReconstruct changes to the new alignment and gives it to the object. The side
view then shows the initial alignment on the left and the new one on the right.
To remove the new alignment, use **Undo** (`Cmd+Z`).

If you click **Cancel** at the bottom or close the panel, PyReconstruct does not
make an alignment. While you plan, you can go to other sections, edit traces and
use **Undo**. The preview then changes, and PyReconstruct keeps your selections.

Each selection is for the two sections of its jump. If an edit changes one of
them, look at that jump again. If the edit makes the jump a possible bend,
PyReconstruct clears it. Select it again only if it is not a bend.

**Make alignment** operates only when the preview shows all your selections. To
stop a long read, click **Stop reading**. The plan stays, but the preview is not
complete. To complete it, click **Redraw** in **View options**.

**Read the pictures**

- A line across the pictures on the left shows each jump and its size in
  micrometers. A solid line shows a jump that PyReconstruct will remove. A dashed
  line shows a jump that it will keep. If there is no space for a size, only the
  list gives it.
- If the pictures show more than eight jumps, only the selected jump has a full
  line. The other jumps have a short line at the right edge, also if you cleared
  them.
- A bar at the right of the section numbers shows the sections that stay in
  place. To keep a different group in place, click its numbers.
- If the list shows **not in the picture**, the jump is out of the range in
  **View options**.

**Set what moves**

- **Before** sets the alignment that the new one starts from. The list has only
  the alignments that all the sections have. It starts with the alignment in the
  field. If that alignment is set for a different object, it starts with
  `default`.
- If a section does not have `default`, **Before** can start with the alignment of
  a different object. The new alignment then includes the shifts for that object.
  Look at the name in **Before**.
- Some jumps can be bends, so PyReconstruct does not select them. The list shows
  **may be a bend: no traces between** if the object has no trace on the sections
  before the jump. It shows **may be a bend: the outline changes** if the outline
  of the object is different there, for example at a branch. Select such a jump only if the images
  show that sections are out of position.
- Each group moves as one piece, so the bends of the object in a group do not
  change. PyReconstruct compares each jump with the path of the object in the
  sections near it.
- A section without the object moves with the group before it, or with the first
  group.
- The initial name is the name of the object. If an alignment has that name,
  PyReconstruct adds a number.

**More options**

- **Smallest jump** sets how large a jump must be before PyReconstruct lists it.
  The initial value is 0.2 µm. It is larger if the object is not smooth from
  section to section.
- PyReconstruct opens **More options** if many single sections are out of
  position. A line there shows how far they are off.
- **Also move single sections** is for an object that is out of position in many
  sections. Each section can then move a small distance, also in the group that
  stays in place. The box then says **Keep in place on average**. Jumps that you
  clear keep their size.
- When you move single sections, short bends of the object become smaller. A
  bend that repeats every 20 sections loses approximately one tenth. A bend that
  repeats every 11 sections loses half.

**Know the limits**

- The new alignment is correct near the object. Farther away it can be incorrect.
- Before PyReconstruct makes the alignment, it reads the section files again. It
  compares the transforms, the outlines of the object, the section thickness, and
  the name, pixel size, brightness and contrast of each image. If one of them
  changed after the last preview, it shows a new preview and a message. Examine
  the preview, and then click **Make alignment** again.
- PyReconstruct does not compare the contents of the images. If you replace an
  image under the same name, click **Redraw** and look at the preview again.
- Save the series before you make an alignment. Do not let another program change
  the files of the series while the series is open in PyReconstruct. If it does,
  some of its changes or some of your edits can be lost.
- **Make alignment** saves your edits, but it does not write over a change that it
  finds. If another program writes a file at that same moment, its change can be
  lost.
- The message **Another program changed files of this series** tells you if
  PyReconstruct made the alignment. It also gives the folder that contains the
  files. **CAUTION: Before you do anything else in PyReconstruct, copy this whole
  folder to a different place. If you go to a different section, save or close,
  PyReconstruct can replace or delete files there.**
- After you copy the folder, examine your latest edits. Some of them can be
  missing from the folder or from the window.
- If an error stops PyReconstruct, the new alignment can be incomplete.
- If PyReconstruct kept copies of some section files, the message gives the name of
  their folder. That folder is beside the folder that you copied. Some section
  files can then have the new alignment although the command stopped.
- If the plan or the name changes while you hold **Make alignment** down, the
  button does nothing. Click it again.

To move one section more, press `Cmd+D` and use the arrow keys
([Adjusting a section's transform](#adjusting-a-sections-transform)). If the
section is locked, unlock it first.

### Adjusting a section's transform

**The Preserve Profile message**

PyReconstruct shows **Preserve Profile** before the first transform change to
an alignment that was in the series. This applies to manual and assisted
changes. The message does not show for the copy that you make with **Yes**.

- **Yes** tells you to enter a name and changes to a copy of the alignment. The
  initial alignment does not change.
- **No** changes the current alignment. PyReconstruct first keeps a copy with a
  name such as `default (backup)`.
- **Cancel** does not make a change.

If you change to a different alignment, the message can show again.

**Type the numbers**

Select **Alignments ▸ Edit transformation…** (`Cmd+T`) and type the six
transform numbers `a b c d e f`. If the section is locked or if `no-alignment`
is active, PyReconstruct refuses the change and tells you the cause.

**Use the keyboard**

- The arrow keys move the section by the **Fine step**. `Cmd+arrow` uses the
  **Finest step**, and `Shift+arrow` uses the **Coarse step**. To set these
  steps, use **Series ▸ Options… ▸ User/Series**.
- If traces or z-traces are selected, the arrow keys move them and not the
  section. Thus, press `Cmd+D` first.
- `Cmd+Shift+Left` and `Cmd+Shift+Right` rotate the section around the pointer.
- `F1` and `F2` scale the section in X and Y. `F3` and `F4` shear it. To change
  the direction, hold `Shift`.
- When you rotate, scale or shear, the section changes, also if traces are
  selected.
- If the section is locked or if `no-alignment` is active, these keys do not
  change the section. Versions after 1.26.0 tell you the cause one time, not
  each time you press a key.

![The Edit section transform prompt, with the identity transform 1 0 0 0 1 0.](assets/images/user-guide/10-edit-transformation.png)

### Assisted alignment

Two commands align the current section with the *comparison section*. This is
the section that you saw immediately before the current section. Thus, go to
the section that is in the correct position first. Then go to the section that
you will align.

**Estimate affine transform**

This command uses traces that show the same landmarks on the two sections.

1. Go to the comparison section.
2. Select three or more traces that have the same name, one at a time. Their
   centers must not be on one straight line.
3. Go to the section that you will align.
4. Select the related traces in the same sequence. Their centers must also not
   be on one straight line.
5. Select **Alignments ▸ Estimate affine transform**.

PyReconstruct calculates the affine transform that best moves the centers of
one set of traces to the centers of the other set. If PyReconstruct cannot
calculate a transform from the traces, it tells you and keeps the current
transform. PyReconstruct cannot find all errors in the selection. Thus, examine
the result.

If there is no comparison section, the command has no effect. If the section is
locked or if `no-alignment` is active, the command changes nothing. Versions
after 1.26.0 tell you the cause.

**Align by correlation**

**Alignments ▸ Align by correlation** (`Cmd+\`) moves the current section until
the shown part of its image aligns with the comparison section. It does not
rotate or scale the section.

- The command ignores very dark and very bright pixels, which include black
  image borders. It ignores pixels at the dark cutoff or below it, and pixels
  at the bright cutoff or above it. The defaults are 5 and 250 on a scale of 0
  to 255. To set the cutoffs, use **Series ▸ Options… ▸ User/Series**.
- The brightness and the contrast on the screen have no effect on the result.
- If PyReconstruct cannot find a reliable match, the section does not move. A
  message tells you the cause and gives you alternatives.

On Windows, 1Password can use `Ctrl+\` for its autofill shortcut. PyReconstruct
then does not receive the key. If this occurs, use one of these methods:

- Select the command from the **Alignments** menu.
- Set a different shortcut in **Help ▸ Shortcuts list**
  ([Keyboard shortcuts](#13-keyboard-shortcuts)).
- Change the shortcut in 1Password.

### Align by correlation, then propagate across a range

Sometimes a section and all the sections after it have the same shift. Correct
the first section, then propagate the correction.

1. Unlock the sections that you will change
   ([Locking sections](#locking-sections)). Propagation ignores locked
   sections.
2. Go to the last section that is in the correct position. Then go to the next
   section.
3. Press `Cmd+\` to use **Align by correlation**. If **Preserve Profile**
   shows, select an alternative.
4. Make sure that the alignment is correct. If PyReconstruct did not find a
   reliable match, adjust the view and try again.
5. Stay on this section and select **Alignments ▸ Propagate transform ▸ Start
   propagation recording**. A red dot shows on the field during the recording.
   The recording includes the change that you made on this section, unless you
   undid it.
6. Propagate the change. Use one of these methods:
    - For a short range, keep the recording on and go to each section of the
      range. Each unlocked section gets the change one time.
    - For all unlocked sections after this section, select **Alignments ▸
      Propagate transform ▸ Propagate to end**.
    - For all unlocked sections before this section, select **Alignments ▸
      Propagate transform ▸ Propagate to start**.

    If you use a command and some sections are locked, PyReconstruct tells you.
    You can continue without them.

7. Select **Alignments ▸ Propagate transform ▸ End propagation recording**.

You can also start the recording first. PyReconstruct then adds all transform
changes that you make during the recording. These can be correlations, nudges
or typed transforms.

### Importing transforms

**Alignments ▸ Import alignments** has three commands.

**From another series (.jser)…**

Select a series, then select the alignments to import. You can change the name
of each alignment. The initial name is the name in the other series.

- If the open series has an alignment with the same name, the import replaces
  that alignment on all sections. PyReconstruct first shows these alignments
  and tells you to confirm.
- If the calibrations are different, PyReconstruct tells you first. It adjusts
  the transforms to the pixel size of the open series.
- A section that is missing from the other series gets an identity transform.

**From .txt file…**

The file has one line for each section, `section a b c d e f`. This is the
section number and the six transform numbers.

- The section number must be an integer, and the section must be in the series.
- The translation numbers are in pixels. PyReconstruct multiplies them by the
  magnification of the section.
- PyReconstruct ignores blank lines.

The import stops if a line has an incorrect form, a number that is not finite,
or a transform that has no inverse. The message shows the line, and no section
changes. The import also stops if the file has no transforms.

**From SWiFT project…**

This command imports the transforms from an AlignEM-SWiFT project, at the scale
that you select. The number of transforms must be the same as the number of
sections. PyReconstruct gives them to the sections in sequence. Thus, it is not
necessary that the series starts at section 0.

If you select `Includes cal grid`, the section that has the calibration-grid
mark gets the identity transform. The other sections get the SWiFT stack. If no
section or more than one section has the mark, the first section gets the
identity transform. The message after the import tells you.

**Names of text and SWiFT imports**

The new alignment gets the name of the file, with the date at the end.
PyReconstruct changes to this alignment after the import. Files that have the
same name in different folders get the same alignment name on the same date.

If the name is in the series before the import, PyReconstruct tells you to
confirm that it can replace the transforms. **No** keeps the transforms and the
current alignment.

**Import alignments with other data**

**Series ▸ Import series data ▸ From another series…** also has a tab for
alignments. With this command, you can import traces, flags or palettes at the
same time
([Importing traces from another series](#importing-traces-from-another-series)).

---

## 11. 3D reconstruction

### Generating a 3D object

1. Open the Object list.
2. Select one or more objects.
3. Right-click the selection and select **3D ▸ Add to scene**.

You can also select the box of an object in the **3D** column, or
`Shift+double-click` its row.

The first time, PyReconstruct opens the 3D scene window. After that, it adds
objects to the open scene. It makes the meshes in the background, and the
status bar shows "Generating 3D…". To add z-traces as tubes, use the context
menu of the Z-trace list.

<figure class="clip walkthrough" markdown>

![Clip: the pointer opens Lists ▸ Object list, clicks ast01, Shift-clicks d01sp01 to select all four objects, right-clicks them and chooses 3D ▸ Add to scene; the 3D scene opens with a dendrite, its spine, an axon and an astroglial process.](assets/images/user-guide/11-add-to-scene-poster.png){ data-width="1280" data-height="720" }

[▶ 16 s · loops](assets/videos/user-guide/11-add-to-scene.mp4){ .clip-src }

<figcaption markdown>Open **Lists ▸ Object list**. Click the first object and `Shift+click` the last. Right-click the selection, then select **3D ▸ Add to scene**. The series is an example that we made: d01 is a dendrite, d01sp01 is its spine, ax01 is an axon and ast01 is astroglia.</figcaption>
</figure>

![The 3D scene window with four objects as surfaces, a star, a triangle, a rectangle and a circle, and a gray one-micron scale cube.](assets/images/user-guide/11-3d-scene.png)

### Navigating the 3D scene

**Move the view**

- `Left-drag` rotates, `Middle-drag` pans and `Right-drag` zooms. `Cmd+drag`
  also rotates.
- `X`, `Y` and `Z` set the camera along an axis.
- `Home` ("Focus on all") makes all objects fit the view.
- `F` puts the selection in the center.
- `Double-click` an object to go to that point on its section in the 2D field.
  This operates for objects of the open series. It does not operate for objects
  that you added from a different series.

**Change the selected objects**

To select a mesh, click it. You can then use these keys:

- The arrow keys move the objects in X and Y. `Cmd+Up` and `Cmd+Down` move them
  in Z.
- `Shift+arrow`, `Cmd+Shift+Up` and `Cmd+Shift+Down` rotate the objects.
- `[` and `]` change the opacity in steps.
- `Delete` or `Backspace` removes the objects from the scene. It does not
  remove them from the series.

To see the shortcuts of the scene, press `?` in the scene.

### 3D model types

Each object has a **3D Type**. To set it, right-click the object in the Object
list and select **3D ▸ Edit 3D settings…**.

- **Surface** (the default) is a smooth surface that PyReconstruct makes from
  the traces of the object. It subtracts negative traces. For example, use
  negative traces to make a structure hollow.
- **Spheres** makes one sphere for each trace. The sphere has the radius of the
  trace. Use this type for objects that are points or stamps.
- **Contours** shows each trace as a thin slab. You then see the cross-sections
  as you traced them.

The same dialog sets the **Opacity** of the object, from 0 to 1.

### Smoothing an object along a z-trace

If the alignment of the sections has small errors, the object is not smooth in
3D. You can correct this with a z-trace through the object and a smooth copy of
that z-trace. PyReconstruct subtracts the raw z-trace from the smoothed
z-trace. It then moves each section of the object by the difference.

1. In the Z-trace list, right-click the z-trace and select **Smooth**. Keep
   **Create new ztrace** selected, because the raw z-trace is also necessary.
2. In the Object list, right-click the object and select **3D ▸ Smooth along
   z-trace…**. To move more than one object together, select all of them first.
   An example is a dendrite and its spines.
3. Select the **Raw z-trace** and the **Smoothed z-trace**. PyReconstruct shows
   the largest shift before it makes a change.

This changes only the 3D scene and the exported meshes. It does not change the
traces, the alignment, the lists or **3D ▸ Export quantitative data**. In the
scene, the text for a smoothed object starts with its name and the name of the
smoothed z-trace. A double-click continues to go to the traces.

- The object and the two z-traces must have the same alignment.
- Some sections do not have a point on the two z-traces. PyReconstruct
  calculates the shift of such a section from the nearest section on each side
  that has the two points. After the ends of the z-traces, a section gets the
  shift of the last section that has the two points.
- If you edit one of the z-traces, PyReconstruct makes the object again. If you
  delete one, the object is not smoothed, and PyReconstruct tells you.
- To show the object as you traced it, select **3D ▸ Remove z-trace
  smoothing**.
- The series file keeps this setting. An import from a different series and a
  copy of the object do not include it.

### 3D quality settings

**Scene ▸ 3D settings…** in the scene window and **Series ▸ Options… ▸ View**
in the main window open the same controls:

- The **XY Resolution** slider sets the quantity of detail. More detail is
  slower.
- **3D smoothing** is Humphrey (recommended), Mutable Diffusion Laplacian,
  Taubin or None. **Smoothing iterations** sets the number of iterations.
- **Screenshot resolution (dpi)** applies to the subsequent screenshots.
- **Auto-refresh edited objects** updates the scene
  ([Scene window menus](#scene-window-menus)).

If you change the resolution, the smoothing or the iterations, PyReconstruct
makes the meshes of the open scene again. This includes meshes from other
series. The meshes keep their colors, opacity and positions.

### Scene window menus

The scene window has a menu bar.

**Scale cube**

The scale cube is a reference cube. To show or hide it, press `C` or select
**Scale Cube ▸ Display in scene**. You can select it with a click and move it
the same as an object. To change its **edge length (µm)**, color, opacity and
outline width, select **Edit ▸ Edit attributes…** (`Cmd+E`).

**Update the objects**

- **Scene ▸ Refresh edited objects** (`Cmd+R`) makes the objects again if you
  edited their traces.
- If **Scene ▸ Auto-refresh edited objects** is on (the default), PyReconstruct
  does this when you go back to the scene window.
- **Scene ▸ Reload selected** (`Cmd+Shift+R`) makes only the selected objects
  and z-traces again.

The two shortcuts operate in the scene window.

**Change the scene**

- **Scene ▸ View ▸ Orthographic** is on in all new scenes. An object then has
  the same dimensions at all depths. To see perspective, set it to off. Nearer
  objects then look larger.
- **Scene ▸ Change background** sets the background color.
- **Scene ▸ Organize scene…** (`Cmd+Shift+H`) puts the objects in a line, by
  host group or individually.
- **Scene ▸ Set translate/rotate step…** sets the steps for movement. The
  defaults are 0.1 µm and 10°.

**Save and load a scene**

- **File ▸ Save scene…** saves the objects, the colors and the camera to a JSON
  file. The camera includes the projection and the orthographic zoom.
- **File ▸ Load scene…** opens a saved scene. In the main window, you can use
  **Series ▸ 3D ▸ Load 3D scene…**.
- **File ▸ Add to scene** adds objects to the open scene. The objects can come
  from a saved scene or from a different series.

A scene from an older version can have no projection. It opens in perspective.

### Saving images and exporting meshes

**Save an image**

**Scene ▸ Save scene screenshot…** saves an image as PNG, JPG, TIF or BMP. It
uses the DPI in the settings.

**Export the full scene**

**Scene ▸ Export scene…** exports all the items in the scene as one Wavefront
`.obj` file with a `.mtl` material file. If there is a file with one of these
names, PyReconstruct shows a message one time. If you confirm, it replaces the
two files. **Cancel** does not write a file.

**Export individual objects**

1. Right-click the objects in the Object list.
2. Select **3D ▸ Export meshes**, then select a format: **Wavefront (.obj)**,
   **Object File Format (.off)**, **Stanford PLY (.ply)**, **STL (.stl)** or
   **Collada (.dae)**.

You can export Surface objects and Spheres objects. You cannot export Contours
objects and z-trace tubes.

Collada must have the `pycollada` package. The installers do not include it. If
the package is missing, you cannot select the menu item, and it shows **Collada
(.dae) (not installed)**.

An object that is
[smoothed along a z-trace](#smoothing-an-object-along-a-z-trace) keeps its
shifts in the export. PyReconstruct adds `_smooth-` and the name of the z-trace
to the file name.

**Export the surface area and the volume**

**3D ▸ Export quantitative data**, in the same menu, writes the surface area
and the volume of each object to a CSV file. It ignores Contours objects. It
shows a list of the objects that it could not measure. Smoothing along a
z-trace has no effect on these numbers.

- PyReconstruct measures the **surface area** of a Surface object on its mesh.
  Thus, examine the mesh and the 3D quality settings first.
- The **volume** of a Surface object is the **Volume** in the
  [Object list](#object-list). This is the area of each closed trace multiplied
  by the thickness of its section.
- PyReconstruct uses the radii of the traces to measure a Spheres object.

These rules apply to the volume of a Surface object:

- Open traces do not add volume. If an object has only open traces, its volume
  is 0.
- PyReconstruct subtracts the full area of a negative trace, also if the trace
  is outside the object. Thus, the total can be negative.
- If two positive traces overlap, PyReconstruct counts the shared area two
  times.
- If a trace crosses itself, the volume can be too small. Repair the trace
  first with **Series ▸ Clean up ▸ Repair self-crossing traces…**.

**CAUTION: Do not use volumes from earlier versions together with new volumes
in one analysis. Export the earlier volumes again.** Earlier versions measured
the volume of a Surface object on its mesh. For curved and thin objects, that
volume can be too large.

---

## 12. Saving and backups

### Saving

**File ▸ Save** (`Cmd+S`) writes the series to its `.jser` file. PyReconstruct
does **not** save automatically at an interval. Thus, save frequently.

If you close a series that has changes that you did not save, PyReconstruct
shows a message first. After a crash, PyReconstruct can recover the session
when you open the series again
([Recovering an unsaved session](#recovering-an-unsaved-session)).

**File ▸ Save as…** saves the series to a new `.jser` file. You then continue
to work in the new file. The previous file stays the same as at your last save.
If you only want a copy, make a backup.

!!! note "Being tested in PyReconstruct Dev"
    You can test **Fast local copy for large series** (**Series ▸ Options… ▸
    Files**) in PyReconstruct Dev. The default is off. When it is on, **Save**
    can write to a copy on your computer and not change the `.jser` file.
    PyReconstruct writes the `.jser` file and its auto-backup when you close
    the series or select **File ▸ Export series ▸ To .jser now**. Thus, do one
    of these before you share the `.jser` file.

### Backups

A backup is a standard `.jser` file that contains the series. You set the
folder and the file name. A backup does not contain the images. Thus, you must
also make a copy of the images.

There are two methods to make a backup:

- **Manual:** Select **File ▸ Backup ▸ Backup now…** (`Cmd+Shift+B`). The
  backup includes the changes that you did not save. You can add a comment to
  the file name. This method does not save the `.jser` file of the series. To
  save that file, select **File ▸ Save**.
- **Automatic:** Set auto-backup to on. Then, PyReconstruct writes a backup
  each time **Save** or **Save as…** writes the `.jser` file.

#### Backup settings

Set a backup folder before you make the first backup.

1. Select **File ▸ Backup ▸ Settings…** or **Series ▸ Options… ▸ Backup**.
2. Find **My Defaults (all series)** and select the **Backup Folder**. If
   possible, use a different storage device from the one that contains your
   `.jser` file.
3. To make a backup each time you save, select **Auto-backup (create backup on
   every save)** in the same area. Do this for active projects.
4. Click **OK**.

![The Backup Settings dialog: This Series, My Defaults (all series) with the backup folder and auto-backup, and Backup Naming with the example backup file name.](assets/images/user-guide/12-backup-settings.png)

A series uses these defaults unless it has different settings. If a series had
a backup folder or auto-backup before, it keeps them. To use the defaults for
that series, select **Use my defaults for this series**.

To use different settings for one series:

1. Clear **Use my defaults for this series**.
2. Set the folder and auto-backup below **This Series**.

PyReconstruct keeps the settings on your computer, not in the `.jser` file. If
you use a different computer, set them again.

#### Backup file names

Below **Backup Naming**, select the parts of the file name. The parts are
always in this sequence:

1. **Prefix**
2. **Series**: the series code
3. **Filename**: the series name
4. **Date**
5. **Time**
6. **User**
7. **Suffix**.

The **Delimiter** is the text between the parts. To see the codes for **Date**
and **Time**, use the `?` adjacent to them. **Example Backup File Name** shows
the name that the backup will get.

If there is a file with that name, PyReconstruct adds a number at the end
(`-01`, `-02`, …). All series use the same name settings.

#### If the backup folder is missing

Sometimes PyReconstruct cannot find the folder when it must make a backup. For
example, this can occur when you disconnect a network drive. PyReconstruct then
tells you to set the folder. If you used **Save** or **Save as…**,
PyReconstruct also completes that save.

If you do not set a correct folder, PyReconstruct does not make a backup. It
also sets auto-backup to off for that series. Auto-backup stays off when the
folder is available again.

To set auto-backup to on again:

1. Open the backup settings.
2. Set the folder below **This Series**.
3. Select **Auto-backup (create backup on every save)** below **This Series**.

If auto-backup is on in your defaults, you can select **Use my defaults for
this series** as an alternative.

#### Restoring a backup

**CAUTION: Do not use Save before you complete step 2. If you do, PyReconstruct
replaces the data in the backup.**

1. Select **File ▸ Open series…** and open the backup.
2. Select **File ▸ Save as…** and save the file in the folder where you keep
   the series.

---

## 13. Keyboard shortcuts

These tables show the default shortcuts. They have the same groups and the same
words as **Help ▸ Shortcuts list** (`?`). Each table has one column for macOS
and one column for Windows and Linux.

To change a shortcut:

1. Select **Help ▸ Shortcuts list**.
2. Click the box of the shortcut.
3. Press the new keys.
4. Click **OK**.

You cannot change the shortcuts that have no box. Examples are `Page Up`,
`Page Down`, the arrow keys and `?`.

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
| Show or hide the vesicle map | `M` | `M` |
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

**Find a command**

1. Press `Cmd+K`. The search box at the top of the **Help** menu opens.
2. Type part of the name of the command.
3. Click a result to use the command.

**Online resources**

**Help ▸ Online resources** has links to:

- This [PyReconstruct user guide](https://pyreconstruct.org/USER_GUIDE/)
- The [Harris lab wiki](https://pyreconstruct.org/harrislabwiki/) and its
  [PyReconstruct guide](https://cloud.wikis.utexas.edu/wiki/spaces/khlab/pages/53543200/PyReconstruct+user+guide)
- The [source code](https://github.com/dustenhubbard/PyReconstruct) of
  PyReconstruct
- The [Kristen Harris Lab website](https://synapseweb.clm.utexas.edu/harrislab)
  and the
  [Atlas of Ultrastructural Neurocytology](https://synapseweb.clm.utexas.edu/atlas).

**Report a bug or recommend a feature**

Open an issue on
**[GitHub Issues](https://github.com/dustenhubbard/PyReconstruct/issues)**. You
can also use an issue to recommend a change to these docs. These commands open
the form and fill in your version and your operating system:

- **Help ▸ Diagnostics ▸ Report a bug…**
- **Help ▸ Diagnostics ▸ Request a feature…**

If you use a different method to send a report, include the diagnostic report:

1. Select **Help ▸ Diagnostics ▸ Copy diagnostic report…**.
2. Click **Copy report to clipboard**.
3. Paste the report into your message.

**If an error report shows**

When an error occurs, a window shows an error report. **Report a bug on
GitHub** and **Email developers** fill in the report for you.

**CAUTION: Read the text before you send it. It can contain names and paths.**
PyReconstruct replaces the home folders that it identifies with `~`. Where
possible, it replaces your user name with `USER`.

The two links can remove the middle of a long report. **Copy report to
clipboard** keeps the full text, which includes file paths.

**Send an email**

1. Select **Help ▸ Diagnostics ▸ Email developers ▸ Bug report…** or **Feature
   request…**. Your email program opens a new email. It contains some
   questions, your PyReconstruct version, your operating system and your Python
   version.
2. Answer the questions. You can change all of the text.
3. If it helps, attach a short screen recording. Speak during the recording and
   tell us what you do.
4. Make sure that the recording does not show private information.
5. Send the email.

PyReconstruct does not record, attach or send data automatically.

**If the email program or the web browser does not open**

Write to `issues@pyreconstruct.org`. If the message in PyReconstruct has a
**Copy email text** button, click it and paste the text into your email. From
an error report, this copy has all lines of the report, with the same
replacements for home folders and your user name. From the **Help** menu, it
has the questions and the information about your computer.

If you see no email and no message, write to the same address and paste the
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
