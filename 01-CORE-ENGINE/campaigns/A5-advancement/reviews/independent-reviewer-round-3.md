# Independent Reviewer round 3 -- raw evidence

**Invocation mechanism:** `codex exec` (via the `codex:codex-rescue` runtime), `--model gpt-6-astra`.
**Role:** "Independent Reviewer" -- fresh session, no prior context.
**Subject reviewed:** repository HEAD `e40a611` at time of invocation, as stated in the prompt
below and confirmed by the reviewer's own response text ("Reviewed HEAD
`e40a611f50cd793e8658f4994d56b8482da5fc7c`"). The design document's blob content at that HEAD
matches commit `31a4a96` (round 6 of the design document -- the corrections applied in response
to round 2's review). **Correction (this file previously cited commit `598e890` here, which is
wrong -- `598e890` was actually round 2's invocation HEAD, reused here by copy-paste error. Fixed
after Council's independent git-history verification caught the discrepancy; both values below
are taken directly from the reviewer's own response text and the actual prompt sent, not
re-derived.)**
**Job ID:** `task-mu1ige96-ac56ib`.

## Exact prompt sent (the complete, unabridged review packet)

*Extracted programmatically, byte-for-byte, from this session's own Agent tool-call
record (transcript line 3412) via a Node script reading the transcript JSONL and writing the
raw `prompt` field to a file with no intermediate manual retyping. A prior version of this
file's prompt section (now superseded) was manually retyped and, while it preserved every
substantive instruction, silently substituted plain hyphens for the original's em-dashes --
Council's independent transcript diff caught this. The text below is spliced in directly from
the extracted file, unedited.*

You are acting in the role of "Independent Reviewer" for the JARVIS repo's A5 Advancement Campaign (repository: C:\Users\<user>\Downloads\jarvis-h0, HEAD = e40a611). This role is distinct from both "Council" and "Worker". You are a fresh session with no prior context beyond this prompt. READ-ONLY — do not write, edit, or modify any files.

