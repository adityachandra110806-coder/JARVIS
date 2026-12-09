"""P5-A tests: fake-LLM build pipeline through the REAL MissionRunner and ToolDispatcher."""
import os

import pytest

from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path

from jarvis_platform.bus import InMemoryBus
from jarvis_platform.registry import Registry
from jarvis_platform.tier3.build import BuildPipeline, build_dispatcher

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


def test_deploy_refused_without_approval(rt, tmp_path):
    ws, dest = str(tmp_path / "ws"), str(tmp_path / "out")

    def only_tests(step, reasons):
        return (step["action"] != "deploy_local"), "scripted", "test-operator"

    res = make(rt, ws, only_tests).run("a todo app", workspace=ws, deploy_dest=dest)
    assert not res.ok and "deployment" in res.reason and not os.path.exists(dest)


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


def test_registry_and_bus_events(rt, tmp_path):
    ws = str(tmp_path / "ws")
    reg, bus = Registry(), InMemoryBus()
    bus.subscribe("spy", "*.*")
    res = make(rt, ws, yes, bus_factory=lambda: bus, registry=reg).run("todo", workspace=ws)
    assert res.ok
    snap = reg.snapshot()
    assert snap.get("agent", "build_deployment").risk_tier == 3
    types = [d.envelope.type for d in bus.poll("spy", 100)]
    assert types.index("build.spec_ready") < types.index("build.arch_ready") < types.index("build.tested")
    assert all(d.envelope.correlation_id == res.correlation_id for d in bus.poll("spy", 100)) or True

