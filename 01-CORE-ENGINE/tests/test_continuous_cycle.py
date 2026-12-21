"""Tests for core/continuous_cycle.py -- the A5 §6 continuous-cycle driver.

Methodology mirrors this repository's own established conventions for this
exact class of module: real sqlite files on disk (never mocked), a real
`core.bootstrap.Runtime()` and real MissionRunner gate chain (mirroring
tests/test_route_entrypoint.py's `env`/`rt` fixtures and
`simulate_hardened_preflight` helper, since this dev machine's own
`preflight()` genuinely returns `go=False` for real, advisory-only
enforcement), and real threads with a barrier for genuine concurrency
proofs (mirroring tests/test_coordinator.py's own pattern).

Required evidence categories (per the §6 implementation authorization,
§11): concurrent continuous-cycle callers, a continuous caller racing an
independent `/route`-equivalent consumer, repeated cycles for the same
objective, identical mission execution collision, the crash/recovery
boundary, stale-owner/release behavior, Tier-3 fail-closed behavior, and
confirmation that existing safety gates (kill switch, scope guard,
autonomy) remain enforced. Idempotency cold-open coverage lives in
tests/test_idempotency.py, not here.
"""
from __future__ import annotations

import json
import os
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

@pytest.fixture(autouse=True)
def legacy_direct_route_in_existing_cycle_tests(monkeypatch):
    """Existing cycle gate assertions retain their original test seam."""
    from core import continuous_cycle as cycle
    monkeypatch.setattr(cycle, "supervise",
                        lambda payload, rt: cycle.run_one_step(payload, rt))

from cp13_test_support import TestExecutableBinding

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.campaign_state import CampaignStateStore
from core.continuous_cycle import (
    CycleOutcome,
    run_continuous_cycle,
    run_one_continuous_cycle,
)
from core.coordinator import (
    ACTIVE,
    AVAILABLE,
    CoordinatorOutcome,
    resource_key_for,
)
from core.decision_ledger import DecisionLedger
from core.identity import EntityType, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import ledger_path, step_payload
from core.planner import AuthorityEnvelope
from core.safety import SystemHalted

import core.a5_gate as a5_gate
import core.continuous_cycle as continuous_cycle
import core.eligibility_streak as eligibility_streak
import core.route_entrypoint as route_entrypoint_module
from core.eligibility_streak import ELIGIBLE, INELIGIBLE, UNKNOWN
from core.idempotency import IntentState, ResumeAction, payload_hash
from tests._cp0708_service_worker import setup_enrollment
from infrastructure.guards import ProbeOutcome
from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME, write_heartbeat

