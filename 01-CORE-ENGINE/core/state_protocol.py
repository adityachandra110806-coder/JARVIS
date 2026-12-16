"""State-writer protocol v1 (CONTRACT-B6-R1 section 3): constants, the closed
verb table, canonical encoding with strict decoding, size caps, and the
SCM_CREDENTIALS / recvmsg helpers shared by the writer (core.state_writer)
and its clients (WP-C core.state_client).

Everything here fails closed: a value that is not exactly what the table says
raises ProtocolError carrying the refusal code, and nothing is ever coerced.

Normative summary (section 3):
- one message = one request or reply, canonical JSON
  (core.safety_binding.canonical: ASCII wire bytes, trailing newline);
- request ``{"v":1,"id":<32 lowercase hex>,"verb":<VERB>,"args":{...}}`` with
  the envelope keys exactly in that order and the args keys exactly in the
  verb table order below;
- reply ``{"v":1,"id":<echo>,"ok":bool,"result":<object|null>,"error":<CODE|null>}``;
- request and reply cap 196608 bytes; ``payload``/``result`` canonical value
  encoding cap 131072 bytes; ``reason``/``error`` 16384 decoded characters;
- ASCII applies to the wire bytes only. Decoded strings may hold any code
  point except NUL in identifier fields and lone surrogates anywhere;
- the verb set is closed: no verb arms, resets, raises, deletes, rewrites,
  clears, begins, or sets a time.
"""

from __future__ import annotations

import json
import re
import socket
import struct
from types import MappingProxyType

from core.safety_binding import canonical

PROTOCOL_VERSION = 1

# --------------------------------------------------------------- transport
RUN_DIR = "/run/jarvis-state"
CONTROL = "control"
STATE = "state"
SOCKET_FILES = MappingProxyType({CONTROL: "control.sock", STATE: "state.sock"})
SOCKET_PATHS = MappingProxyType({name: f"{RUN_DIR}/{fname}" for name, fname in SOCKET_FILES.items()})

REQUEST_CAP = 196608
REPLY_CAP = 196608
VALUE_CAP = 131072          # payload / result canonical value bytes
TEXT_CAP = 16384            # reason / error decoded characters
TRUNCATION_SUFFIX = "…[truncated]"
TRUNCATION_KEEP = 16368     # CQ-12: keep at most 16368 characters, then the suffix
SOCKET_BUFFER_MIN = 2 * REQUEST_CAP
PAYLOAD_DEPTH_MAX = 32
ENVELOPE_DEPTH_MAX = 6

CONTROL_DEADLINE = 5.0
STATE_DEADLINE = 10.0
SWEEP_DEADLINE = 300.0
STATUS_FRESHNESS = 2.0
CONTROL_REQUEST_WINDOW = 1.0   # control.sock: complete request within 1.0 s
STATE_IDLE_LIMIT = 5.0         # state.sock: a peer silent for 5 s is closed
CONTROL_MAX_CONNECTIONS = 64
STATE_MAX_REQUESTS = 64        # sequential requests per state.sock connection
BACKLOG = 64
REPLAY_WINDOW = 4096

# SWEEP_PASS peer binding (3.2(3), 3.8)
SO_PEERPIDFD = 77
SWEEP_CGROUP_LINE = "0::/system.slice/jarvis-reconciliation-sweep.service"
SWEEP_MIN_INTERVAL = 150.0
SWEEP_ROLE = "reconciliation_sweep"

# Read-side budgeting for AUDIT_READ_BY_CORRELATION (r2.1, F-4)
READ_PAYLOAD_BUDGET = 32768    # bytes of stored payload_json text
READ_REASON_BUDGET = 4096      # characters of stored reason

# Server-side actor prefixes (R-10, CQ-6, CQ-12)
ACTOR_PREFIX = "jarvis-peer:"
OVERSIZE_ACTOR_PREFIX = "jarvis-peer-oversize:"

