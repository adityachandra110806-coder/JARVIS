# G1 Independent Review — T2-F014 Implementation

**Scope:** commit `da12736` — the F-014 fix implementing Council's exact Section 7
specification (`campaigns/T2-remediation/G0-design-F014.md`) for `core/decision_ledger.py`'s
cold-open race and cross-thread connection-sharing defects. This review covers the
*implementation*, distinct from `G1-review-T2-F014-G0.md`, which reviewed the prior
*investigation/design* only.

**Reviewer:** Fablefy (Fable 5.1), via the `Agent` tool, `ROLE_SEPARATION = INDEPENDENT`
(no shared context with the Director's or Worker's prior sessions).

**Implementer:** Codex (Astra, `codex exec -m gpt-6-astra`, direct — not via `/route`), per
this campaign's established Worker routing. Committed by Claude (Director) after independent
verification.

**Date:** 2026-09-10.

## Verdict: PASS

Fablefy independently verified every claim in the commit message against the actual diff,
the current `core/decision_ledger.py` source, and live code execution — including a defect-
hunting test of its own devising (a corrupted-file `DatabaseError` probe, outside the existing
suite) to specifically try to find a case where the narrow retry classification might
misbehave. No defects were found. One accuracy nuance was raised and resolved (see below);
it does not affect the verdict.

## Findings, by requirement

**A. Retry backoff formula exactness — PASS.** Confirmed `for attempt in range(6)` (six whole-
sequence attempts), `timeout=30.0` on `sqlite3.connect`, sleep formula
`0.05 * (2 ** attempt) + random.random() * 0.02` (uniform `[0, 0.02)` jitter, attempt
0-indexed), and `attempt == 5` correctly excluded from the sleep path. The new suite's
`test_initialization_failures` pins the exact sleep sequence via `pytest.approx` with
`random.random` monkeypatched to a constant — an exact numeric check.

**B. Exception classification narrowness — PASS.** Only `sqlite3.OperationalError` with
"locked"/"busy" (case-insensitive) in the message is retried; everything else propagates
unwrapped. The reviewer's own live, non-mocked check — pointing `DecisionLedger` at a
corrupted non-SQLite file — produced a real `sqlite3.DatabaseError: file is not a database`
that propagated immediately (0.03s, no retry delay), confirming the type gate holds against
real SQLite behavior, not just mocks. The suite's `mode="other"` case additionally uses a
`ValueError` whose message contains "locked" to prove the *type* check gates retry, not just
the substring check.

**C. Connection lifecycle — PASS**, with one accuracy nuance raised and resolved. Verified:
(1) connections are published to `self._local.conn` only after full successful
initialization — every failure path closes the partial connection first, confirmed via the
mock suite's `all(c.closed == 1 for c in connections)` assertion; (2) the constructing thread
still gets eager `__init__`-time initialization; (3) every other thread gets lazy
`threading.local()`-per-thread connections structurally matching `AuditLog`'s idiom
(`_local`, lazy `_conn()`, `@property conn`, thread-scoped `close()`); (4) a repo-wide grep
for `.conn =` against `DecisionLedger` found exactly one hit — `tests/test_decision_ledger_
concurrency.py:345`, which is *inside* `pytest.raises(AttributeError)`, proving the property
has no setter rather than violating it — and confirmed `core/route_entrypoint.py` imports
none of `decision_ledger`'s dormant consumers, so "zero production callers" holds.

Nuance: the commit message's "matches `core/audit_log.py`'s `AuditLog` pattern" is accurate
for per-thread connection ownership/lazy-open/close semantics, but `AuditLog._connect()`
itself publishes its connection right after the PRAGMA — before its own separately-retried
`executescript(SCHEMA)` — so `AuditLog` does not meet the stricter "publish only after full
init" bar Council set here. `DecisionLedger` is deliberately *stricter* than `AuditLog` on
this point, consistent with the design doc (which cites `idempotency.py` for retry-scope and
`audit_log.py` only for the thread-ownership idiom, not a byte-for-byte retry match). Not a
defect — flagged so the record is precise about which parts of the "matches AuditLog" claim
are structural versus retry-granularity.

