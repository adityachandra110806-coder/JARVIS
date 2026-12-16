"""Child-side bootstrap: Python audit-hook policy for model-written code. NOT A SECURITY BOUNDARY.

READ THIS FIRST (owner Decision 14, 2026-12-10): Python audit-hook containment is
defence-in-depth, NOT a security boundary; code in the same process can bypass it. The Windows
Job Object (tools/containment.py) limits process count/memory only. A real boundary needs OS-level
isolation (see OS-SANDBOX-DESIGN-1210.md in the 2026-12-10 audit folder; nothing there is built).

This file is never imported for its effect by the daemon (importing it does nothing); the host
(`tools.containment.python_argv`) starts it as a SCRIPT:

    <python> -I -S <this file> <config-json> [-m module | script] [args...]

`-I` (isolated mode, implies -E -s -P) keeps PYTHONPATH, the user site and the script directory off
sys.path, so this bootstrap uses the standard library only. `-S` (JV-SEC-759) keeps the `site`
module from running at start-up: with `-I` alone every `.pth` file in the interpreter's
site-packages (and sitecustomize) executed BEFORE this bootstrap installed its hook, so a planted
`.pth` ran unchecked in every contained child. The bootstrap itself puts the interpreter's own
package directories back on sys.path (`_trusted_site_dirs`: the site-packages of the venv the
invoked interpreter belongs to, found from its pyvenv.cfg as `site` does, since on Python 3.12
sys.prefix is not the venv under -S; the base interpreter's site-packages when there is no venv or
the venv includes system packages) WITHOUT processing any `.pth` file and without running
sitecustomize/usercustomize, so a package that is reachable only through a `.pth` entry (editable
installs, pywin32) is not importable in containment. NOT checked here: whether those directories
are writable by the daemon's user (the site-directory writability preflight is DEFERRED by
COUNCIL-fix1215-w2 item 5 until the owner defines the trusted host-installation policy).
Before any model-written code runs it:

  * NETWORK, at the Python level only (REVIEW-FIX-P4-38f7479 #2; bypassable like everything
    here): net = "none" refuses the creation of ANY socket object (the socket.__new__ event, which
    _socket.socket, socket.socket, socketpair, fromfd and fromshare all raise), and replaces
    socket.socket / create_connection / getaddrinfo / gethostbyname* with versions that raise
    PermissionError("network disabled by JARVIS containment"). For app_run (net =
    "loopback-listen") sockets may be created, but bind and name lookups are allowed for loopback
    only, and connect/sendto/sendmsg are refused. On Windows the real `_overlapped` extension
    (BindLocal/ConnectEx/WSAConnect/ConnectPipe raise NO audit event: it connected out in the
    review) is never loaded: a stub stands in sys.modules (so `import asyncio` still works; the
    Proactor event loop does not) and any import of the real module is refused. What is NOT
    blocked: network access through native code or memory corruption (see below), os.stat /
    os.path.exists of a \\\\host\\share UNC path and _winapi.WaitNamedPipe (they raise no audit
    event, and Windows contacts the host over SMB), and DNS done by native code. An asyncio
    event loop cannot start in containment (its self-pipe needs a socket pair: refused);
  * installs a `sys.addaudithook` hook (hooks cannot be removed from Python code WHILE THE
    INTERPRETER RUNS; CPython clears them itself at interpreter finalisation, see the limits
    below: JV-SEC-758). The hook is
    DENY-BY-DEFAULT (REVIEW-FIX-P4-a4763ac #5): an audit event is allowed only if it is in the
    explicit allowlist `_ALLOWED_EVENTS` (pure-Python work: import, exec/compile, threads,
    time.sleep, putenv/unsetenv of every variable except the OPENSSL* names the bootstrap
    clears and pins at start-up (JV-SEC-752: OPENSSL_CONF = os.devnull, _hashlib imported before
    the target; startup hardening), glob/tempfile/shutil wrappers whose real file operations raise their
    own checked events, ...) or is one of the CHECKED events below; every other event, including
    any future CPython event, is refused. Checked events:
      - marshal.loads (REVIEW-FIX-P4-38f7479 #1): allowed ONLY when importlib's own
        _compile_bytecode is the caller AND its bytecode_path is a .pyc inside the Python
        installation (never a write root, the workspace or temp) AND the bytes being unmarshalled
        are identical to that file's contents (re-read by the hook). Every other marshal.loads,
        and every marshal.load, is refused: model code cannot unmarshal hand-crafted bytecode.
        An open() for READING of a .pyc outside the installation is refused too, so a module in
        the run dir or workspace is always compiled from its source (sourceless .pyc modules
        cannot be imported from there); sys.dont_write_bytecode is set;
      - code.__new__ / code.replace: refused, except the one call types.coroutine makes (its
        caller frame is types.coroutine itself, same bytecode, only CO_ITERABLE_COROUTINE added
        to a generator), which `import asyncio` needs (REVIEW-FIX-P4-38f7479 #3);
      - open() / os.open for READING outside the read roots (the workspace root + the Python
        runtime's own directories: sys.prefix/base_prefix/exec_prefix and sys.path at bootstrap);
      - open() / os.open for WRITING outside the write roots (the private per-run dir; for the
        approved pytest also the step's working directory inside the workspace). An open is a
        write if its mode has w/a/x/+ or if its flags carry ANY bit outside a known read-only set,
        so os.O_TEMPORARY (delete on close) and O_SHORT_LIVED count as writes (#3);
      - os.remove/rename/mkdir/rmdir/chmod/chown/utime/truncate/link/xattr writes and
        shutil.rmtree outside the write roots; os.listdir/scandir/getxattr/listxattr/fwalk/walk
        and pathlib.Path.walk outside the read roots (os.walk/Path.walk/shutil.rmtree are
        Python-level events that may carry a path OBJECT: then the early check is skipped, never
        calling its __fspath__ inside the hook, and the os.scandir/os.rmdir/os.remove events
        they raise next are checked) (REVIEW-FIX-P4-38f7479 #4);
      - the folder holding every run's private dir (<workspace>/.jarvis_runs, cfg "read_exclude")
        is refused for reads AND writes except inside this run's own private dir, so a run cannot
        list or read other runs' files (REVIEW-FIX-P4-38f7479 #5);
      - a Windows UNC path (\\\\host\\share, \\\\?\\UNC\\..., \\\\.\\pipe\\...) is refused WITHOUT being
        resolved (resolving it would contact the host);
      - A dir_fd argument is resolved against that directory (POSIX:
        /proc/self/fd/N; unresolvable -> refused); on POSIX a RELATIVE os.open for writing is
        refused (its audit event does not carry dir_fd) and a relative read with ".." is refused
        (#6);
      - os.symlink: refused outright (a dangling link inside the run dir could point anywhere);
      - os.chdir / os.fchdir (JV-SEC-751; COUNCIL-fix1215-w2 item 3 as narrowed by
        COUNCIL-fix1215-w10 item 4): THE WORKING DIRECTORY IS FIXED. It is the directory the
        launcher set (Popen cwd=), captured when the hook is built: its resolved path and its
        (st_dev, st_ino). A chdir is allowed only when its argument is a str/bytes path that
        resolves to that path AND whose os.stat identity equals the captured one, i.e. a chdir
        to the directory the process is already in (pytest does this when a session ends).
        Refused, fail closed: any other directory, a descriptor argument (os.fchdir and
        os.chdir(fd): always, even a descriptor of the working directory itself), any other
        object (a path object is never converted inside the hook), a path that cannot be
        resolved, an identity that cannot be read or differs, and every chdir when the capture
        itself failed. os.chdir(pathlib.Path) (pytest passes one) reaches the hook as the str
        CPython's own argument conversion produced, the value the OS call uses (OBSERVED on
        Windows 3.12.10 in the child test, not read from the CPython source; were an
        interpreter to pass the original object, it would be refused). Code that needs another
        directory (monkeypatch.chdir, a test that changes directory) does not work in
        containment: CONTAINED TESTS CANNOT CHANGE DIRECTORY. Where the file system reports
        no file index (st_ino == 0) the identity cannot be captured and EVERY chdir is
        refused, the same-directory one included; pytest's own end-of-session
        os.chdir(session.startpath) (in the `finally` of _pytest.main.wrap_session) then
        raises PermissionError, so the run ends with that traceback and exit status 1 instead
        of pytest's own status, and its session-finish reporting is skipped (read from the
        pytest 9.1.1 source, not run on such a volume). Limits: see below;
      - os.rename / os.replace / os.rmdir / shutil.rmtree of THE WORKING DIRECTORY OR ANY
        ANCESTOR OF IT (JV-SEC-751 closure, COUNCIL-fix1215-w11 item 1): refused, on top of
        the write-root rule above, so the directory at the captured path cannot be moved
        away, replaced or removed, also where it (or an ancestor) lies inside a write root.
        Either rename operand counts (on POSIX a rename ONTO an empty directory replaces
        it); os.replace raises the os.rename event. The target is the resolved PARENT
        directory plus the final name, the final entry NOT followed (a link to the working
        directory is not the working directory); a target with no final name of its own
        ("." / ".." / a root) is resolved whole. Whole path components are compared.
        src_dir_fd / dst_dir_fd and the removal dir_fd are honoured (POSIX /proc/self/fd/N;
        unresolvable -> refused). Refused too, fail closed: a target that cannot be
        resolved, and every such call when the working directory path could not be captured
        at bootstrap. On Windows the fully resolved form is checked as well (an 8.3 short
        name or a trailing-dot spelling of the final entry names the directory itself).
        shutil.rmtree with a str/bytes path is refused BEFORE it traverses anything; with a
        path OBJECT (never converted here) the entries are removed one by one as before and
        the os.rmdir of a protected directory is what gets refused;
      - import: ctypes/_ctypes (and the CPython test/subinterpreter extension modules) are refused
        by name and by file name, and a NATIVE extension module (.pyd/.so/.dll: the "import" event
        that carries a file name) loads only if its file stem is on the EXPLICIT allowlist
        `_STDLIB_EXT_ALLOWED` (on POSIX also `_STDLIB_EXT_ALLOWED_POSIX`: stdlib modules that
        are built into the interpreter on Windows but are lib-dynload files on Linux) AND it
        lies in the BASE interpreter's stdlib extension dir
        (Windows: <base_prefix>/DLLs; POSIX: lib/pythonX.Y/lib-dynload); deny-by-default for
        every other extension, never from a venv or any site-packages, a write root, the
        workspace or the temp directory (#1, #4; REVIEW-FIX-P4-24f7048 F1 and re-check R1:
        _tkinter's embedded Tcl wrote outside every root). Refused by name too: _tkinter/tkinter,
        winsound, _msi/msilib, _ssl, _sqlite3, _wmi, _testconsole and the other _test* modules,
        Pillow's native modules (PIL._imaging*, _webp, _avif), numpy and cv2.
        os.add_dll_directory stays refused (unlisted): it is how numpy/cv2 locate their DLLs, and
        adding a DLL search directory would let a native library load from anywhere;
      - every ctypes.* event (dlopen, dlsym, call_function, cdata, addressof, string_at, ...)
        refused (#1); mmap.__new__ refused (named shared memory, tagname is not in the event) (#5);
      - process start (subprocess.Popen, os.system/exec*/spawn*/posix_spawn/fork, os.startfile,
        _winapi.CreateProcess, pty.spawn) and os.kill/killpg of any other process;
      - Windows: _winapi.CreateFile (same rules as open) and CopyFile2 outside the write roots;
        _winapi.CreateJunction ALWAYS, also with both paths inside the write roots, as
        os.symlink is (JV-SEC-751-R1, COUNCIL-fix1215-w12 item 1: a contained child does not
        create directory links); CreateNamedPipe; OpenProcess of another process;
        TerminateProcess of anything but the current-process pseudo-handle; any other _winapi
        event (fail closed);
      - Windows registry: every winreg event that creates, sets, deletes, loads, saves, connects
        or changes reflection, and winreg.OpenKey with access beyond KEY_READ;
      - sqlite3.connect of ANY database (":memory:" included) and sqlite3 extension loading;
      - socket creation (net = "none"), connect/sendto/sendmsg/bind and DNS lookups (except
        loopback bind/lookup for app_run);
      - introspection that hands out live interpreter state: gc.get_objects/get_referrers/
        get_referents, sys.settrace/setprofile (a trace function receives the hook's frames),
        sys._current_frames/_current_exceptions, sys.monitoring callbacks, sys.addaudithook,
        object.__setattr__/__delattr__ that replaces any function's __code__ (except the
        types.coroutine flag change above) or the __defaults__/__kwdefaults__/__globals__ of the
        hook's own functions, subinterpreter creation (the interpreter-teardown notification
        cpython.PyInterpreterState_Clear that CPython raises at normal exit is allowed);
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
    its traceback carries only that frame; before raising, the hook DELETES its policy tuple and
    every name unpacked from it, so that frame's f_locals hold only the event, its arguments, the
    thread id, the refusal reason and the exception (REVIEW-FIX-P4-38f7479 #1(c): the review read
    the policy tuple out of tb_frame.f_locals["S"]);
  * the hook itself calls no model code: path objects are never converted with __fspath__ there,
    and refusal messages show only exact builtin scalars (no __repr__ of model objects). Any
    exception inside a check is caught and turned into a refusal (fail closed) without exposing
    the check frames. Model code CAN still run on the same thread while the hook is active
    (JV-SEC-750): a garbage-collection finalizer or a signal handler runs at CPython's
    eval-breaker points, which lie inside the hook's Python frames too. Every audit event such
    code raises is either refused as re-entrant or, for `open`, checked by the ordinary path
    rules; none is skipped;
  * the only mutable objects reachable from a hook frame are the per-thread in-hook set and the
    stderr object refusals are reported to (model code could close it: refusals still raise).
    Adding a plain thread id to the set only causes refusals. Adding the token (tid, 1) that
    _t_frames holds during its caller-frame checks lets through only sys._getframe and
    object.__getattr__, both of which are allowed without the token anyway; the token no longer
    exempts `open` (JV-SEC-750). Removing an id only re-enables normal checks for nested events.

WHAT THIS DOES NOT DO (honest limits; this is defence-in-depth, not a boundary):
  * NATIVE EXTENSIONS PERFORM I/O WITHOUT AUDIT EVENTS. Code inside a C extension opens files,
    grabs the screen or talks to the network with direct OS calls the hook never sees (the
    round-3 review captured the desktop with Pillow's ImageGrab and read a font file outside the
    read roots through FreeType; the re-check wrote outside every root with _tkinter's Tcl).
    That is why extension loads are limited to an explicit allowlist of stdlib extensions
    (_STDLIB_EXT_ALLOWED; on POSIX also _STDLIB_EXT_ALLOWED_POSIX) from the base interpreter's
    own extension dir. Those allowlisted
    extensions, and the built-in C modules (nt, _io, _winapi, winreg, mmap, ...), are still C
    code: only their calls that raise audit events are checked (unaudited ones are listed below
    and refused where known). The allowlist was reviewed by hand, not proven complete.
  * Native code that does not go through an audited CPython API, a CPython bug or a
    memory-corruption trick bypasses every check here. marshal.loads and code.__new__ are now
    refused for model code (above), which closes the review's crafted-bytecode route, but that
    is HARDENING, NOT CLOSURE: any other way to obtain a malformed code object or an
    out-of-bounds read/write (a CPython crasher, a bug in a C extension in the installation) can
    still corrupt interpreter memory and switch the hook off.
  * Policy objects stay reachable read-only by other routes (e.g. frames of a finished check
    reached through an exception object model code kept); they are immutable (tuples,
    frozensets, builtin and sealed functions), so reading them gives nothing to rewrite without
    a memory-corruption primitive. On Python 3.13+ (PEP 667, write-through f_locals) this must be
    re-reviewed.
  * A symlink/junction swapped between the check and the open is a check-then-use race; it is
    not prevented.
  * LINUX CALLS THAT RAISE NO AUDIT EVENT (JV-SEC-754 / JV-SEC-755; Linux runtime evidence is
    PENDING, the statement is from source review). Process signalling: os.pidfd_open plus
    signal.pidfd_send_signal reach any process of the same uid (the daemon included) without
    the os.kill event this hook checks. Special files: os.mkfifo and os.mknod create FIFO or
    device entries without any of the write events this hook checks, so also outside the write
    roots. The hook cannot see these calls and does not remove them (attribute deletion and
    re-import blocking are DEFERRED by COUNCIL-fix1215-w2 item 7). The production control for
    both is kernel isolation: the container sandbox's pid and mount namespaces, not this hook.
  * BROAD READ AND BYTECODE-TRUST SCOPE ON LINUX (JV-SEC-757 / JV-SEC-2122). The read roots and
    the bytecode roots include sys.prefix and sys.base_prefix. On a Linux system interpreter
    sys.base_prefix is /usr, so EVERYTHING under /usr (and /usr/local) is readable by a
    contained child, and a .pyc anywhere under /usr is accepted for unmarshalling like the
    standard library's own. On Windows the prefix is the interpreter's own folder. Narrowing is
    DEFERRED (COUNCIL-fix1215-w2 item 8) until a supported trusted Linux host use is defined.
    COUNCIL-fix1215-w6a item 2: a Linux runtime prefix of /usr makes /usr AND ALL ITS
    DESCENDANTS, /usr/local included, readable under the current policy. Narrowing the roots is
    DEFERRED until Linux tests establish both the narrower boundary and compatibility with the
    approved workloads.
  * THE HOOK IS GONE DURING INTERPRETER FINALISATION (JV-SEC-758). "Hooks cannot be removed from
    Python code" holds only while the interpreter runs: at finalisation CPython itself clears
    the audit hooks (the cpython._PySys_ClearAuditHooks event; an error raised there is
    ignored), and code that still runs after that point, such as a __del__ or a weakref callback
    during module teardown, runs with NO hook. Whether such code runs after the clear on the
    supported interpreters is not verified here; the `_exit`-based shutdown redesign is DEFERRED
    (COUNCIL-fix1215-w2 item 8).
  * Not hooked because CPython raises no audit event: os.stat/lstat/os.path.exists/getsize/
    isfile/isdir and os.access on ANY path (so the existence, size and timestamps of files outside
    the read roots, e.g. other users' profile files, are visible), _winapi.CreateFileMapping/
    OpenFileMapping/WaitNamedPipe, registry READS (OpenKey with KEY_READ, QueryValue, EnumKey).
    _wmi.exec_query DOES raise an audit event on 3.12.10 and is refused (platform.platform() falls
    back). On Linux, whether a direct _posixsubprocess.fork_exec raises an audit event on 3.12 is
    UNVERIFIED (the 2026-12-10 Linux runs exercised only the refusals in the test suite); the
    name is refused if it fires, and RLIMIT_NPROC is the only other limit on it.
  * THE FIXED-WORKING-DIRECTORY CHECK IS A CHECK-THEN-USE (JV-SEC-751). The hook compares
    path and identity, then CPython calls chdir(path) itself. What keeps the two the same:
    on Windows the process keeps its working directory open, so the OS itself refuses to
    rename or remove it while it is current; on every platform the hook now refuses
    os.rename / os.replace / os.rmdir / shutil.rmtree of the captured directory and of each
    of its ancestors (above), which are the audited calls that can put a different directory
    at the captured path. Argued from source, shown by test on Windows; the POSIX legs are
    FIXED-UNVERIFIED-ON-LINUX until run on Ubuntu. NOT covered:
      - AN UNAUDITED NATIVE CALL (a rename, rmdir or chdir made by native code, or any call
        that raises no audit event) bypasses this like everything else here;
      - a chdir spelled THROUGH A DIRECTORY LINK (a symbolic link or, on Windows, a junction)
        that is retargeted between the check and the call (the link-swap race above). The
        child cannot make such a link through an audited call: os.symlink is refused and,
        since JV-SEC-751-R1 (COUNCIL-fix1215-w12 item 1), so is _winapi.CreateJunction,
        always. Until then a Windows child could make junctions inside its write roots,
        chdir through one to its own working directory and retarget it, after which "."
        named another directory. What remains needs directory links that ALREADY EXIST
        inside a write root (for example in a checked-out workspace): the child can still
        rename the parent of such a link, and on Windows remove a junction with os.remove.
        This is defence-in-depth, not a boundary (Decision 14);
      - a directory replaced by ANOTHER process (the launcher's side, not the child).
  * A read-only os.open of a relative path through dir_fd on POSIX is checked against the cwd,
    not the directory (its event does not carry dir_fd); ".." in such a path is refused.
  * Reads of the workspace root (except other runs' private dirs) and of the Python installation
    are allowed.
  * zipimport and any other user of marshal.loads (pytest's cached rewritten .pyc: it falls back
    to rewriting) cannot unmarshal inside containment.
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
    "exec", "compile", "marshal.dumps",
    "builtins.id", "builtins.input", "builtins.input/result",
    "sys._getframe", "sys._getframemodulename", "sys.excepthook", "sys.unraisablehook",
    "sys.set_asyncgen_hooks_firstiter", "sys.set_asyncgen_hooks_finalizer",
    # JV-SEC-758 (COUNCIL-fix1215-w6a item 3): CPython emits the hook-clearing event below itself
    # during INTERPRETER FINALIZATION, as it clears every audit hook at exit. That is the reason
    # for its allowlist entry: refusing it cannot keep the hooks (an error raised there is
    # ignored) and would only print a false "denied" line on every run. It is not a hook removal
    # by model code. A runtime check of what runs after the clear is DEFERRED to a separate review.
    "cpython._PySys_ClearAuditHooks",
    "cpython.run_command", "cpython.run_file",
    # AUD-1211-036 (Decision 39/42): CPython itself raises this when it tears an interpreter
    # down at normal exit (the refusal line was seen on Linux 3.12.3). OBSERVED, not read from
    # the CPython source: an error a hook raises at this event changes nothing -- the process
    # still exits 0 and no traceback is printed (test_containment_linux_p4.py::
    # test_a_hook_error_at_interpreter_teardown_is_discarded_by_cpython, run on Windows 3.12.10;
    # other versions are covered only when that test runs on them). So refusing it stopped
    # nothing and only printed a false "denied" line for every run. Subinterpreter CREATION
    # (cpython.PyInterpreterState_New) stays refused.
    "cpython.PyInterpreterState_Clear",
    "cpython.run_module", "cpython.run_startup", "cpython.run_stdin",
    "cpython.run_interactivehook",
    "object.__getattr__",                  # tb_frame/f_code/gi_frame/__defaults__ reads: tracebacks
    "_thread.start_new_thread", "time.sleep",
    "os.lockf",   # os.putenv / os.unsetenv (JV-SEC-752) and os.chdir (JV-SEC-751) are CHECKED
    "glob.glob", "glob.glob/2", "pathlib.Path.glob", "pathlib.Path.rglob", "tempfile.mkstemp", "tempfile.mkdtemp",
    "shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.move",
    "shutil.chown", "shutil.make_archive", "shutil.unpack_archive",
    "array.__new__", "function.__new__", "pickle.find_class",
    "socket.gethostname", "socket.getservbyname", "socket.getservbyport",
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
    "_xxinterpqueues", "_interpreters", "_interpchannels", "_interpqueues", "_xxtestfuzz",
    # raw overlapped I/O: BindLocal/ConnectEx/WSAConnect/ConnectPipe raise no audit event
    # (REVIEW-FIX-P4-38f7479 #2); install() puts a stub in sys.modules for asyncio's import
    "_overlapped",
    # defence in depth on top of the stdlib-only extension rule (REVIEW-FIX-P4-24f7048 F1):
    # their native code reads/writes files, the screen and cameras with no audit event
    "cv2", "numpy",
    # stdlib extensions whose C code does path/process/network I/O with no audit event
    # (REVIEW-FIX-P4-24f7048 re-check R1): Tcl open/exec/socket, PlaySound(SND_FILENAME),
    # MSI databases, SSL cafile/certfile loading, WMI, console input injection
    "_tkinter", "tkinter", "winsound", "_msi", "msilib", "_ssl", "_sqlite3", "_wmi",
    "_testconsole",
    # JV-SEC-753 / JV-SEC-213 (POSIX): where these are BUILT INTO the interpreter their import
    # event carries no file name, so the extension-file rule below never sees them. Refused by
    # name: POSIX shared memory (shm_open: no audit event) and tty control. _posixsubprocess is
    # NOT here: that ban is DEFERRED (COUNCIL-fix1215-w2 item 6; subprocess imports it and
    # asyncio imports subprocess), so a built-in _posixsubprocess still imports.
    "_posixshmem", "termios"})
# The ONLY native extension modules (file stem) a contained run may load, and only from the base
# interpreter's stdlib extension dir (REVIEW-FIX-P4-24f7048 re-check R1). Each was reviewed for
# path-taking or network native I/O without an audit event; the minimal set needed by the
# containment tests, the simulator and ordinary stdlib work (asyncio, json/xml, decimal,
# compression, hashing, queue/threads, socket for app_run). _socket's connect/bind/DNS raise
# audit events (checked); everything else here takes no paths.
_STDLIB_EXT_ALLOWED = frozenset({
    "_asyncio", "_bz2", "_decimal", "_elementtree", "_hashlib", "_lzma", "_multiprocessing",
    "_queue", "_socket", "_uuid", "_zoneinfo", "pyexpat", "select", "unicodedata"})
# POSIX only (AUD-1211-036, Decision 39/42): stdlib modules that are BUILT INTO the interpreter
# on Windows but are separate files in lib-dynload on Linux builds (which ones differs per
# distribution: Ubuntu 24.04 ships _contextvars, _json, mmap, resource, ... as files). Added to
# the allowlist above only when os.name != "nt"; the location rule is unchanged (the BASE
# interpreter's lib-dynload, resolved; never a venv, site-packages, a write root, the workspace
# or temp). Reviewed by hand like the list above, not proven complete:
#   * pure computation, no path/network/process calls: _bisect, _blake2, _codecs_*, _contextvars,
#     _csv, _datetime, _heapq, _json, _md5, _multibytecodec, _opcode, _pickle (its find_class
#     raises pickle.find_class and import events), _random, _sha1/_sha2/_sha3, _statistics,
#     _struct, _typing, array, binascii, cmath, math, zlib;
#   * fcntl: file-descriptor calls only; fcntl.ioctl raises an unlisted event (refused);
#   * resource: getrlimit/getrusage read only; setrlimit/prlimit raise unlisted events (refused);
#   * mmap: every mapping raises mmap.__new__, which is refused (the module loads, like the
#     built-in one on Windows, but cannot map anything).
# NOT added (stay refused where they are separate files): _posixsubprocess, _posixshmem, termios,
# grp, readline, _curses*, _lsprof, _crypt, _dbm, _gdbm, syslog, ossaudiodev, audioop, nis, spwd,
# xx*, and everything refused above.
_STDLIB_EXT_ALLOWED_POSIX = frozenset({
    "_bisect", "_blake2", "_codecs_cn", "_codecs_hk", "_codecs_iso2022", "_codecs_jp",
    "_codecs_kr", "_codecs_tw", "_contextvars", "_csv", "_datetime", "_heapq", "_json", "_md5",
    "_multibytecodec", "_opcode", "_pickle", "_random", "_sha1", "_sha2", "_sha3",
    "_statistics", "_struct", "_typing", "array", "binascii", "cmath", "fcntl", "math", "mmap",
    "resource", "zlib"})
# JV-SEC-752 (startup hardening): environment-variable name prefixes that install() clears and
# pins before the hook exists, and that os.putenv / os.unsetenv may not touch afterwards
# (str or bytes key; compared upper-cased on Windows, where names are case-insensitive).
_PROTECTED_ENV_PREFIXES = ("OPENSSL",)
# Module-name prefixes refused at the "import" event.
_BANNED_MODULE_PREFIXES = ("ctypes.", "PIL._imaging", "PIL._webp", "PIL._avif", "cv2.", "numpy.")
# File-name prefixes refused for a native extension load under any module name.
_BANNED_EXT_PREFIXES = ("_ctypes", "_testcapi", "_testinternalcapi", "_overlapped", "_imaging",
                        "_webp", "_avif", "cv2", "_multiarray", "_tkinter", "tcl", "tk",
                        "winsound", "_msi", "_ssl", "_sqlite3", "_wmi", "_test")
# Events a hook re-entered by ITS OWN frame lookups may raise while the per-thread token
# (tid, 1) is set by _t_frames. JV-SEC-750: `open` is NOT here. Model code (a finalizer, a signal
# handler) can run on the thread while the token is held, so a token-held `open` is sent through
# the ordinary path checks in _t_hook; _t_frames' own .pyc read passes them.
_TOKEN_EVENTS = frozenset({"sys._getframe", "object.__getattr__"})
# Python-level wrapper events whose first argument may be a path OBJECT (not converted by C).
_WALK_EVENTS = frozenset({"os.walk", "pathlib.Path.walk", "os.fwalk"})


# ---------------------------------------------------------------------------------------------
# Templates. Each is re-created by _seal() with globals {"__builtins__": {}} and ONE positional
# default (an immutable tuple). They must not read any global or builtin name: everything they
# need is in that tuple (tests/platform/tools1 checks the bytecode for LOAD_GLOBAL/LOAD_DEREF).
# They RETURN a refusal (kind, detail) or None; only _t_hook / _t_deny raise.
# ---------------------------------------------------------------------------------------------
def _t_exact(p, K):
    # Reduce a path argument to an EXACT str, with C functions only (a str/bytes subclass could
    # override the methods the check uses). Any other object is REFUSED, never converted: its
    # __fspath__ would run model code inside the hook (REVIEW-FIX-P4-38f7479 #1c). C-level events
    # always carry the converted str/bytes; the Python-level wrapper events that may carry a path
    # object are handled in _t_check before this is reached.
    # type()/issubclass, never isinstance() (a fake __class__ answers it).
    bdecode, scopy, enc, errs, type_, issub, str_t, bytes_t, TypeErr = K
    t = type_(p)
    if issub(t, bytes_t):
        return bdecode(p, enc, errs)
    if issub(t, str_t):
        return scopy(p)
    raise TypeErr("path must be str or bytes")


def _t_srepr(x, K):
    # repr WITHOUT running model code: only exact builtin scalars (and a short tuple of them) are
    # shown; anything else is "<object>" (a model __repr__ must not run inside the hook).
    type_, repr_, str_t, bytes_t, int_t, float_t, bool_t, tuple_t, len_ = K
    t = type_(x)
    if x is None or t is str_t or t is bytes_t or t is int_t or t is float_t or t is bool_t:
        return repr_(x)[:300]
    if t is tuple_t and len_(x) <= 8:
        out = "("
        for y in x:
            u = type_(y)
            if y is None or u is str_t or u is bytes_t or u is int_t or u is float_t or \
                    u is bool_t:
                out = out + repr_(y)[:120] + ", "
            else:
                out = out + "<object>, "
        return out + ")"
    return "<object>"


def _t_resolve_nt(path, base, K):
    # realpath + normcase from C functions only. Returns None when the path exists but cannot be
    # resolved (dangling link, device, no access) or is malformed: the caller refuses it.
    fullpath, finalpath, lstat, OSErr, ValErr = K
    if base is not None:
        return None
    s = path.replace("/", "\\")
    if s.startswith("\\\\"):
        # \\host\share, \\?\UNC\..., \\?\GLOBALROOT\..., \\.\pipe\...: refused WITHOUT resolving
        # (resolving would make Windows contact the host over SMB); only \\?\X:\ and \\.\X:\ pass
        if not ((s[2:4] == "?\\" or s[2:4] == ".\\") and s[5:6] == ":" and s[4:5].isalpha()):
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
    exact, norm, is_devnull, within, fdpath, wr, rr, rx, rx_ok, type_, int_t, bool_t = P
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
    if within(full, rx) and not within(full, rx_ok):
        # <workspace>/.jarvis_runs: only this run's own private dir (REVIEW-FIX-P4-38f7479 #5)
        return ("access to another run's private dir", what + " " + full)
    if write:
        if not within(full, wr):
            return (kind, what + " " + full)
    elif not within(full, rr):
        return (kind, what + " " + full)
    return None


def _t_chdir(args, K):
    # JV-SEC-751 (COUNCIL-fix1215-w10 item 4): the working directory is fixed. Allowed only: a
    # str/bytes path whose resolved path AND (st_dev, st_ino) equal the working directory captured
    # when the hook was built. os.fchdir raises this same event with the descriptor: refused.
    (exact, norm, stat_, cwd_full, cwd_id, type_, issub, int_t, str_t, bytes_t, len_, OSErr,
     ValErr) = K
    kind = "working directory change"
    if len_(args) != 1:
        return (kind, "os.chdir (not exactly one target)")
    p = args[0]
    t = type_(p)
    if issub(t, int_t):                 # int and bool: os.fchdir(fd) / os.chdir(fd)
        return (kind, "os.chdir / os.fchdir of a descriptor (always refused)")
    if not (issub(t, str_t) or issub(t, bytes_t)):
        # a path OBJECT is never converted here (its __fspath__ is model code, and could answer
        # the hook differently from the conversion CPython already made)
        return (kind, "os.chdir target is not a str or bytes path")
    if cwd_full is None or cwd_id is None:
        return (kind, "os.chdir (the working directory could not be captured at bootstrap)")
    e = exact(p)
    full = norm(e, None)
    if full is None:
        return (kind, "os.chdir " + e + " (path cannot be resolved)")
    if full != cwd_full:
        return (kind, "os.chdir " + full + " (not the working directory set by the launcher)")
    try:
        st = stat_(e)
    except (OSErr, ValErr):
        return (kind, "os.chdir " + full + " (directory identity cannot be read)")
    if (st.st_dev, st.st_ino) != cwd_id:
        return (kind, "os.chdir " + full + " (directory identity differs from the one captured "
                      "at bootstrap)")
    return None


def _t_cwd_guard(p, dfd, what, K):
    # JV-SEC-751 closure (COUNCIL-fix1215-w11 item 1): `p` (with its dir_fd) is an operand of
    # os.rename / os.replace or the target of os.rmdir / shutil.rmtree. Refused when it names
    # the working directory captured at bootstrap or an ancestor of it. The target is the
    # RESOLVED PARENT plus the final name: the final entry is not followed (the OS call does
    # not follow it either). "." / ".." / a root have no final name of their own and are
    # resolved whole. Anything that cannot be resolved is refused (fail closed).
    exact, norm, fdpath, lexabs, cwd_full, sep, posix, type_, int_t, bool_t, OSErr, ValErr = K
    kind = "working directory replacement"
    if p is None or type_(p) is int_t or type_(p) is bool_t:
        return (kind, what + " (target is not a path)")
    e = exact(p)
    if cwd_full is None:
        return (kind, what + " " + e + " (the working directory could not be captured at "
                      "bootstrap)")
    base = None
    if dfd is not None:
        if type_(dfd) is not int_t:
            return (kind, what + " " + e + " (dir_fd is not an int)")
        if dfd != -1:
            base = fdpath(dfd)
            if base is None:
                return (kind, what + " " + e + " (dir_fd cannot be resolved)")
    also = None
    if posix:
        s = e
        while s.endswith("/") and s != "/":
            s = s[:-1]
        if s == "":
            return (kind, what + " (empty path)")
        i = s.rfind("/")
        name = s[i + 1:]
        if name == "" or name == "." or name == "..":
            full = norm(s, base)
        else:
            par = norm("." if i < 0 else ("/" if i == 0 else s[:i]), base)
            full = None if par is None else (par if par != "/" else "") + "/" + name
    else:
        also = norm(e, base)        # refuses UNC / device paths without resolving them
        if also is None:
            return (kind, what + " " + e + " (path cannot be resolved)")
        try:
            a = lexabs(e)           # lexical only: "." / ".." / "/" folded, no link followed
        except (OSErr, ValErr):
            return (kind, what + " " + e + " (path cannot be resolved)")
        while a.endswith("\\") and not a.endswith(":\\"):
            a = a[:-1]
        i = a.rfind("\\")
        name = a[i + 1:]
        if i < 0 or name == "":
            full = also             # a drive root: nothing to keep unfollowed
        else:
            head = a[:i]
            if head.endswith(":"):
                head = head + "\\"
            par = norm(head, None)
            full = None if par is None else \
                (par[:-1] if par.endswith("\\") else par) + "\\" + name.lower()
    if full is None:
        return (kind, what + " " + e + " (path cannot be resolved)")
    for t in (full, also):
        if t is None:
            continue
        while t.endswith(sep):
            t = t[:-1]
        if cwd_full == t or cwd_full.startswith(t + sep):
            return (kind, what + " " + full + " (the working directory set by the launcher, "
                          "or an ancestor of it)")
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
    (check_path, my_pid, read_only_access, open_existing, delete_on_close, harmless, srepr,
     type_, int_t, len_) = W
    n = len_(args)
    if event == "_winapi.CreateFile":
        name = args[0] if n > 0 else None
        access = args[1] if n > 1 else None
        disp = args[3] if n > 3 else None
        flags = args[4] if n > 4 else None
        read_only = (type_(access) is int_t and not (access & ~read_only_access)
                     and type_(disp) is int_t and disp == open_existing
                     and type_(flags) is int_t and not (flags & delete_on_close))
        if name is None:
            return ("write outside the private run dir", event + " (no path)")
        return check_path(name, not read_only, event, None)
    if event == "_winapi.CopyFile2":
        if n < 2:
            return ("write outside the private run dir", event + " (no paths)")
        return check_path(args[0], False, event, None) or check_path(args[1], True, event, None)
    if event == "_winapi.CreateJunction":
        # JV-SEC-751-R1 (COUNCIL-fix1215-w12 item 1): refused outright, like os.symlink, also
        # when both paths lie inside the write roots. A child that makes its own directory
        # links can spell its working directory through one and then retarget it.
        return ("directory junction creation", event + " " + (srepr(args[1]) if n > 1 else ""))
    if event == "_winapi.CreateProcess":
        return ("process start", event)
    if event == "_winapi.OpenProcess":
        if n == 0 or type_(args[0]) is not int_t or args[0] != my_pid:
            return ("access to another process", event + " " + (srepr(args[0]) if n else ""))
        return None
    if event == "_winapi.TerminateProcess":
        h = args[0] if n else None
        if type_(h) is int_t and (h == -1 or h == 0xFFFFFFFFFFFFFFFF or h == 0xFFFFFFFF):
            return None
        return ("signal to another process", event + " " + srepr(h))
    if event == "_winapi.CreateNamedPipe":
        return ("named pipe", event + " " + (srepr(args[0]) if n else ""))
    if event in harmless:
        return None
    return ("unlisted Windows API", event)


def _t_winreg(event, args, R):
    read_events, key_read_only, srepr, type_, int_t, len_ = R
    if event == "winreg.OpenKey":
        access = args[2] if len_(args) > 2 else None
        if type_(access) is not int_t or access & ~key_read_only:
            return ("registry write", event + " access=" + srepr(access))
        return None
    if event in read_events:
        return None
    # CreateKey, SetValue, DeleteKey, DeleteValue, LoadKey, SaveKey, ConnectRegistry,
    # Disable/EnableReflectionKey, and anything unknown: fail closed
    return ("registry write", event)


def _t_check(event, args, C):
    (check_path, exact, norm, within, winapi, winreg_, loopback, frames, srepr,
     nat_ok, nat_bad, ext_ok, ext_names, ext_bad, mod_prefixes, my_pid, net, posix, read_ok_flags, allowed,
     banned_mods, env_bad, chdir, cwd_guard,
     w1, w2, dfd1, dfd2, dfd3, spawn, introspect, rd_events, walk_events, sep, func_attrs,
     function_t, sealed_g,
     type_, issub, int_t, bool_t, str_t, bytes_t, tuple_t, len_) = C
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
        if not write and path is not None and type_(path) is not int_t and \
                type_(path) is not bool_t:
            e = exact(path)
            if e.lower().endswith(".pyc"):
                # a bytecode cache outside the installation is never read: the import system then
                # compiles the module from source (REVIEW-FIX-P4-38f7479 #1b)
                full = norm(e, None)
                if full is None or not within(full, nat_ok) or within(full, nat_bad):
                    return ("bytecode cache outside the Python installation", e)
        return check_path(path, write, "open", None)
    if event in allowed:
        return None
    if event == "os.chdir":             # also raised by os.fchdir (JV-SEC-751)
        return chdir(args)
    if event == "os.putenv" or event == "os.unsetenv":
        # JV-SEC-752: the OpenSSL configuration variables pinned at start-up stay pinned. The
        # key is str on Windows and bytes on POSIX; anything else is refused (exact() raises,
        # fail closed). Every other variable may be set or removed.
        if n == 0:
            return ("protected environment variable", event + " (no name)")
        key = exact(args[0])
        if not posix:
            key = key.upper()
        if key.startswith(env_bad):
            return ("protected environment variable", event + " " + key)
        return None
    if event == "marshal.loads" or event == "code.__new__":
        return frames(event, args)        # REVIEW-FIX-P4-38f7479 #1a / #3
    if event == "marshal.load":
        return ("crafted bytecode", "marshal.load refused (only the import system may unmarshal)")
    if event == "import":
        name = args[0] if n > 0 else None
        fn = args[1] if n > 1 else None
        if type_(name) is str_t:
            if name in banned_mods:
                return ("module import", name)
            for pre in mod_prefixes:
                if name.startswith(pre):
                    return ("module import", name)
        if fn is None:
            return None
        e = exact(fn)
        full = norm(e, None)
        if full is None:
            return ("native extension load", e + " (path cannot be resolved)")
        base = full[full.rfind(sep) + 1:]
        for pre in ext_bad:
            if base.startswith(pre):
                return ("module import", full)
        # native extensions do file/screen/network I/O WITHOUT audit events, so only the base
        # interpreter's own stdlib extension dir is allowed: never venv or base site-packages
        # (Pillow ImageGrab / FreeType read the desktop and C:\Windows\Fonts; REVIEW-FIX-P4-24f7048 F1)
        if within(full, nat_bad) or not within(full, ext_ok):
            return ("native extension load outside the Python installation", full)
        # ... and only the explicitly allowlisted stdlib extensions, by file stem: _tkinter's Tcl
        # wrote outside every root (REVIEW-FIX-P4-24f7048 re-check R1); deny by default
        i = base.find(".")
        stem = base if i < 0 else base[:i]
        if stem not in ext_names:
            return ("native extension load outside the Python installation",
                    full + " (stdlib extension not on the containment allowlist)")
        return None
    if event in rd_events:              # os.listdir, os.scandir, os.getxattr, os.listxattr
        p = args[0] if n > 0 else None
        return check_path("." if p is None else p, False, event, None)
    if event in walk_events or event == "shutil.rmtree":
        # Python-level events: the argument is whatever the caller passed. A str/bytes path is
        # checked here; a path OBJECT is not converted inside the hook (its __fspath__ is model
        # code): the os.scandir / os.remove / os.rmdir events raised next are checked instead
        # (REVIEW-FIX-P4-38f7479 #4)
        p = args[0] if n > 0 else None
        if p is None:
            p = "."
        elif not (issub(type_(p), str_t) or issub(type_(p), bytes_t)):
            return None
        if event == "shutil.rmtree":
            # refused here, BEFORE anything is traversed, when it names the working directory
            # or an ancestor (JV-SEC-751)
            dfd = args[1] if n > 1 else None
            return check_path(p, True, event, dfd) or cwd_guard(p, dfd, event)
        return check_path(p, False, event, args[4] if (event == "os.fwalk" and n > 4) else None)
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
        why = check_path(args[0], True, event, dfd)
        if why is None and event == "os.rmdir":
            why = cwd_guard(args[0], dfd, event)        # JV-SEC-751
        return why
    if event in w2:                     # os.rename, os.link: (src, dst, src_dir_fd, dst_dir_fd)
        if n < 2:
            return ("write outside the private run dir", event + " (no paths)")
        why = (check_path(args[0], True, event, args[2] if n > 2 else None) or
               check_path(args[1], True, event, args[3] if n > 3 else None))
        if why is None and event == "os.rename":
            # JV-SEC-751: os.rename and os.replace both raise this event. EITHER operand: a
            # rename ONTO an empty directory replaces it on POSIX.
            why = (cwd_guard(args[0], args[2] if n > 2 else None, event + " source") or
                   cwd_guard(args[1], args[3] if n > 3 else None, event + " destination"))
        return why
    if event == "os.symlink":
        return ("symlink creation", event + " " + (srepr(args[1]) if n > 1 else ""))
    if event in spawn or event.startswith("os.exec") or event.startswith("os.spawn") or \
            event.startswith("os.posix_spawn"):
        return ("process start", event)
    if event == "os.kill" or event == "os.killpg":
        if n == 0 or type_(args[0]) is not int_t or args[0] != my_pid:
            return ("signal to another process", event + " " + (srepr(args[0]) if n else ""))
        return None
    if event == "object.__setattr__" or event == "object.__delattr__":
        # raised for function __code__/__defaults__/__kwdefaults__ and some type attributes
        # (namedtuple sets __new__.__defaults__ and __module__): a function's __code__ is never
        # rewritten (except types.coroutine's flag change, checked in _t_frames); the other state
        # attributes are refused on the hook's own sealed functions
        obj = args[0] if n > 0 else None
        attr = args[1] if n > 1 else None
        if type_(attr) is not str_t:
            return ("object introspection", event + " " + srepr(attr))
        if attr == "__code__":
            if event == "object.__setattr__":
                return frames(event, args)
            return ("object introspection", event + " " + attr)
        if attr in func_attrs and type_(obj) is function_t and obj.__globals__ is sealed_g:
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
    if event == "socket.__new__":
        if net == "none":
            return ("network", "socket creation refused (net=none)")
        return None
    if event == "socket.connect":
        return ("network", "connect " + (srepr(args[1]) if n > 1 else ""))
    if event == "socket.sendto" or event == "socket.sendmsg":
        return ("network", event)
    if event == "socket.bind":
        addr = args[1] if n > 1 else None
        if net == "loopback-listen" and type_(addr) is tuple_t and len_(addr) >= 1 and \
                loopback(addr[0]):
            return None
        return ("network", "bind " + srepr(addr))
    if event == "socket.getaddrinfo" or event == "socket.gethostbyname" or \
            event == "socket.gethostbyname_ex" or event == "socket.gethostbyaddr" or \
            event == "socket.getnameinfo":
        host = args[0] if n > 0 else None
        if event == "socket.getnameinfo" and type_(host) is tuple_t:
            host = host[0] if len_(host) else None
        if net == "loopback-listen" and loopback(host):
            return None
        return ("network", event + " " + srepr(host))
    if event == "mmap.__new__":
        return ("shared memory / mmap", event)
    return ("unlisted audit event", event)


def _t_frames(event, args, F):
    # Checks that need the CALLER's frame (REVIEW-FIX-P4-38f7479 #1a, #3). While they run, the
    # per-thread token (tid, 1) lets the hook's own sys._getframe / f_code events through
    # (_t_hook). The hook calls no model code here (exact-type checks before every comparison),
    # but a finalizer or signal handler may run in between: the fileio() read below, like any
    # `open` raised meanwhile, is checked by the ordinary path rules (JV-SEC-750).
    (getframe, get_ident, add, discard, fileio, norm, within, nat_ok, nat_bad, cb_code,
     coro_code, code_t, bytes_t, str_t, int_t, function_t, sealed_g, dget, type_, len_) = F
    n = len_(args)
    tok = (get_ident(), 1)
    add(tok)
    try:
        f = getframe(3)     # 0 this frame, 1 _t_check, 2 _t_hook, 3 the code raising the event
        code = f.f_code
        if event == "marshal.loads":
            data = args[0] if n > 0 else None
            if type_(data) is not bytes_t:
                return ("crafted bytecode", "marshal.loads of a non-bytes buffer")
            if code is not cb_code:
                return ("crafted bytecode", "marshal.loads outside the import system")
            bp = dget(f.f_locals, "bytecode_path")
            if type_(bp) is not str_t or not bp.lower().endswith(".pyc"):
                return ("crafted bytecode", "marshal.loads without a .pyc path")
            full = norm(bp, None)
            if full is None or not within(full, nat_ok) or within(full, nat_bad):
                return ("crafted bytecode", "bytecode cache outside the Python installation " + bp)
            fh = fileio(full, "r")   # the resolved path: a later link swap cannot redirect it
            try:
                raw = fh.readall()
            finally:
                fh.close()
            if type_(raw) is not bytes_t or raw[16:] != data:
                return ("crafted bytecode", "marshal data differs from the installed file " + full)
            return None
        if event == "code.__new__":
            co = dget(f.f_locals, "co") if code is coro_code else None
            if type_(co) is code_t and n == 9 and type_(args[0]) is bytes_t and \
                    type_(args[8]) is int_t:
                flags = co.co_flags
                if args[0] == co.co_code and flags & 0x20 and not flags & 0x180 and \
                        args[8] == (flags | 0x100):
                    return None         # types.coroutine: same bytecode, CO_ITERABLE_COROUTINE
            return ("object introspection", "code.__new__ (hand-built or replaced code object)")
        # object.__setattr__(function, "__code__", new)
        obj = args[0] if n > 0 else None
        new = args[2] if n > 2 else None
        if code is coro_code and type_(obj) is function_t and obj.__globals__ is not sealed_g:
            fl = f.f_locals
            co = dget(fl, "co")
            if dget(fl, "func") is obj and type_(co) is code_t and type_(new) is code_t:
                flags = co.co_flags
                if new.co_code == co.co_code and flags & 0x20 and not flags & 0x180 and \
                        new.co_flags == (flags | 0x100):
                    return None
        return ("object introspection", "object.__setattr__ __code__")
    finally:
        discard(tok)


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
    check, report, srepr, PE, IE, BE, get_ident, in_hook, add, discard, tok_ok, str_t, type_ = S
    del S       # REVIEW-FIX-P4-38f7479 #1c: the policy tuple is not left in this frame's locals
    tid = get_ident()
    if tid in in_hook:
        if (tid, 1) in in_hook and event in tok_ok:
            why = None          # the hook's own frame lookups (_t_frames)
        elif (tid, 1) in in_hook and event == "open":
            # JV-SEC-750: an `open` raised while _t_frames holds the token is NOT trusted to be
            # the hook's own .pyc read (a finalizer or signal handler can run on this thread at
            # an eval-breaker point). It takes the ordinary path checks, fail closed; the hook's
            # own read (a .pyc inside the installation, read-only) passes them.
            try:
                why = check(event, args)
            except BE:
                why = ("containment check failed (fail closed)", event)
        else:
            # same thread, re-entered from code run inside the hook: refuse, never skip
            why = ("re-entrant audit event inside the containment hook", event)
    else:
        add(tid)
        try:
            why = check(event, args)
        except BE:
            # fail closed; the exception (and the check frames its traceback holds) is dropped
            why = ("containment check failed (fail closed)", event)
        finally:
            discard(tid)
    del check, get_ident, in_hook, add, discard, tok_ok, BE
    if why is None:
        return None
    detail = why[1]
    if type_(detail) is not str_t:
        detail = srepr(detail)
    msg = report(why[0], detail)
    if why[0] == "module import" or why[0] == "native extension load" or \
            why[0] == "native extension load outside the Python installation":
        # ImportError, so code that probes optional modules (try: import ctypes / except
        # ImportError, e.g. colorama under pytest) degrades as if the module were absent
        exc = IE(msg)
    else:
        exc = PE(msg)
    del report, srepr, PE, IE, str_t, type_
    # raised here, outside any except block and with no cause: the traceback holds only this
    # frame, whose remaining locals are event, args, tid, why, detail, msg and exc
    raise exc from None


def _t_deny(kind, detail, D):
    report, PE = D
    msg = report(kind, detail)
    raise PE(msg) from None


def _seal(template, G, default):
    """`template` rebuilt as a function with NO usable globals/builtins (G is the one shared
    {"__builtins__": {}} dict of a hook, nothing reads it) and one immutable default."""
    import types
    return types.FunctionType(template.__code__, G, template.__name__, (default,), None)


SEALED_TEMPLATES = (_t_exact, _t_srepr, _t_resolve_nt, _t_resolve_posix, _t_fdpath_posix,
                    _t_fdpath_none, _t_is_devnull, _t_within, _t_check_path, _t_chdir,
                    _t_cwd_guard,
                    _t_is_loopback,
                    _t_winapi, _t_winreg, _t_check, _t_frames, _t_report, _t_hook, _t_deny)


def make_hook(cfg, err=None, site_dirs=()):
    """Build the audit hook for `cfg` WITHOUT installing it (install() adds it; tests call it).

    `site_dirs` (JV-SEC-759): the interpreter package directories main() restored under -S
    (`_trusted_site_dirs`). They are read roots and their .pyc files are accepted like the
    installation's own (under -S on 3.12 sys.prefix is the base interpreter, so a venv is no
    longer covered by sys.prefix).

    Returns (hook, deny). `err` is the stream refusals are reported on; its write/flush bound
    methods are captured here, so model code that later replaces sys.stderr (or the stream's
    attributes) cannot hide or hijack the refusal lines."""
    import _io
    import _thread
    import stat as _stat
    import types
    err = sys.stderr if err is None else err
    nt = os.name == "nt"
    G = {"__builtins__": {}}
    _FunctionType = types.FunctionType
    exact = _seal(_t_exact, G, (bytes.decode, str.__str__, sys.getfilesystemencoding(),
                             sys.getfilesystemencodeerrors(), type, issubclass, str, bytes,
                             TypeError))
    srepr = _seal(_t_srepr, G, (type, repr, str, bytes, int, float, bool, tuple, len))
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
    site_dirs = [p for p in site_dirs if type(p) is str and p and os.path.isabs(p)]
    runtime = install_dirs + [os.path.dirname(sys.executable)] + site_dirs + \
        [p for p in sys.path if p and os.path.isabs(p)]
    write_roots = roots(write_cfg)
    # this bootstrap file itself (exactly that file) so tracebacks can show its source lines
    read_roots = roots(read_cfg + runtime + [os.path.abspath(__file__)]) + write_roots
    # <workspace>/.jarvis_runs: refused except this run's own private dir(s) (#5)
    read_exclude = roots(list(cfg.get("read_exclude", [])))
    excl_ok = tuple(w for w in write_roots if within(w, read_exclude))
    temp_dirs = [os.environ.get(k) for k in ("TEMP", "TMP", "TMPDIR")] + ["/tmp", "/var/tmp",
                                                                        "/dev/shm"]
    native_ok = roots(install_dirs + site_dirs)
    native_bad = roots(write_cfg + read_cfg + [t for t in temp_dirs if t])
    # native extension modules: ONLY the base interpreter's stdlib extension dir (Windows:
    # <base_prefix>\DLLs; POSIX: lib/pythonX.Y/lib-dynload), never a venv or site-packages
    # (REVIEW-FIX-P4-24f7048 F1)
    if nt:
        ext_dirs = [os.path.join(p, "DLLs") for p in (sys.base_prefix, sys.base_exec_prefix)]
    else:
        ext_dirs = [os.path.join(p, getattr(sys, "platlibdir", "lib"),
                                 "python%d.%d" % sys.version_info[:2], "lib-dynload")
                    for p in (sys.base_prefix, sys.base_exec_prefix)]
    ext_ok = roots(ext_dirs)
    ext_names = _STDLIB_EXT_ALLOWED if nt else _STDLIB_EXT_ALLOWED | _STDLIB_EXT_ALLOWED_POSIX

    check_path = _seal(_t_check_path, G, (exact, resolve, is_devnull, within, fdpath, write_roots,
                                       read_roots, read_exclude, excl_ok, type, int, bool))
    loopback = _seal(_t_is_loopback, G, (_LOOPBACK_NAMES, type, str, bytes))
    # JV-SEC-751: the working directory the launcher set, captured ONCE here (before any model
    # code runs): resolved path and (st_dev, st_ino). A failure to read the identity, or a file
    # system that reports no file index (st_ino == 0), leaves cwd_id None: every later chdir is
    # then refused (fail closed). The path alone is enough for the rename/removal guard; when
    # even the path cannot be captured, every rename and directory removal is refused too.
    cwd_full = cwd_id = None
    try:
        cwd0 = os.getcwd()
        if type(cwd0) is str:
            cwd_full = resolve(exact(cwd0), None)
    except (OSError, ValueError, TypeError):
        cwd_full = None
    if cwd_full is not None:
        try:
            st0 = os.stat(cwd0)
            if st0.st_ino:
                cwd_id = (st0.st_dev, st0.st_ino)
        except (OSError, ValueError, TypeError):
            cwd_id = None
    chdir = _seal(_t_chdir, G, (exact, resolve, os.stat, cwd_full, cwd_id, type, issubclass, int,
                             str, bytes, len, OSError, ValueError))
    cwd_guard = _seal(_t_cwd_guard, G, (exact, resolve, fdpath, _nt._getfullpathname if nt else None,
                                        cwd_full, os.sep, not nt, type, int, bool, OSError,
                                        ValueError))
    winapi = _seal(_t_winapi, G, (check_path, os.getpid(), _FILE_READ_ONLY_ACCESS, _OPEN_EXISTING,
                               _FILE_FLAG_DELETE_ON_CLOSE, _WINAPI_HARMLESS, srepr, type, int,
                               len))
    winreg_ = _seal(_t_winreg, G, (_WINREG_READ_EVENTS, _KEY_READ_ONLY_ACCESS, srepr, type, int,
                                len))
    # Re-entrancy is tracked PER THREAD (REVIEW-P4-1210 #1); a re-entrant event on the same
    # thread is REFUSED, not skipped (except the hook's own lookups under the (tid, 1) token).
    in_hook = set()
    bext = sys.modules.get("_frozen_importlib_external")
    if bext is None:                                    # pragma: no cover - always frozen in 3.12
        import importlib._bootstrap_external as bext
    frames = _seal(_t_frames, G, (sys._getframe, _thread.get_ident, in_hook.add, in_hook.discard,
                                  _io.FileIO, resolve, within, native_ok, native_bad,
                                  bext._compile_bytecode.__code__, types.coroutine.__code__,
                                  types.CodeType, bytes, str, int, _FunctionType, G, dict.get,
                                  type, len))
    read_ok = 0
    for name in _READ_ONLY_OPEN_FLAG_NAMES:
        read_ok |= getattr(os, name, 0)
    w1 = frozenset({"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.utime",
                    "os.truncate", "os.chflags", "os.lchflags", "os.setxattr", "os.removexattr"})
    w2 = frozenset({"os.rename", "os.link"})
    dfd1 = frozenset({"os.remove", "os.rmdir"})
    dfd2 = frozenset({"os.mkdir", "os.chmod"})
    dfd3 = frozenset({"os.chown", "os.utime"})
    spawn = frozenset({"subprocess.Popen", "os.system", "os.fork", "os.forkpty", "os.startfile",
                       "_winapi.CreateProcess", "pty.spawn", "_posixsubprocess.fork_exec"})
    introspect = frozenset({"gc.get_objects", "gc.get_referrers", "gc.get_referents",
                            "sys.settrace", "sys.setprofile", "sys._current_frames",
                            "sys._current_exceptions", "sys.monitoring.register_callback",
                            "sys.addaudithook", "cpython.PyInterpreterState_New"})
    rd_events = frozenset({"os.listdir", "os.scandir", "os.getxattr", "os.listxattr"})
    check = _seal(_t_check, G, (check_path, exact, resolve, within, winapi, winreg_, loopback,
                             frames, srepr, native_ok, native_bad, ext_ok, ext_names,
                             _BANNED_EXT_PREFIXES,
                             _BANNED_MODULE_PREFIXES,
                             os.getpid(), net, not nt, read_ok, _ALLOWED_EVENTS, _BANNED_MODULES,
                             _PROTECTED_ENV_PREFIXES, chdir, cwd_guard,
                             w1, w2, dfd1, dfd2, dfd3, spawn, introspect, rd_events, _WALK_EVENTS,
                             os.sep, _FUNCTION_STATE_ATTRS, _FunctionType, G,
                             type, issubclass, int, bool, str, bytes, tuple, len))
    report = _seal(_t_report, G, (err.write, err.flush, MARK, NET_MSG, SQLITE_MSG, Exception))
    hook = _seal(_t_hook, G, (check, report, srepr, PermissionError, ImportError, BaseException,
                           _thread.get_ident, in_hook, in_hook.add, in_hook.discard,
                           _TOKEN_EVENTS, str, type))
    deny = _seal(_t_deny, G, (report, PermissionError))
    return hook, deny


def _overlapped_stub():
    """Stands in for the real `_overlapped` extension (never loaded in containment): asyncio's
    windows_events does `import _overlapped` at import time but uses it only inside the Proactor
    event loop, so `import asyncio` works and the Proactor loop fails with this message."""
    import types
    m = types.ModuleType("_overlapped", "JARVIS containment stub: the real _overlapped extension "
                                        "is not loaded (its socket/pipe calls raise no audit "
                                        "event).")

    def __getattr__(name):
        raise AttributeError("_overlapped." + str(name) + " refused by JARVIS containment (raw "
                             "overlapped sockets/pipes raise no audit event; the real module is "
                             "not loaded)")
    m.__getattr__ = __getattr__
    return m


def _trusted_site_dirs():
    """JV-SEC-759: the interpreter's own package directories, restored by main() because the
    launcher passes -S. Only fixed directory names derived from the invoked interpreter are
    returned; no `.pth` file is read and no site customizer runs.

    Python 3.12 under -S leaves sys.prefix at the BASE interpreter even inside a venv (`site`
    is what moves it), so the venv is found the way `site.venv` finds it: a pyvenv.cfg next to
    the invoked executable or one level up. With a venv: its site-packages, plus the base
    interpreter's only if pyvenv.cfg says `include-system-site-packages = true`. Without one: the
    base interpreter's site-packages (on Debian/Ubuntu also its dist-packages; /usr/local is not
    added). Only directories that exist are returned."""
    ver = "python%d.%d" % sys.version_info[:2]
    nt = os.name == "nt"

    def site_of(prefix, system):
        if nt:
            return [os.path.join(prefix, "Lib", "site-packages")]
        libs = ["lib"]
        if getattr(sys, "platlibdir", "lib") != "lib":
            libs.append(sys.platlibdir)
        out = [os.path.join(prefix, lib, ver, "site-packages") for lib in libs]
        if system:
            out += [os.path.join(prefix, "lib", "python3", "dist-packages"),
                    os.path.join(prefix, "lib", ver, "dist-packages")]
        return out

    venv = None
    system_site = True
    exe = sys.executable
    if exe:
        exe_dir = os.path.dirname(os.path.abspath(exe))
        parent = os.path.dirname(exe_dir)
        for cand in (os.path.join(exe_dir, "pyvenv.cfg"), os.path.join(parent, "pyvenv.cfg")):
            if not os.path.isfile(cand):
                continue
            venv = parent
            system_site = False
            try:
                with open(cand, encoding="utf-8") as fh:
                    for line in fh:
                        key, _, val = line.partition("=")
                        if key.strip().lower() == "include-system-site-packages":
                            system_site = val.strip().lower() == "true"
            except (OSError, ValueError):
                system_site = False
            break
    dirs = []
    if venv is not None:
        dirs += site_of(venv, False)
    if system_site:
        for prefix in (sys.base_prefix, sys.base_exec_prefix):
            dirs += site_of(prefix, True)
    out = []
    for d in dirs:
        if d not in out and os.path.isdir(d):
            out.append(d)
    return out


def _restore_site(site_dirs):
    """Put `site_dirs` on sys.path (after the stdlib, as `site` would) and restore the `exit` /
    `quit` / `help` builtins `site` normally adds. Importing `site` under -S has no side effects;
    its main() (the part that processes .pth files and customizers) is never called."""
    for d in site_dirs:
        if d not in sys.path:
            sys.path.append(d)
    try:
        import site
        site.setquit()
        site.sethelper()
    except Exception:       # cosmetic builtins only: a contained run works without them
        pass


def _startup_env_policy():
    """JV-SEC-752 (startup hardening, one place for every caller: code_run / app_test / app_run
    use _common.isolated_env, the approved pytest uses terminal.terminal_env). Before the hook is
    installed and before any model code runs: every inherited OPENSSL* variable is removed,
    OPENSSL_CONF is pinned to os.devnull, and _hashlib is imported so libcrypto initialises under
    that pinned configuration. Afterwards the hook refuses os.putenv / os.unsetenv of those
    names. NOT VERIFIED: that libcrypto would otherwise have loaded a provider named by a planted
    configuration file (the premise of the finding), or that a later OpenSSL call cannot re-read
    the environment; this is hardening, not a boundary."""
    for key in list(os.environ):
        if key.upper().startswith(_PROTECTED_ENV_PREFIXES):
            del os.environ[key]
    os.environ["OPENSSL_CONF"] = os.devnull
    try:
        import _hashlib  # noqa: F401
    except ImportError:         # an interpreter built without OpenSSL: nothing to initialise
        pass


def install(cfg, site_dirs=()):
    for name in ("ctypes", "_ctypes", "_overlapped"):   # nothing at bootstrap imports them
        sys.modules.pop(name, None)
    _startup_env_policy()
    if os.name == "nt":
        sys.modules["_overlapped"] = _overlapped_stub()
    sys.dont_write_bytecode = True      # nothing writes a .pyc that would then be refused
    hook, deny = make_hook(cfg, site_dirs=site_dirs)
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
    site_dirs = _trusted_site_dirs()        # JV-SEC-759: -S; no .pth, no customizers
    _restore_site(site_dirs)
    install(cfg, site_dirs)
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
