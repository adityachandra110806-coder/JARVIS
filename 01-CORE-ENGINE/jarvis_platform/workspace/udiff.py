"""udiff: a strict, in-process unified-diff applier for ONE text file (JV-ARCH-601, wave W4).

Ruling COUNCIL-fix1215-w4 item 4; design DESIGN-ARCH-601-r2 section 3.1.

Strict means:
  * exactly one file, named by the caller; the `---` / `+++` headers must name that file;
  * every context and removed line must equal the file's line at exactly the stated position:
    no fuzz, no offset search, no whitespace tolerance;
  * hunks are in order and do not overlap; at most MAX_HUNKS;
  * refused: rename, copy, delete, create (`/dev/null`), mode change, binary patches, any second
    file, any line the format does not define;
  * `\\ No newline at end of file` is honoured exactly (a mismatch is a refusal).

Line endings: the file's are preserved. For a file whose lines all end in CRLF, a patch written
with bare LF lines is read as CRLF (an LF-only patch transport must not turn into a mismatch or
into mixed endings). Nothing else is normalised.

Pure functions on strings: no I/O, no process, no parsing of anything but the diff format.
"""
from __future__ import annotations

import re
from typing import List, Tuple

MAX_HUNKS = 50
NO_NEWLINE = "\\ No newline at end of file"

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_REFUSED_HEADERS = (
    ("rename from", "rename"), ("rename to", "rename"), ("copy from", "copy"), ("copy to", "copy"),
    ("similarity index", "rename or copy"), ("dissimilarity index", "rename or copy"),
    ("deleted file mode", "delete"), ("new file mode", "create"), ("old mode", "mode change"),
    ("new mode", "mode change"), ("Binary files", "binary patch"), ("GIT binary patch", "binary patch"),
)


class PatchError(ValueError):
    """The patch is malformed, unsupported, or does not match the file exactly."""


class _Hunk:
    __slots__ = ("old_start", "old_len", "old", "new")

    def __init__(self, old_start: int, old_len: int) -> None:
        self.old_start, self.old_len = old_start, old_len
        self.old: List[str] = []     # lines WITH their terminator ('' terminator: no newline at EOF)
        self.new: List[str] = []

    @property
    def index(self) -> int:
        """0-based index of the first old line (for an insertion: where the new lines go)."""
        return self.old_start - 1 if self.old_len else self.old_start


def _split(text: str) -> List[str]:
    """The file's lines, each with its '\\n' (the last one may have none). Only '\\n' ends a
    line: '\\r', form feeds and Unicode line separators stay inside the line."""
    out, start = [], 0
    while True:
        i = text.find("\n", start)
        if i < 0:
            if start < len(text):
                out.append(text[start:])
            return out
        out.append(text[start:i + 1])
        start = i + 1


def _header_path(line: str, marker: str) -> str:
    rest = line[len(marker):]
    rest = rest.split("\t", 1)[0].rstrip("\r")
    if rest == "/dev/null":
        raise PatchError("creating or deleting a file with a patch is not supported")
    return rest


def _same_file(named: str, path: str, prefix: str) -> bool:
    return named == path or named == prefix + path


