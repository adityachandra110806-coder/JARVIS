# A4 RecoveryAuthorizer/BlastRadius Persistence — G1 Review, v4

**Reviewing: `G0-design-v4.md` §4's Gap B mitigation (reject-on-skew,
anchored to a self-reported high-water mark).**
**Status: FAIL.**

Performed by a fresh, independent model instance with no memory of any
authoring session. Built a real, faithful implementation of the
mitigation exactly as specified in `G0-design-v4.md` §4 — a real Python
class, subclassing the real, unmodified `core.recovery_authorization
.RecoveryAuthorizer`, persisting its high-water mark via the real,
unmodified `core.campaign_state.CampaignStateStore` — in a scratch
location entirely outside the repository. Two variants were built:
LITERAL (the pseudocode exactly as written, no retry on the high-water-
mark write) and HARDENED (the same write wrapped in this campaign's own
established CAS-retry discipline), to separate "a wording gap fixable by
careful engineering" from "a conceptual flaw no implementation can fix."
Nothing in the tracked repository tree was modified.

## Claim verification

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Closes the specific demonstrated +7200s single-jump Gap B attack | CONFIRMED | 100/100 trials, both variants: rejected 100/100, real-time caller correctly `REQUIRES_APPROVAL` 100/100 |
| 2 | High-water mark reusable via same `CampaignStateStore.transition()` pattern | CONFIRMED, but pseudocode's write shape has a gap | Single row/key works structurally; the pseudocode's read/compute/write is three separate store round-trips, not one atomic operation |
| 3 | Sub-tolerance skew "narrowed... not eliminated" | CONFIRMED single-shot; **FALSE for a decomposed/ratcheted attacker** | Single-shot 100s skew vs. 120s tolerance: 0 flips across 5 window sizes, 100-300 trials each. A 109-hop ratchet (each hop ≤100s, never rejected) fully reproduced the original attack |
| 4 | Backward skew is conservative-direction, lower urgency | **REFUTED** | 50/50 trials at backward_skew=1800s/elapsed=1900s, and 50/50 at skew=3000s/elapsed=3100s, produced wrongful `AUTO_APPROVED` for a still-valid-recovery-blocked service. Controls (small skew, tiny elapsed time) correctly stayed `REQUIRES_APPROVAL` |
| 5 | (Implicit) the check represents genuine clock skew | **REFUTED — the check's premise is wrong** | Single-threaded, zero-skew, same clock function, ordinary 3/5/15/30-minute real gaps between two genuine recovery attempts → all rejected as "clock skew" with zero actual skew present. Only a 1-minute gap succeeded |

## Attacks executed

| Attack | Result | Evidence |
|---|---|---|
| (a) Exact `G1-review-v3.md` Gap B repro against the mitigation | PASS — closes the demonstrated attack | 100/100 trials, both variants |
| (b) Near-boundary concurrent writers, real threads | PASS — no problem under natural contention | 80/80 trials × 2 variants, 0 spurious rejections, 0 lost events |
| (c) Forced TOCTOU on the high-water-mark write | FAIL in LITERAL, closed in HARDENED | LITERAL: 40/40 trials — persisted high-water mark regresses below the true observed max. HARDENED (same CAS-retry discipline already used elsewhere in this campaign): 0/40 regressions |
| (d) Exception propagation through real `mission_runner.py` control flow | 3 of 4 real call sites safe; the 4th (most common) crashes uncaught | `claim_exception`→BLOCKED, `claim_not_run`→BLOCKED, `intent_audit_exception`→ESCALATED all safe. `post_dispatch_finally` (`mission_runner.py:1310-1334`, runs on every attempted recovery) → uncaught, matching Gap E's already-identified crash class. `route_entrypoint.py:344-363` catches only `SystemHalted`/`InvalidId` |
| (e) Sub-tolerance skew, single-shot and cumulative | Single-shot harmless; ratchet fully reproduces the attack | 109 hops, 0 rejected, effective clock walked 11,002s ahead of true time, final real-time verdict: wrongful `AUTO_APPROVED` |
| (f) Backward skew | Wrongful `AUTO_APPROVED`, same hazard class as Gap A/B | 50/50 and 50/50 (two skew/elapsed combinations) |
| (g) Legitimate-gap rejection (not on the design's own candidate-attack list) | Reproducible, structural, unfixable by careful engineering | Gaps of 3/5/15/30 minutes, zero skew present, all rejected. Identical in LITERAL and HARDENED — a semantics problem, not a persistence-engineering bug |

## Findings

**F1 — Fatal conceptual flaw**: the check conflates "clock skew" with
"elapsed real time since the last recovery attempt." `last_seen` is a
self-referential high-water mark of caller-reported `now` values, not an
independent reference. This produces two severe, orthogonal
consequences: (i) it rejects legitimate, zero-skew recoveries after any
ordinary quiet period longer than the tolerance — given the module's own
documented blast-radius defaults (4 recoveries/hour, i.e. routine
spacing well above a 2-minute tolerance), this is not an edge case, it
is the common case; (ii) it can be walked arbitrarily far forward via
small legitimate-looking hops, fully defeating the defense.

**F2 — Combined with attack (d), F1(i) is a crash bug on the hot path,
not merely an availability bug.** Because rejection fires routinely, not
rarely, and the one call site where it propagates uncaught is hit on
every single attempted recovery, this mitigation converts routine
operation into routine dispatch-subprocess crashes — a materially worse
operational failure mode than the hazard it exists to close.

**F3 — Real TOCTOU exactly where the design's own §5 named it as a
candidate attack.** Fixable by the CAS-retry discipline already
established elsewhere in this campaign (confirmed: 0/40 once applied) —
unlike F1, this one is an engineering gap, not a conceptual one.

**F4 — Backward-skew disclosure is factually wrong**, in the same shape
as the original Gap B disclosure `G1-review-v3.md` already found false.
This is the third time in this campaign a design's own "this doesn't
happen" claim has been refuted by direct testing.

**F5 — Sub-tolerance skew's severity is understated by omission, not by
an incorrect claim**: single-shot behavior is as described, but
decomposition was never considered, so the stated residual risk
significantly understates what a patient attacker or genuinely drifting
clock can achieve.

## Overall verdict

**FAIL.** Not "PASS WITH DISCLOSED GAPS": (1) the core defense is fully
defeated by simple decomposition, not merely incomplete at the edges;
(2) it introduces a new hazard triggered by normal, zero-anomaly
operation, failing this campaign's own first leg of the disclose-vs-fix
test it was built to satisfy for Gap B itself; (3) one of its two
explicit "not addressed, lower urgency" disclosures is empirically
false, not merely optimistic.

**Recommendation**: do not revise this mechanism — replace its anchor.
"Time since the highest value any writer has self-reported" is the
wrong signal for detecting clock skew, and no tolerance value threads
the needle between "doesn't break routine sparse operation" and
"catches meaningful skew." A workable mitigation needs a check (or, more
robustly, a construction) anchored to something not controlled by the
writer being checked — e.g., `CampaignStateStore`'s own internally
computed `time.time()` at write time, independent of any caller-
supplied clock — and should treat "no write happened recently" as
structurally distinct from "a write with an implausible timestamp
happened," rather than conflating the two as this mechanism does.
