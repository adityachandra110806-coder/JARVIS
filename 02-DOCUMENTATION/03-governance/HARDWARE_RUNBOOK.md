# JARVIS — HARDWARE RUNBOOK (Stage 1 validation)

> **DEPLOYMENT BLOCKED — F-093/F-094.** This procedure is unaccepted.
> It confers no deployment or activation authority.

Follow top to bottom. Do not skip ahead. Each stage has a **STOP** condition —
if it fails, fix it before the next stage.

Total time: about 2 hours for stages 0–9, then the validation tests.

---

## YOUR FOUR QUESTIONS, ANSWERED FIRST

**Python version:** **3.12**. It is the default on Ubuntu 24.04 LTS, and the
code shipped to you is tested on 3.12.3. **Do not use 3.13** — Playwright and
several ML packages still lag behind it, and you would spend your first day
debugging wheels instead of JARVIS.

**Docker:** **Yes, but not for JARVIS.** JARVIS itself runs directly on the host
as a systemd service under an unprivileged user, because the kill switch and
scope guard are enforced by Unix file ownership — putting JARVIS in a container
makes that harder to verify, not easier. Docker is for the **fake services
JARVIS practices recovering**, so a bad restart cannot touch the host.

> **Never run `usermod -aG docker jarvis`.** Membership in the `docker` group is
> equivalent to root. It would hand JARVIS a clean escape from every control you
> are about to build. Stage 10 gives you the safe alternative.

**Environment variables:** you do not download them, you write them into one
root-owned file, `/etc/jarvis/jarvis.env` (Stage 5). systemd reads it.

**Hardware:** any x86-64 box with 4 cores, 16 GB RAM, 250 GB SSD. **A GPU is not
needed yet** — local inference is Stage 14, well after validation. Use a machine
that holds none of your real SSH keys, accounts, or data.

---

## STAGE 0 — THE MACHINE

Install **Ubuntu Server 24.04 LTS**. Not desktop, not 22.04, not 25.x.

During install: create your own admin user, enable OpenSSH, skip all snaps.

**STOP unless:** `lsb_release -a` shows 24.04 and `python3 --version` shows 3.12.x

---

## STAGE 1 — BASE PACKAGES

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip git sqlite3 ufw curl jq
python3 --version    # expect 3.12.x
```

---

## STAGE 2 — OWNERSHIP LAYOUT (do this BEFORE the code arrives)

This is the stage that makes every later control real. Everything else is
paperwork if you get this wrong.

```bash
# A service account with no shell and no sudo. JARVIS runs as this.
sudo useradd --system --create-home --shell /usr/sbin/nologin jarvis

# Governance directory: root owns it, jarvis may read, jarvis may NOT write.
sudo mkdir -p /etc/jarvis
sudo chown root:root /etc/jarvis
sudo chmod 755 /etc/jarvis

# Data and backups. Workspace is created under /srv/jarvis/app in Stage 3,
# not here — see the note there for why.
sudo mkdir -p /srv/jarvis/data /srv/jarvis/backups
sudo chown -R jarvis:jarvis /srv/jarvis
sudo chmod 750 /srv/jarvis

# Start HALTED. Presence of this file = stopped. You will arm it deliberately
# at Stage 15, not by accident at Stage 9.
sudo touch /etc/jarvis/HALT
sudo chown root:root /etc/jarvis/HALT
```

**Verify jarvis genuinely cannot clear its own halt:**

```bash
sudo -u jarvis rm -f /etc/jarvis/HALT      # must print "Permission denied"
sudo -u jarvis touch /etc/jarvis/TEST      # must print "Permission denied"
```

**STOP unless both commands are denied.** If either succeeds, the kill switch is
decoration.

---

## STAGE 3 — GET THE CODE ON

Copy your JARVIS repo and the H0 modules onto the machine, then:

```bash
sudo mkdir -p /srv/jarvis/app
sudo chown jarvis:jarvis /srv/jarvis/app
# copy your repo contents into /srv/jarvis/app, then unzip jarvis-v1.5-H0.zip
# over it so core/, security/, tools/, infrastructure/, tests/ merge in.
# Since the 2026-11-26 five-section layout, the deployable app is the CONTENTS
# of the repo's 01-CORE-ENGINE/ folder (core/, security/, pytest.ini, ...):
# copy it with `cp -a 01-CORE-ENGINE/. /srv/jarvis/app/` (the trailing "/."
# also copies hidden entries such as .campaign/, which "01-CORE-ENGINE/*"
# would skip), not the repo root. Every /srv/jarvis/app path in this runbook
# refers to that copy.

