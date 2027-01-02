"""A vesicle map: how sure a model is of a vesicle at each pixel, from 0 to 255.

The map is the array ``prob`` (z, y, x) in a zarr folder or in one zip of it,
with one size only. It does not say where it sits in the series, so a small
JSON file beside it does, the place file: ``ves.zarr.place.json`` for
``ves.zarr.zip`` or ``ves.zarr``.

The map can be on a network drive, where one read takes a tenth of a second.
So a draw never waits for a read: it shows the blocks it has, asks for the
others, and the map says when they have come.
"""

import json
import math
import os
import threading
import zipfile
from collections import OrderedDict
from operator import attrgetter

import numcodecs
import numpy as np
from PySide6.QtGui import QImage

from PyReconstruct.modules.backend.view.zarr_layer import _zarrIndex
from PyReconstruct.modules.datatypes import Transform

from .placement import label_placement

ARRAY = "prob"
PLACE = ".place.json"
READERS = 8  # blocks read at a time
KEPT_BYTES = 512 * 1024 ** 2  # of decoded blocks
STAMP = attrgetter("st_size", "st_mtime_ns")  # of an open zip: another one has another
FAR = 4  # map pixels per screen pixel; past this the map is not read

# what a block is when it is not pixels
MISSING = "missing"  # the map has no such block
UNREAD = "unread"  # the read failed