# ------------------------------------------------------------- error codes
ERR_MALFORMED = "ERR_MALFORMED"
ERR_UNKNOWN_VERB = "ERR_UNKNOWN_VERB"
ERR_WRONG_SOCKET = "ERR_WRONG_SOCKET"
ERR_REPLAY = "ERR_REPLAY"
ERR_RATE = "ERR_RATE"
ERR_PEER = "ERR_PEER"
ERR_TOO_LARGE = "ERR_TOO_LARGE"
ERR_REPLY_TOO_LARGE = "ERR_REPLY_TOO_LARGE"
ERR_AUTONOMY_RAISE = "ERR_AUTONOMY_RAISE"
ERR_SWEEP_PEER = "ERR_SWEEP_PEER"
ERR_SWEEP_RATE = "ERR_SWEEP_RATE"
ERR_INTERNAL = "ERR_INTERNAL"
ERROR_CODES = frozenset({
    ERR_MALFORMED, ERR_UNKNOWN_VERB, ERR_WRONG_SOCKET, ERR_REPLAY, ERR_RATE, ERR_PEER,
    ERR_TOO_LARGE, ERR_REPLY_TOO_LARGE, ERR_AUTONOMY_RAISE, ERR_SWEEP_PEER, ERR_SWEEP_RATE,
    ERR_INTERNAL,
})

# SWEEP_PASS "refused" result codes (3.8)
SWEEP_HALTED = "HALTED"
SWEEP_HALTED_DURING_PASS = "HALTED_DURING_PASS"
SWEEP_AUDIT = "AUDIT"
SWEEP_AUTONOMY = "AUTONOMY"


