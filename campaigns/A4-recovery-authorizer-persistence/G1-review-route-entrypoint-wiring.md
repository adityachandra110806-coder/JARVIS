# G1 Review — `G0-design-route-entrypoint-wiring.md` (v1)

**Verdict: FAIL.**

Independent review, fresh instance, no recommendation supplied to the
reviewer (matching this campaign's established commissioning
practice). Reviewed against the actual current contents of every
referenced source file, not against the design document's own claims
or line-number citations.

Reproduced in full below, exactly as returned by the reviewer.

---

## Verdict: **FAIL**

The design's central technical claim — that wiring `PersistentRecoveryAuthorizer` into `route_entrypoint.py` requires zero changes to `core/mission_runner.py` and has "no interaction" with the already-shipped `PersistentRecoveryGuard`/`ClaimReconciled` wiring — is **false**, and the falsity is safety-relevant: it can silently replace a propagating `SystemHalted` (kill-switch trip) with `RecordRecoveryRetryExhausted`, and it retroactively breaks the already-implemented, Council-reviewed guarantee that `ClaimReconciled` propagates cleanly to `main()`. Both are consequences of ordinary Python `finally`-block exception-replacement semantics acting on **existing, unmodified** code in `core/mission_runner.py` that the design never traces closely enough to notice. This is not a quantified, disclosable residual risk like Gap E — it's an unnoticed defect that the design's own stated scope boundary (§2: must not modify `core/mission_runner.py`) makes structurally difficult to fix without violating that same boundary.

---

## Finding 1 (safety-relevant) — `RecordRecoveryRetryExhausted` can silently replace a propagating `SystemHalted`

