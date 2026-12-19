"""Which sections of a labels array hold any label.

The Section list's Autoseg labels column. Each section gets one state: outside
the array, no labels, labeled, or unreadable. Nothing here writes to the zarr
or touches Qt, so the scan can run on a worker thread.

A chunk that was never written holds the fill value, so with a fill of 0 it is
empty and is not read. A stored chunk is read, because the pipeline stores
all-zero chunks too: a chunk being present never means labeled on its own.
Each chunk is read at most once, and its answer is used for every slice it
covers.
"""

import json
import math
import numbers
import os
import posixpath
from pathlib import PurePath

import numpy as np
import zarr

NOT_IN_VOLUME = "Not in volume"
NO_LABELS = "No labels"
LABELED = "Labeled"
UNREADABLE = "Unreadable"


def label_groups(fp) -> list:
    """The groups in a zarr folder that a labels import offers: all but raw."""
    return [
        name for name in sorted(os.listdir(fp))
        if not name.startswith(".") and name != "raw"
    ]


def chunk_stored(array, coords) -> bool:
    """True if the chunk at coords is in the array's store.

    zarr 2 has no public call for this. ``_chunk_key`` builds the key every
    read and write uses, so a key missing from the store is a chunk never
    written.
    """
    return array._chunk_key(tuple(coords)) in array.chunk_store


def stored_chunks(array):
    """The coords of every stored chunk, from one listing of the array's folder.

    One listing is much faster than a lookup per chunk, above all over a
    network share. Returns None when the store keeps chunks in nested folders
    (a "/" separator) or cannot be listed; chunk_stored answers then.
    """
    if (getattr(array, "_dimension_separator", None) or ".") != ".":
        return None
    try:
        names = zarr.storage.listdir(array.chunk_store, array.path)
    except Exception:
        return None
    found = set()
    for name in names:
        parts = name.split(".")
        if len(parts) != array.ndim:
            continue
        try:
            found.add(tuple(int(p) for p in parts))
        except ValueError:
            continue
    return found


def row_chunks(counts, zaxis, zc):
    """The coords of every chunk in chunk row zc along zaxis, in C order.

    Yields one coords at a time and holds only the current one, so a grid
    that declares billions of chunks across costs nothing before the first.
    itertools.product would copy every axis into a tuple first.

    Params:
        counts (list): the number of chunks along each axis
        zaxis (int): the slice axis
        zc (int): the chunk index along zaxis
    """
    axes = [i for i in range(len(counts)) if i != zaxis]
    if any(counts[i] < 1 for i in axes):
        return
    coords = [0] * len(counts)
    coords[zaxis] = zc
    while True:
        yield tuple(coords)
        for i in reversed(axes):
            coords[i] += 1
            if coords[i] < counts[i]:
                break
            coords[i] = 0
        else:
            return


def stored_rows(stored, counts, zaxis):
    """{chunk index along zaxis: its stored chunks in C order}, within the grid.

    The same chunks, in the same order, that row_chunks gives with every
    chunk not stored left out. A listed name outside the grid is not a chunk
    of the array.

    Params:
        stored (set): coords from stored_chunks
        counts (list): the number of chunks along each axis
        zaxis (int): the slice axis
    """
    rows = {}
    for coords in stored:
        if all(0 <= c < n for c, n in zip(coords, counts)):
            rows.setdefault(coords[zaxis], []).append(coords)
    for row in rows.values():
        row.sort()
    return rows


def section_slices(placement, depth):
    """{section: label slice} for each section with a slice in the array.

    Params:
        placement (LabelPlacement): where the labels sit
        depth (int): the array's number of slices
    """
    slices = {}
    for snum in placement.sections:
        zi = placement.slice_index(snum)
        if zi is not None and zi < depth:
            slices[snum] = zi
    return slices


