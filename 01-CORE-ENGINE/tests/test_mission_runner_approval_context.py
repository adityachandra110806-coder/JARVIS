"""F-102 S2: single-source effective tier + Gate 4 reasons, `ApprovalContext`,
and the decision-id audit text (COUNCIL-f102-impl-scope-1209-r1, S2 row and
section 7 S2 pass criteria).

S2 adds no broker, no socket and no FIDO2 path. The "context approvers" below
are in-process TEST STAND-INS for the S4 `BrokerApprover`: they prove only
that the runner hands the right `ApprovalContext` to an opted-in approver and
records what it returns. They are not evidence about the broker, the operator
console or a hardware key (those are S3-S6; FIDO2 touch rows stay NOT TESTED
until the key exists).

Every test counts real dispatcher invocations; every deny path asserts zero.
"""

import ast
import dataclasses
import os
import random
from types import SimpleNamespace

import pytest

from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import (
    ApprovalContext,
    MalformedApproval,
    MissionRunner,
    StepStatus,
    UNKNOWN_APPROVING_PRINCIPAL,
    _approval_content,
    _approval_content_sha256,
    _authorization_reason,
    derive_correlation_id,
    effective_risk_tier,
    gate4_reasons,
    ledger_path,
    step_id_for,
)
from core.safety import SystemHalted
from infrastructure.guards import ProbeOutcome, RecoveryGuard

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER_SOURCE = os.path.join(REPO_ROOT, "core", "mission_runner.py")

# Tier-1 actions recorded in core/tool_registry.py (see
# tests/test_mission_runner.py::test_validate_step_accepts_registry_tier).
TIER1_REGISTRY_ACTIONS = ("unschedule_task", "check_task_exists")


# ------------------------------------------------------------------ fixtures
# Same throwaway environment as tests/test_mission_runner.py (copied, not
# imported, so that file's tests are not collected twice).

