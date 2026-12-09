"""F-115: boot-bound deadline clock for the F-108 parent, launcher and worker.

Hermetic. Every clock here is the TEST-ONLY ``f108_clock.FakeClock`` installed
through its in-process seams (``f108_clock.seam``, ``work(..., clock=)`` and
``f108_launcher.CLOCK``), except the real-adapter tests, which are marked.
No real worker process, service manager or host clock change is used.
Scope: Council COUNCIL-f115-impl-scope-1209-r1 section 4.1 (test names binding).
"""
from __future__ import annotations

import hashlib
import itertools
import math
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import f108_clock as clk
from core import f108_launcher as launcher
from core import f108_supervision as f108
from core import route_entrypoint
from core.f108_errors import UncertainDispatch
from core.f108_worker import work
from core.idempotency import intent_key, payload_hash
from core.mission_runner import step_id_for, step_payload

NS = 10**9
T0 = 50 * NS            # fake boot tick at admission
W0 = 1_000_000_000.0    # fake civil time at admission
DUR_S = 5.0
CAP = W0 + DUR_S        # wall_cap of an admitted test row
PID = 4242
LEGACY_SCHEMA = """CREATE TABLE IF NOT EXISTS attempts (
        intent_key TEXT PRIMARY KEY, attempt_id TEXT UNIQUE NOT NULL,
        request_digest TEXT NOT NULL, request_json BLOB NOT NULL,
        state TEXT NOT NULL, created_wall REAL NOT NULL, deadline_wall REAL NOT NULL,
        result_json BLOB, containment TEXT NOT NULL DEFAULT 'unverified')"""
LEGACY_DIGEST = hashlib.sha256(b"{}").hexdigest()
CLOCK_COLUMNS = ("clock_id", "boot_id", "time_ns", "start_tick",
                 "duration_ticks", "deadline_tick", "wall_cap")


class FakeRuntime:
    def __init__(self, data):
        self.data = str(data)

    def preflight(self):
        return {"go": True}


def request(mission="f115-mission", timeout=5.0):
    return {"mission_id": mission, "index": 0,
            "step": {"step_id": "s1", "action": "fake"},
            "dispatcher": {"timeout_seconds": timeout}}


def fake(**kwargs):
    kwargs.setdefault("tick", T0)
    kwargs.setdefault("wall", W0)
    return clk.FakeClock(**kwargs)


def admit_row(data, clock, mission="f115-mission", state=None, cap=CAP):
    with f108._connect(str(data)) as connection, clk.seam(clock):
        deadline = clk.make_deadline(clock.sample(), DUR_S, cap)
        attempt, digest, fresh = f108.admit(connection, str(data), request(mission), deadline)
        assert fresh
        if state is not None:
            connection.execute("UPDATE attempts SET state=? WHERE attempt_id=?",
                               (state, attempt))
    return attempt, digest, deadline


def state_of(data, attempt):
    with f108._connect(str(data)) as connection:
        return connection.execute("SELECT state FROM attempts WHERE attempt_id=?",
                                  (attempt,)).fetchone()[0]


def row_count(data):
    with f108._connect(str(data)) as connection:
        return connection.execute("SELECT count(*) FROM attempts").fetchone()[0]


def secrets_written(data):
    folder = Path(data) / "f108_secrets"
    return folder.exists() and any(folder.iterdir())


def assert_retry_escalated(data, clock, mission="f115-mission"):
    clock.fail = False
    with clk.seam(clock):
        retry = f108.supervise(request(mission), FakeRuntime(data))
    assert retry["status"] == "escalated"


class Proc:
    """TEST-ONLY stand-in for the launched worker process."""
    pid = PID

    def __init__(self, on_wait=None):
        self.timeouts = []
        self.on_wait = on_wait

    def wait(self, timeout=None):
        self.timeouts.append(timeout)
        if self.on_wait is not None:
            return self.on_wait(self, timeout)
        return 0

    def poll(self):
        return 0


def launcher_harness(monkeypatch, clock, on_popen=None, proc=None, os_name="posix"):
    killed, popens = [], []
    monkeypatch.setattr(launcher, "CLOCK", clock)
    monkeypatch.setattr(launcher, "os", SimpleNamespace(
        name=os_name, killpg=lambda pid, sig: killed.append((pid, sig))))
    monkeypatch.setattr(launcher, "_group_empty", lambda pid: True)
    process = proc if proc is not None else Proc()

    def popen(*args, **kwargs):
        popens.append(args)
        if on_popen is not None:
            on_popen()
        return process

    monkeypatch.setattr(launcher.subprocess, "Popen", popen)
    return killed, popens, process


def launch(data, attempt):
    with f108._connect(str(data)) as connection:
        launcher.launch_one(connection, str(data), attempt)


def effect_marker(monkeypatch, tmp_path):
    marker = tmp_path / "effect"
    monkeypatch.setattr(route_entrypoint, "run_one_step",
                        lambda _: marker.write_text("effect") and {"status": "dispatched"})
    return marker


def fence_env(monkeypatch, data, attempt, digest):
    monkeypatch.setenv("JARVIS_F108_ATTEMPT", attempt)
    monkeypatch.setenv("JARVIS_F108_DATA", str(data))
    monkeypatch.setenv("JARVIS_F108_DIGEST", digest)


