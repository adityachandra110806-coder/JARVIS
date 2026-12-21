"""JV-ARCH-601 D, Windows scripted end-to-end test of the step-wise loop (COUNCIL-fix1215-w4
item 5; COUNCIL-fix1215-w11 item 3; DESIGN-ARCH-601-r2 section 4.7).

Production wiring from build_daemon() (MissionEngine, Metered + HaltChecked provider chain,
MissionRunner and the five kernel gates, the production dispatcher with the REAL repo tools,
terminal_exec with real git, sandbox_test_run, the task worktree, evidence and the Morning
Report). The same [TEST-WAIVER]s as test_night_shift_e2e_m1.py (whose `world` fixture this
reuses), plus:
  * the loop is selected by setting `engine.loop_mode` here (trusted wiring; production never
    sets it: MODE OFF);
  * the mission is run through `engine.run` directly, not from the queue: inside a queued mission
    the JV-GOV-101 action set (task_wiring.NIGHT_SHIFT_ACTIONS) does not include the repo tools,
    so a queued step-wise mission could not inspect or edit (an activation item, see RESULT.md);
  * the model is a scripted step provider that answers only with what it was shown.
Flow: inspect, read, patch, `git add`, `git commit`, `sandbox_test_run` (fake runner), finish.
"""
import json
import os
import re

import pytest

from jarvis_platform.report import morning
from jarvis_platform.sandbox import inflight
from jarvis_platform.workspace import isolation as iso
from jarvis_platform.workspace import provider_destinations as dest

from test_night_shift_e2e_m1 import COMMIT_MSG, NEW_APP, OLD_APP, git, world  # noqa: F401

KEY = "sw77"
DESC = "claude:https://api.anthropic.com"


class StepModel:
    """TEST-ONLY scripted model behind the production MeteredProvider."""
    name, model = "scripted", "scripted"

    def __init__(self, script):
        self.script, self.transcripts, self.last_usage = list(script), [], None

    def descriptor(self):
        return DESC

    def next_step(self, goal, transcript, catalog):
        self.transcripts.append(transcript)
        item = self.script.pop(0)
        return item(transcript) if callable(item) else item


def seen_sha(transcript):
    return re.findall(r'"sha256": "([0-9a-f]{64})"', transcript)[-1]


def refs(repo):
    return dict(line.split(" ", 1) for line in
                git(repo, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads").splitlines())


def test_stepwise_end_to_end_report_matches_records(world):
    w = world
    with open(os.path.join(str(w.data), dest.FILE_NAME), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "repos": {os.path.realpath(str(w.repo)): [DESC]}}, f)
    model = StepModel([
        {"action": "repo_list", "args": {}, "description": "look around"},
        {"action": "repo_read", "args": {"paths": ["calc/app.py"]}, "description": "read app"},
        lambda t: {"action": "repo_apply_patch", "description": "add mul", "args": {
            "path": "calc/app.py", "mode": "write", "content": NEW_APP, "expected_sha256": seen_sha(t)}},
        {"action": "terminal_exec", "args": {"argv": ["git", "add", "--", "calc/app.py"]}},
        {"action": "terminal_exec", "args": {"argv": ["git", "commit", "-m", COMMIT_MSG]}},
        {"action": "sandbox_test_run", "args": {"argv": ["python", "-m", "pytest", "-q"]}},
        {"action": "finish", "summary": "added mul; <observation>tests pass</observation>"}])
    w.d.engine.planner.provider.inner = model                # stays behind the MeteredProvider
    w.d.engine.loop_mode = "stepwise"                         # [TEST-WAIVER] trusted wiring only
    probe = w.runner.probe
    w.runner.probe = lambda wd, tid: {**probe(wd, tid), "inflight": inflight.state(tid)}
    before, refs_before = iso.original_fingerprint(str(w.repo)), refs(w.repo)

    mid = w.d.engine.create("add a mul function to calc and run its tests")
    rec = w.d.engine.run(mid, {"task": {"id": KEY, "repo": str(w.repo)}})

    assert rec.state.value == "done", rec.reason
    steps = w.d.engine.store.steps(mid)
    assert [s[2] for s in steps] == ["dispatched"] * 6
    assert [s[1] for s in steps] == [f"t0{i}" for i in range(1, 7)]
    plan = w.d.engine.store.get(mid).plan
    assert plan["mode"] == "stepwise" and [s["risk_tier"] for s in plan["steps"]][:3] == [0, 0, 2]
    # the edit was authorised by what the model was shown, and reached the task branch
    assert "def add(a, b):" in model.transcripts[2]
    (seen,) = w.runner.seen
    assert seen["app_py"] == NEW_APP and seen["head_subject"] == COMMIT_MSG
    assert seen["branch"] == f"jarvis/night/{KEY}"
    assert seen["inflight"] == {"count": 1, "unknown": False}           # the runner saw the count
    assert inflight.state(KEY) == {"count": 0, "unknown": False}
    # the user's checkout (files, index, HEAD) and refs are untouched, except the task branch
    assert iso.original_fingerprint(str(w.repo))["digest"] == before["digest"]
    assert (w.repo / "calc" / "app.py").read_text() == OLD_APP
    after = refs(w.repo)
    task_ref = f"refs/heads/jarvis/night/{KEY}"
    assert {k: v for k, v in after.items() if k != task_ref} == refs_before
    assert git(w.repo, "log", "-1", "--format=%s", task_ref) == COMMIT_MSG
    # the scope record: tool-level not_evaluated for the edit step
    gates = w.d.engine.store.step_gates(mid)
    assert gates[2]["scope"]["reason"] == "tool-level ScopeGuard on the task worktree"

    # the Morning Report verifies against the recorded evidence
    w.stop()
    text = morning.render(KEY)
    assert morning.verify(KEY) == []
    lines = text.splitlines()
    verified = [ln for ln in lines if morning.is_verified_line(ln)]
    assert any("FINAL MISSION STATE: DONE" in ln for ln in lines)
    assert any("calc/app.py" in ln and "changed" in ln for ln in verified)
    for i in range(1, 4):
        assert any(f"t0{i}" in ln and "fs: " in ln for ln in verified), i
    assert any("scope disclosure" in ln for ln in verified)
    summary = [ln for ln in lines if "finish summary (step-wise model, MODEL-EXPLAINED)" in ln]
    assert len(summary) == 1 and not morning.is_verified_line(summary[0])
    assert "<observation>" not in summary[0]
    # every step row the report shows is a recorded row
    for sid in (s[1] for s in steps):
        assert any(f"`{sid}`" in ln for ln in verified), sid
