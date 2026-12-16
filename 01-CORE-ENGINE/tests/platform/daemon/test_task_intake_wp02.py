"""Roadmap WP-02 task intake (AUD-1211-003; Owner Decision 39): CLI verbs, queue schema, daemon
pass-through of context["task"].

Acceptance test (roadmap): a submitted task appears in the queue, survives a restart (the queue DB
is reopened), runs at the next daemon tick; cancel works before start.

Where a daemon is started here the kernel preflight is SIMULATED as passing (injected, in-process
test hook): a developer host cannot produce a real pass. The planner is the offline "fake" one."""
import os
import sqlite3
import sys
import types
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from jarvis_platform import __main__ as M
from jarvis_platform.daemon import JarvisDaemon, MissionQueue, QState, intake
from jarvis_platform.daemon.queue import prepare_queue_db
from tests.platform._provenance import ProvenanceAudit, seed


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "workspace").mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    home = tmp_path / "jhome"   # NOT tmp_path: a task repo inside JARVIS_HOME is always denied
    home.mkdir()
    # Phase 4: the fixture repo is approved the way an operator does it (approved-repo registry)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    for k, v in {"JARVIS_HOME": home, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN"):
        monkeypatch.delenv(k, raising=False)
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    return SimpleNamespace(tmp=tmp_path, data=data, repo=str(repo), real_repo=os.path.realpath(str(repo)),
                           qdb=prepare_queue_db(str(data)), audit_db=str(data / "jarvis_audit.db"))


def audit_rows(env):
    return AuditLog(env.audit_db).conn.execute(
        "SELECT phase, actor, tool, decision, reason FROM audit_log ORDER BY seq").fetchall()


def submit(capsys, *args):
    capsys.readouterr()
    code = M.main(["submit", *args])
    out = capsys.readouterr()
    return code, out.out, out.err


class FakeRt:
    def __init__(self, audit=None):
        self.halted = False
        self.kill_switch = self
        self.audit = audit       # JV-SEC-107: a claiming daemon checks queue rows against it

    def status(self):
        return SimpleNamespace(halted=self.halted, detail="")

    def preflight(self):
        return {"blockers": []}


class RecordingEngine:
    """Records what the daemon hands to the mission: (mission id, context or the string 'no-arg')."""
    def __init__(self):
        self.goals, self.calls = [], []

    def create(self, goal):
        self.goals.append(goal)
        return f"mis_{len(self.goals)}"

    def run(self, mid, *ctx):
        self.calls.append((mid, ctx[0] if ctx else "no-arg"))
        return SimpleNamespace(state=SimpleNamespace(value="DONE"), reason="")


# ------------------------------------------------------------------ queue schema
def test_old_queue_db_is_migrated_and_keeps_its_rows(tmp_path):
    p = str(tmp_path / "q.db")
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE queue (
          id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT NOT NULL, priority INTEGER NOT NULL,
          state TEXT NOT NULL, mission_id TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
          strategy TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
          started_at REAL, finished_at REAL);
        INSERT INTO queue (goal,priority,state,created_at) VALUES ('old row',5,'QUEUED',1.0);
    """)
    c.commit()
    c.close()
    q = MissionQueue(p)
    old = q.get(1)
    assert (old.goal, old.repo, old.budget_json, old.actor, old.budget) == ("old row", "", "", "", {})
    new = seed(q, "new row", repo="/r", budget={"max_steps": 3}, actor="cli:x")
    q.close()
    q2 = MissionQueue(p)                      # second open: the migration is a no-op
    got = q2.get(new)
    assert (got.repo, got.budget, got.actor) == ("/r", {"max_steps": 3}, "cli:x")
    assert q2.get(1).goal == "old row" and intake.task_context(q2.get(1)) is None
    assert intake.task_context(got) == {"id": str(new), "repo": "/r", "budget": {"max_steps": 3},
                                        "created_at": got.created_at}   # budget-row owner (review N3)


@pytest.mark.xfail(strict=True, reason="JV-SEC-107: the migration marks a pending row without submit "
                                       "provenance FAILED (a fresh audited submission is required); "
                                       "it no longer stays QUEUED")
def test_old_queue_db_pending_row_stays_queued(tmp_path):
    p = str(tmp_path / "q.db")
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE queue (
          id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT NOT NULL, priority INTEGER NOT NULL,
          state TEXT NOT NULL, mission_id TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
          strategy TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
          started_at REAL, finished_at REAL);
        INSERT INTO queue (goal,priority,state,created_at) VALUES ('old row',5,'QUEUED',1.0);
    """)
    c.commit()
    c.close()
    assert MissionQueue(p).get(1).state is QState.QUEUED


