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

WHAT THE SANDBOX DOES NOT COVER (REVIEW-wp04 F4; owner Decision 40 allows Docker Engine or Podman):
the container confines MODEL-WRITTEN code. It does not confine the DAEMON. If the daemon user can
reach a ROOTFUL engine (for Docker Engine: membership of the `docker` group), that user is
root-equivalent on the host: any code execution inside the daemon process could start a container
that mounts `/` and remove the root-owned HALT file, rewrite root-owned governance files or change
the env file. H0's "OS-enforced" kill switch and ScopeGuard are then ADVISORY on that host.
The documented default is therefore a ROOTLESS engine (rootless Podman or rootless Docker).
`engine_enforcement_report()` detects a rootful (or unverifiable) engine and reports it as
ADVISORY with the label ROOTFUL_ENGINE_LABEL. Since Phase 4 the daemon surfaces it at PLATFORM
level (JarvisDaemon._sandbox_engine): in the `status` snapshot, in /api/state (`sandbox_engine`)
and in the "daemon.started" audit row. It is still NOT wired into the kernel preflight
(core/bootstrap.py is unchanged): the kernel's own ENFORCED/ADVISORY labels for the kill switch
and ScopeGuard are not downgraded by it, so on such a host read the two together.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable

SANDBOX_LABEL = "sandbox-enforced (tested config)"
ROOTFUL_ENGINE_LABEL = "rootful engine: docker group is root-equivalent"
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


# JV-SEC-208: keys of /etc/jarvis/jarvis-sandbox-image.env (deploy/nightshift/
# build-sandbox-image.sh) and the marker the Night Shift drop-in sets (20-nightshift.conf).
# Any of them present = the Night Shift path, which requires a valid recorded image id.
NIGHT_SHIFT_PIN_KEYS = ("JARVIS_SANDBOX_REQUIRE_PIN", "JARVIS_SANDBOX_IMAGE_ID",
                        "JARVIS_SANDBOX_BASE_IMAGE", "JARVIS_SANDBOX_DOCKERFILE_SHA256")


def night_shift_pin_required(env=None) -> bool:
    env = os.environ if env is None else env
    return any(k in env for k in NIGHT_SHIFT_PIN_KEYS)


def _build_runner(env=None) -> Optional[SandboxRunner]:
    from .docker import IMAGE_ID_RE, DockerRunner, detect_engine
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
        image = env.get("JARVIS_SANDBOX_IMAGE") or DEFAULT_IMAGE
        runner = DockerRunner(engine_path=path, engine_kind=kind, image=image, **kw)
        if night_shift_pin_required(env):
            # JV-SEC-208: Night Shift launches only the recorded, verified immutable image id
            want = env.get("JARVIS_SANDBOX_IMAGE_ID") or ""
            if not IMAGE_ID_RE.match(want):
                _log.warning("night shift sandbox refused: the recorded image id "
                             "JARVIS_SANDBOX_IMAGE_ID is missing or malformed")
                return None
            got = runner.image_id()
            if got != want:
                _log.warning("night shift sandbox refused: image %r resolves to %r, not the "
                             "recorded id %r", image, got, want)
                return None
            image = want                 # launch by id: a moved tag cannot change the argv
            runner = DockerRunner(engine_path=path, engine_kind=kind, image=image, **kw)
        if kind == "podman" and runner.engine_security().get("rootless") is True:
            # rootless Podman: keep the daemon's uid inside the container so /work is writable
            runner = DockerRunner(engine_path=path, engine_kind=kind, image=image,
                                  userns_keep_id=True, **kw)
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
    """Forget the cached probe result and any cached rootless verification (configuration
    change; tests)."""
    global _cached, _negative_until
    with _lock:
        _cached, _negative_until = None, 0.0
    with _verify_lock:
        _verified.clear()


# ---- tier-1 gate: a VERIFIED rootless engine for the endpoint the runner will use ----
# Council COUNCIL-m1-safety-r1 S2 (a). `sandbox_test_run` (tier 1, unattended) may start a test
# only after this returns status "ROOTLESS" for the runner it is about to use. Everything else
# (ADVISORY, UNVERIFIED, NO_ENGINE, a failed check) refuses. A positive answer is cached per
# endpoint fingerprint (engine kind + CLI path + CLI binary identity + the environment and config
# file that pick the engine endpoint + the identity of the engine sockets) for at most
# VERIFY_TTL_S; any change re-verifies. Docker-group membership that cannot be determined refuses.
# This is a PLATFORM gate. It does not change the kernel's ENFORCED/ADVISORY labels
# (core/bootstrap.py is unchanged), which this check does not downgrade.
VERIFY_TTL_S = 300.0
# Environment variables the docker / podman CLI reads to choose the engine endpoint.
ENDPOINT_ENV_KEYS = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_TLS_VERIFY",
                     "DOCKER_CERT_PATH", "CONTAINER_HOST", "CONTAINER_CONNECTION",
                     "CONTAINERS_CONF", "CONTAINERS_REGISTRIES_CONF", "XDG_RUNTIME_DIR",
                     "XDG_CONFIG_HOME", "HOME")
