"""Child-side bootstrap: Python audit-hook policy for model-written code. NOT A SECURITY BOUNDARY.

READ THIS FIRST (owner Decision 14, 2026-12-10): Python audit-hook containment is
defence-in-depth, NOT a security boundary; code in the same process can bypass it. The Windows
Job Object (tools/containment.py) limits process count/memory only. A real boundary needs OS-level
isolation (see OS-SANDBOX-DESIGN-1210.md in the 2026-12-10 audit folder; nothing there is built).

This file is never imported for its effect by the daemon (importing it does nothing); the host
(`tools.containment.python_argv`) starts it as a SCRIPT:

    <python> -I <this file> <config-json> [-m module | script] [args...]

`-I` (isolated mode, implies -E -s -P) keeps PYTHONPATH, the user site and the script directory off
sys.path, so this bootstrap uses the standard library only. Before any model-written code runs it:

  * replaces socket.socket / create_connection / getaddrinfo / gethostbyname* with versions that
    raise PermissionError("network disabled by JARVIS containment") (net = "none"), or, for
    app_run (net = "loopback-listen"), keeps sockets but allows only binding/resolving loopback;
  * installs a `sys.addaudithook` hook (hooks cannot be removed from Python code). The hook is
    DENY-BY-DEFAULT (REVIEW-FIX-P4-a4763ac #5): an audit event is allowed only if it is in the
    explicit allowlist `_ALLOWED_EVENTS` (pure-Python work: import, exec/compile, marshal for .pyc,
    threads, time.sleep, chdir/putenv, glob/tempfile/shutil wrappers whose real file operations
    raise their own checked events, ...) or is one of the CHECKED events below; every other event,
    including any future CPython event, is refused. Checked events:
      - open() / os.open for READING outside the read roots (the workspace root + the Python
        runtime's own directories: sys.prefix/base_prefix/exec_prefix and sys.path at bootstrap);
      - open() / os.open for WRITING outside the write roots (the private per-run dir; for the
        approved pytest also the step's working directory inside the workspace). An open is a
        write if its mode has w/a/x/+ or if its flags carry ANY bit outside a known read-only set,
        so os.O_TEMPORARY (delete on close) and O_SHORT_LIVED count as writes (#3);
      - os.remove/rename/mkdir/rmdir/chmod/chown/utime/truncate/link/xattr writes and
        shutil.rmtree outside the write roots; os.listdir/scandir/getxattr/listxattr/fwalk outside
        the read roots. A dir_fd argument is resolved against that directory (POSIX:
        /proc/self/fd/N; unresolvable -> refused); on POSIX a RELATIVE os.open for writing is
        refused (its audit event does not carry dir_fd) and a relative read with ".." is refused
        (#6);
      - os.symlink: refused outright (a dangling link inside the run dir could point anywhere);
      - import: ctypes/_ctypes (and the CPython test/subinterpreter extension modules) are refused
        by name and by file name, and a NATIVE extension module (.pyd/.so/.dll: the "import" event
        that carries a file name) loads only from the Python installation, never from a write
        root, the workspace or the temp directory (#1, #4);
      - every ctypes.* event (dlopen, dlsym, call_function, cdata, addressof, string_at, ...)
        refused (#1); mmap.__new__ refused (named shared memory, tagname is not in the event) (#5);
      - process start (subprocess.Popen, os.system/exec*/spawn*/posix_spawn/fork, os.startfile,
        _winapi.CreateProcess, pty.spawn) and os.kill/killpg of any other process;
      - Windows: _winapi.CreateFile (same rules as open), CopyFile2, CreateJunction outside the
        write roots; CreateNamedPipe; OpenProcess of another process; TerminateProcess of anything
        but the current-process pseudo-handle; any other _winapi event (fail closed);
      - Windows registry: every winreg event that creates, sets, deletes, loads, saves, connects
        or changes reflection, and winreg.OpenKey with access beyond KEY_READ;
      - sqlite3.connect of ANY database (":memory:" included) and sqlite3 extension loading;
      - socket connect/sendto/sendmsg/bind and DNS lookups (except loopback for app_run);
      - introspection that hands out live interpreter state: gc.get_objects/get_referrers/
        get_referents, sys.settrace/setprofile (a trace function receives the hook's frames),
        sys._current_frames/_current_exceptions, sys.monitoring callbacks, sys.addaudithook,
        code.__new__ (hand-built bytecode), object.__setattr__/__delattr__ that replaces any
        function's __code__ or the __defaults__/__kwdefaults__/__globals__ of the hook's own
        functions, subinterpreter creation;
  * then runs the target with runpy (`-m module` like `python -m`, or a script path).

Each refusal raises PermissionError (ImportError for a refused import or native extension load)
mentioning "JARVIS containment" and writes one line starting
with "[JARVIS-CONTAINMENT] denied" to the stderr captured at bootstrap.

How the hook protects its own policy (REVIEW-FIX-P4-a4763ac #2): the policy was in closure cells,
and `cell.cell_contents = ...` is a write that raises no audit event, so a 15-line program could
walk a caught refusal's traceback into the hook's frames and empty the roots. Now:
  * the hook and its helpers are NOT closures and read NO globals or builtins: each is rebuilt by
    `_seal()` as a function whose globals are `{"__builtins__": {}}`, whose only inputs are its
    arguments and ONE positional default, an immutable tuple (strings, ints, tuples, frozensets,
    builtin functions and other sealed functions). There is no cell, no kw-default dict and no
    module dict for model code to rewrite; replacing any function's __code__, or a sealed
    function's __defaults__/__kwdefaults__, raises object.__setattr__/__delattr__, which is
    refused (namedtuple's own __new__.__defaults__ assignment stays allowed). Patching the
    `builtins` module or os/ntpath/posixpath changes nothing the hook uses;
  * path resolution uses only C functions captured at bootstrap (nt._getfullpathname /
    _getfinalpathname, os.lstat/readlink), not the Python ntpath/posixpath code whose module
    globals were reachable through `realpath.__globals__`;
  * a refusal is raised from the hook frame itself with `from None`, outside any except block, so
    its traceback carries only that frame (whose locals are the immutable tuple, the per-thread
    in-hook set and the event arguments);
  * the only mutable objects reachable from a hook frame are the per-thread in-hook set (adding
    ids only causes refusals; removing one only re-enables normal checks for nested events) and
    the stderr object refusals are reported to (model code could close it: refusals still raise).

WHAT THIS DOES NOT DO (honest limits; this is defence-in-depth, not a boundary):
  * Native code that does not go through an audited CPython API, a CPython bug or a
    memory-corruption trick bypasses every check here. In particular a code object with
    hand-crafted bytecode can still be produced with marshal.loads (allowed: imports need it for
    .pyc files) or by writing a .pyc into the run dir and importing it; malicious bytecode can
    corrupt interpreter memory and switch the hook off. code.__new__ is refused, marshal is not.
  * Hook frames stay READABLE (tb_frame/f_back/f_locals are needed by tracebacks, logging and
    pytest); model code can read the policy (roots, flags), it can no longer rewrite it through
    the paths above. On Python 3.13+ (PEP 667, write-through f_locals) this must be re-reviewed.
  * A path object whose __fspath__ answers differently on successive calls, or a symlink/junction
    swapped between the check and the open, is a check-then-use race; neither is prevented.
  * Not hooked because CPython raises no audit event: _overlapped (ConnectEx on a raw socket),
    _winapi.CreateFileMapping/OpenFileMapping, _wmi queries, registry READS (OpenKey with KEY_READ,
    QueryValue, EnumKey). On Linux, whether a direct _posixsubprocess.fork_exec raises an audit
    event on 3.12 is UNVERIFIED (no Linux run); the name is refused if it fires.
  * A read-only os.open of a relative path through dir_fd on POSIX is checked against the cwd,
    not the directory (its event does not carry dir_fd); ".." in such a path is refused.
  * Reads of the workspace root and of the Python installation are allowed.
"""
import json
import os
import runpy
import sys