def test_plain_enqueue_still_works_and_bad_types_are_refused():
    q = MissionQueue()
    i = seed(q, "internal work", 7, "s", actor="")
    it = q.get(i)
    assert (it.priority, it.strategy, it.repo, it.actor, it.budget) == (7, "s", "", "", {})
    with pytest.raises(ValueError):
        q.enqueue("x", budget="not a dict", submit_corr="cor_test")
    with pytest.raises(ValueError):
        q.enqueue("x", repo=None, submit_corr="cor_test")


def test_a_task_cancelled_between_pick_and_claim_is_never_claimed(tmp_path):
    """The CLI/API cancels from another connection while the daemon is claiming."""
    p = str(tmp_path / "q.db")
    daemon_q, cli_q = MissionQueue(p), MissionQueue(p)
    first, second = seed(daemon_q, "first"), seed(daemon_q, "second")
    real = daemon_q._c
    done = {"n": 0}

    class Proxy:
        def execute(self, sql, *a):
            if sql.startswith("UPDATE queue SET state=?, started_at=?") and not done["n"]:
                done["n"] = 1
                assert cli_q.cancel(first) is True        # lands after the SELECT, before the UPDATE
            return real.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(real, name)
    daemon_q._c = Proxy()
    got = daemon_q.claim_next()
    assert done["n"] == 1 and got.id == second
    assert daemon_q.get(first).state is QState.CANCELLED and daemon_q.get(second).state is QState.RUNNING


# ------------------------------------------------------------------ acceptance (roadmap WP-02)
def test_submit_list_survives_restart_and_runs_at_next_tick(env, capsys):
    code, out, err = submit(capsys, "investigate the failing test", "--repo", env.repo,
                            "--max-minutes", "30", "--max-cost", "2.5", "--max-steps", "10")
    assert code == 0
    tid = int(out.strip())                                   # stdout is the task id, nothing else
    assert f"queued task {tid}" in err and "started nothing" in err
    assert M.main(["list"]) == 0
    listed = capsys.readouterr().out
    assert f"{tid}\tQUEUED\tcli:" in listed and "investigate the failing test" in listed

    # A first daemon starts and stops on the queue file without ticking (review F4): start() runs
    # the crash-recovery step (interrupt_running), which must leave a QUEUED task alone.
    q1 = MissionQueue(env.qdb)
    eng1 = RecordingEngine()
    d1 = JarvisDaemon(rt=FakeRt(), engine=eng1, queue=q1, sleep=lambda s: None)
    d1.start()
    d1.stop()
    assert eng1.goals == [] and q1.get(tid).state is QState.QUEUED
    q1.close()

    # restart: nothing is kept in memory; the second daemon opens the same file again
    q = MissionQueue(env.qdb)
    item = q.get(tid)
    budget = {"wall_clock_s": 1800.0, "max_cost_usd": 2.5, "max_steps": 10}
    assert item.state is QState.QUEUED and item.repo == env.real_repo
    assert item.budget == budget and item.actor.startswith("cli:")

    # the write was audited with the actor, before the queue row existed (two rows, one correlation)
    rows = audit_rows(env)
    assert [(r[0], r[2], r[3]) for r in rows] == [("authorization", None, "allow"),
                                                 ("authorization", None, "info")]
    assert rows[0][1] == item.actor and rows[0][4].startswith("task.submit: binding=")
    assert "; repo=" in rows[0][4]
    assert rows[1][4].startswith(f"task.queued: id={tid};")

    # next tick of a (re)started daemon claims it and hands repo + budget to the mission
    eng = RecordingEngine()
    d = JarvisDaemon(rt=FakeRt(AuditLog(env.audit_db)), engine=eng, queue=q, sleep=lambda s: None)
    d.start()
    assert q.get(tid).state is QState.QUEUED                 # the restart did not interrupt it
    res = d.tick()
    assert res["ran"] == [{"queue_id": tid, "mission_id": "mis_1", "outcome": "DONE", "reason": ""}]
    assert eng.goals == ["investigate the failing test"]
    assert eng.calls == [("mis_1", {"task": {"id": str(tid), "repo": env.real_repo, "budget": budget,
                                              "created_at": item.created_at}})]
    assert q.get(tid).state is QState.DONE and q.get(tid).mission_id == "mis_1"


