# WSL2 read-only probe kit — CONTRACT-B6-R1 §7.4

Files (all in `D:\jarvis-work\wsl2\`):

| File | Purpose |
|---|---|
| `probe-74.sh` | bash probe (LF, no BOM). Runs inside the WSL2 distro as the normal user. |
| `Run-WSL2-Probe.ps1` | Windows-side runner: checks, copies, runs, captures, hashes, summarises. |
| `out\probe-<distro>-<UTC>.txt` (+ `.sha256`) | Captured output, created by the runner. |

Status: **built, never executed.** WSL2 is unavailable until the Hyper-V reboot. The `.ps1` was parse-checked with
the PowerShell parser; the `.sh` was reviewed statically only (no bash was run on this host).

## What it does

For each §7.4 item (`CONTRACT-B6-R1.md` §7.4 lines ~1518-1533, plus ~389, ~2082, ~2102) the probe prints one line

    ITEM|<id>|<PROVEN|ABSENT|UNVERIFIED>|<evidence>

and a raw evidence block per command (`=== RAW BEGIN <label> :: <command>` ... `=== RAW END <label> rc=<n>`).

| ITEM id | Probe |
|---|---|
| KERNEL | `uname -r`, `/proc/version`; notes whether kernel >= 6.5 |
| LSM_LIST, APPARMOR_PRESENT | `/sys/kernel/security/lsm`, `/sys/module/apparmor/parameters/enabled`, `ls /sys/kernel/security/apparmor/`, `aa-status --enabled` if installed |
| APPARMOR_ENFORCEMENT | always UNVERIFIED (presence is not enforcement; no profile is loaded) |
| SO_PEERPIDFD | `python3 -I -B` socketpair `getsockopt(SOL_SOCKET, 77)` (same probe as the VM kit `g00-platform.sh`) |
| CGROUP_V2, CGROUP_EVENTS | `stat -f -c %T /sys/fs/cgroup`; `cgroup.events` of the own cgroup from `/proc/self/cgroup`, else of the first `system.slice/*.service` cgroup |
| KMSG_READABLE | `test -r /dev/kmsg` plus one non-blocking O_RDONLY read; `dmesg_restrict` |
| JOURNALD_RUNNING | `systemctl is-active systemd-journald` |
| KMSG_TO_JOURNAL | `journalctl -k -n 5 --no-pager` (permission errors recorded as evidence) |
| YAMA_PTRACE_SCOPE | `/proc/sys/kernel/yama/ptrace_scope` (>= 1 required; missing or 0 = ABSENT = R1 preflight blocker) |
| SYSTEMD_PID1, SYSTEMD_VERSION | `ps -p 1 -o comm=`, `systemctl --version \| head -1` |
| PYTHON_VERSION, SQLITE_VERSION | `python3 -VV`, `python3 -I -B -c 'import sqlite3;...'` |
| MOUNT_ROOT, MOUNT_SRV, MOUNT_SRV_JARVIS, MOUNT_SRV_JARVIS_SAFETY | `findmnt -n -o TARGET,FSTYPE,OPTIONS --target <path>` for paths that exist |
| PIDFD_POLL | `os.pidfd_open(os.getpid())` + `select.poll` (no events while alive); an immediately-exiting forked child's pidfd signals POLLIN; fdinfo `Pid:` matches |
| SCM_CREDENTIALS_BASIC | AF_UNIX SOCK_SEQPACKET socketpair, `SO_PASSCRED`, explicit and kernel-attached credentials received and equal (pid,uid,gid); forged pid=1/uid=0 send refused |
| SAME_AS_ROOT_ETC_JARVIS, STORE_SELF_BIND, APPARMORPROFILE_DIRECTIVE_BEHAVIOUR, SQLITE_SIDECAR_MODE_OWNER, WRITER_AUTH_REAL_WRITER | always `UNVERIFIED\|needs write-side proof (owner: read-only only, Decision 58)` |

## Read-only guarantee

`probe-74.sh` runs under `set -u` and writes nothing except its stdout: no files or temp files, no `sudo`, no
`systemctl start/stop/enable`, no sysctl writes, no package installs, no network, no AppArmor profile loads. The python
checks run with `-I -B` and use only in-process socketpairs, pidfds and one short-lived forked child that exits at once.
It never needs or uses root.

The runner's only distro-side writes are: `cp` of the probe to `/tmp/probe-74-<UTC>.sh` (hash-checked against the
host copy) and `rm -f` of that copy afterwards. On the Windows side it writes only under `D:\jarvis-work\wsl2\out\`.
It never passes `-u root`, refuses if the run user's `id -u` is 0, and never creates, imports or configures a distro.

## How to run (after the Hyper-V reboot, once `jarvis-kernel` exists)

Creating the `jarvis-kernel` distro, its default non-root user and `systemd=true` in `/etc/wsl.conf` are separate
owner-approved steps; this kit does none of them.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File D:\jarvis-work\wsl2\Run-WSL2-Probe.ps1 -Distro jarvis-kernel
# optional: -User <non-root name>
```

Without `-Distro` (or with a distro that is not installed) it prints `wsl -l -v` and stops. Output goes to
`D:\jarvis-work\wsl2\out\probe-jarvis-kernel-<UTC>.txt` with a `.sha256` next to it, and a table of ITEM lines is
printed.

## Mapping results into PR #94 (B6 R1, `b6r1/integration-final`)

The §7.4 list says these stay **UNVERIFIED on WSL2 until their own proof**. A read-only probe can only establish the
platform prerequisites, so:

- **ABSENT is final evidence.** Record it in PR #94's WSL2/target table as ABSENT with the raw block:
  - APPARMOR_PRESENT ABSENT → "AppArmor ABSENT on WSL2; arming needs a separately approved configuration (O-5)".
  - SO_PEERPIDFD ABSENT → "no heartbeat ever on WSL2; recovery stays disabled".
  - YAMA_PTRACE_SCOPE ABSENT → "R1 preflight blocker: no GO on WSL2" (§9.2 item 16).
  - CGROUP_EVENTS ABSENT/UNVERIFIED → "verify-stopped fails closed".
  - JOURNALD_RUNNING / KMSG_TO_JOURNAL not PROVEN → "tripwire degraded (DENIED transport)".
  - SYSTEMD_PID1 ABSENT → none of the units can run; owner must enable systemd first.
- **PROVEN means prerequisite present, not the contract item proven.** Record as "prerequisite observed (read-only
  probe, <file>, sha256 <hash>); item stays UNVERIFIED until its own proof". In particular SCM_CREDENTIALS_BASIC and
  PIDFD_POLL do not prove writer authentication (CQ-2, A16 under real socket activation, C-T9 impostor) or cross-uid
  sweep admission (§~389); APPARMOR_PRESENT does not prove enforcement; KMSG_TO_JOURNAL does not prove AppArmor DENIED
  lines reach the journal.
- **Write-side items** stay `UNVERIFIED (needs write-side proof; owner: read-only only, Decision 58)`. Any write-bearing
  step needs explicit host-specific authorization and human execution with HALT asserted (Council Q5). V9 never runs on
  WSL2.
- ENFORCED on WSL2 means "against the `jarvis` uid inside the distro" only (`wsl -u root` and Windows-side VHDX
  access bypass DAC; Decision 34 W4). Quote this caveat next to any PROVEN line.
- Cite the output file name and its SHA-256 from the `.sha256` file in the PR comment or record; paste the ITEM table,
  not a summary of it.
