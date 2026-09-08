# Retrospective recording of six historical v1.5-era decisions (A-5)

**Status: DRAFT, not authorized for merge.** This document was prepared under a Council ruling (session-scoped delegation, DECISION_ID CR-24-A7D9) that explicitly conditioned it on: verifying each decision against available contemporaneous evidence; distinguishing historical decision dates from this retrospective recording date; preserving uncertainty and not inventing missing decisions, approvals, or provenance; leaving unsupported records incomplete and referring their specific gaps to the Human Principal; and obtaining a fresh, explicit authorization basis before merging (this document explicitly does not reuse the B-2-specific merge authorization).

**Provenance note, disclosed (flagged by independent review):** `CR-24-A7D9` is a decision ID from this session's own, separate, session-scoped Council mechanism (a real, distinct `codex exec -m gpt-6-astra` call, independently provenance-verified against Codex's own session-store rollout files each time -- not this document's claim to verify, but the calling system's own established practice this session). It intentionally does not match this repository's pre-existing `.campaign/decisions/CR-0NN-DEC-1.md` ledger format or sequence (`CR-001` through `CR-022`, from the earlier, separate "a5-campaign" governance thread) -- these are two different decision-recording mechanisms from two different points in this repository's governance history, not one continuous ledger. This document does not assert `CR-24-A7D9` is filed in, or equivalent to, that earlier ledger.

**Recording date:** 2026-09-08 (this session). **Original decision dates:** unknown/unrecorded for all six — see per-item notes below; none of these six decisions carries a contemporaneous timestamp anywhere this document could locate.

## Background

`NOT_DONE_YET.md` finding A-5 (MEDIUM severity), dated 2026-08-13, states: *"Part 7 records five decisions, all pre-dating the build. The following decisions were made during v1.5 and appear nowhere: [six items listed]."* This session's re-audit (`HANDOVER.md` SS95.1, SS96.1) confirmed this repository has since developed a real, working mechanism for exactly this purpose — embedded `DECISION_RECORD` string constants co-located with the code they govern (`core/recovery_authorization.py`'s C-3 entry; `capabilities/local_dispatcher.py`'s F-C2-3/F-C9-6 entries) — but confirmed that mechanism has never been applied retroactively to these six original items.

**Method used for this document:** for each of the six, this session searched the current repository (source code, `HANDOVER.md`'s full history, `CLAUDE.md`) for contemporaneous or corroborating evidence, and drafted a retrospective record ONLY where genuine evidence was found. Per the Council's explicit condition, no record below asserts a decision, date, rationale, or approving party that this search did not actually turn up evidence for.

---

## 1. SQLite chosen as the persistence layer — RECORDABLE, evidence found

**Evidence:** `CLAUDE.md`'s own current, standing text states plainly: *"This repo uses Python 3.12 and the standard library only"* and *"Databases are SQLite3 at `/srv/jarvis/data/jarvis_*.db`."* Every durable-state module inspected this session (`core/audit_log.py`, `core/decision_ledger.py`, `core/campaign_state.py`, `core/safety.py`, `infrastructure/guards.py`'s `RecoveryReservationStore`, etc.) uses `sqlite3` directly, with a consistent WAL/autocommit configuration pattern noted repeatedly across `campaigns/` design documents. Correction from this document's own first draft, found by independent Fablefy review: the *pre-correction* `CLAUDE.md` (before this session's SS96.1 edit) disclosed the PostgreSQL deviation as settled fact; the *current, post-correction* `CLAUDE.md` (the version this session itself produced) has since revised that specific item to *"Still unverified... the SQLite-vs-PostgreSQL deviation."* This document cites the current, post-correction wording, not the superseded pre-correction sentence.

**What can be recorded:** the fact that SQLite is used throughout, consistently, as a deliberate and repeated architectural choice (not an accident — the same configuration pattern recurs across many independently-reviewed modules), and that this deviates from the original canonical specification's PostgreSQL requirement, is already disclosed in `CLAUDE.md`. **What cannot be recorded:** *why* SQLite was originally chosen over PostgreSQL, *when*, or *by whom* — no contemporaneous rationale was found anywhere in this repository. This document does not invent one.

**Draft DECISION_RECORD text (retrospective, incomplete):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 1)
Historical decision date: UNKNOWN (predates this session; no contemporaneous record found)
Retrospectively recorded: 2026-09-08