def test_submitted_task_reaches_the_real_mission_engine_through_build_daemon(env, capsys):
    code, out, _ = submit(capsys, "write a summary", "--repo", env.repo, "--max-steps", "4")
    assert code == 0
    tid = int(out.strip())
    d = M.build_daemon()                                     # production wiring, offline fake planner
    d._preflight = lambda: {"blockers": []}                  # SIMULATED pass (in-process DI hook)
    seen = []
    real_run = d.engine.run

    def spy(mid, context=None):
        seen.append(context)
        return real_run(mid, context)
    d.engine.run = spy
    d.start()
    res = d.tick()
    d.stop()
    assert [r["queue_id"] for r in res["ran"]] == [tid]
    item = d.queue.get(tid)
    assert seen == [{"task": {"id": str(tid), "repo": env.real_repo, "budget": {"max_steps": 4},
                              "created_at": item.created_at}}]
    assert item.state in (QState.DONE, QState.FAILED) and item.mission_id   # it ran; outcome is the gates' call
    assert d.engine.store.get(item.mission_id).goal == "write a summary"


def test_internal_enqueue_keeps_the_old_engine_call():
    q = MissionQueue()
    audit = ProvenanceAudit()
    seed(q, "internal", audit=audit)
    eng = RecordingEngine()
    d = JarvisDaemon(rt=FakeRt(audit), engine=eng, queue=q, sleep=lambda s: None)
    d.start()
    d.tick()
    assert eng.calls == [("mis_1", "no-arg")]


def test_cancel_before_start(env, capsys):
    code, out, _ = submit(capsys, "do not run me", "--repo", env.repo)
    tid = int(out.strip())
    assert M.main(["cancel", str(tid)]) == 0
    assert f"task {tid} cancelled" in capsys.readouterr().out
    q = MissionQueue(env.qdb)
    assert q.get(tid).state is QState.CANCELLED
    eng = RecordingEngine()
    d = JarvisDaemon(rt=FakeRt(), engine=eng, queue=q, sleep=lambda s: None)
    d.start()
    assert d.tick()["ran"] == [] and eng.goals == []         # a cancelled task never runs
    reasons = [r[4] for r in audit_rows(env)]
    assert f"task.cancel: id={tid}" in reasons
    assert M.main(["cancel", str(tid)]) == 2                  # already cancelled: refused, said so
    assert "only a QUEUED task can be cancelled" in capsys.readouterr().out


def test_cancel_running_points_to_halt_and_changes_nothing(env, capsys):
    code, out, _ = submit(capsys, "long job", "--repo", env.repo)
    tid = int(out.strip())
    q = MissionQueue(env.qdb)
    assert q.claim_next().id == tid                          # the daemon started it
    n = len(audit_rows(env))
    assert M.main(["cancel", str(tid)]) == 2
    msg = capsys.readouterr().out
    assert f"task {tid} is RUNNING" in msg and "halt" in msg and "Nothing was changed" in msg
    assert q.get(tid).state is QState.RUNNING and len(audit_rows(env)) == n
    assert M.main(["cancel", "999"]) == 1 and "unknown task 999" in capsys.readouterr().out


