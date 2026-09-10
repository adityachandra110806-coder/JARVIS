# G1 Review — T1-D (enforcement-report correction, F-006 sub-fixes)

- **Cluster:** T1-D
- **Commit reviewed:** `03bbbc3`
- **Implementing agent:** Codex, Astra (`gpt-6-astra`), via direct `codex exec` invocation (scratch-file prompt)
- **Implementation model/provider:** GPT-6 Astra (OpenAI, via Codex CLI)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), fresh subagent
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT` — reviewer wrote its own monkeypatch probes and reconstructed the pre-commit (`03bbbc3~1`) versions of `core/safety.py`/`security/scope_guard.py` from git history to run live counterfactuals, rather than trusting the commit message or the shipped tests.

## Verdict: **PASS**

All three sub-fixes hold up under adversarial testing, with no overclaiming beyond Council's evidence boundary.

1. **1a (`core/safety.py`, `KillSwitch.enforcement_report()`)** — confirmed correct via the reviewer's own `os.stat`-monkeypatch probe: `PermissionError` and `FileNotFoundError` cases both produce `can_write_db=True` without crashing; `enforced` (which only depends on `can_write_halt_dir`) verified byte-for-byte unaffected. Minor non-blocking observation: the "genuinely absent" vs. "cannot confirm" distinction is documented in a source comment but not surfaced in the returned dict itself — both produce identical `can_write_db: True`. Not a false claim, just a completeness gap noted for a future pass.
2. **1b(a) (`ScopeGuard.enforcement_report()`, unstat-able target)** — confirmed with genuine two-sided proof: new code correctly labels and counts an unverifiable target against `enforced`; the reviewer reconstructed and ran the *old* code live, confirming it would have silently excluded the same target and reported `os_enforced: True`.
3. **1b(b) (`ScopeGuard.enforcement_report()`, runtime-artifact coverage)** — confirmed with genuine two-sided proof: new code catches a writable `forbidden_absolute` target; reconstructed old code confirmed to never check that set at all, reporting `os_enforced: True` with an empty findings list for the same writable target.
4. **1c (`core/bootstrap.py` preflight message)** — confirmed via the repo's own CLI-output test that the new string genuinely prints on a clean pass, and via repo-wide grep that the old "Controls are OS-enforced." string no longer appears anywhere except historical references (`FINDINGS.md`, `HANDOVER.md`, design docs) and a negative test assertion. Exit-code/blockers logic confirmed byte-identical (single-line diff).
5. **Regressions**: targeted run 106 passed/1 skipped; full suite 5 failed (same known pre-existing)/1235 passed/2 skipped/5 deselected — zero unexplained new failures. The two updated pre-existing test assertions were checked directly: both are genuine tightenings (asserting the new, more-complete finding via set-equality) not weakenings.
6. **Scope**: exactly the five intended files touched, no creep.
7. **Evidence boundary respected**: reviewer did not fail this on the overarching "OS enforcement genuinely demonstrated" claim (correctly out of scope on this Windows machine per Council's ruling), and confirmed the diff's own verdict strings are appropriately hedged with no Linux/production claims smuggled in.

## Disposition

F-006's three named sub-defects (1a, 1b, 1c) → `FIXED`. **F-006 itself remains `OPEN`** per Council's 2026-09-10 ruling: the overarching claim that genuine OS enforcement is demonstrated stays `evidence=INCOMPLETE-AUDIT`/`disposition=OPEN` on this Windows dev machine regardless of these code fixes — real Linux root-ownership/permission-denial evidence cannot be produced here (production target is Ubuntu 24.04 per CLAUDE.md).