def stepped_wall(base, steps):
    """Civil readings after successive steps (each within 0.1 s), then hold."""
    readings, wall = [], base
    for step in steps:
        wall += step
        readings.append(wall)
    sequence = itertools.chain(readings, itertools.repeat(readings[-1]))
    return readings, (lambda: next(sequence))


@pytest.fixture
def store(tmp_path):
    f108.initialize_store(str(tmp_path))
    return tmp_path


# ------------------------------------------------------------------ T1

STEPS = {"back_2s": [-2.0], "back_6_5s": [-6.5], "opposing_6_5_then_6_7": [-6.5, 6.7]}


@pytest.mark.parametrize("steps", list(STEPS), ids=list(STEPS))
@pytest.mark.parametrize("site", ["pre_spawn", "after_spawn", "worker_wait", "fence",
                                  "launcher_wait"])
def test_t1_backward_wall_step_refused_at_every_site(site, steps, store, tmp_path,
                                                     monkeypatch):
    clock = fake()
    attempt, digest, _ = admit_row(store, clock,
                                   state="go" if site in ("worker_wait", "fence") else None)
    marker = effect_marker(monkeypatch, tmp_path)
    past = T0 + 6 * NS          # boot clock past deadline_tick (T0 + 5 s)
    if site == "pre_spawn":
        clock.tick = past
        readings, clock.wall = stepped_wall(W0 + 6, STEPS[steps])
        assert readings[0] < CAP  # the pre-F-115 civil test alone would release
        killed, popens, proc = launcher_harness(monkeypatch, clock)
        launch(store, attempt)
        assert popens == [] and killed == []
    elif site == "after_spawn":
        clock.tick, clock.wall = T0 + NS, W0 + 1

        def blocked_spawn():  # the step happens while Popen blocks
            clock.tick = past
            clock.wall = stepped_wall(W0 + 6, STEPS[steps])[1]

        killed, popens, proc = launcher_harness(monkeypatch, clock, on_popen=blocked_spawn)
        launch(store, attempt)
        assert killed == [(PID, 9)] and proc.timeouts == []
    elif site == "worker_wait":
        clock.tick = past
        clock.wall = stepped_wall(W0 + 6, STEPS[steps])[1]
        assert work(str(store), attempt, clock=clock) == 2
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    elif site == "fence":
        clock.tick = past
        clock.wall = stepped_wall(W0 + 6, STEPS[steps])[1]
        fence_env(monkeypatch, store, attempt, digest)
        with clk.seam(clock), pytest.raises(UncertainDispatch):
            f108.assert_release()
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    else:  # launcher_wait: worker lifetime must use the boot value
        clock.tick, clock.wall = T0 + NS, W0 + 1   # 4 s of boot time left
        readings, stepped = stepped_wall(W0 + 1, STEPS[steps])

        def step_during_spawn():
            clock.wall = stepped

        killed, popens, proc = launcher_harness(monkeypatch, clock,
                                                on_popen=step_during_spawn)
        launch(store, attempt)
        # after-spawn reads readings[0]; the wait reads the next civil reading.
        wall_at_wait = readings[1] if len(readings) > 1 else readings[0]
        assert proc.timeouts[0] == min(4.0, CAP - wall_at_wait)
        assert proc.timeouts[0] <= 4.0
        assert CAP - readings[0] > 4.0  # the civil value alone would be later
    assert not marker.exists()
    assert state_of(store, attempt) == "uncertain"
    assert_retry_escalated(store, clock)


# ------------------------------------------------------------------ T2

def test_t2_forward_wall_step_closes_release(store, monkeypatch, tmp_path):
    clock = fake()
    attempt, digest, deadline = admit_row(store, clock)
    clock.tick, clock.wall = T0 + NS, W0 + 1 + 6.5   # boot open, wall past cap
    with clk.seam(clk.FakeClock()) as probe:
        assert not clk.release_open(deadline.as_row(),
                                    clk.ClockSample(clk.FAKE_ID, "fake-boot-0",
                                                    "fake-ns-0", T0 + NS), W0 + 7.5)
        assert clk.release_open(deadline.as_row(),
                                clk.ClockSample(clk.FAKE_ID, "fake-boot-0",
                                                "fake-ns-0", T0 + NS), W0 + 1)
    killed, popens, _ = launcher_harness(monkeypatch, clock)
    launch(store, attempt)
    assert popens == [] and state_of(store, attempt) == "uncertain"
    second, digest2, _ = admit_row(store, clock, mission="f115-forward-2", state="go")
    marker = effect_marker(monkeypatch, tmp_path)
    assert work(str(store), second, clock=clock) == 2
    fence_env(monkeypatch, store, second, digest2)
    with clk.seam(clock), pytest.raises(UncertainDispatch):
        f108.assert_release()
    assert not marker.exists()


# ------------------------------------------------------------------ T3

class RebootingClock(clk.FakeClock):
    """boot_id changes after ``keep`` samples (a faked reboot)."""

    def __init__(self, keep, **kwargs):
        super().__init__(**kwargs)
        self.keep = keep

    def sample(self):
        if self.samples >= self.keep:
            self.boot_id = "fake-boot-REBOOTED"
        return super().sample()


@pytest.mark.parametrize("site", ["pre_spawn", "after_spawn", "worker_wait", "fence",
                                  "parent_loop"])
