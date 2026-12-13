import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import cv2
import zarr
import numpy as np
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage, QPolygon

from PyReconstruct.modules.datatypes import Series, Section
from .image_layer import ImageLayer
from .section_layer import SectionLayer

# Brightness and contrast are whole numbers from -100 to 100 (the field clamps
# them there). ImageLayer paints brightness as a white or black blend and then
# contrast as Overlay passes of the image onto itself or a gray blend, all in
# QPainter's 8-bit integer arithmetic. Every step acts on each pixel by its
# level alone, so a strip of the 256 levels painted once per setting gives
# lookup tables that match the render exactly, rounding included.
SETTINGS = np.arange(-100, 101)
_tables = None
# pixels counted per bincount call (a 32 MB working copy)
_CHUNK = 1 << 22


def _paintStrip(brightness, contrast):
    """Paint the 256 levels with ImageLayer's own brightness and contrast code."""
    levels = np.arange(256, dtype=np.uint8).reshape(1, 256).copy()
    gray = QImage(levels.data, 256, 1, 256, QImage.Format.Format_Grayscale8)
    strip = gray.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    # the polygon reaches past the strip so its outline never lands on it
    layer = SimpleNamespace(
        section=SimpleNamespace(brightness=brightness, contrast=contrast),
        bc_poly=QPolygon([QPoint(-4, -4), QPoint(-4, 5), QPoint(260, 5), QPoint(260, -4)]),
    )
    ImageLayer._drawBrightness(layer, strip)
    ImageLayer._drawContrast(layer, strip)
    rgba = strip.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(rgba.constBits(), np.uint8, rgba.sizeInBytes())[:1024:4].copy()


def _lookupTables():
    """Return the brightness and contrast tables, one row of 256 levels per setting."""
    global _tables
    if _tables is None:
        bright = np.array([_paintStrip(int(b), 0) for b in SETTINGS])
        contrast = np.array([_paintStrip(0, int(c)) for c in SETTINGS])
        _tables = bright, contrast
    return _tables


def applyContrastAndBrightness(levels, brightness : int, contrast : int):
    """Return levels (0-255) as ImageLayer renders them with this brightness and contrast.

        Params:
            levels (array): pixel values from 0 to 255
            brightness (int): the brightness setting (-100 to 100)
            contrast (int): the contrast setting (-100 to 100)
    """
    bright, contrast_table = _lookupTables()
    curve = contrast_table[contrast + 100][bright[brightness + 100]]
    pixels = np.clip(np.rint(np.asarray(levels, dtype=np.float64)), 0, 255)
    return curve[pixels.astype(np.intp)].astype(np.float64)


def adjustPixelsToStats(image, desired_mean, desired_std):
    """Find the brightness and contrast that render an image closest to a mean and standard deviation.

    Every whole-number pair from -100 to 100 is scored on the image's histogram
    with the lookup tables above, and the closest one wins.

    Params:
        image (array): image as numpy array
        desired_mean (float): The target mean for the adjusted pixels.
        desired_std (float): The target standard deviation for the adjusted pixels.

    Returns:
        brightness (int): The brightness setting (-100 to 100), None when the
            image is empty or all black (a window with no image in it).
        contrast (int): The contrast setting (-100 to 100), 0 for a flat image,
            None along with brightness.
    """
    counts = _levelCounts(image)
    if counts.sum() == 0 or counts[0] == counts.sum():
        return None, None
    return _closestSetting(counts, desired_mean, desired_std)


def _levelCounts(image):
    """Return how many pixels of an image sit at each of the 256 levels."""
    image = np.asarray(image)
    if image.dtype == np.uint8:
        # count the levels straight from the image, a slice at a time:
        # bincount works on a 64-bit copy of what it gets, and a float copy
        # of a 16384 x 16384 section takes 2 GB and most of the time
        flat = image.ravel()
        counts = np.zeros(256, dtype=np.intp)
        for start in range(0, flat.size, _CHUNK):
            counts += np.bincount(flat[start:start + _CHUNK], minlength=256)
        return counts
    pixels = np.clip(np.rint(image.astype(np.float64)), 0, 255)
    return np.bincount(pixels.astype(np.intp).ravel(), minlength=256)


def _closestSetting(counts, desired_mean, desired_std):
    """Return the whole-number brightness and contrast that render these level counts closest to a mean and std."""
    weights = counts / counts.sum()

    def score(curves):
        # a plain weighted sum, not a matrix product: on a busy machine the
        # threaded matrix product took about 20 ms a call, this takes 0.1 ms
        mean = (curves * weights).sum(axis=1)
        var = (curves * curves * weights).sum(axis=1) - mean ** 2
        std = np.sqrt(np.maximum(var, 0))
        return (mean - desired_mean) ** 2 + (std - desired_std) ** 2

    bright, contrast_table = _lookupTables()
    bright = bright.astype(np.intp)
    # a flat image has no spread for contrast to act on
    if np.count_nonzero(counts) == 1:
        return int(SETTINGS[np.argmin(score(bright.astype(np.float64)))]), 0

    best = (np.inf, 0, 0)
    for c, table in zip(SETTINGS, contrast_table.astype(np.float64)):
        # one row per brightness setting, brightness first and then contrast
        errors = score(table[bright])
        i = int(np.argmin(errors))
        if errors[i] < best[0]:
            best = (errors[i], int(SETTINGS[i]), int(c))

    return best[1], best[2]


