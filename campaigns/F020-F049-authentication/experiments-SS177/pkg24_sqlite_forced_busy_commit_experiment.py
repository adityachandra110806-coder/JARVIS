#!/usr/bin/env python3
"""
Council-authorized (HANDOVER.md SS177) follow-up experiment: genuinely force a COMMIT-time
SQLITE_BUSY (not just a BEGIN-time one) and confirm the transaction is left open, requiring
an explicit ROLLBACK -- this is the specific failure mode BEGIN IMMEDIATE has (and BEGIN
EXCLUSIVE avoids at BEGIN time, per experiment 1's C1/C1b), and confirms the design's own
explicit-cleanup requirement (SS169/SS173's finding-2 correction) against a real interleaving.
"""
import os
import sqlite3
import subprocess
import sys
import time

DB_PATH = os.path.join(os.path.dirname(__file__), "pkg24_test2.db")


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


def reader_hold(seconds, ready_path):
    conn = sqlite3.connect(DB_PATH, timeout=0)
    conn.execute("BEGIN")
    conn.execute("SELECT * FROM t")
    with open(ready_path, "w") as f:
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


def main():
    fresh_db()
    flag = DB_PATH + ".ready"
    if os.path.exists(flag):
        os.remove(flag)

    # Reader holds a SHARED lock for 1.5s -- long enough that our writer's short
    # busy_timeout at COMMIT time will genuinely expire while the reader is still there.
    proc = subprocess.Popen([sys.executable, __file__, "--reader-hold", "1.5", flag])
    assert wait_for_flag(flag, timeout=5)

    writer = sqlite3.connect(DB_PATH, timeout=0)
    writer.execute("PRAGMA busy_timeout = 150")  # short: COMMIT should genuinely fail with SQLITE_BUSY
    writer.execute("BEGIN IMMEDIATE")   # succeeds -- RESERVED coexists with reader's SHARED
    writer.execute("UPDATE t SET v = 1")

    commit_failed = False
    try:
        writer.execute("COMMIT")
    except sqlite3.OperationalError as e:
        commit_failed = True
        print(f"  COMMIT raised as expected: {e!r}")

    assert commit_failed, "COMMIT unexpectedly succeeded -- reader lock did not create real contention"
    in_txn_after_busy_commit = writer.in_transaction
    print(f"  writer.in_transaction after busy COMMIT: {in_txn_after_busy_commit}")
    assert in_txn_after_busy_commit is True, (
        "EXPECTED the transaction to remain open after a busy COMMIT (per SQLite's own "
        "documented behavior) -- if this is False, the underlying claim in the design "
        "document is wrong and must be corrected, not the test."
    )

    # Confirm the required cleanup: explicit ROLLBACK is needed, and after it, a fresh
    # write succeeds normally (proving no lock was left dangling).
    writer.execute("ROLLBACK")
    assert writer.in_transaction is False
    writer.execute("PRAGMA busy_timeout = 3000")
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE t SET v = 2")
    writer.execute("COMMIT")
    row = writer.execute("SELECT v FROM t").fetchone()
    assert row == (2,), f"unexpected final state {row}"
    writer.close()
    proc.wait(timeout=5)

    print("  PASS (genuinely forced, not merely asserted): a real COMMIT-time SQLITE_BUSY")
    print("        leaves the transaction open (`in_transaction=True`); an explicit ROLLBACK")
    print("        is required before the connection can be reused -- confirms the design's")
    print("        finding-2 cleanup requirement against a real cross-process interleaving,")
    print("        not just documentation text.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--reader-hold":
        reader_hold(float(sys.argv[2]), sys.argv[3])
        sys.exit(0)
    main()