def test_t3_reboot_boot_id_change_refused(site, store, tmp_path, monkeypatch):
    marker = effect_marker(monkeypatch, tmp_path)
    if site == "parent_loop":
        monkeypatch.setattr(f108, "ROUTE_OVERHEAD_SECONDS", 0.01)
        monkeypatch.setattr(f108, "CLEANUP_GRACE_SECONDS", 0.01)
        clock = RebootingClock(keep=2, tick=None, wall=None)
        started = time.monotonic()
        with clk.seam(clock):
            result = f108.supervise(request(timeout=3.0), FakeRuntime(store))
        assert time.monotonic() - started < 1.5
        assert result["status"] == "uncertain"
        assert result["reason"] == "route deadline elapsed"
        with f108._connect(str(store)) as connection:
            assert connection.execute("SELECT state FROM attempts").fetchone() == ("uncertain",)
        return
    clock = fake()
    clock.tick, clock.wall = T0 + NS, W0 + 1   # in window on both clocks
    attempt, digest, _ = admit_row(store, clock,
                                   state="go" if site in ("worker_wait", "fence") else None)
    if site == "pre_spawn":
        clock.boot_id = "fake-boot-REBOOTED"
        killed, popens, _ = launcher_harness(monkeypatch, clock)
        launch(store, attempt)
        assert popens == []
    elif site == "after_spawn":
        killed, popens, proc = launcher_harness(
            monkeypatch, clock, on_popen=lambda: setattr(clock, "boot_id", "fake-boot-R"))
        launch(store, attempt)
        assert killed == [(PID, 9)] and proc.timeouts == []
    elif site == "worker_wait":
        clock.boot_id = "fake-boot-REBOOTED"
        assert work(str(store), attempt, clock=clock) == 2
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    else:
        clock.boot_id = "fake-boot-REBOOTED"
        fence_env(monkeypatch, store, attempt, digest)
        with clk.seam(clock), pytest.raises(UncertainDispatch):
            f108.assert_release()
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    assert not marker.exists()
    assert state_of(store, attempt) == "uncertain"


def test_t3_launcher_restart_old_boot_rows_end_uncertain(store, monkeypatch):
    old = fake()
    attempts = {}
    for state in ("requested", "launching", "go"):
        attempt, _, _ = admit_row(store, old, mission=f"f115-restart-{state}",
                                  state=None if state == "requested" else state)
        attempts[state] = attempt
    new_boot = fake(boot_id="fake-boot-AFTER-REBOOT")
    new_boot.tick, new_boot.wall = T0 + NS, W0 + 1   # in window except for the boot
    killed, popens, _ = launcher_harness(monkeypatch, new_boot)
    with f108._connect(str(store)) as connection:
        # serve(): restart reconciliation, then every requested row.
        launcher.reconcile_restart(connection)
        for (attempt,) in connection.execute(
                "SELECT attempt_id FROM attempts WHERE state='requested' "
                "ORDER BY created_wall").fetchall():
            launcher.launch_one(connection, str(store), attempt)
    assert popens == [] and killed == []
    for state, attempt in attempts.items():
        assert state_of(store, attempt) == "uncertain", state


# ------------------------------------------------------------------ T4

@pytest.mark.parametrize("site", ["predicate", "pre_spawn", "fence"])
def test_t4_time_namespace_mismatch_refused(site, store, monkeypatch):
    clock = fake()
    attempt, digest, deadline = admit_row(store, clock, state="go" if site == "fence" else None)
    clock.tick, clock.wall = T0 + NS, W0 + 1
    clock.time_ns = "fake-ns-OTHER"
    if site == "predicate":
        with clk.seam(clock):
            assert not clk.release_open(deadline.as_row(), clock.sample(), W0 + 1)
        clock.time_ns = "fake-ns-0"
        with clk.seam(clock):
            assert clk.release_open(deadline.as_row(), clock.sample(), W0 + 1)
        return
    if site == "pre_spawn":
        killed, popens, _ = launcher_harness(monkeypatch, clock)
        launch(store, attempt)
        assert popens == []
        assert state_of(store, attempt) == "uncertain"
    else:
        fence_env(monkeypatch, store, attempt, digest)
        with clk.seam(clock), pytest.raises(UncertainDispatch):
            f108.assert_release()


BOOT_ID = "0123abcd-4567-89ab-cdef-0123456789ab"


def test_t4_missing_ns_time_raises_clock_unavailable(monkeypatch):
    monkeypatch.setattr(clk, "_boottime_ns", lambda: 123 * NS)
    monkeypatch.setattr(clk, "_read_boot_id", lambda: BOOT_ID + "\n")

    def missing():
        raise FileNotFoundError(clk.TIME_NS_PATH)

    monkeypatch.setattr(clk, "_read_time_ns", missing)
    with pytest.raises(clk.ClockUnavailable):
        clk._linux_sample()
    # Control: the same adapter succeeds once the namespace link is readable.
    monkeypatch.setattr(clk, "_read_time_ns", lambda: "time:[4026531834]")
    good = clk._linux_sample()
    assert good == clk.ClockSample(clk.LINUX_ID, BOOT_ID, "time:[4026531834]", 123 * NS)
    # Malformed values are also unavailable, never a fallback.
    for name, value in (("_read_boot_id", BOOT_ID.upper() + "\n"),
                        ("_read_boot_id", BOOT_ID + "\n\n"),
                        ("_read_time_ns", "mnt:[1]"),
                        ("_boottime_ns", -1)):
        with monkeypatch.context() as patch:
            patch.setattr(clk, name, lambda value=value: value)
            with pytest.raises(clk.ClockUnavailable):
                clk._linux_sample()


