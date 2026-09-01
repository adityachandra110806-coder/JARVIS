"""
Tests for core/eligibility_streak.py -- the narrow A5 UNKNOWN-streak
consumer built on the existing, unmodified core/campaign_state.py.

Methodology mirrors tests/test_campaign_state.py and
tests/test_campaign_registration.py: real sqlite files on disk (never
mocked), real subprocess hard-kills (tests/_eligibility_streak_worker.py,
os._exit, real returncode==137) for restart proof, real threads/real
separate CampaignStateStore connections for concurrency, per the same
methodology tests/test_a1_objective_selection.py already established.

These tests prove the narrow persistence mechanism only. They do not
exercise, and this module does not implement, A5 event observation,
planning, execution, recovery orchestration, or continuation/stop
decisions -- see core/eligibility_streak.py's module docstring.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from core.campaign_state import CampaignStateStore
from core.eligibility_streak import (
    ELIGIBLE,
    INELIGIBLE,
    UNKNOWN,
    current_streak,
    record_eligibility_result,
    resource_key_for,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKER = REPO_ROOT / "tests" / "_eligibility_streak_worker.py"


def _spawn(cs_db, objective_id, results_csv, crash_after_index=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [sys.executable, str(WORKER), str(cs_db), objective_id, results_csv]
    if crash_after_index is not None:
        argv.append(str(crash_after_index))
    return subprocess.Popen(
        argv, cwd=str(REPO_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


# --------------------------------------------------------------- sequences

def test_sequence_a_three_consecutive_unknown(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 1
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 2
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 3
    assert current_streak(cs, "O1") == 3


def test_sequence_b_unknown_unknown_eligible_unknown(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O1", ELIGIBLE)
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 1


def test_sequence_c_unknown_unknown_ineligible(tmp_path):
    """The consumer preserves the contract's reset rule (A5_CONTRACT.md
    Section 11: streak resets to zero on Ineligible, same as Eligible)
    but does not decide, and this test does not exercise, whether the
    A5 loop invents a further cycle -- that is orchestration's concern,
    not this module's, so no fourth call is made here."""
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O1", UNKNOWN)
    assert record_eligibility_result(cs, "O1", INELIGIBLE) == 0
    assert current_streak(cs, "O1") == 0


