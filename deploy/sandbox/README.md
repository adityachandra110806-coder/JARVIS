# deploy/sandbox

The container image for the JARVIS code/test sandbox (roadmap WP-04, owner Decision 40:
Docker Engine or Podman inside WSL2). **Default target: a ROOTLESS engine** (rootless Podman or
rootless Docker). See "Rootless is the default" below before installing anything.

**Status: NOT built, NOT run.** The builder host has no Docker, no Podman and no WSL2. The
runner's flag set is unit-tested (`tests/test_sandbox_runner.py`). The real-container checks
(`tests/test_sandbox_validation_docker.py`, marker `requires_docker`) skip on this host and must
run green on the target host before anyone relies on the label
"sandbox-enforced (tested config)". The label is never "OS-enforced".

## What is here

- `Dockerfile`: `python:3.12-slim` + pinned `pytest`, a non-root user (uid/gid 10001), no extra
  tools. The restrictions are not in the image; the runner applies them on every `run`.
  The base image is digest-pinned since 2026-12-11 (index digest read from Docker Hub; see
  the Dockerfile comment). Review pending. `test_sandbox_base_image_is_digest_pinned` checks it
  on any host with a usable engine.
  The image holds Python and pytest only, not a repo's own dependencies: tests that import
  third-party packages will fail inside it (known gap; a per-repo image story is not defined).

## Rootless is the default (read this first)

The container confines **model-written code**. It does not confine the **daemon**.

- With a **rootful** engine, whoever may talk to the engine is root on that host. For Docker
  Engine that is membership of the `docker` group: the daemon user could run
  `docker run -v /:/host ...` and remove the root-owned `/etc/jarvis/HALT`, rewrite root-owned
  governance files or change the env file. On such a host the kill switch and ScopeGuard are
  **ADVISORY**, not OS-enforced, whatever preflight says about file ownership.
  `HARDWARE_RUNBOOK.md` already says: never run `usermod -aG docker jarvis`. That rule stands.
- So the documented default is a **rootless engine running as the daemon user**:
  - **Rootless Podman** (simplest): `sudo apt install podman`, subordinate ids for the daemon
    user in `/etc/subuid` and `/etc/subgid`, `JARVIS_SANDBOX_ENGINE=podman`. The runner adds
    `--userns keep-id` when Podman reports rootless, so the daemon's own uid owns `/work`.
  - **Rootless Docker**: install with `dockerd-rootless-setuptool.sh` for the daemon user and
    point the daemon's environment at that user's socket (`DOCKER_HOST`). Rootless Docker has
    no keep-id: the daemon user's files appear root-owned inside the container, so the non-root
    container uid cannot write `/work` without host setup (for example an ACL on the task
    worktree root for the mapped subordinate uid). **Not solved by this repo.** Validation
    test 1 (`test_workdir_is_read_write_...`) fails loudly if it is wrong.
- Detection: `jarvis_platform.sandbox.engine_enforcement_report()` asks the engine
  (`docker info` SecurityOptions has `name=rootless`; `podman info` `Host.Security.Rootless`)
  and checks `docker` group membership. A rootful engine, an engine that cannot be verified
  rootless, or docker-group membership comes back `advisory: True` with the label
  **"rootful engine: docker group is root-equivalent"** and the list of bootstrap checks to
  downgrade (`kill_switch_os_enforced`, `scope_guard_os_enforced`). The daemon logs this at
  start. Wiring it into `core.bootstrap` preflight is a Phase 4 integration step; until then
  an operator must read the log line or call the function:

  ```sh
  python -c "from jarvis_platform.sandbox import engine_enforcement_report as r; print(r())"
  ```

  Separately, tier-1 `sandbox_test_run` refuses unless
  `jarvis_platform.sandbox.verify_runner_rootless(runner)` returns `ROOTLESS` for the endpoint
  that runner uses (Council S2).
- If a rootful engine is used anyway, that is an owner decision to record in the host review,
  with the kill switch and ScopeGuard described as ADVISORY on that host.

**Neither rootless mode has been run on a real host yet.** Everything above about rootless
behaviour is the engines' documented behaviour, not something this repo has tested.

## Build it inside WSL2 (one time, and after any Dockerfile change)

Run these inside the dedicated `jarvis-kernel` distro (see `deploy/wsl/README.md`), from a
checkout of the reviewed commit. The engine must be installed **inside the distro**: rootless
Podman or rootless Docker (default, see above). Docker Desktop on Windows is not the target.

```sh
# network is needed for this step only (base image + pytest wheel)
docker build -t jarvis-sandbox:py312 deploy/sandbox
docker image inspect jarvis-sandbox:py312 >/dev/null && echo "image present"
```