_verify_lock = threading.Lock()
_verified: dict = {}          # fingerprint -> (runner, monotonic time of the ROOTLESS verification)


def _file_identity(path) -> tuple:
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return ("absent",)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _socket_identity(path) -> tuple:
    """(dev, inode) of an engine socket: a different engine bound to the same path is a new inode.
    Timestamps are left out (a socket's are not a reliable change signal)."""
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return ("absent",)
    return (st.st_dev, st.st_ino)


def _endpoint_sockets(env) -> tuple:
    """The unix sockets that can be the engine endpoint: the ones DOCKER_HOST / CONTAINER_HOST
    name (`unix://<path>`), else the default rootless Docker / Podman sockets and the rootful
    Docker socket (REVIEW-M1-fixes NIT 6)."""
    paths = []
    for key in ("DOCKER_HOST", "CONTAINER_HOST"):
        val = env.get(key)
        if isinstance(val, str) and val.startswith("unix://"):
            paths.append(val[len("unix://"):])
    xdg = env.get("XDG_RUNTIME_DIR")
    if isinstance(xdg, str) and xdg:
        paths += [os.path.join(xdg, "docker.sock"), os.path.join(xdg, "podman", "podman.sock")]
    paths.append("/var/run/docker.sock")
    return tuple((p, _socket_identity(p)) for p in paths)


def endpoint_fingerprint(runner, env=None) -> tuple:
    """What decides which engine endpoint `runner` talks to. A change in any part invalidates a
    cached verification. Raises nothing for a well-formed runner; callers treat errors as
    'not verified'."""
    env = os.environ if env is None else env
    kind = getattr(runner, "engine_kind", None)
    path = getattr(runner, "engine_path", None)
    cfg_dir = env.get("DOCKER_CONFIG") or os.path.join(os.path.expanduser("~"), ".docker")
    return (id(runner), str(kind), str(path), _file_identity(path) if path else ("absent",),
            tuple((k, env.get(k)) for k in ENDPOINT_ENV_KEYS),
            _file_identity(os.path.join(cfg_dir, "config.json")),
            _endpoint_sockets(env))


