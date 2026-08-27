# G0 — Campaign-Identity Architectural Design

Status: **DESIGN COMPLETE** (pending G1 adversarial review)

## 0. Provenance note

This is the first artifact-backed, committed design document for this
capability. It consolidates architectural work done in prior
conversational sessions, but per this campaign's own rule
("conversation is not evidence"), nothing here is accepted merely
because a prior conversation asserted it — every load-bearing claim
below was re-derived from, or re-verified against, the actual
repository at the checkpoint recorded in `CAMPAIGN-STATUS.md`
(`HEAD=4a2dacd`), and the mechanically-checkable claims were re-run as
fresh executable probes as part of G1 (see `G1-review.md`).

## 1. Scope

A durable primitive providing **atomic mutable state with
compare-and-set (CAS) semantics**, keyed by a caller-owned resource
identity, sufficient to support:

- A5 campaign lifecycle (a campaign's own ACTIVE/TERMINAL-style state,
  scoped by `campaign_id`), and
- A4's pre-existing, already-named `RecoveryGuard` durable-counter gap
  (`A5_CONTRACT.md` §23) — as a secondary beneficiary of the same
  underlying mechanism, not a forced merge.

This document specifies the **primitive** and the **campaign
registration recovery protocol** built on it (INTENT → DecisionLedger →
CONFIRMED). It does not specify A5's full contract-level campaign
lifecycle vocabulary (that remains a separate, not-yet-authorized
`A5_CONTRACT.md` revision) and does not implement RecoveryGuard
wiring (a separate, A4-scoped decision).

## 2. Non-Goals

- Does **not** modify `core/decision_ledger.py`.
- Does **not** modify `core/objective_selector.py` or any A1 claim
  semantics.
- Does **not** modify `A5_CONTRACT.md`.
- Does **not** modify any frozen A0–A4 component.
- Does **not** provide authenticated/cryptographic authorization
  identity — no such primitive exists anywhere in this repository
  today (`core/autonomy.py`'s `by: str`, `core/audit_log.py`'s
  `actor` field are both unauthenticated free text), and this design
  does not attempt to invent one. This is a disclosed, standing
  limitation, not a defect specific to this design.
- Does **not** solve canonicalization of an external "authorization
  request identity" into a `resource_key` — that remains caller
  responsibility, exactly as `DecisionLedger`'s own `decision_id` is
  caller-owned by its own docstring's admission.

## 3. Identity Model

- `resource_key` — a caller-supplied, opaque `TEXT PRIMARY KEY`. The
  primitive is namespace-agnostic; callers are expected to prefix
  (`campaign:{campaign_id}`, `recovery:{service}`) to avoid collision,
  exactly as `DecisionLedger`'s own `decision_id` prefixing convention
  (`a1-claim:`, `a5-campaign:`) already works today with no
  primitive-level enforcement.
- **A resource_key, once created, exists forever.** No `DELETE`
  operation is exposed by this primitive's API, and none is permitted
  against its table by any caller — enforced mechanically (§6), not
  merely documented. A logically "new" campaign after an old one goes
  terminal MUST use a different `resource_key`; reusing an old,
  terminal key returns the existing terminal row (a no-op), never a
  fresh registration.
- `generation` — a monotonically increasing `INTEGER`, starting at 0,
  incremented by exactly 1 on every successful transition, never reset
  for the lifetime of a `resource_key` (which is forever, per the
  point above). This is the CAS version number.

## 4. State Model

State is caller-defined (the primitive is state-value-agnostic), but
the design assumes, and the recovery protocol in §8 requires, at
minimum a three-state shape per resource: an initial/in-progress state,
a confirmed/steady state, and a `terminal` dead-end state. For the
campaign-registration protocol specifically:

```
registering  →  registered  →  active  →  ...  →  terminal
     ↓                                              ↑
     └──────────────── (operator-only, explicit) ───┘
```

`terminal` is a hard dead end: **no transition may ever leave
`terminal`, unconditionally, regardless of what predecessor state a
caller claims** (§6.2). `registering → terminal` is an explicitly
permitted, operator-only edge for abandoning a permanently-stuck
registration (§9.5) — not automatic, not timeout-triggered.

## 5. Storage Model

One new SQLite table, own file, own connection, `isolation_level=None`
+ `PRAGMA journal_mode=WAL` — identical connection configuration to
`core/decision_ledger.py`, `core/idempotency.py`, and
`infrastructure/guards.py`'s `RecoveryReservationStore`, all already
proven crash-safe in this repository.

```sql
CREATE TABLE resource_state (
    resource_key   TEXT PRIMARY KEY,
    state          TEXT NOT NULL,
    state_payload  TEXT,
    generation     INTEGER NOT NULL,
    updated_at     REAL NOT NULL
);

CREATE TRIGGER forbid_delete
BEFORE DELETE ON resource_state
BEGIN
    SELECT RAISE(ABORT, 'resource_state rows are never deleted (ABA prevention)');
END;
```

The `forbid_delete` trigger is the mechanical enforcement of §3's "no
reuse after terminal" rule — a database-level guarantee, not a Python
convention, matching this repository's stated preference for
OS/DB-enforced controls over advisory-only ones.

