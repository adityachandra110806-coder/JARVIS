"""
CodexCliDispatcher — the first concrete `Dispatcher` (`core/mission_runner.py`)
implementation: routes a `Step` to a real `codex exec` subprocess.

Authorized 2026-08-20 as Tier-1 Dispatcher work, explicitly conditioned on
treating the containment gap below as a disclosed residual risk, not
something this module claims to close.

THE CONTAINMENT GAP — read before changing anything here
----------------------------------------------------------
`ORCHESTRATION_BOUNDARY.md` ("What the scope check does and does not cover")
already states it: `ScopeGuard` validates each `write_paths` entry a step
*declares*, at GATE 3, before dispatch. It does not, and cannot, constrain
what the dispatched subprocess actually touches once running — "the
dispatcher receives the step and is not otherwise constrained." A `codex
exec` child process can read and write anywhere its own OS-level permissions
allow, including this repository's safety-kernel source, regardless of what
the step declared.

This module passes `--sandbox workspace-write` and a single, construction-fixed
`-C <workdir>` root to `codex exec` as defense-in-depth (Codex's own sandbox,
not a mechanism this repository invented or controls). An earlier version of
this module also auto-derived `--add-dir` grants from a step's declared
`write_paths`; adversarial review (2026-08-20) found that widened Codex's
own sandbox based on data ScopeGuard was never designed to gate at that
granularity (directory-level, not file-level — see `__init__`'s docstring),
and did so via an argv position with no `--` protection. That auto-widening
was removed rather than patched; `-C workdir` is the only root this
dispatcher ever grants. On this development machine, whether even that
narrower sandbox actually blocks a write outside its granted root has NOT
been independently verified end-to-end in this session — real verification
would require a live, costed `codex exec` call. What was verified this
session (read-only, no LLM call) is only that `codex sandbox` — the
lower-level primitive `codex exec`'s own sandboxing is built on — exists as
a real Windows-restricted-token mechanism, not a no-op; `codex exec -s
workspace-write` was not itself exercised end-to-end here. Treat this as
INSPECTED, not PROVEN. Either way, per the explicit owner decision that
authorized this module: the real, relied-upon mitigation is OS-level
hardening (root-owned governance files on the target Ubuntu deployment,
per `CLAUDE.md`/`HARDWARE_RUNBOOK.md`) — not this flag, and not any
Python-level check. A Python-level diff-check mitigation was proposed and
adversarially defeated in an earlier session; this module does not attempt
one, and no code here should be read as claiming to have closed this gap.

A second, separate, and still-open limitation found by the same review:
`subprocess.run(..., timeout=...)` is documented to kill the direct `codex`
child on timeout, but does not reach any grandchild process `codex exec`
itself may have spawned (e.g. a tool call it was running). No process-group
or Windows-Job-Object cleanup is implemented here — doing so correctly and
portably is materially more code than this module's authorized scope, and
an untested attempt at it would itself be exactly the "manufactured
mitigation" the owner authorization warned against. A timed-out step is
therefore not proven to leave no orphaned process behind. Recorded as
NOT VERIFIED / DEFERRED, not silently assumed safe.

Why `description` is never sent to Codex
-----------------------------------------
`_approval_binding()` in `core/mission_runner.py` deliberately excludes
`step["description"]` from the hash it binds at approval time, on the
documented grounds that it is "unchecked free-form prose with no gate
consuming it." Building a dispatcher that turns around and feeds
`description` to a real coding agent as instruction content would silently
invalidate that already-reviewed rationale — an approver could rewrite
`description` after the bound fields were approved, and nothing would catch
it, because nothing was ever supposed to need to. Rather than reopening
`_approval_binding()` (frozen-adjacent, already Council-reviewed twice this
project's history) to add a ninth bound field, this dispatcher makes the
exclusion true again by construction: the prompt sent to Codex is built only
from `action` and `args`, both of which `_approval_binding()` already binds.
`description` is read from the step only for constructing readable error
messages, never for anything that reaches the subprocess. If a future change
wants Codex to see `description`, `_approval_binding()` must be widened
first — that is an owner decision, not something to default into here.

Process hygiene, per the explicit owner authorization for this module
-----------------------------------------------------------------------
* `shell=False`, argv built as a `list`, never a string.
* A `--` separator immediately before the prompt positional argument, so a
  prompt that happens to start with `-` can never be parsed as a flag by
  `codex`'s own arg parser.
* `sandbox_mode`, `model`, and `workdir` are fixed at *construction* time
  only. Nothing in `Step` is read as a provider flag — `__call__` reads
  exactly `action` and `args`, both folded into the single `--`-guarded
  prompt token, and nothing else from the step ever reaches argv.
* Synchronous, single `subprocess.run()` call. No retries. No detached or
  background execution (nothing here uses `Popen` with `start_new_session`,
  `DETACHED_PROCESS`, or `--ephemeral`).
* `timeout_seconds` is a required constructor argument — there is no default
  that means "no timeout".
* Credentials: none handled here. `codex exec` reads its own stored login
  state from `$CODEX_HOME`; this module neither reads, sets, nor forwards
  any secret.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from core.mission_runner import Step
from security import path_containment
from security.exec_verify import ExecutableBinding, ExecutableRefusal

#: Sandbox modes `codex exec -s` accepts. Deliberately does NOT include
#: "danger-full-access" — that mode is not offered by this dispatcher at all,
#: not even as a constructor option, because nothing in this module's
#: authorized scope calls for it.
_ALLOWED_SANDBOX_MODES = ("read-only", "workspace-write")

# JV-SEC-854: the reviewed model-ID shape and the F-108 timeout ceiling.
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}")
_TIMEOUT_CEILING_S = 86400.0

#: Characters of stdout/stderr kept, on EITHER outcome. Both the raised
#: error's message (failure) and the returned result dict (success) flow
#: into `StepOutcome`/`AuditLog.record_outcome` — a permanent, hash-chained,
#: append-only row (`core/audit_log.py`). Codex's own output is unbounded in
#: size, so both paths must be capped; capping only the failure path (this
#: module's first version) left the success path — the one more likely to
#: carry large echoed content — writing without limit. Found by adversarial
#: review, 2026-08-20.
_EXCERPT_CHARS = 4096


class CodexCliDispatchError(RuntimeError):
    """Raised for any dispatch failure this module itself detects.

    Never caught inside this module — `core/mission_runner.py`'s existing
    dispatch-boundary handler (`run_step()`, around `self._dispatch(step)`)
    catches it like any other dispatcher exception and reports `FAILED`,
    with this exception's message becoming `StepOutcome.error`. A
    `subprocess.TimeoutExpired` is allowed to propagate unwrapped for the
    same reason: its distinct exception type is itself the "distinguish
    timeout from ordinary failure" signal `run_step()`'s
    `f"{type(exc).__name__}: {exc}"` rendering already preserves, with no
    extra plumbing needed on either side of the dispatch boundary.
    """


@dataclass(frozen=True)
class CodexCliDispatcher:
    """Dispatches one `Step` to `codex exec`, synchronously, once.

    Construction-only, fixed policy (never read from a `Step`):
        codex_bin        — path/name of the codex executable.
        workdir           — `-C` root. Must not equal, and must not be an
                             ancestor of, `app_root` (see `__post_init__`).
        app_root          — this repository's root (or equivalent
                             safety-kernel home). Used only for the
                             workdir-safety check above; never passed to
                             `codex` itself.
        sandbox_mode      — one of `_ALLOWED_SANDBOX_MODES`. Default
                             `"workspace-write"`.
        model             — `-m` value, or `None` to let `codex` use its own
                             configured default.
        timeout_seconds   — required. Passed straight to `subprocess.run`.

    Read from each `Step` at call time, and only these fields:
        action, args.

    `write_paths` is deliberately NOT read by this dispatcher. An earlier
    version of this module auto-derived `--add-dir` entries from a step's
    declared `write_paths`, reasoning that those values were already
    ScopeGuard-checked at GATE 3. Adversarial review (2026-08-20) found that
    reasoning was wrong on two counts: (1) `ScopeGuard.check_path()` protects
    specific governance *files* (`FORBIDDEN_RELATIVE`) by exact match — a
    `write_paths` entry naming a *directory* (e.g. `"core"`) matches nothing
    in that list and passes GATE 3 cleanly, so auto-granting `--add-dir` for
    it would have hemmed Codex's sandbox in with a boundary a planner could
    trivially widen to cover the whole safety-kernel source tree; (2) the
    `--add-dir` value itself was appended to argv with no `--` protection,
    so a `write_paths` entry crafted to look like a CLI flag would have
    landed as a literal, unguarded argv token. Removing the feature closes
    both findings at once — the smaller, safer fix over trying to patch
    either one individually. `-C workdir` (fixed at construction, checked
    against `app_root` above) is the only filesystem root this dispatcher
    ever grants Codex.
    """

    codex_bin: str = "codex"  # legacy construction field; never executed
    executable: Optional[ExecutableBinding] = None
    workdir: str = "."
    app_root: str = "."
    sandbox_mode: str = "workspace-write"
    model: Optional[str] = None
    timeout_seconds: float = 300.0

    def __post_init__(self) -> None:
        if self.sandbox_mode not in _ALLOWED_SANDBOX_MODES:
            raise ValueError(
                f"CodexCliDispatcher: sandbox_mode must be one of "
                f"{_ALLOWED_SANDBOX_MODES}, got {self.sandbox_mode!r}. "
                f"'danger-full-access' and any approval-bypass flag are "
                f"never offered by this dispatcher."
            )
        # JV-SEC-854: finite, positive and below the F-108 ceiling (the same
        # strict 0 < t < 86400 bound as core.f108_supervision); NaN and
        # infinity used to pass the bare `<= 0` check.
        t = self.timeout_seconds
        if (isinstance(t, bool) or not isinstance(t, (int, float))
                or not 0 < t < _TIMEOUT_CEILING_S or not math.isfinite(t)):
            raise ValueError(
                "CodexCliDispatcher: timeout_seconds must be a finite positive "
                f"number below {_TIMEOUT_CEILING_S:.0f} — there is no 'no timeout' option."
            )
        # JV-SEC-854: the model ID reaches argv, so a leading hyphen (an
        # option) or any other character outside the reviewed set is refused.
        if self.model is not None and (
                not isinstance(self.model, str) or _MODEL_ID.fullmatch(self.model) is None):
            raise ValueError(
                "CodexCliDispatcher: model must be 1-64 characters, start with a "
                "letter or digit, and use only letters, digits, '.', '_', ':' or '-'."
            )
        workdir_real = os.path.realpath(self.workdir)
        app_root_real = os.path.realpath(self.app_root)
        # same_path(), not ==: a raw comparison missed an identical location
        # spelled once with and once without the \?\ prefix (SS208).
        if (path_containment.same_path(workdir_real, app_root_real)
                or _is_ancestor(workdir_real, app_root_real)):
            raise ValueError(
                f"CodexCliDispatcher: workdir ({self.workdir!r} -> "
                f"{workdir_real!r}) must not be, or contain, app_root "
                f"({self.app_root!r} -> {app_root_real!r}). Pointing Codex's "
                f"own working root at the safety-kernel repository defeats "
                f"the one boundary this dispatcher does enforce. This check "
                f"does not prove containment on its own — see this module's "
                f"docstring."
            )
        if not os.path.isdir(workdir_real):
            raise ValueError(
                f"CodexCliDispatcher: workdir does not exist or is not a "
                f"directory: {self.workdir!r} -> {workdir_real!r}"
            )

    def __call__(self, step: Step, /) -> Dict[str, Any]:
        action = step.get("action")
        if not isinstance(action, str) or not action:
            raise CodexCliDispatchError(
                "CodexCliDispatcher: step has no usable 'action' string; "
                "refusing to dispatch a step with no instruction."
            )

        prompt = _build_prompt(action, step.get("args"))

        argv: List[str] = ["exec"]
        argv += ["-s", self.sandbox_mode]
        argv += ["-C", self.workdir]
        argv += ["--skip-git-repo-check"]
        if self.model is not None:
            argv += ["-m", self.model]
        argv += ["--", prompt]

        try:
            if self.executable is None:
                raise ExecutableRefusal("FD_EXEC_UNAVAILABLE")
            if os.environ.get("JARVIS_F108_WORKER") == "1":
                from core.f108_output import managed_run
                proc = managed_run(self.executable, argv, self.workdir,
                                   self.timeout_seconds)
            else:
                proc = self.executable.run(
                    argv,
                    cwd=self.workdir,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    shell=False,
                    check=False,
                )
        except ExecutableRefusal as exc:
            raise CodexCliDispatchError(
                f"CodexCliDispatcher: {exc.code}"
            ) from exc
        # subprocess.TimeoutExpired is deliberately NOT caught here — see the
        # class docstring on why letting it propagate is the correct
        # "distinguish timeout from ordinary failure" behavior.

        if proc.returncode != 0:
            raise CodexCliDispatchError(
                f"CodexCliDispatcher: codex exec exited {proc.returncode} "
                f"for action={action!r}. "
                f"stderr[:{_EXCERPT_CHARS}]="
                f"{_excerpt(proc.stderr)!r}"
            )

        return {
            "returncode": proc.returncode,
            "stdout": _excerpt(proc.stdout),
            "stderr": _excerpt(proc.stderr),
            "truncated": (getattr(proc, "f108_truncated", False)
                          or len(proc.stdout) > _EXCERPT_CHARS
                          or len(proc.stderr) > _EXCERPT_CHARS),
        }


def _excerpt(text: str) -> str:
    """First `_EXCERPT_CHARS` characters. Bounds what reaches the audit log."""
    return text[:_EXCERPT_CHARS]


def _is_ancestor(maybe_ancestor: str, maybe_descendant: str) -> bool:
    """True if `maybe_ancestor` is a strict ancestor directory of `maybe_descendant`.

    Both arguments must already be `os.path.realpath`-resolved. Used only for
    the constructor's workdir/app_root safety check; not a claim about
    runtime filesystem enforcement.
    """
    # Shared component-aware primitive (CR-4/F-075); see F-089 for why a raw
    # string-prefix test on relpath() output was wrong here.
    return path_containment.is_within(maybe_descendant, maybe_ancestor, strict=True)


def _build_prompt(action: str, args: Any) -> str:
    """The literal text sent to `codex exec` as its prompt.

    Built only from `action` and `args` — both bound by `_approval_binding()`
    in `core/mission_runner.py` — deliberately never from `description`. See
    this module's docstring.
    """
    if args is None:
        return action
    try:
        encoded_args = json.dumps(args, sort_keys=True, ensure_ascii=False)
    except TypeError as exc:
        raise CodexCliDispatchError(
            f"CodexCliDispatcher: step 'args' is not JSON-serializable: {exc}"
        ) from exc
    return f"{action}\n\n<args>{encoded_args}</args>"