# ----------------------------------------------------------------- T4w

@pytest.mark.parametrize("variant", ["real_nt_adapter", "emulated_nt_sample"])
def test_t4w_windows_sentinel_row_ends_uncertain_without_popen(variant, store, monkeypatch):
    if variant == "real_nt_adapter":
        if os.name != "nt":
            pytest.skip("real GetTickCount64 adapter exists only on Windows")
        with f108._connect(str(store)) as connection:
            deadline = clk.make_deadline(clk.sample(), DUR_S, time.time() + DUR_S)
            assert deadline.boot_id == clk.NT_BOOT_SENTINEL
            attempt, _, _ = f108.admit(connection, str(store), request(), deadline)
        monkeypatch.setattr(launcher, "CLOCK", None)
        popens = []
        monkeypatch.setattr(launcher.subprocess, "Popen",
                            lambda *a, **k: popens.append(a) or pytest.fail("Popen on nt"))
        launch(store, attempt)
        assert popens == []
        assert state_of(store, attempt) == "uncertain"
        retry = f108.supervise(request(), FakeRuntime(store))
        assert retry["status"] == "escalated"
        return
    # Any OS: an nt-shaped sample, and the launcher's os.name patched to "nt"
    # (module attribute only; the interpreter's os.name is untouched).
    clock = fake(clock_id=clk.NT_ID, boot_id=clk.NT_BOOT_SENTINEL, time_ns=clk.NT_TIME_NS,
                 tick=5_000_000)
    attempt, _, _ = admit_row(store, clock)
    clock.tick, clock.wall = 5_001_000, W0 + 1   # in window on both clocks
    killed, popens, _ = launcher_harness(monkeypatch, clock, os_name="nt")
    launch(store, attempt)
    assert popens == [] and killed == []
    assert state_of(store, attempt) == "uncertain"   # not not_dispatched
    assert_retry_escalated(store, clock)


# ------------------------------------------------------------------ T5

@pytest.mark.parametrize("site", ["parent_start", "parent_start_before_f109", "parent_loop",
                                  "launcher_pre_spawn", "launcher_after_spawn",
                                  "launcher_wait", "worker_wait", "fence"])
def test_t5_clock_unavailable_at_every_site(site, store, tmp_path, monkeypatch):
    refused = {"status": "refused", "dispatched": False,
               "reason": "deadline clock unavailable"}
    if site == "parent_start":
        with clk.seam(fake(fail=True)):
            assert f108.supervise(request(), FakeRuntime(store)) == refused
        assert row_count(store) == 0 and not secrets_written(store)
        return
    if site == "parent_start_before_f109":
        from core.bootstrap import Runtime
        constructed = []

        def spy_runtime():
            constructed.append(1)
            return Runtime()

        monkeypatch.setattr("core.bootstrap.Runtime", spy_runtime)
        monkeypatch.setenv("JARVIS_AUDIT_DB", " ")
        # Control: with a working clock the F-109 blank-audit refusal applies.
        with clk.seam(fake()):
            control = f108.supervise(request())
        assert control["dispatched"] is False
        assert control["preflight"]["code"] == "AUDIT_DB_BLANK"
        assert constructed == [1]
        constructed.clear()
        # Both apply: the clock refusal wins and Runtime() is never built.
        with clk.seam(fake(fail=True)):
            assert f108.supervise(request()) == refused
        assert constructed == []
        return
    if site == "parent_loop":
        monkeypatch.setattr(f108, "ROUTE_OVERHEAD_SECONDS", 0.01)
        monkeypatch.setattr(f108, "CLEANUP_GRACE_SECONDS", 0.01)
        clock = clk.FakeClock(fail=lambda index: index >= 1)
        started = time.monotonic()
        with clk.seam(clock):
            result = f108.supervise(request(timeout=3.0), FakeRuntime(store))
        assert time.monotonic() - started < 1.5
        assert result["status"] == "uncertain"
        assert result["reason"] == "route deadline elapsed"
        with f108._connect(str(store)) as connection:
            assert connection.execute("SELECT state FROM attempts").fetchone() == ("uncertain",)
        return
    clock = fake()
    attempt, digest, _ = admit_row(store, clock,
                                   state="go" if site in ("worker_wait", "fence") else None)
    clock.tick, clock.wall = T0 + NS, W0 + 1
    marker = effect_marker(monkeypatch, tmp_path)
    if site == "launcher_pre_spawn":
        clock.fail = True
        killed, popens, _ = launcher_harness(monkeypatch, clock)
        launch(store, attempt)
        assert popens == []
    elif site == "launcher_after_spawn":
        killed, popens, proc = launcher_harness(
            monkeypatch, clock, on_popen=lambda: setattr(clock, "fail", True))
        launch(store, attempt)
        assert killed == [(PID, 9)] and proc.timeouts == []
    elif site == "launcher_wait":
        def fail_from_wait():
            first_after_spawn = clock.samples
            clock.fail = lambda index: index >= first_after_spawn + 1

        def wait(proc, timeout):
            if len(proc.timeouts) == 1:
                raise subprocess.TimeoutExpired("worker", timeout)
            return 0

        killed, popens, proc = launcher_harness(monkeypatch, clock, on_popen=fail_from_wait,
                                                proc=Proc(on_wait=wait))
        launch(store, attempt)
        assert proc.timeouts[0] == 0.0   # clock error: zero wait, kill path runs
        assert (PID, 9) in killed
    elif site == "worker_wait":
        clock.fail = True
        assert work(str(store), attempt, clock=clock) == 2
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    else:
        clock.fail = True
        fence_env(monkeypatch, store, attempt, digest)
        with clk.seam(clock), pytest.raises(UncertainDispatch):
            f108.assert_release()
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    assert not marker.exists()
    assert state_of(store, attempt) == "uncertain"


