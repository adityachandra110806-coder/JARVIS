"""M1 Night Shift, end to end on the REAL daemon path (Phase 4 lane F1; Decisions 39/41/43/45).

intake API (POST /api/tasks) -> daemon tick -> per-task worktree (WP-03) -> plan: code edit +
git add/commit + sandbox_test_run -> halt watcher and budget guard active, all keyed by ONE task
key -> evidence (WP-07) -> Morning Report (WP-08) that verifies against the records, with the
user's repository untouched. Plus a halt tripped mid-run and a budget stop mid-run.

[TEST-WAIVER] What is NOT real here, and only here:
  * kill-switch binding: the TEST-ONLY `b6_binding` fixture (emulated B6 enrollment on a
    disposable layout; a Windows host cannot verify the real one);
  * preflight: `sim_preflight` injected in-process (the REAL kernel preflight runs; only the
    host-OS blockers of a developer laptop are waived, and the audit row says so);
  * sandbox: a fake SandboxRunner injected through test DI (no container engine on this host).
    It starts nothing; it records how the wiring looked while the "container" ran. Container
    isolation itself is NOT exercised by this file (that is the requires_docker suite);
  * planner: a scripted provider (no model call).
Everything else is production code: build_daemon(), the API server, the queue, MissionEngine,
MissionRunner and the kernel gates, the real tools (app_write_files, terminal_exec with real git,
sandbox_test_run), procs, BudgetGuard, the evidence store and the report."""
import json
import os
import subprocess
import threading
import time
import urllib.request
from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from jarvis_platform import __main__ as M
from jarvis_platform import sandbox, task_wiring
from jarvis_platform.api.server import build_api_context, make_server
from jarvis_platform.budget import read_budget_record
from jarvis_platform.budget.usage import set_active_meter
from jarvis_platform.daemon import QState, procs
from jarvis_platform.report import morning
from jarvis_platform.sandbox import routing
from jarvis_platform.sim.harness import SIM_PREFLIGHT_WAIVER, sim_preflight
from jarvis_platform.sim.llm import ScriptedProvider
from jarvis_platform.workspace import isolation as iso
from tests._hermetic_git import hermetic_git_env

GOAL = "add a mul function to calc and run its tests"
COMMIT_MSG = "add mul to calc"
OLD_APP = "def add(a, b):\n    return a + b\n"
NEW_APP = OLD_APP + "\n\ndef mul(a, b):\n    return a * b\n"
PLAN = [
    {"action": "app_write_files", "args": {"name": "calc", "files": [{"path": "app.py", "content": NEW_APP}]}},
    {"action": "terminal_exec", "args": {"argv": ["git", "add", "calc/app.py"]}},
    {"action": "terminal_exec", "args": {"argv": ["git", "commit", "-m", COMMIT_MSG]}},
    {"action": "sandbox_test_run", "args": {"argv": ["python", "-m", "pytest", "-q"]}},
]
ROOTFUL = {"status": "ADVISORY", "advisory": True, "engine": "docker", "rootless": False,
           "docker_group": True, "label": sandbox.ROOTFUL_ENGINE_LABEL,
           "downgrades": ["kill_switch_os_enforced", "scope_guard_os_enforced"],
           "verdict": f"ADVISORY - {sandbox.ROOTFUL_ENGINE_LABEL}: (test probe)"}


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       env=hermetic_git_env())
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


class FakeSandboxRunner:
    """TEST-ONLY stand-in for the WP-04 SandboxRunner. Starts nothing."""

    def __init__(self):
        self.calls, self.seen, self.stopped = [], [], []
        self.running = set()
        self.stop_seen = threading.Event()
        self.during = None        # optional hook(task_id) -> SandboxResult, run while "the container runs"
        self.probe = None         # filled by the fixture: () -> dict of the live wiring

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        self.calls.append({"argv": list(argv), "workdir": workdir, "network": network, "env": env,
                           "task_id": task_id, "cwd": cwd})
        self.seen.append(self.probe(workdir, task_id))
        self.running.add(task_id)
        try:
            if self.during is not None:
                return self.during(task_id)
            return sandbox.SandboxResult(ok=True, returncode=0, stdout="...\n3 passed in 0.12s\n",
                                         stderr="", timed_out=False, sandboxed=True,
                                         label=sandbox.SANDBOX_LABEL)
        finally:
            self.running.discard(task_id)

    def engine_security(self):   # [TEST-WAIVER] the tier-1 gate (Council S2) needs ROOTLESS
        return {"rootless": True, "detail": "fake runner: rootless (test)"}

    def engine_seccomp(self):    # [TEST-WAIVER] JV-SEC-209: the gate also needs seccomp evidence
        return {"seccomp": True, "detail": "fake runner: seccomp default profile (test)"}

    def stop_task(self, task_id):
        self.stopped.append(task_id)
        if task_id in self.running:
            self.running.discard(task_id)
            self.stop_seen.set()
            return 1
        return 0


