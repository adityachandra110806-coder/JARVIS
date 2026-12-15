# CR-4 — F-075: extract the four independent path-containment implementations into one shared helper, or accept the current self-aware duplication as documented risk?

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. The 2026-12-15 audit lists this council request as resolved but unmarked; this file does not record its resolution and must not be read as an open question. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

## Question

Should the four independently-implemented symlink/traversal-escape containment checks
(`realpath()` + `commonpath()`) across `security/scope_guard.py`, `core/executor.py`,
`core/codex_cli_dispatcher.py`, and `capabilities/local_dispatcher.py` be consolidated into one
shared helper, or is the current duplication — self-aware, each site commented as mirroring "the
same strong-validation approach" elsewhere — an acceptable, documented risk?

## Why a ruling is required

This is a cross-cutting change touching four separate modules simultaneously, several of which are
security-boundary code (`scope_guard.py` specifically governs write protection for governance
files). The campaign order's own section 7 explicitly says not to bundle a change like this with
ordinary isolated fixes, and a change to shared security-boundary logic is exactly the kind of
decision this Director should not self-select.

## Evidence

- Four confirmed independent implementations: `security/scope_guard.py` `check_path`/`ScopeGuard`
  (realpath calls at lines 123, 126, 132, 145); `core/executor.py` `_resolve_sandbox_target`
  (lines 112-128, realpath + `commonpath` at 125-128); `core/codex_cli_dispatcher.py` workdir/
  app_root check (lines 197-198, realpath only — no `commonpath` in this one specifically, making
  it structurally the simplest of the four); `capabilities/local_dispatcher.py` `_confine` (lines
  403-408, realpath + `commonpath` at line 260).
- Each carries its own comment acknowledging it mirrors the same approach elsewhere (e.g.
  `local_dispatcher.py:35`, `core/executor.py:12-13`) — the duplication is deliberate and
  disclosed, not hidden.
- No propagation mechanism exists: a correctness fix discovered in one (the finding cites
  `_confine`'s own Windows extended-path-prefix edge-case handling as an example of something the
  other three don't have) has nothing enforcing it reaches the others.
- `core/codex_cli_dispatcher.py`'s implementation notably lacks `commonpath` entirely, unlike the
  other three — worth Council's attention as a possible existing asymmetry, not just a future risk.

## Options

**(A) Extract a single shared containment helper** (e.g. in `security/` or a new small module) that
all four call sites use. Consequence: touches four modules across two different subsystem
boundaries (H0 safety gates and the capabilities layer) in one change; requires careful review that
each site's specific behavior (e.g. `codex_cli_dispatcher.py`'s missing `commonpath` check) is
either preserved intentionally or upgraded deliberately, not silently changed by the consolidation.

**(B) Leave the four implementations independent, and instead strengthen the existing
self-documentation** — e.g. a shared comment template or a cross-reference note in each of the
four files pointing at the other three, plus explicitly recording in `FINDINGS.md`/`CLAUDE.md`
that any future correctness fix to one must be manually checked against the other three.
Consequence: no code/behavior change; the propagation-gap risk remains, now more visibly
documented.

## Director recommendation

No recommendation offered given this touches security-boundary code in `security/scope_guard.py`
specifically — this is squarely a decision for Council's own judgment on acceptable risk versus
consolidation cost.

## Requested ruling

Which option (A or B) is authorized, or a different disposition Council prefers. No implementation
will proceed until this ruling is recorded.
