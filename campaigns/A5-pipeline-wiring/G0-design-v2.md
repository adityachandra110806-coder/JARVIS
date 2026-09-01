# A5 Pipeline Wiring — G0 Design, v2

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review.md`'s three named gaps against
`G0-design.md` -- not a rewrite. Everything in `G0-design.md` not
addressed below is unchanged and remains in force. Matches this
repository's own `campaigns/A5-campaign-identity/G0-design-v2.md`
precedent for how a design responds to review findings: `G0-design.md`
is preserved unmodified as the historical record, not edited in place.

## 1. Gap 3 closed — `WITHHELD`'s planner-outcome status

`G0-design.md` §3.3 is superseded by `G1-review.md`'s adjudication,
adopted here as the design's position:

**`WITHHELD` is not a `PLANNER OUTCOME`.** It is a fourth, pre-
`PLANNER-OUTCOME` procedural state, symmetric to `UNAUTHORIZED` and
`STOPPED` in `G0-design.md`'s own §3.2 table -- all three share the
identical gating fact (`A5_CONTRACT.md` §11: stage 4 is reached "only
when ELIGIBILITY... resolves to Eligible"), and severity (stop vs.
continue) does not change whether stage 4 is reached. Recorded via
`RECORD` only, independently required regardless of vocabulary status
since §28 requires evidence for "why the autonomous loop continued."

Option (b) (`NO_ACTION_WARRANTED`) is rejected: §9 defines
`NO_ACTION_WARRANTED` as "the event is recognized **and evaluated**,"
while `WITHHELD` is exactly the case where evaluation could not
conclude -- labeling it `NO_ACTION_WARRANTED` would misstate what
happened, which §8/§20 forbid (`INFERRED STATE` treated as `FACT`;
`UNKNOWN` must remain `UNKNOWN`).

`G0-design.md`'s §3.2 table's `WITHHELD` row is amended to read:
**"no outcome — fourth pre-PLANNER-OUTCOME procedural state, `RECORD`
only"**, matching the `UNAUTHORIZED`/`STOPPED` rows' structure exactly.

## 2. Gap 1 dispositioned — the coordinator-bypass concurrency race

`G1-review.md` reproduced a real double-authorization race: a
continuous loop calling `run_planning_cycle()` directly (per
`G0-design.md` §2's recommendation) has no visibility into, and no
synchronization with, a concurrent external `/route`-triggered
`run_coordinator_cycle()` call on the same `objective_id` — because
bypassing `coordinator.py` also bypasses the only synchronization
primitive (its occupancy CAS) either path has access to.

**This gap is not resolved in this addendum.** Inventing a fix here —
a shared lease, reusing `coordinator.py`'s occupancy CAS for a
structurally different continuous-loop purpose, or a new synchronization
primitive — is design work beyond a narrow addendum's proper scope, and
risks exactly the kind of unreviewed, hastily-bolted-on mechanism this
repository's own discipline exists to prevent.

**Disposition: named as an explicit, blocking dependency for §6**
(`G0-design.md`'s own deferred "OBSERVE RESULT / continuous-cycle
driver" increment), using the identical pattern `G0-design.md` §4
already established for the `RECOVER` leg's dependency on Decision D.
`G0-design.md` §2's recommendation (call `run_planning_cycle()` directly,
not through `coordinator.py`) is **not withdrawn** — it remains the
better-reasoned default absent a synchronization fix, since
`coordinator.py`'s occupancy semantics genuinely don't fit a continuous
loop's repeated re-evaluation as-is (per `G0-design.md` §2's original
reasoning, unchanged). What changes is that this design no longer
implies the recommendation is consequence-free: §6's future design work
must resolve this race — via an explicit shared-synchronization
mechanism, a documented operational invariant excluding concurrent
external `/route` invocations for continuously-looped objectives, or an
explicitly Council-accepted bounded risk — before continuous-loop
EXECUTE mechanics are specified. `G0-design.md` §7's "Rejected
alternatives" entry for routing through `coordinator.py` is downgraded
from "rejected" to "deferred, pending §6's synchronization disposition"
-- it may yet prove to be the right answer once §6 is designed, and this
addendum does not foreclose it.

## 3. Gap 2 closed — ESCALATE audit-record differentiation

`G1-review.md` found `run_planning_cycle()`'s actual persisted
`a2-audit:*` payload (`core/planner.py`'s `_audit()` closure) contains
only A2's raw `ValidationOutcome.value` — no mechanism distinguishes
"A5's judgment, informed by A2's signal" from "A2's outcome relabeled,"
despite `G0-design.md`'s prose claiming the distinction is preserved.

**Resolution: the differentiation is produced by the (not-yet-built)
PLANNER OUTCOME layer itself, as a separate, new audit record — not by
modifying `core/planner.py`'s existing `_audit()` payload shape.**
`core/planner.py` is a frozen file; this design does not propose
touching it. Instead: when the PLANNER OUTCOME layer observes
`ValidationOutcome.ESCALATE` and its own judgment concludes the
condition does not fit A5's closed event model, it writes its **own**
new record (via whatever `RECORD` mechanism the continuous-loop
increment ultimately specifies — e.g. `AuditLog` or a `DecisionLedger`
entry under a distinct A5-owned key prefix, not yet chosen here) stating
explicitly that this is A5's own `ESCALATE_UNDEFINED` determination,
citing A2's `a2-audit:{planning_id}` decision_key as the evidence that
informed it, rather than duplicating or overwriting A2's own unchanged
record. This satisfies §10's requirement because the new record's
existence and content are unambiguously A5's own act, layered on top of
A2's untouched audit trail rather than replacing or reinterpreting it.
Nothing about this requires modifying `core/planner.py`, `core/a5_gate.py`,
or `core/coordinator.py`.

**Deliberately not specified here**: the exact record schema/key
convention. That belongs to whichever increment actually implements the
PLANNER OUTCOME layer's own `RECORD` mechanism (not yet designed --
`G0-design.md` §6), since it depends on choices that document will make
about how A5's own audit trail is structured generally. This addendum
only establishes the *principle* (separate record, not a modified A2
payload) and the *reason* (frozen-file boundary + §10's non-relabeling
requirement) — sufficient to close the gap G1 found without prematurely
over-specifying work outside this addendum's own narrow scope.

## 4. What this addendum does not do

Does not modify `core/a5_gate.py`, `core/coordinator.py`,
`core/planner.py`, or any other production file — verified. Does not
resolve Gap 1's underlying race — explicitly defers it to §6 with a
named disposition requirement, not silently. Does not fully specify
Gap 2's eventual record schema — only its governing principle. Does not
authorize implementation of anything in `G0-design.md` or this addendum.
Requires no further independent review of its own to take effect as the
design's current position (`G1-review.md`'s findings are what license
these three closures — this addendum applies them, it does not
introduce new unreviewed claims), but any subsequent design increment
building on §6/§7 above (the concurrency disposition, the ESCALATE
record schema) will require its own G1-equivalent review when produced.

## 5. Updated unresolved-questions list (supersedes `G0-design.md` §8)

1. ~~`WITHHELD`'s planner-outcome status~~ — **closed**, §1 above.
2. Whether `coordinator.py` should eventually be extended to serve the
   continuous loop's AUTHORITY step — **now directly tied to** Gap 1's
   §6 synchronization disposition, not independent of it as
   `G0-design.md` §8 item 2 originally framed it.
3. The `PROPOSE_ACTION -> RECOVER` leg — unchanged, contingent on
   Decision D's own G0 (see `campaigns/A4-recovery-admission-persistence/`).
4. `OBSERVE RESULT` and continuous-cycle mechanics (§6) — unchanged,
   next increment; now carries two named blocking dependencies
   (concurrency synchronization, from Gap 1; the ESCALATE record schema,
   from Gap 2) rather than zero.
