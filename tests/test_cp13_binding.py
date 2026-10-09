"""Hermetic descriptor failure and binding checks; not run in preparation."""
from types import SimpleNamespace
from unittest.mock import Mock
import stat

import pytest

from security import exec_verify as ev


def test_binding_refuses_root_owned_file_without_service_execute_bit(monkeypatch):
    """CP13-E4: group/other readability cannot substitute for execute permission."""
    directory = SimpleNamespace(st_uid=0, st_gid=0,
                                st_mode=stat.S_IFDIR | 0o755,
                                st_dev=1, st_ino=1, st_size=0, st_mtime_ns=1)
    executable = SimpleNamespace(st_uid=0, st_gid=0,
                                 st_mode=stat.S_IFREG | 0o644,
                                 st_dev=1, st_ino=2, st_size=1, st_mtime_ns=1)
    opened = iter([10, 11, 12])
    fake_os = SimpleNamespace(
        name="posix", O_RDONLY=1, O_CLOEXEC=2, O_NOFOLLOW=4, O_DIRECTORY=8,
        geteuid=lambda: 1001, getegid=lambda: 1001, getgroups=lambda: [1001],
        open=lambda *args, **kwargs: next(opened), close=lambda fd: None,
        fstat=lambda fd: executable if fd == 12 else directory,
        path=SimpleNamespace(isdir=lambda path: True))
    monkeypatch.setattr(ev, "os", fake_os)
    binding = ev.ExecutableBinding("/trusted/tool")
    assert binding.reason == "EXECUTABLE_UNVERIFIABLE"
    with pytest.raises(ev.ExecutableRefusal, match="EXECUTABLE_UNVERIFIABLE"):
        binding.verify()


def _binding(monkeypatch, *, changed=False, proc_available=True):
    binding = object.__new__(ev.ExecutableBinding)
    binding.path = "/reviewed/bin"
    binding.identity = (1, 2, 3, 4)
    binding.reason = None
    monkeypatch.setattr(binding, "_open", lambda: 42)
    monkeypatch.setattr(ev.os, "fstat", lambda fd: SimpleNamespace(
        st_dev=1, st_ino=9 if changed else 2, st_size=3, st_mtime_ns=4))
    monkeypatch.setattr(ev.os.path, "isdir", lambda path: proc_available)
    close = Mock()
    monkeypatch.setattr(ev.os, "close", close)
    return binding, close


@pytest.mark.parametrize("changed,proc_available,code", [
    (False, False, "FD_EXEC_UNAVAILABLE"),
    (True, True, "EXECUTABLE_CHANGED"),
])
def test_preflight_and_spawn_refuse_without_child(monkeypatch, changed, proc_available, code):
    binding, close = _binding(monkeypatch, changed=changed, proc_available=proc_available)
    child = Mock(side_effect=AssertionError("child spawned"))
    monkeypatch.setattr(ev.subprocess, "run", child)
    with pytest.raises(ev.ExecutableRefusal, match=code):
        binding.verify()
    with pytest.raises(ev.ExecutableRefusal, match=code):
        binding.run(["exec"])
    child.assert_not_called()
    assert close.call_count == 2


def test_descriptor_argv_and_pass_fds_never_use_configured_path(monkeypatch):
    binding, close = _binding(monkeypatch)
    child = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(ev.subprocess, "run", child)
    binding.run(["exec", "--", "prompt"], check=False)
    args, kwargs = child.call_args
    assert args == (["/proc/self/fd/42", "exec", "--", "prompt"],)
    assert kwargs["pass_fds"] == (42,)
    assert kwargs["check"] is False
    close.assert_called_once_with(42)


def test_descriptor_spawn_error_has_no_path_retry(monkeypatch):
    binding, close = _binding(monkeypatch)
    child = Mock(side_effect=OSError("proc unavailable"))
    monkeypatch.setattr(ev.subprocess, "run", child)
    with pytest.raises(ev.ExecutableRefusal, match="FD_EXEC_UNAVAILABLE"):
        binding.run(["exec"])
    assert child.call_count == 1
    assert child.call_args.args[0][0] == "/proc/self/fd/42"
    close.assert_called_once_with(42)


@pytest.mark.parametrize("owner,mode,directory,expected", [
    (1001, stat.S_IFREG | 0o755, False, False),
    (0, stat.S_IFREG | 0o775, False, False),
    (0, stat.S_IFREG | 0o757, False, False),
    (0, stat.S_IFREG | 0o755, False, True),
    (0, stat.S_IFDIR | 0o775, True, False),
    (0, stat.S_IFDIR | 0o757, True, False),
    (0, stat.S_IFDIR | 0o755, True, True),
    (1001, stat.S_IFDIR | 0o755, True, False),
    (0, stat.S_IFREG | 0o755, True, False),
])
def test_permitted_owner_mode_and_type(monkeypatch, owner, mode, directory, expected):
    """CP13-E1: owner and write-bit refusals must work on every OS."""
    monkeypatch.setattr(ev, "os", SimpleNamespace(
        geteuid=lambda: 0, getegid=lambda: 0, getgroups=lambda: []))
    metadata = SimpleNamespace(st_uid=owner, st_gid=0, st_mode=mode,
                               st_dev=1, st_ino=2, st_size=1, st_mtime_ns=1)
    assert ev._permitted(metadata, directory=directory) is expected


@pytest.mark.parametrize("owner,mode", [
    (1001, stat.S_IFDIR | 0o755),
    (0, stat.S_IFDIR | 0o775),
    (0, stat.S_IFDIR | 0o757),
])
def test_binding_refuses_unsafe_ancestor(monkeypatch, owner, mode):
    """CP13-E1: every opened ancestor must satisfy the same refusal."""
    root = SimpleNamespace(st_uid=0, st_gid=0,
                           st_mode=stat.S_IFDIR | 0o755,
                           st_dev=1, st_ino=1, st_size=0, st_mtime_ns=1)
    ancestor = SimpleNamespace(st_uid=owner, st_gid=0, st_mode=mode,
                               st_dev=1, st_ino=2, st_size=0, st_mtime_ns=1)
    executable = SimpleNamespace(st_uid=0, st_gid=0,
                                 st_mode=stat.S_IFREG | 0o755,
                                 st_dev=1, st_ino=3, st_size=1, st_mtime_ns=1)
    opened = iter([10, 11, 12])
    fake_os = SimpleNamespace(
        name="posix", O_RDONLY=1, O_CLOEXEC=2, O_NOFOLLOW=4, O_DIRECTORY=8,
        geteuid=lambda: 0, getegid=lambda: 0, getgroups=lambda: [],
        open=lambda *args, **kwargs: next(opened), close=lambda fd: None,
        fstat=lambda fd: {10: root, 11: ancestor, 12: executable}[fd])
    monkeypatch.setattr(ev, "os", fake_os)
    binding = ev.ExecutableBinding("/unsafe/tool")
    assert binding.reason == "EXECUTABLE_UNVERIFIABLE"
    assert binding.identity is None
