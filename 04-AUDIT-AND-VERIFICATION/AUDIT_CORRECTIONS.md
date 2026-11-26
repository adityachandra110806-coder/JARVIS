# Audit corrections (Council ruling, 2026-09-25 ~23:20 IST)

**Source:** a genuine Council session (`codex:codex-rescue --model gpt-6-astra`, read-only; job `task-muh950cq-qmxuw2`, Codex session `01a0d9ac-8a14-7361-9b41-66469e72d7dd`). The ruling is saved verbatim as `COUNCIL_RULING_audit_followups.md`.

**How to read this file:** Council **accepted the audit as a qualified static census and triage record, not as exhaustive proof of absence or blanket cleanup authority.** Per Council, the completed artifacts are *not* rewritten. Each correction below supersedes the named statement.

| # | Artifact / statement | Correction |
|---|---|---|
| C-1 | `docs-drift.md` DRIFT-004 ("`FORBIDDEN_RELATIVE` protects 22 entries") | It has **19 entries**. The audit's regex also counted quoted text inside comments in the list's source span. The substance stands: 4 existing protected files are missing from the runbook, `tools/registry.py` is stale, and the directory `chown` is not recursive. This shows deficient deployment *instructions*, not the ownership state of any actual host. |
| C-2 | `dead-code.md` §1 ("the zero counts below are real results, not blind spots") | Overstated. Passing seeded examples shows the detectors work, not that they are complete. For example, the loaded-name set is module-wide, and the shadowing check covers module and class bodies, not every function scope. Read every zero as **"no matches under these detectors."** |
| C-3 | DRIFT-001 / LEGACY-006 ("4 test files") | It is **four passages in three test files**: `test_a4_recovery_integration.py:97`, `test_continuous_cycle.py:853,1069`, `test_route_entrypoint.py:352`. `core/route_entrypoint.py:54`'s "formerly" wording is accurate history and should remain. |
| C-4 | `duplicates.md` DUP-003 ("opposite argument naming") | Misleading. Both wrappers take the ancestor first and the descendant second; only the parameter *names* differ. |
| C-5 | `dead-code.md` §5 unused test imports ("Risk: none at runtime") | Too absolute. Removing an import can change import-time side effects (for example DEAD-T02, a function-local import). |
| C-6 | `duplicates.md` DUP-001 risk wording | The risk comes from **changing the digest semantics**. Extracting an identical implementation does not by itself break key compatibility. Whether the duplication is intentional isolation remains unverified. |
| C-7 | `reorganization.md` / `migration-matrix.md` ("Stage I moves no Python module"; campaigns row "tests affected: none") | **Wrong.** `campaigns/` contains executable repro scripts, several of which locate the repo via `Path(__file__).resolve().parents[2]`, plus the polkit `.cjs` test. Stage I must be split into five parts: documentation navigation, historical-record relocation, operational artifacts, test-discovery configuration, and executable campaign assets. |
| C-8 | `reorganization.md` Stage II row label "6 MMI capability modules (DEAD-002)" | It should say **DEAD-005**. |
| C-9 | `governance-cross-reference.md` GX-001 ("64 sections SS148-SS211, 4,864 lines"; "no off-machine copy") | These counts describe the pre-SS212 snapshot. After SS212, HANDOVER differs by **4,937 added lines across 65 sections (SS148-SS212)**. Zero configured remotes does **not** prove there is no external backup. |
| C-10 | `dead-code.md` DEAD-002 ("the chain itself is intact") | This supports "obsolete helper" only. It is **not** an independent certification that any deployed chain is intact. |
| C-11 | `integrity.md` | Council confirmed that the saved baseline and final status files match. It could not independently re-certify every historical zero-mutation assertion because of permission warnings on present-day enumeration. That is a visibility limitation, not evidence of mutation. |
| C-12 | LEGACY-003, DRIFT-008 | These remain memory-derived and unverified, and authorize nothing. |

## Council-authorized follow-ups (ruling item 2, in priority order)

Each one goes through the full workflow: Worker, then Director verification, then Independent Review, then Council, then commit.

1. **DRIFT-004 + LEGACY-005:** correct the runbook in place. **Full review.** No host changes and no generator.
2. **CR-1 / F-060 Option B:** docstring only. Documentary review and executable-equivalence verification.
3. **DRIFT-001:** fix the four test passages (comments only).
4. **DRIFT-002 / DRIFT-005:** CLAUDE.md corrections. Documentary review, and no policy expansion.
5. **`pytest.ini` `testpaths`.** Full review, with a collection-equivalence inventory.
6. **DEAD-T01..T12:** remove unused test imports. Check side effects and whether T08/T09 reflect lost assertions.
7. **DEAD-001:** remove `DeploymentError` only, after a refreshed consumer search.

**Held:**
- DEAD-002 `_tip`: investigation only; bring back an exact deletion proposal.
- DUP-003/DUP-004 renames: investigation only.
- Stage I/II: planning only.
- GX-001 tracking, the HANDOVER commit, and any backup or remote: **Human Principal decisions.**

## Director-found corrections (after the Council ruling; not Council's)

| # | Artifact / statement | Correction |
|---|---|---|
| C-13 | `docs-drift.md` DRIFT-003 ("the runbook does not say so at that step") | Inaccurate. `HARDWARE_RUNBOOK.md` stage 9 does say, straight after the unit file: "Replace `-m main` with your repo's actual entry point." DRIFT-003 reduces to a LOW note: the runbook flags the placeholder but does not say where the real entry point comes from (the Phase 4 build). |
| C-14 | `governance-cross-reference.md` / SS214 candidate finding (app-root ownership) | Must be read with the systemd mitigation. `jarvis.service` and the sweep unit set `ProtectSystem=strict` with narrow `ReadWritePaths`, so the confined daemon cannot write `/srv/jarvis/app`. The residual exposure is `jarvis`-user processes outside those units (`sudo -u jarvis` pip, preflight/test and backup steps in the runbook). See `followups/prep/CR-5-draft-app-root-ownership.md`. |
