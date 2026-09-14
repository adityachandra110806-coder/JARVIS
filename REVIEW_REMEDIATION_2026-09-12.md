# Review remediation — September 12, 2026

The eleven distinct findings from the September 11 review have been addressed
in the working tree. No commit, deployment, daemon activation, or live recovery
was performed. Historical campaign decisions and reports were not rewritten.

## Changes and evidence

| Finding | Change | Regression coverage |
| --- | --- | --- |
| Approval strings becoming consent | `FixedApprover` accepts only literal `True`. | Strings, numbers, containers, null and false are refused; route tests verify denial through the runner. |
| Approval reused for changed content | Approval requires a digest of the reviewed step, mission ID and index, in addition to the step ID. | Changed arguments, a different mission and legacy ID-only approval are refused. |
| Omitted resource bypassing byte budget | The executor compares its actual fixed payload size against the envelope's byte limit even when the step omits a resource declaration. | A one-byte limit rejects the write before creating a file. |
| Protected service suffix bypass | Authorization normalizes `.service` suffixes and checks the base name of template instances against permanent denial. | Protected suffixed and template-instance names stay forbidden even with preauthorization or human-approval mode. |
| Concurrent global recovery oversubscription | A new `reserve_recovery()` operation atomically checks and charges the budget before dispatch. The persistent implementation uses the existing shared SQLite compare-and-swap state. | Independent connections racing for one slot; two real mission runners produce one dispatch; abrupt process exit preserves the reservation. |
| Audit verification racing with writes | Verification acquires the same process and file locks used by append, covering both SQLite and the checkpoint witness. | A writer paused after checkpoint append cannot cause verification to report a transient corruption. |
| Malformed objective eligibility | Objective IDs, boolean eligibility and integer/null priorities are validated; duplicate IDs and malformed collections are rejected. | Non-boolean eligibility fails loading; A5 withholds a previously claimed objective with malformed eligibility. |
| Unrestricted scheduled-task deletion | A dispatcher tracks tasks it successfully created and refuses deletion of other tasks and wildcard names. It also refuses overwriting tasks owned by another session. | Unrelated, missing and wildcard task names never reach deletion; a task created by that dispatcher can be deleted. |
| HTTP timeout gaps | One deadline interrupts socket I/O across headers, body, TLS handshake and redirects; empty responses are checked too. Invalid non-finite and boolean timeouts are rejected. | Slow headers, redirect chains and delayed empty responses are interrupted; existing TLS and SSRF tests remain in place. |
| Exact frame limit rejected | The decoder checks for EOF before rejecting an additional frame. | A three-frame video is accepted with limit three and rejected with limit two. |
| Unauthenticated network sync | Sync requires a bearer token for reads and writes, defaults to loopback, validates update bodies and refuses redirects that could forward credentials. | Missing credentials cannot read or change state; authenticated round trips work; missing server configuration and credential-forwarding redirects are refused. |

Tests are in `tests/test_review_regressions.py`, with additional end-to-end
coverage in `tests/test_mission_runner.py` and `tests/test_route_entrypoint.py`.

## Required caller updates

### Approval payloads

Before presenting the action to the human, compute
`core.route_entrypoint.approval_digest(mission_id, index, reviewed_step)`.
Preserve that digest with the human's actual decision and submit it as
`approval.content_digest`. Continue supplying `approval.step_id`, the literal
boolean `approval.approved`, the note and the approving principal.

The digest must be computed from the action the human reviewed, before consent.
Computing a fresh digest after modifying the action defeats its purpose.
Existing payloads without a content digest now fail closed. The digest is a
content binding, not a digital signature or independent proof of consent; the
trusted caller remains responsible for obtaining a real human decision.

### Recovery admission and accounting

`MissionRunner` now reserves the budget automatically. Other callers using the
authorizer for new dispatches should use `reserve_recovery(service)` and inspect
the returned verdict before executing. The persistent authorizer must be used
when separate processes share a deployment budget.

