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


def adjustPixelsToStats(image, desired_mean, desired_std, ignore_black=False):
    """Find the brightness and contrast that render an image closest to a mean and standard deviation.

    Every whole-number pair from -100 to 100 is scored on the image's histogram
    with the lookup tables above, and the closest one wins.

    Params:
        image (array): image as numpy array
        desired_mean (float): The target mean for the adjusted pixels.
        desired_std (float): The target standard deviation for the adjusted pixels.
        ignore_black (bool): leave level-0 pixels out of the statistics, for
            images whose black is where there is no image, not tissue

    Returns:
        brightness (int): The brightness setting (-100 to 100), None when the
            image is empty or all black (a window with no image in it).
        contrast (int): The contrast setting (-100 to 100), 0 for a flat image,
            None along with brightness.
    """
    counts = _levelCounts(image)
    if counts.sum() == 0 or counts[0] == counts.sum():
        return None, None
    if ignore_black:
        counts[0] = 0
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


def renderedStats(image, brightness : int, contrast : int, ignore_black=False):
    """Return the mean and standard deviation of an image as drawn at a setting.

        Params:
            image (array): 8-bit gray levels
            brightness (int): the brightness setting (-100 to 100)
            contrast (int): the contrast setting (-100 to 100)
            ignore_black (bool): leave level-0 pixels out, as adjustPixelsToStats does
        Returns:
            (float, float): the mean and standard deviation, or None for an
                empty or all-black image (adjustPixelsToStats skips those too)
    """
    flat = np.asarray(image, dtype=np.uint8).ravel()
    counts = np.zeros(256, dtype=np.intp)
    for start in range(0, flat.size, _CHUNK):
        counts += np.bincount(flat[start:start + _CHUNK], minlength=256)
    if flat.size == 0 or counts[0] == flat.size:
        return None
    if ignore_black:
        counts[0] = 0
    weights = counts / counts.sum()
    curve = applyContrastAndBrightness(np.arange(256), brightness, contrast)
    mean = float((curve * weights).sum())
    var = float((curve * curve * weights).sum()) - mean ** 2
    return mean, float(np.sqrt(max(var, 0)))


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
    scales = section.zarr_scales  # None unless the images are in a zarr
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


def uniformSeriesBC(series : Series, profile="uniform", section_nums=None, log_event=True):
    """Write a brightness/contrast profile that renders every section at the series median.

    Each section's image gives the mean and standard deviation of its non-black
    pixels, and their medians over the sections are the target. Each section
    gets the whole-number brightness and contrast that render it closest to
    them, found as in adjustPixelsToStats. Every section gets the profile, so
    the series can switch to it; this does not switch.

    A blank section, whose 5th to 95th percentile range is under a quarter of
    the median range (a near-white or near-black image), is left out of the
    medians. It keeps the values of the displayed profile, and so does a
    section outside section_nums or without a readable image.

        Params:
            series (Series): the series
            profile (str): the profile to write, made if missing, replaced if present
            section_nums (list): the sections to match (None for every section)
            log_event (bool): True if the event should be logged
        Returns:
            (list): the section numbers that kept their values
    """
    sources = {}
    for snum, section in series.enumerateSections(
        message="Finding section images...", section_numbers=section_nums
    ):
        source = _imageSource(section)
        if source is not None:
            sources[snum] = source
    # a TIFF decodes at full size before it shrinks, so 4 reads at a time bound the memory
    with ThreadPoolExecutor(4) as pool:
        found = dict(zip(sources, pool.map(_levelsWithoutBlack, sources.values())))
    counts = {snum: c for snum, c in found.items() if c is not None and c.sum()}

    levels = np.arange(256)
    stats = {}
    for snum, c in counts.items():
        w = c / c.sum()
        mean = (w * levels).sum()
        std = np.sqrt(max((w * levels ** 2).sum() - mean ** 2, 0))
        cdf = np.cumsum(w)
        stats[snum] = mean, std, np.searchsorted(cdf, 0.95) - np.searchsorted(cdf, 0.05)
    settings = {}
    if stats:
        spread = np.median([r for _, _, r in stats.values()])
        matched = {snum: st for snum, st in stats.items() if st[2] >= spread / 4}
        target_mean = np.median([m for m, _, _ in matched.values()])
        target_std = np.median([s for _, s, _ in matched.values()])
        settings = {snum: _closestSetting(counts[snum], target_mean, target_std) for snum in matched}

    for snum, section in series.enumerateSections(
        message="Writing brightness/contrast profile...", writes_after=True
    ):
        section.bc_profiles[profile] = settings.get(snum, (section.brightness, section.contrast))
        section.save()
    if log_event:
        series.addLog(None, None, f"Create brightness/contrast profile {profile} matched across sections")
    series.save()

    return sorted(set(series.sections) - set(settings))



