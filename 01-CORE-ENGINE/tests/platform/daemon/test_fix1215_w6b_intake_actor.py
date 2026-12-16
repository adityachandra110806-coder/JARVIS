"""fix1215 W6b item 4 (COUNCIL-fix1215-w6b-RULING), JV-MNT-108: the POSIX CLI audit actor comes
from the effective uid, never from the environment.
"""
import ast
import os
import pathlib
import sys
import types
from types import SimpleNamespace

import pytest

from jarvis_platform.daemon import JarvisDaemon, MissionQueue, QState, intake
from jarvis_platform.mission import MissionState, MissionStore

ENGINE_ROOT = pathlib.Path(__file__).resolve().parents[3]
PLATFORM = ENGINE_ROOT / "jarvis_platform"


# ------------------------------------------------------------------ JV-MNT-108
def _spoofed_env(monkeypatch):
    for name in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        monkeypatch.setenv(name, "root")


def _fake_posix(monkeypatch, getpwuid):
    monkeypatch.setattr(intake, "_is_posix", lambda: True, raising=False)
    monkeypatch.setitem(sys.modules, "pwd", types.SimpleNamespace(getpwuid=getpwuid))
    monkeypatch.setattr(os, "geteuid", lambda: 1234, raising=False)


def test_mnt108_posix_actor_is_the_effective_account_not_the_environment(monkeypatch):
    _spoofed_env(monkeypatch)
    asked = []

    def getpwuid(uid):
        asked.append(uid)
        return SimpleNamespace(pw_name="alice")

    _fake_posix(monkeypatch, getpwuid)
    assert intake.cli_actor() == "cli:alice"       # was cli:root (getpass.getuser reads LOGNAME)
    assert asked == [1234]                         # the EFFECTIVE uid was looked up


def test_mnt108_posix_lookup_failure_is_unknown_never_the_environment(monkeypatch):
    _spoofed_env(monkeypatch)

    def getpwuid(uid):
        raise KeyError(uid)

    _fake_posix(monkeypatch, getpwuid)
    assert intake.cli_actor() == "cli:unknown"


def test_mnt108_windows_fallback_is_kept(monkeypatch):
    monkeypatch.setattr(intake, "_is_posix", lambda: False, raising=False)
    monkeypatch.setattr(intake.getpass, "getuser", lambda: "winuser")
    assert intake.cli_actor() == "cli:winuser"
