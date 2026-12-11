"""F-115: the single deadline clock for the F-108 parent, launcher and worker.

``sample()`` is the only deadline-clock reader. It returns a boot-bound
integer tick:

* Linux: ``CLOCK_BOOTTIME`` in ns, bound to ``/proc/sys/kernel/random/boot_id``
  and to the time namespace ``/proc/self/ns/time``.
* Windows (development only): ``GetTickCount64`` in ms with the unbound boot
  sentinel. ``release_open`` refuses that sentinel, so Windows admits and
  expires in the parent but never releases.

Any read or format error raises ``ClockUnavailable``; there is no fallback to
any other clock. ``release_open`` is the only release predicate. It keeps the
pre-F-115 civil test (R9) and adds R1-R8 on top, so it is never more open than
the old check.

A TEST-ONLY fake clock (``test-fake-v1``) is honoured only while installed
in-process through ``seam()``. Production adapters never return it, and with
no seam set a fake-clock row is refused.
"""
from __future__ import annotations

import math
import os
import re
import sys
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Iterator

LINUX_ID = "linux-boottime-ns-v1"
NT_ID = "nt-tick64-ms-v1"
FAKE_ID = "test-fake-v1"
NT_BOOT_SENTINEL = "nt-unbound-v1"
NT_TIME_NS = "nt-none"
SUPPORTED = frozenset({LINUX_ID, NT_ID})
TPS = {LINUX_ID: 10**9, NT_ID: 10**3, FAKE_ID: 10**9}
INT64_MAX = 2**63 - 1
# ROUTE_OVERHEAD (30) + dispatcher (< 86400) + CLEANUP_GRACE (5) seconds.
MAX_DURATION_SECONDS = 86435
MAX_DURATION_TICKS = {clock: MAX_DURATION_SECONDS * tps for clock, tps in TPS.items()}

BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
TIME_NS_PATH = "/proc/self/ns/time"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_TIME_NS = re.compile(r"time:\[[0-9]+\]")


class ClockUnavailable(Exception):
    """The deadline clock cannot be read or validated; callers refuse."""


class InvalidDeadline(Exception):
    """A deadline tuple cannot be built or fails validation; admission refuses."""


@dataclass(frozen=True)
class ClockSample:
    clock_id: str
    boot_id: str
    time_ns: str
    tick: int


@dataclass(frozen=True)
class DeadlineTuple:
    clock_id: str
    boot_id: str
    time_ns: str
    start_tick: int
    duration_ticks: int
    deadline_tick: int
    wall_cap: float

    def as_row(self) -> tuple:
        return (self.clock_id, self.boot_id, self.time_ns, self.start_tick,
                self.duration_ticks, self.deadline_tick, self.wall_cap)

    def __iter__(self) -> Iterator[Any]:
        return iter(self.as_row())


