# VERIFY-FIXES-P7 (builder B, branch build/p7-fix, UNVERIFIED on Linux)

Status per item. "done" = implemented and covered by hermetic tests on Windows. Nothing here was run
on Linux or against real services; the real-resource checks stay open (see end).

| # | Item | Status | Where |
|---|---|---|---|
| 1 | Daemon `--no-strict` fail-closed | done | `__main__.py`, `api/server.py`, `tools/dispatcher.py` |
| 2 | `app_write_files` tier 2 + path containment | done (symlink tests SKIP on this Windows host; must run on Linux) | `tier3/build/tools.py`, `tier3/build/agents.py` |
| 3 | `code_run` / `app_test` best-effort isolation | done (best-effort only, not a full sandbox) | `tools/_common.py`, `tools/code.py`, `tools/app_builder.py` |
| 4 | API inside the daemon + per-gate recording | done (gate attribution is derived from MissionRunner status + stable reason prefixes, see below) | `api/server.py`, `__main__.py`, `mission/gates.py`, `mission/engine.py` |
| 5 | App <-> API contract | done (npm build passed, UI not run against a live server) | `apps/contract/api-contract.json`, `api/server.py`, `apps/desktop/src/*` |
| 6 | Ops modules configured at startup; RoleLLM adapter | done (no real provider or email/provisioner exists; none invented) | `ops_wiring.py`, `tier3/build/llm.py`, `planner/providers.py` |

## DECISIONS FOR ADITYA -- please confirm

1. **`--no-strict` removed entirely.** `python -m jarvis_platform daemon|once --no-strict` now exits 64
   ("refused"); any unknown flag is refused; `build_daemon()` / `build_production_daemon()` no longer take
   `strict_preflight`; the API entry no longer reads the flag. `JarvisDaemon(strict_preflight=...)` still
   exists as a constructor parameter for unit tests only; no CLI path can set it false. Alternative if you
   want a bypass: an operator flag plus an audit row (not built). Default chosen = remove.
2. **`app_write_files` is now tier 2** (was 1; `EngineeringAgent.tier` raised 1 -> 2). Effect: under
   autonomy levels that do not admit tier 2 unattended the build pipeline's write step is blocked, like
   `terminal_exec`/`project_run`. Containment: one configured root (`configure()`, else `JARVIS_WORKSPACE`,
   else a temp dir); a step-supplied `workspace` may only narrow inside that root; traversal, absolute paths,
   symlinked app dir / subdir / target file are refused via `security.path_containment`
   (`resolve` + `is_within`; kernel file imported, not edited).

## Item notes and honest limits

- **Item 3**: separate scratch dir (also HOME/TMP), minimal env (no inherited secrets), proxy vars pointed at a
  dead local port, `python -I`, timeout, 8000-char output caps, and POSIX rlimits (CPU 20s, 512 MiB address
  space, 8 MiB file size, 32 procs, 64 fds, setsid). `app_test` now runs on a COPY of the app dir.
  Limits: sockets are NOT blocked, other files readable by the daemon user are readable, Windows has no resource
  limits, the output pipe itself is not capped. Docstrings say "not a full sandbox". Tier 3 approval stays the control.
- **Item 4**: `python -m jarvis_platform daemon --api` serves the API from a thread in the daemon process
  (same bus, state, queue, engine). `python -m jarvis_platform api` still exists (separate process, does not see
  daemon events) and is documented as such. MissionRunner returns only status+reason, not a per-gate trace, so
  per-gate results are recorded at run time in `mission_steps.gates_json` by `mission/gates.py`: dispatched/skipped/
  failed = all gates pass; denied/blocked/escalated = one gate deny identified by the runner's own reason prefixes
  (pinned by tests, incl. a check that the prefixes still occur in `core/mission_runner.py`), earlier gates pass,
  later `not_reached`; an unrecognised reason is attributed to `audit` and labelled "inferred". A kill-switch halt
  mid-mission now logs a blocked step with killswitch=deny. The engine now publishes `gate.result` events (nothing
  published `gate.*` before, so the UI's live gate badges never fired). Fixed on the way: `/api/state` read
  non-existent `queue_counts/queue_head` keys; `current_mission` now carries `mission_id`; the API reads each
  POST body once up front (an unread body on a refused request made the Windows client see a connection abort,
  an intermittent failure in `test_approvals_409_without_broker`).
- **Item 5 contract**: server is the source of truth for list shapes (`{missions}`, `{rows}`, `{approvals, broker}`,
  `{items}`); SSE frames are `{id, type, source, ts, correlation_id, data:{...}}` (was `payload`; the client now
  reads `data`). Gate result enum gained `not_reached`; gate order is killswitch, autonomy, scope, recovery, audit.
  Validation: `tests/platform/api/test_api_contract_p7.py` validates real server responses + SSE frames against the
  JSON file and checks `api.ts` names the same fields/enums. The TypeScript types are hand-written, not generated.
  `npm run build` (tsc + vite) passed using a junction to an existing node_modules (no install); the junction was removed.
- **Item 6**: `configure_ops()` wires learning, communication (no email backend), infrastructure (services only from
  `JARVIS_OPS_SYSTEMD` / `JARVIS_OPS_DOCKER`, default none; no provisioner) and CTO report at `build_daemon()`.
  `ProviderRoleLLM(provider)` adapts providers exposing raw `complete(system, user)` (Claude, Ollama gained it;
  Fake does not and is refused) to the build `RoleLLM`; output is still validated by `tier3/build/spec.py`.
  Not run against a real provider (no key / Ollama here).
- `app_scaffold` / `app_test` / `app_run` / `deploy_local` still honour a step-supplied `workspace` argument
  (only `app_write_files` was in scope). Worth a follow-up.

## Test evidence (Windows host)
`python -m pytest -q tests/platform -p no:cacheprovider` : see the final report for counts. Skips: 3 symlink-creation
tests (need Linux or a privileged Windows user), 1 POSIX-rlimit test, plus pre-existing skips (AF_UNIX, yaml, anthropic, openpyxl).
New tests: `test_api_contract_p7.py`, `test_build_tools_p7.py`, `test_wiring_p7.py`. Updated: `test_api_p6.py` (SSE key
`payload` -> `data`), `test_build_pipeline_p5.py` (pins the workspace root).

## Still open (cannot be verified here)
Linux run of the symlink/rlimit tests; real Claude/Ollama role output; live desktop UI against the in-daemon API;
Tauri compile; broker-backed approvals.