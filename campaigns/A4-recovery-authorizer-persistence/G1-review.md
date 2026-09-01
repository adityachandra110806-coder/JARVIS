# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Independent Adversarial Review

**Status: PASS WITH DISCLOSED GAPS — needed revision before proceeding**
(four named gaps — closed or dispositioned by `G0-design-v2.md`; Gap A is
safety-relevant, not merely a data-loss edge case).

Reviewing: `G0-design.md`, against `core/recovery_authorization.py`,
`core/bootstrap.py`, `core/mission_runner.py`, `core/route_entrypoint.py`,
`core/campaign_state.py`. Performed by a fresh, independent model instance
with no memory of the session that authored `G0-design.md`, matching the
sibling `campaigns/A4-recovery-admission-persistence/G1-review.md`'s
methodology: a real scratch script built outside the repository,
implementing the design's proposed `PersistentRecoveryAuthorizer` against
the real, unmodified `RecoveryAuthorizer`/`CampaignStateStore`, with real
threaded races. Nothing in the tracked repository tree was modified.

## Claim verification

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Docstring line 91 states "Persist `_events` alongside the guard state" | CONFIRMED, exact line match | `core/recovery_authorization.py:91` |
| 2 | `record_recovery` (189-194) append-only; `_trim` (196-199) called at top of both `authorize()`/`record_recovery()` | CONFIRMED, exact line match | lines 129, 193 |
| 3 | WIDTH/TOTAL checks read `_events` directly (166-182) | CONFIRMED, exact line match | WIDTH 166-174, TOTAL 176-182 |
| 4 | `bootstrap.py:55-63` constructs with no persistence path | CONFIRMED, exact line match | -- |
| 5 | Append is "structurally different... simpler" than the sibling's replace-in-place race | **OVERSTATED** | naive append-based read-modify-write reproduces the identical lost-update class |
| 6 | `authorize()` needs no override/fresh read under the one-shot-per-process model | **REFUTED** | see Attack below |
| 7 | `_trim()` "pure function of `(events, now)`," safe to reapply "regardless of interleaving" | **OVERSTATED** | unstated clock-agreement assumption across writers |

## Attacks executed

| Attack | Result | Evidence |
|---|---|---|
| Append fidelity (3 recoveries, reload from fresh store) | PASS | `_events`/`.state()` identical before/after reload |
| First-invocation preservation | PASS | identical field-for-field to default construction |
| Race, naive append (read-once, append locally, blind CAS-retry-by-resubmitting) | **FAIL (hazard reproduced)** | one service's event silently vanished |
| Same race, design's actual §2.2-specified implementation (re-read, reapply real logic, CAS, retry-by-rereading) | PASS | both events survive |
| **Claim 6 attack**: process 1 mid-`_ask_approval()` wait; process 2 (separate connection) records a recovery exhausting WIDTH during the wait; process 1's un-overridden `authorize()` recheck (mirroring `mission_runner.py:1104`) vs. fresh-read ground truth | **FAIL -- refuted** | design's stale recheck: `auto_approved`; true persisted state: `requires_approval` |
| **Claim 7 attack**: writer with a skewed clock (+7200s) records an event moments after a normal-clock writer, same shared window | **FAIL -- refuted** | the normal-clock writer's event was permanently evicted |
| Control: same-clock trim/append race under CAS | PASS | confirms the failure above is specifically clock disagreement |
| Is `authorize()` called in production `mission_runner.py`? | Yes -- 2 call sites, uncited by the design | `mission_runner.py:899` (initial), `:1104` (`fresh_authorization`, post-approval recheck) |

## Findings

**Confirming the design:** claims 1-4 exact, zero citation drift. §2.2's
specified read-fresh/reapply/CAS/retry-by-rereading mechanism, as actually
written, correctly closes the naive-append lost-update hazard.

**Gap A -- safety-relevant, not cosmetic.** `mission_runner.py`'s own
comment states the `:1104` recheck exists specifically because "a
service's blast-radius/time-window state can change while a human is
thinking" during a real, potentially hours-long approval wait.
`route_entrypoint.py` builds a fresh `Runtime()` **per step**, not per
mission. The design's decision not to override `authorize()`, and its §5
rejection of a fresh-read alternative "given the one-shot-per-process
model," together silently defeat the one recheck built specifically to
catch this scenario: an already-exhausted blast radius can still read as
`AUTO_APPROVED` and dispatch unattended. Reproduced end to end, not
constructed hypothetically.

**Gap B -- clock-skew eviction.** "Pure function of `(events, now)`" is
true as stated, but each writer supplies its own `now`. A writer with a
skewed clock can permanently evict another writer's real-time-fresh event
from the shared persisted window on its own CAS-successful write.

**Gap C -- misleading framing, not an implementation defect.** The
append-vs-replace distinction does not make the required safety property
"simpler" -- a naive append implementation is exactly as vulnerable to
silent lost updates as the sibling's replace-in-place case. The design's
actual specified mechanism (§2.2) is correct regardless; only the
surrounding reasoning in §1 overstates the difference.

**Gap D -- citation gap.** `record_recovery()`'s one production call site
is cited; `authorize()`'s two call sites are not, despite claim 6 being an
architectural argument entirely about `authorize()`'s production behavior.

**Disconfirming finding (asked for, not found by the document):**
`authorize()` has two real production call sites -- unlike the sibling
review's `RecoveryGuard.observe()` finding, there is no parallel
"zero production caller" gap here.

## Overall verdict

**PASS WITH DISCLOSED GAPS -- Gap A serious enough to require revision
before the next governance step, not disclosure-and-proceed.** No
hard-stop condition (no frozen file modified, no invented default, no
silent policy fabrication) -- but §2.2's "authorize() not overridden"
decision is demonstrably wrong for the `mission_runner.py:1104` recheck
path specifically, and that path exists to prevent exactly the error this
design reintroduces. Addressed in `G0-design-v2.md`.
