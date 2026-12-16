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
