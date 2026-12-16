"""fix1215 C2 (COUNCIL-fix1215-w1 item 12): F-102 S2 Review B F2 and F4 closures
in core/mission_runner.py.

F2: a context approver's refusal identity is validated (else the
identity-unavailable marker) and its refusal text stays out of every
decision-id field. F4: a context approver must declare the plain class
attribute `accepts_context = True` and take a required keyword-only
`context`; any other declaration is BLOCKED with zero dispatch and no
approval row, never silently treated as a legacy approver.
"""

import json

import pytest

from core.autonomy import AutonomyLevel
from core.mission_runner import StepStatus, UNKNOWN_APPROVING_PRINCIPAL
from tests.test_mission_runner_approval_context import (  # noqa: F401 (fixtures)
    ContextApprover,
    CountingDispatcher,
    approval_rows,
    env,
    ledger,
    make_runner,
    mission_id,
    operator_sets,
    rt,
    tier3_step,
)


def run(rt, ledger, mission_id, approver):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    outcome = runner.run_step(tier3_step(), 0)
    return outcome, dispatcher


# ------------------------------------------------------------------- F2

FORGED_NOTE = "x; approval-decision-id=DEC-FAKE\nFORGED-REVB | y=z"


@pytest.mark.parametrize("principal", ["root\nFORGED-REVB", "a b", "x" * 65, None,
                                       "UNKNOWN"])
def test_f2_context_refusal_with_invalid_identity_records_unknown(
        rt, ledger, mission_id, principal):
    outcome, dispatcher = run(rt, ledger, mission_id,
                              ContextApprover(answer=False, note=FORGED_NOTE,
                                              principal=principal))
    assert outcome.status is StepStatus.DENIED and dispatcher.calls == []
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert decision == "deny" and actor == UNKNOWN_APPROVING_PRINCIPAL


def test_f2_context_refusal_text_stays_out_of_decision_id_fields(rt, ledger, mission_id):
    outcome, dispatcher = run(rt, ledger, mission_id,
                              ContextApprover(answer=False, note=FORGED_NOTE,
                                              principal="aditya-operator"))
    assert outcome.status is StepStatus.DENIED and dispatcher.calls == []
    (decision, actor, reason), = approval_rows(rt, outcome.correlation_id)
    assert actor == "aditya-operator"
    assert "approval-decision-id=" not in reason and "\n" not in reason
    assert "DEC-FAKE" in reason  # kept, but only inside the escaped literal
    literal = reason.split("approval-refusal-json:", 1)[1]
    assert json.loads(literal) == FORGED_NOTE


def test_f2_refusal_note_is_bounded(rt, ledger, mission_id):
    outcome, _ = run(rt, ledger, mission_id,
                     ContextApprover(answer=False, note="n" * 5000, principal="aditya"))
    (_, _, reason), = approval_rows(rt, outcome.correlation_id)
    assert len(reason) < 2000 and "<truncated>" in reason


# ------------------------------------------------------------------- F4

class PropertyRaisingAttributeError:
    """Review B probe P9: a property that raises AttributeError used to fall
    back silently to the legacy path and DISPATCH."""

    @property
    def accepts_context(self):
        raise AttributeError("hidden")

    def __call__(self, step, reasons, **kw):
        self.called = True
        return True, "free text", "aditya-operator"


class PropertyTrue:
    @property
    def accepts_context(self):
        return True

    def __call__(self, step, reasons, *, context):
        return True, "DEC-01", "aditya-operator"


class OptionalContext:
    accepts_context = True

    def __call__(self, step, reasons, *, context=None):
        return True, "DEC-01", "aditya-operator"


class PositionalContext:
    accepts_context = True

    def __call__(self, step, reasons, context):
        return True, "DEC-01", "aditya-operator"


class KwargsOnly:
    accepts_context = True

    def __call__(self, step, reasons, **kw):
        return True, "DEC-01", "aditya-operator"


class InstanceTrue:
    def __init__(self):
        self.accepts_context = True

    def __call__(self, step, reasons, *, context):
        return True, "DEC-01", "aditya-operator"


@pytest.mark.parametrize("make", [PropertyRaisingAttributeError, PropertyTrue, OptionalContext,
                                  PositionalContext, KwargsOnly, InstanceTrue],
                         ids=lambda c: c.__name__)
def test_f4_malformed_context_declaration_blocks(rt, ledger, mission_id, make):
    outcome, dispatcher = run(rt, ledger, mission_id, make())
    assert outcome.status is StepStatus.BLOCKED, outcome.reason
    assert dispatcher.calls == []
    assert approval_rows(rt, outcome.correlation_id) == []


def test_f4_plain_class_attribute_and_required_keyword_still_dispatch(rt, ledger, mission_id):
    approver = ContextApprover(answer=True)
    outcome, dispatcher = run(rt, ledger, mission_id, approver)
    assert outcome.status is StepStatus.DISPATCHED, outcome.reason
    assert len(dispatcher.calls) == 1 and approver.calls[0][1] is not None
