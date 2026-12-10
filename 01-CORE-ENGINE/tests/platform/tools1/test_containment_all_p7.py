"""P7 containment (owner decision 2026-12-09): every tool taking a path / directory / workspace from
step params is confined to ONE configured workspace root; a step may only name a subpath.

Per tool: an outside path is refused, `..` traversal is refused, a symlink escape is refused, and an
in-root path is accepted. Directory links use a real symlink, or an NTFS junction on Windows hosts
where symlink creation is not permitted (realpath resolves both); file-symlink cases skip there.
"""
import os
import types

import pytest

from jarvis_platform.tier3.build import tools as bt
from jarvis_platform.tools import _common, app_builder, deploy, documents, security, terminal
from jarvis_platform.tools._common import ToolError
from jarvis_platform.tools.batch2 import vision


# ---------------------------------------------------------------- fixtures / helpers

@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    (root / "sub").mkdir(parents=True)
    outside.mkdir()
    (outside / "secret.txt").write_text("TOP SECRET\n")
    (outside / "img.png").write_bytes(b"\x89PNG")
    _common.configure_workspace_root(str(root))
    yield types.SimpleNamespace(root=root, outside=outside)
    _common.configure_workspace_root(None)


def _dir_link(link, target):
    """Directory link escaping the root: symlink, else (Windows) a junction."""
    try:
        os.symlink(str(target), str(link), target_is_directory=True)
        return
    except (OSError, NotImplementedError, AttributeError):
        pass
    if os.name == "nt":
        import _winapi
        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except OSError:
            pass
    pytest.skip("no directory symlink/junction permitted on this host")


def _file_link(link, target):
    try:
        os.symlink(str(target), str(link))
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("file symlink creation not permitted on this host")


def refused(fn, params):
    """A refusal is a ToolError (plain tools) or {'ok': False, error mentions the root} (batch2)."""
    try:
        r = fn(params)
    except ToolError as exc:
        assert "refused" in str(exc) or "escapes" in str(exc) or "outside" in str(exc), exc
        return
    assert isinstance(r, dict) and r.get("ok") is False, r
    assert "workspace root" in r.get("error", "") or "refused" in r.get("error", ""), r


def fake_proc(argv, **kw):
    return types.SimpleNamespace(returncode=0, stdout="ok", stderr="", pid=4242)


@pytest.fixture
def fakes():
    app_builder.configure(runner=fake_proc)
    deploy.configure(runner=fake_proc)
    terminal.configure(runner=fake_proc)

    class FakeVision:
        def describe_image(self, path, question=""):
            return "saw " + os.path.basename(path)

        def describe_video(self, path, question="", n=4):
            return "saw " + os.path.basename(path)

    vision.configure(FakeVision())
    yield
    app_builder.configure()
    deploy.configure()
    terminal.configure()
    vision.configure(None)


def _scaffold(where, name="demo"):
    d = where / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.py").write_text("TITLE='t'\n")
    (d / "test_app.py").write_text("def test_x():\n    pass\n")
    return d


# ---------------------------------------------------------------- shared root

def test_build_tools_configure_sets_the_one_shared_root(tmp_path):
    bt.configure(str(tmp_path / "shared"))
    try:
        assert _common.workspace_root() == bt.workspace_root() == os.path.realpath(str(tmp_path / "shared"))
    finally:
        bt.configure(None)


def test_workspace_param_only_narrows(ws):
    assert _common.workspace({"workspace": "sub"}) == os.path.realpath(str(ws.root / "sub"))
    assert _common.workspace({}) == os.path.realpath(str(ws.root))
    for bad in (str(ws.outside), "../outside", "sub/../../outside"):
        with pytest.raises(ToolError):
            _common.workspace({"workspace": bad})


# ---------------------------------------------------------------- app_scaffold

def test_app_scaffold(ws):
    base = {"name": "demo", "description": "d"}
    refused(app_builder.scaffold, dict(base, workspace=str(ws.outside)))
    refused(app_builder.scaffold, dict(base, workspace="../outside"))
    assert not (ws.outside / "demo").exists()
    r = app_builder.scaffold(dict(base, workspace="sub"))
    assert r["ok"] and (ws.root / "sub" / "demo" / "app.py").is_file()


def test_app_scaffold_symlink_escape(ws):
    _dir_link(ws.root / "lnk", ws.outside)
    refused(app_builder.scaffold, {"name": "demo", "description": "d", "workspace": "lnk"})
    assert not (ws.outside / "demo").exists()


