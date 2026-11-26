# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, v3

**Reviewing: the leg's overall readiness (`G0-design.md` through `G0-design-v3.md`),
commissioned as an independent "same treatment" re-verification of a prior
session's own readiness-assessment claim that this leg was mature enough
for Council to consider authorizing implementation.**
**Status: Gap A fix CONFIRMED SOLID. Gap B disposition REFUTED — the
disclosed text is factually wrong. Gap E CONFIRMED, sharper failure mode
identified. One new, previously undisclosed hazard found.**

Performed by a fresh, independent model instance with no memory of any
authoring session. Did not trust the prior campaign's own G1/G1-v2
self-reported findings or a prior session's readiness assessment. Since
`authorize()`'s persistence override has never been implemented in
production, built a real, faithful implementation of the design as
described in `G0-design-v2.md` §1 (a real `PersistentRecoveryAuthorizer`
subclass, scratch location outside the repository, subclassing the real,
unmodified `core.recovery_authorization.RecoveryAuthorizer` and using the
real, unmodified `core.campaign_state.CampaignStateStore`) and
adversarially attacked it directly. Nothing in the tracked repository was
modified.

## Part 1 — Structural claims

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | No persistence path exists for `RecoveryAuthorizer._events` today | CONFIRMED | `core/recovery_authorization.py` — plain in-memory `Deque`, no store reference |
| 2 | `bootstrap.py:55-63` constructs a bare `RecoveryAuthorizer(...)`, no persistence | CONFIRMED | Read directly |
| 3 | `route_entrypoint.py` builds a fresh `Runtime()` per step, not per mission | CONFIRMED | `run_one_step()`, `core/route_entrypoint.py:283-284` |
| 4 | Two real production `authorize()` call sites (`mission_runner.py:899`, `:1104`) | CONFIRMED | Read directly; the `:1104` recheck exists because blast-radius state can change during a real, potentially hours-long approval wait |
| 5 | One real `record_recovery()` call site (`mission_runner.py:1414`) | CONFIRMED | Inside `_close_recovery`, called from a `finally` block and three pre-dispatch exception handlers |
| 6 | Design requires no change to `core/recovery_authorization.py`, `core/mission_runner.py`, `core/route_entrypoint.py`, `infrastructure/guards.py` | CONFIRMED, structurally | Verified by constructing the design as a pure subclass; `infrastructure/guards.py` has zero references to `RecoveryAuthorizer`/`CampaignStateStore` |
| 7 | Design requires no change to `core/bootstrap.py` | **Needs precise reading** | `G0-design.md` §2.3 itself already names `bootstrap.py:55-63`'s construction line as something that would need to change at actual G2 time. The "verified unchanged" language in later documents is accurate only as a present-tense, design-phase statement — not a claim that implementation will never touch it. Not a defect in the design docs, which are explicit about this; worth stating precisely so it isn't over-read. |

## Part 2 — Gap A (the safety-relevant fix): CONFIRMED SOLID

Reproduced `mission_runner.py:899` → `_ask_approval()` wait → `:1104` recheck end-to-end, real threads, each simulated "process" its own `CampaignStateStore` connection to a shared SQLite file, OLD (un-overridden `authorize()`) vs. NEW (fresh-read override, per `G0-design-v2.md` §1):

| Axis | Variant | Initial AUTO_APPROVED | Recheck AUTO_APPROVED (bug) | Recheck REQUIRES_APPROVAL (correct) |
|---|---|---|---|---|
| WIDTH | OLD | 50/50 | **50/50** | 0/50 |
| WIDTH | NEW | 50/50 | 0/50 | **50/50** |
| TOTAL | OLD | 50/50 | **50/50** | 0/50 |
| TOTAL | NEW | 50/50 | 0/50 | **50/50** |

100/100 bug reproduction on OLD, 100/100 correct fix on NEW, both axes,
both real call sites — exceeds `G1-review-v2.md`'s own trial count.

**"Optimize away the redundant first read" risk** (named in `G1-review-v2.md`
Attack 7): a variant skipping the fresh read only on the very first call
after construction reproduced the bug 20/20 times. Confirmed real.

**Sequential single-process consistency**: 20 interleaved `authorize()`+
`record_recovery()` calls in one process — final in-memory count matched
on-disk count exactly (20/20). No double-count, no loss.

**Torn-read / crash-stress endurance** (three independent runs, real
concurrent readers/writers, separate `CampaignStateStore` connections per
thread): **66,252 total `authorize()` calls, 0 errors, 0 invariant
violations** (persisted event count never exceeded successful
`record_recovery()` calls) — exceeds `G1-review-v2.md`'s "~30,000+" claim.

**Gap A's fix genuinely holds under independent re-testing at higher
evidence volume than the original review used.**

## Part 3 — Gap E: CONFIRMED, sharper failure mode than previously stated

A/B test, 3 writers × 8 trials = 24 writer-runs/arm, 24 concurrent
`authorize()` readers in the "readers" arm:

| `max_retries` | writers-only exhausted | writers+readers exhausted |
|---|---|---|
| 4 | 0/24 | **11/24** (45.8%) |
| 15 | 0/24 | 0/24 |

Directionally confirms `G1-review-v2.md`'s claimed 0/18→5/18 (27.8%); this
harness's own parameters produced a larger effect (more aggressive reader
count). A "generously bounded" retry (15 vs. 4) eliminated the effect at
this contention level — but the Part 2 endurance runs still showed a
small nonzero per-call exhaustion rate (1/623, 5/937, 8/949 ≈
0.16%–0.84%) even at `max_retries=25` under sustained multi-second heavy
contention. **`G0-design-v3.md`'s "generous bound" guidance mitigates but
does not provably eliminate Gap E under sustained load** — no concrete
bound is specified anywhere in the campaign; this remains `G0-design-v3.md`
§3 item 3's own named open question.

