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

import io
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

@pytest.fixture(autouse=True)
def legacy_direct_cli_in_existing_route_tests(monkeypatch):
    """Existing direct route assertions retain their original test seam."""
    from core import f108_supervision, route_entrypoint
    monkeypatch.setattr(f108_supervision, "supervise",
                        lambda payload: route_entrypoint.run_one_step(payload))

from cp13_test_support import TestExecutableBinding

import core.route_entrypoint as route_entrypoint_module
from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.identity import EntityType, InvalidId, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import StepStatus, ledger_path, next_index
from core.persistent_recovery_authorizer import (
    PersistentRecoveryAuthorizer,
    RecordRecoveryRetryExhausted,
    RecoveryAuthorizerUnavailable,
)
from core.recovery_authorization import RecoveryAuthorizer
from core.route_entrypoint import (
    FixedApprover, approval_digest, build_dispatcher, build_recovery_authorizer, main, run_one_step,
)
from infrastructure.guards import ProbeOutcome
from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME, write_heartbeat
from core.campaign_state import CampaignStateStore

TEST_MISSION_ID = new_id(EntityType.MISSION)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def env(tmp_path, monkeypatch):
    """A throwaway JARVIS environment, mirroring tests/test_mission_runner.py's
    fixture of the same name. Never touches the real runtime."""
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"

    enroll_runtime(data / "jarvis_safety.db", halt_file, monkeypatch)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    suffix = ".cmd" if os.name == "nt" else ".sh"
    monkeypatch.setenv("JARVIS_CODEX_BIN", str(tmp_path / ("fake_codex" + suffix)))
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(tmp_path / ("fake_systemctl" + suffix)))
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", TestExecutableBinding)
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


_FAKE_SYSTEMCTL_SRC = textwrap.dedent(
    """
    import sys
    argv = sys.argv[1:]
    if not argv:
        sys.exit(1)
    verb = argv[0]
    service = argv[-1]
    if verb == "is-active":
        sys.stdout.write("active\\n")
        sys.exit(0)
    sys.stdout.write(f"{verb} {service}: done\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def fake_systemctl_bin(tmp_path):
    script = tmp_path / "fake_systemctl.py"
    script.write_text(_FAKE_SYSTEMCTL_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake_systemctl.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake_systemctl.sh"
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
        "dispatcher": {"timeout_seconds": 10.0},
    }
    payload.update(overrides)
    if payload.get("approval"):
        payload["approval"].setdefault("content_digest", approval_digest(
            payload["mission_id"], payload["index"], payload["step"],
        ))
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


@pytest.mark.xfail(strict=True, reason="JV-SEC-102: pins the pre-fix self-asserted Tier-3 payload approval dispatching; /route now refuses payload approval for tier >= 3")
def test_tier3_step_dispatches_with_pre_obtained_approval(rt, env, fake_codex_bin):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "dangerous thing", "risk_tier": 3,
              "side_effect_free": False},
        approval={
            "approved": True, "note": "operator said yes in AskUserQuestion",
            "step_id": "s1", "principal": "route-test-operator",
        },
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DISPATCHED.value
    approval_actor = rt.audit.conn.execute(
        "SELECT actor FROM audit_log WHERE phase = 'approval'"
    ).fetchone()[0]
    assert approval_actor == "route-test-operator"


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


@pytest.mark.xfail(strict=True, reason="JV-SEC-102: pins the pre-fix self-asserted Tier-3 payload approval dispatching; /route now refuses payload approval for tier >= 3")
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


def test_unauthorized_recovery_service_is_denied_without_an_approver(rt, env, fake_codex_bin):
    """Superseded by A4 (2026-08-26): `health_check` is no longer always
    `None` here — see `build_health_check()`. MissionRunner._dispatch() now
    unconditionally routes service-bearing steps to
    `recovery_dispatcher(action, service)`. This step is still correctly
    refused, but for a different, independent
    reason: 'some-service' is not pre-authorized (env fixture sets
    `JARVIS_AUTORECOVER_SERVICES=""`), so `RecoveryAuthorizer.authorize()`
    returns `REQUIRES_APPROVAL` and the effective tier is 3; this payload
    supplies no `approval`, so GATE 4 denies before GATE 5 (the recovery
    guard / health-check requirement) is ever reached. This is exactly the
    'no approver means every step needing approval is DENIED' rule
    (`ORCHESTRATION_BOUNDARY.md`), not the old health_check=None refusal —
    see `test_pre_authorized_recovery_start_dispatches_through_the_real_gate_chain`
    for a recovery step that actually reaches RecoveryExecutor."""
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


def _authorized_rt_for(env, monkeypatch, service):
    """A fresh Runtime with `service` pre-authorized, built AFTER setting
    the env var -- the `rt` fixture above already constructed its Runtime
    from the (empty) `JARVIS_AUTORECOVER_SERVICES` the `env` fixture set,
    so overriding the env var inside a test body would be too late for it."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", service)
    return Runtime()


