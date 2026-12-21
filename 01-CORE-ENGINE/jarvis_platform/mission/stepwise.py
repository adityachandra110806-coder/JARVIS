"""Step-wise Night Shift loop (JV-ARCH-601 D; COUNCIL-fix1215-w4 item 5, built DISABLED;
COUNCIL-fix1215-w11 item 3 P3/P4; design DESIGN-ARCH-601-r2 sections 4.1-4.4, 6.2).

Each turn the model proposes ONE step. Trusted code normalises it (five-action allowlist, catalog
tier floor, `t<NN>` step id, model authority fields dropped, `service` / branch keys refused,
`terminal_exec` limited to `git add -- <written paths>` and `git commit -m <msg>`), checks the
cumulative graph limits over every attempted step, and sends it through MissionRunner (all five
kernel gates). The model then sees a bounded, redacted, delimited observation; repo text is
rendered from the task's ObservationBuffer, which records the receipts that later authorise an
edit.

MODE OFF. `run_stepwise` runs only when the engine's `loop_mode` is "stepwise" (set only by
trusted wiring; nothing in production sets it) AND a task worktree is active. Activation waits for
the conditions of ruling item 6.

Order per turn (design 4.4): cancel -> HALT -> (first turn only) provider destination -> metered
model call (HALT + model_call budget inside the meter) -> format errors charged to the retry
budget -> normalise (a refusal is final) -> graph limits (the 16th attempt is refused before
dispatch) -> plan + ledger -> step boundary (HALT, step budget, run_step) -> outcome rules (gate,
policy and unknown outcomes are final; a retriable failure is charged to the retry budget) ->
observation. `finish` is accepted only after cancel, HALT and the final budget check; its summary
is stored as MODEL-EXPLAINED text, never as a verified fact.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from core.mission_runner import StepStatus
from core.objection import ObjectionCategory
from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph
from core.safety import SystemHalted

from jarvis_platform.evidence import store as _evidence
from jarvis_platform.evidence import redact as _redact
from . import gates as _gates

STEPWISE_ACTIONS = ("repo_list", "repo_read", "repo_apply_patch", "terminal_exec",
                    "sandbox_test_run")
FINISH = "finish"
DROPPED_KEYS = frozenset({"side_effect_free", "verifier", "write_paths", "step_id", "risk_tier",
                          "dependencies_healthy", "strategy"})
REFUSED_KEYS = frozenset({"service"}) | frozenset(PlanBudget().branch_keys)
ALLOWED_KEYS = frozenset({"action", "args", "description"})
MAX_GIT_ADD_PATHS = 20
MAX_COMMIT_MSG = 500
MAX_DESCRIPTION = 300
MAX_SUMMARY = 2000
OBS_CHARS = 12000              # one observation (repo.RENDER_CAP)
TAIL_CHARS = 2000              # stdout / stderr tail shown per stream
TRANSCRIPT_CHARS = 60000       # older observation bodies are compacted beyond this
POLICY = "step-wise proposal refused (policy)"
NOT_RESUMED = ("a step-wise mission is never resumed (its observation receipts died with the "
               "process): ended FAILED")
_CTRL = re.compile(r"[\x00-\x1f\x7f\u0080-\u009f]")
_TAG = re.compile(r"<(/?)(observation)", re.IGNORECASE)


class PolicyRefused(Exception):
    """A proposal the loop will not dispatch: final, with an objection."""


# ------------------------------------------------------------------ delimiting (design 4.2, N5)
def escape(text: Any) -> str:
    """`<observation` / `</observation` in ANY case become `&lt;observation` / `&lt;/observation`,
    so data can never open or close an observation block."""
    return _TAG.sub(lambda m: "&lt;" + m.group(1) + m.group(2), str(text))


class Transcript:
    """The model context of one mission: the goal is sent separately; this holds the model's own
    proposals (echoed, escaped) and the observations (escaped, delimited). Beyond
    TRANSCRIPT_CHARS the OLDEST observation bodies are replaced by a marker (they were already
    shown in full on an earlier turn)."""

    def __init__(self, cap: int = TRANSCRIPT_CHARS) -> None:
        self.cap = cap
        self.items: List[Dict[str, str]] = []

    def add_model(self, step_id: str, proposal: Dict[str, Any]) -> None:
        shown = {k: proposal[k] for k in ("action", "args", "description", "summary")
                 if k in proposal}
        self.items.append({"kind": "model", "id": step_id,
                           "text": escape(json.dumps(shown, sort_keys=True, default=str)[:4000])})

    def add_observation(self, step_id: str, body: str) -> None:
        self.items.append({"kind": "obs", "id": step_id, "text": escape(body)})

    def _block(self, it: Dict[str, str]) -> str:
        if it["kind"] == "model":
            return f"[your step {it['id']}] {it['text']}"
        return f'<observation step="{it["id"]}">\n{it["text"]}\n</observation>'

    def render(self) -> str:
        blocks = [self._block(it) for it in self.items]
        total = sum(len(b) + 1 for b in blocks)
        for i, it in enumerate(self.items):
            if total <= self.cap:
                break
            if it["kind"] == "obs" and it["text"] != "[observation omitted by compaction]":
                total -= len(blocks[i])
                it["text"] = "[observation omitted by compaction]"
                blocks[i] = self._block(it)
                total += len(blocks[i])
        return "\n".join(blocks)


# ------------------------------------------------------------------ the trusted normaliser (4.3)
def _plain_text(value: Any, cap: int, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > cap:
        raise PolicyRefused(f"{what} must be 1-{cap} characters")
    if _CTRL.search(value) or any(_is_format(ch) for ch in value):
        raise PolicyRefused(f"{what} contains a control or format character")
    return value


def _is_format(ch: str) -> bool:
    import unicodedata
    return unicodedata.category(ch) in ("Cf", "Cs")


def check_terminal_args(args: Dict[str, Any], written: List[str]) -> None:
    """B9: only `["git","add","--",p1..pk]` (1 <= k <= 20, each a path this mission's
    repo_apply_patch wrote) or `["git","commit","-m",msg]`. No other key (no workspace, cwd or
    timeout), no other option, no extra element."""
    from jarvis_platform.workspace import safe_fs
    if set(args) != {"argv"}:
        raise PolicyRefused("terminal_exec: only an `argv` argument is accepted on this path")
    argv = args["argv"]
    if not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
        raise PolicyRefused("terminal_exec: argv must be a list of strings")
    if argv[:3] == ["git", "add", "--"]:
        paths = argv[3:]
        if not 1 <= len(paths) <= MAX_GIT_ADD_PATHS:
            raise PolicyRefused(f"terminal_exec: git add takes 1-{MAX_GIT_ADD_PATHS} paths")
        done = set(written)
        for p in paths:
            try:
                norm = "/".join(safe_fs.normalise(p))
            except Exception:   # noqa: BLE001 - FsRefused or anything else: refused
                raise PolicyRefused("terminal_exec: git add path breaks the path rules") from None
            if norm != p or norm not in done:
                raise PolicyRefused("terminal_exec: git add accepts only paths this mission's "
                                    "repo_apply_patch wrote")
        return
    if len(argv) == 4 and argv[:3] == ["git", "commit", "-m"]:
        _plain_text(argv[3], MAX_COMMIT_MSG, "terminal_exec: commit message")
        return
    raise PolicyRefused("terminal_exec: only `git add -- <written paths>` and "
                        "`git commit -m <msg>` are accepted on this path")


# W4 L3 (COUNCIL-fix1215-w19 item 11): git reads `*`, `?` and `[` in a pathspec as a glob even
# after `--`, so a written file named `*` (POSIX) or `[ab].py` would stage other changes of the
# task worktree too. Each validated path is therefore passed with the `:(literal)` magic.
LITERAL_PATHSPEC = ":(literal)"


def literal_git_add_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """The `terminal_exec` args to dispatch for args that `check_terminal_args` ACCEPTED: on the
    `git add -- <written paths>` path every path becomes `:(literal)<path>`, so git stages
    exactly the paths this mission wrote; any other argv (`git commit -m`) is unchanged."""
    argv = list(args["argv"])
    if argv[:3] != ["git", "add", "--"]:
        return {"argv": argv}
    return {"argv": argv[:3] + [LITERAL_PATHSPEC + p for p in argv[3:]]}


def normalise_step(proposal: Any, n: int, catalog: Dict[str, Dict[str, Any]],
                   written: List[str]) -> Dict[str, Any]:
    """The trusted step for model proposal number `n` (1-based), or PolicyRefused."""
    if not isinstance(proposal, dict):
        raise PolicyRefused("proposal must be an object")
    bad = sorted(str(k) for k in proposal if k in REFUSED_KEYS)
    if bad:
        raise PolicyRefused(f"proposal sets refused keys {bad}")
    unknown = sorted(str(k) for k in proposal if k not in ALLOWED_KEYS | DROPPED_KEYS)
    if unknown:
        raise PolicyRefused(f"proposal has unknown keys {unknown[:5]}")
    action = proposal.get("action")
    if action not in STEPWISE_ACTIONS:
        raise PolicyRefused(f"action {str(action)[:64]!r} is not one of the step-wise actions")
    entry = catalog.get(action) if isinstance(catalog, dict) else None
    floor = entry.get("tier") if isinstance(entry, dict) else None
    if isinstance(floor, bool) or not isinstance(floor, int):
        raise PolicyRefused(f"action {action!r} is not in the tool catalog of this task")
    args = proposal.get("args", {})
    if not isinstance(args, dict):
        raise PolicyRefused("args must be an object")
    if action == "terminal_exec":
        check_terminal_args(args, written)
        args = literal_git_add_args(args)
    step: Dict[str, Any] = {"step_id": f"t{n:02d}", "action": action,
                            "args": json.loads(json.dumps(args)), "risk_tier": floor}
    desc = proposal.get("description")
    if isinstance(desc, str) and desc.strip():
        step["description"] = desc[:MAX_DESCRIPTION]
    return step


def stepwise_catalog(catalog: Any) -> Dict[str, Dict[str, Any]]:
    """What the step-wise model is shown: the task's catalog restricted to the five actions,
    with their registered tiers."""
    if not isinstance(catalog, dict):
        return {}
    return {a: dict(catalog[a]) for a in STEPWISE_ACTIONS if isinstance(catalog.get(a), dict)}


# ------------------------------------------------------------------ observations (4.2)
def _tail(text: Any) -> str:
    if not isinstance(text, str) or not text:
        return ""
    red = _redact.redact(text)
    return red if len(red) <= TAIL_CHARS else "[earlier output cut]\n" + red[-TAIL_CHARS:]


_PATCH_FORMAT = re.compile(r"^[A-Za-z]+: PatchFormatError: ")


def is_patch_format_error(outcome: Any) -> bool:
    """The FAILED outcome of a repo_apply_patch whose diff was malformed or did not match
    (repo.PatchFormatError through CheckedDispatcher: `ToolRefused: PatchFormatError: ...`)."""
    err = getattr(outcome, "error", None)
    return isinstance(err, str) and bool(_PATCH_FORMAT.match(err))


def observation(step: Dict[str, Any], outcome: Any, result: Any, buffer: Any) -> str:
    """Bounded, redacted text for the model. Repo text comes only from `buffer.render`, which
    records the receipts for exactly what it returns."""
    action, status = step.get("action"), outcome.status.value
    lines = [f"{action} {status}"]
    if outcome.status is StepStatus.FAILED:
        lines.append("error: " + _tail(str(getattr(outcome, "error", "") or outcome.reason))[:600])
        return "\n".join(lines)
    r = result if isinstance(result, dict) else {}
    if action in ("repo_list", "repo_read") and isinstance(r.get("obs_ref"), str):
        if action == "repo_list":
            lines.append(f"truncated: {r.get('truncated') is True}; skipped: "
                         f"{json.dumps(r.get('skipped', {}), sort_keys=True)[:300]}")
        else:
            for f in r.get("files", [])[:5]:
                if isinstance(f, dict):
                    lines.append(json.dumps({k: f.get(k) for k in (
                        "path", "sha256", "absent", "refused", "total_lines", "start_line",
                        "n_lines", "partial", "redacted") if k in f}, sort_keys=True)[:600])
        lines.append(buffer.render(r["obs_ref"], OBS_CHARS))
    elif action == "repo_apply_patch":
        lines.append(json.dumps({k: r.get(k) for k in ("path", "sha256_before", "sha256_after",
                                                        "bytes_after", "hunks")},
                                sort_keys=True)[:600])
    else:
        lines.append(f"returncode: {r.get('returncode')}; timed_out: {r.get('timed_out')}")
        for name in ("stdout", "stderr"):
            t = _tail(r.get(name))
            if t:
                lines.append(f"{name}:\n{t}")
    return "\n".join(lines)


# ------------------------------------------------------------------ the loop (4.4)
def run_stepwise(engine: Any, mid: str, context: Optional[Dict[str, Any]], ws: Any) -> Any:
    """Run mission `mid` step-wise inside the task scope of worktree `ws` (TaskWorkspace).
    Returns the terminal MissionRecord."""
    from jarvis_platform.daemon import procs as _procs
    from jarvis_platform.tools import repo as _repo
    from jarvis_platform.tools._common import ToolError
    from jarvis_platform.planner.providers import (ProviderError, ProviderUnavailable)
    from jarvis_platform.workspace import provider_destinations as _dest
    from .engine import HALTED_REASON, MissionState

    rec = engine.store.get(mid)
    if rec.state is not MissionState.CREATED:
        return engine._finish(mid, MissionState.FAILED, NOT_RESUMED)
    key = engine._keys.get(mid, mid)
    provider = getattr(engine.planner, "provider", None)
    if provider is None or not callable(getattr(provider, "next_step", None)):
        return engine._finish(mid, MissionState.FAILED, "step-wise loop: no step-capable provider")
    if engine.budget is not None:
        from jarvis_platform.budget.usage import MeteredProvider
        if not isinstance(provider, MeteredProvider):
            return engine._finish(mid, MissionState.FAILED,
                                  "step-wise loop: the provider is not metered (refused)")
    read = getattr(engine.planner, "catalog", None)
    catalog = stepwise_catalog(read() if callable(read) else None)
    if not catalog:
        return engine._finish(mid, MissionState.FAILED, "step-wise loop: no tool catalog")
    try:
        high_risk = engine._high_risk_actions()
    except Exception as exc:   # noqa: BLE001
        return engine._finish(mid, MissionState.FAILED, f"step-wise loop: {type(exc).__name__}")
    try:
        binding_cm = _repo.bound_stepwise_task(engine.rt, key, ws.path)
    except ToolError as exc:   # the task guard could not be built: FAILED before any model call
        return engine._finish(mid, MissionState.FAILED, str(exc)[:500])
    engine._move(mid, MissionState.PLANNED, plan={"mode": "stepwise", "steps": []})
    rec = engine._move(mid, MissionState.RUNNING)
    engine._note_task(mid, (context or {}).get("task"))
    runner = engine.runner_factory(mid)
    with binding_cm as binding:
        return _loop(engine, rec, mid, key, provider, catalog, high_risk, binding, runner, ws,
                     _procs, _dest, ProviderError, ProviderUnavailable, HALTED_REASON,
                     MissionState)


def _loop(engine, rec, mid, key, provider, catalog, high_risk, binding, runner, ws, _procs, _dest,
          ProviderError, ProviderUnavailable, HALTED_REASON, MissionState):
    transcript = Transcript()
    attempted: List[Dict[str, Any]] = []
    retries, turn, proposals = 0, 0, 0
    max_turns = PlanBudget().max_depth + engine.max_retries + 1
    corr = rec.correlation_id

    def stop_check(where: str):
        stop = engine._stop_reason(mid, where)
        return engine._finish(mid, stop[0], stop[1]) if stop is not None else None

    def charge_retry(why: str):
        nonlocal retries
        engine._budget_check(mid, "retry")
        retries += 1
        if retries > engine.max_retries:
            return engine._finish(mid, MissionState.FAILED,
                                  f"step-wise loop: retries exhausted ({why})"[:500])
        return None

    while True:
        turn += 1
        _procs.set_current_task(key)
        done = stop_check(f"step-wise turn {turn}")
        if done is not None:
            return done
        if turn > max_turns:
            return engine._finish(mid, MissionState.FAILED, "step-wise loop: turn limit reached")
        if turn == 1:   # 6.2: before the FIRST model call; nothing is sent without approval
            try:
                desc = provider.descriptor()
            except Exception:   # noqa: BLE001 - an unknown destination is not approved
                desc = None
            why = _dest.refusal(getattr(ws, "original_repo", None), desc)
            if why:
                return engine._finish(mid, MissionState.FAILED, why)
        try:
            proposal = provider.next_step(rec.goal, transcript.render(), catalog)
        except SystemHalted:
            return engine._finish(mid, MissionState.FAILED, HALTED_REASON)
        except ProviderUnavailable as exc:   # transport: not the model's format
            return engine._finish(mid, MissionState.FAILED,
                                  f"step-wise loop: provider unavailable: {type(exc).__name__}")
        except ProviderError as exc:         # truncated or not JSON: a format error
            done = charge_retry("format error")
            if done is not None:
                return done
            transcript.add_observation(f"turn{turn}", "format error: " +
                                       f"{type(exc).__name__}: {str(exc)[:300]}; answer with ONE "
                                       "JSON object")
            continue
        proposals += 1
        if isinstance(proposal, dict) and proposal.get("action") == FINISH:
            return _finish_turn(engine, mid, proposal, MissionState, HALTED_REASON)
        try:
            step = normalise_step(proposal, len(attempted) + 1, catalog,
                                  binding.buffer.written_paths())
            try:   # B10: every attempted step counts, plus this one; 16th attempt refused
                validate_plan_graph(attempted + [step], PlanBudget(), high_risk)
            except PlanRejected as exc:
                raise PolicyRefused(f"graph limits: {exc}") from None
        except PolicyRefused as exc:
            engine.objections.record(mid, corr, ObjectionCategory.AUTHORITY_VIOLATION,
                                     f"{POLICY}: {exc}"[:500])
            return engine._finish(mid, MissionState.FAILED, f"{POLICY}: {exc}"[:500])
        transcript.add_model(step["step_id"], proposal)
        index = len(attempted)
        engine.store.update(mid, plan={"mode": "stepwise", "steps": attempted + [step]})
        engine._ledger(f"{mid}:turn{index}", {"mission_id": mid, "step": step})
        # the step boundary, as the one-shot loop: HALT, step budget, run_step
        budget_stop: Optional[BaseException] = None
        _evidence.begin_capture()
        try:
            engine.rt.kill_switch.assert_running(f"mission {mid} step {index}")
            try:
                engine._budget_check(mid, "step")
            except Exception as exc:   # noqa: BLE001 - re-raised below for the budget hook
                budget_stop = exc
            else:
                attempted.append(step)
                outcome = runner.run_step(step, index)
        except SystemHalted:
            _evidence.record_step_evidence(
                engine.store, mid, index, step["step_id"], "blocked", HALTED_REASON,
                _gates.halted_gates(), step=step,
                correlation_id=_evidence.correlation_for(mid, step, index),
                result=_evidence.take_capture())
            return engine._finish(mid, MissionState.FAILED, HALTED_REASON)
        except Exception as exc:   # noqa: BLE001
            return engine._finish(mid, MissionState.FAILED, f"runner error: {type(exc).__name__}")
        if budget_stop is not None:
            _evidence.take_capture()
            raise budget_stop
        noted = _evidence.take_capture()
        result = noted if noted is not None else getattr(outcome, "result", None)
        gates = _gates.gates_for(outcome.status.value, outcome.reason, step,
                                 getattr(outcome, "error", None))
        _evidence.record_step_evidence(
            engine.store, mid, index, outcome.step_id, outcome.status.value, outcome.reason, gates,
            step=step, correlation_id=getattr(outcome, "correlation_id", None), result=result,
            error=getattr(outcome, "error", None), risk_tier=getattr(outcome, "risk_tier", None))
        engine._emit_gates(corr, mid, outcome.step_id, gates)
        engine._emit(corr, "mission.step", {"mission_id": mid, "index": index,
                                            "step_id": outcome.step_id,
                                            "status": outcome.status.value})
        if outcome.status is StepStatus.FAILED and step["action"] == "repo_apply_patch" \
                and is_patch_format_error(outcome):
            # the model's diff was malformed or did not match: nothing was written (the tool
            # refuses before any I/O on the target). A format error: charged to the retry budget
            # and shown back, never a dispatch-safety refusal.
            done = stop_check("retry") or charge_retry("patch format error")
            if done is not None:
                return done
            transcript.add_observation(step["step_id"], observation(step, outcome, None, None))
            continue
        if outcome.status not in (StepStatus.DISPATCHED, StepStatus.SKIPPED):
            unknown = engine._outcome_unknown(outcome)
            if unknown:
                engine.objections.record(
                    mid, corr, ObjectionCategory.UNRESOLVED_UNCERTAINTY,
                    f"step {index} outcome unknown (side effect may have happened): {unknown}")
                return engine._finish(mid, MissionState.FAILED,
                                      f"step {index} outcome unknown (not retried): {unknown}"[:500])
            refusal = engine._safety_refusal(outcome)
            if refusal:
                engine.objections.record(mid, corr, ObjectionCategory.AUTHORITY_VIOLATION,
                                         f"step {index} refused at dispatch: {refusal}")
                return engine._finish(mid, MissionState.FAILED,
                                      f"step {index} refused (not retried): {refusal}"[:500])
            if outcome.status is not StepStatus.FAILED:   # a gate refused: final
                engine.objections.record(mid, corr, ObjectionCategory.AUTHORITY_VIOLATION,
                                         f"step {index} {outcome.status.value}: {outcome.reason}")
                return engine._finish(mid, MissionState.FAILED,
                                      f"step {index} {outcome.status.value}: "
                                      f"{engine._failure_text(outcome)}"[:500])
            done = stop_check("retry") or charge_retry(f"step {index} failed")
            if done is not None:
                return done
        try:
            body = observation(step, outcome, result, binding.buffer)
        except Exception as exc:   # noqa: BLE001 - nothing unrendered is ever claimed as shown
            return engine._finish(mid, MissionState.FAILED,
                                  f"step-wise loop: observation failed: {type(exc).__name__}")
        transcript.add_observation(step["step_id"], body)


def _finish_turn(engine, mid, proposal, MissionState, HALTED_REASON):
    """B10: cancel, then HALT, then the final budget check; only then DONE. The summary is the
    model's own text: stored as MODEL-EXPLAINED, never verified."""
    if mid in engine._cancel:
        return engine._finish(mid, MissionState.CANCELLED, "cancelled by operator")
    try:
        engine.rt.kill_switch.assert_running(f"mission {mid} finish")
    except Exception:   # noqa: BLE001 - halted or unreadable
        return engine._finish(mid, MissionState.FAILED, HALTED_REASON)
    engine._budget_check(mid, "final")
    summary = proposal.get("summary")
    summary = summary[:MAX_SUMMARY] if isinstance(summary, str) else ""
    rec = engine.store.get(mid)
    plan = dict(rec.plan or {})
    plan["finish_summary"] = summary
    engine.store.update(mid, plan=plan)
    return engine._finish(mid, MissionState.DONE,
                          "step-wise loop finished (the model's summary is MODEL-EXPLAINED)")
