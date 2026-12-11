# OWNER-CHECKLIST: Night Shift on the laptop (for Aditya)

**Everything in this file is UNVERIFIED-ON-HOST.** The scripts were written on a host with no
virtualization, no WSL2 and no Docker. Only their dry runs and refusals have ever executed.
Each step below carries the label again so that no line is read as proven.

Owner decisions behind this: 33 and 34 (kernel in a dedicated WSL2 distro, W1-W5, W9), 40 (Docker
Engine or Podman inside WSL2, rootless by default), 44 (unit of record
`deploy/systemd/jarvis-platform.service`), 45 (ready-to-run host scripts). Second-person check:
pending (Javed).

Rules that hold at every step:

- Run every script with `--dry-run` (PowerShell: `-DryRun`) first and read the output.
- No script here removes `/etc/jarvis/HALT`, raises autonomy, or enables the JARVIS daemon.
  Those are your decisions, by hand.
- Limit of WSL2 (W4): any program of your Windows user can run `wsl -u root` and become root in
  the distro. Protection is against the Linux `jarvis` account only.
- Say "sandbox-enforced (tested config)" only after AC2 passes on this host. Never "OS-enforced".

## Two blockers no script here removes

1. **B6 safety enrollment (runbook Stage 5b) is a STOP** until a reviewed enrollment command
   exists (owner Decision 20). Without it the kill switch fails closed and the daemon runs no
   mission, even with HALT removed.
2. **F-093 / F-094** still block deployment, and strict preflight must say GO (roadmap WP-01).

Steps 1 to 7 can be done now. Step 8 (start the daemon) works only when both blockers are
cleared by their own reviewed changes. Do not work around them.

## Steps, in order

### 1. Enable virtualization with a second boot entry [UNVERIFIED-ON-HOST]

Elevated PowerShell, one command at a time (design note WSL2-KERNEL-DESIGN-1210, section 4).
VirtualBox guests froze under the Windows hypervisor on this laptop, so the default entry
stays "hypervisor off" for the Gate B VMs.

```powershell
bcdedit /enum "{current}"
dism /online /get-featureinfo /featurename:VirtualMachinePlatform
bcdedit /copy "{current}" /d "Windows 11 - WSL2 (hypervisor on)"
# it prints the new {GUID}; use it in the next line
bcdedit /set "{GUID}" hypervisorlaunchtype auto
bcdedit /set "{current}" hypervisorlaunchtype off
bcdedit /timeout 10
```

Only if `VirtualMachinePlatform` showed Disabled:
`dism /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart`.
Reboot, pick "Windows 11 - WSL2 (hypervisor on)". Check: `systeminfo | findstr /i hypervisor`
says a hypervisor has been detected. Undo: `bcdedit /delete "{GUID}"`.

### 2. Create the distro: `New-JarvisKernelDistro.ps1` [UNVERIFIED-ON-HOST]