# The profile key that files store for the baseline, shown as "original".
BASE_PROFILE = "default"
UNIFORM_PROFILE = "uniform"


def uniformTarget(series : Series, reference_nums, base=BASE_PROFILE):
    """Return the mean and spread the reference sections show under a profile.

    Each reference section's whole image is measured as it is drawn with that
    section's values in the base profile, and the means and standard
    deviations are averaged, one vote per section. Level-0 pixels are left
    out: black is where a section has no image (outside a crop, past the
    edge of a montage), and counting it made the target depend on how much
    of each image is empty.

        Params:
            series (Series): the series
            reference_nums (list): the reference section numbers
            base (str): the profile whose values the references are seen with
        Returns:
            (float, float): the target mean and standard deviation, or None
                when no reference section has an image
    """
    stats = []
    for snum in reference_nums:
        if snum not in series.sections:
            continue
        section = series.loadSection(snum)
        image = sectionImage(section)
        if image is None:
            continue
        b, c = section.bc_profiles.get(base, (0, 0))
        measured = renderedStats(image, b, c, ignore_black=True)
        if measured is not None:
            stats.append(measured)
    if not stats:
        return None
    means, stds = zip(*stats)
    return float(np.mean(means)), float(np.mean(stds))


def makeUniformProfile(series : Series, reference_nums, name=UNIFORM_PROFILE, base=BASE_PROFILE, series_states=None):
    """Fill a profile so every section is drawn like the reference sections.

    Every section with an image is optimized to the references' mean and
    spread (uniformTarget) in that profile, its black pixels left out as they
    are there. A section with no image, or an all-black one, gets its base
    values. A run replaces the profile's values on every section. Each section
    is handled on its own, so sections that disagree about their other
    profiles are left as they are. The series is left showing the profile.
    The images themselves are not changed.

    With series_states it is one undo step: every section's profiles are
    recorded first, so Edit > Undo takes the whole run back, profile pointer
    included, and an older undo cannot reach past it to erase the result.

        Params:
            series (Series): the series
            reference_nums (list): the reference section numbers
            name (str): the profile to fill
            base (str): the profile the references are measured in
            series_states (SeriesStates): the series undo states from the GUI
        Returns:
            (float, float): the target mean and standard deviation, or None,
                changing nothing, when no reference section has an image
    """
    target = uniformTarget(series, reference_nums, base)
    if target is None:
        return None
    # breakable=False and the series step: as in Series.modifyBCProfiles,
    # every section gains the profile in one all-or-nothing pass, and a .jser
    # save part-way would write sections that disagree about which exist
    with series.seriesStep(
        "in the middle of making the uniform brightness/contrast profile"
    ):
        for snum, section in series.enumerateSections(
            message="Making the uniform profile...",
            series_states=series_states,
            breakable=False,
            writes_after=True,
        ):
            profiles = dict(section.bc_profiles)
            if series_states is not None:
                series_states.recordBCProfiles(snum, profiles)
            values = tuple(profiles.get(base, (0, 0)))
            image = sectionImage(section)
            if image is not None:
                b, c = adjustPixelsToStats(
                    image, target[0], target[1], ignore_black=True
                )
                if b is not None:
                    values = (b, c)
            profiles[name] = values
            section.bc_profiles = profiles
            section.save()
    series.bc_profile = name
    listed = ", ".join(str(n) for n in sorted(reference_nums))
    series.addLog(
        None, None,
        f"Make brightness/contrast profile {name} from sections {listed}",
    )
    return target
