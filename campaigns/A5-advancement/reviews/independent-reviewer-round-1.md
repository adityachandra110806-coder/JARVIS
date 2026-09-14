# Independent Reviewer round 1 -- raw evidence

**Invocation mechanism:** `codex exec` (via the `codex:codex-rescue` runtime), `--model gpt-6-astra`.
**Role:** "Independent Reviewer" -- explicitly distinct from both "Council" and "Worker" in this
session's own prompt framing, per Council's SS131 ruling on what satisfies Campaign Order §23.
**Session freshness:** a new `codex exec` invocation with no prior conversation history in this
campaign; received only the prompt below, no inherited Director/Council/Worker context.
**Subject reviewed:** `campaigns/A5-advancement/G0-design-F041.md` at commit `598e890` (round 4
of the design document, i.e. Council's own first correction pass, before any Independent
Reviewer round).
**Date:** 2026-09-14.

## Exact prompt sent (the firewalled review packet)

> You are acting in the role of "Independent Reviewer" for the JARVIS repo's A5 Advancement
> Campaign (repository: C:\Users\DELL\Downloads\jarvis-h0, HEAD = 541b957). This role is
> distinct from both "Council" (governance/ruling authority) and "Worker" (implementer). You
> are a fresh session with no prior context on this campaign beyond what's in this prompt.
> READ-ONLY -- do not write, edit, or modify any files.
>
> Your task: independently, adversarially review the design document at
> `campaigns/A5-advancement/G0-design-F041.md` (a proposed technical design -- nothing has been
> implemented yet, there is no code diff to review, only the design itself). This document
> addresses a gap in `core/continuous_cycle.py`: its step-dispatch loop currently checks A5
> eligibility once before a multi-step mission's dispatch loop begins, but never rechecks
> between individual steps, so a revocation mid-mission isn't observed until the next outer
> cycle.
>
> Evidence packet -- read these directly yourself, do not trust any characterization of them
> other than what you find by reading: (1) `campaigns/A5-advancement/G0-design-F041.md`; (2)
> `A5_CONTRACT.md` §5, §11, §15, §22, §23, §26; (3) `core/continuous_cycle.py`; (4)
> `core/coordinator.py`; (5) `core/a5_gate.py`; (6) `core/eligibility_streak.py`; (7)
> `core/mission_runner.py` (ResumeAction.SKIP handling); (8) `core/idempotency.py`; (9)
> `FINDINGS.md` (F-041, F-045).
>
> [Full review-focus questions, grounding rules, and structured-output contract as recorded in
> the actual `codex exec` invocation this session -- omitted here only for length; the
> substantive scrutiny points were: does `peek_eligibility()` achieve non-mutating eligibility
> resolution; is the account of `evaluate_cycle()`'s behavior accurate; is the account of
> `IdempotencyLedger`'s SKIP behavior accurate; are §6's tests sufficient; does the design
> redefine/weaken the contract; anything else wrong on independent read.]

## Full raw response (verbatim, as returned by the `codex exec -m gpt-6-astra` session)

**Verdict: NEEDS-CORRECTION.**

Reviewed against HEAD `541b95785c3d3fa3bc0322146bb7c16cc86573a6`. The evidence-packet files
match HEAD. This was a static, read-only review; no files were changed and no tests were run.

The proposed helper and loop placement are technically sound in principle. However, the current
document contains contradictory requirements, an incorrect preservation claim, and insufficient
test assertions.

**Defects and gaps**

