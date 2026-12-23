"""Insert, Reorder and Delete sections through one section map.

No section file is renamed. The series file names each section's file
(section_map.py), and a renumbering is one write of it, so a stop at any point
leaves the working folder holding the whole old numbering or the whole new
one.

One oracle judges every case (``assert_whole``): a copy of the working folder,
opened fresh, is exactly the series before the operation or exactly the
series after it (every section's bytes once, the z-trace points in order,
which traces share an object id, the current section); the series in memory
is one of the same two; and the next write of the series file commits what
memory holds. The grid runs it with an interrupt at every line of the
operation and of the writes it makes, and checks that the interrupt came.
"""

import json
import os
import shutil
import signal
import sys
import threading
import time
from pathlib import Path

import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Section, Series
from PyReconstruct.modules.datatypes import series as series_module

FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"

# The operations the grid runs, on a saved copy of the fixture (five
# sections, 0 to 4, with z-traces). "gap" closes the hole a deleted section 1
# leaves; "cycle" sends three sections round a cycle and swaps two; "insert0"
# and "insert_end" are Insert section at 0 and past the last section;
# "delete" removes two sections, one of them current.
SHAPES = ("gap", "cycle", "insert0", "insert_end", "delete")
CYCLE = {0: 2, 1: 0, 2: 1, 3: 4, 4: 3}
#: the images in order after CYCLE
CYCLED = ["shapes_1.tif", "shapes_2.tif", "shapes_0.tif", "shapes_4.tif", "shapes_3.tif"]


def api(name):
    """A name in section_map, looked up when the test runs."""
    from PyReconstruct.modules.datatypes import section_map  # noqa: F401
    return getattr(sys.modules["PyReconstruct.modules.datatypes.section_map"], name)


def section_map_module():
    try:
        from PyReconstruct.modules.datatypes import section_map
    except ImportError:
        pytest.fail("no section map on this build")
    return section_map


def reopen(path):
    series = Series.openJser(str(path), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


@pytest.fixture
def sigint():
    """Python's own SIGINT handler, which raises KeyboardInterrupt."""
    assert threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, previous)


def prepare(folder, shape):
    """A saved copy of the fixture in folder, left open as a working folder."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "s.jser"
    shutil.copyfile(FIXTURE, path)
    series = reopen(path)
    if shape == "gap":
        series.deleteSections([1])
    series.current_section = 2
    series.saveJser()
    return path, series


def run(series, shape):
    if shape in ("gap", "cycle"):
        return series.reorderSections(None if shape == "gap" else dict(CYCLE))
    if shape == "insert0":
        return series.insertSection(0, "new.tif", 0.001, 0.05)
    if shape == "insert_end":
        return series.insertSection(6, "new.tif", 0.001, 0.05)
    return series.deleteSections([2, 3])


def id_groups(series):
    """Which (section, object) pairs share an object id. Ids are issued
    fresh at each open (object_ids.py), so the grouping is compared, not
    the numbers."""
    groups = {}
    for key, oid in series.data.object_ids.placed.items():
        groups.setdefault(oid, []).append(key)
    return sorted(sorted(keys) for keys in groups.values())


def memory(series):
    """The series as a handle holds it: each section's file bytes, by the
    handle's own index, the z-trace points in order, the object ids and the
    current section, as the handle has it. A section the store left as a
    stub is filled first (lazy_sections.py), so the bytes are the section's."""
    current = series.current_section
    return {
        "sections": {n: Path(series.presentSection(n)).read_bytes() for n in sorted(series.sections)},
        "ztraces": {n: list(map(tuple, t.points)) for n, t in sorted(series.ztraces.items())},
        "ids": id_groups(series),
        "current": current,
    }


def on_disk(path, series, where):
    """A copy of the .jser and the working folder, opened fresh."""
    where.mkdir()
    shutil.copyfile(path, where / path.name)
    shutil.copytree(series.getwdir(), where / Path(series.getwdir()).name)
    copy = reopen(where / path.name)
    try:
        return memory(copy)
    finally:
        copy.close()


def parsed(view):
    return {**view, "sections": {n: json.loads(b) for n, b in view["sections"].items()}}


def without_current(view):
    return {k: v for k, v in view.items() if k != "current"}


def assert_whole(path, series, before, after, scratch):
    """The one oracle. Returns "before" or "after", what memory holds."""
    disk = on_disk(path, series, scratch / "disk")
    assert disk in (before, after), "the folder holds neither numbering, whole"
    held = memory(series)
    if held["current"] not in series.sections:
        # A delete that took the current section: the series file names the
        # first section left, and the handle keeps the old number until the
        # caller moves the field off it (saveAfterRenumbering), as it does here.
        assert held["current"] == before["current"], "memory's current section is no section"
        series.current_section = min(series.sections)
        held = memory(series)
    assert held in (before, after), "memory holds neither numbering"
    which = "before" if held == before else "after"
    # the next write of the series file commits what memory holds
    series.save()
    committed = on_disk(path, series, scratch / "committed")
    assert committed == held
    return which


class Interrupt:
    """A tracer that raises KeyboardInterrupt before the at-th line run in
    the operation's own code (series.py, section.py, section_map.py,
    object_ids.py), as a SIGINT there would."""

    FILES = ("series.py", "section.py", "section_map.py", "object_ids.py", "lazy_sections.py")

    def __init__(self, at=None):
        self.at = at
        self.count = 0
        self.fired = False

    def _ours(self, frame):
        return frame.f_code.co_filename.endswith(self.FILES) and "datatypes" in frame.f_code.co_filename

    def __call__(self, frame, event, arg):
        if not self._ours(frame):
            return None
        return self.local

    def local(self, frame, event, arg):
        if event == "line" and not self.fired:
            self.count += 1
            if self.count == self.at:
                self.fired = True
                raise KeyboardInterrupt
        return self.local

    def run(self, fn):
        previous = sys.gettrace()
        sys.settrace(self)
        try:
            return fn()
        finally:
            sys.settrace(previous)


#: the current section after each clean run, from section 2 (prepare): its
#: new number, or for a delete that took it, the first section left
CURRENT_AFTER = {"gap": 1, "cycle": CYCLE[2], "insert0": 3, "insert_end": 2, "delete": 0}


@pytest.fixture(scope="module")
def outcomes(tmp_path_factory):
    """For each shape: the series before and after a clean run, and how many
    lines the run takes."""
    results = {}
    for shape in SHAPES:
        base = tmp_path_factory.mktemp(f"clean-{shape}")
        path, series = prepare(base / "s", shape)
        before = on_disk(path, series, base / "before")
        counter = Interrupt()
        counter.run(lambda: run(series, shape))
        live = series.current_section
        after = on_disk(path, series, base / "after")
        series.close()
        assert before != after
        results[shape] = (before, after, counter.count, live)
    return results


@pytest.mark.parametrize("shape", SHAPES)
def test_each_operation_carries_the_current_section(shape, outcomes):
    """The section shown before the run is still the one shown after it, under
    its new number, in memory and in the series file."""
    before, after, _, live = outcomes[shape]
    # Delete leaves moving off a deleted current section to its caller
    held = 2 if shape == "delete" else CURRENT_AFTER[shape]
    assert (before["current"], live, after["current"]) == (2, held, CURRENT_AFTER[shape])


#: more lines than any operation runs (test_grid_bound_covers_every_line)
GRID_BOUND = 1200
#: the fast suite stops at every STRIDE-th line; the full grid is slow
STRIDE = 23


def grid_points():
    """(shape, line) for every line up to GRID_BOUND; lines past a shape's
    count are skipped. All but every STRIDE-th line are marked slow."""
    return [
        pytest.param(shape, at, marks=() if at % STRIDE == 1 else pytest.mark.slow)
        for shape in SHAPES for at in range(1, GRID_BOUND + 1)
    ]


def test_grid_bound_covers_every_line(outcomes):
    assert all(count < GRID_BOUND for _, _, count, _ in outcomes.values())


@pytest.mark.parametrize("shape,at", grid_points())
def test_grid_interrupt_at_every_line_leaves_one_numbering_whole(
    shape, at, outcomes, tmp_path, sigint
):
    before, after, count, _ = outcomes[shape]
    if at > count:
        pytest.skip(f"{shape} runs {count} lines")
    path, series = prepare(tmp_path / "s", shape)
    try:
        assert on_disk(path, series, tmp_path / "start") == before
        interrupt = Interrupt(at)
        with pytest.raises(KeyboardInterrupt):
            interrupt.run(lambda: run(series, shape))
        assert interrupt.fired
        assert_whole(path, series, before, after, tmp_path)
    finally:
        series.close()


@pytest.mark.parametrize("current,whole", [(2, True), (3, False), (-1, False)], ids=["deleted_current", "other_deleted", "no_section"])
def test_the_oracle_allows_only_the_deleted_current_section(tmp_path, outcomes, current, whole):
    """After Delete takes the current section (2), the handle may still hold
    2 until its caller moves on; any other number the series lacks fails."""
    before, after, _, _ = outcomes["delete"]
    path, series = prepare(tmp_path / "s", "delete")
    try:
        run(series, "delete")
        series.current_section = current
        if whole:
            assert assert_whole(path, series, before, after, tmp_path) == "after"
        else:
            with pytest.raises(AssertionError):
                assert_whole(path, series, before, after, tmp_path)
    finally:
        series.close()


@pytest.mark.parametrize("shape", SHAPES)
def test_clean_run_and_reopen(shape, outcomes, tmp_path):
    """Each operation finishes as on main: the .jser it saves opens to the new
    numbering, and the working folder's map stays out of it."""
    before, after, _, _ = outcomes[shape]
    path, series = prepare(tmp_path / "s", shape)
    run(series, shape)
    series.saveJser()
    series.close()
    saved = json.loads(path.read_bytes())
    assert "section_files" not in saved["series"]
    reopened = reopen(path)
    try:
        # through the .jser, so each section's contents, not its bytes
        assert parsed(without_current(memory(reopened))) == parsed(without_current(after))
    finally:
        reopened.close()


