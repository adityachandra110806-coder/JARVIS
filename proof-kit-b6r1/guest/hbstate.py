#!/usr/bin/python3 -I
"""hbstate.py - read-only sweep-heartbeat snapshot for A20b, V9-5, V9-6 (run as jarvis-state, umask 077).

A-08 resolved against the built code (b6r1/b-state-writer a7ffec2):
  - the writer publishes with write_heartbeat(cs_pub, now) on the recovery claim store
    <JARVIS_STATE>/jarvis_recovery_claims.db (core/state_writer.py:824-878, StatePaths.claims;
    infrastructure/persistent_guards.py:137 RECOVERY_CLAIM_STATE_FILENAME);
  - the heartbeat is the resource_state row resource_key='recovery_sweep_heartbeat'
    (persistent_guards.py:131) with columns state, state_payload ({"last_swept_at": <writer wall clock>}),
    generation, updated_at (core/campaign_state.py:80-86);
  - the first write creates the row with generation 0; every later write is a CAS with generation+1
    (persistent_guards.py:499-512, campaign_state.py:149-194);
  - admissibility is persistent_guards._heartbeat_admissible(now, row) on row.payload (:481-496).
Output: one JSON object. "heartbeat" is null when the DB or the row does not exist yet.
The DB is opened mode=ro + query_only; nothing is written by this probe.
"""
import json, os, sqlite3, sys, time, types

sys.path.insert(0, "/srv/jarvis/app")
STATE = "/srv/jarvis/state"
DB = os.path.join(STATE, "jarvis_recovery_claims.db")
KEY = "recovery_sweep_heartbeat"
res = {"db": DB, "db_exists": os.path.exists(DB), "heartbeat": None, "now": time.time()}
if res["db_exists"]:
    try:
        c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=2)
        try:
            c.execute("PRAGMA query_only=ON")
            row = c.execute("SELECT state, state_payload, generation, updated_at FROM resource_state "
                            "WHERE resource_key=?", (KEY,)).fetchone()
        finally:
            c.close()
        if row is not None:
            state, payload_text, generation, updated_at = row
            try:
                payload = json.loads(payload_text) if payload_text is not None else None
            except ValueError:
                payload = {"unparsable": payload_text}
            res["heartbeat"] = {"state": state, "payload": payload, "generation": generation,
                                "updated_at": updated_at}
    except Exception as exc:  # recorded, never interpreted as "no heartbeat"
        res["error"] = f"{type(exc).__name__}: {exc}"
try:
    from infrastructure import persistent_guards as pg
    hb = res["heartbeat"]
    record = None if hb is None else types.SimpleNamespace(payload=hb["payload"])
    res["heartbeat_admissible"] = bool(pg._heartbeat_admissible(time.time(), record))
except Exception as exc:
    res["heartbeat_admissible_error"] = f"{type(exc).__name__}: {exc}"
print(json.dumps(res, sort_keys=True, default=str))