def _parse(patch: str, path: str) -> List[_Hunk]:
    if not isinstance(patch, str) or not patch.strip():
        raise PatchError("empty patch")
    lines = patch.split("\n")
    while lines and lines[-1] in ("", "\r"):       # blank lines after the last hunk mean nothing
        lines.pop()
    i, n = 0, len(lines)
    # ---- preamble: optional `diff --git` and `index` lines, nothing else
    while i < n and not lines[i].startswith("--- "):
        head = lines[i].rstrip("\r")
        for start, what in _REFUSED_HEADERS:
            if head.startswith(start):
                raise PatchError(f"{what} is not supported")
        if not (head.startswith("diff --git ") or head.startswith("index ")):
            raise PatchError(f"unexpected line {i + 1} before the file header")
        if head.startswith("diff --git ") and i != 0:
            raise PatchError("more than one file in the patch")
        i += 1
    if i + 1 >= n or not lines[i + 1].startswith("+++ "):
        raise PatchError("missing '---' / '+++' file header")
    if not _same_file(_header_path(lines[i], "--- "), path, "a/"):
        raise PatchError("the '---' header does not name the step's path")
    if not _same_file(_header_path(lines[i + 1], "+++ "), path, "b/"):
        raise PatchError("the '+++' header does not name the step's path (rename is not supported)")
    i += 2
    hunks: List[_Hunk] = []
    while i < n:
        m = _HUNK.match(lines[i].rstrip("\r"))
        if not m:
            raise PatchError(f"line {i + 1}: expected a hunk header (one file per patch)")
        if len(hunks) >= MAX_HUNKS:
            raise PatchError(f"more than {MAX_HUNKS} hunks")
        old_len = 1 if m.group(2) is None else int(m.group(2))
        new_len = 1 if m.group(4) is None else int(m.group(4))
        h = _Hunk(int(m.group(1)), old_len)
        i += 1
        last = ""                      # tag of the previous body line, for the no-newline marker
        while i < n and (len(h.old) < old_len or len(h.new) < new_len or lines[i] == NO_NEWLINE
                         or lines[i] == NO_NEWLINE + "\r"):
            line = lines[i]
            if line.rstrip("\r") == NO_NEWLINE:
                if last == "":
                    raise PatchError(f"line {i + 1}: misplaced no-newline marker")
                if last in " -":
                    h.old[-1] = h.old[-1][:-1]
                if last in " +":
                    h.new[-1] = h.new[-1][:-1]
                last = ""
                i += 1
                continue
            tag, body = line[:1], line[1:] + "\n"
            if tag == " ":
                h.old.append(body)
                h.new.append(body)
            elif tag == "-":
                h.old.append(body)
            elif tag == "+":
                h.new.append(body)
            else:
                raise PatchError(f"line {i + 1}: not a context, '+' or '-' line")
            if len(h.old) > old_len or len(h.new) > new_len:
                raise PatchError(f"line {i + 1}: more lines than the hunk header states")
            last = tag
            i += 1
        if len(h.old) != old_len or len(h.new) != new_len:
            raise PatchError("a hunk has fewer lines than its header states")
        if old_len == 0 and new_len == 0:
            raise PatchError("empty hunk")
        hunks.append(h)
    if not hunks:
        raise PatchError("the patch has no hunks")
    return hunks


def _crlf_file(lines: List[str]) -> bool:
    ended = [ln for ln in lines if ln.endswith("\n")]
    return bool(ended) and all(ln.endswith("\r\n") for ln in ended)


def _to_crlf(lines: List[str]) -> List[str]:
    return [ln[:-1] + "\r\n" if ln.endswith("\n") else ln for ln in lines]


def apply(old_text: str, patch: str, path: str) -> Tuple[str, int, List[Tuple[int, int]]]:
    """Apply `patch` to `old_text` for the file `path`.

    Returns (new text, number of hunks, [(first, last)]): for each hunk the 1-based inclusive
    range of old lines it reads or replaces. For a pure insertion the range is the neighbouring
    old lines (first > last only when the file is empty). Raises PatchError."""
    hunks = _parse(patch, path)
    old = _split(old_text)
    if _crlf_file(old) and not any(ln.endswith("\r\n") for h in hunks for ln in h.old + h.new):
        for h in hunks:
            h.old, h.new = _to_crlf(h.old), _to_crlf(h.new)
    out: List[str] = []
    ranges: List[Tuple[int, int]] = []
    pos = 0
    for k, h in enumerate(hunks, 1):
        at = h.index
        if at < pos:
            raise PatchError(f"hunk {k} overlaps the previous hunk or is out of order")
        if at + h.old_len > len(old):
            raise PatchError(f"hunk {k} is outside the file")
        if old[at:at + h.old_len] != h.old:
            raise PatchError(f"hunk {k} does not match the file exactly at line {h.old_start} "
                             "(no fuzz, no offset search)")
        out.extend(old[pos:at])
        out.extend(h.new)
        pos = at + h.old_len
        if h.old_len:
            ranges.append((at + 1, at + h.old_len))
        else:
            ranges.append((max(1, at), min(len(old), at + 1)))
    out.extend(old[pos:])
    for ln in out[:-1]:
        if not ln.endswith("\n"):
            raise PatchError("the result would join two lines (a line without a newline is "
                             "not the last line)")
    return "".join(out), len(hunks), ranges
