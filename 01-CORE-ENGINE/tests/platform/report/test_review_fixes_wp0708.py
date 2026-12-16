"""Phase 2 fixes for REVIEW-wp0708 (Decision 45): F1 redaction of everything render() prints,
F2 verify() covers the whole report, F3 split-argv secrets, F4 no diff capture after HALT,
F5 reused step ids, F6 read-only audit DB, F7/F10 WP-06 BudgetGuard API, F9 migration race."""
import json
import sqlite3
import sys
import types
from contextlib import closing

import pytest

from core.objection import Objection, ObjectionCategory, ObjectionLog
from jarvis_platform.evidence import redact as R
from jarvis_platform.evidence import store as E
from jarvis_platform.mission import MissionState, ObjectionHook
from jarvis_platform.report import morning as M
from jarvis_platform.report import render, verify

from tests.platform.report.conftest import FAKE_SECRET, LEAK_ERROR, URL_PASSWORD, _tool, step

# One distinct fake secret per path into the report, so a leak names its path.
S_GOAL = "ghp_" + "g" * 36
S_REASON = "sk-reason" + "r" * 24
S_STEP_REASON = "glpat-" + "s" * 24
S_OBJECTION = "AKIA" + "OBJECTION0123456"[:16]
S_QUEUE_ACTOR = "xoxb-" + "q" * 20
S_QUEUE_REPO_PW = "Repo-pw-5519"
S_QUEUE_BUDGET = "sk-budget" + "b" * 24
S_PLAN = "github_pat_" + "p" * 30
S_ARGV = "Sup3rS3cret-argv"
ALL_SECRETS = (S_GOAL, S_REASON, S_STEP_REASON, S_OBJECTION, S_QUEUE_ACTOR, S_QUEUE_REPO_PW,
               S_QUEUE_BUDGET, S_PLAN, S_ARGV, FAKE_SECRET, URL_PASSWORD)


def _exec(db, sql, args=()):
    with closing(sqlite3.connect(str(db))) as c:
        n = c.execute(sql, args).rowcount
        c.commit()
    assert n >= 1, "the statement changed nothing"


def _dump(db, table):
    with closing(sqlite3.connect(str(db))) as c:
        return json.dumps(c.execute(f"SELECT * FROM {table}").fetchall(), default=str)


# ---------------------------------------------------------------- F1: write-time redaction
def test_f1_secret_in_tool_error_never_reaches_reason_objection_audit_or_report(make_engine, rt, env):
    eng = make_engine([step("a", "t_leak_refused", ["deploy", "push"])])
    eng.objections = ObjectionHook(ObjectionLog(str(env.data / "objections")))
    mid = eng.create("push the branch")
    rec = eng.run(mid)
    assert rec.state is MissionState.FAILED and "refused (not retried)" in rec.reason
    objections = [o.evidence for o in eng.objections.log.history(mission_id=mid)]
    assert objections and "refused at dispatch" in objections[0]
    audit = json.dumps(rt.audit.conn.execute("SELECT reason, payload_json FROM audit_log").fetchall())
    text = render(mid)
    for secret in (FAKE_SECRET, URL_PASSWORD):
        assert secret not in rec.reason and secret not in " ".join(objections)
        assert secret not in _dump(env.data / "platform_missions.db", "missions")
        assert secret not in _dump(env.data / "platform_missions.db", "mission_steps")
        assert secret not in audit and secret not in text
    assert R.REDACTED in rec.reason and R.REDACTED in objections[0]
    assert any("recorded final reason" in ln and R.REDACTED in ln for ln in text.splitlines())
    assert any("objection [" in ln and R.REDACTED in ln for ln in text.splitlines())
    assert verify(mid) == []


def test_f1_retriable_tool_failure_reason_is_redacted(make_engine, env):
    eng = make_engine([step("a", "t_leak", ["deploy", "push"])])
    mid = eng.create("push the branch")
    rec = eng.run(mid)
    assert rec.state is MissionState.FAILED and "ToolFailed" in rec.reason and "returncode=2" in rec.reason
    text = render(mid)
    for secret in (FAKE_SECRET, URL_PASSWORD):
        assert secret not in rec.reason and secret not in text
        assert secret not in _dump(env.data / "platform_missions.db", "mission_steps")
    assert LEAK_ERROR.split(" for ")[0] in rec.reason          # the readable part of the error is kept