1. **The streak-isolation tests do not establish "zero durable touches."**

   Test 3a checks only repeated `UNKNOWN` results and only the integer returned by
   `current_streak()`. Test 3b compares two executions that both perform one new peek. Neither
   establishes the full claimed invariant. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:262-275`.

   Concrete counterexamples:
   - An implementation that records `ELIGIBLE` or `INELIGIBLE`, but avoids recording `UNKNOWN`,
     passes 3a.
   - Recording `ELIGIBLE` when the streak is already zero leaves that integer unchanged while
     still performing a durable transition.
   - An extra recording call in both single-step and multi-step executions passes 3b's equality
     assertion.

   These are real distinctions: `record_eligibility_result()` writes both streak and last
   result through create/transition, whereas `current_streak()` reads only the streak integer.
   Evidence: `core/eligibility_streak.py:85-91,108-130,135-142`.

   **Required correction:** Cover all three resolutions, including a pre-existing nonzero
   streak; assert zero recording calls and unchanged durable row state/generation. Integration
   tests should assert the exact expected recording sequence, rather than equality between two
   equally instrumented executions.

2. **The first-step requirement remains contradictory, and its regression coverage is
   incomplete.**

   Section 4.2 expressly requires checking every iteration, including the first. Section 4.3
   still says "every loop iteration after the first." Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:128-137,183-184`.

   Test 3b covers first-peek `UNKNOWN`, but no required test explicitly changes eligibility to
   `false` during graph validation and verifies zero first-step dispatches. That matters because
   graph validation occurs between the existing gate and first dispatch. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:251-275`; `core/continuous_cycle.py:338-381`.

   **Required correction:** Remove the contradictory wording and require first-step tests for
   both revocation and `UNKNOWN`, injected after the pre-loop gate.

3. **The claim that earlier results do not survive a same-process outer retry is false.**

   The document groups `step_results` and the outer `cycles` accumulation together and says
   they do not survive even a same-process retry. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:194-200`.

   The next invocation does start a fresh walk at index zero. But the outer driver appends each
   `CycleResult` to `cycles`, retains previous entries during subsequent iterations, and returns
   all of them in `ContinuousCycleReport`. Thus earlier returned results remain available in
   that process; they simply are not used as a resume cursor. Evidence:
   `core/continuous_cycle.py:364-367,428-444`.

   **Required correction:** Distinguish: retained in-process report history; absence of
   automatic result reuse/resume; absence of durable preservation across process death.

4. **The document still presents F-045 as unresolved after recording its resolution.**

   Section 3 and the compliance argument describe two competing readings of "cycle" and
   repeatedly defer resolution to Council. Section 7 explicitly says Council ruled, and
   `FINDINGS.md` records F-045 as `N/A`. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:57-74,227-236,296-307`; `FINDINGS.md:165`.

   The source supports the recorded ruling's sequential-control-flow explanation: coordinator
   evaluation must return `PROCEED` before consumption is reached; `PROCEED` requires
   `ELIGIBLE`, which resets the streak. Evidence: `core/coordinator.py:280-286`;
   `core/continuous_cycle.py:274-297`; `core/a5_gate.py:219-227`; `core/eligibility_streak.py:85-91`.

   Also, "twice per outer cycle" needs qualification. Preflight refusal produces zero
   evaluations; coordinator refusal or no plan prevents the second; missing/malformed handoffs
   also return before it. Evidence: `core/continuous_cycle.py:263-297,312-338`.

   **Required correction:** State the resolved interpretation consistently and describe the
   two-call baseline as conditional.

5. **Retry-test success criteria are underspecified and can confuse consumption with
   successful completion.**

   Test 6 requires `CONSUMED` and the "correct total step count," without specifying successful
   initial outcomes or asserting which remaining effects actually occur. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:280-286`.

   `CONSUMED` means the walk ended; it does not guarantee every step succeeded. The route
   wrapper returns `dispatched: True` after `run_step()` even for refused/escalated outcomes,
   and branch traversal terminates on `DENIED`, `BLOCKED`, or `ESCALATED`. The continuous driver
   then returns `CONSUMED`. Evidence: `core/route_entrypoint.py:501-517`;
   `core/mission_runner.py:803-818`; `core/continuous_cycle.py:381-399`.

   Moreover, only completed ledger entries receive `SKIP`; side-effecting failed/in-flight
   entries require verification or escalation. Therefore the blanket expectation that every
   previously dispatched step can be skipped and the mission completed is too broad. Evidence:
   `core/idempotency.py:383-424`.

   **Required correction:** Define the happy-path fixture as successfully completed initial
   steps; assert identical mission/payload identities, `SKIPPED` outcomes, unchanged original
   ledger/audit evidence, and exactly-once effects for the remaining steps. Separately cover
   failed/uncertain prior attempts without requiring successful continuation.

