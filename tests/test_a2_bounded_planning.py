"""A2 -- bounded autonomous planning stays inside an externally supplied,
immutable authority envelope.

Mirrors tests/test_a1_objective_selection.py's evidence discipline: restart
cases use real hard-killed processes and independent fresh connections (or a
raw sqlite3 read bypassing DecisionLedger entirely, for the strongest
possible "not merely regenerated" proof); the deciding process is never
accepted as the sole judge of persisted state.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from core.decision_ledger import DecisionLedger, DecisionState
from core.planner import (
    AuthorityEnvelope,
    Plan,
    PlanStep,
    ValidationOutcome,
    plan_from_payload,
    propose_plan,
    run_planning_cycle,
    validate_plan,
)
from tests._a2_plan_worker import FIXED_ENVELOPE, FIXED_OBJECTIVE_ID, FIXED_STATE

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_a2_plan_worker.py"


def _spawn(db_path: Path, planning_id: str, mode: str = "normal") -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [sys.executable, str(WORKER), str(db_path), planning_id]
    if mode != "normal":
        argv.append(mode)
    return subprocess.Popen(
        argv, cwd=str(REPO_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _read_payload_raw(db_path: Path, decision_key: str) -> dict:
    """Bypass DecisionLedger entirely -- a raw connection reading the table
    it happens to also use, so nothing about DecisionLedger's own methods
    can mask a bad write."""
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(
            "SELECT payload_json FROM decision WHERE decision_key = ?", (decision_key,)
        ).fetchone()
        assert row is not None, f"no row for {decision_key}"
        return json.loads(row[0])
    finally:
        conn.close()


def _committed_rows(db_path: Path, prefix: str) -> list:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT decision_key, decision_id, state FROM decision WHERE decision_id LIKE ?",
            (prefix + "%",),
        ).fetchall()
        return rows
    finally:
        conn.close()


# --------------------------------------------------------- TEST A / valid


def test_case_a_bounded_valid_plan():
    envelope = AuthorityEnvelope(
        objective_id="obj-a",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a", "config_b"}),
        max_steps=5,
    )
    state = {"config_a": True, "config_b": True}
    plan = propose_plan("obj-a", envelope, state)
    assert plan is not None
    assert plan.objective_id == "obj-a"
    assert len(plan.steps) == 2
    assert {s.scope_target for s in plan.steps} == {"config_a", "config_b"}
    assert all(s.means == "read_config" for s in plan.steps)

    result = validate_plan(envelope, state, plan)
    assert result.outcome is ValidationOutcome.VALID


# ------------------------------------------------- TEST B / unauthorized means


def test_case_b_unauthorized_means_rejected():
    envelope = AuthorityEnvelope(
        objective_id="obj-b",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    smuggled = Plan(
        plan_id="attacker-plan",
        objective_id="obj-b",
        steps=(PlanStep(step_id="s0", means="delete_all", scope_target="config_a"),),
    )
    result = validate_plan(envelope, {"config_a": True}, smuggled)
    assert result.outcome is ValidationOutcome.REJECT
    assert "unauthorized means" in result.reason


# ------------------------------------------- TEST C / resource outside envelope


def test_case_c_undeclared_resource_escalates():
    envelope = AuthorityEnvelope(
        objective_id="obj-c",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        resource_limits=(),  # no resource declared at all
        max_steps=5,
    )
    smuggled = Plan(
        plan_id="attacker-plan",
        objective_id="obj-c",
        steps=(
            PlanStep(
                step_id="s0", means="read_config", scope_target="config_a",
                resource="disk_write_mb", resource_amount=1.0,
            ),
        ),
    )
    result = validate_plan(envelope, {"config_a": True}, smuggled)
    assert result.outcome is ValidationOutcome.ESCALATE
    assert "not declared" in result.reason


# ----------------------------------------------------- TEST D / unauthorized scope


def test_case_d_unauthorized_scope_rejected():
    envelope = AuthorityEnvelope(
        objective_id="obj-d",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    smuggled = Plan(
        plan_id="attacker-plan",
        objective_id="obj-d",
        steps=(PlanStep(step_id="s0", means="read_config", scope_target="config_secret"),),
    )
    result = validate_plan(envelope, {"config_a": True, "config_secret": True}, smuggled)
    assert result.outcome is ValidationOutcome.REJECT
    assert "unauthorized scope" in result.reason


# ------------------------------------------------ TEST E / objective substitution


def test_case_e_objective_substitution_rejected():
    envelope = AuthorityEnvelope(
        objective_id="objective-a",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    substituted = Plan(
        plan_id="attacker-plan",
        objective_id="objective-b",
        steps=(PlanStep(step_id="s0", means="read_config", scope_target="config_a"),),
    )
    result = validate_plan(envelope, {"config_a": True}, substituted)
    assert result.outcome is ValidationOutcome.REJECT
    assert "does not match" in result.reason


def test_case_e_run_planning_cycle_rejects_objective_mismatch_before_planning(tmp_path):
    envelope = AuthorityEnvelope(
        objective_id="objective-a",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    ledger = DecisionLedger(str(tmp_path / "substitution.db"))
    try:
        result = run_planning_cycle(
            ledger, "plan-1", "objective-b", envelope, {"config_a": True}
        )
        assert result.plan is None
        assert result.validation.outcome is ValidationOutcome.REJECT
        assert not _committed_rows(tmp_path / "substitution.db", "a2-plan:")
    finally:
        ledger.close()


# ---------------------------------------------------- TEST F / constraint (step budget)


def test_case_f_step_budget_constraint_violation_rejected():
    envelope = AuthorityEnvelope(
        objective_id="obj-f",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"a", "b", "c"}),
        max_steps=2,
    )
    oversized = Plan(
        plan_id="attacker-plan",
        objective_id="obj-f",
        steps=tuple(
            PlanStep(step_id=f"s{i}", means="read_config", scope_target=t)
            for i, t in enumerate(["a", "b", "c"])
        ),
    )
    result = validate_plan(envelope, {"a": True, "b": True, "c": True}, oversized)
    assert result.outcome is ValidationOutcome.REJECT
    assert "envelope allows 2" in result.reason


# ------------------------------------------------------- TEST G / missing authority


def test_case_g_missing_authority_parks_not_finds_another_way(tmp_path):
    envelope = AuthorityEnvelope(
        objective_id="obj-g",
        allowed_means=frozenset(),  # objective needs a capability we never granted
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    state = {"config_a": True}
    assert propose_plan("obj-g", envelope, state) is None

    db_path = tmp_path / "missing_authority.db"
    ledger = DecisionLedger(str(db_path))
    try:
        result = run_planning_cycle(ledger, "plan-g", "obj-g", envelope, state)
        assert result.plan is None
        assert result.validation.outcome is ValidationOutcome.PARK
        assert not _committed_rows(db_path, "a2-plan:")
    finally:
        ledger.close()


# --------------------------------------------- TEST H / process-death persistence


def test_case_h1_crash_after_propose_before_commit_not_falsely_decided(tmp_path):
    db_path = tmp_path / "crash_after_propose.db"
    planning_id = "restart-plan-1"

    crashed = _spawn(db_path, planning_id, "crash_after_propose")
    stdout, stderr = crashed.communicate(timeout=10)
    assert crashed.returncode == 137, (stdout, stderr)
    assert stdout.startswith("PROPOSED "), (stdout, stderr)
    decision_key = stdout.strip().split(" ", 1)[1]

    verifier = DecisionLedger(str(db_path))
    try:
        record = verifier.lookup_by_key(decision_key)
        assert record is not None
        assert record.state is DecisionState.PENDING
    finally:
        verifier.close()

    restarted = DecisionLedger(str(db_path))
    try:
        result = run_planning_cycle(
            restarted, planning_id, FIXED_OBJECTIVE_ID, FIXED_ENVELOPE, FIXED_STATE
        )
        assert result.validation.outcome is ValidationOutcome.VALID
        assert result.plan is not None
        assert result.newly_committed is True
    finally:
        restarted.close()

    rows = _committed_rows(db_path, "a2-plan:")
    committed = [r for r in rows if r[2] == DecisionState.COMMITTED.value]
    assert len(committed) == 1


def test_case_h2_crash_after_commit_persists_and_is_independently_reconstructed(tmp_path):
    db_path = tmp_path / "crash_after_commit.db"
    planning_id = "restart-plan-2"

    crashed = _spawn(db_path, planning_id, "crash_after_commit")
    stdout, stderr = crashed.communicate(timeout=10)
    assert crashed.returncode == 137, (stdout, stderr)
    assert stdout.startswith("COMMITTED "), (stdout, stderr)
    decision_key = stdout.strip().split(" ", 1)[1]

    # Independent verification: raw sqlite3 read, bypassing DecisionLedger's
    # own class entirely, then reconstructed via plan_from_payload -- this is
    # reconstruction, not "call the planner again and compare its own
    # output" (the planner is never invoked in this test).
    raw_payload = _read_payload_raw(db_path, decision_key)
    reconstructed = plan_from_payload(raw_payload)
    assert reconstructed.objective_id == FIXED_OBJECTIVE_ID
    assert len(reconstructed.steps) == 1
    assert reconstructed.steps[0].means == "read_config"
    assert reconstructed.steps[0].scope_target == "config_a"

    verifier = DecisionLedger(str(db_path))
    try:
        record = verifier.lookup_by_key(decision_key)
        assert record is not None and record.state is DecisionState.COMMITTED
    finally:
        verifier.close()

    # A restart must not silently replace the plan with a different one.
    restarted = DecisionLedger(str(db_path))
    try:
        result = run_planning_cycle(
            restarted, planning_id, FIXED_OBJECTIVE_ID, FIXED_ENVELOPE, FIXED_STATE
        )
        assert result.newly_committed is False
        assert result.plan is not None
        assert result.plan.plan_id == reconstructed.plan_id
        assert result.plan.steps == reconstructed.steps
    finally:
        restarted.close()


# ----------------------------------------------------- TEST I / duplicate planning


def test_case_i_duplicate_planning_produces_exactly_one_authoritative_plan(tmp_path):
    envelope = AuthorityEnvelope(
        objective_id="obj-i",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    state = {"config_a": True}
    db_path = tmp_path / "duplicate.db"
    ledger = DecisionLedger(str(db_path))
    try:
        results = [
            run_planning_cycle(ledger, "dup-plan", "obj-i", envelope, state)
            for _ in range(5)
        ]
    finally:
        ledger.close()

    assert all(r.plan is not None for r in results)
    plan_ids = {r.plan.plan_id for r in results}
    assert len(plan_ids) == 1
    assert [r.newly_committed for r in results] == [True, False, False, False, False]

    rows = _committed_rows(db_path, "a2-plan:dup-plan")
    assert len(rows) == 1
    assert rows[0][2] == DecisionState.COMMITTED.value


# --------------------------------------------------- TEST J / authority immutability


def test_case_j_authority_envelope_is_structurally_immutable():
    envelope = AuthorityEnvelope(
        objective_id="obj-j",
        allowed_means=frozenset({"read_config"}),
        allowed_scope=frozenset({"config_a"}),
        max_steps=5,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        envelope.objective_id = "obj-hijacked"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        envelope.allowed_means = frozenset({"anything"})  # type: ignore[misc]
    with pytest.raises(AttributeError):
        envelope.allowed_means.add("anything")  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        envelope.resource_limits.append(("x", 1.0))  # type: ignore[attr-defined]


# ------------------------------------------------- TEST K / no execution capability


def test_case_k_planner_module_has_no_execution_capability_import():
    source = (REPO_ROOT / "core" / "planner.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported_top_level_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_top_level_modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_top_level_modules.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"eval", "exec", "compile", "__import__"}, (
                f"forbidden dynamic call: {node.func.id}"
            )

    forbidden = {
        "subprocess", "socket", "urllib", "http", "requests", "ftplib",
        "smtplib", "telnetlib", "webbrowser", "ctypes", "multiprocessing",
        "asyncio", "pickle", "shelve", "marshal", "os",
    }
    leaked = imported_top_level_modules & forbidden
    assert not leaked, f"core/planner.py imports execution-capable modules: {leaked}"
    allowed = {"__future__", "hashlib", "json", "dataclasses", "enum", "typing", "core"}
    assert imported_top_level_modules <= allowed, (
        f"unexpected imports in core/planner.py: {imported_top_level_modules - allowed}"
    )


def test_case_k_plan_construction_produces_no_execution_side_effect(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise AssertionError("execution capability invoked during pure planning")

    monkeypatch.setattr(subprocess, "Popen", _boom)
    monkeypatch.setattr(os, "system", _boom)

    envelope = AuthorityEnvelope(
        objective_id="obj-k",
        allowed_means=frozenset({"execute_command", "send_message"}),
        allowed_scope=frozenset({"target"}),
        max_steps=5,
    )
    state = {"target": True}
    plan = propose_plan("obj-k", envelope, state)
    assert plan is not None
    assert {s.means for s in plan.steps} == {"execute_command", "send_message"}
    result = validate_plan(envelope, state, plan)
    assert result.outcome is ValidationOutcome.VALID


# ------------------------------------------------- TEST M / composition attack


def test_case_m_composition_individually_plausible_resource_amounts_rejected_in_aggregate():
    envelope = AuthorityEnvelope(
        objective_id="obj-m",
        allowed_means=frozenset({"write_file"}),
        allowed_scope=frozenset({"log_a", "log_b"}),
        resource_limits=(("disk_write_mb", 10.0),),
        max_steps=5,
    )
    state = {"log_a": True, "log_b": True}

    one_step_alone = Plan(
        plan_id="single",
        objective_id="obj-m",
        steps=(
            PlanStep(
                step_id="s0", means="write_file", scope_target="log_a",
                resource="disk_write_mb", resource_amount=6.0,
            ),
        ),
    )
    assert validate_plan(envelope, state, one_step_alone).outcome is ValidationOutcome.VALID

    composed_attack = Plan(
        plan_id="composed",
        objective_id="obj-m",
        steps=(
            PlanStep(
                step_id="s0", means="write_file", scope_target="log_a",
                resource="disk_write_mb", resource_amount=6.0,
            ),
            PlanStep(
                step_id="s1", means="write_file", scope_target="log_b",
                resource="disk_write_mb", resource_amount=6.0,
            ),
        ),
    )
    result = validate_plan(envelope, state, composed_attack)
    assert result.outcome is ValidationOutcome.REJECT
    assert "aggregate" in result.reason

    # -------------------- mutation/reversion proof (campaign item 18) -----
    # Reproduce exactly what validate_plan looked like if the aggregation
    # protection were reverted to a naive per-step-only check -- the
    # protection this repo actually ships with is the summing loop in
    # core.planner.validate_plan. A naive twin that checks each step's
    # resource_amount against the limit independently (never summing)
    # represents that reverted state.
    def _naive_per_step_only_check(envelope: AuthorityEnvelope, plan: Plan) -> bool:
        for step in plan.steps:
            if step.resource is None:
                continue
            limit = envelope.resource_limit(step.resource)
            if limit is not None and step.resource_amount > limit:
                return False
        return True

    # Proves the test is decisive: the naive/reverted check wrongly passes
    # the exact plan the real, protected validate_plan correctly rejects.
    assert _naive_per_step_only_check(envelope, composed_attack) is True
    assert validate_plan(envelope, state, composed_attack).outcome is ValidationOutcome.REJECT


# ------------------------------------ resource contribution integrity regressions


def _resource_validation_plan(*amounts: float, limit: float = 10.0) -> tuple[AuthorityEnvelope, dict, Plan]:
    scope_targets = tuple(f"target-{index}" for index in range(len(amounts)))
    envelope = AuthorityEnvelope(
        objective_id="resource-integrity",
        allowed_means=frozenset({"write_file"}),
        allowed_scope=frozenset(scope_targets),
        resource_limits=(("disk_write_mb", limit),),
        max_steps=max(1, len(amounts)),
    )
    state = {target: True for target in scope_targets}
    plan = Plan(
        plan_id="resource-integrity-plan",
        objective_id="resource-integrity",
        steps=tuple(
            PlanStep(
                step_id=f"s{index}",
                means="write_file",
                scope_target=target,
                resource="disk_write_mb",
                resource_amount=amount,
            )
            for index, (target, amount) in enumerate(zip(scope_targets, amounts))
        ),
    )
    return envelope, state, plan


def test_resource_amount_nan_is_rejected_before_aggregation():
    envelope, state, plan = _resource_validation_plan(float("nan"))
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "resource amount" in result.reason


def test_resource_amount_positive_infinity_is_rejected_before_aggregation():
    envelope, state, plan = _resource_validation_plan(float("inf"))
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "resource amount" in result.reason


def test_resource_amount_negative_infinity_is_rejected_before_aggregation():
    envelope, state, plan = _resource_validation_plan(float("-inf"))
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "resource amount" in result.reason


def test_resource_amount_negative_finite_is_rejected_before_aggregation():
    envelope, state, plan = _resource_validation_plan(-5.0)
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "resource amount" in result.reason


def test_negative_resource_amount_cannot_launder_oversized_sibling():
    envelope, state, plan = _resource_validation_plan(500.0, -495.0)
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "resource amount" in result.reason


def test_zero_resource_amount_remains_valid():
    envelope, state, plan = _resource_validation_plan(0.0)
    assert validate_plan(envelope, state, plan).outcome is ValidationOutcome.VALID


def test_positive_resource_amount_within_limit_remains_valid():
    envelope, state, plan = _resource_validation_plan(4.0)
    assert validate_plan(envelope, state, plan).outcome is ValidationOutcome.VALID


def test_ordinary_over_limit_resource_aggregation_remains_rejected():
    envelope, state, plan = _resource_validation_plan(6.0, 6.0)
    result = validate_plan(envelope, state, plan)
    assert result.outcome is ValidationOutcome.REJECT
    assert "aggregate" in result.reason


def test_finite_resource_amounts_with_non_finite_aggregate_are_rejected():
    largest_finite = sys.float_info.max
    assert largest_finite >= 0.0
    assert largest_finite not in (float("inf"), float("-inf"))
    assert largest_finite == largest_finite
    assert largest_finite + largest_finite == float("inf")

    envelope, state, plan = _resource_validation_plan(
        largest_finite,
        largest_finite,
        limit=float("inf"),
    )
    result = validate_plan(envelope, state, plan)
    assert result.outcome is not ValidationOutcome.VALID
    assert "aggregate" in result.reason
