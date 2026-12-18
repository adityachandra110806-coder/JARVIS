"""Real-primitive tests for `infrastructure/persistent_guards.py`
(`PersistentRecoveryGuard`, `ClaimReconciled`, `reconcile_service`) --
the implementation of `campaigns/A4-recovery-admission-persistence/
G0-design-v8.md`, authorized by Council Decision
`JARVIS-A5-CAMPAIGN-CR-003-DEC-1`.

Real SQLite (tmp_path-backed `CampaignStateStore`/`RecoveryReservationStore`),
real `threading` for every concurrency claim -- no mocking, no hand-waved
timing. Mirrors the independent review's own methodology
(`G1-review-v7.md`, `G1-review-v8.md`) as a committed regression suite for
the actual shipped code, not merely the design document's pseudocode.

`infrastructure/guards.py` and `core/campaign_state.py` are used here,
never modified.
"""

from __future__ import annotations

import threading

import pytest

from core.campaign_state import CampaignStateStore
from infrastructure.guards import GuardPolicy, ProbeOutcome, RecoveryReservationStore
from infrastructure.persistent_guards import (
    SWEEP_FUTURE_TOLERANCE_SECONDS,
    SWEEP_STALENESS_BOUND_SECONDS,
    ClaimReconciled,
    PersistentRecoveryGuard,
    ReconciliationSweepStale,
    _scan_claim_rows,
    reconcile_service,
    write_heartbeat,
)

# Test-owned clock (F-116 candidate A; Council B48-3, scope widened by B49-1
# to every begin_attempt() admission in this file). Every heartbeat write,
# guard clock, lease claim and reconciliation 'now' in this file reads one
# fixed synthetic wall time instead of live fixed_clock(), so a host wall-clock
# step between the fixture's heartbeat write and a later begin_attempt()
# cannot make the fixture's own heartbeat look future-dated or stale. The
# product heartbeat gate is unchanged; its exact boundaries are exercised by
# the CP-09 boundary tests at the end of this file.
FIXED_NOW = 1_800_000_000.0


def fixed_clock() -> float:
    return FIXED_NOW


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def paths(tmp_path):
    """A fresh heartbeat is written up front, matching real production
    topology where core/reconciliation_sweep.py runs before any guard
    is ever constructed -- begin_attempt()'s new hard gate (see
    tests/test_reconciliation_scheduler.py for its own dedicated tests)
    would otherwise refuse every admission in this file, which is about
    the already-reviewed begin_attempt()/end_attempt() logic, not the
    heartbeat mechanism itself."""
    cs_path = str(tmp_path / "campaign_state.db")
    write_heartbeat(CampaignStateStore(cs_path), fixed_clock())
    return {
        "cs": cs_path,
        "res": str(tmp_path / "reservation.db"),
    }


def make_guard(paths, service="svc", clock=fixed_clock, policy=None):
    g = PersistentRecoveryGuard(
        service=service,
        policy=policy or GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        clock=clock,
        reservation_db_path=paths["res"],
        campaign_state_db_path=paths["cs"],
    )
    return g


def admit(g: PersistentRecoveryGuard) -> None:
    """Push a guard past its debounce/cooldown gates so begin_attempt()
    is the only remaining question."""
    g.observe(ProbeOutcome.UNHEALTHY)


# --------------------------------------------------------- basic admission

def test_begin_end_attempt_success_roundtrip(paths):
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()
    assert g._locked is True
    assert g._claim_id is not None
    g.end_attempt(recovered=True)
    assert g._locked is False
    assert g._claim_id is None
    assert g.consecutive_failed_recoveries == 0

    rows = _scan_claim_rows(paths["cs"], g.service)
    assert len(rows) == 1
    assert rows[0].state == "terminal"
    assert rows[0].payload["outcome"] == "succeeded"