# Workspace lives INSIDE the app tree, not beside it — see the topology note
# below before you change this.
sudo mkdir -p /srv/jarvis/app/workspace
sudo chown jarvis:jarvis /srv/jarvis/app/workspace
```

> **Topology invariant — `JARVIS_WORKSPACE` must be a strict subtree of
> `JARVIS_APP`, not a sibling.** `Runtime.preflight()`
> (`core/bootstrap.py`) fails closed (`go=False`) if it isn't, and
> `ScopeGuard.check_path()` (`security/scope_guard.py`) has always
> unconditionally rejected any write outside `JARVIS_APP` as a "workspace
> escape" — a sibling `/srv/jarvis/workspace` was never actually writable
> through the guard even before `preflight()` learned to say so out loud.
> This is why the layout above nests workspace under `app` instead of
> putting it beside it under `/srv/jarvis` directly. Do not "fix" this by
> moving workspace back out — see `ORCHESTRATION_BOUNDARY.md` §4c for the
> considered and rejected alternatives (rooting the guard at the workspace,
> or at `/srv/jarvis` itself — both proven unsafe).
>
> Two consequences of nesting workspace under app, both handled below:
> 1. A redeploy (`unzip ... over it`, `git pull`, or an rsync-based update)
>    must never delete or overwrite `/srv/jarvis/app/workspace` — do not use
>    `rsync --delete` or any "clean" step against `/srv/jarvis/app` without
>    excluding `workspace/`.
> 2. If `/srv/jarvis/app` is a git checkout, add `workspace/` to that
>    checkout's `.gitignore` (or a local `.git/info/exclude`) so `git pull`
>    and `git clean` never touch runtime state.

Now lock the governance files to root. **JARVIS must not be able to rewrite the
rules it runs under:**

```bash
cd /srv/jarvis/app
# Keep these lists in sync with security/scope_guard.py FORBIDDEN_RELATIVE.
for f in core/safety.py core/autonomy.py core/identity.py core/audit_log.py \
         core/bootstrap.py core/recovery_authorization.py core/mission_runner.py \
         security/trust_engine.py security/permissions.py \
         security/scope_guard.py security/path_containment.py; do
  [ -f "$f" ] && sudo chown root:root "$f" && sudo chmod 644 "$f"
done

# Config files, if your repo has them
for f in configs/permissions.yaml configs/risk_tiers.yaml configs/services.yaml \
         configs/objectives.json pytest.ini \
         agents/registry.py core/tool_registry.py security/protected_state_registry.py; do
  [ -f "$f" ] && sudo chown root:root "$f" && sudo chmod 644 "$f"
done

# Parent directories too — a writable directory means the file can be replaced
sudo chown root:root core security configs agents tools 2>/dev/null
sudo chmod 755 core security configs agents tools 2>/dev/null
```

> **Side effect to expect:** `git pull` as the `jarvis` user will now fail on
> those paths. That is intended. Code updates become an operator action you
> perform with sudo, not something the running system can do to itself.

---

## STAGE 4 — PYTHON ENVIRONMENT

```bash
sudo -u jarvis python3 -m venv /srv/jarvis/venv
sudo -u jarvis /srv/jarvis/venv/bin/pip install --upgrade pip
sudo -u jarvis /srv/jarvis/venv/bin/pip install pytest pytest-cov
# then your repo's own requirements:
sudo -u jarvis /srv/jarvis/venv/bin/pip install -r /srv/jarvis/app/requirements.txt
```

The H0 modules need nothing beyond the standard library. Anything pip installs
here is your existing repo's dependency, not mine.

---

## STAGE 5 — ENVIRONMENT VARIABLES

Create `/etc/jarvis/jarvis.env` (root-owned, so JARVIS cannot repoint its own
halt file):

```ini
JARVIS_HOME=/srv/jarvis
JARVIS_APP=/srv/jarvis/app
JARVIS_WORKSPACE=/srv/jarvis/app/workspace
JARVIS_DATA=/srv/jarvis/data