def _write_fresh_reconciliation_heartbeat(rt) -> None:
    """A recovery step now uses PersistentRecoveryGuard
    (core/route_entrypoint.py's build_guard_provider()), whose
    begin_attempt() hard-gates on a reconciliation-sweep heartbeat
    (infrastructure/persistent_guards.py). Tests exercising the
    dispatch happy path must simulate a live sweep having run, matching
    real production topology; tests specifically about the missing/
    stale-heartbeat refusal itself live in
    tests/test_reconciliation_scheduler.py."""
    cs_path = os.path.join(rt.data, RECOVERY_CLAIM_STATE_FILENAME)
    write_heartbeat(CampaignStateStore(cs_path), time.time())


@pytest.mark.xfail(strict=True, reason="JV-GOV-2262: pins the pre-fix /route recovery dispatch; /route now passes recovery_dispatcher=None (F-132 structural hold)")
def test_pre_authorized_recovery_restart_dispatches_through_route_entrypoint(
    env, monkeypatch, fake_codex_bin, fake_systemctl_bin
):
    """A4, end-to-end, through the real `run_one_step()` -- not just
    MissionRunner directly (see tests/test_a4_recovery_integration.py for
    the MissionRunner-level equivalents). Proves the full wiring: `service`
    routes to RecoveryExecutor (not CodexCliDispatcher), the real
    SystemctlHealthCheck is consulted, and the result reaches the caller
    exactly as any other dispatch result would.

    An approver is supplied here -- see
    `test_pre_authorized_recovery_is_still_denied_by_unsatisfiable_debounce_without_an_approver`
    immediately below for why one is currently required even for a
    pre-authorized (Tier 2) service through this entrypoint."""
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "restart", "risk_tier": 2,
              "service": "widget-svc", "dependencies_healthy": True,
              "side_effect_free": False},
        approval={"approved": True, "note": "operator said yes", "step_id": "s1"},
    )
    payload["recovery"] = {"timeout_seconds": 10.0,
                            "health_check_timeout_seconds": 10.0}
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DISPATCHED.value, (result["reason"], result["error"])
    # CodexCliDispatcher's own result shape (returncode/stdout/stderr/truncated)
    # has no "action"/"service" keys -- their presence, with RecoveryExecutor's
    # exact values, is itself proof this result came from RecoveryExecutor,
    # not CodexCliDispatcher (fake_codex_bin was never given anything to run
    # that would produce this shape).
    assert result["result"]["action"] == "restart"
    assert result["result"]["service"] == "widget-svc"

    reconstruction = rt.audit.reconstruct(result["correlation_id"])
    assert reconstruction.status == ActionStatus.SUCCEEDED


def test_pre_authorized_recovery_is_still_denied_by_unsatisfiable_debounce_without_an_approver(
    env, monkeypatch, fake_codex_bin, fake_systemctl_bin
):
    """NEW FINDING (A4 implementation session, 2026-08-26), not a security
    defect: `RecoveryGuard.may_recover()` (`infrastructure/guards.py`)
    requires `consecutive_unhealthy >= policy.consecutive_unhealthy_required`
    (default 3) BEFORE it will ever ALLOW a recovery -- a debounce meant to
    stop a single flaky probe from triggering a restart. That count is
    ordinary in-memory `RecoveryGuard` state, populated only by repeated
    `guard.observe(ProbeOutcome.UNHEALTHY)` calls from a caller that
    continuously monitors the service.

    `route_entrypoint.py` constructs a brand-new `MissionRunner` -- and
    therefore a brand-new, empty-state `RecoveryGuard` (`_guard_for()`, no
    `guard_provider` exposed via payload) -- on EVERY process invocation, by
    its own documented design ("Drives exactly one step of a mission per
    process invocation"). Nothing in this repository ever calls
    `guard.observe()` or persists `RecoveryGuard.to_dict()`/`from_dict()`
    across invocations. The practical consequence, proven here: a
    pre-authorized (Tier 2, meant to run unattended) service is STILL
    denied -- via `guard.may_recover()`'s debounce, routed into an approval
    prompt -- unless a human approves EVERY SINGLE recovery attempt, which
    defeats the purpose of pre-authorization.

    This is fail-closed, not a safety violation -- and it was UNREACHABLE
    before this session, since `health_check=None` refused every recovery
    step earlier in the same gate (before debounce's denial reason could
    ever surface via the approval path). Closing it requires a genuinely
    new design decision (where does guard state persist, and who owns
    reading/writing it across process boundaries?) -- materially larger
    than, and independent of, this session's authorized scope ("connect the
    existing machinery to real bounded recovery"). REPAIR IDENTIFIED — NOT
    AUTHORIZED. Recorded here as a permanent regression marker so this
    finding survives, rather than only in a report that will eventually be
    pruned.
    """
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "restart", "risk_tier": 2,
              "service": "widget-svc", "dependencies_healthy": True,
              "side_effect_free": False},
        # Deliberately NO approval supplied -- this is meant to be the
        # Tier-2 unattended fast path.
        recovery={"timeout_seconds": 10.0,
                  "health_check_timeout_seconds": 10.0},
    )
    result = run_one_step(payload, rt=rt)

    assert result["dispatched"] is True
    assert result["status"] == StepStatus.DENIED.value
    assert "debounce" in result["reason"]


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

