"""P4 containment (audit H11 / register candidate C-3): best-effort, NOT a security sandbox.

Real subprocesses. Each hostile action from model-written code is refused or limited and the run
result says so; normal code still runs; app_run can still serve on loopback; the whole child tree
dies on timeout. POSIX rlimit checks skip on Windows (and the Windows job checks skip on POSIX)."""
import json
import os
import socket
import sys
import time
import urllib.request

import pytest

from jarvis_platform.tools import _common, app_builder, code, containment as cm, terminal
from jarvis_platform.tools._common import ToolError

# COUNCIL-fix1215-w2 item 1: these tests run REAL children through the tools on the host path,
# which production now refuses; they use the trusted, default-off opt-in fixture.
pytestmark = pytest.mark.usefixtures("host_containment")

LABEL = "best-effort, NOT a security sandbox"


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    _common.configure_workspace_root(str(root))
    secret = tmp_path / "secret.txt"          # OUTSIDE the workspace root
    secret.write_text("TOP-SECRET")
    yield type("WS", (), {"root": root, "secret": secret, "tmp": tmp_path})
    code.configure()
    app_builder.configure()
    terminal.configure()


def run(src, **kw):
    return code.run(dict({"source": src, "timeout": 30}, **kw))


def denied(r, needle):
    assert any(needle in d for d in r["containment_denials"]), r
    assert r["ok"] is False and "JARVIS containment" in r["stderr"], r


# ---------------------------------------------------------------- normal code
def test_normal_code_runs_in_a_private_dir_inside_the_workspace(ws):
    r = run("import os\nopen('out.txt', 'w').write('hi')\nprint(6 * 7, open('out.txt').read(), os.getcwd())")
    assert r["ok"], r
    out = r["stdout"].split()
    assert out[:2] == ["42", "hi"]
    cwd = os.path.normcase(out[2])
    assert cwd.startswith(os.path.normcase(os.path.realpath(ws.root / ".jarvis_runs")) + os.sep)
    assert "jarvis_code_" in cwd and not os.path.exists(out[2])          # removed after the run
    assert r["containment"] == LABEL and r["containment_denials"] == [] and r["limit_hit"] == []


# ---------------------------------------------------------------- files
def test_read_outside_the_workspace_refused(ws):
    r = run(f"print(open({str(ws.secret)!r}).read())")
    denied(r, "read outside the workspace")
    assert "TOP-SECRET" not in r["stdout"]


def test_listing_outside_the_workspace_refused(ws):
    r = run(f"import os\nprint(os.listdir({str(ws.tmp)!r}))")
    denied(r, "read outside the workspace")


def test_write_outside_refused(ws):
    target = ws.tmp / "pwned.txt"
    r = run(f"open({str(target)!r}, 'w').write('x')")
    denied(r, "write outside the private run dir")
    assert not target.exists()


def test_write_elsewhere_in_the_workspace_refused_and_remove_outside_refused(ws):
    (ws.root / "keep.txt").write_text("k")
    r = run(f"open({str(ws.root / 'other.txt')!r}, 'w').write('x')")
    denied(r, "write outside the private run dir")
    r = run(f"import os\nos.remove({str(ws.secret)!r})")
    denied(r, "write outside the private run dir")
    r = run(f"import os\nos.rename({str(ws.root / 'keep.txt')!r}, 'k2.txt')")
    denied(r, "write outside the private run dir")
    assert ws.secret.exists() and (ws.root / "keep.txt").exists() and not (ws.root / "other.txt").exists()


# ---------------------------------------------------------------- network
def test_socket_to_loopback_port_9_refused(ws):
    r = run("import socket\nsocket.create_connection(('127.0.0.1', 9), timeout=2)")
    denied(r, "network")
    assert "network disabled by JARVIS containment" in r["stderr"]
    r = run("import socket\ns = socket.socket()\ns.connect(('127.0.0.1', 9))")
    denied(r, "network")
    # below the patch: since REVIEW-FIX-P4-38f7479 #2 not even a raw socket object is created
    r = run("import _socket\ns = _socket.socket()\ns.connect(('127.0.0.1', 9))")
    denied(r, "socket creation refused")


def test_resolving_a_host_refused(ws):
    r = run("import socket\nprint(socket.gethostbyname('localhost'))")
    denied(r, "network")
    r = run("import _socket\nprint(_socket.getaddrinfo('example.com', 80))")
    denied(r, "getaddrinfo")


# ---------------------------------------------------------------- processes / native code
def test_spawning_processes_refused(ws):
    r = run("import subprocess, sys\nfor _ in range(50):\n"
            "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])")
    denied(r, "process start")
    r = run("import os\nos.system('echo hi')")
    denied(r, "process start")


