# A5 §6 Continuous-Cycle Driver: change record, fix1215 JV-REL-2243 / JV-REL-2263

**Authority**: `COUNCIL-fix1215-w3-RULING.md` item 15 (JV-REL-2243, FIX option (a), with unresolved
supervision terminal for the outer cycle) and `COUNCIL-fix1215-w6a-RULING.md` item 34 (JV-REL-2263,
FIX under JV-REL-2243, same commit and regression). Owner Decision 68 approves the W3 kernel sheet.
Ruled by: Council (delegated by Aditya). Second-person check: pending (Javed).

This record changes the §6 driver's stop conditions only. It does not change A5's overall
authorization status (PARTIALLY AUTHORIZED, §6 ONLY), does not activate A5, and does not touch
`core.coordinator`, `core.a5_gate`, `core.route_entrypoint`, `core.mission_runner` or the F-108
modules.

## Defect

Dispatch from `core/continuous_cycle.py` runs through `core.f108_supervision.supervise()`. A
`SystemHalted` inside the F-108 worker becomes a legacy result with `"halted": True`
(`core/f108_worker.py`), but no caller read `halted`; the supervisor usually reports the attempt
only as `uncertain`. The cycle mapped `uncertain` to `WITHHELD_AT_EXECUTE_RECHECK`, which was not
terminal, so `run_continuous_cycle()` started successor cycles and stopped only if a later
preflight saw HALT. That fails if the durable HALT write failed (F-099). The `CycleOutcome`
docstring still said `SystemHalted` "propagates uncaught", which stopped being true when dispatch
moved into the worker.

## Change (`core/continuous_cycle.py`)

1. New terminal outcome `CycleOutcome.HALTED`.
2. After an uncertain, legacy, escalated-with-attempt or otherwise non-dispatched worker result,
   the cycle re-reads the kill switch (`rt.kill_switch.status()`), fail closed: tripped or
   unreadable gives HALTED.
3. With a readable, clear switch: an unresolved result keeps `WITHHELD_AT_EXECUTE_RECHECK`, and a
   legacy or non-dispatched result keeps `PREFLIGHT_REFUSED`.
4. `WITHHELD_AT_EXECUTE_RECHECK` is added to `_TERMINAL_OUTCOMES` (w6a item 34). It covers every
   use of that outcome: the pre-dispatch fresh recheck, an UNKNOWN per-step eligibility peek, and
   unresolved F-108 supervision. No successor cycle starts; resuming is an operator decision.
   AUTHORITY-time `NOT_PROCEED` (A5 `UNAUTHORIZED`/`WITHHELD`) is unchanged and not terminal.
5. The stale `SystemHalted` docstring and the module "Stop conditions" section are corrected.

## Evidence

- New regression: `tests/test_rel2243_cycle_halt_recheck.py`, covering the tripped switch for four
  result shapes, an unreadable switch, an uncertain result with a clear switch and no durable HALT
  (WITHHELD, one cycle), a legacy result with a clear switch, and ordinary completed cycles that
  still run to `max_cycles`. Before the fix: 7 failed, 2 passed (the two negative controls).
- Strict xfail: `tests/test_continuous_cycle.py::test_f041_unknown_withheld_not_terminal_legacy_pin`
  isolates the one old assertion that WITHHELD was not terminal. The f041 test now asserts that
  both outcomes are terminal.

## Not done here (tracked elsewhere)

- Full worker -> launcher -> supervisor -> route HALTED propagation (exit 4): F-093 O2 v3
  (ruling item 15, option (b), not authorized now).
- JV-ARCH-853 (bounded `max_cycles`, minimum interval, occupancy check before planning) stays
  DEFERRED as an A5 activation precondition (w3 item 16).
