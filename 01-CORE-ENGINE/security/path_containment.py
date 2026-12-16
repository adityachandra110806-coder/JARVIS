"""Shared path canonicalization and containment primitives (CR-4 / F-075).

Scope -- what this module is and is not
---------------------------------------
Four call sites used to hand-roll their own "is this resolved path inside
that directory" logic (`security/scope_guard.py`, `core/executor.py`,
`core/codex_cli_dispatcher.py`, `capabilities/local_dispatcher.py`), each with
different edge-case behavior. This module supplies the one shared
*relationship primitive* they now use. It deliberately does NOT supply a
policy: whether a call site requires containment (ScopeGuard, the executor
sandbox, `_confine()`) or requires exclusion (the dispatchers' "workdir must
not be, or contain, app_root" constructor checks) stays at that call site,
per Council's CR-4 ruling.

Semantics
---------
* `resolve()` is `os.path.realpath()`, optionally joining a relative path onto
  a base first. It is the only canonicalization step.
* Comparison uses `comparable()`: a leading Windows extended-length `\\\\?\\`
  prefix is stripped (realpath keeps it when the input had one, so one side
  of a comparison could carry it and the other not; the UNC form
  `\\\\?\\UNC\\server\\share` becomes `\\\\server\\share`), then
  `os.path.normcase()` is applied. On POSIX -- the deployment target --
  normcase is the identity (no case folding). The only POSIX behaviour change
  versus the old per-site checks is that `is_within()` now correctly accepts
  descendants of the filesystem root `/`, which the old `root + os.sep`
  prefix test falsely rejected. On Windows it makes comparisons case- and
  separator-insensitive, matching the filesystem.
* `is_within()` compares whole path components, never a raw string prefix:
  `/a/bc` is not within `/a/b`, and a child directory literally named
  `..name` is within its parent (the F-089 failure mode).

Both paths given to `is_within()` / `same_path()` must already be resolved
by `resolve()` (or `os.path.realpath()`); these functions do no filesystem
access of their own.

This file is protected governance state: it is listed in ScopeGuard's
`FORBIDDEN_RELATIVE` and in `security/protected_state_registry.py`, because
ScopeGuard's own Layer 2 containment now depends on it -- extracting the
check into an unprotected module would move enforcement into writable code.
"""
from __future__ import annotations

import os
from typing import Optional

_EXT_PREFIX = "\\\\?\\"
_EXT_UNC_PREFIX = "\\\\?\\UNC\\"


def strip_extended_prefix(path: str) -> str:
    """Remove a leading Windows extended-length prefix, mapping the UNC form
    `\\\\?\\UNC\\server\\share` to `\\\\server\\share` and `\\\\?\\C:\\x` to
    `C:\\x`. Case and separators are left as they are. Any other path is
    returned unchanged."""
    if path[:len(_EXT_UNC_PREFIX)].upper() == _EXT_UNC_PREFIX.upper():
        return "\\\\" + path[len(_EXT_UNC_PREFIX):]
    if path.startswith(_EXT_PREFIX):
        return path[len(_EXT_PREFIX):]
    return path


def resolve(path: str, base: Optional[str] = None) -> str:
    """`os.path.realpath(path)`, joining a relative `path` onto `base` first
    when one is given."""
    if base is not None and not os.path.isabs(path):
        path = os.path.join(base, path)
    return os.path.realpath(path)


def comparable(path: str) -> str:
    """The form used for every comparison in this module. Never returned to
    callers as a path to open -- only compared."""
    return os.path.normcase(strip_extended_prefix(path))


def same_path(a: str, b: str) -> bool:
    """True if two resolved paths name the same location."""
    return comparable(a) == comparable(b)


def is_within(candidate: str, root: str, *, strict: bool = False) -> bool:
    """True if resolved `candidate` is `root` or lies beneath it.

    With `strict=True`, `candidate == root` is False (strict descendant only).
    Paths on different drives are never within one another.
    """
    c = comparable(candidate)
    r = comparable(root)
    if c == r:
        return not strict
    prefix = r if r.endswith(os.sep) else r + os.sep
    return c.startswith(prefix)


def current_euid() -> Optional[int]:
    """Effective uid of this process, or None on a platform that has none
    (Windows). None means ownership cannot be compared there; callers then
    rely on their writability checks alone, as before."""
    geteuid = getattr(os, "geteuid", None)
    return geteuid() if geteuid is not None else None


def owned_by_this_process(info) -> bool:
    """True if the stat result `info` names an object owned by this process's
    effective uid (F-006 port, COUNCIL-fix1215-w1 item 13).

    `os.access(path, os.W_OK)` being False is not evidence of protection for
    an object this account owns: its owner can chmod it writable again, and
    the owner of a directory can rename or replace what is in it."""
    euid = current_euid()
    return euid is not None and info.st_uid == euid


