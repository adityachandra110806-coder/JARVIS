# JARVIS platform compose stack

Postgres 16 + pgvector, Redis 7 (append-only), MinIO, Prometheus, Grafana. All ports bind to 127.0.0.1.

## Prerequisites
- Docker Desktop with the WSL2 backend (Windows), or Docker Engine + compose plugin (Linux).

## Use
1. `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`) and replace every `CHANGE_ME`.
2. Start: `./up.ps1` or `./up.sh`. Stop: `./down.ps1` or `./down.sh` (volumes are kept; add `-v` to `docker compose down` to wipe).

## Ports (localhost only)
Postgres 5432, Redis 6379, MinIO 9000/9001 (console), Prometheus 9090, Grafana 3000.

Note: this stack was authored without Docker available; it has not been run yet.