MARK = "[JARVIS-CONTAINMENT] denied"
NET_MSG = "network disabled by JARVIS containment"
SQLITE_MSG = ("sqlite disabled inside JARVIS containment: ATTACH/VACUUM INTO could write outside "
              "the run dir")
_LOOPBACK_NAMES = frozenset({"localhost", "127.0.0.1", "::1", "ip6-localhost", "ip6-loopback"})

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

# os.open flag bits that do not modify, create or delete anything. ANY other bit (O_WRONLY,
# O_RDWR, O_APPEND, O_CREAT, O_TRUNC, O_EXCL, O_TEMPORARY, O_SHORT_LIVED, ...) makes the open a
# write (REVIEW-FIX-P4-a4763ac #3).
_READ_ONLY_OPEN_FLAG_NAMES = ("O_RDONLY", "O_BINARY", "O_TEXT", "O_NOINHERIT", "O_SEQUENTIAL",
                              "O_RANDOM", "O_CLOEXEC", "O_NONBLOCK", "O_NDELAY", "O_NOCTTY",
                              "O_NOFOLLOW", "O_DIRECTORY", "O_LARGEFILE", "O_PATH", "O_NOATIME",
                              "O_RSYNC")

# Deny-by-default (REVIEW-FIX-P4-a4763ac #5): events allowed WITHOUT a check. Verified against
# the containment tests, the approved pytest runs and the simulator; everything not here and not
# checked in _t_check is refused.
_ALLOWED_EVENTS = frozenset({
    "exec", "compile", "marshal.loads", "marshal.load", "marshal.dumps",
    "builtins.id", "builtins.input", "builtins.input/result",
    "sys._getframe", "sys._getframemodulename", "sys.excepthook", "sys.unraisablehook",
    "sys.set_asyncgen_hooks_firstiter", "sys.set_asyncgen_hooks_finalizer",
    "cpython._PySys_ClearAuditHooks", "cpython.run_command", "cpython.run_file",
    "cpython.run_module", "cpython.run_startup", "cpython.run_stdin",
    "cpython.run_interactivehook",
    "object.__getattr__",                  # tb_frame/f_code/gi_frame/__defaults__ reads: tracebacks
    "_thread.start_new_thread", "time.sleep",
    "os.chdir", "os.putenv", "os.unsetenv", "os.lockf",
    "glob.glob", "glob.glob/2", "pathlib.Path.glob", "pathlib.Path.rglob", "tempfile.mkstemp", "tempfile.mkdtemp",
    "shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.move",
    "shutil.chown", "shutil.make_archive", "shutil.unpack_archive",
    "array.__new__", "function.__new__", "pickle.find_class",
    "socket.__new__", "socket.gethostname", "socket.getservbyname", "socket.getservbyport",
    "msvcrt.get_osfhandle", "msvcrt.open_osfhandle", "msvcrt.locking",
    "fcntl.fcntl", "fcntl.flock", "fcntl.lockf",
})
# object.__setattr__/__delattr__ of these names is refused (a function's code and state).
_FUNCTION_STATE_ATTRS = frozenset({"__code__", "__defaults__", "__kwdefaults__", "__globals__",
                                   "__closure__", "__builtins__"})
