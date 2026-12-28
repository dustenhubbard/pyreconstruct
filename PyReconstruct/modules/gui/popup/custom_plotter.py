from PyReconstruct.modules.constants.settings_domain import user_action
import os
import re
import random
import shutil
import tempfile
import vedo
import json
import numpy as np
from typing import List, Union
from pathlib import Path

from PySide6.QtWidgets import QMainWindow, QColorDialog
from PySide6.QtGui import (
    QKeyEvent, QColor, QGuiApplication, QOpenGLContext, QSurfaceFormat
)
from PySide6.QtCore import Qt, QEvent
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from PyReconstruct.modules.gui.dialog import QuickDialog, FileDialog
from PyReconstruct.modules.gui.dialog.chosen_options import ChosenOptions
from PyReconstruct.modules.backend.threading import ThreadPoolProgBar
from PyReconstruct.modules.datatypes import Series
from PyReconstruct.modules.datatypes.host_tree import HostTree
from PyReconstruct.modules.backend.volume import (
    generateVolumes,
    convert_vedo_to_tm,
    return_mesh_mtl,
    combine_mtl_files,
    combine_obj_files,
    mesh_export_name,
)
from PyReconstruct.modules.gui.utils import (
    populateMenuBar,
    notify,
    notifyConfirm,
    rgb_norm_256,
    is_light
)

from .help3D import Help3DWidget

import vtkmodules.qt
from vtkmodules.vtkRenderingCore import vtkPropCollection
from vtkmodules.vtkRenderingOpenGL2 import vtkGenericOpenGLRenderWindow

# VTK's Qt widget hands its native window id to an X11 render window on
# Linux. Under a native Wayland session that id is a Wayland handle, so the
# first render resizes a window the X server does not know (BadWindow on
# X_ConfigureWindow) and Xlib's default error handler ends the process. There
# the scene draws into Qt's own OpenGL context instead. VTK fixes the widget's
# base class when its module loads, so the choice is made here, before that
# import; the app first imports this module once its QApplication exists.
GL_SCENE = QGuiApplication.platformName().startswith("wayland")
GL_LEQUAL, GL_NEAREST, GL_COLOR_BUFFER_BIT = 0x0203, 0x2600, 0x4000
GL_SCISSOR_TEST, GL_DRAW_FRAMEBUFFER = 0x0C11, 0x8CA9
if GL_SCENE:
    vtkmodules.qt.QVTKRWIBase = "QOpenGLWidget"

from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor


def inSeries(series : Series, obj_names : list, ztrace_names : list) -> list:
    """Split requested names by whether a series has them.

        Params:
            series (Series): the series
            obj_names (list): object names
            ztrace_names (list): z-trace names
        Returns:
            (list): (kind, names it has, names it lacks) for objects, then z-traces
    """
    return [
        (kind, [n for n in names if n in check_in], [n for n in names if n not in check_in])
        for kind, names, check_in in (
            ("object", obj_names, series.data["objects"]),
            ("ztrace", ztrace_names, series.ztraces),
        )
    ]


def sceneEntries(entries : list) -> tuple:
    """A scene list of objects or z-traces, given as names alone or as
    dictionaries with a name, as dictionaries and as names.

        Params:
            entries (list): names, or dictionaries with a name
        Returns:
            (list, list): the dictionaries, and their names
    """
    if entries and type(entries[0]) is str:
        entries = [{"name": s} for s in entries]
    return entries, [e["name"] for e in entries]


def askMissing(series : Series, objs : list, ztraces : list) -> Union[tuple, None]:
    """Leave out what a series lacks of what is asked for, asking first
    whether to go on without it.

        Params:
            series (Series): the series
            objs (list): objects, as VPlotter.addToScene takes them
            ztraces (list): z-traces, as VPlotter.addToScene takes them
        Returns:
            (tuple): the objects and the z-traces to add, both empty if the
                series has none of a kind asked for; None if the answer is no
    """
    objs, obj_names = sceneEntries(objs)
    ztraces, ztrace_names = sceneEntries(ztraces)
    for s, names, removed in inSeries(series, obj_names, ztrace_names):
        if not removed:
            continue
        if not names:
            notify(f"None of the requested {s}s exist in this series.")
            return [], []
        if not notifyConfirm(
            f"The {s}(s) {', '.join(removed)} do not exist in this series.\n" +
            f"Would you like to continue with the other {s}s?",
            yn=True
        ):
            return None
    return (
        [d for d in objs if d["name"] in series.data["objects"]],
        [d for d in ztraces if d["name"] in series.ztraces],
    )


def seriesIsThere(jser_fp : str) -> bool:
    """Whether Series.openJser finds a series at a path: its file, or the
    working folder beside it that an earlier session left.

        Params:
            jser_fp (str): the path of the series' .jser
        Returns:
            (bool): True if either is there
    """
    folder, name = os.path.split(jser_fp)
    stem = name[:name.rfind(".")]
    return (
        os.path.isfile(jser_fp)
        or os.path.isfile(os.path.join(folder, f".{stem}", f"{stem}.ser"))
    )


def askMissingSeries(groups : dict, open_fp : str) -> Union[dict, None]:
    """Leave out the series of a scene file that aren't there, asking first
    whether to go on without them.

        Params:
            groups (dict): what the file asks of each series, by its path
            open_fp (str): the path of the open series
        Returns:
            (dict): the groups to load; None if the answer is no, or if none
                of the series asked for is there
    """
    asked = [fp for fp, group in groups.items() if group["objects"] or group["ztraces"]]
    missing = [fp for fp in asked if fp != open_fp and not seriesIsThere(fp)]
    if not missing:
        return groups
    message = "This scene uses series that PyReconstruct can't find:\n" + "\n".join(
        fp or "(a series that was never saved)" for fp in missing
    )
    if missing == asked:
        notify(message)
        return None
    if not notifyConfirm(
        f"{message}\nWould you like to continue with the rest of the scene?", yn=True
    ):
        return None
    return {fp: group for fp, group in groups.items() if fp not in missing}


def buildsFromSeries(series : Series, obj_names : list, ztrace_names : list) -> bool:
    """Whether VPlotter.addToScene reads the open series' sections for these names.

    A z-trace is built from its own points and reads none. The add stops
    before the mesh worker when a kind is asked for and the series has none
    of it.

        Params:
            series (Series): the open series
            obj_names (list): object names
            ztrace_names (list): z-trace names
        Returns:
            (bool): True if adding them reads the series' sections
    """
    found = inSeries(series, obj_names, ztrace_names)
    return (
        bool(found[0][1])
        and not any(missing and not names for _, names, missing in found)
    )


def areNumbers(value, *shape) -> bool:
    """Whether a value read from JSON is a number, or lists of numbers of a shape.
    True and False count: VTK takes them as 1 and 0.

        Params:
            value: the value
            shape (int): the length of each level of lists; none for one number
        Returns:
            (bool): True if it is
    """
    try:
        found = np.array(value)
    except ValueError:  # lists of uneven lengths
        return False
    return found.shape == shape and found.dtype.kind in "biuf"


def isScene(d) -> bool:
    """Whether what a file holds has every part CustomPlotter.loadScene uses.

        Params:
            d: the file's content, as json.load returns it
        Returns:
            (bool): True if it can be loaded
    """
    def usable(entry, *needed):
        color, alpha, tform = (entry.get(k) for k in ("color", "alpha", "tform"))
        return (
            isinstance(entry["name"], str)
            and all(k in entry for k in needed)
            # a word or a number names a color too
            and areNumbers(vedo.get_color(color), 3)
            and (alpha is None or areNumbers(alpha))
            and (not tform or areNumbers(tform, 4, 4))
        )

    try:
        camera = d["camera"]
        parallel = camera.get("parallel_projection", False)
        cubes = d["scene_objects"]["scale_cubes"]
        # null is a list too in a group that asks for nothing
        lists = [
            entries
            for group in d["scene_objects"]["series_fps"].values()
            for entries in (group["objects"], group["ztraces"])
            if entries is not None or group["objects"] or group["ztraces"]
        ]
        return (
            all(areNumbers(camera[k], 3) for k in ("position", "focal_point", "view_up"))
            and areNumbers(camera["distance"])
            # missing from the files of older versions
            and areNumbers(camera.get("parallel_scale", 1))
            and isinstance(parallel, int) and parallel in (0, 1)
            and all(isinstance(entries, list) for entries in (cubes, *lists))
            and all(usable(cube, "color", "alpha", "tform") for cube in cubes)
            # names alone, or dictionaries (sceneEntries)
            and all(
                all(isinstance(entry, str) for entry in entries)
                or all(usable(entry) for entry in entries)
                for entries in lists
            )
        )
    except (AttributeError, LookupError, TypeError, ValueError, OverflowError, RecursionError):
        # a part missing, misshapen, too large or nested too deep
        return False


def readScene(load_fp : str) -> Union[dict, None]:
    """Read a scene file, and say so if it can't be read as a 3D scene.

        Params:
            load_fp (str): the filepath to the saved scene
        Returns:
            (dict): the scene, as CustomPlotter.saveScene writes it; None if
                the file can't be used
    """
    try:
        with open(load_fp, "r") as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError):  # not there, not text or not JSON
        d = None
    if isScene(d):
        return d
    notify(f"PyReconstruct can't read {os.path.basename(load_fp)} as a 3D scene.")
    return None


# the 3D windows closed so far (CustomPlotter.closeEvent says why)
closed_windows = []


