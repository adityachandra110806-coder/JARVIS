"""Regression evidence for the September 11 review; no external services."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.error
import urllib.request

import pytest

from core.audit_log import AuditLog
from core.campaign_state import CampaignStateStore
from core.recovery_authorization import BlastRadius, RecoveryAuthorizer, RecoveryVerdict
from core.persistent_recovery_authorizer import PersistentRecoveryAuthorizer
from core.route_entrypoint import FixedApprover, approval_digest
from core.objective_selector import load_objectives


@pytest.mark.parametrize("value", ["false", "deny", 1, [True], {"yes": True}, None, False])
def test_only_literal_true_can_approve(value):
    step = {"step_id": "s1", "action": "delete_file", "args": {"path": "one"}}
    approver = FixedApprover(value, "decision", "s1", 0, "operator", mission_id="mission",
                             content_digest=approval_digest("mission", 0, step))
    assert approver(step, [])[0] is False


def test_approval_cannot_follow_changed_content_or_mission():
    # JV-SEC-102: a payload approval can only answer the tier <= 2 recovery ask, so the content
    # and mission binding is exercised on that shape (the assertions are unchanged).
    step = {"step_id": "s1", "action": "restart", "args": {"path": "one"},
            "service": "widget-svc", "risk_tier": 2}
    digest = approval_digest("mission", 0, step)
    approver = FixedApprover(True, "yes", "s1", 0, "operator", mission_id="mission", content_digest=digest)
    assert approver(step, [])[0] is True
    assert approver({**step, "args": {"path": "two"}}, [])[0] is False
    other = FixedApprover(True, "yes", "s1", 0, "operator", mission_id="other", content_digest=digest)
    assert other(step, [])[0] is False
    legacy = FixedApprover(True, "yes", "s1", 0, "operator")
    assert legacy(step, [])[0] is False


@pytest.mark.parametrize("service", ["postgresql.service", "jarvis.service", "vault.service", "postgresql@main.service"])
def test_service_units_cannot_escape_permanent_denial(service):
    auth = RecoveryAuthorizer(pre_authorized={service})
    assert auth.authorize(service).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.reserve_recovery(service, require_auto=False).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.state()["recoveries_in_window"] == 0


# Owner Decision 46 (2026-12-11): every `jarvis` / `jarvis-*` unit is permanently denied for
# auto-recovery, whatever JARVIS_AUTORECOVER_SERVICES or from_config() lists.
_SELF_UNITS = [
    "jarvis-platform.service", "jarvis-interlock.service", "jarvis-platform@x", "jarvis",
    "JARVIS-x", "jarvis-platform", "jarvis-platform-compose.service",
    "jarvis-reconciliation-sweep.service", "jarvis-halt-alert@HALT.service", "jarvis-daemon",
    "jarvis-audit", "jarvis@x.service", "jarvis:replica", "jarvis-platform:replica",
    "Jarvis-Platform.SERVICE", "  jarvis-platform.service  ", "jarvis-platform.service.service",
    "jarvis-platform.service@x", "jarvis.service@x", "jarvis.timer", "jarvis-nightshift.timer",
    "jarvis-",
]


@pytest.mark.parametrize("service", _SELF_UNITS)
@pytest.mark.parametrize("require_auto", [True, False])
def test_decision_46_jarvis_units_are_denied_even_when_pre_authorized(service, require_auto):
    auth = RecoveryAuthorizer(pre_authorized={service, "nginx"})
    verdict = auth.authorize(service)
    assert verdict.verdict is RecoveryVerdict.FORBIDDEN and verdict.risk_tier == 3
    assert not verdict.may_act_unattended
    assert "permanent deny list" in verdict.reason
    assert auth.reserve_recovery(service, require_auto=require_auto).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.state()["recoveries_in_window"] == 0


@pytest.mark.parametrize("service", _SELF_UNITS)
def test_decision_46_jarvis_units_are_denied_through_from_config(service):
    auth = RecoveryAuthorizer.from_config([{"service": service, "auto_recover": True}])
    assert auth.authorize(service).verdict is RecoveryVerdict.FORBIDDEN


@pytest.mark.parametrize("service", _SELF_UNITS)
def test_decision_46_jarvis_units_are_denied_by_the_persistent_authorizer(tmp_path, service):
    store = CampaignStateStore(str(tmp_path / "state.db"))
    try:
        auth = PersistentRecoveryAuthorizer(store, "global", pre_authorized={service})
        assert auth.authorize(service).verdict is RecoveryVerdict.FORBIDDEN
        assert auth.reserve_recovery(service, require_auto=False).verdict is RecoveryVerdict.FORBIDDEN
        assert auth.state()["recoveries_in_window"] == 0
    finally:
        store.close()


@pytest.mark.parametrize("service", [
    "nginx", "nginx.service", "demo-web@1.service", "NGINX",
    # not JARVIS units: the rule is `jarvis` or `jarvis-*`, not any name containing the word
    "jarvisx", "jarvis_tools", "myjarvis", "my-jarvis-proxy", "notjarvis-platform",
])
def test_decision_46_other_services_are_still_auto_approved_when_pre_authorized(service):
    auth = RecoveryAuthorizer(pre_authorized={service})
    verdict = auth.authorize(service)
    assert verdict.verdict is RecoveryVerdict.AUTO_APPROVED and verdict.risk_tier == 2
    # and still need pre-authorization: absence is not consent
    assert RecoveryAuthorizer().authorize(service).verdict is RecoveryVerdict.REQUIRES_APPROVAL


@pytest.mark.parametrize("service", ["vault.service.service", "postgresql.service.service.service"])
@pytest.mark.parametrize("require_auto", [True, False])
def test_repeated_service_suffixes_cannot_escape_permanent_denial(service, require_auto):
    auth = RecoveryAuthorizer(pre_authorized={service.upper()})
    assert auth.authorize(service).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.reserve_recovery(service, require_auto=require_auto).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.state()["recoveries_in_window"] == 0


@pytest.mark.parametrize("service", [
    "vault .service.service",
    "vault. service.service",
    "vault.service\u00a0.service",
    "vault..service.service",
    "vault.service.service.",
])
@pytest.mark.parametrize("require_auto", [True, False])
def test_malformed_service_suffixes_cannot_charge_recovery_budget(service, require_auto):
    # Config matching is normalized, not byte-for-byte.
    auth = RecoveryAuthorizer(pre_authorized={service.upper()})
    assert auth.authorize(service).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.state()["recoveries_in_window"] == 0
    assert auth.reserve_recovery(service, require_auto=require_auto).verdict is RecoveryVerdict.FORBIDDEN
    assert auth.state()["recoveries_in_window"] == 0
    assert auth.state()["distinct_services_in_window"] == []


@pytest.mark.parametrize("require_auto", [True, False])
def test_well_formed_service_can_reserve_recovery(require_auto):
    service = "demo-api@blue.service"
    auth = RecoveryAuthorizer(pre_authorized={service.upper()})
    assert auth.authorize(service).verdict is RecoveryVerdict.AUTO_APPROVED
    assert auth.state()["recoveries_in_window"] == 0
    assert auth.reserve_recovery(service, require_auto=require_auto).verdict is RecoveryVerdict.AUTO_APPROVED
    assert auth.state()["recoveries_in_window"] == 1
    assert auth.state()["distinct_services_in_window"] == ["demo-api@blue"]


@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, [], {}])
def test_objective_source_rejects_non_boolean_eligibility(tmp_path, value):
    path = tmp_path / "objectives.json"
    path.write_text(json.dumps({"objectives": [{"objective_id": "one", "eligible": value}]}))
    with pytest.raises(ValueError, match="boolean"):
        load_objectives(str(path))


def test_malformed_eligibility_withholds_a_previously_claimed_objective(tmp_path):
    from core.a5_gate import evaluate_cycle, A5GateVerdict
    from core.decision_ledger import DecisionLedger
    ledger = DecisionLedger(str(tmp_path / "decisions.db"))
    cs = CampaignStateStore(str(tmp_path / "campaign.db"))
    source = tmp_path / "objectives.json"
    source.write_text('{"objectives": [{"objective_id": "one", "eligible": "false"}]}')
    try:
        claim = ledger.propose("a1-claim:one", {"objective_id": "one"})
        ledger.commit(claim.decision_key)
        assert evaluate_cycle(ledger, cs, "one", str(source)).verdict is A5GateVerdict.WITHHELD
    finally:
        ledger.close()
        cs.close()


@pytest.mark.parametrize("timeout", [True, float("nan"), float("inf")])
def test_invalid_fetch_timeouts_are_rejected_before_network(timeout):
    from capabilities.research import fetch_and_extract, ResearchError
    with pytest.raises(ResearchError, match="timeout"):
        fetch_and_extract("http://example.invalid", timeout=timeout)


def test_scheduler_rejects_past_time_without_calling_os(monkeypatch):
    from capabilities import scheduling
    import datetime
    class Clock(datetime.datetime):
        @classmethod
        def now(cls):
            return cls(2026, 9, 11, 12, 0)
    monkeypatch.setattr(scheduling.datetime, "datetime", Clock)
    monkeypatch.setattr(scheduling.subprocess, "run", lambda *a, **k: pytest.fail("OS scheduler must not be called"))
    with pytest.raises(scheduling.SchedulingError, match="not in the future"):
        scheduling.create_one_shot_task("test", "test-command", "11:59")


def test_sync_refuses_startup_without_a_token(monkeypatch):
    from capabilities.cross_device_sync import _make_handler, SyncError
    monkeypatch.delenv("JARVIS_SYNC_TOKEN", raising=False)
    with pytest.raises(SyncError, match="TOKEN"):
        _make_handler({}, threading.Lock())


def test_sync_does_not_forward_credentials_on_redirect():
    from capabilities.cross_device_sync import pull_state, SyncError
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(302)
            self.send_header("Location", "/different-destination")
            self.end_headers()
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with pytest.raises(SyncError, match="redirect"):
            pull_state(f"http://127.0.0.1:{server.server_port}", token="x" * 32)
        assert requests == ["/state"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(2)


def test_recovery_budget_survives_process_death_before_dispatch(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    db_path = str(tmp_path / "crash-budget.db")
    script = """