def test_begin_end_attempt_failure_increments_counter(paths):
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()
    g.end_attempt(recovered=False)
    assert g.consecutive_failed_recoveries == 1
    rows = _scan_claim_rows(paths["cs"], g.service)
    assert rows[0].payload["outcome"] == "failed"


def test_no_campaign_state_falls_back_to_base_guard(paths):
    g = PersistentRecoveryGuard(
        service="svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=paths["res"],
    )
    admit(g)
    g.begin_attempt()
    assert g._claim_id is None  # base-class path taken, no claim row created
    g.end_attempt(recovered=True)
    assert g._locked is False


# ------------------------------------------------- G-MARKER-SLOT-CLOBBER-1 shape

def test_simultaneous_begin_attempt_real_threads_no_clobber(paths):
    """The defect that killed v6: two genuinely simultaneous callers for
    the same service must never share or overwrite a claim row.

    Each guard's SQLite connections must be opened in the same thread
    that later calls begin_attempt() (sqlite3 connections are
    same-thread-only), so construction cannot be hoisted out of the
    worker and done once in the main thread ahead of time. That means a
    transient failure during construction/admit() in any one worker
    must not be allowed to silently strand the other 11 at the barrier
    forever -- guard with a bounded wait() and an explicit abort() on
    setup failure, and fail loud (assert) rather than hang or pass
    vacuously if that ever happens.

    Pre-warm the schema (construct the stores once, in the main thread,
    before any worker starts) -- matching real production topology,
    where a service's CampaignStateStore/RecoveryReservationStore files
    and schema already exist (created once, early, at bootstrap) before
    any concurrent admission race ever occurs. Twelve fresh guards all
    performing FIRST-TIME `CREATE TABLE`/`PRAGMA journal_mode=WAL`
    schema creation simultaneously against a not-yet-existing file is
    not a scenario real deployments hit, and was observed to trigger
    real `sqlite3.OperationalError('database is locked')` failures
    under that specific (unrealistic) contention pattern -- a pre-
    existing SQLite/Windows schema-creation robustness question in the
    frozen `CampaignStateStore`/`RecoveryReservationStore` classes
    themselves (out of scope to fix here; not a defect this leg's
    design or review introduced), not exercised by this test."""
    n = 12
    CampaignStateStore(paths["cs"])
    RecoveryReservationStore(paths["res"])
    results = [None] * n
    barrier = threading.Barrier(n)

    def worker(i):
        try:
            g = make_guard(paths)
            admit(g)
        except Exception as exc:
            results[i] = ("setup_failed", repr(exc))
            barrier.abort()  # never let a setup failure hang the other 11
            return
        try:
            barrier.wait(timeout=15)
        except threading.BrokenBarrierError:
            results[i] = ("barrier_broken", None)
            return
        try:
            g.begin_attempt()
            results[i] = ("admitted", g._claim_id)
        except Exception as exc:  # RecoveryInFlight or ClaimReconciled
            results[i] = ("refused", type(exc).__name__)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    still_alive = [t for t in threads if t.is_alive()]
    assert not still_alive, f"{len(still_alive)} worker thread(s) still alive after join timeout"
    failures = [r for r in results if r is not None and r[0] in ("setup_failed", "barrier_broken")]
    assert not failures, f"setup/barrier failure(s) during the race: {failures}"

    admitted = [r for r in results if r[0] == "admitted"]
    assert len(admitted) == 1, f"exactly one caller must win admission, got {admitted}"

    rows = _scan_claim_rows(paths["cs"], "svc")
    claim_ids = {r.payload["claim_id"] for r in rows}
    assert len(claim_ids) == n, "every caller must get its own, uncollided claim row"
    admitted_states = [r.state for r in rows if r.payload["claim_id"] == admitted[0][1]]
    assert admitted_states == ["admitted"]
    refused_terminal = [r for r in rows if r.payload["claim_id"] != admitted[0][1]]
    assert all(r.state == "terminal" and r.payload["outcome"] == "refused" for r in refused_terminal)


