"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.scheduling instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Simulate a one-shot task lifecycle entirely in memory.

    python -m capabilities.scheduling_demo
"""

import warnings as _warnings

_warnings.warn(
    "capabilities.scheduling_demo is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.scheduling instead",
    DeprecationWarning, stacklevel=2)

TASK_NAME = "JarvisTier1CampaignDemo_20260821"


def main() -> int:
    start_time = "09:00"
    tasks = {TASK_NAME: "scheduled"}
    print(f"[simulation] Scheduled: {TASK_NAME!r} for {start_time}")
    print(f"[simulation] Confirmed: {TASK_NAME!r} is {tasks[TASK_NAME]}")

    # Advance directly to the simulated trigger time.
    tasks[TASK_NAME] = "fired"
    print(f"[simulation] Fired: {TASK_NAME!r} at {start_time}")

    status = tasks.pop(TASK_NAME)
    print(f"[simulation] Removed: {TASK_NAME!r} (last status {status})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