import os, sys
from core.campaign_state import CampaignStateStore
from core.persistent_recovery_authorizer import PersistentRecoveryAuthorizer
from core.recovery_authorization import BlastRadius, RecoveryVerdict
cs = CampaignStateStore(sys.argv[1])
auth = PersistentRecoveryAuthorizer(cs, 'global', pre_authorized={'alpha', 'beta'},
    radius=BlastRadius(max_total_recoveries_per_window=1))
assert auth.reserve_recovery('alpha').verdict is RecoveryVerdict.AUTO_APPROVED
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, db_path],
                   cwd=str(Path(__file__).resolve().parents[1]), check=True, timeout=15)
    cs = CampaignStateStore(db_path)
    try:
        auth = PersistentRecoveryAuthorizer(cs, "global", pre_authorized={"alpha", "beta"},
            radius=BlastRadius(max_total_recoveries_per_window=1))
        assert auth.reserve_recovery("beta").verdict is RecoveryVerdict.REQUIRES_APPROVAL
        assert len(cs.read("global").payload["events"]) == 1
    finally:
        cs.close()


def test_omitted_resource_does_not_escape_explicit_byte_limit(tmp_path):
    from core.executor import execute_plan, ExecutionOutcome, SANDBOX_RESOURCE_NAME
    from core.idempotency import IdempotencyLedger
    from tests.test_a3_bounded_execution import _custom_case
    envelope, state, plan = _custom_case("sandbox_slot_a")
    envelope = replace(envelope, resource_limits=((SANDBOX_RESOURCE_NAME, 1),))
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    ledger = IdempotencyLedger(str(tmp_path / "ledger.db"))
    try:
        result = execute_plan(ledger, "run", plan.objective_id, envelope, state, plan, str(sandbox))
        assert result.outcome is ExecutionOutcome.REJECTED
        assert list(sandbox.iterdir()) == []
    finally:
        ledger.close()


