# REVIEW_INDEX.md

Independent-review ledger for the JARVIS Remediation Campaign, per Campaign Order §20.

| Cluster | Commit | Implementer | Impl. model | Reviewer | Reviewer model | Date | Scope | Verdict | Independence |
|---|---|---|---|---|---|---|---|---|---|
| T1-C | `fbb55bb` | Claude (Director, direct) | Claude Sonnet 5 | Fablefy | Fable 5.1 | 2026-09-10 | F-007 KillSwitch fail-closed fix | **PASS** | `ROLE_SEPARATION = INDEPENDENT` |
| T1-B | `8a49167` | Claude (Director, direct) | Claude Sonnet 5 | Fablefy | Fable 5.1 | 2026-09-10 | F-001/F-003/F-004/F-005 protected-state inventory | **PASS with findings** — F-005/F-003 clean; F-001/F-004 need rework (5 findings, see G1) | `ROLE_SEPARATION = INDEPENDENT` |
| T1-B-fix | `388f711` | Codex (Astra, direct `codex exec` — `/route` blocked, see note) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | Rework: `objections.sqlite3`/`objection_state.sqlite3` coverage, `trust_engine.py`/`permissions.py` staleness disclosure | **FAIL** — Finding #2 closed cleanly; Finding #1 (HIGH) not actually fixed, regex still can't match `.sqlite3`, new test is vacuous | `ROLE_SEPARATION = INDEPENDENT` |
| T1-B-fix-2 | `0f6510c` | Codex (Astra, direct `codex exec`) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | Real fix for `.sqlite3`-matching gap in `_PERSISTENT_STATE_LITERAL_RE`, with a genuine positive-catch test | **PASS** — verified via counterfactual against both prior defects, checked against real `core/objection.py` source, adversarial matching checks clean | `ROLE_SEPARATION = INDEPENDENT` |

| T1-D | `03bbbc3` | Codex (Astra, direct `codex exec`) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | F-006 sub-fixes: two `os.path.exists()`-swallow siblings, `ScopeGuard.enforcement_report()` runtime-artifact coverage, `preflight()` message wording | **PASS** — all three sub-fixes verified via live counterfactual against reconstructed pre-fix code; evidence boundary respected | `ROLE_SEPARATION = INDEPENDENT` |

| T1-E | `92ae5de` | Codex (Astra, direct `codex exec`) / Claude (Director, committed) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | CLAUDE.md factual-drift corrections (Tool/Agent Registry, "disagree loudly", mission_runner.py/route_entrypoint.py mention) | **PASS** — all three claims verified against actual source code, scope confirmed minimal, no overclaiming | `ROLE_SEPARATION = INDEPENDENT` |

Full review write-ups: `campaigns/T1-remediation/G1-review-T1-B.md`, `campaigns/T1-remediation/G1-review-T1-C.md`, `campaigns/T1-remediation/G1-review-T1-D.md`, `campaigns/T1-remediation/G1-review-T1-E.md`, `campaigns/T2-remediation/G1-review-T2-F009.md`, `campaigns/T2-remediation/G1-review-T2-F039.md`.

## Tranche 2

| Cluster | Commit | Implementer | Impl. model | Reviewer | Reviewer model | Date | Scope | Verdict | Independence |
|---|---|---|---|---|---|---|---|---|---|
| T2-F009 | `17c5ab4` | Codex (Astra, direct `codex exec`) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | Connection-pinning fix for the DNS-rebinding TOCTOU gap in `capabilities/research.py` | **PASS** — verified via own socket instrumentation, adversarial pin-reuse probe, CPython stdlib source trace, and IPv4-mapped/NAT64 IPv6 edge-case checks; reconstructed pre-fix vulnerability to prove it was real | `ROLE_SEPARATION = INDEPENDENT` |
| T2-F039 | `51671f1` | Codex (Astra, direct `codex exec`) | GPT-6 Astra (OpenAI) | Fablefy | Fable 5.1 | 2026-09-10 | CGNAT/shared-address-space classification fix in `capabilities/research.py`'s `_is_blocked_ip()` | **PASS** — verified structural conservativeness, hand-checked boundary arithmetic, reconstructed the rejected first-draft fix to prove the NAT64 regression tests are real, tested its own addresses including a real-world CGNAT metadata IP | `ROLE_SEPARATION = INDEPENDENT` |
| T2-F014-G0 | `fc353ee` | Claude (Director, direct — investigation/design, not code) | Claude Sonnet 5 | Fablefy | Fable 5.1 | 2026-09-10 | G0 investigation/design for `core/decision_ledger.py` concurrency defects (pre-implementation governance gate) | **PASS** — independently reproduced both concurrency claims twice, wrote its own crash-simulation test to try to break the durability subclaim (held up), verified all cited quotes byte-for-byte accurate | `ROLE_SEPARATION = INDEPENDENT` |

**Note on implementer role (Human Principal correction, 2026-09-10):** T1-A/T1-B/T1-C were implemented directly by Claude (Director) rather than delegated to Codex (Worker), deviating from the campaign order's intended role split. Per the Human Principal's explicit instruction, subsequent clusters and any rework route implementation through Codex. `/route` was attempted for T1-B-fix but hard-blocked on this dev machine's failed `preflight` (kill_switch/scope_guard both genuinely ADVISORY, not OS-enforced — expected on unhardened Windows; CLAUDE.md's target is Ubuntu 24.04 with root-owned governance files) — `/route`'s own rules forbid any "continue anyway" path around a failed preflight. Per the Human Principal's follow-up choice, Codex is now invoked directly (`codex exec -m gpt-6-astra`) as Worker, bypassing `/route`'s MissionRunner-gated orchestration for this campaign until the environment is hardened or another path is chosen.

A PASS verdict is evidence, not merge authorization (Council ruling, 2026-09-10) — final acceptance remains Council's call.
