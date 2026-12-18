#!/usr/bin/env bash
# build-sandbox-image.sh - run AS ROOT inside the jarvis-kernel distro, after
# install-docker-in-wsl.sh. Builds the JARVIS sandbox image from deploy/sandbox/Dockerfile
# with the rootless engine of the jarvis account, and records the image id in
# /etc/jarvis/jarvis-sandbox-image.env (root:root 0644), which jarvis-platform.service reads
# through the drop-in 20-nightshift.conf (owner Decisions 40 and 45).
#
# STATUS: UNVERIFIED-ON-HOST. No engine existed on the builder host; only --dry-run has run.
# deploy/sandbox/Dockerfile arrives with the M1 integration branch (WP-04); on a branch without
# it this script says so and stops.
#
# Rules it keeps:
#   - REFUSES to build while the Dockerfile's base image is not digest-pinned
#     (FROM name@sha256:<64 hex>). The Dockerfile explains how to pin it. No flag skips this.
#   - The build runs as the jarvis account against the rootless engine, never as root.
#   - Network is needed for the build only (base image, pinned pytest wheel).
#   - It does not start, enable or restart the JARVIS daemon and never touches HALT.
#
# The record file:
#   JARVIS_SANDBOX_IMAGE=<tag>                the name the sandbox runner uses (get_runner())
#   JARVIS_SANDBOX_IMAGE_ID=sha256:<64 hex>   the image id (digest of the image config)
#   JARVIS_SANDBOX_BASE_IMAGE=<FROM value>    the digest-pinned base
#   JARVIS_SANDBOX_DOCKERFILE_SHA256=<hex>    the Dockerfile that was built
# run-acceptance.sh and nightshift-nightly.sh refuse to run a task when the tag no longer
# resolves to the recorded id. (The runner itself reads only JARVIS_SANDBOX_IMAGE today.)
#
# Usage:  bash deploy/nightshift/build-sandbox-image.sh [--source-dir DIR] [--tag NAME:TAG] [--dry-run]
#   --source-dir  the reviewed tree that holds deploy/sandbox/. Default: the tree this script is in.
#   --tag         default jarvis-sandbox:py312 (the runner's DEFAULT_IMAGE).
#   --dry-run     print every step and check; change nothing; needs no root and no engine.
set -euo pipefail
umask 022
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

NS_DRY_RUN=0
SRC=""
TAG=jarvis-sandbox:py312
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) NS_DRY_RUN=1 ;;
    --source-dir) [ "$#" -ge 2 ] || { echo "STOP: --source-dir needs a value" >&2; exit 1; }; SRC="$2"; shift ;;
    --tag) [ "$#" -ge 2 ] || { echo "STOP: --tag needs a value" >&2; exit 1; }; TAG="$2"; shift ;;
    -h|--help) sed -n '2,30p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "STOP: unknown argument: $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done
# shellcheck source=deploy/nightshift/lib-nightshift.sh
. "$HERE/lib-nightshift.sh"
[ -n "$SRC" ] || SRC="$(cd "$HERE/../.." && pwd)"
printf '%s' "$TAG" | grep -Eq '^[a-z0-9][a-z0-9._/-]{0,100}:[A-Za-z0-9_][A-Za-z0-9._-]{0,60}$' || ns_die "--tag must look like name:tag (got '$TAG')"

DOCKERFILE="$SRC/deploy/sandbox/Dockerfile"
CONTEXT="$NS_STATE_DIR/sandbox-context"
HISTORY="$NS_STATE_DIR/sandbox-image-history.log"

ns_say "build-sandbox-image: $DOCKERFILE -> $TAG (UNVERIFIED-ON-HOST script)"
[ "$NS_DRY_RUN" -eq 1 ] && ns_say "DRY-RUN: nothing will be changed; every step and check is printed."

# ---------------------------------------------------------------- Dockerfile text checks (also in a dry run)
BASE="<base image of the Dockerfile>"
DF_SHA="<sha256 of the Dockerfile>"
PINNED=0
if [ ! -f "$DOCKERFILE" ]; then
  if [ "$NS_DRY_RUN" -eq 1 ]; then
    ns_say "DRY-RUN: a real run REFUSES here: $DOCKERFILE does not exist on this branch (it arrives with the M1 integration branch, WP-04)"
  else
    ns_die "$DOCKERFILE does not exist. It arrives with the M1 integration branch (WP-04). Nothing was built."
  fi
