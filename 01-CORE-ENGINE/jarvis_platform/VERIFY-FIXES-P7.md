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
- ~~`app_scaffold` / `app_test` / `app_run` / `deploy_local` still honour a step-supplied `workspace` argument~~
  Fixed in item 7 below.

## Test evidence (Windows host)
`python -m pytest -q tests/platform -p no:cacheprovider` : see the final report for counts. Skips: 3 symlink-creation
tests (need Linux or a privileged Windows user), 1 POSIX-rlimit test, plus pre-existing skips (AF_UNIX, yaml, anthropic, openpyxl).
New tests: `test_api_contract_p7.py`, `test_build_tools_p7.py`, `test_wiring_p7.py`. Updated: `test_api_p6.py` (SSE key
`payload` -> `data`), `test_build_pipeline_p5.py` (pins the workspace root).

## Still open (cannot be verified here)
Linux run of the symlink/rlimit tests; real Claude/Ollama role output; live desktop UI against the in-daemon API;
Tauri compile; broker-backed approvals.
## 7. Containment for ALL path-taking tools (owner decision Aditya 2026-12-09) -- done, UNVERIFIED on Linux

Decision: file/app tools are confined to ONE configured workspace folder; symlink and traversal attempts are refused.

- One shared root + helper in `tools/_common.py`: `configure_workspace_root()` (else `JARVIS_WORKSPACE`, else a
  temp default), `workspace_root()`, `contained(root, path)` (kernel `security.path_containment.resolve` +
  `is_within`, imported not edited), `workspace(params)` (a step `workspace` may only name a dir INSIDE the root),
  `confine()` (now path_containment-based and re-checked against the root), `check_tree()` (refuses a tree with any
  entry resolving outside the root, used before copytree/scp/serve/scaffold writes). `tier3/build/tools.configure()`
  now sets this same root, so `app_write_files` and every other tool share one root.
- Tools fixed: `app_scaffold`, `app_test`, `app_run` (workspace + app dir contained, tree symlink check);
  `deploy_local` (source AND `dest_dir` must lie inside the root -- previously dest was unconfined "by design");
  `deploy_ssh` (source contained, tree check since scp follows links); `doc_pdf`/`doc_pptx`/`doc_xlsx`;
  `terminal_read`/`exec`/`admin` (cwd contained; path-like argv arguments and `--opt=value` values resolving outside
  the root refused); `vision.describe_image`/`describe_video` (`path` was unconfined -- any readable file could be sent
  to the vision API); `security_scan` (coordinator add-on): authorized roots come from `security.configure()` or
  `JARVIS_SECURITY_AUTHORIZED` ONLY; a step-supplied `authorized_roots` is refused (even a narrowing one); `path` must
  resolve inside a configured root; a scanned tree containing an escaping link is refused.
- Not path params (checked, unchanged): `whatsapp.probe(screenshot_path)` is not a registered tool; `CtoReport.scanner_output`
  and the scheduling/sync DB paths are constructor config, not step params; tier3 agents only forward `workspace` /
  `deploy_dest`, which the tools now enforce.
- Tests: new `tests/platform/tools1/test_containment_all_p7.py` (27 tests, 25 ran + 2 skipped here: outside / traversal / symlink / in-root per tool,
  plus security_scan step-roots refusal); new `tests/platform/tools1/conftest.py` pins the root to tmp_path; updated
  `test_tools1_p4.py::test_security_authorized_only` (roots via configure) and `test_tools2_p4.py::test_vision` (root pinned).
  Directory-escape cases use a symlink, or an NTFS junction where symlinks are not permitted, so they RAN on this Windows
  host; the 2 file-symlink cases (planted `app.py`, leak file inside the app tree) SKIP here and must run on Linux.
- `python -m pytest -q tests/platform -p no:cacheprovider --basetemp=D:\jarvis-work\build\p7fix2-tmp` (Windows):
  323 passed, 12 skipped, 2 deselected.
- Honest limits: terminal argv checking is best-effort (a path inside a short-option cluster like `-o/x`, or a program
  that reads paths from config/stdin, is not detected; `git`/`pip` may still touch their own global config); containment
  is a check-then-use (a race that swaps a directory for a link between the check and the write is not prevented --
  OS ownership of the workspace remains the real boundary); `code_run`/`code_fix_loop` take source, not paths, and are
  unchanged (best-effort isolation, item 3).