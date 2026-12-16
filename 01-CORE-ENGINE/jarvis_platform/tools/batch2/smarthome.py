"""Home Assistant REST: list entities, call services. Token from secrets, never logged.

Tier classification (audit 2026-12-10, FIX-P4B). The tier of a service call is decided from
the service domain, the service name AND every target the call names:
  * tier 2 only when the service domain and the domain of EVERY target entity are in
    TIER2_DOMAINS (an allowlist) and the service is not in TIER3_SERVICES;
  * tier 3 for everything else: lock/alarm/cover/siren entities, generic services that can
    act on any entity (homeassistant.*, script.*, button.*, scene.*, automation.*, group.*),
    any area_id / device_id / floor_id / label_id target, and any domain this module does not
    know (fail closed);
  * a call with no target at all, or with a malformed target, is refused outright.
`smarthome.control` (tier 2) refuses every tier-3 call; `smarthome.secure` (tier 3, human
approval) carries them.
"""
from __future__ import annotations

import ipaddress
import os
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from ._common import fail, ok, safe, tool
from jarvis_platform.infra.secrets import get_secret

_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")
_SVC = re.compile(r"[a-z_]+")
# Allowlist: the only domains a tier-2 (unattended at ACT_AND_REPORT) call may touch.
TIER2_DOMAINS = frozenset({"light", "switch", "fan", "media_player", "input_boolean"})
# Named for documentation and tests; anything outside TIER2_DOMAINS is tier 3 anyway.
TIER3_DOMAINS = frozenset({"lock", "alarm_control_panel", "cover", "siren", "valve"})
GENERIC_DOMAINS = frozenset({"homeassistant", "script", "button", "input_button", "scene",
                             "automation", "group"})
TIER3_SERVICES = frozenset({"unlock", "alarm_disarm", "open_cover", "disarm"})
_BROAD_TARGETS = ("area_id", "device_id", "floor_id", "label_id")


def service_tier(domain: str, service: str) -> int:
    """Tier from domain/service alone (no target). Prefer required_tier()."""
    return 2 if domain in TIER2_DOMAINS and service not in TIER3_SERVICES else 3


def _ids(v: Any) -> List[str]:
    """Entity ids from a str or a list of str; anything else (incl. 'all', 'a.b, c.d') is refused."""
    if v is None:
        return []
    items = [v] if isinstance(v, str) else v
    if not isinstance(items, (list, tuple)):
        raise ValueError("invalid entity_id")
    out: List[str] = []
    for e in items:
        if not isinstance(e, str) or not _ID.fullmatch(e):
            raise ValueError("invalid entity_id")
        out.append(e)
    return out


def targets(entity_id: Any = None, data: Any = None) -> Tuple[List[str], bool]:
    """(every entity id the call names, whether it also names a broad/unknown target)."""
    if data is not None and not isinstance(data, dict):
        raise ValueError("data must be an object")
    data = data or {}
    ids = _ids(entity_id) + _ids(data.get("entity_id"))
    broad = any(k in data for k in _BROAD_TARGETS)
    tgt = data.get("target")
    if tgt is not None:
        if not isinstance(tgt, dict):
            raise ValueError("data.target must be an object")
        ids += _ids(tgt.get("entity_id"))
        broad = broad or any(k != "entity_id" for k in tgt)   # area/device/floor/label or unknown key
    return list(dict.fromkeys(ids)), broad


def required_tier(domain: str, service: str, entity_id: Any = None, data: Any = None) -> int:
    """2 or 3 for this exact call; ValueError when it is malformed or names no target."""
    if not (isinstance(domain, str) and isinstance(service, str)
            and _SVC.fullmatch(domain) and _SVC.fullmatch(service)):
        raise ValueError("invalid domain/service")
    ids, broad = targets(entity_id, data)
    if not ids and not broad:
        raise ValueError("entity_id required")
    if broad or service_tier(domain, service) == 3:
        return 3
    if any(i.split(".", 1)[0] not in TIER2_DOMAINS for i in ids):
        return 3
    return 2


DEFAULT_HA_URL = "https://homeassistant.local:8123"


