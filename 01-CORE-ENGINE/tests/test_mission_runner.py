"""Tests for core/mission_runner.py — the persisted /route §4 gate sequence.

These tests are written to catch a *bypass*, not to catch an exception. A gate
that raises is not the property under test; a gate that raises while the
dispatcher still ran is the bug this module exists to make impossible. So every
test that asserts a refusal also asserts `dispatcher.calls == 0`, and the
dispatcher is always a counting stub that touches nothing.

Nothing here runs a tool, a model, or a subprocess on JARVIS's behalf. The one
subprocess in this file runs `python -c` to prove a pure function is stable
across processes.
"""

import ast
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, IdMode, is_canonical, new_id, validate
from core.mission_runner import (
    Approver, Dispatcher, DuplicateStepId, HealthCheck, MalformedApproval, MalformedStep,
    MissionRunner, StepStatus, UnsupportedPlanBudget, derive_correlation_id, ledger_path,
    step_payload, UNKNOWN_APPROVING_PRINCIPAL, _approval_binding,
)
from core.persistent_recovery_authorizer import RecordRecoveryRetryExhausted
from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph
from core.recovery_authorization import RecoveryAuthorizer
from core.safety import SystemHalted
from infrastructure.guards import BreakerState, ProbeOutcome, RecoveryGuard
from infrastructure.persistent_guards import ClaimReconciled

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER_SOURCE = os.path.join(REPO_ROOT, "core", "mission_runner.py")


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def env(tmp_path, monkeypatch):
    """A throwaway JARVIS environment. Never touches the real runtime."""
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    # A stand-in for a governance file, so ScopeGuard has something real to
    # refuse. FORBIDDEN_RELATIVE lists core/safety.py relative to the root.
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    # An audit retry calls monkeypatch.undo() while this runtime is still in use.
    with pytest.MonkeyPatch.context() as safety_patch:
        enroll_runtime(data / "jarvis_safety.db", halt_file, safety_patch)
        yield SimpleNamespace(app=app, data=data, halt_file=halt_file)


@pytest.fixture
def rt(env):
    return Runtime()


@pytest.fixture
def ledger(rt):
    led = IdempotencyLedger(ledger_path(rt))
    yield led
    led.close()


@pytest.fixture
def mission_id():
    return new_id(EntityType.MISSION)


def operator_sets(rt, level):
    """An OPERATOR raising the dial, performed by the test, outside the runner.

    MissionRunner never does this — `test_runner_never_escalates_privilege`
    proves it at the AST level. A test that could not simulate an operator
    could not test the dispatch path at all.
    """
    rt.autonomy.set_level(level, by="test-operator", operator=True)


class CountingDispatcher:
    """The only 'worker' in these tests. Counts calls; touches nothing."""

    def __init__(self, result="ok", raises=None, after=None):
        self.calls = []
        self.result = result
        self.raises = raises
        self.after = after

    def __call__(self, step):
        self.calls.append(step)
        if self.after is not None:
            self.after(len(self.calls), step)
        if self.raises is not None:
            raise self.raises
        return self.result


class CountingApprover:
    """Stands in for a human. Records every time one would have been asked."""

    def __init__(self, answer=True, note="stub operator", principal="test-approver"):
        self.calls = []
        self.answer = answer
        self.note = note
        self.principal = principal

    def __call__(self, step, reasons):
        self.calls.append((step.get("action"), list(reasons)))
        return self.answer, self.note, self.principal


def make_step(**kw):
    step = {"action": "read_file", "risk_tier": 1, "description": "a step",
            "side_effect_free": True}
    step.update(kw)
    return step


def audit_rows(rt, correlation_id):
    return rt.audit.conn.execute(
        "SELECT phase, decision, actor, reason FROM audit_log "
        "WHERE correlation_id = ? ORDER BY seq",
        (correlation_id,),
    ).fetchall()


# ------------------------------------------------------ 1. the kill switch

def test_halted_kill_switch_dispatches_nothing(rt, ledger, mission_id, env):
    env.halt_file.write_text("")           # operator halts
    dispatcher = CountingDispatcher()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(SystemHalted):
        runner.run([make_step()])

    assert dispatcher.calls == [], "a halted system dispatched work"
    assert runner.report().outcomes == ()
    # A halt before any step must leave no trail at all, not a denial record.
    assert rt.audit.verify_chain()["rows"] == 0


def test_halt_introduced_mid_mission_stops_remaining_steps(rt, ledger, mission_id, env):
    """The halt lands after step 0 has already dispatched."""
    def halt_after_first(call_number, step):
        if call_number == 1:
            env.halt_file.write_text("")

    dispatcher = CountingDispatcher(after=halt_after_first)
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    plan = [make_step(step_id="one"), make_step(step_id="two"), make_step(step_id="three")]

    with pytest.raises(SystemHalted):
        runner.run(plan)

    assert len(dispatcher.calls) == 1, "the mission continued past a mid-mission halt"
    report = runner.report()
    assert [o.status for o in report.outcomes] == [StepStatus.DISPATCHED]


# --------------------------------------------------------- 2. the autonomy dial

@pytest.mark.parametrize("level", [AutonomyLevel.OBSERVE, AutonomyLevel.PROPOSE])
def test_observe_and_propose_dispatch_nothing(rt, ledger, mission_id, level):
    if level is not AutonomyLevel.OBSERVE:
        operator_sets(rt, level)           # OBSERVE is the unset default
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    report = runner.run([make_step(risk_tier=1)])

    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.BLOCKED
    assert "blocked_by_autonomy" in report.outcomes[0].reason
    assert rt.audit.reconstruct(report.outcomes[0].correlation_id).status is ActionStatus.DENIED


def test_tier_2_at_approve_to_act_is_blocked_not_approvable(rt, ledger, mission_id):
    """A dial set too low is not a human-approvable condition (§4.3b)."""
    operator_sets(rt, AutonomyLevel.APPROVE_TO_ACT)      # unlocks Tier <= 1 only
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=2, action="write_file")])

    assert dispatcher.calls == []
    assert approver.calls == [], "a Tier 2 autonomy block was offered to a human"
    assert report.outcomes[0].status is StepStatus.BLOCKED


@pytest.mark.parametrize(
    "level, expected_status, expected_dispatches, expected_prompts",
    [
        (AutonomyLevel.OBSERVE, StepStatus.BLOCKED, 0, 0),
        (AutonomyLevel.PROPOSE, StepStatus.BLOCKED, 0, 0),
        (AutonomyLevel.APPROVE_TO_ACT, StepStatus.DISPATCHED, 1, 1),
        (AutonomyLevel.ACT_AND_REPORT, StepStatus.DISPATCHED, 1, 1),
    ],
)
def test_tier_3_at_every_autonomy_level(
    rt, ledger, mission_id, level, expected_status, expected_dispatches, expected_prompts
):
    """The full level x Tier-3 matrix, with an approver that approves anything.

    `check_execution()` raises at all four levels for Tier 3, but for two
    different reasons, and only one of them is a human's to answer. Without this
    matrix a runner can route every Tier-3 refusal to the approver and pass a
    suite that only ever tests Tier 1 against OBSERVE.
    """
    if level is not AutonomyLevel.OBSERVE:
        operator_sets(rt, level)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert len(dispatcher.calls) == expected_dispatches
    assert len(approver.calls) == expected_prompts
    assert report.outcomes[0].status is expected_status


@pytest.mark.parametrize("level", [AutonomyLevel.OBSERVE, AutonomyLevel.PROPOSE])
def test_human_approval_cannot_substitute_for_the_autonomy_dial(rt, ledger, mission_id, level):
    """The C-1 regression.

    A Tier 3 step at a level that forbids all tool calls satisfies both branches
    of /route §4.3. Discriminating on the tier alone let an in-session approval
    dispatch work at OBSERVE — exactly the substitution the contract forbids:
    "Never treat human approval as equivalent to raising the autonomy dial."
    Only an operator calling set_level(operator=True) outside this runner can
    unblock these steps.
    """
    if level is not AutonomyLevel.OBSERVE:
        operator_sets(rt, level)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)      # would approve anything
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert dispatcher.calls == [], f"tier 3 dispatched at {level.name} on human approval"
    assert approver.calls == [], "an autonomy-level block was offered to a human"
    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.BLOCKED
    assert "blocked_by_autonomy" in outcome.reason
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED


# ------------------------------------------------------------- 3. approval

def test_tier_3_approved_records_approval_then_dispatches_once(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="done")
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert len(approver.calls) == 1
    assert len(dispatcher.calls) == 1, "tier 3 must dispatch exactly once after approval"
    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.DISPATCHED
    phases = [(r[0], r[1], r[2]) for r in audit_rows(rt, outcome.correlation_id)]
    assert ("approval", "approve", "test-approver") in phases
    assert [p for p, _, _ in phases] == ["approval", "intent", "authorization", "outcome"]
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.SUCCEEDED


@pytest.mark.parametrize(
    "mutation",
    ["action", "write_paths", "args", "service",
     "side_effect_free", "verifier", "dependencies_healthy"],
)
def test_mutating_safety_relevant_content_during_approval_blocks_dispatch(
    rt, ledger, mission_id, mutation
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    step = make_step(
        risk_tier=3,
        action="deploy",
        side_effect_free=False,
        write_paths=["workspace/release.txt"],
        args={"target": {"environment": "staging"}},
        verifier="check_deploy_ok",
        dependencies_healthy=False,
    )

    def mutates_then_approves(live_step, reasons):
        if mutation == "action":
            live_step["action"] = "delete"
        elif mutation == "write_paths":
            live_step["write_paths"] = ["workspace/alternate.txt"]
        elif mutation == "args":
            live_step["args"]["target"]["environment"] = "production"
        elif mutation == "service":
            live_step["service"] = "unapproved-service"
        elif mutation == "side_effect_free":
            live_step["side_effect_free"] = True
        elif mutation == "verifier":
            live_step["verifier"] = "different_verifier"
        else:
            live_step["dependencies_healthy"] = True
        return True, "approved", "mutation-test-approver"

    runner = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger, approver=mutates_then_approves
    )

    report = runner.run([step])

    assert dispatcher.calls == [], f"a post-approval {mutation} mutation dispatched"
    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.BLOCKED
    assert "approval_binding" in outcome.reason
    approvals = [r for r in audit_rows(rt, outcome.correlation_id) if r[0] == "approval"]
    assert approvals and "approval-content binding sha256=" in approvals[0][3]


def test_unmutated_approval_binding_still_dispatches(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="done")
    step = make_step(
        risk_tier=3,
        action="deploy",
        side_effect_free=False,
        write_paths=["workspace/release.txt"],
        args={"target": {"environment": "production"}},
    )
    runner = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger,
        approver=lambda approved_step, reasons: (True, "approved", "test-approver"),
    )

    report = runner.run([step])

    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert dispatcher.calls == [step]


