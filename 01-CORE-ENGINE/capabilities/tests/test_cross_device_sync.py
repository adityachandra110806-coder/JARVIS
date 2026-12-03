import socket
import threading
import time

import pytest

from capabilities.cross_device_sync import REQUEST_TIMEOUT, _make_handler, pull_state, push_state
from http.server import ThreadingHTTPServer
TOKEN = "hermetic-test-token-" + "x" * 32


def _start_server(port, initial_state):
    state = dict(initial_state)
    lock = threading.Lock()
    server = ThreadingHTTPServer(("127.0.0.1", port), _make_handler(state, lock, TOKEN))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


def test_pull_and_push_roundtrip_same_host():
    """Hermetic same-host check of the server/client wire protocol itself.
    The genuine cross-environment (Windows host <-> WSL2) round trip was
    performed manually this session — see CAMPAIGN_REPORT — because
    spawning wsl.exe from a test would be slow/flaky in CI and is not what
    this test is verifying."""
    server = _start_server(8766, {"origin": "test", "counter": 0})
    try:
        time.sleep(0.2)
        state = pull_state("http://127.0.0.1:8766", token=TOKEN)
        assert state["counter"] == 0
        updated = push_state("http://127.0.0.1:8766", {"counter": 1, "note": "from client"}, token=TOKEN)
        assert updated["counter"] == 1
        assert updated["note"] == "from client"
        reread = pull_state("http://127.0.0.1:8766", token=TOKEN)
        assert reread == updated
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("partial_request", [
    b"GET /state HTTP/1.1\r\nHost: localhost\r\nX-Partial: ",
    (f"POST /state HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {TOKEN}\r\n"
     'Content-Length: 16\r\n\r\n{"counter":').encode("ascii"),
], ids=["partial-headers", "partial-authenticated-body"])
def test_stalled_request_disconnects_and_server_keeps_serving(partial_request):
    server = _start_server(0, {"counter": 0})
    host, port = server.server_address
    base_url = f"http://{host}:{port}"
    try:
        with socket.create_connection((host, port), timeout=REQUEST_TIMEOUT + 2) as client:
            client.sendall(partial_request)
            # Allow scheduling headroom. The client sends no EOF or further bytes.
            assert client.recv(1) == b""

        assert pull_state(base_url, token=TOKEN) == {"counter": 0}
        assert push_state(base_url, {"counter": 1}, token=TOKEN) == {"counter": 1}
        assert pull_state(base_url, token=TOKEN) == {"counter": 1}
    finally:
        server.shutdown()
        server.server_close()
