"""Owner decision 6 (Aditya, 2026-12-10): the objection log is ON by default, can be turned off with
JARVIS_OBJECTION_LOG, and when it is off the reason is visible -- never a silent fallback."""
from __future__ import annotations

from jarvis_platform.__main__ import build_objection_hook, objection_status
from jarvis_platform.daemon import DaemonState


def test_on_by_default(tmp_path):
    hook = build_objection_hook(str(tmp_path), env={})
    assert hook.log is not None
    assert objection_status(hook) == "ON"


def test_setting_turns_it_off_visibly(tmp_path):
    for value in ("0", "off", "OFF", " false "):
        hook = build_objection_hook(str(tmp_path), env={"JARVIS_OBJECTION_LOG": value})
        assert hook.log is None
        assert objection_status(hook) == "OFF (disabled by JARVIS_OBJECTION_LOG)"


def test_open_failure_is_reported_not_silent(tmp_path):
    blocker = tmp_path / "objections"
    blocker.write_text("a file where the log directory must go")
    hook = build_objection_hook(str(tmp_path), env={})
    status = objection_status(hook)
    if hook.log is None:
        assert status.startswith("OFF (could not open the log: ")
    else:  # a platform where the kernel log tolerates this layout: then it must say ON
        assert status == "ON"


def test_status_snapshot_carries_it():
    st = DaemonState()
    st.objection_log = "OFF (disabled by JARVIS_OBJECTION_LOG)"
    assert st.snapshot()["objection_log"] == "OFF (disabled by JARVIS_OBJECTION_LOG)"


def test_daemon_start_writes_an_audit_row_when_off():
    from jarvis_platform.daemon import daemon as dmod

    rows = []

    class _Audit:
        def record_authorization(self, cid, decision, reason, actor=None):
            rows.append((decision, reason))

    class _KS:
        def status(self):
            return type("S", (), {"halted": False})()

    class _Rt:
        audit = _Audit()
        kill_switch = _KS()

    class _Queue:
        def interrupt_running(self, why):
            return 0

        def counts(self):
            return {}

        def head(self, n=5):
            return []

    st = DaemonState()
    st.objection_log = "OFF (disabled by JARVIS_OBJECTION_LOG)"
    d = dmod.JarvisDaemon(rt=_Rt(), engine=None, queue=_Queue(), state=st,
                          preflight=lambda: {"ok": True, "blockers": []})
    try:
        d.start()
    except Exception:
        pass  # the test doubles may not satisfy every later start step; the row must already exist
    assert any(r[1].startswith("daemon.objection_log_off: OFF (disabled by JARVIS_OBJECTION_LOG)") for r in rows)