# ------------------------------------------------------------------ T6

def sample_at(tick, clock_id=clk.FAKE_ID, boot="fake-boot-0", ns="fake-ns-0"):
    return clk.ClockSample(clock_id, boot, ns, tick)


def good_row(start=T0, duration=5 * NS, deadline=None, cap=CAP, clock_id=clk.FAKE_ID,
             boot="fake-boot-0", ns="fake-ns-0"):
    return (clock_id, boot, ns, start, duration,
            start + duration if deadline is None else deadline, cap)


def test_t6_tick_below_start_and_decrease_latches():
    row = good_row()
    with clk.seam(clk.FakeClock()):
        assert not clk.release_open(row, sample_at(T0 - 1), W0)          # R6
    with clk.seam(clk.FakeClock()):
        assert clk.release_open(row, sample_at(T0 + 2 * NS), W0 + 1)
        assert not clk.release_open(row, sample_at(T0 + NS), W0 + 1)      # decrease
        assert not clk.release_open(row, sample_at(T0 + 3 * NS), W0 + 1)  # latched
        assert not clk.release_open(row, sample_at(T0 + 2 * NS), W0 + 1)
    # The parent loop's boot test shares the same latch.
    deadline = clk.DeadlineTuple(*row)
    clock = clk.FakeClock(tick=T0 + 2 * NS)
    with clk.seam(clock):
        assert clk.parent_boot_open(deadline)
        clock.tick = T0 + NS
        assert not clk.parent_boot_open(deadline)
        clock.tick = T0 + 3 * NS
        assert not clk.parent_boot_open(deadline)


# ------------------------------------------------------------------ T7

INT64 = clk.INT64_MAX
MALFORMED = {
    "start_null": (good_row(start=None, deadline=T0 + 5 * NS), T0 + NS),
    "duration_null": (good_row(duration=None, deadline=T0 + 5 * NS), T0 + NS),
    "deadline_null": (good_row(deadline=None)[:5] + (None, CAP), T0 + NS),
    "wall_cap_null": (good_row(cap=None), T0 + NS),
    "clock_id_null": (good_row(clock_id=None), T0 + NS),
    "boot_null": (good_row(boot=None), T0 + NS),
    "ns_null": (good_row(ns=None), T0 + NS),
    "start_real": (good_row(start=float(T0), deadline=T0 + 5 * NS), T0 + NS),
    "duration_real": (good_row(duration=float(5 * NS), deadline=T0 + 5 * NS), T0 + NS),
    "deadline_real": (good_row(deadline=float(T0 + 5 * NS)), T0 + NS),
    "start_text": (good_row(start=str(T0), deadline=T0 + 5 * NS), T0 + NS),
    "start_true": (good_row(start=True, duration=5 * NS, deadline=1 + 5 * NS), 2),
    "duration_true": (good_row(start=T0, duration=True, deadline=T0 + 1), T0),
    "wall_cap_int": (good_row(cap=int(CAP)), T0 + NS),
    "start_negative": (good_row(start=-1, duration=5 * NS, deadline=5 * NS - 1), 0),
    "zero_duration": (good_row(duration=0, deadline=T0), T0),
    "wrong_sum": (good_row(deadline=T0 + 5 * NS + 1), T0 + NS),
    "int64_overflow": (good_row(start=INT64 - 5, duration=10, deadline=INT64 + 5), INT64 - 1),
    "over_max_duration": (good_row(duration=clk.MAX_DURATION_TICKS[clk.FAKE_ID] + 1), T0 + NS),
    "unknown_clock_id": (good_row(clock_id="other-clock-v1"), T0 + NS),
    "nt_sentinel": (good_row(clock_id=clk.NT_ID, boot=clk.NT_BOOT_SENTINEL,
                             ns=clk.NT_TIME_NS, duration=5000, start=1000), 2000),
    "wall_cap_inf": (good_row(cap=math.inf), T0 + NS),
    "wall_cap_nan": (good_row(cap=math.nan), T0 + NS),
    "tick_bool": (good_row(), True),
    "tick_real": (good_row(), float(T0 + NS)),
}


@pytest.mark.parametrize("case", list(MALFORMED) + [
    "baseline_open", "fake_row_without_seam", "exception_is_closed",
    "admit_refuses_before_secret", "tuple_rewritten_during_spawn"])
