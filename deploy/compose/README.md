# JARVIS platform compose stack

Postgres 16 + pgvector, Redis 7 (append-only), MinIO, Prometheus, Grafana. All ports bind to 127.0.0.1.

## Prerequisites
- Docker Desktop with the WSL2 backend (Windows), or Docker Engine + compose plugin (Linux).

## Use
1. `cp .env.example .env` (PowerShell: `Copy-Item .env.example .env`) and replace every `CHANGE_ME`.
2. Start: `./up.ps1` or `./up.sh`. Both run `docker compose up -d --wait`: they return only when every service reports healthy, and exit non-zero if compose fails or a service stays unhealthy. Stop: `./down.ps1` or `./down.sh` (volumes are kept; add `-v` to `docker compose down` to wipe).
3. The `JARVIS_*` lines at the end of `.env.example` are for the JARVIS app, not for compose. Put them in the daemon's environment with the same passwords. Today only the infra health checks read them; the daemon does not use this stack yet.

## Ports (localhost only)
Postgres 5432, Redis 6379, MinIO 9000/9001 (console), Prometheus 9090, Grafana 3000.

## Not verified
This stack was authored without Docker available; it has not been run yet. In particular:
- The MinIO healthcheck uses `mc ready local`. If `mc` is not in the image, MinIO never reports healthy and `up --wait` fails.
- The Prometheus `jarvis` job targets `host.docker.internal:9108` (mapped with `extra_hosts: host-gateway` for Linux). The daemon does not serve metrics yet, so that target is down.
- The start/stop scripts' exit codes are tested only against a fake `docker` command (PowerShell scripts on Windows; `up.sh` only on a POSIX host).