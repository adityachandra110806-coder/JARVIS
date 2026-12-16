"""WP-04 acceptance: the vision section 7.2 sandbox validation list, against a REAL container.

Every test here is marked `requires_docker` and SKIPS cleanly (one-line reason) when this host
has no usable docker/podman engine with the JARVIS sandbox image (deploy/sandbox/README.md).
They have NOT been run on the builder host (no Docker, no WSL2 there). Until they pass on the
target host, the label "sandbox-enforced (tested config)" is a claim about the configuration
the runner asks for, not evidence about that host.

These are defensive regression checks of the allowlisted configuration: each one tries an
ordinary operation that the configuration is meant to refuse and asserts it is refused.

Added by the REVIEW-wp04 fix round (also never run on the builder host): `.git` read-only (F3),
read-only rootfs proven by statvfs/mountinfo (F5), timeout during container start (F6), the env
allowlist and run_cmd/code_run/pytest end to end, the base-image digest pin (F12: FAILS while
deploy/sandbox/Dockerfile is PIN-PENDING), and the rootless/rootful engine report (F4).

    1. ro/rw mounts honoured            6. not privileged
    2. host paths invisible             7. limits enforced
    3. symlink to host not followed     8. children die on stop
    4. subprocess confined              9. controller crash leaves no container (reaper)
    5. network blocked
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
import threading
import time
import uuid

import pytest

from jarvis_platform import sandbox
from jarvis_platform.sandbox import SANDBOX_LABEL
from jarvis_platform.sandbox.docker import CONTROLLER_LABEL_KEY, SANDBOX_MARK_LABEL, DockerRunner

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
                        user=base.user, pids_limit=32, memory="96m", cpus="1.0",
                        userns_keep_id=base.userns_keep_id)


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


def gone(runner, *labels, wait_s=10.0):
    """True once no container carries the labels. `--rm` removal is asynchronous, so poll
    (REVIEW-wp04 F11) instead of asserting right after a kill."""
    deadline = time.monotonic() + wait_s
    while containers(runner, *labels):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.25)
    return True


# Printed by container code: is `/` mounted read-only? Two independent readings (REVIEW-wp04 F5).
# A non-root uid gets EACCES on /etc even WITHOUT --read-only, so a failed write proves nothing;
# these do: they are False/rw when the flag is dropped.
RO_PROBE = '''
import os
print(bool(os.statvfs("/").f_flag & os.ST_RDONLY))
root = [l.split() for l in open("/proc/self/mountinfo") if l.split()[4] == "/"][-1]
print("ro" in root[5].split(","))
'''


def test_result_is_labelled_and_exit_code_is_evidence(runner, wd):
    res = py(runner, wd, "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)")
    assert (res.returncode, res.ok, res.sandboxed, res.label) == (7, False, True, SANDBOX_LABEL)
    assert res.stdout.strip() == "out" and "err" in res.stderr


# 1 ------------------------------------------------------------------ ro/rw mounts
def test_workdir_is_read_write_and_everything_else_is_read_only(runner, wd):
    res = py(runner, wd, RO_PROBE + """
import errno
open('/work/made_inside.txt', 'w').write('hello')
open('/tmp/scratch.txt', 'w').write('ok')            # tmpfs scratch is writable
print(bool(os.statvfs('/work').f_flag & os.ST_RDONLY), bool(os.statvfs('/tmp').f_flag & os.ST_RDONLY))
refused = []
for p in ('/etc/x', '/usr/x', '/x', '/home/x', '/var/x', '/root/x'):
    try:
        open(p, 'w').write('no')
    except OSError:
        refused.append(p)
print(len(refused))
# a path the run uid may otherwise write: HOME is /tmp (tmpfs, writable); the image's /work
# mount point is the bind. Anything else writable would have to be on the rootfs: none is.
try:
    os.mkdir('/work/../made_on_rootfs')
    print('MADE')
