"""Objection hook: record a disagreement via core/objection.py. Never blocks, never overrides.

The hook only WRITES. It returns diagnostics, raises nothing, and nothing in the
platform treats an objection as a veto or as permission: the operator's request
still flows through the gates unchanged.
"""
from __future__ import annotations

from typing import Optional

from core.objection import Objection, ObjectionCategory, ObjectionLog, RecordingResult

_MAX = 3500  # bytes headroom under core.objection.MAX_EVIDENCE_BYTES


class ObjectionHook:
    def __init__(self, log: Optional[ObjectionLog] = None) -> None:
        self.log = log
        self.recorded = 0
        self.init_error: Optional[str] = None   # set by the wiring when a real log could not be opened

    def record(self, mission_id: str, correlation_id: str,
               category: ObjectionCategory, evidence: str) -> RecordingResult:
        if self.log is None:
            return RecordingResult(None, False, "NoLog")
        try:
            # WP-07: objection text can quote a tool's own error; store it redacted (best-effort).
            from jarvis_platform.evidence.redact import redact
            text = redact(evidence).encode("utf-8")[:_MAX].decode("utf-8", "ignore")
            res = self.log.raise_objection(Objection(mission_id, correlation_id, category, text))
        except Exception as exc:  # recording must never disturb the caller
            return RecordingResult(None, False, type(exc).__name__)
        if res.sequence is not None:
            self.recorded += 1
        return res
