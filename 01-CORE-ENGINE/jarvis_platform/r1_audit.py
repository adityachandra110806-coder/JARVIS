"""Platform-side R1 audit reads (F-093 R1, CONTRACT-B6-R1 W6, 3.4, F-4).

In R1 mode a `jarvis` process holds a `core.state_client.RemoteAuditLog`: no raw connection
(`.conn` raises). The platform readers (API audit view, Morning Report) need the writer's
`rows_truncated` flag next to the rows, which `RemoteAuditLog.read_recent()` /
`read_by_correlation()` do not return, so these helpers issue the same verbs through the audit
object's own `StateClient` and apply the same reply-shape checks. They only read: no verb here
writes, and nothing is retried.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

#: AUDIT_READ_RECENT accepts limit 1..200 (CONTRACT-B6-R1 3.4).
READ_RECENT_MAX = 200


def is_r1_audit(audit: Any) -> bool:
    """True for the R1 audit object (a RemoteAuditLog)."""
    try:
        from core.state_client import RemoteAuditLog
    except ImportError:          # a kernel without the R1 client
        return False
    return isinstance(audit, RemoteAuditLog)


def _unavailable(verb: str):
    from core.state_protocol import StateWriterUnavailable
    return StateWriterUnavailable("MALFORMED", verb)


def read_recent(audit: Any, limit: int) -> Tuple[List[Dict[str, Any]], bool]:
    """(rows newest first, rows_truncated). `limit` is clamped to 1..200."""
    limit = max(1, min(int(limit), READ_RECENT_MAX))
    result = audit.client.call("AUDIT_READ_RECENT", {"limit": limit})
    if (type(result) is not dict or list(result) != ["rows", "rows_truncated"]
            or type(result["rows"]) is not list or type(result["rows_truncated"]) is not bool
            or any(type(r) is not dict for r in result["rows"])):
        raise _unavailable("AUDIT_READ_RECENT")
    return result["rows"], result["rows_truncated"]


def read_by_correlation(audit: Any, correlation_id: str) -> Tuple[List[Dict[str, Any]], bool]:
    """(rows in seq order, rows_truncated) for exactly one correlation id (F-4)."""
    result = audit.client.call("AUDIT_READ_BY_CORRELATION", {"ids": [correlation_id]})
    if (type(result) is not dict or list(result) != ["rows", "rows_truncated"]
            or type(result["rows"]) is not dict
            or type(result["rows"].get(correlation_id)) is not list
            or type(result["rows_truncated"]) is not bool):
        raise _unavailable("AUDIT_READ_BY_CORRELATION")
    return result["rows"][correlation_id], result["rows_truncated"]