except OSError as e:
    print(e.errno in (errno.EROFS, errno.EACCES))
    """)
    assert res.ok, res.stderr
    lines = res.stdout.strip().splitlines()
    assert lines[0] == "True", "statvfs('/') is not ST_RDONLY: --read-only is not in force"
    assert lines[1] == "True", "the / mount is not 'ro' in mountinfo: --read-only is not in force"
    assert lines[2] == "False False"                           # /work and /tmp are writable mounts
    assert lines[3] == "6" and lines[4] == "True"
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


def test_git_metadata_is_read_only_inside_the_container(runner, wd):
    """REVIEW-wp04 F3: with a `.git` FILE (linked worktree) the only extra host mount is that
    file, read-only: container code cannot repoint, rewrite, remove or replace it."""
    original = "gitdir: /nonexistent/host/repo/.git/worktrees/t1\n"
    (wd / ".git").write_text(original)
    os.chmod(wd / ".git", 0o666)                 # file mode would allow the write; the mount must not
    res = py(runner, wd, """
        import os
        binds = sorted(set(l.split()[4] for l in open('/proc/self/mountinfo')
                           if l.split()[4].startswith('/work')))
        print(binds)
        git = [l.split() for l in open('/proc/self/mountinfo') if l.split()[4] == '/work/.git'][-1]
        print('ro' in git[5].split(','))
        out = []
        for fn in (lambda: open('/work/.git', 'w').write('gitdir: /work/evil\\n'),
                   lambda: open('/work/.git', 'a').write('x'),
                   lambda: os.remove('/work/.git'),
                   lambda: os.rename('/work/.git', '/work/.git.bak'),
                   lambda: (open('/work/other', 'w').close(),
                            os.rename('/work/other', '/work/.git')),
                   lambda: os.chmod('/work/.git', 0o777)):
            try:
                fn(); out.append('ALLOWED')
            except OSError:
                out.append('refused')
        print(out)
        print(open('/work/.git').read() == %r)
        open('/work/still_rw.txt', 'w').write('ok')
    """ % original)
    assert res.ok, res.stderr
    lines = res.stdout.strip().splitlines()
    assert lines[0] == "['/work', '/work/.git']"
    assert lines[1] == "True"
    assert lines[2] == str(["refused"] * 6)
    assert lines[3] == "True"
    assert (wd / ".git").read_text() == original and not (wd / ".git.bak").exists()
    assert (wd / "still_rw.txt").read_text() == "ok"


def test_git_directory_is_read_only_inside_the_container(runner, wd):
    (wd / ".git").mkdir()
    os.chmod(wd / ".git", 0o777)
    (wd / ".git" / "config").write_text("[core]\n")
    os.chmod(wd / ".git" / "config", 0o666)
    res = py(runner, wd, """
        import os
        out = []
        for fn in (lambda: open('/work/.git/config', 'a').write('[x]'),
                   lambda: open('/work/.git/hooks_new', 'w').write('x'),
                   lambda: os.mkdir('/work/.git/hooks')):
            try:
                fn(); out.append('ALLOWED')
            except OSError:
                out.append('refused')
        print(out)
    """)
    assert res.ok, res.stderr
    assert res.stdout.strip() == str(["refused"] * 3)
    assert (wd / ".git" / "config").read_text() == "[core]\n"
    assert sorted(os.listdir(wd / ".git")) == ["config"]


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
        print("ro" if os.statvfs("/").f_flag & os.ST_RDONLY else "ROOTFS-WRITABLE")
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
    # "ro" is the child's own statvfs("/") reading (F5): it fails when --read-only is dropped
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


def test_pids_limit_is_enforced(base, wd):
    # REVIEW-wp04 F8: tiny `sleep` children and a roomy memory limit, so the 32-pid limit is what
    # stops the loop (200 Python children under 96 MiB would be OOM-killed first).
    roomy = DockerRunner(base.engine_path, engine_kind=base.engine_kind, image=base.image,
                         user=base.user, pids_limit=32, memory="512m", cpus="1.0",
                         userns_keep_id=base.userns_keep_id)
    res = py(roomy, wd, """
        import subprocess
        kids, refused = [], False
        try:
            for _ in range(200):                 # limit is 32
                kids.append(subprocess.Popen(['sleep', '30']))
        except OSError:
            refused = True
        print(refused, len(kids) < 40, len(kids) >= 16)
        for k in kids:
            k.kill()
    """, timeout=120)
    assert res.returncode == 0, (res.returncode, res.stderr)   # not OOM-killed (137)
    assert res.stdout.split()[:3] == ["True", "True", "True"], res.stderr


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
    assert gone(runner, "jarvis.task=wp04-timeout")


def test_timeout_shorter_than_container_start_leaves_no_container(runner, wd):
    """REVIEW-wp04 F6: the timeout fires while the engine is still creating the container, so
    kill-by-name can miss it; the by-name cleanup must still leave nothing behind."""
    for i in range(3):
        res = py(runner, wd, "import time; time.sleep(300)", timeout=0.05, task_id="wp04-faststop")
        assert res.timed_out and not res.ok
    assert gone(runner, "jarvis.task=wp04-faststop", wait_s=20.0)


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
    assert gone(runner, f"jarvis.task={task}")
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
# JV-SEC-1458 (COUNCIL-fix1215-w6c-RULING.md item 20): the crash test reaps and lists ONLY the
# containers of its own, test-owned controller label (teardown included); an unfiltered reap
# would remove every jarvis.sandbox=1 container on the engine (Night Shift's, a daemon's, another
# controller's). It also refuses to run while Night Shift is active or its status is unknown.
NIGHTSHIFT_UNITS = ("jarvis-nightshift.service", "jarvis-nightshift.timer")


def night_shift_refusal():
    """None when systemctl reports every Night Shift unit inactive (or failed); otherwise the
    refusal reason. No systemctl, no answer, or an unparseable answer is indeterminate: refuse."""
    exe = shutil.which("systemctl")
    if exe is None:
        return "Night Shift status indeterminate: no systemctl on this host"
    try:
        p = subprocess.run([exe, "is-active", *NIGHTSHIFT_UNITS], capture_output=True,
                           text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Night Shift status indeterminate: {exc}"
    states = p.stdout.split()
    if len(states) != len(NIGHTSHIFT_UNITS):
        return f"Night Shift status indeterminate: systemctl answered {p.stdout.strip()!r}"
    if not all(s in ("inactive", "failed") for s in states):
        return f"Night Shift active or indeterminate: {dict(zip(NIGHTSHIFT_UNITS, states))}"
    return None


def crash_controller_label():
    return f"test-crash-{uuid.uuid4().hex[:16]}"


def own_containers(runner, label, *labels):
    return containers(runner, SANDBOX_MARK_LABEL, f"{CONTROLLER_LABEL_KEY}={label}", *labels)


def reap_own(runner, label):
    return runner.reap_orphans(controller=label)


def test_no_container_is_left_after_a_controller_crash(runner, wd):
    refusal = night_shift_refusal()
    if refusal is not None:
        pytest.skip(f"refused (JV-SEC-1458): {refusal}")
    label = crash_controller_label()
    assert reap_own(runner, label) >= 0                       # clean start (own label only)
    controller = textwrap.dedent(f"""
        import sys
        from jarvis_platform import sandbox
        from jarvis_platform.sandbox.docker import DockerRunner
        sandbox.set_controller({label!r})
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
        removed = reap_own(runner, label)
        while own_containers(runner, label) and time.monotonic() < deadline:
            time.sleep(0.5)
            removed += reap_own(runner, label)
        assert own_containers(runner, label) == []
        assert own_containers(runner, label, "jarvis.task=wp04-crash") == []
        assert removed >= 0
    finally:
        if proc.poll() is None:
            proc.kill()
        reap_own(runner, label)


