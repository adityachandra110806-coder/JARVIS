"""
Decision B evidence-closure probe -- reproduces, as real runnable code, the
"committed_at collision" claim HANDOVER.md Section 35.2 attributes to a
same-session independent Fable 5 review with no committed artifact.

This script performs exactly what it claims to, nothing more:

  1. Measures this host's actual `time.time()` observable resolution (the
     smallest change between two successive reads), since the collision
     claim is meaningless without knowing what the clock can even
     distinguish.
  2. Runs N rapid-succession `DecisionLedger.propose()` + `.commit()`
     cycles against a real, on-disk SQLite `DecisionLedger` (never
     mocked) and records the `committed_at` value written for each.
  3. Reports the distinct-value count and collision count/rate.

Run from the repository root:

    python campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py

Uses only `tempfile` for the database location -- writes nothing into the
repository itself. Does not modify `core/decision_ledger.py` or any other
production file; it only calls that module's existing, unmodified public
API (`propose()`, `commit()`, `lookup_by_key()`).
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from core.decision_ledger import DecisionLedger  # noqa: E402


def measure_clock_resolution(max_calls: int = 2_000_000, changes_wanted: int = 20) -> dict:
    """Empirically measure time.time()'s observable resolution on this host:
    how many raw back-to-back calls it takes to observe a value change, and
    the smallest nonzero delta seen, across `changes_wanted` observed changes
    (bounded by `max_calls` total reads so this cannot hang)."""
    deltas = []
    calls_between_changes = []
    prev = time.time()
    calls_since_last_change = 1
    total_calls = 1
    while len(deltas) < changes_wanted and total_calls < max_calls:
        now = time.time()
        total_calls += 1
        if now != prev:
            deltas.append(now - prev)
            calls_between_changes.append(calls_since_last_change)
            calls_since_last_change = 0
            prev = now
        calls_since_last_change += 1
    return {
        "changes_observed": len(deltas),
        "total_calls": total_calls,
        "min_delta_seconds": min(deltas) if deltas else None,
        "median_calls_between_changes": (
            sorted(calls_between_changes)[len(calls_between_changes) // 2]
            if calls_between_changes else None
        ),
    }


def run_collision_probe(n_cycles: int) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "decisions.db")
        ledger = DecisionLedger(db_path)
        timestamps = []
        for i in range(n_cycles):
            record = ledger.propose(f"probe-decision-{i}", {"i": i})
            won = ledger.commit(record.decision_key)
            assert won, f"cycle {i}: commit() did not win its own fresh PENDING row"
            final = ledger.lookup_by_key(record.decision_key)
            assert final is not None and final.committed_at is not None
            timestamps.append(final.committed_at)
        ledger.close()

    counts = Counter(timestamps)
    distinct = len(counts)
    total = len(timestamps)
    collisions = total - distinct
    max_bucket = max(counts.values())
    return {
        "n_cycles": total,
        "distinct_timestamps": distinct,
        "collisions": collisions,
        "collision_rate": collisions / total,
        "largest_single_timestamp_bucket": max_bucket,
    }


if __name__ == "__main__":
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 2000

    resolution = measure_clock_resolution()
    print(f"clock resolution probe: {resolution}")

    result = run_collision_probe(N)
    print(f"n_cycles={result['n_cycles']}")
    print(f"distinct_committed_at_values={result['distinct_timestamps']}")
    print(f"collisions={result['collisions']}")
    print(f"collision_rate={result['collision_rate']:.4f}")
    print(f"largest_single_timestamp_bucket={result['largest_single_timestamp_bucket']}")