def test_f1_refusal_is_still_classified_on_the_raw_text():
    """Redaction must never turn a refusal into a retriable failure: classification reads the raw
    detail; only the raised message is redacted."""
    from jarvis_platform.tools.outcome import ToolSafetyRefused, check_result
    with pytest.raises(ToolSafetyRefused) as exc:
        check_result("x", {"ok": False, "error": "password: denied-by-policy"})
    assert "denied-by-policy" not in str(exc.value) and R.REDACTED in str(exc.value)


# ---------------------------------------------------------------- F1: render-time redaction, each path
def test_f1_render_redacts_every_path_even_when_the_records_hold_the_secret(make_engine, env):
    """Records written before the fix (or by another writer) can hold raw secrets. render() must
    not print them from ANY path: goal, mission reason, step reason, command, objection text, queue
    fields, planner text."""
    eng = make_engine([step("a", "t_admin", ["curl", "-u", f"admin:{S_ARGV}", "https://x"], tier=3,
                            description=f"call the API with {S_PLAN}")])
    log = ObjectionLog(str(env.data / "objections"))
    mid = eng.create(f"deploy using token {S_GOAL} please")
    eng.run(mid)
    mdb = env.data / "platform_missions.db"
    # raw secrets straight into the records, bypassing every write-time redaction
    _exec(mdb, "UPDATE missions SET reason=?", (f"step 0 failed: error=login with {S_REASON} rejected",))
    _exec(mdb, "UPDATE mission_steps SET reason=?", (f"tier 3 approval refused; hint {S_STEP_REASON}",))
    _exec(mdb, "UPDATE mission_steps SET evidence_json=replace(evidence_json, '[REDACTED]', ?)", (S_ARGV,))
    log.raise_objection(Objection(mid, "cor_TEST", ObjectionCategory.AUTHORITY_VIOLATION,
                                  f"refused: aws key {S_OBJECTION} is not allowed"))
    with closing(sqlite3.connect(str(env.data / "platform_queue.db"))) as q:
        q.execute("CREATE TABLE queue (id INTEGER PRIMARY KEY, goal TEXT, priority INTEGER, state TEXT, "
                  "mission_id TEXT, actor TEXT, repo TEXT, budget_json TEXT)")
        q.execute("INSERT INTO queue VALUES (7, 'g', 5, 'FAILED', ?, ?, ?, ?)",
                  (mid, f"cli Authorization: Bearer {S_QUEUE_ACTOR}",
                   f"https://bot:{S_QUEUE_REPO_PW}@git.example.com/r.git",
                   json.dumps({"max_cost": 2, "api_key": S_QUEUE_BUDGET})))
        q.commit()
    # the secrets really are in the records the report reads
    assert S_GOAL in _dump(mdb, "missions") and S_REASON in _dump(mdb, "missions")
    assert S_STEP_REASON in _dump(mdb, "mission_steps") and S_ARGV in _dump(mdb, "mission_steps")
    assert S_PLAN in _dump(mdb, "missions")
    text = render("7")
    for marker in ("request as recorded", "recorded final reason", "queue row `7`", "objection [",
                   "command `curl -u admin:[REDACTED]", "reason: `tier 3 approval refused; hint [REDACTED]`",
                   "the mission did not complete", "MODEL-EXPLAINED"):
        assert marker in text, marker                             # every path was really rendered
    for secret in ALL_SECRETS:
        assert secret not in text, secret
    assert text.count(R.REDACTED) >= 8
    assert verify("7") == []                                      # redaction is the same on re-render


def test_f1_report_redaction_ignores_the_environment(make_engine, env, monkeypatch):
    """Patterns only: a secret-named env var in the rendering process must not change the text,
    or the daemon's report would never verify from the operator's shell."""
    eng = make_engine([step("a", "t_status", ["git", "status"], tier=0)])
    mid = eng.create("look at the calculator module")
    eng.run(mid)
    monkeypatch.setenv("JARVIS_DEMO_TOKEN", "calculator")
    text = render(mid)
    assert "request as recorded: `look at the calculator module`" in text
    monkeypatch.delenv("JARVIS_DEMO_TOKEN")
    assert verify(mid) == []


