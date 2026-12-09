"""Planner providers. Plan shape: {"goal": str, "steps": [{"step_id","action","args", optional branch keys}]}."""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict, Iterable, Optional


class ProviderError(RuntimeError):
    pass


class PlannerProvider:
    name = "base"

    def plan(self, goal: str, context: Optional[Dict[str, Any]] = None) -> dict:
        raise NotImplementedError


def allowed_tools(context: Optional[Dict[str, Any]]) -> list:
    """Allowed tool names: context['tools'] if given, else the jarvis_platform registry snapshot."""
    ctx = context or {}
    if "tools" in ctx:
        return sorted(set(ctx["tools"]))
    snap = ctx.get("snapshot")
    if snap is not None:
        return sorted(n for (k, n) in snap.entries if k == "tool")
    return []


def build_system_prompt(tools: Iterable[str], lessons_block: str = "") -> str:
    tl = "\n".join(f"- {t}" for t in sorted(set(tools))) or "- (none)"
    return (
        "You are the JARVIS planner. Output ONLY one JSON object, no prose, no code fences.\n"
        'Schema: {"goal": str, "steps": [{"step_id": "step-N", "action": <tool name>, '
        '"args": {}}]}\n'
        "Steps run in order. Use at most 25 steps, and at most 3 high-risk steps. "
        "No cycles, no backward references.\n"
        "ALLOWED TOOLS (use no others):\n" + tl + "\n" + lessons_block
    )


def parse_plan_json(text: str) -> dict:
    """Strict parsing: the whole text must be one JSON object (a lone code fence is tolerated)."""
    t = (text or "").strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            t = "\n".join(lines[1:-1]).strip()
    try:
        obj = json.loads(t)
    except ValueError as exc:
        raise ProviderError(f"provider output is not JSON: {exc}") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("steps"), list):
        raise ProviderError("provider output must be an object with a 'steps' list")
    return obj


class FakeProvider(PlannerProvider):
    """Deterministic: one step per allowed tool (first N), in sorted order."""
    name = "fake"

    def __init__(self, max_steps: int = 3, plan: Optional[dict] = None):
        self.max_steps = max_steps
        self._plan = plan
        self.calls = 0

    def plan(self, goal, context=None):
        self.calls += 1
        if self._plan is not None:
            return json.loads(json.dumps(self._plan))
        tools = allowed_tools(context)[: self.max_steps]
        return {"goal": goal, "steps": [
            {"step_id": f"step-{i}", "action": t, "args": {}} for i, t in enumerate(tools)]}


class ClaudeProvider(PlannerProvider):
    name = "claude"

    def __init__(self, model: Optional[str] = None, client: Any = None, max_tokens: int = 2048):
        self.model = model or os.environ.get("JARVIS_CLAUDE_MODEL", "claude-sonnet-5-5")
        self._client = client
        self.max_tokens = max_tokens

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic  # lazy
            except ImportError:
                raise ProviderError("anthropic SDK not installed") from None
            key = os.environ.get("ANTHROPIC_API_KEY")
            if not key:
                try:
                    from jarvis_platform.infra.secrets import get_secret
                    key = get_secret("ANTHROPIC_API_KEY")
                except Exception:
                    key = None
            if not key:
                raise ProviderError("no Anthropic API key available")
            self._client = anthropic.Anthropic(api_key=key)
        return self._client

    def complete(self, system: str, user: str) -> str:
        """Raw text completion (used by the build RoleLLM adapter)."""
        client = self._get_client()
        try:
            resp = client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=system,
                messages=[{"role": "user", "content": user}])
        except Exception as exc:  # never include request headers/keys
            raise ProviderError(f"claude call failed: {type(exc).__name__}") from None
        return "".join(getattr(b, "text", "") for b in resp.content)

    def plan(self, goal, context=None):
        system = build_system_prompt(allowed_tools(context), (context or {}).get("lessons_block", ""))
        return parse_plan_json(self.complete(system, f"GOAL: {goal}"))


class OllamaProvider(PlannerProvider):
    name = "ollama"

    def __init__(self, model: Optional[str] = None, url: Optional[str] = None, timeout: float = 120.0):
        self.model = model or os.environ.get("JARVIS_OLLAMA_MODEL", "llama3.1")
        self.url = (url or os.environ.get("JARVIS_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
        self.timeout = timeout

    def plan(self, goal, context=None):
        system = build_system_prompt(allowed_tools(context), (context or {}).get("lessons_block", ""))
        return parse_plan_json(self.complete(system, f"GOAL: {goal}"))

    def complete(self, system: str, user: str) -> str:
        """Raw text completion (used by the build RoleLLM adapter)."""
        body = json.dumps({"model": self.model, "stream": False, "format": "json",
                           "messages": [{"role": "system", "content": system},
                                        {"role": "user", "content": user}]}).encode()
        req = urllib.request.Request(self.url + "/api/chat", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode())
        except Exception as exc:
            raise ProviderError(f"ollama call failed: {type(exc).__name__}") from None
        return (data.get("message") or {}).get("content", "")