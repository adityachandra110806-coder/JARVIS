# deploy/wsl

Laptop setup path for JARVIS on Windows via WSL2: one dedicated Ubuntu 24.04 distro named
`jarvis-kernel` at `D:\wsl\jarvis-kernel` (owner Decision 34, W1-W5, W8, W9). None of these
scripts has been run (no WSL2 on the builder host).

- `setup-wsl.ps1` (Windows): read-only checks by default: `wsl.exe` present, a hypervisor
  running (`Win32_ComputerSystem.HypervisorPresent`), the dedicated distro registered (HKCU
  `Lxss` key; WSL is not started). With no hypervisor it explains the second-boot-entry
  approach (W2) and prints the `bcdedit` commands as text; it never runs `bcdedit`/`dism`,
  never enables a feature, never downloads. Refuses `Ubuntu`/`Ubuntu-24.04` and any other
  already-registered distro that is not exactly `jarvis-kernel` (W3: fresh distro).
  The only change it can make is `-Import -ImageTar <path you give>` (asks first).
  `-CheckOnly` makes no changes at all.
- `bootstrap-in-wsl.sh` (inside the distro, as a normal sudo user): creates the `jarvis`
  account and checks it (system UID range, nologin, own group, locked), STOPs if `sudo -l -U jarvis`
  lists a grant or is inconclusive and otherwise asks for a second YES; the root-owned
  `/etc/jarvis` + `/srv/jarvis` layout of runbook Stage 2, including the B6 store
  `/srv/jarvis/safety` `root:jarvis 1770` and `/var/lib/jarvis-interlock` `root:root 0700`;
  HALT as a real single-link `root:root 0644` file (touch + chown + chmod, never `ln -s`,
  Decision 13); then read-only checks that STOP loudly: exact owners/modes, same mount and
  device as `/` (also `/var`, `/var/lib`, the interlock dir), no POSIX ACLs, `jarvis` cannot
  remove HALT or write in `/etc/jarvis`.
  It copies the app root-owned (first install only; redeploys use runbook Stage 3), the env
  files and `/etc/wsl.conf` (all taken from the reviewed COMMIT with `git archive`/`git show`,
  never the working tree; CR or a BOM refuses), and a root-owned venv as in runbook Stage 4.
  A differing `/etc/wsl.conf` is shown, backed up with a timestamp, and replaced only on YES. It does NOT do
  runbook Stage 5b (B6 enrollment is a STOP, Decision 20): the kernel stays halted, and the
  script says so. Installs/starts no unit.
- `wsl.conf.template` (W4): `systemd=true`, interop off, `appendWindowsPath=false`,
  automount off, non-root default user. Its header discloses the `wsl -u root` gap.
- `copy-api-token.ps1` (Windows): copies `/srv/jarvis/data/api_token` from the distro to
  `%LOCALAPPDATA%\JARVIS\api_token` for the desktop app. It writes the raw token bytes with a
  .NET FileStream (no BOM, no CRLF, no newline) into a new file whose ACL is protected: only you
  and SYSTEM, nothing inherited (an existing file is replaced, a link there is refused). A PowerShell `>` redirect would
  add a BOM and CRLF, and the app's `read_token` refuses a BOM. It reads the token through
  `wsl -u root` (the gap below). Then set the app's Settings "Token file path" to that file.

Halted UX (W9): `jarvis-platform.service` keeps its `ExecStartPre` HALT refusal, so while HALT
exists the daemon and its API do not run at all. The desktop app and the phone page then show
"daemon not running: check HALT on the host" (API unreachable). They cannot see the host, so
this is a hint; HALTED is shown only when the running daemon reports it.

IMPORTANT: kernel enforcement (root-owned HALT file, file ownership the daemon cannot
change) holds only inside Linux/WSL2, on the Linux filesystem (ext4). On native Windows
or under /mnt/c, ownership is not enforced and JARVIS reports ADVISORY. Verify with
`deploy/check/enforcement-check.sh`. Deployment remains blocked by F-093/F-094.

## Limit of WSL2 enforcement (read this)

Inside the distro, the `jarvis` account cannot remove `/etc/jarvis/HALT` or edit the
governance files. That boundary stops at the Linux side. On the Windows side, ANY process
running as your Windows user can run `wsl.exe -u root` and become root in the distro
without a password. Such a process can delete HALT, edit `/etc/jarvis/jarvis.env`, or
change file ownership.

So on a laptop:

- "ENFORCED" from the check means: enforced against the Linux `jarvis` account. It does
  not mean enforced against software running in your Windows session.
- Anything JARVIS can start on the Windows side (a tool that launches a Windows program,
  for example through `/mnt/c` or `*.exe` interop) is outside the boundary. Keep Windows
  interop off for the distro if you rely on the halt:
  `/etc/wsl.conf` -> `[interop]` `enabled=false`, `appendWindowsPath=false`.
- This is not fixed here and cannot be fixed from inside the distro. A real server
  (or a VM with its own login) does not have this gap.

HARDWARE_RUNBOOK.md has no WSL stage; this folder is a convenience path, not a governed
procedure.

## Night Shift host scripts (index)

Ready-to-run host scripts for Night Shift (owner Decisions 34, 40, 44, 45), all
UNVERIFIED-ON-HOST: `New-JarvisKernelDistro.ps1` (create the distro, hardened wsl.conf) and
`provision-jarvis-kernel.sh` (as root: layout, pinned venv, unit of record) are in this folder;
the rest and the ordered owner steps are in `deploy/nightshift/` (start with
`OWNER-CHECKLIST.md`).
