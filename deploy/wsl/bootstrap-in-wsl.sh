#!/usr/bin/env bash
# Run INSIDE the dedicated WSL2 distro "jarvis-kernel" (owner Decision 34, W3) as a normal
# sudo-capable user (not root). Lays out the host per HARDWARE_RUNBOOK.md Stage 2 (owners and
# modes), a first-install form of Stage 3 (app copied root-owned) and Stage 5 (env file), and
# STOPS before Stage 5b: B6 enrollment is a STOP until a reviewed enrollment command exists
# (owner Decision 20). This script never writes /etc/jarvis/safety-manifest.json, never creates
# the safety DB or witness, and installs or starts no unit (F-093/F-094).
# Every changing command is printed first. Read-only checks are the runbook's own and STOP loudly.
# Not yet run on any host (no WSL2 was available to the builder).
#
# Usage: bash deploy/wsl/bootstrap-in-wsl.sh [REPO_CHECKOUT [COMMIT]]
#   REPO_CHECKOUT  a git clone of the reviewed code (needed for the env files, the app copy,
#                  the requirements and /etc/wsl.conf)
#   COMMIT         the reviewed commit to install (default HEAD of REPO_CHECKOUT)
set -euo pipefail
APP_SRC="${1:-}"
COMMIT="${2:-HEAD}"
APP=/srv/jarvis/app
run() { echo "+ $*"; "$@"; }
die() { echo "STOP: $*" >&2; exit 1; }
WARNINGS=()
warn() { echo "WARNING: $*" >&2; WARNINGS+=("$*"); }

if [ "$(id -u)" -eq 0 ]; then echo "Run as a normal sudo user, not root." >&2; exit 1; fi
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
if [[ "$account" != jarvis || "$uid" -eq 0 || "$uid" -gt "$sys_uid_max" ||
      "$gid" -eq 0 || "$account_home" != /home/jarvis || "$account_shell" != /usr/sbin/nologin ||
      "$(id -gn jarvis)" != jarvis || "$(id -G jarvis)" != "$gid" ||
      "$(sudo passwd -S jarvis | awk '{print $2}')" != L ]]; then
  die "incompatible jarvis account (uid=$uid gid=$gid home=$account_home shell=$account_shell); review it, do not silently alter it"
fi
echo "ok: jarvis account uid=$uid gid=$gid (system range <= $sys_uid_max), nologin, locked"
echo "Manual review gate (runbook Stage 2): no sudo grant may apply to jarvis. Output of 'sudo -l -U jarvis':"
sudo -l -U jarvis || true

# ---------------------------------------------------------------- Stage 2: layout
# No symlinks on the HALT path or the store path (owner Decision 13): touch would follow one.
for p in /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /var/lib/jarvis-interlock; do
  if [ -L "$p" ]; then die "$p is a symlink; B6 halts FAIL_CLOSED on a symlinked anchor/HALT (Decision 13)"; fi
done

run sudo mkdir -p /etc/jarvis
run sudo chown root:root /etc/jarvis
run sudo chmod 755 /etc/jarvis
run sudo install -d -o root -g root -m 0755 /srv /srv/jarvis
for d in / /srv /srv/jarvis; do
  test "$(stat -c '%U:%G %a' "$d")" = 'root:root 755' || die "unexpected ownership or mode on $d: $(stat -c '%U:%G %a' "$d")"
  if sudo -u jarvis test -w "$d"; then die "jarvis can write $d"; fi
done
run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups
# B6 safety store: root-owned, sticky, writable by the daemon's primary group only.
run sudo install -d -o root -g jarvis -m 1770 /srv/jarvis/safety
# cp0708 interlock record directory (root:root 0700; deploy/cp0708/README.md). It is in the unit's
# ReadWritePaths, so it must exist before jarvis-platform.service can start.
run sudo install -d -o root -g root -m 0700 /var/lib/jarvis-interlock

# Start HALTED (runbook Stage 2). The HALT file is root-owned: tripping and clearing are
# operator-only, and the jarvis account must not be able to remove it. B6 accepts HALT only as a
# real, single-link root:root 0644 file: touch + chown + chmod, never ln -s (Decision 13).
run sudo touch /etc/jarvis/HALT
run sudo chown root:root /etc/jarvis/HALT
run sudo chmod 0644 /etc/jarvis/HALT

# ---------------------------------------------------------------- read-only checks (STOP on any)
test "$(stat -c '%U:%G %a %F' /etc/jarvis)" = "root:root 755 directory" || die "/etc/jarvis is not root:root 755 directory"
case "$(sudo stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" in
  "root:root 644 1 regular empty file"|"root:root 644 1 regular file") ;;
  *) die "HALT is not a root:root 0644 single-link regular file: $(sudo stat -c '%U:%G %a %h %F' /etc/jarvis/HALT)" ;;
esac
test "$(stat -c '%U:%G %a %F' /srv/jarvis/safety)" = "root:jarvis 1770 directory" || die "safety store is not root:jarvis 1770"
test "$(sudo stat -c '%U:%G %a %F' /var/lib/jarvis-interlock)" = "root:root 700 directory" || die "/var/lib/jarvis-interlock is not root:root 700"
# Same mount and same device as /: the B6 directory walk refuses any other mount here.
root_dev=$(stat -c '%d' /)
for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety; do
  test "$(findmnt -n -o TARGET --target "$d")" = / || die "$d is not on the / mount (findmnt: $(findmnt -n -o TARGET --target "$d"))"
  test "$(stat -c '%d' "$d")" = "$root_dev" || die "$d is not on the same device as /"
