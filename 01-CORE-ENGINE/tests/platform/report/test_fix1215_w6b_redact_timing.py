"""fix1215 W6b round 2 (COUNCIL-fix1215-w10-RULING item 10, "S-1 / SEC-954"): timing coverage
for the evidence redactor. TEST ONLY: jarvis_platform/evidence/redact.py is not changed here.

The 100,000-character case runs in an ISOLATED WORKER PROCESS with a hard deadline: a regular
expression that backtracks cannot be interrupted from Python, so the only bounded way to time it
is to kill the process. REVIEW-w6b-w3f3-phaseB-r2 P-1 measured the pattern pass as quadratic on
long `[A-Za-z0-9_.-]` runs (`"a-" * 10000`, 20 KB: 85.5 s at 69f7099). That known baseline
failure is recorded below as a strict xfail on the one timing assertion; the production
performance defect is DEFERRED to a separate ruling (same item).
"""
import pathlib
import subprocess
import sys

import pytest

ENGINE_ROOT = pathlib.Path(__file__).resolve().parents[3]
SIZE = 100_000
DEADLINE_S = 10.0            # hard: the worker is killed when it is reached

# The worker builds its own input (nothing large crosses the process boundary) and prints one
# line: "<input length> <output length>".
WORKER = (
    "import sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from jarvis_platform.evidence.redact import redact_patterns\n"
    "kind, size = sys.argv[2], int(sys.argv[3])\n"
    "unit = {'adversarial': 'a-', 'plain': 'plain words and numbers 12345 '}[kind]\n"
    "text = (unit * (size // len(unit) + 1))[:size]\n"
    "out = redact_patterns(text)\n"
    "print(len(text), len(out))\n"
)


def redact_in_worker(kind: str, size: int = SIZE, deadline_s: float = DEADLINE_S):
    """(finished within the deadline, stdout). On a timeout subprocess.run kills the worker and
    waits for it, so nothing is left running."""
    try:
        done = subprocess.run([sys.executable, "-c", WORKER, str(ENGINE_ROOT), kind, str(size)],
                              capture_output=True, text=True, timeout=deadline_s,
                              cwd=str(ENGINE_ROOT))
    except subprocess.TimeoutExpired:
        return False, ""
    if done.returncode != 0:                  # a broken worker is an error, never an xfail
        raise RuntimeError(f"worker failed rc={done.returncode}: {done.stderr[-500:]}")
    return True, done.stdout.strip()


def test_sec954_timing_worker_redacts_100k_plain_characters_within_the_deadline():
    """Control: the isolated worker and its deadline work, and ordinary text of the same size is
    far inside the deadline."""
    finished, out = redact_in_worker("plain")
    assert finished and out == f"{SIZE} {SIZE}"


def test_sec954_timing_worker_gives_the_adversarial_shape_at_a_small_size():
    """Control: the adversarial input is what the worker says it is, and a short one finishes
    (nothing in it is a secret, so the text comes back unchanged in length)."""
    finished, out = redact_in_worker("adversarial", size=400)
    assert finished and out == "400 400"


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="JV-SEC-954 S-1 (COUNCIL-fix1215-w10 item 10): "
                                       "redact_patterns is quadratic on a long [A-Za-z0-9_.-] "
                                       "run, so the 100,000-character case does not finish "
                                       "within the hard deadline; production fix DEFERRED to a "
                                       "separate ruling")
def test_sec954_100k_adversarial_run_is_redacted_within_the_hard_deadline():
    finished, _ = redact_in_worker("adversarial")
    assert finished
