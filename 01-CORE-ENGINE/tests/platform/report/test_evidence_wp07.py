"""WP-07 evidence capture (AUD-1211-011, -022): step rows carry the kernel correlation id, exit
code, redacted output tails and parsed test counts for success AND failure; the task diff is stored
at mission end; everything joins by id."""
import builtins
import json
import sqlite3
from contextlib import closing

from jarvis_platform.evidence import redact as R
from jarvis_platform.evidence import store as E
from jarvis_platform.evidence.testparse import parse_pytest, test_evidence, test_framework
from jarvis_platform.mission import MissionState, MissionStore

from tests.platform.report.conftest import DIFF_STAT, FAKE_SECRET, step


# ---- WP-07 acceptance: command, exit code, failing test names and diff, all joinable by id
def test_wp07_acceptance_failing_test_records_join_by_id(seeded, rt, env):
    assert seeded.rec.state is MissionState.FAILED
    ev = E.task_evidence("T-1")                       # by task id, from the DB files (JARVIS_DATA)
    assert ev["found"] and ev["mission_id"] == seeded.mission_id
    ok, bad = ev["steps"]
    assert (ok["status"], ok["returncode"], ok["evidence"]["command"]) == ("dispatched", 0, ["git", "status"])
    assert ok["stdout_tail"] == "On branch jarvis/night/T-1\n"
    assert (bad["status"], bad["returncode"]) == ("failed", 1)             # failure keeps its evidence
    assert bad["evidence"]["command"] == ["python", "-m", "pytest", "-q"]
    assert "1 failed, 1 passed" in bad["stdout_tail"] and bad["stderr_tail"]
    t = bad["evidence"]["tests"]
    assert (t["passed"], t["failed"], t["parsed"]) == (1, 1, True)
    assert t["failed_ids"] == ["tests/test_calc.py::test_add"]
    assert bad["evidence"]["error"].startswith("ToolFailed")
    # the diff, stored once per mission
    assert ev["diff"]["captured"] is True and ev["diff"]["stat"] == DIFF_STAT
    assert ev["diff"]["patch_path"] == str(seeded.ws.patch) and len(ev["diff"]["patch_sha256"]) == 64
    assert seeded.ws.calls == [seeded.ws.ws]
    # joinable: each step's correlation_id is the kernel audit correlation id of that step
    for s in ev["steps"]:
        rows = rt.audit.conn.execute("SELECT phase, tool, decision FROM audit_log WHERE correlation_id=? "
                                     "ORDER BY seq", (s["correlation_id"],)).fetchall()
        assert [r[0] for r in rows] == ["intent", "authorization", "outcome"]
        assert rows[0][1] == s["evidence"]["action"]
        assert rows[-1][2] == ("ok" if s["status"] == "dispatched" else "error")
    assert ok["correlation_id"] != bad["correlation_id"]
    # same answer by mission id and through the live store
    assert E.task_evidence(seeded.mission_id)["steps"] == ev["steps"]
    assert E.task_evidence("T-1", store=seeded.engine.store)["steps"] == ev["steps"]


def test_fake_secret_in_output_is_redacted_everywhere_it_is_stored(seeded, env):
    with closing(sqlite3.connect(str(env.data / "platform_missions.db"))) as c:
        dump = json.dumps(c.execute("SELECT * FROM mission_steps").fetchall(), default=str)
    assert FAKE_SECRET not in dump and "sk-test" not in dump
    assert R.REDACTED in dump
    bad = E.task_evidence("T-1")["steps"][1]
    assert bad["evidence"]["redactions"] >= 1 and "API_KEY=[REDACTED]" in bad["stderr_tail"]


def test_passing_test_run_and_non_command_result(make_engine):
    eng = make_engine([step("a", "t_pytest_ok", ["pytest", "-q"]), step("b", "t_admin", tier=3)])
    mid = eng.create("g")
    eng.run(mid)
    a, b = eng.store.step_records(mid)
    assert a["evidence"]["tests"]["passed"] == 2 and a["evidence"]["tests"]["failed"] == 0
    # a gate refusal: nothing ran, so no exit code or output; the correlation id still joins
    assert (b["status"], b["returncode"], b["stdout_tail"]) == ("denied", None, None)
    assert b["correlation_id"] and b["evidence"]["action"] == "t_admin"
    assert eng.store.steps(mid)[0][:3] == (0, "a", "dispatched")           # old 4-tuple API unchanged


