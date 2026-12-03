# RUNBOOK STAGE 3 verbatim (HARDWARE_RUNBOOK.md:173-279); only REPO and COMMIT filled in
echo "== clone =="
# Variant s3b (2026-12-03): the VM has no GitHub credentials, so clone from a git bundle
# of the pinned commit copied from the laptop (sha256 9E598AF4...C477). Stage 3 block below is unchanged.
sha256sum "$HOME/gateb/jarvis-56ab895.bundle"
[ -d "$HOME/JARVIS/.git" ] || git clone -q "$HOME/gateb/jarvis-56ab895.bundle" "$HOME/JARVIS"
git -C "$HOME/JARVIS" cat-file -t 56ab8956bf7603c4418834d53c4ff26040dbd044
echo "== STAGE 3 =="
( set -euo pipefail
REPO=$HOME/JARVIS          # operator's clone of the repository
COMMIT=56ab8956bf7603c4418834d53c4ff26040dbd044   # full commit id of the reviewed code
FULL=$(git -C "$REPO" rev-parse --verify "$COMMIT^{commit}")

# Install only the CONTENTS of 01-CORE-ENGINE/ from the reviewed commit,
# including hidden entries such as .campaign/. The H0 modules are already
# in that directory. Do not unpack any other archive over the copy.
APP=/srv/jarvis/app
RECEIPT=/srv/jarvis/app.source-commit
STAGE=$(sudo mktemp -d /srv/jarvis/.app-install.XXXXXXXX)
trap 'sudo rm -rf -- "$STAGE"' EXIT
sudo install -d -o root -g root -m 0755 "$STAGE/app"
git -C "$REPO" archive --format=tar "$FULL" 01-CORE-ENGINE |
  sudo tar -x -C "$STAGE/app" --strip-components=1 \
    --exclude='01-CORE-ENGINE/workspace' --exclude='01-CORE-ENGINE/workspace/*'

# Confirm the runtime path was excluded and validate the old paths.
sudo test ! -e "$STAGE/app/workspace"
sudo test ! -L "$STAGE/app/workspace"
if [ -L "$APP" ] || { [ -e "$APP" ] && [ ! -d "$APP" ]; } ||
   [ -L "$APP/workspace" ] || { [ -e "$APP/workspace" ] && [ ! -d "$APP/workspace" ]; }; then
  echo "STOP: expected real directories for app and workspace" >&2
  exit 1
fi
KEEP_WORKSPACE=no
if [ -d "$APP/workspace" ]; then
  KEEP_WORKSPACE=yes
fi
printf 'Install staging directory: %s\n' "$STAGE"
# From here on, retain staged files on failure for operator recovery.
trap - EXIT
sudo rm -f -- "$RECEIPT"
if [ -d "$APP" ]; then
  sudo mv -T -- "$APP" "$STAGE/previous"
fi
if [ "$KEEP_WORKSPACE" = yes ]; then
  sudo mv -T -- "$STAGE/previous/workspace" "$STAGE/app/workspace"
fi
sudo mv -T -- "$STAGE/app" "$APP"

# Apply after installation AND every update. Never traverse runtime workspace.
sudo find "$APP" -path "$APP/workspace" -prune -o -exec chown -h root:root {} +
sudo find "$APP" -path "$APP/workspace" -prune -o -type d -exec chmod 0755 {} +
sudo find "$APP" -path "$APP/workspace" -prune -o -type f -exec chmod u=rwX,go=rX {} +
# Workspace lives INSIDE the app tree. Set only its top-level ownership/mode.
sudo install -d -o jarvis -g jarvis -m 0750 "$APP/workspace"

cd "$APP"
# Keep these lists in sync with security/scope_guard.py FORBIDDEN_RELATIVE.
for f in core/safety.py core/autonomy.py core/identity.py core/audit_log.py \
         core/bootstrap.py core/recovery_authorization.py core/mission_runner.py \
         security/trust_engine.py security/permissions.py \
         security/scope_guard.py security/path_containment.py; do
  if [ -f "$f" ]; then
    sudo chown root:root "$f"
    sudo chmod 644 "$f"
  fi
done

# Config files, if your repo has them
for f in configs/permissions.yaml configs/risk_tiers.yaml configs/services.yaml \
         configs/objectives.json pytest.ini \
         agents/registry.py core/tool_registry.py security/protected_state_registry.py; do
  if [ -f "$f" ]; then
    sudo chown root:root "$f"
    sudo chmod 644 "$f"
  fi
done

# Parent directories too â€” a writable directory means the file can be replaced.
# Checked one by one: the tracked engine tree has no agents/ (optional paths are
# skipped visibly), and a failure on a present directory stops the block.
for d in core security configs agents tools; do
  [ -d "$d" ] || { echo "skip: $d (not present)"; continue; }
  sudo chown root:root "$d"
  sudo chmod 755 "$d"
done

# Immediate-parent checks do not replace ancestor protection.
for d in / /srv /srv/jarvis "$APP"; do
  layout=$(stat -c '%U:%G %a' "$d")
  if [ "$layout" != 'root:root 755' ]; then
    echo "STOP: unexpected ownership or mode on $d: $layout" >&2
    exit 1
  fi
  writable=$(sudo -u jarvis bash -c 'if [ -w "$1" ]; then echo yes; else echo no; fi' bash "$d")
  if [ "$writable" != no ]; then
    echo "STOP: jarvis can write $d" >&2
    exit 1
  fi
done
test "$(stat -c '%U:%G %a' "$APP/workspace")" = 'jarvis:jarvis 750'
sudo -u jarvis test -w "$APP/workspace"

# Stage 8 reads this receipt. Publish it atomically as the last install step.
# Data, backups and the venv are siblings of app and outside this swap.
sudo test ! -e "$STAGE/previous/workspace"
sudo rm -rf --one-file-system -- "$STAGE/previous"
PENDING=$(sudo mktemp /srv/jarvis/.app-source-commit.XXXXXXXX)
printf '%s\n' "$FULL" | sudo tee "$PENDING" >/dev/null
sudo chown root:root "$PENDING"
sudo chmod 0644 "$PENDING"
sudo rmdir -- "$STAGE"
sudo mv -T -- "$PENDING" "$RECEIPT"
)
echo "stage3-exit=$?"
cat /srv/jarvis/app.source-commit; stat -c '%U:%G %a %n' /srv/jarvis/app /srv/jarvis/app/workspace