def test_ctypes_native_calls_refused(ws):
    lib = "kernel32" if os.name == "nt" else None
    src = ("import ctypes\nctypes.WinDLL('kernel32').GetCurrentProcessId()" if lib else
           "import ctypes, ctypes.util\nctypes.CDLL(ctypes.util.find_library('c') or 'libc.so.6').getpid()")
    r = run(src)
    assert r["ok"] is False and "JARVIS containment" in r["stderr"], r


# ---------------------------------------------------------------- memory / processes (OS layer)
def test_huge_memory_allocation_limited(ws):
    r = run("x = bytearray(1536 * 1024 * 1024)\nprint('allocated', len(x))")
    assert r["ok"] is False and "allocated" not in r["stdout"], r
    assert "memory" in r["limit_hit"], r


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object active-process limit (POSIX uses "
                                           "RLIMIT_NPROC, which is per-user; see the POSIX test)")
def test_job_object_caps_the_process_count():
    # A plain (non-bootstrapped) child, so only the OS layer is in play.
    src = ("import subprocess, sys\nok = 0\nps = []\n"
           "for _ in range(6):\n"
           "    try:\n"
           "        ps.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)']))\n"
           "        ok += 1\n"
           "    except OSError:\n        pass\n"
           "print('started', ok)\n")
    r = cm.run([sys.executable, "-I", "-c", src], cwd=None, timeout=60, env=None,
               limits=cm.Limits(max_processes=3), output_cap=4000)
    # limit 3 in the job: the child itself counts (a venv python.exe is a launcher + the real
    # interpreter, i.e. 2 processes each), so far fewer than 6 sleepers can start
    started = int(r["stdout"].split()[-1])
    assert started < 3, r


def test_whole_child_tree_killed_on_timeout(tmp_path):
    marker = tmp_path / "grandchild-survived.txt"
    grand = f"import time; time.sleep(4); open({str(marker)!r}, 'w').write('alive')"
    src = ("import subprocess, sys, time\n"
           f"subprocess.Popen([sys.executable, '-c', {grand!r}])\n"
           "time.sleep(60)\n")
    t0 = time.monotonic()
    r = cm.run([sys.executable, "-I", "-c", src], cwd=str(tmp_path), timeout=2, env=None,
               limits=cm.Limits(), output_cap=4000)
    elapsed = time.monotonic() - t0
    assert r["timed_out"] is True and elapsed < 2 + 5, (elapsed, r)
    assert any("timeout" in h for h in r["limit_hit"])
    time.sleep(max(0.0, 6 - elapsed))
    assert not marker.exists(), "a grandchild outlived the timeout"


def test_code_run_timeout_returns_promptly(ws):
    t0 = time.monotonic()
    r = run("while True: pass", timeout=2)
    assert r["timed_out"] is True and time.monotonic() - t0 < 2 + 5


@pytest.mark.skipif(os.name != "posix", reason="POSIX rlimits (RLIMIT_AS/CPU/NPROC/FSIZE) do not exist on Windows")
def test_posix_rlimits_applied(ws):
    r = run("import resource as R\nprint([R.getrlimit(x)[0] for x in "
            "(R.RLIMIT_AS, R.RLIMIT_CPU, R.RLIMIT_NPROC, R.RLIMIT_FSIZE)])")
    assert r["ok"], r
    got = json.loads(r["stdout"])
    assert got[0] <= _common.ADDRESS_SPACE and got[1] <= _common.CPU_SECONDS
    assert got[3] <= _common.FILE_SIZE
    import resource
    assert got[2] != resource.RLIM_INFINITY                 # always bounded
    if sys.platform.startswith("linux"):
        # Linux: real-uid ceiling = pre-fork estimate of the uid's tasks + MAX_PROCS
        # (containment.posix_nproc_limit; COUNCIL-nproc-linux-r1). Compare with a fresh count,
        # allowing for same-uid tasks that started or ended between the two snapshots.
        from jarvis_platform.tools import containment as _cm
        now = _cm._uid_task_count(os.getuid())
        assert now is not None
        assert _common.MAX_PROCS < got[2] and abs((got[2] - _common.MAX_PROCS) - now) <= 64, (got[2], now)
    else:
        assert got[2] <= _common.MAX_PROCS


@pytest.mark.skipif(os.name != "posix", reason="POSIX file-size rlimit does not exist on Windows")
def test_posix_file_size_limit(ws):
    # explicit close inside the script: CPython ignores SIGXFSZ, so the write past the limit fails
    # with EFBIG, and an error in the implicit flush at interpreter exit would be swallowed (rc 0)
    r = run("import os\nwith open('big.bin', 'wb') as f:\n"
            f"    f.write(b'x' * ({_common.FILE_SIZE} + 1024))\n"
            "print('WROTE', os.path.getsize('big.bin'))")
    assert r["ok"] is False and "WROTE" not in r["stdout"], r
    assert "File too large" in r["stderr"] or "file size" in r["limit_hit"], r


