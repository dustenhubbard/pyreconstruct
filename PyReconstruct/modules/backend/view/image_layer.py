import os
import math
import threading

import zarr
import numpy as np

from PySide6.QtCore import (
    Qt,
    QPoint,
    QRect
)
from PySide6.QtGui import (
    QPixmap, 
    QImage, 
    QPen, 
    QColor, 
    QPainter, 
    QPolygon
)
os.environ['QT_IMAGEIO_MAXALLOC'] = "0"  # disable max image size

from PyReconstruct.modules.datatypes import (
    Series,
    Section,
    Transform
)
from PyReconstruct.modules.calc import fieldPointToPixmap
from .zarr_layer import _zarrIndex

## The overlays a contrast the palette sets (at most 100) draws; past them,
## the image is compared after each one. Each overlay moves every 8-bit
## channel toward 0 or 255, and an image stops changing after about ten;
## MAX_OVERLAYS bounds the work should one not.
PALETTE_OVERLAYS = 5
MAX_OVERLAYS = 1000

class ImageLayer():

    def __init__(self, section : Section, series : Series):
        """Create the image field.

            Params:
                section (Section): the section object for the field
                series (Series): the series object
        """
        self.section = section
        self.series = series
        self.loadImage()
    
    def loadImage(self):
        """Load the image."""
        # get the image path
        self.is_zarr_file = self.series.src_dir.endswith("zarr")
        
        # if the image folder is a zarr file
        if self.is_zarr_file:
            if os.path.isdir(self.series.src_dir):
                # gather scales; an old flat zarr is read as it is (scale 1)
                self.scales = self.section.zarr_scales
                if not self.scales:
                    self.image_found = False
                else:
                    self.image_found = True
                    self.scales.sort(reverse=True)
                    self.is_scaled = self.scales != [1]
                    self.selected_scale = self.scales[-1]
            else:
                self.image_found = False
            if self.image_found:
                self.image = self._openScale(self.selected_scale)
                self.bh, self.bw = (n * self.selected_scale for n in self.image.shape)
                self.base_corners = [(0, 0), (0, self.bh), (self.bw, self.bh), (self.bw, 0)]
                self.image_found = True
        
        # if saved as normal images
        else:
            src_path = self.section.src_fp
            # the image read ahead for this section, when there is one and
            # the file is still the one it was read from; else read it now
            self.image = _READ_AHEAD.take(src_path)
            if self.image is None:
                # or the undrawn B section's image, read once paging paused
                self.image = _READ_BACK.take(src_path)
            if self.image is None:
                self.image = QImage(src_path)
            if self.image.isNull():
                self.image_found = False
            else:
                loaded = self.image
                # the crop the brightness and contrast optimizer reads
                self.image = _sampleableImage(loaded)
                self.bw, self.bh = self.image.width(), self.image.height()
                self.base_corners = [(0, 0), (0, self.bh), (self.bw, self.bh), (self.bw, 0)]
                self.image_found = True
                # what _sampleWindow draws from, read in place with no
                # per-view copy; the same image unless alpha has to be
                # premultiplied at full depth first
                self._draw_image = _drawableImage(loaded, self.image)
                self._pixels = _PixelView(self._draw_image)

    def readAhead(self, section_num : int) -> None:
        """Start reading another section's image, for a change to it later.

        A section change decodes the whole image file of the section it
        opens, on the thread that draws. Reading the next section's file on
        another thread while this section is on the screen takes that wait
        out of the change (Qt lets go of the interpreter lock while it
        decodes, so the read overlaps whatever else runs). The image is kept
        in one place, _READ_AHEAD, and loadImage takes it when that section
        is opened, if the file is still the one that was read. Nothing is
        read ahead for a zarr: its arrays open by scale as the view asks.

            Params:
                section_num (int): the section whose image to read
        """
        if self.is_zarr_file:
            return
        data = self.series.data["sections"].get(section_num)
        src = data.get("src") if data else None
        if not src:
            return
        _READ_AHEAD.start(os.path.join(self.series.src_dir, src))

    def _openScale(self, scale : int):
        """This section's zarr image at one scale, opened read-only.

        A flat zarr's image is the array at its root (Section.zarrPath).

            Params:
                scale (int): the scale level, one of self.scales
            Returns:
                (zarr.Array) the image array
        """
        return zarr.open_array(
            self.series.src_dir,
            mode="r",
            path=self.section.zarrPath(scale),
        )

    def _calcTformCorners(self, base_pixmap : QPixmap, tform : Transform) -> tuple:
        """Calculate the vector for each corner of a transformed image.
        
            Params:
                base_pixmap (QPixmap): untransformed image
                tform (QTransform): transform to apply to the image
            Returns:
                (tuple) the four corners (starting from bottom left moving clockwise)
        """
        base_coords = base_pixmap.size() # base image dimensions
        height_vector = tform.map(0, base_coords.height()) # create a vector for base height and transform
        width_vector = tform.map(base_coords.width(), 0) # create a vector for base width and transform
        # calculate coordinates for the top left corner of image
        if height_vector[0] < 0:
            tl_x = -height_vector[0]
        else:
            tl_x = 0
        if width_vector[1] < 0:
            tl_y = -width_vector[1]
        else:
            tl_y = 0
        tl = (tl_x, tl_y)
        # calculate coordinates for the bottom left corner of the image
        bl_x = tl_x + height_vector[0]
        bl_y = tl_y + height_vector[1]
        bl = (bl_x, bl_y)
        # calculate coordinates for top right corner of the image
        tr_x = tl_x + width_vector[0]
        tr_y = tl_y + width_vector[1]
        tr = (tr_x, tr_y)
        # calculate coordinates for bottom right corner of the image
        br_x = bl_x + width_vector[0]
        br_y = bl_y + width_vector[1]
        br = (br_x, br_y)

        return bl, tl, tr, br
    
    def _drawBrightness(self, image_layer, brightness):
        """Draw the brightness on the image field.

            Params:
                image_layer (QImage): the image to draw brightness on
                brightness (int): the brightness, -100 to 100; a file can
                    hold any number, and past 100 either way it is drawn as
                    100 (QPainter.setOpacity stops at 1)
        """
        # paint to image
        painter = QPainter(image_layer)
        # different modes for high and low brightness
        painter.setBrush(Qt.white if brightness >= 0 else Qt.black)
        # min first: an int too large for a float raised OverflowError
        painter.setOpacity(min(abs(brightness), 100) / 100)
        painter.drawPolygon(self.bc_poly)
        painter.end()
    
    def _drawBC(self, image_layer, bc_profile=None):
        """Draw this section's brightness and contrast on the image field.

        The view draws them from a profile the section has (Section.shownBC):
        the B section of a blend may lack the displayed one. An export names
        its profile, and a section without it raises KeyError rather than be
        drawn with another one.

            Params:
                image_layer (QImage): the image to draw on
                bc_profile (str): the profile to draw; None for the one the
                    view shows
        """
        if bc_profile is None:
            brightness, contrast = self.section.shownBC()
        else:
            brightness, contrast = self.section.bc_profiles[bc_profile]
        self._drawBrightness(image_layer, brightness)
        self._drawContrast(image_layer, contrast)

    def _drawContrast(self, image_layer, contrast):
        """Draw the contrast on the image field.

            Params:
                image_layer (QImage): the image to draw contrast on
                contrast (int): the contrast, -100 to 100. A file can hold
                    any number: below -100 it is drawn as -100, and above
                    100 the overlays stop once one changes no pixel, as
                    every later one would change none either
        """
        painter = QPainter(image_layer)

        if contrast >= 0:
            try:
                overlays = contrast / 20
                passes, opacity = int(overlays), overlays % 1
            except OverflowError:
                # an int too large for a float
                passes, rest = divmod(contrast, 20)
                opacity = rest / 20
            # overlay image on itself for added contrast
            painter.setCompositionMode(QPainter.CompositionMode_Overlay)
            # draw the images n (int) times on itself
            for i in range(min(passes, MAX_OVERLAYS)):
                steady = i >= PALETTE_OVERLAYS
                if steady:
                    before = image_layer.copy()
                painter.drawImage(0, 0, image_layer)
                if steady and image_layer == before:
                    break
            # draw another transparent image
            if opacity > 0:
                painter.setOpacity(opacity)
                painter.drawImage(0, 0, image_layer)
        else:
            # overlay gray on image for decreased contrast; past -100 the
            # opacity stops at 1, and min first: an int too large for a
            # float raised OverflowError
            opacity = min(abs(contrast), 100) / 100
            painter.setOpacity(opacity)
            gray = QColor(128, 128, 128)
            painter.setPen(QPen(gray, 0))
            painter.setBrush(gray)
            painter.drawPolygon(self.bc_poly)
        painter.end()

    def generateImageLayer(self, pixmap_dim : tuple, window : list, get_crop_only=False, bc=True) -> QPixmap:
        """Generate the image layer as a pixmap.

        QPixmap is GUI-thread-only: call this from the GUI thread.
        Worker threads should use generateImageArray/_generateImage instead.

            Params:
                pixmap_dim (tuple): the w and h of the main window
                window (list): the x, y, w, and h of the field window
                get_crop_only (bool): returns only the direct crop from the image (only for use with brightness/contrast functions)
            Returns:
                image_layer (QPixmap): the image layer
        """
        return QPixmap.fromImage(
            self._generateImage(pixmap_dim, window, get_crop_only, bc)
        )

    def _generateImage(self, pixmap_dim : tuple, window : list, get_crop_only=False, bc=True, rows=None, bc_profile=None) -> QImage:
        """Generate the image layer as a QImage.

        Unlike QPixmap, QImage is safe to create and paint on outside
        the GUI thread, so this can run on QThreadPool workers.

            Params:
                pixmap_dim (tuple): the w and h of the main window
                window (list): the x, y, w, and h of the field window
                get_crop_only (bool): returns only the direct crop from the image (only for use with brightness/contrast functions)
                rows (tuple): draw only rows start to end (end exclusive) of
                    the pixmap_dim image, with the same pixels the whole
                    image has there, brightness and contrast included
                bc_profile (str): draw this profile's brightness and contrast,
                    which the section must have (_drawBC); None for the one
                    the view shows
            Returns:
                image_layer (QImage): the image layer
        """
        # set attrs
        self.series.window = window
        self.pixmap_dim = pixmap_dim
        pmw, pmh = tuple(self.pixmap_dim)
        banded = rows is not None
        rows = (0, pmh) if rows is None else tuple(rows)
        out_h = rows[1] - rows[0]

        # return blank if image was not found
        if not self.image_found:
            return _blank(pmw, out_h)

        # setup
        tform = self.section.tform
        mag = self.section.mag
        wx, wy, ww, wh = tuple(self.series.window)
        if ww <= 0 or wh <= 0:
            return _blank(pmw, out_h)

        self.scaling = pmw / (ww / mag)

        # get the applicable zarr scale if using zarr file for images
        if self.is_zarr_file:
            a, b, _, d, e, _ = tform._affine()
            sx, sy = self.scaling, pmh * mag / wh
            # The largest singular value is the most screen pixels per source
            # pixel in any direction, including rotated or sheared alignments.
            screen_scale = np.linalg.svd(
                [[sx * a, sx * b], [sy * d, sy * e]], compute_uv=False
            )[0]
            scale_level = self.scales[-1]
            for scale in self.scales[:-1]:
                if screen_scale * scale < 1:
                    scale_level = scale
                    break
            if self.selected_scale != scale_level:
                self.image = self._openScale(scale_level)
                self.selected_scale = scale_level
        else:
            scale_level = 1

        if get_crop_only:  # only for use with brightness/contrast functions
            return self._cropWindow(tform, mag, scale_level)

        if pmw <= 0 or pmh <= 0:
            return _blank(pmw, out_h)

        image_layer = self._sampleWindow(pmw, pmh, tform, mag, scale_level, rows)

        # step 12: draw brightness and contrast
        # create the brightness/contrast polygon (draws as a polygon over the image)
        if bc and banded:
            self._drawBandBC(image_layer, bc_profile)
        elif bc:
            self.bc_poly = QPolygon()
            for x, y in self.base_corners:
                x, y = (x * mag, y * mag)
                x, y = tform.map(x, y)
                x, y = fieldPointToPixmap(x, y, self.series.window, self.pixmap_dim, self.section.mag)
                self.bc_poly.append(QPoint(x, y))
            self._drawBC(image_layer, bc_profile)

        return image_layer
    
    def _drawBandBC(self, image_layer : QImage, bc_profile=None):
        """Draw brightness and contrast on a band of rows, over the image only.

        Qt fills the slanted edge of a polygon a pixel differently in a band
        than in the whole image, so a band is drawn whole and then kept only
        where its pixels read the image (self.sampled). Every pixel is
        decided on its own, so the bands of an export join without a seam.

            Params:
                image_layer (QImage): the band _sampleWindow drew
                bc_profile (str): the profile to draw (_drawBC)
        """
        if self.sampled is None:
            return
        plain = image_layer.copy()
        w, h = image_layer.width(), image_layer.height()
        # past every edge: Qt leaves out a polygon's top row and left column
        self.bc_poly = QPolygon(
            [QPoint(-1, -1), QPoint(w + 1, -1), QPoint(w + 1, h + 1), QPoint(-1, h + 1)]
        )
        self._drawBC(image_layer, bc_profile)
        drawn, kept = _words(image_layer), _words(plain)
        if isinstance(self.sampled, tuple):
            y0, y1, x0, x1 = self.sampled
            inside = np.zeros((h, w), bool)
            inside[y0:y1, x0:x1] = True
        else:
            inside = self.sampled
        drawn[~inside] = kept[~inside]

    def _sampleWindow(self, pmw : int, pmh : int, tform : Transform, mag : float, scale_level : int, rows : tuple = None) -> QImage:
        """Draw the image by reading the source pixel under each screen pixel's center.

        Each screen pixel center is taken to field coordinates, through the
        inverse transform, and floored to an image pixel. That is the geometry
        traces are drawn with (fieldPointToPixmap) and the label overlay is
        read with (ZarrLayer._zarrIndex), so the three agree at every zoom
        and pan. Nothing is scaled or placed through Qt, which rounds.

            Params:
                pmw, pmh (int): the screen size in pixels
                tform (Transform): the section transform
                mag (float): the image magnification (microns per pixel)
                scale_level (int): image pixels per source pixel (zarr pyramids)
                rows (tuple): the screen rows to draw, start to end (end
                    exclusive); all pmh rows if None
            Returns:
                (QImage) the pmw by pmh image layer, black where the image is
                not; only the rows asked for, if rows is given
        """
        r0, r1 = (0, pmh) if rows is None else rows
        wx, wy, ww, wh = tuple(self.series.window)
        k = scale_level
        unit = mag * k  # field units per source pixel
        a, b, c, d, e, f = tform._affine(True)  # field -> untransformed field
        sx = pmw * mag / ww  # screen pixels per image pixel
        sy = pmh * mag / wh

        if self.is_zarr_file:
            lh, lw = self.image.shape
        else:
            lh, lw = self._pixels.shape

        # each screen row maps through pmh and its own index alone, so the
        # rows of a band are the same pixels the whole image has there
        image_layer = _blank(pmw, r1 - r0)
        # which pixels of image_layer read the image: None for none, a
        # (y0, y1, x0, x1) box, or a mask for a rotation or shear
        self.sampled = None
        px = np.arange(pmw)
        py = np.arange(r0, r1)

        if b == 0 and d == 0:
            # scale and translation only: one source column per screen column
            # and one source row per screen row, the same arithmetic as the
            # label overlay (the untransformed field of the window's left edge
            # and of its top edge, then on by screen pixel centers)
            cols = _zarrIndex(px, (a * wx + c) / unit, sx * k / a)
            rows = _zarrIndex(py, lh - (e * (wy + wh) + f) / unit, sy * k / e)
            in_x = np.flatnonzero((cols >= 0) & (cols < lw))
            in_y = np.flatnonzero((rows >= 0) & (rows < lh))
            if in_x.size == 0 or in_y.size == 0:
                return image_layer
            x0, x1 = int(in_x[0]), int(in_x[-1]) + 1
            y0, y1 = int(in_y[0]), int(in_y[-1]) + 1
            self.sampled = (y0, y1, x0, x1)
            cols = cols[x0:x1]
            rows = rows[y0:y1]
            if self.is_zarr_file:
                c0, c1 = int(cols.min()), int(cols.max()) + 1
                r0, r1 = int(rows.min()), int(rows.max()) + 1
                src = self.image[r0:r1, c0:c1]
                cols = cols - c0
                rows = rows - r0
                screen = np.take(np.take(src, rows, axis=0), cols, axis=1)
            else:
                src = self._pixels.pixels
                # taking rows copies whole rows; taking columns gathers one
                # pixel at a time, so gather over the smaller of the visible
                # row span (zoomed in) and the screen's rows (zoomed out)
                r0, r1 = int(rows.min()), int(rows.max()) + 1
                if r1 - r0 <= rows.size:
                    screen = np.take(
                        np.take(src[r0:r1], cols, axis=1), rows - r0, axis=0
                    )
                else:
                    screen = np.take(np.take(src, rows, axis=0), cols, axis=1)
        else:
            # a rotation or shear: every screen pixel maps on its own
            fx = wx + (px + 0.5) * (mag / sx)
            fy = wy + (pmh - py - 0.5) * (mag / sy)
            ux = np.add.outer((b * fy + c) / unit, (a / unit) * fx)
            np.floor(ux, out=ux)
            uy = np.add.outer(lh - (e * fy + f) / unit, (-d / unit) * fx)
            np.floor(uy, out=uy)
            cols = ux.astype(np.int64)
            rows = uy.astype(np.int64)
            # unsigned compare: a negative index is out of range too
            inside = (cols.view(np.uint64) < lw) & (rows.view(np.uint64) < lh)
            if not inside.any():
                return image_layer
            self.sampled = inside
            if self.is_zarr_file:
                c0, c1 = int(cols[inside].min()), int(cols[inside].max()) + 1
                r0, r1 = int(rows[inside].min()), int(rows[inside].max()) + 1
                src = np.ascontiguousarray(self.image[r0:r1, c0:c1])
                cols -= c0
                rows -= r0
                flat_src, stride = src.ravel(), src.shape[1]
            else:
                flat_src, stride = self._pixels.flat, self._pixels.stride
            flat = rows * stride
            flat += cols
            # out of range indices read some pixel or other; masked below
            screen = np.take(flat_src, flat, mode="clip")
            x0, y0 = 0, 0

        if self.is_zarr_file:
            screen, fmt = _zarrPixels(screen)
            lut = None
        else:
            fmt, lut = self._pixels.format, self._pixels.lut
        if lut is not None:
            screen = lut[screen]
        if b != 0 or d != 0:
            # after the color table, so an Indexed8 image's entry 0 is not
            # mistaken for black outside the image; opaque black for the
            # 32-bit formats, since Qt copies an RGB32 word's alpha as is
            screen[~inside] = 0xFF000000 if screen.dtype == np.uint32 else 0
        screen = np.ascontiguousarray(screen)
        im_screen = QImage(
            screen.data,
            screen.shape[1],
            screen.shape[0],
            screen.strides[0],
            fmt
        )
        painter = QPainter(image_layer)
        painter.drawImage(x0, y0, im_screen)
        painter.end()
        return image_layer

    def _cropWindow(self, tform : Transform, mag : float, scale_level : int) -> QImage:
        """The image pixels under the window's bounding box, uncropped by the screen.

        Only the brightness and contrast optimizer uses this; the drawn layer
        comes from _sampleWindow.
        """
        wx, wy, ww, wh = tuple(self.series.window)
        iw, ih = self.bw, self.bh
        poly_window = [
            (wx, wy),
            (wx, wy + wh),
            (wx + ww, wy + wh),
            (wx + ww, wy)
        ]
        utf_poly_window = tform.map(poly_window, inverted=True)
        utf_pixel_poly_window = [(x / mag, y / mag) for x, y in utf_poly_window]
        bounds = getBounds(utf_pixel_poly_window)
        bounds, filling = adjustBounds(bounds, iw, ih)
        if bounds is None:
            return _blank(*self.pixmap_dim)
        fxmin, fymin, fxmax, fymax = bounds        # floats: see adjustBounds
        # crop outward to whole pixels so the crop covers the window's span
        if self.is_zarr_file:
            zh_total, zw_total = self.image.shape
            zx0 = max(0, math.floor(fxmin / scale_level))
            zy0 = max(0, math.floor(fymin / scale_level))
            zx1 = min(zw_total, math.ceil(fxmax / scale_level))
            zy1 = min(zh_total, math.ceil(fymax / scale_level))
            zarr_saved, fmt = _zarrPixels(
                self.image[zh_total - zy1: zh_total - zy0, zx0:zx1]
            )
            zh, zw = zarr_saved.shape
            im_crop = QImage(
                zarr_saved.data,
                zw,
                zh,
                zarr_saved.strides[0],
                fmt
            )
            # copy so the returned image owns its data
            return im_crop.copy()
        cx0 = max(0, math.floor(fxmin))
        cy0 = max(0, math.floor(fymin))
        cx1 = min(iw, math.ceil(fxmax))
        cy1 = min(ih, math.ceil(fymax))
        return self.image.copy(QRect(cx0, ih - cy1, cx1 - cx0, cy1 - cy0))

    def generateImageArray(self, pixmap_dim : tuple, window : list, get_crop_only=False, bc : bool = True, rows : tuple = None, bc_profile : str = None):
        """Generate the image layer.

            Params:
                pixmap_dim (tuple): the w and h of the 2D array
                window (list): the x, y, w, and h of the field window
                rows (tuple): only rows start to end (end exclusive) of the
                    array, the same pixels as those rows of the whole array
                bc_profile (str): draw this profile's brightness and contrast,
                    which the section must have; None for the one the view
                    shows (_drawBC)
            Returns:
                (numpy.ndarray) the image as a numpy array
        """
        # generate the qimage directly (no QPixmap: safe off the GUI thread)
        qimage = self._generateImage(
            pixmap_dim,
            window,
            get_crop_only,
            bc,
            rows,
            bc_profile,
        )
        qimage = qimage.convertToFormat(QImage.Format.Format_RGBA8888)

        # convert the qimage to a numpy array
        width = qimage.width()
        height = qimage.height()
        raw = np.frombuffer(qimage.bits(), np.uint8)
        raw = raw.reshape((height, width, 4))[:,:,0]
        arr = np.array(raw, dtype=np.uint8)

        return arr


