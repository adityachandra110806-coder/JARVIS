"""CR-015 observation-source layer -- classification only.

Authorization
-------------
This standalone module produces raw events for the existing CR-013 ingress
boundary. Its sources are Tier 2: real local/development observations, NOT
production observations. It has zero application callers as commissioned.

Scope -- what this module is and is not
---------------------------------------
It implements no AUTHORITY, PLANNER OUTCOME, EXECUTE, or OBSERVE-RESULT stage,
response selection, or capability invocation. Submission ends at classification.
It imports and reuses core.recovery_executor.SystemctlHealthCheck unmodified;
callers inject SystemctlHealthCheck() rather than duplicating its probe logic.
No operational thresholds are invented: every threshold is a required
caller-supplied parameter, with no hardcoded policy default or configuration
loader. The subprocess timeout below bounds I/O, not an operational threshold.

Service state is in memory only and does not survive process restart. Calls to
an observer must be serialized by its caller. Inconclusive probes leave state
unchanged. All event timestamps are float Unix seconds; caller metadata passes
through unchanged for ingress validation. Certificate comparisons use UTC now.
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from core.event_ingress import IngressResult, ingest_event
from core.recovery_executor import SystemctlHealthCheck, _is_valid_service_name  # noqa: F401 -- SystemctlHealthCheck is a deliberate re-export (see tests/test_observation_sources.py::test_existing_systemctl_probe_and_validator_reused, which asserts sources.SystemctlHealthCheck is SystemctlHealthCheck), not dead code


def _raw_event(class_id, observed_inputs, source, observed_at, correlation_id):
    return {
        "class_id": class_id,
        "observed_inputs": observed_inputs,
        "source": source,
        "observed_at": observed_at,
        "correlation_id": correlation_id,
    }


@dataclass
class _ServiceState:
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    reported_degraded: bool = False


class ServiceHealthObserver:
    """Track independent service transitions, with no persistent state."""

    def __init__(
        self,
        health_check: Callable[[str], bool],
        consecutive_failure_threshold: int,
        consecutive_success_threshold: int,
    ) -> None:
        for threshold in (
            consecutive_failure_threshold, consecutive_success_threshold
        ):
            if type(threshold) is not int or threshold <= 0:
                raise ValueError("consecutive thresholds must be positive integers")
        self._health_check = health_check
        self._failure_threshold = consecutive_failure_threshold
        self._success_threshold = consecutive_success_threshold
        self._services: dict[str, _ServiceState] = {}

    def probe(
        self, service: str, *, probe_type: str = "systemctl", source: str,
        observed_at: float, correlation_id: str,
    ) -> Optional[dict]:
        """Return an event only on a fresh transition; unavailable means None."""
        if not _is_valid_service_name(service):
            return None
        try:
            healthy = self._health_check(service)
        except Exception:
            return None
        if type(healthy) is not bool:
            return None
        state = self._services.setdefault(service, _ServiceState())
        if healthy:
            state.consecutive_failures = 0
            state.consecutive_successes += 1
            if not state.reported_degraded or (
                state.consecutive_successes < self._success_threshold
            ):
                return None
            state.reported_degraded = False
            class_id = "service_health_recovered"
            count = {"consecutive_successes": state.consecutive_successes}
        else:
            state.consecutive_successes = 0
            state.consecutive_failures += 1
            if state.reported_degraded or (
                state.consecutive_failures < self._failure_threshold
            ):
                return None
            state.reported_degraded = True
            class_id = "service_health_degraded"
            count = {"consecutive_failures": state.consecutive_failures}
        return _raw_event(
            class_id,
            {"service_name": service, "probe_type": probe_type,
             **count, "last_probe_at": observed_at},
            source, observed_at, correlation_id,
        )


def _resource_event(percent, threshold, kind, name, source, observed_at, correlation_id):
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
        return None
    if not 0 <= threshold <= 100:
        return None
    if not 0 <= percent <= 100 or not percent >= threshold:
        return None
    return _raw_event(
        "resource_utilization_critical",
        {"resource_name": name, "resource_kind": kind, "current_value": percent,
         "threshold_value": threshold, "unit": "percent"},
        source, observed_at, correlation_id,
    )


def observe_disk_space(
    path, threshold_percent: float, *, resource_name: str, source: str,
    observed_at: float, correlation_id: str,
) -> Optional[dict]:
    """Observe used disk space on the volume containing path."""
    try:
        usage = shutil.disk_usage(path)
        percent = usage.used / usage.total * 100.0
    except Exception:
        return None
    return _resource_event(
        percent, threshold_percent, "disk_space", resource_name,
        source, observed_at, correlation_id,
    )


def _memory_percent() -> Optional[float]:
    if sys.platform == "win32":
        class MemoryStatusEx(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_uint32),
                ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(status)
        query = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        query.argtypes = [ctypes.POINTER(MemoryStatusEx)]
        query.restype = ctypes.c_int
        if not query(ctypes.byref(status)):
            return None
        return float(status.dwMemoryLoad)
    if sys.platform.startswith("linux"):
        values = {}
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                name, _, value = line.partition(":")
                if name in {"MemTotal", "MemAvailable"}:
                    amount, unit = value.split()
                    if unit != "kB" or name in values:
                        return None
                    values[name] = int(amount)
        total, available = values["MemTotal"], values["MemAvailable"]
        if total <= 0 or not 0 <= available <= total:
            return None
        return (total - available) / total * 100.0
    return None


def observe_memory_usage(
    threshold_percent: float, *, resource_name: str, source: str,
    observed_at: float, correlation_id: str,
) -> Optional[dict]:
    """Observe physical memory usage on Windows or Linux, if available."""
    try:
        percent = _memory_percent()
    except Exception:
        return None
    if percent is None:
        return None
    return _resource_event(
        percent, threshold_percent, "memory", resource_name,
        source, observed_at, correlation_id,
    )


def observe_certificate_expiry(
    certificate_path, warning_days: int, *, certificate_identifier: str,
    source: str, observed_at: float, correlation_id: str,
) -> Optional[dict]:
    """Read a local PEM's end date using the public OpenSSL command interface.

    Python's public ssl API has no general local PEM decoder. OpenSSL is a
    system-tool dependency, located with shutil.which, not a pip dependency.
    Only the first certificate in a PEM bundle is inspected; no trust check.
    """
    try:
        certificate = Path(certificate_path).resolve(strict=True)
        if not certificate.is_file():
            return None
        openssl = shutil.which("openssl")
        if openssl is None:
            return None
        result = subprocess.run(
            [openssl, "x509", "-enddate", "-noout", "-inform", "PEM",
             "-in", str(certificate)],
            stdin=subprocess.DEVNULL, capture_output=True, text=True,
            check=True, shell=False, timeout=10.0,
        )
        label, separator, value = result.stdout.strip().partition("=")
        if label != "notAfter" or not separator:
            return None
        expiry = datetime.strptime(value, "%b %d %H:%M:%S %Y GMT").replace(
            tzinfo=timezone.utc
        )
        days_remaining = (expiry - datetime.now(timezone.utc)).days
    except Exception:
        return None
    if not isinstance(warning_days, (int, float)) or isinstance(warning_days, bool):
        return None
    if days_remaining <= warning_days:
        return _raw_event(
            "certificate_expiry_imminent",
            {"certificate_identifier": certificate_identifier,
             "expires_at": expiry.timestamp(), "days_remaining": days_remaining},
            source, observed_at, correlation_id,
        )
    return None


def submit_observation(
    raw_event: Optional[dict], taxonomy: dict,
) -> Optional[IngressResult]:
    """Submit an available observation to classification, and stop there."""
    return ingest_event(raw_event, taxonomy) if raw_event is not None else None