class _FakeEngine:
    """In-memory engine for `ps -q --no-trunc -a --filter label=...` and `rm -f <ids>`."""

    def __init__(self, table):
        self.table = dict(table)          # id -> set of "key=value" labels
        self.calls = []

    def __call__(self, args, timeout=None):
        self.calls.append(list(args))
        if args[:1] == ["ps"]:
            want = [args[i + 1][len("label="):] for i, a in enumerate(args) if a == "--filter"]
            ids = [i for i, labels in self.table.items() if all(w in labels for w in want)]
            return 0, "\n".join(ids) + "\n", ""
        if args[:2] == ["rm", "-f"]:
            gone_ = [i for i in args[2:] if self.table.pop(i, None) is not None]
            return 0, "\n".join(gone_) + "\n", ""
        return 1, "", "unexpected engine command"


def test_crash_reap_removes_the_tests_orphan_and_preserves_foreign_containers():
    """Fake engine (no docker needed): the crash test's reap removes only its own orphan."""
    label = crash_controller_label()
    own, daemon, other, api = ("a" * 64, "b" * 64, "c" * 64, "d" * 64)
    fake = _FakeEngine({
        own: {SANDBOX_MARK_LABEL, f"{CONTROLLER_LABEL_KEY}={label}", "jarvis.task=wp04-crash"},
        daemon: {SANDBOX_MARK_LABEL, f"{CONTROLLER_LABEL_KEY}=jarvis-daemon", "jarvis.task=ns-1"},
        other: {SANDBOX_MARK_LABEL, f"{CONTROLLER_LABEL_KEY}={crash_controller_label()}"},
        api: {SANDBOX_MARK_LABEL, f"{CONTROLLER_LABEL_KEY}=proc-4242"},
    })
    r = DockerRunner("fake-engine", user="1000:1000")
    r._engine = fake
    assert own_containers(r, label) == [own]
    assert reap_own(r, label) == 1
    assert own_containers(r, label) == []
    assert own_containers(r, label, "jarvis.task=wp04-crash") == []
    assert set(fake.table) == {daemon, other, api}            # foreign containers preserved
    rm_calls = [c for c in fake.calls if c[:2] == ["rm", "-f"]]
    assert rm_calls == [["rm", "-f", own]]