def verify_runner_rootless(runner, env=None, in_docker_group=None, now=None) -> dict:
    """Is the engine endpoint `runner` will use VERIFIED rootless? Never raises; starts no
    container (one read-only `info` query through the runner itself, so the endpoint checked is
    the one the run would use).

    Returns {"status": "ROOTLESS" | "ADVISORY" | "UNVERIFIED" | "NO_ENGINE" | "CHECK_FAILED",
             "ok": bool (True only for ROOTLESS), "cached": bool, "detail": str}."""
    if runner is None:
        return {"status": "NO_ENGINE", "ok": False, "cached": False,
                "detail": "no sandbox runner (no usable container engine)"}
    t = time.monotonic() if now is None else now
    try:
        fp = endpoint_fingerprint(runner, env)
    except Exception as exc:   # noqa: BLE001 - fail closed
        return {"status": "CHECK_FAILED", "ok": False, "cached": False,
                "detail": f"endpoint fingerprint failed: {type(exc).__name__}"}
    try:
        grp_member = (_in_docker_group if in_docker_group is None else in_docker_group)()
    except Exception:          # noqa: BLE001
        grp_member = None
    if grp_member is True:
        # rootful socket reachable whatever the runner's endpoint is: never cached as good
        with _verify_lock:
            _verified.pop(fp, None)
        return {"status": "ADVISORY", "ok": False, "cached": False,
                "detail": f"{ROOTFUL_ENGINE_LABEL}: the daemon user is in the docker group"}
    if grp_member is not False:
        # REVIEW-M1-fixes NIT 5: membership that cannot be determined is not "not a member"
        # (fail closed; never cached as good)
        with _verify_lock:
            _verified.pop(fp, None)
        return {"status": "UNVERIFIED", "ok": False, "cached": False,
                "detail": "docker group membership of the daemon user cannot be determined"}
    with _verify_lock:
        hit = _verified.get(fp)
        if hit is not None and hit[0] is runner and 0 <= t - hit[1] < VERIFY_TTL_S:
            return {"status": "ROOTLESS", "ok": True, "cached": True,
                    "detail": "verified rootless (cached for this endpoint)"}
        _verified.pop(fp, None)
    probe = getattr(runner, "engine_security", None)
    if not callable(probe):
        return {"status": "UNVERIFIED", "ok": False, "cached": False,
                "detail": "the runner cannot report whether its engine is rootless"}
    try:
        sec = probe()
    except Exception as exc:   # noqa: BLE001 - fail closed
        return {"status": "CHECK_FAILED", "ok": False, "cached": False,
                "detail": f"engine check failed: {type(exc).__name__}"}
    rootless = sec.get("rootless") if isinstance(sec, dict) else None
    detail = str(sec.get("detail", "")) if isinstance(sec, dict) else "no usable answer"
    if rootless is False:
        return {"status": "ADVISORY", "ok": False, "cached": False,
                "detail": f"{ROOTFUL_ENGINE_LABEL}: {detail}"}
    if rootless is not True:
        return {"status": "UNVERIFIED", "ok": False, "cached": False,
                "detail": f"not verified rootless: {detail}"}
    # JV-SEC-209: affirmative evidence of seccomp with the engine's active default profile on
    # the same endpoint, or no sandbox work is admitted (a custom profile is DEFERRED).
    sprobe = getattr(runner, "engine_seccomp", None)
    if not callable(sprobe):
        return {"status": "UNVERIFIED", "ok": False, "cached": False,
                "detail": "the runner cannot report whether its engine enforces seccomp"}
    try:
        ssec = sprobe()
    except Exception as exc:   # noqa: BLE001 - fail closed
        return {"status": "CHECK_FAILED", "ok": False, "cached": False,
                "detail": f"seccomp check failed: {type(exc).__name__}"}
    if not isinstance(ssec, dict) or ssec.get("seccomp") is not True:
        sdetail = str(ssec.get("detail", "")) if isinstance(ssec, dict) else "no usable answer"
        return {"status": "UNVERIFIED", "ok": False, "cached": False,
                "detail": f"seccomp not verified (default profile required): {sdetail}"}
    detail = f"{detail}; {ssec.get('detail', '')}"
    try:
        fp_after = endpoint_fingerprint(runner, env)
    except Exception:          # noqa: BLE001
        fp_after = None
    if fp_after != fp:         # the endpoint changed while it was being checked
        return {"status": "CHECK_FAILED", "ok": False, "cached": False,
                "detail": "the engine endpoint changed during verification"}
    with _verify_lock:
        _verified[fp] = (runner, t)   # holds the runner: its id() cannot be reused while cached
    return {"status": "ROOTLESS", "ok": True, "cached": False, "detail": detail}


def _in_docker_group() -> Optional[bool]:
    """True/False: the process is / is not in the host's `docker` group (the group that owns the
    rootful Docker socket). None: cannot tell on this platform (no grp module, lookup failed)."""
    try:
        import grp
        gid = grp.getgrnam("docker").gr_gid
    except ImportError:
        return None
    except KeyError:
        return False                         # the host has no docker group
    except OSError:
        return None
    try:
        return gid in os.getgroups() or gid == os.getegid()
    except (AttributeError, OSError):
        return None


