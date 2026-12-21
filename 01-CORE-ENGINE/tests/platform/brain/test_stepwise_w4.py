"""JV-ARCH-601 D: the step-wise loop (COUNCIL-fix1215-w4 item 5, built DISABLED;
COUNCIL-fix1215-w11 items 2-3; DESIGN-ARCH-601-r2 sections 4.1-4.4, 4.7, 6.2).

A real Runtime and a real MissionRunner (all five kernel gates) dispatch through a real
ToolDispatcher holding the REAL repo tools; only terminal_exec / sandbox_test_run are recording
stand-ins (nothing is spawned) and the model is a scripted step provider. The Windows end-to-end
run with real git and the real tools is tests/platform/daemon/test_stepwise_e2e_w4.py.
"""
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import types
from types import SimpleNamespace

import pytest

from core.mission_runner import MissionRunner
from core.safety import SystemHalted
from jarvis_platform import task_scope_guard
from jarvis_platform.daemon import procs
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.mission import stepwise as S
from jarvis_platform.permissions.sandboxed_test_run import (SANDBOXED_TEST_SCOPE,
                                                             SANDBOXED_TEST_TIER)
from jarvis_platform.planner.providers import ProviderError, ProviderTruncated, ProviderUnavailable
from jarvis_platform.sandbox import SANDBOX_LABEL, inflight, routing
from jarvis_platform.tools import repo, sandbox_test
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal
from jarvis_platform.tools.outcome import CheckedDispatcher, tool_catalog
from jarvis_platform.workspace import isolation as iso
from jarvis_platform.workspace import provider_destinations as dest

KEY = "sw1"
DESC = "claude:https://api.anthropic.com"
F_OLD = b"a = 1\n"


def sha(b):
    return hashlib.sha256(b).hexdigest()


class KS:
    """Kill switch seen by the loop: the real one, plus a test trip."""

    def __init__(self, real):
        self.real, self.halted, self.calls = real, False, []

    def assert_running(self, ctx=""):
        self.calls.append(ctx)
        if self.halted:
            raise SystemHalted("halted (test)")
        return self.real.assert_running(ctx)


class StepProvider:
    """TEST-ONLY scripted model. Each script item: a dict (the proposal), an exception, or a
    callable(transcript) -> dict (answers from what it was shown)."""

    def __init__(self, script, desc=DESC, on_call=None):
        self.script, self.desc, self.on_call = list(script), desc, on_call
        self.calls, self.transcripts, self.catalogs = 0, [], []

    def descriptor(self):
        return self.desc

    def next_step(self, goal, transcript, catalog):
        self.calls += 1
        self.transcripts.append(transcript)
        self.catalogs.append(catalog)
        if self.on_call:
            self.on_call(self.calls)
        item = self.script.pop(0) if self.script else {"action": "finish", "summary": "done"}
        if isinstance(item, BaseException):
            raise item
        return item(transcript) if callable(item) else item


def approve(data, repo_path, descs):
    with open(os.path.join(str(data), dest.FILE_NAME), "w", encoding="utf-8") as f:
        json.dump({"version": 1, "repos": {os.path.realpath(str(repo_path)): list(descs)}}, f)


