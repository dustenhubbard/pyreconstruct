"""A local Save and another writer's .jser must both survive close."""
import errno
import os

import pytest

from PyReconstruct.modules.constants import fast_dumps, fast_loads
from PyReconstruct.modules.datatypes import store_open, store_recovery, store_save
from PyReconstruct.modules.datatypes.series import SeriesSaveError

from test_hybrid_store import PARITY, store_root  # noqa: F401  (fixture)
from test_store_open import _Asked, _open, switch_on  # noqa: F401  (fixture)
from test_store_save import store_mode  # noqa: F401  (fixture)
from test_store_save_gui import kept  # noqa: F401  (fixture)


def _saved(tmp_path):
    data = fast_loads(PARITY.read_bytes())
    del data["sections"][1:]
    data["sections"][0]["contours"] = {}
    data["sections"][0]["thickness"] = 0.15
    path = tmp_path / "s.jser"
    path.write_bytes(fast_dumps(data))
    series = _open(path)
    section = series.loadSection(0)
    section.thickness = 0.2
    section.save()
    assert series.saveToStore()
    data["sections"][0]["thickness"] = 0.25
    return path, series, fast_dumps(data)


def _thickness(path):
    series = _open(path, _Asked())
    try:
        return series.loadSection(0).thickness
    finally:
        series.close()


def test_close_preserves_both_versions(tmp_path, switch_on, store_mode):  # noqa: F811
    path, series, other = _saved(tmp_path)
    notices = _Asked()
    series.setNotifier(notices)
    before = path.stat()
    path.write_bytes(other)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert path.stat().st_size == before.st_size
    series.close()
    assert series.closed
    assert _thickness(path) == 0.25
    assert path.read_bytes() == other
    recovered, = tmp_path.glob("s recovered *.jser")
    assert _thickness(recovered) == 0.2
    assert str(recovered) in notices.told[0]


@pytest.mark.parametrize("save_as", [False, True])
def test_missing_original_does_not_block_close_or_save_as(
    tmp_path, switch_on, store_mode, save_as,  # noqa: F811
):
    path, series, _ = _saved(tmp_path)
    notices = _Asked()
    series.setNotifier(notices)
    renamed = path.rename(tmp_path / "renamed.jser")
    if save_as:
        new = tmp_path / "elsewhere.jser"
        series.saveAs(str(new))
    series.close()
    assert series.closed and not notices.told
    assert _thickness(renamed) == 0.15
    assert _thickness(path) == 0.2
    if save_as:
        assert _thickness(new) == 0.2


