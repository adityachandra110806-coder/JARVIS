# CR-3 — F-074: extract `MissionRunner`'s service-vs-action routing guarantee, or document the current fail-closed-by-construction behavior as sufficient?

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. The 2026-12-15 audit lists this council request as resolved but unmarked; this file does not record its resolution and must not be read as an open question. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

## Question

Should the guarantee that a `service`-bearing step can never reach an arbitrary-action dispatcher
be moved into `MissionRunner` itself (or somewhere else reusable), or is the current design —
where this guarantee lives only in `core/route_entrypoint.py`'s `RecoveryAwareDispatcher`, and any
other `MissionRunner` caller must reimplement it or lose it — acceptable given it is not currently
exploitable?

## Why a ruling is required

This touches a safety-critical dispatch boundary's architecture, not a bug fix. `MissionRunner` is
this repo's real, production gate-enforcement chokepoint (per `CLAUDE.md`'s own framing) — where
this guarantee should live is a design decision, not something the Director should self-select.

## Evidence

- `core/route_entrypoint.py:319-350` defines `RecoveryAwareDispatcher`, the only place in the real
  source tree that routes a step to `RecoveryExecutor` vs. an arbitrary dispatcher based on whether
  `service` is present.
- `core/mission_runner.py` itself contains no routing logic of its own — `_dispatch()` calls a
  single opaque injected callable (confirmed via full read).
- `capabilities/demo_harness.py:100-127` constructs `MissionRunner` with `LocalDispatcher` (which
  dispatches purely on `action`, including `run_python`, with no `service`/`RecoveryExecutor`
  concept) and passes no `health_check`.
- **Not currently exploitable**: `demo_harness.py` never sets `service` on any of its steps
  (grepped, zero matches), and `MissionRunner`'s own GATE 5 fails closed on any `service`-bearing
  step when `health_check is None` — which is `demo_harness.py`'s actual configuration today
  (`core/mission_runner.py:1049,1087-1094`).
- The latent risk: a *future* caller emitting a step with both a real `service` field and a real
  `health_check` would have GATE 1b/5's recovery checks correctly applied by `mission_runner.py`,
  but actual dispatch would go through `LocalDispatcher`'s arbitrary `action` surface rather than
  `RecoveryExecutor`'s closed `{start, stop, restart}` vocabulary — reaching capability
  `LocalDispatcher` was never reviewed for recovery semantics.

## Options

**(A) Extract the service-vs-action routing guarantee into `MissionRunner` itself** (or a shared
helper both `route_entrypoint.py` and any future caller must use), so it can never again be
forgotten by a new caller. Consequence: a real change to `MissionRunner`'s own dispatch contract —
this repo's production gate-enforcement chokepoint — needs careful review of every existing caller
(`route_entrypoint.py`, `demo_harness.py`, and any test harnesses) to confirm none breaks.

**(B) Leave the guarantee where it is (route_entrypoint.py only), and instead document the
constraint prominently** — e.g. in `MissionRunner`'s own docstring, stating explicitly that any
caller wiring both `service`-bearing steps and a `LocalDispatcher`-style arbitrary-action
dispatcher together must independently ensure the same routing split `RecoveryAwareDispatcher`
provides, or risk exactly this gap. Consequence: no code/behavior change; relies on the
already-confirmed fail-closed-by-construction property (`health_check is None` blocks any
`service`-bearing step) as the actual safety net, with the documentation making that reliance
explicit rather than implicit.

## Director recommendation

No recommendation offered — extracting a shared guarantee is the more defensively sound long-term
choice, but it's a real change to `MissionRunner`'s contract that deserves Council's own judgment
on whether the current fail-closed property is sufficient given nothing today actually combines
`service` + `LocalDispatcher`.

## Requested ruling

Which option (A or B) is authorized, or a different disposition Council prefers. No implementation
will proceed until this ruling is recorded.
