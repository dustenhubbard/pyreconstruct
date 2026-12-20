"""Each test keeps its local stores in its own folder in pytest's temp folder,
never in the per-user one, and starts with none (tests/conftest.py,
_local_store_folder). Stores left in the per-user folder would build up there
from run to run."""

import pytest
from conftest import STORE_DIR_VARIABLE

from PyReconstruct.modules.datatypes import hybrid_store


def test_the_suite_names_the_variable_the_store_reads():
    assert STORE_DIR_VARIABLE == hybrid_store.ENV_DIR


def test_the_store_folder_is_in_the_run_s_temp_folder(tmp_path_factory):
    root = hybrid_store.storeRoot()
    assert root.is_relative_to(tmp_path_factory.getbasetemp())


@pytest.fixture(scope="module")
def _turn_folders():
    """The store folders of the turns this process ran, checked once the last
    of them has torn down. Under xdist a process may get a single turn, so
    the check cannot wait for a later turn."""
    folders = []
    yield folders
    left = [folder for folder in folders if folder.exists()]
    assert not left, f"store folders left after their tests: {left}"


@pytest.mark.parametrize("turn", [1, 2, 3])
def test_each_test_starts_with_no_stores_and_leaves_none(
    turn, tmp_path_factory, _turn_folders
):
    root = hybrid_store.storeRoot()
    # checked before anything is written, so a run without the fixture fails
    # here rather than writing into the per-user folder
    assert root.is_relative_to(tmp_path_factory.getbasetemp())
    assert not root.exists()
    assert not any(folder.exists() for folder in _turn_folders)
    root.mkdir(parents=True)
    (root / "0123456789abcdef.v1.pyrstore").write_bytes(b"")
    _turn_folders.append(root)