Normal (not elevated) PowerShell, from the repository root. Get an Ubuntu 24.04 WSL rootfs tar
and its SHA-256 from the publisher's page first (the one image download allowed by W3).

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\wsl\New-JarvisKernelDistro.ps1 -RootfsTar <rootfs.tar.gz> -RootfsSha256 <sha256> -RepoPath <repo> -Commit <reviewed sha> -DryRun
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\wsl\New-JarvisKernelDistro.ps1 -RootfsTar <rootfs.tar.gz> -RootfsSha256 <sha256> -RepoPath <repo> -Commit <reviewed sha>
```

It refuses if no hypervisor is running, if `jarvis-kernel` already exists, or if the location
overlaps another distro. It never touches the other distros or the VirtualBox VMs.
Check at the end: PID 1 is `systemd`, `/mnt/c` is gone, interop is off. Then set the admin
password: `wsl.exe -d jarvis-kernel -u root -- passwd jadmin`.

### 3. Provision: `provision-jarvis-kernel.sh` [UNVERIFIED-ON-HOST]

```powershell
wsl.exe -d jarvis-kernel -u root -- bash /root/jarvis-stage/src/deploy/wsl/provision-jarvis-kernel.sh --dry-run
wsl.exe -d jarvis-kernel -u root -- bash /root/jarvis-stage/src/deploy/wsl/provision-jarvis-kernel.sh
```

Network: `apt-get` and `pip` (pinned files only). Result: account `jarvis`, `/etc/jarvis` and
`/srv/jarvis` laid out per the runbook, root-owned app and venv, the unit of record installed
(not enabled, not started), and **the host HALTED**. The venv file is hash-locked (2026-12-11:
`anthropic==2.19.0`, `pytest==9.2.0` and dependencies) and pip runs with `--require-hashes`.

### 4. Container engine: `install-docker-in-wsl.sh` [UNVERIFIED-ON-HOST]

Inside the distro, as root (`wsl.exe -d jarvis-kernel -u root`):

```bash
bash /root/jarvis-stage/src/deploy/nightshift/install-docker-in-wsl.sh --dry-run
bash /root/jarvis-stage/src/deploy/nightshift/install-docker-in-wsl.sh
```

The last line must read `ENGINE ENFORCEMENT STATUS: ROOTLESS`. `ADVISORY` or `UNVERIFIED`
(exit 5) means stop and review: with a rootful engine the kill switch is advisory.
Anything other than `ROOTLESS` also makes every tier-1 sandboxed test run refuse (Council S2).
Open points to watch: whether the Ubuntu `docker.io` package ships `dockerd-rootless.sh`;
whether memory/cpu/pids limits work rootless under WSL2; whether the container user can write
the task worktree (rootless Docker has no keep-id; see `deploy/sandbox/README.md`).

### 5. Sandbox image: `build-sandbox-image.sh` [UNVERIFIED-ON-HOST]

The base image is digest-pinned and pytest is hash-locked (2026-12-11, review pending); the
script still refuses an unpinned base. Then:

```bash
bash /root/jarvis-stage/src/deploy/nightshift/build-sandbox-image.sh --dry-run
bash /root/jarvis-stage/src/deploy/nightshift/build-sandbox-image.sh
```

It records the image id in `/etc/jarvis/jarvis-sandbox-image.env`.

### 6. Claude key and spending cap [UNVERIFIED-ON-HOST]

Inside the distro, as root. Type the key in the editor; do not paste it into a PowerShell pipe
and do not put it in the repository.

```bash
install -o root -g root -m 0600 /dev/null /etc/jarvis/jarvis-secrets.env
nano /etc/jarvis/jarvis-secrets.env        # one line: ANTHROPIC_API_KEY=<your key>
nano /etc/jarvis/jarvis-platform.env       # set the lines below
```

```
JARVIS_PLANNER_PROVIDER=claude
JARVIS_BUDGET_COST_USD=2.00
JARVIS_BUDGET_MAX_COST_USD=5.00
JARVIS_BUDGET_MINUTES=45
JARVIS_BUDGET_MAX_MINUTES=60
```

Also set a monthly spend limit for this key in the Anthropic console: that cap is outside
JARVIS and holds even if JARVIS is wrong. The key file is root-only; the running daemon has the
key in its environment.

### 7. The approved repository and task [UNVERIFIED-ON-HOST]

Give JARVIS its own clone at `/srv/jarvis-repos/<name>`, never your only copy. The clone must be
outside `/srv/jarvis`: the approved-repo deny list always refuses `JARVIS_HOME` and `JARVIS_DATA`.
Do this before the platform unit is verified or started (the unit lists `/srv/jarvis-repos` in
`ReadWritePaths`; `provision-jarvis-kernel.sh` already creates the directory). As root, with your
chosen clone source (a URL or a bundle) in `REPO_SOURCE`:

```bash
install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos
runuser -u jarvis -- git clone "$REPO_SOURCE" /srv/jarvis-repos/approved-repo
chmod 0750 /srv/jarvis-repos/approved-repo
```

Register the exact clone path, as root:

```bash
nano /etc/jarvis/jarvis.env
```

Set this entry. Keep any other paths you have deliberately approved as colon-separated entries,
and keep this setting in `jarvis.env` so later environment files do not override it:

```ini
JARVIS_APPROVED_REPOS=/srv/jarvis-repos/approved-repo
```

Then the Night Shift config, with the same clone path:

```bash
install -o root -g root -m 0644 /root/jarvis-stage/src/deploy/nightshift/nightshift.conf.example /etc/jarvis/nightshift.conf
nano /etc/jarvis/nightshift.conf           # NIGHTSHIFT_REPO, NIGHTSHIFT_GOAL, budgets
```

```ini
NIGHTSHIFT_REPO=/srv/jarvis-repos/approved-repo
```

The directory itself must resolve to the intended clone outside the protected trees. After
editing, run this check as root. It must exit `0` and print
`approved: /srv/jarvis-repos/approved-repo`; anything else means stop and fix step 7:

```bash
bash -c '
  source /root/jarvis-stage/src/deploy/nightshift/lib-nightshift.sh
  ns_load_all_env
  ns_jarvis_py -m jarvis_platform.workspace.approved_repos check /srv/jarvis-repos/approved-repo