def test_sequence_d_unknown_eligible_unknown_unknown(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O1", ELIGIBLE)
    record_eligibility_result(cs, "O1", UNKNOWN)
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 2


def test_sequence_e_eligible_unknown_unknown(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", ELIGIBLE)
    record_eligibility_result(cs, "O1", UNKNOWN)
    assert record_eligibility_result(cs, "O1", UNKNOWN) == 2


def test_sequence_f_unknown_unknown_eligible(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O1", UNKNOWN)
    assert record_eligibility_result(cs, "O1", ELIGIBLE) == 0


def test_rejects_unrecognized_eligibility_result(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    with pytest.raises(ValueError):
        record_eligibility_result(cs, "O1", "maybe")


def test_current_streak_before_any_result_is_zero(tmp_path):
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    assert current_streak(cs, "O1") == 0


# --------------------------------------------------- no in-memory cache

def test_fresh_store_instance_reconstructs_without_any_shared_object(tmp_path):
    """A second, independently constructed CampaignStateStore -- no
    shared attribute, no module-level cache -- must read the same
    durable value the first instance wrote."""
    db_path = str(tmp_path / "cs.db")
    writer = CampaignStateStore(db_path)
    record_eligibility_result(writer, "O1", UNKNOWN)
    record_eligibility_result(writer, "O1", UNKNOWN)
    writer.close()

    reader = CampaignStateStore(db_path)  # genuinely fresh instance
    assert current_streak(reader, "O1") == 2


# ------------------------------------------------------- CAS retry proof

def test_stale_cas_failure_discards_computation_and_rereads(tmp_path):
    """Deterministically forces the exact race the design gate requires
    be tested: A reads generation G/streak 1; before A's own transition
    lands, a concurrent writer commits generation G+1/streak 2 for the
    same objective. A's stale-generation transition must fail, and A's
    retry must re-read (observing streak 2, not its own stale streak 1)
    and compute streak 3 -- never blindly re-submit its original,
    now-stale computed value of 2."""
    db_path = str(tmp_path / "cs.db")
    cs = CampaignStateStore(db_path)
    record_eligibility_result(cs, "O1", UNKNOWN)  # durable streak = 1

    injected = {"done": False}

    class InjectingStore(CampaignStateStore):
        def transition(self, resource_key, expected_generation, required_current_state, new_state, new_payload):
            if not injected["done"]:
                injected["done"] = True
                # A second, real, independent writer lands here first --
                # simulating a genuinely concurrent recorder, not a mock.
                concurrent_writer = CampaignStateStore(db_path)
                concurrent_row = concurrent_writer.read(resource_key)
                won = concurrent_writer.transition(
                    resource_key, concurrent_row.generation, required_current_state,
                    new_state, {"streak": 2, "last_result": UNKNOWN},
                )
                assert won is not None, "concurrent injection itself must succeed"
                concurrent_writer.close()
            return super().transition(
                resource_key, expected_generation, required_current_state, new_state, new_payload,
            )

    hooked = InjectingStore(db_path)
    result_streak = record_eligibility_result(hooked, "O1", UNKNOWN)

    assert injected["done"] is True
    # If the retry had reused its stale computation (1 -> 2) instead of
    # re-reading fresh state (2 -> 3), this would incorrectly read 2.
    assert result_streak == 3
    assert current_streak(hooked, "O1") == 3


# ------------------------------------------------------------ concurrency

def test_concurrent_writers_no_lost_updates_no_duplicate_generations(tmp_path):
    """Real threads, real separate CampaignStateStore connections against
    one shared db file. Exactly one winner per generation; every thread's
    CAS retry loop must converge; no update is lost, none is double-
    applied."""
    db_path = str(tmp_path / "cs.db")
    n_threads = 6
    results: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(n_threads, timeout=15)

    # Pre-create the schema/row via a setup connection before spawning any
    # thread -- mirrors tests/test_campaign_state.py's own proven pattern
    # (test_same_generation_concurrent_race_exactly_one_winner), avoiding
    # a schema-creation race across N brand-new concurrent connections.
    setup = CampaignStateStore(db_path)
    setup.close()

    def worker():
        store = CampaignStateStore(db_path)
        barrier.wait()
        streak = record_eligibility_result(store, "O1", UNKNOWN)
        with lock:
            results.append(streak)
        store.close()

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert sorted(results) == list(range(1, n_threads + 1)), results
    reader = CampaignStateStore(db_path)
    assert current_streak(reader, "O1") == n_threads


# -------------------------------------------------- restart / crash proof

def test_restart_reconstructs_streak_after_hard_kill(tmp_path):
    """Boundary D/E: a real subprocess records three UNKNOWN results and
    is hard-killed (os._exit, real process kill) immediately after the
    third transition commits. A fresh process (this test process, a
    brand new CampaignStateStore, zero shared memory with the worker)
    must reconstruct the streak exclusively from durable state."""
    cs_db = tmp_path / "cs.db"
    proc = _spawn(cs_db, "O1", "unknown,unknown,unknown", crash_after_index=2)
    stdout, stderr = proc.communicate(timeout=15)
    assert proc.returncode == 137, (stdout, stderr)  # real hard kill, not a caught exception
    assert "RECORDED 2 unknown 3" in stdout, stdout

    fresh = CampaignStateStore(str(cs_db))  # genuinely fresh process AND fresh instance
    assert current_streak(fresh, "O1") == 3


def test_restart_after_partial_crash_does_not_fabricate_uncommitted_work(tmp_path):
    """Boundary B/D/F/G together: the worker is killed after its SECOND
    transition commits, before the third is even attempted. Durable
    state must show 2, never 3 (uncommitted work must not appear), and a
    fresh continuation from a brand-new process/instance must correctly
    resume counting from 2, not restart from zero and not double-count."""
    cs_db = tmp_path / "cs.db"
    proc = _spawn(cs_db, "O1", "unknown,unknown,unknown", crash_after_index=1)
    stdout, stderr = proc.communicate(timeout=15)
    assert proc.returncode == 137, (stdout, stderr)
    assert "RECORDED 1 unknown 2" in stdout, stdout
    assert "RECORDED 2" not in stdout, stdout  # third result never committed

    fresh = CampaignStateStore(str(cs_db))
    assert current_streak(fresh, "O1") == 2

    # Restart continues the loop: the next cycle's own UNKNOWN result.
    assert record_eligibility_result(fresh, "O1", UNKNOWN) == 3


def test_uncrashed_worker_run_matches_in_process_result(tmp_path):
    """Boundary A/C/E sanity check: a normal (non-crashing) subprocess
    run produces exactly the same durable result an in-process call
    would -- durable state is authoritative regardless of which process
    wrote it."""
    cs_db = tmp_path / "cs.db"
    proc = _spawn(cs_db, "O1", "unknown,unknown,eligible,unknown")
    stdout, stderr = proc.communicate(timeout=15)
    assert proc.returncode == 0, (stdout, stderr)
    assert "DONE" in stdout, stdout

    fresh = CampaignStateStore(str(cs_db))
    assert current_streak(fresh, "O1") == 1  # matches Sequence B


def test_resource_key_is_scoped_per_objective(tmp_path):
    assert resource_key_for("O1") == "a5-eligibility-streak:O1"
    cs = CampaignStateStore(str(tmp_path / "cs.db"))
    record_eligibility_result(cs, "O1", UNKNOWN)
    record_eligibility_result(cs, "O2", UNKNOWN)
    record_eligibility_result(cs, "O2", UNKNOWN)
    assert current_streak(cs, "O1") == 1
    assert current_streak(cs, "O2") == 2
