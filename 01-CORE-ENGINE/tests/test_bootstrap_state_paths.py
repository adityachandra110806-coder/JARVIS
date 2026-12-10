"""F-144 + HALT path: JARVIS_DATA, JARVIS_SAFETY_DB, JARVIS_AUTONOMY_DB and
JARVIS_HALT_FILE must be absolute.

Scope and pass criteria: followups/wave5-2026-12-07/
COUNCIL-f144-halt-fix-scope-1208-r1/RESULT.md. The EFFECTIVE value (override
or derived default) is refused, in F-109's order, before any executable
binding or Runtime resource constructor runs; preflight re-tests the stored
paths as defense in depth (check ``state_paths_absolute``).
"""

import os
import posixpath
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.bootstrap as bootstrap_mod
from core.bootstrap import (
    AuditConfigurationError,
    Runtime,
    StateConfigurationError,
    _is_absolute,
    _resolve_state_path,
)

ENGINE_ROOT = Path(__file__).resolve().parents[1]
RESOURCE_NAMES = ("ExecutableBinding", "KillSwitch", "AutonomyDial", "ScopeGuard",
                  "AuditLog", "BlastRadius", "RecoveryAuthorizer")
VARIABLES = [
    ("JARVIS_DATA", "DATA"),
    ("JARVIS_SAFETY_DB", "SAFETY_DB"),
    ("JARVIS_AUTONOMY_DB", "AUTONOMY_DB"),
    ("JARVIS_HALT_FILE", "HALT_FILE"),
]
ABS = "<abs>"   # replaced by an absolute tmp path inside each test

# (case id, raw value, code suffix). ABS is substituted at run time.
REFUSED = [
    ("empty", "", "BLANK"),
    ("space", " ", "BLANK"),
    ("tab", "\t", "BLANK"),
    ("memory", ":memory:", "MEMORY_OR_URI"),
    ("FILE_upper", "FILE:x.db", "MEMORY_OR_URI"),
    ("file_lower", "file:x.db", "MEMORY_OR_URI"),
    ("rel_db", "rel.db", "NOT_ABSOLUTE"),
    ("HALT", "HALT", "NOT_ABSOLUTE"),
    ("dot_HALT", "./HALT", "NOT_ABSOLUTE"),
    ("leading_ws", " " + ABS, "NOT_ABSOLUTE"),
    ("trailing_ws", ABS + " ", "NOT_ABSOLUTE"),
    ("nul", ABS + "\x00x", "NOT_ABSOLUTE"),
]

MESSAGES = {
    "BLANK": "{name} must be nonblank",
    "MEMORY_OR_URI": "{name} must be a filesystem path, not ':memory:' or a 'file:' URI",
    "NOT_ABSOLUTE": ("{name} must be an absolute path with no leading or trailing "
                     "whitespace and no NUL character"),
}


@pytest.fixture
def state_env(tmp_path, monkeypatch):
    """Every path absolute and writable (same shape as test_bootstrap's env)."""
    app = tmp_path / "app"
    app.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    workspace = app / "workspace"
    workspace.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"          # absent = armed
    for name in ("JARVIS_CODEX_BIN", "JARVIS_SYSTEMCTL_BIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return SimpleNamespace(root=tmp_path, data=data, halt_file=halt_file, app=app,
                           workspace=workspace)


@pytest.fixture
def counted(monkeypatch):
    """Patch every Runtime resource constructor and sqlite3.connect to count."""
    calls = []
    for name in RESOURCE_NAMES:
        real = getattr(bootstrap_mod, name)

        def make(real=real, name=name):
            def spy(*args, **kwargs):
                calls.append(name)
                return real(*args, **kwargs)
            return spy

        monkeypatch.setattr(bootstrap_mod, name, make())
    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        calls.append("sqlite")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    return calls


def _tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def _set(monkeypatch, name, value):
    """Set an environment value. A NUL cannot go through os.environ, so for a
    NUL value env() is wrapped to return it for this one name."""
    if "\x00" in value:
        real_env = bootstrap_mod.env

        def env(n, default):
            return value if n == name else real_env(n, default)

        monkeypatch.setattr(bootstrap_mod, "env", env)
    else:
        monkeypatch.setenv(name, value)


