"""JV-SEC-202 (Council fix1215 W3 item 26): static check of the rootless engine unit's write
confinement. This is NOT the proof: the ruling requires a disposable Gate-B VM run (an ordinary
rootless task works; a write to a home fixture outside the allowed paths is refused) before
merge. Until then the item is FIXED-UNVERIFIED-ON-HOST."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
UNIT = ROOT / "deploy" / "nightshift" / "jarvis-rootless-docker.service"
pytestmark = pytest.mark.skipif(not UNIT.is_file(),
                                reason="root deploy/nightshift absent (deployed JARVIS_APP layout)")

ALLOWED_RW = {"/srv/jarvis/data/task_worktrees"}


def _service_directives():
    """[(key, value)] of the [Service] section; comments and blank lines dropped."""
    out, section = [], None
    for raw in UNIT.read_text(encoding="utf-8").splitlines():
        ln = raw.strip()
        if not ln or ln.startswith(("#", ";")):
            continue
        if ln.startswith("[") and ln.endswith("]"):
            section = ln
            continue
        if section == "[Service]":
            k, _, v = ln.partition("=")
            out.append((k.strip(), v.strip()))
    return out


def _values(key):
    return [v for k, v in _service_directives() if k == key]


def test_engine_unit_is_strict_and_home_confined():
    assert _values("ProtectSystem") == ["strict"]
    assert _values("ProtectHome") == ["tmpfs"]
    assert _values("User") == ["jarvis"] and _values("Group") == ["jarvis"]


def test_engine_unit_writable_paths_are_exactly_data_root_worktrees_and_runtime_dir():
    rw = [p for v in _values("ReadWritePaths") for p in v.split()]
    assert set(rw) == ALLOWED_RW, rw
    assert not any(p.startswith(("-", "+")) for p in rw), "a missing path must fail the start"
    # engine data root: a systemd-managed state directory, and the rootless engine is pointed at it
    assert _values("StateDirectory") == ["jarvis-docker"]
    assert "XDG_DATA_HOME=/var/lib/jarvis-docker" in _values("Environment")
    # runtime directory (the socket lives there)
    assert _values("RuntimeDirectory") == ["jarvis-docker"]
    assert "XDG_RUNTIME_DIR=/run/jarvis-docker" in _values("Environment")
    # nothing else re-opens a path for writing or binds the real home back in
    for key in ("BindPaths", "BindReadOnlyPaths", "TemporaryFileSystem", "CacheDirectory",
                "LogsDirectory", "ConfigurationDirectory"):
        assert _values(key) == [], key
    for _k, v in _service_directives():
        assert "/home/jarvis/" not in v, "no directive may name a path under the real home"


def test_engine_unit_keeps_what_rootless_startup_needs():
    keys = {k for k, _ in _service_directives()}
    # newuidmap/newgidmap are setuid helpers; the engine creates namespaces for every container
    assert "NoNewPrivileges" not in keys
    assert "RestrictNamespaces" not in keys
    assert "PrivateUsers" not in keys and "RestrictSUIDSGID" not in keys
    assert "CapabilityBoundingSet" not in keys and "SystemCallFilter" not in keys
    assert _values("Delegate") == ["yes"]
    assert _values("ExecStart") == ["__DOCKERD_ROOTLESS__"]     # the install script's sed anchor


def test_engine_unit_states_that_the_host_proof_is_still_due():
    text = UNIT.read_text(encoding="utf-8")
    assert "JV-SEC-202" in text and "FIXED-UNVERIFIED-ON-HOST" in text


# --- SEC-202 U-1 (COUNCIL-fix1215-w12-RULING.md item 3, owner Decision 95) -------------------
# The mandatory, unprefixed ReadWritePaths entry fails the unit start when task_worktrees is
# missing, so the install script must create it (jarvis:jarvis 0750, as ns_run) BEFORE it
# enables and starts the engine unit. Static check only; the host proof is still due.
INSTALL = UNIT.parent / "install-docker-in-wsl.sh"
WORKTREES = "/srv/jarvis/data/task_worktrees"


def _install_code_lines():
    return [ln.strip() for ln in INSTALL.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def _docker_branch(lines):
    """Lines of the `if [ "$ENGINE" = docker ]; then ... else` block that starts the engine."""
    for i, ln in enumerate(lines):
        if ln != 'if [ "$ENGINE" = docker ]; then':
            continue
        depth, end = 0, None
        for j in range(i + 1, len(lines)):
            if lines[j].startswith("if ") and not lines[j].endswith("fi"):
                depth += 1
            elif lines[j] == "fi" and depth:
                depth -= 1
            elif lines[j] in ("else", "fi") and depth == 0:
                end = j
                break
        if end is not None and any("jarvis-rootless-docker.service" in x
                                   and x.startswith("ns_run systemctl enable")
                                   for x in lines[i:end]):
            return lines[i:end]
    raise AssertionError("no docker branch that enables jarvis-rootless-docker.service")


def test_install_creates_task_worktrees_before_starting_the_engine():
    branch = _docker_branch(_install_code_lines())
    creates = [i for i, ln in enumerate(branch)
               if ln.startswith("ns_run install -d ") and ln.split()[-1] == WORKTREES]
    assert len(creates) == 1, f"exactly one `ns_run install -d ... {WORKTREES}` in the docker branch"
    starts = [i for i, ln in enumerate(branch)
              if "jarvis-rootless-docker.service" in ln
              and re.match(r"ns_run systemctl (enable|start|restart)\b", ln)]
    assert starts, "the docker branch no longer enables/starts jarvis-rootless-docker.service"
    assert creates[0] < min(starts), "task_worktrees must exist before the engine unit starts"


def test_install_creates_task_worktrees_as_jarvis_0750():
    branch = _docker_branch(_install_code_lines())
    lines = [ln for ln in branch
             if ln.startswith("ns_run install -d ") and ln.split()[-1] == WORKTREES]
    assert lines, f"no `ns_run install -d ... {WORKTREES}` in the docker branch"
    args = lines[0].split()[3:-1]
    opts = dict(zip(args[::2], args[1::2]))
    assert opts == {"-o": "jarvis", "-g": "jarvis", "-m": "0750"}, lines[0]
    # the platform service (jarvis-platform.service) and the engine unit both run as jarvis:jarvis
    platform = UNIT.parent.parent / "systemd" / "jarvis-platform.service"
    assert platform.is_file()
    ptext = platform.read_text(encoding="utf-8").splitlines()
    assert "User=jarvis" in ptext and "Group=jarvis" in ptext
    assert _values("User") == ["jarvis"] and _values("Group") == ["jarvis"]
    # the unit's entry stays mandatory and unprefixed (fail closed if the directory is missing)
    assert _values("ReadWritePaths") == [WORKTREES]