# ---------------------------------------------------------------- F2: verify covers the whole report
@pytest.mark.parametrize("old,new", [
    ("**This task FAILED.** Nothing in this report means it succeeded.", "**This task SUCCEEDED.**"),
    ("- **NOT RECORDED** tokens and cost: not recorded (no budget database exists in the data directory)",
     "- tokens and cost: 10 tokens, $0.01"),
    ("> - step s1: run the test suite", "> - step s1: all tests were run and they passed"),
    ("## 9. Unresolved", "## 9. Nothing is unresolved"),
    ("    | 1 failed, 1 passed in 0.12s", "    | 2 passed in 0.12s"),
])
def test_f2_editing_any_line_of_the_saved_report_is_a_mismatch(seeded, env, old, new):
    text = render("T-1")
    assert old in text, old
    assert verify("T-1") == []
    path = M.saved_path("T-1")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace(old, new))
    bad = verify("T-1")
    assert any(b.startswith("report line is not what the records say now") and new.strip() in b for b in bad), bad
    assert any(b.startswith("records now say (missing from the report)") for b in bad)


def test_f2_budget_banner_is_compared_and_only_the_footer_clock_is_ignored(seeded, env):
    text = render("T-1")
    lines = text.splitlines()
    assert lines[-1].startswith("Generated ") and M._FOOTER.match(lines[-1])
    later = "\n".join(lines[:-1] + ["Generated 2031-01-02 03:04:05 UTC by `jarvis_platform.report` "
                                    "(clock time, not a record)."]) + "\n"
    assert verify("T-1", report=later) == []                       # a different clock time is fine
    assert verify("T-1", report=later + "Generated by hand: this task SUCCEEDED\n")   # a look-alike is not
    assert verify("T-1", report=text.replace("**This task FAILED.**",
                                             "**This task stopped with BUDGET_EXCEEDED.**"))
    moved = "\n".join([lines[0]] + lines[2:] + [lines[1]]) + "\n"    # same lines, same order: still fine
    assert verify("T-1", report=moved) == []
    swapped = "\n".join(lines[:4] + list(reversed(lines[4:]))) + "\n"
    assert any("different order" in b for b in verify("T-1", report=swapped))


# ---------------------------------------------------------------- F3: secrets as separate argv tokens
@pytest.mark.parametrize("argv,secrets,kept", [
    (["mysql", "--password", "hunter2xyz", "-h", "db"], ["hunter2xyz"], ["mysql", "--password", "-h", "db"]),
    (["mysql", "-psecretpw1", "shop"], ["secretpw1"], ["mysql", "shop"]),
    (["mysql", "-p", "pw9"], ["pw9"], ["mysql", "-p"]),
    (["curl", "-u", "admin:Sup3rS3cret", "https://h/x"], ["Sup3rS3cret"], ["curl", "-u", "admin:[REDACTED]", "https://h/x"]),
    (["curl", "--user=admin:Sup3rS3cret", "https://h/x"], ["Sup3rS3cret"], ["curl", "https://h/x"]),
    (["tool", "token=abc"], ["abc"], ["tool", "token=[REDACTED]"]),
    (["tool", "--api-key", "k1"], ["k1"], ["tool", "--api-key"]),
    (["tool", "--api-key=k1", "--token:t9"], ["k1", "t9"], ["tool"]),
    (["curl", "-H", "Authorization: Bearer abc.def-123", "https://h"], ["abc.def-123"],
     ["curl", "-H", "Authorization: [REDACTED]", "https://h"]),
    (["curl", "-H", "X-Api-Key: 12ab", "https://h"], ["12ab"], ["curl", "-H", "https://h"]),
    (["curl", "--header", "Cookie: sid=zz81"], ["zz81"], ["curl", "--header"]),
    (["curl", "https://h/x?api_key=zzzzzzzz1"], ["zzzzzzzz1"], ["curl"]),
])
def test_f3_split_flag_secrets_are_redacted(argv, secrets, kept):
    for env_pass in (True, False):
        out = R.redact_argv(argv, env=env_pass)
        for secret in secrets:
            assert all(secret not in a for a in out), (out, secret)
        assert R.REDACTED in " ".join(out)
        for k in kept:
            assert k in out, (out, k)
    stored = E._command({"args": {"argv": argv}})
    assert all(s not in " ".join(stored) for s in secrets)
    row = E.build_step_evidence({"action": "terminal", "args": {"argv": argv}}, result={"ok": True})
    assert all(s not in json.dumps(row) for s in secrets)


