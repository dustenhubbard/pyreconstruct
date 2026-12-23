"""The JSON backend must be patched even when upgrading an old environment."""

import tomllib
from pathlib import Path

import meteorjson
from packaging.requirements import Requirement

from PyReconstruct.modules.constants import fast_json
from PyReconstruct.modules.datatypes import trace_id


ROOT = Path(__file__).resolve().parents[1]


def test_fast_paths_use_the_patched_backend():
    assert fast_json.orjson is meteorjson
    assert trace_id.orjson is meteorjson
    assert fast_json.have_orjson()


def test_no_orjson_in_the_dependency_graph():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p.get("version") for p in lock["package"]}
    # A direct replacement alone would leave cloud-files pulling in orjson.
    assert "orjson" not in packages
    for path in ("requirements.txt", "benchmarks/fork_requirements.txt"):
        lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
        deps = [Requirement(line) for line in lines if line and not line.startswith("#")]
        pins = {d.name.lower(): str(d.specifier) for d in deps}
        assert "orjson" not in pins
        assert "cloud-volume" not in pins
        assert pins["meteorjson"] == "==" + packages["meteorjson"]
