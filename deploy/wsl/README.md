# deploy/wsl

Laptop setup path for JARVIS on Windows via WSL2 (Ubuntu-24.04).

- `setup-wsl.ps1` (Windows): detects or installs the distro. Echoes each command and asks
  for confirmation; no silent changes. Prints the next manual steps.
- `bootstrap-in-wsl.sh` (inside WSL): creates the `jarvis` user and the root-owned
  `/etc/jarvis` + `/srv/jarvis` layout (runbook Stages 1-5), a root-owned venv and the
  requirements. Asks for YES first. Installs/starts no unit.

IMPORTANT: kernel enforcement (root-owned HALT file, file ownership the daemon cannot
change) is real only inside Linux/WSL2, on the Linux filesystem (ext4). On native Windows
or under /mnt/c, ownership is not enforced and JARVIS reports ADVISORY. Verify with
`deploy/check/enforcement-check.sh`. Deployment remains blocked by F-093/F-094.