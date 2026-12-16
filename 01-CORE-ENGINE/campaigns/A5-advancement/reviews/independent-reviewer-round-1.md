# Independent Reviewer round 1 -- raw evidence

**Invocation mechanism:** `codex exec` (via the `codex:codex-rescue` runtime), `--model gpt-6-astra`.
**Role:** "Independent Reviewer" -- explicitly distinct from both "Council" and "Worker" in this
session's own prompt framing, per Council's SS131 ruling on what satisfies Campaign Order §23.
**Session freshness:** a new `codex exec` invocation with no prior conversation history in this
campaign; received only the prompt below, no inherited Director/Council/Worker context.
**Subject reviewed:** `campaigns/A5-advancement/G0-design-F041.md` at HEAD `541b957`
(`541b95785c3d3fa3bc0322146bb7c16cc86573a6`, as stated by the reviewer's own response below and
independently confirmed against git history) -- the design document's content at that HEAD
matches round 4 of the design (commit `97ae2bf`, Council's own first correction pass, before
any Independent Reviewer round). **Correction (this file previously misstated this as commit
`598e890`, an unrelated later commit -- fixed here after Council's independent verification
caught the discrepancy; the commit hash below is taken directly from the reviewer's own
response text, not re-derived.)**
**Date:** 2026-09-14.

## Exact prompt sent (the complete, unabridged review packet)

