"""Approved-repo registry and the always-deny list for task repositories.

Owner Decisions 39 and 45; REVIEW-wp02 F2 = REVIEW-wp03 finding 2 (roadmap D-H / WP-12 first slice).

A task may name a repository only when BOTH hold:

  1. the path is NOT on the always-deny list (below). The deny list wins over the registry: a
     listed path that is denied stays denied;
  2. the path is listed in the approved-repo registry. No registry, an empty registry or an
     unreadable registry approves NOTHING ("absence is not consent").

The registry has two sources (their union):
  * `JARVIS_APPROVED_REPOS`: absolute paths separated by os.pathsep (`:` on POSIX, `;` on
    Windows) in the daemon's environment (root-set `/etc/jarvis/jarvis.env` on the target host);
  * `<JARVIS_DATA>/approved_repos.json`: `{"repos": ["/abs/path", ...]}`; maintained with
    `python -m jarvis_platform.workspace.approved_repos add|remove <path>` (each change is
    audited first: no audit row, no write).
An entry approves exactly that directory (compared after realpath), not its parents or children.

Always denied, even if listed (`deny_reason`):
  * a path that is, lies inside, or contains: JARVIS_APP, the directory of the running JARVIS
    code, JARVIS_HOME, JARVIS_DATA, `/etc/jarvis`, the directory of the HALT file, and the
    directories of an explicitly configured safety / autonomy / audit database;
  * a filesystem root (`/`, a drive root, a share root);
  * a user home root: the daemon user's home (or anything containing it), `/root`, the home
    containers `/home`, `/Users`, `<drive>:\\Users`, and each directory directly inside one.
Containment is `security.path_containment` (realpath + whole-component comparison).

Checked three times (defence in depth): CLI `submit`, `POST /api/tasks` (both audited through
`jarvis_platform.daemon.intake`) and again in `isolation.prepare_task_worktree` just before any
worktree or copy is made.

HONEST LABEL: app-level policy, best-effort, NOT an OS boundary. The data file lives in
JARVIS_DATA, which the daemon user can write, so it is not protected from the daemon itself (or
from model-written code that escapes the best-effort containment); the environment variable is the
stronger source when the environment file is root-owned. The deny list is in code and does not
depend on either source. The check is made at submit time and again at start time; a directory
swapped in between is caught only by the second check.
"""
from __future__ import annotations

import json
import os
import stat
import sys
from typing import Any, List, Mapping, Optional, Tuple

from security import path_containment as pc

ENV_VAR = "JARVIS_APPROVED_REPOS"
REGISTRY_FILE = "approved_repos.json"
MAX_REGISTRY_BYTES = 1024 * 1024
MAX_ENTRIES = 2000
DEFAULT_HOME = "/srv/jarvis"            # same defaults as core.bootstrap.Runtime
ETC_DIR = "/etc/jarvis"
DEFAULT_HALT_FILE = "/etc/jarvis/HALT"
_STATE_DB_VARS = ("JARVIS_SAFETY_DB", "JARVIS_AUTONOMY_DB", "JARVIS_AUDIT_DB")
_HOME_CONTAINERS = ("/home", "/Users")

DENIED, NOT_APPROVED, INVALID = "denied", "not_approved", "invalid"


class RepoRefused(Exception):
    """The path may not be used as a task repository. `code` is DENIED (always-deny list),
    NOT_APPROVED (not in the registry) or INVALID (not a usable directory path)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def _val(e: Mapping[str, str], key: str) -> Optional[str]:
    v = e.get(key)
    return v if isinstance(v, str) and v.strip() and "\x00" not in v else None


def _real(path: str) -> str:
    return pc.resolve(os.path.abspath(path))


def _code_dir() -> str:
    """The directory the running JARVIS code was loaded from (the parent of `jarvis_platform`)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def data_dir(env: Optional[Mapping[str, str]] = None) -> str:
    e = _env(env)
    return _val(e, "JARVIS_DATA") or os.path.join(_val(e, "JARVIS_HOME") or DEFAULT_HOME, "data")


def protected_locations(env: Optional[Mapping[str, str]] = None) -> List[Tuple[str, str]]:
    """(label, resolved path) of every tree a task repository may not be, be inside, or contain."""
    e = _env(env)
    home = _val(e, "JARVIS_HOME") or DEFAULT_HOME
    out = [("JARVIS_APP", _val(e, "JARVIS_APP") or os.path.join(home, "app")),
           ("the running JARVIS code", _code_dir()),
           ("JARVIS_HOME", home),
           ("JARVIS_DATA", data_dir(e)),
           ("the JARVIS configuration directory", ETC_DIR),
           ("the HALT file's directory",
            os.path.dirname(os.path.abspath(_val(e, "JARVIS_HALT_FILE") or DEFAULT_HALT_FILE)))]
    for var in _STATE_DB_VARS:
        v = _val(e, var)
        if v:
            out.append((f"the directory of {var}", os.path.dirname(os.path.abspath(v))))
    state = _val(e, "JARVIS_STATE")     # F-093 R1: the protected runtime state directory
    if state:
        out.append(("JARVIS_STATE", os.path.abspath(state)))
    return [(label, _real(p)) for label, p in out]


