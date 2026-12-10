"""F-002 Track 2B: ObjectionLog wired into the production Runtime.

Council scope COUNCIL-f002-f006-scope-1209-r1 section 6; owner decision 35.
Every test runs against a throwaway environment under tmp_path.
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import objection_entrypoint as entry
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime, main as bootstrap_main
from core.identity import EntityType, new_id
from core.objection import MAX_EVIDENCE_BYTES, Objection, ObjectionCategory, ObjectionLog
from core.route_entrypoint import run_one_step
from security.protected_state_registry import (
    OBJECTIONS_SUBDIR,
    RUNTIME_ARTIFACTS,
    SOURCE_ARTIFACTS,
    Classification,
    resolve_runtime_protected_paths,
    unresolved_artifacts,
)
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard, ScopeViolation
from tests.cp13_test_support import TestExecutableBinding

ENGINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MISSION = "mis_0123456789"
OTHER_MISSION = "mis_9876543210"
SECRET = "EVIDENCE-SENTINEL-7Q4Z do not echo"
OBJECTION_SOURCES = ("core/objection.py", "core/objection_entrypoint.py")


@pytest.fixture
def env(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    values = {
        "JARVIS_HOME": str(tmp_path),
        "JARVIS_APP": str(app),
        "JARVIS_WORKSPACE": str(workspace),
        "JARVIS_DATA": str(data),
        "JARVIS_HALT_FILE": str(halt_dir / "HALT"),
        "JARVIS_SAFETY_DB": str(data / "jarvis_safety.db"),
        "JARVIS_AUTONOMY_DB": str(data / "jarvis_autonomy.db"),
        "JARVIS_AUDIT_DB": str(data / "jarvis_audit.db"),
        "JARVIS_AUTORECOVER_SERVICES": "",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return SimpleNamespace(app=app, workspace=workspace, data=data,
                           store=data / OBJECTIONS_SUBDIR, values=values)


def request(evidence=SECRET, mission_id=MISSION, correlation_id="cor_existing_1",
            category="SAFETY_RISK"):
    return {"mission_id": mission_id, "correlation_id": correlation_id,
            "category": category, "evidence": evidence}


def child_env(env, **overrides):
    child = dict(os.environ)
    child.update(env.values)
    child.update(overrides)
    child["PYTHONPATH"] = ENGINE_ROOT
    return child


def run_entry(env, args=(), payload=None, raw=None, **overrides):
    data = raw if raw is not None else (
        json.dumps(payload).encode("utf-8") if payload is not None else b"")
    proc = subprocess.run(
        [sys.executable, "-m", "core.objection_entrypoint", *args],
        input=data, capture_output=True, cwd=ENGINE_ROOT,
        env=child_env(env, **overrides), timeout=120)
    return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")


def run_entry_inprocess(monkeypatch, capsys, args=(), raw=b""):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw)))
    code = entry.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def objection_paths(data_dir):
    """Every file ObjectionLog itself opens under the Runtime's store dir."""
    log = ObjectionLog(os.path.join(data_dir, OBJECTIONS_SUBDIR))
    paths = {log.db_path, log.state_path, log.checkpoint_path, log._lock_path,
             log.pending_path, log._pending_tmp_path}
    for db in (log.db_path, log.state_path):
        paths |= {Path(f"{db}-wal"), Path(f"{db}-shm")}
    return {os.path.normcase(str(p)) for p in paths}