def killed_result():
    return sandbox.SandboxResult(ok=False, returncode=137, stdout="", stderr="container killed",
                                 timed_out=False, sandboxed=True, label=sandbox.SANDBOX_LABEL)


@pytest.fixture
def world(tmp_path, monkeypatch, b6_binding):
    # JARVIS's own tree and the user's repository are SIBLINGS: a task repository inside
    # JARVIS_HOME / JARVIS_DATA is (rightly) not a place a task may work in
    home = tmp_path / "jarvis"
    app = home / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in governance file\n")
    (app / "workspace").mkdir()
    data = home / "data"
    data.mkdir()
    (home / "halt").mkdir()
    halt_file = home / "halt" / "HALT"
    for k, v in {"JARVIS_HOME": home, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": halt_file,
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN"):
        monkeypatch.delenv(k, raising=False)
    b6_binding(data / "jarvis_safety.db", halt_file)          # [TEST-WAIVER] emulated B6 binding

    # the user's repository: one commit on master, identity in the repo's own config
    repo = tmp_path / "user_repo"
    (repo / "calc").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "master")
    git(repo, "config", "user.email", "user@example.invalid")
    git(repo, "config", "user.name", "user")
    (repo / "calc" / "app.py").write_text(OLD_APP, newline="\n")
    (repo / "calc" / "test_app.py").write_text(
        "import app\n\n\ndef test_add():\n    assert app.add(1, 2) == 3\n", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture")
    # the operator's approved-repo list (lane F2's registry reads it; unused before that lands)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", os.path.realpath(str(repo)))

    runner = FakeSandboxRunner()                               # [TEST-WAIVER] fake SandboxRunner (DI)
    monkeypatch.setattr(sandbox, "get_runner", lambda: runner)
    monkeypatch.setattr(routing, "get_runner", lambda: runner)
    monkeypatch.setattr(sandbox, "_in_docker_group", lambda: False)   # tier-1 gate: verified rootless
    monkeypatch.setattr(sandbox, "_verified", {})
    kills = []
    real_kill_task = procs.kill_task
    monkeypatch.setattr(procs, "kill_task", lambda tid: (kills.append(tid), real_kill_task(tid))[1])

    d = M.build_daemon()                                       # production wiring, production dispatcher

    def waiver():                                              # [TEST-WAIVER] sim preflight
        return sim_preflight(d.rt)
    waiver.waiver_name = SIM_PREFLIGHT_WAIVER
    d._preflight = waiver
    d._engine_probe = lambda: dict(ROOTFUL)                    # a rootful engine, to see it surfaced
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    provider = ScriptedProvider(d.engine.planner.dispatcher.tier)
    provider.script(GOAL, PLAN)
    d.engine.planner.provider.inner = provider                 # stays behind the MeteredProvider
    d.halt_watcher.interval_s = 0.05
    guard = d.engine.budget.guard
    guard.stop_watchdog()
    guard.start_watchdog(0.05)

    def probe(workdir, task_id):
        active = iso.active_workspace()
        return {"active_ws": active.path if active is not None else None,
                "procs_current": procs.current_task(),
                "procs_entry": procs.registered().get(task_id),
                "routing": routing.task_for_path(workdir),
                "wiring": task_wiring.active_tasks().get(task_id),
                "budget_task": d.engine.budget.current_task(),
                "app_py": open(os.path.join(workdir, "calc", "app.py"), encoding="utf-8").read(),
                "head_subject": git(workdir, "log", "-1", "--format=%s"),
                "branch": git(workdir, "rev-parse", "--abbrev-ref", "HEAD"),
                "halt_watcher_running": d.halt_watcher.running,
                "thread": threading.current_thread()}
    runner.probe = probe

    srv = make_server(build_api_context(d), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(method, path, body=None):
        req = urllib.request.Request(
            base + path, method=method, headers={"X-Jarvis-Token": srv.ctx.token},
            data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")

    w = SimpleNamespace(d=d, data=data, repo=repo, runner=runner, provider=provider, kills=kills,
                        guard=guard, call=call, stopped=False)

    def stop():
        if not w.stopped:
            w.stopped = True
            d.stop()
    w.stop = stop
    try:
        yield w
    finally:
        stop()
        srv.shutdown()
        srv.server_close()
        guard.close()
        set_active_meter(None)
        procs.kill_all()
        procs.set_current_task(None)


def submit(w, **limits):
    code, body = w.call("POST", "/api/tasks", {"goal": GOAL, "repo": str(w.repo), **limits})
    assert code == 201 and body["task"]["state"] == "QUEUED"
    return body["id"], str(body["id"])


def one_tick(w):
    """What `once` does (start, one tick with the halt watcher running), without the final stop
    so the test can look at the live state first."""
    w.d.start()
    w.d._halt_watch(True)
    return w.d.tick()


def worktree_of(w, key):
    return os.path.join(str(w.data), "task_worktrees", key)


def assert_wiring_closed(key):
    assert task_wiring.active_tasks() == {} and task_wiring.last_errors() == []
    assert routing._workspaces == {}
    assert key not in procs.registered() and procs.current_task() == procs.UNTRACKED
    assert iso.active_workspace() is None


def assert_user_repo_untouched(w, before, key, released=True):
    assert iso.original_fingerprint(str(w.repo))["digest"] == before["digest"]
    assert git(w.repo, "rev-parse", "--abbrev-ref", "HEAD") == "master"
    assert git(w.repo, "status", "--porcelain") == ""
    assert (w.repo / "calc" / "app.py").read_text() == OLD_APP
    # released, or (after a HALT, Council S3) kept for the operator
    assert os.path.isdir(worktree_of(w, key)) is (not released)


def assert_planner_never_saw_the_task(w):
    assert w.provider.calls
    for _goal, ctx in w.provider.calls:
        assert "task" not in ctx
        assert str(w.repo) not in json.dumps(ctx, default=str) and "budget" not in ctx


def report_of(w, key):
    w.stop()                                                   # no audit row is written after this
    text = morning.render(key)
    assert morning.verify(key) == []
    return text


# ------------------------------------------------------------------ the acceptance run
def test_submitted_task_runs_in_a_worktree_and_the_report_verifies(world):
    w = world
    before = iso.original_fingerprint(str(w.repo))
    tid, key = submit(w, max_minutes=30, max_steps=20)
    res = one_tick(w)

    # --- the daemon ran the task to DONE
    (ran,) = res["ran"]
    mid = ran["mission_id"]
    assert ran["queue_id"] == tid and ran["outcome"] == "DONE", ran
    assert w.d.queue.get(tid).state is QState.DONE and w.d.queue.get(tid).mission_id == mid
    assert [s[2] for s in w.d.engine.store.steps(mid)] == ["dispatched"] * 4

    # --- ONE task key everywhere, seen from inside the sandboxed test step
    (call,), (seen,) = w.runner.calls, w.runner.seen
    wt = seen["active_ws"]
    assert call["task_id"] == key and call["network"] is False and call["env"] is None
    assert call["argv"] == ["python", "-m", "pytest", "-q"]
    assert os.path.normcase(call["workdir"]) == os.path.normcase(os.path.realpath(worktree_of(w, key)))
    assert wt is not None and os.path.normcase(wt) == os.path.normcase(call["workdir"])   # WP-03 scope
    assert seen["procs_current"] == key                                   # WP-05 current task
    assert seen["procs_entry"] is not None and seen["procs_entry"]["container"] is True
    assert seen["routing"] == (key, wt)                                   # WP-04 routing
    assert seen["wiring"] == wt
    assert seen["budget_task"] == key                                     # WP-06 metering key
    assert seen["thread"] is threading.current_thread()                   # bound in the dispatching thread
    assert seen["halt_watcher_running"] is True                           # halt hook active
    # the earlier steps really happened in the worktree, on the task's own branch
    assert seen["app_py"] == NEW_APP and seen["head_subject"] == COMMIT_MSG
    assert seen["branch"] == f"jarvis/night/{key}"

    # --- the budget guard supervised the run under the same key
    u = read_budget_record(key, os.path.join(str(w.data), "platform_budget.db"))
    assert u["found"] and u["state"] == "FINISHED" and u["steps"] == 4 and u["mission_id"] == mid
    assert u["limits"]["wall_clock_s"] == 1800.0 and u["limits"]["max_steps"] == 20
    assert w.d.engine.budget.kills == {}                                  # no budget stop
    assert w.kills == [key] and w.runner.stopped == [key]                 # only the end-of-task sweep

    # --- the scope is closed, the user's repository is where it was
    assert_wiring_closed(key)
    assert_user_repo_untouched(w, before, key)
    assert git(w.repo, "log", "-1", "--format=%s", f"jarvis/night/{key}") == COMMIT_MSG
    assert_planner_never_saw_the_task(w)

    # --- the mission-end diff came from the scope's own record (after the release)
    diff = w.d.engine.store.mission_evidence(mid)["diff"]
    assert diff["captured"] is True and diff["released"] is True
    assert diff["source"] == "workspace.isolation.last_result"
    assert diff["branch"] == f"jarvis/night/{key}" and "calc/app.py" in diff["stat"]
    with open(diff["patch_path"], encoding="utf-8") as f:
        assert "+def mul(a, b):" in f.read()

    # --- the engine check is surfaced: live state, /api/state, snapshot file, "started" audit row
    code, st = w.call("GET", "/api/state")
    assert code == 200 and st["sandbox_engine"]["status"] == "ADVISORY"
    assert st["sandbox_engine"]["advisory"] is True
    assert st["sandbox_engine"]["os_enforcement"].startswith("ADVISORY on this host")
    with open(os.path.join(str(w.data), "daemon_state.json"), encoding="utf-8") as f:
        assert json.load(f)["sandbox_engine"]["label"] == sandbox.ROOTFUL_ENGINE_LABEL
    (started,) = [r[0] for r in w.d.rt.audit.conn.execute(
        "SELECT reason FROM audit_log WHERE reason LIKE 'daemon.started%'").fetchall()]
    assert "PREFLIGHT WAIVER (test/sim only)" in started and SIM_PREFLIGHT_WAIVER in started
    assert "sandbox engine ADVISORY: OS enforcement ADVISORY on this host" in started
    assert sandbox.ROOTFUL_ENGINE_LABEL in started

    # --- the Morning Report: verifies against the records and shows diff, exit codes, test counts
    text = report_of(w, key)
    assert text.splitlines()[0] == "**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: DONE"
    assert f"diff captured at mission end: branch `jarvis/night/{key}`" in text
    assert "calc/app.py" in text and "1 file changed" in text
    assert "present on disk and matches the sha256 recorded at capture" in text
    assert text.count("; exit code `0`") == 4          # git add, git commit, the test step (twice)
    assert "test run: 3 passed, 0 failed, 0 errors, 0 skipped; exit code `0`" in text
    assert "tests passed" in text
    assert f"budget record read for id `{key}`" in text and "budget usage `steps`: `4`" in text
    assert "budget usage `found`" not in text
    assert "nothing unresolved was found in the records" in text
    assert NEW_APP.splitlines()[-1] not in text        # the report shows the stat, not the code


# ------------------------------------------------------------------ halt mid-run
@pytest.mark.xfail(strict=True, reason="JV-REL-103: pins the pre-fix revision model call made "
                   "after a HALT; split out of test_halt_tripped_while_the_sandbox_runs_stops_"
                   "the_container_and_the_task, whose HALT assertions stay active")
def test_pin_revision_model_call_is_made_after_a_halt(world):
    w = world
    submit(w)

    def during(task_id):
        w.d.rt.kill_switch.trip("e2e: operator halt while the test container runs")
        w.runner.stop_seen.wait(20)
        return killed_result()
    w.runner.during = during
    one_tick(w)
    assert any("revision" in ctx for _g, ctx in w.provider.calls)


def test_halt_tripped_while_the_sandbox_runs_stops_the_container_and_the_task(world):
    w = world
    before = iso.original_fingerprint(str(w.repo))
    tid, key = submit(w)
    noted = {}

    def during(task_id):
        w.d.rt.kill_switch.trip("e2e: operator halt while the test container runs")
        noted["stopped_by_watcher"] = w.runner.stop_seen.wait(20)
        noted["halted_mirror"] = procs._halted.is_set()
        return killed_result()
    w.runner.during = during
    res = one_tick(w)

    assert noted == {"stopped_by_watcher": True, "halted_mirror": True}
    assert key in w.runner.stopped                      # the watcher stopped the container BY THE KEY
    assert set(w.runner.stopped) == {key}
    assert len(w.runner.calls) == 1                     # nothing was started after the halt
    (ran,) = res["ran"]
    mid = ran["mission_id"]
    assert res["halted"] is True and ran["outcome"] == "INTERRUPTED"
    assert w.d.queue.get(tid).state is QState.INTERRUPTED
    rec = w.d.engine.store.get(mid)
    assert rec.state.value == "failed" and rec.reason == "halted by kill switch"
    assert w.d.halt_watcher.halts == 1 and w.d.halt_watcher.last["killed"] >= 1
    assert w.d.halt_watcher.last["audited"] is True
    assert w.d.mission_refusal().startswith("halted")
    assert w.d.engine.budget.kills == {}                # the halt, not the budget, stopped it

    assert_wiring_closed(key)
    # JV-REL-205 (fix1215 W3 item 17): isolation's git now runs through daemon.procs.run, so
    # while the watcher still reads HALT it kills or refuses every new git, including this
    # test's own out-of-band fingerprint below. The watcher's work is asserted above; stop it
    # (clears the halted mirror; the kill switch itself stays tripped) before inspecting.
    w.d.halt_watcher.stop()
    # Council S3: no host git after the HALT; the worktree is kept for operator cleanup
    assert_user_repo_untouched(w, before, key, released=False)
    assert_planner_never_saw_the_task(w)
    # JV-REL-103 (fix1215 W1 item 4): no revision model call is made after the HALT
    assert not any("revision" in ctx for _g, ctx in w.provider.calls)
    assert len(w.provider.calls) == 1
    diff = w.d.engine.store.mission_evidence(mid)["diff"]
    assert diff["captured"] is False and diff["reason"] == "not captured: system halted"
    assert diff["released"] is False

    text = report_of(w, key)
    assert text.splitlines()[0] == "**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: FAILED"
    assert "**This task FAILED.**" in text and "halted by kill switch" in text
    assert "exit code `137`" in text                    # the killed test run is shown as it was
    assert "state `INTERRUPTED`" in text
    assert "not captured: system halted" in text        # the diff was not taken after the HALT


# ------------------------------------------------------------------ budget stop mid-run
def test_budget_exceeded_while_the_sandbox_runs_kills_by_the_key_and_reports_the_diff(world):
    w = world
    before = iso.original_fingerprint(str(w.repo))
    tid, key = submit(w, max_minutes=30)
    noted = {}

    def during(task_id):
        # [TEST DI] the guard's injectable clock: the wall-clock budget runs out NOW, while the
        # container is running; the watchdog thread must stop it
        w.guard._mono = lambda: time.monotonic() + 7200.0
        noted["stopped_by_budget"] = w.runner.stop_seen.wait(20)
        return killed_result()
    w.runner.during = during
    res = one_tick(w)

    assert noted == {"stopped_by_budget": True}
    # BudgetGuard -> the REAL procs.kill_task, once, with the one key -> runner.stop_task(key);
    # the second kill_task is the end-of-task sweep of the wiring scope
    assert w.kills == [key, key] and set(w.runner.stopped) == {key}
    assert w.d.engine.budget.kills == {key: 1}
    (ran,) = res["ran"]
    mid = ran["mission_id"]
    assert ran["outcome"] == "FAILED" and res["halted"] is False
    rec = w.d.engine.store.get(mid)
    assert rec.state.value == "failed" and rec.reason.startswith("BUDGET_EXCEEDED:wall_clock")
    assert w.d.queue.get(tid).state is QState.FAILED
    assert len(w.runner.calls) == 1 and len(w.provider.calls) == 1   # no re-plan, no further step
    u = read_budget_record(mid, os.path.join(str(w.data), "platform_budget.db"))   # found by mission id too
    assert u["task_id"] == key and u["state"] == "BUDGET_EXCEEDED" and u["exceeded_limit"] == "wall_clock"
    rows = [r[0] for r in w.d.rt.audit.conn.execute(
        "SELECT reason FROM audit_log WHERE reason LIKE 'budget.exceeded%'").fetchall()]
    assert len(rows) == 1 and f"task={key} mission={mid} limit=wall_clock" in rows[0]

    assert_wiring_closed(key)
    assert_user_repo_untouched(w, before, key)
    assert_planner_never_saw_the_task(w)

    # the budget stop finished the mission AFTER the worktree was released: the diff is still there
    diff = w.d.engine.store.mission_evidence(mid)["diff"]
    assert diff["captured"] is True and diff["released"] is True and "calc/app.py" in diff["stat"]

    text = report_of(w, key)
    assert text.splitlines()[0] == "**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: BUDGET_EXCEEDED"
    assert "**This task stopped with BUDGET_EXCEEDED.**" in text
    assert "budget limit that stopped the task, from the budget record: `wall_clock`" in text
    assert f"diff captured at mission end: branch `jarvis/night/{key}`" in text and "calc/app.py" in text
    assert "exit code `137`" in text