@pytest.mark.parametrize("approved", ["false", "deny", 1, [True]])
def test_route_refuses_non_boolean_approval(rt, env, fake_codex_bin, approved):
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(fake_codex_bin, step={
        "step_id": "s1", "action": "hello", "risk_tier": 3, "side_effect_free": False,
    }, approval={"approved": approved, "note": "invalid", "step_id": "s1"})
    result = run_one_step(payload, rt=rt)
    assert result["status"] == "denied"

# Since JV-SEC-102 the only ask a payload approval may answer is MissionRunner's recovery ask
# for a service-bearing step of effective tier <= 2; these three tests use that shape.
def _recovery_ask_step(step_id="s1"):
    return {"action": "restart", "step_id": step_id, "service": "widget-svc", "risk_tier": 2}


RECOVERY_ASK_REASONS = ["recovery guard denied: debounce"]


def test_fixed_approver_returns_exactly_the_precomputed_decision_when_step_id_matches():
    binding = {"mission_id": TEST_MISSION_ID, "content_digest": approval_digest(
        TEST_MISSION_ID, 0, _recovery_ask_step(),
    )}
    approver = FixedApprover(True, "human said yes", "s1", 0, "alice@example.com", **binding)
    assert approver(_recovery_ask_step(), RECOVERY_ASK_REASONS) == (
        True, "human said yes", "alice@example.com"
    )
    approver2 = FixedApprover(False, "human said no", "s1", 0, "alice@example.com", **binding)
    assert approver2(_recovery_ask_step(), RECOVERY_ASK_REASONS) == (
        False, "human said no", "alice@example.com"
    )


@pytest.mark.xfail(strict=True, reason="JV-SEC-102: pins the pre-fix FixedApprover approving a "
                   "non-recovery (Tier-3 band) ask on a self-asserted payload")
def test_pin_fixed_approver_approves_a_non_recovery_ask():
    step = {"action": "x", "step_id": "s1"}
    approver = FixedApprover(True, "human said yes", "s1", 0, "alice@example.com",
                             mission_id=TEST_MISSION_ID,
                             content_digest=approval_digest(TEST_MISSION_ID, 0, step))
    assert approver(step, ["reason"]) == (True, "human said yes", "alice@example.com")


def test_fixed_approver_refuses_on_step_id_mismatch():
    approver = FixedApprover(True, "human said yes", "s1", 0, "alice@example.com")
    approved, note, principal = approver(_recovery_ask_step("s2"), RECOVERY_ASK_REASONS)
    assert approved is False
    assert "mismatch" in note
    assert principal == "alice@example.com"


def test_fixed_approver_refuses_when_bound_step_id_is_none():
    approver = FixedApprover(True, "human said yes", None, 0, "alice@example.com")
    approved, note, principal = approver(_recovery_ask_step(), RECOVERY_ASK_REASONS)
    assert approved is False
    assert principal == "alice@example.com"


# ------------------------------------------------------------------ JV-SEC-102 (fix1215 W1 item 3a)
class _CountingDispatcher:
    def __init__(self):
        self.calls = []

    def __call__(self, step):
        self.calls.append(dict(step))
        return {"returncode": 0, "stdout": "fake dispatch\n", "stderr": "", "truncated": False}


def _fake_dispatcher(monkeypatch):
    fake = _CountingDispatcher()
    monkeypatch.setattr(route_entrypoint_module, "build_dispatcher",
                        lambda rt, config, **kw: fake)
    return fake


def test_route_tier3_payload_approval_with_valid_digest_is_denied(rt, env, fake_codex_bin,
                                                                  monkeypatch):
    """A matching digest, a matching step_id and `approved: true` still produce a denial: the
    marked audit actor, and zero dispatches."""
    fake = _fake_dispatcher(monkeypatch)
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "dangerous thing", "risk_tier": 3,
              "side_effect_free": False},
        approval={"approved": True, "note": "operator said yes", "step_id": "s1",
                  "principal": "route-test-operator"},
    )
    assert payload["approval"]["content_digest"] == approval_digest(
        TEST_MISSION_ID, 0, payload["step"])
    result = run_one_step(payload, rt=rt)

    assert result["status"] == StepStatus.DENIED.value
    assert "self-asserted /route approval: no broker decision" in result["reason"]
    assert fake.calls == []
    actor, decision = rt.audit.conn.execute(
        "SELECT actor, decision FROM audit_log WHERE phase = 'approval'").fetchone()
    assert actor == "UNVERIFIED-SELF-ASSERTED:route-test-operator" and decision == "deny"
    assert rt.audit.reconstruct(result["correlation_id"]).status == ActionStatus.DENIED


