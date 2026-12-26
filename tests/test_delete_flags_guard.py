"""Regression test for deleteFlags with no selection.

deleteFlags lacked the empty-selection guard its siblings markResolved and
deleteFlagName both have. With nothing selected, getSelected() returns [], so
no flag is removed -- yet the method still enumerated every section (a progress
dialog over the whole series) and unconditionally called field.reload() and
seriesModified(True), falsely marking the series as having unsaved changes.
Exercised against a duck-typed stub.
"""
import types
from unittest import mock

from PyReconstruct.modules.gui.table import flag as flagmod


def _stub(selected):
    rec = {"enum": 0, "reload": 0, "modified": [], "saved": []}

    # the section holds the flags selected
    section = types.SimpleNamespace(
        n=0, flags=list(selected), save=lambda: rec["saved"].append(list(section.flags))
    )
    section.removeFlag = section.flags.remove

    def one_section():
        yield 0, section

    def enumerate_sections(*a, **k):
        rec["enum"] += 1
        return one_section()

    series = types.SimpleNamespace(
        user="u", closed=False, enumerateSections=enumerate_sections
    )
    mainwindow = types.SimpleNamespace(
        series=series,
        saveAllData=lambda: None,
        field=types.SimpleNamespace(
            reload=lambda: rec.__setitem__("reload", rec["reload"] + 1)
        ),
        seriesModified=lambda m=True: rec["modified"].append(m),
    )
    stub = flagmod.FlagTableWidget.__new__(flagmod.FlagTableWidget)
    stub.getSelected = lambda: list(selected)
    stub.series = series
    stub.mainwindow = mainwindow
    stub.manager = types.SimpleNamespace(
        updateFlags=lambda s: None, series_states=mock.Mock(undos=[])
    )
    return stub, rec


def test_delete_flags_no_selection_is_noop():
    stub, rec = _stub([])

    flagmod.FlagTableWidget.deleteFlags(stub)

    assert rec["enum"] == 0, "must not walk sections when nothing is selected"
    assert rec["reload"] == 0, "must not reload the field"
    assert rec["modified"] == [], "must not mark the series modified"


def test_delete_flags_with_selection_proceeds():
    # a non-empty selection still runs the delete path (behavior preserved)
    flag = types.SimpleNamespace(snum=0)
    flag.equals = lambda other: other is flag
    stub, rec = _stub([flag])

    flagmod.FlagTableWidget.deleteFlags(stub)

    assert rec["enum"] == 1
    assert rec["saved"] == [[]], "the flag must be gone from the section saved"
    assert rec["reload"] == 1
    assert set(rec["modified"]) == {True}
