"""fix1215 W6a K2 item 17 (JV-REL-808): state.sock rate buckets keyed by UID,
a global bucket, and a connection-wide monotonic deadline. Hermetic."""

import socket

from core import state_protocol as sp
from core import state_writer as sw
from tests.test_state_writer import READER_UID, call, env, peer  # noqa: F401


# ------------------------------------------------------------ JV-REL-808
def test_rel808_two_pids_of_one_uid_share_a_bucket(env):
    codes = [call(env, "PING", {}, who=peer(pid=1000 + (i % 2)))[2] for i in range(101)]
    assert codes[:100] == [None] * 100 and codes[100] == sp.ERR_RATE
    assert call(env, "PING", {}, who=peer(pid=5555))[2] == sp.ERR_RATE


def test_rel808_distinct_uids_share_the_global_budget(env):
    w = env.writer
    a, b = peer(uid=5001, pid=11), peer(uid=5002, pid=12)
    assert all(w._rate_ok(a, "PING") for _ in range(60))
    assert all(w._rate_ok(b, "PING") for _ in range(40))
    # b's own bucket still holds 60 tokens; the shared global bucket is empty
    assert w._rate_ok(b, "PING") is False
    assert w._rate_ok(peer(uid=5003, pid=13), "PING") is False


def test_rel808_safety_socket_unaffected(env):
    for _ in range(101):
        call(env, "PING", {})
    assert call(env, "SAFETY_STATUS", {"nonce": "aa" * 16})[0] is True


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def settimeout(self, value):
        self.timeout = value


def test_rel808_slow_connection_expires_despite_intermittent_traffic(env, monkeypatch):
    import threading

    clock = [0.0]
    stop = threading.Event()
    received = []

    class Listener:
        served = False

        def settimeout(self, value):
            pass

        def accept(self):
            if self.served:
                stop.set()
                raise socket.timeout()
            self.served = True
            return _Conn(), None

    def receive(conn, cap):
        clock[0] += 4.0          # a request every 4 s: always under the 5 s idle limit
        received.append(clock[0])
        return b"req", (1, 2, 3)

    class Admission:
        def close(self):
            pass

    monkeypatch.setattr(sw, "_connection_peer", lambda writer, conn: (1, READER_UID))
    monkeypatch.setattr(sw, "_receive", receive)
    monkeypatch.setattr(sw, "_send_reply", lambda conn, reply, timeout: None)
    monkeypatch.setattr(env.writer, "serve_request", lambda *a: b"reply")
    sw.serve_state(env.writer, Listener(), stop, lambda conn: Admission(),
                   monotonic=lambda: clock[0])
    assert 0 < len(received) < sp.STATE_MAX_REQUESTS
    assert received[-1] <= sw.STATE_CONNECTION_LIMIT + sp.STATE_IDLE_LIMIT
