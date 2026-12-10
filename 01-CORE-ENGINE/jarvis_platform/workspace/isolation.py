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
  * Hardened git (`hardened_git_args` / `hardened_git_env`) switches off the repository-configured
    programs named in AUD-1211-029 (hooks, fsmonitor, pager, editor). Other config-driven programs
    (clean/smudge filters, diff.external/textconv outside this module's own calls, gpg.program,
    credential helpers, core.sshCommand) are NOT covered here; they remain a named gap for the
    container sandbox (WP-04).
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
from typing import Any, Dict, Iterator, List, Optional

from security import path_containment as pc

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


_BASE_CONFIG = ("-c", "core.fsmonitor=",
                "-c", "core.pager=cat",
                "-c", "core.editor=true",   # `git commit` without -m must not start a configured editor
                "-c", "protocol.file.allow=user")


def hardened_git_args() -> List[str]:
    """Global git options placed right after `git` on every invocation (command-line config wins
    over repository, global and system config)."""
    hooks = _empty_hooks_dir().replace("\\", "/")
    return ["-c", f"core.hooksPath={hooks}"] + list(_BASE_CONFIG)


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


def _git(args: List[str], cwd: str, *, ceiling: Optional[str] = None,
         env: Optional[Dict[str, str]] = None, check: bool = True,
         text: bool = True, own_hooks_path: bool = False) -> subprocess.CompletedProcess:
    """own_hooks_path=True drops ONLY the core.hooksPath override, for the one read-only query that
    must see the repository's own setting (`rev-parse --git-path hooks`); rev-parse runs no hook."""
    full_env = {k: os.environ[k] for k in _ENV_KEEP if os.environ.get(k)}
    full_env.update(hardened_git_env(ceiling or cwd))
    full_env.update(env or {})
    kw: Dict[str, Any] = dict(cwd=cwd, env=full_env, capture_output=True, timeout=GIT_TIMEOUT,
                              shell=False)
    if text:
        kw.update(text=True, encoding="utf-8", errors="replace")
    try:
        hard = list(_BASE_CONFIG) if own_hooks_path else hardened_git_args()
        p = subprocess.run(["git"] + hard + list(args), **kw)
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
        for cur, dirs, names in os.walk(repo):
            for n in dirs + names:
                p = os.path.join(cur, n)
                if _is_link(p) and not pc.is_within(pc.resolve(p), repo):
                    raise IsolationError("task directory contains a link pointing outside it: "
                                         f"{os.path.relpath(p, repo)!r} refused")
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


def _close_scope(ws: TaskWorkspace) -> None:
    """End of task: capture the diff, record it, remove the directory. Never raises (the mission's
    outcome is already decided); if the diff cannot be captured the directory is KEPT."""
    res: Dict[str, Any] = {"task_id": ws.task_id, "branch": ws.branch, "base_commit": ws.base_commit,
                           "original_repo": ws.original_repo, "path": ws.path, "released": False}
    try:
        res.update(capture_diff(ws))
        try:
            release(ws)
            res["released"] = True
        except Exception as exc:
            res["release_error"] = f"{type(exc).__name__}: {exc}"[:300]
    except Exception as exc:
        res["error"] = f"diff not captured, task directory kept: {type(exc).__name__}: {exc}"[:300]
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
def task_scope(context: Any, mission_id: str = "") -> Iterator[Optional[TaskWorkspace]]:
    """Confine the calling context's tools to a fresh task worktree for the duration of the block
    when `context["task"]["repo"]` is set; otherwise a no-op (yields None, old behaviour).

    The task id is `context["task"]["id"]` (or `task_id`), else `mission_id`. If that id was used
    before (a re-queued task), `-r2`, `-r3`, ... is appended so an earlier attempt's branch is
    never reused or overwritten. Setup failures raise IsolationError BEFORE the block runs."""
    repo = task_repo_of(context)
    if repo is None:
        yield None
        return
    if _ACTIVE.get() is not None:
        raise IsolationError("a task workspace is already active in this context: refused")
    base_id, root = _task_id_of(context, mission_id), worktrees_root()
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
        _close_scope(ws)


def _branch_exists(repo_path: str, branch: str) -> bool:
    repo = pc.resolve(repo_path)
    if not os.path.isdir(repo) or not _is_git_repo(repo):
        return False
    return _git(["show-ref", "--verify", "-q", "refs/heads/" + branch], repo, check=False).returncode == 0
