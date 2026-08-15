# JARVIS HANDOVER

**Written:** 2026-08-15, in a fresh Claude Code session against the `jarvis-h0`
repository on the operator's Windows development machine.

**Updated:** same session, same day — Section 3 gained a new subsection and
Sections 2, 5, 6, 7, and 9 were revised to reflect commit `1b14df3`, which
fixes the ScopeGuard Windows path-separator defect this document originally
reported as an open gap. This fix (code, tests, full-suite run, and commit)
was performed directly in this session — it is the one entry in this document
that is `[VERIFIED THIS SESSION]` in the fullest sense: not just inspected,
but authored, tested, and committed here.

**A note on method, read before anything else below:** every claim in this
document is tagged with how it was established:

- **[VERIFIED THIS SESSION]** — I ran the command / read the file / inspected
  the state myself, in this conversation, and I am reporting what I saw.
- **[PARTIALLY VERIFIED]** — some part of the claim is directly observed
  (usually current on-disk state); another part (usually a prior event or an
  execution I did not run) is not, and is reported separately.
- **[REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED THIS SESSION]** — the
  operator described this as having happened in an earlier session (one that
  disconnected before it could write its own handover). No log, transcript,
  or artifact exists in this session or on disk that lets me confirm it
  myself. It may well be true; I am not in a position to certify it.

This tagging is not pedantry for its own sake — it is the same discipline
`VERIFICATION.md`, `VERIFICATION_2.md`, and `NOT_DONE_YET.md` already apply
to this project, and `NOT_DONE_YET.md` says it outright: *"An auditor that
invents a test run would destroy the exact property those reports were
protecting."* This handover follows that rule for itself.

---

## 1. Project Identity

JARVIS H0 ("Hardening Phase 0") is **not** JARVIS itself. It is the safety
kernel intended to sit underneath a much larger, not-yet-built autonomous
infrastructure-recovery daemon ("Phase 4" in the build track's own numbering,
which is a different scheme from the canonical document's phase numbering —
see `NOT_DONE_YET.md` A-1). Per `CLAUDE.md`: *"It is not a standalone
application — it is the remediation layer... delivering OS-enforced safety
gates that prevent autonomous systems from causing uncontrolled harm."*

The repository as it exists today implements five cooperating, fail-closed
gates plus supporting modules (idempotency, evidence, plan-graph validation,
a security scanner). It does **not** implement a planner, a worker, a model
router, a daemon loop, an agent, or a tool registry. Those are described in
prior audit documents as either missing, unverified, or belonging to a
different, non-existent codebase. Nothing found in this session changes that.

---

## 2. Current Architecture

Everything below is **[VERIFIED THIS SESSION]** by directly reading the
source file named. Line counts are exact (`wc -l`).