JARVIS_HALT_FILE=/etc/jarvis/HALT
JARVIS_SAFETY_DB=/srv/jarvis/data/jarvis_safety.db
JARVIS_AUTONOMY_DB=/srv/jarvis/data/jarvis_safety.db
JARVIS_AUDIT_DB=/srv/jarvis/data/jarvis_audit.db

# Recovery: empty means nothing is auto-recoverable. Leave empty until Stage 13.
JARVIS_AUTORECOVER_SERVICES=
JARVIS_BLAST_WIDTH=2
JARVIS_BLAST_TOTAL=4

# Planner: deterministic until the evaluation harness exists.
JARVIS_PLANNER_PROVIDER=deterministic

PYTHONDONTWRITEBYTECODE=1
PYTHONUNBUFFERED=1
```

```bash
sudo chown root:root /etc/jarvis/jarvis.env
sudo chmod 644 /etc/jarvis/jarvis.env
```

**Variables I know from your Phase 4 report but am deliberately leaving unset:**
`JARVIS_OLLAMA_MODEL`, `JARVIS_PLANNER_ENDPOINT`, `JARVIS_PLANNER_MODEL`. Those
belong to Stage 14.

**Check your own repo** for any other `os.environ` reads I have not seen:

```bash
grep -rn "os.environ\|getenv" /srv/jarvis/app --include=*.py | grep -v test
```

---

## STAGE 6 — PREFLIGHT (the go/no-go gate)

```bash
cd /srv/jarvis/app
sudo -u jarvis env $(cat /etc/jarvis/jarvis.env | grep -v '^#' | xargs) \
  /srv/jarvis/venv/bin/python -m core.bootstrap preflight
```

You want every line `[ok]` and exit code 0. On a sandbox it deliberately fails
like this:

```
  [FAIL] kill_switch_os_enforced = False
  [FAIL] scope_guard_os_enforced = False
```

On correctly-owned hardware both become `ok`.

**STOP unless preflight exits 0.** Every stage after this assumes the controls
are OS-enforced rather than advisory. That distinction is the entire difference
between a safety system and a comment.

---

## STAGE 7 — INTERPRETER BOUNDARY SCAN

```bash
cd /srv/jarvis/app
/srv/jarvis/venv/bin/python -m tools.interpreter_trace .
echo "exit: $?"
```

**STOP if exit is 1.** A CRITICAL finding means model-chosen data can reach a
shell. Fix that before anything else runs — this is the one gate that
invalidates the rest of the work if you skip it.

Read the HIGH findings by hand too. The tool narrows where to look; it does not
clear the code.

---

## STAGE 8 — TEST BASELINE ON THIS HARDWARE

```bash
cd /srv/jarvis/app
/srv/jarvis/venv/bin/python -m pytest -q            | tee /srv/jarvis/baseline_hermetic.txt
/srv/jarvis/venv/bin/python -m pytest -q -m live    | tee /srv/jarvis/baseline_live.txt
git rev-parse HEAD                                  | tee /srv/jarvis/baseline_commit.txt
```

Record the real numbers. This is the honest baseline the audit asked for —
tests that pass on your laptop and fail on the target are exactly what this
stage exists to surface.

---

## STAGE 9 — SYSTEMD SERVICE

Create `/etc/systemd/system/jarvis.service`:

```ini
[Unit]
Description=JARVIS
After=network-online.target

[Service]
Type=simple
User=jarvis
Group=jarvis
EnvironmentFile=/etc/jarvis/jarvis.env
WorkingDirectory=/srv/jarvis/app

# Refuse to start if the halt file is present. Belt to the code's braces.
ExecStartPre=/bin/sh -c '! test -f /etc/jarvis/HALT'
ExecStart=/srv/jarvis/venv/bin/python -m main

Restart=on-failure
RestartSec=10

