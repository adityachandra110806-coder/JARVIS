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
from tests._cp0708_service_worker import setup_enrollment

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
    # B6 merge port: a disposable, emulated safety enrollment (manifest in
    # halt_dir, DB + witness in data) as in test_bootstrap's env fixture.
    setup_enrollment(data / "jarvis_safety.db", halt_file, monkeypatch)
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
    # B6 merge port: the tree now also starts with the fixture's enrollment
    # files, so each entry carries its size and mtime as well as its name.
    return sorted((str(p.relative_to(root)), p.is_dir(), p.stat().st_size, p.stat().st_mtime_ns)
                  for p in root.rglob("*"))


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
        # The effective default "/etc/jarvis/HALT" passed validation; B6
        # passes no derived HALT path to KillSwitch (the fixed manifest
        # supplies it), so the switch is bound to the manifest's HALT.
        validated = _spy_resolve_state_path(monkeypatch)
        recorder = _construct_with_fakes(monkeypatch)
        # Review fix (A, "slight weakening"): the literal POSIX default is
        # what was validated, before any constructor.
        assert ("JARVIS_HALT_FILE", "/etc/jarvis/HALT", "HALT_FILE") in validated
        assert recorder.kwargs("KillSwitch")["halt_file"] is None
        assert recorder.runtime.halt_file == str(state_env.halt_file)


def _spy_resolve_state_path(monkeypatch):
    """Record every (name, value, prefix) Runtime passes to the F-144 check."""
    seen = []
    real = bootstrap_mod._resolve_state_path

    def spy(name, value, prefix):
        seen.append((name, value, prefix))
        return real(name, value, prefix)

    monkeypatch.setattr(bootstrap_mod, "_resolve_state_path", spy)
    return seen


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
    # B6 merge port: Runtime reads the bound switch (bound_paths,
    # binding_report, status) before opening stores, so KillSwitch is
    # recorded and then constructed for real against the emulated
    # enrollment; every other resource stays a recorded fake.
    recorder = _Recorder()
    real_kill_switch = bootstrap_mod.KillSwitch
    for name in RESOURCE_NAMES:
        monkeypatch.setattr(bootstrap_mod, name, recorder.factory(name))

    def kill_switch(*args, **kwargs):
        recorder.calls.append(("KillSwitch", args, kwargs))
        return real_kill_switch(*args, **kwargs)

    monkeypatch.setattr(bootstrap_mod, "KillSwitch", kill_switch)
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
    # B6: the overrides must match the fixed manifest, so enroll there.
    setup_enrollment(values["JARVIS_SAFETY_DB"], values["JARVIS_HALT_FILE"], monkeypatch)
    recorder = _construct_with_fakes(monkeypatch)
    rt = recorder.runtime
    assert rt.data == values["JARVIS_DATA"]
    assert rt.halt_file == values["JARVIS_HALT_FILE"]
    assert recorder.kwargs("KillSwitch") == {"db_path": values["JARVIS_SAFETY_DB"],
                                             "halt_file": values["JARVIS_HALT_FILE"],
                                             "_defer_status": True}
    assert rt.kill_switch.db_path == values["JARVIS_SAFETY_DB"]
    assert recorder.kwargs("AutonomyDial") == {"db_path": values["JARVIS_AUTONOMY_DB"]}
    # B6 moved the safety DB and HALT from forbidden_absolute to
    # ScopeGuard's safety_paths; each value must still be protected.
    guard = recorder.kwargs("ScopeGuard")
    assert values["JARVIS_AUTONOMY_DB"] in guard["forbidden_absolute"]
    for key in ("JARVIS_SAFETY_DB", "JARVIS_HALT_FILE"):
        assert values[key] in guard["safety_paths"]
    assert [n for n, _, _ in recorder.calls] == [
        "ExecutableBinding", "ExecutableBinding", "KillSwitch", "ScopeGuard",
        "AutonomyDial", "AuditLog", "BlastRadius", "RecoveryAuthorizer"]


def test_absolute_data_derives_absolute_dbs(state_env, monkeypatch):
    monkeypatch.delenv("JARVIS_SAFETY_DB")
    monkeypatch.delenv("JARVIS_AUTONOMY_DB")
    recorder = _construct_with_fakes(monkeypatch)
    data = str(state_env.data)
    # B6: no derived safety path reaches KillSwitch; the switch binds to the
    # manifest's absolute DB (here the data-derived location).
    assert recorder.kwargs("KillSwitch")["db_path"] is None
    assert recorder.runtime.kill_switch.db_path == os.path.join(data, "jarvis_safety.db")
    assert recorder.kwargs("AutonomyDial")["db_path"] == os.path.join(data, "jarvis_autonomy.db")


