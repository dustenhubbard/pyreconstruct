import json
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

def snapshot(series):
    return {n: series.loadSection(n).src for n in sorted(series.sections)}

def test_reorder_validates_a_legacy_dangling_ztrace_before_renaming(
    series_jser
):
    doc = json.loads(series_jser.read_bytes())
    # Model a saved file from an older release that partially deleted a
    # section and left its z-trace points behind.
    doc["sections"][1] = None
    series_jser.write_text(json.dumps(doc), encoding="utf-8")
    series = reopen(series_jser)
    try:
        original = snapshot(series)
        try:
            series.reorderSections()
        except (KeyError, ValueError, OSError) as exc:
            observed = {
                int(path.suffix[1:]): json.loads(path.read_bytes())["src"]
                for path in Path(series.hidden_dir).glob("s.*")
                if path.suffix[1:].isdigit()
            }
            assert observed == original, f"{exc!r}; files changed after reorder raised"
        else:
            # A successful repair must preserve the section images in order.
            assert list(snapshot(series).values()) == list(original.values())
            # and no z-trace point is left on a section the series lacks
            on = {pt[2] for t in series.ztraces.values() for pt in t.points}
            assert on <= set(series.sections)
    finally:
        series.close()
