"""repo tools for the step-wise Night Shift loop: bounded, in-process repository inspection and
a single-file edit tool.

JV-ARCH-601 (wave W4). Ruling COUNCIL-fix1215-w4 item 3 (option (a)) and item 4 (option (b));
design DESIGN-ARCH-601-r2 sections 2 and 3.

  repo_list         tier 0, scope fs.read             pruned in-process walk of the task worktree
  repo_read         tier 0, scope fs.read             bounded, redacted text of 1-5 files
  repo_apply_patch  tier 2, scope fs.workspace.write  one file per step: strict diff, or whole file

repo_apply_patch is authorised only by a trusted receipt: the same task, the same path and the
same version (sha256) that was actually rendered to the model. A correct hash the model was never
shown, a partial or redacted view followed by whole-file replacement, and an `obs_ref` supplied by
the model authorise nothing. The current bytes and HALT are re-checked at use time; the
task-rooted ScopeGuard (jarvis_platform/task_scope_guard.py) is called immediately before the
open. The kernel's own scope gate has no declared path for these steps: `scope_gate_record` gives
the honest label `scope: not_evaluated (tool-level ScopeGuard on the task worktree)`.

NOT ACTIVE. These tools work only inside a `StepwiseBinding` (`bound_task`), which only the
step-wise loop may enter (mode off by default). `TOOLS = SPECS` registers them in the production
dispatcher (`dispatcher.discover_tools()`); the one-shot planner removes `STEPWISE_ONLY_ACTIONS`
from the catalog it shows the model and refuses a plan naming one (planner/factory.py, ruling
item 5; COUNCIL-fix1215-w11 item 2).

What a tool returns (and so what the ledger, the audit OUTCOME row and the evidence store keep) is
bounded metadata only: sanitised names, sizes, hashes, counts and reason codes. File text goes only
into the task's in-memory `ObservationBuffer`. A RECEIPT of what the model was shown is recorded
when `ObservationBuffer.render()` produces the text for the model context, never when a tool runs
(section 3.2); receipts are what later authorise an edit.

Every tool call first requires, in this order and before any I/O: the binding for the current task
(`procs.current_task()`), whose worktree is `isolation.active_task_root()`; no sandbox run of the
task in flight and no unknown container state (`sandbox.inflight`); and a running kill switch.
There is no fallback to JARVIS_WORKSPACE. No process is started, git is never run, and repository
content is never parsed, imported or executed.

Label: app-level, best-effort, NOT a boundary. On Windows the file-system part is
`fs: best-effort (Windows)` (see workspace/safe_fs.py).
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import re
import threading
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterator, List, Optional, Tuple

from jarvis_platform.workspace import safe_fs
from jarvis_platform.workspace.safe_fs import FsRefused

from ._common import ToolError

try:                                    # see _inflight(): a failed import refuses at use time
    from jarvis_platform.sandbox import inflight as _inflight_mod
except Exception:                       # noqa: BLE001
    _inflight_mod = None

# ---- caps: trusted constants, never read from a step (design 2.3)
MAX_FILE_BYTES = 256 * 1024             # per file
MAX_FILES_PER_STEP = 5
MAX_STEP_TEXT = 64 * 1024               # bytes of text kept per repo_read step
MAX_LINES = 400
MAX_LINE_CHARS = 2000
MAX_READ_BYTES = 1024 * 1024            # file bytes read per mission
MAX_LIST_ENTRIES = 500                  # entries returned per repo_list step
MAX_LIST_TEXT = 32 * 1024               # characters of path text returned per repo_list step
MAX_WALK_ENTRIES = 20000                # entries walked per mission
RENDER_CAP = 12000                      # characters of one rendered observation
MAX_BUFFER_ENTRIES = 64
LINE_CUT_MARK = " [line cut]"
RENDER_CUT_MARK = "[observation truncated]"

# ---- edit caps (design 3.3, 3.4)
MAX_PATCH_BYTES = 16 * 1024
MAX_CONTENT_BYTES = 32 * 1024
MAX_WRITE_FILES = 20                    # distinct files written per mission
MAX_WRITE_BYTES = 512 * 1024            # bytes written per mission
TOOL_SCOPE_DENY = "scope_violation (tool-level ScopeGuard)"
SCOPE_NOT_EVALUATED = "tool-level ScopeGuard on the task worktree"

STEPWISE_ONLY_ACTIONS: FrozenSet[str] = frozenset({"repo_list", "repo_read", "repo_apply_patch"})
NO_BINDING = "repo tools require the step-wise task binding"
BUDGET_EXHAUSTED = "inspection budget exhausted"


# ------------------------------------------------------------------ receipts and the buffer
@dataclass(frozen=True)
class Receipt:
    """What the model was actually shown of one path, in this task.
    kind 'content': `sha256` of the file bytes; `view` is 'full' or 'partial'; `ranges` are the
    1-based inclusive line ranges rendered uncut and unredacted. kind 'absent': the path was shown
    as not existing."""
    kind: str
    sha256: Optional[str] = None
    view: str = "partial"
    ranges: Tuple[Tuple[int, int], ...] = ()
    redacted: bool = False


@dataclass
class _FileObs:
    path: str
    absent: bool = False
    refused: str = ""
    sha256: str = ""
    size: int = 0
    total_lines: int = 0
    start_line: int = 1
    lines: Tuple[str, ...] = ()         # redacted, cut text of the window
    clean: Tuple[bool, ...] = ()        # per line: shown uncut and unchanged by redaction
    partial: bool = False
    redacted: bool = False
    whole: bool = False                 # no window requested and nothing cut: may become 'full'


def _merge(numbers: List[int]) -> Tuple[Tuple[int, int], ...]:
    out: List[List[int]] = []
    for n in sorted(set(numbers)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return tuple((a, b) for a, b in out)


def _numbers(ranges: Tuple[Tuple[int, int], ...]) -> List[int]:
    return [n for a, b in ranges for n in range(a, b + 1)]


class ObservationBuffer:
    """One task's in-memory observations, receipts and per-mission counters. Never persisted: it
    dies with the mission (a restarted step-wise mission has no receipts and cannot edit)."""

    def __init__(self, task_key: str) -> None:
        self.task_key = task_key
        self._lock = threading.RLock()
        self._n = 0
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._receipts: Dict[str, Receipt] = {}
        self._listed: Dict[str, FrozenSet[str]] = {}
        self.read_bytes = 0
        self.walked = 0
        self.written_bytes = 0
        self._written: Dict[str, str] = {}      # casefolded path -> path as first written

    # ---- tool side
    def _put(self, entry: Dict[str, Any]) -> str:
        with self._lock:
            self._n += 1
            ref = f"obs-{self._n}"
            self._entries[ref] = entry
            while len(self._entries) > MAX_BUFFER_ENTRIES:
                self._entries.pop(next(iter(self._entries)))
            return ref

    def put_read(self, files: List[_FileObs]) -> str:
        return self._put({"kind": "read", "files": list(files)})

    def put_list(self, listing: Dict[str, Any]) -> str:
        return self._put({"kind": "list", "listing": listing})

    # ---- loop side
    def render(self, obs_ref: str, max_chars: int = RENDER_CAP) -> str:
        """The text of one observation for the model context, at most `max_chars` characters,
        AND the receipts for exactly what that text shows. The loop must put the returned text
        (delimited and escaped by the loop) into the model context, or drop the mission: a
        receipt means "shown". An unknown `obs_ref` raises ToolError."""
        if isinstance(max_chars, bool) or not isinstance(max_chars, int):
            raise ToolError("render: max_chars must be an integer")
        max_chars = max(0, min(max_chars, RENDER_CAP))
        with self._lock:
            entry = self._entries.get(obs_ref) if isinstance(obs_ref, str) else None
            if entry is None:
                raise ToolError("render: unknown observation")
            room = [max_chars - len(RENDER_CUT_MARK) - 1]
            out: List[str] = []

            def add(line: str) -> bool:
                if len(line) + 1 > room[0]:
                    return False
                room[0] -= len(line) + 1
                out.append(line)
                return True

            done = (self._render_read(entry, add) if entry["kind"] == "read"
                    else self._render_list(entry, add))
            if not done:
                out.append(RENDER_CUT_MARK)
            return "\n".join(out)

    def _render_read(self, entry: Dict[str, Any], add: Any) -> bool:
        for f in entry["files"]:
            if f.absent:
                if not add(f"== {f.path}: absent"):
                    return False
                self._receipts[f.path] = Receipt(kind="absent")
                continue
            if f.refused:
                if not add(f"== {f.path}: refused ({f.refused})"):
                    return False
                continue
            last = f.start_line + len(f.lines) - 1
            head = (f"== {f.path} sha256={f.sha256} size={f.size} lines {f.start_line}-{last} "
                    f"of {f.total_lines} partial={str(f.partial).lower()} "
                    f"redacted={str(f.redacted).lower()}")
            if not add(head):
                return False
            shown = 0
            for i, line in enumerate(f.lines):
                if not add(f"{f.start_line + i}: {line}"):
                    break
                shown += 1
            complete = shown == len(f.lines)
            seen = [f.start_line + i for i in range(shown) if f.clean[i]]
            full = f.whole and complete and len(seen) == f.total_lines
            old = self._receipts.get(f.path)
            if old is not None and old.kind == "content" and old.sha256 == f.sha256:
                seen += _numbers(old.ranges)        # another window of the same version
                full = full or old.view == "full"
            self._receipts[f.path] = Receipt(kind="content", sha256=f.sha256,
                                             view="full" if full else "partial",
                                             ranges=_merge(seen), redacted=f.redacted)
            if not complete:
                return False
        return True

    def _render_list(self, entry: Dict[str, Any], add: Any) -> bool:
        ls = entry["listing"]
        sk = ls["skipped"]
        head = (f"== listing truncated={str(ls['truncated']).lower()} skipped: "
                + " ".join(f"{k}={sk[k]}" for k in safe_fs.SKIP_KINDS))
        if not add(head):
            return False
        for e in ls["entries"]:
            line = f"d {e['path']}/" if e["kind"] == "dir" else f"f {e['path']} {e['size']}"
            if not add(line):
                return False
        if not ls["truncated"]:
            # a complete, fully rendered listing shows which names do NOT exist in each directory
            self._listed.update(ls["listed_dirs"])
        return True

    # ---- edit side
    def receipt(self, path: str) -> Optional[Receipt]:
        """The receipt for a normalised path in this task, or None. Looked up by path only: an
        `obs_ref` supplied by the model is never consulted."""
        with self._lock:
            r = self._receipts.get(path)
            if r is not None:
                return r
            parent, _, base = path.rpartition("/")
            names = self._listed.get(parent)
            if names is not None and base.casefold() not in {n.casefold() for n in names}:
                return Receipt(kind="absent")
            return None

    def written_paths(self) -> List[str]:
        """Paths repo_apply_patch has written successfully in this mission (for the loop's
        `git add -- <written paths>` validation)."""
        with self._lock:
            return sorted(self._written.values())

    def can_write(self, path: str, n_bytes: int) -> str:
        """'' when the per-mission write caps allow this write, else the reason."""
        with self._lock:
            if path.casefold() not in self._written and len(self._written) >= MAX_WRITE_FILES:
                return f"more than {MAX_WRITE_FILES} files edited in this mission"
            if self.written_bytes + n_bytes > MAX_WRITE_BYTES:
                return f"more than {MAX_WRITE_BYTES} bytes written in this mission"
            return ""

    def note_write(self, path: str, n_bytes: int) -> None:
        with self._lock:
            self._written.setdefault(path.casefold(), path)
            self.written_bytes += n_bytes
            self.invalidate(path)

    def invalidate(self, path: str) -> None:
        """After a write to `path`: no earlier sight of it authorises anything."""
        with self._lock:
            fold = path.casefold()
            for k in [k for k in self._receipts if k.casefold() == fold]:
                del self._receipts[k]
            parent, _, base = path.rpartition("/")
            if parent in self._listed:
                self._listed[parent] = self._listed[parent] | {base}


# ------------------------------------------------------------------ the step-wise binding
class StepwiseBinding:
    """One step-wise task: its key, its worktree, the task ScopeGuard, the kill switch and the
    observation buffer. `active` goes False when its `bound_task` block ends, so a context copied
    while the block was open cannot keep using it."""
    __slots__ = ("task_key", "worktree", "task_guard", "kill_switch", "buffer", "active")

    def __init__(self, task_key: str, worktree: str, task_guard: Any, kill_switch: Any,
                 buffer: ObservationBuffer) -> None:
        self.task_key, self.worktree, self.task_guard = task_key, worktree, task_guard
        self.kill_switch, self.buffer, self.active = kill_switch, buffer, True


_BOUND: "contextvars.ContextVar[Optional[StepwiseBinding]]" = contextvars.ContextVar(
    "jarvis_repo_stepwise_binding", default=None)


def _inflight() -> Any:
    global _inflight_mod
    if _inflight_mod is None:
        try:
            import importlib
            _inflight_mod = importlib.import_module("jarvis_platform.sandbox.inflight")
        except Exception:   # noqa: BLE001 - no tracker means the container state is not known
            raise ToolError("repo tools refused: the in-flight sandbox tracker is unavailable") from None
    return _inflight_mod


@contextlib.contextmanager
def bound_task(task_key: str, worktree: str, task_guard: Any, kill_switch: Any,
               buffer: Optional[ObservationBuffer] = None) -> Iterator[StepwiseBinding]:
    """Trusted wiring only, and only the step-wise loop (`run_stepwise`): for the duration of the
    block, THIS context's repo tools act for `task_key` on `worktree`.

    `task_guard` is the task-rooted ScopeGuard (jarvis_platform/task_scope_guard.build); it must be
    rooted at `worktree`. `kill_switch` is `rt.kill_switch`. Nesting is refused. When the block
    ends the binding is removed and the task's `unknown` container state is forgotten
    (`inflight.reset`: the call site named by review note R2-N4)."""
    from security import path_containment as pc
    if not isinstance(task_key, str) or not task_key.strip():
        raise ToolError("bound_task: task_key must be a non-empty string")
    if not isinstance(worktree, str) or not os.path.isabs(worktree) or "\x00" in worktree:
        raise ToolError("bound_task: worktree must be an absolute path")
    if not callable(getattr(task_guard, "check_path", None)):
        raise ToolError("bound_task: a task ScopeGuard is required")
    guard_root = getattr(task_guard, "repo_root", None)
    if not isinstance(guard_root, str) or not pc.same_path(guard_root, pc.resolve(worktree)):
        raise ToolError("bound_task: the task ScopeGuard is not rooted at the task worktree")
    if not callable(getattr(kill_switch, "assert_running", None)):
        raise ToolError("bound_task: a kill switch is required")
    if buffer is None:
        buffer = ObservationBuffer(task_key)
    if not isinstance(buffer, ObservationBuffer) or buffer.task_key != task_key:
        raise ToolError("bound_task: the observation buffer belongs to another task")
    current = _BOUND.get()
    if current is not None and current.active:
        raise ToolError("bound_task: a task is already bound in this context (no nesting)")
    binding = StepwiseBinding(task_key, worktree, task_guard, kill_switch, buffer)
    token = _BOUND.set(binding)
    try:
        yield binding
    finally:
        binding.active = False
        _BOUND.reset(token)
        try:
            _inflight().reset(task_key)
        except Exception:   # noqa: BLE001 - leaving `unknown` set only keeps the tools refused
            pass


def bound_stepwise_task(rt: Any, task_key: str, worktree: str,
                        buffer: Optional[ObservationBuffer] = None) -> Any:
    """What the step-wise loop enters: `bound_task` with the task ScopeGuard copied from the live
    kernel guard (`rt.scope_guard`) and the runtime's kill switch. If the guard cannot be built
    or protects less than the kernel guard, ToolError: no binding, and the loop must end the
    mission FAILED before any model call."""
    from jarvis_platform import task_scope_guard
    try:
        guard = task_scope_guard.build(rt, worktree)
    except task_scope_guard.TaskGuardError as exc:
        raise ToolError(f"step-wise binding refused: {exc}") from None
    return bound_task(task_key, worktree, guard, getattr(rt, "kill_switch", None), buffer)


def _require_binding(tool: str) -> Tuple[StepwiseBinding, str]:
    """(binding, resolved worktree root), or ToolError. No I/O on the worktree happens before
    this returns. Order: binding, current task, active worktree, in-flight exclusion, HALT."""
    from security import path_containment as pc
    b = _BOUND.get()
    if b is None or b.active is not True:
        raise ToolError(f"{tool} refused: {NO_BINDING}")
    from jarvis_platform.daemon import procs
    from jarvis_platform.workspace import isolation
    if procs.current_task() != b.task_key:
        raise ToolError(f"{tool} refused: {NO_BINDING} (the bound task is not the current task)")
    try:
        root = isolation.active_task_root()
    except isolation.IsolationError:
        raise ToolError(f"{tool} refused: the task worktree is unavailable") from None
    if root is None:
        raise ToolError(f"{tool} refused: no task worktree is active; {NO_BINDING}")
    root = pc.resolve(root)
    if not pc.same_path(root, pc.resolve(b.worktree)):
        raise ToolError(f"{tool} refused: {NO_BINDING} (bound to another worktree)")
    why = _inflight().blocked(b.task_key)
    if why:
        raise ToolError(f"{tool} refused: {why}")
    # W4-I (COUNCIL-fix1215-w11 item 3): the JV-SEC-204 worktree tracker is consulted too; either
    # tracker reporting a container, or an unusable answer, refuses
    try:
        from jarvis_platform.sandbox import routing as _routing
        occupied = _routing.container_occupied(root) is not False
    except Exception:   # noqa: BLE001 - an unknown answer is a refusal
        occupied = True
    if occupied:
        raise ToolError(f"{tool} refused: a sandbox container holds the task worktree "
                        "(or its occupancy is unknown)")
    b.kill_switch.assert_running(tool)
    return b, root


# ------------------------------------------------------------------ shared helpers
def _params(params: Any, allowed: FrozenSet[str], tool: str) -> dict:
    if not isinstance(params, dict):
        raise ToolError(f"{tool} refused: params must be a dict")
    if not all(isinstance(k, str) for k in params) or set(params) - allowed:
        raise ToolError(f"{tool} refused: unsupported params (allowed: {sorted(allowed)})")
    return params


def _int(params: dict, key: str, default: int, low: int, high: int, tool: str) -> int:
    v = params.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise ToolError(f"{tool} refused: {key} must be an integer in [{low}, {high}]")
    return v


def _contained(root: str, comps: Tuple[str, ...]) -> str:
    """Defence in depth on top of the no-follow opens: the resolved final path must lie inside
    the worktree and outside any `.git` entry. Returns the (unresolved) full path."""
    from security import path_containment as pc
    from jarvis_platform.workspace import isolation
    full = os.path.join(root, *comps) if comps else root
    real = pc.resolve(full)
    if not pc.is_within(real, root):
        raise FsRefused("escapes_worktree")
    try:
        isolation.refuse_git_internal(real)
    except isolation.IsolationError:
        raise FsRefused("git_internal") from None
    return full


def _split_lines(text: str) -> List[str]:
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _decode(data: bytes) -> str:
    """Text only: a NUL byte or invalid UTF-8 means binary (FsRefused('binary'))."""
    if b"\x00" in data:
        raise FsRefused("binary")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise FsRefused("binary") from None


# ------------------------------------------------------------------ repo_list
_LIST_PARAMS = frozenset({"prefix", "max_entries"})


def repo_list(params: dict) -> dict:
    tool = "repo_list"
    b, root = _require_binding(tool)
    params = _params(params, _LIST_PARAMS, tool)
    max_entries = _int(params, "max_entries", MAX_LIST_ENTRIES, 1, MAX_LIST_ENTRIES, tool)
    buf = b.buffer
    left = MAX_WALK_ENTRIES - buf.walked
    if left <= 0:
        raise ToolError(f"{tool} refused: {BUDGET_EXHAUSTED}")
    try:
        comps = safe_fs.normalise(params.get("prefix"), allow_root=True)
        _contained(root, comps)
        listing = safe_fs.walk(root, comps, max_entries=max_entries, max_walk=left,
                               max_text=MAX_LIST_TEXT)
    except FsRefused as r:
        raise ToolError(f"{tool} refused: prefix: {r.code}") from None
    buf.walked += listing["walked"]
    ref = buf.put_list(listing)
    return {"ok": True, "entries": listing["entries"], "truncated": listing["truncated"],
            "skipped": dict(listing["skipped"]), "obs_ref": ref, "fs": safe_fs.FS_LABEL}


# ------------------------------------------------------------------ repo_read
_READ_PARAMS = frozenset({"paths", "start_line", "max_lines"})


def _read_one(buf: ObservationBuffer, root: str, path: str, comps: Tuple[str, ...], start: int,
              max_lines: int, windowed: bool, room: int) -> Tuple[_FileObs, int]:
    """(observation, bytes of text kept) for one path. Per-file refusals are returned, not
    raised; only the mission read budget raises."""
    from jarvis_platform.evidence.redact import redact_count
    if room <= 0:
        return _FileObs(path, refused="step_text_cap"), 0
    try:
        if safe_fs.is_secret_name(comps[-1]):
            raise FsRefused("secret_name")
        _contained(root, comps)
        data, _st = safe_fs.read_file(root, comps, MAX_FILE_BYTES)
    except FsRefused as r:
        return (_FileObs(path, absent=True) if r.code == "absent"
                else _FileObs(path, refused=r.code)), 0
    if buf.read_bytes + len(data) > MAX_READ_BYTES:
        raise ToolError(f"repo_read refused: {BUDGET_EXHAUSTED}")
    buf.read_bytes += len(data)
    try:
        text = _decode(data)
    except FsRefused as r:
        return _FileObs(path, refused=r.code), 0
    shown_text, _n = redact_count(text)
    redacted = shown_text != text
    orig, shown = _split_lines(text), _split_lines(shown_text)
    aligned = len(orig) == len(shown)
    lines: List[str] = []
    clean: List[bool] = []
    used, cut_any, step_cut = 0, False, False
    for i in range(start - 1, min(len(shown), start - 1 + max_lines)):
        line = shown[i]
        cut = len(line) > MAX_LINE_CHARS
        if cut:
            line = line[:MAX_LINE_CHARS] + LINE_CUT_MARK
        cost = len(line.encode("utf-8", "replace")) + 1
        if used + cost > room:
            step_cut = True
            break
        used += cost
        cut_any = cut_any or cut
        lines.append(line)
        clean.append(aligned and not cut and line == orig[i])
    covers = start == 1 and len(lines) == len(orig) and aligned
    whole = covers and not windowed and not cut_any and not step_cut and all(clean)
    return _FileObs(path, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                    total_lines=len(orig), start_line=start, lines=tuple(lines), clean=tuple(clean),
                    partial=not whole, redacted=redacted, whole=whole), used


def repo_read(params: dict) -> dict:
    tool = "repo_read"
    b, root = _require_binding(tool)
    params = _params(params, _READ_PARAMS, tool)
    paths = params.get("paths")
    if (not isinstance(paths, list) or not 1 <= len(paths) <= MAX_FILES_PER_STEP
            or not all(isinstance(p, str) for p in paths)):
        raise ToolError(f"{tool} refused: paths must be a list of 1-{MAX_FILES_PER_STEP} strings")
    start = _int(params, "start_line", 1, 1, 10 ** 9, tool)
    max_lines = _int(params, "max_lines", MAX_LINES, 1, MAX_LINES, tool)
    windowed = "start_line" in params or "max_lines" in params
    comps_list = []
    for i, p in enumerate(paths):
        try:
            comps_list.append(safe_fs.normalise(p))
        except FsRefused as r:
            # the offending text is never echoed: it may hold control or bidi characters
            raise ToolError(f"{tool} refused: paths[{i}]: {r.code}") from None
    if len(set(paths)) != len(paths):
        raise ToolError(f"{tool} refused: duplicate path")
    files: List[_FileObs] = []
    used = 0
    for p, comps in zip(paths, comps_list):
        obs, n = _read_one(b.buffer, root, p, comps, start, max_lines, windowed,
                           MAX_STEP_TEXT - used)
        used += n
        files.append(obs)
    if all(f.refused for f in files):
        codes = sorted({f.refused for f in files})
        raise ToolError(f"{tool} refused: every path was refused ({', '.join(codes)})")
    ref = b.buffer.put_read(files)
    out = []
    for f in files:
        if f.absent:
            out.append({"path": f.path, "absent": True})
        elif f.refused:
            out.append({"path": f.path, "refused": f.refused})
        else:
            out.append({"path": f.path, "sha256": f.sha256, "size": f.size,
                        "total_lines": f.total_lines, "start_line": f.start_line,
                        "n_lines": len(f.lines), "partial": f.partial, "redacted": f.redacted})
    return {"ok": True, "files": out, "obs_ref": ref, "fs": safe_fs.FS_LABEL}


# ------------------------------------------------------------------ repo_apply_patch
_PATCH_PARAMS = frozenset({"path", "mode", "patch", "content", "expected_sha256", "obs_ref"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GIT_CONTROL_BASENAMES = frozenset({".gitattributes", ".gitmodules"})
ABSENT = "absent"


class PatchFormatError(ToolError):
    """The diff is malformed or does not match the file exactly. Nothing was written. (The
    step-wise loop may treat this as a format error; for every other caller it is a refusal.)"""


def _text_arg(params: dict, key: str, cap: int, tool: str, *, empty_ok: bool) -> bytes:
    v = params.get(key)
    if not isinstance(v, str) or (not v and not empty_ok):
        raise ToolError(f"{tool} refused: {key} must be a string")
    try:
        raw = v.encode("utf-8")
    except UnicodeError:
        raise ToolError(f"{tool} refused: {key} is not valid text") from None
    if len(raw) > cap:
        raise ToolError(f"{tool} refused: {key} is larger than {cap} bytes")
    if b"\x00" in raw:
        raise ToolError(f"{tool} refused: {key} holds a NUL byte (text only)")
    return raw


def _within(ranges: Tuple[Tuple[int, int], ...], first: int, last: int) -> bool:
    return all(any(a <= n <= b for a, b in ranges) for n in range(first, last + 1))


def repo_apply_patch(params: dict) -> dict:
    """Edit or create ONE file of the task worktree. See the module docstring and design 3.4;
    the numbered comments are that procedure's steps."""
    from jarvis_platform.workspace import udiff
    from security.scope_guard import ScopeViolation
    from .outcome import ToolSafetyRefused
    tool = "repo_apply_patch"
    # 1. binding, in-flight exclusion, HALT, then the path rules
    b, root = _require_binding(tool)
    params = _params(params, _PATCH_PARAMS, tool)       # `obs_ref` is accepted and never read
    path = params.get("path")
    try:
        comps = safe_fs.normalise(path)
    except FsRefused as r:
        raise ToolError(f"{tool} refused: path: {r.code}") from None
    mode = params.get("mode")
    if not isinstance(mode, str) or mode not in ("patch", "write"):
        raise ToolError(f"{tool} refused: mode must be 'patch' or 'write'")
    expected = params.get("expected_sha256")
    if not isinstance(expected, str) or not (expected == ABSENT or _SHA256.match(expected)):
        raise ToolError(f"{tool} refused: expected_sha256 must be a sha256 hex digest or 'absent'")
    if mode == "patch":
        if "content" in params:
            raise ToolError(f"{tool} refused: mode 'patch' takes no content")
        if expected == ABSENT:
            raise ToolError(f"{tool} refused: a patch needs an existing file (use mode 'write')")
        patch = _text_arg(params, "patch", MAX_PATCH_BYTES, tool, empty_ok=False).decode("utf-8")
        content = b""
    else:
        if "patch" in params:
            raise ToolError(f"{tool} refused: mode 'write' takes no patch")
        content = _text_arg(params, "content", MAX_CONTENT_BYTES, tool, empty_ok=True)
        patch = ""
    # 2. files that change how host git behaves, and secret-shaped names
    base = comps[-1].lower()
    if base in _GIT_CONTROL_BASENAMES or (len(comps) == 1 and base.startswith(".git")):
        raise ToolError(f"{tool} refused: git control files are not editable by this tool")
    if safe_fs.is_secret_name(comps[-1]):
        raise ToolError(f"{tool} refused: secret_name")
    buf = b.buffer
    try:
        full = _contained(root, comps)
    except FsRefused as r:
        raise ToolError(f"{tool} refused: path: {r.code}") from None
    # 3. the task ScopeGuard, immediately before the open
    try:
        b.task_guard.check_path(full, operation="write")
    except ScopeViolation as exc:
        raise ToolSafetyRefused(f"{tool}: {TOOL_SCOPE_DENY}: {str(exc)[:300]}") from None
    except Exception as exc:   # noqa: BLE001 - a guard that cannot answer is a denial
        raise ToolSafetyRefused(f"{tool}: {TOOL_SCOPE_DENY}: the scope check failed "
                                f"({type(exc).__name__})") from None
    receipt = buf.receipt(path)          # by task and path only; never by a model-supplied ref
    if receipt is None:
        raise ToolError(f"{tool} refused: no receipt: this path was not shown to the model in "
                        "this task (repo_read it first)")
    hunks = 0
    try:
        # 4. pinned no-follow parents; the current bytes against the receipt
        with safe_fs.Target(root, comps) as target:
            if expected == ABSENT:
                if receipt.kind != ABSENT:
                    raise ToolError(f"{tool} refused: no 'absent' receipt: the path was not "
                                    "shown as missing")
                target.assert_absent()
                seen, before, new = None, None, content
            else:
                try:
                    before, seen = target.read(MAX_FILE_BYTES)
                except FsRefused as r:
                    if r.code == ABSENT:
                        raise ToolError(f"{tool} refused: the file does not exist") from None
                    raise
                current = hashlib.sha256(before).hexdigest()
                if receipt.kind != "content" or receipt.sha256 != expected:
                    raise ToolError(f"{tool} refused: expected_sha256 is not the version of this "
                                    "file that was shown to the model")
                if current != expected:
                    raise ToolError(f"{tool} refused: stale receipt: the file changed since it "
                                    "was shown (repo_read it again)")
                if mode == "write":
                    if receipt.view != "full" or receipt.redacted:
                        raise ToolError(f"{tool} refused: a partial or redacted view cannot "
                                        "authorise whole-file replacement")
                    new = content
                else:
                    # 5. apply in memory
                    try:
                        new_text, hunks, ranges = udiff.apply(_decode(before), patch, path)
                    except udiff.PatchError as exc:
                        raise PatchFormatError(f"{tool} refused: patch: {exc}") from None
                    if receipt.view != "full" and not all(
                            _within(receipt.ranges, first, last) for first, last in ranges):
                        raise ToolError(f"{tool} refused: a hunk touches lines that were not "
                                        "shown to the model")
                    new = new_text.encode("utf-8")
            if len(new) > MAX_FILE_BYTES:
                raise ToolError(f"{tool} refused: the result is larger than {MAX_FILE_BYTES} bytes")
            over = buf.can_write(path, len(new))
            if over:
                raise ToolError(f"{tool} refused: {over}")
            b.kill_switch.assert_running(tool)          # HALT again, right before the effect
            # 6-8. exclusive temp file, fsync, then no-replace create / same-object replace
            bits = target.install_new(new) if seen is None else target.install_replace(new, seen)
    except FsRefused as r:
        raise ToolError(f"{tool} refused: {r.code}") from None
    # 9. account, and forget every earlier sight of this path
    buf.note_write(path, len(new))
    return {"ok": True, "path": path,
            "sha256_before": None if before is None else hashlib.sha256(before).hexdigest(),
            "sha256_after": hashlib.sha256(new).hexdigest(),
            "bytes_before": None if before is None else len(before), "bytes_after": len(new),
            "hunks": hunks, "mode_bits": f"{bits:04o}", "fs": safe_fs.FS_LABEL}


