# Decision session G — G1, G2, G3, G4, G5, G6

**DRAFT — options and suggestions for a Council ruling under G-3 (prepared by a Claude agent 2026-11-28).** Nothing here is a decision or a ruling. It has not yet been cross-checked by Codex.

Sources: `Downloads\JARVIS-DECISION-PACKS-2026-11-27.md` (packs G1–G4 and the 11-28 corrections block at the top), `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md` (section G, rows 90–95, and the 11-28 owner decisions at lines 130–166), `Downloads\JARVIS-G6-ROUTE-SKILL-PROPOSED-TEXT-2026-11-28.md`, `followups\wave1-2026-11-28\DECISION-PACKS-CITATION-CHECK.md` (G1–G4 all **READY**; G2 has an optional PR #1 note), `followups\wave1-2026-11-28\B6-KILLSWITCH-REOPEN-SCOPE-DRAFT.md`. Repo facts were re-checked read-only at master `87aaf21` (and PR #1 at `origin/wip/f092-and-runbook-hardening` = `370f8c5`).

**How this sheet is used.** Under **G-3** (Decisions:157–161), Council (a separate read-only Codex session, key `COUNCIL-<item>-rN`) rules on each item. The ruling is recorded as "Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed)." Aditya can overrule any ruling. Kept limits: Council never merges or pushes, master is never touched, and money, accounts, the server and physical drives still need Aditya. Each pack ends with "Evidence suggests (not a decision)", and that line is quoted per item. **Suggestion** lines are this agent's view, labelled as such. Every "next step" is proposed only.

"Decisions" = `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md`. "Packs" = `Downloads\JARVIS-DECISION-PACKS-2026-11-27.md`. Code paths are relative to `01-CORE-ENGINE/`.

## Order and dependencies
- **G3 first.** Product scope sets intended use. G1 turns it into per-component roles, and G2 sets the review rules (Packs:324, :345, :366). If Council rules G1 before G3, every G1 row should be conditional on G3.
- **G2 next.** It is independent of host and money. It decides how much review any later capability change needs.
- **G1** after G3 (and ideally G2). The G1 rows for scheduling and voice are Windows-bound, so they touch B4 (target host), which was **DEFERRED** on 11-28 (Decisions:138).
- **G5** is coupled to: PR #1 (holds the G5 runbook note, **DEFER** until a real Linux Gate B PASS, Decisions:131), B4 (deferred), F-093/F-094 (no unit may be enabled while they are open), the B6 KillSwitch scope (full integration merge held until a daemon entry point is named, B6 draft line 24), and G1's "daemon" row. **G1's daemon row and G5 are the same question.** Rule them together.
- **G4** is mostly independent. F8 (retrospective record, which covers G-1 SQLite history) was already decided **MERGE WITH CORRECTIONS** (Decisions:153). Part 9 and Volume I depend on a canonical document that is not in the repo.
- **G6** is independent. It edits a user-level skill file outside the repo. It closes I8's DEC-42/WP-12a item with it (`Downloads\JARVIS-I8-MOOT-CHECK-2026-11-28.md:15`).

---

## 1. G3 — Product scope where capability intent is unresolved
**Question:** Which workflows, operators, environments and autonomy limits are in scope for JARVIS, where capability purpose is still unsettled?
**Why it matters:** The 09-25 ruling reserved "abandon or materially change product scope where unwired capability intent remains unresolved" to the owner (`Downloads\jarvis-audit-2026-09-25\COUNCIL_RULING_audit_followups.md:46,53`). Under G-3 this now goes to Council. HANDOVER:20732 lists the open classification questions: capabilities production-later vs demo, Codex vs Local dispatcher, A3 retire vs milestone, daemon in-repo vs runbook amendment. Facts at 87aaf21:
- No production entry point reaches any capability module. Nothing in `core/`, `security/`, `infrastructure/` or `tools/` imports `capabilities` (git grep, 87aaf21).
- The only production subprocess entry, `core/route_entrypoint.py`, builds `CodexCliDispatcher` (`:183`, `:317`).
- CLAUDE.md states the project's purpose as the safety kernel for an infrastructure-recovery daemon. The target is Ubuntu 24.04.

| Option | Cost / effort / risk |
|---|---|
| 1. Narrow initial scope | Name a small set of workflows (for example, infrastructure recovery on one Ubuntu host, with the operator named), with explicit action limits. Lowest evidence burden. Later scope additions need linked decisions. |
| 2. Staged roadmap | Assign each capability to initial / production-later / demo / out of scope by workflow. Larger evidence burden, and a risk of committing too early to modules with named hardware or credential gaps. |
| 3. Keep unresolved workflows demo-only | Only a defined demonstration scope while intent develops. Postpones real workflow feedback. Reversible. |
| 4. Defer with a trigger | Requirements and acceptance criteria stay unsettled, and G1 stays mostly blocked. |

**Pack:** "Documented implementation and testing leave room for different product scopes because the lifecycle record still treats these roles as owner choices." (Packs:368)
**Suggestion (Claude agent, not a ruling):** Options 1 and 3 combined. The initial product scope is the infrastructure-recovery daemon on a single Ubuntu 24.04 host (host still to be chosen under B4), with autonomy limited as already governed (AutonomyDial, Tier 3 never unattended). All unresolved capability workflows are **demo/development only** until a later linked decision. Revisit trigger: B4 host chosen **and** F-093/F-094 remedied (the conditions under which anything can run in production at all).
**Proposed next step:** Claude records the ruling. G1 rows are then ruled against it.
**Reply format for Council:** `G3: RULING option <n> <workflows, environment, operators, autonomy limits, revisit trigger>`

## 2. G2 — Capability safety classification (S / A / N)
**Question:** Adopt, amend or replace the October S/A/N proposal, and which review controls follow from each class?
**Why it matters:** It is the shared basis for how much review a capability change needs (Fable test plans used it, proposal :28). Decisions:91 records it as "not adopted".
- **Criteria (proposal :2–5):** S = reaches real execution or the H0 gate path, spawns processes, writes OS state, or listens on the network. A = feeds planning/lessons, persists state, or makes outbound calls. N = pure local transform.
- **Revised totals (proposal :34):** S 11 files, A 6, N 1, after image and video moved from N to A (:32–33).
- **Proposal basis:** a static scan pinned to b837670 (:2).

**New evidence from this re-check at 87aaf21 (verified):** `capabilities/reflection.py` is proposed as **A** (:19), but it imports `demo_harness.build_throwaway_runtime, run_project` (`reflection.py:40`). It builds a throwaway Runtime (`:94`) and runs `run_project(rt, steps)` (`:73`). That function constructs a `LocalDispatcher` and real `MissionRunner` executions (`demo_harness.py:96–99`), and reflection's own docstring says so (`reflection.py:3–5`). It also `rmtree`s its temp root (`:117`). By the proposal's own S criterion ("reaches real execution or the H0 gate path"), reflection reads as **S**, not A. The other modules' sink patterns (subprocess / socket / urllib / http.server / sqlite3 / playwright) match the proposal rows at 87aaf21. The cross_device_sync row's "held F-092 fix" is now PR #1 (citation check, G2 note).

| Option | Cost / effort / risk |
|---|---|
| 1. Adopt the revised matrix as is | No extra work. Carries the reflection mismatch and the b837670 pin. |
| 2. Amend, then adopt | Re-pin to 87aaf21. Move reflection to S. Update the cross_device_sync note to PR #1. Add a tie-break rule ("class follows the most dangerous reachable call; unclassified = S"). Small effort. |
| 3. Reject and use per-action classification | Classify at the `tool_registry` tier/action level instead of per module. Larger rewrite, and less continuity with prior test plans. |
| 4. Defer | No shared basis for review rules. |

**Pack:** "The two reclassifications show that reading actual file operations can change a classification based on the first scan." (Packs:347)
**Suggestion (Claude agent, not a ruling):** Option 2. Amended classes: **S** = local_dispatcher, demo_harness, memory_documents_integration_harness, scheduling, scheduling_demo, deployment, security_assistant, voice, cross_device_sync (+server), messaging_whatsapp, **reflection**. **A** = research, product_memory, smart_home (becomes S if any control action is added), image_understanding, video_understanding. **N** = documents. Proposed review controls:
- **S:** any change needs an independent review (Codex/Claude cross-review, per B11), Windows and Linux test runs, and a written Decision section in the PR.
- **A:** cross-review plus tests.
- **N:** normal PR review.

Classification is not authorization. It grants no production use (that is G1/G3).
**Proposed next step:** Claude writes the amended matrix as a short versioned record (pinned to 87aaf21) for the PR route that Javed reviews. It would not be in the repo until a PR is approved.
**Reply format for Council:** `G2: RULING option <n> <criteria, per-module classes, review controls>`

## 3. G1 — DEC-47 lifecycle for 18 components
**Question:** Give each of the 18 owner items a lifecycle (production-later / demo-dev / retire / keep), and state the roles of LocalDispatcher, A3 (`core/executor.py`), `core/evidence.py` and the daemon.
**Why it matters:** All 18 are class 9, "UNKNOWN (owner required)" (lifecycle map `followups\pre-cleanup-2026-09-28\02-COMPONENT-LIFECYCLE-MAP.md:16–20,23–25`; inventory `01-MASTER-CODEBASE-INVENTORY.md:20`; HANDOVER:20780,20782: "17 modules + daemon = 18"). Under the map, none is safe to delete until decided. Facts that cut across all rows:
- **Hermetic suite.** The governed `pytest.ini` runs `capabilities/tests` as part of the hermetic baseline (`pytest.ini:2`). Kernel tests also import capability modules: `tests/test_review_regressions.py` (cross_device_sync, research, video_understanding), and `tests/test_objection.py` and `tests/test_path_containment.py` (local_dispatcher). **Retiring a module means changing tests and the baseline,** and the only third-party dependencies (Pillow, OpenCV/numpy, Playwright) exist for image, video and messaging (`capabilities/requirements.txt`).
- **"Retire".** Below this means archive through a PR, with history preserved in git. No deletion outside git is implied.

| # | Component | Evidence of use at 87aaf21 (non-test importers; test files) | Options | Suggestion (Claude agent) |
|---|---|---|---|---|
| 1 | research.py | LocalDispatcher, `campaigns/T2-remediation/repro_dns_rebinding.py`; 3 test files. Real outbound HTTP with SSRF guard (`:1–14`) | prod-later / demo / retire / keep | **Production-later candidate** (a safe retrieval primitive that a planner tool could call), demo-only until G3 and an S/A review |
| 2 | documents.py | LocalDispatcher; 3 test files. Stdlib PDF build, N class | prod-later / demo / retire / keep | **Demo/dev** (no production workflow named); low cost to keep |
| 3 | image_understanding.py | demo_harness, LocalDispatcher; 3 test files. Pillow; deterministic CV, "PARTIAL", no vision model (`:3–12`) | prod-later / demo / retire / keep | **Demo/dev**. Revisit if a vision backend is chosen |
| 4 | video_understanding.py | demo_harness, LocalDispatcher; 4 test files (incl. a kernel test). OpenCV/numpy | prod-later / demo / retire / keep | **Demo/dev** (same as image) |
| 5 | scheduling.py | LocalDispatcher, scheduling_demo; 3 test files. **Windows-only** `schtasks.exe` (`:1–3`, `:125`) against an Ubuntu target | prod-later (needs a Linux port, e.g. a systemd timer) / demo / retire | **Demo/dev (Windows only)**. A Linux redesign would be a new item, not this module |
| 6 | voice.py | no non-test importer; 1 test file. **Windows-only** `System.Speech` via `powershell.exe` (`:7–11`, `:63`); no mic | demo / retire / keep | **Demo/dev (Windows only)** |
| 7 | messaging_whatsapp.py | no non-test importer; 1 test file. Playwright UI automation reaches only the login page; no session (`:1–13`) | demo / retire / keep | **Demo/dev**, never production without a separate decision (external-account automation) |
| 8 | smart_home.py | no non-test importer; 1 test file. Read-only SSDP discovery; no hub (`:1–13`) | demo / retire / keep | **Demo/dev** |
| 9 | security_assistant.py | no non-test importer; 1 test file. Wraps `tools/interpreter_trace.py` plus a secrets regex scan (`:1–14`) | prod-later (as an operator dev tool) / demo / keep | **Keep as a dev tool** (defensive, repo-only); not a production daemon capability |
| 10 | deployment.py | no non-test importer; 1 test file. Starts and stops a toy HTTP health artifact (`:1–13`) | demo / retire / keep | **Demo/dev** |
| 11 | cross_device_sync.py | its server module; 2 test files (incl. a kernel test). Open F-010 (FINDINGS:121, PR #11 approved, merge after #1) and F-092 (FINDINGS:275, PR #1 deferred) | prod-later / demo / retire | **Demo/dev**, with F-010/F-092 PRs proceeding as already decided. Network listener = S class |
| 12 | cross_device_sync_server.py | 12-line `__main__` launcher (`:1–11`); no importer | follows #11 | **Follows #11** |
| 13 | product_memory.py | LocalDispatcher; 1 test file. Own SQLite, separate from H0 DBs (`:1–11`) | prod-later / demo / keep | **Production-later candidate** (the only product-layer memory type, per CLAUDE.md); demo-only until G3 |
| 14 | reflection.py | no non-test importer; 2 test files. Runs real MissionRunner through demo_harness (`:40,:73,:94`); the only caller of core/evidence.py | prod-later / demo / retire | **Demo/dev**. Any production use would also need B9 (A5 activation, lessons into a planner) |
| 15 | LocalDispatcher (`local_dispatcher.py`) | demo_harness, memory_documents_integration_harness, reflection; 5 test files incl. kernel tests. Production `/route` uses CodexCliDispatcher instead (`route_entrypoint.py:183,317`). Open F-008 (FINDINGS:119; PR #7 approved, `run_python` default-off) | production dispatcher / dev-test dispatcher / retire | **Dev/test dispatcher** (role: demos and hermetic tests through real gates). Not a production dispatcher unless a later decision says so |
| 16 | A3 `core/executor.py` | no non-test importer; 7 test files (`test_a3_*`, `test_tool_registry`, `test_path_containment`, `test_objection`, `test_review_regressions`). Map: "test-only by contract; a verified milestone" (map :16). Related F-087 open (FINDINGS:270) | keep as milestone / retire as legacy | **Keep as a reviewed milestone (retain, not production)**. Retiring would remove reviewed evidence and 7 test dependencies |
| 17 | `core/evidence.py` | only `capabilities/reflection.py:36`; `tests/test_patch.py` | keep (follows reflection) / retire | **Keep, follows #14**. Note the kernel test dependency |
| 18 | daemon `main` | **Absent**: no `main.py` or `__main__.py` tracked; the runbook names `python -m main` (map :20). See **G5** | in-repo (write it) / amend runbook | **Rule with G5** |

**Pack:** "The inventory already gives Aditya a per-component decision list." (Packs:326)
**Suggestion (Claude agent, not a ruling):** Adopt the per-row suggestions above as one G1 ruling, conditional on G3. In summary:
- **Production-later candidates:** research, product_memory.
- **Kept, non-production:** A3 (milestone), core/evidence.py, security_assistant (dev tool), LocalDispatcher (dev/test dispatcher).
- **Demo/dev:** everything else.
- **Retire now:** nothing (retiring costs test and baseline changes and gains nothing urgent).
- Mark demo/dev status in each module's docstring through a later docs PR, so labels can't drift into production use.

**Proposed next step:** Claude records the ruling. A docs-only PR (labels plus a lifecycle table) goes to Javed. Any retire choice would need its own PR with a caller/test review.
**Reply format for Council:** `G1: RULING <row-by-row lifecycle>; roles: LocalDispatcher <..>, A3 <..>, evidence.py <..>, daemon -> see G5`

## 4. G4 — NOT_DONE_YET architecture choices
**Question:** Separate dispositions for storage (SQLite vs PostgreSQL/Redis), Volume I specs, the five Part 9 open decisions, monitoring build-vs-buy, and the 10-20 reconciliation.
**Why it matters:** NOT_DONE_YET.md (2026-08-13, written with no repo access) cites a canonical document that is **not in the repo** (`GOVERNANCE_MAP.md:154–161`; reconciliation :8–10).

| Topic | Evidence | Options |
|---|---|---|
| Storage (G-1) | SQLite everywhere vs Part 5.4's Postgres/Redis/etc. The audit "does not object" to SQLite, only to it being undeclared (NOT_DONE_YET:496–508). Reconciliation: DRAFTED, NOT MERGED, rationale not found (:37). F8 decided MERGE WITH CORRECTIONS (Decisions:153) | retain as a recorded variance / plan migration / defer |
| Volume I (A-2/A-3) | Five Fixed specs unwritten (NOT_DONE_YET:126–135). STILL OPEN (reconciliation :20–21) | reverse-engineer and ratify / defer / drop |
| Part 9 (A-4) | Five items (NOT_DONE_YET:166–176). **Unverifiable**: the canonical doc is absent (reconciliation :22) | close per item / defer until the canonical text is supplied |
| Monitoring (G-2) | Part 5.5 says reuse (Prometheus/Alertmanager); no build-vs-buy decision found (NOT_DONE_YET:510–527; reconciliation :38) | adopt reuse / record variance / defer |
| 10-20 reconciliation | 6 resolved/moot, 4 partial, 2 drafted, 8 open, at b837670, self-labelled NON-INDEPENDENT (reconciliation :1–13) | merge into the repo / keep as input / refresh at 87aaf21 |

| Option | Cost / effort / risk |
|---|---|
| 1. Retain the current implementation with explicit variances | Low cost. May preserve drift. |
| 2. Plan alignment with the canonical architecture | Migration, integration and review effort. The canonical source is not in the repo. |
| 3. Choose per topic | Each topic gets its own disposition. Cross-topic dependencies must be named. |
| 4. Defer all | Architecture and records keep diverging. |

**Pack:** "The reconciliation is a dated starting point. Its own scope gives a reason to verify the canonical source before closing Part 9." (Packs:389)
**Suggestion (Claude agent, not a ruling):** Option 3, per topic:
- **Storage:** retain SQLite as a recorded variance (single host, stdlib-only kernel). The rationale is recorded as "not found contemporaneously" (consistent with F8). Revisit trigger: multi-host deployment or a retrieval/memory substrate need.
- **Volume I:** defer, trigger = the canonical document placed in the governance record.
- **Part 9:** defer, same trigger. Supplying the PDF needs Aditya.
- **Monitoring:** defer the build-vs-buy choice until a B4 host exists. Record that no decision has been made.
- **Reconciliation:** keep as input (do not merge now). Its location follows the A6/A7 deferral (Decisions:18), and it should be refreshed at the current master before any merge.

**Proposed next step:** Claude records the per-topic ruling. No code change.
**Reply format for Council:** `G4: RULING storage <..>; Volume I <..>; Part 9 <..>; monitoring <..>; reconciliation <..>`

## 5. G5 — No daemon / entry point
**Question:** The runbook starts JARVIS with `python -m main` and installs an app-root `requirements.txt`, and neither exists. Write a daemon entry point, amend the runbook, or defer?
**Evidence (verified):**
- **Master 87aaf21:** `git ls-files` has no `main.py` and no `__main__.py`. The only requirements file is `capabilities/requirements.txt`. HARDWARE_RUNBOOK.md (02-DOCUMENTATION\03-governance) **:179** installs `/srv/jarvis/app/requirements.txt` (missing), and **:306** is `ExecStart=/srv/jarvis/venv/bin/python -m main` in the Stage 9 unit. F-090 already notes the missing requirements path (FINDINGS:273).
- **Existing `__main__` modules are not daemons.** `core/bootstrap.py:163–208` runs preflight/status. `core/route_entrypoint.py:1–6` runs one step per process. `core/reconciliation_sweep.py:182–189` is the sweep (Stage 9b timer). `core/coordinator.py:461` and the f108 launcher/worker are tools. Nothing is a long-running service loop.
- **PR #1** (`origin/wip/f092-and-runbook-hardening`, head `370f8c5`; G5 note first added in `cb6a75e` "runbook defects from Codex r1, G5 and F-095 notes", per G-2, Decisions:27):
  - Stage 4 now installs `capabilities/requirements.txt` and says "There is no root `requirements.txt`" (branch runbook :330, :339–346).
  - It **keeps** `ExecStart=... -m main` (:533) and says not to enable/start because F-093/F-094 are unresolved (:558–562).
  - It adds a note (:564–572): "No daemon entry point exists yet ... `-m main` is a placeholder for a Phase 4 entry point that has not been written or reviewed ... Do not substitute another module (for example `core.route_entrypoint` ...) without a separately reviewed decision."
  - PR #1 is **DEFERRED** until a real Linux Gate B PASS (Decisions:131), and B4 is deferred (Decisions:138). **So master still names the missing files with no warning.**
- **Coupling.** The B6 KillSwitch scope draft (line 24): "the real daemon entry point and shutdown hook therefore need a named path and separate approval ... If that path remains unresolved, hold the full integration merge." F-093 (High) makes preflight structurally unsatisfiable (FINDINGS:276), and F-094 blocks the sweep heartbeat (FINDINGS:277). So no daemon could pass preflight today, whoever writes it.

| Option | Cost / effort / risk |
|---|---|
| 1. Commission a daemon entry point (design only first) | Large: a new long-running service loop wiring the gates, KillSwitch exit-78/shutdown (B6), sweep heartbeat, and event intake. Needs design → independent review → a separate approval for implementation. It cannot be validated end-to-end until F-093/F-094 are remedied and a host exists (B4). |
| 2. Amend the runbook as PR #1 already does (placeholder plus explicit "no entry point" note); no new module now | No new code. The note reaches master only when PR #1 merges (after Gate B, i.e. after B4). |
| 2b. Option 2 plus a small separate docs-only PR with just the G5 note and the requirements path, so master stops naming missing files without waiting for B4 | Small. It will conflict textually with PR #1's runbook rewrite (PR #1 would need a rebase), and it changes the 11-28 PR #1 deferral's practical effect only for these lines. |
| 3. Redefine JARVIS as not a daemon for now (route-driven, per step), and remove the Stage 9 service unit | Changes product shape. Depends on G3. Contradicts CLAUDE.md's "daemon runs as an unprivileged systemd service" and B6's integration plan. |
| 4. Defer | Free. The B6 full integration merge stays held, and master keeps the unwarned placeholder. |

**Pack:** none (G5 has no pack). Decision row: "No daemon / entry point: runbook names `python -m main` and an app-root requirements.txt that don't exist" (Decisions:94).
**Suggestion (Claude agent, not a ruling):** Option 2 as the interim disposition (PR #1's note is the record), with **option 1 design-only** commissioned once there is a trigger: F-093/F-094 remedy design accepted, **or** the B6 KillSwitch implementation reaching its integration-merge gate, whichever comes first. Name the future path now as a placeholder (for example `core/daemon.py`, run as `python -m core.daemon`), so B6 can cite it, but write no code. Option 2b is reasonable only if Council judges the conflict cost with PR #1 worth it. G1 row 18 follows this ruling.
**Proposed next step:** Claude records the ruling. If 1-design is triggered later, Codex drafts and Claude cross-reviews under B11, then it comes back for a separate implementation ruling.
**Reply format for Council:** `G5: RULING option <n> <interim runbook disposition, future path name, trigger for design work>`

## 6. G6 — `/route` skill text contradicts the code
**Question:** Apply, edit or drop the proposed corrections to `C:\Users\DELL\.claude\skills\route\SKILL.md`, including its two **OWNER CHOICE** points.
**Evidence (verified at 87aaf21):**
- **Approval payload.** The skill builds an approval with only `approved / note / step_id` (SKILL.md:197). The code requires `content_digest = approval_digest(mission_id, index, step)` and `mission_id`, and refuses a missing or mismatched digest (`route_entrypoint.py:76–85`, `:209–212`, `:284–293`).
- **Recovery steps.** The skill says route_entrypoint "always constructs `MissionRunner` with `health_check=None`" (SKILL.md:41). The code passes a real health check and a `RecoveryExecutor` as `recovery_dispatcher` (`route_entrypoint.py:530–535`). **This misstatement is safety-relevant:** the skill implies recovery steps are refused, but they are actually routed to real `systemctl` recovery (subject to authorization and heartbeat).
- **Exit codes.** The skill lists exits up to 5. The code also has 6, 7 and 8 (`route_entrypoint.py:117–137`), 9 for `uncertain` (`:658–659`; `f108_supervision.py:163–167`), and a `cli_exit` passthrough (`:651–657`).
- **Model.** The skill says the model is always `"gpt-6-sol"` (SKILL.md:87). The P2 rule says every Codex call uses `gpt-6.2-sol` (Decisions:28).
- **File state.** Current SKILL.md SHA-256 `484E779863FEADE227659244E0A165DAD56E9755FC688D2130F8BD30532D8A5B`. The file is outside the repo, so it is not under PR or Javed review.

**Owner-choice points in the proposal:** (a) recovery steps: "This skill still does not plan recovery steps — say so and stop" **vs** "Recovery steps may be planned; handle exits 6–8". (b) Dispatcher model: `gpt-6.2-sol` **vs** keep `gpt-6-sol`.

| Option | Cost / effort / risk |
|---|---|
| 1. Apply the proposed text with choices (a) and (b) ruled | Small edit. Back up the current file (hash above) first. Fail-closed refusals already happen today, so the main gain is accuracy, especially on recovery routing. |
| 2. Apply with edits | Council names the edits, and Claude revises the proposal first. |
| 3. Disable `/route` until G3 sets product scope | Prevents use of a stale orchestration. Loses the tool for demos. |
| 4. Defer | The skill keeps describing recovery as refused when it is not. DEC-42/WP-12a stays open. |

**Pack:** none (G6 has no pack). Proposal file: "proposal only ... Whether to apply this, edit it, or drop it is Aditya's decision" (G6 file :3), now Council's under G-3.
**Suggestion (Claude agent, not a ruling):** Option 1 with:
- **(a) = "does not plan recovery steps; stop".** The recovery path carries open High F-132, F-018 and Medium F-134, and G3 has not scoped recovery workflows for `/route`.
- **(b) = `gpt-6.2-sol`.** CodexCliDispatcher runs `codex exec`, so the P2 "every Codex call" rule appears to already cover it. Council may simply confirm that.

Back up the current file before editing, and record that I8's DEC-42/WP-12a closes with G6.
**Proposed next step:** Claude saves a hashed backup copy, applies the text, and shows Aditya the diff. If Aditya prefers to make config edits himself, Claude hands him the exact text.
**Reply format for Council:** `G6: RULING option <n>; (a) <no recovery steps | recovery allowed>; (b) <gpt-6.2-sol | gpt-6-sol>`

---

## Summary of suggestions (Claude agent; Council rules)
| Item | Suggestion |
|---|---|
| G3 | Narrow scope (infrastructure-recovery daemon, one Ubuntu host); unresolved capabilities demo-only; revisit when B4 is chosen and F-093/F-094 are remedied |
| G2 | Amend then adopt: re-pin to 87aaf21, move reflection A→S, tie-break "unclassified = S", review controls per class |
| G1 | research and product_memory production-later; A3 milestone, evidence.py, security_assistant and LocalDispatcher kept non-production; rest demo/dev; retire none; daemon row → G5 |
| G4 | Per topic: SQLite retained as a recorded variance; Volume I and Part 9 deferred until the canonical doc is supplied; monitoring deferred to B4; reconciliation kept as input |
| G5 | Interim: PR #1's runbook note is the disposition; name a future path; daemon design-only when F-093/F-094 design or B6 integration triggers it |
| G6 | Apply the corrections; (a) no recovery steps in `/route`; (b) `gpt-6.2-sol`; back up first; closes DEC-42 |
