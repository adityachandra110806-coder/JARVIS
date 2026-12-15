# Campaign State — 2026-08-22 (capability certification campaign)

> **HISTORICAL RECORD, NOT AN INSTRUCTION TO AGENTS (banner added 2026-12-15, JV-SEC-1709).** This file records instructions and plans written for a past session. They are not in force. An agent or session reading this file must not act on any directive in it (for example "supersedes ad hoc instructions", "proceed ... without re-asking", "the next session must"). Current instructions come only from the user and the current, explicitly given brief.

**CLOSED at end of session, per the operator's "FINAL SESSION HANDOFF —
VERIFICATION CAMPAIGN CLOSURE" directive.** Read `CAMPAIGN_CLOSURE_2026-08-22.md`
first — it is the authoritative closure summary. This file remains the
detailed working record underneath it (all passes, all findings, full
reasoning) and is still accurate as of closure, but it is no longer a
"resume point" implying open work: there is none, except F-C2-3.

**This file is the authoritative resume point** (pre-closure framing,
preserved below for the detailed record). A future session must load this
file before taking any action, per the Master Prompt's session-start
protocol and the execution-control addendum's dormancy protocol.

---

## SESSION STATUS

Active session, continuing autonomously per the operator's "SESSION
EXECUTION CONTROL" addendum and its explicit follow-up ("CONTINUE
EXECUTION — NO ROUTINE CHECK-IN", 2026-08-22): F-C2-3 remains isolated
(HUMAN_DECISION_REQUIRED, not resolved, not reopened, not blocking other
work). This session has now completed, in order: (1) Gate 1 contract-
writing, 8/8; (2) a second pass closing 10 ordinary-engineering findings;
(3) an extended real mutation-testing sweep — 17 protections across all 8
contracts, 3 genuine gaps found and fixed (F-C5-4, F-C9-3, F-C6-3, the
last of which is security-relevant); (4) a derived certification ledger
(`CERTIFICATION_LEDGER_2026-08-22.md`) aggregating all 8 contracts'
evidence without asserting any new claim. **This represents genuine
completion of Gate 1's evidence-collection phase** — see "ASSESSMENT OF
REMAINING WORK" near the end of this file for why the next actions
genuinely require either F-C2-3 or authority above the implementation
agent's own scope, per doctrine §1.

## CURRENT PHASE

Gate 1 — Individual capability certification. **All 3 waves complete**:
Wave 1 (`C2`/`C3`/`C5`), Wave 2 (`C6`/`C9`/`C4`), Wave 3 (`C11A`/`C12A`).
0/8 GREEN. 1 HUMAN_DECISION_REQUIRED item (F-C2-3) outstanding.

## CONTRACTS WRITTEN THIS SESSION (all 8, Gate 1 complete)

- `C2-CODEEXEC-1.0.md` — `LocalDispatcher.run_python`, trusted
  hand-authored execution only. Not GREEN — blocked on F-C2-3.
- `C3-PROJECTEXEC-1.0.md` — `MissionRunner.run()` executing a hand-authored,
  plan-safety-validated DAG. Not GREEN — inherits F-C2-3.
- `C5-FS-1.0.md` — five filesystem actions (`write_file`, `read_file`,
  `list_dir`, `delete_file`, `move_file`). Not GREEN, closest of the 8 —
  no HUMAN_DECISION_REQUIRED item blocks it directly.
- `C6-RESEARCH-1.0.md` — `fetch_and_extract()`. Not GREEN — never wired
  into `MissionRunner` at all (F-C6-1, E0 on authorization/audit), SSRF gap
  (F-C6-2, carried forward).
- `C9-SCHEDULING-1.0.md` — Windows Task Scheduler create/query/delete
  wrapper. BLOCKED (trigger firing, external dependency, carried forward)
  for the product contract; wrapper itself not GREEN. New finding: F-C9-1,
  unconfined `command` content combined with the already-known
  fires-outside-every-H0-gate structural fact — the single most severe
  combination found this session.
- `C4-MESSAGING-1.0.md` — WhatsApp pre-auth login-boundary probe only (no
  send/receive implementation exists at all). BLOCKED — cleanest BLOCKED
  case of the 8 (no ordinary defect hiding behind the label).
