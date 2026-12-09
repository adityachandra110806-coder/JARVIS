# F-102 approval broker: BUILD NOTES (UNVERIFIED BUILD, fast-build stage)

Design: W-f102-design-1207-r1a. Scope: COUNCIL-f102-impl-scope-1209-r1, steps S1, S3, S4 only.
New files only; nothing under `core/` or `security/` was touched.

## Done
- `protocol.py`: strict parser (duplicate keys, NaN/Infinity, non-string keys), canonical body v1
  (exact keys, full 64-hex content hash), `challenge_id` = `chal_` + 32 hex, request/decision
  dataclasses, 256 KiB length-prefixed frames, fixed constants (decision TTL 900 s, pending 600 s,
  8 per peer, 64 total). No RAISE, decide, clear-HALT or dispatch verb.
- `store.py`: SQLite store, states pending/approved/denied/expired/invalidated/spent, `BEGIN IMMEDIATE`
  single-use consume, injected clock/boot_id/epoch, earlier-epoch expiry at start, caps, HALT and
  enrollment-generation checks (errors deny).
- `decide.py`: decision helper. Principal from SUDO_UID via enrollment only; typed
  `APPROVE <first 8 hex>`; injectable `Authenticator` (FIDO2 + password is done by the OS:
  sudo + pam_u2f); `FakeAuthenticator` for tests; Windows always denies.
- `server.py` / `client.py`: AF_UNIX broker with SO_PEERCRED, `BrokerApprover` (accepts_context),
  injectable transport, 5 s connect / 10 s reply timeouts, peer-UID check, `MalformedApproval` on
  unclassifiable replies. Server refuses on platforms without AF_UNIX + SO_PEERCRED.
- Tests: `tests/platform/approval/` (real-socket tests are Linux-only and skip on Windows).

## 2026-12-10 audit fixes (P5)
- `BrokerApprover` now works with the kernel's real call `approver(step, reasons)`: it rebuilds the
  challenge body from the step and reasons plus a construction-time `ApproverBinding` (mission, index,
  gate, route digest, dispatch) via `client.build_context` and sends CONSUME. Tested through the real
  `MissionRunner` over the loopback transport with the test decide helper (SIMULATED operator).
  The proposer must build the body with the same `build_context`. Still not wired into production.
- `DecisionStore.consume` requires the peer uid and only the proposing uid can spend or read (STATUS)
  a challenge; others get "unknown challenge" and cannot invalidate it. The proposing uid cannot
  decide its own challenge.
- `BrokerServer`: default admits only the broker's own uid (list others explicitly); socket file is
  created 0600 (`socket_mode`, group bits optional, "other" refused); a non-socket at the path is
  not unlinked. A deployment where the daemon and broker are different accounts must pass
  `allowed_peer_uids` and a group `socket_mode`.

## Deferred to the verify stage
- S2: `mission_runner.py` extraction (`effective_risk_tier`, `gate4_reasons`, `ApprovalContext`);
  the runner still does not pass a context (the approver now builds it itself, see above); the
  body's `effective_risk_tier` is the step's declared tier unless the proposer supplies another.
- S5: `core/approval_propose.py`, `route_entrypoint.py` wiring (strict `approval` ingress,
  FixedApprover to test double), route test rewrites.
- S6: `deploy/approval/*`, runbook stage, installed evidence on a disposable VM clone.
- Registration of these files in `security/scope_guard.py` FORBIDDEN_RELATIVE and
  `security/protected_state_registry.py` (and the `approval_broker_store` EXEMPT runtime artifact).
- The real-socket tests have not run on Linux yet (must run there). Mutation checks not run.
- Module location differs from the scope ruling (`jarvis_platform/approval/`, not `security/`); moving
  is part of registration.
- Enrollment file loader (`Enrollment.from_json`) exists, but the on-disk format and the
  `jarvis-approve-decide` entry point (CLI main) are not written. `OsAssertedAuthenticator` is a
  stand-in only and performs no FIDO2 itself.
- pytest on this host needed `--basetemp` outside `%TEMP%` (permission error); not a code issue.