def test_t7_malformed_fields_refused(case, store, monkeypatch):
    if case == "baseline_open":
        with clk.seam(clk.FakeClock()):
            assert clk.release_open(good_row(), sample_at(T0 + NS), W0 + 1) is True
        return
    if case == "fake_row_without_seam":
        assert clk._seam.get() is None
        assert not clk.release_open(good_row(), sample_at(T0 + NS), W0 + 1)
        assert not clk.open_now(good_row())
        return
    if case == "exception_is_closed":
        with clk.seam(clk.FakeClock()):
            assert clk.release_open(("short",), sample_at(T0 + NS), W0 + 1) is False
            assert clk.release_open(good_row(), None, W0 + 1) is False
            assert clk.release_open(None, sample_at(T0 + NS), W0 + 1) is False
        return
    if case == "admit_refuses_before_secret":
        bad = clk.DeadlineTuple(clk.FAKE_ID, "fake-boot-0", "fake-ns-0",
                                T0, 5 * NS, T0 + 5 * NS + 1, CAP)
        with f108._connect(str(store)) as connection, clk.seam(clk.FakeClock()):
            with pytest.raises(clk.InvalidDeadline):
                f108.admit(connection, str(store), request(), bad)
            with pytest.raises(clk.InvalidDeadline):
                f108.admit(connection, str(store), request(), CAP)  # a bare wall float
        assert row_count(store) == 0 and not secrets_written(store)
        return
    if case == "tuple_rewritten_during_spawn":
        clock = fake()
        attempt, _, _ = admit_row(store, clock)
        clock.tick, clock.wall = T0 + NS, W0 + 1

        def rewrite():   # still open, but no longer the pre-spawn tuple
            with sqlite3.connect(str(store / f108.DB_NAME)) as other:
                other.execute("UPDATE attempts SET wall_cap=wall_cap+1 WHERE attempt_id=?",
                              (attempt,))

        killed, popens, proc = launcher_harness(monkeypatch, clock, on_popen=rewrite)
        launch(store, attempt)
        assert killed == [(PID, 9)] and proc.timeouts == []
        assert state_of(store, attempt) == "uncertain"
        return
    row, tick = MALFORMED[case]
    now = clk.ClockSample(row[0] if isinstance(row[0], str) else clk.FAKE_ID,
                          row[1] if isinstance(row[1], str) else "fake-boot-0",
                          row[2] if isinstance(row[2], str) else "fake-ns-0", tick)
    with clk.seam(clk.FakeClock()):
        assert clk.release_open(row, now, W0 + 1) is False


# ------------------------------------------------------------------ T8

def test_t8_deadline_boundaries():
    row = good_row()
    deadline_tick = row[5]
    with clk.seam(clk.FakeClock()):
        assert clk.release_open(row, sample_at(deadline_tick - 1), W0 + 1)
        assert not clk.release_open(row, sample_at(deadline_tick), W0 + 1)
        assert not clk.release_open(row, sample_at(deadline_tick + 1), W0 + 1)
    with clk.seam(clk.FakeClock()):
        assert clk.release_open(row, sample_at(T0), CAP - 1e-6)
        assert not clk.release_open(row, sample_at(T0), CAP)          # R9 equality closed
    deadline = clk.DeadlineTuple(*row)
    clock = clk.FakeClock(tick=deadline_tick - 1)
    with clk.seam(clock):
        assert clk.parent_boot_open(deadline)
        clock.tick = deadline_tick
        assert not clk.parent_boot_open(deadline)


# ------------------------------------------------------------------ T9

def test_t9_tick_conversion_floors_and_zero_refused(store, monkeypatch):
    assert clk.duration_ticks(clk.LINUX_ID, 1.0) == NS
    assert clk.duration_ticks(clk.LINUX_ID, 2.7e-9) == 2       # round/ceil give 3
    assert clk.duration_ticks(clk.NT_ID, 1.9999) == 1999        # round/ceil give 2000
    assert clk.duration_ticks(clk.NT_ID, 35.0) == 35000
    nt = clk.ClockSample(clk.NT_ID, clk.NT_BOOT_SENTINEL, clk.NT_TIME_NS, 10)
    linux = clk.ClockSample(clk.LINUX_ID, BOOT_ID, "time:[1]", 10)
    for start, seconds in ((nt, 0.0004), (linux, 0.4e-9), (nt, 0.0), (linux, -1.0)):
        with pytest.raises(clk.InvalidDeadline):
            clk.make_deadline(start, seconds, CAP)
    assert clk.make_deadline(nt, 0.001, CAP).duration_ticks == 1
    # Upper bound and INT64 headroom.
    assert clk.make_deadline(linux, 86435.0, CAP).duration_ticks == 86435 * NS
    with pytest.raises(clk.InvalidDeadline):
        clk.make_deadline(linux, 86436.0, CAP)
    with pytest.raises(clk.InvalidDeadline):
        clk.make_deadline(clk.ClockSample(clk.LINUX_ID, BOOT_ID, "time:[1]", INT64 - 5),
                          1.0, CAP)
    with pytest.raises(clk.InvalidDeadline):
        clk.make_deadline(linux, 1.0, math.inf)
    # The fake clock id is accepted only while the seam is set.
    with pytest.raises(clk.InvalidDeadline):
        clk.make_deadline(sample_at(T0), 1.0, CAP)
    # Launcher wait: integer floor to the microsecond, never rounded up.
    clock = clk.FakeClock(tick=T0 + 5 * NS - 1_999_999, wall=W0)
    with clk.seam(clock):
        assert clk.wait_seconds(good_row()) == 0.001999
    # Admission: a duration that floors to 0 ticks is refused, no row, no secret.
    monkeypatch.setattr(f108, "ROUTE_OVERHEAD_SECONDS", 0.0)
    monkeypatch.setattr(f108, "CLEANUP_GRACE_SECONDS", 0.0)
    with clk.seam(clk.FakeClock()):
        result = f108.supervise(request(timeout=1e-10), FakeRuntime(store))
    assert result == {"status": "refused", "dispatched": False,
                      "reason": "F-115 admission refused: InvalidDeadline"}
    assert row_count(store) == 0 and not secrets_written(store)


