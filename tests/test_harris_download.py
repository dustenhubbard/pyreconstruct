"""Exercise the example download with small, local Neuroglancer chunks."""

from io import BytesIO
from itertools import product

import brotli
import numpy as np
import pytest
import tifffile

from PyReconstruct.modules.backend.remote import volumes
from PyReconstruct.modules.constants import kharris2015


def _reply(data, encoding):
    response = BytesIO(data)
    response.headers = {"Content-Encoding": encoding}
    return response


def test_download_crops_across_chunks_and_preserves_tiff_orientation(tmp_path, monkeypatch):
    # Non-square crop, crossing all three boundaries and a short final z chunk.
    monkeypatch.setattr(volumes, "_CHUNK", (3, 3, 2))
    monkeypatch.setattr(volumes, "_SIZE", (6, 6, 3))
    image = np.arange(108, dtype=np.uint8).reshape(3, 6, 6)
    chunks = {}
    for x, y, z in product((0, 3), (0, 3), (0, 2)):
        key = f"{x}-{x+3}_{y}-{y+3}_{z}-{min(z+2, 3)}"
        raw = image[z:z+2, y:y+3, x:x+3].tobytes()
        chunks[f"{kharris2015}/2.0_2.0_50.0/{key}"] = (
            _reply(brotli.compress(raw), "br") if z else _reply(raw, "identity")
        )
    monkeypatch.setattr(volumes, "urlopen", lambda url, **kw: chunks.pop(url))
    assert volumes.download_vol_as_tifs(
        kharris2015, [[2, 6], [1, 4], [1, 3]], tmp_path, "harris2015"
    )
    assert not chunks
    for i in range(2):
        saved = tifffile.imread(tmp_path / f"harris2015_{i:04d}.tif")
        np.testing.assert_array_equal(saved, image[i+1, 1:4, 2:6])


@pytest.mark.parametrize("data", [b"truncated", brotli.compress(b"too short")])
def test_bad_chunk_writes_no_sections(tmp_path, monkeypatch, data):
    monkeypatch.setattr(volumes, "urlopen", lambda *a, **kw: _reply(data, "br"))
    assert not volumes.download_vol_as_tifs(kharris2015, [[0, 1]] * 3, tmp_path)
    assert not list(tmp_path.iterdir())
