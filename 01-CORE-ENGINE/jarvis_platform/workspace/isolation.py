"""Per-task repo isolation (roadmap WP-03; AUD-1211-005, AUD-1211-029; vision L2, NS4, AC3).

A task that names a repository never works in that repository's own working tree. It works in

  * a linked git worktree `<root>/<task_id>` on a new branch `jarvis/night/<task_id>`
    (`git worktree add <root>/<task_id> -b jarvis/night/<task_id> <base>`), or
  * for a directory that is not a git repository: a plain copy `<root>/<task_id>` with its own
    throw-away git repository (baseline commit on `jarvis/night/<task_id>`), so a diff exists.

While a task scope is active (`task_scope`, entered by the Mission Engine when
`context["task"]["repo"]` is set) `tools/_common.workspace_root()` resolves to that directory
instead of the global JARVIS_WORKSPACE, so every workspace-confined tool is confined to it.

What this is, and is not (honest labels):
  * App-level confinement: best-effort, NOT a boundary. It relies on the tools' own workspace
    checks (`security.path_containment`); it is not OS- or sandbox-enforced.
  * A linked worktree shares the original repository's `.git` directory. Commits made by the task
    write new objects, the `jarvis/night/<task_id>` ref and `worktrees/<task_id>` admin data INTO
    that `.git` directory. What stays untouched (and what `original_fingerprint` checks) is the
    user's HEAD, branch refs, index, working files and hooks.
  * Because the refs are shared, terminal git is narrowed while a task is active
    (`check_task_git`): only status/log/diff/add/commit, `git push` refused at every tier, commit
    only onto the task's own branch, and only when git resolves to the task directory and its
    expected git dir. Tool paths inside a `.git` entry of the task tree are refused
    (`refuse_git_internal`). Both are app-level checks made just before the call: best-effort.
  * The active task is a ContextVar. It reaches a new thread only when that thread is started in
    a copy of the caller's context (tier3/coordination.py does this). Any OTHER thread sees no
    task and resolves the global workspace: a named gap, not fail-closed.
  * Hardened git (`hardened_git_args` / `hardened_git_env`) switches off the config-driven
    programs named in AUD-1211-029 and REVIEW-wp03 finding 9: hooks, fsmonitor, pager, editor,
    `diff.external`, credential helpers, askpass, `gpg.program` (and signing), `core.sshCommand`,
    every transport except local files (`protocol.allow=never`), and, when the repository is
    named, each clean / smudge / process filter and diff / merge driver that any config level
    defines (`filter.*`, listed first, then blanked one by one: git has no wildcard override).
    Every host-side git call of the platform goes through these args: this module's own `_git`
    (worktree setup, diff capture for the report, fingerprint) and tools/terminal.py.
    LABEL: app-level, best-effort, NOT a boundary. The driver list is read just before the
    command (a config change in between is not excluded), and a git version with a config-driven
    program not named here is not covered. The control for code that can write `.git/config` is
    the container sandbox, whose `.git` mount is read-only.
  * A task repository must pass `approved_repos.check` (always-deny list + approved-repo
    registry) before anything is created, and copy mode (a non-git directory) is capped at
    COPY_MAX_FILES / COPY_MAX_BYTES; above the cap the task is refused, nothing is copied.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional

from security import path_containment as pc

from . import approved_repos

BRANCH_PREFIX = "jarvis/night/"
PATCH_DIR = "_patches"
RUNS_DIR = ".jarvis_runs"            # tools/_common.RUNS_DIR: private run dirs, never part of a diff
HOOKS_DIR_NAME = "git_empty_hooks"   # under JARVIS_DATA
WORKTREES_DIR_NAME = "task_worktrees"  # under JARVIS_DATA
GIT_TIMEOUT = 120.0
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ENV_KEEP = ("PATH", "PATHEXT", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC",
             "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ")
_MAX_ATTEMPTS = 20
FP_MAX_FILES = 20000                 # original_fingerprint: content-hash budget per bounded set
FP_MAX_BYTES = 256 * 1024 * 1024
COPY_MAX_FILES = 50000               # copy mode (a non-git directory): refuse above either cap
COPY_MAX_BYTES = 500 * 1024 * 1024
# The only git verbs a terminal tool may run while a task repo is in force. `commit` is the single
# ref-moving one and is allowed only onto the task's own branch (check_task_git). Everything else
# (push above all) is refused: a linked worktree shares its refs with the user's repository.
TASK_GIT_VERBS = frozenset({"status", "log", "diff", "add", "commit"})
_TASK_REF_MOVING = frozenset({"commit"})


class IsolationError(RuntimeError):
    """Repo isolation could not be set up or verified. Callers fail closed (nothing runs in the
    original repository or the global workspace instead)."""


@dataclass(frozen=True)
class TaskWorkspace:
    task_id: str
    path: str
    branch: str
    base_commit: str
    original_repo: str


# ------------------------------------------------------------------ hardened git
_FALLBACK_HOOKS: Optional[str] = None


def _empty_hooks_dir() -> str:
    """An empty directory used as core.hooksPath: `<JARVIS_DATA>/git_empty_hooks`. Without
    JARVIS_DATA (unit tests of single tools) a private per-process temp dir. FAIL CLOSED: if the
    directory is not empty (someone planted a hook) this raises and no git command is built."""
    global _FALLBACK_HOOKS
    data = os.environ.get("JARVIS_DATA")
    if isinstance(data, str) and data.strip():
        d = os.path.join(os.path.abspath(data), HOOKS_DIR_NAME)
        os.makedirs(d, exist_ok=True)
    else:
        if _FALLBACK_HOOKS is None or not os.path.isdir(_FALLBACK_HOOKS):
            _FALLBACK_HOOKS = tempfile.mkdtemp(prefix="jarvis_git_empty_hooks_")
        d = _FALLBACK_HOOKS
    if os.listdir(d):
        raise IsolationError(f"git hooks directory {d!r} is not empty: refused")
    return d


# Command-line config wins over repository, global and system config. An EMPTY value switches the
# program off; where git would try to start an empty program name (diff.external) the command
# fails instead of running the configured one (fail closed).
_BASE_CONFIG = ("-c", "core.fsmonitor=",
                "-c", "core.pager=cat",
                "-c", "core.editor=true",   # `git commit` without -m must not start a configured editor
                "-c", "sequence.editor=true",
                "-c", "core.askPass=",
                "-c", "credential.helper=",          # empty = reset the helper list (no helper runs)
                "-c", "diff.external=",
                "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", "-c", "push.gpgSign=false",
                "-c", "log.showSignature=false",
                # a submodule has its own config (fsmonitor, filters) that -c does not reach:
                # status / diff do not descend into submodules
                "-c", "diff.ignoreSubmodules=all", "-c", "submodule.recurse=false",
                "-c", "protocol.allow=never",        # every transport off ...
                "-c", "protocol.file.allow=user")    # ... except local files, named by the caller
# only for a human-approved `git push` outside a task (tools/terminal.py): https and ssh
_NETWORK_CONFIG = ("-c", "protocol.https.allow=always", "-c", "protocol.ssh.allow=always")
DISABLED_PROGRAM = "jarvis-disabled-program"   # never exists: it would sit in the EMPTY hooks dir
MAX_DRIVERS = 200
_DRIVER_PATTERN = r"^(filter|diff|merge)\..*\.(clean|smudge|process|command|textconv|driver)$"
_DRIVER_KEY = re.compile(r"^(filter|diff|merge)\.(.+)\.(clean|smudge|process|command|textconv|driver)$",
                         re.IGNORECASE | re.DOTALL)


def _git_base_env(worktree: Optional[str]) -> Dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if os.environ.get(k)}
    env.update(hardened_git_env(worktree))
    return env


def _driver_overrides(repo: str) -> List[str]:
    """`-c <key>=` for every filter / diff / merge driver program that any config level visible
    from `repo` defines (git cannot override `filter.*` with a wildcard, so the names are listed
    first: `git config --get-regexp`, which runs no configured program). FAIL CLOSED: if the list
    cannot be read, is too long, or holds a name that `-c` cannot express, IsolationError."""
    try:
        p = _launch(["git"] + list(_BASE_CONFIG) + ["--no-pager", "config", "-z", "--name-only",
                                                    "--get-regexp", _DRIVER_PATTERN],
                    dict(cwd=repo, env=_git_base_env(repo), capture_output=True,
                         timeout=GIT_TIMEOUT, shell=False))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IsolationError(f"git config (driver list) could not run: {type(exc).__name__}") from None
    if p.returncode not in (0, 1):               # 1 = no such key: nothing to switch off
        raise IsolationError(f"git config (driver list) failed ({p.returncode}): refused")
    names = sorted({n for n in (p.stdout or b"").decode("utf-8", "replace").split("\0") if n})
    if len(names) > MAX_DRIVERS:
        raise IsolationError("too many git filter/diff/merge drivers configured: refused")
    out: List[str] = []
    filters = set()
    for key in names:
        m = _DRIVER_KEY.match(key)
        if not m or "=" in key or "\n" in key or "\r" in key:
            raise IsolationError("a configured git driver name cannot be switched off: refused")
        out += ["-c", key + "="]
        if m.group(1).lower() == "filter":
            filters.add(m.group(2))
    for name in sorted(filters):                 # a blanked filter must not be "required"
        out += ["-c", f"filter.{name}.required=false"]
    return out


def hardened_git_args(repo: Optional[str] = None, *, network: bool = False) -> List[str]:
    """Global git options placed right after `git` on every invocation (command-line config wins
    over repository, global and system config). See the module docstring for what is switched off.

    `repo` (the directory git will run in): when given, the filter / diff / merge drivers defined
    for it are switched off too (`_driver_overrides`); every caller in the platform passes it.
    `network=True` (trusted callers only; a human-approved `git push` outside a task): https and
    ssh stay usable and ssh is the plain `ssh` from PATH, never a configured `core.sshCommand`;
    credential helpers and askpass stay off. Otherwise only local-file transport is allowed and
    `core.sshCommand` points at a program that does not exist."""
    hooks = _empty_hooks_dir().replace("\\", "/")     # verified empty: fail closed otherwise
    disabled = f"{hooks}/{DISABLED_PROGRAM}"
    args = ["-c", f"core.hooksPath={hooks}"] + list(_BASE_CONFIG)
    args += ["-c", f"gpg.program={disabled}", "-c", f"gpg.ssh.program={disabled}",
             "-c", f"gpg.x509.program={disabled}"]
    if network is True:
        args += list(_NETWORK_CONFIG) + ["-c", "core.sshCommand=ssh"]
    else:
        # shell-quoted when the path allows it; else the bare name (ssh is unreachable anyway:
        # protocol.allow=never)
        safe = not any(c in disabled for c in "\"'$`\\\n")
        args += ["-c", f'core.sshCommand="{disabled}"' if safe else f"core.sshCommand={DISABLED_PROGRAM}"]
    if repo is not None:
        args += _driver_overrides(repo)
    return args + ["--no-pager"]     # a per-command `pager.<cmd>` setting never starts a program


def hardened_git_env(worktree: Optional[str] = None) -> Dict[str, str]:
    """Environment additions for a git invocation. GIT_CEILING_DIRECTORIES is the PARENT of
    `worktree`, so repository discovery never climbs above the worktree (a workspace that is not a
    repository can never make git operate on an enclosing one)."""
    env = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    if worktree:
        wt = os.path.abspath(worktree)
        parent = os.path.dirname(wt.rstrip("\\/")) or wt
        if parent and not pc.same_path(parent, wt):
            env["GIT_CEILING_DIRECTORIES"] = parent
    return env


# ------------------------------------------------------------------ HALT-aware scope close
# Council COUNCIL-m1-safety-r1 S3 (AMEND). While a task scope is being closed with a HALT check,
# every host git launch (diff capture and worktree release) first reads the check (fail closed:
# an exception counts as halted) and then runs as a process REGISTERED with the process registry
# (daemon.procs), so the halt watcher's kill_all stops one already in flight.
SCOPE_HALTED_REASON = "not captured: system halted"
_CLEANUP: contextvars.ContextVar = contextvars.ContextVar("jarvis_scope_cleanup", default=None)


class ScopeHalted(IsolationError):
    """The system is halted: the scope-close git command was NOT started."""


def _halted_now(halted: Callable[[], Any]) -> bool:
    try:
        return bool(halted())
    except Exception:
        return True                       # fail closed: an unreadable kill switch is a halt


def _guarded_git(argv: List[str], kw: Dict[str, Any], guard: tuple) -> subprocess.CompletedProcess:
    """One scope-close git command: HALT check, then a tracked process (killed by the halt
    watcher through the registry). Same result shape as subprocess.run(capture_output=True)."""
    halted, key = guard
    if _halted_now(halted):
        raise ScopeHalted("scope-close git not started: system halted")
    from jarvis_platform.daemon import procs
    popen_kw = {k: v for k, v in kw.items() if k not in ("capture_output", "timeout")}
    popen_kw.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if os.name != "nt":
        popen_kw["start_new_session"] = True   # its own group: the registry can killpg it
    p = subprocess.Popen(argv, **popen_kw)
    try:
        procs.register(key, pid=p.pid)      # while halted, register() kills it at once
    except Exception:
        with contextlib.suppress(OSError):
            p.kill()
        with contextlib.suppress(Exception):
            p.communicate(timeout=5)
        raise IsolationError("scope-close git could not be tracked: stopped (fail closed)") from None
    try:
        out, err = p.communicate(timeout=kw.get("timeout", GIT_TIMEOUT))
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            p.kill()
        with contextlib.suppress(Exception):
            p.communicate(timeout=5)
        raise
    finally:
        procs.forget_if_done(key)            # a finished helper leaves no registry entry
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def _launch(argv: List[str], kw: Dict[str, Any]) -> subprocess.CompletedProcess:
    """Every host git process of this module starts here: during a HALT-aware scope close it is
    HALT-checked and registered (_guarded_git); otherwise it runs through daemon.procs.run
    (JV-REL-205, COUNCIL-fix1215-w3 item 17): registered to the current task, so the halt
    watcher's kill_all and kill_task(task) reach it, and a timeout kills its whole tree. Same
    result shape, exit code and text/bytes behaviour as subprocess.run(capture_output=True):
    without `text=True` the output stays bytes. A process that cannot be tracked is refused
    (IsolationError), never run untracked."""
    guard = _CLEANUP.get()
    if guard is not None:
        return _guarded_git(argv, kw, guard)
    from jarvis_platform.daemon import procs
    run_kw = dict(kw)
    run_kw["text"] = kw.get("text") is True
    try:
        return procs.run(argv, **run_kw)
    except procs.ProcessTrackingUnavailable as exc:
        raise IsolationError(f"git could not be tracked: {exc}") from None


def _git(args: List[str], cwd: str, *, ceiling: Optional[str] = None,
         env: Optional[Dict[str, str]] = None, check: bool = True,
         text: bool = True, own_hooks_path: bool = False) -> subprocess.CompletedProcess:
    """own_hooks_path=True drops ONLY the core.hooksPath override, for the one read-only query that
    must see the repository's own setting (`rev-parse --git-path hooks`); rev-parse runs no hook."""
    full_env = _git_base_env(ceiling or cwd)
    full_env.update(env or {})
    kw: Dict[str, Any] = dict(cwd=cwd, env=full_env, capture_output=True, timeout=GIT_TIMEOUT,
                              shell=False)
    if text:
        kw.update(text=True, encoding="utf-8", errors="replace")
    guard = _CLEANUP.get()
    if guard is not None and _halted_now(guard[0]):    # before ANY git, also the driver listing
        raise ScopeHalted("scope-close git not started: system halted")
    try:
        hard = list(_BASE_CONFIG) if own_hooks_path else hardened_git_args(cwd)
        p = _launch(["git"] + hard + list(args), kw)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IsolationError(f"git {args[0]} could not run: {type(exc).__name__}") from None
    if check and p.returncode != 0:
        err = p.stderr if text else (p.stderr or b"").decode("utf-8", "replace")
        raise IsolationError(f"git {args[0]} failed ({p.returncode}): {(err or '').strip()[:300]}")
    return p