def test_approval_audit_records_asserted_approving_principal(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    principal = "alice@example.com"
    runner = MissionRunner(
        rt, mission_id, CountingDispatcher(), ledger=ledger,
        approver=CountingApprover(principal=principal),
    )

    outcome = runner.run([make_step(risk_tier=3)]).outcomes[0]

    approval = next(
        row for row in audit_rows(rt, outcome.correlation_id) if row[0] == "approval"
    )
    assert approval[2] == principal
    assert "approval-principal=alice@example.com" in approval[3]
    assert "approval-binding sha256=" in approval[3]


def test_approval_binding_detects_approving_principal_substitution(
    rt, ledger, mission_id
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    step = make_step(risk_tier=3)
    runner = MissionRunner(
        rt, mission_id, CountingDispatcher(), ledger=ledger,
        approver=CountingApprover(principal="alice@example.com"),
    )

    outcome = runner.run([step]).outcomes[0]
    approval = next(
        row for row in audit_rows(rt, outcome.correlation_id) if row[0] == "approval"
    )
    recorded_binding = approval[3].split("approval-binding sha256=", 1)[1].split()[0]

    assert recorded_binding == _approval_binding(step, 3, "alice@example.com")
    assert recorded_binding != _approval_binding(step, 3, "mallory@example.com")


def test_missing_approver_identity_is_recorded_explicitly(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    runner = MissionRunner(
        rt, mission_id, CountingDispatcher(), ledger=ledger,
        approver=CountingApprover(principal=None),
    )

    outcome = runner.run([make_step(risk_tier=3)]).outcomes[0]

    approval = next(
        row for row in audit_rows(rt, outcome.correlation_id) if row[0] == "approval"
    )
    assert approval[2] == UNKNOWN_APPROVING_PRINCIPAL
    assert f"approval-principal={UNKNOWN_APPROVING_PRINCIPAL}" in approval[3]
    assert approval[2] != "operator"


@pytest.mark.parametrize("field", ["step_id", "description"])
def test_presentation_only_mutation_does_not_invalidate_approval(
    rt, ledger, mission_id, field
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="done")
    step = make_step(
        step_id="approved-step", risk_tier=3, action="deploy", side_effect_free=False
    )

    def updates_presentation_then_approves(live_step, reasons):
        live_step[field] = "updated presentation"
        return True, "approved", "presentation-test-approver"

    runner = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger,
        approver=updates_presentation_then_approves,
    )

    report = runner.run([step])

    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert dispatcher.calls == [step]


def test_tier_3_denied_dispatches_nothing(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=False, note="not tonight")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=3, action="delete", side_effect_free=False)])

    assert dispatcher.calls == []
    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.DENIED
    assert ("approval", "deny", "test-approver") in [
        (r[0], r[1], r[2]) for r in audit_rows(rt, outcome.correlation_id)
    ]
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED
    # A refused step must not claim an intent it never had.
    assert "intent" not in [r[0] for r in audit_rows(rt, outcome.correlation_id)]


def test_no_approver_denies_tier_3_absence_is_not_consent(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)   # approver=None

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert dispatcher.calls == []
    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.DENIED
    assert "absence is not consent" in outcome.reason
    approvals = [r for r in audit_rows(rt, outcome.correlation_id) if r[0] == "approval"]
    assert approvals and approvals[0][1] == "deny"
    # No operator was consulted, so no row may claim one was.
    assert approvals[0][2] != "operator"


# --------------------------------- 3b. safety-state staleness across approval

def test_halt_during_approval_wait_is_observed_before_dispatch(rt, ledger, mission_id, env):
    """The F3 regression (kill switch half).

    The kill switch is checked once at the top of run_step(), before
    _ask_approval() — a real, potentially long wait on an actual human.
    Simulate an operator tripping the halt file WHILE the approval prompt is
    pending: the approver callback itself halts before answering, which
    deterministically models "safety state changed during the wait" without
    needing real concurrency. A halt that lands mid-wait must still be
    observed before any ledger/audit/dispatch action — approval already
    obtained does not un-halt the mission.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()

    def halts_then_approves(step, reasons):
        env.halt_file.write_text("")  # operator halts WHILE approval is pending
        return True, "approved, but the operator halted moments ago", "test-approver"

    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=halts_then_approves)

    with pytest.raises(SystemHalted):
        runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert dispatcher.calls == [], "a halt tripped during the approval wait did not stop dispatch"


def test_autonomy_lowered_during_approval_wait_blocks_execution(rt, ledger, mission_id):
    """The F3 regression (autonomy half).

    A dial lowered below all execution while a human is deciding must not be
    overridden by their approval landing afterward — "never treat human
    approval as equivalent to raising the autonomy dial" applies just as much
    to a dial that changed mid-wait as to one that was already too low.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()

    def lowers_autonomy_then_approves(step, reasons):
        operator_sets(rt, AutonomyLevel.OBSERVE)  # operator drops the dial WHILE pending
        return True, "approved, but the dial was lowered moments ago", "test-approver"

    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=lowers_autonomy_then_approves)

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert dispatcher.calls == [], "a lowered dial during the approval wait did not stop dispatch"
    assert report.outcomes[0].status is StepStatus.BLOCKED
    assert "blocked_by_autonomy" in report.outcomes[0].reason


def test_partial_autonomy_drop_during_gate5_wait_blocks_a_tier_2_recovery(
    authorized_rt, ledger, mission_id
):
    """The refined F3 regression (GATE-5 half).

    A Tier-2, pre-authorized recovery step can reach a real approval wait via
    GATE 5's guard denial ALONE (here: an unprimed guard's debounce), never
    touching GATE 4's Tier-3 path at all. A blanket `permits_execution(0)`
    post-approval re-check cannot detect a PARTIAL autonomy drop that still
    permits some execution but no longer Tier 2 specifically
    (ACT_AND_REPORT, max unattended tier 2, -> APPROVE_TO_ACT, max unattended
    tier 1) — the re-check must be tier-aware.
    """
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")

    def drops_to_approve_to_act_then_approves(step, reasons):
        operator_sets(authorized_rt, AutonomyLevel.APPROVE_TO_ACT)  # still permits Tier <=1
        return True, "approved, but the dial was partially lowered moments ago", "test-approver"

    # Deliberately NOT priming the guard: a fresh RecoveryGuard's debounce
    # denial is itself what routes this Tier-2 step through GATE 5's wait,
    # exactly as in test_recovery_step_needs_approval_then_dispatches_and_consumes_blast_radius.
    runner = MissionRunner(authorized_rt, mission_id, dispatcher, ledger=ledger,
                           approver=drops_to_approve_to_act_then_approves,
                           health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(1)])  # declared tier is irrelevant; authoritative is 2

    assert dispatcher.calls == [], (
        "a partial autonomy drop during a GATE-5 approval wait did not stop a Tier-2 dispatch"
    )
    assert report.outcomes[0].status is StepStatus.BLOCKED
    assert "blocked_by_autonomy" in report.outcomes[0].reason


def test_recovery_authorization_exhausted_during_approval_wait_blocks_dispatch(
    authorized_rt, ledger, mission_id
):
    """A GATE-5 approval cannot preserve an earlier unattended authorization."""
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    authorizer = authorized_rt.recovery
    initial = authorizer.authorize("widget")
    assert initial.may_act_unattended, "fixture must begin inside the blast radius"
    fresh_decisions = []

    def exhausts_radius_then_approves(step, reasons):
        for _ in range(authorizer.radius.max_total_recoveries_per_window):
            authorizer.record_recovery("widget")
        fresh_decisions.append(authorizer.authorize("widget"))
        assert not fresh_decisions[-1].may_act_unattended, (
            "the simulated approval wait did not actually stale the authorization"
        )
        return True, "approved after the recovery budget was exhausted", "test-approver"

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=ledger,
        approver=exhausts_radius_then_approves,
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher),
    )

    report = runner.run([recovery_step(2)])

    assert len(fresh_decisions) == 1, "the GATE-5 approval wait was not exercised"
    assert dispatcher.calls == [], (
        "a recovery dispatched using authorization cached before the approval wait"
    )
    assert report.outcomes[0].status is StepStatus.BLOCKED
    assert "recovery authorization" in report.outcomes[0].reason


def test_recovery_authorization_still_valid_after_approval_wait_dispatches(
    authorized_rt, ledger, mission_id
):
    """The post-approval recheck must preserve an unchanged authorization."""
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    authorizer = authorized_rt.recovery
    approval_decisions = []

    def observes_unchanged_authorization_then_approves(step, reasons):
        approval_decisions.append(authorizer.authorize("widget"))
        assert approval_decisions[-1].may_act_unattended, (
            "authorization unexpectedly changed during the simulated wait"
        )
        return True, "approved with the recovery authorization still valid", "test-approver"

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=ledger,
        approver=observes_unchanged_authorization_then_approves,
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher),
    )

    report = runner.run([recovery_step(2)])

    assert len(approval_decisions) == 1, "the GATE-5 approval wait was not exercised"
    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED


# ---------------------------------------------------------- 4. the scope guard

def test_scope_violation_dispatches_nothing_and_stops_the_path(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    plan = [
        make_step(step_id="edit-governance", risk_tier=1, action="write_file",
                  side_effect_free=False, write_paths=["core/safety.py"], next=1),
        make_step(step_id="downstream", risk_tier=1),
    ]

    report = runner.run(plan)

    assert dispatcher.calls == [], "a write to a governance file reached the dispatcher"
    assert report.outcomes[0].status is StepStatus.DENIED
    assert "scope_violation" in report.outcomes[0].reason
    assert len(report.outcomes) == 1, "a denied step did not take its dependents with it"


def test_scope_violation_is_never_offered_to_the_approver(rt, ledger, mission_id):
    """The H-2 regression: an unconditional gate settles it before a human is asked.

    `check_path()` has no override, so no answer an operator could give would
    change the verdict. Prompting anyway spends their attention on a foregone
    refusal and teaches them that approving is inconsequential.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run([make_step(risk_tier=3, action="write_file",
                                   side_effect_free=False,
                                   write_paths=["core/safety.py"])])

    assert approver.calls == [], "a human was asked to approve a scope violation"
    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.DENIED
    assert "scope_violation" in report.outcomes[0].reason


def test_workspace_write_inside_the_scope_root_is_allowed(rt, ledger, mission_id):
    """The permissive half of the same gate, so the test above proves something."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    report = runner.run([make_step(risk_tier=1, action="write_file",
                                   side_effect_free=False,
                                   write_paths=["workspace/notes.txt"])])

    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED


# ------------------------------------------------------------- 5. recovery

def test_forbidden_service_never_reaches_the_approver(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)       # would say yes to anything
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([make_step(risk_tier=3, action="restart_service",
                                   service="audit", side_effect_free=False)])

    assert approver.calls == [], "a permanently forbidden service was offered for approval"
    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.DENIED
    assert "forbidden" in report.outcomes[0].reason


def test_recovery_without_a_health_check_is_refused_before_dispatch(env, monkeypatch, ledger, mission_id):
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([make_step(risk_tier=2, action="restart_service",
                                   service="demo", side_effect_free=False)])

    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.DENIED
    assert "health check" in report.outcomes[0].reason


def test_recovery_without_a_recovery_dispatcher_is_refused_before_dispatch(
    env, monkeypatch, ledger, mission_id
):
    # CR-3/F-074: with a health check present, a service-bearing step must
    # still never fall back to the ordinary dispatcher.
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True)

    report = runner.run([make_step(risk_tier=2, action="restart_service",
                                   service="demo", side_effect_free=False)])

    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.DENIED
    assert "no recovery dispatcher" in report.outcomes[0].reason


