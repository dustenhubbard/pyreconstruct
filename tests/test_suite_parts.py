"""CI runs the suite in parts. Together they run every test once."""

import argparse
import re
from pathlib import Path

import pytest

from tests.suite_parts import part_of, suite_part

pytest_plugins = ["pytester"]

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "test.yml"

CONFTEST = """
from tests.conftest import pytest_addoption, pytest_collection_modifyitems  # noqa: F401
"""


def _job(name):
    text = WORKFLOW.read_text(encoding="utf-8")
    found = re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S)
    assert found, f"test.yml has no {name} job"
    return "\n".join(line for line in found.group(1).splitlines()
                     if not line.strip().startswith("#"))


def test_the_parts_together_are_every_collected_test_once(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile("""
        import pytest

        @pytest.mark.parametrize("n", range(10))
        def test_cases(n):
            pass
    """ + "".join(f"""
        def test_{n}():
            pass
    """ for n in range(20)))

    def ran(*args):
        reports = pytester.inline_run("-p", "no:cacheprovider", *args).getreports("pytest_runtest_logreport")
        return [r.nodeid for r in reports if r.when == "call"]

    everything = ran()
    first, second = ran("--part", "1/2"), ran("--part", "2/2")
    assert len(everything) == 30
    assert first and second
    assert sorted(first + second) == sorted(everything)


def test_a_case_labeled_differently_on_each_machine_still_runs(pytester, monkeypatch):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile("""
        import os
        import pytest

        @pytest.mark.parametrize("n", [1], ids=[os.environ["MACHINE"]])
        def test_one(n):
            pass
    """)
    # sixteen pairs of machines: with the label counted, some pair misses it
    for pair in range(16):
        ran = 0
        for part in (1, 2):
            monkeypatch.setenv("MACHINE", f"machine{pair}-{part}")
            result = pytester.inline_run("-p", "no:cacheprovider", "--part", f"{part}/2")
            ran += len(result.listoutcomes()[0])
        assert ran == 1


def test_a_test_keeps_its_part():
    # the machines agree without talking to each other
    assert [part_of(f"tests/test_a.py::test_{name}", 3) for name in "abcdefgh"] == [2, 2, 3, 2, 3, 1, 2, 3]


@pytest.mark.parametrize("text", ["0/2", "3/2", "1", "1/0", "a/b", "", "1/2/3", "-1/2"])
def test_a_part_that_does_not_exist_is_refused(text):
    with pytest.raises(argparse.ArgumentTypeError):
        suite_part(text)


@pytest.mark.parametrize("job", ["suite", "test-python"])
def test_ci_runs_every_part(job):
    body = _job(job)
    (parts,) = set(re.findall(r"--part \$\{\{ matrix\.part \}\}/(\d+)", body))
    wanted = [str(n) for n in range(1, int(parts) + 1)]
    (listed,) = re.findall(r"^\s+part: \[([^\]]*)\]", body, re.M)
    assert [p.strip() for p in listed.split(",")] == wanted
    # an extra leg listed under `include` names its own part
    extra = re.findall(r"- python: \S+\n\s+fonts: \S+\n\s+part: (\d+)", body)
    assert body.count("- python:") == len(extra)
    assert extra == (wanted if job == "test-python" else [])


def test_the_required_check_fails_unless_every_part_passed():
    body = _job("test")
    assert re.search(r"^    needs: suite$", body, re.M)
    # without always(), a failed part would skip this job, and a skipped
    # required check counts as passed
    assert re.search(r"^    if: always\(\)$", body, re.M)
    assert "RESULT: ${{ needs.suite.result }}" in body
    assert 'test "$RESULT" = success' in body
