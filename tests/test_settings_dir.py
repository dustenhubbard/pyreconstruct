"""PYRECON_SETTINGS_DIR keeps a process's settings out of the user's own.

The suite's redirect (`qsettings_isolation.py`) works by replacing the
`QSettings` class in this process. A process that loads no `conftest.py` (a
subprocess of a test, a script, a scripted launch of PyReconstruct) never gets
it, and on macOS `HOME=` does not scope the native store either, so such a
process read and wrote the user's real preferences, the stored username
included.

`constants/settings_domain.py` builds every settings handle, so it honors one
variable: set, each store is an INI file under that directory; unset, the
stores are the native ones, as always. The suite exports its isolation root in
it, so its subprocesses inherit the redirect.

No test here reads or writes a real store. A child process with the variable
unset records the arguments of the first construction and stops before Qt is
called. A child of the suite opens its first handle inside the isolation root
and stops. The writing child refuses any construction, write or sync outside
its own directory.
"""
import os
import shutil
import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest

import qsettings_isolation as qi
from PyReconstruct.modules.backend.settings_store import QSettingsStore
from PyReconstruct.modules.constants import settings_domain as SD

pytestmark = pytest.mark.skipif(
    not qi.installed, reason="PySide6 is not installed, so there is no store"
)

#: The variable's name is the interface probes and launchers use, so it is
#: spelled out here rather than imported.
ENV = "PYRECON_SETTINGS_DIR"
REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "parity_series.jser"


def _inside(path, root):
    path = os.path.realpath(path)
    return path.startswith(os.path.realpath(root) + os.sep)


@pytest.fixture
def store_dir(qapp, tmp_path, monkeypatch):
    """A settings directory of this test's own."""
    root = tmp_path / "settings"
    monkeypatch.setenv(ENV, str(root))
    monkeypatch.delenv("PYRECON_APP_NAME", raising=False)
    yield root
    # The INI path is process-wide. Give the suite's redirect its root back
    # before another test builds a handle.
    real = qi._real_qsettings
    for scope in (real.Scope.UserScope, real.Scope.SystemScope):
        real.setPath(real.Format.IniFormat, scope, qi.isolation_root)


@pytest.fixture
def built(store_dir, monkeypatch):
    """Every settings construction the code under test makes.

    In this process a raw two-argument construction is the suite's own INI
    class, which follows the same process-wide path into ``store_dir``, so the
    file alone cannot tell a route that skipped the variable. The arguments can:
    each route has to ask for the INI format itself.
    """
    import PySide6.QtCore as qtcore

    calls = []

    class Recording(qtcore.QSettings):
        def __init__(self, *args):
            calls.append(args)
            super().__init__(*args)

    monkeypatch.setattr(qtcore, "QSettings", Recording)
    return calls


def _all_ini(calls):
    from PySide6.QtCore import QSettings

    ini = QSettings.Format.IniFormat
    return bool(calls) and all(len(args) == 4 and args[0] == ini for args in calls)


def _child(script, env, timeout=120):
    path = os.pathsep.join(filter(None, [str(REPO_ROOT), env.get("PYTHONPATH")]))
    env = {**env, "PYTHONPATH": path, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=timeout,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # progress output has no newline, so each answer starts its own line with "@"
    return dict(
        line[1:].split(" ", 1) for line in result.stdout.splitlines()
        if line.startswith("@")
    )


def _flushed(root, org, app):
    """The text of ``<root>/<org>/<app>.ini`` once Qt has written what this
    process holds for the store, or "" when there is no such file."""
    from PySide6.QtCore import QSettings

    QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, org, app).sync()
    path = Path(root) / org / f"{app}.ini"
    return path.read_text() if path.is_file() else ""


