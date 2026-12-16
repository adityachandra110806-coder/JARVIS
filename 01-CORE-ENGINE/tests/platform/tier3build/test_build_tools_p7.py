"""P7: app_write_files is tier 2 and path-contained under one configured workspace root."""
import os
import sys

import pytest

from jarvis_platform.tier3.build import tools as bt
from jarvis_platform.tier3.build.agents import EngineeringAgent
from jarvis_platform.tools._common import ToolError
from jarvis_platform.tools import app_builder

# COUNCIL-fix1215-w2 item 1: these tests run REAL children through the tools on the host path,
# which production now refuses; they use the trusted, default-off opt-in fixture.
pytestmark = pytest.mark.usefixtures("host_containment")


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    (r / "myapp").mkdir(parents=True)
    bt.configure(str(r))
    yield r
    bt.configure(None)


def files(*items):
    return [{"path": p, "content": c} for p, c in items]


def test_declared_tier_is_2():
    assert [s["tier"] for s in bt.TOOLS if s["action"] == "app_write_files"] == [2]
    assert EngineeringAgent.tool_tiers["app_write_files"] == 2 and EngineeringAgent.tier >= 2


def test_writes_inside_root(root):
    r = bt.write_files({"name": "myapp", "files": files(("app.py", "x=1\n"), ("sub/m.py", "y=2\n"))})
    assert r["ok"] and (root / "myapp" / "sub" / "m.py").read_text() == "y=2\n"


@pytest.mark.parametrize("p", ["../evil.py", "a/../../evil.py", "/abs.py", "..\\evil.py", "sub/../../x.py"])
def test_traversal_refused(root, p):
    with pytest.raises(ToolError):
        bt.write_files({"name": "myapp", "files": files((p, "x"))})
    assert not (root / "evil.py").exists()


def test_workspace_param_cannot_widen(root, tmp_path):
    other = tmp_path / "other"
    (other / "myapp").mkdir(parents=True)
    with pytest.raises(ToolError):
        bt.write_files({"name": "myapp", "workspace": str(other), "files": files(("app.py", "x"))})
    assert not (other / "myapp" / "app.py").exists()


def test_workspace_param_can_narrow(root):
    (root / "sub" / "myapp").mkdir(parents=True)
    bt.write_files({"name": "myapp", "workspace": str(root / "sub"), "files": files(("app.py", "x"))})
    assert (root / "sub" / "myapp" / "app.py").exists()


def _symlink(link, target):
    try:
        os.symlink(target, link, target_is_directory=os.path.isdir(target))
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("symlink creation not permitted on this host")


def test_symlinked_app_dir_escape_refused(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    _symlink(str(root / "linkapp"), str(outside))
    with pytest.raises(ToolError):
        bt.write_files({"name": "linkapp", "files": files(("app.py", "x"))})
    assert not (outside / "app.py").exists()


def test_symlinked_subdir_escape_refused(root, tmp_path):
    outside = tmp_path / "outside2"
    outside.mkdir()
    _symlink(str(root / "myapp" / "lnk"), str(outside))
    with pytest.raises(ToolError):
        bt.write_files({"name": "myapp", "files": files(("lnk/evil.py", "x"))})
    assert not (outside / "evil.py").exists()


def test_symlinked_file_escape_refused(root, tmp_path):
    outside = tmp_path / "victim.py"
    outside.write_text("orig")
    _symlink(str(root / "myapp" / "app.py"), str(outside))
    with pytest.raises(ToolError):
        bt.write_files({"name": "myapp", "files": files(("app.py", "pwned"))})
    assert outside.read_text() == "orig"


def test_bad_name_and_ext_refused(root):
    with pytest.raises(ToolError):
        bt.write_files({"name": "../x", "files": files(("app.py", "x"))})
    with pytest.raises(ToolError):
        bt.write_files({"name": "myapp", "files": files(("run.sh", "x"))})


# ---- item 3: best-effort isolation on code_run / app_test ----
def test_isolated_env_is_minimal(monkeypatch, tmp_path):
    from jarvis_platform.tools._common import isolated_env
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sekret")
    monkeypatch.setenv("JARVIS_DATA", "/x")
    env = isolated_env(str(tmp_path))
    assert "ANTHROPIC_API_KEY" not in env and "JARVIS_DATA" not in env
    assert env["HOME"] == str(tmp_path) and env["HTTP_PROXY"].startswith("http://127.0.0.1:9")


@pytest.fixture
def code_ws(tmp_path, monkeypatch):
    # P4 containment: code_run's private run dir lives inside the configured workspace root, so
    # (like every other file/app tool) it refuses with no workspace configured.
    monkeypatch.setenv("JARVIS_WORKSPACE", str(tmp_path / "ws"))
    return tmp_path / "ws"


def test_code_run_refuses_without_a_workspace(monkeypatch):
    from jarvis_platform.tools import code
    monkeypatch.delenv("JARVIS_WORKSPACE", raising=False)
    with pytest.raises(ToolError, match="no workspace"):
        code.run({"source": "print(1)", "timeout": 20})


def test_code_run_does_not_see_secrets_and_runs_elsewhere(monkeypatch, code_ws):
    from jarvis_platform.tools import code
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sekret")
    src = "import os\nprint('KEY' if 'ANTHROPIC_API_KEY' in os.environ else 'clean', os.getcwd())\n"
    r = code.run({"source": src, "timeout": 20})
    assert r["ok"] and r["stdout"].startswith("clean") and "jarvis_code_" in r["stdout"]


def test_code_run_timeout_and_output_cap(code_ws):
    from jarvis_platform.tools import code
    r = code.run({"source": "while True: pass", "timeout": 1})
    assert r["timed_out"] is True
    r = code.run({"source": "print('a'*50000)", "timeout": 20})
    assert len(r["stdout"]) <= 8000


@pytest.mark.skipif(os.name != "posix", reason="resource limits are POSIX-only")
def test_posix_limits_applied(code_ws):
    from jarvis_platform.tools import code
    r = code.run({"source": "import resource\nprint(resource.getrlimit(resource.RLIMIT_CPU)[0])", "timeout": 20})
    assert r["stdout"].strip() == "20"


@pytest.mark.usefixtures("needs_isolated_pytest")   # contained `python -m pytest`: see tests/platform/conftest.py
def test_app_test_runs_on_a_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_WORKSPACE", str(tmp_path))
    app = tmp_path / "demo_app"
    app.mkdir()
    (app / "app.py").write_text("TITLE='t'\n")
    (app / "test_app.py").write_text("import app\ndef test_t():\n    open('scratch.txt','w').write('x')\n    assert app.TITLE\n")
    r = app_builder.test({"name": "demo_app", "workspace": str(tmp_path)})
    assert r["ok"], r
    assert not (app / "scratch.txt").exists()      # the run's writes happened on a scratch copy


def test_isolation_is_labelled_not_a_sandbox():
    from jarvis_platform.tools import code
    assert "not a full sandbox" in (code.__doc__ + app_builder.test.__doc__).lower()