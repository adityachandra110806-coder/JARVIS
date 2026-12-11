"""F-093 R1 / K-2 (CONTRACT-B6-R1 1.4, 3.6, 3.7; WP-C): the safety status of a
``jarvis`` process in R1 mode.

``SafetyReader`` replaces ``core.safety.KillSwitch`` in every ``jarvis``
process in R1 mode. It reads the protected safety store only through the
state writer's authenticated, non-admissive ``SAFETY_STATUS`` and checks the
protected HALT locally, last.

Normative (r2, review S-9, Council CQ-1): SafetyReader does not subclass
KillSwitch and never calls ``SafetyBinding.store()``, ``pin_directory`` on the
store path, ``safety._read_db``, ``SafetyBinding.read_witness``,
``SafetyBinding.db_inventory``, or ``KillSwitch.status``,
``KillSwitch.binding_report``, ``KillSwitch.trip``,
``KillSwitch.enforcement_report``. Its only filesystem access to the store is
``os.stat`` and ``binding.writable`` of the registered names (search
permission only on the 01771 store directory).

Every failure fails closed: an unreachable, unauthenticated, stale or
mismatched writer is a ``fail_closed`` halt source, and any halt source sets
the shared process latch (``core.safety.process_latch``), which is never
cleared.
"""

from __future__ import annotations

import os
import secrets
import stat
import threading
import time
from typing import List, Optional
from uuid import uuid4

from core import safety
from core import safety_binding as binding
from core import state_protocol as sp
from core.safety import (
    DEFAULT_HALT_FILE,
    TRIPPED,
    HaltSource,
    SafetyStatus,
    SinkResult,
    SystemHalted,
    TripPersistenceError,
    TripResult,
)
from core.state_client import (
    MALFORMED,
    PEER,
    R1StateMissing,
    R1Undetermined,
    StateClient,
    normalize_trip_text,
    r1_required,
)
from core.state_protocol import (
    StateWriterError,
    StateWriterRefused,
    StateWriterUnauthenticated,
    StateWriterUnavailable,
)

#: 3.6 codes for "state writer unavailable: <CODE>"
UNAVAILABLE_CODES = frozenset({"CONNECT", "TIMEOUT", "EOF", "PEER", "NONCE", "STALE", "DIGEST",
                               "INSTALLATION", "PROTOCOL", "MALFORMED", "SOCKET_PATH"})
STATUS_KEYS = ["nonce", "protocol", "installation_id", "manifest_sha256", "binding_verified",
               "binding_detail", "restart_block", "db", "witness", "writer_latched",
               "writer_latch_reason", "writer_pid", "boot_id"]