else
  ns_refuse_cr_bom "$DOCKERFILE"
  [ "$(grep -Ec '^FROM[[:space:]]' "$DOCKERFILE")" = 1 ] || ns_die "$DOCKERFILE must have exactly one FROM line"
  BASE=$(grep -E '^FROM[[:space:]]' "$DOCKERFILE" | awk '{print $2}')
  DF_SHA=$(sha256sum "$DOCKERFILE" | awk '{print $1}')
  if printf '%s' "$BASE" | grep -Eq '^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$'; then
    PINNED=1
    ns_say "ok: base image is digest-pinned: $BASE"
  elif [ "$NS_DRY_RUN" -eq 1 ]; then
    ns_say "DRY-RUN: a real run REFUSES here: the base image '$BASE' is not digest-pinned (FROM name@sha256:<64 hex>). Pin it as the Dockerfile's PIN-PENDING block says, in a reviewed change."
  else
    ns_die "the base image '$BASE' is not digest-pinned (FROM name@sha256:<64 hex>). Pin it as the Dockerfile's PIN-PENDING block says, in a reviewed change, then run this again. Nothing was built."
  fi
  if grep -q 'PIN-PENDING' "$DOCKERFILE" && [ "$PINNED" -eq 1 ]; then
    ns_warn "the Dockerfile is pinned but still carries a PIN-PENDING note; remove the note in the same reviewed change"
  fi
fi

# ---------------------------------------------------------------- 0. start checks (read-only)
ns_check "running as root" ns_is_root
ns_check "this is Linux (inside the distro)" ns_is_linux
ns_check "the jarvis account exists and is in no extra group (not docker)" ns_jarvis_no_extra_groups
[ "$NS_DRY_RUN" -eq 1 ] || ns_load_all_env
engine_rootless() { [ "$(ns_engine_status)" = ROOTLESS ]; }
ns_check "the engine of the jarvis account answers and reports ROOTLESS (run install-docker-in-wsl.sh first)" engine_rootless

# ---------------------------------------------------------------- 1. build context readable by jarvis
copy_context() {
  rm -rf -- "$CONTEXT"
  install -d -o root -g root -m 0755 "$CONTEXT"
  cp -R -- "$SRC/deploy/sandbox/." "$CONTEXT/"
  chown -R root:root "$CONTEXT"
  chmod -R u=rwX,go=rX "$CONTEXT"
}
ns_run install -d -o root -g root -m 0755 "$NS_STATE_DIR"
ns_say "build context: a root-owned, world-readable copy of deploy/sandbox at $CONTEXT"
ns_run copy_context

# ---------------------------------------------------------------- 2. build (network) as jarvis
ENGINE_NAME="${JARVIS_SANDBOX_ENGINE:-docker}"
if [ "$NS_DRY_RUN" -eq 1 ]; then
  ns_say "DRY-RUN: + (as jarvis) $ENGINE_NAME build -t $TAG $CONTEXT"
  ns_say "DRY-RUN: + (as jarvis) $ENGINE_NAME image inspect --format {{.Id}} $TAG"
  IMAGE_ID="sha256:<64 hex, read from the engine after the build>"
else
  ns_say "+ (as jarvis) $ENGINE_NAME build -t $TAG $CONTEXT"
  ns_engine_cmd build -t "$TAG" "$CONTEXT"
  IMAGE_ID=$(ns_engine_cmd image inspect --format '{{.Id}}' "$TAG")
  printf '%s' "$IMAGE_ID" | grep -Eq '^sha256:[0-9a-f]{64}$' || ns_die "the engine returned an unexpected image id: $IMAGE_ID"
  ns_say "ok: built $TAG = $IMAGE_ID"
fi

# ---------------------------------------------------------------- 3. record
write_record() {
  local t
  t=$(mktemp)
  {
    printf '# Written by deploy/nightshift/build-sandbox-image.sh on %s. root:root 0644.\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '# Read by jarvis-platform.service through the drop-in 20-nightshift.conf.\n'
    printf 'JARVIS_SANDBOX_IMAGE=%s\n' "$TAG"
    printf 'JARVIS_SANDBOX_IMAGE_ID=%s\n' "$IMAGE_ID"
    printf 'JARVIS_SANDBOX_BASE_IMAGE=%s\n' "$BASE"
    printf 'JARVIS_SANDBOX_DOCKERFILE_SHA256=%s\n' "$DF_SHA"
  } > "$t"
  install -o root -g root -m 0644 "$t" "$NS_IMAGE_ENV"
  rm -f "$t"
  printf '%s %s %s base=%s dockerfile=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$TAG" "$IMAGE_ID" "$BASE" "$DF_SHA" >> "$HISTORY"
}
ns_say "record file $NS_IMAGE_ENV will hold:"
ns_say "    JARVIS_SANDBOX_IMAGE=$TAG"
ns_say "    JARVIS_SANDBOX_IMAGE_ID=$IMAGE_ID"
ns_say "    JARVIS_SANDBOX_BASE_IMAGE=$BASE"
ns_say "    JARVIS_SANDBOX_DOCKERFILE_SHA256=$DF_SHA"
ns_run write_record

ns_say ""
ns_say "NOT DONE, ON PURPOSE: $NS_UNIT is not restarted. It reads the record at its next start."
ns_say "The image holds Python and pytest only, not a repository's own dependencies (known gap, deploy/sandbox/README.md)."
ns_say "NEXT: deploy/nightshift/run-acceptance.sh --dry-run"
ns_say "STATUS: UNVERIFIED-ON-HOST."
ns_print_warnings
[ "$NS_DRY_RUN" -eq 0 ] || ns_say "DRY-RUN: nothing was changed."
