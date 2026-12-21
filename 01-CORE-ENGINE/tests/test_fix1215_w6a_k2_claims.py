"""fix1215 W6a K2 item 31 (JV-REL-855): a malformed claim row is reported,
the sweep reaches its heartbeat, and the malformed claim stays blocking
(no release on its account; undetermined service withholds every release)."""

import sqlite3
import types

import pytest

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


# --- Council w19 item 14: the compatibility helper is fail-closed again ---


def test_w19_14_helper_refuses_malformed_claim(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a",), malformed=(("svc-b", "{not json"),))
    with pytest.raises(pg.MalformedClaimError) as exc:
        pg._scan_all_pending_claim_services(str(db))
    assert pg._claim_resource_key("svc-b", "bad") in str(exc.value)


@pytest.mark.parametrize("raw", ["", "{}", "[]", '{"service": ""}', '{"service": 7}',
                                 '{"service": "svc-other"}'])
def test_w19_14_helper_refuses_empty_and_ownerless_payloads(tmp_path, raw):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a",), malformed=(("svc-b", raw),))
    with pytest.raises(pg.MalformedClaimError):
        pg._scan_all_pending_claim_services(str(db))


def test_w19_14_helper_refuses_null_payload(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a",), malformed=())
    key = pg._claim_resource_key("svc-b", "bad")
    cs = CampaignStateStore(str(db))
    try:
        cs.create(key, "active", {"service": "svc-b", "claim_id": "bad", "claimed_at": 0.0})
    finally:
        cs.close()
    conn = sqlite3.connect(str(db), isolation_level=None)
    try:
        try:
            conn.execute("UPDATE resource_state SET state_payload=NULL WHERE resource_key=?",
                         (key,))
        except sqlite3.IntegrityError:
            pytest.skip("schema forbids a NULL payload; the empty-string case covers it")
    finally:
        conn.close()
    with pytest.raises(pg.MalformedClaimError):
        pg._scan_all_pending_claim_services(str(db))


def test_w19_14_helper_returns_valid_services(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a", "svc-b"), malformed=())
    assert pg._scan_all_pending_claim_services(str(db)) == {"svc-a", "svc-b"}


def test_w19_14_helper_returns_empty_set_when_no_claims(tmp_path):
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=(), malformed=())
    assert pg._scan_all_pending_claim_services(str(db)) == set()


def test_w19_14_sweep_keeps_blocking_claims_and_reaches_heartbeat(tmp_path, monkeypatch):
    # The production sweep does not use the helper, so the helper raising must not
    # change the sweep: empty-payload claim stays blocking and the heartbeat lands.
    db = tmp_path / rs.RECOVERY_CLAIM_STATE_FILENAME
    _claims(db, valid=("svc-a", "svc-b"), malformed=(("svc-b", ""),))
    released = []
    monkeypatch.setattr(guards.RecoveryReservationStore, "release",
                        lambda self, *a, **k: released.append(a), raising=False)
    rt = types.SimpleNamespace(data=str(tmp_path))
    result = rs._sweep_pass_body(rt, {"go": True})
    assert result["swept"] is True
    assert result["malformed_claims"] == [pg._claim_resource_key("svc-b", "bad")]
    assert result["results"]["svc-a"] == "ok"
    assert result["results"]["svc-b"].startswith("error: malformed claim row")
    assert _state(db, pg._HEARTBEAT_RESOURCE_KEY) is not None
    assert _state(db, pg._claim_resource_key("svc-b", "bad"))[0] == "active"
    assert _state(db, pg._claim_resource_key("svc-b", "c1"))[0] == "active"
    assert all(a[0] != "svc-b" for a in released)
    with pytest.raises(pg.MalformedClaimError):
        pg._scan_all_pending_claim_services(str(db))
