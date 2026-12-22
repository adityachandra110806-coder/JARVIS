"""Hard-exit immediately after both KillSwitch trip sinks are confirmed."""

import os
import sys
from pathlib import Path

from pytest import MonkeyPatch

from core.safety import KillSwitch, TripPersistenceError
from tests._cp0708_service_worker import emulate


def main():
    db, halt, reason = sys.argv[1:4]
    with MonkeyPatch.context() as monkeypatch:
        emulate(Path(halt).parent, monkeypatch)
        switch = KillSwitch(db, halt)
        try:
            outcome = switch.trip(reason)
        except TripPersistenceError as exc:
            print(exc, flush=True)
            return 78
        status = switch.status()
        print(f"{outcome.code} halted={status.halted} sources={[s.value for s in status.sources]}",
              flush=True)
        os._exit(137)


if __name__ == "__main__":
    raise SystemExit(main())
