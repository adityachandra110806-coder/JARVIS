#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
[ -f .env ] || { echo "Missing .env. Copy .env.example to .env and set secrets." >&2; exit 1; }
# --wait blocks until every service with a healthcheck is healthy, and fails otherwise.
rc=0
docker compose --env-file .env up -d --wait || rc=$?
docker compose --env-file .env ps || true
if [ "$rc" -ne 0 ]; then
  echo "docker compose up failed or a service did not become healthy (exit $rc)." >&2
fi
exit "$rc"