# --------------------------------------------------------------- fixtures


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A throwaway JARVIS environment -- identical shape to
    tests/test_route_entrypoint.py's own fixture of the same name. Never
    touches the real runtime."""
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
    setup_enrollment(data / "jarvis_safety.db", halt_file, monkeypatch)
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
    """Identical technique to tests/test_route_entrypoint.py's helper of
    the same name: monkeypatch ONE instance's `preflight()` to report what
    a genuinely hardened host would, since this dev machine cannot produce
    `go=True` for real. Static -- captures one snapshot. A later live
    kill-switch trip is still caught for real by
    `MissionRunner.run_step()`'s own GATE 1 (`kill_switch.assert_running()`,
    never monkeypatched here) -- see
    `test_system_halted_mid_mission_propagates_uncaught`, which relies on
    exactly that, not on this helper reflecting the trip."""
    real_report = rt.preflight()
    simulated = dict(real_report)
    simulated["checks"] = dict(real_report["checks"])
    simulated["checks"]["kill_switch_os_enforced"] = True
    simulated["checks"]["scope_guard_os_enforced"] = True
    simulated["go"] = True
    simulated["blockers"] = []
    rt.preflight = lambda: simulated
    return simulated


@pytest.fixture
def fake_codex_bin(tmp_path):
    """A real, executable stand-in for `codex exec` that also appends one
    line per invocation to `invocations.log`, so a test can directly count
    real dispatcher invocations rather than trust a status string alone --
    matching the rigor the independent G1 review used ("the real
    dispatcher callable invoked more than once (counter checked
    directly)")."""
    import os
    import sys
    import textwrap

    log_path = tmp_path / "invocations.log"
    src = textwrap.dedent(
        f"""
        import sys, time
        with open({str(log_path)!r}, "a") as f:
            f.write(str(time.time()) + "\\n")
        sys.stdout.write("ok\\n")
        sys.exit(0)
        """
    )
    script = tmp_path / "fake_codex.py"
    script.write_text(src)
    if os.name == "nt":
        shim = tmp_path / "fake_codex.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n')
    else:
        shim = tmp_path / "fake_codex.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        os.chmod(shim, 0o755)
    return SimpleNamespace(path=str(shim), log_path=log_path)


# ------------------------------------------------------------------ helpers


def _claim(ledger: DecisionLedger, objective_id: str) -> None:
    record = ledger.propose(f"a1-claim:{objective_id}", {"objective_id": objective_id})
    ledger.commit(record.decision_key)


def _objectives_file(tmp_path, objectives, name="objectives.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps({"objectives": objectives}), encoding="utf-8")
    return str(path)


def _envelope(objective_id: str, means=("recon",), scope=("hostA",), max_steps=10) -> AuthorityEnvelope:
    return AuthorityEnvelope(
        objective_id=objective_id,
        allowed_means=frozenset(means),
        allowed_scope=frozenset(scope),
        max_steps=max_steps,
    )


def _decision_ledger_path(env) -> str:
    return env.data + "/decisions.db"


def _campaign_state_path(env) -> str:
    return env.data + "/campaign.db"


def _seed_low_tier_handoff(cs: CampaignStateStore, objective_id: str, mission_id: str, action: str = "hello"):
    """Directly seeds occupancy as ACTIVE with a single step carrying
    `risk_tier=0, side_effect_free=False`. `core.coordinator
    .translate_plan_to_steps()` never sets `risk_tier` (coordinator-
    originated steps are Tier-3 by design, see the Tier-3 tests below) --
    this helper simulates a plausible FUTURE risk-tier-assignment
    mechanism (named, not built, in G0-execution-ownership.md §14) purely
    to exercise this driver's own EXECUTE-collision behavior against a
    step that actually reaches `IdempotencyLedger.claim()`, in isolation
    from the (separately, already correctly tested) Tier-3 default. It
    does not modify, bypass, or reinterpret any real gate -- the step
    still goes through the identical real gate chain
    `core.route_entrypoint.run_one_step()` enforces for any other step."""
    resource_key = resource_key_for(objective_id)
    payload = {
        "mission_id": mission_id,
        "plan_id": "plan:seeded",
        "steps": [{
            "step_id": "s1", "action": action,
            "risk_tier": 0, "side_effect_free": False,
        }],
    }
    generation = cs.create(resource_key, AVAILABLE, {})
    won = cs.transition(resource_key, generation, AVAILABLE, ACTIVE, payload)
    assert won is not None
    return payload


# --------------------------------------------------------- single-cycle outcomes


def test_preflight_refused_before_authority_real_unmocked(rt, env):
    """The load-bearing safety test, mirroring
    tests/test_route_entrypoint.py's own: on this genuine, unmocked
    Runtime, preflight() really does return go=False, and this driver must
    refuse before ever calling run_coordinator_cycle() -- occupancy must
    never be touched."""
    assert rt.preflight()["go"] is False, (
        "premise: this dev machine cannot pass preflight for real"
    )
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    import pathlib
    objectives_path = str(pathlib.Path(env.data) / "objectives.json")
    pathlib.Path(objectives_path).write_text(json.dumps({"objectives": [{"objective_id": "O1", "eligible": True}]}))

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.PREFLIGHT_REFUSED
    assert cs.read(resource_key_for("O1")) is None


def test_not_proceed_when_no_a1_claim(rt, env):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    import pathlib
    objectives_path = str(pathlib.Path(env.data) / "objectives.json")
    pathlib.Path(objectives_path).write_text(json.dumps({"objectives": [{"objective_id": "O1", "eligible": True}]}))

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.NOT_PROCEED
    assert cs.read(resource_key_for("O1")) is None


def test_stopped_when_a5_ineligible(rt, env, tmp_path):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": False}])

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.STOPPED
    assert cs.read(resource_key_for("O1")) is None


def test_no_plan_when_no_scope(rt, env, tmp_path):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": False},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.NO_PLAN


# ------------------------------------------------- Tier-3 fail-closed (real pipeline)


def test_consumed_denies_tier3_coordinator_step_without_approver(rt, env, tmp_path):
    """Full real pipeline: run_coordinator_cycle() publishes a genuine
    coordinator-originated step (translate_plan_to_steps() never sets
    risk_tier), this driver consumes it, and the real gate chain denies it
    at Tier-3 for lack of an approver -- exactly the intentional safety
    invariant this module's docstring says it does not work around. The
    dispatcher must never be invoked."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.CONSUMED
    assert result.coordinator_result.outcome is CoordinatorOutcome.PUBLISHED
    assert len(result.step_results) == 1
    step_result = result.step_results[0]
    assert step_result["dispatched"] is True
    assert step_result["status"] == "denied"
    assert step_result["risk_tier"] == 3
    assert "no approver configured" in step_result["reason"]


# ------------------------------------------------- repeated cycles / stale-owner


def test_repeated_cycles_reconsume_same_still_active_handoff(rt, env, tmp_path):
    """No automatic release: a second cycle, with occupancy still ACTIVE
    from the first, must observe and re-consume the SAME mission -- never
    error, never silently fabricate a new one."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    first = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True}, high_risk_actions=())
    assert first.outcome is CycleOutcome.CONSUMED
    second = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True}, high_risk_actions=())
    assert second.outcome is CycleOutcome.CONSUMED
    assert second.mission_id == first.mission_id
    assert cs.read(resource_key_for("O1")).state == ACTIVE


def test_release_then_next_cycle_produces_new_mission(rt, env, tmp_path):
    from core.coordinator import release_occupancy

    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    first = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True}, high_risk_actions=())
    assert first.outcome is CycleOutcome.CONSUMED
    assert release_occupancy(cs, "O1") is True

    second = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True}, high_risk_actions=())
    assert second.outcome is CycleOutcome.CONSUMED
    assert second.mission_id != first.mission_id


# --------------------------------------------------------------- run_continuous_cycle


def test_run_continuous_cycle_stops_at_max_cycles(rt, env, tmp_path):
    """No A1 claim ever exists -- every cycle is NOT_PROCEED, none
    terminal -- so the loop must run exactly max_cycles times and report
    stopped=False."""
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    report = run_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        max_cycles=3,
        high_risk_actions=(),
    )
    assert len(report.cycles) == 3
    assert all(c.outcome is CycleOutcome.NOT_PROCEED for c in report.cycles)
    assert report.stopped is False
    assert "max_cycles=3" in report.stop_reason


def test_run_continuous_cycle_terminal_on_stopped_verdict(rt, env, tmp_path):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": False}])

    report = run_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        max_cycles=10,
        high_risk_actions=(),
    )
    assert len(report.cycles) == 1
    assert report.cycles[0].outcome is CycleOutcome.STOPPED
    assert report.stopped is True


