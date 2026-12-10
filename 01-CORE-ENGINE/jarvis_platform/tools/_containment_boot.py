"""Child-side bootstrap for best-effort containment of model-written Python. NOT A SECURITY SANDBOX.

This file is never imported for its effect by the daemon (importing it does nothing); the host
(`tools.containment.python_argv`) starts it as a SCRIPT:

    <python> -I <this file> <config-json> [-m module | script] [args...]

`-I` (isolated mode, implies -E -s -P) keeps PYTHONPATH, the user site and the script directory off
sys.path, so this bootstrap uses the standard library only. Before any model-written code runs it:

  * replaces socket.socket / create_connection / getaddrinfo / gethostbyname* with versions that
    raise PermissionError("network disabled by JARVIS containment") (net = "none"), or, for
    app_run (net = "loopback-listen"), keeps sockets but allows only binding/resolving loopback;
  * installs a `sys.addaudithook` hook (hooks cannot be removed from Python code) that refuses:
      - open() for READING outside the read roots (the workspace root + the Python runtime's own
        directories: sys.prefix/base_prefix/exec_prefix and sys.path at bootstrap time),
      - open() for WRITING, and os.remove/rename/mkdir/rmdir/chmod/utime/truncate/link/symlink/
        shutil.rmtree, outside the write roots (the private per-run dir; for the approved pytest
        also the step's working directory inside the workspace),
      - Windows: _winapi.CreateFile (read or write, same rules as open), _winapi.CopyFile2 (the
        shutil.copy2 fast path), _winapi.CreateJunction outside the write roots; every
        _winapi.CreateNamedPipe; _winapi.OpenProcess of another process; _winapi.TerminateProcess
        of anything but the current-process pseudo-handle; any other _winapi event not listed
        as harmless (fail closed),
      - Windows registry: every winreg event that creates, sets, deletes, loads, saves, connects
        to a remote registry or changes reflection, and winreg.OpenKey with any access beyond
        KEY_READ; unknown winreg events are refused too (read-only queries stay allowed),
      - sqlite3.connect of ANY database, ":memory:" included (SQL "ATTACH DATABASE" and
        "VACUUM INTO" can create files anywhere and raise no audit event, so only a full refusal
        closes that), and sqlite3 extension loading,
      - os.listdir/os.scandir outside the read roots,
      - socket connect/sendto/bind and DNS lookups (except loopback bind/lookup for app_run),
      - starting processes (subprocess.Popen, os.system/exec*/spawn*/posix_spawn/fork,
        os.startfile, _winapi.CreateProcess, pty.spawn) -- a fresh interpreter would not carry
        this hook -- and os.kill/killpg of any other process,
      - ctypes.dlopen of a named library and ctypes.dlsym (direct native calls would bypass all of
        the above), and gc.get_objects/get_referrers/get_referents (they would hand model code
        the hook's own state);
  * then runs the target with runpy (`-m module` like `python -m`, or a script path).

Each refusal raises PermissionError mentioning "JARVIS containment" and writes one line starting
with "[JARVIS-CONTAINMENT] denied" to the stderr captured at bootstrap, so the run result can say
what was refused.

Hardening from REVIEW-P4-1210: re-entrancy is tracked per thread (a helper thread no longer makes
other threads' events skip the checks), a re-entrant event on the same thread is REFUSED rather
than skipped, path arguments are reduced to exact str before checking (str/bytes subclasses cannot
override the methods the check uses), and path resolution uses private copies of
ntpath/posixpath/genericpath taken at bootstrap, so model code that rebinds os.path.realpath,
ntpath.*, os.fspath or os.lstat does not change what the hook resolves.

WHAT THIS DOES NOT DO (honest limits): audit hooks are a debugging/auditing feature, not a
security boundary.
  * Native code that does not go through an audited CPython API (a compiled extension module
    already importable from site-packages, a bug in CPython, a memory-corruption trick) bypasses
    every check here. ctypes primitives on already-loaded objects (ctypes.memmove/cast,
    ctypes.pythonapi attribute access) are not audited; named-library loads and symbol lookups
    are refused, but writes into interpreter memory through objects already at hand are not.
  * Pure-Python introspection can still reach the hook's own state: frames are reachable through
    f_back (not audited) once model code holds any frame (tb_frame/gi_frame/sys._getframe are
    audited but allowed, because tracebacks and pytest need them), so a determined program can
    walk from a caught containment PermissionError into the hook's frames and change its closure
    state. This stops simple and accidental escapes, not a determined in-process adversary.
  * A path object whose __fspath__ answers differently on successive calls (CPython converts the
    path once before the audit event and the hook converts it again) is a check-then-use race,
    like a symlink swapped between the realpath check and the open; neither is prevented.
  * Not hooked: Windows _overlapped (e.g. ConnectEx on a raw socket; bind is refused unless
    loopback-listen), _winapi.CreateFileMapping/OpenFileMapping (named shared memory), _wmi
    queries, registry READS (OpenKey with KEY_READ, QueryValue, EnumKey...). On Linux, whether a
    direct _posixsubprocess.fork_exec call raises an audit event on 3.12 is UNVERIFIED (no Linux
    test was run); the event name is listed but may never fire.
  * Reads of the workspace root and of the Python installation are allowed.
Real isolation (WSL2/Docker/namespaces/seccomp) is a named resource gap.
"""
import json
import os
import runpy
import sys

