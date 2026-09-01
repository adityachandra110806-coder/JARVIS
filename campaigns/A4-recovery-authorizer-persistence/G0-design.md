# A4 RecoveryAuthorizer/BlastRadius Persistence — G0 Design

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
The second, separately-scoped half of the recovery-admission persistence
gap `A5_CONTRACT.md` §23 names — explicitly deferred by
`campaigns/A4-recovery-admission-persistence/G0-design.md` §5 as "a
separate, second G0 design exercise, not bundled into" the `RecoveryGuard`
document (§0.1 there), and confirmed still fully open per `HANDOVER.md`
§41. Independent G1-equivalent adversarial review is required before any
implementation, matching every other design increment this session.

## 0. Grounding: what actually needs to persist

Direct inspection of `core/recovery_authorization.py` (full file read this
session): `RecoveryAuthorizer` is a plain, mutable `@dataclass`. Its only
state relevant to blast-radius enforcement is one field:
`_events: Deque[Tuple[float, str]]` — a rolling, self-trimming log of
`(timestamp, normalized_service_name)` pairs, appended to by
`record_recovery()` (line 189-194) and read by `authorize()`'s WIDTH/TOTAL
checks (lines 166-182) and `_trim()` (line 196-199, called at the top of
both `authorize()` and `record_recovery()`).

**The class's own docstring already names this exact task**: line 91,
`"""One per deployment. Persist \`_events\` alongside the guard state."""`
— this design implements that comment, not a newly invented requirement.

Confirmed (this session, prior turn): `core/bootstrap.py:55-63` constructs
`RecoveryAuthorizer(pre_authorized=..., radius=...)` with no persistence
path, unlike `KillSwitch`/`AutonomyDial`/`AuditLog` constructed in the same
`Runtime.__init__`. Confirmed (this session, prior turn): no
`to_dict()`/`from_dict()` or equivalent exists anywhere in the file.

## 1. Architectural difference from the `RecoveryGuard` leg — why this is not the same problem

`campaigns/A4-recovery-admission-persistence/`'s `RecoveryGuard` design
(v2) closed a **counter-mutation** race: concurrent writers could each
overwrite the other's *replacement* value for the same field (a stale
snapshot clobbering a fresher one). `_events` is structurally different:
`record_recovery()` never overwrites or replaces an existing entry — it
only **appends** a new one, and the window `_trim()`s old ones off the
front. This changes what "concurrent writers" can go wrong in: not
"whose value wins," but "does every append survive," which is the append-
safety property `core.campaign_state.CampaignStateStore`'s existing CAS
primitive was independently reviewed for (zero defects across four rounds,
per `campaigns/A5-campaign-identity/FINAL-REPORT.md`) — but only if the
consumer's own retry logic re-reads and re-appends on conflict, rather than
re-submitting a stale full-list snapshot. This is the same discipline
`G0-design-v2.md`'s `PersistentRecoveryGuard` established for the sibling
problem, applied here to a different mutation shape (append, not
replace-in-place).

## 2. Design

### 2.1 Persistence mechanism: reuse, unchanged pattern

Same primitive as the `RecoveryGuard` leg, for the same reason (this
repository's established "reuse `CampaignStateStore`, don't reinvent"
discipline): one `CampaignStateStore` row per deployment, key
`"recovery-authorizer-events"` (no per-service key needed — `_events` is
already one shared rolling window across all services, per
`BlastRadius.max_total_recoveries_per_window`'s own cross-service
semantics), payload `{"events": [[timestamp, service], ...]}`.

### 2.2 New subclass, not a modification to `core/recovery_authorization.py`

`PersistentRecoveryAuthorizer(RecoveryAuthorizer)`, defined entirely in a
new consumer module (e.g. `core/recovery_authorizer_persistence.py`) —
`core/recovery_authorization.py` remains unmodified.

- **Construction** (a classmethod, e.g. `load(cs, pre_authorized, radius, clock)`,
  not overriding `__init__` directly, to avoid fighting the dataclass-
  generated constructor): reads the current `CampaignStateStore` row (if
  any) and seeds `_events` from its `"events"` list; if no row exists,
  starts with an empty deque, identical to today's default construction —
  matching the `RecoveryGuard` design's own established
  behavior-preservation requirement for first-ever use.
