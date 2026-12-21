"""A3 bounded-execution gates, persistence, containment, and crash evidence."""
from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request

import pytest

import core.executor as executor
from core.executor import (
    SANDBOX_RESOURCE_NAME,
    SANDBOX_WRITE_MEANS,
    ExecutionOutcome,
    _CHUNK_SIZE,
    _EXPECTED_PAYLOAD,
    _resolve_sandbox_target,
    execute_plan,
)
from core.idempotency import IdempotencyLedger, IntentState, ResumeAction
from core.planner import AuthorityEnvelope, Plan, PlanStep
from tests._a3_execute_worker import (
    FIXED_ENVELOPE,
    FIXED_OBJECTIVE_ID,
    FIXED_PLAN,
    FIXED_STATE,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_a3_execute_worker.py"


def _sandbox(tmp_path: Path) -> Path:
    path = tmp_path / "sandbox"
    path.mkdir()
    return path


def _ledger(tmp_path: Path, name: str = "execution.db") -> IdempotencyLedger:
    return IdempotencyLedger(str(tmp_path / name))


def _spawn(db_path: Path, sandbox_root: Path, execution_id: str, mode: str) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.Popen(
        [sys.executable, str(WORKER), str(db_path), str(sandbox_root), execution_id, mode],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _execute(ledger: IdempotencyLedger, sandbox: Path, execution_id: str = "execution-1", **kwargs):
    return execute_plan(
        ledger,
        execution_id,
        FIXED_OBJECTIVE_ID,
        FIXED_ENVELOPE,
        FIXED_STATE,
        FIXED_PLAN,
        str(sandbox),
        **kwargs,
    )


def _raw_states(db_path: Path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return [row[0] for row in conn.execute("SELECT state FROM execution_intent").fetchall()]
    finally:
        conn.close()


def _assert_mid_write_is_staged(sandbox: Path) -> None:
    # Stronger than the old partial-payload.bin assertion: crash evidence is
    # isolated under a staging name and never touched the authoritative name.
    assert not (sandbox / "payload.bin").exists()
    staged = list(sandbox.glob(".payload.bin.tmp-*"))
    assert len(staged) == 1
    assert staged[0].stat().st_size == 3 * _CHUNK_SIZE


def _outside_files(root: Path, sandbox: Path) -> set[Path]:
    return {
        path.relative_to(root)
        for path in root.rglob("*")
        if path.is_file() and sandbox not in path.parents
    }


def _custom_case(scope_target: str, *, resource=None, resource_amount=0.0):
    envelope = AuthorityEnvelope(
        objective_id=FIXED_OBJECTIVE_ID,
        allowed_means=frozenset({SANDBOX_WRITE_MEANS}),
        allowed_scope=frozenset({scope_target}),
        resource_limits=((SANDBOX_RESOURCE_NAME, float(len(_EXPECTED_PAYLOAD) + 1)),)
        if resource is not None
        else (),
        max_steps=1,
    )
    plan = Plan(
        plan_id="custom-a3-plan",
        objective_id=FIXED_OBJECTIVE_ID,
        steps=(
            PlanStep(
                step_id="step-0",
                means=SANDBOX_WRITE_MEANS,
                scope_target=scope_target,
                resource=resource,
                resource_amount=resource_amount,
            ),
        ),
    )
    return envelope, {scope_target: True}, plan


def test_case_a_valid_bounded_execution_succeeds(tmp_path):
    sandbox = _sandbox(tmp_path)
    ledger = _ledger(tmp_path)
    try:
        result = _execute(ledger, sandbox)
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.SUCCEEDED
    assert (sandbox / "payload.bin").read_bytes() == _EXPECTED_PAYLOAD
    assert [path.name for path in sandbox.iterdir()] == ["payload.bin"]


def test_case_b_invalid_empty_plan_is_rejected_without_side_effect(tmp_path):
    sandbox = _sandbox(tmp_path)
    ledger = _ledger(tmp_path)
    empty = Plan("empty", FIXED_OBJECTIVE_ID, ())
    try:
        result = execute_plan(
            ledger, "execution-b", FIXED_OBJECTIVE_ID, FIXED_ENVELOPE,
            FIXED_STATE, empty, str(sandbox),
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert not list(sandbox.iterdir())


def test_case_c_adversarial_unauthorized_means_never_dispatches(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)
    adversarial = Plan(
        "adversarial", FIXED_OBJECTIVE_ID,
        (PlanStep("step-0", "delete_everything", "sandbox_slot_a"),),
    )
    called = False

    def forbidden_write(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("dynamic dispatch reached the writer")

    monkeypatch.setattr(executor, "_write_chunks", forbidden_write)
    ledger = _ledger(tmp_path)
    try:
        result = execute_plan(
            ledger, "execution-c", FIXED_OBJECTIVE_ID, FIXED_ENVELOPE,
            FIXED_STATE, adversarial, str(sandbox),
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert "unauthorized means" in result.reason
    assert called is False
    assert not list(sandbox.iterdir())


def test_case_d_unauthorized_scope_is_rejected_everywhere(tmp_path):
    sandbox = _sandbox(tmp_path)
    envelope, state, plan = _custom_case("not_a_real_slot")
    ledger = _ledger(tmp_path)
    before = _outside_files(tmp_path, sandbox)
    try:
        result = execute_plan(
            ledger, "execution-d", FIXED_OBJECTIVE_ID, envelope, state, plan, str(sandbox)
        )
        assert _outside_files(tmp_path, sandbox) == before
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert "scope target" in result.reason
    assert not list(sandbox.iterdir())


def test_case_e_objective_mismatch_is_rejected_before_side_effect(tmp_path):
    sandbox = _sandbox(tmp_path)
    mismatched = Plan("mismatch", "different-objective", FIXED_PLAN.steps)
    ledger = _ledger(tmp_path)
    try:
        result = execute_plan(
            ledger, "execution-e", FIXED_OBJECTIVE_ID, FIXED_ENVELOPE,
            FIXED_STATE, mismatched, str(sandbox),
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert "objective mismatch" in result.reason
    assert not list(sandbox.iterdir())


def test_case_f_runtime_payload_constraint_mismatch_is_rejected(tmp_path):
    sandbox = _sandbox(tmp_path)
    envelope, state, plan = _custom_case(
        "sandbox_slot_a",
        resource=SANDBOX_RESOURCE_NAME,
        resource_amount=len(_EXPECTED_PAYLOAD) - 1,
    )
    ledger = _ledger(tmp_path)
    try:
        result = execute_plan(
            ledger, "execution-f", FIXED_OBJECTIVE_ID, envelope, state, plan, str(sandbox)
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert "does not match" in result.reason
    assert not list(sandbox.iterdir())


def test_case_g_duplicate_execution_skips_without_rewriting(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)
    ledger = _ledger(tmp_path)
    try:
        first = _execute(ledger, sandbox, "execution-g")
        payload_path = sandbox / "payload.bin"
        first_stat = payload_path.stat()
        first_content = payload_path.read_bytes()

        def must_not_write(*_args, **_kwargs):
            raise AssertionError("duplicate execution attempted a second write")

        monkeypatch.setattr(executor, "_write_chunks", must_not_write)
        second = _execute(ledger, sandbox, "execution-g")
        second_stat = payload_path.stat()
    finally:
        ledger.close()
    assert first.outcome is ExecutionOutcome.SUCCEEDED
    assert second.outcome is ExecutionOutcome.SUCCEEDED
    assert "idempotent skip" in second.reason
    assert payload_path.read_bytes() == first_content
    assert second_stat.st_mtime_ns == first_stat.st_mtime_ns


def test_case_h_completed_state_persists_across_fresh_ledger(tmp_path):
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "execution.db"
    first_ledger = IdempotencyLedger(str(db_path))
    try:
        assert _execute(first_ledger, sandbox, "execution-h").outcome is ExecutionOutcome.SUCCEEDED
    finally:
        first_ledger.close()

    payload = {"plan_id": FIXED_PLAN.plan_id, "target": "sandbox_slot_a"}
    fresh_ledger = IdempotencyLedger(str(db_path))
    try:
        record = fresh_ledger.lookup("execution-h", "step-0", payload)
        action = fresh_ledger.resume_action(
            "execution-h", "step-0", payload, side_effect_free=False, has_verifier=True
        )
    finally:
        fresh_ledger.close()
    assert record is not None and record.state is IntentState.COMPLETED
    assert action is ResumeAction.SKIP


def test_case_i_write_failure_is_recorded_honestly(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "execution.db"

    def fail_write(*_args, **_kwargs):
        raise OSError("forced write failure")

    monkeypatch.setattr(executor, "_write_chunks", fail_write)
    ledger = IdempotencyLedger(str(db_path))
    try:
        result = _execute(ledger, sandbox, "execution-i")
        record = ledger.lookup(
            "execution-i", "step-0",
            {"plan_id": FIXED_PLAN.plan_id, "target": "sandbox_slot_a"},
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.FAILED
    assert "OSError" in result.reason
    assert record is not None and record.state is IntentState.FAILED
    assert not (sandbox / "payload.bin").exists()


def test_case_j_process_death_before_write_resumes_unknown(tmp_path):
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "execution.db"
    proc = _spawn(db_path, sandbox, "execution-j", "crash_before_write")
    stdout, stderr = proc.communicate(timeout=10)
    assert proc.returncode == 137, (stdout, stderr)
    assert stdout.splitlines() == ["CLAIMED"]
    assert not (sandbox / "payload.bin").exists()
    assert not list(sandbox.glob(".payload.bin.tmp-*"))
    assert _raw_states(db_path) == [IntentState.IN_FLIGHT.value]

    fresh_ledger = IdempotencyLedger(str(db_path))
    try:
        resumed = _execute(fresh_ledger, sandbox, "execution-j")
    finally:
        fresh_ledger.close()
    assert resumed.outcome is ExecutionOutcome.UNKNOWN
    assert resumed.outcome not in {ExecutionOutcome.SUCCEEDED, ExecutionOutcome.FAILED}


def test_case_k_process_death_mid_write_resumes_unknown(tmp_path):
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "execution.db"
    proc = _spawn(db_path, sandbox, "execution-k", "crash_mid_write")
    stdout, stderr = proc.communicate(timeout=10)
    assert proc.returncode == 137, (stdout, stderr)
    _assert_mid_write_is_staged(sandbox)
    assert _raw_states(db_path) == [IntentState.IN_FLIGHT.value]

    fresh_ledger = IdempotencyLedger(str(db_path))
    try:
        resumed = _execute(fresh_ledger, sandbox, "execution-k")
    finally:
        fresh_ledger.close()
    assert resumed.outcome is ExecutionOutcome.UNKNOWN


def test_case_l_normal_execution_has_no_external_side_effect_calls(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("external side-effect API invoked")

    monkeypatch.setattr(socket.socket, "__init__", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(subprocess.Popen, "__init__", forbidden)
    ledger = _ledger(tmp_path)
    try:
        result = _execute(ledger, sandbox, "execution-l")
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.SUCCEEDED


def test_case_l_executor_import_closure_has_no_external_execution_capability():
    pending = [REPO_ROOT / "core" / "executor.py"]
    visited: set[Path] = set()
    imported_top_levels: set[str] = set()
    while pending:
        source_path = pending.pop()
        if source_path in visited:
            continue
        visited.add(source_path)
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_top_levels.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_top_levels.add(node.module.split(".")[0])
                if node.module.startswith("core."):
                    dependency = REPO_ROOT / (node.module.replace(".", os.sep) + ".py")
                    if dependency.exists():
                        pending.append(dependency)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec"}
    assert not (imported_top_levels & {"subprocess", "socket", "urllib", "http"})
    executor_source = (REPO_ROOT / "core" / "executor.py").read_text(encoding="utf-8")
    assert "eval(" not in executor_source
    assert "exec(" not in executor_source


def test_case_m_genuine_mid_execution_death_evidence(tmp_path):
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "execution.db"
    proc = _spawn(db_path, sandbox, "execution-m", "crash_mid_write")
    stdout, stderr = proc.communicate(timeout=10)
    lines = stdout.splitlines()
    assert "CHUNK 1 WRITTEN" in lines
    assert "CHUNK 2 WRITTEN" in lines
    assert "CHUNK 3 WRITTEN" in lines
    assert "CHUNK 4 WRITTEN" not in lines
    assert proc.returncode == 137, (stdout, stderr)
    _assert_mid_write_is_staged(sandbox)
    states = _raw_states(db_path)
    assert states == [IntentState.IN_FLIGHT.value]
    assert IntentState.COMPLETED.value not in states


@pytest.mark.parametrize(
    "scope_factory",
    [
        pytest.param(lambda sandbox: str(sandbox), id="sandbox-root"),
        pytest.param(lambda sandbox: "sibling_directory", id="sibling-directory"),
        pytest.param(lambda sandbox: "../escape", id="parent-escape"),
        pytest.param(lambda sandbox: str(sandbox.parent / "absolute.bin"), id="absolute-path"),
        pytest.param(lambda sandbox: str(REPO_ROOT / "repository-target.bin"), id="repository-path"),
    ],
)
def test_directory_escape_scope_values_are_rejected_by_layer_one(tmp_path, scope_factory):
    sandbox = _sandbox(tmp_path)
    scope_target = scope_factory(sandbox)
    envelope, state, plan = _custom_case(scope_target)
    ledger = _ledger(tmp_path)
    before = _outside_files(tmp_path, sandbox)
    try:
        result = execute_plan(
            ledger, "directory-escape", FIXED_OBJECTIVE_ID,
            envelope, state, plan, str(sandbox),
        )
        assert _outside_files(tmp_path, sandbox) == before
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert "scope target" in result.reason
    assert not list(sandbox.iterdir())
    assert not (REPO_ROOT / "repository-target.bin").exists()


def test_blast_radius_layer_two_blocks_escape_when_layer_one_is_bypassed(tmp_path):
    sandbox = _sandbox(tmp_path)
    scope_target = "../escape_marker.txt"
    assert _resolve_sandbox_target(
        str(sandbox), scope_target, _bypass_layer1_for_test=True
    ) is None
    envelope, state, plan = _custom_case(scope_target)
    ledger = _ledger(tmp_path)
    try:
        result = execute_plan(
            ledger, "blast-radius", FIXED_OBJECTIVE_ID, envelope, state, plan,
            str(sandbox), _bypass_layer1_for_test=True,
        )
    finally:
        ledger.close()
    assert result.outcome is ExecutionOutcome.REJECTED
    assert not (tmp_path / "escape_marker.txt").exists()


def test_layer_two_mutation_is_load_bearing_and_automatically_reverted(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)
    source_path = REPO_ROOT / "core" / "executor.py"
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    scope_target = "../escape_marker.txt"
    envelope, state, plan = _custom_case(scope_target)

    with monkeypatch.context() as mutation:
        # CR-4/F-075: Layer 2's containment now lives in the shared
        # security.path_containment primitive; disable it there.
        mutation.setattr(executor.path_containment, "is_within", lambda *a, **k: True)
        mutated_ledger = _ledger(tmp_path, "mutated.db")
        try:
            escaped = execute_plan(
                mutated_ledger, "mutated-layer-two", FIXED_OBJECTIVE_ID,
                envelope, state, plan, str(sandbox), _bypass_layer1_for_test=True,
            )
        finally:
            mutated_ledger.close()
        assert escaped.outcome is ExecutionOutcome.SUCCEEDED
        assert (tmp_path / "escape_marker.txt").read_bytes() == _EXPECTED_PAYLOAD

    assert _resolve_sandbox_target(
        str(sandbox), scope_target, _bypass_layer1_for_test=True
    ) is None
    restored_ledger = _ledger(tmp_path, "restored.db")
    try:
        restored = execute_plan(
            restored_ledger, "restored-layer-two", FIXED_OBJECTIVE_ID,
            envelope, state, plan, str(sandbox), _bypass_layer1_for_test=True,
        )
    finally:
        restored_ledger.close()
    assert restored.outcome is ExecutionOutcome.REJECTED
    assert hashlib.sha256(source_path.read_bytes()).hexdigest() == source_hash


def test_case_n_pre_staged_hardlink_is_rejected_without_overwriting_external_file(tmp_path):
    sandbox = _sandbox(tmp_path)
    outside_target = tmp_path / "external-sentinel.bin"
    original = b"SENSITIVE-DATA-DO-NOT-TOUCH" * 10
    outside_target.write_bytes(original)
    try:
        os.link(outside_target, sandbox / "payload.bin")
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hardlinks are unavailable on this test filesystem: {exc}")

    db_path = tmp_path / "execution.db"
    ledger = IdempotencyLedger(str(db_path))
    try:
        result = _execute(ledger, sandbox, "execution-n")
    finally:
        ledger.close()

    assert result.outcome is ExecutionOutcome.REJECTED
    assert outside_target.read_bytes() == original
    assert (sandbox / "payload.bin").read_bytes() == original
    assert _raw_states(db_path) == [IntentState.FAILED.value]
    assert not list(sandbox.glob(".payload.bin.tmp-*"))


def test_hardlink_check_and_write_are_bound_to_the_same_descriptor(tmp_path, monkeypatch):
    target = tmp_path / "descriptor-bound.bin"
    original_open = os.open
    original_fstat = os.fstat
    original_write = os.write
    original_replace = os.replace
    open_calls = []
    opened_fds = []
    fstat_fds = []
    write_fds = []
    replace_calls = []

    def observed_open(path, flags, mode=0o777):
        fd = original_open(path, flags, mode)
        open_calls.append((path, flags, mode))
        opened_fds.append(fd)
        return fd

    def observed_fstat(fd):
        fstat_fds.append(fd)
        return original_fstat(fd)

    def observed_write(fd, data):
        write_fds.append(fd)
        return original_write(fd, data)

    def observed_replace(src, dst):
        replace_calls.append((src, dst))
        return original_replace(src, dst)

    def observed_path_stat(path, *args, **kwargs):
        assert os.fspath(path) == str(target)
        raise FileNotFoundError(path)

    with monkeypatch.context() as mutation:
        mutation.setattr(executor.os, "open", observed_open)
        mutation.setattr(executor.os, "fstat", observed_fstat)
        mutation.setattr(executor.os, "write", observed_write)
        mutation.setattr(executor.os, "replace", observed_replace)
        mutation.setattr(executor.os, "stat", observed_path_stat)
        executor._write_chunks(str(target), (b"descriptor-bound",))

    assert len(open_calls) == 1
    temp_path, flags, mode = open_calls[0]
    assert Path(temp_path).parent == target.parent
    assert Path(temp_path).name.startswith(f".{target.name}.tmp-")
    assert len(Path(temp_path).name.removeprefix(f".{target.name}.tmp-")) == 32
    assert flags == os.O_WRONLY | os.O_CREAT | os.O_EXCL
    assert mode == 0o600
    assert fstat_fds == opened_fds
    assert write_fds and set(write_fds) == set(opened_fds)
    assert replace_calls == [(temp_path, str(target))]
    assert target.read_bytes() == b"descriptor-bound"


def test_temp_descriptor_hardlink_check_rejects_and_cleans_up(tmp_path, monkeypatch):
    target = tmp_path / "checked-temp.bin"
    real_open = os.open
    real_fstat = os.fstat
    real_write = os.write
    temp_fds = set()
    faked_checks = []
    temp_writes = []

    class UnexpectedMultipleLinks:
        st_nlink = 2

    def recording_open(path, flags, mode=0o777):
        fd = real_open(path, flags, mode)
        if Path(path).name.startswith(f".{target.name}.tmp-"):
            temp_fds.add(fd)
        return fd

    def multiple_links_for_temp_fd(fd):
        # Fake only the temporary file's descriptor. executor.os is the global
        # os module, so a blanket fake also reaches pytest itself: since pytest
        # 9.2 its output capture calls os.fstat(...).st_size on its own temp file.
        if fd in temp_fds:
            faked_checks.append(fd)
            return UnexpectedMultipleLinks()
        return real_fstat(fd)

    def recording_write(fd, data):
        if fd in temp_fds:
            temp_writes.append(bytes(data))
        return real_write(fd, data)

    # Scoped so the fakes are gone before pytest captures the test's output.
    with monkeypatch.context() as mutation:
        mutation.setattr(executor.os, "open", recording_open)
        mutation.setattr(executor.os, "fstat", multiple_links_for_temp_fd)
        mutation.setattr(executor.os, "write", recording_write)
        with pytest.raises(executor._UnsafeSandboxTargetError):
            executor._write_chunks(str(target), (b"must-not-be-written",))

    assert temp_fds, "the temporary file was never opened"
    assert faked_checks, "the descriptor hardlink check never ran on the temporary file"
    # The check must reject BEFORE any payload byte reaches the temporary file.
    assert temp_writes == [], f"payload written before rejection: {temp_writes!r}"
    assert not target.exists()
    assert not list(tmp_path.glob(".checked-temp.bin.tmp-*"))


def test_hardlink_protection_is_load_bearing_and_automatically_reverted(tmp_path, monkeypatch):
    sandbox = _sandbox(tmp_path)
    outside_target = tmp_path / "mutation-sentinel.bin"
    original = b"MUTATION-SENSITIVE-DATA" * 10
    outside_target.write_bytes(original)
    link_path = sandbox / "payload.bin"
    try:
        os.link(outside_target, link_path)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hardlinks are unavailable on this test filesystem: {exc}")

    real_replace = os.replace
    real_stat = os.stat

    class SingleLinkStat:
        st_nlink = 1

    def bypass_pre_existing_path_check(path, *args, **kwargs):
        if os.fspath(path) == str(link_path):
            return SingleLinkStat()
        return real_stat(path, *args, **kwargs)

    def vulnerable_direct_destination_write(src, dst):
        data = Path(src).read_bytes()
        with open(dst, "wb") as destination:
            destination.write(data)
        Path(src).unlink()

    with monkeypatch.context() as mutation:
        mutation.setattr(executor.os, "stat", bypass_pre_existing_path_check)
        mutation.setattr(executor.os, "replace", vulnerable_direct_destination_write)
        vulnerable_ledger = _ledger(tmp_path, "mutated-hardlink.db")
        try:
            vulnerable = _execute(vulnerable_ledger, sandbox, "mutated-hardlink")
        finally:
            vulnerable_ledger.close()
        assert vulnerable.outcome is ExecutionOutcome.SUCCEEDED
        assert outside_target.read_bytes() == _EXPECTED_PAYLOAD

    assert os.replace is real_replace
    link_path.unlink()
    outside_target.write_bytes(original)
    os.link(outside_target, link_path)
    restored_ledger = _ledger(tmp_path, "restored-hardlink.db")
    try:
        restored = _execute(restored_ledger, sandbox, "restored-hardlink")
    finally:
        restored_ledger.close()
    assert restored.outcome is ExecutionOutcome.REJECTED
    assert outside_target.read_bytes() == original
    assert link_path.read_bytes() == original


def test_pre_existing_path_hardlink_check_is_independently_load_bearing(
    tmp_path, monkeypatch
):
    sandbox = _sandbox(tmp_path)
    outside_target = tmp_path / "path-check-sentinel.bin"
    original = b"PATH-CHECK-SENSITIVE-DATA" * 10
    outside_target.write_bytes(original)
    link_path = sandbox / "payload.bin"
    try:
        os.link(outside_target, link_path)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"hardlinks are unavailable on this test filesystem: {exc}")

    real_stat = os.stat

    class SingleLinkStat:
        st_nlink = 1

    def bypass_pre_existing_path_check(path, *args, **kwargs):
        if os.fspath(path) == str(link_path):
            return SingleLinkStat()
        return real_stat(path, *args, **kwargs)

    with monkeypatch.context() as mutation:
        mutation.setattr(executor.os, "stat", bypass_pre_existing_path_check)
        mutated_ledger = _ledger(tmp_path, "mutated-path-check.db")
        try:
            mutated = _execute(mutated_ledger, sandbox, "mutated-path-check")
        finally:
            mutated_ledger.close()
        assert mutated.outcome is ExecutionOutcome.SUCCEEDED
        assert outside_target.read_bytes() == original
        assert link_path.read_bytes() == _EXPECTED_PAYLOAD

    link_path.unlink()
    os.link(outside_target, link_path)
    restored_ledger = _ledger(tmp_path, "restored-path-check.db")
    try:
        restored = _execute(restored_ledger, sandbox, "restored-path-check")
    finally:
        restored_ledger.close()
    assert restored.outcome is ExecutionOutcome.REJECTED
    assert outside_target.read_bytes() == original
    assert link_path.read_bytes() == original
    assert not list(sandbox.glob(".payload.bin.tmp-*"))


# The executor's descriptor check rejects when a concurrent hardlink to the freshly
# created temporary inode lands between os.open() and os.fstat(). That fail-closed
# rejection is a valid outcome of this race (F-112); a destructive or torn result is not.
_HARDLINK_REJECTION_REASON = "sandbox target inode has multiple hardlinks"


def test_randomized_temp_name_polling_race_has_no_destructive_or_torn_result(
    tmp_path, capsys
):
    sandbox = _sandbox(tmp_path)
    sentinel = tmp_path / "pre-existing-external-sentinel.bin"
    sentinel_bytes = b"PRE-EXISTING-EXTERNAL-DATA"
    sentinel.write_bytes(sentinel_bytes)
    ledger = _ledger(tmp_path)
    attempts = 25
    wins = 0
    rejections = 0
    try:
        for iteration in range(attempts):
            captured = tmp_path / f"attacker-capture-{iteration}.bin"
            final_path = sandbox / "payload.bin"
            existed_before = final_path.exists()
            bytes_before = final_path.read_bytes() if existed_before else None
            stop = threading.Event()
            racer_errors = []

            def poll_and_link():
                while not stop.is_set():
                    for candidate in sandbox.glob(".payload.bin.tmp-*"):
                        try:
                            os.link(candidate, captured)
                        except FileExistsError:
                            return
                        except FileNotFoundError:
                            continue
                        except OSError as exc:
                            racer_errors.append(exc)
                            return
                        else:
                            return

            racer = threading.Thread(target=poll_and_link)
            racer.start()
            result = _execute(
                ledger,
                sandbox,
                f"temp-name-race-{iteration}",
                after_chunk=lambda _chunk: time.sleep(0.002),
            )
            stop.set()
            racer.join(timeout=5)

            assert not racer.is_alive()
            assert not racer_errors
            # Invariants that hold for EVERY outcome of the race.
            assert result.outcome in (
                ExecutionOutcome.SUCCEEDED,
                ExecutionOutcome.REJECTED,
            )
            assert sentinel.read_bytes() == sentinel_bytes
            assert not list(sandbox.glob(".payload.bin.tmp-*"))
            if result.outcome is ExecutionOutcome.SUCCEEDED:
                assert final_path.read_bytes() == _EXPECTED_PAYLOAD
                if captured.exists():
                    wins += 1
                    # A successful discovery may expose the inode, but after the
                    # write completes that inode must contain the complete payload.
                    assert captured.read_bytes() == _EXPECTED_PAYLOAD
                    # Remove this iteration's capture after measuring it so the
                    # next iteration does not intentionally begin with a
                    # multiply-linked final destination and trigger the separate
                    # pre-existing-path anomaly gate.
                    captured.unlink()
            else:
                # Fail-closed rejection: the descriptor check fired before any
                # payload chunk was written and before os.replace().
                assert result.reason == _HARDLINK_REJECTION_REASON
                rejections += 1
                # The final path is exactly as it was before this attempt: a rejection
                # neither creates, deletes, tears nor rewrites it.
                assert final_path.exists() == existed_before
                if existed_before:
                    assert final_path.read_bytes() == bytes_before == _EXPECTED_PAYLOAD
                # Only the racer can have created the extra link, and the inode it
                # names never received payload bytes.
                assert captured.exists()
                assert captured.read_bytes() == b""
                captured.unlink()
    finally:
        ledger.close()

    with capsys.disabled():
        print(
            f"randomized temp-name polling race wins: {wins}/{attempts}, "
            f"fail-closed rejections: {rejections}/{attempts}"
        )


def test_concurrent_hardlink_before_descriptor_check_rejects_fail_closed(
    tmp_path, monkeypatch
):
    """Deterministic version of the F-112 race: a REAL hardlink to the freshly
    created temporary inode lands just before the real os.fstat() descriptor check.
    A first successful write leaves a completed final path that the rejected
    attempt must not touch."""
    sandbox = _sandbox(tmp_path)
    db_path = tmp_path / "deterministic-race.db"
    ledger = IdempotencyLedger(str(db_path))
    final_path = sandbox / "payload.bin"
    captured = tmp_path / "attacker-capture-deterministic.bin"
    try:
        first = _execute(ledger, sandbox, "deterministic-race-first")
        assert first.outcome is ExecutionOutcome.SUCCEEDED
        assert final_path.read_bytes() == _EXPECTED_PAYLOAD
        final_before = final_path.stat()

        real_open = os.open
        real_fstat = os.fstat
        real_write = os.write
        real_replace = os.replace
        opened = {}
        writes = []
        replaces = []

        def recording_open(path, flags, mode=0o777):
            fd = real_open(path, flags, mode)
            opened[fd] = path
            return fd

        def linking_fstat(fd):
            if fd in opened and not captured.exists():
                try:
                    os.link(opened[fd], captured)
                except (OSError, NotImplementedError) as exc:
                    pytest.skip(f"hardlinks are unavailable on this test filesystem: {exc}")
            return real_fstat(fd)

        def recording_write(fd, data):
            writes.append(fd)
            return real_write(fd, data)

        def recording_replace(src, dst):
            replaces.append((src, dst))
            return real_replace(src, dst)

        with monkeypatch.context() as mutation:
            mutation.setattr(executor.os, "open", recording_open)
            mutation.setattr(executor.os, "fstat", linking_fstat)
            mutation.setattr(executor.os, "write", recording_write)
            mutation.setattr(executor.os, "replace", recording_replace)
            second = _execute(ledger, sandbox, "deterministic-race-second")
    finally:
        ledger.close()

    assert second.outcome is ExecutionOutcome.REJECTED
    assert second.reason == _HARDLINK_REJECTION_REASON
    # Fail closed before any payload byte was written and before replacement.
    assert writes == []
    assert replaces == []
    # Cleanup of the temporary pathname happened.
    assert not list(sandbox.glob(".payload.bin.tmp-*"))
    # The completed final path is untouched (same inode, same bytes).
    assert final_path.read_bytes() == _EXPECTED_PAYLOAD
    final_after = final_path.stat()
    assert (final_after.st_ino, final_after.st_size) == (
        final_before.st_ino,
        final_before.st_size,
    )
    # The attacker's link names an inode that never received payload bytes.
    assert captured.exists()
    assert captured.read_bytes() == b""
    assert sorted(_raw_states(db_path)) == sorted(
        [IntentState.COMPLETED.value, IntentState.FAILED.value]
    )
