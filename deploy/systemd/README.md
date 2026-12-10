# deploy/systemd

Units for the P3 platform body. Both are DRAFTS: do not install, enable or start
(F-093/F-094 block deployment; see HARDWARE_RUNBOOK.md). Neither has been run under
systemd. They do not replace the reconciliation-sweep units from the runbook.

Since 2026-12-10 (Owner Decision 39, AUD-1211-020) the runbook's Stage 9 `jarvis.service`
runs the same entry point as `jarvis-platform.service` (`python -m jarvis_platform daemon
--api`; before that it named `python -m main`, a module that never existed). Install one
unit or the other, never both: they run the same daemon on the same state. Which one is
the unit of record is an open owner/Council decision.
tests/test_deploy_runbook_sync.py checks that the two agree on the entry point, user,
working directory, HALT refusal and writable paths.

- `jarvis-platform.service`: `python -m jarvis_platform daemon --api` as the unprivileged
  `jarvis` user.
  - Env: `/etc/jarvis/jarvis.env` (runbook Stage 5), then the optional
    `/etc/jarvis/jarvis-platform.env` (copy of `deploy/env/jarvis-platform.env.example`),
    which wins. The runbook env now sets `JARVIS_PLANNER_PROVIDER=fake` (owner decision 1,
    2026-12-10); the override is only needed for an older jarvis.env that still names
    `deterministic`, a provider the platform does not have.
  - Refuses to start if root-owned `/etc/jarvis/HALT` exists (path is fixed in the unit,
    like the runbook's `jarvis.service`; it does not follow `JARVIS_HALT_FILE`).
  - Writable paths: `/srv/jarvis/app/workspace`, `/srv/jarvis/data`, `/srv/jarvis/backups`,
    `/srv/jarvis/safety` (B6 safety store) and `/var/lib/jarvis-interlock` (same set as the
    runbook's `jarvis.service`; the kernel preflight needs the workspace writable).
    Everything else is read-only (ProtectSystem=strict).
  - API choice: the API runs INSIDE the daemon (`--api`), not as a second unit. It binds
    127.0.0.1 only and shares the daemon's state and event bus. A separate
    `python -m jarvis_platform api` process would run its own preflight and would not see
    the daemon's events. Remove `--api` for a headless host.
  - After a halt the process stays up and idle so the API can report HALTED; it runs no
    mission. Clear the halt as the operator, then `systemctl restart`.
  - Exit codes that are NOT restarted (`RestartPreventExitStatus`): 2 strict preflight
    refused, 3 halted at start, 64 bad command line, 78 configuration error. Read the
    reason with `journalctl -u jarvis-platform` or `python -m jarvis_platform status`.
  - Hardening keys are asserted by tests/platform/ambient and tests/platform/deploy.
- `jarvis-platform-compose.service`: brings up `deploy/compose` via docker compose.

Known gap (recorded, not fixed here): the kernel preflight REQUIRES `JARVIS_CODEX_BIN`
and `JARVIS_SYSTEMCTL_BIN` (see CLAUDE.md, Environment); no env file or runbook stage sets
them, so a correctly built host still gets the blocker
`executable configuration: INVALID_EXECUTABLE_CONFIG` and the daemon refuses to start (exit 2).

Install (operator, root, only after authorization): copy to `/etc/systemd/system/`,
`systemctl daemon-reload`. Nothing here is automated.
