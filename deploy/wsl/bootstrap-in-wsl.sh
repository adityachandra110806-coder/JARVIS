#!/usr/bin/env bash
# Run INSIDE the dedicated WSL2 distro "jarvis-kernel" (owner Decision 34, W3) as a normal
# sudo-capable user (not root). Lays out the host per HARDWARE_RUNBOOK.md Stage 2 (owners and
# modes), a first-install form of Stage 3 (app copied root-owned), Stage 4 (venv) and Stage 5
# (env file), and STOPS before Stage 5b: B6 enrollment is a STOP until a reviewed enrollment
# command exists (owner Decision 20). This script never writes /etc/jarvis/safety-manifest.json,
# never creates the safety DB or witness, and installs or starts no unit (F-093/F-094).
# Every changing command is printed first. Read-only checks are the runbook's own and STOP loudly.
# Not yet run on any host (no WSL2 was available to the builder).
#
# Usage: bash deploy/wsl/bootstrap-in-wsl.sh [REPO_CHECKOUT [COMMIT]]
#   REPO_CHECKOUT  a git clone (or bundle clone) of the reviewed code. Everything installed from it
#                  (app, env files, wsl.conf) is taken from COMMIT with git archive / git show,
#                  never from the working tree, and files with CR or a BOM are refused.
#   COMMIT         the reviewed commit to install (default HEAD of REPO_CHECKOUT)
set -euo pipefail
APP_SRC="${1:-}"
COMMIT="${2:-HEAD}"
APP=/srv/jarvis/app
FULL=""
run() { echo "+ $*"; "$@"; }
die() { echo "STOP: $*" >&2; exit 1; }
WARNINGS=()
warn() { echo "WARNING: $*" >&2; WARNINGS+=("$*"); }
# from_commit <path in repo> <output file>: the file's bytes at the reviewed commit; refuses CR/BOM.
from_commit() {
  git -C "$APP_SRC" show "$FULL:$1" > "$2" || die "cannot read $1 at $FULL"
  if grep -q $'\r' "$2"; then die "$1 at $FULL contains CR (CRLF line endings); refusing to install it"; fi
  if [ "$(head -c 3 "$2" | od -An -tx1 | tr -d ' \n')" = efbbbf ]; then die "$1 at $FULL starts with a BOM; refusing"; fi
}
in_commit() { [ -n "$FULL" ] && git -C "$APP_SRC" cat-file -e "$FULL:$1" 2>/dev/null; }

if [ "$(id -u)" -eq 0 ]; then echo "Run as a normal sudo user, not root." >&2; exit 1; fi
if [ -n "$APP_SRC" ]; then
  FULL=$(git -C "$APP_SRC" rev-parse --verify "$COMMIT^{commit}") || die "cannot resolve $COMMIT in $APP_SRC"
  echo "Reviewed commit: $FULL"
fi
echo "This will create the jarvis account and the root-owned /etc/jarvis + /srv/jarvis layout"
echo "(runbook Stage 2), copy the app root-owned to $APP, and write /etc/wsl.conf."
echo "JARVIS will start HALTED (root-owned /etc/jarvis/HALT), as in the runbook, and STAY halted:"
echo "this script stops before runbook Stage 5b (B6 enrollment is a STOP, owner Decision 20)."
read -r -p "Type YES to continue: " ans; [ "$ans" = "YES" ] || { echo aborted; exit 1; }

# Network: installs the distro's current packages (owner approval needed, Decision 10).
run sudo apt-get update
run sudo apt-get install -y python3 python3-venv python3-pip git sqlite3 curl jq

# ---------------------------------------------------------------- Stage 2: account
if ! getent passwd jarvis >/dev/null; then
  if getent group jarvis >/dev/null; then die 'jarvis group exists without account'; fi
  run sudo useradd --system --user-group --create-home --home-dir /home/jarvis --shell /usr/sbin/nologin jarvis