def test_app_scaffold_symlinked_app_dir_and_file(ws):
    _dir_link(ws.root / "demo", ws.outside)
    refused(app_builder.scaffold, {"name": "demo", "description": "d"})
    assert not (ws.outside / "app.py").exists()


def test_app_scaffold_planted_file_symlink(ws):
    (ws.root / "demo").mkdir()
    _file_link(ws.root / "demo" / "app.py", ws.outside / "secret.txt")
    refused(app_builder.scaffold, {"name": "demo", "description": "d"})
    assert (ws.outside / "secret.txt").read_text() == "TOP SECRET\n"


# ---------------------------------------------------------------- app_test

def test_app_test(ws, fakes):
    _scaffold(ws.outside)
    refused(app_builder.test, {"name": "demo", "workspace": str(ws.outside)})
    refused(app_builder.test, {"name": "demo", "workspace": "../outside"})
    _scaffold(ws.root / "sub")
    assert app_builder.test({"name": "demo", "workspace": "sub"})["ok"]


def test_app_test_symlink_escape(ws, fakes):
    _scaffold(ws.outside)
    _dir_link(ws.root / "lnk", ws.outside)
    refused(app_builder.test, {"name": "demo", "workspace": "lnk"})


def test_app_test_symlink_inside_tree_refused(ws, fakes):
    d = _scaffold(ws.root)
    _file_link(d / "leak.txt", ws.outside / "secret.txt")   # copytree would follow it
    refused(app_builder.test, {"name": "demo"})


# ---------------------------------------------------------------- app_run

def test_app_run(ws, fakes):
    _scaffold(ws.outside)
    refused(app_builder.serve, {"name": "demo", "workspace": str(ws.outside), "port": 9099})
    refused(app_builder.serve, {"name": "demo", "workspace": "../outside", "port": 9099})
    _scaffold(ws.root)
    assert app_builder.serve({"name": "demo", "port": 9099})["pid"] == 4242


def test_app_run_symlink_escape(ws, fakes):
    _scaffold(ws.outside)
    _dir_link(ws.root / "demo", ws.outside / "demo")
    refused(app_builder.serve, {"name": "demo", "port": 9099})


# ---------------------------------------------------------------- deploy_local

@pytest.fixture
def site(ws):
    (ws.root / "site").mkdir()
    (ws.root / "site" / "i.html").write_text("x")
    return ws


def test_deploy_local_outside_dest_refused(site):
    refused(deploy.local, {"source_dir": "site", "dest_dir": str(site.outside / "pub")})
    refused(deploy.local, {"source_dir": "site", "dest_dir": "../outside/pub"})
    refused(deploy.local, {"source_dir": "../outside", "dest_dir": "pub"})
    refused(deploy.local, {"workspace": str(site.outside), "source_dir": ".", "dest_dir": "pub"})
    assert not (site.outside / "pub").exists()


def test_deploy_local_symlink_escape(site):
    _dir_link(site.root / "lnk", site.outside)
    refused(deploy.local, {"source_dir": "site", "dest_dir": "lnk/pub"})
    refused(deploy.local, {"source_dir": "lnk", "dest_dir": "pub"})
    assert not (site.outside / "pub").exists()


def test_deploy_local_in_root_accepted(site):
    r = deploy.local({"source_dir": "site", "dest_dir": "pub"})
    assert r["ok"] and r["files"] == 1 and (site.root / "pub" / "i.html").is_file()
    refused_overlap = pytest.raises(ToolError)
    with refused_overlap:
        deploy.local({"source_dir": "site", "dest_dir": "site/inner"})


# ---------------------------------------------------------------- deploy_ssh

def test_deploy_ssh(site, fakes):
    t = {"target": "u@h.example", "remote_path": "/srv/x"}
    refused(deploy.ssh, dict(t, workspace=str(site.outside), source_dir="."))
    refused(deploy.ssh, dict(t, source_dir="../outside"))
    assert deploy.ssh(dict(t, source_dir="site"))["ok"]


def test_deploy_ssh_symlink_escape(site, fakes):
    _dir_link(site.root / "lnk", site.outside)
    refused(deploy.ssh, {"target": "u@h.example", "remote_path": "/srv/x", "source_dir": "lnk"})


# ---------------------------------------------------------------- doc_pdf / pptx / xlsx