# ------------------------------------------------------------------ helpers
def _check_task_id(task_id: Any) -> str:
    if not isinstance(task_id, str) or not _TASK_ID.match(task_id):
        raise IsolationError("task_id must match [A-Za-z0-9][A-Za-z0-9_-]{0,63}: refused")
    return task_id


def _is_git_repo(repo: str) -> bool:
    """True only when `repo` itself is the top of a git working tree (a `.git` entry in it)."""
    if not os.path.lexists(os.path.join(repo, ".git")):
        return False
    p = _git(["rev-parse", "--show-toplevel"], repo, check=False)
    return p.returncode == 0 and pc.same_path(pc.resolve(p.stdout.strip()), pc.resolve(repo))


def _sha_file(path: str) -> str:
    h = hashlib.sha256()
    try:
        if os.path.islink(path):
            return "link:" + os.readlink(path)
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError as exc:
        return f"<unreadable:{type(exc).__name__}>"
    return h.hexdigest()


def _rmtree(path: str) -> None:
    def _onexc(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)   # git objects are read-only on Windows
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onexc=_onexc)


def _is_copy(ws: TaskWorkspace) -> bool:
    """Copy mode (non-git original): the task directory owns a real `.git` DIRECTORY."""
    return os.path.isdir(os.path.join(ws.path, ".git")) and not os.path.islink(
        os.path.join(ws.path, ".git"))