MARK = "[JARVIS-CONTAINMENT] denied"
NET_MSG = "network disabled by JARVIS containment"
SQLITE_MSG = ("sqlite disabled inside JARVIS containment: ATTACH/VACUUM INTO could write outside "
              "the run dir")
_LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1", "ip6-localhost", "ip6-loopback"}

# Windows access masks (winnt.h). A CreateFile is a READ only when every requested access bit is
# in this set and the disposition is OPEN_EXISTING; anything else is checked as a write.
_FILE_READ_ONLY_ACCESS = (0x80000000 | 0x20000000 | 0x00000001 | 0x00000008 | 0x00000020 |
                          0x00000080 | 0x00020000 | 0x00100000)
_OPEN_EXISTING = 3
_FILE_FLAG_DELETE_ON_CLOSE = 0x04000000
# KEY_READ (0x20019) plus the WOW64 view selectors; any other bit makes OpenKey a write open.
_KEY_READ_ONLY_ACCESS = 0x20019 | 0x0100 | 0x0200
_WINREG_READ_EVENTS = frozenset({
    "winreg.OpenKey/result", "winreg.EnumKey", "winreg.EnumValue", "winreg.QueryInfoKey",
    "winreg.QueryValue", "winreg.QueryReflectionKey", "winreg.ExpandEnvironmentStrings",
    "winreg.PyHKEY.Detach"})
_WINAPI_HARMLESS = frozenset({"_winapi.CreatePipe"})


def _is_loopback_host(h):
    if isinstance(h, bytes):
        h = h.decode("ascii", "replace")
    if not isinstance(h, str):
        return False
    h = h.strip().lower().strip("[]")
    return h in _LOOPBACK_NAMES or h.startswith("127.")


def _addr_is_loopback(addr):
    return isinstance(addr, tuple) and len(addr) >= 1 and _is_loopback_host(addr[0])


def _private_path_module():
    """Fresh copies of genericpath + os.path's module (ntpath/posixpath), not in sys.modules.

    Every module they reference (os, sys, stat, ...) is replaced in the copies by a snapshot
    namespace of that module's attributes at bootstrap time, so later monkeypatching of the public
    modules by model code changes nothing the hook uses."""
    import importlib.util
    import types
    names = ("genericpath", os.path.__name__)
    saved = {n: sys.modules.get(n) for n in names}
    copies = {}
    try:
        for n in names:
            spec = importlib.util.find_spec(n)
            m = importlib.util.module_from_spec(spec)
            sys.modules[n] = m           # so the path module's "from genericpath import *" binds the copy
            spec.loader.exec_module(m)
            copies[n] = m
    finally:
        for n, v in saved.items():
            if v is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = v
    mine = tuple(copies.values())
    snaps = {}
    for m in mine:
        for k, v in list(vars(m).items()):
            if isinstance(v, types.ModuleType) and not any(v is c for c in mine):
                if id(v) not in snaps:
                    snaps[id(v)] = types.SimpleNamespace(**vars(v))
                setattr(m, k, snaps[id(v)])
    return copies[os.path.__name__]


