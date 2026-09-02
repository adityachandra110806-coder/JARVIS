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
import threading
from types import SimpleNamespace

import pytest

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
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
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

    first = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert first.outcome is CycleOutcome.CONSUMED
    second = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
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

    first = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert first.outcome is CycleOutcome.CONSUMED
    assert release_occupancy(cs, "O1") is True

    second = run_one_continuous_cycle(rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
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

    rt.kill_switch.trip(reason="mid-mission test halt", by="test")

    with pytest.raises(SystemHalted):
        run_continuous_cycle(
            rt, ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
            max_cycles=1,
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
            dispatcher_config={"codex_bin": fake_codex_bin.path, "timeout_seconds": 10.0},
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
    )
    assert result.outcome is CycleOutcome.CONSUMED
    assert result.step_results[0]["status"] == "escalated"
