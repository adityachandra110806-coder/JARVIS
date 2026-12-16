"""fix1215 C2 (COUNCIL-fix1215-w1 item 12): the kernel store
security/approval_broker.py is the SOLE approval authority, and the platform
approval package is protected trust-path code.

- The platform BrokerServer's CONSUME never approves and never touches its
  DecisionStore, even for a challenge an operator approved there.
- The platform BrokerApprover takes `context` as a required keyword-only
  argument (Review B F4), and through the real MissionRunner it never
  dispatches a Tier-3 step.
- Every jarvis_platform/approval module is in FORBIDDEN_RELATIVE and is a
  PROTECTED source artifact.
"""
import inspect
import os
import sys

import pytest

from _approval_helpers import ENROLL, approve, make_body, make_store
from jarvis_platform.approval.client import BrokerApprover, propose
import jarvis_platform.approval.server as server_module
from jarvis_platform.approval.server import BrokerServer
from security.protected_state_registry import SOURCE_ARTIFACTS, Classification
from security.scope_guard import FORBIDDEN_RELATIVE

UID = 1234
APPROVAL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), "jarvis_platform", "approval")


def server(tmp_path):
    st, _ = make_store(tmp_path)
    srv = BrokerServer(st, str(tmp_path / "s.sock"), enrollment=ENROLL,
                       halt_present=lambda: False, supported=True, allowed_peer_uids={UID})
    return srv, st


def test_platform_consume_never_approves_even_an_approved_challenge(tmp_path):
    srv, st = server(tmp_path)
    t = lambda req: (srv.handle(req, UID), UID)  # noqa: E731
    cid, _ = propose(t, make_body(), UID)
    approve(st, cid)
    assert st.get(cid)["state"] == "approved"
    ap = BrokerApprover(cid, t, expected_uid=UID, supported=True)
    not_authority = getattr(server_module, "NOT_AN_AUTHORITY", "<constant missing>")
    assert ap(context=make_body()) == (False, not_authority, None)
    assert st.get(cid)["state"] == "approved"  # untouched: not spent, not invalidated


def test_platform_broker_approver_requires_keyword_only_context():
    param = inspect.signature(BrokerApprover.__call__).parameters["context"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default is inspect.Parameter.empty
    assert BrokerApprover.__dict__["accepts_context"] is True


def test_every_platform_approval_module_is_protected():
    modules = sorted(f for f in os.listdir(APPROVAL_DIR) if f.endswith(".py"))
    assert modules, APPROVAL_DIR
    protected = {a.relative_path for a in SOURCE_ARTIFACTS if a.classification is Classification.PROTECTED}
    for name in modules:
        rel = f"jarvis_platform/approval/{name}"
        assert rel in FORBIDDEN_RELATIVE, rel
        assert rel in protected, rel
