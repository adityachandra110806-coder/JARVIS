# CR-2 — F-069: should A2's planner structurally enforce `plan_safety`'s global caps?

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. The 2026-12-15 audit lists this council request as resolved but unmarked; this file does not record its resolution and must not be read as an open question. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

## Question

Should `core/planner.py` (the A2 planning stage) be made to call into `core/plan_safety.py`'s
validation (max steps, max depth, max high-risk steps), or is the current design — where
`AuthorityEnvelope.max_steps` is an independent, caller-supplied bound with no structural coupling
to `plan_safety` — intentional and just needs explicit documentation?

## Why a ruling is required

This is an architecture question about the not-yet-activated A0-A5 pipeline's own internal
consistency guarantees, not a bug fix. Note: this is **not F-049-adjacent** — it does not touch
the held controller-service campaign — but it is still a design decision the Director should not
self-select, since it affects what guarantee "an A2 plan" is supposed to carry by construction.

## Evidence

- `core/planner.py` imports nothing from `core.plan_safety` (confirmed: full import block read,
  lines 53-61 — only `hashlib, json, dataclasses, enum, typing, core.decision_ledger`).
- `AuthorityEnvelope.max_steps` defaults to `10` (`core/planner.py:74`), a caller-supplied,
  wholly independent bound checked at lines 156/161/186.
- `core/plan_safety.py:44-46` defines its own separate global caps: `max_steps=25`,
  `max_depth=15`, `max_high_risk_steps=3`, enforced only inside `validate_plan_graph()`.
- Actual current callers of `plan_safety` in the real (non-worktree, non-test) source tree:
  `core/mission_runner.py`, `core/continuous_cycle.py`, `capabilities/reflection.py` (only for
  `sanitize_lessons`/`render_lessons_block`, unrelated to the caps), `capabilities/demo_harness.py`,
  `capabilities/memory_documents_integration_harness.py`. `core/coordinator.py` only *mentions*
  `plan_safety` in comments/docstrings (lines 223, 382) — it does not import it.
- Not a demonstrated defect today: nothing currently assumes A2 plans automatically inherit
  `plan_safety`'s guarantees in a way that's been shown to fail. The gap is that anyone building on
  top of A2 later, assuming that inheritance exists, would be wrong.
- The A0-A5 pipeline overall remains `CLAUDE.md`'s own "PARTIALLY AUTHORIZED — §6 ONLY" status.

## Options

**(A) Wire `plan_safety.py`'s validation directly into `planner.py`'s `propose_plan()`/
`validate_plan()`/`run_planning_cycle()`**, so every A2-produced plan is structurally guaranteed to
satisfy the global caps before it can ever reach a downstream consumer. Consequence: a real
behavior change to A2's own contract; downstream consumers (`mission_runner.py`,
`continuous_cycle.py`) already separately validate via `plan_safety` today, so this would be a
second, earlier enforcement point, not a new one overall — likely low risk, but still a change to
a pipeline component under active governance review elsewhere in this repo's history.

**(B) Leave `planner.py` and `plan_safety.py` decoupled, and instead document the split explicitly**
(in `CLAUDE.md` and/or `planner.py`'s own module docstring) — stating plainly that `AuthorityEnvelope`
bounds are A2's own, independent guarantee, and that `plan_safety`'s global caps are enforced only
by A2's downstream consumers, not by A2 itself. Consequence: no code/behavior change; a
documentation-accuracy fix only.

## Director recommendation

No recommendation offered — this genuinely could go either way depending on whether Council wants
A2 itself to carry the guarantee or considers downstream enforcement (already happening today)
sufficient. Flagging both options neutrally.

## Requested ruling

Which option (A or B) is authorized, or a different disposition Council prefers. No implementation
will proceed until this ruling is recorded.