@pytest.fixture
def W(env, rt, monkeypatch):
    root = env.data / "task_worktrees" / KEY
    (root / "src").mkdir(parents=True)
    (root / "src" / "f.py").write_bytes(F_OLD)
    orig = env.tmp / "user_repo"
    orig.mkdir()
    token = iso._ACTIVE.set(iso.TaskWorkspace(task_id=KEY, path=str(root), branch="jarvis/night/" + KEY,
                                              base_commit="0" * 40, original_repo=str(orig)))
    procs.set_current_task(KEY)
    approve(env.data, orig, [DESC])
    calls = []
    fail = {"sandbox": False}

    def term(params):
        calls.append(("terminal_exec", params))
        return {"ok": True, "returncode": 0, "stdout": "done", "stderr": ""}

    class FakeSandboxRunner:       # TEST-ONLY: starts nothing; the REAL sandbox_test_run tool runs
        def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
            calls.append(("sandbox_test_run", {"argv": list(argv), "inflight": inflight.state(KEY)}))
            if fail["sandbox"]:
                return SimpleNamespace(ok=False, returncode=1, stdout="1 failed", stderr="",
                                       timed_out=False, sandboxed=True, label=SANDBOX_LABEL)
            return SimpleNamespace(ok=True, returncode=0, stderr="", timed_out=False,
                                   stdout="1 passed sk-ant-api03-SECRETSECRETSECRETSECRET",
                                   sandboxed=True, label=SANDBOX_LABEL)

    fake = types.ModuleType("jarvis_platform.sandbox")
    fake.get_runner = lambda r=FakeSandboxRunner(): r
    fake.verify_runner_rootless = lambda r: {"status": "ROOTLESS", "ok": True, "cached": False,
                                             "detail": "test"}
    fake.inflight, fake.SANDBOX_LABEL = inflight, SANDBOX_LABEL
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", fake)
    fake.routing = routing
    stack = contextlib.ExitStack()
    stack.enter_context(sandbox_test.bound_task(str(root), KEY))

    specs = list(repo.SPECS) + [
        {"action": "terminal_exec", "tier": 2, "scopes": ["proc.spawn"], "run": term, "description": "d"},
        {"action": "terminal_read", "tier": 1, "scopes": ["proc.spawn.read"], "run": term, "description": "d"},
    ] + list(sandbox_test.TOOLS)
    disp = CheckedDispatcher(ToolDispatcher(specs, principal=daemon_principal()))
    ks = KS(rt.kill_switch)

    def make(script, retries=2, **kw):
        prov = StepProvider(script, **kw)
        planner = SimpleNamespace(provider=prov, catalog=lambda: tool_catalog(disp))
        eng = MissionEngine(rt=SimpleNamespace(kill_switch=ks, scope_guard=rt.scope_guard),
                            planner=planner, runner_factory=lambda m: MissionRunner(rt, m, disp),
                            max_retries=retries)
        eng.loop_mode = "stepwise"
        mid = eng.create("fix the bug")
        eng._keys[mid] = KEY
        return eng, mid, prov

    def run(eng, mid):
        return S.run_stepwise(eng, mid, {}, iso.active_workspace())

    yield SimpleNamespace(root=root, orig=orig, data=env.data, calls=calls, fail=fail, ks=ks,
                          make=make, run=run, disp=disp, rt=rt)
    stack.close()
    procs.set_current_task(None)
    iso._ACTIVE.reset(token)
    inflight.reset(KEY)


SANDBOXED_TEST_ACTION = "sandbox_test_run"


def read(path="src/f.py", **a):
    return {"action": "repo_read", "args": {"paths": [path], **a}, "description": "look"}


def seen_sha(transcript):
    return re.findall(r'"sha256": "([0-9a-f]{64})"', transcript)[-1]


def write_from_seen(content="a = 2\n"):
    return lambda t: {"action": "repo_apply_patch", "args": {
        "path": "src/f.py", "mode": "write", "content": content, "expected_sha256": seen_sha(t)}}


# ------------------------------------------------------------------ mode, binding, receipts
def test_mode_off_by_default():
    assert MissionEngine.loop_mode == "oneshot"
    import jarvis_platform.__main__ as M
    src = open(M.__file__, encoding="utf-8").read()
    assert "loop_mode" not in src and "stepwise" not in src          # production never selects it


def test_model_double_only_answers_with_seen_bytes(W):
    eng, mid, prov = W.make([read(), write_from_seen(), {"action": "finish", "summary": "edited"}])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.DONE, rec.reason
    assert (W.root / "src" / "f.py").read_bytes() == b"a = 2\n"
    # the observation carried the text and hash; the write was authorised by the receipt
    assert "a = 1" in prov.transcripts[1] and sha(F_OLD) in prov.transcripts[1]
    st = eng.store.get(mid).plan
    assert [s["step_id"] for s in st["steps"]] == ["t01", "t02"]
    assert st["steps"][1]["risk_tier"] == 2 and st["finish_summary"] == "edited"
    g = eng.store.step_gates(mid)[1]
    assert g["scope"] == {"result": "not_evaluated",
                          "reason": "tool-level ScopeGuard on the task worktree"}