fi
# Read-only account checks (runbook Stage 2): system UID range, no shell, own primary group,
# no other groups, locked password. Review it; never silently alter an existing account.
IFS=: read -r account _ uid gid _ account_home account_shell < <(getent passwd jarvis)
sys_uid_max=$(awk '$1 == "SYS_UID_MAX" {print $2}' /etc/login.defs)
sys_uid_max=${sys_uid_max:-999}
# jarvis holds its own primary group plus at most one supplementary group, jarvis-stateread (F-093 R1).
jarvis_groups=$(id -G jarvis)
stateread_gid=$(getent group jarvis-stateread | cut -d: -f3 || true)
if [[ "$account" != jarvis || "$uid" -eq 0 || "$uid" -gt "$sys_uid_max" ||
      "$gid" -eq 0 || "$account_home" != /home/jarvis || "$account_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis)" != jarvis ||
      ( "$jarvis_groups" != "$gid" && "$jarvis_groups" != "$gid $stateread_gid" ) ||
      "$(sudo passwd -S jarvis | awk '{print $2}')" != L ]]; then
  die "incompatible jarvis account (uid=$uid gid=$gid home=$account_home shell=$account_shell); review it, do not silently alter it"
fi
echo "ok: jarvis account uid=$uid gid=$gid (system range <= $sys_uid_max), nologin, locked"
# Review gate (runbook Stage 2): no sudo grant may apply to jarvis, including host-wide rules.
# A listed grant STOPs; anything but the plain "not allowed" answer is inconclusive and STOPs;
# the "not allowed" answer still needs the operator's YES after reading it.
echo "+ sudo -l -U jarvis"
sudo_out=$(LC_ALL=C sudo -l -U jarvis 2>&1) || true
printf '%s\n' "$sudo_out"
if printf '%s\n' "$sudo_out" | grep -q 'may run the following commands'; then
  die "sudo grants apply to jarvis (listed above); remove them before continuing"
fi
if ! printf '%s\n' "$sudo_out" | grep -q 'is not allowed to run sudo'; then
  die "'sudo -l -U jarvis' was inconclusive (output above); review the sudoers policy by hand"
fi
read -r -p "Type YES if you reviewed the sudoers policy and no sudo grant applies to jarvis: " ans2
[ "$ans2" = "YES" ] || { echo aborted; exit 1; }

# ---------------------------------------------------------------- Stage 2: state-writer account (F-093 R1)
# jarvis-state owns every protected runtime store; jarvis never does. jarvis-stateread is the
# traverse-only group of /srv/jarvis/state with exactly one member, jarvis.
if ! getent passwd jarvis-state >/dev/null; then
  if getent group jarvis-state >/dev/null; then die 'jarvis-state group exists without account'; fi
  run sudo useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jarvis-state
fi
IFS=: read -r s_account _ s_uid s_gid _ s_home s_shell < <(getent passwd jarvis-state)
if [[ "$s_account" != jarvis-state || "$s_uid" -eq 0 || "$s_uid" -gt "$sys_uid_max" ||
      "$s_home" != /nonexistent || "$s_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis-state)" != jarvis-state || "$(id -G jarvis-state)" != "$s_gid" ||
      -n "$(getent group jarvis-state | cut -d: -f4)" ||
      "$(awk -F: -v g="$s_gid" '$4 == g' /etc/passwd | wc -l)" -ne 1 ||
      "$(sudo passwd -S jarvis-state | awk '{print $2}')" != L ]]; then
  die "incompatible jarvis-state account; review it, do not silently alter it"
fi
getent group jarvis-stateread >/dev/null || run sudo groupadd --system jarvis-stateread
id -nG jarvis | tr ' ' '\n' | grep -qx jarvis-stateread || run sudo usermod -a -G jarvis-stateread jarvis
test "$(getent group jarvis-stateread | cut -d: -f4)" = jarvis || die "jarvis-stateread members must be exactly jarvis"
for a in jarvis jarvis-state; do
  sudo test ! -e "/var/lib/systemd/linger/$a" || die "linger enabled for $a"
