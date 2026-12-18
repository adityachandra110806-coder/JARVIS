"""Proposal integration: admission, release, worker, reconciliation and relay.

All launcher processes and containment verdicts here are TEST-ONLY stand-ins.
These checks do not establish production containment or host authority.
"""
import io
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from core import f108_clock
from core import f108_launcher as launcher
from core import f108_supervision as supervision
from core import route_entrypoint as route
from core import f108_output as output_spool
from core.f108_errors import UncertainDispatch
from core.f108_worker import work
from core.identity import InvalidId, EntityType, new_id
from core.safety import SystemHalted
from infrastructure.persistent_guards import ClaimReconciled
from core.persistent_recovery_authorizer import (
    RecordRecoveryRetryExhausted, RecoveryAuthorizerUnavailable,
)
from test_continuous_cycle import env, rt


# AUD-1211-038 (TEST-ONLY determinism). These tests run the F-108 parent, the
# launcher and the worker as THREADS of one process. The F-115 high-water latch
# is per process (per FakeClock under the seam): a thread that samples tick t1,
# is preempted, and observes it after another thread observed t2 > t1 closes
# the latch for good ("tick decreased"), and every later reader then reports
# uncertainty. On a slow host that happened often. Production runs the three
# roles as separate processes, so nothing here changes production timing.
#   * FROZEN_TICK: a test-controlled constant tick, so samples from different
#     threads can never arrive out of order and the boot deadline never elapses.
#   * WIDE_*: generous civil deadlines. Every wait in these tests ends on a
#     state change, so a wide deadline costs no run time on a healthy host.
FROZEN_TICK = 10**12
WIDE_OVERHEAD_SECONDS = 60.0
WIDE_GRACE_SECONDS = 5.0
WIDE_WAIT_SECONDS = 60.0


def frozen_clock():
    return f108_clock.FakeClock(tick=FROZEN_TICK)


@pytest.fixture(autouse=True)
def fresh_process_latch(monkeypatch):
    """The process latch is process-global state: isolate it per test."""
    monkeypatch.setattr(f108_clock, "_PROCESS_LATCH", f108_clock._Latch())


class FakeRuntime:
    def __init__(self, data):
        self.data = str(data)

    def preflight(self):
        return {"go": True}


def request(mission_id="test-mission"):
    return {"mission_id": mission_id, "index": 0,
            "step": {"step_id": "s1", "action": "fake"},
            "dispatcher": {"timeout_seconds": 0.5}}