# Module names refused at the "import" event: ctypes would call any native function (#1); the
# CPython test modules expose raw-memory helpers; subinterpreters start without this hook.
_BANNED_MODULES = frozenset({
    "ctypes", "_ctypes", "_ctypes_test", "_testcapi", "_testinternalcapi", "_testbuffer",
    "_testmultiphase", "_testsinglephase", "_testimportmultiple", "_testclinic",
    "_testclinic_limited", "_testlimitedcapi", "_xxsubinterpreters", "_xxinterpchannels",
    "_xxinterpqueues", "_interpreters", "_interpchannels", "_interpqueues", "_xxtestfuzz"})


# ---------------------------------------------------------------------------------------------
# Templates. Each is re-created by _seal() with globals {"__builtins__": {}} and ONE positional
# default (an immutable tuple). They must not read any global or builtin name: everything they
# need is in that tuple (tests/platform/tools1 checks the bytecode for LOAD_GLOBAL/LOAD_DEREF).
# They RETURN a refusal (kind, detail) or None; only _t_hook / _t_deny raise.
# ---------------------------------------------------------------------------------------------
def _t_exact(p, K):
    # Reduce a path argument to an EXACT str. A str/bytes subclass could override the methods the
    # check uses; a non-str path object's __fspath__ runs model code (any audit event it raises is
    # refused as re-entrant). type()/issubclass, never isinstance() (a fake __class__ answers it).
    fspath, bdecode, scopy, enc, errs, type_, issub, str_t, bytes_t, TypeErr = K
    if not issub(type_(p), (str_t, bytes_t)):
        p = fspath(p)
    if issub(type_(p), bytes_t):
        return bdecode(p, enc, errs)
    if issub(type_(p), str_t):
        return scopy(p)
    raise TypeErr("path must be str, bytes or os.PathLike")


