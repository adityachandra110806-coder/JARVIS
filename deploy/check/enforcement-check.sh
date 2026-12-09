#!/usr/bin/env sh
# Runs core.bootstrap preflight + status and prints an ENFORCED/ADVISORY summary.
# Usage: enforcement-check.sh [path-to-01-CORE-ENGINE]
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ENGINE="${1:-$HERE/../../01-CORE-ENGINE}"
PY="${PYTHON:-python3}"
exec "$PY" "$HERE/enforcement_check.py" --engine "$ENGINE"