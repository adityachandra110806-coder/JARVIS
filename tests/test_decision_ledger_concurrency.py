"""F-014 bounded concurrency evidence, not a universal concurrency guarantee.

15 x 8 thread cold opens; 5 x 4 independent process cold opens. Runtime
Python/SQLite versions are printed with the trial counts for evidence runs.
Existing test_a0_persistent_state.py owns all hard-kill/restart coverage.
"""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import Future

import pytest

from core import decision_ledger as module
from core.decision_ledger import DecisionLedger, DecisionState

ROOT = Path(__file__).resolve().parents[1]


def run_threads(*jobs):
    """Propagate every worker/cleanup exception and fail on unfinished workers."""
    futures = [Future() for _ in jobs]

    def run(job, future):
        try:
            future.set_result(job())
        except BaseException as exc:
            future.set_exception(exc)

    threads = [threading.Thread(target=run, args=(job, future), daemon=True)
               for job, future in zip(jobs, futures)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=240)
        assert not thread.is_alive(), "worker exceeded join timeout"
    return [future.result() for future in futures]


def test_repeated_thread_cold_opens(tmp_path):
    print(f"Python {sys.version}; SQLite {sqlite3.sqlite_version}; 15 trials x 8 threads")
    for trial in range(15):
        path = tmp_path / f"cold-{trial}.db"
        barrier = threading.Barrier(8, timeout=30)

        def open_ledger():
            barrier.wait()
            ledger = DecisionLedger(str(path))
            try:
                assert ledger.reconstruct() == []
            finally:
                ledger.close()

        run_threads(*([open_ledger] * 8))


def test_shared_instance_operations_are_durable(tmp_path):
    path = tmp_path / "shared.db"
    ledger = DecisionLedger(str(path))
    constructing_connection = ledger.conn

    def worker():
        try:
            assert ledger.conn is not constructing_connection
            record = ledger.propose("shared", {"value": 1})
            assert record.state is DecisionState.PENDING
            assert ledger.commit(record.decision_key) is True
            found = ledger.lookup("shared", {"value": 1})
            assert found.state is DecisionState.COMMITTED
            assert ledger.lookup_by_key(record.decision_key) == found
            assert ledger.reconstruct() == [found]
            return found
        finally:
            ledger.close()

    try:
        [expected] = run_threads(worker)
    finally:
        ledger.close()
    verifier = DecisionLedger(str(path))
    try:
        assert verifier.reconstruct() == [expected]
    finally:
        verifier.close()


# Each fresh interpreter signals readiness over a pipe, then waits for the
# parent's release byte before constructing its own ledger. No inherited ledger.
PROCESS_WORKER = r'''
import sys
from core.decision_ledger import DecisionLedger
print("READY", flush=True)
assert sys.stdin.readline() == "GO\n"
ledger = DecisionLedger(sys.argv[1])
try:
    assert ledger.reconstruct() == []
finally:
    ledger.close()
'''


def test_synchronized_process_cold_opens(tmp_path):
    print(f"Python {sys.version}; SQLite {sqlite3.sqlite_version}; 5 trials x 4 processes")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    for trial in range(5):
        processes = []
        try:
            for _ in range(4):
                processes.append(subprocess.Popen(
                    [sys.executable, "-c", PROCESS_WORKER, str(tmp_path / f"process-{trial}.db")],
                    cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True))
            # Readers have bounded joins too: a child stuck before READY fails.
            ready = run_threads(*(lambda p=p: p.stdout.readline() for p in processes))
            assert ready == ["READY\n"] * 4
            for process in processes:
                process.stdin.write("GO\n")
                process.stdin.flush()
            for process in processes:
                stdout, stderr = process.communicate(timeout=240)
                assert process.returncode == 0, (process.returncode, stdout, stderr)
                assert not stderr, stderr
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=10)
                for stream in (process.stdin, process.stdout, process.stderr):
                    stream.close()


def test_concurrent_same_key_propose_commit(tmp_path):
    ledger = DecisionLedger(str(tmp_path / "same-key.db"))
    start = threading.Barrier(8, timeout=30)
    commit = threading.Barrier(8, timeout=30)

    def worker():
        try:
            start.wait()
            record = ledger.propose("same", {"x": 1})
            commit.wait()
            return record.decision_key, ledger.commit(record.decision_key)
        finally:
            ledger.close()

    try:
        results = run_threads(*([worker] * 8))
        assert len({key for key, _ in results}) == 1
        assert [won for _, won in results].count(True) == 1
        assert [won for _, won in results].count(False) == 7
        verifier = DecisionLedger(ledger.db_path)
        try:
            rows = verifier.reconstruct()
            assert len(rows) == 1
            assert rows[0].decision_key == results[0][0]
            assert rows[0].state is DecisionState.COMMITTED
        finally:
            verifier.close()
    finally:
        ledger.close()


