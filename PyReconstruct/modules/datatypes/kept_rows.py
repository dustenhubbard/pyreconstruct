"""What a section keeps from its last save, so that the next one does the slow
work only for the traces that changed.

Once a series has an edit, every section change saves the section it leaves,
and the B section if one is open, and most commands on traces save them first.
Most of their traces are the same as at the save before. A save still looks at
every trace, so a change made by a script counts like any other. It writes a
trace's row again only when the trace is not made of the very same objects as
before (`Trace.keptRow`). It checks a row of the columnar store when it wrote
that trace's row again, or when the store's row is not as the last save left
it. When those are too many, it rebuilds the store instead (`rowsToCheck`).

This is only for speed, so when in doubt nothing is kept. A save takes the last
one's `KeptRows` out as it starts, and puts its own in the section as the last
thing it does (`Section._afterWrite`). A save that fails or is stopped part-way
keeps nothing, and the next one does all the work again. So it does after a
save that found the store wrong, or with other code let in
(`Section.before_replace`).

The rows are made before the file is written and the store is checked after it.
An edit through `Section` raises the store's generation. The save notes that
number before its first row, and compares it just before it checks the store
and again just before it puts its rows in the section. If it moved, nothing is
kept. An edit made on a trace alone meanwhile is not looked for: it is assumed
that nothing makes one while its section is saved.
"""

from operator import is_
from typing import Optional

from PyReconstruct.modules.constants.fast_json import orjson_dumps

from .columnar_store import CheckedColumns, SectionColumns


class KeptRows():
    """The rows one save wrote, and the store's columns as it checked them."""

    def __init__(self, last : "Optional[KeptRows]", generation : Optional[int]):
        """Start a save, before its first row is made.

            Params:
                last (KeptRows): the rows of the section's last save, or None
                generation (int): the generation of the section's store, or
                    None without one. Each edit through `Section` raises it,
                    and a store the section rebuilds starts higher
        """
        self.last = last
        self.generation = generation
        ## {Trace: its keptRow, or None for a row that cannot be kept}
        self.rows : dict = {}
        ## [(contour name, [its traces' keptRows]), ...] in the order written
        self.contours : list = []
        ## the JSON of everything in the section but its contours
        self.rest : Optional[bytes] = None
        ## sectionFileDigest of the bytes, once it was needed
        self.digest : Optional[bytes] = None
        self.checked : Optional[CheckedColumns] = None

    def contourRows(self, name, traces) -> list:
        """The rows to write for a contour, kept ones as ready JSON.

            Params:
                name (str): the contour's name
                traces (iterable): its traces
        """
        before = {} if self.last is None else self.last.rows
        written, contour = [], []
        for trace in traces:
            row, self.rows[trace] = trace.keptRow(before.get(trace))
            contour.append(self.rows[trace])
            written.append(row)
        self.contours.append((name, contour))
        return written

    def noteRest(self, section_data : dict):
        """Note the rest of the section, and take the last save's digest if
        this one writes the same bytes.

        The bytes come from the contours' names, their rows and the rest, so
        they are the same when all three are.

            Params:
                section_data (dict): what `Section.getDict` gave for this save
        """
        try:
            self.rest = orjson_dumps({k: v for k, v in section_data.items() if k != "contours"})
        except Exception:
            return
        last = self.last
        if last is not None and last.rest == self.rest and self._sameContours(last):
            self.digest = last.digest

    def _sameContours(self, last : "KeptRows") -> bool:
        return len(last.contours) == len(self.contours) and all(
            was_name is name and len(was) == len(rows)
            and None not in rows and all(map(is_, was, rows))
            for (was_name, was), (name, rows) in zip(last.contours, self.contours)
        )

    def changedTraces(self) -> list:
        """The traces whose row is not the one the last save wrote."""
        before : dict = {} if self.last is None else self.last.rows
        return [
            trace for trace, kept in self.rows.items()
            if kept is None or before.get(trace) is not kept
        ]

    def finish(self, checked : CheckedColumns):
        """Note the store as checked, and let go of the last save's rows."""
        self.checked = checked
        self.last = None


def rowsToCheck(kept : KeptRows, checked : CheckedColumns, columns : SectionColumns,
                contours : dict, rows : dict, most : float) -> Optional[dict]:
    """The store's rows a save has to compare with their traces.

    Every other row matched its trace when the last save checked the store.
    The trace is made of the same objects as when that save made its rows, and
    the row is as it was at the check. No edit went through `Section` from
    before those rows were made until after the check, or nothing would have
    been kept. It is assumed that no trace changed alone in that time.

        Params:
            kept (KeptRows): this save's rows
            checked (CheckedColumns): the store as the last save checked it
            columns (SectionColumns): the section's store
            contours (dict): the section's contours
            rows (dict): the section's `{Trace: row}`
            most (float): the most rows worth checking one by one
        Returns:
            (dict): `{row: Trace}`, or None when a rebuild has to decide:
                there are more than `most`, this is another store, or it does
                not have each contour's traces in their order
    """
    if not checked.isOf(columns):
        return None
    changed_traces = kept.changedTraces()
    if len(changed_traces) > most:
        return None
    total = 0
    for name, contour in contours.items():
        if not contour.isEmpty():
            held = [rows.get(trace) for trace in contour]
            if held != columns.rowsForContour(name):
                return None
            total += len(held)
    if not total == len(columns) == len(rows):
        return None
    found = {rows[trace]: trace for trace in changed_traces}
    changed = checked.changedRows(columns, rows.values()).difference(found)
    if changed:
        found.update((row, trace) for trace, row in rows.items() if row in changed)
    return found if len(found) <= most else None