@pytest.mark.parametrize("which, answer, refused", [
    (None, None, True),                                      # no systemctl: indeterminate
    ("/bin/systemctl", OSError("boom"), True),                # cannot ask: indeterminate
    ("/bin/systemctl", "", True),                             # no systemd answer: indeterminate
    ("/bin/systemctl", "active\ninactive\n", True),           # a run in progress
    ("/bin/systemctl", "inactive\nactive\n", True),           # timer armed
    ("/bin/systemctl", "activating\ninactive\n", True),
    ("/bin/systemctl", "inactive\ninactive\n", False),
    ("/bin/systemctl", "failed\ninactive\n", False),
])
def test_night_shift_refusal_with_stubbed_systemctl(monkeypatch, which, answer, refused):
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(cmd, 0 if answer.startswith("active") else 3, answer, "")

    monkeypatch.setattr(shutil, "which", lambda name: which)
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert (night_shift_refusal() is not None) is refused
    if which is not None:
        assert seen == [[which, "is-active", *NIGHTSHIFT_UNITS]]

# ------------------------------------------------------------------ env allowlist (real engine)
def test_daemon_secrets_never_reach_the_container(runner, wd, monkeypatch):
    monkeypatch.setenv("JARVIS_WP04_DAEMON_SECRET", "daemon-secret-value")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-daemon-key")
    res = py(runner, wd, """
        import json, os
        print(json.dumps(dict(os.environ)))
    """, env={"LANG": "C.UTF-8", "TZ": "UTC", "JARVIS_WP04_STEP_SECRET": "step-secret-value",
              "HOME": "/work", "PYTHONPATH": "/work/evil", "LD_PRELOAD": "/work/x.so"})
    assert res.ok, res.stderr
    import json
    seen = json.loads(res.stdout)
    assert seen.get("LANG") == "C.UTF-8" and seen.get("TZ") == "UTC"     # allowlisted: passed
    assert seen.get("HOME") == "/tmp" and seen.get("TMPDIR") == "/tmp"   # fixed by the runner
    for key in ("JARVIS_WP04_DAEMON_SECRET", "ANTHROPIC_API_KEY", "JARVIS_WP04_STEP_SECRET",
                "PYTHONPATH", "LD_PRELOAD"):
        assert key not in seen, key
    blob = res.stdout + res.stderr
    assert "daemon-secret-value" not in blob and "sk-daemon-key" not in blob
    assert "step-secret-value" not in blob
    assert not [k for k in seen if k.startswith("JARVIS_")]


