"""Shared R1 test doubles (WP-C): an in-process state writer behind a fake
transport, and a scripted transport that answers verbs with crafted results.
Hermetic on Windows and Linux (emulated protocol-2 store of
tests/_cp0708_service_worker.py)."""

import io
from pathlib import Path

from core import safety_binding as binding
from core import state_protocol as sp
from core import state_writer as sw
from core.audit_log import AuditLog
from core.autonomy import AutonomyDial
from core.idempotency import IdempotencyLedger
from core.state_client import StateClient, TransportError
from tests._cp0708_service_worker import (
    DAEMON_UID,
    INSTALLATION_ID,
    READER_UID,
    STORE_GID,
    setup_enrollment,
)

READER_PID = 4343


class FakeSupervisor:
    def __init__(self, verdict=True):
        self.verdict = verdict
        self.calls = 0

    def check(self):
        self.calls += 1
        return self.verdict


class InProcessTransport:
    """exchange() hands the raw request to a real StateWriter.handle() as the
    manifest reader peer and returns the writer's raw reply. ``drop`` names
    verbs whose reply is lost (the writer still applied the request)."""

    def __init__(self, writer, *, drop=()):
        self.writer = writer
        self.drop = set(drop)
        self.sent = []

    def exchange(self, socket_name, raw, timeout):
        _, verb, args = sp.decode_request(raw)
        self.sent.append((socket_name, verb, args))
        peer = sw.Peer(READER_UID, READER_PID, (READER_PID, READER_UID, READER_UID))
        reply = self.writer.handle(socket_name, raw, peer)
        if verb in self.drop:
            raise TransportError("TIMEOUT", "reply dropped by test")
        return reply


class ScriptedTransport:
    """handler(verb, args) -> result dict, or raises TransportError, or returns
    ("ERR", code) for a refusal reply. Records (socket, verb, args)."""

    def __init__(self, handler):
        self.handler = handler
        self.sent = []

    def exchange(self, socket_name, raw, timeout):
        rid, verb, args = sp.decode_request(raw)
        self.sent.append((socket_name, verb, args))
        out = self.handler(verb, args)
        if type(out) is tuple and out and out[0] == "ERR":
            return sp.encode_reply(rid, False, None, out[1])
        return sp.encode_reply(rid, True, out, None)


class Writer:
    """A real StateWriter over tmp stores (emulated protocol-2 enrollment)."""

    def __init__(self, tmp_path, monkeypatch, *, enroll=True):
        tmp_path = Path(tmp_path)
        if enroll:
            self.db, self.halt = setup_enrollment(tmp_path / "safety" / "jarvis_safety.db",
                                                  tmp_path / "etc" / "HALT", monkeypatch,
                                                  protocol=2)
        self.binding = binding.load_binding()
        self.state = tmp_path / "state"
        self.state.mkdir(parents=True, exist_ok=True)
        self.paths = sw.StatePaths(str(self.state))
        self.audit = AuditLog(self.paths.audit)
        self.autonomy = AutonomyDial(self.paths.autonomy)
        self.ledger = IdempotencyLedger(self.paths.ledger)
        self.log = io.StringIO()
        self.writer = sw.StateWriter(self.binding, self.paths, self.audit, self.autonomy,
                                     self.ledger, FakeSupervisor(),
                                     refusal_log=sw.RefusalLog(self.log), boot_id="boot", pid=99)
        self.transport = InProcessTransport(self.writer)
        self.client = StateClient(DAEMON_UID, STORE_GID, transport=self.transport)

    def close(self):
        self.ledger.close()
        self.audit.close()


def status_result(echo_nonce, bound, **overrides):
    result = {
        "nonce": echo_nonce, "protocol": 2, "installation_id": bound.installation_id,
        "manifest_sha256": bound.digest, "binding_verified": True, "binding_detail": None,
        "restart_block": "ABSENT",
        "db": {"ok": True, "epoch": 1, "phase": "ACTIVE", "switch": "ARMED"},
        "witness": {"ok": True, "epoch": 1, "state": "ARMED"},
        "writer_latched": False, "writer_latch_reason": None, "writer_pid": 99, "boot_id": "boot",
    }
    result.update(overrides)
    return result


__all__ = ["DAEMON_UID", "STORE_GID", "READER_UID", "INSTALLATION_ID", "Writer",
           "ScriptedTransport", "InProcessTransport", "status_result", "FakeSupervisor"]
