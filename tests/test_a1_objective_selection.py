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
    assert line == (
        "DECIDED select restart-a a1-cycle:cycle-restart:select:restart-a"
    )

    verifier = DecisionLedger(str(db_path))
    try:
        matching = [
            record
            for record in verifier.reconstruct()
            if record.decision_id.startswith(
                "a1-cycle:cycle-restart:select:restart-a"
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
            if record.decision_id.startswith("a1-cycle:")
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
    assert first_line == (
        "DECIDED select objective-a a1-cycle:cycle-one:select:objective-a"
    )

    second = _spawn(db_path, objectives_path, "cycle-two")
    second_line = _read_line_then_kill(second, "DECIDED")
    assert second_line == (
        "DECIDED select objective-b a1-cycle:cycle-two:select:objective-b"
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
            if record.decision_id == "a1-cycle:cycle-two:select:objective-b"
        ]
        assert len(second_cycles) == 1
        assert second_cycles[0].state is DecisionState.COMMITTED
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
            if record.decision_id == "a1-cycle:fresh-cycle:select:fresh-a"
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
        def reconstruct(self):
            records = super().reconstruct()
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
        cycles = [
            record
            for record in records
            if record.decision_id.startswith("a1-cycle:concurrent-cycle-")
            and f":select:{objective_id}" in record.decision_id
        ]
        assert len(cycles) == 1
        assert all(record.state is DecisionState.COMMITTED for record in cycles)
    finally:
        verifier.close()
