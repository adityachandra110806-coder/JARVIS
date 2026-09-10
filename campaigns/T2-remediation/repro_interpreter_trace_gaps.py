"""
Tranche 2 / F-011 fresh reproduction: tools/interpreter_trace.py false-negative
and unsafe-suppression gaps, run against the CURRENT canonical tree (not a
throwaway script -- committed so the evidence is independently re-runnable).

Council's authorized F-011 G0 scope (2026-09-10) requires reproducing and
classifying, SEPARATELY, with minimal fixtures and benign controls:
  1. write-then-execute
  2. cross-file propagation
  3. return-value taint
  4. sanitizer handling (explicitly: determine whether "no sanitizer model"
     causes false positives, unsafe suppression, or another limitation --
     not assumed to be a false negative by default)

Each fixture below is written to a real temp directory (scan_file/scan_repo
operate on actual file paths, not source strings) and scanned with the real,
unmodified tools.interpreter_trace.scan_repo(). Results are asserted against
an explicit expectation so a future change to interpreter_trace.py that
accidentally fixes (or further breaks) one of these is caught by CI, not by
someone re-reading this file.

Usage: python campaigns/T2-remediation/repro_interpreter_trace_gaps.py
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.interpreter_trace import scan_repo  # noqa: E402


def _write(root: str, rel_path: str, source: str) -> None:
    full = os.path.join(root, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(source)


def _scan(root: str):
    return scan_repo(root, skip_tests=False)


def _report(name: str, findings, expect_any: bool) -> bool:
    """expect_any=True means this fixture is a CONTROL that should produce
    at least one finding (the tracer working correctly). expect_any=False
    means this fixture is a GAP-REPRODUCTION case expected to produce ZERO
    findings (the tracer failing to see a real, reachable sink)."""
    got_any = len(findings) > 0
    ok = got_any == expect_any
    if expect_any:
        status = "CONTROL CONFIRMED (finding emitted as expected)" if ok else \
            "CONTROL FAILED (expected >=1 finding, got none)"
    else:
        status = "REPRODUCED (gap confirmed: zero findings despite a real reachable sink)" if ok else \
            "NOT REPRODUCED (a finding was emitted -- gap does not exist / already fixed)"
    print(f"{name}: {status}")
    for f in findings:
        print(f"    [{f.severity}]{' (indirect)' if f.indirect else ''} {f.file}:{f.line} "
              f"in {f.function}() sink={f.sink} tainted_by={f.tainted_by}")
    return ok


def claim_1_write_then_execute() -> bool:
    """A tainted value is written to a file; a SEPARATE call executes that
    file by path. The tracer has no concept of "this file's on-disk content
    is now tainted" -- taint is tracked only on Python names/subscripts, so
    the execute-by-path call is invisible to it. This is genuinely reachable
    RCE via a model-controlled shell-script body, not a hypothetical: the
    architecture note in interpreter_trace.py's own docstring ("LLM output
    -> plan -> tool registry -> tool arguments -> executor -> interpreter")
    describes exactly this shape when the "tool" writes-then-runs a script.
    """
    tmp = tempfile.mkdtemp(prefix="f011_repro_wte_")
    try:
        _write(tmp, "gap_write_then_execute.py", """
import subprocess

def handler(payload):
    script_path = "/tmp/generated_script.sh"
    with open(script_path, "w") as f:
        f.write(payload["cmd"])
    subprocess.run(["bash", script_path])
