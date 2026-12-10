"""Container sandbox for model-written code and test runs (roadmap WP-04, owner Decision 40).

LABEL: "sandbox-enforced (tested config)". The boundary is the container engine (Docker Engine or
Podman inside WSL2 / on Linux): namespaces, cgroups, a read-only root filesystem and no network.
It is NOT claimed to be "OS-enforced": that wording needs host evidence (the requires_docker
validation tests in tests/test_sandbox_validation_docker.py must have run green on the host).
A shared-kernel container is not a VM; kernel bugs remain a residual risk.

Contract (BRIEF-M1, owner WP-04):

    SandboxResult  frozen dataclass: ok, returncode, stdout, stderr, timed_out, sandboxed, label
    SandboxRunner  Protocol: run(argv, *, workdir, timeout_s, network=False, env=None,
                   task_id=None) -> SandboxResult;  stop_task(task_id) -> int
    get_runner()   a DockerRunner when docker/podman is usable, else None. NEVER a fake runner.
    SANDBOX_LABEL  "sandbox-enforced (tested config)"

"Usable" means: an engine binary was found (JARVIS_SANDBOX_ENGINE = auto | docker | podman | none,
read from the daemon's own environment, never from a step) AND `<engine> image inspect <image>`
succeeds (engine reachable, sandbox image already built; images are never pulled at run time).

run() raises SandboxRefused for a request it will not run (network=True without the constructor
allow flag, a bad workdir/argv/task id) and SandboxUnavailable when the engine cannot be started.
In both cases NOTHING was run. Callers must treat them as a refusal, never fall back silently.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable

SANDBOX_LABEL = "sandbox-enforced (tested config)"
DEFAULT_IMAGE = "jarvis-sandbox:py312"
_NEGATIVE_TTL_S = 30.0   # how long "no usable engine" is remembered before probing again

_log = logging.getLogger("jarvis.sandbox")


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool
    sandboxed: bool
    label: str


@runtime_checkable
class SandboxRunner(Protocol):
    def run(self, argv: list[str], *, workdir: str, timeout_s: float, network: bool = False,
            env: dict | None = None, task_id: str | None = None) -> SandboxResult: ...

    def stop_task(self, task_id: str) -> int: ...   # kill every container of that task; returns count


class SandboxError(RuntimeError):
    """Base class: the sandbox did not run the request. Nothing was executed."""


class SandboxRefused(SandboxError):
    """The request is not allowed (network, workdir, argv, task id). Nothing was executed."""


class SandboxUnavailable(SandboxError):
    """The container engine could not be started. Nothing was executed."""


_lock = threading.Lock()
_cached: Optional[SandboxRunner] = None
_negative_until = 0.0


def _build_runner(env=None) -> Optional[SandboxRunner]:
    from .docker import DockerRunner, detect_engine
    env = os.environ if env is None else env
    found = detect_engine(env)
    if found is None:
        return None
    kind, path = found
    try:
        kw = {}
        if env.get("JARVIS_SANDBOX_MEMORY"):
            kw["memory"] = env["JARVIS_SANDBOX_MEMORY"]
        if env.get("JARVIS_SANDBOX_CPUS"):
            kw["cpus"] = env["JARVIS_SANDBOX_CPUS"]
        if env.get("JARVIS_SANDBOX_PIDS"):
            kw["pids_limit"] = int(env["JARVIS_SANDBOX_PIDS"])
        runner = DockerRunner(engine_path=path, engine_kind=kind,
                              image=env.get("JARVIS_SANDBOX_IMAGE") or DEFAULT_IMAGE, **kw)
    except (ValueError, TypeError) as exc:   # bad configuration: no runner (callers stay fail closed)
        _log.warning("sandbox configuration refused, no runner: %s", exc)
        return None
    if not runner.usable():
        _log.info("container engine %s found but not usable (engine down or image %r missing)",
                  kind, runner.image)
        return None
    return runner


def get_runner() -> Optional[SandboxRunner]:
    """The process-wide DockerRunner when docker/podman is usable, else None (never a fake).
    A positive result is cached; a negative one is re-probed after _NEGATIVE_TTL_S seconds."""
    global _cached, _negative_until
    with _lock:
        if _cached is not None:
            return _cached
        now = time.monotonic()
        if now < _negative_until:
            return None
        _cached = _build_runner()
        if _cached is None:
            _negative_until = now + _NEGATIVE_TTL_S
        return _cached


def reset_runner_cache() -> None:
    """Forget the cached probe result (configuration change; tests)."""
    global _cached, _negative_until
    with _lock:
        _cached, _negative_until = None, 0.0


def startup_reap() -> int:
    """Controller start: remove sandbox containers left behind by a crashed controller.
    Returns the number removed (0 when no engine is usable). Never raises."""
    try:
        runner = get_runner()
        reap = getattr(runner, "reap_orphans", None)
        return int(reap()) if callable(reap) else 0
    except Exception as exc:   # noqa: BLE001 - startup must not die on a reaper error
        _log.warning("sandbox reaper failed: %s", exc)
        return 0


__all__ = ["SANDBOX_LABEL", "DEFAULT_IMAGE", "SandboxResult", "SandboxRunner", "SandboxError",
           "SandboxRefused", "SandboxUnavailable", "get_runner", "reset_runner_cache",
           "startup_reap"]