*Extracted programmatically, byte-for-byte, from this session's own Agent tool-call
record (transcript line 2978) via a Node script reading the transcript JSONL and writing the
raw `prompt` field to a file with no intermediate manual retyping. A first attempt at this file
(now superseded) retyped the prompt by hand and, in doing so, silently dropped a clause ("you
are neither of those here") and substituted plain hyphens/ASCII arrows for the original's
em-dashes and Unicode arrows -- Council's independent transcript diff caught this. The text
below is now spliced in directly from the extracted file, unedited.*

You are acting in the role of "Independent Reviewer" for the JARVIS repo's A5 Advancement Campaign (repository: C:\Users\<user>\Downloads\jarvis-h0, HEAD = 541b957). This role is distinct from both "Council" (governance/ruling authority) and "Worker" (implementer) — you are neither of those here. You are a fresh session with no prior context on this campaign beyond what's in this prompt. READ-ONLY — do not write, edit, or modify any files.

Your task: independently, adversarially review the design document at `campaigns/A5-advancement/G0-design-F041.md` (a proposed technical design — nothing has been implemented yet, there is no code diff to review, only the design itself). This document addresses a gap in `core/continuous_cycle.py`: its step-dispatch loop currently checks A5 eligibility once before a multi-step mission's dispatch loop begins, but never rechecks between individual steps, so a revocation mid-mission isn't observed until the next outer cycle.

Evidence packet — read these directly yourself, do not trust any characterization of them other than what you find by reading:
1. `campaigns/A5-advancement/G0-design-F041.md` — the design under review (has been through 4 correction rounds; each correction is marked inline, e.g. "Correction (round N, ...)" — read the current, final state of the document, not just the correction markers).
2. `A5_CONTRACT.md` — the authored A5 governance contract. At minimum read §5 (A0-A4 relationship), §11 (lines ~337-547, the Event→Outcome→Response pipeline and "Persists" streak rule), §15 (Objective Selection), §22 (Continuous Operation), §23 (State and Persistence, the eligibility-streak mechanism and its disclosed limitations), §26 (Interruptibility and Stop Conditions).
3. `core/continuous_cycle.py` — specifically `_consume_active_handoff()` and `run_one_continuous_cycle()`.
4. `core/coordinator.py` — specifically `run_coordinator_cycle()` and its module docstring (lines ~10-45).
5. `core/a5_gate.py` — specifically `evaluate_cycle()` and its private eligibility-resolution helper.
6. `core/eligibility_streak.py` — the streak mechanism.
7. `core/mission_runner.py` — specifically the `ResumeAction.SKIP` handling (around line 1195-1220) and its idempotency-ledger interaction.
8. `core/idempotency.py` — the `IdempotencyLedger` the design's retry-safety claim depends on.
9. `FINDINGS.md` — search for "F-041" and "F-045" for the tracked findings this design addresses.

Your job: adversarially attack this design document's claims. For each claim the document makes about its own correctness/safety, try to find a way it's wrong, incomplete, or unsupported by what you can verify in the actual source. Specifically scrutinize:
- Does the proposed `peek_eligibility()` function's design (as described, not yet implemented) actually achieve what it claims — a non-mutating eligibility check that never touches the durable UNKNOWN-streak, regardless of how many times it's called?
- Is the document's account of `evaluate_cycle()`'s current behavior (what it does, when it's called, how many times per outer cycle) accurate against the actual current source?
- Is the document's account of `IdempotencyLedger`'s `SKIP` behavior (what it does and doesn't preserve) accurate?
- Are the required tests listed (§6) actually sufficient to catch the failure modes the design claims to guard against, or do you see gaps?
- Does anything in this design implicitly redefine, weaken, or contradict `A5_CONTRACT.md`'s existing text, rather than filling a genuinely open gap?
- Is there anything else wrong, missing, or underspecified that you find on your own independent read, not prompted by the questions above?

Produce a report with a clear verdict: PASS (no defects found that block moving toward implementation authorization), FAIL (real defects found that must be corrected first), or NEEDS-CORRECTION (mostly sound but specific fixable issues found) — with concrete detail, file:line citations, and reasoning for whatever you find. Do not assume the document's own self-assessment of its corrections is accurate — verify independently.

## Full raw response (verbatim, as returned by the codex exec -m gpt-6-astra session)

*Extracted programmatically from this session's own transcript, and spliced in directly -- no
manual retyping. Two distinct fidelity defects were found and fixed here across two rounds:
(1) Council's SS141 ruling found this section had been hand-reflowed -- line wraps collapsed,
curly quotation marks (`"`/`"`) replaced with straight ASCII quotes, and en-dashes (`–`) in
citation ranges replaced with plain hyphens -- fixed by splicing in text extracted from
transcript line 3118 (a `tool_result` block). (2) Council's next ruling (SS142) then found
that transcript line 3118 itself was a truncated preview -- the extraction script had picked
up a `.slice(0, 4200)` debug fragment (transcript line 3117 shows the slicing call) rather than
the complete 9,515-character response, silently cutting off mid-citation
(`` `core/a5_gate.py:2` ``) and dropping the remainder of findings 4-5, all six explicit
answers, and the closing statement. Fixed by locating the original job's stored result file
(`task-mu1hutst-eu1mse.json`, the actual Codex/Astra job behind this round, still present on
disk in the Codex CLI's own job-state directory) and extracting the complete, authoritative
`rawOutput` field directly from it -- confirmed to be exactly 9,515 characters / 9,657 UTF-8
bytes, matching Council's independently-derived count. The text below is spliced in unedited
from that complete source.*

**Verdict: NEEDS-CORRECTION.**

Reviewed against HEAD `541b95785c3d3fa3bc0322146bb7c16cc86573a6`. The evidence-packet files match HEAD. This was a static, read-only review; no files were changed and no tests were run.

The proposed helper and loop placement are technically sound in principle. However, the current document contains contradictory requirements, an incorrect preservation claim, and insufficient test assertions.

**Defects and gaps**

1. **The streak-isolation tests do not establish “zero durable touches.”**

   Test 3a checks only repeated `UNKNOWN` results and only the integer returned by `current_streak()`. Test 3b compares two executions that both perform one new peek. Neither establishes the full claimed invariant.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:262–275`.

   Concrete counterexamples:

   - An implementation that records `ELIGIBLE` or `INELIGIBLE`, but avoids recording `UNKNOWN`, passes 3a.
   - Recording `ELIGIBLE` when the streak is already zero leaves that integer unchanged while still performing a durable transition.
   - An extra recording call in both single-step and multi-step executions passes 3b’s equality assertion.

   These are real distinctions: `record_eligibility_result()` writes both streak and last result through create/transition, whereas `current_streak()` reads only the streak integer.  
   Evidence: `core/eligibility_streak.py:85–91,108–130,135–142`.

   **Required correction:** Cover all three resolutions, including a pre-existing nonzero streak; assert zero recording calls and unchanged durable row state/generation. Integration tests should assert the exact expected recording sequence, rather than equality between two equally instrumented executions.

2. **The first-step requirement remains contradictory, and its regression coverage is incomplete.**

   Section 4.2 expressly requires checking every iteration, including the first. Section 4.3 still says “every loop iteration after the first.”  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:128–137,183–184`.

   Test 3b covers first-peek `UNKNOWN`, but no required test explicitly changes eligibility to `false` during graph validation and verifies zero first-step dispatches. That matters because graph validation occurs between the existing gate and first dispatch.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:251–275`; `core/continuous_cycle.py:338–381`.

   **Required correction:** Remove the contradictory wording and require first-step tests for both revocation and `UNKNOWN`, injected after the pre-loop gate.

3. **The claim that earlier results do not survive a same-process outer retry is false.**

   The document groups `step_results` and the outer `cycles` accumulation together and says they do not survive even a same-process retry.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:194–200`.

   The next invocation does start a fresh walk at index zero. But the outer driver appends each `CycleResult` to `cycles`, retains previous entries during subsequent iterations, and returns all of them in `ContinuousCycleReport`. Thus earlier returned results remain available in that process; they simply are not used as a resume cursor.  
   Evidence: `core/continuous_cycle.py:364–367,428–444`.

   **Required correction:** Distinguish:
   - retained in-process report history;
   - absence of automatic result reuse/resume;
   - absence of durable preservation across process death.

4. **The document still presents F-045 as unresolved after recording its resolution.**

   Section 3 and the compliance argument describe two competing readings of “cycle” and repeatedly defer resolution to Council. Section 7 explicitly says Council ruled, and `FINDINGS.md` records F-045 as `N/A`.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:57–74,227–236,296–307`; `FINDINGS.md:165`.

   The source supports the recorded ruling’s sequential-control-flow explanation: coordinator evaluation must return `PROCEED` before consumption is reached; `PROCEED` requires `ELIGIBLE`, which resets the streak.  
   Evidence: `core/coordinator.py:280–286`; `core/continuous_cycle.py:274–297`; `core/a5_gate.py:219–227`; `core/eligibility_streak.py:85–91`.

   Also, “twice per outer cycle” needs qualification. Preflight refusal produces zero evaluations; coordinator refusal or no plan prevents the second; missing/malformed handoffs also return before it.  
   Evidence: `core/continuous_cycle.py:263–297,312–338`.

   **Required correction:** State the resolved interpretation consistently and describe the two-call baseline as conditional.

5. **Retry-test success criteria are underspecified and can confuse consumption with successful completion.**

   Test 6 requires `CONSUMED` and the “correct total step count,” without specifying successful initial outcomes or asserting which remaining effects actually occur.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:280–286`.

   `CONSUMED` means the walk ended; it does not guarantee every step succeeded. The route wrapper returns `dispatched: True` after `run_step()` even for refused/escalated outcomes, and branch traversal terminates on `DENIED`, `BLOCKED`, or `ESCALATED`. The continuous driver then returns `CONSUMED`.  
   Evidence: `core/route_entrypoint.py:501–517`; `core/mission_runner.py:803–818`; `core/continuous_cycle.py:381–399`.

   Moreover, only completed ledger entries receive `SKIP`; side-effecting failed/in-flight entries require verification or escalation. Therefore the blanket expectation that every previously dispatched step can be skipped and the mission completed is too broad.  
   Evidence: `core/idempotency.py:383–424`.

   **Required correction:** Define the happy-path fixture as successfully completed initial steps; assert identical mission/payload identities, `SKIPPED` outcomes, unchanged original ledger/audit evidence, and exactly-once effects for the remaining steps. Separately cover failed/uncertain prior attempts without requiring successful continuation.

**Explicit answers to the six scrutiny questions**

1. **Does `peek_eligibility()` achieve non-mutating eligibility resolution?**  
   **Yes, as proposed—not yet verified as implementation.** A wrapper returning `_resolve_eligibility(objectives_path, objective_id)` has no streak-store operation. That helper calls `load_objectives()`, whose implementation reads and parses the file without writes. Repeating that call does not introduce streak mutations. Note the helper’s argument order differs from the proposed public signature.  
   Evidence: `core/a5_gate.py:168–187`; `core/objective_selector.py:45–54`; `campaigns/A5-advancement/G0-design-F041.md:91–124`.

2. **Is its account of `evaluate_cycle()` accurate?**  
   **Partly.** Claim-check → eligibility resolution → durable recording is accurate, including the unauthorized early return. The conditional two-call architecture is accurate. Unqualified repetition of “twice per outer cycle” and continued treatment of F-045 as unresolved are not.  
   Evidence: `core/a5_gate.py:211–253`; `core/coordinator.py:24–30,280–286`; defect 4 above.

3. **Is its account of SKIP accurate?**  
   **Substantively yes, with a wording correction.** The ledger stores a result hash, and completed entries are skipped. However, `StepOutcome` has no `result_hash` field: SKIP embeds the hash in its **reason text**, leaving `result=None`. “Returns … with only a result_hash” should state this precisely.  
   Evidence: `core/idempotency.py:271–275,383–384`; `core/mission_runner.py:597–606,1208–1221`.

4. **Are Section 6’s tests sufficient?**  
   **No.** Defects 1, 2, and 5 identify concrete gaps. Test 4 also calls an already-returned invocation “in-flight”; its call-count assertion cannot establish behavior during an executing step.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:276–278`.

5. **Does the design redefine or weaken the contract?**  
   **I found no necessary contradiction in the narrow proposed mechanism.** It preserves the existing eligibility resolver, permanent claim semantics, execution boundary, and streak interface. Those choices align with Sections 5, 11, 15, and 23.  
   Evidence: `A5_CONTRACT.md:119–130,371–415,646–661,984–1004`.

   However, preservation of existing step audit rows must not be presented as durable evidence of the new eligibility stop decision. The proposed return carries that reason only in memory. The contract expressly discloses eligibility-observation auditability as a separate unimplemented concern; that limitation should remain explicit.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:155–175,208–211`; `A5_CONTRACT.md:1048–1050,1147–1159`.

6. **Anything else wrong, missing, or underspecified?**  
   **Yes:** the same-process preservation error, retry-completion ambiguity, and hash-return wording above. Also, the proposed check is a step-boundary observation, not an atomic eligibility-and-dispatch guarantee: payload construction and the route’s own processing still follow it. This is consistent with a boundary-check design, but stronger guarantees would be unsupported.  
   Evidence: `campaigns/A5-advancement/G0-design-F041.md:152–178`; `core/route_entrypoint.py:455–501`.

**The document is not ready for implementation authorization.** Correct the current prose and strengthen the required tests first. The core helper-and-loop approach can remain; these findings do not establish that it needs replacement.
---

*This file preserves the review verbatim, as returned by the session, for independent
verification per Campaign Order §20/§23 and Council's SS135 evidentiary requirement. The
findings above were applied as design corrections in round 5 (commit `24f7ff3`); see
`campaigns/A5-advancement/G0-design-F041.md` §8 for the correction record.*