class VPlotter(vedo.Plotter):

    def __init__(self, qt_parent, *args, **kwargs):
        self.qt_parent = qt_parent
        self.mainwindow = qt_parent.mainwindow
        super().__init__(*args, **kwargs)

        self.objs = SceneObjectList()
        self.build_failed = False  # a mesh asked for is not in the scene, and it was reported

        self.text_color = "black"
        
        ## Text displaying selected objs
        self.selected_text = vedo.Text2D(pos="top-left", font="Courier", c=self.text_color)
        self.add(self.selected_text)
        self.selected = []

        ## Text dispalying underlying obj and mouse position
        self.pos_text = vedo.Text2D(pos="bottom-left", font="Courier", c=self.text_color)
        self.add(self.pos_text)
        self.add_callback("MouseMove", self.mouseMoveEvent)

        self.add_callback("LeftButtonClick", self.leftButtonClickEvent)
        self.click_time = None

        self.help_widget = None
        self.flash_on = False

        self.saveState = self.qt_parent.saveState  # connect save state function
        
    @property
    def series(self):
        """The series open in the main window right now.

        Read live rather than stored at construction: the 3D window outlives
        `File > Open series`, and a copy taken then kept pointing at the
        first series after a switch. Every add, remove and stale mark that
        was given names only went to that series' objects (fork #786).
        """
        return self.mainwindow.series

    def getSectionFromZ(self, z, series_fp=None):
        """Get the section number from a z coordinate.

            Params:
                z (float): the z coordinate in the scene
                series_fp (str): the path of the series the mesh came from;
                    None reads the open series
        """
        recorded = None if series_fp is None else self.objs.section_maps.get(series_fp)
        if recorded is None or series_fp == self.series.jser_fp:
            zvals = self.series.getZValues()
        else:
            zvals = recorded
        return min(zvals, key=lambda snum: abs(zvals[snum] - z))
    
    def draw(self, msh : vedo.Mesh):
        """Add a mesh to the window. An error leaves nothing of it there.

            Params:
                msh (vedo.Mesh): the mesh
        """
        try:
            self.add(msh)
        except BaseException:
            self.remove(msh)
            raise

    def makeScaleCubes(self, cube_dicts : list) -> list:
        """Make scale cubes and draw them in the window, not in the scene's
        list yet. An error leaves none of them there.

            Params:
                cube_dicts (list): each cube's attributes; None for a new one
            Returns:
                (list): the scene objects, for listScaleCube or swapScaleCubes
        """
        made = []
        try:
            for attrs_dict in cube_dicts:
                color = (150, 150, 150)
                sc_mesh = vedo.Cube(side=1, c=color)
                sc_mesh.lw(5)
                name = attrs_dict["name"] if attrs_dict else "Scale Cube"
                cube = SceneObject(sc_mesh, self.series, name, "scale_cube", color, 1)
                if attrs_dict:
                    cube.setColor(attrs_dict["color"])
                    cube.setAlpha(attrs_dict["alpha"])
                    cube.applyTform(attrs_dict["tform"])
                else:
                    pos = self.camera.GetFocalPoint()  # get the approx center of the scene
                    cube.translate(*pos)
                self.draw(sc_mesh)
                made.append(cube)
        except BaseException:
            self.remove([cube.msh for cube in made])
            raise
        return made

    def listScaleCube(self, cube) -> "SceneObject":
        """Put a cube from makeScaleCubes in the scene's list."""
        return self.objs.add(cube.msh, self.series, cube.name, cube.type, cube.color, cube.alpha)

    def swapScaleCubes(self, cubes : list) -> set:
        """Put cubes from makeScaleCubes in the scene in place of its own.
        The window is drawn again only once all of them are swapped.

            Params:
                cubes (list): the scene objects; empty for no cube
            Returns:
                (set): the IDs of the new cubes
        """
        old = self.objs.getType("scale_cube")
        new_ids = {self.listScaleCube(cube).id for cube in cubes}
        self.remove([cube.msh for cube in old])
        for cube in old:
            self.objs.remove(cube)
        if old or cubes: self.checkScaleCube()
        if any(cube in self.selected for cube in old):
            self.selected = [o for o in self.selected if o not in old]
            self.updateSelected()  # renders
        return new_ids

    def createScaleCube(self, attrs_dict=None, save_state=False):
        """Create the scale cube in the 3D scene.

            Params:
                attrs_dict (dict): the cube's attributes; None for a new one
                save_state (bool): True if undo state should be saved
        """
        # drawn before it is listed or takes a step: an error leaves neither
        cube, = self.makeScaleCubes([attrs_dict])
        if save_state: self.saveState()
        return self.listScaleCube(cube)

    def close(self):
        """Close the plotter and let go of its scene, and of one that
        loadScene set aside."""
        # they go while there is a renderer to let go of them: the closed
        # window would keep the meshes
        self.remove([o for o in self.objects if isinstance(o, vedo.Mesh)])
        self.objs, self.selected = SceneObjectList(), []
        return super().close()

    def remove(self, *objs, at=None):
        """Remove objects from the window as vedo does, and forget each mesh
        that the mouse was last over or last clicked. Pass the mesh itself:
        for a name or an actor, only vedo's part is done."""
        super().remove(*objs, at=at)
        meshes = [o for o in vedo.utils.flatten(objs) if isinstance(o, vedo.Mesh)]
        if self.clicked_object in meshes:
            self.clicked_object = self.clicked_actor = None
        if getattr(self.last_event, "object", None) in meshes:
            self.last_event = None
        picked = self.renderer.GetPickResultProps() if self.renderer else None
        if picked and any(picked.IsItemPresent(msh.actor) for msh in meshes):
            # the renderer keeps what it picked last: a pick from nothing
            self.renderer.PickPropFrom(0, 0, vtkPropCollection())
        return self

    def mouseMoveEvent(self, event):
        """Called when mouse is moved -- display coordinates."""
        msh = event.actor
        if not msh:
            self.pos_text.text("")
            self.render()
            return                       # mouse hits nothing, return.
        
        obj = self.objs[msh]
        name = obj.name
        if obj.series_fp != self.series.jser_fp:
            name += f" ({os.path.basename(obj.series_fp)[:-5]})"

        pt = event.picked3d                # 3d coords of point under mouse
        x, y, s = self.getFieldCoords(msh, pt)
        if obj.type != "scale_cube" and obj.smoothing:
            # between sections a shifted mesh has no exact field position
            txt = f"{name}\n{obj.smoothing}\nsection {s}"
        else:
            txt = f"{name}\nsection {s}\nx={x:.3f} y={y:.3f}"
        if obj.type == "scale_cube":
            ## Nothing else in the scene states the cube's size, so the
            ## hover does. Plain "um": the overlay font has no micro sign.
            txt += f"\nedge {obj.getSideLength():.3f} um"
        self.pos_text.text(txt)                    # update text message

        self.render()

    def updateSelected(self):
        """Update the selected names text."""

        ## Update text showing selected objs
        if not self.selected:
            
            self.selected_text.text("")
            
        else:
            
            names = []
            
            for o in self.selected:
                name = o.name
                if o.series_fp != self.series.jser_fp:
                    name += f" ({os.path.basename(o.series_fp)[:-5]})"
                names.append(name)

            name_str = "\n".join(names[:5])

            if len(self.selected) > 5:
                name_str += "\n..."

            self.selected_text.text(f"Selected:\n{name_str}")
            self.selected_text.c(self.text_color)
            self.pos_text.c(self.text_color)

        ## Update object highlighting
        for scene_obj in self.objs.values():
            
            if scene_obj in self.selected:
                
                if scene_obj.type == "scale_cube":
                    
                    scene_obj.msh.color((64, 64, 64))
                    
                else:
                    
                    scene_obj.msh.lw(1)
                    
                    if self.text_color == "black":  
                        scene_obj.msh.lc("lightgray")
                        
                    else:
                        scene_obj.msh.lc("darkgray")
                    
            else:
                
                if scene_obj.type == "scale_cube":
                    scene_obj.msh.color(scene_obj.color)
                    
                else:
                    scene_obj.msh.lw(0)
        
        self.render()
    
    def leftButtonClickEvent(self, event):
        """Called when left mouse button is clicked."""
        # record the time of click
        prev_click_time = self.click_time
        self.click_time = event.time
        # check for double clicks
        if prev_click_time is not None and self.click_time - prev_click_time < 0.25:
            msh = event.actor
            # check that mesh is in the current series
            if not msh or self.objs[msh].series_fp != self.series.jser_fp:
                return
            pt = event.picked3d                # 3d coords of point under mouse
            x, y, s = self.getFieldCoords(msh, pt)
            
            self.mainwindow.field.moveTo(s, x, y)
            self.mainwindow.activateWindow()
        
        msh = event.actor
        if not msh:
            return
        
        scene_obj = self.objs[msh]
        if scene_obj in self.selected:
            self.selected.remove(scene_obj)
        else:
            self.selected.append(scene_obj)

        self.updateSelected()

    def customShortcut(self, event : QKeyEvent):
        """Called by the qt_parent CustomPlotter when a key is pressed.
        
            Params:
                event (QKeyEvent): the key press event
        """
        kc = event.keyCombination()
        shift = (Qt.ShiftModifier in kc.keyboardModifiers())
        ctrl = (Qt.ControlModifier in kc.keyboardModifiers())
        k = event.key()

        dirs = (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down)
        axes = (Qt.Key_X, Qt.Key_Y, Qt.Key_Z)

        if k == Qt.Key_C:
            self.toggleScaleCube(not bool(self.objs.getType("scale_cube")))

        # direction key pressed
        elif k in dirs:
            if shift:
                fn = self.rotateSelected
                step = self.series.getOption("rotate_step_3D")
            else:
                fn = self.translateSelected
                step = self.series.getOption("translate_step_3D")
            
            xyz = (0, 0, 0)

            if k == dirs[0] and not ctrl:  # left
                xyz = (-step, 0, 0)
            elif k == dirs[1] and not ctrl:  # right
                xyz = (step, 0, 0)
            elif k == dirs[2]:  # up
                if ctrl:
                    xyz = (0, 0, step)
                else:
                    xyz = (0, step, 0)
            elif k == dirs[3]:  # down
                if ctrl:
                    xyz = (0, 0, -step)
                else:
                    xyz = (0, -step, 0)
            
            fn(*xyz)
        
        # remove selected object from scene
        elif k in (Qt.Key_Backspace, Qt.Key_Delete):
            self.removeSelected()

        self.render()
    
    def toggleScaleCube(self, show : bool = None, attrs=None, save_state=True):
        """Toggle the scale cube display in the scene.
        
            Params:
                show (bool): True if scale cube should be displayed
                attrs (dict): the cube's attributes; None for a new one
                save_state (bool): True if undo state should be saved
        """
        if show is None:
            show = not bool(self.objs.getType("scale_cube"))
        try:
            if show:
                self.createScaleCube(attrs, save_state)
            else:
                if save_state: self.saveState()
                for sc_obj in self.objs.getType("scale_cube"):
                    self.removeSceneObj(sc_obj)
        finally:
            self.checkScaleCube()

    def checkScaleCube(self):
        """Check Display in scene in the menu if the scene has a scale cube."""
        self.qt_parent.togglesc_act.setChecked(bool(self.objs.getType("scale_cube")))
    
    def modifySelected(self):
        """Modify the size and color of the scale cube."""
        if not self.selected:
            return
        
        only_scale_cubes = all(
            (obj.type == "scale_cube") for obj in self.selected
        )
        
        # if only scale cubes being modified
        if only_scale_cubes:
            # get defaults
            if len(self.selected) == 1:
                sc_obj = self.selected[0]
                side_len = sc_obj.getSideLength()
                color = sc_obj.color
                alpha = sc_obj.alpha
                lw = sc_obj.msh.lw()
            else:
                side_len, color, alpha, lw = None, None, None, None
            
            structure = [
                ["Edge length (μm):", ("float", round(side_len, 4) if side_len is not None else None)],
                ["Color:", ("color", color)],
                ["Opacity (0-1):", ("float", alpha)],
                ["Outline width:", ("float", lw)]
            ]
            response, confirmed = QuickDialog.get(None, structure, "Scale Cube")
            if not confirmed:
                return
            self.saveState()
            
            side_len, color, alpha, lw = tuple(response)
            for sc_obj in self.selected:
                sc_obj : SceneObject
                if side_len:
                    sc_obj.msh.scale(side_len / sc_obj.getSideLength())
                if color:
                    sc_obj.setColor(color)
                ## A blank opacity field is "no value chosen" and comes back as
                ## None; 0.0 is a real choice (fully transparent) and must be
                ## applied, the same way edit3D guards its 3D_opacity write.
                if alpha is not None:
                    sc_obj.setAlpha(alpha, self.series)
                if lw:
                    sc_obj.msh.lw(lw)

        # mixed objects being modified
        else:
            
            # get defaults
            if len(self.selected) == 1:
                
                obj = self.selected[0]
                color = obj.color
                alpha = obj.alpha

            else:  # multiple objs selected
                
                color, alpha = None, None
            
            structure = [
                ["Color:", ("color", color)],
                ["Opacity (0-1):", ("float", alpha)],
            ]
            ## A scale cube selected alongside traces used to lose its edge
            ## length field entirely, and the dialog gave no hint that it
            ## had (the lab, September 2026). The field is present whenever
            ## a cube is in the selection and applies to the cubes only. Its
            ## default is the shared length when every cube agrees, else
            ## blank, like the color and opacity fields above.
            cubes = [obj for obj in self.selected if obj.type == "scale_cube"]
            if cubes:
                lengths = {round(c.getSideLength(), 6) for c in cubes}
                side_len = lengths.pop() if len(lengths) == 1 else None
                structure.insert(0, [
                    "Edge length (μm):",
                    ("float", round(side_len, 4) if side_len is not None else None),
                ])
            response, confirmed = QuickDialog.get(None, structure, "Selected objects")
            if not confirmed:
                return
            self.saveState()
            
            response = list(response)
            if cubes:
                side_len = response.pop(0)
                if side_len:
                    for sc_obj in cubes:
                        sc_obj.msh.scale(side_len / sc_obj.getSideLength())
            color = response[0]
            alpha = response[1]
            for obj in self.selected:
                if color: obj.setColor(color)
                if alpha is not None: obj.setAlpha(alpha, self.series)
        
        self.updateSelected()
        self.render()

    def changeBackground(self):
        """Modify the background color of a scene."""

        background_color = rgb_norm_256(self.renderer.GetBackground())
        structure = [["Color:", ("color", background_color)]]

        response, confirmed = QuickDialog.get(None, structure, "Background color")
        
        if not confirmed:
            return

        self.saveState()

        new_color = response[0]

        self.background(new_color)

        ## Adjust text color
        self.text_color = "black" if is_light(new_color) else "white"

        self.updateSelected()  # self.updateSelected() calls self.render()

    def changeSelectedColor(self):
        """Change the color of all selected objects."""
        if not self.selected:
            notify("No objects selected")
            return

        # Use the first selected object's color as the default
        current_color = QColor(*self.selected[0].color)
        new_color = QColorDialog.getColor(
            current_color,
            self.qt_parent,
            "Change selected object(s) color",
            QColorDialog.ColorDialogOption.DontUseNativeDialog
        )

        if not new_color.isValid():
            return

        self.saveState()
        rgb = (new_color.red(), new_color.green(), new_color.blue())

        for obj in self.selected:
            obj.setColor(rgb)

        self.render()

    def revertSelectedColor(self):
        """Revert the color of all selected objects to their original colors from the series."""
        if not self.selected:
            notify("No objects selected")
            return

        self.saveState()

        # An object added with "From other series..." keeps that series'
        # path, and its original color is in that series, not the open one.
        # Each other series is opened once, read, and closed again, the way
        # generateVolumes opens it to build the meshes.
        opened = {}
        try:
            for obj in self.selected:
                series = self._seriesForRevert(obj.series_fp, opened)
                if series is None:
                    continue
                # Get the original color from the series
                if obj.type == "object":
                    # For objects, find the original trace color by loading all sections
                    found = False
                    for snum in series.sections.keys():
                        if found:
                            break
                        section = series.loadSection(snum)
                        if obj.name in section.contours:
                            trace = section.contours[obj.name][0]
                            obj.setColor(trace.color)
                            found = True
                elif obj.type == "ztrace":
                    # For ztraces, find the original ztrace color
                    if obj.name in series.ztraces:
                        obj.setColor(series.ztraces[obj.name].color)
        finally:
            for series in opened.values():
                if series is not None:
                    series.close()

        self.render()

    def _seriesForRevert(self, series_fp, opened : dict):
        """Return the series a scene object came from, opening it if needed.

            Params:
                series_fp (str): the scene object's series path
                opened (dict): series opened so far, by path; the caller
                    closes them
            Returns:
                (Series): the series, or None if it could not be opened
        """
        if series_fp == self.series.jser_fp:
            return self.series
        if series_fp not in opened:
            from PyReconstruct.modules.backend.notifier import NullNotifier
            from PyReconstruct.modules.backend.progress import NullProgressReporter
            try:
                opened[series_fp] = Series.openJser(
                    series_fp,
                    progress=NullProgressReporter,
                    notifier=NullNotifier(),
                )
            except Exception:
                opened[series_fp] = None
        return opened[series_fp]

    def incAlpha(self, i : float):
        """Increment the transparency of the selected meshes.
        
        Params:
            i (float): the value to increment the transparency
        """
        if not self.selected:
            return
        
        self.saveState()

        for scene_obj in self.selected:
            new_alpha = scene_obj.alpha + i
            new_alpha = min(1, max(0, new_alpha))
            if new_alpha != scene_obj.alpha:
                scene_obj.setAlpha(new_alpha, self.series)
        
        self.render()
        
    def translateSelected(self, dx : float, dy : float, dz : float):
        """Translate the selected meshes.
        
            Params:
                dx (float): the x translate
                dy (float): the y translate
                dz (float): the z translate
        """
        if not self.selected:
            return
        
        self.saveState()

        for scene_obj in self.selected:
            scene_obj.translate(dx, dy, dz)
    
    def rotateSelected(self, rx : float, ry : float, rz : float):
        """Rotate the selected meshes.
        
            Params:
                rx (float): the x rotate angle
                ry (float): the y rotate angle
                rz (float): the z rotate angle
        """
        if not self.selected:
            return
        
        self.saveState()
        
        # get the total cetner
        centers = [np.array(obj.center) for obj in self.selected]
        avg_center = tuple(sum(centers) / len(centers))

        # rotate the objs
        for scene_obj in self.selected:
            scene_obj.rotate(rx, ry, rz, avg_center)
    
    def removeSceneObj(self, scene_obj):
        """Remove a scene object from the scene."""
        self.remove(scene_obj.msh)
        self.objs.remove(scene_obj)
        if scene_obj in self.selected:
            self.selected.remove(scene_obj)
            self.updateSelected()
        if scene_obj.type == "scale_cube":
            self.checkScaleCube()
        self.qt_parent.updateObjectList([scene_obj])
            
    def removeFromScene(self, obj_names: Union[List, None], ztrace_names: Union[List, None], series_fp=None, save_state=True):
        """Remove objects and ztraces from the scene.
        
            Params:
                obj_names (list): the names of the objects to remove
                ztrace_names (list): the names of the ztraces to remove
            Returns:
                objs (list[dict]): the dictionary info for the objs just removed
                ztraces (list[dict]): the dictionary info for the ztraces just removed
        """
        if series_fp is None:
            series_fp = self.series.jser_fp
        
        scene_objs = []

        if obj_names:
        
            for name in obj_names:
            
                scene_obj = self.objs.search(name, "object", series_fp)
                if scene_obj: scene_objs.append(scene_obj)

        if ztrace_names:

            for name in ztrace_names:
            
                scene_obj = self.objs.search(name, "ztrace", series_fp)
                if scene_obj: scene_objs.append(scene_obj)
        
        if not scene_objs:

            return [], []
        
        if save_state: self.saveState()

        objs, ztraces = [], []
        for scene_obj in scene_objs:
            self.removeSceneObj(scene_obj)
            # keep track of the object/ztrace data
            d = scene_obj.getExportDict()
            if scene_obj.type == "object":
                objs.append(d)
            elif scene_obj.type == "ztrace":
                ztraces.append(d)
        
        self.updateSelected()
        self.render()

        return objs, ztraces
    
    def placeInScene(self, result, remove_first=True, save_state=False, asked=([], [])):
        """Called by addToScene after thread is completed.

            Params:
                result (tuple): the meshes, the series and the failures
                remove_first (bool): True to replace existing meshes
                save_state (bool): True to take the scene's undo step before
                    the first mesh goes in; none is taken without a mesh
                asked (tuple): the names asked for, objects and z-traces; those
                    the series lacks are told here, where another one has been
                    read (askMissing asks about the open one's before)
        """
        # add objects and ztraces to scene
        mesh_data_list, series, failures = result

        ## A series the 3D flow opened for itself gets its hidden dir removed
        ## the moment the meshes exist. Left open, that dir survived the app
        ## and later greeted whoever opened that jser normally with "an
        ## unsaved version has been found" -- a stale snapshot frozen at 3D
        ## time, which overwrote real edits if they said yes (found
        ## 2026-08-28). The in-memory Series object stays usable for the
        ## scene's attribute lookups; only the on-disk working copy goes.
        if series is not None and series is not self.series:
            series.close()

        # the 3D window closed while the meshes were built: nothing to place
        # them in, and no history to add to
        if getattr(getattr(self, "qt_parent", None), "is_closed", False) is True:
            return

        # the scene's step, as it is before the first mesh changes it: an
        # add that builds nothing leaves the scene and its Redo as they were
        if save_state and mesh_data_list:
            self.saveState()

        placed = []
        for md in mesh_data_list:
            vm = vedo.Mesh([md["vertices"], md["faces"]], md["color"], md["alpha"])
            if remove_first:
                names = ([md["name"]], []) if md["type"] == "object" else ([], [md["name"]])
                self.removeFromScene(*names, series.jser_fp, save_state=False)
            # drawn before it is listed: an error leaves no entry with nothing to see
            self.draw(vm)
            obj = self.objs.add(vm, series, md["name"], md["type"], md["color"], md["alpha"])
            obj.shifts = md.get("shifts")
            obj.smoothing = md.get("smoothing", "")
            if md["tform"]:
                obj.applyTform(md["tform"])
            placed.append(obj)
        self.render()
        if placed:
            self.qt_parent.updateObjectList(placed)
        problems = [md["smoothing_problem"] for md in mesh_data_list if md.get("smoothing_problem")]
        if problems:
            notify("\n\n".join(problems))
        if failures:
            self.build_failed = True
            for failure in failures:
                names = ([failure["name"]], []) if failure["type"] == "object" else ([], [failure["name"]])
                self.objs.markStale(*names, series.jser_fp)
            notify("Could not generate 3D meshes:\n" + "\n".join(
                f"{failure['name']}: {failure['error']}" for failure in failures
            ))
        if any(asked):
            lacking = [
                f"The {kind}(s) {', '.join(names)} do not exist in "
                f"{os.path.basename(series.jser_fp)}."
                for kind, _, names in inSeries(series, *asked) if names
            ]
            if lacking:
                notify("\n".join(lacking))
    
    def addToScene(self, objs : list, ztraces : list, remove_first=True, series=None, save_state=True):
        """Add objects to the scene.
        
            Params:
                objs (list): list of dictionaries containing object name, color, alpha, and tform (only names can also be provided)
                ztraces (list): list of dictionaries containing ztrace name, color, alpha, and tform (only names can also be provided)
                remove_first (bool): True to replace existing meshes after generation succeeds
                series (Series or str): the series or the filepath for the series containing the objects
                save_state (bool): True if undo state should be saved
        """
        if not (objs or ztraces):
            return

        # names alone may be given: standardize the format
        objs, _ = sceneEntries(objs)
        ztraces, _ = sceneEntries(ztraces)
        
        # parse through the provided series
        if series is None:
            series = self.series
            series_fp = series.jser_fp
        elif type(series) is str:
            series_fp = series
            series = None
        elif type(series) is Series:
            series_fp = series.jser_fp

        # Keep existing meshes until their replacements have been generated.
        if remove_first:
            for kind, dlist in (("object", objs), ("ztrace", ztraces)):
                requested = {d["name"]: d for d in dlist}
                for name in requested:
                    old = self.objs.search(name, kind, series_fp)
                    if old is not None:
                        requested[name] = old.getExportDict()
                dlist[:] = requested.values()
        
        # check for objects/ztraces that don't exist in the current series
        if series == self.series:  # operating from opened series
            objs, ztraces = askMissing(series, objs, ztraces) or ([], [])
            if not (objs or ztraces):
                return

        # create threadpool; not on self, where the worker would keep its
        # series after the build
        threadpool = ThreadPoolProgBar()
        worker = threadpool.createWorker(
            generateVolumes,
            series if series else series_fp, 
            objs,
            ztraces,
            progress=True,
        )
        # taken now: the worker leaves out of its lists what the series lacks
        asked = [d["name"] for d in objs], [d["name"] for d in ztraces]
        placed = []
        worker.signals.result.connect(
            lambda result: placed.append(self.placeInScene(
                result, remove_first=remove_first, save_state=save_state, asked=asked))
        )
        threadpool.startAll(text="Generating 3D...", status_bar=self.mainwindow.statusbar)
        # the worker or placeInScene raised: Qt reports an error there, and it
        # doesn't reach this line
        if not placed:
            self.build_failed = True

    def showHelp(self):
        """Show the keyboard shortcuts available to the user."""
        if not self.help_widget or self.help_widget.closed:
            self.help_widget = Help3DWidget()
    
    def clear(self):
        """Clear the scene."""
        for scene_obj in list(self.objs.values()):
            self.removeSceneObj(scene_obj)
    
    def selectHostGroup(self):
        """Select the full host group for every selected object."""
        for scene_obj in self.selected.copy():
            scene_obj : SceneObject
            # skip if not an object
            if scene_obj.type != "object":
                continue
            # get the host group names
            host_group = self.objs.getHostGroup(scene_obj, self.series)
            # add the objects to selected
            for so in host_group:
                if so not in self.selected:
                    self.selected.append(so)
        self.updateSelected()
    
    def organizeScene(self, group_by_host=True, axis=0, spacing=0):
        """Space groups of scene objects.
        
            Params:
                group_by_host (True): organize objects by host groups if checked
                axis (int): the index of the axis to organize on
                spacing (float): the spacing to add between scene object groups
        """
        self.saveState()

        if group_by_host:
            # organize the objects into their host groups
            groups = []
            for scene_obj in self.objs.getType("object"):
                if not any([scene_obj in hg for hg in groups]):  # if obj group has not been found yet
                    groups.append(self.objs.getHostGroup(scene_obj, self.series))
        else:
            groups = []
            for scene_obj in self.objs.getType("object"):
                groups.append([scene_obj])
        
        # add the remaining ztraces to the groups (this should probnably be fixed somehow)
        for scene_obj in self.objs.getType("ztrace"):
            groups.append([scene_obj])
        
        # # clear the transform for each object
        # for group in groups:
        #     for obj in group:
        #         obj.clearTform()
        
        # get the bounds for each host group
        group_bounds = []
        for host_group in groups:
            bounds = host_group[0].bounds
            for scene_obj in host_group[1:]:
                bounds = combineBounds(bounds, scene_obj.bounds)
            group_bounds.append(bounds)
        
        # move each host group
        spacer = [0, 0, 0]  # space the objects from each other
        for host_group, bounds in zip(groups, group_bounds):
            size = tuple((b[1] - b[0]) for b in bounds) # x, y, z
            center = tuple(((b[1] + b[0]) / 2) for b in bounds)
            spacer[axis] += size[axis] / 2  # space along axis
            for scene_obj in host_group:
                x, y, z = center
                scene_obj.translate(
                    -x + spacer[0],
                    -y + spacer[1],
                    -z + spacer[2],
                )
            spacer[axis] += size[axis] / 2 + spacing
        
        # move the scale cube to origin if applicable
        for sc_obj in self.objs.getType("scale_cube"):
            sc_obj.msh.pos(0, 0, 0)
        
        self.show()
    
    def getFieldCoords(self, msh : vedo.Mesh, pt : tuple):
        """Get the coordinates for a point on a mesh."""
        # get the transform and apply its inverse to a point
        x, y, z = msh.transform.T.GetInverse().TransformFloatPoint(*pt)

        # get the section, in the numbering of the series the mesh came from
        obj = self.objs[msh]
        s = self.getSectionFromZ(z, obj.series_fp if obj else None)

        # back to where the section's traces are if the object is smoothed
        if obj and obj.shifts and s in obj.shifts:
            dx, dy = obj.shifts[s]
            x, y = x - dx, y - dy

        return round(x, 3), round(y, 3), s

    def selectAll(self, select=True):
        """Select or deselect all the objects.
        
            Params:
                select (bool): True if all should be selected
        """
        self.selected = list(self.objs.values()) if select else []
        self.updateSelected()
    
    def removeSelected(self):
        """Remove the selected objects from the scene."""
        if not self.selected:
            return
        self.saveState()

        # check for scale_cube
        for scene_obj in self.selected.copy():
            if scene_obj.type == "scale_cube":
                self.toggleScaleCube(False, save_state=False)
                break
        # remove regular objects and ztraces
        for scene_obj in self.selected.copy():
            self.removeSceneObj(scene_obj)
    
    def clearTforms(self):
        """Clear the transforms for all of the objects."""
        self.saveState()

        for obj in self.objs.values():
            obj.clearTform()
    
    def setViewAxis(self, axis):
        """Set the view to be along a specified axis.
        
            Params:
                axis (int): the axis (0, 1, 2 for x, y, z)
        """
        # set the new camera position
        foc = self.camera.GetFocalPoint()
        pos = self.camera.GetPosition()
        d = distance(foc, pos)
        new_pos_1 = list(foc)
        new_pos_1[axis] += d
        new_pos_2 = list(foc)
        new_pos_2[axis] -= d
        if distance(new_pos_1, pos) < distance(new_pos_2, pos):
            new_pos = new_pos_1
        else:
            new_pos = new_pos_2
        self.camera.SetPosition(*tuple(new_pos))

        # set which direction is up
        vu = self.camera.GetViewUp()
        abs_vu = [abs(n) for n in vu]
        vu_axis = abs_vu.index(max(abs_vu))
        if vu_axis == axis:
            vu_axis = (0, 1, 2)[axis - 1]
        vu_neg = vu[vu_axis] < 0
        new_vu = [0, 0, 0]
        new_vu[vu_axis] = -1 if vu_neg else 1
        self.camera.SetViewUp(*tuple(new_vu))

        self.render()
    
    def setFocalPointToSelected(self):
        """Set the focal point as the center of the selected items."""
        if not self.selected:
            return
        # get the total cetner
        centers = [np.array(obj.center) for obj in self.selected]
        avg_center = tuple(sum(centers) / len(centers))
        self.camera.SetFocalPoint(avg_center)
        self.render()


