# G1 Review — T1-C (KillSwitch fail-closed fix, F-007)

- **Cluster:** T1-C
- **Commit reviewed:** `fbb55bb`
- **Implementing agent:** Claude (Director) — directly, not via Codex/Worker. Recorded per the Human Principal's 2026-09-10 instruction that this deviates from the campaign order's intended Council→Claude→Codex→Fablefy role split for this specific cluster; subsequent clusters route implementation through Codex via `/route`.
- **Implementation model/provider:** Claude Sonnet 5 (Anthropic)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), invoked as a fresh subagent with no inherited context or implementer reasoning
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT` (reviewer's own explicit statement; fresh agent, no prior exposure to this codebase or to the implementer's reasoning)

## Verdict: PASS

The claimed bug was real (independently reproduced via the reviewer's own throwaway script against both the pre-fix and post-fix `core/safety.py`, not by trusting the repo's own test), the fix genuinely closes it, and the committed regression test validates the fix with no weak-assertion escape hatch. No regressions beyond the 5 known pre-existing failures.

## Findings (none blocking; all recorded for follow-up)

1. **Medium, pre-existing, not introduced by `fbb55bb`.** Two sibling instances of the same `os.path.exists()`-swallows-`PermissionError` pattern remain unfixed: `core/safety.py:204` (`KillSwitch.enforcement_report()`) and `security/scope_guard.py:266` (`ScopeGuard.enforcement_report()`). Both are diagnostic/self-report functions, not blocking gates, but both can cause `enforcement_report()` to silently omit a target it genuinely could not examine — directly relevant to **F-006**. Folded into T1-D scope below.
2. **Low, informational.** Ten `.worktrees/*` branches still carry the pre-fix vulnerable `core/safety.py`. Not a defect in `fbb55bb` (separate branches); recorded as residual risk if any of those branches is ever merged forward or used to start a daemon.
3. **Design question, explicitly out of F-007's scope.** `KillSwitch`'s pre-existing one-way process latch converts a *transient* stat error (momentary I/O hiccup, a mid-hardening-script permission window) into a *permanent*, restart-only halt for the process's lifetime — correct per the fix, but an availability/DoS-shaped tradeoff that has never been explicitly recorded as an accepted risk. New finding, added to FINDINGS.md as F-034 (out of Tranche 1 scope; routed for Council awareness, not a blocker on this review).

## Disposition

F-007: `FIXED`. F-006 updated to reference the two sibling instances found (still `OPEN`, T1-D scope, not expanded beyond what was already planned). New finding F-034 added, `OPEN`, out-of-tranche, informational Council routing recommended (not a stop condition).