@pytest.mark.parametrize("persistent", [False, True])
def test_two_services_cannot_reserve_the_same_global_allowance(tmp_path, persistent):
    db = str(tmp_path / "budget.db")
    CampaignStateStore(db).close()
    radius = BlastRadius(max_distinct_services_per_window=1, max_total_recoveries_per_window=1)
    shared = RecoveryAuthorizer(pre_authorized={"alpha", "beta"}, radius=radius)
    barrier = threading.Barrier(2, timeout=5)

    def reserve(service):
        cs = CampaignStateStore(db) if persistent else None
        auth = PersistentRecoveryAuthorizer(cs, "global", pre_authorized={"alpha", "beta"}, radius=radius) if cs else shared
        try:
            barrier.wait()
            return auth.reserve_recovery(service).verdict
        finally:
            if cs:
                cs.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, ["alpha", "beta"]))
    assert results.count(RecoveryVerdict.AUTO_APPROVED) == 1
    assert results.count(RecoveryVerdict.REQUIRES_APPROVAL) == 1
    if persistent:
        cs = CampaignStateStore(db)
        try:
            restarted = PersistentRecoveryAuthorizer(cs, "global", pre_authorized={"alpha", "beta"}, radius=radius)
            assert restarted.authorize("alpha").verdict is RecoveryVerdict.REQUIRES_APPROVAL
            assert len(cs.read("global").payload["events"]) == 1
        finally:
            cs.close()


