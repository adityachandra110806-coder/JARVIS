"""Environment for test helpers that run plain ``git`` (JV-*-1261, JV-MNT-1311).

A test helper that runs ``git`` with the inherited environment reads the developer's global
and system git configuration: a global ``core.hooksPath``, ``init.templateDir``, signing or
filter setting then changes what the test does. ``hermetic_git_env`` returns a copy of the
environment that points the global config at the null device and switches the system config
off. Repository-local configuration (what the tests set themselves) is unaffected.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional


def hermetic_git_env(base: Optional[Mapping[str, str]] = None) -> dict:
    env = dict(os.environ if base is None else base)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env
