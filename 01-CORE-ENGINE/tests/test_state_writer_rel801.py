"""JV-REL-801: readiness-aware eviction in ``serve_control`` (Council ruling
COUNCIL-fix1215-w9, owner Decision 77).

The old loop handled listener readiness in batch order. With all 64 slots
full and a batch of ``[listener, oldest connection]`` it evicted the oldest
connection (dropping an already delivered TRIP unread) and then crashed the
control thread with ``KeyError`` on the evicted connection's own readiness
entry. The fixed loop services readable connections first, skips stale
entries, peer-checks the newcomer before making room and evicts the oldest
idle connection only if every slot is still full.

* ``test_rel801_*`` (all hosts): deterministic, scripted selector and fake
  sockets, the REAL writer and the real process latch on an isolated store.
* ``test_rel801_linux_*`` (Linux, non-root): real AF_UNIX SEQPACKET sockets.
"""

import json
import os
import selectors
import socket
import threading
import time
import types

import pytest

from core import safety
from core import state_protocol as sp
from core import state_writer as sw
from tests._cp0708_service_worker import READER_UID
from tests.test_state_writer import READER_PID, env  # noqa: F401 (env is a fixture)
from tests.test_state_writer_linux import _listener, _stub_writer, linux_nonroot

FULL = sp.CONTROL_MAX_CONNECTIONS


class _Conn:
    """A fake accepted control connection: SO_PEERCRED, one SEQPACKET record
    with SCM_CREDENTIALS, captured replies."""

    def __init__(self, name, uid=READER_UID, pid=READER_PID):
        self.name, self.uid, self.pid = name, uid, pid
        self.inbox, self.sent = [], []
        self.closed, self.recv_calls = False, 0

    def __repr__(self):
        return f"<conn {self.name}>"

    def getsockopt(self, level, option, *size):
        if option == sp.SO_PEERCRED:
            return sp.pack_ucred(self.pid, self.uid, self.uid)
        return 1 << 30                                   # SO_SNDBUF / SO_RCVBUF

    def setsockopt(self, *args):
        pass

    def setblocking(self, flag):
        pass

    def settimeout(self, value):
        pass

    def recvmsg(self, size, ancsize):
        assert not self.closed, f"{self!r} read after close"
        self.recv_calls += 1
        if not self.inbox:
            raise BlockingIOError
        ucred = sp.pack_ucred(self.pid, self.uid, self.uid)
        return self.inbox.pop(0), [(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, ucred)], 0, None

    def sendmsg(self, parts):
        assert not self.closed, f"{self!r} written after close"
        data = b"".join(parts)
        self.sent.append(data)
        return len(data)

    def close(self):
        self.closed = True


class _Listener:
    def __init__(self):
        self.pending = []

    def setblocking(self, flag):
        pass

    def accept(self):
        if not self.pending:
            raise BlockingIOError
        return self.pending.pop(0), None


class _ScriptedSelector:
    """Each ``select()`` runs the next script step, which returns the ready
    file objects IN ORDER. ``unregister`` of an unknown object raises
    ``KeyError`` like the real selector. An empty script stops the loop."""

    def __init__(self, listener, script, stop):
        self.listener, self.script, self.stop = listener, script, stop
        self.registered = set()

    def register(self, fileobj, events, data=None):
        if fileobj in self.registered:
            raise KeyError(fileobj)
        self.registered.add(fileobj)

    def unregister(self, fileobj):
        self.registered.remove(fileobj)

    def select(self, timeout=None):
        if not self.script:
            self.stop.set()
            return []
        ready = self.script.pop(0)()
        return [(types.SimpleNamespace(fileobj=obj,
                                       data=None if obj is self.listener else "conn"),
                 selectors.EVENT_READ) for obj in ready]

    def close(self):
        pass

    def held(self):
        return self.registered - {self.listener}


class _SteppedTime:
    """``time`` for the module under test: ``monotonic`` advances 1 ms per
    call, so "oldest" is exact and nothing reaches the one-second window."""

    def __init__(self):
        self.now = 100.0

    def monotonic(self):
        self.now += 0.001
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


def _decode(conn, rid):
    assert len(conn.sent) == 1, f"{conn!r}: expected exactly one reply, got {len(conn.sent)}"
    return sp.decode_reply(conn.sent[0], rid)


