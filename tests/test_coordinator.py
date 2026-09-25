"""
Tests for core/coordinator.py -- the bounded, one-shot coordinator that
sequences A1 -> A5 -> A2 -> occupancy CAS -> handoff publication, per this
repository's M5/M6/M6.5/M6.6 architecture-design campaign.

Methodology mirrors tests/test_a5_gate.py: real sqlite files on disk (never
mocked), real DecisionLedger/CampaignStateStore instances, real threads for
concurrency proof. A `_claim()` helper commits an a1-claim exactly the way
core.objective_selector.run_cycle() does, so these tests exercise the same
durable fact A1 itself produces, not a private encoding of it.
"""
from __future__ import annotations

import dataclasses
import json
import threading

import pytest

from core.campaign_state import CampaignStateStore
from core.coordinator import (
    ACTIVE,
    AVAILABLE,
    CoordinatorOutcome,
    HandoffSnapshot,
    MalformedHandoff,
    read_handoff,
    release_occupancy,
    resource_key_for,
    run_coordinator_cycle,
    translate_plan_to_steps,
)
from core.decision_ledger import DecisionLedger
from core.planner import AuthorityEnvelope, Plan, PlanStep


def _claim(ledger: DecisionLedger, objective_id: str) -> None:
    """Commit an a1-claim exactly as core.objective_selector.run_cycle() does."""
    record = ledger.propose(f"a1-claim:{objective_id}", {"objective_id": objective_id})
    ledger.commit(record.decision_key)


def _objectives_file(tmp_path, objectives) -> str:
    path = tmp_path / "objectives.json"
    path.write_text(json.dumps({"objectives": objectives}), encoding="utf-8")
    return str(path)


def _envelope(objective_id: str, means=("recon",), scope=("hostA",), max_steps=10) -> AuthorityEnvelope:
    return AuthorityEnvelope(
        objective_id=objective_id,
        allowed_means=frozenset(means),
        allowed_scope=frozenset(scope),
        max_steps=max_steps,
    )


# --------------------------------------------------------- translate_plan_to_steps


def test_translate_maps_means_to_action_and_scope_to_write_paths():
    plan = Plan(
        plan_id="plan:O1:abc",
        objective_id="O1",
        steps=(PlanStep(step_id="step-0", means="recon", scope_target="hostA", resource="cpu", resource_amount=2.0),),
    )
    steps = translate_plan_to_steps(plan)
    assert len(steps) == 1
    step = steps[0]
    assert step["step_id"] == "step-0"
    assert step["action"] == "recon"
    assert step["write_paths"] == ["hostA"]
    assert step["args"] == {"scope_target": "hostA", "resource": "cpu", "resource_amount": 2.0}


def test_translate_omits_risk_tier_and_side_effect_free_and_service_and_branch_keys():
    """Every omitted key must be genuinely absent, not present-as-None, so
    MissionRunner's own documented fail-closed defaults (risk_tier -> 3,
    side_effect_free -> False, service -> CodexCliDispatcher routing) apply
    exactly as they would for any other step that declares none."""
    plan = Plan(plan_id="plan:O1:x", objective_id="O1",
                steps=(PlanStep(step_id="step-0", means="recon", scope_target="hostA"),))
    step = translate_plan_to_steps(plan)[0]
    for forbidden_key in ("risk_tier", "side_effect_free", "service",
                          "on_success", "on_failure", "next",
                          "verifier", "dependencies_healthy"):
        assert forbidden_key not in step, f"{forbidden_key!r} must be omitted, not defaulted here"


def test_translate_preserves_step_order_for_flat_fallthrough_reachability():
    plan = Plan(plan_id="plan:O1:x", objective_id="O1", steps=(
        PlanStep(step_id="step-0", means="recon", scope_target="hostA"),
        PlanStep(step_id="step-1", means="recon", scope_target="hostB"),
    ))
    steps = translate_plan_to_steps(plan)
    assert [s["step_id"] for s in steps] == ["step-0", "step-1"]
    # No branch keys anywhere -- validate_plan_graph() must accept this as
    # a trivially linear, fully reachable, acyclic graph.
    from core.plan_safety import validate_plan_graph
    validate_plan_graph(steps)  # raises PlanRejected on failure


# ------------------------------------------------------------ coordinator cycle


