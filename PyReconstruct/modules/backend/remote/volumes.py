"""Download the full-resolution Harris 2015 example as a TIFF stack."""

import ssl
from itertools import product
from math import prod
from pathlib import Path
from urllib.request import urlopen

import numpy as np


# The published /info describes raw, single-channel uint8 chunks, x fastest.
# Only the full-resolution scale is used by Download Example.
_SCALE = "2.0_2.0_50.0"
_CHUNK = (512, 512, 16)
_SIZE = (8192, 8192, 91)


def _read_chunk(url, shape, context):
    import brotli

    size = prod(shape)
    with urlopen(url, timeout=60, context=context) as response:
        encoding = response.headers.get("Content-Encoding", "identity")
        data = response.read(size + 65536)
    if encoding == "br":
        decoder = brotli.Decompressor()
        data = decoder.process(data, output_buffer_limit=size + 1)
        if not decoder.is_finished():
            raise ValueError("Incomplete or oversized Harris 2015 chunk")
    elif encoding != "identity":
        raise ValueError(f"Unsupported chunk encoding: {encoding}")
    return np.frombuffer(data, dtype=np.uint8).reshape(shape, order="F")


def get_remote_vol(address: str, roi: list[list[int]]):
    """Read the requested x, y, z bounds, keeping the singleton channel axis."""
    if len(roi) != 3 or any(not 0 <= lo < hi <= end
                            for (lo, hi), end in zip(roi, _SIZE)):
        raise ValueError("Invalid Harris 2015 bounds")
    import certifi

    context = ssl.create_default_context(cafile=certifi.where())
    result = np.empty(tuple(hi - lo for lo, hi in roi), dtype=np.uint8)
    starts = [range(lo // step * step, hi, step)
              for (lo, hi), step in zip(roi, _CHUNK)]
    for start in product(*starts):
        bounds = [(a, min(a + step, end))
                  for a, step, end in zip(start, _CHUNK, _SIZE)]
        key = "_".join(f"{a}-{b}" for a, b in bounds)
        shape = tuple(b - a for a, b in bounds)
        chunk = _read_chunk(f"{address}/{_SCALE}/{key}", shape, context)
        source, target = [], []
        for (a, b), (lo, hi) in zip(bounds, roi):
            left, right = max(a, lo), min(b, hi)
            source.append(slice(left - a, right - a))
            target.append(slice(left - lo, right - lo))
        result[tuple(target)] = chunk[tuple(source)]
    return result[..., None]


def save_vol_as_tifs(cutout, output_dir: str | Path = ".", output_prefix: str = "layer") -> bool:
    """Write one row-major TIFF per section."""
    import tifffile

    for z in range(cutout.shape[2]):
        path = Path(output_dir) / f"{output_prefix}_{z:04d}.tif"
        tifffile.imwrite(path, cutout[:, :, z, 0].T)
    return True


def download_vol_as_tifs(address: str, roi: list[list[int]], output_dir: str | Path = ".",
                         output_prefix: str = "layer") -> bool:
    """Fetch every chunk before writing any TIFFs."""
    import brotli

    try:
        cutout = get_remote_vol(address, roi)
        return save_vol_as_tifs(cutout, output_dir, output_prefix)
    except (OSError, ValueError, brotli.error):
        return False
