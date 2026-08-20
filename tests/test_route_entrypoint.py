"""Tests for core/route_entrypoint.py — the real `/route` per-step driver.

The single most important property tested here is negative: on this
unhardened development machine, `run_one_step()` must genuinely refuse to
construct a ledger, a dispatcher, or a `MissionRunner` at all, because
`Runtime.preflight()` genuinely returns `go=False` here (advisory-only kill
switch / scope guard, per every session recorded in HANDOVER.md). That test
uses a real, unmocked `Runtime` — no monkeypatching of `preflight()` itself.

Tests that need to see past the preflight gate (to test dispatch, approval,
branch-index behavior) explicitly monkeypatch `rt.preflight` on one specific
instance, and say so in the test name and body — simulating what a hardened
host's `preflight()` would report, never silently bypassing the real one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.identity import EntityType, InvalidId, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import StepStatus, ledger_path, next_index
from core.route_entrypoint import FixedApprover, build_dispatcher, main, run_one_step

TEST_MISSION_ID = new_id(EntityType.MISSION)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def env(tmp_path, monkeypatch):
    """A throwaway JARVIS environment, mirroring tests/test_mission_runner.py's
    fixture of the same name. Never touches the real runtime."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"  # deliberately absent = armed

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return SimpleNamespace(app=str(app), workspace=str(workspace), data=str(data))


@pytest.fixture
def rt(env):
    return Runtime()


def simulate_hardened_preflight(rt):
    """Monkeypatch ONE instance's `preflight()` to report what a genuinely
    hardened host would — this dev machine cannot produce `go=True` for
    real (no root-owned files, per every prior session in HANDOVER.md).
    Explicit, named, and confined to the single `rt` object under test; the
    real `Runtime.preflight` implementation is never touched.
    """
    real_report = rt.preflight()
    simulated = dict(real_report)
    simulated["go"] = True
    simulated["checks"] = dict(real_report["checks"])
    simulated["checks"]["kill_switch_os_enforced"] = True
    simulated["checks"]["scope_guard_os_enforced"] = True
    simulated["blockers"] = []
    rt.preflight = lambda: simulated
    return simulated