def _loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checked_base_url(url: Any) -> str:
    """JV-SEC-513: the bearer token is sent only over HTTPS, or over HTTP to a loopback host.
    Raises ValueError for anything else (cleartext LAN, other schemes, credentials in the URL)."""
    if not isinstance(url, str) or not url.strip() or any(c in url for c in "\x00\r\n "):
        raise ValueError("Home Assistant URL refused: empty or malformed")
    u = urlsplit(url.strip())
    try:
        host = u.hostname or ""
        creds = u.username is not None or u.password is not None
    except ValueError:
        raise ValueError("Home Assistant URL refused: malformed") from None
    if creds or not host:
        raise ValueError("Home Assistant URL refused: no host, or credentials in the URL")
    scheme = u.scheme.lower()
    if scheme == "https" or (scheme == "http" and _loopback(host)):
        return url.strip().rstrip("/")
    raise ValueError("Home Assistant URL refused: use https:// (plain http only for a loopback "
                     "host); the token must not cross the network in cleartext")


class HomeAssistant:
    def __init__(self, base_url: Optional[str] = None, token: Optional[str] = None,
                 http: Any = None) -> None:
        # explicit and environment URLs are both checked (JV-SEC-513)
        self.base = checked_base_url(base_url or os.environ.get("JARVIS_HA_URL", DEFAULT_HA_URL))
        self._token, self._http = token, http

    @staticmethod
    def _no_redirect(r: Any) -> Any:
        """JV-SEC-513: redirects are never followed (allow_redirects=False), so the token cannot
        be carried to another destination; a redirect answer is an error."""
        code = getattr(r, "status_code", 200)
        if isinstance(code, int) and 300 <= code < 400:
            raise RuntimeError(f"Home Assistant answered a redirect (HTTP {code}): refused, "
                               "redirects are not followed")
        return r

    def _h(self) -> Dict[str, str]:
        t = self._token or get_secret("ha_token")
        if not t:
            raise RuntimeError("no Home Assistant token configured")
        return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}

    def _req(self):
        if self._http is None:
            import requests  # lazy
            self._http = requests
        return self._http

    def entities(self, domain: Optional[str] = None) -> List[Dict[str, Any]]:
        r = self._no_redirect(self._req().get(f"{self.base}/api/states", headers=self._h(),
                                              timeout=10, allow_redirects=False))
        r.raise_for_status()
        rows = [{"entity_id": s["entity_id"], "state": s["state"]} for s in r.json()]
        return [s for s in rows if not domain or s["entity_id"].startswith(domain + ".")]

    def call(self, domain: str, service: str, entity_id: Any = None, data: Optional[dict] = None) -> Any:
        """POST one service call. No tier decision here: callers gate with required_tier()."""
        required_tier(domain, service, entity_id, data)        # shape validation (raises ValueError)
        body = dict(data or {})
        top = list(dict.fromkeys(_ids(entity_id) + _ids(body.get("entity_id"))))
        if top:
            body["entity_id"] = top[0] if len(top) == 1 else top
        r = self._no_redirect(self._req().post(f"{self.base}/api/services/{domain}/{service}",
                                               headers=self._h(), json=body, timeout=10,
                                               allow_redirects=False))
        r.raise_for_status()
        return r.json()


_HA: Optional[HomeAssistant] = None


def configure(ha: Optional[HomeAssistant]) -> None:
    global _HA
    _HA = ha


def _ha() -> HomeAssistant:
    return _HA or HomeAssistant()


@safe
def _list(p: dict) -> dict:
    return ok(entities=_ha().entities(p.get("domain")))


def _control(tier_check: int):
    @safe
    def run(p: dict) -> dict:
        d, s = str(p["domain"]), str(p["service"])
        need = required_tier(d, s, p.get("entity_id"), p.get("data"))
        if need != tier_check:
            return fail(f"{d}.{s} on this target requires tier {need}; use the matching action")
        return ok(result=_ha().call(d, s, p.get("entity_id"), p.get("data")))
    return run


TOOLS = [
    tool("smarthome.list", 0, ["smarthome"], _list, "List Home Assistant entities."),
    tool("smarthome.control", 2, ["smarthome"], _control(2),
         "Call a Home Assistant service on light/switch/fan/media_player/input_boolean entities only."),
    tool("smarthome.secure", 3, ["smarthome", "smarthome.secure"], _control(3),
         "Locks, alarms, covers, sirens, scripts/scenes/automations, area or device targets (tier 3)."),
]