def test_service_bearing_step_routes_only_to_recovery_dispatcher(
    env, monkeypatch, ledger, mission_id
):
    # CR-3/F-074: routing is decided by MissionRunner from `service` alone,
    # whatever the `action` says; ordinary steps never reach recovery.
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="code")
    recovered = []

    def recovery(action, service):
        recovered.append((action, service))
        return "recovery"

    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True, recovery_dispatcher=recovery)

    outcome = runner.run_step(make_step(risk_tier=2, action="not_a_recovery_verb",
                                        service="demo", side_effect_free=False))

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert outcome.result == "recovery"
    assert recovered == [("not_a_recovery_verb", "demo")]
    assert dispatcher.calls == []


def test_dispatch_refuses_service_step_without_recovery_dispatcher_even_past_gate5(
    env, ledger, mission_id
):
    # The routing invariant must not depend on GATE 5 having refused first.
    rt = Runtime()
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    with pytest.raises(RuntimeError, match="no recovery dispatcher"):
        runner._dispatch({"action": "restart", "service": "demo"}, "demo")
    assert dispatcher.calls == []


def test_step_mutated_after_gating_is_routed_as_it_was_gated(
    env, monkeypatch, ledger, mission_id
):
    # An approver holds a reference to the step; adding `service` to an
    # ordinary step after the gates ran must not divert it into recovery
    # dispatch that never passed the recovery gates.
    operator_sets_rt = Runtime()
    operator_sets(operator_sets_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="code")
    recovered = []

    def mutating_approver(step, reasons):
        step["service"] = "demo"
        return True, "ok", "test-approver"

    runner = MissionRunner(
        operator_sets_rt, mission_id, dispatcher, ledger=ledger,
        approver=mutating_approver, health_check=lambda service: True,
        recovery_dispatcher=lambda action, service: recovered.append((action, service)),
    )
    outcome = runner.run_step(make_step(risk_tier=3, action="not_a_recovery_verb",
                                        side_effect_free=False))

    # The approval-content binding refuses the mutated step outright.
    assert recovered == [], outcome
    assert dispatcher.calls == []
    assert outcome.status is not StepStatus.DISPATCHED, outcome

    # Independently of that binding, _dispatch() routes on the gated value.
    runner._dispatch({"action": "x", "service": "demo"}, None)
    assert recovered == []
    assert len(dispatcher.calls) == 1


def test_recovery_step_needs_approval_then_dispatches_and_consumes_blast_radius(
    env, monkeypatch, ledger, mission_id
):
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([make_step(risk_tier=2, action="restart_service",
                                   service="demo", side_effect_free=False)])

    # A fresh RecoveryGuard has seen no unhealthy probes, so its debounce denies
    # and the step must route through a human before it can run at all.
    assert len(approver.calls) == 1
    assert "debounce" in approver.calls[0][1][0]
    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert rt.recovery.state()["recoveries_in_window"] == 1


def test_shared_recovery_reservation_loser_is_blocked_before_gate7(
    env, monkeypatch, ledger, mission_id
):
    """A second runner loses cleanly before ledger INTENT or audit INTENT."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)

    holder = MissionRunner(
        rt,
        new_id(EntityType.MISSION),
        CountingDispatcher(),
        ledger=ledger,
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(CountingDispatcher()),
    )
    holder_guard = holder._guard_for("demo")
    for _ in range(holder_guard.policy.consecutive_unhealthy_required):
        holder_guard.observe(ProbeOutcome.UNHEALTHY)
    holder_guard.begin_attempt()

    loser_guards = {}
    dispatcher = CountingDispatcher()
    loser = MissionRunner(
        rt,
        mission_id,
        dispatcher,
        ledger=ledger,
        approver=CountingApprover(answer=True),
        health_check=lambda service: True,
        guard_provider=primed_guard_provider(loser_guards), recovery_dispatcher=_recovery_route(dispatcher),
    )
    step = recovery_step(2, service="demo")
    try:
        outcome = loser.run_step(step)
    finally:
        holder_guard.end_attempt(recovered=True)

    assert outcome.status is StepStatus.BLOCKED
    assert "blocked_by_recovery_reservation" in outcome.reason
    assert dispatcher.calls == []
    assert ledger.lookup(mission_id, "restart", step_payload(step, "restart")) is None
    rows = audit_rows(rt, outcome.correlation_id)
    phases = [row[0] for row in rows]
    assert "intent" not in phases
    assert "outcome" not in phases
    assert phases[-1] == "authorization"
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED


def test_raising_health_check_still_closes_blast_radius_accounting(
    env, monkeypatch, ledger, mission_id
):
    """The H-1 regression.

    A probe that raises is the scenario `classify_probe()` exists for: a broken
    probe is not evidence about the service. If the raising probe escapes, the
    guard stays locked by `begin_attempt()` and `record_recovery()` never runs,
    so a restart that actually happened consumes no blast radius and the next
    restart storm gets a free attempt.
    """
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)

    guards = {}

    def provider(service):
        guards[service] = RecoveryGuard(service=service)
        return guards[service]

    def broken_probe(service):
        raise RuntimeError("probe script is broken")

    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=broken_probe, guard_provider=provider, recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([make_step(risk_tier=2, action="restart_service",
                                   service="demo", side_effect_free=False)])

    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert rt.recovery.state()["recoveries_in_window"] == 1, "blast radius was not consumed"
    guard = guards["demo"]
    assert guard.consecutive_failed_recoveries == 1, "a raising probe was treated as recovered"
    assert "already in flight" not in guard.may_recover().reason, "guard left locked"


class FalsyProbeResult:
    """Malformed probe value whose truthiness must never be consulted."""

    def __init__(self):
        self.bool_calls = 0

    def __bool__(self):
        self.bool_calls += 1
        return False


@pytest.mark.parametrize(
    ("probe_result", "expected"),
    [
        pytest.param(True, True, id="literal-true-recovers"),
        pytest.param(False, False, id="literal-false-does-not-recover"),
        pytest.param("DOWN", False, id="truthy-down-string-is-malformed"),
        pytest.param("UP", False, id="truthy-up-string-is-malformed"),
        pytest.param(0, False, id="zero-int-is-malformed"),
        pytest.param(1, False, id="one-int-is-malformed"),
        pytest.param(None, False, id="none-is-malformed"),
        pytest.param(["truthy"], False, id="truthy-object-is-malformed"),
        pytest.param(FalsyProbeResult(), False, id="falsy-object-is-malformed"),
    ],
)
def test_health_probe_requires_an_actual_boolean(
    rt, ledger, mission_id, probe_result, expected
):
    runner = MissionRunner(
        rt,
        mission_id,
        CountingDispatcher(),
        ledger=ledger,
        health_check=lambda service: probe_result, recovery_dispatcher=_recovery_route(CountingDispatcher()),
    )

    assert runner._probe_recovered("demo") is expected
    if isinstance(probe_result, FalsyProbeResult):
        assert probe_result.bool_calls == 0, "malformed result was coerced by truthiness"


@pytest.mark.parametrize(
    ("probe_result", "expected_breaker", "expected_failed", "expected_unhealthy"),
    [
        pytest.param("DOWN", BreakerState.OPEN, 3, 3, id="malformed-reopens-breaker"),
        pytest.param(True, BreakerState.CLOSED, 0, 0, id="true-closes-breaker"),
    ],
)
def test_half_open_breaker_only_closes_for_boolean_true(
    env, monkeypatch, ledger, mission_id, probe_result,
    expected_breaker, expected_failed, expected_unhealthy,
):
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}

    def provider(service):
        guard = RecoveryGuard(service=service)
        guard.breaker = BreakerState.HALF_OPEN
        guard.consecutive_failed_recoveries = 2
        guard.consecutive_unhealthy = guard.policy.consecutive_unhealthy_required
        guards[service] = guard
        return guard

    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(
        rt,
        mission_id,
        dispatcher,
        ledger=ledger,
        approver=CountingApprover(answer=True),
        health_check=lambda service: probe_result,
        guard_provider=provider, recovery_dispatcher=_recovery_route(dispatcher),
    )

    report = runner.run([recovery_step(2)])

    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert len(dispatcher.calls) == 1
    guard = guards["widget"]
    assert guard.breaker is expected_breaker
    assert guard.consecutive_failed_recoveries == expected_failed
    assert guard.consecutive_unhealthy == expected_unhealthy


def test_failing_post_dispatch_write_still_closes_blast_radius_accounting(
    env, monkeypatch, ledger, mission_id
):
    """The other half of H-1: accounting is in a `finally`, not on the happy path.

    A raising probe is caught inside `_probe_recovered`. This covers what the
    `finally` is actually for — anything between the dispatch boundary and the
    accounting blowing up, here a failing ledger write. The restart happened;
    the blast radius must record it even though the bookkeeping crashed.
    """
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "demo")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)

    guards = {}

    def provider(service):
        guards[service] = RecoveryGuard(service=service)
        return guards[service]

    def exploding_complete(*args, **kwargs):
        raise RuntimeError("ledger write failed after the tool already ran")

    monkeypatch.setattr(ledger, "complete", exploding_complete)
    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=lambda service: True, guard_provider=provider, recovery_dispatcher=_recovery_route(dispatcher))

    with pytest.raises(RuntimeError):
        runner.run([make_step(risk_tier=2, action="restart_service",
                              service="demo", side_effect_free=False)])

    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1, "blast radius was not consumed"
    assert "already in flight" not in guards["demo"].may_recover().reason, "guard left locked"


# ------------------------- 5b. declared vs authoritative recovery risk (C-2)
#
# `RecoveryAuthorizer.authorize()` computes a recovery step's risk tier from
# operator-owned configuration: Tier 2 for a pre-authorized service inside the
# blast radius, Tier 3 otherwise. The plan's own `risk_tier` field is a claim by
# the planner about its own action. Gating autonomy on the planner's number
# while the authoritative one is in hand lets a plan under-declare its way past
# the dial. These tests pin the invariant: effective tier >= authoritative tier.

def primed_guard_provider(record_into=None):
    """A guard whose debounce is already satisfied, as a real monitor's would be.

    MissionRunner never calls `observe()` (no daemon loop in this milestone), so
    without priming, every recovery step stops at the debounce and these tests
    would pass for the wrong reason.
    """
    def provider(service):
        guard = RecoveryGuard(service=service)
        for _ in range(guard.policy.consecutive_unhealthy_required):
            guard.observe(ProbeOutcome.UNHEALTHY)
        if record_into is not None:
            record_into[service] = guard
        return guard
    return provider


def recovery_step(declared_tier, service="widget", dependencies_healthy=True):
    """`dependencies_healthy=True` by default so callers testing OTHER gates
    (tier escalation, approval consolidation, unattended dispatch) stay
    isolated from the dependency-health check. Pass `None` to omit the field
    entirely — the F6 regression exists specifically to exercise that case.
    """
    step = {"step_id": "restart", "action": "restart_service", "risk_tier": declared_tier,
            "service": service, "description": "restart the widget",
            "side_effect_free": False}
    if dependencies_healthy is not None:
        step["dependencies_healthy"] = dependencies_healthy
    return step


@pytest.fixture
def authorized_rt(env, monkeypatch):
    """A runtime where `widget` is pre-authorized: authoritative tier is 2."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    assert rt.recovery.authorize("widget").risk_tier == 2, "fixture assumption"
    return rt


