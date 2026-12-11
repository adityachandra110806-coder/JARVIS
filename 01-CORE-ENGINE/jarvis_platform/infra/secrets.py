"""Secret get/set via keyring with env-var fallback. Values are never logged.

A secret has ONE canonical name: lowercase, with "-" and "." written as "_".
`get_secret("ANTHROPIC_API_KEY")` and `get_secret("anthropic_api_key")` therefore read
the same keyring entry and the same env var (`JARVIS_SECRET_ANTHROPIC_API_KEY`).
"""
from __future__ import annotations

import os
from typing import Optional

SERVICE = "jarvis"


def canonical_name(name: str) -> str:
    return name.strip().lower().replace("-", "_").replace(".", "_")


def _env_name(name: str) -> str:
    return "JARVIS_SECRET_" + canonical_name(name).upper()


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def get_secret(name: str) -> Optional[str]:
    if not isinstance(name, str) or not name.strip():
        return None
    kr = _keyring()
    if kr is not None:
        # canonical entry first; then the exact spelling, for entries stored before
        # names were canonical
        for entry in dict.fromkeys((canonical_name(name), name)):
            try:
                v = kr.get_password(SERVICE, entry)
            except Exception:
                continue  # an unusable keyring backend falls back to the environment
            if v:
                return v
    return os.environ.get(_env_name(name)) or None


def set_secret(name: str, value: str) -> bool:
    """Store in keyring under the canonical name. Returns False if no keyring backend is usable."""
    if not isinstance(name, str) or not name.strip():
        return False
    kr = _keyring()
    if kr is None:
        return False
    try:
        kr.set_password(SERVICE, canonical_name(name), value)
        return True
    except Exception:
        return False
