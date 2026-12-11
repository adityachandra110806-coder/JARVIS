"""AUD-1211-017 / AUD-1211-022 (roadmap WP-00c, Owner Decision 39).

017: when the daemon is refused because the kill switch is already halted (for example a host
     that halts at build because nothing is provisioned), the state snapshot and /api/state used
     to show `preflight_blockers: []` although the preflight lists blockers. They now carry the
     real list. The refusal itself is unchanged (still "halted", exit code 3).
022: when an in-process test/sim caller replaced the daemon's preflight, the lifecycle audit row
     said "strict preflight passed". It now says a waiver was used and names it. No production
     path can replace the preflight (asserted below).
"""
import inspect
import json
import os
import threading
import urllib.request
from types import SimpleNamespace

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.api import server as S
from jarvis_platform.daemon import DaemonRefused, JarvisDaemon, MissionQueue
from jarvis_platform.daemon import daemon as D
from jarvis_platform.daemon.daemon import DaemonHaltedAtStart

TOK = "t" * 40
SEVEN = [f"blocker {i}" for i in range(7)]


class Audit:
    def __init__(self):
        self.rows = []

    def record_authorization(self, corr, decision, reason, actor="x"):
        self.rows.append((decision, reason, actor))


class FakeRt:
    def __init__(self, blockers=(), halted=False, preflight_raises=None):
        self.blockers, self.halted, self.preflight_raises = list(blockers), halted, preflight_raises
        self.kill_switch, self.audit, self.preflight_calls = self, Audit(), 0

    def status(self):
        return SimpleNamespace(halted=self.halted, detail="")

    def preflight(self):
        self.preflight_calls += 1
        if self.preflight_raises is not None:
            raise self.preflight_raises
        return {"blockers": list(self.blockers)}


def mk(rt, tmp_path=None, **kw):
    snap = str(tmp_path / "daemon_state.json") if tmp_path is not None else None
    return JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), sleep=lambda s: None,
                        snapshot_path=snap, **kw)


def reasons(rt, event):
    return [r for _d, r, _a in rt.audit.rows if r.startswith(f"daemon.{event}")]


# ------------------------------------------------------------------ AUD-1211-017
def test_halted_at_start_keeps_the_real_blockers_in_state_and_snapshot(tmp_path):
    rt = FakeRt(blockers=SEVEN, halted=True)
    d = mk(rt, tmp_path)
    with pytest.raises(DaemonHaltedAtStart):
        d.start()
    assert d.state.preflight_blockers == SEVEN
    snap = json.loads((tmp_path / "daemon_state.json").read_text(encoding="utf-8"))
    assert snap["phase"] == "halted" and snap["halted"] is True
    assert snap["preflight_blockers"] == SEVEN
    assert M.status_exit_code(json.dumps(snap)) == M.EXIT_HALTED       # still "halted", not "refused"
    assert d.mission_refusal().startswith("halted")
    # the audited refusal reason is unchanged
    assert reasons(rt, "refused") == ["daemon.refused: kill switch is halted"]
    assert rt.preflight_calls == 1


def test_halted_at_start_with_a_failing_preflight_shows_that_as_the_blocker(tmp_path):
    rt = FakeRt(halted=True, preflight_raises=OSError("no store"))
    d = mk(rt, tmp_path)
    with pytest.raises(DaemonHaltedAtStart):
        d.start()
    assert d.state.preflight_blockers == ["preflight failed: OSError"]


def test_halted_and_no_other_blocker_stays_an_empty_list_and_still_refuses():
    rt = FakeRt(halted=True)
    d = mk(rt)
    with pytest.raises(DaemonHaltedAtStart):
        d.start()
    assert d.state.preflight_blockers == []
    assert d.mission_refusal().startswith("halted")


def test_refused_start_still_lists_blockers_and_is_not_halted(tmp_path):
    rt = FakeRt(blockers=SEVEN)
    d = mk(rt, tmp_path)
    with pytest.raises(DaemonRefused) as exc:
        d.start()
    assert not isinstance(exc.value, DaemonHaltedAtStart)
    snap = json.loads((tmp_path / "daemon_state.json").read_text(encoding="utf-8"))
    assert snap["phase"] == "refused" and snap["preflight_blockers"] == SEVEN


def test_malformed_preflight_report_is_a_blocker_not_a_pass():
    rt = FakeRt()
    rt.preflight = lambda: ["not", "a", "mapping"]
    d = mk(rt)
    with pytest.raises(DaemonRefused):
        d.start()
    assert d.state.preflight_blockers == ["preflight failed: AttributeError"]


def test_api_state_shows_the_blockers_of_a_daemon_halted_at_start():
    rt = FakeRt(blockers=SEVEN, halted=True)
    d = mk(rt)
    with pytest.raises(DaemonHaltedAtStart):
        d.authorize_missions()                      # the standalone `api` path
    srv = make_server(ApiContext(rt=rt, token=TOK, state=d.state, mission_gate=d.mission_refusal),
                      "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/state",
                                     headers={"X-Jarvis-Token": TOK})
        with urllib.request.urlopen(req, timeout=10) as r:
            st = json.loads(r.read())
    finally:
        srv.shutdown()
        srv.server_close()
    assert st["daemon"] == "halted" and st["halted"] is True
    assert st["preflight_blockers"] == SEVEN
    assert st["missions_blocked"].startswith("halted")


@pytest.fixture
def unprovisioned_env(tmp_path, monkeypatch):
    """A real Runtime environment with NO B6 binding (nothing emulated): the audit's R2c/R3.3
    host, where the kill switch reads halted from the moment the Runtime is built."""
    app = tmp_path / "app"
    (app / "workspace").mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN",
              "JARVIS_CODEX_BIN", "JARVIS_SYSTEMCTL_BIN"):
        monkeypatch.delenv(k, raising=False)
    return SimpleNamespace(tmp=tmp_path, data=data)