# A child of the suite that builds the first handle PyReconstruct asks for,
# prints where it points, and exits. Qt reads that store while it builds it, so
# the child stops before Qt is called unless it inherited the isolation root and
# the construction is the INI form that root's path applies to.
FIRST_HANDLE = r"""
    import os
    import PySide6.QtCore as qtcore

    real = qtcore.QSettings
    inherited = os.environ.get("PYRECON_SETTINGS_DIR")
    print("\n@INHERITED", inherited, flush=True)
    if inherited != {root!r}:
        raise SystemExit(f"inherited {{inherited!r}}, not the isolation root")

    class FirstHandle(real):
        def __init__(self, *args):
            if len(args) != 4 or args[0] != real.Format.IniFormat:
                raise SystemExit(f"refused a construction {{args!r}}")
            super().__init__(*args)
            print("\n@FORMAT", self.format().name)
            print("@PATH", self.fileName(), flush=True)
            raise SystemExit(0)

    qtcore.QSettings = FirstHandle
    from PyReconstruct.modules.backend.settings_store import QSettingsStore
    QSettingsStore().value({code!r}, "username", str)
    raise SystemExit("no settings handle was built")
"""


# A child with the variable unset: it prints the arguments of the first
# construction PyReconstruct asks for, or of a setPath call, and exits before
# Qt is called. Nothing in it opens a store, so it reads no one's preferences.
FIRST_CALL = r"""
    import PySide6.QtCore as qtcore

    class FirstCall(qtcore.QSettings):
        def __init__(self, *args):
            print("\n@BUILT", repr(args), flush=True)
            raise SystemExit(0)

        @staticmethod
        def setPath(*args):
            print("\n@SETPATH", repr(args), flush=True)
            raise SystemExit(0)

    qtcore.QSettings = FirstCall
    from PyReconstruct.modules.backend.settings_store import QSettingsStore
    QSettingsStore().value(None, "username", str)
    raise SystemExit("no settings handle was built")
"""


# --- the suite and its subprocesses ---------------------------------------------


def test_the_suite_exports_its_isolation_root():
    assert os.environ[ENV] == qi.isolation_root
    assert SD.SETTINGS_DIR_ENV == qi.SETTINGS_DIR_ENV == ENV
    # resolved, as PyReconstruct resolves it, so the suite's prefix checks and
    # the files PyReconstruct opens agree (on macOS /var links to /private/var)
    assert os.path.realpath(qi.isolation_root) == qi.isolation_root


@pytest.mark.parametrize("code", [None, "CHILDPROBE"])
def test_a_child_process_of_the_suite_opens_settings_inside_the_isolation_root(code):
    script = FIRST_HANDLE.format(code=code, root=qi.isolation_root)
    out = _child(script, dict(os.environ))
    assert out["INHERITED"] == qi.isolation_root
    assert out["FORMAT"] == "IniFormat"
    assert _inside(out["PATH"], qi.isolation_root), (
        f"a subprocess of the suite opens {out['PATH']}, outside the isolation "
        f"root {qi.isolation_root}"
    )


def test_unset_a_child_process_asks_for_the_native_store():
    """Ordinary launches are unchanged: no variable, the two-argument
    construction of the platform's store, and no INI path is set. The child
    stops before Qt builds anything."""
    env = {k: v for k, v in os.environ.items() if k != ENV}
    out = _child(FIRST_CALL, env)
    assert "SETPATH" not in out, out
    assert out["BUILT"] == repr((SD.SETTINGS_ORG, SD.SHARED_APP))