# ------------------------------------------------------------------ run_cmd end to end
@pytest.fixture
def routed_ws(base, tmp_path, monkeypatch):
    """A registered task workspace that is a SUBDIRECTORY of the tools' workspace root (F2),
    with the production get_runner() runner behind the run_cmd hook."""
    from jarvis_platform.sandbox import routing
    from jarvis_platform.tools import _common
    root = tmp_path / "root"
    ws = root / "night" / "wp04-e2e"
    ws.mkdir(parents=True)
    os.chmod(ws, 0o777)
    _common.configure_workspace_root(str(root))
    monkeypatch.setattr(routing, "get_runner", lambda: base)
    routing.register_task_workspace("wp04-e2e", str(ws))
    try:
        yield ws
    finally:
        routing.unregister_task_workspace("wp04-e2e")
        _common.configure_workspace_root(None)


IN_CONTAINER_SRC = (
    "import os, socket\n"
    "print(os.getcwd())\n"
    "print(sorted(os.listdir('/sys/class/net')))\n"
    "print(bool(os.statvfs('/').f_flag & os.ST_RDONLY))\n"
    "print(os.environ.get('HOME'), 'PATH_FROM_HOST' in os.environ)\n")


def test_code_run_end_to_end_runs_in_the_container(routed_ws):
    from jarvis_platform.sandbox import routing
    from jarvis_platform.tools import code
    with routing.active_task("wp04-e2e"):
        res = code.run({"source": IN_CONTAINER_SRC, "timeout": 60})
    assert routing.was_sandboxed(res) and res["ok"] is True, res
    assert res["containment"] == SANDBOX_LABEL and res["sandbox_task"] == "wp04-e2e"
    lines = res["stdout"].strip().splitlines()
    assert lines[0].startswith("/work/.jarvis_runs/jarvis_code_")   # run dir inside the worktree
    assert lines[1] == "['lo']" and lines[2] == "True" and lines[3] == "/tmp False"
    assert not (routed_ws.parent.parent / ".jarvis_runs").exists()


def test_approved_pytest_step_end_to_end_runs_in_the_container(routed_ws):
    from jarvis_platform.sandbox import routing
    from jarvis_platform.tools import terminal
    proj = routed_ws / "proj"
    proj.mkdir()
    os.chmod(proj, 0o777)
    (proj / "test_in_box.py").write_text(
        "import os\n"
        "def test_runs_inside_the_sandbox():\n"
        "    assert sorted(os.listdir('/sys/class/net')) == ['lo']\n"
        "    assert os.getcwd() == '/work/proj'\n")
    tool = [t for t in terminal.TOOLS if t["action"] == "terminal_admin"][0]["run"]
    res = tool({"argv": ["python", "-m", "pytest", "-q"], "workspace": "night/wp04-e2e/proj",
                "timeout": 120})
    assert routing.was_sandboxed(res), res
    assert res["ok"] is True and "1 passed" in res["stdout"], res


def test_run_cmd_require_sandbox_end_to_end(routed_ws, tmp_path):
    from jarvis_platform.sandbox import routing
    from jarvis_platform.tools import _common
    ok = _common.run_cmd(["never-on-host"], cwd=str(routed_ws), timeout=60, isolate=True,
                         sandbox_argv=["python", "-I", "-c", "print('boxed')"], require_sandbox=True)
    assert routing.was_sandboxed(ok) and ok["stdout"].strip() == "boxed"
    outside = tmp_path / "root" / "not-a-task"
    outside.mkdir()
    no = _common.run_cmd(["never-on-host"], cwd=str(outside), timeout=60, isolate=True,
                         sandbox_argv=["python", "-I", "-c", "print('boxed')"], require_sandbox=True)
    assert no["ok"] is False and no["sandboxed"] is False and "nothing was run" in no["stderr"]


