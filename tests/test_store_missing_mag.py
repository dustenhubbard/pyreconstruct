"""The local store holds a resumed section with no mag as the .jser opens it.

A working folder resumed after a crash can hold a section file with no mag
(test_resumed_folder_mag.py). Save writes that file into the .jser as it is,
and an open of the .jser gives it the mag the other sections use (seriesMag).
The store keeps each saved section as that open writes it (store_save.py), so
it holds that mag too, worked out again at each Save, and every later open,
from the store, from the .jser, after a second crash, or from a store written
out, reads the same section. The .jser still holds the file with no mag.
"""

import json
import shutil
from pathlib import Path

import pytest

from PyReconstruct.modules.datatypes import Series, store_open, store_recovery, store_save
from PyReconstruct.modules.datatypes.hybrid_store import ENV_DIR, storePaths

from test_resumed_folder_mag import NONE, _crashed, _listed, _loaded


@pytest.fixture
def on(tmp_path, monkeypatch):
    """The store switch on, its stores in tmp_path."""
    monkeypatch.setenv(ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")
    monkeypatch.delenv(store_save.ENV_MODE, raising=False)


def _save(series, mode):
    """Save as the window does: the store alone when it can take it, else the .jser."""
    if mode == "store" and series.saveToStore():
        return "store"
    series.saveJser()
    return "jser"


def _close(series):
    """Close for good: the working folder goes, so the next open reads what was saved."""
    folder = Path(series.getwdir())
    series.leave_open = False
    series.close()
    assert not folder.exists()


def _crash(series):
    """What a crash leaves: the working folder, and a store no process holds."""
    store_save.release(series)
    series.leave_open = True
    series.close()


def _stored(fp) -> dict:
    """snum -> (stored mag, as_working) of the store kept for this .jser."""
    held = store_open.StoreForOpen.attempt(str(fp))
    assert held is not None
    try:
        rows = {
            snum: bool(working)
            for snum, working in held.store.con.execute("SELECT snum, as_working FROM section_key")
        }
        return {snum: (held.store.readSection(snum)["mag"], rows[snum]) for snum in held.store.sectionNumbers()}
    finally:
        held.close()


def _saved(fp) -> list:
    """The mag each section of the .jser holds, "none" for no key."""
    return [s.get("mag", "none") for s in json.loads(Path(fp).read_text())["sections"] if s]


def _sections(series) -> dict:
    """snum -> the section file an open wrote, but for its mag."""
    out = {}
    for snum in sorted(series.sections):
        data = json.loads(Path(series.presentSection(snum)).read_text())
        data.pop("mag")
        out[snum] = data
    return out


def _as_the_jser_opens(fp, tmp_path, monkeypatch) -> tuple:
    """(mags, section files) of an open of a copy of the .jser with the store off."""
    copy = tmp_path / "truth" / Path(fp).name
    copy.parent.mkdir(exist_ok=True)
    shutil.copyfile(fp, copy)
    monkeypatch.setenv(store_open.ENV_SWITCH, "0")
    series = Series.openJser(str(copy))
    try:
        return _loaded(series), _sections(series)
    finally:
        _close(series)
        shutil.rmtree(copy.parent)
        monkeypatch.setenv(store_open.ENV_SWITCH, "1")


def _opens(fp, tmp_path, monkeypatch, expected, *, from_store=True):
    """Open the .jser: every section as an open of the .jser with the store off gives it."""
    truth, sections = _as_the_jser_opens(fp, tmp_path, monkeypatch)
    assert truth == expected
    imports = []
    real = store_open.StoreForOpen.importOpened

    def importing(self, *args, **kwargs):
        imports.append(True)
        return real(self, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(store_open.StoreForOpen, "importOpened", importing)
        series = Series.openJser(str(fp))
    try:
        assert store_save.heldStore(series) is not None
        # from the store, or from the .jser and then kept in the store
        assert imports == ([] if from_store else [True])
        assert _listed(series) == _loaded(series) == expected
        assert _sections(series) == sections
    finally:
        _close(series)


@pytest.mark.parametrize("mode", ["jser", "store"])
@pytest.mark.parametrize(
    "mags, expected",
    [
        ([0.0031, NONE, 0.0011, 0.0011], [0.0031, 0.0011, 0.0011, 0.0011]),
        # several with none, the first of them section 0
        ([NONE, 0.0031, NONE, 0.0011, NONE], [0.0031, 0.0031, 0.0031, 0.0011, 0.0031]),
        # an explicit 0.00254 is kept, and counts
        ([0.00254, NONE, 0.0011, 0.00254], [0.00254, 0.00254, 0.0011, 0.00254]),
        # none in the series: the Reconstruct default
        ([NONE, NONE], [0.00254, 0.00254]),
    ],
)
def test_the_store_holds_a_resumed_section_with_no_mag_as_the_jser_opens_it(
    qapp, tmp_path, on, monkeypatch, mode, mags, expected
):
    fp = _crashed(tmp_path, mags)
    bare = [n for n, mag in enumerate(mags) if mag is NONE]

    series = Series.openJser(str(fp))
    try:
        assert store_save.heldStore(series) is not None
        # the store cannot hold a file an open writes otherwise: Save writes the .jser
        assert _save(series, mode) == "jser"
    finally:
        _close(series)

    # the .jser holds the working file as it is; the store, as the .jser opens
    assert [mag for n, mag in enumerate(_saved(fp)) if n in bare] == ["none"] * len(bare)
    assert [mag for n, mag in enumerate(_saved(fp)) if n not in bare] == [
        mag for mag in mags if mag is not NONE
    ]
    stored = _stored(fp)
    assert [stored[n][0] for n in sorted(stored)] == expected
    # held otherwise than its working file, so a Save into the store alone
    # cannot write the .jser from it
    assert [stored[n][1] for n in bare] == [False] * len(bare)

    # a clean open from the store, and again
    _opens(fp, tmp_path, monkeypatch, expected)
    _opens(fp, tmp_path, monkeypatch, expected)


def test_a_second_crash_and_resume_keeps_the_series_mag(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    expected = [0.0031, 0.0011, 0.0011, 0.0011]

    series = Series.openJser(str(fp))
    series.saveJser()
    _crash(series)

    series = Series.openJser(str(fp))  # resumes the same folder
    try:
        assert store_save.heldStore(series) is not None
        assert _listed(series) == _loaded(series) == expected
        assert "mag" not in json.loads(Path(series.presentSection(1)).read_text())
        series.saveJser()
    finally:
        _close(series)
    assert _stored(fp)[1] == (0.0011, False)
    _opens(fp, tmp_path, monkeypatch, expected)


def test_a_store_made_again_from_the_jser_gives_the_same_mags(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    expected = [0.0031, 0.0011, 0.0011, 0.0011]
    series = Series.openJser(str(fp))
    series.saveJser()
    _close(series)
    _opens(fp, tmp_path, monkeypatch, expected)

    # the store is lost: the open reads the .jser and keeps it again
    db_fp, _ = storePaths(str(fp))
    for f in Path(db_fp).parent.glob(Path(db_fp).name + "*"):
        f.unlink()
    _opens(fp, tmp_path, monkeypatch, expected, from_store=False)
    # that open wrote the mag into its working file
    assert _stored(fp)[1] == (0.0011, True)
    _opens(fp, tmp_path, monkeypatch, expected)


def test_a_store_written_out_gives_the_same_mags(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    expected = [0.0031, 0.0011, 0.0011, 0.0011]
    series = Series.openJser(str(fp))
    series.saveJser()
    _close(series)

    out = tmp_path / "out" / "written.jser"
    out.parent.mkdir()
    assert store_recovery.exportStore(str(fp), str(out)) == str(out)
    assert _saved(out) == expected
    truth, _ = _as_the_jser_opens(out, tmp_path, monkeypatch)
    assert truth == expected
    # and the .jser itself is unchanged by it
    assert _saved(fp) == [0.0031, "none", 0.0011, 0.0011]


@pytest.mark.parametrize("change", ["mag", "removed"])
def test_the_store_follows_a_change_to_the_other_sections(qapp, tmp_path, on, monkeypatch, change):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    series = Series.openJser(str(fp))
    try:
        series.saveJser()
        assert store_save.heldStore(series).store.readSection(1)["mag"] == 0.0011
        # then the sections the value came from change, and section 1 is
        # left alone: the .jser now opens it with another value
        if change == "mag":
            for n in (2, 3):
                section = series.loadSection(n)
                section.mag = 0.0031
                section.save()
            expected = [0.0031, 0.0031, 0.0031, 0.0031]
        else:
            series.deleteSections([2])
            expected = [0.0031, 0.0031, 0.0011]
        assert _save(series, "store") == "jser"
    finally:
        _close(series)
    assert _saved(fp)[1] == "none"
    stored = _stored(fp)
    assert [stored[n][0] for n in sorted(stored)] == expected
    _opens(fp, tmp_path, monkeypatch, expected)


def test_once_opened_the_section_keeps_the_mag_it_opened_with(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    series = Series.openJser(str(fp))
    series.saveJser()
    _close(series)

    # an open writes the mag into the section's file, as an open of the
    # .jser does, so a later change to the other sections leaves it be
    series = Series.openJser(str(fp))
    try:
        assert "mag" in json.loads(Path(series.presentSection(1)).read_text())
        for n in (2, 3):
            section = series.loadSection(n)
            section.mag = 0.0031
            section.save()
        _save(series, "store")
    finally:
        _close(series)
    expected = [0.0031, 0.0011, 0.0031, 0.0031]
    assert _saved(fp) == expected
    _opens(fp, tmp_path, monkeypatch, expected)


def test_a_section_saved_with_its_mag_is_held_as_it_is(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    series = Series.openJser(str(fp))
    try:
        series.loadSection(1).save()  # shown and saved: the file has the mag now
        assert _save(series, "store") == "jser"
    finally:
        _close(series)
    assert _saved(fp) == [0.0031, 0.0011, 0.0011, 0.0011]
    assert _stored(fp)[1] == (0.0011, True)
    _opens(fp, tmp_path, monkeypatch, [0.0031, 0.0011, 0.0011, 0.0011])


def test_a_save_reads_no_stored_mag_when_every_file_has_one(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, 0.0011, 0.0011])

    def unread(store):
        raise AssertionError("no section lacks a mag")

    monkeypatch.setattr(store_save, "_storedMags", unread, raising=False)
    series = Series.openJser(str(fp))
    try:
        # the resumed files are not written as an open writes them
        assert _save(series, "store") == "jser"
    finally:
        _close(series)
    series = Series.openJser(str(fp))  # from the store
    try:
        section = series.loadSection(0)
        section.mag = 0.0011
        section.save()
        # a Save the store can hold alone still goes to the store alone
        assert _save(series, "store") == "store"
        assert store_save.ahead(series)
    finally:
        _close(series)
    _opens(fp, tmp_path, monkeypatch, [0.0011, 0.0011, 0.0011])


def test_a_second_save_with_no_change_leaves_the_held_section_alone(qapp, tmp_path, on, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    series = Series.openJser(str(fp))
    try:
        series.saveJser()
        opened = []
        real = store_save.openedSection

        def recording(raw, snum, *args, **kwargs):
            opened.append(snum)
            return real(raw, snum, *args, **kwargs)

        monkeypatch.setattr(store_save, "openedSection", recording)
        series.saveJser()
        assert opened == []
    finally:
        _close(series)
    assert _stored(fp)[1] == (0.0011, False)


def test_the_mag_counts_sections_the_store_holds_as_their_files(qapp, tmp_path, on, monkeypatch):
    from test_new_series_calibration import _image

    images = tmp_path / "images"
    images.mkdir()
    series = Series.new([_image(str(images), f"{n}.png") for n in range(4)], "held", 0.0011, 0.05)
    fp = tmp_path / "held.jser"
    series.saveJser(save_fp=str(fp), close=True)
    series = Series.openJser(str(fp))  # the store keeps it
    try:
        section = series.loadSection(0)
        section.mag = 0.0031
        section.save()
        series.saveJser()
    finally:
        _close(series)
    # a session from the store: section 2's file loses its mag, then a crash
    series = Series.openJser(str(fp))
    f = Path(series.presentSection(2))
    data = json.loads(f.read_text())
    del data["mag"]
    f.write_text(json.dumps(data))
    _crash(series)

    read = []
    real = store_save._jserMag

    def recording(series, mags, stored_mags):
        read.append(set(mags))
        return real(series, mags, stored_mags)

    monkeypatch.setattr(store_save, "_jserMag", recording)
    expected = [0.0031, 0.0011, 0.0011, 0.0011]
    series = Series.openJser(str(fp))  # resumed
    try:
        assert _listed(series) == expected
        series.saveJser()
    finally:
        _close(series)
    # the other sections were not read: the store holds them as their files
    assert read == [{2}]
    assert _stored(fp)[2] == (0.0011, False)
    _opens(fp, tmp_path, monkeypatch, expected)
