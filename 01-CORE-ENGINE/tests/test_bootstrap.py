"""Tests for core/bootstrap.py — the go/no-go gate that had no coverage.

`Runtime.preflight()` is what `/route` §0.5 treats as an unconditional gate:
`go: False` stops a mission before planning, with no "continue anyway" path.
Until this file existed, nothing in `tests/` imported `core.bootstrap` at all —
including when its `os.geteuid` crash was fixed in commit `62f478f`, which
shipped without a regression test. This file adds one.

Everything here runs against a throwaway environment. The real runtime at
C:/Users/DELL/jarvis-runtime is never read, written, or halted by these tests.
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