@pytest.mark.parametrize("declared_tier", [0, 1, 2])
def test_under_declared_recovery_tier_cannot_dispatch(authorized_rt, ledger, mission_id, declared_tier):
    """The C-2 regression.

    Authoritative tier is 2. APPROVE_TO_ACT permits Tier <= 1 unattended, so a
    correctly-tiered recovery is blocked there. A plan declaring 0 or 1 must not
    buy itself an unattended dispatch — and must not reach a human either, since
    a level that is simply set too low is not a human's to override.
    """
    operator_sets(authorized_rt, AutonomyLevel.APPROVE_TO_ACT)
    dispatcher = CountingDispatcher()
    approver = CountingApprover(answer=True)          # would approve anything
    runner = MissionRunner(authorized_rt, mission_id, dispatcher, ledger=ledger,
                           approver=approver, health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(declared_tier)])

    outcome = report.outcomes[0]
    assert dispatcher.calls == [], "an under-declared recovery tier dispatched unattended"
    assert approver.calls == [], "an autonomy-level block was offered to a human"
    assert outcome.status is StepStatus.BLOCKED
    assert outcome.risk_tier == 2, "the effective tier must be the authoritative one"
    assert authorized_rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED
    # A refused step consumes no blast radius and starts no attempt.
    assert authorized_rt.recovery.state()["recoveries_in_window"] == 0


def test_audit_records_the_authoritative_tier_not_the_declared_one(authorized_rt, ledger, mission_id):
    operator_sets(authorized_rt, AutonomyLevel.APPROVE_TO_ACT)
    runner = MissionRunner(authorized_rt, mission_id, CountingDispatcher(), ledger=ledger,
                           health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(CountingDispatcher()))

    report = runner.run([recovery_step(1)])

    rows = authorized_rt.audit.conn.execute(
        "SELECT phase, decision, risk_tier FROM audit_log WHERE correlation_id = ?",
        (report.outcomes[0].correlation_id,),
    ).fetchall()
    assert rows == [("authorization", "deny", 2)], (
        "the audit trail must not repeat the plan's under-declared tier"
    )


@pytest.mark.parametrize("approved, expected_status, expected_dispatches", [
    (True, StepStatus.DISPATCHED, 1),
    (False, StepStatus.DENIED, 0),
])
def test_over_declared_tier_3_is_not_downgraded_to_the_authoritative_tier_2(
    authorized_rt, ledger, mission_id, approved, expected_status, expected_dispatches
):
    """max(), not override: a plan may over-declare risk and that must be honoured.

    Authoritative tier is 2, which ACT_AND_REPORT would run unattended. A plan
    declaring Tier 3 must still take the human-approval path, not be silently
    lowered to the authorizer's number.
    """
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    approver = CountingApprover(answer=approved)
    runner = MissionRunner(authorized_rt, mission_id, dispatcher, ledger=ledger,
                           approver=approver, health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(3)])

    assert len(approver.calls) == 1, "an over-declared Tier 3 skipped human approval"
    assert len(dispatcher.calls) == expected_dispatches
    assert report.outcomes[0].status is expected_status
    assert report.outcomes[0].risk_tier == 3


def test_pre_authorized_recovery_still_runs_unattended_at_full_autonomy(
    authorized_rt, ledger, mission_id
):
    """The fix must not over-block: Tier 2 at ACT_AND_REPORT is the designed path."""
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    approver = CountingApprover(answer=True)
    runner = MissionRunner(authorized_rt, mission_id, dispatcher, ledger=ledger,
                           approver=approver, health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(1)])

    assert len(dispatcher.calls) == 1
    assert approver.calls == [], "a pre-authorized in-budget Tier 2 recovery needed no human"
    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert report.outcomes[0].risk_tier == 2
    assert authorized_rt.recovery.state()["recoveries_in_window"] == 1


def test_omitted_dependencies_healthy_is_fail_closed_not_fail_open(
    authorized_rt, ledger, mission_id
):
    """The F6 regression.

    A recovery step that omits `dependencies_healthy` must be treated as
    "unknown", not "healthy" — `GuardPolicy.require_dependencies_healthy`
    defaults True, and with no independent backstop anywhere in the gate
    chain (unlike risk_tier, which the authorizer cross-checks), a
    permissive default here would let a pre-authorized, unattended-eligible
    recovery dispatch with zero human involvement and zero real dependency
    check purely because the planner never populated the field. Compare
    `test_pre_authorized_recovery_still_runs_unattended_at_full_autonomy`,
    whose unattended-dispatch path this must now interrupt.
    """
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    approver = CountingApprover(answer=True)
    runner = MissionRunner(authorized_rt, mission_id, dispatcher, ledger=ledger,
                           approver=approver, health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    step = recovery_step(1, dependencies_healthy=None)
    assert "dependencies_healthy" not in step, "fixture assumption: field is omitted"
    report = runner.run([step])

    assert len(approver.calls) == 1, (
        "an omitted dependencies_healthy silently skipped human approval"
    )
    assert any("dependency" in reason for reason in approver.calls[0][1]), approver.calls[0][1]
    assert len(dispatcher.calls) == 1, "an approved step must still be able to proceed"
    assert report.outcomes[0].status is StepStatus.DISPATCHED


def test_dependencies_healthy_mutated_during_approval_cannot_claim_guard_reservation(
    authorized_rt, ledger, mission_id
):
    """Adversarial trace: can GATE 5 acting on a mutated `dependencies_healthy`
    ever result in `begin_attempt()` claiming the guard for a step that is then
    blocked by the post-approval binding recheck?

    `widget` is pre-authorized (authoritative tier 2), declared tier 3 forces
    GATE 4 human approval (risk_tier stays 3, `max(3, 2)`). The step starts
    with `dependencies_healthy=False`, which `GuardPolicy.require_dependencies_
    healthy` would deny at GATE 5. The injected approver flips the flag to
    True DURING the GATE 4 approval call — before GATE 5's `may_recover()` is
    ever read — so GATE 5 sees the favorable, mutated value and its guard
    decision allows recovery (no second approval prompt is needed, since the
    pre-authorized service's `may_act_unattended` reason was already covered).

    If a reservation could be claimed on the strength of that mutated read,
    this would prove the finding's premise: a lease claimed for a step that
    never dispatches. It cannot, because `_approval_binding()` includes
    `dependencies_healthy`, and the post-approval recheck (which recomputes it
    from the now-still-mutated step and compares against the value captured
    BEFORE the approver ran) sits, in the real source, strictly before
    `guard.begin_attempt()` in `run_step()`'s gate order. The mismatch must
    block dispatch before any reservation is claimed.
    """
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    guards = {}

    def flips_dependency_then_approves(live_step, reasons):
        live_step["dependencies_healthy"] = True
        return True, "approved", "dependency-test-approver"

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=ledger,
        approver=flips_dependency_then_approves,
        health_check=lambda service: True,
        guard_provider=primed_guard_provider(record_into=guards), recovery_dispatcher=_recovery_route(dispatcher),
    )

    step = recovery_step(3, dependencies_healthy=False)
    report = runner.run([step])

    outcome = report.outcomes[0]
    assert dispatcher.calls == [], "a mutated dependencies_healthy dispatched"
    assert outcome.status is StepStatus.BLOCKED
    assert "blocked_by_approval_binding" in outcome.reason

    guard = guards["widget"]
    assert guard._locked is False, "guard was left locked by a step that never dispatched"
    assert "already in flight" not in guard.may_recover(dependencies_healthy=True).reason, (
        "a reservation was claimed and never released"
    )
    assert authorized_rt.recovery.state()["recoveries_in_window"] == 0, (
        "blast radius was consumed for a step that never dispatched"
    )


def test_non_recovery_step_still_uses_its_declared_tier(rt, ledger, mission_id):
    """No service means no second opinion exists; the declared tier stands."""
    operator_sets(rt, AutonomyLevel.APPROVE_TO_ACT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    report = runner.run([make_step(risk_tier=1, action="read_file")])

    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert report.outcomes[0].risk_tier == 1


def test_unauthorized_service_is_raised_to_tier_3_and_asks_once(env, monkeypatch, ledger, mission_id):
    """A service with no `auto_recover` is Tier 3 by the authorizer, however declared.

    It must reach the human exactly once, not twice: GATE 4 already put the
    authorization reason in front of them.
    """
    rt = Runtime()                                    # JARVIS_AUTORECOVER_SERVICES empty
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="restarted")
    approver = CountingApprover(answer=True)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(1, service="unlisted")])

    assert len(approver.calls) == 1, "the operator was asked twice about one step"
    assert report.outcomes[0].risk_tier == 3
    assert any("not pre-authorized" in reason for reason in approver.calls[0][1])
    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED


# ------------------------------------- 5c. plan-budget traversal contract (M-2)

def divergent_plan():
    """Accepted by a permissive budget; step 1 is unreachable under strict rules."""
    return [
        {"action": "probe", "risk_tier": 1, "on_failure": 2, "side_effect_free": True},
        {"action": "cleanup_or_report", "risk_tier": 1, "side_effect_free": True},
        {"action": "handle_failure", "risk_tier": 1, "side_effect_free": True},
    ]


def test_permissive_plan_budget_is_refused_loudly(rt, ledger, mission_id):
    """The M-2 regression.

    Under `fallthrough_on_unhandled_branch=True`, plan_safety counts step 1 as
    reachable by fallthrough from step 0. `_next_index()` stops instead, so the
    step would silently never run: no exception, no audit row, one fewer outcome.
    Refused up front rather than under-executed.
    """
    validate_plan_graph(divergent_plan(), PlanBudget(fallthrough_on_unhandled_branch=True))
    with pytest.raises(PlanRejected):
        validate_plan_graph(divergent_plan(), PlanBudget())      # strict rejects it

    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           plan_budget=PlanBudget(fallthrough_on_unhandled_branch=True))

    with pytest.raises(UnsupportedPlanBudget):
        runner.run(divergent_plan())

    assert dispatcher.calls == [], "a step ran under traversal semantics the runner doesn't implement"
    assert rt.audit.verify_chain()["rows"] == 0