@pytest.fixture
def env(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    # HEAD's enrolled-runtime fixture (as tests/test_mission_runner.py).
    from tests._cp0708_service_worker import enroll_runtime
    with pytest.MonkeyPatch.context() as safety_patch:
        enroll_runtime(data / "jarvis_safety.db", halt_file, safety_patch)
        yield SimpleNamespace(app=app, data=data, halt_file=halt_file)


@pytest.fixture
def rt(env):
    return Runtime()


@pytest.fixture
def ledger(rt):
    led = IdempotencyLedger(ledger_path(rt))
    yield led
    led.close()


@pytest.fixture
def mission_id():
    return new_id(EntityType.MISSION)


def operator_sets(rt, level):
    rt.autonomy.set_level(level, by="test-operator", operator=True)


class CountingDispatcher:
    def __init__(self):
        self.calls = []

    def __call__(self, step):
        self.calls.append(step)
        return "ok"


def recovery_route(dispatcher):
    def recovery(action, service):
        return dispatcher({"action": action, "service": service})
    return recovery


def primed_guard_provider():
    def provider(service):
        guard = RecoveryGuard(service=service)
        for _ in range(guard.policy.consecutive_unhealthy_required):
            guard.observe(ProbeOutcome.UNHEALTHY)
        return guard
    return provider


class LegacyApprover:
    """A pre-F-102 approver: exactly (step, reasons). Passing it `context=`
    would raise TypeError, which the runner turns into BLOCKED."""

    def __init__(self, answer=True, note="stub operator", principal="legacy-approver"):
        self.calls = []
        self.answer, self.note, self.principal = answer, note, principal

    def __call__(self, step, reasons):
        self.calls.append(list(reasons))
        return self.answer, self.note, self.principal


class ContextApprover:
    """TEST STAND-IN for the S4 BrokerApprover. Opts in with the literal
    `accepts_context = True` and requires the `context` keyword."""

    accepts_context = True

    def __init__(self, answer=True, note="DEC-01TESTDECISION", principal="aditya-operator",
                 raises=None, response=None, on_call=None):
        self.calls = []
        self.answer, self.note, self.principal = answer, note, principal
        self.raises, self.response, self.on_call = raises, response, on_call

    def __call__(self, step, reasons, *, context):
        self.calls.append((list(reasons), context))
        if self.on_call is not None:
            self.on_call(step, reasons, context)
        if self.raises is not None:
            raise self.raises
        if self.response is not None:
            return self.response
        return self.answer, self.note, self.principal


def tier3_step(**kw):
    step = {"step_id": "deploy-1", "action": "deploy", "risk_tier": 3,
            "description": "deploy", "side_effect_free": False}
    step.update(kw)
    return step


def recovery_step(declared_tier, service="unlisted", dependencies_healthy=True):
    step = {"step_id": "restart", "action": "restart_service", "risk_tier": declared_tier,
            "service": service, "description": "restart", "side_effect_free": False}
    if dependencies_healthy is not None:
        step["dependencies_healthy"] = dependencies_healthy
    return step


def approval_rows(rt, correlation_id):
    return rt.audit.conn.execute(
        "SELECT decision, actor, reason FROM audit_log "
        "WHERE correlation_id = ? AND phase = 'approval' ORDER BY seq",
        (correlation_id,),
    ).fetchall()


def make_runner(rt, mission_id, ledger, dispatcher, approver, **kw):
    return MissionRunner(rt, mission_id, dispatcher, ledger=ledger, approver=approver,
                         health_check=lambda service: True,
                         guard_provider=primed_guard_provider(),
                         recovery_dispatcher=recovery_route(dispatcher), **kw)


# ------------------------------------------------- reference (pre-S2) copies
# Verbatim logic from core/mission_runner.py at 80af546 (before extraction),
# kept ONLY as the oracle for "identical output". Production never calls these.

def _inline_effective_tier_at_80af546(step, authorization):
    declared_tier = MissionRunner._risk_tier(step)
    risk_tier = declared_tier
    if authorization is not None:
        risk_tier = max(declared_tier, authorization.risk_tier)
    return risk_tier


def _inline_gate4_reasons_at_80af546(step, risk_tier, authorization):
    import hashlib
    declared_tier = MissionRunner._risk_tier(step)
    approval_content = _approval_content(step, risk_tier)
    content_binding = hashlib.sha256(approval_content.encode("utf-8")).hexdigest()
    reasons = [f"tier {risk_tier} requires explicit human approval at any autonomy level"]
    if authorization is not None and risk_tier > declared_tier:
        reasons.append(
            f"authoritative recovery tier {authorization.risk_tier} overrides the "
            f"plan's declared tier {declared_tier}: {authorization.reason}"
        )
    if authorization is not None and not authorization.may_act_unattended:
        reasons.append(_authorization_reason(authorization))
    reasons.append(f"approval-content binding sha256={content_binding[:16]}")
    return reasons


# ------------------------------------------------------- generated inputs

_TIER_VALUES = [
    "<absent>", 0, 1, 2, 3, 4, 7,
    # non-int and unusual: _risk_tier's own fallbacks (validate_step rejects
    # these before any gate; the pure function must still agree with it).
    "2", "x", None, 2.7, True, [], {"t": 1}, -1,
]
_ACTIONS = ["deploy", "read_file", "write_file", "restart_service",
            *TIER1_REGISTRY_ACTIONS]


def generated_steps(seed=102, count=300):
    rng = random.Random(seed)
    for i in range(count):
        step = {"step_id": f"g{i}", "action": rng.choice(_ACTIONS),
                "description": f"generated {i}"}
        tier = rng.choice(_TIER_VALUES)
        if tier != "<absent>":
            step["risk_tier"] = tier
        if rng.random() < 0.5:
            step["side_effect_free"] = rng.random() < 0.5
        if rng.random() < 0.4:
            step["args"] = {"n": rng.randint(0, 9), "nested": {"k": [rng.random()]}}
        if rng.random() < 0.3:
            step["verifier"] = rng.choice(["v1", "check_health"])
        yield step


def fake_authorizations():
    """Authorization-shaped values (the runner reads only these attributes)."""
    out = [None]
    for tier in (0, 1, 2, 3, 4):
        for unattended in (True, False):
            out.append(SimpleNamespace(
                risk_tier=tier, may_act_unattended=unattended,
                reason=f"fake authorizer says tier {tier} unattended={unattended}",
            ))
    return out


# ============================================================ PASS CRITERIA

def test_effective_tier_single_source_property():
    """Design section 7 test 10 (S2 half): over generated steps, with and
    without `risk_tier`, non-int tiers and Tier-1 registry actions, the
    extracted `effective_risk_tier` equals the runner's declared-tier function
    plus the max-with-authorizer rule. S5 adds the approval_propose half."""
    checked = 0
    for step in generated_steps():
        for authorization in fake_authorizations():
            got = effective_risk_tier(step, authorization)
            assert got == _inline_effective_tier_at_80af546(step, authorization), (step, authorization)
            assert got >= MissionRunner._risk_tier(step), "an authorizer lowered the tier"
            checked += 1
        if "risk_tier" not in step:
            assert effective_risk_tier(step, None) == 3, "undeclared must be Tier 3"
    assert checked == 300 * len(fake_authorizations())


def test_effective_tier_single_source_property_through_the_runner(
    rt, ledger, mission_id
):
    """The tier the runner actually gates on (outcome.risk_tier and, when a
    human is asked, the ApprovalContext's tier and the reason text) equals
    `effective_risk_tier(step, None)` for every schema-valid generated step."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=False)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    ran = asked = 0
    for index, step in enumerate(generated_steps(seed=1209, count=150)):
        tier = step.get("risk_tier", "<absent>")
        if tier != "<absent>" and (type(tier) is not int or tier < 0):
            continue                      # validate_step rejects these first
        if step["action"] in TIER1_REGISTRY_ACTIONS and "risk_tier" in step:
            step["risk_tier"] = 1         # schema-valid only at the recorded tier
        expected = effective_risk_tier(step, None)
        before = len(approver.calls)
        outcome = runner.run_step(step, index)
        ran += 1
        assert outcome.risk_tier == expected, (step, outcome)
        if len(approver.calls) > before:
            asked += 1
            reasons, context = approver.calls[-1]
            assert context.effective_risk_tier == expected
            assert reasons == gate4_reasons(step, expected, None)
            assert outcome.status is StepStatus.DENIED
    assert ran > 50 and asked > 10, (ran, asked)
    # Approver always denied, so only Tier <= 2 steps dispatched.
    assert all(MissionRunner._risk_tier(s) <= 2 for s in dispatcher.calls)


def test_effective_tier_with_a_real_authorizer_raises_never_lowers(env, monkeypatch):
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    for service in ("widget", "unlisted"):
        authorization = rt.recovery.authorize(service)
        for declared in (0, 1, 2, 3, 4):
            step = recovery_step(declared, service=service)
            assert effective_risk_tier(step, authorization) == max(declared, authorization.risk_tier)


def test_gate4_reasons_identical_to_inline():
    """The extracted reason builder returns the same list, same order, same
    text as the pre-extraction inline code, across generated steps, effective
    tiers and authorization shapes."""
    checked = 0
    for step in generated_steps(seed=118, count=200):
        for authorization in fake_authorizations():
            tier = effective_risk_tier(step, authorization)
            assert gate4_reasons(step, tier, authorization) == \
                _inline_gate4_reasons_at_80af546(step, tier, authorization), (step, authorization)
            checked += 1
    assert checked == 200 * len(fake_authorizations())


def test_gate4_reasons_identical_to_inline_with_real_authorizations(env, monkeypatch):
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    for service in ("widget", "unlisted"):
        authorization = rt.recovery.authorize(service)
        for declared in (0, 1, 2, 3):
            step = recovery_step(declared, service=service)
            tier = effective_risk_tier(step, authorization)
            assert gate4_reasons(step, tier, authorization) == \
                _inline_gate4_reasons_at_80af546(step, tier, authorization)


def test_gate4_reasons_are_what_the_approver_is_shown(rt, ledger, mission_id):
    """End to end: unlisted service declared Tier 1 -> authorizer raises to 3.
    The approver sees exactly gate4_reasons(step, 3, authorization)."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = LegacyApprover(answer=True)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    step = recovery_step(1)
    authorization = rt.recovery.authorize("unlisted")

    outcome = runner.run_step(dict(step), 0)

    assert approver.calls == [gate4_reasons(step, 3, authorization)]
    assert any("overrides the plan's declared tier 1" in r for r in approver.calls[0])
    assert outcome.status is StepStatus.DISPATCHED and len(dispatcher.calls) == 1


def test_gated_step_uses_the_extracted_functions_not_a_copy():
    """Structural single-source check: `_gated_step` calls effective_risk_tier
    and gate4_reasons and contains no inline max() rule or reason literal."""
    tree = ast.parse(open(RUNNER_SOURCE, encoding="utf-8").read())
    gated = next(n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "_gated_step")
    called = [n.func.id for n in ast.walk(gated)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert called.count("effective_risk_tier") == 2
    assert called.count("gate4_reasons") == 1
    # The GATE 1b max-with-authorizer rule (max over declared_tier) must not
    # come back inline. (The post-approval recheck's own refusal-report
    # max(risk_tier, fresh_authorization.risk_tier) is outside S2 and stays.)
    inline_max = [n for n in ast.walk(gated)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                  and n.func.id == "max"
                  and any(isinstance(a, ast.Name) and a.id == "declared_tier" for a in n.args)]
    assert not inline_max, "the max-with-authorizer rule was copied back inline"
    literals = [n.value for n in ast.walk(gated)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert not any("requires explicit human approval" in s for s in literals)
    assert not any("overrides the" in s for s in literals)


def test_legacy_approver_called_without_context(rt, ledger, mission_id):
    """R8: an approver without `accepts_context` is called exactly as before,
    `approver(step, reasons)`. A strict two-parameter approver would raise
    TypeError (-> BLOCKED) if it were handed `context=`."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = LegacyApprover(answer=True)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(approver.calls) == 1 and len(dispatcher.calls) == 1
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert (decision, actor) == ("approve", "legacy-approver")
    assert "approval-decision-id=" not in reason, "a legacy note was recorded as a decision id"
    assert "approval-broker-principal=" not in reason


def test_legacy_lambda_approver_called_without_context(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = make_runner(rt, mission_id, ledger, dispatcher,
                         lambda step, reasons: (True, "ok", "lambda-approver"))
    outcome = runner.run_step(tier3_step(), 0)
    assert outcome.status is StepStatus.DISPATCHED and len(dispatcher.calls) == 1


@pytest.mark.parametrize("flag", [False, 1, "yes", "True", [True], None])
def test_only_the_literal_true_opts_into_context(rt, ledger, mission_id, flag):
    """`accepts_context` must be the literal True (`is True`). A truthy
    non-True value is a legacy approver: called with two arguments only."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = LegacyApprover(answer=True)
    approver.accepts_context = flag
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(approver.calls) == 1 and len(dispatcher.calls) == 1


def test_context_approver_receives_context(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    step = tier3_step(args={"target": "prod", "nested": {"n": 1}})

    outcome = runner.run_step(dict(step), 4)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(dispatcher.calls) == 1
    (reasons, context), = approver.calls
    assert isinstance(context, ApprovalContext)
    sid = step_id_for(step, 4)
    assert context == ApprovalContext(
        mission_id=mission_id,
        index=4,
        step_id=sid,
        correlation_id=derive_correlation_id(mission_id, sid),
        gate="G4",
        effective_risk_tier=3,
        approval_content_sha256=_approval_content_sha256(step, 3),
    )
    assert len(context.approval_content_sha256) == 64, "the full digest, not a prefix"
    assert reasons[-1] == f"approval-content binding sha256={context.approval_content_sha256[:16]}"
    assert reasons == gate4_reasons(step, 3, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        context.effective_risk_tier = 0


def test_context_carries_the_effective_tier_not_the_declared_one(rt, ledger, mission_id):
    """Kills the S2 mutation "call the context approver with a stale
    effective_tier": declared 1, authorizer raises to 3 -> context says 3 and
    its content digest is over tier 3."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    step = recovery_step(1)

    outcome = runner.run_step(dict(step), 0)

    (reasons, context), = approver.calls
    assert context.gate == "G4"
    assert context.effective_risk_tier == 3 == outcome.risk_tier
    assert context.effective_risk_tier == effective_risk_tier(step, rt.recovery.authorize("unlisted"))
    assert context.approval_content_sha256 == _approval_content_sha256(step, 3)
    assert context.approval_content_sha256 != _approval_content_sha256(step, 1)
    assert outcome.status is StepStatus.DISPATCHED and len(dispatcher.calls) == 1


def test_gate5_context_says_g5(env, monkeypatch, ledger, mission_id):
    """A recovery approval (GATE 5) carries gate="G5", so a G4 decision can
    never be spent there (R7)."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget")
    rt = Runtime()
    led = IdempotencyLedger(ledger_path(rt))
    try:
        operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
        dispatcher = CountingDispatcher()
        approver = ContextApprover(answer=False)
        runner = make_runner(rt, mission_id, led, dispatcher, approver)
        # pre-authorized (tier 2, unattended at ACT_AND_REPORT) but the guard
        # denies on unhealthy dependencies -> GATE 5 approval only.
        outcome = runner.run_step(recovery_step(2, service="widget", dependencies_healthy=False), 0)
        (reasons, context), = approver.calls
        assert context.gate == "G5"
        assert context.effective_risk_tier == 2
        assert outcome.status is StepStatus.DENIED
        assert dispatcher.calls == []
    finally:
        led.close()


def test_decision_id_in_audit_reason(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-01J9ZK", principal="aditya-operator")
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED and len(dispatcher.calls) == 1
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert decision == "approve"
    assert actor == "aditya-operator"
    assert "approval-decision-id=DEC-01J9ZK" in reason
    assert "approval-broker-principal=aditya-operator" in reason


# ============================================================ DENY PATHS
# Every one: zero dispatch, and no decision id recorded.

def test_context_approver_denial_denies(rt, ledger, mission_id):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=False, note="broker: already spent", principal=None)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert dispatcher.calls == []
    assert outcome.status is StepStatus.DENIED
    assert "approval refused" in outcome.reason
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert decision == "deny"
    assert "approval-decision-id=" not in reason, "a denial was recorded as a decision"
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED


@pytest.mark.parametrize("exc", [
    ConnectionRefusedError("broker socket missing"),
    TimeoutError("broker reply timeout"),
    OSError("peer uid wrong"),
    ValueError("unparseable reply"),
])
def test_context_approver_error_blocks(rt, ledger, mission_id, exc):
    """An approver that raises (S4's transport faults surface as a deny tuple,
    but any exception that escapes) fails closed: BLOCKED, zero dispatch, and
    no approval row."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(raises=exc)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert dispatcher.calls == []
    assert outcome.status is StepStatus.BLOCKED
    assert "fail-closed" in outcome.reason
    assert approval_rows(rt, outcome.correlation_id) == []


@pytest.mark.parametrize("response", [
    (1, "DEC-X", "aditya-operator"),          # truthy, not True
    ("approve", "DEC-X", "aditya-operator"),  # string flag
    (True, "DEC-X"),                           # wrong arity
    [True, "DEC-X", "aditya-operator"],        # list, not tuple
    (True, "DEC-X", 42),                       # non-string principal
    None,
])
def test_context_approver_malformed_reply_blocks(rt, ledger, mission_id, response):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()

    class Malformed(ContextApprover):
        def __call__(self, step, reasons, *, context):
            self.calls.append((list(reasons), context))
            return response

    approver = Malformed()
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert len(approver.calls) == 1
    assert dispatcher.calls == []
    assert outcome.status is StepStatus.BLOCKED
    assert "MalformedApproval" in outcome.reason
    assert approval_rows(rt, outcome.correlation_id) == []


def test_accepts_context_attribute_error_other_than_missing_blocks(rt, ledger, mission_id):
    """Only a MISSING attribute means "legacy". Any other failure while reading
    the flag propagates -> BLOCKED, zero dispatch, approver never called."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    called = []

    class Exploding:
        @property
        def accepts_context(self):
            raise RuntimeError("flag unreadable")

        def __call__(self, step, reasons, **kw):
            called.append(1)
            return True, "DEC-X", "aditya-operator"

    runner = make_runner(rt, mission_id, ledger, dispatcher, Exploding())
    outcome = runner.run_step(tier3_step(), 0)

    assert called == [] and dispatcher.calls == []
    assert outcome.status is StepStatus.BLOCKED


def test_context_approver_mutating_the_step_is_still_blocked(rt, ledger, mission_id):
    """The context confers nothing: the existing approval-binding recheck
    still refuses a step changed during approval."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()

    def mutate(step, reasons, context):
        step["args"] = {"target": "somewhere-else"}

    approver = ContextApprover(answer=True, on_call=mutate)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(args={"target": "prod"}), 0)

    assert dispatcher.calls == []
    assert outcome.status is StepStatus.BLOCKED
    assert "blocked_by_approval_binding" in outcome.reason


def test_halt_during_context_approval_is_observed(rt, ledger, mission_id, env):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()

    def halt(step, reasons, context):
        env.halt_file.write_text("")

    approver = ContextApprover(answer=True, on_call=halt)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    with pytest.raises(SystemHalted):
        runner.run_step(tier3_step(), 0)
    assert dispatcher.calls == []


def test_no_approver_is_still_the_existing_denial(rt, ledger, mission_id):
    """R8: absence is not consent, unchanged."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = make_runner(rt, mission_id, ledger, dispatcher, None)

    outcome = runner.run_step(tier3_step(), 0)

    assert dispatcher.calls == []
    assert outcome.status is StepStatus.DENIED
    assert "absence is not consent" in outcome.reason


@pytest.mark.parametrize("missing", ["index", "step_id", "gate"])
def test_incomplete_context_raises_before_the_approver_is_called(
    rt, ledger, mission_id, missing
):
    """A direct `_ask_approval` call that cannot build a full context refuses
    to consult a context approver at all (in `run_step` that is BLOCKED)."""
    approver = ContextApprover(answer=True)
    runner = make_runner(rt, mission_id, ledger, CountingDispatcher(), approver)
    kwargs = {"index": 0, "step_id": "s", "gate": "G4"}
    kwargs[missing] = None
    with pytest.raises(ValueError, match="approval context incomplete"):
        runner._ask_approval(
            tier3_step(), derive_correlation_id(mission_id, "s"), ["r"], 3, **kwargs
        )
    assert approver.calls == []


def test_legacy_direct_call_without_context_kwargs_still_works(rt, ledger, mission_id):
    """The old four-positional `_ask_approval` call still works for a legacy
    approver (existing tests call it that way)."""
    approver = LegacyApprover(answer=False)
    runner = make_runner(rt, mission_id, ledger, CountingDispatcher(), approver)
    approved, _why, _p, _b = runner._ask_approval(
        tier3_step(), derive_correlation_id(mission_id, "s"), ["r"], 3
    )
    assert approved is False and len(approver.calls) == 1


def test_malformed_context_reply_raises_directly(rt, ledger, mission_id):
    approver = ContextApprover(response=(1, "DEC", "p"))
    runner = make_runner(rt, mission_id, ledger, CountingDispatcher(), approver)
    with pytest.raises(MalformedApproval):
        runner._ask_approval(
            tier3_step(), derive_correlation_id(mission_id, "s"), ["r"], 3,
            index=0, step_id="s", gate="G4",
        )


# ============================================== REVIEW A FIXES (2026-12-10)
# Owner Decision 16 (2026-12-10): an opted-in (`accepts_context is True`)
# approver that approves WITHOUT a valid decision id is DENIED (fail closed,
# step BLOCKED). Review A finding 1: the decision id and the principal must
# match strict patterns, so the approver cannot forge audit structure. Review
# A finding 4: the approver gets a copy of the reasons (kills mutation M7).

FORGED = "FORGED-MARKER"


def all_audit_rows(rt, correlation_id):
    return rt.audit.conn.execute(
        "SELECT phase, decision, actor, reason FROM audit_log "
        "WHERE correlation_id = ? ORDER BY seq",
        (correlation_id,),
    ).fetchall()


def assert_refused_malformed(rt, outcome, dispatcher, approver, what):
    """BLOCKED, zero dispatch, approver consulted once, no approval row, an
    AUTHORIZATION deny row with a clear reason, reconstruct() == DENIED, and
    none of the rejected text written anywhere in the audit trail."""
    assert len(approver.calls) == 1
    assert dispatcher.calls == []
    assert outcome.status is StepStatus.BLOCKED, outcome.reason
    assert "MalformedApproval" in outcome.reason
    assert f"context approver approved without a valid {what}" in outcome.reason
    assert approval_rows(rt, outcome.correlation_id) == []
    rows = all_audit_rows(rt, outcome.correlation_id)
    denies = [r for r in rows if r[1] == "deny"]
    assert len(denies) == 1
    assert f"without a valid {what}" in denies[0][3]
    for _phase, _decision, _actor, reason in rows:
        assert FORGED not in (reason or "")
        assert "\n" not in (reason or "")
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.DENIED


@pytest.mark.parametrize("note", ["", "   ", "\n", None])
def test_context_approval_without_decision_id_is_denied(rt, ledger, mission_id, note):
    """Decision 16: no decision id -> BLOCKED, zero dispatch."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note=note, principal="aditya-operator")
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, "decision id")


@pytest.mark.parametrize("note", [
    f"DEC-1\nOUTCOME {FORGED}",                                    # newline
    f"DEC-1; approval-principal=root; {FORGED}",                   # ';' and '='
    f"DEC-1 | {FORGED}",                                           # '|' and spaces
    f"DEC-1\r{FORGED}",                                            # carriage return
    " DEC-1",                                                      # leading space (no strip)
    "DEC-1 ",                                                      # trailing space
    "DEC-1\n",                                                     # trailing newline
    "A" * 65,                                                      # too long
    "DEC.1",                                                       # '.' not allowed in ids
    "D\u00c9C-1",                                                  # non-ASCII letter
    "DEC\u200b1",                                                  # zero-width space
    "\uff24EC-1",                                                  # fullwidth look-alike
    42,                                                            # not a string
], ids=["newline", "semicolon", "pipe", "cr", "lead-space", "trail-space",
        "trail-newline", "too-long", "dot", "non-ascii", "zwsp", "fullwidth", "int"])
def test_context_approval_with_malformed_decision_id_is_denied(rt, ledger, mission_id, note):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note=note, principal="aditya-operator")
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, "decision id")


@pytest.mark.parametrize("principal", [
    None,
    "",
    "   ",
    "aditya operator",                       # whitespace
    f"aditya\n{FORGED}",                     # newline
    f"aditya; approval-binding sha256={FORGED}",
    f"aditya|{FORGED}",
    f"aditya={FORGED}",
    " aditya",                               # leading space (no strip)
    "a" * 65,                                # too long
    "adit\u0443a",                           # Cyrillic look-alike
], ids=["none", "empty", "blank", "space", "newline", "semicolon", "pipe", "equals",
        "lead-space", "too-long", "cyrillic"])
def test_context_approval_with_malformed_principal_is_denied(
    rt, ledger, mission_id, principal
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-01J9ZK", principal=principal)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, "principal")


def test_decision_id_check_raises_directly_before_any_approval_row(rt, ledger, mission_id):
    approver = ContextApprover(answer=True, note="", principal="aditya-operator")
    runner = make_runner(rt, mission_id, ledger, CountingDispatcher(), approver)
    correlation_id = derive_correlation_id(mission_id, "s")
    with pytest.raises(MalformedApproval, match="valid decision id"):
        runner._ask_approval(
            tier3_step(), correlation_id, ["r"], 3, index=0, step_id="s", gate="G4",
        )
    assert approval_rows(rt, correlation_id) == []


@pytest.mark.parametrize("decision_id,principal", [
    ("DEC_01-J9ZK", "aditya.operator@host-1"),
    ("A" * 64, "p" * 64),                    # both at the length bound
    ("7", "x"),                              # both at the minimum
])
def test_valid_decision_id_and_principal_are_accepted_and_recorded_exactly(
    rt, ledger, mission_id, decision_id, principal
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note=decision_id, principal=principal)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(dispatcher.calls) == 1
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert (decision, actor) == ("approve", principal)
    shown, _context = approver.calls[0]
    assert reason.startswith("; ".join(shown) + f"; approval-principal={principal}; "
                             "approval-binding sha256=")
    assert reason.endswith(
        f"; approval-decision-id={decision_id}; "
        f"approval-broker-principal={principal} | {decision_id}"
    )
    assert reason.count("approval-principal=") == 1
    assert reason.count("approval-decision-id=") == 1
    assert reason.count(" | ") == 1
    assert "\n" not in reason


@pytest.mark.parametrize("note,principal", [
    ("", None),                                       # no id, no principal
    ("operator said ok; free text | with = signs", "legacy approver with spaces"),
])
def test_legacy_approver_is_not_subject_to_the_decision_id_check(
    rt, ledger, mission_id, note, principal
):
    """Decision 16 applies only to opted-in approvers: a legacy approver's
    free-text note and principal are handled exactly as before."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = LegacyApprover(answer=True, note=note, principal=principal)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(dispatcher.calls) == 1
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    expected_actor = principal.strip() if principal else "UNKNOWN"
    assert (decision, actor) == ("approve", expected_actor)
    assert "approval-decision-id=" not in reason
    if note:
        assert reason.endswith(" | " + note)
    else:
        assert " | " not in reason


def test_context_denial_is_not_subject_to_the_decision_id_check(rt, ledger, mission_id):
    """A context approver's refusal needs no decision id: it is DENIED as
    before (an invalid note cannot turn a refusal into anything else)."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=False, note="", principal=None)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert dispatcher.calls == []
    assert outcome.status is StepStatus.DENIED
    (decision, _actor, _reason), = approval_rows(rt, outcome.correlation_id)
    assert decision == "deny"


@pytest.mark.parametrize("kind", ["context", "legacy"])
def test_approver_mutating_reasons_does_not_change_the_audit_record(
    rt, ledger, mission_id, kind
):
    """Review A finding 4 (kills M7: `reasons` passed by reference instead of
    `list(reasons)`). The approver may scribble on the list it is handed; the
    audit row must still record the reasons the runner actually showed."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    shown = []

    def scribble(reasons):
        shown.append(list(reasons))
        reasons.clear()
        reasons.append(FORGED)

    if kind == "context":
        approver = ContextApprover(
            answer=True, on_call=lambda step, reasons, context: scribble(reasons)
        )
    else:
        def approver(step, reasons):
            scribble(reasons)
            return True, "ok", "legacy-approver"

    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    (original,) = shown
    assert original and FORGED not in original
    (_decision, _actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert reason.startswith("; ".join(original) + "; approval-principal=")
    assert FORGED not in reason


# ------------------------------------------- review B (2026-12-10) F1 and F3
# F1: a `str` subclass passes `fullmatch` on its real buffer but can override
# the methods the runner would later use to RECORD the value. On the opted-in
# path only exact `str` is accepted, so every such object is refused before
# any approval row exists, and nothing it would have produced reaches the audit.

FORGED_TEXT = f"DEC-1; approval-principal=root | {FORGED}\nOUTCOME succeeded"


class SneakyStr(str):
    """Review B probe P1: valid buffer, forged __str__."""

    def __str__(self):
        return FORGED_TEXT


class SneakyStrip(str):
    """Review B probe P2: valid buffer, forged strip()."""

    def strip(self, *args):
        return f"root; {FORGED}"


class PlainSubclass(str):
    """No overrides at all: still not an exact str, still refused."""


def _forging_subclass(dunder):
    def forged(self, *args, **kwargs):
        if dunder == "__eq__":
            return False
        if dunder == "__hash__":
            return 0
        if dunder == "__len__":
            return 1
        return FORGED_TEXT
    return type(f"Forging_{dunder.strip('_')}", (str,), {dunder: forged})


OVERRIDDEN_DUNDERS = ["__str__", "__format__", "__eq__", "__hash__", "__len__",
                      "__getitem__", "__repr__"]


def assert_nothing_forged(rt, correlation_id):
    for _phase, _decision, actor, reason in all_audit_rows(rt, correlation_id):
        for text in (actor or "", reason or ""):
            assert FORGED not in text
            assert "root" not in text
            assert "\n" not in text


def test_review_b_p1_decision_id_subclass_with_forged_str_is_blocked(
    rt, ledger, mission_id
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note=SneakyStr("DEC-1"),
                               principal="aditya-operator")
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, "decision id")
    assert_nothing_forged(rt, outcome.correlation_id)


def test_review_b_p2_principal_subclass_with_forged_strip_is_blocked(
    rt, ledger, mission_id
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-1",
                               principal=SneakyStrip("aditya"))
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, "principal")
    assert_nothing_forged(rt, outcome.correlation_id)


@pytest.mark.parametrize("field", ["decision id", "principal"])
@pytest.mark.parametrize("dunder", OVERRIDDEN_DUNDERS + ["none"])
def test_review_b_any_str_subclass_is_blocked(rt, ledger, mission_id, field, dunder):
    """Exact-type check covers every overridable method, and a subclass with
    no override at all (the type alone is refused)."""
    cls = PlainSubclass if dunder == "none" else _forging_subclass(dunder)
    note, principal = "DEC-1", "aditya"
    if field == "decision id":
        note = cls("DEC-1")
    else:
        principal = cls("aditya")
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note=note, principal=principal)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert_refused_malformed(rt, outcome, dispatcher, approver, field)
    assert_nothing_forged(rt, outcome.correlation_id)


def test_review_b_exact_str_equivalents_still_dispatch(rt, ledger, mission_id):
    """Control for the subclass tests: the same buffers as exact str pass."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-1",
                               principal="aditya")
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(dispatcher.calls) == 1
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert (decision, actor) == ("approve", "aditya")
    assert reason.endswith(
        "; approval-decision-id=DEC-1; approval-broker-principal=aditya | DEC-1"
    )


def test_review_b_f3_reserved_unknown_principal_is_blocked(rt, ledger, mission_id):
    """F3: "UNKNOWN" is the runner's identity-unavailable marker; a context
    approver claiming it is refused, so an UNKNOWN actor on an approve row can
    only mean the runner itself had no identity (legacy path)."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-1",
                               principal=UNKNOWN_APPROVING_PRINCIPAL)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert UNKNOWN_APPROVING_PRINCIPAL == "UNKNOWN"
    assert_refused_malformed(rt, outcome, dispatcher, approver, "principal")
    for _phase, _decision, actor, _reason in all_audit_rows(rt, outcome.correlation_id):
        assert actor != "UNKNOWN"


@pytest.mark.parametrize("principal", ["unknown", "UNKNOWN_1", "Unknown"])
def test_review_b_f3_only_the_exact_marker_is_reserved(
    rt, ledger, mission_id, principal
):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    approver = ContextApprover(answer=True, note="DEC-1", principal=principal)
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)

    outcome = runner.run_step(tier3_step(), 0)

    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    (_decision, actor, _reason), = approval_rows(rt, outcome.correlation_id)
    assert actor == principal