def test_f3_secret_split_across_arguments_and_ordinary_commands():
    out = R.redact_argv(["curl", "-H", "Authorization:", "Bearer", "abcdefghijklmnop1234", "https://h"])
    assert len(out) == 1 and "abcdefghijklmnop1234" not in out[0] and out[0].startswith("curl -H Authorization:")
    for plain in (["git", "status"], ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                  ["git", "push", "-u", "origin", "main"], ["pytest", "tests/test_token.py::test_refresh"],
                  ["npm", "run", "test"]):
        assert R.redact_argv(plain) == plain                       # ordinary commands are left alone
    assert R.redact_argv([object()]) and R.redact_argv([]) == []
    assert R.redact_patterns("authorization: denied by gate") == "authorization: denied by gate"
    twice = R.redact_argv(R.redact_argv(["tool", "--password", "x1", "-H", "Authorization: Basic Zm9vOmJhcg=="]))
    assert twice == R.redact_argv(["tool", "--password", "x1", "-H", "Authorization: Basic Zm9vOmJhcg=="])


# ---------------------------------------------------------------- F4: no diff capture after HALT
def test_f4_no_diff_capture_after_halt(make_engine, fake_workspace, env):
    def trip(args):
        env.halt_file.write_text("")                               # the operator halts mid-mission
        return {"ok": True, "returncode": 0, "stdout": "", "stderr": ""}
    halting = {"action": "t_halt_now", "tier": 0, "scopes": [], "run": trip, "description": "halts"}
    eng = make_engine([step("a", "t_halt_now", ["true"], tier=0), step("b", "t_status", ["git", "status"], tier=0)],
                      extra_tools=[halting])
    mid = eng.create("work until halted")
    rec = eng.run(mid, {"task": fake_workspace.task})
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert fake_workspace.calls == []                              # WP-03's capture_diff was never called
    me = eng.store.mission_evidence(mid)
    assert me["task_id"] == "T-1"
    assert me["diff"] == {"captured": False, "reason": "not captured: system halted"}
    text = render("T-1")
    assert "the diff was NOT captured: `not captured: system halted`" in text


def test_f4_unreadable_kill_switch_counts_as_halted(make_engine, fake_workspace, monkeypatch):
    eng = make_engine([step("a", "t_status", ["git", "status"], tier=0)])
    mid = eng.create("g")
    eng._tasks[mid] = fake_workspace.task

    def broken():
        raise OSError("safety DB unreadable")
    monkeypatch.setattr(eng.rt.kill_switch, "status", broken)
    eng._capture_diff(mid)
    assert fake_workspace.calls == []
    assert eng.store.mission_evidence(mid)["diff"]["reason"] == "not captured: system halted"


# ---------------------------------------------------------------- F5 + F7 (planner context)
class RevisingPlanner:
    """First plan, then (on revision) a new plan that REUSES the same step ids."""
    def __init__(self, first, revised):
        self.first, self.revised, self.contexts = first, revised, []

    def plan(self, goal, context):
        self.contexts.append(dict(context))
        return {"steps": self.revised if "revision" in context else self.first}


def _f5_run(make_engine, fake_workspace):
    """A mission whose second step fails once; the revision answer REUSES the ids s0 and s1."""
    calls = []

    def flaky(args):
        calls.append(1)
        if len(calls) == 1:
            return {"ok": False, "returncode": 1, "stdout": "first try failed\n", "stderr": ""}
        return {"ok": True, "returncode": 0, "stdout": "second try worked\n", "stderr": ""}
    spec = {"action": "t_flaky", "tier": 1, "scopes": [], "run": flaky, "description": "fails once"}
    first = [step("s0", "t_status", ["git", "status"], tier=0), step("s1", "t_flaky", ["make", "build"])]
    revised = [step("s0", "t_status", ["git", "status"], tier=0), step("s1", "t_flaky", ["make", "build", "-B"])]
    planner = RevisingPlanner(first, revised)
    eng = make_engine(first, max_retries=1, extra_tools=[spec], planner=planner)
    mid = eng.create("build it")
    rec = eng.run(mid, {"task": fake_workspace.task, "note": "kept"})
    return eng, mid, rec, calls, planner


