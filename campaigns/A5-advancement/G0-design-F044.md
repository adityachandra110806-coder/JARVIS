# G0 Design — F-044: real subprocess-kill restart test for `core.a5_gate.resume_after_restart`

**Status: design only. Implementation NOT authorized by this document.** `FINDINGS.md`'s F-044 row
(`FINDINGS.md:164`) disposes this as `OPEN — candidate for ordinary test-hardening... not itself an
ambiguous-contract question requiring a Council ruling before scoping, unlike F-041/F-042/F-043` —
so no scoping ruling is needed before this design is written, but per this campaign's Director/
Worker separation (Council's SS135-era ruling; see `project_a5_advancement_campaign` memory), the
Director still does not self-implement — this document is submitted alongside F-042 and the F-043
correction for one batched Council authorization before any Worker implementation begins.

## 1. Problem, re-verified

`tests/test_a5_gate.py:250-274`
(`test_resume_after_restart_reconstructs_streak_from_fresh_instances`) tests `resume_after_restart`
by: recording two `UNKNOWN` results via `evaluate_cycle()` against real db files, closing both
store objects (`ledger.close()`, `cs.close()`), then constructing *fresh Python objects pointed at
the same db files, in the same OS process* (comment at line 263: "simulates process restart"), and
asserting `resume_after_restart` correctly reconstructs the streak. This is a same-process
object-recreation simulation, not a real kill — unlike:
- `tests/test_a0_persistent_state.py` (real subprocess + real kill, per its own module docstring
  pattern shared with the file below),
- `tests/test_eligibility_streak.py:41-50`/`tests/_eligibility_streak_worker.py` (confirmed by
  direct read this session: real `subprocess.Popen`, worker hard-exits via `os._exit(137)`, main
  test process reopens fresh store objects against the same db files after the subprocess has
  actually died),
- `tests/test_a3_bounded_execution.py`/`tests/_a3_execute_worker.py` (same pattern for A3 mid-write
  death).

The risk this weaker proof leaves open is narrow (`resume_after_restart`/`current_streak` are pure
reads of durable SQLite state, already covered by real-restart tests for the underlying
`CampaignStateStore`/`DecisionLedger` layers elsewhere), but the test's own label ("simulates
process restart") overstates what it proves relative to this repo's own established convention.

## 2. Proposed design — mirrors `tests/_eligibility_streak_worker.py` exactly

New worker file `tests/_a5_gate_restart_worker.py`:

```python
"""
Killable subprocess worker for core.a5_gate restart verification (F-044).
Mirrors tests/_eligibility_streak_worker.py's pattern exactly: performs a
real A1 claim and records a sequence of evaluate_cycle() results against
real db files, then hard-exits (os._exit, a real process kill) immediately
after a specific call completes -- never a caught exception, never a
graceful shutdown.

argv: decisions_db_path cs_db_path objectives_path objective_id
      n_missing_path_cycles crash_after_index

Performs one real A1 claim via core.objective_selector.run_cycle() against
the given objectives_path, then calls evaluate_cycle() against a
guaranteed-missing objectives path n_missing_path_cycles times (producing
n_missing_path_cycles consecutive UNKNOWN results, matching the existing
same-process test's own setup). Hard-exits via os._exit(137) immediately
after the call at crash_after_index (0-based) completes, before recording
any further results.
"""
from __future__ import annotations

import os
import sys

from core.a5_gate import evaluate_cycle
from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger
from core.objective_selector import run_cycle


def main() -> int:
    decisions_db, cs_db, objectives_path, objective_id, n_cycles_s, crash_after_s = sys.argv[1:7]
    n_cycles = int(n_cycles_s)
    crash_after_index = int(crash_after_s)

    ledger = DecisionLedger(decisions_db)
    cs = CampaignStateStore(cs_db)
    run_cycle(ledger, objectives_path, "setup-cycle")

    missing_path = objectives_path + ".does-not-exist"
    for index in range(n_cycles):
        result = evaluate_cycle(ledger, cs, objective_id, missing_path)
        print(f"CYCLE {index} {result.verdict} {result.streak}", flush=True)
        if index == crash_after_index:
            os._exit(137)

    ledger.close()
    cs.close()
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

New test(s) in `tests/test_a5_gate.py`, added alongside (not replacing) the existing same-process
test — per this repo's disclosed-not-erased convention, the existing test stays and keeps proving
what it already proves; the new test adds the stronger, previously-missing proof:

```python
def test_resume_after_real_subprocess_kill_reconstructs_streak(tmp_path):
    """F-044: real subprocess hard-kill, not same-process object recreation --
    mirrors tests/test_eligibility_streak.py's real-restart methodology."""
    decisions_db = str(tmp_path / "decisions.db")
    cs_db = str(tmp_path / "cs.db")
    objectives_path = tmp_path / "objectives.json"
    _write_objectives(objectives_path, [{"objective_id": "O1", "eligible": True}])

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [
        sys.executable, str(WORKER),
        decisions_db, cs_db, str(objectives_path), "O1",
        "2", "1",  # 2 cycles total, hard-exit right after index 1 (the 2nd)
    ]
    proc = subprocess.run(
        argv, cwd=str(REPO_ROOT), env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 137, (proc.stdout, proc.stderr)  # real hard kill, not 0

    # Genuinely fresh instances in THIS process, opened only after the
    # worker process has actually terminated -- no simulation.
    #
    # Correction (2026-09-15, Independent Review of the Worker's implementation,
    # finding #4): both constructors must not sit before a single try/finally --
    # if CampaignStateStore(cs_db) raises after DecisionLedger(decisions_db)
    # already succeeded, fresh_ledger would leak (never closed); and if
    # fresh_ledger.close() itself raised inside a flat finally block,
    # fresh_cs.close() would never run. Nest the try/finally per resource so
    # each acquired handle is independently guaranteed to close regardless of
    # what the other one does. This gap was in this design document's own
    # original snippet, not something Worker deviated into while implementing it.
    fresh_ledger = DecisionLedger(decisions_db)
    try:
        fresh_cs = CampaignStateStore(cs_db)
        try:
            inherited = resume_after_restart(fresh_cs, "O1")
            assert inherited == 2
            assert is_objective_claimed(fresh_ledger, "O1") is True

            missing_path = str(objectives_path) + ".does-not-exist"
            r = evaluate_cycle(fresh_ledger, fresh_cs, "O1", missing_path)
            assert r.verdict is A5GateVerdict.STOPPED
            assert r.streak == 3
        finally:
            fresh_cs.close()
    finally:
        fresh_ledger.close()
```

`REPO_ROOT`/`WORKER` constants and `import os, subprocess, sys` at module level mirror
`tests/test_eligibility_streak.py:20-38` exactly (adding `WORKER = REPO_ROOT / "tests" /
"_a5_gate_restart_worker.py"` alongside the existing imports at the top of `test_a5_gate.py`).

## 3. Why this avoids cross-process SQLite contention

Unlike a design where the main test process holds the db open while spawning the worker, this
design has the **worker perform its own claim and both `evaluate_cycle` calls single-process, then
exit** — the main test process only opens `DecisionLedger`/`CampaignStateStore` against the same
files *after* `subprocess.run()` has returned (i.e., after the worker process has actually
terminated). There is never a moment where two processes hold these db files open concurrently,
avoiding the SQLite locking class of complication `core/decision_ledger.py`'s own concurrency
hardening (F-014) exists to handle for a different, genuinely-concurrent scenario — this test
doesn't need that machinery because it is deliberately sequential (spawn, wait for real death,
reopen), matching `tests/test_eligibility_streak.py`'s own crash tests exactly.

## 4. Proposed acceptance checks

1. `proc.returncode == 137` — the real, verifiable hard-kill signature (as
   `tests/_eligibility_streak_worker.py`'s own worker also uses), proving death did not go through
   `ledger.close()`/`cs.close()`.
2. The new test's post-restart assertions match the existing same-process test's assertions exactly
   (`inherited == 2`, `is_objective_claimed(...) is True`, `r.verdict is A5GateVerdict.STOPPED`,
   `r.streak == 3`) — same behavioral contract, proven under a strictly stronger condition.
3. Full hermetic suite unchanged aside from the one new test file and one new test.
4. The existing same-process test is left in place, unmodified — this is additive hardening, not a
   replacement (consistent with this repo's "preserve, don't erase historical claims" convention).

## 5. Disposition

**`FIXED` / CLOSED (2026-09-15).** Council authorized implementation; Worker implemented it exactly
as designed (`tests/_a5_gate_restart_worker.py` + `tests/test_a5_gate.py`'s
`test_resume_after_real_subprocess_kill_reconstructs_streak`, additive only, existing test
preserved). Independent Review found and Worker fixed one low-severity resource-cleanup
exception-safety gap (see the corrected code block in §2 above, now nesting `try`/`finally` per
resource). Director independently ran the tests directly, twice, with a clean 15-passed/0-failed
result each time. A second Independent Review round confirmed the fix's logic correct by inspection
(execution blocked only by a known reviewer-sandbox environment limitation). **Council ruled this
evidence sufficient and closed F-044** — see `FINDINGS.md`'s F-044 row for the full closure record.
