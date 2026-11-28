DRAFT for a ruling. Codex job R-f016-fix-design-r1 (gpt-6.2-sol, read-only, 87aaf21); checked by Claude 2026-11-28.

## F-016 fix for owner approval

Put both schema statements in one explicit `BEGIN IMMEDIATE` / `COMMIT` transaction inside `CampaignStateStore.__init__`. On a fresh database, another connection can see either neither schema object or both. A successful writable open still repairs a database that already has the table but lacks the trigger.

The A4 freeze statement at `87aaf21` is:

> All six frozen files `G0-design-v6.md` §5 names (`core/recovery_authorization.py`, `core/campaign_state.py`, `core/mission_runner.py`, `core/route_entrypoint.py`, `core/bootstrap.py`, `infrastructure/guards.py`) confirmed unmodified via `git diff`/`git status --porcelain`, both at the start and end of this review.

[A4 RecoveryAuthorizer/BlastRadius Persistence, G1 review v6](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/campaigns/A4-recovery-authorizer-persistence/G1-review-v6.md:15)

### Exact production diff

```diff
--- a/01-CORE-ENGINE/core/campaign_state.py
+++ b/01-CORE-ENGINE/core/campaign_state.py
@@ -75,20 +75,24 @@
 from dataclasses import dataclass
 from typing import Any, Optional, Sequence, Union
 
-SCHEMA = """
-CREATE TABLE IF NOT EXISTS resource_state (
-    resource_key   TEXT PRIMARY KEY,
-    state          TEXT NOT NULL,
-    state_payload  TEXT,
-    generation     INTEGER NOT NULL,
-    updated_at     REAL NOT NULL
-);
-CREATE TRIGGER IF NOT EXISTS forbid_resource_state_delete
-BEFORE DELETE ON resource_state
-BEGIN
-    SELECT RAISE(ABORT, 'resource_state rows are never deleted (ABA prevention)');
-END;
-"""
+SCHEMA = (
+    """
+    CREATE TABLE IF NOT EXISTS resource_state (
+        resource_key   TEXT PRIMARY KEY,
+        state          TEXT NOT NULL,
+        state_payload  TEXT,
+        generation     INTEGER NOT NULL,
+        updated_at     REAL NOT NULL
+    );
+    """,
+    """
+    CREATE TRIGGER IF NOT EXISTS forbid_resource_state_delete
+    BEFORE DELETE ON resource_state
+    BEGIN
+        SELECT RAISE(ABORT, 'resource_state rows are never deleted (ABA prevention)');
+    END;
+    """,
+)
 
 
 class UnrecoverableCampaignState(Exception):
@@ -118,7 +122,10 @@
             try:
                 conn = sqlite3.connect(db_path, isolation_level=None, timeout=30.0)
                 conn.execute("PRAGMA journal_mode=WAL")
-                conn.executescript(SCHEMA)
+                conn.execute("BEGIN IMMEDIATE")
+                for statement in SCHEMA:
+                    conn.execute(statement)
+                conn.execute("COMMIT")
             except BaseException as exc:
                 if conn is not None:
                     conn.close()
```