def test_a_child_process_reads_writes_and_reopens_its_own_directory(tmp_path):
    """The username route end to end, in a process with no conftest: a read of
    an empty store saves the login name, a write replaces it, and both are in
    the directory's INI file after a reload of the settings module."""
    root = tmp_path / "child-settings"
    jser = tmp_path / "s.jser"
    shutil.copy(FIXTURE, jser)
    script = rf"""
        import importlib, os
        import PySide6.QtCore as qtcore

        # Before anything else: a write, or a sync, on a store outside the
        # directory ends the run instead, so a tree where some route skips
        # the variable fails here without touching that store.
        root = os.path.realpath(os.environ["PYRECON_SETTINGS_DIR"]) + os.sep
        real = qtcore.QSettings

        def refuse_outside(name):
            original = getattr(real, name)

            def guarded(self, *args, **kwargs):
                path = os.path.realpath(self.fileName())
                if not path.startswith(root):
                    raise SystemExit(f"refused {{name}} on {{path}}")
                return original(self, *args, **kwargs)

            setattr(real, name, guarded)

        for name in ("setValue", "remove", "clear", "sync"):
            refuse_outside(name)

        # Qt reads a store while it builds it, so a construction that is not
        # the directory's INI form ends the run before Qt is called.
        class OnlyIni(real):
            def __init__(self, *args):
                if len(args) != 4 or args[0] != real.Format.IniFormat:
                    raise SystemExit(f"refused a construction {{args!r}}")
                super().__init__(*args)

        qtcore.QSettings = OnlyIni

        from PyReconstruct.modules.constants import settings_domain as SD

        from PyReconstruct.modules.datatypes.series import Series
        series = Series.openJser({str(jser)!r})
        print("\n@READ", series.user)
        series.user = "sentinel-written"
        print("\n@AFTER", series.user)
        series.close()

        importlib.reload(SD)
        from PyReconstruct.modules.backend.settings_store import QSettingsStore
        print("\n@RELOADED", QSettingsStore().value(None, "username", str))
        settings = SD._qsettings(SD.SETTINGS_ORG, SD.SHARED_APP)
        settings.sync()
        print("@FILE", settings.fileName())
    """
    env = {
        **os.environ, ENV: str(root),
        "LOGNAME": "sentinel-login", "USER": "sentinel-login",
    }
    env.pop("PYRECON_APP_NAME", None)
    out = _child(script, env)

    assert out["READ"] == "sentinel-login"
    assert out["AFTER"] == "sentinel-written"
    assert out["RELOADED"] == "sentinel-written"
    shared = root / "PyReconstruct" / "PyReconstruct.ini"
    assert os.path.realpath(out["FILE"]) == os.path.realpath(shared)
    assert "username=sentinel-written" in shared.read_text()


# --- unset: unchanged -------------------------------------------------------------


def test_unset_every_handle_is_the_two_argument_native_construction(qapp, monkeypatch):
    import PySide6.QtCore as qtcore

    monkeypatch.delenv(ENV)
    calls, paths = [], []

    class Recording(qtcore.QSettings):
        def __init__(self, *args):
            calls.append(args)
            super().__init__(*args)

        @staticmethod
        def setPath(*args):
            paths.append(args)

    monkeypatch.setattr(qtcore, "QSettings", Recording)
    QSettingsStore().contains(None, "username")
    QSettingsStore().contains("SER1", "backup_dir")
    assert calls and all(len(args) == 2 for args in calls), calls
    assert ("PyReconstruct", "PyReconstruct") in calls
    assert paths == []


# --- set: every store under the directory ------------------------------------------


DOMAINS = [
    (SD.SETTINGS_ORG, SD.SHARED_APP),
    (SD.SETTINGS_ORG, "PyReconstruct Dev"),
    (SD.LEGACY_SETTINGS_ORG, SD.SHARED_APP),
    (SD.LEGACY_SETTINGS_ORG, "PyReconstruct Dev"),
    (SD.SETTINGS_ORG, SD.series_app(SD.SHARED_APP, "SER1")),
    (SD.SETTINGS_ORG, SD.series_app(SD.SHARED_APP, "a/b")),
    (SD.SETTINGS_ORG, SD.series_app(SD.SHARED_APP, "a\0b")),
    (SD.SETTINGS_ORG, SD.series_app(SD.SHARED_APP, "/../PyReconstruct-x")),
    (SD.LEGACY_SETTINGS_ORG, SD.series_app("PyReconstruct Dev", "SER1")),
]


@pytest.mark.parametrize("org, app", DOMAINS)
def test_every_domain_is_an_ini_file_under_the_directory(store_dir, org, app):
    from PySide6.QtCore import QSettings

    settings = SD._qsettings(org, app)
    assert settings.format() == QSettings.Format.IniFormat
    assert os.path.realpath(settings.fileName()) == os.path.realpath(
        store_dir / org / f"{app}.ini"
    )