def test_posix_defaults_accepted_under_posixpath(monkeypatch, tmp_path):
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
    # B6: the switch binds through the fixed manifest; emulate one in
    # tmp_path so no real /etc/jarvis is read and no latch leaks.
    db, halt = setup_enrollment(tmp_path / "safety" / "jarvis_safety.db",
                                tmp_path / "anchor" / "HALT", monkeypatch)
    validated = _spy_resolve_state_path(monkeypatch)
    recorder = _construct_with_fakes(monkeypatch)
    data = os.path.join("/srv/jarvis", "data")
    # Review fix (A, "slight weakening"): the literal POSIX HALT default is
    # the effective value validated (this test also runs on Windows).
    assert ("JARVIS_HALT_FILE", "/etc/jarvis/HALT", "HALT_FILE") in validated
    assert recorder.runtime.data == data
    # The effective defaults (data-derived safety DB, /etc/jarvis/HALT)
    # passed validation, and B6 passes no derived path to KillSwitch.
    assert recorder.kwargs("KillSwitch") == {
        "db_path": None, "halt_file": None, "_defer_status": True}
    assert recorder.runtime.kill_switch.db_path == str(db)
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


def test_preflight_bound_switch_with_none_db_path_reads_not_absolute(state_env,
                                                                     monkeypatch, tmp_path):
    # Review F-1 (REVIEW-B6-FIX-074eaab): the switch IS bound here, so a None
    # kill_switch.db_path must be reported as "not absolute", never as
    # "unavailable (safety binding unavailable)". Kills a mutation that forces
    # safety_unbound=True. (A delattr variant is not usable: preflight's
    # KillSwitch.enforcement_report reads self.db_path directly and raises
    # AttributeError, core/safety.py:502.)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    rt = Runtime()
    assert rt.kill_switch.bound_paths is not None
    monkeypatch.setattr(rt.kill_switch, "db_path", None)
    report = rt.preflight()
    assert report["checks"]["state_paths_absolute"] is False
    assert "state path not absolute: JARVIS_SAFETY_DB" in report["blockers"]
    assert not any(b.startswith("state path unavailable") for b in report["blockers"])
    assert report["go"] is False


def _unbound_runtime(state_env, monkeypatch, *, safety_db_set):
    """B6 review fix (REVIEW-B6-REBASE-1210 A F-5 / B F1): every configured
    path is absolute, but the fixed manifest is gone, so the switch never
    binds and the stores stay unopened."""
    from core import safety_binding

    if not safety_db_set:
        monkeypatch.delenv("JARVIS_SAFETY_DB")
    (state_env.halt_file.parent / safety_binding.MANIFEST).unlink()
    rt = Runtime()
    assert rt.kill_switch.bound_paths is None
    assert rt.autonomy is None and rt.audit is None
    return rt


def _state_blockers(report):
    return [b for b in report["blockers"] if b.startswith("state path ")]


def test_preflight_unbound_switch_reports_unavailable_not_relative(state_env, monkeypatch):
    # Before the fix: "state path not absolute: JARVIS_SAFETY_DB" and
    # "... JARVIS_AUTONOMY_DB", although no configured path was relative.
    rt = _unbound_runtime(state_env, monkeypatch, safety_db_set=False)
    report = rt.preflight()
    assert report["go"] is False                              # still NO-GO
    assert report["checks"]["state_paths_absolute"] is False  # still not proven
    assert _state_blockers(report) == [                       # same count, honest text
        "state path unavailable (safety binding unavailable): JARVIS_SAFETY_DB",
        "state path unavailable (store not opened): JARVIS_AUTONOMY_DB",
    ]
    assert not [b for b in report["blockers"] if b.startswith("state path not absolute")]
    assert any(b.startswith("kill switch halted") for b in report["blockers"])
    assert any(b.startswith("safety binding or restart block unverified")
               for b in report["blockers"])


def test_preflight_unbound_switch_with_safety_override_names_only_store(state_env,
                                                                        monkeypatch):
    # JARVIS_SAFETY_DB is set (validated absolute), so the switch keeps it
    # and only the unopened autonomy store is reported, as unavailable.
    rt = _unbound_runtime(state_env, monkeypatch, safety_db_set=True)
    report = rt.preflight()
    assert report["go"] is False
    assert _state_blockers(report) == [
        "state path unavailable (store not opened): JARVIS_AUTONOMY_DB"]