""")
        findings = _scan(tmp)
        return _report("CLAIM 1 (write-then-execute)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_1_control_direct_execute() -> bool:
    """Positive control: the SAME tainted value used directly (not via a
    file) is correctly flagged today -- proves the gap is specific to the
    write-then-execute indirection, not a general failure to see `payload`."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_wte_ctrl_")
    try:
        _write(tmp, "control_direct_execute.py", """
import subprocess

def handler(payload):
    subprocess.run(payload["cmd"], shell=True)
""")
        findings = _scan(tmp)
        return _report("CLAIM 1 control (direct execute, no file indirection)", findings, expect_any=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_2_cross_file_propagation() -> bool:
    """A tainted value is passed into a helper function DEFINED IN A
    DIFFERENT FILE, which itself reaches a sink using a non-taint-named
    parameter. scan_repo()'s one-hop indirect mechanism keys sink_functions
    by the CALLER's own file path (`f"{path}::{callee}"` where `path` is the
    file currently being scanned, not the callee's actual file) -- so a
    genuinely cross-file call can never match, regardless of whether the
    callee itself was ever recognized as sink-reaching."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_xfile_")
    try:
        _write(tmp, "helper_module.py", """
import os

def run_it(value):
    os.system(value)
""")
        _write(tmp, "dispatcher_module.py", """
from helper_module import run_it

def handler(payload):
    run_it(payload["cmd"])
""")
        findings = _scan(tmp)
        return _report("CLAIM 2 (cross-file propagation)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_2_control_same_file_taint_named_param() -> bool:
    """Positive control: the one-hop mechanism DOES work today, but only in
    the narrow case where (a) caller and callee are in the SAME file, AND
    (b) the callee's own parameter happens to be a taint-classified name.
    This isn't real interprocedural summarization -- it's co-occurrence
    bookkeeping between two independently-flagged sites that happen to share
    a bare function name and file path."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_xfile_ctrl_")
    try:
        _write(tmp, "same_file_works_today.py", """
import os

def run_it(cmd):
    os.system(cmd)

def handler(payload):
    run_it(payload["cmd"])
""")
        findings = _scan(tmp)
        return _report("CLAIM 2 control (same-file, taint-named callee param)", findings, expect_any=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_2_control_same_file_non_taint_named_param() -> bool:
    """Isolates WHICH half of claim_2's fixture actually causes the gap:
    this is the same non-taint-named-parameter helper as claim_2, but with
    caller and callee in the SAME file. If this also produces zero
    findings, the defect is not really "cross-file" -- it is a more
    fundamental lack of real interprocedural return/argument summarization,
    of which cross-file failure is just one visible symptom."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_xfile_ctrl2_")
    try:
        _write(tmp, "same_file_non_taint_param.py", """
import os

def run_it(value):
    os.system(value)

def handler(payload):
    run_it(payload["cmd"])
""")
        findings = _scan(tmp)
        return _report("CLAIM 2b (same-file, non-taint-named callee param)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_3_return_value_taint_common_case_already_works() -> bool:
    """The COMMON return-value-taint shape (helper receives a taint-named/
    taint-container argument, returns a value derived from it, caller uses
    the result at a sink) is ALREADY flagged today -- not via genuine return
    modeling (visit_Return is never implemented), but because
    `_taint_reason()` calls `ast.walk()` over the ENTIRE right-hand-side
    expression, including nested call arguments. This positive control
    exists so the G0 record doesn't overclaim a false-negative class that
    doesn't actually manifest for the straightforward pattern."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_retval_ctrl_")
    try:
        _write(tmp, "return_value_common_case.py", """
import os

def _extract(payload):
    return payload["cmd"]

def dispatch(payload):
    cmd = _extract(payload)
    os.system(cmd)
""")
        findings = _scan(tmp)
        return _report("CLAIM 3 control (common return-value pattern, already flagged)", findings, expect_any=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_3_return_value_false_positive() -> bool:
    """The SAME over-approximation that makes the common case above work by
    accident produces an undisclosed FALSE POSITIVE: a helper that receives
    a tainted-looking argument but returns something entirely unrelated and
    safe still marks the caller's variable tainted, because `ast.walk()`
    cannot distinguish "derived from" from "syntactically adjacent to" in
    the call expression it is walking."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_retval_fp_")
    try:
        _write(tmp, "return_value_false_positive.py", """
import os

def _extract(payload):
    return "always-safe-constant"

def dispatch(payload):
    cmd = _extract(payload)
    os.system(cmd)
""")
        findings = _scan(tmp)
        return _report("CLAIM 3b (return-value false positive: unrelated safe return)", findings, expect_any=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_3_return_value_genuine_gap_via_global() -> bool:
    """The genuine return-value-taint false negative only appears when the
    taint enters the callee via a path `_taint_reason()`'s four ast-node
    patterns (Name/Subscript/`.get()`/Attribute, all keyed on
    TAINT_NAMES/TAINT_CONTAINERS) cannot see at the CALL SITE -- e.g. a
    module-level global or queue. This collapses into CLAUDE.md's own
    ALREADY-DISCLOSED miss ("taint through module-level globals"), not a
    new undisclosed class -- included for completeness/classification, not
    as a new finding."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_retval_global_")
    try:
        _write(tmp, "return_value_via_global.py", """
import os

_QUEUE = ["placeholder"]

def _load_from_queue():
    task = _QUEUE.pop()
    return task

def dispatch():
    cmd = _load_from_queue()
    os.system(cmd)
""")
        findings = _scan(tmp)
        return _report("CLAIM 3c (return-value via module global -- disclosed-miss overlap)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_4_sanitizer_unsafe_suppression_yaml() -> bool:
    """The yaml.load exemption checks only whether a `Loader=` keyword's
    dotted name CONTAINS THE SUBSTRING "Safe" -- a name-based check, not a
    verification that the loader is actually yaml.SafeLoader or a restricted
    subclass. A custom loader class merely named e.g. `NotActuallySafeLoader`
    (full unsafe construction of arbitrary Python objects) is silently
    exempted, suppressing what would otherwise be a CRITICAL finding on a
    real RCE-capable call. This is exactly the "names alone cannot establish
    safety" failure mode Council's ruling named."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_sanitizer_")
    try:
        _write(tmp, "gap_yaml_unsafe_suppression.py", """
import yaml

class NotActuallySafeLoader(yaml.Loader):
    pass

def handler(payload):
    return yaml.load(payload["body"], Loader=NotActuallySafeLoader)
""")
        findings = _scan(tmp)
        return _report("CLAIM 4 (sanitizer: name-based yaml Loader unsafe suppression)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_4_control_yaml_genuinely_safe() -> bool:
    """Positive control: an actually-safe yaml.load call (real SafeLoader)
    is correctly NOT flagged -- confirms the exemption exists for a real
    reason and claim_4's fixture isn't just breaking the exemption
    generally."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_sanitizer_ctrl_")
    try:
        _write(tmp, "control_yaml_genuinely_safe.py", """
import yaml

def handler(payload):
    return yaml.load(payload["body"], Loader=yaml.SafeLoader)
""")
        findings = _scan(tmp)
        return _report("CLAIM 4 control (genuinely safe yaml.load, correctly not flagged)", findings, expect_any=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def claim_4_control_yaml_default_loader_still_flagged() -> bool:
    """Positive control: yaml.load with NO Loader kwarg at all (the classic,
    default-unsafe form) is still correctly flagged -- confirms the
    exemption is narrowly about the Loader-name check, not a general
    weakening of yaml.load detection."""
    tmp = tempfile.mkdtemp(prefix="f011_repro_sanitizer_ctrl2_")
    try:
        _write(tmp, "control_yaml_default_unsafe.py", """
import yaml

def handler(payload):
    return yaml.load(payload["body"])
""")
        findings = _scan(tmp)
        return _report("CLAIM 4 control (default yaml.load, no Loader kwarg, correctly flagged)", findings, expect_any=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    import sys as _sys
    print(f"Python: {_sys.version}")
    print()
    results = [
        claim_1_write_then_execute(),
        claim_1_control_direct_execute(),
        claim_2_cross_file_propagation(),
        claim_2_control_same_file_taint_named_param(),
        claim_2_control_same_file_non_taint_named_param(),
        claim_3_return_value_taint_common_case_already_works(),
        claim_3_return_value_false_positive(),
        claim_3_return_value_genuine_gap_via_global(),
        claim_4_sanitizer_unsafe_suppression_yaml(),
        claim_4_control_yaml_genuinely_safe(),
        claim_4_control_yaml_default_loader_still_flagged(),
    ]
    print()
    print("-" * 72)
    print(f"{sum(results)}/{len(results)} fixtures matched their expected outcome.")
    if not all(results):
        raise SystemExit(1)
