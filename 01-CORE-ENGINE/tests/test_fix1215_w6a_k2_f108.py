"""fix1215 W6a K2 items 32 (JV-MNT-856) and 33 (JV-BUG-2282): F-108 worker
release fence without an attempt ID, and numeric conversion failures at the
timeout and index boundaries."""

import io
import json
import sqlite3
import sys

import pytest

from core import bootstrap, f108_clock, f108_launcher, route_entrypoint
from core import f108_supervision as f108
from core.f108_supervision import UncertainDispatch


# ------------------------------------------------------------ JV-MNT-856
@pytest.mark.parametrize("attempt", [None, ""])
def test_mnt856_worker_without_attempt_id_is_refused(monkeypatch, attempt):
    monkeypatch.setenv("JARVIS_F108_WORKER", "1")
    if attempt is None:
        monkeypatch.delenv("JARVIS_F108_ATTEMPT", raising=False)
    else:
        monkeypatch.setenv("JARVIS_F108_ATTEMPT", attempt)
    with pytest.raises(UncertainDispatch):
        f108.assert_release()


def test_mnt856_ordinary_non_worker_path_unchanged(monkeypatch):
    monkeypatch.delenv("JARVIS_F108_WORKER", raising=False)
    monkeypatch.delenv("JARVIS_F108_ATTEMPT", raising=False)
    assert f108.assert_release() is None


# ------------------------------------------------------------ JV-BUG-2282
@pytest.fixture
def route(monkeypatch, capsys):
    monkeypatch.setattr(f108_clock, "sample", lambda: object())

    def no_runtime(*a, **k):
        raise AssertionError("Runtime() must not be built before the refusal")

    monkeypatch.setattr(bootstrap, "Runtime", no_runtime)

    def run(raw):
        monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
        rc = route_entrypoint.main()
        return rc, json.loads(capsys.readouterr().out)
    return run


def test_bug2282_huge_timeout_through_route_is_refused(route):
    rc, out = route('{"mission_id": "m", "step": {}, "dispatcher": {"timeout_seconds": %s}}'
                    % ("9" * 401))
    assert rc == 2
    assert out == {"status": "refused", "dispatched": False,
                   "reason": "invalid dispatcher timeout"}


@pytest.mark.parametrize("field,value", [("index", "null"), ("index", "NaN"),
                                         ("index", "Infinity"), ("index", "-Infinity"),
                                         ("index", "1e400"), ("total_steps", "null"),
                                         ("total_steps", "NaN"), ("total_steps", "Infinity")])
def test_bug2282_bad_index_at_parent_is_refused_before_admission(route, field, value):
    rc, out = route('{"mission_id": "m", "step": {}, "%s": %s}' % (field, value))
    assert rc == 2
    assert out == {"status": "refused", "dispatched": False, "reason": "invalid step index"}


@pytest.mark.parametrize("index", [None, float("nan"), float("inf")])
def test_bug2282_admit_conversion_raises_value_error_only(index):
    class Conn:
        def execute(self, sql):
            class R:
                def fetchone(self_inner):
                    return (f108.STORE_VERSION,)
            return R()

    deadline = object()
    orig = f108_clock.validate_deadline
    f108_clock.validate_deadline = lambda d: None
    try:
        with pytest.raises(ValueError):
            f108.admit(Conn(), "unused", {"mission_id": "m", "step": {}, "index": index},
                       deadline)
    finally:
        f108_clock.validate_deadline = orig


@pytest.mark.parametrize("index", [None, float("nan"), float("inf"), float("-inf")])
def test_bug2282_launcher_verifier_non_finite_index_is_not_verified(monkeypatch, tmp_path, index):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE attempts (attempt_id TEXT, state TEXT, request_json TEXT, "
                 "request_digest TEXT, result_json TEXT)")
    request = json.dumps({"mission_id": "m", "step": {}, "index": index})
    conn.execute("INSERT INTO attempts VALUES ('a', 'go', ?, 'd', 'r')", (request,))
    key = tmp_path / "f108_secrets"
    key.mkdir()
    (key / "a.key").write_bytes(b"k" * 32)
    monkeypatch.setattr(f108_launcher, "verify_result",
                        lambda *a: {"status": "terminal",
                                    "result": {"route": {"status": "dispatched"}}})
    assert f108_launcher.reconcile_terminal(conn, str(tmp_path), "a", None,
                                            lambda proc: True) is False