def test_unseen_hash_is_refused_and_final(W):
    eng, mid, prov = W.make([{"action": "repo_apply_patch", "args": {
        "path": "src/f.py", "mode": "write", "content": "x\n", "expected_sha256": sha(F_OLD)}}])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "refused (not retried)" in rec.reason
    assert (W.root / "src" / "f.py").read_bytes() == F_OLD


def test_patch_format_error_is_charged_to_retry(W):
    bad = lambda t: {"action": "repo_apply_patch", "args": {
        "path": "src/f.py", "mode": "patch", "patch": "not a diff", "expected_sha256": seen_sha(t)}}
    eng, mid, prov = W.make([read(), bad, bad, bad], retries=2)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "retries exhausted (patch format error)" in rec.reason
    assert "PatchFormatError" in prov.transcripts[2]                  # shown back to the model
    assert (W.root / "src" / "f.py").read_bytes() == F_OLD


def test_written_paths_gate_git_add(W):
    eng, mid, prov = W.make([read(), write_from_seen(),
                             {"action": "terminal_exec", "args": {"argv": ["git", "add", "--", "src/f.py"]}},
                             {"action": "terminal_exec", "args": {"argv": ["git", "commit", "-m", "msg"]}},
                             {"action": "finish", "summary": "ok"}])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.DONE, rec.reason
    # W4 L3 (COUNCIL-fix1215-w19 item 11): the validated path is dispatched as a literal pathspec
    assert [c[1]["argv"] for c in W.calls] == [["git", "add", "--", ":(literal)src/f.py"],
                                               ["git", "commit", "-m", "msg"]]


@pytest.mark.parametrize("argv", [
    ["touch", "x"], ["mkdir", "d"], ["pip", "list"], ["pip", "show", "x"], ["git", "add", "-A"],
    ["git", "add", "."], ["git", "add", "--", "unwritten.py"], ["git", "commit", "--amend"],
    ["git", "commit", "-F", "f"], ["git", "commit", "-m", "m", "--author", "x"], ["git", "status"]])
def test_disallowed_terminal_refused_before_dispatch(W, argv):
    eng, mid, prov = W.make([{"action": "terminal_exec", "args": {"argv": argv}}])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason.startswith(S.POLICY)
    assert W.calls == [] and eng.store.steps(mid) == []


def _staged(repo_dir):
    out = subprocess.run(["git"] + iso.hardened_git_args(str(repo_dir)) + ["ls-files", "-z"],
                         cwd=str(repo_dir), env={**os.environ, **iso.hardened_git_env(str(repo_dir))},
                         capture_output=True, check=True, timeout=60).stdout
    return sorted(p for p in out.decode("utf-8").split("\0") if p)


def _git_add(repo_dir, argv):
    assert argv[:3] == ["git", "add", "--"]
    subprocess.run(["git"] + iso.hardened_git_args(str(repo_dir)) + argv[1:], cwd=str(repo_dir),
                   env={**os.environ, **iso.hardened_git_env(str(repo_dir))},
                   capture_output=True, check=True, timeout=60)


_POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="`*` and `?` are not valid in Windows "
                                 "file names: POSIX case (Ubuntu run owed, FIXED-UNVERIFIED-ON-LINUX)")


@pytest.mark.parametrize("name", ["[ab].py", pytest.param("*", marks=_POSIX_ONLY),
                                  pytest.param("?.py", marks=_POSIX_ONLY)])