def _check_ws(ws: TaskWorkspace) -> None:
    if not isinstance(ws, TaskWorkspace):
        raise IsolationError("not a TaskWorkspace")
    _check_task_id(ws.task_id)
    path, orig = pc.resolve(ws.path), pc.resolve(ws.original_repo)
    if os.path.basename(path) != ws.task_id or ws.branch != BRANCH_PREFIX + ws.task_id:
        raise IsolationError("task workspace does not match its task id: refused")
    if pc.is_within(path, orig) or pc.is_within(orig, path):
        raise IsolationError("task workspace overlaps the original repository: refused")


# ------------------------------------------------------------------ contract API
def _check_repo_approved(repo: str) -> None:
    """approved_repos.check translated to IsolationError (any failure of the check refuses)."""
    try:
        approved_repos.check(repo)
    except approved_repos.RepoRefused as exc:
        raise IsolationError(str(exc)) from None
    except Exception as exc:   # REVIEW-safety N2: any other failure of the check is a refusal too
        raise IsolationError(f"repo check failed: {type(exc).__name__}") from None


def prepare_task_worktree(repo_path: str, task_id: str, root: str) -> TaskWorkspace:
    """Create the isolated working copy for one task. Nothing is checked out, staged or changed in
    `repo_path`'s own working tree; refuses (IsolationError) rather than fall back."""
    _check_task_id(task_id)
    if not isinstance(repo_path, str) or not repo_path.strip() or "\x00" in repo_path:
        raise IsolationError("repo path must be a non-empty string")
    if not isinstance(root, str) or not root.strip():
        raise IsolationError("worktree root must be a non-empty string")
    repo = pc.resolve(repo_path)
    if not os.path.isdir(repo):
        raise IsolationError(f"task repo is not a directory: {repo_path!r} refused")
    root = pc.resolve(root)
    if pc.is_within(root, repo) or pc.is_within(repo, root):   # checked BEFORE anything is created
        raise IsolationError("worktree root and the task repo must not contain each other: refused")
    # Defence in depth (Decisions 39/45, REVIEW-wp03 finding 2): the always-deny list and the
    # approved-repo registry are checked again here, whatever intake decided earlier. FAIL CLOSED.
    _check_repo_approved(repo)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, task_id)
    if os.path.lexists(path):
        raise IsolationError(f"task workspace already exists: {task_id!r} refused")
    branch = BRANCH_PREFIX + task_id
    if _is_git_repo(repo):
        base = _git(["rev-parse", "--verify", "HEAD^{commit}"], repo).stdout.strip()
        _git(["worktree", "add", path, "-b", branch, base], repo)
    else:
        # a link or junction that points OUTSIDE the directory would put an outside location into
        # the task tree (diff capture and release would then walk it): refused, nothing is copied
        # Copy cap: counted in the same walk, BEFORE anything is copied. Above it: refused.
        files, size = 0, 0
        for cur, dirs, names in os.walk(repo):
            for n in dirs + names:
                p = os.path.join(cur, n)
                if _is_link(p) and not pc.is_within(pc.resolve(p), repo):
                    raise IsolationError("task directory contains a link pointing outside it: "
                                         f"{os.path.relpath(p, repo)!r} refused")
                if _absolute_link(p):
                    # JV-SEC-1060: an absolute link (or junction / reparse point) would still point
                    # into the ORIGINAL directory from the copy: refused, nothing is copied
                    raise IsolationError("task directory contains an absolute link or reparse "
                                         f"point: {os.path.relpath(p, repo)!r} refused (copy mode "
                                         "accepts only relative links)")
                if os.path.islink(p) and _relative_link_leaves_copy(repo, p, os.readlink(p)):
                    # JV-SEC-1060 (REVIEW-w3f1-w6br3 F-1): a relative link whose target climbs
                    # above the directory top (surplus `..`, clamped at the filesystem root) can
                    # resolve back into the ORIGINAL directory from the copy: refused
                    raise IsolationError("task directory contains a relative link that climbs "
                                         f"above it: {os.path.relpath(p, repo)!r} refused (copy "
                                         "mode accepts only links that stay inside it)")
            for n in names:
                files += 1
                try:
                    size += os.lstat(os.path.join(cur, n)).st_size
                except OSError:
                    raise IsolationError("task directory holds an entry that cannot be read: "
                                         "refused") from None
                if files > COPY_MAX_FILES or size > COPY_MAX_BYTES:
                    raise IsolationError(
                        f"task directory is not a git repository and is larger than the copy cap "
                        f"({COPY_MAX_FILES} files / {COPY_MAX_BYTES // (1024 * 1024)} MiB): "
                        "refused, nothing was copied (make it a git repository to use a worktree)")
        shutil.copytree(repo, path, symlinks=True)
        try:
            _git(["init", "-q"], path)
            _git(["symbolic-ref", "HEAD", "refs/heads/" + branch], path)
            _git(["add", "-A"], path)
            _git(["-c", "user.name=jarvis", "-c", "user.email=jarvis@localhost.invalid", "commit",
                  "-q", "--allow-empty", "-m", "jarvis baseline (copy of a non-git directory)"], path)
            base = _git(["rev-parse", "--verify", "HEAD^{commit}"], path).stdout.strip()
        except IsolationError:
            _rmtree(path)
            raise
    return TaskWorkspace(task_id=task_id, path=pc.resolve(path), branch=branch, base_commit=base,
                         original_repo=repo)