@pytest.mark.xfail(strict=True, reason="JV-REL-606: pinned the old defect. A revision step that "
                   "reused a model-chosen step id was dispatched again under that same id (shared "
                   "correlation id); the revision tail now gets trusted rev{n}-{i} ids")
def test_f5_old_defect_pin_reused_step_id_is_dispatched_again_under_the_same_id(make_engine, fake_workspace, env):
    eng, mid, _rec, _calls, _planner = _f5_run(make_engine, fake_workspace)
    assert [r["status"] for r in eng.store.step_records(mid) if r["step_id"] == "s1"] == ["failed", "dispatched"]


def test_f5_revision_that_reuses_a_step_id_is_not_a_record_inconsistency(make_engine, fake_workspace, env):
    eng, mid, rec, calls, planner = _f5_run(make_engine, fake_workspace)
    assert rec.state is MissionState.DONE and len(calls) == 2
    rows = eng.store.step_records(mid)
    # JV-REL-606 (Council fix1215-w4 item 1): the revision tail gets trusted rev1-{i} ids, so the
    # retried step is a NEW step with its own correlation id, never a second run of "s1"
    s1 = [r for r in rows if r["step_id"] in ("s1", "rev1-1")]
    assert [(r["step_id"], r["status"]) for r in s1] == [("s1", "failed"), ("rev1-1", "dispatched")]
    assert s1[0]["correlation_id"] != s1[1]["correlation_id"]
    assert [r["returncode"] for r in s1] == [1, 0]
    assert [s["step_id"] for s in eng.store.get(mid).plan["steps"]] == ["s0", "rev1-0", "rev1-1"]
    rec_all = M.collect("T-1")
    assert M.cross_checks(rec_all) == []
    text = render("T-1")
    assert "RECORD INCONSISTENCY" not in text and "records are not consistent" not in text
    assert text.splitlines()[0].endswith("FINAL MISSION STATE: DONE")
    assert verify("T-1") == []
    # the pairing still has teeth: tamper the FIRST attempt's exit code only
    _exec(env.data / "platform_missions.db", "UPDATE mission_steps SET returncode=0 WHERE seq=?", (s1[0]["seq"],))
    bad = M.cross_checks(M.collect("T-1"))
    assert len(bad) == 1 and f"(row {s1[0]['seq']})" in bad[0] and "says 1" in bad[0]
    # F7/F8: the task object (TaskWorkspace) is kept out of the planner's revision context
    assert len(planner.contexts) == 2
    revision_context = planner.contexts[1]
    assert "task" not in revision_context and revision_context["note"] == "kept"
    assert revision_context["revision"] == 1
    json.dumps(revision_context)                                    # prompt-serialisable


def test_f5_count_mismatch_is_reported_once_not_guessed(seeded, env):
    rec = M.collect("T-1")
    s1 = rec["ev"]["steps"][1]
    extra = dict(s1, seq=s1["seq"] + 100)                           # a step row with no audit OUTCOME of its own
    rec["ev"]["steps"].append(extra)
    bad = M.cross_checks(rec)
    assert len(bad) == 1 and "2 step row(s) that ran" in bad[0] and "1 OUTCOME row(s)" in bad[0]


# ---------------------------------------------------------------- F6: audit DB opened read-only
def test_f6_report_opens_the_audit_db_read_only(seeded, env, monkeypatch):
    import core.audit_log as audit_log
    made = []
    real_init = audit_log.AuditLog.__init__

    def spy(self, *a, **k):
        made.append((a, k))
        return real_init(self, *a, **k)
    monkeypatch.setattr(audit_log.AuditLog, "__init__", spy)        # the stock (read-write) constructor
    paths = M.Sources().resolved()
    audit, opened = M._open_audit(M.Sources(), paths)
    try:
        assert opened and made == []                                # never built the read-write way
        assert audit.verify_chain()["intact"] is True               # the kernel's own verification, unchanged
        with pytest.raises(sqlite3.OperationalError):
            audit.conn.execute("CREATE TABLE report_was_here (x)")
        with pytest.raises(sqlite3.OperationalError):
            audit.conn.execute("DELETE FROM audit_log")
        with pytest.raises(PermissionError):
            audit.record_intent("cor_X", "report", "t", {})
    finally:
        audit.close()
    before = _dump(env.data / "jarvis_audit.db", "audit_log")
    text = render("T-1")
    assert text.splitlines()[0].startswith("**VERIFIED** AUDIT CHAIN: INTACT") and verify("T-1") == []
    assert made == [] and _dump(env.data / "jarvis_audit.db", "audit_log") == before
    assert "read-only" in M.USAGE