def write_protected_from_this_process(path) -> bool:
    """True only if the object at `path` is OS-protected from this process
    (F-006 port, COUNCIL-fix1215-w1 item 13): it exists, this process can
    neither write it nor owns it, the same holds for its directory, and
    `ancestor_write_exposure()` finds nothing above that. Any error
    establishing this counts as not protected."""
    try:
        real = os.path.realpath(path)
        info = os.stat(real)
        if os.access(real, os.W_OK) or owned_by_this_process(info):
            return False
        parent = os.path.dirname(real)
        parent_info = os.stat(parent)
        if (parent_info.st_mode & 0o170000) != 0o040000:   # stat.S_ISDIR, spelled out
            return False
        if os.access(parent, os.W_OK) or owned_by_this_process(parent_info):
            return False
        return not ancestor_write_exposure(real)
    except Exception:  # noqa: BLE001 - cannot establish -> not protected
        return False


def ancestor_write_exposure(path: str) -> list[str]:
    """Ancestors of `path`'s parent directory that this process could use to
    replace that parent (F-006 port, COUNCIL-fix1215-w1 item 13).

    A protected file in an unwritable directory is still not protected if a
    directory higher up is writable or owned by this account: whoever can
    write the grandparent can rename the parent away and put a directory of
    their own in its place. Callers check the file and its immediate parent
    themselves; this walks everything above that.

    The walk starts at the parent of `dirname(realpath(path))` and goes up to
    the filesystem or drive root (`dirname()` reaches a fixed point there).
    Missing directories at the bottom of the chain are skipped until the
    first existing ancestor.

    An ancestor is exposed when it is owned by this process's effective uid,
    or when `os.access(a, os.W_OK)` is True. One exception on POSIX: in a
    sticky (`S_ISVTX`) directory this process does not own, only the owner of
    an entry may rename it, so a writable sticky ancestor is not exposed when
    the child on the chain is owned by another user.

    Fail closed: any stat/lstat/access error on an ancestor or on the child
    examined for the sticky rule counts as exposed ("cannot verify"), and so
    does a chain whose root does not exist. Returns the exposed ancestors,
    nearest first; an empty list means none were found.
    """
    s_isvtx = 0o1000   # stat.S_ISVTX; this module deliberately imports only `os`
    max_depth = 4096   # far above any real path depth; reaching it is "cannot verify"
    try:
        resolved = os.path.realpath(path)
    except Exception:  # noqa: BLE001 - cannot canonicalize -> cannot verify
        return [os.fspath(path) if isinstance(path, (str, os.PathLike)) else repr(path)]

    exposed: list[str] = []
    child = os.path.dirname(resolved)
    current = os.path.dirname(child)
    if current == child:
        return exposed   # the parent is already the root: nothing above it

    seen_existing = False
    for _ in range(max_depth):
        try:
            current_st = os.stat(current)
        except FileNotFoundError:
            current_st = None
            if seen_existing:
                exposed.append(current)   # an ancestor of an existing directory vanished
        except Exception:  # noqa: BLE001 - cannot verify -> exposed
            current_st = None
            seen_existing = True
            exposed.append(current)

        if current_st is not None:
            seen_existing = True
            try:
                euid = current_euid()
                owned = euid is not None and current_st.st_uid == euid
                writable = owned or os.access(current, os.W_OK)
            except Exception:  # noqa: BLE001
                euid, owned, writable = None, False, True
            if writable:
                sticky_safe = False
                if not owned and euid is not None and current_st.st_mode & s_isvtx:
                    try:
                        sticky_safe = os.lstat(child).st_uid != euid
                    except Exception:  # noqa: BLE001 - cannot verify -> exposed
                        sticky_safe = False
                if not sticky_safe:
                    exposed.append(current)

        parent = os.path.dirname(current)
        if parent == current:
            if not seen_existing:
                exposed.append(current)   # not even the root exists
            return exposed
        child, current = current, parent

    exposed.append(current)   # depth bound reached: cannot verify
    return exposed


# --------------------------------------------------------------------------
# Host root boundary (JV-SEC-2321 / JV-SEC-1702, COUNCIL-fix1215-w1 item 10,
# option (b); owner Decision 70 ACCEPT-RISK).
#
# Every OS-enforcement check in this repository asks one question: can the
# Linux account this process runs as write the protected object? On a WSL2
# distro that is not the whole boundary. Any process of the Windows user can
# run `wsl -u root` and become root inside the distro with no password, so a
# root-owned HALT file or governance file is protected against the Linux
# service accounts only. The helpers below are the ONE place that detects
# this, so the ScopeGuard report, bootstrap's kill-switch and audit-log
# sections, preflight and the Morning Report all say the same thing.
#
# The result only ever ADDS a qualification to a report. It never changes
# `os_enforced` and never adds or removes a preflight blocker. No function
# here takes the answer as an argument, and the environment and marker paths
# are read only as extra evidence FOR WSL2, so nothing a caller or the
# environment supplies can make a WSL2 host report as plain Linux.
# It lives in this module because this module is already protected governance
# state (FORBIDDEN_RELATIVE) and imports only `os`.
# --------------------------------------------------------------------------
HOST_LINUX = "linux"
HOST_WSL2 = "wsl2-windows-user"
HOST_UNVERIFIED = "unverified-linux-host"
HOST_NOT_LINUX = "not-linux"

