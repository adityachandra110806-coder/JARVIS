#!/usr/bin/env bash
# Run INSIDE Ubuntu-24.04 WSL2 as a sudo-capable user (not root). Layout per HARDWARE_RUNBOOK.md
# Stages 1-5. Does NOT install or start any JARVIS unit (F-093/F-094). Prints each command first.
# Never run on this repo's hosts so far (no WSL2 was available to the builder).
set -euo pipefail
APP_SRC="${1:-}"   # optional: path of the repo checkout to copy into /srv/jarvis/app
run() { echo "+ $*"; "$@"; }

if [ "$(id -u)" -eq 0 ]; then echo "Run as a normal sudo user, not root." >&2; exit 1; fi
echo "This will create the jarvis user and the root-owned /etc/jarvis + /srv/jarvis layout."
echo "JARVIS will start HALTED (root-owned /etc/jarvis/HALT), as in the runbook."
read -r -p "Type YES to continue: " ans; [ "$ans" = "YES" ] || { echo aborted; exit 1; }

run sudo apt-get update
run sudo apt-get install -y python3 python3-venv python3-pip git sqlite3 curl jq

if ! getent passwd jarvis >/dev/null; then
  if getent group jarvis >/dev/null; then echo 'STOP: jarvis group exists without account' >&2; exit 1; fi
  run sudo useradd --system --user-group --create-home --home-dir /home/jarvis --shell /usr/sbin/nologin jarvis
fi

run sudo mkdir -p /etc/jarvis
run sudo chown root:root /etc/jarvis
run sudo chmod 755 /etc/jarvis
run sudo install -d -o root -g root -m 0755 /srv /srv/jarvis
run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups

if [ ! -f /etc/jarvis/jarvis.env ]; then
  TPL="${APP_SRC:+$APP_SRC/01-CORE-ENGINE/deploy/env/jarvis.env.template}"
  if [ -n "${TPL:-}" ] && [ -f "$TPL" ]; then
    run sudo install -o root -g root -m 0644 "$TPL" /etc/jarvis/jarvis.env
  else
    echo "No env template found; create /etc/jarvis/jarvis.env per runbook Stage 5 (root:root 0644)."
  fi
fi
# Platform overrides (planner provider): loaded after jarvis.env by jarvis-platform.service.
if [ ! -f /etc/jarvis/jarvis-platform.env ]; then
  OVR="${APP_SRC:+$APP_SRC/deploy/env/jarvis-platform.env.example}"
  if [ -n "${OVR:-}" ] && [ -f "$OVR" ]; then
    run sudo install -o root -g root -m 0644 "$OVR" /etc/jarvis/jarvis-platform.env
  else
    echo "No platform override found; copy deploy/env/jarvis-platform.env.example to /etc/jarvis/jarvis-platform.env."
  fi
fi

# Start HALTED (runbook Stage 2). The HALT file is root-owned: tripping and clearing are
# operator-only, and the jarvis account must not be able to remove it.
run sudo touch /etc/jarvis/HALT
run sudo chown root:root /etc/jarvis/HALT

# Verify jarvis genuinely cannot clear its own halt (runbook: STOP unless both are denied).
echo "+ sudo -u jarvis rm -f /etc/jarvis/HALT   (must be denied)"
sudo -u jarvis rm -f /etc/jarvis/HALT 2>/dev/null || true
if ! sudo test -f /etc/jarvis/HALT; then
  echo "STOP: the jarvis user removed /etc/jarvis/HALT. The kill switch is decoration here." >&2
  exit 1
fi
echo "+ sudo -u jarvis touch /etc/jarvis/TEST   (must be denied)"
if sudo -u jarvis touch /etc/jarvis/TEST 2>/dev/null; then
  sudo rm -f /etc/jarvis/TEST
  echo "STOP: the jarvis user can write in /etc/jarvis. The kill switch is decoration here." >&2
  exit 1
fi
echo "ok: jarvis can neither remove HALT nor write in /etc/jarvis"

# venv is root-owned: the daemon executes it and must not replace it.
run sudo python3 -m venv /srv/jarvis/venv
if [ -n "$APP_SRC" ] && [ -f "$APP_SRC/01-CORE-ENGINE/jarvis_platform/requirements.txt" ]; then
  # Note: requirements are not version-pinned; this installs whatever is current (network).
  run sudo /srv/jarvis/venv/bin/pip install -r "$APP_SRC/01-CORE-ENGINE/jarvis_platform/requirements.txt"
else
  echo "Pass the repo checkout path as arg 1 to install requirements."
fi

echo
echo "JARVIS is HALTED: /etc/jarvis/HALT exists. Only the operator clears it: sudo rm /etc/jarvis/HALT"
echo "Caveat: any Windows process of your user can run 'wsl -u root' and remove it (see deploy/wsl/README.md)."
echo "Next: copy the app to /srv/jarvis/app (runbook Stage 6, root-owned), then run"
echo "  deploy/check/enforcement-check.sh"
echo "No unit was installed or started."