@pytest.mark.parametrize("target,name", [
    ("data", "JARVIS_DATA"),
    ("kill_switch.db_path", "JARVIS_SAFETY_DB"),
    ("halt_file", "JARVIS_HALT_FILE"),
    ("kill_switch.halt_file", "JARVIS_HALT_FILE"),
])
def test_preflight_unbound_switch_still_refuses_relative_path(target, name, state_env,
                                                              monkeypatch, tmp_path):
    # The relabel applies only to a None value from an unbound switch or an
    # unopened store; a genuinely relative value keeps the not-absolute text.
    monkeypatch.chdir(tmp_path)
    rt = _unbound_runtime(state_env, monkeypatch, safety_db_set=False)
    obj = rt
    *parents, attr = target.split(".")
    for part in parents:
        obj = getattr(obj, part)
    monkeypatch.setattr(obj, attr, "rel-state-path")
    report = rt.preflight()
    assert report["go"] is False
    assert report["checks"]["state_paths_absolute"] is False
    assert f"state path not absolute: {name}" in report["blockers"]


# ------------------------------------------------- 4. cross-cwd subprocess test

def _child_env(state_env, **overrides):
    child = dict(os.environ)
    child.update(overrides)
    # Keep any caller PYTHONPATH (the CQ-11 proof supplies pytest only that way), as d9d8215 does.
    extra = os.environ.get("PYTHONPATH")
    child["PYTHONPATH"] = os.pathsep.join([str(ENGINE_ROOT)] + ([extra] if extra else []))
    return child


_STATUS_PROBE = r"""
import sys
from pathlib import Path

import pytest

from tests._cp0708_service_worker import emulate
import core.bootstrap as bootstrap

emulate(Path(sys.argv[1]), pytest.MonkeyPatch())
raise SystemExit(bootstrap.main(["status"]))
"""


# Review fix (REVIEW-B6-REBASE-1210 A, "slight weakening"): the probe above
# calls main() directly. This one executes core.bootstrap as __main__ through
# runpy.run_module, the machinery `python -m core.bootstrap status` uses, so
# the module's `if __name__ == "__main__"` entry is exercised behind the same
# emulated enrollment (a plain `-m` child cannot see the fixture's emulation).
_MODULE_STATUS_PROBE = r"""
import runpy
import sys
from pathlib import Path

import pytest

from tests._cp0708_service_worker import emulate

emulate(Path(sys.argv[1]), pytest.MonkeyPatch())
assert "core.bootstrap" not in sys.modules
sys.argv = ["core.bootstrap", "status"]
runpy.run_module("core.bootstrap", run_name="__main__", alter_sys=True)
"""


def test_module_entry_point_status_in_enrolled_fixture(state_env, tmp_path):
    probe = tmp_path / "module_status_probe.py"
    probe.write_text(_MODULE_STATUS_PROBE, encoding="utf-8")
    child = _child_env(state_env)
    cwd = tmp_path / "cwd"
    cwd.mkdir()

    def run():
        return subprocess.run(
            [sys.executable, str(probe), str(state_env.halt_file.parent)], cwd=cwd,
            env=child, capture_output=True, text=True, timeout=120)

    proc = run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[0] == "halted:   False  (armed)", proc.stdout
    assert lines[1].startswith("autonomy: "), proc.stdout
    assert lines[2].startswith("audit:    "), proc.stdout

    state_env.halt_file.write_text("", encoding="utf-8")       # operator halts
    proc = run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.splitlines()[0].startswith("halted:   True"), proc.stdout
    assert "halt file present" in proc.stdout.splitlines()[0]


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
    # B6 merge port: the child must see the same emulated enrollment as the
    # fixture (a pytest monkeypatch does not cross the process boundary), so
    # it runs `bootstrap.main(["status"])` behind the same emulation.
    probe = tmp_path / "status_probe.py"
    probe.write_text(_STATUS_PROBE, encoding="utf-8")
    for cwd in (cwd_a, cwd_b):
        proc = subprocess.run(
            [sys.executable, str(probe), str(state_env.halt_file.parent)], cwd=cwd,
            env=absolute, capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stderr
        first = proc.stdout.splitlines()[0]
        assert first.startswith("halted:   True"), proc.stdout
