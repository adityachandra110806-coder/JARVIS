"""Provider-destination approval for the step-wise loop (JV-ARCH-601 D; COUNCIL-fix1215-w4 item 6;
design DESIGN-ARCH-601-r2 section 6.2).

Before the step-wise loop sends ANY repository observation to a model, the operator must have
approved the provider destination for that repository, in a root-controlled file:

  POSIX:   /etc/jarvis/provider_destinations.json   (same ownership / mode / no-follow checks as
           the approved-repos registry: approved_repos.trusted_file_problem)
  Windows: <JARVIS_DATA>/provider_destinations.json, ADVISORY (development only)

  {"version": 1, "repos": {"<realpath of approved repo>": ["claude:https://api.anthropic.com",
                                                          "ollama:http://127.0.0.1:11434"]}}

It is never read from repository content or the task row. The daemon cannot write it. Missing,
unsafe, unreadable or malformed = nothing is approved (fail closed).
"""
from __future__ import annotations

import json
import os
import stat
from typing import Any, Dict, List, Mapping, Optional, Tuple

from . import approved_repos as _ar

FILE_NAME = "provider_destinations.json"
MAX_BYTES = 256 * 1024
MAX_REPOS = 500
MAX_DESTS = 16
REFUSED = "provider destination not approved for this repository"
WINDOWS_LABEL = ("ADVISORY (Windows development): the provider-destination file lives in the data "
                 "directory and is not root-controlled")


def path(env: Optional[Mapping[str, str]] = None) -> str:
    if _ar.POSIX:
        return os.path.join(_ar.ETC_DIR, FILE_NAME)
    return os.path.join(_ar.data_dir(env), FILE_NAME)


def _canon(repo: str) -> str:
    """The repository key, canonicalised as approved_repos compares repositories (R2-N3)."""
    return os.path.normcase(os.path.realpath(repo))


def _parse(raw: bytes) -> Tuple[Dict[str, List[str]], List[str]]:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        return {}, [f"provider-destination file is not valid JSON ({type(exc).__name__})"]
    repos = doc.get("repos") if isinstance(doc, dict) and doc.get("version") == 1 else None
    if not isinstance(repos, dict) or len(repos) > MAX_REPOS:
        return {}, ['provider-destination file must be {"version": 1, "repos": {...}}']
    out: Dict[str, List[str]] = {}
    for k, v in repos.items():
        if not isinstance(k, str) or not os.path.isabs(k) or not isinstance(v, list) \
                or len(v) > MAX_DESTS or not all(isinstance(d, str) and d for d in v):
            return {}, ["provider-destination file has a malformed entry"]
        out[_canon(k)] = list(v)
    return out, []


def _read(p: str, **trust: Any) -> Tuple[Dict[str, List[str]], List[str]]:
    if _ar.POSIX:
        why = _ar.trusted_file_problem(p, **trust)
        if why is not None:
            return {}, [f"provider-destination file {p}: {why}"]
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    else:
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            return {}, ["missing"]
        except OSError as exc:
            return {}, [f"provider-destination file not readable ({type(exc).__name__})"]
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400 \
                or not stat.S_ISREG(st.st_mode):
            return {}, ["provider-destination file is a link or not a regular file"]
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    try:
        before = os.lstat(p)
        fd = os.open(p, flags)
    except OSError as exc:
        return {}, [f"provider-destination file not readable ({type(exc).__name__})"]
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES \
                or (_ar.POSIX and (st.st_dev, st.st_ino) != (before.st_dev, before.st_ino)):
            return {}, ["provider-destination file changed, is too large or is not regular"]
        raw = os.read(fd, MAX_BYTES + 1)
    except OSError as exc:
        return {}, [f"provider-destination file not readable ({type(exc).__name__})"]
    finally:
        os.close(fd)
    return _parse(raw)


def refusal(repo: Any, descriptor: Any, env: Optional[Mapping[str, str]] = None,
            **trust: Any) -> Optional[str]:
    """None when `descriptor` is approved for `repo`; else the refusal text (fail closed)."""
    if not isinstance(repo, str) or not repo.strip() or not isinstance(descriptor, str) \
            or not descriptor.strip():
        return f"{REFUSED} (no repository or no provider descriptor)"
    table, problems = _read(path(env), **trust)
    if problems:
        return f"{REFUSED} ({problems[0][:200]})"
    if descriptor not in table.get(_canon(repo), []):
        return REFUSED
    return None