done
state_sudo_out=$(LC_ALL=C sudo -l -U jarvis-state 2>&1) || true
printf '%s\n' "$state_sudo_out" | grep -q 'is not allowed to run sudo' ||
  die "'sudo -l -U jarvis-state' does not say 'not allowed'; review the sudoers policy by hand"
echo "ok: jarvis-state account uid=$s_uid gid=$s_gid, no members, nologin, locked; jarvis-stateread = {jarvis}"
# The state writer admits a sweep heartbeat only if same-UID processes cannot ptrace the sweep.
# Reported only; this script never changes the sysctl.
ps_scope=$(cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo missing)
case "$ps_scope" in
  1|2|3) echo "ok: kernel.yama.ptrace_scope=$ps_scope" ;;
  *) echo "WARNING: kernel.yama.ptrace_scope=$ps_scope (need 1 or higher): the R1 preflight refuses (no GO) and the state writer refuses every SWEEP_PASS; not changed here" >&2 ;;
esac

# ---------------------------------------------------------------- Stage 2: layout
# No symlinks on the HALT path, the store path or the interlock path (owner Decision 13).
for p in /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state /var /var/lib /var/lib/jarvis-interlock; do
  if [ -L "$p" ]; then die "$p is a symlink; B6 halts FAIL_CLOSED on a symlinked anchor/HALT (Decision 13)"; fi
done
# Ancestors B6 walks that this script does not create: root-owned, not group/other-writable.
for d in / /etc /var /var/lib; do
  read -r o_uid o_mode < <(stat -c '%u %a' "$d")
  if [ "$o_uid" != 0 ] || (( 8#$o_mode & 8#022 )); then die "$d must be root-owned and not group/other-writable (uid $o_uid mode $o_mode)"; fi
done

run sudo mkdir -p /etc/jarvis
run sudo chown -h root:root /etc/jarvis
run sudo chmod 755 /etc/jarvis
run sudo install -d -o root -g root -m 0755 /srv /srv/jarvis
for d in / /etc /srv /srv/jarvis; do
  test "$(stat -c '%U:%G %a' "$d")" = 'root:root 755' || die "unexpected ownership or mode on $d: $(stat -c '%U:%G %a' "$d")"
  if sudo -u jarvis test -w "$d"; then die "jarvis can write $d"; fi
done
run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups
# B6 safety store, layout v2 (F-093 R1): root-owned, sticky, writable by the state writer's group only.
run sudo install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety
# Protected runtime state: owned by jarvis-state; jarvis may only traverse (group jarvis-stateread).
run sudo install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state
# cp0708 interlock record directory, root:root 0700 (01-CORE-ENGINE/deploy/cp0708/README.md on
# fix/b6-rebase-1210, #83). It is in the unit's ReadWritePaths, so it must exist before
# jarvis-platform.service can start.
run sudo install -d -o root -g root -m 0700 /var/lib/jarvis-interlock
# Night Shift clone root (COUNCIL-m1-hostfix-r1 B1), jarvis:jarvis 0750, outside /srv/jarvis (the
# approved-repo deny list refuses JARVIS_HOME and JARVIS_DATA). Also in the unit's ReadWritePaths.
run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos

# Start HALTED (runbook Stage 2). The HALT file is root-owned: tripping and clearing are
# operator-only, and the jarvis account must not be able to remove it. B6 accepts HALT only as a
# real, single-link root:root 0644 file: touch + chown + chmod, never ln -s (Decision 13).
# /etc/jarvis is locked (root:root 755) above; re-check it and the symlink now, so nobody else
# can have planted HALT as a symlink between the first check and the write.
test "$(stat -c '%U:%G %a %F' /etc/jarvis)" = "root:root 755 directory" || die "/etc/jarvis is not root:root 755 directory"
if [ -L /etc/jarvis ] || [ -L /etc/jarvis/HALT ]; then die "/etc/jarvis or HALT is a symlink (Decision 13)"; fi
run sudo touch /etc/jarvis/HALT
run sudo chown -h root:root /etc/jarvis/HALT
run sudo chmod 0644 /etc/jarvis/HALT

# ---------------------------------------------------------------- read-only checks (STOP on any)
case "$(sudo stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" in
  "root:root 644 1 regular empty file"|"root:root 644 1 regular file") ;;
  *) die "HALT is not a root:root 0644 single-link regular file: $(sudo stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" ;;
