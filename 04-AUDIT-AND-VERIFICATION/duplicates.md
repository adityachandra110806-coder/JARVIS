# Duplicates and overlap register

**Baseline:** HEAD `3433984`. Every "direction" below is advisory. Nothing is authorized.

**Method:**
- Found function names defined in two or more source modules, then compared their AST bodies with docstrings stripped (`tools/dupes.py`).
- Grepped for recurring infrastructure patterns.
- Compared the root-level status documents by purpose.

---

## DUP-001 -- `payload_hash()` duplicated byte-for-byte (HIGH)

| Field | Detail |
|---|---|
| Component A | `core/decision_ledger.py:96` `payload_hash(payload)` |
| Component B | `core/idempotency.py:92` `payload_hash(payload)` |
| Overlap | AST-identical bodies: `sha256(json.dumps(payload, sort_keys=True, default=str))[:32]` |
| Functional differences | None today |
| Consumers | Decision-ledger keys (A0 / A2 / A5 pipeline); idempotency-ledger keys (MissionRunner GATE 6/7, production) |
| Risk of consolidation | **HIGH, despite identical code.** Both hashes are persisted as primary-key material in durable SQLite stores. If one copy changes, existing ledgers stop matching. The duplication also isolates the two stores' key formats from each other, which may be intentional. |
| Suggested future direction | Leave the code alone, or consolidate only behind a frozen, versioned "canonical payload hash" contract with a test that pins known digests. Council decision first: A0 is governed, and `core/idempotency.py` sits on the production path. |
| Confidence | HIGH for the duplication; UNKNOWN whether it is intentional |

## DUP-002 -- SQLite open / WAL / retry sequence repeated in 7 modules (HIGH)

| Field | Detail |
|---|---|
| Components | `core/safety.py:100`, `core/audit_log.py:175`, `core/decision_ledger.py:123-134`, `core/idempotency.py:183`, `core/campaign_state.py:119`, `core/objection.py:179`, `infrastructure/guards.py:88`. `core/autonomy.py:110` uses the same `connect(..., isolation_level=None, timeout=30.0)` without WAL. |
| Overlap | Each module opens its own connection with `isolation_level=None, timeout=30.0`, `PRAGMA journal_mode=WAL` and schema bootstrap. Several also carry their own "retry on WAL mode-switch race" loop (for example `DecisionLedger._connect_with_retry`, `AuditLog._connect_with_retry`), each with its own comments about measured contention. |
| Functional differences | Retry counts, backoff, and whether a failure fails closed (KillSwitch/AutonomyDial mark themselves `_broken`) differ per site, deliberately. |
| Consumers | All five H0 gates, the A0 ledger, and the A4 guards |
| Risk of consolidation | **HIGH.** `core/safety.py`, `core/autonomy.py` and `core/audit_log.py` are in `FORBIDDEN_RELATIVE` and root-owned in production. Every site's failure semantics are safety-relevant, and a shared helper would become a new protected dependency, the same caution Council raised for CR-4. |
| Suggested future direction | A future CR could extract one audited `open_durable_sqlite()` primitive under `security/` or a new protected `core/storage/`, keeping each site's own fail-closed policy. That is the same pattern CR-4 used for path containment. INVESTIGATE FIRST. |
| Confidence | HIGH |

## DUP-003 -- `_is_ancestor()` in both dispatchers: same purpose, opposite argument naming (MEDIUM)

| Field | Detail |
|---|---|
| Component A | `capabilities/local_dispatcher.py:257` `_is_ancestor(candidate, other)` → `is_within(other, candidate, strict=True)` |
| Component B | `core/codex_cli_dispatcher.py:277` `_is_ancestor(maybe_ancestor, maybe_descendant)` → `is_within(maybe_descendant, maybe_ancestor, strict=True)` |
| Overlap | Since `e8b24df` (CR-4), both are thin wrappers over the same primitive. The constructor guard around each is also duplicated nearly line for line (`same_path(...) or _is_ancestor(...)` followed by `ValueError`). |
| Functional differences | None. Parameter names differ (`candidate` / `other` versus `maybe_ancestor` / `maybe_descendant`), which is a readability hazard. |
| Consumers | Each dispatcher's `__post_init__`; `tests/test_codex_cli_dispatcher.py` imports B directly |
| Risk of consolidation | LOW to MEDIUM. The code is small, but it is safety-relevant containment code in two subsystems (H0 and capabilities). |
| Suggested future direction | A shared `path_containment.workdir_must_not_contain(app_root, workdir)` exclusion helper. |
| Confidence | HIGH |