def _displayLevels(image):
    """Return a zarr image at the levels Qt displays: 16-bit gray at 8 bits, other images as they are."""
    if image.dtype.kind == "u" and image.dtype.itemsize == 2:
        image = np.ascontiguousarray(image, dtype=np.uint16)
        height, width = image.shape
        gray = QImage(
            image.data, width, height, image.strides[0],
            QImage.Format.Format_Grayscale16,
        ).convertToFormat(QImage.Format.Format_Grayscale8)
        image = np.frombuffer(
            gray.constBits(), np.uint8, gray.sizeInBytes()
        ).reshape(height, gray.bytesPerLine())[:, :width].copy()
    return image

def sectionImage(section : Section, lowest_res=True):
    """Return a section's whole image as 8-bit gray levels, or None without one.

        Params:
            section (Section): the section whose image to read
            lowest_res (bool): read the smallest scale of a zarr image
    """
    scales = section.zarr_scales  # None unless the images are in a zarr
    if scales == []:  # no scale of this image has a .zarray
        return None
    fp = section.src_fp
    if scales is None and not (os.path.isfile(fp) or os.path.isdir(fp)):
        return None
    try:
        if os.path.isfile(fp):
            image = cv2.imread(fp, cv2.IMREAD_GRAYSCALE)
        else:  # get the smallest image if using a zarr
            scale = max(scales) if lowest_res else min(scales)
            # scale_N/<name>, or <name> at the root of a flat zarr
            fp = os.path.join(
                section.series.src_dir,
                section.zarrPath(scale)
            )
            image = _displayLevels(zarr.open(fp, "r")[:])
        cv2.resize(image, (1024, 1024))
    except:
        print(f"Image at {fp} is corrupt. Skipping...")
        return None
    return image


def optimizeSectionBC(section : Section, desired_mean=128, desired_std=60, window=None, lowest_res=True):
    """Optimize the brightness and contrast of the image for a single section.
    
        Params:
            section (Section): the section to optimize the brightness and contrast for
            desired_mean (int): the desired pixel average
            desired_std (float): the desired pixel standard deviation
            window (list): the x, y, w, h window (None if using full images)
    """
    # get the image array
    if window is None:
        image = sectionImage(section, lowest_res)
        if image is None:
            return
    else:
        # make sure the image exists
        scales = section.zarr_scales
        if scales == []:
            return
        fp = section.src_fp
        if scales is None and not (os.path.isfile(fp) or os.path.isdir(fp)):
            return
        slayer = SectionLayer(section, section.series)
        pixmap_dim = round(window[2] / section.mag), round(window[3] / section.mag)
        b, c = section.brightness, section.contrast
        section.brightness, section.contrast = 0, 0  # reset the brightness and contrast
        image = slayer.generateImageArray(pixmap_dim, window, get_crop_only=True)
        section.brightness, section.contrast = b, c

    # get desired brightness and contrast
    new_brightness, new_contrast = adjustPixelsToStats(
        image,
        desired_mean,
        desired_std
    )
    if new_brightness is not None:
        section.brightness = new_brightness
    if new_contrast is not None:
        section.contrast = new_contrast
    
def optimizeSeriesBC(series : Series, desired_mean=128, desired_std=60, section_nums=None, window=None):
    """Optimize the brightness and contrast of the images for a series.
    
        Params:
            series (Series): the series to optimize the brightness and contrast for
            desired_mean (int): the desired pixel average
            desired_std (float): the desired pixel standard deviation
            section_nums (list): the section numbers to optimize (None for every section)
            window (list): the x, y, w, h window (None if using full images)
    """
    for snum, section in series.enumerateSections():
        if section_nums is None or snum in section_nums:
            optimizeSectionBC(section, desired_mean, desired_std, window)
            section.save()


def _imageSource(section : Section):
    """Return where to read a section's whole image: (path, True) for its coarsest zarr scale,
    (path, False) for an image file, None when it has no image."""
    try:
        scales = section.zarr_scales  # None unless the images are in a zarr
    except OSError:  # the zarr folder is missing
        return None
    if scales is not None:
        if not scales:
            return None
        return os.path.join(section.series.src_dir, section.zarrPath(max(scales))), True
    fp = section.src_fp
    return (fp, False) if os.path.isfile(fp) else None