def capture_diff(ws: TaskWorkspace) -> dict:
    """Everything the task changed against its base commit (commits, uncommitted edits and new
    files; `.jarvis_runs` excluded) as `{"stat", "patch_path", "head"}` plus `branch` and
    `base_commit`. The patch is written to `<root>/_patches/<task_id>.patch` (outside the task
    directory, so it survives `release`). The task's own index is not touched (temporary index)."""
    _check_ws(ws)
    if not os.path.isdir(ws.path):
        raise IsolationError("task workspace is gone: no diff")
    if not _is_copy(ws):
        # the task can edit its own `.git` FILE: only trust it while it still points at the original
        mine = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], ws.path).stdout.strip()
        orig = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"],
                    ws.original_repo).stdout.strip()
        if not pc.same_path(pc.resolve(mine), pc.resolve(orig)):
            raise IsolationError("task worktree no longer belongs to the original repository: refused")
    head = _git(["rev-parse", "--verify", "HEAD^{commit}"], ws.path).stdout.strip()
    patches = os.path.join(os.path.dirname(ws.path), PATCH_DIR)
    os.makedirs(patches, exist_ok=True)
    tmp_index = os.path.join(patches, ws.task_id + ".index")
    env = {"GIT_INDEX_FILE": tmp_index}
    diff = ["diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-color"]
    try:
        if os.path.exists(tmp_index):
            os.remove(tmp_index)
        _git(["add", "-A", "--", ".", f":(exclude){RUNS_DIR}"], ws.path, env=env)
        stat_txt = _git(diff + ["--stat", ws.base_commit], ws.path, env=env).stdout
        patch = _git(diff + ["--binary", ws.base_commit], ws.path, env=env, text=False).stdout
    finally:
        for leftover in (tmp_index, tmp_index + ".lock"):
            with contextlib.suppress(OSError):
                os.remove(leftover)
    patch_path = os.path.join(patches, ws.task_id + ".patch")
    with open(patch_path, "wb") as f:
        f.write(patch or b"")
    return {"stat": stat_txt, "patch_path": patch_path, "head": head, "branch": ws.branch,
            "base_commit": ws.base_commit}


