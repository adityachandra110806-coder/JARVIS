"""CR-015 deterministic checks and real Tier 2 local integration evidence."""

from __future__ import annotations

import ast
import ctypes
import inspect
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, mock_open

import pytest

from core import observation_sources as sources
from core.event_ingress import IngressVerdict, ingest_event
from core.recovery_executor import SystemctlHealthCheck, _is_valid_service_name
from tests.cp13_test_support import TestExecutableBinding


ROOT = Path(__file__).resolve().parents[1]
META = {"source": "tier-2-local-test", "observed_at": 1788739200.0,
        "correlation_id": "cr015-test"}
OPENSSL = shutil.which("openssl")
REQUIRES_OPENSSL = pytest.mark.skipif(
    OPENSSL is None, reason="real certificate generation requires system openssl"
)
TOP_KEYS = {"class_id", "observed_inputs", "source", "observed_at", "correlation_id"}


@pytest.fixture
def taxonomy():
    return json.loads(
        (ROOT / "configs/operational_event_taxonomy.json").read_text(encoding="utf-8")
    )


def assert_known(event, taxonomy):
    assert event is not None
    assert set(event) == TOP_KEYS
    declared = next(item["observable_inputs"] for item in taxonomy["event_classes"]
                    if item["class_id"] == event["class_id"])
    assert set(event["observed_inputs"]) == set(declared)
    # Both calls are real: no patched ingress and no constructed result objects.
    direct = ingest_event(event, taxonomy)
    submitted = sources.submit_observation(event, taxonomy)
    assert direct.verdict is IngressVerdict.KNOWN, direct.reason
    assert submitted.verdict is IngressVerdict.KNOWN, submitted.reason
    assert submitted == direct
    assert dict(submitted.event_instance.observed_inputs) == event["observed_inputs"]


def probe(observer, service="alpha.service", **overrides):
    return observer.probe(service, **(META | overrides))


def test_service_transitions_and_exact_keys(taxonomy):
    health = Mock(side_effect=[True, False, False, False, False,
                              True, True, True, False, False, False])
    observer = sources.ServiceHealthObserver(health, 3, 2)
    assert probe(observer) is None
    assert probe(observer) is None
    assert probe(observer) is None
    degraded = probe(observer, probe_type="injected")
    assert degraded["class_id"] == "service_health_degraded"
    assert degraded["observed_inputs"] == {
        "service_name": "alpha.service", "probe_type": "injected",
        "consecutive_failures": 3, "last_probe_at": META["observed_at"],
    }
    assert_known(degraded, taxonomy)
    assert probe(observer) is None
    assert probe(observer) is None
    recovered = probe(observer)
    assert recovered["class_id"] == "service_health_recovered"
    assert recovered["observed_inputs"] == {
        "service_name": "alpha.service", "probe_type": "systemctl",
        "consecutive_successes": 2, "last_probe_at": META["observed_at"],
    }
    assert_known(recovered, taxonomy)
    assert probe(observer) is None
    assert probe(observer) is None
    assert probe(observer) is None
    assert probe(observer)["class_id"] == "service_health_degraded"
    assert health.call_count == 11


def test_service_never_degraded_never_reports_recovery():
    observer = sources.ServiceHealthObserver(Mock(return_value=True), 2, 2)
    assert all(probe(observer) is None for _ in range(5))


def test_service_opposite_results_reset_streaks():
    health = Mock(side_effect=[False, True, False, False, True, False, True, True])
    observer = sources.ServiceHealthObserver(health, 2, 2)
    events = [probe(observer) for _ in range(8)]
    assert [i for i, event in enumerate(events) if event is not None] == [3, 7]
    assert events[3]["observed_inputs"]["consecutive_failures"] == 2
    assert events[7]["observed_inputs"]["consecutive_successes"] == 2


def test_service_independent_counters():
    streams = {"alpha.service": iter([False, False, True, True]),
               "beta.service": iter([True, False, True, False, False, True, True])}
    observer = sources.ServiceHealthObserver(lambda name: next(streams[name]), 2, 2)
    assert probe(observer) is None
    assert probe(observer, "beta.service") is None
    assert probe(observer)["class_id"] == "service_health_degraded"
    assert probe(observer, "beta.service") is None
    assert probe(observer) is None
    assert probe(observer, "beta.service") is None
    assert probe(observer)["class_id"] == "service_health_recovered"
    assert probe(observer, "beta.service") is None
    assert probe(observer, "beta.service")["class_id"] == "service_health_degraded"
    assert probe(observer, "beta.service") is None
    assert probe(observer, "beta.service")["class_id"] == "service_health_recovered"


