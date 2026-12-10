# deploy/sandbox

The container image for the JARVIS code/test sandbox (roadmap WP-04, owner Decision 40:
Docker Engine or Podman inside WSL2).

**Status: NOT built, NOT run.** The builder host has no Docker, no Podman and no WSL2. The
runner's flag set is unit-tested (`tests/test_sandbox_runner.py`). The real-container checks
(`tests/test_sandbox_validation_docker.py`, marker `requires_docker`) skip on this host and must
run green on the target host before anyone relies on the label
"sandbox-enforced (tested config)". The label is never "OS-enforced".

## What is here

- `Dockerfile`: `python:3.12-slim` + pinned `pytest`, a non-root user (uid/gid 10001), no extra
  tools. The restrictions are not in the image; the runner applies them on every `run`.

## Build it inside WSL2 (one time, and after any Dockerfile change)

Run these inside the dedicated `jarvis-kernel` distro (see `deploy/wsl/README.md`), from a
checkout of the reviewed commit. The engine must be **Docker Engine installed inside the distro**
(`docker.io` / `docker-ce` with systemd), or Podman. Docker Desktop on Windows is not the target.

```sh
# network is needed for this step only (base image + pytest wheel)
docker build -t jarvis-sandbox:py312 deploy/sandbox
docker image inspect jarvis-sandbox:py312 >/dev/null && echo "image present"
```

With Podman, use `podman build -t jarvis-sandbox:py312 deploy/sandbox`.

Things to check on the host (they are host setup, not done by this repo):

- The daemon user must be allowed to use the engine. For Docker Engine that means membership of
  the `docker` group, which is **root-equivalent on that host**. Record that as a known cost in
  the host review, or use rootless Docker / Podman.
- `/etc/wsl.conf` keeps automount and interop off (`deploy/wsl/wsl.conf.template`). Otherwise
  `/mnt/c` exists inside the distro. The container still does not get it (only the task
  workspace is mounted), but keep it off.
- Rootless Podman: the runner passes `--user <daemon uid>`. If the container cannot write
  `/work`, the user-namespace mapping needs attention (not solved here; Docker Engine is the
  first target).

## Configuration (daemon environment, set by root in the env file; never taken from a step)

| Variable | Meaning | Default |
|---|---|---|
| `JARVIS_SANDBOX_ENGINE` | `auto` (docker, then podman), `docker`, `podman`, `none` | `auto` |
| `JARVIS_SANDBOX_IMAGE` | image name | `jarvis-sandbox:py312` |
| `JARVIS_SANDBOX_MEMORY` | `--memory` (swap is set equal) | `1g` |
| `JARVIS_SANDBOX_CPUS` | `--cpus` | `1.0` |
| `JARVIS_SANDBOX_PIDS` | `--pids-limit` | `128` |

There is no variable that opens the network or relaxes a flag.

## What every run looks like

```
<engine> run --rm --pull never --name jarvis-sbx-<task>-<random>
  --label jarvis.sandbox=1 --label jarvis.task=<task_id>
  --network none
  --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m
  --mount type=bind,source=<task workspace>,target=/work
  --workdir /work[/sub/dir]
  --user <non-root uid:gid> --cap-drop ALL --security-opt no-new-privileges
  --pids-limit N --memory M --memory-swap M --cpus C
  -e <allowlisted KEY=VALUE> ...
  jarvis-sandbox:py312 <argv>
```

- One bind mount only. No engine socket is ever mounted.
- Timeout: the container is killed by name. Task stop/halt: every container with
  `jarvis.task=<task_id>` is killed. Daemon start: every container with `jarvis.sandbox=1` is
  removed (reaper for a crashed controller; assumes one daemon per engine).
- If no engine is usable, `get_runner()` returns `None`. The tools then behave exactly as before
  and say so: "best-effort, NOT a security sandbox".

## Validate on the host

```sh
cd 01-CORE-ENGINE
python -m pytest -q -m requires_docker tests/test_sandbox_validation_docker.py
```

All tests must pass (not skip) before the sandbox is described as tested on that host.
