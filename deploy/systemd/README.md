# deploy/systemd

Units for the P3 platform body. Both are DRAFTS: do not install, enable or start
(F-093/F-094 block deployment; see HARDWARE_RUNBOOK.md). They do not replace
`jarvis.service` or the reconciliation-sweep units from the runbook.

- `jarvis-platform.service`: `python -m jarvis_platform daemon` as the unprivileged
  `jarvis` user. Env from `/etc/jarvis/jarvis.env` (runbook Stage 5). Refuses to start
  if root-owned `/etc/jarvis/HALT` exists. Writes only to `/srv/jarvis/data`
  (ProtectSystem=strict). Hardening keys are asserted by tests/platform/ambient.
- `jarvis-platform-compose.service`: brings up `deploy/compose` via docker compose.

Install (operator, root, only after authorization): copy to `/etc/systemd/system/`,
`systemctl daemon-reload`. Nothing here is automated.