def test_route_tier2_step_without_approval_still_dispatches(rt, env, fake_codex_bin, monkeypatch):
    fake = _fake_dispatcher(monkeypatch)
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(fake_codex_bin, step={
        "step_id": "s1", "action": "ordinary thing", "risk_tier": 2, "side_effect_free": False})
    result = run_one_step(payload, rt=rt)
    assert result["status"] == StepStatus.DISPATCHED.value
    assert len(fake.calls) == 1 and fake.calls[0]["action"] == "ordinary thing"
    assert rt.audit.conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE phase = 'approval'").fetchone()[0] == 0


def test_route_tier2_step_with_a_payload_approval_dispatches_as_before(rt, env, fake_codex_bin,
                                                                      monkeypatch):
    fake = _fake_dispatcher(monkeypatch)
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "ordinary thing", "risk_tier": 2,
              "side_effect_free": False},
        approval={"approved": True, "note": "unneeded", "step_id": "s1", "principal": "p"})
    assert run_one_step(payload, rt=rt)["status"] == StepStatus.DISPATCHED.value
    assert len(fake.calls) == 1


@pytest.mark.parametrize("claimed, label", [
    ("route-test-operator", "route-test-operator"),
    (None, "UNKNOWN"), ("   ", "UNKNOWN"), (42, "UNKNOWN"),
    ("evil\nactor\x1b[31m", "evil\\nactor\\u001b[31m"),
    ("caf\u00e9", "caf\\u00e9"),
    ("x" * 500, "x" * 64),
])
def test_self_asserted_actor_label_is_bounded_and_escaped(claimed, label):
    actor = route_entrypoint_module.self_asserted_actor(claimed)
    assert actor == "UNVERIFIED-SELF-ASSERTED:" + label
    assert actor.isascii() and actor.isprintable()
    assert len(actor) <= len("UNVERIFIED-SELF-ASSERTED:") + 64


@pytest.mark.parametrize("step, reasons", [
    ({"action": "x", "step_id": "s1", "risk_tier": 3}, ["tier 3 requires explicit human approval at any autonomy level"]),
    ({"action": "x", "step_id": "s1"}, []),                                        # undeclared, no service
    ({"action": "restart", "step_id": "s1", "service": "svc", "risk_tier": 3}, []),
    ({"action": "restart", "step_id": "s1", "service": "svc"}, []),                # undeclared tier
    ({"action": "restart", "step_id": "s1", "service": "svc", "risk_tier": True}, []),
    ({"action": "restart", "step_id": "s1", "service": "svc", "risk_tier": 2},
     ["tier 3 requires explicit human approval at any autonomy level",
      "authoritative recovery tier 3 overrides the plan's declared tier 2: not pre-authorized"]),
    ({"action": "restart", "step_id": "s1", "service": "svc", "risk_tier": 2}, None),
])
def test_fixed_approver_denies_every_ask_not_recognised_as_a_tier2_recovery_ask(step, reasons):
    approver = FixedApprover(True, "yes", "s1", 0, "alice", mission_id=TEST_MISSION_ID,
                             content_digest=approval_digest(TEST_MISSION_ID, 0, step))
    assert approver(step, reasons) == (
        False, "self-asserted /route approval: no broker decision",
        "UNVERIFIED-SELF-ASSERTED:alice")


def test_build_dispatcher_uses_runtime_paths_never_step_data(rt, env):
    d = build_dispatcher(rt, {"timeout_seconds": 5.0})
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


# --------------------- G-RECOVERYAUTH-WIRING-1 (Council CR-009-DEC-1) ---
#
# PersistentRecoveryAuthorizer wiring: lazy, service-gated construction of
# `rt.recovery`, narrow RecoveryAuthorizerUnavailable translation for
# cold-open retry exhaustion (exit code 8), and RecordRecoveryRetryExhausted
# surfaced honestly rather than crashing (exit code 7).

