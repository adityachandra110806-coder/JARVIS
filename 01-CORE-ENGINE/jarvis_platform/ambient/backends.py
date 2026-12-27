"""Ambient output backends. Heavy deps are imported lazily; secrets are never logged."""
from __future__ import annotations

import json
import logging
import os
import sys
import urllib.request
from typing import Callable, List, Optional, Tuple

from jarvis_platform.infra.secrets import get_secret

log = logging.getLogger("jarvis.ambient")


class AmbientBackend:
    """A sink for (state, message, spec). `send` returns True on delivery; never raises."""
    name = "base"

    def send(self, state: str, message: str, spec: dict) -> bool:  # pragma: no cover
        raise NotImplementedError

    def availability(self) -> Optional[str]:
        """None when the backend is configured and could deliver; otherwise WHY it cannot (no
        secret values in the text). Checked before every notice so nothing claims a delivery that
        cannot happen."""
        return None


class ConsoleBackend(AmbientBackend):
    name = "console"

    def __init__(self, stream=None):
        self.stream = stream

    def send(self, state, message, spec):
        out = self.stream or sys.stdout
        try:
            out.write(f"[JARVIS:{state}] {message}\n")
            return True
        except Exception:
            return False


class FakeBackend(AmbientBackend):
    """Records calls; for tests."""
    name = "fake"

    def __init__(self, ok: bool = True):
        self.calls: List[Tuple[str, str, dict]] = []
        self.ok = ok

    def send(self, state, message, spec):
        self.calls.append((state, message, dict(spec)))
        return self.ok


class TTSBackend(AmbientBackend):
    """Speak via pyttsx3 (uses Windows SAPI on Windows). Lazily imported; unavailable -> False."""
    name = "tts"

    def __init__(self, engine_factory: Optional[Callable[[], object]] = None,
                 require_opt_in: bool = False):
        self._factory = engine_factory
        self._engine = None
        # Production: a background daemon must not start talking unless the operator turned it on.
        self.require_opt_in = require_opt_in

    def availability(self):
        if self._factory is not None:
            return None
        if self.require_opt_in and os.environ.get("JARVIS_AMBIENT_TTS", "").strip().lower() not in (
                "1", "on", "true", "yes"):
            return "not enabled (set JARVIS_AMBIENT_TTS=1)"
        import importlib.util
        try:
            found = importlib.util.find_spec("pyttsx3") is not None
        except (ImportError, ValueError):
            found = False
        return None if found else "pyttsx3 not installed"

    def _get_engine(self):
        if self._engine is None:
            if self._factory is not None:
                self._engine = self._factory()
            else:
                import pyttsx3  # lazy
                self._engine = pyttsx3.init()
        return self._engine

    def send(self, state, message, spec):
        if not spec.get("speak"):
            return False
        try:
            eng = self._get_engine()
            eng.say(message)
            eng.runAndWait()
            return True
        except Exception as exc:
            log.warning("tts unavailable: %s", type(exc).__name__)
            return False


def _post(url: str, data: bytes, headers: dict, timeout: float = 5.0) -> int:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (operator-configured URL)
        return r.status


class HomeAssistantLightBackend(AmbientBackend):
    """Set a light via Home Assistant REST. URL/token come from secrets/env, never logged."""
    name = "home_assistant_light"

    def __init__(self, entity_id: Optional[str] = None, poster: Callable[..., int] = _post,
                 url: Optional[str] = None, token: Optional[str] = None):
        self.entity_id = entity_id or os.environ.get("JARVIS_AMBIENT_LIGHT_ENTITY", "")
        self._poster = poster
        self._url = url
        self._token = token

    def availability(self):
        missing = [n for n, v in (("ha_url secret", self._url or get_secret("ha_url")),
                                  ("ha_token secret", self._token or get_secret("ha_token")),
                                  ("JARVIS_AMBIENT_LIGHT_ENTITY", self.entity_id)) if not v]
        return ("home assistant not configured (missing: " + ", ".join(missing) + ")") if missing else None

    def send(self, state, message, spec):
        light = spec.get("light")
        url = self._url or get_secret("ha_url")
        token = self._token or get_secret("ha_token")
        if not light or not url or not token or not self.entity_id:
            return False
        body = {"entity_id": self.entity_id}
        if light.get("off"):
            endpoint = "turn_off"
        else:
            endpoint = "turn_on"
            body["rgb_color"] = list(light["rgb"])
            body["brightness_pct"] = int(light.get("brightness", 50))
        try:
            status = self._poster(url.rstrip("/") + "/api/services/light/" + endpoint,
                                  json.dumps(body).encode(),
                                  {"Authorization": "Bearer " + token,
                                   "Content-Type": "application/json"})
            return 200 <= status < 300
        except Exception as exc:
            log.warning("home assistant call failed: %s", type(exc).__name__)
            return False


class NtfyBackend(AmbientBackend):
    """Phone notification via an ntfy/webhook URL (secret `ntfy_url` or JARVIS_SECRET_NTFY_URL)."""
    name = "ntfy"

    def __init__(self, poster: Callable[..., int] = _post, url: Optional[str] = None):
        self._poster = poster
        self._url = url

    def availability(self):
        return None if (self._url or get_secret("ntfy_url")) else "ntfy not configured (ntfy_url secret not set)"

    def send(self, state, message, spec):
        if not spec.get("notify"):
            return False
        url = self._url or get_secret("ntfy_url")
        if not url:
            return False
        try:
            status = self._poster(url, message.encode(), {"Title": "JARVIS " + state,
                                                          "Priority": str(spec.get("priority", 3))})
            return 200 <= status < 300
        except Exception as exc:
            log.warning("notify failed: %s", type(exc).__name__)
            return False