- **Transaction.** SQLite DDL is transactional. With `isolation_level=None` and the current legacy transaction control, Python leaves transaction boundaries to SQLite. The existing script supplies no `BEGIN`, so each DDL statement commits independently. Under legacy transaction control, `executescript()` also commits any pending transaction before running its script, so an `execute("BEGIN IMMEDIATE")` immediately before `executescript(SCHEMA)` would lose the intended boundary. The tuple keeps the trigger body, including its internal semicolon, in one `execute()` call. I found no other in-repo consumer of `SCHEMA`. [Python `sqlite3` transaction control](https://docs.python.org/3/library/sqlite3.html#transaction-control-via-the-isolation-level-attribute) · [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
- **WAL and concurrent opens.** Keep `PRAGMA journal_mode=WAL` before `BEGIN IMMEDIATE` and inside the existing retry block. WAL lets readers use a committed snapshot while SQLite admits one writer at a time. When several processes open the same fresh local database, the first to acquire the write transaction creates both objects and commits. Later successful openers run the two `IF NOT EXISTS` statements as no-ops. If the first writer dies before commit, the next can create both. The file and WAL mode can persist after an interrupted attempt even when neither schema object exists. [SQLite WAL](https://sqlite.org/wal.html#concurrency) · [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
- **Retry and cleanup.** The existing handler covers connect, WAL setup, `BEGIN IMMEDIATE`, both DDL statements, and `COMMIT`. Closing a failed attempt rolls back any still-active transaction before the next attempt opens a fresh connection. The patch preserves the 30-second SQLite timeout, six-attempt limit, and exponential backoff with jitter. Only `OperationalError` with an exact `SQLITE_BUSY` or `SQLITE_LOCKED` code is retried. Extended codes and other errors still propagate. The constructor publishes `self.conn` only after commit. [Current retry loop](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/campaign_state.py:113) · [SQLite connection close](https://www.sqlite.org/c3ref/close.html) · [SQLite result codes](https://www.sqlite.org/rescode.html)

### Test changes

In [PR #13’s test at `ffeabb9`](https://github.com/adityachandra110806-coder/JARVIS/blob/ffeabb973b2c46180d56d9bbd25dcecb3d14d882/01-CORE-ENGINE/tests/test_f016_bootstrap_repro.py), rename the test to `test_interrupted_bootstrap_leaves_no_partial_schema`. Keep the child’s trace callback, abrupt exit at the start of trigger creation, and exact flushed marker assertion. Before any `CampaignStateStore` reopen, use the raw connection to assert `(table_exists, trigger_exists) == (False, False)`. Remove the pre-restart insert and successful DELETE. After restart, assert both schema objects exist, create a row, assert DELETE raises the existing `sqlite3.IntegrityError`, and verify the row survives. The new pre-restart assertion fails on `87aaf21`, where PR #13 observed `(True, False)`.

Add the following test to the same file, with `import multiprocessing`. The parent inspects the result through a raw connection so it cannot repair the schema before checking it.

```python
def _open_cold_store(db_path, start):
    start.wait()
    with closing(CampaignStateStore(db_path)) as store:
        assert not store.conn.in_transaction
        assert _schema_object_exists(store.conn, "table", "resource_state")
        assert _schema_object_exists(
            store.conn, "trigger", "forbid_resource_state_delete"
        )


def test_concurrent_cold_opens_commit_complete_schema(tmp_path):
    db_path = tmp_path / "campaign_state.db"
    assert not db_path.exists()
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(5, timeout=30)
    children = []
    try:
        for _ in range(4):
            child = ctx.Process(target=_open_cold_store, args=(str(db_path), start))
            child.start()
            children.append(child)
        start.wait()
        for child in children:
            child.join(timeout=60)
            assert child.exitcode == 0, (child.pid, child.exitcode)
    finally:
        for child in children:
            if child.is_alive():
                child.kill()
            child.join()
            child.close()

    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        assert _schema_object_exists(conn, "table", "resource_state")
        assert _schema_object_exists(conn, "trigger", "forbid_resource_state_delete")
        conn.execute(
            "INSERT INTO resource_state VALUES (?, ?, NULL, 0, 0)",
            ("protected", "registering"),
        )
        with pytest.raises(sqlite3.IntegrityError, match="resource_state rows are never deleted"):
            conn.execute("DELETE FROM resource_state WHERE resource_key = ?", ("protected",))
        assert conn.execute(
            "SELECT generation FROM resource_state WHERE resource_key = ?", ("protected",)
        ).fetchone() == (0,)
```

In `test_campaign_state.py`, move the existing schema-stage retry fault from `executescript()` to `execute()` at the trigger DDL, after the table DDL has run. Move the failure-and-close test’s fault to `execute("COMMIT")` so it exercises cleanup with both DDL statements pending. Keep the existing retry-count, error-identity, backoff, and connection-close assertions. [Existing retry and cleanup tests](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_campaign_state.py:195)

### Existing databases and residual risk

No migration or data rewrite is needed. For a database with the expected table and a missing trigger, `CREATE TABLE IF NOT EXISTS` is a no-op and `CREATE TRIGGER IF NOT EXISTS` installs protection on the next successful **writable** open. Existing rows and generations are preserved. Until that commit, the database retains its prior schema. A read-only open cannot repair it, and rows deleted during the old gap cannot be recovered by bootstrap. A same-named but incorrect trigger or an incompatible schema needs separate handling.

`BEGIN IMMEDIATE` takes the writer lock even on a warm open, so startup can wait behind an active writer. Concurrent WAL setup can still contend, and sustained contention can still exhaust the current retry policy. The A4 review already recorded intermittent Windows locks at WAL setup. This fix addresses schema atomicity. Startup availability under sustained contention, deliberate schema changes, and broader durability settings remain outside F-016. [A4 cold-open contention finding](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/campaigns/A4-recovery-authorizer-persistence/G1-review-v6.md:110)

### Exact unfreeze scope and gates

- **Production scope.** `01-CORE-ENGINE/core/campaign_state.py` only, limited to the module-level `SCHEMA` representation and the schema bootstrap inside `CampaignStateStore.__init__`. Preserve the SQL definitions and trigger behavior, constructor signature, WAL setup, timeout, retry policy, and all other methods, including `create`, `transition`, `read`, `close`, and `open_readonly`. The other five A4 frozen files, callers, and governance records are outside this approval.
- **Test scope.** `01-CORE-ENGINE/tests/test_f016_bootstrap_repro.py` for the inverted crash regression and one new concurrent cold-open test. `01-CORE-ENGINE/tests/test_campaign_state.py` for the two existing fault-injection hooks.
- **Gates.** Aditya records scope approval before any frozen-file edit. After implementation, obtain Director verification, fresh independent review of the diff and evidence, and the Council disposition recorded for protected durable-state changes. Run the focused tests and the repo suite on **Windows and Linux**, recording Python and SQLite versions and results. Obtain **Javed’s second-person review and GitHub approval before merge**, including his check of the PR #13 evidence. [Protected-state review workflow](/D:/jarvis-work/wave1-research/04-AUDIT-AND-VERIFICATION/do-not-touch.md:7) · [PR #13 verification commit](https://github.com/adityachandra110806-coder/JARVIS/commit/ffeabb973b2c46180d56d9bbd25dcecb3d14d882) · [Team review rules](https://github.com/adityachandra110806-coder/JARVIS/blob/docs/team-rules/CONTRIBUTING.md#2-every-pull-request-needs-the-other-persons-approval)

> F-016-scope: APPROVE unfreeze of core/campaign_state.py __init__/SCHEMA only for F-016

The workspace was not edited. The proposed code passed in-memory checks on Windows with Python 3.12.10 and SQLite 3.49.1 for rollback after an injected trigger-DDL failure, fresh bootstrap, and repair with existing data. File-backed crash and multiprocess tests on Windows and Linux remain pending implementation.

RESULT: DONE