## 6. Transaction / CAS Model

Two atomic operations, each a single SQL statement (no explicit
multi-statement transaction, matching every existing durable-write
module in this repository):

### 6.1 `create(resource_key, initial_state, payload)`

```sql
INSERT INTO resource_state (resource_key, state, state_payload, generation, updated_at)
VALUES (?, ?, ?, 0, ?)
ON CONFLICT(resource_key) DO NOTHING
RETURNING generation
```

Idempotent: a duplicate `create()` call for an existing key is a
harmless no-op (caller falls back to reading the existing row).

### 6.2 `transition(resource_key, expected_generation, required_current_state(s), new_state, new_payload)`

```sql
UPDATE resource_state
   SET state=?, state_payload=?, generation=generation+1, updated_at=?
 WHERE resource_key=?
   AND generation=?
   AND state != 'terminal'
   AND state = ?              -- or: AND state IN (?, ?, ...)
RETURNING generation
```

Three independent guards in **one** atomic statement:
1. `generation=?` — optimistic version CAS (rejects stale writers).
2. `state != 'terminal'` — **unconditional**, independent of whatever
   predecessor the caller claims (§9.2 records why this must not be
   folded into or replaced by guard 3).
3. `state = ? / IN (...)` — legal-predecessor enforcement, so an
   illegal state jump (e.g. `registering → active`, skipping
   confirmation) is rejected atomically, not by a separate pre-check.

### 6.3 `read(resource_key)`

Plain `SELECT`. **Never authoritative for a subsequent decision** —
only the atomic operations' own return values (`RETURNING` producing a
row, or not) are authoritative. This mirrors `core/idempotency.py`'s
own documented lesson about its `resume_action()` method verbatim.

## 7. Concurrency Model

- Two callers racing the same `(resource_key, expected_generation)`
  transition: exactly one statement's `WHERE` clause matches; SQLite
  serializes writers under WAL/autocommit; the loser's statement
  affects 0 rows, `RETURNING` is empty. No Python-level locking is
  relied upon — this is SQLite-level atomicity, the same guarantee
  every other durable-write module in this repository already depends
  on.
- A caller must never treat a bare `read()` as license to proceed;
  only a `transition()`/`create()` call's own return value licenses
  the caller's next action.

## 8. Campaign-Registration Recovery Model (INTENT → DecisionLedger → CONFIRMED)