Do not call `record_recovery()` again for an already reserved attempt. That API
remains available for recording attempts outside the reservation path. A
reservation stays charged if later ledger/audit work fails or the process dies.
This is intentionally conservative: it may reduce availability until the window
expires, but cannot create an unaccounted recovery. Existing explicit human
approval can still authorize an attempt outside unattended limits; permanent
denial remains unconditional.

Recovery counters now include charged reservations, including ones that never
reached dispatch. Per-service reservations are still closed on failure. Existing
database schemas do not need migration. Deploy the updated code consistently to
all recovery callers; an old caller using completion-only accounting can still
violate the new admission protocol.

### Scheduled-task ownership

Keep the same `LocalDispatcher` instance for creation and low-tier deletion of
its tasks. After a session/process restart, deletion of those tasks requires
operator cleanup outside this low-tier API; ownership is not inferred from a
task name. The ownership check is an application guard, not an OS boundary
against another process running with the same Windows account.

### Sync configuration

Set `JARVIS_SYNC_TOKEN` to a securely generated shared secret of at least 32
non-whitespace ASCII characters. Clients may use that environment variable or
pass `token=` to `pull_state()` and `push_state()`. Keep the value out of source
control and logs. The server defaults to `127.0.0.1`; an explicitly chosen host
can be supplied through `JARVIS_SYNC_HOST`.

The built-in server remains HTTP. Cross-device deployment needs a protected
transport, such as a TLS reverse proxy or secure tunnel, before sending tokens
and state over an untrusted network. Authentication does not encrypt transport.

## Earlier test failures

- Real Windows Task Scheduler tests previously ran as though hermetic. They
  remain available, now correctly marked `live`; this environment's scheduler
  error was not disguised as a successful integration test. Pure validation and
  task-ownership tests still run in the default suite.
- Demo tests using Python execution or scheduling now declare the registered
  Tier 3 and explicitly approve their test-authored actions.
- Reflection now performs a bounded `read_file` verification. Its evaluator
  compares returned content with the expected content; it no longer runs an
  arbitrary Python step incorrectly labelled Tier 1 or changes a successful
  read's dispatch status into a failure.
- The interpreter-trace integration test scans a snapshot of the current
  production source directories (`core`, `security`, `infrastructure`,
  `capabilities`, `tools`), excluding tests and bytecode caches. Accumulated
  adversarial fixtures and historical worktrees are outside that test's scope.
  The scanner implementation and its dedicated adversarial tests are unchanged.
- Campaign-state initialization retries transient SQLite BUSY/LOCKED errors
  with a bounded delay and closes failed connections. Background-thread test
  exceptions are treated as failures during final verification.

## Validation

- Full default suite: **1,331 passed, 8 skipped, 21 deselected**, in 230.88
  seconds. Background-thread exceptions were promoted to errors. The only two
  warnings were existing Pillow `getdata()` deprecations. Output:
  `.review_fix_full_01.log`.
- Final regression and sync tests, including the last redirect-refusal and
  abrupt-process-exit cases: **38 passed**. Output:
  `.review_fix_final_targeted_02.log`.
- Earlier focused runs: **328 passed** for core/route/research and **125 passed**
  for capability fixes. These are overlapping checks, not additional unique
  test counts.
- `git diff --check` passed. Changes are uncommitted.

The full run used:

```text
.venv/Scripts/python.exe -m pytest -q tests capabilities/tests --basetemp=.review_fix_full_01 -o cache_dir=.review_fix_cache -W error::pytest.PytestUnhandledThreadExceptionWarning --tb=short
```

One separate targeted run overlapping the full suite encountered a Windows
local-socket abort during an unauthorized sync request. The isolated sync rerun
and final 38-test run passed. This transient observation is retained here rather
than counted as a clean first attempt. No live scheduler or real systemd
recovery was exercised by final validation.

## Limits

These are working-tree fixes with local test evidence, not a production
certification. Real systemd recovery and OS-enforced Linux deployment were not
exercised. Arbitrary systemd aliases still require trustworthy operator
configuration. The HTTP deadline interrupts active sockets; DNS resolution uses
the platform resolver and is not forcibly cancellable by this mechanism.
Existing broader architectural gaps documented by the project are outside this
remediation.
