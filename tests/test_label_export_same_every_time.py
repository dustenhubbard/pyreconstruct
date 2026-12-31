"""The same series exports the same labels every time, and each group once.

``exportTraces`` drew a group's objects in the order of a set of names, which
changes from process to process, and the last object drawn keeps an overlap.
``ng-create-zarr --groups cells cells other`` stopped at the second ``cells``,
with ``other`` not written. One name without brackets in a config file,
``groups = "aa"``, was read letter by letter. A group the series does not have
stopped the export only after an older Zarr was replaced. These run the real script, each time in its own
process.
"""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")
zarr = pytest.importorskip("zarr")

from PyReconstruct.modules.datatypes import Series, Trace  # noqa: E402

GROUPS = {
    "cells": ["axon", "dendrite", "glia", "spine"],
    "other": ["glia"],
    "a": ["axon"],
    "aa": ["spine"],
}


@pytest.fixture
def jser(tmp_path, qapp):
    """Four boxes, each over part of the ones before it, on two sections."""
    images = []
    for i in range(3):
        images.append(str(tmp_path / f"img{i}.png"))
        cv2.imwrite(images[-1], np.full((100, 100), 90, np.uint8))
    series = Series.new(images, "overlap", 0.01, 0.05)
    for snum in (1, 2):
        section = series.loadSection(snum)
        for i, name in enumerate(GROUPS["cells"]):
            a, b = 0.2 + 0.1 * i, 0.6 + 0.1 * i
            trace = Trace(name, (255, 0, 0), closed=True)
            trace.points = [(a, a), (b, a), (b, b), (a, b)]
            section.addTrace(trace, log_event=False)
        section.save()
    for group, names in GROUPS.items():
        for name in names:
            series.object_groups.add(group, name)
    series.save()
    series.saveJser(str(tmp_path / "overlap.jser"))
    series.close()
    return tmp_path / "overlap.jser"


def _run(jser, seed, *args):
    """Run the script in a new process; the finished process and its Zarr's path."""
    out = jser.with_name(f"seed{seed}.zarr")
    env = {
        **os.environ,
        "PYTHONHASHSEED": str(seed),
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "QT_QPA_PLATFORM": "offscreen",
        "PYRECON_SETTINGS_DIR": str(jser.with_name("settings")),
        "PYRECON_HYBRID_STORE_DIR": str(jser.with_name("stores")),
    }
    return subprocess.run(
        [sys.executable, "-m", "PyReconstruct.assets.scripts.create_ng_zarr.create_ng_zarr",
         str(jser), "-o", str(out), *args],
        env=env, cwd=jser.parent, capture_output=True, text=True, timeout=300,
    ), out


def _export(jser, seed, *args):
    """A run that must end without an error; its Zarr and what it printed."""
    run, out = _run(jser, seed, *args)
    assert run.returncode == 0, run.stdout + run.stderr
    return zarr.open(str(out), "r"), run.stdout


def test_overlapping_objects_export_the_same_every_time(jser):
    ## with these seeds a set of the four names comes out in three orders,
    ## each with another object last
    first, second, third = (_export(jser, seed, "--groups", "cells")[0]["labels_cells"] for seed in (0, 1, 4))

    assert sorted(np.unique(first)) == [0, 1, 2, 3, 4]
    np.testing.assert_array_equal(second[:], first[:])
    np.testing.assert_array_equal(third[:], first[:])
    assert dict(first.attrs) == dict(second.attrs) == dict(third.attrs)


def test_a_group_named_twice_exports_once(jser):
    zg, printed = _export(jser, 0, "--groups", "cells", "cells", "other")

    assert sorted(zg) == ["labels_cells", "labels_other", "raw"]
    assert printed.count("Converting group") == 2
    assert zg["labels_cells"].attrs["gt_lookup"] == {"axon": 1, "dendrite": 2, "glia": 3, "spine": 4}
    assert zg["labels_other"].attrs["gt_lookup"] == {"glia": 1}
    assert all((zg["labels_other"][z] == 1).any() for z in (0, 1))


@pytest.mark.parametrize("groups, lookups", [
    ('"aa"', {"labels_aa": {"spine": 1}}),
    ('["aa", "a", "aa"]', {"labels_a": {"axon": 1}, "labels_aa": {"spine": 1}}),
])
def test_a_config_file_names_its_groups_whole(jser, groups, lookups):
    config = jser.with_name("export.toml")
    config.write_text(f"groups = {groups}\n")

    zg, _ = _export(jser, 0, "--config", str(config))

    assert {name: zg[name].attrs["gt_lookup"] for name in zg if name != "raw"} == lookups


@pytest.mark.parametrize("args, missing", [
    (["--config", "number.toml"], "123"),
    (["--groups", "other", "cell"], "'cell'"),
])
def test_a_group_the_series_does_not_have_leaves_the_old_zarr(jser, args, missing):
    jser.with_name("number.toml").write_text("groups = 123\n")
    old = _export(jser, 0, "--groups", "cells")[0]["labels_cells"][:]

    run, out = _run(jser, 0, "--max_tissue", *args)

    assert run.returncode == 1
    assert f"Conversion failed: the series has no group {missing}." in run.stderr
    zg = zarr.open(str(out), "r")
    assert sorted(zg) == ["labels_cells", "raw"]
    np.testing.assert_array_equal(zg["labels_cells"][:], old)