# ------------------------------------------------------------------ recorded scope status (3.6)
def scope_gate_record(step: Any, status: Any, error: Any) -> Optional[Dict[str, str]]:
    """The honest `scope` gate record for a repo_apply_patch step, or None (keep the caller's).

    Hook for mission/gates.py (not edited in this change). MissionRunner's scope gate checks only
    declared `write_paths`; these steps declare none, so a step that reached dispatch did NOT
    pass a kernel scope check:
      * the tool-level ScopeGuard denied it   -> {"result": "deny", "reason": "tool-level: ..."}
      * it reached dispatch otherwise         -> {"result": "not_evaluated", "reason":
                                                  "tool-level ScopeGuard on the task worktree"}
    A step with declared write_paths, or one a gate refused before dispatch, is left alone."""
    if not isinstance(step, dict) or step.get("action") != "repo_apply_patch":
        return None
    s = str(getattr(status, "value", status) or "").lower()
    if s == "failed" and isinstance(error, str) and TOOL_SCOPE_DENY in error:
        return {"result": "deny", "reason": "tool-level: " + error[:300]}
    if s in ("dispatched", "failed") and not step.get("write_paths"):
        return {"result": "not_evaluated", "reason": SCOPE_NOT_EVALUATED}
    return None


def apply_scope_record(gates: Dict[str, Dict[str, str]], step: Any, status: Any,
                       error: Any) -> Dict[str, Dict[str, str]]:
    """`gates` (mission.gates.gates_for output) with the scope entry corrected for a
    repo_apply_patch step."""
    rec = scope_gate_record(step, status, error)
    if rec is None:
        return gates
    out = dict(gates)
    out["scope"] = rec
    return out


