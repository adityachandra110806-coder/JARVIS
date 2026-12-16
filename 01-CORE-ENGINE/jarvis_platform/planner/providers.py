"""Planner providers. Plan shape: {"goal": str, "steps": [{"step_id","action","args", optional branch keys}]}."""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Dict, Iterable, Optional


class ProviderError(RuntimeError):
    pass


class ProviderUnavailable(ProviderError):
    """The provider could not be reached at all (SDK missing, no key, call/transport failure).
    Distinct from a provider that answered with an unusable plan."""


class ProviderNotSent(ProviderUnavailable):
    """JV-REL-408: the call failed BEFORE anything was sent (no SDK, no API key): the metered
    boundary releases the attempt's budget reservation instead of charging it."""


# JV-REL-408: the metered Claude client's per-request timeout (seconds) and SDK retries (none:
# a retry would be an unmetered extra attempt).
CLAUDE_TIMEOUT_S = 120.0
CLAUDE_SDK_MAX_RETRIES = 0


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


def tool_catalog_of(context: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Optional {tool: {"tier": int, "description": str}} from context['tool_catalog'] (informational)."""
    cat = (context or {}).get("tool_catalog")
    return cat if isinstance(cat, dict) else {}


def _tool_line(name: str, catalog: Dict[str, Dict[str, Any]]) -> str:
    info = catalog.get(name)
    if not isinstance(info, dict):
        return f"- {name}"
    line = f"- {name} (tier {info.get('tier')})"
    desc = info.get("description")
    if isinstance(desc, str) and desc.strip():
        line += f": {' '.join(desc.split())[:160]}"
    return line


def build_system_prompt(tools: Iterable[str], lessons_block: str = "",
                        catalog: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    """`catalog` adds each tool's registered risk tier (and description) to its line. The tier shown
    is informational: the platform stamps the registered tier as a floor whatever the plan declares."""
    cat = catalog or {}
    tl = "\n".join(_tool_line(t, cat) for t in sorted(set(tools))) or "- (none)"
    tiers = ("Each tool has a fixed risk tier (0 read-only .. 3 needs human approval). The platform "
             "enforces the registered tier whatever a step declares; a tier-3 step waits for a human.\n"
             if cat else "")
    return (
        "You are the JARVIS planner. Output ONLY one JSON object, no prose, no code fences.\n"
        'Schema: {"goal": str, "steps": [{"step_id": "step-N", "action": <tool name>, '
        '"args": {}}]}\n'
        "Steps run in order. Use at most 25 steps, and at most 3 high-risk (tier 3) steps. "
        "No cycles, no backward references.\n" + tiers +
        "ALLOWED TOOLS (use no others):\n" + tl + "\n" + lessons_block
    )


def _revision_note(context: Optional[Dict[str, Any]]) -> str:
    """One bounded line telling the model this is a re-plan after a failed step."""
    ctx = context or {}
    if "revision" not in ctx:
        return ""
    fs = ctx.get("failed_step")
    action = fs.get("action") if isinstance(fs, dict) else None
    return (f"\nREVISION {ctx.get('revision')}: step {ctx.get('failed_index')} "
            f"(action {action!r}) failed: {str(ctx.get('failure_reason', ''))[:200]}. "
            "Produce a complete new plan for the same goal.")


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


def usage_counts(usage: Any, input_keys=("input_tokens", "cache_creation_input_tokens",
                                         "cache_read_input_tokens"),
                 output_keys=("output_tokens",)) -> Optional[Dict[str, int]]:
    """Token counts as the provider's API reported them (WP-06 usage capture), or None when the
    response carries none. `usage` is an SDK object or a dict. Cache tokens count as input tokens."""
    if usage is None:
        return None

    def get(k):
        v = usage.get(k) if isinstance(usage, dict) else getattr(usage, k, None)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None

    tin = [get(k) for k in input_keys]
    tout = [get(k) for k in output_keys]
    if tin[0] is None and tout[0] is None:
        return None
    return {"input_tokens": sum(v or 0 for v in tin), "output_tokens": sum(v or 0 for v in tout)}


class FakeProvider(PlannerProvider):
    """Deterministic: one step per allowed tool (first N), in sorted order."""
    name = "fake"
    calls_a_model = False   # offline: the metered boundary reserves and charges nothing (GOV-406)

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
        self.last_usage: Optional[Dict[str, int]] = None   # token counts of the last call (WP-06)

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic  # lazy
            except ImportError:
                raise ProviderNotSent("anthropic SDK not installed") from None
            key = os.environ.get("ANTHROPIC_API_KEY")
            if not key:
                try:
                    from jarvis_platform.infra.secrets import get_secret
                    key = get_secret("ANTHROPIC_API_KEY")
                except Exception:
                    key = None
            if not key:
                raise ProviderNotSent("no Anthropic API key available")
            self._client = anthropic.Anthropic(api_key=key, timeout=CLAUDE_TIMEOUT_S,
                                               max_retries=CLAUDE_SDK_MAX_RETRIES)
        return self._client

    def complete(self, system: str, user: str) -> str:
        """Raw text completion (used by the build RoleLLM adapter)."""
        client = self._get_client()     # ProviderNotSent: nothing was sent
        try:
            resp = client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=system,
                messages=[{"role": "user", "content": user}])
        except Exception as exc:  # never include request headers/keys
            raise ProviderUnavailable(f"claude call failed: {type(exc).__name__}") from None
        self.last_usage = usage_counts(getattr(resp, "usage", None))
        return "".join(getattr(b, "text", "") for b in resp.content)

    def plan(self, goal, context=None):
        system = build_system_prompt(allowed_tools(context), (context or {}).get("lessons_block", ""),
                                     tool_catalog_of(context))
        return parse_plan_json(self.complete(system, f"GOAL: {goal}" + _revision_note(context)))


class OllamaProvider(PlannerProvider):
    name = "ollama"

    def __init__(self, model: Optional[str] = None, url: Optional[str] = None, timeout: float = 120.0):
        self.model = model or os.environ.get("JARVIS_OLLAMA_MODEL", "llama3.1")
        self.url = (url or os.environ.get("JARVIS_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
        self.timeout = timeout
        self.last_usage: Optional[Dict[str, int]] = None   # token counts of the last call (WP-06)

    def plan(self, goal, context=None):
        system = build_system_prompt(allowed_tools(context), (context or {}).get("lessons_block", ""),
                                     tool_catalog_of(context))
        return parse_plan_json(self.complete(system, f"GOAL: {goal}" + _revision_note(context)))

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
            raise ProviderUnavailable(f"ollama call failed: {type(exc).__name__}") from None
        # Ollama reports prompt_eval_count / eval_count when it has them (absent -> no usage row).
        self.last_usage = usage_counts(data if isinstance(data, dict) else None,
                                       ("prompt_eval_count",), ("eval_count",))
        return (data.get("message") or {}).get("content", "")