esac
test "$(stat -c '%U:%G %a %F' /srv/jarvis/safety)" = "root:jarvis-state 1771 directory" || die "safety store is not root:jarvis-state 1771"
test "$(sudo stat -c '%U:%G %a %F' /srv/jarvis/state)" = "jarvis-state:jarvis-stateread 710 directory" || die "/srv/jarvis/state is not jarvis-state:jarvis-stateread 710"
test "$(sudo stat -c '%U:%G %a %F' /var/lib/jarvis-interlock)" = "root:root 700 directory" || die "/var/lib/jarvis-interlock is not root:root 700"
# Same mount and same device as /: the B6 directory walk refuses any other mount here.
root_dev=$(stat -c '%d' /)
for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety /var /var/lib /var/lib/jarvis-interlock; do
  test "$(sudo findmnt -n -o TARGET --target "$d")" = / || die "$d is not on the / mount (findmnt: $(sudo findmnt -n -o TARGET --target "$d"))"
  test "$(sudo stat -c '%d' "$d")" = "$root_dev" || die "$d is not on the same device as /"
done
# No POSIX ACL on any walked directory or on HALT. Same method as the runbook Stage 2 block:
# only ENODATA counts as "no ACL"; EOPNOTSUPP refuses. (core/safety_binding.py additionally
# lists xattrs first; the ACL verdict is the same. getfacl is not used: it shows the mode bits
# as an ACL where none is stored.)
sudo python3 -I - / /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state /var /var/lib /var/lib/jarvis-interlock <<'PY'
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
                sys.exit(f"STOP: cannot verify POSIX ACL absence on {path}: {exc}")
            sys.exit(f"STOP: POSIX ACL present on {path}")
    finally:
        os.close(fd)
PY
echo "ok: layout, modes, same mount/device as /, no POSIX ACLs"

# Verify neither service account can clear the halt (runbook Stage 2; non-mutating, CONTRACT-B6-R1 R-6).
for p in /etc/jarvis /etc/jarvis/HALT; do
  for a in jarvis jarvis-state; do
    if sudo -u "$a" test -w "$p"; then
      echo "STOP: $a can write $p. The kill switch is decoration here." >&2
      exit 1
    fi
  done
done
echo "ok: jarvis can neither remove HALT nor write in /etc/jarvis (nor can jarvis-state)"

# ---------------------------------------------------------------- Stage 5: env files (from COMMIT)
install_env() {  # install_env <path in repo> <destination>
  if [ -f "$2" ]; then echo "keep: $2 exists (not replaced)"; return; fi
  if in_commit "$1"; then
    local t; t=$(mktemp)
    from_commit "$1" "$t"
    run sudo install -o root -g root -m 0644 "$t" "$2"
    rm -f "$t"
  else
    echo "No $1 at the reviewed commit; create $2 per runbook Stage 5 (root:root 0644)."
  fi
}
install_env 01-CORE-ENGINE/deploy/env/jarvis.env.template /etc/jarvis/jarvis.env
# Platform overrides (planner provider): loaded after jarvis.env by jarvis-platform.service.
install_env deploy/env/jarvis-platform.env.example /etc/jarvis/jarvis-platform.env

