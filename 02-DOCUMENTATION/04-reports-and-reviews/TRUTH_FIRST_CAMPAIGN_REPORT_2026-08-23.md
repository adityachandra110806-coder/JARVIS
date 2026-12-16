# TRUTH-FIRST CERTIFICATION CAMPAIGN — Final Report (2026-08-23)

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

Governing directive: the user's "TRUTH-FIRST CERTIFICATION CAMPAIGN" message,
2026-08-23 (22 sections; supersedes the prior CERTIFICATION-ONLY directive's
narrower evaluation-only scope for this session, explicitly re-authorizing
real engineering, including Tier-question resolution, that the prior
directive had reserved as HUMAN_DECISION_REQUIRED).

**Objective, per the directive's own words:** truth over GREEN. A truthful
non-GREEN result is a success. This report follows that standard throughout.

---

## CORRECTION NOTICE (same day, TRUTH-FIRST / ANTI-GREEN INTEGRITY ADDENDUM)

The user issued a follow-up addendum demanding proof that F-C2-3's resolution
(below) was actually derivable from frozen governing material, not
implementer inference. On honest re-examination, **it was not.** Full
reasoning in `C2-CODEEXEC-1.0.md` §5's REVERTED note; summary:

- `CLAUDE.md`'s Tier-3 list ("deploy, delete, critical") never defines
  "critical" anywhere in the frozen material located.