Decision: SQLite3 is used as the persistence layer throughout this codebase,
in every durable-state module inspected, as a consistent architectural choice.

Rationale: NOT RECORDED CONTEMPORANEOUSLY. No original justification for
choosing SQLite over the canonical spec's PostgreSQL requirement was found
anywhere in this repository's history. This gap is disclosed, not filled.

Amends: nothing (this is a factual record of existing, observable practice,
not a new policy decision).
Evidence: CLAUDE.md's own "Known Gaps" disclosure; consistent sqlite3 usage
across core/audit_log.py, core/decision_ledger.py, core/campaign_state.py,
core/safety.py, infrastructure/guards.py, and others.
Depends on: nothing.
```

---

## 2. Ollama + generic JSON-HTTP as the two LLM provider adapters — RECORDABLE, evidence found (corrected after independent review)

**Correction, disclosed:** this item's first draft stated "zero evidence found" after searching only `core/*.py` and `capabilities/*.py` for "ollama"/"provider." Independent Fablefy adversarial review found that search too narrow and identified real, on-point evidence this document had missed. This corrected version cites that evidence directly.

**Evidence:** `core/plan_safety.py` (a module `CLAUDE.md`'s own "Supporting Modules" section names) contains a section literally titled *"Provenance and planner fallback"* with a `prompt_fingerprint(provider, model, prompt, schema_version)` function and a `PlannerBreaker` dataclass whose `provider_for(configured, deterministic="deterministic")` method returns `deterministic` once open, `configured` otherwise. `tests/test_patch.py` (one of the two canonical test files `CLAUDE.md`'s own "Testing" section names) exercises this directly with real values: `prompt_fingerprint("ollama", "llama3", "objective X", "v1")` and `PlannerBreaker(...).provider_for("ollama")`. This confirms "ollama" as a concrete, tested `configured` provider string, referenced via a string-keyed `provider_for()` method signature rather than an imported client library — consistent with the original audit item's "generic JSON-HTTP" framing (no vendor SDK import found anywhere for this path). This describes what the method's own test-exercised interface accepts, not necessarily a live call path — see the wiring caveat below.

**What is NOT evidenced:** a literal "JSON-HTTP" transport implementation, or any second provider beyond "ollama" appearing in these fixtures. This document does not assert a specific HTTP client mechanism exists — only that a real, tested, provider-name-parameterized fallback mechanism exists and uses "ollama" as its example/tested provider value. **Further:** a repo-wide textual search (`grep -rl "PlannerBreaker\|provider_for\|prompt_fingerprint"`) found no caller of this mechanism anywhere outside `core/plan_safety.py` itself and `tests/test_patch.py`'s own unit tests. This is a textual-search result, not proof of absence — it cannot rule out indirect or dynamic invocation (e.g. via `getattr`/reflection) that a plain-text grep would not surface. Whether this mechanism is wired into any live planning/LLM-invocation path remains unverified either way, not established by this evidence — it may be tested-in-isolation scaffolding rather than an operative system behavior.

**Draft DECISION_RECORD text (retrospective, evidence-backed):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 2)
Historical decision date: UNKNOWN (predates this session)
Retrospectively recorded: 2026-09-08

Decision: A named, string-keyed provider concept exists in core/plan_safety.py
(prompt_fingerprint(), PlannerBreaker.provider_for()), tested with "ollama"
as a concrete provider value in tests/test_patch.py. No vendor SDK import
was found for this path, consistent with a generic (non-client-library)
access pattern, though no specific HTTP transport implementation was
directly located.

Rationale: NOT RECORDED CONTEMPORANEOUSLY for the original design choice.
Evidence: core/plan_safety.py's "Provenance and planner fallback" section;
tests/test_patch.py's prompt_fingerprint/PlannerBreaker test fixtures.
Depends on: nothing beyond what plan_safety.py itself depends on.
```

---

## 3. Deterministic planner retained as the permanent default/fallback — RECORDABLE, evidence found (corrected after independent review)

**Correction, disclosed:** this item's first draft found `core/planner.py` (the A2 module) does not describe itself in "fallback" terms, and concluded the "fallback" framing was unevidenced and should be referred to the Human Principal. Independent Fablefy adversarial review found this conclusion wrong: it correctly distinguished `core/planner.py`'s own narrow, internal use of "fallback" (meaning "no fallback list" in its own means-selection, unrelated to this item) from the actual evidence, which exists in a *different* module this draft's search never reached.

**Evidence:** `core/plan_safety.py`'s `PlannerBreaker` dataclass has a docstring that reads, verbatim: *"Falls back to the deterministic planner when a model misbehaves."* Its `provider_for(configured, deterministic="deterministic")` method literally returns the string `"deterministic"` once the breaker is open (after `max_consecutive_rejects` failures, until a `cooldown_seconds` window elapses), and the `configured` (e.g. `"ollama"`) value otherwise. `tests/test_patch.py` directly tests this transition: `provider_for("ollama")` returns `"ollama"` normally, `"deterministic"` after enough rejects, and `"ollama"` again after the cooldown recovers. This is precisely, terminologically, the "deterministic planner retained as the permanent default/fallback" decision the original audit item names -- a direct, tested match at the code/interface level (see the wiring-status caveat below for what this does and does not establish about live operation).

**Relationship to `core/planner.py` (the A2 module), clarified:** `core/planner.py` and `plan_safety.py`'s `PlannerBreaker` appear to be two distinct mechanisms -- the former is the A0-A5 pipeline's own deterministic planner (no LLM path referenced anywhere in it), the latter is a separate provider-fallback circuit breaker whose "deterministic" fallback target this document has not confirmed is the *same* deterministic planner as `core/planner.py`'s A2 module (they could be the same mechanism referenced two ways, or two separate deterministic-planning code paths from different eras of this repository's development). This narrower question -- whether `PlannerBreaker`'s "deterministic" fallback IS `core/planner.py`'s A2 planner -- was not resolved by this document's research and is flagged here rather than assumed.

**Wiring status, disclosed (found by independent re-review):** a repo-wide textual search (`grep -rl "PlannerBreaker\|provider_for\|prompt_fingerprint"`) found no caller of this mechanism anywhere outside `core/plan_safety.py` itself and `tests/test_patch.py`'s own unit tests. This is a textual-search result, not proof of absence -- it cannot rule out indirect or dynamic invocation a plain-text grep would not surface. It exists and is genuinely tested, but whether it is actually invoked from any live planning or LLM-invocation path is unverified either way by this evidence -- this may be tested-in-isolation scaffolding rather than a currently-operative system behavior. The "RECORDABLE" verdict below records that the mechanism was *implemented and tested*, not that it is confirmed *wired into* live operation.

**Draft DECISION_RECORD text (retrospective, evidence-backed, two caveats disclosed):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 3)
Historical decision date: UNKNOWN (predates this session)
Retrospectively recorded: 2026-09-08

Decision: A deterministic-planner fallback mechanism was implemented and
tested for use when a configured (non-deterministic) provider misbehaves:
core/plan_safety.py's PlannerBreaker (opens after max_consecutive_rejects
failures, recovers after cooldown_seconds), tested in tests/test_patch.py.

Rationale: NOT RECORDED CONTEMPORANEOUSLY for the original design choice.
Caveat 1 (unresolved): whether PlannerBreaker's "deterministic" fallback
target is the same mechanism as core/planner.py's A2 deterministic planner,
or a separate deterministic-planning code path.
Caveat 2 (unresolved): a textual search found no caller of
PlannerBreaker/provider_for()/prompt_fingerprint() anywhere outside
plan_safety.py and its own unit tests -- not proof of absence, and not
established one way or the other whether this mechanism is wired into
any live path.

Evidence: core/plan_safety.py's PlannerBreaker docstring and provider_for()
method; tests/test_patch.py's breaker-transition test fixtures; a repo-wide
textual grep that found no external caller (not proof of absence -- see
Caveat 2 above).
Depends on: nothing beyond what plan_safety.py itself depends on.
```

---

## 4. Declarative service registry, default-empty, as the recovery scope boundary — RECORDABLE, evidence found

**Evidence:** `CLAUDE.md`'s standing text: *"Services pre-authorized via the `JARVIS_AUTORECOVER_SERVICES` environment variable, read once at bootstrap (root-controlled, since only root sets the daemon's environment) ... Permanent deny list in code."* `core/recovery_authorization.py`'s own embedded `DECISION_RECORD` (C-3, already merged and disclosed this session) explicitly builds on this: *"Autonomous service recovery is Tier 2 ONLY for services carrying an explicit `auto_recover: true` in the operator-owned service config ... Depends on: `configs/services.yaml` being unwritable by JARVIS (ScopeGuard)."*

**What can be recorded:** the declarative, default-empty, operator-owned service-authorization boundary is real, implemented, and already partially self-documented via the C-3 `DECISION_RECORD`. **What is a genuine nuance, not an error:** the mechanism today is env-var-based (`JARVIS_AUTORECOVER_SERVICES`) per `CLAUDE.md`, while the C-3 record's own text references a `configs/services.yaml`-style config -- `CLAUDE.md` itself separately discloses `RecoveryAuthorizer.from_config()` "supports loading from a `configs/services.yaml`-style dict but has no production caller today -- no such file exists in this repo." This document records both mechanisms as they actually exist, without asserting which one the original 2026-08-13 audit item was referring to.

**Draft DECISION_RECORD text (retrospective, evidence-backed):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 4)
Historical decision date: UNKNOWN (predates this session)
Retrospectively recorded: 2026-09-08

Decision: The recovery-scope boundary is declarative and default-empty --
nothing is auto-recoverable unless explicitly, operator-authorized. Two
concrete mechanisms currently coexist: (a) the JARVIS_AUTORECOVER_SERVICES
environment variable, read once at bootstrap, root-controlled; (b) a
configs/services.yaml-style config path supported in code
(RecoveryAuthorizer.from_config()) but with no production caller and no
such file present in this repository.

Rationale: NOT FULLY RECORDED CONTEMPORANEOUSLY for the original design
choice. The Tier-2/Tier-3 policy built on top of this boundary IS recorded
(see core/recovery_authorization.py's own C-3 DECISION_RECORD, already
committed to the codebase prior to this document -- note the source string
itself self-labels "proposed entry," not formally adopted into a canonical
Part 7; this document does not claim otherwise).

Amends: nothing (factual record of existing, observable, already-partially-
self-documented practice).
Evidence: CLAUDE.md's "RecoveryAuthorizer + BlastRadius" section; C-3
DECISION_RECORD in core/recovery_authorization.py.
Depends on: configs/services.yaml (if used) being unwritable by JARVIS
(ScopeGuard) -- same dependency C-3 already states.
```

---

## 5. Bounded-retry model for recovery — RECORDABLE UNDER A DIFFERENT NAME, evidence found

**Evidence:** `CLAUDE.md`'s standing text: *"Four blast-radius axes: WIDTH, DEPTH, TIME, CLASS. Circuit-breaker transitions: `CLOSED → OPEN → HALF_OPEN`."* `infrastructure/guards.py` implements this circuit-breaker pattern directly (confirmed present this session).

**What can be recorded:** a bounded-retry-*adjacent* model exists and is real, implemented, tested -- but it is a **circuit-breaker** (CLOSED/OPEN/HALF_OPEN state machine with blast-radius limits), not literally a "retry count" model in the sense the original audit item's phrase most naturally suggests. This document records the circuit-breaker as the closest verified, existing mechanism, while explicitly flagging that it may or may not be the exact same thing the original audit item meant.

**Draft DECISION_RECORD text (retrospective, evidence-backed, naming caveat disclosed):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 5)
Historical decision date: UNKNOWN (predates this session)
Retrospectively recorded: 2026-09-08

Decision: Recovery attempts are bounded via a circuit-breaker model
(CLOSED -> OPEN -> HALF_OPEN transitions) combined with four blast-radius
axes (WIDTH, DEPTH, TIME, CLASS), implemented in infrastructure/guards.py.

Rationale: NOT RECORDED CONTEMPORANEOUSLY for the original design choice.
Naming caveat, disclosed: the original 2026-08-13 audit item's phrase
"bounded-retry model" may or may not refer to this exact mechanism -- this
is the closest verified, existing, bounding mechanism for recovery attempts
found in this repository, not a confirmed match to the original item's
intent.

Amends: nothing (factual record of existing, observable practice).
Evidence: CLAUDE.md's "RecoveryAuthorizer + BlastRadius" section;
infrastructure/guards.py's circuit-breaker implementation.
Depends on: nothing beyond what infrastructure/guards.py itself depends on.
```

---

## 6. Environmental test failures accepted as a permanent baseline — RECORDABLE, strong evidence found

**Evidence:** `HANDOVER.md` contains extensive, repeated, multi-session documentation of exactly this policy in practice -- not as a single decision record, but as a consistently-applied discipline verified fresh each session. Representative citations found this session: `HANDOVER.md` §11.3 ("Known Windows environmental failure — [VERIFIED THIS SESSION, unchanged]"), and multiple later entries re-confirming "Same one environmental failure as every prior session" and "353 passed, 1 known-environmental failure (unchanged cause)." The specific failure repeatedly cited is `tests/test_h0.py::test_symlink_escape_is_blocked` failing with `OSError: [WinError 1314]` (a Windows symlink-creation privilege limitation, not a code defect) -- though this document does not assert this remains the exact current failure count or identity as of tonight's session, since verifying that was outside this document's scope.

**What can be recorded:** the policy itself -- that environmental (not code) test failures are disclosed, tracked, and treated as a non-blocking baseline rather than either hidden or blindly assumed away -- is extremely well evidenced, repeated consistently across many sessions in `HANDOVER.md`'s own history.

**Draft DECISION_RECORD text (retrospective, well-evidenced):**
```
Part 7 Decisions Log -- retrospective entry (A-5, item 6)
Historical decision date: UNKNOWN origin, but the PRACTICE is evidenced
continuously across many prior sessions (see HANDOVER.md SS11.3 and later
entries)
Retrospectively recorded: 2026-09-08

Decision: Environment-caused (not code-caused) test failures are disclosed
explicitly, re-verified fresh each session (never assumed unchanged without
re-checking), and treated as a non-blocking baseline rather than either
hidden or silently treated as a regression. The representative example
this repository has tracked this way: tests/test_h0.py::test_symlink_escape_is_blocked
failing under Windows with OSError: [WinError 1314] (a privilege limitation
of the test environment, not a code defect).

Rationale: RECORDED IN PRACTICE, not as a single formal decision text --
HANDOVER.md's own repeated re-verification pattern (never "assume unchanged,"
always re-run and re-confirm) is itself evidence of the underlying policy
choice: disclose and track, never fabricate a false green baseline.

Amends: nothing (factual record of an already-extensively-practiced and
disclosed discipline).
Evidence: HANDOVER.md SS11.3 and repeated later confirmations (verified
by direct grep this session, not by memory).
Depends on: nothing.
```

---

## Summary

| # | Item | Status |
|---|---|---|
| 1 | SQLite as persistence layer | Recordable (fact), rationale not found; citation corrected after review |
| 2 | Ollama + JSON-HTTP providers | Recordable as implemented-and-tested -- evidence found in core/plan_safety.py + tests/test_patch.py (corrected after review; first draft wrongly said unevidenced); wiring into any live path is unverified (disclosed after re-review) |
| 3 | Deterministic planner as fallback | Recordable as implemented-and-tested -- PlannerBreaker directly evidences the fallback mechanism (corrected after review; first draft wrongly referred this to the Human Principal); two caveats disclosed: relationship to core/planner.py's A2 module unresolved, and wiring into any live path unverified (both after re-review) |
| 4 | Declarative service registry | Recordable (fact), two coexisting mechanisms disclosed honestly; minor wording correction after review |
| 5 | Bounded-retry model | Recordable under the actual existing name (circuit-breaker), naming caveat disclosed |
| 6 | Environmental-failures baseline | Recordable, strongly evidenced across HANDOVER.md's own history |

**Five of six items now have genuine, cited, current-repo evidence supporting a retrospective record (with honest gaps disclosed where rationale/dates are unknown, and one open sub-question disclosed for item 3). This document went through one round of independent Fablefy adversarial review, which returned FAIL on its first draft -- not for inventing anything, but for the inverse failure (items 2 and 3's confident "no evidence found" claims were themselves wrong, having missed `core/plan_safety.py` and `tests/test_patch.py`). Both items were corrected using the evidence the review identified, disclosed transparently above rather than silently fixed. This document has not yet received a re-review confirming these corrections.**

This document does not merge or apply any of the draft `DECISION_RECORD` text above into any source file. Per the Council's ruling, doing so requires a fresh, explicit authorization basis, not reuse of any prior merge authorization from this session.
