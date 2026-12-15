# P3-b build notes (ambient + run-anywhere deploy)

Built fast, unverified by the verify stage. Nothing installed or started.

- deploy/systemd: platform unit (hardened, halt-refusing ExecStartPre, `daemon --api`,
  no restart on refusal/halt/config exit codes), compose unit, README.
- deploy/env: `jarvis-platform.env.example` (platform override; sets a planner provider that exists).
- deploy/wsl: setup-wsl.ps1 (confirm-before-run), bootstrap-in-wsl.sh (runbook Stages 1-5 layout,
  starts HALTED, checks that `jarvis` cannot remove HALT).
  UPDATE 2026-12-16 (COUNCIL-fix1215-w1 item 7(a), JV-SEC-950): bootstrap-in-wsl.sh is
  retired as an installer (its venv step ran unpinned, unhashed `pip` installs as root). It now
  refuses and changes nothing. The supported path is deploy/wsl/New-JarvisKernelDistro.ps1, then
  deploy/wsl/provision-jarvis-kernel.sh (venv from the hash-locked
  deploy/wsl/requirements-jarvis-kernel.txt, `--require-hashes --only-binary=:all:`).
- deploy/check: enforcement-check.sh + enforcement_check.py (ENFORCED/ADVISORY verdict, blockers).
  It parses the check lines `core.bootstrap` really prints (`[ok  ] name = True`,
  `Preflight passed.`); tested against output printed by the real `core.bootstrap.main`.
- jarvis_platform/ambient: TTS, Home Assistant light, ntfy, console, fake backends + AmbientPresence.
  This is a LIBRARY ONLY: nothing in the daemon builds `AmbientPresence` or calls `set_state`, so
  no light, voice or phone signal is sent by a running daemon. Wiring is not done.

Gaps: scripts and units never run (no WSL/VM/systemd); an ENFORCED verdict has never been
observed on a real host; the bootstrap script copies no app (runbook Stage 6 is manual);
`JARVIS_CODEX_BIN`/`JARVIS_SYSTEMCTL_BIN` are set nowhere, so the kernel preflight still blocks
on a correctly built host; in WSL2 any Windows process can become root in the distro and remove
HALT (deploy/wsl/README.md); F-093/F-094 still block deployment.
