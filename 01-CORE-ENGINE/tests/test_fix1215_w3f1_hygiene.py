"""Hygiene: final newlines for the nine new W3-fixer1 files (REVIEW-w3f1-w6br3 N-1).

Same method as COUNCIL-fix1215-w10 item 10: each named file must end in exactly one 0x0A.
"""
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]

FINAL_NEWLINE_FILES = (
    "tests/test_scope_guard_gov303.py",
    "tests/test_scope_guard_import_closure.py",
    "tests/platform/api/test_gates_gov104.py",
    "tests/platform/report/test_morning_objections_gov803.py",
    "tests/platform/report/test_morning_tests_sec405.py",
    "tests/test_interpreter_trace_sec1000.py",
    "tests/test_product_does_not_import_tests.py",
    "tests/test_kernel_layer_direction.py",
    "tests/platform/sim_entry.py",
    "tests/test_fix1215_w3f1_hygiene.py",
)


@pytest.mark.parametrize("rel", FINAL_NEWLINE_FILES)
def test_file_ends_with_a_final_newline(rel):
    raw = (ENGINE / rel).read_bytes()
    assert raw[-1:] == b"\n", f"{rel}: final byte is 0x{raw[-1]:02X}, not 0x0A"
    assert raw[-2:] not in (b"\n\n", b"\r\r"), f"{rel}: more than one final newline"