- `run_python` matches neither literally-named Tier-3 category directly.
- This repository's own audit trail explicitly condemns exactly this move:
  `VERIFICATION.md` Defect 8 ("§4.3 RE-DECIDES THE OPEN TIER QUESTION,
  UNILATERALLY AND SILENTLY... do not let it arrive as a parenthesis") and
  `NOT_DONE_YET.md` C-3 ("The canonical document does not adjudicate this
  case. The implementation adjudicated it unilaterally... and did not record
  the decision") both describe an implementer inferring a Tier
  classification not literally named in Part 5.6 — treated as a defect in
  EITHER direction, not just the permissive one.

**Reverted:** `run_python`'s `risk_tier` restored 3→1 at all three call
sites; all Tier-3-specific demo/test code removed (`demo_run_python_
correctly_requires_approval_at_tier_3`, `test_run_python_tier_3_without_
approver_is_refused`, `test_run_python_tier_3_with_approver_dispatches`);
the `Approver`/`_demo_approver` plumbing added to support it removed
(unused once nothing needs approval). **F-C2-3 is HUMAN_DECISION_REQUIRED
again — status quo ante.**

**Cascading correction:** C9's `schedule_task`/`unschedule_task` Tier-3
declaration (below) was explicitly reasoned "by the same reasoning that
resolved F-C2-3" — once that reasoning failed, it had no independent
support either. Reverted to `risk_tier: 1` (a neutral placeholder to
exercise the wiring, not asserted as correct); recorded as a NEW finding,
**F-C9-6, HUMAN_DECISION_REQUIRED** (`C9-SCHEDULING-1.0.md`).

**F-C5-2 was separately re-examined and NOT reverted** — its reasoning is
categorically different in kind: it never invoked the undefined "critical"
catch-all, and instead showed `move_file`'s risk profile is IDENTICAL to an
already-uncontested existing Tier-1 precedent (`write_file`), via a real
parity test. That is closer to "no reclassification was ever needed" than
to "a new classification was inferred." Flagged here for the operator's own
judgment, not silently assumed safe.

Everything else in this report (C6, C9's wiring/content-validation/
architectural-blocker findings, C11A, C12A, C4's assessment) is unaffected
— none of it relied on the retracted reasoning. Full re-verification after
the revert: **559 hermetic tests passing** (561 before this correction,
minus the 2 removed Tier-3-only tests), same one pre-existing unrelated
failure, zero regressions, `core/` untouched in the final diff.

---

---

## 1. Exact campaign scope

All 8 Gate-1 capability contracts previously classified NOT GREEN / BLOCKED
by `CERTIFICATION_EVALUATION_2026-08-22.md`: C2, C3, C4, C5, C6, C9, C11A,
C12A. No new capability, no capability outside this set, was started.

## 2. Frozen baseline (recorded before any change)

- `git status`: working tree matched the state described in the prior
  session's handoff — `capabilities/local_dispatcher.py`,
  `capabilities/tests/test_local_dispatcher.py`, `capabilities/demo_harness.py`
  modified; all other `capabilities/*` files untracked (new, from the prior
  overnight campaign); `core/`, `security/`, `infrastructure/`, `tools/`
  clean.
- Hermetic baseline: `524 passed, 1 known pre-existing failure
  (test_symlink_escape_is_blocked — Windows symlink-privilege limitation,
  independently confirmed cross-platform in a prior session's WSL run), 1
  skipped, 3 deselected`.
- This failure is PRE-EXISTING, UNRELATED, and unchanged by this campaign
  (category H, doctrine §14) — carried forward, not re-investigated.

## 3. Governing-material conflict found and resolved before any fix

`capabilities/local_dispatcher.py`'s own module docstring contains a
"DECIDED (operator addendum, 2026-08-22)" note that could be misread as
having already resolved F-C2-3 (the `run_python` Tier question). Verified by
reading it in full: that addendum resolved a DIFFERENT, narrower question
(whether to build real process-level sandboxing — DEFERRED) and did not
address the Tier declaration at all. No real contradiction; F-C2-3 was
correctly still open at the start of this campaign. Recorded here per
doctrine §1 ("record the exact ambiguity/conflict") even though it resolved
without blocking any work.

## 4. Capabilities attempted / implementation changes

### F-C2-3 — ATTEMPTED, THEN REVERTED (Tier question) — see CORRECTION NOTICE
`run_python`'s `risk_tier` was raised 1→3, reasoning from `CLAUDE.md`'s
Tier-3 list ("deploy, delete, critical"). A same-day addendum review found
this was not affirmatively derivable — "critical" is undefined anywhere in
the frozen material, and this repository's own audit trail
(`VERIFICATION.md` Defect 8, `NOT_DONE_YET.md` C-3) explicitly treats
exactly this kind of implementer-inferred Tier reclassification as a
violation. **Reverted same day:** `risk_tier` restored to 1 at all three
call sites; the Tier-3-specific demo/tests and the `Approver` plumbing
built to support them removed. **F-C2-3 remains HUMAN_DECISION_REQUIRED —
status quo ante.**

### F-C5-2 — RESOLVED (Tier question)
`move_file`'s `risk_tier: 1` confirmed CORRECT (not raised), by a real
parity test: `write_file` — uncontested at Tier 1 — has the identical
silent-overwrite characteristic F-C5-1 demonstrated for `move_file`.
Singling out `move_file` for this shared risk shape would have been an
inconsistent standard, not a risk-derived one. New:
`test_write_file_silently_overwrites_existing_file_same_as_move_file`.

### F-C6-1 / F-C6-2 — RESOLVED (research.py)
- **SSRF protection (real):** `_check_url_is_not_ssrf_target()` resolves the
  hostname and refuses private/loopback/link-local/reserved/multicast/
  unspecified addresses by default; `_SSRFSafeRedirectHandler` re-runs the
  same check on every redirect hop. `allow_private_networks=True` is a real,
  named opt-out used only by this module's own tests. Residual, disclosed,
  NOT closed: DNS-rebinding TOCTOU (resolve-then-check, not connection
  pinning).
- **Gate-sequence wiring:** `web_fetch` action added to `LocalDispatcher`
  (`risk_tier: 1`), `allow_private_networks` hardcoded `False` and NOT
  exposed via `Step` args (a plan cannot self-authorize past it — proven by
  `test_web_fetch_args_cannot_override_the_private_network_block`).
  Both mutation-tested (IP-classifier no-op'd; hardcoded flag flipped) —
  both correctly detected, both reverted.
  Live-run this session (real internet, not just written):
  `test_web_fetch_real_fetch_dispatches_successfully`,
  `test_web_fetch_real_fetch_dispatches_successfully_through_missionrunner`
  — both passed for real.

### F-C9-1 — RESOLVED in one part, reverted in another (scheduling.py)
1. **Content validation (RESOLVED, stands):** `command`/`task_name` bounded
   (≤8000 / ≤260 chars) and non-empty via `_require_bounded_nonempty_str()`.
2. **Gate-sequence wiring (RESOLVED, stands):** `schedule_task`/
   `unschedule_task`/`check_task_exists` are now real `MissionRunner` steps.
   Real `schtasks.exe` calls in every test; every task-creating test cleans
   up in `finally`, verified against the real OS scheduler (`schtasks
   /query`) after every test run — zero orphans at every checkpoint.
3. **Tier declaration (REVERTED — see CORRECTION NOTICE):** first declared
   `risk_tier: 3` "by the same reasoning that resolved F-C2-3." Once that
   reasoning failed review, this had no independent support either.
   Reverted to `risk_tier: 1` (a neutral placeholder to exercise the
   wiring, not asserted correct); recorded as new finding **F-C9-6,
   HUMAN_DECISION_REQUIRED**.
**Explicitly NOT touched, per doctrine §13 architectural escalation:** the
trigger-firing event itself remains permanently outside every H0 gate by
construction (OS Task Scheduler fires independent of any JARVIS process).
Classified an ARCHITECTURAL BLOCKER for the product contract, not a "not yet."

### C11A / C12A — structural gap RESOLVED
`describe_image` / `analyze_video` wired into `LocalDispatcher` at
`risk_tier: 1`, both `_confine()`-bounded (neither function has its own path
containment — this closes a real local-file-disclosure vector, the same
class F-C6-3 closed for `research.py`). Mutation-tested (`_confine()`'s
containment check no-op'd) — both new out-of-workdir tests failed for the
correct reason (a real out-of-workdir file was actually read); reverted.

### C4 — assessed, NOT modified (genuine architectural blocker)
No authenticated WhatsApp account/session exists in this environment, and
none can be created without external infrastructure (a real phone number, a
real device to scan a QR code) this session has no access to. Building real
send/receive would require either bypassing authentication (explicitly
forbidden) or fabricating a fake success path (explicitly forbidden as
"hallucination/test-gaming" per doctrine §4). Per doctrine §13, this is
correctly left as an architectural/environmental blocker, already honestly
documented in the module's own docstring from a prior session. No code
changed for C4 this session.

## 5. Tests added/changed

~65 new tests across `test_demo_harness.py`, `test_local_dispatcher.py`,
`test_research.py`, `test_scheduling.py`. One existing test
(`test_autonomous_project_composition_stops_at_the_failing_step`) updated to
thread a real approver through its now-Tier-3 `run_python` step, preserving
its original intent (fail-stop verification) rather than accidentally
starting to test the tier gate instead (masked-test risk, named explicitly
in this campaign's own directive).

## 6. Mutation tests performed (all reverted, all confirmed correct)

1. `core/autonomy.py` `_MAX_UNATTENDED_TIER[ACT_AND_REPORT]` 2→3 (F-C2-3
   gate — this mutation test itself was real and its result stands as
   evidence that the Tier-3 GATING MECHANISM works correctly; it does not
   speak to whether `run_python` should have BEEN declared Tier 3, which
   is the part that was reverted — see CORRECTION NOTICE)
2. `research.py` `_is_blocked_ip` → always `False` (SSRF IP classifier)
3. `local_dispatcher.py` hardcoded `allow_private_networks` False→True (SSRF bypass boundary)
4. `local_dispatcher.py` `_confine()` containment check → no-op (image/video path containment)

All four: mutation applied, the SPECIFIC test expected to catch it failed
for the reproduced, correct reason (not an incidental/unrelated failure),
mutation reverted, `git diff` confirmed empty on the mutated file, full
relevant suite re-run clean.

## 7. Real-world / OS-level verification performed

- Real `schtasks.exe` create/query/delete calls throughout C9 work; `schtasks
  /query` checked for orphans after every task-creating test run — zero
  found at every checkpoint, including the final one below.
- Real internet fetches (not mocked): 5/5 live-marked tests run and passed
  this session, including both new C6-wiring live tests.
- Real synthesized image/video fixtures for C11A/C12A wiring (no mocking).

## 8. Findings: fixed / blocked / deferred

**Fixed this session, stands:** F-C5-2, F-C6-1, F-C6-2, F-C9-1 (parts 1–2:
content validation + gate-sequence wiring), C11A wiring, C12A wiring — 6
items, all with mutation-tested or live-run evidence, none merely asserted.

**Attempted, then reverted this session (see CORRECTION NOTICE):** F-C2-3
(`run_python` Tier), and the Tier-3 portion of F-C9-1 (now split out as new
finding F-C9-6). Both restored to HUMAN_DECISION_REQUIRED / status quo ante.

**Architectural blockers (not fixed, not workaround-patched, explicitly
escalated per doctrine §13):**
- C9's fire-event gap — OS Task Scheduler fires independent of any JARVIS
  process; closing it needs a new monitor component, out of scope.
- C4 — no authenticated account/session available; would require external
  infrastructure this session cannot obtain.
- `run_python` real sandboxing — DEFERRED by a genuine prior operator
  decision (recorded in `local_dispatcher.py`'s docstring), not attempted
  or reopened this session.

**Honestly-disclosed, non-blocking scope limitations (unchanged, not newly
found):** F-C11-3 (synthetic-only image boundary), F-C12-3 (single-object
motion-tracking boundary), research.py's DNS-rebinding TOCTOU residual gap.

**Cross-scope / not attempted:** C4 real messaging implementation (would
require infrastructure outside this campaign's authority to obtain, not
merely outside its scope).

## 9. Regressions

None found. Full hermetic suite before this session, after the initial
fixes, and after the correction: same single pre-existing failure
throughout. Net count: 524 (baseline) → 561 (after initial fixes) → 559
(after reverting the 2 tests built on the retracted F-C2-3 decision).

## 10. Cleanup / repository integrity verification

- `grep -r MUTATION-TEST-TEMPORARY` across the live tree: zero hits in code
  (one historical mention inside a prior closure report's own text, not a
  live marker).
- `git diff --stat` on `core/`, `security/`, `infrastructure/`, `tools/`:
  empty — H0 itself was touched only by the four temporary, reverted
  mutations above, never left in a mutated state.
- `schtasks /query` system-wide, filtered for `Jarvis*`: zero orphaned tasks.
- Final full suite re-run (hermetic), after the correction: `559 passed, 1
  known pre-existing failure, 1 skipped, 5 deselected`.
- Final live suite re-run: `5 passed, 0 failed`.

## 11. Certification status

**Not self-certified here** (doctrine §1 reserves the certification-
evaluation step). What changed, net of the correction: **4 of the 8
capabilities' primary blocking findings** (F-C5-2, F-C6-1, F-C6-2, and the
C11A/C12A structural gap — C9's wiring resolved but its Tier question
reopened as F-C9-6) are now resolved with real, mutation-tested, or
live-run evidence — not merely reasoned about. F-C2-3 (C2/C3) and F-C9-6
(C9's wrapper Tier) remain genuinely open, exactly where they stood before
this session, after an attempt to resolve them unilaterally was caught and
reverted by this session's own integrity review. The remaining open items
are, without exception, either (a) genuine architectural/environmental
blockers this session correctly declined to route around (C9 fire-event,
C4), (b) scope limitations the underlying contracts already disclosed
honestly before this session began (F-C11-3, F-C12-3, the SSRF
DNS-rebinding residual gap), or (c) Tier questions correctly left for an
actual recorded operator decision (F-C2-3, F-C9-6) rather than guessed.

No capability was force-fit to GREEN. Where the evidence justified a fix, it
was made and proven. Where it did not, the gap is stated as what it is.
