# A5 Continuous-Cycle Driver (§6) — G1 Review: Execution Ownership

**Reviewing: `G0-execution-ownership.md` — the re-diagnosed architecture
that proposes no new execution-ownership primitive.**
**Status: PASS WITH DISCLOSED GAPS.**

Performed by a fresh, independent model instance with no memory of the
session that authored `G0-execution-ownership.md`. Verified every specific
architectural/atomicity claim against the real, current source, then built
a real threaded attack harness outside the repository (real
`core.coordinator.run_coordinator_cycle()`, real
`core.campaign_state.CampaignStateStore`, real
`core.decision_ledger.DecisionLedger`, real
`core.idempotency.IdempotencyLedger`, and a real `MissionRunner` via
`core.bootstrap.Runtime()`) rather than trusting the document's prose.
Nothing in the tracked repository tree was modified.

## Source-level fact-checks

| Claim | Verdict | Evidence |
|---|---|---|
| Occupancy CAS and handoff/mission_id publication are the same atomic write | TRUE | `core/coordinator.py:343` — single `cs.transition(resource_key, expected_generation, AVAILABLE, ACTIVE, handoff_payload)` call; `handoff_payload` (containing `mission_id`) is written in the identical UPDATE...WHERE...RETURNING statement. |
| No production caller of `run_coordinator_cycle()` today | TRUE | `git grep run_coordinator_cycle` → 10 files; excluding the definition, the other 9 are `HANDOVER.md`, 4 campaign docs in `A5-continuous-cycle/`, 3 in `A5-pipeline-wiring/`, and `tests/test_coordinator.py` — all docs/tests. |
| `IdempotencyLedger.claim()` is atomic, single-writer-serialized | TRUE (structurally + empirically) | Single `INSERT ... ON CONFLICT(intent_key) DO NOTHING RETURNING`, loser falls through to a re-read of the winner's row. Confirmed empirically below. |
| `step_payload()` deterministic, no caller identity/timestamp | TRUE | `core/mission_runner.py:506-522` — pure dict of `{step_id, action, description, service, write_paths, args}`; no `correlation_id`, no timestamp, no caller field. |
| Dispatch strictly after `claim()` succeeds, gated by `lease_token` through `complete()`/`fail()` | TRUE | "THE DISPATCH BOUNDARY" comment is reached only inside the `claim_result.action is ResumeAction.RUN` branch; `complete()`/`fail()` both pass `lease_token=intent.lease_token`. |
| `run_one_step()` is the sole `/route` MissionRunner-construction site, callable in-process | TRUE | Only `core/route_entrypoint.py` and test files construct `MissionRunner` on the `/route` path; `run_one_step()` is a plain importable function. |
| `/route` §2A takes `mission_id`/`steps` verbatim from the handoff, never regenerates | TRUE | `SKILL.md` §2A step 4. |
| Tier-3 default blocks unattended EXECUTE for coordinator-originated steps | TRUE (source + live check) | `core/autonomy.py`'s `_MAX_UNATTENDED_TIER` has no entry ≥3 at any level; `translate_plan_to_steps()` never sets `risk_tier`. Live check at max autonomy (`ACT_AND_REPORT`), no approver: `status=denied`, dispatcher never invoked. |
| RecoveryGuard/RecoveryExecutor never engaged by coordinator-originated steps | TRUE | `translate_plan_to_steps()` never sets `service`; both `RecoveryAwareDispatcher.__call__()` and `MissionRunner` GATE 1b/5 gate strictly on `if service`. |

## Real threaded attack harness — results