'
```

Do not use `approved_repos add` on the host: it refuses on POSIX. The only other approval source
is a root-edited `/etc/jarvis/approved_repos.json` (root:root 0644, root-owned directories); a
daemon-writable `<JARVIS_DATA>/approved_repos.json` is ignored.

### 8. Start the daemon (your decision; needs both blockers cleared) [UNVERIFIED-ON-HOST]

```bash
cd /srv/jarvis/app
set -a; . /etc/jarvis/jarvis.env; set +a
runuser -u jarvis -- /srv/jarvis/venv/bin/python -m core.bootstrap preflight
```

Only on GO, and only if you decide to: remove HALT yourself
(`rm /etc/jarvis/HALT`, as root), then `systemctl start jarvis-platform.service`. Exit codes 2
(preflight refused), 3 (halted), 64 and 78 are not restarted by the unit (Decision 44): read
`journalctl -u jarvis-platform`.

### 9. Acceptance AC1 to AC7: `run-acceptance.sh` [UNVERIFIED-ON-HOST]

```bash
bash /root/jarvis-stage/src/deploy/nightshift/run-acceptance.sh --dry-run
bash /root/jarvis-stage/src/deploy/nightshift/run-acceptance.sh
bash /root/jarvis-stage/src/deploy/nightshift/run-acceptance.sh --include-halt-test
```

The second line leaves AC6 as NOT-RUN. The third runs all seven; AC6 goes last, creates the
real HALT file and **leaves the host HALTED**. Clearing it afterwards is step 8 again. The
table is written to `/var/lib/jarvis-nightshift/acceptance/ACCEPTANCE-<time>.md`. Only "AC1-AC7
ALL PASS" counts; NOT-RUN and FAIL both mean not passed.

After AC6 (and after any night that ends in a HALT) the task worktree under
`/srv/jarvis/data/task_worktrees/<id>` is kept for you. Once HALT is cleared, remove it as root:

```bash
runuser -u jarvis -- git -C /srv/jarvis-repos/approved-repo worktree remove --force <path>
runuser -u jarvis -- git -C /srv/jarvis-repos/approved-repo worktree prune
```

### 10. Enable the nightly timer [UNVERIFIED-ON-HOST]

Only after step 9 shows all seven PASS:

```bash
bash /root/jarvis-stage/src/deploy/nightshift/nightshift-nightly.sh --install-timer --dry-run
bash /root/jarvis-stage/src/deploy/nightshift/nightshift-nightly.sh --install-timer
systemctl enable --now jarvis-nightshift.timer
systemctl list-timers jarvis-nightshift.timer
```

The distro must be running at 01:30 (keep a `wsl.exe -d jarvis-kernel` window open overnight
and boot the "hypervisor on" entry). Whether WSL keeps an idle distro alive is not verified
(W10 is deferred).

### 11. Seven verdicts (AC8) [UNVERIFIED-ON-HOST]

Each morning: read the report named in the newest row of
`/var/lib/jarvis-nightshift/NIGHTS-LOG.md`, check it against the records, then replace
`PENDING` in the "Owner verdict" column with `USEFUL` or `NOT-USEFUL` and add a note.

Before you write the verdict, re-check the root-owned report you read (the file named in the
row) against the records yourself, as root. It must exit `0` and print no `MISMATCH:` line; that
is what "Verify OK" rests on:

```bash
bash -c '
  source /usr/local/lib/jarvis-nightshift/lib-nightshift.sh
  ns_load_all_env
  ns_jarvis_py -m jarvis_platform.report <task id> --verify --report /var/lib/jarvis-nightshift/reports/<date>-task-<task id>.md
'
```

```bash
nano /var/lib/jarvis-nightshift/NIGHTS-LOG.md
bash /usr/local/lib/jarvis-nightshift/nightshift-nightly.sh --streak
```

AC8 is met at 7 consecutive nights with verdict USEFUL and Verify OK. A night that did not run,
failed, or was not useful breaks the run. The verdict is yours; no script writes it. A night
that ended in a HALT leaves its task worktree in place: remove it as in step 9 once HALT is
cleared.

### Back to VirtualBox

Reboot and pick the default entry (hypervisor off) before starting `jarvis-gateb2`.
