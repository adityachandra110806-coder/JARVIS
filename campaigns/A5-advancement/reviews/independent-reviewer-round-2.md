# Independent Reviewer round 2 -- raw evidence

**Invocation mechanism:** `codex exec` (via the `codex:codex-rescue` runtime), `--model gpt-6-astra`.
**Role:** "Independent Reviewer" -- fresh session, no prior context, explicitly instructed not
to trust round 5's own self-report of its corrections.
**Subject reviewed:** `campaigns/A5-advancement/G0-design-F041.md` at commit `24f7ff3` (round 5
of the design document -- the corrections applied in response to round 1's review).
**Job ID:** `task-mu1i6vft-t0gtr6`. **Completed (UTC):** 2026-09-14T17:17:21.882Z.

## Full raw response (verbatim, as returned by the codex exec -m gpt-6-astra session)

## 1. Verdict

NEEDS-CORRECTION

## 2. Per-correction verification

References to **Design** below mean `campaigns/A5-advancement/G0-design-F041.md`.

1. **Streak-isolation tests — holds up, with a terminology qualification.**
   The generation field exists: `ResourceRecord.generation` is an integer, and every successful
   `transition()` executes `generation=generation+1` without checking whether the state or
   payload changed. Thus a successful same-value transition increments it. Duplicate `create()`
   calls and rejected transitions do not increment it; "every write" should mean every
   successful state transition, not every attempted operation.
   (`core/campaign_state.py:99-105,132-147,151-185`.)

   Recording an eligibility result against an existing streak row always attempts that
   transition, including when the resulting streak is unchanged. Consequently, Test 3a's
   unchanged-generation assertion catches same-value recordings, while its spy checks the named
   recording interface directly. Test 3b now requires an exact recording sequence rather than
   equality between two potentially defective runs. This is consistent with the contract's
   binding to the existing streak interface. (`core/eligibility_streak.py:122-130`;
   Design:305-321; `A5_CONTRACT.md:984-1004`.)

2. **First-step checking — holds up.**
   The proposed loop checks eligibility before accessing and dispatching every step, including
   index zero; §4.3 now says the same. Test 2a explicitly exercises both INELIGIBLE and UNKNOWN
   before the first dispatch. The identified interval is real: copying and graph validation
   occur after the existing eligibility evaluation and before the current loop.
   (Design:138-191,196-200,289-296; `core/continuous_cycle.py:338-368`.)

3. **Same-process result retention — holds up.**
   `run_continuous_cycle()` initializes `cycles` once, appends each returned `CycleResult`, and
   returns the accumulated tuple in `ContinuousCycleReport`. Each individual walk separately
   initializes `step_results` and `index = 0`; the driver passes no prior result history into
   subsequent calls. The corrected distinction between retained report history and automatic
   resumption is therefore accurate. The cited lists are process-local, with no persistence
   operation in this path. (`core/continuous_cycle.py:364-399,428-444`; Design:210-223.)

4. **Settled cycle interpretation and conditional baseline — only partially corrected.**
   The ruling is independently recorded in F-045. Its sequential-control-flow rationale holds:
   coordinator processing returns early unless its gate verdict is PROCEED; PROCEED requires
   ELIGIBLE, whose recording resets the streak. Earlier exits can prevent the second evaluation
   altogether. (`FINDINGS.md:165`; `core/coordinator.py:280-286`; `core/a5_gate.py:219-227`;
   `core/eligibility_streak.py:85-91`; `core/continuous_cycle.py:263-338`.)

   **The promised wording correction is incomplete:** Design:86-90 still says eligibility
   determination is "already happening twice per outer cycle today" without qualification.
   Design:159-161 repeats that wording inside the proposed loop. The latter is valid locally
   for a reached step loop, but should explicitly state that scope; the former remains an
   unconditional baseline claim, contrary to the document's own requirement to qualify it
   everywhere. (Design:68-78,86-90,159-161.)

5. **Retry tests and COMPLETED versus FAILED/IN_FLIGHT — holds up for side-effecting
   fixtures.**
   This distinction is real. COMPLETED returns SKIP; non-COMPLETED side-effecting entries reach
   VERIFY_FIRST or ESCALATE, with exhausted FAILED attempts escalating directly.
   `MissionRunner` exposes both verification-required and escalation cases as ESCALATED
   without silently executing the step. (`core/idempotency.py:383-424,457-478`;
   `core/mission_runner.py:1222-1244`.)

   The qualification matters: side-effect-free non-COMPLETED entries can return RUN. Test 6b
   should explicitly retain `side_effect_free=False` when expecting verification/escalation;
   coordinator-translated steps already default to that setting. (`core/idempotency.py:386-407`;
   `core/coordinator.py:207-210`; Design:346-350.)

   The corrected rejection of CONSUMED as proof of success is also accurate: `run_one_step()`
   returns `dispatched=True` after obtaining an outcome, while the continuous walk follows
   `next_index` and eventually returns CONSUMED. (`core/route_entrypoint.py:501-517`;
   `core/continuous_cycle.py:381-399`; Design:330-345.)

6. **Parameter order, result hash, interruption test, and audit precision — partially holds
   up.**
   The actual helper signature is **`(objectives_path, objective_id)`**, and both the proposed
   public signature and call site match it. (`core/a5_gate.py:168,219`; Design:101,162-165.)

   `StepOutcome` has no dedicated `result_hash` field. Both SKIP branches embed the hash in
   `reason` and leave `result` at its default `None`. (`core/mission_runner.py:598-606,1208-1221,1308-1317`;
   Design:224-236.)

   Two precision problems remain:

   - Relabeling Test 4 as a call-count test is appropriate, but "no synchronous design can
     test" in-flight interruption is unjustified. A test dispatcher can change eligibility
     during its synchronous invocation, finish, and let the next boundary check observe that
     change. The synchronous call structure prevents this loop from checking during the call;
     it does not prevent testing that scenario. (`core/mission_runner.py:1359-1385`;
     Design:156-191,322-328.)
   - The new stop-decision audit limitation is correctly disclosed, matching the contract's
     explicit eligibility-audit gap. However, the surrounding assertion that audit rows durably
     record what **each** dispatched step actually did remains too broad: dispatch happens
     before outcome recording, leaving a process-death window without that outcome.
     (`A5_CONTRACT.md:1048-1050`; `core/mission_runner.py:1362-1385,1416-1438`; Design:237-246.)

## 3. New defects found on your own fresh read

**The independent-review prerequisite is simultaneously marked unresolved and resolved.**
Section 7 item 5 says the acceptable review mechanism remains unresolved and prohibits further
G0 closure until answered. Section 8 says Council already answered it. The external ruling
confirms that the mechanism qualifies subject to stated conditions, while distinguishing that
qualification from actual G0 approval. Update item 5 to reflect the ruling and retain only the
outstanding review/authorization gates. (Design:386-401; `HANDOVER.md:11675-11681`.)

**The proposed behavior requires corresponding source-documentation changes that the design
does not identify.**
The existing `WITHHELD_AT_EXECUTE_RECHECK` documentation says "Nothing is dispatched," and
`CycleResult.step_results` documentation limits populated results to CONSUMED or mid-mission
PREFLIGHT_REFUSED. The proposal intentionally returns partial results under STOPPED and
WITHHELD_AT_EXECUTE_RECHECK. Those declarations would become inaccurate unless included in
implementation scope. (`core/continuous_cycle.py:164-172,190-200`; Design:168-188.)

## 4. Closing statement

The document is **not yet ready for implementation authorization**. Correct the remaining
baseline wording, overclaims, stale review prerequisite, and affected outcome documentation,
then return it for verification. The narrow helper-and-loop mechanism itself remains supported
by the inspected eligibility resolution and stop-control paths. (`core/a5_gate.py:168-187`;
`core/continuous_cycle.py:205-209,439-444`; Design:152-191.)

---

*This file preserves the review verbatim, as returned by the session, for independent
verification per Campaign Order §20/§23 and Council's SS135 evidentiary requirement. The
findings above were applied as design corrections in round 6 (commit `31a4a96`); see
`campaigns/A5-advancement/G0-design-F041.md` §9 for the correction record.*
