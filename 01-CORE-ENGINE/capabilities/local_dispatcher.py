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
    delete_file {"path": str}                   -> {"deleted", "path"}
    move_file   {"src": str, "dst": str}        -> {"moved", "src", "dst"}
    memory_write {"namespace", "key", "value"}  -> {"written"}
    memory_read  {"namespace", "key"}           -> {"value"}
    generate_document {"title", "lines"}         -> PDF metadata only

`delete_file`/`move_file` (Capability #5, "broader action surface" — added
in response to a real gap Fable's adversarial review identified: the
original 4-action surface was too narrow to credibly claim "terminal/
computer control" at full scope) both go through the exact same `_confine()`
realpath-containment boundary as `read_file`/`write_file` — for `move_file`
BOTH `src` and `dst` are independently confined, so this cannot be used to
move a file to, or from, outside `workdir` in either direction.

`write_file`/`read_file`/`list_dir` paths are confined to `workdir` via
`realpath()` containment (same strong-validation approach as
`security/scope_guard.py` Layer 2) — a path that resolves outside `workdir`
is refused, fail-closed, never silently clamped.

**`run_python` is NOT covered by `_confine()` and is not contained at all.**
Landed from an independent Council architectural review
(COUNCIL_REVIEW_2026-08-22.md): `run_python` executes arbitrary,
caller-supplied Python source as a real, separate OS process. That process
can open, write, or delete any path the OS user JARVIS runs as can reach —
including files outside `workdir`, and including files inside `app_root`
(verified by direct reproduction: a `run_python` step opened and overwrote
a governance-file stand-in inside `app_root` from outside `workdir`).
`_confine()`'s realpath containment only ever applies to the *path
arguments* of the other six actions; it has no way to constrain what
arbitrary code does once it is running as its own process, and this module
makes no attempt to. This is the same "not a sandbox" property
`ORCHESTRATION_BOUNDARY.md` already documents for `MissionRunner` as a
whole (a dispatcher is not otherwise constrained to only touch declared
`write_paths`) and the same "OS enforcement is the only real boundary"
principle `CLAUDE.md` states for the entire system — restated here
explicitly because `run_python` is the one action where the gap between
"this module confines paths" and "this module confines *code*" is total,
not partial. Building real process-level sandboxing (a restricted OS
token/job object, a container, a genuinely separate least-privileged
account) is a materially larger architectural undertaking than this
module's scope and was NOT attempted — flagged for an explicit Director/
operator decision before `run_python` is ever exposed to a real,
untrusted, or adversarial planner. Today it is safe only to the extent
that whatever produces the `code` argument is already trusted.

**DECIDED (operator addendum, 2026-08-22): DEFER, with a standing
architectural boundary.** Real sandboxing was not implemented and is not
authorized by that decision. The boundary going forward:

> Arbitrary/generated Python must not be exposed through autonomous
> MissionRunner/Dispatcher execution until an appropriate Python sandbox
> has been separately implemented, tested, adversarially reviewed, and
> accepted.

`run_python`'s current, authorized scope is unchanged: it exists to be
called with hand-authored code (as `capabilities/demo_harness.py` does
today), not code chosen by an autonomous planner — no planner exists
anywhere in this repository per `CLAUDE.md`'s own stated gaps, so this
boundary is not currently crossed by anything in the tree. It must not be
silently expanded into unrestricted autonomous code execution before a
sandboxing milestone (process isolation, filesystem isolation, resource
limits, execution timeouts, reliable termination, network restrictions,
dependency/package restrictions, escape resistance, auditability, approval
semantics, failure/recovery behavior — all independently addressed) is
separately implemented, tested, adversarially reviewed, and accepted. That
milestone is not authorized by this note and was not attempted here.

Note (2026-11-28): the "no planner exists" sentence above is out of date.
`core/planner.py` (A2 bounded planning) now exists as reviewed code that is
not activated, and it does not reference this dispatcher. The boundary
above still applies.

`run_python` and `schedule_task` are disabled by default (F-008). To enable
them, set `JARVIS_ENABLE_LOCAL_EXECUTION=1` in the operator-controlled
environment before constructing this dispatcher. The opt-in is fixed for
that instance. `capabilities/demo_harness.py` opts in only while building
its own throwaway demo dispatcher and then restores the environment.
MissionRunner still requires Tier 3 approval for each step.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
import threading
from typing import Any, Dict, Mapping

from core.mission_runner import Step
from security import path_containment

from capabilities.documents import generate_pdf, validate_pdf
from capabilities.product_memory import ProductMemory
from capabilities.research import ResearchError, fetch_and_extract
from capabilities.scheduling import (
    SchedulingError,
    create_one_shot_task,
    delete_task,
    task_exists,
)
from capabilities.image_understanding import ImageUnderstandingError, describe_image
from capabilities.video_understanding import VideoUnderstandingError, analyze_video


DECISION_RECORD = """\
Part 7 Decisions Log — proposed entries (F-C2-3, F-C9-6)

  Recorded 2026-08-24, following the same pattern as
  core/recovery_authorization.py's DECISION_RECORD, per C9-SCHEDULING-1.0.md
  F-C9-6's own note that a Tier decision here should be "recorded per this
  codebase's own established pattern... not re-guessed by an implementer a
  third time." Both decisions below were made directly by the operator, in
  session, via an explicit choice — not inferred from CLAUDE.md's undefined
  "critical" catch-all or derived by analogy, which is exactly what caused
  the 2026-08-23 same-day revert of an earlier, un-derivable attempt at
  F-C2-3 (see C2-CODEEXEC-1.0.md §5).

  Decision (F-C2-3): run_python is risk_tier: 3. It is unconfined
  arbitrary-process code execution — not bounded by _confine() at all,
  unlike every other action in this module — and can do everything
  delete_file can do (calling os.remove itself, unconstrained) plus escape
  workdir/app_root entirely. Tier 3 never runs unattended, at any autonomy
  level, per CLAUDE.md.

  Decision (F-C9-6): schedule_task is risk_tier: 3; unschedule_task and
  check_task_exists remain risk_tier: 1. schedule_task creates a real,
  persistent OS-level task that executes unattended at a future time —
  materially the same "unattended future execution" risk class as
  run_python and delete_file. unschedule_task (removing a task this same
  session created) and check_task_exists (read-only) do not carry that
  risk.

  Rationale: both decisions were architecturally ready but blocked purely
  on decision authority, not on open engineering questions — the
  2026-08-23 revert record already establishes the facts (unconfined
  execution, persistent future-executing side effect) that make Tier 3 the
  correct call for run_python/schedule_task; what was missing was a real
  operator making that call rather than an implementer inferring it.

  Amends: capabilities/demo_harness.py's risk_tier declarations at all
  run_python and schedule_task call sites; C2-CODEEXEC-1.0.md and
  C9-SCHEDULING-1.0.md are updated to reflect RESOLVED status.
  Enforced by: core/mission_runner.py's Gate 4 (Tier-3 human-approval
  requirement) and Gate 3 (autonomy-dial unattended-Tier ceiling), tested
  in capabilities/tests/test_demo_harness.py and demonstrated live in
  capabilities/demo_harness.py's demo_run_python_unattended_is_correctly_
  refused_at_tier_3 / demo_schedule_task_unattended_is_correctly_refused_
  at_tier_3.
  Depends on: nothing new — the same risk_tier self-declaration mechanism
  already governing every other action in this module (see module
  docstring: risk_tier is a caller-declared claim, not independently
  re-derived from the action name by core/mission_runner.py or
  core/plan_safety.py).
"""


_ALLOWED_ACTIONS = (
    "run_python",
    "write_file",
    "read_file",
    "list_dir",
    "delete_file",
    "move_file",
    "memory_write",
    "memory_read",
    "generate_document",
    "web_fetch",
    "schedule_task",
    "unschedule_task",
    "check_task_exists",
    "describe_image",
    "analyze_video",
)
_MAX_FETCH_URL_CHARS = 2048
_DEFAULT_FETCH_TIMEOUT = 10.0
_DEFAULT_FETCH_MAX_EXCERPT = 2000
_DEFAULT_FETCH_MAX_RESPONSE_BYTES = 10_000_000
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


_RESERVED_WINDOWS_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)