class Container(QMainWindow):

    def event(self, event):
        # when the 3D window regains focus, regenerate any meshes whose 2D
        # data was edited while the user was working in the field
        if event.type() == QEvent.Type.WindowActivate:
            plotter = self.centralWidget()
            # hasattr check: the central widget is set before the plotter
            # finishes constructing
            if plotter is not None and hasattr(plotter, "plt"):
                auto_refresh = plotter.series.getOption("3D_auto_refresh")
                # Resync the Scene-menu checkbox with the stored option, which
                # may have been flipped via Series > Options while this window
                # was open (the checkbox is otherwise only set once, at
                # construction, so it would go stale and the user's next menu
                # toggle would be a visual no-op). setChecked on a QAction emits
                # `toggled`, never `triggered` -- and toggleAutoRefresh is wired
                # to `triggered` (QMenu.addAction(text, fn)) -- so this updates
                # the display only and cannot re-fire the toggle handler.
                act = getattr(plotter, "autorefresh_act", None)
                if act is not None and act.isChecked() != auto_refresh:
                    act.setChecked(auto_refresh)
                # only auto-regenerate if the user has left auto-refresh on;
                # stale objects still accrue and can be refreshed manually
                # (Scene > Refresh edited objects) when this is off
                if auto_refresh:
                    plotter.refreshStale(quiet=True)
        return super().event(event)

    def closeEvent(self, event):
        self.centralWidget().close()
        super().closeEvent(event)


