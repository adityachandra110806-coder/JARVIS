# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design, v2

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A narrow revision closing `G1-review.md`'s four named gaps against
`G0-design.md` — not a rewrite. Everything in `G0-design.md` not addressed
below is unchanged. `G0-design.md` is preserved unmodified as the
historical record, matching this session's established precedent.

## 1. Gap A closed — `authorize()` is now overridden with a fresh read

**This gap is treated as a required fix, not a disclosable residual
risk**, unlike Gap B below. The distinction matters and is stated
explicitly: Gap A silently defeats an *existing, already-built* safety
recheck (`mission_runner.py:1104`'s `fresh_authorization` call) under
**routine operation** — a normal human-approval wait, not an
infrastructure anomaly. Accepting it as disclosed risk would mean
knowingly shipping a persistence layer that reopens a gap the surrounding
system already closed. That is a materially different judgment than
accepting a residual risk requiring an operational anomaly to trigger
(matching this session's own established distinction between F4's
accepted risk and the standard a defeat of an active safety check must
meet).

**Revised design**: `G0-design.md` §2.2's `authorize()` is no longer
left un-overridden. `PersistentRecoveryAuthorizer` adds:

- `authorize(self, service)`: before computing, refreshes `self._events`
  from a fresh `CampaignStateStore` read (deserializing the current
  persisted `"events"` list into the in-memory deque, discarding
  whatever the in-memory copy held), then calls
  `super().authorize(service)` — the real, unmodified `RecoveryAuthorizer.authorize()`
  logic — against that freshly-loaded state. This is a read-only
  refresh; no CAS/write-conflict handling is needed for it, since reads
  require no coordination (only `record_recovery()`'s writes do, per
  `G0-design.md` §2.2, unchanged).

This closes Gap A directly: every `authorize()` call, including the
`mission_runner.py:1104` post-approval recheck, now sees genuinely
current, cross-process state — the exact property that recheck was built
to depend on.

**Cost, disclosed rather than hidden**: this adds one store read to every
`authorize()` call, including the first one immediately after
construction-time loading (where it is technically redundant, since
construction already loaded fresh state). Not a correctness concern —
named for completeness, since a future implementer might otherwise be
tempted to "optimize away" the seemingly-redundant first read, which
would reintroduce Gap A for any code path that constructs a
`PersistentRecoveryAuthorizer` and calls `authorize()` immediately without
an intervening `record_recovery()` elsewhere -- a case the immediate-first-call
argument for redundancy does not obviously cover for *other* concurrent
processes that may have already mutated shared state between this
process's construction and its first `authorize()` call.

## 2. Gap B dispositioned — clock-skew eviction accepted as disclosed residual risk

**This gap is treated as disclosable, unlike Gap A**, for reasons stated
explicitly: triggering it requires actual writer clock disagreement (an
infrastructure anomaly — NTP failure, a suspended/resumed VM, a
misconfigured host clock, or a deliberately skewed `clock=` in a
non-standard deployment), not a condition any routine operation produces.
Its effect is also narrower and in the conservative direction: a skewed
writer's own write can evict another writer's genuine recent event from
the shared window, which can only make the blast-radius window
**undercount** recent recoveries (window looks emptier than it should) —
never the reverse (it cannot fabricate recoveries that didn't happen, and
cannot make an *already-exhausted* window appear available, since a
`record_recovery()` write only ever adds a real event, never removes one
except via legitimate trimming). This is the same class of conservative-direction
argument that supported accepting F4 (`HANDOVER.md` §34.4/§35.2) — named
explicitly here as the basis for the same disposition, not asserted by
analogy alone.

**Not fixed in this revision.** Requiring all writers to share exactly
one clock source is not enforceable across independently-deployed
processes without new architecture disproportionate to the risk; using
`CampaignStateStore`'s `generation` field as a trim-ordering substitute
was considered and rejected, since `generation` carries no elapsed-time
information `_trim()`'s window semantics require (matching this
repository's own established caution, per `A5_gate.py`'s own docstring,
against treating `generation` as anything other than an optimistic-
concurrency counter).

**Disclosure requirement for any future implementation of this design**:
must explicitly state, wherever this mechanism's operational
characteristics are documented, that blast-radius window accuracy assumes
reasonably-synchronized clocks across all writers, and that a skewed
writer can cause other writers' recent events to be evicted early —
narrowing, never widening, the effective enforcement window.

## 3. Gap C closed — corrected framing

`G0-design.md` §1's claim that the append-only nature of `_events` makes
the required safety property "different... and, the design implies,
simpler" is corrected: **the safety property required is identical** to
the sibling `RecoveryGuard` design's replace-in-place case — a naive
append implementation is exactly as vulnerable to silent lost updates,
independently confirmed by `G1-review.md`'s Attack 3. What differs is only
the *shape* of the correct fix (append-and-retry vs. replace-and-retry),
not its necessity or rigor. `G0-design.md` §2.2's actual specified
mechanism was already correct under this stricter reading; only §1's
surrounding prose is amended.

## 4. Gap D closed — citations added

`G0-design.md` §0/§2 are amended to cite `authorize()`'s two real
production call sites directly: `core/mission_runner.py:899` (the initial
check) and `core/mission_runner.py:1104` (`fresh_authorization`, the
post-approval-wait recheck this revision's §1 fix directly protects).

## 5. What this addendum does not do

Does not modify `core/recovery_authorization.py`, `core/bootstrap.py`,
`core/mission_runner.py`, or `core/route_entrypoint.py` — verified
unchanged. Does not authorize implementation of anything in either
document. The revised §1 `authorize()` override is new since
`G1-review.md`'s own pass and has not itself been adversarially tested —
named explicitly, matching this session's established practice (the
sibling `RecoveryGuard` addendum made the identical disclosure about its
own new subclass logic) — and requires its own G1-equivalent review
before any G2 implementation.

## 6. Updated unresolved-questions list

1. ~~Gap A (`authorize()` fresh-read)~~ — **closed**, §1 (subject to its
   own new logic requiring a fresh G1 pass, per §5).
2. ~~Gap B (clock skew)~~ — **dispositioned as accepted, disclosed
   residual risk**, §2, not fixed.
3. ~~Gap C (misleading framing)~~ — **closed**, §3.
4. ~~Gap D (citations)~~ — **closed**, §4.
5. Carried forward from `G0-design.md` §7: the shared-`CampaignStateStore`-instance
   coordination question with the `RecoveryGuard` leg's own wiring —
   unchanged, still open.
