"""``ObjGroupDict.getGroupDict`` keeps each group's sorted members between saves.

Sorting is most of the cost of writing a large group, and many edits write the
series file. The kept list may only be used while the group holds exactly the
same plain strings, however the group was changed.
"""

import builtins
import random

import pytest

import PyReconstruct.modules.datatypes.obj_group_dict as ogd
from PyReconstruct.modules.constants import fast_dumps, fast_loads
from PyReconstruct.modules.datatypes.obj_group_dict import ObjGroupDict


def _written(groups):
    """The bytes a save writes when every group is sorted afresh."""
    return fast_dumps({g: sorted(groups[g], key=str) for g in sorted(groups, key=str)})


@pytest.fixture
def sorts(monkeypatch):
    """Every collection of members the module sorts, as a set."""
    calls = []

    def counting(items, **kwargs):
        calls.append(set(items))
        return builtins.sorted(items, **kwargs)

    monkeypatch.setattr(ogd, "sorted", counting, raising=False)
    return calls


def _groups():
    return ObjGroupDict(None, "objects", {"dend": ["d03", "d01", "d02"], "ax": ["a2", "a1"]})


def test_an_unchanged_group_is_not_sorted_again(sorts):
    g = _groups()
    first = g.getGroupDict()
    sorts.clear()
    assert g.getGroupDict() == first
    assert {"d01", "d02", "d03"} not in sorts
    assert {"a1", "a2"} not in sorts


def test_only_the_changed_group_is_sorted_again(sorts):
    g = _groups()
    g.getGroupDict()
    sorts.clear()
    g.add("ax", "a0")
    assert g.getGroupDict() == {"ax": ["a0", "a1", "a2"], "dend": ["d01", "d02", "d03"]}
    assert {"a0", "a1", "a2"} in sorts
    assert {"d01", "d02", "d03"} not in sorts


def _add(g):
    g.groups["dend"].add("d00")


def _discard(g):
    g.groups["dend"].discard("d02")


def _swap_one(g):
    g.groups["dend"].remove("d02")
    g.groups["dend"].add("d99")


def _replace_set(g):
    g.groups["dend"] = {"d03", "d01", "x"}


def _empty(g):
    g.groups["dend"].clear()


def _drop_group(g):
    del g.groups["dend"]


def _trade_sets(g):
    g.groups["dend"], g.groups["ax"] = g.groups["ax"], g.groups["dend"]


@pytest.mark.parametrize(
    "change", [_add, _discard, _swap_one, _replace_set, _empty, _drop_group, _trade_sets]
)
def test_a_change_made_past_the_methods_is_written(change):
    g = _groups()
    g.getGroupDict()
    change(g)
    assert fast_dumps(g.getGroupDict()) == _written(g.groups)


def test_equal_members_that_are_written_differently_are_not_mixed_up():
    g = _groups()
    g.groups["dend"] = {1, "b"}
    assert fast_dumps(g.getGroupDict()) == b'{"ax":["a1","a2"],"dend":[1,"b"]}'
    g.groups["dend"] = {True, "b"}
    assert fast_dumps(g.getGroupDict()) == b'{"ax":["a1","a2"],"dend":[true,"b"]}'


def test_a_string_subclass_is_not_taken_for_the_plain_string():
    class Name(str):
        def __str__(self):
            return "zz"

    g = ObjGroupDict(None, "objects", {"dend": ["a", "m"]})
    assert g.getGroupDict() == {"dend": ["a", "m"]}
    # equal to the kept members, but it sorts by its own text
    g.groups["dend"] = {Name("a"), "m"}
    out = g.getGroupDict()["dend"]
    assert [type(o) for o in out] == [str, Name]


class _Unhashable(type):
    __hash__ = None


class _EqualToStr(type):
    def __eq__(cls, other):
        return other is str or cls is other

    def __hash__(cls):
        return hash(str)


@pytest.mark.parametrize("meta", [_Unhashable, _EqualToStr])
def test_a_string_class_is_told_from_str_by_identity(meta):
    class Name(str, metaclass=meta):
        def __str__(self):
            return "zz"

    g = ObjGroupDict(None, "objects", {"dend": ["a", "m"]})
    assert g.getGroupDict() == {"dend": ["a", "m"]}
    g.groups["dend"] = {Name("a"), "m"}
    assert fast_dumps(g.getGroupDict()) == _written(g.groups) == b'{"dend":["m","a"]}'