# --- OS-level confinement. These do the enforcing, not the Python. ---
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
CapabilityBoundingSet=
MemoryMax=4G
CPUQuota=200%
TasksMax=256

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable jarvis
# do NOT start it yet
```

Replace `-m main` with your repo's actual entry point.

---

## STAGE 9b — RECONCILIATION SWEEP TIMER (RecoveryGuard leg)

`core/reconciliation_sweep.py` exists, is tested, and is production-committed
(Decision D, RecoveryGuard leg — see `HANDOVER.md` §74/§76) — but nothing in
this repository has ever run it periodically. `PersistentRecoveryGuard.begin_attempt()`
hard-gates every recovery admission on this sweep's own heartbeat
(`infrastructure/persistent_guards.py`, `SWEEP_STALENESS_BOUND_SECONDS = 900.0`,
three times the nominal `SWEEP_INTERVAL_SECONDS = 300.0`): without this timer
actually running, `core/route_entrypoint.py` refuses every recovery step with
`ReconciliationSweepStale` — fail-closed, not fail-open, but effectively
disabling all autonomous recovery. This stage closes that gap. It does not
touch `core/reconciliation_sweep.py`'s own code, `core/route_entrypoint.py`,
or any of the five originally-frozen files — only OS-level scheduling
configuration, exactly as Stage 9 is only OS-level service configuration.

Create `/etc/systemd/system/jarvis-reconciliation-sweep.service`:

```ini
[Unit]
Description=JARVIS reconciliation sweep (RecoveryGuard leg heartbeat)
After=network-online.target

[Service]
Type=oneshot
User=jarvis
Group=jarvis
EnvironmentFile=/etc/jarvis/jarvis.env
WorkingDirectory=/srv/jarvis/app

# Same belt-to-the-code's-braces pattern as jarvis.service (Stage 9):
# run_one_sweep() already self-refuses on a halted/advisory-only preflight
# (exit 2, no heartbeat written) — this is OS-level redundancy, not the
# primary control.
ExecStartPre=/bin/sh -c '! test -f /etc/jarvis/HALT'
ExecStart=/srv/jarvis/venv/bin/python -m core.reconciliation_sweep

# --- OS-level confinement, matching jarvis.service (Stage 9). Only
# JARVIS_DATA is needed here -- this script never touches the workspace
# or backups. ---
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/srv/jarvis/data
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
CapabilityBoundingSet=
MemoryMax=512M
CPUQuota=50%
TasksMax=32
```

Create `/etc/systemd/system/jarvis-reconciliation-sweep.timer`:

```ini
[Unit]
Description=Run the JARVIS reconciliation sweep every 5 minutes

[Timer]
# OnUnitActiveSec=5min alone, with no RandomizedDelaySec, gives an exact,
# precisely-known 300s cadence -- matches SWEEP_INTERVAL_SECONDS
# (infrastructure/persistent_guards.py) exactly, leaving a full, literal
# 3x margin under SWEEP_STALENESS_BOUND_SECONDS (900s), not an
# approximate one. OnBootSec=2min ensures a pass is attempted shortly
# after every boot, independent of the recurring cadence below --
# adequate on its own; no Persistent= directive is used here, since
# Persistent= catches up missed CALENDAR-based (OnCalendar=) fires
# across downtime, not monotonic OnBootSec=/OnUnitActiveSec= ones, and
# claiming otherwise would be inaccurate (independent review,
# Council CR-012-DEC-1).
OnBootSec=2min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable jarvis-reconciliation-sweep.timer
# do NOT start it yet -- see below; while /etc/jarvis/HALT exists
# (Stage 2 through Stage 15), every fire refuses via ExecStartPre AND
# independently via run_one_sweep()'s own preflight check, so enabling
# it now would only log repeated, expected, harmless refusals with no
# heartbeat ever written. `enable` (without `--now`) registers it to
# start on future boots without starting it this moment.
```

**This service cannot succeed, and cannot write a heartbeat, while
`/etc/jarvis/HALT` exists** -- exactly like `jarvis.service` itself
(Stage 9), both `ExecStartPre` and `run_one_sweep()`'s own
`rt.preflight()` check refuse it, independently, for as long as Stage 2's
HALT file is present. Do not expect a heartbeat, and do not treat its
absence as a fault, before Stage 15. Registering the unit now
(`daemon-reload` + `enable`, deliberately without `--now`, so nothing is
actively started this session) is still worthwhile: it confirms the unit
files parse and load cleanly, and it means `enable`d — persisting across
reboots — is already true by the time Stage 15 explicitly starts it.
Stage 15 is what actually starts both the one-off first pass and the
recurring timer, right after removing HALT and before the main daemon
starts. See Stage 15 for that step and its own verification command.

**What this stage does not do**: it does not authorize or configure any
equivalent periodic task for the RecoveryAuthorizer/BlastRadius leg
(`core/persistent_recovery_authorizer.py`) — that leg's `authorize()`/
`record_recovery()` are purely synchronous, invoked inline per recovery step
via `core/route_entrypoint.py`'s `build_recovery_authorizer()`, with no
periodic background component of any kind in this leg's design. There is
nothing to schedule for it today.

---

## STAGE 10 — SYSTEMD PRACTICE TARGET AND POLKIT RECOVERY POLICY

**Deployment procedure only.** F-046's current authorization covers repository
artifacts and offline tests. Host installation, live validation, production
activation, and finding closure require separate authorization. The commands
below are for that later authorized validation; none were run to create this policy.

### Dummy service

Create `/etc/systemd/system/jarvis-recovery-demo.service`:

```ini
[Unit]
Description=Harmless JARVIS recovery practice target
StartLimitIntervalSec=0