def numbered(folder):
    return sorted(p.name for p in Path(folder).iterdir() if p.name.rpartition(".")[2].isdigit())


def test_reorder_moves_no_file(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    files = {p.name: p.read_bytes() for p in folder.iterdir() if p.name.rpartition(".")[2].isdigit()}
    series.reorderSections(dict(CYCLE))
    marker = f"s.{api('MARKER_NUMBER')}"
    now = {p.name: p.read_bytes() for p in folder.iterdir() if p.name.rpartition(".")[2].isdigit()}
    assert {k: v for k, v in now.items() if k != marker} == files
    series.close()


# --- a section save already under way writes its own file ------------------

def other_reorders(b):
    b.reorderSections(dict(CYCLE), save=False)
    return b.saveAfterRenumbering


def other_deletes_it_and_inserts(b):
    b.deleteSections([4])
    b.insertSection(0, "new.tif", 0.001, 0.05)
    return lambda: None


@pytest.mark.parametrize("held, other, srcs", [
    (2, other_reorders, CYCLED),
    (4, other_deletes_it_and_inserts, ["new.tif", "shapes_0.tif", "shapes_1.tif", "shapes_2.tif", "shapes_3.tif"]),
])
def test_a_section_write_under_way_while_another_handle_renumbers(tmp_path, held, other, srcs):
    """Handle A is in the middle of writing a section when handle B, on the
    same working folder, renumbers. A's write finishes into the file it was
    read from: no section of B's but that one changes, and a section B
    deleted stays deleted."""
    path, a = prepare(tmp_path / "s", "cycle")
    folder = Path(a.hidden_dir)
    section = a.loadSection(held)
    src = section.src
    b = reopen(path)
    write = section._writeFile
    seen = {}

    def during(data):
        seen["finish"] = other(b)
        seen["others"] = {name: (folder / name).read_bytes() for n, name in b.sections.items()
                          if b.loadSection(n).src != src}
        write(data)

    try:
        section.thickness = 0.123
        section._writeFile = during
        section.save()
        seen["finish"]()
        assert {name: (folder / name).read_bytes() for name in seen["others"]} == seen["others"]
        fresh = reopen(path)
        try:
            loaded = [fresh.loadSection(n) for n in sorted(fresh.sections)]
            assert [s.src for s in loaded] == srcs
            assert [s.src for s in loaded if s.thickness == 0.123] == [src][:srcs.count(src)]
        finally:
            fresh.leave_open = True
            fresh.close()
    finally:
        b.leave_open = True
        b.close()
        a.close()


def test_section_save_after_reorder_on_the_same_handle_takes_the_new_number(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    section = series.loadSection(2)
    src = section.src
    series.reorderSections(dict(CYCLE))
    section.save()
    assert section.n == CYCLE[2]
    assert series.loadSection(CYCLE[2]).src == src
    series.close()


# --- the lists are emptied before the numbers change ----------------------

def table_rows(table, column):
    rows = {}
    for r in range(table.rowCount()):
        rows[int(table.item(r, 0).text().split()[0])] = table.item(r, column).text()
    return rows


@pytest.mark.gui
@pytest.mark.parametrize("operation", ["insert", "reorder", "delete"])
@pytest.mark.parametrize("stop", ["recreateTables", "createTable"])
def test_an_interrupt_in_the_rebuild_leaves_no_stale_row(
    main_window, gui_dialogs, operation, stop, sigint
):
    """A SIGINT as the rebuild starts, or as it builds the list: every row
    the Section list shows names its section by the number it has now."""
    from test_section_renumber_unsaved import open_section_table, select_section, tag_sections

    window = main_window
    series = window.series
    tag_sections(window)
    window.seriesModified(True)
    widget = open_section_table(window)
    headers = [widget.table.horizontalHeaderItem(c).text() for c in range(widget.table.columnCount())]
    column = headers.index("Image Source")
    if operation == "insert":
        select_section(widget, 0)
        gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))
        act = widget.insertSection
    elif operation == "reorder":
        series.deleteSections([1])
        window.field.table_manager.recreateTables(refresh_data=True)
        act = widget.reorderSections
    else:
        select_section(widget, 2)
        act = widget.deleteSections
    calls = []

    def trace(frame, event, arg):
        if event == "call" and frame.f_code.co_name == stop:
            calls.append(frame)
            if len(calls) == 1:
                raise KeyboardInterrupt
        return None

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        try:
            act()
        except KeyboardInterrupt:
            pass
    finally:
        sys.settrace(previous)
    assert calls
    rows = table_rows(widget.table, column) if widget.table is not None else {}
    folder = Path(series.hidden_dir)
    for snum, shown in rows.items():
        assert snum in series.sections
        on_file = json.loads((folder / series.sections[snum]).read_bytes())["src"]
        assert shown == on_file, f"row {snum} shows {shown}, the section is {on_file}"


@pytest.mark.gui
@pytest.mark.parametrize("operation", ["insert", "reorder", "delete"])
def test_an_interrupt_in_the_renumbering_still_rebuilds_the_list(
    main_window, gui_dialogs, operation, sigint
):
    """A SIGINT before the numbers switch: the operation stops, and the
    Section list it emptied is rebuilt with every section, not left empty."""
    from test_section_renumber_unsaved import open_section_table, select_section, tag_sections

    window = main_window
    series = window.series
    tag_sections(window)
    window.seriesModified(True)
    widget = open_section_table(window)
    if operation == "insert":
        select_section(widget, 0)
        gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))
        act = widget.insertSection
    elif operation == "reorder":
        series.deleteSections([1])
        window.field.table_manager.recreateTables(refresh_data=True)
        act = widget.reorderSections
    else:
        select_section(widget, 2)
        act = widget.deleteSections
    calls = []

    def trace(frame, event, arg):
        if event == "call" and frame.f_code.co_name == "_switchNumbers":
            calls.append(frame)
            raise KeyboardInterrupt
        return None

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        with pytest.raises(KeyboardInterrupt):
            act()
    finally:
        sys.settrace(previous)
    assert calls
    assert widget.table.rowCount() == len(series.sections)


# --- a closed handle starts no operation -----------------------------------

@pytest.mark.parametrize("shape", SHAPES)
def test_a_closed_handle_changes_nothing_in_a_reopened_folder(tmp_path, shape):
    path, old = prepare(tmp_path / "s", shape)
    old.close()
    new = reopen(path)
    folder = Path(new.hidden_dir)
    files = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
    try:
        with pytest.raises(series_module.SeriesClosedError):
            run(old, shape)
        assert {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == files
    finally:
        new.close()


# --- no lock; an interrupted operation leaves nothing to release -----------

@pytest.mark.parametrize("shape", SHAPES)
def test_after_an_interrupt_the_same_handle_and_a_new_one_both_work(tmp_path, shape, outcomes, sigint):
    before, after, count, _ = outcomes[shape]
    path, series = prepare(tmp_path / "s", shape)
    try:
        Interrupt(count // 2).run(lambda: run(series, shape))
    except KeyboardInterrupt:
        pass
    series.reorderSections()
    series.saveJser()
    other = reopen(path)
    other.leave_open = True
    other.close()
    series.close()


# --- a failed Insert deletes nothing ---------------------------------------

def test_a_stopped_insert_leaves_its_file_edited_or_not(tmp_path, sigint):
    """Insert stops after its file exists. Another program edits that file.
    Nothing removes it, and the series does not name it."""
    path, series = prepare(tmp_path / "s", "insert0")
    folder = Path(series.hidden_dir)
    created = []
    original = Section.new

    def new_then_stop(*args, **kwargs):
        original(*args, **kwargs)
        created.extend(set(numbered(folder)) - set(series.sections.values()))
        for name in created:
            if name != f"s.{api('MARKER_NUMBER')}":
                (folder / name).write_bytes(b'{"edited": true}')  # another program
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Section, "new", staticmethod(new_then_stop))
        with pytest.raises(KeyboardInterrupt):
            series.insertSection(0, "new.tif", 0.001, 0.05)
    new_files = [n for n in created if n != f"s.{api('MARKER_NUMBER')}"]
    assert len(new_files) == 1
    series.save()
    series.saveJser()
    assert (folder / new_files[0]).read_bytes() == b'{"edited": true}'
    assert new_files[0] not in series.sections.values()
    series.close()


def test_a_failed_insert_never_removes_a_file(tmp_path):
    """Insert fails after its file exists, and another program puts a file
    in its place: no removal reaches the working folder."""
    path, series = prepare(tmp_path / "s", "insert0")
    folder = Path(series.hidden_dir)
    removed = []
    original_remove = os.remove

    def watch(p, *args, **kwargs):
        if Path(p).parent == folder:
            removed.append(Path(p).name)
            # another program has just replaced the new file
            Path(p).write_bytes(b"replacement")
            return None
        return original_remove(p, *args, **kwargs)

    def failing_ids(ids, d):
        raise OSError(5, "injected failure after the new file exists")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "remove", watch)
        patch.setattr(type(series.data.object_ids), "renumber", failing_ids)
        with pytest.raises(OSError):
            series.insertSection(0, "new.tif", 0.001, 0.05)
    assert removed == []
    series.close()


# --- the map's check: it can only refuse ------------------------------------

def mapped_folder(tmp_path):
    """A working folder left with a map, as after a renumbering and a crash."""
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    return path, folder


