"""DockerRunner: run one command in a throw-away, locked-down container (Docker Engine or Podman).

Every run is `<engine> run` with, always:
  --rm, --pull never                     no leftover container, no image pull at run time
  --network none                         unless network=True AND the constructor allow flag is set
  --read-only + --tmpfs /tmp             read-only root filesystem, small noexec scratch
  ONE --mount: workdir -> /work (rw)     nothing else from the host; never an engine socket
  --user <non-root uid:gid>, --cap-drop ALL, --security-opt no-new-privileges
  --pids-limit, --memory (+ equal --memory-swap), --cpus
  --label jarvis.sandbox=1, --label jarvis.task=<task_id>, --name jarvis-sbx-<task>-<random>
  -e KEY=VALUE only for allowlisted keys (plus a fixed HOME/TMPDIR inside the container)

The engine path, image, limits, uid and the network allow flag are bound at construction by
trusted wiring (jarvis_platform.sandbox.get_runner reads the daemon's own environment). Nothing
in a step can change them. There is no flag that turns the restrictions off.

Label: SANDBOX_LABEL ("sandbox-enforced (tested config)"), not "OS-enforced". Whether the flags
hold on a given host is what tests/test_sandbox_validation_docker.py checks (requires_docker).
Rootless Podman note: the non-root --user may not be able to write the bind mount without a
matching user namespace mapping; Docker Engine is the first tested target (see deploy/sandbox).
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import threading
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from security import path_containment as pc

from . import SANDBOX_LABEL, SandboxRefused, SandboxResult, SandboxUnavailable

ENGINES = ("docker", "podman")
CONTAINER_WORKDIR = "/work"
SANDBOX_MARK_LABEL = "jarvis.sandbox=1"
TASK_LABEL_KEY = "jarvis.task"
NO_TASK = "_none"                       # label value for runs without a task id (not a valid id)
TMPFS_SPEC = "/tmp:rw,noexec,nosuid,nodev,size=64m"
DEFAULT_UID_GID = "10001:10001"
DEFAULT_PIDS_LIMIT = 128
DEFAULT_MEMORY = "1g"
DEFAULT_CPUS = "1.0"
DEFAULT_OUTPUT_CAP = 8000               # chars kept per stream (tail)
DEFAULT_MAX_TIMEOUT_S = 3600.0
ENGINE_CMD_TIMEOUT_S = 15.0             # kill / ps / inspect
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
                 max_timeout_s: float = DEFAULT_MAX_TIMEOUT_S, launcher=None):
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

    def build_run_argv(self, argv: List[str], *, workdir: str, network: bool = False,
                       env: Optional[dict] = None, task_id: Optional[str] = None,
                       name: Optional[str] = None, cwd: Optional[str] = None) -> List[str]:
        """The full `<engine> run ...` argv. Raises SandboxRefused; starts nothing."""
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
        return [self.engine_path, "run", "--rm", "--pull", "never",
                "--name", name,
                "--label", SANDBOX_MARK_LABEL, "--label", f"{TASK_LABEL_KEY}={task}",
                "--network", "bridge" if network else "none",
                "--read-only", "--tmpfs", TMPFS_SPEC,
                "--mount", f"type=bind,source={real},target={CONTAINER_WORKDIR}",
                "--workdir", self._container_cwd(real, cwd),
                "--user", self.user,
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", str(self.pids_limit),
                "--memory", self.memory, "--memory-swap", self.memory,
                "--cpus", self.cpus,
                *self._env_args(env),
                self.image, *argv]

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

    # ---- SandboxRunner contract ----
    def run(self, argv: List[str], *, workdir: str, timeout_s: float, network: bool = False,
            env: Optional[dict] = None, task_id: Optional[str] = None,
            cwd: Optional[str] = None) -> SandboxResult:
        """Run argv in a fresh container with `workdir` mounted read-write at /work.
        `cwd` (optional extension to the contract) is a directory inside `workdir` to start in.
        On timeout the container is killed by name (`<engine> kill`) and timed_out=True."""
        if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) \
                or not 0 < timeout_s <= self.max_timeout_s:
            raise SandboxRefused(f"timeout_s must be a number in (0, {self.max_timeout_s:g}]")
        name = self._new_name(self._task(task_id))
        full = self.build_run_argv(argv, workdir=workdir, network=network, env=env,
                                   task_id=task_id, name=name, cwd=cwd)
        proc = self._spawn(full)
        tails = [_Tail(s, self.output_cap * 4) for s in (proc.stdout, proc.stderr) if s is not None]
        for t in tails:
            t.start()
        timed_out = False
        try:
            try:
                proc.wait(timeout=float(timeout_s))
            except subprocess.TimeoutExpired:
                timed_out = True
                self._engine(["kill", name])          # stops every process in the container
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._kill_proc(proc)
        except BaseException:
            # controller interrupted (KeyboardInterrupt, ...): do not leave the container running
            self._engine(["kill", name])
            self._kill_proc(proc)
            raise
        out, err = self._finish(proc, tails)
        rc = proc.returncode if isinstance(proc.returncode, int) else -1
        cap = self.output_cap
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

    def stop_task(self, task_id: str) -> int:
        """Kill every running sandbox container labelled jarvis.task=<task_id>; returns the count."""
        if not isinstance(task_id, str) or not _TASK_RE.match(task_id):
            raise ValueError(f"task_id refused: {task_id!r}")
        ids = self._ids([SANDBOX_MARK_LABEL, f"{TASK_LABEL_KEY}={task_id}"], all_states=False)
        if not ids:
            return 0
        _, out, _ = self._engine(["kill"] + ids)
        done = set(out.split())
        return sum(1 for i in ids if i in done)

    def reap_orphans(self) -> int:
        """Force-remove EVERY sandbox container of this engine (any state). For controller start:
        whatever carries the jarvis.sandbox=1 label then was left by a controller that died.
        Assumes one controller per engine. Returns the number removed."""
        ids = self._ids([SANDBOX_MARK_LABEL], all_states=True)
        if not ids:
            return 0
        _, out, _ = self._engine(["rm", "-f"] + ids)
        done = set(out.split())
        return sum(1 for i in ids if i in done)
