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
      - os.listdir/os.scandir outside the read roots,
      - socket connect/sendto/bind and DNS lookups (except loopback bind/lookup for app_run),
      - starting processes (subprocess.Popen, os.system/exec*/spawn*/posix_spawn/fork,
        os.startfile, _winapi.CreateProcess, pty.spawn) -- a fresh interpreter would not carry
        this hook -- and os.kill/killpg of any other process,
      - ctypes.dlopen of a named library and ctypes.dlsym (direct native calls would bypass all of
        the above);
  * then runs the target with runpy (`-m module` like `python -m`, or a script path).

Each refusal raises PermissionError mentioning "JARVIS containment" and writes one line starting
with "[JARVIS-CONTAINMENT] denied" to stderr, so the run result can say what was refused.

WHAT THIS DOES NOT DO (honest limits): audit hooks are a debugging/auditing feature, not a
security boundary. Native code that does not go through an audited CPython API (a compiled
extension module already importable from site-packages, a bug in CPython, a memory-corruption
trick) bypasses every check here. Reads of the workspace root and of the Python installation are
allowed. Check-then-use races (a symlink swapped between the realpath check and the open) are not
prevented. Real isolation (WSL2/Docker/namespaces/seccomp) is a named resource gap.
"""
import json
import os
import runpy
import sys

MARK = "[JARVIS-CONTAINMENT] denied"
NET_MSG = "network disabled by JARVIS containment"
_LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1", "ip6-localhost", "ip6-loopback"}


def _norm(p):
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    p = os.fspath(p)
    return os.path.normcase(os.path.realpath(p))


def _roots(paths):
    out = []
    for p in paths:
        try:
            r = _norm(p)
        except (TypeError, ValueError, OSError):
            continue
        if os.path.dirname(r) == r:      # never allow a whole filesystem root
            continue
        out.append(r.rstrip("\\/"))
    return tuple(sorted(set(out)))


def _within(full, roots):
    for r in roots:
        if full == r or full.startswith(r + os.sep):
            return True
    return False


def _is_loopback_host(h):
    if isinstance(h, bytes):
        h = h.decode("ascii", "replace")
    if not isinstance(h, str):
        return False
    h = h.strip().lower().strip("[]")
    return h in _LOOPBACK_NAMES or h.startswith("127.")


def _addr_is_loopback(addr):
    return isinstance(addr, tuple) and len(addr) >= 1 and _is_loopback_host(addr[0])


def install(cfg):
    read_cfg = list(cfg.get("read", []))
    write_cfg = list(cfg.get("write", []))
    net = cfg.get("net", "none")
    runtime = [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
               os.path.dirname(sys.executable)] + [p for p in sys.path if p and os.path.isabs(p)]
    write_roots = _roots(write_cfg)
    # this bootstrap file itself (exactly that file) so tracebacks can show its source lines
    read_roots = _roots(read_cfg + runtime + [os.path.abspath(__file__)]) + write_roots
    devnull = _norm(os.devnull)
    my_pid = os.getpid()
    state = {"busy": False}

    def deny(kind, detail):
        try:
            sys.stderr.write(f"{MARK} {kind}: {detail}\n")
            sys.stderr.flush()
        except Exception:
            pass
        if kind == "network":
            raise PermissionError(f"{NET_MSG} ({detail})")
        raise PermissionError(f"{kind} refused by JARVIS containment: {detail}")

    def check_path(p, write, what):
        if p is None or isinstance(p, int):
            return
        full = _norm(p)
        if full == devnull:
            return
        if write:
            if not _within(full, write_roots):
                deny("write outside the private run dir", f"{what} {full}")
        elif not _within(full, read_roots):
            deny("read outside the workspace", f"{what} {full}")

    wflags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
    path_mut1 = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime",
                 "os.truncate", "shutil.rmtree", "os.chflags", "os.lchflags", "os.setxattr",
                 "os.removexattr"}
    path_mut2 = {"os.rename", "os.link"}
    spawn = {"subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork",
             "os.forkpty", "os.startfile", "_winapi.CreateProcess", "pty.spawn",
             "_posixsubprocess.fork_exec"}

    def hook(event, args):
        if state["busy"]:
            return
        state["busy"] = True
        try:
            _hook(event, args)
        finally:
            state["busy"] = False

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
