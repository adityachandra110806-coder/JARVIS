"""safe_fs: the only file-system access of the step-wise repo tools (JV-ARCH-601, wave W4).

Ruling COUNCIL-fix1215-w4 items 3 and 4; design DESIGN-ARCH-601-r2 sections 2.4, 2.5 and 3.4.

What is here:
  * `normalise` / `name_problem`: the path rules, applied before any I/O, and the entry-name
    sanitiser (the same rules, applied to every name a listing would emit).
  * `walk`: the in-process pruned directory walk.
  * `Target`: one final name under a pinned parent directory: no-follow read, and (item 4)
    no-replace creation and same-inode atomic replacement.

POSIX (the target): the worktree root is opened once with O_DIRECTORY|O_NOFOLLOW; every descent is
`os.open(name, O_DIRECTORY|O_NOFOLLOW, dir_fd=parent)`; a listing is `os.scandir(fd)` on that pinned
descriptor (never path-based); the final open is O_NOFOLLOW|O_NONBLOCK and must be a regular file
with exactly one link. A symlink at any component is a refusal.

Windows (development only): BEST-EFFORT, not equivalent. Each component is checked with `lstat` and
a reparse point (junction, symlink) is refused; after the open the `fstat` identity is compared with
the final `lstat`. A race between the check and the open remains. `FS_LABEL` says which one ran.

Nothing here starts a process, runs git, or parses or imports repository content.
"""
from __future__ import annotations

import errno
import os
import re
import stat
import unicodedata
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

IS_POSIX = os.name == "posix"
FS_LABEL = "no-follow pinned descriptors (POSIX)" if IS_POSIX else "best-effort (Windows)"

MAX_PATH_CHARS = 1024
MAX_COMPONENT_BYTES = 255
MAX_DEPTH = 32
PRUNED_DIRS: FrozenSet[str] = frozenset({
    ".git", ".jarvis_runs", "_patches", "node_modules", ".venv", "venv", "__pycache__", ".tox",
    "dist", "build"})
SKIP_KINDS = ("symlink", "special", "denied", "pruned")

_REPARSE_POINT = 0x400
_SHORT_NAME = re.compile(r"~\d")
_WIN_DEVICE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9]|conin\$|conout\$)(\..*)?$", re.I)
_SECRET_PREFIXES = (".env", "id_rsa", "id_ed25519", "id_dsa", "id_ecdsa", "credentials", "secrets.")
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
_SECRET_EXACT = frozenset({".npmrc", ".pypirc", ".netrc"})

_O_DIR = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
          | getattr(os, "O_CLOEXEC", 0))
_O_READ = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
           | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))