_OSRELEASE_PATH = "/proc/sys/kernel/osrelease"
_WSL_MARKER_PATHS = (
    "/proc/sys/fs/binfmt_misc/WSLInterop",
    "/proc/sys/fs/binfmt_misc/WSLInterop-late",
    "/run/WSL",
    "/usr/lib/wsl",
)
_WSL_ENV_NAMES = ("WSL_INTEROP", "WSL_DISTRO_NAME")

_ENFORCED_AGAINST = {
    HOST_LINUX: "local-unprivileged-accounts",
    HOST_WSL2: "linux-service-accounts-only",
    HOST_UNVERIFIED: "linux-service-accounts-only",
    HOST_NOT_LINUX: "not-applicable",
}
_HOST_QUALIFIER = {
    HOST_LINUX: "",
    HOST_NOT_LINUX: "",
    HOST_WSL2: (
        "HOST BOUNDARY (WSL2): ENFORCED against the Linux service accounts only; "
        "ADVISORY against the Windows user, because any process of that user can "
        "become root in this distro with 'wsl -u root'"
    ),
    HOST_UNVERIFIED: (
        "HOST BOUNDARY UNVERIFIED: the Linux host data could not be read, so this "
        "is ENFORCED against the Linux service accounts only and ADVISORY against "
        "any user of an outer host"
    ),
}


def _is_linux() -> bool:
    return os.name == "posix" and os.uname().sysname == "Linux"


def host_root_boundary() -> str:
    """Which kind of host this process runs on, for the enforcement reports.

    `HOST_WSL2` when the kernel release names Microsoft/WSL or any WSL marker
    (environment name or marker path) is present; `HOST_UNVERIFIED` when this
    is Linux but the kernel release could not be read (reported with the same
    advisory qualification as WSL2); `HOST_LINUX` for a plain Linux host;
    `HOST_NOT_LINUX` elsewhere (ownership is not enforced there at all, and
    the reports already say ADVISORY)."""
    try:
        if not _is_linux():
            return HOST_NOT_LINUX
    except Exception:  # noqa: BLE001 - cannot tell -> unverified, never "plain"
        return HOST_UNVERIFIED
    release = ""
    try:
        with open(_OSRELEASE_PATH, "r", encoding="ascii", errors="replace") as handle:
            release = handle.read(512).strip().lower()
    except Exception:  # noqa: BLE001 - unreadable host data
        release = ""
    if "microsoft" in release or "wsl" in release:
        return HOST_WSL2
    try:
        if any(os.environ.get(name) for name in _WSL_ENV_NAMES):
            return HOST_WSL2
        if any(os.path.lexists(marker) for marker in _WSL_MARKER_PATHS):
            return HOST_WSL2
    except Exception:  # noqa: BLE001
        return HOST_UNVERIFIED
    if not release:
        return HOST_UNVERIFIED
    return HOST_LINUX


def host_boundary_report() -> dict:
    """The host-boundary fields every enforcement report carries, detected now:
    `host_root_boundary`, `enforced_against`, and `host_boundary_qualifier`
    (the sentence to show next to an enforcement result; "" when no
    qualification applies)."""
    boundary = host_root_boundary()
    return {
        "host_root_boundary": boundary,
        "enforced_against": _ENFORCED_AGAINST[boundary],
        "host_boundary_qualifier": _HOST_QUALIFIER[boundary],
    }


def qualify_enforcement_report(report) -> dict:
    """A copy of an enforcement report with the host-boundary fields added,
    and with the qualification appended to its verdict when that verdict
    claims ENFORCED on a host whose root is reachable from outside the Linux
    accounts. An ADVISORY verdict is left as it is: it already claims
    nothing. `os_enforced` and every other existing key are copied unchanged."""
    out = dict(report)
    host = host_boundary_report()
    out["host_root_boundary"] = host["host_root_boundary"]
    out["enforced_against"] = host["enforced_against"]
    verdict = out.get("verdict")
    qualifier = host["host_boundary_qualifier"]
    if qualifier and isinstance(verdict, str) and verdict.startswith("ENFORCED"):
        out["verdict"] = f"{verdict} | {qualifier}"
    return out
