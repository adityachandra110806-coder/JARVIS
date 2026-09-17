"""
Tests for core/a5_gate.py -- the A5 authorization/eligibility gate.

Methodology mirrors tests/test_eligibility_streak.py and
tests/test_a1_objective_selection.py: real sqlite files on disk (never
mocked), real threads for concurrency, real fresh instances for restart
reconstruction.

These tests prove exactly the gate's own scope: A1-claim verification,
eligibility resolution, and the Section-11 persists-at-3 rule feeding a
terminal-or-proceed verdict. They do not exercise, and this module does
not implement, A2 planning integration, MissionRunner dispatch, or any
continuous-cycle orchestration -- see core/a5_gate.py's module docstring.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core.a5_gate import (
    A5GateVerdict,
    PERSISTS_THRESHOLD,
    evaluate_cycle,
    is_objective_claimed,
    resume_after_restart,
)
from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger
from core.eligibility_streak import resource_key_for
from core.objective_selector import run_cycle

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKER = REPO_ROOT / "tests" / "_a5_gate_restart_worker.py"


def _write_objectives(path: Path, entries) -> None:
    path.write_text(json.dumps({"objectives": entries}), encoding="utf-8")


def _claim(ledger: DecisionLedger, objectives_path: Path, cycle_id: str = "setup-cycle"):
    """Real A1 claim via the actual, unmodified run_cycle() -- never a
    hand-rolled propose()/commit() call -- so these tests exercise the
    real durable fact the gate reads."""
    return run_cycle(ledger, str(objectives_path), cycle_id)


# --------------------------------------------------------- authorization

def test_unauthorized_when_no_claim_exists_at_all(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))

    assert result.verdict is A5GateVerdict.UNAUTHORIZED
    assert result.claim_verified is False
    assert result.eligibility_result is None
    assert result.streak is None
    # No side effect: the eligibility-streak row for O1 must not exist.
    assert cs.read(resource_key_for("O1")) is None


def test_unauthorized_when_claim_is_pending_not_committed(tmp_path):
    """A PENDING (proposed but not committed) row must not count as a
    verified claim -- proves the gate checks state, not mere existence."""
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    ledger.propose("a1-claim:O1", {"objective_id": "O1"})  # never committed

    assert is_objective_claimed(ledger, "O1") is False
    result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))
    assert result.verdict is A5GateVerdict.UNAUTHORIZED


def test_unauthorized_for_a_different_objective_id_than_the_claimed_one(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [
        {"objective_id": "O1", "eligible": True},
        {"objective_id": "O2", "eligible": True},
    ])
    _claim(ledger, objectives_path)  # claims O1 (single eligible unclaimed candidate)

    result = evaluate_cycle(ledger, cs, "O2", str(objectives_path))
    assert result.verdict is A5GateVerdict.UNAUTHORIZED


def test_gate_never_calls_propose_or_commit_on_the_ledger(tmp_path):
    """Structural non-authorization proof: a DecisionLedger subclass that
    raises if propose()/commit() is ever called. evaluate_cycle() must
    never trigger either, whether the claim is present or absent."""
    class NoWriteLedger(DecisionLedger):
        def propose(self, *a, **kw):
            raise AssertionError("evaluate_cycle() must never propose a decision")

        def commit(self, *a, **kw):
            raise AssertionError("evaluate_cycle() must never commit a decision")

    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    # Establish a real claim first, using an ordinary ledger instance.
    setup_ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    _claim(setup_ledger, objectives_path)
    setup_ledger.close()

    guarded = NoWriteLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))

    # Claimed case.
    result = evaluate_cycle(guarded, cs, "O1", str(objectives_path))
    assert result.verdict is A5GateVerdict.PROCEED

    # Unclaimed case.
    result2 = evaluate_cycle(guarded, cs, "O_NEVER_CLAIMED", str(objectives_path))
    assert result2.verdict is A5GateVerdict.UNAUTHORIZED


def test_same_objective_no_second_authorization_after_repeated_cycles(tmp_path):
    """Repeated evaluate_cycle() calls for one already-claimed objective
    must never increase the number of a1-claim rows for it."""
    from core.decision_ledger import DecisionState

    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    for _ in range(5):
        evaluate_cycle(ledger, cs, "O1", str(objectives_path))

    committed_claims = [
        r for r in ledger.reconstruct()
        if r.state is DecisionState.COMMITTED and r.decision_id == "a1-claim:O1"
    ]
    assert len(committed_claims) == 1


# ----------------------------------------------------------- eligibility

def test_proceed_when_claimed_and_eligible(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))
    assert result.verdict is A5GateVerdict.PROCEED
    assert result.eligibility_result == "eligible"
    assert result.streak == 0


def test_stopped_when_claimed_and_ineligible(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    # Operator flips eligibility after the claim -- claim itself is untouched.
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": False}])
    result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))

    assert result.verdict is A5GateVerdict.STOPPED
    assert result.eligibility_result == "ineligible"
    assert is_objective_claimed(ledger, "O1") is True  # claim row untouched


def test_stopped_when_claimed_objective_absent_from_objectives_file(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    _write_objectives(objectives_path, [{"objective_id": "OTHER", "eligible": True}])
    result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))

    assert result.verdict is A5GateVerdict.STOPPED
    assert result.eligibility_result == "ineligible"


def test_withheld_when_unknown_below_persists_threshold(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    missing_path = str(tmp_path / "does_not_exist.json")  # load_objectives() raises

    r1 = evaluate_cycle(ledger, cs, "O1", missing_path)
    assert r1.verdict is A5GateVerdict.WITHHELD
    assert r1.eligibility_result == "unknown"
    assert r1.streak == 1

    r2 = evaluate_cycle(ledger, cs, "O1", missing_path)
    assert r2.verdict is A5GateVerdict.WITHHELD
    assert r2.streak == 2


def test_stopped_when_unknown_streak_reaches_persists_threshold(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    missing_path = str(tmp_path / "does_not_exist.json")

    results = [evaluate_cycle(ledger, cs, "O1", missing_path) for _ in range(PERSISTS_THRESHOLD)]

    assert [r.verdict for r in results[:-1]] == [A5GateVerdict.WITHHELD] * (PERSISTS_THRESHOLD - 1)
    assert results[-1].verdict is A5GateVerdict.STOPPED
    assert results[-1].streak == PERSISTS_THRESHOLD
    assert "persists" in results[-1].reason or "unrecoverable" in results[-1].reason
    assert is_objective_claimed(ledger, "O1") is True  # claim row untouched by the stop


def test_streak_resets_after_eligible_then_resumes_unknown_counting(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    missing_path = str(tmp_path / "does_not_exist.json")
    evaluate_cycle(ledger, cs, "O1", missing_path)  # streak -> 1
    evaluate_cycle(ledger, cs, "O1", missing_path)  # streak -> 2

    eligible_result = evaluate_cycle(ledger, cs, "O1", str(objectives_path))  # Eligible -> reset
    assert eligible_result.verdict is A5GateVerdict.PROCEED
    assert eligible_result.streak == 0

    r = evaluate_cycle(ledger, cs, "O1", missing_path)  # streak -> 1 again, not 3
    assert r.verdict is A5GateVerdict.WITHHELD
    assert r.streak == 1


# -------------------------------------------------------------- restart

def test_resume_after_restart_reconstructs_streak_from_fresh_instances(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])
    _claim(ledger, objectives_path)

    missing_path = str(tmp_path / "does_not_exist.json")
    evaluate_cycle(ledger, cs, "O1", missing_path)
    evaluate_cycle(ledger, cs, "O1", missing_path)
    ledger.close()
    cs.close()

    # Genuinely fresh instances, same db files -- simulates process restart.
    fresh_ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    fresh_cs = CampaignStateStore(str(tmp_path / "cs.db"))

    inherited = resume_after_restart(fresh_cs, "O1")
    assert inherited == 2

    assert is_objective_claimed(fresh_ledger, "O1") is True

    r = evaluate_cycle(fresh_ledger, fresh_cs, "O1", missing_path)
    assert r.verdict is A5GateVerdict.STOPPED  # 2 inherited + this cycle = 3
    assert r.streak == 3


def test_resume_after_real_subprocess_kill_reconstructs_streak(tmp_path):
    """F-044: real subprocess hard-kill, not same-process object recreation --
    mirrors tests/test_eligibility_streak.py's real-restart methodology."""
    decisions_db = str(tmp_path / "decisions.db")
    cs_db = str(tmp_path / "cs.db")
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [
        sys.executable, str(WORKER),
        decisions_db, cs_db, str(objectives_path), "O1",
        "2", "1",  # 2 cycles total, hard-exit right after index 1 (the 2nd)
    ]
    proc = subprocess.run(
        argv, cwd=str(REPO_ROOT), env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 137, (proc.stdout, proc.stderr)  # real hard kill, not 0

    # Genuinely fresh instances in THIS process, opened only after the
    # worker process has actually terminated -- no simulation.
    fresh_ledger = DecisionLedger(decisions_db)
    try:
        fresh_cs = CampaignStateStore(cs_db)
        try:
            inherited = resume_after_restart(fresh_cs, "O1")
            assert inherited == 2
            assert is_objective_claimed(fresh_ledger, "O1") is True

            missing_path = str(objectives_path) + ".does-not-exist"
            r = evaluate_cycle(fresh_ledger, fresh_cs, "O1", missing_path)
            assert r.verdict is A5GateVerdict.STOPPED
            assert r.streak == 3
        finally:
            fresh_cs.close()
    finally:
        fresh_ledger.close()


# ----------------------------------------------------------- concurrency

def test_concurrent_evaluate_cycle_calls_no_lost_updates(tmp_path):
    db_path = str(tmp_path / "decisions.db")
    cs_path = str(tmp_path / "cs.db")
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    setup_ledger = DecisionLedger(db_path)
    _claim(setup_ledger, objectives_path)
    setup_ledger.close()

    missing_path = str(tmp_path / "does_not_exist.json")
    n_threads = 6
    verdicts = []
    lock = threading.Lock()
    barrier = threading.Barrier(n_threads, timeout=15)

    setup_cs = CampaignStateStore(cs_path)
    setup_cs.close()

    def worker():
        ledger = DecisionLedger(db_path)
        cs = CampaignStateStore(cs_path)
        barrier.wait()
        result = evaluate_cycle(ledger, cs, "O1", missing_path)
        with lock:
            verdicts.append(result)
        ledger.close()
        cs.close()

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    streaks = sorted(v.streak for v in verdicts)
    assert streaks == list(range(1, n_threads + 1)), streaks
    # Uncoordinated concurrent callers: every verdict whose durable streak
    # reached or passed the persists threshold must be STOPPED (fail-closed
    # -- a streak of 4/5/6 is at least as much an unrecoverable-dependency
    # failure as exactly 3, never a reason to report WITHHELD instead), and
    # every verdict below it must be WITHHELD. No lost/duplicated streak
    # value, and no streak >= threshold is ever misclassified as non-stop.
    for v in verdicts:
        if v.streak >= PERSISTS_THRESHOLD:
            assert v.verdict is A5GateVerdict.STOPPED, v
        else:
            assert v.verdict is A5GateVerdict.WITHHELD, v


def test_concurrent_calls_never_produce_duplicate_a1_claims(tmp_path):
    """Independent of streak concurrency: repeated concurrent gate reads
    against one claimed objective must never see more than one committed
    claim row, since the gate never writes to DecisionLedger at all."""
    from core.decision_ledger import DecisionState

    db_path = str(tmp_path / "decisions.db")
    cs_path = str(tmp_path / "cs.db")
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    setup_ledger = DecisionLedger(db_path)
    _claim(setup_ledger, objectives_path)
    setup_ledger.close()

    barrier = threading.Barrier(6, timeout=15)

    def worker():
        ledger = DecisionLedger(db_path)
        cs = CampaignStateStore(cs_path)
        barrier.wait()
        evaluate_cycle(ledger, cs, "O1", str(objectives_path))
        ledger.close()
        cs.close()

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    final_ledger = DecisionLedger(db_path)
    committed_claims = [
        r for r in final_ledger.reconstruct()
        if r.state is DecisionState.COMMITTED and r.decision_id == "a1-claim:O1"
    ]
    assert len(committed_claims) == 1