def scan_label_slices(array, placement, report=None, canceled=None):
    """The state of each of raw's sections in a labels array.

    Params:
        array: a zarr labels array, (z, y, x) or channel first (1, z, y, x),
            of an integer type
        placement (LabelPlacement): where the labels sit
        report (callable): called with {section: state} as each run of
            slices that shares chunks is done, so a caller can show them early
        canceled (threading.Event): stop between chunk reads once set
    Returns:
        (dict) {section: state} for every section in placement.sections;
            sections left when canceled are missing
    """
    zaxis = array.ndim - 3
    depth = array.shape[zaxis]
    zchunk = array.chunks[zaxis]
    counts = [-(-n // c) for n, c in zip(array.shape, array.chunks)]
    empty_fill = array.fill_value in (0, None)
    other_axes = tuple(i for i in range(array.ndim) if i != zaxis)

    def stopped():
        return canceled is not None and canceled.is_set()

    slices = section_slices(placement, depth)
    states = {
        snum: NOT_IN_VOLUME for snum in placement.sections if snum not in slices
    }
    if report and states:
        report(dict(states))
    if stopped():
        return states

    # with a fill of 0 only a stored chunk can hold a label, so when the
    # folder lists them the scan walks those and never the whole grid
    stored = stored_chunks(array) if empty_fill else None
    rows = None if stored is None else stored_rows(stored, counts, zaxis)
    by_chunk = {}
    for snum, zi in slices.items():
        by_chunk.setdefault(zi // zchunk, {})[snum] = zi - (zi // zchunk) * zchunk

    for zc in sorted(by_chunk):
        if stopped():
            return states
        wanted = by_chunk[zc]  # {section: slice within the chunk}
        open_slices = set(wanted.values())
        failed = False
        row = rows.get(zc, ()) if rows is not None else row_chunks(counts, zaxis, zc)
        for coords in row:
            if stopped():
                return states
            if rows is None and empty_fill and not chunk_stored(array, coords):
                continue
            try:
                block = np.asarray(array.blocks[coords])
            except Exception:
                failed = True
                break
            labeled = np.any(block, axis=other_axes)
            open_slices -= {i for i in open_slices if labeled[i]}
            if not open_slices:
                break
        done = {
            snum: (
                LABELED if i not in open_slices
                else UNREADABLE if failed
                else NO_LABELS
            )
            for snum, i in wanted.items()
        }
        states.update(done)
        if report:
            report(done)
    return states


class SourceProblem(ValueError):
    """A labels source that cannot be scanned; the message says why."""


UNPLACED = "The raw group in this zarr does not say where the labels sit."


def _positive(value) -> bool:
    """True if the spacing fits in a finite, positive float."""
    if not isinstance(value, numbers.Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value) and value > 0
    except OverflowError:  # a JSON integer can exceed the float range
        return False


def section_map_problem(raw):
    """Why raw's sections do not name its slices, or None.

    Export writes one section number per raw slice, in order, and import
    reads raw slice i as the section sections[i] (see LabelPlacement). Any
    other list can give a labeled slice no section, or a section another
    slice, so the column would show No labels on labels that are there. Gaps
    between the numbers are fine: they are sections left out of the export.

    Params:
        raw: the zarr's raw array, once its sections have been read as a
            sequence (see open_source)
    """
    sections = raw.attrs.get("sections")
    depth = raw.shape[-3] if raw.ndim >= 3 else None
    if (
        depth is None
        or not sections
        or not all(isinstance(s, int) and not isinstance(s, bool) for s in sections)
        or len(set(sections)) != len(sections)
        or len(sections) != depth
    ):
        return (
            f"{UNPLACED} Its sections must give each of its slices "
            "a section number of its own."
        )
    return None


def _whole(value) -> bool:
    """True if value is a whole number (a bool is not a number here)."""
    return isinstance(value, numbers.Integral) and not isinstance(value, bool)


def written_separator(array):
    """Return the stored separator, defaulting to a dot only if the key is absent.

    The Zarr 2 reader also uses a dot for null, false and the empty string.
    Read the descriptor directly so a damaged separator cannot hide labels
    stored in nested folders.

    Params:
        array: a zarr array, opened but not read
    """
    key = posixpath.join(array.path, zarr.storage.array_meta_key)
    return json.loads(array.store[key]).get("dimension_separator", ".")


def chunk_grid_problem(array):
    """Why the scan cannot walk an array's chunk grid, or None.

    zarr 2 opens an array's .zarray as written, without checking it. With a
    negative length, a chunk length of 0 or below, a chunk list shorter or
    longer than the shape, a length that is not a whole number, or a chunk
    separator written as anything but "." or "/" (see written_separator), the
    scan skips stored chunks and shows No labels on labels that are there, or
    fails part way, as it does with a chunk order other than C or F. A chunk
    longer than its axis, and a last chunk that runs past the end, are fine:
    zarr writes both.

    Params:
        array: a zarr array, opened but not read
    Returns:
        (str) what is wrong, to follow "cannot be read: ", or None
    """
    shape, chunks = tuple(array.shape), tuple(array.chunks)
    if not all(_whole(n) and n >= 0 for n in shape):
        return f"its shape is {shape}"
    if len(chunks) != len(shape) or not all(_whole(n) and n > 0 for n in chunks):
        return f"its chunks are {chunks} for a shape of {shape}"
    separator = written_separator(array)
    if separator not in (".", "/"):
        value = "null" if separator is None else repr(separator)
        return f"its chunk separator is {value}"
    if array.order not in ("C", "F"):
        return f"its chunk order is {array.order!r}"
    return None


def open_source(fp, group, series=None):
    """The labels array of a source, and where label import places it.

    The checks Locate and the scan share. Opens the zarr read-only and reads
    only metadata. The labels must be integer ids as (z, y, x) or channel
    first (1, z, y, x), the shapes label import reads, with a chunk grid the
    scan can walk (see chunk_grid_problem) and no axis 0 long, and raw must
    say where they sit: a section number for each of its slices (see
    section_map_problem). The labels need a finite z voxel size above 0,
    their own or the raw one they share (see z_size_problem). Each of
    these would otherwise show No labels on labels that are there. Metadata
    that breaks a check in some other way is a SourceProblem too, so Locate
    refuses it and the scan finishes as Unreadable.

    Params:
        fp (str): the zarr folder
        group (str): the labels array in it
        series: the series, or a SeriesThickness copy of it (see scan_source)
    Returns:
        (labels array, LabelPlacement)
    Raises:
        SourceProblem: what is wrong, for a person to read
    """
    try:
        return _checked_source(fp, group, series)
    except SourceProblem:
        raise
    except Exception as error:
        raise SourceProblem(
            f"The label group {group} in this zarr cannot be read."
        ) from error


def _checked_source(fp, group, series):
    """open_source, which turns any other error raised here into a SourceProblem."""
    # here, not at the top: conversions reaches the GUI packages
    from PyReconstruct.modules.backend.autoseg.conversions import (
        get_label_resolutions,
        get_zarr_array,
        import_placement,
        is_label_array,
    )

    try:
        data_zg = zarr.open(fp, mode="r")
        labels_array = get_zarr_array(data_zg, group)
    except Exception as error:
        raise SourceProblem(
            f"The label group {group} in this zarr cannot be read."
        ) from error
    # Only signed and unsigned IDs count. NumPy's integer subtype test
    # also accepts durations, including in a single-channel array.
    if not (is_label_array(labels_array) and labels_array.dtype.kind in ("i", "u")):
        raise SourceProblem(
            f"The label group {group} in this zarr does not hold labels. "
            "PyReconstruct reads integer labels saved as (z, y, x) or (1, z, y, x)."
        )
    grid = chunk_grid_problem(labels_array)
    if grid:
        raise SourceProblem(
            f"The label group {group} in this zarr cannot be read: {grid}."
        )
    # with an axis 0 long no chunk is read, and every section would show
    # No labels without one pixel seen
    if 0 in labels_array.shape:
        raise SourceProblem(
            f"The label group {group} in this zarr holds no pixels: "
            f"its shape is {tuple(labels_array.shape)}."
        )
    try:
        raw = get_zarr_array(data_zg, "raw")
    except Exception as error:
        raise SourceProblem(
            "This zarr has no raw group, which places the labels."
        ) from error
    # Zarr loads and caches attributes on first use. Read the labels' own
    # metadata before handling errors in raw placement. Zarr returns any
    # valid JSON here, so a list, a number, a string or null is caught too.
    if not isinstance(labels_array.attrs.asdict(), dict):
        raise SourceProblem(
            f"The label group {group} in this zarr cannot be read."
        )
    try:
        z_size = get_label_resolutions(labels_array, raw, series)[0][0]
        # the fields import_placement reads from raw; it makes sections a tuple
        fields = [raw.attrs[name] for name in ("window", "sections", "true_mag")]
        tuple(fields[1])
    except Exception as error:
        raise _unplaced() from error
    problem = section_map_problem(raw)
    if problem:
        raise SourceProblem(problem)
    # The labels' z offset is counted in this size, in raw slices. It is
    # checked before they are placed, since placing them divides the offset
    # by it, which raises for a NaN size or one too big for a float.
    problem = z_size_problem(group, z_size, _declared_z_size(labels_array) == 0)
    if problem:
        raise SourceProblem(problem)
    try:
        placement = import_placement(labels_array, raw, series)
    except Exception as error:
        raise _unplaced() from error
    return labels_array, placement


def _unplaced():
    """The SourceProblem for a raw group that cannot place the labels."""
    return SourceProblem(
        f"{UNPLACED} It needs the window, sections and true_mag that "
        "PyReconstruct writes when it exports a series."
    )


def _declared_z_size(labels_array):
    """The z voxel size the labels give themselves in nm, or 0 if they give none.

    Label import reads a zero or missing z size as raw's (see
    get_label_resolutions).
    """
    from PyReconstruct.modules.backend.autoseg.conversions import (
        as_nm,
        get_resolution,
    )

    try:
        return as_nm(get_resolution(labels_array), labels_array)[0]
    except KeyError:
        return 0


def z_size_problem(group, z_size, shared):
    """Why the labels' z voxel size cannot place them, or None.

    Params:
        group (str): the labels array
        z_size: the z voxel size label import places the labels with
        shared (bool): True if the labels give none of their own, so the
            size is raw's
    """
    if _positive(z_size):
        return None
    if shared:
        return (
            f"The label group {group} in this zarr cannot be placed. "
            "It shares the voxel size along z of the raw group, which must "
            "be a finite number above 0."
        )
    return (
        f"The label group {group} in this zarr cannot be placed. "
        "Its voxel size along z must be a finite number above 0."
    )


def local_copy_problem(fp, group, series=None):
    """Why the zarr folder fp cannot stand in for a saved labels source, or None.

    For a copy of the saved zarr on this computer: it must hold the saved
    label group, and pass the checks the scan makes (see open_source).
    Reads only the folder listing and the arrays' metadata, read-only, and
    writes nothing.

    Params:
        fp (str): the zarr folder picked on this computer
        group (str): the saved label group, which must be in it
        series: the series the labels are placed in
    """
    if not fp.endswith("zarr"):
        return "Selected folder is not a zarr."
    try:
        groups = label_groups(fp)
    except OSError:
        return "PyReconstruct cannot read this folder."
    if group not in groups:
        return f"This zarr has no label group named {group}."
    try:
        open_source(fp, group, series)
    except SourceProblem as problem:
        return str(problem)
    return None


def anchored(fp) -> bool:
    """True if the folder path fp names the same folder from anywhere here.

    A path saved on another kind of computer is not: C:\\data on a Mac, or
    /data on Windows, where it means /data on whatever drive is current.
    pathlib's own rule for this computer, which keeps C:\\data and a
    \\\\server\\share path on Windows.
    """
    return PurePath(fp).is_absolute()


class SeriesThickness:
    """The section thicknesses of a series, for a scan on a worker thread.

    Placing labels can need the thickness of raw's first section (see
    get_label_resolutions). The worker gets this copy, made on the GUI
    thread, and never the series, which can close while the scan runs.
    """

    def __init__(self, series):
        self.sections = set(series.sections)
        self.data = {"sections": {
            snum: {"thickness": data.get("thickness")}
            for snum, data in series.data["sections"].items()
        }}


def scan_source(fp, group, series=None, report=None, canceled=None):
    """scan_label_slices on a labels array, placed the way label import places it.

    Opens the zarr read-only and never raises. A source that cannot be opened
    or placed (the folder is gone, the group or raw is missing, the array is
    not integer labels in a shape label import reads) is unreadable as a
    whole, and so is a folder path that is not anchored on this computer
    (see anchored), which is never opened.

    Params:
        fp (str): the zarr folder
        group (str): the labels array in it
        series: the series, or a SeriesThickness copy of it, for raw's grid
            when raw has no voxel size
        report, canceled: as scan_label_slices
    Returns:
        (dict, bool) {section: state} for raw's sections, and False if the
            source could not be opened or the scan failed part way; every
            section without a state is then unreadable
    """
    if not anchored(fp):
        # it would be read relative to where PyReconstruct runs
        return {}, False
    try:
        labels_array, placement = open_source(fp, group, series)
    except SourceProblem:
        return {}, False

    states = {}

    def keep(found):
        states.update(found)
        if report:
            report(found)

    try:
        scan_label_slices(labels_array, placement, keep, canceled)
    except Exception:
        return states, False
    return states, True