**Conservative-direction claim re-traced directly through
`mission_runner.py`, not trusted from prior prose**: `_close_recovery()`'s
`record_recovery()` call sits inside a `finally` block
(`mission_runner.py:1310-1334`) that runs *after*
`state["dispatched"] = True` is set (line 1301). `run_step()`'s outer
handler (815-855) checks `state["dispatched"]` first (line 824) and
**re-raises** rather than converting to `BLOCKED` when true. Traced
further than the prior review: `route_entrypoint.py`'s `main()`
(354-365) catches only `SystemHalted` and `InvalidId` — an exception from
this path would **crash the entire dispatch subprocess uncaught**, with
none of the five documented exit codes and no JSON on stdout. Still
conservative in the narrow sense that no unauthorized action is granted
(bookkeeping is lost, not authorization) — but this is a genuine
availability/observability degradation for whatever orchestrates the
subprocess (`/route`), stated precisely rather than left as "could
propagate."

## Part 4 — Gap B: DISPOSITION REFUTED (the significant finding)

`G0-design-v2.md` §2 disposes of Gap B (clock-skew eviction) as accepted,
disclosed residual risk, on the explicit written basis that it "can only
make the blast-radius window undercount recent recoveries... never
fabricate authorization... **cannot make an already-exhausted window
appear available**, since a `record_recovery()` write only ever adds a
real event, never removes one except via legitimate trimming."

This claim was tested directly, going one step further than
`G1-review.md`'s original Attack 7 (which showed eviction occurs, but
never tested its effect on an authorization verdict).

**Setup**: two real-time writers genuinely exhaust `WIDTH=2`
(`svc-a`, `svc-b`). A real-time ground-truth `authorize()` call for a
third, distinct service (`svc-y`) correctly returns `REQUIRES_APPROVAL`
(sanity-checked every trial). A third writer, clock skewed +7200s,
performs its own `record_recovery()` for an unrelated service (`svc-x`).
Root cause, confirmed by direct trace of the real, unmodified
`RecoveryAuthorizer._trim()`/`authorize()` logic: this writer's own
`record_recovery()` call runs `self._trim(now)` using **its own skewed
clock** — `cutoff = skewed_now - window_seconds`, which sits roughly
3600s in the *future* relative to real time. Every genuinely real-time
event in the deque is `< cutoff` under this skewed evaluation, so all of
them are evicted, and the skewed writer's own (far-future-timestamped)
event is appended in their place. A subsequent **real-time** reader's own
`_trim()` call does not evict that future-dated event (a real cutoff is
never greater than a future timestamp), so it survives indefinitely and
occupies the window alone.

**Result**: a fourth, real-time caller re-asking about `svc-y`:
**20/20 trials returned `AUTO_APPROVED`**, where genuine, unskewed ground
truth was `REQUIRES_APPROVAL`.

This is the same *class* of hazard as Gap A — a silent `AUTO_APPROVED`
where the true state demands human approval — triggered by clock
disagreement instead of approval-wait timing. **The specific disclosure
text is false as written**: "narrowing, never widening, the effective
enforcement window" and "cannot make an already-exhausted window appear
available" do not describe what the mechanism actually does. Neither
`G1-review.md` (tested only that eviction occurs) nor `G1-review-v2.md`
(scoped only to re-testing Gap A) caught this.

## Part 5 — New finding, not previously disclosed: `CampaignStateStore` cold-start race

Many threads racing to open a brand-new (never-before-opened)
`CampaignStateStore(db)` connection: **1/90** raised uncaught
`sqlite3.OperationalError: database is locked` inside
`CampaignStateStore.__init__`'s `PRAGMA journal_mode=WAL` call
(`core/campaign_state.py:115`). Warm (already-WAL) reopens: 0/90. This is
a property of the reused `CampaignStateStore` primitive itself — the same
class of bug §6's `IdempotencyLedger` had before this session's own
cold-open hardening — relevant here because `PersistentRecoveryAuthorizer
.load()` would construct a fresh `CampaignStateStore` connection on every
single step-dispatch process, per `bootstrap.py`'s existing per-step
construction pattern. Narrow (bounded to true concurrent-first-ever-open)
but real, and undisclosed anywhere in this campaign's five prior
documents.

## Overall verdict

**Not a clean PASS.** Gap A's fix is genuinely solid — this review's own
evidence exceeds the prior round's volume and finds no crack in it. Gap E
reproduces directionally, with one detail sharpened (the process crashes
uncaught, not merely "could propagate"). **Gap B's disposition does not
hold up**: the specific safety claim used to justify disclose-not-fix
treatment is empirically false, confirmed by direct mechanism trace, not
merely by outcome. This directly undercuts the "READY WITH DISCLOSED
GAPS" characterization this leg was previously given, since that
characterization rested in part on trusting Gap B's stated severity.

**Recommendation**: this leg is not ready for Council to authorize G2
implementation as currently documented. A revision is needed to: (1)
correct Gap B's disposition text to its true severity and let Council
explicitly re-decide its treatment against this campaign's own stated
bar (conservative-direction-only + anomaly-triggered required together
for disclose-not-fix; Gap B now fails the first leg of that test); (2)
disclose the `CampaignStateStore` cold-start hazard; (3) either specify a
concrete retry/backoff bound for Gap E or accept the residual sustained-
load failure rate explicitly, with real numbers attached.
