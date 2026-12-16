#!/usr/bin/env bash
# provision-jarvis-kernel.sh - run AS ROOT inside the dedicated WSL2 distro "jarvis-kernel"
# (owner Decisions 34 and 40; Decision 44: deploy/systemd/jarvis-platform.service is the unit of
# record; Decision 45: ready-to-run host scripts).
#
# STATUS: UNVERIFIED-ON-HOST. The builder host had no WSL2; only --dry-run has ever executed.
#
# What it does (idempotent: run it again and it keeps what is already right):
#   0. Read-only start checks (root, Linux, systemd is PID 1, source tree is root-owned).
#   1. Installs missing base packages with apt-get (network; runbook Stage 1).
#   2. Creates the locked system accounts 'jarvis' and 'jarvis-state' (F-093 R1) and checks them.
#   3. Lays out /etc/jarvis (root:root 755), /srv/jarvis, data/backups (jarvis 0750), the B6
#      store /srv/jarvis/safety (root:jarvis-state 1771), /srv/jarvis/state (0710), interlock, and
#      the Night Shift clone root /srv/jarvis-repos (jarvis 0750).
#   4. Creates the root-owned HALT file (root:root 0644, single link). The host is ALWAYS left
#      HALTED by this script. It never removes HALT.
#   5. Installs the env files from the templates (kept if they already exist).
#   6. Installs the app tree root-owned at /srv/jarvis/app (first install only) with a
#      jarvis-owned workspace/ and a source-commit receipt (Stage 3, first-install form).
#   7. Builds the root-owned venv from PINNED requirement files only (Stage 4).
#   8. Installs /etc/systemd/system/jarvis-platform.service (Decision 44). It refuses a unit
#      that lacks 'RestartPreventExitStatus=2 3 64 78' or the HALT refusal. The unit is NOT
#      enabled and NOT started here.
#   9. Read-only end checks (owners, modes, same mount, no POSIX ACL, jarvis cannot remove HALT).
#
# What it does NOT do: runbook Stage 5b (B6 safety enrollment) is a STOP until a reviewed
# enrollment command exists (owner Decision 20). Without it the kill switch fails closed and
# the daemon cannot run missions, even if HALT is removed. This script does not work around that.
#
# Usage (inside the distro, as root):
#   bash deploy/wsl/provision-jarvis-kernel.sh --dry-run
#   bash deploy/wsl/provision-jarvis-kernel.sh [--source-dir DIR] [--source-commit SHA]
#                                              [--requirements FILE]...
#   --source-dir     the unpacked reviewed tree (holds 01-CORE-ENGINE/ and deploy/).
#                    Default: the tree this script is in.
#   --source-commit  the reviewed commit (40 hex). Default: the SOURCE_COMMIT file in the tree.
#   --requirements   a pinned requirements file (every line name==version). May repeat.
#                    Default: deploy/wsl/requirements-jarvis-kernel.txt of the tree.
#   --dry-run        print every step and check; change nothing; needs no root.
set -euo pipefail
umask 022

DRY_RUN=0
SRC=""
COMMIT=""
REQS=()
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

APP=/srv/jarvis/app
VENV=/srv/jarvis/venv
UNIT_NAME=jarvis-platform.service
UNIT_DST=/etc/systemd/system/$UNIT_NAME
RESTART_LINE='RestartPreventExitStatus=2 3 64 78'
HALT_REFUSAL='JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present'
PACKAGES=(python3 python3-venv python3-pip git sqlite3 ca-certificates)
WARNINGS=()

say()  { printf '%s\n' "$*"; }
die()  { printf 'STOP: %s\n' "$*" >&2; exit 1; }
warn() { printf 'WARNING: %s\n' "$*" >&2; WARNINGS+=("$*"); }
usage() { sed -n '2,41p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

# run: a command that changes the host. Printed first; not executed in a dry run.
run() {
  if [ "$DRY_RUN" -eq 1 ]; then say "DRY-RUN: + $*"; return 0; fi
  say "+ $*"
  "$@"
}
# check: a read-only check that must hold. Described only in a dry run.
check() {
  local desc="$1"; shift
  if [ "$DRY_RUN" -eq 1 ]; then say "DRY-RUN: check: $desc"; return 0; fi
  "$@" || die "check failed: $desc"
  say "ok: $desc"
}
# need: is something still missing? In a dry run the answer is always "yes" (fresh host), so
# the full plan is printed.
need() { [ "$DRY_RUN" -eq 1 ] || ! "$@"; }

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --source-dir) [ "$#" -ge 2 ] || die "--source-dir needs a value"; SRC="$2"; shift ;;
    --source-commit) [ "$#" -ge 2 ] || die "--source-commit needs a value"; COMMIT="$2"; shift ;;
    --requirements) [ "$#" -ge 2 ] || die "--requirements needs a value"; REQS+=("$2"); shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1 (see --help)" ;;
  esac
  shift
