"""P5-A tests: fake-LLM build pipeline through the REAL MissionRunner and ToolDispatcher."""
import os

import pytest

from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path

from jarvis_platform.bus import InMemoryBus
from jarvis_platform.registry import Registry
from jarvis_platform.tier3.build import BuildPipeline, build_dispatcher

# COUNCIL-fix1215-w2 item 1: these tests run REAL children through the tools on the host path,
# which production now refuses; they use the trusted, default-off opt-in fixture.
pytestmark = pytest.mark.usefixtures("host_containment")

GOOD_APP = '''TITLE = "Todo"
def add(items, x):
    return items + [x]
'''
GOOD_TEST = '''import app
def test_add():
    assert app.add([], 1) == [1]
'''
BAD_APP = GOOD_APP.replace("items + [x]", "items")


class FakeLLM:
    def __init__(self, first_app=GOOD_APP, fixed_app=GOOD_APP, name="todo_app"):
        self.calls = []
        self.first_app, self.fixed_app, self.name = first_app, fixed_app, name

    def plan(self, goal, context):
        role = context["role"]
        self.calls.append((role, context.get("revision", 0)))
        if role == "requirements":
            return {"name": self.name, "title": "Todo", "description": goal, "features": ["add"]}
        if role == "architect":
            return {"files": [{"path": "app.py", "purpose": "logic"},
                              {"path": "test_app.py", "purpose": "tests"}]}
        app_src = self.first_app if context["revision"] == 0 else self.fixed_app
        return {"files": [{"path": "app.py", "content": app_src},
                          {"path": "test_app.py", "content": GOOD_TEST}]}


@pytest.fixture(autouse=True)
def _ws_root(tmp_path):
    # app_write_files is path-contained under ONE configured root (P7): pin it to the test tmp dir
    from jarvis_platform.tier3.build import tools as build_tools
    build_tools.configure(str(tmp_path))
    yield
    build_tools.configure(None)


def make(rt, ws, approver, llm=None, **kw):
    disp = build_dispatcher()
    led = IdempotencyLedger(ledger_path(rt))
    pipe = BuildPipeline(
        llm=llm or FakeLLM(),
        runner_factory=lambda mid: MissionRunner(rt, mid, disp, ledger=led, approver=approver), **kw)
    return pipe


def yes(step, reasons):
    return True, "test operator approved", "test-operator"


def no(step, reasons):
    return False, "not approved", "test-operator"


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_sentence_to_tested_app(rt, tmp_path):
    ws = str(tmp_path / "ws")
    seen = []
    pipe = make(rt, ws, yes, on_progress=seen.append)
    res = pipe.run("a todo list web app", workspace=ws)
    assert res.ok and res.state == "done", res
    assert os.path.isfile(os.path.join(ws, "todo_app", "app.py"))
    assert open(os.path.join(ws, "todo_app", "app.py")).read() == GOOD_APP
    assert res.attempts == 1 and "tests passed" in seen and seen[-1] == "done"
    assert res.app_dir.endswith("todo_app") and res.correlation_id and res.mission_id


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_revises_on_failing_test_bounded(rt, tmp_path):
    ws = str(tmp_path / "ws")
    llm = FakeLLM(first_app=BAD_APP)
    res = make(rt, ws, yes, llm).run("a todo list", workspace=ws)
    assert res.ok and res.attempts == 2
    assert ("engineer", 1) in llm.calls
    ws2 = str(tmp_path / "ws2")
    res2 = make(rt, ws2, yes, FakeLLM(first_app=BAD_APP, fixed_app=BAD_APP), max_revisions=1).run(
        "a todo list", workspace=ws2)
    assert not res2.ok and "still failing" in res2.reason and res2.attempts == 2


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_deploy_refused_without_approval(rt, tmp_path):
    ws, dest = str(tmp_path / "ws"), str(tmp_path / "out")

    def only_tests(step, reasons):
        return (step["action"] != "deploy_local_bound"), "scripted", "test-operator"

    res = make(rt, ws, only_tests).run("a todo app", workspace=ws, deploy_dest=dest)
    assert not res.ok and "deployment" in res.reason and not os.path.exists(dest)


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_deploy_with_approval(rt, tmp_path):
    ws, dest = str(tmp_path / "ws"), str(tmp_path / "out")
    res = make(rt, ws, yes).run("a todo app", workspace=ws, deploy_dest=dest)
    assert res.ok and res.deployed_to and os.path.isfile(os.path.join(dest, "app.py"))


