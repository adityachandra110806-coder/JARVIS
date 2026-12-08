"""Fix (10): recovery-admission store contention (CI run 47880292139).

Reproduced root cause: when several fresh processes open the same new
reservation DB at once, ``PRAGMA journal_mode=WAL`` in
``RecoveryReservationStore.__init__`` returned SQLITE_BUSY ("database is
locked") within milliseconds, without the 30 s busy handler, so one contender
died in setup before the barrier and the rest got BrokenBarrierError (zero
winners).  These tests pin the fix:

* fresh-DB setup by many real processes, repeated: zero errors, and every
  trial has exactly one winner;
* a lock held past the busy timeout yields a typed non-admission
  (``RecoveryAdmissionUnavailable``) for every contender: zero winners, no
  escaped exception, no lease row;
* setup that stays locked past the deadline raises the typed
  ``RecoveryStoreUnavailable``: no store, no guard.
"""
from __future__ import annotations

import multiprocessing
import sqlite3
import traceback

import pytest

from infrastructure.guards import (
    GuardPolicy,
    ProbeOutcome,
    RecoveryAdmissionUnavailable,
    RecoveryGuard,
    RecoveryInFlight,
    RecoveryReservationStore,
    RecoveryStoreUnavailable,
)

PROCESSES = 8
TRIALS = 200
SHORT_TIMEOUT = 0.3


def _fresh_db_contender(db_paths, barrier, results):
    """Each trial: wait at the barrier, then build a guard on that trial's
    fresh DB (setup races here) and claim.  Reports every error in full."""
    for trial, db_path in enumerate(db_paths):
        try:
            barrier.wait(timeout=60)
        except BaseException:
            results.put((trial, "error", traceback.format_exc()))
            return
        try:
            guard = RecoveryGuard(
                "contended-service",
                GuardPolicy(consecutive_unhealthy_required=1),
                reservation_db_path=db_path,
                lease_seconds=60.0,
            )
        except BaseException:
            results.put((trial, "setup_error", traceback.format_exc()))
            continue
        try:
            guard.observe(ProbeOutcome.UNHEALTHY)
            guard.begin_attempt()
        except RecoveryInFlight as exc:
            results.put((trial, "denied", type(exc).__name__))
            continue
        except BaseException:
            results.put((trial, "error", traceback.format_exc()))
            continue
        results.put((trial, "winner", None))