@pytest.mark.parametrize("code,exception_type", [
    (4, SystemHalted), (5, InvalidId), (6, ClaimReconciled),
    (7, RecordRecoveryRetryExhausted), (8, RecoveryAuthorizerUnavailable),
    (9, None),
])
def test_cli_real_supervision_handoff_codes(tmp_path, monkeypatch, capsys,
                                             code, exception_type):
    """CLI -> supervise -> admission -> launcher -> worker -> reconcile -> relay."""
    rt = FakeRuntime(tmp_path)
    supervision.initialize_store(rt.data)
    monkeypatch.setattr("core.bootstrap.Runtime", lambda: rt)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(request())))
    if exception_type is not None:
        exc = exception_type.__new__(exception_type)
        Exception.__init__(exc, "injected fake tool result")
    def fake_tool_route(_):
        if code == 9:
            # TEST-ONLY fake tool reaches the first retained-byte cap.
            binding = SimpleNamespace(open_bound=lambda: os.open(os.devnull, os.O_RDONLY))
            output_spool.managed_run(binding, ["fake"], str(tmp_path), 0.5)
        raise exc
    monkeypatch.setattr(route, "run_one_step", fake_tool_route)

    # TEST-ONLY positive containment verdict. Production remains fail closed.
    real_reconcile = launcher.reconcile_terminal
    monkeypatch.setattr(launcher, "reconcile_terminal",
                        lambda conn, data, attempt, proc, verifier:
                        real_reconcile(conn, data, attempt, proc, lambda _: True))
    monkeypatch.setattr(launcher, "_group_empty", lambda pid: True)
    monkeypatch.setattr(launcher, "os", SimpleNamespace(name="posix", killpg=lambda *a: None))
    # TEST-ONLY F-115 fake clock shared by parent, launcher and worker threads.
    clock = frozen_clock()
    monkeypatch.setattr(launcher, "CLOCK", clock)

    class FakeProcess:
        pid = 123456
        def __init__(self, argv, **kwargs):
            if argv[0].startswith("/proc/self/fd/"):
                self.returncode = 0
                self.stdout = io.BytesIO(b"x" * output_spool.CAP)
                self.stderr = io.BytesIO(b"")
                return
            self.returncode = None
            self.thread = threading.Thread(target=self._run,
                                           args=(argv[-2], argv[-1]), daemon=True)
            self.thread.start()
        def _run(self, data, attempt):
            self.returncode = work(data, attempt, clock=clock)
        def poll(self):
            return self.returncode
        def wait(self, timeout=None):
            self.thread.join(timeout)
            return self.returncode
        def kill(self):
            raise AssertionError("fake tool already exited")

    monkeypatch.setattr(launcher.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(supervision, "ROUTE_OVERHEAD_SECONDS", WIDE_OVERHEAD_SECONDS)
    monkeypatch.setattr(supervision, "CLEANUP_GRACE_SECONDS", WIDE_GRACE_SECONDS)
    errors = []
    def launch_requested():
        try:
            with supervision._connect(rt.data) as conn:
                end = time.monotonic() + WIDE_WAIT_SECONDS
                while time.monotonic() < end:
                    row = conn.execute("SELECT attempt_id FROM attempts WHERE state='requested'").fetchone()
                    if row:
                        launcher.launch_one(conn, rt.data, row[0])
                        return
                    time.sleep(0.005)
                errors.append("no admission")
        except BaseException as error:
            errors.append(repr(error))
    thread = threading.Thread(target=launch_requested, daemon=True)
    thread.start()
    with f108_clock.seam(clock):
        assert route.main() == code
    thread.join(WIDE_WAIT_SECONDS)
    assert not errors
    output = json.loads(capsys.readouterr().out)
    if code == 9:
        assert output["status"] == "uncertain"
        assert output["dispatched"] == "unknown"
    else:
        assert output["status"] == "legacy_exception"
        assert output["cli_exit"] == code
    with supervision._connect(rt.data) as conn:
        state, containment = conn.execute("SELECT state,containment FROM attempts").fetchone()
        if code == 9:
            assert state == "uncertain"
        else:
            assert (state, containment) == ("terminal", "verified")
    with f108_clock.seam(clock):
        retry = supervision.supervise(request(), rt)
    assert retry["status"] == "escalated"


def test_cycle_uncertainty_fences_retry_and_next_step(tmp_path, env, rt, monkeypatch):
    """Cycle -> supervise -> launcher -> worker -> capped fake tool -> relay."""
    from core.autonomy import AutonomyLevel
    from core.campaign_state import CampaignStateStore
    from core.continuous_cycle import CycleOutcome, run_one_continuous_cycle
    from core.decision_ledger import DecisionLedger
    from core.coordinator import resource_key_for, AVAILABLE, ACTIVE
    from test_continuous_cycle import (
        _claim, _decision_ledger_path, _campaign_state_path, _objectives_file,
        _envelope, simulate_hardened_preflight,
    )
    simulate_hardened_preflight(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _claim(ledger, "O1")
    objectives = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    mission_id = new_id(EntityType.MISSION)
    key = resource_key_for("O1")
    generation = cs.create(key, AVAILABLE, {})
    handoff = {"mission_id": mission_id, "plan_id": "plan:seeded", "steps": [
        {"step_id": "s1", "action": "first", "risk_tier": 0, "side_effect_free": False},
        {"step_id": "s2", "action": "must-not-run", "risk_tier": 0, "side_effect_free": False},
    ]}
    assert cs.transition(key, generation, AVAILABLE, ACTIVE, handoff) is not None
    supervision.initialize_store(rt.data)
    monkeypatch.setattr(supervision, "ROUTE_OVERHEAD_SECONDS", WIDE_OVERHEAD_SECONDS)
    monkeypatch.setattr(supervision, "CLEANUP_GRACE_SECONDS", WIDE_GRACE_SECONDS)
    monkeypatch.setattr(launcher, "_group_empty", lambda pid: True)
    monkeypatch.setattr(launcher, "os", SimpleNamespace(name="posix", killpg=lambda *a: None))
    # TEST-ONLY F-115 fake clock shared by parent, launcher and worker threads.
    clock = frozen_clock()
    monkeypatch.setattr(launcher, "CLOCK", clock)
    def capped_fake_tool(_):
        binding = SimpleNamespace(open_bound=lambda: os.open(os.devnull, os.O_RDONLY))
        output_spool.managed_run(binding, ["fake"], str(tmp_path), 0.5)
    monkeypatch.setattr(route, "run_one_step", capped_fake_tool)
    class FakeProcess:
        pid = 123457
        def __init__(self, argv, **kwargs):
            if argv[0].startswith("/proc/self/fd/"):
                self.returncode = 0
                self.stdout = io.BytesIO(b"x" * output_spool.CAP)
                self.stderr = io.BytesIO(b"")
            else:
                self.returncode = None
                self.thread = threading.Thread(target=self._work,
                                               args=(argv[-2], argv[-1]), daemon=True)
                self.thread.start()
        def _work(self, data, attempt):
            self.returncode = work(data, attempt, clock=clock)
        def poll(self): return self.returncode
        def wait(self, timeout=None):
            self.thread.join(timeout)
            return self.returncode
        def kill(self): raise AssertionError("fake tool already exited")
    monkeypatch.setattr(launcher.subprocess, "Popen", FakeProcess)
    errors = []
    def launch_requested():
        try:
            with supervision._connect(rt.data) as conn:
                end = time.monotonic() + WIDE_WAIT_SECONDS
                while time.monotonic() < end:
                    row = conn.execute("SELECT attempt_id FROM attempts WHERE state='requested'").fetchone()
                    if row:
                        launcher.launch_one(conn, rt.data, row[0])
                        return
                    time.sleep(0.005)
                errors.append("no admission")
        except BaseException as error:
            errors.append(repr(error))
    thread = threading.Thread(target=launch_requested, daemon=True)
    thread.start()
    def one():
        with f108_clock.seam(clock):
            return run_one_continuous_cycle(
                rt, ledger, cs, "O1", objectives, _envelope("O1"), {"hostA": True},
                dispatcher_config={"timeout_seconds": 0.01}, high_risk_actions=())
    first = one()
    thread.join(WIDE_WAIT_SECONDS)
    assert not errors
    assert first.outcome is CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK
    assert len(first.step_results) == 1
    assert first.step_results[0]["status"] == "uncertain"
    with supervision._connect(rt.data) as conn:
        # The seam reached the parent: the admitted row carries the fake clock,
        # and the worker (not an elapsed deadline) reported the uncertainty.
        assert conn.execute("SELECT clock_id,state FROM attempts").fetchall() == [
            (f108_clock.FAKE_ID, "uncertain")]
    assert first.step_results[0]["reason"] == "worker or launcher reported uncertainty"
    second = one()
    assert second.outcome is CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK
    assert len(second.step_results) == 1
    assert second.step_results[0]["status"] == "escalated"


def test_worker_spool_spawn_retains_verified_descriptor(tmp_path, monkeypatch):
    """TEST-ONLY process: assert the worker's final argv and inherited FD."""
    import subprocess

    opened = []
    class Binding:
        def open_bound(self):
            fd = os.open(os.devnull, os.O_RDONLY)
            opened.append(fd)
            return fd
    class Process:
        returncode = 0
        stdout = io.BytesIO(b"ok")
        stderr = io.BytesIO(b"")
        def poll(self): return self.returncode
        def kill(self): raise AssertionError("already exited")
    calls = []
    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        assert argv == [f"/proc/self/fd/{opened[0]}", "exec"]
        assert kwargs["pass_fds"] == (opened[0],)
        assert kwargs["close_fds"] is True
        assert kwargs["shell"] is False
        return Process()
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    result = output_spool.managed_run(Binding(), ["exec"], str(tmp_path), 1)
    assert result.stdout == "ok"
    assert len(calls) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])


def test_worker_spool_spawn_refusal_never_retries_path(tmp_path, monkeypatch):
    """TEST-ONLY failed process: a descriptor spawn error refuses once."""
    from security.exec_verify import ExecutableRefusal

    opened = []
    class Binding:
        def open_bound(self):
            fd = os.open(os.devnull, os.O_RDONLY)
            opened.append(fd)
            return fd
    calls = []
    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))
        raise OSError("fake descriptor execution unavailable")
    monkeypatch.setattr(output_spool.subprocess, "Popen", fake_popen)
    with pytest.raises(ExecutableRefusal, match="FD_EXEC_UNAVAILABLE"):
        output_spool.managed_run(Binding(), ["exec"], str(tmp_path), 1)
    assert len(calls) == 1
    assert calls[0][0][0] == f"/proc/self/fd/{opened[0]}"
    with pytest.raises(OSError):
        os.fstat(opened[0])
