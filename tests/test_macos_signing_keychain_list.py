"""The macOS signing step keeps every keychain on the user's search list.

build-installers.yml's certificate import step puts a throwaway signing
keychain first on the user's keychain search list. On the self-hosted Mac that
list belongs to a real user, so each keychain already on it has to come back
as exactly one argument, whatever its path holds. These run the step's real
script with a stand-in `security` that records every call and prints a search
list in the format `security list-keychains` uses: one path a line, indented,
in double quotes. No keychain, certificate or download is touched.

The format is the one `security` prints for ordinary paths. How it prints a
path that holds a double quote is assumed: the path as is, between the quotes.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "build-installers.yml"
END = "--end-of-call--"

BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or BASH is None,
    reason="a bash step",
)

# The import step has no `shell:`, so GitHub runs it as `bash -e {0}` with the
# bash on the runner's PATH. The self-hosted Mac may find the system's Bash 3.2.
BASHES = [str(Path(BASH).resolve())] if BASH else []
if BASHES and Path("/bin/bash").exists() and str(Path("/bin/bash").resolve()) not in BASHES:
    BASHES.append("/bin/bash")


def _step(step_id=None, name=None):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["build"]["steps"]
    found = [s for s in steps if (step_id and s.get("id") == step_id) or (name and s.get("name") == name)]
    assert len(found) == 1, [s.get("name") for s in found]
    return found[0]


def _stand_ins(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tools = {
        # Every argument NUL-terminated, then an end marker, so a path with a
        # space or a quote is read back exactly as the step passed it.
        "security": (
            "#!/bin/sh\n"
            "printf '%s\\0' \"$@\" >> \"$STUB_CALLS\"\n"
            f"printf '%s\\0' '{END}' >> \"$STUB_CALLS\"\n"
            "case \"$*\" in\n"
            "  'list-keychains -d user')\n"
            "    [ -z \"$STUB_LIST_FAILS\" ] || { echo 'stub: cannot read the list' >&2; exit 1; }\n"
            "    cat \"$STUB_LIST\" ;;\n"
            "  'find-identity '*)\n"
            "    echo '  1) 0123456789ABCDEF0123456789ABCDEF01234567 \"Developer ID Application: Test (TEAM)\"' ;;\n"
            "esac\n"
        ),
        "openssl": "#!/bin/sh\necho not-a-real-password\n",
        "base64": "#!/bin/sh\ncat > /dev/null\necho not-a-real-certificate\n",
        "curl": "#!/bin/sh\nexit 0\n",
    }
    for name, text in tools.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    for name in ("cat", "awk", "rm"):
        tool = shutil.which(name, path="/usr/bin:/bin")
        assert tool, name
        (bin_dir / name).symlink_to(tool)
    return bin_dir


def _calls(tmp_path):
    path = tmp_path / "calls"
    if not path.exists():
        return []
    calls, call = [], []
    for arg in path.read_text().split("\0")[:-1]:
        if arg == END:
            calls.append(call)
            call = []
        else:
            call.append(arg)
    return calls


def _run(tmp_path, bash, script, listed=(), list_fails=False, secrets=True, flags=("-e",)):
    runner_temp = tmp_path / "runner temp"
    runner_temp.mkdir(exist_ok=True)
    (tmp_path / "list").write_text("".join(f'    "{p}"\n' for p in listed))
    env = dict(
        # Bash starts in tmp_path. Its full path can contain a colon, which
        # would split PATH and let the real signing tools run.
        PATH=_stand_ins(tmp_path).name,
        RUNNER_TEMP=str(runner_temp),
        GITHUB_OUTPUT=str(tmp_path / "output"),
        GITHUB_ENV=str(tmp_path / "env"),
        STUB_CALLS=str(tmp_path / "calls"),
        STUB_LIST=str(tmp_path / "list"),
        MACOS_CERT_P12="bm90LWEtY2VydGlmaWNhdGU=" if secrets else "",
        MACOS_CERT_PASSWORD="not-a-password" if secrets else "",
    )
    if list_fails:
        env["STUB_LIST_FAILS"] = "1"
    result = subprocess.run([bash, *flags, "-c", script], env=env, cwd=tmp_path,
                            capture_output=True, text=True)
    return result, _calls(tmp_path), str(runner_temp / "signing.keychain-db")


def _set_calls(calls):
    return [c for c in calls if c[:4] == ["list-keychains", "-d", "user", "-s"]]


@pytest.mark.parametrize("bash", BASHES)
def test_signing_tools_stay_local_even_with_a_colon_in_the_path(tmp_path, bash, monkeypatch):
    work = tmp_path / "with:colon"
    work.mkdir()
    # Ask Bash where it would look without running any of the tools.
    other = tmp_path / "unrelated"
    other.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    script = """
        for tool in security openssl base64 curl; do
            [[ $(command -v "$tool") -ef "bin/$tool" ]] || exit 1
        done
        ! command -v unrelated
    """
    result, _, _ = _run(work, bash, script)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("bash", BASHES)
def test_each_listed_keychain_comes_back_as_one_argument_in_order(tmp_path, bash):
    globbed = tmp_path / "glob"
    globbed.mkdir()
    for name in ("a.keychain-db", "b.keychain-db"):
        (globbed / name).write_text("")
    listed = [
        "/Users/test/Library/Keychains/login.keychain-db",
        "/Users/test/My Keychains/work  two spaces.keychain-db",
        '/Users/test/Library/Keychains/say "hi".keychain-db',
        f"{globbed}/*.keychain-db",
        " /Users/test/leading space.keychain-db",
        "/Users/test/back\\slash.keychain-db",
    ]
    result, calls, keychain = _run(tmp_path, bash, _step("macsign")["run"], listed)
    assert result.returncode == 0, result.stderr
    assert _set_calls(calls) == [["list-keychains", "-d", "user", "-s", keychain, *listed]]
    assert "sign=true" in (tmp_path / "output").read_text()


@pytest.mark.parametrize("bash", BASHES)
def test_a_signing_keychain_left_on_the_list_is_listed_once(tmp_path, bash):
    listed = [str(tmp_path / "runner temp" / "signing.keychain-db"), "/Users/test/Library/Keychains/login.keychain-db"]
    result, calls, keychain = _run(tmp_path, bash, _step("macsign")["run"], listed)
    assert result.returncode == 0, result.stderr
    assert _set_calls(calls) == [
        ["list-keychains", "-d", "user", "-s", keychain, "/Users/test/Library/Keychains/login.keychain-db"]
    ]


@pytest.mark.parametrize("bash", BASHES)
def test_an_empty_search_list_gets_only_the_signing_keychain(tmp_path, bash):
    result, calls, keychain = _run(tmp_path, bash, _step("macsign")["run"], [])
    assert result.returncode == 0, result.stderr
    assert _set_calls(calls) == [["list-keychains", "-d", "user", "-s", keychain]]


@pytest.mark.parametrize("bash", BASHES)
def test_a_search_list_that_cannot_be_read_stops_before_it_is_changed(tmp_path, bash):
    result, calls, _ = _run(tmp_path, bash, _step("macsign")["run"],
                            ["/Users/test/Library/Keychains/login.keychain-db"], list_fails=True)
    assert result.returncode != 0
    assert "could not read the keychain search list" in result.stdout
    assert _set_calls(calls) == []
    assert not (tmp_path / "runner temp" / "devid.p12").exists()
    assert not (tmp_path / "output").exists() or "sign=true" not in (tmp_path / "output").read_text()


@pytest.mark.parametrize("bash", BASHES)
def test_without_signing_secrets_no_keychain_is_touched(tmp_path, bash):
    result, calls, _ = _run(tmp_path, bash, _step("macsign")["run"], secrets=False)
    assert result.returncode == 0, result.stderr
    assert calls == []
    assert (tmp_path / "output").read_text() == "sign=false\n"


@pytest.mark.parametrize("bash", BASHES)
@pytest.mark.parametrize("left", [True, False])
def test_the_last_step_deletes_the_signing_keychain_only_when_it_exists(tmp_path, bash, left):
    step = _step(name="Remove the signing keychain (macOS)")
    assert step["if"] == "always() && runner.os == 'macOS'"
    assert step["shell"] == "bash"
    if left:
        (tmp_path / "runner temp").mkdir()
        (tmp_path / "runner temp" / "signing.keychain-db").write_text("")
    # `shell: bash` runs as `bash --noprofile --norc -eo pipefail {0}`.
    result, calls, path = _run(tmp_path, bash, step["run"],
                               flags=("--noprofile", "--norc", "-eo", "pipefail"))
    assert result.returncode == 0, result.stderr
    assert calls == ([["delete-keychain", path]] if left else [])
