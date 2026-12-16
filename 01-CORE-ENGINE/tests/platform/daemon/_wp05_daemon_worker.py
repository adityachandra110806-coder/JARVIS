"""TEST-ONLY helper process for the WP-05 controller-death test (review F-1).

Run by tests/platform/daemon/test_halt_watcher_wp05.py as a SEPARATE process, so the test can
kill a real daemon hard (TerminateProcess / SIGKILL) in the middle of a mission step and then
look at what the next start does. Never imported by production code.

    python _wp05_daemon_worker.py run   <dir>   daemon loop; its one mission runs a long child
                                                that starts a long grandchild (pids -> pids.txt)
    python _wp05_daemon_worker.py start <dir>   the NEXT start: start() + one tick + stop();
                                                prints one JSON line; exit 3 = refused (halted)

Layout under <dir> (made by the test): s.db + halt/HALT (kill switch; enrolled by the test's
b6_binding fixture), au.db (audit), queue.db, tracked_procs.jsonl, parent.py, pids.txt.
With B6 in the tree the kill switch needs the same TEST-ONLY emulated binding the test process
uses (tests/_cp0708_service_worker.emulate, process-local, on the EXISTING enrollment: nothing
is re-enrolled or re-armed here, so a trip made before this process started is still read).
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ENGINE = Path(__file__).resolve().parents[3]            # 01-CORE-ENGINE
sys.path.insert(0, str(ENGINE))


def main(argv) -> int:
    action, root = argv[0], Path(argv[1])
    from tests.platform._b6_test_binding import b6_present
    if b6_present():
        from pytest import MonkeyPatch
        from tests._cp0708_service_worker import emulate
        emulate(root / "halt", MonkeyPatch())            # TEST-ONLY; lives as long as this process

    from core.audit_log import AuditLog
    from core.safety import KillSwitch
    from jarvis_platform.daemon import JarvisDaemon, MissionQueue, procs
    from jarvis_platform.daemon.daemon import DaemonHaltedAtStart
    from jarvis_platform.daemon.procs import HaltWatcher
    from jarvis_platform.tools import _common

    _common.configure_workspace_root(str(root))
    rt = SimpleNamespace(kill_switch=KillSwitch(str(root / "s.db"), str(root / "halt" / "HALT")),
                         audit=AuditLog(str(root / "au.db")), data=str(root))
    rt.preflight = lambda: {"blockers": []}              # injected: this host is ADVISORY
    queue = MissionQueue(str(root / "queue.db"))
    procs.configure_ledger(str(root / "tracked_procs.jsonl"))   # what build_daemon wires

    class Engine:
        def create(self, goal):
            return "mis_DEATH"

        def run(self, mid):
            (root / "ran.txt").open("a").write(f"{action} {os.getpid()}\n")
            procs.set_current_task(mid)                 # what MissionEngine.run does per step
            _common.run_cmd([sys.executable, str(root / "parent.py"), str(root / "pids.txt")],
                            timeout=120)
            return SimpleNamespace(state=SimpleNamespace(value="FAILED"), reason="step failed")

    d = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, poll_interval=0.05,
                     preflight=rt.preflight, halt_watcher=HaltWatcher(rt, 1.0, queue=queue))
    if action == "run":
        from tests.platform._provenance import seed   # JV-SEC-107: an audited submission
        seed(queue, "long running step", audit=rt.audit)
        (root / "daemon.pid.tmp").write_text(str(os.getpid()))
        os.replace(root / "daemon.pid.tmp", root / "daemon.pid")
        d.run(install_signals=False, hold_on_halt=True)
        return 0
    if action == "start":
        try:
            res = d.run_once()
        except DaemonHaltedAtStart as exc:
            print(json.dumps({"refused": str(exc), "halted": rt.kill_switch.status().halted}))
            return 3
        print(json.dumps({"refused": None, "ran": res["ran"], "halted": res["halted"]}, default=str))
        return 0
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