def test_documents(ws):
    for fn, ext in ((documents.make_pdf, ".pdf"), (documents.make_xlsx, ".xlsx"), (documents.make_pptx, ".pptx")):
        base = {"title": "t", "lines": ["a"], "rows": [[1]], "slides": [{"title": "s", "bullets": ["b"]}]}
        refused(fn, dict(base, filename="../outside/x" + ext))
        refused(fn, dict(base, filename=str(ws.outside / ("x" + ext))))
        refused(fn, dict(base, workspace=str(ws.outside), filename="x" + ext))
    assert documents.make_pdf({"title": "t", "lines": ["a"], "filename": "sub/x.pdf"})["ok"]
    assert (ws.root / "sub" / "x.pdf").is_file()


def test_documents_symlink_escape(ws):
    _dir_link(ws.root / "lnk", ws.outside)
    refused(documents.make_pdf, {"title": "t", "lines": ["a"], "filename": "lnk/x.pdf"})
    assert not (ws.outside / "x.pdf").exists()


# ---------------------------------------------------------------- terminal_*

def test_terminal(ws, fakes):
    read = terminal.TOOLS[0]["run"]
    refused(read, {"argv": ["ls"], "workspace": str(ws.outside)})
    refused(read, {"argv": ["cat", str(ws.outside / "secret.txt")]})
    refused(read, {"argv": ["cat", "../outside/secret.txt"]})
    refused(read, {"argv": ["ls", "../.."]})
    assert read({"argv": ["ls", "sub"]})["ok"]
    assert read({"argv": ["git", "log", "--oneline"], "workspace": "sub"})["ok"]


def test_terminal_symlink_escape(ws, fakes):
    _dir_link(ws.root / "lnk", ws.outside)
    read = terminal.TOOLS[0]["run"]
    refused(read, {"argv": ["ls"], "workspace": "lnk"})
    refused(read, {"argv": ["cat", "lnk/secret.txt"]})


# ---------------------------------------------------------------- vision.describe_image / video

def test_vision(ws, fakes):
    (ws.root / "sub" / "a.png").write_bytes(b"\x89PNG")
    for fn in (vision._img, vision._vid):
        refused(fn, {"path": str(ws.outside / "img.png")})
        refused(fn, {"path": "../outside/img.png"})
        refused(fn, {"path": "a.png", "workspace": str(ws.outside)})
        r = fn({"path": "sub/a.png"})
        assert r["ok"] and r["text"] == "saw a.png", r


def test_vision_symlink_escape(ws, fakes):
    _dir_link(ws.root / "lnk", ws.outside)
    refused(vision._img, {"path": "lnk/img.png"})


# ---------------------------------------------------------------- security_scan (roots from config only)

@pytest.fixture
def scan_root(ws):
    (ws.root / "sub" / "a.py").write_text("x = 1\n")
    security.configure([str(ws.root)])
    yield ws
    security.configure(None)


def test_security_step_supplied_roots_refused(scan_root):
    refused(security.run, {"path": str(scan_root.outside), "authorized_roots": [str(scan_root.outside)]})
    refused(security.run, {"path": "sub", "authorized_roots": [str(scan_root.root)]})   # even narrowing
    refused(security.run, {"path": "sub", "authorized_roots": []})


def test_security_env_roots_and_no_roots(ws, monkeypatch):
    security.configure(None)
    monkeypatch.setenv("JARVIS_SECURITY_AUTHORIZED", str(ws.root))
    assert security.run({"path": "sub"})["ok"]
    monkeypatch.setenv("JARVIS_SECURITY_AUTHORIZED", "")
    with pytest.raises(ToolError):
        security.run({"path": str(ws.root)})


def test_security_scan(scan_root):
    refused(security.run, {"path": str(scan_root.outside)})
    refused(security.run, {"path": "../outside"})
    assert security.run({"path": "sub"})["ok"]


def test_security_symlink_escape(scan_root):
    _dir_link(scan_root.root / "lnk", scan_root.outside)
    refused(security.run, {"path": "lnk"})
    refused(security.run, {"path": str(scan_root.root)})   # tree containing the escaping link


# ---------------------------------------------------------------- app_write_files (same helper)

def test_app_write_files_shares_the_root(ws):
    (ws.root / "sub" / "demo").mkdir()
    f = [{"path": "app.py", "content": "x=1\n"}]
    refused(bt.write_files, {"name": "demo", "workspace": str(ws.outside), "files": f})
    refused(bt.write_files, {"name": "demo", "workspace": "../outside", "files": f})
    assert bt.write_files({"name": "demo", "workspace": "sub", "files": f})["ok"]