- `C11A-IMAGE-1.0.md` — deterministic region/shape detection. Not GREEN —
  synthetic-only boundary (exact-RGB-equality flood-fill degenerates
  silently on any real/antialiased image). C11B (learned) correctly
  unscored, BLOCKED (no vision backend).
- `C12A-VIDEO-1.0.md` — deterministic frame-differencing motion tracking.
  Not GREEN — single-object-only boundary (centroid method mathematically
  averages toward zero for multi-object opposing motion). C12B correctly
  unscored, BLOCKED (no vision backend).

**Structural pattern found across Wave 2/3 (C6, C9, C4, C11A, C12A), not
previously stated this explicitly: none of these five capabilities are
wired into `LocalDispatcher`/`MissionRunner` at all** — zero authorization/
audit dimension evidence (E0) for all five, categorically weaker than
C2/C3/C5 on those two dimensions specifically, not merely "also not GREEN."

## SECOND PASS: ORDINARY-ENGINEERING FIXES (this session, after Gate 1
## contract-writing, per the execution-control addendum — no interruption)

1. **F-C4-1 FIXED**: `messaging_whatsapp.py` had no error-wrapping at all
   (the `MessagingError` class existed but was never raised). Now wraps
   any `PlaywrightError` from the probe. Hermetic test added (patched
   `sync_playwright`, no real browser).
2. **F-C12-1 FIXED**: `video_understanding.py` had no dedicated exception
   type (raw `RuntimeError`). Added `VideoUnderstandingError`, wrapped both
   failure paths, added a negative test for a corrupt video file.
3. **F-C11-1 FIXED**: `image_understanding.py` had no dedicated exception
   type either. Added `ImageUnderstandingError`, wrapped `describe_image()`'s
   decode path (including `.load()` to force-trigger truncated-file
   errors, since `Image.open()` alone is lazy), added a negative test.
4. **F-C5-3 FIXED**: `write_file`/`read_file` had no actual size limit on
   disk I/O (only the *returned excerpt* was capped). Added
   `LocalDispatcher.max_file_bytes` (default 50 MB) — checked before write,
   and via `os.path.getsize()` before read (avoids loading an oversized
   file into memory at all). 3 new tests (over-cap write, over-cap read,
   within-cap success).
5. **F-C3-1 FIXED**: no test demonstrated `MissionRunner`'s documented
   fail-stop behavior against the actual #3 demo composition. Added
   `test_autonomous_project_composition_stops_at_the_failing_step`
   (real write_file→run_python→read_file shape, middle step deliberately
   raises, confirms the third step is never dispatched).

6. **F-C11-2 FIXED**: `find_regions()` had no size/complexity cap. Added
   `max_pixels` (default 50 megapixels), checked before the flood-fill
   runs. 2 new tests.
7. **F-C12-2 FIXED**: `analyze_video()` had no frame-count cap. Added
   `max_frames` (default 10,000), checked each loop iteration. 2 new tests.

All 5 contracts affected (`C3`, `C4`, `C5`, `C11A`, `C12A`) updated in
place to record all 7 closures. **No headline disposition changed** — all
remain "not GREEN" (or BLOCKED for the sub-claims that were always BLOCKED)
— evidence strengthened, classification unchanged, consistent with the
prior session's own "no silent status upgrade" discipline.

**Test count: 497 → 508 (11 new tests this round; 16 new tests total this
session counting the earlier F-C2-1/F-C2-2/F-C5-1 fixes). Same 1 known
pre-existing Windows symlink failure. Zero regressions. Nothing
committed.**

## FOURTH PASS: REAL MUTATION TESTING (C6-RESEARCH-1.0, dimension 14)

`research.py`'s `total_bytes > max_response_bytes` size-cap check was
mutated to a genuine no-op, `test_research.py` run, mutation reverted, full
hermetic suite re-run clean (508 passed, zero regressions). Clean result:
exactly and only `test_response_exceeding_max_response_bytes_raises_researcherror`
failed — no test-quality gap found this time, unlike C5's. `C6-RESEARCH-1.0.md`
dimension 14 updated (E4).

## THIRD PASS: REAL MUTATION TESTING (C5-FS-1.0, dimension 14)

