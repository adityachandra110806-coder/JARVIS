"""
Environment bootstrap and preflight.

The H0 safety modules take paths as constructor arguments. On hardware you want
those to come from one place that the operator owns and JARVIS cannot edit.
This module is that place.

    python -m core.bootstrap preflight     # go / no-go before starting anything
    python -m core.bootstrap status        # halt + autonomy state

Preflight exits non-zero unless the OS is genuinely enforcing the controls. That
is the whole point: on a developer laptop the kill switch and scope guard are
tripwires, and only file ownership turns them into boundaries. Preflight is what
tells you which one you currently have.
"""

import ntpath
import os
import re
import sys
from typing import Any, Dict

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.recovery_authorization import BlastRadius, RecoveryAuthorizer
from core.safety import HaltSource, KillSwitch, SafetyStatus
from core.safety_binding import SIDECARS
from security.protected_state_registry import (
    audit_checkpoint_paths,
    resolve_runtime_protected_paths,
    safety_protected_paths,
)
from security.scope_guard import ScopeGuard
from security.exec_verify import DisabledExecutable, ExecutableBinding, ExecutableRefusal

#: Owner Decision 49: the one exact value of JARVIS_CODEX_BIN that selects the
#: Codex-disabled mode (every Codex dispatch path refuses). Exact match only:
#: unset, empty, case variants or whitespace keep the full binding checks and
#: therefore INVALID_EXECUTABLE_CONFIG. JARVIS_SYSTEMCTL_BIN has no disabled
#: form. Council CQ-5 (AMEND) approved this exact literal; it is kept in this
#: one constant. It is not a valid absolute path, so it can never shadow a
#: real binding.
CODEX_DISABLED_VALUE = "disabled"


def _codex_executable(value: Any) -> Any:
    if type(value) is str and value == CODEX_DISABLED_VALUE:
        return DisabledExecutable()
    return ExecutableBinding(value)


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _same_path(left: str, right: str) -> bool:
    if os.path.normcase(os.path.realpath(left)) == os.path.normcase(os.path.realpath(right)):
        return True
    identities = []
    for path in (left, right):
        try:
            info = os.stat(path)
        except FileNotFoundError:
            identities.append(None)
        else:
            if not info.st_ino:
                raise OSError(f"file identity unavailable: {path}")
            identities.append((info.st_dev, info.st_ino))
    return identities[0] is not None and identities[0] == identities[1]


