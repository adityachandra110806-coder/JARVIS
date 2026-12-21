"""JV-REL-851 (COUNCIL-fix1215-w3 item 13): finite, bounded recovery timeouts.

The reconciliation sweep releases a recovery claim older than
RECONCILIATION_GRACE_SECONDS (90 s). The action timeout and the post-action
probe timeout must therefore be finite, positive and, together with a 10 s
margin, strictly inside that grace. Invalid configuration is refused with
exit 3 before anything is dispatched (route wiring), and the recovery
constructors refuse non-finite values on their own.

Bounded timeouts do not by themselves prove that a claim holder has exited;
claim renewal is deferred (COUNCIL-fix1215-w0 item 13).
"""
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import f108_supervision as f108
from core import route_entrypoint
from core.recovery_executor import RecoveryExecutor, SystemctlHealthCheck
from infrastructure.persistent_guards import RECONCILIATION_GRACE_SECONDS
from tests.test_bootstrap import (  # noqa: F401  (pytest fixtures)
    RESOURCE_EVENTS, _raw, controlled_preflight, env, events, run_route,
)

CODE = "INVALID_RECOVERY_TIMEOUT"
NAN, INF = float("nan"), float("inf")

_BAD = [
    ({"timeout_seconds": NAN}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": INF}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": -INF}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": 1e9}, ["recovery.timeout_seconds", "recovery.health_check_timeout_seconds"]),  # oversized: combined bound
    ({"timeout_seconds": 0}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": True}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": "30"}, ["recovery.timeout_seconds"]),
    ({"timeout_seconds": None}, ["recovery.timeout_seconds"]),
    ({"health_check_timeout_seconds": NAN}, ["recovery.health_check_timeout_seconds"]),
    ({"health_check_timeout_seconds": INF}, ["recovery.health_check_timeout_seconds"]),
    ({"health_check_timeout_seconds": 1e9}, ["recovery.timeout_seconds", "recovery.health_check_timeout_seconds"]),
    ({"timeout_seconds": 85.0, "health_check_timeout_seconds": 10.0},
     ["recovery.timeout_seconds", "recovery.health_check_timeout_seconds"]),
    # boundary: 70 + 10 + 10 s margin == 90 s grace is NOT strictly inside it
    ({"timeout_seconds": 70.0, "health_check_timeout_seconds": 10.0},
     ["recovery.timeout_seconds", "recovery.health_check_timeout_seconds"]),
    ({"timeout_seconds": 75.0},   # with the 10 s probe default
     ["recovery.timeout_seconds", "recovery.health_check_timeout_seconds"]),
]

_GOOD = [
    {},
    {"timeout_seconds": 30.0, "health_check_timeout_seconds": 10.0},
    {"timeout_seconds": 30, "health_check_timeout_seconds": 10},
    {"timeout_seconds": 69.5, "health_check_timeout_seconds": 10.0},   # 89.5 < 90
]


def test_grace_constant_is_the_one_the_sweep_uses():
    assert RECONCILIATION_GRACE_SECONDS == 90.0
    assert route_entrypoint.RECOVERY_TIMEOUT_MARGIN_SECONDS == 10.0


@pytest.mark.parametrize("recovery,fields", _BAD)
def test_route_refuses_nonfinite_or_overlong_recovery_timeout(recovery, fields, env, events,
                                                               monkeypatch, capsys):
    controlled_preflight(monkeypatch, events)
    step = {"step_id": "s1", "action": "restart", "service": "widget-svc"}
    rc, out = run_route(monkeypatch, capsys, _raw({"step": step, "recovery": recovery}))
    assert rc == 3
    assert json.loads(out) == {"error": {"code": CODE, "fields": fields}, "dispatched": False}
    order = [e for e in events if e not in RESOURCE_EVENTS]
    assert order == ["runtime_attempt", "preflight", "validate"]   # nothing admitted or dispatched
    assert not (Path(os.environ["JARVIS_DATA"]) / f108.DB_NAME).exists()


@pytest.mark.parametrize("recovery", _GOOD)
def test_route_accepts_bounded_recovery_timeouts(recovery, env, events, monkeypatch, capsys):
    controlled_preflight(monkeypatch, events)
    rc, out = run_route(monkeypatch, capsys, _raw({"recovery": recovery}))
    # Passes validation and reaches the attempt-store boundary (no store in scratch data).
    assert rc == 9 and json.loads(out)["status"] == "uncertain"
    order = [e for e in events if e not in RESOURCE_EVENTS]
    assert order == ["runtime_attempt", "preflight", "validate", "store_connect"]


@pytest.mark.parametrize("recovery,fields", _BAD)
def test_validate_executable_payload_refuses(recovery, fields):
    with pytest.raises(route_entrypoint.PayloadExecutableConfigError) as caught:
        route_entrypoint._validate_executable_payload({"recovery": recovery})
    assert caught.value.code == CODE and caught.value.fields == fields


@pytest.mark.parametrize("recovery", _GOOD + [None])
def test_validate_executable_payload_accepts(recovery):
    route_entrypoint._validate_executable_payload({"recovery": recovery})


@pytest.mark.parametrize("bad", [NAN, INF, -INF, 0, -1.0, True, None, "30"])
def test_recovery_constructors_refuse_nonfinite_timeouts(bad):
    with pytest.raises(ValueError):
        RecoveryExecutor(timeout_seconds=bad)
    with pytest.raises(ValueError):
        SystemctlHealthCheck(timeout_seconds=bad)


@pytest.mark.parametrize("bad", [NAN, INF, 1e9])
def test_route_builders_refuse_nonfinite_or_overlong(bad):
    rt = SimpleNamespace(systemctl_executable=None)
    with pytest.raises(route_entrypoint.PayloadExecutableConfigError):
        route_entrypoint.build_recovery_executor(rt, {"timeout_seconds": bad})
    with pytest.raises(route_entrypoint.PayloadExecutableConfigError):
        route_entrypoint.build_health_check(rt, {"health_check_timeout_seconds": bad})


def test_accepted_defaults_30_and_10():
    rt = SimpleNamespace(systemctl_executable=None)
    assert route_entrypoint.build_recovery_executor(rt, None).timeout_seconds == 30.0
    assert route_entrypoint.build_health_check(rt, None).timeout_seconds == 10.0
    assert math.isfinite(RecoveryExecutor().timeout_seconds)
    assert SystemctlHealthCheck(timeout_seconds=10).timeout_seconds == 10