def release(ws: TaskWorkspace) -> None:
    """Remove the task directory. Worktree mode: the branch `jarvis/night/<task_id>` (and its
    commits) stay in the original repository's object store. Copy mode: there is no repository to
    keep a branch in, so the patch is captured first (a failure there leaves the copy in place)."""
    _check_ws(ws)
    if os.path.isdir(ws.path) and _is_copy(ws):
        capture_diff(ws)
        _rmtree(ws.path)
        return
    if _is_git_repo(ws.original_repo):
        _git(["worktree", "remove", "--force", ws.path], ws.original_repo, check=False)
    if os.path.lexists(ws.path):
        _rmtree(ws.path)
    if _is_git_repo(ws.original_repo):
        _git(["worktree", "prune"], ws.original_repo, check=False)
    if os.path.lexists(ws.path):
        raise IsolationError("task workspace could not be removed")


class _Bound:
    """Hashing budget for file sets of unknown size (untracked / ignored files such as build
    output; the info and hooks directories). Past the budget a file is recorded by size and mtime
    instead of content, and `truncated` is set."""

    def __init__(self) -> None:
        self.files, self.bytes, self.truncated = FP_MAX_FILES, FP_MAX_BYTES, False

    def digest(self, path: str) -> str:
        try:
            st = os.lstat(path)
        except OSError as exc:
            return f"<unreadable:{type(exc).__name__}>"
        if stat.S_ISLNK(st.st_mode):
            return _sha_file(path)
        if self.files <= 0 or st.st_size > self.bytes:
            self.truncated = True
            return f"<not hashed: size={st.st_size} mtime_ns={st.st_mtime_ns}>"
        self.files -= 1
        self.bytes -= st.st_size
        return _sha_file(path)