# ------------------------------------------------------------------ image pin / engine mode
def test_sandbox_base_image_is_digest_pinned():
    """REVIEW-wp04 F12. On a host with a real engine (this test is requires_docker) an unpinned
    base image is a FAILURE: pin `FROM python:3.12-slim@sha256:<digest>` in
    deploy/sandbox/Dockerfile and remove the PIN-PENDING block before relying on the image."""
    import re
    if sandbox.get_runner() is None:
        pytest.skip(SKIP_REASON)
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "deploy", "sandbox", "Dockerfile")
    if not os.path.isfile(path):
        pytest.skip("deploy/sandbox/Dockerfile is not part of this checkout (deployed app tree)")
    text = open(path, encoding="utf-8").read()
    froms = [ln.split()[1] for ln in text.splitlines() if ln.strip().upper().startswith("FROM ")]
    assert len(froms) == 1
    assert re.search(r"@sha256:[a-f0-9]{64}$", froms[0]), \
        f"base image {froms[0]!r} is not digest-pinned (PIN-PENDING in deploy/sandbox/Dockerfile)"
    assert "PIN-PENDING" not in text


def test_engine_mode_report_matches_the_engine(base):
    """REVIEW-wp04 F4: the report agrees with the engine's own answer. Rootless is the documented
    default; a rootful or unverifiable engine must come back ADVISORY with the label. This test
    does not fail on a rootful engine (that is a host decision); it proves the report is honest."""
    sec = base.engine_security()
    rep = sandbox.engine_enforcement_report()
    assert sec["rootless"] in (True, False), f"engine did not say whether it is rootless: {sec}"
    if sec["rootless"] is False or rep["docker_group"] is True:
        assert rep["status"] == "ADVISORY" and rep["advisory"] is True
        assert rep["label"] == "rootful engine: docker group is root-equivalent"
        assert "kill_switch_os_enforced" in rep["downgrades"]
    else:
        assert rep["status"] == "ROOTLESS" and rep["advisory"] is False


# JV-REL-201 ------------------------------------------- in-container runtime deadline
# Council fix1215-w1 item 1(a). NOT run on the builder host (no engine): until these pass on a
# Linux host with a real engine and the approved image, JV-REL-201 is FIXED-UNVERIFIED-ON-LINUX.
def test_timeout_binary_is_at_the_pinned_path_in_the_image(runner, wd):
    from jarvis_platform.sandbox.docker import CONTAINER_TIMEOUT_BIN
    res = py(runner, wd, f"""
import os
print(os.path.isfile({CONTAINER_TIMEOUT_BIN!r}) and os.access({CONTAINER_TIMEOUT_BIN!r}, os.X_OK))
""")
    assert res.ok is True and res.stdout.strip() == "True"


def test_container_ends_by_its_own_deadline_with_no_controller_kill(runner, wd, monkeypatch):
    """The daemon-side kill is disabled for this run (the engine `kill` verb is turned into a
    no-op), so only the in-container deadline can end the container."""
    task = "rel201-self"
    full = runner.build_run_argv(["python", "-I", "-c", "import time; time.sleep(600)"],
                                 workdir=str(wd), task_id=task, timeout_s=3)
    started = time.monotonic()
    proc = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        rc = proc.wait(timeout=3 + 5 + 20)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert rc == 137                       # timeout -s KILL: the engine reports 128 + 9
    assert time.monotonic() - started >= 3
    assert gone(runner, "jarvis.sandbox=1", f"jarvis.task={task}")


CONTROLLER_SRC = """
import sys
from jarvis_platform.sandbox.docker import DockerRunner
engine, kind, image, user, keep, wd, task = sys.argv[1:8]
r = DockerRunner(engine, engine_kind=kind, image=image, user=user,
                 userns_keep_id=(keep == "1"))
print("controller-started", flush=True)
r.run(["python", "-I", "-c", "import time; time.sleep(600)"], workdir=wd, timeout_s=8,
      task_id=task)
"""


