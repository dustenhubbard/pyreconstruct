"""A resumed working folder whose section file has no mag.

An open of a .jser gives a section saved with no mag the one the other
sections use (seriesMag; test_new_series_calibration.py). A working folder
resumed after a crash is read from its files instead, and a section file there
with no mag (one edited by hand) takes the same value: from the other working
files, the same for every section that has none, whichever loader reads it. A
section that has a mag keeps it. Resuming can fill a local store stub,
but leaves the existing section data alone.
"""

import json
from pathlib import Path

import pytest

from PyReconstruct.modules.datatypes import Series, lazy_sections, section_rows, store_open, store_save
from PyReconstruct.modules.datatypes.hybrid_store import ENV_DIR
from PyReconstruct.modules.datatypes.section_read_ahead import READ_AHEAD

from test_new_series_calibration import _image

## a section file with no mag key
NONE = object()


def _crashed(tmp_path, mags, removed=()):
    """A .jser of len(mags) sections, opened, its working files given these
    mags (NONE: no key), the files of `removed` deleted, and left as a crash
    leaves it. Returns the .jser's path."""
    images = tmp_path / "images"
    images.mkdir()
    series = Series.new(
        [_image(str(images), f"{n:02}.png") for n in range(len(mags))], "resumed", 0.002, 0.05,
    )
    fp = tmp_path / "resumed.jser"
    series.saveJser(save_fp=str(fp), close=True)
    first = Series.openJser(str(fp))
    for n, mag in enumerate(mags):
        f = Path(first.presentSection(n))  # with the store on, a stub is filled first
        data = json.loads(f.read_text())
        if mag is NONE:
            del data["mag"]
        else:
            data["mag"] = mag
        f.write_text(json.dumps(data))
    for n in removed:
        Path(first.getwdir(), first.sections[n]).unlink()
    # what a crash leaves: the working folder, and a store no process holds
    store_save.release(first)
    first.leave_open = True
    first.close()
    return fp


def _folder(fp) -> Path:
    return fp.parent / f".{fp.stem}"


def _files(fp) -> dict:
    return {f.name: f.read_bytes() for f in _folder(fp).iterdir() if f.is_file()}


def _loaded(series) -> list:
    return [series.loadSection(n).mag for n in sorted(series.sections)]


def _listed(series) -> list:
    return [series.data["sections"][n]["mag"] for n in sorted(series.sections)]


