import copy

from jarvis_platform.approval.decide import Enrollment, FakeAuthenticator, decide
from jarvis_platform.approval.store import DecisionStore


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def make_body(**over):
    b = {
        "v": 1, "kind": "route-approval", "gate": "G4", "mission_id": "m1", "index": 0,
        "step_id": "s1", "step": {"action": "deploy", "args": {"a": 1}},
        "route_digest": "r" * 16, "approval_content_sha256": "ab" * 32,
        "effective_risk_tier": 3, "reasons": ["tier 3", "needs approval"],
        "dispatch": {"executable": "codex", "model": "m", "sandbox_mode": "ro",
                     "timeout_seconds": 60},
    }
    b = copy.deepcopy(b)
    b.update(over)
    return b


ENROLL = Enrollment({1001: ("aditya", 1)}, {"aditya": 1})


def make_store(tmp_path, clock=None, boot="boot1", epoch="e1", name="a.db"):
    clock = clock or Clock()
    st = DecisionStore(str(tmp_path / name), clock=clock, boot_id=lambda: boot,
                       epoch=lambda: epoch)
    return st, clock


def approve(st, cid, uid=1001, auth=None, enrollment=ENROLL, typed=None):
    row = st.get(cid)
    phrase = "APPROVE " + row["full_digest"][:8]
    return decide(st, cid, sudo_uid=uid, enrollment=enrollment,
                  authenticator=auth or FakeAuthenticator(), tty="pts/1", boot_id="boot1",
                  read_line=lambda: (phrase if typed is None else typed) + "\n",
                  platform_ok=True)


def consume(st, cid, body, live=lambda p, g: True, halt=lambda: False, gate=None, peer=500):
    from jarvis_platform.approval.protocol import ChallengeBody
    cb = ChallengeBody.from_dict(body)
    return st.consume(cid, cb.digest(), gate or cb.gate, peer_uid=peer, generation_live=live,
                      halt_present=halt)
