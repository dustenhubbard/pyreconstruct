"""How many codesign processes sign_app.sh runs at once.

The nested Mach-O files are signed in parallel. PYRECON_SIGN_JOBS sets how many
at once (default 8); the self-hosted Mac's build leg sets 4, so the Mac keeps
room for its user. These run the real script with a stand-in `codesign` and an
`xargs` that records its arguments before it runs the real one.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "packaging" / "macos" / "sign_app.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "build-installers.yml"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="a bash script",
)


def _run(tmp_path, jobs=None):
    app = tmp_path / "Test.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    (app / "Contents" / "Resources" / "data.txt").write_text("not code\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    codesign = bin_dir / "codesign"
    codesign.write_text("#!/bin/sh\nexit 0\n")
    calls = tmp_path / "xargs-calls.txt"
    xargs = bin_dir / "xargs"
    xargs.write_text(
        "#!/bin/sh\n"
        f"echo \"$*\" >> '{calls}'\n"
        f"exec '{shutil.which('xargs')}' \"$@\"\n"
    )
    for tool in (codesign, xargs):
        tool.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               IDENTITY="Test", TIMESTAMP="--timestamp=none", TMPDIR=str(tmp_path))
    env.pop("PYRECON_SIGN_JOBS", None)
    if jobs is not None:
        env["PYRECON_SIGN_JOBS"] = jobs
    result = subprocess.run(["bash", str(SCRIPT), str(app)], env=env,
                            capture_output=True, text=True)
    signing = [c for c in calls.read_text().splitlines() if "codesign" in c] if calls.exists() else []
    return result, signing


@pytest.mark.parametrize("jobs, expected", [(None, "8"), ("4", "4"), ("1", "1")])
def test_the_nested_files_are_signed_that_many_at_once(tmp_path, jobs, expected):
    result, signing = _run(tmp_path, jobs)
    assert result.returncode == 0, result.stderr
    assert len(signing) == 1
    assert signing[0].startswith(f"-0 -P {expected} -n 16 codesign ")
    assert f"signing nested Mach-O files {expected} at a time" in result.stdout


@pytest.mark.parametrize("jobs", ["0", "04", "x", "-2", "4 "])
def test_a_count_that_is_not_a_whole_number_above_0_stops_before_signing(tmp_path, jobs):
    result, signing = _run(tmp_path, jobs)
    assert result.returncode == 2
    assert "PYRECON_SIGN_JOBS must be a whole number above 0" in result.stderr
    assert signing == []


def test_only_the_self_hosted_leg_signs_4_at_a_time():
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["build"]["steps"]
    setting = [s for s in steps if "PYRECON_SIGN_JOBS" in s.get("run", "")]
    assert len(setting) == 1
    assert setting[0]["if"] == "matrix.runner"
    assert 'echo "PYRECON_SIGN_JOBS=4" >> "$GITHUB_ENV"' in setting[0]["run"]
