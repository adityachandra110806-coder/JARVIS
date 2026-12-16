import os
import types

import pytest

from jarvis_platform.registry import Registry, RegistryError
from jarvis_platform.tools import ToolDispatcher, ToolRefused
from jarvis_platform.tools import (app_builder, code, deploy, documents, memory_recall, projects,
                                   research, security, terminal)
from jarvis_platform.tools._common import ToolError


def test_discovery_registers_all():
    d = ToolDispatcher()
    for a in ("research_synthesize", "doc_pdf", "code_run", "project_run", "terminal_read",
              "deploy_ssh", "memory_recall", "security_scan", "app_scaffold"):
        assert a in d.actions
    assert d.tier("code_run") == 3 and d.tier("memory_recall") == 0


def test_unknown_and_malformed_refused():
    d = ToolDispatcher(specs=[])
    with pytest.raises(ToolRefused):
        d({"action": "nope"})
    with pytest.raises(ToolRefused):
        d("x")


def test_tier_floor_and_dup():
    spec = {"action": "run_python", "tier": 1, "scopes": [], "run": lambda p: {}, "description": ""}
    with pytest.raises(RegistryError):
        ToolDispatcher(specs=[spec])
    ok = dict(spec, tier=3)
    with pytest.raises(RegistryError):
        ToolDispatcher(specs=[ok, ok])


def test_step_tier_below_refused():
    d = ToolDispatcher()
    with pytest.raises(ToolRefused):
        d({"action": "code_run", "risk_tier": 1, "args": {"source": "print(1)"}})


def test_dispatch_returns_result():
    from jarvis_platform.tools.dispatcher import daemon_principal
    d = ToolDispatcher(principal=daemon_principal())
    assert d({"action": "code_write", "risk_tier": 1, "args": {"source": "x=1"}})["ok"]


def test_research_fakes(monkeypatch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "a,b")   # JV-SEC-501: hosts must be allowlisted
    research.configure(fetcher=lambda u: {"url": u, "title": "T", "text": "body"},
                       summarizer=lambda q, s: f"{q}:{len(s)}")
    try:
        r = research.run({"question": "q", "urls": ["http://a", "http://b"]})
        assert r["summary"] == "q:2"
    finally:
        research.configure()


def test_research_partial_failure(monkeypatch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "bad,good")   # JV-SEC-501
    def f(u):
        if u == "http://bad":
            raise RuntimeError("x")
        return {"url": u, "title": "", "text": "t"}
    research.configure(fetcher=f)
    try:
        r = research.run({"question": "q", "urls": ["http://bad", "http://good"]})
        assert r["ok"] and len(r["errors"]) == 1
    finally:
        research.configure()


def test_documents_pdf_and_escape(tmp_path):
    r = documents.make_pdf({"title": "t", "lines": ["a"], "filename": "o.pdf", "workspace": str(tmp_path)})
    assert os.path.getsize(r["path"]) > 0
    with pytest.raises(ToolError):
        documents.make_pdf({"title": "t", "lines": [], "filename": "../o.pdf", "workspace": str(tmp_path)})


def test_documents_xlsx_pptx(tmp_path):
    pytest.importorskip("openpyxl")
    assert documents.make_xlsx({"rows": [[1, 2]], "filename": "a.xlsx", "workspace": str(tmp_path)})["ok"]
    pytest.importorskip("pptx")
    assert documents.make_pptx({"slides": [{"title": "x", "bullets": ["b"]}], "filename": "a.pptx",
                                "workspace": str(tmp_path)})["ok"]


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_code_run_and_timeout():
    assert code.run({"source": "print('hi')"})["stdout"].strip() == "hi"
    r = code.run({"source": "import time; time.sleep(5)", "timeout": 0.5})
    assert r["timed_out"]
    with pytest.raises(ToolError):
        code.run({"source": "1", "timeout": 999})


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_code_fix_loop():
    code.configure(fixer=lambda s, e: "print('fixed')")
    try:
        r = code.loop({"source": "raise SystemExit(2)"})
        assert r["ok"] and len(r["history"]) == 2
    finally:
        code.configure()