@pytest.mark.parametrize("stage", ["connect", "pragma", "schema"])
@pytest.mark.parametrize("mode", ["transient", "exhausted", "nonlock", "other"])
@pytest.mark.parametrize("lazy", [False, True])
def test_initialization_failures(monkeypatch, tmp_path, stage, mode, lazy):
    ledger = DecisionLedger(str(tmp_path / "inject.db")) if lazy else None
    attempts, connections, sleeps = [], [], []
    errors = [sqlite3.OperationalError(f"DATABASE {'BUSY' if i % 2 else 'LOCKED'} {i}")
              for i in range(6)]
    if mode == "nonlock":
        errors = [sqlite3.OperationalError("near CREATE: syntax error")]
    elif mode == "other":
        errors = [ValueError("locked but not a SQLite OperationalError")]
    failures = 2 if mode == "transient" else len(errors)

    def fail(where, attempt):
        if stage == where and attempt < failures:
            raise errors[attempt]

    class Connection:
        def __init__(self, attempt):
            self.attempt = attempt
            self.closed = 0
            self.calls = []

        def execute(self, sql):
            assert sql == "PRAGMA journal_mode=WAL"
            self.calls.append("pragma")
            fail("pragma", self.attempt)

        def executescript(self, sql):
            assert sql == module.SCHEMA
            self.calls.append("schema")
            fail("schema", self.attempt)

        def close(self):
            self.closed += 1

    def connect(path, **kwargs):
        assert path == str(tmp_path / "inject.db")
        assert kwargs == {"isolation_level": None, "timeout": 30.0}
        assert all(c.closed == 1 for c in connections)
        if ledger is not None:
            assert getattr(ledger._local, "conn", None) is None
        attempt = len(attempts)
        attempts.append(attempt)
        fail("connect", attempt)
        connection = Connection(attempt)
        connections.append(connection)
        return connection

    monkeypatch.setattr(module.sqlite3, "connect", connect)
    monkeypatch.setattr(module.time, "sleep", sleeps.append)
    monkeypatch.setattr(module.random, "random", lambda: 0.75)

    def exercise():
        nonlocal ledger
        try:
            if mode == "transient":
                if ledger is None:
                    ledger = DecisionLedger(str(tmp_path / "inject.db"))
                connection = ledger.conn
                assert connection is connections[-1]
                assert connections[-1].calls == ["pragma", "schema"]
                assert connections[-1].closed == 0
            else:
                with pytest.raises(type(errors[-1])) as caught:
                    if ledger is None:
                        DecisionLedger(str(tmp_path / "inject.db"))
                    else:
                        ledger.conn
                assert caught.value is errors[-1]
                if ledger is not None:
                    assert getattr(ledger._local, "conn", None) is None
        finally:
            if ledger is not None:
                ledger.close()

    try:
        if lazy:
            run_threads(exercise)
        else:
            exercise()
        expected_attempts = 3 if mode == "transient" else (6 if mode == "exhausted" else 1)
        assert len(attempts) == expected_attempts
        expected_sleeps = 2 if mode == "transient" else (5 if mode == "exhausted" else 0)
        assert sleeps == pytest.approx([0.05 * 2**i + 0.015 for i in range(expected_sleeps)])
        assert all(c.closed == 1 for c in connections)
        expected_connections = expected_attempts
        if stage == "connect":
            expected_connections = 1 if mode == "transient" else 0
        assert len(connections) == expected_connections
    finally:
        if ledger is not None:
            ledger.close()


def test_per_thread_close_isolation_and_reopen(tmp_path, monkeypatch):
    ledger = DecisionLedger(str(tmp_path / "close.db"))
    barrier = threading.Barrier(2, timeout=30)
    closed = threading.Event()

    def closer():
        try:
            old = ledger.conn
            ledger.propose("closer", {})
            barrier.wait()
            ledger.close()
            assert getattr(ledger._local, "conn", None) is None
            with pytest.raises(sqlite3.ProgrammingError):
                old.execute("SELECT 1")
            closed.set()
            ledger.propose("reopened", {})
            assert ledger.conn is not old
        finally:
            ledger.close()

    def survivor():
        try:
            old = ledger.conn
            barrier.wait()
            assert closed.wait(timeout=30)
            assert ledger.conn is old
            assert old.execute("SELECT 1").fetchone() == (1,)
            ledger.propose("survivor", {})
        finally:
            ledger.close()

    try:
        run_threads(closer, survivor)
        assert len(ledger.reconstruct()) == 3
        def unused_close():
            ledger.close()
            assert getattr(ledger._local, "conn", None) is None
        def unexpected_open(*args, **kwargs):
            pytest.fail("close() must not open a connection")
        monkeypatch.setattr(module.sqlite3, "connect", unexpected_open)
        run_threads(unused_close)
    finally:
        ledger.close()


def test_relative_path_survives_chdir(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    ledger = DecisionLedger("relative.db")
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)

    def worker():
        try:
            ledger.propose("same-file", {})
        finally:
            ledger.close()

    try:
        run_threads(worker)
        assert ledger.db_path == str(tmp_path / "relative.db")
        assert ledger.lookup("same-file", {}) is not None
        assert not (other / "relative.db").exists()
    finally:
        ledger.close()


def test_memory_rejects_other_threads_and_reopens_empty():
    ledger = DecisionLedger(":memory:")
    try:
        assert ledger.db_path == ":memory:"
        ledger.propose("memory", {})
        def worker():
            try:
                with pytest.raises(RuntimeError, match="constructing thread"):
                    ledger.propose("other", {})
                assert getattr(ledger._local, "conn", None) is None
            finally:
                ledger.close()
        run_threads(worker)
        assert len(ledger.reconstruct()) == 1
        with pytest.raises(AttributeError):
            ledger.conn = None
        ledger.close()
        ledger.close()
        assert ledger.reconstruct() == []
    finally:
        ledger.close()
