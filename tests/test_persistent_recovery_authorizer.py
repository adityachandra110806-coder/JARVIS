"""Real-primitive tests for `core/persistent_recovery_authorizer.py`
(`PersistentRecoveryAuthorizer`) -- the implementation of
`campaigns/A4-recovery-authorizer-persistence/G0-design-v6.md`,
independently reviewed (`G1-review-v6.md`, PASS_WITH_DISCLOSED_GAPS)
and authorized by Council Decision `JARVIS-A5-CAMPAIGN-CR-004-DEC-1`.

Real SQLite (tmp_path-backed `CampaignStateStore`), real `threading` for
every concurrency claim -- no mocking of the mechanism itself. Clock
skew is tested via the constructor's own `clock=` seam (the intended
attack surface, per `G0-design-v5.md` §5's own testing guidance), not
via monkeypatching `self.clock` internals.

`core/recovery_authorization.py` and `core/campaign_state.py` are used
here, never modified.
"""

from __future__ import annotations

import threading
import time

import pytest

from core.campaign_state import CampaignStateStore
from core.persistent_recovery_authorizer import (
    MAX_RETRIES,
    PersistentRecoveryAuthorizer,
    RecordRecoveryRetryExhausted,
)
from core.recovery_authorization import BlastRadius, RecoveryVerdict


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "campaign_state.db")


@pytest.fixture
def cs(db_path):
    return CampaignStateStore(db_path)


def make_authorizer(cs, resource_key="authz:svc", pre_authorized=("demo",), radius=None, clock=time.time):
    return PersistentRecoveryAuthorizer(
        cs=cs,
        resource_key=resource_key,
        pre_authorized=set(pre_authorized),
        radius=radius or BlastRadius(max_distinct_services_per_window=2, max_total_recoveries_per_window=4),
        clock=clock,
    )


# ------------------------------------------------------------ basic roundtrip

def test_authorize_and_record_recovery_roundtrip(cs):
    a = make_authorizer(cs)
    verdict = a.authorize("demo")
    assert verdict.verdict is RecoveryVerdict.AUTO_APPROVED
    a.record_recovery("demo")
    row = cs.read("authz:svc")
    assert len(row.payload["events"]) == 1
    assert row.payload["events"][0]["service"] == "demo"


def test_not_pre_authorized_requires_approval(cs):
    a = make_authorizer(cs)
    verdict = a.authorize("unlisted-service")
    assert verdict.verdict is RecoveryVerdict.REQUIRES_APPROVAL


# --------------------------------------------------- Gap A shape: cross-instance freshness

def test_authorize_reflects_state_from_a_different_instance(cs):
    """Gap A's original failure mode: a fresh process/instance's
    authorize() must see durable state written by an EARLIER instance
    for the same resource_key, not just its own in-memory _events."""
    writer = make_authorizer(cs)
    writer.record_recovery("demo")
    writer.record_recovery("demo")  # now at the width/total edge

    reader = make_authorizer(cs)  # a fresh instance, empty in-memory state
    verdict = reader.authorize("demo")
    # radius.max_total_recoveries_per_window=4, 2 already recorded -- still allowed
    assert verdict.verdict is RecoveryVerdict.AUTO_APPROVED
    reader.record_recovery("demo")
    reader.record_recovery("demo")
    # now 4 total recorded via the shared durable row
    third_reader = make_authorizer(cs)
    verdict2 = third_reader.authorize("demo")
    assert verdict2.verdict is RecoveryVerdict.REQUIRES_APPROVAL
    assert "budget" in verdict2.reason or "limit" in verdict2.reason


# --------------------------------------------------- Gap B shape: clock-skew attacks

def test_authorize_ignores_skewed_clock_against_exhausted_window(cs):
    """The exact attack that broke v4 and v5: a forward-skewed clock
    field must not let a genuinely exhausted window appear available."""
    real = make_authorizer(cs)
    for _ in range(4):
        real.record_recovery("demo")  # exhausts max_total_recoveries_per_window=4

    skewed = make_authorizer(cs, clock=lambda: time.time() + 7200)
    verdict = skewed.authorize("demo")
    assert verdict.verdict is RecoveryVerdict.REQUIRES_APPROVAL, (
        "a skewed clock field must never let an exhausted window appear available"
    )

    backward_skewed = make_authorizer(cs, clock=lambda: time.time() - 7200)
    verdict2 = backward_skewed.authorize("demo")
    assert verdict2.verdict is RecoveryVerdict.REQUIRES_APPROVAL


def test_authorize_ignores_skewed_clock_for_allowed_hours(cs):
    """The allowed_hours TIME-of-day axis of the same attack class."""
    real_hour = time.localtime(time.time()).tm_hour
    excluded_hour = (real_hour + 12) % 24
    # A window that excludes the real hour but would include the skewed one.
    radius = BlastRadius(
        max_distinct_services_per_window=10,
        max_total_recoveries_per_window=10,
        allowed_hours=(excluded_hour, (excluded_hour + 1) % 24),
    )
    ground_truth = make_authorizer(cs, radius=radius)
    assert ground_truth.authorize("demo").verdict is RecoveryVerdict.REQUIRES_APPROVAL

    skew_seconds = ((excluded_hour - real_hour) % 24) * 3600
    skewed = make_authorizer(cs, radius=radius, clock=lambda: time.time() + skew_seconds)
    verdict = skewed.authorize("demo")
    assert verdict.verdict is RecoveryVerdict.REQUIRES_APPROVAL, (
        "a skewed clock must not be able to exploit the allowed_hours window"
    )


