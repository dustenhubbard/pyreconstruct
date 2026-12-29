"""Save, close and export through the local store (store_save.py), behind the switch.

The oracles are today's: with the switch off, the same edit and Save write
the bytes a save through the store must write, and today's open of the file a
save wrote is what the next open from the store must give.

What these pin:

* with the switch off, no store is made, read or written: Save, close and the
  menu are today's;
* "store" mode is the default;
* "jser" mode: Save writes today's bytes, and the next open comes from the
  store and equals today's open of that file, after an edit, an inserted or
  deleted section, or a changed alignment;
* "store" mode: Save leaves the .jser as it was; closing writes it, byte for
  byte what today's Save writes, copying the sections the last .jser holds;
  closing with nothing saved writes nothing; a close that cannot write keeps
  everything;
* the .jser written from the store is today's on every fixture, spliced or not;
* when the store cannot hold a Save exactly, the Save is today's and the next
  open is too;
* backups: as today in "jser" mode; in "store" mode at close and at an Export,
  never at Save.
"""
import hashlib
import os
import sqlite3

import pytest

from PyReconstruct.modules.constants import fast_dumps, fast_loads, getdatetime, jser_format
from PyReconstruct.modules.datatypes import hybrid_store, series as series_module, store_open, store_save

from test_hybrid_store import PARITY, _EDGE_CASES, _edge_series, store_root  # noqa: F401  (fixture)
from test_store_open import (
    SOURCES, _copy, _open, _snapshot, _store_opens, _today, rich_series,
    switch_on, notes,  # noqa: F401  (fixture)
)


@pytest.fixture(autouse=True)
def log_clock(monkeypatch):
    """One minute for every log entry, so two Saves of the same edit log the same time."""
    now = getdatetime.get_now().replace(second=0, microsecond=0)
    monkeypatch.setattr(getdatetime, "get_now", lambda: now)


@pytest.fixture(params=[store_save.MODE_JSER, store_save.MODE_STORE])
def mode(request, monkeypatch):
    monkeypatch.setenv(store_save.ENV_MODE, request.param)
    return request.param


@pytest.fixture
def store_mode(monkeypatch):
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_STORE)


@pytest.fixture(params=sorted(SOURCES))
def src(request, tmp_path):
    folder = tmp_path / "src"
    folder.mkdir()
    return SOURCES[request.param](folder)


def _edit(series):
    """Delete the first trace of the first section that has one."""
    for snum in sorted(series.sections):
        section = series.loadSection(snum)
        traces = section.tracesAsList()
        if traces:
            section.deleteTraces([traces[0]])
            section.save()
            return snum
    raise AssertionError("no traces")


def _save(series):
    """Save as the window does: the store alone when that is how it saves."""
    if not series.saveToStore():
        series.saveJser()


def _today_saved(src, tmp_path, monkeypatch, change=_edit) -> bytes:
    """The bytes today's Save writes after `change`, with the switch off."""
    with monkeypatch.context() as m:
        m.delenv(store_open.ENV_SWITCH, raising=False)
        fp = _copy(src, tmp_path / "today-save")
        series = _open(fp)
        try:
            change(series)
            series.saveJser()
        finally:
            series.close()
        return fp.read_bytes()


def _kept(src, tmp_path, name="s"):
    """A copy of src whose store holds it (the first open imports it)."""
    fp = _copy(src, tmp_path / name)
    _open(fp).close()
    return fp


# ---------------------------------------------------------------------------
# the switch
# ---------------------------------------------------------------------------

def test_with_the_switch_off_no_store_is_made_or_written(tmp_path, store_root, monkeypatch):  # noqa: F811
    monkeypatch.delenv(store_open.ENV_SWITCH, raising=False)
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_STORE)

    def refuse(*a, **k):
        raise AssertionError("store code ran with the switch off")

    for name in ("saved", "saveToStore", "writeJser", "attach", "JserHasher", "_commit"):
        monkeypatch.setattr(store_save, name, refuse)
    fp = _copy(PARITY, tmp_path / "s")
    series = _open(fp)
    assert store_save.heldStore(series) is None
    assert series.saveToStore() is False
    _edit(series)
    series.saveJser()
    series.close()
    assert not store_root.exists()


