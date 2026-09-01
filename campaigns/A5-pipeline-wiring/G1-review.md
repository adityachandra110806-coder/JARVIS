# A5 Pipeline Wiring — G1 Independent Adversarial Review

**Status: PASS WITH DISCLOSED GAPS** (three named gaps — none fatal, all
closed or dispositioned by `G0-design-v2.md`).

Reviewing: `G0-design.md` at commit `e407315e`, against `core/a5_gate.py`,
`core/coordinator.py`, `core/planner.py`, `A5_CONTRACT.md` §9-§11, §14, §17,
§26, §28. Performed by a fresh, independent model instance with no memory
of the session that authored `G0-design.md`, matching this repository's own
`campaigns/A5-campaign-identity/G1-review.md` precedent -- ground truth
re-derived from the actual code, not trusted from the design document's own
citations.

## Method

Two scratch scripts and one audit-payload probe were built and run against
the real, unmodified repository modules (`core.a5_gate`, `core.planner`,
`core.coordinator`, `core.decision_ledger`, `core.campaign_state`),
imported read-only from outside the repository. Nothing in the tracked
tree was modified by this review.

## Attacks executed

| # | Attack | Result | Evidence |
|---|---|---|---|
| 1 | Literal transcription of §3.2's table as a function, run against all 7 claimed cells | PASS | All 7 outputs matched exactly |
| 2 | Full cross-product: 4 verdicts x {None + 4 outcomes} = 20 cells, checking the table's domain is exactly right | PASS | 7 cells accepted, 13 correctly rejected -- no silent gap, no silent over-acceptance |
| 3 | Enum-fidelity check against the real repository enums | PASS | `A5GateVerdict`/`ValidationOutcome` members, values, and order identical to the scratch mirrors used |
| 4 | Live integration: produce all 4 `A5GateVerdict`s via real `evaluate_cycle()` against real SQLite-backed `DecisionLedger`/`CampaignStateStore` | PASS | `UNAUTHORIZED`, `STOPPED`, `WITHHELD`, and a `WITHHELD,WITHHELD,STOPPED` persists-threshold sequence (streaks 1/2/3) all reproduced exactly per §11 |
| 5 | Live integration: produce `VALID`/`REJECT`/`PARK`/`ESCALATE` via real `core.planner` calls | PASS | All four reproduced with real reasons (`unauthorized means`, `planner could not construct a bounded plan`, `resource 'cpu_pct' is not declared`) |
| 6 | Claim 1 (coordinator composition) -- end-to-end live run of `run_coordinator_cycle()` | PASS | Real published mission, `a5_verdict=proceed`, confirms `evaluate_cycle()` -> `run_planning_cycle()` -> publish-on-VALID |
| 7 | Claim 1 corroboration -- `tests/test_coordinator.py` | PASS | 21/21, matching the design's own citation |
| 8 | Claim 4 (`PARK` semantics) -- code inspection | PASS | `core/planner.py:326-333`: `PARK` fires only when `propose_plan()` returns `None`, distinct from `REJECT` |
| 9 | Claim 5 (`translate_plan_to_steps` reuse) -- code inspection + live call | PASS | Exact line match (`core/coordinator.py:162-255`); live call succeeded standalone with no coordinator-specific state required |
| 10 | Claim 2 concurrency race: direct `run_planning_cycle()` call (continuous-loop-style) vs. external `run_coordinator_cycle()` call, same `objective_id`, real threads, shared ledger | **FAIL (design gap)** | Both paths independently succeeded; two separately-committed `a2-plan:*` rows for the same objective, zero mutual detection |
| 11 | ESCALATE audit-record differentiation -- real persisted payload inspection | **FAIL (design gap)** | Persisted `a2-audit:*` row is `{planning_id, objective_id, outcome: "park"/"escalate"/..., reason}` -- A2's raw value verbatim, no field distinguishing "A5's judgment" from "A2's signal" |
| 12 | ESCALATE reachability check | Informational | `propose_plan()` never assigns `PlanStep.resource`, so `ESCALATE` cannot fire through the real candidate-construction path today -- only via a hand-built `Plan` |
| 13 | Contract cross-check: does `A5_CONTRACT.md` mention `coordinator`/M5/M6/M6.5/M6.6? | PASS | Zero matches -- confirms the design's claimed contract gap is real |

## Findings

**Confirmed, independently re-derived (not trusted from citation):** claims
1, 4, and 5 of `G0-design.md` are exact -- verified by direct line-level
code inspection and live execution, not by reading the design's own
footnotes. Claim 3's derivation table is internally sound and total over
its intended domain, correctly derived from `A5_CONTRACT.md` §9-§11's
actual text with no fabricated cell.

**Gap 1 -- concurrency race (claim 2).** The coordinator-bypass
recommendation, if implemented as written, produces a reproduced double-
authorization race against a concurrent external `/route`-triggered
`run_coordinator_cycle()` call on the same `objective_id`: neither
`IdempotencyLedger` (keyed on `mission_id`/`step_id`, not objective/plan
content) nor anything else covers this, because bypassing
`coordinator.py` also bypasses the only synchronization primitive (its
occupancy CAS) either path has access to. This contradicts the design's
own classification of the choice as a consequence-free "implementation
convenience" under §14 case 2.

**Gap 2 -- ESCALATE audit differentiation (§3.2 ESCALATE row).** The
design's claim that the audit record must show "A5's judgment, informed by
A2's signal" rather than "A2's outcome relabeled" has no implementing
mechanism anywhere in the design or the real code. The actual persisted
`a2-audit:*` payload is A2's raw `ValidationOutcome.value`, unadorned. If a
future PLANNER OUTCOME layer simply reads this payload and maps
`outcome=='escalate' -> ESCALATE_UNDEFINED`, the resulting audit trail is
exactly what §10 forbids, despite the design's prose disclaiming it.

**Gap 3 -- `WITHHELD`, adjudicated rather than left open.** The design
applies a "stage-3 exit, AUTHORITY unreached" argument confidently to
`UNAUTHORIZED` and `STOPPED`, then declines to apply the identical argument
to `WITHHELD`, whose own table row states the same gating fact. §11's text
is explicit that stage 4 (`PLANNER OUTCOME`) is reached "only when
ELIGIBILITY... resolves to Eligible" -- a fact independent of severity
(stop vs. continue). Resolution: option (a) from the design's own §3.3 --
`WITHHELD` is a fourth, pre-`PLANNER-OUTCOME` procedural state, recorded
via `RECORD` only, not one of the three closed outcomes. Option (b) fails
independently: §9 defines `NO_ACTION_WARRANTED` as "recognized and
evaluated," while `WITHHELD` is precisely the case where evaluation could
not conclude -- calling it `NO_ACTION_WARRANTED` misstates what happened,
which §8/§20 forbid.

## Overall verdict

**PASS WITH DISCLOSED GAPS.** No hard-stop condition was triggered -- no
frozen file was proposed for modification by the reviewed design, no
invented default, no silently-manufactured policy value. The three gaps
above are addressed in `G0-design-v2.md`.