def edit_map(folder, change):
    ser = folder / "s.ser"
    data = json.loads(ser.read_bytes())
    change(data)
    ser.write_text(json.dumps(data))


def files_of(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


def test_a_crash_after_the_commit_reopens_the_new_numbering(tmp_path, outcomes):
    path, folder = mapped_folder(tmp_path)
    series = reopen(path)
    try:
        assert memory(series) == outcomes["cycle"][1]
    finally:
        series.close()


@pytest.mark.parametrize("damage", [
    "missing", "twice", "two_prefixes", "not_a_dict", "bad_value", "empty", "marker_named",
])
def test_a_map_that_cannot_be_used_refuses_the_open_and_changes_nothing(tmp_path, damage):
    path, folder = mapped_folder(tmp_path)
    marker = api("MARKER_NUMBER")
    if damage == "missing":
        edit_map(folder, lambda d: d["section_files"].__setitem__("4", 77))
        expected = api("MAP_FILE_MISSING").format(section=4, name="s.77")
    elif damage == "twice":
        edit_map(folder, lambda d: d["section_files"].__setitem__("4", d["section_files"]["3"]))
        expected = api("MAP_UNREADABLE").format(ser="s.ser")
    elif damage == "two_prefixes":
        number = json.loads((folder / "s.ser").read_bytes())["section_files"]["4"]
        shutil.copyfile(folder / f"s.{number}", folder / f"t.{number}")
        expected = api("MAP_FILE_AMBIGUOUS").format(number=number, section=4)
    elif damage == "not_a_dict":
        edit_map(folder, lambda d: d.__setitem__("section_files", [0, 1, 2]))
        expected = api("MAP_UNREADABLE").format(ser="s.ser")
    elif damage == "bad_value":
        edit_map(folder, lambda d: d["section_files"].__setitem__("4", "3"))
        expected = api("MAP_UNREADABLE").format(ser="s.ser")
    elif damage == "empty":
        edit_map(folder, lambda d: d.__setitem__("section_files", {}))
        expected = api("MAP_UNREADABLE").format(ser="s.ser")
    else:
        edit_map(folder, lambda d: d["section_files"].__setitem__("4", marker))
        expected = api("MAP_UNREADABLE").format(ser="s.ser")
    files = files_of(folder)
    with pytest.raises(series_module.SeriesOpenError) as refused:
        reopen(path)
    assert refused.value.problem == expected
    assert str(refused.value) == f"{api('MAP_UNUSABLE')}\n\n{expected}\n\n{folder}"
    assert files_of(folder) == files


@pytest.mark.parametrize("case", ["two_files", "three_files", "unreadable_list"])
def test_more_than_one_file_with_a_mapped_number_is_named_in_the_refusal(tmp_path, case):
    """Two or three files in the folder with the file number the map gives
    section 4 (another prefix, or the same one zero-padded): the window's
    check and the open name that number and that section. A map that
    cannot be read still gives the list-of-files line."""
    path, folder = mapped_folder(tmp_path)
    number = json.loads((folder / "s.ser").read_bytes())["section_files"]["4"]
    if case == "unreadable_list":
        edit_map(folder, lambda d: d.__setitem__("section_files", [0, 1, 2]))
        expected = "The list of section files in s.ser could not be read."
    else:
        others = [f"t.{number}", f"s.0{number}"][:1 if case == "two_files" else 2]
        for name in others:
            shutil.copyfile(folder / f"s.{number}", folder / name)
        assert len(api("listing")(str(folder))[number]) == 1 + len(others)
        expected = (
            f"More than one file in the working folder has file number {number}."
            " PyReconstruct cannot tell which file belongs to section 4."
        )
    files = files_of(folder)
    assert api("problemIn")(str(folder / "s.ser")) == expected
    with pytest.raises(series_module.SectionMapError) as refused:
        reopen(path)
    assert refused.value.problem == expected
    assert str(refused.value) == f"{api('MAP_UNUSABLE')}\n\n{expected}\n\n{folder}"
    assert files_of(folder) == files


def test_a_file_the_map_does_not_name_is_no_section(tmp_path, outcomes):
    path, folder = mapped_folder(tmp_path)
    shutil.copyfile(folder / "s.0", folder / "s.50")
    series = reopen(path)
    try:
        assert 50 not in series.sections
        assert memory(series) == outcomes["cycle"][1]
    finally:
        series.close()


def test_a_folder_with_no_map_reads_as_before(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    series.leave_open = True
    series.close()
    folder = Path(series.hidden_dir)
    assert "section_files" not in json.loads((folder / "s.ser").read_bytes())
    again = reopen(path)
    try:
        assert again.sections == {n: f"s.{n}" for n in range(5)}
    finally:
        again.close()


# --- the marker: an older build fails loudly ------------------------------

def test_the_first_map_comes_with_a_marker_an_older_reader_fails_on(tmp_path):
    path, folder = mapped_folder(tmp_path)
    marker = folder / f"s.{api('MARKER_NUMBER')}"
    assert marker.read_text() == api("MARKER_TEXT")
    # what v1.26.0 does with a working folder: every numbered file is a
    # section, read as JSON (Series.openJser, MainWindow._scanHiddenSeriesDir)
    with pytest.raises(ValueError):
        for name in sorted(os.listdir(folder)):
            if name.rpartition(".")[2].isnumeric():
                json.loads((folder / name).read_bytes())


def test_a_session_that_never_renumbers_writes_no_marker_and_no_map(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    series.saveJser()
    folder = Path(series.hidden_dir)
    assert numbered(folder) == [f"s.{n}" for n in range(5)]
    assert "section_files" not in json.loads((folder / "s.ser").read_bytes())
    series.close()


# --- Delete: out of the map, its file kept until Close ---------------------

def test_delete_removes_no_file(tmp_path):
    path, series = prepare(tmp_path / "s", "delete")
    folder = Path(series.hidden_dir)
    removed = []
    original_remove, original_unlink = os.remove, os.unlink

    def watch(original):
        def call(p, *args, **kwargs):
            if Path(p).parent == folder:
                removed.append(Path(p).name)
            return original(p, *args, **kwargs)
        return call

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "remove", watch(original_remove))
        patch.setattr(os, "unlink", watch(original_unlink))
        series.deleteSections([2, 3])
        series.saveJser()
    assert [name for name in removed if name.rpartition(".")[2].isdigit()] == []
    series.close()


def test_delete_whose_series_write_fails_keeps_every_file(tmp_path, monkeypatch):
    path, series = prepare(tmp_path / "s", "delete")
    folder = Path(series.hidden_dir)
    files = files_of(folder)

    def no_write(fp, data):
        raise OSError(5, "injected write failure", fp)

    monkeypatch.setattr(series_module, "_atomicWrite", no_write)
    monkeypatch.setattr(series, "_saveFailed", lambda *args: None)
    series.deleteSections([2, 3])
    monkeypatch.undo()
    assert {k: v for k, v in files_of(folder).items() if k in files} == files
    assert sorted(series.sections) == [0, 1, 4]
    series.save()
    assert (folder / "s.2").read_bytes() == files["s.2"] and (folder / "s.3").read_bytes() == files["s.3"]
    series.close()


# --- Save As keeps the map's file numbers ---------------------------------

def test_save_as_after_a_reorder_renames_the_prefix_and_keeps_the_map(tmp_path, outcomes):
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    other = tmp_path / "s" / "t.jser"
    series.saveAs(str(other))
    folder = Path(series.hidden_dir)
    assert folder.name == ".t"
    assert all(name.startswith("t.") for name in series.sections.values())
    series.leave_open = True
    series.close()
    reopened = reopen(other)
    try:
        assert without_current(memory(reopened)) == without_current(outcomes["cycle"][1])
    finally:
        reopened.close()
    saved = json.loads(other.read_bytes())
    assert "section_files" not in saved["series"]


# --- two handles: a save never mixes two views -----------------------------

def test_a_save_refuses_a_series_file_another_handle_renumbered_in_between(tmp_path):
    path, a = prepare(tmp_path / "s", "cycle")
    b = reopen(path)
    saved = path.read_bytes()
    notices = []
    a.setNotifier(type("N", (), {"notify": lambda self, m: notices.append(m) or True})())
    original_save = a.save

    def save_then_other():
        original_save()
        b.reorderSections(dict(CYCLE))  # another handle's write comes between

    a.save = save_then_other
    try:
        with pytest.raises(series_module.SeriesSaveError):
            a.saveJser()
        assert notices == [api("SAVE_OTHER_NUMBERING").format(path=str(path))]
        assert path.read_bytes() == saved
    finally:
        b.leave_open = True
        b.close()
        a.close()


def test_an_old_handle_saving_after_another_reorders_leaves_its_own_view_whole(tmp_path, outcomes):
    """The last whole view wins, as on main: A, opened before B renumbered,
    saves; the folder is A's numbering, whole."""
    path, a = prepare(tmp_path / "s", "cycle")
    b = reopen(path)
    b.reorderSections(dict(CYCLE))
    a.save()
    seen = on_disk(path, a, tmp_path / "after")
    assert without_current(seen) == without_current(outcomes["cycle"][0])
    b.leave_open = True
    b.close()
    a.close()


def test_an_open_during_a_renumbering_changes_nothing(tmp_path, outcomes):
    """A second open, between the switch in memory and the commit, sees the
    old numbering and moves no file."""
    path, a = prepare(tmp_path / "s", "cycle")
    folder = Path(a.hidden_dir)
    a.reorderSections(dict(CYCLE), save=False)
    files = files_of(folder)
    b = reopen(path)
    try:
        assert memory(b) == outcomes["cycle"][0]
        assert files_of(folder) == files
    finally:
        b.leave_open = True
        b.close()
    a.saveAfterRenumbering()
    assert without_current(on_disk(path, a, tmp_path / "after")) == without_current(outcomes["cycle"][1])
    a.close()


def test_insert_refuses_a_file_that_appears_at_its_number(tmp_path):
    """Another program creates a file at the number Insert picked, after it
    looked: Insert creates nothing over it and
    says so; the file is untouched and no section."""
    path, series = prepare(tmp_path / "s", "insert0")
    folder = Path(series.hidden_dir)
    smap = section_map_module()
    original = smap.nextFileNumber

    def taken(folder_, sections):
        number = original(folder_, sections)
        (folder / f"s.{number}").write_bytes(b"theirs")
        return number

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(smap, "nextFileNumber", taken)
        with pytest.raises(FileExistsError) as refused:
            series.insertSection(0, "new.tif", 0.001, 0.05)
    assert any(
        note.startswith(smap.INSERT_WRITE_FAILED.split("{")[0])
        for note in getattr(refused.value, "__notes__", [])
    )
    theirs = [p for p in folder.iterdir() if p.is_file() and p.read_bytes() == b"theirs"]
    assert len(theirs) == 1 and theirs[0].name not in series.sections.values()
    assert sorted(series.sections) == [0, 1, 2, 3, 4]
    series.close()


# --- the window: the refusal dialog ----------------------------------------

@pytest.mark.gui
@pytest.mark.parametrize("answer", [True, False])
def test_the_window_offers_the_last_save_for_a_map_it_cannot_use(
    tmp_path, answer, monkeypatch, qapp
):
    from PyReconstruct.modules.gui.main import main_window as mw_module

    path, folder = mapped_folder(tmp_path)
    edit_map(folder, lambda d: d["section_files"].__setitem__("4", 77))
    files = files_of(folder)
    asked = []

    def answer_box(parent, text):
        asked.append(text)
        return answer

    monkeypatch.setattr(mw_module, "sectionMapNotify", answer_box)
    monkeypatch.setattr(mw_module, "unsavedNotify", lambda *a, **k: pytest.fail("asked the unsaved-version question"))
    window = mw_module.MainWindow.__new__(mw_module.MainWindow)
    window.series = object()  # not the first open: no exit
    result = window._recoverUnsavedSeries(str(path))
    smap = section_map_module()
    problem = smap.MAP_FILE_MISSING.format(section=4, name="s.77")
    assert len(asked) == 1
    assert asked[0].startswith(f"{smap.MAP_UNUSABLE}\n\n{problem}\n\n")
    if answer:
        assert result is None
        assert not folder.exists()
        asides = [p for p in folder.parent.iterdir() if p.name.startswith(".s.unopened-")]
        assert len(asides) == 1 and files_of(asides[0]) == files
        assert smap.MAP_OPEN_LAST_SAVED.format(aside=str(asides[0])) in asked[0]
    else:
        assert result is mw_module._OPEN_ABORTED
        assert files_of(folder) == files


NOT_MOVED = "PyReconstruct could not move the working folder aside, so the last saved version was not opened."
NOT_MOVED_KEEP = (
    "Do not delete the working folder. It may contain unsaved changes. Check that you"
    " have permission to rename folders where the series is saved, then try opening"
    " the series again."
)


@pytest.mark.parametrize("fails", ["move", "free_name"])
def test_a_folder_that_cannot_be_moved_aside_opens_nothing_and_stays(
    tmp_path, monkeypatch, qapp, fails
):
    """Open last saved, but the folder cannot be moved aside (the move fails,
    or no free name beside it can be found): the notice says so first, then
    gives the system's error and the folder's path. The open stops, the last
    save is not read, and the folder stays where it was, whole."""
    from PyReconstruct.modules.gui.main import main_window as mw_module

    path, folder = mapped_folder(tmp_path)
    edit_map(folder, lambda d: d["section_files"].__setitem__("4", 77))
    files = files_of(folder)
    notices = []
    monkeypatch.setattr(mw_module, "sectionMapNotify", lambda parent, text: True)
    monkeypatch.setattr(mw_module, "notify", notices.append)
    monkeypatch.setattr(mw_module.Series, "openJser", lambda *a, **k: pytest.fail("the last save was opened"))
    if fails == "move":
        error = PermissionError(13, "injected: cannot move", str(folder))

        def refuse(src, dst):
            raise error

        monkeypatch.setattr(mw_module.os, "rename", refuse)
    else:
        error = FileExistsError(17, "injected: no free name", str(folder) + ".unopened-x")

        def taken(folder):
            raise error

        monkeypatch.setattr(section_map_module(), "asideName", taken)
    window = mw_module.MainWindow.__new__(mw_module.MainWindow)
    window.series = object()  # not the first open: no exit
    result = window._acquireSeries(str(path))
    assert result is mw_module._OPEN_ABORTED
    assert notices == [f"{NOT_MOVED}\n\n{NOT_MOVED_KEEP}\n\n{error}\n\n{folder}"]
    # in that order: the sentence, the advice, the system's error, the folder
    text = notices[0]
    assert text.startswith(NOT_MOVED)
    assert text.index(NOT_MOVED_KEEP) < text.index(str(error)) < text.rindex(str(folder))
    assert files_of(folder) == files


# --- a stub left unnamed is not filled --------------------------------------

def test_a_resumed_folder_fills_only_the_files_its_map_names(tmp_path):
    """A file the map no longer names (a deleted section's, kept until
    Close) that starts as a stub no source holds does not set the folder aside."""
    from PyReconstruct.modules.datatypes import lazy_sections

    path, folder = mapped_folder(tmp_path)
    (folder / "s.40").write_bytes(lazy_sections.MAGIC + b"not a stub body")
    (folder / lazy_sections.MARKER).write_text("{}")
    files = files_of(folder)
    assert lazy_sections.presentFolder(str(folder), str(path))
    assert folder.is_dir()
    assert {k: v for k, v in files_of(folder).items() if k != lazy_sections.MARKER} == {
        k: v for k, v in files.items() if k != lazy_sections.MARKER
    }


@pytest.mark.gui
def test_the_section_list_says_insert_changed_nothing_when_its_file_cannot_be_written(
    main_window, gui_dialogs, monkeypatch
):
    from test_section_renumber_unsaved import open_section_table, select_section

    series = main_window.series
    before = dict(series.sections)
    widget = open_section_table(main_window)
    select_section(widget, 0)
    gui_dialogs.responses.append((["new.tif", 0, 0.00254, 0.05], True))

    def no_room(*args, **kwargs):
        raise OSError(28, "injected disk full")

    monkeypatch.setattr(Section, "new", staticmethod(no_room))
    widget.insertSection()
    smap = section_map_module()
    assert gui_dialogs.notices == [smap.INSERT_WRITE_FAILED.format(error=OSError(28, "injected disk full"))]
    assert series.sections == before
    assert widget.table.rowCount() == len(before)


# --- until Close, the folder only gains files --------------------------------

def test_a_section_held_across_delete_and_insert_writes_only_its_own_file(tmp_path):
    """A section loaded before Delete took it out saves after an Insert: it
    writes nothing, and the inserted section keeps its own file."""
    path, series = prepare(tmp_path / "s", "cycle")
    held = series.loadSection(4)
    series.deleteSections([4])
    series.insertSection(0, "new.tif", 0.001, 0.05)
    held.thickness = 0.123
    held.save()
    series.saveJser()
    try:
        assert series.loadSection(0).src == "new.tif"
        saved = json.loads(path.read_bytes())["sections"]
        assert [s["src"] for s in saved] == [
            "new.tif", "shapes_0.tif", "shapes_1.tif", "shapes_2.tif", "shapes_3.tif",
        ]
    finally:
        series.close()


@pytest.mark.parametrize("deleted", range(5))
def test_insert_after_delete_takes_a_file_number_the_folder_never_had(tmp_path, deleted):
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    ever = set(numbered(folder))
    series.deleteSections([deleted])
    ever |= set(numbered(folder))
    series.current_section = min(series.sections)  # the caller moves off a deleted section
    series.insertSection(0, "new.tif", 0.001, 0.05)
    try:
        assert series.sections[0] not in ever
    finally:
        series.close()


def test_delete_leaves_its_file_until_close(tmp_path):
    path, series = prepare(tmp_path / "s", "delete")
    folder = Path(series.hidden_dir)
    files = files_of(folder)
    series.deleteSections([2, 3])
    series.saveJser()
    now = files_of(folder)
    assert all(now.get(name) == data for name, data in files.items() if name in numbered(folder))
    assert set(numbered(folder)) >= {f"s.{n}" for n in range(5)}
    assert sorted(series.sections) == [0, 1, 4]
    series.close()
    assert not folder.exists()


def test_insert_never_takes_the_markers_number(tmp_path):
    """A stray file numbered just below the marker: Insert takes the number
    after the marker's, and the marker is untouched."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    marker = api("MARKER_NUMBER")
    (folder / f"alt.{marker - 1}").write_text("other")
    series.insertSection(0, "new.tif", 0.001, 0.05)
    try:
        assert series.sections[0] == f"s.{marker + 1}"
        assert (folder / f"s.{marker}").read_text() == api("MARKER_TEXT")
    finally:
        series.close()


# --- two handles on one folder: a fresh open is one handle's view, whole ------

@pytest.mark.parametrize("shape", ["cycle", "insert0", "delete"])
@pytest.mark.parametrize("other_mapped", [False, True])
@pytest.mark.parametrize("write", ["save", "saveJser"])
@pytest.mark.parametrize("order", ["renumber_first", "save_first"])
def test_two_handles_leave_one_handles_view_whole(tmp_path, shape, other_mapped, write, order):
    """Handle A saves and handle B renumbers, in either order, with A
    opened before the folder's first map or after it. A fresh open of the
    folder is exactly A's view or exactly B's."""
    path, a = prepare(tmp_path / "s", shape)
    if other_mapped:
        a.reorderSections()  # the folder's first map, no number changes
    b = reopen(path)
    try:
        if order == "renumber_first":
            run(b, shape)
            getattr(a, write)()
        else:
            getattr(a, write)()
            run(b, shape)
        if b.current_section not in b.sections:
            b.current_section = min(b.sections)  # as the caller moves off a deleted one
        views = (memory(a), memory(b))
        fresh = on_disk(path, a, tmp_path / "fresh")
        assert fresh in views
        if order == "save_first":
            assert fresh == views[1]
    finally:
        a.leave_open = b.leave_open = True
        a.close()
        b.close()


def test_a_folder_with_the_marker_and_no_map_gets_a_map_at_the_next_save(tmp_path):
    """A stop between the marker and the first map: the next open reads the
    folder by its listing, and its first save writes a map."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    section_map_module().writeMarker(str(folder), "s")
    series.leave_open = True
    series.close()
    again = reopen(path)
    try:
        assert sorted(again.sections) == [0, 1, 2, 3, 4]
        again.save()
        assert json.loads((folder / "s.ser").read_bytes())["section_files"] == {str(n): n for n in range(5)}
    finally:
        again.close()


def pause_replace(monkeypatch, fp):
    """Hold the first replace of fp by its flushed temporary file, on the
    thread that starts it, until released. Returns (reached, release)."""
    from PyReconstruct.modules.backend.func import atomic_io

    reached, release = threading.Event(), threading.Event()
    real = atomic_io.replace_with_retry

    def replace(src, dst, *args, **kwargs):
        if dst == fp and not reached.is_set():
            reached.set()
            assert release.wait(30)
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(atomic_io, "replace_with_retry", replace)
    return reached, release


class WatchedLock:
    """A lock that sets `waiting` when a thread finds it held by another
    and starts to wait for it, so a test knows the waiter got that far.
    The wait is bounded: a holder that never lets go fails the waiter's
    `with` rather than hanging the test."""

    WAIT = 30

    def __init__(self, lock):
        self.lock = lock
        self.waiting = threading.Event()

    def acquire(self, blocking=True, timeout=-1):
        if self.lock.acquire(blocking=False):
            return True
        if not blocking:
            return False
        self.waiting.set()
        return self.lock.acquire(timeout=self.WAIT if timeout < 0 else timeout)

    def release(self):
        self.lock.release()

    def __enter__(self):
        if not self.acquire():
            raise AssertionError(f"waited {self.WAIT} s for the lock")
        return self

    def __exit__(self, *exc):
        self.release()


def on_thread(fn, errors):
    thread = threading.Thread(target=lambda: _record(fn, errors))
    thread.start()
    return thread


def _record(fn, errors):
    try:
        fn()
    except BaseException as e:  # noqa: BLE001 - reported by the test
        errors.append(e)


@pytest.mark.parametrize("first", ["unmapped_save", "insert"])
def test_a_save_and_an_insert_on_two_threads_leave_one_view_whole(tmp_path, monkeypatch, first):
    """Handle A, opened before the folder's first map, saves while handle B
    inserts. The first of the two to reach the replace of the series file
    is held there while the other runs. A fresh open is exactly one
    handle's view, never A's mapless file over B's map."""
    smap = section_map_module()
    free = []
    on_thread(lambda: free.append(smap.PUBLISHING.acquire(timeout=5) and smap.PUBLISHING.release() is None), []).join()
    assert free == [True], "the map lock is held already"
    path, a = prepare(tmp_path / "s", "cycle")
    b = reopen(path)
    save = a.save
    insert = lambda: b.insertSection(0, "new.tif", 0.001, 0.05)
    errors = []
    reached, release = pause_replace(monkeypatch, a.filepath)
    lock = WatchedLock(smap.PUBLISHING)
    monkeypatch.setattr(smap, "PUBLISHING", lock)
    writers = []
    try:
        held = on_thread(save if first == "unmapped_save" else insert, errors)
        writers.append(held)
        deadline = time.monotonic() + 30
        while not reached.wait(0.1):
            assert held.is_alive() and time.monotonic() < deadline, errors
        other = on_thread(insert if first == "unmapped_save" else save, errors)
        writers.append(other)
        # the other waits for the held write to finish before it writes
        while not lock.waiting.wait(0.1):
            assert other.is_alive() and time.monotonic() < deadline, errors
        release.set()
        deadline = time.monotonic() + 30
        for writer in writers:
            writer.join(max(0, deadline - time.monotonic()))
        # both writes finished: the views compared are each handle's last
        assert not [w for w in writers if w.is_alive()], "a writer is still running"
        assert not errors
        fresh = on_disk(path, a, tmp_path / "fresh")
        assert fresh in (memory(a), memory(b))
    finally:
        release.set()
        for writer in writers:
            writer.join(30)
        a.leave_open = b.leave_open = True
        a.close()
        b.close()


@pytest.mark.parametrize("stop", ["after_marker", "first_map", "new_file"])
def test_a_stopped_insert_then_an_older_handles_save_leaves_its_view_whole(tmp_path, monkeypatch, stop):
    """B's Insert stops after the marker, at its first map, or at its new
    file; A, opened before any of it, then saves. A fresh open is A's view."""
    smap = section_map_module()
    path, a = prepare(tmp_path / "s", "cycle")
    b = reopen(path)

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    if stop == "after_marker":
        real = smap.writeMarker
        monkeypatch.setattr(smap, "writeMarker", lambda *args: (real(*args), interrupt()))
    elif stop == "first_map":
        monkeypatch.setattr(series_module, "_atomicWrite", interrupt)
    else:
        monkeypatch.setattr(Section, "new", interrupt)
    try:
        with pytest.raises(KeyboardInterrupt):
            b.insertSection(0, "new.tif", 0.001, 0.05)
        monkeypatch.undo()
        a.save()
        assert on_disk(path, a, tmp_path / "fresh") == memory(a)
    finally:
        a.leave_open = b.leave_open = True
        a.close()
        b.close()


# --- the map never crosses into a working folder -----------------------------

@pytest.mark.parametrize("store", ["off", "on"])
def test_a_jser_that_carries_a_map_opens_every_section(tmp_path, monkeypatch, store):
    """A .jser holding the working folder's map key (another tool's file, or
    a stray copy) opens every section, writes no map into the working
    folder, and saves every section."""
    monkeypatch.setenv("PYRECON_HYBRID_STORE", "1" if store == "on" else "0")
    folder = tmp_path / "s"
    folder.mkdir()
    path = folder / "fresh.jser"
    data = json.loads(FIXTURE.read_bytes())
    data["series"]["section_files"] = {"0": 2}
    path.write_text(json.dumps(data))
    series = reopen(path)
    try:
        assert sorted(series.sections) == [0, 1, 2, 3, 4]
        assert "section_files" not in json.loads(Path(series.filepath).read_bytes())
        assert [series.loadSection(n).src for n in range(5)] == [f"shapes_{n}.tif" for n in range(5)]
        series.saveJser()
        assert len(json.loads(path.read_bytes())["sections"]) == 5
    finally:
        series.close()
    again = reopen(path)
    try:
        assert sorted(again.sections) == [0, 1, 2, 3, 4]
    finally:
        again.close()


def test_the_store_import_of_a_working_folder_leaves_its_map_out(tmp_path, monkeypatch):
    """The store's import of an opened working folder reads its series file
    raw (store_open); the folder's map does not go into the store."""
    from PyReconstruct.modules.datatypes import store_open

    monkeypatch.setenv("PYRECON_HYBRID_STORE", "0")
    path, series = prepare(tmp_path / "s", "cycle")
    try:
        series.reorderSections(dict(CYCLE))
        assert "section_files" in json.loads(Path(series.filepath).read_bytes())
        assert "section_files" not in store_open._WorkingFolderSource(series).series
    finally:
        series.close()


# --- one check of the map, before anything changes -------------------------

@pytest.mark.parametrize("key", ["01", "00", "1" * 5000, "0" * 4600 + "1", "12345678901", "+1", " 1", "١"], ids=[
    "zero_padded", "two_zeros", "5000_digits", "4601_digits", "eleven_digits", "plus_sign", "space", "arabic_indic",
])
def test_a_map_key_not_written_as_its_number_refuses_the_open(tmp_path, key):
    """Two spellings of one section number, an oversized one, and keys
    that are not plain decimal digits: refused with the usual dialog line,
    and the folder is unchanged."""
    path, folder = mapped_folder(tmp_path)
    edit_map(folder, lambda d: d["section_files"].__setitem__(key, d["section_files"].pop("2")))
    files = files_of(folder)
    assert section_map_module().problemIn(str(folder / "s.ser")) == api("MAP_UNREADABLE").format(ser="s.ser")
    with pytest.raises(series_module.SectionMapError) as refused:
        reopen(path)
    assert refused.value.problem == api("MAP_UNREADABLE").format(ser="s.ser")
    assert files_of(folder) == files


@pytest.mark.parametrize("target", [False, True, -1, 1.0, "1", 10 ** 10])
def test_reorder_refuses_a_target_that_is_not_a_section_number(tmp_path, target):
    """Refused before anything changes: no marker, no map, the same numbers."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    files = files_of(folder)
    d = {0: target, 1: 5, 2: 2, 3: 3, 4: 4}  # no other section has the target's value
    try:
        with pytest.raises(ValueError):
            series.reorderSections(d)
        assert files_of(folder) == files
        assert sorted(series.sections) == [0, 1, 2, 3, 4]
    finally:
        series.close()


def invalid_number(n):
    """Insert section's refusal of a number a map cannot name, word for word."""
    return f"Invalid section number {n!r}. Use a nonnegative integer with up to 10 digits."


@pytest.mark.parametrize(
    "index, message",
    [
        (True, invalid_number(True)),
        (1.0, invalid_number(1.0)),
        (10 ** 10, "Invalid section number 10000000000. Use a nonnegative integer with up to 10 digits."),
        (-1, "Section number cannot be negative: -1"),  # its own check, first
    ],
    ids=["bool", "float", "eleven_digits", "negative"],
)
def test_insert_refuses_an_index_that_is_not_a_section_number(tmp_path, index, message):
    """Refused before anything changes, as its own open would refuse the map."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    files = files_of(folder)
    try:
        with pytest.raises(ValueError) as refused:
            series.insertSection(index, "new.tif", 0.001, 0.05)
        assert str(refused.value) == message
        assert files_of(folder) == files
        assert sorted(series.sections) == [0, 1, 2, 3, 4]
    finally:
        series.close()


def test_insert_refuses_to_shift_a_section_past_the_largest_number(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    top = 10 ** 10 - 1
    try:
        series.reorderSections({0: 0, 1: 1, 2: 2, 3: 3, 4: top})
        assert api("problemIn")(series.filepath) is None
        files = files_of(folder)
        with pytest.raises(ValueError) as refused:
            series.insertSection(0, "new.tif", 0.001, 0.05)
        assert str(refused.value) == (
            "Invalid section number 10000000000. Use a nonnegative integer with up to 10 digits."
        )
        assert files_of(folder) == files
        assert sorted(series.sections) == [0, 1, 2, 3, top]
    finally:
        series.close()


def test_insert_takes_the_largest_ten_digit_number(tmp_path):
    """The boundary: 9,999,999,999 is a section number (10 ** 10 is refused above)."""
    path, series = prepare(tmp_path / "s", "cycle")
    top = 10 ** 10 - 1
    try:
        series.insertSection(top, "new.tif", 0.001, 0.05)
        assert sorted(series.sections) == [0, 1, 2, 3, 4, top]
        assert api("problemIn")(series.filepath) is None
    finally:
        series.close()


# --- moving a folder aside: the system's own words ---------------------------

def test_no_free_name_beside_a_folder_raises_the_systems_error(tmp_path, monkeypatch):
    smap = section_map_module()
    folder = tmp_path / ".s"
    folder.mkdir()
    monkeypatch.setattr(smap.os.path, "lexists", lambda p: True)
    with pytest.raises(FileExistsError) as refused:
        smap.asideName(str(folder))
    error = refused.value
    assert error.errno == __import__("errno").EEXIST
    assert error.strerror == os.strerror(error.errno)
    assert Path(error.filename).parent == tmp_path
    assert Path(error.filename).name.startswith(".s.unopened-")
    assert str(error) == str(FileExistsError(error.errno, error.strerror, error.filename))


@pytest.mark.gui
def test_a_first_open_whose_folder_cannot_be_moved_shows_the_error_and_exits(
    tmp_path, monkeypatch, qapp
):
    """The very first open, before the window is registered: the notice
    says the folder could not be moved, then gives the system's error and
    the folder, and the open ends as a refused first open does, not with an
    error from the notice."""
    from PyReconstruct.modules.gui.main import main_window as mw_module
    from PyReconstruct.modules.gui.utils import utils as gui_utils

    path, folder = mapped_folder(tmp_path)
    edit_map(folder, lambda d: d["section_files"].__setitem__("4", 77))
    files = files_of(folder)
    shown = []
    monkeypatch.setattr(gui_utils, "mainwindow", None)
    monkeypatch.setattr(gui_utils, "user_is_present", lambda: True)
    monkeypatch.setattr(gui_utils.QMessageBox, "information", lambda parent, title, text, *a: shown.append(text))
    monkeypatch.setattr(mw_module, "sectionMapNotify", lambda parent, text: True)
    error = PermissionError(13, "injected: cannot move", str(folder))

    def refuse(src, dst):
        raise error

    monkeypatch.setattr(mw_module.os, "rename", refuse)
    window = mw_module.MainWindow.__new__(mw_module.MainWindow)
    window.series = None  # the first open
    with pytest.raises(SystemExit):
        window._recoverUnsavedSeries(str(path))
    assert shown == [f"{NOT_MOVED}\n\n{NOT_MOVED_KEEP}\n\n{error}\n\n{folder}"]
    assert files_of(folder) == files


# --- the marker's name -------------------------------------------------------



@pytest.mark.parametrize("stem", ["x" * 246, "é" * 123], ids=["246_ascii_bytes", "246_bytes_two_per_letter"])
def test_a_series_name_that_fills_the_file_name_still_renumbers(tmp_path, stem):
    folder = tmp_path / "s"
    folder.mkdir()
    path = folder / f"{stem}.jser"
    shutil.copyfile(FIXTURE, path)
    series = reopen(path)
    try:
        series.reorderSections(dict(CYCLE))
        markers = [n for n in os.listdir(series.hidden_dir) if n.endswith(f".{api('MARKER_NUMBER')}")]
        assert len(markers) == 1
        series.leave_open = True
    finally:
        series.close()
    again = reopen(path)
    try:
        assert [again.loadSection(n).src for n in range(5)] == CYCLED
    finally:
        again.close()


def test_save_as_to_a_name_that_fills_the_file_name_after_a_reorder(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    other = tmp_path / "s" / ("y" * 246 + ".jser")
    series.saveAs(str(other))
    series.leave_open = True
    series.close()
    again = reopen(other)
    try:
        assert [again.loadSection(n).src for n in range(5)] == CYCLED
    finally:
        again.close()


def test_reorder_refuses_when_another_file_has_the_markers_number(tmp_path):
    """A section's file at the marker's name: an older build would read it
    as a section, so nothing is renumbered, and the system's error names it."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    taken = folder / f"s.{api('MARKER_NUMBER')}"
    shutil.copyfile(folder / "s.4", taken)
    files = files_of(folder)
    try:
        with pytest.raises(FileExistsError) as refused:
            series.reorderSections(dict(CYCLE))
        assert refused.value.filename == str(taken)
        assert str(refused.value) == str(FileExistsError(refused.value.errno, os.strerror(refused.value.errno), str(taken)))
        assert files_of(folder) == files
        assert [series.loadSection(n).src for n in range(5)] == [f"shapes_{n}.tif" for n in range(5)]
    finally:
        series.close()


def test_an_open_refuses_a_folder_where_a_section_has_the_markers_number(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    shutil.copyfile(folder / "s.4", folder / f"s.{api('MARKER_NUMBER')}")
    series.leave_open = True
    series.close()
    files = files_of(folder)
    assert section_map_module().problemIn(str(folder / "s.ser")) == api("MAP_UNREADABLE").format(ser="s.ser")
    with pytest.raises(series_module.SectionMapError) as refused:
        reopen(path)
    assert refused.value.problem == api("MAP_UNREADABLE").format(ser="s.ser")
    assert files_of(folder) == files


def test_a_marker_a_stop_cut_short_is_still_the_marker(tmp_path):
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    (folder / f"s.{api('MARKER_NUMBER')}").write_text(api("MARKER_TEXT")[:7])
    try:
        series.reorderSections(dict(CYCLE))
        series.leave_open = True
    finally:
        series.close()
    again = reopen(path)
    try:
        assert [again.loadSection(n).src for n in range(5)] == CYCLED
    finally:
        again.close()


# --- a section save finds its file -------------------------------------------

@pytest.mark.parametrize("count", [5, 50])
def test_finding_each_sections_file_reads_two_names_per_section(count, monkeypatch):
    smap = section_map_module()
    series = Series.__new__(Series)
    series.sections = {n: f"s.{n}" for n in range(count)}
    read = []
    real = smap.fileNumber
    monkeypatch.setattr(smap, "fileNumber", lambda name: read.append(name) or real(name))
    assert [series.sectionOfFile(name, n) for n, name in series.sections.items()] == list(range(count))
    assert len(read) <= 2 * count


def test_a_section_save_names_its_own_number_first(tmp_path, monkeypatch):
    path, series = prepare(tmp_path / "s", "cycle")
    section = series.loadSection(3)
    asked = []
    real = series.sectionOfFile
    monkeypatch.setattr(series, "sectionOfFile", lambda *args: asked.append(args) or real(*args))
    try:
        section.thickness = 0.123
        section.save()
        assert asked == [("s.3", 3)]
    finally:
        series.close()


def test_insert_puts_its_file_on_disk_before_the_map_names_it(tmp_path, monkeypatch):
    """The new section's file is synced before the series file that names
    it is written, so a power cut cannot leave the map naming an empty file."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    events = []
    real_fsync, real_write = os.fsync, series_module._atomicWrite
    monkeypatch.setattr(os, "fsync", lambda fd: events.append(("sync", os.fstat(fd).st_ino)) or real_fsync(fd))
    monkeypatch.setattr(
        series_module, "_atomicWrite",
        lambda fp, data: events.append(("ser", json.loads(data).get("section_files"))) or real_write(fp, data),
    )
    try:
        series.insertSection(0, "new.tif", 0.001, 0.05)
        new = folder / series.sections[0]
        number = int(new.name.rpartition(".")[2])
        synced = events.index(("sync", new.stat().st_ino))
        named = next(i for i, (kind, value) in enumerate(events) if kind == "ser" and number in (value or {}).values())
        assert synced < named
    finally:
        series.close()


def test_a_file_number_a_map_cannot_hold_refuses_the_renumbering(tmp_path):
    """An unmapped folder read by the older listing can hold a section file
    whose number is not ASCII digits. A renumbering refuses before anything
    changes, rather than write a map its own open refuses."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    os.rename(folder / "s.3", folder / "s.\u0663")  # ARABIC-INDIC DIGIT THREE
    again = reopen(path)
    files = files_of(folder)
    try:
        assert again.sections[3] == "s.\u0663"
        with pytest.raises(ValueError):
            again.reorderSections(dict(CYCLE))
        assert files_of(folder) == files
        assert sorted(again.sections) == [0, 1, 2, 3, 4]
    finally:
        again.leave_open = True
        again.close()
    last = reopen(path)
    try:
        assert sorted(last.sections) == [0, 1, 2, 3, 4]
    finally:
        last.close()


def renumber(series, op):
    """Insert section at 0, Reorder by CYCLE, or Delete section 3."""
    if op == "insert":
        series.insertSection(0, "new.tif", 0.001, 0.05)
    elif op == "reorder":
        series.reorderSections(dict(CYCLE))
    else:
        series.deleteSections([3])


def an_unmapped_folder_with(tmp_path, change):
    """A saved copy of the fixture whose working folder, never renumbered,
    was changed by change(folder) while closed; and a handle on it."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    change(folder)
    return path, folder, reopen(path)


@pytest.mark.parametrize("op", ["insert", "reorder", "delete"])
@pytest.mark.parametrize("second", ["extra.4", "s.04"], ids=["other_prefix", "padded"])
def test_a_file_number_the_folder_holds_under_two_names_refuses_the_renumbering(tmp_path, second, op):
    """An unmapped folder holds file number 4 under two names: another
    prefix, or the same number written with a leading zero. The listing
    picks one, but a map naming 4 cannot say which, and the open refuses
    it. Insert, Reorder and Delete refuse before anything changes, and the
    folder reopens as it was."""
    path, folder, again = an_unmapped_folder_with(
        tmp_path, lambda f: shutil.copyfile(f / "s.4", f / second)
    )
    files = files_of(folder)
    sections = dict(again.sections)
    try:
        assert sorted(sections) == [0, 1, 2, 3, 4]
        with pytest.raises(ValueError):
            renumber(again, op)
        assert files_of(folder) == files
        assert again.sections == sections
    finally:
        again.leave_open = True
        again.close()
    last = reopen(path)
    try:
        assert last.sections == sections
    finally:
        last.close()


SHARED_FOUR = (
    "Multiple files in the working folder have file number 4. PyReconstruct"
    " cannot determine which file to use. Do not delete or rename these files."
    " Back up the working folder before troubleshooting."
)


def section_list_on(series, monkeypatch, index=0):
    """The Section list's Insert, Reorder and Delete slots on a stub around a
    real series, with every dialog answered (Insert at index, OK to the
    no-undo warning), and the notices it shows."""
    import contextlib
    from types import SimpleNamespace
    from PyReconstruct.modules.gui.table import section as table_module

    notices = []
    monkeypatch.setattr(table_module, "notify", lambda message, *a, **k: notices.append(message))
    monkeypatch.setattr(table_module, "noUndoWarning", lambda *a, **k: True)
    monkeypatch.setattr(
        table_module.QuickDialog, "get",
        staticmethod(lambda *a, **k: (("", index, 0.001, 0.05), True)),
    )
    for snum in series.sections:
        series.data["sections"][snum]["locked"] = False
    stub = SimpleNamespace(
        series=series,
        getSelected=lambda *a, **k: [3],
        mainwindow=SimpleNamespace(
            field=SimpleNamespace(section=SimpleNamespace(mag=0.001, thickness=0.05)),
            saveAllData=lambda: None,
            seriesModified=lambda *a: None,
        ),
        manager=SimpleNamespace(renumbering=contextlib.nullcontext),
    )
    slots = {
        "insert": lambda: table_module.SectionTableWidget.insertSection(stub, before=True),
        "reorder": lambda: table_module.SectionTableWidget.reorderSections(stub),
        "delete": lambda: table_module.SectionTableWidget.deleteSections(stub),
    }
    return slots, notices


@pytest.mark.parametrize("op", ["insert", "reorder", "delete"])
@pytest.mark.parametrize(
    "extra, names",
    [
        (["extra.4"], "extra.4\ns.4"),
        (["extra.4", "s.04"], "extra.4\ns.04\ns.4"),
    ],
    ids=["two_files", "three_files"],
)
def test_the_section_list_names_the_files_that_share_a_number(tmp_path, monkeypatch, op, extra, names):
    """Insert, Reorder and Delete in the Section list, refused because more
    than one file has file number 4: the shared-number warning with the number,
    then every one of those files, as named; nothing on disk or in memory
    changes, and the folder reopens as it was."""
    def add(folder):
        for name in extra:
            shutil.copyfile(folder / "s.4", folder / name)

    path, folder, again = an_unmapped_folder_with(tmp_path, add)
    files = files_of(folder)
    sections = dict(again.sections)
    try:
        slots, notices = section_list_on(again, monkeypatch)
        slots[op]()
        assert notices == [f"{SHARED_FOUR}\n\n{names}"]
        assert files_of(folder) == files
        assert again.sections == sections
    finally:
        again.leave_open = True
        again.close()
    last = reopen(path)
    try:
        assert last.sections == sections
    finally:
        last.close()


def test_the_series_keeps_its_own_words_for_a_shared_number(tmp_path):
    """The refusal itself is unchanged under the Section list's warning: a
    ValueError with the same text as before, which says which section."""
    path, folder, again = an_unmapped_folder_with(
        tmp_path, lambda f: shutil.copyfile(f / "s.4", f / "extra.4")
    )
    try:
        # the listing picks one of the two as section 4, in the system's order
        chosen = again.sections[4]
        assert chosen in ("s.4", "extra.4")
        with pytest.raises(ValueError) as refused:
            again.deleteSections([3])
        assert str(refused.value) == (
            f"a section map cannot name {chosen!r}: the folder holds file number 4 as ['extra.4', 's.4']"
        )
    finally:
        again.leave_open = True
        again.close()


def test_an_unrelated_section_list_refusal_keeps_its_message(tmp_path, monkeypatch):
    """Insert at 10 ** 10 is refused for its own reason, with its own words,
    and never as the shared-number warning, even in a folder that has a
    shared number too."""
    path, folder, again = an_unmapped_folder_with(
        tmp_path, lambda f: shutil.copyfile(f / "s.4", f / "extra.4")
    )
    files = files_of(folder)
    try:
        slots, notices = section_list_on(again, monkeypatch, index=10 ** 10)
        with pytest.raises(ValueError) as refused:
            slots["insert"]()
        assert str(refused.value) == (
            "Invalid section number 10000000000. Use a nonnegative integer with up to 10 digits."
        )
        assert notices == []
        assert files_of(folder) == files
    finally:
        again.leave_open = True
        again.close()


@pytest.mark.parametrize("op", ["insert", "reorder", "delete"])
def test_a_section_under_another_prefix_with_its_own_number_renumbers(tmp_path, op):
    """A file under another prefix whose number no other file has is a
    section of its own, and every renumbering maps it and reopens."""
    path, folder, again = an_unmapped_folder_with(
        tmp_path, lambda f: shutil.copyfile(f / "s.4", f / "extra.6")
    )
    try:
        assert again.sections[6] == "extra.6"
        if op == "reorder":
            again.reorderSections()
        else:
            renumber(again, op)
        expected = dict(again.sections)
        assert "extra.6" in expected.values()
    finally:
        again.leave_open = True
        again.close()
    assert api("problemIn")(str(folder / "s.ser")) is None
    last = reopen(path)
    try:
        assert last.sections == expected
    finally:
        last.close()


@pytest.mark.parametrize("number", [10**10 - 1, 10**10], ids=["ten_digits", "eleven_digits"])
def test_delete_keeps_only_section_numbers_a_map_can_hold(tmp_path, number):
    """An unmapped folder can hold a section numbered past ten digits, which
    a map cannot name. Delete of another section refuses before anything
    changes, rather than write a map its own open refuses; at ten digits
    it deletes and reopens."""
    path, folder, again = an_unmapped_folder_with(
        tmp_path, lambda f: os.rename(f / "s.4", f / f"s.{number}")
    )
    files = files_of(folder)
    try:
        assert number in again.sections
        if number < 10**10:
            again.deleteSections([3])
        else:
            with pytest.raises(ValueError):
                again.deleteSections([3])
            assert files_of(folder) == files
        expected = dict(again.sections)
    finally:
        again.leave_open = True
        again.close()
    last = reopen(path)
    try:
        assert last.sections == expected
        assert sorted(expected) == ([0, 1, 2, number] if number < 10**10 else [0, 1, 2, 3, number])
    finally:
        last.close()


@pytest.mark.parametrize("digit", ["3", "\u0663"], ids=["ascii", "arabic_indic"])
def test_an_edit_to_a_section_whose_file_number_is_not_ascii_is_saved(tmp_path, digit):
    """An unmapped folder read by the older listing can hold a section file
    whose number is not ASCII digits. An edit to that section is written to
    its file and into the .jser, and a fresh open has it."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    os.rename(folder / "s.3", folder / f"s.{digit}")
    again = reopen(path)
    try:
        assert again.sections[3] == f"s.{digit}"
        section = again.loadSection(3)
        section.src = "edited.tif"
        section.save()
        assert again.loadSection(3).src == "edited.tif"
        again.saveJser()
    finally:
        again.close()
    assert json.loads(path.read_bytes())["sections"][3]["src"] == "edited.tif"
    last = reopen(path)
    try:
        assert last.loadSection(3).src == "edited.tif"
    finally:
        last.close()


def marker_bytes(newline, cut):
    full = api("MARKER_TEXT").replace("\n", newline).encode("utf-8")
    return full if cut is None else full[:len(full) - cut]


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("cut", [None, 1, 2, 60], ids=["whole", "less_1", "less_2", "less_60"])
def test_a_marker_with_either_line_ending_whole_or_cut_short_reopens_and_saves_as(tmp_path, newline, cut):
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    folder = Path(series.hidden_dir)
    (folder / f"s.{api('MARKER_NUMBER')}").write_bytes(marker_bytes(newline, cut))
    series.leave_open = True
    series.close()
    assert api("problemIn")(str(folder / "s.ser")) is None
    again = reopen(path)
    try:
        assert [again.loadSection(n).src for n in range(5)] == CYCLED
        again.saveAs(str(tmp_path / "moved.jser"))
    finally:
        again.close()
    moved = reopen(tmp_path / "moved.jser")
    try:
        assert [moved.loadSection(n).src for n in range(5)] == CYCLED
    finally:
        moved.close()


def test_the_marker_is_written_as_the_same_bytes_whatever_the_line_ending(tmp_path, monkeypatch):
    """A text stream would write CRLF on Windows; the marker's bytes are fixed."""
    import builtins

    smap = section_map_module()

    def windows_text(path, mode="r", *args, **kwargs):
        if "b" not in mode:
            kwargs["newline"] = "\r\n"
        return builtins.open(path, mode, *args, **kwargs)

    monkeypatch.setattr(smap, "open", windows_text, raising=False)
    path, series = prepare(tmp_path / "s", "cycle")
    try:
        series.reorderSections(dict(CYCLE))
        marker = Path(series.hidden_dir) / f"s.{api('MARKER_NUMBER')}"
        assert marker.read_bytes() == api("MARKER_TEXT").encode("utf-8")
    finally:
        series.close()


@pytest.mark.parametrize("repeat", ["first_wins_bad", "last_wins_bad"])
def test_a_map_that_names_a_section_twice_refuses_the_open(tmp_path, repeat):
    """A JSON object can name a member twice, and a decoder keeps only the
    last. A map naming a section number twice refuses the open, at the
    window's check and at the open itself, with every file unchanged."""
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    ser = Path(series.filepath)
    folder = ser.parent
    raw = ser.read_text()
    start = raw.index("{", raw.index('"section_files"')) + 1
    if repeat == "first_wins_bad":
        raw = raw[:start] + '"0":2,' + raw[start:]  # the last "0" is the good one
    else:
        raw = raw.replace('"1":2', '"0":2', 1)  # the last "0" drops section 1
    assert raw.count('"0":') == 2
    ser.write_text(raw)
    series.leave_open = True
    series.close()
    files = files_of(folder)
    assert api("problemIn")(str(ser)) == api("MAP_UNREADABLE").format(ser="s.ser")
    with pytest.raises(series_module.SectionMapError):
        reopen(path)
    assert files_of(folder) == files


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a named pipe")
def test_a_pipe_at_the_markers_number_refuses_the_open_without_waiting(tmp_path):
    """Something that is not a regular file has the marker's number. The
    check reads no further than the open (as a stub is read) and refuses."""
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    pipe = folder / f"s.{api('MARKER_NUMBER')}"
    os.mkfifo(pipe)
    found, errors = [], []
    check = on_thread(lambda: found.append(api("problemIn")(str(folder / "s.ser"))), errors)
    check.join(10)
    waiting = check.is_alive()
    if waiting:  # let the stuck read go: a writer opens the pipe
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
        check.join(10)
    assert not waiting and not errors
    assert found == [api("MAP_UNREADABLE").format(ser="s.ser")]



@pytest.mark.parametrize("fault", ["once", "always"])
def test_a_marker_whose_read_fails_is_not_taken_for_another_file(tmp_path, monkeypatch, fault):
    """The marker is there and its own read fails, once or every time. Whether
    it is the marker cannot be told, so the check never says another file has
    its number: the folder could not be checked, as when the series file
    cannot be read, and nothing in it changes. Read again, it is the marker."""
    smap = section_map_module()
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    marker = folder / f"s.{api('MARKER_NUMBER')}"
    assert smap.findMarker(str(folder)) == str(marker)
    files = files_of(folder)
    real_read = os.read
    faults = []

    def failing(fd, n):
        if os.path.samefile(fd, marker) and (fault == "always" or not faults):
            faults.append(fd)
            raise OSError(5, "injected: cannot read")
        return real_read(fd, n)

    monkeypatch.setattr(os, "read", failing)
    with pytest.raises(OSError) as unread:
        smap.findMarker(str(folder))
    assert faults and not isinstance(unread.value, FileExistsError)
    faults.clear()
    with pytest.raises(smap.MapUnread) as refused:
        smap.sectionFiles(str(folder / "s.ser"))
    assert faults and refused.value.refused is False
    assert refused.value.problem == api("MAP_UNREADABLE").format(ser="s.ser")
    assert files_of(folder) == files
    monkeypatch.setattr(os, "read", real_read)
    assert smap.findMarker(str(folder)) == str(marker)


def test_a_series_file_read_beside_a_marker_that_fails_its_read_is_refused(tmp_path, monkeypatch):
    """The series file is read (as after the unsaved-work question) while the
    marker's read fails: it is refused as an unusable map always was, the
    folder as it was, and never reported as a section that cannot be read."""
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    marker = folder / f"s.{api('MARKER_NUMBER')}"
    files = files_of(folder)
    real_read = os.read

    def failing(fd, n):
        if os.path.samefile(fd, marker):
            raise OSError(5, "injected: cannot read")
        return real_read(fd, n)

    monkeypatch.setattr(os, "read", failing)
    with pytest.raises(series_module.SectionMapError) as refused:
        Series(str(folder / "s.ser"), {})
    assert refused.value.problem == api("MAP_UNREADABLE").format(ser="s.ser")
    assert files_of(folder) == files


@pytest.mark.skipif(os.name == "nt", reason="a folder is opened as a file on POSIX only")
def test_a_folder_at_the_markers_number_is_another_file(tmp_path):
    """A folder with the marker's number is not the marker, which is a file:
    the check says so, and the open refuses as for any other such file."""
    smap = section_map_module()
    path, series = prepare(tmp_path / "s", "cycle")
    folder = Path(series.hidden_dir)
    series.leave_open = True
    series.close()
    (folder / f"s.{api('MARKER_NUMBER')}").mkdir()
    with pytest.raises(FileExistsError):
        smap.findMarker(str(folder))
    assert smap.problemIn(str(folder / "s.ser")) == api("MAP_UNREADABLE").format(ser="s.ser")


def a_cycled_folder_with_a_series_file(tmp_path, edit):
    """A working folder left after CYCLE, its series file's text changed by edit."""
    path, series = prepare(tmp_path / "s", "cycle")
    series.reorderSections(dict(CYCLE))
    ser = Path(series.filepath)
    series.leave_open = True
    series.close()
    raw = ser.read_text()
    ser.write_text(edit(raw))
    return path, ser


def with_member(raw, member, first):
    """raw, a JSON object, with one more member, written first or last."""
    if first:
        return "{" + member + "," + raw[raw.index("{") + 1:]
    end = raw.rindex("}")
    return raw[:end] + "," + member + raw[end:]


@pytest.mark.parametrize("short", ["first", "last"])
def test_a_series_file_with_a_second_map_refuses_the_open(tmp_path, short):
    """A series file whose top level names the map twice: a decoder keeps the
    last, which may name only some of the sections. Refused in either order,
    at the window's check, at the open and at the constructor, with every
    file unchanged."""
    second = '"section_files":{"0":1}'
    path, ser = a_cycled_folder_with_a_series_file(
        tmp_path, lambda raw: with_member(raw, second, short == "first")
    )
    folder = ser.parent
    assert ser.read_text().count('"section_files"') == 2
    files = files_of(folder)
    unreadable = api("MAP_UNREADABLE").format(ser="s.ser")
    assert api("problemIn")(str(ser)) == unreadable
    with pytest.raises(series_module.SectionMapError) as refused:
        reopen(path)
    assert refused.value.problem == unreadable
    sections = {n: names[0] for n, names in api("listing")(str(folder)).items()}
    with pytest.raises(series_module.SectionMapError) as refused:
        Series(str(ser), sections)
    assert refused.value.problem == unreadable
    assert files_of(folder) == files


@pytest.mark.parametrize("where", ["top_level", "nested", "nested_map_name"])
def test_a_series_file_naming_other_members_twice_opens_as_before(tmp_path, where):
    """Only the map is checked for repeated names. Another member named twice
    at the top level, a member named twice inside another object, or a
    member called section_files inside another object opens as every build
    has opened it: the last one named is kept."""
    if where == "top_level":
        def edit(raw):
            return with_member(raw, '"current_section":4', first=True)
    elif where == "nested":
        def edit(raw):
            start = raw.index("{", raw.index('"options"')) + 1
            return raw[:start] + '"repeated":1,"repeated":2,' + raw[start:]
    else:
        def edit(raw):
            start = raw.index("{", raw.index('"options"')) + 1
            return raw[:start] + '"section_files":1,"section_files":2,' + raw[start:]
    path, ser = a_cycled_folder_with_a_series_file(tmp_path, edit)
    assert api("problemIn")(str(ser)) is None
    decoded = api("decode")(ser.read_bytes())
    if where != "top_level":
        member = "repeated" if where == "nested" else "section_files"
        assert decoded["options"][member] == 2  # the last one named
    kept = json.loads(ser.read_bytes())["current_section"]  # the last one named
    assert decoded["current_section"] == kept
    series = reopen(path)
    try:
        assert sorted(series.sections) == [0, 1, 2, 3, 4]
        assert [series.loadSection(n).src for n in sorted(series.sections)] == CYCLED
        assert series.current_section == kept != 4
    finally:
        series.close()