# ---------------------------------------------------------------- fail closed / who may disable
def test_fails_closed_when_limits_cannot_be_applied(ws, monkeypatch):
    spawned = []
    monkeypatch.setattr(cm, "_check_platform", lambda: (_ for _ in ()).throw(
        cm.ContainmentUnavailable("simulated: no job objects")))
    monkeypatch.setattr(cm.subprocess, "Popen", lambda *a, **k: spawned.append(a))
    with pytest.raises(ToolError, match="refused, nothing was run"):
        run("print(1)")
    assert spawned == []


def test_a_step_cannot_disable_containment(ws):
    r = run(f"print(open({str(ws.secret)!r}).read())", containment=False)
    denied(r, "read outside the workspace")
    assert r["containment"] == LABEL


def test_trusted_wiring_can_disable_and_the_result_says_so(ws):
    code.configure(containment=False)
    r = run("print(6 * 7)")
    assert r["ok"] and r["stdout"].strip() == "42"
    assert r["containment"].startswith("DISABLED")


# ---------------------------------------------------------------- app_test / app_run / pytest
def _scaffold(root, name="demo"):
    app_builder.scaffold({"name": name, "description": "demo"})
    return root / name


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_app_test_is_contained(ws):
    app = _scaffold(ws.root)
    (app / "test_net.py").write_text(
        "import socket, pytest\n"
        "def test_no_net():\n"
        "    with pytest.raises(PermissionError):\n"
        "        socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
        f"def test_no_outside_read():\n"
        f"    with pytest.raises(PermissionError):\n"
        f"        open({str(ws.secret)!r}).read()\n")
    r = app_builder.test({"name": "demo"})
    assert r["ok"], r
    assert "3 passed" in r["stdout"] and r["containment"] == LABEL


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_app_run_still_serves_on_loopback(ws):
    _scaffold(ws.root)
    port = _free_port()
    r = app_builder.serve({"name": "demo", "port": port})
    assert r["ok"] and r["containment"] == LABEL
    try:
        body = ""
        for _ in range(60):
            try:
                body = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1).read().decode()
                break
            except OSError:
                time.sleep(0.25)
        assert "<h1>demo</h1>" in body
    finally:
        assert app_builder.stop(r["pid"]) is True
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1).read()


def test_app_run_policy_loopback_listen_only_no_outbound(ws):
    """The app_run policy (net='loopback-listen'), exercised directly on a contained script."""
    private = _common.run_dir("jarvis_t_")
    script = os.path.join(private, "probe.py")
    with open(script, "w") as f:
        f.write("import socket\nres = []\n"
                "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1); res.append('bind-loopback-ok')\n"
                "for what, fn in (('bind-any', lambda: socket.socket().bind(('0.0.0.0', 0))),\n"
                "                 ('connect', lambda: socket.create_connection(('127.0.0.1', s.getsockname()[1]), 1)),\n"
                "                 ('dns', lambda: socket.getaddrinfo('example.com', 80))):\n"
                "    try:\n        fn(); res.append(what + '-ALLOWED')\n"
                "    except PermissionError:\n        res.append(what + '-denied')\n"
                "print(' '.join(res))\n")
    argv = _common.contained_python([script], private, net="loopback-listen")
    r = _common.run_cmd(argv, cwd=private, timeout=30, env=_common.isolated_env(private), isolate=True)
    assert r["stdout"].split() == ["bind-loopback-ok", "bind-any-denied", "connect-denied", "dns-denied"], r


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_approved_pytest_is_contained(ws):
    pytest.importorskip("pytest")
    (ws.root / "conftest.py").write_text(f"open({str(ws.secret)!r}).read()\n")
    (ws.root / "test_x.py").write_text("def test_x():\n    assert True\n")
    admin = terminal.TOOLS[2]["run"]
    r = admin({"argv": ["python", "-m", "pytest", "-q"], "timeout": 100})
    assert r["ok"] is False and r["containment"] == LABEL, r
    assert any("read outside the workspace" in d for d in r["containment_denials"]), r


# ---------------------------------------------------------------- labels
def test_labelled_everywhere():
    for mod in (code, app_builder, terminal, cm):
        assert "not a security sandbox" in mod.__doc__.lower()
    for spec in code.TOOLS[1:] + app_builder.TOOLS[1:]:
        assert "NOT a security sandbox" in spec["description"], spec["action"]
    notes = os.path.join(os.path.dirname(code.__file__), "BUILD-NOTES.md")
    assert "NOT a security sandbox" in open(notes, encoding="utf-8").read()