def test_tool_that_raises_has_error_but_no_streams(make_engine):
    eng = make_engine([step("a", "t_crash", ["python", "x.py"])])
    mid = eng.create("g")
    assert eng.run(mid).state is MissionState.FAILED
    (a,) = eng.store.step_records(mid)
    assert a["status"] == "failed" and a["returncode"] is None and a["stdout_tail"] is None
    assert a["evidence"]["error"] == "ValueError: boom" and a["correlation_id"]


def test_stale_capture_is_never_attributed_to_a_later_step(make_engine):
    E.note_result({}, {"ok": True, "returncode": 99, "stdout": "stale"})    # left over from elsewhere
    eng = make_engine([step("b", "t_admin", tier=3)])
    mid = eng.create("g")
    eng.run(mid)
    (b,) = eng.store.step_records(mid)
    assert b["returncode"] is None and b["stdout_tail"] is None


def test_no_workspace_module_is_recorded_not_raised(make_engine, monkeypatch):
    real = builtins.__import__

    def no_workspace(name, *a, **k):
        # integration: only the EVIDENCE store's import is refused. With WP-03 merged the engine's
        # own repo-isolation hook imports the same module and must keep working (it is not optional).
        importer = a[0].get("__name__") if a and isinstance(a[0], dict) else None
        if name.startswith("jarvis_platform.workspace") and importer == "jarvis_platform.evidence.store":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_workspace)
    eng = make_engine([step("a", "t_status", ["git", "status"], tier=0)])
    mid = eng.create("g")
    rec = eng.run(mid, {"task": {"task_id": "T-9", "workspace": {"task_id": "T-9", "path": "p", "branch": "b",
                                                                "base_commit": "c", "original_repo": "r"}}})
    assert rec.state is MissionState.DONE                       # evidence trouble never fails a mission
    me = eng.store.mission_evidence(mid)
    assert me["task_id"] == "T-9" and me["diff"]["captured"] is False
    assert "not available" in me["diff"]["reason"]


def test_mission_without_task_context_stores_no_diff(make_engine):
    eng = make_engine([step("a", "t_status", ["git", "status"], tier=0)])
    mid = eng.create("g")
    eng.run(mid)
    assert eng.store.mission_evidence(mid) is None
    assert E.task_evidence(mid, store=eng.store)["diff"] is None


# ---- migration safety
def test_old_database_gains_the_columns_and_keeps_its_rows(tmp_path):
    p = str(tmp_path / "old.db")
    with closing(sqlite3.connect(p)) as c:
        c.executescript("""
        CREATE TABLE missions (mission_id TEXT PRIMARY KEY, goal TEXT NOT NULL, state TEXT NOT NULL,
          correlation_id TEXT NOT NULL, plan_json TEXT, retries INTEGER NOT NULL DEFAULT 0,
          reason TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL);
        CREATE TABLE mission_steps (seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT NOT NULL,
          idx INTEGER NOT NULL, step_id TEXT, status TEXT NOT NULL, reason TEXT, at REAL NOT NULL);
        INSERT INTO missions VALUES ('mis_OLD', 'g', 'done', 'cor_X', NULL, 0, 'ok', 1.0, 2.0);
        INSERT INTO mission_steps (mission_id, idx, step_id, status, reason, at)
          VALUES ('mis_OLD', 0, 's0', 'dispatched', 'dispatched', 1.5);
        """)
        c.commit()
    with closing(E.open_readonly(p)) as ro:                    # an unmigrated DB still reads
        (row,) = E.read_steps(ro, "mis_OLD")
        assert row["correlation_id"] is None and row["evidence"] is None and row["status"] == "dispatched"
        assert E.read_mission_evidence(ro, "mis_OLD") is None
    for _ in range(2):                                         # migration is idempotent
        store = MissionStore(p)
        row = store.step_records("mis_OLD")[0]
        assert row["step_id"] == "s0" and row["returncode"] is None
        store.log_step("mis_OLD", 1, "s1", "failed", "dispatch raised", None, correlation_id="cor_Y",
                       returncode=2, stdout_tail="o", stderr_tail="e", evidence={"v": 1})
        store._c.close()
    assert E.task_evidence("mis_OLD", missions_db=p)["steps"][-1]["returncode"] == 2
    assert E.task_evidence("nope", missions_db=p)["found"] is False
    assert E.task_evidence("x", missions_db=str(tmp_path / "missing.db"))["found"] is False