def test_the_fallback_stores_are_under_the_directory_too(store_dir):
    """Qt also reads an organization-wide file and the system-wide files.
    Those must not be the platform's own either. Asked of the real class,
    because the suite's substitute always builds the user scope; only the
    file name is read."""
    real = qi._real_qsettings

    SD._qsettings(SD.SETTINGS_ORG, SD.SHARED_APP)
    ini = real.Format.IniFormat
    for scope in (real.Scope.UserScope, real.Scope.SystemScope):
        for app in (SD.SHARED_APP, ""):
            path = real(ini, scope, SD.SETTINGS_ORG, app).fileName()
            assert _inside(path, store_dir), (scope, app, path)


def test_distinct_series_codes_keep_distinct_files(store_dir):
    codes = ["SER1", "SER2", "a/b", "a\0b", "a//b", "x/./b", "/../PyReconstruct-SER1"]
    files = {SD._qsettings(SD.SETTINGS_ORG, SD.series_app(SD.SHARED_APP, code)).fileName()
             for code in codes}
    shared = SD._qsettings(SD.SETTINGS_ORG, SD.SHARED_APP).fileName()
    assert len(files) == len(codes) and shared not in files


def test_a_write_lands_in_the_directory_and_not_in_the_suite_root(store_dir, built):
    token = uuid.uuid4().hex
    store = QSettingsStore()
    store.set_value(None, "username", f"user-{token}")
    store.set_value("SER1", "backup_dir", f"/one-{token}")
    store.set_value("SER2", "backup_dir", f"/two-{token}")

    reopened = QSettingsStore()
    assert reopened.value(None, "username", str) == f"user-{token}"
    assert reopened.value("SER1", "backup_dir", str) == f"/one-{token}"
    assert reopened.value("SER2", "backup_dir", str) == f"/two-{token}"
    org = SD.SETTINGS_ORG
    assert f"username=user-{token}" in _flushed(store_dir, org, "PyReconstruct")
    assert f"/one-{token}" in _flushed(store_dir, org, "PyReconstruct-SER1")
    assert f"/two-{token}" in _flushed(store_dir, org, "PyReconstruct-SER2")
    for path in Path(qi.isolation_root).rglob("*"):
        if path.is_file():
            assert token not in path.read_text(errors="replace"), path
    assert _all_ini(built), built


