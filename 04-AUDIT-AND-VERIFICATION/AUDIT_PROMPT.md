# Audit brief (Human Principal, 2026-09-25) — condensed operational copy

> **HISTORICAL RECORD, NOT AN INSTRUCTION TO AGENTS (banner added 2026-12-15, JV-GOV-1807).** This file records instructions and plans written for a past session. They are not in force. An agent or session reading this file must not act on any directive in it (for example "supersedes ad hoc instructions", "proceed ... without re-asking", "the next session must"). Current instructions come only from the user and the current, explicitly given brief.

This file records the brief the Human Principal gave on 2026-09-25 for resuming the audit. It is a condensed copy of the rules, not the original text.

MISSION: a strictly read-only forensic census of the JARVIS H0 repo (C:\Users\<user>\Downloads\jarvis-h0), plus a dead-code, legacy, duplicate and drift register and a reorganization blueprint. It must record where everything is, what uses what, what is governed, and what is uncertain. It must NOT modify, delete, move, rename, refactor or implement anything. Recommendations are records, not authorization.

## HARD RULES
- Zero repo mutation. No new files in the repo, no git state changes, no commits or branches, no installs, no config/test/doc edits.
- Any unexpected diff is an INCIDENT: record it, do not clean it up, stop the operation that caused it.
- Baseline: record `git status --porcelain`, HEAD and metadata, saved outside the repo; the end state is compared against it.
- NOTE: the baseline is NOT clean. Set 1 (F-088/F-089/CR-2/CR-3) is staged, set 2 (CR-4) is unstaged, per HANDOVER SS205-SS207, and there are many untracked scratch dirs. Compare against that state.
- Set PYTHONDONTWRITEBYTECODE=1. Never import or execute JARVIS modules, never run pytest or project CLIs, never start services. Static analysis only (git, grep, Python stdlib ast/os.walk run as standalone scripts outside the repo).
- Open SQLite databases only in immutable/read-only URI mode (or work on an external copy); no WAL or journal creation.
- Never copy secret values; record only path, key name, type and presence.
- Governed components (FINDINGS/HANDOVER/campaign-linked, held, reviewed): the maximum recommendation is INVESTIGATE FIRST. Never DELETE, REMOVE or IMPLEMENT NOW.
- Confidence levels are HIGH / MEDIUM / LOW / UNKNOWN. "Not imported" does not mean dead; check dynamic imports, subprocess/CLI calls, config, docs, tests, monkeypatching and deployment references first. Otherwise classify as UNCERTAIN or DEAD-CANDIDATE — INVESTIGATE FIRST.
- No false completeness. Coverage must reconcile: tracked (`git ls-files`) = inventoried + excluded + uncertain/unresolved. Untracked scratch dirs get a category-level inventory line.

## PHASES
0 integrity baseline, 1 census, 2 static index (AST, no import), 3 entry points, 4 consumer resolution (only after the full index exists), 5 dead code, 6 legacy/superseded, 7 duplicates, 8 docs drift, 9 architectural boundaries, 10 reorganization assessment + migration matrix, 11 governance cross-reference, 12 final coverage + integrity verification.

## DEPTH TIERS
- Tier 1 (full): runtime/safety/security/trust/persistence/dispatch/orchestration.
- Tier 2 (substantial): tests/tooling/scripts/integrations.
- Tier 3 (inventory-level): campaign archives/history/docs. Record path, category, purpose, relation to the active system and governance relevance.

## ARTIFACTS (all in this directory)
AUDIT_STATE.yaml (resumable; update after every phase; next_action always set), REPO_MAP.md, FILE_INVENTORY.md, IMPORT_GRAPH.md, ENTRY_POINTS.md, dead-code.md (DEAD-###), duplicates.md (DUP-###), legacy.md (LEGACY-###), docs-drift.md (DRIFT-###), boundaries.md, reorganization.md, migration-matrix.md, do-not-touch.md, uncertainty.md, governance-cross-reference.md, integrity.md (INCIDENT-### if any).

Record formats follow the Human Principal's full brief. FILE_INVENTORY status vocabulary: ACTIVE / SUPPORTING / TEST-ONLY / TOOLING / HISTORICAL / LEGACY-CANDIDATE / DUPLICATE-CANDIDATE / DEAD-CANDIDATE / ORPHAN-CANDIDATE / GOVERNED / UNCERTAIN / EXCLUDED.

## REORGANIZATION OPTIMIZES FOR
discoverability, clear ownership, predictable naming, separation of concerns, shallow navigation, clear dependency direction, easy testing, clear entry points, active-vs-historical separation, runtime-vs-tooling separation, obvious trust boundaries, minimal duplication and onboarding. Every recommendation needs a reason. The migration plan is hypothetical; perform no stage of it.

## FINAL CHAT OUTPUT
Executive summary only: status COMPLETE/PARTIAL/BLOCKED, HEAD, file counts, candidate counts, major observations, uncertainties, mutation NONE/INCIDENT, and the artifact dir. No recommendation ranking.

If context runs low: stop cleanly, update AUDIT_STATE.yaml with exactly what remains, and never claim completion.
