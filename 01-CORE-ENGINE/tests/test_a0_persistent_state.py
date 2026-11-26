"""A0 -- persistent authorized-decision state survives real process death.

Per the A0 experiment charter: a passing test is not "restart works", it is
evidence of specific, adversarially-chosen conditions. Three cases, each
driven through an actual OS process that is hard-killed (`Popen.kill()` --
`TerminateProcess` on Windows, `SIGKILL` on POSIX; not a mocked call, not a
graceful `sys.exit`), then verified through a FRESH `DecisionLedger`
connection opened by the test process itself -- an observation path
independent of the process under test, per the handover's "the actor must
not be the sole judge of its own success."

  CASE 1 -- decision proposed but never committed, process killed mid-work.
            The restarted view must show PENDING, never COMMITTED.
  CASE 2 -- decision proposed AND committed, process killed immediately
            after. The restarted view must show COMMITTED and reconstruct
            the same decision_key/payload.
  CASE 3 -- a second, fully independent process "restarts" (no shared
            in-memory state) and re-proposes the SAME decision. It must not
            create a second row or silently re-decide -- exactly one row
            for that key, still COMMITTED, `committed_at` unchanged.

A fourth, in-process check pins the atomicity contract directly: committing
an already-committed decision is a no-op (returns False), never a second
commit.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from core.decision_ledger import DecisionLedger, DecisionState, payload_hash, decision_key

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_a0_decision_worker.py"


def _spawn(db_path: Path, decision_id: str, payload: dict, mode: str) -> subprocess.Popen:
    # The worker must import `core.decision_ledger` as a real, independent
    # process -- not inherit this test process's already-imported modules --
    # so REPO_ROOT is passed via PYTHONPATH rather than relying on cwd
    # (which `python <script>.py` does not add to sys.path) or on `tests/`
    # being a package (it has no __init__.py).
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.Popen(
        [sys.executable, str(WORKER), str(db_path), decision_id, json.dumps(payload), mode],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _read_line_then_kill(proc: subprocess.Popen, expect_prefix: str) -> str:
    """Read the worker's synchronization lines up to and including the one
    starting with `expect_prefix` (the worker may print an earlier
    "PROPOSED" line first when waiting for "COMMITTED"), then send a hard
    kill and wait for the OS to actually reap it -- so the next statement in
    the test is guaranteed to run only after the process is genuinely dead,
    not merely "kill requested".

    On a mismatch, the process is killed BEFORE reading stderr: the worker
    is still inside its 30s synchronization sleep with its pipes open, so
    reading stderr first would block this test until that sleep ends."""
    seen = []
    for _ in range(2):  # worker prints at most PROPOSED then COMMITTED
        line = proc.stdout.readline()
        seen.append(line)
        if line.startswith(expect_prefix):
            proc.kill()
            proc.wait(timeout=10)
            assert proc.returncode is not None
            return line.strip()
        if not line:
            break  # EOF: the process exited (likely crashed) before syncing
    proc.kill()
    proc.wait(timeout=10)
    raise AssertionError(
        f"worker never printed a line starting with {expect_prefix!r}; "
        f"stdout seen: {seen!r}, stderr: {proc.stderr.read()!r}"
    )


def test_case1_uncommitted_decision_is_not_falsely_seen_as_committed(tmp_path):
    db_path = tmp_path / "decisions_case1.db"
    payload = {"objective": "restart-service-x", "cycle": 1}

    proc = _spawn(db_path, "obj-restart-x", payload, "propose_only")
    line = _read_line_then_kill(proc, "PROPOSED")
    key = line.split(" ", 1)[1]

    # Independent observation path: a brand-new connection/process view,
    # opened after the worker is confirmed dead.
    verifier = DecisionLedger(str(db_path))
    try:
        record = verifier.lookup_by_key(key)
        assert record is not None, "the proposal itself must have survived (it was a durable write)"
        assert record.state is DecisionState.PENDING, (
            "a decision that was never committed must never be reconstructed as COMMITTED, "
            "even though the process that proposed it died"
        )
        assert record.committed_at is None
    finally:
        verifier.close()


def test_case2_committed_decision_is_reconstructed_after_kill(tmp_path):
    db_path = tmp_path / "decisions_case2.db"
    payload = {"objective": "restart-service-y", "cycle": 1}

    proc = _spawn(db_path, "obj-restart-y", payload, "propose_and_commit")
    line = _read_line_then_kill(proc, "COMMITTED")
    key = line.split(" ", 1)[1]

    verifier = DecisionLedger(str(db_path))
    try:
        record = verifier.lookup_by_key(key)
        assert record is not None
        assert record.state is DecisionState.COMMITTED, (
            "a decision that was durably committed before the process died must be "
            "reconstructed as committed by a fresh process"
        )
        assert record.committed_at is not None
        assert record.payload_hash == payload_hash(payload)
    finally:
        verifier.close()


def test_case3_restart_does_not_duplicate_an_already_committed_decision(tmp_path):
    db_path = tmp_path / "decisions_case3.db"
    decision_id = "obj-restart-z"
    payload = {"objective": "restart-service-z", "cycle": 1}

    # First "run": propose + commit, then die.
    proc1 = _spawn(db_path, decision_id, payload, "propose_and_commit")
    line1 = _read_line_then_kill(proc1, "COMMITTED")
    key = line1.split(" ", 1)[1]

    verifier = DecisionLedger(str(db_path))
    try:
        first_view = verifier.lookup_by_key(key)
        assert first_view is not None and first_view.state is DecisionState.COMMITTED
        committed_at_first = first_view.committed_at
    finally:
        verifier.close()

    # Second "run": a fully independent process, with no memory of the
    # first one, re-proposes the IDENTICAL decision -- exactly what a
    # naively-restarted autonomous loop would do if it forgot it already
    # decided this.
    proc2 = _spawn(db_path, decision_id, payload, "propose_only")
    line2 = _read_line_then_kill(proc2, "PROPOSED")
    key2 = line2.split(" ", 1)[1]
    assert key2 == key, "identical decision_id+payload must resolve to the identical key"

    verifier = DecisionLedger(str(db_path))
    try:
        all_rows = verifier.reconstruct()
        matching = [r for r in all_rows if r.decision_key == key]
        assert len(matching) == 1, (
            f"re-proposing an already-committed decision must not create a second row; "
            f"found {len(matching)} rows for key {key!r}"
        )
        assert matching[0].state is DecisionState.COMMITTED, (
            "the re-proposal by the second process must not have reset the decision "
            "back to PENDING or otherwise disturbed it"
        )
        assert matching[0].committed_at == committed_at_first, (
            "the original commit timestamp must be unchanged -- the second process's "
            "propose() must be a pure no-op against an already-committed row"
        )
    finally:
        verifier.close()


def test_commit_is_atomic_and_idempotent_in_process(tmp_path):
    """No subprocess needed here -- this pins the single-statement admission
    contract directly: committing twice must not silently double-apply."""
    db_path = tmp_path / "decisions_atomic.db"
    ledger = DecisionLedger(str(db_path))
    try:
        record = ledger.propose("obj-atomic", {"objective": "noop", "cycle": 1})
        assert ledger.commit(record.decision_key) is True, "first commit must apply"
        assert ledger.commit(record.decision_key) is False, (
            "a second commit of the same key must be a no-op, not a second real commit"
        )
        assert ledger.commit("no-such-key") is False, "committing a nonexistent key must not raise or apply"

        final = ledger.lookup_by_key(record.decision_key)
        assert final is not None and final.state is DecisionState.COMMITTED
    finally:
        ledger.close()


def test_concurrent_commit_race_has_exactly_one_winner(tmp_path):
    """Real concurrency, not just sequential double-calls: N threads, each
    with its own connection to the same on-disk db, race to commit the same
    already-proposed decision. Exactly one may observe `commit() -> True`;
    SQLite's own writer serialization (relied on by every other ledger in
    this repo, e.g. `IdempotencyLedger.claim()`) must make the rest no-ops,
    never a second real commit."""
    db_path = tmp_path / "decisions_race.db"
    setup = DecisionLedger(str(db_path))
    try:
        record = setup.propose("obj-race", {"objective": "race", "cycle": 1})
    finally:
        setup.close()

    results: list[bool] = []
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def _race():
        ledger = DecisionLedger(str(db_path))
        try:
            barrier.wait()
            outcome = ledger.commit(record.decision_key)
            with lock:
                results.append(outcome)
        finally:
            ledger.close()

    threads = [threading.Thread(target=_race) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)

    assert len(results) == 8, "every thread must complete its commit() call"
    assert results.count(True) == 1, (
        f"exactly one racing commit() must win; got {results.count(True)} winners"
    )
    assert results.count(False) == 7

    verifier = DecisionLedger(str(db_path))
    try:
        final = verifier.lookup_by_key(record.decision_key)
        assert final is not None and final.state is DecisionState.COMMITTED
    finally:
        verifier.close()