def _zarrPixels(array : np.ndarray) -> tuple:
    """Contiguous grayscale pixels in the native byte order Qt reads."""
    dtype = array.dtype.newbyteorder("=")
    if dtype == np.uint8:
        fmt = QImage.Format.Format_Grayscale8
    elif dtype == np.uint16:
        fmt = QImage.Format.Format_Grayscale16
    else:
        raise ValueError(f"Unsupported Zarr image dtype {array.dtype}; use uint8 or uint16.")
    return np.ascontiguousarray(array, dtype=dtype), fmt


def _words(image : QImage) -> np.ndarray:
    """A writable (h, w) view of a 32-bit QImage's pixels."""
    h, w = image.height(), image.width()
    words = np.frombuffer(image.bits(), np.uint32)
    return words.reshape(h, image.bytesPerLine() // 4)[:, :w]


def _blank(w : int, h : int) -> QImage:
    """A black image layer."""
    image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.black)
    return image


def _fileStamp(path : str):
    """What tells one version of a file from another, or None when the file
    cannot be stat'ed: size, modification and change times, inode and device.
    A replacement file has another inode; a rewrite in place moves the change
    time, which nothing but the system clock sets."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_dev


class _ReadAhead:
    """The one image file read before its section is opened.

    `start` asks for a file; one worker thread reads it and holds the image
    until `take` hands it to the loader of that file. One read at a time and
    one image held: a start on another file replaces the request, a request
    replaced before the worker reaches it is never read, and a read that
    finishes for a replaced request is dropped. `drop` empties the slot (a
    series closed or changed): a read under way then finishes into nothing,
    and nothing waits for it. The image is handed over only when the file's
    stamp was the same before and after the read and is still the same at the
    hand-over, so a file replaced on disk in between is read again.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._wanted = None   # the path asked for last: pending, under way, or held
        self._result = None   # (stamp, QImage or None) once the read of _wanted finished
        self._worker = None   # the one thread, alive while there is a read to make

    def start(self, path : str) -> None:
        """Ask for the image at path, unless it is the one asked for already."""
        with self._cond:
            if path == self._wanted:
                return
            self._wanted = path
            self._result = None
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(
                    target=self._run, name="image-read-ahead", daemon=True,
                )
                self._worker.start()

    def _run(self) -> None:
        while True:
            with self._cond:
                path = self._wanted
                if path is None or self._result is not None:
                    # done, under the lock: a start that comes next sees no
                    # worker and makes one, and no take waits on this one
                    self._worker = None
                    self._cond.notify_all()
                    return
            try:
                result = self._read(path)
            except Exception:
                result = (None, None)
            with self._cond:
                if self._wanted == path:
                    self._result = result
                self._cond.notify_all()
            # the slot holds the image now, or no one does: this thread must
            # not keep a replaced image alive through the next read
            del result

    @staticmethod
    def _read(path : str):
        before = _fileStamp(path)
        image = QImage(path) if before is not None else None
        if image is not None and (image.isNull() or _fileStamp(path) != before):
            image = None
        return before, image

    def take(self, path : str):
        """The image read ahead for path, or None.

        Waits for the read of path when it is under way or pending. A request
        for another file is left where it is: a layer built for some other
        purpose (a snap, the brightness and contrast optimizer) must not cost
        the next section change its image. The next start replaces it.
        """
        with self._cond:
            if path != self._wanted:
                return None
            while (self._result is None and self._wanted == path
                   and self._worker is not None):
                self._cond.wait()
            result = self._result if self._wanted == path else None
            self._wanted = self._result = None
        if result is None:
            return None
        stamp, image = result
        if image is None or _fileStamp(path) != stamp:
            return None
        return image

    def drop(self) -> None:
        """Forget the request and the image held. A read under way is not
        waited for; its result is dropped when it finishes."""
        with self._cond:
            self._wanted = self._result = None
            self._cond.notify_all()