# ----------------------------------------------------------------- T10

def legacy_store(data, extra_column=False):
    connection = sqlite3.connect(str(Path(data) / f108.DB_NAME), isolation_level=None)
    schema = LEGACY_SCHEMA
    if extra_column:
        schema = schema[:-1] + ", extra TEXT)"
    connection.execute(schema)
    keys = {}
    for state in ("requested", "launching", "go", "terminal", "not_dispatched", "uncertain"):
        payload = request(f"legacy-{state}")
        step_id = step_id_for(payload["step"], 0)
        key = intent_key(payload["mission_id"], step_id,
                         payload_hash(step_payload(payload["step"], step_id)))
        keys[state] = key
        connection.execute(
            "INSERT INTO attempts (intent_key,attempt_id,request_digest,request_json,state,"
            "created_wall,deadline_wall) VALUES (?,?,?,?,?,?,?)",
            (key, f"legacy-{state}", LEGACY_DIGEST, b"{}", state, W0, W0 + 5))
    connection.close()
    return keys


def schema_snapshot(data):
    with sqlite3.connect(str(Path(data) / f108.DB_NAME)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = tuple(r[1] for r in connection.execute("PRAGMA table_info(attempts)"))
        rows = connection.execute(
            "SELECT attempt_id,state,deadline_wall FROM attempts ORDER BY attempt_id").fetchall()
    return version, columns, rows


class FailingConnection:
    """Wrap a real connection; raise when a statement containing ``needle`` runs."""

    def __init__(self, inner, needle):
        self._inner, self._needle = inner, needle

    def execute(self, sql, *args):
        if self._needle in sql:
            raise sqlite3.OperationalError("injected migration failure")
        return self._inner.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._inner, name)


@pytest.mark.parametrize("case", ["migrate", "rerun_refused", "wrong_schema_refused",
                                  "fail_at_update", "fail_at_user_version",
                                  "unmigrated_store_refused"])
def test_t10_migration(case, tmp_path, monkeypatch):
    data = tmp_path
    if case == "wrong_schema_refused":
        f108.initialize_store(str(data))          # fresh v2: version 2
        before = schema_snapshot(data)
        with pytest.raises(f108.StoreVersionError):
            f108.migrate_store_v2(str(data))
        assert schema_snapshot(data) == before
        other = tmp_path / "extra"
        other.mkdir()
        legacy_store(other, extra_column=True)    # v0 with an extra column
        before = schema_snapshot(other)
        with pytest.raises(f108.StoreVersionError):
            f108.migrate_store_v2(str(other))
        assert schema_snapshot(other) == before
        return
    legacy_store(data)
    before = schema_snapshot(data)
    assert before[0] == 0 and before[1] == f108.LEGACY_COLUMNS
    if case == "unmigrated_store_refused":
        with clk.seam(clk.FakeClock()):
            result = f108.supervise(request("f115-new-mission"), FakeRuntime(data))
        assert result == {"status": "refused", "dispatched": False,
                          "reason": "F-115 admission refused: StoreVersionError"}
        assert schema_snapshot(data) == before
        assert not (data / "f108_secrets").exists()
        return
    if case in ("fail_at_update", "fail_at_user_version"):
        needle = ("UPDATE attempts SET state='uncertain'" if case == "fail_at_update"
                  else "PRAGMA user_version=2")
        real_connect = f108._connect
        monkeypatch.setattr(f108, "_connect",
                            lambda d: FailingConnection(real_connect(d), needle))
        with pytest.raises(sqlite3.OperationalError):
            f108.migrate_store_v2(str(data))
        monkeypatch.setattr(f108, "_connect", real_connect)
        after = schema_snapshot(data)
        assert after == before                      # version 0, no new column, no update
        return
    f108.migrate_store_v2(str(data))
    version, columns, rows = schema_snapshot(data)
    assert version == 2
    assert columns == f108.LEGACY_COLUMNS + CLOCK_COLUMNS
    states = {attempt: state for attempt, state, _ in rows}
    assert states == {"legacy-requested": "uncertain", "legacy-launching": "uncertain",
                      "legacy-go": "uncertain", "legacy-terminal": "terminal",
                      "legacy-not_dispatched": "not_dispatched",
                      "legacy-uncertain": "uncertain"}
    assert all(wall == W0 + 5 for _, _, wall in rows)   # evidence kept
    with sqlite3.connect(str(data / f108.DB_NAME)) as connection:
        assert connection.execute(
            "SELECT count(*) FROM attempts WHERE clock_id IS NOT NULL OR boot_id IS NOT NULL "
            "OR time_ns IS NOT NULL OR start_tick IS NOT NULL OR duration_ticks IS NOT NULL "
            "OR deadline_tick IS NOT NULL OR wall_cap IS NOT NULL").fetchone() == (0,)
    if case == "rerun_refused":
        snapshot = schema_snapshot(data)
        with pytest.raises(f108.StoreVersionError):
            f108.migrate_store_v2(str(data))
        assert schema_snapshot(data) == snapshot
        return
    # Every check refuses a legacy row (NULL clock fields fail R1).
    clock = clk.FakeClock()
    with sqlite3.connect(str(data / f108.DB_NAME)) as connection:
        null_row = connection.execute(
            "SELECT clock_id,boot_id,time_ns,start_tick,duration_ticks,deadline_tick,wall_cap "
            "FROM attempts WHERE attempt_id='legacy-go'").fetchone()
        connection.execute("UPDATE attempts SET state='requested' "
                           "WHERE attempt_id='legacy-requested'")
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id='legacy-go'")
    with clk.seam(clock):
        assert not clk.release_open(null_row, clock.sample(), time.time())
    killed, popens, _ = launcher_harness(monkeypatch, clock)
    launch(data, "legacy-requested")
    assert popens == [] and state_of(data, "legacy-requested") == "uncertain"
    marker = effect_marker(monkeypatch, tmp_path)
    assert work(str(data), "legacy-go", clock=clock) == 2
    fence_env(monkeypatch, data, "legacy-go", LEGACY_DIGEST)
    with clk.seam(clock), pytest.raises(UncertainDispatch):
        f108.assert_release()
    assert not marker.exists()
    assert_retry_escalated(data, clock, mission="legacy-requested")