# ---------------------------------------------------------------- Stage 3 (first install only)
# Installs the CONTENTS of 01-CORE-ENGINE/ at the given commit, root-owned, with a jarvis-owned
# workspace/ and a source-commit receipt. A redeploy over an existing app is NOT done here: use
# runbook Stage 3 (quiesce, staged swap) for that.
if [ -n "$APP_SRC" ]; then
  if [ -e "$APP" ] || [ -L "$APP" ]; then
    echo "skip: $APP already exists; redeploy with runbook Stage 3 (not this script)."
  else
    STAGE=$(sudo mktemp -d /srv/jarvis/.app-install.XXXXXXXX)
    run sudo install -d -o root -g root -m 0755 "$STAGE/app"
    echo "+ git -C $APP_SRC archive --format=tar $FULL 01-CORE-ENGINE | sudo tar -x -C $STAGE/app --strip-components=1 --no-same-owner"
    git -C "$APP_SRC" archive --format=tar "$FULL" 01-CORE-ENGINE |
      sudo tar -x -C "$STAGE/app" --strip-components=1 --no-same-owner \
        --exclude='01-CORE-ENGINE/workspace' --exclude='01-CORE-ENGINE/workspace/*'
    sudo test ! -e "$STAGE/app/workspace" || die "the archive contained workspace/"
    # Normalize in the staging dir, so only a correct tree is ever published at $APP.
    echo "+ sudo find $STAGE/app ... chown -h root:root / chmod 0755 dirs / u=rwX,go=rX files"
    sudo find "$STAGE/app" -exec chown -h root:root {} +
    sudo find "$STAGE/app" -type d -exec chmod 0755 {} +
    sudo find "$STAGE/app" -type f -exec chmod u=rwX,go=rX {} +
    run sudo install -d -o jarvis -g jarvis -m 0750 "$STAGE/app/workspace"
    run sudo mv -T -- "$STAGE/app" "$APP"
    test "$(stat -c '%U:%G %a' "$APP")" = 'root:root 755' || die "$APP is not root:root 755"
    if sudo -u jarvis test -w "$APP"; then die "jarvis can write $APP"; fi
    test "$(stat -c '%U:%G %a' "$APP/workspace")" = 'jarvis:jarvis 750' || die "$APP/workspace is not jarvis:jarvis 750"
    sudo -u jarvis test -w "$APP/workspace" || die "jarvis cannot write $APP/workspace"
    # Receipt last and atomically (runbook Stage 3).
    PENDING=$(sudo mktemp /srv/jarvis/.app-source-commit.XXXXXXXX)
    printf '%s\n' "$FULL" | sudo tee "$PENDING" >/dev/null
    run sudo chown root:root "$PENDING"
    run sudo chmod 0644 "$PENDING"
    run sudo rmdir -- "$STAGE"
    run sudo mv -T -- "$PENDING" /srv/jarvis/app.source-commit
    echo "ok: app $FULL installed root-owned at $APP"
  fi
else
  echo "No repo checkout given: copy the app per runbook Stage 3 (root-owned $APP, jarvis 0750 workspace/)."
fi

# ---------------------------------------------------------------- Stage 4: venv (root-owned)
# Root creates and maintains the venv: the daemon executes it and must not replace it.
# Network: requirements are not version-pinned (owner approval needed, Decision 10).
if [ -d "$APP" ]; then
  run sudo -H python3 -I -m venv /srv/jarvis/venv
  run sudo -H /srv/jarvis/venv/bin/python -I -m pip install --upgrade pip
  run sudo -H /srv/jarvis/venv/bin/python -I -m pip install pytest pytest-cov
  # MANDATORY for the full hermetic baseline (runbook Stage 4):
  run sudo -H /srv/jarvis/venv/bin/python -I -m pip install -r "$APP/capabilities/requirements.txt"
  # The platform daemon's own requirements (jarvis-platform.service):
  if [ -f "$APP/jarvis_platform/requirements.txt" ]; then
    run sudo -H /srv/jarvis/venv/bin/python -I -m pip install -r "$APP/jarvis_platform/requirements.txt"
  fi
  run sudo chown -hR root:root /srv/jarvis/venv
  run sudo find /srv/jarvis/venv -type d -exec chmod 0755 {} +
  run sudo find /srv/jarvis/venv -type f -exec chmod u=rwX,go=rX {} +
