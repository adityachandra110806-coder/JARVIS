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