# --------------------------------------------------------- crash boundaries

def test_crash_before_phase0_nothing_persisted(paths):
    CampaignStateStore(paths["cs"])  # initialize schema, matching real preconditions
    rows = _scan_claim_rows(paths["cs"], "svc")
    assert rows == []


@pytest.mark.parametrize(
    ("service", "neighbors"),
    [
        ("svc", ["svc-extra"]),
        (r"svc_%\unit", [r"svcX%\unit", r"svc_many\unit", "svc_%unit"]),
    ],
)
def test_claim_scan_selects_only_exact_service_prefix(paths, service, neighbors):
    cs = CampaignStateStore(paths["cs"])
    for name in [service, service.upper(), *neighbors]:
        cs.create(f"recovery_claim:{name}:claim", "pending", {"service": name})
    cs.close()

    for name in (service, service.upper()):
        rows = _scan_claim_rows(paths["cs"], name)
        assert [row.resource_key for row in rows] == [f"recovery_claim:{name}:claim"]


def test_claim_scan_ignores_wrong_case_payload_before_decoding(paths):
    cs = CampaignStateStore(paths["cs"])
    cs.create("recovery_claim:svc:claim", "pending", {"service": "svc"})
    cs.conn.execute(
        "UPDATE resource_state SET state_payload = ? WHERE resource_key = ?",
        ("invalid JSON", "recovery_claim:svc:claim"),
    )
    cs.close()

    assert _scan_claim_rows(paths["cs"], "SVC") == []


def test_crash_between_phase0_and_phase1_reconciled_as_abandoned(paths):
    cs = CampaignStateStore(paths["cs"])
    claim_id = "deadbeef"
    resource_key = f"recovery_claim:svc:{claim_id}"
    now = fixed_clock() - 1000
    cs.create(resource_key, "pending",
              {"service": "svc", "claim_id": claim_id, "claimed_at": now, "outcome": None})
    # No reservation claim() call ever happened -- simulates a crash
    # strictly between Phase 0 and Phase 1.
    res = RecoveryReservationStore(paths["res"])
    reconcile_service(cs, res, paths["cs"], paths["res"], "svc", fixed_clock(), grace_seconds=1.0)
    row = cs.read(resource_key)
    assert row.state == "terminal"
    assert row.payload["outcome"] == "abandoned_before_admission"
    assert not res.active("svc", fixed_clock())


def test_crash_after_phase2_lease_actively_released(paths):
    """Between Phase 2 confirmation and end_attempt() -- the lease must
    be actively released by reconciliation, not merely left to expire."""
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()
    claim_id = g._claim_id
    # Simulate a crash: never call end_attempt(). Backdate claimed_at so
    # reconciliation treats it as past grace without a real sleep.
    cs = CampaignStateStore(paths["cs"])
    row = cs.read(g._claim_resource_key)
    cs.transition(g._claim_resource_key, row.generation, row.state, row.state,
                  {**row.payload, "claimed_at": fixed_clock() - 1000})

    res = RecoveryReservationStore(paths["res"])
    assert res.active("svc", fixed_clock())  # lease genuinely held before reconciliation
    reconcile_service(cs, res, paths["cs"], paths["res"], "svc", fixed_clock(), grace_seconds=1.0)

    final = cs.read(g._claim_resource_key)
    assert final.state == "terminal"
    assert final.payload["outcome"] == "reconciled_crashed"
    assert not res.active("svc", fixed_clock()), "lease must be actively released, not left to expire"

    fresh = make_guard(paths)
    admit(fresh)
    fresh.begin_attempt()  # a new caller must be admitted -- no permanent lockout