# ------------------------------------------------------------------ CLI refusals
@pytest.mark.parametrize("args", [
    ["submit"],                                              # no goal
    ["submit", "goal"],                                      # no --repo
    ["submit", "goal", "--repo"],                            # flag without a value
    ["submit", "goal", "--repo", "{repo}", "--no-strict"],   # unknown flag
    ["submit", "goal", "--repo", "{repo}", "--force", "1"],
    ["submit", "goal", "extra", "--repo", "{repo}"],         # two goals
    ["submit", "goal", "--repo", "{repo}", "--repo", "{repo}"],
    ["submit", "goal", "--repo", "{repo}/does-not-exist"],
    ["submit", "   ", "--repo", "{repo}"],
    ["submit", "g" * 8001, "--repo", "{repo}"],
    ["submit", "goal", "--repo", "{repo}", "--max-minutes", "0"],
    ["submit", "goal", "--repo", "{repo}", "--max-minutes", "nan"],
    ["submit", "goal", "--repo", "{repo}", "--max-cost", "-1"],
    ["submit", "goal", "--repo", "{repo}", "--max-steps", "1.5"],
    ["submit", "goal", "--repo", "{repo}", "--max-steps", "0"],
    ["list", "--all"],
    ["cancel"],
    ["cancel", "abc"],
    ["cancel", "1", "--force"],
    ["report"],
    ["report", "-1"],
])
def test_bad_cli_input_is_refused_with_64_and_writes_nothing(env, capsys, args):
    assert M.main([a.replace("{repo}", env.repo) for a in args]) == 64
    assert "usage: python -m jarvis_platform submit" in capsys.readouterr().out
    assert not os.path.exists(env.qdb) and not os.path.exists(env.audit_db)


def test_existing_verbs_and_unknown_flag_refusal_are_unchanged(env, capsys):
    assert M.main(["status"]) == 1                           # no snapshot yet
    assert M.main(["bogus"]) == 64
    assert M.main(["status", "--x"]) == 64
    assert M.main(["once", "--no-strict"]) == 64
    assert "refused: --no-strict was removed" in capsys.readouterr().out
    assert M.main(["daemon", "--api", "--force"]) == 64


def test_a_goal_at_the_length_limit_is_accepted(env, capsys):
    code, out, _ = submit(capsys, "g" * 8000, "--repo", env.repo)
    assert code == 0 and MissionQueue(env.qdb).get(int(out.strip())).goal == "g" * 8000


def test_plain_directory_is_accepted_with_a_note(env, capsys, monkeypatch):
    plain = env.tmp / "plain"
    plain.mkdir()
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(plain))
    code, out, err = submit(capsys, "goal", "--repo", str(plain))
    assert code == 0 and "not a git repository" in err
    assert MissionQueue(env.qdb).get(int(out.strip())).budget == {}


def test_submit_is_refused_while_the_halt_file_is_present(env, capsys):
    open(os.environ["JARVIS_HALT_FILE"], "w").close()
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 3 and "JARVIS is halted" in out and "halt file present" in out and "not queued" in out
    assert MissionQueue(env.qdb).counts()["QUEUED"] == 0
    assert not os.path.exists(env.audit_db)                  # refused before the audit log is opened