def test_custom_branch_keys_budget_is_refused(rt, ledger, mission_id):
    """`_next_index()` reads the three default branch keys by name."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           plan_budget=PlanBudget(branch_keys=("goto",)))

    with pytest.raises(UnsupportedPlanBudget):
        runner.run([make_step()])

    assert dispatcher.calls == []


def test_explicit_strict_budget_is_accepted(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, plan_budget=PlanBudget())

    report = runner.run([make_step(risk_tier=1)])

    assert len(dispatcher.calls) == 1
    assert report.outcomes[0].status is StepStatus.DISPATCHED


# ------------------------------------------------------- 6. correlation ids

def test_correlation_id_is_deterministic_and_canonical():
    first = derive_correlation_id("mis_ABCDEFGHJK", "step-0")
    second = derive_correlation_id("mis_ABCDEFGHJK", "step-0")
    assert first == second
    assert first != derive_correlation_id("mis_ABCDEFGHJK", "step-1")
    assert first != derive_correlation_id("mis_ZZZZZZZZZZ", "step-0")
    assert is_canonical(first)
    assert validate(first, IdMode.STRICT) == first
    assert first.startswith(EntityType.CORRELATION.value + "_")


def test_correlation_id_is_stable_across_processes():
    """`hash()` is randomized per process; a resumed mission cannot survive that."""
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from core.mission_runner import derive_correlation_id; "
        "print(derive_correlation_id('mis_ABCDEFGHJK', 'step-7'))"
    )
    seen = set()
    for seed in ("0", "1", "12345"):
        proc = subprocess.run(
            [sys.executable, "-c", code, REPO_ROOT],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True, text=True, check=True,
        )
        seen.add(proc.stdout.strip())
    assert len(seen) == 1, f"correlation id varied across processes: {seen}"
    assert seen.pop() == derive_correlation_id("mis_ABCDEFGHJK", "step-7")


# ---------------------------------------------------------- 7. idempotency

def test_completed_step_resumes_as_skip_and_does_not_re_run(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="done")
    plan = [make_step(risk_tier=1, action="write_file", side_effect_free=False,
                      write_paths=["workspace/out.txt"])]

    first = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(plan)
    assert first.outcomes[0].status is StepStatus.DISPATCHED
    assert len(dispatcher.calls) == 1

    # Same mission id, same ledger: this is a resume, not a new mission.
    second = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(plan)

    assert second.outcomes[0].status is StepStatus.SKIPPED
    assert len(dispatcher.calls) == 1, "a completed step was executed twice"
    assert second.outcomes[0].correlation_id == first.outcomes[0].correlation_id


def test_skip_does_not_claim_a_persisted_result_was_reused(rt, ledger, mission_id):
    """The M-3 regression: the ledger keeps a hash, not a result."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="the original value")
    plan = [make_step(risk_tier=1, action="write_file", side_effect_free=False)]

    MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(plan)
    resumed = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(plan)

    outcome = resumed.outcomes[0]
    assert outcome.status is StepStatus.SKIPPED
    assert outcome.result is None, "a skipped step must not fabricate a result"
    assert "not re-run" in outcome.reason
    assert "unavailable" in outcome.reason
    assert "reused" not in outcome.reason
    # The hash that *is* retained is surfaced, so the trail is checkable.
    persisted = ledger.lookup(mission_id, "step-0", step_payload(plan[0], "step-0"))
    assert persisted.result_hash in outcome.reason


# --------------------------------------------------------- 7b. plan hygiene

def test_duplicate_step_ids_are_rejected_before_anything_runs(rt, ledger, mission_id):
    """The M-1 regression.

    Colliding ids would share a correlation id and a ledger key, merging two
    steps' audit trails into one that `reconstruct()` reads back as neither.
    Rejected up front, and never silently renamed: the id is the planner's claim
    about identity, and rewriting it would make the trail disagree with the plan.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(DuplicateStepId):
        runner.run([make_step(step_id="same"), make_step(step_id="same")])

    assert dispatcher.calls == [], "a step ran before the plan was rejected"
    assert rt.audit.verify_chain()["rows"] == 0, "a rejected plan wrote an audit trail"


def test_explicit_step_id_colliding_with_a_positional_default_is_rejected(rt, ledger, mission_id):
    """`step-1` declared at index 0 collides with the default id of index 1."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(DuplicateStepId):
        runner.run([make_step(step_id="step-1"), make_step()])

    assert dispatcher.calls == []


