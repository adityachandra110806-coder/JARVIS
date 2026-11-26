# F-043 ledger-correction note: a Council ruling already exists and was never propagated to `FINDINGS.md`

**Status: proposed correction, not yet applied.** Submitted alongside `G0-design-F042.md` and
`G0-design-F044.md` for one batched Council review.

## Finding

`FINDINGS.md:163` (F-043 row) currently reads disposition `WAITING_FOR_COUNCIL` and poses the open
question: *"is a clock-gated cadence... part of A5's intended design at all, or is content-
eligibility-plus-streak the complete, deliberate model? Do not invent the semantics of a feature
that may never have been intended to exist."*

**This question was already answered by Council on 2026-09-14**, in the same ruling that covered
F-041/F-042 (`HANDOVER.md:11603`, SS128(d)), verbatim:

> **(d) F-043 ruling: no time-based cadence was ever part of the design.** Content eligibility plus
> the durable UNKNOWN streak is the complete, deliberate model — the driver explicitly disclaims
> sleep/backoff, leaving pacing to its caller (`core/continuous_cycle.py:418`). This does not close
> operational pacing as a deployment dependency: retain it as an open gap, do not invent a numeric
> interval, do not close Campaign Order §10 as "enforced." No cadence implementation is authorized
> now (`A5_CONTRACT.md:1125`).

**Correction (2026-09-15, G1 review round 1, finding #1):** this note originally claimed
`core/continuous_cycle.py:418` was directly re-verified and still contains the sleep/backoff
disclaimer. That citation is stale — line 418 currently holds the unrelated per-step
uncertain-eligibility message (`CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK`'s reason string). This is
expected, not a sign the underlying ruling is wrong: F-041's subsequent implementation (commit
`b3e0334`, authorized *by this same SS128 ruling*'s sibling clause (b)) added new lines to
`_consume_active_handoff()`, shifting everything below it in the file. The disclaimer SS128(d)
actually refers to is real and current — re-verified directly, 2026-09-15, now at
`core/continuous_cycle.py:481-483` (inside `run_continuous_operation()`'s docstring): *"No
sleep/backoff between cycles is performed here — pacing a real deployment's cycle cadence is an
operational concern for this function's caller, not a policy this module invents."* **General
lesson worth recording: a Council ruling's internal line-number citations into a file that the
*same* ruling (or a sibling clause of it) also authorizes changes to should be re-resolved against
current source, not reused verbatim, once any such change has landed** — this is the second time
this session a stale citation was caught this way (see the WSL2-date correction in
`G0-systemctl-privilege-F046.md`), worth a standing habit rather than a one-off fix. `FINDINGS.md`'s
F-043 row was never updated after this ruling — unlike F-041 (updated
through multiple status transitions to `FIXED`) and F-045 (updated to `N/A` the same session its
ruling landed, `FINDINGS.md:165`), F-043's row appears to predate SS128 and was simply never
revisited. This is the same class of documentation drift F-041's own closure (SS147) found in the
Director's record-keeping, and the same class of ledger-sync gap F-038 tracks for a different
table — a pattern worth Council noting, not just this one row fixing.

## Proposed correction

Update `FINDINGS.md`'s F-043 row disposition from `WAITING_FOR_COUNCIL` to a value mirroring
F-045's precedent, e.g.:

> `N/A` — Council ruled (2026-09-14, `HANDOVER.md` SS128(d)): no time-based cadence was ever part
> of A5's intended design; content-eligibility-plus-the-durable-UNKNOWN-streak is the complete,
> deliberate model. **Operational pacing as a deployment dependency remains a disclosed, open gap**
> — not invented, not closed, not implemented. No code change authorized or needed; question
> resolved by ruling alone.

This is **not** a request to design or implement a cadence mechanism — the ruling explicitly
declined that ("No cadence implementation is authorized now"). It is only a request to correct the
ledger so a future session doesn't re-open a question Council already closed, mirroring exactly why
`project_a5_advancement_campaign`'s own memory record was corrected this session after a similar
stale-status discovery for `run_python`'s Tier.

## Disposition

**APPLIED.** Council authorized this correction (2026-09-15 consultation, job responding to a
batched submission covering this note plus F-042/F-044/F-046): *"The proposed `N/A` disposition
accurately reflects SS128(d) and may be applied to the F-043 row... No further independent-review
round is necessary for this narrow reconciliation."* `FINDINGS.md`'s F-043 row updated accordingly
by the Director (a documentation-only ledger correction, not an "ordinary engineering" code change,
consistent with how F-041/F-045's own disposition updates were applied directly rather than routed
through Worker).