class GLSceneWidget(QVTKRenderWindowInteractor):
    """VTK's Qt widget drawn through a QOpenGLWidget (native Wayland only).

    VTK renders with a vtkGenericOpenGLRenderWindow into the context Qt made
    for this widget, so it never opens a window of its own or calls X11, and
    each paint copies VTK's finished frame into the widget's framebuffer. The
    widget stays non-native (VTK's constructor asks for winId(), which would
    make it native), and Qt's own paint path replaces the one VTK sets up for
    a native window. The same steps as VTK's C++ QVTKOpenGLNativeWidget.
    """

    def __init__(self, parent=None):
        rw = vtkGenericOpenGLRenderWindow()
        rw.SetReadyForRendering(False)  # no context until initializeGL
        rw.SetFrameBlitModeToNoBlit()  # paintGL copies the frame itself
        rw.SetOwnContext(0)  # Qt changes GL state between renders
        super().__init__(parent, rw=rw)
        fmt = QSurfaceFormat()  # VTK needs OpenGL 3.2 or later
        fmt.setVersion(3, 2)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        self.setFormat(fmt)
        self.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen, False)
        self._painting = False
        self._fresh = False  # VTK rendered a frame since the last paint
        rw.AddObserver("WindowMakeCurrentEvent", self._makeCurrent)
        rw.AddObserver("WindowFrameEvent", self._frameDone)

    def winId(self):
        return 0  # read once, by VTK's constructor; the generic window ignores it

    def _makeCurrent(self, obj, event):
        # VTK asks for this before nearly every GL call. makeCurrent() also
        # binds the widget's framebuffer, behind the back of VTK's cached
        # bindings, so call it only when another context is current.
        ready = self.isValid()  # False until Qt has made the context
        if ready and QOpenGLContext.currentContext() is not self.context():
            self.makeCurrent()
        self._RenderWindow.SetIsCurrent(ready)

    def _frameDone(self, obj, event):
        # vedo and the interactor render on their own; show that frame. A
        # render with buffer swaps off (a pick) leaves the shown frame alone.
        rw = self._RenderWindow
        if rw.GetDoubleBuffer() and not rw.GetSwapBuffers():
            return
        if not self._painting:
            self._fresh = True
            self.update()

    def paintEngine(self):
        return QOpenGLWidget.paintEngine(self)

    def paintEvent(self, ev):
        QOpenGLWidget.paintEvent(self, ev)

    def initializeGL(self):
        self._RenderWindow.OpenGLInitContext()  # load GL functions first
        self._RenderWindow.OpenGLInitState()
        self._RenderWindow.SetReadyForRendering(True)
        self.context().aboutToBeDestroyed.connect(
            lambda: self._RenderWindow.SetReadyForRendering(False)
        )

    def paintGL(self):
        rw = self._RenderWindow
        state = rw.GetState()
        state.Reset()
        state.Push()
        state.vtkglDepthFunc(GL_LEQUAL)  # Qt leaves GL_LESS
        if not self._fresh:
            self._painting = True
            try:
                self._Iren.Render()
            finally:
                self._painting = False
        self._fresh = False
        self.makeCurrent()  # a render may have made another context current
        gl = self.context().functions()
        gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, self.defaultFramebufferObject())
        state.vtkglDisable(GL_SCISSOR_TEST)  # it clips the copy and the clear
        w, h = rw.GetSize()
        rw.BlitDisplayFramebuffer(0, 0, 0, w, h, 0, 0, w, h, GL_COLOR_BUFFER_BIT, GL_NEAREST)
        # VTK leaves alpha 0 in its background, which a Wayland compositor
        # shows as a hole in the window: make the copied frame opaque
        gl.glColorMask(False, False, False, True)
        gl.glClearColor(0, 0, 0, 1)
        gl.glClear(GL_COLOR_BUFFER_BIT)
        gl.glColorMask(True, True, True, True)
        state.Pop()

    def resizeEvent(self, ev):
        if ev is not None:
            QOpenGLWidget.resizeEvent(self, ev)  # resizes the framebuffer
        self._fresh = False  # VTK's frame has the old size
        super().resizeEvent(ev)