| # | Attack | Threads / Trials | Result | Hard numbers |
|---|---|---|---|---|
| A | Simultaneous competing `run_coordinator_cycle()`, same `objective_id`, barrier-synchronized | 6 × 20 | PASS | 20/20 exactly one PUBLISHED, rest OCCUPIED; 0/20 leaked losers into `read_handoff()` |
| B | Release/reacquisition collision (1 releaser + 5 racing callers, barrier-synchronized) | 6 × 20 | PASS | 0/20 double-publishes among racers; 0/20 inconsistent final occupancy states |
| C | Concurrent EXECUTE of the identical published mission/step via two independent real `MissionRunner` + `IdempotencyLedger` connections | 2 × 20 | PASS | 0/20 real dispatcher invoked more than once; every trial: one DISPATCHED, one ESCALATED |
| D | Crash mid-`claim()`: succeeds (→RUN), connection dropped before `complete()`/`fail()`, fresh `claim()` on the identical key | single-threaded, 3-step sequence | PASS | 1st `claim()` → RUN; 2nd (post-"crash") → ESCALATE; 3rd (`has_verifier=True`) → VERIFY_FIRST. Never RUN on resume. |
| E | Natural, untargeted scheduling of A and C (no barrier, no deliberate timing) | 6×25 (A); 2×25 (C) | PASS | A-natural: 25/25 exactly one PUBLISHED, 0 leaks. C-natural: 0/25 real double-dispatch |
| — | New probe, not in the original attack plan: two callers racing to open a brand-new `IdempotencyLedger` SQLite file at the same instant | 2 × 10 | **FAIL — real gap** | 7/10 trials raised uncaught `sqlite3.OperationalError: database is locked` from `IdempotencyLedger.__init__()` |

Total: 130 threaded trials across the document's five named attacks, all
passed decisively — the first §6 design in this campaign to survive
adversarial concurrency testing.

## Findings

The central architectural claim holds under real adversarial and real
natural-scheduling attack. Unlike the prior three designs, this one does
not add a point-in-time gate in front of an occupancy-uncoupled call — it
couples mission-identity minting to the occupancy CAS itself. That
coupling is real in the current source and survived 6-thread
barrier-synchronized racing at the AUTHORITY boundary, a release/
reacquisition race, and both targeted and natural-scheduling racing at the
EXECUTE boundary through the real, unmodified `MissionRunner`/
`IdempotencyLedger`. The document's two "named, not solved" disclosures
(Tier-3 default; RecoveryGuard non-engagement) are both accurate.

**New, undisclosed gap found**: `IdempotencyLedger.__init__()` is not
fail-closed against concurrent cold-open. When two independent callers
both construct their first-ever connection to a `jarvis_intent.db` file
that does not yet exist, `PRAGMA journal_mode=WAL` / schema creation
inside `__init__()` can lose the SQLite lock race and raise
`sqlite3.OperationalError: database is locked` — 7/10 times in this
harness. This does not undermine the atomicity of `claim()` itself (which
held perfectly at 45/45 EXECUTE-collision trials across attacks C and E).
It is narrow — this window exists only at the very first time
`jarvis_intent.db` is ever opened by two racing callers — but it is real,
it is a crash rather than a graceful refusal, and it contradicts this
codebase's own fail-closed principle. `campaign_state.py`/
`decision_ledger.py` already pass `timeout=30.0` to `sqlite3.connect()`;
`idempotency.py` passes none (defaults to Python's 5.0-second timeout).

## Overall verdict

**PASS WITH DISCLOSED GAPS.** The document's central claim — that no new
coordination primitive is needed, and that unifying continuous A5 onto
the existing, frozen `run_coordinator_cycle()` + `run_one_step()`/
`IdempotencyLedger.claim()` closes both the AUTHORITY-identity-split race
and the EXECUTE-collision race — is correct and held under real, threaded,
adversarial and natural-scheduling attack, at both boundaries, including
the crash-recovery property. One new, real, safety-relevant gap was found
that the document does not mention: the `IdempotencyLedger` cold-open
race. Recorded as a disclosed residual risk requiring narrowly scoped
hardening before continuous A5 is authorized as
`run_coordinator_cycle()`'s production trigger.

Independently re-confirmed subsequently (post-G1 governance disposition
review): reproduced 4/10 with a fresh 4-thread harness against a
not-yet-existing file, and 0/10 against an already-existing ("warm")
ledger file — confirming the race is genuinely restricted to the
first-ever schema-creation/WAL-mode-switch window, not a standing risk on
every construction.