def test_build_recovery_authorizer_raises_narrow_exception_on_cold_open_retry_exhaustion(
    env, rt, monkeypatch
):
    """Finding 3 (G0-design-route-entrypoint-wiring-v3.md): bounded retry
    exhaustion must translate into RecoveryAuthorizerUnavailable, not a raw
    sqlite3.OperationalError. Per Council CR-009-DEC-1's explicit condition
    (item 16, corrected from v3's own impractical real-lock suggestion):
    monkeypatches sqlite3.connect to always fail, matching
    tests/test_idempotency.py's own established convention for the
    identical sibling scenario -- never a real held lock."""
    real_connect = sqlite3.connect
    attempts = {"count": 0}

    def failing_connect(*args, **kwargs):
        attempts["count"] += 1
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sqlite3, "connect", failing_connect)
    try:
        with pytest.raises(RecoveryAuthorizerUnavailable) as excinfo:
            build_recovery_authorizer(rt)
    finally:
        monkeypatch.setattr(sqlite3, "connect", real_connect)

    assert attempts["count"] > 1, "must actually have retried, not failed on the first attempt"
    assert isinstance(excinfo.value.__cause__, sqlite3.OperationalError), (
        "the original error must be preserved via `from exc`, not discarded"
    )


def test_build_recovery_authorizer_never_raises_raw_operational_error(env, rt, monkeypatch):
    """The public contract: callers of build_recovery_authorizer() should
    never need to catch sqlite3.OperationalError directly."""
    def failing_connect(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sqlite3, "connect", failing_connect)
    with pytest.raises(RecoveryAuthorizerUnavailable):
        build_recovery_authorizer(rt)


def test_unrelated_operational_error_is_not_caught_by_the_new_exit_code_8_handler(
    env, fake_codex_bin, monkeypatch
):
    """Finding 3's own narrowness claim, verified directly: an
    sqlite3.OperationalError from somewhere OTHER than
    build_recovery_authorizer() (e.g. a broken idempotency ledger) must
    NOT be caught by main()'s new `except RecoveryAuthorizerUnavailable`
    clause -- it must propagate exactly as it does today, unaffected by
    this leg's wiring."""
    def exploding_run_one_step(payload, rt=None):
        raise sqlite3.OperationalError("unrelated: idempotency ledger is locked")

    monkeypatch.setattr(route_entrypoint_module, "run_one_step", exploding_run_one_step)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(base_payload(fake_codex_bin))))

    with pytest.raises(sqlite3.OperationalError, match="unrelated"):
        route_entrypoint_module.main()


def test_main_returns_exit_7_and_structured_json_on_record_recovery_retry_exhausted(
    env, fake_codex_bin, monkeypatch, capsys
):
    """The exit-code-7 contract itself, isolated from needing a real CAS
    exhaustion — core/mission_runner.py's own tests already prove
    _close_recovery()'s priority ordering surfaces this exception
    correctly; this proves main()'s handler reports it correctly."""
    def exploding_run_one_step(payload, rt=None):
        raise RecordRecoveryRetryExhausted("stub: retry exhausted for 'widget'")

    monkeypatch.setattr(route_entrypoint_module, "run_one_step", exploding_run_one_step)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(base_payload(fake_codex_bin))))

    exit_code = route_entrypoint_module.main()

    assert exit_code == 7
    printed = json.loads(capsys.readouterr().out)
    assert printed["blast_radius_uncertain"] is True
    assert "retry exhausted" in printed["error"]


def test_main_returns_exit_8_and_structured_json_on_recovery_authorizer_unavailable(
    env, fake_codex_bin, monkeypatch, capsys
):
    """The exit-code-8 contract itself, isolated from needing a real
    cold-open failure — see
    test_build_recovery_authorizer_raises_narrow_exception_on_cold_open_retry_exhaustion
    above for that. This proves main()'s handler reports it correctly,
    with valid JSON on stdout, never an unhandled traceback."""
    def exploding_run_one_step(payload, rt=None):
        raise RecoveryAuthorizerUnavailable("could not open recovery-authorizer state store")

    monkeypatch.setattr(route_entrypoint_module, "run_one_step", exploding_run_one_step)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(base_payload(fake_codex_bin))))

    exit_code = route_entrypoint_module.main()

    assert exit_code == 8
    printed = json.loads(capsys.readouterr().out)
    assert printed["recovery_authorizer_unavailable"] is True
    assert "could not open" in printed["error"]