@pytest.mark.parametrize("invalid", ["", "--bad", "a/b", "a;echo bad", None, []])
def test_service_invalid_name_never_calls_probe_or_changes_state(invalid):
    health = Mock(return_value=False)
    observer = sources.ServiceHealthObserver(health, 2, 2)
    assert probe(observer) is None
    before = {name: vars(state).copy() for name, state in observer._services.items()}
    health.reset_mock()
    assert probe(observer, invalid) is None
    health.assert_not_called()
    assert {name: vars(state).copy() for name, state in observer._services.items()} == before
    assert probe(observer)["observed_inputs"]["consecutive_failures"] == 2


def test_service_exceptions_and_nonbool_are_inconclusive():
    health = Mock(side_effect=[RuntimeError("unavailable"), False, OSError("probe"),
                              None, False, True, RuntimeError("probe"), True])
    observer = sources.ServiceHealthObserver(health, 2, 2)
    assert probe(observer) is None
    assert observer._services == {}
    assert probe(observer) is None
    assert probe(observer) is None
    assert probe(observer) is None
    assert observer._services["alpha.service"].consecutive_failures == 1
    assert probe(observer)["class_id"] == "service_health_degraded"
    assert probe(observer) is None
    assert probe(observer) is None
    assert observer._services["alpha.service"].consecutive_successes == 1
    assert probe(observer)["class_id"] == "service_health_recovered"


@pytest.mark.parametrize("threshold", [0, -1, True, False, 1.5, "2", None])
@pytest.mark.parametrize("position", ["failure", "success"])
def test_service_rejects_non_positive_int_thresholds(threshold, position):
    values = (threshold, 2) if position == "failure" else (2, threshold)
    with pytest.raises(ValueError):
        sources.ServiceHealthObserver(Mock(), *values)


def test_existing_systemctl_probe_and_validator_reused(monkeypatch):
    assert sources.SystemctlHealthCheck is SystemctlHealthCheck
    assert sources._is_valid_service_name is _is_valid_service_name
    run = Mock(return_value=SimpleNamespace(returncode=3, stdout="inactive"))
    monkeypatch.setattr(subprocess, "run", run)
    observer = sources.ServiceHealthObserver(SystemctlHealthCheck(executable=TestExecutableBinding("systemctl")), 1, 1)
    assert probe(observer)["class_id"] == "service_health_degraded"
    assert run.call_args.args[0] == ["systemctl", "is-active", "--", "alpha.service"]


@pytest.fixture
def real_disk_event():
    event = sources.observe_disk_space(ROOT, 0.0, resource_name="worktree-volume", **META)
    assert event is not None
    print(f"REAL disk percent-used={event['observed_inputs']['current_value']!r}")
    return event


@pytest.fixture
def real_memory_event():
    event = sources.observe_memory_usage(0.0, resource_name="local-ram", **META)
    assert event is not None
    print(f"REAL memory percent-used={event['observed_inputs']['current_value']!r}")
    return event


@pytest.fixture
def real_certificate(tmp_path):
    certificate = tmp_path / "local certificate.pem"
    subprocess.run(
        [OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
         "-subj", "/CN=cr015.local", "-keyout", str(tmp_path / "key.pem"),
         "-out", str(certificate)],
        check=True, capture_output=True, text=True, shell=False, timeout=30,
        stdin=subprocess.DEVNULL,
    )
    return certificate


@pytest.fixture
def real_certificate_event(real_certificate):
    before = datetime.now(timezone.utc)
    event = sources.observe_certificate_expiry(
        real_certificate, 3650, certificate_identifier="local-test-cert", **META
    )
    after = datetime.now(timezone.utc)
    assert event is not None
    inputs = event["observed_inputs"]
    expiry = datetime.fromtimestamp(inputs["expires_at"], timezone.utc)
    assert (expiry - after).days <= inputs["days_remaining"] <= (expiry - before).days
    assert 1 <= inputs["days_remaining"] <= 2
    print(f"REAL certificate days_remaining={inputs['days_remaining']!r}; "
          f"expires_at={expiry.isoformat()}")
    return event