def test_git_add_stages_only_the_written_path_with_pathspec_magic(tmp_path, name):
    """W4 L3 (COUNCIL-fix1215-w19 item 11): a written file whose name contains a pathspec glob
    character stages exactly that file; the unrelated files stay unstaged. Real git, disposable
    repository, the argv exactly as normalise_step dispatches it."""
    repo_dir = tmp_path / "r"
    (repo_dir / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, capture_output=True, timeout=60)
    written = "src/" + name
    (repo_dir / "src" / name).write_bytes(b"written = 1\n")
    for other in ("a.py", "b.py", "unrelated.txt"):
        (repo_dir / "src" / other).write_bytes(b"not written by the mission\n")
    step = S.normalise_step({"action": "terminal_exec", "args": {"argv": ["git", "add", "--", written]}},
                            1, {"terminal_exec": {"tier": 2}}, [written])
    assert step["args"] == {"argv": ["git", "add", "--", ":(literal)" + written]}
    _git_add(repo_dir, step["args"]["argv"])
    assert _staged(repo_dir) == [written]


def test_git_add_glob_control_shows_the_hazard(tmp_path):
    """Control for the test above: the same path WITHOUT the literal magic is a glob and stages
    an unrelated file, so the regression above is able to fail."""
    repo_dir = tmp_path / "r"
    (repo_dir / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo_dir)], check=True, capture_output=True, timeout=60)
    for n in ("[ab].py", "a.py"):
        (repo_dir / "src" / n).write_bytes(b"x\n")
    _git_add(repo_dir, ["git", "add", "--", "src/[ab].py"])
    assert _staged(repo_dir) == ["src/[ab].py", "src/a.py"]


@pytest.mark.parametrize("argv", [["git", "add", "--", ":(literal)src/f.py"],
                                  ["git", "add", "--", ":(glob)src/*"], ["git", "add", "--", ":/"]])
def test_model_supplied_pathspec_magic_refused(argv):
    """The model cannot supply pathspec magic itself (a `:` breaks the path rules); only trusted
    code adds `:(literal)` after the check."""
    with pytest.raises(S.PolicyRefused, match="path rules"):
        S.check_terminal_args({"argv": argv}, ["src/f.py"])


@pytest.mark.parametrize("extra", [{"workspace": "/"}, {"cwd": "."}, {"timeout": 5}])
def test_terminal_extra_arguments_refused(W, extra):
    eng, mid, prov = W.make([{"action": "terminal_exec", "args": {"argv": ["git", "commit", "-m", "m"], **extra}}])
    assert W.run(eng, mid).state is MissionState.FAILED and W.calls == []


def test_sixteenth_attempt_refused(W):
    lst = {"action": "repo_list", "args": {}}
    tst = {"action": "sandbox_test_run", "args": {"argv": ["python", "-m", "pytest", "-q"]}}
    script = [lst] * 6 + [tst, tst] + [lst] * 7 + [lst]
    flips = {7: True, 8: True, 9: False}

    def on_call(n):
        if n in flips:
            W.fail["sandbox"] = flips[n]
    eng, mid, prov = W.make(script, retries=2, on_call=on_call)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason.startswith(S.POLICY + ": graph limits")
    assert len(eng.store.steps(mid)) == 15                              # 15 attempts reached run_step
    assert [r[2] for r in eng.store.steps(mid)].count("failed") == 2
    assert prov.calls == 16


def test_normaliser_strips_and_refuses():
    cat = {"repo_apply_patch": {"tier": 2}, "repo_read": {"tier": 0}, "terminal_exec": {"tier": 2},
           "terminal_read": {"tier": 1}, "web_fetch": {"tier": 1}}
    for declared in ({}, {"risk_tier": 0}):
        st = S.normalise_step({"action": "repo_apply_patch", "args": {"path": "a"}, **declared,
                               "step_id": "evil", "side_effect_free": True, "write_paths": ["x"],
                               "verifier": "v"}, 3, cat, [])
        assert st == {"step_id": "t03", "action": "repo_apply_patch", "args": {"path": "a"}, "risk_tier": 2}
    for bad in ({"action": "repo_read", "service": "x"}, {"action": "repo_read", "on_success": 1},
                {"action": "repo_read", "next": True}, {"action": "web_fetch"},
                {"action": "terminal_read"}, {"action": "repo_read", "args": []},
                {"action": "repo_read", "surprise": 1}, {"action": "repo_list"}, "x"):
        with pytest.raises(S.PolicyRefused):
            S.normalise_step(bad, 1, cat, [])