def test_crash_between_phase1_and_phase2_lease_actively_released(paths):
    """Between Phase 1 (the reservation lease is claimed) and Phase 2
    (the claim row is confirmed 'admitted') -- the row is still
    'pending' when the crash happens, distinct from the after-Phase-2
    case above where it is already 'admitted'. reconcile_service() must
    treat both identically once lease_owner == claim_id: actively
    release the lease and terminate the row as reconciled_crashed."""
    cs = CampaignStateStore(paths["cs"])
    res = RecoveryReservationStore(paths["res"])
    claim_id = "phase1to2crash"
    resource_key = f"recovery_claim:svc:{claim_id}"
    claimed_at = fixed_clock() - 1000  # already past any reasonable grace
    cs.create(resource_key, "pending",
              {"service": "svc", "claim_id": claim_id, "claimed_at": claimed_at, "outcome": None})
    assert res.claim("svc", claim_id, fixed_clock(), lease_seconds=86400)  # Phase 1 succeeded
    # Crash here: Phase 2's transition to "admitted" never ran -- row is
    # still "pending", unlike the after-Phase-2 test above.

    row_before = cs.read(resource_key)
    assert row_before.state == "pending"
    assert res.active("svc", fixed_clock())

    reconcile_service(cs, res, paths["cs"], paths["res"], "svc", fixed_clock(), grace_seconds=1.0)

    final = cs.read(resource_key)
    assert final.state == "terminal"
    assert final.payload["outcome"] == "reconciled_crashed"
    assert not res.active("svc", fixed_clock()), "lease must be actively released, not left to expire"

    fresh = make_guard(paths)
    admit(fresh)
    fresh.begin_attempt()  # a new caller must be admitted -- no permanent lockout


def test_end_attempt_instance_state_cleared_even_if_release_raises(paths, monkeypatch):
    """Regression for the fidelity gap the implementation review found:
    end_attempt()'s release+cleanup must be wrapped in try/finally
    (matching G0-design-v8.md's literal code and the base
    RecoveryGuard.end_attempt() convention) so a release() failure alone
    does not ALSO leave instance-level claim identity stale."""
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()

    def boom(*args, **kwargs):
        raise RuntimeError("simulated transient store I/O error")

    monkeypatch.setattr(g._reservation_store, "release", boom)
    with pytest.raises(RuntimeError):
        g.end_attempt(recovered=True)

    assert g._reservation_token is None
    assert g._claim_id is None
    assert g._claim_resource_key is None
    # Bookkeeping itself (which runs before the try/finally) must still
    # have applied normally -- only the release step was forced to fail.
    assert g.consecutive_failed_recoveries == 0


# ---------------------------------------------- live caller vs. reconciler

def test_end_attempt_after_reconciliation_raises_no_bookkeeping_applied(paths):
    """Regression test for G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1
    (v7's finding, closed in v8): if reconciliation terminates this
    claim before end_attempt() reads it, end_attempt() must raise and
    must NOT mutate consecutive_failed_recoveries/breaker."""
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()
    cs = CampaignStateStore(paths["cs"])
    res = RecoveryReservationStore(paths["res"])
    row = cs.read(g._claim_resource_key)
    cs.transition(g._claim_resource_key, row.generation, row.state, row.state,
                  {**row.payload, "claimed_at": fixed_clock() - 1000})
    reconcile_service(cs, res, paths["cs"], paths["res"], "svc", fixed_clock(), grace_seconds=1.0)

    counters_before = g.consecutive_failed_recoveries
    breaker_before = g.breaker
    with pytest.raises(ClaimReconciled):
        g.end_attempt(recovered=False)  # this caller believes it failed
    assert g.consecutive_failed_recoveries == counters_before, "bookkeeping must not diverge"
    assert g.breaker == breaker_before
    assert g._locked is False
    assert g._claim_id is None


