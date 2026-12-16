"""JV-GOV-502 / JV-GOV-1052 (Council fix1215 W3 item 23): smart-home tier 2 is a per-domain
SERVICE allowlist on explicit entity targets of that same domain. Everything else is tier 3."""
import pytest

from jarvis_platform.tools.batch2 import smarthome


class _Resp:
    def raise_for_status(self):
        pass

    def json(self):
        return [{"ok": True}]


class _Http:
    def __init__(self):
        self.posts = []

    def post(self, url, headers=None, json=None, timeout=0, **kw):   # allow_redirects (JV-SEC-513)
        self.posts.append((url, json))
        return _Resp()


@pytest.fixture
def tools():
    h = _Http()
    smarthome.configure(smarthome.HomeAssistant("https://ha", "tok", h))
    yield {t["action"]: t["run"] for t in smarthome.TOOLS}, h
    smarthome.configure(None)


TIER3_NOW = [
    # media_player.play_media fetches and plays an arbitrary URL
    {"domain": "media_player", "service": "play_media", "entity_id": "media_player.tv",
     "data": {"media_content_id": "http://x/y.mp3", "media_content_type": "music"}},
    {"domain": "media_player", "service": "select_source", "entity_id": "media_player.tv"},
    {"domain": "media_player", "service": "turn_on", "entity_id": "media_player.tv"},
    # switch / input_boolean can front anything (a relay on a heater, a door strike)
    {"domain": "switch", "service": "turn_on", "entity_id": "switch.heater"},
    {"domain": "switch", "service": "toggle", "entity_id": ["switch.a", "switch.b"]},
    {"domain": "input_boolean", "service": "turn_on", "entity_id": "input_boolean.guard_mode"},
    # services not on the allowlist of an otherwise eligible domain
    {"domain": "light", "service": "made_up_service", "entity_id": "light.k"},
    {"domain": "fan", "service": "set_direction", "entity_id": "fan.f"},
    # broad or mixed targets
    {"domain": "light", "service": "turn_on", "entity_id": "light.k", "data": {"area_id": "all"}},
    {"domain": "light", "service": "turn_on", "entity_id": ["light.k", "fan.f"]},
    {"domain": "light", "service": "turn_on", "entity_id": ["light.k", "switch.heater"]},
    {"domain": "light", "service": "turn_on", "entity_id": "media_player.tv"},
    {"domain": "fan", "service": "turn_on", "entity_id": "light.k"},
]


@pytest.mark.parametrize("call", TIER3_NOW, ids=lambda c: f"{c['domain']}.{c['service']}")
def test_non_allowlisted_pair_or_target_is_tier3_through_the_tool(tools, call):
    by, h = tools
    assert smarthome.required_tier(call["domain"], call["service"], call["entity_id"],
                                   call.get("data")) == 3
    r = by["smarthome.control"](dict(call))
    assert r["ok"] is False and "tier 3" in r["error"], r
    assert h.posts == [], "tier-2 action reached Home Assistant"
    assert by["smarthome.secure"](dict(call))["ok"]          # the approved tier-3 path carries it
    assert len(h.posts) == 1


TIER2 = [("light", "turn_on"), ("light", "turn_off"), ("light", "toggle"),
         ("fan", "turn_on"), ("fan", "turn_off"), ("fan", "set_percentage"),
         ("media_player", "media_play"), ("media_player", "media_pause"),
         ("media_player", "media_stop"), ("media_player", "volume_set")]


@pytest.mark.parametrize("domain,service", TIER2)
def test_allowlisted_pairs_stay_tier2(tools, domain, service):
    by, h = tools
    call = {"domain": domain, "service": service, "entity_id": f"{domain}.x"}
    assert smarthome.required_tier(domain, service, call["entity_id"]) == 2
    assert by["smarthome.control"](dict(call))["ok"]
    assert len(h.posts) == 1
    r = by["smarthome.secure"](dict(call))                   # and the tier-3 action refuses tier 2
    assert r["ok"] is False and len(h.posts) == 1


def test_allowlist_is_exactly_the_ruled_set_and_catalog_text_matches():
    assert {(d, s) for d, ss in smarthome.TIER2_SERVICES.items() for s in ss} == set(TIER2)
    assert smarthome.TIER2_DOMAINS == frozenset({"light", "fan", "media_player"})
    desc = {t["action"]: t["description"] for t in smarthome.TOOLS}
    assert "switch" not in desc["smarthome.control"]
    assert "input_boolean" not in desc["smarthome.control"]
    for _d, s in TIER2:
        assert s in desc["smarthome.control"]
    assert smarthome.service_tier("media_player", "play_media") == 3
    assert smarthome.service_tier("light", "turn_on") == 2