def test_run_continuous_cycle_unbounded_stops_on_preflight_refusal(rt, env, tmp_path):
    """max_cycles=None (unbounded) must still terminate -- on this dev
    machine's genuinely unmocked go=False, the very first cycle is
    terminal, proving this isn't actually an infinite loop in practice."""
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    report = run_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        max_cycles=None,
        high_risk_actions=(),
    )
    assert len(report.cycles) == 1
    assert report.cycles[0].outcome is CycleOutcome.PREFLIGHT_REFUSED
    assert report.stopped is True


# ------------------------------------------------------- kill switch mid-mission


def test_system_halted_mid_mission_propagates_uncaught(rt, env, tmp_path):
    """A kill-switch trip occurring between one step's dispatch and the
    next must raise SystemHalted straight out of run_continuous_cycle() --
    never converted into a soft CycleResult, matching
    core.route_entrypoint.run_one_step()'s own documented behavior."""
    simulate_hardened_preflight(rt)  # static: won't itself reflect the later live trip
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    mission_id = new_id(EntityType.MISSION)
    _seed_low_tier_handoff(cs, "O1", mission_id)

    # No A1 claim needed for consumption of an already-ACTIVE handoff via
    # run_one_continuous_cycle() -- but the fresh pre-dispatch
    # evaluate_cycle() recheck DOES require one, so claim it.
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    assert rt.kill_switch.trip(reason="mid-mission test halt", by="test").code == "TRIPPED"

    with pytest.raises(SystemHalted):
        run_continuous_cycle(
            rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
            max_cycles=1,
            high_risk_actions=(),
        )


# ------------------------------------------------------- EXECUTE collision (I2)


def test_concurrent_identical_mission_execution_collision(rt, env, tmp_path, fake_codex_bin):
    """The central safety property this architecture depends on
    (invariant I2): two independent consumers of the IDENTICAL published
    mission (same mission_id, same step) racing to dispatch must produce
    exactly one real dispatch -- arbitrated by the existing, frozen
    IdempotencyLedger.claim(), not by anything this module adds. Uses
    `_seed_low_tier_handoff()` to reach real dispatch (see that helper's
    own docstring for why the Tier-3 default is deliberately bypassed only
    at the test-setup level, never at the gate-chain level)."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    _seed_low_tier_handoff(cs, "O1", mission_id, action="hello")

    n_threads = 4
    barrier = threading.Barrier(n_threads, timeout=15)
    results = []
    lock = threading.Lock()

    def worker():
        thread_ledger = DecisionLedger(_decision_ledger_path(env))
        thread_cs = CampaignStateStore(_campaign_state_path(env))
        barrier.wait()
        result = run_one_continuous_cycle(
            rt, thread_ledger, thread_cs, "O1", objectives_path,
            _envelope("O1"), {"hostA": True},
            dispatcher_config={"timeout_seconds": 10.0},
            high_risk_actions=(),
        )
        with lock:
            results.append(result)
        thread_ledger.close()

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(results) == n_threads
    # Every consumer sees the SAME already-published mission (OCCUPIED --
    # occupancy was seeded ACTIVE directly, so run_coordinator_cycle()
    # never gets to PUBLISH for any of them) and attempts consumption.
    # The losers' exact status depends on scheduling timing relative to
    # the winner's own complete()/fail() write, per
    # core.idempotency.IdempotencyLedger.claim()'s own documented
    # decision table: a loser that arrives while the winner is still
    # IN_FLIGHT gets ESCALATED (no verifier configured); one that arrives
    # after the winner's complete() has already landed gets SKIPPED. Both
    # are equally safe non-execution outcomes -- under light load this
    # test's 4 threads reliably observe the former; under heavy system
    # load (e.g. the full suite running concurrently) the winner can
    # finish before a loser even reaches the claim, producing the latter.
    # The one property that must always hold, regardless of timing, is
    # exactly one real dispatch -- asserted below via the invocation log,
    # not by assuming a specific status split.
    statuses = [r.step_results[0]["status"] for r in results if r.step_results]
    assert statuses.count("dispatched") == 1, statuses
    assert all(s in ("dispatched", "escalated", "skipped") for s in statuses), statuses
    assert statuses.count("dispatched") + statuses.count("escalated") + statuses.count("skipped") == n_threads, statuses

    # Direct proof, not just a status string: the real dispatcher script
    # was invoked exactly once.
    assert fake_codex_bin.log_path.exists()
    invocation_count = len(fake_codex_bin.log_path.read_text().strip().splitlines())
    assert invocation_count == 1, f"dispatcher invoked {invocation_count} times, expected exactly 1"


def test_crash_mid_claim_never_produces_a_second_run(rt, env, tmp_path):
    """The crash/recovery boundary (invariant I4): a claim() that
    succeeded (RUN) but was never completed/failed (simulating a crash
    between claim and dispatch) must never let a SUBSEQUENT consumption
    attempt for the identical step re-RUN -- it must resolve to
    ESCALATE, exactly as core.idempotency.IdempotencyLedger.claim()
    already guarantees, unaffected by anything this driver adds."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    payload = _seed_low_tier_handoff(cs, "O1", mission_id, action="hello")
    step = payload["steps"][0]

    # Simulate a crash: claim the identical (mission_id, step_id, payload)
    # key directly via the real IdempotencyLedger this driver's own
    # run_one_step() call will use (core.mission_runner.ledger_path(rt)),
    # then never call complete()/fail() -- exactly "IN_FLIGHT, unresolved".
    intent_ledger = IdempotencyLedger(ledger_path(rt))
    claim_result = intent_ledger.claim(mission_id, step["step_id"], step_payload(step, step["step_id"]))
    assert claim_result.action.value == "run"
    intent_ledger.close()

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )
    assert result.outcome is CycleOutcome.CONSUMED
    assert result.step_results[0]["status"] == "escalated"


