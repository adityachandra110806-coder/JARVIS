#!/usr/bin/env bash
# install-docker-in-wsl.sh - run AS ROOT inside the jarvis-kernel distro, after
# deploy/wsl/provision-jarvis-kernel.sh. Installs the container engine for the JARVIS sandbox
# (owner Decision 40: Docker Engine or Podman inside WSL2; REVIEW-wp04 F4: ROOTLESS is the
# default; Decision 45: ready-to-run host scripts).
#
# STATUS: UNVERIFIED-ON-HOST. The builder host had no WSL2 and no engine; only --dry-run has run.
#
# Default (--engine docker): ROOTLESS Docker, run as the jarvis account by the system unit
# jarvis-rootless-docker.service (socket /run/jarvis-docker/docker.sock).
#   - The rootful docker.service / docker.socket are disabled and masked.
#   - The jarvis account is NEVER added to the 'docker' group (that group is root-equivalent).
#     The script stops if the 'docker' group has any member.
# Option (--engine podman): rootless Podman for the jarvis account (daemonless).
#   KNOWN GAP: jarvis-platform.service is hardened (NoNewPrivileges, RestrictNamespaces,
#   ProtectHome). Daemonless rootless Podman probably cannot start a container from inside that
#   unit. This script does not loosen the unit. Treat the Podman path as unproven.
#
# It also writes /etc/jarvis/jarvis-sandbox.env (root:root 0644) and installs the drop-in
# 20-nightshift.conf so jarvis-platform.service reads it. It does not start, enable or restart
# the JARVIS daemon, and never touches /etc/jarvis/HALT.
#
# At the end it prints one line:  ENGINE ENFORCEMENT STATUS: ROOTLESS | ADVISORY | UNVERIFIED
#   ROOTLESS   the engine reports rootless: a container reaches only what 'jarvis' can reach.
#   ADVISORY   rootful engine: whoever may talk to it is root on this host, so the kill switch
#              and ScopeGuard are advisory here. Exit code 5.
#   UNVERIFIED the engine gave no usable answer. Treated like ADVISORY. Exit code 5.
#
# Usage:  bash deploy/nightshift/install-docker-in-wsl.sh [--engine docker|podman] [--dry-run]
#   --dry-run  print every step and check; change nothing; needs no root.
set -euo pipefail
umask 022
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ENGINE=docker
NS_DRY_RUN=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) NS_DRY_RUN=1 ;;
    --engine) [ "$#" -ge 2 ] || { echo "STOP: --engine needs a value" >&2; exit 1; }; ENGINE="$2"; shift ;;
    -h|--help) sed -n '2,31p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "STOP: unknown argument: $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done
# shellcheck source=deploy/nightshift/lib-nightshift.sh
. "$HERE/lib-nightshift.sh"
case "$ENGINE" in docker|podman) ;; *) ns_die "--engine must be docker or podman (got '$ENGINE')" ;; esac

ENGINE_UNIT_SRC="$HERE/jarvis-rootless-docker.service"
ENGINE_UNIT_DST=/etc/systemd/system/jarvis-rootless-docker.service
DROPIN_SRC="$HERE/20-nightshift.conf"
DROPIN_DIR=/etc/systemd/system/$NS_UNIT.d
SOCKET=/run/jarvis-docker/docker.sock
SUB_START=200000
SUB_COUNT=65536
DOCKER_PACKAGES=(docker.io uidmap slirp4netns rootlesskit dbus-user-session fuse-overlayfs iptables)
PODMAN_PACKAGES=(podman uidmap slirp4netns fuse-overlayfs)

ns_say "install-docker-in-wsl: engine=$ENGINE, rootless (UNVERIFIED-ON-HOST script)"
[ "$NS_DRY_RUN" -eq 1 ] && ns_say "DRY-RUN: nothing will be changed; every step and check is printed."
[ -f "$DROPIN_SRC" ] || ns_die "missing $DROPIN_SRC"
ns_refuse_cr_bom "$DROPIN_SRC"
if grep -Eq '^(ExecStart|ExecStartPre|RestartPreventExitStatus|NoNewPrivileges|ProtectSystem|User|Group)=' "$DROPIN_SRC"; then
  ns_die "$DROPIN_SRC changes more than environment files; refusing to install it"
fi
if [ "$ENGINE" = docker ]; then
  [ -f "$ENGINE_UNIT_SRC" ] || ns_die "missing $ENGINE_UNIT_SRC"
  ns_refuse_cr_bom "$ENGINE_UNIT_SRC"
  grep -Eq '^User=jarvis$' "$ENGINE_UNIT_SRC" || ns_die "$ENGINE_UNIT_SRC must run as User=jarvis (rootless)"