def nominal(runtime, monkeypatch):
    """Every preflight gate nominal, so the objection report alone varies."""
    runtime.codex_executable = TestExecutableBinding("codex")
    runtime.systemctl_executable = TestExecutableBinding("systemctl")
    monkeypatch.setattr(runtime.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(runtime.kill_switch, "status",
                        lambda: SimpleNamespace(halted=False, detail="armed"))
    monkeypatch.setattr(runtime.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(runtime.audit, "verify_chain", lambda: {"intact": True})
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return runtime


def make_intact(store):
    log = ObjectionLog(store)
    result = log.raise_objection(Objection(MISSION, "cor_existing_1",
                                           ObjectionCategory.SAFETY_RISK, SECRET))
    assert result.sequence == 1
    return log


def make_broken(store):
    make_intact(store)
    checkpoint = Path(store) / "objections.checkpoint"
    checkpoint.write_text(checkpoint.read_text(encoding="utf-8").replace('"seq": 1', '"seq": 2'),
                          encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- registry

def test_registry_objection_artifacts_protected_under_data(env):
    data = str(env.data)
    resolved = {os.path.normcase(p) for p in resolve_runtime_protected_paths(data)}
    expected = objection_paths(data)
    assert len(expected) == 10
    assert expected <= resolved
    # Nothing objection-related is left UNRESOLVED, and every objection
    # artifact is PROTECTED with a resolver under JARVIS_DATA/objections.
    assert not [a for a in unresolved_artifacts() if "objection" in a.artifact_id]
    ids = [a for a in RUNTIME_ARTIFACTS if "objection" in a.artifact_id]
    assert len(ids) == 10
    for artifact in ids:
        assert artifact.classification is Classification.PROTECTED
        path = artifact.resolve(data)
        assert os.path.dirname(path) == os.path.join(data, OBJECTIONS_SUBDIR)
    # The Runtime binds exactly the directory the registry resolves under.
    assert Runtime().objections_dir == os.path.join(data, OBJECTIONS_SUBDIR)
    # The entrypoint's lock-free reader opens the same files ObjectionLog does.
    log = ObjectionLog(os.path.join(data, OBJECTIONS_SUBDIR))
    reader = entry._reader(os.path.join(data, OBJECTIONS_SUBDIR))
    assert (reader.db_path, reader.checkpoint_path, reader.pending_path) == (
        log.db_path, log.checkpoint_path, log.pending_path)
    # Every file a real recording leaves behind is enumerated.
    make_intact(os.path.join(data, OBJECTIONS_SUBDIR))
    on_disk = {os.path.normcase(str(p)) for p in Path(data, OBJECTIONS_SUBDIR).iterdir()}
    assert on_disk <= expected


def test_runtime_forbidden_absolute_blocks_each_objection_path(env):
    rt = Runtime()
    for path in sorted(objection_paths(str(env.data))):
        with pytest.raises(ScopeViolation, match="protected runtime state"):
            rt.scope_guard.check_path(path)


def test_scope_guard_blocks_objection_sources(env):
    guard = ScopeGuard(repo_root=str(env.app))
    for rel in OBJECTION_SOURCES:
        assert rel in FORBIDDEN_RELATIVE
        assert any(a.relative_path == rel and a.classification is Classification.PROTECTED
                   for a in SOURCE_ARTIFACTS)
        with pytest.raises(ScopeViolation, match="governance file"):
            guard.check_path(rel)
        with pytest.raises(ScopeViolation, match="governance file"):
            guard.check_path(str(env.app / rel))


# ----------------------------------------------------------------- runtime

def test_runtime_construction_does_not_create_store(env, monkeypatch, capsys):
    rt = Runtime()
    assert not os.path.exists(rt.objections_dir)
    rt.preflight()
    rt.kill_switch.status()
    assert bootstrap_main(["status"]) == 0
    assert bootstrap_main(["preflight"]) in (0, 1)
    assert not os.path.exists(rt.objections_dir)
    assert not os.path.exists(env.store)
    log = rt.open_objection_log()
    assert os.path.isdir(rt.objections_dir)
    assert rt.open_objection_log() is log  # cached


def test_preflight_objection_report_non_blocking(env, monkeypatch, capsys):
    rt = nominal(Runtime(), monkeypatch)
    absent = rt.preflight()
    assert absent["objection_log"] == "absent"
    assert absent["go"] is True and absent["blockers"] == []
    assert not os.path.exists(rt.objections_dir)  # the report never creates it

    os.makedirs(rt.objections_dir)
    assert rt.preflight()["objection_log"] == "absent"  # empty dir

    make_intact(rt.objections_dir)
    intact = rt.preflight()
    assert intact["objection_log"] == "intact"
    assert intact["go"] is True and intact["blockers"] == []

    rt2 = nominal(Runtime(), monkeypatch)  # same store, now corrupted
    Path(rt2.objections_dir, "objections.checkpoint").write_text("garbage\n", encoding="utf-8")
    broken = rt2.preflight()
    assert broken["objection_log"].startswith("broken: ")
    assert SECRET not in broken["objection_log"]
    assert broken["go"] is True and broken["blockers"] == []
    assert broken["checks"] == intact["checks"] == absent["checks"]

    # A report failure is contained and still never blocks.
    monkeypatch.setattr(Runtime, "_objection_log_report",
                        lambda self: (_ for _ in ()).throw(RuntimeError("x")))
    contained = rt2.preflight()
    assert contained["objection_log"] == "broken: RuntimeError"
    assert contained["go"] is True

    # main prints exactly one objection_log line.
    monkeypatch.undo()
    for key, value in env.values.items():
        monkeypatch.setenv(key, value)
    bootstrap_main(["preflight"])
    out = capsys.readouterr().out
    assert sum(1 for line in out.splitlines() if line.startswith("objection_log:")) == 1


def test_preflight_report_broken_cases_do_not_create_files(env):
    rt = Runtime()
    os.makedirs(rt.objections_dir)
    Path(rt.objections_dir, "objections.pending").write_text("{}", encoding="utf-8")
    before = sorted(os.listdir(rt.objections_dir))
    assert rt.preflight()["objection_log"] == "broken: objection database missing"
    assert sorted(os.listdir(rt.objections_dir)) == before
    Path(rt.objections_dir, "objections.sqlite3").write_bytes(b"not a database" * 100)
    assert rt.preflight()["objection_log"] == "broken: DatabaseError"
    # A store path that is a file is reported, not raised.
    rt3 = Runtime()
    rt3.objections_dir = str(env.data / "jarvis_safety.db")
    assert rt3.preflight()["objection_log"].startswith("broken: cannot list store")


def test_route_step_outcome_unaffected_by_broken_store(env, monkeypatch, tmp_path):
    suffix = ".cmd" if os.name == "nt" else ".sh"
    monkeypatch.setenv("JARVIS_CODEX_BIN", str(tmp_path / ("fake_codex" + suffix)))
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(tmp_path / ("fake_systemctl" + suffix)))
    payload = {
        "mission_id": new_id(EntityType.MISSION),
        "index": 0, "total_steps": 1,
        "step": {"step_id": "s1", "action": "hello", "risk_tier": 0,
                 "side_effect_free": True},
        "dispatcher": {"timeout_seconds": 10.0},
    }

    def outcome(store_state):
        rt = nominal(Runtime(), monkeypatch)
        if store_state == "broken":
            make_broken(rt.objections_dir)
        result = run_one_step(dict(payload), rt)
        assert result["preflight"]["go"] is True
        assert result["dispatched"] is True
        return result

    # Separate data directories so the two steps share no ledger.
    clean = outcome("absent")
    second = env.data.parent / "data2"
    second.mkdir()
    for key in ("JARVIS_DATA",):
        monkeypatch.setenv(key, str(second))
    for key, name in (("JARVIS_SAFETY_DB", "jarvis_safety.db"),
                      ("JARVIS_AUTONOMY_DB", "jarvis_autonomy.db"),
                      ("JARVIS_AUDIT_DB", "jarvis_audit.db")):
        monkeypatch.setenv(key, str(second / name))
    broken = outcome("broken")
    assert clean["preflight"]["objection_log"] == "absent"
    assert broken["preflight"]["objection_log"].startswith("broken: ")
    keys = ("dispatched", "index", "step_id", "status", "reason", "risk_tier",
            "result", "error", "next_index")
    assert {k: broken[k] for k in keys} == {k: clean[k] for k in keys}
    assert broken["preflight"]["blockers"] == clean["preflight"]["blockers"] == []


# -------------------------------------------------------------- entrypoint

def test_entrypoint_records_and_reports(env):
    code, out, err = run_entry(env, payload=request())
    assert code == 0, (out, err)
    assert json.loads(out) == {"sequence": 1, "pointer_current": True, "error": None}
    assert out.count("\n") == 1
    assert SECRET not in out and SECRET not in err
    code, out, _ = run_entry(env, payload=request(evidence="second", correlation_id="cor_existing_2"))
    assert code == 0 and json.loads(out)["sequence"] == 2
    log = ObjectionLog(env.store)
    assert [o.evidence for o in log.history(mission_id=MISSION)] == [SECRET, "second"]
    assert log.verify_chain()["intact"] is True
    assert log.current(MISSION).evidence == "second"


@pytest.mark.parametrize("raw, field", [
    (b"not json " + SECRET.encode(), "valid UTF-8 JSON"),
    (b"\xff\xfe" + SECRET.encode(), "valid UTF-8 JSON"),
    (json.dumps(request(category="safety_risk")).encode(), "category"),
    (json.dumps(request(category="SAFETY_RISK ")).encode(), "category"),
    (json.dumps({**request(), "extra": 1}).encode(), "exactly"),
    (json.dumps([request()]).encode(), "exactly"),
    (json.dumps(request(mission_id="nope")).encode(), "mission_id"),
    (json.dumps({**request(), "evidence": 7}).encode(), "evidence must be text"),
    (b'{"mission_id":"mis_0123456789","mission_id":"mis_0123456789",'
     b'"correlation_id":"cor_existing_1","category":"SAFETY_RISK","evidence":"'
     + SECRET.encode() + b'"}', "duplicate"),
    (b" " * (entry.MAX_REQUEST_BYTES + 1), "too large"),
], ids=["not_json", "not_utf8", "lowercase_category", "padded_category", "extra_key",
        "not_object", "bad_mission_id", "evidence_not_text", "duplicate_key", "too_large"])
def test_entrypoint_invalid_input_exit_2_no_evidence_echo(env, monkeypatch, capsys, raw, field):
    code, out, err = run_entry_inprocess(monkeypatch, capsys, raw=raw)
    assert code == entry.EXIT_INVALID_INPUT == 2
    body = json.loads(out)
    assert body["sequence"] is None and body["pointer_current"] is False
    assert field in body["error"]
    assert SECRET not in out and SECRET not in err
    assert not env.store.exists()


def test_entrypoint_failure_nonzero_no_evidence_echo(env, monkeypatch, capsys):
    codes = set()
    # Refusal: a store whose checkpoint is tampered refuses every append.
    make_broken(env.store)
    code, out, err = run_entry(env, payload=request(evidence=SECRET + " again"))
    assert code == entry.EXIT_REFUSED == 3
    body = json.loads(out)
    assert body["sequence"] is None and body["pointer_current"] is False and body["error"]
    assert SECRET not in out and SECRET not in err
    codes.add(code)
    # Construction failure: the Runtime refuses a blank audit path.
    code, out, err = run_entry(env, payload=request(), JARVIS_AUDIT_DB=" ")
    assert code == entry.EXIT_CONSTRUCTION_FAILED == 4
    assert json.loads(out)["error"] == "construction failed: AuditConfigurationError"
    assert SECRET not in out and SECRET not in err
    codes.add(code)
    # Construction failure: the store path cannot be a directory.
    blocked = env.data.parent / "data-file-as-store"
    blocked.mkdir()
    (blocked / OBJECTIONS_SUBDIR).write_text("x", encoding="utf-8")
    code, out, err = run_entry(env, payload=request(), JARVIS_DATA=str(blocked))
    assert code == 4 and json.loads(out)["sequence"] is None
    assert SECRET not in out and SECRET not in err
    # Invalid input (subprocess) and usage error.
    code, out, err = run_entry(env, raw=b"{" + SECRET.encode())
    assert code == 2 and SECRET not in out and SECRET not in err
    codes.add(code)
    code, out, _ = run_entry(env, args=("--bogus",))
    assert code == 2
    assert codes == {2, 3, 4}


def test_entrypoint_rejects_oversize_evidence(env, monkeypatch, capsys):
    oversize = "x" * (MAX_EVIDENCE_BYTES + 1)
    code, out, err = run_entry_inprocess(
        monkeypatch, capsys, raw=json.dumps(request(evidence=oversize)).encode())
    assert code == 2
    assert json.loads(out)["error"] == "invalid input: evidence exceeds 4096 UTF-8 bytes"
    assert oversize not in out and oversize not in err
    assert not env.store.exists()  # nothing recorded, not even a truncated copy
    multibyte = "\u00e9" * (MAX_EVIDENCE_BYTES // 2) + "x"  # 4097 UTF-8 bytes
    code, out, _ = run_entry_inprocess(
        monkeypatch, capsys, raw=json.dumps(request(evidence=multibyte)).encode())
    assert code == 2 and not env.store.exists()
    exact = "y" * MAX_EVIDENCE_BYTES
    code, out, _ = run_entry(env, payload=request(evidence=exact))
    assert code == 0, out
    assert ObjectionLog(env.store).history()[0].evidence == exact  # stored whole


def test_entrypoint_history_and_verify(env):
    code, out, _ = run_entry(env, args=("--verify",))
    assert (code, json.loads(out)) == (0, {"state": "absent"})
    code, out, _ = run_entry(env, args=("--history", MISSION))
    assert (code, json.loads(out)) == (0, {"mission_id": MISSION, "objections": []})
    assert not env.store.exists()  # read surfaces never create the store

    assert run_entry(env, payload=request())[0] == 0
    assert run_entry(env, payload=request(mission_id=OTHER_MISSION, evidence="other"))[0] == 0
    code, out, _ = run_entry(env, args=("--verify",))
    body = json.loads(out)
    assert code == 0 and body["state"] == "intact" and body["rows"] == 2
    code, out, _ = run_entry(env, args=("--history", MISSION))
    body = json.loads(out)
    assert code == 0 and body["mission_id"] == MISSION
    assert [(o["category"], o["evidence"], o["correlation_id"]) for o in body["objections"]] == [
        ("SAFETY_RISK", SECRET, "cor_existing_1")]
    code, out, _ = run_entry(env, args=("--history", "not-a-mission"))
    assert code == 2 and SECRET not in out

    checkpoint = env.store / "objections.checkpoint"
    lines = checkpoint.read_text(encoding="utf-8").splitlines(keepends=True)
    checkpoint.write_text(lines[0], encoding="utf-8", newline="\n")  # truncation
    code, out, _ = run_entry(env, args=("--verify",))
    assert code == 3
    assert json.loads(out) == {"state": "broken", "reason": "checkpoint truncation detected"}
    code, out, _ = run_entry(env, args=("--history", MISSION))
    assert code == 3 and "checkpoint truncation detected" in json.loads(out)["error"]
    assert SECRET not in out