class CustomPlotter(GLSceneWidget if GL_SCENE else QVTKRenderWindowInteractor):

    def __init__(self, mainwindow, names=[], ztraces=False, load_fp=None):

        ## Use container to create menubar
        self.container = Container()
        super().__init__(self.container)
        self.container.setCentralWidget(self)

        self.mainwindow = mainwindow
        self.screen_info = mainwindow.screen_info  # info about primary screen

        self.is_closed = False
        self.help_widget = None
        self.mouse_x = 0
        self.mouse_y = 0

        self.undo_states = []
        self.redo_states = []

        ## Create vedo renderer
        self.plt = VPlotter(self, qt_widget=self)
        self.plt.parallel_projection(True)

        ## Create menu bar
        menubar_list = [
            {
                "attr_name": "filemenu",
                "text": "File",
                "opts":
                [
                    ("savescene_act", "Save scene...", "Ctrl+S", self.saveScene),
                    ("loadscene_act", "Load scene...", "", self.loadScene),
                    None,
                    {
                        "attr_name": "addtoscenemenu",
                        "text": "Add to scene",
                        "opts":
                        [
                            ("addtoscenefromsave_act", "From save file...", "", lambda : self.loadScene(add_only=True)),
                            ("addtoscenefromseries_act", "From other series...", "", self.addFromOtherSeries),
                        ]
                    }
                ]
            },
            {
                "attr_name": "editmenu",
                "text": "Edit",
                "opts":
                [
                    ("edit_act", "Edit attributes...", "Ctrl+E", self.plt.modifySelected),
                    None,
                    ("undo_act", "Undo", "Ctrl+Z", self.undo),
                    ("redo_act", "Redo", "Ctrl+Y", lambda : self.undo(True)),
                    None,
                    ("incalpha_act", "Increase opacity", "]", lambda : self.plt.incAlpha(0.1)),
                    ("decalpha_act", "Decrease opacity", "[", lambda : self.plt.incAlpha(-0.1)),
                    None,
                    ("clearmovements_act", "Clear movements", "", self.plt.clearTforms),
                ]
            },
            {
                "attr_name": "scenemenu",
                "text": "Scene",
                "opts":
                [
                    {
                        "attr_name": "selectmenu",
                        "text": "Select",
                        "opts":
                        [
                            ("selectall_act", "Select all", "Ctrl+A", self.plt.selectAll),
                            ("deselect_act", "Deselect all", "Ctrl+D", lambda : self.plt.selectAll(False)),
                            None,
                            ("selecthost_act", "Select object's host group", "Ctrl+G", self.plt.selectHostGroup)
                        ]
                    },
                    {
                        "attr_name": "viewmenu",
                        "text": "View",
                        "opts":
                        [
                            ("orthographic_act", "Orthographic", "checkbox True", self.toggleProjection,
                             "Turn off to use perspective projection."),
                            None,
                            ("focusall_act", "Focus on all", "Home", self.plt.show),
                            ("focusselected_act", "Center on selected", "F", self.plt.setFocalPointToSelected),
                            {
                                "attr_name": "viewaxismenu",
                                "text": "Set view to axis",
                                "opts":
                                [
                                    ("viewx_act", "x-axis", "X", lambda : self.plt.setViewAxis(0)),
                                    ("viewy_act", "y-axis", "Y", lambda : self.plt.setViewAxis(1)),
                                    ("viewz_act", "z-axis", "Z", lambda : self.plt.setViewAxis(2)),
                                ]
                            }
                        ]
                    },
                    ("settings_act", "3D settings...", "", lambda: self.mainwindow.allOptions(show_3d=True)),
                    ("settrinc_act", "Set translate/rotate step...", "", self.setStep),
                    ("organize_act", "Organize scene...", "Ctrl+Shift+H", self.organizeScene),
                    ("refreshstale_act", "Refresh edited objects", "Ctrl+R", self.refreshStale),
                    ("autorefresh_act", "Auto-refresh edited objects", "checkbox", self.toggleAutoRefresh),
                    ("reload_act", "Reload selected", "Ctrl+Shift+R", self.reload),
                    ("backgroud_act", "Change background", "", self.plt.changeBackground),
                    {
                        "attr_name": "objectcolorsmenu",
                        "text": "Object Colors",
                        "opts":
                        [
                            ("changecolor_act", "Change selected...", "", self.plt.changeSelectedColor),
                            ("revertcolor_act", "Revert selected...", "", self.plt.revertSelectedColor),
                        ]
                    },
                    None,
                    ("exportscene_act", "Export scene...", "", self.exportScene),
                    ("screenshot_act", "Save scene screenshot...", "", self.screenshot),
                ]
            },
            {
                "attr_name": "scmenu",
                "text": "Scale Cube",
                "opts":
                [
                    ("togglesc_act", "Display in scene", "checkbox", self.toggleScaleCube),
                ]
            },
            {
                "attr_name": "helpmenu",
                "text": "Help",
                "opts":
                [
                    ("shortcuts_act", "Shortcuts", "?", self.plt.showHelp)
                ]
            }
        ]
        self.menubar_widget = self.container.menuBar()
        self.menubar_widget.setNativeMenuBar(False)
        populateMenuBar(self, self.menubar_widget, menubar_list)

        ## Reflect the persisted auto-refresh preference in the menu checkbox
        self.autorefresh_act.setChecked(self.series.getOption("3D_auto_refresh"))

        self.addToScene = self.plt.addToScene
        self.removeObjects = self.plt.removeFromScene

        # The Object List's 3D column reads the scene through
        # mainwindow.viewer. addToScene blocks here until the first meshes are
        # placed, before the caller's `viewer = CustomPlotter(...)` returns, so
        # register now or the first batch would refresh against no viewer and
        # stay unmarked.
        self.mainwindow.viewer = self
        try:
            self.showFirst(names, ztraces, load_fp)
        except BaseException:
            # never shown: left open, the next add or file would go into it
            if not self.is_closed:
                self.close()
            raise

    def showFirst(self, names : list, ztraces : bool, load_fp : str):
        """Build what the window was opened for and show the window, or close
        it if the build failed and left nothing to show.

            Params:
                names (list): the objects or z-traces to add
                ztraces (bool): True if the names are of z-traces
                load_fp (str): the scene file to load instead
        """
        # gerenate objects and display
        if load_fp:
            if not self.loadScene(load_fp) and not self.is_closed:
                self.close()
        elif names:
            # imported here: the main window's modules import this package
            from PyReconstruct.modules.gui.main.field_widget_3_object import (
                refuseMeshesWhileHeld,
            )
            if ztraces:
                self.addToScene([], names, remove_first=False, save_state=False)
            elif refuseMeshesWhileHeld(self.mainwindow.field, names):
                self.close()
            else:
                self.addToScene(names, [], remove_first=False, save_state=False)
        if self.plt.build_failed and not self.plt.objs.values() and not self.is_closed:
            self.close()

        # nothing was loaded or built, the add was refused, or the window was
        # closed during the build: it is not shown
        if self.is_closed:
            return

        # what is in the scene is in the window already: given again as actors,
        # they would stay there when their meshes are removed
        self.plt.show(resetcam=(False if load_fp else None))
        self.show()
        self.container.show()

    @property
    def series(self):
        """The series open in the main window right now (see VPlotter.series)."""
        return self.mainwindow.series

    def toggleProjection(self):
        """Switch between orthographic and perspective projection."""
        self.plt.parallel_projection(self.orthographic_act.isChecked())
        self.plt.render()

    def _syncRenderWindowSize(self):
        """Resize the render window if it no longer matches this widget.

        Returns True when a resize was needed. Qt sends a resizeEvent only
        when the LOGICAL size changes. Dragging the scene from a 2x display
        to a 1x one (or the reverse) keeps the logical size, so the render
        window kept the old screen's pixel size while _setEventInformation
        scaled every mouse position by the new ratio, so every pick would
        land off by the ratio between the two screens. Checked before each
        paint, which Qt does request on a screen change.
        """
        scale = self._getPixelRatio()
        expected = (int(round(scale * self.width())), int(round(scale * self.height())))
        if tuple(self._RenderWindow.GetSize()) == expected:
            return False
        self.resizeEvent(None)
        return True

    def paintEvent(self, ev):
        self._syncRenderWindowSize()
        super().paintEvent(ev)

    def _getPixelRatio(self):
        """Return the device pixel ratio of the screen this widget is on.

        Overrides QVTKRenderWindowInteractor._getPixelRatio, which samples the
        screen under the mouse cursor (QCursor.pos()). On multi-monitor or
        fractional-scaling setups that is frequently not the screen the 3D
        scene is displayed on, so VTK sized the render window and scaled mouse
        events by the wrong ratio -- the intermittent high-DPI coordinate
        mapping issue. devicePixelRatioF() always reflects this widget's own
        screen and is fractional-aware (e.g. 1.25, 1.5), so both the render
        window sizing (resizeEvent) and the mouse-event scaling
        (_setEventInformation) stay consistent with what is actually rendered.
        """
        return self.devicePixelRatioF()

    def keyPressEvent(self, event : QKeyEvent):
        """Filter the keypresses to only use the allowed keys.
        
        Shortcuts created through the menu are unaffected.
        """
        k = event.key()
        if k in (Qt.Key_Equal, Qt.Key_Minus):
            super().keyPressEvent(event)
            self.plt._keypress(self, event)
        else:
            self.plt.customShortcut(event)
            
    def toggleScaleCube(self):
        """Toggle the scale cube."""
        self.plt.toggleScaleCube(
            self.togglesc_act.isChecked()
        )

    def toggleAutoRefresh(self):
        """Toggle auto-refreshing of edited objects when the window is focused."""
        auto_refresh = self.autorefresh_act.isChecked()
        with user_action():
            self.series.setOption("3D_auto_refresh", auto_refresh)
        # turning it back on catches up any edits made while it was off
        # (no-op if nothing is stale)
        if auto_refresh:
            self.refreshStale()
        
    def moveScaleCubeHelp(self):
        """Inform the user of how to move the scale cube."""
        notify(sc_help_message)
        
    def openScene(self) -> tuple:
        """The scene in the window, whole, as showScene takes it.

            Returns:
                (tuple): its objects, with what is kept for each series they
                    came from; the selected ones; its undo and redo steps
        """
        return self.plt.objs, self.plt.selected, self.undo_states, self.redo_states

    def showScene(self, objs, selected : list, undo_states : list, redo_states : list):
        """Show a scene in place of the open one, whose meshes stay in the
        window, hidden. Nothing is drawn again here, so nothing of either
        scene can be lost to an error in drawing.

            Params:
                objs (SceneObjectList): its objects
                selected (list): the selected ones
                undo_states (list): its undo steps
                redo_states (list): its redo steps
        """
        hidden = self.plt.objs
        self.plt.objs, self.plt.selected = objs, selected
        self.undo_states, self.redo_states = undo_states, redo_states
        for obj in hidden.values():
            obj.msh.off()
        for obj in objs.values():
            obj.msh.on()
        self.plt.checkScaleCube()
        self.updateObjectList([*hidden.values(), *objs.values()])

    def saveScene(self, return_dict=False):
        """Save the 3D scene to be opened later."""
        if not return_dict:
            save_fp = FileDialog.get(
                "save",
                self,
                "Save 3D Scene",
                "JSON File (*.json)",
                "scene.json"
            )
            if not save_fp:
                return

        # get the object information
        d = {"scene_objects": self.plt.objs.getExportDict()}
        
        # get the camera attributes
        d["camera"] = {}
        d["camera"]["position"] = self.plt.camera.GetPosition()
        d["camera"]["focal_point"] = self.plt.camera.GetFocalPoint()
        d["camera"]["view_up"] = self.plt.camera.GetViewUp()
        d["camera"]["distance"] = self.plt.camera.GetDistance()
        d["camera"]["parallel_projection"] = bool(self.plt.camera.GetParallelProjection())
        d["camera"]["parallel_scale"] = self.plt.camera.GetParallelScale()

        if return_dict:
            return d
        else:
            with open(save_fp, "w") as f:
                json.dump(d, f)
                
    def loadScene(self, load_fp : str = None, add_only=False) -> bool:
        """Load a scene.
        
        The open scene is hidden while the file's groups are added. It comes
        back whole if a group stops at an error, if a build failed and left
        nothing to show, or if the first scale cube fails with nothing else
        there. Otherwise what was loaded takes its place, also if a mesh or a
        later scale cube failed.

            Params:
                load_fp (str): the filepath to the saved scene.
                add_only (bool): True to keep the open scene and add to it
            Returns:
                (bool): True if it was loaded and the window is still open
        """
        if not load_fp:
            load_fp = FileDialog.get(
                "file",
                self,
                "Load 3D Scene",
                "JSON file (*.json)"
            )
            if not load_fp:
                return False
            
        # read and checked before the scene or its history changes
        d = readScene(load_fp)
        if d is None:
            return False

        # settled before the scene or its history changes
        groups = d["scene_objects"]["series_fps"]
        opened = groups.get(self.series.jser_fp)
        if opened:
            settled = self.settleAdd(opened["objects"], opened["ztraces"])
            if settled is None:
                return False
            opened["objects"], opened["ztraces"] = settled
        groups = askMissingSeries(groups, self.series.jser_fp)
        if groups is None:
            return False

        # set aside whole if not adding to it; None if it holds nothing
        old = None
        if not add_only and (self.plt.objs.values() or self.undo_states or self.redo_states):
            old = self.openScene()

        # add the objects to the scene and match attributes
        self.plt.build_failed = False
        loaded = False  # something of the file is there, or it asks for nothing
        try:
            if old:
                self.showScene(SceneObjectList(), [], [], [])
                self.plt.updateSelected()  # renders
            for fp, scene_objs in groups.items():
                series = self.series if fp == self.series.jser_fp else fp
                self.plt.addToScene(scene_objs["objects"], scene_objs["ztraces"], series=series)
                # the window closed while a group was built: the rest is not loaded
                if self.is_closed:
                    return False
            loaded = bool(self.plt.objs.values())
            if old and self.plt.build_failed and not loaded:
                return False

            # add scale cube if making from new
            if not add_only:
                for sc_dict in d["scene_objects"]["scale_cubes"]:
                    self.plt.toggleScaleCube(True, sc_dict)
                    loaded = True
            loaded = True
        finally:
            if old and not self.is_closed:
                dropped = old[0]
                if not loaded:
                    dropped = self.plt.objs
                    self.showScene(*old)
                self.plt.remove([obj.msh for obj in dropped.values()])
                self.plt.updateSelected()  # renders

        # move the camera if making from new
        if not add_only:
            self.plt.camera.SetPosition(d["camera"]["position"])
            self.plt.camera.SetFocalPoint(d["camera"]["focal_point"])
            self.plt.camera.SetViewUp(d["camera"]["view_up"])
            self.plt.camera.SetDistance(d["camera"]["distance"])
            # Older scene files were saved with perspective projection.
            parallel = d["camera"].get("parallel_projection", False)
            self.plt.parallel_projection(parallel)
            self.orthographic_act.setChecked(parallel)
            if "parallel_scale" in d["camera"]:
                self.plt.camera.SetParallelScale(d["camera"]["parallel_scale"])
            self.plt.show(resetcam=False)
        return True

    def addFromOtherSeries(self):
        """Add objects or ztrace from another series."""
        ## Query user for the series
        jser_fp = FileDialog.get(
            "file",
            self,
            "Find Series",
            "*.jser"
        )
        if not jser_fp:
            return

        ## Open other series
        series = Series.openJser(jser_fp)

        # get the possible traces and ztraces from the other series
        obj_names = list(series.data["objects"].keys())
        ztrace_names = list(series.ztraces.keys())

        # prompt the user to select the object and ztraces (include regex)
        structure = [
            ["Objects (regex accepted):"],
            [("multicombo", obj_names, [], False)],
            ["Ztraces (regex accepted):"],
            [("multicombo", ztrace_names, [], False)],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Add to Scene")
        if not confirmed:
            # opened above just to list its names; the hidden working copy
            # must not outlive the canceled dialog
            series.close()
            return

        # get the object and ztrace names
        included_objs = []
        included_ztraces = []
        for requested, name_pool, included in (
                (response[0], obj_names, included_objs),
                (response[1], ztrace_names, included_ztraces)
        ):
            for pattern in requested:
                for name in name_pool:
                    if bool(re.fullmatch(pattern, name)):
                        included.append(name)

        # add to the scene
        self.plt.addToScene(included_objs, included_ztraces, series=series)
        
    def organizeScene(self):
        """Organize the scene by arranging objects in a row."""
        structure = [
            ["This action will line up the objects in the scene side-by-side."],
            [" "],
            ["Line up objects:"],
            [("radio", ("by host group", True), ("individually", False))],
            ["Along the:"],
            [("radio", ("x-axis", True), ("y-axis", False), ("z-axis", False))],
            ["Space between objects:", (True, "float", 0), " "],
        ]
        response, confirmed = QuickDialog.get(self, structure, "Organize Scene")
        if not confirmed:
            return
        
        group_by_host = response[0][0][1]
        for i in range(3):
            if response[1][i][1]: axis = i
            spacing = response[2]

        self.plt.organizeScene(group_by_host, axis, spacing)
        
    def seriesMoved(self, old_fp : str, new_fp : str):
        """Follow the open series to its new path after a Save As.

        Scene objects, host trees and undo states record their series by
        path, and the open series is told apart from the others by comparing
        that path with its jser_fp.

            Params:
                old_fp (str): the series path before the Save As
                new_fp (str): the series path after it
        """
        if old_fp == new_fp:
            return
        self.plt.objs.moveSeries(old_fp, new_fp)
        for state in self.undo_states + self.redo_states:
            series_fps = state["scene_objects"]["series_fps"]
            if old_fp not in series_fps:
                continue
            moved = series_fps.pop(old_fp)
            if new_fp in series_fps:
                for data_type, dicts in moved.items():
                    series_fps[new_fp].setdefault(data_type, []).extend(dicts)
            else:
                series_fps[new_fp] = moved

    def seriesClosing(self, series : Series):
        """Keep what the scene needs from a series the window is replacing.

            Params:
                series (Series): the series leaving the main window
        """
        self.plt.objs.keepHostTree(series)

    def seriesPaths(self):
        """The series paths the scene and its undo and redo states hold.

            Returns:
                (set): the .jser path of every series in the scene or its
                    undo history
        """
        paths = {o.series_fp for o in self.plt.objs.values()}
        for state in self.undo_states + self.redo_states:
            paths.update(state["scene_objects"]["series_fps"])
        return paths

    def saveState(self):
        """Save an undo state."""
        self.undo_states.append(self.saveScene(return_dict=True))
        self.redo_states = []
        
    def loadState(self, save_state : dict, opened : tuple, cubes : list):
        """Load a previous scene state.
        
            Params:
                save_state (dict): the state to load--exactly what is exported by saveScene
                opened (tuple): the objects and z-traces to add from the open
                    series (broughtBack, settled by settleAdd)
                cubes (list): the state's scale cubes, drawn (makeScaleCubes);
                    they take the place of the scene's once its objects are
                    updated. An error before that takes them away
        """
        ## Track IDs found in file
        checked_ids = set()

        ## Check objects and ztraces
        series_objs_to_add = {}
        try:
            for series_fp, oz_dict in save_state["series_fps"].items():
                series_objs_to_add[series_fp] = to_add = {"objects" : [], "ztraces": []}
                for data_type, scene_obj_list in oz_dict.items():
                    for scene_obj_dict in scene_obj_list:
                        obj_id = scene_obj_dict["id"]
                        checked_ids.add(obj_id)
                        ##  Track objects not in scene
                        if obj_id not in self.plt.objs.keys():
                            to_add[data_type].append(scene_obj_dict.copy())
                            ## Directly modify object otherwise
                            ## Things that can change: color, alpha, and tform
                        else:
                            scene_obj = self.plt.objs[obj_id]
                            scene_obj.setAttrs(scene_obj_dict, self.series)
        except BaseException as error:
            try:
                self.plt.remove([cube.msh for cube in cubes])
            finally:
                raise error  # this one, also if the cubes can't be taken away

        ## Swap the scale cubes before a removal below draws the window again
        checked_ids |= self.plt.swapScaleCubes(cubes)

        ## Remove objects not found in save state
        for obj_id in set(self.plt.objs.keys()):
            if obj_id not in checked_ids:
                scene_obj = self.plt.objs[obj_id]
                self.plt.removeSceneObj(scene_obj)
                
        ## Add removed objects back to scene
        objs, ztraces = opened
        series_objs_to_add[self.series.jser_fp] = {"objects": objs, "ztraces": ztraces}
        for series_fp, to_add in series_objs_to_add.items():
            series = self.series if series_fp == self.series.jser_fp else series_fp
            self.plt.addToScene(
                to_add["objects"],
                to_add["ztraces"],
                series=series,
                save_state=False
            )
            
    def broughtBack(self, save_state : dict) -> list:
        """What loading a scene state adds to the scene from the open series:
        every object and z-trace the state has and the scene does not
        (loadState).

            Params:
                save_state (dict): a state as exported by saveScene
            Returns:
                (list): the objects, then the z-traces, as in the state
        """
        in_scene = set(self.plt.objs.keys())
        oz_dict = save_state["series_fps"].get(self.series.jser_fp, {})
        return [
            [d.copy() for d in oz_dict.get(kind, []) if d["id"] not in in_scene]
            for kind in ("objects", "ztraces")
        ]

    def refusedWhileHeld(self, quiet=False) -> bool:
        """Refuse a build from the open series' sections while the main
        window holds a section it could not read again after a failed import
        (refuseWhileHeld): the build would stop at that read in a Task Error.

            Params:
                quiet (bool): True to refuse without the held-section notice
            Returns:
                (bool): True if the build was refused
        """
        field = self.mainwindow.field
        if quiet:
            return any(
                getattr(section, "predatesPutBack", lambda: False)() is True
                for section in (field.section, getattr(field, "b_section", None))
            )
        # imported here: the main window's modules import this package
        from PyReconstruct.modules.gui.main.field_widget_3_object import (
            refuseWhileHeld,
        )
        return refuseWhileHeld(field)

    def settleAdd(self, objs : list, ztraces : list) -> Union[tuple, None]:
        """Settle an add from the open series before the scene changes for it:
        refuse it while a section is held if it builds an object, whichever
        section that is on, or else ask about what the series lacks.

            Params:
                objs (list): objects, as VPlotter.addToScene takes them
                ztraces (list): z-traces, as VPlotter.addToScene takes them
            Returns:
                (tuple): the objects and the z-traces to add; None if the
                    add was refused or the answer was no
        """
        if not (objs or ztraces):
            return [], []
        # what is asked for is looked into only while a section is held
        if self.refusedWhileHeld(quiet=True) and buildsFromSeries(
            self.series, sceneEntries(objs)[1], sceneEntries(ztraces)[1],
        ) and self.refusedWhileHeld():
            return None
        return askMissing(self.series, objs, ztraces)

    def undo(self, redo=False):
        """Undo or redo a state.
        
            Params:
                redo (bool): True if redo instead of undo.
        """
        if redo and not self.redo_states:
            return
        if not redo and not self.undo_states:
            return

        # settled before the scene or either stack changes
        state = (self.redo_states if redo else self.undo_states)[-1]
        settled = self.settleAdd(*self.broughtBack(state["scene_objects"]))
        if settled is None:
            return

        current_state = self.saveScene(return_dict=True)
        # drawn before the scene or either stack changes: an error leaves both
        cubes = self.plt.makeScaleCubes(state["scene_objects"]["scale_cubes"])
        if redo:
            state = self.redo_states.pop()
            self.undo_states.append(current_state)
        else:
            state = self.undo_states.pop()
            self.redo_states.append(current_state)
            
        self.loadState(state["scene_objects"], settled, cubes)
        self.plt.render()
        
    def setStep(self):
        """Set the translate/rotate increments."""
        chosen = ChosenOptions(self.series)
        shown = chosen.read("translate_step_3D", "rotate_step_3D")
        structure = [
            ["Translate step (in microns):", (True, "float", shown["translate_step_3D"])],
            ["Rotate step (in degrees):", (True, "float", shown["rotate_step_3D"])],
        ]
        response, confirmed = QuickDialog.get(self, structure, "3D Step")
        if not confirmed:
            return
        
        chosen.store({"translate_step_3D": response[0], "rotate_step_3D": response[1]})

    def exportScene(self):
        """Export 3D scene as an obj file."""

        fp = FileDialog.get(
            "save", self, "Save scene as obj",
            filter="*.obj",
            file_name="scene.obj",
            confirm_overwrite=False
        )

        if not fp: return

        combo_obj_fp = Path(fp)
        combo_mtl = combo_obj_fp.with_suffix(".mtl")

        existing = [p.name for p in (combo_obj_fp, combo_mtl) if p.exists()]
        if existing and not notifyConfirm(
            "Exporting the scene will replace these files:\n\n"
            + "\n".join(existing)
            + "\n\nContinue?"
        ):
            return

        # write each object's files in a scratch folder, so nothing in the
        # chosen folder is touched except the two scene files
        with tempfile.TemporaryDirectory() as scratch:
            scratch = Path(scratch)
            obj_files, failed = self.plt.objs.exportAsObjs(scratch)

            # an object that fails is left out of the scene and named in the
            # notice
            error_note = ""
            if failed:
                names = ", ".join(sorted(failed))
                error_note = f"\nCould not be exported (see console): {names}."

            # with none written (all failed, or the scene is empty) there is
            # no scene to save
            if not obj_files:
                notify(
                    "No scene exported.\n"
                    + (error_note or "\nThe scene has no objects.")
                )
                return

            mtl_files = [f.with_suffix(".mtl") for f in obj_files]

            # the combined files take a name no object file can have
            scene_obj = scratch / "scene" / combo_obj_fp.name
            scene_obj.parent.mkdir()
            scene_mtl = scene_obj.with_suffix(".mtl")

            ## Combine mtl (material) files
            combine_mtl_files(mtl_files, scene_mtl)

            ## Combine obj files
            combine_obj_files(obj_files, scene_obj)

            shutil.move(str(scene_mtl), str(combo_mtl))
            shutil.move(str(scene_obj), str(combo_obj_fp))

        notify(f"Scene exported to:\n\n{combo_obj_fp.absolute()}\n" + error_note)

    def screenshot(self):
        """Save a screenshot of the scene."""
        
        filename = FileDialog.get(
            "save",
            self,
            "Save Screenshot",
            "*.jpg *.jpeg *.png *.tif *.tiff *.bmp"
        )
        
        if not filename:
            return

        dpi = self.series.getOption("screenshot_res")
        scale_dpi = dpi / self.screen_info["dpi"]

        self.plt.screenshot(filename, scale=scale_dpi)
        
        print(f"Scene exported at {dpi} dpi to: {filename}")
        
    def reload(self):
        """Rebuild only the selected objects and ztraces."""
        self.rebuildObjects(self.plt.selected.copy())

    def rebuildObjects(self, scene_objects):
        """Rebuild meshes by source series, preserving their scene attributes."""
        by_series = {}
        for obj in scene_objects:
            if obj.type not in ("object", "ztrace"):
                continue
            objects, ztraces = by_series.setdefault(obj.series_fp, ([], []))
            (objects if obj.type == "object" else ztraces).append(obj.name)
        if not by_series:
            return
        # an object the open series still has is not built again while a
        # section is held: refused before anything is saved
        opened = by_series.get(self.series.jser_fp)
        if opened and partitionExisting(*opened, self.series)[0] and (
                self.refusedWhileHeld()):
            return
        self.mainwindow.saveAllData()
        for path, (objects, ztraces) in by_series.items():
            series = self.series if path == self.series.jser_fp else path
            if series is self.series:
                objects, ztraces, gone_objects, gone_ztraces = partitionExisting(
                    objects, ztraces, series
                )
                if gone_objects or gone_ztraces:
                    self.plt.removeFromScene(
                        gone_objects, gone_ztraces, series_fp=path, save_state=False
                    )
            self.plt.addToScene(objects, ztraces, series=series, save_state=False)

    def markStale(self, obj_names=None, ztrace_names=None):
        """Mark scene objects as stale after their 2D data was edited.

        Called by the table manager whenever objects/ztraces are modified in
        the field or through the lists. Marking is cheap; the meshes are only
        regenerated when the 3D window is next focused (or through
        Scene > Refresh edited objects).

            Params:
                obj_names (iterable): the names of the modified objects
                ztrace_names (iterable): the names of the modified ztraces
        """
        if self.is_closed:
            return
        if ztrace_names:
            # an object smoothed along an edited ztrace moves with it
            obj_names = [*(obj_names or []), *self.series.smoothedAlong(ztrace_names)]
        self.plt.objs.markStale(obj_names, ztrace_names, self.series.jser_fp)

    def markAllStale(self):
        """Mark every scene object from the current series as stale.

        Used for series-wide operations where the affected names are unknown.
        """
        if self.is_closed:
            return
        self.plt.objs.markAllStale(self.series.jser_fp)

    def refreshStale(self, *, quiet=False):
        """Regenerate the meshes of stale scene objects from the series data.

        No-op if nothing in the scene was edited. Regeneration keeps each
        scene object's color, opacity, and 3D transform; objects that no
        longer exist in the series (deleted or renamed) are removed from the
        scene.

        While a section is held, a refresh that would build an object builds
        nothing and every mark stays, for one once the section reads again.

            Params:
                quiet (bool): True to say nothing about a held section, for
                    the refresh each activation of the window starts
        """
        if self.is_closed:
            return
        # names alone cannot be checked against a series that is not open:
        # after a series switch, a stale object from the first series keeps
        # its mark until that series is open again
        series_fp = self.series.jser_fp
        obj_names, ztrace_names = self.plt.objs.popStale(series_fp)
        if not (obj_names or ztrace_names):
            return
        if partitionExisting(obj_names, ztrace_names, self.series)[0] and (
                self.refusedWhileHeld(quiet)):
            self.plt.objs.markStale(obj_names, ztrace_names, self.series.jser_fp)
            return

        # write in-memory field edits to the hidden series files: mesh
        # generation reads section data from disk
        try:
            self.mainwindow.saveAllData()
        except BaseException:
            # failed or interrupted, still stale: the next refresh finds them
            self.plt.objs.markStale(obj_names, ztrace_names, series_fp)
            raise

        obj_names, ztrace_names, gone_objs, gone_ztraces = partitionExisting(
            obj_names, ztrace_names, self.series
        )
        if gone_objs or gone_ztraces:
            self.plt.removeFromScene(gone_objs, gone_ztraces, save_state=False)

        if obj_names or ztrace_names:
            self.plt.addToScene(
                obj_names, ztrace_names, remove_first=True, save_state=False
            )

    def inScene(self, name : str, series_fp : str) -> bool:
        """Whether an object from a series is in this scene right now.

            Params:
                name (str): the name of the object
                series_fp (str): the filepath of the series holding the object
        """
        if self.is_closed:
            return False
        return self.plt.objs.search(name, "object", series_fp) is not None

    def updateObjectList(self, scene_objs):
        """Refresh the Object List's 3D column for scene objects that were
        just added or removed.

            Params:
                scene_objs (iterable): the SceneObjects that entered or left
        """
        names = [o.name for o in scene_objs if o.type == "object"]
        if not names:
            return
        field = getattr(self.mainwindow, "field", None)
        manager = getattr(field, "table_manager", None)
        if manager is not None:
            manager.updateSceneMarks(names)

    def closeEvent(self, event):
        in_scene = list(self.plt.objs.values())
        self.plt.close()
        if not self.is_closed:
            # Held for good, on purpose. A build, an Undo, Qt or a VTK timer
            # may still use the closed window, its plotter and its VTK
            # objects. They refer to each other in a circle, which Python
            # would free at a time of its own, perhaps in the thread that
            # builds the next meshes, and freeing VTK's window there can crash.
            # The meshes of the scene are gone by now (VPlotter.close).
            closed_windows.append(self)
        self.is_closed = True
        self.undo_states, self.redo_states = [], []
        self.container = None
        # closing empties the scene, so every mark in the list clears
        self.updateObjectList(in_scene)
        super().closeEvent(event)


class SceneObject():

    def __init__(self, msh : vedo.Mesh, series : Series, name : str, type : str, color : tuple, alpha : float):
        """Create the 3D scene object.
        
            Params:
                msh (vedo.Mesh): the mesh object
                series (Series): the series containing this object
                name (str): the name of the object
                type (str): object, ztrace, or scale_cube
                color (tuple): the color of the object
                alpha (float): the 0-1 transparency of the object
        """
        self.msh = msh
        self.series_fp = series.jser_fp
        self.name = name
        self.type = type
        self.color = color
        self.alpha = alpha
        self.id = None
        # set if the object is smoothed along a ztrace (Series.getZtraceSmoothing)
        self.shifts = None
        self.smoothing = ""
    
    def setID(self, new_id : str):
        """Set the ID of the scene object."""
        self.id = new_id
        self.msh.metadata["id"] = new_id
    
    def setColor(self, new_color : tuple):
        """Set the color of the object."""
        self.msh.color(new_color)
        self.color = new_color
    
    def setAlpha(self, new_alpha : float, series : Series = None):
        """Set the transparency of the object."""
        self.msh.alpha(new_alpha)
        self.alpha = new_alpha
        if self.type == "object" and series and self.series_fp == series.jser_fp:
            series.setAttr(self.name, "3D_opacity", new_alpha)
    
    @property
    def center(self):
        return self.msh.center_of_mass()
    
    def translate(self, dx=0, dy=0, dz=0):
        """Translate the mesh in space."""
        self.msh.shift(dx, dy, dz)
    
    def rotate(self, rx=0, ry=0, rz=0, c=None):
        """Rotate the mesh."""
        if c is None:
            c = self.msh.center_of_mass()
        if rx: self.msh.rotate_x(rx, around=c)
        if ry: self.msh.rotate_y(ry, around=c)
        if rz: self.msh.rotate_z(rz, around=c)
    
    @property
    def tform(self):
        fn = self.msh.transform.T.GetMatrix().GetElement
        m = [[fn(i, j) for j in range(4)] for i in range(4)]
        return m
    
    def clearTform(self):
        """Clear the transform for the object."""
        self.applyTform([
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 1, 0],
            [0, 0, 0, 1],
        ])
    
    def applyTform(self, tform : list, concatenate=False):
        """Apply a transform to the object.
        
            Params:
                tform (list): the transform
                concatenate (bool): True if transform should be multiplied with current transform
        """
        if not tform or (not concatenate and tform == self.tform):
            return

        # vedo 2025.x apply_transform() has no `concatenate` arg and composes onto
        # the current transform. All callers use concatenate=False (replace), so
        # apply the delta target @ inverse(current) to make the result == target.
        target = np.array(tform, dtype=float)
        if concatenate:
            delta = target
        else:
            delta = target @ np.linalg.inv(np.array(self.tform, dtype=float))
        self.msh.apply_transform(delta)
    
    def getSideLength(self):
        """Returns the side length of the object ONLY if it is of type scale_cube."""
        if self.type == "scale_cube":
            self.msh : vedo.Cube
            ## The cube is built with side 1 and only ever scaled uniformly,
            ## so its edge length is the scale factor of its own transform.
            ## Read from vedo's LinearTransform: since vedo 2024 a Mesh is no
            ## longer a vtkActor, so the old msh.GetScale() raised
            ## AttributeError on every Edit attributes of a scale cube.
            return float(self.msh.transform.get_scale()[0])
    
    def getExportDict(self):
        """Get the export dictionary describing the object."""
        return {
            "id": self.id,  # this is only used for states; IDs get rewritten when loading a scene
            "name": self.name,
            # "series_fp": self.series_fp,
            # "type": self.type,
            "color": self.color,
            "alpha": self.alpha,
            "tform": self.tform,
        }
    
    def setAttrs(self, attrs_dict : dict, series : Series = None):
        """Convenience function to set the color, alpha, and tform from a dict.
        
            Params:
                attrs_dict (dict): dict containing color, alpha, and tform keys
                series (Series): the current working series (NOT the series containing the object)
        """
        if "color" in attrs_dict: self.setColor(attrs_dict["color"])
        if "alpha" in attrs_dict: self.setAlpha(attrs_dict["alpha"], series)
        if "tform" in attrs_dict: self.applyTform(attrs_dict["tform"])
    
    @property
    def bounds(self):
        b = self.msh.bounds()
        return [(b[i], b[i+1]) for i in range(0, len(b), 2)]

    @property
    def obj_file_data(self):
        """Get vertices and faces formatted as Wavefront obj file."""

        pass
        