# ---- units: tails, redaction, test parsing
def test_tail_is_bounded_and_redaction_runs_before_the_cut():
    big = "A" * 10000 + f" token={FAKE_SECRET} " + "B" * 4000
    f = E.build_step_evidence({"action": "x", "args": {"argv": ["echo", f"--password={FAKE_SECRET}"]}},
                              result={"ok": True, "returncode": 0, "stdout": big, "stderr": 5})
    assert len(f["stdout_tail"].encode()) <= E.TAIL_BYTES and FAKE_SECRET not in f["stdout_tail"]
    assert f["evidence"]["stdout_truncated"] is True and f["evidence"]["stdout_chars"] == len(big)
    assert f["stderr_tail"] is None and FAKE_SECRET not in json.dumps(f)
    assert E.tail("é" * 5000)[0].encode("utf-8").__len__() <= E.TAIL_BYTES


def test_redaction_patterns(monkeypatch):
    monkeypatch.setenv("JARVIS_SECRET_DEMO", "hunter2-hunter2")
    cases = ["Authorization: Bearer abcdefghijklmnopqrstuvwxyz012345", "ghp_" + "a" * 36,
             "AKIAABCDEFGHIJKLMNOP", "https://user:p4ssw0rd!@example.com/x", "DB_PASSWORD='correct horse'",
             "-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----",
             "value hunter2-hunter2 here", '{"api_key": "zzzzzzzzzzzz"}']
    for raw in cases:
        out, n = R.redact_count(raw)
        assert n >= 1 and R.REDACTED in out, raw
    for secret in ("abcdefghijklmnopqrstuvwxyz012345", "p4ssw0rd!", "correct", "MIIE", "hunter2", "zzzzzzzzzzzz"):
        assert all(secret not in R.redact(c) for c in cases)
    plain = "2 passed in 0.10s; max_tokens=4096; password prompt shown"
    assert R.redact(plain) == plain                            # ordinary output is left alone
    assert R.redact(None) == "" and R.redact_count("x", extra_secrets=["x" * 4])[1] == 0


def test_pytest_summary_parsing():
    p = parse_pytest("===== 2 failed, 3 passed, 1 skipped, 4 warnings in 1.20s (0:00:01) =====\n")
    assert (p["passed"], p["failed"], p["skipped"], p["errors"]) == (3, 2, 1, 0)
    p = parse_pytest("ERROR tests/test_a.py::test_x - RuntimeError\nFAILED tests/t.py::T::test_y\n"
                     "\x1b[31m1 failed, 1 error in 0.30s\x1b[0m\n")
    assert (p["failed"], p["errors"]) == (1, 1)
    assert p["failed_ids"] == ["tests/test_a.py::test_x", "tests/t.py::T::test_y"]
    assert parse_pytest("no tests ran in 0.01s")["passed"] == 0
    assert parse_pytest("hello\n3 passed today\n") is None and parse_pytest(None) is None
    assert test_framework("terminal", ["python", "-m", "pytest", "-q"]) == "pytest"
    assert test_framework("terminal", ["C:\\py\\Scripts\\pytest.exe"]) == "pytest"
    assert test_framework("terminal", ["npm", "test"]) == "other"
    assert test_framework("terminal", ["git", "status"]) is None
    assert test_evidence("terminal", ["git", "log"], "5 passed in 1.0s") is None   # not a test command
    assert test_evidence("terminal", ["go", "test"], "ok pkg 0.1s") == {
        "framework": "other", "parsed": False,
        "note": "test command ran but no pytest summary line was found in the captured output"}
    assert test_evidence("app_test_bound", None, "1 passed in 0.1s")["passed"] == 1


# ---- AUD-1211-022: a replaced preflight is named in the lifecycle audit row
def test_lifecycle_audit_row_names_a_preflight_waiver(rt):
    from jarvis_platform.daemon import JarvisDaemon, MissionQueue

    def test_only_waiver():
        return {"blockers": []}
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=test_only_waiver)
    d.start()
    d.stop()
    reasons = [r[0] for r in rt.audit.conn.execute("SELECT reason FROM audit_log ORDER BY seq")]
    started = next(r for r in reasons if r.startswith("daemon.started"))
    assert "strict preflight passed" not in started
    # integration: the WP-00c wording is the single audit text ("PREFLIGHT WAIVER ...", see
    # JarvisDaemon._preflight_note); it still names the replacement
    assert "PREFLIGHT WAIVER" in started and "test_only_waiver" in started
    assert JarvisDaemon(rt=rt, engine=None, queue=MissionQueue())._preflight_label() == "strict preflight passed"