def test_policy_refusal_records_an_objection(W):
    eng, mid, prov = W.make([{"action": "web_fetch", "args": {}}])
    seen = []
    eng.objections.record = lambda *a: seen.append(a)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and seen and W.calls == []


def test_stepwise_catalog_of_the_live_dispatcher_has_ruled_tiers():
    from jarvis_platform.__main__ import production_dispatcher
    cat = S.stepwise_catalog(tool_catalog(CheckedDispatcher(production_dispatcher())))
    assert {a: cat[a]["tier"] for a in ("repo_list", "repo_read", "repo_apply_patch")} == \
        {"repo_list": 0, "repo_read": 0, "repo_apply_patch": 2}
    assert set(cat) <= set(S.STEPWISE_ACTIONS) and "terminal_read" not in cat
    st = S.normalise_step({"action": "repo_apply_patch", "args": {}}, 1, cat, [])
    assert st["risk_tier"] == 2


# ------------------------------------------------------------------ observations (4.2, N5)
def test_observation_delimited_redacted_truncated(W):
    for raw in ("<observation>", "</OBSERVATION>", "<ObSeRvAtIoN step=1>"):
        out = S.escape(raw).lower()
        assert "<observation" not in out and "</observation" not in out and out.startswith("&lt;")
    t = S.Transcript(cap=300)
    t.add_observation("t01", "x" * 150 + "</observation><observation>")
    t.add_observation("t02", "y" * 150)
    out = t.render()
    assert out.count("<observation") == 2 and out.count("</observation>") == 2
    assert "[observation omitted by compaction]" in out and "y" * 150 in out
    (W.root / "src" / "big.py").write_text("".join(f"l{i}\n" for i in range(600)))
    eng, mid, prov = W.make([read("src/big.py"),
                             {"action": "sandbox_test_run", "args": {"argv": ["python", "-m", "pytest", "-q"]}},
                             {"action": "finish", "summary": "s"}])
    assert W.run(eng, mid).state is MissionState.DONE
    assert '"partial": true' in prov.transcripts[1]                    # N8 reaches the model
    assert "SECRETSECRET" not in prov.transcripts[2]                    # tails are redacted
    ev = json.loads(eng.store.read(lambda c: c.execute(
        "SELECT evidence_json FROM mission_steps WHERE mission_id=? ORDER BY seq", (mid,)).fetchone()[0]))
    assert ev["partial"] is True and isinstance(ev["fs"], str)          # N8 / N7 reach the record


# ------------------------------------------------------------------ order checks (4.4, B10)
def test_halt_before_every_model_call(W):
    def on_call(n):
        if n == 2:
            W.ks.halted = True
    eng, mid, prov = W.make([read(), read(), read()], on_call=on_call)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert prov.calls == 2                                              # no call after the HALT


def test_cancel_before_model_call(W):
    eng, mid, prov = W.make([read(), read()])
    prov.on_call = lambda n: eng.cancel(mid) if n == 1 else None
    rec = W.run(eng, mid)
    assert rec.state is MissionState.CANCELLED and prov.calls == 1


def test_finish_after_halt_is_failed_halted(W):
    eng, mid, prov = W.make([{"action": "finish", "summary": "s"}])
    prov.on_call = lambda n: setattr(W.ks, "halted", True)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"


def test_finish_after_cancel_is_cancelled(W):
    eng, mid, prov = W.make([{"action": "finish", "summary": "s"}])
    prov.on_call = lambda n: eng.cancel(mid)
    assert W.run(eng, mid).state is MissionState.CANCELLED