# ---------------------------------------------------------------- F7 / F10: WP-06 BudgetGuard API
USAGE_EXCEEDED = {
    "task_id": "T-1", "state": "BUDGET_EXCEEDED", "exceeded_limit": "tokens",
    "limits": {"wall_clock_s": 2700.0, "max_retries": 3, "max_steps": 25, "max_tokens": 1000, "max_cost_usd": 2.0},
    "elapsed_s": 61.5, "steps": 2, "retries": 0, "input_tokens": 900, "output_tokens": 300, "tokens": 1200,
    "cost_usd": 0.42, "cost_basis": "configured price table (estimate, not billing data)",
    "calls": 3, "calls_without_cost": 1,
    "rows": [{"at": 1.0, "provider": "p", "model": "m", "input_tokens": 900, "output_tokens": 300, "cost_usd": 0.42}]}


@pytest.fixture
def budget_module(monkeypatch, env):
    """Stand-in for WP-06's jarvis_platform.budget with the shape of its READ-ONLY reader
    `read_budget_record(key, path)` (Phase 4 wiring: the report no longer opens a BudgetGuard):
    it answers for any id, with "found" False, state UNKNOWN and calls 0 for a task it has never
    seen. Constructing a BudgetGuard (a read-write open) from the report is a test failure."""
    opened = []

    class BudgetGuard:
        records = {}

        def __init__(self, *a, **kw):
            raise AssertionError("the report must not open a read-write BudgetGuard")

    def read_budget_record(key, path=None, *, env=None):
        if path is None:
            raise RuntimeError("the report must pass the data-directory path explicitly")
        opened.append(path)
        rec = BudgetGuard.records.get(key)
        return dict(rec, found=True) if rec else {
            "task_id": key, "found": False, "state": "UNKNOWN", "exceeded_limit": "", "limits": None,
            "elapsed_s": None, "steps": 0, "retries": 0, "input_tokens": 0, "output_tokens": 0,
            "tokens": 0, "cost_usd": 0.0, "cost_basis": "x", "calls": 0, "calls_without_cost": 0,
            "rows": []}

    guard = types.ModuleType("jarvis_platform.budget.guard")
    guard.BudgetGuard, guard.DB_FILE = BudgetGuard, "platform_budget.db"
    guard.read_budget_record = read_budget_record
    pkg = types.ModuleType("jarvis_platform.budget")
    pkg.guard, pkg.__path__, pkg.read_budget_record = guard, [], read_budget_record
    monkeypatch.setitem(sys.modules, "jarvis_platform.budget", pkg)
    monkeypatch.setitem(sys.modules, "jarvis_platform.budget.guard", guard)
    return types.SimpleNamespace(cls=BudgetGuard, opened=opened, db=env.data / "platform_budget.db")


def test_f7_usage_comes_from_the_real_budget_guard_api(seeded, env, budget_module):
    text = render("T-1", save=False)                               # no budget DB file yet: never created
    assert "- **NOT RECORDED** tokens and cost: not recorded (no budget database exists in the data directory)" in text
    assert budget_module.opened == [] and not budget_module.db.exists()
    budget_module.db.write_bytes(b"")
    text = render("T-1", save=False)                               # a guard that has never seen the task
    assert "- **NOT RECORDED** tokens and cost: not recorded (no usage was recorded for this task)" in text
    assert budget_module.opened and set(budget_module.opened) == {str(budget_module.db)}   # read-only reader
    budget_module.cls.records = {"T-1": dict(USAGE_EXCEEDED, state="FINISHED", exceeded_limit="")}
    text = render("T-1")
    assert "**NOT RECORDED** tokens and cost" not in text
    for needle in ("budget record read for id `T-1`", "budget usage `tokens`: `1200`", "budget usage `cost_usd`: `0.42`",
                   "budget usage `rows`: 1 model-call row(s)",
                   "the recorded cost leaves out 1 model call(s) that had no configured price"):
        assert any(M.is_verified_line(ln) and needle in ln for ln in text.splitlines()), needle
    assert text.splitlines()[0].endswith("FINAL MISSION STATE: FAILED")     # FINISHED budget: not exceeded
    assert verify("T-1") == []
    # by mission id the budget row is still found, through the task link
    assert "budget record read for id `T-1`" in render(seeded.mission_id, save=False)


