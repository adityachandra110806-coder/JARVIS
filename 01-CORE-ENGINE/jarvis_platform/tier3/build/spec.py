"""Build-chain value types and validators. LLM output is data: every field is checked."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
PATH_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,80}\.(py|md|txt|json)$")
MAX_FILES = 12
MAX_FILE_BYTES = 20_000


class BuildError(RuntimeError):
    pass


class RoleLLM(Protocol):
    """Injected LLM (planner protocol shape): plan(goal, context) -> dict. ``context['role']``
    is one of requirements | architect | engineer. Real providers are adapted to this."""
    def plan(self, goal: str, context: Dict[str, Any]) -> Dict[str, Any]: ...


def safe_path(p: Any) -> str:
    if not isinstance(p, str) or not PATH_RE.match(p) or ".." in p.split("/") or p.startswith("/"):
        raise BuildError(f"unsafe or unsupported file path {p!r}")
    return p


def validate_spec(d: Any) -> Dict[str, Any]:
    if not isinstance(d, dict):
        raise BuildError("spec must be an object")
    name = d.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise BuildError(f"spec.name invalid: {name!r}")
    desc = d.get("description")
    if not isinstance(desc, str) or not desc.strip():
        raise BuildError("spec.description required")
    feats = d.get("features", [])
    if not isinstance(feats, list) or not all(isinstance(f, str) for f in feats) or len(feats) > 20:
        raise BuildError("spec.features must be a short list of strings")
    return {"name": name, "title": str(d.get("title") or name)[:80],
            "description": desc[:500], "features": [f[:200] for f in feats]}


def validate_architecture(d: Any) -> Dict[str, Any]:
    if not isinstance(d, dict) or not isinstance(d.get("files"), list) or not d["files"]:
        raise BuildError("architecture needs a files list")
    if len(d["files"]) > MAX_FILES:
        raise BuildError("too many files")
    files, seen = [], set()
    for f in d["files"]:
        path = safe_path(f.get("path") if isinstance(f, dict) else f)
        if path in seen:
            raise BuildError(f"duplicate file {path}")
        seen.add(path)
        files.append({"path": path, "purpose": str((f.get("purpose") if isinstance(f, dict) else "") or "")[:200]})
    if not any(f["path"].rsplit("/", 1)[-1].startswith("test_") for f in files):
        raise BuildError("architecture must include a test file")
    return {"files": files, "notes": str(d.get("notes") or "")[:500]}


def validate_files(d: Any, allowed: Optional[List[str]] = None) -> List[Dict[str, str]]:
    if not isinstance(d, dict) or not isinstance(d.get("files"), list) or not d["files"]:
        raise BuildError("engineer output needs a files list")
    out = []
    for f in d["files"]:
        if not isinstance(f, dict) or not isinstance(f.get("content"), str):
            raise BuildError("file entry needs path and content")
        path = safe_path(f.get("path"))
        if allowed is not None and path not in allowed:
            raise BuildError(f"file {path} is not in the architecture")
        if len(f["content"].encode()) > MAX_FILE_BYTES:
            raise BuildError(f"file {path} too large")
        out.append({"path": path, "content": f["content"]})
    return out


@dataclass
class BuildResult:
    ok: bool
    state: str                      # done | failed
    reason: str
    correlation_id: str
    mission_id: str
    app_dir: str = ""
    spec: Dict[str, Any] = field(default_factory=dict)
    attempts: int = 0
    deployed_to: str = ""
    progress: List[str] = field(default_factory=list)
