"""JV-REL-205 (COUNCIL-fix1215-w3 item 17): the infrastructure tool's default runner and the
workspace-isolation git launches outside a scope close run through daemon.procs.run, so HALT
(the halt watcher's kill_all) and kill_task reach them, with task attribution, timeout,
exit-code and text/bytes behaviour preserved. A launch-site audit (AST) pins every remaining
direct process launch in jarvis_platform to a named, reviewed exemption.

Disposable children only: a Python child that sleeps; nothing else is started or killed.
WhatsApp's Playwright browser stays a named, DEFERRED exemption (ruling item 17, GOV-101).
"""
import ast
import os
import pathlib
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from jarvis_platform.daemon import procs
from jarvis_platform.daemon.procs import HaltWatcher
from jarvis_platform.tier3.ops import infrastructure as infra
from jarvis_platform.workspace import isolation as iso
from tests.platform.daemon.test_halt_watcher_wp05 import alive, wait_dead

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]
PLATFORM = pathlib.Path(__file__).resolve().parents[3] / "jarvis_platform"


@pytest.fixture(autouse=True)
def _clean_registry():
    yield
    procs.kill_all()
    procs.set_current_task(None)
    procs._halted.clear()
    procs.drain_errors()


def _start(call):
    """Run `call` in a thread; return (thread, box) where box gets the result or exception."""
    box = {}

    def body():
        try:
            box["result"] = call()
        except BaseException as exc:          # noqa: BLE001  (recorded for the assertion)
            box["error"] = exc
    t = threading.Thread(target=body, daemon=True)
    t.start()
    return t, box