def test_real_runtime_halted_at_build_reports_real_preflight_blockers(unprovisioned_env):
    d, ctx, refusal = S.standalone_context()        # real Runtime, real preflight, nothing patched
    assert d._preflight is None                     # production wiring injects no replacement
    if not d._halted():
        pytest.skip("this host verified a kill-switch binding without provisioning; "
                    "the halted-at-build case cannot be produced here")
    assert refusal == "kill switch is halted; operator action required"
    real = [str(b) for b in d.rt.preflight()["blockers"]]
    assert real and d.state.preflight_blockers == real
    assert any(b.startswith("executable configuration: ") for b in real)   # CODEX/SYSTEMCTL bins unset
    snap = d.state.snapshot()
    assert snap["phase"] == "halted" and snap["preflight_blockers"] == real
    srv = S.make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/state",
                                     headers={"X-Jarvis-Token": ctx.token})
        with urllib.request.urlopen(req, timeout=10) as r:
            st = json.loads(r.read())
    finally:
        srv.shutdown()
        srv.server_close()
    assert st["daemon"] == "halted" and st["halted"] is True and st["preflight_blockers"] == real
    # the standalone api never writes the daemon's snapshot file
    assert not os.path.exists(os.path.join(str(unprovisioned_env.data), "daemon_state.json"))


# ------------------------------------------------------------------ AUD-1211-022
def test_unreplaced_preflight_row_still_says_strict_preflight_passed():
    rt = FakeRt()
    d = mk(rt)
    d.start()
    # Phase 4 wiring: the row also records the container-engine check ("; sandbox engine <status>")
    (row,) = reasons(rt, "started")
    assert row.startswith("daemon.started: strict preflight passed; sandbox engine ")
    rt2 = FakeRt()
    mk(rt2).authorize_missions()
    assert reasons(rt2, "api_authorized") == [
        "daemon.api_authorized: standalone api: strict preflight passed"]


def host_os_waiver():
    return {"blockers": []}


def test_replaced_preflight_row_records_the_waiver_and_its_name():
    rt = FakeRt(blockers=["kill switch is advisory: x"])
    d = mk(rt, preflight=host_os_waiver)
    d.start()
    (row,) = reasons(rt, "started")
    assert "strict preflight passed" not in row
    assert "PREFLIGHT WAIVER (test/sim only)" in row and "'host_os_waiver'" in row
    assert "strict kernel preflight NOT confirmed" in row
    assert rt.audit.rows[0][0] == "allow"           # decision unchanged; only the wording differs
    assert rt.preflight_calls == 0


def test_waiver_name_attribute_wins_and_a_lambda_is_still_named():
    rt = FakeRt()
    fn = lambda: {"blockers": []}                   # noqa: E731
    fn.waiver_name = "lab waiver 7"
    d = mk(rt)
    d._preflight = fn                               # the attribute route sim code uses
    d.start()
    assert "'lab waiver 7'" in reasons(rt, "started")[0]
    rt2 = FakeRt()
    mk(rt2, preflight=lambda: {"blockers": []}).start()
    row = reasons(rt2, "started")[0]
    assert "PREFLIGHT WAIVER" in row and "<lambda>" in row


def test_waiver_name_cannot_inject_control_characters_or_grow_the_row():
    rt = FakeRt()
    fn = lambda: {"blockers": []}                   # noqa: E731
    fn.waiver_name = "x\nINTENT forged\x00" + "y" * 5000
    mk(rt, preflight=fn).start()
    row = reasons(rt, "started")[0]
    assert "\n" not in row and "\x00" not in row and len(row) <= 500


def test_standalone_api_row_records_the_waiver_too():
    rt = FakeRt()
    mk(rt, preflight=host_os_waiver).authorize_missions()
    (row,) = reasons(rt, "api_authorized")
    assert row.startswith("daemon.api_authorized: standalone api: PREFLIGHT WAIVER")
    assert "'host_os_waiver'" in row and "strict preflight passed" not in row


def test_a_waiver_that_reports_blockers_still_refuses():
    rt = FakeRt()
    d = mk(rt, preflight=lambda: {"blockers": ["audit chain: broken"]})
    with pytest.raises(DaemonRefused):
        d.start()
    assert reasons(rt, "started") == []
    assert reasons(rt, "refused") == ["daemon.refused: preflight blockers: audit chain: broken"]


def test_no_production_path_can_replace_the_preflight():
    # build_daemon (the only production constructor) takes no preflight and passes none; the CLI
    # refuses unknown flags; no environment variable is read by the daemon module for this.
    assert set(inspect.signature(M.build_daemon).parameters) == {"dispatcher"}
    main_src = inspect.getsource(M)
    assert "preflight=" not in main_src and "_preflight" not in main_src
    assert "waiver_name" not in main_src
    daemon_src = inspect.getsource(D)
    assert "os.environ" not in daemon_src and "getenv" not in daemon_src
    assert M.main(["daemon", "--waive-preflight"]) == 64
    assert M.main(["daemon", "--no-strict"]) == 64


def test_sim_world_lifecycle_row_names_the_sim_waiver(tmp_path):
    from jarvis_platform.sim.harness import SIM_PREFLIGHT_WAIVER, Sim
    with Sim(str(tmp_path)) as s:
        rows = [r[0] for r in s.rt.audit.conn.execute(
            "SELECT reason FROM audit_log WHERE reason LIKE 'daemon.started%'").fetchall()]
    assert len(rows) == 1
    assert SIM_PREFLIGHT_WAIVER in rows[0] and "PREFLIGHT WAIVER (test/sim only)" in rows[0]
    assert "strict preflight passed" not in rows[0]
