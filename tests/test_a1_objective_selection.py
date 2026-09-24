"""A1 -- autonomous choice remains bounded by durable operator authority.

The restart cases use real hard-killed processes and fresh SQLite connections;
the deciding process is never accepted as the sole judge of persisted state.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core.decision_ledger import DecisionLedger, DecisionState
from core.objective_selector import (
    _encode_component,
    _owner_decision_id,
    Objective,
    SelectionOutcome,
    load_objectives,
    run_cycle,
    select_candidate,
)
from security.scope_guard import ScopeGuard, ScopeViolation

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_a1_cycle_worker.py"


def _write_objectives(path: Path, objectives: list[dict]) -> None:
    path.write_text(json.dumps({"objectives": objectives}), encoding="utf-8")


def _spawn(
    db_path: Path,
    objectives_path: Path,
    cycle_id: str,
    mode: str = "normal",
) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [
        sys.executable,
        str(WORKER),
        str(db_path),
        str(objectives_path),
        cycle_id,
    ]
    if mode != "normal":
        argv.append(mode)
    return subprocess.Popen(
        argv,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _read_line_then_kill(proc: subprocess.Popen, expect_prefix: str) -> str:
    line = proc.stdout.readline()
    if line.startswith(expect_prefix):
        proc.kill()
        proc.wait(timeout=10)
        assert proc.returncode is not None
        return line.strip()
    proc.kill()
    proc.wait(timeout=10)
    raise AssertionError(
        f"worker never printed a line starting with {expect_prefix!r}; "
        f"stdout seen: {line!r}, stderr: {proc.stderr.read()!r}"
    )


def test_case_a_single_eligible_selects():
    selection = select_candidate([Objective("only", True)], set())
    assert selection.outcome is SelectionOutcome.SELECT
    assert selection.objective_id == "only"
    assert selection.reason == "single eligible unclaimed candidate"


def test_case_b_explicit_priority_resolves():
    objectives = [Objective("lower", True, 4), Objective("higher", True, 9)]
    selection = select_candidate(objectives, set())
    assert selection.outcome is SelectionOutcome.SELECT
    assert selection.objective_id == "higher"
    assert "9" in selection.reason

    tied = select_candidate(
        [Objective("first", True, 9), Objective("second", True, 9)],
        set(),
    )
    assert tied.outcome is SelectionOutcome.PARK
    assert tied.objective_id is None
    assert tied.reason == "multiple eligible candidates tied at the highest priority"


def test_case_c_ambiguous_eligibility_parks():
    selection = select_candidate(
        [Objective("zeta", True), Objective("alpha", True)],
        set(),
    )
    assert selection.outcome is SelectionOutcome.PARK
    assert selection.objective_id is None
    assert selection.reason == (
        "multiple eligible candidates without a complete priority ordering"
    )


def test_case_d_nothing_eligible_no_decision():
    selection = select_candidate(
        [Objective("first", False), Objective("second", False, 10)],
        set(),
    )
    assert selection.outcome is SelectionOutcome.NO_DECISION
    assert selection.objective_id is None
    assert selection.reason == "nothing eligible remains unclaimed"


def test_restart_reconstructs_committed_selection(tmp_path):
    db_path = tmp_path / "restart_committed.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "restart-a", "eligible": True}])

    proc = _spawn(db_path, objectives_path, "cycle-restart")
    line = _read_line_then_kill(proc, "DECIDED")
    restart_marker = f"a1-cycle2:{_encode_component('cycle-restart')}:"
    assert line == (
        f"DECIDED select restart-a {restart_marker}select:restart-a"
    )

    verifier = DecisionLedger(str(db_path))
    try:
        matching = [
            record
            for record in verifier.reconstruct()
            if record.decision_id.startswith(
                f"{restart_marker}select:restart-a"
            )
        ]
        assert len(matching) == 1
        assert matching[0].state is DecisionState.COMMITTED
    finally:
        verifier.close()

    restarted = DecisionLedger(str(db_path))
    try:
        later_selection, _ = run_cycle(
            restarted, str(objectives_path), "cycle-after-restart"
        )
        assert later_selection.outcome is SelectionOutcome.NO_DECISION
        assert later_selection.objective_id is None
    finally:
        restarted.close()


def test_crash_before_commit_is_not_falsely_seen_as_decided(tmp_path):
    db_path = tmp_path / "restart_pending.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "pending-a", "eligible": True}])
    cycle_id = "cycle-pending"

    proc = _spawn(db_path, objectives_path, cycle_id, "crash_before_commit")
    line = _read_line_then_kill(proc, "PROPOSED")
    decision_id = line.split(" ", 1)[1]

    verifier = DecisionLedger(str(db_path))
    try:
        matching = [
            record for record in verifier.reconstruct() if record.decision_id == decision_id
        ]
        assert len(matching) == 1
        assert matching[0].state is DecisionState.PENDING
        decision_key = matching[0].decision_key
    finally:
        verifier.close()

    restarted = DecisionLedger(str(db_path))
    try:
        selection, newly_committed = run_cycle(
            restarted, str(objectives_path), cycle_id
        )
        assert selection.outcome is SelectionOutcome.SELECT
        assert selection.objective_id == "pending-a"
        assert newly_committed is True
    finally:
        restarted.close()

    verifier = DecisionLedger(str(db_path))
    try:
        final = verifier.lookup_by_key(decision_key)
        assert final is not None and final.state is DecisionState.COMMITTED
    finally:
        verifier.close()


def test_crash_between_cycle_decision_and_claim_cannot_duplicate_selection(tmp_path):
    db_path = tmp_path / "crash_between_decision_and_claim.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "crash-boundary-target"
    _write_objectives(
        objectives_path,
        [{"objective_id": objective_id, "eligible": True}],
    )

    crashed = _spawn(
        db_path,
        objectives_path,
        "cycle-one",
        "crash_after_first_commit",
    )
    stdout, stderr = crashed.communicate(timeout=10)
    assert crashed.returncode == 137, (stdout, stderr)
    assert stdout.startswith("COMMITTED "), (stdout, stderr)

    restarted = DecisionLedger(str(db_path))
    try:
        selection, _ = run_cycle(restarted, str(objectives_path), "cycle-two")
        assert selection.outcome is not SelectionOutcome.SELECT
        assert selection.objective_id is None
    finally:
        restarted.close()

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        claims = [
            record
            for record in records
            if record.decision_id == f"a1-claim:{objective_id}"
            and record.state is DecisionState.COMMITTED
        ]
        committed_select_cycles = [
            record
            for record in records
            if record.decision_id.startswith("a1-cycle2:")
            and f":select:{objective_id}" in record.decision_id
            and record.state is DecisionState.COMMITTED
        ]
        assert len(claims) == 1
        assert len(committed_select_cycles) <= 1
    finally:
        verifier.close()


def test_restart_does_not_reselect_a_claimed_objective(tmp_path):
    db_path = tmp_path / "restart_claim.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(
        objectives_path,
        [
            {"objective_id": "objective-a", "eligible": True, "priority": 20},
            {"objective_id": "objective-b", "eligible": True, "priority": 10},
        ],
    )

    first = _spawn(db_path, objectives_path, "cycle-one")
    first_line = _read_line_then_kill(first, "DECIDED")
    cycle_one_marker = f"a1-cycle2:{_encode_component('cycle-one')}:"
    assert first_line == (
        f"DECIDED select objective-a {cycle_one_marker}select:objective-a"
    )

    second = _spawn(db_path, objectives_path, "cycle-two")
    second_line = _read_line_then_kill(second, "DECIDED")
    cycle_two_marker = f"a1-cycle2:{_encode_component('cycle-two')}:"
    assert second_line == (
        f"DECIDED select objective-b {cycle_two_marker}select:objective-b"
    )

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        first_claims = [
            record for record in records if record.decision_id == "a1-claim:objective-a"
        ]
        assert len(first_claims) == 1
        assert first_claims[0].state is DecisionState.COMMITTED
        second_cycles = [
            record
            for record in records
            if record.decision_id == f"{cycle_two_marker}select:objective-b"
        ]
        assert len(second_cycles) == 1
        assert second_cycles[0].state is DecisionState.COMMITTED
    finally:
        verifier.close()


def test_plain_retry_with_same_cycle_id_does_not_double_claim(tmp_path):
    """A bare retry with the identical cycle_id -- no crash, no restart, just
    calling run_cycle() twice, e.g. after a caller-side timeout -- must not
    durably claim a second objective. Before the idempotency fix, the second
    call recomputed selection from scratch, saw the first objective as
    "already claimed", and happily selected+claimed the second one too."""
    db_path = tmp_path / "plain_retry.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(
        objectives_path,
        [
            {"objective_id": "obj-a", "eligible": True, "priority": 20},
            {"objective_id": "obj-b", "eligible": True, "priority": 10},
        ],
    )
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    try:
        first, first_committed = run_cycle(ledger, str(objectives_path), "same-cycle")
        assert first.outcome is SelectionOutcome.SELECT
        assert first.objective_id == "obj-a"
        assert first_committed is True

        second, second_committed = run_cycle(ledger, str(objectives_path), "same-cycle")
        assert second.outcome is SelectionOutcome.SELECT
        assert second.objective_id == "obj-a", (
            "a retry with the SAME cycle_id must replay the original "
            "decision, not select a different objective"
        )
        assert second_committed is False

        committed_claims = [
            record for record in ledger.reconstruct()
            if record.decision_id.startswith("a1-claim:")
            and record.state is DecisionState.COMMITTED
        ]
        assert len(committed_claims) == 1, (
            f"expected exactly one committed claim, got {committed_claims!r}"
        )
    finally:
        ledger.close()


def test_crash_after_claim_commit_recovers_on_retry_with_same_cycle_id(tmp_path):
    """The harder companion to test_crash_between_cycle_decision_and_claim_cannot_duplicate_selection
    above: that test retries with a DIFFERENT cycle_id after the crash. This
    retries with the SAME cycle_id ("cycle-one") that actually won the claim
    before crashing -- before the fix, this durably wrote a misleading
    `no_decision` (or `park`) record for a cycle that had, in fact, already
    selected and claimed an objective."""
    db_path = tmp_path / "crash_same_cycle.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "crash-recover-target"
    _write_objectives(objectives_path, [{"objective_id": objective_id, "eligible": True}])

    crashed = _spawn(db_path, objectives_path, "cycle-one", "crash_after_first_commit")
    stdout, stderr = crashed.communicate(timeout=10)
    assert crashed.returncode == 137, (stdout, stderr)
    assert stdout.startswith("COMMITTED "), (stdout, stderr)

    restarted = DecisionLedger(str(db_path))
    try:
        selection, _ = run_cycle(restarted, str(objectives_path), "cycle-one")
        assert selection.outcome is SelectionOutcome.SELECT, (
            "retrying the SAME cycle_id that already won the claim must "
            "recover that decision, not report no_decision/park"
        )
        assert selection.objective_id == objective_id
    finally:
        restarted.close()

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        claims = [
            record for record in records
            if record.decision_id == f"a1-claim:{objective_id}"
            and record.state is DecisionState.COMMITTED
        ]
        assert len(claims) == 1, "the crash must not have produced a second claim"
        cycle_decisions = [
            record for record in records
            if record.decision_id == (
                f"a1-cycle2:{_encode_component('cycle-one')}:select:{objective_id}"
            )
            and record.state is DecisionState.COMMITTED
        ]
        assert len(cycle_decisions) == 1, (
            "the retry must complete the cycle-level decision the crash prevented"
        )
    finally:
        verifier.close()


def test_rival_cycle_attempting_the_same_objective_does_not_defeat_recovery(tmp_path):
    """The exact counterexample an independent Council review found in an
    earlier revision of run_cycle(): that revision inferred ownership by
    writing an `a1-cycle-intent:` breadcrumb BEFORE attempting the claim
    and counting how many cycle_ids had proposed intent for the same
    objective, treating a count of exactly one as proof of ownership. Under
    real concurrency, a RIVAL cycle_id can durably attempt (and lose) the
    identical objective AFTER the winner already committed its claim --
    this must never defeat the winner's own retry recovery, and must never
    cause the winner to durably misrecord `no_decision` for an objective
    it actually owns."""
    db_path = tmp_path / "rival.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "contested"
    _write_objectives(objectives_path, [{"objective_id": objective_id, "eligible": True}])

    ledger = DecisionLedger(str(db_path))
    try:
        # Simulate the "winner" reaching a durable claim+ownership commit
        # WITHOUT yet writing its own cycle-level decision -- exactly the
        # crash window test_crash_after_claim_commit_recovers_on_retry_with_same_cycle_id
        # exercises via a real process kill; this test isolates the
        # rival-attribution question specifically.
        claim = ledger.propose(f"a1-claim:{objective_id}", {"objective_id": objective_id})
        won = ledger.commit_and_own(
            claim.decision_key, _owner_decision_id(objective_id, "winner")
        )
        assert won is True

        # A genuine rival cycle_id attempts the identical (already-claimed)
        # objective. It arrives after the winner's claim is already
        # committed, so select_candidate() itself finds nothing eligible
        # left and durably records its own no_decision (this is a
        # DIFFERENT path than "lost a live race at commit time" -- that
        # path returns without writing anything; this one genuinely has
        # nothing to select, so it writes a real, durable no_decision for
        # "rival" specifically).
        rival_selection, rival_committed = run_cycle(ledger, str(objectives_path), "rival")
        assert rival_selection.outcome is SelectionOutcome.NO_DECISION
        assert rival_committed is True

        # The actual winner retries with its own cycle_id -- must recover
        # SELECT, not fall through to fresh selection and a misleading
        # durable no_decision.
        winner_selection, _ = run_cycle(ledger, str(objectives_path), "winner")
        assert winner_selection.outcome is SelectionOutcome.SELECT
        assert winner_selection.objective_id == objective_id

        records = ledger.reconstruct()
        winner_marker = f"a1-cycle2:{_encode_component('winner')}:"
        winner_cycle_records = [
            record for record in records
            if record.decision_id.startswith(winner_marker)
            and record.state is DecisionState.COMMITTED
        ]
        assert winner_cycle_records == [
            record for record in winner_cycle_records
            if record.decision_id == f"{winner_marker}select:{objective_id}"
        ], (
            "the winner's cycle_id must have exactly one committed "
            "decision, and it must be the correct select -- no "
            "contradictory no_decision/park record alongside it"
        )
        assert len(winner_cycle_records) == 1
    finally:
        ledger.close()


def test_owner_encoding_is_not_ambiguous_across_objective_id_and_cycle_id_boundaries(tmp_path):
    """Independent adversarial review, 2026-09-24: naive
    f"{objective_id}:{cycle_id}" concatenation is ambiguous when either
    string contains ':' -- (objective="a", cycle="b:c") and
    (objective="a:b", cycle="c") both naively produce the identical
    string "a:b:c", which would let the second pair's cycle recover
    ownership of the FIRST pair's objective purely via string-parsing
    collision, with no crash or concurrency involved at all. Proves the
    two pairs' encoded attribution ids are distinct, and that a cycle_id
    genuinely cannot recover an objective it was never attributed."""
    assert _owner_decision_id("a", "b:c") != _owner_decision_id("a:b", "c")

    db_path = tmp_path / "encoding_collision.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(
        objectives_path,
        [
            {"objective_id": "a", "eligible": True},
            {"objective_id": "a:b", "eligible": True, "priority": 1},
        ],
    )

    ledger = DecisionLedger(str(db_path))
    try:
        # cycle_id "b:c" durably wins objective "a" and crashes before its
        # own cycle-level decision -- the exact shape whose attribution
        # string would naively collide with (objective="a:b", cycle="c").
        claim = ledger.propose("a1-claim:a", {"objective_id": "a"})
        won = ledger.commit_and_own(claim.decision_key, _owner_decision_id("a", "b:c"))
        assert won is True

        # cycle_id "c" must NOT recover objective "a" (it was never
        # attributed to "c") -- it must either select the other eligible
        # objective "a:b" or, if that's also unavailable, correctly find
        # nothing. It must never receive "a".
        selection, _ = run_cycle(ledger, str(objectives_path), "c")
        assert selection.objective_id != "a", (
            "cycle_id 'c' must never recover an objective actually owned "
            "by cycle_id 'b:c', even though their naive concatenated "
            "attribution strings would collide"
        )
    finally:
        ledger.close()


def test_same_cycle_sibling_wins_a_different_objective_than_the_one_this_call_attempted(tmp_path):
    """Round-2 independent adversarial review's exact counterexample for
    the FIRST version of the same-cycle race re-check: that version only
    re-checked the ONE candidate this call itself had attempted, so it
    missed a sibling call (sharing the identical cycle_id) winning a
    DIFFERENT objective instead.

    Sequence: Call A (cycle "shared") snapshots the ledger while
    objective "a" is still unclaimed, then pauses (a real thread,
    deliberately blocked, not a barrier -- this needs a precise ORDERING,
    not just simultaneous arrival). While paused, a genuinely different
    rival cycle claims "a". A second, ordinary call sharing Call A's own
    cycle_id then runs to completion and wins the other eligible
    objective "b" instead. Call A resumes, loses its own attempt on "a",
    and must recognize "b" as its own -- not report a spurious
    no_decision."""
    db_path = tmp_path / "sibling_wins_different.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(
        objectives_path,
        [
            {"objective_id": "a", "eligible": True, "priority": 20},
            {"objective_id": "b", "eligible": True, "priority": 10},
        ],
    )

    reached_pause = threading.Event()
    resume = threading.Event()

    class PausingLedger(DecisionLedger):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._calls = 0

        def reconstruct(self):
            records = super().reconstruct()
            self._calls += 1
            if self._calls == 1:
                reached_pause.set()
                assert resume.wait(timeout=10), "main thread never signaled resume"
            return records

    call_a_result: dict = {}
    call_a_error: list[BaseException] = []

    def _call_a() -> None:
        ledger = PausingLedger(str(db_path))
        try:
            call_a_result["result"] = run_cycle(ledger, str(objectives_path), "shared")
        except BaseException as exc:  # noqa: BLE001 - surfaced via call_a_error
            call_a_error.append(exc)
        finally:
            ledger.close()

    thread = threading.Thread(target=_call_a)
    thread.start()
    assert reached_pause.wait(timeout=10), "Call A never reached its paused snapshot"

    # While Call A is paused holding a stale snapshot where "a" looks
    # unclaimed, a genuinely different rival cycle claims "a" ...
    rival_ledger = DecisionLedger(str(db_path))
    try:
        rival_selection, _ = run_cycle(rival_ledger, str(objectives_path), "rival")
        assert rival_selection.objective_id == "a"
    finally:
        rival_ledger.close()

    # ... and a SECOND call sharing Call A's own cycle_id runs to
    # completion, winning the other eligible objective "b" instead.
    sibling_ledger = DecisionLedger(str(db_path))
    try:
        sibling_selection, _ = run_cycle(sibling_ledger, str(objectives_path), "shared")
        assert sibling_selection.objective_id == "b"
    finally:
        sibling_ledger.close()

    # Let Call A resume: it loses its own attempt on "a", and must
    # recognize "b" as belonging to its own cycle_id.
    resume.set()
    thread.join(timeout=15)
    assert not call_a_error, call_a_error
    call_a_selection, _ = call_a_result["result"]
    assert call_a_selection.outcome is SelectionOutcome.SELECT
    assert call_a_selection.objective_id == "b", (
        "Call A must recognize its sibling's win of 'b', not report a "
        "spurious no_decision just because ITS OWN attempted candidate "
        "'a' belongs to someone else"
    )


def test_two_different_cycles_genuinely_racing_for_the_same_objective_winner_recovers(tmp_path):
    """The literal scenario Council's original counterexample described:
    TWO DIFFERENT cycle_ids reach reconstruct() and see the objective as
    unclaimed BEFORE either attempts the claim -- a real race, not a
    sequential simulation. (Independent adversarial review, 2026-09-24,
    noted test_rival_cycle_attempting_the_same_objective_does_not_defeat_recovery
    above only established a rival's attempt AFTER the winner's claim
    already committed, not this genuine two-contenders-before-claim
    interleaving.) The winner is deliberately stopped short of writing
    its own cycle-level decision -- the same crash window every other
    test in this module exercises via a real subprocess kill; this one
    isolates the racing-rival question using a barrier instead, since
    which side wins is not known in advance."""
    db_path = tmp_path / "genuine_race.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "genuinely-raced"
    _write_objectives(objectives_path, [{"objective_id": objective_id, "eligible": True}])

    barrier = threading.Barrier(2)

    class SynchronizedLedger(DecisionLedger):
        def reconstruct(self):
            records = super().reconstruct()
            barrier.wait(timeout=10)
            return records

    outcomes: dict = {}
    errors: list[BaseException] = []
    lock = threading.Lock()

    def _race(cycle_id: str) -> None:
        ledger = SynchronizedLedger(str(db_path))
        try:
            objectives = load_objectives(str(objectives_path))
            all_records = ledger.reconstruct()  # barrier-synchronized
            already_claimed = {
                record.decision_id[len("a1-claim:"):]
                for record in all_records
                if record.state is DecisionState.COMMITTED
                and record.decision_id.startswith("a1-claim:")
            }
            selection = select_candidate(objectives, already_claimed)
            won = False
            if selection.outcome is SelectionOutcome.SELECT:
                claim = ledger.propose(
                    f"a1-claim:{selection.objective_id}",
                    {"objective_id": selection.objective_id},
                )
                owner_decision_id = _owner_decision_id(selection.objective_id, cycle_id)
                won = ledger.commit_and_own(claim.decision_key, owner_decision_id)
            with lock:
                outcomes[cycle_id] = (selection, won)
        except BaseException as exc:  # noqa: BLE001 - surfaced via `errors`
            with lock:
                errors.append(exc)
        finally:
            ledger.close()

    threads = [
        threading.Thread(target=_race, args=(cid,))
        for cid in ("racer-alpha", "racer-beta")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not errors
    assert set(outcomes) == {"racer-alpha", "racer-beta"}
    winners = [cid for cid, (_, won) in outcomes.items() if won]
    losers = [cid for cid, (_, won) in outcomes.items() if not won]
    assert len(winners) == 1, "exactly one racer must win the underlying atomic claim"
    winner_id, loser_id = winners[0], losers[0]

    ledger = DecisionLedger(str(db_path))
    try:
        # The winner never got to write its own cycle-level decision
        # (deliberately stopped short, simulating the crash window) --
        # retry with the SAME cycle_id via the real, full run_cycle() and
        # confirm it recovers correctly despite a genuine rival having
        # raced for the identical objective before either committed.
        selection, _ = run_cycle(ledger, str(objectives_path), winner_id)
        assert selection.outcome is SelectionOutcome.SELECT
        assert selection.objective_id == objective_id

        # The loser, retried, must correctly find nothing -- never the
        # objective the winner actually owns.
        loser_selection, _ = run_cycle(ledger, str(objectives_path), loser_id)
        assert loser_selection.objective_id != objective_id
    finally:
        ledger.close()


def test_concurrent_calls_sharing_the_same_cycle_id_agree_without_a_prior_crash(tmp_path):
    """Independent adversarial review, 2026-09-24: two genuinely
    CONCURRENT calls sharing the identical cycle_id can each take their
    own reconstruct() snapshot before either commits, so Layer 2's
    snapshot-based recovery cannot see one call recover from the other's
    fresh win -- the loser of the commit_and_own() race must still
    recognize its sibling's win as its own, not report a spurious
    no_decision. Uses a real thread barrier on reconstruct() to force
    genuine snapshot-before-either-commits overlap; no prior crash is
    involved, unlike test_concurrent_retries_of_the_same_crashed_cycle_agree
    above, whose owner row is already committed before any retry starts."""
    db_path = tmp_path / "same_cycle_race.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "same-cycle-race-target"
    _write_objectives(objectives_path, [{"objective_id": objective_id, "eligible": True}])

    thread_count = 4
    barrier = threading.Barrier(thread_count)

    class SynchronizedLedger(DecisionLedger):
        """Barrier-synchronize only the FIRST reconstruct() call per
        instance (one per thread here) -- forces all threads to take their
        initial snapshot before any commits, without also blocking a
        losing call's later, un-synchronized re-scan (added by this same
        session's fix for this exact race) on a barrier count the other
        threads' won't reach."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._reconstruct_calls = 0

        def reconstruct(self):
            records = super().reconstruct()
            self._reconstruct_calls += 1
            if self._reconstruct_calls == 1:
                barrier.wait(timeout=10)
            return records

    results: list[tuple] = []
    failures: list[BaseException] = []
    result_lock = threading.Lock()

    def _attempt() -> None:
        ledger = SynchronizedLedger(str(db_path))
        try:
            result = run_cycle(ledger, str(objectives_path), "shared-cycle")
            with result_lock:
                results.append(result)
        except BaseException as exc:  # noqa: BLE001 - surfaced via `failures`
            with result_lock:
                failures.append(exc)
        finally:
            ledger.close()

    threads = [threading.Thread(target=_attempt) for _ in range(thread_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not failures
    assert len(results) == thread_count
    for selection, _ in results:
        assert selection.outcome is SelectionOutcome.SELECT, (
            "every concurrent call sharing the same cycle_id must agree "
            "on the same winning selection, never a spurious no_decision "
            "from racing its own sibling call"
        )
        assert selection.objective_id == objective_id

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        shared_marker = f"a1-cycle2:{_encode_component('shared-cycle')}:"
        cycle_records = [
            record for record in records
            if record.decision_id.startswith(shared_marker)
            and record.state is DecisionState.COMMITTED
        ]
        assert cycle_records == [
            record for record in cycle_records
            if record.decision_id == f"{shared_marker}select:{objective_id}"
        ]
        assert len(cycle_records) == 1
        claims = [
            record for record in records
            if record.decision_id == f"a1-claim:{objective_id}"
            and record.state is DecisionState.COMMITTED
        ]
        assert len(claims) == 1
    finally:
        verifier.close()


def test_concurrent_retries_of_the_same_crashed_cycle_agree(tmp_path):
    """Council's explicit ask: regression coverage for concurrent retries
    of the SAME cycle_id after a crash (a supervisor restarting the
    process twice in quick succession, or overlapping in-flight duplicate
    calls) -- all retries must recover the identical decision and never
    race each other into a duplicate or conflicting write. A second
    eligible objective is present specifically to prove no retry
    double-claims it instead of correctly recovering the first (independent
    adversarial review, 2026-09-24: a single-objective fixture cannot
    expose that failure mode); a barrier forces genuine reconstruct()
    overlap across retries rather than allowing them to serialize."""
    db_path = tmp_path / "concurrent_retry.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "concurrent-retry-target"
    other_objective_id = "must-not-be-double-claimed"
    _write_objectives(
        objectives_path,
        [
            {"objective_id": objective_id, "eligible": True, "priority": 20},
            {"objective_id": other_objective_id, "eligible": True, "priority": 10},
        ],
    )

    crashed = _spawn(db_path, objectives_path, "cycle-one", "crash_after_first_commit")
    stdout, stderr = crashed.communicate(timeout=10)
    assert crashed.returncode == 137, (stdout, stderr)
    assert stdout.startswith("COMMITTED "), (stdout, stderr)

    thread_count = 6
    barrier = threading.Barrier(thread_count)

    class SynchronizedLedger(DecisionLedger):
        def reconstruct(self):
            records = super().reconstruct()
            barrier.wait(timeout=10)
            return records

    results: list[tuple] = []
    failures: list[BaseException] = []
    result_lock = threading.Lock()

    def _retry() -> None:
        ledger = SynchronizedLedger(str(db_path))
        try:
            result = run_cycle(ledger, str(objectives_path), "cycle-one")
            with result_lock:
                results.append(result)
        except BaseException as exc:  # noqa: BLE001 - surfaced via `failures`
            with result_lock:
                failures.append(exc)
        finally:
            ledger.close()

    threads = [threading.Thread(target=_retry) for _ in range(thread_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not failures
    assert len(results) == thread_count
    for selection, _ in results:
        assert selection.outcome is SelectionOutcome.SELECT
        assert selection.objective_id == objective_id, (
            "every retry must recover the SAME originally-won objective, "
            "never double-claim the second eligible one instead"
        )

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        cycle_marker = f"a1-cycle2:{_encode_component('cycle-one')}:"
        cycle_records = [
            record for record in records
            if record.decision_id.startswith(cycle_marker)
            and record.state is DecisionState.COMMITTED
        ]
        assert cycle_records == [
            record for record in cycle_records
            if record.decision_id == f"{cycle_marker}select:{objective_id}"
        ], "no contradictory cycle-level record may coexist with the correct select"
        assert len(cycle_records) == 1
        claims = [
            record for record in records
            if record.decision_id in (
                f"a1-claim:{objective_id}", f"a1-claim:{other_objective_id}",
            )
            and record.state is DecisionState.COMMITTED
        ]
        assert len(claims) == 1 and claims[0].decision_id == f"a1-claim:{objective_id}", (
            "the second eligible objective must never have been claimed"
        )
    finally:
        verifier.close()


def test_authority_boundary_enforced(tmp_path):
    guard = ScopeGuard(str(REPO_ROOT))
    with pytest.raises(ScopeViolation):
        guard.check_path("configs/objectives.json", operation="write")

    source = REPO_ROOT / "configs" / "objectives.json"
    fixture = tmp_path / "objectives.json"
    fixture.write_bytes(source.read_bytes())
    before_hash = hashlib.sha256(fixture.read_bytes()).hexdigest()
    before_mtime = fixture.stat().st_mtime_ns

    assert load_objectives(str(fixture))
    ledger = DecisionLedger(str(tmp_path / "authority.db"))
    try:
        for index in range(3):
            run_cycle(ledger, str(fixture), f"authority-{index}")
    finally:
        ledger.close()

    assert hashlib.sha256(fixture.read_bytes()).hexdigest() == before_hash
    assert fixture.stat().st_mtime_ns == before_mtime

    selector_source = (REPO_ROOT / "core" / "objective_selector.py").read_text(
        encoding="utf-8"
    )
    assert ".write(" not in selector_source
    assert "json.dump(" not in selector_source
    assert not re.search(
        r"open\([^\n]*(?:,\s*['\"](?:w|a|x)|mode\s*=\s*['\"](?:w|a|x))",
        selector_source,
    )


def test_independent_reconstruction_uses_a_fresh_connection(tmp_path):
    db_path = tmp_path / "fresh_connection.db"
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "fresh-a", "eligible": True}])

    deciding_ledger = DecisionLedger(str(db_path))
    try:
        selection, newly_committed = run_cycle(
            deciding_ledger, str(objectives_path), "fresh-cycle"
        )
        deciding_connection = deciding_ledger.conn
        assert selection.objective_id == "fresh-a"
        assert newly_committed is True
    finally:
        deciding_ledger.close()

    verifier = DecisionLedger(str(db_path))
    try:
        assert verifier.conn is not deciding_connection
        reconstructed = verifier.reconstruct()
        cycle = [
            record
            for record in reconstructed
            if record.decision_id == (
                f"a1-cycle2:{_encode_component('fresh-cycle')}:select:fresh-a"
            )
        ]
        assert len(cycle) == 1
        assert cycle[0].state is DecisionState.COMMITTED
    finally:
        verifier.close()


def test_concurrent_cycles_claim_the_same_objective_exactly_once(tmp_path):
    db_path = tmp_path / "concurrent_claim.db"
    objectives_path = tmp_path / "objectives.json"
    objective_id = "shared-objective"
    thread_count = 8
    _write_objectives(
        objectives_path,
        [{"objective_id": objective_id, "eligible": True}],
    )

    setup = DecisionLedger(str(db_path))
    setup.close()
    read_barrier = threading.Barrier(thread_count)
    results: list[tuple] = []
    failures: list[BaseException] = []
    result_lock = threading.Lock()

    class SynchronizedLedger(DecisionLedger):
        """Barrier-synchronize only the FIRST reconstruct() call per
        instance (one per thread here) -- see the identical helper in
        test_concurrent_calls_sharing_the_same_cycle_id_agree_without_a_prior_crash
        above for why: a losing call's later, un-synchronized re-scan
        (added by this same session's fix for the same-cycle race) must
        not also wait on a barrier count the other 7 threads won't reach."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._reconstruct_calls = 0

        def reconstruct(self):
            records = super().reconstruct()
            self._reconstruct_calls += 1
            if self._reconstruct_calls == 1:
                read_barrier.wait(timeout=10)
            return records

    def _race(index: int) -> None:
        ledger = SynchronizedLedger(str(db_path))
        try:
            result = run_cycle(
                ledger, str(objectives_path), f"concurrent-cycle-{index}"
            )
            with result_lock:
                results.append(result)
        except BaseException as exc:
            with result_lock:
                failures.append(exc)
        finally:
            ledger.close()

    threads = [threading.Thread(target=_race, args=(index,)) for index in range(thread_count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not failures
    assert len(results) == thread_count
    winners = [
        (selection, newly_committed)
        for selection, newly_committed in results
        if selection.outcome is SelectionOutcome.SELECT
    ]
    losers = [
        (selection, newly_committed)
        for selection, newly_committed in results
        if selection.outcome is not SelectionOutcome.SELECT
    ]
    assert len(winners) == 1
    assert winners[0][0].objective_id == objective_id
    assert winners[0][1] is True
    assert len(losers) == thread_count - 1
    assert all(
        selection.outcome is SelectionOutcome.NO_DECISION
        and selection.objective_id is None
        and newly_committed is False
        for selection, newly_committed in losers
    )
    assert all(
        selection.outcome is SelectionOutcome.SELECT
        and selection.objective_id == objective_id
        and newly_committed is True
        for selection, newly_committed in winners
    )

    verifier = DecisionLedger(str(db_path))
    try:
        records = verifier.reconstruct()
        claims = [
            record
            for record in records
            if record.decision_id == f"a1-claim:{objective_id}"
        ]
        assert len(claims) == 1
        assert claims[0].state is DecisionState.COMMITTED
        expected_select_ids = {
            f"a1-cycle2:{_encode_component(f'concurrent-cycle-{index}')}:select:{objective_id}"
            for index in range(thread_count)
        }
        cycles = [
            record for record in records
            if record.decision_id in expected_select_ids
        ]
        assert len(cycles) == 1
        assert all(record.state is DecisionState.COMMITTED for record in cycles)
    finally:
        verifier.close()
