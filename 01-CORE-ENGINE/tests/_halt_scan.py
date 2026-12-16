"""Text scan for commands that would remove or move the HALT marker (JV-MNT-1206).

The older checks looked for the one spelling ``rm -f /etc/jarvis/HALT``. This scan also
recognizes ``unlink``, ``os.remove``/``os.unlink``/``Path.unlink``, ``mv``, ``find ... -delete``
and other ``rm`` spellings. It is a text scan of scripts under test, nothing more: it runs
nothing and proves nothing about a script it has not been shown.
"""
from __future__ import annotations

import re
from typing import List

_HALT = r"(?:/etc/jarvis/HALT\b|\$\{?(?:JARVIS_)?HALT(?:_FILE)?\}?|\bHALT_FILE\b|\bhalt_file\b)"
_ARGS = r"[^\n;|&]*"
_FORMS = (
    re.compile(rf"\brm\b{_ARGS}{_HALT}"),
    re.compile(rf"\bunlink\b{_ARGS}{_HALT}"),
    re.compile(rf"\bmv\b{_ARGS}{_HALT}"),
    re.compile(rf"\bfind\b[^\n]*(?:{_HALT}|/etc/jarvis\b)[^\n]*-delete\b"),
    re.compile(rf"\bos\.(?:remove|unlink|rename|replace)\([^)\n]*{_HALT}"),
    re.compile(rf"\bshutil\.move\([^)\n]*{_HALT}"),
    re.compile(rf"{_HALT}[^\n]*\.unlink\("),
)


def halt_removal_lines(text: str) -> List[str]:
    """Lines of ``text`` that contain a recognized HALT removal or move form."""
    return [line.strip() for line in text.splitlines()
            if any(form.search(line) for form in _FORMS)]
