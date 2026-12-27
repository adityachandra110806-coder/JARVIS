# infra BUILD-NOTES (P1-A)

Built fast, not yet verified.
- Compose stack under `deploy/compose/` was written without Docker installed; never run. Verify: `docker compose config`, `up`, health states.
- MinIO healthcheck uses `mc ready local`; confirm `mc` exists in the pinned image (image tag is `latest`, pin later).
- Prometheus `jarvis` job targets `host.docker.internal:9108`; the daemon does not expose metrics yet.
- Redis password is required (`--requirepass`); `JARVIS_REDIS_URL` must include it.
- Tests use fakes/skips; the YAML parse test skips when PyYAML is absent (it is absent here), a text-level check runs instead.
- `requirements.txt` is shared; other builders append.- 2026-12-10 audit fixes: `up.*` use `--wait` and propagate the compose exit code (tested with a fake `docker` only); `.env.example` now lists the `JARVIS_*` app settings; Prometheus has `extra_hosts: host-gateway`; `infra.secrets` uses one canonical (lowercase, `_`) keyring name per secret. None of this was run against real Docker, Postgres, Redis, MinIO or a real keyring.
