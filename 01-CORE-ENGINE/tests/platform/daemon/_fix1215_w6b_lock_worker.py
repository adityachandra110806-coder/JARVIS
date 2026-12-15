"""TEST-ONLY helper process for the JV-REL-1053 R-1 two-process test
(tests/platform/daemon/test_fix1215_w6b_instance_lock.py). Never imported by production code.

    python _fix1215_w6b_lock_worker.py hold  <dir>   the FIRST daemon: start(), then put itself
                                                     mid-mission (one RUNNING queue row, one
                                                     RUNNING and one REVISING mission of its own),
                                                     write <dir>/ready, wait for <dir>/stop,
                                                     stop(), write <dir>/stopped. Exit 0.
    python _fix1215_w6b_lock_worker.py start <dir>   ANOTHER daemon on the same directory:
                                                     start() and, when it started, stop(). Prints
                                                     one JSON line. Exit 0 = started, 2 = refused.

Layout under <dir>: queue.db, missions.db, audit-<pid>.txt (the audit rows this process wrote).
The runtime is an in-process double (no kill switch, no kernel preflight): the test is about the
OS lock between two real processes, nothing else.
"""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ENGINE = Path(__file__).resolve().parents[3]            # 01-CORE-ENGINE
sys.path.insert(0, str(ENGINE))


def main(argv) -> int:
    action, root = argv[0], Path(argv[1])
    from jarvis_platform.daemon import DaemonRefused, JarvisDaemon, MissionQueue
    from jarvis_platform.mission import MissionState, MissionStore

    rows = []

    class Rt:
        kill_switch = SimpleNamespace(status=lambda: SimpleNamespace(halted=False, detail=""))

        def preflight(self):
            return {"blockers": []}

        def record_authorization(self, corr, decision, reason, actor=None):
            rows.append([decision, reason])
            (root / f"audit-{os.getpid()}.txt").write_text(json.dumps(rows), encoding="utf-8")

    rt = Rt()
    rt.audit = rt
    queue = MissionQueue(str(root / "queue.db"))
    store = MissionStore(str(root / "missions.db"))
    d = JarvisDaemon(rt=rt, engine=SimpleNamespace(store=store), queue=queue,
                     sleep=lambda s: None,
                     engine_report=lambda: {"status": "OK", "advisory": False})
    try:
        d.start()
    except DaemonRefused as exc:
        print(json.dumps({"started": False, "refused": str(exc), "kind": type(exc).__name__}))
        return 2
    if action == "start":
        d.stop()
        print(json.dumps({"started": True, "refused": None, "kind": None}))
        return 0
    if action == "hold":
        # this daemon is now "in the middle of a mission": what a second start must not touch
        queue.enqueue("live task")
        queue.enqueue("waiting task")
        item = queue.claim_next()                                   # -> RUNNING
        for mid, state in (("m_live_running", MissionState.RUNNING),
                           ("m_live_revising", MissionState.REVISING)):
            store.create(mid, f"goal {mid}", f"cor-{mid}")
            store.update(mid, state=state, reason="live")
            store.set_owner(mid, "daemon")
        queue.set_mission(item.id, "m_live_running")
        (root / "ready").write_text(str(os.getpid()), encoding="utf-8")
        deadline = time.monotonic() + 120
        while not (root / "stop").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        d.stop()
        (root / "stopped").write_text("1", encoding="utf-8")
        return 0
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
