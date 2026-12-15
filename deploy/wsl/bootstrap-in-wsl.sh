#!/usr/bin/env bash
# RETIRED AS AN INSTALLER (COUNCIL-fix1215-w1 item 7(a), JV-SEC-950, 2026-12-16).
#
# This script used to lay out the host and build the root-owned venv with pip installs that were
# not version-pinned and not hash-checked. It now refuses, for every argument, before any
# privileged command: it runs no sudo, installs nothing, creates no account, directory or file,
# and never touches /etc/jarvis/HALT. There is no flag or environment variable that makes it
# continue.
#
# The supported path (deploy/nightshift/OWNER-CHECKLIST.md, steps 2 and 3):
#   1. On Windows:            deploy\wsl\New-JarvisKernelDistro.ps1   (creates the dedicated distro)
#   2. In the distro, as root: deploy/wsl/provision-jarvis-kernel.sh  (layout, root-owned HALT,
#      venv from the hash-locked deploy/wsl/requirements-jarvis-kernel.txt with
#      --require-hashes --only-binary=:all:)
set -euo pipefail
printf '%s\n' \
  "REFUSED: deploy/wsl/bootstrap-in-wsl.sh is retired as an installer (JV-SEC-950)." \
  "Nothing was changed: no package, account, directory or file was created or modified." \
  "Use the supported path instead (deploy/nightshift/OWNER-CHECKLIST.md, steps 2 and 3):" \
  "  1. On Windows:             deploy\\wsl\\New-JarvisKernelDistro.ps1" \
  "  2. In the distro, as root: bash deploy/wsl/provision-jarvis-kernel.sh --dry-run" \
  "                             bash deploy/wsl/provision-jarvis-kernel.sh" \
  "provision-jarvis-kernel.sh installs only hash-checked, binary-only packages from" \
  "deploy/wsl/requirements-jarvis-kernel.txt and leaves the host HALTED." >&2
exit 2
