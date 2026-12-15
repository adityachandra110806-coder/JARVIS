"""Hermetic F-108 crash, restart and admission checks."""
from __future__ import annotations

import os
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

from core import f108_clock
from core import f108_launcher as launcher
from core import f108_supervision as f108
from core.idempotency import IdempotencyLedger, ResumeAction
from core.mission_runner import step_id_for, step_payload

ROOT = Path(__file__).resolve().parents[1]
TEST_WALL = 1_000_000_000.0
# Child processes rebuild the same TEST-ONLY fake clock: the default fake tick
# is time.monotonic_ns(), which is system-wide on Linux and Windows.
CHILD_CLOCK = "from core.f108_clock import FakeClock; "


class FakeRuntime:
    def __init__(self, data): self.data = str(data)
    def preflight(self): return {"go": True}


def request():
    return {"mission_id":"m", "index":0, "step":{"step_id":"s1","action":"fake"},
            "dispatcher":{"timeout_seconds":0.01}}


def child(script, *args):
    extra = os.environ.get("PYTHONPATH")   # keep the caller's (CQ-11 proof), as d9d8215 does
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + ([extra] if extra else [])))
    return subprocess.run([sys.executable,"-c",script,*map(str,args)],
                          cwd=ROOT,env=env,timeout=5,capture_output=True)


def admitted(rt, wall_cap=None, real_clock=False):
    """Admit with a TEST-ONLY fake clock (or the real adapter if real_clock)."""
    cap = time.time()+5 if wall_cap is None else wall_cap
    fake = None if real_clock else f108_clock.FakeClock()
    with f108._connect(rt.data) as connection, f108_clock.seam(fake):
        attempt, _, fresh = f108.admit(
            connection,rt.data,request(),
            f108_clock.make_deadline(f108_clock.sample(),5.0,cap))
        assert fresh
        return attempt


def assert_blocked(rt, attempt):
    repeat = f108.supervise(request(),rt)
    assert repeat["status"] == "escalated" and repeat["attempt_id"] == attempt
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT count(*) FROM attempts").fetchone() == (1,)