def test_real_disk_integration(real_disk_event, taxonomy):
    inputs = real_disk_event["observed_inputs"]
    assert 0 <= inputs["current_value"] <= 100
    assert inputs["resource_kind"] == "disk_space"
    assert inputs["threshold_value"] == 0.0 and inputs["unit"] == "percent"
    assert_known(real_disk_event, taxonomy)
    assert sources.observe_disk_space(ROOT, 100.1, resource_name="disk", **META) is None


@pytest.mark.parametrize("threshold", [-1, -0.1, 100.1])
@pytest.mark.parametrize("kind", ["disk", "memory"])
def test_resource_rejects_out_of_range_threshold(monkeypatch, threshold, kind):
    monkeypatch.setattr(sources.shutil, "disk_usage",
                        lambda path: SimpleNamespace(used=50, total=100))
    monkeypatch.setattr(sources, "_memory_percent", lambda: 50.0)
    if kind == "disk":
        observe = lambda value: sources.observe_disk_space(
            ROOT, value, resource_name="disk", **META)
    else:
        observe = lambda value: sources.observe_memory_usage(
            value, resource_name="ram", **META)
    assert observe(50)["observed_inputs"]["current_value"] == 50.0
    assert observe(threshold) is None


def test_disk_nonexistent_path(tmp_path):
    assert sources.observe_disk_space(
        tmp_path / "missing", 0.0, resource_name="disk", **META
    ) is None


def test_real_memory_integration(real_memory_event, taxonomy):
    inputs = real_memory_event["observed_inputs"]
    assert 0 <= inputs["current_value"] <= 100
    assert inputs["resource_kind"] == "memory"
    assert inputs["threshold_value"] == 0.0 and inputs["unit"] == "percent"
    assert_known(real_memory_event, taxonomy)
    assert sources.observe_memory_usage(100.1, resource_name="ram", **META) is None


@REQUIRES_OPENSSL
def test_real_certificate_integration(real_certificate_event, real_certificate, taxonomy):
    assert_known(real_certificate_event, taxonomy)
    assert sources.observe_certificate_expiry(
        real_certificate, -1, certificate_identifier="cert", **META
    ) is None


@pytest.mark.parametrize("malformed", [False, True], ids=["nonexistent", "malformed"])
def test_certificate_bad_path_or_file(tmp_path, malformed):
    certificate = tmp_path / "bad.pem"
    if malformed:
        certificate.write_text("not a PEM certificate", encoding="ascii")
    assert sources.observe_certificate_expiry(
        certificate, 3650, certificate_identifier="cert", **META
    ) is None


@pytest.mark.parametrize("problem", ["missing-binary", "failed", "timeout", "unparseable"])
def test_certificate_unavailable_or_bad_output(tmp_path, monkeypatch, problem):
    certificate = tmp_path / "input.pem"
    certificate.write_text("test subprocess boundary", encoding="ascii")
    monkeypatch.setattr(shutil, "which", lambda name: None if problem == "missing-binary" else "openssl")
    run = Mock(return_value=SimpleNamespace(stdout="notAfter=unparseable"))
    if problem == "failed":
        run.side_effect = subprocess.CalledProcessError(1, ["openssl"])
    if problem == "timeout":
        run.side_effect = subprocess.TimeoutExpired(["openssl"], 10)
    monkeypatch.setattr(subprocess, "run", run)
    assert sources.observe_certificate_expiry(
        certificate, 3650, certificate_identifier="cert", **META
    ) is None
    if problem == "missing-binary":
        run.assert_not_called()
    else:
        assert run.call_args.kwargs["shell"] is False
        assert run.call_args.kwargs["timeout"] > 0


@pytest.mark.parametrize("contents, expected", [
    ("MemTotal: 1000 kB\nMemAvailable: 250 kB\n", 75.0),
    ("MemTotal: 0 kB\nMemAvailable: 0 kB\n", None),
    ("MemTotal: 1000 kB\n", None),
    ("MemTotal: 1000 kB\nMemAvailable: 2000 kB\n", None),
    ("MemTotal: bad kB\nMemAvailable: 250 kB\n", None),
], ids=["valid", "zero-total", "missing-available", "impossible", "malformed"])
def test_linux_memory_parser(monkeypatch, contents, expected):
    monkeypatch.setattr(sources.sys, "platform", "linux")
    reader = mock_open(read_data=contents)
    monkeypatch.setattr("builtins.open", reader)
    event = sources.observe_memory_usage(0.0, resource_name="ram", **META)
    reader.assert_called_once_with("/proc/meminfo", encoding="ascii")
    if expected is None:
        assert event is None
    else:
        assert event["observed_inputs"]["current_value"] == expected


