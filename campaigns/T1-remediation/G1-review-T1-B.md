# G1 Review — T1-B (protected-state inventory, F-001/F-003/F-004/F-005)

- **Cluster:** T1-B
- **Commit reviewed:** `8a49167`
- **Implementing agent:** Claude (Director) — directly, not via Codex/Worker (see REVIEW_INDEX.md note; corrected for subsequent work per Human Principal instruction, 2026-09-10).
- **Implementation model/provider:** Claude Sonnet 5 (Anthropic)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), fresh subagent, no inherited context
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT` (reviewer's own statement, with an honest caveat: ambient session context included this repo's own memory/CLAUDE.md/G0-design.md, which pre-disclose some limitations — reviewer treated those as claims to verify, not facts, and found several incomplete)

## Verdict: PASS (with findings that require rework before F-001/F-004 can be called FIXED)

The three headline claims — F-001's stale-path correction, F-004's four-runtime-artifact coverage, F-005's `mission_runner.py` protection — are real and independently verified, including empirically confirming `ScopeGuard.check_path()` actually raises on all eight newly-protected paths and that this doesn't self-block `MissionRunner`'s own writes. The "drift detection is independent and genuinely catches omissions" claim is **partially true but oversold**.

## Findings (most severe first)

1. **HIGH.** The drift scanner cannot see two of `core/objection.py`'s four real persistent files: `objections.sqlite3` (the actual row store) and `objection_state.sqlite3` — neither is in `KNOWN_FILENAMES`, and the scanner's regex structurally cannot match either (`.sqlite3` isn't `.db`, doesn't end in `.checkpoint`/`.lock`). Confirmed empirically against the live regex. This is inside the exact module the registry's own `objection_log_checkpoint` rationale discusses — the rationale only names "the checkpoint," not the other two files. The green `test_no_undeclared_persistent_state_literals_in_repo` result is not coverage evidence here; the scanner never looked.
2. **MEDIUM.** `SOURCE_ARTIFACTS` gives confident, unqualified rationale for `security/trust_engine.py` and `security/permissions.py` — **neither file exists in the repository**. Same defect class as the original F-001 bug (protecting a nonexistent path protects nothing), but unlike `agents/registry.py` (which got an explicit "does not currently exist... retained rather than silently dropped" disclosure), these two are described as if real, audited implementations. Not a live exposure, but undercuts the registry's "single source of truth, accurate rationale" premise.
3. **MEDIUM.** The `.db` branch of the drift regex silently requires a `jarvis_` prefix — undisclosed, distinct from the two limitations the design doc does disclose (text-based, directory-scoped). Concretely: `capabilities/demo_harness.py` / `capabilities/memory_documents_integration_harness.py`'s `product_memory.db` is a real, currently-writable, unregistered, unprotected persistent store that would evade the scanner even if `capabilities/` were added to scope, purely on naming grounds — and it is not covered by F-027 or any other existing finding (F-027 is about H0-gate bypass, not undeclared persistent state). New gap, not previously tracked.
4. **LOW-MEDIUM.** `decision_ledger`'s `UNRESOLVED` rationale says `core.coordinator` is "the only production-shaped consumer of DecisionLedger" — `core/continuous_cycle.py:109` also imports and takes `DecisionLedger` as a parameter. The UNRESOLVED conclusion still holds (nothing outside tests calls `run_continuous_cycle`/`run_one_continuous_cycle`), but the stated justification doesn't name the actual shape of the dormant wiring.
5. **LOW.** `audit_checkpoint_paths()` assumes `AuditLog`'s default `f"{db_path}.checkpoint"` derivation; `AuditLog.__init__` accepts an optional `checkpoint_path` override that `bootstrap.py` never uses today. Latent, not exploitable now — would silently diverge if a future change threads a custom checkpoint path through.

## Verified clean (positively checked, not just unchallenged)

- All eight newly-protected paths (`jarvis_intent.db`, `jarvis_recovery_guard.db`, `jarvis_recovery_authorizer.db`, `jarvis_recovery_claims.db`, `jarvis_audit.db.checkpoint` + `.lock`, `core/mission_runner.py`, `core/tool_registry.py`) genuinely raise `ScopeViolation` via a live `Runtime()`/`ScopeGuard` probe script.
- No over-broad breakage: `MissionRunner`'s GATE 3 only calls `check_path()` on a plan step's declared write targets, never on its own ledger writes — protecting `mission_runner.py`/the idempotency ledger doesn't self-block the runner.
- No circular import, confirmed by static trace and a live `Runtime()` construction.
- `core/mission_runner.py` is genuinely the production chokepoint (F-005's premise holds).
- `core/coordinator.py`'s CLI admin path (`campaign_state_cli_admin_db`) is real and the `UNRESOLVED` classification is honest.
- `ObjectionLog(` has zero production callers, repo-wide — `UNRESOLVED` wiring-status classification justified (separate from Finding #1's file-coverage gap).
- Test counts match exactly: 104 passed / 1 skipped (targeted), 1223 passed / 5 failed / 2 skipped (full suite) — the 5 failures are the same pre-existing, unrelated F-013 reflection-mistier failures; nothing in this commit's diff touches those modules.

## Disposition

F-005: `FIXED` (clean). F-003: `FIXED`, Finding #5 recorded separately as a new low-priority hardening item (F-037), not blocking. F-001 and F-004: return to `OPEN` — the core path corrections and four-artifact coverage are real, but the "complete inventory + drift detection" objective (Campaign Order §9) is not yet met given Findings #1-#3. Rework required before either can be called `FIXED`. New findings F-035 (unregistered `product_memory.db`), F-036 (`trust_engine.py`/`permissions.py` undisclosed staleness), F-037 (`audit_checkpoint_paths` override fragility) added to `FINDINGS.md`.

## Next step (superseded — see re-review below)

~~Per the Human Principal's 2026-09-10 instruction, this rework is routed to Codex (Worker) via `/route`, not implemented directly by Claude~~ — `/route` hard-blocked on this dev machine's failed `preflight` (kill_switch/scope_guard both ADVISORY, not OS-enforced — expected on Windows, CLAUDE.md's target is Ubuntu 24.04). Per the Human Principal's follow-up instruction, Codex was invoked directly (`codex exec -m gpt-6-astra`) as Worker instead, bypassing `/route`'s MissionRunner-gated orchestration.

---

## Re-review — T1-B-fix (commit `388f711`)

- **Implementing agent:** Codex, Astra (`gpt-6-astra`), via direct `codex exec` invocation (not `/route` — see above)
- **Implementation model/provider:** GPT-6 Astra (OpenAI, via Codex CLI)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), fresh subagent
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT` — reviewer derived its HIGH finding from its own regex probe and a controlled counterfactual (simulating `KNOWN_FILENAMES` without the two new entries and confirming identical scanner output), not from trusting the shipped test; ran its own two independent `pytest -q` passes rather than reusing either party's reported numbers.

### Verdict: **FAIL**

Finding #2 (trust_engine.py/permissions.py disclosure) is genuinely and cleanly closed — rationale text verified structurally identical to the `agents/registry.py` precedent, `FORBIDDEN_RELATIVE` untouched, no scope creep (`git show 388f711 --stat` confirms exactly the two intended files changed).

Finding #1 (HIGH, the actual drift-detection gap) is **not closed** — only relabeled:

`security/protected_state_registry.py`'s `_PERSISTENT_STATE_LITERAL_RE` has exactly three branches: `jarvis_*.db`, `*.checkpoint[.lock]`, `objection[s]*.*lock`. **None can ever match a `.sqlite3` filename.** The commit added `"objections.sqlite3"` and `"objection_state.sqlite3"` to `KNOWN_FILENAMES`, but since the regex never produces a match for those strings in the first place, those entries are inert — nothing ever reaches the `not in KNOWN_FILENAMES` check for them. The reviewer proved this empirically: re-running the scanner with a simulated `KNOWN_FILENAMES` that *excludes* the two new entries against the same fixture still returns `undeclared == set()` — identical output whether the fix is present or not. The new test (`test_scanner_ignores_registered_objection_database_filenames`) is a negative-only assertion that cannot distinguish "the scanner now recognizes these files" from "the scanner still can't see them at all" — unlike the existing `.db`-branch tests, which pair a positive catch (`test_scanner_flags_a_newly_introduced_unregistered_artifact`) with a negative non-cry-wolf check (`test_scanner_ignores_a_registered_filename`).

Not a live enforcement exposure (`KNOWN_FILENAMES` only feeds the advisory drift scanner, not `ScopeGuard.check_path()`; `objection_log_checkpoint` correctly stays `Classification.UNRESOLVED`), but the commit's own stated rationale is false, and the new test creates a false impression that coverage was verified.

Test suite: reviewer independently reproduced the clean 5-failure baseline (1224 passed, 2 skipped, 5 deselected) twice — did not reproduce Astra's earlier 15-failure anomaly under a normal invocation, consistent with the Director's own independent re-run. F-035/F-037 confirmed untouched, as required.

### Disposition

F-001/F-004 remain `OPEN` pending second correction round. F-036 (trust_engine.py/permissions.py staleness) → `FIXED`. Real fix required for the `.sqlite3` regex gap before F-001/F-004 can return to `FIXED` — routed back to Codex (Astra) for a second correction round, this time requiring a genuine positive-catch test (mirroring the `.db` branch's paired test pattern) as proof the fix actually works, not just a negative-only assertion.

---

## Second re-review — T1-B-fix-2 (commit `0f6510c`)

- **Implementing agent:** Codex, Astra (`gpt-6-astra`), via direct `codex exec` invocation
- **Reviewer:** Fablefy (Fable 5.1), fresh subagent
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT`

### Verdict: **PASS**

The `.sqlite3` regex gap is now genuinely and fully closed. Astra's fix (`security/protected_state_registry.py`: a fourth regex alternative, `[A-Za-z0-9_./]*\.sqlite3`, added to `_PERSISTENT_STATE_LITERAL_RE`'s alternation) was verified by the reviewer through direct falsification of both prior defects, not by reading the shipped test and trusting it:

- **Regex match, independently reconstructed:** the reviewer rebuilt both the pre-fix (`388f711`) and post-fix (`0f6510c`) regex literals from `git show` and confirmed the new one matches `"objections.sqlite3"`, `"objection_state.sqlite3"`, and an arbitrary unregistered `.sqlite3` name, while the old one matches none of them.
- **New test proven genuinely positive-catch, by counterfactual:** the reviewer monkeypatched the live module's regex back to the `388f711` version and re-ran the shipped test's exact logic — it fails against the old regex (as a real positive-catch test must), unlike `388f711`'s test, which the first re-review proved gives identical output whether its fix is present or not.
- **Verified against the real production file, not just a synthetic fixture:** the reviewer ran the scanner directly against `core/objection.py`'s actual source and confirmed all four of `ObjectionLog`'s persistent-file literals (`objections.sqlite3`, `objection_state.sqlite3`, `objections.checkpoint`, `objections.checkpoint.lock`) are now extracted — directly closing the original Finding #1's exact complaint against the real target, not a proxy.
- **No regression in the three pre-existing branches** (byte-for-byte unchanged in the diff; full `test_protected_state_registry.py` suite — 10/10 — and the whole-repo `test_no_undeclared_persistent_state_literals_in_repo` scan both pass, no new false positives).
- **Adversarial matching checks** (embedded paths, trailing junk after the extension, cross-literal concatenation, combined-suffix strings, multiple literals in one file) all behaved correctly — no overmatch, no double-count, no truncation.
- **Scope confirmed minimal:** `git show 0f6510c --stat` — exactly the two intended files; `KNOWN_FILENAMES` itself untouched in this diff (already correct since `388f711`).
- **Full suite run twice** (normal invocation): second run reproduced the exact claimed baseline, 5 failed / 1225 passed / 2 skipped / 5 deselected — the same 5 pre-existing, unrelated failures. First run additionally showed one extra failure, `tests/test_a3_bounded_execution.py::test_randomized_temp_name_polling_race_has_no_destructive_or_torn_result` — re-ran standalone and it passed cleanly (25/25); a timing flake in an unrelated sandbox-hardlink-race test, not a regression from this diff. Noted for the record, not treated as a finding.

### Disposition

Original Finding #1 (from the `8a49167` review) is now fully closed — both sub-parts (the two missing `KNOWN_FILENAMES` entries, fixed in `388f711`; the regex's structural inability to match `.sqlite3` at all, fixed for real in `0f6510c`) verified addressed. **F-001 and F-004 → `FIXED`.**