def _t_resolve_nt(path, base, K):
    # realpath + normcase from C functions only. Returns None when the path exists but cannot be
    # resolved (dangling link, device, no access) or is malformed: the caller refuses it.
    fullpath, finalpath, lstat, OSErr, ValErr = K
    if base is not None:
        return None
    try:
        cur = fullpath(path)
    except (OSErr, ValErr):
        return None
    tail = ""
    n = 0
    while True:
        n += 1
        if n > 4096:
            return None
        try:
            r = finalpath(cur)
            break
        except (OSErr, ValErr):
            pass
        try:
            lstat(cur)
            return None
        except (OSErr, ValErr):
            pass
        i = cur.rfind("\\")
        if i < 0:
            return None
        head = cur[:i]
        name = cur[i + 1:]
        if head[1:] == ":" and head[:1] != "":
            head = head + "\\"
        if head == cur or name == "":
            return None
        tail = name if tail == "" else name + "\\" + tail
        cur = head
    if r.startswith("\\\\?\\UNC\\"):
        r = "\\\\" + r[8:]
    elif r.startswith("\\\\?\\"):
        r = r[4:]
    if tail != "":
        r = (r if r.endswith("\\") else r + "\\") + tail
    return r.replace("/", "\\").lower()


def _t_resolve_posix(path, base, K):
    # realpath from C functions only (os.lstat/readlink). base = directory a dir_fd points at.
    getcwd, lstat, readlink, islnk, OSErr, ValErr = K
    if not path.startswith("/"):
        if base is None:
            try:
                base = getcwd()
            except (OSErr, ValErr):
                return None
        path = base + "/" + path
    todo = path.split("/")[::-1]
    res = ""
    hops = 0
    missing = False
    while todo:
        name = todo.pop()
        if name == "" or name == ".":
            continue
        if name == "..":
            res = res[:res.rfind("/")] if res else ""
            continue
        cand = res + "/" + name
        if missing:
            res = cand
            continue
        try:
            st = lstat(cand)
        except (OSErr, ValErr):
            missing = True
            res = cand
            continue
        if islnk(st.st_mode):
            hops += 1
            if hops > 40:
                return None
            try:
                tgt = readlink(cand)
            except (OSErr, ValErr):
                return None
            if tgt.startswith("/"):
                res = ""
            todo.extend(tgt.split("/")[::-1])
        else:
            res = cand
    return res if res else "/"


def _t_fdpath_posix(fd, K):
    readlink, OSErr, ValErr = K
    try:
        p = readlink("/proc/self/fd/%d" % fd)
    except (OSErr, ValErr):
        return None
    return p if p.startswith("/") else None


def _t_fdpath_none(fd, K):
    return None


def _t_is_devnull(e, K):
    names, fullpath, OSErr, ValErr = K
    if e.lower() in names:
        return True
    if fullpath is None:
        return False
    try:
        return fullpath(e).lower() in names
    except (OSErr, ValErr):
        return False


def _t_within(full, rts, K):
    sep = K[0]
    for r in rts:
        if full == r or full.startswith(r + sep):
            return True
    return False


def _t_check_path(p, write, what, dfd, P):
    exact, norm, is_devnull, within, fdpath, wr, rr, type_, int_t, bool_t = P
    if p is None or type_(p) is int_t or type_(p) is bool_t:
        return None                      # a file descriptor (exact int only; a fake class can't)
    kind = "write outside the private run dir" if write else "read outside the workspace"
    e = exact(p)
    if is_devnull(e):
        return None
    base = None
    if dfd is not None:
        if type_(dfd) is not int_t:
            return (kind, what + " " + e + " (dir_fd is not an int)")
        if dfd != -1:
            base = fdpath(dfd)
            if base is None:
                return (kind, what + " " + e + " (dir_fd cannot be resolved)")
    full = norm(e, base)
    if full is None:
        return (kind, what + " " + e + " (path cannot be resolved)")
    if write:
        if not within(full, wr):
            return (kind, what + " " + full)
    elif not within(full, rr):
        return (kind, what + " " + full)
    return None


