# G6 — proposed corrections to the `/route` skill text (draft, not applied)

**Status:** proposal only. `C:\Users\DELL\.claude\skills\route\SKILL.md` has **not** been changed. Whether to apply this, edit it, or drop it is Aditya's decision (decision-list row G6).
**Checked against:** master `87aaf21`, `01-CORE-ENGINE/core/route_entrypoint.py`, `01-CORE-ENGINE/core/f108_supervision.py`. Written by Claude on 2026-11-28.

## 1. Where the skill contradicts the code

| # | Skill says | Code at 87aaf21 | Evidence |
|---|---|---|---|
| 1 | Approval = `{"approved", "note", "step_id"}` (§4 sub-step 1) | `FixedApprover` also requires `mission_id` and `content_digest = approval_digest(mission_id, index, step)`, computed **before** asking the human. A missing or mismatched digest is refused (fail-closed). `principal` is passed through. | `route_entrypoint.py:76-85` (payload docstring), `:209-220` (`approval_digest`), `:284-293` (checks), `:519-521` (construction) |
| 2 | `route_entrypoint` "always constructs `MissionRunner` with `health_check=None`", so recovery steps are refused | Superseded by A4. It always passes a real `SystemctlHealthCheck` and a `RecoveryExecutor` as `recovery_dispatcher`. `service`-bearing steps are routed to it unconditionally (CR-3/F-074). | `route_entrypoint.py:48-67`, `:533-534` |
| 3 | "The only concrete Dispatcher is `CodexCliDispatcher`"; "every step is dispatched to Codex CLI" | Ordinary steps go to `CodexCliDispatcher`; `service`-bearing steps go to `RecoveryExecutor` (closed `{start, stop, restart}` vocabulary). | `route_entrypoint.py:55-66` |
| 4 | Exit codes 0, 2, 3, 4, 5 only | Also **6** `ClaimReconciled`, **7** `RecordRecoveryRetryExhausted`, **8** `RecoveryAuthorizerUnavailable`, **9** `uncertain` (F-108 supervision: the step's outcome is unknown). Exit 3 also covers a forbidden executable key in the payload (`codex_bin` / `systemctl_bin`). A `legacy_exception` result returns its own `cli_exit`. | `route_entrypoint.py:117-137`, `:592-595`, `:602-660`; `f108_supervision.py:165` |
| 5 | Payload has `mission_id, index, total_steps, step, approval, dispatcher` | Also an optional `recovery` object (`timeout_seconds`, `health_check_timeout_seconds`). `codex_bin` and `systemctl_bin` are forbidden; executables come from `Runtime`. | `route_entrypoint.py:86-96` |
| 6 | Dispatcher `model` is always `"gpt-6-sol"` | The code accepts any `model` string. Your 2026-11-27 rule says all Codex calls use `gpt-6.2-sol`. **Needs your choice**: does that rule cover `/route`'s product dispatcher too? | memory rule 2026-11-27; `route_entrypoint.py:86-91` |

## 2. Proposed replacement text

### 2a. "Milestone-1 scope" — replace the first two bullets with:

> - **Recovery-type steps (a `service` field).** Since A4, `core/route_entrypoint.py` passes a real `SystemctlHealthCheck` and routes every `service`-bearing step to `RecoveryExecutor` (closed `{start, stop, restart}` vocabulary); `MissionRunner` enforces that routing (CR-3/F-074). Recovery steps also need a recent reconciliation-sweep heartbeat and can end with exit codes 6–8 (see §4). **[OWNER CHOICE: either "This skill still does not plan recovery steps — if a plan needs one, say so and stop." or "Recovery steps may be planned; handle exits 6–8 as below."]**
> - **Dispatchers.** Ordinary steps go to `CodexCliDispatcher` (`core/codex_cli_dispatcher.py`), which runs the real `codex exec` CLI. It has a disclosed, owner-accepted residual property: the `codex exec` child process can write anywhere its OS permissions allow, whatever the step declared in `write_paths`. `ScopeGuard` validates the declaration, not the subprocess's real filesystem access. **Never describe a step as "sandboxed" or "contained" on the strength of this dispatcher alone.**

### 2b. §0.4 model — replace the `model` sentence with:

> `model` (**[OWNER CHOICE: `"gpt-6.2-sol"` per the 2026-11-27 Codex rule, or keep `"gpt-6-sol"`]**; never omit it).

### 2c. §4 sub-step 1 — replace the approval paragraph with:

> **Before** asking the human, compute `content_digest = core.route_entrypoint.approval_digest(mission_id, index, step)` over the exact step object you will send. Show the human that exact step (`action`, `args`, `description`). Then build
> `approval = {"approved": <bool>, "note": "<why>", "principal": "<who answered>", "step_id": <core.mission_runner.step_id_for(step, index)>, "content_digest": <digest computed above>}`.
> `FixedApprover` refuses (fail-closed) if `step_id` doesn't match the dispatched step, or if `content_digest` is missing or doesn't equal the digest of `(mission_id, index, step)` actually dispatched. If the step changes after the human answered, ask again. Never reuse an `approval` object across invocations. The digest binds content; it is not a signature, and real consent is still this skill's job.

### 2d. §4 sub-step 2 — add to the payload:

> `"recovery": {"timeout_seconds": <n>, "health_check_timeout_seconds": <n>} | null` — only for `service`-bearing steps. Never put `codex_bin` or `systemctl_bin` in the payload (exit 3).

### 2e. §4 sub-step 4 — add after exit 5:

> - **exit 3 (also)** — the payload named a forbidden executable key (`codex_bin` / `systemctl_bin`). An orchestration bug; remove it.
> - **exit 6** — `ClaimReconciled`: the reconciliation sweep resolved this recovery claim, possibly **after** the real action ran. Stop and report; do not retry.
> - **exit 7** — `RecordRecoveryRetryExhausted`: the recovery action may already have run; only its blast-radius accounting is uncertain. Stop and report; do not retry.
> - **exit 8** — `RecoveryAuthorizerUnavailable`: refused before dispatch (nothing ran). Report it; an operator must fix the state store.
> - **exit 9** — `uncertain`: the supervised step's outcome is unknown (F-108). Treat it like `escalated`: stop and ask a human; never re-run silently.
> - **any other nonzero** (a `legacy_exception` passthrough) — stop and report the JSON verbatim.

### 2f. "Absolute prohibitions" — replace the recovery bullet with:

> - **[If 2a's first choice:]** Never plan or dispatch a `service`-bearing step; report that it is out of scope and stop. **[If the second choice:]** Never retry a recovery step that ended with exit 6, 7 or 9 without a human decision.

## 3. Not covered here
- Whether §2 "Fable 5 produces a structured plan" and §5 reviews still match how you want to use `/route`. That's a scope question, not a code contradiction.
- DEC-42 / WP-12a (an older `/route` fix item, decision-list row I8) is likely the same issue as G6. See the I8 moot-check note.
