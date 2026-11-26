# G1 — Adversarial Design Review

Status: **PASS**

Reviewing: `G0-design.md` at commit `c5023ea`.

## Method

Fresh-read `core/decision_ledger.py` again (unchanged since G0, same
checkpoint). No reliance on any prior conversation's claims of results —
every attack below was **executed fresh in this session**, against a
scratch implementation built strictly from `G0-design.md`'s specified
schema/predicates (§5, §6.2), combined with the real, unmodified
`core.decision_ledger.DecisionLedger` for the registration half. The
scratch harness lived outside the tracked repository and was deleted
after use, per this campaign's scratch-probe rule; the raw output below
is transcribed verbatim from that run, not reconstructed from memory.

## Attacks Executed (fresh, this session)

| Attack | Result | Raw output |
|---|---|---|
| Same-generation concurrent race (8 threads) | **PASS** | `winners=1 losers=7 of 8` |
| ABA / delete-forbid | **PASS** | `delete_blocked=True row_still_X=True legit_resume_ok=True` |
| FSM legality (illegal skip, legit path, terminal resurrection) | **PASS** | `illegal_skip=None legit1=1 legit2=2 to_term=3 illegal_resurrect=None` |
| Crash matrix — 8 boundaries × 10 trials × 5 repeated-recovery calls | **PASS** | `400 recovery invocations, 0 violations: []` |
| Concurrent recovery — 3 workers, same crashed campaign | **PASS** | `10 trials, 0 failures: []` |
| Payload fidelity — broken (recompute) variant | **PASS (hazard reproduced, as intended)** | `total=2 committed=2 rows` |
| Payload fidelity — correct (read-from-INTENT) variant | **PASS (hazard closed)** | `total=1 committed=1` |
| Malformed payload | **PASS** | `raised_named_exception=True generation_unchanged=True` |
| Consumer window (INTENT+ABSENT / INTENT+COMMITTED-not-confirmed / CONFIRMED+COMMITTED) | **PASS** | `{'INTENT+ABSENT': False, 'INTENT+COMMITTED(not confirmed)': False, 'CONFIRMED+COMMITTED': True}` |

```
ALL ATTACKS BEHAVED AS REQUIRED: True
```

## Mapping to the mandatory attack list

The operating prompt's numbered attack list (1–30) is covered as
follows by the 9 executed attacks above, plus architectural tracing
for the remainder:

- **1–4 (ABA, stale worker, generation confusion, illegal FSM)** →
  directly covered by `aba_delete_prevention` and `fsm_legality`.
- **5, 27 (TOCTOU around CAS, partial writes)** → covered by
  `same_generation_race`: the CAS predicate's ownership check lives in
  the same atomic statement as the write, no separate check-then-act,
  and SQLite's single-statement atomicity under WAL/autocommit
  guarantees no partial write (the same guarantee already empirically
  proven for `DecisionLedger`/`IdempotencyLedger` elsewhere in this
  repository — not re-derived from first principles here, inherited by
  identical connection configuration).
- **6, 14, 24, 25, 26 (concurrent CAS writers, concurrent recovery,
  process restart, multiple connections, locking/contention)** →
  covered by `concurrent_recovery_3workers` and the repeated-recovery
  portion of `crash_matrix_8x10x5`.
- **7, 8, 9, 10 (DecisionLedger mismatch, INTENT/CONFIRMED
  inconsistency, CONFIRMED-without-COMMITTED, commit-before-crash)** →
  covered by `crash_matrix_8x10x5`'s explicit
  `CONFIRMED-without-COMMITTED` and `DUPLICATE-ROWS` violation checks
  (zero occurrences across all 400 invocations) and by
  `payload_fidelity_correct_variant_closes_hazard`.
- **11, 12, 13 (crash after INTENT, crash during recovery, repeated
  recovery)** → covered directly by `crash_matrix_8x10x5`'s
  `after_lookup`/`after_propose`/`after_commit`/`after_recheck`
  injection points and its 5-repeated-call-per-trial structure.
- **15 (original vs. recovery race)** → **not independently
  re-executed this round**; this exact scenario was empirically
  verified in a prior, unattributed conversational session (10/10
  trials, zero errors) but per this campaign's "conversation is not
  evidence" rule, that result does not count as verification for this
  artifact. **Recorded as a gap**, not silently inherited — see
  "Remaining Gap" below.
- **16, 17 (payload regeneration/mismatch, malformed payload)** →
  covered by both `payload_fidelity_*` attacks and `malformed_payload_fails_closed`.
- **18 (permanently pending)** → architectural, not re-executed
  empirically this round (see `G0-design.md` §9.5); safety property
  (never falsely authorizes) is implied by `consumer_window`'s
  `INTENT+COMMITTED(not confirmed)` case already covering the
  structurally-identical "stuck before CONFIRMED" shape.
- **19, 20, 28 (consumer reads during recovery, stale CONFIRMED,
  incorrect authorization from intermediate state)** → covered by
  `consumer_window`.
- **21, 22, 23 (stale INTENT contamination, terminal resurrection,
  deletion/recreation)** → covered by `aba_delete_prevention` and
  `fsm_legality`'s terminal-resurrection case.
- **29 (duplicate logical registrations)** → covered by
  `payload_fidelity_broken_variant_reproduces_hazard` (demonstrates the
  failure mode exists when the mandatory rule is violated) and
  `crash_matrix_8x10x5`'s zero `DUPLICATE-ROWS` result under the
  correct implementation.
- **30 (frozen A0-A4 contract violation)** → none of the scratch
  implementation's code paths touch `core/decision_ledger.py`,
  `core/objective_selector.py`, or any other A0-A4 file; only
  `DecisionLedger`'s existing public `propose()`/`commit()`/`lookup()`/
  `lookup_by_key()` methods are called, unmodified, exactly as designed
  in `G0-design.md` §8.

## Remaining Gap (disclosed, not silently closed)

Attack #15 (original process racing a recovery process that starts
*while the original is still mid-sequence*, not after it has already
crashed) was not independently re-executed with fresh evidence in this
G1 pass. A structurally similar scenario (concurrent recovery workers
racing an *already*-crashed campaign) was covered
(`concurrent_recovery_3workers`), but the specific "recovery starts
before the original process even finishes" ordering was not. This is
recorded as an open item for either a G1 addendum or explicit coverage
in G2's test suite — not silently assumed safe by analogy.

## Verdict

**PASS**, with one disclosed, named gap (original-vs-in-progress-recovery
race, not independently re-verified this round) carried forward
explicitly rather than silently closed. No hard-stop condition (as
defined in this campaign's own prior rounds — CONFIRMED without
COMMITTED, authorization from INTENT alone, stale contamination of a
newer incarnation, terminal resurrection, duplicate registrations from
concurrency, permanent stranding, or a requirement to modify
`DecisionLedger`) was triggered.
