"""ProviderRoleLLM: adapt a planner provider (Claude / Ollama) to the build pipeline's RoleLLM.

The planner providers' `plan()` demands a `steps` list, which the build roles (requirements /
architect / engineer) do not produce. This adapter uses the provider's raw `complete(system,
user)` and parses ONE JSON object. Output is still untrusted data: the build pipeline validates
every field (`tier3.build.spec`), so nothing here widens authority. A provider without
`complete()` (e.g. FakeProvider) is refused, not guessed at.
"""
from __future__ import annotations

import json
from typing import Any, Dict

from jarvis_platform.planner.providers import ProviderError

_PROMPTS = {
    "requirements": ('Turn the user request into a small app spec. Output ONLY one JSON object: '
                     '{"name": snake_case 2-41 chars starting with a letter, "title": str, '
                     '"description": str, "features": [str]}.'),
    "architect": ('Design the file layout for the app spec. Output ONLY one JSON object: '
                  '{"files": [{"path": relative .py/.md/.txt/.json path, "purpose": str}], "notes": str}. '
                  'At most 12 files; include a test file named test_*.py. No absolute paths, no "..".'),
    "engineer": ('Write the files of the architecture. Output ONLY one JSON object: '
                 '{"files": [{"path": str, "content": str}]} for exactly the architecture paths. '
                 'Standard library only. If a previous failure is given, fix it.'),
}


def parse_object(text: str) -> Dict[str, Any]:
    t = (text or "").strip()
    if t.startswith("```"):
        lines = t.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            t = "\n".join(lines[1:-1]).strip()
    try:
        obj = json.loads(t)
    except ValueError as exc:
        raise ProviderError(f"role output is not JSON: {exc}") from None
    if not isinstance(obj, dict):
        raise ProviderError("role output must be a JSON object")
    return obj


class ProviderRoleLLM:
    def __init__(self, provider: Any) -> None:
        if not callable(getattr(provider, "complete", None)):
            raise ProviderError(f"provider {getattr(provider, 'name', provider)!r} has no raw completion")
        self.provider = provider

    def plan(self, goal: str, context: Dict[str, Any]) -> Dict[str, Any]:
        role = (context or {}).get("role")
        if role not in _PROMPTS:
            raise ProviderError(f"unknown build role {role!r}")
        user = {"goal": goal}
        for k in ("spec", "architecture", "revision", "failure", "previous_files"):
            if context.get(k):
                user[k] = context[k]
        return parse_object(self._complete(_PROMPTS[role], json.dumps(user, default=str)))

    def _complete(self, system: str, user: str) -> str:
        """WP-06: the role's model call is budget-checked before it is made and its usage recorded,
        through the running daemon's meter (inside a mission: that task's budget; outside one:
        recorded as "unattributed"). No budget package / no daemon meter = a plain call."""
        try:
            from jarvis_platform.budget.usage import metered_complete
        except ImportError:
            return self.provider.complete(system, user)
        return metered_complete(self.provider, system, user)