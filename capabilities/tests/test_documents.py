import os
import subprocess
import shutil

from capabilities.documents import generate_pdf, validate_pdf, PdfValidationError

import pytest


def test_generate_and_self_validate():
    data = generate_pdf("JARVIS Tier-1 Report", ["line one", "line two (with) special \\chars"])
    objects, pages = validate_pdf(data)
    assert pages == 1
    assert objects >= 5


def test_corrupted_xref_is_rejected():
    data = bytearray(generate_pdf("Title", ["a"]))
    # Flip a digit inside the FIRST real (non-free) xref entry's byte offset,
    # which comes right after the "0000000000 65535 f \n" free-list head.
    free_idx = data.find(b"0000000000 65535 f \n")
    entry_idx = free_idx + len(b"0000000000 65535 f \n")
    assert data[entry_idx : entry_idx + 1].isdigit()
    digit = data[entry_idx]
    data[entry_idx] = ord("9") if chr(digit) != "9" else ord("1")
    with pytest.raises(PdfValidationError):
        validate_pdf(bytes(data))


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext not installed")
def test_independent_third_party_parser_reads_it(tmp_path):
    """Real-world verification, not self-validation: an independent parser
    (poppler's pdftotext) must also successfully read this file."""
    data = generate_pdf("Independent Parser Check", ["alpha", "beta", "gamma"])
    pdf_path = tmp_path / "out.pdf"
    pdf_path.write_bytes(data)
    proc = subprocess.run(
        ["pdftotext", str(pdf_path), "-"],
        capture_output=True, text=True, timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "alpha" in proc.stdout
    assert "beta" in proc.stdout
    assert "Independent Parser Check" in proc.stdout
