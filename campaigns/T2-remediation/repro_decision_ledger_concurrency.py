"""
Tranche 2 / F-014 fresh reproduction: core/decision_ledger.py concurrency
defects, run against the CURRENT canonical tree (not a throwaway script --
committed so the evidence is independently re-runnable).

Council's authorized F-014 G0 scope requires "durable, independently
rerunnable reproductions for cold-open concurrency and cross-thread
connection use. Use isolated disposable databases and controlled
synchronization. Record observed failures, supported usage contracts, and
uncertainty separately."

Two claims under test (originally reported in SS101, HANDOVER.md, via
throwaway scripts -- this reproduces them fresh, independently, against
this session's canonical tree):

CLAIM 1 (cold-open race): multiple processes/threads constructing a
DecisionLedger against the SAME not-yet-existing db_path at the same time
can race on SQLite's own file-creation + WAL-mode-enable + CREATE TABLE
sequence inside __init__, since core/decision_ledger.py's __init__ does
none of the retry/backoff handling core/idempotency.py's
IdempotencyLedger._open_with_retry (added after an identical prior
finding) or core/audit_log.py's AuditLog use for exactly this scenario.

CLAIM 2 (cross-thread use): a single DecisionLedger instance, constructed
in one thread, used from a second thread, crashes -- sqlite3 connections
are not thread-safe by default (check_same_thread=True, the sqlite3
module's own default) and core/decision_ledger.py's __init__ does not
override this the way it would need to for deliberate cross-thread
sharing (nor does it use core/audit_log.py's threading.local() pattern
for the opposite, safe approach: one connection per thread).

Usage: python campaigns/T2-remediation/repro_decision_ledger_concurrency.py
Each claim reports PASS (reproduced) or NOT REPRODUCED independently.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.decision_ledger import DecisionLedger  # noqa: E402


def claim_1_cold_open_race(trials: int = 15, threads_per_trial: int = 8) -> None:
    """Multiple threads racing to construct a DecisionLedger against the
    same not-yet-existing db_path. Uses threads (not processes) for a
    tight, controlled race window -- SQLite's file-level locking applies
    identically whether the racing callers are threads-with-their-own-
    connection or separate processes; using threads here keeps this
    reproduction hermetic and fast while still exercising the same
    underlying file-creation/PRAGMA/CREATE TABLE race in __init__.
    """
    failures = []
    successes = 0
    for trial in range(trials):
        tmp_dir = tempfile.mkdtemp(prefix="f014_repro_")
        db_path = os.path.join(tmp_dir, "fresh.db")
        try:
            errors = []
            cleanup_errors = []
            barrier = threading.Barrier(threads_per_trial)

            def worker():
                ledger = None
                try:
                    barrier.wait(timeout=5.0)
                    ledger = DecisionLedger(db_path)
                except BaseException as exc:  # noqa: BLE001 -- capturing exactly what happens
                    errors.append(exc)
                finally:
                    if ledger is not None:
                        try:
                            ledger.close()
                        except BaseException as exc:
                            cleanup_errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(threads_per_trial)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10.0)
                if t.is_alive():
                    raise RuntimeError("cold-open worker exceeded join timeout")

            if cleanup_errors:
                raise cleanup_errors[0]
            for exc in errors:
                if not (isinstance(exc, sqlite3.OperationalError)
                        and any(word in str(exc).lower() for word in ("locked", "busy"))):
                    raise exc

            if errors:
                failures.append((trial, errors))
            else:
                successes += 1
        finally:
            shutil.rmtree(tmp_dir)

    print(f"CLAIM 1 (cold-open race): {successes}/{trials} trials completed with zero errors, "
          f"{len(failures)}/{trials} trials hit an uncaught exception in at least one thread.")
    if failures:
        first_trial, first_errors = failures[0]
        print(f"  Example failure (trial {first_trial}): {first_errors[0]}")
        print("  REPRODUCED: DecisionLedger.__init__ has no retry/backoff around the "
              "cold-open file-creation race (unlike core/idempotency.py's "
              "IdempotencyLedger._open_with_retry, added after an identical prior finding).")
    else:
        print("  NOT REPRODUCED this run -- SQLite's own busy_timeout/locking may have "
              "absorbed the race under this specific trial count/thread count/machine "
              "load. Does not prove the race is impossible; see 'uncertainty' notes below.")


def claim_2_cross_thread_use() -> None:
    """A single DecisionLedger instance constructed in the main thread,
    then used (a real .propose() call) from a second thread."""
    tmp_dir = tempfile.mkdtemp(prefix="f014_repro_")
    db_path = os.path.join(tmp_dir, "shared.db")
    ledger = None
    try:
        ledger = DecisionLedger(db_path)
        error_holder = {}
        cleanup_errors = []

        def use_from_other_thread():
            try:
                ledger.propose("cross-thread-test", {"x": 1})
            except BaseException as exc:  # noqa: BLE001
                error_holder["error"] = exc
            finally:
                exc = error_holder.get("error")
                original_affinity_error = (isinstance(exc, sqlite3.ProgrammingError)
                                           and "same thread" in str(exc))
                # Against the original implementation this worker never owned
                # a connection: the constructing/main thread must close it.
                if not original_affinity_error:
                    try:
                        ledger.close()
                    except BaseException as exc:
                        cleanup_errors.append(exc)

        t = threading.Thread(target=use_from_other_thread)
        t.start()
        t.join(timeout=10.0)
        if t.is_alive():
            raise RuntimeError("cross-thread worker exceeded join timeout")
        if cleanup_errors:
            raise cleanup_errors[0]

        if "error" in error_holder:
            exc = error_holder["error"]
            if not (isinstance(exc, sqlite3.ProgrammingError)
                    and "same thread" in str(exc)):
                raise exc
            print(f"CLAIM 2 (cross-thread use): REPRODUCED -- {error_holder['error']}")
            print("  A DecisionLedger instance constructed in one thread cannot be used "
                  "from a second thread (sqlite3's own check_same_thread=True default, "
                  "never overridden here, and no threading.local()-per-thread-connection "
                  "pattern like core/audit_log.py's AuditLog uses for this exact hazard).")
        else:
            print("CLAIM 2 (cross-thread use): NOT REPRODUCED -- the cross-thread call "
                  "completed without raising. Investigate before trusting this as a clean "
                  "bill of health; report exact Python/sqlite3 version.")
    finally:
        if ledger is not None:
            ledger.close()
        shutil.rmtree(tmp_dir)


if __name__ == "__main__":
    print(f"Python: {sys.version}")
    print(f"sqlite3: {sqlite3.sqlite_version} (sqlite3 module, stdlib)")
    print()
    claim_1_cold_open_race()
    print()
    claim_2_cross_thread_use()