def test_audit_verification_waits_for_checkpoint_and_database_commit(tmp_path):
    writer = AuditLog(str(tmp_path / "audit.db"))
    checkpoint_written = threading.Event()
    release_writer = threading.Event()
    verifier_started = threading.Event()
    original = writer._append_checkpoint

    def pause(*args):
        original(*args)
        checkpoint_written.set()
        assert release_writer.wait(5)

    writer._append_checkpoint = pause

    def append():
        try:
            writer.record_intent("test", "operator", "probe", {})
        finally:
            writer.close()

    def verify():
        reader = AuditLog(writer.db_path)
        try:
            verifier_started.set()
            return reader.verify_chain()
        finally:
            reader.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            writing = pool.submit(append)
            assert checkpoint_written.wait(5)
            checking = pool.submit(verify)
            assert verifier_started.wait(5)
            try:
                time.sleep(0.1)
                assert not checking.done(), "verification observed the uncommitted checkpoint"
            finally:
                release_writer.set()
            writing.result(timeout=5)
            assert checking.result(timeout=5)["intact"] is True
    finally:
        release_writer.set()
        writer.close()


def test_unschedule_only_accepts_tasks_created_by_this_dispatcher(tmp_path, monkeypatch):
    from capabilities import local_dispatcher as module
    monkeypatch.setenv("JARVIS_ENABLE_LOCAL_EXECUTION", "1")
    app = tmp_path / "app"
    work = app / "workspace"
    work.mkdir(parents=True)
    dispatcher = module.LocalDispatcher(str(work), str(app), str(tmp_path / "memory.db"), "test")
    tasks = {"unrelated"}
    deleted = []
    monkeypatch.setattr(module, "task_exists", lambda name: name in tasks)
    monkeypatch.setattr(module, "create_one_shot_task", lambda name, *args: tasks.add(name))
    monkeypatch.setattr(module, "delete_task", lambda name: deleted.append(name))
    for name in ("unrelated", "*", "missing"):
        with pytest.raises(module.LocalDispatchError):
            dispatcher({"action": "unschedule_task", "args": {"task_name": name}})
    assert deleted == []
    dispatcher({"action": "schedule_task", "args": {"task_name": "owned", "command": "test", "start_time_hhmm": "23:59"}})
    dispatcher({"action": "unschedule_task", "args": {"task_name": "owned"}})
    assert deleted == ["owned"]


def test_sync_requires_authentication_for_reads_and_writes():
    from capabilities.cross_device_sync import _make_handler, pull_state, push_state
    token = "test-token-" + "x" * 32
    state = {"counter": 0}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state, threading.Lock(), token))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        for body in (None, b'{"counter": 999}'):
            request = urllib.request.Request(url + "/state", data=body)
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=2)
            assert error.value.code == 401
        assert state["counter"] == 0
        assert pull_state(url, token=token)["counter"] == 0
        assert push_state(url, {"counter": 1}, token=token)["counter"] == 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(2)


def test_video_exact_frame_limit_is_accepted(tmp_path):
    pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
    pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")
    from capabilities.video_understanding import synthesize_test_video, analyze_video, VideoUnderstandingError
    path = str(tmp_path / "motion.mp4")
    synthesize_test_video(path, n_frames=3)
    assert analyze_video(path, max_frames=3).frame_count == 3
    with pytest.raises(VideoUnderstandingError, match="max_frames"):
        analyze_video(path, max_frames=2)


@pytest.mark.parametrize("mode", ["headers", "redirects", "empty"])
def test_total_fetch_timeout_includes_headers_redirects_and_empty_response(mode):
    from capabilities.research import fetch_and_extract, ResearchError
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            try:
                if mode == "headers":
                    for part in (b"HTTP/1.0 200 OK\r\n", b"X-Slow: a", b"a", b"a", b"a", b"\r\n\r\n"):
                        self.wfile.write(part)
                        self.wfile.flush()
                        time.sleep(0.15)
                elif mode == "redirects":
                    time.sleep(0.15)
                    self.send_response(302)
                    self.send_header("Location", self.path + "x")
                    self.end_headers()
                else:
                    time.sleep(0.7)
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        started = time.monotonic()
        with pytest.raises(ResearchError):
            fetch_and_extract(f"http://127.0.0.1:{server.server_port}/", timeout=0.4, allow_private_networks=True)
        assert time.monotonic() - started < 0.9
    finally:
        server.shutdown()
        server.server_close()
        worker.join(2)
