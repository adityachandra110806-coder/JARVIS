"""Text scan for commands that would remove or move the HALT marker (JV-MNT-1206).

The older checks looked for the one spelling ``rm -f /etc/jarvis/HALT``. This scan also
recognizes ``unlink``, ``os.remove``/``os.unlink``/``Path.unlink``, ``mv``, ``find ... -delete``
and other ``rm`` spellings. It is a text scan of scripts under test, nothing more: it runs
nothing and proves nothing about a script it has not been shown.

Review finding B2-L3 (Council COUNCIL-fix1215-w10 item 8) listed forms that the first version
(lines 13-23 of this file at commit 7d35606: ``_HALT``, ``_ARGS`` and ``_FORMS``) missed. The
scan now also recognizes:

* the parent directory as the target: ``rm -rf /etc/jarvis``, ``rm -rf /etc/jarvis/`` and
  ``mv /etc/jarvis <elsewhere>`` (the directory as the source of the move);
* a command continued on the next line (a trailing backslash, or a PowerShell backtick);
* a glob in the marker's directory that matches the marker's name (``/etc/jarvis/H*``);
* lowercase and mixed-case variable names (``"$halt"``, ``halt_path``, ``$HaltFile``);
* PowerShell ``Remove-Item`` and ``Move-Item``.

It is still a text lint. A form it has not been taught is not reported.
"""
from __future__ import annotations

import fnmatch
import re
from typing import List

_NAME = r"(?:JARVIS_)?HALT(?:_?(?:FILE|PATH|MARKER))?"
_HALT = (r"(?:/etc/jarvis/HALT\b"
         rf"|(?i:\$\{{?(?:env:)?{_NAME}\}}?)(?![A-Za-z0-9_])"
         r"|(?i:\b(?:JARVIS_)?HALT_(?:FILE|PATH|MARKER)\b))")
_ARGS = r"[^\n;|&]*"
_PS_REMOVE = r"(?i:(?<![\w-])(?:Remove-Item|Move-Item)(?![\w-]))"
_FORMS = (
    re.compile(rf"\brm\b{_ARGS}{_HALT}"),
    re.compile(rf"\bunlink\b{_ARGS}{_HALT}"),
    re.compile(rf"\bmv\b{_ARGS}{_HALT}"),
    re.compile(rf"{_PS_REMOVE}{_ARGS}{_HALT}"),
    re.compile(rf"\bfind\b[^\n]*(?:{_HALT}|/etc/jarvis\b)[^\n]*-delete\b"),
    re.compile(rf"\bos\.(?:remove|unlink|rename|replace)\([^)\n]*{_HALT}"),
    re.compile(rf"\bshutil\.move\([^)\n]*{_HALT}"),
    re.compile(rf"{_HALT}[^\n]*\.unlink\("),
)
# Shell commands whose operands are checked for the parent-directory and glob forms.
_COMMAND = re.compile(rf"(?:\b(?P<sh>rm|mv|unlink)\b|(?P<ps>{_PS_REMOVE}))(?P<args>{_ARGS})")
_CONTINUATION = re.compile(r"[ \t]*(?:\\|(?<=[ \t])`)[ \t]*\r?\n[ \t]*")
_PARENT = re.compile(r"/etc/jarvis/?")
_IN_DIR = re.compile(r"/etc/jarvis/([^/]+)")


def _operands(args: str) -> List[str]:
    """The non-option words of a command's argument text, without their quotes."""
    words = [w.strip("\"'`") for w in args.split()]
    return [w for w in words if w and not w.startswith("-")]


def _targets_marker_through_its_directory(line: str) -> bool:
    for m in _COMMAND.finditer(line):
        name = (m.group("sh") or m.group("ps")).lower()
        operands = _operands(m.group("args"))
        moving = name in ("mv", "move-item")
        for position, word in enumerate(operands):
            # The directory itself: removed by rm, or moved away as the SOURCE of a move
            # (a file moved INTO the directory is not a removal of the marker).
            if _PARENT.fullmatch(word) and (not moving or position == 0):
                return True
            inside = _IN_DIR.fullmatch(word)
            if inside and any(c in inside.group(1) for c in "*?[") \
                    and fnmatch.fnmatchcase("HALT", inside.group(1)):
                return True
    return False


def _logical_lines(text: str) -> List[str]:
    """Physical lines, with a continued command joined onto one line."""
    return _CONTINUATION.sub(" ", text).splitlines()


def halt_removal_lines(text: str) -> List[str]:
    """Lines of ``text`` that contain a recognized HALT removal or move form.

    A command that continues over several physical lines is returned as one joined line.
    """
    return [line.strip() for line in _logical_lines(text)
            if any(form.search(line) for form in _FORMS)
            or _targets_marker_through_its_directory(line)]
