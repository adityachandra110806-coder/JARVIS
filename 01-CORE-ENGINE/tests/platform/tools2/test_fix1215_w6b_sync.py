"""fix1215 W6b item 24 (COUNCIL-fix1215-w6b-RULING), JV-MNT-1056, sync: the module documentation says the store gate is optional and names the checks the
            production API and tool callers enforce; lazy `_s()` and `configure()` share one lock."""
import threading
import time

from jarvis_platform.tools.batch2 import sync


# ------------------------------------------------------------------ JV-MNT-1056
def test_mnt1056_lazy_store_is_constructed_once_under_concurrent_access(monkeypatch):
    built = []

    class Counting(sync.SyncStore):
        def __init__(self, *a, **k):
            built.append(threading.get_ident())
            super().__init__(*a, **k)

    def slow_secret(name):
        time.sleep(0.05)                 # every thread is past the `is None` check before one finishes
        return "k" * 32

    monkeypatch.setattr(sync, "SyncStore", Counting)
    monkeypatch.setattr(sync, "get_secret", slow_secret)
    monkeypatch.delenv(sync.PEER_ENV, raising=False)
    sync.configure(None)
    got, errors = [], []
    start = threading.Barrier(8)

    def worker():
        try:
            start.wait(5)
            got.append(sync._s())
        except Exception as exc:         # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert errors == [] and len(got) == 8
        assert len(built) == 1                                   # was up to 8 stores
        assert len({id(s) for s in got}) == 1
    finally:
        sync.configure(None)


def test_mnt1056_configure_and_lazy_construction_share_one_lock(monkeypatch):
    lock = sync._S_LOCK
    mine = sync.SyncStore("T", b"k" * 16)
    done = threading.Event()
    with lock:                                                   # held: configure() must wait
        t = threading.Thread(target=lambda: (sync.configure(mine), done.set()))
        t.start()
        assert not done.wait(0.2)
    try:
        assert done.wait(5) and sync._s() is mine
    finally:
        t.join(5)
        sync.configure(None)


def test_mnt1056_documentation_says_the_gate_is_optional_and_names_the_real_checks():
    doc = " ".join(sync.__doc__.split())
    assert "Every write goes through an injected" not in doc     # the false claim is gone
    assert "OPTIONAL" in doc and "has NO gate" in doc
    assert "MissionRunner" in doc and "kernel gates" in doc      # tool callers
    for check in ("bearer token", "HALT refusal", "HMAC signature", "audit row"):
        assert check in doc, check                               # the API caller's own checks
    assert "NOT a MissionRunner step" in doc
    # the optional gate still works as documented
    s = sync.SyncStore("D", b"k" * 16, gate=lambda action, params: False, clock=lambda: 100.0)
    assert s.apply(sync.make_change(b"k" * 16, "phone", "n", "v", ts=50.5)) == "denied"
    s = sync.SyncStore("D", b"k" * 16, clock=lambda: 100.0)
    assert s.apply(sync.make_change(b"k" * 16, "phone", "n", "v", ts=50.5)) == "applied"