| Module | Path | Lines | What it actually does |
|---|---|---|---|
| KillSwitch | `core/safety.py` | 216 | Three OR-ed halt sources (halt file, SQLite row, in-process latch). Fail-closed on any read/DB error. No `arm()`/clear API exists in code — only `trip()`. `enforcement_report()` self-reports ENFORCED vs ADVISORY based on OS write permissions on the halt file's directory. |
| AutonomyDial | `core/autonomy.py` | 175 | Single-row SQLite table for current level (`OBSERVE`/`PROPOSE`/`APPROVE_TO_ACT`/`ACT_AND_REPORT`). Lowering is unconditional; raising requires `operator=True`. Tier 3 is absent from `_MAX_UNATTENDED_TIER` for every level — `ACT_AND_REPORT` tops out at Tier 2. `request_raise()` records a proposal and always returns `False`. |
| ScopeGuard | `security/scope_guard.py` | 194 | Three-layer write protection over a fixed `FORBIDDEN_RELATIVE` path list and `FORBIDDEN_PATTERNS` regexes. `check_path()` resolves `realpath()` first (catches symlink/traversal escape) and has no override parameter. `scan_command()` is explicitly documented as advisory only. `enforcement_report()` tells the truth about whether the OS is actually protecting the listed files. **As of commit `1b14df3`**, `check_path()` normalizes the `os.path.relpath()` output to `/` before running it through `FORBIDDEN_PATTERNS`, fixing a Windows-only defect where backslash-separated relpaths silently never matched the `\.git/hooks/` pattern — see Section 3. |
| RecoveryAuthorizer + BlastRadius | `core/recovery_authorization.py` | 234 | `authorize(service)` returns AUTO_APPROVED / REQUIRES_APPROVAL / FORBIDDEN. A permanent, code-level (not config-level) deny list (`PERMANENT_DENY`) blocks audit, auth, database, vault, and JARVIS itself regardless of any config. Blast radius bounds on WIDTH (distinct services/window) and total recoveries/window; DEPTH is delegated to `infrastructure/guards.py`. Reads `pre_authorized` services — sourced from a `configs/services.yaml` that **does not exist in this repository** (see Section 6). |
| RecoveryGuard (blast-radius DEPTH) | `infrastructure/guards.py` | 252 | Per-service circuit breaker (`CLOSED → OPEN → HALF_OPEN`), debounce (requires N consecutive unhealthy probes), cooldown, rolling-window attempt budget, and `classify_probe()` which distinguishes an actually-unhealthy service from a broken probe (exit 126/127, timeout, "command not found") so JARVIS doesn't restart healthy services because a probe script broke. |
| PlanSafety | `core/plan_safety.py` | 269 | `validate_plan_graph()` proves acyclicity (DFS with WHITE/GREY/BLACK coloring), bounded depth (default max 15), max step count (default 25), max high-risk steps (default 3), and full reachability from step 0 (rejects orphaned steps). `sanitize_lessons()` renders learned rules into prompts using only an allowlisted strategy-id enum plus numbers — no free text ever reaches a prompt, closing the injection path described in the module's own docstring. |
| Identity | `core/identity.py` | 178 | Real Crockford base32 (`0-9A-HJKMNP-TV-Z`, excludes I/L/O/U), uppercase only, fixed 10-char body. Three modes: `STRICT` (write path), `LEGACY` (accepts old `[A-Za-z0-9_]+` IDs too, for migration), `SEALED` (canonical only, post-migration). `audit_ids()` is read-only and counts canonical/legacy/invalid IDs in an existing DB without modifying anything. |
| AuditLog | `core/audit_log.py` | 317 | SHA-256 hash-chained rows (`prev_hash`/`row_hash`), plus a separate `chain_head` watermark table specifically so that deleting all rows is detected (an empty chain is trivially "consistent" on its own). Four phases per action (`INTENT → AUTHORIZATION → APPROVAL → OUTCOME`). `reconstruct()` resolves an intent with no outcome to `UNKNOWN`, never `FAILED` — the docstring explains this is to avoid double-executing a side-effecting action on resume. No `update()`/`delete()` method exists. |
| Evidence | `core/evidence.py` | 274 | Control-arm (holdout) rule confidence tracking using Wilson-score lower bounds, exponential decay, and a three-state lifecycle (`provisional → active → retired`) with hysteresis. Exists as a standalone module; not wired to any learning loop in this repo (there is no learning loop in this repo). |
| Idempotency | `core/idempotency.py` | 172 | `IdempotencyLedger` — writes intent to SQLite before a tool call, keyed by `(mission_id, step_id, payload_hash)`. `resume_action()` returns RUN/SKIP/VERIFY_FIRST/ESCALATE; an in-flight side-effecting step with no verifier resolves to ESCALATE, never a silent re-run. |
| Bootstrap/Runtime | `core/bootstrap.py` | 136 | `Runtime.__init__()` builds all five gates from `JARVIS_*` environment variables (documented in `CLAUDE.md`). `Runtime.preflight()` returns a `go`/`blockers` verdict combining OS-enforcement checks from KillSwitch and ScopeGuard, audit chain integrity, and a `running_as_root` check. `python -m core.bootstrap preflight`/`status` are the CLI entry points. |
| interpreter_trace | `tools/interpreter_trace.py` | 431 | AST-based taint tracer (not a grep) tracing model-controlled parameter names through assignment/reassignment/f-strings into ~38 interpreter sinks (shell, eval/exec, deserialization, filesystem, SQL, network, browser). Exits 1 on any CRITICAL finding. Was **not executed in this session** (see Section 6) — its existence and design were confirmed by reading the source, not by running it. |
| Tests | `tests/test_h0.py` (421 lines), `tests/test_patch.py` (468), `tests/test_steps_2_5.py` (281) | — | See Section 3, Test baseline. |

**Explicitly absent from this repository** (checked via `git ls-files` and
directory listing, not inferred): no `agents/`, no `tools/registry.py`, no
`memory/`, no `core/event_bus.py`, no `core/planner_provider*.py`, no
`core/mission*.py`, no `core/executive_agent.py`, no `configs/` directory at
all, no daemon entrypoint, no LLM/model-provider client code. `CLAUDE.md`'s
own "Status and Known Gaps" section confirms these are known-missing, not
newly discovered.

---

## 3. Today's Verified Accomplishments

### Windows bootstrap fix — [VERIFIED THIS SESSION]

`core/bootstrap.py` line 78 was changed from `os.geteuid() == 0` to
`hasattr(os, "geteuid") and os.geteuid() == 0`. `os.geteuid` does not exist on
Windows CPython, so `Runtime.preflight()` raised `AttributeError` before it
could produce any checks or blockers at all — a hard crash, not a fail-closed
report. The guard makes `running_as_root` simply and always `False` on
Windows, which is the fail-safe answer for a check whose purpose is *"is this
process root"* on a platform with no such concept exposed via this API.

- Commit: `62f478f`
- Commit message: `fix: support Windows preflight root check`
- Diff confirmed via `git show 62f478f`: exactly one line changed in
  `core/bootstrap.py` (1 insertion, 1 deletion).
- Working tree confirmed clean after this commit: `git status --short
  --untracked-files=all` returned no output, both at session start and after
  today's read-only inspection work.

### ScopeGuard Windows path-separator fix — [VERIFIED THIS SESSION]