class _Latch:
    """Per-process high-water mark: a tick decrease closes release for good."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._high: int | None = None
        self._closed = False

    def observe(self, tick: int) -> bool:
        with self._lock:
            if self._closed:
                return False
            if self._high is not None and tick < self._high:
                self._closed = True
                return False
            self._high = tick if self._high is None else max(self._high, tick)
            return True


_PROCESS_LATCH = _Latch()


class FakeClock:
    """TEST-ONLY deadline clock. Honoured only while installed by ``seam()``.

    ``tick`` and ``wall`` may be a value, a zero-argument callable, or None
    (tick: ``time.monotonic_ns()``; wall: ``time.time()``). ``fail`` may be a
    bool or a callable taking the 0-based sample index. Each instance carries
    its own high-water latch so tests never touch the process latch.
    """

    def __init__(self, *, tick: Any = None, wall: Any = None,
                 boot_id: str = "fake-boot-0", time_ns: str = "fake-ns-0",
                 clock_id: str = FAKE_ID, fail: Any = False) -> None:
        self.tick = tick
        self.wall = wall
        self.boot_id = boot_id
        self.time_ns = time_ns
        self.clock_id = clock_id
        self.fail = fail
        self.samples = 0
        self.latch = _Latch()

    def sample(self) -> ClockSample:
        index = self.samples
        self.samples += 1
        failing = self.fail(index) if callable(self.fail) else self.fail
        if failing:
            raise ClockUnavailable("fake clock failure")
        value = self.tick
        if value is None:
            value = time.monotonic_ns()
        elif callable(value):
            value = value()
        return ClockSample(self.clock_id, self.boot_id, self.time_ns, value)

    def wall_now(self) -> float:
        value = self.wall
        if value is None:
            return time.time()
        return value() if callable(value) else value


_seam: ContextVar[FakeClock | None] = ContextVar("f108_fake_clock", default=None)


@contextmanager
def seam(clock: FakeClock | None) -> Iterator[FakeClock | None]:
    """Install a TEST-ONLY fake clock for this context; None is a no-op."""
    if clock is None:
        yield None
        return
    if not isinstance(clock, FakeClock):
        raise TypeError("seam requires a FakeClock")
    token = _seam.set(clock)
    try:
        yield clock
    finally:
        _seam.reset(token)


def _seam_active() -> bool:
    return _seam.get() is not None


def _latch() -> _Latch:
    fake = _seam.get()
    return _PROCESS_LATCH if fake is None else fake.latch


# ------------------------------------------------------------- adapters

def _boottime_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def _read_boot_id() -> str:
    with open(BOOT_ID_PATH, encoding="ascii") as stream:
        return stream.read()


def _read_time_ns() -> str:
    return os.readlink(TIME_NS_PATH)


def _linux_sample() -> ClockSample:
    try:
        tick = _boottime_ns()
        raw = _read_boot_id()
        time_ns = _read_time_ns()
    except Exception as exc:
        raise ClockUnavailable(f"linux deadline clock unreadable: {type(exc).__name__}") from exc
    boot_id = raw[:-1] if isinstance(raw, str) and raw.endswith("\n") else raw
    if type(boot_id) is not str or not _UUID.fullmatch(boot_id):
        raise ClockUnavailable("malformed boot_id")
    if type(time_ns) is not str or not _TIME_NS.fullmatch(time_ns):
        raise ClockUnavailable("malformed time namespace")
    if type(tick) is not int or not 0 <= tick <= INT64_MAX:
        raise ClockUnavailable("malformed boottime tick")
    return ClockSample(LINUX_ID, boot_id, time_ns, tick)


def _nt_tick_ms() -> int:
    import ctypes
    function = ctypes.windll.kernel32.GetTickCount64
    function.restype = ctypes.c_uint64
    function.argtypes = []
    return int(function())


def _nt_sample() -> ClockSample:
    try:
        tick = _nt_tick_ms()
    except Exception as exc:
        raise ClockUnavailable(f"nt deadline clock unreadable: {type(exc).__name__}") from exc
    if type(tick) is not int or not 0 <= tick <= INT64_MAX:
        raise ClockUnavailable("malformed nt tick")
    return ClockSample(NT_ID, NT_BOOT_SENTINEL, NT_TIME_NS, tick)


def sample() -> ClockSample:
    """The only deadline-clock reader. Raises ClockUnavailable on any failure."""
    fake = _seam.get()
    if fake is not None:
        return fake.sample()
    if sys.platform.startswith("linux"):
        return _linux_sample()
    if os.name == "nt":
        return _nt_sample()
    raise ClockUnavailable("no supported deadline clock on this platform")


def wall_now() -> float:
    """Civil time for the kept R9 test (fake wall only while a seam is set)."""
    fake = _seam.get()
    if fake is not None:
        return fake.wall_now()
    return time.time()


# ------------------------------------------------------------ deadlines

def duration_ticks(clock_id: str, deadline_s: float) -> int:
    """Exact rational conversion, rounded down; never a float multiply."""
    return math.floor(Fraction(deadline_s) * TPS[clock_id])


def _clock_id_allowed(clock_id: Any) -> bool:
    return clock_id in SUPPORTED or (clock_id == FAKE_ID and _seam_active())


def make_deadline(start: ClockSample, deadline_s: float, wall_cap: float) -> DeadlineTuple:
    try:
        if not isinstance(start, ClockSample) or not _clock_id_allowed(start.clock_id):
            raise InvalidDeadline("unsupported deadline clock")
        if type(start.boot_id) is not str or type(start.time_ns) is not str:
            raise InvalidDeadline("malformed clock identity")
        if type(start.tick) is not int:
            raise InvalidDeadline("malformed start tick")
        duration = duration_ticks(start.clock_id, deadline_s)
        if duration < 1 or duration > MAX_DURATION_TICKS[start.clock_id]:
            raise InvalidDeadline("deadline duration out of range")
        if not 0 <= start.tick <= INT64_MAX - duration:
            raise InvalidDeadline("deadline tick overflow")
        cap = float(wall_cap)
        if not math.isfinite(cap):
            raise InvalidDeadline("non-finite wall cap")
    except InvalidDeadline:
        raise
    except Exception as exc:
        raise InvalidDeadline(f"invalid deadline: {type(exc).__name__}") from exc
    return DeadlineTuple(start.clock_id, start.boot_id, start.time_ns, start.tick,
                         duration, start.tick + duration, cap)


def validate_deadline(deadline: Any) -> None:
    """Structural admission check (R1, R2 identity set, R5)."""
    if not isinstance(deadline, DeadlineTuple):
        raise InvalidDeadline("deadline must be a DeadlineTuple")
    clock_id, boot_id, time_ns, start, duration, end, wall_cap = deadline.as_row()
    if not _clock_id_allowed(clock_id):
        raise InvalidDeadline("unsupported deadline clock")
    if type(boot_id) is not str or type(time_ns) is not str:
        raise InvalidDeadline("malformed clock identity")
    if not all(type(v) is int and 0 <= v <= INT64_MAX for v in (start, duration, end)):
        raise InvalidDeadline("malformed deadline ticks")
    if not 0 < duration <= MAX_DURATION_TICKS[clock_id] or end != start + duration:
        raise InvalidDeadline("inconsistent deadline ticks")
    if type(wall_cap) is not float or not math.isfinite(wall_cap):
        raise InvalidDeadline("malformed wall cap")


# ------------------------------------------------------------ predicates

def _release_open(row: Any, now: ClockSample, wall: float) -> bool:
    clock_id, boot_id, time_ns, start, duration, deadline, wall_cap = row
    # R1: exact types and ranges.
    if not all(type(v) is int and 0 <= v <= INT64_MAX for v in (start, duration, deadline)):
        return False
    if type(now.tick) is not int or not 0 <= now.tick <= INT64_MAX:
        return False
    if type(wall_cap) is not float or not math.isfinite(wall_cap):
        return False
    if not all(type(v) is str for v in (clock_id, boot_id, time_ns)):
        return False
    # R2: same supported clock (fake only while the seam is set).
    if clock_id != now.clock_id or not _clock_id_allowed(clock_id):
        return False
    # R3: same boot and same time namespace.
    if boot_id != now.boot_id or time_ns != now.time_ns:
        return False
    # R4: the Windows unbound sentinel never releases.
    if boot_id == NT_BOOT_SENTINEL:
        return False
    # R7 high-water observation (applied below, after the structural checks).
    monotone = _latch().observe(now.tick)
    # R5: bounded, consistent duration.
    if not 0 < duration <= MAX_DURATION_TICKS[clock_id]:
        return False
    if deadline != start + duration:
        return False
    # R6: no sample earlier than the stored start.
    if not start <= now.tick:
        return False
    # R7: no decrease ever seen by this process.
    if not monotone:
        return False
    # R8: equality is closed.
    if not now.tick < deadline:
        return False
    # R9: today's civil test, kept.
    if not wall < wall_cap:
        return False
    return True


def release_open(row: Any, now: ClockSample, wall: float) -> bool:
    """The only release predicate. True only if R1-R9 all hold; errors are False."""
    try:
        return _release_open(row, now, wall) is True
    except Exception:
        return False


def open_now(row: Any) -> bool:
    """Sample both clocks and apply ``release_open``; any error is closed."""
    try:
        return release_open(row, sample(), wall_now())
    except Exception:
        return False


def parent_boot_open(deadline: DeadlineTuple) -> bool:
    """Parent loop boot test: same clock identity, start <= tick < deadline_tick.

    It deliberately omits R4 so a Windows parent admits and expires on time.
    """
    try:
        now = sample()
        if (now.clock_id, now.boot_id, now.time_ns) != (
                deadline.clock_id, deadline.boot_id, deadline.time_ns):
            return False
        if type(now.tick) is not int or not deadline.start_tick <= now.tick:
            return False
        if not _latch().observe(now.tick):
            return False
        return now.tick < deadline.deadline_tick
    except Exception:
        return False


def wait_seconds(row: Any) -> float:
    """Launcher worker-lifetime bound: min(civil, boot) seconds, floored at 0.

    The boot value is floored to the microsecond from integer ticks. Any clock
    error gives 0 so the kill path runs.
    """
    try:
        clock_id, boot_id, time_ns, _start, _duration, deadline, wall_cap = row
        now = sample()
        if (now.clock_id, now.boot_id, now.time_ns) != (clock_id, boot_id, time_ns):
            return 0.0
        if type(now.tick) is not int or type(deadline) is not int:
            return 0.0
        boot_s = (max(0, deadline - now.tick) * 10**6 // TPS[clock_id]) / 10**6
        wall_s = wall_cap - wall_now()
        remaining = min(wall_s, boot_s)
        if not remaining > 0.0:
            return 0.0
        return remaining
    except Exception:
        return 0.0
