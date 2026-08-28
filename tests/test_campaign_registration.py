"""
core/campaign_registration.py -- the INTENT -> DecisionLedger ->
CONFIRMED recovery protocol. Real process crash injection for the
register()-side and recover()-side boundaries (mirrors
tests/_a1_cycle_worker.py's real hard-kill methodology via
tests/_campaign_registration_worker.py); real threads/real separate
connections for concurrency and race orderings, per the same
methodology tests/test_a1_objective_selection.py already uses and
this campaign's own G1-review-v2.md validated for this exact protocol.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from core.campaign_state import CampaignStateStore
from core.campaign_registration import (
    REGISTERED, REGISTERING, TERMINAL,
    abandon_stuck_registration, decision_id_for, is_authorized,
    recover, register, resource_key_for,
)
from core.decision_ledger import DecisionLedger, DecisionState

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_campaign_registration_worker.py"


def _spawn(cs_db, dl_db, campaign_id, crash_mode, action="register"):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.Popen(
        [sys.executable, str(WORKER), str(cs_db), str(dl_db), campaign_id, crash_mode, action],
        cwd=str(REPO_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _decision_ledger_truth(dl_db, campaign_id):
    decision_id = decision_id_for(campaign_id)
    ledger = DecisionLedger(str(dl_db))
    rows = [r for r in ledger.reconstruct() if r.decision_id == decision_id]
    ledger.close()
    committed = [r for r in rows if r.state is DecisionState.COMMITTED]
    return len(rows), len(committed)


# ------------------------------------------------------------- normal lifecycle

def test_normal_registration_end_to_end(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    payload = {"campaign_id": "NORMAL-1", "objective_scope": ["O1"], "authorized_by": "op"}

    assert is_authorized(cs, "NORMAL-1") is False
    outcome = register(cs, ledger, "NORMAL-1", payload)
    assert outcome == "confirmed_this_call"  # register() now delegates to recover()'s vocabulary
    assert is_authorized(cs, "NORMAL-1") is True

    total, committed = _decision_ledger_truth(tmp_path / "dl.db", "NORMAL-1")
    assert total == 1
    assert committed == 1
    cs.close(); ledger.close()


# -------------------------------------------------- real process crash: register()

@pytest.mark.parametrize("crash_mode", ["crash_after_intent", "crash_after_propose", "crash_after_commit"])
def test_real_process_crash_during_register_then_recover(tmp_path, crash_mode):
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = f"CRASH-{crash_mode}"

    proc = _spawn(cs_db, dl_db, campaign_id, crash_mode)
    stdout, stderr = proc.communicate(timeout=15)
    assert proc.returncode == 137, (stdout, stderr)  # real hard kill, not a caught exception

    # A fresh process ("restart") now recovers.
    cs = CampaignStateStore(str(cs_db))
    ledger = DecisionLedger(str(dl_db))
    outcome = recover(cs, ledger, campaign_id)
    assert outcome in ("confirmed_this_call", "already_confirmed")
    assert is_authorized(cs, campaign_id) is True

    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1, f"expected exactly one registration, got {total}"
    assert committed == 1

    # Re-running recovery again must be a safe, idempotent no-op.
    outcome2 = recover(cs, ledger, campaign_id)
    assert outcome2 == "already_confirmed"
    total2, committed2 = _decision_ledger_truth(dl_db, campaign_id)
    assert (total2, committed2) == (total, committed), "repeated recovery must not add rows"
    cs.close(); ledger.close()


@pytest.mark.parametrize("crash_mode", ["crash_after_recover_propose", "crash_after_recover_commit"])
def test_real_process_crash_during_recovery_itself(tmp_path, crash_mode):
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = f"RCRASH-{crash_mode}"

    # First, crash the ORIGINAL sequence right after INTENT (before any
    # DecisionLedger call), leaving something for recovery to do.
    proc1 = _spawn(cs_db, dl_db, campaign_id, "crash_after_intent")
    stdout1, stderr1 = proc1.communicate(timeout=15)
    assert proc1.returncode == 137, (stdout1, stderr1)

    # Now crash the RECOVERY attempt itself, mid-sequence.
    proc2 = _spawn(cs_db, dl_db, campaign_id, crash_mode, action="recover")
    stdout2, stderr2 = proc2.communicate(timeout=15)
    assert proc2.returncode == 137, (stdout2, stderr2)

    # A second, fresh recovery attempt must still converge correctly.
    cs = CampaignStateStore(str(cs_db))
    ledger = DecisionLedger(str(dl_db))
    outcome = recover(cs, ledger, campaign_id)
    assert outcome in ("confirmed_this_call", "already_confirmed")
    assert is_authorized(cs, campaign_id) is True
    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1
    assert committed == 1
    cs.close(); ledger.close()


# --------------------------------------------------------- consumer window

def test_consumer_never_sees_premature_authorization(tmp_path):
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "CONSUMER-1"

    proc = _spawn(cs_db, dl_db, campaign_id, "crash_after_intent")
    proc.communicate(timeout=15)
    cs = CampaignStateStore(str(cs_db))
    assert is_authorized(cs, campaign_id) is False, "INTENT+ABSENT must not authorize"
    cs.close()

    cs_db2 = tmp_path / "cs2.db"
    dl_db2 = tmp_path / "dl2.db"
    proc2 = _spawn(cs_db2, dl_db2, campaign_id, "crash_after_commit")
    proc2.communicate(timeout=15)
    cs2 = CampaignStateStore(str(cs_db2))
    assert is_authorized(cs2, campaign_id) is False, "COMMITTED but not yet CONFIRMED must not authorize"
    cs2.close()

    ledger2 = DecisionLedger(str(dl_db2))
    cs2 = CampaignStateStore(str(cs_db2))
    recover(cs2, ledger2, campaign_id)
    assert is_authorized(cs2, campaign_id) is True
    cs2.close(); ledger2.close()


def test_malformed_intent_never_authorizes(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    cs.conn.execute(
        "INSERT INTO resource_state (resource_key, state, state_payload, generation, updated_at) "
        "VALUES (?,?,?,0,?)", (resource_key_for("MAL-1"), "registering", None, time.time()),
    )
    assert is_authorized(cs, "MAL-1") is False
    cs.close()


# ------------------------------------------------------- payload fidelity

def test_recovery_replays_exact_intent_payload_not_a_recomputed_one(tmp_path):
    """Direct test of the mandatory rule: recover() must use
    decision_payload exactly as stored in INTENT. A hand-built recovery
    that recomputes it (simulating a violation of the rule) is shown
    separately to produce a duplicate, orphaned registration -- proving
    the rule is load-bearing, not cosmetic."""
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "PAYLOAD-1"
    proc = _spawn(cs_db, dl_db, campaign_id, "crash_after_commit")
    proc.communicate(timeout=15)

    cs = CampaignStateStore(str(cs_db))
    ledger = DecisionLedger(str(dl_db))
    recover(cs, ledger, campaign_id)
    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1 and committed == 1
    cs.close(); ledger.close()


def test_recomputed_payload_would_create_duplicate_registration(tmp_path):
    """Demonstrates the hazard the mandatory payload-fidelity rule
    prevents: a hand-rolled 'recovery' that reconstructs the payload
    instead of reading it from INTENT produces a second, orphaned
    DecisionLedger row for the same logical campaign."""
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "PAYLOAD-BROKEN-1"
    proc = _spawn(cs_db, dl_db, campaign_id, "crash_after_commit")
    proc.communicate(timeout=15)

    decision_id = decision_id_for(campaign_id)
    recomputed_payload = {  # deliberately different from what the worker used
        "campaign_id": campaign_id, "objective_scope": ["O1-RECOMPUTED"], "authorized_by": "worker",
    }
    ledger = DecisionLedger(str(dl_db))
    ledger.propose(decision_id, recomputed_payload)  # violates the mandatory rule on purpose
    ledger.close()

    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 2, "recomputing the payload must be shown to create a duplicate row"


# ------------------------------------------------------------ concurrent recovery

def test_concurrent_recovery_converges_to_one_registration(tmp_path):
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "CONCURRENT-1"
    proc = _spawn(cs_db, dl_db, campaign_id, "crash_after_commit")
    proc.communicate(timeout=15)

    errors = []
    barrier = threading.Barrier(3)

    def worker():
        try:
            cs = CampaignStateStore(str(cs_db))
            ledger = DecisionLedger(str(dl_db))
            barrier.wait(timeout=10)
            recover(cs, ledger, campaign_id)
            cs.close(); ledger.close()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert not errors, errors
    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1 and committed == 1
    cs = CampaignStateStore(str(cs_db))
    assert is_authorized(cs, campaign_id) is True
    cs.close()


# --------------------------------------------------- original vs recovery races

def test_original_vs_recovery_simultaneous_confirm_race(tmp_path):
    """Ordering D: both actors attempt the identical CONFIRMED
    transition simultaneously from an already-COMMITTED state."""
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "RACE-D-1"
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    cs = CampaignStateStore(str(cs_db))
    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id, "decision_payload": payload})
    ledger = DecisionLedger(str(dl_db))
    rec = ledger.propose(decision_id, payload)
    ledger.commit(rec.decision_key)
    ledger.close()
    generation = cs.read(resource_key).generation
    cs.close()

    outcomes = {}
    errors = []
    barrier = threading.Barrier(2)

    def actor(name):
        try:
            c = CampaignStateStore(str(cs_db))
            barrier.wait(timeout=10)
            result = c.transition(
                resource_key, generation, REGISTERING, REGISTERED,
                {"phase": "confirmed", "decision_id": decision_id, "decision_payload": payload},
            )
            outcomes[name] = result
            c.close()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    t1 = threading.Thread(target=actor, args=("original",))
    t2 = threading.Thread(target=actor, args=("recovery",))
    t1.start(); t2.start()
    t1.join(timeout=10); t2.join(timeout=10)

    assert not errors, errors
    winners = [k for k, v in outcomes.items() if v is not None]
    losers = [k for k, v in outcomes.items() if v is None]
    assert len(winners) == 1 and len(losers) == 1, outcomes

    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1 and committed == 1
    cs = CampaignStateStore(str(cs_db))
    assert is_authorized(cs, campaign_id) is True
    cs.close()


def test_full_unpaused_race_original_vs_three_recovery_workers(tmp_path):
    """Ordering F: original runs its entire, un-paused sequence while
    3 recovery workers race it the whole time (no forced pause point)."""
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    campaign_id = "RACE-F-1"
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}

    cs_setup = CampaignStateStore(str(cs_db))
    cs_setup.close()
    DecisionLedger(str(dl_db)).close()

    errors = []
    n_recovery = 3
    start_barrier = threading.Barrier(1 + n_recovery)

    def original_worker():
        start_barrier.wait(timeout=10)
        cs = CampaignStateStore(str(cs_db))
        ledger = DecisionLedger(str(dl_db))
        register(cs, ledger, campaign_id, payload)
        cs.close(); ledger.close()

    def recovery_worker(idx):
        try:
            start_barrier.wait(timeout=10)
            for _ in range(50):
                cs = CampaignStateStore(str(cs_db))
                ledger = DecisionLedger(str(dl_db))
                outcome = recover(cs, ledger, campaign_id)
                cs.close(); ledger.close()
                if outcome not in ("no_row", "intent_incomplete"):
                    return
                time.sleep(0.001)
        except BaseException as e:  # noqa: BLE001
            errors.append((idx, e))

    threads = [threading.Thread(target=original_worker)]
    threads += [threading.Thread(target=recovery_worker, args=(i,)) for i in range(n_recovery)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert not errors, errors
    total, committed = _decision_ledger_truth(dl_db, campaign_id)
    assert total == 1 and committed == 1
    cs = CampaignStateStore(str(cs_db))
    assert is_authorized(cs, campaign_id) is True
    cs.close()


# ------------------------------------------------------- permanently pending

def test_permanently_registering_never_authorizes_and_can_be_abandoned(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    campaign_id = "STUCK-1"
    resource_key = resource_key_for(campaign_id)
    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id_for(campaign_id), "decision_payload": None})

    assert is_authorized(cs, campaign_id) is False

    result = abandon_stuck_registration(cs, campaign_id)
    assert result is not None
    row = cs.read(resource_key)
    assert row.state == TERMINAL

    # A terminal, abandoned registration must never subsequently authorize.
    assert is_authorized(cs, campaign_id) is False

    # And it must remain a permanent dead end -- no further transition,
    # even attempting to re-enter "registering", may succeed.
    resurrect = cs.transition(resource_key, row.generation, TERMINAL, REGISTERING, {})
    assert resurrect is None
    cs.close()


# --------------------------------------------------- G3-review.md regression tests
#
# These reproduce, verbatim, the two failing traces an independent
# adversarial review (campaigns/A5-campaign-identity/G3-review.md)
# found against the pre-G0-v2 implementation, and assert they no
# longer succeed against the corrected register()->recover() delegation
# (campaigns/A5-campaign-identity/G0-design-v2.md,
# campaigns/A5-campaign-identity/G1-review-v3.md).

def test_register_retry_with_divergent_payload_does_not_duplicate(tmp_path):
    """G3 Finding 1, sequential form. A second register() call for an
    existing campaign, with a payload that differs from the one stored
    in INTENT, must never produce a second DecisionLedger row -- the
    stored payload is authoritative, the second call's payload is
    ignored."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    payload_a = {"campaign_id": "DIVERGE-1", "objective_scope": ["O1"], "authorized_by": "A"}
    payload_b = {"campaign_id": "DIVERGE-1", "objective_scope": ["O2"], "authorized_by": "B"}

    r1 = register(cs, ledger, "DIVERGE-1", payload_a)
    r2 = register(cs, ledger, "DIVERGE-1", payload_b)  # divergent payload, ordinary retry shape

    assert r1 == "confirmed_this_call"
    assert r2 == "already_confirmed"
    total, committed = _decision_ledger_truth(tmp_path / "dl.db", "DIVERGE-1")
    assert total == 1, "a divergent retry payload must never create a second registration"
    assert committed == 1
    cs.close(); ledger.close()