def test_end_attempt_cas_loss_real_thread_race(paths):
    """Genuine, unforced OS-thread race between end_attempt() and a
    concurrent reconciler -- confirms the v8 fix under real scheduling,
    not only a hooked/forced interleaving. Each side opens its own
    SQLite connections (matching real cross-process topology and
    SQLite's same-thread-connection requirement) rather than sharing one
    guard/store object across threads."""
    reproductions = 0
    trials = 40
    for i in range(trials):
        service = f"svc-{i}"
        setup = make_guard(paths, service=service)
        admit(setup)
        setup.begin_attempt()
        claim_id = setup._claim_id
        resource_key = setup._claim_resource_key
        row = setup._cs.read(resource_key)
        setup._cs.transition(resource_key, row.generation, row.state, row.state,
                              {**row.payload, "claimed_at": fixed_clock() - 1000})

        outcome = {}

        def caller():
            # Fresh guard instance, fresh connections, own thread --
            # simulates the real process that legitimately holds this
            # claim resuming to report its result.
            g2 = make_guard(paths, service=service)
            g2._locked = True
            g2._claim_id = claim_id
            g2._claim_resource_key = resource_key
            g2._reservation_token = claim_id
            try:
                g2.end_attempt(recovered=True)
                outcome["caller"] = "returned"
            except ClaimReconciled:
                outcome["caller"] = "raised"

        def reconciler():
            cs2 = CampaignStateStore(paths["cs"])
            res2 = RecoveryReservationStore(paths["res"])
            reconcile_service(cs2, res2, paths["cs"], paths["res"], service,
                               fixed_clock(), grace_seconds=1.0)

        t1 = threading.Thread(target=caller)
        t2 = threading.Thread(target=reconciler)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        if outcome.get("caller") == "returned":
            final = _scan_claim_rows(paths["cs"], service)
            assert len(final) == 1
            if final[0].payload["outcome"] == "reconciled_crashed":
                reproductions += 1  # divergence: caller returned but reconciler won

    assert reproductions == 0, (
        f"{reproductions}/{trials} divergence reproductions -- "
        f"G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1 regressed"
    )


# ------------------------------------------------------- retry exhaustion

def test_terminate_own_claim_exhaustion_gives_up_silently(paths, monkeypatch):
    g = make_guard(paths)
    admit(g)
    claim_id = "abc123"
    resource_key = f"recovery_claim:{g.service}:{claim_id}"
    g._cs.create(resource_key, "pending",
                 {"service": g.service, "claim_id": claim_id, "claimed_at": fixed_clock(), "outcome": None})

    calls = {"n": 0}
    real_transition = g._cs.transition

    def always_lose(*args, **kwargs):
        calls["n"] += 1
        return None

    monkeypatch.setattr(g._cs, "transition", always_lose)
    g._terminate_own_claim(resource_key, "refused")  # must not raise
    assert calls["n"] == 8  # MAX_RETRIES

    monkeypatch.setattr(g._cs, "transition", real_transition)
    row = g._cs.read(resource_key)
    assert row.state == "pending"  # left for reconciliation, per design


# ------------------------------------------------------------ regression

def test_ordinary_refusal_never_orphans_a_marker(paths):
    """G-PHASE0-ORPHAN-1 shape: an ordinary, live refusal must clean up
    its own claim row immediately -- reconciliation must find nothing
    to misattribute to the genuine holder."""
    winner = make_guard(paths)
    admit(winner)
    winner.begin_attempt()

    loser = make_guard(paths)
    admit(loser)
    with pytest.raises(Exception):
        loser.begin_attempt()

    rows = _scan_claim_rows(paths["cs"], "svc")
    loser_rows = [r for r in rows if r.payload["claim_id"] != winner._claim_id]
    assert all(r.state == "terminal" and r.payload["outcome"] == "refused" for r in loser_rows)

    # Reconciliation must not touch the genuine holder's claim -- use a
    # real grace window so the freshly-admitted claim reads as "too
    # young to distinguish slow from crashed", not instantly stale.
    cs = CampaignStateStore(paths["cs"])
    res = RecoveryReservationStore(paths["res"])
    reconcile_service(cs, res, paths["cs"], paths["res"], "svc", fixed_clock(), grace_seconds=60.0)
    winner_row = cs.read(winner._claim_resource_key)
    assert winner_row.state == "admitted", "genuine holder must be untouched by reconciliation"
    winner.end_attempt(recovered=True)  # must still succeed normally