With Podman, use `podman build -t jarvis-sandbox:py312 deploy/sandbox`.

Things to check on the host (they are host setup, not done by this repo):

- The daemon user must be able to use the engine **without** the `docker` group: run the engine
  rootless as that user (see "Rootless is the default"). `docker` group membership is
  **root-equivalent on that host** and is reported as ADVISORY.
- UNVERIFIED (needs a Gate-B VM test): the daemon unit of record
  (`deploy/systemd/jarvis-platform.service`) sets `NoNewPrivileges`, `RestrictNamespaces`,
  `ProtectHome` and `PrivateDevices`. A rootless engine started by the daemon itself will very
  likely fail under it. The drafted layout runs the engine as its own service
  (`deploy/nightshift/jarvis-rootless-docker.service`) and gives the daemon only the socket;
  that has not been tested either. Do not loosen the unit; an unreachable engine means refusal.
- `/etc/wsl.conf` keeps automount and interop off (`deploy/wsl/wsl.conf.template`). Otherwise
  `/mnt/c` exists inside the distro. The container still does not get it (only the task
  workspace is mounted), but keep it off.
- Rootless Podman: the runner passes `--user <daemon uid>` and `--userns keep-id`. If the
  container still cannot write `/work`, check `/etc/subuid` / `/etc/subgid` for the daemon user.
- Host-side git on a task worktree (WP-03 `capture_diff`, the morning report) still reads files
  the task wrote. The container cannot change `.git` (mounted read-only), but hardening the
  host-side git calls themselves (gitdir taken from the daemon's own record, `--no-ext-diff
  --no-textconv`, `GIT_CONFIG_NOSYSTEM=1`) belongs to WP-03 / Phase 4 integration.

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
  --label jarvis.sandbox=1 --label jarvis.task=<task_id> --label jarvis.controller=<daemon|proc-PID>
  --network none
  --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m
  --mount type=bind,source=<task workspace>,target=/work
  [--mount type=bind,source=<task workspace>/.git,target=/work/.git,readonly]
  --workdir /work[/sub/dir]
  --user <non-root uid:gid> [--userns keep-id]   (keep-id: rootless Podman only)
  --log-driver json-file --log-opt max-size=1m --log-opt max-file=1
        (Podman: --log-driver k8s-file --log-opt max-size=1mb)
  --cap-drop ALL --security-opt no-new-privileges
  --pids-limit N --memory M --memory-swap M --cpus C
  -e <allowlisted KEY=VALUE> ...
  jarvis-sandbox:py312 <argv>
```

- One read-write bind mount only (the task workspace). When the workspace has a `.git` file or
  directory, that one path is mounted again read-only on top, so code in the container cannot
  rewrite or repoint the git metadata that host-side git reads later. A `.git` that is a
  symlink or junction is refused. No engine socket is ever mounted.
- The engine-side log of each container is capped (about 1 MB), so a print loop cannot fill the
  host disk. The exact log flags have not been run against a real engine yet.
- Timeout: the container is killed by name. If that fails (the container was still being
  created, or the engine is slow), the engine client is killed and the container is looked up
  and force-removed by name for about 10 s. Task stop/halt: every container with
  `jarvis.task=<task_id>` is killed. Daemon start (the queue-owning daemon only): every
  container labelled `jarvis.sandbox=1` and `jarvis.controller=daemon` is removed (leftovers of
  a crashed daemon). Containers started by a standalone `api` process carry
  `jarvis.controller=proc-<pid>` and are never reaped by the daemon. One queue-owning daemon per
  engine (Council COUNCIL-m1-safety-r1 S1).
- Private run dirs (`.jarvis_runs/...`) are created inside the task workspace, so `code_run` and
  the generated pytest config are inside the mount.
- **No engine, registered task workspace: REFUSED.** Once a task workspace is registered
  (`sandbox.routing.register_task_workspace`), a code/test run inside it goes through the
  container or is refused with "nothing was run". It never falls back to the host. A missing
  engine, a stopped engine or a missing image is a refusal.
- Outside any registered task workspace the tools behave as before and say so: "best-effort,
  NOT a security sandbox". A caller that relies on the sandbox passes
  `run_cmd(..., require_sandbox=True)` (refused unless a container runs it) and can check
  `sandbox.routing.was_sandboxed(result)`.
- Not routed yet (still the best-effort host path, Phase 4): `app_test`, `app_run`,
  `project_run`, plain allowlisted terminal commands. Nothing in the daemon calls
  `register_task_workspace` yet (Phase 4 wiring).

## Validate on the host

```sh
cd 01-CORE-ENGINE
python -m pytest -q -m requires_docker tests/test_sandbox_validation_docker.py
```

All tests must pass (not skip) before the sandbox is described as tested on that host.
