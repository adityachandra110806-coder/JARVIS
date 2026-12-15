"""Tests for core/bootstrap.py — the go/no-go gate that had no coverage.

`Runtime.preflight()` is what `/route` §0.5 treats as an unconditional gate:
`go: False` stops a mission before planning, with no "continue anyway" path.
Until this file existed, nothing in `tests/` imported `core.bootstrap` at all —
including when its `os.geteuid` crash was fixed in commit `62f478f`, which
shipped without a regression test. This file adds one.

Everything here runs against a throwaway environment. The real runtime at
C:/Users/<user>/jarvis-runtime is never read, written, or halted by these tests.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime, main
from tests.cp13_test_support import TestExecutableBinding
from tests._cp0708_service_worker import setup_enrollment
from security.scope_guard import ScopeViolation


@pytest.fixture
def env(tmp_path, monkeypatch):
    """An unhardened environment: every path is writable by this process."""
    app = tmp_path / "app"
    app.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    workspace = app / "workspace"
    workspace.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"          # absent = armed

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    setup_enrollment(data / "jarvis_safety.db", halt_file, monkeypatch)
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return halt_file


def nominal_preflight(env, monkeypatch, *, halted, data_writable=True):
    """Return a runtime with every preflight gate nominal except those requested."""
    runtime = Runtime()
    runtime.codex_executable = TestExecutableBinding("codex")
    runtime.systemctl_executable = TestExecutableBinding("systemctl")
    monkeypatch.setattr(
        runtime.kill_switch,
        "enforcement_report",
        lambda: {"os_enforced": True, "verdict": "ENFORCED"},
    )
    monkeypatch.setattr(
        runtime.kill_switch,
        "status",
        lambda: SimpleNamespace(halted=halted, detail="test halt" if halted else "armed"),
    )
    monkeypatch.setattr(
        runtime.scope_guard,
        "enforcement_report",
        lambda: {"os_enforced": True, "verdict": "ENFORCED"},
    )
    monkeypatch.setattr(runtime.audit, "verify_chain", lambda: {"intact": True})
    monkeypatch.setattr(runtime.autonomy, "current", lambda: AutonomyLevel.OBSERVE)
    monkeypatch.setattr(
        os,
        "access",
        lambda path, mode: data_writable if path == runtime.data else True,
    )
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return runtime


# ------------------------------------------------------------- the verdict

def test_nominal_armed_environment_can_go(env, monkeypatch):
    report = nominal_preflight(env, monkeypatch, halted=False).preflight()

    assert report["halted"] is False
    assert report["go"] is True
    assert report["blockers"] == []


# ------------------------------------------------------ workspace topology

def test_workspace_nested_under_app_passes_topology_check(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=False)

    report = runtime.preflight()

    assert report["checks"]["workspace_nested_under_app"] is True
    assert not any("workspace not nested under app" in b for b in report["blockers"])


def test_workspace_sibling_of_app_is_a_blocker(env, monkeypatch, tmp_path):
    runtime = nominal_preflight(env, monkeypatch, halted=False)
    runtime.workspace = str(tmp_path / "sibling-workspace")

    report = runtime.preflight()

    assert report["checks"]["workspace_nested_under_app"] is False
    assert report["go"] is False
    assert (
        f"workspace not nested under app: {runtime.workspace} must be a strict "
        f"subtree of {runtime.app}"
    ) in report["blockers"]


def test_workspace_equal_to_app_is_a_blocker(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=False)
    runtime.workspace = runtime.app

    report = runtime.preflight()

    assert report["checks"]["workspace_nested_under_app"] is False
    assert report["go"] is False
    assert any("workspace not nested under app" in b for b in report["blockers"])


def test_workspace_dotdot_escape_is_a_blocker(env, monkeypatch, tmp_path):
    runtime = nominal_preflight(env, monkeypatch, halted=False)
    runtime.workspace = os.path.join(runtime.app, "workspace", "..", "..", "escaped")

    report = runtime.preflight()

    assert os.path.realpath(runtime.workspace) == os.path.realpath(tmp_path / "escaped")
    assert report["checks"]["workspace_nested_under_app"] is False
    assert report["go"] is False
    assert any("workspace not nested under app" in b for b in report["blockers"])


def test_workspace_on_different_filesystem_fails_closed(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=False)

    def different_filesystems(paths):
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(os.path, "commonpath", different_filesystems)

    report = runtime.preflight()

    assert report["checks"]["workspace_nested_under_app"] is False
    assert report["go"] is False
    assert any("workspace not nested under app" in b for b in report["blockers"])


def test_halted_is_an_unconditional_blocker_when_other_checks_pass(env, monkeypatch):
    report = nominal_preflight(env, monkeypatch, halted=True).preflight()

    assert report["halted"] is True
    assert report["go"] is False
    assert report["blockers"] == ["kill switch halted: test halt"]
    assert report["checks"]["data_writable"] is True


def test_halted_preserves_other_blockers_and_data_writable_semantics(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=True, data_writable=False)
    monkeypatch.setattr(
        runtime.kill_switch,
        "enforcement_report",
        lambda: {"os_enforced": False, "verdict": "advisory test"},
    )
    monkeypatch.setattr(
        runtime.scope_guard,
        "enforcement_report",
        lambda: {"os_enforced": False, "verdict": "advisory test"},
    )
    monkeypatch.setattr(runtime.audit, "verify_chain", lambda: {"intact": False, "reason": "broken"})
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)

    report = runtime.preflight()
    joined = " ".join(report["blockers"])

    assert report["go"] is False
    assert report["checks"]["data_writable"] is False
    assert "kill switch halted: test halt" in joined
    assert "kill switch is advisory" in joined
    assert "scope guard is advisory" in joined
    assert "audit chain: broken" in joined
    assert "running as root" in joined
    assert "workspace not writable" in joined
    assert f"data not writable: {runtime.data}" in report["blockers"]


def test_data_not_writable_alone_is_a_blocker(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=False, data_writable=False)

    report = runtime.preflight()

    assert report["checks"]["data_writable"] is False
    assert report["go"] is False
    assert report["blockers"] == [f"data not writable: {runtime.data}"]


def test_unhardened_environment_is_no_go(env):
    report = Runtime().preflight()

    assert report["go"] is False, "an unhardened developer machine reported go"
    assert report["blockers"], "go was False with no blocker explaining why"
    joined = " ".join(report["blockers"])
    assert "kill switch is advisory" in joined
    assert "scope guard is advisory" in joined


def test_fresh_environment_reports_the_expected_checks(env):
    report = Runtime().preflight()
    checks = report["checks"]

    assert checks["kill_switch_os_enforced"] is False   # writable halt dir
    assert checks["scope_guard_os_enforced"] is False   # writable governance paths
    assert checks["audit_chain_intact"] is True         # empty chain, watermark absent
    assert checks["autonomy_is_observe"] is True        # unset means most restricted
    assert checks["workspace_writable"] is True
    assert checks["data_writable"] is True
    assert report["autonomy"] == AutonomyLevel.OBSERVE.name


def test_runtime_protects_all_configured_state_paths_under_wide_root(
    env, monkeypatch, tmp_path
):
    configured = [
        tmp_path / "state" / name
        for name in ("a.db", "b.db", "c.db")
    ]
    configured[0].parent.mkdir()
    monkeypatch.setenv("JARVIS_APP", str(tmp_path))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(configured[0]))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(configured[1]))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(configured[2]))
    setup_enrollment(configured[0], env, monkeypatch)

    runtime = Runtime()

    for target in [*configured, env]:
        with pytest.raises(ScopeViolation, match="protected runtime state"):
            runtime.scope_guard.check_path(str(target))
    runtime.scope_guard.check_path(str(tmp_path / "state" / "ordinary.db"))


def test_runtime_protects_newly_classified_runtime_state(env, monkeypatch):
    """F-001/F-003/F-004 (Tranche 1): forbidden_absolute must now also cover
    the artifacts security/protected_state_registry.py classifies PROTECTED,
    not just the original four (safety/audit/autonomy DBs + halt file)."""
    from core.mission_runner import LEDGER_FILENAME, RECOVERY_GUARD_FILENAME
    from core.persistent_recovery_authorizer import RECOVERY_AUTHORIZER_STATE_FILENAME
    from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME

    runtime = Runtime()
    data_dir = runtime.data
    for filename in (
        LEDGER_FILENAME,
        RECOVERY_GUARD_FILENAME,
        RECOVERY_AUTHORIZER_STATE_FILENAME,
        RECOVERY_CLAIM_STATE_FILENAME,
    ):
        target = os.path.join(data_dir, filename)
        with pytest.raises(ScopeViolation, match="protected runtime state"):
            runtime.scope_guard.check_path(target)

    audit_db = os.environ["JARVIS_AUDIT_DB"]
    checkpoint = f"{audit_db}.checkpoint"
    with pytest.raises(ScopeViolation, match="protected runtime state"):
        runtime.scope_guard.check_path(checkpoint)
    with pytest.raises(ScopeViolation, match="protected runtime state"):
        runtime.scope_guard.check_path(f"{checkpoint}.lock")


# ------------------------------------------------------------ the halt file

def test_present_halt_file_reports_halted(env):
    env.write_text("")
    report = Runtime().preflight()

    assert report["halted"] is True
    assert Runtime().kill_switch.status().halted is True


def test_absent_halt_file_with_enrollment_reports_armed(env):
    assert env.exists() is False
    assert Runtime().preflight()["halted"] is False


def test_unverified_restart_block_is_a_preflight_blocker(env, monkeypatch):
    runtime = nominal_preflight(env, monkeypatch, halted=False)
    (env.parent / "RESTART_BLOCK").mkdir()
    report = runtime.preflight()
    assert report["safety_binding"]["restart_block"] == "UNKNOWN"
    assert not report["go"]


def test_divergent_safety_override_refuses_without_opening_alternate(env, monkeypatch, tmp_path):
    alternate = tmp_path / "alternate.db"
    initial = Runtime()
    assert initial.kill_switch.status().running
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(alternate))
    diverted = Runtime()
    assert diverted.kill_switch.status().halted
    assert "differs" in diverted.preflight()["safety_binding"]["detail"]
    assert not alternate.exists()
    monkeypatch.setenv("JARVIS_SAFETY_DB", initial.kill_switch.db_path)
    assert diverted.kill_switch.status().halted
    from core.safety import HaltSource

    assert Runtime().kill_switch.status().sources == [HaltSource.PROCESS_LATCH]


@pytest.mark.parametrize("store", ["AUTONOMY", "AUDIT"])
def test_missing_binding_leaves_default_safety_store_untouched(env, monkeypatch, tmp_path, store):
    from core import safety_binding

    monkeypatch.delenv("JARVIS_SAFETY_DB")
    (env.parent / safety_binding.MANIFEST).unlink()
    db = tmp_path / "data" / "jarvis_safety.db"
    protected = [Path(f"{db}{suffix}") for suffix in ("", ".witness", *safety_binding.SIDECARS)]
    monkeypatch.setenv(f"JARVIS_{store}_DB", str(db))

    def inventory():
        return {path: (path.stat().st_ino, path.read_bytes()) if path.exists() else None
                for path in protected}

    before = inventory()

    def unexpected_open(*args, **kwargs):
        pytest.fail("SQLite opened despite the missing safety binding")

    monkeypatch.setattr("sqlite3.connect", unexpected_open)
    runtime = Runtime()
    report = runtime.preflight()
    assert not report["go"] and report["halted"]
    assert not report["safety_binding"]["verified"]
    assert any("safety binding unavailable at startup" in item for item in report["blockers"])
    assert runtime.autonomy is runtime.audit is None
    assert inventory() == before
    assert sorted(db.parent.iterdir()) == sorted(path for path, entry in before.items()
                                                 if entry is not None)
    for path in protected:
        with pytest.raises(ScopeViolation, match="protected runtime state"):
            runtime.scope_guard.check_path(str(path))


def test_unverifiable_store_identity_opens_no_store(env, monkeypatch):
    stat = os.stat
    bound_db = Path(os.environ["JARVIS_SAFETY_DB"])

    def unavailable_identity(path, *args, **kwargs):
        if path == str(bound_db):
            raise PermissionError("inaccessible store identity")
        return stat(path, *args, **kwargs)

    def unexpected_open(*args, **kwargs):
        pytest.fail("SQLite opened before store separation was verified")

    monkeypatch.setattr(os, "stat", unavailable_identity)
    monkeypatch.setattr("sqlite3.connect", unexpected_open)
    runtime = Runtime()
    report = runtime.preflight()
    assert not report["go"] and report["halted"]
    assert report["safety_binding"]["verified"]
    assert any("inaccessible store identity" in item for item in report["blockers"])
    assert runtime.autonomy is runtime.audit is None


def test_runtime_refuses_autonomy_alias_of_bound_safety_db(env, monkeypatch):
    runtime = Runtime()
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", runtime.kill_switch.db_path)
    with pytest.raises(ValueError, match="overlaps safety state"):
        Runtime()


def test_runtime_refuses_audit_sidecar_overlap_with_bound_db(env, monkeypatch, tmp_path):
    audit_path = tmp_path / "data" / "audit"
    db, _ = setup_enrollment(Path(f"{audit_path}-wal"), env, monkeypatch)
    monkeypatch.delenv("JARVIS_SAFETY_DB")
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(audit_path))
    with pytest.raises(ValueError, match="overlaps safety state"):
        Runtime()
    assert not audit_path.exists()


# ----------------------------------------------- the geteuid fix (62f478f)

def test_running_as_root_is_false_for_an_unprivileged_process(env, monkeypatch):
    """The check must report False and not raise, on any platform.

    `os.geteuid` is pinned to a non-zero uid rather than left to the ambient
    environment: asserting the real value would make this test a statement about
    who ran pytest, so a root-run CI would fail it for reasons that have nothing
    to do with `preflight()`. On Windows `raising=False` adds the attribute the
    platform does not have, which is exactly the branch under test.
    """
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    assert Runtime().preflight()["checks"]["running_as_root"] is False


def test_preflight_survives_a_platform_without_geteuid(env, monkeypatch):
    """Regression for 62f478f.

    `os.geteuid` does not exist on Windows CPython. Before the fix,
    `preflight()` raised AttributeError before producing any checks or
    blockers — a hard crash rather than a fail-closed report. Deleting the
    attribute reproduces that platform on any OS, so this pins the fix even on
    a POSIX-only CI runner that would otherwise never exercise it.
    """
    monkeypatch.delattr(os, "geteuid", raising=False)
    assert not hasattr(os, "geteuid")

    report = Runtime().preflight()      # must not raise

    assert report["checks"]["running_as_root"] is False
    assert report["go"] is False
    assert not any("running as root" in b for b in report["blockers"])


def test_running_as_root_is_a_blocker_when_true(env, monkeypatch):
    """The inverse: if this process were root, every permission control is void."""
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)

    report = Runtime().preflight()

    assert report["checks"]["running_as_root"] is True
    assert any("running as root" in b for b in report["blockers"])
    assert report["go"] is False


# --------------------------------------------------------------- the CLI

def test_preflight_cli_exits_non_zero_when_blocked(env, capsys):
    assert main(["preflight"]) == 1
    assert "Do not start the daemon" in capsys.readouterr().out


def test_preflight_cli_pass_describes_checked_paths(env, monkeypatch, capsys):
    # Use the existing nominal gate fixture; this is CLI evidence, not evidence
    # of Linux ownership or permission denial on the development machine.
    runtime = nominal_preflight(env, monkeypatch, halted=False)
    report = runtime.preflight()
    assert report["go"] is True
    assert report["blockers"] == []
    monkeypatch.setattr("core.bootstrap.Runtime", lambda: runtime)

    assert main(["preflight"]) == 0
    out = capsys.readouterr().out
    assert "Preflight passed. All known protected paths passed writability checks." in out
    assert "Controls are OS-enforced." not in out


def test_preflight_cli_does_not_pass_when_data_is_not_writable(
    env, monkeypatch, capsys
):
    runtime = nominal_preflight(env, monkeypatch, halted=False, data_writable=False)
    monkeypatch.setattr("core.bootstrap.Runtime", lambda: runtime)

    assert main(["preflight"]) == 1
    out = capsys.readouterr().out
    assert "[FAIL] data_writable = False" in out
    assert f"data not writable: {runtime.data}" in out
    assert "Preflight passed." not in out


def test_status_cli_reports_halt_and_autonomy(env, capsys):
    env.write_text("")
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "halted:   True" in out
    assert "autonomy: OBSERVE" in out
    assert "'intact': True" in out


def test_preflight_fails_closed_when_runtime_cannot_be_constructed(
    env, tmp_path, monkeypatch, capsys
):
    """A missing data directory (or any other Runtime-construction error --
    e.g. an unwritable database path, a permission failure) previously
    propagated as an unhandled sqlite3.OperationalError traceback out of
    `python -m core.bootstrap preflight`, instead of reporting the same
    go=False/halted verdict every other H0 gate reports on a read/permission
    failure. Reproduces the real failure mode: JARVIS_HOME points at a
    directory tree that was never created."""
    missing_home = tmp_path / "never-created"
    monkeypatch.setenv("JARVIS_HOME", str(missing_home))
    monkeypatch.setenv("JARVIS_APP", str(missing_home / "app"))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(missing_home / "app" / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(missing_home / "data"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(missing_home / "data" / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(missing_home / "data" / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")

    assert main(["preflight"]) == 1
    out = capsys.readouterr().out
    assert "halted:   True" in out
    assert "could not construct Runtime" in out
    assert "Do not start the daemon" in out


def test_status_fails_closed_when_runtime_cannot_be_constructed(monkeypatch, capsys):
    def _raise():
        raise RuntimeError("simulated construction failure")

    monkeypatch.setattr("core.bootstrap.Runtime", _raise)

    assert main(["status"]) == 1
    out = capsys.readouterr().out
    assert "halted:   True" in out
    assert "could not construct Runtime: RuntimeError: simulated construction failure" in out


def test_default_safety_and_autonomy_databases_are_distinct(env, monkeypatch):
    monkeypatch.delenv("JARVIS_SAFETY_DB", raising=False)
    monkeypatch.delenv("JARVIS_AUTONOMY_DB", raising=False)
    runtime = Runtime()
    try:
        assert runtime.kill_switch.db_path == os.path.join(runtime.data, "jarvis_safety.db")
        assert runtime.autonomy.db_path == os.path.join(runtime.data, "jarvis_autonomy.db")
        assert runtime.kill_switch.db_path != runtime.autonomy.db_path
    finally:
        runtime.audit.conn.close()


def test_autonomy_dial_class_default_differs_from_kill_switch_default():
    # F-088: AutonomyDial's own class-level default must not silently share
    # KillSwitch's database file for callers that bypass Runtime.
    import inspect

    from core.autonomy import AutonomyDial
    from core.safety import KillSwitch

    dial_default = inspect.signature(AutonomyDial.__init__).parameters["db_path"].default
    ks_default = inspect.signature(KillSwitch.__init__).parameters["db_path"].default
    assert dial_default == "jarvis_autonomy.db"
    assert dial_default != ks_default


# ======================================================================
# F-109: blank JARVIS_AUDIT_DB is refused before any Runtime resource.
# Design: wave3-2026-12-04/W-f109-g0-1204-r7 (four-file candidate B).
# ======================================================================

import io
import json
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import core.bootstrap as bootstrap_mod
from core import f108_supervision as f108
from core import f108_worker
from core import reconciliation_sweep
from core import route_entrypoint
from core.bootstrap import AuditConfigurationError
from security.protected_state_registry import audit_checkpoint_paths

ENGINE_ROOT = Path(__file__).resolve().parents[1]
BLANK_VALUES = ["", " ", "\t", " \t\n "]
BLANK_MESSAGE = "JARVIS_AUDIT_DB must be nonblank"
BLANK_PREFLIGHT = {"go": False, "code": "AUDIT_DB_BLANK", "blockers": [BLANK_MESSAGE]}
ROUTE_BLANK = {"preflight": BLANK_PREFLIGHT, "dispatched": False}
SWEEP_BLANK = {"preflight": BLANK_PREFLIGHT, "swept": False}
BOOTSTRAP_BLANK_LINE = "STARTUP BLOCKED [AUDIT_DB_BLANK]: JARVIS_AUDIT_DB must be nonblank"
RESOURCE_NAMES = ("ExecutableBinding", "KillSwitch", "AutonomyDial", "ScopeGuard",
                  "AuditLog", "BlastRadius", "RecoveryAuthorizer")
PASSING_PREFLIGHT = {"go": True, "checks": {}, "blockers": []}
# B6 merge port: the env fixture enrolls a disposable safety store before the
# test body runs, so JARVIS_DATA starts with exactly these two files (and the
# HALT directory holds the fixture's manifest). The F-109 "nothing created"
# checks assert exactly this set plus an unchanged full inventory.
ENROLLMENT_FILES = ["jarvis_safety.db", "jarvis_safety.db.witness"]


def _state_inventory():
    """Every entry under JARVIS_DATA and the HALT directory (safety DB,
    witness, manifest, audit DB, sidecars) with its type, size and mtime."""
    inventory = {}
    for root in (Path(os.environ["JARVIS_DATA"]), Path(os.environ["JARVIS_HALT_FILE"]).parent):
        for path in sorted(root.rglob("*")):
            info = path.stat()
            inventory[str(path)] = (path.is_dir(), info.st_size, info.st_mtime_ns)
    return inventory


def _assert_nothing_created(data, before):
    assert sorted(p.name for p in data.iterdir()) == ENROLLMENT_FILES
    assert _state_inventory() == before


@pytest.fixture
def events(monkeypatch):
    """Ordered record of every Runtime attempt, resource constructor, SQLite
    open, preflight, validator call, attempt-store access and dispatch."""
    log = []

    original_init = bootstrap_mod.Runtime.__init__

    def init(self):
        log.append("runtime_attempt")
        original_init(self)

    monkeypatch.setattr(bootstrap_mod.Runtime, "__init__", init)

    for name in RESOURCE_NAMES:
        real = getattr(bootstrap_mod, name)

        def make(real=real, name=name):
            def spy(*args, **kwargs):
                log.append(name)
                return real(*args, **kwargs)
            return spy

        monkeypatch.setattr(bootstrap_mod, name, make())

    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        log.append("sqlite")
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)

    def wrap(module, attr, label):
        real = getattr(module, attr)

        def spy(*args, **kwargs):
            log.append(label)
            return real(*args, **kwargs)

        monkeypatch.setattr(module, attr, spy)

    wrap(route_entrypoint, "_validate_executable_payload", "validate")
    wrap(f108, "_connect", "store_connect")
    wrap(f108, "admit", "store_admit")
    wrap(f108, "initialize_store", "store_init")
    wrap(route_entrypoint, "run_one_step", "dispatch")
    wrap(route_entrypoint, "build_dispatcher", "dispatch")
    return log


def controlled_preflight(monkeypatch, log, report=PASSING_PREFLIGHT):
    def preflight(self):
        log.append("preflight")
        return dict(report)

    monkeypatch.setattr(bootstrap_mod.Runtime, "preflight", preflight)


RESOURCE_EVENTS = set(RESOURCE_NAMES) | {"sqlite"}
DOWNSTREAM = {"preflight", "validate", "store_connect", "store_admit", "store_init", "dispatch"}


def run_route(monkeypatch, capsys, raw):
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    rc = route_entrypoint.main()
    out = capsys.readouterr().out
    return rc, out


def assert_route_blank(rc, out, log):
    assert rc == 2
    assert out.count("\n") == 1
    parsed = json.loads(out)
    assert parsed == ROUTE_BLANK
    assert list(parsed) == ["preflight", "dispatched"]
    assert list(parsed["preflight"]) == ["go", "code", "blockers"]
    assert "halted" not in out and "attempt_id" not in out
    assert log == ["runtime_attempt"]


# ------------------------------------------------- direct Runtime contract

@pytest.mark.parametrize("blank", BLANK_VALUES)
def test_f109_blank_audit_db_refused_before_any_resource(blank, env, events, monkeypatch,
                                                         tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    data = Path(os.environ["JARVIS_DATA"])
    monkeypatch.setenv("JARVIS_AUDIT_DB", blank)
    before = _state_inventory()

    with pytest.raises(AuditConfigurationError) as caught:
        Runtime()

    assert caught.value.code == "AUDIT_DB_BLANK"
    assert str(caught.value) == BLANK_MESSAGE
    assert events == ["runtime_attempt"]
    assert list(cwd.iterdir()) == []
    _assert_nothing_created(data, before)


class _Recorder:
    def __init__(self):
        self.calls = []

    def factory(self, name):
        def build(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return SimpleNamespace(name=name)
        return build


def _construct_with_fakes(monkeypatch):
    # B6 merge port: Runtime now reads the bound switch (bound_paths,
    # binding_report, status) before opening stores, so KillSwitch is
    # recorded and then constructed for real against the fixture's
    # enrollment; every other resource stays a recorded fake.
    recorder = _Recorder()
    real_kill_switch = bootstrap_mod.KillSwitch
    for name in RESOURCE_NAMES:
        monkeypatch.setattr(bootstrap_mod, name, recorder.factory(name))

    def kill_switch(*args, **kwargs):
        recorder.calls.append(("KillSwitch", args, kwargs))
        return real_kill_switch(*args, **kwargs)

    monkeypatch.setattr(bootstrap_mod, "KillSwitch", kill_switch)
    Runtime()
    return recorder


def _audit_and_inventory(recorder):
    audit = [kw["db_path"] for name, _, kw in recorder.calls if name == "AuditLog"]
    inventory = [kw["forbidden_absolute"] for name, _, kw in recorder.calls
                 if name == "ScopeGuard"]
    return audit, inventory


def test_f109_absent_audit_db_uses_data_derived_default(env, monkeypatch):
    monkeypatch.delenv("JARVIS_AUDIT_DB")
    recorder = _construct_with_fakes(monkeypatch)
    expected = os.path.join(os.environ["JARVIS_DATA"], "jarvis_audit.db")
    audit, inventory = _audit_and_inventory(recorder)
    assert audit == [expected]
    assert expected in inventory[0]
    for path in audit_checkpoint_paths(expected):
        assert path in inventory[0]


@pytest.mark.parametrize("spelling", ["absolute", "interior_space"])
def test_f109_accepted_audit_db_reaches_auditlog_and_inventory_verbatim(
        spelling, env, monkeypatch, tmp_path):
    # F-109 addendum A1: the r7 outer_whitespace spelling is now refused
    # (see test_f109_a1_refused_* below); interior spaces stay verbatim.
    value = str(tmp_path / "override" / "audit.db")
    if spelling == "interior_space":
        value = str(tmp_path / "dir with space" / "a.db")
    monkeypatch.setenv("JARVIS_AUDIT_DB", value)
    recorder = _construct_with_fakes(monkeypatch)
    audit, inventory = _audit_and_inventory(recorder)
    assert audit == [value]
    assert value in inventory[0]
    for path in audit_checkpoint_paths(value):
        assert path in inventory[0]
    # constructor order after the guard: B6 opens the autonomy and audit
    # stores only after the safety binding and store separation are verified
    # (after ScopeGuard), so AutonomyDial moved behind ScopeGuard.
    assert [name for name, _, _ in recorder.calls] == [
        "ExecutableBinding", "ExecutableBinding", "KillSwitch", "ScopeGuard",
        "AutonomyDial", "AuditLog", "BlastRadius", "RecoveryAuthorizer"]


_CHILD_PROBE = r"""
import json, os, sqlite3, sys
sys.path.insert(0, sys.argv[1])
import core.bootstrap as b
calls = []
def refuse(name):
    def spy(*a, **k):
        calls.append(name)
        raise AssertionError("constructed " + name)
    return spy
