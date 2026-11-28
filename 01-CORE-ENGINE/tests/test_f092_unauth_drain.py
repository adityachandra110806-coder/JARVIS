"""F-092 design v4, section 5 A1-A10; real loopback sockets only."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import ThreadingHTTPServer
import json
import socket
import struct
import sys
import threading
import time

import pytest

import capabilities.cross_device_sync as cross_device_sync
from capabilities.cross_device_sync import _make_handler


@pytest.fixture
def long_drain_deadline(monkeypatch):
    """For slot-accounting tests (A6, A7, A9, A10) only.

    Those tests park eight connections in the drain and then assert that none
    has finished. With the production 1.0 s DRAIN_DEADLINE, a slow or loaded
    host can spend that whole budget just opening and confirming the eight
    connections, so the first ones time out by design and the "still occupied"
    assertion fails intermittently (observed on Linux: 2 of 9 standalone runs).
    These tests check slot counting, not the deadline, so they get a longer
    deadline. The deadline itself stays covered by A5 and A8 at the real 1.0 s.
    """
    # Keep the initial drain budget distinct from the handler timeout that
    # ObservedConnection uses to identify restoration in the fault tests.
    monkeypatch.setattr(cross_device_sync, "DRAIN_DEADLINE", 6.0)


TOKEN = "f092-test-token-" + "x" * 32
INITIAL = {"unchanged": [1, 2, 3]}


@dataclass
class Observation:
    fault: str = ""
    disconnect: bool = False
    started: float = 0.0
    sent: float = 0.0
    consumed: int = 0
    sizes: list = field(default_factory=list)
    read_apis: list = field(default_factory=list)
    request_methods: list = field(default_factory=list)
    prior: object = None
    restored: object = None
    parsed_lengths: object = None
    timed_out: bool = False
    reads_after_timeout: int = 0
    restore_attempted: bool = False
    close_before_auth: bool = True
    close: bool = False
    state_ok: bool = False
    state_accessed: bool = False
    read_error: object = None
    response_error: object = None
    eof_seen: bool = False
    statuses: list = field(default_factory=list)
    entered: threading.Event = field(default_factory=threading.Event)
    reading_remainder: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)


class CountingReader:
    def __init__(self, raw, handler):
        self.raw = raw
        self.handler = handler
        self.reading_body = False

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def _observe_read(self, api):
        record = getattr(self.handler, "record", None)
        if record is not None and record.timed_out:
            record.reads_after_timeout += 1
        if self.reading_body:
            record.read_apis.append(api)

    def read(self, *args):
        self._observe_read("read")
        return self.raw.read(*args)

    def readline(self, *args):
        self._observe_read("readline")
        return self.raw.readline(*args)

    def readlines(self, *args):
        self._observe_read("readlines")
        return self.raw.readlines(*args)

    def readinto(self, *args):
        self._observe_read("readinto")
        return self.raw.readinto(*args)

    def readinto1(self, *args):
        self._observe_read("readinto1")
        return self.raw.readinto1(*args)

    def peek(self, *args):
        self._observe_read("peek")
        return self.raw.peek(*args)

    def __iter__(self):
        self._observe_read("iter")
        return self

    def __next__(self):
        self._observe_read("next")
        return next(self.raw)

    def read1(self, size):
        self._observe_read("read1")
        record = self.handler.record
        record.sizes.append(size)
        record.entered.set()  # Slot has been acquired before read1 is reached.
        if record.consumed:
            record.reading_remainder.set()
        if record.fault == "read":
            raise OSError("injected read failure")
        try:
            chunk = self.raw.read1(size)
        except TimeoutError:
            record.timed_out = True
            raise
        except ConnectionError as exc:
            record.read_error = exc
            raise
        record.eof_seen = not chunk
        record.consumed += len(chunk)
        return chunk


class ObservedConnection:
    def __init__(self, raw, handler):
        self.raw = raw
        self.handler = handler

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def gettimeout(self):
        if self.handler.record.fault == "gettimeout":
            raise OSError("injected gettimeout failure")
        return self.raw.gettimeout()

    def settimeout(self, value):
        record = self.handler.record
        if value == record.prior:
            record.restore_attempted = True
            if record.fault == "restore":
                raise OSError("injected restore failure")
        return self.raw.settimeout(value)


@contextmanager
def running_server(protocol_version="HTTP/1.0"):
    state = json.loads(json.dumps(INITIAL))
    lock = threading.Lock()
    state_accessed = threading.Event()
    records = {}
    errors = []

    class ObservedStateLock:
        def __enter__(self):
            lock.acquire()
            state_accessed.set()

        def __exit__(self, *exc):
            lock.release()

    base = _make_handler(state, ObservedStateLock(), TOKEN)

    class Handler(base):
        def setup(self):
            super().setup()
            self.rfile = CountingReader(self.rfile, self)
            self.connection = ObservedConnection(self.connection, self)

        def handle_one_request(self):
            try:
                super().handle_one_request()
            finally:
                self.rfile.reading_body = False

        def _authorized(self):
            self.record = records[self.headers["X-Case"]]
            self.record.request_methods.append(self.command)
            self.record.close_before_auth = self.close_connection
            self.record.prior = self.connection.raw.gettimeout()
            self.record.parsed_lengths = self.headers.get_all("Content-Length")
            self.record.started = time.monotonic()
            # Header parsing has finished, so subsequent reads are body reads.
            self.rfile.reading_body = True
            return super()._authorized()

        def send_response(self, code, message=None):
            self.record.sent = time.monotonic()
            self.record.statuses.append(code)
            self.record.restored = self.connection.raw.gettimeout()
            self.record.close = self.close_connection
            return super().send_response(code, message)

        def end_headers(self):
            try:
                super().end_headers()
            except ConnectionError as exc:
                record = getattr(self, "record", None)
                if record is not None and record.disconnect:
                    record.response_error = exc
                raise

        def finish(self):
            try:
                super().finish()
            finally:
                record = getattr(self, "record", None)
                if record is not None:
                    with lock:
                        record.state_ok = state == INITIAL
                        record.state_accessed = state_accessed.is_set()
                    record.done.set()

    Handler.protocol_version = protocol_version

    class Server(ThreadingHTTPServer):
        daemon_threads = False

        def handle_error(self, request, client_address):
            errors.append(sys.exc_info()[1])

    server = Server(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    worker.start()
    try:
        yield server, records, state
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)
        assert not worker.is_alive()
        # A deliberately disconnected client can fail the refusal write.
        assert errors == [record.response_error for record in records.values()
                          if record.response_error is not None]
        for record in records.values():
            assert record.done.is_set()
            assert record.reads_after_timeout == 0
            if record.statuses == [401]:
                assert record.state_ok  # A10, including injected failures.


def connect(env, name, headers=(), body=b"", method="POST", version="HTTP/1.1",
            fault="", eof=False, disconnect=False):
    server, records, _ = env
    record = records[name] = Observation(fault=fault, disconnect=disconnect)
    wire = (f"{method} /state {version}\r\nHost: localhost\r\nX-Case: {name}\r\n"
            + "".join(f"{key}: {value}\r\n" for key, value in headers)
            + "\r\n").encode("ascii") + body
    client = socket.create_connection(("127.0.0.1", server.server_port), timeout=3)
    client.sendall(wire)
    if eof:
        client.shutdown(socket.SHUT_WR)
    return client, record


def receive(client, record, status=401, protocol_version="HTTP/1.0"):
    with client:
        pieces = []
        while True:
            chunk = client.recv(8192)
            if not chunk:
                break
            pieces.append(chunk)
    assert record.done.wait(3)
    response = b"".join(pieces)
    head, body = response.split(b"\r\n\r\n", 1)
    lines = head.decode("ascii").split("\r\n")
    assert lines[0] == f"{protocol_version} {status} " + ("Unauthorized" if status == 401 else "OK")
    headers = dict(line.split(": ", 1) for line in lines[1:])
    assert record.statuses == [status]
    if status == 401:
        assert headers["Content-Length"] == "0"
        assert headers["Connection"] == "close"
        assert body == b""
        assert record.close
        assert record.state_ok
    return {k: v for k, v in headers.items() if k not in {"Date", "Server"}}, body


@pytest.mark.parametrize("headers,body,expected,parsed,eof", [
    ([], b"", 0, None, False),
    ([("Content-Length", "0")], b"", 0, ["0"], False),
    *[([("Content-Length", str(n))], b"x" * n, n, [str(n)], False)
      for n in (16, 4095, 4096, 4097, 65536)],
    ([("Content-Length", "65537")], b"", 0, ["65537"], False),
    ([("Content-Length", "00000016")], b"", 0, ["00000016"], False),
    ([("Content-Length", "+16")], b"", 0, ["+16"], False),
    # email.message strips leading wire whitespace; assert the parsed caveat.
    ([("Content-Length", " 16")], b"x" * 16, 16, ["16"], False),
    ([("Content-Length", "16 ")], b"", 0, ["16 "], False),
    ([("Content-Length", "0x10")], b"", 0, ["0x10"], False),
    ([("Content-Length", "")], b"", 0, [""], False),
    ([("Content-Length", "16"), ("Content-Length", "16")], b"", 0,
     ["16", "16"], False),
    ([("Transfer-Encoding", "chunked")], b"", 0, None, False),
    ([("Transfer-Encoding", ""), ("Content-Length", "16")], b"", 0, ["16"], False),
    ([("Content-Length", "16")], b"short", 5, ["16"], True),
], ids=["absent", "zero", "16", "4095", "4096", "4097", "cap", "over-cap",
        "eight-digits", "sign", "leading-space-parsed", "trailing-space",
        "hex", "empty", "duplicate", "chunked", "empty-te", "eof"])
def test_a1_framing_and_exact_byte_accounting(headers, body, expected, parsed, eof):
    with running_server() as env:
        client, record = connect(env, "a1", headers, body, eof=eof)
        receive(client, record)
        assert record.parsed_lengths == parsed
        assert record.consumed == expected
        if expected == 0:
            assert record.read_apis == []
        else:
            # Positive cases must drain through read1 only: an extra read(),
            # readline() or readinto() on the body would bypass byte accounting.
            assert record.read_apis
            assert set(record.read_apis) == {"read1"}
            assert all(0 < size <= 4096 for size in record.sizes)


def pipelined_get(case):
    return (f"GET /state HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\n"
            f"X-Case: {case}\r\n\r\n").encode("ascii")


def test_a2_pipelined_request_is_not_consumed_or_processed():
    second = pipelined_get("a2")
    with running_server("HTTP/1.1") as env:
        client, record = connect(env, "a2", [("Content-Length", "16")], b"x" * 16 + second)
        receive(client, record, protocol_version="HTTP/1.1")
        assert not record.close_before_auth
        assert record.consumed == 16
        assert record.sizes == [16]
        assert record.request_methods == ["POST"]


@pytest.mark.parametrize("version", ["HTTP/1.0", "HTTP/1.1"])
def test_a3_protocols_always_close(version):
    with running_server("HTTP/1.1") as env:
        client, record = connect(env, "a3", [("Connection", "keep-alive")],
                                 pipelined_get("a3"), version=version)
        receive(client, record, protocol_version="HTTP/1.1")
        assert not record.close_before_auth
        assert record.read_apis == []
        assert record.request_methods == ["POST"]


@pytest.mark.parametrize("has_body", [False, True])
def test_a4_get_uses_the_same_drain_rules(has_body):
    with running_server() as env:
        client, record = connect(env, "a4", [("Content-Length", "16")] if has_body else [],
                                 b"x" * 16 if has_body else b"", method="GET")
        receive(client, record)
        assert record.consumed == (16 if has_body else 0)
        if not has_body:
            assert record.read_apis == []
            assert record.parsed_lengths is None


def test_a5_slow_body_has_a_total_server_side_deadline():
    with running_server() as env:
        client, record = connect(env, "a5", [("Content-Length", "65536")], b"x")
        assert record.entered.wait(1)
        # More than one successful read must not restart the one-second budget.
        for _ in range(3):
            time.sleep(0.2)
            client.sendall(b"x")
        receive(client, record)
        assert 1.0 <= record.sent - record.started <= 1.2
        assert record.consumed == 4
        assert record.timed_out
        assert record.reads_after_timeout == 0


def occupy_eight(env, prefix):
    clients = [connect(env, f"{prefix}-{i}", [("Content-Length", "16")]) for i in range(8)]
    # Eight server-side events confirm all eight clients have acquired a slot
    # and entered read1 BEFORE the ninth connection is opened.
    for _, record in clients:
        assert record.entered.wait(3)
    assert all(not record.done.is_set() for _, record in clients)
    return clients


def complete_eight(clients):
    for client, _ in clients:
        client.sendall(b"x" * 16)
    for client, record in clients:
        receive(client, record)
        assert record.consumed == 16


def test_a6_eight_slots_busy_refusal_and_full_slot_recovery(long_drain_deadline):
    with running_server() as env:
        clients = occupy_eight(env, "occupied")
        client, record = connect(env, "ninth", [("Content-Length", "16")])
        receive(client, record)
        assert record.read_apis == []
        assert record.sent - record.started < 0.2
        assert all(not item.done.is_set() for _, item in clients)
        complete_eight(clients)
        complete_eight(occupy_eight(env, "recovered"))


@pytest.mark.parametrize("fault", ["read", "restore", "gettimeout"])
def test_a7_failures_release_every_slot_and_keep_serving(fault, long_drain_deadline):
    with running_server() as env:
        for index in range(8):
            # No unread socket bytes on the injected no-read paths.
            body = b"x" * 16 if fault == "restore" else b""
            client, record = connect(env, f"fault-{index}", [("Content-Length", "16")],
                                     body, fault=fault)
            receive(client, record)
            assert record.consumed == (16 if fault == "restore" else 0)
            if fault == "gettimeout":
                assert record.sizes == []
                assert not record.restore_attempted
            else:
                assert record.restore_attempted
        # Detect even a single leaked slot, not merely whether one is usable.
        complete_eight(occupy_eight(env, "after-failures"))


@pytest.mark.parametrize("default_timeout", [None, 5.0], ids=["blocking", "default-five"])
@pytest.mark.parametrize("exit_kind", ["deadline", "eof", "complete", "read"])
def test_a8_successful_restore_preserves_exact_prior_timeout(default_timeout, exit_kind, monkeypatch):
    # Exercise inherited socket defaults independently of the sync server's override.
    monkeypatch.setattr(cross_device_sync, "REQUEST_TIMEOUT", None)
    old_default = socket.getdefaulttimeout()
    socket.setdefaulttimeout(default_timeout)
    try:
        with running_server() as env:
            body = b"x" * 16 if exit_kind == "complete" else b""
            client, record = connect(env, "a8", [("Content-Length", "16")], body,
                                     fault="read" if exit_kind == "read" else "",
                                     eof=exit_kind == "eof")
            receive(client, record)
            assert record.prior == default_timeout
            assert record.restore_attempted
            assert record.restored == record.prior
            assert record.consumed == len(body)
            assert record.timed_out == (exit_kind == "deadline")
    finally:
        socket.setdefaulttimeout(old_default)


def test_drain_restores_sync_handler_timeout():
    with running_server() as env:
        client, record = connect(env, "handler-timeout", [("Content-Length", "16")], b"x" * 16)
        receive(client, record)
        assert record.consumed == 16
        assert record.restore_attempted
        assert record.prior == record.restored == cross_device_sync.REQUEST_TIMEOUT


def test_a9_separate_handler_classes_have_independent_slots(long_drain_deadline):
    with running_server() as first, running_server() as second:
        clients = occupy_eight(first, "first")
        client, record = connect(second, "second", [("Content-Length", "16")], b"x" * 16)
        receive(client, record)
        assert record.consumed == 16
        assert all(not item.done.is_set() for _, item in clients)
        complete_eight(clients)


def test_a10_state_and_authenticated_get_post_contract():
    with running_server() as env:
        client, record = connect(env, "unauth", [("Content-Length", "16")],
                                 b'{"changed":true}')
        receive(client, record)
        assert env[2] == INITIAL
        auth = [("Authorization", "Bearer " + TOKEN)]
        client, record = connect(env, "get", auth, method="GET")
        headers, body = receive(client, record, 200)
        expected = json.dumps(INITIAL).encode()
        assert headers == {"Content-Type": "application/json", "Content-Length": str(len(expected))}
        assert body == expected
        assert record.sizes == []  # Authenticated requests never enter the drain.
        update = b'{"changed": true}'
        client, record = connect(env, "post", auth + [("Content-Length", str(len(update)))], update)
        headers, body = receive(client, record, 200)
        expected_state = dict(INITIAL, changed=True)
        expected = json.dumps(expected_state).encode()
        assert env[2] == expected_state
        assert headers == {"Content-Type": "application/json", "Content-Length": str(len(expected))}
        assert body == expected
        assert record.sizes == []


def test_a10_mid_drain_disconnect_restores_timeout_and_releases_slot(long_drain_deadline):
    with running_server() as env:
        client, record = connect(env, "disconnect", [("Content-Length", "16")],
                                 b"partial", disconnect=True)
        with client:
            assert record.reading_remainder.wait(3)
            reset = True
            try:
                linger = struct.pack("HH" if sys.platform == "win32" else "ii", 1, 0)
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
            except OSError:
                reset = False  # Closing still interrupts the incomplete body with EOF.

        assert record.done.wait(3)
        assert record.consumed == len(b"partial")
        if reset:
            assert isinstance(record.read_error, ConnectionResetError)
        else:
            assert record.eof_seen
        assert record.restore_attempted
        assert record.restored == record.prior
        assert record.statuses == [401]
        assert not record.state_accessed
        assert record.state_ok
        complete_eight(occupy_eight(env, "after-disconnect"))

        auth = [("Authorization", "Bearer " + TOKEN)]
        client, record = connect(env, "get-after-disconnect", auth, method="GET")
        _, body = receive(client, record, 200)
        assert json.loads(body) == INITIAL