# ----------------------------------------------------------------- T11

def test_t11_aec1c87_expressions_refuse_v2_row(store):
    clock = fake()
    attempt, _, deadline = admit_row(store, clock)
    with f108._connect(str(store)) as connection:
        (deadline_wall,) = connection.execute(
            "SELECT deadline_wall FROM attempts WHERE attempt_id=?", (attempt,)).fetchone()
    assert deadline_wall == 0.0 and type(deadline_wall) is float
    now = time.time()
    assert now >= deadline_wall                         # launcher :130 and :153 refuse
    assert not now < deadline_wall                      # worker :56 loop never entered
    assert now >= deadline_wall                         # fence supervision :182 refuses
    assert max(0.0, deadline_wall - now) == 0.0         # launcher :162 wait is zero
    assert deadline.wall_cap == CAP                     # the real cap lives in wall_cap


# ----------------------------------------------------------------- T12

def test_t12_new_open_implies_old_open_grid():
    row = good_row()
    old_cap = row[6]   # the aec1c87 deadline_wall: the same :220/:227 expression
    walls = [W0 - 10 + 0.5 * i for i in range(41)]
    ticks = [T0 - NS + (NS // 4) * j for j in range(33)]
    opened = closed_by_new_only = 0
    for wall in walls:
        for tick in ticks:
            with clk.seam(clk.FakeClock(tick=tick, wall=wall)):
                new_open = clk.release_open(row, sample_at(tick), wall)
                new_wait = clk.wait_seconds(row)
            old_open = wall < old_cap
            old_wait = max(0.0, old_cap - wall)
            assert (not new_open) or old_open, (wall, tick)
            assert new_wait <= old_wait, (wall, tick)
            opened += new_open
            closed_by_new_only += old_open and not new_open
    assert opened > 0 and closed_by_new_only > 0   # the property is not vacuous


# ----------------------------------------------------------------- T13

@pytest.mark.parametrize("refused_by", ["worker", "fence"])
def test_t13_late_go_refused_by_worker_or_fence(refused_by, store, tmp_path, monkeypatch):
    marker = effect_marker(monkeypatch, tmp_path)
    clock = fake()
    attempt, digest, _ = admit_row(store, clock)
    clock.tick, clock.wall = T0 + NS, W0 + 1
    results = []
    if refused_by == "worker":
        def run_worker_late(proc, timeout):
            if not results:
                # The durable go committed at an open sample; the boot clock
                # crosses deadline_tick before the worker's own check.
                clock.tick = T0 + 5 * NS
                results.append(work(str(store), attempt, clock=clock))
            return 0

        killed, popens, proc = launcher_harness(monkeypatch, clock,
                                                proc=Proc(on_wait=run_worker_late))
        launch(store, attempt)
        assert results == [2]
    else:
        with f108._connect(str(store)) as connection:
            connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?", (attempt,))
        # open for the worker's wait check, past the deadline at the fence.
        ticks = itertools.chain((T0 + NS,), itertools.repeat(T0 + 5 * NS))
        clock.tick = lambda: next(ticks)
        assert work(str(store), attempt, clock=clock) == 0
        with f108._connect(str(store)) as connection:
            (raw,) = connection.execute("SELECT result_json FROM attempts").fetchone()
        record = f108.verify_result(f108._key_path(str(store), attempt).read_bytes(),
                                    raw, attempt, digest)
        assert record["status"] == "uncertain"
        assert record["result"]["reason"] == "F-108 release fence closed"
        with f108._connect(str(store)) as connection:
            launcher.reconcile_restart(connection)
    assert not marker.exists()
    assert state_of(store, attempt) == "uncertain"


# ------------------------------------------------------- real Linux clock

@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="CLOCK_BOOTTIME, boot_id and /proc/self/ns/time are Linux-only")
def test_linux_adapter_reads_real_clock():
    assert clk._seam.get() is None
    first = clk.sample()
    second = clk.sample()
    assert first.clock_id == clk.LINUX_ID
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                        first.boot_id)
    assert re.fullmatch(r"time:\[[0-9]+\]", first.time_ns)
    assert type(first.tick) is int and 0 < first.tick <= clk.INT64_MAX
    assert (second.clock_id, second.boot_id, second.time_ns) == (
        first.clock_id, first.boot_id, first.time_ns)
    assert second.tick >= first.tick
    assert first.boot_id == Path(clk.BOOT_ID_PATH).read_text(encoding="ascii").strip()
    assert first.time_ns == os.readlink(clk.TIME_NS_PATH)
