"""Evidence capture (WP-07): per-step exit code / output tails / test counts and the task diff."""
from .store import (TAIL_BYTES, build_step_evidence, capture_task_diff, record_step_evidence,
                    task_evidence)
from .redact import redact_count
from .testparse import parse_pytest