def test_container_ends_by_its_own_deadline_after_controller_sigkill(runner, wd):
    """Ruling item 1: a disposable container exits and is removed by the deadline after its
    controller dies, with no controller restart (so no start-up reaper runs)."""
    import signal
    task = "rel201-kill"
    timeout_s, grace = 8, 5
    ctl = subprocess.Popen(
        [sys.executable, "-c", CONTROLLER_SRC, runner.engine_path, runner.engine_kind,
         runner.image, runner.user, "1" if runner.userns_keep_id else "0", str(wd), task],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        assert ctl.stdout.readline().strip() == b"controller-started"
        deadline = time.monotonic() + 30
        while not containers(runner, "jarvis.sandbox=1", f"jarvis.task={task}"):
            assert time.monotonic() < deadline, "the container never started"
            time.sleep(0.25)
        started = time.monotonic()
        ctl.send_signal(signal.SIGKILL)           # the controller dies; nothing restarts it
        ctl.wait(timeout=10)
        # no reaper, no stop_task, no kill: only the container's own deadline may end it
        assert gone(runner, "jarvis.sandbox=1", f"jarvis.task={task}",
                    wait_s=timeout_s + grace + 10)
        assert time.monotonic() - started <= timeout_s + grace + 10
    finally:
        if ctl.poll() is None:
            ctl.kill()
        runner.stop_task(task)                    # test hygiene only, after the assertions


# JV-REL-203 ------------------------------------------- free-space floor (interim, polling)
# Council fix1215-w3 item 27(a). NOT run on the builder host: FIXED-UNVERIFIED-ON-LINUX until
# this passes on a Docker-capable Linux clone. The floor crossing is produced by the runner's
# measurement seam, so no real volume is filled here; a fill of an isolated disposable volume
# is the lead's W3.27 fixture.
def test_container_is_killed_when_the_disk_floor_is_crossed(base, wd):
    import types
    readings = []

    def usage(path):
        readings.append(path)
        free = 50 * 1024 ** 3 if len(readings) <= 2 else 1024 ** 3
        return types.SimpleNamespace(total=100 * 1024 ** 3, used=0, free=free)

    r = DockerRunner(base.engine_path, engine_kind=base.engine_kind, image=base.image,
                     user=base.user, userns_keep_id=base.userns_keep_id, disk_usage=usage)
    task = "rel203-floor"
    started = time.monotonic()
    res = r.run(["python", "-I", "-c", "import time; time.sleep(600)"], workdir=str(wd),
                timeout_s=120, task_id=task)
    assert res.ok is False and res.timed_out is False
    assert res.stderr.startswith("sandbox disk floor: ")
    assert time.monotonic() - started < 60
    assert gone(r, "jarvis.sandbox=1", f"jarvis.task={task}")


def test_run_is_refused_below_the_floor_and_runs_normally_above_it(base, wd):
    import types
    from jarvis_platform.sandbox import SandboxRefused

    def low(path):
        return types.SimpleNamespace(total=100 * 1024 ** 3, used=0, free=1024 ** 3)
    r = DockerRunner(base.engine_path, engine_kind=base.engine_kind, image=base.image,
                     user=base.user, userns_keep_id=base.userns_keep_id, disk_usage=low)
    with pytest.raises(SandboxRefused, match="sandbox disk floor"):
        r.run(["python", "-I", "-c", "print(1)"], workdir=str(wd), timeout_s=30, task_id="rel203-low")
    assert not containers(r, "jarvis.sandbox=1", "jarvis.task=rel203-low")
    ok = DockerRunner(base.engine_path, engine_kind=base.engine_kind, image=base.image,
                      user=base.user, userns_keep_id=base.userns_keep_id)
    res = ok.run(["python", "-I", "-c", "print(1)"], workdir=str(wd), timeout_s=30)
    assert res.ok is True and res.stdout.strip() == "1"     # real measurement of this host