def test_worker_crash_before_claim_blocks_retry(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    attempt = admitted(rt)
    with f108._connect(rt.data) as connection:
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?",(attempt,))
    script = ("import os,sys; from core import f108_supervision as f; "
              "f.assert_release=lambda:os._exit(23); " + CHILD_CLOCK +
              "from core.f108_worker import work; work(sys.argv[1],sys.argv[2],clock=FakeClock())")
    assert child(script,rt.data,attempt).returncode == 23
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT result_json FROM attempts").fetchone() == (None,)
    ledger = IdempotencyLedger(str(tmp_path / "jarvis_intent.db"))
    try:
        step_id = step_id_for(request()["step"], 0)
        step = step_payload(request()["step"], step_id)
        assert ledger.lookup(request()["mission_id"], step_id, step) is None
        assert ledger.resume_action(request()["mission_id"], step_id, step) is ResumeAction.RUN
    finally:
        ledger.close()
    assert_blocked(rt,attempt)


def test_parent_crash_restart_and_fenced_cancellation(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    script = ("import json,os,sys,time; from core import f108_supervision as f; "
              "from core import f108_clock as k; ck=k.FakeClock(); s=k.seam(ck); s.__enter__(); "
              "c=f._connect(sys.argv[1]); a,_,_=f.admit(c,sys.argv[1],json.loads(sys.argv[2]),"
              "k.make_deadline(ck.sample(),5.0,time.time()+5)); "
              "c.execute(\"UPDATE attempts SET state='launching' WHERE attempt_id=?\",(a,)); "
              "os._exit(24)")
    assert child(script,rt.data,f108.canonical(request()).decode()).returncode == 24
    with f108._connect(rt.data) as connection:
        (attempt,) = connection.execute("SELECT attempt_id FROM attempts").fetchone()
        assert connection.execute("SELECT state FROM attempts").fetchone() == ("launching",)
    restart = ("import sys; from core import f108_launcher as l; "
               "from core import f108_supervision as f; "
               "c=f._connect(sys.argv[1]); l.reconcile_restart(c); "
               "l.launch_one(c,sys.argv[1],sys.argv[2]); c.close()")
    assert child(restart,rt.data,attempt).returncode == 0
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT state,result_json FROM attempts").fetchone() == (
            "uncertain", None)
        assert not launcher._transition(connection,attempt,"launching","go")
    assert_blocked(rt,attempt)


def test_post_side_effect_crash_is_uncertain(tmp_path):
    # F-116 observed test, rewritten for the F-115 clock (r1a section 7): the
    # fake clock's wall is the only civil time the worker may read; the patched
    # time.time (60 s later) would close release if it were read instead.
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    attempt = admitted(rt, TEST_WALL + 5)
    with f108._connect(rt.data) as connection:
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?",(attempt,))
    marker = tmp_path / "effect"
    script = ("import os,sys,time; from core import route_entrypoint as r; "
               "r.run_one_step=lambda _: (open(sys.argv[3],'w').write('effect'),os._exit(25)); "
              "from core.f108_worker import work; " + CHILD_CLOCK +
              "time.time=lambda:float(sys.argv[4])+60; "
              "raise SystemExit(work(sys.argv[1],sys.argv[2],clock=FakeClock(wall=float(sys.argv[4]))))")
    assert child(script,rt.data,attempt,marker,TEST_WALL).returncode == 25
    assert marker.read_text() == "effect"
    with f108._connect(rt.data) as connection:
        launcher.reconcile_restart(connection)
        assert connection.execute("SELECT state,result_json FROM attempts").fetchone() == ("uncertain",None)
    assert_blocked(rt,attempt)


def test_expired_release_deadline_blocks_worker_effect(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    attempt = admitted(rt, TEST_WALL - 1)
    with f108._connect(rt.data) as connection:
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?",(attempt,))
    marker = tmp_path / "effect"
    script = ("import os,sys; from core import route_entrypoint as r; "
              "r.run_one_step=lambda _: (open(sys.argv[3],'w').write('effect'),os._exit(25)); "
              "from core.f108_worker import work; " + CHILD_CLOCK +
              "raise SystemExit(work(sys.argv[1],sys.argv[2],clock=FakeClock(wall=float(sys.argv[4]))))")
    assert child(script,rt.data,attempt,marker,TEST_WALL).returncode == 2
    assert not marker.exists()
    with f108._connect(rt.data) as connection:
        assert connection.execute("SELECT state,result_json FROM attempts").fetchone() == ("go",None)
        launcher.reconcile_restart(connection)
        assert connection.execute("SELECT state,result_json FROM attempts").fetchone() == ("uncertain",None)
    assert_blocked(rt,attempt)


def test_deadline_crossed_at_release_fence_has_no_effect(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    attempt = admitted(rt, TEST_WALL + 5)
    with f108._connect(rt.data) as connection:
        connection.execute("UPDATE attempts SET state='go' WHERE attempt_id=?",(attempt,))
    marker = tmp_path / "effect"
    script = ("import os,sys; from core import route_entrypoint as r; "
              "r.run_one_step=lambda _: (open(sys.argv[3],'w').write('effect'),os._exit(25)); "
              "from core.f108_worker import work; " + CHILD_CLOCK +
              "import itertools; walls=itertools.chain((float(sys.argv[4]),),"
              "itertools.repeat(float(sys.argv[4])+6)); "
              "raise SystemExit(work(sys.argv[1],sys.argv[2],clock=FakeClock(wall=lambda:next(walls))))")
    assert child(script,rt.data,attempt,marker,TEST_WALL).returncode == 0
    assert not marker.exists()
    with f108._connect(rt.data) as connection:
        state, raw = connection.execute("SELECT state,result_json FROM attempts").fetchone()
        assert state == "go" and json.loads(raw)["status"] == "uncertain"
        launcher.reconcile_restart(connection)
        assert connection.execute("SELECT state FROM attempts").fetchone() == ("uncertain",)
    assert_blocked(rt,attempt)


def test_corrupt_store_fails_closed(tmp_path):
    rt = FakeRuntime(tmp_path)
    (tmp_path / f108.DB_NAME).write_bytes(b"corrupt sqlite")
    result = f108.supervise(request(),rt)
    assert result["status"] == "uncertain" and result["dispatched"] == "unknown"


def test_pre_release_cancel_prevents_real_worker_dispatch(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    # The real worker process reads the real clock, so admit with it too
    # (on Windows the unbound boot sentinel refuses release at once: rc 2).
    attempt = admitted(rt, real_clock=True)
    with f108._connect(rt.data) as connection:
        connection.execute("UPDATE attempts SET state='launching' WHERE attempt_id=?",(attempt,))
    extra = os.environ.get("PYTHONPATH")   # keep the caller's (CQ-11 proof), as d9d8215 does
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + ([extra] if extra else [])))
    proc = subprocess.Popen([sys.executable,"-m","core.f108_worker",rt.data,attempt],
                            cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        with f108._connect(rt.data) as connection:
            assert launcher.cancel_unreleased(connection,attempt)
            assert not launcher._transition(connection,attempt,"launching","go")
        assert proc.wait(timeout=5) == 2
    finally:
        if proc.poll() is None:
            proc.kill(); proc.wait(timeout=2)
    assert_blocked(rt,attempt)


def test_concurrent_identical_admission_has_one_winner(tmp_path):
    rt = FakeRuntime(tmp_path); f108.initialize_store(rt.data)
    barrier = threading.Barrier(2); outcomes = []; errors = []
    def contender():
        try:
            clock = f108_clock.FakeClock()
            with f108._connect(rt.data) as connection, f108_clock.seam(clock):
                deadline = f108_clock.make_deadline(clock.sample(),5.0,time.time()+5)
                barrier.wait(timeout=2)
                outcomes.append(f108.admit(connection,rt.data,request(),deadline))
        except BaseException as exc: errors.append(exc)
    threads = [threading.Thread(target=contender) for _ in range(2)]
    for thread in threads: thread.start()
    for thread in threads: thread.join(timeout=3)
    assert not errors and all(not thread.is_alive() for thread in threads)
    assert sorted(fresh for _,_,fresh in outcomes) == [False,True]
    assert outcomes[0][0] == outcomes[1][0]
