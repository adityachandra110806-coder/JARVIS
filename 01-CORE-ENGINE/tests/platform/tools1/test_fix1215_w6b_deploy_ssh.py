"""fix1215 W6b item 21 (COUNCIL-fix1215-w6b-RULING), JV-SEC-506 (CWE-88): deploy_ssh validates the
whole target and remote path, refuses a target that begins with `-`, and puts `--` before the scp
operands."""
import types

import pytest

from jarvis_platform.tools import deploy
from jarvis_platform.tools._common import ToolError


@pytest.fixture
def site(tmp_path):
    ws = tmp_path / "ws"
    (ws / "site").mkdir(parents=True)
    (ws / "site" / "i.html").write_text("x")
    seen = []
    deploy.configure(runner=lambda argv, **k: seen.append(list(argv)) or types.SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    yield types.SimpleNamespace(ws=str(ws), seen=seen)
    deploy.configure()


@pytest.mark.parametrize("target,rpath", [
    ("-oProxyCommand=calc@h.example", "/srv/x"),     # option injection through the user part
    ("-x@h", "/srv/x"),
    ("u@-oProxyCommand=x", "/srv/x"),                # host part beginning with a dash
    ("u@h.example\n", "/srv/x"),                     # `$` alone accepted a trailing newline
    ("u@h.example", "/srv/x\n"),
    ("u@h.example", "-srv"),
    ("u@h.example", "/srv/../etc"),
])
def test_bad_target_or_path_is_refused_with_zero_invocations(site, target, rpath):
    with pytest.raises(ToolError):
        deploy.ssh({"workspace": site.ws, "source_dir": "site", "target": target, "remote_path": rpath})
    assert site.seen == []


def test_valid_argv_has_double_dash_before_the_operands(site):
    assert deploy.ssh({"workspace": site.ws, "source_dir": "site", "target": "deploy-user@h.example",
                       "remote_path": "/srv/x"})["ok"]
    (argv,) = site.seen
    assert argv[0] == "scp" and argv[-1] == "deploy-user@h.example:/srv/x"
    dd = argv.index("--")
    assert dd == len(argv) - 3                       # `--`, then exactly source and destination
    assert all(a.startswith("-") or argv[i - 1] == "-o" for i, a in enumerate(argv[1:dd], 1))
    assert argv[dd + 1].endswith(".") and "site" in argv[dd + 1]