# ------------------------------------------------------------- retry exhaustion

def test_record_recovery_retry_exhaustion_raises_cleanly(cs, monkeypatch):
    a = make_authorizer(cs)
    calls = {"n": 0}

    def always_lose(*args, **kwargs):
        calls["n"] += 1
        return None

    monkeypatch.setattr(a._cs, "transition", always_lose)
    monkeypatch.setattr(time, "sleep", lambda *_: None)  # don't actually wait out backoff in this test
    with pytest.raises(RecordRecoveryRetryExhausted):
        a.record_recovery("demo")
    assert calls["n"] == MAX_RETRIES

    monkeypatch.undo()
    row = cs.read("authz:svc")
    assert row is None or row.payload["events"] == []  # no partial write


# ------------------------------------------------------- real concurrent contention

def test_real_concurrent_record_recovery_no_silent_loss(db_path):
    """Council's CR-004-DEC-1 condition: test Gap E with real SQLite
    contention. 24 threads, matching G1-review-v6.md's own trial scale
    -- every call must either durably persist or raise
    RecordRecoveryRetryExhausted; nothing may silently vanish. Each
    thread opens its own CampaignStateStore connection (sqlite3
    connections are same-thread-only) against the same db_path,
    matching real cross-process topology. Schema is pre-warmed once in
    the main thread before any worker starts -- matching real production
    topology, where the store's file/schema already exist before any
    concurrent race begins (the same fix applied to the sibling
    RecoveryGuard leg's test suite, HANDOVER.md §58.2, after 24 threads
    doing FIRST-TIME schema creation simultaneously was found to
    occasionally raise a real sqlite3.OperationalError('database is
    locked'))."""
    n_threads = 24
    calls_per_thread = 10
    CampaignStateStore(db_path)
    outcomes = []
    lock = threading.Lock()

    def worker(i):
        cs_local = CampaignStateStore(db_path)
        a = make_authorizer(cs_local, radius=BlastRadius(
            max_distinct_services_per_window=1000, max_total_recoveries_per_window=1000,
        ))
        local_outcomes = []
        for _ in range(calls_per_thread):
            try:
                a.record_recovery(f"svc-{i}")
                local_outcomes.append("recorded")
            except RecordRecoveryRetryExhausted:
                local_outcomes.append("exhausted")
        with lock:
            outcomes.extend(local_outcomes)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)

    recorded = outcomes.count("recorded")
    exhausted = outcomes.count("exhausted")
    assert recorded + exhausted == n_threads * calls_per_thread

    cs = CampaignStateStore(db_path)
    row = cs.read("authz:svc")
    persisted = len(row.payload["events"]) if row is not None else 0
    # Every "recorded" outcome must correspond to a real, durable event --
    # no silent loss between claiming success and what is actually
    # persisted. Some calls may legitimately raise (exhausted, disclosed
    # residual per Gap E), but a call that returned normally must count.
    assert persisted == recorded, (
        f"{recorded} calls reported success but only {persisted} events are durably persisted"
    )
    # With MAX_RETRIES=48 (real headroom above G1-review-v6.md's tested
    # elimination point of 32), no exhaustion is expected at this scale.
    assert exhausted == 0, f"{exhausted}/{n_threads * calls_per_thread} calls exhausted retries"


def test_real_concurrent_authorize_and_record_recovery_mixed_load(db_path):
    """Confirms authorize()'s read traffic (Gap E's own contention
    source) does not corrupt record_recovery()'s durable count, even
    though it measurably raises contention (G1-review-v6.md). Each
    thread opens its own CampaignStateStore connection; schema is
    pre-warmed once before any thread starts, for the same reason as
    the test above."""
    CampaignStateStore(db_path)
    stop = threading.Event()
    errors = []

    def authorize_hammer():
        cs_local = CampaignStateStore(db_path)
        a = make_authorizer(cs_local)
        while not stop.is_set():
            try:
                a.authorize("demo")
            except Exception as exc:  # authorize() must never raise
                errors.append(exc)

    readers = [threading.Thread(target=authorize_hammer) for _ in range(8)]
    for t in readers:
        t.start()

    n_writers = 12
    recorded_count = {"n": 0}
    lock = threading.Lock()

    def writer(i):
        cs_local = CampaignStateStore(db_path)
        a = make_authorizer(cs_local, radius=BlastRadius(
            max_distinct_services_per_window=1000, max_total_recoveries_per_window=1000,
        ))
        for _ in range(5):
            a.record_recovery(f"svc-{i}")
        with lock:
            recorded_count["n"] += 5

    writers = [threading.Thread(target=writer, args=(i,)) for i in range(n_writers)]
    for t in writers:
        t.start()
    for t in writers:
        t.join(timeout=60)
    stop.set()
    for t in readers:
        t.join(timeout=10)

    assert not errors, f"authorize() must never raise under contention: {errors}"
    cs = CampaignStateStore(db_path)
    row = cs.read("authz:svc")
    assert len(row.payload["events"]) == recorded_count["n"]