## DUP-004 -- `resource_key_for()` defined 3 times with different namespaces (LOW, naming only)

- **Locations:** `core/campaign_registration.py:111` (`campaign:{id}`), `core/coordinator.py:88` (`a5-coordinator-occupancy:{id}`), `core/eligibility_streak.py:81` (`a5-eligibility-streak:{id}`).
- **What it is:** a naming collision, not duplicated logic. Each produces a distinct `CampaignStateStore` key namespace.
- **Risk:** confusion when grepping, and a possible mis-import.
- **Direction:** future renaming (for example `occupancy_key_for`, `streak_key_for`) under A5 governance.
- **Confidence:** HIGH.

## DUP-005 -- `_excerpt()` twice with different truncation semantics (LOW)

- **Locations:** `capabilities/local_dispatcher.py:212` appends `...<truncated>`; `core/codex_cli_dispatcher.py:272` hard-truncates.
- **Bearing on logs:** both bound what reaches the audit log, so the difference changes how audit rows look.
- **Direction:** unify only if audit-row consumers agree.
- **Confidence:** HIGH.

## DUP-006 -- Input-validation helpers scattered (LOW)

- **Locations:** `core/mission_runner.py:444-449` (`_is_int`, `_is_nonempty_str`) and `capabilities/scheduling.py:60-74` (`_require_str`, `_require_bounded_nonempty_str`). Similar inline `isinstance(x, str) and x` checks recur across the capability modules.
- **Direction:** a small validation utility module for the capabilities layer only. Leave the kernel's own validators local, since `mission_runner` is protected.
- **Confidence:** MEDIUM. Not exhaustively enumerated.

## DUP-007 -- Two parallel "worker dispatchers" with overlapping construction contracts (MEDIUM, architectural)

- **Components:** `core/codex_cli_dispatcher.py` `CodexCliDispatcher` (H0 and production `/route`) and `capabilities/local_dispatcher.py` `LocalDispatcher` (product demo path).
- **What they share:** a frozen dataclass, a `workdir`/`app_root` exclusion guard, a timeout, `_excerpt` bounding, and the same `Dispatcher` call protocol.
- **Differences:** `LocalDispatcher` dispatches many actions (files, memory, PDF, research, scheduling, `run_python`); `CodexCliDispatcher` shells out to one CLI.
- **Direction:** an explicit shared "dispatcher base contract" document or protocol in `core/`. Code sharing is optional.
- **Confidence:** HIGH.

## DUP-008 -- Overlapping status and tracking documents (HIGH, documentation)

| Purpose | Overlapping documents |
|---|---|
| "Current state" trackers | `HANDOVER.md` (authoritative, append-only, 1.4 MB), `REMEDIATION_STATE.md`, `REVIEW_INDEX.md`, `GOVERNANCE_MAP.md`, `NOT_DONE_YET.md` (superseded, per CLAUDE.md), `CAMPAIGN_STATE_2026-08-22.md` |
| Session handoffs | `SESSION_HANDOFF_2026-08-21.md`, `SESSION_HANDOFF_2026-08-22.md`, and the HANDOVER SS-sections |
| Campaign reports | `CAMPAIGN_REPORT_2026-08-21.md`, `CAMPAIGN_REPORT_SESSION_2026-08-22.md`, `CAMPAIGN_CLOSURE_2026-08-22.md`, `TRUTH_FIRST_CAMPAIGN_REPORT_2026-08-23.md`, `TRANCHE_1_REPORT.md`, `P6_INTEGRATED_ACCEPTANCE_REPORT.md` |
| Verification | `VERIFICATION.md`, `VERIFICATION_2.md` |
| Two campaign trees | `.campaign/` (audit / decisions / evidence) and `campaigns/` (14 named campaigns) |

- **Risk:** readers can't tell which document is current. Memory already records one known stale fact: `REMEDIATION_STATE.md` lines 180-181.
- **Direction:** see `reorganization.md` §C (move to `docs/history/`, with one current-state index). This is governance material, so INVESTIGATE FIRST.
- **Confidence:** HIGH.

## Resolved during this campaign (recorded for completeness)

**DUP-R1:** the four independent path-containment implementations (F-075) were consolidated into `security/path_containment.py` in `e8b24df`.