done

[ -n "$SRC" ] || SRC="$(cd "$HERE/../.." && pwd)"
[ "${#REQS[@]}" -gt 0 ] || REQS=("$SRC/deploy/wsl/requirements-jarvis-kernel.txt")
UNIT_SRC="$SRC/deploy/systemd/$UNIT_NAME"

# ---------------------------------------------------------------- pure text checks (also in a dry run)
refuse_cr_bom() {  # refuse_cr_bom FILE: a file with CR or a BOM is not installed.
  if [ "$(LC_ALL=C tr -d -c '\r' < "$1" | wc -c)" -ne 0 ]; then die "$1 contains CR (CRLF line endings); refusing to install it"; fi
  if [ "$(head -c 3 "$1" | od -An -tx1 | tr -d ' \n')" = efbbbf ]; then die "$1 starts with a BOM; refusing"; fi
}
# Every requirement line must be an exact pin: name==version, optionally with --hash=sha256:...
# No ranges, no URLs, no -r includes, no options.
check_pinned() {
  local file="$1" line n=0 bad=0
  [ -f "$file" ] || die "requirements file not found: $file"
  refuse_cr_bom "$file"
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%%#*}"
    line="$(printf '%s' "$line" | sed 's/[[:space:]]*$//; s/^[[:space:]]*//')"
    [ -n "$line" ] || continue
    if printf '%s\n' "$line" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9][A-Za-z0-9.!+_-]*( --hash=sha256:[0-9a-f]{64})*$'; then
      n=$((n + 1))
    else
      printf 'STOP: not an exact pin in %s: %s\n' "$file" "$line" >&2
      bad=1
    fi
  done < "$file"
  [ "$bad" -eq 0 ] || die "unpinned requirement(s) in $file: every line must be name==version"
  [ "$n" -gt 0 ] || die "no requirement lines in $file"
  say "ok: $file holds $n exact pin(s)"
}
check_unit_text() {
  [ -f "$UNIT_SRC" ] || die "unit of record not found: $UNIT_SRC"
  refuse_cr_bom "$UNIT_SRC"
  grep -Fxq "$RESTART_LINE" "$UNIT_SRC" || die "$UNIT_SRC lacks the line '$RESTART_LINE' (Decision 44): refusing to install it"
  grep -Fq "$HALT_REFUSAL" "$UNIT_SRC" || die "$UNIT_SRC lacks the ExecStartPre HALT refusal: refusing to install it"
  grep -Eq '^User=jarvis$' "$UNIT_SRC" || die "$UNIT_SRC does not run as User=jarvis"
  if grep -Eq '^(User|Group)=root$' "$UNIT_SRC"; then die "$UNIT_SRC runs as root"; fi
  say "ok: unit of record carries '$RESTART_LINE', the HALT refusal and User=jarvis"
}

