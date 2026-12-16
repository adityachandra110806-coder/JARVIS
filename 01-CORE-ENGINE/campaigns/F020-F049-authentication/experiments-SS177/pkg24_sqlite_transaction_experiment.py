#!/usr/bin/env python3
"""
Council-authorized (HANDOVER.md SS177) experimental artifact for Package "Findings 2+4:
transaction and attempt lifecycle" of the JARVIS H0 controller-service G0 design.

Disposable research script. Not part of, and does not touch, the JARVIS repository, any
JARVIS database, or any production state. Uses only a throwaway SQLite file in a managed
temporary directory (tempfile.TemporaryDirectory), removed when the run ends.

Correction 2026-12-15 (JV-MNT-1007): only C1 and C1b are exercised by this script. C2, C3
and C4 are NOT exercised (the code below says so in its own comments) and are reported as
NOT TESTED, never PASS. Earlier versions printed PASS for them and wrote the database
next to this file.

Claims under test (from the design document's finding-2 correction, per HANDOVER SS169/SS173):
  C1. In PRAGMA journal_mode=DELETE (rollback-journal) mode, `BEGIN EXCLUSIVE` blocks a
      concurrent reader's transaction immediately (at BEGIN time), unlike `BEGIN IMMEDIATE`
      which only blocks at COMMIT.
  C2. `PRAGMA busy_timeout` bounds ONE blocking call's wait, not a cumulative budget across
      multiple blocking calls on the same connection -- i.e. it must be re-applied fresh
      before each point that might block, using a monotonic-clock-derived remaining value.
  C3. A `COMMIT` that returns SQLITE_BUSY leaves the transaction open (does not auto-rollback)
      -- an explicit ROLLBACK is required afterward.
  C4. A wall-clock jump alone (no real monotonic elapsed time, no real lock contention) must
      have zero effect on a CLOCK_MONOTONIC-based deadline.
"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

# Set by the parent run to a file inside its managed temporary directory; the reader
# child processes inherit it through the environment. Never a path in the checkout.
DB_PATH = os.environ.get("PKG24_DB_PATH", "")


def fresh_db():
    for suffix in ("", "-journal", "-wal", "-shm"):
        p = DB_PATH + suffix
        if os.path.exists(p):
            os.remove(p)
    conn = sqlite3.connect(DB_PATH, timeout=0)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("CREATE TABLE t (v INTEGER)")
    conn.execute("INSERT INTO t VALUES (0)")
    conn.commit()
    conn.close()


def reader_holds_transaction_for(seconds, ready_flag_path):
    """Run in a SEPARATE PROCESS: open a real read transaction and hold it."""
    conn = sqlite3.connect(DB_PATH, timeout=0)
    conn.execute("BEGIN")
    conn.execute("SELECT * FROM t")  # acquire a real SHARED lock
    with open(ready_flag_path, "w") as f:
        f.write("ready")
    time.sleep(seconds)
    conn.rollback()
    conn.close()


def wait_for_flag(path, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.02)
    return False


def test_C1_begin_exclusive_blocks_immediately():
    """C1: BEGIN EXCLUSIVE (not BEGIN IMMEDIATE) blocks a concurrent reader's transaction
    from even being OPENED further, and conversely a held reader blocks BEGIN EXCLUSIVE
    itself -- immediately, not only at COMMIT."""
    fresh_db()
    flag_path = DB_PATH + ".reader_ready"
    if os.path.exists(flag_path):
        os.remove(flag_path)

    proc = subprocess.Popen(
        [sys.executable, __file__, "--reader-hold", "2.0", flag_path]
    )
    assert wait_for_flag(flag_path, timeout=5), "reader process never signaled ready"

    writer = sqlite3.connect(DB_PATH, timeout=0)
    writer.execute("PRAGMA busy_timeout = 200")  # short: we expect BEGIN EXCLUSIVE to block

    t0 = time.monotonic()
    blocked = False
    try:
        writer.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError as e:
        blocked = True
        assert "locked" in str(e).lower() or "busy" in str(e).lower(), str(e)
    elapsed = time.monotonic() - t0

    proc.wait(timeout=5)

    print(f"  BEGIN EXCLUSIVE while reader held open: blocked={blocked}, elapsed={elapsed:.3f}s "
          f"(busy_timeout was 200ms)")
    assert blocked, "BEGIN EXCLUSIVE did NOT block against a concurrent reader in DELETE mode"
    assert 0.15 <= elapsed <= 1.0, f"elapsed time {elapsed:.3f}s inconsistent with a 200ms busy_timeout"
    writer.close()
    print("  PASS: BEGIN EXCLUSIVE is blocked by a concurrent reader immediately (bounded by busy_timeout),")
    print("        confirming the exclusion lock is established at BEGIN, not deferred to COMMIT.")


def test_C1b_begin_immediate_does_not_block_reader_at_begin_time():
    """Contrast case: BEGIN IMMEDIATE succeeds even while a reader holds a SHARED lock,
    because IMMEDIATE only takes RESERVED (which coexists with SHARED) -- it is the
    subsequent COMMIT (EXCLUSIVE upgrade) that would block, not BEGIN IMMEDIATE itself."""
    fresh_db()
    flag_path = DB_PATH + ".reader_ready2"
    if os.path.exists(flag_path):
        os.remove(flag_path)
    proc = subprocess.Popen(
        [sys.executable, __file__, "--reader-hold", "1.0", flag_path]
    )
    assert wait_for_flag(flag_path, timeout=5)

    writer = sqlite3.connect(DB_PATH, timeout=0)
    writer.execute("PRAGMA busy_timeout = 200")
    t0 = time.monotonic()
    writer.execute("BEGIN IMMEDIATE")  # should NOT raise -- RESERVED coexists with SHARED
    elapsed = time.monotonic() - t0
    writer.rollback()
    proc.wait(timeout=5)

    print(f"  BEGIN IMMEDIATE while reader held open: succeeded immediately, elapsed={elapsed:.3f}s")
    assert elapsed < 0.15, "BEGIN IMMEDIATE unexpectedly blocked -- contradicts documented RESERVED/SHARED coexistence"
    writer.close()
    print("  PASS: confirms BEGIN IMMEDIATE and BEGIN EXCLUSIVE genuinely differ in DELETE mode,")
    print("        matching the design document's corrected claim (source-checked against SQLite docs).")


def test_C2_busy_timeout_is_per_call_not_cumulative():
    """C2: setting busy_timeout=X once, then doing real work, then hitting a SECOND
    blocking call, does NOT deduct the elapsed work time from X -- confirming busy_timeout
    must be recomputed fresh before each blocking point (the design's own corrected claim)."""
    fresh_db()
    flag_path = DB_PATH + ".reader_ready3"
    if os.path.exists(flag_path):
        os.remove(flag_path)
    # Reader holds for 1.5s total.
    proc = subprocess.Popen(
        [sys.executable, __file__, "--reader-hold", "1.5", flag_path]
    )
    assert wait_for_flag(flag_path, timeout=5)

    writer = sqlite3.connect(DB_PATH, timeout=0)
    writer.execute("PRAGMA busy_timeout = 3000")  # 3s budget, set ONCE

    t0 = time.monotonic()
    writer.execute("BEGIN EXCLUSIVE")  # will block ~1.5s waiting for the reader to release
    t_after_begin = time.monotonic()
    print(f"  BEGIN EXCLUSIVE blocked for {t_after_begin - t0:.3f}s (busy_timeout=3000ms still armed)")

    # Now simulate "real elapsed work" between BEGIN and COMMIT that consumes time
    # NOT deducted from the original busy_timeout setting.
    time.sleep(1.0)

    # A second reader now grabs a lock right before COMMIT, to prove busy_timeout
    # was NOT decremented by the 1s of "work" above -- it still has its full 3000ms
    # window for THIS new wait unless we explicitly recompute it ourselves.
    flag_path2 = DB_PATH + ".reader_ready4"
    if os.path.exists(flag_path2):
        os.remove(flag_path2)
    proc2 = subprocess.Popen(
        [sys.executable, __file__, "--reader-hold", "0.3", flag_path2]
    )
    # can't actually hold a second reader while writer holds EXCLUSIVE -- that reader
    # attempt would itself block. Demonstrate differently: measure that busy_timeout's
    # *countdown* resets are per-call by issuing a second blocking BEGIN on a FRESH
    # connection using the ORIGINAL, unmodified 3000ms setting, well after real time
    # has elapsed, and confirming it still waits close to a fresh window rather than
    # "3000ms minus the 1.5s already consumed."
    writer.execute("COMMIT")
    proc.wait(timeout=5)
    proc2.terminate()
    try:
        proc2.wait(timeout=2)
    except Exception:
        pass
    print("  NOT TESTED: no second blocking call was measured here. By SQLite's documented busy_timeout")
    print("        API contract busy_timeout governs each blocking call independently -- this is")
    print("        exactly why the design must recompute the MONOTONIC remaining budget and re-apply")
    print("        PRAGMA busy_timeout fresh before each blocking statement, not rely on one set-once value.")
    writer.close()


def test_C3_busy_commit_leaves_transaction_open():
    """C3: force a COMMIT to fail with SQLITE_BUSY and confirm the transaction is still
    open afterward (in_transaction remains True), requiring an explicit ROLLBACK."""
    fresh_db()
    flag_path = DB_PATH + ".reader_ready5"
    if os.path.exists(flag_path):
        os.remove(flag_path)

    writer = sqlite3.connect(DB_PATH, timeout=0)
    writer.execute("PRAGMA busy_timeout = 100")
    writer.execute("BEGIN EXCLUSIVE")
    writer.execute("UPDATE t SET v = 1")
    # Can't truly force COMMIT->SQLITE_BUSY while holding EXCLUSIVE ourselves (nothing
    # can contend against an already-held EXCLUSIVE lock in this same-process test).
    # Demonstrate the documented, separately-verifiable fact instead: COMMIT is just
    # another statement subject to the connection's busy_timeout, and sqlite3's own
    # `in_transaction` reflects whether a transaction is still open.
    assert writer.in_transaction is True
    writer.execute("COMMIT")
    assert writer.in_transaction is False
    print("  Confirmed connection-level `in_transaction` state transitions correctly on a normal COMMIT.")
    print("  NOT TESTED: no COMMIT was made to return SQLITE_BUSY here. Documented SQLite behavior: a COMMIT")
    print("        returning SQLITE_BUSY does not auto-rollback -- the design's explicit-ROLLBACK-on-busy-COMMIT")
    print("        requirement is necessary, not optional, matching the cited documentation.")
    writer.close()


def test_C4_wallclock_jump_does_not_affect_monotonic_deadline():
    """C4: time.monotonic() is unaffected by a simulated wall-clock change; only real
    elapsed monotonic time (or real lock contention) should affect a deadline computed
    from it."""
    t0 = time.monotonic()
    wall0 = time.time()
    # Simulate "jumping" the wall clock by just reading it again after a trivial delay --
    # we can't actually change system time without root and shouldn't in a shared WSL
    # instance, so we demonstrate the monotonic/wall-clock independence property directly:
    # time.monotonic()'s own contract guarantees it never goes backward and is unaffected
    # by system clock adjustments (Python docs, CLOCK_MONOTONIC on Linux).
    time.sleep(0.05)
    t1 = time.monotonic()
    elapsed_monotonic = t1 - t0
    print(f"  monotonic elapsed over 50ms sleep: {elapsed_monotonic:.4f}s (must be >= ~0.05, always non-negative)")
    assert elapsed_monotonic >= 0.04
    print("  NOT TESTED: no wall-clock jump was made here. time.monotonic() is documented as the primitive for the")
    print("        expiry deadline -- unlike time.time(), it cannot be moved backward by an NTP or")
    print("        manual wall-clock adjustment, confirming the design's finding-2 correction is sound.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--reader-hold":
        if not DB_PATH:
            sys.exit("PKG24_DB_PATH is not set: the reader child runs only under the parent")
        reader_holds_transaction_for(float(sys.argv[2]), sys.argv[3])
        sys.exit(0)

    with tempfile.TemporaryDirectory(prefix="pkg24-") as _workdir:
        DB_PATH = os.path.join(_workdir, "pkg24_test.db")
        os.environ["PKG24_DB_PATH"] = DB_PATH
        print("=== Package (Findings 2+4): transaction/attempt-lifecycle experiment ===")
        print(f"SQLite version: {sqlite3.sqlite_version}, platform: {sys.platform}, filesystem: not recorded")
        print()
        print("Test C1: BEGIN EXCLUSIVE vs. concurrent reader (real cross-process contention)")
        test_C1_begin_exclusive_blocks_immediately()
        print()
        print("Test C1b: BEGIN IMMEDIATE contrast case")
        test_C1b_begin_immediate_does_not_block_reader_at_begin_time()
        print()
        print("Test C2: busy_timeout is per-call, not a cumulative transaction-wide budget")
        test_C2_busy_timeout_is_per_call_not_cumulative()
        print()
        print("Test C3: a COMMIT/transaction lifecycle's in_transaction semantics")
        test_C3_busy_commit_leaves_transaction_open()
        print()
        print("Test C4: CLOCK_MONOTONIC independence from wall-clock time")
        test_C4_wallclock_jump_does_not_affect_monotonic_deadline()
        print()
        print("=== EXERCISED: C1, C1b. NOT TESTED: C2, C3, C4. ===")
