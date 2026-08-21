"""LocalDispatcher — a safe, non-Codex `Dispatcher` for `core.mission_runner`.

Built during the Product Tier-1 overnight campaign (2026-08-21) so that
Capability #2 (code writing/execution/debugging), #3 (autonomous project
execution), and #5 (terminal/computer control) can reach real, local,
end-to-end execution through the actual H0 gate sequence without depending
on the Codex/WSL dispatch path, which is BLOCKED-ENVIRONMENT and explicitly
not to be re-chased this campaign (see HANDOVER.md §20-21).

Mirrors `core/codex_cli_dispatcher.py`'s process-hygiene discipline:
`shell=False`, a fixed `workdir` set only at construction (never from a
`Step`), only `action`/`args` read per step (never `description` — same
`_approval_binding()` rationale), and a required positive `timeout_seconds`.

Allowed actions are a small fixed allowlist, not arbitrary shell execution:
    run_python  {"code": str}                  -> {"stdout", "returncode"}
    write_file  {"path": str, "content": str}   -> {"written", "path", "bytes"}
    read_file   {"path": str}                   -> {"content", "path"}
    list_dir    {"path": str = "."}              -> {"entries"}
    memory_write {"namespace", "key", "value"}  -> {"written"}
    memory_read  {"namespace", "key"}           -> {"value"}
    generate_document {"title", "lines"}         -> PDF metadata only

`write_file`/`read_file`/`list_dir` paths are confined to `workdir` via
`realpath()` containment (same strong-validation approach as
`security/scope_guard.py` Layer 2) — a path that resolves outside `workdir`
is refused, fail-closed, never silently clamped.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, Mapping

from core.mission_runner import Step

from capabilities.documents import generate_pdf, validate_pdf
from capabilities.product_memory import ProductMemory

_ALLOWED_ACTIONS = (
    "run_python",
    "write_file",
    "read_file",
    "list_dir",
    "memory_write",
    "memory_read",
    "generate_document",
)
_EXCERPT_CHARS = 4096
_MAX_MEMORY_NAMESPACE_CHARS = 128
_MAX_MEMORY_KEY_CHARS = 512
_MAX_MEMORY_VALUE_CHARS = 65_536
_MAX_DOCUMENT_TITLE_CHARS = 256
_MAX_DOCUMENT_LINES = 40
_MAX_DOCUMENT_LINE_CHARS = 1_000
_MAX_DOCUMENT_TOTAL_LINE_CHARS = 32_000
_GOVERNANCE_DB_ENV_VARS = (
    "JARVIS_SAFETY_DB",
    "JARVIS_AUTONOMY_DB",
    "JARVIS_AUDIT_DB",
)
_GOVERNANCE_DATA_FILENAMES = (
    "jarvis_intent.db",
    "jarvis_recovery_guard.db",
)


class LocalDispatchError(RuntimeError):
    """Raised for any dispatch failure this module itself detects."""


def _excerpt(s: str) -> str:
    return s if len(s) <= _EXCERPT_CHARS else s[: _EXCERPT_CHARS] + "...<truncated>"


def _is_ancestor(candidate: str, other: str) -> bool:
    if candidate == other:
        return False
    try:
        return os.path.commonpath([candidate, other]) == candidate
    except ValueError:
        return False


@dataclass(frozen=True)
class LocalDispatcher:
    workdir: str
    app_root: str
    db_path: str
    memory_namespace: str
    timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.timeout_seconds is None or self.timeout_seconds <= 0:
            raise ValueError(
                "LocalDispatcher: timeout_seconds must be a positive number."
            )
        workdir_real = os.path.realpath(self.workdir)
        app_root_real = os.path.realpath(self.app_root)
        if workdir_real == app_root_real or _is_ancestor(workdir_real, app_root_real):
            raise ValueError(
                f"LocalDispatcher: workdir ({self.workdir!r} -> {workdir_real!r}) "
                f"must not be, or contain, app_root ({self.app_root!r} -> "
                f"{app_root_real!r}) — pointing this dispatcher's own root at "
                f"the safety-kernel repository defeats the one boundary it "
                f"enforces."
            )
        if not os.path.isdir(workdir_real):
            raise ValueError(
                f"LocalDispatcher: workdir does not exist or is not a "
                f"directory: {self.workdir!r} -> {workdir_real!r}"
            )
        if not isinstance(self.db_path, str) or not self.db_path:
            raise ValueError(
                "LocalDispatcher: db_path must be a non-empty str fixed at "
                "construction"
            )
        if not isinstance(self.memory_namespace, str) or not self.memory_namespace:
            raise ValueError(
                "LocalDispatcher: memory_namespace must be a non-empty str fixed "
                "at construction"
            )
        if len(self.memory_namespace) > _MAX_MEMORY_NAMESPACE_CHARS:
            raise ValueError(
                "LocalDispatcher: memory_namespace exceeds "
                f"{_MAX_MEMORY_NAMESPACE_CHARS} characters"
            )
        memory_db_real = os.path.realpath(self.db_path)
        governance_paths = {
            os.path.realpath(path)
            for name in _GOVERNANCE_DB_ENV_VARS
            if (path := os.environ.get(name))
        }
        data_dir = os.environ.get("JARVIS_DATA")
        if data_dir:
            governance_paths.update(
                os.path.realpath(os.path.join(data_dir, filename))
                for filename in _GOVERNANCE_DATA_FILENAMES
            )
        if memory_db_real in governance_paths:
            raise ValueError(
                "LocalDispatcher: db_path must be separate from H0 governance "
                "databases"
            )

    @staticmethod
    def _action_args(step: Step, action: str) -> Mapping[str, Any]:
        args = step.get("args")
        if not isinstance(args, Mapping):
            raise LocalDispatchError(
                f"LocalDispatcher: {action} requires args to be a mapping"
            )
        return args

    @staticmethod
    def _bounded_string(
        args: Mapping[str, Any],
        field: str,
        action: str,
        max_chars: int,
        *,
        non_empty: bool,
    ) -> str:
        if field not in args:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} requires args.{field}"
            )
        value = args[field]
        if not isinstance(value, str):
            raise LocalDispatchError(
                f"LocalDispatcher: {action} requires args.{field} to be a str"
            )
        if non_empty and not value:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} requires args.{field} to be non-empty"
            )
        if len(value) > max_chars:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} args.{field} exceeds {max_chars} characters"
            )
        return value

    def _memory_args(
        self, step: Step, action: str, *, include_value: bool
    ) -> tuple[str, str, str | None]:
        args = self._action_args(step, action)
        namespace = self._bounded_string(
            args,
            "namespace",
            action,
            _MAX_MEMORY_NAMESPACE_CHARS,
            non_empty=True,
        )
        if namespace != self.memory_namespace:
            raise LocalDispatchError(
                "LocalDispatcher: memory namespace does not match this "
                "dispatcher's construction-bound scope"
            )
        key = self._bounded_string(
            args, "key", action, _MAX_MEMORY_KEY_CHARS, non_empty=True
        )
        value = None
        if include_value:
            value = self._bounded_string(
                args,
                "value",
                action,
                _MAX_MEMORY_VALUE_CHARS,
                non_empty=False,
            )
        return namespace, key, value

    def _confine(self, path: str) -> str:
        candidate = path if os.path.isabs(path) else os.path.join(self.workdir, path)
        real = os.path.realpath(candidate)
        root = os.path.realpath(self.workdir)
        if real != root and not real.startswith(root + os.sep):
            raise LocalDispatchError(
                f"LocalDispatcher: path {path!r} resolves to {real!r}, "
                f"outside workdir {root!r} — refusing (fail-closed)."
            )
        return real

    def __call__(self, step: Step, /) -> Dict[str, Any]:
        action = step.get("action")
        if action not in _ALLOWED_ACTIONS:
            raise LocalDispatchError(
                f"LocalDispatcher: unsupported action {action!r}; allowed: "
                f"{_ALLOWED_ACTIONS}"
            )
        args = step.get("args") or {}

        if action in ("memory_write", "memory_read"):
            namespace, key, value = self._memory_args(
                step, action, include_value=action == "memory_write"
            )
            memory = ProductMemory(self.db_path)
            try:
                if action == "memory_write":
                    assert value is not None
                    memory.remember(self.memory_namespace, key, value)
                    return {"written": True}
                return {"value": memory.recall(self.memory_namespace, key)}
            finally:
                memory.close()

        if action == "generate_document":
            document_args = self._action_args(step, action)
            title = self._bounded_string(
                document_args,
                "title",
                action,
                _MAX_DOCUMENT_TITLE_CHARS,
                non_empty=True,
            )
            if "lines" not in document_args:
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document requires args.lines"
                )
            lines = document_args["lines"]
            if not isinstance(lines, list):
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document requires args.lines "
                    "to be a list[str]"
                )
            if len(lines) > _MAX_DOCUMENT_LINES:
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document args.lines exceeds "
                    f"{_MAX_DOCUMENT_LINES} entries"
                )
            if any(not isinstance(line, str) for line in lines):
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document requires every line "
                    "to be a str"
                )
            if any(len(line) > _MAX_DOCUMENT_LINE_CHARS for line in lines):
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document line exceeds "
                    f"{_MAX_DOCUMENT_LINE_CHARS} characters"
                )
            if sum(map(len, lines)) > _MAX_DOCUMENT_TOTAL_LINE_CHARS:
                raise LocalDispatchError(
                    "LocalDispatcher: generate_document total line content exceeds "
                    f"{_MAX_DOCUMENT_TOTAL_LINE_CHARS} characters"
                )
            pdf = generate_pdf(title, lines)
            object_count, page_count = validate_pdf(pdf)
            return {
                "byte_count": len(pdf),
                "object_count": object_count,
                "page_count": page_count,
                "content_sha256": hashlib.sha256(pdf).hexdigest(),
            }

        if action == "run_python":
            code = args.get("code")
            if not isinstance(code, str) or not code:
                raise LocalDispatchError(
                    "LocalDispatcher: run_python requires args.code (non-empty str)"
                )
            script_path = os.path.join(
                self.workdir, f".step_{int(time.time() * 1000)}_{os.getpid()}.py"
            )
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(code)
            try:
                proc = subprocess.run(
                    [sys.executable, script_path],
                    cwd=self.workdir,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_seconds,
                    shell=False,
                    check=False,
                )
            finally:
                try:
                    os.remove(script_path)
                except OSError:
                    pass
            if proc.returncode != 0:
                raise LocalDispatchError(
                    f"LocalDispatcher: run_python exited {proc.returncode}. "
                    f"stderr[:{_EXCERPT_CHARS}]={_excerpt(proc.stderr)!r}"
                )
            return {"stdout": _excerpt(proc.stdout), "returncode": proc.returncode}

        if action in ("write_file", "read_file"):
            path = args.get("path")
            if not isinstance(path, str) or not path:
                raise LocalDispatchError(f"LocalDispatcher: {action} requires args.path")
            target = self._confine(path)
            if action == "write_file":
                content = args.get("content", "")
                if not isinstance(content, str):
                    raise LocalDispatchError(
                        "LocalDispatcher: write_file requires args.content to be a str"
                    )
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "w", encoding="utf-8") as f:
                    f.write(content)
                return {
                    "written": True,
                    "path": target,
                    "bytes": len(content.encode("utf-8")),
                }
            with open(target, "r", encoding="utf-8") as f:
                content = f.read()
            return {"content": _excerpt(content), "path": target}

        # action == "list_dir"
        path = args.get("path", ".")
        target = self._confine(path)
        return {"entries": sorted(os.listdir(target))}