class _Scoped(str):
    """A script's own name, which can only be compared with its own kind."""

    scope = "objects"
    __hash__ = str.__hash__

    def __eq__(self, other):
        return self.scope == other.scope and str.__eq__(self, other)


@pytest.mark.parametrize(
    "first, then", [(_Scoped("dend"), "dend"), ("dend", _Scoped("dend"))], ids=["to_str", "from_str"]
)
def test_a_group_name_is_not_compared_with_the_one_it_replaced(first, then):
    g = ObjGroupDict(None, "objects", {first: ["a", "m"]})
    assert fast_dumps(g.getGroupDict()) == b'{"dend":["a","m"]}'
    g.removeGroup(first)
    for name in ("m", "b"):
        g.add(then, name)
    assert fast_dumps(g.getGroupDict()) == _written(g.groups) == b'{"dend":["b","m"]}'


def test_a_list_put_in_place_of_the_set_does_not_stay():
    g = _groups()
    g.groups["dend"] = ["d02", "d01", "d02"]
    assert g.getGroupDict()["dend"] == ["d01", "d02", "d02"]
    # as many members as the list had, and every one of the list's among them
    g.groups["dend"] = {"d01", "d02", "d03"}
    assert g.getGroupDict()["dend"] == ["d01", "d02", "d03"]


def test_changing_the_returned_lists_does_not_reach_the_next_save():
    g = _groups()
    for _ in range(2):  # the lists just sorted, then the ones used again
        d = g.getGroupDict()
        assert d == {"ax": ["a1", "a2"], "dend": ["d01", "d02", "d03"]}
        d["dend"].reverse()
    assert g.getGroupDict()["dend"] == ["d01", "d02", "d03"]


def test_a_removed_group_leaves_nothing_behind():
    g = _groups()
    g.getGroupDict()
    g.removeGroup("dend")
    g.getGroupDict()
    assert set(g._sorted) == {"ax"}


def test_random_changes_write_the_same_bytes_as_sorting_afresh():
    rng = random.Random(875)
    names = [f"d{i:02d}" for i in range(40)] + ["é", "\U0001f9e0", "", "D01"]
    groups = ["dend", "ax", "é", "g4"]
    g = ObjGroupDict(None, "objects")
    for _ in range(2000):
        group, name = rng.choice(groups), rng.choice(names)
        step = rng.randrange(8)
        if step < 4:
            g.add(group, name)
        elif step == 4:
            g.remove(group, name)
        elif step == 5:
            g.removeObject(name)
        elif step == 6 and rng.random() < 0.1:
            g.renameGroup(group, rng.choice(groups))
        elif step == 7 and rng.random() < 0.1:
            g = g.copy()
        assert fast_dumps(g.getGroupDict()) == _written(g.groups)


def test_a_saved_series_holds_its_groups_after_each_change(tmp_path):
    from test_jser_canonical_format import _open_fixture

    series = _open_fixture(tmp_path)

    def on_file():
        series.save()
        with open(series.filepath, "rb") as f:
            return fast_loads(f.read())["object_groups"]

    groups = series.object_groups
    groups.add("dend", "d02")
    groups.add("dend", "d01")
    assert on_file()["dend"] == ["d01", "d02"]
    assert on_file()["dend"] == ["d01", "d02"]
    groups.add("dend", "d00")
    assert on_file()["dend"] == ["d00", "d01", "d02"]
    groups.renameGroup("dend", "spine")
    after = on_file()
    assert "dend" not in after and after["spine"] == ["d00", "d01", "d02"]


def test_a_saved_series_holds_a_group_whose_name_was_a_scripts_own(tmp_path):
    from test_jser_canonical_format import _open_fixture

    series = _open_fixture(tmp_path)

    def on_file():
        series.save()
        with open(series.filepath, "rb") as f:
            return fast_loads(f.read())["object_groups"]["dend"]

    groups = series.object_groups
    name = _Scoped("dend")
    groups.add(name, "d01")
    assert on_file() == ["d01"]
    groups.removeGroup(name)
    groups.add("dend", "d02")
    assert on_file() == ["d02"]
