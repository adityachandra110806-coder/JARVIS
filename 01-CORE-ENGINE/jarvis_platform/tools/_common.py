"""Shared helpers for tool modules (no side effects at import)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional


class ToolError(RuntimeError):
    pass


def need(params: Any, key: str, typ: type = str):
    if not isinstance(params, dict):
        raise ToolError("params must be a dict")
    v = params.get(key)
    if not isinstance(v, typ) or (typ is str and not v.strip()):
        raise ToolError(f"param {key!r} required ({typ.__name__})")
    return v


# ---- workspace containment (owner decision 2026-12-09) ----
# Every file/app tool is confined to ONE configured workspace root: configure_workspace_root(),
# else JARVIS_WORKSPACE. With neither set the tools REFUSE (fail closed): there is no shared-temp
# default any more (a world-writable /tmp/jarvis_ws could be pre-created or symlinked by another
# local user). A step-supplied `workspace` (or any path param) may
# only name a location INSIDE that root; it can never widen it. Containment uses the shared kernel
# primitive `security.path_containment` (realpath + component-aware is_within), so `..` traversal,
# absolute paths outside the root and symlinks resolving outside the root are all refused.
_WS_ROOT: Optional[str] = None


def configure_workspace_root(root: Optional[str] = None) -> None:
    """Pin the single workspace root (None = JARVIS_WORKSPACE env; neither set = tools refuse)."""
    global _WS_ROOT
    _WS_ROOT = root


def workspace_root() -> str:
    from security import path_containment as pc
    # WP-03 hook (repo isolation, AUD-1211-005): while a task that names a repo is running, the
    # root is that task's own worktree (never the global workspace, never the original repo).
    # No task repo in force -> None -> the old behaviour below. An active task whose worktree is
    # gone is a refusal (ToolError, fail closed), never a fallback.
    from jarvis_platform.workspace.isolation import IsolationError, active_task_root
    try:
        task_root = active_task_root()
    except IsolationError as exc:
        raise ToolError(f"task workspace unavailable ({exc}): refused") from None
    if task_root is not None:
        return pc.resolve(task_root)
    base = _WS_ROOT or os.environ.get("JARVIS_WORKSPACE")
    if not isinstance(base, str) or not base.strip():
        raise ToolError("no workspace configured (JARVIS_WORKSPACE is unset): refused")
    os.makedirs(base, exist_ok=True)
    return pc.resolve(base)


def contained(root: str, path: str, what: str = "path") -> str:
    """Resolve `path` (relative paths join onto `root`) and refuse anything outside `root`."""
    from security import path_containment as pc
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ToolError(f"{what} must be a non-empty string")
    root = pc.resolve(root)
    full = pc.resolve(path, root)
    if not pc.is_within(full, root):
        raise ToolError(f"{what} escapes the workspace root: {path!r} refused")
    # WP-03 hook: with a task repo in force, no tool path may lie inside a `.git` entry of the
    # task worktree (the gitlink decides which repository git works on). No task: no-op.
    from jarvis_platform.workspace.isolation import IsolationError, refuse_git_internal
    try:
        refuse_git_internal(full)
    except IsolationError as exc:
        raise ToolError(f"{what}: {exc}") from None
    return full


def workspace(params: Optional[dict] = None) -> str:
    """The configured workspace root, or a step-named directory INSIDE it (never outside)."""
    root = workspace_root()
    req = (params or {}).get("workspace")
    if req in (None, ""):
        return root
    full = contained(root, req, "workspace")
    os.makedirs(full, exist_ok=True)
    return contained(root, full, "workspace")   # re-check after creation


def check_tree(d: str, what: str = "dir") -> None:
    """Refuse a directory tree containing any entry (file, dir or symlink) that resolves outside the
    configured workspace root -- used before copying/serving a tree, since copytree follows links."""
    from security import path_containment as pc
    root = workspace_root()
    for cur, dirs, files in os.walk(d):
        for n in dirs + files:
            p = os.path.join(cur, n)
            if not pc.is_within(pc.resolve(p), root):
                raise ToolError(f"{what} contains an entry resolving outside the workspace root: "
                                f"{os.path.relpath(p, d)!r} refused")


def confine(root: str, path: str) -> str:
    """Resolve path under root; refuse escape (component-aware, symlink-aware). Kept for callers;
    additionally re-checks that the result lies inside the configured workspace root."""
    full = contained(root, path, "path")
    from security import path_containment as pc
    if not pc.is_within(full, workspace_root()):
        raise ToolError(f"path escapes the workspace root: {path!r} refused")
    return full


# ---- best-effort containment for model-authored code ----
# code_run / code_fix_loop / app_test(_bound) / app_run / the approved pytest: see tools/containment.py.
# "best-effort, NOT a security sandbox": a private per-run dir inside the workspace, a scrubbed env,
# OS resource limits on the whole child tree (Windows Job Object / POSIX rlimits, FAIL CLOSED), and
# a Python audit-hook policy in the child (network refused at the Python level only, no reads
# outside the workspace or of other runs' dirs, no writes outside the private dir, no process
# start, no ctypes; os.stat-style probing is NOT blocked) that determined code can bypass.
# The audit hook is not a boundary, so the tier-3 approval gate alone is not enough for it.
#
# COUNCIL-fix1215-w2 item 1 (option (b); owner Decision 71, 2026-12-15): UNTRUSTED CODE RUNS ONLY
# IN THE SANDBOX. In production every real launch of these tools that the sandbox routing
# (sandbox/routing.py) does not run in a container is REFUSED, never run on the host: a mission
# with no registered task workspace is refused, and so is every such action on a host with no
# usable container engine. The best-effort host path survives only behind ONE default-off opt-in,
# configure_host_containment(True), set by trusted wiring (tests, the simulator); it is never read
# from a step, an environment variable or a config file, and no production wiring sets it.
CPU_SECONDS = 20
ADDRESS_SPACE = 512 * 1024 * 1024
FILE_SIZE = 8 * 1024 * 1024
MAX_PROCS = 32
MAX_OPEN_FILES = 64
OUTPUT_CAP = 8000
RUNS_DIR = ".jarvis_runs"

_HOST_CONTAINMENT_ALLOWED = False   # trusted wiring only (configure_host_containment)
HOST_REFUSAL = ("host-path containment is not a boundary: untrusted code runs only in the "
                "sandbox; refused, nothing was run")
TASK_HOST_REFUSAL = ("a sandbox task is in force, but this call was not routed to its container "
                     "(working directory outside the task workspace, or no container form): "
                     "untrusted code runs only in the sandbox; refused, nothing was run")


def configure_host_containment(allowed: bool = False) -> None:
    """TRUSTED WIRING ONLY (tests, the simulator; no production wiring calls it). Only the
    literal True lets code_run / code_fix_loop / app_test / app_test_bound / app_run and the
    approved pytest start a child ON THE HOST under the best-effort containment (labelled
    "best-effort, NOT a security sandbox") when the sandbox routing does not take the call.
    Default False: such a call is refused. Never read from a step, the environment or a file."""
    global _HOST_CONTAINMENT_ALLOWED
    _HOST_CONTAINMENT_ALLOWED = allowed is True


def host_containment_allowed() -> bool:
    return _HOST_CONTAINMENT_ALLOWED is True


def require_host_containment(cwd: Optional[str]) -> None:
    """The gate in front of every REAL host launch of model-written code (run_cmd's isolated
    path with or without the containment=False override, and app_builder.serve). Raises ToolError
    before anything is spawned unless trusted wiring opted in. Even with the opt-in it refuses
    while a sandbox task applies to the call (`cwd` inside a registered task workspace, or an
    active task): a task's code never reaches the host because its working directory lies
    outside the task worktree (the terminal_admin pytest gap, C4)."""
    from ..sandbox import routing as _sandbox_routing
    if _sandbox_routing.run_dir_base(cwd) is not None:
        raise ToolError(TASK_HOST_REFUSAL)
    if _HOST_CONTAINMENT_ALLOWED is not True:
        raise ToolError(HOST_REFUSAL)


def isolated_env(home: str) -> Dict[str, str]:
    """Minimal environment: no inherited secrets/tokens, HOME/TMP pinned to the scratch dir,
    proxy vars pointed at a dead local port. This env does NOT block sockets by itself; the
    Python-level network refusal is the child-side audit hook (tools/_containment_boot.py), which
    is defence-in-depth and bypassable, not a boundary."""
    env = {"PATH": os.path.dirname(os.path.abspath(sys.executable)), "HOME": home, "USERPROFILE": home,
           "TMPDIR": home, "TEMP": home, "TMP": home, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONNOUSERSITE": "1", "LANG": "C.UTF-8",
           "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
           "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": ""}
    for k in ("SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC"):   # Windows needs these to start python
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


# JV-SEC-210: what a host child process may inherit from the daemon. Everything else (for
# example ANTHROPIC_API_KEY and other tokens) is dropped. Names compare case-insensitively
# (Windows environment names are case-insensitive).
CHILD_ENV_BASE = ("PATH", "PATHEXT", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE",
                  "COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE",
                  "TZ", "USER", "USERNAME", "LOGNAME")
# deploy_ssh (scp): the SSH agent socket so key-based BatchMode login keeps working
CHILD_ENV_SSH = ("SSH_AUTH_SOCK", "SSH_AGENT_PID")
# host health checks (systemctl, docker): the endpoint the daemon's own engine / bus uses
CHILD_ENV_OPS = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DOCKER_HOST", "DOCKER_CONTEXT",
                 "DOCKER_CONFIG", "CONTAINER_HOST")


def child_env(extra_keys=(), source=None) -> Dict[str, str]:
    """JV-SEC-210: an allowlisted copy of the daemon environment for a host child process:
    CHILD_ENV_BASE plus `extra_keys` (the variables that command needs). `source` defaults to
    os.environ. Never raises for a mapping of strings."""
    src = os.environ if source is None else source
    keep = {k.upper() for k in tuple(CHILD_ENV_BASE) + tuple(extra_keys)}
    return {k: v for k, v in src.items()
            if isinstance(k, str) and isinstance(v, str) and k.upper() in keep}


def default_limits(cpu: bool = True):
    """The standard containment limits (cpu=False for long-running servers: app_run)."""
    from .containment import Limits
    return Limits(memory_bytes=ADDRESS_SPACE, cpu_seconds=CPU_SECONDS if cpu else None,
                  max_processes=MAX_PROCS, file_size=FILE_SIZE, open_files=MAX_OPEN_FILES)


def run_dir(prefix: str = "jarvis_run_", near: Optional[str] = None) -> str:
    """A fresh private per-run directory INSIDE the configured workspace root
    (<root>/.jarvis_runs/<prefix>XXXX). Refuses (ToolError) when no workspace is configured.

    WP-04 (REVIEW-wp04 F2): when `near` (the step's working directory; default: the root) lies in
    a registered sandbox task workspace, or a sandbox task is active, the run dir is created under
    THAT task workspace (<task worktree>/.jarvis_runs/...), so it is inside the container's one
    mount and the run is really routed. Still always inside the configured root."""
    root = workspace_root()
    home = root
    from security import path_containment as pc
    from ..sandbox import routing as _sandbox_routing
    task_ws = _sandbox_routing.run_dir_base(near if near is not None else root)
    if task_ws is not None and pc.is_within(pc.resolve(task_ws), root):
        home = pc.resolve(task_ws)
    base = contained(root, os.path.join(home, RUNS_DIR), "run dir")
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix=prefix, dir=contained(root, base, "run dir"))
    if home != root:
        # a .jarvis_runs that is a link out of the task worktree would move the run out of the
        # sandbox mount (and so onto the host path): refuse
        try:
            contained(home, d, "run dir")
        except ToolError:
            os.rmdir(d)
            raise ToolError("task run dir resolves outside the task workspace: refused") from None
    return contained(root, d, "run dir")


def contained_python(target: List[str], private: str, extra_write: Optional[List[str]] = None,
                     net: str = "none", syspath0: Optional[str] = None,
                     containment: bool = True) -> List[str]:
    """argv for `python -I <target>` under the child-side policy (tools/_containment_boot.py):
    reads only inside the workspace root (+ the Python runtime), writes only inside `private`
    (+ `extra_write`, each of which must lie inside the workspace root), network per `net`.
    containment=False (trusted wiring only) gives the plain `python -I <target>`."""
    if containment is not True:
        return [sys.executable, "-I"] + list(target)
    from .containment import python_argv
    root = workspace_root()
    writes = [contained(root, private, "run dir")]
    writes += [contained(root, w, "write root") for w in (extra_write or [])]
    # other runs' private dirs (<root>/.jarvis_runs/*) are refused even though they lie inside
    # the read root (REVIEW-FIX-P4-38f7479 #5); this run's own private dir stays usable.
    # WP-04 F2: a run dir may live under a task workspace's own .jarvis_runs; exclude that too.
    exclude = [os.path.join(root, RUNS_DIR)]
    parent = os.path.dirname(writes[0])
    if os.path.basename(parent) == RUNS_DIR and parent not in exclude:
        exclude.append(parent)
    return python_argv(list(target), [root], writes, net=net, syspath0=syspath0,
                       read_exclude=exclude)


_PYTEST_CONFIGS = (("pytest.ini", None), (".pytest.ini", None),
                   ("pyproject.toml", "[tool.pytest.ini_options]"), ("tox.ini", "[pytest]"),
                   ("setup.cfg", "[tool:pytest]"))
_PYTEST_CONFIG_MAX = 1024 * 1024   # bytes; a larger config candidate is refused


def pytest_config_args(cwd: str, private: str) -> List[str]:
    """`--rootdir <cwd> -c <config> --confcutdir <cwd>` for an approved pytest run
    (REVIEW-FIX-P4-38f7479 #7), so
    pytest never searches ABOVE the step's working directory for a pytest.ini / tox.ini /
    setup.cfg / pyproject.toml (outside the workspace those reads are refused and pytest would
    crash; inside it, a parent's config is not this step's). The config is the first file in
    `cwd` that pytest itself would use; if there is none, an empty one written into the private
    run dir (removed with it).

    This runs in the DAEMON, outside containment (REVIEW-FIX-P4-24f7048 F2): a UNC or \\\\?\\ working
    directory is refused, a candidate that is a symlink/junction/other reparse point is refused
    (lstat, never followed: a link could point at an SMB share or anywhere on the host), and a
    candidate larger than _PYTEST_CONFIG_MAX bytes is refused; the read itself is capped too."""
    import stat as _stat
    if cwd.replace("/", "\\").startswith("\\\\"):
        raise ToolError(f"pytest working directory must be a local drive path: {cwd!r} refused")
    cfg = None
    for name, section in _PYTEST_CONFIGS:
        p = os.path.join(cwd, name)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if _stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ToolError(f"pytest config {name!r} is a symlink/junction: refused")
        if not _stat.S_ISREG(st.st_mode):
            continue
        if st.st_size > _PYTEST_CONFIG_MAX:
            raise ToolError(f"pytest config {name!r} is larger than {_PYTEST_CONFIG_MAX} bytes: "
                            "refused")
        if section is None:
            cfg = p
            break
        try:
            with open(p, "rb") as f:
                data = f.read(_PYTEST_CONFIG_MAX + 1)
        except OSError:
            continue
        if len(data) > _PYTEST_CONFIG_MAX:
            raise ToolError(f"pytest config {name!r} is larger than {_PYTEST_CONFIG_MAX} bytes: "
                            "refused")
        if section in data.decode("utf-8", "replace"):
            cfg = p
            break
    if cfg is None:
        cfg = os.path.join(private, "pytest.ini")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("[pytest]\n")
    # --confcutdir: conftest.py files are looked up down from cwd (pytest's default would be the
    # config file's folder, which hides a workspace conftest.py when the config is the private one)
    return ["--rootdir", cwd, "-c", cfg, "--confcutdir", cwd]


def scratch_dir(prefix: str = "jarvis_iso_") -> str:
    """Kept for callers: now the same as run_dir (private dir inside the workspace root)."""
    return run_dir(prefix)


def run_cmd(argv: List[str], cwd: Optional[str] = None, timeout: float = 30.0,
            runner=None, env: Optional[Dict[str, str]] = None, isolate: bool = False,
            limits=None, containment: bool = True,
            sandbox_argv: Optional[List[str]] = None,
            require_sandbox: bool = False) -> Dict[str, Any]:
    """subprocess without a shell, with timeout. `runner` is injectable for tests.

    isolate=True (model-written code): UNTRUSTED CODE RUNS ONLY IN THE SANDBOX (COUNCIL-fix1215-w2
    item 1). A real launch that the sandbox routing does not run in a container raises ToolError
    ("... only in the sandbox; refused, nothing was run") unless trusted wiring called
    configure_host_containment(True); the containment=False override does not get around that.
    Under that opt-in the child tree runs under OS resource limits
    (tools/containment.py: Windows Job Object / POSIX rlimits) and is killed as a whole on timeout.
    FAIL CLOSED: if the limits cannot be applied this raises ToolError and nothing runs, unless
    trusted wiring code passed containment=False (never taken from a step). The result carries
    "containment": "best-effort, NOT a security sandbox".
    sandbox_argv (WP-04): the same command in container form (program name inside the sandbox
    image, host paths inside the task workspace); used only by the sandbox routing hook below.
    require_sandbox (WP-04, REVIEW-wp04 F1): anything but the literal False means the caller
    relies on the container sandbox (e.g. a step pre-authorized because it is sandboxed): the
    call is REFUSED, nothing run, unless the sandbox actually runs it. A result with
    result["sandboxed"] is True came from a container; see sandbox.routing.was_sandboxed().
    Output is truncated to OUTPUT_CAP chars per stream."""
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ToolError("argv must be a non-empty list of strings")
    if env is None and runner is None:
        env = child_env()        # JV-SEC-210: a real host child never inherits the full env
    from . import containment as cm
    need_sandbox = require_sandbox is not False
    if need_sandbox and not (isolate and runner is None and containment is True):
        raise ToolError("sandbox required, but this call cannot be routed to it (not an isolated "
                        "run, or a test runner / containment override is in force): refused, "
                        "nothing was run")
    if isolate and runner is None and containment is True:
        # --- WP-04 sandbox routing hook (jarvis_platform/sandbox/routing.py) ---
        # A code/test run inside a registered task workspace goes through the container sandbox
        # ("sandbox-enforced (tested config)") or is REFUSED (no engine = refusal, never the
        # host). None = not a sandbox call (no container form, or cwd outside every registered
        # task workspace): refused by the host gate below unless trusted wiring opted in.
        from ..sandbox import routing as _sandbox_routing
        routed = _sandbox_routing.route(sandbox_argv, cwd=cwd, timeout=timeout, env=env,
                                        output_cap=OUTPUT_CAP, require=need_sandbox)
        if routed is not None:
            return routed
        if need_sandbox:
            raise ToolError("sandbox required, but the call was not routed: refused, nothing was run")
        # --- end WP-04 hook ---
    if isolate and runner is None:
        # COUNCIL-fix1215-w2 item 1: a REAL host launch of model-written code, contained or with
        # the containment=False override (which therefore cannot get around this gate). Refused
        # before anything is spawned unless trusted wiring opted in (never inside a sandbox task).
        require_host_containment(cwd)
    if isolate and runner is None and containment is True:
        try:
            return cm.run(argv, cwd=cwd, timeout=timeout, env=env,
                          limits=limits or default_limits(), output_cap=OUTPUT_CAP)
        except cm.ContainmentUnavailable as exc:
            raise ToolError(f"containment could not be applied ({exc}): refused, nothing was run") from None
    run = runner
    if run is None:
        # WP-05 (AUD-1211-006): the child is registered to the current task and a timeout kills
        # the whole process tree (subprocess.run killed only the direct child)
        from jarvis_platform.daemon import procs as _procs
        run = _procs.run
    kw: Dict[str, Any] = dict(cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=False)
    if env is not None:
        kw["env"] = env
    if isolate and runner is None:
        kw["errors"] = "replace"
    try:
        if runner is None:
            try:   # WP-05: same error type as the contained path; fail closed, nothing was run
                p = run(argv, **kw)
            except _procs.ProcessTrackingUnavailable as exc:
                raise ToolError(str(exc)) from None
        else:
            p = run(argv, **kw)
    except subprocess.TimeoutExpired:
        res = {"ok": False, "returncode": None, "stdout": "", "stderr": "timeout", "timed_out": True}
    else:
        res = {"ok": p.returncode == 0, "returncode": p.returncode,
               "stdout": (p.stdout or "")[-OUTPUT_CAP:], "stderr": (p.stderr or "")[-OUTPUT_CAP:],
               "timed_out": False}
    if isolate:
        res["containment"] = cm.LABEL if containment is True else cm.DISABLED_LABEL
    return res