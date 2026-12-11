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
| [`deploy/`](deploy/) | Host-side drafts for the platform daemon: systemd units, env example, WSL2 setup scripts, Night Shift host scripts and owner checklist, the sandbox image, enforcement check, compose stack, installer script. Not part of the deployed app tree; none has been run on a real host. |

Inside `01-CORE-ENGINE/`: `core/`, `security/`, `infrastructure/` (the kernel),
`capabilities/`, `jarvis_platform/` (the platform layer), `tests/` (platform
tests under `tests/platform/`), and `deploy/` (byte-exact extracts of the
runbook's unit and env blocks; the runbook stays the authority).

## Quick start

```bash
pip install pytest==9.2.0     # the pin CI and the runbook use
# The kernel (core/, security/, infrastructure/) needs nothing else. Pillow,
# OpenCV, NumPy and Playwright are optional: without them the suite still
# collects, and the tests that need them skip with a reason (a skip is not a pass).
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
(14 of its 16 lines are still `PIN PENDING`; it does not list Pillow or NumPy,
which some platform code also imports)
and skip without them. `01-CORE-ENGINE/requirements-dev.txt` holds exact pins
for the test suite in one file; its hashes are still pending, so CI does not
install it yet. Tests that start a contained `python -I -m pytest` need pytest
in the interpreter's own site-packages (a venv), not on `PYTHONPATH`; otherwise
they skip. Tests marked `requires_docker` skip without a container engine.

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

## Night Shift

One bounded overnight job: you queue a goal against one repository, the daemon
works on it inside limits the model cannot change, and you read a report in
the morning that can be re-checked against the records. It is built and
unit-tested on a Windows developer host. **It has not run on Linux, against a
real container engine, or under systemd**, and the daemon cannot run a mission
on any host until B6 enrollment and F-093/F-094 are cleared.

```bash
cd 01-CORE-ENGINE
python -m jarvis_platform submit "<goal>" --repo <path> [--max-minutes N] [--max-cost X] [--max-steps N]
python -m jarvis_platform list            # id, state, actor, repo, goal
python -m jarvis_platform cancel <id>     # only a task that has not started
python -m jarvis_platform report <id>     # the Morning Report
python -m jarvis_platform.report <id> --verify   # exit 0 = every line matches the records
```

- **Commands.** They work on the queue in `JARVIS_DATA` and start nothing.
  `submit` prints the task id, and is refused while JARVIS is halted. `cancel`
  does not stop running work; the halt does.
- **Approved repositories.** Give JARVIS its own clone of the repository,
  never your only copy and never JARVIS's own folders. The task works in a git
  worktree on a branch `jarvis/night/<task id>`; your HEAD, index and files
  must stay unchanged, and `git push` is refused. Whether the daemon itself
  refuses an unapproved path depends on the approved-repository check from the
  safety-hardening change; read `CLAUDE.md` ("Night Shift") for its state.
- **Budgets.** Wall-clock minutes, retries, steps, tokens and cost, enforced
  outside the model (defaults 45 min, 2 retries, 50 steps, 100,000 tokens,
  $2.00; root sets them and their ceilings with `JARVIS_BUDGET_*`). A limit hit
  ends the task FAILED with `BUDGET_EXCEEDED`. Also set a spend cap on the API
  key itself.
- **Sandbox requirements.** Docker Engine or Podman inside the WSL2 distro
  (not Docker Desktop), **rootless**, run as the daemon account; the
  `jarvis-sandbox:py312` image built from a digest-pinned base; and the
  `requires_docker` validation tests passing, not skipping, on that host.
  Without a usable engine, code and test runs in a registered task workspace are refused;
  they never fall back to the host. A rootful engine (or `docker` group
  membership) makes the daemon root-equivalent: the kill switch and ScopeGuard
  are then ADVISORY. Whether a rootless engine works next to the hardened
  systemd unit is untested (needs a Gate-B VM test).
- **Report.** Lines tagged `VERIFIED` render stored records; `NOT RECORDED`
  means no record holds the value; model-written text sits in a
  `MODEL-EXPLAINED` block and is never VERIFIED.
- **Honest labels.** In-process guard: "best-effort, NOT a security sandbox".
  Container: "sandbox-enforced (tested config)", and only after validation on
  that host. Neither is "OS-enforced". Host scripts: "UNVERIFIED-ON-HOST".
- **Host setup.** [`deploy/nightshift/OWNER-CHECKLIST.md`](deploy/nightshift/OWNER-CHECKLIST.md):
  11 ordered owner steps, none run yet.

## Honest status

Not deployed, not certified. Open findings, including High-severity ones, are
tracked in [`02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`](02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md).
Deployment is blocked by F-093/F-094: no unit may be installed, enabled or
started. OS-level enforcement (root-owned governance files, `/etc/jarvis/HALT`,
the B6 safety store) only exists on a Linux host set up per
[`HARDWARE_RUNBOOK.md`](02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md);
elsewhere the gates report `ADVISORY`. The audit log is tamper-*evident*
(hash chain + watermark), not tamper-proof. The platform's in-process tool
containment is app-level and best-effort, not a boundary. A container sandbox
runner is built but has never run against a real engine, so nothing is
sandbox-enforced yet. The simulation results are SIMULATED on a developer host,
and the committed `jarvis_platform/sim/LAST-RUN-REPORT.md` (2026-12-09) is older
than the current code.