class SceneObjectList():

    def __init__(self):
        """Create the scene object list."""
        self.scene_objects = {}
        self.host_trees = {}
        # Per series path: physical section planes, for
        # the hover's section lookup once that series is no longer open
        self.section_maps = {}
        # IDs of scene objects whose 2D source data changed after their mesh
        # was generated (see markStale/popStale)
        self.stale_ids = set()
        self.keys = self.scene_objects.keys
        self.values = self.scene_objects.values
        self.items = self.scene_objects.items
    
    def __getitem__(self, i) -> SceneObject:
        """Called when this object is indexed."""
        if isinstance(i, vedo.Mesh) and i.metadata["id"]:
            i = i.metadata["id"][0]
        if type(i) is str and i in self.scene_objects:
            return self.scene_objects[i]
        else:
            return None
    
    def add(self, msh : vedo.Mesh, series : Series, name : str, type : str, color : tuple, alpha : float) -> SceneObject:
        """Add a scene object to the list.
        
            Params:
                msh (vedo.Mesh): the mesh object
                series (Series): the series containing this object
                name (str): the name of the object
                type (str): object, ztrace, or scale_cube
                color (tuple): the color of the object
                alpha (float): the 0-1 trasnparency of the mesh
        """
        scene_object = SceneObject(
            msh, 
            series, 
            name, 
            type, 
            color,
            alpha
        )
        new_id = generateID(existing_pool=self.scene_objects)
        scene_object.setID(new_id)
        self.scene_objects[new_id] = scene_object

        # add to the host tree
        if series.jser_fp not in self.host_trees:
            self.host_trees[series.jser_fp] = series.host_tree
        # refreshed on every add: the open series can gain or lose sections
        # while the scene is up (a Series-like without sections records none)
        sections = getattr(series, "sections", None)
        if sections is not None:
            self.section_maps[series.jser_fp] = series.getZValues()
        
        return scene_object
    
    def remove(self, item):
        """Remove an object from the list.
        
            Params:
                item: the item to remove from the list (either an ID, mesh object, or SceneObject)
        """
        remove_id = None
        if type(item) is str:
            remove_id = item
        elif isinstance(item, vedo.Mesh) and "id" in item.metdata:
            remove_id = item.metadata["id"][0]
        elif type(item) is SceneObject:
            remove_id = item.id
        
        if remove_id in self.scene_objects:
            del(self.scene_objects[remove_id])
        self.stale_ids.discard(remove_id)

    def moveSeries(self, old_fp : str, new_fp : str):
        """Point every scene object from one series path at another.

            Params:
                old_fp (str): the series path the objects hold now
                new_fp (str): the series path to give them
        """
        for scene_obj in self.values():
            if scene_obj.series_fp == old_fp:
                scene_obj.series_fp = new_fp
        if old_fp in self.host_trees:
            self.host_trees[new_fp] = self.host_trees.pop(old_fp)
        if old_fp in self.section_maps:
            self.section_maps[new_fp] = self.section_maps.pop(old_fp)

    def keepHostTree(self, series : Series):
        """Keep a series' host tree as it is now, for its objects to read once
        it is no longer open.

        A series undo or redo replaces series.host_tree with a stored copy, so
        the tree kept at add time can be one the series no longer uses. The
        tree is in memory and a closed series' working folder is not read.
        The scene keeps a copy with no series, so a later change to the
        series' tree does not reach it and the series is not kept alive.

            Params:
                series (Series): the series leaving the main window
        """
        if series.jser_fp in self.host_trees:
            self.host_trees[series.jser_fp] = HostTree(
                series.host_tree.getDict(), None
            )

    def markStale(self, obj_names=None, ztrace_names=None, series_fp=None):
        """Mark scene objects as stale: their 2D data changed after their mesh
        was generated, so the mesh no longer reflects the series.

            Params:
                obj_names (iterable): the names of the modified objects
                ztrace_names (iterable): the names of the modified ztraces
                series_fp (str): the filepath of the series the names belong to
        """
        for type_str, names in (("object", obj_names), ("ztrace", ztrace_names)):
            if not names:
                continue
            for name in names:
                scene_obj = self.search(name, type_str, series_fp)
                if scene_obj:
                    self.stale_ids.add(scene_obj.id)

    def markAllStale(self, series_fp=None):
        """Mark every object and ztrace from a series as stale.

        Used for series-wide operations (alignment changes, imports, series
        undo) where the affected object names are not known individually.

            Params:
                series_fp (str): the filepath of the modified series
        """
        for scene_obj in self.values():
            if scene_obj.type in ("object", "ztrace") and scene_obj.series_fp == series_fp:
                self.stale_ids.add(scene_obj.id)

    def popStale(self, series_fp=None):
        """Return the names of the stale scene objects and clear their marks.

            Params:
                series_fp (str): only pop objects from this series; the
                    others keep their mark. None pops every stale object.
            Returns:
                obj_names (list): the names of the stale objects
                ztrace_names (list): the names of the stale ztraces
        """
        obj_names, ztrace_names = [], []
        kept = set()
        for obj_id in self.stale_ids:
            scene_obj = self[obj_id]
            if scene_obj is None:  # no longer in the scene
                continue
            if series_fp is not None and scene_obj.series_fp != series_fp:
                kept.add(obj_id)
                continue
            if scene_obj.type == "object":
                obj_names.append(scene_obj.name)
            elif scene_obj.type == "ztrace":
                ztrace_names.append(scene_obj.name)
        self.stale_ids.intersection_update(kept)
        return obj_names, ztrace_names

    def getExportDict(self):
        """Get the export dictionary describing the scene."""
        export_dict = {"scale_cubes": [], "series_fps": {}}
        export_series = export_dict["series_fps"]
        # organize dictionary by series_fps and then objects and ztraces
        for o in self.values():
            o : SceneObject
            if o.type in ("object", "ztrace"):
                fp = o.series_fp
                if fp not in export_series:
                    export_series[fp] = {
                        "objects": [], 
                        "ztraces": [],
                    }
                export_series[fp][f"{o.type}s"].append(o.getExportDict())
            else:
                export_dict["scale_cubes"].append(o.getExportDict())
        return export_dict
    
    def getType(self, type_str : str):
        """Return all of a certain type of object.
        
            Params:
                type_str (str): object, ztrace, or scale_cube
        """
        objs = []
        for scene_obj in self.scene_objects.values():
            if scene_obj.type == type_str:
                objs.append(scene_obj)
        return objs
    
    def search(self, name : str, type_str : str, series_fp : str):
        """Search for a specific object/ztrace in the scene.
        
            Params:
                name (str): the name of the object
                type_str (str): object or ztrace
                series_fp (str): the filepahth for the series containing the object/ztrace
        """
        for obj in self.values():
            if (
                obj.name == name and
                obj.type == type_str and
                obj.series_fp == series_fp
            ): return obj
    
    def getHostGroup(self, scene_obj : SceneObject, series : Series = None):
        """Get the host group for an object.
        
            Params:
                scene_obj (SceneObject): the scene object
                series (Series): the series open in the main window. Its own
                    objects read its host tree at the time of the call; a
                    series undo or redo replaces that tree, so the one kept
                    at add time can be out of date. Objects from any other
                    series read the tree kept for it (keepHostTree).
        """
        if not scene_obj.type == "object":
            return
        
        if series is not None and scene_obj.series_fp == series.jser_fp:
            host_tree = series.host_tree
        else:
            host_tree = self.host_trees[scene_obj.series_fp]
        names = host_tree.getHostGroup(
            scene_obj.name,
            [o.name for o in self.getType("object")]
        )
        host_group = [scene_obj]
        for name in names:
            so = self.search(name, "object", scene_obj.series_fp)
            if so and so not in host_group:
                host_group.append(so)
        
        return host_group

    def exportAsObjs(self, export_dir):
        """Export scene objects as obj and mtl files.

            Returns:
                (list): the obj files written, each with its mtl beside it
                (list): the names of the objects that could not be written
        """

        obj_files = []
        failed = []
        used = set()  # casefolded, for case-insensitive file systems

        for _, obj in self.scene_objects.items():

            try:

                label = f"_{obj.smoothing}" if obj.smoothing else ""
                obj_name = mesh_export_name(obj.name + label, used)
                obj_fp = export_dir / f"{obj_name}.obj"
                mtl_fp = obj_fp.with_suffix(".mtl")

                ## Write obj file

                tm_mesh = convert_vedo_to_tm(obj)
                tm_mesh.export(str(obj_fp))

                ## Add obj meta data
                obj_lines = obj_fp.read_text().strip()
                obj_lines = obj_lines.split("\n")

                obj_lines.insert(1, f"mtllib {mtl_fp.name}")
                obj_lines.insert(2, f"o {obj_name}")
                obj_lines.insert(3, f"usemtl {obj_name}")

                with obj_fp.open("w") as f:
                    
                    for line in obj_lines:
                        f.write(line + "\n")

                ## Write mtl file

                mtl_txt = return_mesh_mtl(obj, obj_name)
                
                with mtl_fp.open("w") as mtl:
                    mtl.write(mtl_txt)

                # only once both files exist, so the scene never lists an
                # obj whose mtl is missing
                obj_files.append(obj_fp)

            except Exception as e:

                print(f"An exception occurred while exporting {obj.name} from the 3D scene:")
                print(e)

                failed.append(obj.name)
                
                continue
                
        return obj_files, failed
    

