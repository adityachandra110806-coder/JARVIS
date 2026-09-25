"""Document generation — Capability #10 MMI.

Generates a real, valid, structured PDF using stdlib only (no reportlab/
fpdf — CLAUDE.md's stdlib-only convention is worth keeping for something
this bounded). PDF is hand-built at the object/xref level: header, a page
tree, a content stream drawing real text, an xref table with correct byte
offsets, and a trailer.

Validated structurally by `validate_pdf()` — this repo has no PDF-reading
library available (network-installable, but unnecessary for a bounded
MMI), so validation is a real, independent parse of the file's own
structure: header magic, that every xref-table byte offset actually points
at the object it claims to, and a parseable trailer with a `Root` that
resolves. This is genuine structural validation, not merely "the file was
written."
"""

from __future__ import annotations

import re
from typing import List, Tuple


def _pdf_escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def generate_pdf(title: str, lines: List[str]) -> bytes:
    """Generate a PDF with Latin-1 text only.

    Characters outside Latin-1 in the title or lines are replaced with question
    marks (?), without an error or warning returned to the caller. Unicode text
    outside this character set is not preserved.
    """
    objects: List[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)  # 1-indexed object number

    font_num = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    content_lines = [f"BT /F1 18 Tf 72 720 Td ({_pdf_escape(title)}) Tj ET"]
    y = 690
    for line in lines:
        content_lines.append(f"BT /F1 11 Tf 72 {y} Td ({_pdf_escape(line)}) Tj ET")
        y -= 16
    content = "\n".join(content_lines).encode("latin-1", errors="replace")
    stream_obj = (
        f"<< /Length {len(content)} >>\nstream\n".encode("latin-1")
        + content
        + b"\nendstream"
    )
    content_num = add(stream_obj)

    page_num_placeholder = len(objects) + 2  # page object comes after resources
    resources_num = add(f"<< /Font << /F1 {font_num} 0 R >> >>".encode("latin-1"))
    page_num = add(
        (
            f"<< /Type /Page /Parent {page_num_placeholder + 1} 0 R "
            f"/MediaBox [0 0 612 792] /Resources {resources_num} 0 R "
            f"/Contents {content_num} 0 R >>"
        ).encode("latin-1")
    )
    pages_num = add(f"<< /Type /Pages /Kids [{page_num} 0 R] /Count 1 >>".encode("latin-1"))
    catalog_num = add(f"<< /Type /Catalog /Pages {pages_num} 0 R >>".encode("latin-1"))

    out = bytearray()
    out += b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    offsets = [0] * (len(objects) + 1)
    for i, body in enumerate(objects, start=1):
        offsets[i] = len(out)
        out += f"{i} 0 obj\n".encode("latin-1")
        out += body
        out += b"\nendobj\n"

    xref_offset = len(out)
    n = len(objects) + 1
    out += f"xref\n0 {n}\n".encode("latin-1")
    out += b"0000000000 65535 f \n"
    for i in range(1, n):
        out += f"{offsets[i]:010d} 00000 n \n".encode("latin-1")

    out += (
        f"trailer\n<< /Size {n} /Root {catalog_num} 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF"
    ).encode("latin-1")
    return bytes(out)


class PdfValidationError(RuntimeError):
    pass


def validate_pdf(data: bytes) -> Tuple[int, int]:
    """Real structural validation: header, xref offsets resolve to their
    claimed objects, trailer parses and its Root resolves to a real object.
    Returns (object_count, page_count) on success; raises on any structural
    defect."""
    if not data.startswith(b"%PDF-1."):
        raise PdfValidationError("missing %PDF header")
    if not data.rstrip().endswith(b"%%EOF"):
        raise PdfValidationError("missing %%EOF trailer marker")

    m = re.search(rb"startxref\s+(\d+)\s+%%EOF", data)
    if not m:
        raise PdfValidationError("no startxref pointer found")
    xref_offset = int(m.group(1))

    xref_chunk = data[xref_offset:]
    m2 = re.match(rb"xref\s+0\s+(\d+)\s+", xref_chunk)
    if not m2:
        raise PdfValidationError("xref table not found at startxref offset")
    count = int(m2.group(1))

    entries = re.findall(rb"(\d{10}) (\d{5}) ([nf]) ?\r?\n", xref_chunk)
    if len(entries) < count:
        raise PdfValidationError(
            f"xref table declares {count} entries but only {len(entries)} parsed"
        )

    for i in range(1, count):
        offset = int(entries[i][0])
        marker = data[offset : offset + 20]
        expected = f"{i} 0 obj".encode("latin-1")
        if not marker.startswith(expected):
            raise PdfValidationError(
                f"xref entry {i} points at offset {offset}, but the object "
                f"header there is invalid (expected object {i})"
            )

    trailer_match = re.search(rb"trailer\s*<<(.*?)>>", data, re.DOTALL)
    if not trailer_match:
        raise PdfValidationError("no trailer dictionary found")
    root_match = re.search(rb"/Root (\d+) 0 R", trailer_match.group(1))
    if not root_match:
        raise PdfValidationError("trailer has no /Root reference")
    root_num = int(root_match.group(1))
    if root_num < 1 or root_num >= count:
        raise PdfValidationError(f"/Root {root_num} is out of range for {count} objects")

    page_count_match = re.search(rb"/Type\s*/Pages.*?/Count (\d+)", data, re.DOTALL)
    page_count = int(page_count_match.group(1)) if page_count_match else 0

    return count - 1, page_count