def _is_link(path: str) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _absolute_link(path: str) -> bool:
    r"""JV-SEC-1060 (copy mode): True for a junction, any other reparse point that is not a plain
    symlink, a symlink whose target cannot be read, and a symlink with an absolute target in
    POSIX or Windows form (/x, \x, C:x, C:\x, \\server\share, \\?\C:\x)."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if os.path.isjunction(path):
        return True
    if not stat.S_ISLNK(st.st_mode):
        return bool(getattr(st, "st_file_attributes", 0) & 0x400)   # other reparse point
    try:
        target = os.readlink(path)
    except (OSError, ValueError):
        return True
    return (target.startswith(("/", "\\")) or bool(_DRIVE_RE.match(target))
            or os.path.isabs(target))


def _relative_link_climbs(link_rel: str, target: str) -> bool:
    """JV-SEC-1060 (F-1), pure and lexical: True when `target`, taken from the directory of the
    link at `link_rel` (relative to the directory top) and normalised, leaves that top."""
    joined = os.path.normpath(os.path.join(os.path.dirname(link_rel), target))
    return (os.path.isabs(joined) or joined == os.pardir
            or joined.startswith(os.pardir + os.sep))


def _relative_link_leaves_copy(repo: str, link: str, target: str) -> bool:
    """JV-SEC-1060 (F-1), copy mode: True when the relative `target` of `link` climbs above `repo`
    lexically, or when its lexical normalisation and its real resolution disagree (a `..` taken
    after a linked directory climbs further in reality than on paper). Either: refused."""
    if _relative_link_climbs(os.path.relpath(link, repo), target):
        return True
    lexical = os.path.normpath(os.path.join(os.path.dirname(link), target))
    return not pc.same_path(pc.resolve(lexical), pc.resolve(link))


def _hash_tree(top: str, bound: _Bound) -> Dict[str, str]:
    """`{relative path: digest}` for a file (key "") or every file under a directory; {} if absent.
    Links and junctions are recorded, never followed."""
    if os.path.isjunction(top):
        return {"": "<junction>"}
    if os.path.islink(top) or os.path.isfile(top):
        return {"": bound.digest(top)}
    if not os.path.isdir(top):
        return {}
    out: Dict[str, str] = {}
    for cur, dirs, names in os.walk(top):
        dirs.sort()
        linked = [d for d in dirs if _is_link(os.path.join(cur, d))]
        for n in sorted(names) + linked:
            p = os.path.join(cur, n)
            out[os.path.relpath(p, top).replace("\\", "/")] = (
                "<junction>" if os.path.isjunction(p) else bound.digest(p))
    return out


def _untracked_and_ignored(status_z: str) -> List[str]:
    """Paths of the `??` and `!!` entries of `git status --porcelain=v1 -z`."""
    toks, out, i = status_z.split("\0"), [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if len(t) < 4:
            continue
        if t[0] in "RC" or t[1] in "RC":
            i += 1                      # a rename/copy entry carries a second path
        if t[:2] in ("??", "!!"):
            out.append(t[3:])
    return out


def original_fingerprint(repo_path: str) -> dict:
    """What must be byte-identical in the user's repository before and after a task (AC3): HEAD
    (commit and symbolic ref), the index file, every tracked file's content, the status listing
    plus the content of every untracked and ignored file (bounded: `not_fully_hashed`), the shared
    `config` / `config.worktree`, the `info/` directory (exclude, attributes), the hooks directory
    git would really use (`git rev-parse --git-path hooks`: honours core.hooksPath, linked worktrees
    and submodules) and every ref outside `jarvis/night/`.
    Read-only: git runs with GIT_OPTIONAL_LOCKS=0, so the index is not refreshed.
    NOT covered: the object store, `worktrees/` admin data, logs/ (a linked worktree legitimately
    writes those) and `~/.gitconfig`.
    For a directory that is not a git repository: the hash of every file in it."""
    repo = pc.resolve(repo_path)
    if not os.path.isdir(repo):
        raise IsolationError(f"not a directory: {repo_path!r}")
    fp: Dict[str, Any] = {"repo": repo, "git": _is_git_repo(repo)}
    if not fp["git"]:
        files = {}
        for cur, dirs, names in os.walk(repo):
            dirs.sort()
            for n in sorted(names):
                p = os.path.join(cur, n)
                files[os.path.relpath(p, repo).replace("\\", "/")] = _sha_file(p)
        fp["files"] = files
    else:
        ro = {"GIT_OPTIONAL_LOCKS": "0"}

        def g(*a: str) -> str:
            return _git(list(a), repo, env=ro, check=False).stdout

        def gp(name: str) -> str:
            # `--git-path` is right for a plain repo, a linked worktree and a submodule alike
            # (config / info / hooks live in the COMMON dir; `.git` may be a file), and for hooks it
            # honours the repository's own core.hooksPath (hence own_hooks_path=True).
            out = _git(["rev-parse", "--path-format=absolute", "--git-path", name], repo, env=ro,
                       own_hooks_path=True).stdout.strip()
            return pc.resolve(out, repo)

        fp["head"] = g("rev-parse", "--verify", "-q", "HEAD").strip()
        fp["head_ref"] = g("symbolic-ref", "-q", "HEAD").strip()
        fp["index"] = _sha_file(gp("index"))
        tracked = [n for n in g("ls-files", "-z").split("\0") if n]
        fp["files"] = {n: _sha_file(os.path.join(repo, n)) for n in tracked}
        # untracked AND ignored files, listed one by one (`--ignored=traditional` with
        # `--untracked-files=all`), then hashed (bounded, see _Bound)
        fp["status"] = g("status", "--porcelain=v1", "-z", "--untracked-files=all",
                         "--ignored=traditional")
        other = _Bound()
        fp["other_files"] = {}
        for rel in _untracked_and_ignored(fp["status"]):
            for sub, digest in _hash_tree(os.path.join(repo, rel), other).items():
                fp["other_files"][(rel.rstrip("/") + "/" + sub) if sub else rel] = digest
        meta = _Bound()
        fp["config"] = {n: _sha_file(gp(n)) for n in ("config", "config.worktree")}
        fp["info"] = _hash_tree(gp("info"), meta)
        hooks = gp("hooks")
        fp["hooks_path"] = hooks
        fp["hooks"] = _hash_tree(hooks, meta)
        # honest label: True means some files above were compared by size + mtime, not by content
        fp["not_fully_hashed"] = other.truncated or meta.truncated
        fp["refs"] = sorted(line for line in g("for-each-ref", "--format=%(refname) %(objectname)").splitlines()
                            if not line.startswith("refs/heads/" + BRANCH_PREFIX))
    fp["digest"] = hashlib.sha256(json.dumps(fp, sort_keys=True).encode("utf-8")).hexdigest()
    return fp


FP_UNAVAILABLE, FP_INCOMPLETE, FP_COMPLETE = "unavailable", "incomplete", "complete"


def fingerprint_evidence(repo_path: str) -> Dict[str, Any]:
    """JV-ARCH-615: a stable digest of `original_fingerprint` for the task evidence. Never raises
    except ScopeHalted (a HALT during the capture stops it). status: "complete" (every file
    content-hashed), "incomplete" (bounded: some files compared by size + mtime only) or
    "unavailable" (the capture failed; digest None)."""
    try:
        fp = original_fingerprint(repo_path)
    except ScopeHalted:
        raise
    except Exception as exc:   # noqa: BLE001 - recorded, never fatal for the task
        return {"status": FP_UNAVAILABLE, "digest": None,
                "detail": f"fingerprint not captured: {type(exc).__name__}"[:200]}
    return {"status": FP_INCOMPLETE if fp.get("not_fully_hashed") else FP_COMPLETE,
            "digest": fp["digest"]}


def compare_fingerprints(before: Optional[dict], after: Optional[dict]) -> Dict[str, Any]:
    """{"before", "after", "match": True | False | None, "verified": bool}. `match` is None when
    either digest is missing; `verified` only when both captures are complete and match."""
    b = before if isinstance(before, dict) else {"status": FP_UNAVAILABLE, "digest": None,
                                                 "detail": "no before-task fingerprint"}
    a = after if isinstance(after, dict) else {"status": FP_UNAVAILABLE, "digest": None,
                                               "detail": "no after-task fingerprint"}
    match = (b.get("digest") == a.get("digest")) if (b.get("digest") and a.get("digest")) else None
    return {"before": b, "after": a, "match": match,
            "verified": match is True and b.get("status") == a.get("status") == FP_COMPLETE}

# ------------------------------------------------------------------ active task scope
_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("jarvis_task_workspace", default=None)
_RESULTS: Dict[str, dict] = {}


def active_workspace() -> Optional[TaskWorkspace]:
    return _ACTIVE.get()


def active_task_root() -> Optional[str]:
    """The workspace-resolution hook (called from tools/_common.workspace_root): the active task's
    directory, or None when no task repo is in force (old behaviour: JARVIS_WORKSPACE).
    FAIL CLOSED: an active task whose directory is gone raises; it never falls back."""
    ws = _ACTIVE.get()
    if ws is None:
        return None
    if not os.path.isdir(ws.path):
        raise IsolationError("the task workspace is gone: refused")
    return ws.path


def _is_dot_git(component: str) -> bool:
    # `.git`, plus the Windows spellings that open the same entry (`.GIT`, `.git.`, `.git `,
    # `.git::$DATA`). Best-effort: an 8.3 short name of an entry that does not exist yet is not seen.
    return component.split(":", 1)[0].rstrip(" .").lower() == ".git"


def refuse_git_internal(full_path: str) -> None:
    """While a task repo is in force, a tool path with a `.git` component inside the task
    directory is refused (IsolationError): a tool must not read, create or rewrite the gitlink /
    git directory that decides WHICH repository git operates on. No task active: no-op.
    App-level, best-effort, NOT a boundary (tier-3 workspace code is not stopped by this)."""
    ws = _ACTIVE.get()
    if ws is None:
        return
    full = pc.resolve(full_path)
    if not pc.is_within(full, ws.path) or pc.same_path(full, ws.path):
        return
    rel = os.path.relpath(full, ws.path)
    if any(_is_dot_git(c) for c in re.split(r"[\\/]+", rel)):
        raise IsolationError("path inside a .git entry of the task workspace: refused")


def _common_dir(cwd: str, ceiling: str) -> str:
    out = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd,
               ceiling=ceiling).stdout.strip()
    return pc.resolve(out, cwd)


def check_task_git(verb: str, cwd: str) -> None:
    """Gate for a terminal git command while a task repo is in force (no task active: no-op).
    Raises IsolationError (the caller refuses the command) unless ALL of these hold:
      * `verb` is in TASK_GIT_VERBS (so `push`, and any verb allowlisted later, is refused until it
        is reviewed and added here: absence is not consent);
      * git, started in `cwd`, resolves to the task directory as its top level and to the expected
        common git dir (the original repository's for a linked worktree, the task directory's own
        `.git` in copy mode), so a `.git` gitlink planted in the tree cannot redirect the command;
      * for a ref-moving verb (`commit`): HEAD is the symbolic ref of the task's own branch
        `refs/heads/jarvis/night/<id>`, so no other ref (the user's branches) can move.
    Checked immediately before the command; a concurrent change in between is not excluded
    (best-effort, NOT a boundary)."""
    ws = _ACTIVE.get()
    if ws is None:
        return
    if verb not in TASK_GIT_VERBS:
        raise IsolationError(
            f"git {verb} is refused while a task repo is in force (a task works only on its own "
            f"branch {ws.branch}; allowed: {', '.join(sorted(TASK_GIT_VERBS))})")
    if not os.path.isdir(ws.path):
        raise IsolationError("the task workspace is gone: refused")
    top = pc.resolve(_git(["rev-parse", "--show-toplevel"], cwd, ceiling=ws.path).stdout.strip(), cwd)
    if not pc.same_path(top, pc.resolve(ws.path)):
        raise IsolationError("git would not operate on the task workspace from this directory: refused")
    expected = (pc.resolve(os.path.join(ws.path, ".git")) if _is_copy(ws)
                else _common_dir(ws.original_repo, ws.original_repo))
    if not pc.same_path(_common_dir(cwd, ws.path), expected):
        raise IsolationError("git would operate on a different repository than the task's: refused")
    if verb in _TASK_REF_MOVING:
        head = _git(["symbolic-ref", "-q", "HEAD"], cwd, ceiling=ws.path, check=False).stdout.strip()
        if head != "refs/heads/" + ws.branch:
            raise IsolationError(f"HEAD is not the task branch {ws.branch}: git {verb} refused")


def task_repo_of(context: Any) -> Optional[str]:
    """`context["task"]["repo"]` (WP-02 provides it), or None when no task repo is named.
    A repo value that is present but not a usable string raises (never treated as 'no repo')."""
    task = context.get("task") if isinstance(context, dict) else None
    if not isinstance(task, dict):
        return None
    repo = task.get("repo")
    if repo is None or repo == "":
        return None
    if not isinstance(repo, str) or not repo.strip():
        raise IsolationError("context task repo must be a path string: refused")
    return repo


def worktrees_root() -> str:
    data = os.environ.get("JARVIS_DATA")
    if not isinstance(data, str) or not data.strip():
        raise IsolationError("JARVIS_DATA is unset: no place for task worktrees: refused")
    return os.path.join(os.path.abspath(data), WORKTREES_DIR_NAME)


def _task_id_of(context: dict, fallback: str) -> str:
    # The ONE task key shared with procs, the budget and the sandbox (task_wiring.task_key):
    # context["task"]["id"] (or "task_id"), else the mission id. It must also be a valid
    # directory / branch name here; an unusable id is refused, never replaced.
    from jarvis_platform.task_wiring import TaskKeyError, task_key
    try:
        return _check_task_id(task_key(fallback, context))
    except TaskKeyError as exc:
        raise IsolationError(str(exc)) from None


def last_result(task_id: str) -> Optional[dict]:
    """The recorded end-of-task result (diff stat, patch path, head, branch) of a finished scope,
    from this process or from `<worktrees root>/_patches/<id>.json`.
    `task_id` is the id the caller knows (the queue task id). A re-queued task ran as `<id>-r2`,
    `<id>-r3`, ...: the NEWEST attempt is returned (its own `task_id` field names the attempt)."""
    try:
        _check_task_id(task_id)
        patches = os.path.join(worktrees_root(), PATCH_DIR)
    except IsolationError:
        return None
    for n in range(_MAX_ATTEMPTS, 0, -1):
        record = os.path.join(patches, (task_id if n == 1 else f"{task_id}-r{n}") + ".json")
        if os.path.normcase(record) in _RESULTS:
            return dict(_RESULTS[os.path.normcase(record)])
        try:
            with open(record, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            continue
    return None


_KEPT_NOTE = ("system halted: task directory kept for operator cleanup after HALT is cleared "
              "(git -C <original_repo> worktree remove --force <path>; git worktree prune)")


def _close_scope(ws: TaskWorkspace, halted: Optional[Callable[[], Any]] = None,
                 before: Optional[dict] = None) -> None:
    """End of task: capture the diff, record it, remove the directory. Never raises (the mission's
    outcome is already decided); if the diff cannot be captured the directory is KEPT.

    `halted` (Council COUNCIL-m1-safety-r1 S3): the mission engine's fail-closed HALT check. It is
    read before the capture, before the release and at every git launch (each launched git is
    registered with the process registry, so the halt watcher can stop it). When a HALT stops the
    capture the record says `captured: false`, `reason: "not captured: system halted"`,
    `released: false`; evidence captured before the HALT is kept and the record says the release
    was skipped / interrupted. In both cases the worktree is KEPT for the operator."""
    res: Dict[str, Any] = {"task_id": ws.task_id, "branch": ws.branch, "base_commit": ws.base_commit,
                           "original_repo": ws.original_repo, "path": ws.path, "released": False}

    def stopped() -> bool:
        return halted is not None and _halted_now(halted)

    def halted_record() -> None:
        res.update(captured=False, reason=SCOPE_HALTED_REASON, error=SCOPE_HALTED_REASON,
                   kept_for_operator=True, release_skipped=_KEPT_NOTE)

    # registry key of the close's git processes: its own (the task key's entry is not recreated
    # after the task's runtime closed); kill_all() at a HALT stops it like any other
    token = _CLEANUP.set((halted, f"{ws.task_id}.scope-close")) if halted is not None else None
    try:
        if stopped():
            halted_record()
        else:
            captured = False
            try:
                res.update(capture_diff(ws))
                res["captured"] = captured = True
            except Exception as exc:
                if isinstance(exc, ScopeHalted) or stopped():
                    halted_record()
                else:
                    res["error"] = (f"diff not captured, task directory kept: "
                                    f"{type(exc).__name__}: {exc}")[:300]
            if captured:
                if stopped():
                    res.update(kept_for_operator=True,
                               release_skipped="release skipped: " + _KEPT_NOTE)
                else:
                    try:
                        release(ws)
                        res["released"] = True
                    except Exception as exc:
                        if isinstance(exc, ScopeHalted) or stopped():
                            res.update(kept_for_operator=True,
                                       release_skipped="release interrupted: " + _KEPT_NOTE)
                        else:
                            res["release_error"] = f"{type(exc).__name__}: {exc}"[:300]
        # JV-ARCH-615: the user repository's after-task fingerprint, through the same guarded git
        # path (HALT is checked first and at every git launch); "before" came from task_scope
        if stopped():
            after = {"status": FP_UNAVAILABLE, "digest": None, "detail": SCOPE_HALTED_REASON}
        else:
            try:
                after = fingerprint_evidence(ws.original_repo)
            except ScopeHalted:
                after = {"status": FP_UNAVAILABLE, "digest": None, "detail": SCOPE_HALTED_REASON}
        res["fingerprint"] = compare_fingerprints(before, after)
    finally:
        if token is not None:
            _CLEANUP.reset(token)
    patches = os.path.join(os.path.dirname(ws.path), PATCH_DIR)
    # keyed on the record's path, so results under different worktree roots never mix
    _RESULTS[os.path.normcase(os.path.join(patches, ws.task_id + ".json"))] = res
    try:
        os.makedirs(patches, exist_ok=True)
        with open(os.path.join(patches, ws.task_id + ".json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    except OSError:
        pass


@contextlib.contextmanager
def task_scope(context: Any, mission_id: str = "",
               halted: Optional[Callable[[], Any]] = None) -> Iterator[Optional[TaskWorkspace]]:
    """Confine the calling context's tools to a fresh task worktree for the duration of the block
    when `context["task"]["repo"]` is set; otherwise a no-op (yields None, old behaviour).

    The task id is `context["task"]["id"]` (or `task_id`), else `mission_id`. If that id was used
    before (a re-queued task), `-r2`, `-r3`, ... is appended so an earlier attempt's branch is
    never reused or overwritten. Setup failures raise IsolationError BEFORE the block runs.
    `halted`: the caller's fail-closed HALT check, handed to the scope close (Council S3)."""
    repo = task_repo_of(context)
    if repo is None:
        yield None
        return
    if _ACTIVE.get() is not None:
        raise IsolationError("a task workspace is already active in this context: refused")
    base_id, root = _task_id_of(context, mission_id), worktrees_root()
    # JV-SEC-105: the approved-repo registry is checked BEFORE the first git call on the repo
    # (_branch_exists below); prepare_task_worktree keeps its own check.
    if not isinstance(repo, str) or "\x00" in repo:
        raise IsolationError("repo path must be a non-empty string")
    _check_repo_approved(pc.resolve(repo))
    before = fingerprint_evidence(repo)     # JV-ARCH-615: before anything is created
    ws = None
    for n in range(1, _MAX_ATTEMPTS + 1):
        tid = base_id if n == 1 else f"{base_id}-r{n}"
        if os.path.lexists(os.path.join(root, tid)) or _branch_exists(repo, BRANCH_PREFIX + tid):
            continue
        ws = prepare_task_worktree(repo, tid, root)
        break
    if ws is None:
        raise IsolationError(f"no free task workspace name for {base_id!r}: refused")
    token = _ACTIVE.set(ws)
    try:
        yield ws
    finally:
        _ACTIVE.reset(token)
        _close_scope(ws, halted, before=before)


def _branch_exists(repo_path: str, branch: str) -> bool:
    repo = pc.resolve(repo_path)
    if not os.path.isdir(repo) or not _is_git_repo(repo):
        return False
    return _git(["show-ref", "--verify", "-q", "refs/heads/" + branch], repo, check=False).returncode == 0