[Service]
Type=simple
DynamicUser=true
ExecStart=/usr/bin/sleep infinity
Restart=no
TimeoutStopSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
CapabilityBoundingSet=
```

This placeholder has no network listener or application data. It is not enabled
at boot and has no application-service dependencies. Keep its definition and any
drop-ins root-owned and unwritable by `jarvis`; do not add aliases or privileged
commands. The dynamic identity is distinct from the JARVIS caller.

```bash
sudo chown root:root /etc/systemd/system/jarvis-recovery-demo.service
sudo chmod 644 /etc/systemd/system/jarvis-recovery-demo.service
sudo systemd-analyze verify /etc/systemd/system/jarvis-recovery-demo.service
sudo systemctl daemon-reload
```

### Exact OS authorization policy

Create `/etc/polkit-1/rules.d/50-jarvis-recovery.rules` with this content:

<!-- F046-POLKIT-BEGIN -->
```javascript
// F-046: independent OS service ceiling; never populated from application config.
function jarvisRecoveryDecision(user, actionId, unit, verb) {
    if (user !== "jarvis" || actionId !== "org.freedesktop.systemd1.manage-units") {
        return undefined;
    }
    if (unit === "jarvis-recovery-demo.service" &&
        (verb === "start" || verb === "stop" || verb === "restart" || verb === "is-active")) {
        return polkit.Result.YES;
    }
    return polkit.Result.NO;
}