@pytest.mark.parametrize("available", [True, False])
def test_windows_memory_api_contract(monkeypatch, available):
    def query(pointer):
        status = pointer._obj
        assert status.dwLength == ctypes.sizeof(status) == 64
        status.dwMemoryLoad = 42
        return int(available)

    function = Mock(side_effect=query)
    loader = Mock(return_value=SimpleNamespace(GlobalMemoryStatusEx=function))
    monkeypatch.setattr(sources.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", loader, raising=False)
    event = sources.observe_memory_usage(42.0, resource_name="ram", **META)
    loader.assert_called_once_with("kernel32", use_last_error=True)
    assert function.restype is ctypes.c_int
    if available:
        assert event["observed_inputs"]["current_value"] == 42.0
    else:
        assert event is None


def test_memory_unsupported_platform_and_read_failure(monkeypatch):
    monkeypatch.setattr(sources.sys, "platform", "unsupported")
    assert sources.observe_memory_usage(0.0, resource_name="ram", **META) is None
    monkeypatch.setattr(sources.sys, "platform", "linux")
    monkeypatch.setattr("builtins.open", Mock(side_effect=OSError("unavailable")))
    assert sources.observe_memory_usage(0.0, resource_name="ram", **META) is None


@pytest.mark.parametrize("shape", [
    "degraded", "recovered", "disk", "memory",
    pytest.param("certificate", marks=REQUIRES_OPENSSL),
])
def test_all_five_shapes_real_ingress(shape, request, taxonomy):
    if shape in {"degraded", "recovered"}:
        observer = sources.ServiceHealthObserver(Mock(side_effect=[False, True]), 1, 1)
        event = probe(observer)
        if shape == "recovered":
            event = probe(observer)
    else:
        event = request.getfixturevalue(f"real_{shape}_event")
    assert_known(event, taxonomy)


def test_submit_unknown_class_and_none(taxonomy):
    event = {"class_id": "made_up_out_of_domain", "observed_inputs": {}, **META}
    assert sources.submit_observation(event, taxonomy).verdict is IngressVerdict.UNKNOWN
    # An unusable taxonomy proves the None branch does not attempt ingress.
    assert sources.submit_observation(None, None) is None


def test_no_action_vocabulary_in_module_source():
    source = inspect.getsource(sources)
    forbidden = [
        "RECOVER", "NOTIFY", "RECORD", "ESCALATE", "PROPOSE_ACTION",
        "NO_ACTION_WARRANTED", "ESCALATE_UNDEFINED", "MissionRunner",
        "RecoveryGuard", "RecoveryAuthorizer", "AutonomyDial", "KillSwitch",
        "ScopeGuard", "AuditLog", "IdempotencyLedger", "continuous_cycle", "a5_gate",
    ]
    assert not [word for word in forbidden if word in source]


def test_no_forbidden_imports_in_module_ast():
    forbidden = {
        "core.safety", "core.autonomy", "security.scope_guard", "core.audit_log",
        "core.recovery_authorization", "infrastructure.guards", "core.mission_runner",
        "core.route_entrypoint", "core.continuous_cycle", "core.a5_gate",
    }
    imports = set()
    for node in ast.walk(ast.parse(inspect.getsource(sources))):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imports.add(node.module)
            imports.update(f"{node.module}.{alias.name}" for alias in node.names)
    assert not {name for name in imports for banned in forbidden
                if name == banned or name.startswith(banned + ".")}


@pytest.mark.parametrize("threshold", ["50", True, False])
@pytest.mark.parametrize("observer", ["disk", "memory"])
def test_resource_invalid_threshold_fails_closed(tmp_path, monkeypatch, threshold, observer):
    if observer == "disk":
        monkeypatch.setattr(shutil, "disk_usage", lambda path: SimpleNamespace(used=50, total=100))
        assert sources.observe_disk_space(
            tmp_path, threshold, resource_name="disk", **META
        ) is None
    else:
        monkeypatch.setattr(sources, "_memory_percent", lambda: 50.0)
        assert sources.observe_memory_usage(
            threshold, resource_name="ram", **META
        ) is None


@REQUIRES_OPENSSL
@pytest.mark.parametrize("warning_days", ["3650", True, False])
def test_certificate_invalid_threshold_fails_closed(
    real_certificate_event, real_certificate, warning_days,
):
    assert real_certificate_event is not None
    assert sources.observe_certificate_expiry(
        real_certificate, warning_days, certificate_identifier="cert", **META
    ) is None
