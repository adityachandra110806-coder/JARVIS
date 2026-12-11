"""Best-effort containment for model-written code. NOT A SECURITY SANDBOX.

PLAIN STATEMENT (owner Decision 14, 2026-12-10): Python audit-hook containment is
defence-in-depth, NOT a security boundary; code in the same process can bypass it. The Windows
Job Object limits process count/memory only. A real boundary needs OS-level isolation (see
OS-SANDBOX-DESIGN-1210.md in the 2026-12-10 audit folder: a recommendation, nothing is built).
Nothing below enforces safety on its own; the tier-3 human approval gate is the real control.

Used by code_run / code_fix_loop / app_test / app_test_bound / app_run and the approved
(terminal_admin, tier 3) `python -m pytest`. Two layers, both best-effort:

1. OS resource limits on the child process TREE (fail closed):
   * Windows: the child is created suspended, put in a Job Object (kernel32 CreateJobObjectW +
     SetInformationJobObject JOBOBJECT_EXTENDED_LIMIT_INFORMATION: per-process memory limit,
     active-process limit, per-process user-mode CPU time limit, KILL_ON_JOB_CLOSE), then resumed.
     On timeout the job is terminated, and the job handle is closed when the run ends, so the
     whole tree dies. Windows gets no file-size or open-files limit.
   * POSIX: resource.setrlimit in preexec_fn (RLIMIT_AS, RLIMIT_CPU, RLIMIT_NPROC, RLIMIT_FSIZE,
     RLIMIT_NOFILE) plus setsid; on timeout the process group is killed. A grandchild that calls
     setsid itself escapes the group kill (but spawning is refused by layer 2 for Python children).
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

Every result carries "containment": LABEL. Real isolation (OS level: restricted token/AppContainer,
WSL2/Docker or a VM) is a named resource gap, compared in OS-SANDBOX-DESIGN-1210.md.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

LABEL = "best-effort, NOT a security sandbox"
DISABLED_LABEL = "DISABLED by trusted wiring (containment=False): no limits, no policy"
BOOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_containment_boot.py")
MARK = "[JARVIS-CONTAINMENT] denied"


class ContainmentUnavailable(RuntimeError):
    """The OS limits could not be applied: the caller must refuse to run (fail closed)."""


@dataclass(frozen=True)
class Limits:
    memory_bytes: int = 512 * 1024 * 1024     # per process (Windows job / POSIX RLIMIT_AS)
    cpu_seconds: Optional[int] = 20           # per process user CPU (None = no CPU limit)
    max_processes: int = 8                    # Windows: active processes in the job; POSIX: RLIMIT_NPROC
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
    them (the workspace's .jarvis_runs: a run cannot read other runs' private dirs)."""
    if net not in ("none", "loopback-listen"):
        raise ValueError("net must be 'none' or 'loopback-listen'")
    cfg: Dict[str, Any] = {"read": list(read_roots), "write": list(write_roots), "net": net}
    if syspath0:
        cfg["syspath0"] = syspath0
    if read_exclude:
        cfg["read_exclude"] = list(read_exclude)
    return [sys.executable, "-I", BOOT, json.dumps(cfg, separators=(",", ":"))] + list(target)


def denials(stderr: str) -> List[str]:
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
    """One Windows Job Object holding a child tree. close() kills every process still in it."""

    def __init__(self, limits: Limits):
        ctypes, k32, _nt, EXT = _win()
        self._k32 = k32
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ContainmentUnavailable(f"CreateJobObjectW failed (winerror {ctypes.get_last_error()})")
        info = EXT()
        flags = (_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_PROCESS_MEMORY |
                 _JOB_OBJECT_LIMIT_ACTIVE_PROCESS | _JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION)
        if limits.cpu_seconds:
            flags |= _JOB_OBJECT_LIMIT_PROCESS_TIME
            info.BasicLimitInformation.PerProcessUserTimeLimit = int(limits.cpu_seconds) * 10_000_000
        info.BasicLimitInformation.LimitFlags = flags
        info.BasicLimitInformation.ActiveProcessLimit = int(limits.max_processes)
        info.ProcessMemoryLimit = int(limits.memory_bytes)
        if not k32.SetInformationJobObject(self.handle, _JobObjectExtendedLimitInformation,
                                           ctypes.byref(info), ctypes.sizeof(info)):
            err = ctypes.get_last_error()
            self.close()
            raise ContainmentUnavailable(f"SetInformationJobObject failed (winerror {err})")
        self._EXT, self._ctypes = EXT, ctypes

    def adopt_suspended(self, pid: int) -> None:
        """Assign a CREATE_SUSPENDED process to the job, then resume it."""
        ctypes, k32, ntdll, _ = _win()
        h = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME |
                            _PROCESS_QUERY_LIMITED, False, pid)
        if not h:
            raise ContainmentUnavailable(f"OpenProcess failed (winerror {ctypes.get_last_error()})")
        try:
            if not k32.AssignProcessToJobObject(self.handle, h):
                raise ContainmentUnavailable(
                    f"AssignProcessToJobObject failed (winerror {ctypes.get_last_error()})")
            status = ntdll.NtResumeProcess(h)
            if status != 0:
                raise ContainmentUnavailable(f"NtResumeProcess failed (status {status & 0xFFFFFFFF:#x})")
        finally:
            k32.CloseHandle(h)

    def peak_memory(self) -> Optional[int]:
        if not self.handle:
            return None
        info = self._EXT()
        ok = self._k32.QueryInformationJobObject(self.handle, _JobObjectExtendedLimitInformation,
                                                 self._ctypes.byref(info), self._ctypes.sizeof(info), None)
        return int(info.PeakProcessMemoryUsed) if ok else None

    def kill(self) -> None:
        if self.handle:
            self._k32.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            self._k32.CloseHandle(self.handle)   # KILL_ON_JOB_CLOSE: anything left dies here
            self.handle = None


# ------------------------------------------------------------------ POSIX rlimits (layer 1)
def posix_preexec(limits: Limits):
    """preexec_fn applying rlimits; it RAISES on failure, which makes Popen fail (fail closed)."""
    import resource

    def apply() -> None:
        pairs = [(resource.RLIMIT_AS, limits.memory_bytes), (resource.RLIMIT_FSIZE, limits.file_size),
                 (resource.RLIMIT_NOFILE, limits.open_files),
                 (getattr(resource, "RLIMIT_NPROC", None), limits.max_processes)]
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


def spawn(argv: List[str], limits: Limits, **popen_kw: Any):
    """Popen inside the limits. Returns (proc, job_or_None). Raises ContainmentUnavailable."""
    _check_platform()
    if os.name == "nt":
        job = Job(limits)
        flags = popen_kw.pop("creationflags", 0) | CREATE_SUSPENDED
        try:
            p = subprocess.Popen(argv, creationflags=flags, **popen_kw)
        except Exception:
            job.close()
            raise
        try:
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
    try:
        p = subprocess.Popen(argv, preexec_fn=posix_preexec(limits), **popen_kw)
    except subprocess.SubprocessError as exc:
        raise ContainmentUnavailable(f"resource limits could not be applied: {exc}")
    return p, None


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
                           "containment_denials": denials(err)}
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
