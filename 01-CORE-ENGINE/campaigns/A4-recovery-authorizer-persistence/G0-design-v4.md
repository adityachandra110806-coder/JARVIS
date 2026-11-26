# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design, v4

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review-v3.md`'s finding that `G0-design-v2.md`
§2's Gap B disposition is factually wrong, not merely optimistic.
`G0-design.md` through `G0-design-v3.md` are preserved unmodified as the
historical record.

## 1. What `G1-review-v3.md` found, restated plainly

`G0-design-v2.md` §2 disposed of Gap B (clock-skew eviction) as accepted,
disclosed residual risk, on this specific written claim:

> "...never fabricate authorization... cannot make an already-exhausted
> window appear available, since a `record_recovery()` write only ever
> adds a real event, never removes one except via legitimate trimming."

An independent reviewer built a real `PersistentRecoveryAuthorizer`
against the real, unmodified `core.recovery_authorization.RecoveryAuthorizer`
and `core.campaign_state.CampaignStateStore`, and tested this specific
claim directly rather than accepting it from the design's own prose:
two real-time writers genuinely exhaust `WIDTH=2`; a third writer, clock
skewed +7200s, calls `record_recovery()` for an unrelated service. That
writer's own `_trim()` call — evaluated against its own skewed clock —
computes a cutoff roughly one window-width *in the future* relative to
real time, so every genuinely real-time event in the deque evicts as
"stale," and the skewed writer's own far-future-timestamped event
survives alone (a later real-time reader's own `_trim()` never evicts a
future-dated event, since a real cutoff is never greater than a future
timestamp). A fourth, real-time caller re-asking about a third, distinct
service received `AUTO_APPROVED` in **20/20 trials**, where genuine
ground truth was `REQUIRES_APPROVAL`.

**The claim is false as written.** Gap B can make an already-exhausted
window appear available. It is the same hazard class as Gap A — a silent
`AUTO_APPROVED` where the true state demands human approval — triggered
by clock disagreement instead of approval-wait timing.

## 2. Re-applying this campaign's own classification rule, not inventing a new one

`G0-design-v2.md` §2 (and, by the same reasoning, `HANDOVER.md`'s own
recorded distinction for this campaign) drew the disclose-vs-fix line as:
a finding qualifies for disclosure, not a required fix, only when it is
**both** (a) triggered by an operational anomaly, not routine operation,
**and** (b) conservative-direction-only — it can undercount or narrow
enforcement, never fabricate authorization. Gap A was fixed, not
disclosed, specifically because it failed condition (a): it defeated an
active safety recheck under *routine* operation. Gap B was disclosed,
not fixed, on the belief that it satisfied both (a) *and* (b).

`G1-review-v3.md` refutes (b) directly, with a reproduced mechanism, not
a hypothetical. Condition (a) still genuinely holds — clock skew is a
real operational anomaly, not routine behavior — but this campaign's own
stated rule requires *both* conditions, not either one, for disclose-not-
fix treatment. **By this campaign's own logic, applied to the corrected
facts, Gap B no longer qualifies for disclosure alone and belongs in the
same category Gap A was placed in.** This is not a new policy invented
here; it is the existing rule, correctly applied to evidence the design
did not have when it was first written.

## 3. Why this fix is harder than Gap A's, stated honestly

Gap A's fix (refresh from a fresh `CampaignStateStore` read before
computing) worked because the problem was staleness within a single,
trusted clock domain — the fix only needed a more recent read, not a
more trustworthy one. Gap B's problem is different in kind: it is a
**multi-writer clock-trust problem**, and this repository's current
architecture has no independent clock authority to validate against.
`CampaignStateStore` is embedded SQLite, in-process — its own internal
`time.time()` call (used for `updated_at`) runs on the *same* machine
clock as whatever `RecoveryAuthorizer` instance is calling it, so
comparing "the writer's clock" against "the store's clock" catches
nothing: a skewed process's clock skews both identically. There is no
NTP-validated, server-side, or otherwise independent timestamp source
anywhere in this repository's actual runtime today. A fix that silently
assumed one would be inventing infrastructure this design has no
authority to introduce.

This document does not pretend to solve distributed clock skew. It
proposes the smallest defensible mitigation available within the
repository's real constraints, states its limits precisely, and names
the residual risk that mitigation does not close — rather than either
inventing an unverified "complete" fix or leaving the false disclosure
text in place.

## 4. Proposed mitigation — bounded local sanity check, not a general solution

`PersistentRecoveryAuthorizer.record_recovery()` (the same override
point Gap A's fix already uses) is extended to reject, rather than
persist, a write whose supplied timestamp is implausibly far ahead of
that same instance's own most-recently-observed value:

```
def record_recovery(self, service, *, max_forward_skew_seconds=120.0):
    now = self.clock()
    last_seen = self._load_high_water_mark()  # from the persisted store
    if last_seen is not None and now > last_seen + max_forward_skew_seconds:
        raise ClockSkewRejected(
            f"record_recovery() timestamp {now} is {now - last_seen:.0f}s "
            f"ahead of the last durably observed value {last_seen}; refused "
            f"rather than risking a wide-window eviction. This is a real "
            f"clock-skew condition on this host and requires operator "
            f"attention, not a silent retry."
        )
    super().record_recovery(service)
    self._update_high_water_mark(max(now, last_seen or now))
