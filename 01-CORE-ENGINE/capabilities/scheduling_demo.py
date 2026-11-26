"""Real end-to-end run of Capability #9: create a real Windows Task
Scheduler one-shot task, let it actually fire, verify the marker file it
was told to write, then clean up. Run directly:

    python -m capabilities.scheduling_demo
"""

from __future__ import annotations

import os
import sys
import tempfile
import time

from capabilities.scheduling import create_one_shot_task, delete_task, task_exists

TASK_NAME = "JarvisTier1CampaignDemo_20260821"


def main() -> int:
    marker = os.path.join(tempfile.gettempdir(), "jarvis_schedule_demo_marker.txt")
    if os.path.exists(marker):
        os.remove(marker)

    fire_in_seconds = 90
    target = time.localtime(time.time() + fire_in_seconds)
    start_hhmm = f"{target.tm_hour:02d}:{target.tm_min:02d}"

    # schtasks /tr re-quotes its argument when it stores the task, which
    # corrupts nested quotes inside an inline `-c "..."` payload (found via
    # a real diagnostic run this session — schtasks silently rewrote the
    # inner single quotes to double quotes, breaking Python's argv parsing).
    # Writing the trigger action to a real script file sidesteps that: the
    # /tr value then contains no nested quoting at all.
    trigger_script = os.path.join(tempfile.gettempdir(), "jarvis_schedule_trigger.py")
    with open(trigger_script, "w") as f:
        f.write(f"open({marker!r}, 'w').write('fired')\n")
    command = f'"{sys.executable}" "{trigger_script}"'

    print(f"scheduling task {TASK_NAME!r} to fire at {start_hhmm} (~{fire_in_seconds}s from now)")
    create_one_shot_task(TASK_NAME, command, start_hhmm)
    assert task_exists(TASK_NAME), "task was not created"
    print("task confirmed present in Windows Task Scheduler")

    deadline = time.time() + fire_in_seconds + 90
    fired = False
    while time.time() < deadline:
        if os.path.exists(marker):
            fired = True
            break
        time.sleep(5)

    delete_task(TASK_NAME)
    print(f"task deleted (cleanup). fired={fired}")

    if not fired:
        print("BLOCKER: scheduled task did not fire within the wait window")
        return 1

    with open(marker) as f:
        content = f.read()
    os.remove(marker)
    print(f"marker file content: {content!r} — real OS-scheduled trigger confirmed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
