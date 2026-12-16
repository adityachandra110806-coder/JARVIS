"""Best-effort containment for model-written code. NOT A SECURITY SANDBOX.

PLAIN STATEMENT (owner Decision 14, 2026-12-10): Python audit-hook containment is
defence-in-depth, NOT a security boundary; code in the same process can bypass it. The Windows
Job Object limits process count/memory only. A real boundary needs OS-level isolation (see
OS-SANDBOX-DESIGN-1210.md in the 2026-12-10 audit folder: a recommendation, nothing is built).
Nothing below enforces safety on its own; the tier-3 human approval gate is the real control.

Used by code_run / code_fix_loop / app_test / app_test_bound / app_run and the approved
(terminal_admin, tier 3) `python -m pytest`, but ONLY behind the default-off trusted opt-in
`_common.configure_host_containment(True)` (COUNCIL-fix1215-w2 item 1, owner Decision 71): in
production those tools run untrusted code in the container sandbox or refuse; this host path is
for tests and the simulator. Two layers, both best-effort:

1. OS resource limits on the child process (tree where the OS supports it; fail closed):
   * Windows: the child is created suspended, put in a Job Object (kernel32 CreateJobObjectW +
     SetInformationJobObject JOBOBJECT_EXTENDED_LIMIT_INFORMATION: per-process memory limit,
     active-process limit, per-process user-mode CPU time limit, KILL_ON_JOB_CLOSE), then resumed.
     On timeout the job is terminated, and the job handle is closed when the run ends, so the
     whole tree dies. Windows gets no file-size or open-files limit.
   * POSIX: resource.setrlimit in preexec_fn (RLIMIT_AS, RLIMIT_CPU, RLIMIT_NPROC, RLIMIT_FSIZE,
     RLIMIT_NOFILE) plus setsid; on timeout the process group is killed. A grandchild that calls
     setsid itself escapes the group kill (but spawning is refused by layer 2 for Python children).
     RLIMIT_NPROC is NOT a per-tree limit: the kernel counts every task of the real uid. On Linux
     it is set as a real-uid ceiling (pre-fork estimate of the uid's tasks + max_processes, see
     posix_nproc_limit); macOS/BSD also count per user and keep the bare value (not addressed).
   If the limits cannot be applied the run is REFUSED (ToolError) -- unless trusted wiring code
   passed containment=False (never read from a step).
2. Python-level policy in the child (`_containment_boot.py`, see its docstring): a deny-by-default
   audit hook; network refused AT THE PYTHON LEVEL (no socket objects at all; app_run: loopback
   bind/listen only; _overlapped never loaded), reads outside the workspace and of other runs'
   private dirs refused, writes outside the private per-run directory refused, process start,
   ctypes, every native extension module not on an explicit allowlist of stdlib extensions
   (no venv/site-packages extensions such as Pillow, numpy, cv2; no _tkinter, winsound, _msi,
   _ssl, _sqlite3), unmarshalling of anything but the installation's own .pyc files, and mmap
   refused. NOT blocked: native extensions perform I/O without audit events (file, screen and
   network calls made inside C code are invisible to the hook; that is why only allowlisted
   stdlib extensions may load, and those are still C code whose unaudited calls are not
   checked), os.stat/
   os.path.exists probing of any path (no audit event), UNC paths probed that way (Windows
   contacts the host over SMB).
   Audit hooks are BYPASSABLE by code in the same process (CPython bugs, memory corruption,
   native code): defence-in-depth only.
   BROAD READ AND BYTECODE-TRUST SCOPE ON LINUX (JV-SEC-757 / JV-SEC-2122): the child may read
   the Python installation, i.e. sys.prefix and sys.base_prefix. On a Linux system interpreter
   that is /usr, so everything under /usr (and /usr/local) is readable and a .pyc anywhere
   under /usr is trusted like the standard library's own. Narrowing is deferred
   (COUNCIL-fix1215-w2 item 8).

Every result carries "containment": LABEL, and "containment_denials" with
"containment_denials_source": DENIALS_SOURCE. The denial lines are parsed from the CHILD'S
STDERR, which the model-written code itself writes: it can forge lines or hide real ones
(JV-SEC-756). They are a debugging aid, never verification evidence. Real isolation (OS level: restricted token/AppContainer,
WSL2/Docker or a VM) is a named resource gap, compared in OS-SANDBOX-DESIGN-1210.md.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

LABEL = "best-effort, NOT a security sandbox"
DISABLED_LABEL = "DISABLED by trusted wiring (containment=False): no limits, no policy"
BOOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_containment_boot.py")
MARK = "[JARVIS-CONTAINMENT] denied"
# JV-SEC-756: where "containment_denials" comes from. The child (model-written code) writes its
# own stderr, so the list can be forged or emptied by it.
DENIALS_SOURCE = "child stderr (model-writable; not evidence)"


class ContainmentUnavailable(RuntimeError):
    """The OS limits could not be applied: the caller must refuse to run (fail closed)."""


@dataclass(frozen=True)
class Limits:
    memory_bytes: int = 512 * 1024 * 1024     # per process (Windows job / POSIX RLIMIT_AS)
    cpu_seconds: Optional[int] = 20           # per process user CPU (None = no CPU limit)
    max_processes: int = 8                    # Windows: active processes in the job; POSIX: RLIMIT_NPROC
    #   (Linux: a real-uid ceiling = pre-fork estimate of the uid's tasks + this value; see
    #   posix_nproc_limit. Reported values are this configured allowance.)
    #   (dataclass default only; production tools use _common.default_limits(), MAX_PROCS = 32,
    #   and every result dict reports the value actually applied)
    file_size: int = 8 * 1024 * 1024          # POSIX RLIMIT_FSIZE only
    open_files: int = 64                      # POSIX RLIMIT_NOFILE only


# ------------------------------------------------------------------ child argv (layer 2)
def python_argv(target: List[str], read_roots: List[str], write_roots: List[str],
                net: str = "none", syspath0: Optional[str] = None,
                read_exclude: Optional[List[str]] = None) -> List[str]:
    """argv running `target` (["-m", "pytest", ...] or [script, args...]) under the bootstrap.

    `read_exclude`: folders refused for reads and writes except inside a write root that lies in
    them (the workspace's .jarvis_runs: a run cannot read other runs' private dirs).

    JV-SEC-759: `-S` next to `-I`, so no `.pth` file or site customizer of the interpreter runs
    before the bootstrap installs its hook; the bootstrap restores the interpreter's own package
    directories itself (see _containment_boot._trusted_site_dirs)."""
    if net not in ("none", "loopback-listen"):
        raise ValueError("net must be 'none' or 'loopback-listen'")
    cfg: Dict[str, Any] = {"read": list(read_roots), "write": list(write_roots), "net": net}
    if syspath0:
        cfg["syspath0"] = syspath0
    if read_exclude:
        cfg["read_exclude"] = list(read_exclude)
    return [sys.executable, "-I", "-S", BOOT, json.dumps(cfg, separators=(",", ":"))] + list(target)


def denials(stderr: str) -> List[str]:
    """Refusal lines found in the child's stderr (first 20). MODEL-WRITABLE: the child prints
    its own stderr, so this is not evidence of what was or was not refused (DENIALS_SOURCE)."""
    out = [ln[len(MARK):].strip(" :") for ln in (stderr or "").splitlines() if ln.startswith(MARK)]
    return out[:20]


# ------------------------------------------------------------------ Windows job object (layer 1)
CREATE_SUSPENDED = 0x00000004
_JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
_JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
_JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JobObjectExtendedLimitInformation = 9
_PROCESS_SET_QUOTA, _PROCESS_TERMINATE = 0x0100, 0x0001
_PROCESS_SUSPEND_RESUME, _PROCESS_QUERY_LIMITED = 0x0800, 0x1000
_ERROR_NOT_ENOUGH_QUOTA = 1816

_k32 = None


def _win():
    """ctypes bindings (lazy). Raises ContainmentUnavailable if anything is missing."""
    global _k32
    if _k32 is not None:
        return _k32
    try:
        import ctypes
        from ctypes import wintypes

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                       "OtherOperationCount", "ReadTransferCount",
                                                       "WriteTransferCount", "OtherTransferCount")]

        class EXT(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ntdll = ctypes.WinDLL("ntdll")
        H = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes, k32.CreateJobObjectW.restype = [ctypes.c_void_p, wintypes.LPCWSTR], H
        k32.SetInformationJobObject.argtypes = [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.QueryInformationJobObject.argtypes = [H, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                  ctypes.c_void_p]
        k32.QueryInformationJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes, k32.AssignProcessToJobObject.restype = [H, H], wintypes.BOOL
        k32.TerminateJobObject.argtypes, k32.TerminateJobObject.restype = [H, wintypes.UINT], wintypes.BOOL
        k32.OpenProcess.argtypes, k32.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], H
        k32.CloseHandle.argtypes, k32.CloseHandle.restype = [H], wintypes.BOOL
        ntdll.NtResumeProcess.argtypes, ntdll.NtResumeProcess.restype = [H], ctypes.c_long
        _k32 = (ctypes, k32, ntdll, EXT)
        return _k32
    except Exception as exc:  # pragma: no cover - only on a broken host
        raise ContainmentUnavailable(f"Windows job-object API unavailable: {type(exc).__name__}: {exc}")


class Job:
    """One Windows Job Object holding a child tree. close() kills every process still in it.

    limits=None (WP-05, daemon/procs.py): a tree handle with NO resource limits, used only to
    kill a whole tree (the per-task job, and the per-run job of an uncontained command).
    kill_on_close=False (only with limits=None): closing the handle leaves the processes running;
    kill() still terminates the whole tree."""

    def __init__(self, limits: Optional[Limits], kill_on_close: bool = True):
        ctypes, k32, _nt, EXT = _win()
        self._k32 = k32
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ContainmentUnavailable(f"CreateJobObjectW failed (winerror {ctypes.get_last_error()})")
        info = EXT()
        if limits is None:
            flags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE if kill_on_close is not False else 0
        else:
            flags = (_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_PROCESS_MEMORY |
                     _JOB_OBJECT_LIMIT_ACTIVE_PROCESS | _JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION)
            if limits.cpu_seconds:
                flags |= _JOB_OBJECT_LIMIT_PROCESS_TIME
                info.BasicLimitInformation.PerProcessUserTimeLimit = int(limits.cpu_seconds) * 10_000_000
            info.BasicLimitInformation.ActiveProcessLimit = int(limits.max_processes)
            info.ProcessMemoryLimit = int(limits.memory_bytes)
        info.BasicLimitInformation.LimitFlags = flags
        if not k32.SetInformationJobObject(self.handle, _JobObjectExtendedLimitInformation,
                                           ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.get_last_error()
            self.close()
            raise ContainmentUnavailable(f"SetInformationJobObject failed (winerror {err})")
        self._EXT, self._ctypes = EXT, ctypes

    def adopt_suspended(self, pid: int) -> None:
        """Assign a CREATE_SUSPENDED process to the job, then resume it."""
        self.assign(pid, resume=True)

    def assign(self, pid: int, resume: bool = False) -> None:
        """Assign a process to the job (it is NOT resumed unless resume=True). Processes the
        target started BEFORE the assignment are not in the job; children started after it are."""
        ctypes, k32, ntdll, _ = _win()
        h = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME |
                            _PROCESS_QUERY_LIMITED, False, pid)
        if not h:
            raise ContainmentUnavailable(f"OpenProcess failed (winerror {ctypes.get_last_error()})")
        try:
            if not k32.AssignProcessToJobObject(self.handle, h):
                raise ContainmentUnavailable(
                    f"AssignProcessToJobObject failed (winerror {ctypes.get_last_error()})")
            if resume:
                status = ntdll.NtResumeProcess(h)
                if status != 0:
                    raise ContainmentUnavailable(
                        f"NtResumeProcess failed (status {status & 0xFFFFFFFF:#x})")
        finally:
            k32.CloseHandle(h)

    def active_processes(self) -> Optional[int]:
        """Processes currently in the job (nested jobs included); None when it cannot be read."""
        if not self.handle:
            return None
        ctypes = self._ctypes

        class ACCT(ctypes.Structure):   # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
            _fields_ = ([(n, ctypes.c_int64) for n in ("TotalUserTime", "TotalKernelTime",
                                                        "ThisPeriodTotalUserTime",
                                                        "ThisPeriodTotalKernelTime")] +
                        [(n, ctypes.c_uint32) for n in ("TotalPageFaultCount", "TotalProcesses",
                                                         "ActiveProcesses",
                                                         "TotalTerminatedProcesses")])
        info = ACCT()
        ok = self._k32.QueryInformationJobObject(self.handle, 1, ctypes.byref(info),
                                                 ctypes.sizeof(info), None)
        return int(info.ActiveProcesses) if ok else None

    def peak_memory(self) -> Optional[int]:
        if not self.handle:
            return None
        info = self._EXT()
        ok = self._k32.QueryInformationJobObject(self.handle, _JobObjectExtendedLimitInformation,
                                                 self._ctypes.byref(info), self._ctypes.sizeof(info), None)
        return int(info.PeakProcessMemoryUsed) if ok else None

    def kill(self) -> bool:
        """TerminateJobObject. False when the call failed or the job is already closed."""
        if self.handle:
            return bool(self._k32.TerminateJobObject(self.handle, 1))
        return False

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)   # KILL_ON_JOB_CLOSE: anything left dies here
            self.handle = None


# ------------------------------------------------------------------ POSIX rlimits (layer 1)
def _uid_task_count(uid: int, proc_root: str = "/proc") -> Optional[int]:
    """Linux: number of tasks (threads) whose REAL uid is `uid`, read from /proc/<pid>/status.

    RLIMIT_NPROC on Linux is checked against ALL tasks of the real uid, not the child's own
    tree. With a bare `max_processes` ceiling a contained child cannot start even one thread
    once its user already runs that many tasks (the daemon, pytest workers).
    Returns None only if listing /proc fails; the caller then keeps the bare value. An
    individual status file that is missing, unreadable or malformed (a process that exited, or
    restricted /proc visibility) is SKIPPED, so the result is a partial sum, i.e. an estimate
    that can be low."""
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return None
    total = 0
    for name in entries:
        if not name.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, name, "status"), encoding="ascii",
                      errors="replace") as fh:
                real_uid = threads = None
                for line in fh:
                    if line.startswith("Uid:"):
                        real_uid = int(line.split()[1])
                    elif line.startswith("Threads:"):
                        threads = int(line.split()[1])
                if real_uid == uid and threads:
                    total += threads
        except (OSError, ValueError, IndexError):
            continue        # process exited while we read, or unreadable: skip it
    return total


def posix_nproc_limit(max_processes: int, proc_root: str = "/proc") -> int:
    """The RLIMIT_NPROC value to apply. On Linux this is a ceiling on the REAL UID's total task
    count, set to a pre-fork estimate of that count plus `max_processes`; elsewhere, or if
    /proc cannot be listed, the bare `max_processes` (the previous behaviour).
    It is NOT a per-child allowance: the headroom is shared with every other process of the
    same uid (overlapping runs, the daemon's own threads) and the estimate is a snapshot, so a
    child can get less headroom (new same-uid tasks, skipped status files, a lower inherited
    hard limit) or more (tasks that exit after the snapshot). Real uid 0 and processes with
    CAP_SYS_ADMIN/CAP_SYS_RESOURCE are exempt from RLIMIT_NPROC. `max_processes` as reported in
    results is the configured allowance, not a measured value. The per-tree process cap on a
    Night Shift host is the container's --pids-limit (WP-04), not this rlimit."""
    if not sys.platform.startswith("linux"):
        return max_processes
    current = _uid_task_count(os.getuid(), proc_root)
    if current is None:
        return max_processes
    return current + max_processes


def posix_preexec(limits: Limits):
    """preexec_fn applying rlimits; it RAISES on failure, which makes Popen fail (fail closed)."""
    if limits is None:      # WP-05: the tree-handle-only path must not run Python in the child
        raise ValueError("no limits: use _posix_popen (start_new_session), not a preexec_fn")
    import resource
    nproc = posix_nproc_limit(limits.max_processes)   # computed in the parent, before fork

    def apply() -> None:
        pairs = [(resource.RLIMIT_AS, limits.memory_bytes), (resource.RLIMIT_FSIZE, limits.file_size),
                 (resource.RLIMIT_NOFILE, limits.open_files),
                 (getattr(resource, "RLIMIT_NPROC", None), nproc)]
        if limits.cpu_seconds:
            pairs.append((resource.RLIMIT_CPU, int(limits.cpu_seconds)))
        for res, val in pairs:
            if res is None:
                continue
            _soft, hard = resource.getrlimit(res)
            v = val if hard == resource.RLIM_INFINITY else min(val, hard)
            resource.setrlimit(res, (v, v))
        os.setsid()
    return apply


# ------------------------------------------------------------------ spawning
def _check_platform() -> None:
    if os.name == "nt":
        _win()
    elif os.name == "posix":
        try:
            import resource  # noqa: F401
        except ImportError as exc:
            raise ContainmentUnavailable(f"resource module unavailable: {exc}")
    else:
        raise ContainmentUnavailable(f"no containment implementation for os.name={os.name!r}")


def _track(pid: int) -> bool:
    """WP-05 hook: register the new child with the current task (daemon/procs.py), so a halt or
    kill_task() kills its whole tree while the daemon keeps running. Never raises; False means
    the child could not be attached to the task's tree handle (the caller refuses the run)."""
    from jarvis_platform.daemon import procs
    return procs.track(pid) is not False


def _posix_popen(argv: List[str], limits: Optional[Limits], **popen_kw: Any):
    """POSIX child in its own session / process group.
    limits=None (WP-05 tree handle only; every uncontained git / terminal / deploy command):
    start_new_session=True, i.e. setsid() done by the C fork/exec code. No preexec_fn: CPython
    documents preexec_fn as unsafe in a multi-threaded process (the daemon has the halt watcher
    and API threads) -- the forked child can deadlock.
    With limits the rlimits still need preexec_fn (older code, unchanged here)."""
    if limits is None:
        return subprocess.Popen(argv, start_new_session=True, **popen_kw)
    return subprocess.Popen(argv, preexec_fn=posix_preexec(limits), **popen_kw)


def spawn(argv: List[str], limits: Optional[Limits], **popen_kw: Any):
    """Popen inside the limits. Returns (proc, job_or_None). Raises ContainmentUnavailable.
    limits=None: no resource limits, only a tree handle (Windows job without kill-on-close /
    POSIX own process group) so the whole tree can be killed on timeout."""
    _check_platform()
    if os.name == "nt":
        job = Job(limits, kill_on_close=limits is not None)
        flags = popen_kw.pop("creationflags", 0) | CREATE_SUSPENDED
        try:
            p = subprocess.Popen(argv, creationflags=flags, **popen_kw)
        except Exception:
            job.close()
            raise
        try:
            # task job FIRST (still suspended): this run's job then nests under it
            if not _track(p.pid):
                raise ContainmentUnavailable(
                    "the child could not join its task's job (process-tree tracking)")
            job.adopt_suspended(p.pid)
        except BaseException:
            try:
                p.kill()
                p.communicate(timeout=5)
            except Exception:
                pass
            job.close()
            raise
        return p, job
    # JV-REL-1054: on POSIX the child exists before it can be registered, so it is HELD in a
    # small gate (the same interpreter, isolated) that waits on a pipe and only then execs the
    # payload. Registration failure closes the pipe: the gate exits 126, the payload never runs,
    # and the child is killed and reaped.
    exe = _posix_resolve(argv[0], popen_kw.get("env"), popen_kw.get("cwd"))
    r, w = os.pipe()
    try:
        kw = dict(popen_kw)
        kw["pass_fds"] = tuple(kw.get("pass_fds", ())) + (r,)
        try:
            p = _posix_popen([sys.executable, "-I", "-c", _POSIX_GATE, str(r), exe, *argv],
                             limits, **kw)
        except subprocess.SubprocessError as exc:
            raise ContainmentUnavailable(f"resource limits could not be applied: {exc}")
    except BaseException:
        os.close(w)
        raise
    finally:
        os.close(r)
    if not _track(p.pid):
        os.close(w)                      # the gate reads EOF: exit 126, payload never started
        _kill_tree(p, None)
        try:
            p.communicate(timeout=5)
        except Exception:
            pass
        raise ContainmentUnavailable("the child could not be registered (process-tree tracking)")
    try:
        os.write(w, b"1")                # registered: release the payload
    finally:
        os.close(w)
    return p, None


# JV-REL-1054: argv = [fd, executable, payload argv...]
_POSIX_GATE = ("import os, sys\n"
               "fd = int(sys.argv[1])\n"
               "go = os.read(fd, 1)\n"
               "os.close(fd)\n"
               "if go != b'1':\n"
               "    os._exit(126)\n"
               "os.execv(sys.argv[2], sys.argv[3:])\n")


def _posix_resolve(name: str, env: Optional[Dict[str, str]], cwd: Optional[str]) -> str:
    """The executable the payload names, resolved the way Popen would (PATH of the child's env),
    so a missing program still raises FileNotFoundError in the caller, before any fork."""
    if os.sep in name:
        path = name if os.path.isabs(name) or not cwd else os.path.join(cwd, name)
        if not os.access(path, os.X_OK):
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", name)
        return name
    found = shutil.which(name, path=(env if env is not None else os.environ).get("PATH",
                                                                                os.defpath))
    if not found:
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", name)
    return found


def _limit_hits(rc: Optional[int], stderr: str, timed_out: bool) -> List[str]:
    hits = []
    if timed_out:
        hits.append("timeout (whole process tree killed)")
    if "MemoryError" in (stderr or ""):
        hits.append("memory")
    if os.name == "nt" and rc == _ERROR_NOT_ENOUGH_QUOTA:
        hits.append("cpu time or process quota")
    if os.name == "posix" and isinstance(rc, int) and rc < 0:
        sig = -rc
        if sig == getattr(signal, "SIGXCPU", -1):
            hits.append("cpu time")
        elif sig == getattr(signal, "SIGXFSZ", -1):
            hits.append("file size")
    return hits


def run(argv: List[str], cwd: Optional[str], timeout: float, env: Optional[Dict[str, str]],
        limits: Limits, output_cap: int) -> Dict[str, Any]:
    """Run to completion inside the limits; on timeout the whole tree is killed.
    Raises ContainmentUnavailable when the limits cannot be applied (nothing has run then)."""
    kw: Dict[str, Any] = dict(cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, errors="replace", shell=False)
    if env is not None:
        kw["env"] = env
    p, job = spawn(argv, limits, **kw)
    timed_out = False
    peak = None
    try:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(p, job)
            try:
                out, err = p.communicate(timeout=5)
            except subprocess.TimeoutExpired:   # pragma: no cover - pipes held by an escaped process
                out, err = "", ""
        if job is not None:
            peak = job.peak_memory()
    finally:
        if job is not None:
            job.kill()
            job.close()
        elif p.poll() is None:  # pragma: no cover
            _kill_tree(p, None)
    rc = None if timed_out else p.returncode
    err = "timeout" if timed_out and not err else (err or "")
    res: Dict[str, Any] = {"ok": (not timed_out) and rc == 0, "returncode": rc,
                           "stdout": (out or "")[-output_cap:], "stderr": err[-output_cap:],
                           "timed_out": timed_out, "containment": LABEL,
                           "limits": {k: v for k, v in asdict(limits).items()
                                      if os.name == "posix" or k not in ("file_size", "open_files")},
                           "limit_hit": _limit_hits(rc, err, timed_out),
                           "containment_denials": denials(err),
                           "containment_denials_source": DENIALS_SOURCE}
    if peak is not None:
        res["peak_process_memory"] = peak
    return res


def _kill_tree(p, job) -> None:
    if job is not None:
        job.kill()
        return
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (OSError, AttributeError):
        try:
            p.kill()
        except OSError:
            pass


# Long-running children (app_run): their job handles are kept here; closing one (or the daemon
# exiting) kills that server's whole tree. reap() drops jobs whose main process has exited.
_LIVE: Dict[int, Any] = {}


def spawn_server(argv: List[str], limits: Limits, **popen_kw: Any):
    reap()
    p, job = spawn(argv, limits, **popen_kw)
    _LIVE[p.pid] = (p, job)
    return p


def reap() -> None:
    for pid, (p, job) in list(_LIVE.items()):
        if p.poll() is not None:
            if job is not None:
                job.close()
            del _LIVE[pid]


def stop_server(pid: int) -> bool:
    """Kill a server started by spawn_server (whole tree) and release its job."""
    entry = _LIVE.pop(pid, None)
    if entry is None:
        return False
    p, job = entry
    if job is not None:
        job.kill()
        job.close()
    else:
        _kill_tree(p, None)
    try:
        p.wait(timeout=5)
    except Exception:
        pass
    return True