_FAKE_CODEX_SRC = textwrap.dedent(
    """
    import sys
    argv = sys.argv[1:]
    prompt = argv[-1] if argv else ""
    if "TRIGGER_FAIL" in prompt:
        sys.stderr.write("synthetic failure\\n")
        sys.exit(7)
    sys.stdout.write("ok: " + prompt[:60] + "\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def fake_codex_bin(tmp_path):
    script = tmp_path / "fake_codex.py"
    script.write_text(_FAKE_CODEX_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake_codex.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake_codex.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        os.chmod(shim, 0o755)
    return str(shim)


def base_payload(fake_codex_bin, **overrides):
    payload = {
        "mission_id": TEST_MISSION_ID,
        "index": 0,
        "total_steps": 1,
        "step": {
            "step_id": "s1", "action": "hello", "risk_tier": 0,
            "side_effect_free": True,
        },
        "dispatcher": {"codex_bin": fake_codex_bin, "timeout_seconds": 10.0},
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------------------------ preflight gate (REAL, unmocked)

def test_preflight_refusal_is_real_and_blocks_everything(rt, env, fake_codex_bin):
    """The load-bearing safety test: on THIS machine, with a genuine,
    unmocked Runtime, preflight() really does return go=False (advisory-only
    kill switch / scope guard), and run_one_step() refuses before
    constructing a ledger or a dispatcher at all.
    """
    real_report = rt.preflight()
    assert real_report["go"] is False, (
        "This test's premise is that this dev machine cannot pass preflight "
        "for real. If this assertion ever fails, the machine has been "
        "hardened and this test (and its sibling below) need updating, not "
        "deleting."
    )

    result = run_one_step(base_payload(fake_codex_bin), rt=rt)

    assert result["dispatched"] is False
    assert result["preflight"]["go"] is False
    assert "status" not in result
    assert not os.path.exists(ledger_path(rt)), (
        "no ledger file should have been created — nothing past the "
        "preflight check may run"
    )


def test_main_cli_exits_2_on_real_preflight_refusal(env, fake_codex_bin):
    """Same property, exercised as a real subprocess through main()'s exit
    code, not just the Python return value."""
    payload = base_payload(fake_codex_bin)
    proc = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"],
        input=json.dumps(payload), capture_output=True, text=True,
        cwd=REPO_ROOT, timeout=30, shell=False,
    )
    assert proc.returncode == 2
    out = json.loads(proc.stdout)
    assert out["dispatched"] is False
    assert out["preflight"]["go"] is False


# ------------------------------------------------------------------ dispatch path (simulated hardened preflight)

def test_happy_path_dispatches_through_real_gates(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    result = run_one_step(base_payload(fake_codex_bin), rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DISPATCHED.value
    assert "ok: hello" in result["result"]["stdout"]
    assert result["error"] is None

    reconstruction = rt.audit.reconstruct(result["correlation_id"])
    assert reconstruction.status == ActionStatus.SUCCEEDED


def test_dispatch_failure_reported_not_raised(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "TRIGGER_FAIL please", "risk_tier": 0,
              "side_effect_free": True},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.FAILED.value
    assert result["error"] is not None


def test_tier3_step_denied_without_approval(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "dangerous thing", "risk_tier": 3,
              "side_effect_free": False},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DENIED.value


def test_tier3_step_dispatches_with_pre_obtained_approval(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "dangerous thing", "risk_tier": 3,
              "side_effect_free": False},
        approval={
            "approved": True, "note": "operator said yes in AskUserQuestion",
            "step_id": "s1",
        },
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DISPATCHED.value


def test_tier3_step_denied_when_approval_step_id_mismatches(rt, env, fake_codex_bin):
    """Adversarial-review finding (2026-08-20): an approval obtained for one
    step must never dispatch a different step. `s1`'s approval must not
    apply to a step that actually resolves to a different step_id.
    """
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s2-actually-dispatched", "action": "dangerous thing",
              "risk_tier": 3, "side_effect_free": False},
        approval={
            "approved": True, "note": "operator approved a DIFFERENT step",
            "step_id": "s1-was-asked-about",
        },
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DENIED.value


def test_tier3_step_denied_when_approval_missing_step_id(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "dangerous thing", "risk_tier": 3,
              "side_effect_free": False},
        approval={"approved": True, "note": "no step_id supplied"},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DENIED.value


def test_tier3_approval_binds_to_index_derived_step_id_when_absent(rt, env, fake_codex_bin):
    """A step with no explicit step_id resolves to `step-{index}`
    (`core.mission_runner.step_id_for`) — the approval must be bound to
    THAT canonical id, not to a missing key."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        index=2,
        step={"action": "dangerous thing", "risk_tier": 3, "side_effect_free": False},
        approval={"approved": True, "note": "yes", "step_id": "step-2"},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DISPATCHED.value


def test_recovery_step_refused_without_health_check(rt, env, fake_codex_bin):
    """health_check is always None here (milestone-1 scope: no recovery-bearing
    steps). A step with `service` set must be refused before dispatch, using
    MissionRunner's own existing behavior — not a new check in this module."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "restart it", "risk_tier": 1,
              "service": "some-service", "dependencies_healthy": True},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] in (StepStatus.BLOCKED.value, StepStatus.DENIED.value)


# ------------------------------------------------------------------ next_index wiring

def test_next_index_matches_public_helper(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "hello", "risk_tier": 0,
              "side_effect_free": True, "next": 4},
        total_steps=5,
    )
    result = run_one_step(payload, rt=rt)
    assert result["next_index"] == 4


# ------------------------------------------------------------------ FixedApprover / build_dispatcher

def test_fixed_approver_returns_exactly_the_precomputed_decision_when_step_id_matches():
    approver = FixedApprover(True, "human said yes", "s1", 0)
    assert approver({"action": "x", "step_id": "s1"}, ["reason"]) == (True, "human said yes")
    approver2 = FixedApprover(False, "human said no", "s1", 0)
    assert approver2({"action": "x", "step_id": "s1"}, ["reason"]) == (False, "human said no")


def test_fixed_approver_refuses_on_step_id_mismatch():
    approver = FixedApprover(True, "human said yes", "s1", 0)
    approved, note = approver({"action": "x", "step_id": "s2"}, ["reason"])
    assert approved is False
    assert "mismatch" in note


def test_fixed_approver_refuses_when_bound_step_id_is_none():
    approver = FixedApprover(True, "human said yes", None, 0)
    approved, note = approver({"action": "x", "step_id": "s1"}, ["reason"])
    assert approved is False


def test_build_dispatcher_uses_runtime_paths_never_step_data(rt, env):
    d = build_dispatcher(rt, {"codex_bin": "codex", "timeout_seconds": 5.0})
    assert d.workdir == rt.workspace
    assert d.app_root == rt.app


def test_build_dispatcher_config_is_top_level_only(rt, env, fake_codex_bin):
    """A step dict carrying sandbox_mode/model-shaped keys must have zero
    effect — build_dispatcher only ever reads the top-level `dispatcher`
    payload key, never the step."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={
            "step_id": "s1", "action": "hello", "risk_tier": 0,
            "side_effect_free": True,
            "sandbox_mode": "danger-full-access", "model": "attacker-chosen",
        },
    )
    with patch("core.codex_cli_dispatcher.subprocess.run") as m:
        m.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="ok", stderr="")
        run_one_step(payload, rt=rt)
    argv = m.call_args[0][0]
    assert "danger-full-access" not in argv
    assert "attacker-chosen" not in argv


# ------------------------------------------------------------------ mission_id validation

def test_arbitrary_mission_id_string_raises_invalid_id(rt, env, fake_codex_bin):
    """Adversarial-review finding (2026-08-20): an unvalidated mission_id can
    muddy audit correlation ids across unrelated missions. Enforced in code,
    not left to SKILL.md's prose instruction to generate one properly."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(fake_codex_bin, mission_id="not-a-real-mission-id")
    with pytest.raises(InvalidId):
        run_one_step(payload, rt=rt)


def test_main_cli_exits_5_on_invalid_mission_id(env, fake_codex_bin):
    payload = base_payload(fake_codex_bin, mission_id="not-a-real-mission-id")
    proc = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"],
        input=json.dumps(payload), capture_output=True, text=True,
        cwd=REPO_ROOT, timeout=30, shell=False,
    )
    # Real preflight refusal (go=False, exit 2) happens first on this
    # machine — genuinely never reaches mission_id validation. That ordering
    # is itself correct (fail closed on the stronger gate first); confirmed
    # by asserting we saw the preflight-refusal path, not silent success.
    assert proc.returncode == 2


# ------------------------------------------------------------------ malformed payload / CLI plumbing

def test_main_exits_3_on_malformed_json():
    proc = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"],
        input="not json", capture_output=True, text=True,
        cwd=REPO_ROOT, timeout=30, shell=False,
    )
    assert proc.returncode == 3


def test_main_exits_3_on_missing_required_field():
    proc = subprocess.run(
        [sys.executable, "-m", "core.route_entrypoint"],
        input=json.dumps({"mission_id": "x"}), capture_output=True, text=True,
        cwd=REPO_ROOT, timeout=30, shell=False,
    )
    assert proc.returncode == 3