def _t_is_loopback(h, K):
    names, type_, str_t, bytes_t = K
    if type_(h) is bytes_t:
        h = h.decode("ascii", "replace")
    if type_(h) is not str_t:
        return False
    h = h.strip().lower().strip("[]")
    return h in names or h.startswith("127.")


def _t_winapi(event, args, W):
    (check_path, my_pid, read_only_access, open_existing, delete_on_close, harmless,
     type_, int_t, len_) = W
    n = len_(args)
    if event == "_winapi.CreateFile":
        name = args[0] if n > 0 else None
        access = args[1] if n > 1 else None
        disp = args[3] if n > 3 else None
        flags = args[4] if n > 4 else None
        read_only = (type_(access) is int_t and not (access & ~read_only_access)
                     and disp == open_existing
                     and type_(flags) is int_t and not (flags & delete_on_close))
        if name is None:
            return ("write outside the private run dir", event + " (no path)")
        return check_path(name, not read_only, event, None)
    if event == "_winapi.CopyFile2":
        if n < 2:
            return ("write outside the private run dir", event + " (no paths)")
        return check_path(args[0], False, event, None) or check_path(args[1], True, event, None)
    if event == "_winapi.CreateJunction":
        if n < 2:
            return ("write outside the private run dir", event + " (no paths)")
        return check_path(args[0], True, event, None) or check_path(args[1], True, event, None)
    if event == "_winapi.CreateProcess":
        return ("process start", event)
    if event == "_winapi.OpenProcess":
        if n == 0 or args[0] != my_pid:
            return ("access to another process", event + " " + ("%r" % (args[0],) if n else ""))
        return None
    if event == "_winapi.TerminateProcess":
        h = args[0] if n else None
        if type_(h) is int_t and (h == -1 or h == 0xFFFFFFFFFFFFFFFF or h == 0xFFFFFFFF):
            return None
        return ("signal to another process", event + " " + "%r" % (h,))
    if event == "_winapi.CreateNamedPipe":
        return ("named pipe", event + " " + ("%r" % (args[0],) if n else ""))
    if event in harmless:
        return None
    return ("unlisted Windows API", event)


def _t_winreg(event, args, R):
    read_events, key_read_only, type_, int_t, len_ = R
    if event == "winreg.OpenKey":
        access = args[2] if len_(args) > 2 else None
        if type_(access) is not int_t or access & ~key_read_only:
            return ("registry write", event + " access=" + "%r" % (access,))
        return None
    if event in read_events:
        return None
    # CreateKey, SetValue, DeleteKey, DeleteValue, LoadKey, SaveKey, ConnectRegistry,
    # Disable/EnableReflectionKey, and anything unknown: fail closed
    return ("registry write", event)