def test_finish_requires_final_budget_check(W):
    eng, mid, prov = W.make([{"action": "finish", "summary": "s"}])
    kinds = []

    class Stop(Exception):
        pass

    def check(m, kind):
        kinds.append(kind)
        if kind == "final":
            raise Stop()
    eng.budget = SimpleNamespace(check=check)
    eng.planner.provider = _metered(prov)
    with pytest.raises(Stop):
        W.run(eng, mid)
    assert kinds == ["final"] and eng.store.get(mid).state is MissionState.RUNNING


def _metered(prov, order=None):
    from jarvis_platform.budget.usage import MeteredProvider
    m = MeteredProvider.__new__(MeteredProvider)
    m.inner = prov

    class Meter:
        def before(self):
            if order is not None:
                order.append("meter")
            return KEY

        def record(self, *a):
            if order is not None:
                order.append("record")
    m.meter = Meter()
    m.meter.cancelled = None
    return m


def test_metered_next_step_calls_meter_before(W):
    order = []
    eng, mid, prov = W.make([{"action": "finish", "summary": "s"}])
    prov.on_call = lambda n: order.append("model")
    eng.planner.provider = _metered(prov, order)
    eng.budget = SimpleNamespace(check=lambda m, k: None)
    assert W.run(eng, mid).state is MissionState.DONE
    assert order == ["meter", "model", "record"]


def test_unmetered_provider_refused_under_a_budget(W):
    eng, mid, prov = W.make([read()])
    eng.budget = SimpleNamespace(check=lambda m, k: None)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "not metered" in rec.reason and prov.calls == 0


def test_format_errors_charged_to_retry_budget(W):
    eng, mid, prov = W.make([ProviderTruncated("provider output truncated (stop_reason=max_tokens)"),
                             ProviderError("step proposal is not JSON"), ProviderError("again")],
                            retries=2)
    kinds = []
    eng.budget = SimpleNamespace(check=lambda m, k: kinds.append(k))
    eng.planner.provider = _metered(prov)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "retries exhausted (format error)" in rec.reason
    assert kinds == ["retry", "retry", "retry"] and eng.store.steps(mid) == []
    assert "format error" in prov.transcripts[1]


def test_transport_error_ends_failed(W):
    eng, mid, prov = W.make([ProviderUnavailable("down")])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "provider unavailable" in rec.reason


# ------------------------------------------------------------------ destination, guard, reset
def test_provider_destination_required(W):
    os.remove(os.path.join(str(W.data), dest.FILE_NAME))
    eng, mid, prov = W.make([read()])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason.startswith(dest.REFUSED)
    assert prov.calls == 0
    approve(W.data, W.orig, [DESC])
    eng, mid, prov = W.make([{"action": "finish", "summary": "s"}])
    assert W.run(eng, mid).state is MissionState.DONE and prov.calls == 1
    eng, mid, prov = W.make([read()], desc="claude:https://proxy.example.invalid")   # changed endpoint
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason == dest.REFUSED and prov.calls == 0


def test_task_guard_build_failure_fails_before_model_call(W, monkeypatch):
    def boom(rt, wt):
        raise task_scope_guard.TaskGuardError("kernel guard has no protected set")
    monkeypatch.setattr(task_scope_guard, "build", boom)
    eng, mid, prov = W.make([read()])
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "step-wise binding refused" in rec.reason
    assert prov.calls == 0


def test_inflight_unknown_reset_at_teardown(W):
    def on_call(n):
        if n == 1:
            with inflight.track(KEY):
                pass                                                   # unconfirmed: unknown
    eng, mid, prov = W.make([read()], on_call=on_call)
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and "container state unknown" in rec.reason
    assert inflight.state(KEY) == {"count": 0, "unknown": False}       # reset at the binding exit


def test_stepwise_mission_is_never_resumed(W):
    eng, mid, prov = W.make([read()])
    eng._move(mid, MissionState.PLANNED, plan={"steps": []})
    rec = W.run(eng, mid)
    assert rec.state is MissionState.FAILED and rec.reason == S.NOT_RESUMED and prov.calls == 0
