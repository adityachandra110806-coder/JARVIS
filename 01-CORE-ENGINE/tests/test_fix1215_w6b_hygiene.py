"""Hygiene: final newline for the new W6b round-3 file (REVIEW-w3f1-w6br3 B, required fix 5).

Same method as COUNCIL-fix1215-w10 item 10: each named file must end in exactly one 0x0A.
"""
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]

FINAL_NEWLINE_FILES = (
    "tests/test_fix1215_w6b_sandbox.py",
    "tests/test_fix1215_w6b_hygiene.py",
)


@pytest.mark.parametrize("rel", FINAL_NEWLINE_FILES)
def test_file_ends_with_a_final_newline(rel):
    raw = (ENGINE / rel).read_bytes()
    assert raw[-1:] == b"\n", f"{rel}: final byte is 0x{raw[-1]:02X}, not 0x0A"
    assert raw[-2:] not in (b"\n\n", b"\r\r"), f"{rel}: more than one final newline"
