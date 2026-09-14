# Independent Reviewer round 3 -- raw evidence

**Invocation mechanism:** `codex exec` (via the `codex:codex-rescue` runtime), `--model gpt-6-astra`.
**Role:** "Independent Reviewer" -- fresh session, no prior context.
**Subject reviewed:** `campaigns/A5-advancement/G0-design-F041.md` at commit `598e890` (round 6
of the design document -- the corrections applied in response to round 2's review).
**Job ID:** `task-mu1ige96-ac56ib`.

## Full raw response (verbatim, as returned by the codex exec -m gpt-6-astra session)

**Verdict: NEEDS-CORRECTION — one additional documentation omission.** All six round-6
corrections are substantively supported by the code. I found no defect requiring replacement of
the proposed helper-and-loop mechanism.

Reviewed HEAD `e40a611f50cd793e8658f4994d56b8482da5fc7c`. This was a read-only source review; no
files were modified and no runtime tests were executed.

1. **Conditional "twice per outer cycle" baseline: confirmed.**

   The revised resolution and inline comment are appropriately scoped. In the real driver,
   reaching the step loop establishes that the coordinator's gate returned `PROCEED`, the
   handoff was readable, the dispatch-time gate also returned `PROCEED`, and graph validation
   passed. This holds for `OCCUPIED` as well as `PUBLISHED`: the coordinator evaluates
   eligibility before checking occupancy.

   Thus the comment describes two evaluations **in this invocation**, without assuming this
   invocation originally published the handoff. Earlier exits remain excluded. See
   design:68-92 and 159-171, coordinator:280-303, and continuous_cycle:263-367.

2. **Test 6b's `side_effect_free=False`: confirmed, with precise fixture requirements.**

   A non-completed side-effect-free entry can return `RUN`: the atomic claim permits this at
   lines 389-407; the preview does so at lines 468-475. An exhausted `FAILED` entry is an
   exception -- it escalates regardless. Therefore `False` is necessary to reliably target the
   intended side-effecting uncertainty path, rather than claiming every non-completed entry
   requires escalation.

   Crucially, **the persisted entry must carry `False`**. Both the atomic claim and
   MissionRunner's preview use the existing entry's declaration. Setting only the retry's step
   field cannot override an existing `True`. With a matching existing `FAILED`/`IN_FLIGHT` entry
   persisted as `False`, and earlier safety gates satisfied, the retry reaches
   `VERIFY_FIRST`/`ESCALATE`; MissionRunner returns `StepStatus.ESCALATED` for either. The
   design's "same shape" initial fixture can satisfy this.

   Evidence: idempotency:377-424, idempotency:457-478, mission_runner:1196-1244.
   Coordinator-translated steps do omit `side_effect_free`, matching the documented `False`
   default (coordinator:207-254).

3. **Test 4's synchronous boundary-timing injection: confirmed constructible.**

   A test can monkeypatch `core.route_entrypoint.build_dispatcher` to return a callable
   accepting one `step`. `run_one_step()` wraps that callable in `RecoveryAwareDispatcher`,
   supplies it to the real MissionRunner, and synchronously calls `runner.run_step(step,
   index)`. For a non-service step, the wrapper calls `code(step)`. That fake can change the
   fixture objectives source and return normally; the next loop iteration then observes the
   change.

   This preserves the actual `run_one_step()`/MissionRunner call chain. Passing a callable as
   `dispatcher_config` itself would not be the correct injection mechanism.

   The fixture must use dispatchable steps: ordinary coordinator-translated steps default to
   Tier 3, while the driver supplies no approval. The existing low-tier handoff fixture
   demonstrates an appropriate test setup without changing the real gates. See
   route_entrypoint:487-517, dispatcher wrapper:347-351, and existing fixture
   (tests/test_continuous_cycle.py:172-184).

4. **Dispatch-to-audit process-death window: confirmed.**

   MissionRunner dispatches at line 1362, updates the idempotency ledger at lines 1380-1385, and
   only subsequently writes the audit outcome at line 1417 or 1438. Process death can occur
   between these operations.

   Intent and authorization audit rows already exist before dispatch, so the precise missing
   evidence is the **outcome row**, not necessarily all audit evidence for that step. The
   revised paragraph's outcome-specific limitation is correct. See mission_runner:1334-1438 and
   design:247-261.

5. **§7 item 5 versus §8: confirmed consistent.**

   Both now describe the independent-review mechanism as qualified by Council. §7
   distinguishes that qualification from a clean review and from Council's separate
   implementation authorization. §8 records the earlier unsuccessful review; §9 records the
   subsequent correction round. There is no remaining substantive contradiction on that
   question. See design:428-451.

6. **The two newly in-scope documentation corrections: confirmed.**

   The current `WITHHELD_AT_EXECUTE_RECHECK` documentation explicitly says:

   > Nothing is dispatched; occupancy is left untouched

   Its preceding text limits the cause to a non-`PROCEED`, non-`STOPPED` `evaluate_cycle()`
   recheck. The proposed mid-walk `UNKNOWN` return broadens both the cause and the possible
   dispatch history. The design correctly requires documenting both cases. See
   continuous_cycle:164-172.

   The current `step_results` documentation reads:

   > Each entry is one `core.route_entrypoint.run_one_step()` return value, in dispatch order,
   > only when `outcome` is CONSUMED or a mid-mission PREFLIGHT_REFUSED.

   The proposed returns additionally populate it for `STOPPED` and `WITHHELD_AT_EXECUTE_RECHECK`.
   The proposed correction is accurate. See continuous_cycle:197-200 and design:296-307.

**New finding -- low severity: a third affected outcome docstring is omitted.**

`CycleOutcome.STOPPED` currently states:

> A Section 26 stop condition: either `run_coordinator_cycle()`'s own A5 check, or the
> mandatory fresh pre-dispatch recheck, returned `A5GateVerdict.STOPPED`. TERMINAL for the
> whole loop.

Under the proposed implementation, **both evaluations can return `PROCEED`**, followed by a
per-step peek returning `INELIGIBLE`, producing `CycleOutcome.STOPPED`. Neither evaluation
returned `A5GateVerdict.STOPPED`, contrary to that documentation.

Add this third correction explicitly to §5: document `STOPPED` arising from either existing
gate stop or a per-step `INELIGIBLE` observation, including after partial dispatch. Terminal
behavior remains unchanged. Evidence: current STOPPED documentation (continuous_cycle.py:145-148),
proposed return (design:176-187).

The fresh review otherwise supports the narrow design: shared eligibility resolution preserves
A1 semantics; the proposed peek adds no streak writes; successful same-value state transitions
really do increment `generation`; and the existing outer loop retains cycle results and
terminates on `STOPPED`. The disclosed audit and persistence limitations remain limitations,
not newly solved guarantees.

**Readiness for Council:** the mechanism is suitable for Council's consideration, but this
revision does not receive a clean independent-review pass until the additional `STOPPED`
documentation obligation is included. Council's implementation-authorization ruling remains
separate; this review grants no implementation authority.

---

*This file preserves the review verbatim, as returned by the session, for independent
verification per Campaign Order §20/§23 and Council's SS135 evidentiary requirement. The one
finding above was applied as a design correction in round 7 (commit `e30ccd6`); see
`campaigns/A5-advancement/G0-design-F041.md` §10 for the correction record.*
