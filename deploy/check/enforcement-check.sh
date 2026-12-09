#!/usr/bin/env sh
# Runs core.bootstrap preflight + status and prints an ENFORCED/ADVISORY summary.
# All parsing is in enforcement_check.py (it reads the kernel's real check lines,
# "[ok  ] kill_switch_os_enforced = True" and "Preflight passed."; it does not look
# for the word ENFORCED). Exit 0 = ENFORCED, 1 = ADVISORY or blockers, 2 = could not run.
# Usage: enforcement-check.sh [path-to-01-CORE-ENGINE]
# Run it as the jarvis user with the daemon's environment, for example:
#   sudo -u jarvis sh -c 'set -a; . /etc/jarvis/jarvis.env; exec sh deploy/check/enforcement-check.sh /srv/jarvis/app'
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ENGINE="${1:-$HERE/../../01-CORE-ENGINE}"
PY="${PYTHON:-python3}"
exec "$PY" "$HERE/enforcement_check.py" --engine "$ENGINE"