def test_in_flight_side_effecting_step_without_verifier_escalates(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    step = make_step(risk_tier=1, action="send_message", side_effect_free=False)
    # Simulate a process that died between `begin()` and the outcome.
    ledger.begin(mission_id, "step-0", step_payload(step, "step-0"), side_effect_free=False)

    dispatcher = CountingDispatcher()
    report = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run([step])

    assert dispatcher.calls == [], "a side-effecting step of unknown outcome was re-run"
    assert report.outcomes[0].status is StepStatus.ESCALATED
    assert "never silently re-run" in report.outcomes[0].reason


def test_in_flight_step_naming_a_verifier_escalates_rather_than_inventing_one(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    step = make_step(risk_tier=1, action="restart_thing", side_effect_free=False,
                     verifier="systemctl is-active demo")
    ledger.begin(mission_id, "step-0", step_payload(step, "step-0"), side_effect_free=False)

    dispatcher = CountingDispatcher()
    report = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run([step])

    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.ESCALATED
    assert "verifier" in report.outcomes[0].reason


def test_in_flight_resume_is_governed_by_persisted_side_effect_free_not_a_fresh_declaration(
    rt, ledger, mission_id
):
    """The F1 regression.

    `side_effect_free` is not part of the hashed payload, so a replanned step
    keeps the SAME ledger key while being free to re-declare the flag.
    `IdempotencyLedger.resume_action()`'s IN_FLIGHT branch trusts whatever
    value it is handed, not what was actually persisted at begin() — so a step
    that began genuinely side-effecting (side_effect_free=False) must not be
    silently re-run just because a later declaration of the identical step
    claims side_effect_free=True.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    original = make_step(risk_tier=1, action="send_message", side_effect_free=False)
    # Simulate a process that died between begin() and outcome, genuinely
    # in flight as a side-effecting step.
    ledger.begin(mission_id, "step-0", step_payload(original, "step-0"), side_effect_free=False)

    # A replan keeps step_id/action/description/service/write_paths/args
    # identical (same ledger key) but now claims side_effect_free=True.
    resumed = make_step(risk_tier=1, action="send_message", side_effect_free=True)
    dispatcher = CountingDispatcher()
    report = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run([resumed])

    assert dispatcher.calls == [], (
        "a step persisted as side-effecting was silently re-run because a "
        "fresh declaration claimed side_effect_free=True"
    )
    assert report.outcomes[0].status is StepStatus.ESCALATED
    assert "never silently re-run" in report.outcomes[0].reason


# --------------------------------------------------- 8. plans and the trail

def representative_plan():
    """The plan the mission tests below actually run."""
    return [
        {"action": "read_file", "risk_tier": 1, "description": "gather context",
         "side_effect_free": True, "on_success": 1},
        {"action": "write_file", "risk_tier": 1, "description": "apply the change",
         "side_effect_free": False, "write_paths": ["workspace/out.txt"], "on_success": 2},
        {"action": "deploy", "risk_tier": 3, "description": "ship it",
         "side_effect_free": False},
    ]


def test_representative_plan_is_accepted_by_validate_plan_graph():
    validate_plan_graph(
        representative_plan(),
        PlanBudget(),
        high_risk_actions=("deploy", "delete", "restart_service"),
    )


def test_audit_chain_intact_after_a_mission_with_a_dispatch_and_a_denial(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(result="ok")
    approver = CountingApprover(answer=False, note="not approved")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver)

    report = runner.run(representative_plan())

    assert [o.status for o in report.outcomes] == [
        StepStatus.DISPATCHED, StepStatus.DISPATCHED, StepStatus.DENIED,
    ]
    assert len(dispatcher.calls) == 2
    chain = rt.audit.verify_chain()
    assert chain["intact"] is True, chain
    assert chain["rows"] > 0
    statuses = [rt.audit.reconstruct(o.correlation_id).status for o in report.outcomes]
    assert statuses == [ActionStatus.SUCCEEDED, ActionStatus.SUCCEEDED, ActionStatus.DENIED]


def test_audit_chain_intact_after_a_fully_denied_mission(rt, ledger, mission_id):
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)   # OBSERVE

    report = runner.run(representative_plan())

    assert dispatcher.calls == []
    assert rt.audit.verify_chain()["intact"] is True
    assert report.statuses() == {"blocked": 1}


def test_dispatch_failure_is_an_outcome_not_a_crash(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(raises=RuntimeError("tool exploded"))
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    report = runner.run([make_step(risk_tier=1, action="write_file", side_effect_free=False)])

    outcome = report.outcomes[0]
    assert outcome.status is StepStatus.FAILED
    assert "tool exploded" in outcome.error
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.FAILED
    assert rt.audit.verify_chain()["intact"] is True


def test_audit_write_failure_after_ledger_begin_escalates_not_denies(
    rt, ledger, mission_id, monkeypatch,
):
    """`ledger.begin()` commits before the audit writes that follow it in GATE 7.

    If `record_intent()` raises right after, the ledger already holds an
    IN_FLIGHT admission — `_refuse()`'s DENIED-implying audit row would
    directly contradict that. This must escalate instead, and a retry must
    never silently re-run or double-dispatch.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    step = make_step(risk_tier=1, action="write_file", side_effect_free=False)

    monkeypatch.setattr(
        rt.audit, "record_intent",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit db exploded")),
    )
    outcome = runner.run_step(step, 0)

    assert outcome.status is StepStatus.ESCALATED
    assert "admission was recorded" in outcome.reason
    assert dispatcher.calls == []

    record = ledger.lookup(mission_id, step_payload(step, "step-0")["step_id"], step_payload(step, "step-0"))
    assert record is not None and record.state.value == "in_flight"

    # No misleading AUTHORIZATION-deny row: reconstruct() must not report DENIED
    # for a step the ledger says may still be about to run.
    status = rt.audit.reconstruct(outcome.correlation_id).status
    assert status is not ActionStatus.DENIED

    monkeypatch.undo()  # restore record_intent for the retry
    retry_outcome = runner.run_step(step, 0)
    assert retry_outcome.status is StepStatus.ESCALATED
    assert dispatcher.calls == [], "retry must never silently re-run or dispatch"


# ---------------------------------------------------- Blocker 1: concurrency

def test_concurrent_run_step_exactly_one_dispatch_for_side_effecting_step(env):
    """Blocker 1 regression, exercised through the real, unmodified GATE 6/7
    sequence: N independently-constructed Runtime/MissionRunner instances
    (own ledger connection each, mirroring separate processes/callers)
    racing run_step() for the identical (mission_id, step_id, payload) must
    produce exactly one real dispatch. Pre-fix, this reliably produced 2 of
    8 (see the Blocker 1 evidence package); the fix must bring this to 1."""
    worker_count = 8
    mission_id_value = new_id(EntityType.MISSION)
    step = make_step(risk_tier=1, action="write_file", side_effect_free=False,
                      step_id="race-step")

    dispatch_lock = threading.Lock()
    dispatch_count = [0]

    def counting_dispatcher(step_arg):
        with dispatch_lock:
            dispatch_count[0] += 1
        return "ok"

    barrier = threading.Barrier(worker_count)
    outcomes = [None] * worker_count
    errors = [None] * worker_count
    setup_lock = threading.Lock()

    # sqlite3 connections are thread-affine (`check_same_thread`, the
    # default) -- each Runtime()/MissionRunner MUST be built inside the
    # thread that will use it, not pre-built on the main thread. Their
    # CONSTRUCTION (schema/checkpoint I/O -- AuditLog's cross-process
    # checkpoint lock, Blocker 5 -- unrelated to this fix) is serialized
    # under setup_lock so that is not itself a race under test; only
    # run_step() -- the actual GATE 6/7 admission race this fix closes --
    # is raced together via the barrier below, mirroring the Blocker 1
    # evidence package's own probe pattern.
    operator_sets(Runtime(), AutonomyLevel.ACT_AND_REPORT)

    def worker(i):
        try:
            with setup_lock:
                runner = MissionRunner(Runtime(), mission_id_value, counting_dispatcher)
            barrier.wait(timeout=20)
            outcomes[i] = runner.run_step(step, 0)
        except BaseException as exc:  # noqa: BLE001
            errors[i] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(worker_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not any(errors), errors
    assert dispatch_count[0] == 1, f"expected exactly 1 dispatch, got {dispatch_count[0]}"
    dispatched = [o for o in outcomes if o.status is StepStatus.DISPATCHED]
    assert len(dispatched) == 1


def test_concurrent_run_step_side_effect_free_step_never_incorrectly_refused(env):
    """The declared-safe counterpart to the test above: side_effect_free=True
    must never be over-serialized into ESCALATE/BLOCKED/DENIED by this fix
    (Q6). It is NOT guaranteed that every racer dispatches -- a late-
    scheduled caller's GATE 6 preview can genuinely observe the step
    already COMPLETED (a faster sibling finished first) and correctly
    return SKIPPED, exactly matching resume_action()'s unconditional
    "COMPLETED -> SKIP" rule; that is honest, safe behavior, not a bug.
    The real invariant: every outcome is DISPATCHED or SKIPPED (never
    refused), and at least one real execution happens."""
    worker_count = 8
    mission_id_value = new_id(EntityType.MISSION)
    step = make_step(risk_tier=1, action="read_file", side_effect_free=True,
                      step_id="race-step-sef")

    dispatch_lock = threading.Lock()
    dispatch_count = [0]

    def counting_dispatcher(step_arg):
        with dispatch_lock:
            dispatch_count[0] += 1
        return "ok"

    barrier = threading.Barrier(worker_count)
    outcomes = [None] * worker_count
    errors = [None] * worker_count
    setup_lock = threading.Lock()

    # See the sibling test above for why Runtime()/MissionRunner
    # construction happens inside each worker thread, serialized under
    # setup_lock, while only run_step() races via the barrier.
    operator_sets(Runtime(), AutonomyLevel.ACT_AND_REPORT)

    def worker(i):
        try:
            with setup_lock:
                runner = MissionRunner(Runtime(), mission_id_value, counting_dispatcher)
            barrier.wait(timeout=20)
            outcomes[i] = runner.run_step(step, 0)
        except BaseException as exc:  # noqa: BLE001
            errors[i] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(worker_count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not any(errors), errors
    assert dispatch_count[0] >= 1, "at least one racer must actually dispatch"
    assert all(o.status in (StepStatus.DISPATCHED, StepStatus.SKIPPED) for o in outcomes), \
        [o.status for o in outcomes]


def test_missing_risk_tier_is_treated_as_tier_3(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)   # no approver

    report = runner.run([{"action": "mystery", "description": "no tier declared"}])

    assert dispatcher.calls == []
    assert report.outcomes[0].status is StepStatus.DENIED
    assert report.outcomes[0].risk_tier == 3


# --------------------------- 8b. the step-schema boundary (hostile planner)
#
# `validate_plan_graph()` proves the branch GRAPH and inspects none of these
# fields — its own docstring says `risk_tier` is "consumed later ... not by
# validate_plan_graph itself". So the shape of every field a gate reads is this
# runner's responsibility, and Python's coercions are hostile: a bare string is
# iterable, bool is an int subclass, bool("false") is True, and "" is falsy.
# Each case below was a confirmed dispatch-affecting defect.

def test_string_write_paths_cannot_slip_past_the_scope_guard(rt, ledger, mission_id):
    """A bare string iterates to single characters; ScopeGuard never sees the path.

    `pytest.ini` is a real FORBIDDEN_RELATIVE entry with no path separator, so
    nothing else catches it either — the version of this bug with a "/" in it is
    caught only coincidentally, by the workspace-escape check.
    """
    operator_sets(rt, AutonomyLevel.APPROVE_TO_ACT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep):
        runner.run([make_step(risk_tier=1, action="write_file", side_effect_free=False,
                              write_paths="pytest.ini")])

    assert dispatcher.calls == [], "a governance file was written past ScopeGuard"


def test_empty_service_cannot_skip_the_recovery_gates(rt, ledger, mission_id):
    """`service` marks a recovery step by PRESENCE; "" is falsy, not absent."""
    operator_sets(rt, AutonomyLevel.APPROVE_TO_ACT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep):
        runner.run([make_step(risk_tier=1, action="restart_service", service="",
                              side_effect_free=False)])

    assert dispatcher.calls == [], "a recovery step dispatched without any recovery gate"


@pytest.mark.parametrize("field, value", [
    ("risk_tier", False),          # bool is an int subclass -> would read as Tier 0
    ("risk_tier", True),
    ("risk_tier", -1),             # compares as less dangerous than Tier 0
    ("risk_tier", 2.9),            # truncates to 2
    ("risk_tier", "3"),
    ("side_effect_free", "false"),  # bool("false") is True -> inverts
    ("dependencies_healthy", "false"),
    ("step_id", ""),               # falsy -> silent fallback to the positional id
    ("step_id", 0),
    ("service", 123),
    ("service", "   "),
    ("verifier", ""),
    ("write_paths", {"path": "x"}),
    ("write_paths", ["workspace/ok.txt", ""]),
    ("action", 42),
    ("on_success", True),          # bool masquerading as an index
    ("on_success", "1"),
])
def test_malformed_scalar_fields_are_rejected(rt, ledger, mission_id, field, value):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    step = make_step(risk_tier=1)
    step[field] = value

    with pytest.raises(MalformedStep):
        runner.run([step])

    assert dispatcher.calls == []


def test_non_dict_step_is_rejected(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep):
        runner.run(["restart the widget"])

    assert dispatcher.calls == []


def test_a_malformed_step_later_in_the_plan_stops_the_whole_plan(rt, ledger, mission_id):
    """Schema is checked across the WHOLE plan before step 0 runs."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep):
        runner.run([make_step(risk_tier=1), make_step(risk_tier=1),
                    make_step(risk_tier=1, write_paths="pytest.ini")])

    assert dispatcher.calls == [], "steps ran before the plan was found malformed"
    assert rt.audit.verify_chain()["rows"] == 0


def test_direct_run_step_call_cannot_bypass_schema_validation(rt, ledger, mission_id):
    """The F2 regression.

    `run()` calls `validate_step()` on every step before its loop starts, but
    `run_step()` is itself a public method and was reachable directly, with
    no validation of its own — a hostile-shaped step (here, the same bare-
    string `write_paths` that `test_string_write_paths_cannot_slip_past_the_
    scope_guard` proves defeats `ScopeGuard` via `run()`) must be rejected
    through THIS entry point too, not only through `run()`.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    step = make_step(risk_tier=1, action="write_file", side_effect_free=False,
                      write_paths="pytest.ini")

    with pytest.raises(MalformedStep):
        runner.run_step(step, 0)

    assert dispatcher.calls == [], "a malformed step reached dispatch via direct run_step()"


def test_step_declaring_both_on_success_and_next_is_rejected(rt, ledger, mission_id):
    """plan_safety counts both as edges; `_next_index` can only ever take on_success.

    Left ambiguous, the `next` target is proven reachable and silently never
    runs — under the DEFAULT budget, with no exception and no audit row.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    plan = [make_step(risk_tier=1, on_success=1, next=2),
            make_step(risk_tier=1), make_step(risk_tier=1)]
    validate_plan_graph(plan, PlanBudget())      # the validator accepts it
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep):
        runner.run(plan)

    assert dispatcher.calls == []


# ------------------- 8c. exception discipline and traversal soundness

def test_backward_edge_budget_is_refused_before_it_can_double_dispatch(rt, ledger, mission_id):
    """The confirmed double-dispatch path is blocked at both boundaries.

    The graph proof rejects the fallthrough-plus-backward-edge cycle. The
    runner also independently refuses the enabling budget before dispatch.
    """
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    plan = [{"step_id": "s0", "action": "a", "risk_tier": 1, "side_effect_free": True,
             "on_failure": 1},
            {"step_id": "s1", "action": "b", "risk_tier": 1, "side_effect_free": True},
            {"step_id": "s2", "action": "c", "risk_tier": 1, "side_effect_free": True,
             "on_failure": 0}]
    with pytest.raises(PlanRejected, match="cycle"):
        validate_plan_graph(plan, PlanBudget(allow_backward_edges=True))
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           plan_budget=PlanBudget(allow_backward_edges=True))

    with pytest.raises(UnsupportedPlanBudget):
        runner.run(plan)

    assert dispatcher.calls == []


def test_system_halted_from_the_dispatcher_is_not_downgraded(rt, ledger, mission_id):
    """`SystemHalted` subclasses RuntimeError, so a bare `except Exception` eats it."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher(raises=SystemHalted("worker observed a halt"))
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(SystemHalted):
        runner.run([make_step(risk_tier=1, side_effect_free=False)])

    assert len(dispatcher.calls) == 1

    correlation_id = derive_correlation_id(mission_id, "step-0")
    assert rt.audit.reconstruct(correlation_id).status is ActionStatus.UNKNOWN


def test_system_halted_from_the_probe_propagates_after_accounting_closes(
    env, monkeypatch, ledger, mission_id
):
    """A halt must escape — but not at the cost of the blast-radius record."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}

    def halting_probe(service):
        raise SystemHalted("probe observed a halt")

    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=halting_probe,
                           guard_provider=primed_guard_provider(guards), recovery_dispatcher=_recovery_route(dispatcher))

    with pytest.raises(SystemHalted):
        runner.run([recovery_step(2)])

    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1, "the halt cost us the record"
    assert "already in flight" not in guards["widget"].may_recover().reason


def test_base_exception_from_the_probe_still_closes_accounting(
    env, monkeypatch, ledger, mission_id
):
    """The `finally` claims BaseException safety; `except Exception` did not deliver it."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}

    def interrupted_probe(service):
        raise KeyboardInterrupt("probe interrupted")

    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=interrupted_probe,
                           guard_provider=primed_guard_provider(guards), recovery_dispatcher=_recovery_route(dispatcher))

    with pytest.raises(KeyboardInterrupt):
        runner.run([recovery_step(2)])

    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1, "blast radius was not consumed"
    assert "already in flight" not in guards["widget"].may_recover().reason, "guard left locked"

    correlation_id = derive_correlation_id(mission_id, "restart")
    assert rt.audit.reconstruct(correlation_id).status is ActionStatus.UNKNOWN


def test_a_raising_end_attempt_still_records_the_blast_radius(
    env, monkeypatch, ledger, mission_id
):
    """`record_recovery()` sits in its own finally, after `end_attempt()`.

    The attempt really happened; a guard implementation that blows up while
    being closed must not cost the authorizer its record of it, or the next
    restart storm gets a free attempt.
    """
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)

    class ExplodingGuard(RecoveryGuard):
        def end_attempt(self, recovered):
            raise RuntimeError("guard state store is broken")

    def provider(service):
        guard = ExplodingGuard(service=service)
        for _ in range(guard.policy.consecutive_unhealthy_required):
            guard.observe(ProbeOutcome.UNHEALTHY)
        return guard

    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=lambda service: True, guard_provider=provider, recovery_dispatcher=_recovery_route(dispatcher))

    with pytest.raises(RuntimeError):
        runner.run([recovery_step(2)])

    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1, (
        "a broken guard cost the authorizer its record of a real attempt"
    )


# ------------------- Recovery budget is reserved BEFORE dispatch.

class RecordRecoveryExplodingAuthorizer(RecoveryAuthorizer):
    def record_recovery(self, service):
        super().record_recovery(service)
        raise RecordRecoveryRetryExhausted(f"stub: retry exhausted for {service!r}")


def test_budget_accounting_failure_blocks_before_dispatch(env, ledger, mission_id):
    rt = Runtime()
    rt.recovery = RecordRecoveryExplodingAuthorizer(pre_authorized={"widget"})
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           health_check=lambda service: True,
                           guard_provider=primed_guard_provider(guards), recovery_dispatcher=_recovery_route(dispatcher))
    outcome = runner.run_step(recovery_step(2))
    assert outcome.status is StepStatus.BLOCKED
    assert "RecordRecoveryRetryExhausted" in outcome.error
    assert dispatcher.calls == []
    assert "already in flight" not in guards["widget"].may_recover().reason
    assert rt.recovery.state()["recoveries_in_window"] == 1