def _assert_refused(caught, name, code_prefix, suffix):
    exc = caught.value
    assert type(exc) is StateConfigurationError
    assert isinstance(exc, AuditConfigurationError)
    assert exc.code == f"{code_prefix}_{suffix}"
    assert str(exc) == exc.message == MESSAGES[suffix].format(name=name)


# ------------------------------------------------------------ 1. refused table

@pytest.mark.parametrize("case,raw,suffix", REFUSED, ids=[c[0] for c in REFUSED])
@pytest.mark.parametrize("name,prefix", VARIABLES, ids=[v[1] for v in VARIABLES])
def test_state_path_refused_before_any_resource(name, prefix, case, raw, suffix,
                                                state_env, counted, monkeypatch, tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    value = raw.replace(ABS, str(tmp_path / "abs" / "x"))
    _set(monkeypatch, name, value)
    before = _tree(tmp_path)

    with pytest.raises(StateConfigurationError) as caught:
        Runtime()

    _assert_refused(caught, name, prefix, suffix)
    assert counted == []                      # 3. zero constructor calls
    assert _tree(tmp_path) == before          # 3. nothing created in tmp
    assert list(cwd.iterdir()) == []          # 3. nothing created in cwd


@pytest.mark.parametrize("raw", ["relhome", "./relhome", "rel home"])
def test_relative_home_with_data_unset_refused_as_data(raw, state_env, counted, monkeypatch,
                                                       tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("JARVIS_HOME", raw)
    monkeypatch.delenv("JARVIS_DATA")
    before = _tree(tmp_path)
    with pytest.raises(StateConfigurationError) as caught:
        Runtime()
    _assert_refused(caught, "JARVIS_DATA", "DATA", "NOT_ABSOLUTE")
    assert counted == []
    assert _tree(tmp_path) == before


@pytest.mark.parametrize("raw", ["reldata", "rel.db", "./data"])
def test_relative_data_with_dbs_unset_refused(raw, state_env, counted, monkeypatch, tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    (cwd / raw).mkdir(parents=True)           # the probe's "directory exists" case
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("JARVIS_DATA", raw)
    monkeypatch.delenv("JARVIS_SAFETY_DB")
    monkeypatch.delenv("JARVIS_AUTONOMY_DB")
    before = _tree(tmp_path)
    with pytest.raises(StateConfigurationError) as caught:
        Runtime()
    _assert_refused(caught, "JARVIS_DATA", "DATA", "NOT_ABSOLUTE")
    assert counted == []
    assert _tree(tmp_path) == before


def test_halt_default_refused_on_windows_accepted_on_posix(state_env, monkeypatch):
    monkeypatch.delenv("JARVIS_HALT_FILE")
    if os.name == "nt":
        with pytest.raises(StateConfigurationError) as caught:
            Runtime()
        _assert_refused(caught, "JARVIS_HALT_FILE", "HALT_FILE", "NOT_ABSOLUTE")
    else:
        recorder = _construct_with_fakes(monkeypatch)
        assert recorder.kwargs("KillSwitch")["halt_file"] == "/etc/jarvis/HALT"


def test_audit_refused_first_then_state_order(state_env, monkeypatch):
    # #65's audit check runs first and keeps its own error type.
    for name, _ in VARIABLES:
        monkeypatch.setenv(name, "rel")
    monkeypatch.setenv("JARVIS_AUDIT_DB", "rel")
    with pytest.raises(AuditConfigurationError) as caught:
        Runtime()
    assert type(caught.value) is AuditConfigurationError
    assert caught.value.code == "AUDIT_DB_NOT_ABSOLUTE"
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(state_env.data / "a.db"))
    # then DATA, SAFETY_DB, AUTONOMY_DB, HALT_FILE in that order
    absolute = {
        "JARVIS_DATA": str(state_env.data),
        "JARVIS_SAFETY_DB": str(state_env.data / "s.db"),
        "JARVIS_AUTONOMY_DB": str(state_env.data / "au.db"),
        "JARVIS_HALT_FILE": str(state_env.halt_file),
    }
    for name, prefix in VARIABLES:
        with pytest.raises(StateConfigurationError) as caught:
            Runtime()
        assert caught.value.code == f"{prefix}_NOT_ABSOLUTE"
        monkeypatch.setenv(name, absolute[name])


# --------------------------------------------------------- 2. accepted controls

class _Recorder:
    def __init__(self):
        self.calls = []

    def factory(self, name):
        def build(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return SimpleNamespace(name=name, **kwargs)
        return build

    def kwargs(self, name):
        found = [kw for n, _, kw in self.calls if n == name]
        assert len(found) == 1
        return found[0]


def _construct_with_fakes(monkeypatch):
    recorder = _Recorder()
    for name in RESOURCE_NAMES:
        monkeypatch.setattr(bootstrap_mod, name, recorder.factory(name))
    recorder.runtime = Runtime()
    return recorder


def test_accepted_absolute_values_reach_constructors_verbatim(state_env, monkeypatch, tmp_path):
    values = {
        "JARVIS_DATA": str(tmp_path / "data dir"),
        "JARVIS_SAFETY_DB": str(tmp_path / "s dir" / "safety.db"),
        "JARVIS_AUTONOMY_DB": str(tmp_path / "a dir" / "autonomy.db"),
        "JARVIS_HALT_FILE": str(tmp_path / "h dir" / "HALT"),
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    recorder = _construct_with_fakes(monkeypatch)
    rt = recorder.runtime
    assert rt.data == values["JARVIS_DATA"]
    assert rt.halt_file == values["JARVIS_HALT_FILE"]
    assert recorder.kwargs("KillSwitch") == {"db_path": values["JARVIS_SAFETY_DB"],
                                             "halt_file": values["JARVIS_HALT_FILE"]}
    assert recorder.kwargs("AutonomyDial") == {"db_path": values["JARVIS_AUTONOMY_DB"]}
    inventory = recorder.kwargs("ScopeGuard")["forbidden_absolute"]
    for key in ("JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB", "JARVIS_HALT_FILE"):
        assert values[key] in inventory
    assert [n for n, _, _ in recorder.calls] == [
        "ExecutableBinding", "ExecutableBinding", "KillSwitch", "AutonomyDial",
        "ScopeGuard", "AuditLog", "BlastRadius", "RecoveryAuthorizer"]


def test_absolute_data_derives_absolute_dbs(state_env, monkeypatch):
    monkeypatch.delenv("JARVIS_SAFETY_DB")
    monkeypatch.delenv("JARVIS_AUTONOMY_DB")
    recorder = _construct_with_fakes(monkeypatch)
    data = str(state_env.data)
    assert recorder.kwargs("KillSwitch")["db_path"] == os.path.join(data, "jarvis_safety.db")
    assert recorder.kwargs("AutonomyDial")["db_path"] == os.path.join(data, "jarvis_autonomy.db")


def test_posix_defaults_accepted_under_posixpath(monkeypatch):
    for literal in ("/srv/jarvis/data", "/srv/jarvis/data/jarvis_safety.db",
                    "/srv/jarvis/data/jarvis_autonomy.db", "/srv/jarvis/data/jarvis_audit.db",
                    "/etc/jarvis/HALT"):
        assert _is_absolute(literal, posixpath) is True
    # Every variable unset: the effective defaults pass the helper when
    # absoluteness is judged POSIX-style (as on the Ubuntu target).
    for name in ("JARVIS_HOME", "JARVIS_DATA", "JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB",
                 "JARVIS_AUDIT_DB", "JARVIS_HALT_FILE", "JARVIS_APP", "JARVIS_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    real = bootstrap_mod._is_absolute
    monkeypatch.setattr(bootstrap_mod, "_is_absolute", lambda raw: real(raw, posixpath))
    recorder = _construct_with_fakes(monkeypatch)
    data = os.path.join("/srv/jarvis", "data")
    assert recorder.runtime.data == data
    assert recorder.kwargs("KillSwitch") == {
        "db_path": os.path.join(data, "jarvis_safety.db"), "halt_file": "/etc/jarvis/HALT"}
    assert recorder.kwargs("AutonomyDial") == {"db_path": os.path.join(data, "jarvis_autonomy.db")}


def test_helper_returns_accepted_value_verbatim(tmp_path):
    value = str(tmp_path / "a b" / "x.db")
    assert _resolve_state_path("JARVIS_SAFETY_DB", value, "SAFETY_DB") is value


# ------------------------------------------------------ CLI and preflight check

@pytest.mark.parametrize("cmd", ["preflight", "status"])
def test_main_reports_startup_blocked_for_relative_halt(cmd, state_env, counted, monkeypatch,
                                                        capsys):
    monkeypatch.setenv("JARVIS_HALT_FILE", "HALT")
    assert bootstrap_mod.main([cmd]) == 1
    out = capsys.readouterr().out
    assert out == ("STARTUP BLOCKED [HALT_FILE_NOT_ABSOLUTE]: "
                   + MESSAGES["NOT_ABSOLUTE"].format(name="JARVIS_HALT_FILE") + "\n")
    assert counted == []


def test_preflight_state_paths_check_passes_for_valid_runtime(state_env):
    report = Runtime().preflight()
    assert report["checks"]["state_paths_absolute"] is True
    assert not [b for b in report["blockers"] if b.startswith("state path not absolute")]


@pytest.mark.parametrize("target,name", [
    ("data", "JARVIS_DATA"),
    ("kill_switch.db_path", "JARVIS_SAFETY_DB"),
    ("autonomy.db_path", "JARVIS_AUTONOMY_DB"),
    ("halt_file", "JARVIS_HALT_FILE"),
    ("kill_switch.halt_file", "JARVIS_HALT_FILE"),
])
def test_preflight_state_paths_check_blocks_mutated_attribute(target, name, state_env,
                                                              monkeypatch, tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)   # the gates may open the relative name here
    rt = Runtime()
    obj = rt
    *parents, attr = target.split(".")
    for part in parents:
        obj = getattr(obj, part)
    # Preflight must refuse a relative stored path even though the gates
    # accept it.
    monkeypatch.setattr(obj, attr, "rel-state-path")
    report = rt.preflight()
    assert report["checks"]["state_paths_absolute"] is False
    assert f"state path not absolute: {name}" in report["blockers"]
    assert report["go"] is False


@pytest.mark.parametrize("target,name", [
    ("halt_file", "JARVIS_HALT_FILE"),
    ("autonomy.db_path", "JARVIS_AUTONOMY_DB"),
])
def test_preflight_state_paths_check_refuses_missing_attribute(target, name, state_env,
                                                               monkeypatch, tmp_path):
    # Review addition: a stored path that has gone missing is refused, not skipped.
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    rt = Runtime()
    obj = rt
    *parents, attr = target.split(".")
    for part in parents:
        obj = getattr(obj, part)
    monkeypatch.delattr(obj, attr)
    report = rt.preflight()
    assert report["checks"]["state_paths_absolute"] is False
    assert f"state path not absolute: {name}" in report["blockers"]
    assert report["go"] is False


# ------------------------------------------------- 4. cross-cwd subprocess test

def _child_env(state_env, **overrides):
    child = dict(os.environ)
    child.update(overrides)
    child["PYTHONPATH"] = str(ENGINE_ROOT)
    return child


def _run_status(cwd, child_env):
    return subprocess.run([sys.executable, "-m", "core.bootstrap", "status"], cwd=cwd,
                          env=child_env, capture_output=True, text=True, timeout=120)


def test_cross_cwd_relative_halt_refused_absolute_halt_halted(state_env, tmp_path):
    cwd_a = tmp_path / "cwdA"
    cwd_b = tmp_path / "cwdB"
    cwd_a.mkdir()
    cwd_b.mkdir()
    (cwd_a / "HALT").write_text("operator halt\n", encoding="utf-8")  # exists in A only

    relative = _child_env(state_env, JARVIS_HALT_FILE="HALT")
    expected = ("STARTUP BLOCKED [HALT_FILE_NOT_ABSOLUTE]: "
                + MESSAGES["NOT_ABSOLUTE"].format(name="JARVIS_HALT_FILE"))
    for cwd in (cwd_a, cwd_b):
        proc = _run_status(cwd, relative)
        assert proc.returncode == 1, proc.stderr
        assert proc.stdout.strip() == expected
        assert "halted" not in proc.stdout
    assert sorted(p.name for p in cwd_a.iterdir()) == ["HALT"]
    assert list(cwd_b.iterdir()) == []

    state_env.halt_file.write_text("operator halt\n", encoding="utf-8")
    absolute = _child_env(state_env, JARVIS_HALT_FILE=str(state_env.halt_file))
    for cwd in (cwd_a, cwd_b):
        proc = _run_status(cwd, absolute)
        assert proc.returncode == 0, proc.stderr
        first = proc.stdout.splitlines()[0]
        assert first.startswith("halted:   True"), proc.stdout