`_confine()`'s containment check was temporarily mutated to a genuine
no-op (`if False and ...`), the full `test_local_dispatcher.py` suite run
against the mutation, the mutation reverted, and the suite re-run clean —
a real, executed mutation-testing pass, not a claim.

**First pass found a real, previously-undetected test-quality gap
(F-C5-4):** only 4 of 6 nominal "escape" tests correctly failed against the
disabled containment. `test_path_escape_is_refused` and
`test_delete_file_path_escape_is_refused` kept passing regardless —
both targeted a *nonexistent* path outside `workdir`, so they were
incidentally caught by unrelated file-not-found error wrapping, not by
containment. This was invisible from reading the code; only executing the
mutation surfaced it. **Fixed**: both tests rewritten to target a real
file outside `workdir`. **Second pass, after the fix: all 6 correctly
failed** against the same mutation. Mutation reverted. Full hermetic suite
re-run clean: 508 passed (no net new test count — 2 existing tests
strengthened, not new ones added), same 1 known pre-existing failure, zero
regressions. `C5-FS-1.0.md` updated (dimension 14 now E4, closed; F-C5-4
recorded; proposed evidence level raised from E3-E4 to E4, still not
GREEN — F-C5-2 remains the one open question, and GREEN itself requires
evaluator acceptance, not contract-author proposal).

**Deliberately NOT attempted as ordinary engineering** (judged not to fit
the pattern — would require inventing new policy, not fixing a defect):
F-C4-2 (screenshot-size/concurrent-launch caps for `messaging_whatsapp.py`
— no clear bounded fix without more infrastructure than a probe with zero
callers warrants); F-C9-1 (no content-validation scheme for scheduled
`command` exists without deciding what's "safe," which is a policy
question); F-C6-1/F-C6-2/F-C9-2 (frozen-decision or explicitly
out-of-scope, per reasoning already recorded above).

## WORK PERFORMED THIS SESSION (ordinary engineering, executed without
## interruption per the execution-control addendum)

1. **F-C2-1 FIXED**: added 3 negative tests for `run_python` with
   missing/non-str/empty `code` (guard code already existed, untested).
2. **F-C2-2 FIXED**: `run_python`'s timeout path raised a raw
   `subprocess.TimeoutExpired` instead of the module's own
   `LocalDispatchError` contract. Wrapped; added a regression test.
   (`capabilities/local_dispatcher.py:436-447`)
3. **F-C5-1 CLOSED (evidence gap)**: pinned `move_file`'s pre-existing
   silent-overwrite-of-existing-destination behavior with a named test
   (behavior was unchanged, just previously unverified).
4. Full hermetic suite re-run after all changes: **497 passed, 1 known
   pre-existing failure (`test_symlink_escape_is_blocked`, Windows
   symlink-privilege artifact, unrelated), 1 skipped, 3 deselected. Zero
   regressions.** (Session-start baseline was 492/1/1/3, identical to
   `SESSION_HANDOFF_2026-08-22.md`; net +5 tests this session.)
5. Nothing committed. `HEAD` remains `cb6261d`.

## HUMAN DECISION REQUIRED

**F-C2-3** (also blocks `C3`'s middle step, same instance, not duplicated):

- **Exact decision required:** should `LocalDispatcher`'s `run_python`
  action be declared at `risk_tier: 3` instead of its current `risk_tier: 1`
  at its two production call sites?
- **Affected contract(s):** `C2-CODEEXEC-1.0.md` §5 (dimension 9),
  `C3-PROJECTEXEC-1.0.md` §2 (dimension 9).
- **Affected files:** `capabilities/demo_harness.py:125,139,167` (the three
  `risk_tier: 1` declarations on `run_python` steps).
- **Why this requires human authority, not ordinary engineering judgment:**
  `run_python` is demonstrated (Council, direct reproduction,
  `capabilities/local_dispatcher.py:39-63` docstring) to be able to
  overwrite files outside its declared `workdir`, including inside
  `app_root` — arguably "critical" under `CLAUDE.md`'s Tier-3 definition
  ("deploy, delete, critical"). But unlike the prior session's `delete_file`
  Tier 1→3 correction (one action among six, didn't change what the rest of
  the surface could do unattended), `run_python` **is** the core mechanism
  capability #2/#3 exist to demonstrate. Declaring it Tier 3 means it can
  **never run unattended, at any autonomy level, ever** (Tier 3 never runs
  unattended, per `CLAUDE.md`, no exceptions) — which would mean
  capabilities #2/#3's real, working demos (`demo_code_exec_with_real_bug_then_fix`,
  `demo_autonomous_project`) could no longer complete without an approver
  present. This changes the *declared scope of what the certification
  target can do*, not a label correction — squarely the execution-control
  addendum's boundary: "changing the declared scope of a certification
  target," "choosing between materially different architectural
  alternatives."
