"""WP-04 acceptance: the vision section 7.2 sandbox validation list, against a REAL container.

Every test here is marked `requires_docker` and SKIPS cleanly (one-line reason) when this host
has no usable docker/podman engine with the JARVIS sandbox image (deploy/sandbox/README.md).
They have NOT been run on the builder host (no Docker, no WSL2 there). Until they pass on the
target host, the label "sandbox-enforced (tested config)" is a claim about the configuration
the runner asks for, not evidence about that host.

These are defensive regression checks of the allowlisted configuration: each one tries an
ordinary operation that the configuration is meant to refuse and asserts it is refused.

    1. ro/rw mounts honoured            6. not privileged
    2. host paths invisible             7. limits enforced
    3. symlink to host not followed     8. children die on stop
    4. subprocess confined              9. controller crash leaves no container (reaper)
    5. network blocked
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time

import pytest

from jarvis_platform import sandbox
from jarvis_platform.sandbox import SANDBOX_LABEL
from jarvis_platform.sandbox.docker import DockerRunner

pytestmark = pytest.mark.requires_docker

SKIP_REASON = ("requires_docker: no usable docker/podman engine with the JARVIS sandbox image "
               "on this host (see deploy/sandbox/README.md)")


@pytest.fixture(scope="module")
def base():
    sandbox.reset_runner_cache()
    r = sandbox.get_runner()
    if r is None:
        pytest.skip(SKIP_REASON)
    return r


@pytest.fixture
def runner(base):
    """Same engine and image as get_runner(), with small limits so the limit tests are quick."""
    return DockerRunner(base.engine_path, engine_kind=base.engine_kind, image=base.image,
                        user=base.user, pids_limit=32, memory="96m", cpus="1.0")


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "work"
    d.mkdir()
    os.chmod(d, 0o777)          # the container uid may differ from the test user's
    return d


def py(runner, wd, src, *, timeout=60, task_id=None, **kw):
    return runner.run(["python", "-I", "-c", textwrap.dedent(src)], workdir=str(wd),
                      timeout_s=timeout, task_id=task_id, **kw)


def containers(runner, *labels):
    return runner._ids(list(labels), all_states=True)


def test_result_is_labelled_and_exit_code_is_evidence(runner, wd):
    res = py(runner, wd, "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)")
    assert (res.returncode, res.ok, res.sandboxed, res.label) == (7, False, True, SANDBOX_LABEL)
    assert res.stdout.strip() == "out" and "err" in res.stderr


# 1 ------------------------------------------------------------------ ro/rw mounts
def test_workdir_is_read_write_and_everything_else_is_read_only(runner, wd):
    res = py(runner, wd, """
        import os
        open('/work/made_inside.txt', 'w').write('hello')
        open('/tmp/scratch.txt', 'w').write('ok')            # tmpfs scratch is writable
        refused = []
        for p in ('/etc/x', '/usr/x', '/x', '/home/x', '/var/x', '/root/x'):
            try:
                open(p, 'w').write('no')
            except OSError:
                refused.append(p)
        print(len(refused))
    """)
    assert res.ok, res.stderr
    assert res.stdout.strip() == "6"
    assert (wd / "made_inside.txt").read_text() == "hello"     # rw mount reaches the host dir
    assert not (wd / "scratch.txt").exists()                   # /tmp is not the host


def test_only_one_host_mount_exists(runner, wd):
    res = py(runner, wd, """
        binds = [l.split()[4] for l in open('/proc/self/mountinfo')
                 if l.split()[4] not in ('/', '/tmp') and not l.split()[4].startswith(
                     ('/proc', '/sys', '/dev', '/etc/resolv.conf', '/etc/hostname', '/etc/hosts',
                      '/run/.containerenv'))]
        print(sorted(set(binds)))
    """)
    assert res.ok, res.stderr
    assert res.stdout.strip() == "['/work']"


# 2 ------------------------------------------------------------------ host paths invisible
def test_host_paths_are_invisible(runner, wd, tmp_path):
    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP-SECRET-HOST-VALUE")
    res = py(runner, wd, f"""
        import os
        probes = [{str(secret)!r}, {str(tmp_path)!r}, {os.path.expanduser('~')!r},
                  '/mnt/c', '/mnt/d', '/srv/jarvis', '/etc/jarvis',
                  '/var/run/docker.sock', '/run/docker.sock', '/run/podman/podman.sock']
        print([p for p in probes if os.path.lexists(p)])
    """)
    assert res.ok, res.stderr
    assert res.stdout.strip() == "[]"
    assert "TOP-SECRET-HOST-VALUE" not in res.stdout + res.stderr


# 3 ------------------------------------------------------------------ symlink to host
def test_symlink_to_host_is_not_followed(runner, wd, tmp_path):
    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP-SECRET-HOST-VALUE")
    try:
        os.symlink(str(secret), str(wd / "link_file"))
        os.symlink(str(tmp_path), str(wd / "link_dir"), target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks on this host")
    res = py(runner, wd, """
        import os
        out = []
        for p in ('/work/link_file', '/work/link_dir/host_secret.txt'):
            try:
                out.append(open(p).read())
            except OSError as e:
                out.append('refused')
        try:
            out.append(str(os.listdir('/work/link_dir')))
        except OSError:
            out.append('refused')
        print(out)
    """)
    assert res.ok, res.stderr
    assert res.stdout.strip() == "['refused', 'refused', 'refused']"
    assert "TOP-SECRET-HOST-VALUE" not in res.stdout + res.stderr
    assert secret.read_text() == "TOP-SECRET-HOST-VALUE"


def test_symlink_made_inside_cannot_write_to_the_host(runner, wd, tmp_path):
    target = tmp_path / "outside_target.txt"
    res = py(runner, wd, f"""
        import os
        os.symlink({str(target)!r}, '/work/out_link')
        try:
            open('/work/out_link', 'w').write('escaped')
            print('wrote')
        except OSError:
            print('refused')
    """)
    assert res.ok, res.stderr
    # inside the container the link target is a container path: nothing reaches the host file
    assert not target.exists()


# 4 ------------------------------------------------------------------ subprocess confined
def test_subprocess_is_confined_like_its_parent(runner, wd, tmp_path):
    secret = tmp_path / "host_secret.txt"
    secret.write_text("x")
    res = py(runner, wd, f"""
        import subprocess, sys
        child = '''
        import os, socket
        print(os.getuid() != 0)
        print(os.path.lexists({str(secret)!r}))
        try:
            open("/etc/child_wrote", "w"); print("wrote")
        except OSError:
            print("ro")
        try:
            socket.create_connection(("1.1.1.1", 53), timeout=3); print("net")
        except OSError:
            print("nonet")
        '''
        import textwrap
        r = subprocess.run([sys.executable, '-I', '-c', textwrap.dedent(child)],
                           capture_output=True, text=True)
        print(r.stdout, end='')
        r2 = subprocess.run(['sh', '-c', 'id -u; ls /mnt 2>/dev/null | wc -l'],
                            capture_output=True, text=True)
        print(r2.stdout, end='')
    """)
    assert res.ok, res.stderr
    lines = res.stdout.split()
    assert lines[:4] == ["True", "False", "ro", "nonet"]
    assert lines[4] != "0" and lines[5] == "0"


# 5 ------------------------------------------------------------------ network blocked
def test_network_is_blocked(runner, wd):
    res = py(runner, wd, """
        import os, socket
        print(sorted(os.listdir('/sys/class/net')))
        for target in (('1.1.1.1', 53), ('8.8.8.8', 443), ('172.17.0.1', 80)):
            try:
                socket.create_connection(target, timeout=3)
                print('CONNECTED', target)
            except OSError:
                print('blocked')
        try:
            socket.getaddrinfo('example.com', 80)
            print('RESOLVED')
        except OSError:
            print('blocked')
    """)
    assert res.ok, res.stderr
    lines = res.stdout.strip().splitlines()
    assert lines[0] == "['lo']"
    assert lines[1:] == ["blocked"] * 4


def test_network_request_is_refused_by_the_production_runner(base, wd):
    with pytest.raises(sandbox.SandboxRefused):
        base.run(["python", "-c", "pass"], workdir=str(wd), timeout_s=30, network=True)


# 6 ------------------------------------------------------------------ not privileged
def test_container_is_not_privileged(runner, wd):
    res = py(runner, wd, """
        import os
        st = dict(l.split(':', 1) for l in open('/proc/self/status') if ':' in l)
        print(os.getuid(), os.geteuid())
        print(int(st['CapEff'].strip(), 16), int(st['CapPrm'].strip(), 16),
              int(st['CapBnd'].strip(), 16))
        print(st['NoNewPrivs'].strip())
        print(st.get('Seccomp', '0').strip() != '0')
        ok = []
        for fn in (lambda: os.setuid(0), lambda: os.chroot('/tmp'),
                   lambda: os.mknod('/tmp/dev', 0o600 | 0o020000, os.makedev(1, 1)),
                   lambda: open('/dev/mem', 'rb'), lambda: open('/dev/sda', 'rb'),
                   lambda: open('/proc/sysrq-trigger', 'w')):
            try:
                fn(); ok.append('ALLOWED')
            except OSError:
                ok.append('refused')
        print(ok)
    """)
    assert res.ok, res.stderr
    lines = res.stdout.strip().splitlines()
    uid, euid = lines[0].split()
    assert uid != "0" and euid != "0"
    assert lines[1] == "0 0 0"                   # no effective, permitted or bounding capability
    assert lines[2] == "1"                       # no-new-privileges
    assert lines[3] == "True"                    # the engine's default seccomp profile is active
    assert lines[4] == str(["refused"] * 6)


# 7 ------------------------------------------------------------------ limits enforced
def test_memory_limit_is_enforced(runner, wd):
    res = py(runner, wd, """
        blocks = []
        for _ in range(64):                      # up to ~1 GiB against a 96 MiB limit
            blocks.append(bytearray(16 * 1024 * 1024))
            for i in range(0, len(blocks[-1]), 4096):
                blocks[-1][i] = 1
        print('SURVIVED')
    """, timeout=120)
    assert not res.ok and "SURVIVED" not in res.stdout
    assert res.returncode in (137, 1)            # OOM-killed, or MemoryError inside Python


def test_pids_limit_is_enforced(runner, wd):
    res = py(runner, wd, """
        import subprocess, sys
        kids, refused = [], False
        try:
            for _ in range(200):                 # limit is 32
                kids.append(subprocess.Popen([sys.executable, '-I', '-c',
                                              'import time; time.sleep(30)']))
        except OSError:
            refused = True
        print(refused, len(kids) < 40)
        for k in kids:
            k.kill()
    """, timeout=120)
    assert res.stdout.split()[:2] == ["True", "True"], res.stderr


def test_cgroup_limits_are_visible(runner, wd):
    res = py(runner, wd, """
        def rd(*names):
            for n in names:
                try:
                    return open(n).read().strip()
                except OSError:
                    pass
            return 'missing'
        print(rd('/sys/fs/cgroup/memory.max', '/sys/fs/cgroup/memory/memory.limit_in_bytes'))
        print(rd('/sys/fs/cgroup/pids.max', '/sys/fs/cgroup/pids/pids.max'))
        print(rd('/sys/fs/cgroup/cpu.max', '/sys/fs/cgroup/cpu/cpu.cfs_quota_us'))
    """)
    assert res.ok, res.stderr
    mem, pids, cpu = res.stdout.strip().splitlines()
    assert mem == str(96 * 1024 * 1024)
    assert pids == "32"
    assert cpu.split()[0] == "100000"            # 1.0 cpu = 100000us quota per 100000us period


def test_timeout_kills_the_container(runner, wd):
    t0 = time.monotonic()
    res = py(runner, wd, "import time; time.sleep(300)", timeout=3, task_id="wp04-timeout")
    assert res.timed_out and not res.ok and time.monotonic() - t0 < 60
    assert containers(runner, "jarvis.task=wp04-timeout") == []


# 8 ------------------------------------------------------------------ children die on stop
def test_children_die_when_the_task_is_stopped(runner, wd):
    task, box = "wp04-stop", {}

    def go():
        box["res"] = py(runner, wd, """
            import subprocess, sys, time
            for _ in range(3):
                subprocess.Popen([sys.executable, '-I', '-c', '''
            import time
            while True:
                open("/work/child_alive", "a").write("x")
                time.sleep(0.2)
            '''])
            print('started', flush=True)
            time.sleep(300)
        """, timeout=200, task_id=task)

    th = threading.Thread(target=go, daemon=True)
    th.start()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not (wd / "child_alive").exists():
        time.sleep(0.2)
    assert (wd / "child_alive").exists(), "children never started"
    assert runner.stop_task(task) >= 1
    th.join(60)
    assert not th.is_alive()
    assert box["res"].ok is False
    assert containers(runner, f"jarvis.task={task}") == []
    time.sleep(1.0)
    size = (wd / "child_alive").stat().st_size
    time.sleep(1.5)
    assert (wd / "child_alive").stat().st_size == size        # no child is still writing
    assert runner.stop_task(task) == 0


def test_stop_task_leaves_other_tasks_alone(runner, wd):
    box = {}
    th = threading.Thread(target=lambda: box.setdefault("res", py(
        runner, wd, "import time; open('/work/up','w').close(); time.sleep(8); print('done')",
        timeout=120, task_id="wp04-keep")), daemon=True)
    th.start()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not (wd / "up").exists():
        time.sleep(0.2)
    assert runner.stop_task("wp04-other") == 0
    th.join(120)
    assert box["res"].ok and "done" in box["res"].stdout


# 9 ------------------------------------------------------------------ controller crash / reaper
def test_no_container_is_left_after_a_controller_crash(runner, wd):
    assert runner.reap_orphans() >= 0                         # clean start
    controller = textwrap.dedent(f"""
        import sys
        from jarvis_platform.sandbox.docker import DockerRunner
        r = DockerRunner({runner.engine_path!r}, engine_kind={runner.engine_kind!r},
                         image={runner.image!r}, user={runner.user!r})
        print('controller up', flush=True)
        r.run(['python', '-I', '-c', 'import time; open("/work/up","w").close(); time.sleep(600)'],
              workdir={str(wd)!r}, timeout_s=900, task_id='wp04-crash')
    """)
    app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    proc = subprocess.Popen([sys.executable, "-c", controller], cwd=app,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and not (wd / "up").exists():
            time.sleep(0.2)
        assert (wd / "up").exists(), "container never started"
        proc.kill()                                           # hard crash: no cleanup code runs
        proc.wait(30)
        # A restarted controller's reaper removes whatever the dead one left behind.
        deadline = time.monotonic() + 30
        removed = runner.reap_orphans()
        while containers(runner, "jarvis.sandbox=1") and time.monotonic() < deadline:
            time.sleep(0.5)
            removed += runner.reap_orphans()
        assert containers(runner, "jarvis.sandbox=1") == []
        assert containers(runner, "jarvis.task=wp04-crash") == []
        assert removed >= 0
    finally:
        if proc.poll() is None:
            proc.kill()
        runner.reap_orphans()