class State3D():

    def __init__(self, attrs):
        """Create the 3D state.
        
            Params:
                attrs (dict): the dictionary of objects/attributes (exactly what is exported when saving a scene)
        """
        self.attrs = attrs


possible_chars = (
    [chr(n) for n in range(65, 91)] +
    [chr(n) for n in range(97, 123)] +
    [chr(n) for n in range(48, 58)]
)


def generateID(existing_pool=None):
    """Generate an ID for a flag.
    
        Params:
            existing_pool: the existing pool of IDs
    """
    id = ""
    for _ in range(6): id += random.choice(possible_chars)
    if existing_pool and id in existing_pool:
        return generateID(existing_pool)
    else:
        return id


def partitionExisting(obj_names, ztrace_names, series):
    """Split scene object names into those still in the series and those gone.

        Params:
            obj_names (list): the object names to check
            ztrace_names (list): the ztrace names to check
            series (Series): the series to check against
        Returns:
            kept_objs, kept_ztraces, gone_objs, gone_ztraces (lists)
    """
    kept_objs = [n for n in obj_names if n in series.data["objects"]]
    gone_objs = [n for n in obj_names if n not in series.data["objects"]]
    kept_ztraces = [n for n in ztrace_names if n in series.ztraces]
    gone_ztraces = [n for n in ztrace_names if n not in series.ztraces]
    return kept_objs, kept_ztraces, gone_objs, gone_ztraces