# -------------------------------------------------------------- exceptions
class StateWriterError(RuntimeError):
    """Base of every state-writer protocol failure; ``code`` names it."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


class StateWriterUnavailable(StateWriterError):
    """A read could not be answered (timeout, EOF, malformed reply, ...):
    callers fail closed."""


class StateWriterUncertain(StateWriterError):
    """A write may or may not have been applied; never retried automatically."""


class StateWriterRefused(StateWriterError):
    """The request was refused with no effect (pre-dispatch or by the writer)."""


class StateWriterUnauthenticated(StateWriterError):
    """Peer credentials were missing, duplicated, malformed or mismatched."""


class ProtocolError(StateWriterError):
    """A protocol-level refusal: ``code`` is the reply error code."""


# --------------------------------------------------------------- field kinds
_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_CODE_ID = re.compile(r"[0-9A-Za-z_:.\-]+")
_APPROVAL_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
AUTONOMY_LEVEL_NAMES = ("OBSERVE", "PROPOSE", "APPROVE_TO_ACT", "ACT_AND_REPORT")
AUDIT_PHASES = ("INTENT", "AUTHORIZATION", "APPROVAL", "OUTCOME")


def _lone_surrogate(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def _str(value, field, cap, *, nul=False, pattern=None, nullable=False):
    if value is None and nullable:
        return
    if type(value) is not str:
        raise ProtocolError(ERR_MALFORMED, f"{field} must be a string")
    if _lone_surrogate(value):
        raise ProtocolError(ERR_MALFORMED, f"{field} holds a lone surrogate")
    if not nul and "\x00" in value:
        raise ProtocolError(ERR_MALFORMED, f"{field} holds NUL")
    if len(value) > cap:
        raise ProtocolError(ERR_TOO_LARGE, field)
    if pattern is not None and not pattern.fullmatch(value):
        raise ProtocolError(ERR_MALFORMED, f"{field} has an invalid form")


def value_bytes(value) -> bytes:
    """The canonical encoding of a ``payload``/``result`` value: compact,
    ASCII (ensure_ascii), key order as given, no trailing newline. This is
    THE measure for the 131072-byte cap and for CQ-12's byte count and
    SHA-256 (the client measures the normalized value with this function)."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def _depth(value) -> int:
    if isinstance(value, dict):
        return 1 + max((_depth(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(v) for v in value), default=0)
    return 0


def _json_value(value, field):
    """Any JSON value whose canonical encoding is <= VALUE_CAP bytes, depth <= 32,
    no lone surrogate in any key or string."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if _lone_surrogate(item):
                raise ProtocolError(ERR_MALFORMED, f"{field} holds a lone surrogate")
        elif isinstance(item, dict):
            for key, sub in item.items():
                if _lone_surrogate(key):
                    raise ProtocolError(ERR_MALFORMED, f"{field} holds a lone surrogate")
                stack.append(sub)
        elif isinstance(item, list):
            stack.extend(item)
    if _depth(value) > PAYLOAD_DEPTH_MAX:
        raise ProtocolError(ERR_MALFORMED, f"{field} nesting too deep")
    try:
        size = len(value_bytes(value))
    except (TypeError, ValueError) as exc:
        raise ProtocolError(ERR_MALFORMED, f"{field} is not JSON") from exc
    if size > VALUE_CAP:
        raise ProtocolError(ERR_TOO_LARGE, field)


def _bool(value, field):
    if type(value) is not bool:
        raise ProtocolError(ERR_MALFORMED, f"{field} must be a boolean")


def _int_range(value, field, lo, hi, *, nullable=False):
    if value is None and nullable:
        return
    if type(value) is not int or not lo <= value <= hi:
        raise ProtocolError(ERR_MALFORMED, f"{field} out of range")


def _oversize_bytes(value, field):
    if type(value) is not int or value <= VALUE_CAP:
        raise ProtocolError(ERR_MALFORMED, f"{field} must be an int > {VALUE_CAP}")


# Field validators by name. Caps (r2, B-2) with the per-verb overrides of the
# 3.4 verb table (TRIP reason <= 500 and by <= 100; AUTONOMY_LOWER by <= 100).
def _f_correlation_id(v, f="correlation_id"):
    _str(v, f, 128, pattern=_CODE_ID)


def _f_lease_token(v, f="lease_token"):
    _str(v, f, 128, pattern=_CODE_ID, nullable=True)


FIELD_CHECKS = MappingProxyType({
    # Fixed-length hex fields: a wrong length is a form error (ERR_MALFORMED).
    "nonce": lambda v: _str(v, "nonce", 256, pattern=_HEX32),
    "correlation_id": _f_correlation_id,
    "lease_token": _f_lease_token,
    "mission_id": lambda v: _str(v, "mission_id", 1024),
    "step_id": lambda v: _str(v, "step_id", 1024),
    "key": lambda v: _str(v, "key", 2100),
    "actor": lambda v: _str(v, "actor", 256),
    "by": lambda v: _str(v, "by", 256),
    "tool": lambda v: _str(v, "tool", 1024),
    "decision": lambda v: _str(v, "decision", 64),
    "reason": lambda v: _str(v, "reason", TEXT_CAP, nul=True),
    "error": lambda v: _str(v, "error", TEXT_CAP, nul=True, nullable=True),
    "risk_tier": lambda v: _int_range(v, "risk_tier", 0, 3, nullable=True),
    "payload": lambda v: _json_value(v, "payload"),
    "result": lambda v: _json_value(v, "result"),
    "phase": lambda v: _str(v, "phase", 32, pattern=re.compile("|".join(AUDIT_PHASES))),
    "limit": lambda v: _int_range(v, "limit", 1, 200),
    "level": lambda v: _str(v, "level", 32, pattern=re.compile("|".join(AUTONOMY_LEVEL_NAMES))),
    "side_effect_free": lambda v: _bool(v, "side_effect_free"),
    "has_verifier": lambda v: _bool(v, "has_verifier"),
    "bytes": lambda v: _oversize_bytes(v, "bytes"),
    "sha256": lambda v: _str(v, "sha256", 256, pattern=_HEX64),
    "result_fingerprint": lambda v: _str(v, "result_fingerprint", 256, pattern=_HEX32),
    "report_sha256": lambda v: _str(v, "report_sha256", 256, pattern=_HEX64),
    # JV-GOV-1800 (fix1215 C2): structured APPROVAL payload. approval_id uses the
    # runner's decision-id class (core.mission_runner._DECISION_ID_RE).
    "approval_binding": lambda v: _str(v, "approval_binding", 256, pattern=_HEX64,
                                       nullable=True),
    "approval_id": lambda v: _str(v, "approval_id", 64, pattern=_APPROVAL_ID,
                                  nullable=True),
})


def _ids(value):
    if type(value) is not list or len(value) != 1:
        raise ProtocolError(ERR_MALFORMED, "ids must hold exactly one correlation id")
    _f_correlation_id(value[0], "ids[0]")


def _role(value):
    if type(value) is not str or value != SWEEP_ROLE:
        raise ProtocolError(ERR_MALFORMED, "role must be the literal sweep role")


def _preflight_go(value):
    if value is not True:
        raise ProtocolError(ERR_MALFORMED, "preflight_go must be true")


SPECIAL_CHECKS = MappingProxyType({"ids": _ids, "role": _role, "preflight_go": _preflight_go})
# TRIP text (Council COUNCIL-b6r1-trip-sweeprole-r1 Q1 AMEND, 3.4a): after the
# frame, peer, socket, request id, replay, exact ordered keys and string types
# are validated, TRIP's reason/by are NORMALIZED, never refused: an admitted
# TRIP always reaches KillSwitch.trip. Every other verb keeps refuse-on-invalid.
TRIP_REASON_LIMIT = 500
TRIP_BY_LIMIT = 100


def _trip_string(value, field):
    if type(value) is not str:
        raise ProtocolError(ERR_MALFORMED, f"{field} must be a string")


def normalize_trip_text(value: str, limit: int, *, keep_nul: bool) -> str:
    """Valid surrogate pairs -> their scalar; each unpaired surrogate -> U+FFFD;
    NUL -> U+FFFD unless keep_nul (reason keeps NUL, by replaces it); then, if
    longer than ``limit``, keep the first ``limit - len(suffix)`` characters
    and append the suffix (the limit includes the suffix). Applied only to the
    two TRIP field values, never to repair a wire frame."""
    out, i, n = [], 0, len(value)
    while i < n:
        ch = value[i]
        code = ord(ch)
        if 0xD800 <= code <= 0xDBFF and i + 1 < n and 0xDC00 <= ord(value[i + 1]) <= 0xDFFF:
            out.append(chr(0x10000 + ((code - 0xD800) << 10) + (ord(value[i + 1]) - 0xDC00)))
            i += 2
            continue
        if 0xD800 <= code <= 0xDFFF or (ch == "\x00" and not keep_nul):
            out.append("�")
        else:
            out.append(ch)
        i += 1
    text = "".join(out)
    if len(text) > limit:
        text = text[:limit - len(TRUNCATION_SUFFIX)] + TRUNCATION_SUFFIX
    return text


def normalize_trip_args(args: dict) -> dict:
    """The exact normalized TRIP values (client before encoding, writer after
    admission)."""
    return {"reason": normalize_trip_text(args["reason"], TRIP_REASON_LIMIT, keep_nul=True),
            "by": normalize_trip_text(args["by"], TRIP_BY_LIMIT, keep_nul=False)}


VERB_OVERRIDES = MappingProxyType({
    ("TRIP", "reason"): lambda v: _trip_string(v, "reason"),
    ("TRIP", "by"): lambda v: _trip_string(v, "by"),
    ("AUTONOMY_LOWER", "by"): lambda v: _str(v, "by", 100),
})


# ------------------------------------------------------------ the verb table
# name -> (sockets, args key order). AUDIT_RECORD's key order depends on its
# phase (AUDIT_RECORD_PHASES). Exactly 17 verbs (r2.1).
_BOTH = frozenset({CONTROL, STATE})
VERBS = MappingProxyType({
    "PING": (_BOTH, ()),
    "SAFETY_STATUS": (frozenset({CONTROL}), ("nonce",)),
    "TRIP": (frozenset({CONTROL}), ("reason", "by")),
    "AUDIT_RECORD": (frozenset({STATE}), None),
    "AUDIT_VERIFY": (frozenset({STATE}), ()),
    "AUDIT_READ_RECENT": (frozenset({STATE}), ("limit",)),
    "AUDIT_RECORD_OUTCOME_OVERSIZE": (frozenset({STATE}),
                                      ("correlation_id", "bytes", "sha256", "error", "actor")),
    "AUDIT_READ_BY_CORRELATION": (frozenset({STATE}), ("ids",)),
    "AUTONOMY_CURRENT": (frozenset({STATE}), ()),
    "AUTONOMY_LOWER": (frozenset({STATE}), ("level", "by")),
    "LEDGER_LOOKUP": (frozenset({STATE}), ("mission_id", "step_id", "payload")),
    "LEDGER_RESUME_ACTION": (frozenset({STATE}), ("mission_id", "step_id", "payload",
                                                  "side_effect_free", "has_verifier")),
    "LEDGER_CLAIM": (frozenset({STATE}), ("mission_id", "step_id", "payload",
                                          "side_effect_free", "has_verifier", "correlation_id")),
    "LEDGER_COMPLETE": (frozenset({STATE}), ("key", "result", "lease_token")),
    "LEDGER_COMPLETE_OVERSIZE": (frozenset({STATE}), ("key", "result_fingerprint", "bytes",
                                                      "lease_token")),
    "LEDGER_FAIL": (frozenset({STATE}), ("key", "lease_token")),
    "SWEEP_PASS": (frozenset({STATE}), ("role", "preflight_go", "report_sha256")),
})
AUDIT_RECORD_PHASES = MappingProxyType({
    "INTENT": ("phase", "correlation_id", "actor", "tool", "payload"),
    "AUTHORIZATION": ("phase", "correlation_id", "decision", "reason", "risk_tier", "actor"),
    "APPROVAL": ("phase", "correlation_id", "decision", "reason", "actor", "approval_binding",
                 "approval_id"),
    "OUTCOME": ("phase", "correlation_id", "result", "error", "actor"),
})
WRITE_VERBS = frozenset({
    "TRIP", "AUDIT_RECORD", "AUDIT_RECORD_OUTCOME_OVERSIZE", "AUTONOMY_LOWER", "LEDGER_CLAIM",
    "LEDGER_COMPLETE", "LEDGER_COMPLETE_OVERSIZE", "LEDGER_FAIL", "SWEEP_PASS",
})
# Never rate-limited (3.5).
UNLIMITED_VERBS = frozenset({"TRIP", "SAFETY_STATUS"})
# Additionally limited to 20/s (3.5): every verb that appends an audit row.
AUDIT_APPEND_VERBS = frozenset({"AUDIT_RECORD", "AUDIT_RECORD_OUTCOME_OVERSIZE"})


def args_order(verb: str, args) -> tuple:
    """Exact args key order for this verb (AUDIT_RECORD: by its phase)."""
    if verb not in VERBS:
        raise ProtocolError(ERR_UNKNOWN_VERB, "unknown verb")
    order = VERBS[verb][1]
    if order is None:
        phase = args.get("phase") if type(args) is dict else None
        if type(phase) is not str or phase not in AUDIT_RECORD_PHASES:
            raise ProtocolError(ERR_MALFORMED, "AUDIT_RECORD phase")
        order = AUDIT_RECORD_PHASES[phase]
    return order


def validate_args(verb: str, args) -> None:
    """Exact keys in the exact order, every field checked; raises ProtocolError."""
    if type(args) is not dict:
        raise ProtocolError(ERR_MALFORMED, "args must be an object")
    order = args_order(verb, args)
    if tuple(args) != order:
        raise ProtocolError(ERR_MALFORMED, "args keys are not exactly the verb schema")
    for key in order:
        check = (VERB_OVERRIDES.get((verb, key)) or SPECIAL_CHECKS.get(key)
                 or FIELD_CHECKS.get(key))
        if check is None:  # pragma: no cover - table integrity
            raise ProtocolError(ERR_MALFORMED, f"no validator for {key}")
        check(args[key])


# ----------------------------------------------------------- encode / decode
def _reject_constant(name):
    raise ValueError(f"non-finite number {name}")


def _strict_loads(raw: bytes):
    if type(raw) is not bytes:
        raise ProtocolError(ERR_MALFORMED, "message must be bytes")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ProtocolError(ERR_MALFORMED, "non-ASCII wire bytes") from exc
    try:
        value = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError(ERR_MALFORMED, "not JSON") from exc
    try:
        again = canonical(value)
    except (TypeError, ValueError, RecursionError) as exc:  # pragma: no cover - defensive
        raise ProtocolError(ERR_MALFORMED, "not canonical") from exc
    if again != raw:
        raise ProtocolError(ERR_MALFORMED, "non-canonical bytes")
    return value


def _envelope_depth(value, leaves) -> int:
    """Depth of the envelope with payload/result subtrees counted as leaves."""
    if isinstance(value, dict):
        return 1 + max((0 if k in leaves else _envelope_depth(v, leaves)
                        for k, v in value.items()), default=0)
    if isinstance(value, list):
        return 1 + max((_envelope_depth(v, leaves) for v in value), default=0)
    return 0


def new_request_id() -> str:
    import secrets
    return secrets.token_hex(16)


def encode_request(verb: str, args: dict, request_id: str | None = None) -> bytes:
    """Client side: order args per the verb table, validate, and encode.
    Raises ProtocolError (ERR_TOO_LARGE / ERR_MALFORMED / ERR_UNKNOWN_VERB)."""
    if verb not in VERBS:
        raise ProtocolError(ERR_UNKNOWN_VERB, "unknown verb")
    if type(args) is not dict:
        raise ProtocolError(ERR_MALFORMED, "args must be an object")
    order = args_order(verb, args)
    if set(args) != set(order):
        raise ProtocolError(ERR_MALFORMED, "args keys are not exactly the verb schema")
    ordered = {key: args[key] for key in order}
    validate_args(verb, ordered)
    request_id = new_request_id() if request_id is None else request_id
    if type(request_id) is not str or not _HEX32.fullmatch(request_id):
        raise ProtocolError(ERR_MALFORMED, "request id")
    raw = canonical({"v": PROTOCOL_VERSION, "id": request_id, "verb": verb, "args": ordered})
    if len(raw) > REQUEST_CAP:
        raise ProtocolError(ERR_TOO_LARGE, "request")
    return raw


def peek_request_id(raw):
    """Best-effort id for the reply to a refused request (None if unknown)."""
    try:
        value = json.loads(raw.decode("ascii"), parse_constant=_reject_constant)
    except Exception:  # noqa: BLE001 - malformed by definition
        return None
    if type(value) is dict and type(value.get("id")) is str and _HEX32.fullmatch(value["id"]):
        return value["id"]
    return None


def decode_request(raw: bytes):
    """Writer side: strict decode. Returns (request_id, verb, args) or raises
    ProtocolError with ERR_TOO_LARGE / ERR_MALFORMED / ERR_UNKNOWN_VERB."""
    if type(raw) is bytes and len(raw) > REQUEST_CAP:
        raise ProtocolError(ERR_TOO_LARGE, "request")
    value = _strict_loads(raw)
    if type(value) is not dict or list(value) != ["v", "id", "verb", "args"]:
        raise ProtocolError(ERR_MALFORMED, "envelope keys")
    if type(value["v"]) is not int or value["v"] != PROTOCOL_VERSION:
        raise ProtocolError(ERR_MALFORMED, "protocol version")
    if type(value["id"]) is not str or not _HEX32.fullmatch(value["id"]):
        raise ProtocolError(ERR_MALFORMED, "request id")
    if _envelope_depth(value, ("payload", "result")) > ENVELOPE_DEPTH_MAX:
        raise ProtocolError(ERR_MALFORMED, "envelope nesting too deep")
    verb = value["verb"]
    if type(verb) is not str:
        raise ProtocolError(ERR_MALFORMED, "verb")
    if verb not in VERBS:
        raise ProtocolError(ERR_UNKNOWN_VERB, "unknown verb")
    if type(value["args"]) is not dict:
        raise ProtocolError(ERR_MALFORMED, "args must be an object")
    return value["id"], verb, value["args"]


def encode_reply(request_id, ok: bool, result=None, error: str | None = None) -> bytes:
    """Writer side. A reply over REPLY_CAP becomes ERR_REPLY_TOO_LARGE."""
    if request_id is not None and (type(request_id) is not str or not _HEX32.fullmatch(request_id)):
        request_id = None
    raw = canonical({"v": PROTOCOL_VERSION, "id": request_id, "ok": bool(ok),
                     "result": result, "error": error})
    if len(raw) > REPLY_CAP:
        raw = canonical({"v": PROTOCOL_VERSION, "id": request_id, "ok": False,
                         "result": None, "error": ERR_REPLY_TOO_LARGE})
    return raw


def decode_reply(raw: bytes, expected_id: str):
    """Client side: strict decode and id correlation. Returns (ok, result, error).
    Any defect raises ProtocolError(ERR_MALFORMED) (callers map it to
    unavailable/uncertain per 3.9)."""
    if type(raw) is bytes and len(raw) > REPLY_CAP:
        raise ProtocolError(ERR_MALFORMED, "reply too large")
    value = _strict_loads(raw)
    if type(value) is not dict or list(value) != ["v", "id", "ok", "result", "error"]:
        raise ProtocolError(ERR_MALFORMED, "reply keys")
    if type(value["v"]) is not int or value["v"] != PROTOCOL_VERSION:
        raise ProtocolError(ERR_MALFORMED, "reply version")
    if value["id"] != expected_id:
        raise ProtocolError(ERR_MALFORMED, "reply id does not echo the request")
    if type(value["ok"]) is not bool:
        raise ProtocolError(ERR_MALFORMED, "reply ok")
    if value["ok"]:
        if value["error"] is not None:
            raise ProtocolError(ERR_MALFORMED, "ok reply with an error")
    elif type(value["error"]) is not str or value["error"] not in ERROR_CODES:
        raise ProtocolError(ERR_MALFORMED, "refusal without a known code")
    return value["ok"], value["result"], value["error"]


# -------------------------------------------------- exception mapping (3.4b)
_REFUSED_CODES = frozenset({
    ERR_TOO_LARGE, ERR_UNKNOWN_VERB, ERR_MALFORMED, ERR_WRONG_SOCKET, ERR_REPLAY, ERR_RATE,
    ERR_SWEEP_PEER, ERR_SWEEP_RATE,
})


def exception_for(code: str, verb: str) -> StateWriterError:
    """The client exception for a refusal code (3.4b). ERR_AUTONOMY_RAISE is
    mapped by the client to core.autonomy.AutonomyViolation."""
    if code in _REFUSED_CODES:
        return StateWriterRefused(code, verb)
    if code == ERR_PEER:
        return StateWriterUnauthenticated(code, verb)
    if code == ERR_AUTONOMY_RAISE:
        return StateWriterRefused(code, verb)
    if verb in WRITE_VERBS:
        return StateWriterUncertain(code, verb)
    return StateWriterUnavailable(code, verb)


# ----------------------------------------------------- credentials / recvmsg
UCRED = struct.Struct("3i")   # struct ucred {pid_t pid; uid_t uid; gid_t gid;}
SCM_CREDENTIALS = getattr(socket, "SCM_CREDENTIALS", 2)
SO_PASSCRED = getattr(socket, "SO_PASSCRED", 16)
SO_PEERCRED = getattr(socket, "SO_PEERCRED", 17)
MSG_TRUNC = getattr(socket, "MSG_TRUNC", 0x20)
MSG_CTRUNC = getattr(socket, "MSG_CTRUNC", 0x08)
_CMSG_SPACE = getattr(socket, "CMSG_SPACE", lambda size: 64)  # Linux only; tests inject sockets


def pack_ucred(pid: int, uid: int, gid: int) -> bytes:
    return UCRED.pack(pid, uid, gid)


def parse_credentials(ancdata):
    """Exactly one complete SOL_SOCKET/SCM_CREDENTIALS record of struct ucred
    size; returns (pid, uid, gid). Zero, two or more, short, long or foreign
    control messages raise ProtocolError(ERR_PEER)."""
    records = []
    for level, kind, data in ancdata:
        if level != socket.SOL_SOCKET or kind != SCM_CREDENTIALS:
            raise ProtocolError(ERR_PEER, "unexpected control message")
        records.append(data)
    if len(records) != 1:
        raise ProtocolError(ERR_PEER, f"{len(records)} credential records")
    if len(records[0]) != UCRED.size:
        raise ProtocolError(ERR_PEER, "malformed credential record")
    return UCRED.unpack(records[0])


def recv_message(sock, cap: int):
    """One SEQPACKET record with its credentials: (data, ancdata).
    Refuses len > cap, MSG_TRUNC, MSG_CTRUNC (ProtocolError ERR_TOO_LARGE /
    ERR_PEER); an empty record is EOF (EOFError)."""
    data, ancdata, flags, _ = sock.recvmsg(cap + 1, _CMSG_SPACE(UCRED.size))
    if flags & MSG_CTRUNC:
        raise ProtocolError(ERR_PEER, "control data truncated")
    if (flags & MSG_TRUNC) or len(data) > cap:
        raise ProtocolError(ERR_TOO_LARGE, "message truncated or over the cap")
    if not data:
        raise EOFError("peer closed")
    return data, ancdata


def send_message(sock, data: bytes) -> None:
    sent = sock.sendmsg([data])
    if sent != len(data):
        raise OSError("short SEQPACKET send")


def ensure_buffers(sock, minimum: int = SOCKET_BUFFER_MIN) -> None:
    """Set SO_SNDBUF/SO_RCVBUF >= 2 x cap and verify with getsockopt."""
    for option in (socket.SO_SNDBUF, socket.SO_RCVBUF):
        sock.setsockopt(socket.SOL_SOCKET, option, minimum)
        if sock.getsockopt(socket.SOL_SOCKET, option) < minimum:
            raise OSError(f"socket buffer below {minimum} bytes")


def peer_credentials(sock):
    """SO_PEERCRED of a connected AF_UNIX socket: (pid, uid, gid)."""
    raw = sock.getsockopt(socket.SOL_SOCKET, SO_PEERCRED, UCRED.size)
    return UCRED.unpack(raw)


def truncate_text(text: str, frame_budget=None) -> str:
    """CQ-12 / F-10 truncation for OUTCOME ``error`` and AUTHORIZATION/APPROVAL
    ``reason``: over 16384 characters keep at most 16368 and add the visible
    suffix. ``frame_budget(candidate) -> bool`` (optional) lets the client
    shorten the kept prefix further until the encoded frame fits."""
    if type(text) is not str:
        return text
    if len(text) <= TEXT_CAP and (frame_budget is None or frame_budget(text)):
        return text
    keep = min(len(text), TRUNCATION_KEEP)
    while True:
        candidate = text[:keep] + TRUNCATION_SUFFIX
        if _lone_surrogate(candidate):  # never split inside a surrogate pair
            keep -= 1
            continue
        if frame_budget is None or frame_budget(candidate) or keep == 0:
            return candidate
        keep = max(0, keep - max(1, keep // 8))