def engine_enforcement_report(env=None, in_docker_group=None) -> dict:
    """For preflight / enforcement reporting (REVIEW-wp04 F4): can the daemon user reach a
    ROOTFUL container engine? If so the daemon is root-equivalent on this host and file-ownership
    controls (root-owned HALT, ScopeGuard layer 1) must be reported ADVISORY, not ENFORCED.

    Looks at (a) the engine the sandbox is configured to use (JARVIS_SANDBOX_ENGINE; asked with a
    read-only `info`, whether or not the sandbox image exists) and (b) membership of the `docker`
    group, which grants the rootful socket whatever the sandbox setting is. Never raises; starts
    no container. FAIL CLOSED: an engine binary that is present but cannot be verified rootless
    is reported ADVISORY (status UNVERIFIED).

    Returns {"status": "NO_ENGINE" | "ROOTLESS" | "ADVISORY" | "UNVERIFIED", "advisory": bool,
             "engine": kind | None, "rootless": True | False | None,
             "docker_group": True | False | None, "label": ROOTFUL_ENGINE_LABEL or "",
             "downgrades": names of the bootstrap checks to treat as advisory, "verdict": text}.
    Limits: it does not find an engine the sandbox is not configured to use other than through
    the docker group (e.g. a sudoers rule), and it is a report, not a control (tier-1
    `sandbox_test_run` has its own gate: `verify_runner_rootless`)."""
    kind, sec = None, {"rootless": None, "detail": "no container engine configured or found"}
    try:
        from .docker import DockerRunner, detect_engine
        found = detect_engine(os.environ if env is None else env)
        if found is not None:
            kind = found[0]
            sec = DockerRunner(engine_path=found[1], engine_kind=kind).engine_security()
    except Exception as exc:   # noqa: BLE001 - a report must not raise; unknown = not verified
        sec = {"rootless": None, "detail": f"engine query failed: {type(exc).__name__}"}
    try:
        grp_member = (_in_docker_group if in_docker_group is None else in_docker_group)()
    except Exception:          # noqa: BLE001
        grp_member = None
    rootless = sec.get("rootless")
    if grp_member is True or (kind is not None and rootless is False):
        status = "ADVISORY"
    elif kind is None:
        status = "NO_ENGINE"
    elif rootless is True:
        status = "ROOTLESS"
    else:
        status = "UNVERIFIED"
    advisory = status in ("ADVISORY", "UNVERIFIED")
    if status == "ADVISORY":
        verdict = (f"ADVISORY - {ROOTFUL_ENGINE_LABEL}: the daemon user can reach a rootful "
                   "container engine, so root-owned HALT / governance files are not protected "
                   "from the daemon process. Use a rootless engine (deploy/sandbox/README.md).")
    elif status == "UNVERIFIED":
        verdict = (f"ADVISORY - {ROOTFUL_ENGINE_LABEL} (not verified rootless: "
                   f"{sec.get('detail')}); treated as rootful.")
    elif status == "ROOTLESS":
        verdict = "rootless container engine: no root-equivalent engine access found"
    else:
        verdict = "no container engine reachable through the sandbox configuration or docker group"
    return {"status": status, "advisory": advisory, "engine": kind, "rootless": rootless,
            "docker_group": grp_member, "label": ROOTFUL_ENGINE_LABEL if advisory else "",
            "downgrades": ["kill_switch_os_enforced", "scope_guard_os_enforced"] if advisory else [],
            "detail": str(sec.get("detail", "")), "verdict": verdict}


# ---- controller identity of the containers this process starts (Council S1) ----
DAEMON_CONTROLLER = "daemon"     # the queue-owning daemon: stable across restarts
_controller = f"proc-{os.getpid()}"


def controller_id() -> str:
    """Label value jarvis.controller=<id> put on every container this process starts. Default
    `proc-<pid>` (e.g. a standalone API); JarvisDaemon.start() sets DAEMON_CONTROLLER."""
    return _controller


def set_controller(name: str) -> None:
    import re
    global _controller
    if not isinstance(name, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", name):
        raise ValueError(f"controller id refused: {name!r}")
    _controller = name


def startup_reap(controller: Optional[str] = None) -> int:
    """Controller start: remove sandbox containers left behind by a crashed controller.
    `controller`: only containers labelled with that controller id (the restarting daemon's own,
    Council S1); None = every sandbox container (an engine dedicated to one controller only).
    Returns the number removed (0 when no engine is usable). Never raises.
    Also logs the rootful-engine advisory (engine_enforcement_report) once per start."""
    try:
        rep = engine_enforcement_report()
        if rep["advisory"]:
            _log.warning("sandbox engine check: %s", rep["verdict"])
    except Exception as exc:   # noqa: BLE001 - startup must not die on the advisory check
        _log.warning("sandbox engine check failed: %s", exc)
    try:
        runner = get_runner()
        reap = getattr(runner, "reap_orphans", None)
        if not callable(reap):
            return 0
        return int(reap() if controller is None else reap(controller=controller))
    except Exception as exc:   # noqa: BLE001 - startup must not die on a reaper error
        _log.warning("sandbox reaper failed: %s", exc)
        return 0


__all__ = ["SANDBOX_LABEL", "ROOTFUL_ENGINE_LABEL", "engine_enforcement_report", "DEFAULT_IMAGE", "SandboxResult", "SandboxRunner", "SandboxError",
           "SandboxRefused", "SandboxUnavailable", "get_runner", "reset_runner_cache",
           "startup_reap", "controller_id", "set_controller", "DAEMON_CONTROLLER",
           "verify_runner_rootless", "endpoint_fingerprint", "VERIFY_TTL_S"]