def test_a_file_recreated_during_close_survives(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    path.unlink()
    publish = store_recovery._publishNew

    def recreate(tmp, fp):
        if str(fp) == str(path):
            path.write_bytes(other)
        publish(tmp, fp)

    monkeypatch.setattr(store_recovery, "_publishNew", recreate)
    series.close()
    assert path.read_bytes() == other
    recovered, = tmp_path.glob("s recovered *.jser")
    assert _thickness(recovered) == 0.2


def test_direct_save_after_the_store_gives_up_its_claim(tmp_path, switch_on, store_mode):  # noqa: F811
    path, series, _ = _saved(tmp_path)
    notices = _Asked()
    series.setNotifier(notices)
    store_save.writeJser(series)
    store_save.dropClaim(store_save.heldStore(series).store)
    section = series.loadSection(0)
    section.thickness = 0.3
    section.save()
    series.saveJser()
    series.close()
    assert not notices.told
    assert _thickness(path) == 0.3


def test_a_change_between_replace_attempts_keeps_an_earlier_recovery_too(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    series.setNotifier(_Asked())
    earlier = tmp_path / "s recovered earlier.jser"
    earlier.write_bytes(b"earlier")
    monkeypatch.setattr(store_recovery, "_defaultOut", lambda *a: str(earlier))
    replace = os.replace

    def changed(src, dst):
        if str(dst) == str(path) and path.read_bytes() != other:
            path.write_bytes(other)
            raise PermissionError(errno.EACCES, "locked")
        return replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(os, "replace", changed)
        series.close()
    assert path.read_bytes() == other
    assert earlier.read_bytes() == b"earlier"
    assert _thickness(tmp_path / "s recovered earlier-1.jser") == 0.2
    assert not list(tmp_path.glob(".save-*.tmp"))


def test_failed_recovery_keeps_the_live_series_and_the_save(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    path.write_bytes(other)
    series.setNotifier(_Asked())

    def full(*args):
        raise OSError("full")

    with monkeypatch.context() as m:
        m.setattr(store_recovery, "keepConflict", full)
        with pytest.raises(OSError, match="full"):
            series.close()
    assert not series.closed and os.path.isdir(series.hidden_dir)
    assert store_save.ahead(series)
    assert path.read_bytes() == other
    series.close()
    recovered, = tmp_path.glob("s recovered *.jser")
    assert _thickness(recovered) == 0.2


@pytest.mark.parametrize("writer", ["export", "direct"])
def test_an_explicit_write_refuses_the_conflict_then_save_as_works(
    writer, tmp_path, switch_on, store_mode,  # noqa: F811
):
    path, series, other = _saved(tmp_path)
    path.write_bytes(other)
    series.setNotifier(_Asked())
    with pytest.raises(SeriesSaveError, match="Save As"):
        if writer == "export":
            store_save.writeJser(series)
        else:
            series.saveJser()
    assert path.read_bytes() == other and store_save.ahead(series)
    new = tmp_path / "local.jser"
    series.saveAs(str(new))
    series.close()
    assert _thickness(new) == 0.2
    assert _thickness(path) == 0.25


def test_unreadable_destination_stays_open_until_it_can_be_checked(
    tmp_path, switch_on, store_mode, monkeypatch,  # noqa: F811
):
    path, series, _ = _saved(tmp_path)
    before = path.read_bytes()
    series.setNotifier(_Asked())

    def unreadable(fp):
        raise store_open.StoreUnavailable("unreadable")

    with monkeypatch.context() as m:
        m.setattr(store_open, "jserDigest", unreadable)
        with pytest.raises(SeriesSaveError, match="unreadable"):
            series.close()
    assert path.read_bytes() == before
    assert not series.closed and store_save.ahead(series)
    series.close()
    assert _thickness(path) == 0.2


def test_own_export_and_a_touch_are_not_conflicts(tmp_path, switch_on, store_mode):  # noqa: F811
    path, series, _ = _saved(tmp_path)
    store_save.writeJser(series)
    assert not store_save.ahead(series)
    section = series.loadSection(0)
    section.thickness = 0.3
    section.save()
    assert series.saveToStore()
    before = path.stat()
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 10**9))
    series.close()
    assert _thickness(path) == 0.3
    assert list(tmp_path.glob("*.jser")) == [path]


@pytest.mark.gui
@pytest.mark.parametrize("answer", ["yes", "no", None])
def test_window_close_recovers_only_the_edits_requested(
    answer, kept, main_window_dialogs, store_mode, monkeypatch,  # noqa: F811
):
    from test_store_save_gui import _backups, _move_a_trace, _opened_as_today, _saved_in_the_store, _window

    window = _window(kept)
    backups = _backups(window)
    window.series.setNotifier(_Asked())
    snum, expected = _saved_in_the_store(window)
    if answer:
        main_window_dialogs.save_response = answer
        _, latest = _move_a_trace(window)
        if answer == "yes":
            expected = latest
    other = kept.read_bytes() + b" "
    kept.write_bytes(other)
    assert window.close()
    assert kept.read_bytes() == other
    assert backups == []
    recovered, = kept.parent.glob(f"{kept.stem} recovered *.jser")
    _opened_as_today(recovered, snum, expected, monkeypatch)
