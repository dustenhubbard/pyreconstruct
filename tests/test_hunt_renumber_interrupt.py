import inspect
from pathlib import Path
import shutil
import pytest

from PyReconstruct.modules.backend.progress import NullProgressReporter
from PyReconstruct.modules.datatypes import Series


FIXTURE = Path(__file__).resolve().parents[1] / "dev/assets/checker/files/shapes1.jser"


@pytest.fixture
def series_jser(tmp_path):
    path = tmp_path / "s.jser"
    shutil.copyfile(FIXTURE, path)
    return path

def reopen(path):
    series = Series.openJser(str(path), progress=NullProgressReporter)
    series.setProgressReporter(NullProgressReporter)
    return series


@pytest.mark.gui
@pytest.mark.parametrize("operation", ["insert", "reorder", "delete"])
def test_interrupt_while_saving_after_the_section_list_renumbers_keeps_every_section(
    main_window, gui_dialogs, series_jser, monkeypatch, operation
):
    """The Section list saves the series file only after its field has the new
    section numbers, so an interrupt while saving cannot leave the field
    writing its sections over the ones that now have their numbers."""
    from PyReconstruct.modules.datatypes import series as series_module
    from test_object_ids_field import _unlock_sections
    from test_section_renumber_unsaved import open_section_table, select_section

    window = main_window
    _unlock_sections(window)
    series = window.series
    if operation == "reorder":
        series.deleteSections([1])
        series.data.refresh()
    # a current section and a flickered one that both get new numbers
    window.changeSection(3)
    window.changeSection(2)
    by_number = {n: series.loadSection(n).src for n in series.sections}
    if operation == "insert":
        expected = {n + (n >= 2): src for n, src in by_number.items()}
        expected[2] = "no-image"
    elif operation == "reorder":
        expected = {i: by_number[n] for i, n in enumerate(sorted(series.sections))}
    else:
        expected = {n: src for n, src in by_number.items() if n != 2}
    window.seriesModified(True)
    widget = open_section_table(window)
    original_write = series_module._atomicWrite
    interrupted = []

    def interrupted_write(path, data):
        saving_after = any(
            frame.function == "saveAfterRenumbering" for frame in inspect.stack()
        )
        if Path(path) == Path(series.filepath) and saving_after and not interrupted:
            interrupted.append(path)
            raise KeyboardInterrupt
        return original_write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(series_module, "_atomicWrite", interrupted_write)
        with pytest.raises(KeyboardInterrupt):
            if operation == "insert":
                select_section(widget, 2)
                gui_dialogs.responses.append((["", 2, 0.00254, 0.05], True))
                widget.insertSection(before=True)
            elif operation == "reorder":
                widget.reorderSections()
            else:
                select_section(widget, 2)  # the current section
                widget.deleteSections()
    assert interrupted
    window.saveToJser()
    series.close()
    reopened = reopen(series_jser)
    try:
        assert {n: reopened.loadSection(n).src for n in reopened.sections} == expected
    finally:
        reopened.close()
