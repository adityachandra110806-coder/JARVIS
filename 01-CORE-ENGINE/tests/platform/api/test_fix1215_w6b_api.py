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
