"""TEST-ONLY: emulated, verified B6 safety binding for tests/platform and the [SIMULATED] sim.

Owner Decision 33 (2026-12-10): #83 (B6 kill switch) stays strictly fail-closed in production.
On a host where the protected-HALT binding cannot be verified (Windows: core/safety_binding.py
raises "Linux descriptor and mount checks unavailable"), core.bootstrap.Runtime latches the kill
switch and leaves autonomy/audit unopened. That is correct production behaviour and is NOT changed.

The platform tests and the simulation harness construct a real Runtime on this Windows laptop.
They get a verified binding the same way #83's own tests do: tests/_cp0708_service_worker.py's
``enroll_runtime`` emulates the Linux directory pinning for ONE disposable (db, halt) layout under
the caller's temp directory, runs the real enrollment primitives from
deploy/cp0708/jarvis-safety-maintenance against it, and installs its patches on a caller-owned
pytest MonkeyPatch (undone when the test, or the sim world, ends).

Why this cannot reach production:
  * It lives under tests/ and only patches when a caller hands it a MonkeyPatch. No production
    module imports it: tests/platform/test_b6_test_binding_scope.py checks that statically
    (jarvis_platform/ outside sim/, capabilities/, tools/, core/, security/, infrastructure/,
    deploy/) and checks behaviourally that a production Runtime and the daemon entry point on
    Windows with B6 present are HALTED with autonomy/audit unopened.
  * What the emulation changes, precisely (tests/_cp0708_service_worker.emulate/enroll_runtime),
    all on the caller's MonkeyPatch and only in the calling process:
      - NARROWED to the disposable layout: directory pinning. ``safety_binding.ANCHOR`` is moved
        to the layout's halt directory and ``safety_binding.pin_directory`` is replaced by a
        Linux-ownership/fsync emulation that accepts only the layout's two directories (halt dir
        and DB dir); any other directory raises BindingError.
      - REPLACED FOR ALL PATHS (path-independent no-ops while installed): the daemon-identity
        check ``SafetyBinding.require_daemon`` and the SQLite descriptor checks
        ``safety.verify_sqlite_descriptor`` / ``safety._sqlite_descriptor_identities``.
      - RESET: the process-wide halt latch ``safety._LATCH_REASON`` is set to None for the
        caller and restored to its previous value when the MonkeyPatch is undone.
    Everything else (manifest/witness/DB parsing, enrollment state, HALT flag, trip sinks) is the
    real B6 code. The sim undoes the patch in Sim.close() (in a ``finally``) and on a failed boot;
    tests/platform/test_b6_test_binding_scope.py checks that behaviourally.
  * With no B6 code present (core/safety_binding.py absent, e.g. #84 alone) every call is a
    no-op that returns False, so the same tests run unchanged on either tree.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Any

LABEL = ("TEST-EMULATED B6 safety binding (tests/platform/_b6_test_binding.py: emulated Linux "
         "directory pinning on a disposable enrollment; NOT a production enrollment)")
ABSENT_LABEL = "B6 safety binding code not present in this build (no emulation installed)"


def b6_present() -> bool:
    """True when the B6 binding module (core/safety_binding.py, PR #83) is in this tree."""
    return importlib.util.find_spec("core.safety_binding") is not None


def describe() -> str:
    """One line for reports: whether the emulation is in force."""
    return LABEL if b6_present() else ABSENT_LABEL


def enroll_test_binding(db: Any, halt: Any, monkeypatch: Any) -> bool:
    """TEST-ONLY. Enroll a disposable B6 layout for (db, halt) and emulate its verification.

    Call before anything constructs a Runtime/KillSwitch for these paths; ``halt``'s directory
    becomes the emulated anchor. Returns True when an emulated binding was installed, False when
    B6 is absent (no-op). The patches live on ``monkeypatch`` and are undone with it."""
    if not b6_present():
        return False
    if monkeypatch is None:
        raise ValueError("TEST-ONLY B6 emulation needs a caller-owned MonkeyPatch")
    # B6 present: the emulation must exist. A missing helper is an error, never a silent no-op.
    from tests._cp0708_service_worker import enroll_runtime

    enroll_runtime(Path(os.fspath(db)), Path(os.fspath(halt)), monkeypatch)
    return True
