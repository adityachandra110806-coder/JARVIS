"""Simulate a one-shot task lifecycle entirely in memory.

    python -m capabilities.scheduling_demo
"""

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