def combineBounds(bounds, new_bounds):
    combined = []
    for ((min1, max1), (min2, max2)) in zip(bounds, new_bounds):
        combined.append(
            (min(min1, min2), max(max1, max2))
        )
    return combined


sc_help_message = """To move the scale cube, left-click on it to select it.

Move the scale cube in XY using the arrow keys (Up/Down/Left/Right).

Move the scale cube in Z using Ctrl+Up/Down."""


def distance(pt1 : tuple, pt2 : tuple):
    """Calculate the distance between two points."""
    s = 0
    for n1, n2 in zip(pt1, pt2):
        s += (n2 - n1)**2
    return s ** (1/2)


def avgPt(pts : list):
    """Get the average of a set of points."""
    sums = [0] * len(pts[0])
    for pt in pts:
        for i, n in enumerate(pt):
            sums[i] += n
    avg = [0] * len(sums)
    for i, n in enumerate(sums):
        avg[i] = n / len(pts)
    return avg


def getShift(mat):
    return (mat[0, 3], mat[1, 3], mat[2, 3])


def getZYXRot(mat):
    R = mat[:3, :3]

    # Check if the matrix is a valid rotation matrix
    if not np.allclose(np.dot(mat, R.T), np.eye(3)) or not np.isclose(np.linalg.det(R), 1.0):
        raise ValueError("Input matrix is not a valid rotation matrix")

    # Extract the elements from the rotation matrix
    r11, r12, r13 = R[0, 0], R[0, 1], R[0, 2]
    r21, r22, r23 = R[1, 0], R[1, 1], R[1, 2]
    r31, r32, r33 = R[2, 0], R[2, 1], R[2, 2]

    # Compute the Euler angles
    theta_y = np.arcsin(-r31)
    theta_x = np.arctan2(r32, r33)
    theta_z = np.arctan2(r21, r11)

    return theta_x, theta_y, theta_z