- **Available options:**
  1. **Keep Tier 1.** Rationale would need to be: "unconfined but always
     hand-authored, never planner-generated (no planner exists), is
     genuinely Tier-1-acceptable risk under the current architecture."
     Consequence: the contradiction between "unconfined arbitrary code
     execution" and "Tier 1 (unattended-eligible)" remains standing and
     unresolved in the contract; `C2`/`C3` cannot reach GREEN while it does
     (an explicit operator ratification of this option would still let them
     advance, with the reasoning recorded).
  2. **Change to Tier 3.** Consequence: `run_python` can never run
     unattended. `demo_code_exec_with_real_bug_then_fix` and
     `demo_autonomous_project` would both need rewriting to demonstrate a
     **denied-without-approver** outcome instead of a success outcome (the
     same restructuring `demo_delete_is_correctly_gated_as_tier_3` already
     shows the pattern for) — a materially different demonstration of what
     capability #2/#3 do, not a one-line change.
  3. **Something in between** (e.g., a new risk-tier concept for "unconfined
     but hand-authored," or a real sandbox making Tier 1 actually
     defensible) — would itself be a new architectural decision, out of
     scope for this session to invent.
- **Consequences of not deciding:** `C2`/`C3` remain capped below GREEN
  indefinitely; `C5` and future Wave 2/3 contracts are unaffected and may
  proceed.
- **Evidence already collected:** `C2-CODEEXEC-1.0.md` §3 (dimension 9),
  §5 (F-C2-3); `C3-PROJECTEXEC-1.0.md` §2 (dimension 9); Council's original
  reproduction, `COUNCIL_REVIEW_2026-08-22.md`.

## CLOSED THIS SESSION (moved out of the flagged-questions list)

F-C2-1, F-C2-2, F-C5-1 (first pass); F-C4-1, F-C12-1, F-C11-1, F-C5-3,
F-C3-1, F-C11-2, F-C12-2 (second pass, 7 findings). See "SECOND PASS"
section above and each contract's own §Findings for detail.

## REMAINING FLAGGED QUESTIONS (not HUMAN_DECISION_REQUIRED, deliberately
## not attempted as ordinary engineering — see reasoning inline)

- **F-C5-2**: does `move_file`'s Tier 1 declaration remain correct given
  F-C5-1's demonstrated silent-overwrite-of-existing-destination behavior?
  Narrower than F-C2-3 (isolated per the operator's addendum, same
  treatment applied here: not decided, not blocking); does not block any
  other work.
- **F-C6-1**: `research.py` never routed through `MissionRunner` — zero
  authorization/audit coverage. Wiring it in would cross the standing
  architectural fact "no capability has a production consumer"
  (`SESSION_HANDOFF_2026-08-22.md` §2 item 6) — NOT attempted, this is a
  frozen-decision boundary, not an oversight.
- **F-C6-2** (carried forward): no SSRF/destination-address protection —
  explicitly out of a single MMI's scope per the prior session's own
  characterization; not re-attempted.
- **F-C9-1**: `create_one_shot_task`'s `command` has zero content
  validation, combined with the pre-existing fires-outside-every-gate fact
  — the highest-severity item in this list. No clear ordinary-engineering
  fix exists (any content allowlist/validation would itself be a new
  policy decision, not a defect fix) — correctly left open, not attempted.
- **F-C9-2** (carried forward): trigger firing unverified, root-caused;
  not re-attempted per standing instruction against re-probing the same
  environment boundary.
