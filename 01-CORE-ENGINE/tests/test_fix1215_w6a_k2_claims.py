"""fix1215 W6a K2 item 31 (JV-REL-855): a malformed claim row is reported,
the sweep reaches its heartbeat, and the malformed claim stays blocking
(no release on its account; undetermined service withholds every release)."""

import sqlite3
import types

from core import reconciliation_sweep as rs
from core.campaign_state import CampaignStateStore
from infrastructure import guards
from infrastructure import persistent_guards as pg


def _claims(path, valid=("svc-a",), malformed=(("svc-b", "{not json"),)):
    cs = CampaignStateStore(str(path))
    try:
        for service in valid:
            cs.create(pg._claim_resource_key(service, "c1"), "active",
                      {"service": service, "claim_id": "c1", "claimed_at": 0.0})
        for service, raw in malformed:
            key = pg._claim_resource_key(service, "bad")
            cs.create(key, "active", {"service": service, "claim_id": "bad", "claimed_at": 0.0})
    finally:
        cs.close()
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        for service, raw in malformed:
            conn.execute("UPDATE resource_state SET state_payload=? WHERE resource_key=?",
                         (raw, pg._claim_resource_key(service, "bad")))
    finally:
        conn.close()


def _state(path, key):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT state, state_payload FROM resource_state WHERE resource_key=?",
                            (key,)).fetchone()
    finally:
        conn.close()


def test_rel855_scan_reports_malformed_and_withholds_its_service(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a", "svc-b"))
    services, withheld, malformed = pg._scan_pending_claims(str(db))
    assert services == {"svc-a", "svc-b"}
    assert malformed == [pg._claim_resource_key("svc-b", "bad")]
    assert set(withheld) == {"svc-b"}


def test_rel855_undetermined_service_withholds_every_release(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a",), malformed=(("svc-zz", "[]"),))
    services, withheld, malformed = pg._scan_pending_claims(str(db))
    assert services == {"svc-a"} and set(withheld) == {"svc-a"} and len(malformed) == 1


def test_rel855_mixed_set_sweep_completes_heartbeat_and_keeps_blocking(tmp_path, monkeypatch):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a", "svc-b"))
    released = []
    monkeypatch.setattr(guards.RecoveryReservationStore, "release",
                        lambda self, *a, **k: released.append(a), raising=False)
    rt = types.SimpleNamespace(data=str(tmp_path))
    result = rs._sweep_pass_body(rt, {"go": True})
    assert result["swept"] is True
    assert result["malformed_claims"] == [pg._claim_resource_key("svc-b", "bad")]
    assert result["results"]["svc-a"] == "ok"
    assert result["results"]["svc-b"].startswith("error: malformed claim row")
    # heartbeat written
    assert _state(db, pg._HEARTBEAT_RESOURCE_KEY) is not None
    # the malformed claim and svc-b's valid claim are preserved (still blocking)
    assert _state(db, pg._claim_resource_key("svc-b", "bad"))[0] == "active"
    assert _state(db, pg._claim_resource_key("svc-b", "c1"))[0] == "active"
    assert all(a[0] != "svc-b" for a in released)
