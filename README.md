# JARVIS H0 — Hardening Phase 0 safety kernel

Safety kernel for an autonomous infrastructure-recovery daemon: five
fail-closed gates (KillSwitch, AutonomyDial, ScopeGuard, AuditLog,
RecoveryAuthorizer + BlastRadius) plus a reviewed but **not activated** A0–A5
mission-authorization pipeline and a product capabilities layer. Python 3.12;
the kernel is standard-library only. Full guidance: [`CLAUDE.md`](CLAUDE.md).

## Layout

| Folder | What it holds |
|---|---|
| [`01-CORE-ENGINE/`](01-CORE-ENGINE/) | All code, tests, configs and campaign governance records. Its contents are the deployable app (`/srv/jarvis/app`). |
| [`02-DOCUMENTATION/`](02-DOCUMENTATION/) | Contracts, capability specs, governance (incl. `HARDWARE_RUNBOOK.md`), reports and reviews (incl. `FINDINGS.md`, `HANDOVER.md`), Council requests |
| `03-WORKSPACE-AND-SCRATCH/` | Local-only scratch area; only its README is tracked |
| [`04-AUDIT-AND-VERIFICATION/`](04-AUDIT-AND-VERIFICATION/) | 2026-09-25/26 repository-audit records (historical) |
| `05-BACKUP-ARCHIVES/` | Local-only backups; only its README is tracked |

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

## Honest status

Not deployed, not certified. Open findings, including High-severity ones, are
tracked in [`02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`](02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md).
OS-level enforcement (root-owned governance files, `/etc/jarvis/HALT`) only
exists on a Linux host set up per
[`HARDWARE_RUNBOOK.md`](02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md);
elsewhere the gates report `ADVISORY`. The audit log is tamper-*evident*
(hash chain + watermark), not tamper-proof.
