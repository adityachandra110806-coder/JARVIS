# infra BUILD-NOTES (P1-A)

Built fast, not yet verified.
- Compose stack under `deploy/compose/` was written without Docker installed; never run. Verify: `docker compose config`, `up`, health states.
- MinIO healthcheck uses `mc ready local`; confirm `mc` exists in the pinned image (image tag is `latest`, pin later).
- Prometheus `jarvis` job targets `host.docker.internal:9108`; the daemon does not expose metrics yet.
- Redis password is required (`--requirepass`); `JARVIS_REDIS_URL` must include it.
- Tests use fakes/skips; the YAML parse test skips when PyYAML is absent (it is absent here), a text-level check runs instead.
- `requirements.txt` is shared; other builders append.