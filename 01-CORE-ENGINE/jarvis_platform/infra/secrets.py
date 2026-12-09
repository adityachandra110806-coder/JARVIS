"""Secret get/set via keyring with env-var fallback. Values are never logged."""
from __future__ import annotations

import os
from typing import Optional

SERVICE = "jarvis"


def _env_name(name: str) -> str:
    return "JARVIS_SECRET_" + name.upper().replace("-", "_").replace(".", "_")


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def get_secret(name: str) -> Optional[str]:
    kr = _keyring()
    if kr is not None:
        try:
            v = kr.get_password(SERVICE, name)
            if v:
                return v
        except Exception:
            pass
    return os.environ.get(_env_name(name)) or None


def set_secret(name: str, value: str) -> bool:
    """Store in keyring. Returns False if no keyring backend is usable."""
    kr = _keyring()
    if kr is None:
        return False
    try:
        kr.set_password(SERVICE, name, value)
        return True
    except Exception:
        return False