- **`record_recovery(self, service)` override**: calls
  `super().record_recovery(service)` against **freshly-read** persisted
  state (not the possibly-stale in-memory `_events`) — read the current
  row, deserialize into a scratch deque, apply the real, unmodified
  `record_recovery()`/`_trim()` append-and-trim logic from that fresh
  base, then CAS-write the result. On a CAS conflict, re-read and re-apply
  from scratch — never retry by re-submitting the stale attempt. Bounded
  retry; raises on exhaustion (fail-closed, matching the `RecoveryGuard`
  leg's own established precedent, not a new policy invented here).
  After a successful write, also updates `self._events` in place so the
  same in-process object's subsequent `authorize()` calls see the append
  immediately, without a second store round-trip.
- **`authorize(self, service)`**: **not overridden**. It remains exactly
  `RecoveryAuthorizer.authorize()`, unmodified, operating on whatever
  `_events` currently holds in memory — which is correct because (a) at
  construction, `_events` was freshly loaded from the shared store, and
  (b) within the same process, every `record_recovery()` call (the only
  mutator) keeps `_events` current via the override above. No
  cross-process re-read is needed inside `authorize()` itself, given the
  one-shot-per-process production model (§3 below) — `authorize()` is
  read-only and never needs its own persistence interaction.

### 2.3 Wiring points (frozen-file touches — named, not designed further here)

- `core/bootstrap.py:55-63` — `Runtime.__init__`'s `RecoveryAuthorizer(...)`
  construction would need to become
  `PersistentRecoveryAuthorizer.load(cs, pre_authorized=..., radius=...)`,
  requiring a `CampaignStateStore` instance to exist by that point in
  `Runtime.__init__` — the same instance the `RecoveryGuard` leg's own
  wiring (`G0-design-v2.md` §1.3) already needs constructed there, so this
  is one shared construction serving both persistence needs, not a second,
  separate one.

No other frozen file requires a touch: `record_recovery()` is already
called via `self.rt.recovery.record_recovery(service)`
(`core/mission_runner.py:1414`, confirmed in the prior design turn) —
since `PersistentRecoveryAuthorizer` is a `RecoveryAuthorizer` (subclass),
this call site needs no change at all.

## 3. Why the one-shot-per-process model matters here specifically

`core/route_entrypoint.py` constructs a fresh `Runtime` (and therefore,
today, a fresh empty `RecoveryAuthorizer`) on every single invocation —
this was already established as the driving reason the `RecoveryGuard` leg
needed persistence, and it applies with equal or greater force here: an
in-memory-only blast-radius window means **every single mission-step
process currently has zero knowledge of any other process's recent
recoveries**, so the WIDTH/TOTAL limits `authorize()` enforces
(`radius.max_distinct_services_per_window`,
`radius.max_total_recoveries_per_window`) are, as things stand, only ever
checked against a window of size **at most one** — the current process's
own single recovery attempt, if any. §0's grounding docstring
("Persist `_events` alongside the guard state") was written with this
exact failure in mind.

## 4. Failure-mode check

- **First-ever invocation** (no persisted row): identical to today's
  default `RecoveryAuthorizer()` construction — behavior-preserving by
  construction, matching the `RecoveryGuard` leg's own precedent.
- **Persisted row corrupted**: `CampaignStateStore.read()` already raises
  `UnrecoverableCampaignState` rather than silently defaulting (verified
  directly this session, prior turn) — inherited for free, no new error
  handling designed or needed.
- **Concurrent `record_recovery()` calls, different services, different
  processes**: closed by the read-fresh-append-CAS-write-retry pattern in
  §2.2 — matches the exact discipline `G1-review.md` (RecoveryGuard leg)
  demonstrated is necessary and sufficient, applied here to an append
  rather than a field-replace.
- **Window trimming under concurrency**: `_trim()`'s cutoff is computed
  from `self.clock()` at call time and is naturally idempotent to reapply
  against any freshly-read state — reapplying trim after a fresh read
  produces the same result regardless of how many times or in what order
  concurrent writers' trims interleave, since trimming is a pure function
  of `(events, now)`, not a stateful counter.

## 5. Rejected alternatives

- **Per-service event logs** (mirroring the `RecoveryGuard` leg's
  per-service keying). Rejected: `_events` is already a single, shared,
  cross-service rolling window by design (`BlastRadius`'s WIDTH/TOTAL axes
  are inherently cross-service aggregates) — splitting it per-service
  would change the enforced semantics, not just the storage shape.
- **Re-reading persisted state inside every `authorize()` call.**
  Rejected as unnecessary given the one-shot-per-process model (§3) — the
  construction-time load plus in-process `record_recovery()` updates
  already keep `_events` correctly current for every `authorize()` call
  within that process's single lifetime; adding a read on every
  `authorize()` call would add store I/O with no correctness benefit here.
- **A new bespoke schema.** Rejected per this repository's consistent
  `CampaignStateStore`-reuse precedent, same reasoning as the
  `RecoveryGuard` leg.

## 6. What this design explicitly does not do

Does not modify `core/recovery_authorization.py`, `core/bootstrap.py`,
`core/mission_runner.py`, or `core/route_entrypoint.py` — verified
unchanged. Does not touch the `RecoveryGuard`/`PersistentRecoveryGuard`
design at all — the two are independent consumers of the same reused
primitive, not coupled to each other, though `bootstrap.py`'s eventual
wiring would construct one shared `CampaignStateStore` instance for both
(§2.3). Does not authorize implementation. Requires its own independent
G1-equivalent review before any G2 work, matching every prior increment.

## 7. Unresolved questions carried forward

1. Whether the shared `CampaignStateStore` instance §2.3 references should
   be the *same* instance the `RecoveryGuard` leg's own wiring needs, or a
   separate one — named as a coordination point between the two designs,
   not resolved here.
2. Whether `PERMANENT_DENY` or `pre_authorized` should themselves ever be
   persisted/audited beyond `configs/services.yaml`'s existing
   ScopeGuard-protected file — out of scope; this design concerns only the
   `_events` rolling window `A5_CONTRACT.md` §23 names.
