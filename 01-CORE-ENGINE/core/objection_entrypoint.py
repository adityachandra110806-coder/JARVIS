"""F-002 Track 2B: process entrypoint for recording an objection.

    python -m core.objection_entrypoint < request.json     # record one
    python -m core.objection_entrypoint --verify           # operator check
    python -m core.objection_entrypoint --history <mission_id>

This is a separate process, independent of action dispatch, as
core/objection.py requires ("a standalone recording API for a caller
independent of action dispatch, not an inline pre-dispatch hook").
core/route_entrypoint.py and core/mission_runner.py do not import it, and
recording here can never block, delay or change an action.

Record mode reads ONE JSON object from stdin:

    {"mission_id": ..., "correlation_id": ..., "category": <ObjectionCategory
     NAME>, "evidence": <text>}

and writes ONE JSON line to stdout: {"sequence", "pointer_current", "error"}.

Exit codes: 0 committed (sequence is not null; the pointer may still be
stale, see pointer_current); 2 invalid input; 3 refused (not recorded);
4 construction failure (Runtime or ObjectionLog could not be built).

Evidence longer than core.objection.MAX_EVIDENCE_BYTES is rejected, never
truncated. Evidence text never appears in the record-mode output or in any
error: errors are fixed strings or exception class names only. --history is
the operator read surface and does print stored evidence, which is
operator-only data.

The store is the Runtime's objections_dir (JARVIS_DATA/objections). The
dedicated writer identity and OS protection of that directory are host work
(B4 / F-093), not provided by this module.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.identity import EntityType, IdMode, entity_of, validate
from core.objection import (
    MAX_EVIDENCE_BYTES,
    Objection,
    ObjectionCategory,
    ObjectionLog,
)

EXIT_OK = 0
EXIT_INVALID_INPUT = 2
EXIT_REFUSED = 3
EXIT_CONSTRUCTION_FAILED = 4

# Generous bound on the raw request: 4096 evidence bytes can grow to about
# 24 KiB as JSON \\uXXXX escapes. Anything larger is refused unparsed.
MAX_REQUEST_BYTES = 64 * 1024
REQUEST_FIELDS = frozenset({"mission_id", "correlation_id", "category", "evidence"})

# Must equal the names ObjectionLog.__init__ derives (pinned by a test).
_DB_NAME = "objections.sqlite3"
_CHECKPOINT_NAME = "objections.checkpoint"
_PENDING_NAME = "objections.pending"


class InvalidRequest(ValueError):
    """Carries a fixed message only; never request content."""


# ----------------------------------------------------------- store report

def objection_store_report(directory: str) -> str:
    """Return 'absent', 'intact' or 'broken: <reason>' for a store directory.

    Read-only and lock-free: it never creates the store or any of its files,
    never takes the checkpoint lock and never replays a pending record, so a
    caller on an action path (Runtime.preflight) is never delayed by an
    objection writer. The chain is checked with ObjectionLog's own
    verification code on an instance whose constructor is deliberately not
    run. A recording in progress may read as broken until it commits.
    Reasons are fixed module strings or exception class names, never
    evidence text.
    """
    try:
        names = os.listdir(directory)
    except FileNotFoundError:
        return "absent"
    except OSError as exc:
        return f"broken: cannot list store ({type(exc).__name__})"
    if not names:
        return "absent"
    try:
        reader = _reader(directory)
        os.stat(reader.db_path)
    except FileNotFoundError:
        return "broken: objection database missing"
    except OSError as exc:
        return f"broken: cannot stat objection database ({type(exc).__name__})"
    try:
        with closing(reader._connect(readonly=True)) as conn:
            reader._verified_rows(conn)
    except ValueError as exc:
        # Only the module's own plain ValueError messages are fixed strings;
        # subclasses (JSON/Unicode decode errors) are reported by class name.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        return f"broken: {reason}"
    except Exception as exc:
        return f"broken: {type(exc).__name__}"
    return "intact"


def _reader(directory: str) -> ObjectionLog:
    reader = ObjectionLog.__new__(ObjectionLog)  # no __init__: creates nothing
    root = Path(directory).resolve()
    reader.db_path = root / _DB_NAME
    reader.checkpoint_path = root / _CHECKPOINT_NAME
    reader.pending_path = root / _PENDING_NAME
    return reader


# ---------------------------------------------------------------- request

def _no_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise InvalidRequest("duplicate key in request")
        result[key] = value
    return result


def parse_request(raw: bytes) -> Objection:
    """Validate a raw stdin request into an Objection; InvalidRequest otherwise."""
    if len(raw) > MAX_REQUEST_BYTES:
        raise InvalidRequest("request too large")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except InvalidRequest:
        raise
    except (UnicodeDecodeError, ValueError):
        raise InvalidRequest("request is not valid UTF-8 JSON") from None
    if not isinstance(data, dict) or set(data) != REQUEST_FIELDS:
        raise InvalidRequest(
            "request must be an object with exactly mission_id, correlation_id, "
            "category, evidence")
    category = data["category"]
    if type(category) is not str or category not in ObjectionCategory.__members__:
        raise InvalidRequest("category must be an ObjectionCategory name")
    evidence = data["evidence"]
    if type(evidence) is not str:
        raise InvalidRequest("evidence must be text")
    try:
        size = len(evidence.encode("utf-8"))
    except UnicodeEncodeError:
        raise InvalidRequest("evidence is not encodable as UTF-8") from None
    if size > MAX_EVIDENCE_BYTES:
        # Rejected, never truncated.
        raise InvalidRequest(f"evidence exceeds {MAX_EVIDENCE_BYTES} UTF-8 bytes")
    try:
        return Objection(data["mission_id"], data["correlation_id"],
                         ObjectionCategory[category], evidence)
    except Exception:
        raise InvalidRequest("invalid mission_id or correlation_id") from None


# ------------------------------------------------------------------- modes

def _emit(payload: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, sort_keys=True) + "\n")
    sys.stdout.flush()


def _result(sequence: Optional[int], pointer_current: bool, error: Optional[str]) -> Dict[str, Any]:
    return {"sequence": sequence, "pointer_current": pointer_current, "error": error}


def _runtime():
    from core.bootstrap import Runtime  # lazy: core.bootstrap imports this module
    return Runtime()


def record(raw: bytes) -> int:
    try:
        objection = parse_request(raw)
    except InvalidRequest as exc:
        _emit(_result(None, False, f"invalid input: {exc}"))
        return EXIT_INVALID_INPUT
    try:
        log = _runtime().open_objection_log()
    except Exception as exc:
        _emit(_result(None, False, f"construction failed: {type(exc).__name__}"))
        return EXIT_CONSTRUCTION_FAILED
    result = log.raise_objection(objection)
    if result.sequence is None:
        _emit(_result(None, False, result.error or "refused"))
        return EXIT_REFUSED
    _emit(_result(result.sequence, result.pointer_current, result.error))
    return EXIT_OK


def verify() -> int:
    try:
        rt = _runtime()
    except Exception as exc:
        _emit({"state": "error", "error": f"construction failed: {type(exc).__name__}"})
        return EXIT_CONSTRUCTION_FAILED
    if objection_store_report(rt.objections_dir) == "absent":
        _emit({"state": "absent"})
        return EXIT_OK
    try:
        report = rt.open_objection_log().verify_chain()
    except Exception as exc:
        _emit({"state": "broken", "reason": type(exc).__name__})
        return EXIT_REFUSED
    if report.get("intact"):
        _emit({"state": "intact", "rows": report["rows"], "tip": report["tip"]})
        return EXIT_OK
    _emit({"state": "broken", "reason": report.get("reason", "unknown")})
    return EXIT_REFUSED


def history(mission_id: str) -> int:
    try:
        validate(mission_id, IdMode.LEGACY, "mission_id")
        if mission_id != mission_id.strip() or entity_of(mission_id) is not EntityType.MISSION:
            raise ValueError
    except Exception:
        _emit({"error": "invalid input: invalid mission_id"})
        return EXIT_INVALID_INPUT
    try:
        rt = _runtime()
    except Exception as exc:
        _emit({"error": f"construction failed: {type(exc).__name__}"})
        return EXIT_CONSTRUCTION_FAILED
    if objection_store_report(rt.objections_dir) == "absent":
        _emit({"mission_id": mission_id, "objections": []})
        return EXIT_OK
    try:
        records = rt.open_objection_log().history(mission_id=mission_id)
    except ValueError as exc:
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        _emit({"error": f"history refused: {reason}"})
        return EXIT_REFUSED
    except Exception as exc:
        _emit({"error": f"history refused: {type(exc).__name__}"})
        return EXIT_REFUSED
    _emit({"mission_id": mission_id, "objections": [
        {"mission_id": item.mission_id, "correlation_id": item.correlation_id,
         "category": item.primary_category.name, "evidence": item.evidence,
         "raised_at": item.raised_at}
        for item in records]})
    return EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return record(sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1))
    if argv == ["--verify"]:
        return verify()
    if len(argv) == 2 and argv[0] == "--history":
        return history(argv[1])
    _emit({"error": "invalid input: usage: [--verify | --history <mission_id>]"})
    return EXIT_INVALID_INPUT


if __name__ == "__main__":
    raise SystemExit(main())