def _t_check(event, args, C):
    (check_path, exact, norm, within, winapi, winreg_, loopback,
     nat_ok, nat_bad, my_pid, net, posix, read_ok_flags, allowed, banned_mods,
     w1, w2, dfd1, dfd2, dfd3, spawn, introspect, rd_events, sep, func_attrs, function_t,
     sealed_g,
     type_, int_t, str_t, tuple_t, len_) = C
    n = len_(args)
    if event == "open":
        path = args[0] if n > 0 else None
        mode = args[1] if n > 1 else None
        flags = args[2] if n > 2 else None
        write = False
        if type_(mode) is str_t:
            for ch in mode:
                if ch == "w" or ch == "a" or ch == "x" or ch == "+":
                    write = True
        if flags is not None:
            if type_(flags) is not int_t:
                write = True
            elif flags & ~read_ok_flags:
                write = True
        if posix and mode is None and path is not None and type_(path) is not int_t:
            # os.open: its audit event does not carry dir_fd, so a relative path cannot be
            # checked against the directory it is really resolved in (#6)
            e = exact(path)
            if not e.startswith("/"):
                if write:
                    return ("write outside the private run dir",
                            "relative os.open for writing (dir_fd cannot be checked) " + e)
                for part in e.split("/"):
                    if part == "..":
                        return ("read outside the workspace",
                                "relative os.open with '..' (dir_fd cannot be checked) " + e)
        return check_path(path, write, "open", None)
    if event in allowed:
        return None
    if event == "import":
        name = args[0] if n > 0 else None
        fn = args[1] if n > 1 else None
        if type_(name) is str_t and (name in banned_mods or name.startswith("ctypes.")):
            return ("module import", name)
        if fn is None:
            return None
        e = exact(fn)
        full = norm(e, None)
        if full is None:
            return ("native extension load", e + " (path cannot be resolved)")
        base = full[full.rfind(sep) + 1:]
        if base.startswith("_ctypes") or base.startswith("_testcapi") or \
                base.startswith("_testinternalcapi"):
            return ("module import", full)
        if within(full, nat_bad) or not within(full, nat_ok):
            return ("native extension load outside the Python installation", full)
        return None
    if event in rd_events:              # os.listdir, os.scandir, os.getxattr, os.listxattr
        p = args[0] if n > 0 else None
        return check_path("." if p is None else p, False, event, None)
    if event == "os.fwalk":
        p = args[0] if n > 0 else None
        return check_path("." if p is None else p, False, event, args[4] if n > 4 else None)
    if event in w1:
        if n == 0:
            return ("write outside the private run dir", event + " (no path)")
        dfd = None
        if event in dfd1:
            dfd = args[1] if n > 1 else None
        elif event in dfd2:
            dfd = args[2] if n > 2 else None
        elif event in dfd3:
            dfd = args[3] if n > 3 else None
        return check_path(args[0], True, event, dfd)
    if event in w2:                     # os.rename, os.link: (src, dst, src_dir_fd, dst_dir_fd)
        if n < 2:
            return ("write outside the private run dir", event + " (no paths)")
        return (check_path(args[0], True, event, args[2] if n > 2 else None) or
                check_path(args[1], True, event, args[3] if n > 3 else None))
    if event == "os.symlink":
        return ("symlink creation", event + " " + ("%r" % (args[1],) if n > 1 else ""))
    if event in spawn or event.startswith("os.exec") or event.startswith("os.spawn") or \
            event.startswith("os.posix_spawn"):
        return ("process start", event)
    if event == "os.kill" or event == "os.killpg":
        if n == 0 or args[0] != my_pid:
            return ("signal to another process", event + " " + ("%r" % (args[0],) if n else ""))
        return None
    if event == "object.__setattr__" or event == "object.__delattr__":
        # raised for function __code__/__defaults__/__kwdefaults__ and some type attributes
        # (namedtuple sets __new__.__defaults__ and __module__): a function's __code__ is never
        # rewritten; the other state attributes are refused on the hook's own sealed functions
        obj = args[0] if n > 0 else None
        attr = args[1] if n > 1 else None
        if type_(attr) is not str_t:
            return ("object introspection", event + " " + ("%r" % (attr,)))
        if attr == "__code__" or (attr in func_attrs and type_(obj) is function_t and
                                  obj.__globals__ is sealed_g):
            return ("object introspection", event + " " + attr)
        return None
    if event.startswith("ctypes."):
        return ("ctypes", event)
    if event in introspect:
        return ("object introspection", event)
    if event.startswith("sqlite3."):
        # connect (any database, ":memory:" included), enable_load_extension, load_extension
        return ("sqlite", event)
    if event.startswith("_winapi."):
        return winapi(event, args)
    if event.startswith("winreg."):
        return winreg_(event, args)
    if event == "socket.connect":
        return ("network", "connect " + ("%r" % (args[1],) if n > 1 else ""))
    if event == "socket.sendto" or event == "socket.sendmsg":
        return ("network", event)
    if event == "socket.bind":
        addr = args[1] if n > 1 else None
        if net == "loopback-listen" and type_(addr) is tuple_t and len_(addr) >= 1 and \
                loopback(addr[0]):
            return None
        return ("network", "bind " + "%r" % (addr,))
    if event == "socket.getaddrinfo" or event == "socket.gethostbyname" or \
            event == "socket.gethostbyname_ex" or event == "socket.gethostbyaddr" or \
            event == "socket.getnameinfo":
        host = args[0] if n > 0 else None
        if event == "socket.getnameinfo" and type_(host) is tuple_t:
            host = host[0] if len_(host) else None
        if net == "loopback-listen" and loopback(host):
            return None
        return ("network", event + " " + "%r" % (host,))
    if event == "mmap.__new__":
        return ("shared memory / mmap", event)
    return ("unlisted audit event", event)