**Explicit answers to the six scrutiny questions**

1. **Does `peek_eligibility()` achieve non-mutating eligibility resolution?** Yes, as
   proposed -- not yet verified as implementation. A wrapper returning
   `_resolve_eligibility(objectives_path, objective_id)` has no streak-store operation. That
   helper calls `load_objectives()`, whose implementation reads and parses the file without
   writes. Repeating that call does not introduce streak mutations. Note the helper's argument
   order differs from the proposed public signature. Evidence: `core/a5_gate.py:168-187`;
   `core/objective_selector.py:45-54`; `campaigns/A5-advancement/G0-design-F041.md:91-124`.

2. **Is its account of `evaluate_cycle()` accurate?** Partly. Claim-check -> eligibility
   resolution -> durable recording is accurate, including the unauthorized early return. The
   conditional two-call architecture is accurate. Unqualified repetition of "twice per outer
   cycle" and continued treatment of F-045 as unresolved are not. Evidence:
   `core/a5_gate.py:211-253`; `core/coordinator.py:24-30,280-286`; defect 4 above.

3. **Is its account of SKIP accurate?** Substantively yes, with a wording correction. The
   ledger stores a result hash, and completed entries are skipped. However, `StepOutcome` has
   no `result_hash` field: SKIP embeds the hash in its reason text, leaving `result=None`.
   "Returns... with only a result_hash" should state this precisely. Evidence:
   `core/idempotency.py:271-275,383-384`; `core/mission_runner.py:597-606,1208-1221`.

4. **Are Section 6's tests sufficient?** No. Defects 1, 2, and 5 identify concrete gaps. Test 4
   also calls an already-returned invocation "in-flight"; its call-count assertion cannot
   establish behavior during an executing step. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:276-278`.

5. **Does the design redefine or weaken the contract?** I found no necessary contradiction in
   the narrow proposed mechanism. It preserves the existing eligibility resolver, permanent
   claim semantics, execution boundary, and streak interface. Those choices align with
   Sections 5, 11, 15, and 23. Evidence: `A5_CONTRACT.md:119-130,371-415,646-661,984-1004`.

   However, preservation of existing step audit rows must not be presented as durable evidence
   of the new eligibility stop decision. The proposed return carries that reason only in
   memory. The contract expressly discloses eligibility-observation auditability as a separate
   unimplemented concern; that limitation should remain explicit. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:155-175,208-211`; `A5_CONTRACT.md:1048-1050,1147-1159`.

6. **Anything else wrong, missing, or underspecified?** Yes: the same-process preservation
   error, retry-completion ambiguity, and hash-return wording above. Also, the proposed check is
   a step-boundary observation, not an atomic eligibility-and-dispatch guarantee: payload
   construction and the route's own processing still follow it. This is consistent with a
   boundary-check design, but stronger guarantees would be unsupported. Evidence:
   `campaigns/A5-advancement/G0-design-F041.md:152-178`; `core/route_entrypoint.py:455-501`.

**The document is not ready for implementation authorization.** Correct the current prose and
strengthen the required tests first. The core helper-and-loop approach can remain; these
findings do not establish that it needs replacement.

---

*This file preserves the review verbatim, as returned by the session, for independent
verification per Campaign Order §20/§23 and Council's SS135 evidentiary requirement. The
findings above were applied as design corrections in round 5 (commit `24f7ff3`); see
`campaigns/A5-advancement/G0-design-F041.md` §8 for the correction record.*