class FsRefused(Exception):
    """A path or file-system object was refused. `code` is a short, fixed reason code: it never
    contains the offending name, so it is safe to persist and to show to a model."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ------------------------------------------------------------------ path rules
def name_problem(name: Any) -> str:
    """'' when `name` is an acceptable single path component, else a reason code."""
    if not isinstance(name, str) or not name:
        return "empty_component"
    if name in (".", ".."):
        return "dot_component"
    for ch in name:
        if ch in "/\\":
            return "separator"
        if ch == ":":
            return "colon"
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Zl", "Zp"):
            return "control_character"
        if cat == "Cf":
            return "format_character"
        if cat == "Cs":
            return "surrogate"
    try:
        raw = name.encode("utf-8")
    except UnicodeError:
        return "undecodable"
    if len(raw) > MAX_COMPONENT_BYTES:
        return "component_too_long"
    from jarvis_platform.workspace.isolation import _is_dot_git
    if _is_dot_git(name):
        return "git_internal"
    if _SHORT_NAME.search(name):
        return "short_name"
    if name != name.rstrip(" ."):
        return "trailing_dot_or_space"
    if _WIN_DEVICE.match(name):
        return "device_name"
    return ""


def normalise(path: Any, *, allow_root: bool = False) -> Tuple[str, ...]:
    """The components of a relative, '/'-separated path, or FsRefused('path_rule:<code>').
    `allow_root`: None or '' means the root itself (returns ())."""
    if allow_root and (path is None or path == ""):
        return ()
    if not isinstance(path, str) or not path:
        raise FsRefused("path_rule:empty")
    if len(path) > MAX_PATH_CHARS:
        raise FsRefused("path_rule:path_too_long")
    if path.startswith("/"):
        raise FsRefused("path_rule:absolute")
    comps = tuple(path.split("/"))
    for c in comps:
        bad = name_problem(c)
        if bad:
            raise FsRefused("path_rule:" + bad)
    if len(comps) > MAX_DEPTH:
        raise FsRefused("path_rule:too_deep")
    return comps


def is_secret_name(name: str) -> bool:
    """Secret-shaped file names: refused for read and never listed."""
    low = name.lower()
    return (low in _SECRET_EXACT or low.startswith(_SECRET_PREFIXES)
            or low.endswith(_SECRET_SUFFIXES))


# ------------------------------------------------------------------ pinned directories
def _is_reparse(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


def _classify(exc: OSError, dir_fd: Optional[int], name: str) -> FsRefused:
    e = exc.errno
    if e == errno.ENOENT:
        return FsRefused("absent")
    if e in (errno.ELOOP, errno.EMLINK):
        return FsRefused("symlink")
    if e == errno.ENOTDIR:
        # O_DIRECTORY|O_NOFOLLOW on a symlink may answer ENOTDIR: say which it was
        try:
            st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                return FsRefused("symlink")
        except (OSError, TypeError, NotImplementedError):
            pass
        return FsRefused("not_a_directory")
    if e in (errno.EACCES, errno.EPERM):
        return FsRefused("denied")
    if e == errno.ENAMETOOLONG:
        return FsRefused("path_rule:path_too_long")
    return FsRefused("io_error")


class _Dir:
    """A pinned directory. POSIX: an O_DIRECTORY|O_NOFOLLOW descriptor (`fd`). Windows: a path
    whose every component was lstat-checked (`fd` is None)."""
    __slots__ = ("fd", "path")

    def __init__(self, fd: Optional[int], path: str) -> None:
        self.fd, self.path = fd, path

    def close(self) -> None:
        fd, self.fd = self.fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def child(self, name: str) -> "_Dir":
        """Descend one component, no-follow. FsRefused when `name` is not a plain directory."""
        path = os.path.join(self.path, name)
        if IS_POSIX:
            try:
                return _Dir(os.open(name, _O_DIR, dir_fd=self.fd), path)
            except OSError as exc:
                raise _classify(exc, self.fd, name) from None
        _win_plain_dir(path)
        return _Dir(None, path)

    def lstat(self, name: str) -> os.stat_result:
        try:
            if IS_POSIX:
                return os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            return os.lstat(os.path.join(self.path, name))
        except OSError as exc:
            raise _classify(exc, self.fd, name) from None


def _win_plain_dir(path: str) -> None:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise _classify(exc, None, path) from None
    if _is_reparse(st):
        raise FsRefused("symlink")
    if not stat.S_ISDIR(st.st_mode):
        raise FsRefused("not_a_directory")


def open_dir(root: str, comps: Sequence[str]) -> _Dir:
    """Pin `root`/`comps...`, refusing a symlink or reparse point at any component."""
    if not isinstance(root, str) or not os.path.isabs(root):
        raise FsRefused("root_unavailable")
    if IS_POSIX:
        try:
            d = _Dir(os.open(root, _O_DIR), root)
        except OSError:
            raise FsRefused("root_unavailable") from None
    else:
        try:
            _win_plain_dir(root)
        except FsRefused:
            raise FsRefused("root_unavailable") from None
        d = _Dir(None, root)
    try:
        for name in comps:
            nxt = d.child(name)
            d.close()
            d = nxt
    except BaseException:
        d.close()
        raise
    return d


# ------------------------------------------------------------------ one final name
def _require_regular(st: os.stat_result, max_bytes: int) -> None:
    if stat.S_ISDIR(st.st_mode):
        raise FsRefused("not_a_file")
    if _is_reparse(st):
        raise FsRefused("symlink")
    if not stat.S_ISREG(st.st_mode):
        raise FsRefused("special")
    if st.st_nlink != 1:
        raise FsRefused("hardlink")
    if st.st_size > max_bytes:
        raise FsRefused("too_large")


def _same_object(a: os.stat_result, b: os.stat_result) -> bool:
    return bool(a.st_ino) and (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino)


def _read_all(fd: int, limit: int) -> bytes:
    chunks: List[bytes] = []
    got = 0
    while got < limit:
        chunk = os.read(fd, min(65536, limit - got))
        if not chunk:
            break
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


class Target:
    """The final name `comps[-1]` under the pinned directory `root`/`comps[:-1]`. The parents must
    already exist. Use as a context manager; every method raises FsRefused."""

    def __init__(self, root: str, comps: Sequence[str]) -> None:
        if not comps:
            raise FsRefused("path_rule:empty")
        self.root, self.comps, self.name = root, tuple(comps), comps[-1]
        self._dir = open_dir(root, self.comps[:-1])

    def __enter__(self) -> "Target":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        self._dir.close()

    def read(self, max_bytes: int) -> Tuple[bytes, os.stat_result]:
        """(bytes, fstat) of the regular, single-link file. FsRefused('absent') when missing."""
        d, name = self._dir, self.name
        if IS_POSIX:
            try:
                fd = os.open(name, _O_READ, dir_fd=d.fd)
            except OSError as exc:
                raise _classify(exc, d.fd, name) from None
            seen = None
        else:
            seen = d.lstat(name)
            _require_regular(seen, max_bytes)
            try:
                fd = os.open(os.path.join(d.path, name), _O_READ)
            except OSError as exc:
                raise _classify(exc, None, name) from None
        try:
            st = os.fstat(fd)
            _require_regular(st, max_bytes)
            if seen is not None and not _same_object(st, seen):
                raise FsRefused("changed")
            data = _read_all(fd, max_bytes + 1)
        except OSError:
            raise FsRefused("io_error") from None
        finally:
            os.close(fd)
        if len(data) > max_bytes:
            raise FsRefused("too_large")
        return data, st


def read_file(root: str, comps: Sequence[str], max_bytes: int) -> Tuple[bytes, os.stat_result]:
    with Target(root, comps) as t:
        return t.read(max_bytes)


# ------------------------------------------------------------------ the pruned walk
def _scan(d: _Dir, limit: int) -> Tuple[List[Tuple[str, str, int]], bool]:
    """([(name, kind, size)], complete?) for one pinned directory. kind: file / dir / symlink /
    special. At most `limit` entries are read."""
    rows: List[Tuple[str, str, int]] = []
    complete = True
    try:
        it = os.scandir(d.fd if IS_POSIX else d.path)
    except OSError as exc:
        raise _classify(exc, None, d.path) from None
    with it:
        for e in it:
            if len(rows) >= limit:
                complete = False
                break
            size = 0
            try:
                st = e.stat(follow_symlinks=False)
                if e.is_symlink() or _is_reparse(st):
                    kind = "symlink"
                elif stat.S_ISDIR(st.st_mode):
                    kind = "dir"
                elif stat.S_ISREG(st.st_mode):
                    kind, size = "file", int(st.st_size)
                else:
                    kind = "special"
            except OSError:
                kind = "special"
            rows.append((e.name, kind, size))
    rows.sort()
    return rows, complete


def walk(root: str, comps: Sequence[str], *, max_entries: int, max_walk: int,
         max_text: int) -> Dict[str, Any]:
    """List the tree under `root`/`comps...` (already-normalised components).

    Returns {entries: [{path, kind, size}], truncated, skipped: {symlink, special, denied, pruned},
    walked, listed_dirs: {dir path: frozenset(every name present)}}. `listed_dirs` holds only
    directories that were read completely. A name that fails the name rules, or is secret-shaped,
    is counted under `denied` and never emitted. Symlinks, junctions and special files are counted,
    never followed. FsRefused only for the prefix itself; below it a refusal is counted."""
    out: Dict[str, Any] = {"entries": [], "truncated": False, "walked": 0, "listed_dirs": {},
                           "skipped": {k: 0 for k in SKIP_KINDS}}
    entries, skipped = out["entries"], out["skipped"]
    text = [0]

    def emit(path: str, kind: str, size: int) -> bool:
        if len(entries) >= max_entries or text[0] + len(path) > max_text:
            out["truncated"] = True
            return False
        text[0] += len(path)
        entries.append({"path": path, "kind": kind, "size": size})
        return True

    def rec(d: _Dir, rel: Tuple[str, ...]) -> None:
        rows, complete = _scan(d, max(0, max_walk - out["walked"]))
        if not complete:
            out["truncated"] = True
        for name, kind, size in rows:
            if out["walked"] >= max_walk:
                out["truncated"] = True
                return
            out["walked"] += 1
            if kind == "dir" and name.lower() in PRUNED_DIRS:
                skipped["pruned"] += 1
                continue
            if name_problem(name):
                skipped["denied"] += 1
                continue
            if kind in ("symlink", "special"):
                skipped[kind] += 1
                continue
            path = "/".join(rel + (name,))
            if kind == "file":
                if is_secret_name(name):
                    skipped["denied"] += 1
                elif not emit(path, "file", size):
                    return
                continue
            if len(rel) + 1 >= MAX_DEPTH:

                out["truncated"] = True
                continue
            try:
                sub = d.child(name)      # swapped for a symlink since the scan: refused, counted
            except FsRefused as r:
                skipped["symlink" if r.code == "symlink" else "denied"] += 1
                continue
            try:
                if not emit(path, "dir", 0):
                    return
                rec(sub, rel + (name,))
            except FsRefused:
                skipped["denied"] += 1
            finally:
                sub.close()
            if out["truncated"]:
                return
        if complete:
            out["listed_dirs"]["/".join(rel)] = frozenset(n for n, _, _ in rows)

    top = open_dir(root, comps)
    try:
        rec(top, tuple(comps))
    finally:
        top.close()
    if out["truncated"]:
        out["listed_dirs"] = {}
    return out