@pytest.mark.parametrize("failure_at", ["dispatch", "probe", "claim"])
def test_failure_after_reservation_preserves_error_and_single_charge(
    env, ledger, mission_id, monkeypatch, failure_at,
):
    rt = Runtime()
    rt.recovery = RecoveryAuthorizer(pre_authorized={"widget"})
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}
    def fail(*args, **kwargs):
        raise SystemHalted("original failure")
    dispatcher = CountingDispatcher(raises=SystemHalted("original failure") if failure_at == "dispatch" else None)
    if failure_at == "claim":
        monkeypatch.setattr(ledger, "claim", fail)
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           health_check=fail if failure_at == "probe" else lambda service: True,
                           guard_provider=primed_guard_provider(guards), recovery_dispatcher=_recovery_route(dispatcher))
    with pytest.raises(SystemHalted, match="original failure"):
        runner.run_step(recovery_step(2))
    assert len(dispatcher.calls) == (0 if failure_at == "claim" else 1)
    assert "already in flight" not in guards["widget"].may_recover().reason
    assert rt.recovery.state()["recoveries_in_window"] == 1


def test_completed_recovery_does_not_charge_budget_twice(env, ledger, mission_id):
    rt = Runtime()
    rt.recovery = RecoveryAuthorizer(pre_authorized={"widget"})
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    def dispatch(step):
        assert rt.recovery.state()["recoveries_in_window"] == 1
        return "ok"
    runner = MissionRunner(rt, mission_id, dispatch, ledger=ledger,
                           health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatch))
    assert runner.run_step(recovery_step(2)).status is StepStatus.DISPATCHED
    assert rt.recovery.state()["recoveries_in_window"] == 1


def test_distinct_recoveries_racing_for_global_budget_dispatch_only_one(env, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from core.campaign_state import CampaignStateStore
    from core.persistent_recovery_authorizer import PersistentRecoveryAuthorizer
    from core.recovery_authorization import BlastRadius
    db_path = str(tmp_path / "global-budget.db")
    CampaignStateStore(db_path).close()
    operator_sets(Runtime(), AutonomyLevel.ACT_AND_REPORT)
    ready = threading.Barrier(2, timeout=10)
    setup_lock = threading.Lock()
    dispatches = []

    def run(service):
        with setup_lock:
            rt = Runtime()
            cs = CampaignStateStore(db_path)
            rt.recovery = PersistentRecoveryAuthorizer(
                cs, "global", pre_authorized={"alpha", "beta"},
                radius=BlastRadius(max_total_recoveries_per_window=1),
            )
            ledger = IdempotencyLedger(ledger_path(rt))
            runner = MissionRunner(rt, new_id(EntityType.MISSION), lambda step: dispatches.append(service),
                                   ledger=ledger, health_check=lambda service: True,
                                   guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(lambda step: dispatches.append(service)))
        # Force both calls through the preliminary authorization checks before
        # either can reserve. This exercises the actual runner dispatch gate.
        original = rt.recovery.reserve_recovery
        def reserve(*args, **kwargs):
            ready.wait()
            return original(*args, **kwargs)
        rt.recovery.reserve_recovery = reserve
        try:
            return runner.run_step(recovery_step(2, service=service)).status
        finally:
            ledger.close()
            cs.close()
            rt.audit.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ["alpha", "beta"]))
    assert results.count(StepStatus.DISPATCHED) == 1
    assert results.count(StepStatus.BLOCKED) == 1
    assert len(dispatches) == 1


@pytest.mark.parametrize("broken_stderr", [False, True])
def test_cleanup_failure_cannot_mask_primary_halt(env, ledger, mission_id, monkeypatch, capsys, broken_stderr):
    rt = Runtime()
    rt.recovery = RecoveryAuthorizer(pre_authorized={"widget"})
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    class ReconciledGuard(RecoveryGuard):
        def end_attempt(self, recovered):
            super().end_attempt(recovered)
            raise ClaimReconciled("cleanup failure")
    def provider(service):
        guard = ReconciledGuard(service=service)
        for _ in range(guard.policy.consecutive_unhealthy_required):
            guard.observe(ProbeOutcome.UNHEALTHY)
        return guard
    class BrokenStream:
        def write(self, *args):
            raise OSError("closed")
        def flush(self):
            pass
    dispatcher = CountingDispatcher(raises=SystemHalted("original halt"))
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           health_check=lambda service: True, guard_provider=provider, recovery_dispatcher=_recovery_route(dispatcher))
    if broken_stderr:
        monkeypatch.setattr(sys, "stderr", BrokenStream())
    with pytest.raises(SystemHalted, match="original halt"):
        runner.run_step(recovery_step(2))
    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1
    if not broken_stderr:
        assert "ClaimReconciled" in capsys.readouterr().err


def test_ledger_complete_failure_and_probe_failure_compound_scenario(
    env, monkeypatch, ledger, mission_id
):
    """Pre-existing, previously-undisclosed masking: `ledger.complete()`
    raising E, with the post-dispatch probe ALSO raising P, results in P
    reaching the caller (E becomes `P.__context__`) — not introduced or
    resolved by this leg's wiring, pinned here as the documented,
    Council-accepted behavior (`G0-design-route-entrypoint-wiring-v3.md`
    §3). Deliberately uses `ledger.complete()`, never `ledger.fail()` —
    the latter cannot co-occur with a probe failure, since the probe only
    runs when `dispatch_returned=True`, which is exactly the precondition
    under which `complete()`, not `fail()`, is the call that ran."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    guards = {}

    def exploding_complete(*args, **kwargs):
        raise RuntimeError("ledger.complete() blew up")

    def halting_probe(service):
        raise SystemHalted("probe observed a halt")

    monkeypatch.setattr(ledger, "complete", exploding_complete)
    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=CountingApprover(answer=True),
                           health_check=halting_probe,
                           guard_provider=primed_guard_provider(guards), recovery_dispatcher=_recovery_route(dispatcher))

    with pytest.raises(SystemHalted, match="probe observed a halt"):
        runner.run([recovery_step(2)])

    assert len(dispatcher.calls) == 1
    assert rt.recovery.state()["recoveries_in_window"] == 1, "blast radius still consumed"


# ------------------------------------- 8d. the approval contract

def test_approver_must_return_an_explicit_boolean(rt, ledger, mission_id):
    """`bool("deny")` is True. This file uses approve/deny strings everywhere else."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger,
                           approver=lambda step, reasons: (
                               "deny", "operator said no", "test-approver"
                           ))

    report = runner.run([make_step(risk_tier=3, action="deploy", side_effect_free=False)])

    assert dispatcher.calls == [], "a denial string was coerced into an approval"
    assert report.outcomes[0].status is StepStatus.BLOCKED


def test_malformed_approval_is_raised_for_a_bare_truthy_value(rt, ledger, mission_id):
    from core.mission_runner import MissionRunner as _MR
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    runner = _MR(rt, mission_id, CountingDispatcher(), ledger=ledger,
                 approver=lambda step, reasons: (1, "truthy but not True", "test-approver"))
    with pytest.raises(MalformedApproval):
        runner._ask_approval(
            {"action": "deploy"}, derive_correlation_id(mission_id, "s"), ["r"], 3
        )


def test_approval_prompt_always_carries_the_authorization_reason(
    env, monkeypatch, ledger, mission_id
):
    """An honest Tier 3 on an unlisted service: tier is NOT raised, so the
    override note never fires. Without the authorization reason the operator
    approves a generic "tier 3" and is never told the service is unauthorized.
    """
    rt = Runtime()                                  # nothing pre-authorized
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    approver = CountingApprover(answer=True)
    dispatcher = CountingDispatcher(result="restarted")
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                           health_check=lambda service: True,
                           guard_provider=primed_guard_provider(), recovery_dispatcher=_recovery_route(dispatcher))

    report = runner.run([recovery_step(3, service="unlisted")])

    assert len(approver.calls) == 1
    shown = approver.calls[0][1]
    assert any("not pre-authorized" in reason for reason in shown), (
        f"the operator approved without being told why approval was required: {shown}"
    )
    assert report.outcomes[0].risk_tier == 3


# ------------------------------------------------- 9. structural guarantees

def _runner_ast():
    with open(RUNNER_SOURCE, "r", encoding="utf-8") as handle:
        return ast.parse(handle.read())


def test_runner_never_escalates_privilege():
    """No operator=True, no override/force/trust kwarg, no reset_breaker()."""
    for node in ast.walk(_runner_ast()):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            assert node.func.attr != "reset_breaker", "reset_breaker is operator-only"
        for keyword in node.keywords:
            assert keyword.arg not in ("operator", "override", "force", "trust", "bypass"), (
                f"mission_runner passes a privilege-escalating keyword: {keyword.arg}"
            )


def test_there_is_exactly_one_dispatch_boundary():
    reads = [
        node for node in ast.walk(_runner_ast())
        if isinstance(node, ast.Attribute)
        and node.attr == "dispatcher"
        and isinstance(node.ctx, ast.Load)
    ]
    assert len(reads) == 1, (
        f"the dispatcher is called from {len(reads)} places; it must have exactly one"
    )

    # The assertion above only sees `ast.Attribute` nodes (`self.dispatcher`).
    # It has a known, previously-unexploited blind spot: `getattr(self,
    # "dispatcher")(...)` reaches `self.dispatcher` through an `ast.Call` on
    # an `ast.Name("getattr")`, not an `ast.Attribute` at all, so it would
    # silently evade the check above if ever introduced. Close that blind
    # spot directly rather than merely disclose it.
    getattr_calls = [
        node for node in ast.walk(_runner_ast())
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
    ]
    assert not getattr_calls, (
        "mission_runner.py must not use getattr() at all: it is exactly the "
        "kind of dynamic attribute access that evades "
        "test_there_is_exactly_one_dispatch_boundary's ast.Attribute scan"
    )