def test_with_the_switch_off_save_writes_today_s_bytes(tmp_path, store_root, monkeypatch):  # noqa: F811
    expected = _today_saved(PARITY, tmp_path, monkeypatch)
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_STORE)
    monkeypatch.delenv(store_open.ENV_SWITCH, raising=False)
    fp = _copy(PARITY, tmp_path / "s")
    series = _open(fp)
    _edit(series)
    _save(series)
    series.close()
    assert fp.read_bytes() == expected


@pytest.mark.parametrize("value, expected", [
    (None, "store"), ("store", "store"), ("jser", "jser"), ("JSER", "store"), ("", "store"),
])
def test_the_save_mode_is_store_unless_it_says_jser(value, expected, monkeypatch):
    if value is None:
        monkeypatch.delenv(store_save.ENV_MODE, raising=False)
    else:
        monkeypatch.setenv(store_save.ENV_MODE, value)
    assert store_save.saveMode() == expected


# ---------------------------------------------------------------------------
# a Save, then the next open
# ---------------------------------------------------------------------------

def test_a_save_writes_today_s_bytes_and_the_next_open_comes_from_the_store_as_today(
    src, mode, tmp_path, switch_on, notes, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(src, tmp_path, monkeypatch)
    fp = _kept(src, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    assert opens == [series.name]
    before = fp.read_bytes()
    _edit(series)
    _save(series)
    if mode == store_save.MODE_STORE:
        assert fp.read_bytes() == before
        assert store_save.ahead(series)
    else:
        assert fp.read_bytes() == expected_bytes
        assert not store_save.ahead(series)
    series.close()
    assert fp.read_bytes() == expected_bytes
    assert notes == []

    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
        assert _snapshot(series) == expected
    finally:
        series.close()


def _insert_and_delete(series):
    _edit(series)
    series.insertSection(1, "inserted.tif", 0.00254, 0.05, log_event=True)
    series.deleteSections([max(series.sections)])


def _refix_alignment(series):
    """Fix an object to another alignment: no section file changes."""
    name = sorted(series.data.objects)[0]
    series.setAttr(name, "alignment", "other")
    series.save()


def _unlock(series):
    """Unlock a section's alignment: every open locks it again."""
    section = series.loadSection(max(series.sections))
    section.align_locked = False
    section.save()


def _nothing(series):
    pass


@pytest.mark.parametrize("change", [_insert_and_delete, _refix_alignment, _unlock, _nothing])
def test_a_save_after_any_change_opens_next_from_the_store_as_today(
    change, mode, tmp_path, switch_on, notes, monkeypatch,  # noqa: F811
):
    src = rich_series(tmp_path)
    expected_bytes = _today_saved(src, tmp_path, monkeypatch, change)
    fp = _kept(src, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    change(series)
    _save(series)
    series.close()
    assert fp.read_bytes() == expected_bytes
    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
        assert _snapshot(series) == expected
    finally:
        series.close()
    if change is _insert_and_delete and mode == store_save.MODE_STORE:
        # an inserted section's file is not what an open writes, so this
        # store-only Save wrote the .jser instead
        assert notes == [
            "Saved to rich.jser, not the local store: an open would write "
            "section 1 otherwise than it is saved"
        ]
    else:
        assert notes == []


def _edit_last(series, in_the_first=False):
    """Delete the last trace of the last section that has one (or of the first)."""
    order = sorted(series.sections)
    for snum in (order if in_the_first else reversed(order)):
        section = series.loadSection(snum)
        traces = section.tracesAsList()
        if traces:
            section.deleteTraces([traces[-1]])
            section.save()
            return snum
    raise AssertionError("no traces")


## Not a case, as today has no answer for it: today's Save of an edit to a
## section with a non-finite coordinate raises (Section.getDict rounds it)
_EDGE_EDITS = [
    (place, name, surrogate, in_the_first)
    for place, name, surrogate in _EDGE_CASES for in_the_first in (False, True)
    if not (in_the_first and place == "coordinate" and name in ("nan", "inf", "-inf"))
]


@pytest.mark.filterwarnings("ignore::RuntimeWarning")  # today's open, on an infinite coordinate
@pytest.mark.parametrize("place, name, surrogate, in_the_first", _EDGE_EDITS, ids=[
    f"{p}-{n}" + ("-with-a-surrogate" if s else "") + ("-its-section" if f else "-other-section")
    for p, n, s, f in _EDGE_EDITS
])
def test_an_edge_value_saves_and_opens_next_as_today(
    place, name, surrogate, in_the_first, mode, tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """The edge value is in the first section with traces; the edit is there or elsewhere."""
    folder = tmp_path / "src"
    folder.mkdir()
    src = _edge_series(folder, place, name, surrogate)

    def change(series):
        _edit_last(series, in_the_first)

    expected_bytes = _today_saved(src, tmp_path, monkeypatch, change)
    fp = _kept(src, tmp_path)
    series = _open(fp)
    change(series)
    _save(series)
    series.close()
    assert fp.read_bytes() == expected_bytes
    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)
    try:
        assert _snapshot(series) == expected
    finally:
        series.close()


def test_two_saves_in_one_session_each_keep_the_store(mode, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    def twice(series):
        _edit(series)
        _save(series)
        _edit(series)

    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch, twice)
    fp = _kept(PARITY, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    twice(series)
    _save(series)
    series.close()
    assert fp.read_bytes() == expected_bytes
    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
        assert _snapshot(series) == expected
    finally:
        series.close()


def test_a_series_resumed_from_its_working_folder_holds_its_store(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    before = fp.read_bytes()
    first = _open(fp)
    assert store_save.heldStore(first) is not None
    # a crash: the working folder stays, and the next open resumes it
    store_save.release(first)
    second = _open(fp)
    try:
        assert store_save.heldStore(second) is not None
        _edit(second)
        assert second.saveToStore() is True
        assert fp.read_bytes() == before
    finally:
        second.close()
    assert fp.read_bytes() != before


def test_the_store_is_held_until_the_series_closes(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    series = _open(fp)
    with pytest.raises(hybrid_store.StoreBusyError):
        hybrid_store.HybridStore(*hybrid_store.storePaths(str(fp)))
    series.close()
    assert store_save.heldStore(series) is None
    hybrid_store.HybridStore(*hybrid_store.storePaths(str(fp))).close()


# ---------------------------------------------------------------------------
# store mode: close and Export
# ---------------------------------------------------------------------------

def _encoded_sections(monkeypatch):
    """A list that gets one entry per section the .jser write encodes."""
    encoded = []
    real = jser_format._orjson_part

    def counting(obj):
        if type(obj) is list and len(obj) == 1 and type(obj[0]) is list:
            encoded.append(1)
        return real(obj)

    monkeypatch.setattr(jser_format, "_orjson_part", counting)
    return encoded


def test_close_writes_from_the_store_copying_the_sections_the_last_jser_holds(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp = _copy(PARITY, tmp_path / "s")
    # a file this app wrote, so a save can copy every section of it
    with monkeypatch.context() as m:
        m.delenv(store_open.ENV_SWITCH)
        plain = _open(fp)
        plain.saveJser()
        plain.close()
    expected_bytes = _today_saved(fp, tmp_path, monkeypatch)
    _open(fp).close()  # kept
    series = _open(fp)
    _edit(series)
    _save(series)
    store = series._local_store.store
    reads, loads = [], []
    real_part, real_load = store.sectionPart, store.readSection
    monkeypatch.setattr(store, "sectionPart", lambda n: reads.append(n) or real_part(n))
    monkeypatch.setattr(store, "readSection", lambda n: loads.append(n) or real_load(n))
    encoded = _encoded_sections(monkeypatch)
    series.close()
    assert fp.read_bytes() == expected_bytes
    # the one section the last .jser lacks, in the store's bytes: not loaded, nor encoded
    assert len(reads) == 1 and loads == [] and encoded == []


def test_the_jser_written_from_the_store_is_today_s_on_every_fixture_spliced_or_not(
    src, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(src, tmp_path, monkeypatch)
    for spliced in (True, False):
        fp = _kept(src, tmp_path, f"s-{spliced}")
        series = _open(fp)
        _edit(series)
        _save(series)
        if not spliced:
            series._local_store.spliceIndex = lambda: None
        series.close()
        assert fp.read_bytes() == expected_bytes, spliced


def test_close_with_nothing_saved_writes_nothing(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    before = (fp.read_bytes(), fp.stat().st_mtime_ns)
    series = _open(fp)
    _save(series)  # nothing changed
    assert not store_save.ahead(series)
    monkeypatch.setattr(store_save, "writeJser", lambda s: pytest.fail("the .jser was written"))
    series.close()
    assert (fp.read_bytes(), fp.stat().st_mtime_ns) == before


def test_an_edit_after_the_last_save_is_not_written_at_close(tmp_path, switch_on, store_mode, monkeypatch):  # noqa: F811
    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch)
    fp = _kept(PARITY, tmp_path)
    series = _open(fp)
    _edit(series)
    _save(series)
    _edit(series)  # discarded: the window's "No" at close
    series.close()
    assert fp.read_bytes() == expected_bytes


def test_a_close_that_cannot_write_keeps_the_store_and_the_working_folder(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch)
    fp = _kept(PARITY, tmp_path)
    before = fp.read_bytes()
    series = _open(fp)
    _edit(series)
    _save(series)
    notices = []
    series._surfaceSaveError = lambda fp, err, message=None: notices.append(err)

    def full(fp, data):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(series_module, "_atomicWrite", full)
        with pytest.raises(OSError):
            series.close()
    assert fp.read_bytes() == before
    assert notices and not series.closed
    assert os.path.isdir(series.hidden_dir)
    assert store_save.ahead(series)
    series.close()
    assert fp.read_bytes() == expected_bytes


def test_save_as_writes_the_old_file_first_and_lets_the_store_go(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch)
    fp = _kept(PARITY, tmp_path)
    series = _open(fp)
    _edit(series)
    _save(series)
    new_fp = tmp_path / "moved" / "renamed.jser"
    new_fp.parent.mkdir()
    series.move(str(new_fp))
    assert store_save.heldStore(series) is None
    assert fp.read_bytes() == expected_bytes
    series.saveJser()
    series.close()
    assert new_fp.exists()


def _written_by_this_app(tmp_path):
    """A kept series whose .jser this app wrote, so its store can splice from it."""
    fp = _copy(PARITY, tmp_path / "s")
    series = _open(fp)
    series.saveJser()
    series.close()
    return fp


def _change_in_the_store(fp, snum, thickness=0.123):
    """Change section snum's row in the store of fp, leaving its key as it was.

    Returns the row's header as it was. Another program or a damaged disk
    does this: the key is unchanged, so a Save skips the row.
    """
    con = sqlite3.connect(hybrid_store.storePaths(str(fp))[0], isolation_level=None)
    try:
        con.execute("PRAGMA busy_timeout=5000")
        (header,) = con.execute("SELECT header FROM section WHERE snum=?", (snum,)).fetchone()
        doc = fast_loads(header)
        doc["thickness"] = thickness
        con.execute("UPDATE section SET header=? WHERE snum=?", (fast_dumps(doc), snum))
    finally:
        con.close()
    return header


def _change_in_the_jser(series, snum):
    """Change one byte of section snum where the .jser holds it, so no write copies it."""
    held = store_save.heldStore(series)
    key = store_save._keys(held.store)[snum][0]
    offset, length = held.spliceIndex().ranges[key][:2]
    with open(series.jser_fp, "r+b") as f:
        f.seek(offset + length // 2)
        byte = f.read(1)
        f.seek(offset + length // 2)
        f.write(b"0" if byte != b"0" else b"1")


def _saved_over_a_changed_section(tmp_path, edited):
    """A series saved to its store after section 1 changed there under its key.

    The .jser's copy of section 1 changed too. With `edited`, section 1's
    working file changed after the Save (thickness 0.2), so no source holds
    section 1 as it was saved; else it is a stub, which holds no section.
    """
    fp = _written_by_this_app(tmp_path)
    series = _open(fp)
    if edited:
        section = series.loadSection(1)
    _change_in_the_store(fp, 1)
    _change_in_the_jser(series, 1)
    series.setAttr("axon", "comment", "a separately saved edit")
    series.save()
    assert series.saveToStore()
    if edited:
        section.thickness = 0.2
        section.save()
    return fp, series


def _notices(series):
    notices = []
    series._surfaceSaveError = lambda fp, err, message=None: notices.append(str(err))
    return notices


def _all_kept(fp, before, series, edited):
    """Nothing a refused write from the store changed or dropped."""
    assert fp.read_bytes() == before
    assert not series.closed and os.path.isdir(series.hidden_dir)
    assert store_save.heldStore(series) is not None and store_save.ahead(series)
    store = store_save.heldStore(series).store
    assert store.seriesData()["obj_attrs"]["axon"]["comment"] == "a separately saved edit"
    if edited:
        assert series.loadSection(1).thickness == 0.2


@pytest.mark.parametrize("edited", [False, True], ids=["stub", "edited-working-file"])
def test_close_refuses_a_store_section_changed_under_its_key(
    edited, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, series = _saved_over_a_changed_section(tmp_path, edited)
    before = fp.read_bytes()
    notices = _notices(series)
    with pytest.raises(series_module.SeriesSaveError):
        series.close()
    assert len(notices) == 1 and "section 1 in the local store" in notices[0]
    _all_kept(fp, before, series, edited)
    store_save.release(series)


## how a stored trace row was damaged: (column, new value of it from its rest)
ROW_DAMAGE = {
    "count": ("npts", lambda rest: -1),
    "opening": ("rest", lambda rest: b"!" + rest[1:]),
    "inside": ("rest", lambda rest: rest[:1] + b"!" + rest[2:]),
    "empty": ("rest", lambda rest: b"[]"),
    "spaced": ("rest", lambda rest: rest[:1] + b" " + rest[1:]),
    "number": ("rest", lambda rest: 42),
    "nested": ("rest", lambda rest: b"[" * 1500 + b"0" + b"]" * 1500),
}


@pytest.mark.parametrize("key_too", [False, True], ids=["row", "row-and-key"])
@pytest.mark.parametrize("damage", sorted(ROW_DAMAGE))
@pytest.mark.parametrize("write", ["close", "export"])
def test_a_damaged_row_is_never_written_as_it_is_stored(
    write, damage, key_too, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    """The store's own bytes are written only where loading the section and
    encoding it gives the same: any other row ends as it does with no bytes
    taken from the store."""
    from PyReconstruct.modules.datatypes import store_recovery

    def run(sub, load_only):
        fp = _written_by_this_app(tmp_path / sub)
        series = _open(fp)
        section = series.loadSection(1)
        section.thickness = 0.1
        section.save()
        series.save()
        assert series.saveToStore()
        _notices(series)
        # no other source holds the section as saved
        section.thickness = 0.2
        section.save()
        before = fp.read_bytes()
        store = store_save.heldStore(series).store
        row_id, rest = store.con.execute(
            "SELECT id, rest FROM trace WHERE snum=1 AND shape=0 AND npts>1 LIMIT 1"
        ).fetchone()
        column, value = ROW_DAMAGE[damage]
        store.con.execute(f"UPDATE trace SET {column}=? WHERE id=?", (value(rest), row_id))
        if key_too and damage != "number":  # no bytes to take a key of
            key = hashlib.sha256(fast_dumps(store.readSectionEncoded(1))).digest()
            store.con.execute("UPDATE section_key SET key=? WHERE snum=1", (key,))
        out = fp if write == "close" else tmp_path / sub / "out.jser"
        with monkeypatch.context() as m:
            if load_only:
                m.setattr(hybrid_store.HybridStore, "sectionPart", lambda self, snum: None)
            try:
                if write == "close":
                    series.close()
                else:
                    store_save.release(series)
                    store_recovery.exportStore(str(fp), str(out))
                error = None
            except Exception as e:
                error = type(e)
            finally:
                store_save.release(series)
        written = out.read_bytes() if out.exists() else None
        return error, None if written == before else written

    assert run("new", load_only=False) == run("loaded", load_only=True)


@pytest.mark.parametrize("jser_too", [False, True], ids=["row", "row-and-jser"])
@pytest.mark.parametrize("damage", sorted(ROW_DAMAGE))
def test_a_stubbed_section_s_damaged_row_is_never_written_as_it_is_stored(
    damage, jser_too, tmp_path, switch_on, monkeypatch,  # noqa: F811
):
    """As above, for a Save of the .jser that takes a stub's section from the
    store, with the .jser's own copy whole and changed."""
    monkeypatch.setenv(store_save.ENV_MODE, store_save.MODE_JSER)

    def run(sub, load_only):
        fp = _written_by_this_app(tmp_path / sub)
        series = _open(fp)
        _notices(series)
        store = store_save.heldStore(series).store
        row_id, rest = store.con.execute(
            "SELECT id, rest FROM trace WHERE snum=1 AND shape=0 AND npts>1 LIMIT 1"
        ).fetchone()
        column, value = ROW_DAMAGE[damage]
        store.con.execute(f"UPDATE trace SET {column}=? WHERE id=?", (value(rest), row_id))
        if jser_too:
            _change_in_the_jser(series, 1)
        assert 1 in series._lazy
        before = fp.read_bytes()
        out = tmp_path / sub / "out.jser"
        with monkeypatch.context() as m:
            if load_only:
                m.setattr(hybrid_store.HybridStore, "sectionPart", lambda self, snum: None)
            try:
                series.saveJser(str(out))
                error = None
            except Exception as e:
                error = type(e)
            finally:
                store_save.release(series)
        assert fp.read_bytes() == before
        return error, out.read_bytes().partition(b'],"series":')[0] if out.exists() else None

    assert run("new", load_only=False) == run("loaded", load_only=True)


def test_save_as_refuses_a_store_section_changed_under_its_key(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    # edited: Save As writes out every other section from the store first
    fp, series = _saved_over_a_changed_section(tmp_path, edited=True)
    before = fp.read_bytes()
    notices = _notices(series)
    new_fp = tmp_path / "moved" / "renamed.jser"
    new_fp.parent.mkdir()
    with pytest.raises(series_module.SeriesSaveError):
        series.move(str(new_fp))
    assert len(notices) == 1 and "section 1 in the local store" in notices[0]
    assert series.jser_fp == str(fp) and os.listdir(new_fp.parent) == []
    _all_kept(fp, before, series, edited=True)
    store_save.release(series)


def test_a_pretty_write_checks_each_section_against_its_key(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, series = _saved_over_a_changed_section(tmp_path, edited=True)
    monkeypatch.setenv(jser_format.PRETTY_ENV_VAR, "1")
    before = fp.read_bytes()
    notices = _notices(series)
    with pytest.raises(series_module.SeriesSaveError):
        series.close()
    assert len(notices) == 1 and "section 1 in the local store" in notices[0]
    _all_kept(fp, before, series, edited=True)
    store_save.release(series)


# ---------------------------------------------------------------------------
# a section changed in the store under its key, written from a matching source
# ---------------------------------------------------------------------------

def _changed_after_its_save(tmp_path, monkeypatch, source, pretty=False):
    """A store-only Save, then one saved section changed in the store under its key.

    Returns (.jser, the bytes today's Save writes, the series, that section).
    With source "working-file" it is the edited section, whose working file
    holds it as saved and the .jser does not. With "jser" it is another,
    still a stub, which the .jser holds; the .jser is touched, so its splice
    index no longer matches it and the write reads the section from the store.
    With `pretty`, the .jser this app wrote is minified, and every later write pretty.
    """
    fp = _written_by_this_app(tmp_path)
    if pretty:
        monkeypatch.setenv(jser_format.PRETTY_ENV_VAR, "1")
    expected = _today_saved(fp, tmp_path, monkeypatch)
    series = _open(fp)
    edited = _edit(series)
    assert series.saveToStore()
    if source == "working-file":
        snum = edited
    else:
        snum = max(n for n in series.sections if n != edited)
        assert snum in series._lazy
        st = fp.stat()
        os.utime(fp, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    _change_in_the_store(fp, snum)
    return fp, expected, series, snum


def _kept_again_from_the_jser(fp, snum, monkeypatch):
    """The store gave up the .jser: the next open reads the .jser, then keeps it."""
    opens = _store_opens(monkeypatch)
    for came_from_store in (False, True):
        series = _open(fp)
        try:
            assert opens == ([series.name] if came_from_store else [])
            assert series.loadSection(snum).thickness != 0.123
        finally:
            series.close()


@pytest.mark.parametrize("source", ["working-file", "jser"])
@pytest.mark.parametrize("pretty", [False, True], ids=["compact", "pretty"])
def test_close_writes_a_section_changed_under_its_key_from_a_matching_source(
    source, pretty, tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, expected, series, snum = _changed_after_its_save(tmp_path, monkeypatch, source, pretty)
    notices = _notices(series)
    series.close()
    assert notices == [] and series.closed
    assert fp.read_bytes() == expected
    _kept_again_from_the_jser(fp, snum, monkeypatch)


def test_save_as_writes_a_section_changed_under_its_key_from_its_working_file(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, expected, series, snum = _changed_after_its_save(tmp_path, monkeypatch, "working-file")
    new_fp = tmp_path / "moved" / "renamed.jser"
    new_fp.parent.mkdir()
    series.move(str(new_fp))
    assert store_save.heldStore(series) is None
    assert fp.read_bytes() == expected
    series.saveJser()
    series.close()
    assert new_fp.exists()


def test_turning_the_store_off_writes_a_section_changed_under_its_key_from_its_working_file(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    from PyReconstruct.modules.datatypes import local_stores

    fp, expected, series, snum = _changed_after_its_save(tmp_path, monkeypatch, "working-file")
    report = local_stores.turnOff(series)
    assert report.written == [str(fp)] and report.failed == []
    assert store_save.heldStore(series) is None
    assert fp.read_bytes() == expected
    series.close()


def test_a_resumed_working_folder_writes_a_section_changed_under_its_key_from_its_file(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, expected, series, snum = _changed_after_its_save(tmp_path, monkeypatch, "working-file")
    # a force quit: the working folder and the store stay
    store_save.release(series)
    series.leave_open = True
    series.close()
    series = _open(fp)
    assert store_save.heldStore(series) is not None and store_save.ahead(series)
    # the key is unchanged, so this Save does not take the section again
    assert series.saveToStore()
    series.close()
    assert fp.read_bytes() == expected


def test_a_section_found_in_no_other_source_with_its_key_is_refused(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    fp, expected, series, snum = _changed_after_its_save(tmp_path, monkeypatch, "working-file")
    before = fp.read_bytes()
    section = series.loadSection(snum)
    section.thickness = 0.2
    section.save()
    notices = _notices(series)
    with pytest.raises(series_module.SeriesSaveError):
        series.close()
    assert len(notices) == 1 and f"section {snum} in the local store" in notices[0]
    assert fp.read_bytes() == before
    assert store_save.heldStore(series) is not None and store_save.ahead(series)
    assert series.loadSection(snum).thickness == 0.2
    store_save.release(series)


# ---------------------------------------------------------------------------
# when the store cannot hold a Save
# ---------------------------------------------------------------------------

def test_a_save_the_store_cannot_hold_is_today_s_and_so_is_the_next_open(
    mode, tmp_path, switch_on, notes, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch)
    fp = _kept(PARITY, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    name = series.name
    _edit(series)
    with monkeypatch.context() as m:
        m.setattr(store_save, "openedSection", lambda *a: None)
        _save(series)
    # the .jser holds the Save at once, and the store is let go
    assert fp.read_bytes() == expected_bytes
    assert store_save.heldStore(series) is None
    assert any("not kept in step" in n for n in notes)
    series.close()
    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)  # today's, and kept again
    try:
        assert opens == [name]
        assert _snapshot(series) == expected
    finally:
        series.close()
    series = _open(fp)
    try:
        assert opens == [name] * 2
    finally:
        series.close()


def test_a_log_naming_a_lone_surrogate_is_kept_by_the_store(mode, tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    _edit(series)
    series.addLog("\ud800", None, "Create object")  # a name SQLite text cannot hold
    _save(series)
    assert store_save.heldStore(series) is not None
    assert not any("not kept" in n or "not the local store" in n for n in notes)
    series.close()
    with open(fp, "rb") as f:
        assert b"\\ud800" in f.read()  # the .jser has it, as today's Save writes it
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
        assert "\ud800" in {log.obj_name for log in series.getFullHistory().all_logs}
    finally:
        series.close()


def test_a_working_file_changed_while_it_is_saved_is_not_kept(tmp_path, switch_on, notes, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    name = series.name
    snum = _edit(series)
    real = store_save._commit

    def changed_meanwhile(series, *a):
        path = os.path.join(series.getwdir(), series.sections[snum])
        with open(path, "ab") as f:
            f.write(b" ")
        return real(series, *a)

    monkeypatch.setattr(store_save, "_commit", changed_meanwhile)
    series.saveJser()
    assert store_save.heldStore(series) is None
    assert any("changed while it was saved" in n for n in notes)
    series.close()
    series = _open(fp)
    try:
        assert opens == [name]  # the import's open, not one from the store
    finally:
        series.close()


def test_a_section_an_open_would_write_otherwise_is_stored_anew_at_the_next_save(
    mode, tmp_path, switch_on, notes, monkeypatch,  # noqa: F811
):
    expected_bytes = _today_saved(PARITY, tmp_path, monkeypatch)
    fp = _copy(PARITY, tmp_path / "s")
    with monkeypatch.context() as m:
        # as if an open of the next .jser would write every section otherwise
        m.setattr(store_save, "opensAlike", lambda *a: False)
        _open(fp).close()
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    _edit(series)
    _save(series)  # a store-only Save cannot: it writes the .jser instead
    assert fp.read_bytes() == expected_bytes
    assert store_save.heldStore(series) is not None
    series.close()
    expected = _today(fp, tmp_path, monkeypatch)
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
        assert _snapshot(series) == expected
    finally:
        series.close()
    assert notes == [] if mode == store_save.MODE_JSER else len(notes) == 1


def test_an_inserted_section_is_held_as_the_next_open_writes_it(tmp_path, switch_on, monkeypatch):  # noqa: F811
    src = rich_series(tmp_path)
    fp = _kept(src, tmp_path)
    series = _open(fp)
    series.insertSection(1, "inserted.tif", 0.00254, 0.05, log_event=True)
    raw = (series.getwdir() and open(os.path.join(series.getwdir(), series.sections[1]), "rb").read())
    series.saveJser()
    held = series._local_store.store.readSection(1)
    series.close()
    # the working file's keys are in another order than an open writes them
    assert fast_dumps(held) != raw
    assert fast_dumps(held) == fast_dumps(store_save.openedSection(raw, 1))


def test_opens_alike_is_judged_on_the_bytes_an_open_writes(tmp_path, monkeypatch):
    monkeypatch.delenv(store_open.ENV_SWITCH, raising=False)
    series = _open(_copy(PARITY, tmp_path))
    try:
        with open(os.path.join(series.getwdir(), series.sections[0]), "rb") as f:
            good = f.read()
    finally:
        series.close()
    assert store_save.opensAlike(good, 0)
    # a section an open fills in (a key missing) is not the bytes it writes
    lacking = fast_loads(good)
    del lacking["mag"]
    lacking_raw = fast_dumps(lacking)
    assert not store_save.opensAlike(lacking_raw, 0)


def test_a_store_only_save_the_store_cannot_take_is_left_to_the_jser(
    tmp_path, switch_on, store_mode, notes, monkeypatch,  # noqa: F811
):
    fp = _kept(PARITY, tmp_path)
    series = _open(fp)
    _edit(series)
    with monkeypatch.context() as m:
        m.setattr(store_save, "openedSection", lambda *a: None)
        assert series.saveToStore() is False
    assert store_save.heldStore(series) is not None  # as it was
    assert not store_save.ahead(series)
    series.close()


# ---------------------------------------------------------------------------
# the hash of the file written
# ---------------------------------------------------------------------------

def test_the_hash_starts_over_when_the_write_does(tmp_path):
    hasher = store_save.JserHasher()
    with open(tmp_path / "f", "w+b") as raw:
        f = hasher.wrap(raw)
        f.write(b"first try")
        f.seek(0)
        f.truncate()
        f.write(b"second")
    assert hasher.digest() == hashlib.sha256(b"second").hexdigest()


@pytest.mark.parametrize("move", ["seek-elsewhere", "truncate-elsewhere", "other-call"])
def test_a_write_the_hash_cannot_follow_gives_no_hash(move, tmp_path):
    hasher = store_save.JserHasher()
    with open(tmp_path / "f", "w+b") as raw:
        f = hasher.wrap(raw)
        f.write(b"abc")
        if move == "seek-elsewhere":
            f.seek(1)
        elif move == "truncate-elsewhere":
            f.truncate(1)
        else:
            f.flush()
    assert hasher.digest() is None


def test_a_save_whose_write_cannot_be_hashed_hashes_the_file(tmp_path, switch_on, monkeypatch):  # noqa: F811
    fp = _kept(PARITY, tmp_path)
    opens = _store_opens(monkeypatch)
    series = _open(fp)
    _edit(series)
    monkeypatch.setattr(store_save.JserHasher, "digest", lambda self: None)
    series.saveJser()
    series.close()
    series = _open(fp)
    try:
        assert opens == [series.name] * 2
    finally:
        series.close()