def _levelsWithoutBlack(source):
    """Return the level counts of a whole image with black left out (canvas outside the scan), None if unreadable."""
    path, in_zarr = source
    try:
        if in_zarr:
            image = _displayLevels(zarr.open(path, "r")[:])
        else:
            # EM contrast lives in structures wider than 8 pixels, so 1/8 size keeps the spread
            image = cv2.imread(path, cv2.IMREAD_REDUCED_GRAYSCALE_8)
    except Exception:
        image = None
    if image is None:
        print(f"Image at {path} is corrupt. Skipping...")
        return None
    counts = _levelCounts(image)
    counts[0] = 0
    return counts


def uniformSeriesBC(series : Series, profile="uniform", section_nums=None, log_event=True, series_states=None, switch=False):
    """Write a brightness/contrast profile that renders every section at the series median.

    Each section's image gives the mean and standard deviation of its non-black
    pixels, and their medians over the sections are the target. Each section
    gets the whole-number brightness and contrast that render it closest to
    them, found as in adjustPixelsToStats. Every section gets the profile, so
    the series can switch to it. Each section is written on its own, so
    sections that disagree about their other profiles keep them.

    A blank section, whose 5th to 95th percentile range is under a quarter of
    the median range (a near-white or near-black image), is left out of the
    medians. It keeps the values of the displayed profile, and so does a
    section outside section_nums or without a readable image.

    With series_states it is one undo step: on each section where the run
    adds the profile or changes its values, the values from before are
    recorded, with whether the profile existed, so Edit > Undo takes the
    whole run back, the displayed profile included, and an older undo cannot
    reach past it to erase it. A section whose profile already held the
    result is not recorded, and neither are other profiles, so a later
    change in one of them stays.

        Params:
            series (Series): the series
            profile (str): the profile to write, made if missing, replaced if present
            section_nums (list): the sections to match (None for every section)
            log_event (bool): True if the event should be logged
            series_states (SeriesStates): the series undo states from the GUI
            switch (bool): True to display the profile afterwards
        Returns:
            (list): the section numbers that kept their values, or None,
                changing nothing, when no section had an image to match
                (none readable, or all of them blank)
    """
    sources = {}
    for snum, section in series.enumerateSections(
        message="Finding section images...", section_numbers=section_nums
    ):
        source = _imageSource(section)
        if source is not None:
            sources[snum] = source
    # the progress updates below run the event loop, where a save, close or
    # open of the series could start; the series step makes those wait
    with series.seriesStep("in the middle of matching brightness/contrast across sections"):
        # the reads and the scoring report progress per section, so the window
        # keeps drawing and shows how far it got
        reporter = series._progressReporterFactory()(text="Matching section images...", cancel=False)
        try:
            # a TIFF decodes at full size before it shrinks, so 4 reads at a time bound the memory
            found = {}
            with ThreadPoolExecutor(4) as pool:
                futures = {snum: pool.submit(_levelsWithoutBlack, src) for snum, src in sources.items()}
                for i, (snum, future) in enumerate(futures.items()):
                    found[snum] = future.result()
                    reporter.set_progress((i + 1) / len(futures) * 50)
            counts = {snum: c for snum, c in found.items() if c is not None and c.sum()}

            levels = np.arange(256)
            stats = {}
            for snum, c in counts.items():
                w = c / c.sum()
                mean = (w * levels).sum()
                std = np.sqrt(max((w * levels ** 2).sum() - mean ** 2, 0))
                cdf = np.cumsum(w)
                stats[snum] = mean, std, np.searchsorted(cdf, 0.95) - np.searchsorted(cdf, 0.05)
            spread = np.median([r for _, _, r in stats.values()]) if stats else 0
            # a flat image (no range at all) is blank even when the median range is 0
            matched = {snum: st for snum, st in stats.items() if st[2] > 0 and st[2] >= spread / 4}
            if not matched:
                return None
            target_mean = np.median([m for m, _, _ in matched.values()])
            target_std = np.median([s for _, s, _ in matched.values()])
            settings = {}
            for i, snum in enumerate(matched):
                settings[snum] = _closestSetting(counts[snum], target_mean, target_std)
                reporter.set_progress(50 + (i + 1) / len(matched) * 50)
        finally:
            reporter.finish()

    # breakable=False and the series step: as in Series.modifyBCProfiles,
    # every section gains the profile in one all-or-nothing pass, and a .jser
    # save part-way would write sections that disagree about which exist
    with series.seriesStep("in the middle of matching brightness/contrast across sections"):
        for snum, section in series.enumerateSections(
            message="Writing brightness/contrast profile...",
            series_states=series_states,
            breakable=False,
            writes_after=True,
        ):
            before = section.bc_profiles
            profiles = dict(before)
            profiles[profile] = settings.get(snum, (section.brightness, section.contrast))
            if series_states is not None:
                series_states.recordBCProfiles(snum, before, profiles)
            section.bc_profiles = profiles
            section.save()
    if switch:
        series.bc_profile = profile
    if log_event:
        series.addLog(None, None, f"Create brightness/contrast profile {profile} matched across sections")
    series.save()

    return sorted(set(series.sections) - set(settings))