def _reject_reserved_windows_device_name(path: str) -> None:
    """Landed from FABLE_REVIEW_SESSION_2026-08-22.md Area 6: a Windows
    reserved device name (NUL, CON, COM1, ...) as a path component is not a
    containment escape (it never touches anything outside workdir) but
    silently produces a FALSE SUCCESS — e.g. write_file(path="NUL") reports
    written=True/a real byte count while the data is actually discarded to
    the null device — exactly the "silent wrong-success" pattern this
    campaign's directive forbids. A reserved name is invalid on Windows
    regardless of extension (NUL.txt also maps to the device) and
    regardless of which path component it appears in, so every component
    is checked, not just the final one.

    Platform-guarded (independent Council architectural review,
    COUNCIL_REVIEW_2026-08-22.md): every one of these names (`aux`,
    `prn.log`, `nul`, `com3`, ...) is a legal, ordinary filename on Linux —
    the documented production target (CLAUDE.md: "Target OS is Ubuntu
    24.04 LTS"). This check is a Windows-dev-host correctness fix; applying
    it unconditionally would silently narrow the production target's legal
    path space for no real benefit there (there is no NUL/CON/AUX device
    file to be fooled by on Linux).
    """
    if os.name != "nt":
        return
    for component in path.replace("\\", "/").split("/"):
        stem = component.split(".", 1)[0].strip()
        if stem.upper() in _RESERVED_WINDOWS_DEVICE_NAMES:
            raise LocalDispatchError(
                f"LocalDispatcher: path {path!r} contains a reserved Windows "
                f"device name component ({component!r}) — refusing "
                f"(fail-closed; would silently discard data with a false "
                f"success report rather than write a real file)."
            )


