"""JV-SEC-1202 (COUNCIL-fix1215-w6c item 5): a second, test-local barrier for non-live tests
whose only protection against a real network request or a real process launch is the control
under test (an SSRF check, an argument check).

``io_guard`` replaces, for one test, the socket connect boundary (``socket.socket.connect``,
``connect_ex`` and ``socket.create_connection``) and the process boundary (``subprocess.Popen``,
which ``subprocess.run`` uses, plus ``os.system`` and ``os.startfile``) with stubs that record the
attempt and raise ``GuardTripped``. ``GuardTripped`` is a BaseException, so a product
``except Exception`` handler or a ``pytest.raises(SomeError)`` cannot swallow it: if the control
under test regresses, the test fails without anything leaving the process.
"""
import os
import socket
import subprocess

import pytest


class GuardTripped(BaseException):
    """A guarded non-live test reached a real network or process boundary."""


def install(monkeypatch):
    """Install the guards on ``monkeypatch``; return the list that records every attempt."""
    attempts = []

    def trip(kind):
        def stub(*args, **kwargs):
            attempts.append((kind, args[1:] if kind.startswith("socket.socket") else args))
            raise GuardTripped(f"JV-SEC-1202 guard: {kind} attempted in a non-live test")
        return stub

    monkeypatch.setattr(socket.socket, "connect", trip("socket.socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", trip("socket.socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", trip("socket.create_connection"))
    monkeypatch.setattr(subprocess, "Popen", trip("subprocess.Popen"))
    monkeypatch.setattr(os, "system", trip("os.system"))
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", trip("os.startfile"))
    return attempts


@pytest.fixture
def io_guard(monkeypatch):
    """Use on a non-live test: no real connection and no process launch can happen."""
    attempts = install(monkeypatch)
    yield attempts
    assert attempts == [], f"JV-SEC-1202 guard tripped: {attempts}"
