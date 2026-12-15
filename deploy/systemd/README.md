# deploy/systemd

Units for the P3 platform body. Do not install, enable or start them
(F-093/F-094 block deployment; see HARDWARE_RUNBOOK.md). Neither has been run under
systemd. They do not replace the reconciliation-sweep units from the runbook.

**`jarvis-platform.service` is the daemon unit of record** (Owner Decision 44, 2026-12-10;
second-person check pending). HARDWARE_RUNBOOK.md Stage 9 installs it and carries its text
byte for byte: tests/test_deploy_runbook_sync.py fails on a one-byte difference, so change
this file and the runbook block together. `jarvis.service` is the legacy unit name; its
runbook block and its mirror `01-CORE-ENGINE/deploy/systemd/jarvis.service` are retired.
Never have both units on one host (Stage 9 says how to remove a legacy one).

How it reaches a host: this folder is NOT in the `/srv/jarvis/app` tree that runbook
Stage 3 copies (only `01-CORE-ENGINE/` is). Stage 9 takes the file from the same reviewed
commit with `git show <commit>:deploy/systemd/jarvis-platform.service` and installs it
root-owned in `/etc/systemd/system/`. On WSL, `deploy/wsl/provision-jarvis-kernel.sh`
installs it from the staged reviewed tree (not enabled, not started);
`deploy/wsl/bootstrap-in-wsl.sh` is retired as an installer (JV-SEC-950) and refuses.

- `jarvis-platform.service`: `python -m jarvis_platform daemon --api` as the unprivileged
  `jarvis` user.
  - Env: `/etc/jarvis/jarvis.env` (runbook Stage 5), then the optional
    `/etc/jarvis/jarvis-platform.env` (copy of `deploy/env/jarvis-platform.env.example`),
    which wins. The runbook env now sets `JARVIS_PLANNER_PROVIDER=fake` (owner decision 1,
    2026-12-10); the override is only needed for an older jarvis.env that still names
    `deterministic`, a provider the platform does not have.
  - Refuses to start if root-owned `/etc/jarvis/HALT` exists (path is fixed in the unit;
    it does not follow `JARVIS_HALT_FILE`).
  - Writable paths: `/srv/jarvis/app/workspace`, `/srv/jarvis/data`, `/srv/jarvis/backups`,
    `/srv/jarvis/safety` (B6 safety store) and `/var/lib/jarvis-interlock` (the kernel
    preflight needs the workspace writable).
    Everything else is read-only (ProtectSystem=strict).
  - Resource limits: `MemoryMax=4G`, `CPUQuota=200%`, `TasksMax=256` (the values the legacy
    `jarvis.service` had, so the switch of units does not loosen confinement).
  - API choice: the API runs INSIDE the daemon (`--api`), not as a second unit. It binds
    127.0.0.1 only and shares the daemon's state and event bus. A separate
    `python -m jarvis_platform api` process would run its own preflight and would not see
    the daemon's events. Remove `--api` for a headless host.
  - After a halt the process stays up and idle so the API can report HALTED; it runs no
    mission. Clear the halt as the operator, then `systemctl restart`.
  - Exit codes that are NOT restarted (`RestartPreventExitStatus`): 2 strict preflight
    refused, 3 halted at start, 64 bad command line, 78 configuration error. Decision 44
    names 2 and 3; 64 and 78 are kept on purpose (usage/config errors, which a restart
    cannot fix either). Read the reason with `journalctl -u jarvis-platform` or
    `python -m jarvis_platform status`.
  - UNVERIFIED (needs a Gate-B VM check): whether `RestartPreventExitStatus` also stops
    the retry after the `ExecStartPre` HALT refusal. That exit 3 comes from `ExecStartPre`,
    not from the main process, so `Restart=on-failure` may still retry every `RestartSec`.
  - Never list `jarvis-platform.service` in `JARVIS_AUTORECOVER_SERVICES`: the permanent
    deny list in `core/recovery_authorization.py` names `jarvis` and `jarvis-daemon`, not
    `jarvis-platform` (checked 2026-12-10; reported, not changed here). Owner Decision 46
    (2026-12-11) orders a deny rule for `jarvis` and every `jarvis-*` unit as a separate
    reviewed code change; this instruction holds whether or not that change is present.
  - Hardening keys are asserted by tests/platform/ambient and tests/platform/deploy.
  - UNVERIFIED (needs a Gate-B VM test): this hardening against a rootless container engine.
    `NoNewPrivileges`, `RestrictNamespaces`, `ProtectHome` and `PrivateDevices` will very
    likely stop a rootless Docker/Podman engine that the daemon starts itself (user
    namespaces, setuid `newuidmap`/`newgidmap`, storage under the home directory). The
    drafted layout is a separate engine service with only its socket visible to the daemon
    (`deploy/nightshift/jarvis-rootless-docker.service`, `/run/jarvis-docker/docker.sock`);
    whether the daemon can use that socket from inside this unit is not tested. Do not
    loosen this unit to make an engine work. If the only engine the daemon can reach is
    rootful, the host's kill switch and ScopeGuard are ADVISORY
    (`deploy/sandbox/README.md`, "Rootless is the default").
- `jarvis-platform-compose.service`: brings up `deploy/compose` via docker compose.

Known gap (recorded, not fixed here): the kernel preflight REQUIRES `JARVIS_CODEX_BIN`
and `JARVIS_SYSTEMCTL_BIN` (see CLAUDE.md, Environment); no env file or runbook stage sets
them, so a correctly built host still gets the blocker
`executable configuration: INVALID_EXECUTABLE_CONFIG` and the daemon refuses to start (exit 2).

Install (operator, root, only after authorization): follow runbook Stage 9, then
`systemctl daemon-reload`. Nothing here is automated.
