"""Linux-only real descriptor execution after a post-open path swap."""
import os
import pathlib
import stat
import subprocess
import sys

import pytest

from security import exec_verify as ev


@pytest.mark.skipif(sys.platform != "linux", reason="requires Linux /proc/self/fd")
def test_post_open_path_swap_executes_original_inode(tmp_path, monkeypatch):
    if not pathlib.Path("/proc/self/fd").is_dir():
        pytest.skip("Linux proc descriptor filesystem unavailable")
    selected = tmp_path / "selected"
    replacement = tmp_path / "replacement"
    selected.write_bytes(b"#!/bin/sh\nprintf 'ORIGINAL\n'\n")
    replacement.write_bytes(b"#!/bin/sh\nprintf 'REPLACEMENT\n'\n")
    selected.chmod(0o700)
    replacement.chmod(0o700)
    original_stat = selected.stat()

    # Bypass only the root-owned ancestry constructor because tmp_path belongs
    # to the test user. Exercise the real open_bound/run/subprocess boundary.
    binding = object.__new__(ev.ExecutableBinding)
    binding.path = str(selected)
    binding.identity = ev._identity(original_stat)
    binding.reason = None
    binding._open = lambda: os.open(selected, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    actual_run = subprocess.run
    calls = []

    def swap_then_run(argv, **kwargs):
        calls.append((argv, kwargs))
        assert argv[0].startswith("/proc/self/fd/")
        assert kwargs["pass_fds"] == (int(argv[0].rsplit("/", 1)[1]),)
        os.replace(replacement, selected)
        assert selected.stat().st_ino != original_stat.st_ino
        return actual_run(argv, **kwargs)

    monkeypatch.setattr(ev.subprocess, "run", swap_then_run)
    result = binding.run([], capture_output=True, text=True, check=True)
    assert result.stdout == "ORIGINAL\n"
    assert b"REPLACEMENT" in selected.read_bytes()
    assert len(calls) == 1
