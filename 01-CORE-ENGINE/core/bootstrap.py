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
from core.objection_entrypoint import ObjectionLog, objection_store_report
from core.recovery_authorization import BlastRadius, RecoveryAuthorizer
from core.safety import KillSwitch
from security.protected_state_registry import (
    audit_checkpoint_paths,
    resolve_runtime_protected_paths,
)
from security.scope_guard import ScopeGuard
from security.exec_verify import ExecutableBinding, ExecutableRefusal


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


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
        self.codex_executable = ExecutableBinding(os.environ.get("JARVIS_CODEX_BIN"))
        self.systemctl_executable = ExecutableBinding(os.environ.get("JARVIS_SYSTEMCTL_BIN"))
        self.home = home
        self.app = env("JARVIS_APP", os.path.join(self.home, "app"))
        self.workspace = env("JARVIS_WORKSPACE", os.path.join(self.home, "workspace"))
        self.data = data
        self.halt_file = halt_file
        # F-002 Track 2B: the ObjectionLog store location. Only the path is
        # bound here; nothing is created or opened (see open_objection_log).
        self.objections_dir = os.path.join(data, "objections")
        self._objection_log = None

        self.kill_switch = KillSwitch(
            db_path=safety_db,
            halt_file=self.halt_file,
        )
        self.autonomy = AutonomyDial(db_path=autonomy_db)
        # F-001/F-003/F-004 (Tranche 1): forbidden_absolute is no longer a
        # static 4-item literal. It is built from the classification
        # registry (security/protected_state_registry.py) so a newly-added
        # PROTECTED runtime artifact is covered here automatically, and the
        # audit checkpoint witness + lock file (F-003) are included alongside
        # the databases that were already here.
        forbidden_absolute = (
            safety_db,
            audit_db,
            autonomy_db,
            self.halt_file,
            *audit_checkpoint_paths(audit_db),
            *resolve_runtime_protected_paths(self.data),
        )
        self.scope_guard = ScopeGuard(
            repo_root=self.app,
            forbidden_absolute=forbidden_absolute,
        )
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

    # ------------------------------------------------------------- objections

    def open_objection_log(self) -> ObjectionLog:
        """F-002 Track 2B: LAZY, cached ObjectionLog for an independent
        recording caller (core/objection_entrypoint.py).

        Never called by __init__, status, preflight, supervision or
        reconciliation: constructing the log creates its store, takes its
        checkpoint lock and fsyncs, and recording must never delay an action.
        """
        if self._objection_log is None:
            self._objection_log = ObjectionLog(self.objections_dir)
        return self._objection_log

    def _objection_log_report(self) -> str:
        """Non-blocking preflight report: 'absent', 'intact' or 'broken: <reason>'.

        Read-only and lock-free (see objection_store_report): it never creates
        the store and never constructs the ObjectionLog.
        """
        directory = getattr(self, "objections_dir", None)
        if not isinstance(directory, str):
            return "broken: objections_dir not bound"
        return objection_store_report(directory)

    # ------------------------------------------------------------- preflight

    def preflight(self) -> Dict[str, Any]:
        ks = self.kill_switch.enforcement_report()
        sg = self.scope_guard.enforcement_report()
        chain = self.audit.verify_chain()
        level = self.autonomy.current()
        status = self.kill_switch.status()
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
        try:
            self.codex_executable.verify()
            self.systemctl_executable.verify()
        except ExecutableRefusal as exc:
            executable_reason = exc.code
        checks["executable_identity_bound"] = executable_reason is None
        # F-144 / HALT path, defense in depth: re-test the stored effective
        # state paths (the values the gates actually use).
        state_path_refusals = []
        for name, prefix, value in (
            ("JARVIS_DATA", "DATA", getattr(self, "data", None)),
            ("JARVIS_SAFETY_DB", "SAFETY_DB", getattr(self.kill_switch, "db_path", None)),
            ("JARVIS_AUTONOMY_DB", "AUTONOMY_DB", getattr(self.autonomy, "db_path", None)),
            ("JARVIS_HALT_FILE", "HALT_FILE", getattr(self, "halt_file", None)),
            ("JARVIS_HALT_FILE", "HALT_FILE", getattr(self.kill_switch, "halt_file", None)),
        ):
            try:
                _resolve_state_path(name, value, prefix)
            except StateConfigurationError:
                if name not in state_path_refusals:
                    state_path_refusals.append(name)
        checks["state_paths_absolute"] = not state_path_refusals
        blockers = []
        for name in state_path_refusals:
            blockers.append(STATE_PATH_PREFLIGHT_BLOCKER.format(name=name))
        if executable_reason:
            blockers.append(f"executable configuration: {executable_reason}")
        if status.halted:
            blockers.append(f"kill switch halted: {status.detail}")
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
        if not checks["workspace_writable"]:
            blockers.append(f"workspace not writable: {self.workspace}")
        if not checks["data_writable"]:
            blockers.append(f"data not writable: {self.data}")
        # F-002 Track 2B: report only. Objection integrity is NOT a preflight
        # blocker (that would be an owner decision); it never changes "go".
        try:
            objection_log = self._objection_log_report()
        except Exception as exc:
            objection_log = f"broken: {type(exc).__name__}"

        return {
            "go": not blockers,
            "checks": checks,
            "blockers": blockers,
            "executable_security": {
                "mode": "FD_BOUND" if executable_reason is None else "REFUSED",
                "residual_risk": ("ROOT_OR_MOUNT_REPLACEMENT" if executable_reason is None
                                  else "NONE_EXECUTED"),
            },
            "autonomy": level.name,
            "halted": status.halted,
            "kill_switch": ks,
            "scope_guard": sg,
            "objection_log": objection_log,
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

    if cmd == "status":
        st = rt.kill_switch.status()
        print(f"halted:   {st.halted}  ({st.detail})")
        print(f"autonomy: {rt.autonomy.current().name}")
        print(f"audit:    {rt.audit.verify_chain()}")
        return 0

    report = rt.preflight()
    print(f"halted:   {report['halted']}")
    print(f"autonomy: {report['autonomy']}")
    print(f"objection_log: {report.get('objection_log')}  (report only, not a blocker)")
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
