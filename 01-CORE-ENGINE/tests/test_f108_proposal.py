"""Hermetic F-108 proposal checks; run only after the implementation gate.

No real Codex executable, service manager, or repository state is used.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import f108_clock
from core import f108_launcher as launcher
from core import f108_output as output
from core import f108_supervision as f108
from core.f108_errors import UncertainDispatch
from core.route_entrypoint import main


def fake_executable_binding():
    """TEST-ONLY descriptor for mocked tool process creation."""
    return SimpleNamespace(open_bound=lambda: os.open(os.devnull, os.O_RDONLY))


class FakeRuntime:
    def __init__(self, data):
        self.data = str(data)

    def preflight(self):
        return {"go": True}


def payload():
    return {"mission_id": "test-mission", "index": 0,
            "step": {"step_id": "s1", "action": "fake"},
            "dispatcher": {"timeout_seconds": 0.03}}


def short_deadline(monkeypatch):
    monkeypatch.setattr(f108, "ROUTE_OVERHEAD_SECONDS", 0.01)
    monkeypatch.setattr(f108, "CLEANUP_GRACE_SECONDS", 0.01)


# Real-clock hang guard only (the production ROUTE_OVERHEAD_SECONDS); the deadline
# logic itself is checked on the deterministic clock below (Council w39-1).
HANG_GUARD_SECONDS = 30.0
# Frozen F-115 boot tick for the deterministic-clock runs (Council w80-7).
FROZEN_TICK = 10**12


class DeterministicClock:
    """TEST-ONLY stand-in for ``f108.time``: monotonic() advances only through sleep().

    time() stays the real wall clock. Store I/O (secret fsync, COMMIT) costs no simulated
    time, so runner disk stalls cannot fail the parent-deadline checks, and a deadline
    overrun in the poll loop cannot hide behind fast I/O.

    supervise() also ends its poll loop on the F-115 boot clock, which this class does not
    replace. supervise_on_deterministic_clock() freezes that tick, so a store stall cannot
    end the loop through the boot clock and an overrun cannot hide behind it.
    """
    START = 0.0
    MAX_SLEEPS = 10_000
    # A loop that never sleeps never advances the clock; this cap fails it promptly.
    MAX_MONOTONIC_CALLS = 1_000

    def __init__(self):
        self.now = self.START
        self.sleeps = []  # (requested seconds, simulated monotonic time of the request)
        self.monotonic_calls = 0
        self.time = time.time

    def monotonic(self):
        self.monotonic_calls += 1
        if self.monotonic_calls > self.MAX_MONOTONIC_CALLS:
            raise AssertionError("supervise() read the clock without advancing it (no sleep)")
        return self.now

    def sleep(self, seconds):
        self.sleeps.append((seconds, self.now))
        if len(self.sleeps) > self.MAX_SLEEPS:
            raise AssertionError("supervise() kept polling past its parent deadline")
        self.now += seconds


def supervise_on_deterministic_clock(monkeypatch, request, rt):
    clock = DeterministicClock()
    monkeypatch.setattr(f108, "time", clock)
    real_start = time.monotonic()
    with f108_clock.seam(f108_clock.FakeClock(tick=FROZEN_TICK)):
        result = f108.supervise(request, rt)
    assert time.monotonic() - real_start < HANG_GUARD_SECONDS
    return clock, result


def assert_parent_deadline_respected(clock, result):
    assert result["reason"] == "route deadline elapsed"
    deadline_s = result["deadline_s"]
    deadline = clock.START + deadline_s
    for requested, requested_at in clock.sleeps:
        assert requested <= deadline - requested_at
    elapsed = clock.now - clock.START
    assert deadline_s <= elapsed <= deadline_s + f108.POLL_SECONDS
    assert result["elapsed_s"] <= deadline_s + f108.POLL_SECONDS


def test_parent_deadline_and_preclaim_admission_blocks_retry(tmp_path, monkeypatch):
    short_deadline(monkeypatch)
    rt = FakeRuntime(tmp_path)
    f108.initialize_store(rt.data)
    clock, first = supervise_on_deterministic_clock(monkeypatch, payload(), rt)
    assert first["status"] == "uncertain"
    assert_parent_deadline_respected(clock, first)
    assert first["attempt_id"] != "unallocated"
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT count(*) FROM attempts").fetchone() == (1,)
    # No worker and no ledger claim have been made; durable admission still
    # prevents another same-key worker request.
    second = f108.supervise(payload(), rt)
    assert second["status"] == "escalated"
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT count(*) FROM attempts").fetchone() == (1,)


def test_mac_covers_status_and_rejects_bad_records():
    key = bytes(range(32))
    result = {"request_digest": "d", "route": {"status": "dispatched"}}
    record = {"attempt_id": "a", "status": "terminal", "result": result,
              "mac": f108.result_mac(key, "a", "terminal", result)}
    assert f108.verify_result(key, f108.canonical(record), "a", "d") == record
    changed = dict(record, status="uncertain")
    with pytest.raises(ValueError):
        f108.verify_result(key, f108.canonical(changed), "a", "d")
    with pytest.raises(ValueError):
        f108.verify_result(key, b'{"attempt_id":"a","attempt_id":"a"}', "a", "d")
    with pytest.raises(ValueError):
        f108.verify_result(key, f108.canonical(record), "wrong", "d")


@pytest.mark.parametrize("size,uncertain", [
    (8 * 1024 * 1024 - 1, False),
    (8 * 1024 * 1024, True),
    (8 * 1024 * 1024 + 1, True),
])
@pytest.mark.parametrize("stream_name", ["stdout", "stderr"])
def test_output_cap_boundary_at_eight_mib(size, uncertain, stream_name, monkeypatch):
    class FakeProcess:
        stdout = io.BytesIO(b"a" * size if stream_name == "stdout" else b"")
        stderr = io.BytesIO(b"a" * size if stream_name == "stderr" else b"")
        returncode = 0
        def poll(self):
            return 0
        def kill(self):
            raise AssertionError("already exited")
    monkeypatch.setattr(output.subprocess, "Popen", lambda *a, **k: FakeProcess())
    if uncertain:
        with pytest.raises(UncertainDispatch, match="output cap"):
            output.managed_run(fake_executable_binding(), ["fake"], ".", 2)
    else:
        assert output.managed_run(fake_executable_binding(), ["fake"], ".", 2).returncode == 0


def test_parent_deadline_with_independent_blocked_process(tmp_path, monkeypatch):
    """Stand-in: a separate sleeper, not a blocked real launcher spawn."""
    short_deadline(monkeypatch)
    rt = FakeRuntime(tmp_path)
    f108.initialize_store(rt.data)
    # Outlives the 30 s real-clock guard, so a store stall cannot end it before the
    # poll() check; terminate() below ends it (Council w41-3).
    blocker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                               cwd=Path(__file__).resolve().parents[1])
    # The cleanup runs on every path, so a failure cannot orphan the 60 s blocker (Council w45-1).
    try:
        request = payload()
        request["dispatcher"]["timeout_seconds"] = 0.2
        clock, result = supervise_on_deterministic_clock(monkeypatch, request, rt)
        assert_parent_deadline_respected(clock, result)
        assert result["status"] == "uncertain"
        assert blocker.poll() is None
    finally:
        if blocker.poll() is None:
            blocker.terminate()
            try:
                blocker.wait(timeout=2)
            except subprocess.TimeoutExpired:
                blocker.kill()
                blocker.wait()


def test_cli_exit_nine_for_uncertain(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload())))
    monkeypatch.setattr(f108, "supervise", lambda _: {
        "status": "uncertain", "attempt_id": "a", "dispatched": "unknown"})
    assert main() == 9
    assert json.loads(capsys.readouterr().out)["attempt_id"] == "a"


@pytest.mark.parametrize("code,flag", [(4,"halted"), (5,None),
    (6,"reconciled"), (7,"blast_radius_uncertain"),
    (8,"recovery_authorizer_unavailable")])
def test_legacy_code_survives_worker_result_and_cli(code, flag, monkeypatch, capsys, tmp_path):
    from core.f108_worker import legacy_cli_exception, work
    from core import route_entrypoint as route_module
    from core.identity import InvalidId
    from core.safety import SystemHalted
    from infrastructure.persistent_guards import ClaimReconciled
    from core.persistent_recovery_authorizer import (
        RecordRecoveryRetryExhausted, RecoveryAuthorizerUnavailable)
    classes = {4:SystemHalted, 5:InvalidId, 6:ClaimReconciled,
               7:RecordRecoveryRetryExhausted, 8:RecoveryAuthorizerUnavailable}
    # Construct without relying on each exception's admission constructor.
    exc = classes[code].__new__(classes[code])
    Exception.__init__(exc, "injected")
    route = legacy_cli_exception(exc)
    assert route["cli_exit"] == code
    if flag:
        assert route[flag] is True
    key = bytes(range(32))
    result = {"request_digest":"d", "route":route}
    record = {"attempt_id":"a", "status":"terminal", "result":result,
              "mac":f108.result_mac(key,"a","terminal",result)}
    assert f108.verify_result(key,f108.canonical(record),"a","d")["result"]["route"] == route
    f108.initialize_store(str(tmp_path))
    clock = f108_clock.FakeClock()
    with f108._connect(str(tmp_path)) as connection, f108_clock.seam(clock):
        attempt, digest, _ = f108.admit(connection,str(tmp_path),payload(),
                                        f108_clock.make_deadline(clock.sample(),5.0,time.time()+5))
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?",(attempt,))
    def fail(_):
        raise exc
    monkeypatch.setattr(route_module,"run_one_step",fail)
    assert work(str(tmp_path),attempt,clock=clock) == 0
    with f108._connect(str(tmp_path)) as connection:
        (raw,) = connection.execute("SELECT result_json FROM attempts").fetchone()
    secret = f108._key_path(str(tmp_path),attempt).read_bytes()
    stored = f108.verify_result(secret,raw,attempt,digest)
    assert stored["result"]["route"]["cli_exit"] == code
    for name in ("JARVIS_F108_WORKER","JARVIS_F108_ATTEMPT","JARVIS_F108_DATA","JARVIS_F108_DIGEST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload())))
    monkeypatch.setattr(f108, "supervise", lambda _: route)
    assert main() == code
    assert json.loads(capsys.readouterr().out)["cli_exit"] == code


def test_invalid_output_encoding_is_uncertain(monkeypatch):
    class FakeProcess:
        stdout = io.BytesIO(b"\xff")
        stderr = io.BytesIO(b"")
        returncode = 0
        def poll(self): return 0
        def kill(self): raise AssertionError("exited")
    monkeypatch.setattr(output.subprocess, "Popen", lambda *a, **k: FakeProcess())
    with pytest.raises(UncertainDispatch, match="invalid tool output encoding"):
        output.managed_run(fake_executable_binding(), ["fake"], ".", 1)


def test_spooled_output_returns_only_excerpt(monkeypatch):
    class FakeProcess:
        stdout = io.BytesIO(b"a" * (output.EXCERPT_CHARS + 3))
        stderr = io.BytesIO(b"")
        returncode = 0
        def poll(self): return 0
        def kill(self): raise AssertionError("exited")
    monkeypatch.setattr(output.subprocess, "Popen", lambda *a, **k: FakeProcess())
    result = output.managed_run(fake_executable_binding(), ["fake"], ".", 1)
    assert len(result.stdout) == output.EXCERPT_CHARS
    assert result.f108_truncated is True


@pytest.mark.skipif(os.name == "nt", reason="descriptor execution requires Linux")
def test_pipe_holding_descendant_has_bounded_reader_wait(tmp_path):
    # Child exits while a grandchild inherits stdout; no EOF should be needed.
    # sys.executable in the descriptor-launched child is /proc/self/fd/N.
    # That descriptor closes in the nested Popen, so pass the real path in argv.
    # Council w44-2: a 10 s tool timeout leaves the direct child's interpreter startup no
    # race with the deadline, and the grandchild holds stdout for 30 s, past that timeout,
    # so only the bounded reader wait (JOIN_GRACE) can end the call in under 10 s. The
    # grandchild records its PID in tmp_path, and `finally` kills it on every path.
    import signal
    from security.exec_verify import ExecutableBinding
    tool_timeout_s = 10.0
    interpreter = str(Path(sys.executable).resolve())
    binding = ExecutableBinding(interpreter)
    if binding.reason is not None:
        # Precondition, not the behaviour under test: exec_verify only binds executables whose
        # every path component is root-owned and not group/world-writable. That holds for the
        # system Python on the Gate B VM and target host, but not for a user-owned toolcache
        # Python (e.g. GitHub's /opt/hostedtoolcache), which is correctly refused fail-closed.
        pytest.skip(f"interpreter cannot be bound by exec_verify here ({binding.reason}): "
                    f"needs a root-owned interpreter path such as the system python3")
    pid_file = tmp_path / "grandchild.pid"
    script = ("import os,subprocess,sys; g=subprocess.Popen([sys.argv[1],'-c',"
              "'import time; time.sleep(30)'], stdout=sys.stdout, stderr=sys.stderr); "
              "f=os.open(sys.argv[2],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); "
              "os.write(f,str(g.pid).encode()); os.close(f)")
    start = time.monotonic()
    try:
        with pytest.raises(UncertainDispatch, match="reader survived"):
            output.managed_run(binding, ["-c", script, interpreter, str(pid_file)],
                               str(tmp_path), tool_timeout_s)
        assert time.monotonic() - start < 10.0
    finally:
        # Kill the recorded grandchild only while it is still the 30 s holder, so a
        # reused PID is never signalled.
        try:
            pid = int(pid_file.read_text())
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
        except (OSError, ValueError):
            pass  # never recorded, or already gone
        else:
            if b"time.sleep(30)" in cmdline:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_elapsed_tool_deadline_refuses_even_after_readers_finish(monkeypatch):
    """F108-F4: a killed tool with closed pipes still missed its deadline."""
    class FakeProcess:
        stdout = io.BytesIO(b"")
        stderr = io.BytesIO(b"")
        returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9

    monkeypatch.setattr(output.subprocess, "Popen", lambda *a, **k: FakeProcess())
    with pytest.raises(UncertainDispatch, match="tool deadline elapsed"):
        output.managed_run(fake_executable_binding(), ["fake"], ".", 0.02)


@pytest.mark.parametrize("case", ["late_spawn", "wait_timeout", "descendant"])
def test_launcher_kills_process_group_on_cleanup(case, tmp_path, monkeypatch):
    """F108-F6: each launcher cleanup route must kill the worker group."""
    f108.initialize_store(str(tmp_path))
    with f108._connect(str(tmp_path)) as connection:
        # One shared fake clock (wall seconds and boot ticks move together).
        clock = [1000.0]
        fake = f108_clock.FakeClock(wall=lambda: clock[0],
                                    tick=lambda: int(clock[0] * 10**9))
        test_time = SimpleNamespace(time=lambda: clock[0],
                                    monotonic=time.monotonic, sleep=lambda _: None)
        monkeypatch.setattr(f108, "time", test_time)
        monkeypatch.setattr(launcher, "time", test_time)
        monkeypatch.setattr(launcher, "CLOCK", fake)
        with f108_clock.seam(fake):
            attempt, _, _ = f108.admit(connection, str(tmp_path), payload(),
                                       f108_clock.make_deadline(fake.sample(), 5.0,
                                                                clock[0] + 5))
        killed = []
        monkeypatch.setattr(launcher, "os", SimpleNamespace(
            name="posix", killpg=lambda pid, signal: killed.append((pid, signal))))
        group_checks = iter([False, True, True]) if case == "descendant" else None
        monkeypatch.setattr(launcher, "_group_empty", lambda pid:
                            next(group_checks) if group_checks is not None else True)
        popen_kwargs = []

        class FakeProcess:
            pid = 12345

            def wait(self, timeout):
                if case == "wait_timeout" and not hasattr(self, "timed_out"):
                    self.timed_out = True
                    raise subprocess.TimeoutExpired("worker", timeout)
                return 0

        def fake_popen(*args, **kwargs):
            popen_kwargs.append(kwargs)
            if case == "late_spawn":
                clock[0] += 6
            return FakeProcess()

        monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
        launcher.launch_one(connection, str(tmp_path), attempt)
        assert killed == [(12345, 9)]
        # F108-F7: every worker must start in its own process group.
        assert popen_kwargs[0]["start_new_session"] is True


def test_terminal_requires_ledger_audit_and_managed_process(tmp_path, monkeypatch):
    """Test reconciliation with a fake process and test-only containment verdict."""
    from core.audit_log import AuditLog
    from core.idempotency import IdempotencyLedger
    from core.mission_runner import step_id_for, step_payload
    rt = FakeRuntime(tmp_path)
    f108.initialize_store(rt.data)
    with f108._connect(rt.data) as connection:
        clock = f108_clock.FakeClock()
        with f108_clock.seam(clock):
            attempt, digest, _ = f108.admit(
                connection, rt.data, payload(),
                f108_clock.make_deadline(clock.sample(), 5.0, time.time()+5))
        request = payload()
        step_id = step_id_for(request["step"], 0)
        route = {"status":"dispatched", "dispatched":True,
                 "step_id":step_id, "correlation_id":"f108-test-correlation"}
        result = {"request_digest":digest, "route":route}
        secret = f108._key_path(rt.data,attempt).read_bytes()
        record = {"attempt_id":attempt,"status":"terminal","result":result,
                  "mac":f108.result_mac(secret,attempt,"terminal",result)}
        connection.execute("UPDATE attempts SET state='go', result_json=? WHERE attempt_id=?",
                           (f108.canonical(record),attempt))
        class FakeProcess:
            pid = 12345
            def __init__(self): self.exited = False
            def poll(self): return 0 if self.exited else None
        proc = FakeProcess()
        monkeypatch.setattr(launcher, "_group_empty", lambda _: True)
        assert not launcher.reconcile_terminal(connection, rt.data, attempt, proc, lambda _: True)
        proc.exited = True
        assert not launcher.reconcile_terminal(connection, rt.data, attempt, proc, lambda _: False)
        assert not launcher.reconcile_terminal(connection, rt.data, attempt, proc, lambda _: True)
        ledger = IdempotencyLedger(str(tmp_path / "jarvis_intent.db"))
        try:
            intent = ledger.begin(request["mission_id"], step_id,
                                  step_payload(request["step"], step_id))
            ledger.complete(intent.intent_key, {"ok":True})
        finally:
            ledger.close()
        assert not launcher.reconcile_terminal(connection, rt.data, attempt, proc, lambda _: True)
        audit = AuditLog(db_path=str(tmp_path / "jarvis_audit.db"))
        try:
            audit.record_intent(route["correlation_id"], actor="test", tool="fake",
                                payload=step_payload(request["step"], step_id))
            audit.record_authorization(route["correlation_id"], "allow", "test")
            audit.record_outcome(route["correlation_id"], result={"ok":True})
        finally:
            audit.close()
        assert launcher.reconcile_terminal(connection, rt.data, attempt, proc, lambda _: True)
        assert connection.execute("SELECT state,containment FROM attempts").fetchone() == (
            "terminal", "verified")
    monkeypatch.setattr(f108, "admit", lambda *a: (attempt,digest,True))
    relayed = f108.supervise(payload(), rt)
    assert relayed["status"] == "dispatched"
    assert relayed["attempt_id"] == attempt


@pytest.mark.parametrize("code", [4, 5, 6, 7, 8])
def test_legacy_codes_pass_real_reconciliation(code, tmp_path, monkeypatch):
    """Worker result must cross the real authenticated launcher handoff."""
    from core.f108_worker import work
    from core import route_entrypoint
    from core.identity import InvalidId
    from core.safety import SystemHalted
    from infrastructure.persistent_guards import ClaimReconciled
    from core.persistent_recovery_authorizer import (
        RecordRecoveryRetryExhausted, RecoveryAuthorizerUnavailable)
    classes = {4: SystemHalted, 5: InvalidId, 6: ClaimReconciled,
               7: RecordRecoveryRetryExhausted, 8: RecoveryAuthorizerUnavailable}
    exc = classes[code].__new__(classes[code])
    Exception.__init__(exc, "injected")

    def raise_legacy(_):
        raise exc

    monkeypatch.setattr(route_entrypoint, "run_one_step", raise_legacy)
    f108.initialize_store(str(tmp_path))
    clock = f108_clock.FakeClock()
    with f108._connect(str(tmp_path)) as connection, f108_clock.seam(clock):
        attempt, digest, _ = f108.admit(
            connection, str(tmp_path), payload(),
            f108_clock.make_deadline(clock.sample(), 5.0, time.time() + 5))
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?", (attempt,))
    before = {name: os.environ.get(name) for name in (
        "JARVIS_F108_WORKER", "JARVIS_F108_ATTEMPT",
        "JARVIS_F108_DATA", "JARVIS_F108_DIGEST")}
    assert work(str(tmp_path), attempt, clock=clock) == 0
    assert {name: os.environ.get(name) for name in before} == before

    class ExitedProcess:
        pid = 12345
        def poll(self): return 0

    monkeypatch.setattr(launcher, "_group_empty", lambda _: True)
    with f108._connect(str(tmp_path)) as connection:
        assert not launcher.reconcile_terminal(
            connection, str(tmp_path), attempt, ExitedProcess(), lambda _: False)
        assert launcher.reconcile_terminal(
            connection, str(tmp_path), attempt, ExitedProcess(), lambda _: True)
        assert connection.execute(
            "SELECT state,containment FROM attempts WHERE attempt_id=?",
            (attempt,)).fetchone() == ("terminal", "verified")
    monkeypatch.setattr(f108, "admit", lambda *args: (attempt, digest, True))
    relayed = f108.supervise(payload(), FakeRuntime(tmp_path))
    assert relayed["status"] == "legacy_exception"
    assert relayed["cli_exit"] == code


def test_direct_cycle_uncertain_stops_before_next_step(monkeypatch):
    from types import SimpleNamespace
    from core import continuous_cycle as cycle
    from core.a5_gate import A5GateVerdict
    from core.eligibility_streak import ELIGIBLE
    monkeypatch.setattr(cycle, "read_handoff", lambda *_: SimpleNamespace(
        mission_id="m", steps=({"action": "first"}, {"action": "second"})))
    monkeypatch.setattr(cycle, "evaluate_cycle", lambda *_: SimpleNamespace(
        verdict=A5GateVerdict.PROCEED, reason="go"))
    monkeypatch.setattr(cycle, "validate_plan_graph", lambda *_: None)
    monkeypatch.setattr(cycle, "peek_eligibility", lambda *_: ELIGIBLE)
    calls = []
    def fake_supervise(payload, rt):
        calls.append(payload["index"])
        return {"status": "uncertain", "attempt_id": "a", "dispatched": "unknown"}
    monkeypatch.setattr(cycle, "supervise", fake_supervise)
    result = cycle._consume_active_handoff(
        None, None, None, "o", "unused", None, None, None, (), None)
    assert result.outcome is cycle.CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK
    assert calls == [0]
    assert result.step_results[0]["attempt_id"] == "a"