_READ_AHEAD = _ReadAhead()
# A second slot for the B section a burst of steps left undrawn, so reading
# it never replaces the next section's image in _READ_AHEAD
_READ_BACK = _ReadAhead()


def readBack(path : str) -> None:
    """Start reading the B section's image, for a step back to it."""
    _READ_BACK.start(path)


def dropReadBack() -> None:
    """Forget the B section's image: the B section is being replaced."""
    _READ_BACK.drop()


def dropReadAhead() -> None:
    """Forget any image read ahead: the series it was for closed or changed."""
    _READ_AHEAD.drop()
    _READ_BACK.drop()


_BYTE_FORMATS = (QImage.Format.Format_Grayscale8, QImage.Format.Format_Indexed8)
_WORD_FORMATS = (
    QImage.Format.Format_RGB32,
    QImage.Format.Format_ARGB32,
    QImage.Format.Format_ARGB32_Premultiplied,
)


def _sampleableImage(image : QImage) -> QImage:
    """The image in a format with one byte or one 32-bit word per pixel.

    Those are read in place by _PixelView. Anything else (16-bit gray, 1-bit,
    24-bit RGB, 16-bit RGBA) is converted once, here, and never again per
    view. Gray without alpha becomes Grayscale8; everything else keeps its
    alpha as ARGB32.
    """
    if image.format() in _BYTE_FORMATS or image.format() in _WORD_FORMATS:
        return image
    if image.isGrayscale() and not image.hasAlphaChannel():
        return image.convertToFormat(QImage.Format.Format_Grayscale8)
    # not premultiplied: the brightness and contrast optimizer reads the
    # crop's values, and premultiplying would change them under alpha
    return image.convertToFormat(QImage.Format.Format_ARGB32)


