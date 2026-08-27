# A5 Campaign-Identity — Decision Record

**Disclosure, stated once here and applying to every entry below:** the
operating prompt for this campaign specifies a "ChatGPT Council" as the
adjudicating authority for material architectural decisions. No such
tool exists in this environment. Every decision below was made
directly by the executing agent (Claude), using the evidentiary
standard established throughout the prior design work (empirical
probes against real code + architectural tracing), never by a
fabricated external council. Where the record below says "decision:",
that is Claude's decision, not a council's.

---

## D1 — ABA prevention mechanism

**Decision needed**: how to prevent resource_key reuse from enabling
cross-incarnation contamination (a hazard previously demonstrated
empirically: a stale worker's captured generation coinciding with a
freshly-recreated row's generation=0 after delete+recreate).

**Alternatives considered**:
- (a) Document "don't reuse keys" as a convention only.
- (b) Add an epoch/nonce column, incremented externally, never reused
  even across deletion.
- (c) Forbid deletion entirely, enforced by a DB-level trigger.

**Decision**: (c). Rejected (a) because a documentation-only rule was
already proven insufficient — the earlier round's adversarial probe
reproduced the contamination exactly because nothing enforced it.
Rejected (b) as unnecessarily complex given (c) fully closes the hazard
with no new column and no external sequence to manage.

**Evidence**: empirically verified via scratch probe — `DELETE`
attempts against the hardened schema fail with `IntegrityError`; the
exact ABA trace that previously succeeded no longer has a precondition
to exploit. See `G0-design.md` §5, `G1-review.md` for re-verification.

---

## D2 — FSM legality enforcement placement

**Decision needed**: where the "transition is only legal from a
specific predecessor state" check lives.

**Alternatives considered**:
- (a) A separate check-then-act pre-check before calling `transition()`.
- (b) Folded into the same atomic `UPDATE ... WHERE` statement as the
  generation/terminal checks.

**Decision**: (b), mandatorily — (a) reintroduces exactly the
TOCTOU class of race this whole campaign exists to close.

**Self-correction recorded honestly**: the first implementation of (b)
dropped the pre-existing unconditional `state != 'terminal'` guard when
adding the predecessor check, reasoning incorrectly that the
predecessor check subsumed it. It does not — a caller supplying
`required_current_state="terminal"` against a genuinely terminal row
would have succeeded, resurrecting it. This was caught by the probe's
own test, not assumed safe. Corrected by keeping both guards
unconditionally present in the same statement. See `G0-design.md` §6.2.

---

## D3 — Payload fidelity on recovery

**Decision needed**: whether recovery may reconstruct the
`DecisionLedger` payload from current inputs, or must replay the exact
persisted INTENT payload.

**Decision**: must replay the exact persisted payload, verbatim, as a
**mandatory, non-negotiable rule**, not an implementation preference.

**Evidence**: empirically verified — a deliberately broken recovery
variant that recomputed the payload produced two independent,
both-COMMITTED `DecisionLedger` rows for one logical campaign
(`decision_key` differs because `payload_hash` differs,
`core/decision_ledger.py:99-100`). The correct (read-from-INTENT)
variant produced zero duplicates across 400+ crash-injection trials.

---

## D4 — Scope boundary: authentication is explicitly out of scope

**Decision needed**: whether this primitive should attempt to close
the "anyone who can read a resource's generation can also transition
it" gap (no caller-identity check exists).

**Decision**: out of scope for this primitive. No authenticated
identity primitive exists anywhere in this repository today
(`core/autonomy.py`, `core/audit_log.py` both use unauthenticated free
text) — inventing one here would be a much larger, separate campaign,
and doing so silently, without naming the gap, would be worse than
leaving it disclosed. This primitive solves atomicity and durability;
it does not and cannot solve authentication.

**Consequence for future work**: any contract-level treatment of
campaign identity (a future, separately-authorized `A5_CONTRACT.md`
revision) must state this limitation explicitly, matching the pattern
`A5_CONTRACT.md` already uses for other disclosed residual limitations
(e.g. §20's RecoveryGuard exception, §23's recovery-admission-
persistence gap).

---

## D5 — Pause before G2 (implementation)

**Decision needed**: whether to proceed autonomously into G2
(implementing and committing new production infrastructure) and G3
(self-adjudicated adversarial review of that implementation).

**Decision**: pause and surface for explicit human awareness before
G2, rather than proceed on the closed autonomous loop as literally
instructed.

**Rationale**: `A5_CONTRACT.md` §32 states "No agent may certify its
own safety." A G2→G3 loop executed and adjudicated entirely by the same
agent, with no independent reviewer (the "ChatGPT Council" that was
meant to provide one does not exist, per this document's opening
disclosure), directly conflicts with that already-adopted principle for
a safety-kernel repository. G0/G1 (design + adversarial design review)
do not carry this same risk — no code is shipped — and were completed
autonomously as instructed. This is recorded as a decision, not
silently acted on, per this campaign's own "never fabricate... gate
completion" standard: proceeding to a self-certified "G3 PASS" without
disclosing this conflict would itself be a form of manufactured
completion.