def test_submit_is_refused_on_a_halt_held_only_in_the_safety_db(env, capsys, monkeypatch):
    """Review F3: the CLI reads the real kill switch, like the API. No HALT file exists here."""
    import core.safety as safety
    safety.KillSwitch(os.environ["JARVIS_SAFETY_DB"], os.environ["JARVIS_HALT_FILE"]).trip("test halt")
    monkeypatch.setattr(safety, "_LATCH_REASON", None)       # a new CLI process has no latch yet
    assert not os.path.lexists(os.environ["JARVIS_HALT_FILE"])
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 3 and "JARVIS is halted" in out and "TRIPPED" in out and "not queued" in out
    assert MissionQueue(env.qdb).counts()["QUEUED"] == 0
    assert M.main(["list"]) == 0                             # reading stays possible while halted


@pytest.mark.parametrize("error", [PermissionError("denied"), OSError("io"), RuntimeError("boom")])
def test_submit_fails_closed_when_the_halt_state_cannot_be_read(env, capsys, monkeypatch, error):
    """Review F3: any error reading the kill switch counts as halted (same rule as the API)."""
    import core.safety as safety

    def broken(self):
        raise error
    monkeypatch.setattr(safety.KillSwitch, "status", broken)
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 3 and "could not be read" in out and type(error).__name__ in out
    assert "treated as halted" in out and "not queued" in out
    assert MissionQueue(env.qdb).counts()["QUEUED"] == 0


def test_submit_fails_closed_on_a_halt_path_the_runtime_would_refuse(env, capsys, monkeypatch):
    monkeypatch.setenv("JARVIS_HALT_FILE", "relative/HALT")  # Runtime refuses a relative state path
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 3 and "treated as halted" in out
    assert MissionQueue(env.qdb).counts()["QUEUED"] == 0


def test_cancel_is_still_possible_while_halted(env, capsys):
    """Unchanged by F3: removing queued work needs no halt check (same as the API)."""
    code, out, _ = submit(capsys, "queued before the halt", "--repo", env.repo)
    tid = int(out.strip())
    open(os.environ["JARVIS_HALT_FILE"], "w").close()
    assert M.main(["cancel", str(tid)]) == 0
    assert MissionQueue(env.qdb).get(tid).state is QState.CANCELLED


def test_a_missing_audit_log_is_audit_unavailable_not_success(env, capsys, monkeypatch):
    """Review F1: audit None is never treated as "written". Nothing changes."""
    q = MissionQueue(env.qdb)
    with pytest.raises(intake.AuditUnavailable, match="audit log unavailable: task not queued"):
        intake.submit_task(q, None, goal="g", repo=env.real_repo, budget={}, actor="cli:x")
    assert sum(q.counts().values()) == 0
    tid = seed(q, "queued earlier", repo=env.real_repo, actor="cli:x")
    assert intake.cancel_task(q, None, tid, "cli:x") == (
        "audit", "audit log unavailable: task not cancelled")
    assert q.get(tid).state is QState.QUEUED
    assert intake.audit_task(None, "cli:x", "allow", "x") is None

    monkeypatch.setattr(intake, "_open_audit", lambda data: None)        # the CLI path
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 1 and "audit log unavailable: nothing was changed" in out
    assert M.main(["cancel", str(tid)]) == 1
    assert "audit log unavailable: nothing was changed" in capsys.readouterr().out
    assert q.counts()["QUEUED"] == 1 and q.get(tid).state is QState.QUEUED


def test_list_says_when_it_stops_at_the_limit(env, capsys, monkeypatch):
    for n in range(3):
        submit(capsys, f"goal {n}", "--repo", env.repo)
    capsys.readouterr()
    assert M.main(["list"]) == 0 and "showing the first" not in capsys.readouterr().out
    monkeypatch.setattr(intake, "LIST_LIMIT", 2)
    assert M.main(["list"]) == 0
    assert "(showing the first 2 tasks in queue order; there may be more)" in capsys.readouterr().out


