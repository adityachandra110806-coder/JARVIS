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
  * a JSON file `{"repos": ["/abs/path", ...]}`:
      - POSIX (Council COUNCIL-m1-safety-r1 S4): `/etc/jarvis/approved_repos.json`, accepted
        only as a regular file, root:root, mode 0644, one link, reached through root-owned
        directories that the daemon cannot write or replace (no world / non-root-group / daemon
        group write, no extended ACL, access(2) says not writable). It is opened with O_NOFOLLOW
        and the OPENED file is validated before it is read. Missing, unsafe or invalid = zero
        approvals (unsafe / invalid is reported). Updates are operator-only (root edits the
        file); the `add` / `remove` helper refuses on POSIX. A `<JARVIS_DATA>/approved_repos.json`
        is ignored on POSIX (reported);
      - Windows (development, ADVISORY): `<JARVIS_DATA>/approved_repos.json`, maintained with
        `python -m jarvis_platform.workspace.approved_repos add|remove <path>` (each change is
        audited first: no audit row, no write). The daemon user can write it.
An entry approves exactly that directory (compared after realpath), not its parents or children.
`python -m jarvis_platform.workspace.approved_repos check <path>` prints `approved: <path>` and
exits 0 when approved, else prints the reason and exits 2.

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

HONEST LABEL: app-level policy, best-effort, NOT an OS boundary. On POSIX both sources are
root-controlled (the env file and /etc/jarvis/approved_repos.json), so the daemon cannot approve
a repository for itself; on Windows the data file is daemon-writable (ADVISORY). The deny list is in code and does not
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


POSIX = os.name != "nt"
WINDOWS_LABEL = ("ADVISORY (Windows development): the registry file lives in the data directory, "
                 "which the daemon user can write")


def data_registry_path(env: Optional[Mapping[str, str]] = None) -> str:
    """`<JARVIS_DATA>/approved_repos.json`: the registry file on Windows (development, ADVISORY).
    On POSIX it is NOT read (daemon-writable): a file there is reported and ignored."""
    return os.path.join(_real(data_dir(env)), REGISTRY_FILE)


def registry_path(env: Optional[Mapping[str, str]] = None) -> str:
    """The registry FILE in force: POSIX `/etc/jarvis/approved_repos.json` (root-controlled,
    Council COUNCIL-m1-safety-r1 S4); Windows `<JARVIS_DATA>/approved_repos.json` (ADVISORY)."""
    if POSIX:
        return os.path.join(ETC_DIR, REGISTRY_FILE)
    return data_registry_path(env)


def registry_label() -> str:
    if POSIX:
        return (f"root-controlled file {os.path.join(ETC_DIR, REGISTRY_FILE)} (root:root 0644, "
                "root-owned directories) + JARVIS_APPROVED_REPOS")
    return WINDOWS_LABEL


# ---- POSIX trust check of the registry file (Council S4) ----
_ACL_XATTRS = ("system.posix_acl_access", "system.posix_acl_default")


def _daemon_gids() -> set:
    gids = set()
    for f in (getattr(os, "getgroups", None), ):
        try:
            gids.update(f() if f else ())
        except OSError:
            pass
    for f in (getattr(os, "getegid", None), getattr(os, "getgid", None)):
        try:
            if f:
                gids.add(f())
        except OSError:
            pass
    return gids


def _writable_by_daemon(path: str) -> bool:
    """access(2) honours supplementary groups and ACLs. Skipped for root (root can write anything;
    a daemon running as root defeats every file control anyway)."""
    geteuid = getattr(os, "geteuid", None)
    if geteuid is not None and geteuid() == 0:
        return False
    return os.access(path, os.W_OK)


def _has_acl(path: str) -> Optional[bool]:
    """True: an extended POSIX ACL is present. None: cannot tell (treated as unsafe)."""
    lx = getattr(os, "listxattr", None)
    if lx is None:
        return None
    try:
        names = lx(path, follow_symlinks=False)
    except OSError as exc:
        import errno
        if exc.errno in (errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)):
            return False                     # no xattr support on this filesystem: no ACLs
        return None
    return any(n in _ACL_XATTRS for n in names)


def _unsafe_node(path: str, st: os.stat_result, kind: str, trusted_uid: int, trusted_gid: int,
                 gids: set) -> Optional[str]:
    if st.st_uid != trusted_uid:
        return f"{kind} {path} is not owned by root"
    if st.st_mode & 0o002:
        return f"{kind} {path} is world-writable"
    if st.st_mode & 0o020 and (st.st_gid != trusted_gid or st.st_gid in gids):
        return f"{kind} {path} is group-writable by a group other than root or by a daemon group"
    acl = _has_acl(path)
    if acl is not False:
        return f"{kind} {path} " + ("has an extended ACL" if acl else "ACLs cannot be checked")
    if _writable_by_daemon(path):
        return f"{kind} {path} is writable by the daemon user"
    return None