done
# No POSIX ACL on any walked directory or on HALT. Same method as core/safety_binding.py
# refuse_posix_acl and the runbook: only ENODATA counts as "no ACL"; EOPNOTSUPP refuses.
# (Stricter than getfacl, which prints the mode bits as an ACL where none is stored.)
sudo python3 -I - / /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety <<'PY'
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

# ---------------------------------------------------------------- Stage 5: env files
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

# ---------------------------------------------------------------- Stage 3 (first install only)
# Installs the CONTENTS of 01-CORE-ENGINE/ at the given commit, root-owned, with a jarvis-owned
# workspace/ and a source-commit receipt. A redeploy over an existing app is NOT done here: use
# runbook Stage 3 (quiesce, staged swap) for that.
if [ -n "$APP_SRC" ]; then
  if [ -e "$APP" ] || [ -L "$APP" ]; then
    echo "skip: $APP already exists; redeploy with runbook Stage 3 (not this script)."
  else
    FULL=$(git -C "$APP_SRC" rev-parse --verify "$COMMIT^{commit}")
    STAGE=$(sudo mktemp -d /srv/jarvis/.app-install.XXXXXXXX)
    run sudo install -d -o root -g root -m 0755 "$STAGE/app"
    echo "+ git -C $APP_SRC archive --format=tar $FULL 01-CORE-ENGINE | sudo tar -x -C $STAGE/app --strip-components=1 --no-same-owner"
    git -C "$APP_SRC" archive --format=tar "$FULL" 01-CORE-ENGINE |
      sudo tar -x -C "$STAGE/app" --strip-components=1 --no-same-owner \
        --exclude='01-CORE-ENGINE/workspace' --exclude='01-CORE-ENGINE/workspace/*'
    sudo test ! -e "$STAGE/app/workspace" || die "the archive contained workspace/"
    run sudo mv -T -- "$STAGE/app" "$APP"
    run sudo rmdir -- "$STAGE"
    echo "+ sudo find $APP ... chown -h root:root / chmod 0755 dirs / u=rwX,go=rX files"
    sudo find "$APP" -exec chown -h root:root {} +
    sudo find "$APP" -type d -exec chmod 0755 {} +
    sudo find "$APP" -type f -exec chmod u=rwX,go=rX {} +
    run sudo install -d -o jarvis -g jarvis -m 0750 "$APP/workspace"
    test "$(stat -c '%U:%G %a' "$APP")" = 'root:root 755' || die "$APP is not root:root 755"
    if sudo -u jarvis test -w "$APP"; then die "jarvis can write $APP"; fi
    test "$(stat -c '%U:%G %a' "$APP/workspace")" = 'jarvis:jarvis 750' || die "$APP/workspace is not jarvis:jarvis 750"
    printf '%s\n' "$FULL" | sudo tee /srv/jarvis/app.source-commit >/dev/null
    run sudo chown root:root /srv/jarvis/app.source-commit
    run sudo chmod 0644 /srv/jarvis/app.source-commit
    echo "ok: app $FULL installed root-owned at $APP"
  fi
else
  echo "No repo checkout given: copy the app per runbook Stage 3 (root-owned $APP, jarvis 0750 workspace/)."
fi

# venv is root-owned: the daemon executes it and must not replace it.
run sudo python3 -m venv /srv/jarvis/venv
if [ -f "$APP/jarvis_platform/requirements.txt" ]; then
  # Note: requirements are not version-pinned; this installs whatever is current (network).
  run sudo /srv/jarvis/venv/bin/pip install -r "$APP/jarvis_platform/requirements.txt"
else
  echo "No $APP/jarvis_platform/requirements.txt yet: install the requirements after the app copy."
fi

# ---------------------------------------------------------------- /etc/wsl.conf (W4)
# Takes effect only after 'wsl.exe --shutdown' on Windows. Automount goes off with it, so /mnt/c
# disappears: the app has already been copied above.
WSLCONF="${APP_SRC:+$APP_SRC/deploy/wsl/wsl.conf.template}"
if [ -n "${WSLCONF:-}" ] && [ -f "$WSLCONF" ]; then
  me=$(id -un)
  [[ "$me" =~ ^[a-z_][a-z0-9_-]*$ && "$me" != root && "$me" != jarvis ]] || die "default user '$me' is not a plain admin account name"
  tmp=$(mktemp)
  sed "s/__DEFAULT_USER__/$me/" "$WSLCONF" > "$tmp"
  if [ -f /etc/wsl.conf ] && ! cmp -s "$tmp" /etc/wsl.conf && [ ! -e /etc/wsl.conf.pre-jarvis ]; then
    run sudo cp -p /etc/wsl.conf /etc/wsl.conf.pre-jarvis
  fi
  run sudo install -o root -g root -m 0644 "$tmp" /etc/wsl.conf
  rm -f "$tmp"
  echo "ok: /etc/wsl.conf written (default user $me). Apply it from Windows: wsl.exe --shutdown"
else
  warn "no wsl.conf template (pass the repo checkout): write /etc/wsl.conf from deploy/wsl/wsl.conf.template by hand"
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