def make_hook(cfg, err=None):
    """Build the audit hook for `cfg` WITHOUT installing it (install() adds it; tests call it).

    Returns (hook, deny). `err` is the stream refusals are reported on; it is captured here, so
    model code that later replaces sys.stderr cannot hide or hijack the refusal lines. All state
    the hook uses lives in this closure (nothing is read from module globals at check time)."""
    import _thread
    err = sys.stderr if err is None else err
    P = _private_path_module()
    realpath, normcase, dirname = P.realpath, P.normcase, P.dirname
    fspath = os.fspath
    sep = os.sep
    fs_enc, fs_err = sys.getfilesystemencoding(), sys.getfilesystemencodeerrors()
    get_ident = _thread.get_ident
    str_copy, bytes_decode = str.__str__, bytes.decode
    PermErr = PermissionError

    def deny(kind, detail):
        try:
            err.write(f"{MARK} {kind}: {detail}\n")
            err.flush()
        except Exception:
            pass
        if kind == "network":
            raise PermErr(f"{NET_MSG} ({detail})")
        if kind == "sqlite":
            raise PermErr(SQLITE_MSG)
        raise PermErr(f"{kind} refused by JARVIS containment: {detail}")

    def exact(p):
        # Reduce a path argument to an EXACT str. A str/bytes subclass could override the methods
        # realpath/normcase call; a non-str path object's __fspath__ runs model code, and any audit
        # event it raises is refused as re-entrant (see hook()).
        # Types are tested with type()/issubclass, never isinstance(), which a fake __class__
        # property could answer.
        if not issubclass(type(p), (str, bytes)):
            p = fspath(p)
        if issubclass(type(p), bytes):
            return bytes_decode(p, fs_enc, fs_err)
        if issubclass(type(p), str):
            return str_copy(p)
        raise TypeError("path must be str, bytes or os.PathLike")

    def norm(p):
        return normcase(realpath(exact(p)))

    def roots(paths):
        out = []
        for p in paths:
            try:
                r = norm(p)
            except (TypeError, ValueError, OSError):
                continue
            if dirname(r) == r:      # never allow a whole filesystem root
                continue
            out.append(r.rstrip("\\/"))
        return tuple(sorted(set(out)))

    def within(full, rts):
        for r in rts:
            if full == r or full.startswith(r + sep):
                return True
        return False

    read_cfg = list(cfg.get("read", []))
    write_cfg = list(cfg.get("write", []))
    net = cfg.get("net", "none")
    runtime = [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
               dirname(sys.executable)] + [p for p in sys.path if p and P.isabs(p)]
    write_roots = roots(write_cfg)
    # this bootstrap file itself (exactly that file) so tracebacks can show its source lines
    read_roots = roots(read_cfg + runtime + [P.abspath(__file__)]) + write_roots
    devnull = norm(os.devnull)
    my_pid = os.getpid()
    # Re-entrancy is tracked PER THREAD (REVIEW-P4-1210 #1). The old shared flag let a second
    # thread's events skip every check while any thread was inside the hook. Only the thread that
    # is itself inside the hook is marked, and a re-entrant event on that thread is not skipped:
    # it is REFUSED (the hook's own helpers raise no audit events, measured on 3.12; the only way
    # to re-enter is model code run from inside the hook, e.g. a path object's __fspath__).
    in_hook = set()

    def check_path(p, write, what):
        # a file descriptor (exact int/bool only: an object with a fake __class__ of int must not
        # skip the check)
        if p is None or type(p) is int or type(p) is bool:
            return
        full = norm(p)
        if full == devnull:
            return
        if write:
            if not within(full, write_roots):
                deny("write outside the private run dir", f"{what} {full}")
        elif not within(full, read_roots):
            deny("read outside the workspace", f"{what} {full}")

    wflags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
    path_mut1 = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime",
                 "os.truncate", "shutil.rmtree", "os.chflags", "os.lchflags", "os.setxattr",
                 "os.removexattr"}
    path_mut2 = {"os.rename", "os.link"}
    spawn = {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
             "os.forkpty", "os.startfile", "_winapi.CreateProcess", "pty.spawn",
             "_posixsubprocess.fork_exec"}
    introspect = {"gc.get_objects", "gc.get_referrers", "gc.get_referents"}

    def hook(event, args):
        tid = get_ident()
        if tid in in_hook:
            # same thread, re-entered from code run inside the hook: refuse, never skip
            deny("re-entrant audit event inside the containment hook", event)
        in_hook.add(tid)
        try:
            _hook(event, args)
        finally:
            in_hook.discard(tid)

    def _hook(event, args):
        if event == "open":
            path, mode, flags = (tuple(args) + (None, None, None))[:3]
            write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                    (isinstance(flags, int) and bool(flags & wflags))
            check_path(path, write, "open")
        elif event in ("os.listdir", "os.scandir"):
            p = args[0] if args else None
            check_path("." if p is None else p, False, event)
        elif event in path_mut1:
            if args:
                check_path(args[0], True, event)
        elif event in path_mut2:
            check_path(args[0], True, event)
            check_path(args[1], True, event)
        elif event == "os.symlink":
            check_path(args[1], True, event)
        elif event in spawn:
            deny("process start", event)
        elif event in ("os.kill", "os.killpg"):
            if not args or args[0] != my_pid:
                deny("signal to another process", f"{event} {args[0] if args else ''}")
        elif event == "ctypes.dlopen":
            if args and args[0] is not None:
                deny("native library load", f"{args[0]}")
        elif event in ("ctypes.dlsym", "ctypes.dlsym/handle"):
            deny("native symbol lookup", f"{args[1] if len(args) > 1 else ''}")
        elif event in introspect:
            deny("object introspection", event)
        elif event.startswith("sqlite3."):
            # connect (any database, ":memory:" included), enable_load_extension, load_extension;
            # "sqlite3.connect/handle" only follows a connect that was already refused.
            deny("sqlite", event)
        elif event.startswith("_winapi."):
            _winapi_event(event, args)
        elif event.startswith("winreg."):
            _winreg_event(event, args)
        elif event == "socket.connect":
            deny("network", f"connect {args[1] if len(args) > 1 else ''}")
        elif event in ("socket.sendto", "socket.sendmsg"):
            deny("network", event)
        elif event == "socket.bind":
            addr = args[1] if len(args) > 1 else None
            if net != "loopback-listen" or not _addr_is_loopback(addr):
                deny("network", f"bind {addr}")
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex",
                       "socket.gethostbyaddr", "socket.getnameinfo"):
            host = args[0] if args else None
            if event == "socket.getnameinfo" and isinstance(host, tuple):
                host = host[0] if host else None
            if net != "loopback-listen" or not _is_loopback_host(host):
                deny("network", f"{event} {host}")

    def _winapi_event(event, args):
        if event == "_winapi.CreateFile":
            name, access, _share, disp, flags = (tuple(args) + (None,) * 5)[:5]
            read_only = (isinstance(access, int) and not (access & ~_FILE_READ_ONLY_ACCESS)
                         and disp == _OPEN_EXISTING
                         and isinstance(flags, int) and not (flags & _FILE_FLAG_DELETE_ON_CLOSE))
            if name is None:
                deny("write outside the private run dir", f"{event} (no path)")
            check_path(name, not read_only, event)
        elif event == "_winapi.CopyFile2":
            if len(args) < 2:
                deny("write outside the private run dir", f"{event} (no paths)")
            check_path(args[0], False, event)
            check_path(args[1], True, event)
        elif event == "_winapi.CreateJunction":
            if len(args) < 2:
                deny("write outside the private run dir", f"{event} (no paths)")
            check_path(args[0], True, event)
            check_path(args[1], True, event)
        elif event == "_winapi.CreateProcess":
            deny("process start", event)
        elif event == "_winapi.OpenProcess":
            if not args or args[0] != my_pid:
                deny("access to another process", f"{event} {args[0] if args else ''}")
        elif event == "_winapi.TerminateProcess":
            h = args[0] if args else None
            if not (isinstance(h, int) and h in (-1, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF)):
                deny("signal to another process", f"{event} {h}")
        elif event == "_winapi.CreateNamedPipe":
            deny("named pipe", f"{event} {args[0] if args else ''}")
        elif event not in _WINAPI_HARMLESS:
            deny("unlisted Windows API", event)

    def _winreg_event(event, args):
        if event == "winreg.OpenKey":
            access = args[2] if len(args) > 2 else None
            if not isinstance(access, int) or access & ~_KEY_READ_ONLY_ACCESS:
                deny("registry write", f"{event} access={access!r}")
        elif event not in _WINREG_READ_EVENTS:
            # CreateKey, SetValue, DeleteKey, DeleteValue, LoadKey, SaveKey, ConnectRegistry,
            # Disable/EnableReflectionKey, and anything unknown: fail closed
            deny("registry write", event)

    return hook, deny


def install(cfg):
    hook, deny = make_hook(cfg)
    net = cfg.get("net", "none")
    import socket as _socket_mod
    if net == "none":
        class _NoSocket(_socket_mod.socket):
            def __init__(self, *a, **k):
                deny("network", "socket.socket")

        def _refuse(*a, **k):
            deny("network", "name/connection lookup")

        _socket_mod.socket = _NoSocket
        for name in ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex",
                     "gethostbyaddr", "socketpair", "create_server"):
            if hasattr(_socket_mod, name):
                setattr(_socket_mod, name, _refuse)
    sys.addaudithook(hook)


def main():
    if len(sys.argv) < 3:
        sys.stderr.write("JARVIS containment bootstrap: missing config/target\n")
        raise SystemExit(2)
    cfg = json.loads(sys.argv[1])
    rest = sys.argv[2:]
    extra_path = cfg.get("syspath0")
    install(cfg)
    if rest[0] == "-m":
        if len(rest) < 2:
            raise SystemExit(2)
        sys.argv = [rest[1]] + rest[2:]
        runpy.run_module(rest[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(rest)
        if extra_path:
            sys.path.insert(0, extra_path)
        runpy.run_path(rest[0], run_name="__main__")


if __name__ == "__main__":
    main()