def test_rel801_readable_oldest_trip_is_served_before_eviction_at_capacity(env, monkeypatch):
    listener, stop = _Listener(), threading.Event()
    script = []
    selector = _ScriptedSelector(listener, script, stop)
    monkeypatch.setattr(sw, "selectors", types.SimpleNamespace(
        DefaultSelector=lambda: selector, EVENT_READ=selectors.EVENT_READ))
    monkeypatch.setattr(sw, "time", _SteppedTime())

    held = [_Conn(f"c{i}") for i in range(FULL)]
    n1, n2, n3 = _Conn("n1"), _Conn("n2"), _Conn("n3")
    intruder = _Conn("intruder", uid=READER_UID + 1)
    trip_rid, status_rid = sp.new_request_id(), sp.new_request_id()
    seen = {}

    def admit(conn):
        def step():
            listener.pending.append(conn)
            return [listener]
        return step

    def crash_batch():
        # All 64 slots full; the listener is FIRST in the batch and the oldest
        # held connection is readable with a valid TRIP already delivered.
        assert selector.held() == set(held) and safety.process_latch_reason() is None
        held[0].inbox.append(sp.encode_request("TRIP", {"reason": "rel801", "by": "t"}, trip_rid))
        listener.pending.append(n1)
        return [listener, held[0]]

    def refused_newcomer_at_capacity():
        seen["trip"] = _decode(held[0], trip_rid)
        seen["latch_after_trip"] = safety.process_latch_reason()
        seen["held_after_trip"] = selector.held()
        listener.pending.append(intruder)
        return [listener]

    def pressure_evicts_oldest_idle():
        seen["held_after_intruder"] = selector.held()
        listener.pending.append(n2)
        return [listener]

    def second_round_listener_first_with_stale_entry():
        seen["held_after_n2"] = selector.held()
        held[2].inbox.append(sp.encode_request("SAFETY_STATUS", {"nonce": "ab" * 16}, status_rid))
        listener.pending.append(n3)
        return [listener, held[1], held[2]]         # held[1] was evicted: a stale entry

    def final_state():
        seen["held_final"] = selector.held()
        return []

    script.extend([admit(conn) for conn in held])
    script.extend([crash_batch, refused_newcomer_at_capacity, pressure_evicts_oldest_idle,
                   second_round_listener_first_with_stale_entry, final_state])

    sw.serve_control(env.writer, listener, stop)      # the old loop raises KeyError here

    # The delivered TRIP was acknowledged and latched the real process latch.
    ok, result, error = seen["trip"]
    assert (ok, error) == (True, None) and result["code"] == "TRIPPED"
    assert seen["latch_after_trip"] == "rel801"
    # Nobody was evicted for n1: servicing the TRIP had already freed a slot.
    assert seen["held_after_trip"] == set(held[1:]) | {n1}
    # A wrong-uid newcomer is refused (ERR_PEER) and costs no admitted peer its slot.
    assert seen["held_after_intruder"] == seen["held_after_trip"]
    assert intruder.closed and json.loads(intruder.sent[0])["error"] == sp.ERR_PEER
    # All 64 still full and nothing readable: the oldest idle connection goes, unread.
    assert seen["held_after_n2"] == set(held[2:]) | {n1, n2}
    assert held[1].closed and held[1].recv_calls == 0 and held[1].sent == []
    # Second round under capacity pressure: still responsive, same latch, the
    # stale entry is skipped (never read), and n3 takes the slot the status freed.
    ok, status, error = _decode(held[2], status_rid)
    assert (ok, error) == (True, None)
    assert status["writer_latched"] is True and status["writer_latch_reason"] == "rel801"
    assert safety.process_latch_reason() == "rel801"
    assert held[1].recv_calls == 0
    assert seen["held_final"] == set(held[3:]) | {n1, n2, n3}
    assert len(seen["held_final"]) == FULL
    # One request per connection; every connection is closed when the loop ends.
    assert held[0].recv_calls == held[2].recv_calls == 1
    assert all(conn.closed for conn in held + [n1, n2, n3, intruder])


# --------------------------------------------------------------- Linux, real
@linux_nonroot
def test_rel801_linux_fresh_trip_replied_within_two_seconds_with_all_slots_occupied(
        tmp_path, monkeypatch):
    """Synchronized on the server's own registrations: the fresh, single-attempt
    TRIP connection is opened only after all 64 slots are confirmed occupied."""
    live, full, lock = [0], threading.Event(), threading.Lock()

    class CountingSelector(selectors.DefaultSelector):
        def register(self, fileobj, events, data=None):
            key = super().register(fileobj, events, data)
            if data == "conn":
                with lock:
                    live[0] += 1
                    if live[0] >= FULL:
                        full.set()
            return key

        def unregister(self, fileobj):
            key = super().unregister(fileobj)
            if key.data == "conn":
                with lock:
                    live[0] -= 1
            return key

    monkeypatch.setattr(sw, "selectors", types.SimpleNamespace(
        DefaultSelector=CountingSelector, EVENT_READ=selectors.EVENT_READ))

    control_path = str(tmp_path / "control.sock")
    control = _listener(control_path)

    def handle(socket_name, raw, peer):
        rid, verb, _ = sp.decode_request(raw)
        return sp.encode_reply(rid, True, {"code": "TRIPPED"} if verb == "TRIP" else {})

    writer = _stub_writer(os.getuid(), handle)
    stop = threading.Event()
    thread = threading.Thread(target=sw.serve_control, args=(writer, control, stop), daemon=True)
    thread.start()
    idle = []
    try:
        filled_from = time.monotonic()
        for _ in range(FULL):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            sock.connect(control_path)
            idle.append(sock)
        assert full.wait(timeout=5.0), "the server never held 64 control connections"
        with lock:
            assert live[0] == FULL

        start = time.monotonic()
        trip = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        trip.settimeout(2.0)
        trip.connect(control_path)                    # one attempt, no retry
        rid = sp.new_request_id()
        trip.sendmsg([sp.encode_request("TRIP", {"reason": "full", "by": "t"}, rid)])
        reply = trip.recv(sp.REPLY_CAP)
        done = time.monotonic()
        trip.close()

        assert sp.decode_reply(reply, rid) == (True, {"code": "TRIPPED"}, None)
        assert done - start <= 2.0
        # Inside the one-second request window no idle slot can have expired,
        # so the slots were still full when the TRIP connection arrived and
        # room was made by evicting exactly the oldest idle connection.
        assert done - filled_from < sp.CONTROL_REQUEST_WINDOW, \
            "host too slow: the idle connections may have expired before the TRIP"
        idle[0].settimeout(1.0)
        assert idle[0].recv(16) == b""                # evicted: closed by the server
        idle[1].setblocking(False)
        with pytest.raises(BlockingIOError):
            idle[1].recv(16)                          # still admitted
    finally:
        stop.set()
        for sock in idle:
            sock.close()
        thread.join(timeout=3)
        control.close()