class _Unavailable(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _text(value):
    return value if type(value) is str else repr(value)


def _parse_status(result, nonce, current):
    """Validate one SAFETY_STATUS result (3.6 key order and types) and match it
    to this reader's own binding; raises _Unavailable(<CODE>)."""
    if type(result) is not dict or list(result) != STATUS_KEYS:
        raise _Unavailable(MALFORMED)
    if result["nonce"] != nonce:
        raise _Unavailable("NONCE")
    if type(result["protocol"]) is not int or result["protocol"] != 2:
        raise _Unavailable("PROTOCOL")
    if result["installation_id"] != current.installation_id:
        raise _Unavailable("INSTALLATION")
    if result["manifest_sha256"] != current.digest:
        raise _Unavailable("DIGEST")
    if (type(result["binding_verified"]) is not bool
            or type(result["writer_latched"]) is not bool
            or not (result["binding_detail"] is None or type(result["binding_detail"]) is str)
            or not (result["writer_latch_reason"] is None
                    or type(result["writer_latch_reason"]) is str)
            or result["restart_block"] not in ("PRESENT", "ABSENT", "UNKNOWN")):
        raise _Unavailable(MALFORMED)
    for key, fields in (("db", ("epoch", "phase", "switch")), ("witness", ("epoch", "state"))):
        value = result[key]
        if type(value) is not dict or type(value.get("ok")) is not bool:
            raise _Unavailable(MALFORMED)
        if value["ok"]:
            if list(value) != ["ok", *fields] or type(value["epoch"]) is not int:
                raise _Unavailable(MALFORMED)
            # REVIEW-C1 F-6: closed value sets, not only "== TRIPPED"
            flag = value["switch"] if key == "db" else value["state"]
            if flag not in (safety.ARMED, TRIPPED):
                raise _Unavailable(MALFORMED)
            if key == "db" and type(value["phase"]) is not str:
                raise _Unavailable(MALFORMED)
        elif list(value) != ["ok", "error"] or type(value["error"]) is not str:
            raise _Unavailable(MALFORMED)
    return result


class SafetyReader:
    """K-2 safety status for a ``jarvis`` process (R1 mode)."""

    def __init__(self, client: Optional[StateClient], db_path=None, halt_file=None, *,
                 _defer_status: bool = False, unavailable: Optional[str] = None,
                 clock=time.monotonic):
        self.client = client
        self._db_override = db_path
        self._halt_override = halt_file
        self.db_path = db_path
        self.halt_file = halt_file or DEFAULT_HALT_FILE
        self.bound_paths = None
        self._binding_error = None
        self._unavailable = unavailable if client is not None else (unavailable or "CONNECT")
        self._clock = clock
        self._lock = threading.RLock()
        try:
            self.bound_paths = binding.load_binding()
            self.db_path = str(self.bound_paths.db)
            self.halt_file = str(self.bound_paths.halt)
            self._check_overrides(self.bound_paths)
        except Exception as exc:  # noqa: BLE001
            self._binding_error = str(exc)
            self._latch(f"safety binding unavailable: {exc}")
        if not _defer_status:
            self.status()

    # ------------------------------------------------------------- binding
    def _check_overrides(self, current):
        for name, supplied, path in (("JARVIS_SAFETY_DB", self._db_override, current.db),
                                     ("JARVIS_HALT_FILE", self._halt_override, current.halt)):
            if supplied is not None and os.fspath(supplied) != str(path):
                raise binding.BindingError(f"{name} differs from the fixed manifest")

    def _local_binding(self):
        """1.4 step 2: load_binding(), protocol 2, overrides, require_reader()."""
        if self._binding_error is not None or self.bound_paths is None:
            raise binding.BindingError(self._binding_error or "fixed anchor unavailable")
        current = binding.load_binding()
        self._check_overrides(current)
        if current != self.bound_paths:
            raise binding.BindingError("fixed manifest changed in this process")
        if type(current.protocol) is not int or current.protocol != 2:
            raise binding.BindingError("R1 reader requires safety manifest protocol 2")
        current.require_reader()
        return current

    def _latch(self, reason):
        safety.process_latch(reason)

    # ------------------------------------------------------------ writer
    def _fetch_status(self, current):
        """1.4 step 3: SAFETY_STATUS with a fresh nonce; accepted only if
        authenticated, echoed, within 2.0 s and matching this binding."""
        if self._unavailable is not None:
            raise _Unavailable(self._unavailable)
        nonce = secrets.token_hex(16)
        start = self._clock()
        try:
            result = self.client.call("SAFETY_STATUS", {"nonce": nonce},
                                      timeout=sp.STATUS_FRESHNESS)
        except StateWriterUnauthenticated:
            raise _Unavailable(PEER) from None
        except StateWriterError as exc:
            raise _Unavailable(exc.code if exc.code in UNAVAILABLE_CODES else MALFORMED) from None
        except Exception:  # noqa: BLE001 - any client defect fails closed
            raise _Unavailable(MALFORMED) from None
        if self._clock() - start > sp.STATUS_FRESHNESS:
            raise _Unavailable("STALE")
        return _parse_status(result, nonce, current)

    @staticmethod
    def _compose(reply, add):
        """3.6 composition, exact detail strings."""
        if not reply["binding_verified"]:
            add(HaltSource.FAIL_CLOSED,
                f"safety binding unavailable: writer: {reply['binding_detail']}")
        db, witness = reply["db"], reply["witness"]
        if not db["ok"]:
            add(HaltSource.FAIL_CLOSED, f"safety DB unavailable: {db['error']}")
        else:
            if db["switch"] == TRIPPED:
                add(HaltSource.DATABASE, "safety_state.KILL_SWITCH = TRIPPED")
            if db["phase"] != "ACTIVE":
                add(HaltSource.FAIL_CLOSED, "safety enrollment is pending")
        if not witness["ok"]:
            add(HaltSource.FAIL_CLOSED, f"safety witness unavailable: {witness['error']}")
        elif witness["state"] == TRIPPED:
            add(HaltSource.WITNESS, "safety witness is TRIPPED")
        if db["ok"] and witness["ok"] and db["epoch"] != witness["epoch"]:
            add(HaltSource.FAIL_CLOSED, "DB and witness epochs differ")
        if reply["writer_latched"]:
            add(HaltSource.FAIL_CLOSED, f"state writer latched: {reply['writer_latch_reason']}")

    # ------------------------------------------------------------ status
    def status(self) -> SafetyStatus:
        with self._lock:
            sources: List[HaltSource] = []
            details: List[str] = []

            def add(source, detail):
                if source not in sources:
                    sources.append(source)
                details.append(detail)

            latch = safety.process_latch_reason()
            if latch is not None:
                add(HaltSource.PROCESS_LATCH, latch)
            current = None
            try:
                current = self._local_binding()
            except Exception as exc:  # noqa: BLE001
                add(HaltSource.FAIL_CLOSED, f"safety binding unavailable: {exc}")
            else:
                try:
                    self._compose(self._fetch_status(current), add)
                except _Unavailable as exc:
                    add(HaltSource.FAIL_CLOSED, f"state writer unavailable: {exc.code}")
            # HALT checked locally, last (1.4 step 5), then the binding re-check.
            try:
                with binding.pin_directory(binding.ANCHOR) as directory:
                    if binding.verified_flag(directory, binding.HALT):
                        add(HaltSource.HALT_FILE,
                            f"halt file present: {binding.ANCHOR / binding.HALT}")
                if current is not None:
                    self._local_binding()
            except Exception as exc:  # noqa: BLE001
                add(HaltSource.FAIL_CLOSED, f"cannot verify protected HALT: {exc}")
            if sources:
                self._latch("; ".join(details))
                return SafetyStatus(True, sources, "; ".join(details))
            return SafetyStatus(False, [], "armed")

    def assert_running(self, context: str = "") -> None:
        st = self.status()
        if st.halted:
            where = f" [{context}]" if context else ""
            raise SystemHalted(f"JARVIS is halted{where}: {st.detail}")

    def permits_new_work(self) -> bool:
        return self.status().running

    # -------------------------------------------------------------- trip
    @staticmethod
    def _trip_from_wire(value) -> TripResult:
        keys = ["code", "correlation_id", "installation_id", "witness", "database"]
        if type(value) is not dict or list(value) != keys:
            raise ValueError("malformed TRIP result")

        def sink(item):
            if type(item) is not dict or list(item) != ["outcome", "stage", "epoch", "error"]:
                raise ValueError("malformed sink")
            return SinkResult(item["outcome"], item["stage"], item["epoch"], item["error"])

        return TripResult(value["code"], value["correlation_id"], value["installation_id"],
                          sink(value["witness"]), sink(value["database"]))

    def trip(self, reason: str, by: str = "operator") -> TripResult:
        """3.7: (1) latch locally first; (2) bind check + require_reader;
        (3) TRIP on a fresh control connection with the Council Q1-normalized
        reason/by; (4) confirm by a fresh SAFETY_STATUS. The local latch is
        never cleared."""
        self._latch(reason or "trip requested")
        try:
            current = self._local_binding()
        except Exception as exc:  # noqa: BLE001
            failed = SinkResult("FAILED", "binding", None, type(exc).__name__)
            raise TripPersistenceError(TripResult("NO_DURABLE_HALT_CONFIRMED", uuid4().hex, None,
                                                  failed, failed)) from None
        out_reason, out_by = normalize_trip_text(reason or "trip requested", by)
        if self._unavailable is not None or self.client is None:
            failed = SinkResult("FAILED", "writer", None, self._unavailable or "CONNECT")
            raise TripPersistenceError(TripResult("NO_DURABLE_HALT_CONFIRMED", uuid4().hex,
                                                  current.installation_id, failed, failed))
        try:
            reply = self.client.call("TRIP", {"reason": out_reason, "by": out_by})
            result = self._trip_from_wire(reply)
        except (StateWriterRefused, StateWriterUnavailable) as exc:
            # refused with no effect, or never delivered (CONNECT/SOCKET_PATH):
            # FAILED, not uncertain (REVIEW-C1 F-8)
            failed = SinkResult("FAILED", "writer", None, exc.code)
            raise TripPersistenceError(TripResult("NO_DURABLE_HALT_CONFIRMED", uuid4().hex,
                                                  current.installation_id, failed, failed)) from None
        except Exception as exc:  # noqa: BLE001 - lost/uncertain/unauthenticated reply
            code = getattr(exc, "code", type(exc).__name__)
            unsure = SinkResult("UNCERTAIN", "writer", None, str(code))
            raise TripPersistenceError(TripResult("NO_DURABLE_HALT_CONFIRMED", uuid4().hex,
                                                  current.installation_id, unsure, unsure)) from None
        confirmed = False
        try:
            status = self._fetch_status(current)
            db, witness = status["db"], status["witness"]
            confirmed = (result.code == "TRIPPED" and db["ok"] and witness["ok"]
                         and db["switch"] == TRIPPED and witness["state"] == TRIPPED
                         and db["epoch"] == witness["epoch"])
        except Exception:  # noqa: BLE001 - unconfirmed
            confirmed = False
        if confirmed:
            return result

        def unconfirmed(sink):
            if sink.outcome == "CONFIRMED":
                return SinkResult("UNCERTAIN", "confirmation", sink.epoch, "not confirmed by status")
            return sink

        if result.code == "TRIPPED":
            result = TripResult("NO_DURABLE_HALT_CONFIRMED", result.correlation_id,
                                result.installation_id, unconfirmed(result.witness),
                                unconfirmed(result.database))
        raise TripPersistenceError(result)

    # ----------------------------------------------------------- reports
    def binding_report(self) -> dict:
        """verified iff local binding + require_reader and writer
        binding_verified with matching digest; RESTART_BLOCK read locally."""
        try:
            current = self._local_binding()
            with current.anchor() as directory:
                blocked = binding.verified_flag(directory, "RESTART_BLOCK")
            reply = self._fetch_status(current)
            if not reply["binding_verified"]:
                raise binding.BindingError(f"writer: {reply['binding_detail']}")
        except _Unavailable as exc:
            return {"verified": False, "detail": f"state writer unavailable: {exc.code}",
                    "restart_block": "UNKNOWN", "service_enforcement": "UNVERIFIED"}
        except Exception as exc:  # noqa: BLE001
            return {"verified": False, "detail": str(exc), "restart_block": "UNKNOWN",
                    "service_enforcement": "UNVERIFIED"}
        return {"verified": True, "manifest_sha256": current.digest,
                "restart_block": "PRESENT" if blocked else "ABSENT",
                "service_enforcement": "UNVERIFIED"}

    def enforcement_report(self) -> dict:
        """Same keys and verdicts as KillSwitch.enforcement_report, with
        require_reader() (via _local_binding) in place of require_daemon()."""
        enforced = False
        halt_dir_writable = None
        try:
            current = self._local_binding()
            current.halt_present()
            halt_dir_writable = binding.writable(current.halt.parent)
            enforced = not halt_dir_writable
        except Exception:  # noqa: BLE001
            pass
        try:
            halt_path_absolute = os.path.isabs(self.halt_file)
            halt_dir = os.path.dirname(self.halt_file) or os.curdir
        except Exception:  # noqa: BLE001
            halt_path_absolute, halt_dir = False, None
        try:
            halt_dir_exists = stat.S_ISDIR(os.stat(halt_dir).st_mode)
        except Exception:  # noqa: BLE001
            halt_dir_exists = False
        enforced = enforced and halt_path_absolute and halt_dir_exists
        try:
            os.stat(self.db_path)
            db_writable = binding.writable(self.db_path)
        except (OSError, TypeError):
            db_writable = True
        if enforced:
            verdict = "ENFORCED: protected HALT passed local identity and writability checks"
        elif not halt_path_absolute:
            verdict = (
                f"ADVISORY ONLY: halt path not absolute: {self.halt_file}. "
                "The kill switch is not enforced. Configure an absolute halt "
                "path in a root-owned directory before running autonomously."
            )
        elif not halt_dir_exists:
            verdict = (
                "ADVISORY ONLY: halt directory does not exist or is not a "
                f"directory: {halt_dir}. The kill switch is not enforced. "
                "Create the root-owned halt directory before running "
                "autonomously."
            )
        elif halt_dir_writable:
            verdict = (
                "ADVISORY ONLY: this process can modify its own halt file. "
                "The kill switch is not enforced. Move the halt file to a "
                "root-owned directory before running autonomously."
            )
        else:
            verdict = "ADVISORY ONLY: protected HALT enforcement is unverified"
        return {
            "halt_file": self.halt_file,
            "halt_dir_exists": halt_dir_exists,
            "halt_dir_writable_by_this_process": not enforced,
            "safety_db_writable_by_this_process": db_writable,
            "os_enforced": enforced,
            "verdict": verdict,
        }


def switch_for_environment(db_override=None, halt_override=None):
    """The safety switch for a ``jarvis`` process built outside Runtime
    (intake, computer tool): SafetyReader in R1 mode, KillSwitch in legacy
    mode. R1 required without JARVIS_STATE, or an undetermined mode, gives a
    reader that always reports halted (fail closed); it never opens a store."""
    try:
        r1 = r1_required()
    except R1Undetermined:
        return SafetyReader(None, db_override, halt_override, _defer_status=True,
                            unavailable="R1_UNDETERMINED")
    if not r1:
        return safety.KillSwitch(db_path=db_override, halt_file=halt_override,
                                 _defer_status=True)
    if "JARVIS_STATE" not in os.environ:
        return SafetyReader(None, db_override, halt_override, _defer_status=True,
                            unavailable=R1StateMissing.code)
    return SafetyReader(StateClient.from_environment(), db_override, halt_override,
                        _defer_status=True)
