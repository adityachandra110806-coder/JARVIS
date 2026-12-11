"""E-T9 (CONTRACT-B6-R1 WP-E, review S-12): the sandbox never sees the state writer or protected state.

Static scan of engine jarvis_platform/sandbox/, root deploy/sandbox/ and the Night Shift scripts that
launch or build the sandbox: no bind/volume of /run, /run/jarvis-state, /srv/jarvis/state or
/srv/jarvis/safety, and no --pid=host, --ipc=host or --privileged. A static scan is evidence of the
source text only; the live container run stays UNVERIFIED-ON-HOST.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
SANDBOX_PKG = ENGINE / "jarvis_platform" / "sandbox"
ROOT_SANDBOX = REPO / "deploy" / "sandbox"
NS = REPO / "deploy" / "nightshift"

FORBIDDEN_PATHS = ("/run/jarvis-state", "/srv/jarvis/state", "/srv/jarvis/safety")
# a mount/volume source of exactly /run (or /run/...) in docker -v / --mount / API "binds" forms
_RUN_MOUNT = re.compile(r"""(?:-v\s+|--volume[=\s]+|source=|src=|["'])/run(?:/[^\s"':,]*)?(?=[:,"'\s])""")
_HOST_NS = re.compile(r"--(?:pid|ipc)[=\s]+host|--privileged|privileged\s*[:=]\s*True|"
                      r"pid_mode\s*[:=]\s*[\"']host|ipc_mode\s*[:=]\s*[\"']host")


def _files():
    out = []
    for base in (SANDBOX_PKG, ROOT_SANDBOX):
        if base.is_dir():
            out += [p for p in base.rglob("*") if p.is_file() and p.suffix not in (".pyc",)]
    for name in ("build-sandbox-image.sh", "run-acceptance.sh", "nightshift-nightly.sh",
                 "install-docker-in-wsl.sh", "lib-nightshift.sh"):
        if (NS / name).is_file():
            out.append(NS / name)
    return sorted(out)


def _code(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    # comments and docstring prose may name the forbidden paths to forbid them; scan code lines
    lines = []
    for ln in text.splitlines():
        s = ln.lstrip()
        if s.startswith("#"):
            continue
        lines.append(ln)
    return "\n".join(lines)


def test_scan_covers_the_sandbox_sources():
    names = {p.name for p in _files()}
    assert SANDBOX_PKG.is_dir(), "engine sandbox package missing"
    assert any(p.suffix == ".py" for p in _files() if SANDBOX_PKG in p.parents)
    assert "build-sandbox-image.sh" in names


@pytest.mark.parametrize("path", _files(), ids=lambda p: p.relative_to(REPO).as_posix())
def test_no_state_mount_and_no_host_namespaces(path):
    code = _code(path)
    for forbidden in FORBIDDEN_PATHS:
        assert forbidden not in code, f"{path.name} names {forbidden}"
    assert not _RUN_MOUNT.search(code), f"{path.name} mounts /run"
    assert not _HOST_NS.search(code), f"{path.name} uses a host namespace or --privileged"


def test_the_scanner_catches_the_forbidden_forms():
    for bad in ('docker run -v /run/jarvis-state:/x img', "--mount type=bind,source=/run,target=/r",
                '"binds": ["/run:/run"]', "docker run --pid=host img", "docker run --ipc host img",
                "docker run --privileged img", "privileged=True"):
        assert _RUN_MOUNT.search(bad) or _HOST_NS.search(bad) or any(f in bad for f in FORBIDDEN_PATHS), bad
    assert not _RUN_MOUNT.search("-v /srv/jarvis/app/workspace/task:/work")
    assert not _RUN_MOUNT.search("--tmpfs /run/user")    # tmpfs is not a host bind