def test_tier3_test_stage_refused_without_approver(rt, tmp_path):
    ws = str(tmp_path / "ws")
    res = make(rt, ws, None).run("a todo app", workspace=ws)
    assert not res.ok and "testing" in res.reason


def test_bad_llm_output_fails_cleanly(rt, tmp_path):
    ws = str(tmp_path / "ws")
    res = make(rt, ws, yes, FakeLLM(name="../evil")).run("x app", workspace=ws)
    assert not res.ok and "requirements" in res.reason


def test_halt_stops_build(rt, env, tmp_path):
    ws = str(tmp_path / "ws")
    env.halt_file.write_text("")
    res = make(rt, ws, yes).run("a todo app", workspace=ws)  # halt is isolated to a failed build
    assert not res.ok and "agent error" in res.reason
    assert not os.path.exists(os.path.join(ws, "todo_app", "app.py"))


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_registry_and_bus_events(rt, tmp_path):
    ws = str(tmp_path / "ws")
    reg, bus = Registry(), InMemoryBus()
    bus.subscribe("spy", "*.*")
    res = make(rt, ws, yes, bus_factory=lambda: bus, registry=reg).run("todo", workspace=ws)
    assert res.ok
    snap = reg.snapshot()
    assert snap.get("agent", "build_deployment").risk_tier == 3
    seen = bus.poll("spy", 100)          # poll ONCE: a second poll returns nothing
    types = [d.envelope.type for d in seen]
    assert types.index("build.spec_ready") < types.index("build.arch_ready") < types.index("build.tested")
    assert len(seen) >= 6 and "build.done" in types
    assert [d.envelope.correlation_id for d in seen] == [res.correlation_id] * len(seen)



# ---------------------------------------------------------------------------------------
# P5 audit fixes. The "operator" in every test below is a scripted Python callable:
# SIMULATED approvals, not evidence of a real human approval path.

class Recorder:
    """Scripted approver that records exactly what the kernel put in front of it."""
    def __init__(self, decide=lambda step: True, before_answer=None):
        self.asked, self.decide, self.before_answer = [], decide, before_answer

    def __call__(self, step, reasons):
        self.asked.append(dict(step))
        if self.before_answer:
            self.before_answer(step)
        return bool(self.decide(step)), "SIMULATED operator", "SIMULATED-operator"

    def of(self, action):
        return [s for s in self.asked if s["action"] == action]


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_approval_shows_and_binds_content_digest(rt, tmp_path):
    from jarvis_platform.tier3.build.tools import tree_digest
    ws, dest = str(tmp_path / "ws"), str(tmp_path / "out")
    rec = Recorder()
    res = make(rt, ws, rec).run("a todo app", workspace=ws, deploy_dest=dest)
    assert res.ok, res
    digest = tree_digest(os.path.join(ws, "todo_app"))
    (t,), (d,) = rec.of("app_test_bound"), rec.of("deploy_local_bound")
    assert t["args"]["content_sha256"] == digest and len(digest) == 64
    assert d["args"]["content_sha256"] == digest          # deploy is bound to what was tested
    assert tree_digest(dest) == digest
    assert not rec.of("app_test") and not rec.of("deploy_local")


def test_code_changed_after_test_approval_is_not_executed(rt, tmp_path):
    ws = str(tmp_path / "ws")
    marker = tmp_path / "ran.txt"

    def tamper(step):                       # the tree changes while the human is deciding
        if step["action"] == "app_test_bound":
            with open(os.path.join(ws, "todo_app", "test_app.py"), "w") as f:
                f.write(f"open({str(marker)!r}, 'w').write('x')\ndef test_x():\n    pass\n")

    rec = Recorder(before_answer=tamper)
    res = make(rt, ws, rec).run("a todo app", workspace=ws)
    assert not res.ok and "testing" in res.reason and "changed after approval" in res.reason, res
    assert not marker.exists()              # the swapped-in code never ran
    assert res.attempts == 0 and len(rec.of("app_test_bound")) == 1   # refusal is final, no revision


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_code_changed_after_deploy_approval_is_not_deployed(rt, tmp_path):
    ws, dest = str(tmp_path / "ws"), str(tmp_path / "out")

    def tamper(step):
        if step["action"] == "deploy_local_bound":
            with open(os.path.join(ws, "todo_app", "app.py"), "a") as f:
                f.write("\nBACKDOOR = True\n")

    res = make(rt, ws, Recorder(before_answer=tamper)).run("a todo app", workspace=ws, deploy_dest=dest)
    assert not res.ok and "deployment" in res.reason and not os.path.exists(dest), res