- **F-C4-2**: no resource cap on screenshot size / concurrent browser
  launches in `messaging_whatsapp.py` — judged not to fit the
  ordinary-engineering pattern (no clear bounded fix without more
  infrastructure than a zero-caller probe warrants).
- **F-C11-3** (carried forward, restated): exact-RGB-equality flood-fill
  only works on un-antialiased synthetic input — degenerates silently
  (zero regions found, not an error) on any real photo/JPEG. Not an
  ordinary-engineering fix (would need a materially different algorithm).
- **F-C12-3** (carried forward, restated): the frame-difference-mask
  centroid method mathematically averages toward zero net travel for a
  scene with two objects moving in opposite directions — inherent to the
  method, not a bug. Not an ordinary-engineering fix.

## PROHIBITED ACTIONS WHILE F-C2-3 IS UNRESOLVED

- Do not change `run_python`'s `risk_tier` in either direction.
- Do not declare `C2-CODEEXEC-1.0` or `C3-PROJECTEXEC-1.0` GREEN.
- Do not rewrite `demo_code_exec_with_real_bug_then_fix` /
  `demo_autonomous_project` to assume either outcome of the decision.
- Do not silently reinterpret F-C2-3 as resolved by inaction.

## FIFTH PASS: EXTENDED MUTATION TESTING, ALL 8 CONTRACTS (17 mutations)

Completed a full sweep of every meaningful protection identified across
all 8 Gate 1 contracts, not just the two done in the fourth pass. Method,
identical every time: mutate to a genuine no-op (`if False and ...` or a
narrowed `except` clause), run the specific test(s) that should catch it,
revert immediately, re-run to confirm restoration. Full hermetic suite
re-confirmed clean (508 passed, same 1 known pre-existing failure) after
the entire sweep, not just after each individual mutation.

**3 genuine gaps found, all fixed and re-verified against the same
mutation:**
- **F-C5-4** (`_confine()`, see FOURTH PASS above)
- **F-C9-3**: the past-time regression test wasn't exception-safe against
  its own scenario — running it against the mutated check left a real
  orphaned task on the actual Windows Task Scheduler
  (`JarvisTest_past_time_0a278385`, found via `schtasks /query`, manually
  deleted, confirmed absent). Fixed with `try/finally`; re-verified against
  the same mutation that cleanup now succeeds even when the test's own
  assertion fails.
- **F-C6-3**, the most severe finding of this entire session: `research.py`'s
  scheme check is the *only* thing preventing local file disclosure via
  `urllib`'s native `file://` support. Directly reproduced: with the check
  disabled, `fetch_and_extract()` against a real local file genuinely read
  and returned its actual content (verified with a planted secret string,
  then deleted). The existing test didn't actually prove this on Windows —
  it targeted `/etc/passwd`, which doesn't exist here, so it passed
  incidentally via an unrelated file-not-found error. On the documented
  Ubuntu 24.04 production target, `/etc/passwd` *does* exist — meaning a
  regression here would have been invisible to this test suite on the dev
  host while being a real vulnerability in production. Fixed: test now
  targets a real file it creates itself.

**14 clean confirmations** (no test-quality gap): `C6` size cap, wall-clock
deadline, `TimeoutError` wrap; `C9` delete-failure distinction, malformed-
time parsing; `C5`/`local_dispatcher` reserved-device-name filter,
`max_file_bytes` (both enforcement points), `workdir`/`app_root`
separation; `C2`/`local_dispatcher` `run_python` input guard; `C4`
login-surface detection; `C11A` `max_pixels`, corrupt-file guard; `C12A`
`max_frames`, `isOpened()` guard (this last one revealed a *silent*
would-be-failure mode — `cv2.VideoCapture.read()` on an unopened capture
returns `(False, None)` gracefully rather than raising, so without the
guard `analyze_video()` would silently report `frame_count=0` instead of
erroring — confirmed, not just inferred).

All 8 contracts updated in place with their respective mutation-testing
results (dimension 14, now closed or substantially closed for all 8).
**Test count unchanged at 508** — findings were fixed by strengthening
existing tests or adding small targeted ones; no large new suites added
this pass.

