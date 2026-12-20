"""Each test keeps its local stores in its own folder in pytest's temp folder,
never in the per-user one, and starts with none (tests/conftest.py,
_local_store_folder). Without that, the store-on runs filled the per-user
folder and every run took longer than the last."""

import pytest
from conftest import STORE_DIR_VARIABLE

from PyReconstruct.modules.datatypes import hybrid_store


def test_the_suite_names_the_variable_the_store_reads():
    assert STORE_DIR_VARIABLE == hybrid_store.ENV_DIR


def test_the_store_folder_is_in_the_run_s_temp_folder(tmp_path_factory):
    root = hybrid_store.storeRoot()
    assert root.is_relative_to(tmp_path_factory.getbasetemp())


# the store folders of the earlier turns in this process
_earlier = []


@pytest.mark.parametrize("turn", [1, 2, 3])
def test_each_test_starts_with_no_stores_and_leaves_none(turn, tmp_path_factory):
    root = hybrid_store.storeRoot()
    # checked before anything is written, so a run without the fixture fails
    # here rather than writing into the per-user folder
    assert root.is_relative_to(tmp_path_factory.getbasetemp())
    assert not root.exists()
    assert not any(folder.exists() for folder in _earlier)
    root.mkdir(parents=True)
    (root / "0123456789abcdef.v1.pyrstore").write_bytes(b"")
    _earlier.append(root)