say "provision-jarvis-kernel: source tree $SRC (UNVERIFIED-ON-HOST script)"
[ "$DRY_RUN" -eq 1 ] && say "DRY-RUN: nothing will be changed; every step and check is printed."
[ -d "$SRC/01-CORE-ENGINE" ] || die "$SRC has no 01-CORE-ENGINE/ (give --source-dir)"
if [ -z "$COMMIT" ] && [ -f "$SRC/SOURCE_COMMIT" ]; then COMMIT="$(tr -d ' \n\r' < "$SRC/SOURCE_COMMIT")"; fi
if [ -z "$COMMIT" ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    say "DRY-RUN: a real run REFUSES here: no --source-commit and no SOURCE_COMMIT file in $SRC"
    COMMIT="<reviewed-commit>"
  else
    die "no --source-commit and no SOURCE_COMMIT file in $SRC: the receipt needs the reviewed commit"
  fi
elif ! printf '%s' "$COMMIT" | grep -Eq '^[0-9a-f]{40}$'; then
  die "source commit '$COMMIT' is not 40 lower-case hex characters"
fi
say "reviewed commit: $COMMIT"
for r in "${REQS[@]}"; do check_pinned "$r"; done
check_unit_text
ENV_TEMPLATE="$SRC/01-CORE-ENGINE/deploy/env/jarvis.env.template"
PLATFORM_ENV_EXAMPLE="$SRC/deploy/env/jarvis-platform.env.example"
[ -f "$ENV_TEMPLATE" ] || die "env template not found: $ENV_TEMPLATE"
refuse_cr_bom "$ENV_TEMPLATE"
[ ! -f "$PLATFORM_ENV_EXAMPLE" ] || refuse_cr_bom "$PLATFORM_ENV_EXAMPLE"

# ---------------------------------------------------------------- 0. start checks (read-only)
is_root()        { [ "$(id -u)" -eq 0 ]; }
is_linux()       { [ "$(uname -s)" = Linux ]; }
pid1_systemd()   { [ "$(ps -p 1 -o comm= | tr -d ' ')" = systemd ]; }
src_root_owned() {
  local u m
  read -r u m < <(stat -c '%u %a' "$SRC")
  [ "$u" = 0 ] && ! (( 8#$m & 8#022 ))
}
src_not_windows() { case "$(readlink -f "$SRC")" in /mnt/*) return 1 ;; *) return 0 ;; esac; }
check "running as root" is_root
check "this is Linux (inside the distro, not Windows)" is_linux
check "PID 1 is systemd (wsl.conf systemd=true applied; else stop the distro from Windows and start it again)" pid1_systemd
check "the source tree is root-owned and not group/other-writable" src_root_owned
check "the source tree is on the Linux filesystem, not under /mnt" src_not_windows
if [ "$DRY_RUN" -eq 0 ] && ! grep -qx 'VERSION_ID="24.04"' /etc/os-release; then
  warn "this is not Ubuntu 24.04 (the target OS); continuing"
fi

# ---------------------------------------------------------------- 1. base packages (network)
missing=()
for p in "${PACKAGES[@]}"; do
  if need dpkg -s "$p" >/dev/null 2>&1; then missing+=("$p"); fi
done
if [ "${#missing[@]}" -gt 0 ]; then
  say "packages to install (network, owner-approved under Decision 34/W3 scope): ${missing[*]}"
  run apt-get update
  run env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
else
  say "keep: all base packages are installed"
fi

# ---------------------------------------------------------------- 2. daemon account (Stage 2)
group_without_account() { getent group jarvis >/dev/null && ! getent passwd jarvis >/dev/null; }
if [ "$DRY_RUN" -eq 0 ] && group_without_account; then die "a 'jarvis' group exists without the account; review it by hand"; fi
if need getent passwd jarvis >/dev/null; then
  run useradd --system --user-group --create-home --home-dir /home/jarvis --shell /usr/sbin/nologin jarvis
else
  say "keep: account jarvis exists (it is checked, never altered)"
fi
account_ok() {
  local account uid gid home shell max
  IFS=: read -r account _ uid gid _ home shell < <(getent passwd jarvis)
  max=$(awk '$1 == "SYS_UID_MAX" {print $2}' /etc/login.defs); max=${max:-999}
  [ "$account" = jarvis ] && [ "$uid" -ne 0 ] && [ "$uid" -le "$max" ] && [ "$gid" -ne 0 ] &&
    [ "$home" = /home/jarvis ] && [ "$shell" = /usr/sbin/nologin ] &&
    [ "$(id -gn jarvis)" = jarvis ] &&
    { [ "$(id -G jarvis)" = "$gid" ] ||
      [ "$(id -G jarvis)" = "$gid $(getent group jarvis-stateread | cut -d: -f3)" ]; } &&
    [ "$(passwd -S jarvis | awk '{print $2}')" = L ]
}
no_sudo_grant() {
  command -v sudo >/dev/null 2>&1 || return 0
  local out
  out=$(LC_ALL=C sudo -l -U jarvis 2>&1) || true
  printf '%s\n' "$out"
  printf '%s\n' "$out" | grep -q 'is not allowed to run sudo'
}
check "jarvis: system UID, own primary group and NO other group except jarvis-stateread (so not docker, not sudo), home /home/jarvis, nologin shell, locked password" account_ok
check "no sudo grant applies to jarvis ('sudo -l -U jarvis' says not allowed)" no_sudo_grant

# ---------------------------------------------------------------- 2b. state-writer account (F-093 R1, Stage 2)
# jarvis-state owns every protected runtime store; jarvis never does. jarvis-stateread is the
# traverse-only group of /srv/jarvis/state with exactly one member, jarvis.
state_group_without_account() { getent group jarvis-state >/dev/null && ! getent passwd jarvis-state >/dev/null; }
if [ "$DRY_RUN" -eq 0 ] && state_group_without_account; then die "a 'jarvis-state' group exists without the account; review it by hand"; fi
if need getent passwd jarvis-state >/dev/null; then
  run useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jarvis-state
else
  say "keep: account jarvis-state exists (it is checked, never altered)"
fi
if need getent group jarvis-stateread >/dev/null; then run groupadd --system jarvis-stateread; fi
if [ "$DRY_RUN" -eq 1 ] || ! id -nG jarvis | tr ' ' '\n' | grep -qx jarvis-stateread; then
  run usermod -a -G jarvis-stateread jarvis
fi
state_account_ok() {
  local account uid gid home shell max
  IFS=: read -r account _ uid gid _ home shell < <(getent passwd jarvis-state)
  max=$(awk '$1 == "SYS_UID_MAX" {print $2}' /etc/login.defs); max=${max:-999}
  [ "$account" = jarvis-state ] && [ "$uid" -ne 0 ] && [ "$uid" -le "$max" ] &&
    [ "$home" = /nonexistent ] && [ "$shell" = /usr/sbin/nologin ] &&
    [ "$(id -gn jarvis-state)" = jarvis-state ] && [ "$(id -G jarvis-state)" = "$gid" ] &&
    [ -z "$(getent group jarvis-state | cut -d: -f4)" ] &&
    [ "$(awk -F: -v g="$gid" '$4 == g' /etc/passwd | wc -l)" -eq 1 ] &&
    [ "$(passwd -S jarvis-state | awk '{print $2}')" = L ]
}
stateread_ok() { [ "$(getent group jarvis-stateread | cut -d: -f4)" = jarvis ]; }
no_linger() { [ ! -e /var/lib/systemd/linger/jarvis ] && [ ! -e /var/lib/systemd/linger/jarvis-state ]; }
no_state_sudo_grant() {
  command -v sudo >/dev/null 2>&1 || return 0
  local out
  out=$(LC_ALL=C sudo -l -U jarvis-state 2>&1) || true
  printf '%s\n' "$out"
  printf '%s\n' "$out" | grep -q 'is not allowed to run sudo'
}
check "jarvis-state: system UID, own group with no members and no other group, home /nonexistent, nologin shell, locked password" state_account_ok
check "jarvis-stateread has exactly one member, jarvis" stateread_ok
check "no linger session for jarvis or jarvis-state" no_linger
check "no sudo grant applies to jarvis-state ('sudo -l -U jarvis-state' says not allowed)" no_state_sudo_grant
# The state writer admits a sweep heartbeat only if same-UID processes cannot ptrace the sweep.
# Reported, never changed here (setting the sysctl is a separate operator decision).
ptrace_scope_ok() {
  local s
  s=$(cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo missing)
  say "kernel.yama.ptrace_scope=$s"
  case "$s" in 1|2|3) return 0 ;; *) return 1 ;; esac
}
if [ "$DRY_RUN" -eq 1 ]; then
  say "DRY-RUN: report: kernel.yama.ptrace_scope must be 1 or higher (not changed by this script)"
elif ! ptrace_scope_ok; then
  warn "kernel.yama.ptrace_scope is below 1 or missing: the R1 preflight refuses (no GO) and the state writer refuses every SWEEP_PASS; this script does not change the sysctl"
fi

# ---------------------------------------------------------------- 3. layout (Stage 2)
no_symlinks() {
  local p
  for p in /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state /var /var/lib /var/lib/jarvis-interlock; do
    [ ! -L "$p" ] || { say "symlink: $p"; return 1; }
  done
}
ancestors_ok() {
  local d u m
  for d in / /etc /var /var/lib; do
    read -r u m < <(stat -c '%u %a' "$d")
    [ "$u" = 0 ] && ! (( 8#$m & 8#022 )) || { say "bad owner/mode: $d ($u $m)"; return 1; }
  done
}
check "no symlink on the HALT, store or interlock paths (Decision 13)" no_symlinks
check "/, /etc, /var, /var/lib are root-owned and not group/other-writable" ancestors_ok
run install -d -o root -g root -m 0755 /etc/jarvis /srv /srv/jarvis
run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups
# B6 safety store, layout v2 (F-093 R1): root-owned, sticky, writable by the state writer's group only.
run install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety
# Protected runtime state: owned by jarvis-state; jarvis may only traverse (group jarvis-stateread).
run install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state
run install -d -o root -g root -m 0700 /var/lib/jarvis-interlock
# Night Shift clone root (COUNCIL-m1-hostfix-r1 B1): outside /srv/jarvis, because the approved-repo
# deny list refuses JARVIS_HOME and JARVIS_DATA. The unit of record lists it in ReadWritePaths, so
# it must exist before the unit is verified (step 8). The clone itself is OWNER-CHECKLIST step 7.
run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos

# ---------------------------------------------------------------- 4. HALT (always left in place)
# A real, single-link root:root 0644 file: touch + chown + chmod, never a symlink (Decision 13).
# Decision 99 (COUNCIL-fix1215-w14 item 1): the parent must be a real root:root 0755 directory
# before HALT is written; a foreign-owned or group/other-writable /etc/jarvis would let another
# account replace HALT. stat without -L is an lstat, so a symlink reports "symbolic link".
etc_jarvis_dir_ok() {
  local s
  s=$(stat -c '%u:%g %a %F' /etc/jarvis 2>/dev/null) || { say "cannot stat /etc/jarvis"; return 1; }
  [ "$s" = "0:0 755 directory" ] || { say "/etc/jarvis is not a root:root 0755 directory: $s"; return 1; }
}
check "no symlink at /etc/jarvis or /etc/jarvis/HALT (re-checked right before the write)" no_symlinks
check "/etc/jarvis is a real root:root 0755 directory, not a symlink (Decision 99)" etc_jarvis_dir_ok
run touch /etc/jarvis/HALT
run chown -h root:root /etc/jarvis/HALT
run chmod 0644 /etc/jarvis/HALT

# ---------------------------------------------------------------- 5. env files (Stage 5)
install_env() {  # install_env SOURCE DEST
  if need test -f "$2"; then
    run install -o root -g root -m 0644 "$1" "$2"
  else
    say "keep: $2 exists (not replaced)"
  fi
}
install_env "$ENV_TEMPLATE" /etc/jarvis/jarvis.env
if [ -f "$PLATFORM_ENV_EXAMPLE" ]; then
  install_env "$PLATFORM_ENV_EXAMPLE" /etc/jarvis/jarvis-platform.env
else
  warn "no deploy/env/jarvis-platform.env.example in the source tree; /etc/jarvis/jarvis-platform.env not written"
fi

# ---------------------------------------------------------------- 6. app tree (Stage 3, first install)
install_app() {
  local stage pending
  stage=$(mktemp -d /srv/jarvis/.app-install.XXXXXXXX)
  install -d -o root -g root -m 0755 "$stage/app"
  tar -C "$SRC/01-CORE-ENGINE" --exclude=./workspace --exclude='__pycache__' --exclude='.pytest_cache' -c . |
    tar -x -C "$stage/app" --no-same-owner
  [ ! -e "$stage/app/workspace" ] || die "the copied tree contained workspace/"
  # Normalize in the staging dir, so only a correct tree is ever published at $APP.
  find "$stage/app" -exec chown -h root:root {} +
  find "$stage/app" -type d -exec chmod 0755 {} +
  find "$stage/app" -type f -exec chmod u=rwX,go=rX {} +
  install -d -o jarvis -g jarvis -m 0750 "$stage/app/workspace"
  mv -T -- "$stage/app" "$APP"
  rmdir -- "$stage"
  # Receipt last and atomically (runbook Stage 3).
  pending=$(mktemp /srv/jarvis/.app-source-commit.XXXXXXXX)
  printf '%s\n' "$COMMIT" > "$pending"
  chown root:root "$pending"; chmod 0644 "$pending"
  mv -T -- "$pending" /srv/jarvis/app.source-commit
}
if need test -e "$APP"; then
  [ "$DRY_RUN" -eq 1 ] || [ ! -L "$APP" ] || die "$APP is a symlink"
  say "app: first install of $COMMIT at $APP (root-owned; jarvis-owned workspace/ 0750; receipt /srv/jarvis/app.source-commit)"
  run install_app
else
  have="$(cat /srv/jarvis/app.source-commit 2>/dev/null || true)"
  if [ "$have" = "$COMMIT" ]; then
    say "keep: $APP already holds $COMMIT"
  else
    die "$APP exists with receipt '${have:-none}', not $COMMIT. A redeploy is runbook Stage 3 (quiesce, staged swap), not this script."
  fi
fi
app_ok() {
  [ "$(stat -c '%U:%G %a' "$APP")" = 'root:root 755' ] && ! runuser -u jarvis -- test -w "$APP" &&
    [ "$(stat -c '%U:%G %a' "$APP/workspace")" = 'jarvis:jarvis 750' ] && runuser -u jarvis -- test -w "$APP/workspace" &&
    [ -z "$(find "$APP" -path "$APP/workspace" -prune -o \( ! -user root -o -perm /022 \) -print -quit)" ]
}
check "$APP is root:root 755 and nothing in it is jarvis-writable except workspace/ (jarvis 0750)" app_ok

# ---------------------------------------------------------------- 7. venv, pinned only (Stage 4)
# Root creates and maintains the venv: the daemon executes it and must not be able to change it.
if need test -x "$VENV/bin/python"; then
  run python3 -I -m venv "$VENV"
else
  say "keep: venv $VENV exists"
fi
for r in "${REQS[@]}"; do
  run "$VENV/bin/python" -I -m pip install --disable-pip-version-check --no-input --require-hashes --only-binary=:all: -r "$r"
done
write_freeze() {
  local t
  t=$(mktemp)
  "$VENV/bin/python" -I -m pip freeze --all > "$t"
  install -o root -g root -m 0644 "$t" /srv/jarvis/venv.freeze.txt
  rm -f "$t"
}
run write_freeze
run chown -hR root:root "$VENV"
run find "$VENV" -type d -exec chmod 0755 {} +
run find "$VENV" -type f -exec chmod u=rwX,go=rX {} +
venv_ok() { ! runuser -u jarvis -- test -w "$VENV" && runuser -u jarvis -- "$VENV/bin/python" -I -c 'import sys; sys.exit(0)'; }
check "jarvis can run the venv python but cannot write the venv" venv_ok

# ---------------------------------------------------------------- 8. unit of record (Decision 44)
if need cmp -s "$UNIT_SRC" "$UNIT_DST"; then
  if [ "$DRY_RUN" -eq 0 ] && [ -e "$UNIT_DST" ]; then
    run cp -p "$UNIT_DST" "$UNIT_DST.replaced.$(date -u +%Y%m%dT%H%M%SZ)"
  fi
  run install -o root -g root -m 0644 "$UNIT_SRC" "$UNIT_DST"
  run systemctl daemon-reload
else
  say "keep: $UNIT_DST is already the unit of record"
fi
unit_verifies() { systemd-analyze verify "$UNIT_DST"; }
unit_installed_ok() { grep -Fxq "$RESTART_LINE" "$UNIT_DST" && grep -Fq "$HALT_REFUSAL" "$UNIT_DST"; }
check "installed unit carries '$RESTART_LINE' and the HALT refusal" unit_installed_ok
check "systemd-analyze verify $UNIT_DST" unit_verifies
say "NOT DONE, ON PURPOSE: the unit is not enabled and not started by this script."
if [ "$DRY_RUN" -eq 0 ]; then
  [ "$(systemctl is-enabled "$UNIT_NAME" 2>/dev/null || true)" != enabled ] || warn "$UNIT_NAME is already ENABLED (not by this script); review that"
  [ "$(systemctl is-active "$UNIT_NAME" 2>/dev/null || true)" != active ] || warn "$UNIT_NAME is ACTIVE right now (not started by this script)"
fi

# ---------------------------------------------------------------- 9. end checks (read-only)
halt_ok() {
  case "$(stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" in
    "root:root 644 1 regular empty file"|"root:root 644 1 regular file") return 0 ;;
    *) return 1 ;;
  esac
}
modes_ok() {
  local d
  for d in / /etc /etc/jarvis /srv /srv/jarvis; do
    [ "$(stat -c '%U:%G %a' "$d")" = 'root:root 755' ] || { say "bad: $d $(stat -c '%U:%G %a' "$d")"; return 1; }
    ! runuser -u jarvis -- test -w "$d" || { say "jarvis can write $d"; return 1; }
  done
  [ "$(stat -c '%U:%G %a %F' /srv/jarvis/safety)" = "root:jarvis-state 1771 directory" ] &&
    [ "$(stat -c '%U:%G %a %F' /srv/jarvis/state)" = "jarvis-state:jarvis-stateread 710 directory" ] &&
    [ "$(stat -c '%U:%G %a %F' /var/lib/jarvis-interlock)" = "root:root 700 directory" ] &&
    [ "$(stat -c '%U:%G %a' /srv/jarvis/data)" = 'jarvis:jarvis 750' ] &&
    [ "$(stat -c '%U:%G %a' /etc/jarvis/jarvis.env)" = 'root:root 644' ]
}
same_mount() {
  local d root_dev
  root_dev=$(stat -c '%d' /)
  for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety /var /var/lib /var/lib/jarvis-interlock; do
    [ "$(findmnt -n -o TARGET --target "$d")" = / ] && [ "$(stat -c '%d' "$d")" = "$root_dev" ] || { say "not on the / mount: $d"; return 1; }
  done
}
# Same method as the runbook Stage 2 block: only ENODATA counts as "no ACL".
no_acl() {
  python3 -I - / /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state /var /var/lib /var/lib/jarvis-interlock <<'PY'
import errno, os, sys
for path in sys.argv[1:]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        for name in ("system.posix_acl_access", "system.posix_acl_default"):
            try:
                os.getxattr(fd, name)
            except OSError as exc:
                if exc.errno == errno.ENODATA:
                    continue
                sys.exit(f"cannot verify POSIX ACL absence on {path}: {exc}")
            sys.exit(f"POSIX ACL present on {path}")
    finally:
        os.close(fd)
PY
}
# Non-mutating (CONTRACT-B6-R1 R-6): write permission is tested, no removal is attempted.
account_cannot_unhalt() {
  local a="$1" p
  [ -f /etc/jarvis/HALT ] || return 1
  for p in /etc/jarvis /etc/jarvis/HALT; do
    ! runuser -u "$a" -- test -w "$p" || { say "$a can write $p"; return 1; }
  done
}
jarvis_cannot_unhalt() { account_cannot_unhalt jarvis; }
state_cannot_unhalt() { account_cannot_unhalt jarvis-state; }
check "HALT is a root:root 0644 single-link regular file" halt_ok
check "owners and modes of /etc/jarvis, /srv/jarvis, the store, the interlock dir, data and jarvis.env" modes_ok
check "every governed directory is on the same mount and device as /" same_mount
check "no POSIX ACL on any governed directory or on HALT" no_acl
check "the jarvis account can neither remove HALT nor write in /etc/jarvis" jarvis_cannot_unhalt
check "the jarvis-state account can neither remove HALT nor write in /etc/jarvis" state_cannot_unhalt

say ""
say "RESULT: JARVIS is HALTED: /etc/jarvis/HALT exists (root:root 0644). Only the operator clears it."
say "RESULT: unit of record installed at $UNIT_DST (not enabled, not started)."
say "NOT DONE, ON PURPOSE: runbook Stage 5b (B6 safety enrollment) is a STOP until a reviewed"
say "  enrollment command exists (owner Decision 20). Until then the kill switch fails closed and"
say "  the daemon runs no mission. Deployment also stays blocked by F-093/F-094."
say "LIMIT: any Windows process of your user can run 'wsl -u root' and remove HALT (deploy/wsl/README.md)."
say "NEXT: deploy/nightshift/install-docker-in-wsl.sh --dry-run   (see deploy/nightshift/OWNER-CHECKLIST.md)"
say "STATUS: UNVERIFIED-ON-HOST."
if [ "${#WARNINGS[@]}" -gt 0 ]; then
  say ""
  say "WARNINGS (${#WARNINGS[@]}):"
  for w in "${WARNINGS[@]}"; do say "  - $w"; done
fi
[ "$DRY_RUN" -eq 0 ] || say "DRY-RUN: nothing was changed."