**D. Database-identity edge cases — PASS.** `db_path` is `os.path.abspath()`'d once at
construction except the literal string `":memory:"`. `test_relative_path_survives_chdir`
proves a relative path resolved at construction survives a later `chdir`. Cross-thread
`:memory:` use raises a clear `RuntimeError`, covered by
`test_memory_rejects_other_threads_and_reopens_empty`, which also confirms the rejected
thread's `_local.conn` stays `None` (no phantom connection). The owner thread reopening
`:memory:` after `close()` starts empty (`reconstruct() == []`), matching real SQLite
`:memory:` semantics — correctly non-defective.

**E. Six-part validation suite — PASS, all six read individually, not just named.**
(a) separate-instance cold opens + shared-instance cross-thread ops with a *fresh* re-reading
instance proving real durability; (b) genuine `subprocess.Popen`-based multiprocess cold-open
with a READY/GO handshake across 4 independent OS processes × 5 trials (confirmed real
subprocess use, not threads dressed up); (c) concurrent same-key propose/commit proving
exactly one winning key and exactly one `True` commit, cross-checked via a fresh instance;
(d) `test_initialization_failures`'s 3×4×2 = 24-case matrix individually forcing each of
connect/PRAGMA/schema failure, covering retry-then-succeed, exhaustion-with-identity-checked-
exception, non-retryable-immediate, and wrong-type-immediate, with exact timing and cleanup
assertions on every path; (e) per-thread `close()` isolation proven via a real
`execute("SELECT 1")` on a survivor connection, reopen-after-close proven via `is not old`,
and an unused thread's `close()` proven to never call `sqlite3.connect` via a
`pytest.fail`-on-call monkeypatch (a real interception check, not "no exception raised");
(f) `tests/test_a0_persistent_state.py`'s hard-kill CASE 1/2/3 + idempotency + race tests
(real `Popen.kill()`) pass unmodified, plus 105 additional tests passed across six other
DecisionLedger-consuming test files run together.

**F. Repro script cleanup rigor — PASS.** Diff confirms workers close their own connections
in `finally`, cleanup/deletion errors are raised (not swallowed), every timed `.join()` is
followed by an `is_alive()` check, and `shutil.rmtree` no longer uses `ignore_errors=True`.
Live re-run: `CLAIM 1: 15/15 trials clean`, `CLAIM 2: NOT REPRODUCED` (cross-thread use now
succeeds) — matches the commit's claimed results exactly.

**G. Ran the actual code — PASS.** `tests/test_decision_ledger_concurrency.py` +
`tests/test_a0_persistent_state.py`: 36 passed in 4.34s. Repro script: clean re-run matching
claims. Six other DecisionLedger-consuming test files: 105 passed in 17.94s. No Windows
sandbox permission error hit this run (reviewer's own normal, unsandboxed environment).

## Director's independent spot-verification

Before accepting this verdict, the Director independently re-ran, rather than trusting the
review report alone:

- `python -m pytest tests/test_decision_ledger_concurrency.py tests/test_a0_persistent_state.py -q`
  → `36 passed in 4.55s` — matches Fablefy's reported count exactly.
- Direct source read of `core/decision_ledger.py:130-146` confirming, byte-for-byte: six
  attempts (`range(6)`), the narrow `isinstance(exc, sqlite3.OperationalError)` +
  "locked"/"busy" substring gate, `attempt == 5` excluded from the sleep path, and the exact
  `0.05 * (2 ** attempt) + random.random() * 0.02` backoff formula — matching both Council's
  Section 7 spec and Fablefy's report.

## Recommendation

**PASS.** F-014 may be marked `FIXED`. The implementation matches Council's Section 7
specification exactly on every numbered point; the six-part validation suite is substantive
(not cosmetic) on all axes; the reviewer independently reproduced every claimed result and
additionally devised and ran one adversarial check of its own outside the existing suite,
finding no defect. No corrections required before closure — this is a clean PASS, unlike
T1-B-fix's inert-fix FAIL or the multiple correction rounds F-014's own G0 document required.
