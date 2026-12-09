#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
[ -f .env ] || { echo "Missing .env. Copy .env.example to .env and set secrets." >&2; exit 1; }
docker compose --env-file .env up -d
docker compose ps