def test_fresh_db_many_processes_exactly_one_winner_zero_errors(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    db_paths = [str(tmp_path / f"trial-{i:03d}.db") for i in range(TRIALS)]
    barrier = ctx.Barrier(PROCESSES)
    results = ctx.Queue()
    processes = [
        ctx.Process(target=_fresh_db_contender, args=(db_paths, barrier, results))
        for _ in range(PROCESSES)
    ]
    for process in processes:
        process.start()
    try:
        outcomes = [results.get(timeout=120) for _ in range(PROCESSES * TRIALS)]
    finally:
        for process in processes:
            process.join(timeout=60)
    for process in processes:
        assert not process.is_alive()
        assert process.exitcode == 0

    by_trial = {}
    for trial, kind, detail in outcomes:
        by_trial.setdefault(trial, []).append((kind, detail))
    errors = [(t, k, d) for t, k, d in outcomes if k in ("error", "setup_error")]
    assert errors == [], errors[:3]
    assert sorted(by_trial) == list(range(TRIALS))
    for trial, items in by_trial.items():
        kinds = [k for k, _ in items]
        assert kinds.count("winner") == 1, (trial, items)
        assert kinds.count("denied") == PROCESSES - 1, (trial, items)
        # With the 30 s busy timeout, losers lose the UPSERT, not the lock.
        assert all(d == "RecoveryInFlight" for k, d in items if k == "denied"), (
            trial, items,
        )


def _locked_contender(db_path, ready, go, results):
    """Build the guard while the DB is free, then claim while it is locked."""
    try:
        RecoveryReservationStore.busy_timeout_seconds = SHORT_TIMEOUT
        guard = RecoveryGuard(
            "locked-service",
            GuardPolicy(consecutive_unhealthy_required=1),
            reservation_db_path=db_path,
            lease_seconds=60.0,
        )
        guard.observe(ProbeOutcome.UNHEALTHY)
    except BaseException:
        ready.put("setup_error")
        results.put(("setup_error", traceback.format_exc(), None))
        return
    ready.put("ready")
    if not go.wait(timeout=60):
        results.put(("error", "parent never signalled go", None))
        return
    try:
        guard.begin_attempt()
    except RecoveryAdmissionUnavailable as exc:
        results.put(("typed_denial", type(exc).__name__, guard._locked))
        return
    except BaseException:
        results.put(("error", traceback.format_exc(), guard._locked))
        return
    results.put(("winner", None, guard._locked))


def test_lock_held_past_timeout_gives_every_contender_a_typed_denial(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    db_path = str(tmp_path / "locked.db")
    RecoveryReservationStore(db_path)  # schema in place, WAL on
    contenders = 4
    ready, results, go = ctx.Queue(), ctx.Queue(), ctx.Event()
    processes = [
        ctx.Process(target=_locked_contender, args=(db_path, ready, go, results))
        for _ in range(contenders)
    ]
    for process in processes:
        process.start()
    holder = sqlite3.connect(db_path, isolation_level=None)
    try:
        assert [ready.get(timeout=60) for _ in range(contenders)] == ["ready"] * contenders
        holder.execute("BEGIN EXCLUSIVE")
        go.set()
        outcomes = [results.get(timeout=60) for _ in range(contenders)]
    finally:
        go.set()
        if holder.in_transaction:
            holder.execute("ROLLBACK")
        holder.close()
        for process in processes:
            process.join(timeout=60)
    for process in processes:
        assert not process.is_alive()
        assert process.exitcode == 0

    assert [o[0] for o in outcomes] == ["typed_denial"] * contenders, outcomes
    assert all(o[1] == "RecoveryAdmissionUnavailable" for o in outcomes), outcomes
    assert all(o[2] is False for o in outcomes), "a denied guard must not be locked"
    check = sqlite3.connect(db_path)
    try:
        assert check.execute("SELECT COUNT(*) FROM recovery_reservation").fetchone() == (0,)
    finally:
        check.close()


def test_claim_under_persistent_lock_is_a_typed_in_flight_refusal(tmp_path, monkeypatch):
    monkeypatch.setattr(RecoveryReservationStore, "busy_timeout_seconds", SHORT_TIMEOUT)
    db_path = str(tmp_path / "res.db")
    guard = RecoveryGuard(
        "svc", GuardPolicy(consecutive_unhealthy_required=1),
        reservation_db_path=db_path, lease_seconds=60.0,
    )
    guard.observe(ProbeOutcome.UNHEALTHY)
    holder = sqlite3.connect(db_path, isolation_level=None)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        with pytest.raises(RecoveryAdmissionUnavailable) as caught:
            guard.begin_attempt()
        assert isinstance(caught.value, RecoveryInFlight)
        assert guard._locked is False
        assert guard._reservation_token is None
        assert guard.last_attempt_at == 0.0
        assert len(guard._attempts) == 0
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    # Once the lock is gone the same guard can win normally.
    guard.begin_attempt()
    assert guard._locked is True


@pytest.mark.parametrize("fresh", [True, False], ids=["fresh-db", "existing-wal-db"])
def test_setup_locked_past_deadline_raises_typed_unavailable(tmp_path, monkeypatch, fresh):
    monkeypatch.setattr(RecoveryReservationStore, "busy_timeout_seconds", SHORT_TIMEOUT)
    db_path = str(tmp_path / "setup.db")
    if not fresh:
        RecoveryReservationStore(db_path)
    holder = sqlite3.connect(db_path, isolation_level=None)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        with pytest.raises(RecoveryStoreUnavailable) as caught:
            RecoveryGuard("svc", reservation_db_path=db_path)
        assert isinstance(caught.value, sqlite3.OperationalError)
        assert caught.value.__cause__ is not None
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    RecoveryReservationStore(db_path)  # recovers once the lock is released


def test_non_contention_errors_are_not_converted(tmp_path):
    db_path = str(tmp_path / "res.db")
    store = RecoveryReservationStore(db_path)
    raw = sqlite3.connect(db_path)
    raw.execute("DROP TABLE recovery_reservation")
    raw.commit()
    raw.close()
    with pytest.raises(sqlite3.OperationalError) as caught:
        store.claim("svc", "tok", now=1.0, lease_seconds=1.0)
    assert not isinstance(caught.value, (RecoveryInFlight, RecoveryStoreUnavailable))
    assert "no such table" in str(caught.value)
