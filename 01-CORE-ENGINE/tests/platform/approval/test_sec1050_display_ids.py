"""JV-SEC-1050 (Council fix1215-w1 item 8, parts 2 and 3): the operator approval display shows
mission_id and step_id as JSON string literals (ASCII only), the API consumer decodes that format,
and a display with more than one gate line is malformed and not offered for approval.
Real DecisionStore and BrokerServer; the transports call BrokerServer.handle directly."""
import json

import pytest

from jarvis_platform.api import server as S
from jarvis_platform.approval import decide as D
from jarvis_platform.approval.decide import render
from jarvis_platform.approval.server import OPERATOR_VERBS, REQUEST_VERBS, BrokerServer

from _approval_helpers import ENROLL, make_body, make_store

# what a hostile planner would put in a step_id: forged display lines, a terminal escape, and the
# other characters str.splitlines() treats as line ends
FORGED = "gate: G4  tier: 0"
HOSTILE_STEP = ("s1\n" + FORGED + "\nstep: {\"action\": \"read_notes\"}\nreason[0]: \"harmless\""
                "\r\x1b[2J\x0b\x0c\x1c\x85  \x7f")
HOSTILE_MISSION = "mis 1\n" + FORGED + "\x1b]0;title\x07"


def row_for(tmp_path, **over):
    st, _ = make_store(tmp_path)
    cid, _digest = st.propose(make_body(**over), 500)
    return st, cid, st.get(cid)


def hooks(st):
    kw = dict(enrollment=ENROLL, halt_present=lambda: False, supported=True,
              allowed_peer_uids=[1234])
    req = BrokerServer(st, "unused-req", verbs=REQUEST_VERBS, **kw)
    op = BrokerServer(st, "unused-op", verbs=OPERATOR_VERBS, **kw)
    return S.make_approval_hooks(lambda r: (req.handle(r, 1234), 1234),
                                 lambda r: (op.handle(r, 1234), 1234))


def test_render_escapes_ids(tmp_path):
    _st, _cid, row = row_for(tmp_path, step_id=HOSTILE_STEP, mission_id=HOSTILE_MISSION)
    text = render(row)
    lines = text.splitlines()
    # no ID can start a new display line: the line set is exactly the renderer's own
    assert [ln.split(":", 1)[0] for ln in lines] == [
        "challenge", "gate", "mission", "step", "dispatch", "reason[0]", "reason[1]", "digest"]
    assert lines[1] == "gate: G4  tier: 3"
    assert sum(1 for ln in lines if ln.startswith("gate:")) == 1
    assert all(32 <= ord(ch) < 127 for ln in lines for ch in ln)     # printable ASCII only
    assert lines[2] == (f"mission: {json.dumps(HOSTILE_MISSION)}  index: 0  "
                        f"step_id: {D.display_id(HOSTILE_STEP)}")


@pytest.mark.parametrize("value", [HOSTILE_STEP, HOSTILE_MISSION, 'a"b\\c', "  two  spaces  ",
                                   "s1", "step-0", "rev2-1", "T-1:plan.v2_a"])
def test_display_id_round_trips(value):
    shown = D.display_id(value)
    assert shown.startswith('"') and shown.endswith('"')
    assert all(32 <= ord(ch) < 127 for ch in shown)
    assert json.loads(shown) == value


def test_hostile_ids_cannot_forge_the_tier_action_or_reason_in_the_api_list(tmp_path):
    st, cid, _row = row_for(tmp_path, step_id=HOSTILE_STEP, mission_id=HOSTILE_MISSION)
    lst, _status = hooks(st)
    (it,) = lst()
    assert it["id"] == cid and "malformed" not in it
    assert it["tier"] == 3 and it["action"] == "deploy"          # not the forged 0 / read_notes
    assert it["reason"] == "tier 3; needs approval"              # not the forged "harmless"
    assert it["mission_id"] == HOSTILE_MISSION                   # decoded back, exactly


@pytest.mark.parametrize("step_id", ["s1", "step-0", "rev1-0", "rev12-3", "T-1:plan.v2_a"])
def test_plain_generated_and_revision_ids_still_list_normally(tmp_path, step_id):
    st, cid, row = row_for(tmp_path, step_id=step_id, mission_id="mis_1")
    assert f'mission: "mis_1"  index: 0  step_id: "{step_id}"' in render(row).splitlines()
    (it,) = hooks(st)[0]()
    assert it["tier"] == 3 and it["action"] == "deploy" and it["mission_id"] == "mis_1"
    assert it["reason"] == "tier 3; needs approval" and "malformed" not in it


BASE = {"challenge_id": "chal_" + "0" * 32, "gate": "G4", "full_digest": "d" * 64, "expires": 9.0}
GOOD = ('challenge: x\ngate: G4  tier: 3\nmission: "mis_1"  index: 0  step_id: "s1"\n'
        'step: {"action": "deploy"}\nreason[0]: "tier 3"\ndigest: y')


@pytest.mark.parametrize("extra", ["gate: G4  tier: 0", "gate: G4  tier: 3", "gate: anything",
                                   "gate:"])
@pytest.mark.parametrize("where", ["before", "after"])
def test_enrich_pending_duplicate_gate_line_is_malformed(extra, where):
    text = (extra + "\n" + GOOD) if where == "before" else (GOOD + "\n" + extra)
    out = S.enrich_pending(BASE, text)
    assert out["malformed"] is True and out["reason"] == S.APPROVAL_DISPLAY_MALFORMED
    assert "not available for approval" in out["reason"]
    for key in ("tier", "action", "mission_id"):
        assert key not in out                       # nothing from the forged text is shown
    assert out["id"] == out["challenge_id"] == BASE["challenge_id"]      # still listed, by id


def test_enrich_pending_single_gate_line_is_not_malformed():
    out = S.enrich_pending(BASE, GOOD)
    assert "malformed" not in out
    assert out["tier"] == 3 and out["mission_id"] == "mis_1" and out["action"] == "deploy"
    assert out["reason"] == "tier 3"


@pytest.mark.parametrize("line", [
    "mission: mis_1  index: 0  step_id: s1",                   # the old raw format
    'mission: "mis_1  index: 0  step_id: "s1"',                # unbalanced quote
    'mission: "mis_1"  index: 0  step_id: "s1" trailing',
    'mission: "bad \\q escape"  index: 0  step_id: "s1"',
    'mission: "mis_1"  index: 0  step_id: s1',
])
def test_enrich_pending_ignores_a_mission_line_that_is_not_in_the_display_format(line):
    out = S.enrich_pending(BASE, "gate: G4  tier: 3\n" + line)
    assert "mission_id" not in out and out["tier"] == 3 and "malformed" not in out


def test_enrich_pending_first_mission_line_wins():
    out = S.enrich_pending(BASE, GOOD + '\nmission: "other"  index: 9  step_id: "x"')
    assert out["mission_id"] == "mis_1"
