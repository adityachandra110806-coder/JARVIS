"""Tests for core/idempotency.py's cold-open hardening (A5 §6 implementation)
and the begin()/claim() cross-API lease-token guard (F-053).

Originally scoped narrowly: `IdempotencyLedger.claim()`'s own atomicity is
already exercised extensively via tests/test_mission_runner.py and
tests/test_route_entrypoint.py's real-gate-chain tests, and `begin()`'s own
ordinary usage is exercised in tests/test_patch.py and
tests/test_mission_runner.py. This file targets the specific gaps neither of
those covers: the cold-open race an independent G1 adversarial review found
(campaigns/A5-continuous-cycle/G1-review-execution-ownership.md -- concurrent
first-ever construction of `IdempotencyLedger` against a not-yet-existing db
file could raise an uncaught `sqlite3.OperationalError: database is locked`
instead of succeeding or failing closed in a controlled way), and the
begin()/claim() shared-key-space guard added for F-053 (Council ruling,
HANDOVER.md SS193 item 6) -- see `core.idempotency.IdempotencyLedger.begin()`'s
own docstring for the full mechanism this guard closes.

Methodology mirrors tests/test_coordinator.py's concurrency proofs: real
sqlite files on disk, real threads, a barrier for genuine simultaneity --
never a toy lock or a mocked connection.
"""
from __future__ import annotations

import sqlite3
import threading

import pytest

from core.idempotency import (
    IdempotencyLedger,
    LeaseOutcome,
    LeaseOwnedByClaimError,
    ResumeAction,
    _COLD_OPEN_MAX_ATTEMPTS,
)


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


# ---------------------------------------------------------- F-053: begin()/claim() guard

def test_begin_refuses_a_key_already_owned_by_claim(tmp_path):
    """The exact F-053 mechanism: a key first touched via claim() (leaving a
    non-NULL lease_token) must never be silently re-derived via begin() --
    before this guard, begin() would leave lease_token unchanged while
    resetting state/attempt/started_at, and a later legacy
    complete(key, result) call (lease_token=None) would then silently
    return STALE_LEASE_IGNORED forever with no exception and no visible
    symptom. Proves begin() now fails closed instead."""
    ledger = IdempotencyLedger(str(tmp_path / "jarvis_intent.db"))
    try:
        claim_result = ledger.claim("shared-mission", "shared-step", {"x": 1})
        key = claim_result.intent.intent_key
        assert claim_result.intent.lease_token is not None

        with pytest.raises(LeaseOwnedByClaimError, match=key):
            ledger.begin("shared-mission", "shared-step", {"x": 1})

        # The guard must not have corrupted the existing claim()-owned row --
        # completing with the REAL lease token still works normally.
        outcome = ledger.complete(key, result={"done": True},
                                   lease_token=claim_result.intent.lease_token)
        assert outcome is LeaseOutcome.APPLIED
    finally:
        ledger.close()


def test_begin_still_works_normally_for_a_key_never_touched_by_claim(tmp_path):
    """The guard must not affect begin()'s own ordinary usage -- a key that
    has only ever gone through begin() (never claim()) has a NULL
    lease_token throughout, so the guard never fires for it, matching every
    pre-existing begin()-only caller in tests/test_patch.py and
    tests/test_mission_runner.py."""
    ledger = IdempotencyLedger(str(tmp_path / "jarvis_intent.db"))
    try:
        first = ledger.begin("m1", "begin-only-step", {"x": 1})
        assert first.attempt == 1
        second = ledger.begin("m1", "begin-only-step", {"x": 1})
        assert second.attempt == 2
    finally:
        ledger.close()


def test_begin_guard_survives_a_real_concurrent_claim(tmp_path):
    """The guard's read-then-write is inside the same BEGIN IMMEDIATE
    transaction as the UPSERT, so a genuinely concurrent claim() racing an
    in-flight begin() call for the identical key cannot slip a lease_token
    in between the guard's read and the write -- begin() must end up either
    cleanly refused (if claim() commits first) or cleanly succeeding with
    no lease_token ever silently stranded (if begin() commits first, in
    which case the row has no lease_token for claim() to strand)."""
    db_path = str(tmp_path / "jarvis_intent.db")
    barrier = threading.Barrier(2, timeout=15)
    results: dict = {}
    errors: list = []
    lock = threading.Lock()

    def _claim():
        led = IdempotencyLedger(db_path)
        try:
            barrier.wait()
            result = led.claim("race-mission", "race-step", {"x": 1})
            with lock:
                results["claim"] = result
        except BaseException as exc:  # noqa: BLE001 - surfaced via errors
            with lock:
                errors.append(exc)
        finally:
            led.close()

    def _begin():
        led = IdempotencyLedger(db_path)
        try:
            barrier.wait()
            record = led.begin("race-mission", "race-step", {"x": 1})
            with lock:
                results["begin"] = record
        except LeaseOwnedByClaimError as exc:
            with lock:
                results["begin_refused"] = exc
        except BaseException as exc:  # noqa: BLE001 - surfaced via errors
            with lock:
                errors.append(exc)
        finally:
            led.close()

    threads = [threading.Thread(target=_claim), threading.Thread(target=_begin)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, errors
    assert "claim" in results
    # Exactly one of these must be true: begin() succeeded cleanly (it won
    # the race and created the row first, so no lease_token existed yet to
    # strand), or begin() was cleanly refused (claim() won first).
    assert ("begin" in results) != ("begin_refused" in results), results

    # Strengthen beyond the XOR alone (independent adversarial review,
    # 2026-09-25: XOR alone doesn't distinguish genuine transactional
    # serialization from a coincidentally-non-colliding thread schedule --
    # an entirely unguarded begin() could satisfy the same XOR by luck) --
    # read the actual persisted row back and confirm it is self-consistent
    # with whichever branch won, not just that in-memory exception handling
    # happened to sort correctly.
    # claim()'s own IntentRecord lives on `.intent` only when its action
    # resolved to RUN; if begin() won the row-creation race, claim() falls
    # through to the EXISTING-row path instead (ESCALATE/VERIFY_FIRST,
    # since this is a side_effect_free=False, has_verifier=False call by
    # default), and the relevant record is on `.record`, with `.intent`
    # left None -- see ClaimResult's own docstring.
    claim_result = results["claim"]
    claim_record = claim_result.intent or claim_result.record
    assert claim_record is not None, results

    verifier = IdempotencyLedger(db_path)
    try:
        key = claim_record.intent_key
        row = verifier.conn.execute(
            "SELECT lease_token, attempt FROM execution_intent WHERE intent_key = ?",
            (key,),
        ).fetchone()
        assert row is not None
        lease_token, attempt = row
        if "begin" in results:
            # begin() won: the persisted row must be the one ITS OWN INSERT
            # created -- no lease_token, attempt 1 -- not something claim()
            # silently overwrote or raced into existence separately.
            assert lease_token is None, "begin() won but a lease_token is present"
            assert attempt == 1
            assert results["begin"].attempt == 1
        else:
            # claim() won the fresh-insert race (the only way begin() can
            # see a non-NULL lease_token to refuse against), so its action
            # must be RUN with a real lease_token -- the persisted row must
            # carry that same token (not stripped/altered by the losing
            # begin() attempt), and begin()'s refusal must cite this exact
            # key.
            assert claim_result.action is ResumeAction.RUN, results
            assert lease_token == claim_result.intent.lease_token
            assert key in str(results["begin_refused"])
    finally:
        verifier.close()