def test_close_actually_closes_the_underlying_connection(paths):
    """`close()` must genuinely close the durable connection, not just be a
    no-op that happens not to raise -- verified by proving the connection
    is unusable afterward (a real sqlite3.ProgrammingError on the closed
    connection object itself), not merely that close() itself didn't
    error."""
    g = make_guard(paths)
    cs = g._cs
    assert cs is not None
    g.close()
    assert g._cs is None
    with pytest.raises(Exception):
        cs.read("svc")  # the connection object itself is now closed


def test_close_with_no_campaign_state_attached_is_a_harmless_no_op():
    g = PersistentRecoveryGuard(service="svc")  # no campaign_state_db_path
    g.close()  # must not raise


def test_close_is_safe_to_call_twice(paths):
    g = make_guard(paths)
    g.close()
    g.close()  # must not raise a second time

# ------------------------------------------------- CP-09 heartbeat boundaries
# Council B48-3: age == -5 accepts, age < -5 refuses, age > 900 refuses,
# malformed heartbeat refuses. Each case drives the real heartbeat row
# through write_heartbeat() and the real begin_attempt() hard gate; a
# refusal must happen before any claim row exists.

def _guard_with_heartbeat(paths, last_swept_at):
    write_heartbeat(CampaignStateStore(paths["cs"]), last_swept_at)
    g = make_guard(paths)
    admit(g)
    return g


def _assert_refused_before_claim(paths, g):
    with pytest.raises(ReconciliationSweepStale):
        g.begin_attempt()
    assert g._claim_id is None
    assert g._locked is False
    assert _scan_claim_rows(paths["cs"], g.service) == []


def test_heartbeat_exactly_at_future_tolerance_is_admitted(paths):
    g = _guard_with_heartbeat(paths, FIXED_NOW + SWEEP_FUTURE_TOLERANCE_SECONDS)  # age == -5
    g.begin_attempt()
    assert g._claim_id is not None
    g.end_attempt(recovered=True)


def test_heartbeat_beyond_future_tolerance_is_refused(paths):
    g = _guard_with_heartbeat(paths, FIXED_NOW + SWEEP_FUTURE_TOLERANCE_SECONDS + 0.001)  # age < -5
    _assert_refused_before_claim(paths, g)


def test_heartbeat_exactly_at_staleness_bound_is_admitted(paths):
    g = _guard_with_heartbeat(paths, FIXED_NOW - SWEEP_STALENESS_BOUND_SECONDS)  # age == 900
    g.begin_attempt()
    assert g._claim_id is not None
    g.end_attempt(recovered=True)


def test_heartbeat_beyond_staleness_bound_is_refused(paths):
    g = _guard_with_heartbeat(paths, FIXED_NOW - SWEEP_STALENESS_BOUND_SECONDS - 0.001)  # age > 900
    _assert_refused_before_claim(paths, g)


@pytest.mark.parametrize("malformed", ["not-a-number", None, True])
def test_malformed_heartbeat_is_refused(paths, malformed):
    g = _guard_with_heartbeat(paths, malformed)
    _assert_refused_before_claim(paths, g)


def test_missing_heartbeat_row_is_refused(tmp_path):
    no_heartbeat = {
        "cs": str(tmp_path / "campaign_state.db"),
        "res": str(tmp_path / "reservation.db"),
    }
    CampaignStateStore(no_heartbeat["cs"])  # schema only, no heartbeat row
    g = make_guard(no_heartbeat)
    admit(g)
    _assert_refused_before_claim(no_heartbeat, g)
