"""Tests for core/idempotency.py's cold-open hardening (A5 §6 implementation).

Scope is deliberately narrow: `IdempotencyLedger.claim()`'s own atomicity is
already exercised extensively via tests/test_mission_runner.py and
tests/test_route_entrypoint.py's real-gate-chain tests. This file targets
only the specific gap an independent G1 adversarial review found and this
implementation fixed --
campaigns/A5-continuous-cycle/G1-review-execution-ownership.md: concurrent
first-ever construction of `IdempotencyLedger` against a not-yet-existing
db file could raise an uncaught `sqlite3.OperationalError: database is
locked` instead of succeeding or failing closed in a controlled way.

Methodology mirrors tests/test_coordinator.py's concurrency proofs: real
sqlite files on disk, real threads, a barrier for genuine simultaneity --
never a toy lock or a mocked connection.
"""
from __future__ import annotations

import sqlite3
import threading

import pytest

from core.idempotency import IdempotencyLedger, _COLD_OPEN_MAX_ATTEMPTS


def test_concurrent_cold_open_never_raises(tmp_path):
    """The regression this fix exists for: N threads racing to construct
    the FIRST-EVER IdempotencyLedger against a not-yet-existing db file
    must all succeed, never raise sqlite3.OperationalError."""
    db_path = str(tmp_path / "jarvis_intent.db")
    n_threads = 6
    barrier = threading.Barrier(n_threads, timeout=15)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            led = IdempotencyLedger(db_path)
            led.close()
            with lock:
                results.append("ok")
        except Exception as exc:  # noqa: BLE001 - the failure itself is the assertion
            with lock:
                results.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(results) == n_threads
    assert results == ["ok"] * n_threads, results


def test_concurrent_cold_open_many_trials_zero_failures(tmp_path):
    """Repeats the race across many fresh files -- a single clean trial is
    not sufficient evidence against a race condition; the prior G1 review
    found this failed 7/10 (later 4/10) times with a 4-thread race before
    this fix, and 11/15 times with a `timeout=30.0`-only attempt that
    turned out to be insufficient on its own."""
    trials = 15
    n_threads = 4
    failures = 0

    for i in range(trials):
        db_path = str(tmp_path / f"jarvis_intent_{i}.db")
        barrier = threading.Barrier(n_threads, timeout=15)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            try:
                led = IdempotencyLedger(db_path)
                led.close()
                with lock:
                    results.append("ok")
            except Exception as exc:  # noqa: BLE001
                with lock:
                    results.append(f"{type(exc).__name__}: {exc}")

        threads = [threading.Thread(target=worker) for _ in range(n_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        if any("Error" in r for r in results):
            failures += 1

    assert failures == 0, f"{failures}/{trials} trials raised an error"


def test_concurrent_warm_open_never_raises(tmp_path):
    """Distinguishes the fix from a blanket retry-everything change: races
    against an ALREADY-existing ledger file (schema already created) must
    also stay clean -- confirming the original race really was confined to
    the first-ever cold-open window, not a standing risk on every
    construction."""
    db_path = str(tmp_path / "jarvis_intent.db")
    seed = IdempotencyLedger(db_path)
    seed.close()

    n_threads = 6
    barrier = threading.Barrier(n_threads, timeout=15)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait()
        try:
            led = IdempotencyLedger(db_path)
            led.close()
            with lock:
                results.append("ok")
        except Exception as exc:  # noqa: BLE001
            with lock:
                results.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert results == ["ok"] * n_threads, results


def test_open_with_retry_is_bounded_not_infinite(tmp_path, monkeypatch):
    """A persistent failure (not a transient lock race) must still raise,
    not retry forever pretending to fail closed while never actually
    surfacing the problem -- e.g. a directory that genuinely cannot be
    opened. Simulated by making every connect attempt raise, and asserting
    the retry loop gives up after exactly _COLD_OPEN_MAX_ATTEMPTS tries."""
    db_path = str(tmp_path / "jarvis_intent.db")
    attempts = {"count": 0}
    real_connect = sqlite3.connect

    def failing_connect(*args, **kwargs):
        attempts["count"] += 1
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sqlite3, "connect", failing_connect)
    with pytest.raises(sqlite3.OperationalError):
        IdempotencyLedger(db_path)
    assert attempts["count"] == _COLD_OPEN_MAX_ATTEMPTS

    monkeypatch.setattr(sqlite3, "connect", real_connect)


def test_claim_atomicity_unaffected_by_the_retry_wrapper(tmp_path):
    """Sanity check that the __init__ retry wrapper changes nothing about
    claim()'s own already-independently-verified atomicity: N threads
    racing claim() for the IDENTICAL (mission_id, step_id, payload) key,
    against a ledger opened by this fix, must still produce exactly one
    RUN."""
    from core.idempotency import ResumeAction

    db_path = str(tmp_path / "jarvis_intent.db")
    n_threads = 8
    barrier = threading.Barrier(n_threads, timeout=15)
    results = []
    lock = threading.Lock()

    def worker():
        led = IdempotencyLedger(db_path)
        barrier.wait()
        result = led.claim("mission-1", "step-1", {"action": "recon"})
        with lock:
            results.append(result.action)
        led.close()

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert len(results) == n_threads
    assert results.count(ResumeAction.RUN) == 1, results
    assert results.count(ResumeAction.ESCALATE) == n_threads - 1, results