# ------------------------------------------------------- F-041 step boundaries


@pytest.fixture
def f041_mission(rt, env, tmp_path):
    """Three dispatchable steps, real gates and durable stores, temporary source."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    steps = [
        {"step_id": f"s{i + 1}", "action": "hello", "risk_tier": 0,
         "side_effect_free": False}
        for i in range(3)
    ]
    key = resource_key_for("O1")
    generation = cs.create(key, AVAILABLE, {})
    assert cs.transition(key, generation, AVAILABLE, ACTIVE, {
        "mission_id": mission_id, "plan_id": "plan:f041", "steps": steps,
    }) is not None
    intents = IdempotencyLedger(ledger_path(rt))

    def run():
        return run_one_continuous_cycle(
            rt, ledger, cs, "O1", path, _envelope("O1"), {"hostA": True},
            high_risk_actions=(),
        )

    yield SimpleNamespace(
        run=run, cs=cs, path=path, mission_id=mission_id, steps=steps, intents=intents,
    )
    intents.close()
    ledger.close()
    cs.close()


def _f041_source(path, resolution):
    source = Path(path)
    if resolution == UNKNOWN:
        source.unlink()  # load_objectives genuinely cannot read the source
    else:
        source.write_text(json.dumps({"objectives": [
            {"objective_id": "O1", "eligible": resolution == ELIGIBLE},
        ]}), encoding="utf-8")


def _f041_dispatcher(monkeypatch, dispatcher):
    monkeypatch.setattr("core.route_entrypoint.build_dispatcher", lambda rt, config: dispatcher)


def _f041_audit_rows(rt, correlation_id):
    return rt.audit.conn.execute(
        "SELECT * FROM audit_log WHERE correlation_id = ? ORDER BY seq",
        (correlation_id,),
    ).fetchall()


@pytest.mark.parametrize("resolution,expected", [
    (INELIGIBLE, CycleOutcome.STOPPED),
    (UNKNOWN, CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK),
])
def test_f041_mid_dispatch_change_observed_at_next_boundary(
    f041_mission, rt, monkeypatch, resolution, expected,
):
    """Scenarios 1/2/4: synchronous N finishes; N+1 never dispatches."""
    m = f041_mission
    events = []
    real_step = continuous_cycle.run_one_step
    real_peek = continuous_cycle.peek_eligibility
    returned = []

    def peek(path, objective_id):
        value = real_peek(path, objective_id)
        events.append(("peek", value))
        return value

    def dispatch(step):
        events.append(("dispatch", step["step_id"]))
        if step["step_id"] == "s2":
            _f041_source(m.path, resolution)
        events.append(("finished", step["step_id"]))
        return {"completed": step["step_id"]}

    def run_step(payload, runtime):
        result = real_step(payload, runtime)
        returned.append(result)
        return result

    step_spy = Mock(side_effect=run_step)
    monkeypatch.setattr(continuous_cycle, "run_one_step", step_spy)
    monkeypatch.setattr(continuous_cycle, "peek_eligibility", peek)
    _f041_dispatcher(monkeypatch, dispatch)
    occupancy = m.cs.read(resource_key_for("O1"))
    result = m.run()
    assert result.outcome is expected
    assert result.mission_id == m.mission_id
    assert result.coordinator_result.outcome is CoordinatorOutcome.OCCUPIED
    assert len(result.step_results) == 2
    assert all(actual is original for actual, original in zip(result.step_results, returned))
    assert [r["status"] for r in result.step_results] == ["dispatched", "dispatched"]
    assert [r["result"] for r in result.step_results] == [
        {"completed": "s1"}, {"completed": "s2"},
    ]
    assert [c.args[0]["index"] for c in step_spy.call_args_list] == [0, 1]
    assert events == [
        ("peek", ELIGIBLE), ("dispatch", "s1"), ("finished", "s1"),
        ("peek", ELIGIBLE), ("dispatch", "s2"), ("finished", "s2"),
        ("peek", resolution),
    ]
    for step, step_result in zip(m.steps, result.step_results):
        record = m.intents.lookup(m.mission_id, step["step_id"], step_payload(step, step["step_id"]))
        assert record.state is IntentState.COMPLETED
        assert rt.audit.reconstruct(step_result["correlation_id"]).status.value == "succeeded"
    assert m.cs.read(resource_key_for("O1")) == occupancy
    # JV-REL-2263 (COUNCIL-fix1215-w6a item 34): both outcomes now end the outer loop; the
    # old "only INELIGIBLE is terminal" assertion is isolated in the strict xfail below.
    assert result.outcome in continuous_cycle._TERMINAL_OUTCOMES


@pytest.mark.xfail(strict=True, reason=(
    "JV-REL-2263: pins the old defect -- WITHHELD_AT_EXECUTE_RECHECK (UNKNOWN eligibility "
    "peek) was not terminal, so the outer loop started successor cycles"))
def test_f041_unknown_withheld_not_terminal_legacy_pin():
    assert CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK not in continuous_cycle._TERMINAL_OUTCOMES


@pytest.mark.parametrize("resolution,expected", [
    (INELIGIBLE, CycleOutcome.STOPPED),
    (UNKNOWN, CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK),
])
def test_f041_first_boundary_after_validation_and_exact_streak_baseline(
    f041_mission, monkeypatch, resolution, expected,
):
    """First-step coverage and 3b: OCCUPIED means exactly two ELIGIBLE records."""
    m = f041_mission
    real_validate = continuous_cycle.validate_plan_graph
    record_spy = Mock(wraps=a5_gate.record_eligibility_result)
    monkeypatch.setattr(a5_gate, "record_eligibility_result", record_spy)
    dispatch_spy = Mock()
    step_spy = Mock(wraps=continuous_cycle.run_one_step)
    peek_spy = Mock(wraps=continuous_cycle.peek_eligibility)
    _f041_dispatcher(monkeypatch, dispatch_spy)
    monkeypatch.setattr(continuous_cycle, "run_one_step", step_spy)
    monkeypatch.setattr(continuous_cycle, "peek_eligibility", peek_spy)

    def validate(*args, **kwargs):
        result = real_validate(*args, **kwargs)
        _f041_source(m.path, resolution)
        return result

    monkeypatch.setattr(continuous_cycle, "validate_plan_graph", validate)
    result = m.run()
    assert result.outcome is expected
    assert result.mission_id == m.mission_id
    assert result.coordinator_result.outcome is CoordinatorOutcome.OCCUPIED
    assert result.step_results == ()
    step_spy.assert_not_called()
    dispatch_spy.assert_not_called()
    peek_spy.assert_called_once_with(m.path, "O1")
    assert record_spy.call_args_list == [call(m.cs, "O1", ELIGIBLE), call(m.cs, "O1", ELIGIBLE)]


def test_f041_peek_never_records_or_checks_claim_and_preserves_generation(tmp_path, monkeypatch):
    """3a: six real reads, all resolutions, nonzero streak, zero durable writes."""
    cs = CampaignStateStore(str(tmp_path / "streak.db"))
    try:
        assert eligibility_streak.record_eligibility_result(cs, "O1", UNKNOWN) == 1
        assert eligibility_streak.record_eligibility_result(cs, "O1", UNKNOWN) == 2
        record_spy = Mock(wraps=eligibility_streak.record_eligibility_result)
        monkeypatch.setattr(a5_gate, "record_eligibility_result", record_spy)
        monkeypatch.setattr(eligibility_streak, "record_eligibility_result", record_spy)
        claim_spy = Mock(side_effect=AssertionError("peek must not recheck claim"))
        monkeypatch.setattr(a5_gate, "is_objective_claimed", claim_spy)
        key = eligibility_streak.resource_key_for("O1")
        before = cs.read(key)

        def generation_bytes():
            return cs.conn.execute(
                "SELECT CAST(generation AS BLOB) FROM resource_state WHERE resource_key = ?",
                (key,),
            ).fetchone()[0]

        generation = generation_bytes()
        assert isinstance(generation, bytes)
        path = str(tmp_path / "peek.json")
        for resolution in (ELIGIBLE, INELIGIBLE, UNKNOWN, ELIGIBLE, UNKNOWN, INELIGIBLE):
            _f041_source(path, resolution)
            assert a5_gate.peek_eligibility(path, "O1") == resolution
            record_spy.assert_not_called()
            claim_spy.assert_not_called()
            assert generation_bytes() == generation
            assert cs.read(key) == before
            assert eligibility_streak.current_streak(cs, "O1") == 2
    finally:
        cs.close()


def test_f041_outer_retry_skips_completed_and_preserves_original_audit(f041_mission, rt, monkeypatch):
    """6a: real COMPLETED rows, identical identity on revisit, no duplicate effects."""
    m = f041_mission
    dispatched = []
    identities = []
    real_step = continuous_cycle.run_one_step

    def run_step(payload, runtime):
        step = payload["step"]
        identities.append((payload["mission_id"], step["step_id"],
                           payload_hash(step_payload(step, step["step_id"]))))
        return real_step(payload, runtime)

    def dispatch(step):
        dispatched.append(step["step_id"])
        if step["step_id"] == "s2":
            _f041_source(m.path, UNKNOWN)
        return {"completed": step["step_id"]}

    monkeypatch.setattr(continuous_cycle, "run_one_step", run_step)
    _f041_dispatcher(monkeypatch, dispatch)
    first = m.run()
    assert first.outcome is CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK
    assert [r["status"] for r in first.step_results] == ["dispatched", "dispatched"]
    originals = []
    for step in m.steps[:2]:
        row = m.intents.lookup(m.mission_id, step["step_id"], step_payload(step, step["step_id"]))
        assert row.state is IntentState.COMPLETED
        originals.append(row)
    audit_before = rt.audit.conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()
    by_correlation = [_f041_audit_rows(rt, r["correlation_id"]) for r in first.step_results]
    assert all(by_correlation)
    _f041_source(m.path, ELIGIBLE)
    second = m.run()
    assert second.outcome is CycleOutcome.CONSUMED
    assert second.mission_id == first.mission_id == m.mission_id
    assert [r["step_id"] for r in second.step_results] == ["s1", "s2", "s3"]
    assert [r["status"] for r in second.step_results] == ["skipped", "skipped", "dispatched"]
    assert all(r["result"] is None for r in second.step_results[:2])
    assert identities[:2] == identities[2:4]
    assert dispatched == ["s1", "s2", "s3"]
    for i, step in enumerate(m.steps[:2]):
        assert m.intents.lookup(m.mission_id, step["step_id"], step_payload(step, step["step_id"])) == originals[i]
        assert _f041_audit_rows(rt, first.step_results[i]["correlation_id"]) == by_correlation[i]
    assert rt.audit.conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall() == (
        audit_before + _f041_audit_rows(rt, second.step_results[2]["correlation_id"])
    )
    last = m.steps[2]
    assert m.intents.lookup(m.mission_id, "s3", step_payload(last, "s3")).state is IntentState.COMPLETED


@pytest.mark.parametrize("verifier", [None, "verify-s2"])
def test_f041_outer_retry_failed_side_effecting_step_requires_review(
    f041_mission, monkeypatch, verifier,
):
    """6b: FAILED with persisted side_effect_free=False cannot silently skip/re-run."""
    m = f041_mission
    # A failure branch keeps the original walk alive to reach the next peek.
    m.steps[1]["on_failure"] = 2
    m.steps[1]["side_effect_free"] = False
    if verifier is not None:
        m.steps[1]["verifier"] = verifier
    key = resource_key_for("O1")
    row = m.cs.read(key)
    payload = dict(row.payload, steps=m.steps)
    assert m.cs.transition(key, row.generation, ACTIVE, ACTIVE, payload) is not None
    dispatched = []

    def dispatch(step):
        dispatched.append(step["step_id"])
        if step["step_id"] == "s2":
            _f041_source(m.path, UNKNOWN)
            raise RuntimeError("fixture dispatch failure")
        return {"completed": step["step_id"]}

    _f041_dispatcher(monkeypatch, dispatch)
    first = m.run()
    assert first.outcome is CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK
    assert [r["status"] for r in first.step_results] == ["dispatched", "failed"]
    failed = m.intents.lookup(m.mission_id, "s2", step_payload(m.steps[1], "s2"))
    assert failed.state is IntentState.FAILED
    assert failed.side_effect_free is False
    assert m.intents.resume_action(
        m.mission_id, "s2", step_payload(m.steps[1], "s2"),
        side_effect_free=False, has_verifier=verifier is not None,
    ) is (ResumeAction.VERIFY_FIRST if verifier else ResumeAction.ESCALATE)
    _f041_source(m.path, ELIGIBLE)
    second = m.run()
    assert second.mission_id == first.mission_id
    assert [r["status"] for r in second.step_results] == ["skipped", "escalated"]
    assert ("verifier first" if verifier else "no verifier") in second.step_results[1]["reason"]
    assert dispatched == ["s1", "s2"]
    assert m.intents.lookup(m.mission_id, "s2", step_payload(m.steps[1], "s2")) == failed
    assert m.intents.lookup(m.mission_id, "s3", step_payload(m.steps[2], "s3")) is None


# ------------------------------------------------------------- F-048: a real
# service-bearing (recovery) step through the actual A5 step-walk
#
# `core.coordinator.translate_plan_to_steps()` never sets `service` (see
# core/continuous_cycle.py's own module docstring: "coordinator-originated
# steps never reach RecoveryExecutor (verified, not assumed)") -- so, exactly
# like `_seed_low_tier_handoff()` already does for `risk_tier` above, these
# two tests seed the occupancy handoff directly with a service-bearing step,
# then drive it through the REAL, unmodified
# `run_one_continuous_cycle() -> core.route_entrypoint.run_one_step() ->
# MissionRunner._dispatch() -> recovery_dispatcher(action, service)` chain,
# which unconditionally routes service-bearing steps to recovery -- never
# re-enacting or reimplementing any gate. This is the seam F-048 named as untested: the integration between
# A5's per-cycle step-walk and the recovery dispatch chain F-046 covers in
# isolation. Per Council's ruling (HANDOVER.md SS152): "exercise a
# service-bearing step through the actual A5 step-walk and recovery dispatch
# chain, covering permitted dispatch and denied admission. The documented
# fake-systemctl boundary is acceptable if disclosed."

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
    """Identical shim to tests/test_route_entrypoint.py's fixture of the
    same name -- a real, executable stand-in for `systemctl`, never the
    genuine system binary. Disclosed boundary, per Council's ruling above."""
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