Your task: independently, adversarially review `campaigns/A5-advancement/G0-design-F041.md`, now at its 6th correction round (§9 documents what changed in round 6 — verify each claim there independently, don't trust the self-report). Two prior Independent Reviewer passes (rounds 1 and 2) each found real defects, corrected in rounds 5 and 6 respectively. Verify round 6's corrections actually hold, and separately look fresh for anything else wrong — including anything the first two passes might have missed.

Evidence packet — read directly:
1. `campaigns/A5-advancement/G0-design-F041.md` — current final state (§9 documents round 6).
2. `A5_CONTRACT.md` — §5, §11 (lines ~337-547), §15, §22, §23, §26, §28.
3. `core/continuous_cycle.py` — full file if feasible, at minimum `_consume_active_handoff()`, `run_one_continuous_cycle()`, `run_continuous_cycle()`, and the docstrings for `CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK` and `CycleResult.step_results` (the design's round-6 correction #6 claims these need updating — verify the current docstring text actually says what the design claims, and that the design's proposed correction is accurate).
4. `core/coordinator.py` — `run_coordinator_cycle()`.
5. `core/a5_gate.py` — `evaluate_cycle()`, `_resolve_eligibility()`.
6. `core/eligibility_streak.py`, `core/campaign_state.py` (`CampaignStateStore`, the `generation` field).
7. `core/mission_runner.py` — `ResumeAction.SKIP`, `StepOutcome`, and the actual dispatch-then-record-outcome sequencing (the design's round-6 correction #4 claims there's a real process-death window between dispatch and audit recording — verify this against the actual code sequence).
8. `core/idempotency.py` — `IdempotencyLedger`, `COMPLETED`/`FAILED`/`IN_FLIGHT`/`side_effect_free` handling (design's Test 6b now requires `side_effect_free=False` — verify this precondition is actually necessary and sufficient for the test to exercise what it claims).
9. `FINDINGS.md` — F-041, F-045.

Specifically verify round 6's six claimed corrections:
1. The "twice per outer cycle" baseline is now stated conditionally everywhere, including the loop's inline code comment (which the design says is now scoped as "locally true for a cycle that reached the loop" rather than a general claim) — read that comment and the surrounding code fresh; does the scoping actually make sense given what's genuinely knowable at that point in the code?
2. Test 6b's added `side_effect_free=False` precondition — verify this is actually required (i.e., that a side-effect-free non-COMPLETED entry really can return RUN, making the precondition necessary) by reading `core/idempotency.py` directly.
3. The new boundary-timing test for Test 4 (a fake dispatcher changes eligibility during a step's synchronous call, observed at the next boundary) — is this actually constructible against the real `run_one_step()`/`MissionRunner` call shape, or does the design's description not actually match how a test could realistically inject this?
4. The narrowed AuditLog-durability claim (a process-death window exists between dispatch and outcome-recording) — verify this window is real by reading `MissionRunner`'s actual dispatch-then-record sequence.
5. §7 item 5 vs §8 consistency — confirm no remaining contradiction.
6. The two docstring corrections identified as newly in-scope — read the actual current docstrings verbatim and confirm the design's characterization of what's inaccurate is correct.

Produce a report with: (1) verdict — PASS, FAIL, or NEEDS-CORRECTION; (2) confirmation or rebuttal of each of the six round-6 corrections with file:line citations; (3) any new defects found fresh; (4) closing statement on readiness for Council's implementation-authorization ruling.

## Full raw response (verbatim, as returned by the codex exec -m gpt-6-astra session)

*Extracted programmatically from this session's own transcript (line 3510, the `tool_result`
carrying the reviewer's response) via a Node script, and spliced in directly -- no manual
retyping. A prior version of this section (now superseded) had been hand-reflowed: line wraps
were collapsed and the original's em-dash (`—`) was replaced with a plain ASCII `--` in the
phrase "an exception—it escalates regardless" -- Council's SS141 independent byte-level
comparison against the transcript caught this. The text below is spliced in unedited from the
extracted transcript content.*

**Verdict: NEEDS-CORRECTION — one additional documentation omission.** All six round-6 corrections are substantively supported by the code. I found no defect requiring replacement of the proposed helper-and-loop mechanism.

Reviewed HEAD `e40a611f50cd793e8658f4994d56b8482da5fc7c`. This was a read-only source review; no files were modified and no runtime tests were executed.

1. **Conditional “twice per outer cycle” baseline: confirmed.**

   The revised resolution and inline comment are appropriately scoped. In the real driver, reaching the step loop establishes that the coordinator’s gate returned `PROCEED`, the handoff was readable, the dispatch-time gate also returned `PROCEED`, and graph validation passed. This holds for `OCCUPIED` as well as `PUBLISHED`: the coordinator evaluates eligibility before checking occupancy.

   Thus the comment describes two evaluations **in this invocation**, without assuming this invocation originally published the handoff. Earlier exits remain excluded. See [design:68–92 and 159–171](C:/Users/<user>/Downloads/jarvis-h0/campaigns/A5-advancement/G0-design-F041.md:68), [coordinator:280–303](C:/Users/<user>/Downloads/jarvis-h0/core/coordinator.py:280), and [continuous_cycle:263–367](C:/Users/<user>/Downloads/jarvis-h0/core/continuous_cycle.py:263).

2. **Test 6b’s `side_effect_free=False`: confirmed, with precise fixture requirements.**

   A non-completed side-effect-free entry can return `RUN`: the atomic claim permits this at lines 389–407; the preview does so at lines 468–475. An exhausted `FAILED` entry is an exception—it escalates regardless. Therefore `False` is necessary to reliably target the intended side-effecting uncertainty path, rather than claiming every non-completed entry requires escalation.

   Crucially, **the persisted entry must carry `False`**. Both the atomic claim and MissionRunner’s preview use the existing entry’s declaration. Setting only the retry’s step field cannot override an existing `True`. With a matching existing `FAILED`/`IN_FLIGHT` entry persisted as `False`, and earlier safety gates satisfied, the retry reaches `VERIFY_FIRST`/`ESCALATE`; MissionRunner returns `StepStatus.ESCALATED` for either. The design’s “same shape” initial fixture can satisfy this.

   Evidence: [idempotency:377–424](C:/Users/<user>/Downloads/jarvis-h0/core/idempotency.py:377), [idempotency:457–478](C:/Users/<user>/Downloads/jarvis-h0/core/idempotency.py:457), [mission_runner:1196–1244](C:/Users/<user>/Downloads/jarvis-h0/core/mission_runner.py:1196). Coordinator-translated steps do omit `side_effect_free`, matching the documented `False` default ([coordinator:207–254](C:/Users/<user>/Downloads/jarvis-h0/core/coordinator.py:207)).

3. **Test 4’s synchronous boundary-timing injection: confirmed constructible.**

   A test can monkeypatch `core.route_entrypoint.build_dispatcher` to return a callable accepting one `step`. `run_one_step()` wraps that callable in `RecoveryAwareDispatcher`, supplies it to the real MissionRunner, and synchronously calls `runner.run_step(step, index)`. For a non-service step, the wrapper calls `code(step)`. That fake can change the fixture objectives source and return normally; the next loop iteration then observes the change.

   This preserves the actual `run_one_step()`/MissionRunner call chain. Passing a callable as `dispatcher_config` itself would not be the correct injection mechanism.

   The fixture must use dispatchable steps: ordinary coordinator-translated steps default to Tier 3, while the driver supplies no approval. The existing low-tier handoff fixture demonstrates an appropriate test setup without changing the real gates. See [route_entrypoint:487–517](C:/Users/<user>/Downloads/jarvis-h0/core/route_entrypoint.py:487), [dispatcher wrapper:347–351](C:/Users/<user>/Downloads/jarvis-h0/core/route_entrypoint.py:347), and [existing fixture:172–184](C:/Users/<user>/Downloads/jarvis-h0/tests/test_continuous_cycle.py:172).

4. **Dispatch-to-audit process-death window: confirmed.**

   MissionRunner dispatches at line 1362, updates the idempotency ledger at lines 1380–1385, and only subsequently writes the audit outcome at line 1417 or 1438. Process death can occur between these operations.

   Intent and authorization audit rows already exist before dispatch, so the precise missing evidence is the **outcome row**, not necessarily all audit evidence for that step. The revised paragraph’s outcome-specific limitation is correct. See [mission_runner:1334–1438](C:/Users/<user>/Downloads/jarvis-h0/core/mission_runner.py:1334) and [design:247–261](C:/Users/<user>/Downloads/jarvis-h0/campaigns/A5-advancement/G0-design-F041.md:247).

5. **§7 item 5 versus §8: confirmed consistent.**

   Both now describe the independent-review mechanism as qualified by Council. §7 distinguishes that qualification from a clean review and from Council’s separate implementation authorization. §8 records the earlier unsuccessful review; §9 records the subsequent correction round. There is no remaining substantive contradiction on that question. See [design:428–451](C:/Users/<user>/Downloads/jarvis-h0/campaigns/A5-advancement/G0-design-F041.md:428).

6. **The two newly in-scope documentation corrections: confirmed.**

   The current `WITHHELD_AT_EXECUTE_RECHECK` documentation explicitly says:

   > Nothing is dispatched; occupancy is left untouched

   Its preceding text limits the cause to a non-`PROCEED`, non-`STOPPED` `evaluate_cycle()` recheck. The proposed mid-walk `UNKNOWN` return broadens both the cause and the possible dispatch history. The design correctly requires documenting both cases. See [continuous_cycle:164–172](C:/Users/<user>/Downloads/jarvis-h0/core/continuous_cycle.py:164).

   The current `step_results` documentation reads:

   > Each entry is one `core.route_entrypoint.run_one_step()` return value, in dispatch order, only when `outcome` is CONSUMED or a mid-mission PREFLIGHT_REFUSED.

   The proposed returns additionally populate it for `STOPPED` and `WITHHELD_AT_EXECUTE_RECHECK`. The proposed correction is accurate. See [continuous_cycle:197–200](C:/Users/<user>/Downloads/jarvis-h0/core/continuous_cycle.py:197) and [design:296–307](C:/Users/<user>/Downloads/jarvis-h0/campaigns/A5-advancement/G0-design-F041.md:296).

**New finding — low severity: a third affected outcome docstring is omitted.**

`CycleOutcome.STOPPED` currently states:

> A Section 26 stop condition: either `run_coordinator_cycle()`'s own A5 check, or the mandatory fresh pre-dispatch recheck, returned `A5GateVerdict.STOPPED`. TERMINAL for the whole loop.

Under the proposed implementation, **both evaluations can return `PROCEED`**, followed by a per-step peek returning `INELIGIBLE`, producing `CycleOutcome.STOPPED`. Neither evaluation returned `A5GateVerdict.STOPPED`, contrary to that documentation.

Add this third correction explicitly to §5: document `STOPPED` arising from either existing gate stop or a per-step `INELIGIBLE` observation, including after partial dispatch. Terminal behavior remains unchanged. Evidence: [current STOPPED documentation:145–148](C:/Users/<user>/Downloads/jarvis-h0/core/continuous_cycle.py:145), [proposed return:176–187](C:/Users/<user>/Downloads/jarvis-h0/campaigns/A5-advancement/G0-design-F041.md:176).

The fresh review otherwise supports the narrow design: shared eligibility resolution preserves A1 semantics; the proposed peek adds no streak writes; successful same-value state transitions really do increment `generation`; and the existing outer loop retains cycle results and terminates on `STOPPED`. The disclosed audit and persistence limitations remain limitations, not newly solved guarantees.

**Readiness for Council:** the mechanism is suitable for Council’s consideration, but this revision does not receive a clean independent-review pass until the additional `STOPPED` documentation obligation is included. Council’s implementation-authorization ruling remains separate; this review grants no implementation authority.
---

*This file preserves the review verbatim, as returned by the session, for independent
verification per Campaign Order §20/§23 and Council's SS135 evidentiary requirement. The one
finding above was applied as a design correction in round 7 (commit `e30ccd6`); see
`campaigns/A5-advancement/G0-design-F041.md` §10 for the correction record.*
