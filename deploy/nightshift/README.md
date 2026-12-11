# deploy/nightshift

Ready-to-run host scripts for JARVIS Night Shift (roadmap M1, WP-11, Owner Decisions 34, 40, 44 and 45). The hermetic suite ran in a Linux clone, including dry runs and refusal checks for these scripts (`01-CORE-ENGINE/tests/deploy_nightshift/`). The scripts and units remain **UNVERIFIED-ON-HOST**, including real container-engine and systemd runs. Start with `OWNER-CHECKLIST.md`.

Every script has `--dry-run` (prints each step, changes nothing, needs no root). No script
here removes `/etc/jarvis/HALT`, raises autonomy, or enables or starts the JARVIS daemon,
with one stated exception: `run-acceptance.sh` starts and stops the unit for AC1 and, only with
`--include-halt-test`, creates HALT for AC6 and leaves the host halted.

| File | Where it runs | What it does |
|---|---|---|
| `../wsl/New-JarvisKernelDistro.ps1` | Windows | Refuses without a hypervisor; imports an Ubuntu 24.04 rootfs as the new distro `jarvis-kernel` on `D:\wsl\jarvis-kernel` (W3); installs the hardened `wsl.conf` (W4); can stage the reviewed commit. Touches no other distro and no VM. |
| `../wsl/provision-jarvis-kernel.sh` | distro, root | Account `jarvis`, `/etc/jarvis` + `/srv/jarvis` layout, root-owned HALT, env files, app tree, pinned venv, the unit of record (Decision 44; not enabled). Leaves the host HALTED. Stops before runbook Stage 5b. |
| `../wsl/requirements-jarvis-kernel.txt` | - | Hash-locked pins for the venv (`anthropic==2.19.0`, `pytest==9.2.0` + dependencies; pip uses `--require-hashes`). |
| `install-docker-in-wsl.sh` | distro, root | Rootless Docker as the `jarvis` account (default) or Podman; prints `ENGINE ENFORCEMENT STATUS`. |
| `jarvis-rootless-docker.service` | distro | The rootless engine unit (socket `/run/jarvis-docker/docker.sock`). |
| `20-nightshift.conf` | distro | Drop-in for `jarvis-platform.service`: optional env files only. |
| `build-sandbox-image.sh` | distro, root | Builds `deploy/sandbox/Dockerfile` (refuses an unpinned base) and records the image id in `/etc/jarvis/jarvis-sandbox-image.env`. |
| `run-acceptance.sh` | distro, root | AC1-AC7 on the real host; writes a pass/fail Markdown table. |
| `nightshift-nightly.sh` | distro, root | One night: submit, wait, report, verify, one row in `NIGHTS-LOG.md`. `--streak` counts AC8. `--install-timer` puts the units in place. |
| `jarvis-nightshift.service` / `.timer` | distro | The nightly run at 01:30 (not enabled by any script). |
| `nightshift.conf.example` | distro | The approved repository, goal and budget. |
| `lib-nightshift.sh` | - | Shared helpers, sourced by the scripts above. |
| `OWNER-CHECKLIST.md` | - | The ordered owner steps. |

Known open points (also in the checklist): B6 enrollment (runbook Stage 5b) is a STOP and
F-093/F-094 block deployment, so the daemon cannot run missions yet; rootless Docker under
WSL2 (limits, worktree write access) is untested; the Podman path is probably blocked by the
daemon unit's hardening; the sandbox runner reads only the image tag, so the recorded image id
is checked by these scripts, not by the runner.