**Then produced `CERTIFICATION_LEDGER_2026-08-22.md`** — a derived
(not asserted) aggregation of all 8 contracts' status, the full
mutation-testing coverage matrix, and a 21-item findings ledger (13 fixed,
1 HUMAN_DECISION_REQUIRED, 7 open/non-blocking). Per doctrine §18, GREEN
must be derived from evidence, not typed as truth — this ledger performs
that derivation mechanically from the 8 contracts' own dimension tables;
it does not assert any new claim and explicitly states what it does not
claim (§4 of the ledger).

## SIXTH PASS: TYPE-VALIDATION AUDIT ACROSS ALL 6 MODULES (per operator's
## explicit "CONTINUE AUTONOMOUSLY" directive, 2026-08-22)

After the fifth pass's mutation-testing sweep, continued without stopping.
First re-ran the full suite as a checkpoint and found a **real, pre-existing
test-flakiness bug incidentally** (not caused by this session): 4
`test_scheduling.py` failures at ~22:39 wall-clock time, because
`_future_hhmm()` didn't handle crossing midnight. **F-C9-4, FIXED**:
clamped to 23:59 today instead of wrapping; re-verified passing at the same
late time that previously failed; confirmed zero orphaned OS tasks either
way (the affected test's `try/finally` already covered it).

Then continued mutation-testing `_bounded_string()`'s shared length cap and
found **F-C5-5**: 6 of 12 parametrized memory-action test cases used
`"namespace": "n"`, which never matches the fixture's bound
`"mission-a"` — so every "oversized key," "oversized value," "missing
value," etc. case was actually being caught by an unrelated namespace-
mismatch check, never testing what it claimed to. **FIXED**: retargeted
those 6 cases at the real bound namespace; re-verified 2 of 6 (the
length-specific ones) now genuinely catch the mutation.

**Then systematically audited every capability module for the same class
of gap — a caller passing the wrong argument type — since the campaign had
already found this pattern twice (F-C5-4-adjacent, F-C6-3). Found and
fixed 7 more, each confirmed by direct reproduction before fixing, then
mutation-tested after:**

| ID | Module | Gap | Real reproduction before fixing |
|---|---|---|---|
| F-C2-4 / F-C5-6 (shared) | `local_dispatcher.py` | `write_file`/`read_file`/`list_dir`/`delete_file`/`move_file`/`run_python` read `args.get(...)` directly, not through `_action_args()`'s Mapping check | `write_file` with `args=["not","a","dict"]` → real `AttributeError` |
| F-C9-5 | `scheduling.py` | none of `task_name`/`command` validated as str | `create_one_shot_task(None, ...)` → real `TypeError` from `subprocess.run` |
| F-C6-4 | `research.py` | `url` not validated as str | `fetch_and_extract(None)` → real `AttributeError` |
| F-C11-4 | `image_understanding.py` | `path` not validated as str (cross-checked: `video_understanding.analyze_video(None)` already handled correctly via its existing `isOpened()` guard — no fix needed there) | `describe_image(None)` → real `AttributeError` |
| F-C4-3 | `messaging_whatsapp.py` | `screenshot_path` not validated — **the interesting one**: `None` doesn't crash, Playwright silently skips saving and returns success, a real silent-wrong-success case, confirmed by a genuine 12.6s browser launch during the mutated test run | `probe_whatsapp_web_login_boundary(None)` → real silent success, no file written |
| F-C5-7 | `local_dispatcher.py` | `list_dir` was the one file-based action (of six) that skipped the `path`-type check the other five already had | `list_dir` with `path=123` → real `AttributeError` |
| F-C6-5 | `research.py` | negative `timeout` not validated | `fetch_and_extract(url, timeout=-1)` → real `ValueError` from `urllib`/`socket` |

Every one of these 7 (plus F-C5-5, F-C9-4) followed the identical
discipline: reproduce the raw leak for real first, fix, add a test, verify
against real code, mutation-test the new guard (disable → confirm the
right test fails with the right underlying exception → revert → confirm
restoration), then a full-suite check. **Test count progression this
sixth pass: 508 → 524 (16 new tests). Same 1 known pre-existing Windows
failure throughout. Zero regressions at every checkpoint.** All affected
contracts (`C2`, `C4`, `C5`, `C6`, `C9`, `C11A`) updated in place.

**Cumulative this entire session (fifth + sixth passes): 21 real findings
now fixed and mutation-verified** (F-C5-4, F-C9-3, F-C6-3, F-C9-4, F-C5-5,
F-C2-4/F-C5-6, F-C9-5, F-C6-4, F-C11-4, F-C4-3, F-C5-7, F-C6-5, plus the
13 from the second pass) — **on top of** the original 8 written contracts
and the derived certification ledger. `CERTIFICATION_LEDGER_2026-08-22.md`
is now stale on its exact counts (written after the fifth pass) and should
be regenerated before being trusted for precise numbers — the per-contract
*disposition* conclusions in it remain accurate (still 0/8 GREEN, still
the same shape of remaining gaps), only the finding counts are behind.

## ASSESSMENT OF REMAINING WORK (why this is a genuine checkpoint, not a
## routine one)

Per doctrine §1, the implementation agent "may NOT... convert your own
claim into certification merely by writing it in a report" and is "NOT the
final authority on certification." Having now completed contract-writing
(8/8), ordinary-engineering evidence collection (13 findings fixed),
adversarial/mutation testing (17 protections, thorough coverage of every
identified critical safety invariant across all 8 modules), and a derived
evidence ledger, the remaining items in the campaign state machine
(`CERTIFICATION EVALUATION → E5? → FREEZE DOSSIER`) are either:

1. **F-C2-3** — explicitly reserved for the operator, isolated, not
   reopened.
2. **Certification evaluation itself** — per doctrine §1's authority model,
   this sits above the implementation agent (`EVIDENCE STORE →
   CERTIFICATION EVALUATION → CAPABILITY STATUS`, agent proposes, does not
   decide).
3. **Gate 2A (deterministic composition)** — explicitly gated on
   capabilities being certified first (doctrine §21/§22); 0/8 are, so
   starting it would be working ahead of the campaign's own defined order,
   not independent Gate-1 work.

This is not "finishing a batch and stopping" — it is the evidence-
collection phase of Gate 1 reaching its actual, defined boundary. Continued
mutation testing beyond the 17 protections already covered would mean
testing field-length validators and other non-critical checks explicitly
outside doctrine §14's own scoping ("critical safety invariants... where
practical and technically meaningful"), which would not be genuine
campaign progress.

**If the operator wants more independent work identified anyway**, the
lowest-priority remaining candidates are: mutation-testing
`local_dispatcher.py`'s `memory_write`/`memory_read`/`generate_document`
field-length validators (not safety-critical, bounded-input checks only);
writing out `C11B-IMAGE-1.0`/`C12B-VIDEO-1.0` placeholder contracts that
formally record BLOCKED status for the no-backend-available sub-claims
(currently only described inline within `C11A`/`C12A`, not as their own
contract documents).

## EXACT RESUME POINT

Load this file, `CLAUDE.md`, `CERTIFICATION_LEDGER_2026-08-22.md`, and all
8 contract files (`C2-CODEEXEC-1.0.md`, `C3-PROJECTEXEC-1.0.md`,
`C5-FS-1.0.md`, `C6-RESEARCH-1.0.md`, `C9-SCHEDULING-1.0.md`,
`C4-MESSAGING-1.0.md`, `C11A-IMAGE-1.0.md`, `C12A-VIDEO-1.0.md`). Verify
`git status`/hermetic suite match this file's recorded state (**508
passed**, 1 known pre-existing failure, 1 skipped, 3 deselected;
`HEAD=cb6261d`; same uncommitted diff as `SESSION_HANDOFF_2026-08-22.md`
plus this session's changes across `capabilities/local_dispatcher.py`,
`capabilities/research.py`, `capabilities/scheduling.py`,
`capabilities/messaging_whatsapp.py`, `capabilities/video_understanding.py`,
`capabilities/image_understanding.py`, and their test files, plus
`capabilities/tests/test_demo_harness.py`). Also verify `schtasks /query`
shows no `JarvisTest`/`JarvisMutation` leftovers (should be none — confirmed
clean at session end). Then: check whether F-C2-3 has been resolved; if
not, proceed per "ASSESSMENT OF REMAINING WORK" above without re-asking
whether to continue.
