"""Home Assistant REST: list entities, call services. Token from secrets, never logged."""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, List, Optional

from ._common import fail, ok, safe, tool
from jarvis_platform.infra.secrets import get_secret

_ID = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
_SVC = re.compile(r"^[a-z_]+$")
TIER3_DOMAINS = frozenset({"lock", "alarm_control_panel", "cover", "siren"})
TIER3_SERVICES = frozenset({"unlock", "alarm_disarm", "open_cover", "disarm"})


def service_tier(domain: str, service: str) -> int:
    return 3 if domain in TIER3_DOMAINS or service in TIER3_SERVICES else 2


class HomeAssistant:
    def __init__(self, base_url: Optional[str] = None, token: Optional[str] = None,
                 http: Any = None) -> None:
        self.base = (base_url or os.environ.get("JARVIS_HA_URL", "http://homeassistant.local:8123")).rstrip("/")
        self._token, self._http = token, http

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
        r = self._req().get(f"{self.base}/api/states", headers=self._h(), timeout=10)
        r.raise_for_status()
        rows = [{"entity_id": s["entity_id"], "state": s["state"]} for s in r.json()]
        return [s for s in rows if not domain or s["entity_id"].startswith(domain + ".")]

    def call(self, domain: str, service: str, entity_id: str, data: Optional[dict] = None) -> Any:
        if not (_SVC.match(domain) and _SVC.match(service) and _ID.match(entity_id)):
            raise ValueError("invalid domain/service/entity_id")
        r = self._req().post(f"{self.base}/api/services/{domain}/{service}", headers=self._h(),
                             json={**(data or {}), "entity_id": entity_id}, timeout=10)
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
        if service_tier(d, s) != tier_check:
            return fail(f"{d}.{s} requires tier {service_tier(d, s)}; use the matching action")
        return ok(result=_ha().call(d, s, str(p["entity_id"]), p.get("data")))
    return run


TOOLS = [
    tool("smarthome.list", 0, ["smarthome"], _list, "List Home Assistant entities."),
    tool("smarthome.control", 2, ["smarthome"], _control(2), "Call a Home Assistant service (lights, switches...)."),
    tool("smarthome.secure", 3, ["smarthome", "smarthome.secure"], _control(3),
         "Locks, alarms, covers, sirens (tier 3)."),
]
