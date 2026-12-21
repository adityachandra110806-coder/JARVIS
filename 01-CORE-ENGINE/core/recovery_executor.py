"""
core/recovery_executor.py — A4: the bounded recovery-action executor.

Reached only as `MissionRunner`'s injected `recovery_dispatcher` (wired by
`core.route_entrypoint`), called only from `MissionRunner._dispatch()`'s
unconditional `service`-presence routing (CR-3/F-074) — never called directly, never a second entry
point. By the time `RecoveryExecutor.__call__` runs, `MissionRunner.run_step()`
has already run the full gate chain for this step: KillSwitch ->
`RecoveryAuthorizer.authorize()` (GATE 1b) -> Autonomy -> ScopeGuard ->
human approval + approval-content binding (GATE 4) -> post-approval
authorization/binding recheck -> `RecoveryGuard.may_recover()` /
`begin_attempt()` + `RecoveryReservationStore` claim (GATE 5) ->
`IdempotencyLedger.claim()` (GATE 7). This module does not re-implement or
re-check any of that — exactly like `CodexCliDispatcher`, it assumes
reaching `__call__` means every upstream gate already passed, and performs
exactly one thing: turn an already-authorized `(action, service)` pair into
a real, bounded subprocess call.

Closed action vocabulary
-------------------------
Exactly three verbs: `start`, `stop`, `restart`. No other verb, no shell
command, no arbitrary executable, no planner-supplied argv, no
force/override. A step whose `action` is not one of these three — or whose
`service` does not match the conservative unit-name pattern below — raises
`RecoveryActionError` before any subprocess is invoked. That exception is
never caught inside this module; it propagates to
`MissionRunner.run_step()`'s existing dispatch-boundary handler exactly like
`CodexCliDispatchError` already does, producing an ordinary FAILED outcome
through the existing state machine — no new state, no bypass.

Both `action` and `service` are pre-existing `Step` fields, already included
in `core/mission_runner.py`'s `_approval_binding()` payload
(`{"action": ..., "service": ..., ...}`) before this module ever existed.
This module introduces no new step field and therefore needs no change to
`_approval_binding()`.

Success here is not "recovered"
----------------------------------
Returning without raising means the `systemctl` command exited 0 — it says
nothing about whether the service is actually healthy afterward.
`RecoveryGuard.end_attempt()`'s own docstring is explicit that recovery must
be judged by the POST-action health check, "not the restart command".
`SystemctlHealthCheck` below is the separate, independently invoked probe
that judges the outcome; `RecoveryExecutor` and `SystemctlHealthCheck` never
call each other.

Process hygiene (mirrors `core/codex_cli_dispatcher.py`'s house style)
--------------------------------------------------------------------------
* `shell=False`, argv built as a `list`, never a string.
* A `--` separator immediately before the service-name positional argument.
* `systemctl_bin` and `timeout_seconds` are fixed at *construction* time
  only — nothing in `Step` is read as executable path or timeout.
* Synchronous, single `subprocess.run()` call. No retries.
* `timeout_seconds` is required and must be finite and positive (JV-REL-851) — there is no default
  that means "no timeout".
"""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from typing import Optional

from security.exec_verify import ExecutableBinding, ExecutableRefusal

#: The entire A4 action vocabulary. Closed — never extended by config, by a
#: step's own data, or by any override mechanism.
ALLOWED_ACTIONS = frozenset({"start", "stop", "restart"})

#: Conservative systemd-unit-name-like character class: starts with an
#: alphanumeric, then alnum/`_`/`.`/`@`/`-`, max 255 chars. Deliberately
#: narrower than everything systemd itself tolerates — this is the one gate
#: standing between an approved plan step and a real subprocess call. No
#: path separators, no whitespace, no shell metacharacters, and no leading
#: `-` (which a naive argv parser could still read as a flag even behind
#: `--`, on some implementations).
_SERVICE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,254}$")

#: Characters of stdout/stderr kept, mirroring `CodexCliDispatcher`'s own
#: `_EXCERPT_CHARS` — both flow into `StepOutcome`/`AuditLog.record_outcome`,
#: a permanent, hash-chained, append-only row, so both must be bounded.
_EXCERPT_CHARS = 4096