def test_the_series_username_reads_and_writes_the_directory(store_dir, built, tmp_path):
    from PyReconstruct.modules.datatypes.series import Series

    copy = tmp_path / "s.jser"
    shutil.copy(FIXTURE, copy)
    series = Series.openJser(str(copy))
    try:
        read = series.user
        assert f"username={read}" in _flushed(store_dir, SD.SETTINGS_ORG, SD.SHARED_APP)
        series.user = "sentinel-user"
    finally:
        series.close()
    reopened = Series.openJser(str(copy))
    try:
        assert reopened.user == "sentinel-user"
    finally:
        reopened.close()
    assert "username=sentinel-user" in _flushed(store_dir, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert _all_ini(built), built


def _write_ini(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip())
    return path.read_bytes()


def test_migration_copies_from_the_legacy_store_in_the_directory(store_dir, built):
    legacy = store_dir / "KHLab" / "PyReconstruct.ini"
    before = _write_ini(legacy, """
        [General]
        username=sentinel-legacy
    """)
    assert QSettingsStore().value(None, "username", str) == "sentinel-legacy"
    text = _flushed(store_dir, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert "username=sentinel-legacy" in text and "migrated_from_khlab=true" in text
    assert legacy.read_bytes() == before
    assert _all_ini(built), built


def test_the_dev_folds_read_and_mark_the_directory(store_dir, built, monkeypatch):
    monkeypatch.setenv("PYRECON_APP_NAME", "PyReconstruct Dev")
    pyr = store_dir / "PyReconstruct"
    _write_ini(pyr / "PyReconstruct Dev.ini", """
        [General]
        fold_sentinel=from-dev
    """)
    _write_ini(pyr / "PyReconstruct Dev-SER1.ini", """
        [General]
        backup_dir=/sentinel/dev
    """)
    store = QSettingsStore()
    assert store.value(None, "fold_sentinel", str) == "from-dev"
    assert store.value("SER1", "backup_dir", str) == "/sentinel/dev"
    for app in ("PyReconstruct Dev", "PyReconstruct Dev-SER1"):
        assert "folded_into_shared=true" in _flushed(store_dir, SD.SETTINGS_ORG, app), app
    assert "fold_sentinel=from-dev" in _flushed(store_dir, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert _all_ini(built), built


def test_a_removal_during_migration_is_remembered_in_the_directory(store_dir, built, monkeypatch):
    # hold the copy open, as a store that cannot be read yet does
    monkeypatch.setattr(SD, "_copy_pending", lambda app: True)
    with SD.user_action():
        QSettingsStore().remove(None, "removed_sentinel")
    text = _flushed(store_dir, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert "removed_during_migration" in text and "removed_sentinel" in text
    assert _all_ini(built), built


# --- set but unusable: refuse, never the native store -------------------------------


@pytest.mark.parametrize("value", ["", "relative/settings", "~/settings"])
def test_an_unusable_directory_raises_before_any_store_opens(qapp, monkeypatch, value):
    import PySide6.QtCore as qtcore

    monkeypatch.setenv(ENV, value)
    built = []

    class Recording(qtcore.QSettings):
        def __init__(self, *args):
            built.append(args)
            super().__init__(*args)

    monkeypatch.setattr(qtcore, "QSettings", Recording)
    # matched by message, so a tree without the check fails here, not on a name
    with pytest.raises(RuntimeError, match=f"{ENV} must be an absolute directory"):
        QSettingsStore().value(None, "username", str)
    with pytest.raises(RuntimeError, match=f"{ENV} must be an absolute directory"):
        SD.settings_for("window/geometry")
    assert built == []


def test_an_app_name_that_leaves_the_directory_raises(store_dir, built, monkeypatch):
    monkeypatch.setenv("PYRECON_APP_NAME", "../../escaped")
    with pytest.raises(RuntimeError, match=f"outside {ENV}="):
        SD.settings_for("window/geometry")
    assert built == []
    with pytest.raises(RuntimeError, match=f"outside {ENV}="):
        QSettingsStore().value(None, "username", str)
    # the shared store opened; the escaping one was never built
    assert built and not [args for args in built if "escaped" in repr(args)], built
    assert not list(store_dir.parent.rglob("escaped*"))


@pytest.mark.parametrize("kind", ["file", "under a file", "broken link"])
def test_a_directory_that_is_not_one_raises_before_any_store_opens(
        qapp, tmp_path, monkeypatch, kind):
    """A regular file passed the absolute check once, and Qt then lost every
    write to it. Refused like the other unusable values."""
    import PySide6.QtCore as qtcore

    blocker = tmp_path / "blocker"
    if kind == "broken link":
        blocker.symlink_to(tmp_path / "missing")
        root = blocker
    else:
        blocker.write_text("sentinel-file")
        root = blocker if kind == "file" else blocker / "settings"
    monkeypatch.setenv(ENV, str(root))
    built = []

    class Recording(qtcore.QSettings):
        def __init__(self, *args):
            built.append(args)
            super().__init__(*args)

    monkeypatch.setattr(qtcore, "QSettings", Recording)
    with pytest.raises(RuntimeError, match=f"{ENV} must be a directory"):
        QSettingsStore().value(None, "username", str)
    with pytest.raises(RuntimeError, match=f"{ENV} must be a directory"):
        QSettingsStore().set_value(None, "username", "sentinel-lost")
    assert built == []
    if kind != "broken link":
        assert blocker.read_text() == "sentinel-file"


def test_a_path_of_which_nothing_exists_raises(qapp, monkeypatch):
    """A path on a missing drive (Q:\\settings on Windows) has no existing
    part, not even its top. It is refused; the walk up the path stops."""
    real_lexists, real_isdir = os.path.lexists, os.path.isdir
    calls = []

    def nothing_exists(path):
        calls.append(path)
        # bounded, so a walk that never stops fails here instead of hanging
        assert len(calls) < 100, calls[-3:]
        return False

    monkeypatch.setenv(ENV, os.path.join(os.path.abspath(os.sep), "missing", "settings"))
    # os.path is shared with pytest, so the fakes are undone straight after
    monkeypatch.setattr(SD.os.path, "lexists", nothing_exists)
    monkeypatch.setattr(SD.os.path, "isdir", lambda path: False)
    try:
        with pytest.raises(RuntimeError, match=f"{ENV} must be a directory"):
            SD._settings_dir()
    finally:
        monkeypatch.setattr(SD.os.path, "lexists", real_lexists)
        monkeypatch.setattr(SD.os.path, "isdir", real_isdir)
    assert len(calls) == 3, calls


def test_a_directory_that_does_not_exist_yet_is_created_on_the_first_write(
        store_dir, built, monkeypatch):
    root = store_dir / "new" / "nested"
    monkeypatch.setenv(ENV, str(root))
    QSettingsStore().set_value(None, "username", "sentinel-new")
    assert "username=sentinel-new" in _flushed(root, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert _all_ini(built), built


@pytest.fixture
def outside(tmp_path):
    """A settings file next to the directory, holding a sentinel username."""
    path = tmp_path / "outside.ini"
    path.write_text("[General]\nusername=sentinel-outside\n")
    return path


# Each file Qt reads while it builds a shared-store handle, and the directory
# of the store files: a link from any of them out of the directory.
LINKS = [
    (SD.SETTINGS_ORG, "PyReconstruct.ini"),
    (SD.LEGACY_SETTINGS_ORG, "KHLab.ini"),
    (SD.SETTINGS_ORG, "PyReconstruct/PyReconstruct.ini"),
    (SD.LEGACY_SETTINGS_ORG, "KHLab/PyReconstruct.ini"),
    (SD.SETTINGS_ORG, "PyReconstruct"),
]


@pytest.mark.parametrize("org, link", LINKS)
def test_a_link_out_of_the_directory_raises_before_qt_reads_it(
        store_dir, built, outside, org, link):
    target = outside if link.endswith(".ini") else outside.parent
    path = store_dir / link
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)
    with pytest.raises(RuntimeError, match=f"outside {ENV}="):
        SD._qsettings(org, SD.SHARED_APP)
    assert built == []
    with pytest.raises(RuntimeError, match=f"outside {ENV}="):
        QSettingsStore().value(None, "username", str)
    assert not [args for args in built if args[2] == org], built
    assert "sentinel-outside" in outside.read_text()


def test_the_organization_file_inside_the_directory_is_still_a_fallback(store_dir, built):
    """Qt's own fallback order is kept for files in the directory: the
    organization file supplies a key the application file lacks, also through
    a link that stays inside."""
    _write_ini(store_dir / "shared.ini", """
        [General]
        username=sentinel-organization
    """)
    (store_dir / "PyReconstruct.ini").symlink_to(store_dir / "shared.ini")
    assert QSettingsStore().value(None, "username", str) == "sentinel-organization"
    assert _all_ini(built), built


# --- one spelling: the file checked is the file Qt opens -----------------------------


def test_a_link_then_dotdot_in_the_directory_is_resolved_once(store_dir, monkeypatch):
    """``alias/../settings`` spells two folders when ``alias`` is a link: Qt
    folds the ``..`` out of the spelling, and the file system follows the link
    first. Each holds a username here. The checks, both of Qt's paths and the
    handle's file all name the folder the file system reaches: the username
    comes from it, the new one is written to it, and the other folder's files
    are left as they were."""
    import PySide6.QtCore as qtcore

    base = store_dir.parent / "spelled"
    (base / "physical" / "child").mkdir(parents=True)
    (base / "alias").symlink_to(base / "physical" / "child")
    reached = Path(os.path.realpath(base / "physical" / "settings"))
    folded = base / "settings"
    _write_ini(reached / "PyReconstruct" / "PyReconstruct.ini", """
        [General]
        username=sentinel-reached
    """)
    folded_files = {
        path: _write_ini(path, f"""
            [General]
            username=sentinel-folded-{index}
        """)
        for index, path in enumerate([folded / "PyReconstruct" / "PyReconstruct.ini",
                                      folded / "PyReconstruct.ini"])
    }
    monkeypatch.setenv(ENV, str(base / "alias" / ".." / "settings"))

    parent, built, paths = qtcore.QSettings, [], []

    class Recording(parent):
        def __init__(self, *args):
            built.append(args)
            super().__init__(*args)

        @staticmethod
        def setPath(*args):
            paths.append(args[-1])
            parent.setPath(*args)

    monkeypatch.setattr(qtcore, "QSettings", Recording)
    handle = SD._qsettings(SD.SETTINGS_ORG, SD.SHARED_APP)
    assert handle.fileName() == str(reached / "PyReconstruct" / "PyReconstruct.ini")
    assert QSettingsStore().value(None, "username", str) == "sentinel-reached"
    QSettingsStore().set_value(None, "username", "sentinel-written")
    assert "username=sentinel-written" in _flushed(reached, SD.SETTINGS_ORG, SD.SHARED_APP)
    assert paths and set(paths) == {str(reached)}, paths
    assert _all_ini(built), built
    for path, before in folded_files.items():
        assert path.read_bytes() == before, path


# Names Qt would read as another file than the one they spell. None is a name
# PyReconstruct gives a series (series_app); an app name comes from
# PYRECON_APP_NAME.
FOLDED_NAMES = ["via/../chosen", "via/./chosen", "via//chosen", "/chosen", ""]


@pytest.mark.parametrize("name", FOLDED_NAMES)
def test_a_name_qt_would_read_as_another_file_raises_before_qt_reads_it(
        store_dir, built, monkeypatch, name):
    folder = store_dir / "PyReconstruct"
    (folder / "nested" / "sub").mkdir(parents=True)
    (folder / "via").symlink_to(folder / "nested" / "sub")
    sentinels = {
        path: _write_ini(path, """
            [General]
            username=sentinel-chosen
        """)
        for path in (folder / "chosen.ini", folder / "nested" / "chosen.ini")
    }
    message = "need both names" if not name else "which Qt would open as"
    monkeypatch.setenv("PYRECON_APP_NAME", name)
    with pytest.raises(RuntimeError, match=message):
        SD._qsettings(SD.SETTINGS_ORG, name)
    with pytest.raises(RuntimeError, match=message):
        SD.settings_for("window/geometry")
    assert built == []
    for path, before in sentinels.items():
        assert path.read_bytes() == before, path


def test_a_name_qt_folds_onto_a_link_out_raises_before_qt_reads_it(
        store_dir, built, outside, monkeypatch):
    """``via/../chosen`` spells ``nested/chosen.ini`` through the link and is
    ``chosen.ini`` to Qt, which here links out of the directory."""
    folder = store_dir / "PyReconstruct"
    (folder / "nested" / "sub").mkdir(parents=True)
    (folder / "via").symlink_to(folder / "nested" / "sub")
    (folder / "chosen.ini").symlink_to(outside)
    monkeypatch.setenv("PYRECON_APP_NAME", "via/../chosen")
    with pytest.raises(RuntimeError, match=f"outside {ENV}="):
        SD.settings_for("window/geometry")
    assert built == []
    assert "sentinel-outside" in outside.read_text()


@pytest.mark.parametrize("reported, message", [
    ("another file inside", "opened .*other.ini, not "),
    ("a file outside", f"outside {ENV}="),
])
def test_the_file_of_the_handle_must_be_the_file_checked(
        store_dir, outside, monkeypatch, reported, message):
    """The check after Qt builds the handle, on its own: a handle whose file
    is not the one checked before Qt is refused, inside the directory or out."""
    import PySide6.QtCore as qtcore

    other = store_dir / "PyReconstruct" / "other.ini" if "inside" in reported else outside

    class Misreporting(qtcore.QSettings):
        def fileName(self):
            return str(other)

    monkeypatch.setattr(qtcore, "QSettings", Misreporting)
    with pytest.raises(RuntimeError, match=message):
        SD._qsettings(SD.SETTINGS_ORG, SD.SHARED_APP)
