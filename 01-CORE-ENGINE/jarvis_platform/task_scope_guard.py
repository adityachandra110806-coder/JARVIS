"""task_scope_guard: the ScopeGuard of one task worktree (JV-ARCH-601 C option (b), wave W4).

Ruling COUNCIL-fix1215-w4 item 4: "Derive the task-rooted ScopeGuard from bootstrap-equivalent
protections, including the original app-rooted protected paths." Design DESIGN-ARCH-601-r2 3.5.

The kernel ScopeGuard (`rt.scope_guard`) is rooted at JARVIS_APP, so it refuses every path of a
task worktree as "escapes the workspace". `build(rt, worktree)` makes a second, ordinary
`security.scope_guard.ScopeGuard` rooted at the worktree. It does not re-derive the protected
sets: it COPIES them from the live kernel guard, so whatever bootstrap protected (legacy or R1)
is protected here too:

    forbidden_absolute = kernel._forbidden_absolute_real | kernel._forbidden_real
    safety_paths       = kernel._safety_paths

`_forbidden_real` is FORBIDDEN_RELATIVE resolved against the app root, so the original
app-rooted protected files stay protected as absolute paths. The new guard also resolves
FORBIDDEN_RELATIVE against the worktree: an extra, fail-closed refusal.

This reads three private attributes of the kernel guard, read-only, by direction of the design
(no kernel accessor exists; adding one is a kernel-wave decision). `security/scope_guard.py` is not
changed. If an attribute is renamed or a copied set is empty, `build` raises TaskGuardError: the
step-wise binding is then refused and the mission ends FAILED before any model call. A test pins
the three names (review note R2-N2).

Parity is containment, not equality (`parity_gaps`): the task guard protects at least everything
the kernel guard protects.
"""
from __future__ import annotations

import os
from typing import Any, List, Set

from security import path_containment as pc
from security.scope_guard import ScopeGuard

KERNEL_GUARD_ATTRS = ("_forbidden_real", "_forbidden_absolute_real", "_safety_paths")


class TaskGuardError(RuntimeError):
    """The task ScopeGuard could not be built or verified. Callers fail closed."""


def _copied(kernel_guard: Any, name: str) -> Set[str]:
    try:
        value = getattr(kernel_guard, name)
    except AttributeError:
        raise TaskGuardError(f"kernel ScopeGuard has no attribute {name!r}: refused") from None
    if not isinstance(value, (set, frozenset)) or not value:
        raise TaskGuardError(f"kernel ScopeGuard {name!r} is empty or not a set: refused")
    if not all(isinstance(p, str) and p for p in value):
        raise TaskGuardError(f"kernel ScopeGuard {name!r} holds a non-path value: refused")
    return set(value)                       # a snapshot: the kernel guard's own set is not shared


def parity_gaps(kernel_guard: Any, task_guard: Any) -> List[str]:
    """Kernel-protected paths the task guard does NOT protect ([] = parity holds). Compared in
    `path_containment.comparable` form, as ScopeGuard itself compares."""
    def cmp(paths: Any) -> Set[str]:
        return {pc.comparable(p) for p in paths}
    gaps = cmp(set(kernel_guard._forbidden_absolute_real) | set(kernel_guard._forbidden_real)) \
        - cmp(task_guard._forbidden_absolute_real)
    gaps |= cmp(kernel_guard._safety_paths) - cmp(task_guard._safety_paths)
    return sorted(gaps)


def build(rt: Any, worktree: str) -> ScopeGuard:
    """The task guard for `worktree`, copied from the live `rt.scope_guard`. TaskGuardError on
    any problem (never a guard that protects less)."""
    kernel_guard = getattr(rt, "scope_guard", None)
    if not isinstance(kernel_guard, ScopeGuard):
        raise TaskGuardError("the runtime has no kernel ScopeGuard: refused")
    if not isinstance(worktree, str) or not os.path.isabs(worktree) or not os.path.isdir(worktree):
        raise TaskGuardError("the task worktree is not an existing absolute directory: refused")
    forbidden_real = _copied(kernel_guard, "_forbidden_real")
    forbidden_absolute_real = _copied(kernel_guard, "_forbidden_absolute_real")
    safety_paths = _copied(kernel_guard, "_safety_paths")
    try:
        guard = ScopeGuard(repo_root=worktree,
                           forbidden_absolute=forbidden_absolute_real | forbidden_real,
                           safety_paths=safety_paths)
        gaps = parity_gaps(kernel_guard, guard)
    except TaskGuardError:
        raise
    except Exception as exc:   # noqa: BLE001 - any construction problem refuses the binding
        raise TaskGuardError(f"task ScopeGuard construction failed: {type(exc).__name__}") from None
    if gaps:
        raise TaskGuardError(f"task ScopeGuard protects less than the kernel guard "
                             f"({len(gaps)} paths missing): refused")
    return guard