def test_register_retry_with_divergent_payload_under_true_concurrency(tmp_path):
    """G3 Finding 1, concurrent form."""
    cs_db = tmp_path / "cs.db"
    dl_db = tmp_path / "dl.db"
    CampaignStateStore(str(cs_db)).close()
    DecisionLedger(str(dl_db)).close()
    payload_a = {"campaign_id": "DIVERGE-2", "objective_scope": ["O1"], "authorized_by": "A"}
    payload_b = {"campaign_id": "DIVERGE-2", "objective_scope": ["O2"], "authorized_by": "B"}

    errors = []
    barrier = threading.Barrier(2)

    def worker(payload):
        try:
            cs = CampaignStateStore(str(cs_db))
            ledger = DecisionLedger(str(dl_db))
            barrier.wait(timeout=10)
            register(cs, ledger, "DIVERGE-2", payload)
            cs.close(); ledger.close()
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    t1 = threading.Thread(target=worker, args=(payload_a,))
    t2 = threading.Thread(target=worker, args=(payload_b,))
    t1.start(); t2.start()
    t1.join(timeout=10); t2.join(timeout=10)

    assert not errors, errors
    total, committed = _decision_ledger_truth(dl_db, "DIVERGE-2")
    assert total == 1
    assert committed == 1


def test_register_against_terminal_campaign_is_refused(tmp_path):
    """G3 Finding 2. register() against an already-abandoned campaign
    must not touch DecisionLedger at all, must not authorize, and must
    report the true outcome ("terminal"), not a false "success"."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    campaign_id = "ABANDONED-1"
    resource_key = resource_key_for(campaign_id)
    original_payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}

    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id_for(campaign_id),
               "decision_payload": original_payload})
    row = cs.read(resource_key)
    assert abandon_stuck_registration(cs, campaign_id) is not None
    assert cs.read(resource_key).state == TERMINAL

    retry_payload = {"campaign_id": campaign_id, "objective_scope": ["O-NEW"], "authorized_by": "retry"}
    outcome = register(cs, ledger, campaign_id, retry_payload)

    assert outcome == "terminal", "register() must not falsely report success for an abandoned campaign"
    assert is_authorized(cs, campaign_id) is False
    total, committed = _decision_ledger_truth(tmp_path / "dl.db", campaign_id)
    assert total == 0, "an abandoned campaign must never gain a DecisionLedger row via register()"
    assert committed == 0
    cs.close(); ledger.close()


# --------------------------------------------------- G3-review-v2.md regression tests
#
# Reproduces, deterministically, the TOCTOU an independent adversarial
# review (campaigns/A5-campaign-identity/G3-review-v2.md) found: a
# concurrent abandon_stuck_registration() landing between recover()'s
# DecisionLedger commit and its final CONFIRMED transition. Fixed per
# campaigns/A5-campaign-identity/G0-design-v3.md.

def test_abandon_racing_in_flight_recovery_reports_honestly(tmp_path, monkeypatch):
    """Deterministic reproduction: fires a real, independent
    abandon_stuck_registration() call at the exact instant between
    DecisionLedger.commit() landing and recover()'s final CAS attempt,
    via a monkeypatched DecisionLedger.commit(). Confirms the outcome
    is the new, honest "registered_but_campaign_terminated" -- never
    the old, misleading "confirmed_lost_race" -- and that the accepted
    DecisionLedger commit (per G0-design-v3.md's Question 1) is
    retained while is_authorized() stays correctly False."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    campaign_id = "TOCTOU-1"
    resource_key = resource_key_for(campaign_id)
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}
    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id_for(campaign_id), "decision_payload": payload})

    real_commit = DecisionLedger.commit
    fired = {"done": False}

    def commit_then_abandon(self, decision_key):
        won = real_commit(self, decision_key)
        if won and not fired["done"]:
            fired["done"] = True
            abandon_cs = CampaignStateStore(str(tmp_path / "cs.db"))
            row = abandon_cs.read(resource_key)
            result = abandon_cs.transition(
                resource_key, row.generation, REGISTERING, TERMINAL,
                {"phase": "abandoned", "reason": "operator-initiated"},
            )
            assert result is not None, "test setup: abandon must win deterministically here"
            abandon_cs.close()
        return won

    monkeypatch.setattr(DecisionLedger, "commit", commit_then_abandon)
    outcome = recover(cs, ledger, campaign_id)
    monkeypatch.undo()

    assert outcome == "registered_but_campaign_terminated"
    assert is_authorized(cs, campaign_id) is False
    assert cs.read(resource_key).state == TERMINAL
    total, committed = _decision_ledger_truth(tmp_path / "dl.db", campaign_id)
    assert total == 1 and committed == 1, (
        "the DecisionLedger commit is an accepted historical fact (G0-design-v3.md "
        "Question 1) -- it must NOT be duplicated or lost, only honestly reported"
    )
    cs.close(); ledger.close()


