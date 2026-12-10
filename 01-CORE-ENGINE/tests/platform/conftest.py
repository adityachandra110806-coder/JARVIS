"""Shared tests/platform fixtures.

``b6_binding`` is TEST-ONLY (see tests/platform/_b6_test_binding.py): it gives a test a verified,
emulated B6 safety binding for one disposable (db, halt) layout, exactly as #83's own tests do via
tests/_cp0708_service_worker.enroll_runtime. Without B6 code in the tree it is a no-op.
"""
import pytest

from tests.platform._b6_test_binding import enroll_test_binding


@pytest.fixture
def b6_binding(monkeypatch):
    """TEST-ONLY: call ``b6_binding(db, halt)`` before building a Runtime/KillSwitch on those paths."""
    return lambda db, halt: enroll_test_binding(db, halt, monkeypatch)
