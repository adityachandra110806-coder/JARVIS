"""F-002 Track 2B: process entrypoint for recording an objection.

    python -m core.objection_entrypoint < request.json     # record one
    python -m core.objection_entrypoint --verify           # operator check
    python -m core.objection_entrypoint --history <mission_id>

Ported from d088095 under COUNCIL-fix1215-w1-RULING.md item 14 (narrowed
scope). This is a separate process, independent of action dispatch, as
core/objection.py requires; core/route_entrypoint.py and
core/mission_runner.py do not import it, and recording here can never
block, delay or change an action.

One canonical opener: the store is JARVIS_DATA/objections
(objections_dir_from_env(), resolved exactly as core.bootstrap.Runtime
resolves JARVIS_DATA), opened by open_objection_log(). Recording and
--history use it WITHOUT constructing the full Runtime (no kill switch,
autonomy dial, audit log or executable binding is built).

--verify is read-only. It never constructs ObjectionLog (whose constructor
creates, reconciles, replays and repairs), takes no lock and opens the
history database with SQLite `mode=ro&immutable=1`, so it writes nothing.
It exits 0 only for an intact store, and nonzero for an absent store, a
partial store (a required file missing) or any verification failure; it
never creates, replays or repairs anything.

Record mode reads ONE JSON object from stdin:

    {"mission_id": ..., "correlation_id": ..., "category": <ObjectionCategory
     NAME>, "evidence": <text>}

and writes ONE JSON line to stdout: {"sequence", "pointer_current", "error"}.

Exit codes: 0 committed (record) / intact (verify); 2 invalid input;
3 refused (not recorded) / absent, partial or broken (verify);
4 construction failure.

Evidence longer than core.objection.MAX_EVIDENCE_BYTES is rejected, never
truncated. Evidence text never appears in the record-mode output or in any
error: errors are fixed strings or exception class names only. --history is
the operator read surface and does print stored evidence, which is
operator-only data. The dedicated writer identity and OS protection of the
store directory are host work (B4 / F-093), not provided by this module.
"""

from __future__ import annotations

import json
import os
import sqlite3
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

OBJECTIONS_SUBDIR = "objections"
# Must equal the names ObjectionLog.__init__ derives (pinned by a test).
DB_NAME = "objections.sqlite3"
STATE_NAME = "objection_state.sqlite3"
CHECKPOINT_NAME = "objections.checkpoint"
PENDING_NAME = "objections.pending"
# Files every constructed store has; the checkpoint exists once a row does.
REQUIRED_NAMES = (DB_NAME, STATE_NAME)
STORE_NAMES = (DB_NAME, STATE_NAME, CHECKPOINT_NAME, "objections.checkpoint.lock",
               PENDING_NAME, "objections.pending.tmp")


class InvalidRequest(ValueError):
    """Carries a fixed message only; never request content."""


# -------------------------------------------------------- canonical opener

def objections_dir_from_env() -> str:
    """JARVIS_DATA/objections, with JARVIS_DATA resolved and validated
    exactly as core.bootstrap.Runtime does, without building a Runtime."""
    from core.bootstrap import _resolve_state_path, env  # lazy: no Runtime
    home = env("JARVIS_HOME", "/srv/jarvis")
    data = _resolve_state_path("JARVIS_DATA", env("JARVIS_DATA", os.path.join(home, "data")),
                               "DATA")
    return os.path.join(data, OBJECTIONS_SUBDIR)


def open_objection_log(directory: Optional[str] = None) -> ObjectionLog:
    """The one canonical opener for recording (and --history)."""
    return ObjectionLog(objections_dir_from_env() if directory is None else directory)


# ------------------------------------------------------- read-only verify

def _reader(directory: str) -> ObjectionLog:
    reader = ObjectionLog.__new__(ObjectionLog)  # no __init__: creates nothing
    root = Path(directory).resolve()
    reader.db_path = root / DB_NAME
    reader.state_path = root / STATE_NAME
    reader.checkpoint_path = root / CHECKPOINT_NAME
    reader.pending_path = root / PENDING_NAME
    return reader


def verify_store(directory: str) -> Tuple[int, Dict[str, Any]]:
    """(exit code, report) for a store directory. Writes nothing."""
    try:
        present = set(os.listdir(directory))
    except FileNotFoundError:
        return EXIT_REFUSED, {"state": "absent"}
    except OSError as exc:
        return EXIT_REFUSED, {"state": "broken", "reason": f"cannot list store ({type(exc).__name__})"}
    if not present & set(STORE_NAMES):
        return EXIT_REFUSED, {"state": "absent"}
    missing = [name for name in REQUIRED_NAMES if name not in present]
    if missing:
        return EXIT_REFUSED, {"state": "partial", "missing": missing}
    reader = _reader(directory)
    try:
        uri = reader.db_path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
            rows, _ = reader._verified_rows(conn)
    except ValueError as exc:
        # Only the module's own plain ValueError messages are fixed strings.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        return EXIT_REFUSED, {"state": "broken", "reason": reason}
    except Exception as exc:  # noqa: BLE001
        return EXIT_REFUSED, {"state": "broken", "reason": type(exc).__name__}
    return EXIT_OK, {"state": "intact", "rows": len(rows),
                     "tip": rows[-1]["row_hash"] if rows else None}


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


def record(raw: bytes) -> int:
    try:
        objection = parse_request(raw)
    except InvalidRequest as exc:
        _emit(_result(None, False, f"invalid input: {exc}"))
        return EXIT_INVALID_INPUT
    try:
        log = open_objection_log()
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
        directory = objections_dir_from_env()
    except Exception as exc:
        _emit({"state": "error", "error": f"construction failed: {type(exc).__name__}"})
        return EXIT_CONSTRUCTION_FAILED
    code, report = verify_store(directory)
    _emit(report)
    return code


def history(mission_id: str) -> int:
    try:
        validate(mission_id, IdMode.LEGACY, "mission_id")
        if mission_id != mission_id.strip() or entity_of(mission_id) is not EntityType.MISSION:
            raise ValueError
    except Exception:
        _emit({"error": "invalid input: invalid mission_id"})
        return EXIT_INVALID_INPUT
    try:
        directory = objections_dir_from_env()
    except Exception as exc:
        _emit({"error": f"construction failed: {type(exc).__name__}"})
        return EXIT_CONSTRUCTION_FAILED
    code, report = verify_store(directory)
    if report.get("state") == "absent":
        _emit({"mission_id": mission_id, "objections": []})
        return EXIT_OK
    if code != EXIT_OK:
        _emit({"error": f"history refused: store {report.get('state')}"})
        return EXIT_REFUSED
    try:
        records = open_objection_log(directory).history(mission_id=mission_id)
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