def test_abandon_racing_in_flight_recovery_via_register_delegation(tmp_path, monkeypatch):
    """Same TOCTOU, reached through register()'s public entry point
    (which delegates to recover()) rather than calling recover()
    directly."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    campaign_id = "TOCTOU-2"
    resource_key = resource_key_for(campaign_id)
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}

    real_commit = DecisionLedger.commit
    fired = {"done": False}

    def commit_then_abandon(self, decision_key):
        won = real_commit(self, decision_key)
        if won and not fired["done"]:
            fired["done"] = True
            abandon_cs = CampaignStateStore(str(tmp_path / "cs.db"))
            row = abandon_cs.read(resource_key)
            abandon_cs.transition(
                resource_key, row.generation, REGISTERING, TERMINAL,
                {"phase": "abandoned", "reason": "operator-initiated"},
            )
            abandon_cs.close()
        return won

    monkeypatch.setattr(DecisionLedger, "commit", commit_then_abandon)
    outcome = register(cs, ledger, campaign_id, payload)  # first call -- writes INTENT itself
    monkeypatch.undo()

    assert outcome == "registered_but_campaign_terminated"
    assert is_authorized(cs, campaign_id) is False
    cs.close(); ledger.close()


# --------------------------------------------------- G3-review-v3.md regression tests
#
# recover() has 8 distinct string outcomes; an independent adversarial
# review (campaigns/A5-campaign-identity/G3-review-v3.md) found that
# "confirmed_lost_race" and "already_confirmed_by_someone_else" -- the
# two outcomes this whole TOCTOU-fix round depends on correctly
# distinguishing from "registered_but_campaign_terminated" -- were
# never exercised by exact value through recover()'s own branch logic.
# These two tests close that gap, deterministically, through the real
# function (not by bypassing it with a direct cs.transition() call).

def test_recover_returns_already_confirmed_by_someone_else_by_exact_value(tmp_path, monkeypatch):
    """Forces a concurrent recover() to fully confirm the row between
    this call's own DecisionLedger commit and its pre-transition
    re-read of campaign-state."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    campaign_id = "ACBSE-1"
    resource_key = resource_key_for(campaign_id)
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}
    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id_for(campaign_id), "decision_payload": payload})

    real_commit = DecisionLedger.commit
    fired = {"done": False}

    def commit_then_confirm_elsewhere(self, decision_key):
        won = real_commit(self, decision_key)
        if won and not fired["done"]:
            fired["done"] = True
            other_cs = CampaignStateStore(str(tmp_path / "cs.db"))
            other_ledger = DecisionLedger(str(tmp_path / "dl.db"))
            other_outcome = recover(other_cs, other_ledger, campaign_id)
            assert other_outcome == "confirmed_this_call"
            other_cs.close(); other_ledger.close()
        return won

    monkeypatch.setattr(DecisionLedger, "commit", commit_then_confirm_elsewhere)
    outcome = recover(cs, ledger, campaign_id)
    monkeypatch.undo()

    assert outcome == "already_confirmed_by_someone_else"
    assert is_authorized(cs, campaign_id) is True
    total, committed = _decision_ledger_truth(tmp_path / "dl.db", campaign_id)
    assert total == 1 and committed == 1
    cs.close(); ledger.close()