# ------------------------------------------------------------------ specs (see module docstring)
SPECS = [
    {"action": "repo_list", "tier": 0, "scopes": ["fs.read"], "run": repo_list,
     "description": "List files of the task worktree (step-wise loop only). Args: prefix "
                    "(relative directory, optional), max_entries (<= 500). Returns names, kinds "
                    "and sizes; symlinks, special files and unsafe names are counted, not listed."},
    {"action": "repo_read", "tier": 0, "scopes": ["fs.read"], "run": repo_read,
     "description": "Read 1-5 text files of the task worktree (step-wise loop only). Args: paths, "
                    "start_line, max_lines (<= 400). Returns sha256 and sizes; the redacted text "
                    "is shown as the next observation."},
    {"action": "repo_apply_patch", "tier": 2, "scopes": ["fs.workspace.write"],
     "run": repo_apply_patch,
     "description": "Edit or create ONE text file of the task worktree (step-wise loop only). "
                    "Args: path, mode ('patch': a strict unified diff, <= 16 KiB; 'write': the "
                    "whole file, <= 32 KiB), expected_sha256 (the sha256 repo_read showed, or "
                    "'absent' for a new file). Refused unless that version was shown."},
]

# W4 item 8 close (COUNCIL-fix1215-w11 item 2): the specs join the production dispatcher in the
# same commit that excludes STEPWISE_ONLY_ACTIONS from the one-shot planner (planner/factory.py).
# Registered is not usable: every call still needs the step-wise binding, which only the
# step-wise loop enters (mode off).
TOOLS = SPECS
