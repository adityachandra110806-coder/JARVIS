"""Second barrier for tests that run provisioning scripts in dry-run mode (JV-SEC-1207).

The dry-run tests start the real host scripts with ``--dry-run``. Before this module that flag
was the only thing between a regression in a script and a real change to the host the tests
run on. Two test-side barriers are added here; neither changes a script:

* **Root runs are skipped unless explicitly opted in.** As root a regression could really
  provision, so the tests skip when the effective uid is 0, unless the person running them sets
  ``JARVIS_TEST_ALLOW_ROOT_DRY_RUN=1``. The variable is read by tests only.
* **The listed mutating commands are stubbed, with known gaps.** The script's shell gets inert
  replacements for the commands that change a host: as shell functions (bash looks a function
  up before it runs a program, also for a name with slashes, so ``/usr/sbin/useradd`` called as
  a plain command is covered) and as programs at the front of ``PATH`` (so ``command rm``,
  ``env rm`` and ``find -exec rm`` are covered). A stub records its arguments in a log and
  returns 97. It runs nothing. NOT intercepted: ``command /abs``, ``exec /abs`` and ``env /abs``
  (they skip the functions and PATH and reach the real binary), non-bash children (``sh -c``
  ignores BASH_ENV), shell redirections (``> /etc/...`` is not a command), and mutators not in
  the list (``sed -i``, ``python3 -c``, ``git``). ``absolute_path_bypasses()`` lets the
  inventory test refuse the first three forms in the host scripts.

This is a test seam. It proves nothing about a script path the tests do not reach.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Mapping, Optional

OPT_IN = "JARVIS_TEST_ALLOW_ROOT_DRY_RUN"

# `command /abs`, `exec /abs`, `env /abs` (options and VAR=value words allowed in between, quotes
# allowed on the path): these reach the real binary past every stub. `command -v/-V` only looks up.
_BYPASS = re.compile(r"(?:^|[\s;&|(`])(command|exec|env)((?:\s+(?:-[A-Za-z-]+|[A-Za-z_][A-Za-z0-9_]*=\S*))*)"
                     r"\s+[\"']?/")


def absolute_path_bypasses(text: str) -> List[str]:
    """The non-comment lines of a shell script that use a stub-bypassing absolute-path form."""
    hits = []
    for ln in text.splitlines():
        if ln.lstrip().startswith("#"):
            continue
        for m in _BYPASS.finditer(ln):
            if m.group(1) == "command" and re.search(r"(?:^|\s)-[A-Za-z]*[vV]", m.group(2)):
                continue
            hits.append(ln.strip())
            break
    return hits
STUB_RC = 97
LOG_VAR = "JARVIS_TEST_STUB_LOG"

# Commands that change a host. Read-only tools the scripts need in a dry run (grep, sed, awk,
# find, cat, python3, git, getent, id, stat, test) are deliberately not here.
MUTATING_COMMANDS = (
    # privilege and identity switches: whatever follows them is not run either
    "sudo", "su", "runuser", "doas", "pkexec",
    # files
    "rm", "rmdir", "mv", "cp", "install", "mkdir", "touch", "ln", "chmod", "chown", "chgrp",
    "tee", "truncate", "dd", "shred", "tar", "setfacl", "setcap", "mount", "umount",
    # accounts
    "useradd", "userdel", "usermod", "groupadd", "groupdel", "gpasswd", "passwd", "chpasswd",
    "adduser", "deluser", "addgroup",
    # services, packages, engines, network fetches, kernel settings
    "systemctl", "loginctl", "service", "apt", "apt-get", "dpkg", "snap", "pip", "pip3",
    "docker", "podman", "dockerd-rootless-setuptool.sh", "dockerd-rootless.sh",
    "curl", "wget", "sysctl",
)
ABSOLUTE_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/usr/local/sbin")
# Absolute program paths the scripts name outside those directories.
EXTRA_ABSOLUTE = (
    "/usr/libexec/docker/dockerd-rootless.sh",
    "/usr/share/docker.io/contrib/dockerd-rootless.sh",
)
# Interpreters the scripts need for read-only checks and also use to change the host
# (``python3 -m venv``, ``<venv>/bin/python -m pip install``). They are stubbed only for the
# module runs that install; any other call goes to the real program.
FILTERED_INTERPRETERS = ("python3", "python", "/usr/bin/python3", "/srv/jarvis/venv/bin/python",
                         "/srv/jarvis/venv/bin/python3")
INSTALLING_MODULES = ("venv", "pip", "ensurepip")


def effective_uid() -> Optional[int]:
    """The effective uid, or None where the platform has none (Windows)."""
    geteuid = getattr(os, "geteuid", None)
    return geteuid() if geteuid is not None else None


def root_run_refusal(euid: Optional[int] = None,
                     environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """The skip reason for a root run that was not opted in, else None."""
    euid = effective_uid() if euid is None else euid
    environ = os.environ if environ is None else environ
    if euid == 0 and environ.get(OPT_IN) != "1":
        return (f"JV-SEC-1207: running as root; the dry-run script tests are skipped unless "
                f"{OPT_IN}=1 is set (the commands are stubbed either way)")
    return None


def _posix(path: Path) -> str:
    return path.resolve().as_posix()


def _shell_path(path: Path) -> str:
    """The path as a bash on this host spells it inside PATH (``/d/x`` for ``D:/x`` on Windows)."""
    text = _posix(path)
    if os.name == "nt" and len(text) > 2 and text[1] == ":":
        return "/" + text[0].lower() + text[2:]
    return text


def write_stubs(directory: Path) -> dict:
    """Write the stub functions and stub programs under ``directory``.

    Returns the environment additions for the script's shell: ``BASH_ENV`` (bash reads it
    before a non-interactive script), the log variable, and the directory to put first on
    ``PATH`` under the key ``"stub_bin"``.
    """
    directory.mkdir(parents=True, exist_ok=True)
    bin_dir = directory / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = directory / "stub.log"
    log.write_bytes(b"")
    lines = [
        "# Test stubs (JV-SEC-1207): record the call, run nothing.",
        # Set inside the shell too: a bash launcher may put its own directories first on PATH.
        f"PATH=\"{_shell_path(bin_dir)}:$PATH\"; export PATH",
        f"__jarvis_test_stub() {{ builtin printf '%s\\n' \"$*\" >> \"${LOG_VAR}\"; return {STUB_RC}; }}",
    ]
    names: List[str] = list(MUTATING_COMMANDS)
    names += [f"{d}/{name}" for d in ABSOLUTE_DIRS for name in MUTATING_COMMANDS]
    names += list(EXTRA_ABSOLUTE)
    for name in names:
        lines.append(f"function {name} {{ __jarvis_test_stub {name} \"$@\"; }}")
    installing = "|".join(f'*" -m {module} "*' for module in INSTALLING_MODULES)
    for name in FILTERED_INTERPRETERS:
        lines.append(f"function {name} {{ case \" $* \" in {installing}) __jarvis_test_stub {name} \"$@\";; "
                     f"*) command {name} \"$@\";; esac; }}")
    (directory / "stubs.sh").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    for name in MUTATING_COMMANDS:
        program = bin_dir / name
        program.write_bytes(
            f"#!/bin/sh\nprintf '%s\\n' \"{name} $*\" >> \"${LOG_VAR}\"\nexit {STUB_RC}\n".encode("utf-8"))
        program.chmod(0o755)
    return {"BASH_ENV": _posix(directory / "stubs.sh"), LOG_VAR: _posix(log),
            "stub_bin": str(bin_dir.resolve())}


def stub_environment(stubs: Mapping[str, str], base: Optional[Mapping[str, str]] = None) -> dict:
    """A copy of the environment with the stubs in force. Never mutates ``os.environ``."""
    env = dict(os.environ if base is None else base)
    env["BASH_ENV"] = stubs["BASH_ENV"]
    env[LOG_VAR] = stubs[LOG_VAR]
    env["PATH"] = stubs["stub_bin"] + os.pathsep + env.get("PATH", "")
    return env


def reset_log(stubs: Mapping[str, str]) -> None:
    Path(stubs[LOG_VAR]).write_bytes(b"")


def stub_calls(stubs: Mapping[str, str]) -> List[str]:
    """The commands the stubs intercepted since the last reset."""
    text = Path(stubs[LOG_VAR]).read_bytes().decode("utf-8", "replace")
    return [line for line in text.splitlines() if line.strip()]