def trusted_file_problem(path: str, *, trusted_uid: int = 0, trusted_gid: int = 0,
                         stop_at: Optional[str] = None) -> Optional[str]:
    """POSIX: why `path` is NOT a trusted root-controlled registry file, or None when it is.
    Required: a regular file (not a link), root:root, mode exactly 0644, one link; every directory
    from `/` down to it root-owned, a real directory (not a link), not world-writable, not
    writable through a non-root or daemon group, no extended ACL, and not writable by the daemon
    user (access(2): supplementary groups and ACLs). `stop_at` (tests only) ends the directory walk
    below that directory. Missing file -> "missing"."""
    gids = _daemon_gids()
    path = os.path.abspath(path)
    parts, cur = [], os.path.dirname(path)
    while True:
        parts.append(cur)
        if stop_at is not None and os.path.normcase(cur) == os.path.normcase(os.path.abspath(stop_at)):
            break
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    for d in reversed(parts):
        try:
            st = os.lstat(d)
        except OSError as exc:
            return f"directory {d} cannot be inspected ({type(exc).__name__})"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return f"directory {d} is a link or not a directory"
        bad = _unsafe_node(d, st, "directory", trusted_uid, trusted_gid, gids)
        if bad:
            return bad
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "missing"
    except OSError as exc:
        return f"file cannot be inspected ({type(exc).__name__})"
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return "the file is a link or not a regular file"
    if st.st_gid != trusted_gid:
        return "the file's group is not root"
    if stat.S_IMODE(st.st_mode) != 0o644:
        return f"the file's mode is {stat.S_IMODE(st.st_mode):04o}, not 0644"
    if st.st_nlink != 1:
        return "the file has more than one hard link"
    return _unsafe_node(path, st, "file", trusted_uid, trusted_gid, gids)


def _read_trusted_posix(path: str, **trust: Any) -> Tuple[List[str], List[str]]:
    """POSIX registry file: path checks, then open with O_NOFOLLOW and validate the OPENED file
    (same inode, root:root, 0644, regular) before reading. Unsafe / invalid = zero entries,
    reported; missing = zero entries, silent."""
    why = trusted_file_problem(path, **trust)
    if why == "missing":
        return [], []
    if why is not None:
        return [], [f"registry file {path} is unsafe ({why}): ignored, it approves nothing"]
    try:
        before = os.lstat(path)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        return [], [f"registry file {path} not readable ({type(exc).__name__}): ignored"]
    try:
        st = os.fstat(fd)
        if (st.st_dev, st.st_ino) != (before.st_dev, before.st_ino) or not stat.S_ISREG(st.st_mode) \
                or st.st_uid != trust.get("trusted_uid", 0) or st.st_gid != trust.get("trusted_gid", 0) \
                or stat.S_IMODE(st.st_mode) != 0o644 or st.st_nlink != 1:
            return [], [f"registry file {path} changed or is unsafe when opened: ignored"]
        if st.st_size > MAX_REGISTRY_BYTES:
            return [], ["registry file is too large: ignored"]
        with os.fdopen(fd, "rb") as f:
            fd = -1
            raw = f.read(MAX_REGISTRY_BYTES + 1)
    except OSError as exc:
        return [], [f"registry file {path} not readable ({type(exc).__name__}): ignored"]
    finally:
        if fd >= 0:
            os.close(fd)
    return _parse(raw)


def _parse(raw: bytes) -> Tuple[List[str], List[str]]:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        return [], [f"registry file is not valid JSON ({type(exc).__name__}): ignored"]
    repos = doc.get("repos") if isinstance(doc, dict) else None
    if not isinstance(repos, list) or not all(isinstance(r, str) for r in repos) \
            or len(repos) > MAX_ENTRIES:
        return [], ['registry file must be {"repos": [<absolute path>, ...]}: ignored']
    return list(repos), []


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
    if POSIX:
        from_file, problems = _read_trusted_posix(registry_path(e))
        stale = data_registry_path(e)
        if os.path.lexists(stale):
            problems.append(f"{stale} is ignored on POSIX (the daemon can write it); approvals "
                            f"belong in {registry_path(e)} or {ENV_VAR}")
    else:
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
        "root-managed environment or to " + (
            f"the root-owned file {registry_path(env)} (root:root 0644)" if POSIX else
            f"{REGISTRY_FILE} in the data directory (python -m "
            "jarvis_platform.workspace.approved_repos add <path>; Windows development, ADVISORY)")
        + ". Absence is not consent."))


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
    """add / remove one entry of the data file. Audited BEFORE the file changes.
    Windows development only (ADVISORY). On POSIX the registry file is operator-only
    (Council S4): this helper refuses and changes nothing."""
    if POSIX:
        print(f"refused: on POSIX the approved-repo registry is operator-only. As root, edit "
              f"{registry_path()} (a regular file, root:root, mode 0644, in root-owned "
              f'directories; {{"repos": ["/abs/path", ...]}}) or set {ENV_VAR} in the '
              "root-owned environment file. The daemon user cannot change approvals; nothing "
              "was changed")
        return EXIT_REFUSED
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
        print(f"registry: {registry_label()}")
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
