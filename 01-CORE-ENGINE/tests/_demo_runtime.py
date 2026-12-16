"""TEST / DEMO SUPPORT ONLY (not product code): the throwaway demo runtime.

JV-ARCH-2261 (COUNCIL-fix1215-w3 item 9, Class S decision recorded in the commit and
RESULT): ``build_throwaway_runtime`` emulates the B6 enrollment for ONE disposable layout
(tests/_cp0708_service_worker) and runs private copies of the real safety code, so a demo
runtime can be built on a dev host. It moved here from capabilities/demo_harness.py so that no
product module imports tests/. Product callers take the runtime (or a factory for it) by
injection: capabilities.demo_harness.main(runtime_factory=...),
capabilities.reflection.run_reflection_cycle(runtime_factory=...),
capabilities.memory_documents_integration_harness.run_development_integration_harness(root,
runtime_factory). The R1 refusal is unchanged: the builder still calls refuse_in_r1 first.

Run the demos:  python -m tests._demo_runtime
Run the memory/documents harness:  python -m tests._demo_runtime integration
"""

from __future__ import annotations

import os
import sys

from capabilities.demo_harness import issue_throwaway_marker, refuse_in_r1
from core.bootstrap import Runtime


def build_throwaway_runtime(root: str) -> Runtime:
    """Build an advisory-only runtime under a fresh, caller-owned root (legacy mode only)."""
    refuse_in_r1("build_throwaway_runtime")
    from pathlib import Path
    from runpy import run_path
    from types import FunctionType, SimpleNamespace
    from uuid import uuid4

    from core import safety, safety_binding
    from tests._cp0708_service_worker import disposable_pin, enroll_disposable

    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    app = root / "app"
    app.mkdir()
    (app / "core").mkdir()
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data = root / "data"
    data.mkdir()
    anchor = root / "halt"
    anchor.mkdir()
    halt = anchor / "HALT"
    db = data / "jarvis_safety.db"

    # Each demo owns private globals for the real safety code. Platform
    # emulation never changes the fixed anchor or checks of another runtime.
    namespace = f"_jarvis_demo_{uuid4().hex}"
    binding_copy = run_path(safety_binding.__file__, run_name=f"{namespace}_binding")
    binding_globals = binding_copy["load_binding"].__globals__
    binding_globals.update(
        ANCHOR=anchor,
        pin_directory=disposable_pin(db, halt, binding_copy["BindingError"]),
    )
    demo_binding = SimpleNamespace(**binding_globals)

    def verify_demo_sqlite(directory, expected, descriptors_before):
        if directory.path != data:
            raise safety_binding.BindingError("SQLite store is outside the demo data directory")

    safety_copy = run_path(safety.__file__, run_name=f"{namespace}_safety")
    safety_globals = safety_copy["KillSwitch"].__init__.__globals__
    safety_globals.update(
        binding=demo_binding,
        _sqlite_descriptor_identities=dict,
        verify_sqlite_descriptor=verify_demo_sqlite,
        SystemHalted=safety.SystemHalted,
        TripPersistenceError=safety.TripPersistenceError,
    )
    demo_binding.SafetyBinding.require_daemon = lambda self: None
    enroll_disposable(db, halt, binding_module=demo_binding,
                      safety_module=SimpleNamespace(**safety_globals))

    settings = {
        "JARVIS_HOME": str(root),
        "JARVIS_APP": str(app),
        "JARVIS_WORKSPACE": str(workspace),
        "JARVIS_DATA": str(data),
        "JARVIS_HALT_FILE": str(halt),
        "JARVIS_SAFETY_DB": str(db),
        "JARVIS_AUTONOMY_DB": str(data / "jarvis_autonomy.db"),
        "JARVIS_AUDIT_DB": str(data / "jarvis_audit.db"),
    }
    # Use the real Runtime constructor with a private environment view.
    init = Runtime.__init__
    initialize = FunctionType(init.__code__, dict(
        init.__globals__, env=settings.get, os=SimpleNamespace(environ=settings, path=os.path),
        KillSwitch=safety_copy["KillSwitch"],
    ))
    runtime = Runtime.__new__(Runtime)
    initialize(runtime)
    # JV-GOV-509: the factory issues the throwaway marker the harnesses require before they
    # raise autonomy.
    return issue_throwaway_marker(runtime, str(root))


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["integration"]:
        from capabilities import memory_documents_integration_harness as mdh
        return mdh.main(runtime_factory=build_throwaway_runtime)
    from capabilities import demo_harness
    return demo_harness.main(runtime_factory=build_throwaway_runtime)


if __name__ == "__main__":
    raise SystemExit(main())
