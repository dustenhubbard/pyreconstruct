"""Locate distinguishes unreadable labels from missing placement fields."""

import pytest
import zarr

from PyReconstruct.modules.backend.autoseg.label_presence import (
    local_copy_problem,
    scan_source,
)
from tests.test_autoseg_labels_column import _source
from tests.test_autoseg_labels_relink import NO_PLACEMENT


@pytest.mark.parametrize("problem", [
    ".zattrs", ".zarray", "permission denied", "window", "sections", "true_mag",
])
def test_locate_names_the_group_it_cannot_read(tmp_path, monkeypatch, problem):
    fp = _source(tmp_path, [0, 1, 2])
    expected = "The label group labels in this zarr cannot be read."
    if problem == "permission denied":
        read = zarr.storage.DirectoryStore.__getitem__

        def deny_attrs(store, key):
            if key == "labels/.zattrs":
                raise PermissionError(key)
            return read(store, key)

        monkeypatch.setattr(zarr.storage.DirectoryStore, "__getitem__", deny_attrs)
    elif problem in (".zattrs", ".zarray"):
        (tmp_path / "seg.zarr" / "labels" / problem).write_bytes(b"{")
    else:
        del zarr.open_group(fp, mode="a")["raw"].attrs[problem]
        expected = NO_PLACEMENT

    def contents():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = contents()
    assert local_copy_problem(fp, "labels") == expected
    assert scan_source(fp, "labels") == ({}, False)
    assert contents() == before


@pytest.mark.parametrize("body", [b"", b"[]", b"null", b"0", b'"x"', b"{}"])
def test_locate_names_the_group_when_its_attributes_are_not_an_object(tmp_path, body):
    fp = _source(tmp_path, [0, 1, 2])
    (tmp_path / "seg.zarr" / "labels" / ".zattrs").write_bytes(body)

    def contents():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    before = contents()
    if body == b"{}":
        # the control: an empty object is valid, so the group still locates
        assert local_copy_problem(fp, "labels") is None
    else:
        assert local_copy_problem(fp, "labels") == (
            "The label group labels in this zarr cannot be read."
        )
        assert scan_source(fp, "labels") == ({}, False)
    assert contents() == before
