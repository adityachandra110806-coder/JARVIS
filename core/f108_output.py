"""Bounded tool-output collection inside the separately contained worker."""
from __future__ import annotations

import subprocess
import tempfile
import codecs
import threading
import time

from core.f108_errors import UncertainDispatch
from security.exec_verify import ExecutableBinding, ExecutableRefusal

CAP = 8 * 1024 * 1024
CHUNK = 64 * 1024
JOIN_GRACE = 0.25
EXCERPT_CHARS = 4096


def managed_run(executable: ExecutableBinding, tail: list[str], cwd: str,
                timeout: float) -> subprocess.CompletedProcess:
    # Worker creation itself is managed by the independent launcher. A stall
    # in this tool Popen can consume the worker, never the route parent.
    fd = executable.open_bound()
    argv = [f"/proc/self/fd/{fd}", *tail]
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                shell=False, close_fds=True, pass_fds=(fd,))
    except (OSError, ValueError) as exc:
        raise ExecutableRefusal("FD_EXEC_UNAVAILABLE") from exc
    finally:
        import os
        os.close(fd)
    # Each exclusive spool owns retained bytes on disk. Reader memory is one
    # CHUNK at a time; no bytearray grows with the output cap.
    spools = [tempfile.TemporaryFile(mode="w+b"),
              tempfile.TemporaryFile(mode="w+b")]
    retained = [0, 0]
    exceeded = threading.Event()
    errors: list[BaseException] = []

    def drain(stream, spool, index: int) -> None:
        try:
            while True:
                block = stream.read(CHUNK)
                if not block:
                    return
                remaining = CAP - retained[index]
                if len(block) >= remaining:
                    exceeded.set()
                if remaining > 0:
                    part = block[:remaining]
                    spool.write(part)
                    retained[index] += len(part)
                # Continue draining until the direct process exits or the
                # independent worker container is terminated.
        except BaseException as exc:
            errors.append(exc)

    readers = [threading.Thread(target=drain, args=(pipe, spool, index), daemon=True)
               for index, (pipe, spool) in enumerate(zip((proc.stdout, proc.stderr), spools))]
    for reader in readers:
        reader.start()
    deadline = time.monotonic() + timeout
    while proc.poll() is None and time.monotonic() < deadline and not exceeded.is_set():
        time.sleep(0.01)
    if proc.poll() is None:
        proc.kill()
    stop = time.monotonic() + JOIN_GRACE
    for reader in readers:
        reader.join(max(0.0, stop - time.monotonic()))
    try:
        if exceeded.is_set():
            raise UncertainDispatch("tool output cap exceeded")
        if proc.poll() is None or any(reader.is_alive() for reader in readers):
            raise UncertainDispatch("tool or output reader survived cleanup deadline")
        if errors:
            raise UncertainDispatch("tool output reader error")
        if time.monotonic() >= deadline:
            raise UncertainDispatch("tool deadline elapsed")
        def decode_excerpt(spool):
            spool.flush()
            spool.seek(0)
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            parts = []
            count = 0
            total = 0
            while True:
                block = spool.read(CHUNK)
                if not block:
                    break
                piece = decoder.decode(block)
                total += len(piece)
                if count < EXCERPT_CHARS:
                    prefix = piece[:EXCERPT_CHARS-count]
                    parts.append(prefix)
                    count += len(prefix)
            tail = decoder.decode(b"", final=True)
            total += len(tail)
            if count < EXCERPT_CHARS:
                parts.append(tail[:EXCERPT_CHARS-count])
            return "".join(parts), total > EXCERPT_CHARS
        try:
            stdout, stdout_truncated = decode_excerpt(spools[0])
            stderr, stderr_truncated = decode_excerpt(spools[1])
        except UnicodeDecodeError as exc:
            raise UncertainDispatch("invalid tool output encoding") from exc
        result = subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)
        result.f108_truncated = stdout_truncated or stderr_truncated
        return result
    finally:
        if not any(reader.is_alive() for reader in readers):
            for spool in spools:
                spool.close()