def test_projects_needs_engine_and_runs():
    projects.configure()
    with pytest.raises(ToolError):
        projects.run({"goal": "g"})

    class E:
        def create(self, g): return "m1"
        def plan(self, m, c): return types.SimpleNamespace(state="planned")
        def run(self, m, c): return types.SimpleNamespace(state="done")
    projects.configure(lambda: E())
    try:
        assert projects.run({"goal": "g"})["mission_id"] == "m1"
    finally:
        projects.configure()


def test_terminal_allowlist(tmp_path):
    calls = []
    terminal.configure(runner=lambda argv, **k: calls.append(argv) or types.SimpleNamespace(
        returncode=0, stdout="ok", stderr=""))
    try:
        read = terminal.TOOLS[0]["run"]
        admin = terminal.TOOLS[2]["run"]
        w = {"workspace": str(tmp_path)}
        assert read(dict(w, argv=["git", "status"]))["ok"]
        for bad in (["rm", "-rf", "/"], ["git", "push"], ["ls", "a;b"], ["cat", "$(x)"]):
            with pytest.raises(ToolError):
                read(dict(w, argv=bad))
        assert admin(dict(w, argv=["git", "push"]))["ok"]
        with pytest.raises(ToolError):
            admin(dict(w, argv=["git", "status"]))
    finally:
        terminal.configure()


def test_deploy_local_and_ssh(tmp_path):
    ws = tmp_path / "ws"; (ws / "site").mkdir(parents=True); (ws / "site" / "i.html").write_text("x")
    r = deploy.local({"workspace": str(ws), "source_dir": "site", "dest_dir": str(tmp_path / "out")})
    assert r["files"] == 1
    seen = []
    deploy.configure(runner=lambda argv, **k: seen.append(argv) or types.SimpleNamespace(
        returncode=0, stdout="", stderr=""))
    try:
        assert deploy.ssh({"workspace": str(ws), "source_dir": "site", "target": "u@h.example",
                           "remote_path": "/srv/x"})["ok"]
        assert seen[0][0] == "scp"
        with pytest.raises(ToolError):
            deploy.ssh({"workspace": str(ws), "source_dir": "site", "target": "u@h;rm",
                        "remote_path": "/srv/x"})
        with pytest.raises(ToolError):
            deploy.ssh({"workspace": str(ws), "source_dir": "../", "target": "u@h", "remote_path": "/a"})
    finally:
        deploy.configure()


def test_memory_recall_fake():
    from jarvis_platform.memory import SQLiteMemory
    from jarvis_platform.memory.base import MemoryItem, MemoryType
    m = SQLiteMemory(":memory:")
    m.put(MemoryItem(type=MemoryType.EPISODIC, namespace="n", key="k", value="blue whales sing"))
    memory_recall.configure(lambda: m)
    try:
        r = memory_recall.run({"namespace": "n", "query": "whales"})
        assert r["items"] and r["items"][0]["key"] == "k"
        with pytest.raises(ToolError):
            memory_recall.run({"namespace": "n", "query": "q", "type": "bogus"})
    finally:
        memory_recall.configure()


def test_security_authorized_only(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    # roots come from configuration only (step-supplied authorized_roots is refused, P7 containment)
    security.configure([str(tmp_path)])
    assert security.run({"path": str(tmp_path)})["ok"]
    with pytest.raises(ToolError):
        security.run({"path": str(tmp_path), "authorized_roots": [str(tmp_path)]})
    other = tmp_path.parent
    with pytest.raises(ToolError):
        security.run({"path": str(other)})
    security.configure([])
    with pytest.raises(ToolError):
        security.run({"path": str(tmp_path)})


def test_app_builder(tmp_path):
    w = {"workspace": str(tmp_path), "name": "demo"}
    r = app_builder.scaffold(dict(w, description="hello"))
    assert os.path.exists(os.path.join(r["dir"], "app.py"))
    with pytest.raises(ToolError):
        app_builder.scaffold({"workspace": str(tmp_path), "name": "../x", "description": "d"})
    started = []
    app_builder.configure(runner=lambda argv, **k: started.append(argv) or types.SimpleNamespace(pid=7))
    try:
        assert app_builder.serve(dict(w, port=9099))["pid"] == 7
        with pytest.raises(ToolError):
            app_builder.serve(dict(w, port=80))
    finally:
        app_builder.configure()