class AuditConfigurationError(Exception):
    """F-109: the configured audit path cannot be used. Raised before any
    Runtime resource is constructed, so nothing is opened or created."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


AUDIT_DB_BLANK = "AUDIT_DB_BLANK"
AUDIT_DB_BLANK_MESSAGE = "JARVIS_AUDIT_DB must be nonblank"
AUDIT_DB_MEMORY_OR_URI = "AUDIT_DB_MEMORY_OR_URI"
AUDIT_DB_MEMORY_OR_URI_MESSAGE = (
    "JARVIS_AUDIT_DB must be a filesystem path, not ':memory:' or a 'file:' URI")
AUDIT_DB_NOT_ABSOLUTE = "AUDIT_DB_NOT_ABSOLUTE"
AUDIT_DB_NOT_ABSOLUTE_MESSAGE = (
    "JARVIS_AUDIT_DB must be an absolute path with no leading or trailing whitespace")

_WINDOWS_LETTER_DRIVE = re.compile(r"[A-Za-z]:")


def _is_absolute(raw: str, pathmod: Any = os.path) -> bool:
    """F-109 addendum A1: is ``raw`` an absolute path for the ``pathmod``
    flavour? Only ``ntpath`` takes the Windows branch; every other module
    takes the POSIX branch. Windows needs a letter drive or a
    ``\\\\server\\share`` UNC drive, and the ``\\\\?\\`` and ``\\\\.\\``
    prefixes are refused."""
    if pathmod is not ntpath:
        return bool(pathmod.isabs(raw))
    if not ntpath.isabs(raw):
        return False
    normalized = raw.replace("/", "\\")
    if normalized.startswith("\\\\?\\") or normalized.startswith("\\\\.\\"):
        return False
    drive = ntpath.splitdrive(raw)[0].replace("/", "\\")
    if _WINDOWS_LETTER_DRIVE.fullmatch(drive):
        return True
    if drive.startswith("\\\\"):
        parts = drive[2:].split("\\")
        return len(parts) == 2 and all(parts)
    return False


def _resolve_audit_db(data: str) -> str:
    """F-109: an absent JARVIS_AUDIT_DB selects the data-derived default. The
    effective value (override or default) is refused when it is blank, is
    ':memory:' or a 'file:' URI (any case), has leading or trailing
    whitespace, or is not absolute. Whitespace classification is used solely
    for rejection: an accepted value is returned verbatim."""
    audit_db = env("JARVIS_AUDIT_DB", os.path.join(data, "jarvis_audit.db"))
    if not audit_db.strip():
        raise AuditConfigurationError(AUDIT_DB_BLANK, AUDIT_DB_BLANK_MESSAGE)
    folded = audit_db.strip().casefold()
    if folded == ":memory:" or folded.startswith("file:"):
        raise AuditConfigurationError(AUDIT_DB_MEMORY_OR_URI, AUDIT_DB_MEMORY_OR_URI_MESSAGE)
    if audit_db != audit_db.strip():
        raise AuditConfigurationError(AUDIT_DB_NOT_ABSOLUTE, AUDIT_DB_NOT_ABSOLUTE_MESSAGE)
    if not _is_absolute(audit_db):
        raise AuditConfigurationError(AUDIT_DB_NOT_ABSOLUTE, AUDIT_DB_NOT_ABSOLUTE_MESSAGE)
    return audit_db


class StateConfigurationError(AuditConfigurationError):
    """F-144 / HALT path: a configured state path (JARVIS_DATA,
    JARVIS_SAFETY_DB, JARVIS_AUTONOMY_DB, JARVIS_HALT_FILE) cannot be used.
    A subclass of AuditConfigurationError, so every existing caller refuses
    it the same way. Raised before any Runtime resource is constructed."""


# (environment variable, code prefix) for each validated state path, in
# validation order.
STATE_PATH_VARIABLES = (
    ("JARVIS_DATA", "DATA"),
    ("JARVIS_SAFETY_DB", "SAFETY_DB"),
    ("JARVIS_AUTONOMY_DB", "AUTONOMY_DB"),
    ("JARVIS_HALT_FILE", "HALT_FILE"),
)
STATE_PATH_BLANK = "_BLANK"
STATE_PATH_MEMORY_OR_URI = "_MEMORY_OR_URI"
STATE_PATH_NOT_ABSOLUTE = "_NOT_ABSOLUTE"
STATE_PATH_BLANK_MESSAGE = "{name} must be nonblank"
STATE_PATH_MEMORY_OR_URI_MESSAGE = (
    "{name} must be a filesystem path, not ':memory:' or a 'file:' URI")
STATE_PATH_NOT_ABSOLUTE_MESSAGE = (
    "{name} must be an absolute path with no leading or trailing whitespace "
    "and no NUL character")
STATE_PATH_PREFLIGHT_BLOCKER = "state path not absolute: {name}"
# B6 x F-144 (review fix, diagnostic only): the stored value is None only
# because B6 never bound the switch or never opened the store. Still a
# blocker in the same place; only the text names the real state.
STATE_PATH_UNAVAILABLE_BLOCKER = "state path unavailable ({reason}): {name}"

# F-094 / P1 (P1-G0-design-v1, Council O2-P1-G1; owner Decisions 47-48):
# role-scoped preflight. Exactly two built-in role strings are recognized.
# The role is a per-call keyword argument supplied by trusted entry-point
# code only: it is never read from the environment, a payload, a step or
# stored on the Runtime. Only the literal reconciliation-sweep role drops
# the workspace-writable REQUIREMENT (the measured value is still
# reported); every other check is identical for every role.
PREFLIGHT_ROLE_FULL = "full"
PREFLIGHT_ROLE_RECONCILIATION_SWEEP = "reconciliation_sweep"
_PREFLIGHT_ROLE_REQUIRES_WORKSPACE_WRITABLE = {
    PREFLIGHT_ROLE_FULL: True,
    PREFLIGHT_ROLE_RECONCILIATION_SWEEP: False,
}
UNKNOWN_PREFLIGHT_ROLE_BLOCKER = "unknown preflight role"


def _validated_preflight_role(role: Any):
    """Return the role if it is exactly one of the built-in role strings,
    else None. No coercion: str subclasses, case variants, None, booleans,
    containers and other objects are all invalid."""
    if type(role) is str and role in _PREFLIGHT_ROLE_REQUIRES_WORKSPACE_WRITABLE:
        return role
    return None


def _resolve_state_path(name: str, value: Any, prefix: str) -> str:
    """F-144 / HALT path: refuse the EFFECTIVE value (override or derived
    default) of a state path, in F-109's order: blank or whitespace-only,
    then ':memory:' or a 'file:' URI (any case), then leading or trailing
    whitespace, then an embedded NUL, then not absolute. An accepted value
    is returned verbatim."""
    if not isinstance(value, str) or not value.strip():
        raise StateConfigurationError(
            prefix + STATE_PATH_BLANK, STATE_PATH_BLANK_MESSAGE.format(name=name))
    folded = value.strip().casefold()
    if folded == ":memory:" or folded.startswith("file:"):
        raise StateConfigurationError(
            prefix + STATE_PATH_MEMORY_OR_URI,
            STATE_PATH_MEMORY_OR_URI_MESSAGE.format(name=name))
    if value != value.strip():
        raise StateConfigurationError(
            prefix + STATE_PATH_NOT_ABSOLUTE,
            STATE_PATH_NOT_ABSOLUTE_MESSAGE.format(name=name))
    if "\x00" in value:
        raise StateConfigurationError(
            prefix + STATE_PATH_NOT_ABSOLUTE,
            STATE_PATH_NOT_ABSOLUTE_MESSAGE.format(name=name))
    if not _is_absolute(value):
        raise StateConfigurationError(
            prefix + STATE_PATH_NOT_ABSOLUTE,
            STATE_PATH_NOT_ABSOLUTE_MESSAGE.format(name=name))
    return value


class Runtime:
    """Everything the daemon needs, built from the environment."""

    def __init__(self) -> None:
        # F-109: refuse a blank audit path before either executable binding
        # or any Runtime resource constructor runs.
        home = env("JARVIS_HOME", "/srv/jarvis")
        data = env("JARVIS_DATA", os.path.join(home, "data"))
        audit_db = _resolve_audit_db(data)
        # F-144 / HALT path: refuse the effective (override or derived
        # default) state paths before any binding or constructor runs.
        data = _resolve_state_path("JARVIS_DATA", data, "DATA")
        safety_db = _resolve_state_path(
            "JARVIS_SAFETY_DB",
            env("JARVIS_SAFETY_DB", os.path.join(data, "jarvis_safety.db")), "SAFETY_DB")
        autonomy_db = _resolve_state_path(
            "JARVIS_AUTONOMY_DB",
            env("JARVIS_AUTONOMY_DB", os.path.join(data, "jarvis_autonomy.db")), "AUTONOMY_DB")
        halt_file = _resolve_state_path(
            "JARVIS_HALT_FILE", env("JARVIS_HALT_FILE", "/etc/jarvis/HALT"), "HALT_FILE")
        self.codex_executable = _codex_executable(os.environ.get("JARVIS_CODEX_BIN"))
        self.systemctl_executable = ExecutableBinding(os.environ.get("JARVIS_SYSTEMCTL_BIN"))
        self.home = home
        self.app = env("JARVIS_APP", os.path.join(self.home, "app"))
        self.workspace = env("JARVIS_WORKSPACE", os.path.join(self.home, "workspace"))
        self.data = data
        # B6: only an explicit override reaches KillSwitch (the fixed manifest
        # supplies the defaults, and any override that differs from it
        # latches). The override values below are the ones validated above
        # (_resolve_state_path returns an accepted value verbatim); an absent
        # variable stays None. self.halt_file is set from the bound switch.
        safety_db = safety_db if "JARVIS_SAFETY_DB" in os.environ else None
        halt_override = halt_file if "JARVIS_HALT_FILE" in os.environ else None

        self.kill_switch = KillSwitch(
            db_path=safety_db,
            halt_file=halt_override,
            _defer_status=True,
        )
        self.halt_file = self.kill_switch.halt_file
        protected_safety = safety_protected_paths(self.kill_switch.bound_paths)
        default_safety_db = os.path.join(self.data, "jarvis_safety.db")
        for db in dict.fromkeys((default_safety_db, safety_db)):
            if db:
                protected_safety.extend(db + suffix for suffix in ("", ".witness", *SIDECARS))
        if halt_override:
            protected_safety.append(halt_override)
        store_paths = [path + suffix for path in (autonomy_db, audit_db) for suffix in ("", *SIDECARS)]
        binding = self.kill_switch.binding_report()
        self._store_blocker = None
        if not binding["verified"]:
            self._store_blocker = f"safety binding unavailable at startup: {binding['detail']}"
        else:
            try:
                for path in (*store_paths, *audit_checkpoint_paths(audit_db)):
                    for target in protected_safety:
                        if _same_path(path, target):
                            reason = f"runtime store overlaps safety state: {path}"
                            self.kill_switch._latch(reason)
                            raise ValueError(reason)
            except OSError as exc:
                self._store_blocker = f"cannot verify runtime store separation: {exc}"
        # F-001/F-003/F-004 (Tranche 1): forbidden_absolute is no longer a
        # static 4-item literal. It is built from the classification
        # registry (security/protected_state_registry.py) so a newly-added
        # PROTECTED runtime artifact is covered here automatically, and the
        # audit checkpoint witness + lock file (F-003) are included alongside
        # the databases that were already here.
        forbidden_absolute = (
            audit_db,
            autonomy_db,
            *audit_checkpoint_paths(audit_db),
            *resolve_runtime_protected_paths(self.data),
        )
        self.scope_guard = ScopeGuard(
            repo_root=self.app,
            forbidden_absolute=forbidden_absolute,
            safety_paths=protected_safety,
        )
        self.autonomy = None
        self.audit = None
        if self._store_blocker is None:
            self.kill_switch.status()
            binding = self.kill_switch.binding_report()
            if not binding["verified"]:
                self._store_blocker = f"safety binding unavailable at startup: {binding['detail']}"
        if self._store_blocker:
            self.kill_switch._latch(self._store_blocker)
        else:
            self.autonomy = AutonomyDial(db_path=autonomy_db)
            self.audit = AuditLog(db_path=audit_db)
        self.recovery = RecoveryAuthorizer(
            pre_authorized=set(
                s.strip() for s in env("JARVIS_AUTORECOVER_SERVICES", "").split(",") if s.strip()
            ),
            radius=BlastRadius(
                max_distinct_services_per_window=int(env("JARVIS_BLAST_WIDTH", "2")),
                max_total_recoveries_per_window=int(env("JARVIS_BLAST_TOTAL", "4")),
            ),
        )

    # ------------------------------------------------------------- preflight

    def preflight(self, *, role: Any = PREFLIGHT_ROLE_FULL) -> Dict[str, Any]:
        """Go / no-go report.

        ``role`` (keyword-only, F-094 / P1) selects the resource profile:

        * ``"full"`` (the default; every caller except the sweep): workspace
          AND data must be writable.
        * ``"reconciliation_sweep"`` (only ``core.reconciliation_sweep.
          run_one_sweep`` passes this literal): data must be writable; the
          workspace-writable result is measured and reported but is not a
          blocker, because the Stage 9b unit confines the sweep to a
          read-only workspace.
        * anything else: refused with ``UNKNOWN_PREFLIGHT_ROLE_BLOCKER`` and
          the full resource requirements applied; it can never yield go.

        Every other check and blocker (state paths, executable binding, HALT,
        safety binding, kill switch and scope guard enforcement, audit chain,
        root, workspace topology, data writability) is identical for every
        role. ``autonomy_is_observe`` stays a reported diagnostic, not a
        blocker, exactly as before.
        """
        valid_role = _validated_preflight_role(role)
        require_workspace_writable = (
            True if valid_role is None
            else _PREFLIGHT_ROLE_REQUIRES_WORKSPACE_WRITABLE[valid_role])
        store_blocker = self._store_blocker
        status = (SafetyStatus(True, [HaltSource.FAIL_CLOSED], store_blocker)
                  if store_blocker else self.kill_switch.status())
        binding = self.kill_switch.binding_report()
        ks = self.kill_switch.enforcement_report()
        sg = self.scope_guard.enforcement_report()
        chain = self.audit.verify_chain() if self.audit is not None else {"reason": "store unopened"}
        level = self.autonomy.current() if self.autonomy is not None else None
        real_app = os.path.realpath(self.app)
        real_workspace = os.path.realpath(self.workspace)
        try:
            workspace_nested_under_app = (
                real_workspace != real_app
                and os.path.commonpath((real_app, real_workspace)) == real_app
            )
        except ValueError:
            workspace_nested_under_app = False

        checks = {
            "kill_switch_os_enforced": ks["os_enforced"],
            "scope_guard_os_enforced": sg["os_enforced"],
            "audit_chain_intact": chain.get("intact", False),
            "autonomy_is_observe": level is AutonomyLevel.OBSERVE,
            "workspace_nested_under_app": workspace_nested_under_app,
            "workspace_writable": os.access(self.workspace, os.W_OK),
            "data_writable": os.access(self.data, os.W_OK),
            "running_as_root": hasattr(os, "geteuid") and os.geteuid() == 0,
        }
        executable_reason = None
        codex_state = "REFUSED"
        try:
            self.codex_executable.verify()
            codex_state = ("DISABLED" if getattr(self.codex_executable, "disabled", False)
                           else "FD_BOUND")
            self.systemctl_executable.verify()
        except ExecutableRefusal as exc:
            executable_reason = exc.code
        checks["executable_identity_bound"] = executable_reason is None
        # F-144 / HALT path, defense in depth: re-test the stored effective
        # state paths (the values the gates actually use).
        # Review fix (B6 x F-144, diagnostic only): a value that is None
        # because B6 never bound the switch (no override supplied) or never
        # opened the autonomy store (startup blocker set) is still refused,
        # with the same count and verdict, but is reported as unavailable
        # rather than as a path misconfiguration. Any other value, including
        # a missing attribute on an opened store, is reported as before.
        safety_unbound = getattr(self.kill_switch, "bound_paths", True) is None
        autonomy_unopened = self.autonomy is None and bool(self._store_blocker)
        state_path_refusals = []
        for name, prefix, value, unavailable in (
            ("JARVIS_DATA", "DATA", getattr(self, "data", None), None),
            ("JARVIS_SAFETY_DB", "SAFETY_DB", getattr(self.kill_switch, "db_path", None),
             "safety binding unavailable" if safety_unbound else None),
            ("JARVIS_AUTONOMY_DB", "AUTONOMY_DB", getattr(self.autonomy, "db_path", None),
             "store not opened" if autonomy_unopened else None),
            ("JARVIS_HALT_FILE", "HALT_FILE", getattr(self, "halt_file", None), None),
            ("JARVIS_HALT_FILE", "HALT_FILE", getattr(self.kill_switch, "halt_file", None), None),
        ):
            try:
                _resolve_state_path(name, value, prefix)
            except StateConfigurationError:
                if name not in [n for n, _ in state_path_refusals]:
                    state_path_refusals.append(
                        (name, unavailable if value is None else None))
        checks["state_paths_absolute"] = not state_path_refusals
        blockers = []
        for name, unavailable in state_path_refusals:
            if unavailable:
                blockers.append(STATE_PATH_UNAVAILABLE_BLOCKER.format(reason=unavailable,
                                                                      name=name))
            else:
                blockers.append(STATE_PATH_PREFLIGHT_BLOCKER.format(name=name))
        if executable_reason:
            blockers.append(f"executable configuration: {executable_reason}")
        if status.halted:
            blockers.append(f"kill switch halted: {status.detail}")
        if not binding["verified"]:
            blockers.append(f"safety binding or restart block unverified: {binding['detail']}")
        if not checks["kill_switch_os_enforced"]:
            blockers.append(f"kill switch is advisory: {ks['verdict']}")
        if not checks["scope_guard_os_enforced"]:
            blockers.append(f"scope guard is advisory: {sg['verdict']}")
        if not checks["audit_chain_intact"]:
            blockers.append(f"audit chain: {chain.get('reason', 'unknown')}")
        if checks["running_as_root"]:
            blockers.append(
                "running as root: every file permission control above is void. "
                "Run as an unprivileged service user."
            )
        if not checks["workspace_nested_under_app"]:
            blockers.append(
                f"workspace not nested under app: {self.workspace} must be a strict "
                f"subtree of {self.app}"
            )
        if require_workspace_writable and not checks["workspace_writable"]:
            blockers.append(f"workspace not writable: {self.workspace}")
        if not checks["data_writable"]:
            blockers.append(f"data not writable: {self.data}")
        if valid_role is None:
            blockers.append(UNKNOWN_PREFLIGHT_ROLE_BLOCKER)

        return {
            "go": not blockers,
            "checks": checks,
            "blockers": blockers,
            "role": valid_role,
            "role_valid": valid_role is not None,
            "resource_requirements": {
                "workspace_writable": require_workspace_writable,
                "data_writable": True,
            },
            "executable_security": {
                "mode": "FD_BOUND" if executable_reason is None else "REFUSED",
                "residual_risk": ("ROOT_OR_MOUNT_REPLACEMENT" if executable_reason is None
                                  else "NONE_EXECUTED"),
                "codex": codex_state,
            },
            "autonomy": level.name if level is not None else "UNAVAILABLE",
            "halted": status.halted,
            "kill_switch": ks,
            "scope_guard": sg,
            "safety_binding": binding,
        }


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "preflight"

    try:
        rt = Runtime()
    except AuditConfigurationError as exc:
        # F-109: a typed configuration refusal. No resource was constructed,
        # so no HALT state was measured and none is claimed.
        print(f"STARTUP BLOCKED [{exc.code}]: {exc.message}")
        return 1
    except Exception as exc:
        # Fail closed at the outermost boundary too: a missing data
        # directory, an unwritable path, or any other error constructing the
        # runtime must report a clear go=False/halted verdict, never
        # propagate as an unhandled traceback -- the same "any read error,
        # missing file, or permission failure causes the gate to report
        # HALT/DENIED, never to continue" invariant every other H0 gate here
        # already holds.
        print(f"halted:   True  (runtime construction failed: {exc})")
        print("\nBLOCKERS:")
        print(f"  - could not construct Runtime: {type(exc).__name__}: {exc}")
        print("\nDo not start the daemon until this is resolved.")
        return 1

    if cmd == "status" and rt.audit is not None:
        st = rt.kill_switch.status()
        print(f"halted:   {st.halted}  ({st.detail})")
        print(f"autonomy: {rt.autonomy.current().name}")
        print(f"audit:    {rt.audit.verify_chain()}")
        return 0

    report = rt.preflight()
    print(f"halted:   {report['halted']}")
    print(f"autonomy: {report['autonomy']}")
    binding = report["safety_binding"]
    print(f"safety binding verified: {binding['verified']}")
    print(f"restart block: {binding['restart_block']} (service enforcement unverified)")
    codex_state = report.get("executable_security", {}).get("codex")
    if codex_state == "DISABLED":
        print("codex dispatch: DISABLED (every Codex dispatch path refuses)")
    elif codex_state == "FD_BOUND":
        print("codex dispatch: BOUND")
    else:
        codex_code = next((b.split(": ", 1)[1] for b in report["blockers"]
                           if b.startswith("executable configuration: ")), "UNKNOWN")
        print(f"codex dispatch: REFUSED ({codex_code})")
    print()
    for name, ok in report["checks"].items():
        mark = "ok  " if (ok if name != "running_as_root" else not ok) else "FAIL"
        print(f"  [{mark}] {name} = {ok}")
    if report["blockers"]:
        print("\nBLOCKERS:")
        for b in report["blockers"]:
            print(f"  - {b}")
        print("\nDo not start the daemon until these are resolved.")
        return 1
    print("\nPreflight passed. All known protected paths passed writability checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