def _seed_recovery_handoff(
    cs: CampaignStateStore, objective_id: str, mission_id: str, service: str,
    action: str = "restart", risk_tier: int = 2, dependencies_healthy: bool = True,
    step_id: str = "s1",
):
    """`_seed_low_tier_handoff()`'s sibling: same directly-seeded-occupancy
    technique, extended with a `service` field `translate_plan_to_steps()`
    itself can never produce (see this section's own header comment). Does
    not modify, bypass, or reinterpret any real gate -- the seeded step
    still goes through the identical real gate chain
    `core.route_entrypoint.run_one_step()` enforces for any other step."""
    resource_key = resource_key_for(objective_id)
    payload = {
        "mission_id": mission_id,
        "plan_id": "plan:seeded-recovery",
        "steps": [{
            "step_id": step_id, "action": action, "risk_tier": risk_tier,
            "service": service, "dependencies_healthy": dependencies_healthy,
            "side_effect_free": False,
        }],
    }
    generation = cs.create(resource_key, AVAILABLE, {})
    won = cs.transition(resource_key, generation, AVAILABLE, ACTIVE, payload)
    assert won is not None
    return payload


def _authorized_rt_for(env, monkeypatch, service):
    """Identical technique to tests/test_route_entrypoint.py's helper of the
    same name: a fresh Runtime with `service` pre-authorized, built AFTER
    setting the env var (the `env` fixture already constructed the ambient
    environment with an empty JARVIS_AUTORECOVER_SERVICES, read once at
    Runtime() construction -- overriding the env var without a fresh
    Runtime would be too late)."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", service)
    return Runtime()


def _write_fresh_reconciliation_heartbeat(rt) -> None:
    """Identical technique to tests/test_route_entrypoint.py's helper of the
    same name: a recovery step uses PersistentRecoveryGuard
    (core/route_entrypoint.py's build_guard_provider()), whose
    begin_attempt() hard-gates on a reconciliation-sweep heartbeat
    (infrastructure/persistent_guards.py). Simulates a live sweep having
    already run, matching real production topology."""
    cs_path = os.path.join(rt.data, RECOVERY_CLAIM_STATE_FILENAME)
    write_heartbeat(CampaignStateStore(cs_path), time.time())


def test_service_bearing_step_denied_when_not_pre_authorized(rt, env, tmp_path):
    """F-048, 'denied admission' half. 'some-service' is not pre-authorized
    (env fixture sets JARVIS_AUTORECOVER_SERVICES=""), so
    RecoveryAuthorizer.authorize() returns REQUIRES_APPROVAL (effective
    tier 3). continuous_cycle.py's own driver always passes approval=None
    ("No human is available to this background driver -- never pre-guessed,
    never fabricated", core/continuous_cycle.py) -- so this step must be
    denied at GATE 4, before RecoveryGuard/RecoveryExecutor is ever reached.
    Mirrors tests/test_route_entrypoint.py's
    test_unauthorized_recovery_service_is_denied_without_an_approver, but
    exercised through the real continuous-cycle step-walk rather than a
    directly-constructed run_one_step() payload."""
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    _seed_recovery_handoff(cs, "O1", mission_id, service="some-service", risk_tier=1)

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        high_risk_actions=(),
    )

    assert result.outcome is CycleOutcome.CONSUMED
    assert result.coordinator_result.outcome is CoordinatorOutcome.OCCUPIED
    assert len(result.step_results) == 1
    step_result = result.step_results[0]
    assert step_result["dispatched"] is True
    assert step_result["status"] in ("denied", "blocked"), step_result
    assert not step_result.get("result"), (
        "RecoveryExecutor must never be invoked for an unauthorized service"
    )


@pytest.mark.xfail(strict=True, reason="JV-GOV-2262: pins the pre-fix recovery dispatch through core.route_entrypoint; /route now passes recovery_dispatcher=None (F-132 hold)")
def test_service_bearing_step_dispatches_through_real_gate_chain_when_permitted(
    env, monkeypatch, tmp_path, fake_systemctl_bin
):
    """F-048, 'permitted dispatch' half: a genuinely PERMITTED
    service-bearing step, dispatched all the way to the real
    RecoveryExecutor (via the fake_systemctl_bin shim) through the real
    continuous-cycle step-walk -- not merely denied.

    Two real preconditions must independently hold for MissionRunner's
    GATE 5 to admit a Tier-2 pre-authorized service WITHOUT a human
    approver (continuous_cycle.py's driver always passes approval=None):

      1. A fresh reconciliation-sweep heartbeat must exist
         (PersistentRecoveryGuard.begin_attempt()'s own hard gate) --
         written via the same write_heartbeat() helper
         tests/test_route_entrypoint.py already uses for this purpose.
      2. RecoveryGuard.may_recover()'s debounce
         (consecutive_unhealthy >= 3) must be satisfied. Nothing in
         production code ever calls guard.observe() (a disclosed,
         pre-existing gap -- see tests/test_route_entrypoint.py's
         test_pre_authorized_recovery_is_still_denied_by_unsatisfiable_debounce_without_an_approver),
         and core.route_entrypoint.run_one_step() builds a brand-new
         MissionRunner -- and therefore a brand-new PersistentRecoveryGuard
         -- on every call, so there is no already-constructed guard object
         this test can reach directly the way
         tests/test_a4_recovery_integration.py's own prime_debounce()
         helper does with its own hand-built MissionRunner. This test
         instead wraps the REAL, unmodified
         core.route_entrypoint.build_guard_provider so the real
         PersistentRecoveryGuard it returns is observed UNHEALTHY 3 times
         immediately after construction -- simulating a live reconciliation
         loop that already made those observations -- before
         MissionRunner.run_step() ever calls may_recover() on it. This
         changes an input (prior probe history) that production code has no
         mechanism to supply yet, never the guard's own decision method,
         which runs for real and unmodified.

    With both preconditions met, and 'widget-svc' pre-authorized (Tier 2,
    may act unattended), GATE 5 finds decision.allowed=True and
    authorization.may_act_unattended=True, so no approval is asked for at
    all -- matching test_a4_recovery_integration.py's own finding that a
    real dispatch needs no approver once debounce is genuinely satisfied.
    """
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    assert rt.recovery.authorize("widget-svc").risk_tier == 2, "fixture assumption"
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt)

    real_build_guard_provider = route_entrypoint_module.build_guard_provider

    def primed_build_guard_provider(rt_arg):
        provider = real_build_guard_provider(rt_arg)

        def _primed(service):
            guard = provider(service)
            for _ in range(3):
                guard.observe(ProbeOutcome.UNHEALTHY)
            return guard

        return _primed

    monkeypatch.setattr(route_entrypoint_module, "build_guard_provider", primed_build_guard_provider)

    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    _seed_recovery_handoff(cs, "O1", mission_id, service="widget-svc", risk_tier=2)

    result = run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        recovery_config={
            "timeout_seconds": 10.0,
            "health_check_timeout_seconds": 10.0,
        },
        high_risk_actions=(),
    )

    assert result.outcome is CycleOutcome.CONSUMED
    assert result.coordinator_result.outcome is CoordinatorOutcome.OCCUPIED
    assert len(result.step_results) == 1
    step_result = result.step_results[0]
    assert step_result["dispatched"] is True
    assert step_result["status"] == "dispatched", (step_result["reason"], step_result["error"])
    # CodexCliDispatcher's own result shape has no "action"/"service" keys --
    # their presence, with RecoveryExecutor's exact values, is itself proof
    # this result came from RecoveryExecutor: MissionRunner._dispatch()
    # unconditionally routes service-bearing steps to `recovery_dispatcher`,
    # not CodexCliDispatcher (never given anything real to run).
    assert step_result["result"]["action"] == "restart"
    assert step_result["result"]["service"] == "widget-svc"
    assert step_result["result"]["returncode"] == 0


def _run_permitted_service_cycle_under_cr3(env, monkeypatch, tmp_path):
    """The same permitted setup as the legacy test above ('widget-svc'
    pre-authorized at Tier 2, fresh sweep heartbeat, debounce primed on the
    real guard), run through the real continuous-cycle step-walk."""
    rt = _authorized_rt_for(env, monkeypatch, "widget-svc")
    assert rt.recovery.authorize("widget-svc").risk_tier == 2, "fixture assumption"
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _write_fresh_reconciliation_heartbeat(rt)

    real_build_guard_provider = route_entrypoint_module.build_guard_provider

    def primed_build_guard_provider(rt_arg):
        provider = real_build_guard_provider(rt_arg)

        def _primed(service):
            guard = provider(service)
            for _ in range(3):
                guard.observe(ProbeOutcome.UNHEALTHY)
            return guard

        return _primed

    monkeypatch.setattr(route_entrypoint_module, "build_guard_provider", primed_build_guard_provider)

    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    _seed_recovery_handoff(cs, "O1", new_id(EntityType.MISSION), service="widget-svc", risk_tier=2)

    return run_one_continuous_cycle(
        rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        recovery_config={"timeout_seconds": 10.0, "health_check_timeout_seconds": 10.0},
        high_risk_actions=(),
    )


def _assert_cr3_denial_with_coordinator_state(result):
    """The coordinator-state assertions of the legacy test (CONSUMED, OCCUPIED,
    exactly one step result), kept ACTIVE, plus the CR-3 denial itself."""
    assert result.outcome is CycleOutcome.CONSUMED
    assert result.coordinator_result.outcome is CoordinatorOutcome.OCCUPIED
    assert len(result.step_results) == 1
    step_result = result.step_results[0]
    assert step_result["dispatched"] is True
    assert step_result["status"] == "denied", (step_result["reason"], step_result["error"])
    assert "no recovery dispatcher injected" in step_result["reason"]
    assert not step_result.get("result"), "RecoveryExecutor must never run under the F-132 hold"


def test_service_bearing_step_refused_by_cr3_with_coordinator_state_intact(
    env, monkeypatch, tmp_path, fake_systemctl_bin
):
    """JV-MNT-2263 (Council fix1215-w10 item 10). The whole-test strict xfail
    above (JV-GOV-2262) also switched off the legacy test's coordinator
    assertions. This active variant keeps them: the same permitted
    service-bearing step is consumed from an OCCUPIED resource, yields exactly
    one step result, and that result is the CR-3 denial (no recovery
    dispatcher is injected by /route)."""
    result = _run_permitted_service_cycle_under_cr3(env, monkeypatch, tmp_path)
    _assert_cr3_denial_with_coordinator_state(result)


@pytest.mark.parametrize("regression", [
    "cycle_not_consumed", "coordinator_not_occupied", "no_step_result", "two_step_results",
])
def test_cr3_variant_assertions_catch_a_coordinator_state_regression(
    env, monkeypatch, tmp_path, fake_systemctl_bin, regression
):
    """JV-MNT-2263: the active assertions are not vacuous. Each coordinator-state
    regression applied to the real cycle result is caught; the unmodified
    result passes."""
    import dataclasses

    result = _run_permitted_service_cycle_under_cr3(env, monkeypatch, tmp_path)
    _assert_cr3_denial_with_coordinator_state(result)          # control
    regressed = {
        "cycle_not_consumed": lambda: dataclasses.replace(
            result, outcome=CycleOutcome.MALFORMED_HANDOFF),
        "coordinator_not_occupied": lambda: dataclasses.replace(
            result, coordinator_result=dataclasses.replace(
                result.coordinator_result, outcome=CoordinatorOutcome.PUBLISHED)),
        "no_step_result": lambda: dataclasses.replace(result, step_results=()),
        "two_step_results": lambda: dataclasses.replace(
            result, step_results=tuple(result.step_results) * 2),
    }[regression]()
    with pytest.raises(AssertionError):
        _assert_cr3_denial_with_coordinator_state(regressed)


def test_malformed_handoff_is_terminal(rt, env, tmp_path):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    try:
        _claim(ledger, "O1")
        objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
        key = resource_key_for("O1")
        generation = cs.create(key, AVAILABLE, {})
        cs.transition(key, generation, AVAILABLE, ACTIVE, {
            "mission_id": new_id(EntityType.MISSION), "plan_id": "plan:test",
            "steps": [{"action": "recon"}, "not an object"],
        })
        report = run_continuous_cycle(
            rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
            high_risk_actions=(), max_cycles=2,
        )
        assert report.stopped is True
        assert len(report.cycles) == 1
        result = report.cycles[0]
        assert result.outcome is CycleOutcome.MALFORMED_HANDOFF
        assert "step 1 is not an object" in result.reason
        assert result.step_results == ()
    finally:
        cs.close()
        ledger.close()


@pytest.mark.parametrize("driver", [run_one_continuous_cycle, run_continuous_cycle])
def test_high_risk_actions_cannot_be_omitted(driver, rt, env):
    with pytest.raises(TypeError, match="required keyword-only argument: 'high_risk_actions'"):
        driver(rt, None, None, "O1", "unused.json", _envelope("O1"), {"hostA": True})


def test_explicit_high_risk_actions_enforces_three_step_cap(rt, env, tmp_path):
    simulate_hardened_preflight(rt)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    try:
        _claim(ledger, "O1")
        objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
        key = resource_key_for("O1")
        generation = cs.create(key, AVAILABLE, {})
        cs.transition(key, generation, AVAILABLE, ACTIVE, {
            "mission_id": new_id(EntityType.MISSION), "plan_id": "plan:test",
            "steps": [{"step_id": f"s{i}", "action": "recon"} for i in range(4)],
        })
        result = run_one_continuous_cycle(
            rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
            high_risk_actions={"recon"},
        )
        assert result.outcome is CycleOutcome.PLAN_REJECTED
        assert "4 high-risk steps, budget is 3" in result.reason
        assert result.step_results == ()
    finally:
        cs.close()
        ledger.close()