def _t_report(kind, detail, R):
    write, flush, mark, net_msg, sqlite_msg, Exc = R
    try:
        write(mark + " " + kind + ": " + detail + "\n")
        flush()
    except Exc:
        pass
    if kind == "network":
        return net_msg + " (" + detail + ")"
    if kind == "sqlite":
        return sqlite_msg
    return kind + " refused by JARVIS containment: " + detail


def _t_hook(event, args, S):
    check, report, PE, IE, get_ident, in_hook, add, discard, str_t, type_ = S
    tid = get_ident()
    if tid in in_hook:
        # same thread, re-entered from code run inside the hook: refuse, never skip
        why = ("re-entrant audit event inside the containment hook", event)
    else:
        add(tid)
        try:
            why = check(event, args)
        finally:
            discard(tid)
    if why is None:
        return None
    detail = why[1]
    if type_(detail) is not str_t:
        detail = "%r" % (detail,)
    msg = report(why[0], detail)
    if why[0] == "module import" or why[0] == "native extension load" or \
            why[0] == "native extension load outside the Python installation":
        # ImportError, so code that probes optional modules (try: import ctypes / except
        # ImportError, e.g. colorama under pytest) degrades as if the module were absent
        raise IE(msg) from None
    # raised here, outside any except block and with no cause: the traceback holds only this
    # frame, whose locals are the immutable tuple S and the event arguments
    raise PE(msg) from None


def _t_deny(kind, detail, D):
    report, PE = D
    msg = report(kind, detail)
    raise PE(msg) from None


def _seal(template, G, default):
    """`template` rebuilt as a function with NO usable globals/builtins (G is the one shared
    {"__builtins__": {}} dict of a hook, nothing reads it) and one immutable default."""
    import types
    return types.FunctionType(template.__code__, G, template.__name__, (default,), None)


SEALED_TEMPLATES = (_t_exact, _t_resolve_nt, _t_resolve_posix, _t_fdpath_posix, _t_fdpath_none,
                    _t_is_devnull, _t_within, _t_check_path, _t_is_loopback, _t_winapi,
                    _t_winreg, _t_check, _t_report, _t_hook, _t_deny)


