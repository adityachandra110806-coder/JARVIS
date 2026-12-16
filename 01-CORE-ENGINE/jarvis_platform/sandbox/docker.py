"""DockerRunner: run one command in a throw-away, locked-down container (Docker Engine or Podman).

Every run is `<engine> run` with, always:
  --rm, --pull never                     no leftover container, no image pull at run time
  --network none                         unless network=True AND the constructor allow flag is set
  --read-only + --tmpfs /tmp             read-only root filesystem, small noexec scratch
  ONE rw --mount: workdir -> /work       nothing else from the host; never an engine socket
  + <workdir>/.git -> /work/.git (ro)    only when the workdir has a .git file/dir (REVIEW F3):
                                         container code cannot rewrite or repoint the git metadata
                                         that host-side git later reads. This protects `.git` from
                                         the CONTAINER only; hardening host-side git itself
                                         (gitdir recomputed from the daemon's own record, no
                                         ext-diff/textconv/filters) is WP-03 / Phase 4.
  bounded engine log                     docker: json-file max-size=1m max-file=1;
                                         podman: k8s-file max-size=1mb (REVIEW F7)
  --user <non-root uid:gid>, --cap-drop ALL, --security-opt no-new-privileges
  --pids-limit, --memory (+ equal --memory-swap), --cpus
  --label jarvis.sandbox=1, --label jarvis.task=<task_id>, --name jarvis-sbx-<task>-<random>
  -e KEY=VALUE only for allowlisted keys (plus a fixed HOME/TMPDIR inside the container)
  <image> /usr/bin/timeout -s KILL <N> <argv>   in-container runtime deadline (JV-REL-201):
                                         N = ceil(timeout_s) + RUNTIME_GRACE_S. The deadline
                                         travels with the container, so a container whose
                                         controller died still ends by itself. The daemon-side
                                         timeout and kill-by-name stay as they were.

The engine path, image, limits, uid and the network allow flag are bound at construction by
trusted wiring (jarvis_platform.sandbox.get_runner reads the daemon's own environment). Nothing
in a step can change them. There is no flag that turns the restrictions off.

Label: SANDBOX_LABEL ("sandbox-enforced (tested config)"), not "OS-enforced". Whether the flags
hold on a given host is what tests/test_sandbox_validation_docker.py checks (requires_docker).

ROOTLESS IS THE DEFAULT TARGET (owner Decision 40 allows Docker Engine or Podman; REVIEW F4).
A ROOTFUL engine reachable by the daemon user (membership of the `docker` group) is
root-equivalent on that host: the daemon could start a container that mounts `/` and then remove
the root-owned HALT file or rewrite governance files. The container confines MODEL code; it does
not confine the DAEMON. `engine_security()` detects the mode and
`jarvis_platform.sandbox.engine_enforcement_report()` surfaces a rootful engine as ADVISORY
("rootful engine: docker group is root-equivalent") for preflight / enforcement reporting.
Rootless Podman: trusted wiring adds `--userns keep-id` (constructor flag userns_keep_id, set by
get_runner() only when Podman reports rootless) so the daemon's own uid can write /work.
Rootless Docker has no keep-id: /work write access for the non-root container uid needs host
setup (see deploy/sandbox/README.md). Neither rootless mode has been run on a real host yet.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import secrets
import shutil
import stat
import subprocess
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from security import path_containment as pc

from . import SANDBOX_LABEL, SandboxRefused, SandboxResult, SandboxUnavailable

ENGINES = ("docker", "podman")
CONTAINER_WORKDIR = "/work"
SANDBOX_MARK_LABEL = "jarvis.sandbox=1"
TASK_LABEL_KEY = "jarvis.task"
CONTROLLER_LABEL_KEY = "jarvis.controller"   # which controller process started it (Council S1)
NO_TASK = "_none"                       # label value for runs without a task id (not a valid id)
TMPFS_SPEC = "/tmp:rw,noexec,nosuid,nodev,size=64m"
DEFAULT_UID_GID = "10001:10001"
DEFAULT_PIDS_LIMIT = 128
DEFAULT_MEMORY = "1g"
DEFAULT_CPUS = "1.0"
DEFAULT_OUTPUT_CAP = 8000               # chars kept per stream (tail)
DEFAULT_MAX_TIMEOUT_S = 3600.0
ENGINE_CMD_TIMEOUT_S = 15.0             # kill / ps / inspect
ENGINE_ERROR_RC = 125                   # docker/podman: the ENGINE failed, the command did not start
GIT_NAME = ".git"
# JV-REL-201 (Council fix1215-w1 item 1a): the in-container runtime deadline. `timeout` is
# coreutils; /usr/bin/timeout is its path in the Debian-based sandbox image
# (deploy/sandbox/Dockerfile, python:3.12-slim). An absolute path, so a PATH or a file in the
# task worktree cannot substitute another program. The grace lets the daemon-side timeout
# (which reports timed_out and cleans up by name) fire first when the controller is alive.
CONTAINER_TIMEOUT_BIN = "/usr/bin/timeout"
RUNTIME_GRACE_S = 5
# JV-REL-203 (Council fix1215-w3 item 27a): INTERIM control. /work is a read-write bind mount
# with no size cap, so a run could fill the volume that also holds the audit and state DBs.
# A run is refused when the filesystem backing the workdir has less than MIN_FREE_BYTES free
# (or cannot be measured), and a running container is killed when the floor is crossed or the
# measurement stops working. This is polling (every DISK_POLL_S), not a quota: a fast writer
# can overshoot the floor between two polls. A host quota (option b) is a separate ruling.
MIN_FREE_BYTES = 2 * 1024 ** 3
DISK_POLL_S = 2.0
DISK_FLOOR_MARK = "sandbox disk floor"
# Bounded engine-side log per container (REVIEW F7): a chatty process must not fill the host disk.
LOG_ARGS = {"docker": ("--log-driver", "json-file", "--log-opt", "max-size=1m",
                       "--log-opt", "max-file=1"),
            "podman": ("--log-driver", "k8s-file", "--log-opt", "max-size=1mb")}
# After a timeout/interrupt whose kill-by-name did not work (container still starting, engine
# slow): waits between the by-name cleanup checks, about 10 s in total (REVIEW F6).
CLEANUP_DELAYS_S = (0.0, 0.5, 1.0, 2.0, 3.0, 3.5)
CLEANUP_QUIET_CHECKS = 3                # consecutive "no such container" answers = gone

_log = logging.getLogger("jarvis.sandbox")
# Environment: explicit allowlist only. Everything else in a caller's env is dropped.
DEFAULT_ENV_ALLOWLIST = ("LANG", "LC_ALL", "TZ", "PYTHONHASHSEED", "PYTHONUNBUFFERED",
                         "PYTHONIOENCODING", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE",
                         "NO_COLOR", "CI")
# Set by the runner inside the container; a caller's value for these keys is never used.
FIXED_ENV = (("HOME", "/tmp"), ("TMPDIR", "/tmp"), ("PYTHONDONTWRITEBYTECODE", "1"),
             ("PYTHONNOUSERSITE", "1"))

_TASK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,199}(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?"
                       r"(@sha256:[a-f0-9]{64})?$")
IMAGE_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")     # an engine image id (JV-SEC-208)
_USER_RE = re.compile(r"^(\d{1,9})(?::(\d{1,9}))?$")
_MEMORY_RE = re.compile(r"^[1-9]\d{0,11}[bkmg]?$")
_CPUS_RE = re.compile(r"^\d{1,3}(\.\d{1,3})?$")
_ENVKEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{5,127}$")
_SOCKET_NAMES = ("docker.sock", "podman.sock", "containerd.sock")


def detect_engine(env=None, which: Optional[Callable[[str], Optional[str]]] = None
                  ) -> Optional[Tuple[str, str]]:
    """(kind, absolute path) of the container engine CLI, or None.
    JARVIS_SANDBOX_ENGINE: auto (default: docker, then podman) | docker | podman | none.
    Any other value means "no engine" (an unknown setting never selects one by accident)."""
    env = os.environ if env is None else env
    which = which or shutil.which
    pref = str(env.get("JARVIS_SANDBOX_ENGINE") or "auto").strip().lower()
    if pref == "auto":
        names: Tuple[str, ...] = ENGINES
    elif pref in ENGINES:
        names = (pref,)
    else:
        return None
    for name in names:
        path = which(name)
        if path:
            return name, os.path.abspath(path)
    return None


def default_user() -> str:
    """The daemon's own non-root uid:gid on POSIX (so the bind mount stays writable), else a
    fixed unprivileged id. Never root."""
    getuid, getgid = getattr(os, "getuid", None), getattr(os, "getgid", None)
    if getuid and getgid and getuid() != 0:
        return f"{getuid()}:{getgid()}"
    return DEFAULT_UID_GID


def _default_launcher(argv: List[str]):
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, shell=False)


class _Tail(threading.Thread):
    """Drain a binary stream, keeping only the last `cap` bytes (bounded memory)."""

    def __init__(self, stream, cap: int):
        super().__init__(daemon=True)
        self._stream, self._cap, self._buf = stream, cap, bytearray()

    def run(self) -> None:
        try:
            while True:
                chunk = self._stream.read(65536)
                if not chunk:
                    return
                self._buf += chunk
                if len(self._buf) > 2 * self._cap:
                    del self._buf[:-self._cap]
        except (OSError, ValueError):
            return

    def text(self) -> str:
        return bytes(self._buf[-self._cap:]).decode("utf-8", "replace")


class DockerRunner:
    """SandboxRunner over the docker / podman CLI. See the module docstring for the flag set."""

    def __init__(self, engine_path: str, *, engine_kind: str = "docker",
                 image: str = "jarvis-sandbox:py312", user: Optional[str] = None,
                 pids_limit: int = DEFAULT_PIDS_LIMIT, memory: str = DEFAULT_MEMORY,
                 cpus: str = DEFAULT_CPUS, allow_network: bool = False,
                 env_allowlist: Iterable[str] = DEFAULT_ENV_ALLOWLIST,
                 output_cap: int = DEFAULT_OUTPUT_CAP,
                 max_timeout_s: float = DEFAULT_MAX_TIMEOUT_S, launcher=None,
                 userns_keep_id: bool = False, sleeper=None, disk_usage=None):
        if not isinstance(engine_path, str) or not engine_path.strip() or "\x00" in engine_path:
            raise ValueError("engine_path must be a non-empty string")
        if engine_kind not in ENGINES:
            raise ValueError(f"engine_kind must be one of {ENGINES}")
        if not isinstance(image, str) or not _IMAGE_RE.match(image):
            raise ValueError(f"image name refused: {image!r}")
        user = default_user() if user is None else user
        m = _USER_RE.match(user) if isinstance(user, str) else None
        if not m or int(m.group(1)) == 0:
            raise ValueError(f"user must be a non-root numeric uid[:gid]: {user!r}")
        if isinstance(pids_limit, bool) or not isinstance(pids_limit, int) or not 1 <= pids_limit <= 4096:
            raise ValueError("pids_limit must be an integer in [1, 4096]")
        memory, cpus = str(memory).strip().lower(), str(cpus).strip()
        if not _MEMORY_RE.match(memory):
            raise ValueError(f"memory limit refused: {memory!r}")
        if not _CPUS_RE.match(cpus) or float(cpus) <= 0:
            raise ValueError(f"cpus limit refused: {cpus!r}")
        allow = tuple(env_allowlist)
        if not all(isinstance(k, str) and _ENVKEY_RE.match(k) for k in allow):
            raise ValueError("env_allowlist must hold plain variable names")
        if isinstance(output_cap, bool) or not isinstance(output_cap, int) or output_cap < 1:
            raise ValueError("output_cap must be a positive integer")
        self.engine_path, self.engine_kind, self.image, self.user = engine_path, engine_kind, image, user
        self.pids_limit, self.memory, self.cpus = pids_limit, memory, cpus
        self.allow_network = allow_network is True     # only the literal True opens the network
        self.env_allowlist, self.output_cap = frozenset(allow), output_cap
        self.max_timeout_s = float(max_timeout_s)
        self._launch = launcher or _default_launcher
        # rootless Podman only (trusted wiring; never from a step): map the daemon's uid to the
        # same uid inside the container so --user <daemon uid> can write the bind mount
        self.userns_keep_id = userns_keep_id is True and engine_kind == "podman"
        self._sleep = sleeper or time.sleep
        # measurement seam for tests (shutil.disk_usage-like); the floor itself is not configurable
        self._disk_usage = disk_usage or shutil.disk_usage

    # ---- argv construction (pure: no process is started) ----
    def _workdir(self, workdir: str) -> str:
        if not isinstance(workdir, str) or not workdir.strip() or "\x00" in workdir:
            raise SandboxRefused("workdir must be a non-empty string")
        real = pc.resolve(workdir)
        if not os.path.isdir(real):
            raise SandboxRefused(f"workdir is not an existing directory: {workdir!r}")
        if os.path.dirname(real) == real:
            raise SandboxRefused("workdir must not be a filesystem root")
        if any(c in real for c in ',"\n\r'):
            raise SandboxRefused("workdir path holds a character the mount spec cannot carry")
        for name in _SOCKET_NAMES:   # never hand a container engine socket to the container
            if os.path.lexists(os.path.join(real, name)):
                raise SandboxRefused(f"workdir holds a container engine socket ({name}): refused")
        return real

    @staticmethod
    def _git_mount(real_workdir: str) -> List[str]:
        """A read-only bind of <workdir>/.git over /work/.git, when the workdir has one (F3).
        In a linked git worktree `.git` is a FILE naming the host gitdir; in a plain repo it is a
        directory holding `config` and hooks. Either way the container may read it, not change
        it. A `.git` that is a symlink / junction / special file is refused (never followed)."""
        p = os.path.join(real_workdir, GIT_NAME)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise SandboxRefused(f"workdir .git cannot be inspected ({type(exc).__name__}): "
                                 "refused") from None
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400 \
                or not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            raise SandboxRefused("workdir .git is a symlink, junction or special file: refused")
        return ["--mount", f"type=bind,source={p},target={CONTAINER_WORKDIR}/{GIT_NAME},readonly"]

    def _container_cwd(self, real_workdir: str, cwd: Optional[str]) -> str:
        if cwd is None:
            return CONTAINER_WORKDIR
        if not isinstance(cwd, str) or not cwd.strip() or "\x00" in cwd:
            raise SandboxRefused("cwd must be a non-empty string")
        real = pc.resolve(cwd, real_workdir)
        if not pc.is_within(real, real_workdir) or not os.path.isdir(real):
            raise SandboxRefused(f"cwd is not a directory inside the workdir: {cwd!r}")
        rel = os.path.relpath(real, real_workdir)
        return CONTAINER_WORKDIR if rel == "." else CONTAINER_WORKDIR + "/" + rel.replace(os.sep, "/")

    def _env_args(self, env: Optional[dict]) -> List[str]:
        if env is not None and not isinstance(env, dict):
            raise SandboxRefused("env must be a dict or None")
        fixed = dict(FIXED_ENV)
        out: Dict[str, str] = {}
        for k, v in (env or {}).items():
            if k in fixed or k not in self.env_allowlist:
                continue                      # not on the allowlist: dropped, never passed
            if not isinstance(v, str) or any(c in v for c in "\x00\n\r"):
                raise SandboxRefused(f"env value for {k!r} refused")
            out[k] = v
        out.update(fixed)
        args: List[str] = []
        for k in sorted(out):
            args += ["-e", f"{k}={out[k]}"]
        return args

    @staticmethod
    def _task(task_id: Optional[str]) -> str:
        if task_id is None:
            return NO_TASK
        if not isinstance(task_id, str) or not _TASK_RE.match(task_id):
            raise SandboxRefused(f"task_id refused: {task_id!r}")
        return task_id

    def _deadline_s(self, timeout_s) -> int:
        """Whole seconds for the in-container deadline: ceil(timeout_s) + RUNTIME_GRACE_S.
        `timeout_s` must be a finite number in (0, max_timeout_s]; None means the runner's own
        maximum (there is no way to build a run argv without a deadline). Raises SandboxRefused."""
        limit = self.max_timeout_s
        if timeout_s is None:
            timeout_s = limit
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) \
                or not math.isfinite(timeout_s) or not math.isfinite(limit) \
                or not 0 < timeout_s <= limit:
            raise SandboxRefused(f"timeout_s must be a finite number in (0, {limit:g}]")
        return int(math.ceil(timeout_s)) + RUNTIME_GRACE_S

    def build_run_argv(self, argv: List[str], *, workdir: str, network: bool = False,
                       env: Optional[dict] = None, task_id: Optional[str] = None,
                       name: Optional[str] = None, cwd: Optional[str] = None,
                       timeout_s: Optional[float] = None) -> List[str]:
        """The full `<engine> run ...` argv. Raises SandboxRefused; starts nothing.
        The command is always wrapped in the in-container runtime deadline (JV-REL-201):
        `timeout_s` as given to run(), or the runner's maximum when None."""
        deadline = self._deadline_s(timeout_s)
        if not isinstance(argv, list) or not argv or not all(
                isinstance(a, str) and "\x00" not in a for a in argv) or not argv[0].strip():
            raise SandboxRefused("argv must be a non-empty list of strings")
        if network is not False:
            if network is not True:
                raise SandboxRefused("network must be a bool")
            if not self.allow_network:
                raise SandboxRefused("network access refused: this runner was not constructed "
                                     "with allow_network=True")
        task = self._task(task_id)
        real = self._workdir(workdir)
        name = name or self._new_name(task)
        from . import controller_id
        return [self.engine_path, "run", "--rm", "--pull", "never",
                "--name", name,
                "--label", SANDBOX_MARK_LABEL, "--label", f"{TASK_LABEL_KEY}={task}",
                "--label", f"{CONTROLLER_LABEL_KEY}={controller_id()}",
                "--network", "bridge" if network else "none",
                "--read-only", "--tmpfs", TMPFS_SPEC,
                "--mount", f"type=bind,source={real},target={CONTAINER_WORKDIR}",
                *self._git_mount(real),
                "--workdir", self._container_cwd(real, cwd),
                "--user", self.user,
                *(("--userns", "keep-id") if self.userns_keep_id else ()),
                *LOG_ARGS[self.engine_kind],
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", str(self.pids_limit),
                "--memory", self.memory, "--memory-swap", self.memory,
                "--cpus", self.cpus,
                *self._env_args(env),
                self.image,
                CONTAINER_TIMEOUT_BIN, "-s", "KILL", str(deadline), *argv]

    @staticmethod
    def _new_name(task: str) -> str:
        return f"jarvis-sbx-{task.strip('_')}-{secrets.token_hex(6)}"

    # ---- engine process handling ----
    def _spawn(self, argv: List[str]):
        try:
            return self._launch(argv)
        except OSError as exc:
            raise SandboxUnavailable(f"container engine could not be started: "
                                     f"{type(exc).__name__}") from None

    def _finish(self, proc, tails) -> Tuple[str, str]:
        for t in tails:
            t.join(5.0)
        for s in (proc.stdout, proc.stderr):
            try:
                if s is not None:
                    s.close()
            except OSError:
                pass
        texts = [t.text() for t in tails] + ["", ""]
        return texts[0], texts[1]

    def _engine(self, args: List[str], timeout: float = ENGINE_CMD_TIMEOUT_S) -> Tuple[int, str, str]:
        """Run a short engine command (kill / ps / rm / inspect). Returns (rc, stdout, stderr);
        rc is -1 when the engine cannot be started or does not answer in time."""
        try:
            proc = self._spawn([self.engine_path] + args)
        except SandboxUnavailable as exc:
            return -1, "", str(exc)
        tails = [_Tail(s, 1 << 20) for s in (proc.stdout, proc.stderr) if s is not None]
        for t in tails:
            t.start()
        try:
            proc.wait(timeout=timeout)
            rc = proc.returncode if isinstance(proc.returncode, int) else -1
        except subprocess.TimeoutExpired:
            self._kill_proc(proc)
            rc = -1
        out, err = self._finish(proc, tails)
        return rc, out, err

    @staticmethod
    def _kill_proc(proc) -> None:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def usable(self) -> bool:
        """True when the engine answers and the sandbox image is already present locally."""
        rc, _, _ = self._engine(["image", "inspect", self.image])
        return rc == 0

    def engine_security(self) -> Dict[str, object]:
        """Is the engine rootless? {"rootless": True | False | None, "detail": str}.
        None = the engine did not answer or the answer was not understood (callers must treat
        that as NOT verified rootless). Read-only `info` query; starts no container.
          docker: `info --format {{json .SecurityOptions}}` lists "name=rootless" when rootless
          podman: `info --format {{.Host.Security.Rootless}}` prints true / false"""
        if self.engine_kind == "podman":
            rc, out, _ = self._engine(["info", "--format", "{{.Host.Security.Rootless}}"])
            val = out.strip().lower()
            if rc == 0 and val in ("true", "false"):
                return {"rootless": val == "true", "detail": f"podman reports rootless={val}"}
            return {"rootless": None, "detail": "podman info gave no usable answer"}
        rc, out, _ = self._engine(["info", "--format", "{{json .SecurityOptions}}"])
        try:
            opts = json.loads(out) if rc == 0 else None
        except ValueError:
            opts = None
        if not isinstance(opts, list) or not all(isinstance(o, str) for o in opts):
            return {"rootless": None, "detail": "docker info gave no usable answer"}
        rootless = any(o.strip().split(",")[0] == "name=rootless" for o in opts)
        return {"rootless": rootless,
                "detail": "docker SecurityOptions " + ("list" if rootless else "do not list")
                          + " name=rootless"}

    def image_id(self) -> Optional[str]:
        """The immutable id (`sha256:<64 hex>`) the engine resolves self.image to, or None when
        the engine does not answer or the answer is not such an id. Read-only (JV-SEC-208)."""
        rc, out, _ = self._engine(["image", "inspect", "--format", "{{.Id}}", self.image])
        val = out.strip()
        return val if rc == 0 and IMAGE_ID_RE.match(val) else None

    def engine_seccomp(self) -> Dict[str, object]:
        """Does the engine report seccomp ENABLED with its active DEFAULT profile (JV-SEC-209)?
        {"seccomp": True | False | None, "detail": str}. True only on affirmative evidence;
        False = disabled, unconfined or not reported; None = no usable answer. Read-only `info`
        query; starts no container. A custom profile is DEFERRED by the Council.
          docker: `info --format {{json .SecurityOptions}}` lists "name=seccomp,profile=builtin"
                  (older engines: "profile=default")
          podman: `info --format {{json .Host.Security}}` has seccompEnabled true and a
                  seccompProfilePath (the default profile file)"""
        if self.engine_kind == "podman":
            rc, out, _ = self._engine(["info", "--format", "{{json .Host.Security}}"])
            try:
                sec = json.loads(out) if rc == 0 else None
            except ValueError:
                sec = None
            if not isinstance(sec, dict):
                return {"seccomp": None, "detail": "podman info gave no usable answer"}
            low = {str(k).lower(): v for k, v in sec.items()}
            enabled, profile = low.get("seccompenabled"), low.get("seccompprofilepath")
            if enabled is True and isinstance(profile, str) and profile.strip():
                return {"seccomp": True,
                        "detail": f"podman reports seccomp enabled, profile {profile.strip()}"}
            if enabled is True:
                return {"seccomp": False, "detail": "podman reports seccomp enabled but no "
                                                    "active profile"}
            return {"seccomp": False, "detail": f"podman reports seccompEnabled={enabled!r}"}
        rc, out, _ = self._engine(["info", "--format", "{{json .SecurityOptions}}"])
        try:
            opts = json.loads(out) if rc == 0 else None
        except ValueError:
            opts = None
        if not isinstance(opts, list) or not all(isinstance(o, str) for o in opts):
            return {"seccomp": None, "detail": "docker info gave no usable answer"}
        for o in opts:
            parts = [p.strip() for p in o.split(",")]
            if parts and parts[0] == "name=seccomp":
                prof = next((p[len("profile="):] for p in parts[1:] if p.startswith("profile=")),
                            "")
                if prof in ("builtin", "default"):
                    return {"seccomp": True,
                            "detail": f"docker reports seccomp with profile={prof}"}
                return {"seccomp": False,
                        "detail": f"docker reports seccomp profile={prof or 'none'}"}
        return {"seccomp": False, "detail": "docker SecurityOptions do not list seccomp"}

    def _cleanup_by_name(self, name: str) -> bool:
        """Make sure no container called `name` is left (REVIEW F6). Used when the kill-by-name
        after a timeout/interrupt did not work: the container may not have been created yet, and
        killing the CLI client does not stop a container the engine goes on to start. Looks the
        name up (any state) and force-removes it, repeatedly over about 10 s, until the engine
        has answered "no such container" CLEANUP_QUIET_CHECKS times in a row. Returns True when
        that was reached; False (logged) means a container may be left for the start-up reaper."""
        quiet = 0
        for delay in CLEANUP_DELAYS_S:
            if delay:
                self._sleep(delay)
            rc, out, _ = self._engine(["ps", "-a", "-q", "--no-trunc", "--filter", f"name={name}"])
            if rc != 0:
                quiet = 0
                continue
            ids = [x for x in out.split() if _ID_RE.match(x)]
            if ids:
                quiet = 0
                self._engine(["rm", "-f"] + ids)
                continue
            quiet += 1
            if quiet >= CLEANUP_QUIET_CHECKS:
                return True
        _log.warning("sandbox container %s could not be confirmed gone after a timeout; the "
                     "start-up reaper removes leftovers", name)
        return False

    def _below_disk_floor(self, real_workdir: str) -> Optional[str]:
        """None when the filesystem backing the workdir has at least MIN_FREE_BYTES free; else
        why not. Fail closed: a measurement that fails or is not a non-negative integer counts
        as below the floor (JV-REL-203)."""
        try:
            free = self._disk_usage(real_workdir).free
        except Exception as exc:
            return f"free space cannot be measured ({type(exc).__name__})"
        if isinstance(free, bool) or not isinstance(free, int) or free < 0:
            return "free space cannot be measured (unusable value)"
        if free < MIN_FREE_BYTES:
            return (f"{free // (1024 ** 2)} MiB free is below the "
                    f"{MIN_FREE_BYTES // (1024 ** 3)} GiB floor")
        return None

    # ---- SandboxRunner contract ----
    def run(self, argv: List[str], *, workdir: str, timeout_s: float, network: bool = False,
            env: Optional[dict] = None, task_id: Optional[str] = None,
            cwd: Optional[str] = None) -> SandboxResult:
        """Run argv in a fresh container with `workdir` mounted read-write at /work.
        `cwd` (optional extension to the contract) is a directory inside `workdir` to start in.
        The same `timeout_s` (+ RUNTIME_GRACE_S) is also the in-container deadline, so the
        container ends by itself if this controller dies (JV-REL-201).
        JV-REL-203 (interim): refused when the workdir's filesystem is below MIN_FREE_BYTES
        free or cannot be measured; killed the same way as a timeout (ok=False, timed_out=False,
        stderr starts with DISK_FLOOR_MARK) when that happens while it runs.
        On timeout the container is killed by name (`<engine> kill`) and timed_out=True; if that
        kill fails or the engine client stays hung, the client is killed and the container is
        looked up and force-removed by name for about 10 s (_cleanup_by_name)."""
        self._deadline_s(timeout_s)       # refuse a bad deadline before anything else
        if timeout_s is None:
            raise SandboxRefused(f"timeout_s must be a finite number in (0, {self.max_timeout_s:g}]")
        name = self._new_name(self._task(task_id))
        full = self.build_run_argv(argv, workdir=workdir, network=network, env=env,
                                   task_id=task_id, name=name, cwd=cwd, timeout_s=timeout_s)
        real = self._workdir(workdir)
        low = self._below_disk_floor(real)
        if low is not None:                       # JV-REL-203: admission, nothing is started
            raise SandboxRefused(f"{DISK_FLOOR_MARK}: {low}: refused")
        proc = self._spawn(full)
        tails = [_Tail(s, self.output_cap * 4) for s in (proc.stdout, proc.stderr) if s is not None]
        for t in tails:
            t.start()
        timed_out, floor_hit = False, None
        try:
            try:
                # Wait in DISK_POLL_S slices; after each one that the container is still
                # running, re-measure the free space (JV-REL-203). The slices add up to timeout_s.
                remaining = float(timeout_s)
                while True:
                    piece = min(DISK_POLL_S, remaining)
                    try:
                        proc.wait(timeout=piece)
                        break
                    except subprocess.TimeoutExpired:
                        remaining -= piece
                        if remaining <= 0:
                            raise
                        floor_hit = self._below_disk_floor(real)
                        if floor_hit is not None:
                            raise
            except subprocess.TimeoutExpired:
                timed_out = floor_hit is None
                killed, _, _ = self._engine(["kill", name])   # stops every process in the container
                clean = killed == 0
                try:
                    proc.wait(timeout=10 if clean else 2)
                except subprocess.TimeoutExpired:
                    self._kill_proc(proc)
                    clean = False
                if not clean:       # not created yet / engine slow: do not leave it behind (F6)
                    self._cleanup_by_name(name)
        except BaseException:
            # controller interrupted (KeyboardInterrupt, ...): do not leave the container running
            killed, _, _ = self._engine(["kill", name])
            self._kill_proc(proc)
            if killed != 0:
                self._cleanup_by_name(name)
            raise
        out, err = self._finish(proc, tails)
        rc = proc.returncode if isinstance(proc.returncode, int) else -1
        cap = self.output_cap
        if floor_hit is not None:                 # killed by the runner: never ok, never "timeout"
            # JV-REL-203a: the marker stays at the START of the capped diagnostic. Callers find
            # the kill by that prefix; a plain tail cut dropped it when the child wrote more
            # stderr than the cap. The child's stderr keeps the room that is left (its tail).
            head = f"{DISK_FLOOR_MARK}: {floor_hit}: container killed\n"[:cap]
            room = cap - len(head)
            return SandboxResult(ok=False, returncode=rc, stdout=out[-cap:],
                                 stderr=head + (err[-room:] if room > 0 else ""),
                                 timed_out=False, sandboxed=True, label=SANDBOX_LABEL)
        return SandboxResult(ok=(rc == 0 and not timed_out), returncode=rc, stdout=out[-cap:],
                             stderr=("timeout\n" + err)[-cap:] if timed_out else err[-cap:],
                             timed_out=timed_out, sandboxed=True, label=SANDBOX_LABEL)

    def _ids(self, filters: List[str], all_states: bool) -> List[str]:
        args = ["ps", "-q", "--no-trunc"] + (["-a"] if all_states else [])
        for f in filters:
            args += ["--filter", f"label={f}"]
        rc, out, _ = self._engine(args)
        if rc != 0:
            return []
        return [x for x in out.split() if _ID_RE.match(x)]

    def running_containers(self, task_id: str) -> int:
        """How many sandbox containers labelled jarvis.task=<task_id> the ENGINE reports as
        running (JV-SEC-204, Council fix1215-w3 item 28 / w10 item 3(i)): 0 means the engine
        answered and listed none. UNKNOWN is never 0: when the engine cannot be started, does not
        answer in time, exits non-zero, or prints anything that is not a container id, this
        raises SandboxUnavailable and the caller must treat occupancy as unknown (refuse).
        Read-only: one `ps`, nothing is killed or removed. The count includes containers this
        process started itself."""
        if not isinstance(task_id, str) or not _TASK_RE.match(task_id):
            raise ValueError(f"task_id refused: {task_id!r}")
        rc, out, _ = self._engine(["ps", "-q", "--no-trunc", "--filter",
                                   f"label={SANDBOX_MARK_LABEL}", "--filter",
                                   f"label={TASK_LABEL_KEY}={task_id}"])
        if rc != 0:
            raise SandboxUnavailable(f"container occupancy unknown: engine ps failed (rc {rc})")
        ids = out.split()
        if not all(_ID_RE.match(x) for x in ids):
            raise SandboxUnavailable("container occupancy unknown: engine ps output not understood")
        return len(set(ids))

    def stop_task(self, task_id: str) -> int:
        """Stop and remove every sandbox container labelled jarvis.task=<task_id>, in ANY state
        (JV-REL-207: a container still in the "created" state would otherwise start after the
        stop). The containers are killed, then force-removed; returns the number whose removal
        the engine confirmed."""
        if not isinstance(task_id, str) or not _TASK_RE.match(task_id):
            raise ValueError(f"task_id refused: {task_id!r}")
        ids = self._ids([SANDBOX_MARK_LABEL, f"{TASK_LABEL_KEY}={task_id}"], all_states=True)
        if not ids:
            return 0
        self._engine(["kill"] + ids)      # a created / exited container makes kill fail: rm -f follows
        _, out, _ = self._engine(["rm", "-f"] + ids)
        done = set(out.split())
        return sum(1 for i in ids if i in done)

    def reap_orphans(self, controller: Optional[str] = None) -> int:
        """Force-remove sandbox containers of this engine (any state) at controller start.
        `controller` (Council COUNCIL-m1-safety-r1 S1): only containers labelled
        jarvis.controller=<controller>, i.e. those the RESTARTING controller itself started; a
        standalone API or another controller on the same engine is left alone. None = every
        jarvis.sandbox=1 container (only valid on an engine dedicated to one controller).
        Returns the number removed."""
        filters = [SANDBOX_MARK_LABEL]
        if controller is not None:
            if not isinstance(controller, str) or not _TASK_RE.match(controller):
                raise ValueError(f"controller id refused: {controller!r}")
            filters.append(f"{CONTROLLER_LABEL_KEY}={controller}")
        ids = self._ids(filters, all_states=True)
        if not ids:
            return 0
        _, out, _ = self._engine(["rm", "-f"] + ids)
        done = set(out.split())
        return sum(1 for i in ids if i in done)
