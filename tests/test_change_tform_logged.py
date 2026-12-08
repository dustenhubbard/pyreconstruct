"""Transform changes log the current section without requiring a Qt widget."""

from types import SimpleNamespace

from PyReconstruct.modules.datatypes import Series, Transform
from PyReconstruct.modules.gui.main import field_widget_4_data as fw


def test_change_tform_is_logged():
    calls = []
    field = SimpleNamespace(
        section=SimpleNamespace(n=7, align_locked=False, tform=Transform.identity()),
        series=SimpleNamespace(
            alignment="default", addLog=lambda *args: calls.append(args)
        ),
        propagate_tform=False,
        tform_before_change=None,
        prepareProfileAdjustment=lambda kind: True,
        generateView=lambda: None,
        saveState=lambda: None,
    )

    field.series.logTransformChange = (
        lambda snum, alignment=None: Series.logTransformChange(field.series, snum, alignment)
    )

    fw.FieldWidgetData.changeTform(field, Transform([1, 0, 12, 0, 1, -8]))

    # the line names the alignment, so the history says which one moved
    assert calls == [(None, field.section.n, "Modify transform (alignment default)")]