fi

# ---------------------------------------------------------------- 0. start checks (read-only)
ns_check "running as root" ns_is_root
ns_check "this is Linux (inside the distro)" ns_is_linux
ns_check "PID 1 is systemd" ns_pid1_systemd
ns_check "the jarvis account exists (run deploy/wsl/provision-jarvis-kernel.sh first)" ns_has_jarvis
ns_check "the jarvis account is in no extra group except jarvis-stateread (not docker, not sudo)" ns_jarvis_no_extra_groups

# ---------------------------------------------------------------- 1. packages (network)
if [ "$ENGINE" = docker ]; then PKGS=("${DOCKER_PACKAGES[@]}"); else PKGS=("${PODMAN_PACKAGES[@]}"); fi
missing=()
for p in "${PKGS[@]}"; do
  if ns_need dpkg -s "$p" >/dev/null 2>&1; then missing+=("$p"); fi
done
if [ "${#missing[@]}" -gt 0 ]; then
  ns_say "packages to install from the Ubuntu archive (network): ${missing[*]}"
  ns_run apt-get update
  ns_run env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
else
  ns_say "keep: all engine packages are installed"
fi

# ---------------------------------------------------------------- 2. subordinate ids for jarvis
has_subids() { grep -q '^jarvis:' /etc/subuid && grep -q '^jarvis:' /etc/subgid; }
range_free() {
  local f name start count end=$((SUB_START + SUB_COUNT - 1))
  for f in /etc/subuid /etc/subgid; do
    [ -f "$f" ] || continue
    while IFS=: read -r name start count; do
      [ -n "${start:-}" ] && [ -n "${count:-}" ] || continue
      if [ "$start" -le "$end" ] && [ $((start + count - 1)) -ge "$SUB_START" ]; then
        ns_say "range $SUB_START-$end overlaps '$name:$start:$count' in $f"; return 1
      fi
    done < "$f"
  done
}
if ns_need has_subids; then
  ns_check "subordinate id range $SUB_START-$((SUB_START + SUB_COUNT - 1)) is free in /etc/subuid and /etc/subgid" range_free
  ns_run usermod --add-subuids "$SUB_START-$((SUB_START + SUB_COUNT - 1))" --add-subgids "$SUB_START-$((SUB_START + SUB_COUNT - 1))" jarvis
else
  ns_say "keep: jarvis already has subordinate ids"
fi

write_sandbox_env() {  # write_sandbox_env LINE...
  local t line
  t=$(mktemp)
  {
    printf '# Written by deploy/nightshift/install-docker-in-wsl.sh on %s. root:root 0644.\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '# Read by jarvis-platform.service through the drop-in 20-nightshift.conf.\n'
    for line in "$@"; do printf '%s\n' "$line"; done
  } > "$t"
  install -o root -g root -m 0644 "$t" "$NS_SANDBOX_ENV"
  rm -f "$t"
}

