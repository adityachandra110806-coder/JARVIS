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

import os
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
from security.exec_verify import ExecutableBinding, ExecutableRefusal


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


class Runtime:
    """Everything the daemon needs, built from the environment."""

    def __init__(self) -> None:
        self.codex_executable = ExecutableBinding(os.environ.get("JARVIS_CODEX_BIN"))
        self.systemctl_executable = ExecutableBinding(os.environ.get("JARVIS_SYSTEMCTL_BIN"))
        self.home = env("JARVIS_HOME", "/srv/jarvis")
        self.app = env("JARVIS_APP", os.path.join(self.home, "app"))
        self.workspace = env("JARVIS_WORKSPACE", os.path.join(self.home, "workspace"))
        self.data = env("JARVIS_DATA", os.path.join(self.home, "data"))
        safety_db = os.environ.get("JARVIS_SAFETY_DB")
        halt_override = os.environ.get("JARVIS_HALT_FILE")
        autonomy_db = env("JARVIS_AUTONOMY_DB", os.path.join(self.data, "jarvis_autonomy.db"))
        audit_db = env("JARVIS_AUDIT_DB", os.path.join(self.data, "jarvis_audit.db"))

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

    def preflight(self) -> Dict[str, Any]:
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
        try:
            self.codex_executable.verify()
            self.systemctl_executable.verify()
        except ExecutableRefusal as exc:
            executable_reason = exc.code
        checks["executable_identity_bound"] = executable_reason is None
        blockers = []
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
        if not checks["workspace_writable"]:
            blockers.append(f"workspace not writable: {self.workspace}")
        if not checks["data_writable"]:
            blockers.append(f"data not writable: {self.data}")

        return {
            "go": not blockers,
            "checks": checks,
            "blockers": blockers,
            "executable_security": {
                "mode": "FD_BOUND" if executable_reason is None else "REFUSED",
                "residual_risk": ("ROOT_OR_MOUNT_REPLACEMENT" if executable_reason is None
                                  else "NONE_EXECUTED"),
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