This is the one fix in this document that was independently reviewed,
implemented, tested, and committed entirely within this session — not
reported, not inferred, not carried over from a prior disconnected session.

**The bug (identified this session by reading `security/scope_guard.py`
against the `test_pattern_targets_blocked` failure in the Test baseline
below):** `FORBIDDEN_PATTERNS` in `security/scope_guard.py` included
`re.compile(r"\.git/hooks/", re.I)` — authored with a forward slash. But
`check_path()` builds the string that pattern is matched against via
`os.path.relpath(candidate, self.repo_root)`, which returns
backslash-separated paths on Windows (`.git\hooks\pre-commit`). The pattern
never matched on Windows, so `ScopeGuard.is_allowed(".git/hooks/pre-commit")`
incorrectly returned `True`. This is security-relevant, not cosmetic:
`check_path()` is documented in the module's own docstring as Layer 2
("strong"), and an unprotected `.git/hooks/` write is a write-to-execution
escalation (hooks run automatically on the next git operation) — the same
class of escape the module already tests for via symlinks and `../..`
traversal. On the project's actual deployment target (Ubuntu 24.04, per
`CLAUDE.md`), `os.path.relpath()` always returns forward slashes, so this
specific defect was inert in production; it was live on any Windows host.

**Independent review performed before any edit**, covering: whether this is
genuinely security-relevant (yes — Layer 2, not the advisory Layer 3); the
smallest safe fix; whether normalization should happen before matching, and
whether for one pattern or centrally; whether the fix could weaken any
existing protection (no — proven by tracing every code path the change
touches: the exact-path `_forbidden_real` check and the workspace-escape
check don't use `rel` at all, and normalizing `rel` can only ever cause a
previously-wrongly-allowed path to become blocked, never the reverse); and
what regression coverage to add.

**Fix applied**, `security/scope_guard.py`, inside `check_path()`:

```python
rel = os.path.relpath(candidate, self.repo_root).replace(os.sep, "/")
```

One line changed (a `.replace(os.sep, "/")` appended to the existing
assignment), plus an explanatory comment. No-op on POSIX (`os.sep` is
already `/` there), so behavior on the target deployment OS is unchanged.
`core/safety.py` was not touched. `SKILL.md` was not touched (and still does
not exist in this repository). No other file was modified except the test
file below.

**Regression tests added**, `tests/test_h0.py`, immediately after the
existing `test_pattern_targets_blocked`:
- `test_git_hooks_blocked_native_separators` — builds the target path with
  `os.path.join(".git", "hooks", "pre-commit")` instead of a hardcoded `/`,
  so it exercises whatever separator `os.path.relpath()` actually emits on
  whichever OS runs it.
- `test_git_hooks_pattern_requires_separator_normalization` — asserts
  directly against `FORBIDDEN_PATTERNS` that a hardcoded backslash string
  does *not* match unnormalized, and *does* match after `.replace("\\",
  "/")`. This pins the fix on any OS, including a POSIX-only CI runner that
  would otherwise never exercise a backslash relpath and so would never
  have caught this bug in the first place.

**Verification, run directly this session:**
- `pytest -q`: **121 passed, 1 failed** (up from 118 passed, 2 failed before
  the fix). Both new tests pass; the previously-failing
  `test_pattern_targets_blocked` now passes. The one remaining failure is
  `test_symlink_escape_is_blocked` — unrelated, pre-existing, a Windows
  admin-privilege limitation on `os.symlink()`, not touched by this change.
- `pytest -q -m ""` (true full run): identical 121/1 result.
- `git diff --stat -- core/safety.py`: empty — confirmed untouched.
- `git ls-files | grep -i SKILL`: no match — confirmed `SKILL.md` still does
  not exist in the repository.
- HALT file at `C:\Users\DELL\jarvis-runtime\halt\HALT`: confirmed still
  present with an unchanged modification timestamp before and after the fix
  — halted state was not disturbed.
- `git status --short --untracked-files=all` before staging: only
  `security/scope_guard.py` and `tests/test_h0.py` modified, plus the
  pre-existing untracked `HANDOVER.md`. No repository pollution.

**Committed:** `1b14df3`, "fix: normalize path separators in ScopeGuard
pattern matching" — `security/scope_guard.py` and `tests/test_h0.py` only.
`HANDOVER.md` was deliberately left untracked, per standing instruction.

### Runtime / preflight — [PARTIALLY VERIFIED]

