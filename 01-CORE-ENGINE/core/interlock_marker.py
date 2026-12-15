"""Clean-exit marker of the cp0708 restart interlock v2 (layout v2).

Council COUNCIL-b6r1-interlock-v2-r1 Condition 2. The platform daemon (uid
``jarvis``, the manifest reader) publishes this marker in its own directory
``/var/lib/jarvis-interlock-v2/clean-exit`` (``jarvis:jarvis 0700``, a child of
the root-owned shared interlock directory, Council r6) only after an orderly
stop request, completed shutdown including the API, a final fail-closed safety
check, and a run that never observed a halt. It is NOT safety state: it is a
same-UID assertion that the root ``jarvis-death-check --post-stop`` accepts only
together with the manager's clean-exit evidence (SERVICE_RESULT=success,
EXIT_CODE=exited, EXIT_STATUS=0) for the same invocation and boot.

The setting ``JARVIS_CLEAN_EXIT_DIR`` is the sole marker setting and is set
only by the reviewed interlock drop-in; unset means no interlock (Windows,
tests, a host without the drop-in) and nothing is written. Any other value
(including the legacy ``/var/lib/jarvis-clean-exit``), an alias setting
(another ``JARVIS_CLEAN_EXIT*`` name) or competing assignments in the
process environment refuse. Linux only (directory
descriptors). This module never imports ``core.safety`` and never touches a
safety path.
"""

from __future__ import annotations

import os
import re
import stat
from typing import Mapping, Optional
from uuid import uuid4

from core.safety_binding import canonical

MARKER_DIR_ENV = "JARVIS_CLEAN_EXIT_DIR"
MARKER_DIR = "/var/lib/jarvis-interlock-v2/clean-exit"
LEGACY_MARKER_DIR = "/var/lib/jarvis-clean-exit"
MARKER = "marker"
UNIT = "jarvis-platform.service"
MARKER_VERSION = 2
MARKER_FIELDS = ("marker_version", "unit", "invocation_id", "boot_id", "halt_observed")
MARKER_LIMIT = 512
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
PROC_ENVIRON = "/proc/self/environ"
INVOCATION = re.compile(r"[0-9a-f]{32}")
BOOT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class MarkerError(RuntimeError):
    """The marker was not published; the invocation stays unresolved."""


def _raw_assignments(name: str, path: str = PROC_ENVIRON) -> Optional[int]:
    """Entries of this process's execve environment assigning ``name``
    (os.environ keeps only one of competing assignments); None without /proc."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise MarkerError(f"cannot read the process environment: {exc.strerror}") from None
    prefix = name.encode("ascii") + b"="
    return sum(1 for entry in raw.split(b"\0") if entry.startswith(prefix))


def marker_required(environ: Optional[Mapping[str, str]] = None) -> bool:
    """True iff the interlock drop-in set JARVIS_CLEAN_EXIT_DIR to the reviewed
    directory; unset -> False; any other value (the legacy directory included),
    an alias setting or competing assignments -> MarkerError."""
    env = os.environ if environ is None else environ
    aliases = sorted(name for name in env
                     if name.startswith("JARVIS_CLEAN_EXIT") and name != MARKER_DIR_ENV)
    if aliases:
        raise MarkerError(f"{aliases[0]} is not a marker setting ({MARKER_DIR_ENV} is the sole one)")
    if environ is None and _raw_assignments(MARKER_DIR_ENV) not in (None, 0, 1):
        raise MarkerError(f"competing {MARKER_DIR_ENV} assignments")
    value = env.get(MARKER_DIR_ENV)
    if value is None:
        return False
    if value == LEGACY_MARKER_DIR:
        raise MarkerError(f"{MARKER_DIR_ENV} names the legacy marker directory")
    if value != MARKER_DIR:
        raise MarkerError(f"{MARKER_DIR_ENV} is not the reviewed marker directory")
    return True


def marker_bytes(invocation_id: str, boot_id: str) -> bytes:
    if type(invocation_id) is not str or not INVOCATION.fullmatch(invocation_id):
        raise MarkerError("invalid systemd invocation ID")
    if type(boot_id) is not str or not BOOT.fullmatch(boot_id):
        raise MarkerError("invalid kernel boot ID")
    return canonical(dict(zip(MARKER_FIELDS, (MARKER_VERSION, UNIT, invocation_id, boot_id,
                                              False))))


def _boot_id(path: str) -> str:
    with open(path, "rb") as handle:
        raw = handle.read(65)
    try:
        return raw.decode("ascii").strip()
    except UnicodeDecodeError:
        raise MarkerError("invalid kernel boot ID") from None


def write_clean_exit_marker(*, environ: Optional[Mapping[str, str]] = None,
                            boot_id_path: str = BOOT_ID_PATH,
                            directory: Optional[str] = None) -> bytes:
    """Publish the canonical marker of this invocation atomically, never
    replacing an existing entry (link(2) of a private temporary). Any error
    raises MarkerError and leaves the invocation unresolved."""
    env = os.environ if environ is None else environ
    if directory is None:
        if not marker_required(environ):
            raise MarkerError(f"{MARKER_DIR_ENV} is unset: no interlock marker is expected")
        directory = MARKER_DIR
    raw = marker_bytes(env.get("INVOCATION_ID", ""), _boot_id(boot_id_path))
    try:
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise MarkerError(f"cannot open the marker directory: {exc.strerror}") from None
    try:
        info = os.fstat(dfd)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_gid != os.getegid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise MarkerError("marker directory is not this process's private 0700 directory")
        if os.listdir(dfd):
            raise MarkerError("marker directory is not empty")
        temporary = f".{MARKER}.{uuid4().hex}.tmp"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                     | os.O_CLOEXEC, 0o600, dir_fd=dfd)
        try:
            try:
                os.fchmod(fd, 0o600)
                view = memoryview(raw)
                while view:
                    view = view[os.write(fd, view):]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.link(temporary, MARKER, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
        finally:
            os.unlink(temporary, dir_fd=dfd)
        os.fsync(dfd)
        fd = os.open(MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=dfd)
        try:
            check = os.fstat(fd)
            written = os.read(fd, MARKER_LIMIT + 1)
        finally:
            os.close(fd)
        if (not stat.S_ISREG(check.st_mode) or check.st_nlink != 1
                or check.st_uid != os.geteuid() or stat.S_IMODE(check.st_mode) != 0o600
                or written != raw or os.listdir(dfd) != [MARKER]):
            raise MarkerError("marker read-back disagrees")
    except MarkerError:
        raise
    except OSError as exc:
        raise MarkerError(f"marker write failed: {type(exc).__name__}: {exc.strerror}") from None
    finally:
        os.close(dfd)
    return raw
