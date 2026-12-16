"""fix1215 W6b round 3: api/server.py rows (COUNCIL-fix1215-w6b-RULING items 17, 22, 25, 27,
37, 38). Real ApiServer on 127.0.0.1:0; test doubles for the runtime parts."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.tools.batch2 import sync

KEY = b"w6b-sync-key-0123456789abcdef"
TOK = "t" * 43


class RecordingAudit:
    def __init__(self, fail=False):
        self.rows, self.fail = [], fail

    def record_authorization(self, cid, decision, reason, actor=None):
        if self.fail:
            raise OSError("audit db read-only")
        self.rows.append((decision, reason))


class _Kill:
    def status(self):
        return SimpleNamespace(halted=False, reasons=[])


def serve(tmp_path, rt, **ctx_kw):
    ctx = ApiContext(rt=rt, token=TOK, **ctx_kw)
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, method, path, body=None):
    req = urllib.request.Request(base + path, method=method, headers={"X-Jarvis-Token": TOK},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def sync_api(tmp_path):
    made = []

    def start(audit):
        desk = sync.SyncStore("desktop", KEY, str(tmp_path / f"desk{len(made)}.db"))
        rt = SimpleNamespace(kill_switch=_Kill(), audit=audit)
        srv, base = serve(tmp_path, rt, sync_store=lambda: desk)
        made.append(srv)
        return desk, base

    yield start
    for srv in made:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------- JV-GOV-507 (item 22)
@pytest.mark.parametrize("audit", [None, RecordingAudit(fail=True)], ids=["absent", "failing"])
def test_gov507_sync_write_without_a_working_audit_is_503_and_changes_nothing(sync_api, audit):
    desk, base = sync_api(audit)
    ch = sync.make_change(KEY, "phone", "groceries", ["milk"], ts=1000.5)
    code, body = call(base, "POST", "/api/sync/changes", {"changes": [ch]})
    assert code == 503 and "audit" in body["error"]
    assert desk.last_seq() == 0 and desk.get("groceries") is None


def test_gov507_valid_signed_batch_with_a_recording_audit_is_applied(sync_api):
    audit = RecordingAudit()
    desk, base = sync_api(audit)
    ch = sync.make_change(KEY, "phone", "groceries", ["milk"], ts=1000.5)
    code, body = call(base, "POST", "/api/sync/changes", {"changes": [ch]})
    assert code == 200 and body["applied"] == 1 and desk.get("groceries") == ["milk"]
    assert audit.rows == [("allow", "api.sync.changes: applying 1 signed change(s) from phone")]


# ---------------------------------------------------------------- JV-GOV-2182 (item 25)
import ast
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[3] / "jarvis_platform"
GUARDED = ("planner", "memory", "executive")
# the store itself, and every platform wrapper that hands it out
FORBIDDEN_MODULES = ("jarvis_platform.tools.batch2.sync", "jarvis_platform.api.server",
                     "jarvis_platform.api")
FORBIDDEN_NAMES = {"SyncStore", "_desktop_sync_store", "sync_store", "changes_page"}


def sync_store_uses(src: str, module: str) -> list:
    """Findings: imports of the sync store or a wrapper, and names that reach it."""
    out = []
    pkg = module.rsplit(".", 1)[0]
    for node in ast.walk(ast.parse(src)):
        mods = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = pkg.split(".")
                base = ".".join(parts[:len(parts) - node.level + 1] + ([base] if base else []))
            mods = [base] + [f"{base}.{a.name}" for a in node.names]
        for m in mods:
            if any(m == f or m.startswith(f + ".") for f in FORBIDDEN_MODULES) \
                    or m.endswith("batch2.sync") or m == "jarvis_platform.tools.batch2" and any(
                        a.name == "sync" for a in getattr(node, "names", [])):
                out.append(f"import {m}")
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            out.append(f"name {node.id}")
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            out.append(f"attribute {node.attr}")
        if isinstance(node, ast.Constant) and node.value in FORBIDDEN_MODULES:
            out.append(f"dynamic import {node.value}")
    return out


@pytest.mark.parametrize("src", [
    "from jarvis_platform.tools.batch2 import sync\nv = sync._s().get('k')\n",
    "from jarvis_platform.tools.batch2.sync import SyncStore\n",
    "from ..tools.batch2 import sync\n",
    "import jarvis_platform.api.server as s\nstore = s._desktop_sync_store()\n",
    "def f(ctx):\n    return ctx.sync_store().get('k')\n",
    "import importlib\nm = importlib.import_module('jarvis_platform.tools.batch2.sync')\n",
])
def test_gov2182_guard_catches_a_synthetic_forbidden_dependency(src):
    assert sync_store_uses(src, "jarvis_platform.planner.synthetic")


def test_gov2182_planner_memory_and_executive_do_not_consume_the_sync_store():
    findings = {}
    files = []
    for pkg in GUARDED:
        for py in sorted((PLATFORM / pkg).rglob("*.py")):
            files.append(py)
            mod = "jarvis_platform." + ".".join(py.relative_to(PLATFORM).with_suffix("").parts)
            hits = sync_store_uses(py.read_text(encoding="utf-8"), mod)
            if hits:
                findings[str(py.relative_to(PLATFORM))] = hits
    assert len(files) > 5                                    # the live tree was really scanned
    assert findings == {}


def test_gov2182_the_api_inventory_records_the_sync_write():
    import jarvis_platform.api.server as server
    doc = server.__doc__
    assert "OUTSIDE MissionRunner" in doc and "in-memory" in doc and "JV-GOV-2182" in doc


# ---------------------------------------------------------------- JV-MNT-1058 (item 38)
class _Dial:
    def __init__(self, level=None):
        self.level = level

    def current(self):
        if self.level is None:
            raise OSError("autonomy db unreadable")
        return self.level


@pytest.fixture
def state_api(tmp_path):
    made = []

    def start(dial):
        srv, base = serve(tmp_path, SimpleNamespace(kill_switch=_Kill(), autonomy=dial,
                                                    audit=RecordingAudit()))
        made.append(srv)
        return base

    yield start
    for srv in made:
        srv.shutdown()
        srv.server_close()


def test_mnt1058_unreadable_autonomy_is_reported_unavailable(state_api):
    code, body = call(state_api(_Dial(None)), "GET", "/api/state")
    assert code == 200 and body["autonomy"] == "unavailable"


def test_mnt1058_readable_observe_is_still_observe(state_api):
    from core.autonomy import AutonomyLevel
    code, body = call(state_api(_Dial(AutonomyLevel.OBSERVE)), "GET", "/api/state")
    assert code == 200 and body["autonomy"] == "OBSERVE"


# ---------------------------------------------------------------- JV-SEC-1055 (item 37)
import socket
import time

from jarvis_platform.api import server as api_server


def test_sec1055_defaults_are_15_seconds_and_a_bounded_cap():
    assert api_server._Handler.timeout == 15.0 == api_server.HANDLER_TIMEOUT_S
    assert isinstance(api_server.ApiServer.max_handlers, int) and api_server.ApiServer.max_handlers > 0


@pytest.fixture
def small_api(tmp_path, monkeypatch):
    monkeypatch.setattr(api_server._Handler, "timeout", 1.0, raising=False)
    monkeypatch.setattr(api_server.ApiServer, "max_handlers", 2, raising=False)
    made = []

    def start(bus=None):
        rt = SimpleNamespace(kill_switch=_Kill(), autonomy=_Dial(None), audit=RecordingAudit())
        srv, base = serve(tmp_path, rt, bus=bus)
        made.append(srv)
        return srv, base

    yield start
    for srv in made:
        srv.shutdown()
        srv.server_close()


def _stall(srv):
    s = socket.create_connection(srv.server_address, timeout=10)
    s.sendall(b"GET /api/state HTTP/1.1\r\nHost: x\r\n")      # headers never finished
    return s


def _wait_free(srv, n, deadline=10.0):
    end = time.time() + deadline
    while time.time() < end:
        if srv._slots._value == n:
            return True
        time.sleep(0.05)
    return False


def test_sec1055_a_stalled_request_is_closed_by_the_timeout(small_api):
    srv, _ = small_api()
    s = _stall(srv)
    t0 = time.time()
    data = s.recv(4096)                    # the server closes (or answers 408) after ~1 s
    s.close()
    assert time.time() - t0 < 8 and (data == b"" or b"408" in data or b"400" in data)
    assert _wait_free(srv, 2)              # the slot came back


def test_sec1055_overload_gets_503_and_slots_are_reused(small_api):
    srv, base = small_api()
    held = [_stall(srv), _stall(srv)]
    time.sleep(0.3)
    code, body = call(base, "GET", "/api/state")
    assert code == 503 and "busy" in body["error"]
    for s in held:
        s.close()
    assert _wait_free(srv, 2)
    for _ in range(4):                     # more requests than slots, one after another
        assert call(base, "GET", "/api/state")[0] == 200
    assert _wait_free(srv, 2)


class _Bus:
    def __init__(self):
        self.t0 = time.time()
        self.sent = False

    def subscribe(self, group, pat):
        pass

    def poll(self, group, n):
        if not self.sent and time.time() - self.t0 > 2.5:      # after > 2 handler timeouts
            self.sent = True
            env = SimpleNamespace(id="e1", type="mission.done", source="t", ts=1.0,
                                  correlation_id="c", payload={"ok": True})
            return [SimpleNamespace(envelope=env)]
        return []

    def ack(self, d):
        pass


def test_sec1055_a_healthy_sse_stream_outlives_the_handler_timeout(small_api):
    srv, base = small_api(bus=_Bus())
    req = urllib.request.Request(base + "/api/events", headers={"X-Jarvis-Token": TOK})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.status == 200
        got = b""
        end = time.time() + 8
        while b"mission.done" not in got and time.time() < end:
            got += r.read1(4096)
    assert b"event: mission.done" in got


# ---------------------------------------------------------------- JV-SEC-512 (item 27)
import os
import subprocess as _sp

windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows ACL behaviour (POSIX keeps 0600)")


def _aces(path):
    return api_server._win_acl_entries(path)


@windows_only
def test_sec512_new_token_file_is_owner_only(tmp_path):
    tok = api_server.load_or_create_token(str(tmp_path))
    path = str(tmp_path / "api_token")
    name, _sid = api_server._win_user()
    assert len(tok) >= 32
    assert [a.lower() for a in _aces(path)] == [f"{name.lower()}:(f)"]


@windows_only
def test_sec512_existing_file_with_an_inherited_broad_acl_is_secured_before_reuse(tmp_path):
    path = tmp_path / "api_token"
    path.write_text("x" * 40, encoding="utf-8")
    assert len(_aces(str(path))) > 1                       # inherited from the directory
    assert api_server.load_or_create_token(str(tmp_path)) == "x" * 40
    name, _sid = api_server._win_user()
    assert [a.lower() for a in _aces(str(path))] == [f"{name.lower()}:(f)"]


@windows_only
@pytest.mark.parametrize("existing", [False, True])
def test_sec512_acl_failure_refuses_service(tmp_path, monkeypatch, existing):
    real = api_server._acl_cmd

    def failing(argv):
        if argv[0] == "icacls" and "/grant:r" in argv:
            return _sp.CompletedProcess(argv, 5, "", "Access is denied.")
        return real(argv)

    monkeypatch.setattr(api_server, "_acl_cmd", failing)
    if existing:
        (tmp_path / "api_token").write_text("y" * 40, encoding="utf-8")
    with pytest.raises(api_server.TokenFileInsecure):
        api_server.load_or_create_token(str(tmp_path))
    if not existing:                                       # no token was ever written
        assert (tmp_path / "api_token").read_text(encoding="utf-8") == ""


# ---------------------------------------------------------------- JV-MNT-411 (item 17)
@pytest.fixture
def no_meter(monkeypatch):
    from jarvis_platform.budget import usage
    monkeypatch.setattr(usage, "_ACTIVE", None)


PRICES_BAD = ["{not json", '{"claude": {"m": {"input_per_mtok": -1, "output_per_mtok": 1}}}']
PRICES_OK = '{"claude": {"m": {"input_per_mtok": 1, "output_per_mtok": 2}}}'


@pytest.mark.parametrize("raw", PRICES_BAD)
def test_mnt411_malformed_override_is_surfaced_in_api_state(state_api, monkeypatch, no_meter, raw):
    monkeypatch.setenv("JARVIS_BUDGET_PRICES_JSON", raw)
    code, body = call(state_api(_Dial(None)), "GET", "/api/state")
    assert code == 200 and body["price_table"]["fallback"] is True
    assert "JARVIS_BUDGET_PRICES_JSON unusable" in body["price_table"]["error"]


def test_mnt411_valid_override_shows_no_error_in_api_state(state_api, monkeypatch, no_meter):
    monkeypatch.setenv("JARVIS_BUDGET_PRICES_JSON", PRICES_OK)
    code, body = call(state_api(_Dial(None)), "GET", "/api/state")
    assert body["price_table"] == {"fallback": False, "error": ""}


def _cost_lines():
    from jarvis_platform.report import morning
    lines = []
    morning._s_cost({"ev": {"mission": {"created_at": 1, "updated_at": 2}, "steps": []},
                     "usage": {"known": False, "why": "test"}}, lines)
    return lines


@pytest.mark.parametrize("raw", PRICES_BAD)
def test_mnt411_malformed_override_is_named_in_the_morning_report(monkeypatch, no_meter, raw):
    monkeypatch.setenv("JARVIS_BUDGET_PRICES_JSON", raw)
    assert any("price table is unusable" in ln and "JARVIS_BUDGET_PRICES_JSON" in ln
               for ln in _cost_lines())


def test_mnt411_valid_override_adds_no_report_warning(monkeypatch, no_meter):
    monkeypatch.setenv("JARVIS_BUDGET_PRICES_JSON", PRICES_OK)
    assert not any("price table" in ln for ln in _cost_lines())