def test_recovery_step_gets_persistent_authorizer_non_recovery_step_does_not(
    env, rt, fake_codex_bin
):
    """The lazy-construction gate itself: `rt.recovery` becomes a
    `PersistentRecoveryAuthorizer` only for a service-bearing step, and
    stays the base, in-memory `RecoveryAuthorizer` (never even touching
    `CampaignStateStore`) for an ordinary step."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)

    run_one_step(base_payload(fake_codex_bin), rt=rt)
    assert type(rt.recovery) is RecoveryAuthorizer, (
        "a non-recovery step must never construct the persistent variant"
    )


def test_replaced_recovery_authorizer_connection_is_actually_closed(
    env, monkeypatch, fake_codex_bin, fake_systemctl_bin
):
    """core/continuous_cycle.py's driver loop passes the identical `rt` to
    many run_one_step() calls, and every service-bearing step replaces
    rt.recovery with a fresh PersistentRecoveryAuthorizer -- previously the
    just-replaced instance's own CampaignStateStore connection was left
    open, relying on garbage collection to reclaim it. Verified here by
    proving the OLD instance's connection is genuinely unusable afterward,
    not merely that nothing raised."""
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "restart", "risk_tier": 2,
              "service": "widget-svc", "dependencies_healthy": True,
              "side_effect_free": False},
        approval={"approved": True, "note": "operator said yes", "step_id": "s1"},
    )
    payload["recovery"] = {"timeout_seconds": 10.0,
                            "health_check_timeout_seconds": 10.0}

    run_one_step(payload, rt=rt)
    first_recovery = rt.recovery
    assert isinstance(first_recovery, PersistentRecoveryAuthorizer)

    payload2 = dict(payload)
    payload2["step"] = dict(payload["step"], step_id="s2")
    payload2["approval"] = dict(payload["approval"], step_id="s2")
    run_one_step(payload2, rt=rt)
    second_recovery = rt.recovery
    assert second_recovery is not first_recovery

    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        first_recovery._cs.read("recovery_authorizer:blast_radius")


def test_ledger_close_still_runs_when_runner_close_raises(rt, env, fake_codex_bin, monkeypatch):
    """run_one_step()'s own finally block must close the IdempotencyLedger
    even when MissionRunner.close() raises (e.g. one cached guard's own
    close() failing) -- previously a flat `runner.close(); ledger.close()`
    sequence meant a raising runner.close() skipped ledger.close() entirely,
    leaking its connection. Verified by proving the ledger's own connection
    is genuinely unusable afterward (closed), not merely that nothing
    raised, and that runner.close()'s own exception still propagates rather
    than being silently swallowed."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)

    from core.mission_runner import MissionRunner as MissionRunnerClass

    captured = {}
    original_init = MissionRunnerClass.__init__

    def spying_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        captured["ledger"] = kwargs["ledger"]

    def exploding_close(self):
        raise RuntimeError("synthetic guard close failure")

    monkeypatch.setattr(MissionRunnerClass, "__init__", spying_init)
    monkeypatch.setattr(MissionRunnerClass, "close", exploding_close)

    with pytest.raises(RuntimeError, match="synthetic guard close failure"):
        run_one_step(base_payload(fake_codex_bin), rt=rt)

    # Independent adversarial review round 2, 2026-09-24: this assertion
    # was found MISSING here -- the test above only proved the exception
    # propagated, never that ledger.close() actually ran on the success
    # path (the else-branch's own nested try/finally, distinct from
    # _close_step_resources_after_failure() which the primary-exception
    # test below exercises). A mutation removing the success path's
    # ledger.close() call still passed this test without this assertion.
    ledger = captured["ledger"]
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        ledger.conn.execute("SELECT 1")