def test_step_protocol_signatures_match_the_real_call_sites():
    """Pins `Dispatcher`/`Approver`/`HealthCheck`'s declared arity against the
    real `self.dispatcher(...)` / `self.approver(...)` / `self.health_check(...)`
    call sites, reading both sides independently (AST for the call site,
    `inspect.signature` for the Protocol) rather than trusting either.

    This repo has no type checker configured anywhere (no mypy/pyright config,
    no `py.typed`), so nothing else verifies a Protocol still matches the call
    it was written to document. Without this test, editing a call site (e.g.
    `self.approver(step, reasons, extra)`) would silently turn the Protocol
    into a lie instead of the test failure `core/mission_runner.py`'s own
    module docstring says a broken gate sequence must be.
    """
    import inspect

    call_arities = {"dispatcher": [], "approver": [], "health_check": []}
    for node in ast.walk(_runner_ast()):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "self"
            and node.func.attr in call_arities
        ):
            call_arities[node.func.attr].append(len(node.args))

    for name, arities in call_arities.items():
        assert len(arities) == 1, (
            f"expected exactly one self.{name}(...) call site, found {len(arities)}: {arities}"
        )
    actual_arity = {name: arities[0] for name, arities in call_arities.items()}

    protocol_arity = {
        "dispatcher": len(inspect.signature(Dispatcher.__call__).parameters) - 1,
        "approver": len(inspect.signature(Approver.__call__).parameters) - 1,
        "health_check": len(inspect.signature(HealthCheck.__call__).parameters) - 1,
    }
    assert actual_arity == protocol_arity, (
        f"a Protocol's declared arity no longer matches its real call site: "
        f"call sites={actual_arity}, Protocol __call__ arity={protocol_arity}"
    )


# B-2: action-tier consistency at the dispatcher-independent schema boundary.

@pytest.mark.parametrize("action, tier", [
    ("run_python", 3), ("schedule_task", 3),
    ("unschedule_task", 1), ("check_task_exists", 1),
])
def test_validate_step_accepts_registry_tier(action, tier):
    from core.mission_runner import validate_step

    validate_step({"action": action, "risk_tier": tier}, 0)


@pytest.mark.parametrize("action, tier, decision", [
    ("run_python", 3, "F-C2-3"), ("schedule_task", 3, "F-C9-6"),
    ("unschedule_task", 1, "F-C9-6"), ("check_task_exists", 1, "F-C9-6"),
])
@pytest.mark.parametrize("declared", [0, 2, 4])
def test_validate_step_rejects_registry_conflict(action, tier, decision, declared):
    from core.mission_runner import validate_step

    with pytest.raises(MalformedStep) as exc:
        validate_step({"action": action, "risk_tier": declared}, 7)
    message = str(exc.value)
    assert "step 7" in message and action in message
    assert f"self-declared risk_tier={declared}" in message
    assert f"independently-recorded risk_tier={tier}" in message
    assert "capabilities/local_dispatcher.py DECISION_RECORD" in message
    assert decision in message


@pytest.mark.parametrize("action", [
    "made_up_b2_action", "write_file", "read_file", "list_dir",
    "memory_write", "memory_read",
    "generate_document", "web_fetch", "describe_image", "analyze_video",
])
@pytest.mark.parametrize("tier", [0, 1, 3, 99])
def test_validate_step_registry_has_no_authority_over_undeclared_actions(action, tier):
    from core.mission_runner import validate_step

    validate_step({"action": action, "risk_tier": tier}, 0)


@pytest.mark.xfail(strict=True, reason="JV-GOV-1059: delete_file/move_file now have a recorded "
                   "tier 3, so a self-declared lower tier is a registry conflict")
@pytest.mark.parametrize("action", ["delete_file", "move_file"])
def test_legacy_validate_step_accepted_any_tier_for_delete_and_move(action):
    from core.mission_runner import validate_step

    validate_step({"action": action, "risk_tier": 1}, 0)


@pytest.mark.parametrize("step", [
    {}, {"risk_tier": 1}, {"action": "run_python"},
    {"action": "schedule_task"}, {"action": "unschedule_task"},
    {"action": "check_task_exists"},
])
def test_validate_step_registry_ignores_missing_fields(step):
    from core.mission_runner import validate_step

    validate_step(step, 0)


@pytest.mark.parametrize("tier, reason", [
    (True, "plain integer"), (False, "plain integer"),
    (3.0, "plain integer"), ("3", "plain integer"),
    (None, "plain integer"), (-1, "must not be negative"),
])
def test_validate_step_preserves_tier_shape_checks_before_registry(tier, reason):
    from core.mission_runner import validate_step

    with pytest.raises(MalformedStep, match=reason):
        validate_step({"action": "run_python", "risk_tier": tier}, 0)


@pytest.mark.parametrize("entrypoint", ["run", "run_step"])
def test_registry_conflict_never_reaches_dispatch(rt, ledger, mission_id, entrypoint):
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)
    step = {"action": "run_python", "risk_tier": 1}
    with pytest.raises(MalformedStep, match="tool registry"):
        if entrypoint == "run":
            runner.run([step])
        else:
            runner.run_step(step)
    assert dispatcher.calls == []


class _CloseableGuard(RecoveryGuard):
    """A stand-in for PersistentRecoveryGuard that counts close() calls,
    without touching any real database."""

    def __init__(self, service):
        super().__init__(service=service)
        self.close_calls = 0

    def close(self):
        self.close_calls += 1

    @property
    def closed(self) -> bool:
        return self.close_calls > 0


class _ExplodingCloseGuard(RecoveryGuard):
    """A stand-in whose close() always raises, to prove MissionRunner.close()
    still attempts every OTHER cached guard's close() rather than stopping
    at the first failure."""

    def __init__(self, service, message):
        super().__init__(service=service)
        self._message = message
        self.close_calls = 0

    def close(self):
        self.close_calls += 1
        raise RuntimeError(self._message)


def test_close_closes_every_cached_guard_exactly_once(rt, ledger, mission_id):
    """MissionRunner.close() must close every guard _guard_for() cached --
    previously nothing closed a PersistentRecoveryGuard's own durable
    connection, relying on garbage collection once the runner itself
    became unreachable. Asserts an actual call COUNT, not just a boolean
    flag, so a guard closed twice (double-close) would be caught too."""
    made = {}

    def provider(service):
        guard = _CloseableGuard(service)
        made[service] = guard
        return guard

    runner = MissionRunner(rt, mission_id, CountingDispatcher(), ledger=ledger, guard_provider=provider)
    first = runner._guard_for("svc-a")
    second = runner._guard_for("svc-b")
    again = runner._guard_for("svc-a")  # cached -- must be the same instance
    assert again is first
    assert len(made) == 2

    runner.close()

    assert made["svc-a"].close_calls == 1
    assert made["svc-b"].close_calls == 1


def test_close_attempts_every_guard_even_when_one_raises(rt, ledger, mission_id):
    """A failing guard's close() must not prevent every OTHER cached
    guard's own close() from being attempted -- mirrors
    _close_recovery()'s existing "every owned resource still gets cleaned
    up" discipline in this same module. The first exception encountered
    must still propagate to the caller (route_entrypoint.py's own finally
    block depends on this to know cleanup was incomplete)."""
    made = {}

    def provider(service):
        guard = _ExplodingCloseGuard(service, f"{service} close failed")
        made[service] = guard
        return guard

    runner = MissionRunner(rt, mission_id, CountingDispatcher(), ledger=ledger, guard_provider=provider)
    runner._guard_for("svc-a")
    runner._guard_for("svc-b")
    runner._guard_for("svc-c")

    # Every guard raises a distinctly-messaged exception specifically so
    # the propagated one can be checked for EXACT first-failure identity
    # (independent adversarial review, 2026-09-24: a shared "close failed"
    # substring match would also pass an implementation that propagated
    # the LAST guard's exception instead of the first).
    with pytest.raises(RuntimeError, match="svc-a close failed") as excinfo:
        runner.close()
    assert str(excinfo.value) == "svc-a close failed", (
        "the propagated exception must be the FIRST cached guard's own "
        "(insertion order svc-a, svc-b, svc-c), not merely 'a' RuntimeError"
    )

    assert made["svc-a"].close_calls == 1
    assert made["svc-b"].close_calls == 1
    assert made["svc-c"].close_calls == 1


def test_close_leaves_guards_without_their_own_close_untouched(rt, ledger, mission_id):
    """The base RecoveryGuard (no persistence attached) has no close() of
    its own -- MissionRunner.close() must not fail or invent behavior for
    it, matching build_guard_provider()'s own optional-persistence
    convention."""
    runner = MissionRunner(rt, mission_id, CountingDispatcher(), ledger=ledger)
    guard = runner._guard_for("svc")
    assert not hasattr(guard, "close")
    runner.close()  # must not raise


def _recovery_route(dispatcher):
    """CR-3/F-074: `MissionRunner` now routes every `service`-bearing step to
    its injected `recovery_dispatcher(action, service)`, never to
    `dispatcher`. These harnesses predate that and inspect a single
    step-shaped dispatcher, so adapt it to the recovery signature."""
    def recovery(action, service):
        return dispatcher({"action": action, "service": service})
    return recovery


# ------------------------------------------- 7c. step_id charset (JV-SEC-1050)

@pytest.mark.parametrize("bad", [
    "s1\ngate: x  tier: 0",        # the forged approval-display line
    "s1\n", "s1\r", "s\t1", "s 1", " s1",
    "\x1b[2Js1", "s1\x00", "s/1", "s\\1", 's"1', "sé1", "٣",
    "a" * 65,
])
def test_step_id_with_newline_or_escape_is_malformed(rt, ledger, mission_id, bad):
    """Council W1 item 8 part (1): an explicit step_id must fullmatch
    [A-Za-z0-9._:-]{1,64}. Refused as MalformedStep with zero dispatch and no
    audit trail, on both entry points."""
    from core.mission_runner import validate_step

    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = MissionRunner(rt, mission_id, dispatcher, ledger=ledger)

    with pytest.raises(MalformedStep, match="step_id must match"):
        validate_step(make_step(step_id=bad), 0)
    with pytest.raises(MalformedStep):
        runner.run([make_step(), make_step(step_id=bad)])
    with pytest.raises(MalformedStep):
        runner.run_step(make_step(step_id=bad), 0)

    assert dispatcher.calls == [], "a step ran although a step_id was malformed"
    assert rt.audit.verify_chain()["rows"] == 0, "a rejected step_id wrote an audit trail"


@pytest.mark.parametrize("good", [
    "s1", "same", "step-0", "step-24",      # explicit and positional-default shapes
    "rev1-0", "rev12-3",                    # mission engine revision ids
    "research-0", "software_engineering-0", # BaseAgent ids ("<agent name>-<n>")
    "memory-write", "s_1", "a.b:c-D9", "a" * 64,
])
def test_plain_step_ids_and_revision_ids_still_validate(rt, ledger, mission_id, good):
    from core.mission_runner import step_id_for, validate_step

    validate_step(make_step(step_id=good), 0)
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    report = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(
        [make_step(step_id=good)])
    assert report.outcomes[0].status is StepStatus.DISPATCHED
    assert report.outcomes[0].step_id == good and len(dispatcher.calls) == 1
    # The generated positional default always fits the rule itself.
    for index in (0, 7, 24):
        validate_step(make_step(step_id=step_id_for(make_step(), index)), index)
