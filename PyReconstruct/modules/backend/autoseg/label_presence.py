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

import itertools

import numpy as np
import zarr

NOT_IN_VOLUME = "Not in volume"
NO_LABELS = "No labels"
LABELED = "Labeled"
UNREADABLE = "Unreadable"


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
    grid = [range(-(-n // c)) for n, c in zip(array.shape, array.chunks)]
    empty_fill = array.fill_value in (0, None)
    other_axes = tuple(i for i in range(array.ndim) if i != zaxis)

    slices = section_slices(placement, depth)
    states = {
        snum: NOT_IN_VOLUME for snum in placement.sections if snum not in slices
    }
    if report and states:
        report(dict(states))

    stored = stored_chunks(array)
    by_chunk = {}
    for snum, zi in slices.items():
        by_chunk.setdefault(zi // zchunk, {})[snum] = zi - (zi // zchunk) * zchunk

    for zc in sorted(by_chunk):
        wanted = by_chunk[zc]  # {section: slice within the chunk}
        open_slices = set(wanted.values())
        failed = False
        lists = list(grid)
        lists[zaxis] = [zc]
        for coords in itertools.product(*lists):
            if canceled is not None and canceled.is_set():
                return states
            present = (
                coords in stored if stored is not None
                else chunk_stored(array, coords)
            )
            if not present and empty_fill:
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


def scan_overlay(fp, group, placement, report=None, canceled=None):
    """scan_label_slices on a labels array opened read-only from its folder.

    Never raises. An array that cannot be opened or read makes every section
    without a state yet unreadable; with no array to measure, a section past
    its depth cannot be told apart, so it is unreadable too.

    Params:
        fp (str): the zarr folder
        group (str): the labels array in it
        placement, report, canceled: as scan_label_slices
    """
    states = {}

    def keep(found):
        states.update(found)
        if report:
            report(found)

    try:
        array = zarr.open(fp, mode="r")[group]
        scan_label_slices(array, placement, keep, canceled)
    except Exception:
        if canceled is not None and canceled.is_set():
            return states
        keep({
            snum: (
                NOT_IN_VOLUME if placement.slice_index(snum) is None
                else UNREADABLE
            )
            for snum in placement.sections if snum not in states
        })
    return states
