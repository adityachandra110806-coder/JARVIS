# REVIEW_INDEX.md

Independent-review ledger for the JARVIS Remediation Campaign, per Campaign Order §20.

| Cluster | Commit | Implementer | Impl. model | Reviewer | Reviewer model | Date | Scope | Verdict | Independence |
|---|---|---|---|---|---|---|---|---|---|
| T1-C | `fbb55bb` | Claude (Director, direct) | Claude Sonnet 5 | Fablefy | Fable 5.1 | 2026-09-10 | F-007 KillSwitch fail-closed fix | **PASS** | `ROLE_SEPARATION = INDEPENDENT` |
| T1-B | `8a49167` | Claude (Director, direct) | Claude Sonnet 5 | Fablefy | Fable 5.1 | 2026-09-10 | F-001/F-003/F-004/F-005 protected-state inventory | **PASS with findings** — F-005/F-003 clean; F-001/F-004 need rework (5 findings, see G1) | `ROLE_SEPARATION = INDEPENDENT` |
| T1-B-fix | pending | Codex (Worker, via `/route`) | pending | Fablefy | Fable 5.1 | pending | Rework: `objections.sqlite3`/`objection_state.sqlite3` coverage, `trust_engine.py`/`permissions.py` staleness disclosure, `product_memory.db` (F-035), `decision_ledger` rationale precision | pending | pending |

Full review write-ups: `campaigns/T1-remediation/G1-review-T1-B.md`, `campaigns/T1-remediation/G1-review-T1-C.md`.

**Note on implementer role (Human Principal correction, 2026-09-10):** T1-A/T1-B/T1-C were implemented directly by Claude (Director) rather than delegated to Codex (Worker), deviating from the campaign order's intended role split. Per the Human Principal's explicit instruction, subsequent clusters and any rework route implementation through Codex via `/route`.

A PASS verdict is evidence, not merge authorization (Council ruling, 2026-09-10) — final acceptance remains Council's call.