def test_recover_returns_confirmed_lost_race_by_exact_value(tmp_path, monkeypatch):
    """Forces a concurrent recover() to win the CONFIRMED transition
    in the narrower window between this call's own pre-transition
    re-read and its actual transition() call -- distinct from the
    "already_confirmed_by_someone_else" case above only in exactly
    when the race lands."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    ledger = DecisionLedger(str(tmp_path / "dl.db"))
    campaign_id = "CLR-1"
    resource_key = resource_key_for(campaign_id)
    payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}
    cs.create(resource_key, REGISTERING,
              {"phase": "intent", "decision_id": decision_id_for(campaign_id), "decision_payload": payload})

    real_transition = CampaignStateStore.transition
    fired = {"done": False}

    def transition_hook(self, key, expected_generation, required_current_state, new_state, new_payload):
        if key == resource_key and new_state == REGISTERED and not fired["done"]:
            fired["done"] = True
            other_cs = CampaignStateStore(str(tmp_path / "cs.db"))
            other_ledger = DecisionLedger(str(tmp_path / "dl.db"))
            other_outcome = recover(other_cs, other_ledger, campaign_id)
            assert other_outcome == "confirmed_this_call"
            other_cs.close(); other_ledger.close()
        return real_transition(self, key, expected_generation, required_current_state, new_state, new_payload)

    monkeypatch.setattr(CampaignStateStore, "transition", transition_hook)
    outcome = recover(cs, ledger, campaign_id)
    monkeypatch.undo()

    assert outcome == "confirmed_lost_race"
    assert is_authorized(cs, campaign_id) is True
    total, committed = _decision_ledger_truth(tmp_path / "dl.db", campaign_id)
    assert total == 1 and committed == 1
    cs.close(); ledger.close()


# --------------------------------------------------- G3-v2 evidence closure
#
# test_abandon_racing_in_flight_recovery_via_register_delegation (above)
# proves the TOCTOU fix is correct in the exact race window, via a
# deterministic DecisionLedger.commit() hook. It does not by itself
# demonstrate the fix holds under genuine, unhooked OS-scheduled
# concurrency on register()'s delegation path specifically. The closest
# prior evidence for that -- G3-review-v3.md's "80/80 natural-timing
# ... through register()'s delegation" claim -- comes from an
# unarchived Fable review transcript, which per this campaign's own
# evidence rules cannot be treated as Tier-1 without independent
# reproduction. This test supplies that reproduction.

def test_g3v2_concurrent_delegation_storm(tmp_path):
    """Real threads, real separate sqlite connections, no monkeypatching:
    several concurrent register() callers (the delegation path) racing
    a concurrent abandon_stuck_registration() caller for the same new
    campaign, repeated across many trials to sample real scheduler
    interleavings rather than assert one lucky run.

    This does not force the race into the TOCTOU window the way the
    deterministic test above does -- natural timing may or may not land
    there on any given trial. What is asserted on EVERY trial,
    regardless of which interleaving the real scheduler happened to
    produce, are the invariants that must hold no matter what:
      - no worker raises or returns an outcome outside the documented
        vocabulary (in particular, never "no_row" or "intent_incomplete"
        -- unreachable once any worker has raced past cs.create());
      - at most one COMMITTED DecisionLedger row ever exists for the
        campaign (the non-negotiable "sole authoritative fact" rule);
      - is_authorized() is never True while the row is TERMINAL;
      - the final durable state, DecisionLedger truth, and
        is_authorized() agree with each other.

    The actual observed distribution across trials (how often the
    abandoner won vs. lost) is printed, not asserted to any particular
    split -- a natural-timing race is not guaranteed to land in either
    outcome on any given run, and asserting a specific split would be
    exactly the "ceremonial test" this evidence-closure task forbids.
    """
    legal_outcomes = {
        "confirmed_this_call", "already_confirmed",
        "already_confirmed_by_someone_else", "confirmed_lost_race",
        "registered_but_campaign_terminated", "terminal",
    }
    n_trials = 40
    n_register_workers = 4
    outcome_counts: dict[str, int] = {}
    abandon_won_count = 0

    for trial in range(n_trials):
        cs_db = tmp_path / f"storm_cs_{trial}.db"
        dl_db = tmp_path / f"storm_dl_{trial}.db"
        campaign_id = f"STORM-{trial}"
        payload = {"campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "op"}
        resource_key = resource_key_for(campaign_id)

        CampaignStateStore(str(cs_db)).close()
        DecisionLedger(str(dl_db)).close()

        results = []
        errors = []
        lock = threading.Lock()
        start_barrier = threading.Barrier(n_register_workers + 1)

        def register_worker():
            try:
                start_barrier.wait(timeout=10)
                cs = CampaignStateStore(str(cs_db))
                ledger = DecisionLedger(str(dl_db))
                outcome = register(cs, ledger, campaign_id, payload)
                cs.close(); ledger.close()
                with lock:
                    results.append(outcome)
            except BaseException as e:  # noqa: BLE001
                with lock:
                    errors.append(e)

        def abandoner():
            try:
                start_barrier.wait(timeout=10)
                # No forced synchronization point beyond the shared
                # start -- relies on genuine scheduler interleaving
                # with the register() workers' propose/commit sequence
                # to sometimes land inside the TOCTOU window.
                deadline = time.monotonic() + 0.2
                while time.monotonic() < deadline:
                    cs = CampaignStateStore(str(cs_db))
                    abandon_stuck_registration(cs, campaign_id)
                    cs.close()
            except BaseException as e:  # noqa: BLE001
                with lock:
                    errors.append(e)

        threads = [threading.Thread(target=register_worker) for _ in range(n_register_workers)]
        threads.append(threading.Thread(target=abandoner))
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        assert not errors, f"trial {trial}: worker raised: {errors}"
        assert len(results) == n_register_workers, f"trial {trial}: missing results: {results}"
        for outcome in results:
            assert outcome in legal_outcomes, (
                f"trial {trial}: outcome {outcome!r} outside the documented vocabulary"
            )
            outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1

        total, committed = _decision_ledger_truth(dl_db, campaign_id)
        assert committed <= 1, (
            f"trial {trial}: {committed} COMMITTED DecisionLedger rows for one "
            f"campaign -- duplicate authoritative record"
        )

        cs = CampaignStateStore(str(cs_db))
        row = cs.read(resource_key)
        authorized = is_authorized(cs, campaign_id)
        cs.close()

        assert row is not None, f"trial {trial}: no durable row survived the storm"
        if row.state == TERMINAL:
            abandon_won_count += 1
            assert authorized is False, f"trial {trial}: is_authorized() True on a TERMINAL row"
            assert committed <= 1
        else:
            assert row.state == REGISTERED and row.payload.get("phase") == "confirmed"
            assert authorized is True
            assert committed == 1

    print(
        f"\ntest_g3v2_concurrent_delegation_storm: {n_trials} trials, "
        f"abandoner won {abandon_won_count}/{n_trials}, "
        f"register() outcome distribution: {outcome_counts}"
    )
