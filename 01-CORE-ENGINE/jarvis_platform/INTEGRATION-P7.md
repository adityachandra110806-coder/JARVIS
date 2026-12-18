# INTEGRATION-P7 (integrator pass, branch build/p7 = build/p7-fix + build/p7-sim, Windows host, 2026-12-09)

Status: COMPLETE for the Windows host. Nothing here ran on Linux or against real services. All sim evidence is SIMULATED.

## 1. Merge and conflicts resolved
`git merge origin/build/p7-sim` into build/p7 (= build/p7-fix 96593f3).
- `api/server.py` `/api/state` queue (textual conflict): both sides fixed the non-existent `queue_counts/queue_head`
  keys. Kept the sim version (normalises to `{counts, head}` even when the snapshot's `queue` is partial), which also
  satisfies the fix branch's contract test.
- `__main__.py` (auto-merged): kept the sim fix (one `IdempotencyLedger` per mission: sqlite connections cannot cross
  API handler threads) AND the fix branch's removal of `strict_preflight` from `build_daemon`. Dropped the now-unused
  shared `led`.
- `daemon/daemon.py` (auto-merged): kept the sim `"DONE"` vs `"done"` fix and the fix branch's `set_current(... mission_id)`.
- `tools/batch2/whatsapp.py`: sim's `base_url` parameter (default unchanged) kept.
- Sim harness called `build_daemon(..., strict_preflight=False)`, which no longer exists. See section 2.

## 2. Sim harness without a production bypass (owner decision: no `--no-strict`)
Chosen option: **dependency-injected preflight function, reachable only from in-process sim/test code.**
- `JarvisDaemon` no longer accepts `strict_preflight` at all (a constructor call with it is a `TypeError`); preflight
  is always strict. `strict_preflight` remains as a read-only property that is always `True`.
- New constructor parameter `preflight=` (default: kernel `Runtime.preflight`). `build_daemon()` takes only
  `dispatcher`; the CLI refuses unknown flags; no env var is read. So nothing outside Python code can inject it.
- `sim/harness.py::sim_preflight()` runs the REAL kernel `Runtime.preflight()` and waives ONLY the host-OS blockers
  (`HOST_OS_BLOCKER_PREFIXES`: kill switch advisory, scope guard advisory, executable configuration). Halted,
  audit chain, running as root, workspace nesting/writability still refuse startup. The waiver is disclosed in the
  report's "Not simulable" list.
- Tests: `tests/platform/sim/test_sim_preflight_p7.py` (filtering, real report used, injected blocker refuses the real
  daemon, no CLI/env path); `test_daemon_p3.py` updated (non-strict constructor refused; injected blockers enforced).

## 3. Bugs found and fixed
1. **Sim scenarios broken by item-7 containment** (F09, F13, F19, F25 failed): scenarios deployed outside the
   workspace and passed `authorized_roots` in step args. Updated: deploy targets inside the workspace; scan roots
   from `JARVIS_SECURITY_AUTHORIZED`. Added checks: deploy outside the workspace refused (F13); a plan-supplied
   `authorized_roots` refused (F09). The sim's old open observation about `security_scan` is closed.
2. **API auth bypass with an empty configured token** (`api/server.py`): `hmac.compare_digest("", "")` is True, so
   `ApiContext(token="")` let requests with no token header through (a `None` token gave 500). Now fails closed when
   the configured token is shorter than 32 chars.
3. **`/phone/<other drive>:` static path** raised an unhandled `ValueError` in `os.path.commonpath` on Windows
   (connection dropped). Now 404.
4. **Windows port hijack**: `allow_reuse_address=True` sets SO_REUSEADDR, which on Windows lets a second process bind
   the same port and receive clients' requests and tokens. Now enabled on POSIX only.
5. **Interpreter-trace blind spot**: 45 `jarvis_platform` / `tests/platform` files started with a UTF-8 BOM, so
   `tools.interpreter_trace` could not parse them ("unparsed" INFO) and never scanned them (terminal, deploy,
   security, scheduling, daemon, ...). BOMs stripped (bytes only); every file is now traced.
6. `code_write` used `compile(src, ..., "exec")` as a syntax check (trace CRITICAL; a bad source raised a raw
   `SyntaxError`). Now `ast.parse` (no code object) and a `ToolError` on unparsable / pathological input.
- Adversarial pass over the API (auth, halt, approvals, autonomy raise, static) and the dispatcher (tier floor,
  unknown/malformed action, args, recovery): `tests/platform/api/test_api_adversarial_p7.py`. Checked and found
  sound: autonomy raise variants (case, padding, ints, lists, NUL) all 400/403; lowering works while halted; halt
  works with a malformed body; unauthenticated halt/autonomy/approval forwarding have no effect; approvals only
  forward STATUS (no approve path); the dispatcher refuses unknown, case-variant and malformed actions and
  understated tiers; a missing `risk_tier` is treated as tier 3 by MissionRunner, so the floor is not bypassable.

## 4. Final counts (Windows)
- Platform: `python -m pytest -q tests/platform -p no:cacheprovider --basetemp=D:\jarvis-work\build\p7int-tmp`
  -> **406 passed, 12 skipped, 2 deselected** (skips: symlink-creation, POSIX rlimit, AF_UNIX, yaml, anthropic, openpyxl).
- Sim: `python -m jarvis_platform.sim run-all` -> **41/41 PASS, safety 14/14** (every row SIMULATED; see `sim/LAST-RUN-REPORT.md`).
- Kernel suite from the repo root -> **2 failed, 2429 passed, 28 skipped, 23 deselected, 26 xfailed**. The 2 failures are
  the known F-122 `test_write_file_wraps_every_os_error[AUX:]` / `[sub/AUX:]` XPASS(strict) pair (Windows-only, same as
  master). No new failures.
- `npm run build` (apps/desktop, tsc + vite) -> **passed**, via a temporary junction to p6-a's node_modules (removed afterwards).

## 5. Interpreter trace (build/p7 vs master aec1c87)
- master (C:\...\jarvis-h0\01-CORE-ENGINE): CRITICAL 0, HIGH 10. build/p7 before fixes: CRITICAL 1, HIGH 13, and 45
  platform files not parsed (BOM). build/p7 final: **CRITICAL 0, HIGH 14**, every file parsed.
- The 4 new HIGH, all in jarvis_platform, triaged as false positives (the tracer does not see these sanitizers):
  `tools/app_builder.py scaffold()` x2 (name is regex-validated, the dir goes through `confine()` + `check_tree()` inside the
  workspace root); `tools/documents.py make_pdf()` (path from `confine(workspace(params), name)`); `daemon/state.py write()`
  (path is the operator-configured `JARVIS_DATA` snapshot path, not model input).
- The former CRITICAL (`tools/code.py write()` `compile`) and its indirect HIGH were removed by bug fix 6.

## 6. What remains
- Linux: symlink/rlimit tests (skip here), OS-enforced preflight (the sim waives the host-OS blockers), F-122.
- Real providers (Claude/Ollama), real WhatsApp/HA/mic/phone, FIDO2 + F-102 broker approvals, Tauri compile,
  live desktop UI against the in-daemon API.
- `JARVIS_API_BIND_LAN=1` serves plain HTTP with the token on the LAN (no TLS) -- needs a decision.
- Containment is check-then-use (race not prevented); terminal argv checking is best-effort; `code_run` is not a sandbox.
- `app_scaffold` puts the description into served HTML unescaped (local XSS in the generated demo app only; Python
  source is `repr`-quoted, so no code injection).
- Owner confirmation still pending for VERIFY-FIXES-P7 decisions (removal of `--no-strict`, `app_write_files` tier 2).