for name in %r:
    setattr(b, name, refuse(name))
sqlite3.connect = refuse("sqlite")
result = {"env": os.environ.get("JARVIS_AUDIT_DB"), "cwd": os.getcwd()}
try:
    b.Runtime()
    result["exc"] = None
except b.AuditConfigurationError as exc:
    result.update(exc=type(exc).__name__, code=exc.code, message=str(exc))
result["calls"] = calls
print(json.dumps(result))
""" % (RESOURCE_NAMES,)


def _child_env(**overrides):
    child = dict(os.environ)
    child.update(overrides)
    # Keep any caller PYTHONPATH (the CQ-11 proof supplies pytest only that way), as d9d8215 does.
    extra = os.environ.get("PYTHONPATH")
    child["PYTHONPATH"] = os.pathsep.join([str(ENGINE_ROOT)] + ([extra] if extra else []))
    return child


@pytest.mark.parametrize("layout", ["shared_cwd", "separate_cwds"])
def test_f109_blank_refusal_in_fresh_children_with_spies(layout, env, tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text(_CHILD_PROBE, encoding="utf-8")
    data = Path(os.environ["JARVIS_DATA"])
    before = _state_inventory()
    cwds = []
    for i, blank in enumerate(BLANK_VALUES):
        cwd = tmp_path / ("cwd-shared" if layout == "shared_cwd" else f"cwd-{i}")
        cwd.mkdir(exist_ok=True)
        cwds.append(cwd)
        proc = subprocess.run(
            [sys.executable, str(probe), str(ENGINE_ROOT)], cwd=cwd,
            env=_child_env(JARVIS_AUDIT_DB=blank), capture_output=True, text=True,
            timeout=120)
        assert proc.returncode == 0, proc.stderr
        result = json.loads(proc.stdout)
        assert result["env"] == blank
        assert os.path.normcase(result["cwd"]) == os.path.normcase(str(cwd))
        assert result["exc"] == "AuditConfigurationError"
        assert result["code"] == "AUDIT_DB_BLANK"
        assert result["message"] == BLANK_MESSAGE
        assert result["calls"] == []
    for cwd in set(cwds):
        assert list(cwd.iterdir()) == []
    _assert_nothing_created(data, before)


# ------------------------------------------------------ bootstrap CLI

@pytest.mark.parametrize("cmd", ["preflight", "status"])
@pytest.mark.parametrize("blank", BLANK_VALUES)
def test_f109_bootstrap_cli_typed_diagnostic(cmd, blank, env, events, monkeypatch, capsys):
    monkeypatch.setenv("JARVIS_AUDIT_DB", blank)
    assert main([cmd]) == 1
    out = capsys.readouterr().out
    assert out == BOOTSTRAP_BLANK_LINE + "\n"
    assert "halted" not in out and "Preflight passed" not in out
    assert events == ["runtime_attempt"]


def test_f109_bootstrap_module_subprocess_typed_diagnostic(env, tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "core.bootstrap", "preflight"], cwd=tmp_path,
        env=_child_env(JARVIS_AUDIT_DB=""), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1
    assert proc.stdout == BOOTSTRAP_BLANK_LINE + "\n"


@pytest.mark.parametrize("variable", ["JARVIS_BLAST_WIDTH", "JARVIS_BLAST_TOTAL"])
def test_f109_invalid_blast_settings_configured_vs_blank(variable, env, events, monkeypatch,
                                                         capsys):
    monkeypatch.setenv(variable, "not-a-number")
    # configured audit: earlier resources are built, then ValueError
    with pytest.raises(ValueError):
        Runtime()
    assert {"KillSwitch", "AutonomyDial", "ScopeGuard", "AuditLog"} <= set(events)
    assert main(["preflight"]) == 1
    out = capsys.readouterr().out
    assert "could not construct Runtime: ValueError" in out
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"mission_id": "m", "step": {"action": "fake"}})))
    with pytest.raises(ValueError):
        route_entrypoint.main()
    with pytest.raises(ValueError):
        reconciliation_sweep.main()
    capsys.readouterr()

    # blank audit: the guard wins before every resource constructor
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    events.clear()
    with pytest.raises(AuditConfigurationError):
        Runtime()
    assert main(["preflight"]) == 1
    assert capsys.readouterr().out == BOOTSTRAP_BLANK_LINE + "\n"
    events.clear()
    rc, out = run_route(monkeypatch, capsys,
                        json.dumps({"mission_id": "m", "step": {"action": "fake"}}))
    assert_route_blank(rc, out, events)
    events.clear()
    assert reconciliation_sweep.main() == 2
    assert json.loads(capsys.readouterr().out) == SWEEP_BLANK
    assert events == ["runtime_attempt"]


# --------------------------------------------- route parent: early cases

_BASE = {"mission_id": "m", "step": {"step_id": "s1", "action": "fake"}}


def _raw(extra):
    payload = dict(_BASE)
    payload.update(extra)
    return json.dumps(payload)


_EARLY_EXIT_CASES = [
    ('{"mission_id": "m", "step": ', 3, "malformed"),
    ("[1, 2]", 3, "shape"),
    ('{"step": {}}', 3, "shape"),
    ('{"mission_id": "m"}', 3, "shape"),
] + [
    ('{"mission_id": "m", "step": {}, "dispatcher": {"timeout_seconds": %s}}' % t, 2, "timeout")
    for t in ("null", "[]", "{}", '"abc"', "-1", "0", "86400", "1e6", "NaN", "Infinity",
              "-Infinity", "1e309", '"' + "9" * 401 + '"')
] + [
    ('{"mission_id": "m", "step": {}, "dispatcher": {"timeout_seconds": -1}, "recovery": []}',
     2, "timeout"),
]


@pytest.mark.parametrize("audit", ["configured", "blank"])
@pytest.mark.parametrize("raw,code,kind", _EARLY_EXIT_CASES)
def test_f109_early_route_cases_identical_and_effect_free(audit, raw, code, kind, env, events,
                                                          monkeypatch, capsys):
    if audit == "blank":
        monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    rc, out = run_route(monkeypatch, capsys, raw)
    assert rc == code
    parsed = json.loads(out)
    if kind == "malformed":
        assert parsed["error"].startswith("malformed JSON payload: ")
    elif kind == "shape":
        assert parsed == {"error": "payload must be an object including 'mission_id' and 'step'"}
    else:
        assert parsed == {"status": "refused", "dispatched": False,
                          "reason": "invalid dispatcher timeout"}
    assert events == []


_ESCAPING_CASES = [
    ('{"mission_id": "m", "step": {}, "dispatcher": {"timeout_seconds": %s}}' % ("1" + "0" * 400),
     OverflowError),
    ('{"mission_id": "m", "step": {}, "index": %s}' % ("9" * (sys.get_int_max_str_digits() + 1)),
     ValueError),
    ('{"mission_id": "m", "step": {}, "dispatcher": "x"}', AttributeError),
    ('{"mission_id": "m", "step": {}, "dispatcher": [1]}', AttributeError),
]


@pytest.mark.parametrize("audit", ["configured", "blank"])
@pytest.mark.parametrize("raw,exc_type", _ESCAPING_CASES)
def test_f109_escaping_early_exceptions_identical(audit, raw, exc_type, env, events,
                                                  monkeypatch, capsys):
    assert sys.get_int_max_str_digits() >= 401  # recorded interpreter setting
    if audit == "blank":
        monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
    with pytest.raises(exc_type) as caught:
        route_entrypoint.main()
    assert type(caught.value) is exc_type
    assert capsys.readouterr().out == ""
    assert events == []


@pytest.mark.parametrize("audit", ["configured", "blank"])
@pytest.mark.parametrize("raw,exc_type", _ESCAPING_CASES[:3])
def test_f109_escaping_early_exceptions_module_subprocess(audit, raw, exc_type, env, tmp_path):
    overrides = {"JARVIS_AUDIT_DB": ""} if audit == "blank" else {}
    proc = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"], cwd=tmp_path, input=raw,
        env=_child_env(**overrides), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 1
    assert proc.stdout == ""
    assert "Traceback" in proc.stderr and exc_type.__name__ in proc.stderr


_COMPAT_CONTROLS = [{}, {"dispatcher": None}, {"dispatcher": {}},
                    {"dispatcher": {"timeout_seconds": True}},
                    {"dispatcher": {"timeout_seconds": "0.25"}}]


@pytest.mark.parametrize("extra", _COMPAT_CONTROLS)
def test_f109_compat_controls_blank_reaches_guard(extra, env, events, monkeypatch, capsys):
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    rc, out = run_route(monkeypatch, capsys, _raw(extra))
    assert_route_blank(rc, out, events)


@pytest.mark.parametrize("extra", _COMPAT_CONTROLS)
def test_f109_compat_controls_configured_reach_store_boundary(extra, env, events, monkeypatch,
                                                              capsys):
    controlled_preflight(monkeypatch, events)
    rc, out = run_route(monkeypatch, capsys, _raw(extra))
    # No attempt store was initialized in scratch data: mode=rw refuses to
    # create one, so the parent reports uncertainty with nothing admitted.
    assert rc == 9
    parsed = json.loads(out)
    assert parsed["status"] == "uncertain" and parsed["attempt_id"] == "unallocated"
    assert parsed["reason"] == "attempt evidence unavailable: OperationalError"
    order = [e for e in events if e not in RESOURCE_EVENTS]
    assert order == ["runtime_attempt", "preflight", "validate", "store_connect"]
    assert not (Path(os.environ["JARVIS_DATA"]) / f108.DB_NAME).exists()


# ------------------------------------- route parent: same-input pairs

_CONTAINER = "INVALID_EXECUTABLE_CONFIG_CONTAINER"
_FORBIDDEN = "EXECUTABLE_OVERRIDE_FORBIDDEN"
_PAIRS = [
    ({"recovery": [], "dispatcher": {"timeout_seconds": 1.0}}, _CONTAINER, ["recovery"]),
    ({"dispatcher": []}, _CONTAINER, ["dispatcher"]),
    ({"dispatcher": False}, _CONTAINER, ["dispatcher"]),
    ({"dispatcher": 0}, _CONTAINER, ["dispatcher"]),
    ({"dispatcher": ""}, _CONTAINER, ["dispatcher"]),
    ({"dispatcher": {"codex_bin": "x"}}, _FORBIDDEN, ["dispatcher.codex_bin"]),
    ({"dispatcher": {"codex_bin": None}}, _FORBIDDEN, ["dispatcher.codex_bin"]),
    ({"recovery": {"systemctl_bin": "x"}}, _FORBIDDEN, ["recovery.systemctl_bin"]),
    ({"recovery": {"systemctl_bin": None}}, _FORBIDDEN, ["recovery.systemctl_bin"]),
    ({"dispatcher": {"codex_bin": "x"}, "recovery": {"systemctl_bin": "y"}}, _FORBIDDEN,
     ["dispatcher.codex_bin", "recovery.systemctl_bin"]),
    ({"dispatcher": {"codex_bin": None}, "recovery": {"systemctl_bin": None}}, _FORBIDDEN,
     ["dispatcher.codex_bin", "recovery.systemctl_bin"]),
    ({"dispatcher": False, "recovery": []}, _CONTAINER, ["dispatcher", "recovery"]),
    ({"recovery": [], "dispatcher": {"codex_bin": "x", "timeout_seconds": 1.0}}, _CONTAINER,
     ["recovery"]),
    ({"dispatcher": False, "recovery": {"systemctl_bin": "x"}}, _CONTAINER, ["dispatcher"]),
]


@pytest.mark.parametrize("extra,code,fields", _PAIRS)
def test_f109_same_payload_configured_vs_blank(extra, code, fields, env, events, monkeypatch,
                                               capsys):
    raw = _raw(extra)
    controlled_preflight(monkeypatch, events)

    rc, out = run_route(monkeypatch, capsys, raw)
    assert rc == 3
    assert out.strip() == json.dumps({"error": {"code": code, "fields": fields},
                                      "dispatched": False}, separators=(",", ":"))
    order = [e for e in events if e not in RESOURCE_EVENTS]
    assert order == ["runtime_attempt", "preflight", "validate"]

    events.clear()
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    rc, out = run_route(monkeypatch, capsys, raw)
    assert_route_blank(rc, out, events)


def test_f109_configured_preflight_refusal_stops_before_validation(env, events, monkeypatch,
                                                                   capsys):
    controlled_preflight(monkeypatch, events,
                         {"go": False, "checks": {}, "blockers": ["control"]})
    rc, out = run_route(monkeypatch, capsys, _raw({"recovery": []}))
    assert rc == 2
    assert json.loads(out)["preflight"]["blockers"] == ["control"]
    assert [e for e in events if e not in RESOURCE_EVENTS] == ["runtime_attempt", "preflight"]


# --------------------------------- sibling boundary: parent int(index)

def test_f109_parent_index_conversion_boundary_preserved(env, events, monkeypatch, capsys):
    data = os.environ["JARVIS_DATA"]
    f108.initialize_store(data)
    controlled_preflight(monkeypatch, events)

    rc, out = run_route(monkeypatch, capsys, _raw({"index": "abc"}))
    assert rc == 9
    parsed = json.loads(out)
    assert parsed["attempt_id"] == "unallocated"
    assert parsed["reason"] == "attempt evidence unavailable: ValueError"
    for bad, exc_type in (("null", TypeError), ("1e309", OverflowError)):
        raw = '{"mission_id": "m", "step": {"action": "fake"}, "index": %s}' % bad
        monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
        with pytest.raises(exc_type):
            route_entrypoint.main()
    with closing_connect(Path(data) / f108.DB_NAME) as conn:
        assert conn.execute("SELECT count(*) FROM attempts").fetchone() == (0,)
    assert not (Path(data) / "f108_secrets").exists() or not any(
        (Path(data) / "f108_secrets").iterdir())

    events.clear()
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    rc, out = run_route(monkeypatch, capsys, _raw({"index": "abc"}))
    assert_route_blank(rc, out, events)


def closing_connect(path):
    from contextlib import closing
    return closing(sqlite3.connect(path))


# ------------------------------------------------------- sweep CLI

def test_f109_sweep_cli_blank_refusal(env, events, monkeypatch, capsys):
    for attr in ("run_one_sweep", "_open_campaign_state_with_retry",
                 "RecoveryReservationStore", "write_heartbeat"):
        real = getattr(reconciliation_sweep, attr)

        def make(attr=attr, real=real):
            def spy(*a, **k):
                events.append(attr)
                return real(*a, **k)
            return spy

        monkeypatch.setattr(reconciliation_sweep, attr, make())
    monkeypatch.setenv("JARVIS_AUDIT_DB", " ")
    before = _state_inventory()

    assert reconciliation_sweep.main() == 2
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert json.loads(out) == SWEEP_BLANK
    assert "halted" not in out
    assert events == ["runtime_attempt"]
    _assert_nothing_created(Path(os.environ["JARVIS_DATA"]), before)


def test_f109_sweep_and_route_module_subprocess_blank(env, tmp_path):
    before = _state_inventory()
    sweep = subprocess.run(
        [sys.executable, "-m", "core.reconciliation_sweep"], cwd=tmp_path,
        env=_child_env(JARVIS_AUDIT_DB=""), capture_output=True, text=True, timeout=120)
    assert sweep.returncode == 2
    assert json.loads(sweep.stdout) == SWEEP_BLANK
    route = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"], cwd=tmp_path, input=_raw({}),
        env=_child_env(JARVIS_AUDIT_DB="\t"), capture_output=True, text=True, timeout=120)
    assert route.returncode == 2
    assert json.loads(route.stdout) == ROUTE_BLANK
    _assert_nothing_created(Path(os.environ["JARVIS_DATA"]), before)


# ------------------------------------ supplied Runtime keeps its binding

def test_f109_supplied_runtime_keeps_bindings_and_normal_preflight(env, monkeypatch):
    rt = Runtime()
    audit_path = rt.audit.db_path
    calls = []
    refusal = {"go": False, "checks": {}, "blockers": ["control"]}
    # F-094 / P1: route and supervise use the default profile; only the
    # sweep passes its literal role.
    monkeypatch.setattr(rt, "preflight", lambda **kw: calls.append(kw) or dict(refusal))
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")

    payload = {"mission_id": "m", "step": {"action": "fake"}}
    assert f108.supervise(payload, rt) == {"preflight": refusal, "dispatched": False}
    assert route_entrypoint.run_one_step(payload, rt) == {"preflight": refusal,
                                                          "dispatched": False}
    assert reconciliation_sweep.run_one_sweep(rt) == {"preflight": refusal, "swept": False}
    assert calls == [{}, {}, {"role": "reconciliation_sweep"}]
    assert rt.audit.db_path == audit_path


# ------------------------- released worker: both publication orderings

@pytest.mark.skipif(
    sys.platform == "win32",
    reason="F-115 R4: Windows never releases a worker by design; "
           "gated on Linux (owner decision 2026-12-09)",
)
@pytest.mark.parametrize("ordering", ["publication_first", "deadline_first"])
def test_f109_released_worker_blank_audit_orderings(ordering, env, monkeypatch, capsys):
    # AUD-1211-038 (TEST-ONLY determinism). The parent runs in a thread and the
    # worker in this thread, so both read one F-115 high-water latch. With the
    # real clock and a 2.1 s civil deadline this test raced twice on a slow
    # host: (1) the deadline could elapse before the worker was released
    # (worker rc 2), and (2) a sample taken by one thread and observed after
    # the other thread's later sample closed the latch for good. Both orderings
    # need the parent deadline to pass, so the boot clock is a test-controlled
    # fake tick: frozen until the test advances it past the deadline. The civil
    # deadline is wide (60 s) and is never the one that fires.
    from core import f108_clock
    monkeypatch.setattr(f108_clock, "_PROCESS_LATCH", f108_clock._Latch())
    ticks = [10**12]
    clock = f108_clock.FakeClock(tick=lambda: ticks[0])

    def pass_boot_deadline():
        ticks[0] += f108_clock.MAX_DURATION_TICKS[f108_clock.FAKE_ID] + 1

    monkeypatch.setattr(f108, "ROUTE_OVERHEAD_SECONDS", 0.05)
    monkeypatch.setattr(f108, "CLEANUP_GRACE_SECONDS", 0.05)
    rt = Runtime()  # valid parent configuration
    monkeypatch.setattr(rt, "preflight", lambda: dict(PASSING_PREFLIGHT))
    f108.initialize_store(rt.data)
    db = Path(rt.data) / f108.DB_NAME
    payload = {"mission_id": "test-mission", "index": 0,
               "step": {"step_id": "s1", "action": "fake"},
               "dispatcher": {"timeout_seconds": 60.0}}
    monkeypatch.setattr("core.bootstrap.Runtime", lambda: rt)

    route_rc = []
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))

    def run_parent():
        with f108_clock.seam(clock):
            route_rc.append(route_entrypoint.main())

    parent = threading.Thread(target=run_parent, daemon=True)
    parent.start()

    def observe():
        with closing_connect(db) as conn:
            return conn.execute(
                "SELECT intent_key,attempt_id,request_digest,request_json,state,"
                "result_json,containment FROM attempts").fetchall()

    give_up = time.monotonic() + 60
    while not observe():
        assert time.monotonic() < give_up
        time.sleep(0.005)
    intent, attempt_id, digest, request, state, _, _ = observe()[0]
    assert state == "requested"
    with closing_connect(db) as conn:  # stand-in for the launcher release
        conn.execute("UPDATE attempts SET state='go' WHERE attempt_id=?", (attempt_id,))
        conn.commit()

    # Only the released worker sees the blank audit value.
    monkeypatch.setenv("JARVIS_AUDIT_DB", "")
    worker_events = []
    real_runtime_cls = route_entrypoint.Runtime
    for name in RESOURCE_NAMES:
        monkeypatch.setattr(bootstrap_mod, name,
                            lambda *a, _n=name, **k: worker_events.append(_n))
    monkeypatch.setattr(route_entrypoint, "build_dispatcher",
                        lambda *a, **k: worker_events.append("dispatch"))
    assert real_runtime_cls is not bootstrap_mod.Runtime  # worker builds a fresh one

    if ordering == "deadline_first":
        real_key_path = f108_worker._key_path

        def paused_key_path(*args):
            # Pause after the typed refusal and before publication until the
            # real parent deadline commit is visible from a separate connection.
            pass_boot_deadline()
            stop = time.monotonic() + 60
            while observe()[0][4] != "uncertain":
                assert time.monotonic() < stop
                time.sleep(0.005)
            return real_key_path(*args)

        monkeypatch.setattr(f108_worker, "_key_path", paused_key_path)

    worker_rc = f108_worker.work(rt.data, attempt_id, clock=clock)
    if ordering == "publication_first":
        # The worker has published; only now does the parent deadline pass.
        assert observe()[0][4] == "go" and observe()[0][5] is not None
        pass_boot_deadline()
    parent.join(60)
    assert not parent.is_alive()
    out = capsys.readouterr().out
    route_result = json.loads(out.strip().splitlines()[-1])

    rows = observe()
    assert len(rows) == 1
    row = rows[0]
    assert (row[0], row[1], row[2], row[3]) == (intent, attempt_id, digest, request)
    assert row[4] == "uncertain"
    assert worker_events == []
    if ordering == "publication_first":
        assert worker_rc == 0
        record = f108.verify_result(f108._key_path(rt.data, attempt_id).read_bytes(),
                                    row[5], attempt_id, digest)
        assert record["status"] == "uncertain"
        assert record["result"]["reason"] == "worker exception: AuditConfigurationError"
    else:
        assert worker_rc == 9
        assert row[5] is None
        assert row[6] == "unverified"

    assert route_rc == [9]
    assert route_result["status"] == "uncertain"
    assert route_result["reason"] == "route deadline elapsed"
    assert route_result["dispatched"] == "unknown"
    assert route_result["attempt_id"] == attempt_id

    # Same-intent escalation against the original attempt; no fresh row.
    again = f108.supervise(payload, rt)
    assert again["status"] == "escalated" and again["attempt_id"] == attempt_id
    assert len(observe()) == 1


# ======================================================================
# F-109 addendum A1: JARVIS_AUDIT_DB must be an absolute path.
# Design: wave5-2026-12-07/W-f109-addendum-abspath-1208-r1a (owner APPROVE
# 2026-12-08). Supersedes r7's outer-whitespace-accepted-verbatim control.
# ======================================================================

import ntpath
import posixpath

IS_WINDOWS = os.name == "nt"
MEMORY_MESSAGE = ("JARVIS_AUDIT_DB must be a filesystem path, not ':memory:' or a "
                  "'file:' URI")
NOT_ABSOLUTE_MESSAGE = ("JARVIS_AUDIT_DB must be an absolute path with no leading or "
                        "trailing whitespace")
A1_MESSAGES = {"AUDIT_DB_BLANK": BLANK_MESSAGE,
               "AUDIT_DB_MEMORY_OR_URI": MEMORY_MESSAGE,
               "AUDIT_DB_NOT_ABSOLUTE": NOT_ABSOLUTE_MESSAGE}

# (template, code). "<abs>" is an absolute path under tmp_path.
A1_REFUSED_BOTH = [
    ("\u00a0", "AUDIT_DB_BLANK"),
    ("\u3000", "AUDIT_DB_BLANK"),
    ("\x1c", "AUDIT_DB_BLANK"),
    ("\n", "AUDIT_DB_BLANK"),
    (":memory:", "AUDIT_DB_MEMORY_OR_URI"),
    (":MEMORY:", "AUDIT_DB_MEMORY_OR_URI"),
    ("FILE:x", "AUDIT_DB_MEMORY_OR_URI"),
    ("file:/abs", "AUDIT_DB_MEMORY_OR_URI"),
    (" file:x", "AUDIT_DB_MEMORY_OR_URI"),
    ("rel.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("rel_audit.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("./a.db", "AUDIT_DB_NOT_ABSOLUTE"),
    (".", "AUDIT_DB_NOT_ABSOLUTE"),
    ("./", "AUDIT_DB_NOT_ABSOLUTE"),
    ("nul", "AUDIT_DB_NOT_ABSOLUTE"),
    ("NUL", "AUDIT_DB_NOT_ABSOLUTE"),
    ("NUL.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("CON", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\u200b", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\ufeff", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\ufeff<abs>", "AUDIT_DB_NOT_ABSOLUTE"),
    (" <abs>", "AUDIT_DB_NOT_ABSOLUTE"),
    ("<abs>\t ", "AUDIT_DB_NOT_ABSOLUTE"),
    ("<abs> ", "AUDIT_DB_NOT_ABSOLUTE"),
]
A1_REFUSED_WINDOWS = [
    ("C:rel.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\\rooted.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("/srv/x.db", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\\\\server", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\\\\?\\<abs>", "AUDIT_DB_NOT_ABSOLUTE"),
    ("\\\\.\\NUL", "AUDIT_DB_NOT_ABSOLUTE"),
    ("//./NUL", "AUDIT_DB_NOT_ABSOLUTE"),
]
A1_REFUSED = ([pytest.param(t, c, id=repr(t)) for t, c in A1_REFUSED_BOTH]
              + [pytest.param(t, c, id="win:" + repr(t),
                              marks=pytest.mark.skipif(not IS_WINDOWS,
                                                       reason="Windows path flavour"))
                 for t, c in A1_REFUSED_WINDOWS])


def _a1_value(template, tmp_path):
    return template.replace("<abs>", str(tmp_path / "override" / "audit.db"))


def _a1_line(code):
    return "STARTUP BLOCKED [%s]: %s\n" % (code, A1_MESSAGES[code])


@pytest.mark.parametrize("template,code", A1_REFUSED)
def test_f109_a1_refused_before_any_resource_on_every_surface(
        template, code, env, events, monkeypatch, tmp_path, capsys):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    data = Path(os.environ["JARVIS_DATA"])
    value = _a1_value(template, tmp_path)
    monkeypatch.setenv("JARVIS_AUDIT_DB", value)
    message = A1_MESSAGES[code]
    preflight = {"go": False, "code": code, "blockers": [message]}
    before = _state_inventory()

    # Direct Runtime: typed refusal, zero constructor or SQLite calls.
    with pytest.raises(AuditConfigurationError) as caught:
        Runtime()
    assert caught.value.code == code
    assert caught.value.message == message and str(caught.value) == message
    assert events == ["runtime_attempt"]

    # bootstrap CLI: exit 1, the typed line only, no HALT claim.
    for cmd in ("preflight", "status"):
        events.clear()
        assert main([cmd]) == 1
        out = capsys.readouterr().out
        assert out == _a1_line(code)
        assert "halted" not in out and "Preflight passed" not in out
        assert events == ["runtime_attempt"]

    # supervise returns the typed object; the sweep prints it and exits 2.
    events.clear()
    assert f108.supervise({"mission_id": "m", "step": {"action": "fake"}}) == {
        "preflight": preflight, "dispatched": False}
    assert events == ["runtime_attempt"]
    events.clear()
    assert reconciliation_sweep.main() == 2
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert json.loads(out) == {"preflight": preflight, "swept": False}
    assert events == ["runtime_attempt"]

    # route parent: same typed refusal, exit 2.
    events.clear()
    rc, out = run_route(monkeypatch, capsys, _raw({}))
    assert rc == 2
    assert json.loads(out) == {"preflight": preflight, "dispatched": False}
    assert events == ["runtime_attempt"]

    assert list(cwd.iterdir()) == []
    _assert_nothing_created(data, before)


def test_f109_a1_absent_key_with_relative_data_is_refused(env, events, monkeypatch,
                                                          tmp_path, capsys):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.delenv("JARVIS_AUDIT_DB")
    monkeypatch.setenv("JARVIS_DATA", "reldata")
    with pytest.raises(AuditConfigurationError) as caught:
        Runtime()
    assert caught.value.code == "AUDIT_DB_NOT_ABSOLUTE"
    assert caught.value.message == NOT_ABSOLUTE_MESSAGE
    assert events == ["runtime_attempt"]
    events.clear()
    assert main(["preflight"]) == 1
    assert capsys.readouterr().out == _a1_line("AUDIT_DB_NOT_ABSOLUTE")
    assert events == ["runtime_attempt"]
    assert list(cwd.iterdir()) == []


def test_f109_a1_builtin_default_checked_per_platform(monkeypatch):
    # The built-in /srv/jarvis default is rooted but drive-relative on
    # Windows, so it is refused there; on POSIX it is returned verbatim.
    monkeypatch.delenv("JARVIS_AUDIT_DB", raising=False)
    data = os.path.join("/srv/jarvis", "data")
    expected = os.path.join(data, "jarvis_audit.db")
    if IS_WINDOWS:
        with pytest.raises(AuditConfigurationError) as caught:
            bootstrap_mod._resolve_audit_db(data)
        assert caught.value.code == "AUDIT_DB_NOT_ABSOLUTE"
    else:
        assert bootstrap_mod._resolve_audit_db(data) == expected


def _a1_child_cases(tmp_path):
    cases = list(A1_REFUSED_BOTH) + (list(A1_REFUSED_WINDOWS) if IS_WINDOWS else [])
    return [({"JARVIS_AUDIT_DB": _a1_value(t, tmp_path)}, c) for t, c in cases] + [
        ({"JARVIS_AUDIT_DB": None, "JARVIS_DATA": "reldata"}, "AUDIT_DB_NOT_ABSOLUTE")]


def test_f109_a1_refusal_in_fresh_children_with_spies(env, tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text(_CHILD_PROBE, encoding="utf-8")
    data = Path(os.environ["JARVIS_DATA"])
    cwd = tmp_path / "cwd-a1"
    cwd.mkdir()
    before = _state_inventory()
    for overrides, code in _a1_child_cases(tmp_path):
        child = _child_env()
        for key, val in overrides.items():
            if val is None:
                child.pop(key, None)
            else:
                child[key] = val
        proc = subprocess.run(
            [sys.executable, str(probe), str(ENGINE_ROOT)], cwd=cwd, env=child,
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        assert proc.returncode == 0, (overrides, proc.stderr)
        result = json.loads(proc.stdout)
        assert result["env"] == overrides["JARVIS_AUDIT_DB"], overrides
        assert result["exc"] == "AuditConfigurationError", overrides
        assert result["code"] == code, overrides
        assert result["message"] == A1_MESSAGES[code]
        assert result["calls"] == []
    assert list(cwd.iterdir()) == []
    _assert_nothing_created(data, before)


@pytest.mark.parametrize("template", [
    "<data>", "<data><sep>", "<data><sep>nope<sep>a.db",
    pytest.param("/dev/null", marks=pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="Linux special file")),
])
def test_f109_a1_absolute_values_not_refused_by_rule(template, env, monkeypatch):
    # E2: absolute values are returned verbatim; what AuditLog does next
    # (or the /dev/null residual) is not asserted by this addendum.
    data = os.environ["JARVIS_DATA"]
    value = template.replace("<data>", data).replace("<sep>", os.sep)
    monkeypatch.setenv("JARVIS_AUDIT_DB", value)
    assert bootstrap_mod._resolve_audit_db(data) == value


def test_f109_a1_production_uses_platform_path_flavour():
    import inspect
    default = inspect.signature(bootstrap_mod._is_absolute).parameters["pathmod"].default
    assert default is os.path


_NT_ABSOLUTE = ["C:\\x\\a.db", "c:/x/a.db", "Z:\\dir with space\\a.db",
                "\\\\server\\share\\a.db", "//server/share/a.db",
                "\\\\server\\share", "C:\\x\\NUL.db", "C:\\x\\CON"]
_NT_NOT_ABSOLUTE = ["rel.db", "rel_audit.db", "./a.db", ".", "./", "nul", "NUL", "NUL.db",
                    "CON", "\u200b", "\ufeff", "\ufeffC:\\x\\a.db", " C:\\x\\a.db",
                    ":memory:", "file:/abs", "FILE:x",
                    "C:rel.db", "C:", "\\rooted.db", "/srv/x.db", "\\\\server",
                    "\\\\server\\", "\\\\?\\C:\\x\\a.db", "//?/C:/x/a.db",
                    "\\\\?\\UNC\\server\\share\\a.db", "\\\\.\\NUL", "//./NUL",
                    "\\\\.\\PhysicalDrive0"]
_POSIX_ABSOLUTE = ["/srv/x.db", "/dev/null", "/dir with space/a.db", "//x/a.db", "/"]
_POSIX_NOT_ABSOLUTE = ["rel.db", "rel_audit.db", "./a.db", ".", "./", "nul", "NUL", "NUL.db",
                       "CON", "\u200b", "\ufeff", "\ufeff/abs", " /abs", ":memory:",
                       "file:/abs", "C:\\x\\a.db", "C:rel.db", "\\rooted.db",
                       "\\\\server\\share\\a.db"]


@pytest.mark.parametrize("value", _NT_ABSOLUTE)
def test_f109_a1_is_absolute_windows_flavour_accepts(value):
    assert bootstrap_mod._is_absolute(value, ntpath) is True


@pytest.mark.parametrize("value", _NT_NOT_ABSOLUTE)
def test_f109_a1_is_absolute_windows_flavour_refuses(value):
    assert bootstrap_mod._is_absolute(value, ntpath) is False


@pytest.mark.parametrize("value", _POSIX_ABSOLUTE)
def test_f109_a1_is_absolute_posix_flavour_accepts(value):
    assert bootstrap_mod._is_absolute(value, posixpath) is True


@pytest.mark.parametrize("value", _POSIX_NOT_ABSOLUTE)
def test_f109_a1_is_absolute_posix_flavour_refuses(value):
    assert bootstrap_mod._is_absolute(value, posixpath) is False


def test_f109_a1_accepted_windows_unc_spelling_returned_verbatim(monkeypatch):
    # Accepted row: \\server\share\a.db passes the Windows rule (no I/O).
    value = "\\\\server\\share\\a.db"
    real = bootstrap_mod._is_absolute
    monkeypatch.setattr(bootstrap_mod, "_is_absolute",
                        lambda raw, pathmod=None: real(raw, ntpath))
    monkeypatch.setenv("JARVIS_AUDIT_DB", value)
    assert bootstrap_mod._resolve_audit_db("unused") == value