def test_no_audit_row_no_write(env, capsys, monkeypatch):
    class Broken:
        def record_authorization(self, *a, **k):
            raise OSError("read-only file system")
    monkeypatch.setattr(intake, "_open_audit", lambda data: Broken())
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 1 and "audit log not writable: task not queued" in out
    q = MissionQueue(env.qdb)
    assert q.counts()["QUEUED"] == 0
    tid = seed(q, "queued earlier", repo=env.real_repo, actor="cli:x")
    assert M.main(["cancel", str(tid)]) == 1
    assert "audit log not writable: task not cancelled" in capsys.readouterr().out
    assert q.get(tid).state is QState.QUEUED
    monkeypatch.setattr(intake, "_open_audit", lambda data: (_ for _ in ()).throw(OSError("denied")))
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    assert code == 1 and "audit log not available" in out and q.counts()["QUEUED"] == 1


def test_missing_data_dir_is_a_config_error(env, capsys, monkeypatch):
    monkeypatch.setenv("JARVIS_DATA", str(env.tmp / "nope"))
    assert M.main(["list"]) == 78
    assert "data directory not found" in capsys.readouterr().out
    assert not os.path.exists(env.tmp / "nope")


def test_list_with_no_tasks(env, capsys):
    assert M.main(["list"]) == 0 and capsys.readouterr().out.strip() == "no tasks"


# ------------------------------------------------------------------ report
def test_report_says_clearly_when_the_report_module_is_absent(env, capsys, monkeypatch):
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    tid = out.strip()
    monkeypatch.setitem(sys.modules, "jarvis_platform.report", None)     # import raises ImportError
    assert M.main(["report", tid]) == 1
    msg = capsys.readouterr().out
    assert "report unavailable" in msg and "jarvis_platform.report.morning" in msg
    assert f"Task {tid} is QUEUED" in msg
    assert M.main(["report", "424242"]) == 1 and "unknown task 424242" in capsys.readouterr().out


def test_report_says_clearly_when_the_report_module_is_broken(env, capsys, monkeypatch):
    """Review F6: a report module that fails at import time (not ImportError) is no traceback."""
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    tid = out.strip()

    class Broken(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("broken at import time")
    monkeypatch.setitem(sys.modules, "jarvis_platform.report", Broken("jarvis_platform.report"))
    monkeypatch.delitem(sys.modules, "jarvis_platform.report.morning", raising=False)
    assert M.main(["report", tid]) == 1
    assert "report unavailable" in capsys.readouterr().out


def test_report_delegates_to_the_report_module_with_the_configured_data_dir(env, capsys, monkeypatch):
    """REVIEW-features S3: the verb hands its flags to morning.main with Sources(data_dir=JARVIS_DATA,
    audit_db=the bootstrap-resolved audit DB) and returns the report module's exit code."""
    code, out, _ = submit(capsys, "goal", "--repo", env.repo)
    tid = out.strip()
    pkg, morning = types.ModuleType("jarvis_platform.report"), types.ModuleType("jarvis_platform.report.morning")
    seen = []
    morning.Sources = lambda **kw: kw

    def fake_main(argv, sources=None):
        seen.append((argv, sources))
        print(f"# Morning Report for task {argv[0]!r}")
        return 0
    morning.main = fake_main
    pkg.morning = morning
    monkeypatch.setitem(sys.modules, "jarvis_platform.report", pkg)
    monkeypatch.setitem(sys.modules, "jarvis_platform.report.morning", morning)
    assert M.main(["report", tid]) == 0
    assert capsys.readouterr().out.strip() == f"# Morning Report for task '{tid}'"
    assert M.main(["report", tid, "--verify"]) == 0
    assert seen[-1][0] == [tid, "--verify"]
    assert seen[-1][1]["data_dir"] == os.environ["JARVIS_DATA"] and seen[-1][1]["audit_db"]
    morning.main = lambda argv, sources=None: 1          # MISMATCH passes through
    assert M.main(["report", tid, "--verify"]) == 1
    morning.main = lambda argv, sources=None: (_ for _ in ()).throw(KeyError("no evidence"))
    assert M.main(["report", tid]) == 1 and "failed: report for task" in capsys.readouterr().out