`core/mission_runner.py:1283-1334` (`_gated_step`'s dispatch region):

```python
1283:        try:
1285:            try:
1286:                result = self._dispatch(step)
1288:            except SystemHalted:
1295:                raise                      # re-raises, propagating
1296:            except Exception as exc:
1298:            finally:
1301:                state["dispatched"] = True
1304:            if dispatch_error is None: ...
1310:        finally:
1324:            if service:
1327:                if dispatch_returned and guard is not None:
1328:                    try:
1329:                        recovered = self._probe_recovered(service)
1330:                    except BaseException as exc:
1331:                        probe_failure = exc
1332:                self._close_recovery(guard, service, recovered=recovered)
1333:                if probe_failure is not None:
1334:                    raise probe_failure
```

If `self._dispatch(step)` (line 1286) or the probe (`_probe_recovered`, line 1329, whose own docstring at `core/mission_runner.py:1395-1398` says "A probe that reports a halt is reporting a halt... re-raises") raises `SystemHalted`, that exception is *actively propagating* when the outer `finally` (1310) executes `self._close_recovery(...)` (1332). `_close_recovery` (`core/mission_runner.py:1402-1414`):

```python
1402:    def _close_recovery(self, guard, service, recovered):
1405:        try:
1406:            if guard is not None:
1407:                guard.end_attempt(recovered)
1408:        finally:
1409:            if service:
1414:                self.rt.recovery.record_recovery(service)
```

Today, `record_recovery()` (base `RecoveryAuthorizer.record_recovery`, `core/recovery_authorization.py:189-194`) never raises, so this is a no-op call that cannot interfere. **After this wiring**, `self.rt.recovery` is a `PersistentRecoveryAuthorizer`, and its `record_recovery()` (`core/persistent_recovery_authorizer.py:149-175`) can raise `RecordRecoveryRetryExhausted` after `MAX_RETRIES=48` CAS losses (line 173-175).

This is standard, verifiable Python semantics: a new exception raised inside a `finally` block while another exception is propagating **replaces** the original as what continues to propagate (the original becomes `__context__`, not the active exception). Concretely:

```python
try:
    try: raise ValueError("A")
    finally: raise TypeError("B")
except Exception as e:
    print(e)   # prints "B" -- ValueError is gone from the propagation chain
```

Consequence: `run_step()`'s handler (`core/mission_runner.py:815-818`, `except SystemHalted: raise`) never sees `SystemHalted` — because it's no longer the exception in flight. It falls instead into `except Exception as exc:` (line 823), and since `state["dispatched"]` is already `True` by then (set unconditionally at line 1301, before the outer finally runs), it re-raises `RecordRecoveryRetryExhausted` uncaught to `route_entrypoint.py`'s `main()`. There, the design's proposed handler catches it and returns **exit code 7** with `{"blast_radius_uncertain": True}` — not exit code 4 with `{"halted": True}`. The kill-switch-tripped signal this codebase treats as inviolable ("`SystemHalted` is never caught... a halt mid-mission stops the mission mid-mission," `core/mission_runner.py:47-51`) is silently misreported as a blast-radius bookkeeping problem.

This is not a purely theoretical race: Gap E's own disclosure (`core/persistent_recovery_authorizer.py:42-50`) reports retry exhaustion becoming measurable (14/360, ~3.9%) under only 12-thread concurrent `authorize()` contention — precisely the load regime a kill-switch trip (often triggered *because* something is going wrong under load) is likely to coincide with.

A second, related instance of the same class exists at `core/mission_runner.py:1217-1227` (the `ledger.claim()` failure path), where `_close_recovery` is also called from inside `except BaseException:`; if that claim exception is replaced by `RecordRecoveryRetryExhausted`, and `state["dispatched"]`/`state["intent_recorded"]` are both still `False` at that point, `run_step()`'s fail-closed handler (lines 823-849) will instead **convert** it into an ordinary `BLOCKED` `StepOutcome` — the exception never reaches `main()` at all, and the blast-radius-uncertain signal disappears entirely rather than merely being mislabeled.

The design's §4.4 claims the exception "propagates, uncaught, all the way to `main()`" and cites only the clean-propagation case. It never traces what happens when another exception is already unwinding through the same `finally`.

## Finding 2 (safety-relevant) — This also breaks the already-shipped `ClaimReconciled` propagation guarantee

`_close_recovery` first calls `guard.end_attempt(recovered)` (line 1407), which for a `PersistentRecoveryGuard` can raise `ClaimReconciled` (`infrastructure/persistent_guards.py:351-393`, e.g. lines 366-371 and 385-393). That call sits inside a `try:` whose `finally:` (line 1409-1414) calls `record_recovery()`. Exactly the same replacement mechanism applies: if `end_attempt()` raises `ClaimReconciled` and the `finally`'s `record_recovery()` call subsequently raises `RecordRecoveryRetryExhausted`, **`ClaimReconciled` is silently discarded** in favor of `RecordRecoveryRetryExhausted`.

This is significant because `ClaimReconciled` propagation through exactly this code path was independently designed, reviewed, and **already implemented** as `campaigns/A4-recovery-admission-persistence/G0-design-route-entrypoint-propagation.md` — a document this design was told to skim for context. That document's own analysis (lines 70-112) explicitly relies on the premise that `self.rt.recovery.record_recovery(service)` is "guaranteed by `_close_recovery()`'s own `try`/`finally`, **unaffected by anything this document proposes**" — true only because, at the time it was written, `record_recovery()` could not raise. This new design is precisely the change that invalidates that premise, and it does so for a mechanism that is already live in production code today (`core/route_entrypoint.py:163-167, 291-313, 417-433`, per `infrastructure/persistent_guards.py:51-64`'s note that this was "wired into the real CLI entrypoint... commit `bd89b06`").

The design's §5 states flatly: "None, by design... these are not mutually exclusive, and `main()` handles them as two independent `except` clauses." That is true only at the `main()` dispatch level. It is false at the `_close_recovery()` call level, which is exactly where the two legs' exceptions are structurally nested, one inside the other's `finally`. §5 is the section that should have caught this and did not.

**Combined effect of Findings 1 and 2**: the design's own §2 scope boundary ("must not modify `core/mission_runner.py`") and its own §4.4/§8 goal ("must be closed by this design... so the previously-unreachable exception surfaces through `route_entrypoint.py`'s documented contract instead of crashing it silently") are in direct tension, and the design does not notice the tension exists. A safe fix requires either modifying `_close_recovery()`/`_gated_step()` in `core/mission_runner.py` (e.g., capturing and prioritizing the original exception via `sys.exc_info()`, or wrapping the `record_recovery()` call so a new exception raised while one is already propagating is logged/suppressed rather than substituted) — which the design forbids itself from doing — or Council must formally accept this as a new, quantified residual risk analogous to Gap E, which the design does not propose and does not disclose.

## Finding 3 (correctness) — `build_recovery_authorizer()` reintroduces a race this exact codebase already fixed once

Design §4.2's code (`campaigns/A4-recovery-authorizer-persistence/G0-design-route-entrypoint-wiring.md:133-140`):

```python
state_path = os.path.join(rt.data, RECOVERY_AUTHORIZER_STATE_FILENAME)
cs = CampaignStateStore(state_path)
```

`CampaignStateStore.__init__` (`core/campaign_state.py:112-116`) is **not** deferred/lazy — it eagerly opens a SQLite connection, sets WAL mode, and runs `executescript(SCHEMA)` (a `CREATE TABLE IF NOT EXISTS` / `CREATE TRIGGER IF NOT EXISTS`) synchronously at construction:

```python
112:    def __init__(self, db_path: str = "jarvis_campaign_state.db"):
114:        self.conn = sqlite3.connect(db_path, isolation_level=None, timeout=30.0)
115:        self.conn.execute("PRAGMA journal_mode=WAL")
116:        self.conn.executescript(SCHEMA)
```

`infrastructure/persistent_guards.py:136-154` documents that concurrent first-time schema creation against a not-yet-existing db file has **already produced real `sqlite3.OperationalError('database is locked')` errors three separate times in this campaign** — including once "against this exact heartbeat mechanism" and, per its own text, once already "in the RecoveryAuthorizer leg's" own test suite — which is why `_open_campaign_state_with_retry()` exists as a bounded-retry wrapper around `CampaignStateStore` construction, used by every other production call site in that file (`__post_init__` at line 254, `use_campaign_state` at line 262).

`core/persistent_recovery_authorizer.py` has no equivalent retry helper, and the design's `build_recovery_authorizer()` does not add one — it calls `CampaignStateStore(state_path)` bare. If it raises `sqlite3.OperationalError`, that exception is not one of `main()`'s handled types (`SystemHalted`/`InvalidId`/`ClaimReconciled`/the design's own new `RecordRecoveryRetryExhausted` handler), and — because this call is placed before `MissionRunner` is even constructed, per §4.3's own placement — it produces exactly the failure mode §4.4 claims to be closing: an unhandled traceback and **zero JSON output**, a direct violation of this script's own documented "always prints JSON" contract (`core/route_entrypoint.py:96-99`).

This risk is compounded by the design's own §7 proposal of **unconditional** construction on every single-step process (see Finding 4) — more processes hitting first-open schema creation more often increases exposure to exactly the race this codebase has already been bitten by three times.

## Finding 4 (correctness) — §6 item 5's "no schema I/O until first read/create" claim is factually wrong

Design §6 item 5 (`...G0-design-route-entrypoint-wiring.md:240-245`) claims non-recovery steps pay only for "one `CampaignStateStore` construction, no schema I/O until first `read`/`create`." As shown in Finding 3, `CampaignStateStore.__init__` performs real schema I/O (`executescript`) unconditionally at construction — this claim is directly contradicted by `core/campaign_state.py:112-116`. This materially understates the cost the design's own §7 open question is trying to weigh, and the design does not correct or flag it.

## Finding 5 — recommendation on §7's open question (unconditional vs. lazy construction)

Given Findings 3 and 4, unconditional construction on every process (including every non-recovery step of every mission, forever) is **not** free the way the design suggests, and it increases exposure to a known, previously-triggered SQLite lock race with no retry protection. The design's own comparison point — `build_guard_provider()` (`core/route_entrypoint.py:291-313`) — is lazy specifically because it defers `PersistentRecoveryGuard` (and therefore `CampaignStateStore`) construction into a closure invoked only `if service:` (`core/mission_runner.py:994-996`). Recommendation: mirror that laziness. `rt.recovery` can remain the base `RecoveryAuthorizer` for non-recovery steps (never consulted per the existing `if service:` guards at `core/mission_runner.py:899, 1103`) and be swapped to `PersistentRecoveryAuthorizer` only inside a similar deferred path. The design's stated reason for not doing this — "no natural per-service laziness to exploit" — conflates per-*service* laziness with per-*step-type* laziness; the latter is available and unused.

## Item-by-item disposition

1. **Bootstrap reads before reassignment** — Confirmed true. `core/bootstrap.py` is 159 lines total; `self.recovery`/`rt.recovery` appears only at the import (line 23) and the single constructor assignment (line 55). `preflight()` (67-125) and `main()` (128-158) never touch it. Design's claim holds.

2. **Attribute-replacement soundness** — Mechanically sound. `Runtime` (`core/bootstrap.py:32`) is a plain mutable class with no `__slots__`, no frozen dataclass, no descriptor on `.recovery`. `MissionRunner.__init__` stores `self.rt = rt` (`core/mission_runner.py:617`) and reads `self.rt.recovery` dynamically at each call site, not a value captured once at construction — so reassigning `rt.recovery` before `MissionRunner(...)` is constructed (as the design places it) is correctly observed everywhere downstream. No subtlety found here.

3. **Exception-propagation claim (§4.4)** — **False as stated**, per Findings 1 and 2 above. The design verifies only the clean-propagation case and misses two concrete masking paths in existing, unmodified `core/mission_runner.py` code.

4. **Exit code 7 free / JSON shape conventions** — Confirmed free: `core/route_entrypoint.py` uses only 0, 2, 3, 4, 5, 6 today (module docstring 114-126, and `main()` 398-436). Proposed `{"error": ..., "blast_radius_uncertain": True}` shape matches the established per-exception-type pattern (`halted`, `reconciled` keys at lines 412, 429-432). This part is sound in isolation.

5. **"Zero modification" claim for the six named files** — **Does not hold in substance.** The literal diff to `core/mission_runner.py` is indeed zero, but Findings 1–2 show that *safe* operation requires either modifying `_close_recovery()`/`_gated_step()` there or formally accepting a new, unquantified masking risk. The design's "no modification needed" claim is only true for the trivial reading ("no lines changed"), not the substantive one ("no changes needed for this to work correctly").

6. **Reusing `pre_authorized`/`radius` instead of re-parsing env** — Adequate. These are the only two fields that affect `PersistentRecoveryAuthorizer`'s decision logic; `clock` is deliberately never consulted by its `authorize()`/`record_recovery()` (module docstring, Gap B, `core/persistent_recovery_authorizer.py:34-40, 132, 160`), so not threading it through is immaterial today. Minor: if `core/bootstrap.py` ever passes a custom `clock=` to the base `RecoveryAuthorizer`, `build_recovery_authorizer()` would silently drop it — currently a non-issue since `core/bootstrap.py:55-63` never sets one, but worth a one-line note in the design rather than an implicit assumption.

7. **Unconditional vs. lazy construction** — See Finding 5. Recommend lazy, deferred to `if service:`, contrary to the design's tentative leaning toward unconditional.

8. **Race/leak/crash-boundary review** — Findings 1–4 cover the significant ones. Additionally: neither `build_recovery_authorizer()` nor `PersistentRecoveryAuthorizer` itself exposes any `close()` for the `CampaignStateStore` connection it opens (`core/persistent_recovery_authorizer.py` has no `close` method at all), so nothing in `route_entrypoint.py`'s existing `finally: ledger.close()` (line 379-380) can symmetrically close it. This matches the sibling leg's own precedent (`PersistentRecoveryGuard` likewise never closes its `_cs`) and is acceptable given the one-process-per-step lifetime, but it does mean the design's own §6 testing item 2 (two `run_one_step()` calls in one test process) will accumulate un-closed SQLite connections within a single test run — minor, worth a note.

9. **Interaction with `PersistentRecoveryGuard`/`ClaimReconciled`** — **Real interaction found and not considered**, per Finding 2. This directly contradicts §5's "None, by design" claim.

10. **Other observations** —
    - The design self-corrects an import-source slip for `RecordRecoveryRetryExhausted` mid-document (§4.4, "correcting a slip in that sketch") — not a bug, but a signal the document was not fully proofread against its own code samples before review; worth extra scrutiny of the remaining code samples, which is what surfaced Findings 1–4.
    - `tests/test_persistent_recovery_authorizer.py` confirms `authorize()` never raises under real concurrent load (`test_real_concurrent_authorize_and_record_recovery_mixed_load`, line 267: `assert not errors`) — so the two `self.rt.recovery.authorize(service)` call sites (`core/mission_runner.py:899, 1104`) are not implicated in the masking analysis; only `record_recovery()` (called exclusively from `_close_recovery`) is.

## What would need to change before this design could pass

- A concrete resolution for Findings 1 and 2 — either a change to `core/mission_runner.py`'s `_close_recovery()` (contradicting §2's current scope) that preserves priority of an already-propagating exception over a new one raised while closing recovery accounting, or an explicit, quantified, Council-level risk acceptance (in the style of Gap E) that a kill-switch halt or a `ClaimReconciled` reconciliation can be masked by blast-radius CAS exhaustion under joint failure, with the design disclosing this rather than asserting "no interaction."
- Adoption of the established `_open_campaign_state_with_retry`-style bounded retry around `CampaignStateStore` construction (Finding 3), either added to `core/persistent_recovery_authorizer.py` or implemented locally in the new helper.
- Correction of the "no schema I/O until first read/create" claim (Finding 4) and a revisited answer to §7's own open question in light of it (Finding 5).

---

## Disposition

Per Council decision `JARVIS-A5-CAMPAIGN-CR-007-DEC-1` (2026-09-03):
a v2 design is authorized, in scope to modify `core/mission_runner.py`
to the minimal extent needed to preserve exception priority in
`_close_recovery()`/`_gated_step()`, alongside fixes for Findings 3-5.
The v2 design requires its own fresh independent review before any
implementation is authorized. This review's findings remain the
controlling record of why v1 failed; nothing in this document is
superseded by the v2 authorization except the "must not modify
`core/mission_runner.py`" scope boundary itself.