def _homes(e: Mapping[str, str]) -> List[str]:
    cands = [os.path.expanduser("~"), _val(e, "HOME"), _val(e, "USERPROFILE")]
    out: List[str] = []
    for c in cands:
        if isinstance(c, str) and os.path.isabs(c):
            r = _real(c)
            if not any(pc.same_path(r, x) for x in out):
                out.append(r)
    return out


def _home_containers(repo: str) -> List[str]:
    out = [_real(c) for c in _HOME_CONTAINERS]
    drive = os.path.splitdrive(pc.strip_extended_prefix(repo))[0]
    if drive and os.name == "nt":
        out.append(_real(drive + "\\Users"))
    return out


def deny_reason(repo_path: str, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Why `repo_path` can never be a task repository, or None. Independent of the registry."""
    e = _env(env)
    repo = _real(repo_path)
    if os.path.dirname(repo) == repo:
        return "it is a filesystem root"
    for label, p in protected_locations(e):
        if pc.same_path(repo, p):
            return f"it is {label} ({p})"
        if pc.is_within(repo, p):
            return f"it lies inside {label} ({p})"
        if pc.is_within(p, repo):
            return f"it contains {label} ({p})"
    for h in _homes(e):
        if pc.is_within(h, repo):
            return ("it is a user home directory" if pc.same_path(h, repo)
                    else "it contains a user home directory")
    if pc.same_path(repo, _real("/root")):
        return "it is a user home directory"
    for c in _home_containers(repo):
        if pc.same_path(repo, c):
            return "it is the directory that holds user home directories"
        if pc.same_path(os.path.dirname(repo), c):
            return "it is a user home directory"
    return None


def registry_path(env: Optional[Mapping[str, str]] = None) -> str:
    return os.path.join(_real(data_dir(env)), REGISTRY_FILE)


def _read_file(path: str) -> Tuple[List[str], List[str]]:
    """(entries, problems) of the data file. FAIL CLOSED: a file that is a link, not a regular
    file, too large or not the expected JSON contributes NO entries."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"registry file not readable ({type(exc).__name__})"]
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400 \
            or not stat.S_ISREG(st.st_mode):
        return [], ["registry file is a link or not a regular file: ignored"]
    if st.st_size > MAX_REGISTRY_BYTES:
        return [], ["registry file is too large: ignored"]
    try:
        with open(path, "rb") as f:
            doc = json.loads(f.read(MAX_REGISTRY_BYTES + 1).decode("utf-8"))
    except (OSError, ValueError) as exc:
        return [], [f"registry file is not valid JSON ({type(exc).__name__}): ignored"]
    repos = doc.get("repos") if isinstance(doc, dict) else None
    if not isinstance(repos, list) or not all(isinstance(r, str) for r in repos) \
            or len(repos) > MAX_ENTRIES:
        return [], ['registry file must be {"repos": [<absolute path>, ...]}: ignored']
    return list(repos), []


def approved_entries(env: Optional[Mapping[str, str]] = None) -> Tuple[List[Tuple[str, str]], List[str]]:
    """([(resolved path, source)], problems). Entries that are not absolute paths are dropped
    (a relative entry would depend on the reader's working directory)."""
    e = _env(env)
    raw: List[Tuple[str, str]] = []
    for part in (e.get(ENV_VAR) or "").split(os.pathsep):
        if part.strip():
            raw.append((part.strip(), "env"))
    from_file, problems = _read_file(registry_path(e))
    raw += [(r, "file") for r in from_file]
    out: List[Tuple[str, str]] = []
    for value, source in raw[:MAX_ENTRIES]:
        if "\x00" in value or not os.path.isabs(value):
            problems.append(f"{source} entry is not an absolute path: ignored")
            continue
        out.append((_real(value), source))
    return out, problems


def check(repo_path: Any, env: Optional[Mapping[str, str]] = None) -> str:
    """The resolved repository path when it may be used for a task; raises RepoRefused otherwise.
    Order: usable directory, then the always-deny list, then the registry."""
    if not isinstance(repo_path, str) or not repo_path.strip() or "\x00" in repo_path:
        raise RepoRefused(INVALID, "repo refused: the repo path must be a non-empty string")
    repo = _real(repo_path)
    if not os.path.isdir(repo):
        raise RepoRefused(INVALID, f"repo refused: {repo_path[:300]!r} is not an existing directory")
    why = deny_reason(repo, env)
    if why is not None:
        raise RepoRefused(DENIED, (
            f"repo refused: {repo[:300]} can never be a task repository: {why}. JARVIS's own code, "
            "data and control directories, filesystem roots and home directories are always "
            "denied, even when listed in the approved-repo registry."))
    entries, problems = approved_entries(env)
    if any(pc.same_path(repo, p) for p, _src in entries):
        return repo
    note = f" (registry problem: {'; '.join(problems)[:200]})" if problems else ""
    raise RepoRefused(NOT_APPROVED, (
        f"repo refused: {repo[:300]} is not in the approved-repo registry{note}. An operator "
        f"approves a repository by adding its absolute path to {ENV_VAR} in the daemon's "
        f"environment or to {REGISTRY_FILE} in the data directory "
        "(python -m jarvis_platform.workspace.approved_repos add <path>). Absence is not consent."))


def refusal(repo_path: Any, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The refusal message for `repo_path`, or None when it is approved."""
    try:
        check(repo_path, env)
    except RepoRefused as exc:
        return str(exc)
    return None


# ----------------------------------------------------------------- operator CLI (no new verb)
USAGE = ("usage: python -m jarvis_platform.workspace.approved_repos list\n"
         "       python -m jarvis_platform.workspace.approved_repos check <path>\n"
         "       python -m jarvis_platform.workspace.approved_repos add <path>\n"
         "       python -m jarvis_platform.workspace.approved_repos remove <path>")
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_USAGE = 0, 1, 2, 64


def _write_file(path: str, repos: List[str]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"repos": repos}, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def _change(verb: str, target: str) -> int:
    """add / remove one entry of the data file. Audited BEFORE the file changes."""
    from jarvis_platform.daemon import intake
    path = registry_path()
    if not os.path.isdir(os.path.dirname(path)):
        print(f"failed: data directory not found: {os.path.dirname(path)} (set JARVIS_DATA)")
        return EXIT_FAILED
    current, problems = _read_file(path)
    if problems:
        print(f"failed: {'; '.join(problems)}: fix or remove {path} first; nothing was changed")
        return EXIT_FAILED
    if not os.path.isabs(target):
        print("refused: give an absolute path")
        return EXIT_USAGE
    repo = _real(target)
    if verb == "add":
        if not os.path.isdir(repo):
            print(f"refused: {target!r} is not an existing directory")
            return EXIT_REFUSED
        why = deny_reason(repo)
        if why is not None:
            print(f"refused: {repo} can never be a task repository: {why}")
            return EXIT_REFUSED
        if any(os.path.isabs(c) and pc.same_path(_real(c), repo) for c in current):
            print(f"already approved: {repo}")
            return EXIT_OK
        new = current + [repo]
    else:
        new = [c for c in current if not (os.path.isabs(c) and pc.same_path(_real(c), repo))]
        if len(new) == len(current):
            print(f"not in the registry file: {repo}")
            return EXIT_FAILED
    try:
        audit = intake._open_audit(intake.data_dir())
    except Exception as exc:
        print(f"failed: audit log not available ({type(exc).__name__}): nothing was changed")
        return EXIT_FAILED
    if not intake.audit_task(audit, intake.cli_actor(), "allow", f"approved_repos.{verb}: {repo[:300]}"):
        print("failed: audit log not writable: nothing was changed")
        return EXIT_FAILED
    try:
        _write_file(path, new)
    except OSError as exc:
        print(f"failed: registry file not written ({type(exc).__name__})")
        return EXIT_FAILED
    print(f"{'approved' if verb == 'add' else 'removed'}: {repo}")
    return EXIT_OK


def main(argv: List[str]) -> int:
    if not argv:
        print(USAGE)
        return EXIT_USAGE
    cmd, args = argv[0], list(argv[1:])
    if cmd == "list" and not args:
        entries, problems = approved_entries()
        for p, source in entries:
            why = deny_reason(p)
            print(f"{source}\t{p}" + (f"\tALWAYS DENIED: {why}" if why else ""))
        if not entries:
            print("no approved repositories (every task repo is refused)")
        for prob in problems:
            print(f"problem: {prob}")
        return EXIT_OK
    if cmd == "check" and len(args) == 1:
        msg = refusal(args[0])
        print(msg if msg else f"approved: {_real(args[0])}")
        return EXIT_REFUSED if msg else EXIT_OK
    if cmd in ("add", "remove") and len(args) == 1:
        return _change(cmd, args[0])
    print(USAGE)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