def make_hook(cfg, err=None):
    """Build the audit hook for `cfg` WITHOUT installing it (install() adds it; tests call it).

    Returns (hook, deny). `err` is the stream refusals are reported on; its write/flush bound
    methods are captured here, so model code that later replaces sys.stderr (or the stream's
    attributes) cannot hide or hijack the refusal lines."""
    import _thread
    import stat as _stat
    import types
    err = sys.stderr if err is None else err
    nt = os.name == "nt"
    G = {"__builtins__": {}}
    _FunctionType = types.FunctionType
    exact = _seal(_t_exact, G, (os.fspath, bytes.decode, str.__str__, sys.getfilesystemencoding(),
                             sys.getfilesystemencodeerrors(), type, issubclass, str, bytes,
                             TypeError))
    if nt:
        import nt as _nt
        resolve = _seal(_t_resolve_nt, G, (_nt._getfullpathname, _nt._getfinalpathname, os.lstat,
                                        OSError, ValueError))
        fdpath = _seal(_t_fdpath_none, G, ())
        is_devnull = _seal(_t_is_devnull, G, (frozenset({"nul", "nul:", "\\\\.\\nul",
                                                      os.devnull.lower()}),
                                           _nt._getfullpathname, OSError, ValueError))
    else:
        resolve = _seal(_t_resolve_posix, G, (os.getcwd, os.lstat, os.readlink, _stat.S_ISLNK,
                                           OSError, ValueError))
        fdpath = _seal(_t_fdpath_posix, G, (os.readlink, OSError, ValueError))
        is_devnull = _seal(_t_is_devnull, G, (frozenset({"/dev/null"}), None, OSError, ValueError))
    within = _seal(_t_within, G, (os.sep,))

    def roots(paths):
        out = []
        for p in paths:
            try:
                r = resolve(exact(p), None)
            except (TypeError, ValueError, OSError):
                continue
            if r is None or os.path.dirname(r) == r:      # never a whole filesystem root
                continue
            out.append(r.rstrip("\\/"))
        return tuple(sorted(set(out)))

    read_cfg = list(cfg.get("read", []))
    write_cfg = list(cfg.get("write", []))
    net = cfg.get("net", "none")
    install_dirs = [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix]
    runtime = install_dirs + [os.path.dirname(sys.executable)] + \
        [p for p in sys.path if p and os.path.isabs(p)]
    write_roots = roots(write_cfg)
    # this bootstrap file itself (exactly that file) so tracebacks can show its source lines
    read_roots = roots(read_cfg + runtime + [os.path.abspath(__file__)]) + write_roots
    temp_dirs = [os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")] + ["/tmp", "/var/tmp",
                                                                        "/dev/shm"]
    native_ok = roots(install_dirs)
    native_bad = roots(write_cfg + read_cfg + [t for t in temp_dirs if t])

    check_path = _seal(_t_check_path, G, (exact, resolve, is_devnull, within, fdpath, write_roots,
                                       read_roots, type, int, bool))
    loopback = _seal(_t_is_loopback, G, (_LOOPBACK_NAMES, type, str, bytes))
    winapi = _seal(_t_winapi, G, (check_path, os.getpid(), _FILE_READ_ONLY_ACCESS, _OPEN_EXISTING,
                               _FILE_FLAG_DELETE_ON_CLOSE, _WINAPI_HARMLESS, type, int, len))
    winreg_ = _seal(_t_winreg, G, (_WINREG_READ_EVENTS, _KEY_READ_ONLY_ACCESS, type, int, len))
    read_ok = 0
    for name in _READ_ONLY_OPEN_FLAG_NAMES:
        read_ok |= getattr(os, name, 0)
    w1 = frozenset({"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime",
                    "os.truncate", "shutil.rmtree", "os.chflags", "os.lchflags", "os.setxattr",
                    "os.removexattr"})
    w2 = frozenset({"os.rename", "os.link"})
    dfd1 = frozenset({"os.remove", "os.rmdir", "shutil.rmtree"})
    dfd2 = frozenset({"os.mkdir", "os.chmod"})
    dfd3 = frozenset({"os.chown", "os.utime"})
    spawn = frozenset({"subprocess.Popen", "os.system", "os.fork", "os.forkpty", "os.startfile",
                       "_winapi.CreateProcess", "pty.spawn", "_posixsubprocess.fork_exec"})
    introspect = frozenset({"gc.get_objects", "gc.get_referrers", "gc.get_referents",
                            "sys.settrace", "sys.setprofile", "sys._current_frames",
                            "sys._current_exceptions", "sys.monitoring.register_callback",
                            "sys.addaudithook", "code.__new__", "cpython.PyInterpreterState_New",
                            "cpython.PyInterpreterState_Clear"})
    rd_events = frozenset({"os.listdir", "os.scandir", "os.getxattr", "os.listxattr"})
    check = _seal(_t_check, G, (check_path, exact, resolve, within, winapi, winreg_, loopback,
                             native_ok, native_bad, os.getpid(), net, not nt, read_ok,
                             _ALLOWED_EVENTS, _BANNED_MODULES, w1, w2, dfd1, dfd2, dfd3, spawn,
                             introspect, rd_events, os.sep, _FUNCTION_STATE_ATTRS, _FunctionType, G,
                             type, int, str,
                             tuple, len))
    report = _seal(_t_report, G, (err.write, err.flush, MARK, NET_MSG, SQLITE_MSG, Exception))
    # Re-entrancy is tracked PER THREAD (REVIEW-P4-1210 #1); a re-entrant event on the same
    # thread is REFUSED, not skipped.
    in_hook = set()
    hook = _seal(_t_hook, G, (check, report, PermissionError, ImportError, _thread.get_ident, in_hook,
                           in_hook.add, in_hook.discard, str, type))
    deny = _seal(_t_deny, G, (report, PermissionError))
    return hook, deny


def install(cfg):
    for name in ("ctypes", "_ctypes"):          # nothing at bootstrap imports them; be sure
        sys.modules.pop(name, None)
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