def test_f7_budget_exceeded_limit_comes_from_the_budget_record(seeded, env, budget_module):
    budget_module.db.write_bytes(b"")
    budget_module.cls.records = {"T-1": dict(USAGE_EXCEEDED)}
    _exec(env.data / "platform_missions.db", "UPDATE missions SET reason='BUDGET_EXCEEDED:tokens'")
    text = render("T-1")
    assert text.splitlines()[0].endswith("FINAL MISSION STATE: BUDGET_EXCEEDED")
    assert "**This task stopped with BUDGET_EXCEEDED.** It did not finish." in text
    assert ("- **VERIFIED** budget limit that stopped the task, from the budget record: `tokens`; "
            "limit `max_tokens` = `1000`, used `1200`") in text
    assert verify("T-1") == []
    # the budget record alone is enough (engine reason not rewritten), and it wins over reason text
    _exec(env.data / "platform_missions.db", "UPDATE missions SET reason='runner error: BudgetExceeded'")
    assert render("T-1", save=False).splitlines()[0].endswith("FINAL MISSION STATE: BUDGET_EXCEEDED")
    _exec(env.data / "platform_missions.db", "UPDATE missions SET reason='BUDGET_EXCEEDED:cost'")
    text = render("T-1", save=False)
    assert "RECORD INCONSISTENCY: the mission reason names limit `cost` but the budget record names `tokens`" in text
    # no budget record: the limit is NOT guessed from the reason text
    budget_module.cls.records = {}
    text = render("T-1", save=False)
    assert text.splitlines()[0].endswith("FINAL MISSION STATE: BUDGET_EXCEEDED")
    assert "- **NOT RECORDED** budget limit that stopped the task: no budget record" in text


def test_f10_free_text_in_a_reason_never_selects_budget_exceeded():
    quoted = {"state": "failed", "reason": "step 1 failed: ToolFailed: x: error=upstream said budget exceeded"}
    assert M.final_state(quoted) == "FAILED"
    assert M.final_state({"state": "failed", "reason": "runner error: BudgetExceeded"}) == "FAILED"
    assert M.final_state({"state": "failed", "reason": "BUDGET_EXCEEDED:steps"}) == "BUDGET_EXCEEDED"
    assert M.final_state({"state": "budget_exceeded", "reason": ""}) == "BUDGET_EXCEEDED"
    assert M.final_state(quoted, {"known": True, "usage": {"state": "BUDGET_EXCEEDED"}}) == "BUDGET_EXCEEDED"
    assert M.final_state({"state": "done", "reason": "ok"}, {"state": "BUDGET_EXCEEDED"}) == "DONE"


# ---------------------------------------------------------------- F9 / F11
def test_f9_concurrent_first_open_migration_is_tolerated(tmp_path):
    real = sqlite3.connect(str(tmp_path / "m.db"))
    real.execute("CREATE TABLE mission_steps (seq INTEGER PRIMARY KEY, mission_id TEXT)")
    E.ensure_schema(real)                                          # "the other process" migrated first

    class StaleView:
        """A connection whose first look at the table predates the other process's ALTERs."""
        def execute(self, sql, *a):
            if sql.startswith("PRAGMA table_info(mission_steps)"):
                return [(0, "seq"), (1, "mission_id")]
            return real.execute(sql, *a)

        def commit(self):
            real.commit()
    E.ensure_schema(StaleView())                                   # duplicate column: not an error
    assert "evidence_json" in E._cols(real, "mission_steps")
    with pytest.raises(sqlite3.OperationalError):                  # any other failure still raises
        E.ensure_schema(sqlite3.connect(":memory:"))
    real.close()


def test_f11_test_counts_are_labelled_as_printed(seeded):
    text = render("T-1", save=False)
    assert "pytest summary as printed by the test run `1 failed, 1 passed in 0.12s`" in text