@pytest.fixture(params=["off", "on"])
def store(request, tmp_path, monkeypatch):
    """The local store switch, both ways."""
    monkeypatch.setenv(ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1" if request.param == "on" else "0")
    return request.param


@pytest.mark.parametrize(
    "mags, removed, expected",
    [
        # the reproduction in the review: the one the other section uses
        ([NONE, 0.0011], (), [0.0011, 0.0011]),
        # the most common of the others
        ([0.0031, 0.0011, NONE, 0.0011], (), [0.0031, 0.0011, 0.0011, 0.0011]),
        # a tie: the first of them in section order
        ([0.0031, NONE, 0.0011], (), [0.0031, 0.0031, 0.0011]),
        # several with none take one value; the first is section 0
        ([NONE, 0.0031, NONE, 0.0011, NONE], (), [0.0031, 0.0031, 0.0031, 0.0011, 0.0031]),
        # a section number with no file does not count: a tie again, not 0.0011
        ([0.0031, NONE, 0.0011, 0.0011], (2,), [0.0031, 0.0031, 0.0011]),
        # none in the series: the Reconstruct default
        ([NONE, NONE], (), [0.00254, 0.00254]),
        # a mag that is not a positive number is kept, and does not count
        ([NONE, 0, -0.5], (), [0.00254, 0, -0.5]),
    ],
)
def test_a_resumed_section_with_no_mag_takes_the_series_mag(qapp, tmp_path, store, mags, removed, expected):
    fp = _crashed(tmp_path, mags, removed)
    files = _files(fp)

    series = Series.openJser(str(fp))
    try:
        assert store_save.heldStore(series) is not None or store == "off"
        assert _listed(series) == expected
        assert _loaded(series) == expected
        # read again, the same
        assert _loaded(series) == _listed(series) == expected
        # the complete working files were left alone
        assert {k: v for k, v in _files(fp).items() if k in files} == files
    finally:
        series.close()


@pytest.mark.parametrize("rewrite", [False, True], ids=["untouched", "rewritten"])
def test_a_resumed_section_with_no_mag_saves_and_reopens_with_it(qapp, tmp_path, store, rewrite):
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    expected = [0.0031, 0.0011, 0.0011, 0.0011]
    working = _folder(fp)
    contours = {
        f.name: json.loads(f.read_text())["contours"]
        for f in working.iterdir() if f.suffix[1:].isdigit()
    }

    series = Series.openJser(str(fp))
    try:
        assert (store_save.heldStore(series) is not None) == (store == "on")
        assert _loaded(series) == _listed(series) == expected
        if rewrite:
            series.loadSection(1).save()
        series.saveJser()
    finally:
        # A resumed series normally leaves the working folder for the window.
        # Remove it on close so the next open has to use the saved data.
        series.leave_open = False
        series.close()
    assert not working.exists()

    # the saved mags are unchanged, and the one with none opens as before
    saved = [s for s in json.loads(fp.read_text())["sections"] if s]
    assert [saved[n]["mag"] for n in (0, 2, 3)] == [0.0031, 0.0011, 0.0011]
    if rewrite:
        assert saved[1]["mag"] == expected[1]
    else:
        assert "mag" not in saved[1]
    reopened = Series.openJser(str(fp))
    try:
        assert (store_save.heldStore(reopened) is not None) == (store == "on")
        assert _loaded(reopened) == _listed(reopened) == expected
        for snum, name in reopened.sections.items():
            data = json.loads(Path(reopened.presentSection(snum)).read_text())
            assert data["contours"] == contours[name]
    finally:
        reopened.close()
    assert not working.exists()


def test_workers_give_a_resumed_section_with_no_mag_the_series_mag(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv(store_open.ENV_SWITCH, "0")
    fp = _crashed(tmp_path, [0.0031, NONE, 0.0011, 0.0011])
    monkeypatch.setattr(section_rows, "PARALLEL_MIN_BYTES", 0)
    monkeypatch.setattr(section_rows, "MAIN_GUARDED", True)
    from_workers = []
    real = section_rows._rowsFromWorker

    def recording(n, series, result):
        rows = real(n, series, result)
        if rows is not None:
            from_workers.append(n)
        return rows

    monkeypatch.setattr(section_rows, "_rowsFromWorker", recording)

    series = Series.openJser(str(fp))
    try:
        assert sorted(from_workers) == [0, 1, 2, 3]
        assert _listed(series) == [0.0031, 0.0011, 0.0011, 0.0011]
    finally:
        series.close()


def test_a_section_read_ahead_with_no_mag_takes_the_series_mag(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv(store_open.ENV_SWITCH, "0")
    fp = _crashed(tmp_path, [0.0011, NONE, 0.0011])
    series = Series.openJser(str(fp))
    taken = []
    real = READ_AHEAD.take

    def take(owner, number, path):
        prepared = real(owner, number, path)
        taken.append(prepared is not None)
        return prepared

    monkeypatch.setattr(READ_AHEAD, "take", take)
    try:
        path = series.presentSection(1)
        READ_AHEAD.start(series, 1, path)
        worker = READ_AHEAD._worker
        if worker is not None:
            worker.join(10)  # the read is done
        assert series.loadSection(1).mag == 0.0011
        assert taken == [True]
    finally:
        READ_AHEAD.drop()
        series.close()


def test_a_folder_whose_sections_all_have_a_mag_reads_nothing_more(qapp, tmp_path, store, monkeypatch):
    fp = _crashed(tmp_path, [0.0031, 0.0011, 0.0011])

    def unread(self):
        raise AssertionError("no section lacks a mag")

    monkeypatch.setattr(Series, "missingMag", unread, raising=False)
    series = Series.openJser(str(fp))
    try:
        assert _loaded(series) == _listed(series) == [0.0031, 0.0011, 0.0011]
    finally:
        series.close()


def test_the_series_mag_is_read_once_for_the_series(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv(store_open.ENV_SWITCH, "0")
    fp = _crashed(tmp_path, [NONE, 0.0011, 0.0011])
    series = Series.openJser(str(fp))
    try:
        assert series.loadSection(0).mag == 0.0011
        # another writer changes the other sections' files: the section with
        # none keeps the value it was given
        for n in (1, 2):
            f = Path(series.presentSection(n))
            data = json.loads(f.read_text())
            data["mag"] = 0.0031
            f.write_text(json.dumps(data))
        assert _loaded(series) == [0.0011, 0.0031, 0.0031]
    finally:
        series.close()


def test_a_stub_gives_its_mag_without_being_filled(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_DIR, str(tmp_path / "stores"))
    monkeypatch.setenv(store_open.ENV_SWITCH, "1")
    images = tmp_path / "images"
    images.mkdir()
    series = Series.new([_image(str(images), f"{n}.png") for n in range(3)], "lazy", 0.0011, 0.05)
    fp = tmp_path / "lazy.jser"
    series.saveJser(save_fp=str(fp), close=True)
    Series.openJser(str(fp)).close()  # the store keeps it

    series = Series.openJser(str(fp))  # from the store: every section a stub
    try:
        assert series._lazy == {0, 1, 2}
        f = Path(series.presentSection(0))
        data = json.loads(f.read_text())
        del data["mag"]
        f.write_text(json.dumps(data))
        assert series.loadSection(0).mag == 0.0011
        assert series._lazy == {1, 2}
        for n in (1, 2):
            assert Path(series.getwdir(), series.sections[n]).read_bytes().startswith(lazy_sections.MAGIC)
    finally:
        series.close()