def _wait_registered(task, within=20.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < within:
        if (procs.registered().get(task) or {}).get("processes"):
            return
        time.sleep(0.05)
    pytest.fail(f"no process registered to task {task!r} within {within} s")


class _Halted:
    def status(self):
        return SimpleNamespace(halted=True, detail="TEST halt")


LAUNCHERS = {
    "infra-default-runner": lambda: infra._default_runner(SLEEP),
    "isolation-launch": lambda: iso._launch(SLEEP, dict(capture_output=True, timeout=45,
                                                         shell=False)),
}


@pytest.mark.parametrize("launcher", sorted(LAUNCHERS))
def test_kill_task_reaches_the_launch(launcher):
    task = f"rel205-kill-{launcher}"
    procs.set_current_task(task)
    t, box = _start(LAUNCHERS[launcher])
    _wait_registered(task)
    t0 = time.monotonic()
    assert procs.kill_task(task) >= 1
    t.join(timeout=15)
    assert not t.is_alive() and time.monotonic() - t0 < 15
    assert box["result"].returncode != 0            # killed, not completed


@pytest.mark.parametrize("launcher", sorted(LAUNCHERS))
def test_halt_watcher_reaches_the_launch(launcher):
    task = f"rel205-halt-{launcher}"
    procs.set_current_task(task)
    t, box = _start(LAUNCHERS[launcher])
    _wait_registered(task)
    assert HaltWatcher(SimpleNamespace(kill_switch=_Halted(), audit=None), 0.2).poll_once() is True
    t.join(timeout=15)
    assert not t.is_alive() and box["result"].returncode != 0


def test_launch_is_attributed_to_the_current_task():
    procs.set_current_task("rel205-attr")
    t, _box = _start(lambda: infra._default_runner(SLEEP))
    _wait_registered("rel205-attr")
    assert procs.registered()["rel205-attr"]["processes"] >= 1
    procs.kill_task("rel205-attr")
    t.join(timeout=15)


# ------------------------------------------------------------------ normal results unchanged
def test_infra_default_runner_returns_text_and_exit_code():
    p = infra._default_runner([sys.executable, "-c", "print('active'); raise SystemExit(3)"])
    assert p.returncode == 3 and p.stdout.strip() == "active" and isinstance(p.stdout, str)


def test_health_check_still_works_through_the_default_runner():
    mon = infra.HealthMonitor(systemd=["rel205-unit"])
    h = mon.check()
    assert "systemd:rel205-unit" in h["services"] and h["healthy"] is False


def test_isolation_launch_keeps_bytes_text_exit_code_and_timeout():
    code = "import sys; sys.stdout.buffer.write(b'\\xff\\x00ok'); sys.exit(4)"
    p = iso._launch([sys.executable, "-c", code], dict(capture_output=True, timeout=30,
                                                      shell=False))
    assert p.returncode == 4 and p.stdout == b"\xff\x00ok"            # bytes when text unset
    p = iso._launch([sys.executable, "-c", "print('hé')"],
                    dict(capture_output=True, timeout=30, shell=False, text=True,
                         encoding="utf-8", errors="replace"))
    assert p.returncode == 0 and p.stdout.strip() == "hé"
    with pytest.raises(subprocess.TimeoutExpired):
        iso._launch(SLEEP, dict(capture_output=True, timeout=0.5, shell=False))


def test_isolation_git_result_unchanged(tmp_path):
    p = iso._git(["--version"], str(tmp_path), check=False)
    assert p.returncode == 0 and p.stdout.startswith("git version")
    b = iso._git(["--version"], str(tmp_path), check=False, text=False)
    assert isinstance(b.stdout, bytes) and b.stdout.startswith(b"git version")


# ------------------------------------------------------------------ launch-site audit
_LAUNCH_ATTRS = {("subprocess", n) for n in ("run", "Popen", "call", "check_call",
                                             "check_output", "getoutput", "getstatusoutput")}
_LAUNCH_ATTRS |= {("os", n) for n in ("system", "popen", "startfile", "posix_spawn",
                                      "posix_spawnp", "fork", "forkpty")}
_LAUNCH_PREFIX = {("os", "spawn"), ("os", "exec"), ("asyncio", "create_subprocess_")}
_BROWSER = {"launch", "launch_persistent_context"}

# (module path under jarvis_platform, enclosing function) -> why it may launch directly
EXEMPT = {
    ("tools/containment.py", "_posix_popen"): "the tracked spawn primitive itself (POSIX)",
    ("tools/containment.py", "spawn"): "the tracked spawn primitive itself (Windows job)",
    ("sandbox/docker.py", "_default_launcher"): "container engine CLI (WP-04 runner)",
    ("workspace/isolation.py", "_guarded_git"):
        "tracked scope-close git: Popen then procs.register under the scope-close guard",
    ("tools/batch2/whatsapp.py", "playwright_sender"):
        "DEFERRED by COUNCIL-fix1215-w3 item 17: browser lifetime not yet controllable from "
        "HALT and kill_task; tier 3 and outside Night Shift (GOV-101)",
    ("sim/services.py", "whatsapp_browser_available"): "simulator probe only, not a tool path",
    # merge trial (W6b JV-SEC-512 x W3 JV-REL-205): named for the reviewer; not a task child
    ("api/server.py", "_acl_cmd"): "API token-file ACL check at API start (icacls / whoami, Windows, 30 s timeout): runs outside any task",
}


def _launch_sites():
    sites = []
    for path in sorted(PLATFORM.rglob("*.py")):
        rel = path.relative_to(PLATFORM).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        stack = []

        class V(ast.NodeVisitor):
            def _fn(self, node):
                stack.append(node.name)
                self.generic_visit(node)
                stack.pop()
            visit_FunctionDef = visit_AsyncFunctionDef = _fn

            def visit_Call(self, node):
                f = node.func
                if isinstance(f, ast.Attribute):
                    base = f.value.id if isinstance(f.value, ast.Name) else None
                    hit = (base, f.attr) in _LAUNCH_ATTRS or any(
                        base == b and f.attr.startswith(p) for b, p in _LAUNCH_PREFIX)
                    if hit or f.attr in _BROWSER:
                        outer = next((s for s in stack if s not in ("send", "run", "body")),
                                     stack[0] if stack else "<module>")
                        sites.append((rel, stack[0] if stack else "<module>", outer,
                                      node.lineno, f.attr))
                self.generic_visit(node)
        V().visit(tree)
    return sites


def test_every_direct_launch_site_is_a_named_exemption():
    unexpected = [(rel, fn, line, attr) for rel, fn, _o, line, attr in _launch_sites()
                  if (rel, fn) not in EXEMPT]
    assert unexpected == [], unexpected


def test_infra_and_isolation_have_no_direct_launch_outside_the_exemption():
    for rel, fn, _o, _line, _attr in _launch_sites():
        if rel == "tier3/ops/infrastructure.py":
            pytest.fail("infrastructure launches a process directly")
        if rel == "workspace/isolation.py":
            assert fn == "_guarded_git"
    assert all(reason for reason in EXEMPT.values())
