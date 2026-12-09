# deploy/wsl

Laptop setup path for JARVIS on Windows via WSL2 (Ubuntu-24.04). Neither script has been
run (no WSL2 on the builder host).

- `setup-wsl.ps1` (Windows): detects or installs the distro. Echoes each command and asks
  for confirmation; no silent changes. Prints the next manual steps.
- `bootstrap-in-wsl.sh` (inside WSL): creates the `jarvis` user and the root-owned
  `/etc/jarvis` + `/srv/jarvis` layout (runbook Stages 1-5), a root-owned venv and the
  requirements. Asks for YES first. Installs/starts no unit. It leaves JARVIS HALTED
  (root-owned `/etc/jarvis/HALT`, as the runbook does) and stops if the `jarvis` user can
  remove that file or write in `/etc/jarvis`.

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
