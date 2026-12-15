"""E-T4 (CONTRACT-B6-R1 WP-E): deploy/state/jarvis-verify-stopped on fake /proc and cgroup trees.

Every root path is a parameter, so nothing here touches /etc/jarvis/HALT, /proc or /sys. Runs on
Windows and Linux (W). The real stop proof is clone A step A22 (UNVERIFIED until then).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
SCRIPT = ENGINE / "deploy" / "state" / "jarvis-verify-stopped"
UNIT = "jarvis-state-writer.service"
CG = "/system.slice/jarvis-state-writer.service"
WRITER_UID = 4243


def _load():
    loader = importlib.machinery.SourceFileLoader("jarvis_verify_stopped", str(SCRIPT))
    spec = importlib.util.spec_from_loader("jarvis_verify_stopped", loader)
    mod = importlib.util.module_from_spec(spec)
    saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True   # no __pycache__ in deploy/state
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = saved
    return mod


vs = _load()


def _proc(root: Path, pid: int, uids=(0, 0, 0, 0), label: str | None = "unconfined") -> None:
    d = root / str(pid)
    (d / "attr").mkdir(parents=True)
    (d / "status").write_text("Name:\tx\nUid:\t" + "\t".join(map(str, uids)) + "\nGid:\t0\t0\t0\t0\n",
                              encoding="utf-8")
    if label is not None:
        (d / "attr" / "current").write_text(label + "\n", encoding="utf-8")


@pytest.fixture
def tree(tmp_path):
    proc = tmp_path / "proc"
    proc.mkdir()
    _proc(proc, 1)
    _proc(proc, 50, uids=(1000, 1000, 1000, 1000))
    cg = tmp_path / "cgroup"
    cg.mkdir()
    etc = tmp_path / "etc-jarvis"
    etc.mkdir()
    aa = tmp_path / "aa-enabled"
    aa.write_text("Y\n", encoding="ascii")
    return {"proc": proc, "cg": cg, "halt": etc / "HALT", "aa": aa, "tmp": tmp_path}


def _run(t, *extra, cg=CG):
    return vs.main([UNIT, cg, "--uid", str(WRITER_UID), "--halt-file", str(t["halt"]),
                    "--proc-root", str(t["proc"]), "--cgroup-root", str(t["cg"]),
                    "--apparmor-enabled-file", str(t["aa"]),
                    "--journal-socket", str(t["tmp"] / "no-journal"), *extra])


def test_clean_cgroup_absent_exits_0_and_writes_nothing(tree, capsys):
    assert _run(tree) == 0
    assert "JARVIS-VERIFY-STOPPED-OK" in capsys.readouterr().out
    assert not tree["halt"].exists()


def test_clean_cgroup_present_but_unpopulated_exits_0(tree):
    d = tree["cg"] / "system.slice" / UNIT
    d.mkdir(parents=True)
    (d / "cgroup.events").write_text("populated 0\nfrozen 0\n", encoding="ascii")
    assert _run(tree) == 0
    assert not tree["halt"].exists()


def test_populated_cgroup_fails_and_creates_absent_halt(tree, capsys):
    d = tree["cg"] / "system.slice" / UNIT
    d.mkdir(parents=True)
    (d / "cgroup.events").write_text("populated 1\nfrozen 0\n", encoding="ascii")
    assert _run(tree) == 1
    out = capsys.readouterr()
    assert "JARVIS-VERIFY-STOPPED-FAIL" in out.out and "still populated" in out.out
    assert "JARVIS-VERIFY-STOPPED-FAIL" in out.err
    assert tree["halt"].is_file() and tree["halt"].read_bytes() == b""
    if os.name == "posix":
        assert (tree["halt"].stat().st_mode & 0o777) == 0o644


def test_existing_halt_is_never_modified(tree):
    d = tree["cg"] / "system.slice" / UNIT
    d.mkdir(parents=True)
    (d / "cgroup.events").write_text("populated 1\n", encoding="ascii")
    tree["halt"].write_bytes(b"operator reason\n")
    before = tree["halt"].stat()
    assert _run(tree) == 1
    after = tree["halt"].stat()
    assert tree["halt"].read_bytes() == b"operator reason\n"
    assert (before.st_mtime_ns, before.st_size) == (after.st_mtime_ns, after.st_size)


@pytest.mark.parametrize("uids", [(WRITER_UID, 0, 0, 0), (0, WRITER_UID, 0, 0),
                                  (0, 0, WRITER_UID, 0), (0, 0, 0, WRITER_UID)],
                         ids=["real", "effective", "saved", "fs"])
def test_writer_uid_survivor_fails(tree, uids, capsys):
    _proc(tree["proc"], 777, uids=uids)
    assert _run(tree) == 1
    assert "pid 777 has uid 4243" in capsys.readouterr().out
    assert tree["halt"].exists()


def test_apparmor_label_survivor_fails(tree, capsys):
    _proc(tree["proc"], 778, label="jarvis-state (enforce)")
    assert _run(tree) == 1
    assert "AppArmor label" in capsys.readouterr().out


def test_label_ignored_when_apparmor_disabled(tree):
    _proc(tree["proc"], 778, label="jarvis-state (enforce)")
    tree["aa"].write_text("N\n", encoding="ascii")
    assert _run(tree) == 0


def test_unreadable_attr_with_apparmor_on_fails(tree, capsys):
    _proc(tree["proc"], 779, label=None)      # live process without a readable attr/current
    assert _run(tree) == 1
    assert "unverifiable" in capsys.readouterr().out
    assert tree["halt"].exists()


def test_vanished_process_is_skipped(tree, monkeypatch):
    # pid 780 is listed, then exits before its status is read: the read fails and the
    # directory is gone by the re-check. It must be skipped, not counted as unverifiable.
    _proc(tree["proc"], 780)
    victim = str(tree["proc"] / "780" / "status")
    real_open = open

    def racing_open(path, *a, **k):
        if str(path) == victim:
            import shutil
            shutil.rmtree(tree["proc"] / "780")
            raise FileNotFoundError(path)
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", racing_open)
    assert _run(tree) == 0
    assert not tree["halt"].exists()


def test_status_unreadable_while_process_lives_is_unverifiable(tree, monkeypatch):
    _proc(tree["proc"], 781)
    victim = str(tree["proc"] / "781" / "status")
    real_open = open

    def denied_open(path, *a, **k):
        if str(path) == victim:
            raise PermissionError(path)
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", denied_open)
    assert _run(tree) == 1
    assert tree["halt"].exists()


@pytest.mark.parametrize("bad_cg", ["system.slice/jarvis-state-writer.service", "/system.slice/../x/" + UNIT,
                                    "/system.slice/other.service", "", "/"])
def test_malformed_control_group_is_unverifiable(tree, bad_cg):
    assert _run(tree, cg=bad_cg) == 1
    assert tree["halt"].exists()


def test_events_without_populated_line_is_unverifiable(tree):
    d = tree["cg"] / "system.slice" / UNIT
    d.mkdir(parents=True)
    (d / "cgroup.events").write_text("frozen 0\n", encoding="ascii")
    assert _run(tree) == 1


def test_usage_error_exits_2_and_writes_nothing(tree):
    assert vs.main(["--halt-file", str(tree["halt"])]) == 2
    assert not tree["halt"].exists()


def test_script_never_removes_halt_and_has_isolated_shebang():
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "#!/usr/bin/python3 -I"
    for forbidden in ("os.remove", "os.unlink", "unlink(", "rmtree", "os.rename", "os.replace", "Result="):
        code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
        if forbidden == "Result=":
            continue                         # only named in the docstring ("never trusts Result=")
        assert forbidden not in code, forbidden
    assert b"\r" not in SCRIPT.read_bytes()
