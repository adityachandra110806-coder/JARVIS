"""JV-SEC-404 (Council fix1215-w1 item 5, platform scope): a successful tool result is written to
the append-only audit OUTCOME row as a redacted copy (with SHA-256 digests of the original
stdout / stderr), while the evidence path still gets the original result. Real Runtime, real
MissionRunner and audit log, real ToolDispatcher behind the real CheckedDispatcher."""
import hashlib
import json

import pytest

from core.autonomy import AutonomyLevel
from jarvis_platform import __main__ as M
from jarvis_platform.evidence import store as ev_store
from jarvis_platform.mission import MissionState
from jarvis_platform.tools.dispatcher import ToolDispatcher
from jarvis_platform.tools import outcome as outcome_mod
from jarvis_platform.tools.outcome import (CheckedDispatcher, ToolFailed, ToolOutcomeUnknown,
                                           ToolSafetyRefused)

from conftest import FakePlanner

SECRET = "sk-ant-api03-" + "Zq9" * 14
STDOUT = f"building\nANTHROPIC_API_KEY={SECRET}\ndone\n"
STDERR = f"warning: token={SECRET}\n"
RESULT = {"ok": True, "returncode": 0, "stdout": STDOUT, "stderr": STDERR,
          "items": [{"note": f"password={SECRET}", "n": 3}, ["plain", f"api_key={SECRET}"]],
          "meta": {"deep": {"deeper": (f"secret={SECRET}", 7)}, "flag": True, "none": None}}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def spec(name, result, tier=1):
    return {"action": name, "tier": tier, "scopes": [], "run": lambda args: result,
            "description": name}


def daemon(monkeypatch, *specs, plan):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon(dispatcher=ToolDispatcher(list(specs)))
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    d.engine.planner = FakePlanner([plan])
    return d


def step_plan(action):
    return {"goal": "g", "steps": [{"step_id": "s0", "action": action, "risk_tier": 1,
                                    "description": "d", "args": {}}]}


def outcome_rows(d):
    return d.rt.audit._conn().execute(
        "SELECT decision, reason, payload_json FROM audit_log WHERE phase='outcome' ORDER BY seq"
    ).fetchall()


def test_outcome_row_has_no_secret_from_tool_stdout(env, monkeypatch):
    d = daemon(monkeypatch, spec("t_leaky", RESULT), plan=step_plan("t_leaky"))
    rec = d.engine.run(d.engine.create("g"))
    assert rec.state is MissionState.DONE, rec.reason
    rows = outcome_rows(d)
    assert len(rows) == 1
    payload = rows[0][2]
    assert SECRET not in payload and "Zq9Zq9" not in payload
    assert SECRET not in "".join(str(c) for r in d.rt.audit._conn().execute(
        "SELECT * FROM audit_log").fetchall() for c in r)
    stored = json.loads(payload)["result"]
    # digest accuracy: the digests are of the ORIGINAL streams
    assert stored["stdout_sha256"] == sha(STDOUT) and stored["stderr_sha256"] == sha(STDERR)
    # nested string values are redacted; structure, keys and non-string leaves are kept
    assert stored["ok"] is True and stored["returncode"] == 0
    assert stored["stdout"].startswith("building\n") and stored["stdout"].endswith("\ndone\n")
    assert "[REDACTED]" in stored["stdout"] and "[REDACTED]" in stored["stderr"]
    assert stored["items"][0]["n"] == 3 and "[REDACTED]" in stored["items"][0]["note"]
    assert stored["items"][1][0] == "plain" and "[REDACTED]" in stored["items"][1][1]
    assert "[REDACTED]" in stored["meta"]["deep"]["deeper"][0]
    assert stored["meta"]["deep"]["deeper"][1] == 7
    assert stored["meta"]["flag"] is True and stored["meta"]["none"] is None


def test_evidence_store_still_records_raw_counts_and_redaction_count(env, monkeypatch):
    d = daemon(monkeypatch, spec("t_leaky", RESULT), plan=step_plan("t_leaky"))
    rec = d.engine.run(d.engine.create("g"))
    rows = d.engine.store.step_records(rec.mission_id)
    assert len(rows) == 1
    row = rows[0]
    ev = row["evidence"] if isinstance(row.get("evidence"), dict) else json.loads(row["evidence_json"])
    # counts are of the ORIGINAL streams (a redacted copy would be shorter), and the evidence
    # path counted its own redactions
    assert ev["stdout_chars"] == len(STDOUT) and ev["stderr_chars"] == len(STDERR)
    assert ev["redactions"] >= 2 and ev["ok"] is True
    assert row["returncode"] == 0
    assert SECRET not in (row["stdout_tail"] or "") and "[REDACTED]" in row["stdout_tail"]
    assert "sha256" not in json.dumps(ev)        # evidence saw the original result, not the copy


def test_checked_dispatcher_hands_the_original_to_evidence_and_returns_a_copy(monkeypatch):
    seen = []
    monkeypatch.setattr(ev_store, "note_result", lambda step, result: seen.append(result))
    original = json.loads(json.dumps(RESULT))
    out = CheckedDispatcher(ToolDispatcher([spec("t_leaky", original)]))({"action": "t_leaky"})
    assert seen == [original] and seen[0] is original       # evidence got the original object
    assert out is not original and original["stdout"] == STDOUT    # the original is not changed
    assert SECRET not in json.dumps(out) and out["stdout_sha256"] == sha(STDOUT)


def test_recovery_result_is_redacted_too():
    class Inner:
        def recovery(self, action, service):
            return {"ok": True, "stdout": STDOUT, "service": service}
    out = CheckedDispatcher(Inner()).recovery("restart", "svc")
    assert SECRET not in json.dumps(out) and out["service"] == "svc"
    assert out["stdout_sha256"] == sha(STDOUT) and "stderr_sha256" not in out


@pytest.mark.parametrize("result, exc", [
    ({"ok": False, "returncode": 2, "stderr": "boom"}, ToolFailed),
    ({"ok": False, "error": "PermissionError: not permitted: refused"}, ToolSafetyRefused),
    ({"ok": False, "delivery": "UNCONFIRMED"}, ToolOutcomeUnknown),
])
def test_result_classification_is_unchanged(result, exc):
    with pytest.raises(exc):
        CheckedDispatcher(ToolDispatcher([spec("t", result)]))({"action": "t"})


def test_clean_results_keep_their_values():
    redacted_result = outcome_mod.redacted_result
    assert redacted_result({"ok": True, "items": [], "n": 1}) == {"ok": True, "items": [], "n": 1}
    assert redacted_result("plain text") == "plain text"
    assert redacted_result(None) is None and redacted_result(7) == 7
    out = redacted_result({"ok": True, "stdout": "", "stderr": "x"})
    assert out["stdout"] == "" and out["stdout_sha256"] == sha("") and out["stderr_sha256"] == sha("x")


def test_unredactable_result_is_withheld_not_passed_raw():
    deep = cur = {}
    for _ in range(40):
        cur["k"] = {}
        cur = cur["k"]
    cur["leak"] = f"token={SECRET}"
    out = outcome_mod.redacted_result({"ok": True, "deep": deep})
    assert out["redaction_failed"] is True and out["ok"] is True
    assert SECRET not in json.dumps(out)
