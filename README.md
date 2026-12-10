# JARVIS H0 — Hardening Phase 0 safety kernel

Safety kernel for an autonomous infrastructure-recovery daemon: five
fail-closed gates (KillSwitch, AutonomyDial, ScopeGuard, AuditLog,
RecoveryAuthorizer + BlastRadius) plus a reviewed but **not activated** A0–A5
mission-authorization pipeline and a product capabilities layer. Python 3.12;
the kernel is standard-library only. Full guidance: [`CLAUDE.md`](CLAUDE.md).

On top of the kernel, `01-CORE-ENGINE/jarvis_platform/` is the platform layer:
the daemon, a local API, planner providers, a mission engine and tools. Every
step it runs goes through the kernel gates. It is built and tested, not
deployed.

## Layout

| Folder | What it holds |
|---|---|
| [`01-CORE-ENGINE/`](01-CORE-ENGINE/) | All code, tests, configs and campaign governance records. Its contents are the deployable app (`/srv/jarvis/app`). |
| [`02-DOCUMENTATION/`](02-DOCUMENTATION/) | Contracts, capability specs, governance (incl. `HARDWARE_RUNBOOK.md`), reports and reviews (incl. `FINDINGS.md`, `HANDOVER.md`), Council requests |
| `03-WORKSPACE-AND-SCRATCH/` | Local-only scratch area; only its README is tracked |
| [`04-AUDIT-AND-VERIFICATION/`](04-AUDIT-AND-VERIFICATION/) | 2026-09-25/26 repository-audit records (historical) |
| `05-BACKUP-ARCHIVES/` | Local-only backups; only its README is tracked |
| [`apps/`](apps/) | Clients of the local API: the API contract, a desktop app and a phone page. Not deployed. |
| [`deploy/`](deploy/) | Host-side drafts for the platform daemon: systemd units, env example, WSL2 setup scripts, enforcement check, compose stack, installer script. Not part of the deployed app tree; none has been run on a real host. |

Inside `01-CORE-ENGINE/`: `core/`, `security/`, `infrastructure/` (the kernel),
`capabilities/`, `jarvis_platform/` (the platform layer), `tests/` (platform
tests under `tests/platform/`), and `deploy/` (byte-exact extracts of the
runbook's unit and env blocks; the runbook stays the authority).

## Quick start

```bash
pip install pytest
# The kernel (core/, security/, infrastructure/) needs nothing else; the
# capabilities layer's tests also need Pillow, OpenCV, NumPy and Playwright:
pip install -r 01-CORE-ENGINE/capabilities/requirements.txt
pytest -q                     # whole hermetic suite, from the repo root

cd 01-CORE-ENGINE
python -m pytest -q tests     # kernel tests only (pytest alone is enough)
python -m pytest -q tests/test_h0.py   # one file: run it from 01-CORE-ENGINE
python -m core.bootstrap status
python -m core.bootstrap preflight
```

The platform tests (`tests/platform/`) are part of the root `pytest -q` run.
Some of them need packages from `01-CORE-ENGINE/jarvis_platform/requirements.txt`
(unpinned).

## The daemon

```bash
cd 01-CORE-ENGINE
python -m jarvis_platform daemon --api   # daemon + local API on 127.0.0.1:8765
python -m jarvis_platform status         # last snapshot, with the preflight blockers
```

This is the only daemon entry point. The unit of record that runs it is
[`deploy/systemd/jarvis-platform.service`](deploy/systemd/jarvis-platform.service)
(Owner Decision 44; runbook Stage 9 installs it; `jarvis.service` is the legacy name).
Expect it to **refuse to start** unless the host is fully provisioned:

- **Runtime host.** The kernel runs on Ubuntu 24.04. On the owner's laptop
  that is a dedicated WSL2 distro, with the Windows apps talking to
  `127.0.0.1:8765` (Owner Decisions 33, 34 and 40). The setup scripts in
  [`deploy/wsl/`](deploy/wsl/) have not been run yet. Natively on Windows the
  kill switch cannot verify its binding, so the daemon always reports halted
  (exit 3); there is no bypass.
- **B6 witness.** The kill switch keeps two durable halt records (the safety
  DB and a witness) in `/srv/jarvis/safety`, bound to a root-owned manifest
  in `/etc/jarvis`. Root enrolls them in runbook Stage 5b. Until then the
  switch fails closed.
- **Environment.** `/etc/jarvis/jarvis.env` (runbook Stage 5) plus two
  variables the preflight requires and nothing sets yet:
  `JARVIS_CODEX_BIN` and `JARVIS_SYSTEMCTL_BIN`, each an absolute path to a
  root-owned executable. Without them preflight reports
  `executable configuration` and the daemon exits 2.
- **Planner.** `JARVIS_PLANNER_PROVIDER` must be `claude`, `ollama` or `fake`
  (anything else exits 78). `fake` calls no model and returns a fixed plan
  unrelated to the goal; it is only good for checking the gates.
- **Tier 3.** No approver is wired (F-102), so tier-3 steps are denied.

## Honest status

Not deployed, not certified. Open findings, including High-severity ones, are
tracked in [`02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`](02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md).
Deployment is blocked by F-093/F-094: no unit may be installed, enabled or
started. OS-level enforcement (root-owned governance files, `/etc/jarvis/HALT`,
the B6 safety store) only exists on a Linux host set up per
[`HARDWARE_RUNBOOK.md`](02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md);
elsewhere the gates report `ADVISORY`. The audit log is tamper-*evident*
(hash chain + watermark), not tamper-proof. The platform's in-process tool
containment is app-level and best-effort, not a boundary; there is no sandbox
yet. The simulation results are SIMULATED on a developer host.
