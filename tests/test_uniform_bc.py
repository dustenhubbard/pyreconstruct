"""`uniformSeriesBC` writes a profile that renders every section at the series median.

A new series of 10 sections gets images with different brightness and
contrast: one with a black border around the scan, one blank, and one with no
image file. These tests measure the image `ImageLayer.generateImageLayer`
draws with the new profile.
"""
import cv2
import numpy as np
import pytest
from PySide6.QtGui import QImage

from PyReconstruct.modules.backend.view.image_layer import ImageLayer
from PyReconstruct.modules.backend.view.optimize_bc import uniformSeriesBC

MEAN_TOLERANCE = 5
STD_TOLERANCE = 3

# section : (mean, std, black border width in pixels)
IMAGES = {
    0: (100, 20, 0), 1: (160, 35, 96), 2: (130, 28, 0), 3: (250, 1, 0), 4: (115, 24, 0),
    5: (145, 30, 0), 6: (90, 18, 0), 7: (175, 32, 0), 8: (125, 26, 0),
}
# a near-white section with a few dark blobs: its std is near a third of the
# others', but its 5th to 95th percentile range is a few levels
BLANK = 3
BLOBS = 0.04
NO_IMAGE = 9


def _smooth(rng):
    """Noise with structure wider than 8 pixels, as in EM images, so a 1/8 read keeps its spread."""
    a = cv2.GaussianBlur(rng.normal(0, 1, (512, 512)), (0, 0), 8)
    return (a - a.mean()) / a.std()


def _image(mean, std, border, seed):
    rng = np.random.default_rng(seed)
    a = mean + std * _smooth(rng)
    if seed == BLANK:
        blobs = _smooth(rng)
        a[blobs > np.quantile(blobs, 1 - BLOBS)] = 210
    a = np.clip(np.round(a), 1, 255).astype(np.uint8)
    if border:
        a[:border] = 0
        a[:, :border] = 0
    return a


def _rendered(section, series):
    """The grayscale pixels ImageLayer draws for the whole image."""
    layer = ImageLayer(section, series)
    assert layer.image_found
    w, h, mag = layer.bw, layer.bh, section.mag
    image = layer.generateImageLayer((w, h), [0, 0, w * mag, h * mag]).toImage()
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    arr = np.frombuffer(gray.constBits(), np.uint8, gray.sizeInBytes())
    arr = arr.reshape(gray.height(), gray.bytesPerLine())[:, : gray.width()].copy()
    # the brightness polygon does not always cover the top row and left column
    return arr[1:, 1:].astype(np.float64)


@pytest.fixture
def series(qapp, tmp_path):
    """A new series of the IMAGES and one section whose image file is missing."""
    from PyReconstruct.modules.datatypes.series import Series

    pixels = {i: _image(*IMAGES[i], seed=i) for i in IMAGES}
    for i, p in pixels.items():
        cv2.imwrite(str(tmp_path / f"img{i}.png"), p)
    s = Series.new([str(tmp_path / f"img{i}.png") for i in range(NO_IMAGE + 1)], "uniform", 0.002, 0.05)
    blank = s.loadSection(BLANK)
    blank.brightness, blank.contrast = 5, -3
    blank.save()
    yield s, pixels
    s.close()


def test_sections_render_at_the_series_median(series):
    series, pixels = series
    tissue = [p[p > 0].astype(np.float64) for i, p in pixels.items() if i != BLANK]
    target_mean = np.median([t.mean() for t in tissue])
    target_std = np.median([t.std() for t in tissue])

    uniformSeriesBC(series)

    series.bc_profile = "uniform"
    for snum, p in pixels.items():
        if snum == BLANK:
            continue
        drawn = _rendered(series.loadSection(snum), series)[p[1:, 1:] > 0]
        detail = f"section {snum}: rendered {drawn.mean():.1f}/{drawn.std():.1f}, target {target_mean:.1f}/{target_std:.1f}"
        assert abs(drawn.mean() - target_mean) < MEAN_TOLERANCE, detail
        assert abs(drawn.std() - target_std) < STD_TOLERANCE, detail


def test_other_sections_keep_their_values(series):
    series, _ = series

    kept = uniformSeriesBC(series)

    assert kept == [BLANK, NO_IMAGE]
    assert series.bc_profiles == {"default", "uniform"}
    blank = series.loadSection(BLANK)
    assert tuple(blank.bc_profiles["uniform"]) == (5, -3)
    assert tuple(blank.bc_profiles["default"]) == (5, -3)
    assert tuple(series.loadSection(0).bc_profiles["default"]) == (0, 0)
    assert series.bc_profile == "default"


def test_the_profile_is_written_inside_a_series_step(series, monkeypatch):
    """A save part-way would write sections that disagree about which profiles exist."""
    from PyReconstruct.modules.datatypes.section import Section

    series, _ = series
    running = []
    save = Section.save

    def recording_save(self, *args, **kwargs):
        running.append(series.seriesStepRunning())
        return save(self, *args, **kwargs)

    monkeypatch.setattr(Section, "save", recording_save)
    uniformSeriesBC(series)

    assert running and all(running)


def test_a_missing_zarr_folder_changes_nothing(series, tmp_path):
    """zarr_scales raises when the folder is gone; the sections have no image to read."""
    series, _ = series
    series.src_dir = str(tmp_path / "gone.zarr")

    assert uniformSeriesBC(series) is None
    assert series.bc_profiles == {"default"}


def test_a_single_flat_section_is_blank_and_changes_nothing(series, tmp_path):
    """Found in review: with one flat section the median range was 0, so it matched itself."""
    series, _ = series
    cv2.imwrite(str(tmp_path / "img0.png"), np.full((512, 512), 250, np.uint8))

    assert uniformSeriesBC(series, section_nums=[0]) is None
    assert series.bc_profiles == {"default"}


def test_reads_and_scoring_report_progress(series):
    """Found in review: nothing reported progress between the reads and the writes,
    so the window could not draw while the images were matched. The updates run
    inside the series step, as the writes do."""
    from PyReconstruct.modules.backend.progress import NullProgressReporter

    series, pixels = series
    reports = []

    class Recording(NullProgressReporter):
        def set_progress(self, percent):
            reports.append((self.text, percent, series.seriesStepRunning()))

    series.setProgressReporter(Recording)
    uniformSeriesBC(series)

    matching = [p for text, p, _ in reports if text == "Matching section images..."]
    # each update runs the event loop, so a save or close there must wait
    assert all(step for text, _, step in reports if text == "Matching section images...")
    readable = len(pixels)  # every section but the one with no image file
    matched = readable - 1  # less the blank one
    # one report per read and per scored section, then finish() fills the bar
    assert len(matching) == readable + matched + 1
    assert matching == sorted(matching) and matching[-1] == pytest.approx(100)