if [ "$ENGINE" = docker ]; then
  # -------------------------------------------------------------- 3. rootful engine off
  ns_say "rootful Docker is turned off: a rootful engine would make its users root on this host."
  ns_run systemctl disable --now docker.service docker.socket
  ns_run systemctl mask docker.service docker.socket
  docker_group_empty() {
    local members
    getent group docker >/dev/null || return 0
    members=$(getent group docker | cut -d: -f4)
    [ -z "$members" ] || { ns_say "the docker group has members: $members"; return 1; }
  }
  ns_check "the 'docker' group has no member (it is root-equivalent; jarvis is never added)" docker_group_empty

  # -------------------------------------------------------------- 4. rootless engine unit
  find_rootless() {
    local c
    for c in "$(command -v dockerd-rootless.sh 2>/dev/null || true)" /usr/bin/dockerd-rootless.sh \
             /usr/share/docker.io/contrib/dockerd-rootless.sh /usr/libexec/docker/dockerd-rootless.sh; do
      if [ -n "$c" ] && [ -f "$c" ]; then printf '%s' "$c"; return 0; fi
    done
    return 1
  }
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    ROOTLESS_SH="<path of dockerd-rootless.sh found on the host>"
    ns_say "DRY-RUN: check: dockerd-rootless.sh exists on the host (a real run STOPS if it does not)"
  else
    ROOTLESS_SH=$(find_rootless) || ns_die "dockerd-rootless.sh was not found after installing docker.io. Install Docker's rootless extras by hand (package docker-ce-rootless-extras from Docker's own apt repository) and run this script again. Nothing is downloaded with curl here."
    [ "$(stat -c '%u' "$ROOTLESS_SH")" = 0 ] || ns_die "$ROOTLESS_SH is not root-owned"
    ns_say "ok: found $ROOTLESS_SH"
  fi
  install_engine_unit() {
    local t
    t=$(mktemp)
    # The path may be a script without the execute bit (docker.io ships it under /usr/share).
    sed "s|^ExecStart=__DOCKERD_ROOTLESS__\$|ExecStart=/bin/sh $ROOTLESS_SH|" "$ENGINE_UNIT_SRC" > "$t"
    grep -q '^ExecStart=/bin/sh /' "$t" || { rm -f "$t"; ns_die "could not fill in ExecStart of the engine unit"; }
    install -o root -g root -m 0644 "$t" "$ENGINE_UNIT_DST"
    rm -f "$t"
  }
  ns_run install_engine_unit
  ns_run systemctl daemon-reload
  # SEC-202 U-1 (Council fix1215-w12 item 3, owner Decision 95): the engine unit's ReadWritePaths
  # entry for the task worktrees is mandatory (no '-' prefix), so a missing directory fails the
  # start. Create it first, owned by the account both the engine and jarvis-platform.service run
  # as (jarvis:jarvis), 0750 like /srv/jarvis/data. UNVERIFIED-ON-HOST.
  ns_run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data/task_worktrees
  ns_run systemctl enable --now jarvis-rootless-docker.service
  socket_up() {
    local i
    for i in $(seq 1 30); do [ -S "$SOCKET" ] && return 0; sleep 1; done
    return 1
  }
  ns_check "the rootless engine socket $SOCKET appears within 30 s" socket_up
  ns_run install -d -o jarvis -g jarvis -m 0700 /srv/jarvis/data/docker-cli
  ns_run write_sandbox_env "JARVIS_SANDBOX_ENGINE=docker" "DOCKER_HOST=unix://$SOCKET" "DOCKER_CONFIG=/srv/jarvis/data/docker-cli"
else
  # -------------------------------------------------------------- Podman option
  ns_warn "Podman path: daemonless rootless Podman is probably blocked inside the hardened jarvis-platform.service (NoNewPrivileges, RestrictNamespaces, ProtectHome). The unit is not loosened. UNVERIFIED-ON-HOST."
  ns_run write_sandbox_env "JARVIS_SANDBOX_ENGINE=podman"
fi

# ---------------------------------------------------------------- 5. drop-in for the daemon unit
ns_run install -d -o root -g root -m 0755 "$DROPIN_DIR"
ns_run install -o root -g root -m 0644 "$DROPIN_SRC" "$DROPIN_DIR/20-nightshift.conf"
ns_run systemctl daemon-reload
ns_say "NOT DONE, ON PURPOSE: $NS_UNIT is not started, enabled or restarted by this script."

# ---------------------------------------------------------------- 6. engine enforcement status
if [ "$NS_DRY_RUN" -eq 1 ]; then
  ns_say "DRY-RUN: + (as jarvis) $ENGINE info   -> decides ROOTLESS / ADVISORY / UNVERIFIED"
  ns_say "DRY-RUN: + (as jarvis) $NS_PY -c 'from jarvis_platform.sandbox import engine_enforcement_report as r; print(r())'"
  ns_say "ENGINE ENFORCEMENT STATUS: NOT-RUN (dry run; target is ROOTLESS)"
  ns_print_warnings
  ns_say "DRY-RUN: nothing was changed."
  exit 0
fi
ns_load_all_env
STATUS=$(ns_engine_status)
ns_say "engine's own report (jarvis_platform.sandbox.engine_enforcement_report), if the module is installed:"
ns_jarvis_py -c 'from jarvis_platform.sandbox import engine_enforcement_report as r; print(r())' 2>&1 || ns_warn "engine_enforcement_report could not be called (module missing or failed)"
ns_print_warnings
ns_say ""
case "$STATUS" in
  ROOTLESS)
    ns_say "ENGINE ENFORCEMENT STATUS: ROOTLESS ($ENGINE runs as the jarvis account; a container reaches only what jarvis can reach)"
    ns_say "NOTE: the sandbox label stays 'sandbox-enforced (tested config)' and only after the requires_docker tests pass on this host (run-acceptance.sh, AC2). It is never 'OS-enforced'."
    ns_say "NEXT: deploy/nightshift/build-sandbox-image.sh --dry-run"
    exit 0 ;;
  ADVISORY)
    ns_say "ENGINE ENFORCEMENT STATUS: ADVISORY (rootful engine: docker group is root-equivalent; kill switch and ScopeGuard are advisory on this host)"
    exit 5 ;;
  *)
    ns_say "ENGINE ENFORCEMENT STATUS: UNVERIFIED (the engine gave no usable answer; treat as ADVISORY until it does)"
    exit 5 ;;
esac