def _is_ancestor(candidate: str, other: str) -> bool:
    # Shared component-aware primitive (CR-4/F-075).
    return path_containment.is_within(other, candidate, strict=True)


_DEFAULT_MAX_FILE_BYTES = 50_000_000  # 50 MB


@dataclass(frozen=True)
class LocalDispatcher:
    workdir: str
    app_root: str
    db_path: str
    memory_namespace: str
    timeout_seconds: float = 30.0
    max_file_bytes: int = _DEFAULT_MAX_FILE_BYTES
    _owned_tasks: set[str] = field(default_factory=set, init=False, repr=False, compare=False)
    _task_lock: Any = field(default_factory=threading.RLock, init=False, repr=False, compare=False)
    _local_execution_enabled: bool = field(
        default_factory=lambda: os.environ.get("JARVIS_ENABLE_LOCAL_EXECUTION") == "1",
        init=False, repr=False, compare=False,
    )

    def __post_init__(self) -> None:
        if self.max_file_bytes is None or self.max_file_bytes <= 0:
            raise ValueError(
                "LocalDispatcher: max_file_bytes must be a positive number."
            )
        if self.timeout_seconds is None or self.timeout_seconds <= 0:
            raise ValueError(
                "LocalDispatcher: timeout_seconds must be a positive number."
            )
        workdir_real = os.path.realpath(self.workdir)
        app_root_real = os.path.realpath(self.app_root)
        # same_path(), not ==: a raw comparison missed an identical location
        # spelled once with and once without the \?\ prefix (SS208).
        if (path_containment.same_path(workdir_real, app_root_real)
                or _is_ancestor(workdir_real, app_root_real)):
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
        _reject_reserved_windows_device_name(path)
        candidate = path if os.path.isabs(path) else os.path.join(self.workdir, path)
        real = path_containment.resolve(candidate)
        root = path_containment.resolve(self.workdir)
        # Landed from FABLE_REVIEW_SESSION_2026-08-22.md Area 6: realpath()
        # preserves a leading Windows extended-length "\\?\" prefix when the
        # input already has one, but self.workdir (set at construction,
        # never given that prefix) never does — so a legitimate "\\?\"-form
        # path pointing at a real in-workdir file was refused as "outside
        # workdir" purely because one side of the string comparison had the
        # prefix and the other didn't, not because of any real escape.
        # Compared. Failed closed (safe), but a real correctness bug for a
        # legitimate long-path caller. Stripped only for THIS comparison;
        # the returned `real` keeps whatever form it resolved to.
        # That stripping now lives in security/path_containment.comparable()
        # (CR-4/F-075), shared with every other containment site.
        if not path_containment.is_within(real, root):
            raise LocalDispatchError(
                f"LocalDispatcher: path {path!r} resolves to {real!r}, "
                f"outside workdir {root!r} — refusing (fail-closed)."
            )
        return real

    def _reject_multiply_linked(self, target: str, path: str, action: str) -> None:
        """Fail-closed hardlink-containment precondition for actions that
        hand `target` to a library (PIL/cv2) which opens the path itself,
        the same class of gap read_file/write_file already guard against:
        `_confine()`'s realpath/prefix containment cannot see a
        pre-existing hardlink inside workdir that aliases a file outside
        it. st_nlink != 1 is a signal, not a precise external-vs-internal
        classifier (same disclosed trade-off as write_file's own
        precondition) — two files hardlinked to each other entirely inside
        workdir are also refused, not only a genuine escape.

        Unlike read_file's fd-bound os.fstat() check, this is a pathname
        stat: describe_image()/analyze_video() open `target` themselves, so
        there is no fd of ours to bind the check to, leaving a narrow
        TOCTOU window between this check and their own open() call — the
        same pathname-based trade-off write_file's own destination check
        already accepts and discloses.
        """
        try:
            st = os.stat(target)
        except OSError as exc:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} failed for {path!r}: {exc}"
            ) from exc
        if st.st_nlink != 1:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} target {path!r} is a "
                f"multiply-linked file (st_nlink={st.st_nlink}) — refusing "
                f"(fail-closed). A pre-existing hardlink inside workdir may "
                f"alias a file outside workdir; pathname/realpath "
                f"containment alone cannot detect this."
            )

    def __call__(self, step: Step, /) -> Dict[str, Any]:
        action = step.get("action")
        if action not in _ALLOWED_ACTIONS:
            raise LocalDispatchError(
                f"LocalDispatcher: unsupported action {action!r}; allowed: "
                f"{_ALLOWED_ACTIONS}"
            )
        if action in ("run_python", "schedule_task") and not self._local_execution_enabled:
            raise LocalDispatchError(
                f"LocalDispatcher: {action} is disabled. Set "
                "JARVIS_ENABLE_LOCAL_EXECUTION=1 before constructing the dispatcher to enable it."
            )
        args = step.get("args") or {}
        if not isinstance(args, Mapping):
            # Landed from a real, directly-reproduced gap found while
            # extending this campaign's mutation-testing coverage:
            # write_file/read_file/list_dir/delete_file/move_file/
            # run_python read `args.get(...)` directly instead of going
            # through `_action_args()` (which memory_write/memory_read/
            # generate_document already use) — a non-Mapping `args` (e.g.
            # a list) let a raw AttributeError ("'list' object has no
            # attribute 'get'") leak instead of the documented
            # LocalDispatchError contract every other malformed-input path
            # in this module uses.
            raise LocalDispatchError(
                f"LocalDispatcher: {action} requires args to be a mapping"
            )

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

        if action == "web_fetch":
            # F-C6-1 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION
            # CAMPAIGN): research.fetch_and_extract() had zero Authorization/
            # Audit evidence because nothing routed it through MissionRunner
            # at all. This wires it in as an ordinary bounded action, same
            # as every other action here.
            #
            # allow_private_networks is deliberately NOT exposed via
            # `args` — it is a network-egress safety default (F-C6-2 SSRF
            # protection), and a plan step's own declared args must not be
            # able to silently disarm it. If a real caller ever needs the
            # opt-out, that is a LocalDispatcher construction-time decision
            # (a trusted operator's choice), not a plan-author's.
            fetch_args = self._action_args(step, action)
            url = fetch_args.get("url")
            if not isinstance(url, str) or not url:
                raise LocalDispatchError(
                    "LocalDispatcher: web_fetch requires args.url (non-empty str)"
                )
            if len(url) > _MAX_FETCH_URL_CHARS:
                raise LocalDispatchError(
                    f"LocalDispatcher: web_fetch args.url exceeds "
                    f"{_MAX_FETCH_URL_CHARS} characters"
                )
            timeout = fetch_args.get("timeout", _DEFAULT_FETCH_TIMEOUT)
            if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
                raise LocalDispatchError(
                    "LocalDispatcher: web_fetch args.timeout must be a "
                    f"positive number, got {timeout!r}"
                )
            max_excerpt = fetch_args.get("max_excerpt", _DEFAULT_FETCH_MAX_EXCERPT)
            if not isinstance(max_excerpt, int) or isinstance(max_excerpt, bool) or max_excerpt <= 0:
                raise LocalDispatchError(
                    "LocalDispatcher: web_fetch args.max_excerpt must be a "
                    f"positive int, got {max_excerpt!r}"
                )
            max_response_bytes = fetch_args.get(
                "max_response_bytes", _DEFAULT_FETCH_MAX_RESPONSE_BYTES
            )
            if (
                not isinstance(max_response_bytes, int)
                or isinstance(max_response_bytes, bool)
                or max_response_bytes <= 0
            ):
                raise LocalDispatchError(
                    "LocalDispatcher: web_fetch args.max_response_bytes must "
                    f"be a positive int, got {max_response_bytes!r}"
                )
            try:
                result = fetch_and_extract(
                    url,
                    timeout=timeout,
                    max_excerpt=max_excerpt,
                    max_response_bytes=max_response_bytes,
                    allow_private_networks=False,
                )
            except ResearchError as exc:
                raise LocalDispatchError(f"LocalDispatcher: web_fetch failed: {exc}") from exc
            return {
                "url": result.url,
                "status": result.status,
                "title": result.title,
                "text_excerpt": result.text_excerpt,
                "byte_count": result.byte_count,
            }

        if action in ("schedule_task", "unschedule_task", "check_task_exists"):
            # F-C9-1 part 2 / C9's structural gap (RESOLVED, 2026-08-23,
            # TRUTH-FIRST CERTIFICATION CAMPAIGN): the scheduling wrapper
            # (capabilities/scheduling.py) had zero Authorization/Audit
            # coverage — nothing routed it through MissionRunner. Wired in
            # here the same way web_fetch was (F-C6-1).
            #
            # Tier declaration is a plan-author decision at the call site
            # (demo_harness.py etc.), same as every other action.
            # `schedule_task`/`unschedule_task`'s correct risk_tier is
            # HUMAN_DECISION_REQUIRED (F-C9-6, new finding — see
            # C9-SCHEDULING-1.0.md): neither literally matches CLAUDE.md's
            # named Tier-3 categories ("deploy to production", "delete
            # data" — a scheduled task is not unambiguously "data" the way
            # a file is), and an earlier attempt this same session to
            # derive Tier 3 here by analogy to a since-reverted F-C2-3
            # resolution did not hold up under review (see
            # `demo_harness.py`'s scheduling-demo docstring). Do not
            # re-derive a Tier here without an actual recorded decision —
            # this comment exists so a future reader does not repeat that
            # mistake a third time.
            sched_args = self._action_args(step, action)
            if action == "check_task_exists":
                task_name = sched_args.get("task_name")
                if not isinstance(task_name, str) or not task_name:
                    raise LocalDispatchError(
                        "LocalDispatcher: check_task_exists requires "
                        "args.task_name (non-empty str)"
                    )
                try:
                    exists = task_exists(task_name)
                except SchedulingError as exc:
                    raise LocalDispatchError(
                        f"LocalDispatcher: check_task_exists failed: {exc}"
                    ) from exc
                return {"task_name": task_name, "exists": exists}
            if action == "unschedule_task":
                task_name = sched_args.get("task_name")
                if not isinstance(task_name, str) or not task_name:
                    raise LocalDispatchError(
                        "LocalDispatcher: unschedule_task requires "
                        "args.task_name (non-empty str)"
                    )
                with self._task_lock:
                    if task_name not in self._owned_tasks or any(c in task_name for c in "*?"):
                        raise LocalDispatchError("task was not created by this dispatcher session")
                    try:
                        delete_task(task_name)
                    except SchedulingError as exc:
                        raise LocalDispatchError(
                            f"LocalDispatcher: unschedule_task failed: {exc}"
                        ) from exc
                    self._owned_tasks.remove(task_name)
                return {"task_name": task_name, "deleted": True}
            # action == "schedule_task"
            task_name = sched_args.get("task_name")
            command = sched_args.get("command")
            start_time_hhmm = sched_args.get("start_time_hhmm")
            if not isinstance(task_name, str) or not task_name:
                raise LocalDispatchError(
                    "LocalDispatcher: schedule_task requires args.task_name "
                    "(non-empty str)"
                )
            if not isinstance(command, str) or not command:
                raise LocalDispatchError(
                    "LocalDispatcher: schedule_task requires args.command "
                    "(non-empty str)"
                )
            if not isinstance(start_time_hhmm, str) or not start_time_hhmm:
                raise LocalDispatchError(
                    "LocalDispatcher: schedule_task requires "
                    "args.start_time_hhmm (non-empty str)"
                )
            if any(c in task_name for c in "*?"):
                raise LocalDispatchError("wildcard task names are forbidden")
            with self._task_lock:
                try:
                    if task_name not in self._owned_tasks and task_exists(task_name):
                        raise LocalDispatchError("refusing to overwrite a task owned by another session")
                    create_one_shot_task(task_name, command, start_time_hhmm)
                except SchedulingError as exc:
                    raise LocalDispatchError(
                        f"LocalDispatcher: schedule_task failed: {exc}"
                    ) from exc
                self._owned_tasks.add(task_name)
            return {"task_name": task_name, "scheduled": True}

        if action == "describe_image":
            # C11A structural gap (RESOLVED, 2026-08-23, TRUTH-FIRST
            # CERTIFICATION CAMPAIGN): describe_image() had zero
            # Authorization/Audit evidence — nothing routed it through
            # MissionRunner. Wired in the same way web_fetch/schedule_task
            # were. `path` goes through the SAME _confine() containment
            # every other path-taking action uses — describe_image() itself
            # has no path confinement of its own, so without this the
            # action would be a local-file-disclosure vector reading
            # anything the OS user can reach, the same class of gap F-C6-3
            # closed for research.py's file:// handling.
            image_args = self._action_args(step, action)
            path = image_args.get("path")
            if not isinstance(path, str) or not path:
                raise LocalDispatchError(
                    "LocalDispatcher: describe_image requires args.path "
                    "(non-empty str)"
                )
            target = self._confine(path)
            self._reject_multiply_linked(target, path, action)
            try:
                description = describe_image(target)
            except ImageUnderstandingError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: describe_image failed: {exc}"
                ) from exc
            return {"path": target, "description": description}

        if action == "analyze_video":
            # Same resolution as describe_image, immediately above — C12A's
            # structural gap, same fix shape, same _confine() containment
            # reasoning (analyze_video() has no path confinement of its own
            # either).
            video_args = self._action_args(step, action)
            path = video_args.get("path")
            if not isinstance(path, str) or not path:
                raise LocalDispatchError(
                    "LocalDispatcher: analyze_video requires args.path "
                    "(non-empty str)"
                )
            target = self._confine(path)
            self._reject_multiply_linked(target, path, action)
            try:
                analysis = analyze_video(target)
            except VideoUnderstandingError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: analyze_video failed: {exc}"
                ) from exc
            return {
                "path": target,
                "frame_count": analysis.frame_count,
                "fps": analysis.fps,
                "width": analysis.width,
                "height": analysis.height,
                "net_horizontal_travel_px": analysis.net_horizontal_travel_px,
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
            except subprocess.TimeoutExpired as exc:
                # Landed from C2-CODEEXEC-1.0 contract review (F-C2-2): every
                # other run_python failure path raises LocalDispatchError;
                # this one previously let a raw subprocess.TimeoutExpired
                # escape, inconsistent with the module's own documented
                # error contract (MissionRunner's generic exception handling
                # still caught it, so this was never a safety hole — only an
                # untested, undocumented contract inconsistency).
                raise LocalDispatchError(
                    f"LocalDispatcher: run_python exceeded "
                    f"timeout_seconds={self.timeout_seconds!r} and was "
                    f"terminated."
                ) from exc
            finally:  # Known false positive: interpreter_trace reports the delete below (HIGH).
                try:  # workdir is set at construction, never from a step; the rest is clock + PID.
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
                content_bytes = len(content.encode("utf-8"))
                if content_bytes > self.max_file_bytes:
                    # Landed from C5-FS-1.0 contract review (F-C5-3): the
                    # 4096-char excerpt cap on RETURNED results never
                    # bounded the underlying disk write itself — a
                    # write_file call could write an arbitrarily large
                    # file with no guard at all.
                    raise LocalDispatchError(
                        f"LocalDispatcher: write_file content ({content_bytes} "
                        f"bytes) exceeds max_file_bytes={self.max_file_bytes} "
                        f"— refusing"
                    )
                # Hardlink-containment precondition (LocalDispatcher hardlink
                # audit, HANDOVER.md §30/§31): a pre-existing multiply-linked
                # object at `target` may be a hardlink whose OTHER directory
                # entry lives outside `workdir` (e.g. in `app_root`) —
                # `_confine()`'s realpath/prefix containment cannot see this,
                # since a hardlink has no symlink-style target to resolve
                # through. Mirrors core/executor.py's `_write_chunks()`
                # pre-existing-path precondition exactly (same reasoning,
                # same st_nlink != 1 signal, same pattern): reject BEFORE any
                # write, rather than silently detaching the alias via
                # os.replace() and reporting ordinary success. os.replace()
                # would not corrupt the external file's content either way —
                # this precondition exists to keep an anomalous destination
                # from being indistinguishable from an anomaly-free one, not
                # because the replace itself is unsafe.
                #
                # F-080 (Council COUNCIL-batchI-low-unclassified-r1, accepted Low
                # residual risk): this rejection is BEST-EFFORT. It rejects an
                # anomaly observed at this pre-check only. The check is a pathname
                # os.stat(), not an fd-bound fstat(), so a hardlink created
                # concurrently between this stat and the later os.replace() is not
                # rejected, and that result can look like an ordinary success. The
                # code writes the content to a sibling temporary file first, then
                # os.replace() swaps the destination directory entry, so replacement
                # through a destination hardlink does not modify the content of the
                # other (external) link's file. Reopen F-080 if this write stops using
                # sibling-temp replacement, or if evidence shows a confidentiality or
                # integrity effect.
                try:
                    # F-122: Wrap destination stat failures as write_file errors.
                    try:
                        existing_nlink = os.stat(target).st_nlink
                    except FileNotFoundError:
                        pass  # no pre-existing object at `target` -- an ordinary new-file write
                    else:
                        if existing_nlink != 1:
                            raise LocalDispatchError(
                                f"LocalDispatcher: write_file target {path!r} is "
                                f"REJECTED: pre-existing multiply-linked "
                                f"destination (st_nlink={existing_nlink}) — "
                                f"refusing (fail-closed). A multiply-linked "
                                f"object at this path may alias a file outside "
                                f"workdir that pathname/realpath containment "
                                f"cannot detect; this precondition rejects the "
                                f"write rather than silently detaching the alias "
                                f"and reporting ordinary success."
                            )
                    dir_ = os.path.dirname(target)
                    os.makedirs(dir_, exist_ok=True)
                    # Task D (crash-mid-write hardening): write to a sibling
                    # temp file in the SAME directory (so os.replace is an
                    # atomic rename on both POSIX and Windows, never a
                    # cross-filesystem copy) then rename over the target.
                    # The old direct open(target, "w") left a reader — or a
                    # crash mid-write — observing a truncated/partial file
                    # for the entire duration of the write; a step killed
                    # mid-write now leaves either the untouched original or
                    # nothing at `target`, never a partial one.
                    fd, tmp_path = tempfile.mkstemp(
                        prefix=".jarvis_write_", dir=dir_
                    )
                    try:
                        with os.fdopen(fd, "w", encoding="utf-8") as f:
                            f.write(content)
                            f.flush()
                            os.fsync(f.fileno())
                        os.replace(tmp_path, target)
                    except BaseException:
                        try:
                            os.unlink(tmp_path)
                        except OSError:
                            pass
                        raise
                except OSError as exc:
                    raise LocalDispatchError(
                        f"LocalDispatcher: write_file failed for {path!r}: {exc}"
                    ) from exc
                return {
                    "written": True,
                    "path": target,
                    "bytes": len(content.encode("utf-8")),
                }
            # Hardlink-containment precondition, object-identity-bound (not
            # a separate pathname stat): opened once, by the exact fd that
            # is then read from, so the anomaly check and the actual read
            # refer to the identical filesystem object with no window for a
            # later hardlink/replace to change what "target" resolves to
            # between the check and the read (the A3 TOCTOU lesson --
            # core/executor.py binds its own check to an already-open fd via
            # os.fstat() for the same reason). A stat() on the path string,
            # done separately before open(), would not have this property.
            # Same disclosed conservative trade-off as write_file's own
            # precondition below: st_nlink != 1 is a signal, not a precise
            # external-vs-internal classifier, so two files hardlinked to
            # each other entirely inside workdir are also refused here, not
            # only on write (see the paired tests in
            # capabilities/tests/test_local_dispatcher.py).
            try:
                fd = os.open(target, os.O_RDONLY)
            except OSError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: read_file failed for {path!r}: {exc}"
                ) from exc
            fd_owned = True
            try:
                st = os.fstat(fd)
                if st.st_nlink != 1:
                    raise LocalDispatchError(
                        f"LocalDispatcher: read_file target {path!r} is a "
                        f"multiply-linked file (st_nlink={st.st_nlink}) — "
                        f"refusing (fail-closed). A pre-existing hardlink "
                        f"inside workdir may alias a file outside workdir; "
                        f"pathname/realpath containment alone cannot detect "
                        f"this. Checked via os.fstat() on the same file "
                        f"descriptor being read, not a separate pathname "
                        f"stat, so this cannot race against what is "
                        f"actually read."
                    )
                # Checked before reading, not after: the point of a size cap
                # is to avoid pulling an arbitrarily large file into memory
                # in the first place (same reasoning as research.py's
                # mid-read size cap, F-C5-3). Reading st_size from the same
                # fd, for the same object-identity-binding reason as above.
                if st.st_size > self.max_file_bytes:
                    raise LocalDispatchError(
                        f"LocalDispatcher: read_file target {path!r} "
                        f"({st.st_size} bytes) exceeds max_file_bytes="
                        f"{self.max_file_bytes} — refusing"
                    )
                f = os.fdopen(fd, "r", encoding="utf-8")
                fd_owned = False  # f now owns fd and will close it
                with f:
                    content = f.read()
            except OSError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: read_file failed for {path!r}: {exc}"
                ) from exc
            finally:
                if fd_owned:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            return {"content": _excerpt(content), "path": target}

        if action == "list_dir":
            path = args.get("path", ".")
            if not isinstance(path, str):
                # Landed from a real, directly-reproduced gap found while
                # extending this campaign's mutation-testing coverage:
                # list_dir was the one action among the six file-based
                # actions that didn't validate path's type before calling
                # _confine() — a non-str path let a raw AttributeError
                # ("'int' object has no attribute 'replace'") leak from
                # _reject_reserved_windows_device_name()'s string handling.
                raise LocalDispatchError(
                    f"LocalDispatcher: list_dir requires args.path to be a str, "
                    f"got {type(path).__name__}"
                )
            target = self._confine(path)
            try:
                entries = os.listdir(target)
            except OSError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: list_dir failed for {path!r}: {exc}"
                ) from exc
            return {"entries": sorted(entries)}

        if action == "delete_file":
            path = args.get("path")
            if not isinstance(path, str) or not path:
                raise LocalDispatchError("LocalDispatcher: delete_file requires args.path")
            target = self._confine(path)
            try:
                os.remove(target)
            except OSError as exc:
                raise LocalDispatchError(
                    f"LocalDispatcher: delete_file failed for {path!r}: {exc}"
                ) from exc
            return {"deleted": True, "path": target}

        # action == "move_file"
        src = args.get("src")
        dst = args.get("dst")
        if not isinstance(src, str) or not src:
            raise LocalDispatchError("LocalDispatcher: move_file requires args.src")
        if not isinstance(dst, str) or not dst:
            raise LocalDispatchError("LocalDispatcher: move_file requires args.dst")
        src_target = self._confine(src)
        dst_target = self._confine(dst)
        try:
            # Same conservative pathname precondition as write_file: this
            # rejects internal hardlinks too and retains a stat/replace race.
            for role, path, target in (("source", src, src_target),
                                       ("destination", dst, dst_target)):
                try:
                    nlink = os.stat(target).st_nlink
                except FileNotFoundError:
                    if role == "destination":
                        continue
                    raise
                if nlink != 1:
                    raise LocalDispatchError(
                        f"LocalDispatcher: move_file {role} {path!r} is a "
                        f"multiply-linked file (st_nlink={nlink}) — refusing "
                        f"(fail-closed). A hardlink may alias a file outside "
                        f"workdir that pathname/realpath containment cannot detect."
                    )
            os.makedirs(os.path.dirname(dst_target), exist_ok=True)
            os.replace(src_target, dst_target)
        except OSError as exc:
            raise LocalDispatchError(
                f"LocalDispatcher: move_file failed for {src!r} -> {dst!r}: {exc}"
            ) from exc
        return {"moved": True, "src": src_target, "dst": dst_target}