# 32-bit premultiplied colors: orange, clear up to a quarter of the signal and
# then stronger with it, and gray
_ALPHA = (np.maximum(np.arange(256) - 64, 0) * 0.87).astype(np.uint32)
COLORS = _ALPHA << 24 | _ALPHA << 16 | (_ALPHA // 2) << 8
STRIPE = np.uint32(0x8C505050)


class MapRefused(Exception):
    """A file that cannot be used as a vesicle map; the text says why."""


class _Zip:
    """The files in a zip that stores them as they are, read by offset.

    Each read opens the zip itself, so that reads do not wait in line. With
    zipfile, eight readers took three to five times as long on a network drive.
    """

    def __init__(self, fp):
        self.fp = fp
        self.changed = False  # the zip is not the one whose directory was read
        with open(fp, "rb") as f:
            self.stamp = STAMP(os.fstat(f.fileno()))
            infos = zipfile.ZipFile(f).infolist()
        if any(i.compress_type != zipfile.ZIP_STORED for i in infos):
            raise MapRefused("The zip is compressed. A map's zip only stores its files.")
        self.entries = {i.filename: (i.header_offset, i.file_size) for i in infos}

    def read(self, name):
        """The bytes of a file, or None if the zip has no such file."""
        if name not in self.entries:
            return None
        offset, size = self.entries[name]
        with open(self.fp, "rb") as f:
            # one read for the header, whose length is known only then, and
            # the data: 64 bytes is more than the extra field zarr writes
            f.seek(offset)
            data = f.read(30 + len(name) + 64 + size)
            start = 30 + sum(int.from_bytes(data[i:i + 2], "little") for i in (26, 28))
            data += f.read(max(0, start + size - len(data)))
            if STAMP(os.fstat(f.fileno())) != self.stamp:  # after the last read, to cover all
                self.changed = True
                raise OSError("the zip changed")
        return data[start:start + size]


class _Folder:
    """The files in a folder."""

    stamp = ()  # a change in the folder is not seen

    def __init__(self, fp):
        self.fp = fp
        self.changed = False

    def read(self, name):
        """The bytes of a file, or None if the folder has no such file."""
        try:
            with open(os.path.join(self.fp, *name.split("/")), "rb") as f:
                return f.read()
        except FileNotFoundError:
            # a drive that went away has no files at all
            if not os.path.isdir(os.path.join(self.fp, ARRAY)):
                raise
            return None


def _findMap(fp):
    """The map and its place file, from either one."""
    fp = fp.rstrip("/\\")
    if fp.endswith(PLACE):
        base = fp[:-len(PLACE)]
        fp = next((p for p in (base + ".zip", base) if os.path.exists(p)), None)
        if fp is None:
            raise MapRefused(f"There is no {os.path.basename(base)}.zip beside this place file.")
    return fp, (fp[:-4] if fp.endswith(".zip") else fp) + PLACE


class VesicleMap:

    def __init__(self, fp, arrived):
        """Open a map, or raise MapRefused.

            Params:
                fp (str): the map's zip or folder, or its place file
                arrived (callable): called on a reading thread when a block
                    of the last draw has come
        """
        self.fp, place = _findMap(fp)
        try:
            self.files = _Folder(self.fp) if os.path.isdir(self.fp) else _Zip(self.fp)
            meta = self.files.read(f"{ARRAY}/.zarray")
            if meta is None:
                raise MapRefused(f"It has no {ARRAY} array, so it is not a vesicle map.")
            meta = json.loads(meta)
            self.shape, self.chunks = tuple(meta["shape"]), tuple(meta["chunks"])
            self.separator = meta.get("dimension_separator", ".")
            whole = [[type(n) is int and n > 0 for n in size] for size in (self.shape, self.chunks)]
            form = [*whole, *(meta[k] for k in ("zarr_format", "dtype", "order", "filters"))]
            if form != [[True] * 3, [True] * 3, 2, "|u1", "C", None] or self.separator not in (".", "/"):
                raise MapRefused(f"Its {ARRAY} array is not a stack of 8-bit images in zarr version 2.")
            self.kept = KEPT_BYTES // math.prod(self.chunks)  # blocks
            if self.kept < 4:  # as many as can meet at one point of a view
                raise MapRefused("Its blocks are too large to keep in memory.")
            self.decode = numcodecs.get_codec(meta["compressor"]).decode if meta["compressor"] else bytes
        except (OSError, ValueError, KeyError, TypeError, NotImplementedError, zipfile.BadZipFile) as e:
            raise MapRefused(f"The map cannot be read: {e}") from e
        try:
            with open(place, encoding="utf-8") as f:
                self.stamp = [*self.files.stamp, *STAMP(os.fstat(f.fileno()))]
                place = json.load(f)
            self.series_name = str(place["series"])
            window, sections, mag = place["window"], place["sections"], place["true_mag"]
            for count, numbers in [(4, window), *((6, t) for t in place["alignment"].values())]:
                if len(numbers) != count or not all(map(math.isfinite, numbers)):
                    raise MapRefused(f"The place file cannot be read: {numbers} is not {count} numbers.")
            self.alignment = {n: Transform(t) for n, t in place["alignment"].items()}
            self.place = label_placement((1, 1, 1), (1, 1, 1), (0, 0, 0), window, sections, mag, self.shape[1])
            if place["version"] != 1 or len({n for n in sections if type(n) is int}) != len(sections):
                raise MapRefused("The place file has another version, or a section number that is wrong or comes twice.")
            size = [len(sections), round(window[3] / mag), round(window[2] / mag)]
        except FileNotFoundError:
            raise MapRefused(
                f"There is no {os.path.basename(place)} beside the map. "
                "That file says where the map sits in the series."
            ) from None
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as e:
            raise MapRefused(f"The place file cannot be read: {e!r}") from e
        if not place.get("shape") == size == list(self.shape):
            raise MapRefused("The place file is for a map of another size.")

        self.arrived = arrived
        self.lock = threading.Lock()  # for all below that the readers use
        self.blocks = OrderedDict()  # (z, y, x) of a block: the block
        self.view = frozenset()  # the blocks of the last draw
        self.wanted = []  # blocks to read, the first one first
        self.reading = set()
        self.readers = 0
        self.slice, self.step = 0, 1  # the last one, and the way it moved
        self.notes = []  # what a user must know of the last draw

    def stop(self):
        """Read nothing more, and try again later what could not be read."""
        with self.lock:
            self.view, self.wanted = frozenset(), []
            for key in [k for k, b in self.blocks.items() if b is UNREAD]:
                del self.blocks[key]

    def alignmentNotice(self, section):
        """Say when the map can be out of place on a section, else "".

        The map is drawn where its series had the section, so it is out of
        place once the section has another transform.
        """
        if self.place.slice_index(section.n) is None:
            return ""
        saved = self.alignment.get(str(section.n))
        if saved is not None and section.tform.equals(saved):
            return ""
        found = "no alignment" if saved is None else "a different alignment"
        return (
            f"Section {section.n}: the map can be out of place.\n"
            f"The map has {found} for this section."
        )

    def draw(self, snum, pixmap_dim, window):
        """The map over a view, or None; `notes` then says what it shows.

            Params:
                snum (int): the section number
                pixmap_dim (tuple): the w and h of the screen in pixels
                window (list): the x, y, w and h of the field window
            Returns:
                (QImage) one pixel for each screen pixel, clear without signal
        """
        self.notes = []
        z = self.place.slice_index(snum)
        if z is None or self.files.changed:
            self._ask([])
            missing = f"Section {snum} is not in the map."
            self.notes.append(missing if z is None else "The map file changed. Choose it again.")
            return None
        if z != self.slice:
            self.slice, self.step = z, 1 if z > self.slice else -1

        # the map pixel under each screen column and row, and the blocks of them
        w, h = pixmap_dim
        x, y, window_w, window_h = window
        scale = w * self.place.mag / window_w  # screen pixels per map pixel
        left, top = self.place.to_label(x, y + window_h)
        cols = _zarrIndex(np.arange(w), left, scale)
        rows = _zarrIndex(np.arange(h), top, scale)
        (_, map_h, map_w), (deep, high, wide) = self.shape, self.chunks
        keys = [
            (z // deep, r, c)
            for r in range(max(rows[0], 0) // high, min(rows[-1], map_h - 1) // high + 1)
            for c in range(max(cols[0], 0) // wide, min(cols[-1], map_w - 1) // wide + 1)
        ]
        if scale * FAR < 1 or len(keys) > self.kept:
            self._ask([])
            self.notes.append("Zoom in to see the map.")
            return None

        # the same blocks of the sections that come next, if all can be kept
        ahead = z // deep + self.step
        fits = 0 <= ahead * deep < self.shape[0] and 2 * len(keys) <= self.kept
        blocks = self._ask(keys, [(ahead, r, c) for _, r, c in keys] if fits else [])

        values = np.zeros((h, w), dtype=np.uint8)
        bare = np.ones((h, w), dtype=bool)
        for (_, r, c), block in zip(keys, blocks):
            if block is MISSING:
                continue
            ys = slice(*np.searchsorted(rows, (r * high, min((r + 1) * high, map_h))))
            xs = slice(*np.searchsorted(cols, (c * wide, min((c + 1) * wide, map_w))))
            bare[ys, xs] = False
            if isinstance(block, np.ndarray):
                values[ys, xs] = block[z % deep][rows[ys] - r * high][:, cols[xs] - c * wide]
        if any(block is None for block in blocks):
            self.notes.append("Loading...")
        if any(block is UNREAD for block in blocks):
            self.notes.append("Some of the map cannot be read. Hide it and show it to try again.")
        if bare.any():
            self.notes.append("Gray stripes: no map here.")

        colors = COLORS[values]
        colors[bare & ((np.arange(h)[:, None] + np.arange(w)) % 16 < 4)] = STRIPE
        # a copy has its own pixels, not the array's
        return QImage(colors.data, w, h, colors.strides[0], QImage.Format_ARGB32_Premultiplied).copy()

    def _ask(self, keys, ahead=()):
        """The blocks there are now for `keys`, None for each one to come.

        Blocks asked for by an earlier draw and not begun are forgotten.
        """
        with self.lock:
            self.view = frozenset(keys)
            for key in keys:
                if key in self.blocks:
                    self.blocks.move_to_end(key)
            blocks = [self.blocks.get(key) for key in keys]
            self.wanted = [
                k for k in [*keys, *ahead]
                if k not in self.blocks and k not in self.reading
            ]
            start = min(READERS - self.readers, len(self.wanted))
            self.readers += start
        for _ in range(start):
            threading.Thread(target=self._readBlocks, name="vesicle-map", daemon=True).start()
        return blocks

    def _readBlocks(self):
        """Read wanted blocks until there are none (a reading thread)."""
        while True:
            with self.lock:
                if not self.wanted:
                    self.readers -= 1
                    return
                key = self.wanted.pop(0)
                self.reading.add(key)
            try:
                data = self.files.read(f"{ARRAY}/{self.separator.join(map(str, key))}")
                block = MISSING if data is None else np.frombuffer(
                    self.decode(data), dtype=np.uint8
                ).reshape(self.chunks)
            except Exception:  # a broken block too: the draw says so
                block = UNREAD
            with self.lock:
                self.reading.discard(key)
                self.blocks[key] = block
                while len(self.blocks) > self.kept:
                    self.blocks.popitem(last=False)
                seen = key in self.view
            if seen:
                self.arrived()