Registration (the durable, permanent fact "this campaign was
authorized") remains a `DecisionLedger` concern — `DecisionLedger
COMMITTED` is the sole authoritative fact that registration occurred.
`resource_state`'s own `registering`/`registered` values are **recovery
bookkeeping only**, never an independent authorization claim.

Sequence:
1. `create()` an INTENT row in `resource_state`, durably storing the
   **exact** payload that will be used for `DecisionLedger.propose()`.
2. `DecisionLedger.propose(decision_id, payload)` then `.commit(...)`.
3. Re-read `DecisionLedger` directly to confirm `COMMITTED`.
4. Only then, `transition()` the `resource_state` row from
   `registering` to `registered`, marking CONFIRMED.

**Recovery rule** (crash-safe from any of the four boundaries above,
and from any point within step 2 itself — before `propose()`, after
`propose()` but before `commit()`, after `commit()`): never trust the
`resource_state` row's own INTENT/CONFIRMED marker as truth about
whether `DecisionLedger` committed — **always re-derive that fact by
directly querying `DecisionLedger`** (`lookup()`), because
`DecisionLedger.propose()`/`.commit()` are both idempotent and safely
re-callable from any prior state (verified fact, §11).

**Mandatory, non-negotiable rule**: recovery MUST read
`decision_payload` from the durably-stored INTENT record verbatim and
pass it unmodified to `DecisionLedger.propose()`/`lookup()`. It must
never reconstruct, regenerate, or recompute this value from any other
source — `decision_key = decision_id + ":" + payload_hash(payload)`
(`core/decision_ledger.py:99-100`), so any divergence in the
reconstructed payload silently produces a second, orphaned decision
row rather than an error.

**Malformed-payload handling**: a `state_payload` that fails to parse
must raise a distinct, named exception (`UnrecoverableCampaignState`
or equivalent) — never propagate as a raw, uncaught JSON decode error
— and recovery must perform **no** write (no `propose()`, no
`commit()`, no `transition()`) once this fires. Requires manual
operator disposition.

## 9. Failure Model

1. **Crash at any of the 8 boundaries in §8's sequence** (before
   INTENT, after INTENT, after DL-lookup, after DL-propose, after
   DL-commit, after DL-recheck, before CONFIRMED, after CONFIRMED):
   recovery, re-run any number of times, from any point, converges to
   exactly one COMMITTED `DecisionLedger` registration and a correctly
   CONFIRMED `resource_state` row. (Verified, §11.)
2. **ABA / stale incarnation**: closed by §3/§5's delete-forbidding
   trigger — there is no way to obtain a "fresh" row at generation 0
   under a previously-used `resource_key`, so a stale worker's
   captured generation can never coincide with an unrelated
   incarnation's current generation.
3. **Terminal resurrection**: closed by §6.2's unconditional
   `state != 'terminal'` guard, independent of any claimed predecessor.
4. **Illegal FSM jump**: closed by §6.2's required-predecessor guard.
5. **Permanently-pending registration**: safety holds indefinitely (a
   `registering`-only row never authorizes — §10). Liveness is
   explicitly out of scope for this primitive (policy/monitoring
   concern, mirroring `RecoveryGuard`'s own policy/mechanism split);
   the only sanctioned resolution is an explicit, operator-driven
   `registering → terminal` transition — never automatic, never
   timeout-triggered by the primitive itself.
6. **Malformed/corrupt payload**: fails closed via a named exception,
   no side-effect write (§8).

## 10. Authorization / Consumer Model

External consumers (e.g. A5 lifecycle/objective-selection logic asking
"is this campaign authorized to proceed") must check **exactly**:
`resource_state.state == 'registered' AND
payload.phase == 'confirmed'` — nothing looser. During every
intermediate recovery state (INTENT+ABSENT, INTENT+PENDING,
INTENT+COMMITTED-but-not-yet-CONFIRMED, malformed INTENT), this check
must return `False`. (Verified, §11.)

**This primitive provides atomicity, not authentication.** Anyone able
to `read()` a resource's current generation can also win a
`transition()` call — nothing checks *who* is transitioning, only
*whether* the generation/predecessor match. This is a disclosed,
unclosed gap (consistent with, not a regression from, this
repository's existing unauthenticated-actor trust model) that any
future contract-level treatment of campaign identity must state
explicitly.

## 11. Test Requirements (satisfied empirically in `G1-review.md`)

- Same-generation concurrent race → exactly one winner.
- Stale-generation replay → rejected.
- Terminal resurrection (correct generation, wrong predecessor claim)
  → rejected.
- Stop-vs-resume race → exactly one side wins, never both, never
  neither.
- ABA / delete-then-recreate → delete itself rejected by trigger; no
  contamination path exists.
- Illegal FSM jump (`registering → active` without passing through
  `registered`) → rejected.
- Full 8-point crash matrix × repeated recovery × concurrent recovery
  (3 workers) × original-vs-recovery race → all converge correctly,
  zero invariant violations.
- Payload-fidelity: correct (read-from-INTENT) recovery produces no
  duplicate `DecisionLedger` rows; a deliberately broken
  (recompute-payload) variant does — demonstrating the mandatory rule
  in §8 is load-bearing, not cosmetic.
- Malformed payload → named exception, zero side-effect writes.
- Consumer-window check across every intermediate state → never a
  false positive.

## 12. Rejected Alternatives

- **Extend `DecisionLedger`'s schema/state machine** — rejected.
  Reverses its foundational, deliberately two-state
  (PENDING/COMMITTED), append-only-in-effect invariant. The prior,
  discarded A5 revision independently hit this exact wall for a
  different problem (`HANDOVER.md` §32.2: a mutable counter is
  "incompatible with the existing ledger primitives").
- **Repurpose `IdempotencyLedger`** — rejected. Schema hardcoded to
  `(mission_id, step_id, payload_hash)`; its lease is diagnostic-only
  for side-effecting steps, never a true renewable mutex, with no
  `renew_lease()`. Wrong shape for a long-lived, multi-cycle resource.
- **Shared cross-database transaction (`ATTACH DATABASE` or similar)
  between `resource_state` and `DecisionLedger`** — rejected in favor
  of the recovery-protocol approach in §8, specifically because
  `DecisionLedger`'s own constructor offers no shared-connection
  accessor and modifying it is out of scope (§2). The recovery
  protocol achieves the same safety property without needing shared
  transactional atomicity across two files.
- **Derive `campaign_id` via deterministic hash of a request key**
  (evaluated in a prior design round) — rejected: formatting drift in
  the input silently produces a different id with no error, and
  duplicate-delivery detection is strictly worse than a stored,
  idempotent mapping. This design instead treats `resource_key` as
  caller-supplied and stored, not derived.

## 13. Decisions Requiring Adjudication

See `DECISIONS.md` — every material decision above (delete-trigger
enforcement mechanism, unconditional-terminal-guard placement,
payload-fidelity as a mandatory rather than advisory rule, scope
boundary excluding authentication) is recorded there with rationale
and, where a "council" was nominally called for by the operating
prompt but no such tool exists in this environment, an explicit note
that the decision was made directly, not by a fabricated external
adjudicator.

## 14. Unresolved Questions (carried forward, not silently closed)

1. Canonicalization policy for turning an external authorization
   request into a `resource_key` — still open, explicitly out of this
   primitive's scope (§2).
2. Whether `RecoveryGuard`'s counters should literally share this
   table/module or merely the same design pattern in a separate
   instance — recommended (separate instance, shared code/schema) but
   not decided as binding on A4, since A4 modification is out of this
   campaign's scope.
3. Bootstrap/database-file ownership (one shared file vs. one per
   subsystem) — recommended (separate files per subsystem,
   independently migratable) but not yet wired, since wiring is a G2
   concern requiring the human check-in this campaign paused for.
