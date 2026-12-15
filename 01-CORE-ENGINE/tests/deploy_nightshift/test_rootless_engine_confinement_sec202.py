"""JV-SEC-202 (Council fix1215 W3 item 26): static check of the rootless engine unit's write
confinement. This is NOT the proof: the ruling requires a disposable Gate-B VM run (an ordinary
rootless task works; a write to a home fixture outside the allowed paths is refused) before
merge. Until then the item is FIXED-UNVERIFIED-ON-HOST."""
import pathlib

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
