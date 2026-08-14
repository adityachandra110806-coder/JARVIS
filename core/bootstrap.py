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
from core.safety import KillSwitch
from security.scope_guard import ScopeGuard


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Runtime:
    """Everything the daemon needs, built from the environment."""

    def __init__(self) -> None:
        self.home = env("JARVIS_HOME", "/srv/jarvis")
        self.app = env("JARVIS_APP", os.path.join(self.home, "app"))
        self.workspace = env("JARVIS_WORKSPACE", os.path.join(self.home, "workspace"))
        self.data = env("JARVIS_DATA", os.path.join(self.home, "data"))
        self.halt_file = env("JARVIS_HALT_FILE", "/etc/jarvis/HALT")

        self.kill_switch = KillSwitch(
            db_path=env("JARVIS_SAFETY_DB", os.path.join(self.data, "jarvis_safety.db")),
            halt_file=self.halt_file,
        )
        self.autonomy = AutonomyDial(
            db_path=env("JARVIS_AUTONOMY_DB", os.path.join(self.data, "jarvis_safety.db"))
        )
        self.scope_guard = ScopeGuard(repo_root=self.app)
        self.audit = AuditLog(
            db_path=env("JARVIS_AUDIT_DB", os.path.join(self.data, "jarvis_audit.db"))
        )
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
        ks = self.kill_switch.enforcement_report()
        sg = self.scope_guard.enforcement_report()
        chain = self.audit.verify_chain()
        level = self.autonomy.current()

        checks = {
            "kill_switch_os_enforced": ks["os_enforced"],
            "scope_guard_os_enforced": sg["os_enforced"],
            "audit_chain_intact": chain.get("intact", False),
            "autonomy_is_observe": level is AutonomyLevel.OBSERVE,
            "workspace_writable": os.access(self.workspace, os.W_OK),
            "data_writable": os.access(self.data, os.W_OK),
            "running_as_root": hasattr(os, "geteuid") and os.geteuid() == 0,
        }
        blockers = []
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
        if not checks["workspace_writable"]:
            blockers.append(f"workspace not writable: {self.workspace}")

        return {
            "go": not blockers,
            "checks": checks,
            "blockers": blockers,
            "autonomy": level.name,
            "halted": self.kill_switch.status().halted,
            "kill_switch": ks,
            "scope_guard": sg,
        }


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "preflight"
    rt = Runtime()

    if cmd == "status":
        st = rt.kill_switch.status()
        print(f"halted:   {st.halted}  ({st.detail})")
        print(f"autonomy: {rt.autonomy.current().name}")
        print(f"audit:    {rt.audit.verify_chain()}")
        return 0

    report = rt.preflight()
    print(f"halted:   {report['halted']}")
    print(f"autonomy: {report['autonomy']}")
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
    print("\nPreflight passed. Controls are OS-enforced.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