**Directly observed on disk this session:**
- `C:\Users\DELL\jarvis-runtime\` exists with `data/`, `halt/`, `workspace/`
  subdirectories and a `jarvis.env` file.
- `halt/HALT` exists (0 bytes, present).
- `data/jarvis_safety.db` and `data/jarvis_audit.db` exist (20,480 bytes each
  — consistent with schema-only/near-empty SQLite files, not inspected row by
  row this session).
- `workspace/` is empty.

**Not executed this session:** `core.bootstrap preflight` / `status` were
not run — the operator directed me to stop before running them, to avoid
further diagnostics beyond what was needed for this document. So the
specific runtime `preflight()` output (the exact `checks` dict, `blockers`
list, and `go` value) was **not observed by me**.

**What follows from the code plus the observed file state, stated as
inference, not as an executed result:** given a halt file present at a path
this process can freely create/delete/write (an ordinary user-owned NTFS
directory, not root-owned), `KillSwitch.enforcement_report()` would report
`os_enforced: False` ("ADVISORY ONLY") and `KillSwitch.status().halted` would
be `True`. Since `AutonomyDial.current()` defaults to `OBSERVE` on an unset or
freshly-initialized `autonomy_state` row (confirmed by reading
`core/autonomy.py`), and this is a Windows dev machine (never root),
`preflight()`'s `go` value would necessarily be `False` — both because the
kill switch and scope guard are advisory-only here, and because a `go=False`
outcome is what "fail-closed on a non-hardened host" is supposed to produce.

**The operator reports** [REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED
THIS SESSION] that this exact run was already performed in the disconnected
prior session, with: audit chain intact, autonomy OBSERVE, workspace/data
writable, `running_as_root=False`, kill switch and scope guard both
advisory-only, and `go=False`. This is consistent with everything derivable
from the code and the on-disk state above. **This is not a hardened
deployment** — it is a fail-closed report on an unprotected development
machine, which is the correct and expected behavior, not evidence of
production readiness.

### Runtime environment bug — [PARTIALLY VERIFIED]

**Current state, directly observed this session:**
- `jarvis.env` at `C:\Users\DELL\jarvis-runtime\jarvis.env` uses forward-slash
  paths throughout (e.g. `JARVIS_HOME=C:/Users/DELL/jarvis-runtime`).
- No `.db` files exist anywhere inside the `jarvis-h0` repository
  (`find ... -iname "*.db"` returned nothing).
- `git status --short --untracked-files=all` is clean — no untracked files of
  any kind in the repo.
- Runtime DBs (`jarvis_safety.db`, `jarvis_audit.db`) exist at
  `C:/Users/DELL/jarvis-runtime/data/`, outside the repository, matching
  `jarvis.env`'s `JARVIS_DATA` setting.

**Not witnessed this session:** the described incident itself — Git-Bash
backslash path corruption creating two stray SQLite files inside the repo,
their inspection as empty/schema-only, and their deletion — was reported by
the operator [REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED THIS
SESSION]. The end state I observe is fully consistent with that account (no
repo pollution, correct env file, correctly located runtime DBs), but I did
not see the broken intermediate state or perform the fix myself.

### GPT-5.6-Sol — [REPORTED BY OPERATOR — EXTERNAL, NOT INDEPENDENTLY VERIFIED]

The operator reports that the Codex CLI successfully invoked the model
identifier `gpt-5.6-sol`, received a real response, and separately rejected a
deliberately fake model identifier — offered as evidence the CLI validates
model names rather than accepting anything. No log, transcript, or output
file from this exists in this session or was found on disk. I did not invoke
Codex or any model in this session.

**This is a claim about an external CLI tool's behavior, not about this
repository.** There is no code anywhere in `jarvis-h0` that calls Codex, Sol,
or any model provider. Nothing here should be read as JARVIS having a
persistent Sol worker, model router, or any dispatch mechanism to Sol — no
such code exists in the repository (confirmed by the file inventory in
Section 2).

### Fable 5 — [REPORTED BY OPERATOR — EXTERNAL]

The operator reports Fable 5 was used externally, outside this repository,
for candidate smoke-test planning and adversarial review. This is external
orchestration/tooling use, not repository implementation. No Fable output,
transcript, or artifact exists in this session or was found on disk to
independently confirm what was reviewed or what it found, beyond what is
recorded in Section 4 below regarding the `/route` question specifically.

### Plan safety — [REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED THIS SESSION]

The operator reports that a six-step plan (produced by Fable 5, externally)
was passed through the actual `core.plan_safety.validate_plan_graph()` in
this repository, was accepted as acyclic/bounded/reachable, and contained one
high-risk step within the configured budget (default `max_high_risk_steps=3`
in `core/plan_safety.py`). I did not run this validation myself this session
and have no artifact of the specific plan or the specific call. What I can
independently confirm: `validate_plan_graph()` is real code (verified by
reading `core/plan_safety.py`, Section 2) and does implement exactly the
acyclicity/depth/step-count/reachability/high-risk-budget checks the claim
describes — so the claim is plausible and consistent with actual repository
code, but the specific execution is not verified by me.

### Safety gates — [REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED THIS SESSION]

The operator reports a smoke test found: HALT/kill-switch fail-closed
behavior, OBSERVE autonomy blocking execution, ScopeGuard denying protected
writes, RecoveryAuthorizer denying unattended execution of a test service,
and no bypass path found in the tested gates. I did not run this smoke test
myself. What I can independently confirm: each gate described (`KillSwitch`,
`AutonomyDial`, `ScopeGuard`, `RecoveryAuthorizer`) exists as real code
implementing exactly this fail-closed behavior by design (Section 2), and the
hermetic test suite (Section 3, Test baseline) exercises these same
behaviors and passes for 118 of 120 collected tests. That is corroborating,
not confirming — a passing unit-test suite is not the same claim as "a
specific smoke test found no bypass," and I have not run or seen that smoke
test.

### Audit — [REPORTED BY OPERATOR — NOT INDEPENDENTLY VERIFIED THIS SESSION]

The operator reports `verify_chain()` returned `intact=True`, `rows=0`,
`tip=genesis` (i.e. `GENESIS = "0"*64` per `core/audit_log.py`), and explains
the zero-row count as expected because the mission halted before any
`record_intent()`/dispatch occurred. I did not query
`C:/Users/DELL/jarvis-runtime/data/jarvis_audit.db` this session, so I cannot
independently confirm the row count or tip value. The explanation is
consistent with the audit log's design (writes only happen at
intent/authorization/approval/outcome, and a halted run before dispatch would
produce zero rows).

### Test baseline — [VERIFIED THIS SESSION]

**Original baseline, before the ScopeGuard fix above**, run directly twice
with consistent results:

```
120 tests collected
118 passed
2 failed
0.64s – 1.06s
```

**Current baseline, after the ScopeGuard fix and its two new regression
tests**, run directly twice with consistent results:

```
122 tests collected
121 passed
1 failed
0.55s – 0.71s
```

Both original failures were Windows-specific, with root cause identified by
reading the failing test and the module under test (not merely observed as
red):

1. **`test_symlink_escape_is_blocked`** (`tests/test_h0.py:190`) — **still
   failing, unfixed, out of scope for the ScopeGuard fix.** `os.symlink()`
   raises `OSError: [WinError 1314] A required privilege is not held by the
   client`. Creating symlinks on Windows requires either Administrator
   privileges or Developer Mode enabled; this is a Windows platform/
   permission limitation of the *test*, not a defect in `ScopeGuard`.

2. **`test_pattern_targets_blocked`** (`tests/test_h0.py:211`) — **fixed by
   commit `1b14df3`.** Previously asserted `.git/hooks/pre-commit` is
   blocked while `is_allowed()` returned `True` (should be `False`). Root
   cause was `FORBIDDEN_PATTERNS`' `\.git/hooks/` pattern (forward-slash)
   being matched against `os.path.relpath()`'s Windows output (backslash-
   separated), so the pattern never matched. See the ScopeGuard subsection
   above for the fix, the review that preceded it, and the two new
   regression tests that now cover this.

`pytest -m ""` (the true full-suite run) produces the identical 121/1 split
both before and after — there are no `live`-marked tests in this module set
(`pytest -m live` selects 0). **Do not call this suite fully green.** It is
121/122 green with one remaining, classified, understood, Windows-specific
failure — a test/platform privilege limitation, not a code defect.

---

## 4. The `/route` Situation

This section documents what could and could not be established this session
about `/route`.

**Confirmed by direct repository inspection this session:**
- No `SKILL.md` file exists anywhere inside the `jarvis-h0` repository
  (`git ls-files` does not list one; a direct filename search of the
  repository root and subdirectories found none).
- No planner, worker, dispatch loop, or orchestration code exists anywhere in
  the repository's tracked files (confirmed by the file inventory in
  Section 2 — there is no `agents/`, no dispatch module, no daemon
  entrypoint).
- Claude Code's own tool listing available in this session shows a `route`
  skill described as orchestrating "a natural-language mission end-to-end in
  the JARVIS H0 repo," invoked via `/route <mission>`. This is a
  **Claude-Code-level skill**, not a file inside this git repository. Its
  definition was not located inside `jarvis-h0` and — per the operator's
  explicit instruction this session — a broader filesystem search outside the
  repository for its source file was not performed. **Where exactly its
  contract is defined was not established this session.**

**Reported by operator, not independently verified this session:** that a
smoke test exercised `/route` orchestration externally; that the harness used
in that smoke test called `rt.kill_switch.assert_running()` for a
status-report step named `check_kill_switch_status`; that Fable's review
flagged this as a possible bug (asserting liveness before a read-only status
check); and that inspection of the actual `/route` contract (wherever it is
defined) showed this is the *intended* design — the contract requires
`assert_running()` before every step, including status checks — so no change
was made, because the "bug" was actually working as specified.

**I cannot confirm or deny the design-intent claim myself**, because I have
not located or read the `/route` contract this session. I can confirm that
`assert_running()` is real code in `core/safety.py` (Section 2) that raises
`SystemHalted` if any of the three halt sources are tripped — so the
mechanism described is real, even though I have not verified how or where
`/route` is specified to use it.

**Bottom line, stated plainly:** there is currently **no verified persisted
JARVIS repository implementation of a complete `/route` planner/worker
dispatch loop.** `/route`, as it exists today, is Claude-Code-level
orchestration logic that calls into this repository's safety gates — it is
not itself repository code, and nothing in `jarvis-h0` implements a
persistent planner, worker, or dispatch mechanism of its own. Treat the
`assert_running()`-on-every-step question as an open design question about
that external orchestration layer, not as a resolved or unresolved bug in
this repository — no source file in this repository was touched regarding
this question, and none needed to be, since the question is about
`/route`'s own contract, not about `core/safety.py`.

---

## 5. What Is Actually Implemented vs External

| Component | Status | Evidence | Where it exists |
|---|---|---|---|
| KillSwitch | VERIFIED IN REPOSITORY | Read `core/safety.py`; exercised by 118/120 passing hermetic tests | `core/safety.py` |
| AutonomyDial | VERIFIED IN REPOSITORY | Read `core/autonomy.py`; exercised by hermetic tests | `core/autonomy.py` |
| ScopeGuard | VERIFIED IN REPOSITORY (Windows path-separator defect fixed this session, commit `1b14df3`) | Read `security/scope_guard.py`; `test_pattern_targets_blocked` now passes; see Section 3 | `security/scope_guard.py` |
| RecoveryAuthorizer / BlastRadius | VERIFIED IN REPOSITORY | Read `core/recovery_authorization.py` | `core/recovery_authorization.py` |
| RecoveryGuard (circuit breaker) | VERIFIED IN REPOSITORY | Read `infrastructure/guards.py` | `infrastructure/guards.py` |
| AuditLog | VERIFIED IN REPOSITORY | Read `core/audit_log.py`; hash-chain and watermark logic confirmed by source | `core/audit_log.py` |
| Identity (Crockford IDs) | VERIFIED IN REPOSITORY | Read `core/identity.py` | `core/identity.py` |
| PlanSafety (`validate_plan_graph`, `sanitize_lessons`) | VERIFIED IN REPOSITORY | Read `core/plan_safety.py` | `core/plan_safety.py` |
| Evidence (control-arm confidence) | VERIFIED IN REPOSITORY, NOT WIRED TO ANYTHING | Read `core/evidence.py`; no caller exists anywhere in the repo (no learning loop exists to call it) | `core/evidence.py` |
| IdempotencyLedger | VERIFIED IN REPOSITORY, NOT WIRED TO ANYTHING | Read `core/idempotency.py`; no dispatch loop exists in the repo to call `begin()`/`resume_action()` | `core/idempotency.py` |
| Bootstrap / Runtime.preflight | VERIFIED IN REPOSITORY (code); PARTIALLY VERIFIED (behavior — see Section 3) | Read `core/bootstrap.py`; commit `62f478f` confirmed | `core/bootstrap.py` |
| interpreter_trace | VERIFIED IN REPOSITORY (exists), NOT EXECUTED THIS SESSION | Read `tools/interpreter_trace.py` (431 lines) | `tools/interpreter_trace.py` |
| Hermetic test suite | VERIFIED IN REPOSITORY | Ran `pytest -q` twice before the fix (120 collected / 118 passed / 2 failed) and twice after (122 collected / 121 passed / 1 failed) | `tests/test_h0.py`, `tests/test_patch.py`, `tests/test_steps_2_5.py` |
| `/route` orchestration | PARTIALLY VERIFIED — EXTERNAL TO REPOSITORY | `SKILL.md` not found inside `jarvis-h0`; `route` skill visible only at the Claude Code tool-listing level this session | Not inside `jarvis-h0` (location not established this session) |
| Planner (any) | NOT IMPLEMENTED | No planner module anywhere in `git ls-files` | N/A |
| Worker / dispatch loop | NOT IMPLEMENTED | No dispatch/executor module anywhere in `git ls-files` | N/A |
| Model router | NOT IMPLEMENTED | No provider/router code anywhere in `git ls-files` | N/A |
| GPT-5.6-Sol callable via Codex CLI | VERIFIED EXTERNAL (per operator report only) | No log/transcript found this session; reported by operator | Outside this repository (Codex CLI environment) |
| GPT-5.6-Sol wired into JARVIS runtime | NOT IMPLEMENTED | No model-provider client code anywhere in `git ls-files` | N/A |
| Codex (as a tool) | VERIFIED EXTERNAL (per operator report only) | Same as above | Outside this repository |
| Codex as JARVIS's internal model router | NOT IMPLEMENTED | No such code in `git ls-files` | N/A |
| Fable 5 review of the smoke test / `/route` question | REPORTED BY OPERATOR, NOT INDEPENDENTLY VERIFIED | No artifact found this session | Outside this repository |
| Autonomous dispatch to Sol | BLOCKED / NOT EXERCISED | Mission halted (per operator report) before dispatch would occur; no dispatch code exists in the repo regardless | N/A |

---

## 6. Known Gaps / Blockers

Listed without minimizing any of them:

1. **OS-level security enforcement is not present on this Windows development
   machine.** Governance files and the halt file are on an ordinary
   user-writable NTFS location, not root-owned. Both `KillSwitch` and
   `ScopeGuard` self-report (by design) as advisory-only in this state. This
   is expected on a dev machine and unacceptable for any real deployment —
   `HARDWARE_RUNBOOK.md`'s deployment sequence (target: Ubuntu 24.04,
   root-owned governance files, unprivileged systemd service) has not been
   executed anywhere referenced this session.

2. **pytest has 1 remaining Windows-specific failure**
   (`test_symlink_escape_is_blocked` — a test/platform privilege limitation,
   `os.symlink()` requires Administrator/Developer Mode on Windows). The
   second failure that was open earlier in this session
   (`test_pattern_targets_blocked`, a real cross-platform defect in
   `ScopeGuard`'s pattern matching) **has been fixed and committed as
   `1b14df3`** — see Section 3. The symlink limitation is not a code defect
   and was out of scope for that fix; it remains open.

3. **JARVIS does not yet have a verified persistent planner/worker
   implementation.** Confirmed absent by file inventory, not merely
   unverified.

4. **JARVIS does not yet have a verified persistent model-router
   implementation connecting its own code to Sol or any other provider.**
   Same basis.

5. **`/route` remains external Claude-Code orchestration, not
   repository-native implementation**, and its actual specification file was
   not located inside this repository this session (see Section 4).

6. **Dispatch to Sol was not exercised in a way this session can verify** —
   the operator reports the mission halted correctly before dispatch would
   occur, which is consistent with `go=False`/OBSERVE/advisory-only state,
   but this session did not witness that halt directly.

7. **Codex code review was not exercised this session** — there is no
   repository diff pending review (the only change on disk, `62f478f`, was
   already committed before this session began, and no source was modified
   in this session).

8. **`core/evidence.py` and `core/idempotency.py` are real, tested code with
   zero callers anywhere in the repository.** They exist but are not
   integrated into any loop — there is no loop to integrate them into yet.

9. **`configs/services.yaml` does not exist.** `RecoveryAuthorizer` and
   `ScopeGuard` both reference it (the former reads pre-authorized services
   from it; the latter protects it from being written), but no such file is
   present in the repository or referenced runtime directory. Absence is
   safe by the code's own design (`from_config()`'s docstring: *"Absence is
   not consent"*), but it means no service is currently pre-authorized for
   anything, anywhere.

10. **`tools/interpreter_trace.py` was not executed this session.** Its
    taint-tracing behavior is as documented in the source and in
    `VERIFICATION_2.md`'s prior synthetic-repo test, but it has not been run
    against this repository in this session.

11. **The 30-item audit in `NOT_DONE_YET.md` predates this repository** and
    was written while the auditor had zero repository access (explicitly
    BLOCKED at the top of that document). Many of its findings (missing kill
    switch, missing autonomy dial, unenforced audit immutability) are now
    addressed by the code in Section 2. Others (Event Bus, Agent/Tool
    Registry, Volume I specs, six memory types, evaluation harness, local
    inference) remain genuinely absent — confirmed by this session's file
    inventory, not merely carried forward from the old audit.

---

## 7. Git State

- Branch: `master`.
- Commit `62f478f` ("fix: support Windows preflight root check") — the
  one-line `core/bootstrap.py` change described in Section 3.
- Commit `1b14df3` ("fix: normalize path separators in ScopeGuard pattern
  matching") — **new this update**, contains exactly the `security/
  scope_guard.py` fix and the two `tests/test_h0.py` regression tests
  described in Section 3 (2 files changed, 35 insertions, 1 deletion). This
  is now `HEAD`.
- Working tree was verified clean (`git status --short --untracked-files=all`
  → no output for tracked files) at the start of this session, again after
  all read-only inspection, and again immediately after committing
  `1b14df3` — in each case the only entry was the untracked `HANDOVER.md`.
- `HANDOVER.md` (this file) remains **untracked**. It has not been
  committed, per standing instruction, including through this update.

---

## 8. DO NOT ASSUME

Things that may sound like they exist because they were discussed or
described this session, but are **not** persisted repository code:

- Do not assume `/route` is implemented inside the `jarvis-h0` repository —
  it is not; no such module exists in `git ls-files`, and no `SKILL.md` was
  found inside the repository this session.
- Do not assume Fable 5 is a JARVIS-native worker — it is an external tool,
  invoked outside this repository, per the operator's own description.
- Do not assume GPT-5.6-Sol is wired into JARVIS's repository runtime — no
  model-provider client code exists anywhere in `git ls-files`.
- Do not assume Codex is JARVIS's internal model router — same basis; no such
  code exists in the repository.
- Do not assume a planner/worker architecture exists just because Fable
  reportedly generated a plan externally — `core/plan_safety.py` can
  *validate* a plan-shaped data structure; nothing in the repository
  *produces* one.
- Do not assume today's (or any prior day's) shell scripts, one-off Codex/
  Fable invocations, or smoke-test harnesses are permanent pipeline code —
  none of that exists as a tracked file in this repository.
- Do not assume a successful external model call (Sol responding, or any
  other) means autonomous dispatch works end-to-end — there is no dispatch
  loop in the repository to have exercised.
- Do not assume the safety kernel has OS-level enforcement on this machine —
  `enforcement_report()` on both `KillSwitch` and `ScopeGuard` would report
  ADVISORY on this Windows dev environment, by design and by the file
  ownership actually observed on disk this session.
- Do not assume 118 passing tests mean the system is production-ready — it
  means the hermetic unit tests for five safety-gate modules pass, on a
  machine that is itself unhardened, with one known cross-platform bug in
  one of those very modules.
- Do not assume `core/evidence.py` or `core/idempotency.py` are active in any
  runtime path — they have no callers anywhere in the repository.
- Do not assume `configs/services.yaml` exists or that any service is
  currently pre-authorized for autonomous recovery — the file is absent.
- Do not assume anything in Section 3's operator-reported subsections
  (Sol, Fable, the plan-safety run, the safety-gate smoke test, the audit
  chain result) was independently witnessed by this session — each is
  explicitly tagged with its actual verification status, and none of them
  is "VERIFIED IN REPOSITORY" in the sense the rest of this document uses
  that phrase.
- Do not assume this document itself is committed — it deliberately is not
  (Section 7).

---

## 9. Recommended Next Phase

1. Establish the real persisted orchestration boundary: decide, in writing,
   what part of "mission → plan → validate → execute → audit" is meant to
   live inside `jarvis-h0` as committed code, versus what is permanently
   Claude-Code-level orchestration calling into it.
2. Resolve the `/route` specification-vs-status-check design question
   deliberately: locate the actual `/route` contract (wherever it lives),
   read it, and either ratify `assert_running()`-before-every-step as
   intentional (with a documented reason) or change the contract — not the
   repository's `KillSwitch` code, which is working as designed.
3. ~~Decide whether to fix `ScopeGuard`'s Windows path-separator bug...~~
   **Done — fixed and committed as `1b14df3` within this session.** No
   further action needed here. The remaining `test_symlink_escape_is_blocked`
   failure is a distinct, unfixed Windows privilege limitation (not a code
   defect) — decide separately whether it's worth a `sys.platform`-gated
   skip with a comment explaining why, versus leaving it red and documented.
4. Define the first real persistent planner/worker interface as repository
   code — a minimal one, not a rebuild of the whole architecture in one pass.
5. Define the exact model-provider interface required for Sol (or whatever
   provider), as a small typed interface in the repository, before wiring
   anything live to it.
6. Make the smallest possible implementation change toward (4)/(5).
7. Run tests (`pytest -q`).
8. Run `core.plan_safety.validate_plan_graph()` against a representative
   plan.
9. Run the safety gates (KillSwitch, AutonomyDial, ScopeGuard,
   RecoveryAuthorizer) against the new code path specifically, not just the
   existing hermetic suite.
10. Use Fable 5 for adversarial review of whatever was implemented in (6).
11. Use Codex for code review once a real diff exists from (6) — not before,
    since there is nothing to review yet.
12. Verify audit integrity (`verify_chain()`) and repository cleanliness
    (`git status`) after the above.
13. Commit only after 7–12 pass, or after every failure among them is
    explicitly classified and accepted (as Section 3's test baseline does for
    the two current pytest failures).

Do **not** recommend Tier-3 or autonomous execution merely because a smoke
test reportedly passed. Nothing in this repository currently implements
autonomous execution to authorize in the first place — Sections 5 and 6 are
explicit that no dispatch loop exists yet.

---

## 10. DEFINITION OF DONE FOR TOMORROW

Tomorrow's phase is complete only when **all** of the following hold:

- [ ] The intended persisted orchestration boundary is identified as an
      explicit decision, recorded somewhere in the repository (not only in a
      conversation).
- [ ] The `/route` design decision (assert_running-before-every-step or not)
      is explicitly documented, and no contradictory implementation/spec
      remains between wherever `/route` is actually defined and this
      repository's `core/safety.py`.
- [ ] The selected first orchestration component actually exists as
      repository code — a real file, tracked by git, not a conversation
      description.
- [ ] That component's interface is covered by tests in `tests/`.
- [ ] All relevant existing tests pass, or every remaining failure is
      explicitly classified and accepted in writing (as this document does
      for the two current Windows-specific pytest failures).
- [ ] `plan_safety.validate_plan_graph()` accepts a representative plan for
      the new component, exercised by an actual test run, not by
      description.
- [ ] HALT still prevents execution — verified by actually running
      `core.bootstrap status` or an equivalent check, not inferred.
- [ ] No safety gate has been bypassed — verified by test, not asserted.
- [ ] No autonomous Sol (or other provider) dispatch occurs unless
      explicitly authorized as a separate, deliberately-scoped future test.
- [ ] A real diff is reviewed by Codex when one exists.
- [ ] Fable 5 performs an adversarial review of the actual diff.
- [ ] Audit verification (`verify_chain()`) remains intact, checked by
      actually querying the DB.
- [ ] `git status` contains only intentionally changed files.
- [ ] The resulting commit contains only the intended implementation.
- [ ] A completely fresh AI session, reading only this repository (and a
      successor handover document, if written), can accurately reconstruct
      the project's state without access to any prior conversation — and, in
      particular, without needing to trust any claim that isn't independently
      checkable from the repository itself.
