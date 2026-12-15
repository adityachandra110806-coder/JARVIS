"""CP-13 proposed Linux executable binding. Refuse when identity is unprovable."""
import os
import stat
import subprocess


class ExecutableRefusal(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _permitted(st, directory=False):
    if st.st_uid != 0 or st.st_mode & 0o022:
        return False
    if directory and not stat.S_ISDIR(st.st_mode):
        return False
    if not directory and not stat.S_ISREG(st.st_mode):
        return False
    uid = os.geteuid()
    groups = {os.getegid(), *os.getgroups()}
    execute_bit = (0o100 if uid == st.st_uid else
                   0o010 if st.st_gid in groups else 0o001)
    return bool(st.st_mode & execute_bit)


def _identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


class DisabledExecutable:
    """Owner Decision 49: an explicitly disabled executable (Codex only).

    Selected by core/bootstrap.py, never by a caller. verify() succeeds so the
    preflight does not report a missing binding, but nothing can ever be
    opened or run through it: open_bound() and run() always refuse."""

    disabled = True

    def __init__(self):
        self.path = None
        self.identity = None
        self.reason = "EXECUTABLE_DISABLED"

    def open_bound(self):
        raise ExecutableRefusal("EXECUTABLE_DISABLED")

    def verify(self):
        return None

    def run(self, tail, **kwargs):
        raise ExecutableRefusal("EXECUTABLE_DISABLED")


class ExecutableBinding:
    disabled = False

    def __init__(self, value):
        self.path = value
        self.identity = None
        self.reason = None
        try:
            fd = self._open()
            try:
                self.identity = _identity(os.fstat(fd))
            finally:
                os.close(fd)
        except ExecutableRefusal as exc:
            self.reason = exc.code

    def _open(self):
        if (os.name != "posix" or not hasattr(os, "geteuid") or
                not hasattr(os, "O_NOFOLLOW")):
            raise ExecutableRefusal("FD_EXEC_UNAVAILABLE")
        if (not isinstance(self.path, str) or not self.path.startswith("/") or
                self.path == "/" or "\x00" in self.path or
                any(part in ("", ".", "..") for part in self.path[1:].split("/"))):
            raise ExecutableRefusal("INVALID_EXECUTABLE_CONFIG")
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
        directory_flags = flags | os.O_DIRECTORY
        fd = None
        try:
            fd = os.open("/", directory_flags)
            if not _permitted(os.fstat(fd), directory=True):
                raise ExecutableRefusal("EXECUTABLE_UNVERIFIABLE")
            parts = self.path[1:].split("/")
            for part in parts[:-1]:
                child = os.open(part, directory_flags, dir_fd=fd)
                os.close(fd)
                fd = child
                if not _permitted(os.fstat(fd), directory=True):
                    raise ExecutableRefusal("EXECUTABLE_UNVERIFIABLE")
            child = os.open(parts[-1], flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if not _permitted(os.fstat(fd)):
                raise ExecutableRefusal("EXECUTABLE_UNVERIFIABLE")
            result, fd = fd, None
            return result
        except (OSError, ValueError, UnicodeEncodeError) as exc:
            raise ExecutableRefusal("FD_EXEC_UNAVAILABLE") from exc
        finally:
            if fd is not None:
                os.close(fd)

    def open_bound(self):
        if self.reason:
            raise ExecutableRefusal(self.reason)
        fd = self._open()
        try:
            if _identity(os.fstat(fd)) != self.identity:
                raise ExecutableRefusal("EXECUTABLE_CHANGED")
            if not os.path.isdir("/proc/self/fd"):
                raise ExecutableRefusal("FD_EXEC_UNAVAILABLE")
            return fd
        except ExecutableRefusal:
            os.close(fd)
            raise
        except (OSError, ValueError, UnicodeEncodeError) as exc:
            os.close(fd)
            raise ExecutableRefusal("FD_EXEC_UNAVAILABLE") from exc

    def verify(self):
        fd = self.open_bound()
        os.close(fd)

    def run(self, tail, **kwargs):
        fd = self.open_bound()
        try:
            try:
                return subprocess.run([f"/proc/self/fd/{fd}", *tail],
                                      pass_fds=(fd,), **kwargs)
            except (OSError, ValueError) as exc:
                raise ExecutableRefusal("FD_EXEC_UNAVAILABLE") from exc
        finally:
            os.close(fd)