def is_finite_positive_timeout(value: object) -> bool:
    """JV-REL-851 (COUNCIL-fix1215-w3 item 13): a usable timeout is a real
    int/float (never a bool or string), finite and strictly positive. NaN and
    infinity used to pass the old `<= 0` check and meant "no bound at all"."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


class RecoveryActionError(RuntimeError):
    """A recovery action could not be dispatched (says nothing about whether
    the service is actually healthy — see the module docstring).

    Never caught inside this module. `core/mission_runner.py`'s existing
    dispatch-boundary handler (`run_step()`, around `self._dispatch(step)`)
    catches it like any other dispatcher exception and reports FAILED, with
    this exception's message becoming `StepOutcome.error`. A
    `subprocess.TimeoutExpired` is allowed to propagate unwrapped for the
    same reason `CodexCliDispatcher` documents: its distinct exception type
    is itself the "distinguish timeout from ordinary failure" signal.
    """


def _validate_action(action: object) -> str:
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        raise RecoveryActionError(
            f"RecoveryExecutor: unsupported action {action!r}; the A4 "
            f"vocabulary is closed to exactly {sorted(ALLOWED_ACTIONS)} — "
            f"no shell command, executable path, or free-form action is "
            f"ever accepted."
        )
    return action


def _is_valid_service_name(service: object) -> bool:
    return isinstance(service, str) and bool(_SERVICE_NAME_RE.match(service))


def _validate_service(service: object) -> str:
    if not _is_valid_service_name(service):
        raise RecoveryActionError(
            f"RecoveryExecutor: refusing service name {service!r} — does "
            f"not match the conservative unit-name pattern "
            f"{_SERVICE_NAME_RE.pattern!r}. Rejected before any subprocess "
            f"is invoked, independent of argv construction."
        )
    return service  # type: ignore[return-value]


@dataclass(frozen=True)
class RecoveryExecutor:
    """Executes exactly one of start/stop/restart against a systemd unit,
    via `systemctl`, synchronously, once.

    Construction-only, fixed policy (never read from a step):
        systemctl_bin    — path/name of the systemctl executable.
        timeout_seconds  — required, must be positive.

    Read at call time: `action`, `service` — both pre-existing `Step`
    fields, already bound by `core/mission_runner.py`'s
    `_approval_binding()` before this module ever existed.
    """

    systemctl_bin: str = "systemctl"  # legacy field; never executed
    executable: Optional[ExecutableBinding] = None
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if not is_finite_positive_timeout(self.timeout_seconds):
            raise ValueError(
                "RecoveryExecutor: timeout_seconds must be a finite, positive "
                "number — there is no 'no timeout' option."
            )

    def __call__(self, action: object, service: object) -> dict:
        action = _validate_action(action)
        service = _validate_service(service)
        argv = [action, "--", service]

        try:
            if self.executable is None:
                raise ExecutableRefusal("FD_EXEC_UNAVAILABLE")
            proc = self.executable.run(
                argv,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
                check=False,
            )
        except ExecutableRefusal as exc:
            raise RecoveryActionError(
                f"RecoveryExecutor: {exc.code}"
            ) from exc
        # subprocess.TimeoutExpired deliberately propagates unwrapped — see
        # RecoveryActionError's docstring.

        if proc.returncode != 0:
            raise RecoveryActionError(
                f"RecoveryExecutor: systemctl {action} {service} exited "
                f"{proc.returncode}: {proc.stderr.strip()[:_EXCERPT_CHARS]!r}"
            )
        return {
            "action": action,
            "service": service,
            "returncode": proc.returncode,
            "stdout": proc.stdout[:_EXCERPT_CHARS],
            "stderr": proc.stderr[:_EXCERPT_CHARS],
        }


@dataclass(frozen=True)
class SystemctlHealthCheck:
    """The POST-action probe `MissionRunner`'s `health_check` contract
    requires — "not the restart command", per `RecoveryGuard.end_attempt()`'s
    own docstring. Matches `core.mission_runner.HealthCheck` exactly: one
    positional `service` argument, always returns a real `bool`.

    Never raises. A broken probe (binary missing, timeout, malformed
    service, unexpected output) returns `False` — conservative, matching
    `_probe_recovered()`'s own documented reasoning: "a broken probe tells
    you nothing about the service ... the conservative reading is 'not
    recovered'." Returning `False` here can only tighten the guard (moves
    the breaker toward OPEN), never loosen it.
    """

    systemctl_bin: str = "systemctl"  # legacy field; never executed
    executable: Optional[ExecutableBinding] = None
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        if not is_finite_positive_timeout(self.timeout_seconds):
            raise ValueError("SystemctlHealthCheck: timeout_seconds must be finite and positive.")

    def __call__(self, service: str, /) -> bool:
        if not _is_valid_service_name(service):
            return False
        try:
            if self.executable is None:
                return False
            proc = self.executable.run(
                ["is-active", "--", service],
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError, ExecutableRefusal):
            return False
        return proc.returncode == 0 and proc.stdout.strip() == "active"