def _drawableImage(loaded : QImage, sampleable : QImage) -> QImage:
    """The image _sampleWindow draws from.

    A 16-bit image with alpha is premultiplied at 16 bits and then brought
    to 8, which rounds once, as drawing the 16-bit image itself would. Going
    through the 8-bit ARGB32 kept for the crop would round twice and land a
    level off on about a quarter of the pixels. A 32-bit image with alpha
    (RGBA8888, say) draws from the ARGB32 copy, as Qt premultiplies it at 8.
    Smaller formats with alpha, such as a 1-bit palette with a transparent
    entry, keep the 16-bit route.
    """
    if (sampleable is loaded or not loaded.hasAlphaChannel()
            or loaded.depth() == 32):
        return sampleable
    return loaded.convertToFormat(
        QImage.Format.Format_RGBA64_Premultiplied
    ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


class _PixelView:
    """Zero-copy numpy views of a QImage's pixels.

    `pixels` is (h, w), uint8 for one-byte formats and uint32 for 32-bit
    ones. `flat` is the whole padded buffer in one dimension with `stride`
    elements per row, for a single gather. `format` is what an array of
    those values draws as, and `lut` maps an Indexed8 value to its ARGB color.
    The QImage must outlive the view; ImageLayer keeps it on self.image.
    """

    def __init__(self, image : QImage):
        h, w, bpl = image.height(), image.width(), image.bytesPerLine()
        buf = np.frombuffer(image.constBits(), np.uint8, image.sizeInBytes())
        self.lut = None
        if image.format() in _WORD_FORMATS:
            self.flat = buf.view(np.uint32)
            self.stride = bpl // 4
            self.pixels = self.flat.reshape(h, self.stride)[:, :w]
            self.format = image.format()
        else:
            self.flat = buf
            self.stride = bpl
            self.pixels = buf.reshape(h, bpl)[:, :w]
            if image.format() == QImage.Format.Format_Indexed8:
                # all 256 entries, opaque black past the palette: a row's
                # padding bytes or a value beyond a short palette must not
                # index past the table
                table = image.colorTable()
                self.lut = np.full(256, 0xFF000000, dtype=np.uint32)
                self.lut[:len(table)] = np.array(table, dtype=np.uint32)
                self.format = QImage.Format.Format_ARGB32
            else:
                self.format = QImage.Format.Format_Grayscale8
        self.shape = (h, w)


def getBounds(points : list):
    """Get the bounding rectangle and shift in origin for a set of points.
    
            Params:
                points (list): a list of points
            Returns:
                (tuple): xmin, ymin, xmax, ymax
    """
    xmin = points[1][0]
    xmax = points[1][0]
    ymin = points[1][1]
    ymax = points[1][1]
    for point in points:
        x, y = point
        if x < xmin:
            xmin = x
        if x > xmax: xmax = x
        if y < ymin:
            ymin = y
        if y > ymax: ymax = y
    
    return xmin, ymin, xmax, ymax

def adjustBounds(bounds, w, h):
    """Adjust the bounds to a specific width and height."""
    xmin, ymin, xmax, ymax = tuple(bounds)

    if xmin > w:
        return None, None
    elif xmin < 0:
        xmin_filling = 0 - xmin
        xmin = 0
    else:
        xmin_filling = 0
    
    if ymin > h:
        return None, None
    elif ymin < 0:
        ymin_filling = 0 - ymin
        ymin = 0
    else:
        ymin_filling = 0
    
    if xmax < 0:
        return None, None
    elif xmax > w:
        xmax_filling = xmax - w
        xmax = w
    else:
        xmax_filling = 0
    
    if ymax < 0:
        return None, None
    elif ymax > h:
        ymax_filling = ymax - h
        ymax = h
    else:
        ymax_filling = 0

    ## FLOATS, deliberately. This used to round, and the rounding was the
    ## root of the parked 1px edge line: a crop rounded up to a whole image
    ## pixel scales to less than the pixmap, and the pipeline paints the
    ## deficit black. The caller floors/ceils for the actual crop rect and
    ## places the result by the exact fractional offsets (found 2026-08-28).
    return (
        (xmin, ymin, xmax, ymax),
        (xmin_filling, ymin_filling, xmax_filling, ymax_filling)
    )