```

`max_forward_skew_seconds` is deliberately much smaller than
`window_seconds` (default 3600s) — a tolerance of minutes, not hours,
catches the class of gross skew `G1-review-v3.md` demonstrated (+7200s)
without requiring machine-precision clock agreement across processes.
The high-water mark is persisted via the same atomic
`CampaignStateStore.transition()` write `record_recovery()`'s own
persistence already uses (per `G0-design-v2.md` §1's pattern) — no new
primitive, no new resource key, the identical CAS discipline this
campaign has used throughout.

**What this closes**: the specific, demonstrated attack — a writer whose
clock is off by hours relative to the rest of the deployment can no
longer silently evict the entire real-time window. Such a writer's
`record_recovery()` call fails closed (raises, is not silently
swallowed) instead of corrupting shared state.

**What this does NOT close, stated explicitly rather than implied
away**: a writer skewed by less than `max_forward_skew_seconds` can still
evict entries it should not, at reduced severity — the attack surface is
narrowed from "arbitrary skew" to "skew within the tolerance window,"
not eliminated. Choosing `max_forward_skew_seconds` is itself a
disclosed, undelegated tradeoff (tighter reduces residual risk further
but raises operational false-positive risk if legitimate clock drift
ever approaches the bound) — this document does not pick a final
production value, matching this campaign's own precedent of not
inventing unauthorized policy numbers (`A5_CONTRACT.md` §14).

**Also unresolved by this mitigation**: a *backward*-skewed writer (clock
behind, not ahead) is not addressed at all here — its own events would
sort earlier than real ones and could be evicted prematurely by a
later, correctly-clocked trim, which under-counts (conservative
direction, matching this campaign's existing bar) rather than
over-approves, so it is not classified as requiring the same urgency —
but this document names it rather than silently assuming symmetry with
the forward-skew case.

## 5. What this revision explicitly does not claim

**This fix is unverified.** It has not been adversarially tested, by
this document's own author or anyone else. Per this campaign's own
now-consistent practice — Gap A's own fix required a full independent
G1 pass before being trusted, and every "reuse an existing pattern"
claim in this campaign has hidden a real bug when actually tested — this
mitigation requires its own independent adversarial review before any
implementation is authorized. Candidate attacks for that review, named
here rather than left implicit: does the high-water-mark persistence
itself introduce a new race (e.g., two writers near the tolerance
boundary simultaneously)? Does rejecting a write correctly propagate as
a safe failure through `mission_runner.py`'s existing exception handling
(matching Gap E's own already-identified uncaught-exception path,
§43/§44 of `HANDOVER.md`), or does it introduce a new one? Does the
mitigation hold under the same real, threaded, multi-writer conditions
`G1-review-v3.md` used for its Gap A and Gap B tests?

## 6. Cold-start `CampaignStateStore` hazard — disclosed, not fixed here

`G1-review-v3.md` Part 5 found `CampaignStateStore.__init__()`'s
`PRAGMA journal_mode=WAL` call can raise an uncaught
`sqlite3.OperationalError: database is locked` under concurrent
first-ever-open (1/90 trials). This is the identical class of defect
this session's own §6 implementation found and fixed in
`IdempotencyLedger.__init__()` (bounded retry of the whole
open-and-initialize sequence — see `campaigns/A5-continuous-cycle/`
`G1-review-execution-ownership.md` and `IMPLEMENTATION-RECORD.md`).
The same fix shape would plausibly apply here, but `CampaignStateStore`
is a shared primitive used by every durable-state module in this
repository (`core/decision_ledger.py`, `core/eligibility_streak.py`,
`core/coordinator.py`, `core/continuous_cycle.py`, and this design),
not owned by this campaign — hardening it is out of this document's
scope and would need its own, separately authorized decision, not a
side effect of this addendum. Named here so Council has it, not fixed.

## 7. Gap E — unchanged disposition, one addition

`G1-review-v3.md` confirmed Gap E's conservative-direction framing but
sharpened it: the uncaught-exception path crashes the dispatch
subprocess entirely, not merely "could propagate." This does not change
Gap E's disclose-not-fix disposition (it remains anomaly-triggered —
sustained heavy contention — and conservative-direction — no
unauthorized action results, only lost bookkeeping and a crashed
subprocess an orchestrator must handle). `G0-design-v3.md`'s own named
open question (a concrete retry/backoff bound) remains open; this
document does not resolve it.

## 8. What this revision does not do

Does not modify `core/recovery_authorization.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, `infrastructure/guards.py`,
or `core/campaign_state.py` — verified unchanged. Does not implement
anything. Does not authorize implementation of anything in this
campaign. Does not resolve the cold-start hazard (§6 above). Does not
pick a production value for `max_forward_skew_seconds`. Requires its own
independent G1-equivalent review, specifically targeting §4's mitigation
and its own failure modes, before Council treats Gap B as closed.

## 9. Updated unresolved-questions list

1. ~~Gap A~~ — **fixed, independently re-confirmed twice** (`G1-review.md`,
   `G1-review-v2.md`, `G1-review-v3.md`).
2. ~~Gap B disposition~~ — **corrected here**, §1-§2; a mitigation is
   **proposed, not verified**, §4, and requires its own G1 pass before
   Council may treat it as closing the gap.
3. Gap E — **disclosed, unchanged**, §7; concrete retry/backoff bound
   remains an open implementation-time question.
4. `CampaignStateStore` cold-start race — **named, not fixed**, §6;
   out of this campaign's scope, a separate future decision.
5. Carried forward unchanged: `bootstrap.py`'s eventual construction-site
   change (§Part-1-item-7 of `G1-review-v3.md`, already named in
   `G0-design.md` §2.3, not a new finding); the RecoveryGuard leg's own
   still-outstanding first G1 pass (separate campaign,
   `campaigns/A4-recovery-admission-persistence/`); `observe()`/
   `consecutive_unhealthy`'s missing production writer (same sibling
   campaign, unrelated to this leg).