def test_not_proceed_when_no_a1_claim_exists(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_coordinator_cycle(
        ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
    )
    assert result.outcome is CoordinatorOutcome.NOT_PROCEED
    assert result.mission_id is None
    assert cs.read(resource_key_for("O1")) is None  # occupancy never touched


def test_not_proceed_when_a5_ineligible(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": False}])

    result = run_coordinator_cycle(
        ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
    )
    assert result.outcome is CoordinatorOutcome.NOT_PROCEED
    assert cs.read(resource_key_for("O1")) is None


def test_no_plan_when_observed_state_grants_no_scope(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_coordinator_cycle(
        ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": False},
    )
    assert result.outcome is CoordinatorOutcome.NO_PLAN
    assert cs.read(resource_key_for("O1")) is None


def test_published_happy_path_publishes_atomic_handoff(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_coordinator_cycle(
        ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
    )
    assert result.outcome is CoordinatorOutcome.PUBLISHED
    assert result.mission_id is not None

    row = cs.read(resource_key_for("O1"))
    assert row is not None
    assert row.state == ACTIVE
    assert row.payload["mission_id"] == result.mission_id
    assert len(row.payload["steps"]) == 1
    assert row.payload["steps"][0]["action"] == "recon"


def test_occupied_when_objective_already_active(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    first = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert first.outcome is CoordinatorOutcome.PUBLISHED

    second = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert second.outcome is CoordinatorOutcome.OCCUPIED
    # The original handoff must be untouched by the losing attempt.
    row = cs.read(resource_key_for("O1"))
    assert row.payload["mission_id"] == first.mission_id


def test_release_then_republish_succeeds_no_permanent_lock(tmp_path):
    """Proves occupancy is a genuinely cyclical resource, never permanently
    stuck -- available -> active -> available -> active again, for the
    SAME resource_key, with no 'terminal' literal ever involved."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    first = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert first.outcome is CoordinatorOutcome.PUBLISHED

    assert release_occupancy(cs, "O1") is True
    assert cs.read(resource_key_for("O1")).state == AVAILABLE

    second = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert second.outcome is CoordinatorOutcome.PUBLISHED
    assert second.mission_id != first.mission_id


def test_concurrent_coordinator_cycles_exactly_one_winner(tmp_path):
    db_path = str(tmp_path / "decisions.db")
    cs_path = str(tmp_path / "campaign.db")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    # Pre-claim once (single ledger/writer) to avoid racing A1 itself --
    # this test's target invariant is occupancy's single-winner CAS, not
    # A1's (already proven in tests/test_a5_gate.py and
    # tests/test_a1_objective_selection.py).
    setup_ledger = DecisionLedger(db_path)
    _claim(setup_ledger, "O1")
    setup_ledger.close()
    # Pre-create the CampaignStateStore schema via a setup connection before
    # spawning any thread -- mirrors tests/test_campaign_state.py's and
    # tests/test_a5_gate.py's own proven pattern, avoiding a schema-creation
    # race across N brand-new concurrent connections.
    setup_cs = CampaignStateStore(cs_path)
    setup_cs.close()

    n_threads = 6
    results = []
    lock = threading.Lock()
    barrier = threading.Barrier(n_threads, timeout=15)

    def worker():
        ledger = DecisionLedger(db_path)
        cs = CampaignStateStore(cs_path)
        barrier.wait()
        result = run_coordinator_cycle(
            ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True},
        )
        with lock:
            results.append(result)
        ledger.close()

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(results) == n_threads
    published = [r for r in results if r.outcome is CoordinatorOutcome.PUBLISHED]
    occupied = [r for r in results if r.outcome is CoordinatorOutcome.OCCUPIED]
    assert len(published) == 1, results
    assert len(occupied) == n_threads - 1, results

    cs = CampaignStateStore(cs_path)
    row = cs.read(resource_key_for("O1"))
    assert row.payload["mission_id"] == published[0].mission_id


# --------------------------------------------------------------- read_handoff


def test_read_handoff_none_when_unoccupied(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    assert read_handoff(cs, "O1") is None


def test_read_handoff_returns_snapshot_when_active(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    published = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})

    snapshot = read_handoff(cs, "O1")
    assert isinstance(snapshot, HandoffSnapshot)
    assert snapshot.objective_id == "O1"
    assert snapshot.mission_id == published.mission_id
    assert len(snapshot.steps) == 1


def test_read_handoff_snapshot_is_deeply_immutable(tmp_path):
    """Closes the M7 ratification condition (Attack 13, PLAUSIBLE_RISK):
    a HandoffSnapshot's steps must not be mutable in-place. Both the outer
    container (tuple, no .append()) and each step (MappingProxyType, no
    __setitem__) must refuse mutation, and -- independently -- even if
    mutation were somehow possible, it must never affect a fresh read from
    durable storage (isolation, belt-and-suspenders)."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})

    snapshot = read_handoff(cs, "O1")

    with pytest.raises(TypeError):
        snapshot.steps[0]["action"] = "tampered"  # MappingProxyType blocks item assignment

    with pytest.raises(AttributeError):
        snapshot.steps.append({"step_id": "injected", "action": "evil"})  # tuple has no .append

    with pytest.raises(dataclasses.FrozenInstanceError):
        snapshot.steps = ()  # frozen dataclass blocks attribute reassignment

    # Isolation, independent of the immutability guarantees above: a fresh
    # read must be unaffected regardless.
    fresh = read_handoff(cs, "O1")
    assert fresh.steps[0]["action"] == "recon"

    # dict(step) remains the documented escape hatch for a consumer that
    # needs a plain, mutable, JSON-serializable copy (e.g. to build a
    # route_entrypoint.py payload).
    plain = dict(snapshot.steps[0])
    plain["action"] = "locally-modified-copy-only"
    assert snapshot.steps[0]["action"] == "recon"  # original view is untouched


def test_read_handoff_raises_on_malformed_payload(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    resource_key = resource_key_for("O1")
    cs.create(resource_key, AVAILABLE, {})
    row = cs.read(resource_key)
    cs.transition(resource_key, row.generation, AVAILABLE, ACTIVE, {"mission_id": "", "steps": []})

    with pytest.raises(MalformedHandoff):
        read_handoff(cs, "O1")


def test_coordinator_module_never_imports_route_entrypoint_or_mission_runner():
    """Structural, not behavioral: core.coordinator must not IMPORT
    core.route_entrypoint or core.mission_runner at all -- the coordinator
    can neither dispatch nor construct a MissionRunner even by accident.
    Checked via the actual import machinery, not a source-text substring
    search, since docstrings legitimately discuss both module names to
    explain why they are absent."""
    import core.coordinator as coordinator_module
    assert "route_entrypoint" not in coordinator_module.__dict__
    assert "MissionRunner" not in coordinator_module.__dict__
    assert not hasattr(coordinator_module, "route_entrypoint")
    assert not hasattr(coordinator_module, "mission_runner")


# ------------------------------------------------------------ release_occupancy


def test_release_false_when_not_active(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    assert release_occupancy(cs, "O1") is False  # no row at all

    cs.create(resource_key_for("O2"), AVAILABLE, {})
    assert release_occupancy(cs, "O2") is False  # already available


def test_release_never_writes_a_third_state(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})

    assert release_occupancy(cs, "O1") is True
    row = cs.read(resource_key_for("O1"))
    assert row.state in (AVAILABLE, ACTIVE)  # never "terminal" or anything else
    assert row.state == AVAILABLE


# ------------------------------------------------------ authorization-boundary proofs


def test_occupancy_active_does_not_imply_authorized(tmp_path):
    """Proposition 1: occupancy=active must never be readable as
    authorized=true. Publish a handoff, then revoke eligibility -- the
    occupancy row is still ACTIVE and read_handoff() still returns it
    unchanged, proving read_handoff() performs no authorization check of
    its own and occupancy state carries no authorization meaning."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    published = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert published.outcome is CoordinatorOutcome.PUBLISHED

    # Objective becomes ineligible after publication -- a fresh A5 call
    # now would NOT proceed, but occupancy is untouched by that change.
    ineligible_objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": False}])
    from core.a5_gate import A5GateVerdict, evaluate_cycle
    fresh = evaluate_cycle(ledger, cs, "O1", ineligible_objectives_path)
    assert fresh.verdict is A5GateVerdict.STOPPED

    snapshot = read_handoff(cs, "O1")
    assert snapshot is not None
    assert snapshot.mission_id == published.mission_id  # occupancy is unaware, unchanged


def test_stale_coordinator_a5_result_cannot_authorize_a_later_check(tmp_path):
    """Proposition 2: the coordinator's own A5 PROCEED verdict, captured at
    publish time, must never be re-used later -- a caller MUST call
    evaluate_cycle() fresh. This test proves the two are structurally
    decoupled: CoordinatorResult.a5_result is a snapshot, and calling
    evaluate_cycle() again independently reflects current state, not the
    coordinator's stored copy."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    published = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})

    from core.a5_gate import A5GateVerdict
    assert published.a5_result.verdict is A5GateVerdict.PROCEED

    ineligible_objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": False}])
    from core.a5_gate import evaluate_cycle
    fresh = evaluate_cycle(ledger, cs, "O1", ineligible_objectives_path)
    assert fresh.verdict is A5GateVerdict.STOPPED
    # published.a5_result is unaffected -- proving it is a frozen snapshot,
    # never re-consulted, never authoritative for a later decision.
    assert published.a5_result.verdict is A5GateVerdict.PROCEED


def test_mission_id_never_becomes_or_touches_the_a1_claim_key(tmp_path):
    """Proposition 7/structural: mission_id is a distinct operational
    identity from objective_id (occupancy's resource_key uses objective_id
    only), and the coordinator must never create, mutate, or touch an
    'a1-claim:' decision_id itself -- that row is A1's alone. mission_id
    legitimately appears inside A2's own OPERATIONAL bookkeeping keys
    (a2-plan:{planning_id}, since planning_id is deliberately the same
    freshly generated id) -- that is not an authorization concern, only
    the a1-claim: prefix is."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    _claim(ledger, "O1")
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    before = {r.decision_id for r in ledger.reconstruct() if r.decision_id.startswith("a1-claim:")}
    published = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    after = {r.decision_id for r in ledger.reconstruct() if r.decision_id.startswith("a1-claim:")}

    assert resource_key_for("O1") == "a5-coordinator-occupancy:O1"
    assert published.mission_id not in resource_key_for("O1")
    assert after == before  # the coordinator created zero new a1-claim: rows
    assert after == {"a1-claim:O1"}  # only the pre-existing A1 claim exists


def test_coordinator_never_calls_propose_or_commit_on_an_a1_claim_key(tmp_path):
    """Structural non-authorization proof, same technique
    tests/test_a5_gate.py already established for core/a5_gate.py: a
    ledger subclass whose propose()/commit() raise AssertionError if ever
    called with an 'a1-claim:' decision_id -- proves the coordinator
    cannot create a second authorization event even if its internal logic
    changes, not merely that it currently doesn't."""

    class NoA1WriteLedger(DecisionLedger):
        def propose(self, decision_id, payload):
            assert not decision_id.startswith("a1-claim:"), (
                f"coordinator must never propose an a1-claim: row, got {decision_id!r}"
            )
            return super().propose(decision_id, payload)

        def commit(self, decision_key):
            row = self.lookup_by_key(decision_key)
            if row is not None:
                assert not row.decision_id.startswith("a1-claim:"), (
                    f"coordinator must never commit an a1-claim: row, got {row.decision_id!r}"
                )
            return super().commit(decision_key)

    db_path = str(tmp_path / "decisions.db")
    setup_ledger = DecisionLedger(db_path)  # plain ledger: simulates A1 itself, not the coordinator
    _claim(setup_ledger, "O1")
    setup_ledger.close()

    ledger = NoA1WriteLedger(db_path)  # reopens the same db; a1-claim already committed by A1 above
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    objectives_path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])

    result = run_coordinator_cycle(ledger, cs, "O1", objectives_path, _envelope("O1"), {"hostA": True})
    assert result.outcome is CoordinatorOutcome.PUBLISHED


def test_read_handoff_rejects_non_dict_step(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    try:
        key = resource_key_for("O1")
        generation = cs.create(key, AVAILABLE, {})
        cs.transition(key, generation, AVAILABLE, ACTIVE, {
            "mission_id": "mission:test", "plan_id": "plan:test",
            "steps": [{"action": "recon"}, "not an object"],
        })
        with pytest.raises(MalformedHandoff, match="step 1 is not an object"):
            read_handoff(cs, "O1")
    finally:
        cs.close()