else
  echo "No $APP yet: create the venv per runbook Stage 4 after the app copy."
fi

# ---------------------------------------------------------------- /etc/wsl.conf (W4, from COMMIT)
# Takes effect only after 'wsl.exe --shutdown' on Windows. Automount goes off with it, so /mnt/c
# disappears: the app has already been copied above.
if in_commit deploy/wsl/wsl.conf.template; then
  me=$(id -un)
  [[ "$me" =~ ^[a-z_][a-z0-9_-]*$ && "$me" != root && "$me" != jarvis ]] || die "default user '$me' is not a plain admin account name"
  tpl=$(mktemp); tmp=$(mktemp)
  from_commit deploy/wsl/wsl.conf.template "$tpl"
  sed "s/__DEFAULT_USER__/$me/" "$tpl" > "$tmp"
  rm -f "$tpl"
  replace=yes
  if [ -f /etc/wsl.conf ] && ! cmp -s "$tmp" /etc/wsl.conf; then
    echo "Existing /etc/wsl.conf differs from the template (diff below: - existing, + template):"
    diff -u /etc/wsl.conf "$tmp" || true
    backup="/etc/wsl.conf.bak.$(date +%Y%m%dT%H%M%S)"
    run sudo cp -p /etc/wsl.conf "$backup"
    read -r -p "Type YES to replace /etc/wsl.conf with the template (backup: $backup): " ans3
    [ "$ans3" = "YES" ] || replace=no
  fi
  if [ "$replace" = yes ]; then
    run sudo install -o root -g root -m 0644 "$tmp" /etc/wsl.conf
    echo "ok: /etc/wsl.conf written (default user $me). Apply it from Windows: wsl.exe --shutdown"
  else
    warn "/etc/wsl.conf kept as it was; check it has systemd=true, interop off, automount off"
  fi
  rm -f "$tmp"
else
  warn "no wsl.conf template at the reviewed commit: write /etc/wsl.conf from deploy/wsl/wsl.conf.template by hand"
fi

# ---------------------------------------------------------------- read-only runtime checks
pid1=$(ps -p 1 -o comm= | tr -d ' ')
if [ "$pid1" != systemd ]; then
  warn "PID 1 is '$pid1', not systemd: run 'wsl.exe --shutdown' on Windows so wsl.conf systemd=true applies, then re-check 'ps -p 1 -o comm='"
fi
if [ -e /proc/sys/fs/binfmt_misc/WSLInterop ] || [ -e /proc/sys/fs/binfmt_misc/WSLInterop-late ]; then
  warn "Windows interop is still on (WSLInterop registered): it goes off after 'wsl.exe --shutdown' with the new wsl.conf"
fi

echo
echo "JARVIS is HALTED: /etc/jarvis/HALT exists (root:root 0644). Only the operator clears it."
echo "NOT DONE, ON PURPOSE: runbook Stage 5b (B6 safety enrollment: manifest, store, witness) is a"
echo "STOP until a reviewed enrollment command exists (owner Decision 20). Without it the B6 kill"
echo "switch has no manifest and fails closed: the kernel stays halted ('safety binding unavailable')"
echo "even if HALT is removed, and jarvis-platform.service refuses to start while HALT exists."
echo "Caveat: any Windows process of your user can run 'wsl -u root' and remove HALT (see deploy/wsl/README.md)."
echo "Next: deploy/check/enforcement-check.sh (expect ADVISORY: halted, binding unverified)."
echo "No unit was installed or started."
if [ "${#WARNINGS[@]}" -gt 0 ]; then
  echo
  echo "WARNINGS (${#WARNINGS[@]}):"
  for w in "${WARNINGS[@]}"; do echo "  - $w"; done
fi
