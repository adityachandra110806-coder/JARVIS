# F-054–F-087 Current-State Verification & Triage

Continuation of the JARVIS H0 remediation workflow, per the "JARVIS H0 — NEXT REMEDIATION PHASE"
campaign order (2026-09-25). Governing principle: verify what is actually true now before deciding
what to do about it — never convert a finding's description into a confirmed defect without
checking the current repository.

This is explicitly **not** a reopening of F-020/F-049 (held, external human security review
required — see `HANDOVER.md` SS183/SS190) and **not** a new unrestricted bug hunt. F-049 remains
completely isolated from this phase.

---

## P0 — Repository reconstruction (2026-09-25)

- `git rev-parse HEAD` → `0c0e67fe0b82d723e7fe2a06d3d6757bb9c7eed4`
- `git status --short`: exactly one modified tracked file, `HANDOVER.md` (uncommitted by design,
  matching this repo's standing precedent — see `HANDOVER.md` SS194/SS195 and prior sections for
  why). A large number of untracked scratch directories/files from prior sessions
  (`.pytest_tmp_*`, `.a5_baseline_*`, `.review_*`, etc.), `.worktrees/`,
  `campaigns/F020-F049-authentication/` (untracked, held campaign's own material), `codex`,
  `error.log` — none of these are part of this phase's working set.
- Recent commits (newest first): `0c0e67f` (F-051/F-052/F-053), `cc00016` (deny-list, bootstrap,
  media disclosure, F-013, tracer, selector crash-recovery, connection cleanup), `8be690c`
  (F-042/F-044/F-046-repo-only/F-047/F-048), ... — matches the durable record in `HANDOVER.md`
  SS191–SS195.
- `HANDOVER.md` tail: `## SS195` (independent review of the F-051/052/053 batch, PASS; that batch's
  commit `0c0e67f`). No F-049-related entries since SS190; F-049 remains
  `HELD — EXTERNAL HUMAN SECURITY REVIEW REQUIRED`.
- `FINDINGS.md`: F-054 through F-087 (34 rows) all present, all `OPEN` except none closed yet in
  this phase. F-049's own row unchanged.
- `REMEDIATION_STATE.md`: confirmed **stale** — its "CURRENT CHECKPOINT" is dated 2026-09-16 and
  makes no mention of SS191–SS195 or the two commits above. Not authoritative; `HANDOVER.md` is.
  Not updated as part of this phase (out of this phase's scope; noted for a future session).
- `campaigns/` subdirectories present: `A4-recovery-admission-persistence`,
  `A4-recovery-authorizer-persistence`, `A5-advancement`, `A5-campaign-identity`,
  `A5-continuous-cycle`, `A5-decision4-evidence-closure`, `A5-event-class-taxonomy`,
  `A5-pipeline-wiring`, `B2-tool-registry`, `C4-disagree-loudly`, `F020-F049-authentication`,
  `H0-recovery-privilege`, `historical-decisions-retrospective`, `T1-remediation`, `T2-remediation`
  — 14 besides `F020-F049-authentication`, matching F-086's own count claim (verified below).
- No pre-existing `defect-remediation-2026-09-20/` campaign directory existed before this phase;
  created fresh. No `council-requests/` or `evidence/` directory existed before this phase; created
  fresh.

**P0 gate: PASSED.** No unexplained repository drift found; state is internally consistent with the
durable record in `HANDOVER.md`.

---

## P1 — Baseline test (2026-09-25)

Canonical command per `pytest.ini`'s own `addopts = -m "not live"` (hermetic default), run as
`pytest -q tests capabilities/tests` (this repo's established scoping — a bare `pytest -q` from the
repo root also picks up unrelated scratch/worktree directories and fails to collect; see prior
sessions' own notes on this).

**Result: `1423 passed, 2 skipped, 21 deselected, 0 failed` in 184.30s.**

This is a clean run — the previously-tracked intermittent flake (F-087,
`tests/test_a3_bounded_execution.py::test_randomized_temp_name_polling_race_has_no_destructive_or_torn_result`)
did not fire this time, consistent with its own recorded disposition (intermittent under
full-suite load, not deterministic). Historical `1423 passed` figures cited in prior `HANDOVER.md`
sections are corroborated, not merely assumed.

**P1 gate: PASSED.** Baseline recorded; no production modification has begun.

---

## F-087 disposition (no verification needed — already fully resolved by this session's own prior work)

F-087 was itself recorded, investigated, and dispositioned earlier in this same overall campaign
(`HANDOVER.md` SS193 item 3). Current status: `REPRODUCED-ONCE, NOT-ROOT-CAUSED`, tracked as a
low-priority, non-blocking finding per Council's own explicit ruling (do not disable, do not weaken
assertions). Verdict for this phase: **ALREADY-DISPOSITIONED** — no further P2 action required.

---

## P2 — Verification table (F-054–F-086)

*In progress — three parallel read-only verification passes dispatched (F-054–F-064, F-065–F-075,
F-076–F-086). Table below will be filled in as each returns.*

| Finding | Current Verdict | Evidence (current) | Actual Defect | Remediation Class | Authorization | Next Action |
|---|---|---|---|---|---|---|
| F-054 | CONFIRMED | `core/campaign_state.py:112-128` retries only WAL/schema on the same connection, unlike `idempotency.py`/`decision_ledger.py`'s fresh-connect-per-attempt siblings; 15x8/30x8 races produced 0 failures | yes (inconsistency; not reproduced as a live failure) | small-code-fix + new-test | TBD in P3 | candidate for AUTHORIZED NOW |
| F-055 | CONFIRMED | `core/coordinator.py:400-402` non-dict-step branch and `continuous_cycle.py:170`/`330-334` MALFORMED_HANDOFF path both confirmed uncovered by any test | yes | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-056 | CONFIRMED (doc claim false, but NOT a real coverage gap) | `CLAUDE.md:100` claim is false for `test_h0.py` specifically, but `RecoveryAuthorizer`/`BlastRadius` ARE tested elsewhere (72 occurrences across 8 other test files, enumerated) | doc-only (no real coverage gap) | trivial-doc | TBD in P3 | candidate for AUTHORIZED NOW |
| F-057 | CONFIRMED | `CLAUDE.md:93` documents `JARVIS_PLANNER_PROVIDER`; zero reads anywhere in `.py` code, repo-wide grep | yes | trivial-doc | TBD in P3 | candidate for AUTHORIZED NOW |
| F-058 | CONFIRMED | `core/bootstrap.py:45-46` -- identical literal default path for `JARVIS_SAFETY_DB`/`JARVIS_AUTONOMY_DB`, verbatim still present | yes | small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW |
| F-059 | CONFIRMED | `local_dispatcher.py` `move_file` (~992-1008) has no `st_nlink` precondition unlike `write_file`/`read_file`; docstring's own test-file citation is itself stale/wrong too | yes | small-code-fix + new-test | TBD in P3 | candidate for AUTHORIZED NOW; same disclosure-bug class this session already fixed for describe_image/analyze_video |
| F-060 | CONFIRMED | `resume_after_restart()` (`a5_gate.py:285`) confirmed uncalled by `continuous_cycle.py`/`coordinator.py`'s actual imports | yes | bigger (driver-wiring design decision) | TBD in P3 | likely COUNCIL REQUIRED (A5 §11 semantics, design choice on whether/where to wire it) |
| F-061 | CONFIRMED | `continuous_cycle.py:251,472` empty-tuple default makes `plan_safety.py`'s max-high-risk-steps check a structural no-op, mechanism verified in `plan_safety.py:65,98-99` | yes | small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW (module not yet production-wired, low risk) |
| F-062 | CONFIRMED | `campaign_registration.py:11-13` docstring vs `is_authorized()` (256-267) tension confirmed; verified safe in practice (CONFIRMED phase gated on a fresh ledger read at write-time) | doc-only (no live exploit) | trivial-doc | TBD in P3 | candidate for AUTHORIZED NOW |
| F-063 | **NO DEFECT** (downgraded from informational/unverified) | `route_entrypoint.py` genuinely never calls `validate_plan_graph()`, BUT the upstream `~/.claude/skills/route/SKILL.md:174` was checked directly and DOES call it before invoking route_entrypoint.py -- the finding's own flagged unknown is now resolved | no | n/a | n/a | CLOSE as verified-benign; update FINDINGS.md disposition from OPEN to a verified-non-defect status |
| F-064 | CONFIRMED | `event_instance.py:161-170` -- code already correctly fail-closed (isinstance check rejects int/bool); purely a missing regression test | yes (test-coverage gap only, not a behavior defect) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-065 | CONFIRMED | `core/observation_sources.py:118-122` -- `threshold` never bounded, only `percent` is; a negative `threshold_percent` fires every alert | yes | small-code-fix + new-test | TBD in P3 | candidate for AUTHORIZED NOW (isolated, low-risk) |
| F-066 | CONFIRMED | `capabilities/scheduling.py:137-143` `task_exists()` collapses all nonzero `schtasks` exits to "absent", unlike sibling `delete_task()`'s stderr-match distinction | yes | small-code-fix + new-test | TBD in P3 | candidate for AUTHORIZED NOW |
| F-067 | CONFIRMED | `capabilities/documents.py:42` -- non-Latin-1 chars silently become `?` via `.encode("latin-1", errors="replace")`, undisclosed | yes | trivial-doc or small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW |
| F-068 | CONFIRMED | `HARDWARE_RUNBOOK.md` has 17 stage sections (Stage 0-15 + 9b); `CLAUDE.md:113` still says "15-stage" | yes | trivial-doc | TBD in P3 | candidate for AUTHORIZED NOW |
| F-069 | CONFIRMED | `core/planner.py` imports nothing from `plan_safety`; `AuthorityEnvelope.max_steps` is a wholly independent, caller-supplied bound | yes | bigger (architectural) | TBD in P3 | not currently exploitable (A0-A5 pipeline inactive); likely COUNCIL REQUIRED if a code fix (not just doc) is pursued, since it touches the not-yet-activated A0-A5 pipeline's own governance track -- NOT F-049-adjacent |
| F-070 | CONFIRMED | `tools/interpreter_trace.py:451-455` (drifted from ~433-437) -- `open(path)` (no mode) stays HIGH; `open(path,"r")` downgrades to MEDIUM, inverted signal for identical taint | yes | small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW |
| F-071 | CONFIRMED | `capabilities/local_dispatcher.py:689-690` (drifted from ~656-657) -- "owned by another session" guard has zero test coverage, confirmed via grep | yes | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-072 | CONFIRMED | `capabilities/local_dispatcher.py:685-686` (drifted from ~652-653) -- wildcard-task-name rejection has no dedicated test | yes | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW, batchable with F-071/F-083 (same file/area) |
| F-073 | CONFIRMED | `capabilities/local_dispatcher.py` -- `max_excerpt`/`max_response_bytes`/`_MAX_FETCH_URL_CHARS` all confirmed untested | yes | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-074 | CONFIRMED (architectural gap, not currently exploitable) | `core/route_entrypoint.py:319-350` (RecoveryAwareDispatcher) is the sole enforcement point; `demo_harness.py` safe today only because it never sets `service` and GATE 5 fails closed when `health_check is None` | yes | bigger, or trivial-doc if fail-closed-by-construction is accepted as sufficient | TBD in P3 | likely COUNCIL REQUIRED if extracting a reusable guarantee (architecture choice); doc-only variant could be AUTHORIZED NOW |
| F-075 | CONFIRMED | four independent realpath/commonpath containment implementations, no shared code path, self-aware duplication | yes | bigger (extract shared helper) or accept-as-documented | TBD in P3 | likely COUNCIL REQUIRED for the extraction; doc-only acknowledgment could be AUTHORIZED NOW |
| F-076 | CONFIRMED | `idempotency.py:133,141-199` vs `persistent_guards.py:128,136-154` -- constant and backoff formula byte-for-byte identical today, nothing enforces staying in sync | no (maintainability risk, not a functional bug -- both currently match) | small-code-fix (extract shared helper), optional | TBD in P3 | candidate for AUTHORIZED NOW if pursued, or accept-as-documented |
| F-077 | CONFIRMED | `interpreter_trace.py:374-384` (drifted from ~356-366) -- `self.tainted` genuinely omitted from the saved/restored tuple | yes (bounded to false positives only, per original assessment, undisputed) | small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW |
| F-078 | CONFIRMED | `interpreter_trace.py:457-462` (drifted from ~439-444) -- both branches produce identical `sink = None`, confirmed dead | yes (no functional impact) | trivial-doc or small-code-fix | TBD in P3 | candidate for AUTHORIZED NOW |
| F-079 | CONFIRMED | `test_research.py:480-513` -- zero matches for IPv6 zone-id/decimal/octal/hex host literals in the SSRF matrix, confirmed by grep | no (test-coverage gap, not a proven functional bug) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-080 | CONFIRMED, but already a disclosed/accepted trade-off in the code's own comments (write_file:835-839) | `local_dispatcher.py:840-856` (pathname stat) vs `:908-917` (fd-bound fstat) asymmetry confirmed real | yes, but pre-disclosed | n/a as filed (a real fix is a bigger design change) | TBD in P3 | recommend: no action needed beyond what's already disclosed, unless Council wants the asymmetry closed |
| F-081 | CONFIRMED | `local_dispatcher.py:762-794` `run_python`'s cleanup `finally` block appears to cover all exit paths; no test asserts it | no (test-coverage gap only, no proven leak) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-082 | CONFIRMED | `test_local_dispatcher.py:1025-1031` non-mapping-args test only covers 6 of the full action set; all route through the same shared `_action_args()` (484-732) | no (coverage gap, behavior very likely identical) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-083 | CONFIRMED | `local_dispatcher.py:667-684` -- missing `start_time_hhmm` case has no dedicated test; the one nearby test covers a malformed/past value, not a missing one | no (coverage gap; validation code itself is structurally sound) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW, batchable with F-071/F-072 (same file/area) |
| F-084 | CONFIRMED | `test_mission_runner.py` -- zero `ActionStatus.UNKNOWN` assertions anywhere in the file; the one such assertion repo-wide (`test_h0.py:801`) is an unrelated raw-AuditLog unit test, confirmed not to cover this path | no (assertion gap; code behavior correct by inspection) | new-test-only | TBD in P3 | candidate for AUTHORIZED NOW |
| F-085 | CONFIRMED (all 7, AST-verified, zero drift) | all 7 exact original citations still unused, including `reconciliation_sweep.py:71`'s `sys` re-verified specifically since that file was touched by this session's own F-051 fix | yes (cosmetic/lint-level, no behavior risk) | trivial-doc (i.e. trivial deletion) | TBD in P3 | candidate for AUTHORIZED NOW, single low-risk batch |
| F-086 | CONFIRMED, with one fully-explained drift | now 15 non-F020-F049 campaign subdirectories, not 14 -- the 15th is `defect-remediation-2026-09-20/` itself, created THIS session/phase (self-referential, not a contradiction); original 14's self-reported statuses spot-checked and consistent | n/a (informational, doc-hygiene only) | n/a | TBD in P3 | no action needed; informational only |
| F-087 | ALREADY-DISPOSITIONED | HANDOVER.md SS193 item 3 | n/a (tracking finding, not a defect) | n/a | already ruled | none |

**P2 gate: PASSED.** All 34 findings (F-054–F-087) have a documented current disposition. Summary:
32 of 34 CONFIRMED as accurately describing current code/tests (one is doc-only/no real gap:
F-056; one is a pre-disclosed accepted trade-off: F-080). **F-063 is a genuine NO-DEFECT** — its
own flagged unknown (does the upstream `/route` skill call `validate_plan_graph()`?) was checked
directly against `~/.claude/skills/route/SKILL.md` and confirmed yes. Zero findings were
FALSE-POSITIVE, DUPLICATE, or OBSOLETE outright, though F-054/F-076 are closely related
(campaign_state.py vs. the idempotency.py/persistent_guards.py pair) without being literal
duplicates. Zero findings required opening `campaigns/F020-F049-authentication/` or touched F-049
in any way — the F-049 firewall held cleanly across all three verification passes.

---

## P3 — Batch classification

Per the campaign order's own four classes. Nothing below has been implemented yet.

### AUTHORIZED NOW (confirmed, bounded, isolated -- covered by this repo's existing standing
practice that ordinary, localized bug/test-coverage fixes with no architecture/authority/security-
guarantee change don't require a fresh Council ruling per item, the same class SS193 already
applied to the five original bug-hunt fixes)

**Batch 1 -- trivial documentation/hygiene (zero behavior risk, single combined batch):**
F-056 (CLAUDE.md test_h0.py overclaim), F-057 (JARVIS_PLANNER_PROVIDER dead-doc), F-058
(SAFETY_DB/AUTONOMY_DB default collision), F-062 (campaign_registration.py docstring softening),
F-068 (HARDWARE_RUNBOOK stage-count drift), F-085 (7 unused imports, AST-confirmed).

**Batch 2 -- local_dispatcher.py test-coverage gaps (same file/area, per the campaign order's own
"group findings sharing the same code path" preference):** F-071, F-072, F-073, F-081, F-082,
F-083 (all new-test-only, zero production code change).

**Batch 3 -- small, isolated code fixes with real (if low-severity) behavior implications:**
F-059 (move_file hardlink precondition, same disclosure-bug class already fixed this session for
describe_image/analyze_video), F-065 (observation_sources.py threshold bound), F-066
(scheduling.py task_exists() return-code handling), F-067 (documents.py generate_pdf Latin-1
disclosure), F-070 (interpreter_trace.py inverted open() severity), F-077 (interpreter_trace.py
tainted-state leak), F-078 (interpreter_trace.py dead conditional).

**Batch 4 -- remaining isolated items:** F-054 (campaign_state.py cold-open retry pattern), F-055
(coordinator.py/continuous_cycle.py MalformedHandoff test coverage), F-061 (continuous_cycle.py
high_risk_actions empty-default no-op), F-064 (event_instance.py int/bool-rejection test), F-079
(test_research.py SSRF matrix gap -- Linux-target cases untestable on this Windows host, disclose
that limitation rather than fake coverage), F-084 (test_mission_runner.py UNKNOWN-status
assertion gap).

**Accept-as-documented / no code change needed:** F-076 (idempotency.py/persistent_guards.py
duplicate retry logic -- real but a bigger refactor than warranted for a currently-matching,
currently-correct pair; recommend disclosing the maintenance risk in both files' docstrings rather
than a speculative extraction touching two already-tested production modules), F-080 (write_file's
pathname-stat TOCTOU window -- already disclosed and accepted in the code's own comments; no
further action recommended), F-086 (informational only, no defect).

**No defect, evidence-only correction:** F-063 -- update `FINDINGS.md`'s own disposition to
reflect the now-resolved status (upstream skill layer confirmed to call `validate_plan_graph()`).
Not a code change; a ledger correction, per this repo's established F-013/F-041/F-043-style
practice for a finding resolved by new evidence rather than a fix.

### COUNCIL REQUIRED (architecture/design decisions this Director does not self-select)

- **F-060** — whether/where to wire `core/a5_gate.py`'s `resume_after_restart()` into the actual
  A5 driver (`continuous_cycle.py`/`coordinator.py`), touching A5 §11's "sole exception" semantics.
  A design decision, not a bug fix. Council request to be drafted.
- **F-069** — whether `core/planner.py`'s A2 pipeline should structurally enforce
  `core/plan_safety.py`'s global caps, or whether the current independent-bound design is
  intentional and just needs documenting. Touches the not-yet-activated A0-A5 pipeline's own
  governance track (per `CLAUDE.md`'s "PARTIALLY AUTHORIZED" framing) -- **not F-049-adjacent**,
  but still a real architecture question this Director should not resolve unilaterally. Council
  request to be drafted.
- **F-074** — whether to extract `MissionRunner`'s service-vs-action routing guarantee into
  something reusable (a real design change to a safety-critical dispatch boundary), or accept the
  current fail-closed-by-construction behavior as sufficient and just document the constraint more
  prominently. Council request to be drafted (offering both options, not selecting one).
- **F-075** — whether to extract the four independently-implemented realpath/commonpath
  containment checks into one shared helper (touches `security/scope_guard.py`,
  `core/executor.py`, `core/codex_cli_dispatcher.py`, `capabilities/local_dispatcher.py`
  simultaneously -- exactly the kind of cross-cutting, multi-module change section 7 says not to
  bundle with ordinary fixes) or accept the current self-aware duplication as documented risk.
  Council request to be drafted.

### HUMAN PRINCIPAL / EXTERNAL ACTION

None identified in this batch.

### BLOCKED

None identified in this batch -- no required evidence, tooling, authorization, or infrastructure
is currently unavailable for any of the 34 findings' own verification (F-079's Linux-specific
gap is a disclosed test-coverage limitation, not a blocker on the finding's own disposition).

### GOVERNANCE FIREWALL CONFIRMATION

Zero of the 34 findings required touching `campaigns/F020-F049-authentication/` or the held
controller-service design. F-069 and F-074 sit closest to broader governance territory (the
A0-A5 pipeline and `MissionRunner`'s own dispatch boundary, respectively) but neither is
F-049-adjacent -- confirmed independently by two of the three verification passes.

**P3 gate: PASSED (classification only).** No implementation has begun. Next: draft the four
Council-request packages, apply the F-063 evidence-only correction, then begin Batch 1
(trivial documentation/hygiene) as the first concrete AUTHORIZED NOW implementation cycle.
