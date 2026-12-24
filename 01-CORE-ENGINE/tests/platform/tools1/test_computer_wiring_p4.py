"""build_daemon hands computer control the runtime's own kill switch (owner decision 9 follow-up)."""
from __future__ import annotations

import os


def test_build_daemon_binds_runtime_kill_switch(tmp_path, monkeypatch):
    for k, v in {
        "JARVIS_HOME": tmp_path, "JARVIS_DATA": tmp_path / "data", "JARVIS_WORKSPACE": tmp_path / "ws",
        "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT", "JARVIS_SAFETY_DB": tmp_path / "data" / "s.db",
        "JARVIS_AUTONOMY_DB": tmp_path / "data" / "a.db", "JARVIS_AUDIT_DB": tmp_path / "data" / "au.db",
    }.items():
        monkeypatch.setenv(k, str(v))
    for d in ("data", "ws", "halt"):
        os.makedirs(tmp_path / d, exist_ok=True)
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    from jarvis_platform import __main__ as M
    from jarvis_platform.tools import computer
    d = M.build_daemon()
    assert computer._KS is d.rt.kill_switch
