import os
import sys
import re
import time
import webbrowser
from datetime import datetime
import json
import subprocess
import tempfile
import threading
import shutil
from typing import List, Union
from pathlib import Path

from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QInputDialog, 
    QApplication,
    QMessageBox,
    QMenu
)

from PySide6.QtGui import (
    QKeySequence,
    QShortcut,
    QPixmap,
    QAction,
    QImage,
    QPainter,
    QRegion
)

from PySide6.QtCore import (
    Qt,
    QPoint,
    QSettings
)

from .field_widget import FieldWidget

from PyReconstruct.modules.gui.palette import (
    MousePalette,
    ZarrPalette
)

from PyReconstruct.modules.gui.dialog import (
    AlignmentDialog,
    GridDialog,
    CreateZarrDialog,
    TrainDialog,
    SegmentDialog,
    PredictDialog,
    QuickDialog,
    FileDialog,
    AllOptionsDialog,
    BCProfilesDialog,
    BackupDialog,
    ShortcutsDialog,
    BackupCommentDialog,
    ImportSeriesDialog,
    ImportAlignmentsDialog,
    MalformedContoursDialog,
    PixelDustDialog,
    DuplicateTracesDialog,
    MatchImageNamesDialog,
    CropZarrDialog,
)

from PyReconstruct.modules.gui.popup import (
    TextWidget,
    AboutWidget
)
# CustomPlotter (3D viewer) is imported lazily where it's used in main_window;
# it pulls vedo/vtk/matplotlib and is not needed at startup.

from PyReconstruct.modules.gui.utils import (
    applySeriesShortcut,
    populateMenuBar,
    clearMenuBar,
    populateMenu,
    user_is_present,
    notify,
    notifyConfirm,
    saveNotify,
    unsavedNotify,
    linkedUndoNotify,
    viewOffImageNotify,
    setMainWindow,
    noUndoWarning,
    checkMag,
    importHistoryWarning,
    getUserColsMenu,
    getAlignmentsMenu,
    getOpenRecentMenu,
    customExcepthook,
    get_screen_info,
    get_welcome_setup,
    get_center_pixel,
    bc_profile_label,
    ordered_bc_profiles,
    BC_BASE_LABEL,
    BC_UNIFORM_PROFILE,
    getProgbar
)

from PyReconstruct.modules.backend.func import determine_cpus, zarr_worker_count

from PyReconstruct.modules.backend.threading import ThreadPool

from PyReconstruct.modules.backend.updater import (
    install_kind,
    REINSTALL_KINDS,
    check_for_update,
    check_for_reinstall,
    pinned_channel,
    download_asset,
    fetch_checksum,
    launch_installer,
    UpdateCancelled,
)

from PyReconstruct.modules.gui.table import (
    HistoryTableWidget,
    CopyTableWidget,
    ObjectTableWidget
)

from PyReconstruct.modules.backend.func import (
    xmlToJSON,
    jsonToXML,
    xmlExportFiles,
    importTransforms,
    importSwiftTransforms
)
from PyReconstruct.modules.backend.func.import_transforms import (
    AlignmentExistsError, TransformImportError,
)
from PyReconstruct.modules.backend.func.import_swift_transforms import (
    read_swift_project,
    swift_scales,
)

from PyReconstruct.modules.backend.view import (
    optimizeSeriesBC,
    makeUniformProfile,
)

from PyReconstruct.modules.backend.autoseg import (
    zarrToNewSeries,
    labelsToObjects,
    ZarrRefused,
)

# 3D mesh export (export3DObjects/export3DData) pulls trimesh + networkx; it is
# imported lazily in the main_window methods that perform the export.

from PyReconstruct.modules.backend.imports import (
    modules_available,
    Roi
)

from PyReconstruct.modules.backend.exports.roi_export import RoiExporter

from PyReconstruct.modules.backend.remote import (
    download_vol_as_tifs
)

from PyReconstruct.modules.datatypes import (
    Series,
    Trace,
    Transform,
    Flag,
    LogSet
)

from PyReconstruct.modules.constants import (
    welcome_series_dir,
    assets_dir,
    img_dir,
    icon_path,
    kh_web,
    kh_wiki,
    kh_atlas,
    gh_repo,
    gh_issues,
    gh_bug_form,
    gh_feature_form,
    developers_mailto_str,
    repo_info,
    repo_string,
    kharris2015,
    script_launch_prefix,
    is_frozen,
)

from PyReconstruct.assets.scripts.projects import (
    randomize_project,
    derandomize_project,
    RandomizeError,
    DerandomizeError,
)

from .menubar import return_menubar

from .context_menu_list import (
    get_field_menu_list,
    get_label_menu_list,
    disable_unavailable_export_formats,
    sync_restore_visibility_action,
)