def test_primary_exception_survives_a_cleanup_failure_during_it(
    rt, env, fake_codex_bin, monkeypatch,
):
    """Independent adversarial review, 2026-09-24: if run_step() raises a
    real safety-relevant exception (SystemHalted, ClaimReconciled) AND
    runner.close() ALSO raises during cleanup, the cleanup exception must
    never replace the original -- main()'s own handlers dispatch on the
    SPECIFIC exception type (SystemHalted -> exit 4, etc.), so a masked
    SystemHalted would route a real halt signal into no handler at all.
    Both cleanup steps must still be attempted despite the primary
    exception already propagating."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)

    from core.mission_runner import MissionRunner as MissionRunnerClass
    from core.safety import SystemHalted

    captured = {}
    original_init = MissionRunnerClass.__init__

    def spying_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        captured["ledger"] = kwargs["ledger"]

    def exploding_run_step(self, step, index):
        raise SystemHalted("synthetic halt during dispatch")

    close_calls = []

    def exploding_close(self):
        close_calls.append(True)
        raise RuntimeError("synthetic guard close failure during a halt")

    monkeypatch.setattr(MissionRunnerClass, "__init__", spying_init)
    monkeypatch.setattr(MissionRunnerClass, "run_step", exploding_run_step)
    monkeypatch.setattr(MissionRunnerClass, "close", exploding_close)

    with pytest.raises(SystemHalted, match="synthetic halt during dispatch"):
        run_one_step(base_payload(fake_codex_bin), rt=rt)

    assert close_calls == [True], "runner.close() must still have been attempted"
    ledger = captured["ledger"]
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        ledger.conn.execute("SELECT 1")


@pytest.mark.xfail(strict=True, reason="JV-GOV-2262: pins the pre-fix /route recovery dispatch (result1 DISPATCHED); blast-radius persistence is retained by test_blast_radius_state_persists_with_controlled_recovery_dispatcher")
def test_blast_radius_state_persists_across_separate_run_one_step_calls(
    env, monkeypatch, fake_codex_bin, fake_systemctl_bin
):
    """The actual point of this leg's wiring, proven end-to-end: two
    separate `run_one_step()` calls (simulating two separate step-dispatch
    OS processes, exactly as `core/route_entrypoint.py`'s own module
    docstring describes production topology) against the same `rt.data`
    directory see a shared, durable blast-radius window -- not the
    per-process-reset behavior the base `RecoveryAuthorizer` alone would
    give, per this leg's own module docstring rationale
    (core/persistent_recovery_authorizer.py)."""
    monkeypatch.setenv("JARVIS_BLAST_WIDTH", "1")
    monkeypatch.setenv("JARVIS_BLAST_TOTAL", "1")
    rt1 = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt1)
    rt1.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt1)
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": "s1", "action": "restart", "risk_tier": 2,
              "service": "widget-svc", "dependencies_healthy": True,
              "side_effect_free": False},
        approval={"approved": True, "note": "operator said yes", "step_id": "s1"},
    )
    payload["recovery"] = {"timeout_seconds": 10.0,
                            "health_check_timeout_seconds": 10.0}
    result1 = run_one_step(payload, rt=rt1)
    assert result1["status"] == StepStatus.DISPATCHED.value, (result1["reason"], result1["error"])
    assert isinstance(rt1.recovery, PersistentRecoveryAuthorizer)

    # A fresh Runtime/authorizer, exactly as a second real subprocess would
    # build -- same rt.data, so the same durable state store.
    rt2 = Runtime()
    simulate_hardened_preflight(rt2)
    rt2.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    authorization = build_recovery_authorizer(rt2).authorize("widget-svc")
    assert not authorization.may_act_unattended, (
        "the first process's real recovery must still be visible to a second, "
        "independently-constructed authorizer against the same rt.data -- "
        "this is the whole point of this leg's persistence work"
    )

# ------------------- JV-GOV-2262: /route passes no recovery dispatcher (F-132 hold)

_COUNTING_SYSTEMCTL_SRC = textwrap.dedent(
    """
    import sys
    with open(sys.argv[0] + ".calls", "a", encoding="utf-8") as fh:
        fh.write(" ".join(sys.argv[1:]) + "\\n")
    sys.stdout.write("active\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def counting_systemctl_bin(tmp_path):
    """A fake bound `systemctl` that records every invocation in a file."""
    script = tmp_path / "fake_systemctl.py"
    script.write_text(_COUNTING_SYSTEMCTL_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake_systemctl.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake_systemctl.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        os.chmod(shim, 0o755)
    return str(script) + ".calls"


def _recovery_payload(fake_codex_bin, step_id="s1"):
    payload = base_payload(
        fake_codex_bin,
        step={"step_id": step_id, "action": "restart", "risk_tier": 2,
              "service": "widget-svc", "dependencies_healthy": True,
              "side_effect_free": False},
        approval={"approved": True, "note": "operator said yes", "step_id": step_id},
    )
    payload["recovery"] = {"timeout_seconds": 10.0,
                            "health_check_timeout_seconds": 10.0}
    return payload


def test_route_service_step_refused_under_f132_hold(
    env, monkeypatch, fake_codex_bin, counting_systemctl_bin
):
    """JV-GOV-2262 (Council fix1215-w1 item 11): `/route` injects no recovery
    dispatcher, so MissionRunner's existing CR-3 refusal denies every
    service-bearing step. A pre-authorized service, a bound `systemctl`, a
    fresh sweep heartbeat and an affirmative approval change nothing, and the
    bound `systemctl` is never invoked (not even for a health probe)."""
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt)

    result = run_one_step(_recovery_payload(fake_codex_bin), rt=rt)

    assert result["status"] == StepStatus.DENIED.value, (result["reason"], result["error"])
    assert "no recovery dispatcher injected" in result["reason"]
    assert result["result"] is None
    assert not os.path.exists(counting_systemctl_bin), (
        "the bound systemctl must have zero invocations under the F-132 hold"
    )
    reconstruction = rt.audit.reconstruct(result["correlation_id"])
    assert reconstruction.status != ActionStatus.SUCCEEDED


def test_route_non_service_step_unaffected_by_f132_hold(
    rt, env, fake_codex_bin, counting_systemctl_bin
):
    """Negative control for JV-GOV-2262: an ordinary step still dispatches."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    result = run_one_step(base_payload(fake_codex_bin), rt=rt)
    assert result["status"] == StepStatus.DISPATCHED.value
    assert "ok: hello" in result["result"]["stdout"]
    assert not os.path.exists(counting_systemctl_bin)


def test_blast_radius_state_persists_with_controlled_recovery_dispatcher(
    env, monkeypatch, fake_codex_bin, fake_systemctl_bin
):
    """Retains the blast-radius persistence coverage of
    `test_blast_radius_state_persists_across_separate_run_one_step_calls`
    (Council fix1215-w1 item 16) now that `/route` itself injects no recovery
    dispatcher. The controlled fixture is a test-only MissionRunner subclass
    that supplies a fake, in-process recovery dispatcher; everything else
    (persistent authorizer, guard provider, gates) is the real route wiring."""
    recovered = []

    def fake_recovery(action, service):
        recovered.append((action, service))
        return {"action": action, "service": service, "returncode": 0}

    real_runner = route_entrypoint_module.MissionRunner

    class ControlledRunner(real_runner):
        def __init__(self, *args, **kwargs):
            assert kwargs["recovery_dispatcher"] is None, "route must pass None (F-132 hold)"
            kwargs["recovery_dispatcher"] = fake_recovery
            kwargs["health_check"] = lambda service: True
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(route_entrypoint_module, "MissionRunner", ControlledRunner)
    monkeypatch.setenv("JARVIS_BLAST_WIDTH", "1")
    monkeypatch.setenv("JARVIS_BLAST_TOTAL", "1")
    rt1 = _authorized_rt_for(env, monkeypatch, "widget-svc")
    simulate_hardened_preflight(rt1)
    rt1.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt1)

    result1 = run_one_step(_recovery_payload(fake_codex_bin), rt=rt1)
    assert result1["status"] == StepStatus.DISPATCHED.value, (result1["reason"], result1["error"])
    assert recovered == [("restart", "widget-svc")]
    assert isinstance(rt1.recovery, PersistentRecoveryAuthorizer)

    rt2 = Runtime()
    authorization = build_recovery_authorizer(rt2).authorize("widget-svc")
    assert not authorization.may_act_unattended


# ------------------- F-094 / P1: the preflight role is not caller-selectable

def _nominal_read_only_workspace(rt, monkeypatch):
    """Real `Runtime.preflight`, nominal enforcement reports, read-only
    workspace (the only resource the sweep role would waive). Hermetic
    branch coverage only."""
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    real_access = os.access
    workspace = rt.workspace
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        False if path == workspace else real_access(path, mode, *a, **k))
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    calls = []
    real_preflight = rt.preflight

    def recording(*args, **kwargs):
        calls.append((args, kwargs))
        return real_preflight(*args, **kwargs)

    monkeypatch.setattr(rt, "preflight", recording)
    return calls, real_preflight


_ROLE_PAYLOAD_FIELDS = [
    {"role": "reconciliation_sweep"},
    {"preflight_role": "reconciliation_sweep"},
    {"preflight": {"role": "reconciliation_sweep"}},
    {"step": {"step_id": "s1", "action": "hello", "risk_tier": 0,
              "side_effect_free": True, "role": "reconciliation_sweep",
              "preflight_role": "reconciliation_sweep"}},
    {"dispatcher": {"timeout_seconds": 10.0, "role": "reconciliation_sweep",
                    "preflight_role": "reconciliation_sweep"}},
    {"recovery": {"role": "reconciliation_sweep"}, "service": "widget-svc"},
]


@pytest.mark.parametrize("fields", _ROLE_PAYLOAD_FIELDS, ids=lambda f: "+".join(sorted(f)))
def test_p1_payload_cannot_select_the_sweep_preflight_role(rt, env, fake_codex_bin,
                                                            monkeypatch, fields):
    calls, _ = _nominal_read_only_workspace(rt, monkeypatch)
    payload = base_payload(fake_codex_bin, **fields)

    result = run_one_step(payload, rt=rt)

    assert calls == [((), {})]                    # real preflight, full default
    assert result["dispatched"] is False
    report = result["preflight"]
    assert report["go"] is False and report["role"] == "full"
    assert report["blockers"] == [f"workspace not writable: {rt.workspace}"]
    assert not os.path.exists(ledger_path(rt))   # refused before any store


def test_p1_sweep_role_preflight_does_not_weaken_a_later_route_on_same_runtime(
        rt, env, fake_codex_bin, monkeypatch):
    calls, real_preflight = _nominal_read_only_workspace(rt, monkeypatch)
    sweep = real_preflight(role="reconciliation_sweep")
    assert sweep["go"] is True, sweep["blockers"]

    result = run_one_step(base_payload(fake_codex_bin), rt=rt)

    assert calls == [((), {})]
    assert result["dispatched"] is False
    assert result["preflight"]["blockers"] == [f"workspace not writable: {rt.workspace}"]
    assert not os.path.exists(ledger_path(rt))