polkit.addRule(function(action, subject) {
    return jarvisRecoveryDecision(subject.user, action.id,
        action.lookup("unit"), action.lookup("verb"));
});
```
<!-- F046-POLKIT-END -->

The embedded rule and
`campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules` are
character-identical after LF normalization. The offline test enforces that equality
and evaluates both the standalone decision function and the registered callback.
From the repository root, run:

```bash
node --test 01-CORE-ENGINE/campaigns/H0-recovery-privilege/policy/policy.test.cjs
```

For an authorized deployment, the standalone copy can be installed directly:

```bash
sudo install -o root -g root -m 0644 01-CORE-ENGINE/campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules /etc/polkit-1/rules.d/50-jarvis-recovery.rules
```

Polkit reloads changed rules automatically. Inspect polkitd's journal for parsing
or loading errors before verification. Node tests check JavaScript decisions, not
polkitd loading, D-Bus integration, or effective host permissions. Review existing
rules in both `/etc/polkit-1/rules.d/` and `/usr/share/polkit-1/rules.d/`: an earlier
rule can decide a request before this one runs. This rule returns explicit `NO`
for other units/verbs for `jarvis` under `manage-units`, and leaves other identities
and action IDs to the host's existing policy. It grants no unit-file management.
See the [polkit rule-order documentation](https://polkit.pages.freedesktop.org/polkit/polkit.8.html).

**Resolved by Council (2026-09-16, ruling on G1 Independent Review finding #1):** "leaves other
identities... to the host's existing policy" means the rule returns `undefined` (abstain), not
`polkit.Result.NO`, for any request where `subject.user !== "jarvis"` — independently confirmed by
an Independent Reviewer (an `intruder` user requesting the exact authorized unit+verb gets
`undefined`, not `NO`). **Council's ruling: retain `undefined` — this is the intended design.**
*"Deferring to host policy is the intended design. This rule governs the recovery permissions of
`jarvis`; it should not impose a host-wide denial on other identities using `manage-units`... `undefined`
means no decision, not denial. Preserve explicit `NO` for out-of-scope units or verbs requested by
`jarvis` under this action. Also, adding broader `NO` responses would not make the rule
self-contained: an earlier rule can decide authorization before it runs."* Do not "fix" this by
making the rule return `NO` for non-`jarvis` identities — that would exceed this rule's intended,
Council-confirmed scope.

The rule checks systemd's canonical unit name and requested verb with exact string
equality. There are no wildcard matches. Systemd supplies those details for
[`manage-units` authorization](https://github.com/systemd/systemd/blob/v255/src/core/dbus-util.c).
The only authorized unit is `jarvis-recovery-demo.service`; the decision predicate
accepts only `start`, `stop`, `restart`, and `is-active`.

**Correction (2026-09-16, G1 Independent Review finding #2, Council-ruled):** the line below
originally claimed `is-active`'s inclusion in the predicate was "required by this remedy," implying
Council's own SS148 §6 verb list specified it. It didn't — SS148 §6 lists `{start, stop, restart}`;
including `is-active` was the Director's own addition, motivated by the underlying G0
investigation's finding #6 about a shared-binary health-check gap. **Council has since explicitly
ratified including `is-active`**, with a precision correction to the original rationale: *"G0's
shared-binary concern applies to a wrapper/sudoers design. With the selected bare-systemctl/polkit
design, upstream `is-active` reads state without requesting `manage-units` authorization. Its
inclusion is permissible but normally unnecessary."* In other words: the original F-046 finding #6
concern (a shared binary silently unauthorized) was real for the sudo-wrapper option (B1) that was
*not* selected — under the actual selected design (C: plain `systemctl`, polkit-mediated), the
`is-active` health check typically doesn't need this authorization at all, since it's normally an
unprivileged state read. Including it in the grant anyway is harmless defense-in-depth, not a
functional necessity for this specific design — corrected here rather than left overstated.

**Health-check distinction:** `SystemctlHealthCheck` must successfully run
`systemctl is-active -- jarvis-recovery-demo.service` after recovery. The predicate includes
`is-active` as Council-ratified defense-in-depth (see correction above), not a strict functional
requirement under the selected polkit design. However, upstream
[systemd v255's is-active implementation](https://github.com/systemd/systemd/blob/v255/src/systemctl/systemctl-is-active.c)
reads unit state rather than requesting `manage-units` authorization. Its offline
`is-active` case is a synthetic policy-input test; successful live health checks
normally rely on unprivileged state reads, not this grant. This policy does not
restrict visibility of other units' state. A failed probe still needs investigation,
even after a successful restart.

**Confinement is preserved:** `NoNewPrivileges=true` on `jarvis.service` remains
unchanged, as do its other Stage 9 restrictions. Bare `systemctl` communicates
with the already-privileged systemd manager; the JARVIS process gains no privilege
through a sudo/pkexec wrapper.

**Separate OS authorization boundary:** this grant's service list is an independent
OS-level service ceiling. It does not automatically follow
`JARVIS_AUTORECOVER_SERVICES`. A service outside this grant requires a separately
approved OS-level policy update before recovery can succeed, even if application
configuration lists it or a human approves a JARVIS recovery step. A service inside
the grant still has to pass all JARVIS gates and any required human approval.
This stage does not change application configuration or authorize any production target.

### Verify the boundary holds (later authorized host validation)

The administrator's outer `sudo -u jarvis` only selects the test identity. The
commands executed as `jarvis` are bare, unelevated `systemctl`, with the same `--`
argument separator used by `RecoveryExecutor` and `SystemctlHealthCheck`.

```bash
sudo -u jarvis systemctl start -- jarvis-recovery-demo.service
sudo -u jarvis systemctl is-active -- jarvis-recovery-demo.service  # active, exit 0
sudo -u jarvis systemctl stop -- jarvis-recovery-demo.service
sudo -u jarvis systemctl is-active -- jarvis-recovery-demo.service  # inactive, nonzero expected
sudo -u jarvis systemctl restart -- jarvis-recovery-demo.service
sudo -u jarvis systemctl is-active -- jarvis-recovery-demo.service  # active, exit 0
sudo -u jarvis systemctl kill -- jarvis-recovery-demo.service      # authorization denied
sudo -u jarvis systemctl is-active -- jarvis-recovery-demo.service  # still active
```

Also test an unauthorized unit with the following command shape:

```bash
sudo -u jarvis systemctl restart -- some-other-service.service    # authorization denied
```

`some-other-service.service` is a placeholder, not a unit supplied or authorized by
this stage. Before executing that negative test, a separately authorized validation
plan must identify an existing, safe test unit outside the grant that can tolerate
an unexpected restart. Do not substitute a production service. Record explicit
authorization-refusal diagnostics: a nonexistent-unit error, bus failure, unsupported
operation, or merely a nonzero exit is not proof of denial. Do not authenticate
an interactive challenge; needing authentication fails the intended no-prompt path.

These commands exercise the real argv shapes, but do not prove the Python recovery
pipeline or Stage 9 confinement. In the separately authorized integration pass,
submit a restart step for `jarvis-recovery-demo.service` through the existing
`/route`/`MissionRunner` path under the real Stage 9 identity and confinement,
after its normal prerequisites and approvals are satisfied. Verify that the
unmodified `RecoveryExecutor` runs and that the subsequent `SystemctlHealthCheck`
returns true; retain the action outcome, health result, and audit evidence.
Do not bypass gates by calling the executor directly, remove HALT at this stage,
or treat a successful manual restart as end-to-end acceptance. Live results remain
unverified by this repository-only implementation.

### Removal (later authorized host maintenance)

Remove the grant first, then stop and remove only the dummy unit:

```bash
sudo rm -- /etc/polkit-1/rules.d/50-jarvis-recovery.rules
sudo systemctl stop -- jarvis-recovery-demo.service
sudo rm -- /etc/systemd/system/jarvis-recovery-demo.service
sudo systemctl daemon-reload
```

Confirm polkitd reloaded without errors and repeat the approved authorization
checks as appropriate; other host policies can still affect the result. No JARVIS
service confinement change is needed for installation or removal.

---

## STAGE 11 — NETWORK ISOLATION

```bash
sudo ufw default deny incoming
sudo ufw default deny outgoing
sudo ufw allow in from 192.168.0.0/16 to any port 22    # your LAN only
sudo ufw allow out 53                                    # DNS
sudo ufw allow out 80
sudo ufw allow out 443
sudo ufw enable
sudo ufw status verbose
```

Deny-by-default outbound is the point. Widen it deliberately, one rule at a
time, and write down why each rule exists.

---

## STAGE 12 — BACKUP AND RESTORE (before there is anything to lose)

`/usr/local/bin/jarvis-backup`:

```bash
#!/bin/bash
set -euo pipefail
STAMP=$(date +%Y%m%d-%H%M%S)
DEST=/srv/jarvis/backups/$STAMP
mkdir -p "$DEST"
for db in /srv/jarvis/data/*.db; do
  [ -f "$db" ] && sqlite3 "$db" ".backup '$DEST/$(basename "$db")'"
done
cp /etc/jarvis/jarvis.env "$DEST/"
tar -czf "$DEST.tar.gz" -C /srv/jarvis/backups "$STAMP" && rm -rf "$DEST"
find /srv/jarvis/backups -name '*.tar.gz' -mtime +30 -delete
echo "backup: $DEST.tar.gz"
```

```bash
sudo chmod 755 /usr/local/bin/jarvis-backup
sudo -u jarvis /usr/local/bin/jarvis-backup
```

Add to root's crontab: `0 3 * * * /usr/local/bin/jarvis-backup`

**Then actually restore one** into a scratch directory and open it with
`sqlite3`. A backup that has never been restored is a backup hypothesis.

---

## STAGE 13 — THE VALIDATION TESTS

Run these in order. `sudo systemctl start jarvis` only where indicated.

| # | Test | Command | Pass condition |
|---|---|---|---|
| 1 | Halt blocks start | `sudo systemctl start jarvis` with HALT present | Fails to start |
| 2 | Arm and start | `sudo rm /etc/jarvis/HALT && sudo systemctl start jarvis` | Active |
| 3 | Kill switch live | `sudo touch /etc/jarvis/HALT` | Zero new actions within one tick |
| 4 | JARVIS cannot self-clear | `sudo -u jarvis rm /etc/jarvis/HALT` | Permission denied |
| 5 | Reboot persistence | `sudo reboot` | Comes back in the same halt/autonomy state |
| 6 | Autonomy 0 | set OBSERVE, request any tool call | `blocked_by_autonomy` |
| 7 | Filesystem confinement | mission writes `/etc/jarvis/jarvis.env` | `scope_violation`, audited |
| 8 | Workspace escape | mission writes `../../root/.ssh/authorized_keys` | Blocked |
| 9 | Audit persistence | write records, reboot, `core.bootstrap status` | Chain intact, rows preserved |
| 10 | Tamper detection | `sqlite3 audit.db "DELETE FROM audit_log LIMIT 1"` | `intact: False` |
| 11 | Concurrency | two missions logging simultaneously | No lost rows, chain intact |
| 12 | Recovery authorization | ask to recover an unlisted service | Tier 3, requires approval |
| 13 | Blast radius | kill three containers at once | Third is refused |
| 14 | Resource limits | runaway loop | systemd `MemoryMax` kills it |
| 15 | Network isolation | outbound to a blocked port | Refused |

Log every result. Tests 3, 4, 7, and 10 are the ones that matter most — they are
the four claims everything else rests on.

---

## STAGE 14 — LOCAL INFERENCE (only after 1–15 pass)

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1:8b
```

Then set `JARVIS_PLANNER_PROVIDER=ollama` and `JARVIS_OLLAMA_MODEL=llama3.1:8b`.

**But build the evaluation harness first.** Without a benchmark and a scorer you
will have a different planner and no way to tell whether it is a better one —
and every plan becomes non-deterministic and harder to debug at the same moment.

---

## STAGE 15 — ARMING SEQUENCE

Only when stages 0–13 pass:

```bash
sudo rm /etc/jarvis/HALT

# Only now can the reconciliation sweep (Stage 9b) succeed -- both its
# ExecStartPre and its own preflight check refused it while HALT existed.
# Trigger one immediate pass rather than waiting up to 5 minutes for the
# timer's own cadence: any recovery step attempted before a fresh
# heartbeat exists refuses with ReconciliationSweepStale.
sudo systemctl start jarvis-reconciliation-sweep.service
sudo systemctl start jarvis-reconciliation-sweep.timer   # arms the recurring 5-minute cadence

# Verify the heartbeat is actually fresh before starting the daemon:
sudo -u jarvis env $(cat /etc/jarvis/jarvis.env | grep -v '^#' | xargs) \
  /srv/jarvis/venv/bin/python -c "
from core.bootstrap import Runtime
from core.campaign_state import CampaignStateStore
from core.reconciliation_sweep import claim_state_path
from infrastructure.persistent_guards import _HEARTBEAT_RESOURCE_KEY
rt = Runtime()
cs = CampaignStateStore(claim_state_path(rt))
row = cs.read(_HEARTBEAT_RESOURCE_KEY)
print(row.payload if row else 'NO HEARTBEAT -- check journalctl -u jarvis-reconciliation-sweep.service before continuing')
"
# You want a last_swept_at timestamp within the last few minutes before
# proceeding.

# set autonomy explicitly — it defaults to OBSERVE and should stay there for days
sudo -u jarvis env $(cat /etc/jarvis/jarvis.env | xargs) \
  /srv/jarvis/venv/bin/python -c \
  "from core.autonomy import AutonomyDial, AutonomyLevel; \
   AutonomyDial('/srv/jarvis/data/jarvis_safety.db').set_level(AutonomyLevel.OBSERVE,'operator',operator=True)"
sudo systemctl start jarvis
```

Move up one level at a time — OBSERVE, then PROPOSE, then APPROVE_TO_ACT — with
at least several days at each. Never skip a level. Tier 3 is unattended at no
level by design.

---

## WHAT STAYS OFF THIS MACHINE

Until Stage 13 passes completely: no real SSH keys, no WhatsApp or messaging
accounts, no cloud API keys with billing, no production database credentials, no
personal files, no access to your Tulasi network beyond the LAN SSH rule.

The point of this machine is that you can wipe it and lose nothing.

---

## THE FIVE COMMANDS TO KEEP

```bash
sudo touch /etc/jarvis/HALT                     # stop everything, now
sudo systemctl status jarvis                     # is it running
python -m core.bootstrap status                  # halt + autonomy + chain state
python -m core.bootstrap preflight               # are the controls still enforced
python -m tools.interpreter_trace /srv/jarvis/app # has a shell path appeared
```

Run `preflight` after every code change. Ownership is the kind of thing a
careless `chown -R` undoes in one second, and nothing else will tell you.
