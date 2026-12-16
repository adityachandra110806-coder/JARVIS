# CR-1 — F-060: wire `resume_after_restart()` into the A5 driver, or leave it as a tested-but-unwired exception path?

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. The 2026-12-15 audit lists this council request as resolved but unmarked; this file does not record its resolution and must not be read as an open question. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

## Question

Should `core/a5_gate.py`'s `resume_after_restart()` be wired into the real A5 driver
(`core/continuous_cycle.py` and/or `core/coordinator.py`), or should it remain documented as an
intentionally-unused, unit-tested-only exception path?

## Why a ruling is required

This is a driver-wiring design decision that touches A5 §11's own "sole exception" language for
post-restart streak reconstruction, not a bug fix. The Director does not self-select A5 driver
architecture.

## Evidence

- `core/a5_gate.py:285` defines `resume_after_restart()`, documented as "the sole exception
  Section 11 permits" for post-restart eligibility-streak reconstruction.
- `core/continuous_cycle.py:105` imports only `A5GateVerdict, evaluate_cycle, peek_eligibility`
  from `core.a5_gate` — not `resume_after_restart`.
- `core/coordinator.py:75` imports only `A5GateResult, A5GateVerdict, evaluate_cycle`.
- Repo-wide grep for `resume_after_restart` finds only its own definition, its own docstring
  mentions, and `tests/test_a5_gate.py` — zero production call sites.
- The actual driver instead relies exclusively on `evaluate_cycle()`'s own fresh CAS read on every
  cycle, which independently re-derives eligibility rather than trusting any restart-reconstructed
  streak value.
- Not unsafe as currently wired — `resume_after_restart()`'s absence from the driver means the
  driver never trusts a potentially-stale reconstructed value; the function is simply inert.

## Options

**(A) Wire `resume_after_restart()` into the driver's startup path**, so post-restart streak state
is explicitly reconstructed once at startup rather than relying purely on `evaluate_cycle()`'s
per-cycle fresh read. Consequence: introduces a new startup-time code path into a currently
minimal driver; requires deciding exactly when/how it's called relative to the first `evaluate_cycle()`
invocation, and what happens if reconstruction and the first fresh read ever disagree.

**(B) Leave `resume_after_restart()` unwired, and instead correct its own docstring/A5 §11 language**
to state plainly that the "sole exception" is implemented but not currently invoked in production,
with `evaluate_cycle()`'s per-cycle fresh CAS read serving as the actual, sufficient mechanism.
Consequence: no code/behavior change; purely a documentation-accuracy fix; leaves the tested
function as dead code from a production-reachability standpoint, which is itself worth disclosing
explicitly rather than leaving implicit.

**(C) Remove `resume_after_restart()` entirely** if Council judges `evaluate_cycle()`'s own
mechanism fully supersedes it and the function serves no ongoing purpose. Consequence: deletes
tested code; would need to confirm nothing else (a future operator-facing status tool, per the
original finding's own caution) is expected to depend on it.

## Director recommendation

Option (B) is the lowest-risk choice given the A0-A5 pipeline's current "PARTIALLY AUTHORIZED —
§6 ONLY" status (per `CLAUDE.md`) — wiring new startup logic into an inactive pipeline seems like
unnecessary scope for a documentation-accuracy finding. This is a recommendation only, not a
selection.

## Requested ruling

Which option (A, B, or C) is authorized, or a different disposition Council prefers. No
implementation will proceed until this ruling is recorded.