def test_bound_tools_require_a_real_digest(tmp_path):
    from jarvis_platform.tier3.build import tools as bt
    from jarvis_platform.tools._common import ToolError
    app = tmp_path / "demo_app"
    app.mkdir()
    (app / "app.py").write_text("X = 1\n")
    good = bt.tree_digest(str(app))
    for bad in (None, "", "abc", good[:-1], good.upper(), 5):
        with pytest.raises(ToolError):
            bt.test_bound({"name": "demo_app", "content_sha256": bad})
        with pytest.raises(ToolError):
            bt.deploy_bound({"source_dir": "demo_app", "dest_dir": "o", "content_sha256": bad})
    with pytest.raises(ToolError, match="changed after approval"):
        bt.test_bound({"name": "demo_app", "content_sha256": "0" * 64})
    assert not (tmp_path / "o").exists()
    # the digest covers names, bytes and added files
    (app / "extra.py").write_text("")
    assert bt.tree_digest(str(app)) != good
    (app / "extra.py").unlink()
    assert bt.tree_digest(str(app)) == good
    (app / "app.py").write_text("X = 2\n")
    assert bt.tree_digest(str(app)) != good


def test_tree_digest_refuses_symlinks(tmp_path):
    from jarvis_platform.tier3.build import tools as bt
    from jarvis_platform.tools._common import ToolError
    app = tmp_path / "link_app"
    app.mkdir()
    (tmp_path / "target.py").write_text("X = 1\n")
    try:
        os.symlink(str(tmp_path / "target.py"), str(app / "app.py"))
    except (OSError, NotImplementedError):
        pytest.skip("no symlink permission on this host")
    with pytest.raises(ToolError, match="symlink"):
        bt.tree_digest(str(app))


def at_approve_to_act(rt):
    from core.autonomy import AutonomyLevel
    rt.autonomy.set_level(AutonomyLevel.APPROVE_TO_ACT, by="test")   # lowering needs no operator
    return rt


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_build_at_approve_to_act_asks_for_the_write(rt, tmp_path):
    ws = str(tmp_path / "ws")
    rec = Recorder()
    res = make(at_approve_to_act(rt), ws, rec).run("a todo app", workspace=ws)
    assert res.ok, res
    (w,) = rec.of("app_write_files")
    assert w["risk_tier"] == 3
    assert any(f["content"] == GOOD_APP for f in w["args"]["files"])   # the human sees the code
    assert len(rec.of("app_test_bound")) == 1


def test_build_at_approve_to_act_without_approver_awaits_approval(rt, tmp_path):
    ws = str(tmp_path / "ws")
    res = make(at_approve_to_act(rt), ws, None).run("a todo app", workspace=ws)
    assert not res.ok and "awaiting approval" in res.reason and "no approver configured" in res.reason, res
    assert open(os.path.join(ws, "todo_app", "app.py")).read() != GOOD_APP   # only the tier-1 scaffold


def test_build_at_approve_to_act_write_denied_writes_nothing(rt, tmp_path):
    ws = str(tmp_path / "ws")
    rec = Recorder(decide=lambda step: False)
    res = make(at_approve_to_act(rt), ws, rec).run("a todo app", workspace=ws)
    assert not res.ok and "awaiting approval" in res.reason
    assert [s["action"] for s in rec.asked] == ["app_write_files"]
    assert open(os.path.join(ws, "todo_app", "app.py")).read() != GOOD_APP


def test_build_at_propose_is_not_retried_or_asked(rt, tmp_path):
    from core.autonomy import AutonomyLevel
    rt.autonomy.set_level(AutonomyLevel.PROPOSE, by="test")
    ws = str(tmp_path / "ws")
    rec = Recorder()
    res = make(rt, ws, rec).run("a todo app", workspace=ws)
    assert not res.ok and rec.asked == [] and "awaiting approval" not in res.reason